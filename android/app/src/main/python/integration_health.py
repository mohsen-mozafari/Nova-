"""Read-only live integration health checks for NOVA.

This module NEVER places orders and never requires private exchange credentials.
It validates the contracts that matter before a real-data backtest/shadow run:
Nobitex REST/WebSocket, Iranian TSE fund provider (AYAR/SILVER), news feeds,
macro calendar provider, and Gemini configuration/API contract.

Historical/backtest code must not call these probes.
"""
from __future__ import annotations

import importlib
import json
import os
import socket
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import requests


@dataclass
class ProbeResult:
    name: str
    status: str  # PASS / WARN / FAIL / SKIP
    latency_ms: float | None = None
    detail: str = ""
    source: str | None = None

    def to_dict(self):
        return asdict(self)


NOBITEX_REST = "https://api.nobitex.ir/v3/orderbook/{symbol}"
NOBITEX_WS = "wss://wss.nobitex.ir/connection/websocket"
NEWSAPI_URL = "https://newsapi.org/v2/top-headlines"
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
TGJU_CALENDAR_PAGE = "https://www.tgju.org/tools/economic-calendar"


def _timed(name, fn):
    start = time.perf_counter()
    try:
        value = fn()
        return value, (time.perf_counter() - start) * 1000.0, None
    except Exception as exc:  # pragma: no cover - exercised in live environment
        return None, (time.perf_counter() - start) * 1000.0, exc


def _json_response(resp):
    resp.raise_for_status()
    if "json" not in (resp.headers.get("content-type") or "").lower():
        raise ValueError("response is not JSON")
    return resp.json()


def probe_nobitex_rest(symbols=("BTCUSDT", "ETHUSDT", "USDTIRT"), timeout=8.0):
    out = []
    for symbol in symbols:
        data, ms, err = _timed(symbol, lambda s=symbol: _json_response(
            requests.get(NOBITEX_REST.format(symbol=s), timeout=timeout)
        ))
        if err:
            out.append(ProbeResult(f"nobitex_rest:{symbol}", "FAIL", ms, str(err), NOBITEX_REST.format(symbol=symbol)))
            continue
        status = str(data.get("status", ""))
        bids = data.get("bids") or []
        asks = data.get("asks") or []
        ok = status == "ok" and bids and asks
        out.append(ProbeResult(
            f"nobitex_rest:{symbol}", "PASS" if ok else "FAIL", ms,
            f"status={status}; bids={len(bids)}; asks={len(asks)}",
            NOBITEX_REST.format(symbol=symbol),
        ))
    return out


def probe_nobitex_websocket(symbol="BTCUSDT", timeout=8.0):
    """Connect + subscribe + receive at least one public orderbook message."""
    try:
        websocket = importlib.import_module("websocket")
    except ImportError:
        return ProbeResult("nobitex_websocket", "FAIL", None, "websocket-client is not installed", NOBITEX_WS)
    start = time.perf_counter()
    ws = None
    try:
        ws = websocket.create_connection(NOBITEX_WS, timeout=timeout, origin="https://nobitex.ir")
        ws.send(json.dumps({"method": "connect", "params": {"token": ""}, "id": 1}))
        raw = ws.recv()
        msg = json.loads(raw)
        if msg.get("error"):
            raise RuntimeError(f"connect error: {msg['error']}")
        ws.send(json.dumps({
            "method": "subscribe",
            "params": {"channel": f"public:orderbook-{symbol}"},
            "id": 2,
        }))
        deadline = time.monotonic() + timeout
        got = None
        while time.monotonic() < deadline:
            raw = ws.recv()
            msg = json.loads(raw)
            if msg.get("error"):
                raise RuntimeError(f"subscription error: {msg['error']}")
            if msg.get("result") or msg.get("push") or msg.get("method") == "push":
                got = msg
                break
        if got is None:
            raise TimeoutError("no public orderbook message received")
        return ProbeResult("nobitex_websocket", "PASS", (time.perf_counter()-start)*1000,
                           f"connected and received public:orderbook-{symbol}", NOBITEX_WS)
    except Exception as exc:  # pragma: no cover - live only
        return ProbeResult("nobitex_websocket", "FAIL", (time.perf_counter()-start)*1000,
                           str(exc), NOBITEX_WS)
    finally:
        try:
            if ws is not None:
                ws.close()
        except Exception:
            pass


def _validate_ohlcv(df, label):
    required = {"date", "open", "high", "low", "close", "volume"}
    cols = {str(c).lower() for c in getattr(df, "columns", [])}
    missing = required - cols
    if missing:
        raise ValueError(f"{label}: missing columns {sorted(missing)}")
    if df.empty:
        raise ValueError(f"{label}: empty dataframe")
    if df["date"].isna().any():
        raise ValueError(f"{label}: invalid timestamps")
    if (df["high"] < df[["open", "close"]].max(axis=1)).any():
        raise ValueError(f"{label}: invalid high")
    if (df["low"] > df[["open", "close"]].min(axis=1)).any():
        raise ValueError(f"{label}: invalid low")


