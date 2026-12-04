"""Android adapter for the unchanged NOVA Python services.

This module intentionally imports NOVA modules only after initialize() has set
all Android-private storage paths and secrets. It exposes JSON strings to Kotlin.
"""
from __future__ import annotations
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_INITIALIZED = False


def _clean(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if hasattr(value, "item"):
        try:
            return _clean(value.item())
        except Exception:
            pass
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def _dump(value: Any) -> str:
    return json.dumps(_clean(value), ensure_ascii=False, default=str, allow_nan=False)


def _error(exc: Exception) -> str:
    return _dump({"ok": False, "error": f"{type(exc).__name__}: {exc}"})


def _install_android_ml_compat() -> None:
    """Register the bundled NumPy estimator subset under sklearn import paths.

    Some older NOVA modules and persisted model helpers still import sklearn
    namespaces directly. Chaquopy does not ship scikit-learn for this target;
    route the supported estimator API to android_ml_compat before any NOVA
    module is imported so the Android app never tries to load a desktop wheel.
    """
    if os.environ.get("NOVA_USE_NUMPY_ML", "0").strip().lower() not in {"1", "true", "yes"}:
        return

    import sys
    import types
    from android_ml_compat import (
        LogisticRegression,
        Pipeline,
        StandardScaler,
        CalibratedClassifierCV,
        FrozenEstimator,
        accuracy_score,
        brier_score_loss,
        log_loss,
        roc_auc_score,
    )

    root = types.ModuleType("sklearn")
    root.__path__ = []
    root.__version__ = "android-numpy-compat"

    def register(name: str, values: dict[str, Any]):
        module = types.ModuleType(name)
        module.__package__ = name.rpartition(".")[0]
        module.__dict__.update(values)
        module.__path__ = []
        sys.modules[name] = module
        return module

    linear_model = register("sklearn.linear_model", {"LogisticRegression": LogisticRegression})
    # joblib artifacts persist the implementation module path, not just the
    # public import path. Register both public and private sklearn modules used
    # by the actual estimator classes so old champion artifacts can be loaded.
    register("sklearn.linear_model._logistic", {"LogisticRegression": LogisticRegression})
    pipeline = register("sklearn.pipeline", {"Pipeline": Pipeline})
    preprocessing = register("sklearn.preprocessing", {"StandardScaler": StandardScaler})
    register("sklearn.preprocessing._data", {"StandardScaler": StandardScaler})
    calibration = register(
        "sklearn.calibration",
        {
            "CalibratedClassifierCV": CalibratedClassifierCV,
            "FrozenEstimator": FrozenEstimator,
        },
    )
    frozen = register("sklearn.frozen", {"FrozenEstimator": FrozenEstimator})
    register("sklearn.frozen._frozen", {"FrozenEstimator": FrozenEstimator})
    metrics = register(
        "sklearn.metrics",
        {
            "accuracy_score": accuracy_score,
            "brier_score_loss": brier_score_loss,
            "log_loss": log_loss,
            "roc_auc_score": roc_auc_score,
        },
    )
    register("sklearn.metrics._classification", {
        "accuracy_score": accuracy_score,
        "brier_score_loss": brier_score_loss,
        "log_loss": log_loss,
    })
    register("sklearn.metrics._ranking", {"roc_auc_score": roc_auc_score})
    root.linear_model = linear_model
    root.pipeline = pipeline
    root.preprocessing = preprocessing
    root.calibration = calibration
    root.frozen = frozen
    root.metrics = metrics
    sys.modules["sklearn"] = root


def initialize(state_dir: str, gemini_api_key: str = "", newsapi_key: str = "", mobile_runtime: bool = False, xai_api_key: str = "", cloudflare_token: str = "", cloudflare_account_id: str = "", openrouter_api_key: str = "", firecrawl_api_key: str = "", cloudflare_gateway_id: str = "default") -> str:
    """Configure the app-private state location before importing NOVA modules."""
    global _INITIALIZED
    path = Path(state_dir).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    os.environ["TRADINGBOT_STATE_DIR"] = str(path)
    # Android uses the bundled NumPy-only estimators because Chaquopy does not provide all sklearn/SciPy wheels for this target.
    os.environ["NOVA_USE_NUMPY_ML"] = "1"
    _install_android_ml_compat()
    os.environ["TRADINGBOT_PIT_DATA_DIR"] = str(path / "pit_data")
    os.environ["TRADINGBOT_RAW_MARKET_DATA_DIR"] = str(path / "raw_market_data")
    os.environ["TRADINGBOT_DECISION_MODE"] = "paper"
    os.environ["TRADINGBOT_ALLOW_LIVE_TRAINING"] = "0"
    os.environ["TRADINGBOT_ALLOW_EXTERNAL_AI"] = "1"
    if mobile_runtime:
        os.environ["NOVA_GEMINI_TRANSPORT"] = "rest"
    else:
        os.environ.pop("NOVA_GEMINI_TRANSPORT", None)
    selected_gemini_model = (os.environ.get("GEMINI_MODEL") or os.environ.get("TRADINGBOT_GEMINI_MODEL") or "gemini-3.8-flash").strip()
    os.environ["GEMINI_MODEL"] = selected_gemini_model
    os.environ["TRADINGBOT_GEMINI_MODEL"] = selected_gemini_model
    os.environ["GEMINI_API_KEY"] = (gemini_api_key or "").strip()
    # Legacy NewsAPI setting is retained for compatibility; built-in RSS needs no key.
    os.environ["NEWSAPI_KEY"] = (newsapi_key or "").strip()
    os.environ["XAI_API_KEY"] = (xai_api_key or "").strip()
    os.environ["CLOUDFLARE_API_TOKEN"] = (cloudflare_token or "").strip()
    os.environ["CLOUDFLARE_ACCOUNT_ID"] = (cloudflare_account_id or "").strip()
    os.environ["CLOUDFLARE_GATEWAY_ID"] = (cloudflare_gateway_id or "default").strip() or "default"
    os.environ["OPENROUTER_API_KEY"] = (openrouter_api_key or "").strip()
    os.environ["FIRECRAWL_API_KEY"] = (firecrawl_api_key or "").strip()
    # Load runtime config only after the environment is fixed.
    import runtime_config as cfg
    cfg.DECISION_MODE = "paper"
    cfg.ALLOW_LIVE_TRAINING = False
    cfg.PAPER_ONLY = True
    for folder in (cfg.STATE_DIR, cfg.PIT_DATA_DIR, cfg.MODEL_REGISTRY_DIR,
                   cfg.DECISION_SNAPSHOT_DIR, cfg.MODEL_HISTORY_DIR,
                   cfg.MODEL_TRAINING_DIR, cfg.SHADOW_LOG_DIR, cfg.RAW_MARKET_DATA_DIR):
        Path(folder).mkdir(parents=True, exist_ok=True)
    _INITIALIZED = True
    return _dump({
        "ok": True,
        "state_dir": str(cfg.STATE_DIR),
        "mode": cfg.DECISION_MODE,
        "paper_only": True,
        "read_only": True,
        "market_data_mode": "LIVE_PROVIDER_DATA",
        "synthetic_default": False,
        "order_execution_enabled": False,
    })


def _services():
    if not _INITIALIZED:
        raise RuntimeError("NOVA Android هنوز initialize نشده است.")
    import nova_services
    return nova_services




def _record_activity(event: str, status: str = "success", **details: Any) -> None:
    """Append a bounded, private, auditable activity event for the Android report screen."""
    try:
        from runtime_config import STATE_DIR
        path = Path(STATE_DIR) / "activity_log.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        safe = _clean(details)
        record = {
            "at": datetime.now(timezone.utc).isoformat(),
            "event": str(event),
            "status": str(status),
            **(safe if isinstance(safe, dict) else {"detail": str(safe)[:500]}),
        }
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        if path.stat().st_size > 1_000_000:
            lines = path.read_text(encoding="utf-8").splitlines()[-500:]
            path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    except Exception:
        # The diagnostic log must never break a provider request or analysis.
        pass


def activity_log_json(limit: int = 60) -> str:
    try:
        from runtime_config import STATE_DIR
        root = Path(STATE_DIR)
        log_path = root / "activity_log.jsonl"
        events = []
        if log_path.is_file():
            for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, min(200, int(limit))):]:
                try:
                    item = json.loads(line)
                    if isinstance(item, dict):
                        events.append(item)
                except Exception:
                    continue
        try:
            background_state = json.loads((root / "background_state.json").read_text(encoding="utf-8"))
        except Exception:
            background_state = {}
        try:
            from analysis_history import load_analysis_history
            analysis_runs = load_analysis_history(root, limit=max(10, min(100, int(limit))))
        except Exception:
            analysis_runs = []
        previous_observations = []
        try:
            journal_path = root / "trade_journal.json"
            if journal_path.is_file():
                journal_rows = json.loads(journal_path.read_text(encoding="utf-8"))
                if isinstance(journal_rows, list):
                    for row in journal_rows[-max(20, min(100, int(limit))):]:
                        if not isinstance(row, dict):
                            continue
                        decision = row.get("decision") if isinstance(row.get("decision"), dict) else {}
                        signal = row.get("research_signal") if isinstance(row.get("research_signal"), dict) else {}
                        previous_observations.append({
                            "id": row.get("id"), "date": row.get("date"), "symbol": row.get("symbol"),
                            "prediction_kind": row.get("prediction_kind", "trade_candidate"),
                            "price_at_analysis": row.get("price_at_analysis"),
                            "recommendation": row.get("recommendation"), "research_signal": _clean(signal),
                            "decision": _clean({k: decision.get(k) for k in ("label", "risk_gate", "action_type")}),
                            "outcome_return_pct": row.get("outcome_return_pct"), "outcome_source": row.get("outcome_source"),
                        })
        except Exception:
            previous_observations = []
        market_sessions = {}
        try:
            from market_calendar import session_state
            market_sessions = {
                "crypto_btc_eth": session_state("nobitex"),
                "iran_gold_fund": session_state("ayar"),
                "iran_silver_fund": session_state("iran_commodity"),
            }
        except Exception as exc:
            market_sessions = {"status": "unavailable", "error": f"{type(exc).__name__}: {exc}"[:180]}
        return _dump({"ok": True, "result": {
            "events": events,
            "analysis_runs": analysis_runs,
            "previous_observations": previous_observations,
            "background_state": background_state,
            "market_sessions": market_sessions,
            "note": "ساعت‌های صندوق‌های ایرانی تقریبی و تابع تقویم بازار هستند؛ اجرای پس‌زمینه تابع محدودیت‌های Android WorkManager، شبکه و باتری است."
        }})
    except Exception as exc:
        return _error(exc)


