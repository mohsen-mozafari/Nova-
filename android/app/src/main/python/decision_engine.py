"""Final arbiter: predictive probabilities + multi-factor evidence + independent AI + hard risk gates.

Important: the ensemble is a *directional consensus score*, not a calibrated
probability. Only the separately evaluated probability models may be displayed
as a probability of outcome/profitability.
"""
import json
import math
import uuid
from dataclasses import dataclass
from pathlib import Path
from runtime_config import (
    TRUST_PATH, MIN_DATA_QUALITY, MIN_CALIBRATED_PROBABILITY_EDGE,
    MIN_MODEL_OOS_SAMPLES, MIN_EXPECTED_NET_RETURN_PCT, MIN_META_TRADE_QUALITY,
    MIN_SOURCE_TRUST_SAMPLES, MIN_MODEL_EDGE_VS_BASELINE, MAX_MODEL_BRIER, REQUIRE_CHAMPION_FOR_PRODUCTION, DECISION_MODE,
)


@dataclass
class FinalDecision:
    symbol: str
    label: str
    confidence_pct: float
    reasoning: str
    bot_score: float
    ai_score: float
    agreement: str
    time_horizon: str = ""
    success_probability_pct: float | None = None
    probability_method: str = "unavailable"
    data_quality_pct: float = 0.0
    model_health: str = "unknown"
    probability_up: float | None = None
    probability_down: float | None = None
    ai_available: bool = False
    risk_gate: str = "blocked"
    probability_profitable_pct: float | None = None
    probability_long_profitable_pct: float | None = None
    probability_exit_profitable_pct: float | None = None
    probability_short_profitable_pct: float | None = None  # explicit short-open probability; unavailable by default
    expected_net_return_pct: float | None = None
    expected_long_net_return_pct: float | None = None
    expected_exit_net_return_pct: float | None = None
    expected_short_net_return_pct: float | None = None
    trade_quality_score: float = 0.0
    source_trust_bot: float = 1.0
    source_trust_ai: float = 0.0
    # Deprecated compatibility field. It is never a probability; prefer
    # ensemble_directional_score for all new consumers.
    ensemble_probability: float | None = None
    ensemble_directional_score: float | None = None
    factor_score: float = 0.0
    decision_id: str = ""
    signal_strength_pct: float = 0.0
    model_confidence_pct: float = 0.0
    horizon_consensus_pct: float | None = None
    decision_mode: str = "paper"
    action_type: str = "NO_ACTION"
    volatility_context: str = "unknown"
    decision_basis: str = "unavailable"
    directional_factor_count: int = 0
    directional_factor_support_pct: float = 0.0
    predictive_factor_count: int = 0

    @property
    def agreement_bool(self):
        return self.agreement == "agree"


def _ai_recommendation_to_score(recommendation, confidence_pct):
    """Convert an analyst direction into directional influence, not profit probability.

    Confidence now attenuates the AI vote: a 95% analyst-confidence BUY has more
    influence than a 55% BUY, while the value remains strictly a directional score.
    """
    if recommendation is None:
        return 0.0
    r = str(recommendation).upper()
    if r not in {"BUY", "SELL"}:
        return 0.0
    try:
        c = max(0.0, min(100.0, float(confidence_pct if confidence_pct is not None else 0.0))) / 100.0
    except Exception:
        c = 0.0
    strength = 0.25 + 0.75 * c
    return strength if r == "BUY" else -strength


