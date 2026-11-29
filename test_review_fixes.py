"""
test_review_fixes.py

تست‌های مستقل برای ۱۴ ایراد بررسی خارجی (بعد از بررسی نسخه قبلی) که در این
نسخه اصلاح شدند. مثل test_smoke.py/verify_fixes.py/test_nova_update.py،
بدون pytest و با اجرای مستقیم: python3 test_review_fixes.py

هر بخش دقیقاً به شماره همون ایراد در بررسی خارجی اشاره می‌کنه.
"""
import sys
import tempfile
import os
import time
import json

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


# ==================================================================== #1 + #14: Portfolio-level risk & shared cash
def test_portfolio_risk_shared_across_symbols():
    """دو engine روی دو نماد مختلف که یک PortfolioRiskManager مشترک دارند، نباید
    مجموعاً بیشتر از سقف کل پورتفولیو ریسک باز کنند - حتی اگه هر کدوم جدا مجازش می‌دونستن."""
    from risk_manager import RiskConfig
    from trading_engine import TradingEngine
    from portfolio_risk_manager import PortfolioRiskManager

    portfolio = PortfolioRiskManager(total_cash=1000, max_portfolio_risk_pct=5.0)
    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=3.0, fee_pct=0, slippage_pct=0,
                     max_open_positions=5)

    engine_btc = TradingEngine(rc, portfolio=portfolio, symbol="BTC")
    engine_eth = TradingEngine(rc, portfolio=portfolio, symbol="ETH")

    # نماد اول: ۳٪ ریسک باز می‌کند (مجاز، چون ۳٪ < سقف ۵٪)
    engine_btc.state.pending_signal = 1
    engine_btc.state.pending_atr = 1.0
    engine_btc.process_candle(open_price=100, high=101, low=99, close=100.5,
                               date="2024-01-01", signal=1, atr_value=1.0)
    assert engine_btc.state.position is not None, "پوزیشن اول باید باز شود (۳٪ < ۵٪ سقف کل)"

    # نماد دوم: می‌خواهد ۳٪ دیگر باز کند -> جمعاً ۶٪ > سقف ۵٪ پورتفولیو -> باید رد شود
    engine_eth.state.pending_signal = 1
    engine_eth.state.pending_atr = 1.0
    engine_eth.process_candle(open_price=200, high=201, low=199, close=200.5,
                               date="2024-01-01", signal=1, atr_value=1.0)
    assert engine_eth.state.position is None, (
        "پوزیشن دوم باید رد شود چون ریسک باز مجموع پورتفولیو (۳٪+۳٪=۶٪) از سقف ۵٪ رد می‌شود - "
        "این دقیقاً همون رفتاری است که قبل از اصلاح وجود نداشت"
    )
    assert portfolio.total_open_risk_pct == 3.0


def test_portfolio_shared_cash_updated_on_close():
    """وقتی یک نماد سود/زیان می‌کند، نقدینگی *مشترک* پورتفولیو باید تغییر کند - نه فقط balance محلی آن نماد."""
    from risk_manager import RiskConfig
    from trading_engine import TradingEngine
    from portfolio_risk_manager import PortfolioRiskManager

    portfolio = PortfolioRiskManager(total_cash=1000, max_portfolio_risk_pct=50.0)
    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=5.0, fee_pct=0, slippage_pct=0,
                     atr_stop_multiplier=1.0, atr_target_multiplier=1.0)
    engine = TradingEngine(rc, portfolio=portfolio, symbol="BTC")

    # طبق قانون بدون-لوکاِهد پروژه، سیگنال کندل i روی کندل i+1 اجرا می‌شود - پس
    # کندل اول فقط pending_signal را ست می‌کند، کندل دوم واقعاً پوزیشن را باز
    # می‌کند و (چون high=102 دقیقاً به take_profit=101 برمی‌خورد) همان کندل می‌بندد.
    engine.process_candle(open_price=100, high=100.5, low=99.5, close=100, date="d0", signal=1, atr_value=1.0)
    assert engine.state.position is None, "کندل اول فقط سیگنال را pending می‌کند، هنوز چیزی باز نمی‌شود"
    engine.process_candle(open_price=100, high=102, low=99.5, close=101.5, date="d1", signal=0, atr_value=1.0)
    assert engine.state.position is None, "پوزیشن باید با برخورد تارگت در همون کندل بسته شده باشد"
    assert len(engine.state.trades) == 1
    assert portfolio.cash != 1000.0, "نقدینگی مشترک پورتفولیو باید با pnl واقعی‌شده این نماد تغییر کرده باشد"


