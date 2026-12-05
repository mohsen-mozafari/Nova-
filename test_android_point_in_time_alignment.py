"""Point-in-time alignment regressions for Android NOVA."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

ROOT = Path(__file__).resolve().parent
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
if str(ANDROID_PYTHON) in sys.path:
    sys.path.remove(str(ANDROID_PYTHON))
sys.path.insert(0, str(ANDROID_PYTHON))


def _load_android_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ANDROID_PYTHON / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


WATCHLIST = _load_android_module(
    "nova_android_watchlist_pit_under_test", "watchlist_analysis.py"
)


def _ohlcv() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.to_datetime([
            "2026-11-28T00:00:00Z",
            "2026-11-29T00:00:00Z",
            "2026-11-29T00:00:00Z",
            "2026-11-30T00:00:00Z",
            "invalid",
        ], utc=True, errors="coerce"),
        "last_trade_at": [
            "2026-11-28T13:50:00Z",
            "2026-11-29T14:20:00Z",
            "2026-11-29T14:45:00Z",
            "",
            "",
        ],
        "open": [100.0, 101.0, 102.0, 103.0, 104.0],
        "high": [102.0, 103.0, 104.0, 105.0, 106.0],
        "low": [98.0, 99.0, 100.0, 101.0, 102.0],
        "close": [101.0, 102.0, 103.0, 104.0, 105.0],
        "volume": [1000.0, 1100.0, 1200.0, 1300.0, 1400.0],
    })


def test_point_in_time_filter_uses_trade_timestamp_not_midnight_date():
    aligned, diag = WATCHLIST._point_in_time_frame(
        _ohlcv(), "2026-11-29T14:30:00Z", source_name="tsetmc_fund"
    )
    assert aligned is not None and len(aligned) == 2
    assert aligned["last_trade_at"].tolist() == [
        "2026-11-28T13:50:00Z", "2026-11-29T14:20:00Z"
    ]
    assert diag["future_rows_excluded"] == 2
    assert diag["invalid_timestamp_rows_excluded"] == 1
    assert diag["latest_included_timestamp"] == "2026-11-29T14:20:00+00:00"
    assert aligned.attrs["point_in_time_alignment"] == diag


def test_future_macro_rows_are_removed_before_source_quality_is_calculated():
    cutoff = "2026-11-29T14:30:00Z"
    aligned, diag = WATCHLIST._point_in_time_frame(
        _ohlcv(), cutoff, source_name="fx_reference"
    )
    assert aligned is not None
    report = SimpleNamespace(data_quality=0.95, metadata={"as_of": cutoff})
    WATCHLIST._attach_source_quality(report, market="tse", fx_reference=aligned)
    source = report.metadata["source_quality"]["fx_reference"]
    assert source["timestamp_status"] == "valid"
    assert source["quality"] > 0.70
    assert source["ohlcv_quality"]["timestamp_status"] == "valid"
    assert report.metadata["source_quality_summary"]["future_dated_sources"] == []
    assert report.metadata["data_quality_gate"]["passed"] is True
    assert report.data_quality > 0.70
    assert diag["future_rows_excluded"] == 2


def test_point_in_time_sources_align_each_optional_macro_independently():
    aligned, diag = WATCHLIST._point_in_time_sources(
        "2026-11-29T14:30:00Z",
        fund=_ohlcv(), global_metal=_ohlcv(), usd_index=None,
        usdt_irt=_ohlcv(), untrusted={"close": [1.0, 2.0]},
    )
    assert aligned["fund"] is not None and aligned["global_metal"] is not None
    assert aligned["usd_index"] is None and aligned["usdt_irt"] is not None
    assert aligned["untrusted"] is None
    assert diag["policy"] == "strict_event_timestamp_at_or_before_decision_cutoff"
    assert diag["sources"]["usd_index"]["status"] == "unavailable"
    assert diag["sources"]["untrusted"]["status"] == "rejected_invalid_frame_type"


def test_point_in_time_filter_fails_closed_when_every_observation_is_after_cutoff():
    aligned, diag = WATCHLIST._point_in_time_frame(
        _ohlcv().iloc[[2, 3]].copy(),
        "2026-11-29T14:30:00Z",
        source_name="future_only",
    )
    assert aligned is None
    assert diag["status"] == "empty_after_cutoff"
    assert diag["included_rows"] == 0
    assert diag["future_rows_excluded"] == 2


def test_android_report_serializer_preserves_point_in_time_audit():
    services = _load_android_module(
        "nova_android_services_pit_under_test", "nova_services.py"
    )
    audit = {
        "reference_timestamp": "2026-11-29T14:30:00+00:00",
        "policy": "strict_event_timestamp_at_or_before_decision_cutoff",
        "sources": {"fx": {
            "status": "aligned", "source_rows": 180, "included_rows": 179,
            "future_rows_excluded": 1, "invalid_timestamp_rows_excluded": 0,
        }},
    }
    report = SimpleNamespace(
        symbol="عیار (طلا)", factors=[],
        metadata={"point_in_time_alignment": audit},
    )
    serialized = services._serialize_report(report, 100.0, {})
    assert serialized["point_in_time_alignment"] == audit


def _load_live_smoke_module():
    path = ROOT / "scripts" / "live_android_market_smoke.py"
    spec = importlib.util.spec_from_file_location(
        "nova_live_android_smoke_pit_test", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_live_smoke_rejects_any_retained_future_source_row():
    smoke = _load_live_smoke_module()
    assets = [
        {
            "symbol": "عیار (طلا)",
            "as_of": "2026-11-29T14:30:00+00:00",
            "point_in_time_alignment": {
                "reference_timestamp": "2026-11-29T14:30:00+00:00",
                "sources": {
                    "fund": {"status": "aligned", "included_rows": 100,
                             "future_rows_excluded": 1,
                             "latest_included_timestamp": "2026-11-29T14:20:00+00:00"},
                    "fx": {"status": "aligned", "included_rows": 150,
                           "future_rows_excluded": 1,
                           "latest_included_timestamp": "2026-11-29T15:00:00+00:00"},
                },
            },
        },
        {
            "symbol": "سیلور (نقره)",
            "as_of": "2026-11-29T14:30:00+00:00",
            "point_in_time_alignment": {
                "reference_timestamp": "2026-11-29T14:30:00+00:00",
                "sources": {
                    "fund": {"status": "aligned", "included_rows": 90,
                             "future_rows_excluded": 0,
                             "latest_included_timestamp": "2026-11-29T14:10:00+00:00"},
                },
            },
        },
    ]
    result = smoke.validate_point_in_time_alignment(assets)
    assert result["ok"] is False
    assert "عیار (طلا):fx:future_observation_retained" in result["errors"]
    assert result["excluded_future_rows"] == 2


def test_live_smoke_accepts_fully_aligned_fund_and_macro_sources():
    smoke = _load_live_smoke_module()
    assets = [
        {
            "symbol": "عیار (طلا)", "as_of": "2026-11-29T14:30:00+00:00",
            "point_in_time_alignment": {
                "reference_timestamp": "2026-11-29T14:30:00+00:00",
                "sources": {
                    "fund": {"status": "aligned", "included_rows": 100,
                             "future_rows_excluded": 1,
                             "latest_included_timestamp": "2026-11-29T14:20:00+00:00"},
                    "fx": {"status": "aligned", "included_rows": 150,
                           "future_rows_excluded": 1,
                           "latest_included_timestamp": "2026-11-29T14:25:00+00:00"},
                },
            },
        },
        {
            "symbol": "سیلور (نقره)", "as_of": "2026-11-29T14:30:00+00:00",
            "point_in_time_alignment": {
                "reference_timestamp": "2026-11-29T14:30:00+00:00",
                "sources": {
                    "fund": {"status": "aligned", "included_rows": 90,
                             "future_rows_excluded": 0,
                             "latest_included_timestamp": "2026-11-29T14:10:00+00:00"},
                    "global_metal": {"status": "unavailable", "included_rows": 0,
                                     "future_rows_excluded": 0},
                },
            },
        },
    ]
    result = smoke.validate_point_in_time_alignment(assets)
    assert result["ok"] is True
    assert result["excluded_future_rows"] == 2



def test_daily_date_only_bar_for_cutoff_day_is_excluded_until_close_is_verifiable():
    frame = pd.DataFrame({
        "date": pd.to_datetime([
            "2026-11-27T00:00:00Z",
            "2026-11-28T00:00:00Z",
            "2026-11-29T00:00:00Z",
        ], utc=True),
        "close": [100.0, 101.0, 102.0],
    })
    aligned, diag = WATCHLIST._point_in_time_frame(
        frame, "2026-11-29T14:30:00Z", source_name="daily_macro"
    )
    assert aligned is not None
    assert len(aligned) == 2
    assert diag["daily_cadence_detected"] is True
    assert diag["unverified_same_day_rows_excluded"] == 1
    assert diag["future_rows_excluded"] == 0
    assert diag["latest_included_timestamp"] == "2026-11-28T00:00:00+00:00"
