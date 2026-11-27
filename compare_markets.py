from stable_hash import stable_int
"""
compare_markets.py
مقایسه عملکرد بک‌تست یک یا چند استراتژی روی نمادهای بورس تهران (pytse-client)
در برابر نمادهای نوبیتکس (کریپتو، جفت‌های IRT/تومان یا USDT/تتر).

⚠️ نکته مهم درباره مقایسه: بورس تهران و کریپتو دو بازار با ماهیت کاملاً متفاوتند:
- ساعات معاملاتی، نقدشوندگی، نوسان، و حتی واحد پول متفاوت است
- نتیجه بک‌تست هر دو روی *داده گذشته* است؛ اینکه یکی «بهتر بوده» به این معنی
  نیست که همیشه بهتر خواهد بود، فقط یعنی در همین بازه زمانی تاریخی این‌طور بوده
- برای مقایسه منصفانه از معیارهای نسبی (net_profit_pct, profit_factor,
  max_drawdown_pct) استفاده می‌کنیم، نه سود مطلق (چون واحد پول فرق دارد)

استفاده:
    python3 compare_markets.py \\
        --tse-symbols فولاد وبملت خودرو \\
        --nobitex-symbols BTCUSDT ETHUSDT BTCIRT \\
        --strategy trend_follow_rsi
"""

import argparse
import pandas as pd

from data_fetcher import fetch_tse, fetch_nobitex, generate_synthetic_data
from strategy import STRATEGIES
from risk_manager import RiskConfig
from backtester import Backtester


def run_one(symbol, market, df, strategy_name, balance, risk_pct):
    strategy = STRATEGIES[strategy_name]()
    risk_config = RiskConfig(account_balance=balance, risk_per_trade_pct=risk_pct)
    bt = Backtester(df, strategy, risk_config, symbol=symbol)
    results = bt.run()
    return {"symbol": symbol, "market": market, "strategy": strategy_name, **results}


def compare(tse_symbols, nobitex_symbols, strategy_names, balance=1000, risk_pct=1.0,
            use_synthetic=False):
    rows = []

    for sym in tse_symbols:
        try:
            df = generate_synthetic_data(seed=stable_int("tse_" + sym, 1000)) if use_synthetic else fetch_tse(sym)
        except Exception as e:
            print(f"رد شد (بورس تهران) {sym}: {e}")
            continue
        for strat in strategy_names:
            try:
                rows.append(run_one(sym, "TSE (بورس ایران)", df, strat, balance, risk_pct))
            except Exception as e:
                print(f"خطا در بک‌تست {sym}/{strat}: {e}")

    for sym in nobitex_symbols:
        try:
            df = generate_synthetic_data(seed=stable_int("nbx_" + sym, 1000)) if use_synthetic else fetch_nobitex(sym)
        except Exception as e:
            print(f"رد شد (نوبیتکس) {sym}: {e}")
            continue
        for strat in strategy_names:
            try:
                rows.append(run_one(sym, "Nobitex (کریپتو)", df, strat, balance, risk_pct))
            except Exception as e:
                print(f"خطا در بک‌تست {sym}/{strat}: {e}")

    if not rows:
        print("هیچ نتیجه‌ای به دست نیامد.")
        return None

    result_df = pd.DataFrame(rows)

    print("\n=== نتایج کامل (هر نماد/استراتژی) ===")
    cols = ["market", "symbol", "strategy", "total_trades", "win_rate_pct",
            "net_profit_pct", "profit_factor", "max_drawdown_pct"]
    print(result_df[cols].to_string(index=False))

    print("\n=== میانگین عملکرد به تفکیک بازار (همه نمادها/استراتژی‌ها) ===")
    market_summary = result_df.groupby("market")[
        ["net_profit_pct", "win_rate_pct", "profit_factor", "max_drawdown_pct"]
    ].mean().round(2)
    print(market_summary.to_string())

    print("\n=== میانگین عملکرد به تفکیک بازار + استراتژی ===")
    strat_summary = result_df.groupby(["market", "strategy"])[
        ["net_profit_pct", "win_rate_pct", "profit_factor", "max_drawdown_pct"]
    ].mean().round(2)
    print(strat_summary.to_string())

    print(
        "\nیادآوری: این اعداد فقط بازتاب رفتار گذشته این نمادهاست، نه تضمینی برای آینده.\n"
        "قبل از تصمیم واقعی، حتماً روی بازه‌های زمانی و نمادهای بیشتری تست کن."
    )

    return result_df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="مقایسه عملکرد بک‌تست بین بورس ایران و نوبیتکس")
    parser.add_argument("--tse-symbols", nargs="*", default=[], help="نمادهای بورس تهران، مثلاً فولاد وبملت")
    parser.add_argument("--nobitex-symbols", nargs="*", default=[], help="نمادهای نوبیتکس، مثلاً BTCUSDT BTCIRT")
    parser.add_argument("--strategy", nargs="*", default=list(STRATEGIES.keys()),
                         help="یک یا چند استراتژی؛ پیش‌فرض همه")
    parser.add_argument("--balance", type=float, default=1000.0)
    parser.add_argument("--risk-pct", type=float, default=1.0)
    parser.add_argument("--synthetic", action="store_true", help="تست منطق کد بدون اینترنت")
    args = parser.parse_args()

    compare(args.tse_symbols, args.nobitex_symbols, args.strategy,
            args.balance, args.risk_pct, args.synthetic)