def load_source_trust(*, instrument_id=None, horizon=None, regime=None):
    default = {"bot": 0.75, "ai": 0.25, "samples": 0, "calibrated": False}
    if not Path(TRUST_PATH).exists():
        return default
    try:
        payload = json.loads(Path(TRUST_PATH).read_text(encoding="utf-8"))
        raw = payload.get("trust", payload)
        samples = int(raw.get("samples", payload.get("samples", 0)) or 0)
        # A persisted two-sample trust file must never change live weighting.
        if samples < MIN_SOURCE_TRUST_SAMPLES or not payload.get("calibrated", False):
            default["samples"] = samples
            return default
        context_map = payload.get("context_trust") or {}
        if instrument_id is not None and horizon is not None and regime is not None:
            target_instr=str(instrument_id).upper(); target_h=str(horizon); target_reg=str(regime).lower()
            candidates=[]
            for prefix, val in context_map.items():
                parts=str(prefix).split("|",3)
                if len(parts)==4 and parts[1]==target_instr and parts[2]==target_h and parts[3]==target_reg:
                    candidates.append(val)
            if candidates:
                bot_vals=[]; ai_vals=[]
                for c in candidates:
                    src=c.get("trust") or {}
                    if "bot" in src: bot_vals.append(float(src.get("bot",0.5)))
                    if "ai" in src: ai_vals.append(float(src.get("ai",0.5)))
                if bot_vals and ai_vals:
                    b=float(sum(bot_vals)/len(bot_vals)); a=float(sum(ai_vals)/len(ai_vals)); total=b+a
                    if total>0:
                        return {"bot":b/total,"ai":a/total,"samples":samples,"calibrated":True,"context":"context_trust"}
        b = max(0.0, float(raw.get("bot", 0.5)))
        a = max(0.0, float(raw.get("ai", 0.5)))
        total = b + a
        if not total:
            return default
        return {"bot": b / total, "ai": a / total, "samples": samples, "calibrated": True,"context":"global"}
    except Exception:
        return default


def _model_health_ok(report, *, decision_mode=None):
    meta = (getattr(report, "metadata", {}) or {}).get("probability_model", {}) or {}
    if not meta:
        return False, "unavailable"
    if not meta.get("fitted"):
        return False, "not_fitted"
    if (meta.get("oos_samples", 0) or 0) < MIN_MODEL_OOS_SAMPLES:
        return False, "insufficient_oos"
    if not meta.get("calibrated", False):
        return False, "uncalibrated"
    outer_meta = getattr(report, "metadata", {}) or {}
    effective_mode = str(decision_mode or meta.get("decision_mode") or outer_meta.get("decision_mode") or ("production" if (meta.get("production_mode") or outer_meta.get("production_mode")) else DECISION_MODE)).lower()
    live_drift = (meta.get("live_drift") or meta.get("drift") or {})
    # Safety gates take precedence over research-quality diagnostics.
    if live_drift.get("status") == "high":
        return False, "drift_high"
    if effective_mode == "production" and live_drift.get("status") == "unknown":
        return False, "drift_unknown"
    if REQUIRE_CHAMPION_FOR_PRODUCTION and effective_mode == "production":
        if not meta.get("production_eligible", False) or not meta.get("champion_version"):
            return False, "no_valid_champion"
    # Model promotion/eligibility must use development-only selection metrics.
    # The locked final-test block is report-only and must never gate production.
    if meta.get("selection_auc") is None or float(meta.get("selection_auc")) < 0.53:
        return False, "weak_selection_auc"
    if meta.get("selection_brier_skill_score") is None or float(meta.get("selection_brier_skill_score")) <= 0.0:
        return False, "no_selection_brier_skill"
    if meta.get("selection_brier") is not None and float(meta.get("selection_brier")) > MAX_MODEL_BRIER:
        return False, "poor_selection_calibration"
    return True, "ok"


def _profit_health_ok(meta: dict, direction: str) -> tuple[bool, str]:
    if direction not in {"up", "down"}:
        return True, "not_applicable"
    key = "long" if direction == "up" else "exit"
    p = meta.get("probability_long_profitable" if key == "long" else "probability_exit_profitable", None)
    if p is None:
        return False, "profit_model_unavailable"
    models = meta.get("profit_model_oos") or {}
    block = models.get(key)
    if not isinstance(block, dict):
        # Backward-compatible diagnostics are allowed outside production, but a real
        # fitted report should carry explicit OOS health metadata.
        if meta.get("profit_model_method"):
            return False, "profit_model_health_missing"
        return True, "legacy"
    if int(block.get("oos_samples", 0) or 0) < MIN_MODEL_OOS_SAMPLES:
        return False, "profit_insufficient_oos"
    if not block.get("calibrated", False):
        return False, "profit_uncalibrated"
    if block.get("oos_ece") is not None and float(block["oos_ece"]) > 0.06:
        return False, "profit_poor_calibration"
    if block.get("oos_brier") is not None and float(block["oos_brier"]) > MAX_MODEL_BRIER:
        return False, "profit_poor_brier"
    return True, "ok"


