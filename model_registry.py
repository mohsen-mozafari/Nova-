"""Auditable model registry with real champion/challenger promotion gates."""
import hashlib, json
from datetime import datetime, timezone
from pathlib import Path
from runtime_config import (MODEL_REGISTRY_DIR, MIN_MODEL_EDGE_VS_BASELINE, MAX_MODEL_BRIER, MIN_MODEL_OOS_SAMPLES,
                              MODEL_PIT_EMBARGO_SECONDS, MODEL_HISTORY_DIR)


def _stable_hash(obj) -> str:
    blob = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def _feature_schema_hash(feature_cols) -> str:
    blob = "|".join(map(str, feature_cols or [])).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:32]


def _parse_ts(value):
    if value is None or value == "":
        return None
    try:
        import pandas as pd
        ts = pd.Timestamp(value)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return ts.tz_convert("UTC")
    except Exception:
        return None


def _pit_bounds(meta: dict, manifest: dict | None = None):
    m = meta or {}
    man = manifest or {}
    merged = {**man.get("model_pit", {}), **m.get("model_pit", {})}
    training_end = _parse_ts(merged.get("training_end") or m.get("training_end") or m.get("train_end"))
    label_end = _parse_ts(merged.get("label_end") or m.get("label_end"))
    available = _parse_ts(merged.get("model_available_at") or man.get("model_available_at") or m.get("model_available_at") or man.get("promoted_at"))
    return training_end, label_end, available


def _model_is_available_as_of(manifest: dict, as_of, *, embargo_seconds: int = MODEL_PIT_EMBARGO_SECONDS) -> bool:
    ts = _parse_ts(as_of)
    if ts is None:
        return True
    meta = manifest.get("model", {}) or {}
    training_end, label_end, available = _pit_bounds(meta, manifest)
    if available is not None and available > ts:
        return False
    cutoff = ts - __import__("pandas").Timedelta(seconds=max(0, int(embargo_seconds)))
    if label_end is not None and label_end > cutoff:
        return False
    if training_end is not None and training_end > cutoff:
        return False
    return True


def _iter_champion_history(symbol: str, horizon: int):
    safe = "".join(c if c.isalnum() else "_" for c in symbol)
    current = _manifest_path(symbol, horizon)
    paths = []
    if current.exists():
        paths.append(current)
    hist_dir = Path(MODEL_HISTORY_DIR)
    if hist_dir.exists():
        paths.extend(sorted(hist_dir.glob(f"{safe}_h{int(horizon)}_champion_*.json"), reverse=True))
    seen=set()
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        try:
            yield json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue


def select_champion_as_of(symbol: str, horizon: int, as_of, *, embargo_seconds: int = MODEL_PIT_EMBARGO_SECONDS) -> dict | None:
    """Select the newest champion whose model vintage existed and was fully known by ``as_of``."""
    eligible=[]
    for man in _iter_champion_history(symbol, horizon):
        if not _model_is_available_as_of(man, as_of, embargo_seconds=embargo_seconds):
            continue
        _, _, available = _pit_bounds(man.get("model", {}) or {}, man)
        available = available or _parse_ts(man.get("promoted_at"))
        eligible.append((available or __import__("pandas").Timestamp.min.tz_localize("UTC"), man))
    if not eligible:
        return None
    eligible.sort(key=lambda x:x[0])
    return eligible[-1][1]


def _manifest_path(symbol: str, horizon: int) -> Path:
    safe = "".join(c if c.isalnum() else "_" for c in symbol)
    return Path(MODEL_REGISTRY_DIR) / f"{safe}_h{int(horizon)}_champion.json"


