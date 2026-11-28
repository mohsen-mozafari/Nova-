"""
test_smoke.py
تست سرتاسری (end-to-end) تمام ماژول‌های پروژه، بدون نیاز به اینترنت یا کلید API.
هدف: مطمئن شدن که هیچ‌کدوم از قابلیت‌ها با تغییرات اخیر نشکسته.
اجرا: python3 test_smoke.py
"""

import sys
import traceback

PASS = []
FAIL = []


def check(name, fn):
    try:
        fn()
        PASS.append(name)
        print(f"✅ {name}")
    except Exception as e:
        FAIL.append((name, str(e)))
        print(f"❌ {name}: {e}")
        traceback.print_exc()


def test_indicators():
    from data_fetcher import generate_synthetic_data
    from indicators import sma, ema, rsi, macd, atr, bollinger_bands
    df = generate_synthetic_data(n=100)
    assert len(sma(df["close"], 10).dropna()) > 0
    assert len(ema(df["close"], 10).dropna()) > 0
    assert len(rsi(df["close"]).dropna()) > 0
    m, s, h = macd(df["close"])
    assert len(m.dropna()) > 0
    assert len(atr(df).dropna()) > 0
    u, mid, l = bollinger_bands(df["close"])
    assert len(u.dropna()) > 0


def test_strategies_and_backtest():
    from data_fetcher import generate_synthetic_data
    from strategy import STRATEGIES
    from risk_manager import RiskConfig
    from backtester import Backtester
    df = generate_synthetic_data(n=300, seed=1)
    for name, cls in STRATEGIES.items():
        strat = cls()
        bt = Backtester(df, strat, RiskConfig(account_balance=1000, risk_per_trade_pct=1))
        result = bt.run()
        assert "net_profit_pct" in result, f"استراتژی {name} نتیجه معتبر نداد"


def test_risk_manager():
    from risk_manager import RiskManager, RiskConfig
    rm = RiskManager(RiskConfig(account_balance=1000, risk_per_trade_pct=1))
    plan = rm.calc_position(entry_price=100, atr_value=2)
    assert plan is not None
    assert plan["risk_amount"] == 10.0


def test_risk_manager_notional_cap():
    """
    ریگرسیون برای اصلاح Critical: قبلاً وقتی stop_distance (بر اساس ATR) نسبت
    به قیمت خیلی کوچیک بود، position_size می‌تونست ارزش اسمی چند برابر موجودی
    حساب بسازه (مثلاً حساب ۱۰هزار دلاری -> پوزیشن ۵۰۰هزار دلاری). الان باید
    با max_leverage پیش‌فرض (۱.۰ یعنی spot) سقف بخوره.
    """
    from risk_manager import RiskManager, RiskConfig

    rc = RiskConfig(account_balance=10000, risk_per_trade_pct=1, fee_pct=0, slippage_pct=0)
    rm = RiskManager(rc)
    # ATR خیلی کوچیک نسبت به قیمت -> بدون سقف، ریسک-بیس سایز خیلی بزرگ می‌شه
    plan = rm.calc_position(entry_price=100, atr_value=0.01, side="long")
    assert plan is not None
    notional = plan["position_size"] * 100
    # با max_leverage=1.0 (spot)، ارزش اسمی پوزیشن هیچ‌وقت نباید از موجودی حساب بیشتر بشه
    assert notional <= rc.account_balance * rc.max_leverage * 1.0001
    assert plan["capped_by_cash_or_leverage"] is True


def test_risk_manager_real_risk_includes_costs():
    """
    ریگرسیون برای اصلاح Critical: «ریسک ۱٪» باید هزینه‌های ورود/خروج (fee +
    slippage) رو هم لحاظ کنه، وگرنه زیان واقعی موقع خوردن استاپ از ریسک اسمی
    بیشتره.
    """
    from risk_manager import RiskManager, RiskConfig

    rc = RiskConfig(account_balance=10000, risk_per_trade_pct=1, fee_pct=0.15, slippage_pct=0.05)
    rm = RiskManager(rc)
    plan = rm.calc_position(entry_price=100, atr_value=2, side="long")
    assert plan is not None
    # با در نظر گرفتن fee+slippage، سایز باید کوچیک‌تر از حالت بدون‌هزینه باشه
    rc_no_cost = RiskConfig(account_balance=10000, risk_per_trade_pct=1, fee_pct=0, slippage_pct=0)
    plan_no_cost = RiskManager(rc_no_cost).calc_position(entry_price=100, atr_value=2, side="long")
    assert plan["position_size"] < plan_no_cost["position_size"]


