import json
from pathlib import Path
from types import SimpleNamespace


def test_model_registry_selects_vintage_as_of_not_current(tmp_path, monkeypatch):
    import model_registry as mr
    monkeypatch.setattr(mr, "MODEL_HISTORY_DIR", tmp_path / "history")
    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)
    current = tmp_path / "BTC_h24_champion.json"
    current.write_text(json.dumps({
        "champion_version": "future-v2",
        "model_available_at": "2026-08-20T12:00:00Z",
        "model_pit": {
            "training_end": "2026-08-20T10:00:00Z",
            "label_end": "2026-08-20T10:00:00Z",
            "model_available_at": "2026-08-20T12:00:00Z",
        },
        "model": {},
    }), encoding="utf-8")
    hist = tmp_path / "history" / "BTC_h24_champion_old.json"
    hist.parent.mkdir(parents=True)
    hist.write_text(json.dumps({
        "champion_version": "old-v1",
        "model_available_at": "2026-08-10T12:00:00Z",
        "model_pit": {
            "training_end": "2026-08-10T10:00:00Z",
            "label_end": "2026-08-10T10:00:00Z",
            "model_available_at": "2026-08-10T12:00:00Z",
        },
        "model": {},
    }), encoding="utf-8")
    got = mr.select_champion_as_of("BTC", 24, "2026-08-15T12:00:00Z")
    assert got["champion_version"] == "old-v1"


def test_legacy_champion_without_pit_vintage_is_blocked_in_replay(tmp_path, monkeypatch):
    import model_registry as mr
    monkeypatch.setattr(mr, "MODEL_HISTORY_DIR", tmp_path / "history")
    monkeypatch.setattr(mr, "MODEL_REGISTRY_DIR", tmp_path)
    current = tmp_path / "BTC_h24_champion.json"
    current.write_text(json.dumps({"champion_version": "legacy", "model": {}}), encoding="utf-8")
    assert mr.score_champion_latest("BTC", 24, __import__("pandas").DataFrame({"date": []}), as_of="2026-01-01T00:00:00Z") is None


def test_ai_can_be_reported_but_not_vote_before_source_calibration(tmp_path, monkeypatch):
    import decision_engine
    monkeypatch.setattr(decision_engine, "TRUST_PATH", tmp_path / "trust.json")
    class R:
        symbol = "X"
        final_score = 0.5
        probability_up = 0.7
        data_quality = 0.99
        time_horizon = "MEDIUM"
        factors = []
        metadata = {"probability_model": {
            "fitted": True, "calibrated": True, "oos_samples": 200,
            "edge_vs_baseline": 0.05, "oos_brier": 0.2, "drift": {"status": "ok"},
            "probability_long_profitable": 0.8, "probability_exit_profitable": 0.8,
            "profit_model_oos": {
                "long": {"oos_samples": 200, "calibrated": True, "oos_brier": 0.2},
                "exit": {"oos_samples": 200, "calibrated": True, "oos_brier": 0.2},
            },
            "expected_long_net_return_pct": 1.0,
            "expected_exit_avoided_loss_pct": 1.0,
        }, "event_risk": {"score": 0.0, "level": "normal", "hits": []}}
    # no persisted source trust => AI is advisory only
    d = decision_engine.make_final_decision(R(), {"status": "success", "recommendation": "SELL", "confidence_pct": 100})
    assert d.ai_available is True
    assert d.source_trust_ai == 0.0
    assert d.ai_score < 0  # raw opinion is still retained for audit
    assert d.risk_gate != "blocked:disagreement"


def test_watchlist_strict_mode_blocks_partial_universe(monkeypatch):
    import watchlist_analysis as w
    monkeypatch.setattr(w, "fetch_usd_index", lambda: w.generate_synthetic_data(20, seed=1))
    monkeypatch.setattr(w, "fetch_usd_irr_proxy", lambda: w.generate_synthetic_data(20, seed=2))
    def fail(*args, **kwargs):
        raise RuntimeError("provider unavailable")
    monkeypatch.setattr(w, "fetch_tse_fund", fail)
    monkeypatch.setattr(w, "_fetch_silver", fail)
    monkeypatch.setattr(w, "fetch_nobitex_dual_watchlist", lambda: {
        "BTCUSDT": w.generate_synthetic_data(20, seed=3), "BTCIRT": w.generate_synthetic_data(20, seed=4),
        "ETHUSDT": w.generate_synthetic_data(20, seed=5), "ETHIRT": w.generate_synthetic_data(20, seed=6),
        "USDTIRT": w.generate_synthetic_data(20, seed=7)})
    try:
        w.analyze_watchlist(use_synthetic=False, use_news=False, use_ai=False, record_to_journal=False,
                            strict_required_assets=True)
    except RuntimeError as exc:
        assert "mandatory watchlist incomplete" in str(exc)
    else:
        raise AssertionError("strict watchlist must fail closed")


def test_ai_router_uses_runtime_state_dir():
    # Earlier tests reload runtime_config with an isolated state directory.
    # Reload the dependent module as well so this assertion checks the current
    # configuration rather than a stale import-time path.
    import importlib
    import runtime_config
    import ai_router
    importlib.reload(runtime_config)
    importlib.reload(ai_router)
    assert Path(ai_router.STATE).resolve().parent == Path(runtime_config.STATE_DIR).resolve()
