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


def test_report_serializer_preserves_asset_source_provenance():
    """Provider lineage must survive the Android bridge's JSON serialization."""
    from types import SimpleNamespace

    services = _load_android_module("_nova_provenance_serializer_test", "nova_services.py")
    data_source = {
        "primary_provider": "Nobitex",
        "fallback_used": True,
        "fallback_reason": "Nobitex timeout; Binance fallback",
    }
    data_sources = {
        "fund": "TSETMC",
        "global_metal": "Yahoo Finance",
        "usd_index": None,
        "usdt_irt": None,
    }
    report = SimpleNamespace(
        symbol="BTC/Nobitex",
        factors=[],
        metadata={"data_source": data_source, "data_sources": data_sources},
    )

    serialized = services._serialize_report(report, 123.0, {})

    assert serialized["data_source"] == data_source
    assert serialized["data_sources"] == data_sources


def test_nobitex_history_chunking_respects_provider_bar_limit():
    android_data_fetcher = _load_android_module("_nova_android_data_fetcher_test", "data_fetcher.py")
    _nobitex_chunk_days = android_data_fetcher._nobitex_chunk_days

    # 20 days at 60-minute resolution is 480 bars, below Nobitex's 500-bar cap.
    assert _nobitex_chunk_days("60", 180) == 20
    # A 180-day daily request fits in one bounded request.
    assert _nobitex_chunk_days("D", 180) == 180


