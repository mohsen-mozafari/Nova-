"""Versioned Iranian holiday provider.

Bundled 1405 dates are sourced from the currently published 1405 calendar.
Future years should be supplied through TRADINGBOT_IRAN_HOLIDAY_FILE or a
maintained official calendar feed; the bundled list never repeats itself.
"""
from __future__ import annotations
import json, os
from datetime import date, timedelta
from pathlib import Path

SOURCE = "https://timestamp.ir/calendar/1405"
CALENDAR_VERSION = "1405"
_MONTH_STARTS = {
    1: date(2026,3,21), 2: date(2026,4,21), 3: date(2026,5,22),
    4: date(2026,6,22), 5: date(2026,7,23), 6: date(2026,8,23),
    7: date(2026,9,23), 8: date(2026,10,23), 9: date(2026,11,22),
    10: date(2026,12,22), 11: date(2027,1,21), 12: date(2027,2,20),
}
_PERSIAN_PUBLIC = [
    (1,1),(1,2),(1,3),(1,4),(1,12),(1,13),(1,24),
    (3,3),(3,6),(3,14),(3,15),(4,3),(4,4),
    (5,13),(5,21),(5,22),(5,30),(6,8),(8,22),
    (10,2),(10,16),(11,4),(11,22),(12,9),(12,19),(12,20),(12,29),
]
# Source lists these as Tehran-wide or scope-specific closures; kept separately
# so deployments can opt in without pretending they are national public holidays.
_PERSIAN_REGIONAL = [(4,13),(4,14),(4,15),(4,16)]

def _pg(m, d):
    return (_MONTH_STARTS[m] + timedelta(days=d-1)).isoformat()

HOLIDAYS_1405 = {_pg(m,d): f"1405/{m:02d}/{d:02d}" for m,d in _PERSIAN_PUBLIC}
REGIONAL_HOLIDAYS_1405 = {_pg(m,d): "scope-specific/Tehran closure" for m,d in _PERSIAN_REGIONAL}

def _file_provider(path: Path):
    payload = json.loads(path.read_text(encoding="utf-8"))
    days = payload.get("holidays", payload) if isinstance(payload, dict) else payload
    if isinstance(days, dict):
        known = {str(k) for k in days}
    else:
        known = {str(k) for k in days}
    def provider(d: date):
        return True if d.isoformat() in known else None
    return provider

def build_provider(*, include_regional: bool = True):
    custom = os.environ.get("TRADINGBOT_IRAN_HOLIDAY_FILE")
    if custom:
        path = Path(custom)
        if path.exists():
            return _file_provider(path)
    known = set(HOLIDAYS_1405)
    if include_regional:
        known.update(REGIONAL_HOLIDAYS_1405)
    return lambda d: True if d.isoformat() in known else None
