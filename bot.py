from stable_hash import stable_int
"""
bot.py
حالت‌های اجرا:
1. backtest      -> تست استراتژی روی داده تاریخی (پیش‌فرض و توصیه‌شده برای شروع)
2. paper         -> اجرای زنده اما بدون پول واقعی (شبیه‌سازی)، برای دیدن رفتار واقعی سیستم
3. screen        -> اسکن چند نماد برای حرکت‌های غیرعادی حجم/نوسان
4. score         -> امتیازدهی احتمالاتی صعود/نزول با رگرسیون لجستیک

⚠️ این پروژه فقط بک‌تست و پیپر تریدینگ (شبیه‌سازی بدون پول واقعی) است.
هیچ مسیر اجرای معامله با پول واقعی در این کد وجود ندارد و عمداً حذف شده
(نه فقط قفل‌شده) تا هیچ راهی برای اتصال به API معاملاتی/برداشتی صرافی باقی
نماند. چون معامله‌ی واقعی انجام نمی‌شود، هیچ کلید خصوصی/محرمانه صرافی هم
لازم نیست - فقط از endpoint های عمومی (public) نوبیتکس (قیمت، عمق بازار،
معاملات اخیر) برای غنی‌تر کردن تحلیل استفاده می‌شود.
"""

import argparse
import time
import json
import os
from datetime import datetime

from data_fetcher import fetch_crypto, fetch_stock_or_forex, generate_synthetic_data
from strategy import STRATEGIES
from risk_manager import RiskConfig
from backtester import Backtester
from screener import scan_universe
from probability_scorer import ProbabilityScorer
from runtime_config import DECISION_MODE


def run_backtest(symbol, market, strategy_name, account_balance, risk_pct, use_synthetic=False,
                  news_filter=False, news_currencies=None):
    strategy_cls = STRATEGIES[strategy_name]
    strategy = strategy_cls()

    if use_synthetic:
        df = generate_synthetic_data()
    elif market == "crypto":
        df = fetch_crypto(symbol)
    else:
        df = fetch_stock_or_forex(symbol)

    news_info = None
    if news_filter:
        from news_analyzer import fetch_free_crypto_news, newsapi_sentiment_score, apply_news_filter
        try:
            currencies = news_currencies or [symbol.split("/")[0].split("-")[0]]
            # Synthetic/backtest mode must remain offline. Live RSS is not PIT-safe
            # historical evidence and can also hang CI when network is unavailable.
            if use_synthetic:
                articles = []
            else:
                articles = fetch_free_crypto_news(currencies=currencies)
            sentiment = newsapi_sentiment_score(articles)
            news_note = f"احساسات فعلی اخبار (منبع رایگان RSS): {sentiment['label']} (امتیاز: {sentiment['score']})"
            print(news_note)
            # فیلتر اخبار فقط روی سیگنال آخر (لحظه فعلی) اعمال می‌شود، نه کل تاریخچه -
            # چون RSS فقط اخبار همین الان رو می‌ده، نه آرشیو تاریخی (برای بک‌تست کامل
            # داده احساسات تاریخی لازمه که هیچ منبع رایگانی معمولاً نمی‌ده).
            # این فیلتر عمداً pnl تاریخی بک‌تست رو تغییر نمی‌ده (که گمراه‌کننده می‌شد)،
            # فقط به‌عنوان یه هشدار/توصیه برای سیگنال «همین الان» در نتیجه برگردونده می‌شه -
            # قبلاً این مقدار محاسبه می‌شد ولی هیچ‌جا برگردونده نمی‌شد و عملاً گم می‌شد.
            df_signals = strategy.generate_signals(df)
            if not df_signals.empty:
                last_idx = df_signals.index[-1]
                original_signal = int(df_signals.loc[last_idx, "signal"])
                filtered_signal = apply_news_filter(original_signal, sentiment["score"])
                news_info = {
                    "sentiment_label": sentiment["label"], "sentiment_score": sentiment["score"],
                    "original_last_signal": original_signal, "news_filtered_last_signal": filtered_signal,
                }
                if filtered_signal != original_signal:
                    print(f"⚠️ سیگنال آخر به‌خاطر جو منفی اخبار از {original_signal} به {filtered_signal} تغییر کرد")
        except Exception as e:
            print(f"فیلتر اخبار رد شد (به بک‌تست بدون آن ادامه می‌دهیم): {e}")
            news_info = {"error": str(e)}

    risk_config = RiskConfig(account_balance=account_balance, risk_per_trade_pct=risk_pct)
    bt = Backtester(df, strategy, risk_config, symbol=symbol)
    results = bt.run()
    if news_info is not None:
        results["news_filter"] = news_info

    print(f"\n=== نتیجه بک‌تست: {symbol} | استراتژی: {strategy.name} ===")
    for k, v in results.items():
        print(f"{k}: {v}")
    return results, bt.trades