def _news_frame(publisher: str, prefix: str) -> pd.DataFrame:
    return pd.DataFrame([{
        "title": f"{publisher} {prefix} market update: Bitcoin and gold prices rise",
        "description": (
            f"{publisher} reports bitcoin price movements, gold trading volume, "
            "exchange rates and inflation in the financial markets."
        ),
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

    monkeypatch.setattr(news_analyzer, "fetch_iran_market_news", lambda *a, **k: iran.copy())
    monkeypatch.setattr(news_analyzer, "fetch_metals_macro_news", lambda *a, **k: global_news.copy())
    monkeypatch.setattr(news_analyzer, "fetch_free_crypto_news", lambda *a, **k: pd.DataFrame())

    result = news_snapshot("all", 40)

    expected = {"IRNA", "ISNA", "Tasnim", "CoinDesk", "Mining.com", "Kitco News"}
    assert expected.issubset(set(result["source_counts"]))
    assert expected.issubset({item["source"] for item in result["articles"]})
    assert result["iranian_sources_present"] == 3
    assert result["international_sources_present"] == 3
    assert all("available_at" in item and "ingested_at" in item for item in result["articles"])


def test_news_snapshot_supports_dollar_filter_and_reports_low_coverage(monkeypatch):
    news_analyzer = _load_android_module("news_analyzer", "news_analyzer.py")
    mobile_research = _load_android_module("mobile_research", "mobile_research.py")
    iran = _news_frame("IRNA", "دلار آزاد")
    iran.loc[0, "title"] = "دلار آزاد در بازار تهران افزایش یافت"
    iran.loc[0, "description"] = "نرخ دلار و معاملات بازار ارز تغییر کرد."
    monkeypatch.setattr(news_analyzer, "fetch_iran_market_news", lambda *a, **k: iran.copy())
    monkeypatch.setattr(news_analyzer, "fetch_metals_macro_news", lambda *a, **k: pd.DataFrame())
    result = mobile_research.news_snapshot("usd", 40, enrich_images=False)
    assert result["asset"] == "usd"
    assert result["count"] == 1
    assert "حداقل ۲ خبر" in result["message"]
    assert result["filters"]["target_asset"] == "usd"


def test_news_factors_use_the_same_snapshot_as_the_news_tab(monkeypatch):
    multi_factor = _load_android_module("multi_factor", "multi_factor.py")
    mobile_research = _load_android_module("mobile_research", "mobile_research.py")
    now = pd.Timestamp.now(tz="UTC").isoformat()
    calls = []
    articles = [
        {"title": "Gold price rises as dollar weakens",
         "description": "Gold market demand and bullion prices move higher.",
         "source": "Reuters", "published_at": now, "available_at": now, "ingested_at": now,
         "url": "https://example.test/gold"},
        {"title": "Gold ETF inflows increase",
         "description": "Gold market prices and investment demand rise.",
         "source": "IRNA", "published_at": now, "available_at": now, "ingested_at": now,
         "url": "https://example.test/gold-2"},
    ]
    def snapshot(asset, **kwargs):
        calls.append(asset)
        return {"asset": asset, "articles": articles, "source_counts": {"IRNA": 1, "Reuters": 1}}
    monkeypatch.setattr(mobile_research, "news_snapshot", snapshot)
    gold_factor = multi_factor.news_factor_metals(["gold"], label="اخبار طلا", as_of=None)
    btc_factor = multi_factor.news_factor_crypto(["BTC"], as_of=None)
    assert calls == ["gold", "btc"]
    assert gold_factor.metadata["source"] == "shared_android_news_snapshot"
    assert btc_factor.metadata["source"] == "shared_android_news_snapshot"
    assert gold_factor.weight > 0
    assert btc_factor.weight == 0


def test_market_sources_snapshot_returns_fresh_timestamped_quotes_for_four_assets(monkeypatch):
    fx_provider = _load_android_module("iran_fx_provider", "iran_fx_provider.py")
    mobile_research = _load_android_module("mobile_research", "mobile_research.py")
    watchlist = _load_android_module("watchlist_analysis", "watchlist_analysis.py")
    data_fetcher = _load_android_module("data_fetcher", "data_fetcher.py")
    from datetime import datetime, timezone

    event_time = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(fx_provider, "latest_iran_fx_quotes", lambda: {
        "generated_at": event_time,
        "quotes": {
            "usd": {
                "provider": "NerkhAra", "price": 298950.0, "unit": "تومان",
                "updated_at": event_time, "age_seconds": 30.0, "stale": False,
                "cross_checked_by": "Tabloo / TGJU snapshot",
                "cross_source_divergence_pct": 0.08, "cross_check_ok": True,
            },
            "usdt": {
                "provider": "NerkhAra", "price": 298988.0, "unit": "تومان",
                "updated_at": event_time, "age_seconds": 30.0, "stale": False,
                "cross_checked_by": "Bitpin public market ticker",
                "cross_source_divergence_pct": 0.2, "cross_check_ok": True,
            },
        },
        "providers": [
            {"id": "iran-fx-usd", "name": "دلار آزاد", "status": "connected"},
            {"id": "iran-fx-usdt", "name": "تتر", "status": "connected"},
        ],
    })

    def fake_crypto_quote(asset, fallback_price, **kwargs):
        price = 100.0 if asset == "BTC" else 200.0
        return price, {
            "provider": "Nobitex /market/stats", "unit": "تومان",
            "updated_at": event_time, "last_trade_at": event_time,
            "age_seconds": 30.0, "timestamp_status": "verified",
            "is_live_quote": True, "day_change_pct": 2.5,
        }

    def fake_tse_history(symbol):
        price = 125000 if symbol == "عیار" else 250000
        return pd.DataFrame([{
            "date": pd.Timestamp.now(tz="UTC"),
            "last_trade_at": event_time, "close": price, "volume": 1000,
        }])

    def fake_tse_quote(symbol):
        price = 126000 if symbol == "عیار" else 251000
        return {
            "price": price, "provider": "TSETMC /ClosingPrice/GetClosingPriceInfo",
            "updated_at": event_time, "last_trade_at": event_time,
            "age_seconds": 30.0, "is_live_quote": True,
            "timestamp_status": "verified", "volume": 1000,
        }

    monkeypatch.setattr(watchlist, "_latest_crypto_quote", fake_crypto_quote)
    monkeypatch.setattr(data_fetcher, "fetch_tse_fund", fake_tse_history)
    monkeypatch.setattr(data_fetcher, "fetch_tse_latest_quote", fake_tse_quote)

    result = mobile_research.market_sources_snapshot()

    assert result["api_key_required"] is False
    providers = {item["id"]: item for item in result["providers"]}
    assert providers["nobitex"]["status"] == "connected"
    assert providers["tsetmc"]["status"] == "connected"
    quotes = {item["symbol"]: item for item in result["quotes"]}
    assert set(("عیار", "سیلور", "BTC", "ETH", "USD_IRR", "USDT_IRR")).issubset(quotes)
    assert len(result["quotes"]) == 6
    assert all(item["price"] > 0 for item in result["quotes"])
    assert quotes["BTC"]["last_trade_at"] == event_time
    assert quotes["ETH"]["last_trade_at"] == event_time
    assert quotes["BTC"]["is_live_quote"] is True
    assert quotes["USD_IRR"]["unit"] == "تومان"
    assert quotes["USDT_IRR"]["provider"] == "NerkhAra"
    assert quotes["USD_IRR"]["cross_check_ok"] is True
    assert quotes["USDT_IRR"]["cross_check_ok"] is True



def test_market_sources_snapshot_exposes_failed_and_stale_sources(monkeypatch):
    fx_provider = _load_android_module("iran_fx_provider", "iran_fx_provider.py")
    mobile_research = _load_android_module("mobile_research", "mobile_research.py")
    watchlist = _load_android_module("watchlist_analysis", "watchlist_analysis.py")
    data_fetcher = _load_android_module("data_fetcher", "data_fetcher.py")
    monkeypatch.setattr(
        fx_provider,
        "latest_iran_fx_quotes",
        lambda: {"generated_at": "", "quotes": {}, "providers": []},
    )

    def fail_crypto(*args, **kwargs):
        raise RuntimeError("Nobitex test outage")

    def historical_tse(symbol):
        return pd.DataFrame([{
            "date": pd.Timestamp("2026-11-28"), "close": 123.0, "volume": 1,
        }])

    def fail_tse_quote(symbol):
        raise RuntimeError("TSETMC live quote unavailable")

    monkeypatch.setattr(watchlist, "_latest_crypto_quote", fail_crypto)
    monkeypatch.setattr(data_fetcher, "fetch_tse_fund", historical_tse)
    monkeypatch.setattr(data_fetcher, "fetch_tse_latest_quote", fail_tse_quote)

    result = mobile_research.market_sources_snapshot()
    providers = {item["id"]: item for item in result["providers"]}
    quotes = {item["symbol"]: item for item in result["quotes"]}

    assert providers["nobitex"]["status"] == "failed"
    assert "Nobitex test outage" in " ".join(providers["nobitex"]["errors"])
    assert providers["tsetmc"]["status"] == "stale"
    assert quotes["عیار"]["stale"] is True
    assert quotes["سیلور"]["is_live_quote"] is False
    assert quotes["عیار"]["as_of"] != result["generated_at"]
    assert quotes["عیار"]["timestamp_status"] == "historical"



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



def test_internal_research_signal_combines_chart_news_and_web(monkeypatch):
    """The on-device research stance must combine chart, RSS and web evidence."""
    watchlist = _load_android_module(
        "_nova_internal_research_signal_test", "watchlist_analysis.py"
    )
    factors = _load_android_module(
        "_nova_internal_research_signal_factors_test", "multi_factor.py"
    )
    report = factors.AnalysisReport(symbol="BTC/Nobitex")
    report.add(factors.FactorResult(
        "روند تکنیکال", 0.65, 1.0, "روند و مومنتوم صعودی", {"quality": 0.95}
    ))
    report.add(factors.FactorResult(
        "اخبار/احساسات بازار", 0.55, 0.8, "خبرهای مثبت", {
            "quality": 0.85, "news": {"total_articles": 5, "articles": [{}] * 5}
        }
    ))
    monkeypatch.setattr(watchlist, "_web_result_sentiment", lambda item: 0.70)

    signal = watchlist._build_internal_research_signal(
        report,
        {"asset": "BTC", "count": 2, "results": [
            {"title": "Bitcoin price rally and bullish market momentum",
             "description": "BTC trading volume rises as spot market demand increases",
             "url": "https://research.example/btc"},
            {"title": "Bitcoin price rise with ETF inflows",
             "description": "BTC spot market liquidity and trading volume improve",
             "url": "https://research.example/btc-2"},
        ]},
        data_quality=0.92,
        price_age_seconds=90,
    )

    assert signal["recommendation"] == "BUY"
    assert signal["chart_score"] > 0.5
    assert signal["news_score"] > 0.4
    assert signal["web_score"] > 0.6
    assert signal["evidence_coverage"] == 1.0
    assert signal["is_probability"] is False


def test_internal_research_signal_keeps_available_sources_when_web_is_missing(monkeypatch):
    """A missing optional web key must not suppress an otherwise supported chart/news view."""
    watchlist = _load_android_module(
        "_nova_internal_research_web_optional_test", "watchlist_analysis.py"
    )
    factors = _load_android_module(
        "_nova_internal_research_signal_factors_optional_test", "multi_factor.py"
    )
    report = factors.AnalysisReport(symbol="عیار (طلا)")
    report.add(factors.FactorResult(
        "تکنیکال و روند", 0.58, 1.2, "روند صعودی", {"quality": 0.9}
    ))
    report.add(factors.FactorResult(
        "اخبار طلا/نقره و کلان", 0.35, 0.6, "اخبار نسبتاً مثبت", {
            "quality": 0.7, "news": {"article_count": 3, "articles": [{}, {}, {}]}
        }
    ))

    signal = watchlist._build_internal_research_signal(
        report, {"count": 0, "results": []}, data_quality=0.9, price_age_seconds=1800
    )

    assert signal["recommendation"] == "BUY"
    assert signal["web_score"] is None
    assert signal["evidence_coverage"] < 1.0
    assert "web_unavailable_or_asset_mismatch" in signal["limitations"]


def test_latest_crypto_quote_uses_live_nobitex_stats_not_last_historical_candle(monkeypatch):
    """Current display price must use the spot stats endpoint, while candles remain chart history."""
    watchlist = _load_android_module(
        "_nova_live_spot_quote_watchlist_test", "watchlist_analysis.py"
    )
    data_fetcher = _load_android_module(
        "_nova_live_spot_quote_fetcher_test", "data_fetcher.py"
    )
    monkeypatch.setattr(
        watchlist, "fetch_nobitex_stats",
        lambda src_currency, dst_currency: {
            "pair": f"{src_currency}-{dst_currency}",
            "latest_price": 177_750_001_060.0,
            "day_change_pct": -2.34,
        },
    )
    monkeypatch.setattr(
        watchlist, "fetch_nobitex_trades",
        lambda symbol: {"last_trade_at": pd.Timestamp.now(tz="UTC").isoformat()},
    )

    price, quote = watchlist._latest_crypto_quote(
        "BTC",
        fallback_price=1_784_626_866.3,
        provider="Nobitex",
        synthetic=False,
    )

    assert price == pytest.approx(17_775_000_106.0)
    assert quote["provider"] == "Nobitex /market/stats"
    assert quote["unit"] == "تومان"
    assert quote["day_change_pct"] == pytest.approx(-2.34)
    assert quote["is_live_quote"] is True


def test_balanced_news_records_preserve_feed_image_urls():
    mobile_research = _load_android_module(
        "_nova_news_image_records_test", "mobile_research.py"
    )
    news_analyzer = _load_android_module(
        "_nova_news_image_analyzer_test", "news_analyzer.py"
    )
    frame = pd.DataFrame([{
        "title": "Market report with image",
        "description": "Publisher summary",
        "published_at": "2026-11-28T10:00:00Z",
        "source": "IRNA",
        "publisher_group": "IRNA",
        "url": "https://news.example/story",
        "image_url": "https://cdn.example/story.jpg",
    }])

    records, _ = mobile_research._balanced_news_records(
        [frame], 6, pd, news_analyzer
    )

    assert len(records) == 1
    assert records[0]["image_url"] == "https://cdn.example/story.jpg"



def test_news_image_enrichment_falls_back_to_open_graph_thumbnail(monkeypatch):
    mobile_research = _load_android_module(
        "_nova_news_open_graph_fallback_test", "mobile_research.py"
    )

    class FakeResponse:
        text = '<html><head><meta property="og:image" content="https://cdn.example/fallback.jpg"></head></html>'

        def raise_for_status(self):
            return None

    monkeypatch.setattr(
        mobile_research.requests,
        "get",
        lambda *args, **kwargs: FakeResponse(),
    )
    articles = [{"url": "https://news.example/story", "image_url": ""}]

    mobile_research._enrich_missing_article_images(articles, max_lookup=1)

    assert articles[0]["image_url"] == "https://cdn.example/fallback.jpg"

def test_google_news_rss_extracts_media_thumbnail(monkeypatch):
    news_analyzer = _load_android_module(
        "_nova_google_news_thumbnail_test", "news_analyzer.py"
    )
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
      <channel><item>
        <title>Market report</title><description>Summary</description>
        <link>https://news.example/story</link>
        <pubDate>Sat, 28 Nov 2026 10:00:00 GMT</pubDate>
        <media:thumbnail url="https://cdn.example/thumbnail.jpg" />
      </item></channel>
    </rss>"""

    class FakeResponse:
        content = xml
        def raise_for_status(self):
            return None

    monkeypatch.setattr(news_analyzer, "get_with_retry", lambda *a, **k: FakeResponse())
    frame = news_analyzer._google_news_rss("gold", limit=5)

    assert len(frame) == 1
    assert frame.iloc[0]["image_url"] == "https://cdn.example/thumbnail.jpg"


def test_tsetmc_android_adapter_preserves_last_trade_timestamp():
    adapter = _load_android_module(
        "_nova_tsetmc_trade_timestamp_test", "nova_tse_adapter.py"
    )

    class FakeResponse:
        def __init__(self, payload):
            self._payload = payload
        def raise_for_status(self):
            return None
        def json(self):
            return self._payload

    class FakeSession:
        def __init__(self):
            self.headers = {}
        def get(self, url, timeout):
            if "GetInstrumentSearch" in url:
                return FakeResponse({"instrumentSearch": [{
                    "lVal18AFC": "سیلور", "lastDate": 1, "insCode": "18156575395080321"
                }]})
            return FakeResponse({"closingPriceDaily": [{
                "dEven": 20261125, "hEven": 175959, "priceFirst": 11470,
                "priceMax": 11600, "priceMin": 11000, "pClosing": 11331,
                "qTotCap": 1000000, "qTotTran5J": 100000, "zTotTran": 100,
                "priceYesterday": 11532, "pDrCotVal": 11246,
            }]})

    history = adapter.Ticker("سیلور", session=FakeSession()).history

    assert "last_trade_at" in history.columns
    assert str(history.iloc[0]["last_trade_at"]).endswith("+03:30")
    assert history.iloc[0]["last_trade_time"] == "17:59:59"


def test_yfinance_multiindex_download_columns_are_normalized(monkeypatch):
    import types
    data_fetcher = _load_android_module(
        "_nova_yfinance_multiindex_test", "data_fetcher.py"
    )
    index = pd.DatetimeIndex(["2026-11-27", "2026-11-28"], name="Date")
    columns = pd.MultiIndex.from_tuples([
        ("Open", "DX-Y.NYB"), ("High", "DX-Y.NYB"),
        ("Low", "DX-Y.NYB"), ("Close", "DX-Y.NYB"),
        ("Volume", "DX-Y.NYB"),
    ])
    raw = pd.DataFrame(
        [[100, 101, 99, 100.5, 1000], [100.5, 102, 100, 101.5, 1200]],
        index=index, columns=columns
    )
    fake_yf = types.ModuleType("yfinance")
    fake_yf.download = lambda *args, **kwargs: raw.copy()
    monkeypatch.setitem(sys.modules, "yfinance", fake_yf)

    result = data_fetcher.fetch_stock_or_forex("DX-Y.NYB")

    assert list(result.columns) == ["date", "open", "high", "low", "close", "volume"]
    assert len(result) == 2
    assert result["close"].iloc[-1] == 101.5



def test_tsetmc_watchlist_quote_prefers_current_quote_over_history(monkeypatch):
    watchlist = _load_android_module(
        "_nova_tsetmc_live_quote_watchlist_test", "watchlist_analysis.py"
    )
    frame = pd.DataFrame([{
        "date": pd.Timestamp("2026-11-25", tz="UTC"),
        "last_trade_at": "2026-11-25T14:29:59+00:00",
        "last_trade_time": "17:59:59",
        "open": 690000.0, "high": 705000.0, "low": 686000.0,
        "close": 689188.0, "volume": 1000.0,
    }])
    monkeypatch.setattr(
        watchlist, "fetch_tse_latest_quote",
        lambda symbol: {
            "symbol": symbol, "price": 725500.0, "unit": "ریال",
            "provider": "TSETMC /ClosingPrice/GetClosingPriceInfo",
            "updated_at": "2026-11-28T08:35:30+00:00",
            "last_trade_at": "2026-11-28T12:05:30+03:30",
            "last_trade_time": "12:05:30",
            "age_seconds": 60.0, "is_live_quote": True,
            "day_change_pct": 1.8,
        },
    )

    price, quote = watchlist._tsetmc_price_quote(frame, "عیار")

    assert price == 725500.0
    assert quote["is_live_quote"] is True
    assert quote["provider"] == "TSETMC /ClosingPrice/GetClosingPriceInfo"
    assert quote["last_trade_time"] == "12:05:30"
    assert quote["timestamp_status"] == "verified"
    assert quote["timestamp_source"] == "TSETMC /ClosingPrice/GetClosingPriceInfo"


def test_tsetmc_old_trade_timestamp_blocks_research_buy_recommendation(monkeypatch):
    watchlist = _load_android_module(
        "_nova_stale_tsetmc_research_test", "watchlist_analysis.py"
    )
    factors = _load_android_module(
        "_nova_stale_tsetmc_factor_test", "multi_factor.py"
    )
    report = factors.AnalysisReport(symbol="عیار (طلا)")
    report.data_quality = 0.95
    report.add(factors.FactorResult("روند تکنیکال", 0.9, 1.0, "trend", {"quality": 1.0}))
    signal = watchlist._build_internal_research_signal(
        report, {"results": [], "count": 0},
        data_quality=0.95, price_age_seconds=36 * 3600,
    )

    assert signal["recommendation"] == "WAIT"
    assert "market_price_older_than_24_hours" in signal["limitations"]


def test_yfinance_multiindex_columns_are_normalized_for_macro_feeds(monkeypatch):
    """Current yfinance versions can return (field, ticker) MultiIndex columns."""
    from types import SimpleNamespace

    data_fetcher = _load_android_module(
        "_nova_yfinance_multiindex_test", "data_fetcher.py"
    )
    dates = pd.date_range("2026-11-24", periods=3, freq="D")
    frame = pd.DataFrame(
        [
            [100, 101, 99, 100.5, 1000],
            [101, 102, 100, 101.5, 1200],
            [102, 103, 101, 102.5, 1400],
        ],
        index=dates,
        columns=pd.MultiIndex.from_tuples(
            [(name, "DX-Y.NYB") for name in ("Open", "High", "Low", "Close", "Volume")]
        ),
    )
    fake_yfinance = SimpleNamespace(download=lambda *args, **kwargs: frame)
    monkeypatch.setitem(sys.modules, "yfinance", fake_yfinance)

    result = data_fetcher.fetch_stock_or_forex("DX-Y.NYB", period="1mo", interval="1d")

    assert list(result.columns) == ["date", "open", "high", "low", "close", "volume"]
    assert len(result) == 3
    assert float(result["close"].iloc[-1]) == 102.5


def test_nobitex_trade_adapter_exposes_exchange_timestamp(monkeypatch):
    """Never label a stats request's local receipt time as the exchange trade time."""
    data_fetcher = _load_android_module(
        "_nova_nobitex_trade_timestamp_test", "data_fetcher.py"
    )
    latest_ms = 1795861200000

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "status": "ok",
                "trades": [
                    {"time": latest_ms - 60000, "price": "100", "amount": "0.1", "type": "buy"},
                    {"time": latest_ms, "price": "101", "amount": "0.2", "type": "sell"},
                ],
            }

    monkeypatch.setattr(data_fetcher, "get_with_retry", lambda *args, **kwargs: FakeResponse())

    result = data_fetcher.fetch_nobitex_trades("BTCIRT")

    expected = pd.to_datetime(latest_ms, unit="ms", utc=True).isoformat()
    assert result["last_trade_at"] == expected
    assert result["latest_trade_time_ms"] == latest_ms



def test_internal_research_signal_allows_qualified_chart_direction_with_partial_coverage():
    from types import SimpleNamespace
    watchlist = _load_android_module(
        "_nova_signal_provenance_test", "watchlist_analysis.py"
    )
    factors = _load_android_module(
        "_nova_signal_provenance_factors_test", "multi_factor.py"
    )
    chart_only = factors.AnalysisReport(symbol="BTC")
    chart_only.data_quality = 0.95
    chart_only.add(factors.FactorResult(
        "روند تکنیکال", 0.9, 1.0, "trend",
        {"quality": 1.0, "source": "Nobitex OHLCV", "provider": "Nobitex"}
    ))
    result = watchlist._build_internal_research_signal(
        chart_only, {"results": [], "count": 0},
        data_quality=0.95, price_age_seconds=30,
    )

    assert result["recommendation"] == "BUY"
    assert result["evidence_coverage"] == 0.60
    assert result["full_context_coverage_target"] == 0.75
    assert result["signal_scope"] == "chart_led_partial_context"
    assert result["directional_strength_pct"] == 90.0
    assert result["evidence_strength_pct"] == 54.0
    assert result["evidence_confidence_pct"] == 57.0
    assert result["label"] == "تمایل صعودی محدود · پوشش پژوهش ناقص"
    assert result["evidence_components"][0]["name"] == "روند تکنیکال"
    assert result["evidence_components"][0]["provider"] == "Nobitex"
    assert "partial_evidence_coverage" in result["limitations"]



def test_internal_research_signal_excludes_low_quality_news_from_coverage():
    watchlist = _load_android_module(
        "_nova_low_quality_news_coverage_test", "watchlist_analysis.py"
    )
    factors = _load_android_module(
        "_nova_low_quality_news_factors_test", "multi_factor.py"
    )
    report = factors.AnalysisReport(symbol="BTC/Nobitex")
    report.data_quality = 0.95
    report.add(factors.FactorResult(
        "روند تکنیکال", 0.8, 1.0, "trend", {"quality": 1.0}
    ))
    report.add(factors.FactorResult(
        "اخبار/احساسات بازار", 0.9, 1.0, "news",
        {"quality": 0.05, "news": {"article_count": 1}}
    ))

    signal = watchlist._build_internal_research_signal(
        report, {"results": [], "count": 0},
        data_quality=0.95, price_age_seconds=30,
    )

    assert signal["recommendation"] == "BUY"
    assert signal["news_score"] is None
    assert signal["evidence_coverage"] == 0.60
    assert signal["signal_scope"] == "chart_led_partial_context"
    assert signal["evidence_strength_pct"] == 48.0
    news_component = next(x for x in signal["evidence_components"] if x["kind"] == "news")
    assert news_component["included_in_score"] is False
    assert news_component["effective_weight"] == 0.0
    assert "news_unavailable_or_low_quality" in signal["limitations"]
    assert "partial_evidence_coverage" in signal["limitations"]

def test_internal_research_signal_web_evidence_is_asset_specific_and_cited():
    from types import SimpleNamespace
    watchlist = _load_android_module(
        "_nova_signal_web_provenance_test", "watchlist_analysis.py"
    )
    factors = _load_android_module(
        "_nova_signal_web_provenance_factors_test", "multi_factor.py"
    )
    report = factors.AnalysisReport(symbol="BTC")
    report.data_quality = 0.95
    report.add(factors.FactorResult("روند تکنیکال", 0.5, 1.0, "trend", {"quality": 1.0}))
    result = watchlist._build_internal_research_signal(
        report,
        {"results": [{
            "title": "Bitcoin market update",
            "description": "Bitcoin demand improves",
            "url": "https://research.example/btc",
            "source": "Research Desk",
            "published_at": "2026-11-28T10:00:00Z",
        }], "asset": "BTC"},
        data_quality=0.95, price_age_seconds=30,
    )

    assert result["web_evidence"][0]["url"] == "https://research.example/btc"
    assert result["web_evidence"][0]["source"] == "Research Desk"
    assert result["web_asset"] == "BTC"


def test_binance_quote_uses_actual_recent_trade_time_not_24h_close_time(monkeypatch):
    data_fetcher = _load_android_module(
        "_nova_binance_recent_trade_timestamp_test", "data_fetcher.py"
    )
    now_ms = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)

    class FakeResponse:
        def raise_for_status(self):
            return None
        def json(self):
            # Deliberately unsorted: the latest event time must win.
            return [
                {"id": 10, "price": "89999.0", "time": now_ms - 5000},
                {"id": 12, "price": "90002.5", "time": now_ms - 1000},
                {"id": 11, "price": "90001.0", "time": now_ms - 3000},
            ]

    calls = []
    def fake_get(url, *, params, timeout):
        calls.append((url, params, timeout))
        return FakeResponse()

    monkeypatch.setattr(data_fetcher.requests, "get", fake_get)
    result = data_fetcher.fetch_crypto_ticker("BTC/USDT", "binance")

    assert calls == [(
        "https://data-api.binance.vision/api/v3/trades",
        {"symbol": "BTCUSDT", "limit": 1},
        12,
    )]
    assert result["price"] == 90002.5
    assert result["last_trade_at"] == pd.to_datetime(
        now_ms - 1000, unit="ms", utc=True
    ).isoformat()
    assert result["timestamp_source"] == "GET /api/v3/trades.time"
    assert result["provider"] == "Binance public recent trades"
    assert result["unit"] == "USDT"


def test_binance_quote_rejects_recent_trade_without_valid_exchange_time(monkeypatch):
    data_fetcher = _load_android_module(
        "_nova_binance_invalid_recent_trade_test", "data_fetcher.py"
    )

    class FakeResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return [{"price": "90000.0", "closeTime": 1795861200000}]

    monkeypatch.setattr(data_fetcher.requests, "get", lambda *a, **k: FakeResponse())
    with pytest.raises(ValueError, match="no valid timestamped trade"):
        data_fetcher.fetch_crypto_ticker("BTC/USDT", "binance")


def test_nobitex_quote_does_not_claim_live_when_exchange_trade_time_is_missing(monkeypatch):
    watchlist = _load_android_module(
        "_nova_nobitex_quote_timestamp_quality_test", "watchlist_analysis.py"
    )
    monkeypatch.setattr(watchlist, "fetch_nobitex_stats", lambda *a, **k: {
        "latest_price": 100000000, "day_change_pct": 1.0,
        "day_low": 99000000, "day_high": 101000000,
    })
    monkeypatch.setattr(
        watchlist, "fetch_nobitex_trades",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("trades endpoint unavailable")),
    )
    monkeypatch.setattr(
        watchlist, "fetch_crypto_ticker",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Binance unavailable")),
    )

    price, quote = watchlist._latest_crypto_quote("BTC", 9000000)

    assert price == 10000000.0
    assert quote["is_live_quote"] is False
    assert quote["last_trade_at"] is None
    assert quote["timestamp_status"] == "unverified"


