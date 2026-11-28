"""
test_nova_update.py

تست‌های مستقل برای تأیید دو تغییر خواسته‌شده در این نسخه:
1. حذف کامل (نه فقط قفل) مسیر اجرای معامله با پول واقعی (`--mode live`) از bot.py
2. جایگزینی نیاز به API خصوصی/محرمانه نوبیتکس با استفاده گسترده‌تر از
   endpoint های عمومی آن (عمق بازار، آمار قیمت، معاملات اخیر) در data_fetcher.py
   و اتصال آن‌ها به عنوان دو عامل جدید در multi_factor.py

مثل verify_fixes.py، بدون pytest و با اجرای مستقیم.
"""
import sys
import inspect

PASS, FAIL = [], []


def check(name, fn):
    try:
        fn()
        PASS.append(name)
        print(f"✅ {name}")
    except AssertionError as e:
        FAIL.append((name, str(e)))
        print(f"❌ {name}: {e}")
    except Exception as e:
        FAIL.append((name, repr(e)))
        print(f"❌ {name}: {repr(e)}")


# ---------------------------------------------------------------- 1. حذف کامل حالت live
def test_live_mode_fully_removed_from_bot():
    import bot

    assert not hasattr(bot, "LIVE_TRADING_CONFIRMED"), "متغیر LIVE_TRADING_CONFIRMED باید کاملاً حذف شده باشد"
    assert not hasattr(bot, "run_live_trade"), "تابع run_live_trade باید کاملاً حذف شده باشد"

    src = inspect.getsource(bot)
    assert '"live"' not in src, "هیچ اشاره‌ای به mode=live نباید در bot.py باقی مانده باشد"
    assert "run_live_trade" not in src, "هیچ فراخوانی run_live_trade نباید باقی مانده باشد"

    # --mode دیگر فقط باید همین ۴ حالت را داشته باشد
    import argparse
    parser_src = src[src.index("argparse.ArgumentParser"):]
    assert '"backtest", "paper", "screen", "score"' in parser_src.replace("'", '"'), \
        "choices مربوط به --mode باید دقیقاً backtest/paper/screen/score باشد (بدون live)"


# ---------------------------------------------------------------- 2. نبود هیچ کد اتصال معاملاتی واقعی در کل پروژه
def test_no_real_order_execution_code_anywhere():
    import os
    project_dir = os.path.dirname(os.path.abspath(__file__))
    suspicious = ["create_order(", "cancel_order(", ".withdraw(", "place_order("]
    for fname in os.listdir(project_dir):
        if not fname.endswith(".py") or fname == "test_nova_update.py":
            continue
        with open(os.path.join(project_dir, fname), "r", encoding="utf-8") as f:
            content = f.read()
        for s in suspicious:
            assert s not in content, f"کد اتصال معاملاتی مشکوک '{s}' در {fname} پیدا شد - نباید وجود داشته باشد"


# ---------------------------------------------------------------- 3. توابع API عمومی نوبیتکس وجود دارند و public هستند
def test_nobitex_public_functions_exist_and_use_no_auth():
    import data_fetcher as df_mod

    for fn_name in ["fetch_nobitex_orderbook", "fetch_nobitex_stats", "fetch_nobitex_trades"]:
        assert hasattr(df_mod, fn_name), f"{fn_name} باید در data_fetcher.py وجود داشته باشد"

    src = inspect.getsource(df_mod)
    assert "https://api.nobitex.ir/v2/orderbook/" not in src
    assert "https://api.nobitex.ir/v3/orderbook/" in src
    # Official current market-stats endpoint is served from apiv2 (public GET, no token).
    assert "https://apiv2.nobitex.ir/market/stats" in src
    assert "https://api.nobitex.ir/market/stats" not in src
    assert "https://api.nobitex.ir/v2/trades/" in src

    # این‌ها باید endpoint های عمومی باشند: نباید هیچ کلید/امضا/هدر احراز هویتی داشته باشند
    nobitex_block_start = src.index("def fetch_nobitex_orderbook")
    nobitex_block = src[nobitex_block_start:]
    for forbidden in ["Authorization", "api_key", "apiKey", "secret", "Token "]:
        assert forbidden not in nobitex_block, \
            f"توابع عمومی نوبیتکس نباید به '{forbidden}' نیاز داشته باشند (باید کاملاً public بمانند)"