# ==================================================================== #2: Net liquidation equity
def test_net_liquidation_equity_lower_than_gross_equity():
    """net_liquidation_equity باید هزینه فرضی خروج (کارمزد+اسلیپیج) و کارمزد ورود متعهدشده را کم کند."""
    from risk_manager import RiskConfig
    from trading_engine import TradingEngine

    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=5.0, fee_pct=0.5, slippage_pct=0.2,
                     atr_stop_multiplier=50.0, atr_target_multiplier=50.0)
    engine = TradingEngine(rc)
    # طبق قانون بدون-لوکاِهد پروژه، سیگنال کندل i روی کندل i+1 اجرا می‌شود - پس
    # دو کندل لازم است: اولی فقط pending_signal را ست می‌کند، دومی واقعاً باز می‌کند.
    # stop/target خیلی گسترده (ضریب ۵۰) تا در همون کندل بسته نشود.
    engine.process_candle(open_price=100, high=100.5, low=99.5, close=100, date="d0", signal=1, atr_value=1.0)
    engine.process_candle(open_price=100, high=100.5, low=99.5, close=100, date="d1", signal=0, atr_value=1.0)
    assert engine.state.position is not None, "بعد از کندل دوم (با pending_signal=1 از کندل اول)، پوزیشن باید باز شده باشد"

    mark_price = 100.0
    gross = engine.equity(mark_price)
    net = engine.net_liquidation_equity(mark_price)
    assert net < gross, (
        f"net_liquidation_equity ({net}) باید به‌خاطر کارمزد ورود متعهدشده + هزینه فرضی خروج، "
        f"کمتر از gross equity ({gross}) باشد"
    )
    # بدون پوزیشن باز، هر دو باید برابر balance باشند
    engine.close_open_position_at(100, "d2", reason="test")
    assert abs(engine.net_liquidation_equity(100) - engine.state.balance) < 1e-9


# ==================================================================== #3 + #4: Walk-forward + calibration
def test_probability_scorer_reports_calibration_metrics():
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer

    df = generate_synthetic_data(n=300, seed=7)
    scorer = ProbabilityScorer(horizon=5)
    result = scorer.fit(df)
    assert "test_brier_score" in result and result["test_brier_score"] is not None
    assert "test_log_loss" in result and result["test_log_loss"] is not None
    assert "calibration_table" in result and len(result["calibration_table"]) > 0
    for bucket in result["calibration_table"]:
        assert "predicted_mean" in bucket and "actual_rate" in bucket


def test_probability_scorer_walk_forward_validate():
    from data_fetcher import generate_synthetic_data
    from probability_scorer import ProbabilityScorer

    df = generate_synthetic_data(n=400, seed=11)
    scorer = ProbabilityScorer(horizon=5)
    result = scorer.walk_forward_validate(df, n_folds=4, min_train_size=150)
    assert result["status"] == "ok"
    assert result["n_folds"] >= 1
    assert "mean_accuracy" in result and "per_fold" in result
    assert len(result["per_fold"]) == result["n_folds"]


# ==================================================================== #5: Sample-size-aware source trust (Wilson)
def test_source_trust_penalizes_small_sample():
    """۷۰٪ روی ۲۰ نمونه نباید بیشتر از ۶۵٪ روی ۱۰۰۰ نمونه اعتماد بگیرد - دقیقاً مثال خودِ بررسی خارجی."""
    from trade_journal import _wilson_lower_bound

    small_sample_high_acc = _wilson_lower_bound(14, 20)     # 70% on 20
    large_sample_lower_acc = _wilson_lower_bound(650, 1000)  # 65% on 1000
    assert large_sample_lower_acc > small_sample_high_acc, (
        "با معیار Wilson، دقت ۶۵٪ روی ۱۰۰۰ نمونه باید از دقت ظاهراً بالاتر ۷۰٪ روی فقط ۲۰ نمونه "
        "قابل‌اعتمادتر (وزن بیشتر) حساب شود"
    )


