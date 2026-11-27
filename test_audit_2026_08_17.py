"""Regression tests for the 2026-08-17 full-project audit.

Each test drives a *real* function with realistic input and asserts a *business*
behavior (per the project's "don't trust tests blindly" rule), not the presence
of a string in source. Grouped by the audit stage they defend.
"""
import importlib
import pandas as pd
import pytest


# ---------------------------------------------------------------------------
# Helper: a report object that passes every gate EXCEPT whatever a test breaks.
# ---------------------------------------------------------------------------
def _passing_report(event_risk=...):
    class R:
        symbol = "BTC"
        final_score = 0.8
        time_horizon = "کوتاه‌مدت"
        data_quality = 0.95
        probability_up = 0.90
        factors = []
        metadata = {
            "probability_model": {
                "fitted": True, "calibrated": True, "oos_samples": 120,
                "selection_auc": 0.62, "selection_brier_skill_score": 0.08, "selection_brier": 0.15,
                "edge_vs_baseline": 0.10, "oos_brier": 0.15,
                "drift": {"status": "ok"},
                "production_mode": True, "production_eligible": True, "champion_version": "v1",
                "probability_long_profitable": 0.72, "probability_short_profitable": 0.30,
                "expected_long_net_return_pct": 0.8, "expected_short_net_return_pct": -0.5,
                "profit_model_method": {"long": "test", "exit": "test", "short": "unavailable"},
                "probability_exit_profitable": 0.30,
                "profit_model_oos": {"long": {"oos_samples": 120, "calibrated": True, "oos_ece": 0.01, "oos_brier": 0.15}, "exit": {"oos_samples": 120, "calibrated": True, "oos_ece": 0.01, "oos_brier": 0.15}} ,
            }
        }
    r = R()
    if event_risk is not ...:
        r.metadata["event_risk"] = event_risk
    return r


def test_baseline_report_produces_buy():
    """Sanity: with all gates green and no event risk, the decision is BUY.

    This anchors the fail-closed tests below — it proves the *only* thing the
    later tests change is the event-risk state.
    """
    from decision_engine import make_final_decision
    d = make_final_decision(_passing_report(event_risk={"score": 0.0, "level": "normal", "hits": []}),
                            {"recommendation": "HOLD", "confidence_pct": 0, "horizon": "SHORT"})
    assert d.label == "خرید"
    assert d.risk_gate == "passed"


# ---- Stage 2 / Issue 1: event risk fail-closed ----------------------------
def test_event_risk_exception_blocks_new_trade(monkeypatch):
    """If assess_event_risk raises, NO BUY/SELL may be produced (fail-closed)."""
    import event_risk, decision_engine

    def _boom(*a, **k):
        raise RuntimeError("event engine down")

    monkeypatch.setattr(event_risk, "assess_event_risk", _boom)
    # No event_risk pre-seeded in metadata -> gate must compute it and fail closed.
    d = decision_engine.make_final_decision(
        _passing_report(),  # event_risk absent
        {"recommendation": "BUY", "confidence_pct": 90, "horizon": "SHORT"},
    )
    assert d.label not in {"خرید", "فروش"}
    assert d.risk_gate == "blocked:event_risk_unavailable"


def test_malformed_event_risk_blocks_new_trade():
    """An event-risk dict missing 'score' must be treated as blocking, not 0."""
    from decision_engine import make_final_decision
    d = make_final_decision(
        _passing_report(event_risk={"level": "normal"}),  # no 'score' key
        {"recommendation": "BUY", "confidence_pct": 90, "horizon": "SHORT"},
    )
    assert d.label not in {"خرید", "فروش"}
    assert d.risk_gate == "blocked:event_risk_unavailable"


def test_nan_event_score_blocks_new_trade():
    from decision_engine import make_final_decision
    d = make_final_decision(
        _passing_report(event_risk={"score": float("nan"), "level": "normal"}),
        {"recommendation": "BUY", "confidence_pct": 90, "horizon": "SHORT"},
    )
    assert d.risk_gate == "blocked:event_risk_unavailable"


# ---- Stage 2 / Issue 2: point-in-time replay validation -------------------
def _snapshot(decision_time, news):
    return {"timestamp": decision_time, "symbol": "BTC", "news": news}


def test_replay_rejects_available_after_decision():
    """published_at<=decision but available_at>decision -> leakage, must raise."""
    from historical_replay import HistoricalReplayEngine
    eng = HistoricalReplayEngine(analyzer=lambda s: "HOLD")
    snap = _snapshot(
        "2025-06-01T10:00:00Z",
        [{"title": "x", "published_at": "2025-06-01T09:00:00Z",
          "available_at": "2025-06-01T12:00:00Z"}],  # available later
    )
    with pytest.raises(ValueError, match="point-in-time leakage|leakage"):
        list(eng.run([snap]))


