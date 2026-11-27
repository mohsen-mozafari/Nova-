"""
risk_manager.py
مهم‌ترین بخش هر سیستم معاملاتی واقعی. یک استراتژی خوب بدون مدیریت ریسک
دیر یا زود کل سرمایه را از بین می‌برد.

قوانین اینجا:
- هیچ‌وقت بیش از drasad مشخصی از سرمایه در یک معامله ریسک نشود (پیش‌فرض 1%)
- حجم پوزیشن بر اساس فاصله تا حد ضرر محاسبه می‌شود، نه یک عدد ثابت
- حد ضرر و حد سود بر اساس ATR (نوسان واقعی بازار) تعیین می‌شود، نه اعداد دلخواه
- سقف ریسک هم‌زمان کل پورتفولیو (max_portfolio_risk) رعایت می‌شود
"""

from dataclasses import dataclass


@dataclass
class RiskConfig:
    account_balance: float
    risk_per_trade_pct: float = 1.0      # درصد سرمایه که در هر معامله ریسک می‌شود
    max_portfolio_risk_pct: float = 5.0  # سقف مجموع ریسک باز هم‌زمان
    atr_stop_multiplier: float = 2.0     # حد ضرر = ورود - atr_stop_multiplier * ATR
    atr_target_multiplier: float = 3.0   # حد سود = ورود + atr_target_multiplier * ATR (ریسک به ریوارد >= 1.5)
    max_open_positions: int = 5
    fee_pct: float = 0.15                # کارمزد هر طرف معامله (ورود یا خروج)، پیش‌فرض تقریبی نوبیتکس/کارگزاری‌ها - حتماً با نرخ واقعی خودت عوض کن
    slippage_pct: float = 0.05           # لغزش قیمت تخمینی هر طرف معامله (فاصله بین قیمتی که می‌خوای و قیمتی که واقعاً می‌گیری)

    # --- اصلاح Critical: قبلاً position_size فقط از risk_amount/stop_distance
    # می‌اومد و هیچ سقفی رو ارزش اسمی پوزیشن نسبت به موجودی حساب نداشت. با
    # stop_distance کوچک (مثلاً ATR پایین)، این می‌تونست به‌راحتی پوزیشنی چند
    # برابر کل موجودی حساب بسازه - که برای یه حساب spot عملاً غیرممکنه (پول
    # کافی برای خریدش وجود نداره) و برای حساب مارجین/فیوچرز یعنی لوریج پنهان
    # و کنترل‌نشده. الان position_size هم‌زمان با این سقف‌ها هم چک می‌شه.
    max_leverage: float = 1.0            # 1.0 یعنی spot واقعی: نمی‌تونی بیشتر از نقدینگی موجود بخری
    max_position_notional_pct: float = 100.0  # سقف ارزش اسمی هر پوزیشن به‌عنوان درصدی از موجودی حساب