def status_json() -> str:
    try:
        return _dump(_services().get_app_status())
    except Exception as exc:
        return _error(exc)


def strategies_json() -> str:
    try:
        from strategy import STRATEGIES
        return _dump({"ok": True, "strategies": list(STRATEGIES.keys())})
    except Exception as exc:
        return _error(exc)


def analysis_json(synthetic: bool, use_news: bool, use_ai: bool,
                  use_orderbook: bool, record_to_journal: bool) -> str:
    try:
        result = _services().run_watchlist_analysis(
            synthetic=bool(synthetic), use_news=bool(use_news), use_ai=bool(use_ai),
            use_orderbook=bool(use_orderbook), record_to_journal=bool(record_to_journal))
        archive = {"saved": False, "error": ""}
        try:
            from runtime_config import STATE_DIR
            from analysis_history import append_analysis_record
            archive = append_analysis_record(result, STATE_DIR)
        except Exception as archive_error:
            archive = {"saved": False, "error": f"{type(archive_error).__name__}: {archive_error}"[:300]}
            _record_activity("ذخیرهٔ تاریخچهٔ تحلیل", "failed", error=archive["error"])
        result["history_archive"] = archive
        _record_activity(
            "تحلیل چهار دارایی", "success" if archive.get("saved") else "partial",
            asset_count=result.get("asset_count", 0),
            complete_watchlist=result.get("complete_watchlist", False),
            generated_at=result.get("generated_at", ""),
            history_saved=bool(archive.get("saved")),
            history_run_id=archive.get("run_id", ""),
            mode="synthetic" if synthetic else "live_provider_data",
        )
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        _record_activity("تحلیل چهار دارایی", "failed", error=f"{type(exc).__name__}: {exc}"[:400])
        return _error(exc)


