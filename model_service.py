"""Explicit training/deployment boundary: training creates candidates; live inference reads champions only."""
from __future__ import annotations
from pathlib import Path
import pandas as pd
import json
from multi_horizon import fit_all_horizons, default_specs
from model_registry import register, promote_candidate, score_champion_latest, load_champion
from runtime_config import DECISION_MODE, MODEL_TRAINING_DIR, ALLOW_LIVE_TRAINING, RESEARCH_LEDGER_PATH
from pit_utils import dataframe_hash

def train_all_horizons(symbol, df, *, extra_features=None, cost_bps=None, promote=True, dataset_label="research"):
    # Hard boundary: training is a research action, never an implicit live action.
    guard_live_training("train")
    meta=fit_all_horizons(df, extra_features=extra_features, cost_bps=cost_bps)
    results={}
    for code,m in (meta.get("horizon_models") or {}).items():
        hspec=m.get("horizon_spec") or {}; horizon=int(m.get("horizon",hspec.get("value",1)))
        m["training_dataset_hash"]=dataframe_hash(df)
        try:
            dates = pd.to_datetime(df["date"], utc=True, errors="coerce") if "date" in df.columns else None
            valid = dates.dropna() if dates is not None else []
            if len(valid):
                # fit_live_calibrated records the actual feature/training window.
                # Do not overwrite it with the full dataframe max, which includes the
                # locked final-test region and would corrupt model PIT provenance.
                m.setdefault("training_start", valid.min().isoformat())
                m.setdefault("training_end", m.get("training_end") or valid.max().isoformat())
                m.setdefault("label_end", m.get("label_end") or m.get("training_end"))
        except Exception:
            pass
        version=register(symbol,horizon,m,horizon_spec=None,dataset_hash=m.get("dataset_hash"),feature_schema_hash=m.get("feature_schema_hash"),role="candidate",artifacts=m.get("_artifacts"))
        m["model_version"]=version
        promo=promote_candidate(version,m,symbol=symbol,horizon=horizon) if promote else {"promoted":False,"reasons":["promotion_disabled"]}
        try:
            from research_ledger import record_experiment
            from VERSION import __version__ as code_version
            record_experiment(
                RESEARCH_LEDGER_PATH,
                experiment_id=f"{version}:{symbol}:{horizon}",
                dataset_hash=str(m.get("training_dataset_hash") or dataframe_hash(df)),
                code_version=code_version,
                config={"symbol":symbol,"horizon":horizon,"cost_bps":cost_bps,"feature_cols":m.get("feature_cols")},
                candidate=version,
                train_period=f"{m.get('training_start')}..{m.get('training_end')}",
                validation_period="walk_forward_development",
                test_period="locked_final_test",
                metrics={"selection_accuracy":m.get("selection_accuracy"),"selection_brier":m.get("selection_brier"),"final_test_accuracy":m.get("oos_accuracy"),"final_test_brier":m.get("oos_brier"),"promotion":promo},
                selection_stage="candidate_evaluation",
                notes="Final-test metrics are report-only; champion promotion uses development-only selection metrics.",
            )
        except Exception:
            pass
        results[code]={"model":m,"promotion":promo}
    run={"status":"ok","symbol":symbol,"dataset_hash":dataframe_hash(df),"results":results}
    out=Path(MODEL_TRAINING_DIR)/f"run_{symbol.replace('/','_')}_{dataframe_hash(df)[:12]}.json"; out.write_text(json.dumps(run,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    return run

def infer_all_horizons(symbol, df, *, extra_features=None, allow_degraded=False, selected_horizon_days=None, as_of=None):
    outputs={}; errors={}
    for code in ("SHORT","MEDIUM","LONG"):
        try:
            spec=next(x for x in default_specs() if x.code==code); hs=int(spec.days)
            # Horizon days are resolved to candle counts inside the training layer; use champion manifest lookup by recorded horizon when possible.
            candidates=[]
            for p in Path(__import__('runtime_config').MODEL_REGISTRY_DIR).glob(f"{symbol.replace('/','_')}_h*_champion.json"):
                try:
                    man=json.loads(p.read_text(encoding="utf-8"));
                    if (man.get("model") or {}).get("horizon_code")==code: candidates.append((man.get("horizon",0),man))
                except Exception: pass
            if not candidates:
                # fallback: latest champion matching the configured horizon days when timeframe is daily
                candidates=[(hs,load_champion(symbol,hs))] if load_champion(symbol,hs) else []
            if not candidates: raise RuntimeError(f"no champion model for {symbol}/{code}")
            horizon,man=max(candidates,key=lambda x:int(x[0] or 0)); scored=score_champion_latest(symbol,int(horizon),df,extra_features=extra_features,as_of=as_of)
            if scored is None: raise RuntimeError(f"champion scoring failed for {symbol}/{code}")
            outputs[code]=scored
        except Exception as exc: errors[code]=str(exc)
    if not outputs and not allow_degraded: raise RuntimeError(f"no deployable champion available: {errors}")
    selected_code = None
    if selected_horizon_days is not None and outputs:
        specs = {s.code: int(s.days) for s in default_specs()}
        selected_code = min(outputs, key=lambda code: abs(specs.get(code, 10**9) - int(selected_horizon_days)))
    elif outputs:
        selected_code = "MEDIUM" if "MEDIUM" in outputs else next(iter(outputs))
    selected = outputs.get(selected_code) if selected_code else None
    return {"horizon_models":outputs,"horizon_errors":errors,"selected_horizon":selected_code,
            "selected_horizon_model":selected,"trained_in_live_path":False}

def guard_live_training(action: str = "inference"):
    """Enforce the research/production training boundary.

    Inference is always allowed. Any explicit training action is rejected in
    production, and live training requires an explicit opt-in outside production.
    """
    if action != "train":
        return True
    if DECISION_MODE == "production":
        raise RuntimeError("Training/promotion is forbidden in production mode")
    if not ALLOW_LIVE_TRAINING and DECISION_MODE in {"paper", "shadow"}:
        raise RuntimeError("Training in live/paper/shadow mode is disabled; run a research training job explicitly")
    return True