def test_nobitex_quote_uses_fresh_binance_when_trade_timestamp_is_missing(monkeypatch):
    watchlist = _load_android_module(
        "_nova_nobitex_binance_fallback_missing_time_test", "watchlist_analysis.py"
    )
    now = pd.Timestamp.now(tz="UTC")
    monkeypatch.setattr(watchlist, "fetch_nobitex_stats", lambda *a, **k: {
        "latest_price": 100000000, "day_change_pct": 1.0,
        "day_low": 99000000, "day_high": 101000000,
    })
    monkeypatch.setattr(
        watchlist, "fetch_nobitex_trades",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("trades endpoint unavailable")),
    )
    monkeypatch.setattr(watchlist, "fetch_crypto_ticker", lambda *a, **k: {
        "price": 90000.0, "last_trade_at": (now - pd.Timedelta(seconds=20)).isoformat(),
        "timestamp_source": "exchange_last_trade", "provider": "Binance public ticker",
    })

    price, quote = watchlist._latest_crypto_quote("BTC", 9000000)

    assert price == 90000.0
    assert quote["unit"] == "USDT"
    assert quote["provider"] == "Binance public ticker"
    assert quote["timestamp_status"] == "verified"
    assert quote["is_live_quote"] is True
    assert "Nobitex trade timestamp" in quote["fallback_reason"]


