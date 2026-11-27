"""
trading_engine.py

منطق هسته‌ای «هر کندل چه اتفاقی برای پوزیشن/موجودی می‌افته» که قبلاً فقط داخل
حلقه‌ی Backtester.run() تکرار می‌شد، اینجا به یه کلاس جدا (TradingEngine) منتقل
شده تا هم بک‌تستر هم پیپر تریدر واقعاً از یک منبع حقیقت مشترک استفاده کنن -
نه اینکه دو تا پیاده‌سازی جدا از یه منطق داشته باشیم که ممکنه از هم جدا بیفتن.

TradingEngine خودش state رو نگه می‌داره (balance, position باز, پوزیشن‌های
بسته‌شده) و متد process_candle() رو یکی‌یکی برای هر کندل صدا می‌زنیم. این یعنی:
- Backtester: توی یه حلقه، همه کندل‌های تاریخی رو پشت سر هم بهش می‌ده.
- PaperTrader: هر بار که poll می‌شه، فقط کندل(های) *جدید* رو بهش می‌ده و state
  رو (balance, پوزیشن باز, تاریخچه معاملات) روی دیسک ذخیره می‌کنه تا بین اجراها
  از دست نره - این همون چیزی بود که قبلاً نبود (هر poll از صفر بک‌تست می‌کرد و
  پوزیشن باز واقعی رو گم می‌کرد).
"""

import dataclasses
from dataclasses import dataclass, field, asdict
from typing import Optional

from risk_manager import RiskManager, RiskConfig


ENGINE_STATE_SCHEMA_VERSION = 4


@dataclass
class EngineState:
    balance: float
    position: Optional[dict] = None
    pending_signal: int = 0
    pending_atr: Optional[float] = None
    open_positions: int = 0
    open_risk_pct: float = 0.0
    trades: list = field(default_factory=list)
    total_fees_paid: float = 0.0
    last_processed_date: Optional[str] = None
    schema_version: int = ENGINE_STATE_SCHEMA_VERSION
    initialized: bool = False
    execution_state: str = "INTENT"

    def to_dict(self):
        data = asdict(self)
        data["schema_version"] = ENGINE_STATE_SCHEMA_VERSION
        return data

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict):
            raise ValueError("Engine state must be a JSON object")
        raw = dict(d)
        raw.pop("schema_version", None)
        allowed = {f.name for f in dataclasses.fields(cls) if f.name != "schema_version"}
        unknown = set(raw) - allowed
        if unknown:
            raise ValueError(f"Unknown engine state fields: {sorted(unknown)}")
        return cls(schema_version=ENGINE_STATE_SCHEMA_VERSION, **raw)


