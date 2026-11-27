"""Runtime paths and safety defaults for the trading research bot."""
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("TRADINGBOT_STATE_DIR", ROOT / "runtime_state"))
STATE_DIR.mkdir(parents=True, exist_ok=True)

JOURNAL_PATH = STATE_DIR / "trade_journal.json"
WEIGHTS_PATH = STATE_DIR / "learned_weights.json"
TRUST_PATH = STATE_DIR / "source_trust.json"
MODEL_HEALTH_PATH = STATE_DIR / "model_health.json"
MODEL_REGISTRY_DIR = STATE_DIR / "models"
PIT_DATA_DIR = Path(os.environ.get("TRADINGBOT_PIT_DATA_DIR", STATE_DIR / "pit_data"))
MODEL_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
DRIFT_PATH = STATE_DIR / "drift_report.json"
DECISION_SNAPSHOT_DIR = STATE_DIR / "decision_snapshots"
DECISION_SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)

# Research/paper-only by design. There is intentionally no live order path.
PAPER_ONLY = True

# ---------------------------------------------------------------------------
# Historical / replay mode guard (audit fix, stage-2 issue #3).
#
# When historical mode is active, any component that would reach *live* external
# intelligence (Gemini, live Google Search, live web) MUST hard-fail instead of
# silently querying present-day information. This is enforced architecturally
# (a process-wide flag + context manager), not by a README note or a single
# call-site check, so that a 2025 backtest can never see 2026 information even
# if a caller forgets to pass a flag.
#
# It can be set three ways (checked in order): the process flag toggled by the
# `historical_mode()` context manager, or the env var TRADINGBOT_HISTORICAL_MODE.
# ---------------------------------------------------------------------------
import threading as _threading

_HISTORICAL_MODE = _threading.local()


def is_historical_mode() -> bool:
    flag = getattr(_HISTORICAL_MODE, "active", None)
    if flag is not None:
        return bool(flag)
    return os.environ.get("TRADINGBOT_HISTORICAL_MODE", "0").lower() in {"1", "true", "yes"}


class historical_mode:
    """Context manager that hard-disables live external AI/search inside its body.

    Usage:
        with historical_mode():
            engine.run(snapshots)   # any live Gemini/search call now raises
    Thread-local so concurrent live analysis in other threads is unaffected.
    """

    def __init__(self, active: bool = True):
        self._active = bool(active)
        self._previous = None

    def __enter__(self):
        self._previous = getattr(_HISTORICAL_MODE, "active", None)
        _HISTORICAL_MODE.active = self._active
        return self

    def __exit__(self, exc_type, exc, tb):
        _HISTORICAL_MODE.active = self._previous
        return False

# Signal gating defaults. Tune only from out-of-sample evidence.
MIN_DATA_QUALITY = float(os.environ.get("TRADINGBOT_MIN_DATA_QUALITY", "0.70"))
MIN_CALIBRATED_PROBABILITY_EDGE = float(os.environ.get("TRADINGBOT_MIN_PROB_EDGE", "0.08"))
MIN_MODEL_OOS_SAMPLES = int(os.environ.get("TRADINGBOT_MIN_MODEL_OOS", "120"))
MIN_MODEL_EDGE_VS_BASELINE = float(os.environ.get("TRADINGBOT_MIN_MODEL_EDGE", "0.02"))
MODEL_PIT_EMBARGO_SECONDS = int(os.environ.get("TRADINGBOT_MODEL_PIT_EMBARGO_SECONDS", "0"))
MODEL_HISTORY_DIR = STATE_DIR / "model_history"
MODEL_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
MAX_MODEL_BRIER = float(os.environ.get("TRADINGBOT_MAX_MODEL_BRIER", "0.25"))
REQUIRE_CHAMPION_FOR_PRODUCTION = os.environ.get("TRADINGBOT_REQUIRE_CHAMPION", "1").lower() not in {"0", "false", "no"}
ALLOW_CURRENT_PRICE_OUTCOME_FALLBACK = os.environ.get("TRADINGBOT_ALLOW_CURRENT_PRICE_OUTCOME", "0").lower() in {"1", "true", "yes"}
MAX_FEATURE_AGE_SECONDS = int(os.environ.get("TRADINGBOT_MAX_FEATURE_AGE", "86400"))
# Asset/timeframe-aware freshness defaults. Specific adapters may override these.
FRESHNESS_MULTIPLIERS = {
    "crypto_1m": float(os.environ.get("TRADINGBOT_FRESH_CRYPTO_1M", "3")),
    "crypto_1h": float(os.environ.get("TRADINGBOT_FRESH_CRYPTO_1H", "1.5")),
    "iran_1d": float(os.environ.get("TRADINGBOT_FRESH_IRAN_1D", "2")),
    "global_1d": float(os.environ.get("TRADINGBOT_FRESH_GLOBAL_1D", "2")),
    "news": float(os.environ.get("TRADINGBOT_FRESH_NEWS_MULTIPLIER", "1")),
}
REQUIRE_FULL_DECISION_EVIDENCE = os.environ.get("TRADINGBOT_REQUIRE_FULL_DECISION_EVIDENCE", "1").lower() not in {"0","false","no"}
AI_MAX_ATTEMPTS = max(1, int(os.environ.get("TRADINGBOT_AI_MAX_ATTEMPTS", "3")))
DECISION_MODE = os.environ.get("TRADINGBOT_DECISION_MODE", "paper").strip().lower()
# Paper remains the default safety state; only explicit production mode may
# promote a champion model into a production-eligible decision path.
if DECISION_MODE not in {"research", "shadow", "paper", "production"}:
    DECISION_MODE = "paper"