def test_stale_binance_does_not_replace_unverified_but_available_nobitex_quote(monkeypatch):
    watchlist = _load_android_module(
        "_nova_nobitex_binance_fallback_stale_test", "watchlist_analysis.py"
    )
    stale = pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=48)
    monkeypatch.setattr(watchlist, "fetch_nobitex_stats", lambda *a, **k: {
        "latest_price": 100000000, "day_change_pct": 1.0,
        "day_low": 99000000, "day_high": 101000000,
    })
    monkeypatch.setattr(
        watchlist, "fetch_nobitex_trades",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("trades endpoint unavailable")),
    )
    monkeypatch.setattr(watchlist, "fetch_crypto_ticker", lambda *a, **k: {
        "price": 90000.0, "last_trade_at": stale.isoformat(),
        "timestamp_source": "exchange_last_trade", "provider": "Binance public ticker",
    })

    price, quote = watchlist._latest_crypto_quote("BTC", 9000000)

    assert price == 10000000.0
    assert quote["unit"] == "تومان"
    assert quote["timestamp_status"] == "unverified"
    assert quote["is_live_quote"] is False
    assert "Binance ticker timestamp is stale" in quote["fallback_reason"]


def test_stale_nobitex_quote_prefers_fresh_binance_timestamped_ticker(monkeypatch):
    watchlist = _load_android_module(
        "_nova_stale_nobitex_fresh_binance_fallback_test", "watchlist_analysis.py"
    )
    stale = pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=36)
    now = pd.Timestamp.now(tz="UTC")
    monkeypatch.setattr(watchlist, "fetch_nobitex_stats", lambda *a, **k: {
        "latest_price": 100000000, "day_change_pct": 1.0,
        "day_low": 99000000, "day_high": 101000000,
    })
    monkeypatch.setattr(watchlist, "fetch_nobitex_trades", lambda *a, **k: {
        "last_trade_at": stale.isoformat()
    })
    monkeypatch.setattr(watchlist, "fetch_crypto_ticker", lambda *a, **k: {
        "price": 91000.0, "last_trade_at": (now - pd.Timedelta(seconds=10)).isoformat(),
        "timestamp_source": "exchange_last_trade", "provider": "Binance public ticker",
    })

    price, quote = watchlist._latest_crypto_quote("ETH", 4000.0)

    assert price == 91000.0
    assert quote["unit"] == "USDT"
    assert quote["timestamp_status"] == "verified"
    assert quote["is_live_quote"] is True
    assert "Nobitex trade timestamp is stale" in quote["fallback_reason"]


def test_nobitex_trade_timestamp_survives_payload_without_amount_field(monkeypatch):
    """Timestamp extraction must not depend on a provider-specific trade-size key."""
    data_fetcher = _load_android_module(
        "_nova_nobitex_trade_volume_alias_test", "data_fetcher.py"
    )
    latest_ms = 1795861200000

    class FakeResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return {
                "status": "ok",
                "trades": [
                    {"time": latest_ms - 1000, "price": "100", "volume": "0.2", "type": "buy"},
                    {"time": latest_ms, "price": "101", "quantity": "0.3", "type": "sell"},
                    {"time": latest_ms + 1000, "price": "102", "type": "buy"},
                ],
            }

    monkeypatch.setattr(data_fetcher, "get_with_retry", lambda *a, **k: FakeResponse())
    result = data_fetcher.fetch_nobitex_trades("BTCIRT")

    assert result["last_trade_at"] == pd.to_datetime(
        latest_ms + 1000, unit="ms", utc=True
    ).isoformat()
    assert result["buy_volume"] == pytest.approx(0.2)
    assert result["sell_volume"] == pytest.approx(0.3)

def test_four_asset_gate_does_not_block_on_optional_macro_feeds():
    from watchlist_analysis import _full_decision_evidence_gate
    from types import SimpleNamespace

    reports = [
        (SimpleNamespace(symbol=symbol), 100.0)
        for symbol in ("عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "ETH/Nobitex")
    ]

    result = _full_decision_evidence_gate(
        use_synthetic=False,
        use_news=True,
        use_ai=False,
        use_orderbook=True,
        reports=reports,
        fx=None,
        usd=None,
    )

    assert result["ok"] is True
    assert "macro_fx_missing" in result.get("optional_missing", [])


def test_internal_research_signal_combines_chart_news_and_web_without_claiming_probability():
    from types import SimpleNamespace
    watchlist = _load_android_module(
        "_nova_combined_research_signal_test", "watchlist_analysis.py"
    )
    FactorResult = _load_android_module(
        "_nova_combined_research_signal_factors_test", "multi_factor.py"
    ).FactorResult
    report = SimpleNamespace(
        symbol="BTC",
        factors=[
            FactorResult("روند تکنیکال", 0.8, 1.0, "trend", {"quality": 1.0}),
            FactorResult("اخبار طلا", 0.7, 1.0, "news", {"quality": 1.0}),
        ],
        data_quality=0.95,
    )

    signal = watchlist._build_internal_research_signal(
        report,
        {"asset": "BTC", "results": [
            {"title": "Bitcoin market rally and bullish momentum",
             "description": "BTC price rises with spot ETF inflows and trading volume",
             "url": "https://research.example/btc", "source": "Research Desk",
             "published_at": "2026-11-28T12:00:00Z"},
        ]},
        data_quality=0.95,
        price_age_seconds=60,
    )

    assert signal["recommendation"] == "BUY"
    assert signal["chart_score"] == 0.8
    assert signal["news_score"] == 0.7
    assert signal["web_score"] is not None
    assert signal["is_probability"] is False


def test_partial_watchlist_report_explains_missing_asset_provider_error(monkeypatch):
    """A partial result must retain actionable cause details even when some asset cards render."""
    from types import SimpleNamespace

    watchlist = _load_android_module("watchlist_analysis", "watchlist_analysis.py")
    services = _load_android_module("nova_services", "nova_services.py")
    report = SimpleNamespace(symbol="BTC/Nobitex")
    diagnostics = {
        "market_errors": [{
            "provider": "TSETMC · صندوق سیلور",
            "error": "HTTPError: 403 Client Error: Forbidden",
        }],
        "macro_errors": [{
            "provider": "USDTIRT",
            "error": "HTTPError: 403 Client Error: Forbidden",
        }],
        "provider_fallbacks": [],
        "ai_errors": [],
    }
    monkeypatch.setattr(
        watchlist, "analyze_watchlist",
        lambda **kwargs: ([(report, 100.0)], {"_diagnostics": diagnostics}),
    )
    monkeypatch.setattr(
        services, "_serialize_report",
        lambda item, price, journal_ids: {
            "symbol": item.symbol, "data_quality": 0.8,
            "factor_summary": {"total": 0, "active": 0},
            "probability_model": {"fitted": False, "calibrated": False},
            "final_decision": {},
        },
    )

    result = services.run_watchlist_analysis(
        synthetic=False, use_news=False, use_ai=False,
        use_orderbook=False, record_to_journal=False,
    )

    assert result["complete_watchlist"] is False
    assert result["asset_count"] == 1
    assert result["data_readiness"]["status"] == "PARTIAL"
    assert result["data_readiness"]["received_assets"] == 1
    assert result["data_readiness"]["missing_assets"] == ["عیار", "سیلور", "ETH"]
    assert result["data_readiness"]["blocking_errors"][0]["provider"] == "TSETMC · صندوق سیلور"
    assert "TSETMC" in result["note"]
    assert "403" in result["note"]
    # Optional macro failures must not be mislabeled as a second missing core asset.
    assert result["data_readiness"]["optional_errors"]["macro"][0]["provider"] == "USDTIRT"


def test_complete_watchlist_keeps_optional_macro_errors_non_blocking(monkeypatch):
    """A complete four-asset report stays complete when only optional FX context is unavailable."""
    from types import SimpleNamespace

    watchlist = _load_android_module("watchlist_analysis", "watchlist_analysis.py")
    services = _load_android_module("nova_services", "nova_services.py")
    symbols = ("عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "ETH/Nobitex")
    reports = [(SimpleNamespace(symbol=symbol), 100.0) for symbol in symbols]
    diagnostics = {
        "market_errors": [],
        "macro_errors": [{"provider": "USDTIRT", "error": "HTTPError: 403 Forbidden"}],
        "provider_fallbacks": [],
        "ai_errors": [],
    }
    monkeypatch.setattr(
        watchlist, "analyze_watchlist",
        lambda **kwargs: (reports, {"_diagnostics": diagnostics}),
    )
    monkeypatch.setattr(
        services, "_serialize_report",
        lambda item, price, journal_ids: {
            "symbol": item.symbol, "data_quality": 0.8,
            "factor_summary": {"total": 0, "active": 0},
            "probability_model": {"fitted": False, "calibrated": False},
            "final_decision": {},
        },
    )

    result = services.run_watchlist_analysis(
        synthetic=False, use_news=False, use_ai=False,
        use_orderbook=False, record_to_journal=False,
    )

    assert result["complete_watchlist"] is True
    assert result["data_readiness"]["status"] == "COMPLETE"
    assert result["data_readiness"]["blocking_errors"] == []
    assert result["data_readiness"]["optional_errors"]["macro"][0]["provider"] == "USDTIRT"
    assert "گزارش کامل است" in result["data_readiness"]["message"]


def test_short_history_factors_are_excluded_instead_of_counted_as_neutral_evidence():
    """Missing lookback data must not dilute valid chart evidence or appear as a usable zero score."""
    from types import SimpleNamespace

    factors = _load_android_module(
        "_nova_factor_short_history_test", "multi_factor.py"
    )
    watchlist = _load_android_module(
        "_nova_factor_short_history_watchlist_test", "watchlist_analysis.py"
    )
    short_history = pd.DataFrame({
        "date": pd.date_range("2026-11-20", periods=8, freq="D", tz="UTC"),
        "close": [100.0, 101.0, 102.0, 103.0, 102.0, 104.0, 105.0, 106.0],
    })

    short_momentum = factors.momentum_factor(short_history, lookback=20)
    short_inverse_momentum = factors.inverse_momentum_factor(short_history, lookback=20)

    for item in (short_momentum, short_inverse_momentum):
        assert item.weight == 0.0
        assert item.metadata["quality"] == 0.0
        assert item.metadata["status"] == "insufficient_data"
        assert item.metadata["available_samples"] == 8
        assert item.metadata["required_samples"] == 21

    valid_chart = factors.FactorResult(
        "ساختار روند معتبر", 0.8, 1.0, "valid chart evidence",
        {"quality": 1.0, "provider": "test source"},
    )
    report = SimpleNamespace(
        symbol="BTC",
        factors=[short_momentum, short_inverse_momentum, valid_chart],
        data_quality=0.95,
    )
    signal = watchlist._build_internal_research_signal(
        report, {"asset": "BTC", "results": []},
        data_quality=0.95, price_age_seconds=30,
    )

    assert signal["chart_score"] == 0.8
    # Zero-weight unavailable factors must not appear as valid neutral evidence.
    included_names = {item["name"] for item in signal["evidence_components"]}
    assert short_momentum.name not in included_names
    assert short_inverse_momentum.name not in included_names

def test_news_event_score_excludes_generic_unrelated_headlines():
    news = _load_android_module("_nova_economic_news_relevance_test", "news_analyzer.py")
    frame = pd.DataFrame([
        {"title":"Celebrity announces new movie", "description":"Entertainment news",
         "published_at":"2026-11-28T10:00:00Z","source":"Reuters","url":"https://example.com/a"},
        {"title":"Federal Reserve signals interest rate outlook for inflation and gold",
         "description":"Markets price in a rate decision that could affect bullion demand",
         "published_at":"2026-11-28T10:00:00Z","source":"Reuters","url":"https://example.com/b"},
    ])
    result = news.news_event_score(frame, target="gold")
    assert result["article_count"] == 1
    assert result["filtered_out"] >= 1
    assert result["articles"][0]["relevance"] > 0


def test_missing_optional_web_and_news_does_not_silence_chart_direction():
    watchlist = _load_android_module("_nova_partial_evidence_watchlist_test", "watchlist_analysis.py")
    from types import SimpleNamespace
    report = SimpleNamespace(symbol="BTC", factors=[
        SimpleNamespace(name="Trend",score=0.5,weight=2.0,detail="trend up",
                       metadata={"quality":0.9,"provider":"chart"}),
    ],data_quality=0.9,metadata={})
    signal=watchlist._build_internal_research_signal(report,{"asset":"BTC","results":[]},
        data_quality=0.9,price_age_seconds=30,price_timestamp_status="verified")
    assert signal["recommendation"] == "BUY"
    assert "partial_evidence_coverage" in signal["limitations"]
    assert signal["evidence_coverage"] < signal["minimum_directional_coverage"]



def test_android_dual_quote_crypto_analysis_prefers_usdt_history():
    """The on-device watchlist must analyze USDT candles and retain IRT as a separate quote."""
    watchlist = _load_android_module(
        "_nova_dual_quote_watchlist_selection_test", "watchlist_analysis.py"
    )
    usdt = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=40, freq="D", tz="UTC"),
                         "close": [100.0 + i for i in range(40)]})
    irt = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=40, freq="D", tz="UTC"),
                        "close": [300_000.0 + 1_000.0 * i for i in range(40)]})

    analysis, local_quote, quote_code = watchlist._crypto_analysis_series(usdt, irt)
    assert analysis is usdt
    assert local_quote is irt
    assert quote_code == "USDT"

    fallback_analysis, fallback_local, fallback_code = watchlist._crypto_analysis_series(None, irt)
    assert fallback_analysis is irt
    assert fallback_local is None
    assert fallback_code == "IRT"


