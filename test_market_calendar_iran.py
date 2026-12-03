"""Regression tests for the Iran-aware market calendar.

Verifies the fix for the calendar treating the Tehran Stock Exchange with a
Western Monday–Friday week on the raw UTC weekday. TSE trades Saturday–Wednesday
in Asia/Tehran local time; Thursday and Friday are the weekend.
"""
from datetime import datetime, timezone
import market_calendar as mc


def _utc(y, m, d, hh=12, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


# 2026-08-15 is a Saturday, 08-16 Sunday, ... 08-19 Wednesday (trading in Iran);
# 08-20 Thursday and 08-21 Friday are the Iranian weekend.
def test_iran_saturday_is_trading_day():
    assert mc.market_is_open("tse", _utc(2026, 8, 15)) is True   # Saturday
    assert mc.market_is_open("عیار", _utc(2026, 8, 16)) is True  # Sunday
    assert mc.market_is_open("tse", _utc(2026, 8, 19)) is True   # Wednesday


def test_iran_thursday_friday_are_weekend():
    assert mc.market_is_open("tse", _utc(2026, 8, 20)) is False  # Thursday
    assert mc.market_is_open("tse", _utc(2026, 8, 21)) is False  # Friday


def test_iran_uses_tehran_local_day_boundary():
    # 2026-08-14 22:00 UTC is Friday in UTC but Saturday ~01:30 in Tehran (UTC+3:30),
    # which is a real TSE trading day. UTC-weekday logic would get this wrong.
    ts = datetime(2026, 8, 14, 22, 0, tzinfo=timezone.utc)
    assert ts.strftime("%A") == "Friday"
    assert mc.market_is_open("tse", ts) is True
    # Conversely 2026-08-15 22:00 UTC is Saturday UTC but Sunday in Tehran (still trading).
    ts2 = datetime(2026, 8, 15, 22, 0, tzinfo=timezone.utc)
    assert ts2.strftime("%A") == "Saturday"
    assert mc.market_is_open("tse", ts2) is True
    # And a genuine Iranian weekend crossing: 2026-08-19 22:00 UTC (Wed UTC) is
    # Thursday ~01:30 Tehran -> weekend/closed.
    ts3 = datetime(2026, 8, 19, 22, 0, tzinfo=timezone.utc)
    assert ts3.strftime("%A") == "Wednesday"
    assert mc.market_is_open("tse", ts3) is False


def test_crypto_always_open():
    for d in range(15, 22):
        assert mc.market_is_open("nobitex", _utc(2026, 8, d)) is True
        assert mc.market_is_open("crypto", _utc(2026, 8, d)) is True


def test_global_weekday_market_unchanged():
    # Saturday/Sunday closed, Monday–Friday open for global weekday markets.
    assert mc.market_is_open("commodity", _utc(2026, 8, 15)) is False  # Sat
    assert mc.market_is_open("unknown", _utc(2026, 8, 16)) is False    # Sun
    assert mc.market_is_open("commodity", _utc(2026, 8, 17)) is True   # Mon
    assert mc.market_is_open("us_equity", _utc(2026, 8, 21)) is True   # Fri


def test_freshness_limit_tighter_for_crypto():
    assert mc.freshness_limit_hours("nobitex", 72.0) == 6.0
    assert mc.freshness_limit_hours("tse", 72.0) == 72.0
    assert mc.freshness_limit_hours("commodity", 48.0) == 48.0


def test_session_state_provenance_is_honest():
    st = mc.session_state("tse", _utc(2026, 8, 20))  # Thursday -> weekend
    assert st["class"] == "iran"
    assert st["timezone"] == "Asia/Tehran"
    assert st["is_trading_day"] is False
    assert st["intraday_asserted"] is False  # we never fabricate intraday windows
    assert st["reason"] == "iran_weekend_thu_fri"

    st2 = mc.session_state("nobitex", _utc(2026, 8, 20))
    assert st2["is_open"] is True and st2["reason"] == "24x7"


def test_string_timestamp_accepted():
    assert mc.market_is_open("tse", "2026-08-15T12:00:00Z") is True   # Saturday
    assert mc.market_is_open("tse", "2026-08-20T12:00:00Z") is False  # Thursday


# --- intraday session + holiday provider (issues 4 & 5) -----------------------
from datetime import timedelta, date


def _utc_for_tehran(y, m, d, hh, mm):
    """UTC instant corresponding to a given Tehran-local wall-clock time (+3:30)."""
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc) - timedelta(hours=3, minutes=30)