def register(symbol: str, horizon: int, model_meta: dict, *, horizon_spec=None, dataset_hash: str | None = None,
             feature_schema_hash: str | None = None, code_version: str | None = None, role: str = "candidate", artifacts: dict | None = None) -> str:
    now = datetime.now(timezone.utc)
    version = now.strftime("%Y%m%dT%H%M%S%fZ")
    safe = "".join(c if c.isalnum() else "_" for c in symbol)
    path = Path(MODEL_REGISTRY_DIR) / f"{safe}_h{int(horizon)}_{version}.json"
    safe_meta = {k: v for k, v in model_meta.items() if not str(k).startswith("_")}
    payload = {
        "schema_version": 5, "model_version": path.stem, "symbol": symbol, "horizon": int(horizon),
        "context": {"symbol": symbol, "horizon": int(horizon)},
        "horizon_spec": horizon_spec.as_dict() if horizon_spec is not None else None,
        "created_at": now.isoformat(), "role": role,
        "model_pit": {
            "training_start": model_meta.get("training_start") or model_meta.get("train_start"),
            "training_end": model_meta.get("training_end") or model_meta.get("train_end"),
            "label_end": model_meta.get("label_end"),
            "model_available_at": model_meta.get("model_available_at") or now.isoformat(),
        },
        "model_available_at": model_meta.get("model_available_at") or now.isoformat(),
        "reproducibility": {
            "artifact_root": str(Path(MODEL_REGISTRY_DIR).resolve()),
            "dataset_hash": dataset_hash or model_meta.get("dataset_hash") or _stable_hash({"symbol": symbol, "horizon": horizon, "samples": model_meta.get("train_samples")}),
            "feature_schema_hash": feature_schema_hash or model_meta.get("feature_schema_hash") or _stable_hash(model_meta.get("feature_cols", [])),
            "code_version": code_version or "unknown",
        },
        "model": safe_meta,
    }
    Path(MODEL_REGISTRY_DIR).mkdir(parents=True, exist_ok=True)
    if artifacts:
        try:
            import joblib
            artifact_dir = Path(MODEL_REGISTRY_DIR) / "artifacts"; artifact_dir.mkdir(parents=True, exist_ok=True)
            artifact_paths = {}
            for name, obj in artifacts.items():
                if obj is None: continue
                ap = artifact_dir / f"{path.stem}_{name}.joblib"
                joblib.dump(obj, ap)
                artifact_paths[name] = str(ap.relative_to(Path(MODEL_REGISTRY_DIR)))
            payload["artifacts"] = artifact_paths
            model_meta["_artifact_paths"] = artifact_paths
        except Exception as exc:
            payload["artifacts_error"] = str(exc)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload["model_version"]


def _metric(meta: dict, key: str, default=None):
    value = meta.get(key, default)
    try: return float(value)
    except (TypeError, ValueError): return default


def _resolve_artifact_path(rel_or_abs: str) -> Path:
    """Resolve an artifact path and refuse anything that escapes the registry.

    Security (audit stage-5/Q): manifest-supplied paths are treated as
    untrusted. A path containing ``..`` (or an absolute path outside the
    registry root) is rejected to prevent path traversal and to keep the
    joblib/pickle load surface confined to registry-owned files.
    """
    root = Path(MODEL_REGISTRY_DIR).resolve()
    p = Path(rel_or_abs)
    full = (p if p.is_absolute() else (root / p)).resolve()
    if root not in full.parents and full != root:
        raise ValueError(f"artifact path escapes registry root: {rel_or_abs!r}")
    return full


def verify_champion_artifacts(candidate_meta: dict, *, symbol: str, horizon: int, require: bool = True) -> list[str]:
    """Return a list of integrity failures for a candidate's persisted artifacts.

    Champion promotion must not rely on registry metadata alone (audit stage-3):
    the artifact must exist, actually load, expose a probability API, and be
    consistent with the recorded feature schema / horizon. An empty list means
    the artifacts passed every check.
    """
    reasons: list[str] = []
    paths = candidate_meta.get("_artifact_paths") or candidate_meta.get("artifacts") or {}
    if not paths:
        return ["missing_artifacts"] if require else []
    try:
        import joblib
    except Exception:
        return ["joblib_unavailable"]

    loaded = {}
    for name, rel in paths.items():
        try:
            full = _resolve_artifact_path(rel)
        except ValueError:
            reasons.append("artifact_path_escape")
            continue
        if not full.exists():
            reasons.append(f"artifact_missing:{name}")
            continue
        try:
            loaded[name] = joblib.load(full)
        except Exception:
            reasons.append(f"artifact_unloadable:{name}")

    # The direction model is the minimum required to produce a signal.
    if "direction" not in loaded:
        reasons.append("direction_artifact_unloadable")
    elif not hasattr(loaded["direction"], "predict_proba"):
        reasons.append("direction_not_a_probabilistic_classifier")

    # Horizon consistency between metadata and the promotion target.
    meta_h = candidate_meta.get("horizon")
    if meta_h is not None:
        try:
            if int(meta_h) != int(horizon):
                reasons.append("horizon_mismatch")
        except (TypeError, ValueError):
            reasons.append("horizon_unparseable")

    # Feature-schema consistency: if a schema hash was recorded, it must match a
    # fresh hash of the recorded feature columns (guards silent schema drift).
    recorded_hash = candidate_meta.get("feature_schema_hash")
    feature_cols = candidate_meta.get("feature_cols")
    if recorded_hash and feature_cols is not None:
        recorded = str(recorded_hash)
        expected_full = _feature_schema_hash(list(feature_cols))
        expected_short = _stable_hash(list(feature_cols))
        if recorded not in {expected_full, expected_short}:
            reasons.append("feature_schema_mismatch")

    return reasons


