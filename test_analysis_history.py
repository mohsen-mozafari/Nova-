from __future__ import annotations

import json

from analysis_history import append_analysis_record, build_analysis_record, load_analysis_history


def _sample(at, recommendation="BUY"):
    return {
        "generated_at": at,
        "data_mode": "LIVE_PROVIDER_DATA",
        "asset_count": 1,
        "required_asset_count": 4,
        "complete_watchlist": False,
        "missing_assets": ["سیلور"],
        "analysis_summary": {"assets_completed": 1, "assets_required": 4, "calibrated_probability_models": 0},
        "diagnostics": {"ai_errors": [{"provider": "Google Gemini", "error": "HTTP 429: quota"}], "ai_opinions_successful": 0},
        "assets": [{
            "symbol": "BTC/Nobitex", "price": 90000, "price_unit": "USDT", "price_is_live": True,
            "data_sources": {"crypto_history": "Nobitex"},
            "internal_research_signal": {"recommendation": recommendation, "label": "گرایش پژوهشی", "evidence_strength_pct": 62.0},
            "decision_gate": {"status": "NO_TRADE", "reasons": ["missing_asset:سیلور"]},
            "final_decision": {"label": "مجوز تصمیم نهایی صادر نشد", "risk_gate": "blocked:evidence"},
            "ai_second_opinion": {"status": "failed", "provider": "gemini", "error": "HTTP 429: quota"},
            "api_key": "MUST_NOT_BE_STORED",
            "factors": [{"name": "RSI", "score": 0.4, "weight": 1.2, "detail": "RSI 55"}],
        }],
        "api_key": "TOP_LEVEL_SECRET_MUST_NOT_BE_STORED",
        "prompt": "private prompt must not be archived",
    }


def test_analysis_record_is_compact_and_redacts_unapproved_fields():
    record = build_analysis_record(_sample("2026-11-29T12:00:00Z"))
    assert record["assets"][0]["internal_research_signal"]["recommendation"] == "BUY"
    assert record["assets"][0]["ai_second_opinion"]["error"] == "HTTP 429: quota"
    serialized = json.dumps(record, ensure_ascii=False)
    assert "MUST_NOT_BE_STORED" not in serialized
    assert "TOP_LEVEL_SECRET" not in serialized
    assert "private prompt" not in serialized


def test_analysis_history_persists_in_order_across_reads(tmp_path):
    append_analysis_record(_sample("2026-11-29T10:00:00Z"), tmp_path)
    append_analysis_record(_sample("2026-11-29T11:00:00Z", recommendation="WAIT"), tmp_path)
    rows = load_analysis_history(tmp_path, limit=10)
    assert [row["generated_at"] for row in rows] == ["2026-11-29T10:00:00Z", "2026-11-29T11:00:00Z"]
    assert rows[-1]["assets"][0]["internal_research_signal"]["recommendation"] == "WAIT"


def test_history_archive_is_bounded_and_skips_corrupt_lines(tmp_path):
    append_analysis_record(_sample("2026-11-29T10:00:00Z"), tmp_path, max_records=2)
    append_analysis_record(_sample("2026-11-29T11:00:00Z"), tmp_path, max_records=2)
    with (tmp_path / "analysis_history.jsonl").open("a", encoding="utf-8") as stream:
        stream.write("{broken json}\n")
    append_analysis_record(_sample("2026-11-29T12:00:00Z"), tmp_path, max_records=2)
    rows = load_analysis_history(tmp_path, limit=10)
    assert len(rows) == 2
    assert [row["generated_at"] for row in rows] == ["2026-11-29T11:00:00Z", "2026-11-29T12:00:00Z"]
