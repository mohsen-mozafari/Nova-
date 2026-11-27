"""
portfolio_risk_manager.py

⚠️ اصلاح ایراد Critical بررسی خارجی #1 و #14:

قبلاً `max_portfolio_risk_pct` در RiskManager فقط روی state داخلی *همان یک*
RiskManager چک می‌شد. اگه چند TradingEngine هم‌زمان روی نمادهای مختلف
(مثلاً BTC، ETH، طلا، نقره) اجرا می‌شدند - که دقیقاً همون سناریویی است که
watchlist_analysis.py برایش طراحی شده - هرکدام جداگانه تا سقف «۵٪» خودشان
می‌توانستند ریسک باز کنند. یعنی مجموع ریسک واقعی می‌توانست ۵٪ × تعداد نماد
بشود، نه ۵٪ کل سرمایه - دقیقاً برخلاف چیزی که اسم پارامتر ادعا می‌کرد.

هم‌زمان (ایراد #14)، هر TradingEngine موجودی (`balance`) خودش را جدا مدیریت
می‌کرد، انگار هر نماد سرمایه‌ی مستقل خودش را دارد - در حالی که در عمل معمولاً
یک سرمایه‌ی واحد بین چند نماد مشترک است (اگه ۱۰۰٪ نقدینگی صرف BTC بشه، دیگه
پولی برای ETH نمی‌ماند، حتی اگه RiskManager هر کدام جداگانه اجازه بدهد).

⚠️⚠️ اصلاح دوم (بررسی خارجی دور سوم، ایراد #1 دوباره - این بار واقعاً کامل):
نسخه‌ی قبلی این ماژول (`cash`/`can_open`/`register_open`/`adjust_cash`) سقف
*ریسک* را واقعاً بین نمادها مشترک می‌کرد، ولی نقدینگی نقدی (`cash`) را فقط
موقع *بسته‌شدن* پوزیشن (با pnl واقعی‌شده) به‌روز می‌کرد - نه موقع *باز شدن*ش.
یعنی اگر BTC و ETH هر دو هم‌زمان با cash=1000 پوزیشن باز می‌کردند، هر دو
`portfolio.free_cash()` را همچنان 1000 می‌دیدند و هر کدام تا ۱۰۰٪ نقدینگی
(۱۰۰۰ دلار) پوزیشن می‌گرفتند - یعنی مجموع پوزیشن باز واقعی می‌توانست ۲۰۰۰
دلار روی ۱۰۰۰ دلار نقدینگی واقعی بشود؛ نقدینگی هیچ‌وقت واقعاً «رزرو» نمی‌شد.

الان سه مفهوم صریح و جدا از هم نگه داشته می‌شوند (دقیقاً مثل یک کارگزاری
واقعی: cash balance / reserved margin / buying power):
    - `cash`: نقدینگی نقدی واقعی‌شده (فقط با pnl واقعی بسته‌شدن معاملات
      تغییر می‌کند - همون معنی قبلی، برای سازگاری به‌عقب حفظ شده)
    - `reserved_cash` (به‌ازای هر نماد): مقدار نقدینگی‌ای که همین الان صرف
      *باز نگه‌داشتن* پوزیشن(های) باز آن نماد شده (ارزش اسمی ورود + کارمزد
      ورود) و تا وقتی آن پوزیشن بسته نشده، برای نماد دیگری قابل‌استفاده نیست
    - `free_cash()` = cash - مجموع reserved_cash همه‌ی نمادها: این عددیه که
      واقعاً برای اندازه‌گیری حجم پوزیشن *جدید* استفاده می‌شه (نگاه کن به
      RiskManager.calc_position -> account_balance)

باز شدن و بسته شدن پوزیشن باید همیشه از طریق `reserve_position()` و
`release_position()` انجام بشه (نه can_open/register_open/register_close
قدیمی به‌تنهایی) - این دو متد هم چک ریسک/نقدینگی و هم ثبت را در *یک* بخش
بحرانی (critical section، با یک قفل) انجام می‌دهند.

⚠️ اصلاح ایراد #3 (بررسی خارجی دور سوم - atomicity/TOCTOU race): نسخه‌ی قبلی
`can_open()` (چک) و `register_open()` (ثبت) دو متد *جدا* بودند - یعنی بین
فراخوانی این دو، یک thread دیگر می‌توانست از همون «پنجره» عبور کند و هر دو
سقف را رد کنند (Thread A: can_open->True, Thread B: can_open->True, بعد هر
دو register_open را صدا بزنند - جمعاً از سقف رد شده ولی هیچ‌کدام به‌تنهایی
لحظه‌ی چک از سقف رد نشده بودند). `reserve_position()` این دو مرحله را زیر
یک قفل واحد ادغام می‌کند تا چنین race ای اصلاً ممکن نباشد.

استفاده (نگاه کن به paper_trader.MultiSymbolPaperTrader برای مثال کامل‌تر):
    portfolio = PortfolioRiskManager(total_cash=1000, max_portfolio_risk_pct=5.0)
    rc_btc = RiskConfig(account_balance=1000, ...)   # account_balance اولیه فقط برای محاسبه؛ نقدینگی واقعی از portfolio میاد
    engine_btc = TradingEngine(rc_btc, portfolio=portfolio, symbol="BTC/USDT")
    engine_eth = TradingEngine(rc_eth, portfolio=portfolio, symbol="ETH/USDT")
"""

