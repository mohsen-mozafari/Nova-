import numpy as np, pandas as pd

def test_point_in_time_store_respects_available_at(tmp_path, monkeypatch):
    import point_in_time_store as pit
    monkeypatch.setattr(pit, "PIT_DATA_DIR", tmp_path)
    pit.append_event("news", {"x": 1}, event_time="2026-01-01T10:00:00Z", ingestion_time="2026-01-01T10:01:00Z", available_at="2026-01-01T10:05:00Z")
    assert pit.iter_asof("news", "2026-01-01T10:04:00Z") == []
    assert len(pit.iter_asof("news", "2026-01-01T10:05:00Z")) == 1

def test_reliability_metrics():
    from research_validation import reliability_table, expected_calibration_error
    y=np.array([0,0,1,1]); p=np.array([.1,.2,.8,.9])
    assert reliability_table(y,p)
    assert expected_calibration_error(y,p) < .2

def test_execution_estimate_is_side_aware():
    from execution_simulator import estimate_fill
    buy=estimate_fill("BUY",100,bid=99,ask=101,slippage_bps=10)
    sell=estimate_fill("SELL",100,bid=99,ask=101,slippage_bps=10)
    assert buy.expected_fill_price > 100 and sell.expected_fill_price < 100

def test_news_intelligence_extracts_event():
    from news_intelligence import normalize_article
    x=normalize_article({"title":"Fed cuts rates"})
    assert "rates" in x["event_types"] and x["sentiment"] > 0
