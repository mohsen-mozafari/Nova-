"""
test_review_fixes_round3.py

تست‌های مستقل برای دور *سوم* بررسی خارجی (بعد از نسخه‌ای که ۱۴ ایراد دور قبل
را اصلاح کرده بود). مثل test_review_fixes.py، بدون pytest هم قابل اجراست:
    python3 test_review_fixes_round3.py
ولی توابع `test_*` با pytest هم standard discovery می‌شوند (بخشی از `pytest -q`).

هر بخش به همون شماره‌ی ایراد در بررسی خارجی دور سوم اشاره می‌کند (شماره‌ها
مستقل از دور قبل‌اند - نگاه کن به توضیح هر تابع).
"""
import os
import shutil
import tempfile

import numpy as np
import pandas as pd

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


# ==================================================================== #1: Shared cash واقعاً مشترک است
def test_shared_cash_blocks_concurrent_overcommit():
    """
    دقیقاً سناریوی بررسی خارجی: دو engine (BTC/ETH) با یک cash=1000 مشترک.
    قبل از این اصلاح، هر دو می‌توانستند تا ۱۰۰۰ دلار (مجموعاً ۲۰۰۰) پوزیشن
    بگیرند چون free_cash() نقدینگی رزروشده را کم نمی‌کرد.
    """
    from risk_manager import RiskConfig
    from trading_engine import TradingEngine
    from portfolio_risk_manager import PortfolioRiskManager

    portfolio = PortfolioRiskManager(total_cash=1000, max_portfolio_risk_pct=90.0)
    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=50.0, max_portfolio_risk_pct=90.0,
                     fee_pct=0, slippage_pct=0, atr_stop_multiplier=0.5, atr_target_multiplier=50.0,
                     max_leverage=1.0, max_position_notional_pct=100.0)

    engine_btc = TradingEngine(rc, portfolio=portfolio, symbol="BTC")
    engine_eth = TradingEngine(rc, portfolio=portfolio, symbol="ETH")

    engine_btc.process_candle(open_price=100, high=100.2, low=99.8, close=100, date="d0", signal=1, atr_value=1.0)
    engine_btc.process_candle(open_price=100, high=100.2, low=99.8, close=100, date="d1", signal=0, atr_value=1.0)
    assert engine_btc.state.position is not None, "BTC باید بتواند اولین پوزیشن را با نقدینگی کامل باز کند"

    engine_eth.process_candle(open_price=200, high=200.2, low=199.8, close=200, date="d0", signal=1, atr_value=1.0)
    engine_eth.process_candle(open_price=200, high=200.2, low=199.8, close=200, date="d1", signal=0, atr_value=1.0)
    assert engine_eth.state.position is None, (
        "ETH نباید بتواند پوزیشن باز کند - تمام نقدینگی مشترک (۱۰۰۰) قبلاً توسط BTC رزرو شده"
    )

    btc_notional = engine_btc.state.position["position_size"] * engine_btc.state.position["entry_price"]
    assert abs(btc_notional - 1000.0) < 1e-6
    assert abs(portfolio.free_cash() - 0.0) < 1e-6, "بعد از رزرو کامل، نقدینگی آزاد باید صفر باشد"
    assert abs(portfolio.cash - 1000.0) < 1e-6, "نقدینگی خام (cash) فقط با pnl واقعی‌شده تغییر می‌کند، نه با رزرو"