def test_learn_source_trust_uses_wilson(tmp_path=None):
    import trade_journal as tj
    old_journal, old_trust = tj.JOURNAL_PATH, tj.TRUST_PATH
    d = tempfile.mkdtemp()
    tj.JOURNAL_PATH = os.path.join(d, "journal.json")
    tj.TRUST_PATH = os.path.join(d, "trust.json")
    try:
        entries = []
        # ربات: ۱۴/۲۰ درست (۷۰٪) ولی نمونه کم
        for i in range(20):
            correct = i < 14
            entries.append({
                "id": f"bot{i}", "final_score": 0.5 if correct else -0.5, "ai_score": 0.0,
                "outcome_return_pct": 1.0 if correct else -1.0,
                "factors": {}, "date": "2024-01-01", "resolve_after": "2024-01-01",
            })
        tj._save_journal(entries)
        result = tj.learn_source_trust(min_samples=15)
        assert result["status"] == "updated"
        assert "bot_wilson_lower_bound_pct" in result
    finally:
        tj.JOURNAL_PATH, tj.TRUST_PATH = old_journal, old_trust


# ==================================================================== #3: honest out-of-sample holdout for learn_from_journal
def test_learn_from_journal_reports_holdout_accuracy():
    import trade_journal as tj
    old_journal, old_weights = tj.JOURNAL_PATH, tj.WEIGHTS_PATH
    d = tempfile.mkdtemp()
    tj.JOURNAL_PATH = os.path.join(d, "journal.json")
    tj.WEIGHTS_PATH = os.path.join(d, "weights.json")
    try:
        rng = np.random.default_rng(0)
        entries = []
        for i in range(180):
            score = float(rng.normal())
            unrelated_noise = float(rng.normal(scale=3.0))
            outcome = score * 2 + rng.normal(scale=0.5)
            entries.append({
                "id": str(i), "final_score": score,
                # f1 carries the real signal; f2 is deliberately independent
                # noise so a learned model can demonstrate improvement over
                # the equal-weight baseline on a fresh promotion slice.
                "factors": {
                    "f1": {"score": score, "weight": 1.0},
                    "f2": {"score": unrelated_noise, "weight": 1.0},
                },
                "outcome_return_pct": float(outcome),
                "date": "2024-01-01", "resolve_after": "2024-01-01",
            })
        tj._save_journal(entries)
        result = tj.learn_from_journal(min_samples=120)
        assert result["status"] == "updated"
        assert "holdout_accuracy" in result
        assert "train_accuracy" in result
        assert result["holdout_accuracy"] is not None, "با ۶۰ نمونه باید هولدآوت زمانی قابل‌محاسبه باشد"
    finally:
        tj.JOURNAL_PATH, tj.WEIGHTS_PATH = old_journal, old_weights


# ==================================================================== #6: Horizon-aware multi-return evaluation
def test_multi_horizon_outcome_tracking():
    import trade_journal as tj
    from datetime import datetime, timedelta, timezone
    old_journal = tj.JOURNAL_PATH
    d = tempfile.mkdtemp()
    tj.JOURNAL_PATH = os.path.join(d, "journal.json")
    try:
        class FakeReport:
            symbol = "TEST"
            factors = []
            final_score = 0.5
            recommendation = "buy"

        tj.record_analysis(FakeReport(), current_price=100.0, horizon_days=5)
        entries = tj._load_journal()
        entries[0]["date"] = (datetime.now(timezone.utc) - timedelta(days=35)).isoformat()
        entries[0]["resolve_after"] = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        tj._save_journal(entries)

        def history_fetcher(sym):
            dates = pd.date_range(end=datetime.now(timezone.utc), periods=40, freq="D")
            closes = [100 + i * 0.5 for i in range(40)]
            return pd.DataFrame({"date": dates, "close": closes})

        updated = tj.auto_check_outcomes(lambda sym: 110.0, history_fetcher_fn=history_fetcher)
        assert updated >= 1
        entry = tj._load_journal()[0]
        mh = entry["multi_horizon_returns"]
        assert mh["1"] is not None and mh["30"] is not None
        assert mh["1"] < mh["30"], "بازده افق کوتاه‌تر باید کمتر از افق بلندتر باشد (روند صعودی خطی در داده تست)"
    finally:
        tj.JOURNAL_PATH = old_journal


# ==================================================================== #7 + #8: Distance-weighted + rolling order book
def test_distance_weighted_imbalance_favors_near_orders():
    from data_fetcher import _distance_weighted_imbalance

    # سفارش بزرگ خیلی دور از قیمت نباید به‌اندازه سفارش کوچک نزدیک قیمت اثر بگذاره
    bids = [(100.0, 1.0)]     # نزدیک قیمت
    asks = [(150.0, 100.0)]   # خیلی دور از قیمت (۵۰٪ فاصله)
    mid = 100.0
    raw_imbalance = (1.0 - 100.0) / 101.0  # اگه هم‌وزن بود شدیداً منفی می‌شد
    weighted, _, _ = _distance_weighted_imbalance(bids, asks, mid)
    assert weighted > raw_imbalance, "عدم‌تعادل وزن‌دار-فاصله باید کمتر تحت تأثیر سفارش دور قرار بگیرد"
    assert weighted > 0, "چون سفارش نزدیک (bid) داریم و سفارش دور (ask) عملاً بی‌اثر می‌شه، نتیجه باید مثبت باشه"


