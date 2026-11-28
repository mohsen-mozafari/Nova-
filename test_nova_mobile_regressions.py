"""Regression tests for NOVA mobile data visibility and provider independence."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

PYTHON_DIR = Path(__file__).parent / "android" / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))


def _load_android_module(module_name: str, relative_path: str):
    """Load the exact Python file bundled in the APK, bypassing desktop-name collisions."""
    target = PYTHON_DIR / relative_path
    spec = importlib.util.spec_from_file_location(module_name, target)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load Android module: {target}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def test_nobitex_history_chunking_respects_provider_bar_limit():
    android_data_fetcher = _load_android_module("_nova_android_data_fetcher_test", "data_fetcher.py")
    _nobitex_chunk_days = android_data_fetcher._nobitex_chunk_days

    # 20 days at 60-minute resolution is 480 bars, below Nobitex's 500-bar cap.
    assert _nobitex_chunk_days("60", 180) == 20
    # A 180-day daily request fits in one bounded request.
    assert _nobitex_chunk_days("D", 180) == 180


def _news_frame(publisher: str, prefix: str) -> pd.DataFrame:
    return pd.DataFrame([{
        "title": f"{publisher} {prefix} market update",
        "description": f"Evidence from {publisher}",
        "published_at": "2026-11-28T10:00:00Z",
        "available_at": "2026-11-28T10:05:00Z",
        "source": publisher,
        "publisher_group": publisher,
        "url": f"https://{publisher.lower().replace(' ', '')}.example/news",
    }])


def test_news_snapshot_preserves_three_iranian_and_three_global_publishers(monkeypatch):
    news_analyzer = _load_android_module("news_analyzer", "news_analyzer.py")
    mobile_research = _load_android_module("mobile_research", "mobile_research.py")
    news_snapshot = mobile_research.news_snapshot

    iran = pd.concat([
        _news_frame("IRNA", "Iran"),
        _news_frame("ISNA", "Iran"),
        _news_frame("Tasnim", "Iran"),
    ], ignore_index=True)
    global_news = pd.concat([
        _news_frame("CoinDesk", "Global"),
        _news_frame("Mining.com", "Global"),
        _news_frame("Kitco News", "Global"),
    ], ignore_index=True)

    monkeypatch.setattr(news_analyzer, "fetch_iran_publisher_news", lambda *a, **k: iran.copy())
    monkeypatch.setattr(news_analyzer, "fetch_metals_macro_news", lambda *a, **k: global_news.copy())
    monkeypatch.setattr(news_analyzer, "fetch_free_crypto_news", lambda *a, **k: pd.DataFrame())

    result = news_snapshot("all", 40)

    expected = {"IRNA", "ISNA", "Tasnim", "CoinDesk", "Mining.com", "Kitco News"}
    assert expected.issubset(set(result["source_counts"]))
    assert expected.issubset({item["source"] for item in result["articles"]})
    assert result["iranian_sources_present"] == 3
    assert result["international_sources_present"] == 3


def test_market_sources_snapshot_returns_public_nobitex_and_tsetmc_quotes(monkeypatch):
    data_fetcher = _load_android_module("data_fetcher", "data_fetcher.py")
    mobile_research = _load_android_module("mobile_research", "mobile_research.py")
    market_sources_snapshot = mobile_research.market_sources_snapshot

    def fake_nobitex(src_currency, dst_currency):
        return {
            "pair": f"{src_currency}-{dst_currency}",
            "latest_price": 100_000_000 if dst_currency == "rls" else 100.0,
            "day_change_pct": 2.5,
            "day_low": 95.0,
            "day_high": 105.0,
        }

    def fake_tse(symbol):
        price = 125_000 if symbol == "عیار" else 250_000
        return pd.DataFrame([{
            "date": pd.Timestamp("2026-11-28"),
            "close": price,
            "volume": 1000,
        }])

    monkeypatch.setattr(data_fetcher, "fetch_nobitex_stats", fake_nobitex)
    monkeypatch.setattr(data_fetcher, "fetch_tse_fund", fake_tse)

    result = market_sources_snapshot()

    assert result["api_key_required"] is False
    providers = {item["id"]: item for item in result["providers"]}
    assert providers["nobitex"]["status"] == "connected"
    assert providers["tsetmc"]["status"] == "connected"
    assert len(result["quotes"]) == 6
    assert all(item["price"] is not None for item in result["quotes"])


def test_market_sources_snapshot_exposes_provider_errors(monkeypatch):
    data_fetcher = _load_android_module("data_fetcher", "data_fetcher.py")
    mobile_research = _load_android_module("mobile_research", "mobile_research.py")
    market_sources_snapshot = mobile_research.market_sources_snapshot

    def fail_nobitex(*args, **kwargs):
        raise RuntimeError("Nobitex test outage")

    def fake_tse(symbol):
        return pd.DataFrame([{
            "date": pd.Timestamp("2026-11-28"),
            "close": 123.0,
            "volume": 1,
        }])

    monkeypatch.setattr(data_fetcher, "fetch_nobitex_stats", fail_nobitex)
    monkeypatch.setattr(data_fetcher, "fetch_tse_fund", fake_tse)

    result = market_sources_snapshot()
    providers = {item["id"]: item for item in result["providers"]}

    assert providers["nobitex"]["status"] == "failed"
    assert "Nobitex test outage" in " ".join(providers["nobitex"]["errors"])
    assert providers["tsetmc"]["status"] == "connected"
    assert result["quotes"]


def test_incomplete_watchlist_diagnostics_survive_service_serialization(monkeypatch):
    watchlist_analysis = _load_android_module("watchlist_analysis", "watchlist_analysis.py")
    android_services = _load_android_module("nova_services", "nova_services.py")

    monkeypatch.setattr(
        watchlist_analysis,
        "analyze_watchlist",
        lambda **kwargs: ([], {
            "_diagnostics": {
                "provider_errors": [{"provider": "Nobitex", "error": "history timeout"}],
                "macro_errors": [{"provider": "DXY", "error": "unavailable"}],
            }
        }),
    )
    monkeypatch.setattr(
        watchlist_analysis,
        "validate_required_assets",
        lambda reports: {"ok": False, "missing": ["عیار", "سیلور", "BTC", "ETH"], "count": 0, "symbols": []},
    )

    result = android_services.run_watchlist_analysis(
        synthetic=False,
        use_news=False,
        use_ai=False,
        use_orderbook=False,
        record_to_journal=False,
    )

    assert result["asset_count"] == 0
    assert result["diagnostics"]["provider_errors"][0]["error"] == "history timeout"
    assert result["diagnostics"]["macro_errors"][0]["provider"] == "DXY"


def test_android_bridge_registers_numpy_only_sklearn_compat_before_analysis_imports(monkeypatch):
    """The Android interpreter must not need a scikit-learn wheel at runtime."""
    monkeypatch.setenv("NOVA_USE_NUMPY_ML", "1")
    bridge = _load_android_module("_nova_android_bridge_compat_test", "android_bridge.py")

    module_names = (
        "sklearn", "sklearn.linear_model", "sklearn.linear_model._logistic",
        "sklearn.pipeline", "sklearn.preprocessing", "sklearn.preprocessing._data",
        "sklearn.calibration", "sklearn.frozen", "sklearn.frozen._frozen",
        "sklearn.metrics", "sklearn.metrics._classification", "sklearn.metrics._ranking",
    )
    missing = object()
    previous = {name: sys.modules.get(name, missing) for name in module_names}
    # Importing a submodule also writes it onto the parent package as an
    # attribute. Restore those links too, otherwise this test can pollute the
    # host's real scikit-learn package for tests that run later.
    parent_attributes = []
    for name in module_names:
        if "." not in name:
            continue
        parent_name, attribute = name.rsplit(".", 1)
        parent = sys.modules.get(parent_name)
        if parent is not None:
            parent_attributes.append((parent, attribute, getattr(parent, attribute, missing)))
    try:
        bridge._install_android_ml_compat()
        assert os.environ["NOVA_USE_NUMPY_ML"] == "1"

        from sklearn.linear_model import LogisticRegression
        from sklearn.linear_model._logistic import LogisticRegression as PersistedLogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.preprocessing._data import StandardScaler as PersistedStandardScaler
        from sklearn.calibration import CalibratedClassifierCV, FrozenEstimator
        from sklearn.frozen._frozen import FrozenEstimator as PersistedFrozenEstimator
        from sklearn.metrics import roc_auc_score

        assert LogisticRegression is PersistedLogisticRegression
        assert StandardScaler is PersistedStandardScaler
        assert FrozenEstimator is PersistedFrozenEstimator
        assert LogisticRegression.__module__ == "android_ml_compat"
        assert Pipeline.__module__ == "android_ml_compat"
        assert StandardScaler.__module__ == "android_ml_compat"
        assert CalibratedClassifierCV.__module__ == "android_ml_compat"
        assert FrozenEstimator.__module__ == "android_ml_compat"
        assert callable(roc_auc_score)
    finally:
        for name, old_module in previous.items():
            if old_module is missing:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_module
        for parent, attribute, old_value in parent_attributes:
            if old_value is missing:
                try:
                    delattr(parent, attribute)
                except AttributeError:
                    pass
            else:
                setattr(parent, attribute, old_value)


def test_iranian_news_snapshot_reads_three_direct_publisher_feeds(monkeypatch):
    """Iranian headlines must not depend on Google News site-search availability."""
    news_analyzer = _load_android_module("news_analyzer", "news_analyzer.py")

    payload = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item><title>افزایش مبادلات اقتصادی ایران</title><description>خبر اقتصادی نمونه</description>
        <link>https://example.test/iran/1</link><pubDate>Sat, 28 Nov 2026 10:00:00 GMT</pubDate></item>
    </channel></rss>"""

    class FakeResponse:
        content = payload.encode("utf-8")

        def raise_for_status(self):
            return None

    requested = []

    def fake_get(url, **kwargs):
        requested.append(url)
        return FakeResponse()

    monkeypatch.setattr(news_analyzer, "get_with_retry", fake_get)
    result = news_analyzer.fetch_iran_publisher_news(limit=12)

    expected = {"IRNA", "ISNA", "Tasnim"}
    assert expected.issubset(set(result["publisher_group"]))
    assert expected.issubset({row["publisher"] for row in result.attrs["provider_status"]})
    assert all(row["status"] == "connected" for row in result.attrs["provider_status"])
    assert len(requested) == 3
    assert all(url.startswith("https://") for url in requested)
    assert all("news.google.com" not in url for url in requested)