def test_android_crypto_fx_references_do_not_change_directional_factor_score():
    """Identical FX movement must not add the same directional vote to BTC and ETH USDT analysis."""
    engine = _load_android_module(
        "_nova_crypto_fx_context_only_test", "multi_factor.py"
    )
    dates = pd.date_range("2026-01-01", periods=100, freq="D", tz="UTC")
    base_close = [100.0 + i * 0.35 + (i % 6) * 0.12 for i in range(100)]

    def frame(close):
        return pd.DataFrame({
            "date": dates, "open": close,
            "high": [value * 1.01 for value in close],
            "low": [value * 0.99 for value in close],
            "close": close,
            "volume": [1000.0 + (i % 9) * 25.0 for i in range(100)],
        })

    price = frame(base_close)
    usdt_irt = frame([280_000.0 + i * 350.0 for i in range(100)])
    usd_free = frame([275_000.0 + i * 300.0 for i in range(100)])

    without_fx = engine.analyze_crypto("BTC/Nobitex", price, use_news=False)
    with_fx = engine.analyze_crypto(
        "BTC/Nobitex", price, use_news=False,
        usd_free_market_df=usd_free, usdt_irt_reference_df=usdt_irt,
    )
    names = {item.name for item in with_fx.factors}
    assert "افت ارزش ریال (تتر)" not in names
    assert "روند دلار آزاد بازار ایران" not in names
    assert with_fx.final_score == without_fx.final_score
    assert with_fx.metadata["currency_context"]["directional_influence"] is False
    assert with_fx.metadata["currency_context"]["usdt_irt"]["available"] is True


def test_android_cross_market_alignment_normalizes_mixed_datetime_resolutions(monkeypatch):
    """Normalize Pandas timestamp resolutions before point-in-time merge_asof."""
    android_data_fetcher = _load_android_module(
        "_nova_mixed_timestamp_fetcher_test", "data_fetcher.py"
    )
    android_multi_factor = _load_android_module(
        "_nova_mixed_timestamp_factor_test", "multi_factor.py"
    )
    dates_ns = pd.date_range("2026-01-01", periods=60, freq="D", tz="UTC").astype("datetime64[ns, UTC]")
    dates_us = dates_ns.astype("datetime64[us, UTC]")
    fund = pd.DataFrame({"date": dates_ns, "close": [100.0 + i * 0.2 for i in range(60)]})
    metal = pd.DataFrame({"date": dates_us, "close": [200.0 + i * 0.1 for i in range(60)]})

    aligned = android_data_fetcher.align_time_series({"fund": fund, "global": metal}, tolerance="1D")
    assert len(aligned["fund"]) == 60
    assert len(aligned["global"]) == 60
    assert str(aligned["fund"]["date"].dtype) == "datetime64[ns, UTC]"
    assert str(aligned["global"]["date"].dtype) == "datetime64[ns, UTC]"

    import sys
    monkeypatch.setitem(sys.modules, "data_fetcher", android_data_fetcher)
    factors = android_multi_factor.relative_strength_factor(fund, metal, lookback=20)
    assert factors.metadata["alignment"] == "strict"
    assert factors.weight == 1.0



def test_android_research_factor_source_lineage_is_asset_specific():
    """Gold/silver context factors must not all inherit the TSETMC fund label."""
    from types import SimpleNamespace

    watchlist = _load_android_module(
        "_nova_factor_source_lineage_test", "watchlist_analysis.py"
    )
    factors = [
        SimpleNamespace(name="تکنیکال خودِ نماد", score=0.2, weight=1.0, detail="fund trend", metadata={"quality": 1.0}),
        SimpleNamespace(name="مومنتوم فلز جهانی", score=0.3, weight=1.0, detail="global gold", metadata={"quality": 1.0}),
        SimpleNamespace(name="قدرت دلار (DXY)", score=-0.1, weight=1.0, detail="DXY down", metadata={"quality": 1.0}),
        SimpleNamespace(name="افت ارزش ریال (تتر)", score=0.4, weight=1.0, detail="USDT/IRT", metadata={"quality": 1.0}),
        SimpleNamespace(name="روند دلار آزاد بازار ایران", score=0.5, weight=1.0, detail="free USD", metadata={"quality": 1.0}),
    ]
    report = SimpleNamespace(
        symbol="عیار (طلا)", factors=factors, data_quality=0.95,
        metadata={"data_sources": {
            "fund": "TSETMC",
            "global_metal": "Yahoo Finance · GC=F",
            "usd_index": "Yahoo Finance · DXY",
            "usdt_irt": "NerkhAra daily history + Bitpin",
            "usd_free_market_irt": "NerkhAra / Tabloo TGJU",
        }},
    )
    signal = watchlist._build_internal_research_signal(report, {"asset": "عیار", "results": []})
    providers = {item["name"]: item["provider"] for item in signal["evidence_components"]}
    assert providers["تکنیکال خودِ نماد"] == "TSETMC"
    assert providers["مومنتوم فلز جهانی"] == "Yahoo Finance · GC=F"
    assert providers["قدرت دلار (DXY)"] == "Yahoo Finance · DXY"
    assert providers["افت ارزش ریال (تتر)"] == "NerkhAra daily history + Bitpin"
    assert providers["روند دلار آزاد بازار ایران"] == "NerkhAra / Tabloo TGJU"


def test_android_shared_fund_macro_path_includes_free_market_usd_for_silver():
    """The shared fund path passes independent USD-free-market history to silver."""
    watchlist = _load_android_module(
        "_nova_shared_fund_macro_test", "watchlist_analysis.py"
    )
    from data_fetcher import generate_synthetic_data

    fund = generate_synthetic_data(90, seed=911, start_price=30000)
    metal = generate_synthetic_data(90, seed=912, start_price=25)
    dxy = generate_synthetic_data(90, seed=913, start_price=100)
    usdt = generate_synthetic_data(90, seed=914, start_price=300000)
    free_usd = generate_synthetic_data(90, seed=915, start_price=301000)
    report = watchlist._analyze_fund_with_macro_context(
        "سیلور (نقره)", fund, metal, dxy, usdt, False,
        as_of=fund["date"].iloc[-1], horizon_days=7, usd_free_market_df=free_usd,
    )
    free_usd_factor = next(
        factor for factor in report.factors
        if factor.name == "روند دلار آزاد بازار ایران"
    )
    assert free_usd_factor.weight > 0
    assert free_usd_factor.metadata["source_role"] == "iran_free_market_usd"


def test_android_bridge_smoke_modules_resolve_from_bundled_android_directory():
    """The CI bridge test must not silently import same-named desktop modules."""
    import importlib

    for module_name in ("data_fetcher", "multi_factor", "watchlist_analysis", "nova_services", "android_bridge"):
        module = importlib.import_module(module_name)
        assert Path(module.__file__).resolve().parent == PYTHON_DIR.resolve(), (
            f"{module_name} imported from {module.__file__}, expected {PYTHON_DIR}"
        )


def test_android_ui_never_shows_research_bias_as_final_trade_decision():
    """The risk-gated decision must be the single primary action card."""
    source_path = Path(__file__).parent / "android" / "app" / "src" / "main" / "java" / "com" / "mohsen" / "nova" / "MainActivity.kt"
    source = source_path.read_text(encoding="utf-8")
    assert source.index("DecisionReportCard(decision, gate)") < source.index("ResearchStanceCard(research")
    assert source.count("DecisionReportCard(decision, gate)") == 1
    assert "خرید آزمایشی" not in source and "فروش آزمایشی" not in source
    assert "جهت پژوهشی پیش از کنترل ریسک · غیر اجرایی" in source
    assert "height(42.dp)" in source and "height(56.dp)" in source and "height(70.dp)" in source
    assert "آخرین کندل · USDT" in source
    assert "مجوز تصمیم نهایی صادر نشد" not in source
    assert "صبر / عدم اقدام" in source
    assert "humanAgreement(" in source and "humanVolatility(" in source
    assert "not_fitted" in source and "partial" in source and "normal" in source
    assert "احتمال سود یا تضمین بازده نیستند" in source
    assert "blocked:evidence_gate" in source
    assert "مدل احتمالاتیِ تأییدشده ثبت نشده است" in source
    assert "آموزش خودکار پس‌زمینه در تحلیل عادی اجرا نمی‌شود" in source
    assert "گرایش صعودی" in source and "گرایش نزولی" in source
    assert "multi_factor_directional_evidence" in source
    assert "blocked:directional_evidence_insufficient" in source
    assert "نمونهٔ خارج از آموزش برای اعتبارسنجی مدل کافی نیست" in source
    assert "مدل برآورد سودآوری هنوز کالیبره نشده است" in source