def test_screener():
    from data_fetcher import generate_synthetic_data
    from screener import scan_universe
    data = {f"SYM_{i}": generate_synthetic_data(n=100, seed=i) for i in range(3)}
    result = scan_universe(data, volume_zscore_min=0.5, price_change_min_pct=0.5)
    assert result is not None  # می‌تونه خالی باشه، فقط نباید ارور بده


def test_probability_scorer():
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer
    df = generate_synthetic_data(n=400, seed=3)
    scorer = ProbabilityScorer(horizon=5)
    fit_result = scorer.fit(df)
    assert "test_accuracy" in fit_result
    score = scorer.score_latest(df)
    assert 0 <= score["probability_up"] <= 1


def test_robustness():
    from robustness_test import run_robustness_test
    df_results = run_robustness_test(["trend_follow_rsi", "turtle_breakout"], n_seeds_per_regime=2)
    assert len(df_results) > 0
    assert "beat_buy_hold" in df_results.columns


def test_news_analyzer_logic():
    import pandas as pd
    from news_analyzer import cryptopanic_sentiment_score, score_text_sentiment, apply_news_filter
    fake_posts = pd.DataFrame([{"positive_votes": 10, "negative_votes": 2}])
    s = cryptopanic_sentiment_score(fake_posts)
    assert "score" in s
    assert score_text_sentiment("market surge rally growth") > 0
    assert apply_news_filter(1, -0.5) == 0
    assert apply_news_filter(1, 0.5) == 1


def test_multi_factor():
    from data_fetcher import generate_synthetic_data
    from multi_factor import analyze_gold_silver_fund, analyze_crypto
    fund_df = generate_synthetic_data(n=100, seed=1, start_price=1000)
    global_df = generate_synthetic_data(n=100, seed=2, start_price=2000)
    usd_df = generate_synthetic_data(n=100, seed=3, start_price=100)
    usdt_irt_df = generate_synthetic_data(n=100, seed=4, start_price=60000)
    report = analyze_gold_silver_fund("تست طلا", fund_df, global_df, usd_df, usdt_irt_df)
    assert -1 <= report.final_score <= 1
    factor_names = {factor.name for factor in report.factors}
    assert {
        "تکنیکال خودِ نماد",
        "ساختار روند و میانگین‌های نمایی",
        "تأیید حرکت با حجم معاملات",
        "زمینهٔ نوسان و افت قیمت",
        "مومنتوم فلز جهانی",
        "قدرت دلار (DXY)",
        "افت ارزش ریال (تتر)",
        "قدرت نسبی صندوق/فلز جهانی",
    }.issubset(factor_names)

    crypto_df = generate_synthetic_data(n=100, seed=5, start_price=60000)
    creport = analyze_crypto("تست کریپتو", crypto_df, use_news=False)
    assert -1 <= creport.final_score <= 1


def test_trade_journal_roundtrip():
    import os
    import trade_journal as tj
    # فایل‌های موقت جدا برای تست، تا با دیتای واقعی قاطی نشه
    tj.JOURNAL_PATH = "test_journal_tmp.json"
    tj.WEIGHTS_PATH = "test_weights_tmp.json"
    if os.path.exists(tj.JOURNAL_PATH):
        os.remove(tj.JOURNAL_PATH)

    from multi_factor import analyze_crypto
    from data_fetcher import generate_synthetic_data
    df = generate_synthetic_data(n=100, seed=9, start_price=1000)
    report = analyze_crypto("تست", df, use_news=False)

    entry_id1 = tj.record_analysis(report, current_price=1000, horizon_days=5, ai_score=0.4)
    entry_id2 = tj.record_analysis(report, current_price=1000, horizon_days=5, ai_score=-0.3)
    assert entry_id1 and entry_id2

    # هر دو کلاس (برد و باخت) لازمه تا رگرسیون لجستیک قابل آموزش باشه
    tj.record_manual_outcome(entry_id1, outcome_return_pct=3.5, user_feedback="تست برد")
    tj.record_manual_outcome(entry_id2, outcome_return_pct=-2.0, user_feedback="تست باخت")
    summary = tj.journal_summary()
    assert summary["resolved"] == 2

    result = tj.learn_from_journal(min_samples=2)
    assert result["status"] == "insufficient_validation"

    trust_result = tj.learn_source_trust(min_samples=2)
    assert trust_result["status"] == "updated"

    os.remove(tj.JOURNAL_PATH)
    if os.path.exists(tj.WEIGHTS_PATH):
        os.remove(tj.WEIGHTS_PATH)
    if os.path.exists("source_trust.json"):
        os.remove("source_trust.json")