def probe_iran_funds(symbols=("عیار", "سیلور")):
    try:
        from data_fetcher import fetch_tse_fund
    except Exception as exc:
        return [ProbeResult(f"tse_fund:{s}", "FAIL", None, f"data_fetcher unavailable: {exc}", "TSETMC/pytse-client") for s in symbols]
    out = []
    for symbol in symbols:
        data, ms, err = _timed(symbol, lambda s=symbol: fetch_tse_fund(s))
        if err:
            out.append(ProbeResult(f"tse_fund:{symbol}", "FAIL", ms, str(err), "TSETMC/pytse-client"))
            continue
        try:
            _validate_ohlcv(data, symbol)
            last_ts = data["date"].iloc[-1]
            nav_cols = [c for c in data.columns if str(c).lower() in {"nav", "net_asset_value", "nav_price", "unit_nav", "ارزش خالص دارایی"}]
            nav_note = f"; nav_column={nav_cols[0]}" if nav_cols else "; nav_column=missing"
            status = "PASS" if nav_cols else "WARN"
            out.append(ProbeResult(f"tse_fund:{symbol}", status, ms, f"rows={len(data)}; last={last_ts}{nav_note}", "TSETMC/pytse-client"))
        except Exception as exc:
            out.append(ProbeResult(f"tse_fund:{symbol}", "FAIL", ms, str(exc), "TSETMC/pytse-client"))
    return out


def probe_gdelt(timeout=8.0):
    params = {"query": 'bitcoin OR ethereum', "mode": "artlist", "format": "json", "maxrecords": 2, "timespan": "15min"}
    data, ms, err = _timed("gdelt", lambda: _json_response(requests.get(GDELT_URL, params=params, timeout=timeout)))
    if err:
        return ProbeResult("gdelt", "FAIL", ms, str(err), GDELT_URL)
    articles = data.get("articles") or []
    return ProbeResult("gdelt", "PASS" if isinstance(articles, list) else "FAIL", ms, f"articles={len(articles)}", GDELT_URL)


def probe_newsapi(timeout=8.0):
    key = os.environ.get("NEWSAPI_KEY")
    if not key:
        return ProbeResult("newsapi", "SKIP", None, "NEWSAPI_KEY not configured", NEWSAPI_URL)
    params = {"apiKey": key, "country": "us", "pageSize": 1}
    data, ms, err = _timed("newsapi", lambda: _json_response(requests.get(NEWSAPI_URL, params=params, timeout=timeout)))
    if err:
        return ProbeResult("newsapi", "FAIL", ms, str(err), NEWSAPI_URL)
    return ProbeResult("newsapi", "PASS" if data.get("status") == "ok" else "FAIL", ms, f"status={data.get('status')}; totalResults={data.get('totalResults')}", NEWSAPI_URL)


def probe_macro_calendar(timeout=8.0):
    url = os.environ.get("TRADINGBOT_MACRO_CALENDAR_URL", TGJU_CALENDAR_PAGE)
    headers = {"User-Agent": "NOVA/15 live-readonly-health"}
    data, ms, err = _timed("macro", lambda: requests.get(url, headers=headers, timeout=timeout))
    if err:
        return ProbeResult("macro_calendar", "FAIL", ms, str(err), url)
    content_type = data.headers.get("content-type", "")
    ok = data.ok and len(data.content) > 1000
    return ProbeResult("macro_calendar", "PASS" if ok else "FAIL", ms, f"http={data.status_code}; bytes={len(data.content)}; content_type={content_type}", url)


def _redact_provider_detail(value):
    """Keep health reports useful without echoing credentials."""
    import re
    message = str(value or "")
    message = re.sub(r"(?i)AIza[0-9A-Za-z_-]{20,}", "[REDACTED_API_KEY]", message)
    message = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._~-]{12,}", r"\1[REDACTED]", message)
    return message[:700]