# ---------------------------------------------------------------- 4. عامل عمق بازار درست محاسبه می‌شود (با داده ساختگی)
def test_order_book_factor_reflects_imbalance():
    """
    ⚠️ به‌روزرسانی (بررسی خارجی #7/#8): order_book_factor دیگر از عدم‌تعادل
    خام هم‌وزن (imbalance) استفاده نمی‌کند، بلکه به‌طور پیش‌فرض چند snapshot
    می‌گیرد و از عدم‌تعادل وزن‌دار-فاصله (imbalance_distance_weighted) استفاده
    می‌کند - چون سفارش‌های نزدیک قیمت باید وزن بیشتری از سفارش‌های دور داشته
    باشند. این تست دیگر انتظار «امتیاز == imbalance خام» ندارد، فقط جهت
    (مثبت وقتی فشار خرید غالب است) و اینکه از داده mock واقعاً استفاده می‌شود.
    """
    import data_fetcher
    import multi_factor

    def fake_orderbook(symbol):
        bids, asks = [(100.0, 8.0)], [(100.5, 2.0)]
        mid = 100.25
        imbalance_dw, _, _ = data_fetcher._distance_weighted_imbalance(bids, asks, mid)
        return {
            "symbol": symbol, "best_bid": 100.0, "best_ask": 100.5, "spread_pct": 0.5,
            "bid_volume": 8.0, "ask_volume": 2.0, "imbalance": 0.6,
            "imbalance_5bps": imbalance_dw, "imbalance_10bps": imbalance_dw,
            "imbalance_25bps": imbalance_dw, "imbalance_distance_weighted": imbalance_dw,
            "mid_price": mid, "bids": bids, "asks": asks,
        }

    original = data_fetcher.fetch_nobitex_orderbook
    data_fetcher.fetch_nobitex_orderbook = fake_orderbook
    try:
        # use_rolling=False -> مسیر ساده (یک snapshot) که مستقیماً از
        # fetch_nobitex_orderbook (mock شده) استفاده می‌کند - قابل پیش‌بینی‌ترین حالت برای تست واحد
        factor = multi_factor.order_book_factor("BTCUSDT", use_rolling=False)
        assert factor.score > 0, "با فشار خرید غالب (bids >> asks نزدیک قیمت)، امتیاز باید مثبت باشد"

        factor_rolling = multi_factor.order_book_factor("BTCUSDT", use_rolling=True)
        assert factor_rolling.score > 0, "حالت rolling هم باید همون جهت (فشار خرید مثبت) رو نشون بده"
    finally:
        data_fetcher.fetch_nobitex_orderbook = original


# ---------------------------------------------------------------- 5. عامل جریان معاملات درست محاسبه می‌شود
def test_trade_flow_factor_reflects_buy_ratio():
    import data_fetcher
    import multi_factor

    def fake_trades(symbol):
        return {
            "symbol": symbol, "trade_count": 50,
            "buy_volume": 30.0, "sell_volume": 20.0, "buy_ratio": 0.6,
            "trades": [],
        }

    original = data_fetcher.fetch_nobitex_trades
    data_fetcher.fetch_nobitex_trades = fake_trades
    try:
        factor = multi_factor.trade_flow_factor("BTCUSDT")
        assert factor.score > 0, "با buy_ratio=0.6 (بیشتر از خنثی ۰.۵)، امتیاز باید مثبت باشد"
        assert abs(factor.score - 0.2) < 1e-9, f"امتیاز باید (0.6-0.5)*2=0.2 باشد، گرفت: {factor.score}"
    finally:
        data_fetcher.fetch_nobitex_trades = original


# ---------------------------------------------------------------- 6. analyze_crypto اختیاری این دو عامل را اضافه می‌کند
def test_analyze_crypto_adds_orderbook_factors_only_when_requested():
    import numpy as np
    import pandas as pd
    import data_fetcher
    import multi_factor

    n = 60
    dates = pd.date_range("2024-01-01", periods=n, freq="D")
    close = 100 + np.cumsum(np.random.default_rng(1).normal(0, 1, n))
    df = pd.DataFrame({
        "date": dates, "open": close, "high": close * 1.01, "low": close * 0.99,
        "close": close, "volume": [1000] * n,
    })

    report_without = multi_factor.analyze_crypto("BTC/USDT", df)
    n_factors_without = len(report_without.factors)

    original_ob = data_fetcher.fetch_nobitex_orderbook
    original_tr = data_fetcher.fetch_nobitex_trades
    try:
        data_fetcher.fetch_nobitex_orderbook = lambda symbol: {
            "symbol": symbol, "best_bid": 1, "best_ask": 1.01, "spread_pct": 1.0,
            "bid_volume": 5, "ask_volume": 5, "imbalance": 0.0,
            "imbalance_distance_weighted": 0.0, "bids": [], "asks": [],
        }
        data_fetcher.fetch_nobitex_trades = lambda symbol: {
            "symbol": symbol, "trade_count": 10, "buy_volume": 5, "sell_volume": 5,
            "buy_ratio": 0.5, "trades": [],
        }
        report_with = multi_factor.analyze_crypto("BTC/USDT", df, nobitex_symbol="BTCUSDT")
        n_factors_with = len(report_with.factors)
        assert n_factors_with == n_factors_without + 2, \
            f"با nobitex_symbol باید دقیقاً ۲ عامل بیشتر داشته باشیم، بدون: {n_factors_without}, با: {n_factors_with}"
    finally:
        data_fetcher.fetch_nobitex_orderbook = original_ob
        data_fetcher.fetch_nobitex_trades = original_tr