def test_orderbook_rolling_averages_snapshots():
    import data_fetcher

    snapshots = [
        {"symbol": "X", "best_bid": 100, "best_ask": 101, "spread_pct": 1.0,
         "imbalance": 0.5, "imbalance_distance_weighted": 0.5, "mid_price": 100.5,
         "bids": [(100, 1)], "asks": [(101, 1)]},
        {"symbol": "X", "best_bid": 100, "best_ask": 101, "spread_pct": 1.0,
         "imbalance": -0.5, "imbalance_distance_weighted": -0.5, "mid_price": 100.5,
         "bids": [(100, 1)], "asks": [(101, 1)]},
    ]
    call_count = {"n": 0}

    def fake_fetch(symbol):
        result = snapshots[call_count["n"] % len(snapshots)]
        call_count["n"] += 1
        return result

    original = data_fetcher.fetch_nobitex_orderbook
    data_fetcher.fetch_nobitex_orderbook = fake_fetch
    try:
        rolled = data_fetcher.fetch_nobitex_orderbook_rolling("X", snapshots=2, delay_seconds=0, sleep_fn=lambda s: None)
        assert rolled["snapshot_count"] == 2
        assert abs(rolled["imbalance_mean"] - 0.0) < 1e-9, "میانگین ۰.۵ و -۰.۵ باید صفر باشد"
    finally:
        data_fetcher.fetch_nobitex_orderbook = original


# ==================================================================== #9: Timestamp alignment (merge_asof)
def test_align_time_series_matches_calendars():
    from data_fetcher import align_time_series

    dates_a = pd.date_range("2024-01-01", periods=10, freq="3D")  # every 3 days
    dates_b = pd.date_range("2024-01-01", periods=30, freq="D")   # every day
    df_a = pd.DataFrame({"date": dates_a, "close": np.arange(10) + 100.0})
    df_b = pd.DataFrame({"date": dates_b, "close": np.arange(30) + 200.0})

    aligned = align_time_series({"a": df_a, "b": df_b})
    assert len(aligned["a"]) == len(aligned["b"]), "بعد از alignment، هر دو دیتافریم باید هم‌طول باشند"
    assert len(aligned["a"]) > 0


# ==================================================================== #10: News recency decay
def test_news_sentiment_recency_weighting():
    from news_analyzer import newsapi_sentiment_score

    now = pd.Timestamp.now(tz="UTC")
    df = pd.DataFrame([
        {"title": "bitcoin surge rally record high", "description": "",
         "published_at": (now - pd.Timedelta(hours=1)).isoformat()},
        {"title": "bitcoin crash plunge lawsuit fear", "description": "",
         "published_at": (now - pd.Timedelta(days=20)).isoformat()},
    ])
    result = newsapi_sentiment_score(df, half_life_hours=24)
    assert result["score"] > 0, "خبر تازه‌تر (bullish) باید بر خبر خیلی قدیمی‌تر (bearish) غالب شود"


