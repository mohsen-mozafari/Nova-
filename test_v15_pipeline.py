import json
import pandas as pd
import numpy as np
import pytest
from dataset_contract import DatasetRequirement, validate_frame
from real_historical_research import run_probability
from full_stack_replay import FullStackReplay


def df(n=900):
    idx = pd.date_range("2023-01-01", periods=n, freq="h", tz="UTC")
    close = 100 + np.cumsum(np.sin(np.arange(n)/15.0)*.05 + .02)
    return pd.DataFrame({"date":idx,"open":close-.1,"high":close+.2,"low":close-.2,"close":close,"volume":1000.0})


def test_dataset_contract_daily_venue_not_penalized_for_weekends():
    idx = pd.date_range("2025-01-01", periods=180, freq="B", tz="UTC")
    close=np.arange(180)+100.0
    x=pd.DataFrame({"date":idx,"open":close,"high":close+1,"low":close-1,"close":close,"volume":1000.0})
    req=DatasetRequirement("tse","عیار","1d",True,min_rows=120)
    out=validate_frame(x,req)
    assert out["ok"] is True


def test_probability_protocol_contains_locked_final_test():
    out=run_probability(df(), horizon=12, folds=3, min_train=300)
    assert out["protocol"].startswith("three_way")
    assert out["final_test_locked"] is True
    assert out["final_test"]["final_test_samples"] > 0
