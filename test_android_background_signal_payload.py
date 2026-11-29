from types import SimpleNamespace

from nova_services import _serialize_report


def test_android_report_keeps_internal_research_signal_and_quote_freshness():
    signal = {
        "recommendation": "BUY",
        "evidence_strength_pct": 22.5,
        "evidence_coverage": 0.85,
        "data_quality": 0.76,
        "is_probability": False,
    }
    quote = {
        "timestamp_status": "verified",
        "age_seconds": 120.0,
        "provider": "Nobitex",
    }
    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        final_score=0.22,
        recommendation="BUY",
        time_horizon="medium",
        probability_up=None,
        data_quality=0.76,
        regime="normal",
        factors=[],
        metadata={
            "internal_research_signal": signal,
            "price_quote": quote,
            "decision_gate": {"status": "READY", "reasons": []},
            "final_decision": {"risk_gate": "passed", "label": "paper-only"},
        },
    )

    payload = _serialize_report(report, 123.0, {})

    assert payload["internal_research_signal"] == signal
    assert payload["price_quote"] == quote
    assert payload["decision_gate"]["status"] == "READY"
    assert payload["final_decision"]["risk_gate"] == "passed"