def test_replay_rejects_ingested_after_decision():
    from historical_replay import HistoricalReplayEngine
    eng = HistoricalReplayEngine(analyzer=lambda s: "HOLD")
    snap = _snapshot(
        "2025-06-01T10:00:00Z",
        [{"title": "x", "published_at": "2025-06-01T09:00:00Z",
          "ingested_at": "2025-06-01T15:00:00Z"}],
    )
    with pytest.raises(ValueError):
        list(eng.run([snap]))


def test_replay_accepts_fully_past_record():
    from historical_replay import HistoricalReplayEngine
    eng = HistoricalReplayEngine(analyzer=lambda s: "HOLD")
    snap = _snapshot(
        "2025-06-01T10:00:00Z",
        [{"title": "x", "published_at": "2025-06-01T09:00:00Z",
          "available_at": "2025-06-01T09:05:00Z",
          "ingested_at": "2025-06-01T09:06:00Z", "event_time": "2025-06-01T08:00:00Z"}],
    )
    out = list(eng.run([snap]))
    assert len(out) == 1


# ---- Stage 2 / Issue 3: Gemini/live-search disabled in historical mode -----
def test_gemini_hard_fails_in_historical_mode(monkeypatch):
    """Live Gemini must be architecturally unreachable under historical_mode()."""
    import ai_second_opinion
    from runtime_config import historical_mode
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")  # would otherwise pass the key check
    with historical_mode():
        with pytest.raises(ai_second_opinion.HistoricalModeViolation):
            ai_second_opinion.get_independent_ai_opinion("BTC", evidence={"symbol": "BTC"})


def test_replay_engine_activates_historical_mode():
    """The replay engine itself must switch on the guard while running."""
    import runtime_config
    from historical_replay import HistoricalReplayEngine
    seen = {}

    def analyzer(snap):
        seen["historical"] = runtime_config.is_historical_mode()
        return "HOLD"

    eng = HistoricalReplayEngine(analyzer=analyzer)
    eng.run([_snapshot("2025-06-01T10:00:00Z", [])])
    assert seen["historical"] is True
    # And it is restored afterwards.
    assert runtime_config.is_historical_mode() is False


# ---- Stage 2 / Issue 4: news decay uses decision time ----------------------
def test_decay_reference_defaults_and_explicit():
    from news_analyzer import _decay_reference_time
    ts = _decay_reference_time("2025-06-01T10:00:00Z")
    assert ts == pd.Timestamp("2025-06-01T10:00:00Z")


def test_decay_reference_refuses_now_in_historical_mode():
    import news_analyzer
    from runtime_config import historical_mode
    with historical_mode():
        with pytest.raises(ValueError):
            news_analyzer._decay_reference_time(None)  # no as_of -> must refuse


def test_news_event_score_depends_on_decision_time():
    """Same articles, two decision times -> different decayed score.

    Exponential-decay weight *ratios* between two items are invariant to the
    reference time, EXCEPT at the age<=0 clamp. So we place one article's
    publish time between the two decision times: at the earlier as_of it is
    'future' (weight clamped to 1), at the later as_of it has decayed. This is
    exactly the historical-vs-now distinction the fix protects.
    """
    from news_analyzer import news_event_score
    df = pd.DataFrame([
        {"title": "central bank buys gold reserves surge", "description": "",
         "source": "Reuters", "published_at": "2025-06-01T12:00:00Z"},
        {"title": "market crash hack exploit breach", "description": "",
         "source": "Reuters", "published_at": "2025-06-01T06:00:00Z"},
    ])
    early = news_event_score(df, as_of="2025-06-01T09:00:00Z")["score"]
    late = news_event_score(df, as_of="2025-06-02T09:00:00Z")["score"]
    assert early != late


# ---- Stage 3: champion artifact integrity ----------------------------------
def _fit_direction_model():
    from sklearn.linear_model import LogisticRegression
    import numpy as np
    X = np.random.RandomState(0).randn(60, 3)
    y = (X[:, 0] + 0.1 * np.random.RandomState(1).randn(60) > 0).astype(int)
    return LogisticRegression().fit(X, y)


def _good_candidate_meta():
    return {
        "horizon": 24, "oos_samples": 120, "calibrated": True,
        "edge_vs_baseline": 0.10, "oos_brier": 0.15, "oos_accuracy": 0.62,
        "selection_edge_vs_baseline": 0.10, "selection_brier": 0.15, "selection_accuracy": 0.62, "selection_auc": 0.62, "selection_brier_skill_score": 0.08,
        "drift": {"status": "ok", "mean_psi": 0.0},
        "feature_cols": ["f0", "f1", "f2"],
    }