def _success_probability(report, final_label):
    meta = (getattr(report, "metadata", {}) or {}).get("probability_model", {}) or {}
    if not meta.get("calibrated", False):
        return None, "unavailable"
    if final_label == "خرید":
        p = meta.get("probability_long_profitable")
    elif final_label == "فروش":
        p = meta.get("probability_exit_profitable", meta.get("probability_short_profitable"))
    else:
        p = None
    return (None, "unavailable") if p is None else (max(0, min(1, float(p))), str(meta.get("profit_model_method", {})))


def _event_gate(report):
    """Return the event-risk assessment, FAIL-CLOSED on any failure.

    Audit fix (stage-2 issue #1): a risk/security subsystem that crashes,
    times out, or returns malformed data is NOT a "normal" condition. Any such
    failure yields an explicit ``unavailable`` state with a blocking score so
    that ``_event_block_state`` refuses to open new trades. Previously an
    exception here returned ``score=0.0, level=normal`` (fail-open), which let
    BUY/SELL signals through while the event gate was effectively blind.
    """
    meta = getattr(report, "metadata", {}) or {}
    ev = meta.get("event_risk")
    if ev is not None:
        return ev
    try:
        headlines = []
        for f in getattr(report, "factors", []) or []:
            fm = getattr(f, "metadata", {}) or {}
            news = fm.get("news") or fm.get("news_factor")
            if isinstance(news, dict):
                headlines += news.get("articles") or news.get("headlines") or []
            elif isinstance(news, list):
                headlines += news
        from event_risk import assess_event_risk
        as_of = meta.get("as_of")
        ev = assess_event_risk(headlines, as_of=as_of)
        if not isinstance(ev, dict) or "score" not in ev:
            raise ValueError("event risk returned malformed assessment")
        meta["event_risk"] = ev
        return ev
    except Exception as exc:  # fail-closed
        ev = {"score": 1.0, "level": "high", "hits": [], "unavailable": True, "error": str(exc)[:200]}
        meta["event_risk"] = ev
        return ev


def _event_block_state(ev):
    """Resolve an event-risk dict into (event_score, unavailable_block).

    Any missing/non-numeric score, or an explicit ``unavailable`` marker, is
    treated as a hard block (event_score forced to 1.0). This guarantees that a
    malformed assessment can never be read as low risk.
    """
    if not isinstance(ev, dict):
        return 1.0, True
    if ev.get("unavailable"):
        return 1.0, True
    raw = ev.get("score", None)
    try:
        score = float(raw)
    except (TypeError, ValueError):
        return 1.0, True
    if score != score:  # NaN
        return 1.0, True
    return max(0.0, min(1.0, score)), False


def _market_gate(report, effective_mode: str) -> tuple[bool, str]:
    """Fail closed on unknown/closed venue sessions in non-research modes."""
    if effective_mode == "research":
        return True, "research"
    meta=getattr(report, "metadata", {}) or {}
    market = meta.get("market") or meta.get("venue") or meta.get("market_class")
    instrument = meta.get("instrument_id") or getattr(report, "symbol", "")
    if not market:
        # Legacy callers/tests may omit venue metadata. Keep them analyzable;
        # real execution paths mark ``market_identity_required`` explicitly and
        # then fail closed when identity is absent.
        if meta.get("market_identity_required"):
            return False, "missing_market_identity"
        return True, "legacy_no_market_gate"
    try:
        from market_calendar import market_open_status, session_state
        status=market_open_status(market)
        if status != "OPEN":
            return False, f"market_{status.lower()}"
        st=session_state(market)
        if st.get("intraday_asserted") and st.get("is_open") is False:
            return False, f"session_{st.get('session','CLOSED')}"
        return True, "ok"
    except Exception as exc:
        return False, f"calendar_error:{exc}"

def _factor_score(report) -> float:
    try:
        value = float(getattr(report, "final_score", 0.0))
        return max(-1.0, min(1.0, value)) if math.isfinite(value) else 0.0
    except Exception:
        return 0.0


