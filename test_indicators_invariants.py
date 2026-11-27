"""Mathematical-invariant tests for indicators.

Motivated by an RSI bug that reported ~50 (neutral) for a monotonically rising
series instead of ~100. The 189-test suite had good count coverage but no
invariant coverage on the indicators themselves. These tests assert the
boundary/limit behavior every oscillator must satisfy.
"""
import warnings
import numpy as np
import pandas as pd
import pytest
import indicators as I


def _ohlcv(close, vol=None):
    close = pd.Series(close, dtype="float64")
    high = close + 0.5
    low = close - 0.5
    if vol is None:
        vol = pd.Series(np.full(len(close), 10.0))
    return pd.DataFrame({"high": high, "low": low, "close": close,
                         "volume": pd.Series(vol, dtype="float64")})


# ----------------------------- RSI ---------------------------------------
def test_rsi_monotonic_up_approaches_100():
    r = I.rsi(pd.Series(np.linspace(100, 200, 80)))
    assert r.iloc[-1] > 99.0  # was 50.0 before the fix


def test_rsi_monotonic_down_approaches_0():
    r = I.rsi(pd.Series(np.linspace(200, 100, 80)))
    assert r.iloc[-1] < 1.0


def test_rsi_flat_is_neutral_50():
    r = I.rsi(pd.Series([123.0] * 80))
    assert abs(r.iloc[-1] - 50.0) < 1e-9


def test_rsi_bounded_and_no_divide_warnings():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        r = I.rsi(pd.Series(100 + np.cumsum(np.random.RandomState(3).randn(300))))
    assert (r >= 0).all() and (r <= 100).all()


# ----------------------------- Stochastic --------------------------------
def test_stochastic_bounded():
    df = _ohlcv(100 + np.cumsum(np.random.RandomState(4).randn(200)))
    k, d = I.stochastic(df)
    assert (k >= 0).all() and (k <= 100).all()
    assert (d >= 0).all() and (d <= 100).all()


def test_stochastic_at_range_high_is_100():
    # close pinned to the rolling high -> %K should be at the top.
    close = pd.Series(np.arange(1, 61, dtype="float64"))  # strictly increasing
    df = pd.DataFrame({"high": close, "low": close - 5, "close": close, "volume": 1.0})
    k, _ = I.stochastic(df)
    assert k.iloc[-1] > 99.0


# ----------------------------- ROC ---------------------------------------
def test_roc_sign_matches_direction():
    up = pd.Series(np.linspace(10, 20, 40))
    down = pd.Series(np.linspace(20, 10, 40))
    assert I.roc(up).iloc[-1] > 0
    assert I.roc(down).iloc[-1] < 0


# ----------------------------- MFI ---------------------------------------
def test_mfi_pure_inflow_is_100():
    r = I.mfi(_ohlcv(np.linspace(100, 200, 60)))
    assert r.iloc[-1] > 99.0


def test_mfi_bounded():
    df = _ohlcv(100 + np.cumsum(np.random.RandomState(5).randn(200)),
                vol=np.random.RandomState(6).randint(1, 100, 200).astype(float))
    r = I.mfi(df)
    assert (r >= 0).all() and (r <= 100).all()


# ----------------------------- OBV ---------------------------------------
def test_obv_rises_on_up_days():
    df = _ohlcv([10, 11, 12, 13, 14], vol=[5, 5, 5, 5, 5])
    o = I.obv(df)
    assert o.iloc[-1] == pytest.approx(20.0)  # 4 up-days * 5


# ----------------------------- VWAP --------------------------------------
def test_vwap_within_price_range():
    df = _ohlcv(100 + np.cumsum(np.random.RandomState(7).randn(120)),
                vol=np.random.RandomState(8).randint(1, 50, 120).astype(float))
    v = I.vwap(df)
    assert (v >= df["low"].min() - 1e-6).all()
    assert (v <= df["high"].max() + 1e-6).all()


def test_vwap_constant_price_equals_price():
    df = _ohlcv([50.0] * 30, vol=[7.0] * 30)
    assert I.vwap(df).iloc[-1] == pytest.approx(50.0)


def test_anchored_vwap_is_nan_before_anchor():
    df = _ohlcv(np.linspace(10, 40, 30), vol=[3.0] * 30)
    av = I.anchored_vwap(df, 15)
    assert av.iloc[:15].isna().all()
    assert not np.isnan(av.iloc[15])


# ----------------------------- PPO (scale invariance) --------------------
def test_ppo_scale_invariant():
    base = pd.Series(100 + np.cumsum(np.random.RandomState(9).randn(120)))
    line_a, _, _ = I.ppo(base)
    line_b, _, _ = I.ppo(base * 1000.0)  # PPO is % based -> unchanged
    assert np.allclose(line_a.dropna().values, line_b.dropna().values, atol=1e-6)
