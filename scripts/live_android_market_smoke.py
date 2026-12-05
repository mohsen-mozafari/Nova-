#!/usr/bin/env python3
"""Live end-to-end smoke test for the exact Android NOVA analysis bridge.

This uses the Android-bundled Python modules and the same bridge/service path as
the APK. It deliberately disables optional news, AI, order-book and journaling
so the test isolates the four mandatory public market-data instruments.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
sys.path.insert(0, str(ANDROID_PYTHON))

def _parse_utc(value):
    from datetime import datetime, timezone
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def validate_point_in_time_alignment(assets):
    """Fail the live smoke if either fund or any retained source leaks past as_of."""
    checked_assets = 0
    excluded_future_rows = 0
    errors = []
    for item in assets or []:
        symbol = str(item.get("symbol", ""))
        if not any(token in symbol for token in ("عیار", "سیلور", "نقره")):
            continue
        checked_assets += 1
        cutoff = _parse_utc(item.get("as_of"))
        audit = item.get("point_in_time_alignment")
        if cutoff is None:
            errors.append(symbol + ":missing_cutoff")
        if not isinstance(audit, dict):
            errors.append(symbol + ":missing_point_in_time_audit")
            continue
        reference = _parse_utc(audit.get("reference_timestamp"))
        if cutoff is None or reference is None or abs((reference - cutoff).total_seconds()) > 1:
            errors.append(symbol + ":audit_cutoff_mismatch")
        sources = audit.get("sources") if isinstance(audit.get("sources"), dict) else {}
        fund = sources.get("fund") if isinstance(sources.get("fund"), dict) else {}
        if fund.get("status") != "aligned" or int(fund.get("included_rows", 0) or 0) < 1:
            errors.append(symbol + ":fund_history_not_aligned")
        for source_name, source in sources.items():
            if not isinstance(source, dict):
                errors.append(symbol + ":" + str(source_name) + ":invalid_audit")
                continue
            try:
                excluded_future_rows += max(0, int(source.get("future_rows_excluded", 0) or 0))
            except (TypeError, ValueError):
                errors.append(symbol + ":" + str(source_name) + ":invalid_future_count")
            if source.get("status") != "aligned":
                continue
            latest = _parse_utc(source.get("latest_included_timestamp"))
            if latest is None:
                errors.append(symbol + ":" + str(source_name) + ":missing_latest_timestamp")
            elif cutoff is not None and latest > cutoff:
                errors.append(symbol + ":" + str(source_name) + ":future_observation_retained")
    if checked_assets != 2:
        errors.append(f"expected_two_fund_assets:found_{checked_assets}")
    return {
        "ok": checked_assets == 2 and not errors,
        "checked_assets": checked_assets,
        "excluded_future_rows": excluded_future_rows,
        "errors": errors,
    }


def main() -> int:
    # The live smoke is read-only and must not depend on private API credentials.
    # Keep environment and Android bridge initialization inside main() so tests
    # can import the validators without mutating global test state.
    for name in (
        "GEMINI_API_KEY", "XAI_API_KEY", "CLOUDFLARE_API_TOKEN",
        "CLOUDFLARE_ACCOUNT_ID", "OPENROUTER_API_KEY", "FIRECRAWL_API_KEY",
    ):
        os.environ[name] = ""
    state_dir = Path(tempfile.mkdtemp(prefix="nova-live-android-smoke-"))
    os.environ["TRADINGBOT_STATE_DIR"] = str(state_dir)

    from android_bridge import (
        initialize, analysis_json, market_sources_json, journal_json,
        learning_json, news_json,
    )
    # Probe the exact Android silver adapter separately so the provider wrapper
    # cannot hide the underlying exception behind its generic user-facing error.
    try:
        import data_fetcher
        import commodity_provider
        import nova_tse_adapter
        print(json.dumps({
            "stage": "module_resolution",
            "data_fetcher": data_fetcher.__file__,
            "commodity_provider": commodity_provider.__file__,
            "tsetmc_adapter": nova_tse_adapter.__file__,
        }, ensure_ascii=False))
        silver_frame = commodity_provider.fetch_silver("سیلور")
        print(json.dumps({
            "stage": "silver_provider_probe",
            "ok": True,
            "rows": len(silver_frame),
            "columns": list(silver_frame.columns),
            "last_date": str(silver_frame["date"].iloc[-1]),
            "last_close": float(silver_frame["close"].iloc[-1]),
        }, ensure_ascii=False))
    except Exception:
        print("SILVER_PROVIDER_TRACEBACK\\n" + traceback.format_exc())

    initialized = json.loads(initialize(
        str(state_dir),
        gemini_api_key="",
        newsapi_key="",
        mobile_runtime=True,
        xai_api_key="",
        cloudflare_token="",
        cloudflare_account_id="",
        openrouter_api_key="",
        firecrawl_api_key="",
    ))
    if not initialized.get("ok"):
        print(json.dumps({"stage": "initialize", "response": initialized}, ensure_ascii=False))
        return 3

    # Exercise the exact Android news bridge independently from Firecrawl.
    # RSS and publisher RSS must still return useful articles with no API key.
    news_raw = news_json("all", 40, False)
    try:
        news_payload = json.loads(news_raw)
        news_result = news_payload.get("result") or {}
        news_articles = news_result.get("articles") or []
        news_status = news_result.get("source_status") or []
    except Exception as exc:
        news_payload = {"ok": False, "error": f"news_json_decode_failed: {exc}"}
        news_result = {}
        news_articles = []
        news_status = []

    fx_raw = market_sources_json()
    try:
        fx_payload = json.loads(fx_raw)
        fx_snapshot = fx_payload.get("result") or {}
        fx_quotes = fx_snapshot.get("quotes") or []
    except Exception as exc:
        print(json.dumps({"stage": "fx_snapshot_decode", "error": str(exc), "raw": fx_raw[:2000]}, ensure_ascii=False))
        return 6

    raw = analysis_json(
        False,  # exact AnalysisPage default: live provider data, never synthetic
        True,   # exact AnalysisPage default: include public RSS/news evidence
        False,  # exact AnalysisPage default: external AI remains optional/off
        True,   # exact AnalysisPage default: include Nobitex order-book evidence
        False,  # do not write to journal in this isolated smoke environment
    )
    try:
        payload = json.loads(raw)
    except Exception as exc:
        print(json.dumps({"stage": "analysis_json_decode", "error": str(exc), "raw": raw[:4000]}, ensure_ascii=False))
        return 4

    if not payload.get("ok"):
        print(json.dumps({"stage": "analysis_bridge", "response": payload}, ensure_ascii=False, indent=2))
        return 5

    result = payload.get("result") or {}
    assets = result.get("assets") or []
    diagnostics = result.get("diagnostics") or {}
    # Learning runs its guarded raw-archive backfill before the journal
    # snapshot is read, so this validation sees both freshly recorded and
    # safely recovered observations from this same analysis run.
    learning_raw = learning_json(False, 120)
    try:
        learning_payload = json.loads(learning_raw)
        learning_result = learning_payload.get("result") or {}
    except Exception:
        learning_payload = {"ok": False, "error": "learning_json_decode_failed"}
        learning_result = {}

    journal_raw = journal_json()
    try:
        journal_payload = json.loads(journal_raw)
        journal_entries = journal_payload.get("entries") or []
    except Exception:
        journal_payload = {"ok": False, "error": "journal_json_decode_failed"}
        journal_entries = []
    report = {
        "stage": "complete",
        "initialize": initialized,
        "news_without_firecrawl": {
            "ok": news_payload.get("ok", False),
            "count": len(news_articles),
            "declared_count": news_result.get("count"),
            "iranian_publishers_present": news_result.get("iranian_sources_present"),
            "international_publishers_present": news_result.get("international_sources_present"),
            "source_counts": news_result.get("source_counts"),
            "source_status": [{
                "publisher": item.get("publisher"),
                "status": item.get("status"),
                "count": item.get("count"),
                "error": item.get("error"),
            } for item in news_status if isinstance(item, dict)],
            "errors": news_result.get("errors"),
            "message": news_result.get("message"),
        },
        "data_mode": result.get("data_mode"),
        "asset_count": result.get("asset_count"),
        "required_asset_count": result.get("required_asset_count"),
        "complete_watchlist": result.get("complete_watchlist"),
        "missing_assets": result.get("missing_assets"),
        "validation": result.get("validation"),
        "assets": [
            {
                "symbol": item.get("symbol"),
                "price": item.get("price"),
                "as_of": item.get("as_of"),
                "as_of_source": item.get("as_of_source"),
                "data_quality": item.get("data_quality"),
                "source_quality": item.get("source_quality"),
                "source_quality_summary": item.get("source_quality_summary"),
                "point_in_time_alignment": item.get("point_in_time_alignment"),
                "data_quality_gate": item.get("data_quality_gate"),
                "data_source": item.get("data_source"),
                "data_sources": item.get("data_sources"),
                "price_quote": item.get("price_quote"),
                "price_is_live": item.get("price_is_live"),
                "price_updated_at": item.get("price_updated_at"),
                "internal_research_signal": item.get("internal_research_signal"),
                "decision": {
                    "code": item.get("decision_code"),
                    "risk_gate": (item.get("final_decision") or {}).get("risk_gate"),
                    "reason": (item.get("final_decision") or {}).get("reasoning"),
                    "factor_score": (item.get("final_decision") or {}).get("factor_score"),
                    "directional_factor_count": (item.get("final_decision") or {}).get("directional_factor_count"),
                    "directional_factor_support_pct": (item.get("final_decision") or {}).get("directional_factor_support_pct"),
                    "trade_quality_score": (item.get("final_decision") or {}).get("trade_quality_score"),
                    "decision_basis": (item.get("final_decision") or {}).get("decision_basis"),
                },
            }
            for item in assets
        ],
        "diagnostics": diagnostics,
        "learning_journal": {
            "ok": journal_payload.get("ok", False),
            "entries": len(journal_entries),
            "symbols": sorted({str(row.get("symbol")) for row in journal_entries if isinstance(row, dict)}),
            "research_observations": sum(1 for row in journal_entries if isinstance(row, dict) and row.get("prediction_kind") == "research_observation"),
        },
        "learning_cycle": {
            "ok": learning_payload.get("ok", False),
            "journal_stats": learning_result.get("journal_stats"),
            "archive_backfill": learning_result.get("archive_backfill"),
            "learner_status": (learning_result.get("learning") or {}).get("status"),
        },
        "note": result.get("note"),
    }
    required_fx = {item.get("symbol"): item for item in fx_quotes if isinstance(item, dict)}
    usd_quote = required_fx.get("USD_IRR")
    usdt_quote = required_fx.get("USDT_IRR")
    fx_quotes_ok = all(
        isinstance(item, dict)
        and float(item.get("price") or 0.0) > 0
        and item.get("unit") == "تومان"
        and item.get("is_live_quote") is True
        for item in (usd_quote, usdt_quote)
    )
    report["iran_fx_quotes"] = {
        "usd": usd_quote,
        "usdt": usdt_quote,
        "both_fresh_and_toman": fx_quotes_ok,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    decision_matrix = []
    for item in assets:
        final = item.get("final_decision") if isinstance(item.get("final_decision"), dict) else {}
        research = item.get("internal_research_signal") if isinstance(item.get("internal_research_signal"), dict) else {}
        decision_matrix.append({
            "symbol": item.get("symbol"),
            "research_recommendation": research.get("recommendation"),
            "research_score": research.get("score"),
            "decision_code": item.get("decision_code"),
            "risk_gate": final.get("risk_gate"),
            "wait_reason": final.get("reasoning") if item.get("decision_code") == "WAIT" else None,
            "factor_score": final.get("factor_score"),
            "directional_factor_count": final.get("directional_factor_count"),
            "directional_factor_support_pct": final.get("directional_factor_support_pct"),
            "trade_quality_score": final.get("trade_quality_score"),
            "decision_basis": final.get("decision_basis"),
        })
    print(json.dumps({
        "stage": "four_asset_decision_matrix",
        "assets": decision_matrix,
        "wait_count": sum(1 for item in decision_matrix if item["decision_code"] == "WAIT"),
        "buy_count": sum(1 for item in decision_matrix if item["decision_code"] == "BUY"),
        "sell_count": sum(1 for item in decision_matrix if item["decision_code"] == "SELL"),
        "note": "WAIT is evaluated per asset from the recorded risk gate; this smoke test reports reasons without forcing a trade signal.",
    }, ensure_ascii=False, indent=2, default=str))

    def journal_eligible(item):
        signal = item.get("internal_research_signal") if isinstance(item.get("internal_research_signal"), dict) else {}
        quality = float(item.get("data_quality") or 0.0)
        source = item.get("source_quality_summary") if isinstance(item.get("source_quality_summary"), dict) else {}
        limitations = set(str(value) for value in (signal.get("limitations") or []))
        factors = item.get("factors") if isinstance(item.get("factors"), list) else []
        active = []
        for factor in factors:
            try:
                if float(factor.get("weight") or 0.0) > 0 and float(factor.get("quality", 0.75) or 0.0) >= 0.45:
                    active.append(factor)
            except (TypeError, ValueError):
                continue
        return bool(
            signal and signal.get("chart_score") is not None
            and quality >= 0.70
            and float(source.get("mean_source_quality") or 0.0) >= 0.50
            and len(active) >= 3
            and "quote_timestamp_unverified" not in limitations
            and "market_price_older_than_24_hours" not in limitations
        )

    eligible_symbols = {str(item.get("symbol")) for item in assets if journal_eligible(item)}
    recorded_symbols = {str(row.get("symbol")) for row in journal_entries if isinstance(row, dict)}
    journal_missing = sorted(eligible_symbols - recorded_symbols)
    print(json.dumps({
        "stage": "learning_journal_validation",
        "ok": journal_payload.get("ok") is True and not journal_missing,
        "eligible_asset_count": len(eligible_symbols),
        "recorded_observation_count": len(journal_entries),
        "missing_eligible_symbols": journal_missing,
        "note": "Eligible per-asset observations must be journaled even when the report-wide trade gate blocks BUY/SELL.",
    }, ensure_ascii=False))
    learning_stats = learning_result.get("journal_stats") or {}
    learning_cycle_ok = bool(
        learning_payload.get("ok") is True
        and int(learning_stats.get("total_observations", -1)) == len(journal_entries)
        and learning_result.get("learning") is not None
    )
    print(json.dumps({
        "stage": "learning_cycle_validation",
        "ok": learning_cycle_ok,
        "stats": learning_stats,
        "learner_status": (learning_result.get("learning") or {}).get("status"),
        "note": "An insufficient_data learner status is valid before 120 resolved observations in that specific context; the learning endpoint itself must complete successfully.",
    }, ensure_ascii=False))

    news_source_ok = bool(
        news_payload.get("ok") is True
        and isinstance(news_articles, list)
        and len(news_articles) == int(news_result.get("count", len(news_articles)) or 0)
    )
    news_has_headlines = len(news_articles) > 0
    print(json.dumps({
        "stage": "news_feed_validation",
        "ok": news_source_ok and news_has_headlines,
        "api_key_free_rss_count": len(news_articles),
        "iranian_publishers_present": news_result.get("iranian_sources_present"),
        "international_publishers_present": news_result.get("international_sources_present"),
        "source_counts": news_result.get("source_counts"),
        "source_status": [{
            "publisher": item.get("publisher"),
            "status": item.get("status"),
            "count": item.get("count"),
            "error": item.get("error"),
        } for item in news_status if isinstance(item, dict)],
        "errors": news_result.get("errors"),
        "message": news_result.get("message"),
        "note": "The Android news_json bridge was executed with Firecrawl disabled; this isolates free RSS feeds and publisher filters.",
    }, ensure_ascii=False, default=str))

    signals_present = len(assets) == 4 and all(
        isinstance(item.get("internal_research_signal"), dict)
        and item["internal_research_signal"].get("recommendation") in {"BUY", "SELL", "WAIT"}
        for item in assets
    )
    crypto_quotes_live = all(
        bool(item.get("price_is_live"))
        for item in assets if str(item.get("symbol", "")).upper().startswith(("BTC/", "ETH/"))
    )
    def has_nonempty_provenance(item):
        direct = item.get("data_source")
        grouped = item.get("data_sources")
        if isinstance(direct, dict) and any(v not in (None, "", "unknown") for v in direct.values()):
            return True
        return isinstance(grouped, dict) and any(v not in (None, "", "unknown") for v in grouped.values())

    provenance_missing = [str(item.get("symbol", "unknown")) for item in assets if not has_nonempty_provenance(item)]
    quality_diagnostics_missing = [
        str(item.get("symbol", "unknown")) for item in assets
        if not isinstance(item.get("source_quality"), dict)
        or not item.get("source_quality")
        or not isinstance(item.get("source_quality_summary"), dict)
        or "mean_source_quality" not in item.get("source_quality_summary", {})
        or not isinstance(item.get("data_quality_gate"), dict)
        or "minimum_required" not in item.get("data_quality_gate", {})
    ]

    parse_utc = _parse_utc

    fund_cutoff_errors = []
    for item in assets:
        symbol = str(item.get("symbol", ""))
        if not ("عیار" in symbol or "سیلور" in symbol or "نقره" in symbol):
            continue
        quote = item.get("price_quote") or {}
        cutoff = parse_utc(item.get("as_of"))
        quote_time = parse_utc(quote.get("last_trade_at"))
        cutoff_source = item.get("as_of_source")
        if cutoff is None:
            fund_cutoff_errors.append(symbol + ":missing_analysis_cutoff")
        elif quote.get("is_live_quote") is True:
            delta = (cutoff - quote_time).total_seconds() if quote_time else None
            if cutoff_source != "verified_tsetmc_trade_quote" or delta is None or not -60 <= delta <= 60:
                fund_cutoff_errors.append(symbol + ":live_quote_cutoff_mismatch")
        elif cutoff_source not in {
            "historical_tsetmc_trade_history", "historical_candle_fallback"
        }:
            fund_cutoff_errors.append(symbol + ":unsafe_historical_cutoff_source")

    print(json.dumps({
        "stage": "provenance_validation",
        "ok": len(assets) == 4 and not provenance_missing,
        "missing_assets": provenance_missing,
    }, ensure_ascii=False))
    print(json.dumps({
        "stage": "source_quality_diagnostics_validation",
        "ok": len(assets) == 4 and not quality_diagnostics_missing,
        "missing_assets": quality_diagnostics_missing,
        "four_assets_have_per_source_quality_and_gate_details": len(assets) == 4 and not quality_diagnostics_missing,
    }, ensure_ascii=False))
    pit_alignment = validate_point_in_time_alignment(assets)
    print(json.dumps({
        "stage": "point_in_time_alignment_validation",
        **pit_alignment,
        "no_future_fund_or_macro_observation_reaches_decision_engine": pit_alignment["ok"],
    }, ensure_ascii=False))
    print(json.dumps({
        "stage": "fund_analysis_cutoff_validation",
        "ok": len(assets) == 4 and not fund_cutoff_errors,
        "errors": fund_cutoff_errors,
        "fund_cutoffs_follow_verified_live_trade_or_safe_history": len(assets) == 4 and not fund_cutoff_errors,
    }, ensure_ascii=False))
    return 0 if (
        result.get("complete_watchlist") is True
        and len(assets) == 4
        and signals_present
        and crypto_quotes_live
        and not provenance_missing
        and not quality_diagnostics_missing
        and not fund_cutoff_errors
        and pit_alignment["ok"]
        and fx_quotes_ok
        and not journal_missing
        and learning_cycle_ok
        and news_source_ok
        and news_has_headlines
    ) else 2


if __name__ == "__main__":
    raise SystemExit(main())
