"""Market-session calendar helpers used to avoid treating closed markets as stale data.

This layer correctly distinguishes three market classes:

* **24/7 crypto** (Nobitex etc.) — always open.
* **Iranian markets** (Tehran Stock Exchange, AYAR/عیار gold ETF, Iranian silver
  ETF) — these trade **Saturday–Wednesday** and rest on **Thursday–Friday**, and
  the trading day must be determined in **Asia/Tehran** local time, not UTC. The
  previous implementation applied a Western Monday–Friday week on the raw UTC
  weekday, which marked Iran's real trading days (Sat/Sun) as *closed* and its
  weekend (Thu/Fri) as *open* — corrupting freshness/quality scoring for AYAR and
  silver. That is fixed here.
* **Global weekday markets** (global metals, FX, equities, "unknown") —
  Monday–Friday, unchanged from the original behavior.

Design principle preserved from the original stub: this layer **never invents a
specific holiday**. Exact holiday calendars and intraday auction/pre-open windows
must be supplied later by a real provider; here we only encode what is verifiable
from the weekly trading structure. Anything finer than day-level trading status is
returned as an explicitly *approximate* classification (see ``session_state``).
"""
from __future__ import annotations
from datetime import datetime, timezone
import math

try:
    from zoneinfo import ZoneInfo
    _TEHRAN = ZoneInfo("Asia/Tehran")
except Exception:  # pragma: no cover - tzdata unavailable; fixed-offset fallback
    from datetime import timedelta as _td, tzinfo as _tzinfo

    class _FixedTehran(_tzinfo):  # Iran abolished DST in 2022 -> fixed UTC+3:30
        def utcoffset(self, dt): return _td(hours=3, minutes=30)
        def dst(self, dt): return _td(0)
        def tzname(self, dt): return "Asia/Tehran(approx)"
    _TEHRAN = _FixedTehran()

# --- market-class recognition -------------------------------------------------
CRYPTO_MARKETS = {"nobitex", "crypto", "24x7", "24/7", "spot", "perp"}
# Tokens that unambiguously denote an Iranian venue / instrument. "commodity" is
# intentionally excluded: in this codebase it blends an Iranian fund with global
# futures scored together, so it keeps the conservative weekday default.
IRAN_MARKETS = {"tse", "tsetmc", "irfb", "iran", "tehran"}
GOLD_FUND_MARKETS = {"ayar", "ایار", "عیار", "iran_gold", "ayar_gold", "iran_gold_fund"}
SILVER_MARKETS = {"silver_ir", "iran_silver", "سیلور", "silver_nova", "ime_silver", "iran_commodity"}

# Vocabulary of session states.
SESSION_OPEN_DAY = "OPEN_DAY"          # confirmed trading day, intraday not asserted
SESSION_CLOSED_WEEKEND = "CLOSED_WEEKEND"
SESSION_CLOSED = "CLOSED"
SESSION_HOLIDAY = "HOLIDAY"
SESSION_VOCABULARY = (
    "PRE_OPEN", "OPEN", "CONTINUOUS", "AUCTION", "CLOSING",
    "POST_CLOSE", "CLOSED", "HOLIDAY", "SUSPENDED", "SPECIAL_SESSION",
)

# --- intraday session hours (Asia/Tehran local, APPROXIMATE + CONFIGURABLE) ---
# These are reasonable defaults for TSE continuous-market equities but are NOT
# authoritative: exact windows vary by instrument and have changed over time.
# Override via ``configure_iran_session_hours`` or pass a real provider. Values
# are (hour, minute) in Tehran local time.
IRAN_SESSION_HOURS = {
    "pre_open": (8, 45),
    "open": (9, 0),
    "close": (12, 30),
    "post_close_minutes": 15,
}
COMMODITY_FUND_SESSION_HOURS = {
    "pre_open": (11, 30),
    "open": (11, 45),
    "close": (18, 0),
    "post_close_minutes": 15,
}
# Backward-compatible alias; use the canonical commodity-fund schedule internally.
SILVER_SESSION_HOURS = COMMODITY_FUND_SESSION_HOURS