def test_backtester_fees_and_slippage():
    """تست اینکه کارمزد/اسلیپیج واقعاً اعمال می‌شن و روی نتیجه اثر می‌ذارن"""
    from data_fetcher import generate_synthetic_data
    from strategy import STRATEGIES
    from risk_manager import RiskConfig
    from backtester import Backtester

    df = generate_synthetic_data(n=300, seed=1)
    strat = STRATEGIES["trend_follow_rsi"]()

    bt_with_costs = Backtester(df, strat, RiskConfig(account_balance=1000, risk_per_trade_pct=1))
    result_with = bt_with_costs.run()

    bt_no_costs = Backtester(df, strat, RiskConfig(account_balance=1000, risk_per_trade_pct=1,
                                                     fee_pct=0, slippage_pct=0))
    result_no = bt_no_costs.run()

    assert "total_fees_paid" in result_with
    if result_with["total_trades"] > 0:
        # ⚠️ اصلاح: از وقتی risk_manager سایز پوزیشن رو بر اساس fee/slippage
        # تعدیل می‌کنه (اصلاح ایراد Critical «ریسک واقعی از ۱٪ بیشتره»)، سایز
        # پوزیشن بین این دو سناریو دیگه یکسان نیست - پس دیگه نمی‌شه net_profit_pct
        # رو مستقیم مقایسه کرد (چون این دیگه «همون معاملات، فقط با/بدون کارمزد»
        # نیست، بلکه «دو سایزگذاری متفاوت» است). چیزی که واقعاً باید تضمین بشه
        # اینه که وقتی fee/slippage صفره هیچ کارمزدی کسر نشه، و وقتی غیرصفره
        # است واقعاً کارمزد کسر بشه.
        assert bt_with_costs.total_fees_paid > 0
        assert result_no["total_fees_paid"] == 0


def test_backtester_signal_execution_separation():
    """تست اینکه اجرا رو کندل بعدی انجام می‌شه، نه همون کندل سیگنال"""
    from data_fetcher import generate_synthetic_data
    from strategy import TrendFollowRSIStrategy
    from risk_manager import RiskConfig
    from backtester import Backtester

    df = generate_synthetic_data(n=300, seed=2)
    strat = TrendFollowRSIStrategy()
    bt = Backtester(df, strat, RiskConfig(account_balance=1000, risk_per_trade_pct=1))
    bt.run()

    signals_df = strat.generate_signals(df)
    for trade in bt.trades:
        entry_time = trade["entry_time"]
        # زمان ورود معامله باید یکی از تاریخ‌های موجود تو دیتافریم باشه (یعنی رو یه کندل واقعی اجرا شده)
        assert entry_time in signals_df["date"].values or entry_time in range(len(signals_df))


def test_backtester_short_disabled_by_default():
    """ایراد ۱: پیش‌فرض allow_short=False - سیگنال -1 فقط باید پوزیشن لانگ باز رو ببنده، پوزیشن شورت باز نکنه"""
    import pandas as pd
    from risk_manager import RiskConfig
    from backtester import Backtester

    class AlwaysSellStrategy:
        name = "always_sell_test"
        def generate_signals(self, df):
            df = df.copy()
            df["signal"] = -1  # همیشه سیگنال فروش، حتی بدون پوزیشن باز
            return df

    from data_fetcher import generate_synthetic_data
    df = generate_synthetic_data(n=100, seed=42)
    strat = AlwaysSellStrategy()
    bt = Backtester(df, strat, RiskConfig(account_balance=1000, risk_per_trade_pct=1), allow_short=False)
    bt.run()
    # چون allow_short=False است و هیچ‌وقت پوزیشن لانگ باز نشده (سیگنال همیشه -1 بوده)، نباید هیچ معامله‌ای ثبت بشه
    assert len(bt.trades) == 0