# ---------------------------------------------------------------- 7. منبع رایگان اخبار (RSS) جایگزین CryptoPanic شده
def test_free_crypto_news_parses_rss_and_filters_by_currency():
    import requests
    import news_analyzer

    fake_rss = b"""<?xml version="1.0"?>
    <rss><channel>
        <item><title>Bitcoin surges to new record high</title>
        <description>BTC rally continues</description>
        <link>https://example.com/1</link><pubDate>Mon, 01 Jan 2026 00:00:00 GMT</pubDate></item>
        <item><title>Ethereum network upgrade announced</title>
        <description>ETH gains adoption</description>
        <link>https://example.com/2</link><pubDate>Mon, 01 Jan 2026 01:00:00 GMT</pubDate></item>
        <item><title>Unrelated stock market news</title>
        <description>Nothing about crypto here</description>
        <link>https://example.com/3</link><pubDate>Mon, 01 Jan 2026 02:00:00 GMT</pubDate></item>
    </channel></rss>"""

    class FakeResponse:
        content = fake_rss
        def raise_for_status(self): pass

    original_get = requests.get
    requests.get = lambda *a, **k: FakeResponse()
    try:
        df = news_analyzer.fetch_free_crypto_news(currencies=["bitcoin"])
        assert not df.empty, "باید حداقل یک خبر مرتبط با bitcoin پیدا شود"
        assert all("bitcoin" in f"{t} {d}".lower() for t, d in zip(df["title"], df["description"])), \
            "همه خبرهای برگشتی باید حاوی کلمه فیلترشده باشند"
        assert "Unrelated stock market news" not in df["title"].values
    finally:
        requests.get = original_get


def test_default_news_factor_uses_free_source_not_cryptopanic():
    import inspect
    import multi_factor

    src = inspect.getsource(multi_factor.news_factor_crypto)
    assert "fetch_free_crypto_news" in src, "پیش‌فرض news_factor_crypto باید از منبع رایگان استفاده کند"
    sig = inspect.signature(multi_factor.news_factor_crypto)
    assert sig.parameters["use_paid_cryptopanic"].default is False, \
        "پیش‌فرض use_paid_cryptopanic باید False باشد (یعنی رایگان پیش‌فرض است)"


if __name__ == "__main__":
    check("۱. حالت live کاملاً از bot.py حذف شده", test_live_mode_fully_removed_from_bot)
    check("۱. هیچ کد اتصال معاملاتی واقعی (order/withdraw) در کل پروژه نیست", test_no_real_order_execution_code_anywhere)
    check("۲. توابع عمومی نوبیتکس (عمق بازار/آمار/معاملات) وجود دارند و بدون auth هستند", test_nobitex_public_functions_exist_and_use_no_auth)
    check("۲. عامل عمق بازار امتیاز را از imbalance می‌گیرد", test_order_book_factor_reflects_imbalance)
    check("۲. عامل جریان معاملات امتیاز را از buy_ratio می‌گیرد", test_trade_flow_factor_reflects_buy_ratio)
    check("۲. analyze_crypto فقط با nobitex_symbol دو عامل جدید اضافه می‌کند", test_analyze_crypto_adds_orderbook_factors_only_when_requested)
    check("۳. fetch_free_crypto_news فید RSS را پارس و بر اساس ارز فیلتر می‌کند", test_free_crypto_news_parses_rss_and_filters_by_currency)
    check("۳. news_factor_crypto پیش‌فرض از منبع رایگان استفاده می‌کند نه CryptoPanic پولی", test_default_news_factor_uses_free_source_not_cryptopanic)

    print(f"\n{'='*50}\nنتیجه: {len(PASS)} موفق, {len(FAIL)} ناموفق\n{'='*50}")
    if FAIL:
        for name, err in FAIL:
            print(f"  - {name}: {err}")
        sys.exit(1)