def configure_iran_session_hours(*, pre_open=None, open=None, close=None,
                                 post_close_minutes=None):
    """Override the approximate TSE intraday windows (Tehran local)."""
    if pre_open is not None:
        IRAN_SESSION_HOURS["pre_open"] = tuple(pre_open)
    if open is not None:
        IRAN_SESSION_HOURS["open"] = tuple(open)
    if close is not None:
        IRAN_SESSION_HOURS["close"] = tuple(close)
    if post_close_minutes is not None:
        IRAN_SESSION_HOURS["post_close_minutes"] = int(post_close_minutes)


# --- holiday provider hook (versioned 1405 calendar + optional override) ---
# A holiday provider is a callable taking a local ``date`` and returning:
#   True  -> that date is a market holiday (non-trading)
#   False -> confirmed trading (not a holiday)
#   None  -> unknown; fall back to the weekly schedule
try:
    from iran_holidays import build_provider as _build_iran_holiday_provider
    _HOLIDAY_PROVIDER = _build_iran_holiday_provider(include_regional=True)
except Exception:
    _HOLIDAY_PROVIDER = None


def set_holiday_provider(fn):
    """Register a holiday provider callable, or ``None`` to clear it.

    This layer ships with NO hardcoded holiday list because Iranian public
    holidays follow the Solar Hijri (and lunar religious) calendars and shift
    year to year; inventing a static list would be a correctness hazard. Inject
    a real feed here to get holiday-aware results.
    """
    global _HOLIDAY_PROVIDER
    _HOLIDAY_PROVIDER = fn


def configure_silver_session_hours(*, pre_open=None, open=None, close=None, post_close_minutes=None):
    """Override the configured Iranian commodity-fund session window."""
    if pre_open is not None:
        COMMODITY_FUND_SESSION_HOURS["pre_open"] = tuple(pre_open)
    if open is not None:
        COMMODITY_FUND_SESSION_HOURS["open"] = tuple(open)
    if close is not None:
        COMMODITY_FUND_SESSION_HOURS["close"] = tuple(close)
    if post_close_minutes is not None:
        COMMODITY_FUND_SESSION_HOURS["post_close_minutes"] = int(post_close_minutes)


def _holiday_status(local_dt):
    if _HOLIDAY_PROVIDER is None:
        return None
    try:
        value = _HOLIDAY_PROVIDER(local_dt.date())
        if value is True or value is False or value is None:
            return value
        raise ValueError(f"holiday provider returned non-boolean: {value!r}")
    except Exception:
        # Unknown must remain unknown; never silently promote provider failure to OPEN.
        return None


def _minutes(hm):
    return hm[0] * 60 + hm[1]


def _iran_intraday_session(local_dt):
    """Classify the intraday TSE session from configurable Tehran-local hours."""
    now_m = local_dt.hour * 60 + local_dt.minute
    pre = _minutes(IRAN_SESSION_HOURS["pre_open"])
    opn = _minutes(IRAN_SESSION_HOURS["open"])
    cls = _minutes(IRAN_SESSION_HOURS["close"])
    post = cls + int(IRAN_SESSION_HOURS["post_close_minutes"])
    if now_m < pre:
        return "PRE_OPEN_WAIT", False
    if now_m < opn:
        return "PRE_OPEN", False          # opening auction; execution typically disabled
    if now_m < cls:
        return "CONTINUOUS", True
    if now_m < post:
        return "POST_CLOSE", False
    return "CLOSED", False



def _commodity_intraday_session(local_dt):
    now_m = local_dt.hour * 60 + local_dt.minute
    pre = _minutes(SILVER_SESSION_HOURS["pre_open"])
    opn = _minutes(SILVER_SESSION_HOURS["open"])
    cls = _minutes(SILVER_SESSION_HOURS["close"])
    post = cls + int(SILVER_SESSION_HOURS["post_close_minutes"])
    if now_m < pre: return "PRE_OPEN_WAIT", False
    if now_m < opn: return "PRE_OPEN", False
    if now_m < cls: return "CONTINUOUS", True
    if now_m < post: return "POST_CLOSE", False
    return "CLOSED", False

def _to_dt(ts) -> datetime:
    if isinstance(ts, datetime):
        return ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
    t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return t if t.tzinfo is not None else t.replace(tzinfo=timezone.utc)