def test_backtester_short_enabled():
    """ایراد ۱: با allow_short=True، سیگنال -1 باید واقعاً پوزیشن شورت باز کنه و سود/زیانش برعکس لانگ باشه"""
    import pandas as pd
    from risk_manager import RiskConfig
    from backtester import Backtester

    # قیمت به‌صورت پیوسته و قطعی نزولیه؛ یه استراتژی که فقط یه بار سیگنال -1 می‌ده و بعد نگه می‌داره
    n = 60
    dates = pd.date_range("2024-01-01", periods=n, freq="D")
    close = [1000 - i * 5 for i in range(n)]  # قیمت پیوسته نزولی
    df = pd.DataFrame({
        "date": dates, "open": close, "high": [c * 1.01 for c in close],
        "low": [c * 0.99 for c in close], "close": close, "volume": [1000] * n,
    })

    class OneShotShortStrategy:
        name = "one_shot_short_test"
        def generate_signals(self, df):
            df = df.copy()
            df["signal"] = 0
            df.loc[df.index[20], "signal"] = -1  # بعد از دوره گرم‌کردن ATR (۱۴ کندل)، وگرنه dropna حذفش می‌کنه
            return df

    strat = OneShotShortStrategy()
    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=1, fee_pct=0, slippage_pct=0)
    bt = Backtester(df, strat, rc, allow_short=True)
    result = bt.run()

    assert len(bt.trades) >= 1
    short_trades = [t for t in bt.trades if t["side"] == "short"]
    assert len(short_trades) >= 1
    # چون قیمت پیوسته نزولیه، پوزیشن شورت باید سود بده (خلاف پوزیشن لانگ که تو همین شرایط ضرر می‌داد)
    assert short_trades[0]["pnl"] > 0


def test_backtester_simultaneous_stop_target():
    """ایراد ۲: وقتی یه کندل هم به حد ضرر هم به حد سود می‌رسه، باید طبق قانون محافظه‌کارانه (اول استاپ) رفتار کنه"""
    import pandas as pd
    from risk_manager import RiskConfig
    from backtester import Backtester

    n = 40
    dates = pd.date_range("2024-01-01", periods=n, freq="D")
    # کندل شماره ۲۰ (بعد از دوره گرم‌کردن ATR): high و low هر دو به‌اندازه کافی باز هستن که هم استاپ هم تارگت رو لمس کنن
    open_ = [100.0] * n
    high = [101.0] * n
    low = [99.0] * n
    close = [100.0] * n
    high[20] = 110.0   # این کندل هم استاپ (فرضی پایین‌تر) هم تارگت (فرضی بالاتر) رو می‌زنه
    low[20] = 90.0
    df = pd.DataFrame({"date": dates, "open": open_, "high": high, "low": low, "close": close, "volume": [1000]*n})

    class OneShotBuyStrategy:
        name = "one_shot_buy_test"
        def generate_signals(self, df):
            df = df.copy()
            df["signal"] = 0
            df.loc[df.index[19], "signal"] = 1  # سیگنال خرید یه کندل قبل از کندل پرنوسان (اجرا می‌شه رو کندل ۲۰)
            return df

    strat = OneShotBuyStrategy()
    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=1, fee_pct=0, slippage_pct=0,
                     atr_stop_multiplier=1.0, atr_target_multiplier=1.0)

    bt_conservative = Backtester(df, strat, rc, conservative_stop_priority=True)
    bt_conservative.run()
    assert len(bt_conservative.trades) >= 1
    assert bt_conservative.trades[0]["reason"] == "stop"  # پیش‌فرض: اول استاپ در نظر گرفته بشه

    bt_optimistic = Backtester(df, strat, rc, conservative_stop_priority=False)
    bt_optimistic.run()
    assert len(bt_optimistic.trades) >= 1
    assert bt_optimistic.trades[0]["reason"] == "target"  # حالت مقابل برای مقایسه