def test_nobitex_history_uses_the_official_apiv2_endpoint():
    """Nobitex moved its public API domain; history must use the documented host and path."""
    # A private module name keeps the Android copy from replacing the desktop
    # historical_data_engine module used by later regression tests.
    engine = _load_android_module("_nova_android_historical_data_engine_endpoint_test", "historical_data_engine.py")
    assert engine.NOBITEX_UDF == "https://apiv2.nobitex.ir/market/udf/history"


def test_nobitex_public_market_requests_do_not_use_the_retired_api_host():
    data_fetcher = _load_android_module("data_fetcher", "data_fetcher.py")
    import inspect

    source = inspect.getsource(data_fetcher)
    assert "https://api.nobitex.ir/v3/orderbook/" not in source
    assert "https://api.nobitex.ir/v2/trades/" not in source
    assert "https://apiv2.nobitex.ir/v3/orderbook/" in source
    assert "https://apiv2.nobitex.ir/v2/trades/" in source


def test_iranian_fund_analysis_remains_available_without_global_metal_context():
    multi_factor = _load_android_module("multi_factor", "multi_factor.py")
    data_fetcher = _load_android_module("data_fetcher", "data_fetcher.py")
    fund = data_fetcher.generate_synthetic_data(
        n=180, start_price=500_000, seed=123, drift=0.0004, vol=0.012
    )

    report = multi_factor.analyze_gold_silver_fund(
        "عیار (طلا)", fund, None,
        usd_index_df=None, usdt_irt_df=None, use_news=False,
        as_of=fund["date"].iloc[-1], horizon_days=5,
    )

    assert report.symbol == "عیار (طلا)"
    assert any("تکنیکال" in factor.name or "روند" in factor.name for factor in report.factors)
    assert any("داده" in factor.detail for factor in report.factors)


