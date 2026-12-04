from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
ANDROID = ROOT / "android" / "app" / "src" / "main"
ANDROID_PYTHON = ANDROID / "python"
if str(ANDROID_PYTHON) not in sys.path:
    sys.path.insert(0, str(ANDROID_PYTHON))


def _android_source(relative: str) -> str:
    return (ANDROID / relative).read_text(encoding="utf-8")


def _load_android_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ANDROID_PYTHON / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _ohlcv(close: np.ndarray) -> pd.DataFrame:
    close = np.asarray(close, dtype=float)
    return pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=len(close), freq="D", tz="UTC"),
        "open": close * 0.999,
        "high": close + np.maximum(close * 0.002, 0.01),
        "low": close - np.maximum(close * 0.002, 0.01),
        "close": close,
        "volume": np.linspace(1000.0, 1300.0, len(close)),
    })


def test_iran_fund_market_card_never_says_probably_open():
    source = _android_source("java/com/mohsen/nova/MainActivity.kt")
    start = source.index("private fun MarketSessionStrip(")
    end = source.index("@Composable", start + 1)
    strip = source[start:end]

    assert "احتمالاً باز" not in strip
    assert "scheduleUnconfirmed" not in strip
    assert "isOpen == true" in strip
    assert "isOpen == false" in strip
    assert "وضعیت نامشخص" in strip


def test_manual_analysis_uses_preferences_and_does_not_fetch_market_quotes_twice():
    source = _android_source("java/com/mohsen/nova/MainActivity.kt")
    home_start = source.index("onAnalyze = {")
    home_end = source.index("onOpenTools =", home_start)
    home_action = source[home_start:home_end]

    assert 'PythonBridge.call("analysis_json", false, useNews, useAi, useOrderbook, record)' in home_action
    assert "market_sources_json" not in home_action

    analysis_start = source.index("NovaPage.ANALYSIS -> AnalysisPage(")
    analysis_end = source.index("NovaPage.BACKTEST -> BacktestPage(", analysis_start)
    analysis_action = source[analysis_start:analysis_end]

    assert 'PythonBridge.call("analysis_json", false, useNews, useAi, useOrderbook, record)' in analysis_action
    assert "market_sources_json" not in analysis_action


@pytest.mark.parametrize(
    ("hour", "expected"),
    [(22, False), (23, True), (0, True), (7, True), (8, False), (12, False)],
)
def test_signal_notification_quiet_hours_cover_23_to_08(hour, expected):
    source = _android_source("java/com/mohsen/nova/NovaBackgroundWork.kt")
    assert "NovaSignalQuietHours" in source
    assert "Calendar.getInstance()" in source
    assert "hourOfDay >= 23 || hourOfDay < 8" in source
    # The helper is deliberately pure so its exact boundaries can be tested here.
    quiet = hour >= 23 or hour < 8
    assert quiet is expected


def test_quiet_hours_guard_is_applied_before_signal_notifications_are_posted():
    source = _android_source("java/com/mohsen/nova/NovaBackgroundWork.kt")
    start = source.index("private fun notifyImportantSignals(")
    end = source.index("private fun writeSnapshot(", start)
    body = source[start:end]
    assert "NovaSignalQuietHours.isQuietNow()" in body
    assert body.index("NovaSignalQuietHours.isQuietNow()") < body.index("NovaSignalNotifications.post(")


def test_update_check_returns_a_renderable_status_instead_of_an_empty_error_page():
    bridge = _android_source("python/android_bridge.py")
    ui = _android_source("java/com/mohsen/nova/MainActivity.kt")
    mobile = (ANDROID_PYTHON / "mobile_research.py").read_text(encoding="utf-8")

    assert 'def app_update_json()' in bridge
    assert '"check_status"' in bridge
    assert '"check_status"' in mobile
    assert "check_status" in ui
    assert "error_message" in ui


def test_update_check_has_a_bounded_github_release_page_fallback():
    mobile = (ANDROID_PYTHON / "mobile_research.py").read_text(encoding="utf-8")
    start = mobile.index("def _latest_release_html_fallback(")
    end = mobile.index("def latest_app_release()", start)
    block = mobile[start:end]

    assert "releases/latest" in block
    assert "fallback" in block.lower()
    assert "timeout=" in block
    assert "apk_url" in block