def test_backtester_atr_no_lookahead():
    """ایراد ۳: ATR استفاده‌شده برای محاسبه حد ضرر باید مال کندل سیگنال باشه، نه کندل اجرا"""
    import pandas as pd
    from indicators import atr as atr_func
    from risk_manager import RiskConfig
    from backtester import Backtester

    n = 60
    dates = pd.date_range("2024-01-01", periods=n, freq="D")
    # نوسان قبل از کندل ۲۰ کم، بعدش ناگهان خیلی زیاد می‌شه - تا فرق بین ATR سیگنال و ATR اجرا مشخص باشه
    high, low, close = [], [], []
    price = 100.0
    for i in range(n):
        vol = 0.5 if i < 20 else 10.0
        high.append(price + vol)
        low.append(price - vol)
        close.append(price)
    df = pd.DataFrame({"date": dates, "open": close, "high": high, "low": low, "close": close, "volume": [1000]*n})

    class SignalAtCandle19:
        name = "atr_lag_test"
        def generate_signals(self, df):
            df = df.copy()
            df["signal"] = 0
            df.loc[df.index[19], "signal"] = 1  # سیگنال درست قبل از جهش نوسان (کندل ۱۹، نوسان کم)
            return df

    strat = SignalAtCandle19()
    rc = RiskConfig(account_balance=10000, risk_per_trade_pct=1, fee_pct=0, slippage_pct=0, atr_stop_multiplier=2.0)
    bt = Backtester(df, strat, rc)
    bt.run()

    assert len(bt.trades) >= 1
    signals_df = strat.generate_signals(df)
    df_with_atr = signals_df.copy()
    df_with_atr["atr"] = atr_func(df_with_atr, 14)
    atr_at_signal_candle = df_with_atr["atr"].iloc[19]   # ATR کندل سیگنال (۱۹) - نوسان کم
    atr_at_execution_candle = df_with_atr["atr"].iloc[20]  # ATR کندل اجرا (۲۰) - نوسان بالا
    assert atr_at_execution_candle > atr_at_signal_candle * 2  # پیش‌شرط: این دو واقعاً خیلی متفاوتن

    entry_price = bt.trades[0]["entry_price"]
    actual_stop = bt.trades[0]["stop_loss"]
    expected_stop_with_signal_atr = entry_price - rc.atr_stop_multiplier * atr_at_signal_candle
    expected_stop_with_execution_atr = entry_price - rc.atr_stop_multiplier * atr_at_execution_candle

    # حد ضرر واقعی باید به ATR کندل سیگنال نزدیک باشه، نه ATR کندل اجرا (که خیلی بزرگ‌تره)
    assert abs(actual_stop - expected_stop_with_signal_atr) < abs(actual_stop - expected_stop_with_execution_atr)


def test_backtester_no_double_fee_counting():
    """ایراد بازبینی ۱: کارمزد ورود قبلاً هم مستقیم از balance هم داخل pnl کسر می‌شد (دوبار)"""
    from data_fetcher import generate_synthetic_data
    from strategy import STRATEGIES
    from risk_manager import RiskConfig
    from backtester import Backtester

    df = generate_synthetic_data(n=300, seed=1)
    strat = STRATEGIES["trend_follow_rsi"]()
    bt = Backtester(df, strat, RiskConfig(account_balance=1000, risk_per_trade_pct=1))
    result = bt.run()

    if result["total_trades"] > 0:
        # net_profit باید دقیقاً برابر باشه با: مجموع pnl خام معاملات - کل کارمزد
        # (نه اینکه کارمزد دوبار کم شده باشه). pnl هر معامله از قبل شامل کارمزدشه،
        # پس net_profit باید دقیقاً مساوی مجموع pnl معاملات باشه (بدون کسر اضافه‌تر)
        sum_pnl = round(sum(t["pnl"] for t in bt.trades), 2)
        assert abs(result["net_profit"] - sum_pnl) < 0.05, \
            f"net_profit ({result['net_profit']}) با مجموع pnl معاملات ({sum_pnl}) نمی‌خونه - نشونه کسر اضافه کارمزد"