def test_crypto_history_falls_back_to_keyless_binance_when_nobitex_is_unavailable(monkeypatch):
    data_fetcher = _load_android_module("data_fetcher", "data_fetcher.py")
    watchlist = _load_android_module("watchlist_analysis", "watchlist_analysis.py")
    calls = []

    def fail_nobitex(*args, **kwargs):
        raise RuntimeError("Nobitex API host unreachable")

    def fake_binance(symbol, exchange_id="binance", timeframe="1d", limit=180):
        calls.append((symbol, exchange_id, timeframe, limit))
        frame = data_fetcher.generate_synthetic_data(
            n=180, start_price=60_000, seed=301, drift=0.0005, vol=0.02
        )
        frame.attrs["source"] = "binance_public_rest"
        return frame

    monkeypatch.setattr(data_fetcher, "fetch_nobitex_dual_quote", fail_nobitex)
    monkeypatch.setattr(data_fetcher, "fetch_crypto", fake_binance)

    market_data, source = watchlist._fetch_crypto_history("BTC", days_back=180)

    assert "BTCUSDT" in market_data
    assert "BTCIRT" not in market_data
    assert market_data["BTCUSDT"].attrs["source"] == "binance_public_rest"
    assert source["primary_provider"] == "Binance"
    assert "Nobitex API host unreachable" in source["fallback_reason"]
    assert calls == [("BTC/USDT", "binance", "1d", 180)]