def test_promotion_requires_loadable_artifacts(tmp_path, monkeypatch):
    import model_registry as mr
    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)

    meta = _good_candidate_meta()
    version = mr.register("BTC", 24, meta, artifacts={"direction": _fit_direction_model()})
    promo = mr.promote_candidate(version, meta, symbol="BTC", horizon=24)
    assert promo["promoted"] is True, promo["reasons"]

    champ = mr.load_champion("BTC", 24)
    assert champ and champ["champion_version"] == version
    assert champ.get("artifact_sha256", {}).get("direction")  # hash recorded


def test_promotion_blocked_without_artifacts(tmp_path, monkeypatch):
    import model_registry as mr
    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)
    meta = _good_candidate_meta()  # metrics fine, but no artifacts registered
    version = mr.register("ETH", 24, meta, artifacts=None)
    promo = mr.promote_candidate(version, meta, symbol="ETH", horizon=24)
    assert promo["promoted"] is False
    assert "missing_artifacts" in promo["reasons"]


def test_promotion_blocked_when_artifact_file_deleted(tmp_path, monkeypatch):
    import model_registry as mr
    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)
    meta = _good_candidate_meta()
    version = mr.register("XRP", 24, meta, artifacts={"direction": _fit_direction_model()})
    # Simulate a corrupted/incomplete save by deleting the artifact file.
    for p in (tmp_path / "artifacts").glob("*.joblib"):
        p.unlink()
    promo = mr.promote_candidate(version, meta, symbol="XRP", horizon=24)
    assert promo["promoted"] is False
    assert any(r.startswith("artifact_missing") or r == "direction_artifact_unloadable"
               for r in promo["reasons"])


def test_promotion_blocked_on_horizon_mismatch(tmp_path, monkeypatch):
    import model_registry as mr
    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)
    meta = _good_candidate_meta()
    meta["horizon"] = 2  # metadata says 2 ...
    version = mr.register("BTC", 2, meta, artifacts={"direction": _fit_direction_model()})
    promo = mr.promote_candidate(version, meta, symbol="BTC", horizon=30)  # ... promotes as 30
    assert promo["promoted"] is False
    assert "horizon_mismatch" in promo["reasons"]


def test_artifact_path_traversal_rejected(tmp_path, monkeypatch):
    import model_registry as mr
    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)
    reasons = mr.verify_champion_artifacts(
        {"_artifact_paths": {"direction": "../../etc/passwd"}, "horizon": 24,
         "feature_cols": ["f0"]},
        symbol="BTC", horizon=24,
    )
    assert "artifact_path_escape" in reasons


# ---- Stage 5 / C: freshness is decision-time relative in historical mode ----
def _old_ohlcv():
    dates = pd.date_range("2025-06-01", periods=200, freq="h", tz="UTC")
    import numpy as np
    close = 100 + np.arange(200) * 0.1
    return pd.DataFrame({
        "date": dates, "open": close, "high": close + 1,
        "low": close - 1, "close": close, "volume": 1000.0,
    })


def test_freshness_not_penalized_in_historical_mode():
    """Old (2025) data must not score ~0 freshness against a 2026 wall clock."""
    from market_quality import evaluate_ohlcv_quality
    from runtime_config import historical_mode
    live = evaluate_ohlcv_quality(_old_ohlcv(), market="crypto")
    with historical_mode():
        hist = evaluate_ohlcv_quality(_old_ohlcv(), market="crypto")
    # Live view sees very old data -> low freshness; historical view references
    # the last bar -> full freshness.
    assert hist.freshness > live.freshness
    assert hist.freshness >= 0.99


def test_freshness_respects_explicit_as_of():
    from market_quality import evaluate_ohlcv_quality
    q = evaluate_ohlcv_quality(_old_ohlcv(), market="crypto",
                               as_of="2025-06-09T08:00:00Z")  # ~1h after last bar
    # If as_of were ignored (wall-clock 2026), freshness would be ~0. A high
    # value proves the explicit decision time is used.
    assert q.freshness > 0.5


def test_feature_age_zero_in_historical_mode():
    from feature_store import FeatureRecord
    from runtime_config import historical_mode
    rec = FeatureRecord(name="x", value=1.0, feature_time="2025-06-01T00:00:00Z",
                        available_at="2025-06-01T00:00:00Z")
    assert rec.age_seconds > 0  # live: genuinely old
    with historical_mode():
        assert rec.age_seconds == 0.0  # historical: neutral


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-v"]))
