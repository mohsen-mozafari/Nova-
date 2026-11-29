from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

ANDROID_PYTHON_DIR = Path(__file__).parent / "android" / "app" / "src" / "main" / "python"
ANDROID_PYTHON_PATH = str(ANDROID_PYTHON_DIR)
if ANDROID_PYTHON_PATH in sys.path:
    sys.path.remove(ANDROID_PYTHON_PATH)
sys.path.insert(0, ANDROID_PYTHON_PATH)


def _load_android_module(module_name: str):
    """Load the exact Android-bundled implementation without Desktop-name collisions."""
    target = ANDROID_PYTHON_DIR / (module_name + ".py")
    alias = "_nova_android_diagnostics_" + module_name
    spec = importlib.util.spec_from_file_location(alias, target)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load Android module: {target}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    return module


ai_router = _load_android_module("ai_router")
ih = _load_android_module("integration_health")


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status_code = status
        self.text = json.dumps(payload)

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code}: {self.text}")


def test_ai_router_returns_failed_provider_attempts_and_http_reason(monkeypatch):
    monkeypatch.setattr(ai_router, "guard_external_call", lambda: None)
    monkeypatch.setenv("NOVA_AI_PROVIDER_ORDER", "xai")
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    monkeypatch.setattr(ai_router.requests, "post", lambda *a, **k: FakeResponse({"error": "quota exceeded"}, 429))
    result = ai_router.get_opinion("BTC/Nobitex", {})
    assert result["status"] == "unavailable"
    assert result["recommendation"] == "HOLD"
    assert result["action_type"] == "NO_ACTION"
    assert result["reason"] == "all_configured_providers_failed"
    assert result["attempts"][0]["status"] == "failed"
    assert "quota" in result["errors"][0]["error"].lower()


