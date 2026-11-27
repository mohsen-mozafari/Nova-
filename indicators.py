"""
indicators.py
اندیکاتورهای تکنیکال پرکاربرد، همه بر پایه pandas Series پیاده‌سازی شده‌اند.
ورودی هر تابع یک pandas.Series از قیمت (معمولاً close) یا DataFrame با ستون‌های
open/high/low/close/volume است.
"""

import pandas as pd
import numpy as np


def sma(series: pd.Series, period: int) -> pd.Series:
    """میانگین متحرک ساده"""
    return series.rolling(window=period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    """میانگین متحرک نمایی"""
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """شاخص قدرت نسبی (RSI)"""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    # RS = avg_gain / avg_loss. The previous implementation replaced a zero
    # avg_loss with NaN, which collapsed the *pure-uptrend* case (avg_loss == 0,
    # avg_gain > 0) to NaN and then to a neutral 50 via fillna — a real bug that
    # reported RSI ~50 for a monotonically rising series instead of ~100. We now
    # compute RS safely and handle the degenerate rows explicitly:
    #   avg_loss == 0, avg_gain  > 0  -> pure gains       -> RSI = 100
    #   avg_loss == 0, avg_gain == 0  -> flat (undefined) -> RSI = 50 (neutral)
    #   avg_gain == 0, avg_loss  > 0  -> pure losses       -> RSI = 0 (natural)
    rs = avg_gain / avg_loss.where(avg_loss != 0, np.nan)
    result = 100 - (100 / (1 + rs))
    pure_up = (avg_loss == 0) & (avg_gain > 0)
    flat = (avg_loss == 0) & (avg_gain == 0)
    result = result.mask(pure_up, 100.0).mask(flat, 50.0)
    # Remaining NaNs are the warm-up window (< period observations); keep the
    # historical neutral-50 convention there so downstream code sees a value.
    return result.fillna(50)


def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    """MACD: خط MACD، خط سیگنال، هیستوگرام"""
    ema_fast = ema(series, fast)
    ema_slow = ema(series, slow)
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average True Range - برای تعیین حد ضرر پویا و اندازه پوزیشن"""
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """
    Average Directional Index - قدرت روند را می‌سنجد (نه جهت آن).
    عموماً: زیر ۲۰ = بدون روند مشخص (رنج)، بالای ۲۵ = روند نسبتاً قوی.
    برای تشخیص رژیم بازار (روندی در برابر رنج) در regime_detector.py استفاده می‌شود.
    """
    high, low, close = df["high"], df["low"], df["close"]
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index)

    tr = pd.concat([
        high - low,
        (high - close.shift(1)).abs(),
        (low - close.shift(1)).abs(),
    ], axis=1).max(axis=1)

    tr_smooth = tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean() / tr_smooth
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, min_periods=period, adjust=False).mean() / tr_smooth

    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx_val = dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return adx_val.fillna(0)


def bollinger_bands(series: pd.Series, period: int = 20, num_std: float = 2.0):
    """باندهای بولینگر: باند بالا، میانی (SMA)، پایین"""
    middle = sma(series, period)
    std = series.rolling(window=period, min_periods=period).std()
    upper = middle + num_std * std
    lower = middle - num_std * std
    return upper, middle, lower


# ---------------------------------------------------------------------------
# Additional indicators (2026-08-18). These are standard, self-contained, and
# covered by mathematical-invariant tests in test_indicators_invariants.py.
# This is a partial step toward a fuller technical layer — market-structure
# (swings/BOS/CHoCH), S/R clustering and a confluence engine are NOT included
# here and remain intentionally out of scope for this pass.
# ---------------------------------------------------------------------------

def vwap(df: pd.DataFrame) -> pd.Series:
    """Cumulative Volume-Weighted Average Price over the frame.

    Uses the typical price (H+L+C)/3. Anchor the frame yourself (e.g. slice to a
    session) for a session VWAP, or use :func:`anchored_vwap`.
    """
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
    cum_vol = vol.cumsum()
    cum_pv = (tp * vol).cumsum()
    # Where no volume has accrued yet, fall back to typical price (avoids 0/0).
    return (cum_pv / cum_vol.where(cum_vol != 0, np.nan)).fillna(tp)


def anchored_vwap(df: pd.DataFrame, anchor_index) -> pd.Series:
    """VWAP anchored at ``anchor_index`` (a label in df.index). Rows before the
    anchor are NaN; rows from the anchor onward accumulate VWAP."""
    if anchor_index not in df.index:
        raise KeyError(f"anchor_index {anchor_index!r} not in frame index")
    pos = df.index.get_loc(anchor_index)
    if isinstance(pos, slice):
        pos = pos.start
    sub = df.iloc[pos:]
    out = pd.Series(np.nan, index=df.index, dtype="float64")
    out.iloc[pos:] = vwap(sub).values
    return out


def stochastic(df: pd.DataFrame, k_period: int = 14, d_period: int = 3):
    """Stochastic oscillator (%K, %D). Both bounded to [0, 100]."""
    low_min = df["low"].rolling(k_period, min_periods=k_period).min()
    high_max = df["high"].rolling(k_period, min_periods=k_period).max()
    rng = (high_max - low_min)
    k = 100 * (df["close"] - low_min) / rng.where(rng != 0, np.nan)
    k = k.clip(0, 100).fillna(50)
    d = k.rolling(d_period, min_periods=d_period).mean().fillna(50)
    return k, d


def roc(series: pd.Series, period: int = 12) -> pd.Series:
    """Rate of Change, in percent: 100 * (P_t / P_{t-period} - 1)."""
    prev = series.shift(period)
    return (100 * (series / prev.where(prev != 0, np.nan) - 1)).fillna(0.0)


def ppo(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    """Percentage Price Oscillator (scale-invariant MACD): line, signal, hist."""
    ema_fast = ema(series, fast)
    ema_slow = ema(series, slow)
    line = 100 * (ema_fast - ema_slow) / ema_slow.where(ema_slow != 0, np.nan)
    signal_line = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, signal_line, (line - signal_line)


def obv(df: pd.DataFrame) -> pd.Series:
    """On-Balance Volume. Sign of the close-to-close change times volume, cumsum."""
    close = df["close"]
    vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
    direction = np.sign(close.diff().fillna(0.0))
    return (direction * vol).cumsum()


def mfi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Money Flow Index (volume-weighted RSI), bounded to [0, 100].

    Handles the pure-inflow / pure-outflow degenerate cases explicitly rather
    than collapsing them to a neutral 50 (the same class of bug fixed in rsi)."""
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
    mf = tp * vol
    delta = tp.diff()
    pos_mf = mf.where(delta > 0, 0.0).rolling(period, min_periods=period).sum()
    neg_mf = mf.where(delta < 0, 0.0).rolling(period, min_periods=period).sum()
    ratio = pos_mf / neg_mf.where(neg_mf != 0, np.nan)
    result = 100 - (100 / (1 + ratio))
    pure_in = (neg_mf == 0) & (pos_mf > 0)
    flat = (neg_mf == 0) & (pos_mf == 0)
    result = result.mask(pure_in, 100.0).mask(flat, 50.0)
    return result.fillna(50)
