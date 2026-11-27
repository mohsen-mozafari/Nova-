"""Explicit action semantics for spot/long-only research and optional shorting.

SELL/EXIT is an *inventory action* for spot portfolios. SHORT is a separate
leveraged/derivatives action and must never be conflated with SELL.
"""
from __future__ import annotations
from dataclasses import dataclass

ACTIONS = {"BUY", "HOLD", "SELL", "SHORT", "COVER"}

@dataclass(frozen=True)
class ActionSemantics:
    action: str
    inventory_transition: str
    requires_existing_long: bool = False
    creates_short: bool = False


def normalize_action(action: str | None, *, allow_short: bool = False) -> str:
    a = str(action or "HOLD").upper().strip()
    if a == "SHORT" and not allow_short:
        return "HOLD"
    if a not in ACTIONS:
        return "HOLD"
    return a


def semantics(action: str | None, *, allow_short: bool = False) -> ActionSemantics:
    a = normalize_action(action, allow_short=allow_short)
    table = {
        "BUY": ActionSemantics("BUY", "open_or_add_long"),
        "HOLD": ActionSemantics("HOLD", "no_change"),
        "SELL": ActionSemantics("SELL", "close_or_reduce_long", requires_existing_long=True),
        "SHORT": ActionSemantics("SHORT", "open_short", creates_short=True),
        "COVER": ActionSemantics("COVER", "close_short", requires_existing_long=False),
    }
    return table[a]