def test_ai_router_reports_no_keys_and_policy_block(monkeypatch):
    monkeypatch.setattr(ai_router, "guard_external_call", lambda: None)
    for key in ("GEMINI_API_KEY", "XAI_API_KEY", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NOVA_AI_PROVIDER_ORDER", "gemini,xai,cloudflare,openrouter")
    result = ai_router.get_opinion("ETH/Nobitex", {})
    assert result["reason"] == "no_provider_configured"
    assert "کلید" in result["error"]
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    monkeypatch.setenv("NOVA_AI_PROVIDER_ORDER", "xai")
    monkeypatch.setattr(ai_router, "guard_external_call", lambda: (_ for _ in ()).throw(RuntimeError("AI daily quota guard reached")))
    blocked = ai_router.get_opinion("ETH/Nobitex", {})
    assert blocked["reason"] == "request_blocked_by_policy"
    assert "quota guard" in blocked["error"]


def test_ai_router_redacts_google_api_tokens_from_errors():
    secret = "AIza" + "A" * 30
    assert secret not in ai_router._redact_provider_error(secret)


def test_ai_prompt_sanitizes_nan_and_infinity_from_market_evidence(monkeypatch):
    import numpy as np
    import pandas as pd

    sanitizer = _load_android_module("ai_second_opinion")
    monkeypatch.setitem(sys.modules, "ai_second_opinion", sanitizer)

    evidence = {
        "market_snapshot": {
            "rsi": float("nan"),
            "atr": float("inf"),
            "rolling_volatility": np.float32(float("-inf")),
            "nullable_value": pd.NA,
            "nullable_timestamp": pd.NaT,
            "series": np.asarray([1.25, float("nan"), float("inf")]),
            "valid_value": 0.42,
        },
        "news": [{"title": "BTC spot market", "sentiment": float("nan")}],
        "final_decision": {"label": "خرید", "recommendation": "BUY"},
    }

    system, user = ai_router._build_prompt("BTC/Nobitex", evidence)
    payload_text = user.split("Raw evidence JSON:\n", 1)[1]
    payload = json.loads(payload_text)

    assert payload["market_snapshot"]["rsi"] is None
    assert payload["market_snapshot"]["atr"] is None
    assert payload["market_snapshot"]["rolling_volatility"] is None
    assert payload["market_snapshot"]["nullable_value"] is None
    assert payload["market_snapshot"]["nullable_timestamp"] is None
    assert payload["market_snapshot"]["series"] == [1.25, None, None]
    assert payload["market_snapshot"]["valid_value"] == 0.42
    assert payload["news"][0]["sentiment"] is None
    assert "final_decision" not in payload
    assert "recommendation" not in payload
    json.dumps(payload, ensure_ascii=False, allow_nan=False)


def test_probe_gemini_uses_android_rest_adapter_when_mobile_transport_selected(monkeypatch):
    """Exercise the actual bundled REST adapter with a deterministic HTTP response."""
    adapter = _load_android_module("gemini_rest_adapter")
    calls = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}

    class FakeSession:
        def post(self, url, *, headers, json, timeout):
            calls["url"] = url
            calls["headers"] = dict(headers)
            calls["body"] = json
            calls["timeout"] = timeout
            return FakeResponse()

        def close(self):
            calls["closed"] = True

    session = FakeSession()
    monkeypatch.setattr(adapter.requests, "Session", lambda: session)
    monkeypatch.setitem(sys.modules, "gemini_rest_adapter", adapter)
    monkeypatch.setenv("NOVA_GEMINI_TRANSPORT", "rest")
    monkeypatch.setenv("GEMINI_API_KEY", "mobile-test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setenv("TRADINGBOT_GEMINI_MODEL", "gemini-3.8-flash")

    result = ih.probe_gemini(timeout_seconds=4.5)

    assert result.status == "PASS", result.detail
    assert "android-rest" in result.detail
    assert calls["url"].endswith("/gemini-3.8-flash:generateContent")
    assert calls["headers"]["x-goog-api-key"] == "mobile-test-key"
    assert calls["timeout"] == 4.5
    assert calls["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert calls["closed"] is True


def test_firecrawl_evidence_reaches_internal_direction_and_ai_packet(monkeypatch):
    from types import SimpleNamespace
    # Bind the Android-bundled parser explicitly; a cached desktop module must
    # not change the relevance filter or sentiment scorer under test.
    android_news = _load_android_module("news_analyzer")
    monkeypatch.setitem(sys.modules, "news_analyzer", android_news)
    watchlist_analysis = _load_android_module("watchlist_analysis")
    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        data_quality=0.84,
        factors=[SimpleNamespace(name="RSI", score=0.25, weight=1.0, detail="RSI evidence",
                                 metadata={"quality": 0.9, "provider": "Nobitex"})],
        metadata={
            "as_of": "2026-11-29T12:00:00Z",
            "web_research": {
                "asset": "BTC", "status": "success",
                "results": [{
                    "title": "Bitcoin spot ETF inflows rise",
                    "description": "Institutional demand for Bitcoin spot ETFs increased.",
                    "source": "Reuters", "url": "https://example.org/bitcoin-etf",
                    "published_at": "2026-11-29",
                }],
            },
            "source_quality": {"crypto_history": {"last_timestamp": "2026-11-29T12:00:00Z", "age_seconds": 0}},
        },
    )
    stance = watchlist_analysis._build_internal_research_signal(report, report.metadata["web_research"], data_quality=0.84)
    packet = watchlist_analysis._ai_evidence(report)
    assert stance["web_score"] is not None
    assert stance["web_evidence"][0]["source"] == "Reuters"
    assert packet["news"][0]["research_type"] == "web_search"
    assert packet["news"][0]["url"] == "https://example.org/bitcoin-etf"
    assert "bot_score" not in packet



def test_probability_research_path_persists_candidates_and_rereads_champions(monkeypatch):
    import pandas as pd
    from types import SimpleNamespace

    runtime = _load_android_module("runtime_config")
    runtime.DECISION_MODE = "research"
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)
    watchlist = _load_android_module("watchlist_analysis")
    calls = {}

    fake_service = types.ModuleType("model_service")

    def train(symbol, frame, **kwargs):
        calls["train"] = (symbol, kwargs)
        return {
            "completion_status": "partial",
            "candidate_count": 1,
            "promoted_count": 1,
            "horizon_errors": {
                "SHORT": "insufficient_training_samples",
                "LONG": "feature_matrix_unavailable",
            },
            "results": {
                "MEDIUM": {
                    "model": {"fitted": True, "calibrated": True, "oos_samples": 140,
                              "selection_auc": 0.61, "selection_brier_skill_score": 0.04},
                    "promotion": {"promoted": True, "candidate_version": "candidate-123", "reasons": []},
                }
            }
        }

    def infer(symbol, frame, **kwargs):
        calls["infer"] = (symbol, kwargs)
        return {
            "horizon_models": {
                "MEDIUM": {"fitted": True, "calibrated": True, "probability_up": 0.71,
                           "oos_samples": 140, "selection_auc": 0.61,
                           "selection_brier_skill_score": 0.04, "model_version": "candidate-123"}
            },
            "horizon_errors": {},
            "selected_horizon": "MEDIUM",
        }

    fake_service.train_all_horizons = train
    fake_service.infer_all_horizons = infer
    monkeypatch.setitem(sys.modules, "model_service", fake_service)

    report = SimpleNamespace(symbol="BTC/Nobitex", probability_up=None, metadata={})
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2026-11-28T12:00:00Z", "2026-11-29T12:00:00Z"], utc=True),
        "close": [100.0, 102.0],
    })

    watchlist._attach_probability(report, frame, 20, research_fit=True)

    assert calls["train"][0] == "BTC/Nobitex"
    assert calls["train"][1]["promote"] is True
    assert calls["infer"][0] == "BTC/Nobitex"
    assert calls["infer"][1]["as_of"] is None
    assert report.probability_up == 0.71
    assert report.metadata["training_mode"] == "research_candidate_training_then_champion_inference"
    assert report.metadata["horizon_training"]["MEDIUM"]["promoted"] is True
    assert report.metadata["horizon_training"]["MEDIUM"]["candidate_version"] == "candidate-123"
    assert report.metadata["horizon_training_status"] == "partial"
    assert report.metadata["horizon_training"]["SHORT"]["reasons"] == ["insufficient_training_samples"]
    assert report.metadata["horizon_training"]["LONG"]["reasons"] == ["feature_matrix_unavailable"]
    assert report.metadata["probability_horizon_errors"]["TRAINING_SHORT"] == "insufficient_training_samples"
    assert report.metadata["probability_horizon_errors"]["TRAINING_LONG"] == "feature_matrix_unavailable"