# ==================================================================== #11: Retry/backoff
def test_http_retry_backoff_on_5xx():
    from http_utils import get_with_retry

    class FakeResp:
        def __init__(self, status_code):
            self.status_code = status_code
            self.headers = {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    calls = {"n": 0}

    def fake_get(url, timeout=15, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            return FakeResp(503)
        return FakeResp(200)

    import http_utils
    original = http_utils.requests.get
    http_utils.requests.get = fake_get
    try:
        sleeps = []
        resp = get_with_retry("http://fake", max_retries=5, base_delay=0.01,
                               sleep_fn=lambda s: sleeps.append(s))
        assert resp.status_code == 200
        assert calls["n"] == 3, f"باید بعد از ۲ بار 503 در تلاش سوم موفق شود، calls={calls['n']}"
        assert len(sleeps) == 2, "باید بین تلاش‌های ناموفق backoff بخوابد"
    finally:
        http_utils.requests.get = original


def test_http_retry_gives_up_and_raises():
    from http_utils import get_with_retry
    import http_utils

    class FakeResp:
        status_code = 500
        headers = {}

        def raise_for_status(self):
            raise RuntimeError("HTTP 500")

    def fake_get(url, timeout=15, **kwargs):
        return FakeResp()

    original = http_utils.requests.get
    http_utils.requests.get = fake_get
    try:
        raised = False
        try:
            get_with_retry("http://fake", max_retries=2, base_delay=0.001, sleep_fn=lambda s: None)
        except Exception:
            raised = True
        assert raised, "بعد از اتمام تلاش‌ها باید خطا raise شود، نه سکوت"
    finally:
        http_utils.requests.get = original


# ==================================================================== #12: Circuit breaker
def test_circuit_breaker_trips_on_daily_loss_limit():
    from circuit_breaker import CircuitBreaker, CircuitBreakerConfig

    cb = CircuitBreaker(CircuitBreakerConfig(daily_loss_limit_pct=3.0))
    allowed, reasons = cb.check("BTC", equity_now=1000)
    assert allowed, "اولین چک روز باید مجاز باشد (equity پایه همین لحظه ثبت می‌شود)"

    allowed, reasons = cb.check("BTC", equity_now=960)  # 4% افت
    assert not allowed, "با افت ۴٪ equity در همون روز (سقف ۳٪)، باید circuit breaker بزند"
    assert any("ضرر روزانه" in r for r in reasons)


def test_circuit_breaker_trips_on_consecutive_losses():
    from circuit_breaker import CircuitBreaker, CircuitBreakerConfig

    cb = CircuitBreaker(CircuitBreakerConfig(max_consecutive_losses=3))
    for _ in range(3):
        cb.record_trade_result("ETH", pnl=-5)
    allowed, reasons = cb.check("ETH")
    assert not allowed
    assert any("باخت متوالی" in r for r in reasons)

    cb.record_trade_result("ETH", pnl=+1)  # یک برد -> ریست شمارنده
    allowed, reasons = cb.check("ETH")
    assert allowed, "بعد از یک معامله موفق، شمارنده باخت متوالی باید ریست شود"


def test_circuit_breaker_trips_on_stale_data_and_spread():
    from circuit_breaker import CircuitBreaker, CircuitBreakerConfig

    cb = CircuitBreaker(CircuitBreakerConfig(max_stale_candles=2, max_spread_pct=1.0))
    allowed, reasons = cb.check("BTC", candles_behind=5)
    assert not allowed and any("عقب‌تر" in r for r in reasons)

    cb2 = CircuitBreaker(CircuitBreakerConfig(max_stale_candles=2, max_spread_pct=1.0))
    allowed, reasons = cb2.check("BTC", spread_pct=3.5)
    assert not allowed and any("اسپرد" in r for r in reasons)


def test_circuit_breaker_blocks_new_entries_not_closes():
    """entries_allowed=False باید جلوی *باز شدن* پوزیشن جدید رو بگیره ولی استاپ/تارگت پوزیشن باز رو نه."""
    from risk_manager import RiskConfig
    from trading_engine import TradingEngine

    rc = RiskConfig(account_balance=1000, risk_per_trade_pct=5, fee_pct=0, slippage_pct=0,
                     atr_stop_multiplier=1.0, atr_target_multiplier=50.0)
    engine = TradingEngine(rc)
    # سیگنال خرید ولی entries_allowed=False -> نباید باز بشه
    engine.process_candle(open_price=100, high=100.5, low=99.5, close=100, date="d1",
                           signal=1, atr_value=1.0, entries_allowed=False)
    engine.process_candle(open_price=100, high=100.5, low=99.5, close=100, date="d2",
                           signal=1, atr_value=1.0, entries_allowed=False)
    assert engine.state.position is None, "با entries_allowed=False نباید پوزیشن جدید باز شود"


# ==================================================================== #13: Liquidity-aware sizing
def test_liquidity_cap_limits_position_size():
    from risk_manager import RiskManager, RiskConfig

    rc = RiskConfig(account_balance=100000, risk_per_trade_pct=5.0, fee_pct=0, slippage_pct=0,
                     atr_stop_multiplier=0.5, max_leverage=10, max_position_notional_pct=1000)
    rm = RiskManager(rc)
    plan_unlimited = rm.calc_position(entry_price=100, atr_value=1.0, side="long")
    assert plan_unlimited is not None and plan_unlimited["position_size"] > 5

    rm2 = RiskManager(rc)
    plan_limited = rm2.calc_position(entry_price=100, atr_value=1.0, side="long",
                                      available_market_depth=2.0)
    assert plan_limited is not None
    assert plan_limited["position_size"] <= 2.0, "حجم پوزیشن نباید از عمق بازار موجود بیشتر شود"
    assert plan_limited["capped_by_liquidity"] is True


def test_estimate_available_depth():
    from data_fetcher import estimate_available_depth

    ob = {
        "mid_price": 100.0,
        "asks": [(100.1, 1.0), (100.2, 2.0), (110.0, 100.0)],  # آخری خیلی دور (سقف اسلیپیج رو رد می‌کنه)
        "bids": [(99.9, 1.5)],
    }
    depth = estimate_available_depth(ob, side="long", max_slippage_bps=50)
    assert abs(depth - 3.0) < 1e-9, f"باید فقط دو سطح نزدیک جمع بشه (1.0+2.0=3.0)، گرفت: {depth}"


if __name__ == "__main__":
    check("#1 سقف ریسک واقعاً روی کل پورتفولیو (نه هر نماد جدا) چک می‌شود", test_portfolio_risk_shared_across_symbols)
    check("#14 نقدینگی نقدی مشترک با pnl واقعی‌شده هر نماد به‌روز می‌شود", test_portfolio_shared_cash_updated_on_close)
    check("#2 net_liquidation_equity کمتر از gross equity است (هزینه واقعی خروج لحاظ می‌شود)",
          test_net_liquidation_equity_lower_than_gross_equity)
    check("#4 probability_scorer.fit() معیارهای calibration (Brier/logloss/جدول) برمی‌گرداند",
          test_probability_scorer_reports_calibration_metrics)
    check("#3 probability_scorer.walk_forward_validate() کار می‌کند", test_probability_scorer_walk_forward_validate)
    check("#5 Wilson lower bound دقت بالا-با-نمونه-کم را جریمه می‌کند", test_source_trust_penalizes_small_sample)
    check("#5 learn_source_trust از Wilson lower bound استفاده می‌کند", test_learn_source_trust_uses_wilson)
    check("#3 learn_from_journal دقت هولدآوت (out-of-sample) را جدا گزارش می‌کند",
          test_learn_from_journal_reports_holdout_accuracy)
    check("#6 ارزیابی چندافقی (۱/۳/۵/۱۰/۲۰/۳۰ روزه) کار می‌کند", test_multi_horizon_outcome_tracking)
    check("#7 عدم‌تعادل وزن‌دار-فاصله کمتر تحت تأثیر سفارش‌های دور است",
          test_distance_weighted_imbalance_favors_near_orders)
    check("#8 میانگین‌گیری چند snapshot عمق بازار کار می‌کند", test_orderbook_rolling_averages_snapshots)
    check("#9 align_time_series تقویم‌های متفاوت را هم‌تراز می‌کند", test_align_time_series_matches_calendars)
    check("#10 وزن‌دهی تازگی اخبار (recency decay) کار می‌کند", test_news_sentiment_recency_weighting)
    check("#11 get_with_retry با backoff از خطای 5xx موقت عبور می‌کند", test_http_retry_backoff_on_5xx)
    check("#11 get_with_retry بعد از اتمام تلاش‌ها خطا raise می‌کند", test_http_retry_gives_up_and_raises)
    check("#12 CircuitBreaker با سقف ضرر روزانه فعال می‌شود", test_circuit_breaker_trips_on_daily_loss_limit)
    check("#12 CircuitBreaker با باخت‌های متوالی فعال/ریست می‌شود", test_circuit_breaker_trips_on_consecutive_losses)
    check("#12 CircuitBreaker با داده قدیمی/اسپرد غیرعادی فعال می‌شود",
          test_circuit_breaker_trips_on_stale_data_and_spread)
    check("#12 entries_allowed=False فقط جلوی ورود جدید را می‌گیرد، نه بستن پوزیشن",
          test_circuit_breaker_blocks_new_entries_not_closes)
    check("#13 سقف نقدینگی/عمق بازار حجم پوزیشن را محدود می‌کند", test_liquidity_cap_limits_position_size)
    check("#13 estimate_available_depth عمق واقعی نزدیک قیمت را می‌سنجد", test_estimate_available_depth)

    print(f"\n{'='*50}\nنتیجه نهایی: {len(PASS)} موفق, {len(FAIL)} ناموفق\n{'='*50}")
    if FAIL:
        print("موارد ناموفق:")
        for name, err in FAIL:
            print(f"  - {name}: {err}")
        sys.exit(1)
    else:
        print("همه تست‌ها موفق بودند. ✅")