def _directional_factor_support(factor_rows, direction: str) -> tuple[int, float, int]:
    """Measure healthy independent factor agreement, not outcome probability."""
    if direction not in {"up", "down"}:
        return 0, 0.0, 0
    eligible = []
    for item in list(factor_rows or []):
        try:
            weight = float(getattr(item, "weight", 0.0) or 0.0)
            score = float(getattr(item, "score", 0.0))
            quality = float((getattr(item, "metadata", {}) or {}).get("quality", 0.75))
            if not all(math.isfinite(v) for v in (weight, score, quality)):
                continue
            if weight <= 0.0 or quality < 0.45:
                continue
            eligible.append((weight, score))
        except (TypeError, ValueError, OverflowError):
            continue
    total_weight = sum(weight for weight, _score in eligible)
    if total_weight <= 0.0:
        return 0, 0.0, len(eligible)
    aligned = [(weight, score) for weight, score in eligible
               if (score >= 0.12 if direction == "up" else score <= -0.12)]
    aligned_weight = sum(weight for weight, _score in aligned)
    return len(aligned), round(100.0 * aligned_weight / total_weight, 1), len(eligible)


def make_final_decision(our_report, ai_result=None, *, decision_mode=None):
    ai_result = ai_result or {}
    factor_score = _factor_score(our_report)
    meta = (getattr(our_report, "metadata", {}) or {}).get("probability_model", {}) or {}
    raw_probability = getattr(our_report, "probability_up", None)
    try:
        candidate_probability = float(raw_probability)
        bp = candidate_probability if math.isfinite(candidate_probability) and 0.0 <= candidate_probability <= 1.0 else None
    except (TypeError, ValueError, OverflowError):
        bp = None
    ai_score = _ai_recommendation_to_score(ai_result.get("recommendation"), ai_result.get("confidence_pct"))
    # A probability must correspond to one well-defined target/horizon. The
    # weighted cross-horizon aggregate is a directional consensus score, not a
    # calibrated probability, so it is intentionally NOT used as ``bp``.
    data_quality = float(getattr(our_report, "data_quality", 0.0))
    outer_meta = getattr(our_report, "metadata", {}) or {}
    effective_mode = str(decision_mode or meta.get("decision_mode") or outer_meta.get("decision_mode") or ("production" if (meta.get("production_mode") or outer_meta.get("production_mode")) else DECISION_MODE)).lower()
    mh_ok, mh_status = _model_health_ok(our_report, decision_mode=effective_mode)
    if mh_ok and bp is None:
        mh_ok, mh_status = False, "probability_missing_or_invalid"
    model_signal_available = bool(mh_ok and bp is not None)
    if not model_signal_available:
        # A stale/unfitted factor score must never be reused as a second model vote.
        bp = None
    bot_score = (2.0 * bp - 1.0) if model_signal_available else 0.0
    market_ok, market_status = _market_gate(our_report, effective_mode)
    volatility_meta = outer_meta.get("risk_context", {}) or {}
    volatility_status = str(volatility_meta.get("risk_status", "unknown")).lower()

    report_meta = getattr(our_report, "metadata", {}) or {}
    horizon_context = meta.get("horizon_code") or getattr(our_report, "time_horizon", "MEDIUM")
    regime_context = (report_meta.get("regime") or {}).get("label", report_meta.get("regime", "unknown"))
    trust = load_source_trust(instrument_id=report_meta.get("instrument_id") or our_report.symbol, horizon=horizon_context, regime=regime_context)
    ai_status = str(ai_result.get("status", "success" if ai_result else "unavailable")).lower()
    rec = str(ai_result.get("recommendation", "")).upper()
    ai_available = ai_status == "success" and rec in {"BUY", "SELL", "HOLD"}
    ai_trust_ready = bool(trust.get("calibrated", False)) and int(trust.get("samples", 0) or 0) >= MIN_SOURCE_TRUST_SAMPLES
    # Until the independent AI has enough resolved OOS history to estimate source
    # trust, it stays advisory-only. It can be displayed/logged, but it cannot
    # change the final ensemble or trigger an AI disagreement gate.
    ai_voting = ai_available and ai_trust_ready and float(trust.get("ai", 0.0)) > 0.0
    bot_direction = "up" if bot_score >= MIN_CALIBRATED_PROBABILITY_EDGE * 2 else "down" if bot_score <= -MIN_CALIBRATED_PROBABILITY_EDGE * 2 else "flat"
    factor_direction = "up" if factor_score >= 0.20 else "down" if factor_score <= -0.20 else "flat"
    ai_direction = "up" if ai_score > 0 else "down" if ai_score < 0 else "flat"
    factor_rows = list(getattr(our_report, "factors", []) or [])
    factor_available = any(float(getattr(item, "weight", 0.0) or 0.0) > 0.0 for item in factor_rows)
    if not factor_rows and getattr(our_report, "final_score", None) is not None:
        factor_available = True
    directions = []
    if model_signal_available:
        directions.append(bot_direction)
    if factor_available:
        directions.append(factor_direction)
    if ai_available:
        # AI remains an independent diagnostic, but has no ensemble weight until
        # its source-trust history is calibrated on resolved outcomes.
        directions.append(ai_direction)
    active_dirs = [value for value in directions if value != "flat"]
    has_flat = any(value == "flat" for value in directions)
    if not directions:
        agreement = "unavailable"
    elif len(set(active_dirs)) > 1:
        agreement = "disagree"
    elif len(directions) < 2 or (has_flat and active_dirs):
        agreement = "partial"
    elif len(active_dirs) >= 2:
        agreement = "agree"
    else:
        agreement = "partial"

    # Directional consensus is not a success probability. Do not count one
    # technical factor twice as both a model vote and a factor source.
    weights = []
    if model_signal_available:
        weights.append(("bot", max(0.0, trust["bot"])))
    if factor_available:
        weights.append(("factor", 0.25 if model_signal_available else 1.0))
    if ai_voting:
        weights.append(("ai", max(0.0, trust["ai"])))
    total_w = sum(w for _, w in weights)
    components = {"bot": bot_score, "factor": factor_score, "ai": ai_score}
    directional_score = sum(w * components[name] for name, w in weights) / total_w if total_w else 0.0
    direction = "up" if directional_score >= MIN_CALIBRATED_PROBABILITY_EDGE * 2 else "down" if directional_score <= -MIN_CALIBRATED_PROBABILITY_EDGE * 2 else "flat"

    ev = _event_gate(our_report)
    event_score, event_unavailable = _event_block_state(ev)
    p_long = meta.get("probability_long_profitable", meta.get("probability_profitable")) if mh_ok else None
    p_exit = meta.get("probability_exit_profitable") if mh_ok else None
    p_short = meta.get("probability_short_profitable") if mh_ok else None
    e_long = meta.get("expected_long_net_return_pct", meta.get("expected_net_return_pct")) if mh_ok else None
    e_exit = meta.get("expected_exit_avoided_loss_pct") if mh_ok else None
    e_short = meta.get("expected_short_net_return_pct") if mh_ok else None
    chosen_p = p_long if direction == "up" else p_exit if direction == "down" else None
    chosen_ev = e_long if direction == "up" else e_exit if direction == "down" else None
    profit_ok, profit_status = _profit_health_ok(meta, direction)

    regime = (getattr(our_report, "metadata", {}) or {}).get("regime", {}) or {}
    regime_conf = float(regime.get("confidence", 0.5))
    calibration_quality = 1.0 if meta.get("calibrated") else 0.0
    model_profit_path = bool(
        mh_ok and profit_ok and direction in {"up", "down"} and chosen_p is not None
    )
    advisory_model_states = {
        "not_fitted", "insufficient_oos", "uncalibrated",
        "weak_selection_auc", "no_selection_brier_skill",
        "poor_selection_calibration", "no_valid_champion",
        "probability_missing_or_invalid",
    }
    model_can_be_advisory = (not mh_ok and mh_status in advisory_model_states)
    profit_can_be_advisory = bool(mh_ok and not profit_ok)
    aligned_factor_count, factor_support_pct, eligible_factor_count = _directional_factor_support(
        factor_rows, direction
    )
    predictive_factor_count = 0
    for factor in factor_rows:
        try:
            factor_meta = getattr(factor, "metadata", {}) or {}
            factor_weight = float(getattr(factor, "weight", 0.0) or 0.0)
            factor_quality = float(factor_meta.get("quality", 0.75) or 0.0)
            factor_directional_score = float(getattr(factor, "score", 0.0) or 0.0)
            aligned_predictive = (
                factor_directional_score >= 0.12 if direction == "up"
                else factor_directional_score <= -0.12
            )
            if (
                factor_meta.get("predictive_signal") is True
                and factor_weight > 0.0 and factor_quality >= 0.45
                and aligned_predictive
            ):
                predictive_factor_count += 1
        except (TypeError, ValueError, OverflowError):
            continue
    factor_evidence_ready = bool(
        direction in {"up", "down"}
        and eligible_factor_count >= 3
        and aligned_factor_count >= 2
        and factor_support_pct >= 67.0
        and abs(factor_score) >= 0.30
        and predictive_factor_count >= 1
    )
    directional_fallback = bool(
        (model_can_be_advisory or profit_can_be_advisory)
        and factor_evidence_ready
    )

    if directional_fallback:
        p_long = p_exit = p_short = None
        e_long = e_exit = e_short = None
        chosen_p = chosen_ev = None
        factor_strength = max(0.0, min(1.0, abs(factor_score) / 0.60))
        support_strength = max(0.0, min(1.0, factor_support_pct / 100.0))
        quality = 100.0 * (
            0.45 * factor_strength
            + 0.25 * max(0.0, min(1.0, data_quality))
            + 0.15 * max(0.0, min(1.0, regime_conf))
            + 0.15 * support_strength
        ) * (1.0 - 0.25 * event_score)
        decision_basis = "multi_factor_directional_evidence"
    else:
        try:
            from meta_labeling import trade_quality as meta_trade_quality
            base_quality = meta_trade_quality(
                float(bp) if bp is not None else None,
                "BUY" if direction == "up" else "SELL" if direction == "down" else "HOLD",
                chosen_ev, data_quality, calibration_quality, regime_conf,
            )
            quality = float(base_quality.get("quality", 0.0)) * (1.0 - 0.25 * event_score)
        except Exception:
            edge = max(0, min(1, abs(directional_score)))
            ev_score = 0.5 if chosen_ev is None else max(0, min(1, (float(chosen_ev) + 1.0) / 3.0))
            quality = 100 * (0.30 * edge + 0.25 * ev_score + 0.20 * max(0, min(1, data_quality)) + 0.15 * max(0, min(1, regime_conf * calibration_quality)) + 0.10 * (1 - event_score))
        decision_basis = "calibrated_probability_model" if model_profit_path else "no_trade"

    if not market_ok:
        label, reason, gate = "صبر کن / کاری نکن", f"وضعیت بازار برای تصمیم‌گیری امن نیست: {market_status}.", f"blocked:market:{market_status}"
    elif volatility_status == "extreme":
        ratio = volatility_meta.get("volatility_ratio")
        label, reason, gate = "صبر کن / کاری نکن", f"گسترش نوسان غیرعادی است ({ratio}x خط پایه)؛ تا آرام‌شدن بازار تصمیم جهت‌دار صادر نمی‌شود.", "blocked:extreme_volatility"
    elif event_unavailable:
        label, reason, gate = "صبر کن / کاری نکن", "ارزیابی ریسک رویداد در دسترس نیست (fail-closed)؛ ورود جدید مسدود شد.", "blocked:event_risk_unavailable"
    elif event_score >= 0.8:
        label, reason, gate = "صبر کن / کاری نکن", "ریسک رویداد/خبر بزرگ فعال است؛ ورود جدید مسدود شد.", "blocked:event_risk"
    elif data_quality < MIN_DATA_QUALITY:
        label, reason, gate = "صبر کن / کاری نکن", f"کیفیت داده {data_quality*100:.1f}% زیر حداقل است.", "blocked:data_quality"
    elif not mh_ok and not directional_fallback and mh_status in advisory_model_states:
        label, reason, gate = "صبر کن / کاری نکن", f"مدل احتمال در مسیر یادگیری است؛ تعداد یا هم‌جهتی عوامل معتبر برای پیشنهاد جهت‌دار کافی نیست ({mh_status}).", "blocked:directional_evidence_insufficient"
    elif not mh_ok and not directional_fallback:
        label, reason, gate = "صبر کن / کاری نکن", f"کنترل سلامت مدل/داده اجازهٔ استفاده از خروجی جهت‌دار را نمی‌دهد: {mh_status}.", f"blocked:model:{mh_status}"
    elif agreement == "disagree" and ai_voting and trust["ai"] > 0.20:
        label, reason, gate = "صبر کن / کاری نکن", "منابع مستقل و لایه چندعاملی اختلاف معنادار دارند؛ ورود جدید مسدود شد.", "blocked:disagreement"
    elif not profit_ok and not directional_fallback:
        label, reason, gate = "صبر کن / کاری نکن", f"مدل سودآوری جهت انتخاب‌شده معتبر نیست: {profit_status}.", f"blocked:model:{profit_status}"
    elif chosen_p is not None and float(chosen_p) < 0.55:
        label, reason, gate = "صبر کن / کاری نکن", f"احتمال سودآوری جهت انتخاب‌شده فقط {float(chosen_p)*100:.1f}% است.", "blocked:low_profit_probability"
    elif chosen_ev is not None and float(chosen_ev) < MIN_EXPECTED_NET_RETURN_PCT:
        label, reason, gate = "صبر کن / کاری نکن", f"Expected net edge {float(chosen_ev):.3f}% کمتر از حداقل اقتصادی است.", "blocked:negative_net_edge"
    elif quality < MIN_META_TRADE_QUALITY:
        label, reason, gate = "صبر کن / کاری نکن", f"کیفیت شواهد جهت‌دار {quality:.1f}/100 زیر حداقل است؛ فعلاً صبر.", "blocked:directional_evidence_insufficient"
    elif direction == "up":
        label, reason, gate = "خرید", (
            "پیشنهاد جهت‌دار بر پایهٔ حداقل سه عامل مستقل و هم‌جهت؛ مدل احتمال در مسیر یادگیری است و احتمال سود/بازده کالیبره‌شده اعلام نمی‌شود."
            if directional_fallback else
            "احتمال جهت‌دار، چندعاملی، سودآوری جهت‌مند و گیت‌های ریسک هم‌زمان عبور کرده‌اند."
        ), "passed"
    elif direction == "down":
        label, reason, gate = "فروش", (
            "پیشنهاد جهت‌دار بر پایهٔ حداقل سه عامل مستقل و هم‌جهت؛ مدل احتمال در مسیر یادگیری است و احتمال سود/بازده کالیبره‌شده اعلام نمی‌شود."
            if directional_fallback else
            "احتمال جهت‌دار، چندعاملی، سودآوری جهت‌مند و گیت‌های ریسک هم‌زمان عبور کرده‌اند."
        ), "passed"
    else:
        label, reason, gate = "صبر کن / کاری نکن", "اجماع جهت‌دار به اندازه کافی از حالت خنثی فاصله ندارد.", "blocked:weak_edge"

    success_p = chosen_p if direction in {"up", "down"} and chosen_p is not None else None
    signal_strength = max(0.0, min(100.0, abs(directional_score) * 100.0))
    # Confidence is deliberately not derived from signal strength alone. It is a
    # diagnostic confidence in the evidence quality/calibration, not a success probability.
    model_conf = 100.0 * (0.35 * float(mh_ok) + 0.25 * float(meta.get("calibrated", False)) +
                          0.20 * max(0.0, min(1.0, data_quality)) + 0.20 * max(0.0, min(1.0, regime_conf)))
    confidence = max(0.0, min(95.0, 0.55 * model_conf + 0.45 * signal_strength))
    if agreement == "agree" and ai_voting:
        confidence = min(95.0, confidence * 1.03)
    horizon_consensus = None
    if meta.get("horizon_directional_agreement") is not None:
        horizon_consensus = 100.0 if meta.get("horizon_directional_agreement") else 50.0
    method = meta.get("profit_model_method", {})
    if isinstance(method, dict):
        method = method.get("long" if label == "خرید" else "exit" if label == "فروش" else "long", "unavailable")

    action_type = "LONG_ENTRY" if label == "خرید" else "LONG_EXIT" if label == "فروش" else "NO_ACTION"
    return FinalDecision(
        symbol=our_report.symbol, label=label,
        confidence_pct=round(confidence * (0.88 if volatility_status == "elevated" else 1.0), 1), reasoning=reason,
        signal_strength_pct=round(signal_strength, 1), model_confidence_pct=round(model_conf, 1), horizon_consensus_pct=horizon_consensus,
        bot_score=round(bot_score, 3), ai_score=round(ai_score, 3), agreement=agreement,
        volatility_context=volatility_status,
        time_horizon=_combine_horizon(meta.get("horizon_code") or getattr(our_report, "time_horizon", ""), ai_result.get("horizon")),
        success_probability_pct=None if success_p is None else round(float(success_p) * 100, 1),
        probability_method=str(method if success_p is not None else "unavailable"),
        data_quality_pct=round(data_quality * 100, 1), model_health=mh_status,
        probability_up=round(float(bp), 6) if bp is not None else None,
        probability_down=round(1 - float(bp), 6) if bp is not None else None,
        ai_available=ai_available, risk_gate=gate,
        probability_profitable_pct=None if chosen_p is None else round(float(chosen_p) * 100, 1),
        probability_long_profitable_pct=None if p_long is None else round(float(p_long) * 100, 1),
        probability_exit_profitable_pct=None if p_exit is None else round(float(p_exit) * 100, 1),
        probability_short_profitable_pct=None if p_short is None else round(float(p_short) * 100, 1),
        expected_net_return_pct=None if chosen_ev is None else round(float(chosen_ev), 4),
        expected_long_net_return_pct=None if e_long is None else round(float(e_long), 4),
        expected_exit_net_return_pct=None if e_exit is None else round(float(e_exit), 4),
        expected_short_net_return_pct=None if e_short is None else round(float(e_short), 4),
        trade_quality_score=round(quality, 2), source_trust_bot=round(trust["bot"], 4), source_trust_ai=round(trust["ai"] if ai_trust_ready else 0.0, 4),
        ensemble_probability=round(0.5 + 0.5 * directional_score, 6), ensemble_directional_score=round(directional_score, 6),
        factor_score=round(factor_score, 6), decision_id=str(uuid.uuid4()),
        decision_mode=effective_mode, action_type=action_type,
        decision_basis=decision_basis,
        directional_factor_count=eligible_factor_count,
        directional_factor_support_pct=factor_support_pct,
        predictive_factor_count=predictive_factor_count
    )


