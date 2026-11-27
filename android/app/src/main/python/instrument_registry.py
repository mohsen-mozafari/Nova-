"""Canonical instrument/provider registry shared by live and historical paths.

The registry prevents research/live provider drift: one canonical instrument ID
maps to the same market, native symbol, quote semantics, and authoritative
historical/live provider family everywhere in NOVA.
"""
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class InstrumentSpec:
    instrument_id: str
    market: str
    symbol: str
    provider: str
    price_unit: str
    timezone: str = "UTC"
    historical_provider: str | None = None
    live_provider: str | None = None


REGISTRY = {
    "BTC_NOBITEX_USDT": InstrumentSpec("BTC_NOBITEX_USDT", "nobitex", "BTCUSDT", "nobitex", "USDT", historical_provider="nobitex", live_provider="nobitex"),
    "BTC_NOBITEX_IRT": InstrumentSpec("BTC_NOBITEX_IRT", "nobitex", "BTCIRT", "nobitex", "IRT", historical_provider="nobitex", live_provider="nobitex"),
    "ETH_NOBITEX_USDT": InstrumentSpec("ETH_NOBITEX_USDT", "nobitex", "ETHUSDT", "nobitex", "USDT", historical_provider="nobitex", live_provider="nobitex"),
    "ETH_NOBITEX_IRT": InstrumentSpec("ETH_NOBITEX_IRT", "nobitex", "ETHIRT", "nobitex", "IRT", historical_provider="nobitex", live_provider="nobitex"),
    "USDTIRT_NOBITEX": InstrumentSpec("USDTIRT_NOBITEX", "nobitex", "USDTIRT", "nobitex", "IRT", historical_provider="nobitex", live_provider="nobitex"),
    "AYAR_TSETMC": InstrumentSpec("AYAR_TSETMC", "iran_gold_fund", "عیار", "tse", "IRT", historical_provider="tse", live_provider="tse"),
    # Silver is NOT a generic TSE equity fallback. The authoritative provider
    # must be explicitly configured via commodity_provider.
    "SILVER_NOVA": InstrumentSpec("SILVER_NOVA", "iran_commodity", "سیلور", "commodity", "IRT", historical_provider="commodity", live_provider="commodity"),
}

ALIAS_TO_ID = {
    "BTCUSDT": "BTC_NOBITEX_USDT", "BTC/USDT": "BTC_NOBITEX_USDT", "BTCIRT": "BTC_NOBITEX_IRT", "BTC/IRT": "BTC_NOBITEX_IRT",
    "ETHUSDT": "ETH_NOBITEX_USDT", "ETH/USDT": "ETH_NOBITEX_USDT", "ETHIRT": "ETH_NOBITEX_IRT", "ETH/IRT": "ETH_NOBITEX_IRT",
    "USDTIRT": "USDTIRT_NOBITEX", "USDT/IRT": "USDTIRT_NOBITEX",
    "عیار": "AYAR_TSETMC", "AYAR": "AYAR_TSETMC",
    "سیلور": "SILVER_NOVA", "SILVER": "SILVER_NOVA",
    "BTC/NOBITEX": "BTC_NOBITEX_IRT", "ETH/NOBITEX": "ETH_NOBITEX_IRT",
    "BTC/NOBITEX/IRT": "BTC_NOBITEX_IRT", "ETH/NOBITEX/IRT": "ETH_NOBITEX_IRT",
    "عیار (طلا)": "AYAR_TSETMC", "سیلور (نقره)": "SILVER_NOVA",
}


def resolve(value: str) -> InstrumentSpec:
    key = str(value).strip()
    instrument_id = ALIAS_TO_ID.get(key.upper(), ALIAS_TO_ID.get(key)) or key
    if instrument_id not in REGISTRY:
        raise KeyError(f"Unknown canonical instrument: {value}")
    return REGISTRY[instrument_id]


def provider_for(value: str, *, purpose: str = "historical") -> str:
    spec = resolve(value)
    provider = spec.historical_provider if purpose == "historical" else spec.live_provider
    if not provider:
        raise RuntimeError(f"No {purpose} provider configured for {spec.instrument_id}")
    return provider
