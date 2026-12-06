"""Thin application services for the NOVA desktop dashboard.

This module deliberately delegates all financial logic to the existing NOVA
modules. It contains no independent signal generation or trading strategy.
"""
from __future__ import annotations

import json
import math
import os
from types import SimpleNamespace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent


def _load_local_env() -> None:
    """Load simple KEY=VALUE entries from project .env without overriding OS env."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key.replace("_", "").isalnum():
                os.environ.setdefault(key, value)
    except OSError:
        # A missing/unreadable optional .env must not prevent the dashboard from opening.
        return


_load_local_env()


def _safe_json(value: Any) -> Any:
    """Convert common scientific Python values into JSON-safe values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): _safe_json(v) for k, v in value.items() if not str(k).startswith("_")}
    if isinstance(value, (list, tuple)):
        return [_safe_json(v) for v in value]
    if hasattr(value, "item"):
        try:
            return _safe_json(value.item())
        except Exception:
            pass
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def load_journal_entries() -> tuple[list[dict], str | None]:
    """Load journal rows without mutating persistent state."""
    try:
        from runtime_config import JOURNAL_PATH
        path = Path(JOURNAL_PATH)
        if not path.exists():
            return [], None
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            return [], f"قالب دفتر ثبت معتبر نیست: انتظار آرایه در {path.name}"
        return [row for row in payload if isinstance(row, dict)], None
    except Exception as exc:
        return [], f"خواندن دفتر ثبت ناموفق بود: {type(exc).__name__}: {exc}"