def test_android_watchlist_validation_requires_exact_unique_asset_identities():
    """Four rows must represent the four distinct instruments, not substring matches."""
    from types import SimpleNamespace

    watchlist = _load_android_module(
        "_nova_exact_watchlist_identity_test", "watchlist_analysis.py"
    )

    def rows(symbols):
        return [(SimpleNamespace(symbol=symbol), 1.0) for symbol in symbols]

    valid = watchlist.validate_required_assets(rows([
        "عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "ETH/Nobitex",
    ]))
    assert valid["ok"] is True
    assert valid["matched_assets"] == {
        "BTC": 1, "ETH": 1, "سیلور": 1, "عیار": 1,
    }

    duplicate = watchlist.validate_required_assets(rows([
        "عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "BTC/Binance",
    ]))
    assert duplicate["ok"] is False
    assert duplicate["missing"] == ["ETH"]
    assert duplicate["duplicate_assets"] == {"BTC": 2}

    substring_lookalike = watchlist.validate_required_assets(rows([
        "عیار (طلا)", "سیلور (نقره)", "XBTC/USDT", "ETH/Nobitex",
    ]))
    assert substring_lookalike["ok"] is False
    assert substring_lookalike["missing"] == ["BTC"]
    assert substring_lookalike["unknown_symbols"] == ["XBTC/USDT"]


def test_android_evidence_gate_rejects_duplicate_fourth_asset():
    """A four-row input with a repeated instrument must not be decision-ready."""
    from types import SimpleNamespace

    watchlist = _load_android_module(
        "_nova_exact_watchlist_gate_test", "watchlist_analysis.py"
    )
    reports = [
        (SimpleNamespace(symbol=symbol), 1.0)
        for symbol in ("عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "BTC/Binance")
    ]
    result = watchlist._full_decision_evidence_gate(
        use_synthetic=False,
        use_news=False,
        use_ai=False,
        use_orderbook=False,
        reports=reports,
        fx=object(),
        usd=object(),
    )
    assert result["ok"] is False
    assert result["reasons"] == ["four_asset_reports_incomplete"]
    assert result["asset_validation"]["duplicate_assets"] == {"BTC": 2}


def _load_root_watchlist_module(module_name: str):
    """Load the Desktop/root watchlist module without Android sys.path shadowing."""
    root_dir = Path(__file__).parent.resolve()
    android_dir = str(PYTHON_DIR.resolve())
    original_path = list(sys.path)
    try:
        sys.path[:] = [str(root_dir)] + [p for p in sys.path if Path(p or ".").resolve() != root_dir and p != android_dir]
        target = root_dir / "watchlist_analysis.py"
        spec = importlib.util.spec_from_file_location(module_name, target)
        if spec is None or spec.loader is None:
            raise ImportError(f"Unable to load root watchlist module: {target}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path[:] = original_path


def test_root_watchlist_validation_requires_exact_unique_asset_identities():
    """Desktop validation must reject duplicate rows and substring lookalikes."""
    from types import SimpleNamespace

    watchlist = _load_root_watchlist_module("_nova_root_exact_watchlist_identity_test")

    def rows(symbols):
        return [(SimpleNamespace(symbol=symbol), 1.0) for symbol in symbols]

    valid = watchlist.validate_required_assets(rows([
        "عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "ETH/Nobitex",
    ]))
    assert valid["ok"] is True
    assert valid["matched_assets"] == {
        "BTC": 1, "ETH": 1, "سیلور": 1, "عیار": 1,
    }

    duplicate = watchlist.validate_required_assets(rows([
        "عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "BTC/Binance",
    ]))
    assert duplicate["ok"] is False
    assert duplicate["missing"] == ["ETH"]
    assert duplicate["duplicate_assets"] == {"BTC": 2}

    lookalike = watchlist.validate_required_assets(rows([
        "عیار (طلا)", "سیلور (نقره)", "XBTC/USDT", "ETH/Nobitex",
    ]))
    assert lookalike["ok"] is False
    assert lookalike["missing"] == ["BTC"]
    assert lookalike["unknown_symbols"] == ["XBTC/USDT"]


def test_root_decision_evidence_gate_rejects_duplicate_fourth_asset(monkeypatch):
    """The Desktop paper gate must block a four-row list with a duplicated symbol."""
    from types import SimpleNamespace

    watchlist = _load_root_watchlist_module("_nova_root_exact_watchlist_gate_test")
    import runtime_config

    monkeypatch.setattr(runtime_config, "DECISION_MODE", "paper")
    monkeypatch.setattr(runtime_config, "REQUIRE_FULL_DECISION_EVIDENCE", True)
    monkeypatch.setattr(runtime_config, "ALLOW_EXTERNAL_AI", False)

    reports = [
        (SimpleNamespace(symbol=symbol), 1.0)
        for symbol in ("عیار (طلا)", "سیلور (نقره)", "BTC/Nobitex", "BTC/Binance")
    ]
    result = watchlist._full_decision_evidence_gate(
        use_synthetic=False,
        use_news=True,
        use_ai=False,
        use_orderbook=True,
        reports=reports,
        fx=object(),
        usd=object(),
    )
    assert result["ok"] is False
    assert result["reasons"] == ["four_asset_reports_incomplete"]
    assert result["asset_validation"]["duplicate_assets"] == {"BTC": 2}


def _load_root_market_quality_module(module_name: str):
    root_dir = Path(__file__).parent.resolve()
    target = root_dir / "market_quality.py"
    spec = importlib.util.spec_from_file_location(module_name, target)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load root market quality module: {target}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("target", ["android", "desktop"])
def test_market_quality_rejects_future_ohlcv_after_decision_as_of(target):
    """A later bar must never look fresh in a historical/paper decision."""
    as_of = pd.Timestamp("2026-06-01T12:00:00Z")
    quality = (
        _load_android_module(f"_nova_future_quality_android_{target}", "market_quality.py")
        if target == "android"
        else _load_root_market_quality_module("_nova_future_quality_desktop")
    )
    frame = pd.DataFrame({
        # Deliberately unsorted: latest timestamp is not the last row.
        "date": [as_of + pd.Timedelta(minutes=5), as_of - pd.Timedelta(days=1)],
        "open": [100.0, 99.0],
        "high": [102.0, 101.0],
        "low": [98.0, 98.0],
        "close": [101.0, 100.0],
        "volume": [10.0, 12.0],
    })

    result = quality.evaluate_ohlcv_quality(frame, market="unknown", as_of=as_of)

    assert result.timestamp_status == "future_dated"
    assert result.future_skew_seconds == pytest.approx(300.0)
    assert result.freshness == 0.0
    assert result.timestamp_quality == 0.0
    assert result.score == 0.0


@pytest.mark.parametrize("target", ["android", "desktop"])
def test_market_quality_tolerates_only_small_provider_clock_skew(target):
    """Provider clocks up to the documented 60-second tolerance remain usable."""
    as_of = pd.Timestamp("2026-06-01T12:00:00Z")
    quality = (
        _load_android_module(f"_nova_clock_skew_android_{target}", "market_quality.py")
        if target == "android"
        else _load_root_market_quality_module("_nova_clock_skew_desktop")
    )
    frame = pd.DataFrame({
        "date": [as_of + pd.Timedelta(seconds=30)],
        "open": [100.0],
        "high": [102.0],
        "low": [98.0],
        "close": [101.0],
        "volume": [10.0],
    })

    result = quality.evaluate_ohlcv_quality(frame, market="unknown", as_of=as_of)

    assert result.timestamp_status == "within_clock_skew_tolerance"
    assert result.future_skew_seconds == pytest.approx(30.0)
    assert result.freshness == 1.0
    assert result.score > 0.0


@pytest.mark.parametrize("target", ["android", "desktop"])
def test_source_quality_rejects_future_date_and_uses_latest_timestamp(target):
    """Source metadata must flag future timestamps and never report zero age as fresh."""
    from types import SimpleNamespace

    watchlist = (
        _load_android_module(f"_nova_future_source_android_{target}", "watchlist_analysis.py")
        if target == "android"
        else _load_root_watchlist_module("_nova_future_source_desktop")
    )
    quality_module = (
        _load_android_module(f"_nova_future_source_quality_android_{target}", "market_quality.py")
        if target == "android"
        else _load_root_market_quality_module("_nova_future_source_quality_desktop")
    )
    previous_quality_module = sys.modules.get("market_quality")
    sys.modules["market_quality"] = quality_module
    as_of = pd.Timestamp("2026-06-01T12:00:00Z")
    frame = pd.DataFrame({
        "date": [as_of + pd.Timedelta(minutes=3), as_of - pd.Timedelta(days=1)],
    })
    report = SimpleNamespace(metadata={"as_of": as_of.isoformat()}, data_quality=1.0)
    try:
        watchlist._attach_source_quality(report, market="nobitex", fx_history=frame)
    finally:
        if previous_quality_module is None:
            sys.modules.pop("market_quality", None)
        else:
            sys.modules["market_quality"] = previous_quality_module

    details = report.metadata["source_quality"]["fx_history"]
    assert pd.to_datetime(details["last_timestamp"], utc=True) == as_of + pd.Timedelta(minutes=3)
    assert details["timestamp_status"] == "future_dated"
    assert details["future_skew_seconds"] == pytest.approx(180.0)
    assert details["age_seconds"] is None
    assert details["freshness_score"] == 0.0
    assert details["quality"] == 0.0
    assert details["error"] == "future_timestamp_after_reference"
    assert report.data_quality == 0.0




def test_analysis_uses_four_asset_pages_and_shared_glass_navigation():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parent
        / "android" / "app" / "src" / "main" / "java"
        / "com" / "mohsen" / "nova" / "MainActivity.kt"
    ).read_text(encoding="utf-8")

    assert 'assetTabs: List<Pair<String, (String) -> Boolean>>' in source
    assert 'assetTabs.forEachIndexed' in source
    assert 'selectedIndex = index' in source
    assert 'AssetResearchCard(selectedAsset)' in source
    assert 'requiredSlots.forEach' not in source
    assert 'height(56.dp)' in source
    assert 'height(70.dp)' in source
    assert 'RoundedCornerShape(25.dp)' in source
    assert 'val activePage = when (page)' in source
    assert 'settingsExpanded' in source
    assert 'val provider = ai.optString("provider_label").ifBlank' in source



def test_home_market_session_strip_and_buy_sell_wait_colors():
    source_path = Path(__file__).parent / "android" / "app" / "src" / "main" / "java" / "com" / "mohsen" / "nova" / "MainActivity.kt"
    source = source_path.read_text(encoding="utf-8")
    assert "MarketSessionStrip(marketSourcesJson)" in source
    assert "market_sessions" in source and "gold_fund" in source and "silver_fund" in source
    assert "تعطیل هفتگی" in source and "بسته · خارج از ساعت" in source
    assert "ساعت تقریبی تهران" in source
    assert "Color(0xFF70D6AC)" in source
    assert "Color(0xFFFF858D)" in source
    assert "Color(0xFFE6C36A)" in source


def test_ai_provider_failures_are_summarized_without_raw_http_details():
    source_path = Path(__file__).parent / "android" / "app" / "src" / "main" / "java" / "com" / "mohsen" / "nova" / "MainActivity.kt"
    source = source_path.read_text(encoding="utf-8")
    start = source.index("private fun AISecondOpinionCard")
    end = source.index("@Composable\nprivate fun DecisionReportCard", start)
    card = source[start:end]
    assert "اعتبار یا سقف مصرف API" in card
    assert "نشانی یا نسخهٔ این سرویس دیگر فعال نیست" in card
    assert "سیاست امنیتی سرویس‌دهنده رد شد" in card
    assert "safeAiDiagnostic(raw)" in card
    assert "HTTP 403:" not in card
    assert "Text(\"علت فنی:" not in card
    assert "return raw" not in card and "take(900)" not in card
    assert "attemptsExpanded" in card


def test_live_watchlist_uses_parallel_market_prefetch_and_reports_timing():
    source_path = Path(__file__).parent / "android" / "app" / "src" / "main" / "python" / "watchlist_analysis.py"
    source = source_path.read_text(encoding="utf-8")
    assert "def _prefetch_live_inputs" in source
    assert "ThreadPoolExecutor(max_workers=min(8, len(tasks)))" in source
    for key in ("gold_fund", "silver_fund", "crypto_btc", "crypto_eth", "crypto_fx_intraday"):
        assert f'"{key}"' in source
    assert "market_prefetch_seconds" in source and "analysis_elapsed_seconds" in source


def test_firecrawl_retries_one_connection_timeout_without_hiding_rss(monkeypatch):
    import requests

    mobile_research = _load_android_module(
        "_nova_mobile_research_connect_retry_test", "mobile_research.py"
    )
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-firecrawl-key")
    mobile_research._WEB_SEARCH_CACHE.clear()
    monkeypatch.setattr(mobile_research.time, "sleep", lambda _seconds: None)
    calls = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "success": True,
                "data": {
                    "news": [{
                        "title": "Bitcoin spot ETF market update",
                        "description": "Bitcoin price and ETF flows",
                        "url": "https://example.org/bitcoin-news",
                    }]
                },
                "creditsUsed": 1,
            }

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        if len(calls) == 1:
            raise requests.exceptions.ConnectTimeout("temporary connect timeout")
        return FakeResponse()

    monkeypatch.setattr(mobile_research.requests, "post", fake_post)

    result = mobile_research.firecrawl_search("Bitcoin spot ETF market update", limit=2)

    assert len(calls) == 2
    assert result["count"] == 1
    assert result["results"][0]["url"] == "https://example.org/bitcoin-news"