def backtest_json(symbol: str, strategy_name: str, starting_balance: float,
                  risk_pct: float, synthetic: bool) -> str:
    try:
        result = _services().run_backtest_job(
            symbol=str(symbol), strategy_name=str(strategy_name),
            starting_balance=float(starting_balance), risk_pct=float(risk_pct),
            synthetic=bool(synthetic))
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        return _error(exc)


def paper_json() -> str:
    try:
        from runtime_config import STATE_DIR
        root = Path(STATE_DIR)
        def read(path: Path):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                return {"read_error": f"{type(exc).__name__}: {exc}"}
        portfolio = read(root / "portfolio_state.json") if (root / "portfolio_state.json").exists() else None
        files = []
        for path in sorted(root.glob("paper_state_*.json")):
            if path.name.endswith(".breaker.json"):
                continue
            files.append({"name": path.name, "state": read(path)})
        return _dump({"ok": True, "portfolio": portfolio, "symbols": files,
                      "read_only": True, "state_dir": str(root)})
    except Exception as exc:
        return _error(exc)


def journal_json() -> str:
    try:
        svc = _services()
        entries, error = svc.load_journal_entries()
        try:
            import trade_journal
            summary = trade_journal.journal_summary()
        except Exception as exc:
            summary = {"error": f"{type(exc).__name__}: {exc}"}
        return _dump({"ok": True, "entries": entries, "error": error, "summary": summary})
    except Exception as exc:
        return _error(exc)


