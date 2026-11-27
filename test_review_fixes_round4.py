"""Regression tests for the round-4 review fixes.

Covers four concrete issues raised in the external review:

  1. news_analyzer.score_text_sentiment routed Persian text through the
     English-only VADER lexicon, which reported a misleading ~0.0 (neutral)
     for strongly directional Persian headlines. Persian text must now be
     scored with the dedicated Persian phrase counter.
  2. The Nobitex public WebSocket delivers `asks`/`bids` swapped relative to
     the REST v2 order-book. A fresh snapshot that is crossed (best_bid >
     best_ask) is physically impossible and must be auto-corrected so that
     order-book imbalance does not silently flip sign.
  3. ai_router persisted `time.monotonic()` to disk and compared it across
     process restarts, where the monotonic epoch is meaningless. The persisted
     "last call" timestamp must be wall-clock time.time().
  4. verify_fixes.py used to emit false failures; it is now a thin shim over
     pytest (smoke-checked here only for importability, not executed to avoid
     recursive pytest invocation).
"""
import json
import time
from datetime import datetime, timezone
from pathlib import Path


# ---------------------------------------------------------------- 1. Persian sentiment
def test_persian_bullish_headline_scores_positive():
    from news_analyzer import score_text_sentiment
    s = score_text_sentiment("طلا رشد کرد و بازار تقویت شد")
    assert s > 0.0, f"Persian bullish text should be positive, got {s}"


def test_persian_bearish_headline_scores_negative():
    from news_analyzer import score_text_sentiment
    s = score_text_sentiment("سقوط قیمت و بحران در بازار")
    assert s < 0.0, f"Persian bearish text should be negative, got {s}"


def test_persian_negation_flips_polarity():
    from news_analyzer import score_text_sentiment
    assert score_text_sentiment("رشد") > 0.0
    assert score_text_sentiment("بدون رشد") < 0.0  # negated -> bearish


def test_english_headline_still_uses_vader_finance_lexicon():
    from news_analyzer import score_text_sentiment
    # This is the exact bias case the finance lexicon fixes: raw VADER scores
    # this 0.0; with the additions it must be clearly positive.
    s = score_text_sentiment("bitcoin surge rally breakout bullish")
    assert s > 0.2, f"English bullish crypto text should be positive, got {s}"


def test_persian_without_directional_phrase_is_neutral_not_false_english():
    from news_analyzer import score_text_sentiment
    # Persian text with no known directional phrase and no Latin letters must
    # stay neutral rather than being handed to the English lexicon.
    s = score_text_sentiment("گزارش بازار امروز منتشر شد")
    assert s == 0.0, f"Non-directional Persian text should be neutral, got {s}"


# ---------------------------------------------------------------- 2. Order-book side swap
def test_orderbook_snapshot_correct_sides_untouched():
    from orderbook_engine import LocalOrderBook
    b = LocalOrderBook("BTCUSDT")
    b.apply_snapshot(bids=[[100, 1], [99, 2]], asks=[[101, 1], [102, 2]])
    assert b.best_bid == 100 and b.best_ask == 101
    assert b.sides_autocorrected is False


def test_orderbook_snapshot_swapped_sides_autocorrected():
    from orderbook_engine import LocalOrderBook
    b = LocalOrderBook("BTCUSDT")
    # Mislabelled/crossed snapshot: the "bids" argument actually carries the ask
    # side (higher prices) and vice-versa, as the Nobitex WS quirk would deliver.
    b.apply_snapshot(bids=[[101, 1], [102, 2]], asks=[[100, 1], [99, 2]])
    assert b.best_bid == 100, "bid side must be the lower-priced side after correction"
    assert b.best_ask == 101, "ask side must be the higher-priced side after correction"
    assert b.sides_autocorrected is True
    assert b.metrics()["sides_autocorrected"] is True


def test_orderbook_imbalance_sign_consistent_after_correction():
    from orderbook_engine import LocalOrderBook
    # Heavier true bid side. Even if delivered swapped, the corrected imbalance
    # must reflect the real (positive) buy-side pressure.
    correct = LocalOrderBook("X")
    correct.apply_snapshot(bids=[[100, 10]], asks=[[101, 1]])
    swapped = LocalOrderBook("X")
    swapped.apply_snapshot(bids=[[101, 1]], asks=[[100, 10]])
    assert correct.metrics()["imbalance"] > 0
    # Same economic state delivered swapped -> same sign after auto-correction.
    assert swapped.metrics()["imbalance"] > 0


def test_orderbook_delta_cross_not_autoswapped():
    from orderbook_engine import LocalOrderBook
    b = LocalOrderBook("X")
    b.apply_snapshot(bids=[[100, 1]], asks=[[101, 1]], sequence=1)
    # A transient crossing delta is left as-is (not swapped); only snapshots are
    # auto-corrected. This just asserts the delta path does not raise / swap.
    b.apply_delta(bids=[[102, 1]], asks=[], sequence=2)
    assert 102 in b.bids


# ---------------------------------------------------------------- 3. ai_router wall clock
def test_ai_router_uses_wall_clock_for_persisted_last(tmp_path, monkeypatch):
    import ai_router
    state = tmp_path / "ai_usage.json"
    monkeypatch.setattr(ai_router, "STATE", state)
    monkeypatch.setattr(ai_router, "ALLOW_EXTERNAL_AI", True)
    monkeypatch.setattr(ai_router, "AI_MAX_REQUESTS_PER_DAY", 100)
    monkeypatch.setattr(ai_router, "AI_MIN_INTERVAL_SECONDS", 2.0)

    # Simulate a "last call" persisted by a previous process 10 minutes ago in
    # wall-clock time. gap >> interval, so the guard must NOT sleep.
    day = datetime.now(timezone.utc).date().isoformat()
    state.write_text(json.dumps({"day": day, "count": 1, "last": time.time() - 600}))

    t0 = time.time()
    ai_router.guard_external_call()
    elapsed = time.time() - t0
    assert elapsed < 1.0, f"large gap should not trigger a sleep, slept {elapsed}s"

    saved = json.loads(state.read_text())
    # The new "last" must be a wall-clock timestamp (~now), not a tiny monotonic value.
    assert abs(time.time() - float(saved["last"])) < 2.0
    assert float(saved["last"]) > 1_000_000_000  # clearly a unix epoch, not monotonic()


def test_ai_router_negative_gap_is_conservative(tmp_path, monkeypatch):
    import ai_router
    state = tmp_path / "ai_usage.json"
    monkeypatch.setattr(ai_router, "STATE", state)
    monkeypatch.setattr(ai_router, "ALLOW_EXTERNAL_AI", True)
    monkeypatch.setattr(ai_router, "AI_MAX_REQUESTS_PER_DAY", 100)
    monkeypatch.setattr(ai_router, "AI_MIN_INTERVAL_SECONDS", 0.2)

    # "last" in the FUTURE (clock moved backwards). gap<0 must be clamped to 0
    # and the throttle should still apply the min interval rather than skipping.
    day = datetime.now(timezone.utc).date().isoformat()
    state.write_text(json.dumps({"day": day, "count": 1, "last": time.time() + 5_000}))

    t0 = time.time()
    ai_router.guard_external_call()
    elapsed = time.time() - t0
    assert elapsed >= 0.2 - 0.05, f"negative gap should still throttle, slept {elapsed}s"


# ---------------------------------------------------------------- 4. verify_fixes shim
def test_verify_fixes_is_importable_shim():
    import importlib
    mod = importlib.import_module("verify_fixes")
    assert hasattr(mod, "main"), "verify_fixes should expose a main() that runs pytest"