AI_TOTAL_DEADLINE_SECONDS = float(os.environ.get("TRADINGBOT_AI_TOTAL_DEADLINE", "20"))
# Research integrity controls.
HISTORICAL_REQUIRE_EXPLICIT_TIMESTAMPS = os.environ.get("TRADINGBOT_REQUIRE_EXPLICIT_TIMESTAMPS", "1").lower() not in {"0","false","no"}
TEST_ISOLATION = os.environ.get("TRADINGBOT_TEST_ISOLATION", "1").lower() not in {"0","false","no"}
ALLOW_SHORT = os.environ.get("TRADINGBOT_ALLOW_SHORT", "0").lower() in {"1","true","yes"}
# V13: live inference must never train by default. Training is an explicit research job.
ALLOW_LIVE_TRAINING = os.environ.get("TRADINGBOT_ALLOW_LIVE_TRAINING", "0").lower() in {"1","true","yes"}
ALLOW_EXTERNAL_AI = os.environ.get("TRADINGBOT_ALLOW_EXTERNAL_AI", "0" if DECISION_MODE == "production" else "1").lower() in {"1","true","yes"}
AI_PROVIDER = os.environ.get("TRADINGBOT_AI_PROVIDER", "gemini").strip().lower()
# Model is configuration, not business logic. Keep a stable model pin by default
# for reproducible research; deployments may explicitly select a newer GA model.
# Gemini 3.7 Flash remains a stable GA pin while Gemini 3.8 Flash is evaluated
# separately before any production switch.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.7-flash").strip()
AI_MAX_REQUESTS_PER_DAY = int(os.environ.get("TRADINGBOT_AI_MAX_REQUESTS_PER_DAY", "100"))
AI_MIN_INTERVAL_SECONDS = float(os.environ.get("TRADINGBOT_AI_MIN_INTERVAL_SECONDS", "10"))
MODEL_TRAINING_DIR = STATE_DIR / "training_runs"
MODEL_TRAINING_DIR.mkdir(parents=True, exist_ok=True)

RESEARCH_LEDGER_PATH = STATE_DIR / "research_experiments.json"
SHADOW_LOG_DIR = STATE_DIR / "shadow"
SHADOW_LOG_DIR.mkdir(parents=True, exist_ok=True)
PIT_DATA_DIR.mkdir(parents=True, exist_ok=True)
FEATURE_MAX_SKEW_SECONDS = int(os.environ.get("TRADINGBOT_FEATURE_MAX_SKEW_SECONDS", "120"))
CROSS_MARKET_MAX_AGE_MULTIPLIER = float(os.environ.get("TRADINGBOT_CROSS_MARKET_MAX_AGE_MULTIPLIER", "1.5"))
RAW_MARKET_DATA_DIR = Path(os.environ.get("TRADINGBOT_RAW_MARKET_DATA_DIR", STATE_DIR / "raw_market_data"))
RAW_MARKET_DATA_ENABLED = os.environ.get("TRADINGBOT_RAW_MARKET_DATA", "1").lower() in {"1", "true", "yes"}
AI_FAIL_OPEN = os.environ.get("TRADINGBOT_AI_FAIL_OPEN", "0").lower() in {"1", "true", "yes"}
LEARNING_PURGE_MULTIPLIER = float(os.environ.get("TRADINGBOT_LEARNING_PURGE_MULTIPLIER", "1.0"))
DRIFT_LEVELS = {"warning": float(os.environ.get("TRADINGBOT_DRIFT_WARNING", "0.10")), "high": float(os.environ.get("TRADINGBOT_DRIFT_HIGH", "0.20")), "critical": float(os.environ.get("TRADINGBOT_DRIFT_CRITICAL", "0.35"))}
CHALLENGER_MIN_SAMPLES = int(os.environ.get("TRADINGBOT_CHALLENGER_MIN_SAMPLES", "120"))

COUNTERFACTUAL_ENABLED = os.environ.get("TRADINGBOT_COUNTERFACTUAL", "1").lower() not in {"0", "false", "no"}