def test_firecrawl_does_not_retry_read_timeout_to_avoid_duplicate_search(monkeypatch):
    import requests

    mobile_research = _load_android_module(
        "_nova_mobile_research_read_timeout_test", "mobile_research.py"
    )
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-firecrawl-key")
    mobile_research._WEB_SEARCH_CACHE.clear()
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        raise requests.exceptions.ReadTimeout("response timed out")

    monkeypatch.setattr(mobile_research.requests, "post", fake_post)

    with pytest.raises(requests.exceptions.ReadTimeout):
        mobile_research.firecrawl_search("Bitcoin market research", limit=2)

    assert len(calls) == 1


def test_news_page_prioritizes_articles_and_hides_null_source_errors():
    source_path = (
        Path(__file__).parent / "android" / "app" / "src" / "main" / "java"
        / "com" / "mohsen" / "nova" / "MainActivity.kt"
    )
    source = source_path.read_text(encoding="utf-8")
    start = source.index("private fun JSONObject.safeText")
    end = source.index("@Composable\nprivate fun WebPage", start)
    news_page = source[start:end]

    assert 'status.safeText("error")' in news_page
    assert 'status.optString("error")' not in news_page
    assert news_page.index("for (i in 0 until articles.length())") < news_page.index("val sourceStatus")
    assert "showDiagnostics" in news_page
    assert 'item.safeText("title", "عنوان خبر در دسترس نیست")' in news_page


def _android_learning_rows(count: int = 120):
    from datetime import datetime, timedelta, timezone

    start = datetime(2021, 1, 1, tzinfo=timezone.utc)
    return [{
        "id": str(index),
        "date": (start + timedelta(days=index)).isoformat(),
        "symbol": "BTC/Nobitex",
        "horizon_days": 1,
        "regime": "bull",
        "factors": {
            "f1": {"score": float(index % 7) / 7.0},
            "f2": {"score": float(index % 5) / 5.0},
        },
        "outcome_return_pct": 1.0 if index % 2 == 0 else -1.0,
        "future_market_return_pct": 1.0 if index % 2 == 0 else -1.0,
    } for index in range(count)]


def test_android_first_champion_must_beat_static_baseline(monkeypatch):
    learner = _load_android_module(
        "_nova_android_evolutionary_learner_first_champion_test",
        "evolutionary_learner.py",
    )
    import numpy as np

    monkeypatch.setattr(
        learner, "_logistic_weights",
        lambda X, y, sample_weight=None: np.ones(X.shape[1], dtype=float),
    )
    monkeypatch.setattr(
        learner, "_mutate",
        lambda base, rng, sigma=0.15, flips=False: base.copy(),
    )
    monkeypatch.setattr(
        learner, "_evaluate",
        lambda weights, X, y, returns, round_trip_cost_pct=0.0: (0.70, 0.60, 0.01),
    )

    result = learner.evolve_context(_android_learning_rows(), None, min_samples=120)

    assert result["status"] == "rejected_challenger"
    assert result["promoted"] is False
    assert result["promotion_comparator"] == "static_equal_weight_baseline"


def test_android_rejected_first_challenger_is_not_persisted(tmp_path, monkeypatch):
    import sys

    learner = _load_android_module(
        "_nova_android_evolutionary_learner_journal_test",
        "evolutionary_learner.py",
    )
    journal = _load_android_module(
        "_nova_android_trade_journal_journal_test",
        "trade_journal.py",
    )
    monkeypatch.setitem(sys.modules, "evolutionary_learner", learner)
    monkeypatch.setattr(journal, "WEIGHTS_PATH", str(tmp_path / "weights.json"))
    monkeypatch.setattr(journal, "MODEL_HEALTH_PATH", str(tmp_path / "health.json"))
    rows = _android_learning_rows()
    monkeypatch.setattr(journal, "_load_journal", lambda: rows)
    monkeypatch.setattr(journal, "_save_journal", lambda entries: None)
    monkeypatch.setattr(
        learner, "evolve_context",
        lambda *args, **kwargs: {
            "status": "rejected_challenger",
            "weights": {"f1": {"weight": 2.0, "direction": -1}},
            "trained_on_samples": 120,
            "final_holdout_samples": 20,
        },
    )

    result = journal.learn_from_journal(min_samples=120)

    assert result["status"] == "insufficient_validation"
    assert result["contexts_promoted"] == 0
    assert result["contexts_rejected"] == 2
    assert not (tmp_path / "weights.json").exists()
    assert not (tmp_path / "health.json").exists()