def _combine_horizon(bot_horizon, ai_code):
    labels = {"SHORT": "کوتاه‌مدت (۲ روز)", "MEDIUM": "میان‌مدت (۷ روز)", "LONG": "بلندمدت (۳۰ روز)"}
    if ai_code in labels and bot_horizon:
        return f"{bot_horizon} + نظر مستقل AI ({labels[ai_code]})"
    return bot_horizon or labels.get(ai_code, "نامشخص")


def print_final_decision(d):
    print(f"\n{'★'*60}\nپیشنهاد نهایی: {d.symbol}\n{'★'*60}")
    print(f"تصمیم: {d.label} | evidence_confidence={d.confidence_pct}% | signal_strength={d.signal_strength_pct}% | model_confidence={d.model_confidence_pct}%")
    print(f"P(up) [directional]={d.probability_up} | P(down) [directional]={d.probability_down} | directional_consensus [NOT probability]={d.ensemble_directional_score}")
    print(f"P(long profitable, after modeled costs)={d.probability_long_profitable_pct}% | P(exit-label outcome)={d.probability_exit_profitable_pct}% | P(short-open)={d.probability_short_profitable_pct}%")
    print(f"Expected long={d.expected_long_net_return_pct}% | Expected exit avoided-loss={d.expected_exit_net_return_pct}% | Expected short={d.expected_short_net_return_pct}%")
    print(f"عامل چندگانه={d.factor_score:+.3f} | اعتماد منابع: bot={d.source_trust_bot:.2f} / ai={d.source_trust_ai:.2f} | {d.agreement}")
    print(f"کیفیت داده: {d.data_quality_pct}% | سلامت مدل: {d.model_health} | gate={d.risk_gate}")