def market_class(market: str) -> str:
    m = str(market).strip().lower()
    if m in CRYPTO_MARKETS:
        return "crypto"
    if m in GOLD_FUND_MARKETS:
        return "iran_gold_fund"
    if m in SILVER_MARKETS:
        return "iran_silver"
    if m in IRAN_MARKETS:
        return "iran"
    return "weekday"


def is_weekday(ts) -> bool:
    """Monday–Friday in UTC. Retained for backward compatibility (global markets)."""
    return _to_dt(ts).weekday() < 5


def _is_iran_trading_day(ts) -> bool:
    """Saturday–Wednesday in Asia/Tehran local time (weekend = Thu/Fri)."""
    local = _to_dt(ts).astimezone(_TEHRAN)
    # Python weekday(): Mon=0..Sun=6. Iranian weekend is Thu(3) and Fri(4).
    return local.weekday() not in (3, 4)


def market_is_open(market: str, ts=None) -> bool:
    """Day-level trading status. Correct for crypto (always), Iran (Sat–Wed,
    Tehran-local) and global weekday markets (Mon–Fri)."""
    ts = ts or datetime.now(timezone.utc)
    cls = market_class(market)
    if cls == "crypto":
        return True
    if cls in {"iran", "iran_gold_fund", "iran_silver"}:
        if not _is_iran_trading_day(ts):
            return False
        local = _to_dt(ts).astimezone(_TEHRAN)
        if _holiday_status(local) is True:
            return False
        return True
    return is_weekday(ts)




def market_open_status(market: str, ts=None) -> str:
    """Return OPEN, CLOSED, or UNKNOWN for day-level market status.

    Unlike the legacy ``market_is_open`` boolean, UNKNOWN is preserved when the
    configured holiday provider is unavailable. Decision/execution layers should
    fail closed on UNKNOWN rather than treating it as an open day.
    """
    ts = ts or datetime.now(timezone.utc)
    cls = market_class(market)
    if cls == "crypto":
        return "OPEN"
    if cls in {"iran", "iran_gold_fund", "iran_silver"}:
        if not _is_iran_trading_day(ts):
            return "CLOSED"
        local = _to_dt(ts).astimezone(_TEHRAN)
        holiday = _holiday_status(local)
        if holiday is None:
            return "UNKNOWN"
        return "CLOSED" if holiday else "OPEN"
    return "OPEN" if is_weekday(ts) else "CLOSED"

def freshness_limit_hours(market: str, default_hours: float = 24.0) -> float:
    """Return a conservative market-specific maximum quote age.

    Crypto trades continuously and must be checked tightly. Iranian exchange
    funds can remain without a new official trade during the documented
    Thursday/Friday closure, so their quote window is 72 hours. Other markets
    keep the caller's explicit default.
    """
    default = float(default_hours)
    if not math.isfinite(default) or default <= 0:
        raise ValueError("default_hours must be a finite positive number")
    cls = market_class(market)
    if cls == "crypto":
        return min(default, 6.0)
    if cls in {"iran", "iran_gold_fund", "iran_silver"}:
        return max(default, 72.0)
    return default


def instrument_freshness_limit_hours(instrument_or_market: str, default_hours: float = 24.0) -> float:
    """Resolve canonical NOVA instrument aliases before applying freshness policy."""
    market = str(instrument_or_market or "").strip()
    if not market:
        raise ValueError("instrument_or_market must not be empty")
    try:
        from instrument_registry import resolve
        market = resolve(market).market
    except (ImportError, KeyError, TypeError, ValueError):
        # A market-class name (e.g. 'iran_gold_fund') is already a valid input.
        pass
    return freshness_limit_hours(market, default_hours=default_hours)