def manual_outcome_json(entry_id: str, outcome_type: str, value: float, feedback: str = "") -> str:
    try:
        svc = _services()
        if outcome_type == "price":
            svc.record_manual_outcome(str(entry_id), outcome_price=float(value), feedback=feedback or None)
        elif outcome_type == "return":
            svc.record_manual_outcome(str(entry_id), outcome_return_pct=float(value), feedback=feedback or None)
        else:
            raise ValueError("نوع نتیجه نامعتبر است.")
        return _dump({"ok": True, "saved": True})
    except Exception as exc:
        return _error(exc)


def learning_json(update_outcomes: bool, min_samples: int) -> str:
    try:
        result = _services().run_learning_job(
            update_outcomes=bool(update_outcomes), min_samples=int(min_samples))
        _record_activity("ارزیابی پیش‌بینی‌های قبلی", "success",
                         min_samples=int(min_samples), update_outcomes=bool(update_outcomes))
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        _record_activity("ارزیابی پیش‌بینی‌های قبلی", "failed",
                         error=f"{type(exc).__name__}: {exc}"[:400])
        return _error(exc)


def models_json() -> str:
    try:
        return _dump({"ok": True, "models": _services().list_champion_models()})
    except Exception as exc:
        return _error(exc)


def health_json(include_gemini: bool, timeout: float) -> str:
    try:
        result = _services().run_readonly_health_check(
            include_gemini=bool(include_gemini), timeout=float(timeout))
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        return _error(exc)



