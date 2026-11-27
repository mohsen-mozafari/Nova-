"""AI provider router with quota, rate limiting and fail-closed external-data policy."""
from __future__ import annotations
from pathlib import Path
import json, time, threading
try:
    import fcntl
except ImportError:
    fcntl=None
from datetime import datetime, timezone
from runtime_config import AI_PROVIDER, AI_MAX_REQUESTS_PER_DAY, AI_MIN_INTERVAL_SECONDS, ALLOW_EXTERNAL_AI, AI_FAIL_OPEN, STATE_DIR
STATE=Path(STATE_DIR) / "ai_usage.json"; LOCK_PATH=STATE.with_suffix(".lock"); STATE.parent.mkdir(parents=True,exist_ok=True)
_LOCK=threading.RLock()

def _load():
    try: return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception: return {"day":"","count":0,"last":0}
def _save(x): STATE.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8")

def guard_external_call():
    from runtime_config import is_historical_mode
    if is_historical_mode():
        from ai_second_opinion import HistoricalModeViolation
        raise HistoricalModeViolation("Live Gemini/Google-Search is disabled in historical mode")
    if not ALLOW_EXTERNAL_AI:
        raise RuntimeError("External AI is disabled by policy")
    # Serialize quota reservation so concurrent workers cannot both observe the
    # same remaining quota and oversubscribe it. The lock protects in-process
    # workers; deployments with multiple processes should use a shared quota
    # service or SQLite transaction rather than this JSON file alone.
    with _LOCK:
        fh = LOCK_PATH.open("a+", encoding="utf-8")
        try:
            if fcntl is not None: fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            st=_load(); day=datetime.now(timezone.utc).date().isoformat()
            if st.get("day")!=day: st={"day":day,"count":0,"last":0.0}
            if st["count"]>=AI_MAX_REQUESTS_PER_DAY: raise RuntimeError("AI daily quota guard reached")
            now=time.time(); gap=max(0.0, now-float(st.get("last",0.0) or 0.0))
            if gap < AI_MIN_INTERVAL_SECONDS: time.sleep(AI_MIN_INTERVAL_SECONDS-gap)
            st["last"]=time.time(); st["count"]+=1; _save(st)
        finally:
            if fcntl is not None: fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()

def get_opinion(symbol,evidence=None):
    provider=AI_PROVIDER
    try:
        guard_external_call()
        if provider=="gemini":
            from ai_second_opinion import _gemini_opinion
            return _gemini_opinion(symbol,evidence or {})
        raise RuntimeError(f"Unsupported AI provider: {provider}")
    except Exception as exc:
        if not AI_FAIL_OPEN:
            raise
        return {
            "symbol": symbol, "recommendation": "HOLD", "confidence_pct": 0,
            "horizon": "UNKNOWN", "status": "unavailable",
            "fallback": "fail_open_hold", "error": str(exc),
        }