def test_reserve_and_release_round_trip_restores_free_cash():
    """بعد از بسته‌شدن پوزیشن، نقدینگی رزروشده باید کامل آزاد شود و روی cash فقط pnl واقعی اعمال شود."""
    from risk_manager import RiskConfig
    from trading_engine import TradingEngine
    from portfolio_risk_manager import PortfolioRiskManager

    portfolio = PortfolioRiskManager(total_cash=1000, max_portfolio_risk_pct=90.0)
    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=50.0, max_portfolio_risk_pct=90.0,
                     fee_pct=0, slippage_pct=0, atr_stop_multiplier=1.0, atr_target_multiplier=1.0,
                     max_leverage=1.0, max_position_notional_pct=100.0)
    engine = TradingEngine(rc, portfolio=portfolio, symbol="BTC")

    engine.process_candle(open_price=100, high=100.5, low=99.5, close=100, date="d0", signal=1, atr_value=1.0)
    engine.process_candle(open_price=100, high=102, low=99.5, close=101.5, date="d1", signal=0, atr_value=1.0)
    assert engine.state.position is None, "پوزیشن باید با برخورد تارگت بسته شده باشد"
    assert len(engine.state.trades) == 1

    # بعد از بسته‌شدن، هیچ نقدینگی‌ای نباید رزرو مانده باشد
    assert abs(portfolio.total_reserved_cash - 0.0) < 1e-6, "reserved_cash باید بعد از close دقیقاً صفر شود"
    # و نقدینگی آزاد باید دوباره برابر cash (که با pnl واقعی تغییر کرده) باشد
    assert abs(portfolio.free_cash() - portfolio.cash) < 1e-6
    assert portfolio.cash != 1000.0, "cash باید با pnl واقعی این معامله تغییر کرده باشد"


def test_reserve_position_is_atomic_check_and_register():
    """
    reserve_position باید هم چک هم ثبت را با هم انجام دهد - یعنی اگر رد شود،
    هیچ ریسک/نقدینگی‌ای ثبت نشده باشد (نه این‌که can_open/register_open جدا
    باشند و بین آن‌ها یک پنجره‌ی race باز بماند).
    """
    from portfolio_risk_manager import PortfolioRiskManager

    portfolio = PortfolioRiskManager(total_cash=100, max_portfolio_risk_pct=90.0)
    allowed1, _ = portfolio.reserve_position("BTC", risk_pct=10.0, cash_amount=80.0)
    assert allowed1
    allowed2, reason2 = portfolio.reserve_position("ETH", risk_pct=10.0, cash_amount=50.0)
    assert not allowed2, "باید رد شود چون فقط ۲۰ نقدینگی آزاد مانده (۱۰۰-۸۰) ولی ۵۰ درخواست شده"
    assert "نقدینگی" in reason2
    # وضعیت پورتفولیو نباید از رد شدن ETH تغییر کرده باشد
    status = portfolio.status()
    assert status["per_symbol"].get("ETH", {}).get("reserved_cash", 0.0) == 0.0


# ==================================================================== #2: Portfolio persistence
def test_portfolio_state_persists_across_restart():
    """
    ⚠️ مهم‌ترین ایراد گزارش‌شده در دور سوم: state پورتفولیو (نقدینگی/ریسک/
    نقدینگی رزروشده) باید در یک فایل مشترک ذخیره شود و بعد از «ری‌استارت»
    (ساختن یک MultiSymbolPaperTrader تازه با همون state_dir) دوباره برگردد -
    نه این‌که به مقدار اولیه صفر/کامل برگردد در حالی که نمادها هنوز پوزیشن
    باز دارند.
    """
    from paper_trader import MultiSymbolPaperTrader
    from strategy import STRATEGIES

    d = tempfile.mkdtemp()
    try:
        cfg = {
            "BTC": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
            "ETH": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
        }
        mt = MultiSymbolPaperTrader(cfg, total_cash=1000, max_portfolio_risk_pct=50.0, state_dir=d)
        allowed, reason = mt.portfolio.reserve_position("BTC", risk_pct=10.0, cash_amount=400.0)
        assert allowed, reason
        mt._save_portfolio_state()
        assert os.path.exists(mt.portfolio_state_path)

        mt2 = MultiSymbolPaperTrader(cfg, total_cash=1000, max_portfolio_risk_pct=50.0, state_dir=d)
        assert mt2.portfolio.status() == mt.portfolio.status(), "state پورتفولیو باید عیناً بعد از ری‌استارت برگردد"
        assert mt2.portfolio.free_cash() == 600.0
    finally:
        shutil.rmtree(d)


