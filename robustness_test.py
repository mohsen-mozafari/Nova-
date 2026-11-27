"""
robustness_test.py

به‌جای تست یک استراتژی روی یک دنباله تصادفی ثابت (که overfit کردن رویش بی‌معنی
و گمراه‌کننده است)، این ماژول هر استراتژی را روی چندین سناریوی بازار مصنوعی
(صعودی، نزولی، بی‌روند، نوسان بالا/پایین) و چندین seed مختلف اجرا می‌کند، و
نتیجه را با یک معیار پایه (buy & hold ساده) مقایسه می‌کند.

این یعنی: به‌جای پرسیدن «آیا این استراتژی سودده است؟» (که بی‌معنی است چون به
داده خاص بستگی دارد)، می‌پرسیم «آیا این استراتژی به‌طور *پایدار* در سناریوهای
مختلف بهتر از نگه‌داشتن ساده عمل می‌کند؟» - این سؤال درست‌تر و صادقانه‌تری است.
"""

import pandas as pd
import numpy as np

from data_fetcher import generate_regime_data, MARKET_REGIMES
from strategy import STRATEGIES
from risk_manager import RiskConfig
from backtester import Backtester


def buy_and_hold_return(df: pd.DataFrame) -> float:
    """بازده درصدی خرید-و-نگه‌داری ساده (بدون کارمزد/اسلیپیج)، برای مقایسه‌ی خام."""
    return (df["close"].iloc[-1] / df["close"].iloc[0] - 1) * 100


def buy_and_hold_return_after_costs(df: pd.DataFrame, risk_config: RiskConfig) -> float:
    """
    ⚠️ اصلاح (بررسی خارجی دور سوم #17 - «Buy & Hold هنوز benchmark کامل
    نیست»): معیار خام بالا فقط `close[-1]/close[0]-1` است، در حالی که
    استراتژی مورد مقایسه کارمزد ورود+خروج و اسلیپیج واقعی را متحمل می‌شود -
    یعنی مقایسه‌ی «استراتژی با هزینه» در برابر «buy & hold بدون هزینه» کمی
    به نفع buy & hold مصنوعی سنگین‌تر شده است (استراتژی باید فقط ۱ بار خرید/
    فروش هم بکند، ولی همیشه هزینه‌اش با آن مقایسه نمی‌شد).

    این نسخه دقیقاً یک خرید در ابتدا و یک فروش در انتها را با همان
    fee_pct/slippage_pct که به Backtester داده می‌شود شبیه‌سازی می‌کند - یعنی
    یک benchmark «قابل‌مقایسه» با شرایط اجرای واقعی استراتژی، نه صرفاً تغییر
    قیمت خام. توجه: buy & hold طبیعتاً فقط یک ورود/خروج دارد (نه معاملات
    مکرر مثل استراتژی‌های فعال)، پس هزینه‌اش کوچک باقی می‌ماند - این benchmark
    را واقعی‌تر می‌کند، نه لزوماً منصفانه‌تر به نفع استراتژی.
    """
    fee_rate = risk_config.fee_pct / 100
    slip_rate = risk_config.slippage_pct / 100
    entry_price = df["close"].iloc[0] * (1 + slip_rate)
    exit_price = df["close"].iloc[-1] * (1 - slip_rate)
    entry_fee = entry_price * fee_rate
    exit_fee = exit_price * fee_rate
    net_per_unit = (exit_price - exit_fee) - (entry_price + entry_fee)
    return net_per_unit / (entry_price + entry_fee) * 100