def test_backtester_end_of_data_position_closed():
    """ایراد بازبینی ۲: پوزیشن باز مانده در انتهای دیتاست قبلاً نادیده گرفته می‌شد"""
    from risk_manager import RiskConfig
    from backtester import Backtester

    class AlwaysBuyOnceStrategy:
        name = "always_buy_once"

        def generate_signals(self, df):
            df = df.copy()
            df["signal"] = 0
            # بعد از دوره گرم‌کردن ATR (۱۴ کندل) یه سیگنال خرید می‌ده، هیچ‌وقت سیگنال بستن نمی‌ده
            df.loc[df.index[20], "signal"] = 1
            return df

    from data_fetcher import generate_synthetic_data
    df = generate_synthetic_data(n=60, seed=3)
    # حد ضرر/سود خیلی دور می‌ذاریم تا مطمئن بشیم تا انتهای دیتاست خورده نمی‌شن
    # و پوزیشن واقعاً «باز مانده در انتها» باشه، نه اینکه زودتر با stop/target بسته بشه
    wide_risk = RiskConfig(account_balance=1000, risk_per_trade_pct=1,
                            atr_stop_multiplier=50.0, atr_target_multiplier=50.0)
    bt = Backtester(df, AlwaysBuyOnceStrategy(), wide_risk)
    result = bt.run()

    assert result["total_trades"] >= 1, "پوزیشن باز مانده در انتها باید بسته و ثبت بشه"
    assert bt.trades[-1]["reason"] == "end_of_data"
    assert bt.engine.state.position is None, "بعد از پایان run() نباید پوزیشن باز باقی بمونه"


def test_probability_scorer_no_nan_leak_into_labels():
    """ایراد بازبینی ۴: ردیف‌های آخر (future_return=NaN) قبلاً label=0 غلط می‌گرفتن"""
    from data_fetcher import generate_synthetic_data
    from probability_scorer import build_features, ProbabilityScorer

    df = generate_synthetic_data(n=200, seed=4)
    horizon = 5
    data, feature_cols = build_features(df, horizon=horizon)

    # ردیف‌های آخر (به‌اندازه horizon) باید label نامعلوم (NaN) داشته باشن، نه 0 قطعی
    tail_labels = data["label"].iloc[-horizon:]
    assert tail_labels.isna().all(), "لیبل کندل‌های بدون future_return معلوم باید NaN باشه، نه صفر"

    scorer = ProbabilityScorer(horizon=horizon)
    fit_result = scorer.fit(df)
    # ⚠️ توجه: بعد از اصلاح leakage (بررسی خارجی دور سوم #4)، دیگر
    # train_samples + test_samples == کل داده‌ی معتبر نیست - چون `horizon`
    # نمونه‌ی آخر train عمداً "purge" (حذف) می‌شوند تا لیبل هیچ نمونه‌ی
    # train‌ای از داخل بازه‌ی test نیامده باشد (نگاه کن به
    # probability_scorer._purged_train_end). پس رابطه‌ی درست این است:
    assert fit_result["train_samples"] + fit_result["test_samples"] + fit_result["purged_samples"] == \
        len(data.dropna(subset=feature_cols + ["label"]))
    assert fit_result["purged_samples"] == horizon, "باید دقیقاً horizon نمونه از مرز train/test حذف (purge) شود"

    # score_latest باید همچنان روی آخرین کندل کار کنه (با اینکه future_return اون نامعلومه)
    score = scorer.score_latest(df)
    assert 0.0 <= score["probability_up"] <= 1.0


def test_bot_news_filter_result_surfaced():
    """ایراد بازبینی ۵: فیلتر اخبار محاسبه می‌شد ولی هیچ‌جا برگردونده نمی‌شد"""
    from bot import run_backtest

    results, _ = run_backtest(
        "BTC/USDT", "crypto", "trend_follow_rsi", account_balance=1000, risk_pct=1,
        use_synthetic=True, news_filter=True,
    )
    # چون از داده مصنوعی استفاده می‌شه، fetch اخبار واقعی fail می‌شه و باید error برگرده،
    # نه اینکه بی‌سروصدا گم بشه - نکته اینه که کلید news_filter اصلاً تو نتیجه باشه
    assert "news_filter" in results