def get_app_status() -> dict[str, Any]:
    """Return local configuration/state only; this function makes no network calls."""
    from VERSION import __version__, RELEASE_CODENAME
    import runtime_config as cfg

    journal, journal_error = load_journal_entries()
    resolved = [row for row in journal if row.get("outcome_return_pct") is not None]
    state_dir = Path(cfg.STATE_DIR)
    model_dir = Path(cfg.MODEL_REGISTRY_DIR)
    model_manifests = list(model_dir.glob("*_champion.json")) if model_dir.exists() else []
    try:
        summary = __import__("trade_journal").journal_summary()
    except Exception as exc:
        summary = {"total_entries": len(journal), "resolved": len(resolved), "note": f"خلاصه آماده نشد: {exc}"}

    return {
        "version": __version__,
        "codename": RELEASE_CODENAME,
        "mode": cfg.DECISION_MODE,
        "paper_only": bool(cfg.PAPER_ONLY),
        "live_training_enabled": bool(cfg.ALLOW_LIVE_TRAINING),
        "external_ai_allowed": bool(cfg.ALLOW_EXTERNAL_AI),
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
        "newsapi_configured": bool(os.environ.get("NEWSAPI_KEY")),
        "state_dir": str(state_dir),
        "journal_entries": len(journal),
        "resolved_entries": len(resolved),
        "champion_manifests": len(model_manifests),
        "summary": summary,
        "journal_error": journal_error,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _finite_probability(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and 0.0 <= number <= 1.0 else None


def _finite_return(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _sanitize_probability_model(model: Any, decision_mode: str | None = None) -> dict[str, Any]:
    """Never serialize a probability unless the same engine gates that use it pass."""
    payload = dict(model) if isinstance(model, dict) else {}
    try:
        from decision_engine import _model_health_ok, _profit_health_ok
        snapshot = SimpleNamespace(metadata={"probability_model": payload})
        model_ok, health_status = _model_health_ok(snapshot, decision_mode=decision_mode)
    except Exception as exc:
        model_ok, health_status = False, f"health_check_unavailable:{type(exc).__name__}"

    probability_up = _finite_probability(payload.get("probability_up"))
    probability_eligible = bool(model_ok and probability_up is not None)
    payload["model_health_status"] = str(health_status)
    payload["probability_eligible"] = probability_eligible
    payload["probability_status"] = (
        "calibrated" if probability_eligible
        else "not_fitted" if not payload.get("fitted")
        else "uncalibrated" if not payload.get("calibrated")
        else "not_eligible"
    )
    payload["probability_up"] = probability_up if probability_eligible else None
    payload["probability_down"] = (1.0 - probability_up) if probability_eligible else None

    for direction, probability_key, return_key, flag_key in (
        ("up", "probability_long_profitable", "expected_long_net_return_pct", "profit_long_eligible"),
        ("down", "probability_exit_profitable", "expected_exit_avoided_loss_pct", "profit_exit_eligible"),
    ):
        try:
            profit_ok, _ = _profit_health_ok(payload, direction) if model_ok else (False, "model_not_eligible")
        except Exception:
            profit_ok = False
        profit_probability = _finite_probability(payload.get(probability_key))
        eligible = bool(profit_ok and profit_probability is not None)
        payload[flag_key] = eligible
        payload[probability_key] = profit_probability if eligible else None
        payload[return_key] = _finite_return(payload.get(return_key)) if eligible else None

    # A spot-asset EXIT model is not a short-open model. Do not expose a short
    # probability or short return without its own separately calibrated OOS path.
    payload["probability_short_profitable"] = None
    payload["expected_short_net_return_pct"] = None
    if not probability_eligible:
        payload["probability_profitable"] = None
        payload["expected_net_return_pct"] = None
    return payload


def _serialize_report(report: Any, price: float, decision_ids: dict[str, str]) -> dict[str, Any]:
    metadata = getattr(report, "metadata", {}) or {}
    source_factors = list(getattr(report, "factors", []) or [])
    raw_factors = metadata.get("raw_factors") or {}
    total_weight = sum(max(0.0, float(getattr(item, "weight", 0.0) or 0.0)) for item in source_factors)
    factors = []
    for factor in source_factors:
        name = str(getattr(factor, "name", "عامل"))
        score = float(getattr(factor, "score", 0.0) or 0.0)
        weight = max(0.0, float(getattr(factor, "weight", 0.0) or 0.0))
        original = raw_factors.get(name) if isinstance(raw_factors, dict) else None
        factor_meta = getattr(factor, "metadata", {}) or {}
        factors.append({
            "name": name,
            "score": _safe_json(score),
            "weight": _safe_json(weight),
            "weighted_contribution": _safe_json((score * weight / total_weight) if total_weight > 0 else 0.0),
            "weighted_contribution_pct": _safe_json(round((score * weight / total_weight) * 100.0, 3) if total_weight > 0 else 0.0),
            "raw_score": _safe_json(original.get("score")) if isinstance(original, dict) else _safe_json(score),
            "raw_weight": _safe_json(original.get("weight")) if isinstance(original, dict) else _safe_json(weight),
            "quality": _safe_json(factor_meta.get("quality", 1.0)),
            "active": bool(weight > 0.0),
            "detail": str(getattr(factor, "detail", "")),
            "metadata": _safe_json(factor_meta),
        })
    history_points = []
    history_df = metadata.get("_ai_price_history")
    if history_df is not None and not getattr(history_df, "empty", True):
        try:
            cols = [c for c in ("date", "close") if c in history_df.columns]
            if len(cols) == 2:
                recent = history_df[cols].tail(120).copy()
                recent["date"] = recent["date"].astype(str)
                recent["close"] = pd.to_numeric(recent["close"], errors="coerce")
                recent = recent.dropna(subset=["close"])
                history_points = _safe_json(recent.to_dict("records"))
        except Exception:
            history_points = []
    probability_model = metadata.get("probability_model", {}) or {}
    fitted_probability = bool(probability_model.get("fitted"))
    calibrated_probability = fitted_probability and bool(probability_model.get("calibrated"))
    try:
        from runtime_config import DECISION_MODE
    except Exception:
        DECISION_MODE = "paper"
    decision_mode = str(metadata.get("decision_mode") or probability_model.get("decision_mode") or DECISION_MODE).lower()
    raw_horizon_models = metadata.get("probability_models_by_horizon") or {}
    horizon_models = {
        str(code): _sanitize_probability_model(model, decision_mode)
        for code, model in raw_horizon_models.items()
        if isinstance(model, dict)
    } if isinstance(raw_horizon_models, dict) else {}
    raw_horizon_errors = metadata.get("probability_horizon_errors") or {}
    probability_model_payload = _sanitize_probability_model(probability_model, decision_mode)
    probability_model_payload["horizon_models"] = horizon_models
    probability_model_payload["horizon_errors"] = _safe_json(raw_horizon_errors)
    probability_model_payload["horizon_training"] = _safe_json(metadata.get("horizon_training") or {})
    probability_model_payload["horizon_training_status"] = str(metadata.get("horizon_training_status") or "")
    probability_model_payload["horizon_training_candidate_count"] = int(metadata.get("horizon_training_candidate_count", 0) or 0)
    probability_model_payload["horizon_training_promoted_count"] = int(metadata.get("horizon_training_promoted_count", 0) or 0)
    probability_model_payload["selected_horizon"] = str(
        metadata.get("selected_horizon") or probability_model.get("horizon_code") or ""
    )
    raw_decision = metadata.get("final_decision", {}) or {}
    decision_payload = dict(raw_decision) if isinstance(raw_decision, dict) else {}
    decision_gate = metadata.get("decision_gate", {}) or {}
    gate_ready = isinstance(decision_gate, dict) and str(decision_gate.get("status", "")).upper() == "READY"
    risk_gate = str(decision_payload.get("risk_gate", "")).lower()
    action_type = str(decision_payload.get("action_type", "")).upper()
    decision_label = str(decision_payload.get("label", "")).strip()
    model_health = str(decision_payload.get("model_health", "")).lower()
    decision_code = "WAIT"
    advisory_learning_states = {
        "not_fitted", "insufficient_oos", "uncalibrated",
        "weak_selection_auc", "no_selection_brier_skill",
        "poor_selection_calibration", "no_valid_champion",
        "probability_missing_or_invalid",
    }
    try:
        from runtime_config import MIN_DATA_QUALITY, MIN_META_TRADE_QUALITY
    except Exception:
        MIN_DATA_QUALITY, MIN_META_TRADE_QUALITY = 0.70, 65.0
    try:
        factor_count = int(decision_payload.get("directional_factor_count", 0) or 0)
        support_pct = float(decision_payload.get("directional_factor_support_pct", 0.0) or 0.0)
        factor_strength = abs(float(decision_payload.get("factor_score", 0.0) or 0.0))
        trade_quality = float(decision_payload.get("trade_quality_score", 0.0) or 0.0)
        report_quality = float(getattr(report, "data_quality", 0.0) or 0.0)
        finite_metrics = all(math.isfinite(value) for value in (
            support_pct, factor_strength, trade_quality, report_quality
        ))
    except (TypeError, ValueError, OverflowError):
        factor_count, support_pct = 0, 0.0
        factor_strength = trade_quality = report_quality = 0.0
        finite_metrics = False
    directional_fallback_eligible = bool(
        decision_payload.get("decision_basis") == "multi_factor_directional_evidence"
        and (model_health == "ok" or model_health in advisory_learning_states)
        and finite_metrics
        and factor_count >= 3
        and support_pct >= 67.0
        and factor_strength >= 0.30
        and trade_quality >= float(MIN_META_TRADE_QUALITY)
        and report_quality >= float(MIN_DATA_QUALITY)
        and str(decision_payload.get("volatility_context", "")).lower() != "extreme"
    )
    if gate_ready and risk_gate == "passed" and (model_health == "ok" or directional_fallback_eligible):
        if action_type == "LONG_ENTRY" and decision_label in {"خرید", "BUY"}:
            decision_code = "BUY"
        elif action_type == "LONG_EXIT" and decision_label in {"فروش", "SELL"}:
            decision_code = "SELL"
    decision_payload["decision_code"] = decision_code
    probability_candidate = _finite_probability(getattr(report, "probability_up", None))
    probability_eligible = calibrated_probability and model_health == "ok" and probability_candidate is not None
    probability_up = probability_candidate if probability_eligible else None
    probability_model_payload["probability_eligible"] = bool(probability_eligible)
    probability_model_payload["probability_up"] = probability_up
    probability_model_payload["probability_down"] = (1.0 - probability_up) if probability_up is not None else None
    probability_model_payload["probability_status"] = (
        "calibrated" if probability_eligible
        else "not_fitted" if not fitted_probability
        else "uncalibrated" if not calibrated_probability
        else "not_eligible"
    )
    probability_status = (
        "calibrated" if probability_eligible
        else "uncalibrated" if fitted_probability and not calibrated_probability
        else "not_eligible" if fitted_probability
        else "not_fitted"
    )
    return {
        "symbol": str(getattr(report, "symbol", "نامشخص")),
        "price": _safe_json(price),
        "price_quote": _safe_json(metadata.get("price_quote", {})),
        "price_updated_at": _safe_json((metadata.get("price_quote") or {}).get("updated_at")),
        "price_provider": str((metadata.get("price_quote") or {}).get("provider", "historical candle")),
        "price_age_seconds": _safe_json((metadata.get("price_quote") or {}).get("age_seconds")),
        "price_timestamp_status": str((metadata.get("price_quote") or {}).get("timestamp_status", "")),
        "price_unit": str((metadata.get("price_quote") or {}).get("unit", "نامشخص")),
        "price_is_live": bool((metadata.get("price_quote") or {}).get("is_live_quote", False)),
        # Preserve the provider lineage created by watchlist_analysis. Without
        # these fields the UI can show scores but cannot audit where each asset
        # history and its supporting market context actually came from.
        "data_source": _safe_json(metadata.get("data_source") or {}),
        "data_sources": _safe_json(metadata.get("data_sources") or {}),
        "internal_research_signal": _safe_json(metadata.get("internal_research_signal", {})),
        "score": _safe_json(getattr(report, "final_score", None)),
        "factor_recommendation": str(getattr(report, "recommendation", "نامشخص")),
        "horizon": str(getattr(report, "time_horizon", "")),
        "horizon_days": int(metadata.get("analysis_horizon_days") or probability_model.get("horizon_spec", {}).get("horizon_days", 0) or 0),
        "observation_as_of": str(
            metadata.get("as_of")
            or ((metadata.get("price_quote") or {}).get("last_trade_at"))
            or ((metadata.get("price_quote") or {}).get("updated_at"))
            or ""
        ),
        "probability_up": _safe_json(probability_up),
        "probability_status": probability_status,
        "decision_code": decision_code,
        "data_quality": _safe_json(getattr(report, "data_quality", None)),
        "regime": str(getattr(report, "regime", "unknown")),
        "as_of": _safe_json(metadata.get("as_of")),
        "as_of_source": str(metadata.get("as_of_source", "historical_candle_fallback")),
        "decision_gate": _safe_json(decision_gate),
        "final_decision": _safe_json(decision_payload),
        "probability_model": _safe_json(probability_model_payload),
        "horizon_models": _safe_json(horizon_models),
        "horizon_errors": _safe_json(raw_horizon_errors),
        "risk_context": _safe_json(metadata.get("risk_context", {})),
        "event_risk": _safe_json(metadata.get("event_risk", {})),
        "ai_second_opinion": _safe_json(metadata.get("ai_second_opinion", {})),
        "learning_context": _safe_json(metadata.get("learning_context", {})),
        "learning_applied": bool(metadata.get("learning_applied", False)),
        "learning_selection": _safe_json(metadata.get("learning_selection", "none")),
        "source_quality": _safe_json(metadata.get("source_quality", {})),
        "source_quality_summary": _safe_json(metadata.get("source_quality_summary", {})),
        "data_quality_gate": _safe_json(metadata.get("data_quality_gate", {})),
        "point_in_time_alignment": _safe_json(metadata.get("point_in_time_alignment", {})),
        "quotes": _safe_json(metadata.get("quotes", {})),
        "currency_context": _safe_json(metadata.get("currency_context", {})),
        "dual_quote_alignment": _safe_json(metadata.get("dual_quote_alignment", {})),
        "cross_market_latest": _safe_json(metadata.get("cross_market_latest", {})),
        "evidence_snapshot": _safe_json(metadata.get("evidence_snapshot", {})),
        "web_research": _safe_json(metadata.get("web_research", {})),
        "factor_summary": {
            "total": len(factors),
            "active": sum(1 for item in factors if item["active"]),
            "positive": sum(1 for item in factors if item["active"] and float(item["score"] or 0) > 0),
            "negative": sum(1 for item in factors if item["active"] and float(item["score"] or 0) < 0),
            "neutral": sum(1 for item in factors if item["active"] and float(item["score"] or 0) == 0),
            "total_weight": _safe_json(total_weight),
        },
        "factor_engine_version": str(metadata.get("factor_engine_version", "1.x")),
        "factors": factors,
        "history": history_points,
        "journal_id": decision_ids.get(str(getattr(report, "symbol", ""))),
    }


def _humanize_provider_error(raw_error: Any) -> str:
    """Convert common transport failures into actionable Persian messages."""
    raw = str(raw_error or "").strip()
    lowered = raw.lower()
    if "403" in lowered or "forbidden" in lowered:
        return "دسترسی درخواست از سمت سرویس‌دهنده رد شد (HTTP 403)"
    if "429" in lowered or "too many requests" in lowered or "rate limit" in lowered:
        return "محدودیت تعداد درخواست‌های سرویس‌دهنده فعال شده است (HTTP 429)"
    if "timeout" in lowered or "timed out" in lowered:
        return "سرویس در مهلت تعیین‌شده پاسخ نداد؛ اتصال یا زمان پاسخ را بررسی کن"
    if "connectionerror" in lowered or "name or service not known" in lowered or "name resolution" in lowered:
        return "اتصال به سرویس برقرار نشد؛ اینترنت یا دسترسی شبکه را بررسی کن"
    if "sslerror" in lowered or "certificate verify failed" in lowered:
        return "اعتبارسنجی اتصال امن سرویس ناموفق بود"
    if "empty" in lowered or "no candles" in lowered or "no data" in lowered:
        return "سرویس داده‌ای برای این نماد یا بازه برنگرداند"
    return raw[:280] or "علت فنی از سوی سرویس گزارش نشده است"


def _build_data_readiness(
    validation: dict[str, Any],
    diagnostics: dict[str, Any] | None,
    *,
    synthetic: bool = False,
) -> dict[str, Any]:
    """Separate required watchlist failures from optional context/provider warnings."""
    diagnostics = diagnostics if isinstance(diagnostics, dict) else {}
    count = int(validation.get("count") or 0)
    missing = [str(item) for item in (validation.get("missing") or [])]
    complete = bool(validation.get("ok"))
    market_errors = list(diagnostics.get("market_errors") or [])
    macro_errors = list(diagnostics.get("macro_errors") or [])
    ai_errors = list(diagnostics.get("ai_errors") or [])
    fallbacks = list(diagnostics.get("provider_fallbacks") or [])

    def normalize(items):
        normalized = []
        for item in items:
            if not isinstance(item, dict):
                normalized.append({"provider": "منبع داده", "error": str(item), "message": _humanize_provider_error(item)})
                continue
            raw = str(item.get("error") or item.get("fallback_reason") or item.get("reason") or "")
            normalized.append({
                "provider": str(item.get("provider") or item.get("asset") or item.get("primary_provider") or "منبع داده"),
                "error": raw[:420],
                "message": _humanize_provider_error(raw),
            })
        return normalized

    blocking_errors = normalize(market_errors) if not complete else []
    optional_errors = {
        "macro": normalize(macro_errors),
        "ai": normalize(ai_errors),
    }
    normalized_fallbacks = normalize(fallbacks)

    if synthetic:
        status = "DEMO"
        message = "این گزارش با دادهٔ آزمایشی ساخته شده است و برای ارزیابی بازار واقعی معتبر نیست."
    elif complete:
        status = "COMPLETE"
        message = "گزارش کامل است: هر ۴ دارایی اصلی دریافت شده‌اند."
        optional_count = len(optional_errors["macro"]) + len(optional_errors["ai"]) + len(normalized_fallbacks)
        if optional_count:
            message += " بعضی منابع جانبی یا جایگزین محدودیت داشته‌اند، اما این موارد مانع تحلیل پایهٔ چهار دارایی نشده‌اند."
    elif count > 0:
        status = "PARTIAL"
        names = "، ".join(missing) if missing else "نامشخص"
        message = f"دادهٔ اصلی ناقص است: {count} از ۴ دارایی دریافت شد؛ موارد ناموجود: {names}."
        if blocking_errors:
            causes = [
                f"{item['provider']}: {item['message']}"
                for item in blocking_errors[:4]
            ]
            message += " علت‌های شناسایی‌شده: " + "؛ ".join(causes) + "."
        else:
            message += " برای دارایی‌های ناموجود، خطای provider ثبت نشده؛ اتصال شبکه و منبع نماد را بررسی کن."
    else:
        status = "UNAVAILABLE"
        message = "دادهٔ هیچ‌یک از چهار دارایی اصلی دریافت نشد؛ اتصال اینترنت و دسترسی به TSETMC/نوبیتکس را بررسی کن."
        if blocking_errors:
            causes = [
                f"{item['provider']}: {item['message']}"
                for item in blocking_errors[:4]
            ]
            message += " علت‌های شناسایی‌شده: " + "؛ ".join(causes) + "."

    return {
        "status": status,
        "received_assets": count,
        "required_assets": 4,
        "missing_assets": missing,
        "blocking_errors": blocking_errors,
        "optional_errors": optional_errors,
        "provider_fallbacks": normalized_fallbacks,
        "message": message,
    }


def run_watchlist_analysis(
    *,
    synthetic: bool = False,
    use_news: bool = False,
    use_ai: bool = False,
    use_orderbook: bool = False,
    record_to_journal: bool = True,
) -> dict[str, Any]:
    """Run the existing four-instrument NOVA pipeline and return display-safe data.

    Synthetic runs are explicitly non-persistent. Real runs retain the project's
    own evidence gates and journal policy.
    """
    if synthetic and record_to_journal:
        raise ValueError("تحلیل آزمایشی نباید وارد دفتر ثبت نتایج واقعی شود.")

    from watchlist_analysis import analyze_watchlist, validate_required_assets
    reports, journal_ids = analyze_watchlist(
        use_synthetic=synthetic,
        use_news=use_news,
        use_ai=use_ai,
        record_to_journal=bool(record_to_journal and not synthetic),
        use_orderbook=use_orderbook,
        strict_required_assets=False,
    )
    journal_ids = dict(journal_ids or {})
    pipeline_diagnostics = journal_ids.pop("_diagnostics", {})
    serialized = [_serialize_report(report, price, journal_ids) for report, price in reports]
    validation = validate_required_assets(reports)
    complete = bool(validation.get("ok"))
    data_readiness = _build_data_readiness(validation, pipeline_diagnostics, synthetic=synthetic)
    note = (
        "داده‌ها مصنوعی‌اند؛ این نتایج فقط برای آزمون‌اند و نباید مبنای تصمیم مالی قرار گیرند."
        if synthetic else data_readiness["message"]
    )

    quality_values = [float(item.get("data_quality") or 0.0) for item in serialized]
    average_quality = (sum(quality_values) / len(quality_values)) if quality_values else 0.0
    fitted_models = sum(1 for item in serialized if (item.get("probability_model") or {}).get("fitted"))
    calibrated_models = sum(1 for item in serialized if (item.get("probability_model") or {}).get("calibrated"))
    decision_ready = sum(1 for item in serialized if (item.get("final_decision") or {}).get("risk_gate") == "passed")
    blocked = sum(1 for item in serialized if str((item.get("final_decision") or {}).get("risk_gate", "")).startswith("blocked"))
    if complete and calibrated_models == 0 and not synthetic:
        note += " مدل احتمال کالیبره‌شدهٔ آماده برای هیچ‌کدام از دارایی‌ها پیدا نشد؛ امتیاز عوامل را نباید با احتمال موفقیت اشتباه گرفت."
    analysis_summary = {
        "assets_completed": len(serialized),
        "assets_required": 4,
        "average_data_quality_pct": round(average_quality * 100.0, 1),
        "factors_total": sum(item.get("factor_summary", {}).get("total", 0) for item in serialized),
        "factors_active": sum(item.get("factor_summary", {}).get("active", 0) for item in serialized),
        "fitted_probability_models": fitted_models,
        "calibrated_probability_models": calibrated_models,
        "decisions_passed_risk_gates": decision_ready,
        "decisions_blocked": blocked,
        "assets_with_ai_opinion": sum(1 for item in serialized if item.get("ai_second_opinion")),
        "factor_engine_version": "2.0",
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_mode": "SYNTHETIC_DEMO" if synthetic else "LIVE_PROVIDER_DATA",
        "is_synthetic": synthetic,
        "read_only": True,
        "order_execution_enabled": False,
        "recorded": bool(journal_ids),
        "journal_ids": journal_ids,
        "diagnostics": _safe_json(pipeline_diagnostics),
        "asset_count": len(serialized),
        "required_asset_count": 4,
        "complete_watchlist": complete,
        "validation": validation,
        "missing_assets": validation.get("missing", []),
        "data_readiness": data_readiness,
        "decision_evidence_ready": complete and not synthetic and all(
            (item.get("decision_gate") or {}).get("status") == "READY" for item in serialized
        ),
        "analysis_summary": analysis_summary,
        "assets": serialized,
        "note": note,
    }


def run_backtest_job(
    *,
    symbol: str = "BTC/USDT",
    strategy_name: str = "trend_follow_rsi",
    starting_balance: float = 10000.0,
    risk_pct: float = 1.0,
    synthetic: bool = True,
) -> dict[str, Any]:
    """Use the existing CLI/backtester implementation; no new strategy is added."""
    if starting_balance <= 0:
        raise ValueError("سرمایه اولیه باید بیشتر از صفر باشد.")
    if not 0 < risk_pct <= 5:
        raise ValueError("ریسک هر معامله باید در بازه بزرگ‌تر از صفر و حداکثر ۵ درصد باشد.")
    from bot import run_backtest
    results, trades = run_backtest(
        symbol=symbol,
        market="crypto",
        strategy_name=strategy_name,
        account_balance=float(starting_balance),
        risk_pct=float(risk_pct),
        use_synthetic=bool(synthetic),
        news_filter=False,
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_mode": "SYNTHETIC_DEMO" if synthetic else "LIVE_PROVIDER_DATA",
        "results": _safe_json(results),
        "trades": _safe_json(trades),
        "trade_count": len(trades or []),
    }



_LEARNING_ASSET_SPECS = (
    ("AYAR_TSETMC", "عیار (طلا)"),
    ("SILVER_NOVA", "سیلور (نقره)"),
    ("BTC_NOBITEX", "BTC/Nobitex"),
    ("ETH_NOBITEX", "ETH/Nobitex"),
)


def _learning_asset_id(symbol: Any) -> str | None:
    """Map exact registered instrument aliases to one of NOVA's four assets."""
    try:
        from instrument_registry import resolve
        instrument_id = str(resolve(str(symbol or "")).instrument_id)
    except Exception:
        return None
    if instrument_id == "AYAR_TSETMC":
        return "AYAR_TSETMC"
    if instrument_id == "SILVER_NOVA":
        return "SILVER_NOVA"
    if instrument_id.startswith("BTC_NOBITEX_"):
        return "BTC_NOBITEX"
    if instrument_id.startswith("ETH_NOBITEX_"):
        return "ETH_NOBITEX"
    return None


def _learning_row_has_raw_features(row: dict) -> bool:
    """Count only resolved rows with at least three finite, numeric raw factors."""
    factors = row.get("factors")
    if not isinstance(factors, dict):
        return False
    usable = 0
    for value in factors.values():
        if not isinstance(value, dict):
            continue
        try:
            score = float(value.get("score"))
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(score):
            usable += 1
    return usable >= 3


def build_learning_coverage(entries: list[dict], *, min_samples: int = 100,
                            now: datetime | None = None) -> dict[str, Any]:
    """Return a complete four-asset × standard-horizon coverage matrix.

    A sample is learnable only after its real market outcome is resolved and it
    contains at least three finite raw factor values. Missing groups are emitted
    as zero-count rows rather than silently omitted from the UI.
    """
    from trade_journal import STANDARD_HORIZONS_DAYS

    required = max(100, int(min_samples))
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    horizons = tuple(sorted({int(day) for day in STANDARD_HORIZONS_DAYS if int(day) > 0}))
    counters: dict[str, dict[int, dict[str, int]]] = {
        asset_id: {
            day: {
                "resolved": 0, "pending": 0, "overdue": 0,
                "feature_eligible_resolved": 0, "invalid_outcomes": 0,
            }
            for day in horizons
        }
        for asset_id, _ in _LEARNING_ASSET_SPECS
    }
    unmapped: dict[str, int] = {}
    unsupported_horizons: dict[str, int] = {}

    for row in entries if isinstance(entries, list) else []:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "نامشخص").strip() or "نامشخص"
        asset_id = _learning_asset_id(symbol)
        if asset_id is None:
            unmapped[symbol] = unmapped.get(symbol, 0) + 1
            continue
        try:
            day = int(row.get("horizon_days") or 0)
        except (TypeError, ValueError, OverflowError):
            day = 0
        if day not in counters[asset_id]:
            key = f"{symbol}|h{day}"
            unsupported_horizons[key] = unsupported_horizons.get(key, 0) + 1
            continue

        bucket = counters[asset_id][day]
        raw_outcome = row.get("outcome_return_pct")
        if raw_outcome is None:
            bucket["pending"] += 1
            raw_due = row.get("resolve_after")
            try:
                due_at = datetime.fromisoformat(str(raw_due).replace("Z", "+00:00"))
                if due_at.tzinfo is None:
                    due_at = due_at.replace(tzinfo=timezone.utc)
                if due_at.astimezone(timezone.utc) <= current:
                    bucket["overdue"] += 1
            except (TypeError, ValueError, OverflowError):
                # An unknown due date is pending, but never falsely counted overdue.
                pass
            continue

        try:
            outcome = float(raw_outcome)
        except (TypeError, ValueError, OverflowError):
            bucket["invalid_outcomes"] += 1
            continue
        if not math.isfinite(outcome):
            bucket["invalid_outcomes"] += 1
            continue
        bucket["resolved"] += 1
        if _learning_row_has_raw_features(row):
            bucket["feature_eligible_resolved"] += 1

    assets: list[dict[str, Any]] = []
    total_resolved = 0
    total_pending = 0
    total_overdue = 0
    total_feature_eligible = 0
    ready_horizons = 0
    for asset_id, label in _LEARNING_ASSET_SPECS:
        rows = []
        asset_resolved = 0
        asset_pending = 0
        asset_ready = 0
        for day in horizons:
            counts = counters[asset_id][day]
            eligible = counts["feature_eligible_resolved"]
            ready = eligible >= required
            remaining = max(0, required - eligible)
            row = {
                "days": day,
                "resolved": counts["resolved"],
                "pending": counts["pending"],
                "overdue": counts["overdue"],
                "feature_eligible_resolved": eligible,
                "invalid_outcomes": counts["invalid_outcomes"],
                "required": required,
                "remaining": remaining,
                "coverage_pct": round(min(100.0, eligible / required * 100.0), 2),
                "coverage_fraction": round(min(1.0, eligible / required), 4),
                "ready": ready,
            }
            rows.append(row)
            asset_resolved += counts["resolved"]
            asset_pending += counts["pending"]
            asset_ready += int(ready)
            total_resolved += counts["resolved"]
            total_pending += counts["pending"]
            total_overdue += counts["overdue"]
            total_feature_eligible += eligible
            ready_horizons += int(ready)
        assets.append({
            "instrument_id": asset_id,
            "symbol": label,
            "resolved": asset_resolved,
            "pending": asset_pending,
            "ready_horizons": asset_ready,
            "horizon_count": len(horizons),
            "horizons": rows,
        })

    expected_contexts = len(_LEARNING_ASSET_SPECS) * len(horizons)
    return {
        "schema_version": 1,
        "generated_at": current.isoformat(),
        "minimum_resolved_per_asset_horizon": required,
        "assets": assets,
        "summary": {
            "expected_contexts": expected_contexts,
            "ready_contexts": ready_horizons,
            "resolved_observations": total_resolved,
            "pending_observations": total_pending,
            "overdue_observations": total_overdue,
            "feature_eligible_resolved": total_feature_eligible,
            "unmapped_symbol_rows": sum(unmapped.values()),
            "unsupported_horizon_rows": sum(unsupported_horizons.values()),
        },
        "unmapped_symbols": [
            {"symbol": symbol, "count": count}
            for symbol, count in sorted(unmapped.items())
        ],
        "unsupported_horizons": [
            {"key": key, "count": count}
            for key, count in sorted(unsupported_horizons.items())
        ],
    }

def run_learning_job(*, update_outcomes: bool = False, min_samples: int = 100) -> dict[str, Any]:
    """Resolve due market outcomes, import safe raw archives, then run guarded learning."""
    import trade_journal

    archive_backfill = trade_journal.backfill_from_analysis_history()
    updated = None
    if update_outcomes:
        from watchlist_analysis import _current_price_for_journal, _history_for_journal
        updated = trade_journal.auto_check_outcomes(
            lambda symbol: _current_price_for_journal(symbol, False),
            history_fetcher_fn=lambda symbol: _history_for_journal(symbol, False),
        )
    entries = trade_journal._load_journal()
    resolved = [row for row in entries if row.get("outcome_return_pct") is not None]
    unresolved = [row for row in entries if row.get("outcome_return_pct") is None]
    from evolutionary_learner import context_key
    resolved_context_counts = {}
    resolved_symbol_horizon_counts = {}
    for row in resolved:
        key = context_key(row)
        resolved_context_counts[key] = resolved_context_counts.get(key, 0) + 1
        symbol = str(row.get("symbol") or "GLOBAL").upper()
        try:
            horizon = int(row.get("horizon_days") or 0)
        except Exception:
            horizon = 0
        pooled_key = f"{symbol}|h{horizon}|all"
        resolved_symbol_horizon_counts[pooled_key] = resolved_symbol_horizon_counts.get(pooled_key, 0) + 1
    minimum_per_context = max(100, int(min_samples))
    learning_coverage = build_learning_coverage(entries, min_samples=minimum_per_context)
    contexts_ready = sum(1 for count in resolved_context_counts.values() if count >= minimum_per_context)
    pooled_contexts_ready = sum(
        1 for count in resolved_symbol_horizon_counts.values()
        if count >= minimum_per_context
    )
    learning = trade_journal.learn_from_journal(min_samples=minimum_per_context)
    try:
        source_trust = trade_journal.learn_source_trust()
    except Exception as exc:
        source_trust = {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "outcomes_updated": updated,
        "archive_backfill": _safe_json(archive_backfill),
        "journal_stats": {
            "total_observations": len(entries),
            "resolved_observations": len(resolved),
            "unresolved_observations": len(unresolved),
            "minimum_resolved_per_context": minimum_per_context,
            "resolved_context_counts": resolved_context_counts,
            "resolved_symbol_horizon_counts": resolved_symbol_horizon_counts,
            "contexts_ready_for_training": contexts_ready,
            "pooled_contexts_ready_for_training": pooled_contexts_ready,
            "contexts_below_minimum": {
                key: count for key, count in resolved_context_counts.items()
                if count < minimum_per_context
            },
            "eligible_for_outcome_learning": sum(
                1 for row in resolved
                if isinstance(row.get("factors"), dict) and len(row.get("factors") or {}) >= 3
            ),
        },
        "learning": _safe_json(learning),
        "learning_coverage": _safe_json(learning_coverage),
        "source_trust": _safe_json(source_trust),
    }


def record_manual_outcome(entry_id: str, *, outcome_price: float | None = None,
                          outcome_return_pct: float | None = None, feedback: str | None = None) -> None:
    """Delegate manual outcome handling to the existing immutable-lifecycle-aware journal API."""
    if outcome_price is not None and outcome_price <= 0:
        raise ValueError("قیمت نتیجه باید مثبت باشد.")
    if outcome_price is None and outcome_return_pct is None:
        raise ValueError("قیمت نتیجه یا درصد بازده را وارد کن.")
    import trade_journal
    trade_journal.record_manual_outcome(
        entry_id,
        outcome_price=outcome_price,
        outcome_return_pct=outcome_return_pct,
        user_feedback=feedback,
    )


def run_readonly_health_check(*, include_gemini: bool = False, timeout: float = 5.0) -> dict[str, Any]:
    """Run the project's existing read-only external integration probes."""
    from integration_health import run_live_smoke
    return _safe_json(run_live_smoke(include_gemini=include_gemini, timeout=float(timeout)))


def list_champion_models() -> list[dict[str, Any]]:
    from runtime_config import MODEL_REGISTRY_DIR
    folder = Path(MODEL_REGISTRY_DIR)
    rows = []
    if not folder.exists():
        return rows
    for path in sorted(folder.glob("*_champion.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            meta = payload.get("model", {}) or {}
            rows.append({
                "file": path.name,
                "symbol": payload.get("symbol"),
                "horizon": payload.get("horizon"),
                "model_version": payload.get("model_version"),
                "role": payload.get("role"),
                "created_at": payload.get("created_at"),
                "model_available_at": payload.get("model_available_at"),
                "model_meta": _safe_json(meta),
            })
        except Exception as exc:
            rows.append({"file": path.name, "error": f"{type(exc).__name__}: {exc}"})
    return rows