class TradingEngine:
    """
    یه پوزیشن حداکثر در هر لحظه (long یا short). هر process_candle یه ردیف
    (open/high/low/close/date/atr/signal) می‌گیره و state داخلی رو آپدیت می‌کنه.
    """

    def __init__(self, risk_config: RiskConfig, allow_short: bool = False,
                 conservative_stop_priority: bool = True, state: Optional[EngineState] = None,
                 portfolio=None, symbol: str = None, orderbook_fetcher=None):
        """
        portfolio: نمونه اختیاری PortfolioRiskManager (portfolio_risk_manager.py).
        اگه بدی، این engine بخشی از یک پورتفولیو چندنمادی مشترک می‌شه: سقف ریسک
        هم‌زمان روی *مجموع* همه‌ی engineهای مشترک در همون portfolio چک می‌شه
        (نه فقط این یکی)، و نقدینگی برای محاسبه حجم پوزیشن از portfolio.free_cash()
        میاد نه از state.balance محلی (نگاه کن به PortfolioRiskManager docstring).
        اگه ندی (پیش‌فرض None)، رفتار قبلی تک‌نماد/تک-engine کاملاً حفظ می‌شه -
        این پارامتر برای بک‌تستر تک‌نماد اصلاً استفاده نمی‌شود.

        symbol: کلید این engine داخل portfolio مشترک (لازم فقط اگه portfolio بدی).

        orderbook_fetcher: تابع اختیاری () -> dict عمق بازار (نگاه کن به
        data_fetcher.fetch_nobitex_orderbook) که اگه بدی، برای محدود کردن حجم
        پوزیشن به عمق واقعی بازار استفاده می‌شود (liquidity-aware sizing،
        بررسی خارجی #13). اگه ندی، این محدودیت اعمال نمی‌شود.
        """
        self.risk_config = risk_config
        self.allow_short = allow_short
        self.conservative_stop_priority = conservative_stop_priority
        self.fee_rate = risk_config.fee_pct / 100
        self.slip_rate = risk_config.slippage_pct / 100
        self.portfolio = portfolio
        self.symbol = symbol
        self.orderbook_fetcher = orderbook_fetcher
        self.last_error = None
        self.state = state or EngineState(balance=risk_config.account_balance)
        from execution_state import ExecutionStateMachine
        self.execution_state = ExecutionStateMachine(getattr(self.state, "execution_state", "INTENT"))
        # نکته مهم: RiskManager رو با یه *کپی* از risk_config می‌سازیم، نه رفرنس
        # مستقیم. چون process_candle هر بار risk_mgr.config.account_balance رو
        # آپدیت می‌کنه تا حجم پوزیشن بر اساس موجودی فعلی حساب بشه - اگه همون
        # آبجکت risk_config ورودی رو مستقیم می‌گرفتیم، این کار مقدار account_balance
        # اصلی (که caller برای محاسبه net_profit به‌عنوان start_balance نگه می‌داره)
        # رو هم تغییر می‌داد و باعث محاسبه غلط سود/زیان نهایی می‌شد.
        self.risk_mgr = RiskManager(dataclasses.replace(risk_config), portfolio=portfolio, symbol=symbol)
        self.risk_mgr.open_positions = self.state.open_positions
        self.risk_mgr.open_risk_pct = self.state.open_risk_pct

    def _entry_price(self, raw_price, side):
        return raw_price * (1 + self.slip_rate) if side == "long" else raw_price * (1 - self.slip_rate)

    def _exit_price(self, raw_price, side):
        return raw_price * (1 - self.slip_rate) if side == "long" else raw_price * (1 + self.slip_rate)

    @staticmethod
    def _trigger_fill_price(open_price, trigger_price, side, reason):
        """Use the bar open when a stop/target is gapped through; otherwise use the trigger."""
        if reason == "stop":
            if side == "long" and open_price <= trigger_price:
                return open_price
            if side == "short" and open_price >= trigger_price:
                return open_price
        elif reason == "target":
            if side == "long" and open_price >= trigger_price:
                return open_price
            if side == "short" and open_price <= trigger_price:
                return open_price
        return trigger_price

    def _calc_pnl(self, entry_price, exit_price, size, side):
        return (exit_price - entry_price) * size if side == "long" else (entry_price - exit_price) * size

    def _close_position(self, exit_price_raw, reason, exit_time):
        position = self.state.position
        exit_price = self._exit_price(exit_price_raw, position["side"])
        exit_fee = exit_price * position["position_size"] * self.fee_rate
        pnl = self._calc_pnl(position["entry_price"], exit_price, position["position_size"], position["side"]) \
            - position["entry_fee"] - exit_fee
        self.state.total_fees_paid += position["entry_fee"] + exit_fee
        self.state.trades.append({
            "entry_time": position["entry_time"], "exit_time": exit_time, "side": position["side"],
            "entry_price": position["entry_price"], "exit_price": exit_price,
            "stop_loss": position["stop_loss"], "take_profit": position["take_profit"],
            "pnl": round(pnl, 2), "reason": reason,
        })
        self.state.balance += pnl
        if self.portfolio is not None:
            # ⚠️ اصلاح Critical (Shared Cash واقعاً مشترک نیست): قبلاً فقط
            # adjust_cash(pnl) صدا زده می‌شد - یعنی نقدینگی رزروشده‌ی این
            # پوزیشن (که موقع باز شدن در calc_position/reserve_position قفل
            # شده بود) هیچ‌وقت واقعاً «آزاد» نمی‌شد (چون reserved_cash اصلاً
            # وجود نداشت). الان دقیقاً همون مقداری که موقع باز شدن رزرو شده
            # بود (position["reserved_cash_amount"]/["reserved_risk_pct"]) را
            # آزاد می‌کنیم و هم‌زمان pnl واقعی را روی cash مشترک اعمال می‌کنیم -
            # هر دو در یک فراخوانی اتمیک (portfolio.release_position).
            reserved_amount = position.get("reserved_cash_amount", 0.0)
            reserved_risk_pct = position.get("reserved_risk_pct", self.risk_config.risk_per_trade_pct)
            self.portfolio.release_position(self.symbol, reserved_risk_pct, reserved_amount, pnl)
        self.risk_mgr.register_close()
        self.state.open_positions = self.risk_mgr.open_positions
        self.state.open_risk_pct = self.risk_mgr.open_risk_pct
        self.state.position = None
        try:
            self.execution_state.transition("CLOSED")
            self.state.execution_state = self.execution_state.state.value
        except ValueError:
            # Backtest may reuse the engine for multiple independent fills; each
            # fill gets a fresh lifecycle after the previous one is fully closed.
            pass
        from execution_state import ExecutionStateMachine
        self.execution_state = ExecutionStateMachine()

    def process_candle(self, open_price, high, low, close, date, signal, atr_value, entries_allowed=True):
        """
        یه کندل جدید رو پردازش می‌کنه. `signal` و `atr_value` مال *این* کندله
        ولی طبق قانون بدون-لوکاِهد پروژه، برای بازکردن/بستن پوزیشن از
        pending_signal/pending_atr (یعنی کندل قبلی) استفاده می‌شه - این کندل
        فقط قیمت باز-شدنش برای اجرا استفاده می‌شه، بعد signal/atr خودش می‌شه
        pending برای کندل بعدی.

        entries_allowed: ⚠️ برای CircuitBreaker (بررسی خارجی #12). وقتی False
        باشه، پوزیشن *جدید* باز نمی‌شود (مثلاً چون سقف ضرر روزانه یا حداکثر
        باخت‌های متوالی رد شده)، ولی بستن پوزیشن *باز موجود* (استاپ/تارگت/سیگنال
        مخالف) طبیعتاً ادامه پیدا می‌کند - چون قطع‌شدن مدیریت ریسک روی پوزیشن
        باز خودش خطرناک‌تر است. پیش‌فرض True یعنی رفتار قبلی (بدون circuit
        breaker) کاملاً حفظ می‌شود.
        """
        position = self.state.position

        if position is not None:
            should_close_long = position["side"] == "long" and self.state.pending_signal == -1
            should_close_short = position["side"] == "short" and self.state.pending_signal == 1
            if should_close_long or should_close_short:
                self._close_position(open_price, "signal", date)
                position = None

        if position is None and entries_allowed:
            side = None
            if self.state.pending_signal == 1:
                side = "long"
            elif self.state.pending_signal == -1 and self.allow_short:
                side = "short"

            if side is not None:
                entry_price = self._entry_price(open_price, side)
                # اگه بخشی از یک portfolio مشترک هستیم، نقدینگی واقعی برای محاسبه
                # حجم پوزیشن از cash *مشترک* پورتفولیو میاد (نه balance محلی این
                # نماد) - این دقیقاً همون چیزیه که اصلاح #14 (Cash واقعی
                # Portfolio) می‌خواست: یک سرمایه واحد بین چند نماد.
                self.risk_mgr.config.account_balance = (
                    self.portfolio.free_cash() if self.portfolio is not None else self.state.balance
                )
                available_depth = None
                market_quality_ok = True
                if self.orderbook_fetcher is not None:
                    try:
                        ob = self.orderbook_fetcher()
                        from data_fetcher import estimate_available_depth
                        available_depth = estimate_available_depth(ob, side)
                        if available_depth is None or float(available_depth) <= 0:
                            raise ValueError("orderbook returned no executable depth")
                    except Exception as exc:
                        # Risk-critical market-quality input must fail closed.
                        market_quality_ok = False
                        self.last_error = f"orderbook_unavailable:{exc}"
                plan = None if not market_quality_ok else self.risk_mgr.calc_position(
                    entry_price, self.state.pending_atr, side=side,
                    available_market_depth=available_depth
                )
                if plan is not None:
                    # ⚠️ از plan["entry_fee"] (که calc_position خودش با fee_rate یکسان
                    # محاسبه کرده) استفاده می‌کنیم، نه یک محاسبه‌ی جداگانه‌ی تکراری -
                    # چون calc_position از همین entry_fee برای رزرو نقدینگی واقعی روی
                    # portfolio مشترک (reserved_cash_amount) هم استفاده کرده؛ اگر اینجا
                    # دوباره جداگانه حساب می‌شد، هر تفاوت گرد کردن/دقت بین این دو می‌توانست
                    # باعث شود entry_fee ثبت‌شده در position با مقدار واقعاً رزروشده در
                    # portfolio کمی فرق کند.
                    entry_fee = plan.get("entry_fee")
                    if entry_fee is None:
                        entry_fee = entry_price * plan["position_size"] * self.fee_rate
                    self.execution_state.transition("SUBMITTING")
                    self.execution_state.transition("ACKNOWLEDGED")
                    self.execution_state.transition("FILLED")
                    self.state.execution_state = self.execution_state.state.value
                    self.state.position = {**plan, "side": side, "entry_time": date, "entry_fee": entry_fee}
                    self.risk_mgr.register_open()
                    self.state.open_positions = self.risk_mgr.open_positions
                    self.state.open_risk_pct = self.risk_mgr.open_risk_pct
                    position = self.state.position

        if position is not None:
            if position["side"] == "long":
                hit_stop = low <= position["stop_loss"]
                hit_target = high >= position["take_profit"]
            else:
                hit_stop = high >= position["stop_loss"]
                hit_target = low <= position["take_profit"]

            if hit_stop and hit_target:
                use_stop = self.conservative_stop_priority
            else:
                use_stop = hit_stop

            if hit_stop or hit_target:
                trigger = position["stop_loss"] if use_stop else position["take_profit"]
                reason = "stop" if use_stop else "target"
                raw_exit = self._trigger_fill_price(open_price, trigger, position["side"], reason)
                self._close_position(raw_exit, reason, date)

        self.state.pending_signal = int(signal)
        self.state.pending_atr = float(atr_value)
        self.state.last_processed_date = str(date)
        self.state.execution_state = self.execution_state.state.value
        self.state.initialized = True

    def close_open_position_at(self, price, date, reason="end_of_data"):
        if self.state.position is not None:
            self._close_position(price, reason, date)

    def unrealized_pnl(self, mark_price: float) -> float:
        """
        سود/زیان شناسایی‌نشده پوزیشن باز فعلی به قیمت لحظه‌ای (mark_price)، بدون
        احتساب اسلیپیج/کارمزد فرضی خروج (چون این یک خروج واقعی نیست، فقط ارزش‌گذاری
        لحظه‌ای equity است). اگر پوزیشنی باز نباشد صفر برمی‌گرداند.
        """
        position = self.state.position
        if position is None:
            return 0.0
        return self._calc_pnl(position["entry_price"], mark_price, position["position_size"], position["side"])

    def equity(self, mark_price: float) -> float:
        """
        balance نقدی + سود/زیان شناسایی‌نشده پوزیشن باز = equity واقعی لحظه‌ای

        ⚠️ توجه (بررسی خارجی #2): این «gross equity» است - entry fee (که از
        لحظه بازشدن پوزیشن واقعاً *متعهد* شده ولی هنوز از balance کم نشده) و
        exit fee/slippage تخمینی (هزینه‌ی فرضی بستن *همین الان*) در این عدد
        لحاظ نمی‌شوند. برای drawdown/ریسک تاریخی بک‌تستر همین gross equity کافی
        و سازگار با نسخه‌های قبلی است (رفتار این متد عمداً عوض نشده تا تست‌های
        موجود drawdown نشکنند) - اما برای اینکه واقعاً بدانی همین الان اگر
        پوزیشن را می‌بستی چقدر پول نقد به دست می‌آوردی، از
        `net_liquidation_equity()` استفاده کن.
        """
        return self.state.balance + self.unrealized_pnl(mark_price)

    def net_liquidation_equity(self, mark_price: float) -> float:
        """
        ⚠️ اصلاح (بررسی خارجی #2): «net liquidation value» واقعی - یعنی اگر
        همین الان با mark_price پوزیشن باز را می‌بستی (با اسلیپیج و کارمزد
        واقعی خروج، به‌علاوه کارمزد ورودی که از قبل متعهد شده)، دقیقاً چقدر پول
        نقد در حساب باقی می‌ماند. برخلاف balance (که تا لحظه بسته‌شدن واقعی
        entry_fee را کم نمی‌کند) و equity() (که gross است، بدون فرض هزینه
        خروج)، این متد "بدترین‌حالت محافظه‌کارانه" برای تصمیم‌گیری ریسک/drawdown
        زنده (مثلاً در CircuitBreaker) است.
        """
        position = self.state.position
        if position is None:
            return self.state.balance

        gross_unrealized = self.unrealized_pnl(mark_price)
        exit_price_est = self._exit_price(mark_price, position["side"])
        estimated_exit_fee = exit_price_est * position["position_size"] * self.fee_rate
        # اسلیپیج خروج از قبل داخل exit_price_est (نسبت به mark_price خام) لحاظ شده
        return self.state.balance - position["entry_fee"] + gross_unrealized - estimated_exit_fee

    def unrealized_position_adjustment(self, mark_price: float) -> float:
        """
        ⚠️ اصلاح ایراد بررسی خارجی #11 («CircuitBreaker با shared cash فعلی
        حتی equity واقعی Portfolio را هم نمی‌بیند»): این متد دقیقاً معادل
        `net_liquidation_equity(mark_price) - state.balance` است - یعنی خالص
        اثر پوزیشن باز فعلی (کارمزد ورود متعهدشده + سود/زیان شناسایی‌نشده -
        هزینه فرضی خروج) روی نقدینگی، *مستقل از baseline محلی* state.balance.

        چرا این مهم است: در حالت چندنمادی مشترک (MultiSymbolPaperTrader)،
        هر TradingEngine محلی از account_balance اولیه‌ی کامل (نه سهم واقعی‌اش
        از نقدینگی مشترک) شروع می‌شود - یعنی state.balance محلی هر نماد به‌خودی‌خود
        "equity واقعی پورتفولیو" نیست. اما چون این تفاضل (delta) کاملاً به
        باقی‌ماندهٔ همان پوزیشن باز مربوط است و baseline در تفریق حذف می‌شود،
        می‌توان equity واقعی *کل پورتفولیو* را این‌طور محاسبه کرد:

            portfolio_equity_now = portfolio.cash
                + sum(engine.unrealized_position_adjustment(mark) برای هر نماد با پوزیشن باز)

        نگاه کن به paper_trader.MultiSymbolPaperTrader.portfolio_net_liquidation_equity
        که دقیقاً همین فرمول را برای تغذیه‌ی CircuitBreaker سطح-پورتفولیو استفاده می‌کند.
        """
        if self.state.position is None:
            return 0.0
        return self.net_liquidation_equity(mark_price) - self.state.balance
