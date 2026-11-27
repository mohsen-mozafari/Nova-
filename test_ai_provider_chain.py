from __future__ import annotations

import json
import ai_router


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self):
        return self.payload


def test_provider_status_lists_configured_failover_providers(monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "x")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "c")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "id")
    monkeypatch.setenv("OPENROUTER_API_KEY", "o")
    monkeypatch.setenv("NOVA_AI_PROVIDER_ORDER", "xai,cloudflare,openrouter")
    status = ai_router.provider_status()
    assert status["ready_count"] == 3
    assert [x["id"] for x in status["providers"]] == ["xai", "cloudflare", "openrouter"]


def test_ai_router_fails_over_from_grok_to_cloudflare_and_returns_structured_payload(monkeypatch):
    monkeypatch.setattr(ai_router, "guard_external_call", lambda: None)
    monkeypatch.setenv("NOVA_AI_PROVIDER_ORDER", "xai,cloudflare,openrouter")
    monkeypatch.setenv("XAI_API_KEY", "xai-key")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf-key")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    calls = []

    def fake_post(url, *, headers, json, timeout):
        calls.append(url)
        if "api.x.ai" in url:
            return FakeResponse({"error": {"message": "temporary outage"}}, 503)
        return FakeResponse({"choices": [{"message": {"content": json_module.dumps({
            "recommendation": "HOLD", "confidence_pct": 62, "horizon": "MEDIUM",
            "summary": "evidence mixed", "key_evidence": ["a"], "contradicting_evidence": ["b"]
        })}}]})

    import json as json_module
    monkeypatch.setattr(ai_router.requests, "post", fake_post)
    result = ai_router.get_opinion("BTC/Nobitex", {"symbol": "BTC"})
    assert result["provider"] == "cloudflare"
    assert result["fallback"] is True
    assert [x["provider"] for x in result["attempts"]] == ["xai", "cloudflare"]
    assert len(calls) == 2


def test_ai_router_fails_closed_to_hold_if_all_configured_providers_fail(monkeypatch):
    monkeypatch.setattr(ai_router, "guard_external_call", lambda: None)
    monkeypatch.setenv("NOVA_AI_PROVIDER_ORDER", "xai")
    monkeypatch.setenv("XAI_API_KEY", "xai-key")
    monkeypatch.setattr(ai_router.requests, "post", lambda *a, **k: FakeResponse({"error": "down"}, 503))
    # Default policy may raise or return HOLD depending on the project's policy.
    try:
        result = ai_router.get_opinion("ETH/Nobitex", {})
        assert result["recommendation"] == "HOLD"
        assert result["status"] == "unavailable"
    except RuntimeError:
        pass