def test_android_package_and_python_runtime_versions_stay_synchronized():
    import re

    root = Path(__file__).parent
    gradle = (root / "android" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    desktop_version = (root / "VERSION.py").read_text(encoding="utf-8")
    android_version = (
        root / "android" / "app" / "src" / "main" / "python" / "VERSION.py"
    ).read_text(encoding="utf-8")

    version_code = re.search(r"versionCode\s*=\s*(\d+)", gradle)
    version_name = re.search(r'versionName\s*=\s*"([^"]+)"', gradle)
    assert version_code and version_code.group(1) == "203"
    assert version_name and version_name.group(1) == "15.16.4"
    assert '__version__ = "15.16.4"' in desktop_version
    assert '__version__ = "15.16.4"' in android_version
    assert "NOVA 15.16.4" in desktop_version
    assert "NOVA 15.16.4" in android_version


def test_latest_app_release_uses_stable_release_and_semver_comparison(monkeypatch):
    import types

    mobile = _load_android_module(
        "_nova_release_updater_semver_test", "mobile_research.py"
    )
    version_module = types.ModuleType("VERSION")
    version_module.__version__ = "15.15.6"
    monkeypatch.setitem(sys.modules, "VERSION", version_module)
    releases = [
        {
            "tag_name": "v15.15.7", "name": "NOVA 15.15.7",
            "draft": False, "prerelease": False,
            "published_at": "2026-11-30T10:00:00Z",
            "html_url": "https://github.com/mohsen-mozafari/Nova-/releases/tag/v15.15.7",
            "assets": [{
                "name": "NOVA-15.15.7-release.apk",
                "browser_download_url": "https://github.com/mohsen-mozafari/Nova-/releases/download/v15.15.7/NOVA.apk",
            }],
        },
        {
            "tag_name": "v99.0.0", "draft": True, "prerelease": False,
            "assets": [{"name": "draft.apk", "browser_download_url": "https://example.test/draft.apk"}],
        },
        {
            "tag_name": "v16.0.0-rc1", "draft": False, "prerelease": True,
            "assets": [{"name": "rc.apk", "browser_download_url": "https://example.test/rc.apk"}],
        },
    ]

    class FakeResponse:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return releases

    calls = []
    monkeypatch.setattr(mobile.requests, "get", lambda *args, **kwargs: (calls.append((args, kwargs)) or FakeResponse()))
    result = mobile.latest_app_release()

    assert calls and "/releases?per_page=20" in calls[0][0][0]
    assert result["available"] is True
    assert result["update_available"] is True
    assert result["current_version"] == "15.15.6"
    assert result["latest_version"] == "15.15.7"
    assert result["apk_url"].endswith("NOVA.apk")

    version_module.__version__ = "15.15.7"
    current = mobile.latest_app_release()
    assert current["available"] is True
    assert current["update_available"] is False
    assert "نصب است" in current["message"]


def test_latest_app_release_reports_no_published_stable_release(monkeypatch):
    import types

    mobile = _load_android_module(
        "_nova_release_updater_empty_test", "mobile_research.py"
    )
    version_module = types.ModuleType("VERSION")
    version_module.__version__ = "15.15.7"
    monkeypatch.setitem(sys.modules, "VERSION", version_module)

    class FakeResponse:
        def raise_for_status(self):
            return None
        def json(self):
            return []

    monkeypatch.setattr(mobile.requests, "get", lambda *args, **kwargs: FakeResponse())
    result = mobile.latest_app_release()

    assert result["available"] is False
    assert result["update_available"] is False
    assert result["current_version"] == "15.15.7"
    assert result["latest_version"] is None
    assert "هیچ GitHub Release پایدار" in result["message"]


def test_learning_archive_backfill_uses_only_complete_raw_live_observations(tmp_path, monkeypatch):
    import copy

    archive = _load_android_module(
        "_nova_learning_archive_backfill_history_test", "analysis_history.py"
    )
    journal = _load_android_module(
        "_nova_learning_archive_backfill_journal_test", "trade_journal.py"
    )
    monkeypatch.setattr(journal, "JOURNAL_PATH", str(tmp_path / "trade_journal.json"))

    stamp = "2026-11-01T10:00:00+00:00"
    def asset(symbol, include_raw=True):
        factors = []
        for index, value in enumerate((0.2, -0.1, 0.35, 0.4)):
            row = {
                "name": f"factor_{index}",
                "score": value,
                "weight": 0.7,
                "quality": 0.85,
                "active": True,
            }
            if include_raw:
                row["raw_score"] = value
                row["raw_weight"] = 0.7
            factors.append(row)
        return {
            "symbol": symbol,
            "price": 100.0,
            "price_updated_at": stamp,
            "observation_as_of": stamp,
            "as_of": stamp,
            "horizon_days": 7,
            "data_quality": 0.88,
            "regime": "trend",
            "journal_id": None,
            "internal_research_signal": {
                "recommendation": "WAIT",
                "score": 0.08,
                "chart_score": 0.10,
                "limitations": [],
            },
            "source_quality_summary": {
                "mean_source_quality": 0.82,
                "source_count": 3,
                "fresh_source_count": 3,
            },
            "factors": factors,
        }

    live_run = {
        "generated_at": stamp,
        "data_mode": "LIVE_PROVIDER_DATA",
        "is_synthetic": False,
        "asset_count": 4,
        "required_asset_count": 4,
        "complete_watchlist": True,
        "assets": [asset(symbol, include_raw=True) for symbol in ("عیار", "سیلور", "BTC/Nobitex", "ETH/Nobitex")],
    }
    legacy_run = copy.deepcopy(live_run)
    legacy_run["generated_at"] = "2026-11-02T10:00:00+00:00"
    legacy_run["assets"] = [asset(symbol, include_raw=False) for symbol in ("عیار", "سیلور", "BTC/Nobitex", "ETH/Nobitex")]
    archive.append_analysis_record(live_run, tmp_path)
    archive.append_analysis_record(legacy_run, tmp_path)

    result = journal.backfill_from_analysis_history(tmp_path)
    rows = journal._load_journal()

    assert result["imported"] == 4
    assert result["skipped"]["missing_raw_features"] == 4
    assert len(rows) == 4
    assert all(row["outcome_return_pct"] is None for row in rows)
    assert all(row["feature_source"] == "raw_analysis_archive" for row in rows)
    assert all(row["prediction_kind"] == "research_observation" for row in rows)
    assert all(row["factors"]["factor_0"]["score"] == 0.2 for row in rows)

    repeated = journal.backfill_from_analysis_history(tmp_path)
    assert repeated["imported"] == 0
    assert len(journal._load_journal()) == 4


def test_report_wide_trade_gate_does_not_disable_valid_per_asset_learning_observations():
    source = (
        Path(__file__).parent / "android" / "app" / "src" / "main" / "python"
        / "watchlist_analysis.py"
    ).read_text(encoding="utf-8")
    assert 'if record_to_journal and not use_synthetic:' in source
    assert 'if record_to_journal and gate["ok"] and not use_synthetic:' not in source
    assert 'record_to_journal = False' not in source
    assert '"market_price_older_than_24_hours" not in limitations' in source
    assert 'len(eligible_factors) >= 3' in source


def test_release_ui_does_not_hardcode_debug_for_release_install():
    source = (
        Path(__file__).parent / "android" / "app" / "src" / "main" / "java"
        / "com" / "mohsen" / "nova" / "MainActivity.kt"
    ).read_text(encoding="utf-8")
    assert "این نصب فعلی Debug است" not in source
    assert "isDebugInstall" in source
    assert "پایدار (Release امضاشده)" in source
    assert "update_available" in source


def test_learning_reports_per_context_sample_shortfall_separately(tmp_path, monkeypatch):
    import sys

    journal = _load_android_module(
        "_nova_learning_context_shortfall_journal_test", "trade_journal.py"
    )
    learner = _load_android_module(
        "_nova_learning_context_shortfall_learner_test", "evolutionary_learner.py"
    )
    monkeypatch.setitem(sys.modules, "evolutionary_learner", learner)
    monkeypatch.setattr(journal, "WEIGHTS_PATH", str(tmp_path / "weights.json"))
    monkeypatch.setattr(journal, "MODEL_HEALTH_PATH", str(tmp_path / "health.json"))
    rows = _android_learning_rows(240)
    symbols = ("AYAR", "SILVER", "BTC", "ETH")
    for index, row in enumerate(rows):
        row["symbol"] = symbols[index % len(symbols)]
    monkeypatch.setattr(journal, "_load_journal", lambda: rows)
    monkeypatch.setattr(journal, "_save_journal", lambda entries: None)

    result = journal.learn_from_journal(min_samples=120)

    assert result["status"] == "insufficient_context_data"
    assert result["samples_used"] == 240
    assert result["contexts_seen"] == 4
    assert result["contexts_ready"] == 0
    assert set(result["context_sample_counts"].values()) == {60}
    assert set(result["contexts_below_minimum"].values()) == {60}
    assert not (tmp_path / "weights.json").exists()
    assert not (tmp_path / "health.json").exists()


def test_ai_health_probe_uses_real_provider_failover_without_exposing_keys(monkeypatch):
    import types

    router = types.ModuleType("ai_router")
    router.provider_status = lambda: {"ready_count": 1, "active_provider": "xai"}
    router.get_opinion = lambda symbol, evidence: {
        "status": "success",
        "provider": "xai",
        "provider_label": "Grok / xAI",
        "model": "grok-test",
        "fallback": False,
        "attempts": [{"provider": "xai", "status": "success"}],
    }
    router._redact_provider_error = lambda value: str(value).replace("secret-test-token", "[REDACTED]")
    monkeypatch.setitem(sys.modules, "ai_router", router)
    health = _load_android_module("_nova_ai_provider_health_test", "integration_health.py")

    result = health.probe_ai_provider_chain()

    assert result.status == "PASS"
    assert result.name == "ai_provider_chain"
    assert "xAI" in result.detail
    assert "grok-test" in result.detail
    assert "secret-test-token" not in result.detail


def test_ai_health_probe_skips_cleanly_when_no_provider_is_configured(monkeypatch):
    import types

    router = types.ModuleType("ai_router")
    router.provider_status = lambda: {"ready_count": 0, "active_provider": None}
    router.get_opinion = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network call must not run"))
    router._redact_provider_error = lambda value: str(value)
    monkeypatch.setitem(sys.modules, "ai_router", router)
    health = _load_android_module("_nova_ai_provider_health_empty_test", "integration_health.py")

    result = health.probe_ai_provider_chain()

    assert result.status == "SKIP"
    assert "save at least one API key" in result.detail


def test_news_page_auto_load_retries_after_global_busy_state_clears():
    source = (
        Path(__file__).parent / "android" / "app" / "src" / "main" / "java"
        / "com" / "mohsen" / "nova" / "MainActivity.kt"
    ).read_text(encoding="utf-8")
    assert "LaunchedEffect(page, newsAsset, coreReady, busy)" in source
    assert "lastNewsAutoKey != newsAsset" in source
    assert 'lastNewsAutoKey = ""' in source
    assert 'PythonBridge.call("news_json", newsAsset, 40, false)' in source


def test_news_page_auto_load_marks_request_before_busy_recomposition():
    source = (
        Path(__file__).parent / "android" / "app" / "src" / "main" / "java"
        / "com" / "mohsen" / "nova" / "MainActivity.kt"
    ).read_text(encoding="utf-8")
    state_mark = source.index("lastNewsAutoKey = newsAsset")
    request = source.index('PythonBridge.call("news_json", newsAsset, 40, false)')
    assert state_mark < request


def test_android_news_page_uses_rss_without_blocking_on_firecrawl():
    source = (
        Path(__file__).parent / "android" / "app" / "src" / "main" / "java"
        / "com" / "mohsen" / "nova" / "MainActivity.kt"
    ).read_text(encoding="utf-8")
    assert source.count('PythonBridge.call("news_json", newsAsset, 40, false)') == 2
    assert "خطای Firecrawl یا سرویس جانبی، نمایش خبرهای دریافت‌شده را متوقف نکند" in source


@pytest.mark.parametrize(
    "relative_path,module_name",
    [
        ("ai_router.py", "_nova_android_cloudflare_model_default_test"),
    ],
)
def test_cloudflare_fallback_uses_a_current_workers_ai_model(monkeypatch, relative_path, module_name):
    """The Android secondary-AI fallback must not call a retired Cloudflare model."""
    router = _load_android_module(module_name, relative_path)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "test-account")
    monkeypatch.delenv("CLOUDFLARE_MODEL", raising=False)
    captured = {}

    def fake_post(url, key, body, **kwargs):
        captured.update({"url": url, "key": key, "body": body})
        return {"stub": True}

    monkeypatch.setattr(router, "_post_json", fake_post)
    monkeypatch.setattr(router, "_extract_openai_content", lambda payload: '{"recommendation":"HOLD"}')
    monkeypatch.setattr(router, "_parse_json_text", lambda raw: {"recommendation": "HOLD"})

    result, model = router._call_cloudflare("system", "user")

    assert model == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert captured["body"]["model"] == model
    assert captured["url"].endswith("/accounts/test-account/ai/v1/chat/completions")
    assert captured["key"] == "test-token"
    assert result["recommendation"] == "HOLD"


def test_cloudflare_provider_model_can_be_overridden_without_changing_default(monkeypatch):
    router = _load_android_module(
        "_nova_cloudflare_model_override_test", "ai_router.py"
    )
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "test-account")
    monkeypatch.setenv("CLOUDFLARE_MODEL", "@cf/custom/model")

    captured = {}
    monkeypatch.setattr(
        router, "_post_json",
        lambda url, key, body, **kwargs: (captured.update(body) or {"stub": True}),
    )
    monkeypatch.setattr(router, "_extract_openai_content", lambda payload: '{"ok":true}')
    monkeypatch.setattr(router, "_parse_json_text", lambda raw: {"ok": True})

    router._call_cloudflare("system", "user")

    assert captured["model"] == "@cf/custom/model"