# ==================================================================== #3/#4: Purged train/test split + walk-forward
def test_probability_scorer_fit_purges_leaking_train_samples():
    """
    قبلاً train دقیقاً تا مرز test می‌رفت - یعنی آخرین `horizon` نمونه‌ی train
    لیبلی داشتند که از داخل بازه‌ی test محاسبه شده بود (leakage). الان باید
    دقیقاً `horizon` نمونه از این مرز حذف (purge) شده باشد.
    """
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer, build_features

    df = generate_synthetic_data(n=400, seed=5)
    horizon = 6
    scorer = ProbabilityScorer(horizon=horizon)
    result = scorer.fit(df, calibrate=False)

    data, feature_cols = build_features(df, horizon)
    total_valid = len(data.dropna(subset=feature_cols + ["label"]))

    assert result["purged_samples"] == horizon, "باید دقیقاً horizon نمونه از مرز train/test حذف شود"
    assert result["train_samples"] + result["test_samples"] + result["purged_samples"] == total_valid


def test_walk_forward_validate_purges_each_fold():
    """هر fold از walk_forward_validate هم باید همون horizon نمونه را از مرز train/test آن fold حذف کند."""
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer

    df = generate_synthetic_data(n=500, seed=9)
    horizon = 7
    scorer = ProbabilityScorer(horizon=horizon)
    result = scorer.walk_forward_validate(df, n_folds=4, min_train_size=150)
    assert result["status"] == "ok"
    for fold in result["per_fold"]:
        assert fold["purged_samples"] == horizon


# ==================================================================== #6: Calibration واقعی (نه فقط اندازه‌گیری)
def test_probability_scorer_applies_real_calibration_when_enough_data():
    """با داده‌ی کافی، مدل باید واقعاً از CalibratedClassifierCV (Platt scaling) استفاده کند، نه LogisticRegression خام."""
    from sklearn.calibration import CalibratedClassifierCV
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer

    df = generate_synthetic_data(n=600, seed=13, drift=0.0008, vol=0.015)
    scorer = ProbabilityScorer(horizon=5)
    result = scorer.fit(df, calibrate=True)

    assert result["calibration_used"] is True
    assert isinstance(scorer.model, CalibratedClassifierCV)
    # score_latest باید همچنان کار کند (رابط predict_proba یکسان است)
    score = scorer.score_latest(df)
    assert 0.0 <= score["probability_up"] <= 1.0


def test_probability_scorer_falls_back_without_calibration_flag():
    """با calibrate=False، باید رفتار قدیمی (LogisticRegression خام) حفظ شود."""
    from sklearn.linear_model import LogisticRegression
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer

    df = generate_synthetic_data(n=300, seed=14)
    scorer = ProbabilityScorer(horizon=5)
    result = scorer.fit(df, calibrate=False)
    assert result["calibration_used"] is False
    assert isinstance(scorer.model, LogisticRegression)


# ==================================================================== #8: Causal alignment (نه نزدیک‌ترین، فقط عقب)
def test_align_time_series_never_uses_future_data():
    """
    برای هر تاریخ مرجع، تاریخ متناظرِ انتخاب‌شده در دیتافریم دیگر هرگز نباید
    *بعد* از تاریخ مرجع باشد (قبلاً با direction="nearest" ممکن بود باشد).
    """
    from data_fetcher import align_time_series

    dates_b = pd.date_range("2026-08-01", periods=15, freq="D")
    df_b = pd.DataFrame({"date": dates_b, "close": np.arange(15) + 200.0})
    dates_a = pd.date_range("2026-08-01", periods=5, freq="3D")  # هر ۳ روز یک‌بار
    df_a = pd.DataFrame({"date": dates_a, "close": np.arange(5) + 100.0})

    aligned = align_time_series({"a": df_a, "b": df_b}, tolerance="2D")
    violations = (aligned["a"]["date"].values > aligned["b"]["date"].values).sum()
    assert violations == 0, "هیچ تاریخ هم‌ترازشده‌ای نباید از تاریخ مرجع جلوتر باشد"


