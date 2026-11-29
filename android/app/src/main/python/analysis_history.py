"""Bounded local archive of completed NOVA analysis snapshots."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()
DEFAULT_MAX_RECORDS = 500
MAX_RECORD_BYTES = 256 * 1024
_SECRET_PATTERNS = (
    re.compile(r"(?i)AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._-]{12,}"),
    re.compile(r"(?i)(api[_-]?key[\s\"']*[:=][\s\"']*)[^\s\"']+"),
)


def _safe_text(value: Any, limit: int = 700) -> str:
    text = str(value if value is not None else "")
    for pattern in _SECRET_PATTERNS:
        if pattern.groups:
            text = pattern.sub(lambda match: (match.group(1) or "") + "[REDACTED]", text)
        else:
            text = pattern.sub("[REDACTED]", text)
    return text[:limit]


def _pick(source: Any, keys: tuple[str, ...]) -> dict:
    if not isinstance(source, dict):
        return {}
    return {key: source[key] for key in keys if key in source}


def _safe_list(value: Any, limit: int = 8) -> list:
    if not isinstance(value, list):
        return []
    return [_safe_text(item, 500) for item in value[:limit]]


def _compact_errors(value: Any) -> list[dict]:
    if not isinstance(value, list):
        return []
    rows = []
    for item in value[:8]:
        if isinstance(item, dict):
            rows.append({
                "provider": _safe_text(item.get("provider"), 100),
                "symbol": _safe_text(item.get("symbol"), 80),
                "error": _safe_text(item.get("error"), 700),
            })
    return rows


def _compact_ai(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    out = _pick(value, (
        "status", "provider", "provider_label", "model", "recommendation",
        "confidence_pct", "horizon",
    ))
    for key in ("summary", "ai_opinion_text", "error"):
        if value.get(key):
            out[key] = _safe_text(value[key], 700)
    attempts = value.get("attempts")
    if isinstance(attempts, list):
        out["attempts"] = [{
            "provider": _safe_text(item.get("provider"), 100),
            "status": _safe_text(item.get("status"), 40),
            "reason": _safe_text(item.get("reason"), 300),
            "error": _safe_text(item.get("error"), 500),
        } for item in attempts[:6] if isinstance(item, dict)]
    return out


def _compact_asset(asset: Any) -> dict:
    if not isinstance(asset, dict):
        return {}
    out = _pick(asset, (
        "symbol", "price", "price_unit", "price_provider", "price_is_live",
        "price_updated_at", "observation_as_of", "as_of", "as_of_source", "score",
        "factor_recommendation", "horizon", "horizon_days", "probability_status",
        "data_quality", "regime", "journal_id",
    ))
    out["decision_gate"] = _pick(asset.get("decision_gate"), ("status", "reasons", "optional_missing"))
    out["decision_gate"]["reasons"] = _safe_list(out["decision_gate"].get("reasons"), 12)
    out["final_decision"] = _pick(asset.get("final_decision"), (
        "label", "action_type", "risk_gate", "confidence_pct", "signal_strength_pct",
        "model_confidence_pct", "trade_quality_score", "reasoning",
    ))
    if "reasoning" in out["final_decision"]:
        out["final_decision"]["reasoning"] = _safe_text(out["final_decision"]["reasoning"], 700)
    out["internal_research_signal"] = _pick(asset.get("internal_research_signal"), (
        "recommendation", "label", "score", "evidence_strength_pct",
        "directional_strength_pct", "evidence_confidence_pct", "evidence_coverage",
        "chart_score", "news_score", "web_score", "method", "limitations",
    ))
    out["ai_second_opinion"] = _compact_ai(asset.get("ai_second_opinion"))
    out["source_quality_summary"] = _pick(asset.get("source_quality_summary"), (
        "mean_source_quality", "source_count", "fresh_source_count", "stale_source_count",
    ))
    sources = asset.get("data_sources")
    out["data_sources"] = {
        str(key): _safe_text(value, 160)
        for key, value in sources.items()
        if value not in (None, "", "unknown")
    } if isinstance(sources, dict) else {}
    factors = asset.get("factors")
    out["factors"] = [{
        "name": _safe_text(item.get("name"), 100),
        "score": item.get("score"),
        "raw_score": item.get("raw_score"),
        "weight": item.get("weight"),
        "raw_weight": item.get("raw_weight"),
        "quality": item.get("quality"),
        "active": item.get("active"),
        "detail": _safe_text(item.get("detail"), 350),
    } for item in factors[:12] if isinstance(item, dict)] if isinstance(factors, list) else []
    return out


def build_analysis_record(result: dict) -> dict:
    if not isinstance(result, dict):
        raise TypeError("analysis result must be an object")
    generated_at = _safe_text(result.get("generated_at") or datetime.now(timezone.utc).isoformat(), 80)
    assets = [_compact_asset(item) for item in (result.get("assets") or []) if isinstance(item, dict)][:4]
    diagnostics = result.get("diagnostics") if isinstance(result.get("diagnostics"), dict) else {}
    record = {
        "archive_version": 1,
        "generated_at": generated_at,
        "data_mode": _safe_text(result.get("data_mode"), 40),
        "is_synthetic": bool(result.get("is_synthetic", False)),
        "asset_count": int(result.get("asset_count", len(assets)) or 0),
        "required_asset_count": int(result.get("required_asset_count", 4) or 4),
        "complete_watchlist": bool(result.get("complete_watchlist", False)),
        "missing_assets": _safe_list(result.get("missing_assets"), 8),
        "analysis_summary": _pick(result.get("analysis_summary"), (
            "assets_completed", "assets_required", "average_data_quality_pct",
            "factors_total", "factors_active", "fitted_probability_models",
            "calibrated_probability_models", "decisions_passed_risk_gates",
            "decisions_blocked", "assets_with_ai_opinion", "factor_engine_version",
        )),
        "diagnostics": {
            "market_errors": _compact_errors(diagnostics.get("market_errors")),
            "macro_errors": _compact_errors(diagnostics.get("macro_errors")),
            "ai_errors": _compact_errors(diagnostics.get("ai_errors")),
            "ai_opinions_successful": diagnostics.get("ai_opinions_successful", 0),
            "provider_fallbacks": _compact_errors(diagnostics.get("provider_fallbacks")),
            "decision_status": _safe_text(diagnostics.get("decision_status"), 50),
        },
        "assets": assets,
        "note": _safe_text(result.get("note"), 900),
    }
    identity = generated_at + "|" + "|".join(str(item.get("symbol", "")) for item in assets)
    record["run_id"] = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    return record


def append_analysis_record(result: dict, state_dir: str | Path, *, max_records: int = DEFAULT_MAX_RECORDS) -> dict:
    record = build_analysis_record(result)
    encoded = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_RECORD_BYTES:
        raise ValueError("compact analysis record exceeds archive size limit")
    maximum = max(1, min(5000, int(max_records)))
    root = Path(state_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "analysis_history.jsonl"
    with _LOCK:
        previous = []
        if path.is_file():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    item = json.loads(line)
                    if isinstance(item, dict):
                        previous.append(json.dumps(item, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
                except Exception:
                    continue
        previous = previous[-(maximum - 1):] if maximum > 1 else []
        previous.append(encoded)
        temporary = path.with_suffix(".jsonl.tmp")
        temporary.write_text("\n".join(previous) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    return {"saved": True, "run_id": record["run_id"], "generated_at": record["generated_at"]}


def load_analysis_history(state_dir: str | Path, *, limit: int = 50) -> list[dict]:
    maximum = max(1, min(500, int(limit)))
    path = Path(state_dir) / "analysis_history.jsonl"
    if not path.is_file():
        return []
    rows = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    rows.append(item)
            except Exception:
                continue
    except Exception:
        return []
    return rows[-maximum:]
