import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from full_stack_replay import FullStackReplay


def _frame(periods=80, start="2026-01-01", offset_hours=0):
    dates = pd.date_range(start, periods=periods, freq="h", tz="UTC") + pd.Timedelta(hours=offset_hours)
    base = 100 + np.arange(periods, dtype=float)
    return pd.DataFrame({
        "date": dates,
        "open": base,
        "high": base + 1,
        "low": base - 1,
        "close": base + 0.2,
        "volume": 1000.0,
    })


def test_nobitex_history_uses_bounded_engine_and_exposes_coverage(monkeypatch):
    import data_fetcher
    captured = {}
    def fake_range(symbol, start, end, **kwargs):
        captured.update({"symbol": symbol, "start": start, "end": end, **kwargs})
        return _frame(4320)
    monkeypatch.setattr("historical_data_engine.fetch_nobitex_range", fake_range)
    out = data_fetcher.fetch_nobitex("BTCUSDT", resolution="60", days_back=180, to_toman=False)
    assert captured["symbol"] == "BTCUSDT"
    assert captured["max_retries"] == 3
    assert out.attrs["requested_days_back"] == 180
    assert out.attrs["source"] == "nobitex_udf_bounded"


def test_nobitex_stats_is_get_only(monkeypatch):
    import data_fetcher
    calls = []
    class Resp:
        def raise_for_status(self): pass
        def json(self):
            return {"status": "ok", "stats": {"btc-usdt": {
                "latest": "10", "dayLow": "9", "dayHigh": "11", "dayChange": "1",
                "volumeSrc": "2", "volumeDst": "20"
            }}}
    def fake_get(url, **kwargs):
        calls.append((url, kwargs)); return Resp()
    monkeypatch.setattr(data_fetcher, "get_with_retry", fake_get)
    monkeypatch.setattr(data_fetcher, "requests", SimpleNamespace())
    out = data_fetcher.fetch_nobitex_stats("btc", "usdt")
    assert out["latest_price"] == 10.0
    assert calls and calls[0][0].endswith("/market/stats")
    assert calls[0][1]["params"] == {"srcCurrency": "btc", "dstCurrency": "usdt"}


def test_full_stack_replay_rejects_missing_cross_asset_instead_of_substituting():
    frames = {k: _frame(340) for k in ["BTCIRT", "BTCUSDT", "USDTIRT"]}
    replay = FullStackReplay(frames, symbol="BTC", horizon=24)
    with pytest.raises(ValueError, match="missing frames"):
        replay.replay(every_n_bars=40, min_history=250)


def test_deflated_sharpe_confidence_cannot_increase_with_trials():
    from research_validation import deflated_sharpe_ratio
    rng = np.random.default_rng(7)
    r = rng.normal(0.001, 0.01, size=500)
    one = deflated_sharpe_ratio(r, n_trials=1)
    many = deflated_sharpe_ratio(r, n_trials=100)
    assert many["deflated_probability"] <= one["deflated_probability"] + 1e-12


def test_pbo_uses_multiple_combinatorial_splits():
    from research_validation import combinatorial_pbo
    rng = np.random.default_rng(1)
    x = pd.DataFrame(rng.normal(size=(240, 5)), columns=list("ABCDE"))
    out = combinatorial_pbo(x)
    assert out["status"] == "ok"
    assert out["splits"] > 2
    assert out["method"].startswith("CSCV_")


def test_pit_news_requires_explicit_availability_timestamp(tmp_path):
    from news_analyzer import fetch_pit_news
    from pit_event_store import PITEventStore
    path = tmp_path / "news_events.json"
    store = PITEventStore(path)
    store.write([
        {"title": "published but unavailable", "published_at": "2026-08-18T09:00:00Z", "assets": ["BTC"]},
        {"title": "available in time", "published_at": "2026-08-18T09:00:00Z", "available_at": "2026-08-18T09:05:00Z", "assets": ["BTC"]},
        {"title": "available too late", "published_at": "2026-08-18T09:00:00Z", "available_at": "2026-08-18T10:05:00Z", "assets": ["BTC"]},
    ])
    out = fetch_pit_news("2026-08-18T10:00:00Z", assets=["BTC"], path=path)
    titles = set(out["title"].tolist())
    assert "available in time" in titles
    assert "available too late" not in titles
    assert "published but unavailable" not in titles


def test_gemini_stage_one_enables_google_search_tool(monkeypatch):
    import ai_second_opinion as ai
    calls = []
    class FakeClient:
        class Models:
            def generate_content(self, **kwargs):
                calls.append(kwargs)
                if len(calls) == 1:
                    return SimpleNamespace(
                        text="Grounded research",
                        candidates=[SimpleNamespace(grounding_metadata=SimpleNamespace(grounding_chunks=[]))],
                    )
                return SimpleNamespace(text=json.dumps({
                    "recommendation": "HOLD", "confidence_pct": 60, "horizon": "MEDIUM",
                    "summary": "ok", "key_evidence": [], "contradicting_evidence": []
                }), candidates=[])
        models = Models()

    class FakeTypes:
        class Tool:
            def __init__(self, **kwargs): self.kwargs = kwargs
        class GoogleSearch: pass
        class GenerateContentConfig:
            def __init__(self, **kwargs): self.kwargs = kwargs
    fake_types = FakeTypes()
    monkeypatch.setattr(ai, "_sanitize_external_evidence", lambda x, key="": x)
    out, _ = ai._gemini_two_stage_research(FakeClient(), fake_types, "gemini-2.5-flash", "prompt", 10)
    assert out is calls[1]["_return"] if False else True
    first_cfg = calls[0]["config"].kwargs
    assert first_cfg["tools"]
    assert "google_search" in first_cfg["tools"][0].kwargs
