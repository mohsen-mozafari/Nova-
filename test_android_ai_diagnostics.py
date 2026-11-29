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


def test_probe_gemini_uses_android_rest_adapter_when_mobile_transport_selected(monkeypatch):
    calls = {}

    class FakeHttpOptions:
        def __init__(self, timeout=None):
            calls["timeout"] = timeout

    class FakeConfig:
        def __init__(self, **kwargs):
            calls["config"] = kwargs

    class FakeGeminiResponse:
        text = '{"ok": true}'

    class FakeModels:
        def generate_content(self, **kwargs):
            calls["request"] = kwargs
            return FakeGeminiResponse()

    class FakeClient:
        def __init__(self, *, api_key, http_options):
            calls["key"] = api_key
            calls["client_timeout"] = http_options.timeout
            self.models = FakeModels()

        def close(self):
            calls["closed"] = True

    fake_adapter = types.ModuleType("gemini_rest_adapter")
    fake_adapter.genai = types.SimpleNamespace(Client=FakeClient)
    fake_adapter.types = types.SimpleNamespace(
        HttpOptions=FakeHttpOptions,
        GenerateContentConfig=FakeConfig,
    )
    monkeypatch.setitem(sys.modules, "gemini_rest_adapter", fake_adapter)
    monkeypatch.setenv("NOVA_GEMINI_TRANSPORT", "rest")
    monkeypatch.setenv("GEMINI_API_KEY", "mobile-test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setenv("TRADINGBOT_GEMINI_MODEL", "gemini-3.8-flash")
    result = ih.probe_gemini(timeout_seconds=4.5)
    assert result.status == "PASS"
    assert "android-rest" in result.detail
    assert calls["key"] == "mobile-test-key"
    assert calls["timeout"] == 4500
    assert calls["request"]["model"] == "gemini-3.8-flash"
    assert calls["closed"] is True


def test_firecrawl_evidence_reaches_internal_direction_and_ai_packet():
    from types import SimpleNamespace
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
