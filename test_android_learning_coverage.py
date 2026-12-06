from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
if str(ANDROID_PYTHON) in sys.path:
    sys.path.remove(str(ANDROID_PYTHON))
sys.path.insert(0, str(ANDROID_PYTHON))

import importlib.util
_SERVICE_SPEC = importlib.util.spec_from_file_location(
    "nova_android_learning_coverage_services_under_test",
    ANDROID_PYTHON / "nova_services.py",
)
assert _SERVICE_SPEC is not None and _SERVICE_SPEC.loader is not None
_ANDROID_SERVICES = importlib.util.module_from_spec(_SERVICE_SPEC)
sys.modules[_SERVICE_SPEC.name] = _ANDROID_SERVICES
_SERVICE_SPEC.loader.exec_module(_ANDROID_SERVICES)
build_learning_coverage = _ANDROID_SERVICES.build_learning_coverage


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _resolved(symbol: str, day: int, index: int, *, factors: int = 3) -> dict:
    return {
        "symbol": symbol,
        "horizon_days": day,
        "outcome_return_pct": 1.25,
        "resolve_after": "2026-12-01T00:00:00+00:00",
        "factors": {
            f"factor_{i}": {"score": float(i) / 10.0}
            for i in range(factors)
        },
        "id": f"{symbol}-{day}-{index}",
    }


def test_empty_journal_emits_all_four_assets_and_six_standard_horizons():
    result = build_learning_coverage([], min_samples=100, now=NOW)

    assert len(result["assets"]) == 4
    assert result["summary"]["expected_contexts"] == 24
    assert result["summary"]["ready_contexts"] == 0
    for asset in result["assets"]:
        assert len(asset["horizons"]) == 6
        assert [row["days"] for row in asset["horizons"]] == [1, 3, 5, 10, 20, 30]
        assert all(row["resolved"] == 0 for row in asset["horizons"])
        assert all(row["remaining"] == 100 for row in asset["horizons"])
        assert all(row["ready"] is False for row in asset["horizons"])


def test_coverage_counts_only_finite_raw_features_and_real_resolved_outcomes():
    rows = [
        _resolved("BTC/Nobitex", 5, index)
        for index in range(100)
    ]
    rows.extend([
        _resolved("BTCUSDT", 5, 100, factors=2),
        {
            "symbol": "BTC/Nobitex", "horizon_days": 5,
            "outcome_return_pct": float("nan"),
            "factors": {
                "a": {"score": 0.1}, "b": {"score": 0.2}, "c": {"score": 0.3}
            },
        },
    ])

    result = build_learning_coverage(rows, min_samples=100, now=NOW)
    btc = next(asset for asset in result["assets"] if asset["instrument_id"] == "BTC_NOBITEX")
    five_days = next(row for row in btc["horizons"] if row["days"] == 5)

    assert five_days["resolved"] == 101
    assert five_days["feature_eligible_resolved"] == 100
    assert five_days["coverage_pct"] == 100.0
    assert five_days["coverage_fraction"] == 1.0
    assert five_days["invalid_outcomes"] == 1
    assert five_days["ready"] is True
    assert five_days["remaining"] == 0
    assert result["summary"]["ready_contexts"] == 1


def test_pending_and_overdue_outcomes_are_separate_and_invalid_symbols_are_visible():
    rows = [
        {
            "symbol": "ETH/Nobitex", "horizon_days": 3,
            "outcome_return_pct": None, "resolve_after": "2026-12-05T00:00:00Z",
            "factors": {},
        },
        {
            "symbol": "ETHUSDT", "horizon_days": 3,
            "outcome_return_pct": None, "resolve_after": "2026-12-08T00:00:00Z",
            "factors": {},
        },
        {
            "symbol": "MYSTERY-ASSET", "horizon_days": 3,
            "outcome_return_pct": 1.0, "factors": {},
        },
    ]

    result = build_learning_coverage(rows, min_samples=100, now=NOW)
    eth = next(asset for asset in result["assets"] if asset["instrument_id"] == "ETH_NOBITEX")
    three_days = next(row for row in eth["horizons"] if row["days"] == 3)

    assert three_days["pending"] == 2
    assert three_days["overdue"] == 1
    assert three_days["resolved"] == 0
    assert result["summary"]["pending_observations"] == 2
    assert result["summary"]["overdue_observations"] == 1
    assert result["unmapped_symbols"] == [{"symbol": "MYSTERY-ASSET", "count": 1}]


def test_sample_threshold_cannot_be_lowered_below_engine_minimum():
    result = build_learning_coverage([], min_samples=5, now=NOW)
    assert result["minimum_resolved_per_asset_horizon"] == 100
    assert all(
        horizon["required"] == 100
        for asset in result["assets"]
        for horizon in asset["horizons"]
    )

def test_coverage_fraction_is_normalized_for_partial_progress_bars():
    rows = [_resolved("BTC/Nobitex", 5, index) for index in range(50)]
    result = build_learning_coverage(rows, min_samples=100, now=NOW)
    btc = next(asset for asset in result["assets"] if asset["instrument_id"] == "BTC_NOBITEX")
    five_days = next(row for row in btc["horizons"] if row["days"] == 5)

    assert five_days["coverage_pct"] == 50.0
    assert five_days["coverage_fraction"] == 0.5
    assert five_days["ready"] is False