# ==================================================================== #9: Multi-horizon: اولین کندل در/بعد از هدف
def test_multi_horizon_uses_first_available_on_or_after_target():
    """
    قبلاً نزدیک‌ترین کندل به تاریخ هدف انتخاب می‌شد (می‌توانست تا ۲ روز *جلوتر*
    از افق واقعی برود). الان باید اولین کندلِ در همان تاریخ یا بعد از آن باشد.
    """
    import trade_journal as tj
    from datetime import datetime, timezone

    analysis_dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
    entry = {
        "date": analysis_dt.isoformat(), "price_at_analysis": 100.0,
        "symbol": "TEST", "multi_horizon_returns": {"1": None},
    }
    # داده‌ای که دقیقاً روز هدف (analysis_dt + 1 روز) را ندارد، ولی یک روز بعدش را دارد
    dates = [analysis_dt, analysis_dt + pd.Timedelta(days=2)]
    hist_df = pd.DataFrame({"date": dates, "close": [100.0, 110.0]})
    now = analysis_dt + pd.Timedelta(days=5)

    changed = tj._fill_multi_horizon_returns(entry, lambda sym: hist_df, now)
    assert changed
    # هدف = day+1؛ نزدیک‌ترین کاندید *در یا بعد از* آن day+2 است (نه day+0 که قبل از هدف است)
    assert entry["multi_horizon_returns"]["1"] == 10.0, "باید از اولین کندل در/بعد از هدف (نه قبل از آن) استفاده کند"


# ==================================================================== #10/#11: Portfolio-level circuit breaker
def test_portfolio_level_circuit_breaker_trips_on_aggregate_drawdown():
    """
    equity کل پورتفولیو (نه فقط یک نماد) باید بتواند circuit breaker مشترک
    را فعال کند و جلوی ورود جدید روی *همه‌ی* نمادها را بگیرد.
    """
    from paper_trader import MultiSymbolPaperTrader
    from strategy import STRATEGIES
    from risk_manager import RiskConfig
    from trading_engine import TradingEngine

    d = tempfile.mkdtemp()
    try:
        cfg = {
            "BTC": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
            "ETH": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
        }
        mt = MultiSymbolPaperTrader(cfg, total_cash=1000, max_portfolio_risk_pct=90.0, state_dir=d)

        rc = RiskConfig(account_balance=1000, risk_per_trade_pct=50.0, max_portfolio_risk_pct=90,
                         fee_pct=0, slippage_pct=0, atr_stop_multiplier=0.5, atr_target_multiplier=50.0,
                         max_leverage=1.0, max_position_notional_pct=100.0)
        engine = TradingEngine(rc, portfolio=mt.portfolio, symbol="BTC")
        mt.traders["BTC"].engine = engine
        engine.process_candle(open_price=100, high=100.2, low=99.8, close=100, date="d0", signal=1, atr_value=1.0)
        engine.process_candle(open_price=100, high=100.2, low=99.8, close=100, date="d1", signal=0, atr_value=1.0)
        assert engine.state.position is not None

        allowed0, _ = mt._portfolio_breaker_check({"BTC": 100.0})
        assert allowed0, "چک اول روز باید مجاز باشد (equity پایه ثبت می‌شود)"

        # افت ۴٪ در قیمت BTC روی یک پوزیشن به‌اندازه‌ی کل نقدینگی -> افت معادل در equity کل پورتفولیو
        allowed1, reasons1 = mt._portfolio_breaker_check({"BTC": 96.0})
        assert not allowed1, "افت equity کل پورتفولیو باید circuit breaker سطح-پورتفولیو را فعال کند"
        assert any("ضرر روزانه" in r for r in reasons1)
    finally:
        shutil.rmtree(d)


