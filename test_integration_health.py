import json
import types

import integration_health as ih


def test_probe_gemini_skips_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = ih.probe_gemini()
    assert r.status == "SKIP"


def test_probe_newsapi_skips_without_key(monkeypatch):
    monkeypatch.delenv("NEWSAPI_KEY", raising=False)
    r = ih.probe_newsapi()
    assert r.status == "SKIP"


def test_validate_ohlcv_rejects_bad_high():
    import pandas as pd
    df = pd.DataFrame([{
        "date":"2026-01-01T00:00:00Z","open":10,"high":9,"low":8,"close":10,"volume":100
    }])
    try:
        ih._validate_ohlcv(df, "x")
    except ValueError as exc:
        assert "invalid high" in str(exc)
    else:
        raise AssertionError("bad OHLC must fail")


def test_run_live_smoke_is_read_only(monkeypatch):
    monkeypatch.setattr(ih, "probe_nobitex_rest", lambda timeout=8.0: [])
    monkeypatch.setattr(ih, "probe_nobitex_websocket", lambda symbol="BTCUSDT", timeout=8.0: ih.ProbeResult("ws", "PASS"))
    monkeypatch.setattr(ih, "probe_iran_funds", lambda: [])
    monkeypatch.setattr(ih, "probe_gdelt", lambda timeout=8.0: ih.ProbeResult("gdelt", "PASS"))
    monkeypatch.setattr(ih, "probe_newsapi", lambda timeout=8.0: ih.ProbeResult("newsapi", "SKIP"))
    monkeypatch.setattr(ih, "probe_macro_calendar", lambda timeout=8.0: ih.ProbeResult("macro", "PASS"))
    monkeypatch.setattr(ih, "probe_gemini", lambda timeout_seconds=20.0: ih.ProbeResult("gemini", "SKIP"))
    r = ih.run_live_smoke()
    assert r["no_orders"] is True
    assert r["mode"] == "READ_ONLY_LIVE_SMOKE"
    assert r["ready_for_readonly_shadow"] is True

def test_probability_semantics_are_explicit():
    from probability_scorer import probability_semantics
    out = probability_semantics({"probability_up": 0.7, "probability_long_profitable": 0.61})
    assert out["probability_down"] == 0.3
    assert out["probability_long_profitable"] == 0.61
    assert "not a calibrated probability" in out["semantics"]["ensemble_directional_score"]


def test_macro_live_provider_is_blocked_in_historical(monkeypatch):
    import macro_calendar
    monkeypatch.setenv("TRADINGBOT_HISTORICAL_MODE", "1")
    monkeypatch.setenv("TRADINGBOT_MACRO_CALENDAR_URL", "https://example.invalid/calendar")
    try:
        macro_calendar.fetch_live_events()
    except RuntimeError as exc:
        assert "historical mode" in str(exc)
    else:
        raise AssertionError("live macro provider must be blocked in historical mode")


def test_macro_live_provider_normalizes_provenance(monkeypatch):
    import macro_calendar
    class R:
        def raise_for_status(self): pass
        def json(self):
            return {"events":[{"event_time":"2026-09-11T12:00:00Z","event_name":"CPI"}]}
    monkeypatch.setattr("requests.get", lambda *a, **k: R())
    monkeypatch.delenv("TRADINGBOT_HISTORICAL_MODE", raising=False)
    monkeypatch.setenv("TRADINGBOT_MACRO_CALENDAR_URL", "https://example.test/calendar")
    out = macro_calendar.fetch_live_events()
    assert len(out) == 1
    assert out.attrs["source_url"] == "https://example.test/calendar"
    assert "available_at" in out.columns
