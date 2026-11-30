"""
trade_journal.py

مهم‌ترین بخش پروژه طبق خواسته‌ت: حافظه و یادگیری. هر تحلیلی که ربات انجام
می‌ده (با جزئیات کامل هر عامل و وزنش) اینجا ذخیره می‌شه. بعد از گذشت یه بازه
زمانی، نتیجه واقعی یا خودکار چک می‌شه (با گرفتن قیمت فعلی و مقایسه با قیمت
لحظه تحلیل) یا خودت دستی وارد می‌کنی (مثلاً "من خریدم و ۳٪ ضرر کردم چون خیلی
زود وارد شدم"). با جمع‌شدن این تاریخچه، وزن هر عامل با رگرسیون لجستیک روی
داده واقعی از نو محاسبه می‌شه - این یعنی ربات به‌تدریج یاد می‌گیره کدوم عامل
(تکنیکال؟ مومنتوم جهانی؟ اخبار؟) واقعاً برای این نمادهای خاص قابل‌اعتمادتره.

⚠️ صادقانه بگم: یادگیری معنادار نیاز به دهها/صدها نمونه داره. هفته اول-دوم
فقط جمع‌آوری دیتاست. با گذشت ماه‌ها این بخش واقعاً معنا پیدا می‌کنه. تا اون
موقع سیستم از وزن‌های پیش‌فرض دستی استفاده می‌کنه.
"""

import json
import os
import uuid
import hashlib
import numpy as np
from datetime import datetime, timedelta, timezone

from sklearn.linear_model import LogisticRegression
from source_trust import SourceTrust

from runtime_config import JOURNAL_PATH, WEIGHTS_PATH, TRUST_PATH, MODEL_HEALTH_PATH, ROUND_TRIP_COST_BPS, ALLOW_CURRENT_PRICE_OUTCOME_FALLBACK, DECISION_SNAPSHOT_DIR

# افق‌های استاندارد برای ارزیابی چندافقی (بررسی خارجی #6) - علاوه بر
# horizon_days خودِ هر تحلیل، این بازه‌های ثابت هم (اگه داده تاریخی در دسترس
# باشه) محاسبه و ذخیره می‌شن تا بشه دید عملکرد یک تحلیل در افق‌های مختلف
# چطور تغییر می‌کنه - نه فقط یک عدد "درست/غلط" در دقیقاً روز horizon.
STANDARD_HORIZONS_DAYS = [1, 3, 5, 10, 20, 30]

# آستانه‌هایی که «خنثی/HOLD» را از «واقعاً صعودی/نزولی» جدا می‌کنند - قبلاً
# دقت جهت‌گیری با مقایسه ساده (final_score > 0) == (outcome_return_pct > 0)
# حساب می‌شد؛ مشکلش این بود که مثلاً final_score=-0.02 (عملاً HOLD/خنثی) با
# یک بازده واقعی -0.1% (هم عملاً بدون حرکت) "درست" حساب می‌شد، چون هر دو طرف
# نامساوی فقط False==False بودن - در حالی که این اصلاً یک پیش‌بینی جهت‌دار
# نبود که بخواهیم به‌خاطرش امتیاز بدیم. الان امتیاز/بازده به سه کلاس
# UP / DOWN / FLAT با آستانه مشخص دسته‌بندی می‌شن و «درست» فقط وقتی حساب
# می‌شه که کلاس پیش‌بینی‌شده دقیقاً با کلاس واقعی یکی باشه.
SCORE_FLAT_THRESHOLD = 0.15   # هم‌تراز با آستانه "تمایل ضعیف" در multi_factor.py
RETURN_FLAT_THRESHOLD_PCT = 0.5  # زیر ۰.۵٪ تغییر قیمت را نویز/بدون‌حرکت در نظر می‌گیریم


def _classify_score(score: float, threshold: float = SCORE_FLAT_THRESHOLD) -> str:
    if score > threshold:
        return "up"
    if score < -threshold:
        return "down"
    return "flat"


def _classify_return(return_pct: float, threshold: float = RETURN_FLAT_THRESHOLD_PCT) -> str:
    if return_pct > threshold:
        return "up"
    if return_pct < -threshold:
        return "down"
    return "flat"