# ==================================================================== #7: Three-way Train/Validation/Final-Test split
def test_three_way_split_purges_between_all_segments():
    """
    ⚠️ پیاده‌سازی بخشی از Priority 2 بررسی خارجی (#7 - نبود سه‌بخشی مستقل
    Train/Validation/Final-Test). باید دقیقاً horizon روز فاصله (purge) بین
    هر دو بخش مجاور باشد و هیچ هم‌پوشانی‌ای وجود نداشته باشد.
    """
    from data_fetcher import generate_synthetic_data
    from probability_scorer import three_way_split

    horizon = 5
    df = generate_synthetic_data(n=800, seed=21, drift=0.0006, vol=0.014)
    train_df, val_df, test_df = three_way_split(df, horizon=horizon, test_frac=0.15, validation_frac=0.15)

    assert len(train_df) + len(val_df) + len(test_df) < len(df), "باید کمتر از کل باشد (نمونه‌های purge‌شده حذف شده‌اند)"

    gap_train_val = (val_df["date"].iloc[0] - train_df["date"].iloc[-1]).days
    gap_val_test = (test_df["date"].iloc[0] - val_df["date"].iloc[-1]).days
    assert gap_train_val >= horizon, "باید حداقل horizon روز فاصله بین train و validation باشد"
    assert gap_val_test >= horizon, "باید حداقل horizon روز فاصله بین validation و final test باشد"


def test_evaluate_final_test_works_on_untouched_segment():
    """evaluate_final_test باید روی داده‌ای که fit() اصلاً ندیده، کار کند و معیارهای معتبر برگرداند."""
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer, three_way_split

    df = generate_synthetic_data(n=800, seed=22, drift=0.0006, vol=0.014)
    train_df, val_df, test_df = three_way_split(df, horizon=5, test_frac=0.15, validation_frac=0.15)

    scorer = ProbabilityScorer(horizon=5)
    scorer.fit(train_df, calibrate=False)
    result = scorer.evaluate_final_test(test_df)

    assert 0.0 <= result["final_test_accuracy"] <= 1.0
    assert result["final_test_samples"] > 0
    assert result["final_test_brier_score"] is not None


# ==================================================================== #16: Real historical regime hook
def test_run_robustness_test_accepts_real_data_hook():
    """
    ⚠️ اصلاح (بررسی خارجی دور سوم #16 - «Robustness test هنوز synthetic
    است»): چون این محیط توسعه به اینترنت/داده‌ی تاریخی واقعی دسترسی نداشت،
    این یک "hook" رسمی است - این تست تأیید می‌کند که وقتی کاربر داده‌ی واقعی
    (یا هر DataFrame OHLCV دیگری) بدهد، به‌درستی *علاوه بر* سناریوهای مصنوعی
    (نه به‌جای آن‌ها) ارزیابی و با `is_synthetic=False` برچسب‌گذاری می‌شود.
    """
    from robustness_test import run_robustness_test
    from data_fetcher import generate_synthetic_data

    fake_real = {"my_real_regime": generate_synthetic_data(n=200, seed=77, drift=-0.001, vol=0.02)}
    df = run_robustness_test(["trend_follow_rsi"], n_seeds_per_regime=1, real_data=fake_real)

    assert "is_synthetic" in df.columns
    real_rows = df[df["is_synthetic"] == False]
    assert len(real_rows) == 1
    assert real_rows.iloc[0]["regime"] == "real:my_real_regime"
    # سناریوهای مصنوعی باید همچنان حاضر باشند (real_data جایگزین آن‌ها نمی‌شود)
    assert (df["is_synthetic"] == True).sum() > 0



