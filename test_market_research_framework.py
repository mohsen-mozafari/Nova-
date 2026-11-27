import numpy as np
import pandas as pd
import pytest

from market_research_framework import ResearchConfig, ResearchError, make_folds, validate_ohlcv, dataframe_fingerprint


def make_ohlcv(n=1800):
    dt = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
    base = 100 + np.cumsum(np.sin(np.arange(n) / 17.0) * 0.15 + 0.03)
    close = pd.Series(base)
    return pd.DataFrame({
        "date": dt,
        "open": close - 0.1,
        "high": close + 0.5,
        "low": close - 0.5,
        "close": close,
        "volume": 1000.0,
    })


def test_validate_rejects_duplicate_and_invalid_ohlcv():
    df = make_ohlcv(10)
    validate_ohlcv(df)
    dup = pd.concat([df, df.iloc[[0]]], ignore_index=True).sort_values("date")
    with pytest.raises(ResearchError):
        validate_ohlcv(dup)
    bad = df.copy()
    bad.loc[2, "high"] = bad.loc[2, "low"] - 1
    with pytest.raises(ResearchError):
        validate_ohlcv(bad)


def test_folds_purge_train_from_validation_and_keep_locked_test():
    cfg = ResearchConfig(n_folds=4, min_train_bars=500, validation_bars=100, horizon_bars=24, final_test_bars=200)
    folds = make_folds(1800, cfg)
    assert len(folds) == 4
    for f in folds:
        assert f.train_end + cfg.horizon_bars + cfg.embargo_bars <= f.validation_start
        assert f.validation_end + cfg.embargo_bars <= f.test_start
        assert f.test_end <= 1800 - cfg.final_test_bars
    assert folds[-1].test_end == 1600


def test_fingerprint_changes_on_market_data_change():
    a = make_ohlcv(100)
    b = a.copy()
    b.loc[50, "close"] += 0.01
    assert dataframe_fingerprint(a) != dataframe_fingerprint(b)


def test_final_test_is_reserved_from_fold_generation():
    cfg = ResearchConfig(n_folds=3, min_train_bars=400, validation_bars=80, horizon_bars=12, final_test_bars=150)
    folds = make_folds(1200, cfg)
    assert max(f.test_end for f in folds) == 1050