def _load_journal(path=None):
    if path is None:
        path = JOURNAL_PATH
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_journal(entries, path=None):
    """Atomically persist the journal so a crash cannot leave half a JSON file."""
    if path is None:
        path = JOURNAL_PATH
    path = os.fspath(path)
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}.{uuid.uuid4().hex}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _json_safe(value):
    """Convert numpy/pandas values in report metadata into JSON-safe primitives."""
    try:
        import numpy as np
        if isinstance(value, np.generic):
            return value.item()
    except Exception:
        pass
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def record_analysis(report, current_price: float, horizon_days: int = 5, ai_score: float = None, *, timeframe_minutes: int = 1440, horizon_spec=None, decision=None, ai_opinion=None, prediction_kind="trade_candidate", research_signal=None) -> str:
    """Persist a prediction with explicit horizon semantics and auditable decision metadata."""
    from horizon import HorizonSpec
    entries = _load_journal()
    report_meta = getattr(report, "metadata", {}) or {}
    prob_meta = report_meta.get("probability_model", {}) or {}
    raw_factors = report_meta.get("raw_factors") or {f.name: {"score": f.score} for f in report.factors}
    learned_context = report_meta.get("learning_context") or {}
    hs = horizon_spec or HorizonSpec.from_days(int(horizon_days), int(timeframe_minutes))
    now = datetime.now(timezone.utc)
    quote_meta = report_meta.get("price_quote") if isinstance(report_meta.get("price_quote"), dict) else {}
    observation_as_of = str(
        report_meta.get("observation_as_of")
        or report_meta.get("as_of")
        or quote_meta.get("last_trade_at")
        or quote_meta.get("updated_at")
        or now.isoformat()
    )
    feature_fingerprint = hashlib.sha256(
        json.dumps(_json_safe(raw_factors), ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:20]
    observation_identity = "|".join((
        str(getattr(report, "symbol", "")), observation_as_of,
        str(int(horizon_days)), str(prediction_kind or "trade_candidate"), feature_fingerprint,
    ))
    observation_key = hashlib.sha256(observation_identity.encode("utf-8")).hexdigest()
    for previous in entries:
        if isinstance(previous, dict) and previous.get("observation_key") == observation_key:
            return str(previous.get("id") or "")
    decision_payload = getattr(decision, "__dict__", decision) if decision is not None else None
    audit_meta = {
        "probability_model": prob_meta,
        "source_quality": report_meta.get("source_quality", {}),
        "data_quality_gate": report_meta.get("data_quality_gate", {}),
        "regime": report_meta.get("regime", {}),
        "position_before": report_meta.get("position_before", "flat"),
        "position_entry_price": report_meta.get("position_entry_price"),
    }
    # Canonical immutable snapshot is stored separately from the compact journal row.
    from decision_snapshot import build_snapshot, save_snapshot
    from provenance_chain import build_chain
    ai_payload = {"score": ai_score, "available": getattr(decision, "ai_available", None) if decision is not None else None, "opinion": ai_opinion or {}}
    provenance = build_chain(
        raw={"symbol": report.symbol, "as_of": report_meta.get("as_of"), "price": current_price},
        pit={"source_quality": report_meta.get("source_quality", {}), "as_of": report_meta.get("as_of")},
        features=raw_factors, model=prob_meta, ai=ai_payload,
        risk=report_meta.get("risk", {}), decision=decision_payload or {},
    )
    evidence_snapshot = build_snapshot(
        symbol=report.symbol, as_of=report_meta.get("as_of") or now.isoformat(),
        market={"price_at_analysis": current_price},
        features=raw_factors,
        news=report_meta.get("news", report_meta.get("news_intelligence", {})),
        decision=decision_payload or {}, model=prob_meta,
        execution=report_meta.get("execution_cost", {}), risk=report_meta.get("risk", {}),
        ai=ai_payload, provenance=provenance,
    )
    snapshot_path = save_snapshot(evidence_snapshot, DECISION_SNAPSHOT_DIR)
    snapshot_hash = evidence_snapshot["sha256"]
    entry = {
        "id": str(uuid.uuid4()),
        "decision_id": decision_payload.get("decision_id") if isinstance(decision_payload, dict) else None,
        "decision_snapshot_hash": snapshot_hash,
        "decision_snapshot_path": str(snapshot_path),
        "provenance_root_hash": provenance.get("root_hash"),
        "date": now.isoformat(), "as_of": observation_as_of,
        "observation_key": observation_key, "symbol": report.symbol,
        "prediction_kind": str(prediction_kind or "trade_candidate"),
        "research_signal": _json_safe(research_signal if research_signal is not None else report_meta.get("internal_research_signal", {})),
        "regime": str(getattr(report, "regime", "unknown") or report_meta.get("regime", {}).get("label", "unknown")),
        "learning_context": _json_safe(learned_context),
        "instrument_id": report_meta.get("instrument_id") or report.symbol,
        "feature_schema_version": report_meta.get("feature_schema_version", "unknown"),
        "model_version": prob_meta.get("model_version") or prob_meta.get("champion_version"),
        "cost_model_version": report_meta.get("cost_model_version", "execution-cost-v1"),
        "calendar_version": report_meta.get("calendar_version", "unknown"),
        "news_snapshot_hash": report_meta.get("news_snapshot_hash"),
        "ai_snapshot_hash": report_meta.get("ai_snapshot_hash"),
        "factors": raw_factors,
        "final_score": report.final_score, "ai_score": ai_score,
        "recommendation": report.recommendation, "price_at_analysis": current_price,
        "horizon_days": int(horizon_days), "horizon_spec": hs.as_dict(),
        "resolve_after": hs.resolve_at(now).isoformat(),
        "outcome_price": None, "outcome_return_pct": None, "outcome_net_return_pct": None,
        "future_market_return_pct": None, "counterfactual_target_source": None, "outcome_source": None,
        "user_feedback": None, "schema_version": 5,
        "counterfactual_outcomes": {"BUY": None, "SELL": None, "HOLD": 0.0},
        "report_metadata": _json_safe(audit_meta),
        "probability_up": getattr(report, "probability_up", None),
        "probability_profitable": prob_meta.get("probability_profitable"),
        "expected_net_return_pct": prob_meta.get("expected_net_return_pct"),
        "probability_method": prob_meta.get("method"),
        "data_quality": float(getattr(report, "data_quality", 0.0)),
        "model_health": prob_meta.get("drift", {}).get("status"),
        "decision": _json_safe({k: decision_payload.get(k) for k in (
            "label","action_type","confidence_pct","success_probability_pct","risk_gate","agreement",
            "trade_quality_score","expected_net_return_pct","expected_long_net_return_pct",
            "expected_short_net_return_pct","probability_profitable_pct",
            "probability_long_profitable_pct","probability_short_profitable_pct",
            "ensemble_probability","ensemble_directional_score","source_trust_bot","source_trust_ai","ai_available","decision_mode"
        )} if isinstance(decision_payload, dict) else {}),
    }
    from prediction_registry import create as create_prediction
    entry["prediction_id"] = create_prediction(
        symbol=report.symbol, as_of=report_meta.get("as_of") or now.isoformat(),
        horizon_spec=hs.as_dict(), recommendation=report.recommendation,
        probability_up=getattr(report, "probability_up", None),
        probability_profitable=prob_meta.get("probability_profitable"),
        decision_id=entry.get("decision_id"), provenance=provenance,
        features={"raw_factors": raw_factors},
    )
    entries.append(entry)
    _save_journal(entries)
    return entry["id"]


def backfill_from_analysis_history(state_dir=None, *, limit: int = 500) -> dict:
    """Import only archived observations that retain raw, auditable factor values.

    Older compact archives stored transformed factor scores and are deliberately
    skipped: feeding those values back into the learner would create a feedback
    loop. Outcomes are never fabricated; each imported row remains unresolved
    until its exact horizon can be checked against market history or entered manually.
    """
    from runtime_config import STATE_DIR, MIN_DATA_QUALITY
    from analysis_history import load_analysis_history

    root = state_dir or STATE_DIR
    runs = load_analysis_history(root, limit=limit)
    entries = _load_journal()
    known = {str(row.get("observation_key")) for row in entries if isinstance(row, dict) and row.get("observation_key")}
    imported = 0
    skipped = {"non_live_or_incomplete_run": 0, "already_journaled": 0,
               "missing_raw_features": 0, "weak_or_stale_observation": 0}
    for run in runs:
        if (run.get("is_synthetic") or run.get("data_mode") != "LIVE_PROVIDER_DATA"
                or not run.get("complete_watchlist") or int(run.get("asset_count", 0) or 0) < 4):
            skipped["non_live_or_incomplete_run"] += 1
            continue
        run_id = str(run.get("run_id") or "")
        for asset in run.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            symbol = str(asset.get("symbol") or "").strip()
            if not symbol:
                continue
            if asset.get("journal_id"):
                skipped["already_journaled"] += 1
                continue
            signal = asset.get("internal_research_signal") if isinstance(asset.get("internal_research_signal"), dict) else {}
            limitations = set(str(x) for x in (signal.get("limitations") or []))
            if ("quote_timestamp_unverified" in limitations
                    or "market_price_older_than_24_hours" in limitations
                    or signal.get("chart_score") is None):
                skipped["weak_or_stale_observation"] += 1
                continue
            try:
                quality = float(asset.get("data_quality") or 0.0)
                source_quality = asset.get("source_quality_summary") or {}
                mean_source_quality = float(source_quality.get("mean_source_quality") or 0.0)
                price = float(asset.get("price") or 0.0)
                horizon_days = int(asset.get("horizon_days") or 0)
            except (TypeError, ValueError, OverflowError):
                skipped["weak_or_stale_observation"] += 1
                continue
            if (not np.isfinite(quality) or quality < float(MIN_DATA_QUALITY)
                    or not np.isfinite(mean_source_quality) or mean_source_quality < 0.50
                    or not np.isfinite(price) or price <= 0 or horizon_days <= 0):
                skipped["weak_or_stale_observation"] += 1
                continue
            factors = {}
            for factor in asset.get("factors") or []:
                if not isinstance(factor, dict):
                    continue
                name = str(factor.get("name") or "").strip()
                try:
                    score = float(factor.get("raw_score"))
                    weight = float(factor.get("raw_weight"))
                    factor_quality = float(factor.get("quality", 1.0))
                except (TypeError, ValueError, OverflowError):
                    continue
                if (name and np.isfinite(score) and np.isfinite(weight) and weight > 0
                        and np.isfinite(factor_quality) and factor_quality >= 0.45):
                    factors[name] = {"score": score, "weight": weight, "quality": factor_quality}
            if len(factors) < 3:
                skipped["missing_raw_features"] += 1
                continue
            # The archived display price may be a newer live quote than the analysis
            # candle; use its own timestamp for the outcome anchor.
            raw_stamp = str(asset.get("price_updated_at") or asset.get("observation_as_of")
                            or asset.get("as_of") or run.get("generated_at") or "")
            try:
                stamp = datetime.fromisoformat(raw_stamp.replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                stamp = stamp.astimezone(timezone.utc)
            except (TypeError, ValueError):
                skipped["weak_or_stale_observation"] += 1
                continue
            if stamp > datetime.now(timezone.utc) + timedelta(minutes=5):
                skipped["weak_or_stale_observation"] += 1
                continue
            feature_fingerprint = hashlib.sha256(
                json.dumps(factors, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()[:20]
            observation_key = hashlib.sha256(
                f"{symbol}|{stamp.isoformat()}|{horizon_days}|{feature_fingerprint}".encode("utf-8")
            ).hexdigest()
            if observation_key in known:
                skipped["already_journaled"] += 1
                continue
            recommendation = str(signal.get("recommendation") or "WAIT").upper()
            if recommendation not in {"BUY", "SELL", "WAIT"}:
                recommendation = "WAIT"
            try:
                final_score = float(signal.get("score") or 0.0)
                if not np.isfinite(final_score):
                    final_score = 0.0
            except (TypeError, ValueError, OverflowError):
                final_score = 0.0
            resolve_after = (stamp + timedelta(days=horizon_days)).isoformat()
            row = {
                "id": str(uuid.uuid4()),
                "date": stamp.isoformat(),
                "as_of": stamp.isoformat(),
                "observation_key": observation_key,
                "symbol": symbol,
                "prediction_kind": "research_observation",
                "research_signal": _json_safe(signal),
                "regime": str(asset.get("regime") or "unknown"),
                "factors": factors,
                "final_score": final_score,
                "ai_score": None,
                "recommendation": recommendation,
                "price_at_analysis": price,
                "horizon_days": horizon_days,
                "resolve_after": resolve_after,
                "outcome_price": None,
                "outcome_return_pct": None,
                "outcome_net_return_pct": None,
                "future_market_return_pct": None,
                "counterfactual_target_source": None,
                "outcome_source": None,
                "counterfactual_outcomes": {"BUY": None, "SELL": None, "HOLD": 0.0},
                "decision": {"label": recommendation, "action_type": "NO_ACTION",
                             "risk_gate": "research_observation_only"},
                "data_quality": quality,
                "source_quality_summary": source_quality,
                "snapshot_reference": run_id,
                "feature_source": "raw_analysis_archive",
                "backfilled_from_archive": True,
                "schema_version": 6,
            }
            entries.append(row)
            known.add(observation_key)
            imported += 1
    if imported:
        _save_journal(entries)
    return {
        "imported": imported,
        "archive_runs_scanned": len(runs),
        "journal_entries": len(entries),
        "skipped": skipped,
        "note": "فقط مشاهده‌های زندهٔ کامل با عوامل خام، کیفیت و زمان معتبر وارد شدند؛ نتیجهٔ بازار تا سررسید واقعی خالی می‌ماند.",
    }


def record_manual_outcome(entry_id: str, outcome_price: float = None,
                           outcome_return_pct: float = None, user_feedback: str = None):
    """
    ثبت دستی نتیجه یک تحلیل قبلی. یا outcome_price بده (قیمتی که واقعاً معامله کردی)
    یا مستقیم outcome_return_pct (درصد سود/ضرر). user_feedback هم می‌تونه توضیح
    آزاد باشه، مثلاً "زودتر از موعد فروختم" یا "به‌خاطر ترس نخریدم".
    """
    entries = _load_journal()
    found = False
    for e in entries:
        if e["id"] == entry_id:
            found = True
            if outcome_price is not None:
                e["outcome_price"] = outcome_price
                e["outcome_return_pct"] = round((outcome_price / e["price_at_analysis"] - 1) * 100, 3)
                e["future_market_return_pct"] = e["outcome_return_pct"]
                e["counterfactual_target_source"] = "manual_outcome_price"
            if outcome_return_pct is not None:
                e["outcome_return_pct"] = float(outcome_return_pct)
                e["future_market_return_pct"] = float(outcome_return_pct)
                e["counterfactual_target_source"] = "manual_market_return"
            if user_feedback:
                e["user_feedback"] = user_feedback
            e["outcome_source"] = "manual"
    if not found:
        raise ValueError(f"تحلیلی با شناسه {entry_id} پیدا نشد")
    _save_journal(entries)


def _entry_direction(entry: dict) -> str:
    # A saved research forecast is evaluated even when the separate risk gate blocked a trade action.
    if str(entry.get("prediction_kind", "")) == "research_observation":
        recommendation = str((entry.get("research_signal") or {}).get("recommendation", "WAIT")).upper()
        if recommendation == "BUY":
            return "buy"
        if recommendation == "SELL":
            return "sell"
        return "hold"
    decision = entry.get("decision") or {}
    label = str(decision.get("label") or entry.get("recommendation") or "").lower()
    if "خرید" in label or label == "buy":
        return "buy"
    if "فروش" in label or label == "sell":
        return "sell"
    return "hold"

def _directional_net_return(entry: dict, gross_return_pct: float) -> float | None:
    """Realized net return for the actual spot action. SELL closes an existing long;
    it is not a synthetic short. When no pre-existing long is recorded, SELL has
    no trade P&L and returns None so the learner cannot invent a short outcome.
    """
    gross = float(gross_return_pct)
    direction = _entry_direction(entry)
    # Cost consistency fix: the learning journal must use the SAME central
    # per-symbol execution cost as the model / paper-trader, not a flat global
    # constant. Previously this used runtime_config.ROUND_TRIP_COST_BPS (20 bps)
    # for every symbol, so a marginal BTCIRT/ETHIRT trade that only cleared 20 bps
    # was recorded as a WIN and reinforced by learning, even though its real
    # round-trip cost is 35-40 bps (i.e. an actual net LOSS). We now resolve the
    # cost from the single central ExecutionCostModel by symbol, and only fall
    # back to the flat constant when the symbol is unknown/absent.
    symbol = entry.get("symbol")
    try:
        from cost_model import round_trip_cost_bps
        cost = float(round_trip_cost_bps(symbol)) / 100.0 if symbol else float(ROUND_TRIP_COST_BPS) / 100.0
    except Exception:
        cost = float(ROUND_TRIP_COST_BPS) / 100.0
    if direction == "buy":
        return gross - cost
    if direction == "sell":
        position = str(entry.get("position_before") or entry.get("inventory_state") or "flat").lower()
        if position not in {"long", "invested", "open_long"}:
            return None
        # Exit efficiency is not a directional short return; realized P&L should
        # come from the tracked entry price of the open long position.
        entry_price = entry.get("position_entry_price")
        if entry_price is not None and float(entry_price) > 0:
            exit_price = float(entry.get("outcome_price", entry.get("price_at_analysis", 0)) or 0)
            if exit_price > 0:
                realized_gross = (exit_price / float(entry_price) - 1.0) * 100.0
                return realized_gross - cost
        return None
    return gross - cost if direction == "buy" else gross

def _counterfactual_short_net_return(gross_return_pct: float, cost_pct: float) -> float:
    return -float(gross_return_pct) - float(cost_pct)

def _resolve_exact_horizon_outcome(entry: dict, history_fetcher_fn, now: datetime):
    import pandas as pd
    analysis_dt = pd.to_datetime(entry["date"], utc=True)
    target = pd.to_datetime(entry["resolve_after"], utc=True)
    if target > pd.Timestamp(now):
        return None
    hist_df = history_fetcher_fn(entry["symbol"])
    if hist_df is None or hist_df.empty or "date" not in hist_df.columns or "close" not in hist_df.columns:
        return None
    dates = pd.to_datetime(hist_df["date"], utc=True, errors="coerce")
    valid = hist_df.loc[dates.notna()].copy()
    valid_dates = dates[dates.notna()]
    candidates = valid_dates[valid_dates >= target]  # never resolve before the exact target
    if candidates.empty:
        return None
    idx = candidates.index[0]
    actual_ts = valid_dates.loc[idx]
    # Do not stretch a target into a stale future observation by more than 48h.
    if actual_ts - target > pd.Timedelta(days=2):
        return None
    outcome_price = float(valid.loc[idx, "close"])
    gross = round((outcome_price / float(entry["price_at_analysis"]) - 1) * 100, 3)
    return {
        "outcome_price": outcome_price,
        "outcome_return_pct": gross,
        "outcome_net_return_pct": (lambda v: None if v is None else round(v, 3))(_directional_net_return(entry, gross)),
        "future_market_return_pct": gross,
        "counterfactual_target_source": "exact_horizon_market_return",
        "outcome_timestamp": actual_ts.isoformat(),
        "outcome_target_timestamp": target.isoformat(),
        "outcome_source": "auto_exact_horizon",
    }

def _counterfactual_outcomes(entry: dict, outcome_price: float) -> dict:
    """Evaluate spot actions without inventing a short position for SELL.

    In NOVA's default spot/ETF configuration SELL means EXIT_LONG, not opening a
    short. Therefore a SELL counterfactual is only resolvable when the prediction
    snapshot contains a pre-existing long position and its entry price. Otherwise
    it remains ``None`` rather than contaminating learning with a synthetic short.
    """
    gross = round((float(outcome_price) / float(entry["price_at_analysis"]) - 1) * 100, 3)
    buy_net = _directional_net_return({**entry, "decision": {"label": "BUY"}}, gross)
    buy_net = None if buy_net is None else round(buy_net, 3)

    exit_net = _directional_net_return(
        {**entry, "decision": {"label": "SELL"}, "outcome_price": float(outcome_price)},
        gross,
    )
    exit_net = None if exit_net is None else round(exit_net, 3)

    # Keep the legacy SELL key for readers, but give it the exact same EXIT_LONG
    # semantics. It must never represent a synthetic short return.
    return {
        "BUY": buy_net,
        "EXIT_LONG": exit_net,
        "SELL": exit_net,
        "HOLD": 0.0,
        "SHORT_OPEN": None,
        "gross_return_pct": gross,
    }


def auto_check_outcomes(price_fetcher_fn, history_fetcher_fn=None) -> int:
    """
    price_fetcher_fn(symbol) -> قیمت فعلی نماد را برمی‌گرداند (خودت تابع fetch مناسب رو پاس بده).
    تحلیل‌هایی که horizon‌شون گذشته و هنوز نتیجه ندارن رو خودکار پر می‌کنه.
    خروجی: تعداد موردهایی که به‌روزرسانی شدند.

    history_fetcher_fn: ⚠️ اصلاح (بررسی خارجی #6 - horizon-aware evaluation).
    اختیاری: تابع (symbol) -> DataFrame با ستون‌های حداقل 'date' و 'close'
    (مثلاً همون fetch_nobitex/fetch_tse_fund/fetch_stock_or_forex). اگه بدی،
    علاوه بر outcome_return_pct در همون horizon_days ثبت‌شده، بازده در چند
    افق استاندارد (STANDARD_HORIZONS_DAYS: ۱، ۳، ۵، ۱۰، ۲۰، ۳۰ روز) هم محاسبه
    و در entry['multi_horizon_returns'] ذخیره می‌شود - چون یک عدد تنها در
    horizon دلخواه، تصویر کامل نمی‌دهد (مثلاً پیش‌بینی می‌تواند در افق کوتاه
    درست ولی در افق بلند غلط باشد یا برعکس). این محاسبه مستقل از resolve شدن
    outcome اصلی انجام می‌شود و فقط افق‌هایی که واقعاً از لحاظ زمانی گذشته‌اند
    (و داده‌ی نزدیک به آن تاریخ در history_fetcher_fn موجود است) پر می‌شوند؛
    بقیه None باقی می‌مانند تا در فراخوانی بعدی (وقتی زمانشان برسد) پر شوند.
    """
    entries = _load_journal()
    now = datetime.now(timezone.utc)
    updated = 0
    for e in entries:
        resolved_now = False
        if e["outcome_return_pct"] is None and datetime.fromisoformat(e["resolve_after"]) <= now:
            try:
                if history_fetcher_fn is not None:
                    outcome = _resolve_exact_horizon_outcome(e, history_fetcher_fn, now)
                    if outcome is not None:
                        e.update(outcome)
                        e["counterfactual_outcomes"] = _counterfactual_outcomes(e, outcome["outcome_price"])
                        try:
                            from prediction_registry import resolve
                            if e.get("prediction_id"):
                                resolve(e["prediction_id"], outcome)
                        except Exception:
                            pass
                        resolved_now = True
                elif ALLOW_CURRENT_PRICE_OUTCOME_FALLBACK:
                    current_price = price_fetcher_fn(e["symbol"])
                    e["outcome_price"] = current_price
                    e["outcome_return_pct"] = round((current_price / e["price_at_analysis"] - 1) * 100, 3)
                    e["future_market_return_pct"] = e["outcome_return_pct"]
                    e["counterfactual_target_source"] = "current_price_fallback_market_return"
                    _net = _directional_net_return(e, e["outcome_return_pct"])
                    e["outcome_net_return_pct"] = None if _net is None else round(_net, 3)
                    e["outcome_source"] = "auto_current_price_fallback"
                    e["counterfactual_outcomes"] = _counterfactual_outcomes(e, current_price)
                    try:
                        from prediction_registry import resolve
                        if e.get("prediction_id"):
                            resolve(e["prediction_id"], {"outcome_price": current_price, "outcome_return_pct": e["outcome_return_pct"], "outcome_source": e.get("outcome_source")})
                    except Exception:
                        pass
                    resolved_now = True
            except Exception as ex:
                print(f"چک خودکار {e['symbol']} رد شد: {ex}")

        if history_fetcher_fn is not None:
            try:
                if _fill_multi_horizon_returns(e, history_fetcher_fn, now):
                    resolved_now = True
            except Exception as ex:
                print(f"محاسبه بازده چندافقی {e['symbol']} رد شد: {ex}")

        if resolved_now:
            updated += 1
    _save_journal(entries)
    return updated


def _fill_multi_horizon_returns(entry: dict, history_fetcher_fn, now: datetime) -> bool:
    """
    بازده entry را در STANDARD_HORIZONS_DAYS پر می‌کند (فقط افق‌هایی که زمانشان
    رسیده و هنوز پر نشده‌اند). برمی‌گرداند True اگه حداقل یک افق جدید پر شده باشد.

    ⚠️ اصلاح (بررسی خارجی دور سوم #9 - «Multi-horizon evaluation یک bias
    زمانی کوچک ولی واقعی دارد»): قبلاً نزدیک‌ترین کندل به تاریخ هدف (`idxmin`
    روی `abs(diffs)`) انتخاب می‌شد - یعنی اگر تاریخ هدف مثلاً ۱۰ اوت بود و
    نزدیک‌ترین داده‌ی موجود ۱۲ اوت (نه ۹ اوت)، همان ۱۲ اوت انتخاب می‌شد. این
    یعنی بازده «افق ۵ روزه» می‌توانست عملاً بازده ۷ روزه باشد (تا ۲ روز بیشتر
    از افق واقعی) - یک سوگیری زمانی نامتقارن و بدون‌جهت مشخص. الان همیشه
    *اولین کندل در همان تاریخ هدف یا بعد از آن* انتخاب می‌شود (نه نزدیک‌ترین
    از هر دو طرف) - یعنی این تابع هیچ‌وقت زودتر از رسیدن واقعی به افق hh روزه
    نتیجه را قفل نمی‌کند، و در صورت نبود دقیقاً همان روز (تعطیلی/گپ داده)،
    فقط تا سقف ۲ روز *جلوتر* صبر می‌کند (نه این‌که به عقب هم نگاه کند) - این
    دقیقاً همون چیزی است که بررسی خارجی به‌عنوان راه‌حل پیشنهاد داده بود:
    «first available close at/after target».
    """
    import pandas as pd

    analysis_dt = datetime.fromisoformat(entry["date"])
    horizons = entry.setdefault("multi_horizon_returns", {str(h): None for h in STANDARD_HORIZONS_DAYS})

    due_horizons = [h for h in STANDARD_HORIZONS_DAYS
                     if horizons.get(str(h)) is None and (analysis_dt + timedelta(days=h)) <= now]
    if not due_horizons:
        return False

    hist_df = history_fetcher_fn(entry["symbol"])
    if hist_df is None or hist_df.empty or "date" not in hist_df.columns or "close" not in hist_df.columns:
        return False

    dates = pd.to_datetime(hist_df["date"], utc=True, errors="coerce")
    changed = False
    for h in due_horizons:
        target = pd.Timestamp(analysis_dt) + pd.Timedelta(days=h)
        # اولین کندل *در همان تاریخ هدف یا بعد از آن* - نه نزدیک‌ترین از هر دو
        # طرف (که می‌توانست به‌اشتباه از قبل از رسیدن افق واقعی چیزی انتخاب کند
        # یا برعکس، بیش‌ازحد به آینده برود). حداکثر ۲ روز جلوتر از تاریخ هدف
        # مجاز است (وگرنه یعنی داده کافی نزدیک آن تاریخ نیست - تعطیلی طولانی/گپ).
        candidates = dates[dates >= target]
        if candidates.empty:
            continue
        idx = candidates.idxmin()
        gap = dates.loc[idx] - target
        if pd.isna(gap) or gap > pd.Timedelta(days=2):
            continue
        close_at_horizon = float(hist_df.loc[idx, "close"])
        horizons[str(h)] = round((close_at_horizon / entry["price_at_analysis"] - 1) * 100, 3)
        changed = True

    return changed


def journal_summary() -> dict:
    """خلاصه عملکرد تا الان - دقت جهت‌گیری (نه دقت مقدار دقیق سود)"""
    entries = _load_journal()
    resolved = [e for e in entries if e["outcome_return_pct"] is not None]
    if not resolved:
        return {"total_entries": len(entries), "resolved": 0, "note": "هنوز نتیجه‌ای ثبت نشده"}

    correct = sum(
        1 for e in resolved
        if _classify_score(e["final_score"]) == _classify_return(e["outcome_return_pct"])
    )
    buy_entries = [e for e in resolved if e["final_score"] > 0.15]
    avg_buy_return = (sum(e["outcome_return_pct"] for e in buy_entries) / len(buy_entries)) if buy_entries else 0

    return {
        "total_entries": len(entries),
        "resolved": len(resolved),
        "direction_accuracy_pct": round(correct / len(resolved) * 100, 1),
        "avg_return_when_recommended_buy_pct": round(avg_buy_return, 2),
        "note": "با نمونه کم (زیر ۲۰-۳۰ تا) به این اعداد خیلی اعتماد نکن",
    }


def learn_from_journal(min_samples: int = 100, holdout_frac: float = 0.25, purge_days: int | None = None, embargo_days: int = 0) -> dict:
    """Run the V10.1 context-aware evolutionary learner.

    The old learner fit one global logistic model over all symbols/horizons/regimes,
    could promote when no independent holdout existed, and sometimes learned from
    factor values that had already been transformed by a previous learned direction.
    This wrapper keeps the public API but delegates to the hardened learner, storing
    one champion genome per symbol/horizon/regime context.
    """
    entries = _load_journal()
    resolved = [e for e in entries if e.get("outcome_return_pct") is not None]
    from evolutionary_learner import context_key, evolve_context
    initial_context_counts = {}
    for entry in resolved:
        key = context_key(entry)
        initial_context_counts[key] = initial_context_counts.get(key, 0) + 1
    if len(resolved) < min_samples:
        return {
            "status": "insufficient_data", "have": len(resolved), "need": min_samples,
            "context_sample_counts": initial_context_counts,
            "contexts_ready": sum(1 for count in initial_context_counts.values() if count >= min_samples),
            "note": f"هنوز فقط {len(resolved)} نتیجهٔ واقعی resolve شده؛ حداقل {min_samples} نتیجه برای شروع لازم است و حدنصاب جداگانه برای هر نماد/افق/رژیم محاسبه می‌شود.",
        }

    # Backfill the direction-neutral market outcome for journals created before V13.1.
    # This is safe because outcome_return_pct is defined from analysis price -> future price
    # and does not depend on the chosen BUY/SELL action.
    for e in resolved:
        if e.get("future_market_return_pct") is None:
            e["future_market_return_pct"] = float(e["outcome_return_pct"])
            e["counterfactual_target_source"] = "legacy_outcome_return_pct"
    _save_journal(entries)

    # Keep exact-regime champions, but also train a separately validated pooled model
    # for each symbol+horizon. The pooled model is a safe fallback when one regime
    # has too few resolved observations; it never borrows another asset or horizon.
    groups = {}
    pooled_groups = {}
    for entry in resolved:
        groups.setdefault(context_key(entry), []).append(entry)
        symbol = str(entry.get("symbol") or "GLOBAL").upper()
        try:
            horizon = int(entry.get("horizon_days") or 0)
        except Exception:
            horizon = 0
        pooled_key = f"{symbol}|h{horizon}|all"
        pooled_entry = dict(entry)
        pooled_entry["regime"] = "all"
        pooled_groups.setdefault(pooled_key, []).append(pooled_entry)

    existing = {}
    if os.path.exists(WEIGHTS_PATH):
        try:
            raw = json.loads(open(WEIGHTS_PATH, "r", encoding="utf-8").read())
            existing = raw.get("contexts", {}) if isinstance(raw, dict) else {}
        except Exception:
            existing = {}

    updated_contexts = dict(existing)
    reports = []
    training_jobs = (
        [(key, group, "regime_specific") for key, group in sorted(groups.items())]
        + [(key, group, "symbol_horizon_pooled") for key, group in sorted(pooled_groups.items())]
    )
    for key, group, scope in training_jobs:
        incumbent = updated_contexts.get(key)
        result = evolve_context(
            group, incumbent, min_samples=min_samples,
            validation_frac=0.20, promotion_frac=0.20, final_frac=0.20,
            purge_days=purge_days,
            embargo_days=(embargo_days if embargo_days > 0 else None),
            seed=20260818 + len(group) + sum(ord(ch) for ch in scope),
        )
        reports.append({
            "context": key, "scope": scope,
            **{k: v for k, v in result.items() if k not in {"weights"}},
        })
        if result.get("status") == "updated":
            updated_contexts[key] = result

    promoted = [r for r in reports if r.get("status") == "updated"]
    rejected = [r for r in reports if r.get("status") == "rejected_challenger"]
    validated = [r for r in reports if r.get("final_holdout_samples", 0) >= 5]
    context_sample_counts = {key: len(group) for key, group in sorted(groups.items())}
    pooled_sample_counts = {key: len(group) for key, group in sorted(pooled_groups.items())}
    all_sample_counts = {**context_sample_counts, **pooled_sample_counts}
    contexts_below_minimum = {
        key: count for key, count in all_sample_counts.items() if count < min_samples
    }
    if (all_sample_counts
            and len(contexts_below_minimum) == len(all_sample_counts)
            and all(item.get("status") == "insufficient_data" for item in reports)):
        return {
            "status": "insufficient_context_data",
            "samples_used": len(resolved),
            "contexts_seen": len(groups),
            "pooled_contexts_seen": len(pooled_groups),
            "contexts_ready": 0,
            "context_sample_counts": context_sample_counts,
            "pooled_sample_counts": pooled_sample_counts,
            "contexts_below_minimum": contexts_below_minimum,
            "minimum_samples_per_context": int(min_samples),
            "contexts_promoted": 0,
            "contexts_rejected": 0,
            "reports": reports,
            "note": (
                f"برای ارتقای هر مدل حداقل {min_samples} نتیجهٔ واقعی لازم است. "
                "نمونه‌ها علاوه بر رژیم‌های جدا، در سطح نماد+افق نیز تجمیع می‌شوند؛ "
                "Champion فقط پس از آزمون زمانی مستقل و پوشش هزینه‌ها قابل ارتقاست."
            ),
        }



    # Backward-compatible top-level weights: choose the latest validated context
    # only for legacy callers. New code should request a context-specific champion.
    legacy_weights = None
    if updated_contexts:
        best_key = max(updated_contexts, key=lambda k: int(updated_contexts[k].get("trained_on_samples", 0)))
        legacy_weights = updated_contexts[best_key].get("weights")

    payload = {
        "schema_version": 5,
        "model_role": "context_champion",
        "contexts": updated_contexts,
        "weights": legacy_weights or {},
        "trained_on_samples": len(resolved),
        "contexts_seen": len(groups),
        "pooled_contexts_seen": len(pooled_groups),
        "pooled_contexts_ready": sum(1 for count in pooled_sample_counts.values() if count >= min_samples),
        "pooled_sample_counts": pooled_sample_counts,
        "contexts_promoted": len(promoted),
        "contexts_rejected": len(rejected),
        "validated_contexts": len(validated),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "evolutionary_method": "nested_walk_forward_evolutionary_logistic",
        "learning_scopes": ["regime_specific", "symbol_horizon_pooled"],
        "minimum_resolved_per_scope": int(min_samples),
    }

    # Never overwrite the champion file merely because a candidate failed.
    # If nothing has ever been learned, a validated first champion is allowed.
    if not updated_contexts:
        return {
            "status": "insufficient_validation",
            "samples_used": len(resolved),
            "contexts_seen": len(groups),
            "contexts_promoted": len(promoted),
            "contexts_rejected": len(rejected),
            "validated_contexts": len(validated),
            "reports": reports,
            "note": "هیچ context دارای اعتبارسنجی مستقل کافی نبود؛ وزن‌ها تغییر نکردند.",
        }

    with open(WEIGHTS_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    # Keep legacy health information, but now store per-context diagnostics.
    with open(MODEL_HEALTH_PATH, "w", encoding="utf-8") as f:
        json.dump({"schema_version": 2, "contexts": reports,
                   "updated_at": datetime.now(timezone.utc).isoformat()}, f, ensure_ascii=False, indent=2)

    status = "updated" if promoted else "rejected_challenger"
    best_holdout = None
    best_holdout_samples = 0
    best_train = None
    for r in reports:
        if r.get("final_holdout_samples", 0) > best_holdout_samples:
            best_holdout_samples = r.get("final_holdout_samples", 0)
            best_holdout = r.get("final_holdout_accuracy")
            best_train = r.get("train_accuracy")
    return {
        "status": status,
        "samples_used": len(resolved),
        "holdout_accuracy": best_holdout,
        "holdout_samples": best_holdout_samples,
        "train_accuracy": best_train,
        "contexts_seen": len(groups),
        "contexts_promoted": len(promoted),
        "contexts_rejected": len(rejected),
        "reports": reports,
        "note": (
            "یادگیری دو سطح دارد: Champion اختصاصی رژیم و مدل پشتیبانِ تجمیعی برای همان نماد+افق. "
            "هر دو باید در آزمون زمانی، بازده خالص پس از هزینه و مقایسه با baseline برتری نشان دهند؛ "
            "در غیر این صورت نسخهٔ قبلی حفظ می‌شود."
        ),
    }




def counterfactual_learning_summary() -> dict:
    """Summarize how BUY/SELL/HOLD would have performed on all resolved states."""
    entries = _load_journal()
    rows = [e.get("counterfactual_outcomes") for e in entries if isinstance(e.get("counterfactual_outcomes"), dict) and e.get("outcome_return_pct") is not None]
    if not rows:
        return {"status": "insufficient_data", "samples": 0}
    summary = {}
    for action in ("BUY", "SELL", "HOLD"):
        vals = [float(r[action]) for r in rows if r.get(action) is not None]
        if not vals:
            continue
        wins = sum(v > 0 for v in vals)
        summary[action] = {
            "samples": len(vals),
            "win_rate_pct": round(wins / len(vals) * 100, 1),
            "avg_net_return_pct": round(sum(vals) / len(vals), 4),
            "median_net_return_pct": round(float(__import__("numpy").median(vals)), 4),
        }
    return {"status": "ok", "samples": len(rows), "actions": summary}


def load_learned_weights(
    symbol: str | None = None, horizon_days: int | None = None,
    regime: str | None = None, *, strict_context: bool = False,
):
    """Load exact-regime weights, then a validated pooled symbol+horizon fallback."""
    if not os.path.exists(WEIGHTS_PATH):
        return None
    try:
        payload = json.load(open(WEIGHTS_PATH, "r", encoding="utf-8"))
    except Exception:
        return None
    contexts = payload.get("contexts") if isinstance(payload, dict) else None
    if not isinstance(contexts, dict):
        return payload.get("weights") if isinstance(payload, dict) else None
    sym = str(symbol or "").upper()
    try:
        hor = int(horizon_days or 0)
    except Exception:
        hor = 0
    reg = str(regime or "unknown").lower()
    exact = f"{sym}|h{hor}|{reg}"
    pooled = f"{sym}|h{hor}|all"

    def selected(key: str, mode: str):
        block = contexts.get(key)
        if not isinstance(block, dict):
            return None
        weights = dict(block.get("weights") or {})
        if not weights:
            return None
        weights["_learning_selection"] = {
            "mode": mode, "context": key,
            "samples": int(block.get("trained_on_samples", 0) or 0),
            "generation": int(block.get("generation", 0) or 0),
        }
        return weights

    exact_weights = selected(exact, "exact_regime")
    if exact_weights is not None:
        return exact_weights
    pooled_weights = selected(pooled, "symbol_horizon_pooled")
    if pooled_weights is not None:
        return pooled_weights
    if strict_context:
        return None
    prefix = f"{sym}|h{hor}|"
    candidates = [
        (key, value) for key, value in contexts.items()
        if key.startswith(prefix) and key not in {exact, pooled}
        and isinstance(value, dict) and isinstance(value.get("weights"), dict)
    ]
    if candidates:
        candidates.sort(
            key=lambda item: int(item[1].get("trained_on_samples", 0) or 0),
            reverse=True,
        )
        return selected(candidates[0][0], "legacy_cross_regime_fallback")
    legacy = payload.get("weights") or None
    if isinstance(legacy, dict):
        legacy = dict(legacy)
        legacy["_learning_selection"] = {
            "mode": "legacy_global_fallback", "context": None,
            "samples": int(payload.get("trained_on_samples", 0) or 0),
        }
    return legacy




def _wilson_lower_bound(correct: int, n: int, z: float = 1.96) -> float:
    """
    ⚠️ اصلاح (بررسی خارجی #5): حد پایین فاصله اطمینان Wilson برای یک نسبت
    دوجمله‌ای - استاندارد آماری برای "نمره‌دهی محافظه‌کارانه" وقتی نمونه کم
    است. برخلاف نسبت خام (correct/n)، این عدد به‌طور خودکار با نمونه کم به
    سمت ۰ کشیده می‌شود: مثلاً ۷۰٪ روی ۲۰ نمونه حد پایینش حدود ۴۶٪ است، ولی
    ۶۵٪ روی ۱۰۰۰ نمونه حد پایینش حدود ۶۲٪ - یعنی نمونه بزرگ‌تر با دقت کمی
    کمتر، از نمونه کوچک‌تر با دقت ظاهراً بالاتر قابل‌اعتمادتر است. دقیقاً
    مشکلی که در بررسی خارجی مطرح شده بود: "even 70% on 20 trades vs 70% on
    1000 trades don't mean the same thing".
    """
    if n == 0:
        return 0.0
    p = correct / n
    denom = 1 + z ** 2 / n
    center = p + z ** 2 / (2 * n)
    margin = z * ((p * (1 - p) / n + z ** 2 / (4 * n ** 2)) ** 0.5)
    return max(0.0, (center - margin) / denom)


def learn_source_trust(min_samples: int = 30) -> dict:
    """Learn source trust from direction *and* economic outcome, conservatively.

    Accuracy remains a component, but a source must also demonstrate economically
    useful directional returns after the central execution cost.
    """
    from research_validation import block_bootstrap_returns
    entries = _load_journal()
    resolved = [e for e in entries if e.get("outcome_return_pct") is not None and e.get("ai_score") is not None]
    if len(resolved) < min_samples:
        return {"status": "insufficient_data", "have": len(resolved), "need": min_samples,
                "note": f"هنوز {len(resolved)} نمونه با هر دو منبع داری، حداقل {min_samples} تا لازمه."}

    n=len(resolved)
    metrics={}
    for source, score_key in (("bot","final_score"),("ai","ai_score")):
        correct=0; returns=[]
        for e in resolved:
            predicted=_classify_score(float(e.get(score_key,0.0)))
            actual=_classify_return(float(e["outcome_return_pct"]))
            correct += int(predicted == actual)
            direction = 1 if predicted == "up" else -1 if predicted == "down" else 0
            gross=float(e["outcome_return_pct"])
            if direction:
                try:
                    cost=float(__import__('cost_model').round_trip_cost_bps(e.get("symbol"))) / 100.0
                except Exception:
                    cost=float(ROUND_TRIP_COST_BPS)/100.0
                returns.append(direction*gross-cost)
            else:
                returns.append(0.0)
        wilson=_wilson_lower_bound(correct,n)
        boot=block_bootstrap_returns(returns,n_iter=1200,block=max(2,min(10,len(returns)//5)),seed=20260818+(1 if source=="ai" else 0))
        lower_return=float(boot.get("p05",0.0)) if boot.get("status")=="ok" else 0.0
        # Convert economic lower bound into a bounded non-negative evidence score.
        econ_score=float(np.clip(0.5 + lower_return/2.0, 0.0, 1.0))
        evidence=0.6*wilson + 0.4*econ_score
        metrics[source]={
            "accuracy":correct/n, "wilson_lower":wilson, "mean_net_return_pct":float(np.mean(returns)),
            "net_return_lower_pct":lower_return, "evidence_score":evidence, "samples":n,
        }

    total=metrics["bot"]["evidence_score"]+metrics["ai"]["evidence_score"]
    trust={"bot":0.5,"ai":0.5} if total<=0 else {"bot":round(metrics["bot"]["evidence_score"]/total,3),"ai":round(metrics["ai"]["evidence_score"]/total,3)}
    # Also persist context-aware trust so future arbitration can distinguish
    # asset/horizon/regime-specific reliability instead of one global number.
    context_trust = SourceTrust(prior=0.5, prior_weight=max(10.0, float(min_samples)))
    for e in resolved:
        outcome=float(e["outcome_return_pct"])
        reg=str(e.get("regime") or "unknown"); instr=str(e.get("instrument_id") or e.get("symbol") or "GLOBAL")
        for source, score_key in (("bot","final_score"),("ai","ai_score")):
            predicted=_classify_score(float(e.get(score_key,0.0))); actual=_classify_return(outcome)
            context_trust.update(source, predicted == actual, instrument_id=instr, horizon=str((e.get("horizon_spec") or {}).get("value", e.get("horizon_days", "unknown"))), regime=reg)
    payload={
        "trust":trust,"calibrated":True,"samples":n,
        "bot_accuracy_pct":round(metrics["bot"]["accuracy"]*100,1),"ai_accuracy_pct":round(metrics["ai"]["accuracy"]*100,1),
        "bot_wilson_lower_bound_pct":round(metrics["bot"]["wilson_lower"]*100,1),"ai_wilson_lower_bound_pct":round(metrics["ai"]["wilson_lower"]*100,1),
        "bot_mean_net_return_pct":round(metrics["bot"]["mean_net_return_pct"],4),"ai_mean_net_return_pct":round(metrics["ai"]["mean_net_return_pct"],4),
        "bot_net_return_lower_pct":round(metrics["bot"]["net_return_lower_pct"],4),"ai_net_return_lower_pct":round(metrics["ai"]["net_return_lower_pct"],4),
        "trust_method":"wilson_60pct_plus_bootstrap_economic_40pct","samples_used":n,"updated_at":datetime.now(timezone.utc).isoformat(),
        "context_trust": context_trust.snapshot(),
    }
    with open(TRUST_PATH,"w",encoding="utf-8") as f: json.dump(payload,f,ensure_ascii=False,indent=2)
    return {"status":"updated","samples_used":n,"new_trust_weights":trust,
            "bot_accuracy_pct":round(metrics["bot"]["accuracy"]*100,1),
            "ai_accuracy_pct":round(metrics["ai"]["accuracy"]*100,1),
            "bot_wilson_lower_bound_pct":round(metrics["bot"]["wilson_lower"]*100,1),
            "ai_wilson_lower_bound_pct":round(metrics["ai"]["wilson_lower"]*100,1),
            "metrics":metrics,
            "note":"وزن منابع اکنون علاوه بر Wilson accuracy، به lower bound بازده خالص پس از هزینه هم وابسته است؛ بنابراین accuracy بالا با بازده اقتصادی ضعیف نمی‌تواند به‌تنهایی وزن بالا بگیرد."}

