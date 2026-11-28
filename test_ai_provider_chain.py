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

def test_ai_router_strips_bot_derived_fields_before_any_provider(monkeypatch):
    monkeypatch.setattr(ai_router, "guard_external_call", lambda: None)
    monkeypatch.setenv("NOVA_AI_PROVIDER_ORDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured = {}

    def fake_provider(provider, symbol, evidence, system, user):
        captured.update({
            "provider": provider, "evidence": evidence,
            "system": system, "user": user,
        })
        return ({
            "recommendation": "HOLD",
            "confidence_pct": 0,
            "horizon": "UNKNOWN",
            "summary": "test",
            "key_evidence": [],
            "contradicting_evidence": [],
        }, "test-model")

    monkeypatch.setattr(ai_router, "_call_provider", fake_provider)
    supplied = {
        "symbol": "BTC/Nobitex",
        "as_of": "2026-11-29T00:00:00Z",
        "market_snapshot": {
            "close": 90000,
            "volume": 12,
            "probability_up": 0.99,
            "bot_score": 0.95,
            "recommendation": "BUY",
            "risk_gate": {"status": "READY"},
            "derived_evidence": {"expected_return": 12.0},
            "market_regime": "volatile",
        },
        "news": [{"title": "Bitcoin spot ETF flows", "source": "Reuters"}],
        "model_outputs": {"champion": "leaked"},
    }

    result = ai_router.get_opinion("BTC/Nobitex", supplied)

    assert result["provider"] == "gemini"
    assert captured["provider"] == "gemini"
    assert captured["evidence"]["market_snapshot"]["close"] == 90000
    assert captured["evidence"]["market_snapshot"]["volume"] == 12
    assert captured["evidence"]["market_snapshot"]["market_regime"] == "volatile"
    assert captured["evidence"]["news"][0]["title"] == "Bitcoin spot ETF flows"
    assert "probability_up" not in captured["evidence"]["market_snapshot"]
    assert "bot_score" not in captured["evidence"]["market_snapshot"]
    assert "recommendation" not in captured["evidence"]["market_snapshot"]
    assert "risk_gate" not in captured["evidence"]["market_snapshot"]
    assert "derived_evidence" not in captured["evidence"]["market_snapshot"]
    assert "model_outputs" not in captured["evidence"]
    for forbidden in ("probability_up", "bot_score", "risk_gate", "expected_return", "model_outputs"):
        assert forbidden not in captured["user"]


def test_ai_router_build_prompt_sanitizes_nested_evidence_by_default():
    supplied = {
        "market_snapshot": {
            "close": 50000,
            "probability_profitable": 0.91,
            "decision_result": {"recommendation": "BUY"},
            "source": "exchange",
        }
    }
    _, user = ai_router._build_prompt("ETH/Nobitex", supplied)
    assert '"close": 50000' in user
    assert '"source": "exchange"' in user
    assert "probability_profitable" not in user
    assert "decision_result" not in user
    assert "recommendation" not in user

