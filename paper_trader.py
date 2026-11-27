"""
paper_trader.py

⚠️ اصلاح ایراد قبلی (پیپر تریدینگ stateful نبود): قبلاً هر بار که این حلقه
poll می‌شد، یه Backtester تازه از صفر روی کل دیتای موجود اجرا می‌شد. یعنی:
- پوزیشن باز واقعی بین دو تا poll گم می‌شد (چون balance/position هر بار از
  نو از account_balance اولیه شروع می‌شد، نه از جایی که poll قبلی تمومش کرده بود)
- این عملاً معادل «هر چند ثانیه یه بک‌تست جدید» بود، نه شبیه‌سازی واقعی معامله
  زنده که باید پوزیشنش رو نگه داره تا استاپ/تارگتش بخوره یا سیگنال مخالف بیاد

اینجا با TradingEngine (همون منطق دقیق بک‌تستر، فقط به‌صورت incremental) این
مشکل حل شده: state (balance, پوزیشن باز, تاریخچه معاملات) روی دیسک (JSON)
persist می‌شه، و هر poll فقط کندل‌های *جدیدی* که از poll قبلی نیومده بودن رو
پردازش می‌کنه - نه کل تاریخچه رو دوباره.
"""

import json
import os
import tempfile
import time
from datetime import datetime, timezone

import pandas as pd

from indicators import atr
from risk_manager import RiskConfig
from trading_engine import TradingEngine, EngineState
from circuit_breaker import CircuitBreaker, CircuitBreakerConfig

# کلید نمادگونه‌ی داخلی برای ثبت شرایط circuit breaker *سطح-پورتفولیو*
# (نگاه کن به MultiSymbolPaperTrader._portfolio_breaker_check) - چیزی نیست که
# با یک نماد واقعی (BTC/ETH/...) تداخل کند.
PORTFOLIO_BREAKER_KEY = "__portfolio__"


def _atomic_write_json(path: str, data: dict):
    """
    نوشتن اتمیک JSON روی دیسک (اول در فایل موقت هم‌دایرکتوری + fsync، بعد
    os.replace) + نگه‌داشتن یک نسخه‌ی .bak از محتوای قبلی - همون الگویی که
    PaperTrader._save_state از قبل برای state هر نماد استفاده می‌کرد، اینجا
    استخراج شده تا MultiSymbolPaperTrader هم برای فایل مشترک portfolio_state
    از همون تضمین «یا کامل نوشته می‌شود یا اصلاً عوض نمی‌شود» استفاده کند
    (بخشی از اصلاح ایراد #2 - Portfolio persistence).
    """
    directory = os.path.dirname(os.path.abspath(path)) or "."
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f_old:
                old_content = f_old.read()
            with open(path + ".bak", "w", encoding="utf-8") as f_bak:
                f_bak.write(old_content)
        except OSError:
            pass  # بک‌آپ گرفتن fail بشه نباید جلوی ذخیره state جدید رو بگیره

    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json.tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def _read_json_if_exists(path: str):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        backup = path + ".bak"
        if os.path.exists(backup):
            with open(backup, "r", encoding="utf-8") as f:
                return json.load(f)
        raise


def _load_optional_json(path: str):
    try:
        return _read_json_if_exists(path)
    except Exception:
        return None