# Trading-economics assumptions used when converting directional probability
# into a net-profitability estimate. These are research defaults, not exchange
# guarantees; stress-test them before any real-world use.
ROUND_TRIP_COST_BPS = float(os.environ.get("TRADINGBOT_ROUND_TRIP_COST_BPS", "35"))  # canonical runtime fallback prior; asset-specific costs live in cost_model.py
SHORT_HORIZON_DAYS = int(os.environ.get("TRADINGBOT_SHORT_HORIZON_DAYS", "2"))
MEDIUM_HORIZON_DAYS = int(os.environ.get("TRADINGBOT_MEDIUM_HORIZON_DAYS", "7"))
LONG_HORIZON_DAYS = int(os.environ.get("TRADINGBOT_LONG_HORIZON_DAYS", "30"))
MIN_SOURCE_TRUST_SAMPLES = int(os.environ.get("TRADINGBOT_MIN_SOURCE_TRUST_SAMPLES", "100"))
MIN_EXPECTED_NET_RETURN_PCT = float(os.environ.get("TRADINGBOT_MIN_EXPECTED_NET_RETURN_PCT", "0.15"))
MIN_META_TRADE_QUALITY = float(os.environ.get("TRADINGBOT_MIN_META_TRADE_QUALITY", "65"))



# ---------------------------------------------------------------------------
# Explicit configuration validation (fail-fast, fail-closed).
# ---------------------------------------------------------------------------
def validate_runtime_config(*, strict: bool = True) -> dict:
    """Validate safety-critical runtime settings and return a machine-readable report.

    This does not prove that economic assumptions are correct; it only prevents
    obviously unsafe/malformed configuration from silently reaching the decision engine.
    """
    errors=[]; warnings=[]
    numeric_bounds = {
        "MIN_DATA_QUALITY": (MIN_DATA_QUALITY, 0.0, 1.0),
        "MIN_CALIBRATED_PROBABILITY_EDGE": (MIN_CALIBRATED_PROBABILITY_EDGE, 0.0, 0.5),
        "MAX_MODEL_BRIER": (MAX_MODEL_BRIER, 0.0, 1.0),
        "MIN_EXPECTED_NET_RETURN_PCT": (MIN_EXPECTED_NET_RETURN_PCT, -100.0, 100.0),
        "CROSS_MARKET_MAX_AGE_MULTIPLIER": (CROSS_MARKET_MAX_AGE_MULTIPLIER, 0.5, 6.0),
        "LEARNING_PURGE_MULTIPLIER": (LEARNING_PURGE_MULTIPLIER, 0.5, 3.0),
        "MIN_META_TRADE_QUALITY": (MIN_META_TRADE_QUALITY, 0.0, 100.0),
        "ROUND_TRIP_COST_BPS": (ROUND_TRIP_COST_BPS, 0.0, 10000.0),
    }
    for name,(value,lo,hi) in numeric_bounds.items():
        try:
            if not (lo <= float(value) <= hi): errors.append(f"{name}_out_of_range:{value}")
        except Exception: errors.append(f"{name}_invalid:{value}")
    for name,value in {"MIN_MODEL_OOS_SAMPLES":MIN_MODEL_OOS_SAMPLES,"MIN_SOURCE_TRUST_SAMPLES":MIN_SOURCE_TRUST_SAMPLES,"MAX_FEATURE_AGE_SECONDS":MAX_FEATURE_AGE_SECONDS}.items():
        if int(value) < 1: errors.append(f"{name}_must_be_positive")
    if SHORT_HORIZON_DAYS <= 0 or MEDIUM_HORIZON_DAYS <= SHORT_HORIZON_DAYS or LONG_HORIZON_DAYS <= MEDIUM_HORIZON_DAYS:
        errors.append("horizon_order_invalid")
    if DECISION_MODE == "production" and PAPER_ONLY:
        errors.append("production_mode_conflicts_with_paper_only")
    if AI_TOTAL_DEADLINE_SECONDS <= 0:
        errors.append("AI_TOTAL_DEADLINE_SECONDS_must_be_positive")
    if not COUNTERFACTUAL_ENABLED:
        warnings.append("counterfactual_learning_disabled")
    if AI_MAX_REQUESTS_PER_DAY < 1:
        errors.append("AI_MAX_REQUESTS_PER_DAY_must_be_positive")
    if AI_MIN_INTERVAL_SECONDS < 0:
        errors.append("AI_MIN_INTERVAL_SECONDS_must_be_nonnegative")
    if FEATURE_MAX_SKEW_SECONDS < 0:
        errors.append("FEATURE_MAX_SKEW_SECONDS_must_be_nonnegative")
    if DECISION_MODE == "production" and ALLOW_LIVE_TRAINING:
        errors.append("production_mode_disallows_live_training")
    report={"ok":not errors,"errors":errors,"warnings":warnings,"decision_mode":DECISION_MODE,"paper_only":PAPER_ONLY}
    if strict and errors:
        raise ValueError("Runtime configuration is unsafe: " + "; ".join(errors))
    return report

CONFIG_VALIDATION = validate_runtime_config(strict=True)