def session_state(market: str, ts=None) -> dict:
    """Structured, honest session description.

    Returns day-level trading status with full provenance. Intraday session
    classification (PRE_OPEN/AUCTION/CONTINUOUS/CLOSING...) is *not* asserted
    because it requires a per-venue intraday schedule + holiday feed that this
    layer deliberately does not fabricate; ``session`` is day-level only and
    ``reason`` records how the status was derived.
    """
    ts = ts or datetime.now(timezone.utc)
    dt = _to_dt(ts)
    cls = market_class(market)
    if cls == "crypto":
        return {
            "market": market, "class": "crypto_24x7", "timezone": "UTC",
            "local_time": dt.astimezone(timezone.utc).isoformat(),
            "local_weekday": dt.astimezone(timezone.utc).strftime("%A"),
            "is_trading_day": True, "is_open": True,
            "session": SESSION_OPEN_DAY, "reason": "24x7",
            "intraday_asserted": False,
        }
    if cls in {"iran_gold_fund", "iran_silver"}:
        local = dt.astimezone(_TEHRAN)
        weekday_trading = local.weekday() not in (3, 4)
        holiday = _holiday_status(local)
        if not weekday_trading:
            return {"market": market, "class": "iran_silver", "timezone": "Asia/Tehran",
                    "local_time": local.isoformat(), "local_weekday": local.strftime("%A"),
                    "is_trading_day": False, "is_open": False, "session": SESSION_CLOSED_WEEKEND,
                    "reason": "iran_weekend_thu_fri", "intraday_asserted": False,
                    "holiday": bool(holiday) if holiday is not None else None}
        if holiday is True:
            return {"market": market, "class": "iran_silver", "timezone": "Asia/Tehran",
                    "local_time": local.isoformat(), "local_weekday": local.strftime("%A"),
                    "is_trading_day": False, "is_open": False, "session": SESSION_HOLIDAY,
                    "reason": "holiday_provider", "intraday_asserted": False, "holiday": True}
        session, is_open_now = _commodity_intraday_session(local)
        return {"market": market, "class": cls, "timezone": "Asia/Tehran",
                "local_time": local.isoformat(), "local_weekday": local.strftime("%A"),
                "is_trading_day": True, "is_open": is_open_now, "session": session,
                "reason": "intraday_hours_configured", "intraday_asserted": True,
                "intraday_hours_local": {"pre_open": COMMODITY_FUND_SESSION_HOURS["pre_open"],
                                         "open": COMMODITY_FUND_SESSION_HOURS["open"],
                                         "close": COMMODITY_FUND_SESSION_HOURS["close"]},
                "hours_are_approximate": True,
                "holiday": None if holiday is None else bool(holiday)}
    if cls == "iran":
        local = dt.astimezone(_TEHRAN)
        weekday_trading = local.weekday() not in (3, 4)
        holiday = _holiday_status(local)
        if not weekday_trading:
            return {
                "market": market, "class": "iran", "timezone": "Asia/Tehran",
                "local_time": local.isoformat(), "local_weekday": local.strftime("%A"),
                "is_trading_day": False, "is_open": False,
                "session": SESSION_CLOSED_WEEKEND, "reason": "iran_weekend_thu_fri",
                "intraday_asserted": False, "holiday": bool(holiday) if holiday is not None else None,
            }
        if holiday is True:
            return {
                "market": market, "class": "iran", "timezone": "Asia/Tehran",
                "local_time": local.isoformat(), "local_weekday": local.strftime("%A"),
                "is_trading_day": False, "is_open": False,
                "session": SESSION_HOLIDAY, "reason": "holiday_provider",
                "intraday_asserted": False, "holiday": True,
            }
        # Weekly trading day (and not a provider-flagged holiday): assert the
        # intraday session from configurable Tehran-local hours.
        session, is_open_now = _iran_intraday_session(local)
        return {
            "market": market, "class": "iran", "timezone": "Asia/Tehran",
            "local_time": local.isoformat(), "local_weekday": local.strftime("%A"),
            "is_trading_day": True, "is_open": is_open_now,
            "session": session,
            "reason": "intraday_hours_approx" + ("" if holiday is None else "_no_holiday"),
            "intraday_asserted": True,
            "intraday_hours_local": {
                "pre_open": IRAN_SESSION_HOURS["pre_open"], "open": IRAN_SESSION_HOURS["open"],
                "close": IRAN_SESSION_HOURS["close"],
            },
            "hours_are_approximate": True,
            "holiday": None if holiday is None else bool(holiday),
        }
    trading = dt.weekday() < 5
    return {
        "market": market, "class": "weekday", "timezone": "UTC",
        "local_time": dt.astimezone(timezone.utc).isoformat(),
        "local_weekday": dt.astimezone(timezone.utc).strftime("%A"),
        "is_trading_day": trading, "is_open": trading,
        "session": SESSION_OPEN_DAY if trading else SESSION_CLOSED_WEEKEND,
        "reason": "trading_day" if trading else "weekend_sat_sun",
        "intraday_asserted": False,
    }
