"""
screener.py
اسکنر چندنمادی که حرکت‌های غیرعادی حجم/نوسان را شناسایی می‌کند.

مهم: این ابزار «پیش‌بینی پامپ» نیست. یک نماد وقتی وارد این لیست می‌شود که
حجم و/یا نوسانش از میانگین اخیر خودش به‌طور غیرعادی بالاتر رفته باشد - یعنی
اتفاقی *همین الان* در حال رخ‌دادن است، نه قبل از آن. در بیشتر موارد وقتی یک
حرکت پامپ‌مانند را با این روش می‌بینی، بخش زیادی از سود آن قبلاً برداشت شده
و ریسک ورود دیرهنگام (buying the top) بسیار بالاست. از این ابزار برای «آگاهی»
استفاده کن، نه برای FOMO کردن و ورود کورکورانه.

معیارها:
- volume_zscore: حجم امروز چند انحراف معیار از میانگین N روز اخیر خودش فاصله دارد
- price_change_pct: تغییر قیمت در بازه اخیر
- volatility_ratio: نسبت ATR فعلی به میانگین ATR (آیا نوسان در حال انفجار است)
"""

import pandas as pd
import numpy as np
from indicators import atr


def scan_symbol(df: pd.DataFrame, lookback: int = 20, recent_bars: int = 1) -> dict:
    """تحلیل یک نماد و برگرداندن معیارهای غیرعادی بودن حرکت اخیر"""
    if len(df) < lookback + recent_bars + 1:
        return None

    df = df.copy()
    df["atr"] = atr(df, period=14)

    vol_mean = df["volume"].iloc[-(lookback + recent_bars):-recent_bars].mean()
    vol_std = df["volume"].iloc[-(lookback + recent_bars):-recent_bars].std()
    recent_vol = df["volume"].iloc[-recent_bars:].mean()
    volume_zscore = (recent_vol - vol_mean) / vol_std if vol_std > 0 else 0

    price_start = df["close"].iloc[-(recent_bars + 1)]
    price_end = df["close"].iloc[-1]
    price_change_pct = (price_end - price_start) / price_start * 100

    atr_recent = df["atr"].iloc[-1]
    atr_mean = df["atr"].iloc[-(lookback + recent_bars):-recent_bars].mean()
    volatility_ratio = atr_recent / atr_mean if atr_mean > 0 else 1

    return {
        "last_price": round(price_end, 6),
        "price_change_pct": round(price_change_pct, 2),
        "volume_zscore": round(volume_zscore, 2),
        "volatility_ratio": round(volatility_ratio, 2),
    }


def scan_universe(data_by_symbol: dict, volume_zscore_min: float = 2.0,
                   price_change_min_pct: float = 5.0) -> pd.DataFrame:
    """
    data_by_symbol: dict مثل {"BTC/USDT": df, "ETH/USDT": df, ...}
    برمی‌گرداند DataFrame از نمادهایی که معیار غیرعادی بودن را رد کرده‌اند،
    مرتب‌شده بر اساس volume_zscore (نزولی).
    """
    rows = []
    for symbol, df in data_by_symbol.items():
        try:
            metrics = scan_symbol(df)
        except Exception:
            metrics = None
        if metrics is None:
            continue
        if metrics["volume_zscore"] >= volume_zscore_min or abs(metrics["price_change_pct"]) >= price_change_min_pct:
            rows.append({"symbol": symbol, **metrics})

    result = pd.DataFrame(rows)
    if not result.empty:
        result = result.sort_values("volume_zscore", ascending=False).reset_index(drop=True)
    return result