def test_paper_trader_is_stateful():
    """ایراد بازبینی ۶: پیپر تریدینگ باید پوزیشن باز/balance رو بین دو تا poll جدا حفظ کنه"""
    import os
    from data_fetcher import generate_synthetic_data
    from strategy import STRATEGIES
    from risk_manager import RiskConfig
    from paper_trader import PaperTrader

    state_path = "test_paper_state.json"
    if os.path.exists(state_path):
        os.remove(state_path)

    strat = STRATEGIES["trend_follow_rsi"]()
    risk_config = RiskConfig(account_balance=1000, risk_per_trade_pct=1)
    full_df = generate_synthetic_data(n=200, seed=7)

    try:
        trader1 = PaperTrader("TEST/USDT", "crypto", strat, risk_config, state_path=state_path)
        # اولین poll فقط warm-up است: هیچ معامله‌ای از تاریخچه نباید ساخته شود.
        n1 = trader1.poll_once(full_df.iloc[:120].reset_index(drop=True))
        status_after_first = trader1.status()
        assert n1 == 0
        assert status_after_first["total_trades"] == 0
        assert status_after_first["last_processed_date"] is not None

        # شبیه‌سازی ری‌استارت اسکریپت: یه PaperTrader جدید از روی همون فایل state بسازیم
        trader2 = PaperTrader("TEST/USDT", "crypto", strat, risk_config, state_path=state_path)
        assert trader2.status()["balance"] == status_after_first["balance"], \
            "balance باید از فایل state بارگذاری بشه، نه از نو شروع بشه"
        assert trader2.status()["total_trades"] == status_after_first["total_trades"]

        # دومین poll: کل داده (شامل نیمه اول که قبلاً پردازش شده + نیمه دوم جدید)
        n2 = trader2.poll_once(full_df.reset_index(drop=True))
        # باید فقط کندل‌های *جدید* (بعد از last_processed_date قبلی) پردازش بشن،
        # نه کل ۲۰۰ کندل از اول - این دقیقاً چیزیه که قبلاً stateful نبود
        assert n2 > 0
        assert n2 < 120, "poll دوم نباید کندل‌هایی که poll اول قبلاً پردازش کرده رو دوباره پردازش کنه"
    finally:
        # ⚠️ اصلاح باگ واقعی (همون چیزی که بررسی خارجی به‌عنوان «artifact باقی‌مانده
        # در ZIP: test_paper_state.json.bak» گزارش کرده بود): _save_state هر بار
        # قبل از نوشتن state جدید، یک نسخه‌ی .bak از state قبلی می‌سازد (برای
        # اصلاح Medium «نوشتن اتمیک» - نگاه کن به paper_trader._atomic_write_json).
        # این تست چون poll_once را دوبار صدا می‌زند، دقیقاً چنین فایل .bak ای
        # تولید می‌کند - ولی cleanup قبلی فقط خودِ state_path را پاک می‌کرد،
        # نه state_path + ".bak" را، پس این فایل بعد از هر اجرای تست در دایرکتوری
        # پروژه باقی می‌ماند. الان هر دو پاک می‌شوند.
        if os.path.exists(state_path):
            os.remove(state_path)
        if os.path.exists(state_path + ".bak"):
            os.remove(state_path + ".bak")


def test_decision_engine():
    from data_fetcher import generate_synthetic_data
    from multi_factor import analyze_crypto
    from decision_engine import make_final_decision

    df = generate_synthetic_data(n=100, seed=7, start_price=1000)
    report = analyze_crypto("تست تصمیم", df, use_news=False)

    # حالت هم‌جهت (هر دو صعودی)
    ai_agree = {"recommendation": "BUY", "confidence_pct": 70}
    decision1 = make_final_decision(report, ai_agree)
    # agreement حالا سه‌حالته است: "agree" اگه ربات هم صعودی باشه، "partial" اگه
    # خنثی باشه، و فقط وقتی ربات واقعاً نزولی باشه ("down") باید "disagree" بشه
    assert decision1.agreement in ("agree", "partial") or report.final_score < -0.15

    # حالت ناهم‌جهت اجباری
    class FakeReport:
        symbol = "تست جعلی"
        final_score = 0.6
        recommendation = "تمایل به خرید"
        factors = []
        time_horizon = "میان‌مدت (این هفته تا چند هفته آینده)"
    ai_disagree = {"recommendation": "SELL", "confidence_pct": 80}
    decision2 = make_final_decision(FakeReport(), ai_disagree)
    assert decision2.agreement == "disagree"
    assert decision2.label == "صبر کن / کاری نکن"

    # حالت partial: یکی از دو منبع خنثی/HOLD - نباید به‌اشتباه "agree" حساب بشه
    ai_hold = {"recommendation": "HOLD", "confidence_pct": 50}
    decision3 = make_final_decision(FakeReport(), ai_hold)
    assert decision3.agreement == "partial"