def run_paper_trade(symbol, market, strategy_name, account_balance, risk_pct,
                     poll_seconds=60, max_iterations=None):
    """
    نسخه قبلی این تابع stateful نبود (هر poll از صفر بک‌تست می‌کرد و پوزیشن باز
    واقعی رو گم می‌کرد). الان کار اصلی به paper_trader.py (که از TradingEngine
    استفاده می‌کنه و state رو روی دیسک نگه می‌داره) واگذار شده؛ این تابع فقط
    برای سازگاری با CLI قبلی نگه داشته شده (تک‌نماد).

    برای پیپر تریدینگ *چندنمادی* با نقدینگی/سقف ریسک *مشترک* (بررسی خارجی
    #1/#14) و circuit breaker (بررسی خارجی #12)، از --symbols (چندتایی) یا
    مستقیماً از paper_trader.run_multi_symbol_paper_trade استفاده کن.
    """
    from paper_trader import run_paper_trade as _run_paper_trade
    return _run_paper_trade(symbol, market, strategy_name, account_balance, risk_pct,
                             poll_seconds=poll_seconds, max_iterations=max_iterations)


def run_multi_symbol_paper_trade(symbols, market, strategy_name, account_balance, risk_pct,
                                  poll_seconds=60, max_iterations=None):
    """
    ⚠️ اصلاح ایراد Critical بررسی خارجی #1 و #14: پیپر تریدینگ روی چند نماد
    هم‌زمان، با نقدینگی نقدی *مشترک* و سقف ریسک هم‌زمان *واقعاً* روی کل
    پورتفولیو (نه هر نماد جداگانه) - نگاه کن به portfolio_risk_manager.py.
    """
    from paper_trader import run_multi_symbol_paper_trade as _run_multi
    symbol_configs = {
        sym: {"market": market, "strategy": STRATEGIES[strategy_name](), "risk_per_trade_pct": risk_pct}
        for sym in symbols
    }
    return _run_multi(symbol_configs, total_cash=account_balance, poll_seconds=poll_seconds,
                       max_iterations=max_iterations)


def run_screen(market, symbols, use_synthetic=False):
    """اسکن چند نماد برای حرکت‌های غیرعادی حجم/نوسان (نه پیش‌بینی پامپ)"""
    data_by_symbol = {}
    for sym in symbols:
        try:
            if use_synthetic:
                data_by_symbol[sym] = generate_synthetic_data(seed=stable_int(sym, 1000))
            elif market == "crypto":
                data_by_symbol[sym] = fetch_crypto(sym)
            else:
                data_by_symbol[sym] = fetch_stock_or_forex(sym)
        except Exception as e:
            print(f"رد شد {sym}: {e}")

    result = scan_universe(data_by_symbol)
    print("\n=== نمادهای با حجم/نوسان غیرعادی (نه سیگنال خرید!) ===")
    if result.empty:
        print("چیزی پیدا نشد.")
    else:
        print(result.to_string(index=False))
    print("\nیادآوری: ورود دیرهنگام به یک حرکت که همین الان دیده می‌شود ریسک بسیار بالایی دارد.")
    return result