def promotion_score(meta: dict) -> float:
    """Higher is better using development-only selection metrics. Locked final-test
    metrics are report-only and must not decide champion promotion.
    """
    auc = _metric(meta, "selection_auc", 0.5) or 0.5
    bss = _metric(meta, "selection_brier_skill_score", 0.0) or 0.0
    score = (auc - 0.5) * 2.0 + max(-0.5, min(0.5, bss))
    return float(score)


def promote_candidate(candidate_version: str, candidate_meta: dict, *, symbol: str, horizon: int,
                       min_oos_samples: int = MIN_MODEL_OOS_SAMPLES, min_edge_vs_baseline: float = MIN_MODEL_EDGE_VS_BASELINE,
                       max_brier: float = MAX_MODEL_BRIER) -> dict:
    """Promote only after explicit OOS/calibration gates; never promote on train metrics."""
    reasons = []
    oos = int(candidate_meta.get("oos_samples", 0) or 0)
    if oos < min_oos_samples: reasons.append("insufficient_oos_samples")
    if not candidate_meta.get("calibrated", False): reasons.append("uncalibrated")
    selection_auc = _metric(candidate_meta, "selection_auc", None)
    if selection_auc is None or selection_auc < 0.53: reasons.append("weak_selection_auc")
    selection_bss = _metric(candidate_meta, "selection_brier_skill_score", None)
    if selection_bss is None or selection_bss <= 0.0: reasons.append("no_selection_brier_skill")
    brier = _metric(candidate_meta, "selection_brier", None)
    if brier is not None and brier > max_brier: reasons.append("poor_selection_brier")
    # Economic final-test results remain report-only here. A future promotion gate
    # should use a separate development/validation execution block, never the locked test.

    # Artifact integrity gate (audit stage-3): the candidate can only become
    # champion if its artifacts exist, load, and are schema/horizon-consistent.
    reasons.extend(verify_champion_artifacts(candidate_meta, symbol=symbol, horizon=horizon, require=True))

    manifest = _manifest_path(symbol, horizon)
    incumbent = None
    if manifest.exists():
        try: incumbent = json.loads(manifest.read_text(encoding="utf-8"))
        except Exception: incumbent = None

    candidate_score = promotion_score(candidate_meta)
    incumbent_score = float(incumbent.get("promotion_score", -999.0)) if incumbent else -999.0
    if incumbent and candidate_score <= incumbent_score + 0.02: reasons.append("not_better_than_champion")
    promoted = not reasons
    if promoted:
        artifact_paths = candidate_meta.get("_artifact_paths", {})
        artifact_hashes = {}
        for name, rel in (artifact_paths or {}).items():
            try:
                full = _resolve_artifact_path(rel)
                artifact_hashes[name] = hashlib.sha256(full.read_bytes()).hexdigest()
            except Exception:
                artifact_hashes[name] = None
        promoted_at = datetime.now(timezone.utc).isoformat()
        model_pit = candidate_meta.get("model_pit") or {
            "training_start": candidate_meta.get("training_start"),
            "training_end": candidate_meta.get("training_end") or candidate_meta.get("train_end"),
            "label_end": candidate_meta.get("label_end"),
            "model_available_at": candidate_meta.get("model_available_at") or promoted_at,
        }
        payload = {
            "schema_version": 3, "symbol": symbol, "horizon": int(horizon),
            "champion_version": candidate_version, "promotion_score": round(candidate_score, 6),
            "model": candidate_meta, "artifacts": artifact_paths,
            "artifact_sha256": artifact_hashes,
            "feature_schema_hash": candidate_meta.get("feature_schema_hash"),
            "model_pit": model_pit,
            "model_available_at": model_pit.get("model_available_at") or promoted_at,
            "promoted_at": promoted_at,
        }
        try:
            history_dir = Path(MODEL_HISTORY_DIR); history_dir.mkdir(parents=True, exist_ok=True)
            safe = "".join(c if c.isalnum() else "_" for c in symbol)
            archive = history_dir / f"{safe}_h{int(horizon)}_champion_{candidate_version}.json"
            archive.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        tmp = manifest.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(manifest)
    return {"promoted": promoted, "candidate_version": candidate_version, "candidate_score": candidate_score, "incumbent_score": incumbent_score, "reasons": reasons, "manifest": str(manifest)}