def test_post_with_retry_retries_and_succeeds():
    import http_utils

    class FakeResp:
        def __init__(self, status_code):
            self.status_code = status_code
            self.headers = {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    calls = {"n": 0}

    def fake_post(url, timeout=15, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            return FakeResp(429)
        return FakeResp(200)

    original = http_utils.requests.post
    http_utils.requests.post = fake_post
    try:
        sleeps = []
        resp = http_utils.post_with_retry("http://fake", max_retries=5, base_delay=0.01,
                                           sleep_fn=lambda s: sleeps.append(s))
        assert resp.status_code == 200
        assert calls["n"] == 3
        assert len(sleeps) == 2
    finally:
        http_utils.requests.post = original


def test_telegram_notifier_uses_post_with_retry():
    import telegram_notifier
    import http_utils
    assert telegram_notifier.post_with_retry is http_utils.post_with_retry


# ==================================================================== باگ واقعی کشف‌شده هنگام اجرای تست (نه در بررسی خارجی)
def test_finance_lexicon_fixes_vader_bearish_bias():
    """
    VADER خام کلمات صعودی مالی/کریپتو (surge/rally/soar/bullish) را نمی‌شناسد
    (امتیاز خنثی 0.0) در حالی که کلمات نزولی معادل (crash/fear) را می‌شناسد -
    یعنی بدون این اصلاح، اخبار صعودی به‌طور سیستماتیک دست‌کم گرفته می‌شدند.
    """
    from news_analyzer import score_text_sentiment

    bullish = score_text_sentiment("bitcoin surge rally record high")
    bearish = score_text_sentiment("bitcoin crash plunge lawsuit fear")
    assert bullish > 0, "با لغت‌نامه‌ی مالی مکمل، تیتر صعودی باید امتیاز مثبت بگیرد"
    assert bearish < 0
    assert bullish > bearish


if __name__ == "__main__":
    check("#1 نقدینگی مشترک واقعاً از رزرو شدن پوزیشن دیگر جلوگیری می‌کند",
          test_shared_cash_blocks_concurrent_overcommit)
    check("#1 رزرو/آزادسازی نقدینگی round-trip درست کار می‌کند",
          test_reserve_and_release_round_trip_restores_free_cash)
    check("#1/#3 reserve_position چک و ثبت را اتمیک انجام می‌دهد",
          test_reserve_position_is_atomic_check_and_register)
    check("#2 state پورتفولیو بعد از ری‌استارت باقی می‌ماند", test_portfolio_state_persists_across_restart)
    check("#4 fit() نمونه‌های نشت‌کننده‌ی مرز train/test را purge می‌کند",
          test_probability_scorer_fit_purges_leaking_train_samples)
    check("#4 walk_forward_validate هر fold را purge می‌کند", test_walk_forward_validate_purges_each_fold)
    check("#6 calibration واقعی (Platt scaling) با داده کافی اعمال می‌شود",
          test_probability_scorer_applies_real_calibration_when_enough_data)
    check("#6 calibrate=False رفتار قدیمی را حفظ می‌کند", test_probability_scorer_falls_back_without_calibration_flag)
    check("#7 three_way_split بین هر دو بخش horizon روز purge می‌کند",
          test_three_way_split_purges_between_all_segments)
    check("#7 evaluate_final_test روی بخش دست‌نخورده کار می‌کند",
          test_evaluate_final_test_works_on_untouched_segment)
    check("#16 run_robustness_test از real_data hook پشتیبانی می‌کند",
          test_run_robustness_test_accepts_real_data_hook)
    check("#8 align_time_series هرگز از داده‌ی آینده استفاده نمی‌کند", test_align_time_series_never_uses_future_data)
    check("#9 ارزیابی چندافقی از اولین کندل در/بعد از هدف استفاده می‌کند",
          test_multi_horizon_uses_first_available_on_or_after_target)
    check("#10/#11 circuit breaker سطح-پورتفولیو با افت equity کل فعال می‌شود",
          test_portfolio_level_circuit_breaker_trips_on_aggregate_drawdown)
    check("#12 post_with_retry با backoff از خطای موقت عبور می‌کند", test_post_with_retry_retries_and_succeeds)
    check("#12 telegram_notifier از post_with_retry استفاده می‌کند", test_telegram_notifier_uses_post_with_retry)
    check("باگ واقعی: لغت‌نامه‌ی مالی VADER سوگیری نزولی را اصلاح می‌کند",
          test_finance_lexicon_fixes_vader_bearish_bias)

    print(f"\n{'='*50}\nنتیجه نهایی: {len(PASS)} موفق, {len(FAIL)} ناموفق\n{'='*50}")
    if FAIL:
        print("موارد ناموفق:")
        for name, err in FAIL:
            print(f"  - {name}: {err}")
        import sys
        sys.exit(1)
    else:
        print("همه تست‌ها موفق بودند. ✅")