def test_iran_intraday_sessions_are_asserted():
    sat = lambda hh, mm: _utc_for_tehran(2026, 8, 15, hh, mm)  # Saturday, a trading day
    assert mc.session_state("tse", sat(8, 30))["session"] == "PRE_OPEN_WAIT"
    assert mc.session_state("tse", sat(8, 50))["session"] == "PRE_OPEN"
    cont = mc.session_state("tse", sat(10, 0))
    assert cont["session"] == "CONTINUOUS" and cont["is_open"] is True
    assert cont["intraday_asserted"] is True and cont["hours_are_approximate"] is True
    assert mc.session_state("tse", sat(12, 40))["session"] == "POST_CLOSE"
    assert mc.session_state("tse", sat(14, 0))["session"] == "CLOSED"


def test_configure_iran_session_hours(monkeypatch):
    original = dict(mc.IRAN_SESSION_HOURS)
    try:
        mc.configure_iran_session_hours(open=(10, 0), close=(13, 0))
        # 09:30 Tehran now falls before the (new) open -> not continuous
        st = mc.session_state("tse", _utc_for_tehran(2026, 8, 15, 9, 30))
        assert st["session"] in ("PRE_OPEN", "PRE_OPEN_WAIT")
        st2 = mc.session_state("tse", _utc_for_tehran(2026, 8, 15, 11, 0))
        assert st2["session"] == "CONTINUOUS"
    finally:
        mc.IRAN_SESSION_HOURS.clear()
        mc.IRAN_SESSION_HOURS.update(original)


def test_holiday_provider_injection_and_isolation():
    assert callable(mc._HOLIDAY_PROVIDER)  # built-in versioned 1405 holiday provider
    try:
        mc.set_holiday_provider(lambda d: d == date(2026, 8, 15))  # mark that Saturday
        assert mc.market_is_open("tse", _utc_for_tehran(2026, 8, 15, 10, 0)) is False
        st = mc.session_state("tse", _utc_for_tehran(2026, 8, 15, 10, 0))
        assert st["session"] == "HOLIDAY" and st["holiday"] is True
        # A different, non-flagged trading day is unaffected.
        assert mc.market_is_open("tse", _utc_for_tehran(2026, 8, 16, 10, 0)) is True
    finally:
        mc.set_holiday_provider(None)
    assert mc._HOLIDAY_PROVIDER is None  # cleaned up -> no leak into other tests


def test_silver_commodity_has_separate_venue_hours():
    assert mc.market_class("سیلور") == "iran_silver"
    st = mc.session_state("سیلور", _utc_for_tehran(2026, 8, 18, 12, 0))
    assert st["class"] == "iran_silver"
    assert st["session"] == "CONTINUOUS"
    assert st["is_open"] is True
    assert st["intraday_hours_local"]["open"] == (11, 45)
    assert st["intraday_hours_local"]["close"] == (18, 0)

def test_market_specific_quote_freshness_limits():
    # Preserve the pre-existing public default for callers with no market override.
    assert mc.freshness_limit_hours("unknown") == 72.0
    # 24/7 crypto needs a tight quote window; Iran ETFs must survive the
    # documented Thu/Fri non-trading period without relaxing crypto freshness.
    assert mc.freshness_limit_hours("nobitex", default_hours=24) == 6
    assert mc.freshness_limit_hours("iran_gold_fund", default_hours=24) == 72
    assert mc.freshness_limit_hours("iran_commodity", default_hours=24) == 72
    assert mc.freshness_limit_hours("unknown", default_hours=24) == 24


def test_instrument_freshness_policy_resolves_registry_aliases():
    assert mc.instrument_freshness_limit_hours("عیار (طلا)") == 72
    assert mc.instrument_freshness_limit_hours("سیلور (نقره)") == 72
    assert mc.instrument_freshness_limit_hours("BTC/Nobitex") == 6
    assert mc.instrument_freshness_limit_hours("ETH/Nobitex") == 6