class RiskManager:
    def __init__(self, config: RiskConfig, portfolio=None, symbol: str = None):
        """
        portfolio: نمونه اختیاری از PortfolioRiskManager (در portfolio_risk_manager.py).
        اگه بدی، سقف ریسک هم‌زمان روی *مجموع همه‌ی نمادهایی* که با این
        portfolio مشترک ثبت شدن چک می‌شه، نه فقط ریسک باز همین یک RiskManager -
        این دقیقاً اصلاح ایراد بررسی خارجی #1 است («max_portfolio_risk_pct
        هنوز Portfolio واقعی نیست چون هر RiskManager فقط state خودش رو می‌دونه»).
        اگه portfolio ندی، رفتار قبلی (فقط ریسک محلی همین RiskManager) حفظ می‌شه -
        سازگار به‌عقب با بک‌تستر تک‌نماد.
        """
        self.config = config
        self.open_risk_pct = 0.0
        self.open_positions = 0
        self.portfolio = portfolio
        self.symbol = symbol or "default"
        if self.portfolio is not None:
            self.portfolio.register_symbol(self.symbol, config.max_open_positions)

    def calc_position(self, entry_price: float, atr_value: float, side: str = "long",
                       available_market_depth: float = None, *, data_quality: float = 1.0,
                       event_risk_level: str = "normal", confidence_pct: float | None = None):
        """
        محاسبه حد ضرر، حد سود و حجم پوزیشن بر اساس ریسک مجاز.
        برمی‌گرداند: dict شامل stop_loss, take_profit, position_size, risk_amount
        یا None اگر معامله رد شود (به دلیل نقض قوانین ریسک).

        available_market_depth: ⚠️ اصلاح (بررسی خارجی #13 - liquidity-aware
        sizing). اگه بدی (مثلاً از data_fetcher.estimate_available_depth)،
        حجم پوزیشن هیچ‌وقت از این عدد بیشتر نمی‌شود - یعنی سیستم دیگر حجمی را
        پیشنهاد نمی‌دهد که در عمق واقعی بازار قابل‌اجرا نباشد (برای نمادهای
        کم‌عمق مثل بعضی صندوق‌های ETF ایران یا آلت‌کوین‌های کم‌حجم اهمیت زیادی دارد).
        اگه ندی (None، پیش‌فرض)، این محدودیت اصلاً اعمال نمی‌شود (رفتار قبلی).
        """
        if atr_value <= 0 or entry_price <= 0:
            return None
        # Dynamic safety scaling: poor data/event conditions reduce size rather
        # than forcing a binary all-or-nothing gate. Hard-critical events still block.
        dq = max(0.0, min(1.0, float(data_quality)))
        level = str(event_risk_level or "normal").lower()
        if level in {"critical", "extreme"}:
            return None
        event_scale = {"normal":1.0, "medium":0.70, "high":0.35, "warning":0.70}.get(level, 0.50)
        quality_scale = 0.25 if dq < 0.70 else (0.50 if dq < 0.80 else (0.75 if dq < 0.90 else 1.0))
        conf_scale = 1.0 if confidence_pct is None else max(0.35, min(1.0, float(confidence_pct)/100.0))
        safety_scale = min(event_scale, quality_scale, conf_scale)

        if self.open_positions >= self.config.max_open_positions:
            return None  # سقف تعداد پوزیشن‌های باز محلی (همین نماد)

        if self.open_risk_pct + self.config.risk_per_trade_pct > self.config.max_portfolio_risk_pct:
            return None  # نقض سقف ریسک محلی (فقط همین RiskManager/نماد)

        stop_distance = self.config.atr_stop_multiplier * atr_value
        target_distance = self.config.atr_target_multiplier * atr_value

        if side == "long":
            stop_loss = entry_price - stop_distance
            take_profit = entry_price + target_distance
        else:
            stop_loss = entry_price + stop_distance
            take_profit = entry_price - target_distance

        # --- اصلاح Critical #2: «ریسک ۱٪» قبلاً فقط فاصله تا استاپ رو حساب
        # می‌کرد؛ کارمزد ورود+خروج و اسلیپیج تخمینی جدا (بعداً در TradingEngine)
        # اضافه می‌شدن، یعنی زیان واقعی در صورت خوردن استاپ همیشه از risk_amount
        # اسمی بیشتر بود. الان stop_distance با هزینه‌های تخمینی all-in تعدیل
        # می‌شه تا risk_amount واقعاً سقف زیان مورد انتظار باشه.
        fee_rate = self.config.fee_pct / 100
        slip_rate = self.config.slippage_pct / 100
        cost_per_unit = entry_price * (fee_rate + slip_rate) * 2  # ورود + خروج، هر کدوم fee+slippage
        effective_stop_distance = stop_distance + cost_per_unit

        risk_amount = self.config.account_balance * (self.config.risk_per_trade_pct / 100)
        risk_based_size = risk_amount / effective_stop_distance  # تعداد واحد (سهم/کوین/لات)

        # --- اصلاح Critical #1: سقف نقدینگی/لوریج. بدون این سقف، وقتی
        # stop_distance (بر اساس ATR) نسبت به قیمت خیلی کوچیک باشه، risk_based_size
        # می‌تونست به ارزش اسمی چند برابر کل موجودی حساب برسه - چیزی که در
        # حساب spot اصلاً قابل خرید نیست و در حساب مارجین یعنی لوریج پنهان.
        max_notional = self.config.account_balance * self.config.max_leverage * \
            (self.config.max_position_notional_pct / 100)
        # Spot accounts cannot spend the full cash balance on notional because
        # the entry fee is also payable. Prevent 100% notional + fee overdraw.
        if self.config.max_leverage <= 1.0:
            fee_rate = self.config.fee_pct / 100
            max_notional = max_notional / (1.0 + fee_rate)
        cash_based_size = max_notional / entry_price

        position_size = min(risk_based_size, cash_based_size) * safety_scale
        capped_by_cash = position_size < risk_based_size

        # --- اصلاح Critical (بررسی خارجی #13): سقف نقدینگی/اهرم بالا فقط
        # می‌پرسه «آیا پول/ریسک کافی برای این حجم هست؟»، نه «آیا این حجم واقعاً
        # در بازار قابل‌اجراست؟». اگه عمق بازار واقعی (از order book) کمتر از
        # حجم محاسبه‌شده باشه، حجم رو به همون عمق موجود محدود می‌کنیم.
        capped_by_liquidity = False
        if available_market_depth is not None and available_market_depth < position_size:
            position_size = max(0.0, available_market_depth)
            capped_by_liquidity = True

        if position_size <= 0:
            return None

        position_size = round(position_size, 6)
        actual_risk_amount = position_size * effective_stop_distance
        entry_fee = entry_price * position_size * fee_rate

        # --- ⚠️ اصلاح Critical (بررسی خارجی دور سوم #1 و #3 - Shared Cash
        # واقعاً مشترک نیست + TOCTOU race بین چک و ثبت): قبلاً اینجا فقط
        # self.portfolio.can_open() (چک ریسک، بدون نقدینگی) در *ابتدای* تابع
        # صدا زده می‌شد و ثبت واقعی (هم ریسک هم نقدینگی) جای دیگری (بعداً، در
        # register_open()) اتفاق می‌افتاد - یعنی بین این چک و آن ثبت، نقدینگی
        # اصلاً رزرو نمی‌شد؛ یک نماد دیگر می‌توانست هم‌زمان از همون نقدینگی
        # کامل استفاده کند. الان درست همین‌جا (بعد از این‌که position_size
        # نهایی و entry_fee/reserved_cash_amount واقعی مشخص شدند) به‌صورت
        # اتمیک هم ریسک هم نقدینگی لازم رزرو می‌شود - اگر رد شود (چه به‌خاطر
        # سقف ریسک پورتفولیو، چه چون نقدینگی آزاد کافی نیست)، کل معامله رد
        # می‌شود، دقیقاً مثل قبل از نظر رفتار بیرونی (return None) ولی الان
        # واقعاً نقدینگی مشترک را هم چک/رزرو می‌کند.
        reserved_cash_amount = entry_price * position_size + entry_fee
        reserved_risk_pct = self.config.risk_per_trade_pct
        if self.portfolio is not None:
            allowed, reason = self.portfolio.reserve_position(
                self.symbol, reserved_risk_pct, reserved_cash_amount,
            )
            if not allowed:
                return None  # نقض سقف ریسک یا نقدینگی *کل پورتفولیو* - reason در دسترس caller نیست عمداً برای سادگی امضا؛ از portfolio.reserve_position مستقیم استفاده کن اگه دلیل رد لازم داری

        return {
            "entry_price": entry_price,
            "stop_loss": round(stop_loss, 6),
            "take_profit": round(take_profit, 6),
            "position_size": position_size,
            "risk_amount": round(actual_risk_amount, 2),
            "risk_reward_ratio": round(target_distance / stop_distance, 2),
            "capped_by_cash_or_leverage": capped_by_cash,
            "capped_by_liquidity": capped_by_liquidity,
            "entry_fee": entry_fee,
            # ⚠️ این دو مقدار (برای اصلاح Shared-Cash) دقیقاً همانی است که در
            # portfolio.reserve_position بالا رزرو شد (وقتی portfolio تنظیم
            # باشد) - trading_engine._close_position باید *دقیقاً همین* مقدار
            # را به portfolio.release_position بدهد تا reserved_cash درست صفر
            # شود، نه یک مقدار جدید محاسبه‌شده که ممکن است کمی فرق کند.
            "reserved_cash_amount": reserved_cash_amount,
            "reserved_risk_pct": reserved_risk_pct,
            "safety_scale": round(safety_scale, 6),
            "data_quality": round(dq, 6),
            "event_risk_level": level,
            "confidence_pct": None if confidence_pct is None else float(confidence_pct),
        }

    def register_open(self):
        """
        شمارنده‌های *محلی* این RiskManager (برای همین یک نماد) را به‌روز
        می‌کند. ⚠️ توجه: وقتی self.portfolio تنظیم شده باشد، رزرو واقعی ریسک/
        نقدینگی روی portfolio از قبل *داخل* calc_position() (از طریق
        portfolio.reserve_position، اتمیک همراه با چک) انجام شده - اینجا
        دیگر portfolio را دوباره صدا نمی‌زنیم (قبلاً این‌جا register_open را
        هم صدا می‌زدیم که چون can_open/register_open از هم جدا بودند مشکلی
        ایجاد نمی‌کرد، ولی با API اتمیک جدید، صدا زدن دوباره یعنی دوبار شمردن).
        """
        self.open_positions += 1
        self.open_risk_pct += self.config.risk_per_trade_pct

    def register_close(self):
        """
        شمارنده‌های *محلی* را به‌روز می‌کند. ⚠️ آزادسازی نقدینگی/ریسک رزروشده
        در portfolio مشترک دیگر اینجا انجام نمی‌شود - trading_engine.
        TradingEngine._close_position مستقیماً portfolio.release_position را
        با مقدار دقیق رزروشده (position["reserved_cash_amount"]) و pnl واقعی
        صدا می‌زند (چون این متد به آن دو مقدار دسترسی ندارد).
        """
        self.open_positions = max(0, self.open_positions - 1)
        self.open_risk_pct = max(0.0, self.open_risk_pct - self.config.risk_per_trade_pct)