def _evaluate_regime_df(df: pd.DataFrame, strategy_names, regime_label, seed_label,
                         balance: float, risk_pct: float, is_synthetic: bool) -> list:
    """
    هسته‌ی مشترک ارزیابی یک دیتافریم OHLCV (چه مصنوعی چه واقعی) روی چند
    استراتژی - استخراج‌شده تا run_robustness_test هم برای سناریوهای مصنوعی
    هم برای داده‌ی تاریخی واقعی (نگاه کن به پارامتر real_data پایین‌تر) از
    یک منطق واحد استفاده کند، نه دو پیاده‌سازی جدا که ممکن است از هم جدا بیفتند.
    """
    rows = []
    bnh = buy_and_hold_return(df)
    for strat_name in strategy_names:
        strat = STRATEGIES[strat_name]()
        risk_config = RiskConfig(account_balance=balance, risk_per_trade_pct=risk_pct)
        bnh_after_costs = buy_and_hold_return_after_costs(df, risk_config)
        bt = Backtester(df, strat, risk_config)
        results = bt.run()
        rows.append({
            "regime": regime_label,
            "seed": seed_label,
            "is_synthetic": is_synthetic,
            "strategy": strat_name,
            "strategy_return_pct": results.get("net_profit_pct", 0),
            "buy_hold_return_pct": round(bnh, 2),
            "buy_hold_return_after_costs_pct": round(bnh_after_costs, 2),
            "beat_buy_hold": results.get("net_profit_pct", 0) > bnh,
            "beat_buy_hold_after_costs": results.get("net_profit_pct", 0) > bnh_after_costs,
            "total_trades": results.get("total_trades", 0),
            "max_drawdown_pct": results.get("max_drawdown_pct", 0),
        })
    return rows


def run_robustness_test(strategy_names, n_seeds_per_regime=8, balance=1000, risk_pct=1.0,
                         real_data: dict = None):
    """
    real_data: ⚠️ اصلاح (بررسی خارجی دور سوم، مورد #16 - «Robustness test
    هنوز synthetic است»): تا اینجا این تابع فقط روی سناریوهای *مصنوعی*
    (`generate_regime_data`) اجرا می‌شد؛ برای نتیجه‌ی قابل‌اتکاتر، باید همین
    ارزیابی روی بازه‌های *تاریخی واقعی* (مثلاً BTC ۲۰۱۹-۲۰۲۱ صعودی، ۲۰۲۲
    نزولی، ۲۰۲۳ بی‌روند) هم تکرار شود. چون محیط توسعه‌ی این پروژه دسترسی
    اینترنت برای گرفتن داده‌ی تاریخی واقعی نداشت (فقط pypi/npm/github، نه
    صرافی‌ها یا yfinance)، این پارامتر یک "hook" رسمی است، نه خودِ داده:

        real_data: dict به شکل {"btc_2019_2021_bull": df1, "btc_2022_bear": df2, ...}
        هر df باید OHLCV استاندارد باشد (ستون‌های date/open/high/low/close/volume) -
        دقیقاً همون فرمتی که fetch_nobitex/fetch_crypto/fetch_stock_or_forex
        برمی‌گردانند، یا یک CSV محلی خودت که به همین شکل بخوانی.

    وقتی real_data بدهی، این regimeهای واقعی *علاوه بر* سناریوهای مصنوعی
    (نه به‌جای آن‌ها) ارزیابی و در همون DataFrame خروجی (با `is_synthetic=False`
    و `regime` برابر کلیدی که خودت دادی) برگردانده می‌شوند - `summarize()`
    و همه‌ی گروه‌بندی‌های موجود بدون تغییر روی آن‌ها هم کار می‌کنند.
    """
    rows = []

    for regime in MARKET_REGIMES:
        for seed in range(n_seeds_per_regime):
            df = generate_regime_data(regime, seed=seed, n=500)
            rows.extend(_evaluate_regime_df(
                df, strategy_names, regime_label=regime, seed_label=seed,
                balance=balance, risk_pct=risk_pct, is_synthetic=True,
            ))

    if real_data:
        for regime_name, df in real_data.items():
            if df is None or df.empty:
                continue
            rows.extend(_evaluate_regime_df(
                df, strategy_names, regime_label=f"real:{regime_name}", seed_label="real",
                balance=balance, risk_pct=risk_pct, is_synthetic=False,
            ))

    return pd.DataFrame(rows)