class PaperTrader:
    def __init__(self, symbol, market, strategy, risk_config: RiskConfig, atr_period: int = 14,
                 allow_short: bool = False, state_path: str = None, portfolio=None,
                 circuit_breaker: CircuitBreaker = None, orderbook_fetcher=None, signal_provider=None):
        """
        portfolio: اختیاری - PortfolioRiskManager مشترک (بررسی خارجی #1/#14).
            وقتی چند PaperTrader با یک شیء portfolio مشترک ساخته بشن، سقف ریسک
            و نقدینگی واقعاً بین نمادها مشترک می‌شه (نگاه کن به
            MultiSymbolPaperTrader پایین همین فایل برای استفاده راحت‌تر).
        circuit_breaker: اختیاری - CircuitBreaker مشترک (بررسی خارجی #12).
            اگه ندی، یک نمونه جدید و مستقل برای همین نماد ساخته می‌شه.
        orderbook_fetcher: اختیاری - () -> dict عمق بازار نوبیتکس، برای
            liquidity-aware sizing (بررسی خارجی #13) و چک اسپرد در circuit breaker.
        """
        self.symbol = symbol
        self.market = market
        self.strategy = strategy
        self.risk_config = risk_config
        self.atr_period = atr_period
        self.allow_short = allow_short
        self.state_path = state_path or f"paper_state_{symbol.replace('/', '_')}.json"
        self.portfolio = portfolio
        self.circuit_breaker = circuit_breaker or CircuitBreaker(CircuitBreakerConfig())
        self.orderbook_fetcher = orderbook_fetcher
        self.signal_provider = signal_provider
        self.breaker_state_path = self.state_path + ".breaker.json"

        breaker_raw = _load_optional_json(self.breaker_state_path)
        if circuit_breaker is None and breaker_raw is not None:
            try:
                self.circuit_breaker = CircuitBreaker.from_dict(breaker_raw)
            except Exception:
                self.circuit_breaker = CircuitBreaker(CircuitBreakerConfig())

        state = self._load_state()
        # A missing engine state means this is a genuinely new paper session.
        # Do not resurrect an old breaker snapshot and accidentally block the
        # new session because of historical losses from a previous run.
        if state is None:
            self.circuit_breaker = CircuitBreaker(self.circuit_breaker.config)
        self.engine = TradingEngine(risk_config, allow_short=allow_short, state=state,
                                     portfolio=portfolio, symbol=symbol, orderbook_fetcher=orderbook_fetcher)

    def _load_state(self):
        raw = _read_json_if_exists(self.state_path)
        if raw is not None:
            return EngineState.from_dict(raw)
        return None

    def _save_state(self):
        # --- اصلاح Medium: نوشتن اتمیک (نگاه کن به _atomic_write_json بالای
        # فایل). قبلاً مستقیم روی state_path نوشته می‌شد؛ اگه process وسط
        # نوشتن kill می‌شد یا disk error می‌داد، فایل JSON نصفه می‌موند و کل
        # state (پوزیشن باز، balance) از دست می‌رفت.
        _atomic_write_json(self.state_path, self.engine.state.to_dict())
        _atomic_write_json(self.breaker_state_path, self.circuit_breaker.to_dict())

    @staticmethod
    def _infer_candle_interval(dates: pd.Series):
        """فاصله زمانی بین کندل‌ها رو از چند کندل آخر تخمین می‌زنه (برای تشخیص کندل هنوز-باز)."""
        if len(dates) < 2:
            return None
        diffs = dates.diff().dropna()
        if diffs.empty:
            return None
        return diffs.median()

    def poll_once(self, df: pd.DataFrame, now: datetime = None, portfolio_entries_blocked: bool = False):
        """
        یه دیتافریم OHLCV (شامل هم داده قدیمی برای warm-up اندیکاتورها هم
        کندل‌های جدید) می‌گیره، سیگنال/ATR رو محاسبه می‌کنه، و فقط کندل‌هایی
        که هنوز پردازش نشدن (بعد از last_processed_date) رو از توی
        TradingEngine رد می‌کنه. برمی‌گردونه: تعداد کندل جدید پردازش‌شده.

        ⚠️ اصلاح Critical: قبلاً آخرین کندل دیتافریم صرفاً چون در دیتای
        دریافتی وجود داشت پردازش می‌شد - حتی اگه اون کندل هنوز کامل بسته
        نشده باشه (یعنی high/low/close/signal/ATR هنوز می‌تونن عوض بشن).
        این باعث می‌شد رفتار paper trading دقیقاً با بازار زنده یکی نباشه
        (در بازار واقعی باید صبر کنی کندل بسته بشه، بعد سیگنال رو حساب کنی).
        الان اگه آخرین کندل هنوز طبق فاصله‌ی زمانی تخمینی بین کندل‌ها بسته
        نشده باشه، حذف می‌شه و در poll بعدی (وقتی واقعاً بسته شد) پردازش می‌شه.

        portfolio_entries_blocked: ⚠️ اصلاح ایراد بررسی خارجی #10/#11
        («CircuitBreaker ظاهراً shared است ولی state آن per-symbol است» +
        «حتی equity واقعی Portfolio را نمی‌بیند»). اگه True باشه (یعنی
        circuit breaker *سطح-پورتفولیو* در MultiSymbolPaperTrader فعال شده -
        مثلاً افت روزانه equity *کل* پورتفولیو از سقف رد شده)، ورود به معامله
        *جدید* روی این نماد هم متوقف می‌شود - حتی اگه circuit breaker محلی
        همین نماد به‌تنهایی مشکلی نبیند. دقیقاً مثل circuit breaker محلی،
        بستن پوزیشن باز را متوقف نمی‌کند، فقط ورود جدید را.
        """
        now = now or datetime.now(timezone.utc)
        try:
            from market_calendar import market_open_status
            calendar_status = market_open_status(self.market, now)
            if calendar_status != "OPEN":
                portfolio_entries_blocked = True
        except Exception:
            # Calendar uncertainty must never create a new paper position.
            portfolio_entries_blocked = True

        if self.signal_provider is not None:
            provided = self.signal_provider(df.copy())
            if provided is None or "signal" not in provided.columns:
                raise ValueError("signal_provider must return a DataFrame containing a signal column")
            df = provided
        else:
            df = self.strategy.generate_signals(df)
        df["atr"] = atr(df, self.atr_period)
        df = df.dropna(subset=["atr", "signal"]).reset_index(drop=True)

        if df.empty:
            return 0

        parsed_dates = pd.to_datetime(df["date"], utc=True, errors="coerce")
        interval = self._infer_candle_interval(parsed_dates)
        if interval is not None and len(parsed_dates) > 0:
            last_ts = parsed_dates.iloc[-1]
            if pd.notna(last_ts) and (last_ts + interval) > now:
                df = df.iloc[:-1]
                parsed_dates = parsed_dates.iloc[:-1]

        if df.empty:
            return 0

        # First run is indicator warm-up only. Do not create historical trades;
        # instead leave the latest closed signal pending for the next live bar.
        # Circuit-breaker logic is intentionally skipped during warm-up.
        if not self.engine.state.initialized and self.engine.state.last_processed_date is None:
            for _, warm_row in df.iterrows():
                self.engine.process_candle(
                    open_price=warm_row["open"], high=warm_row["high"], low=warm_row["low"],
                    close=warm_row["close"], date=warm_row["date"], signal=warm_row["signal"],
                    atr_value=warm_row["atr"], entries_allowed=False,
                )
            self._save_state()
            return 0

        # --- بررسی خارجی #12 (CircuitBreaker): تعداد کندلی که آخرین داده
        # دریافت‌شده از "الان" عقب‌تره - برای تشخیص داده قدیمی/متوقف‌شده (stale).
        candles_behind = 0
        if interval is not None and interval.total_seconds() > 0 and len(parsed_dates) > 0:
            last_ts = parsed_dates.iloc[-1]
            if pd.notna(last_ts):
                candles_behind = max(0, int((now - last_ts).total_seconds() // interval.total_seconds()))

        if self.engine.state.last_processed_date is not None:
            # --- اصلاح: قبلاً مقایسه با string comparison ساده (>) روی
            # date.astype(str) بود که فقط وقتی امنه که فرمت رشته دقیقاً
            # یکنواخت و timezone-normalized باشه. الان با datetime واقعی
            # (UTC-aware) مقایسه می‌شه.
            last_processed = pd.to_datetime(self.engine.state.last_processed_date, utc=True, errors="coerce")
            if pd.notna(last_processed):
                mask = parsed_dates > last_processed
                df = df[mask.values]

        # --- بررسی خارجی #12: اسپرد لحظه‌ای (اگه orderbook_fetcher داده شده) ---
        spread_pct = None
        orderbook_ok = True
        if self.orderbook_fetcher is not None:
            try:
                ob = self.orderbook_fetcher()
                spread_pct = ob.get("spread_pct")
                if spread_pct is None or float(spread_pct) < 0:
                    raise ValueError("orderbook returned invalid spread")
            except Exception as exc:
                # If the configured risk gate depends on spread/order-book quality,
                # an unavailable book must block paper entries instead of silently
                # treating the market as unconstrained.
                orderbook_ok = False

        new_candles = 0
        for i, row in df.iterrows():
            equity_now = self.engine.net_liquidation_equity(row["close"])
            allowed, reasons = self.circuit_breaker.check(
                self.symbol, equity_now=equity_now, candles_behind=candles_behind, spread_pct=spread_pct,
                now=now, continuous_market=self.market in {"crypto", "nobitex"},
            )
            allowed = allowed and not portfolio_entries_blocked and orderbook_ok
            if not orderbook_ok:
                reasons = list(reasons) + ["orderbook_unavailable"]

            trades_before = len(self.engine.state.trades)
            self.engine.process_candle(
                open_price=row["open"], high=row["high"], low=row["low"], close=row["close"],
                date=row["date"], signal=row["signal"], atr_value=row["atr"], entries_allowed=allowed,
            )
            if len(self.engine.state.trades) > trades_before:
                self.circuit_breaker.record_trade_result(self.symbol, self.engine.state.trades[-1]["pnl"])
            new_candles += 1

        if new_candles > 0:
            self._save_state()
        else:
            _atomic_write_json(self.breaker_state_path, self.circuit_breaker.to_dict())
        return new_candles

    def status(self):
        s = self.engine.state
        breaker_status = self.circuit_breaker.status(self.symbol)
        result = {
            "balance": round(s.balance, 2),
            "open_position": s.position,
            "total_trades": len(s.trades),
            "total_fees_paid": round(s.total_fees_paid, 2),
            "last_processed_date": s.last_processed_date,
            "circuit_breaker": breaker_status,
        }
        if self.portfolio is not None:
            result["portfolio"] = self.portfolio.status()
        return result


def run_unified_paper_trade(symbol, account_balance, risk_pct, *, horizon_days=5, use_ai=False,
                            poll_seconds=60, max_iterations=None):
    """Paper-trade using the same multi-factor + calibrated-probability decision path."""
    from strategy import STRATEGIES
    from unified_signal_provider import UnifiedCryptoSignalProvider
    from data_fetcher import fetch_nobitex
    strategy = STRATEGIES["trend_follow_rsi"]()
    provider = UnifiedCryptoSignalProvider(symbol, use_ai=use_ai, horizon_days=horizon_days, use_news=True, use_orderbook=True)
    risk_config = RiskConfig(account_balance=account_balance, risk_per_trade_pct=risk_pct)
    trader = PaperTrader(symbol, "nobitex", strategy, risk_config, signal_provider=provider)
    iteration = 0
    while max_iterations is None or iteration < max_iterations:
        try:
            df = fetch_nobitex(symbol.replace("/", "").upper(), resolution="60", days_back=180)
            trader.circuit_breaker.record_api_result(symbol, ok=True)
            new = trader.poll_once(df)
            print(f"[{datetime.now(timezone.utc).isoformat()}] {symbol} unified new_candles={new} status={trader.status()} decision={getattr(getattr(provider, 'last_decision', None), 'label', None)}")
        except Exception as exc:
            trader.circuit_breaker.record_api_result(symbol, ok=False)
            print(f"خطا در unified paper trading: {exc}")
        iteration += 1
        if max_iterations is None or iteration < max_iterations:
            time.sleep(poll_seconds)
    return trader


def run_paper_trade(symbol, market, strategy_name, account_balance, risk_pct,
                     poll_seconds=60, max_iterations=None, fetch_limit=300):
    """
    حلقه پیپر تریدینگ واقعاً stateful: هر poll_seconds ثانیه داده تازه می‌گیره،
    فقط کندل‌های جدید رو از TradingEngine رد می‌کنه (نه اینکه از صفر بک‌تست
    کنه)، و state رو در paper_state_<symbol>.json نگه می‌داره تا با
    ری‌استارت اسکریپت هم پوزیشن باز و balance از دست نره.
    """
    from data_fetcher import fetch_crypto, fetch_nobitex, fetch_stock_or_forex
    from strategy import STRATEGIES

    strategy_cls = STRATEGIES[strategy_name]
    strategy = strategy_cls()
    risk_config = RiskConfig(account_balance=account_balance, risk_per_trade_pct=risk_pct)
    trader = PaperTrader(symbol, market, strategy, risk_config)

    log_path = f"paper_trades_{symbol.replace('/', '_')}.json"
    iteration = 0

    print(f"شروع پیپر تریدینگ (بدون پول واقعی، stateful) روی {symbol} با استراتژی {strategy.name}")
    print(f"state فعلی: {trader.status()}")
    print("برای توقف: Ctrl+C")

    while max_iterations is None or iteration < max_iterations:
        try:
            if market == "nobitex":
                df = fetch_nobitex(symbol.replace("/", "").upper(), resolution="60", days_back=180)
            elif market == "crypto":
                df = fetch_crypto(symbol, limit=fetch_limit)
            else:
                df = fetch_stock_or_forex(symbol, period="6mo")
            trader.circuit_breaker.record_api_result(symbol, ok=True)

            new_candles = trader.poll_once(df)
            status = trader.status()

            entry = {"time": datetime.now(timezone.utc).isoformat(), "new_candles": new_candles, **status}
            log = []
            if os.path.exists(log_path):
                with open(log_path, "r", encoding="utf-8") as f:
                    try:
                        log = json.load(f)
                    except json.JSONDecodeError:
                        log = []
            log.append(entry)
            with open(log_path, "w", encoding="utf-8") as f:
                json.dump(log, f, ensure_ascii=False, indent=2, default=str)

            pos_note = "بدون پوزیشن باز" if status["open_position"] is None else f"پوزیشن {status['open_position']['side']} باز"
            breaker_note = ""
            if status["circuit_breaker"]["tripped"]:
                breaker_note = f" | ⚠️ CircuitBreaker فعال: {'; '.join(status['circuit_breaker']['tripped_reasons'])}"
            print(f"[{entry['time']}] کندل جدید: {new_candles} | موجودی: {status['balance']} | "
                  f"معاملات: {status['total_trades']} | {pos_note}{breaker_note}")

        except Exception as e:
            trader.circuit_breaker.record_api_result(symbol, ok=False)
            print(f"خطا در دریافت داده یا اجرای استراتژی: {e}")

        iteration += 1
        if max_iterations is None or iteration < max_iterations:
            time.sleep(poll_seconds)

    print(f"پیپر تریدینگ متوقف شد. لاگ در {log_path}، state در {trader.state_path} ذخیره شد.")


class MultiSymbolPaperTrader:
    """
    ⚠️ اصلاح ایراد Critical بررسی خارجی #1/#14: PaperTrader تک‌نماد بالا سقف
    ریسک/نقدینگی‌اش کاملاً محلی و مستقل است - اگه چند نمونه‌اش را جدا جدا اجرا
    کنی، هرکدام تا سقف کامل ریسک/نقدینگی خودشان جلو می‌روند، انگار هرکدام
    سرمایه‌ی جدا دارند. این کلاس چند PaperTrader (یکی به‌ازای هر نماد) را با
    یک PortfolioRiskManager و یک CircuitBreaker *مشترک* اجرا می‌کند، طوری که:
        - نقدینگی نقدی واقعاً بین نمادها مشترک است (اگه BTC همه‌ی نقدینگی رو
          گرفت، ETH دیگه نمی‌تونه پوزیشن باز کنه، نه اینکه فکر کنه سرمایه‌ی
          کامل جدا داره) - نگاه کن به portfolio_risk_manager.reserve_position
        - سقف «max_portfolio_risk_pct» واقعاً روی *مجموع* ریسک باز همه‌ی
          نمادها چک می‌شود، نه هر نماد جداگانه تا همون سقف

    ⚠️ اصلاح ایراد Critical بررسی خارجی #2 (Portfolio persistence): قبلاً
    self.portfolio هر بار در __init__ از صفر (`PortfolioRiskManager(total_cash=...)`)
    ساخته می‌شد، حتی اگه از قبل پوزیشن باز/ریسک باز روی نمادها وجود داشت
    (چون state هر PaperTrader جدا در paper_state_<symbol>.json ذخیره می‌شود،
    ولی هیچ‌جا portfolio.to_dict() ذخیره/بارگذاری نمی‌شد). یعنی بعد از هر
    ری‌استارت، نقدینگی/ریسک پورتفولیو به اشتباه صفر/اولیه می‌شد در حالی که
    نمادهای زیرمجموعه هنوز پوزیشن باز داشتند. الان state پورتفولیو در یک فایل
    مشترک (`portfolio_state.json`، همون‌جا کنار paper_state_<symbol>.json ها،
    با همون تضمین نوشتن اتمیک) ذخیره/بارگذاری می‌شود.

    ⚠️ اصلاح ایراد بررسی خارجی #10/#11 (CircuitBreaker واقعاً سطح-پورتفولیو
    نیست): قبلاً یک CircuitBreaker *شیء* مشترک بین نمادها بود، ولی state آن
    (`_states[symbol]`) کاملاً per-symbol بود - یعنی افت equity کلی پورتفولیو
    (که از افت هم‌زمان چند نماد کوچک تشکیل شده، بدون این‌که هیچ‌کدام به‌تنهایی
    از سقف محلی‌اش رد شود) اصلاً دیده نمی‌شد. الان هر poll_all، equity واقعی
    *کل* پورتفولیو (نقدینگی مشترک + سود/زیان شناسایی‌نشده‌ی همه‌ی پوزیشن‌های
    باز، نگاه کن به portfolio_net_liquidation_equity) زیر یک کلید مجازی
    (`PORTFOLIO_BREAKER_KEY`) روی همون CircuitBreaker مشترک چک می‌شود؛ اگر
    سقف افت روزانه‌ی *پورتفولیو* رد شود، ورود به معامله‌ی جدید روی *همه‌ی*
    نمادها متوقف می‌شود (نه فقط نمادی که به‌تنهایی افت زیادی داشته).

    این عمداً جایگزین PaperTrader تک‌نماد نشده (برای سازگاری به‌عقب و
    سادگی حالت تک‌نماد) - فقط یک راه اضافه برای وقتی واقعاً چند نماد هم‌زمان
    (طبق روحیه‌ی همین پروژه: عیار/سیلور/BTC/ETH) با یک سرمایه مشترک شبیه‌سازی
    می‌کنی.
    """

    def __init__(self, symbol_configs: dict, total_cash: float, max_portfolio_risk_pct: float = 5.0,
                 circuit_breaker_config: CircuitBreakerConfig = None, state_dir: str = ".",
                 portfolio_state_path: str = None):
        """
        symbol_configs: dict به شکل {symbol: {"market": ..., "strategy": strategy_instance,
            "risk_per_trade_pct": ..., "allow_short": False, "orderbook_fetcher": None}}

        portfolio_state_path: اختیاری - مسیر فایل مشترک state پورتفولیو (پیش‌فرض
            `<state_dir>/portfolio_state.json`). اگه از قبل وجود داشته باشد،
            state آن (نقدینگی، ریسک باز، نقدینگی رزروشده‌ی هر نماد) به‌جای
            ساختن یک PortfolioRiskManager تازه بارگذاری می‌شود - دقیقاً مثل
            رفتار PaperTrader._load_state برای state هر نماد.
        """
        from portfolio_risk_manager import PortfolioRiskManager

        self.state_dir = state_dir
        self.portfolio_state_path = portfolio_state_path or os.path.join(state_dir, "portfolio_state.json")

        saved_portfolio = _read_json_if_exists(self.portfolio_state_path)
        if saved_portfolio is not None:
            self.portfolio = PortfolioRiskManager.from_dict(saved_portfolio)
        else:
            self.portfolio = PortfolioRiskManager(total_cash=total_cash, max_portfolio_risk_pct=max_portfolio_risk_pct)

        breaker_path = os.path.join(state_dir, "circuit_breaker_state.json")
        breaker_raw = _load_optional_json(breaker_path)
        if circuit_breaker_config is not None:
            self.circuit_breaker = CircuitBreaker(circuit_breaker_config)
        elif breaker_raw is not None:
            try:
                self.circuit_breaker = CircuitBreaker.from_dict(breaker_raw)
            except Exception:
                self.circuit_breaker = CircuitBreaker(CircuitBreakerConfig())
        else:
            self.circuit_breaker = CircuitBreaker(CircuitBreakerConfig())
        self.breaker_state_path = breaker_path
        self.traders = {}
        for symbol, cfg in symbol_configs.items():
            risk_config = RiskConfig(account_balance=total_cash, risk_per_trade_pct=cfg.get("risk_per_trade_pct", 1.0))
            state_path = os.path.join(state_dir, f"paper_state_{symbol.replace('/', '_')}.json")
            self.traders[symbol] = PaperTrader(
                symbol, cfg["market"], cfg["strategy"], risk_config, allow_short=cfg.get("allow_short", False),
                state_path=state_path, portfolio=self.portfolio, circuit_breaker=self.circuit_breaker,
                orderbook_fetcher=cfg.get("orderbook_fetcher"),
            )

        # Reconcile only when there is symbol-engine state to reconcile. An
        # otherwise-empty engine set may legitimately be paired with a manually
        # reserved portfolio snapshot (e.g. a state migration), so do not erase
        # a valid persisted portfolio just because its child engines have not
        # been initialized yet. Once any engine is initialized, per-symbol
        # journals become the source of truth and the portfolio cache is rebuilt.
        has_engine_state = any(
            t.engine.state.initialized or t.engine.state.trades or t.engine.state.position is not None
            for t in self.traders.values()
        )
        if has_engine_state:
            self.portfolio.reconcile_from_traders(total_cash, self.traders)
            self._save_portfolio_state()

    def _save_portfolio_state(self):
        """ذخیره‌ی اتمیک state پورتفولیو (نگاه کن به docstring کلاس - اصلاح #2)."""
        _atomic_write_json(self.portfolio_state_path, self.portfolio.to_dict())

    def portfolio_net_liquidation_equity(self, mark_prices: dict) -> float:
        """
        equity واقعی *کل* پورتفولیو (نه هر نماد جدا) به قیمت‌های لحظه‌ای
        mark_prices ({symbol: price}). فرمول (نگاه کن به توضیح کامل در
        trading_engine.TradingEngine.unrealized_position_adjustment):

            portfolio_cash (نقدینگی نقدی واقعی‌شده‌ی مشترک)
            + مجموع اثر خالص هر پوزیشن باز (کارمزد ورود متعهدشده + سود/زیان
              شناسایی‌نشده - هزینه فرضی خروج) روی نقدینگی

        این عدد مستقل از state.balance محلی هر نماد است (که در حالت
        چندنمادی صرفاً یک baseline محاسباتی محلی است، نه equity واقعی) - نگاه
        کن به توضیح کامل در unrealized_position_adjustment.
        """
        ok, reasons = self.portfolio.require_complete_marks(mark_prices)
        if not ok:
            raise RuntimeError("portfolio equity unavailable: " + ", ".join(reasons))
        total = self.portfolio.cash
        for symbol, trader in self.traders.items():
            mark = mark_prices.get(symbol)
            if mark is None:
                continue
            total += trader.engine.unrealized_position_adjustment(mark)
        return total

    def _portfolio_breaker_check(self, mark_prices: dict, now: datetime = None):
        """
        equity کل پورتفولیو را با CircuitBreaker مشترک (زیر کلید مجازی
        PORTFOLIO_BREAKER_KEY) چک می‌کند - برای مثال سقف افت روزانه‌ی
        *مجموع* پورتفولیو (نگاه کن به docstring کلاس، اصلاح #10/#11).
        برمی‌گرداند (allowed: bool, reasons: list[str]).
        """
        equity_now = self.portfolio_net_liquidation_equity(mark_prices) if mark_prices else None
        return self.circuit_breaker.check(PORTFOLIO_BREAKER_KEY, equity_now=equity_now, now=now)

    def poll_all(self, data_by_symbol: dict, now: datetime = None) -> dict:
        """data_by_symbol: {symbol: df}. برمی‌گرداند {symbol: new_candles_processed}."""
        now = now or datetime.now(timezone.utc)

        # ⚠️ اصلاح #10/#11: قبل از پردازش هر نماد، وضعیت circuit breaker
        # *سطح-پورتفولیو* را با آخرین close هر نماد (به‌عنوان mark price
        # تقریبی لحظه‌ی همین poll) چک می‌کنیم - نگاه کن به docstring کلاس.
        mark_prices = {
            symbol: df["close"].iloc[-1] for symbol, df in data_by_symbol.items()
            if df is not None and not df.empty and "close" in df.columns
        }
        marks_complete, mark_reasons = self.portfolio.require_complete_marks(mark_prices)
        portfolio_allowed, portfolio_reasons = self._portfolio_breaker_check(mark_prices, now=now)
        if not marks_complete:
            portfolio_allowed = False
            portfolio_reasons = list(portfolio_reasons) + mark_reasons


        result = {}
        for symbol, df in data_by_symbol.items():
            if symbol not in self.traders:
                continue
            try:
                result[symbol] = self.traders[symbol].poll_once(
                    df, now=now, portfolio_entries_blocked=not portfolio_allowed,
                )
                self.circuit_breaker.record_api_result(symbol, ok=True)
            except Exception as e:
                self.circuit_breaker.record_api_result(symbol, ok=False)
                result[symbol] = f"error: {e}"

        # ⚠️ اصلاح #2: بعد از هر poll که چیزی تغییر کرده (یا حتی بدون تغییر،
        # هزینه‌ی نوشتن یک فایل کوچک ناچیز است)، state مشترک پورتفولیو هم
        # ذخیره می‌شود - وگرنه فقط state هر نماد جدا ذخیره می‌شد و نقدینگی/ریسک
        # *مشترک* بین ری‌استارت‌ها گم می‌شد (دقیقاً همون چیزی که بررسی خارجی
        # به‌عنوان مهم‌ترین ایراد این دور مطرح کرده بود).
        self._save_portfolio_state()
        _atomic_write_json(self.breaker_state_path, self.circuit_breaker.to_dict())

        if not portfolio_allowed:
            result["_portfolio_circuit_breaker"] = {"tripped": True, "reasons": portfolio_reasons}
        return result

    def status(self) -> dict:
        return {
            "portfolio": self.portfolio.status(),
            "portfolio_circuit_breaker": self.circuit_breaker.status(PORTFOLIO_BREAKER_KEY),
            "symbols": {sym: t.status() for sym, t in self.traders.items()},
        }


def _nova_market_fetch(symbol, cfg, fetch_limit=300):
    from data_fetcher import fetch_nobitex, fetch_crypto, fetch_stock_or_forex
    market=str(cfg.get("market", "nobitex")).lower()
    if market in {"nobitex", "nobitex_crypto"}:
        return fetch_nobitex(symbol.replace("/", "").upper(), resolution=cfg.get("resolution", "60"), days_back=cfg.get("days_back", 180))
    if market == "crypto":
        if not cfg.get("allow_external_exchange", False):
            raise RuntimeError("Generic crypto venue is disabled for NOVA paper trading")
        return fetch_crypto(symbol, exchange_id=cfg.get("exchange_id", "binance"), timeframe=cfg.get("timeframe", "1h"), limit=fetch_limit)
    return fetch_stock_or_forex(symbol, period=cfg.get("period", "6mo"), interval=cfg.get("interval", "1d"))


def run_multi_symbol_paper_trade(symbol_configs: dict, total_cash: float, max_portfolio_risk_pct: float = 5.0,
                                  poll_seconds: int = 60, max_iterations: int = None, fetch_limit: int = 300):
    """
    حلقه پیپر تریدینگ چندنمادی با نقدینگی/ریسک مشترک (نگاه کن به
    MultiSymbolPaperTrader). مثال:
        from strategy import STRATEGIES
        run_multi_symbol_paper_trade({
            "BTC/USDT": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
            "ETH/USDT": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
        }, total_cash=1000)
    """
    from data_fetcher import fetch_crypto, fetch_nobitex, fetch_stock_or_forex

    trader = MultiSymbolPaperTrader(symbol_configs, total_cash, max_portfolio_risk_pct)
    iteration = 0

    print(f"شروع پیپر تریدینگ چندنمادی (نقدینگی/ریسک مشترک) روی: {list(symbol_configs.keys())}")
    print("برای توقف: Ctrl+C")

    while max_iterations is None or iteration < max_iterations:
        data_by_symbol = {}
        for symbol, cfg in symbol_configs.items():
            try:
                if cfg["market"] == "nobitex":
                    data_by_symbol[symbol] = fetch_nobitex(
                        symbol.replace("/", "").upper(),
                        resolution=cfg.get("resolution", "60"),
                        days_back=cfg.get("days_back", 180),
                    )
                elif cfg["market"] == "crypto":
                    data_by_symbol[symbol] = fetch_crypto(
                        symbol, exchange_id=cfg.get("exchange_id", "binance"),
                        timeframe=cfg.get("timeframe", "1h"), limit=fetch_limit,
                    )
                else:
                    data_by_symbol[symbol] = fetch_stock_or_forex(symbol, period="6mo")
            except Exception as e:
                print(f"دریافت داده {symbol} رد شد: {e}")

        trader.poll_all(data_by_symbol)
        status = trader.status()
        print(f"\n[{datetime.now(timezone.utc).isoformat()}] نقدینگی مشترک: {status['portfolio']['cash']:.2f} | "
              f"ریسک باز کل: {status['portfolio']['total_open_risk_pct']:.2f}%")
        for symbol, s in status["symbols"].items():
            pos_note = "بدون پوزیشن" if s["open_position"] is None else f"پوزیشن {s['open_position']['side']}"
            print(f"  {symbol}: {pos_note} | معاملات: {s['total_trades']}")

        iteration += 1
        if max_iterations is None or iteration < max_iterations:
            time.sleep(poll_seconds)

    print("پیپر تریدینگ چندنمادی متوقف شد.")
    return trader
