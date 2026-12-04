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



def _build_research_opportunity(
    report: Any,
    *,
    research_signal: dict[str, Any],
    decision: dict[str, Any],
    decision_gate: dict[str, Any],
    decision_code: str,
) -> dict[str, Any]:
    """Create a transparent, conditional spot-market setup; never a trade order.

    The setup uses the same point-in-time OHLCV frame already analyzed by NOVA.
    Its ATR levels are scenario markers, not calibrated profit probabilities.
    """
    metadata = getattr(report, "metadata", {}) or {}
    symbol = str(getattr(report, "symbol", "دارایی"))
    quote = metadata.get("price_quote") if isinstance(metadata.get("price_quote"), dict) else {}
    data_sources = metadata.get("data_sources") if isinstance(metadata.get("data_sources"), dict) else {}
    try:
        quality = float(getattr(report, "data_quality", 0.0) or 0.0)
    except (TypeError, ValueError, OverflowError):
        quality = float("nan")
    chart_score = _finite_return(research_signal.get("chart_score"))
    coverage = _finite_return(research_signal.get("evidence_coverage"))
    coverage = min(1.0, max(0.0, coverage or 0.0))
    recommendation = str(research_signal.get("recommendation") or "WAIT").upper()
    risk_status = str(
        decision.get("volatility_context")
        or (metadata.get("risk_context") or {}).get("risk_status")
        or "unknown"
    ).lower()
    event = metadata.get("event_risk") if isinstance(metadata.get("event_risk"), dict) else {}
    event_score = None
    if isinstance(event, dict) and not event.get("unavailable"):
        raw_event_score = event.get("score")
        if not isinstance(raw_event_score, bool):
            try:
                event_score = float(raw_event_score)
            except (TypeError, ValueError, OverflowError):
                event_score = None

    def unavailable(status: str, reason: str) -> dict[str, Any]:
        return {
            "status": status, "eligible": False, "trade_approved": False,
            "priority_score": 0.0, "direction": "NONE",
            "reason": reason, "blockers": [reason],
            "is_probability": False, "price_unit": "",
            "entry_trigger": None, "stop_loss": None,
            "target_1": None, "target_2": None,
        }

    if bool(metadata.get("is_synthetic")):
        return unavailable("DEMO_ONLY", "دادهٔ آزمایشی است و برای فرصت بازار واقعی استفاده نمی‌شود.")
    provider_name = str(quote.get("provider") or "").strip().lower()
    timestamp_status = str(quote.get("timestamp_status") or "").strip().lower()
    age_seconds = _finite_return(quote.get("age_seconds"))
    limitations = {str(value) for value in (research_signal.get("limitations") or [])}
    if "synthetic" in provider_name or timestamp_status == "synthetic":
        return unavailable("DEMO_ONLY", "دادهٔ آزمایشی است و برای فرصت بازار واقعی استفاده نمی‌شود.")
    if not math.isfinite(quality) or not 0.0 <= quality <= 1.0:
        return unavailable("BLOCKED_DATA", "امتیاز کیفیت داده ناموجود یا خارج از بازه معتبر است.")
    if quality < 0.70:
        return unavailable("BLOCKED_DATA", "کیفیت تاریخچه زیر حداقل قابل‌قبول NOVA است.")
    if not provider_name or timestamp_status not in {"verified", "historical"}:
        return unavailable("BLOCKED_DATA", "منبع یا زمان مرجع قیمت معتبر و قابل‌تأیید نیست.")
    if age_seconds is None or not math.isfinite(age_seconds) or age_seconds < 0:
        return unavailable("BLOCKED_DATA", "سن قیمت مرجع ناموجود یا نامعتبر است.")
    from market_calendar import instrument_freshness_limit_hours
    freshness_limit_hours = instrument_freshness_limit_hours(symbol, default_hours=24.0)
    if age_seconds > freshness_limit_hours * 3600.0:
        return unavailable(
            "BLOCKED_DATA",
            f"مظنه از پنجره تازگی این بازار ({freshness_limit_hours:g} ساعت) قدیمی‌تر است."
        )
    if limitations.intersection({
        "market_price_stale_for_market_session",
        "market_price_older_than_24_hours",
        "quote_timestamp_unverified",
    }):
        return unavailable("BLOCKED_DATA", "محدودیت تازگی یا زمان‌سنجی قیمت، سناریو را متوقف کرده است.")
    if risk_status not in {"normal", "elevated"}:
        return unavailable("RISK_BLOCKED", "وضعیت نوسان معتبر نیست یا ریسک آن بیش از حد مجاز است.")
    if event_score is None or not math.isfinite(event_score) or not 0.0 <= event_score <= 1.0:
        return unavailable("RISK_BLOCKED", "ارزیابی ریسک رویداد ناقص یا خارج از بازه معتبر است.")
    if event_score >= 0.80:
        return unavailable("RISK_BLOCKED", "ریسک رویداد/خبر بالا است؛ ورود تازه مسدود شد.")

    frame = metadata.get("_ai_price_history")
    if frame is None or getattr(frame, "empty", True):
        return unavailable("INSUFFICIENT_HISTORY", "تاریخچهٔ OHLCV برای محاسبهٔ سطوح وجود ندارد.")
    try:
        if not all(column in frame.columns for column in ("high", "low", "close")):
            return unavailable("INSUFFICIENT_HISTORY", "تاریخچه فاقد سقف، کف یا قیمت پایانی معتبر است.")
        bars = frame[["high", "low", "close"]].copy()
        for column in ("high", "low", "close"):
            bars[column] = pd.to_numeric(bars[column], errors="coerce")
        bars = bars.replace([float("inf"), float("-inf")], float("nan")).dropna()
        bars = bars[(bars["high"] > 0) & (bars["low"] > 0) & (bars["close"] > 0)]
        bars = bars[(bars["high"] >= bars["low"])].tail(180)
        if len(bars) < 55:
            return unavailable("INSUFFICIENT_HISTORY", "برای سنجش روند میان‌مدت حداقل ۵۵ کندل سالم لازم است.")

        close = bars["close"]
        previous_close = close.shift(1)
        true_range = pd.concat(
            [
                bars["high"] - bars["low"],
                (bars["high"] - previous_close).abs(),
                (bars["low"] - previous_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr_series = true_range.rolling(14, min_periods=14).mean()
        atr_value = float(atr_series.iloc[-1])
        last_close = float(close.iloc[-1])
        last_high = float(bars["high"].iloc[-1])
        ema20_series = close.ewm(span=20, adjust=False).mean()
        ema50_series = close.ewm(span=50, adjust=False).mean()
        ema20 = float(ema20_series.iloc[-1])
        ema50 = float(ema50_series.iloc[-1])
        delta = close.diff()
        gains = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
        losses = -delta.clip(upper=0).ewm(alpha=1 / 14, adjust=False).mean()
        avg_gain = float(gains.iloc[-1])
        avg_loss = float(losses.iloc[-1])
        rsi14 = 100.0 if avg_loss <= 1e-12 and avg_gain > 0 else (
            50.0 if avg_loss <= 1e-12 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
        )
        ema_rising = bool(float(ema20_series.iloc[-1]) > float(ema20_series.iloc[-6]))
    except Exception as exc:
        return unavailable(
            "INSUFFICIENT_HISTORY",
            f"محاسبهٔ سناریوی تکنیکال کامل نشد: {type(exc).__name__}",
        )

    if not all(math.isfinite(value) for value in (atr_value, last_close, last_high, ema20, ema50, rsi14)):
        return unavailable("INSUFFICIENT_HISTORY", "مقادیر ATR، EMA یا RSI معتبر نیستند.")
    if atr_value <= 0 or last_close <= 0:
        return unavailable("INSUFFICIENT_HISTORY", "دامنهٔ نوسان برای ساخت سطوح معتبر کافی نیست.")

    try:
        factor_count = int(decision.get("directional_factor_count", 0) or 0)
        support_pct = float(decision.get("directional_factor_support_pct", 0.0) or 0.0)
        predictive_factor_count = int(decision.get("predictive_factor_count", 0) or 0)
    except (TypeError, ValueError, OverflowError):
        factor_count, support_pct, predictive_factor_count = 0, 0.0, 0
    if factor_count <= 0 or support_pct <= 0:
        factor_rows = []
        total_weight = aligned_weight = 0.0
        for factor in list(getattr(report, "factors", []) or []):
            try:
                weight = float(getattr(factor, "weight", 0.0) or 0.0)
                score = float(getattr(factor, "score", 0.0) or 0.0)
                factor_quality = float((getattr(factor, "metadata", {}) or {}).get("quality", 0.75))
                if weight > 0 and factor_quality >= 0.45 and all(
                    math.isfinite(number) for number in (weight, score, factor_quality)
                ):
                    factor_rows.append((weight, score))
            except (TypeError, ValueError, OverflowError):
                continue
        total_weight = sum(weight for weight, _ in factor_rows)
        aligned_weight = sum(weight for weight, score in factor_rows if score >= 0.12)
        factor_count = len(factor_rows)
        support_pct = 100.0 * aligned_weight / total_weight if total_weight else 0.0
    support_pct = min(100.0, max(0.0, support_pct))

    bullish_chart = chart_score is not None and chart_score >= 0.12
    bearish_chart = chart_score is not None and chart_score <= -0.12
    trend_confirmed = bool(last_close > ema20 > ema50 and ema_rising)
    momentum_confirmed = 48.0 <= rsi14 <= 72.0
    quality_ok = quality >= 0.70
    factor_confirmation = factor_count >= 3 and support_pct >= 67.0 and predictive_factor_count >= 1
    hard_blockers = []
    if not quality_ok:
        hard_blockers.append("کیفیت داده ناکافی")
    if not trend_confirmed:
        hard_blockers.append("روند EMA20/EMA50 هنوز صعودی و تأییدشده نیست")
    if not momentum_confirmed:
        hard_blockers.append("RSI خارج از محدودهٔ مناسب سناریوی ورود است")
    if not factor_confirmation:
        hard_blockers.append("حداقل سه عامل معتبر با هم‌جهتی ۶۷٪ فراهم نیست")

    signal_strength = max(0.0, min(1.0, chart_score or 0.0))
    priority_score = 100.0 * signal_strength * min(1.0, max(0.0, quality)) * (
        0.75 + 0.25 * coverage
    ) * (0.70 + 0.30 * support_pct / 100.0)
    direction = "LONG" if bullish_chart else "BEARISH" if bearish_chart else "NEUTRAL"

    if bearish_chart or recommendation == "SELL":
        status = "BEARISH"
        eligible = False
        reason = (
            "جهت شواهد منفی است؛ برای ورود خرید تازه مناسب نیست. "
            "NOVA در بازار اسپات از این وضعیت سیگنال فروش استقراضی نمی‌سازد."
        )
    elif not bullish_chart:
        status = "NEUTRAL"
        eligible = False
        reason = "امتیاز نموداری هنوز از آستانهٔ جهت‌دار عبور نکرده است."
    elif not trend_confirmed or not momentum_confirmed:
        status = "FORMING"
        eligible = False
        reason = "گرایش مثبت دیده می‌شود، اما روند یا مومنتوم هنوز تأیید کامل ندارد."
    elif not factor_confirmation:
        status = "WEAK_CONFIRMATION"
        eligible = False
        reason = "جهت نمودار مثبت است، اما اجماع سه عامل معتبر و حداقل ۶۷٪ هنوز کامل نیست."
    else:
        trade_approved = (
            str(decision_code).upper() == "BUY"
            and str(decision.get("risk_gate", "")).lower() == "passed"
            and str(decision_gate.get("status", "")).upper() == "READY"
        )
        status = "APPROVED_RESEARCH" if trade_approved else "WATCH_BREAKOUT"
        eligible = True
        reason = (
            "روند EMA20/EMA50، مومنتوم و اجماع عوامل معتبر هم‌جهت‌اند. "
            "ورود فقط پس از عبور قیمت از محرک شکست بررسی شود."
        )
        if not trade_approved:
            reason += " گیت نهایی معامله هنوز عبور نکرده؛ این سناریو مجوز اقدام نیست."

    entry_trigger = stop_loss = target_1 = target_2 = None
    if eligible:
        # A close above the last completed candle's high is the observable trigger.
        entry_trigger = last_high + 0.15 * atr_value
        stop_loss = entry_trigger - 1.5 * atr_value
        target_1 = entry_trigger + 2.0 * atr_value
        target_2 = entry_trigger + 3.0 * atr_value

    history_unit = (
        "USDT" if ("BTC" in symbol.upper() or "ETH" in symbol.upper())
        and str(data_sources.get("analysis_quote") or "").upper() == "USDT"
        else str(quote.get("unit") or "")
    )
    if not history_unit:
        history_unit = "واحد قیمت تاریخچه"
    return {
        "status": status,
        "eligible": bool(eligible),
        "trade_approved": bool(status == "APPROVED_RESEARCH"),
        "direction": direction,
        "priority_score": round(priority_score if bullish_chart else 0.0, 1),
        "chart_score": round(float(chart_score), 4) if chart_score is not None else None,
        "evidence_coverage": round(coverage, 3),
        "data_quality_pct": round(quality * 100.0, 1),
        "factor_count": factor_count,
        "factor_support_pct": round(support_pct, 1),
        "predictive_factor_count": predictive_factor_count,
        "trend_confirmed": trend_confirmed,
        "rsi_14": round(rsi14, 1),
        "ema_20": round(ema20, 8),
        "ema_50": round(ema50, 8),
        "atr_14": round(atr_value, 8),
        "atr_pct": round(100.0 * atr_value / last_close, 3),
        "reference_close": round(last_close, 8),
        "price_unit": history_unit,
        "entry_trigger": round(entry_trigger, 8) if entry_trigger is not None else None,
        "stop_loss": round(stop_loss, 8) if stop_loss is not None else None,
        "target_1": round(target_1, 8) if target_1 is not None else None,
        "target_2": round(target_2, 8) if target_2 is not None else None,
        "trigger_rule": "عبور قیمت از سقف آخرین کندل کامل + ۰٫۱۵ ATR(14)",
        "risk_rule": "حد ابطال ۱٫۵ ATR(14) پایین‌تر از محرک؛ اهداف ۲ و ۳ ATR",
        "reason": reason,
        "blockers": hard_blockers,
        "risk_gate": str(decision.get("risk_gate") or "unknown"),
        "decision_gate": str(decision_gate.get("status") or "unknown"),
        "horizon_days": int(metadata.get("analysis_horizon_days") or 0),
        "as_of": str(metadata.get("as_of") or ""),
        "is_probability": False,
        "method": "OHLCV + EMA20/EMA50 + RSI14 + ATR14 + chart_score و اجماع عوامل؛ سناریوی پژوهشی، نه احتمال سود یا سفارش.",
    }


def _build_opportunity_board(assets: list[dict[str, Any]]) -> dict[str, Any]:
    """Rank the four assets by research setup quality, not by win probability."""
    rows = []
    for asset in assets:
        setup = asset.get("research_opportunity") if isinstance(asset, dict) else None
        if not isinstance(setup, dict):
            continue
        row = {
            "symbol": str(asset.get("symbol") or "دارایی"),
            **setup,
        }
        rows.append(row)
    rows.sort(
        key=lambda row: (
            bool(row.get("eligible")),
            float(row.get("priority_score") or 0.0),
        ),
        reverse=True,
    )
    for index, row in enumerate(rows, start=1):
        row["rank"] = index
    candidates = [row for row in rows if row.get("eligible")][:3]
    if candidates:
        best = candidates[0]
        message = (
            f"اولویت بررسی فعلی: {best['symbol']} با امتیاز پژوهشی "
            f"{best.get('priority_score', 0):.1f} از ۱۰۰. این امتیاز احتمال برد نیست."
        )
    else:
        message = (
            "در این نوبت هیچ‌یک از دارایی‌ها تمام شروط سناریوی ورود را نگذراند؛ "
            "دلایل هر دارایی پایین‌تر آمده است. NOVA برای ساختن سیگنال، گیت‌ها را دور نمی‌زند."
        )
    return {
        "ranked_assets": rows,
        "top_candidates": candidates,
        "candidate_count": len(candidates),
        "message": message,
        "score_is_probability": False,
        "read_only": True,
    }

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
        predictive_factor_count = int(decision_payload.get("predictive_factor_count", 0) or 0)
        factor_strength = abs(float(decision_payload.get("factor_score", 0.0) or 0.0))
        trade_quality = float(decision_payload.get("trade_quality_score", 0.0) or 0.0)
        report_quality = float(getattr(report, "data_quality", 0.0) or 0.0)
        finite_metrics = all(math.isfinite(value) for value in (
            support_pct, factor_strength, trade_quality, report_quality
        ))
    except (TypeError, ValueError, OverflowError):
        factor_count, support_pct, predictive_factor_count = 0, 0.0, 0
        factor_strength = trade_quality = report_quality = 0.0
        finite_metrics = False
    directional_fallback_eligible = bool(
        decision_payload.get("decision_basis") == "multi_factor_directional_evidence"
        and (model_health == "ok" or model_health in advisory_learning_states)
        and finite_metrics
        and factor_count >= 3
        and support_pct >= 67.0
        and predictive_factor_count >= 1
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
    research_opportunity = _build_research_opportunity(
        report,
        research_signal=metadata.get("internal_research_signal") or {},
        decision=decision_payload,
        decision_gate=decision_gate if isinstance(decision_gate, dict) else {},
        decision_code=decision_code,
    )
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
        "research_opportunity": research_opportunity,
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
    if synthetic:
        for report, _price in reports:
            if getattr(report, "metadata", None) is None:
                report.metadata = {}
            report.metadata["is_synthetic"] = True
    serialized = [_serialize_report(report, price, journal_ids) for report, price in reports]
    opportunity_board = _build_opportunity_board(serialized)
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
    research_signals = [
        item.get("internal_research_signal") if isinstance(item.get("internal_research_signal"), dict) else {}
        for item in serialized
    ]
    web_packets = [
        item.get("web_research") if isinstance(item.get("web_research"), dict) else {}
        for item in serialized
    ]
    assets_with_news_evidence = sum(1 for signal in research_signals if signal.get("news_score") is not None)
    assets_with_web_evidence = sum(1 for signal in research_signals if signal.get("web_score") is not None)
    web_results_used = sum(
        len(signal.get("web_evidence") or []) for signal in research_signals
        if isinstance(signal.get("web_evidence"), list)
    )
    web_searches_attempted = sum(1 for packet in web_packets if str(packet.get("query") or "").strip())
    web_searches_succeeded = sum(
        1 for packet in web_packets
        if str(packet.get("status") or "").lower() == "success"
    )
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
        "assets_with_news_evidence": assets_with_news_evidence,
        "assets_with_web_evidence": assets_with_web_evidence,
        "web_results_used": web_results_used,
        "web_searches_attempted": web_searches_attempted,
        "web_searches_succeeded": web_searches_succeeded,
        "factor_engine_version": "2.1",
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
        "opportunity_board": opportunity_board,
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


def run_learning_job(*, update_outcomes: bool = False, min_samples: int = 40) -> dict[str, Any]:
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
    eligible_context_counts = {}
    eligible_symbol_horizon_counts = {}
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
        raw_factors = row.get("factors")
        if isinstance(raw_factors, dict) and len(raw_factors) >= 3:
            eligible_context_counts[key] = eligible_context_counts.get(key, 0) + 1
            eligible_symbol_horizon_counts[pooled_key] = (
                eligible_symbol_horizon_counts.get(pooled_key, 0) + 1
            )
    minimum_per_context = max(40, int(min_samples))
    contexts_ready = sum(
        1 for count in eligible_context_counts.values()
        if count >= minimum_per_context
    )
    pooled_contexts_ready = sum(
        1 for count in eligible_symbol_horizon_counts.values()
        if count >= minimum_per_context
    )
    learning = trade_journal.learn_from_journal(min_samples=minimum_per_context)
    try:
        source_trust = trade_journal.learn_source_trust()
    except Exception as exc:
        source_trust = {"error": f"{type(exc).__name__}: {exc}"}
    learner_status = str((learning or {}).get("status") or "collecting")
    progress_state = (
        "COLLECTING" if learner_status in {"insufficient_data", "insufficient_context_data"}
        else "VALIDATING" if learner_status in {"insufficient_validation", "rejected_challenger"}
        else "PROMOTED" if learner_status == "updated"
        else "EVALUATING"
    )
    learning_progress = {
        "state": progress_state,
        "resolved_real_outcomes": len(resolved),
        "unresolved_observations": len(unresolved),
        "minimum_per_symbol_horizon": minimum_per_context,
        "pooled_groups_ready": pooled_contexts_ready,
        "message": (
            "مرحلهٔ جمع‌آوری نتیجه‌های واقعی؛ تحلیل و ثبت مشاهده از اولین اجرا فعال است."
            if progress_state == "COLLECTING"
            else "نتایج واقعی به ارزیابی زمانی و آزمون هزینه‌محور وارد شده‌اند؛ احتمال فقط پس از کالیبراسیون نمایش داده می‌شود."
        ),
    }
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
            "eligible_context_counts": eligible_context_counts,
            "eligible_symbol_horizon_counts": eligible_symbol_horizon_counts,
            "contexts_ready_for_training": contexts_ready,
            "pooled_contexts_ready_for_training": pooled_contexts_ready,
            "contexts_below_minimum": {
                key: count for key, count in eligible_context_counts.items()
                if count < minimum_per_context
            },
            "eligible_for_outcome_learning": sum(eligible_symbol_horizon_counts.values()),
        },
        "learning": _safe_json(learning),
        "learning_progress": _safe_json(learning_progress),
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