def test_watchlist_gate_failure_has_decision_mode_in_scope(monkeypatch):
    """Exercise the paper-mode gate-failure branch with synthetic data only."""
    watchlist = _load_android_module(
        "_nova_watchlist_decision_mode_scope_test", "watchlist_analysis.py"
    )
    monkeypatch.setattr(
        watchlist,
        "_full_decision_evidence_gate",
        lambda **kwargs: {"ok": False, "reasons": ["forced_regression_test"]},
    )

    reports, _ = watchlist.analyze_watchlist(
        use_synthetic=True,
        use_news=False,
        use_ai=False,
        record_to_journal=False,
        strict_required_assets=False,
    )

    assert len(reports) == 4
    assert all(
        report.metadata.get("decision_gate", {}).get("status") == "NO_TRADE"
        for report, _ in reports
    )



def test_silver_normalizer_drops_only_the_corrupt_tsetmc_bar(monkeypatch):
    """One malformed historical OHLC row must not hide the entire silver fund."""
    data_fetcher = _load_android_module(
        "_nova_silver_normalizer_data_fetcher_test", "data_fetcher.py"
    )
    commodity = _load_android_module(
        "_nova_silver_normalizer_test", "commodity_provider.py"
    )

    frame = data_fetcher.generate_synthetic_data(
        n=120, start_price=500_000, seed=902, drift=0.0003, vol=0.01
    )
    bad_date = pd.Timestamp(frame.loc[40, "date"])
    frame.loc[40, "low"] = min(frame.loc[40, "open"], frame.loc[40, "close"]) + 1.0

    normalized = commodity._normalize(frame)

    assert len(normalized) == 119
    assert normalized["date"].ne(pd.Timestamp(bad_date, tz="UTC")).all()
    assert normalized.attrs["rejected_invalid_ohlc_rows"] == 1
    assert (
        normalized["high"] >= normalized[["open", "close"]].max(axis=1)
    ).all()
    assert (
        normalized["low"] <= normalized[["open", "close"]].min(axis=1)
    ).all()


def test_silver_normalizer_rejects_only_when_no_valid_ohlcv_rows_remain():
    commodity = _load_android_module(
        "_nova_silver_normalizer_all_invalid_test", "commodity_provider.py"
    )
    frame = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=3, freq="D"),
        "open": [10.0, 11.0, 12.0],
        "high": [9.0, 10.0, 11.0],
        "low": [11.0, 12.0, 13.0],
        "close": [10.5, 11.5, 12.5],
        "volume": [100.0, 100.0, 100.0],
    })

    with pytest.raises(ValueError, match="no valid OHLCV bars"):
        commodity._normalize(frame)