def provider_status_json() -> str:
    try:
        from ai_router import provider_status
        status = provider_status()
        status["firecrawl_configured"] = bool(os.environ.get("FIRECRAWL_API_KEY", "").strip())
        from news_analyzer import IRAN_NEWS_PUBLISHERS, IRAN_MARKET_PUBLISHERS, FOREIGN_NEWS_PUBLISHERS
        status["news_sources"] = (
            [{"name": name, "region": "ایران", "key_required": False}
             for name in [*IRAN_NEWS_PUBLISHERS, *IRAN_MARKET_PUBLISHERS]]
            + [{"name": name, "region": "جهانی", "key_required": False}
               for name in FOREIGN_NEWS_PUBLISHERS]
        )
        return _dump({"ok": True, "result": status})
    except Exception as exc:
        return _error(exc)


def news_json(asset: str = "all", limit: int = 40, include_firecrawl: bool = True) -> str:
    try:
        from mobile_research import news_snapshot
        result = news_snapshot(str(asset), int(limit), include_firecrawl=bool(include_firecrawl))
        _record_activity(
            "دریافت خبرهای بازار", "success",
            asset=str(asset), count=result.get("count", 0),
            firecrawl_count=result.get("firecrawl_count", 0),
            source_status=result.get("source_status", []),
            query=result.get("firecrawl_query", ""),
        )
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        _record_activity("دریافت خبرهای بازار", "failed", asset=str(asset),
                         error=f"{type(exc).__name__}: {exc}"[:400])
        return _error(exc)


def web_search_json(query: str, limit: int = 6) -> str:
    try:
        from mobile_research import firecrawl_search
        result = firecrawl_search(str(query), int(limit))
        _record_activity("جست‌وجوی وب با Firecrawl", "success",
                         query=str(query), count=result.get("count", 0),
                         provider=result.get("provider", "Firecrawl"))
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        _record_activity("جست‌وجوی وب با Firecrawl", "failed", query=str(query),
                         error=f"{type(exc).__name__}: {exc}"[:400])
        return _error(exc)


def web_scrape_json(url: str) -> str:
    try:
        from mobile_research import firecrawl_scrape
        return _dump({"ok": True, "result": firecrawl_scrape(str(url))})
    except Exception as exc:
        return _error(exc)


def market_sources_json() -> str:
    """Read-only live quotes from public Nobitex and TSETMC endpoints."""
    try:
        from mobile_research import market_sources_snapshot
        result = market_sources_snapshot()
        from market_calendar import session_state
        market_sessions = {}
        for key, market in (
            ("gold_fund", "عیار"),
            ("silver_fund", "سیلور"),
            ("crypto", "nobitex"),
        ):
            try:
                market_sessions[key] = session_state(market)
            except Exception as session_error:
                market_sessions[key] = {
                    "market": market, "is_open": None, "session": "UNKNOWN",
                    "reason": "calendar_error",
                    "error": f"{type(session_error).__name__}: {session_error}"[:180],
                }
        result["market_sessions"] = market_sessions
        result["market_sessions_as_of"] = datetime.now(timezone.utc).isoformat()
        _record_activity("به‌روزرسانی قیمت‌ها", "success",
                         quote_count=len(result.get("quotes", [])),
                         providers=result.get("providers", []),
                         market_sessions=market_sessions,
                         generated_at=result.get("generated_at", ""))
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        _record_activity("به‌روزرسانی قیمت‌ها", "failed",
                         error=f"{type(exc).__name__}: {exc}"[:400])
        return _error(exc)


def app_update_json() -> str:
    try:
        from mobile_research import latest_app_release
        result = latest_app_release()
        return _dump({"ok": True, "result": result})
    except Exception as exc:
        return _dump({
            "ok": True,
            "result": {
                "available": False,
                "update_available": False,
                "check_status": "failed",
                "error_message": f"{type(exc).__name__}: {exc}"[:320],
                "message": "بررسی نسخه ناموفق بود؛ اتصال شبکه را بررسی کن و دوباره تلاش کن.",
            },
        })