def run_score(symbol, market, horizon=5, use_synthetic=False):
    """Unified score entrypoint. Live/paper/shadow never fit a model implicitly."""
    if market == "crypto" and not use_synthetic:
        from model_service import infer_all_horizons
        df = fetch_crypto(symbol)
        meta = infer_all_horizons(symbol.replace("/", "").upper(), df, allow_degraded=(DECISION_MODE == "research"), selected_horizon_days=horizon)
        selected = meta.get("selected_horizon_model") or {}
        if not selected:
            raise RuntimeError("No deployable champion available. Run an explicit research training job first.")
        print(f"\n=== امتیاز احتمالاتی Champion: {symbol} (افق: {horizon}) ===")
        print(f"نسخه مدل: {selected.get('model_version')}")
        print(f"احتمال صعود: {selected.get('probability_up')}")
        print(f"احتمال نزول: {selected.get('probability_down')}")
        return selected

    if DECISION_MODE != "research" and not use_synthetic:
        raise RuntimeError("Legacy direct-fit score is research-only. Use the unified champion inference path.")
    if use_synthetic:
        df = generate_synthetic_data()
    elif market == "crypto":
        df = fetch_crypto(symbol)
    else:
        df = fetch_stock_or_forex(symbol)
    scorer = ProbabilityScorer(horizon=horizon)
    fit_result = scorer.fit(df)
    score = scorer.score_latest(df)
    print(f"\n=== امتیاز احتمالاتی Research-only: {symbol} (افق: {horizon} کندل) ===")
    print(f"دقت مدل روی داده تست: {fit_result['test_accuracy']} (خط پایه تصادفی: {fit_result['baseline_accuracy']})")
    print(f"احتمال صعود: {score['probability_up']}")
    print(f"احتمال نزول: {score['probability_down']}")
    return score


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ربات معاملاتی چندبازاره (فقط بک‌تست و پیپر تریدینگ)")
    parser.add_argument("--mode", choices=["backtest", "paper", "screen", "score"], default="backtest")
    parser.add_argument("--market", choices=["crypto", "stock", "forex"], default="crypto")
    parser.add_argument("--symbol", default="BTC/USDT")
    parser.add_argument("--symbols", nargs="+",
                         help="لیست نمادها - برای حالت screen (اسکن چند نماد) یا برای حالت paper با "
                              "بیش از یک نماد (پیپر تریدینگ چندنمادی با نقدینگی/سقف ریسک مشترک، نگاه کن "
                              "به portfolio_risk_manager.py)، مثلاً --symbols BTC/USDT ETH/USDT")
    parser.add_argument("--strategy", choices=list(STRATEGIES.keys()), default="trend_follow_rsi")
    parser.add_argument("--balance", type=float, default=1000.0)
    parser.add_argument("--risk-pct", type=float, default=1.0)
    parser.add_argument("--horizon", type=int, default=5, help="افق زمانی (تعداد کندل) برای حالت score")
    parser.add_argument("--synthetic", action="store_true", help="استفاده از داده مصنوعی (بدون اینترنت)")
    parser.add_argument("--news-filter", action="store_true",
                         help="اعمال فیلتر احساسات اخبار روی سیگنال آخر (منبع رایگان RSS، بدون نیاز به کلید API)")
    args = parser.parse_args()

    if args.mode == "backtest":
        run_backtest(args.symbol, args.market, args.strategy, args.balance, args.risk_pct,
                     args.synthetic, args.news_filter)
    elif args.mode == "paper":
        if args.symbols and len(args.symbols) > 1:
            run_multi_symbol_paper_trade(args.symbols, args.market, args.strategy, args.balance, args.risk_pct)
        else:
            run_paper_trade(args.symbol, args.market, args.strategy, args.balance, args.risk_pct)
    elif args.mode == "screen":
        symbols = args.symbols or [args.symbol]
        run_screen(args.market, symbols, args.synthetic)
    elif args.mode == "score":
        run_score(args.symbol, args.market, args.horizon, args.synthetic)