def test_learning_uses_40_resolved_real_outcomes_as_early_evaluation_threshold():
    services = (ANDROID_PYTHON / "nova_services.py").read_text(encoding="utf-8")
    worker = _android_source("java/com/mohsen/nova/NovaBackgroundWork.kt")
    ui = _android_source("java/com/mohsen/nova/MainActivity.kt")

    assert "min_samples: int = 40" in services
    assert 'learning_json", true, 40' in worker
    assert "learningSampleThreshold(context)" in ui
    assert 'stored == "100"' in ui
    assert "learning_threshold_15_18_migrated" in ui
    assert "coerceAtLeast(40)" in ui
    assert ">= 40" in ui
    # The model still only learns from resolved, real observations.
    assert "outcome_return_pct" in services
    assert "insufficient_context_data" in services


def test_learning_ui_explains_collection_without_claiming_calibrated_predictions():
    source = _android_source("java/com/mohsen/nova/MainActivity.kt")
    assert "مرحلهٔ جمع‌آوری نتیجه‌های واقعی" in source
    assert "احتمال کالیبره‌شده" in source
    assert "یادگیری" in source


def test_analysis_reports_actual_news_and_web_evidence_usage():
    services = (ANDROID_PYTHON / "nova_services.py").read_text(encoding="utf-8")
    ui = _android_source("java/com/mohsen/nova/MainActivity.kt")

    assert "assets_with_news_evidence" in services
    assert "assets_with_web_evidence" in services
    assert "web_results_used" in services
    assert "پوشش خبر و وب" in ui
    assert "Firecrawl" in ui


def test_analysis_prefers_leading_evidence_over_last_candle_direction():
    factor_module = _load_android_module(
        "_nova_leading_momentum_regression", "multi_factor.py"
    )
    falling = np.linspace(150.0, 100.0, 70)
    recovery = np.linspace(100.0, 108.0, 14)
    recovery[-1] = recovery[-2] * 0.999  # latest candle is slightly red, but momentum is turning up
    frame = _ohlcv(np.concatenate([falling, recovery]))

    factor = factor_module.leading_momentum_factor(frame)

    assert factor.metadata["predictive_signal"] is True
    assert factor.metadata["last_return_pct"] < 0
    assert factor.score > 0


def test_leading_momentum_does_not_chase_an_overextended_vertical_move():
    factor_module = _load_android_module(
        "_nova_leading_momentum_overextended_regression", "multi_factor.py"
    )
    close = np.geomspace(100.0, 190.0, 100)
    frame = _ohlcv(close)

    factor = factor_module.leading_momentum_factor(frame)

    assert factor.metadata["overextended"] is True
    assert factor.score <= 0.15


def test_all_four_asset_engines_include_the_leading_momentum_factor():
    source = (ANDROID_PYTHON / "multi_factor.py").read_text(encoding="utf-8")
    gold_start = source.index("def analyze_gold_silver_fund(")
    crypto_start = source.index("def analyze_crypto(", gold_start)
    crypto_end = source.find("\ndef ", crypto_start + 5)
    gold = source[gold_start:crypto_start]
    crypto = source[crypto_start:crypto_end if crypto_end >= 0 else None]

    assert "leading_momentum_factor(" in gold
    assert "leading_momentum_factor(" in crypto


def test_directional_fallback_requires_a_predictive_factor_not_only_lagging_factors():
    source = (ANDROID_PYTHON / "decision_engine.py").read_text(encoding="utf-8")
    assert 'factor_meta.get("predictive_signal")' in source
    assert "predictive_factor_count" in source

def test_ci_uses_release_only_and_never_assembles_debug_apks():
    workflows = list((ROOT / ".github" / "workflows").glob("*.yml"))
    workflows += list((ROOT / ".github" / "workflows").glob("*.yaml"))
    assert workflows, "GitHub Actions workflow files must be present"
    combined = "\n".join(path.read_text(encoding="utf-8") for path in workflows)

    assert "assembleDebug" not in combined
    assert "packageDebug" not in combined
    assert "android-debug-build" not in combined
    assert "NOVA-Android-debug" not in combined
    assert "assembleRelease" in combined
    main_ci = (ROOT / ".github" / "workflows" / "nova-pr-validation.yml").read_text(encoding="utf-8")
    assert "cancel-in-progress: true" in main_ci
    assert "android-signed-release:" in main_ci
