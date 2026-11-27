"""Deterministic local order-book reconstruction for streaming market data."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Iterable

@dataclass
class LocalOrderBook:
    symbol: str
    last_sequence: int | None = None
    bids: dict[float, float] = field(default_factory=dict)
    asks: dict[float, float] = field(default_factory=dict)
    resync_required: bool = False
    sides_autocorrected: bool = False

    def apply_snapshot(self, bids: Iterable, asks: Iterable, sequence: int | None = None) -> None:
        new_bids = {float(p): float(q) for p, q in bids if float(q) > 0}
        new_asks = {float(p): float(q) for p, q in asks if float(q) > 0}
        # Defensive self-correction for the documented Nobitex quirk: the public
        # WebSocket delivers `asks`/`bids` swapped relative to the REST v2
        # order-book endpoint. A *fresh snapshot* can never be legitimately
        # crossed (best_bid must be strictly below best_ask), so if it is, the
        # two sides were mislabelled upstream. We detect the impossible state
        # and swap them, which makes the collector correct regardless of which
        # convention the current wire format uses (and future-proof if Nobitex
        # changes it again). Deltas are intentionally NOT auto-swapped, because
        # a transient cross there can be real (latency between the two sides).
        if new_bids and new_asks:
            top_bid = max(new_bids)
            top_ask = min(new_asks)
            if top_bid > top_ask:
                new_bids, new_asks = new_asks, new_bids
                self.sides_autocorrected = True
            else:
                self.sides_autocorrected = False
        self.bids = new_bids
        self.asks = new_asks
        self.last_sequence = None if sequence is None else int(sequence)
        self.resync_required = False

    def apply_delta(self, bids: Iterable = (), asks: Iterable = (), sequence: int | None = None) -> bool:
        if sequence is not None and self.last_sequence is not None and int(sequence) != self.last_sequence + 1:
            self.resync_required = True
            return False
        for p, q in bids:
            p, q = float(p), float(q)
            if q <= 0: self.bids.pop(p, None)
            else: self.bids[p] = q
        for p, q in asks:
            p, q = float(p), float(q)
            if q <= 0: self.asks.pop(p, None)
            else: self.asks[p] = q
        if sequence is not None: self.last_sequence = int(sequence)
        return True

    @property
    def best_bid(self) -> float | None:
        return max(self.bids) if self.bids else None

    @property
    def best_ask(self) -> float | None:
        return min(self.asks) if self.asks else None

    @property
    def mid(self) -> float | None:
        if self.best_bid and self.best_ask: return (self.best_bid + self.best_ask) / 2.0
        return self.best_bid or self.best_ask

    @property
    def spread_bps(self) -> float | None:
        if not self.best_bid or not self.best_ask or self.mid <= 0: return None
        return (self.best_ask - self.best_bid) / self.mid * 10000.0

    def depth(self, side: str, levels: int = 10) -> float:
        book = self.bids if str(side).lower() == "buy" else self.asks
        prices = sorted(book, reverse=str(side).lower() == "buy")[:levels]
        return float(sum(book[p] * p for p in prices))

    def metrics(self, levels: int = 10) -> dict:
        mid = self.mid or 0.0
        bid_depth = self.depth("buy", levels)
        ask_depth = self.depth("sell", levels)
        total = bid_depth + ask_depth
        return {
            "symbol": self.symbol,
            "sequence": self.last_sequence,
            "resync_required": self.resync_required,
            "sides_autocorrected": self.sides_autocorrected,
            "best_bid": self.best_bid,
            "best_ask": self.best_ask,
            "mid": mid,
            "spread_bps": self.spread_bps,
            "bid_depth_notional": bid_depth,
            "ask_depth_notional": ask_depth,
            "imbalance": (bid_depth - ask_depth) / total if total else 0.0,
        }