import threading
from dataclasses import dataclass, field


@dataclass
class SymbolRiskState:
    open_positions: int = 0
    open_risk_pct: float = 0.0
    max_open_positions: int = 5
    # ⚠️ فیلد جدید (اصلاح Shared-Cash): نقدینگی‌ای که همین الان صرف باز
    # نگه‌داشتن پوزیشن(های) باز *این نماد* شده - تا بسته نشود، از free_cash
    # کل پورتفولیو کم می‌ماند (نگاه کن به docstring بالای فایل).
    reserved_cash: float = 0.0


class PortfolioRiskManager:
    def __init__(self, total_cash: float, max_portfolio_risk_pct: float = 5.0,
                 max_total_positions: int = None):
        """
        total_cash: نقدینگی نقدی مشترک بین همه‌ی نمادها (نه سرمایه‌ی هر نماد جداگانه)
        max_portfolio_risk_pct: سقف مجموع ریسک باز هم‌زمان *روی کل پورتفولیو*
            (جمع risk_per_trade_pct همه‌ی پوزیشن‌های باز روی همه‌ی نمادها)
        max_total_positions: سقف تعداد کل پوزیشن‌های باز هم‌زمان روی کل
            پورتفولیو (اختیاری - اگه ندی فقط سقف هر نماد جداگانه اعمال می‌شه)
        """
        self.cash = float(total_cash)
        self.max_portfolio_risk_pct = max_portfolio_risk_pct
        self.max_total_positions = max_total_positions
        self._symbols: dict[str, SymbolRiskState] = {}
        # چون paper trading می‌تواند از چند thread/poll جدا صدا زده شود،
        # قفل ساده برای جلوگیری از race condition روی ثبت باز/بسته شدن پوزیشن
        self._lock = threading.RLock()

    def register_symbol(self, symbol: str, max_open_positions: int = 5):
        if symbol not in self._symbols:
            self._symbols[symbol] = SymbolRiskState(max_open_positions=max_open_positions)

    @property
    def total_open_risk_pct(self) -> float:
        return sum(s.open_risk_pct for s in self._symbols.values())

    @property
    def total_open_positions(self) -> int:
        return sum(s.open_positions for s in self._symbols.values())

    @property
    def total_reserved_cash(self) -> float:
        return sum(s.reserved_cash for s in self._symbols.values())

    # ------------------------------------------------------------------ #
    # API جدید و اصلی: reserve_position / release_position (اتمیک، هم ریسک
    # هم نقدینگی را با هم چک/ثبت می‌کنند). API قدیمی (can_open/register_open/
    # register_close/adjust_cash) پایین‌تر برای سازگاری به‌عقب نگه داشته شده.
    # ------------------------------------------------------------------ #

    def reserve_position(self, symbol: str, risk_pct: float, cash_amount: float):
        """
        تلاش برای رزرو *هم‌زمان* ریسک و نقدینگی لازم برای باز کردن یک پوزیشن
        جدید روی symbol - همه زیر یک قفل واحد (بدون پنجره‌ی race بین چک و ثبت).

        cash_amount: نقدینگی واقعی‌ای که با باز شدن این پوزیشن قفل می‌شود
            (معمولاً ارزش اسمی ورود + کارمزد ورود - نگاه کن به
            trading_engine.TradingEngine._entry_price/_close_position).

        برمی‌گرداند (allowed: bool, reason: Optional[str]). اگر allowed=True،
        ریسک/تعداد پوزیشن/نقدینگی رزرو *همین‌جا* ثبت شده‌اند (caller نباید
        دوباره register_open را صدا بزند).
        """
        with self._lock:
            self.register_symbol(symbol)
            if self.max_total_positions is not None and self.total_open_positions >= self.max_total_positions:
                return False, "سقف تعداد کل پوزیشن‌های باز پورتفولیو رد شده"

            if self.total_open_risk_pct + risk_pct > self.max_portfolio_risk_pct:
                return False, (
                    f"سقف ریسک کل پورتفولیو رد می‌شود: ریسک باز فعلی "
                    f"{self.total_open_risk_pct:.2f}% + این معامله {risk_pct:.2f}% > "
                    f"سقف {self.max_portfolio_risk_pct:.2f}%"
                )

            free = self.cash - self.total_reserved_cash
            if cash_amount > free + 1e-9:
                return False, (
                    f"نقدینگی آزاد پورتفولیو کافی نیست: این پوزیشن {cash_amount:.2f} لازم دارد، "
                    f"فقط {free:.2f} آزاد است (نقدینگی کل {self.cash:.2f}، رزروشده "
                    f"{self.total_reserved_cash:.2f} روی پوزیشن‌های باز دیگر)"
                )

            state = self._symbols[symbol]
            state.open_positions += 1
            state.open_risk_pct += risk_pct
            state.reserved_cash += cash_amount
            return True, None

    def release_position(self, symbol: str, risk_pct: float, cash_amount: float, realized_pnl: float):
        """
        آزادسازی ریسک/نقدینگی رزروشده (که reserve_position ثبت کرده بود) موقع
        بسته‌شدن پوزیشن + اعمال pnl واقعی‌شده روی نقدینگی نقدی مشترک - همه
        اتمیک، زیر یک قفل.

        cash_amount: باید همون مقداری باشه که موقع باز شدن همین پوزیشن به
            reserve_position داده شده بود (نه یه مقدار جدید) - تا reserved_cash
            دقیقاً صفر برگرده، نه با خطای انباشتی.
        """
        with self._lock:
            self.register_symbol(symbol)
            state = self._symbols[symbol]
            state.open_positions = max(0, state.open_positions - 1)
            state.open_risk_pct = max(0.0, state.open_risk_pct - risk_pct)
            state.reserved_cash = max(0.0, state.reserved_cash - cash_amount)
            self.cash += realized_pnl

    # ------------------------------------------------------------------ #
    # API قدیمی - برای سازگاری به‌عقب نگه داشته شده (مثلاً اگه کد/تستی
    # مستقیم اینها را صدا می‌زند). ⚠️ توجه: can_open/register_open/
    # register_close به‌تنهایی مشکل reserved-cash را حل نمی‌کنند (چون
    # cash_amount نمی‌گیرند) - کد جدید (risk_manager.py/trading_engine.py)
    # از reserve_position/release_position بالا استفاده می‌کند.
    # ------------------------------------------------------------------ #

    def can_open(self, symbol: str, risk_pct: float):
        """⚠️ Deprecated: فقط ریسک را چک می‌کند، نقدینگی را نه. از reserve_position استفاده کن."""
        with self._lock:
            if self.max_total_positions is not None and self.total_open_positions >= self.max_total_positions:
                return False, "سقف تعداد کل پوزیشن‌های باز پورتفولیو رد شده"
            if self.total_open_risk_pct + risk_pct > self.max_portfolio_risk_pct:
                return False, (
                    f"سقف ریسک کل پورتفولیو رد می‌شود: ریسک باز فعلی "
                    f"{self.total_open_risk_pct:.2f}% + این معامله {risk_pct:.2f}% > "
                    f"سقف {self.max_portfolio_risk_pct:.2f}%"
                )
            return True, None

    def register_open(self, symbol: str, risk_pct: float):
        """⚠️ Deprecated: فقط ریسک را ثبت می‌کند، نقدینگی را رزرو نمی‌کند. از reserve_position استفاده کن."""
        with self._lock:
            self.register_symbol(symbol)
            state = self._symbols[symbol]
            state.open_positions += 1
            state.open_risk_pct += risk_pct

    def register_close(self, symbol: str, risk_pct: float):
        """⚠️ Deprecated: از release_position استفاده کن (که reserved_cash را هم آزاد می‌کند)."""
        with self._lock:
            self.register_symbol(symbol)
            state = self._symbols[symbol]
            state.open_positions = max(0, state.open_positions - 1)
            state.open_risk_pct = max(0.0, state.open_risk_pct - risk_pct)

    def adjust_cash(self, delta: float):
        """موجودی نقدی مشترک را با pnl واقعی‌شده (مثبت یا منفی) به‌روزرسانی می‌کند."""
        with self._lock:
            self.cash += delta

    def free_cash(self) -> float:
        """
        نقدینگی نقدی *واقعاً آزاد* برای محاسبه حجم پوزیشن جدید - یعنی نقدینگی
        کل منهای هر چیزی که همین الان صرف پوزیشن‌های باز دیگر شده
        (reserved_cash). قبلاً این متد فقط `self.cash` خام را برمی‌گرداند
        (بدون کم کردن reserved_cash) که دقیقاً ریشه‌ی باگ Shared-Cash بود.
        """
        with self._lock:
            return self.cash - self.total_reserved_cash

    def require_complete_marks(self, marks: dict, *, now=None, max_age_seconds=None) -> tuple[bool, list[str]]:
        """Fail closed when an open position has no valid current mark.

        Missing marks must never make exposure disappear from portfolio equity.
        Optional timestamps may be supplied as ``<symbol>__timestamp``.
        """
        reasons=[]
        with self._lock:
            for symbol, state in self._symbols.items():
                if state.open_positions <= 0:
                    continue
                mark=marks.get(symbol)
                if mark is None or float(mark) <= 0:
                    reasons.append(f"missing_mark:{symbol}")
                    continue
                if max_age_seconds is not None and now is not None:
                    mts=marks.get(f"{symbol}__timestamp")
                    if mts is not None:
                        import pandas as pd
                        age=(pd.Timestamp(now, tz="UTC") if pd.Timestamp(now).tzinfo is None else pd.Timestamp(now).tz_convert("UTC")) - (pd.Timestamp(mts, tz="UTC") if pd.Timestamp(mts).tzinfo is None else pd.Timestamp(mts).tz_convert("UTC"))
                        if age.total_seconds() > float(max_age_seconds):
                            reasons.append(f"stale_mark:{symbol}")
        return not reasons, reasons

    def status(self) -> dict:
        with self._lock:
            return {
                "cash": round(self.cash, 2),
                "reserved_cash": round(self.total_reserved_cash, 2),
                "free_cash": round(self.cash - self.total_reserved_cash, 2),
                "total_open_risk_pct": round(self.total_open_risk_pct, 3),
                "max_portfolio_risk_pct": self.max_portfolio_risk_pct,
                "total_open_positions": self.total_open_positions,
                "per_symbol": {
                    sym: {
                        "open_positions": s.open_positions,
                        "open_risk_pct": round(s.open_risk_pct, 3),
                        "reserved_cash": round(s.reserved_cash, 2),
                    }
                    for sym, s in self._symbols.items()
                },
            }

    def to_dict(self) -> dict:
        """
        برای persist کردن state پورتفولیو روی دیسک (شبیه EngineState.to_dict).

        ⚠️ اصلاح ایراد Critical بررسی خارجی #2 («Portfolio state اصلاً همراه
        PaperTrader ذخیره نمی‌شود»): این متد از قبل وجود داشت ولی هیچ‌جای
        paper_trader.py صدا زده نمی‌شد - یعنی state این PortfolioRiskManager
        (cash مشترک، ریسک باز کل، و حالا reserved_cash) بین اجراهای پیپر
        تریدینگ گم می‌شد. الان MultiSymbolPaperTrader این متد (و from_dict
        پایین) را واقعاً در یک فایل مشترک (portfolio_state.json) ذخیره/بارگذاری
        می‌کند - نگاه کن به paper_trader.MultiSymbolPaperTrader._save_portfolio_state.
        """
        return {
            "cash": self.cash,
            "max_portfolio_risk_pct": self.max_portfolio_risk_pct,
            "max_total_positions": self.max_total_positions,
            "symbols": {
                sym: {
                    "open_positions": s.open_positions, "open_risk_pct": s.open_risk_pct,
                    "max_open_positions": s.max_open_positions, "reserved_cash": s.reserved_cash,
                }
                for sym, s in self._symbols.items()
            },
        }

    def reconcile_from_traders(self, initial_cash: float, traders: dict):
        """Rebuild portfolio aggregates from per-symbol engine journals.

        This protects against a partial portfolio_state write: the symbol engine
        states and their closed-trade journals are the source of truth.
        """
        with self._lock:
            realized_pnl = 0.0
            expected_symbols = {}
            for symbol, trader in traders.items():
                engine = trader.engine
                realized_pnl += sum(float(t.get("pnl", 0.0)) for t in engine.state.trades)
                pos = engine.state.position
                if pos is None:
                    expected_symbols[symbol] = SymbolRiskState(max_open_positions=trader.risk_config.max_open_positions)
                else:
                    expected_symbols[symbol] = SymbolRiskState(
                        open_positions=1,
                        open_risk_pct=float(pos.get("reserved_risk_pct", trader.risk_config.risk_per_trade_pct)),
                        max_open_positions=trader.risk_config.max_open_positions,
                        reserved_cash=float(pos.get("reserved_cash_amount", 0.0)),
                    )
            self.cash = float(initial_cash) + realized_pnl
            self._symbols = expected_symbols

    @classmethod
    def from_dict(cls, d: dict) -> "PortfolioRiskManager":
        pm = cls(total_cash=d["cash"], max_portfolio_risk_pct=d.get("max_portfolio_risk_pct", 5.0),
                  max_total_positions=d.get("max_total_positions"))
        for sym, s in d.get("symbols", {}).items():
            pm._symbols[sym] = SymbolRiskState(
                open_positions=s.get("open_positions", 0), open_risk_pct=s.get("open_risk_pct", 0.0),
                max_open_positions=s.get("max_open_positions", 5),
                reserved_cash=s.get("reserved_cash", 0.0),
            )
        return pm