def load_champion(symbol: str, horizon: int) -> dict | None:
    path = _manifest_path(symbol, horizon)
    if not path.exists(): return None
    try: return json.loads(path.read_text(encoding="utf-8"))
    except Exception: return None


def load_champion_artifacts(symbol: str, horizon: int) -> dict:
    """Load only integrity-verified champion artifacts.

    Every artifact hash stored in the champion manifest is re-read from disk
    before `joblib.load`. Missing hashes are treated as an unsafe legacy manifest
    and skipped in production-grade paths.
    """
    manifest = load_champion(symbol, horizon) or {}
    paths = manifest.get("artifacts", {}) or {}
    expected_hashes = manifest.get("artifact_sha256", {}) or {}
    out = {}
    try:
        import joblib
    except Exception:
        return {}
    for name, path in paths.items():
        try:
            full = _resolve_artifact_path(path)
        except ValueError:
            continue
        if not full.exists():
            continue
        expected = expected_hashes.get(name)
        if not expected:
            continue
        actual = hashlib.sha256(full.read_bytes()).hexdigest()
        if actual != expected:
            continue
        try:
            obj = joblib.load(full)
            if name == "direction" and not hasattr(obj, "predict_proba"):
                continue
            out[name] = obj
        except Exception:
            continue
    return out


def score_champion_latest(symbol: str, horizon: int, df, *, extra_features=None, as_of=None, embargo_seconds: int = MODEL_PIT_EMBARGO_SECONDS) -> dict | None:
    """Score the currently registered champion on the latest PIT-safe feature row.

    This function is intentionally read-only: it never promotes a candidate and never
    mutates the registry. It returns the champion's stored OOS diagnostics plus a
    fresh probability/profitability score from its persisted artifacts.
    """
    manifest = select_champion_as_of(symbol, horizon, as_of, embargo_seconds=embargo_seconds) if as_of is not None else load_champion(symbol, horizon)
    if not manifest:
        return None
    if as_of is not None and not manifest.get("model_pit") and not (manifest.get("model", {}) or {}).get("model_pit"):
        # Legacy manifests have no auditable model vintage. Never apply them to
        # historical replay; the caller must use an as-of-trained fallback.
        return None
    if as_of is not None and not _model_is_available_as_of(manifest, as_of, embargo_seconds=embargo_seconds):
        return None
    artifacts = load_champion_artifacts(symbol, horizon)
    if "direction" not in artifacts:
        return None
    try:
        from probability_scorer import build_features
        data, feature_cols = build_features(df, horizon=horizon, extra_features=extra_features)
        meta = (manifest.get("model") or {}).copy()
        cols = list(meta.get("feature_cols") or feature_cols)
        latest = data.dropna(subset=cols).tail(1)
        if latest.empty:
            return None
        direction_model = artifacts["direction"]
        p_up = float(direction_model.predict_proba(latest[cols])[:, 1][0])
        out = dict(meta)
        out["probability_up"] = p_up
        out["probability_down"] = 1.0 - p_up
        # Spot mode has two distinct economic profitability models:
        # LONG profitability and EXIT/SELL profitability.  A SHORT-open model is
        # intentionally absent by default.  Keep the action semantics explicit so
        # a persisted champion can be reloaded after restart without silently
        # mapping EXIT back onto SHORT.
        for name, key in ((
            "long_profit", "probability_long_profitable"),
            ("exit_profit", "probability_exit_profitable"),
            ("short_profit", "probability_short_profitable"),
        ):
            model = artifacts.get(name)
            if model is not None:
                try:
                    out[key] = float(model.predict_proba(latest[cols])[:, 1][0])
                except Exception:
                    out[key] = None
            else:
                out[key] = None
        out["probability_profitable"] = out.get("probability_long_profitable")
        out["model_version"] = manifest.get("champion_version")
        out["champion_version"] = manifest.get("champion_version")
        try:
            from probability_scorer import _feature_drift_score
            recent_window = data.dropna(subset=cols).tail(250)
            out["live_drift"] = _feature_drift_score(
                None, recent_window[cols], reference=meta.get("drift_reference") or {}, min_recent_samples=200
            )
        except Exception as exc:
            out["live_drift"] = {"status":"unknown","mean_psi":None,"features":{},"reason":f"drift_check_failed:{type(exc).__name__}"}
        out["production_eligible"] = True
        out["champion_source"] = "registry"
        out["model_pit"] = manifest.get("model_pit") or meta.get("model_pit") or {}
        out["model_available_at"] = manifest.get("model_available_at") or meta.get("model_available_at")
        out["fitted"] = True
        out["calibrated"] = bool(meta.get("calibrated", True))
        return out
    except Exception:
        return None