def test_probability_training_is_not_enabled_by_default_or_outside_research(monkeypatch):
    import pandas as pd
    from types import SimpleNamespace

    runtime = _load_android_module("runtime_config")
    runtime.DECISION_MODE = "paper"
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)
    watchlist = _load_android_module("watchlist_analysis")
    calls = {"train": 0, "infer_kwargs": None}
    fake_service = types.ModuleType("model_service")
    fake_service.train_all_horizons = lambda *args, **kwargs: calls.__setitem__("train", calls["train"] + 1)
    def infer_without_training(*args, **kwargs):
        calls["infer_kwargs"] = kwargs
        return {"horizon_models": {}, "horizon_errors": {"MEDIUM": "no champion model"}}
    fake_service.infer_all_horizons = infer_without_training
    monkeypatch.setitem(sys.modules, "model_service", fake_service)

    report = SimpleNamespace(symbol="ETH/Nobitex", probability_up=None, metadata={})
    frame = pd.DataFrame({"date": pd.to_datetime(["2026-11-29T12:00:00Z"], utc=True)})

    as_of = "2026-11-29T12:00:00Z"
    watchlist._attach_probability(report, frame, 20, as_of=as_of)

    assert calls["train"] == 0
    assert calls["infer_kwargs"]["as_of"] == as_of
    assert report.metadata["training_mode"] == "champion_inference"
    assert report.metadata["probability_horizon_errors"]["MEDIUM"] == "no champion model"

    blocked = SimpleNamespace(symbol="ETH/Nobitex", probability_up=None, metadata={})
    watchlist._attach_probability(blocked, frame, 20, research_fit=True)

    assert calls["train"] == 0
    assert "research_fit_requires" in blocked.metadata["probability_model"]["error"]