def summarize(results_df: pd.DataFrame):
    print("\n=== خلاصه به تفکیک استراتژی (میانگین روی همه سناریوها و seedها) ===")
    summary = results_df.groupby("strategy").agg(
        avg_strategy_return_pct=("strategy_return_pct", "mean"),
        avg_buy_hold_return_pct=("buy_hold_return_pct", "mean"),
        avg_buy_hold_after_costs_pct=("buy_hold_return_after_costs_pct", "mean"),
        win_rate_vs_buy_hold_pct=("beat_buy_hold", lambda x: round(x.mean() * 100, 1)),
        win_rate_vs_buy_hold_after_costs_pct=("beat_buy_hold_after_costs", lambda x: round(x.mean() * 100, 1)),
        avg_max_drawdown_pct=("max_drawdown_pct", "mean"),
        avg_trades=("total_trades", "mean"),
    ).round(2)
    print(summary.to_string())

    # ⚠️ اصلاح (بررسی خارجی دور سوم #16): اگه real_data به run_robustness_test
    # داده شده باشد، تعداد سناریوهای مصنوعی معمولاً خیلی بیشتر از واقعی است
    # (مثلاً ۶ رژیم × ۸ seed = ۴۸ ردیف مصنوعی در برابر شاید ۲-۳ رژیم واقعی) -
    # اگر این دو را در یک میانگین ساده مخلوط کنیم، نتیجه‌ی واقعی به‌راحتی در
    # میان نتایج مصنوعی گم می‌شود. این جدول جدا آن‌ها را کنار هم (نه مخلوط)
    # نشان می‌دهد تا نتیجه‌ی داده‌ی واقعی همیشه به‌وضوح دیده شود.
    if "is_synthetic" in results_df.columns and not results_df["is_synthetic"].all():
        print("\n=== مصنوعی در برابر واقعی (تفکیک‌شده، نه مخلوط) ===")
        synth_vs_real = results_df.groupby(["strategy", "is_synthetic"]).agg(
            avg_return_pct=("strategy_return_pct", "mean"),
            win_rate_vs_bh_pct=("beat_buy_hold", lambda x: round(x.mean() * 100, 1)),
            n_scenarios=("strategy_return_pct", "count"),
        ).round(2)
        print(synth_vs_real.to_string())
        print(
            "توجه: نتیجه‌ی ستون is_synthetic=False از داده‌ی تاریخی *واقعی* می‌آید "
            "(اگه به run_robustness_test پارامتر real_data داده باشی) - این عدد از "
            "نظر اعتبار خیلی مهم‌تر از میانگین بالاست که مصنوعی/واقعی را قاطی می‌کند."
        )

    print("\n=== خلاصه به تفکیک سناریوی بازار (میانگین روی همه استراتژی‌ها) ===")
    regime_summary = results_df.groupby("regime").agg(
        avg_strategy_return_pct=("strategy_return_pct", "mean"),
        avg_buy_hold_return_pct=("buy_hold_return_pct", "mean"),
        win_rate_vs_buy_hold_pct=("beat_buy_hold", lambda x: round(x.mean() * 100, 1)),
    ).round(2)
    print(regime_summary.to_string())

    print("\n=== خلاصه دقیق: استراتژی × سناریو ===")
    detail = results_df.groupby(["strategy", "regime"]).agg(
        avg_return_pct=("strategy_return_pct", "mean"),
        win_rate_vs_bh_pct=("beat_buy_hold", lambda x: round(x.mean() * 100, 1)),
    ).round(2)
    print(detail.to_string())

    print(
        "\nتفسیر: اگه win_rate_vs_buy_hold_pct نزدیک ۵۰٪ باشه، یعنی استراتژی عملاً\n"
        "فرقی با شانس نداره. عدد بالای ۶۰-۷۰٪ به‌طور پایدار در چند سناریو (نه فقط یکی)\n"
        "نشونه بهتریه، اما بازم روی داده مصنوعیه - تأیید نهایی فقط با داده واقعی ممکنه.\n"
        "win_rate_vs_buy_hold_after_costs_pct دقیق‌تر است چون buy & hold را هم با همون "
        "کارمزد/اسلیپیج استراتژی مقایسه می‌کند، نه با تغییر قیمت خام."
    )
    return summary, regime_summary


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="تست robustness استراتژی‌ها روی سناریوهای مصنوعی بازار")
    parser.add_argument("--strategies", nargs="*", default=list(STRATEGIES.keys()))
    parser.add_argument("--seeds", type=int, default=8, help="تعداد seed برای هر سناریو")
    args = parser.parse_args()

    df_results = run_robustness_test(args.strategies, n_seeds_per_regime=args.seeds)
    summarize(df_results)
