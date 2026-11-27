import pandas as pd
import pytest

from event_study import run_event_study
from portfolio_allocator import allocate
from provider_arbiter import ProviderResult, choose, disagreement_bps
from research_governance import holdout_integrity
from execution_simulator import estimate_fill
from historical_data_engine import fetch_nobitex_range


def _px():
    d = pd.date_range("2026-01-01", periods=40, freq="h", tz="UTC")
    close = [100+i for i in range(40)]
    return pd.DataFrame({"date": d, "open": close, "high": [x+1 for x in close], "low": [x-1 for x in close], "close": close, "volume": 1.0})


def test_event_study_is_pit_and_forward_only():
    out = run_event_study([{"event_time": "2026-01-01T05:30:00Z", "available_at": "2026-01-01T05:30:00Z"}], _px(), horizons=(1, 4))
    assert out.matched_count == 1
    assert out.horizon_bars[1] == 1 and out.horizon_bars[4] == 1
    assert out.mean_return_pct[1] > 0


def test_allocator_caps_weights_and_rejects_spot_short():
    out = allocate([
        {"symbol": "BTC", "recommendation": "BUY", "expected_net_return_pct": 3, "volatility_pct": 2, "liquidity_score": 1, "probability": .7},
        {"symbol": "ETH", "recommendation": "SELL", "expected_net_return_pct": -3, "volatility_pct": 2, "liquidity_score": 1, "probability": .3},
    ], max_weight=.35, allow_short=False)
    assert "BTC" in out["weights"] and "ETH" not in out["weights"]
    assert out["weights"]["BTC"]["weight"] <= .35


def test_provider_arbiter_rejects_large_disagreement():
    a = _px(); b = a.copy(); b[["open","high","low","close"]] *= 1.10
    assert disagreement_bps(a, b) > 500
    with pytest.raises(ValueError):
        choose([ProviderResult("a", a, .9), ProviderResult("b", b, .9)], max_disagreement_bps=500)


def test_holdout_integrity_is_explicit():
    assert holdout_integrity(locked=False, dataset_hash=None).passed is False
    assert holdout_integrity(locked=True, dataset_hash="abc", expected_hash="abc").passed is True


def test_execution_fee_is_in_total_cost():
    no_fee = estimate_fill("BUY", 100, slippage_bps=0, fee_bps=0)
    fee = estimate_fill("BUY", 100, slippage_bps=0, fee_bps=20)
    assert fee.fee_cost_pct == 0.2
    assert fee.total_cost_pct > no_fee.total_cost_pct


def test_nobitex_window_math_is_safe(monkeypatch):
    import historical_data_engine as hde
    class Resp:
        def raise_for_status(self): pass
        def json(self):
            ts = list(range(0, 500*60*60, 60*60))
            return {"s": "ok", "t": ts, "o": [1]*len(ts), "h": [1.1]*len(ts), "l": [.9]*len(ts), "c": [1]*len(ts), "v": [1]*len(ts)}
    monkeypatch.setattr(hde, "get_with_retry", lambda *a, **k: Resp())
    df = fetch_nobitex_range("BTCUSDT", "2026-01-01", "2026-01-10", resolution="60", chunk_days=60, sleep_seconds=0, resume=False)
    assert len(df) >= 500
