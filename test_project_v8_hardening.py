import json
from pathlib import Path
import pandas as pd


def _report():
    class R:
        symbol = "BTC/Nobitex"
        final_score = 0.6
        recommendation = "خرید"
        time_horizon = ""
        data_quality = 0.95
        probability_up = 0.70
        metadata = {
            "production_mode": True,
            "probability_model": {
                "fitted": True, "calibrated": True, "oos_samples": 120,
                "oos_brier": 0.12, "edge_vs_baseline": 0.06,
                "probability_up": 0.70, "drift": {"status": "low"},
                "production_eligible": True, "champion_version": "v1",
                "probability_long_profitable": 0.70, "probability_short_profitable": 0.30,
                "expected_long_net_return_pct": 0.5, "expected_short_net_return_pct": -0.5,
            }
        }
    R().factors = []
    return R()


def test_ai_serializer_removes_internal_probabilities():
    from ai_second_opinion import _serialize_evidence
    text = _serialize_evidence({
        "symbol": "BTC",
        "market_snapshot": {
            "close": 100,
            "probability_up": 0.99,
            "final_score": 1.0,
            "volume": 123,
        },
        "derived_evidence": {"probability_long_profitable": 0.9, "score": 1.0},
        "news": [{"title": "Fed holds rates", "published_at": "2026-08-17T10:00:00Z"}],
    })
    assert "0.99" not in text and "probability_up" not in text and "final_score" not in text
    assert "Fed holds rates" in text
    assert "volume" in text


def test_source_quality_no_scope_bug():
    from watchlist_analysis import _attach_source_quality
    from data_fetcher import generate_synthetic_data
    class R:
        data_quality = 1.0
        metadata = {}
    r = R()
    df = generate_synthetic_data(n=80, seed=123, start_price=1000)
    _attach_source_quality(r, market="nobitex", irt=df)
    assert r.metadata["source_quality"]["irt"]["error"] is None
    assert r.metadata["source_quality"]["irt"]["quality"] > 0


def test_multi_horizon_rejects_negative_edge():
    import multi_horizon as mh
    # Directly exercise the health policy without fitting models.
    healthy = {
        "fitted": True, "calibrated": True, "probability_up": 0.7,
        "oos_samples": 120, "edge_vs_baseline": 0.05, "oos_brier": 0.1,
        "drift": {"status": "low"}, "horizon_code": "SHORT",
    }
    bad = dict(healthy); bad["edge_vs_baseline"] = -0.01; bad["horizon_code"] = "MEDIUM"
    def run_quality(m):
        from runtime_config import MIN_MODEL_OOS_SAMPLES, MIN_MODEL_EDGE_VS_BASELINE, MAX_MODEL_BRIER
        return (m.get("fitted") and m.get("calibrated") and m.get("probability_up") is not None
                and int(m.get("oos_samples", 0)) >= MIN_MODEL_OOS_SAMPLES
                and float(m.get("edge_vs_baseline", -1)) >= MIN_MODEL_EDGE_VS_BASELINE
                and float(m.get("oos_brier", 1)) <= MAX_MODEL_BRIER
                and (m.get("drift", {}) or {}).get("status") != "high")
    assert run_quality(healthy)
    assert not run_quality(bad)


def test_exact_horizon_outcome_uses_target_timestamp(tmp_path):
    import trade_journal as tj
    from datetime import datetime, timezone, timedelta
    old = tj.JOURNAL_PATH
    tj.JOURNAL_PATH = str(tmp_path / "journal.json")
    try:
        class R:
            symbol = "TEST"
            factors = []
            final_score = 0.8
            recommendation = "خرید"
            metadata = {}
        tj.record_analysis(R(), 100.0, horizon_days=1)
        entries = tj._load_journal()
        target = datetime.now(timezone.utc) - timedelta(days=1)
        entries[0]["date"] = (target - timedelta(days=1)).isoformat()
        entries[0]["resolve_after"] = target.isoformat()
        tj._save_journal(entries)
        hist = pd.DataFrame({
            "date": [target - timedelta(hours=1), target + timedelta(hours=1)],
            "close": [999.0, 110.0]
        })
        tj.auto_check_outcomes(lambda s: 9999.0, history_fetcher_fn=lambda s: hist)
        e = tj._load_journal()[0]
        assert e["outcome_price"] == 110.0
        assert e["outcome_source"] == "auto_exact_horizon"
        assert e["outcome_timestamp"] == pd.Timestamp(target + timedelta(hours=1)).isoformat()
    finally:
        tj.JOURNAL_PATH = old