def test_model_service_persists_partial_and_fully_failed_horizon_diagnostics(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import pandas as pd

    runtime = types.ModuleType("runtime_config")
    runtime.DECISION_MODE = "research"
    runtime.ALLOW_LIVE_TRAINING = True
    runtime.MODEL_TRAINING_DIR = str(tmp_path)
    runtime.RESEARCH_LEDGER_PATH = str(tmp_path / "research_ledger.jsonl")
    monkeypatch.setitem(sys.modules, "runtime_config", runtime)

    horizon_specs = (
        SimpleNamespace(code="SHORT", days=2),
        SimpleNamespace(code="MEDIUM", days=10),
        SimpleNamespace(code="LONG", days=30),
    )
    fitted_model = {
        "horizon": 10,
        "horizon_spec": {"value": 10},
        "fitted": True,
        "calibrated": True,
        "oos_samples": 120,
        "selection_auc": 0.60,
        "selection_brier_skill_score": 0.03,
    }
    fit_state = {"all_failed": False}
    fake_multi = types.ModuleType("multi_horizon")
    fake_multi.default_specs = lambda: horizon_specs
    def fit_all(*args, **kwargs):
        if fit_state["all_failed"]:
            return {
                "horizon_models": {},
                "horizon_errors": {
                    "SHORT": "insufficient_training_samples",
                    "MEDIUM": "feature_matrix_unavailable",
                    "LONG": "no_valid_champion_candidate",
                },
            }
        return {
            "horizon_models": {"MEDIUM": dict(fitted_model)},
            "horizon_errors": {
                "SHORT": "insufficient_training_samples",
                "LONG": "no_valid_champion_candidate",
            },
        }
    fake_multi.fit_all_horizons = fit_all
    monkeypatch.setitem(sys.modules, "multi_horizon", fake_multi)

    fake_registry = types.ModuleType("model_registry")
    fake_registry.register = lambda *args, **kwargs: "candidate-medium"
    fake_registry.promote_candidate = lambda *args, **kwargs: {
        "promoted": True, "candidate_version": "candidate-medium", "reasons": []
    }
    fake_registry.score_champion_latest = lambda *args, **kwargs: None
    fake_registry.load_champion = lambda *args, **kwargs: None
    monkeypatch.setitem(sys.modules, "model_registry", fake_registry)

    fake_pit = types.ModuleType("pit_utils")
    fake_pit.dataframe_hash = lambda frame: "dataset-hash"
    monkeypatch.setitem(sys.modules, "pit_utils", fake_pit)

    service = _load_android_module("model_service")
    frame = pd.DataFrame({"date": pd.to_datetime(["2026-11-20", "2026-11-29"], utc=True)})

    partial = service.train_all_horizons("BTC/Nobitex", frame)
    assert partial["completion_status"] == "partial"
    assert partial["candidate_count"] == 1
    assert partial["promoted_count"] == 1
    assert partial["horizon_errors"]["SHORT"] == "insufficient_training_samples"
    assert partial["horizon_errors"]["LONG"] == "no_valid_champion_candidate"
    assert partial["expected_horizons"] == ["SHORT", "MEDIUM", "LONG"]

    fit_state["all_failed"] = True
    failed = service.train_all_horizons("ETH/Nobitex", frame)
    assert failed["completion_status"] == "failed"
    assert failed["candidate_count"] == 0
    assert failed["promoted_count"] == 0
    assert failed["horizon_errors"]["MEDIUM"] == "feature_matrix_unavailable"
