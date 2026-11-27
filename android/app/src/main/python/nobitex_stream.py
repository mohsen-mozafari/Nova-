"""Robust public Nobitex WebSocket collector.

Implements the public Centrifugo wire protocol documented by Nobitex.  The
collector keeps transport details out of the strategy layer and emits canonical,
point-in-time-ish events with source timestamps, receipt timestamps, channel and
raw payload hash.  Public channels require no API token.
"""
from __future__ import annotations

import hashlib
import json
import time
import logging
from datetime import datetime, timezone
from typing import Any, Callable
from orderbook_engine import LocalOrderBook


class _ResyncRequired(RuntimeError):
    """Internal signal: discard the current socket and rebuild books from REST."""

logger = logging.getLogger(__name__)

WS_URL = "wss://wss.nobitex.ir/connection/websocket"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_event_time(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    candidates = [payload.get("event_time"), payload.get("lastUpdate"), payload.get("last_update"), payload.get("timestamp"), payload.get("t")]
    for raw in candidates:
        if raw in (None, ""):
            continue
        try:
            value = float(raw)
            # Nobitex uses milliseconds for lastUpdate and seconds for t.
            if value > 10_000_000_000:
                value /= 1000.0
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
        except Exception:
            try:
                ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                return ts.astimezone(timezone.utc).isoformat()
            except Exception:
                pass
    return None


class NobitexStream:
    def __init__(self, symbols, on_event: Callable[[dict], None], *, reconnect_seconds=3.0, recv_timeout=30.0, event_store=None):
        self.symbols = [str(s).upper().replace("/", "") for s in symbols]
        self.on_event = on_event
        self.reconnect_seconds = float(reconnect_seconds)
        self.recv_timeout = float(recv_timeout)
        self.running = False
        self._next_id = 1
        self._last_sequence: dict[str, Any] = {}
        self.orderbooks: dict[str, LocalOrderBook] = {s: LocalOrderBook(s) for s in self.symbols}
        self.event_store = event_store
        self._snapshot_ready: dict[str, bool] = {s: False for s in self.symbols}

    def _subscriptions(self):
        out = []
        for s in self.symbols:
            out.extend([f"public:trades-{s}", f"public:orderbook-{s}"])
        return out

    @staticmethod
    def _event_hash(raw: Any) -> str:
        body = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(body.encode("utf-8")).hexdigest()[:32]

    def normalize(self, raw, channel=None, received_at=None, sequence=None):
        received = received_at or _utc_now_iso()
        payload = raw
        source_time = _parse_event_time(payload)
        return {
            "event_time": source_time or received,
            "available_at": received,
            "ingestion_time": received,
            "received_at": received,
            "channel": channel,
            "sequence": sequence,
            "event_id": self._event_hash(payload),
            "source": "nobitex_public_websocket",
            "schema_version": 1,
            "payload": payload,
        }

    def _send_connect(self, ws):
        msg = {"connect": {}, "id": self._next_id}
        self._next_id += 1
        ws.send(json.dumps(msg))

    def _send_subscriptions(self, ws):
        for channel in self._subscriptions():
            msg = {"subscribe": {"channel": channel}, "id": self._next_id}
            self._next_id += 1
            ws.send(json.dumps(msg))

    @staticmethod
    def _extract_push(obj: dict) -> tuple[str | None, dict | None, Any]:
        """Support current Centrifugo push envelopes plus older response shapes."""
        if not isinstance(obj, dict):
            return None, None, None
        if isinstance(obj.get("push"), dict):
            push = obj["push"]
            channel = push.get("channel")
            pub = push.get("pub") or {}
            data = pub.get("data") if isinstance(pub, dict) else None
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except json.JSONDecodeError:
                    return channel, None, pub.get("offset") if isinstance(pub, dict) else None
            return channel, data, pub.get("offset") if isinstance(pub, dict) else None
        result = obj.get("result")
        if isinstance(result, dict) and ("channel" in result or "data" in result):
            return result.get("channel"), result.get("data"), result.get("offset")
        return None, None, None

    def _handle_message(self, ws, obj, received_at):
        # Raw Centrifugo ping/pong used by Nobitex: the server sends {} and the
        # client must echo {} within the server timeout window.
        if obj == {}:
            ws.send("{}")
            return
        if not isinstance(obj, dict):
            return
        if obj.get("connect") is not None or "subs" in obj:
            return
        channel, data, sequence = self._extract_push(obj)
        if channel and data is not None:
            event_symbol = None
            if channel.startswith("public:orderbook-"):
                event_symbol = channel.split("public:orderbook-", 1)[1]
            elif channel.startswith("public:trades-"):
                event_symbol = channel.split("public:trades-", 1)[1]

            self._last_sequence[channel] = sequence
            event = self.normalize(data, channel=channel, received_at=received_at, sequence=sequence)
            if channel.startswith("public:orderbook-"):
                symbol = event_symbol
                book = self.orderbooks.setdefault(symbol, LocalOrderBook(symbol))
                bids = (data or {}).get("bids", []) if isinstance(data, dict) else []
                asks = (data or {}).get("asks", []) if isinstance(data, dict) else []
                # REST provides the initial full snapshot. WebSocket publications
                # are deltas, so the first WS publication must not be treated as
                # a full snapshot. If an explicit snapshot ever appears, accept it.
                if isinstance(data, dict) and data.get("snapshot") is True:
                    book.apply_snapshot(bids, asks, sequence=sequence)
                    self._snapshot_ready[symbol] = True
                    event["orderbook_action"] = "snapshot"
                else:
                    ok = book.apply_delta(bids=bids, asks=asks, sequence=sequence)
                    if not ok:
                        event["orderbook_action"] = "resync_required"
                        event["orderbook"] = book.metrics()
                        self.on_event(event)
                        raise _ResyncRequired(f"orderbook sequence gap on {channel}: last={book.last_sequence}, got={sequence}")
                    event["orderbook_action"] = "delta"
                event["orderbook"] = book.metrics()
            if self.event_store is not None:
                try: self.event_store.append({**event, "symbol": event_symbol})
                except Exception as exc: logger.warning("microstructure event persistence failed: %s", exc)
            self.on_event(event)
            return
        # Some test fixtures / legacy implementations deliver channel + data
        # directly. Keep this harmless compatibility path.
        if obj.get("channel") and obj.get("data") is not None:
            channel = obj.get("channel")
            sequence = obj.get("offset") or obj.get("sequence")
            event = self.normalize(obj.get("data"), channel=channel, received_at=received_at, sequence=sequence)
            event_symbol = None
            if channel.startswith("public:orderbook-"):
                event_symbol = channel.split("public:orderbook-", 1)[1]
            elif channel.startswith("public:trades-"):
                event_symbol = channel.split("public:trades-", 1)[1]
            if self.event_store is not None:
                try: self.event_store.append({**event, "symbol": event_symbol})
                except Exception as exc: logger.warning("microstructure event persistence failed: %s", exc)
            self.on_event(event)

    def _prepare_orderbook_snapshots(self):
        """Load REST v3 snapshots before subscribing to WS deltas.

        Nobitex documents the public orderbook WS channel as a stream of
        changes and recommends obtaining the initial book from REST first.
        A sequence-less REST snapshot therefore establishes state only; the
        first subsequent WS publication establishes the sequence baseline.
        """
        try:
            from data_fetcher import fetch_nobitex_orderbook
        except Exception as exc:
            raise RuntimeError("دریافت snapshot اردربوک نوبیتکس در دسترس نیست") from exc

        for symbol in self.symbols:
            snapshot = fetch_nobitex_orderbook(symbol)
            bids = snapshot.get("bids", [])
            asks = snapshot.get("asks", [])
            self.orderbooks[symbol].apply_snapshot(bids, asks, sequence=None)
            self._snapshot_ready[symbol] = True

    def run_forever(self):
        try:
            import websocket
        except ImportError as exc:
            raise RuntimeError("برای WebSocket اختیاری نوبیتکس، websocket-client را نصب کنید") from exc

        self.running = True
        while self.running:
            ws = None
            try:
                ws = websocket.create_connection(WS_URL, timeout=self.recv_timeout)
                self._send_connect(ws)
                # REST snapshot first; public WS orderbook messages are deltas.
                self._prepare_orderbook_snapshots()
                self._send_subscriptions(ws)
                ws.settimeout(self.recv_timeout)
                while self.running:
                    try:
                        raw = ws.recv()
                    except Exception as exc:
                        # websocket-client uses WebSocketTimeoutException for a
                        # receive timeout. Keep the connection alive rather than
                        # interpreting an idle public channel as a disconnect.
                        timeout_cls = getattr(websocket, "WebSocketTimeoutException", ())
                        if timeout_cls and isinstance(exc, timeout_cls):
                            ws.send("{}")
                            continue
                        raise
                    if raw in (None, ""):
                        break
                    received_at = _utc_now_iso()
                    try:
                        obj = json.loads(raw)
                    except Exception as exc:
                        logger.debug("skipping unparseable ws frame: %s", exc)
                        continue
                    self._handle_message(ws, obj, received_at)
            except _ResyncRequired as exc:
                if self.running:
                    logger.warning("Nobitex orderbook desynchronized; rebuilding from REST: %s", exc)
                    # No delay is needed for a deterministic sequence-gap resync.
                    continue
            except Exception as exc:
                if self.running:
                    logger.warning("Nobitex stream error, reconnecting in %.1fs: %s",
                                   self.reconnect_seconds, exc)
                    time.sleep(self.reconnect_seconds)
            finally:
                try:
                    if ws is not None:
                        ws.close()
                except Exception as exc:
                    logger.debug("error closing ws socket: %s", exc)

    def needs_resync(self) -> bool:
        return bool(self.resync_required)

    def clear_resync(self):
        self.resync_required = False

    def stop(self):
        self.running = False