def test_watchlist_end_to_end():
    from watchlist_analysis import analyze_watchlist
    import os
    reports, journal_ids = analyze_watchlist(use_synthetic=True, use_news=False, use_ai=False,
                                              record_to_journal=False)
    assert len(reports) == 4  # عیار، سیلور، BTC، ETH
    for r, price in reports:
        assert price > 0


def test_ai_second_opinion_parsing():
    from ai_second_opinion import _parse_structured_line
    text = "این یک تحلیل نمونه است.\nRECOMMENDATION: BUY | CONFIDENCE: 65% | HORIZON: MEDIUM"
    rec, conf, horizon = _parse_structured_line(text)
    assert rec == "BUY"
    assert conf == 65
    assert horizon == "MEDIUM"


def test_time_horizon_estimation():
    from data_fetcher import generate_synthetic_data
    from multi_factor import analyze_crypto
    df = generate_synthetic_data(n=100, seed=7, start_price=1000)
    report = analyze_crypto("تست افق", df, use_news=False)
    assert report.time_horizon != ""


def test_telegram_formatting():
    from decision_engine import FinalDecision
    from telegram_notifier import format_decision_for_telegram
    d = FinalDecision(symbol="تست", label="خرید", confidence_pct=70, reasoning="دلیل تست",
                       bot_score=0.5, ai_score=0.6, agreement="agree", time_horizon="کوتاه‌مدت")
    text = format_decision_for_telegram(d)
    assert "تست" in text and "خرید" in text


if __name__ == "__main__":
    check("اندیکاتورها", test_indicators)
    check("استراتژی‌ها و بک‌تستر", test_strategies_and_backtest)
    check("کارمزد و اسلیپیج بک‌تستر", test_backtester_fees_and_slippage)
    check("تفکیک کندل سیگنال از اجرا", test_backtester_signal_execution_separation)
    check("شورت غیرفعال به‌طور پیش‌فرض", test_backtester_short_disabled_by_default)
    check("شورت با allow_short=True", test_backtester_short_enabled)
    check("برخورد هم‌زمان استاپ و تارگت", test_backtester_simultaneous_stop_target)
    check("عدم lookahead در ATR", test_backtester_atr_no_lookahead)
    check("عدم کسر دوبار کارمزد ورود", test_backtester_no_double_fee_counting)
    check("بستن پوزیشن باز در انتهای دیتاست", test_backtester_end_of_data_position_closed)
    check("عدم نشت NaN به لیبل امتیازدهی احتمالاتی", test_probability_scorer_no_nan_leak_into_labels)
    check("برگشت نتیجه فیلتر اخبار در bot.py", test_bot_news_filter_result_surfaced)
    check("پیپر تریدینگ واقعاً stateful", test_paper_trader_is_stateful)
    check("مدیریت ریسک", test_risk_manager)
    check("سقف نقدینگی/لوریج مدیریت ریسک (ضد اهرم پنهان)", test_risk_manager_notional_cap)
    check("ریسک واقعی شامل کارمزد/اسلیپیج", test_risk_manager_real_risk_includes_costs)
    check("اسکنر", test_screener)
    check("امتیازدهی احتمالاتی", test_probability_scorer)
    check("تست robustness", test_robustness)
    check("منطق تحلیل اخبار", test_news_analyzer_logic)
    check("تحلیل چندعاملی", test_multi_factor)
    check("حافظه و یادگیری (roundtrip کامل)", test_trade_journal_roundtrip)
    check("موتور تصمیم نهایی", test_decision_engine)
    check("واچ‌لیست سرتاسری", test_watchlist_end_to_end)
    check("پارس خروجی ساختاریافته AI", test_ai_second_opinion_parsing)
    check("تخمین افق زمانی", test_time_horizon_estimation)
    check("فرمت‌بندی پیام تلگرام", test_telegram_formatting)

    print(f"\n{'='*50}\nنتیجه نهایی: {len(PASS)} موفق, {len(FAIL)} ناموفق\n{'='*50}")
    if FAIL:
        print("موارد ناموفق:")
        for name, err in FAIL:
            print(f"  - {name}: {err}")
        sys.exit(1)
    else:
        print("همه تست‌ها موفق بودند. ✅")