def probe_gemini(timeout_seconds=20.0):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return ProbeResult("gemini", "SKIP", None, "GEMINI_API_KEY not configured", "https://ai.google.dev/gemini-api")
    transport = os.environ.get("NOVA_GEMINI_TRANSPORT", "").strip().lower()
    try:
        if transport == "rest":
            from gemini_rest_adapter import genai, types
        else:
            from google import genai
            from google.genai import types
    except Exception as exc:
        return ProbeResult("gemini", "FAIL", None, f"Gemini transport import failed: {_redact_provider_detail(exc)}", "https://ai.google.dev/gemini-api")
    model = os.environ.get("GEMINI_MODEL") or os.environ.get("TRADINGBOT_GEMINI_MODEL") or "gemini-3.8-flash"
    start = time.perf_counter()
    client = None
    try:
        timeout_ms = max(250, int(float(timeout_seconds) * 1000))
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=timeout_ms))
        response = client.models.generate_content(
            model=model,
            contents='Reply with JSON containing the boolean field "ok" set to true.',
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
            ),
        )
        parsed = json.loads(getattr(response, "text", "") or "")
        ok = parsed.get("ok") is True
        detail = f"model={model}; transport={'android-rest' if transport == 'rest' else 'google-genai-sdk'}; structured_json={ok}"
        return ProbeResult("gemini", "PASS" if ok else "FAIL", (time.perf_counter()-start)*1000, detail, "https://ai.google.dev/gemini-api")
    except Exception as exc:
        return ProbeResult("gemini", "FAIL", (time.perf_counter()-start)*1000, _redact_provider_detail(f"{type(exc).__name__}: {exc}"), "https://ai.google.dev/gemini-api")
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def probe_ai_provider_chain() -> ProbeResult:
    """Exercise the same configured provider failover used by live analysis.

    This is an explicit user-triggered connectivity test. It sends one small,
    non-market prompt through the real router, which tries configured providers
    in order and reports the first success plus any preceding provider errors.
    API credentials are never included in the returned diagnostics.
    """
    try:
        import ai_router
        configuration = ai_router.provider_status()
        if int(configuration.get("ready_count", 0) or 0) < 1:
            return ProbeResult(
                "ai_provider_chain", "SKIP", None,
                "No external AI provider is configured; save at least one API key first.",
                "https://github.com/mohsen-mozafari/Nova-",
            )
        started = time.perf_counter()
        result = ai_router.get_opinion(
            "__NOVA_CONNECTION_TEST__",
            {
                "symbol": "__NOVA_CONNECTION_TEST__",
                "as_of": datetime.now(timezone.utc).isoformat(),
                "market_snapshot": {"test": "API connectivity only; no market signal or trade"},
            },
        )
        latency = (time.perf_counter() - started) * 1000.0
        attempts = result.get("attempts") if isinstance(result, dict) else []
        compact_attempts = []
        for item in attempts or []:
            if not isinstance(item, dict):
                continue
            row = {
                "provider": str(item.get("provider") or "AI"),
                "status": str(item.get("status") or "unknown"),
            }
            error = item.get("error") or item.get("reason")
            if error:
                row["detail"] = ai_router._redact_provider_error(error)
            compact_attempts.append(row)
        if isinstance(result, dict) and result.get("status") == "success":
            provider = str(result.get("provider_label") or result.get("provider") or "AI")
            model = str(result.get("model") or "")
            detail = f"provider={provider}; model={model}; fallback={bool(result.get('fallback'))}; attempts={json.dumps(compact_attempts, ensure_ascii=False)}"
            return ProbeResult("ai_provider_chain", "PASS", latency, detail, "https://github.com/mohsen-mozafari/Nova-")
        error = ai_router._redact_provider_error(
            (result or {}).get("error") or "All configured AI providers returned no valid answer."
        )
        detail = f"{error}; attempts={json.dumps(compact_attempts, ensure_ascii=False)}"
        return ProbeResult("ai_provider_chain", "FAIL", latency, detail, "https://github.com/mohsen-mozafari/Nova-")
    except Exception as exc:
        try:
            from ai_router import _redact_provider_error
            detail = _redact_provider_error(f"{type(exc).__name__}: {exc}")
        except Exception:
            detail = f"{type(exc).__name__}: {exc}"[:700]
        return ProbeResult("ai_provider_chain", "FAIL", None, detail, "https://github.com/mohsen-mozafari/Nova-")


def run_live_smoke(*, include_gemini=True, timeout=8.0) -> dict[str, Any]:
    """Run read-only market probes and, on request, the actual external AI failover chain."""
    results = []
    results.extend(probe_nobitex_rest(timeout=timeout))
    results.append(probe_nobitex_websocket(timeout=timeout))
    results.extend(probe_iran_funds())
    results.extend([probe_gdelt(timeout=timeout), probe_newsapi(timeout=timeout), probe_macro_calendar(timeout=timeout)])
    if include_gemini:
        results.append(probe_ai_provider_chain())
    counts = {s: sum(1 for r in results if r.status == s) for s in ("PASS", "WARN", "FAIL", "SKIP")}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "READ_ONLY_LIVE_SMOKE",
        "no_orders": True,
        "results": [r.to_dict() for r in results],
        "counts": counts,
        "ready_for_readonly_shadow": counts["FAIL"] == 0,
    }


if __name__ == "__main__":
    print(json.dumps(run_live_smoke(), ensure_ascii=False, indent=2))
