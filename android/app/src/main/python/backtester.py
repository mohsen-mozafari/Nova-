"""
backtester.py
اجرای استراتژی روی داده تاریخی و محاسبه متریک‌های واقعی عملکرد.
هیچ نتیجه بک‌تستی تضمینی برای آینده نیست (overfitting همیشه یک خطر جدی است)
اما بدون بک‌تست، اجرای پول واقعی روی یک استراتژی آزمایش‌نشده قمار محض است.

⚠️ اصلاحات (بعد از سه دور بررسی فنی مستقل):
۱. کارمزد (fee) و اسلیپیج (slippage) واقعی روی هر ورود/خروج اعمال می‌شه.
۲. تفکیک کندل سیگنال از کندل اجرا: سیگنال رو کندل i تولید می‌شه، اجرا رو
   قیمت باز-شدن کندل i+1 انجام می‌شه - نه رو close همون کندل سیگنال.
۳. پوزیشن شورت: پیش‌فرض غیرفعاله (allow_short=False) چون بازارهای هدف این
   پروژه (نوبیتکس اسپات، صندوق‌های بورس ایران از طریق ایزی‌تریدر) اصلاً امکان
   فروش استقراضی خرد رو نمی‌دن - پس پیاده‌سازیش برای این بازارها کاربردی
   نداشت. ولی برای آماده بودن برای فیوچرز/بازارهای دیگه در آینده، منطقش کامل
   پیاده‌سازی شده؛ فقط با allow_short=True فعال می‌شه.
۴. برخورد هم‌زمان حد ضرر و حد سود تو یه کندل: وقتی high و low یه کندل هم به
   حد ضرر هم به حد سود می‌رسن، بازار واقعی مشخص می‌کنه کدوم اول اتفاق افتاده،
   ولی بک‌تستر (چون فقط OHLC داره، نه دیتای تیک‌به‌تیک) نمی‌تونه بفهمه. قانون
   محافظه‌کارانه و صریح: حد ضرر اول در نظر گرفته می‌شه (فرض بدترین حالت) -
   این با conservative_stop_priority=False قابل تغییره اگه خواستی مقایسه کنی.
۵. کارمزد ورود قبلاً دوبار کسر می‌شد (هم مستقیم از balance موقع باز شدن پوزیشن،
   هم دوباره داخل محاسبه pnl موقع بسته شدن) - اصلاح شد: کارمزد ورود فقط یک‌بار
   داخل pnl نهایی لحاظ می‌شه؛ balance فقط موقع بسته‌شدن پوزیشن (یا در انتهای
   دیتاست) تغییر می‌کنه، نه در لحظه باز شدن.
۶. پوزیشن باز مانده در انتهای دیتاست قبلاً کاملاً نادیده گرفته می‌شد (نه در
   trades ثبت می‌شد، نه در equity/balance نهایی حساب می‌شد) - الان با
   reason='end_of_data' روی close آخرین کندل بسته و ثبت می‌شه.
۷. منطق هر کندل (باز/بستن پوزیشن، چک استاپ/تارگت) به trading_engine.py منتقل
   شد تا بک‌تستر و پیپر تریدر واقعاً از یک منبع مشترک استفاده کنن، نه دو تا
   پیاده‌سازی جدا که ممکنه با هم جفت‌وجور نباشن.
۸. Equity واقعی (نه فقط balance نقدی): تا قبل از این، equity_curve فقط
   balance (پول نقد) را ثبت می‌کرد که در طول باز بودن یک پوزیشن اصلاً تغییر
   نمی‌کند - یعنی اگر پوزیشن باز ۱۰٪ سود یا ضرر می‌کرد، equity_curve همچنان
   عدد لحظه ورود را نشان می‌داد. این یعنی Max Drawdown واقعی (که ممکن است
   *در طول* یک پوزیشن باز اتفاق بیفتد، نه فقط لحظه بسته‌شدنش) دست‌کم گرفته
   می‌شد. الان هر کندل: equity = balance نقدی + سود/زیان شناسایی‌نشده پوزیشن
   باز (به قیمت close همان کندل) - و max_drawdown_pct روی همین equity واقعی
   محاسبه می‌شود، نه balance.

ATR لحظه ورود: عمداً از ATR کندل سیگنال (نه کندل اجرا) استفاده می‌شه، چون تا
لحظه دیدن سیگنال، ATR کندل اجرا هنوز معلوم نیست (تو آینده‌ست) - استفاده ازش
یه نوع lookahead bias کوچیک بود.
"""

import pandas as pd
from indicators import atr
from risk_manager import RiskConfig
from trading_engine import TradingEngine
from cost_model import apply_base_cost_to_risk_config


class Backtester:
    def __init__(self, df: pd.DataFrame, strategy, risk_config: RiskConfig, atr_period: int = 14,
                 allow_short: bool = False, conservative_stop_priority: bool = True, as_of=None, symbol: str | None = None):
        self.raw_df = df
        self.strategy = strategy
        self.symbol = symbol
        self.risk_config = apply_base_cost_to_risk_config(risk_config, symbol) if symbol else risk_config
        self.atr_period = atr_period
        self.allow_short = allow_short
        self.conservative_stop_priority = conservative_stop_priority
        self.as_of = pd.to_datetime(as_of, utc=True, errors="coerce") if as_of is not None else None
        self.engine = None
        self.equity_curve = []

    @property
    def trades(self):
        return self.engine.state.trades if self.engine else []

    @property
    def total_fees_paid(self):
        return self.engine.state.total_fees_paid if self.engine else 0.0

    def run(self):
        df = self.strategy.generate_signals(self.raw_df.copy())
        df["atr"] = atr(df, self.atr_period)
        df = df.dropna(subset=["atr", "signal"]).reset_index(drop=True)

        # Never backtest an incomplete last bar. This is especially important
        # when the dataframe came directly from a live exchange/market-data API.
        if len(df) >= 2 and "date" in df.columns:
            dates = pd.to_datetime(df["date"], utc=True, errors="coerce")
            diffs = dates.diff().dropna()
            if not diffs.empty:
                interval = diffs.median()
                if pd.notna(interval) and pd.notna(dates.iloc[-1]):
                    now = self.as_of if self.as_of is not None and pd.notna(self.as_of) else pd.Timestamp.now(tz="UTC")
                    if dates.iloc[-1] + interval > now:
                        df = df.iloc[:-1].reset_index(drop=True)

        self.engine = TradingEngine(
            self.risk_config, allow_short=self.allow_short,
            conservative_stop_priority=self.conservative_stop_priority,
        )
        self.equity_curve = []

        for i, row in df.iterrows():
            date = row.get("date", i)
            self.engine.process_candle(
                open_price=row["open"], high=row["high"], low=row["low"], close=row["close"],
                date=date, signal=row["signal"], atr_value=row["atr"],
            )
            equity = self.engine.net_liquidation_equity(row["close"])
            self.equity_curve.append({"time": date, "balance": self.engine.state.balance, "equity": equity})

        # پوزیشن باز مانده در انتهای دیتاست: قبلاً اینجا نادیده گرفته می‌شد.
        # روی close آخرین کندل (نه یه قیمت فرضی) بسته و ثبت می‌شه تا هم balance
        # نهایی درست باشه، هم متریک‌ها (win_rate, profit_factor, ...) این معامله رو ببینن.
        if self.engine.state.position is not None and len(df) > 0:
            last_row = df.iloc[-1]
            self.engine.close_open_position_at(
                last_row["close"], last_row.get("date", len(df) - 1), reason="end_of_data"
            )
            if self.equity_curve:
                # بعد از بسته‌شدن، unrealized pnl صفر شده و balance == equity
                self.equity_curve[-1]["balance"] = self.engine.state.balance
                self.equity_curve[-1]["equity"] = self.engine.state.balance

        return self._metrics(self.risk_config.account_balance, self.engine.state.balance)

    def _metrics(self, start_balance, end_balance):
        trades_df = pd.DataFrame(self.trades)
        equity_df = pd.DataFrame(self.equity_curve)

        if trades_df.empty:
            return {
                "total_trades": 0, "win_rate_pct": 0, "net_profit": 0,
                "net_profit_pct": 0, "profit_factor": 0, "max_drawdown_pct": 0,
                "total_fees_paid": round(self.total_fees_paid, 2),
                "note": "هیچ معامله‌ای در این بازه اجرا نشد",
            }

        reason_series = trades_df.get("reason", pd.Series(index=trades_df.index, dtype=str))
        censored_mask = reason_series.eq("end_of_data")
        realized = trades_df.loc[~censored_mask].copy()
        wins = realized[realized["pnl"] > 0]
        losses = realized[realized["pnl"] <= 0]
        gross_profit = wins["pnl"].sum()
        gross_loss = -losses["pnl"].sum()

        # Drawdown روی equity واقعی (balance نقدی + سود/زیان شناسایی‌نشده پوزیشن باز)
        # محاسبه می‌شه، نه روی balance تنها - وگرنه افت سرمایه *در طول* یک پوزیشن
        # باز (که هنوز بسته نشده) دیده نمی‌شه و max drawdown کمتر از واقعی گزارش می‌شه.
        equity_df["peak"] = equity_df["equity"].cummax()
        equity_df["drawdown_pct"] = (equity_df["equity"] - equity_df["peak"]) / equity_df["peak"] * 100
        max_dd = equity_df["drawdown_pct"].min()

        censored = int(censored_mask.sum())
        return {
            "total_trades": len(trades_df),
            "realized_trades": len(realized),
            "censored_end_of_data_trades": censored,
            "realized_win_rate_pct": round(len(wins) / len(realized) * 100, 2) if len(realized) else None,
            "win_rate_pct": round(len(wins) / len(realized) * 100, 2) if len(realized) else None,
            "net_profit": round(end_balance - start_balance, 2),
            "net_profit_pct": round((end_balance - start_balance) / start_balance * 100, 2),
            "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else float("inf"),
            "avg_win": round(wins["pnl"].mean(), 2) if not wins.empty else 0,
            "avg_loss": round(losses["pnl"].mean(), 2) if not losses.empty else 0,
            "censored_end_of_data_net_pnl": round(float(trades_df.loc[censored_mask, "pnl"].sum()), 2) if censored else 0.0,
            "realized_net_profit": round(float(realized["pnl"].sum()), 2) if not realized.empty else 0.0,
            "max_drawdown_pct": round(max_dd, 2),
            "max_drawdown_pct_net_liquidation": round(max_dd, 2),
            "total_fees_paid": round(self.total_fees_paid, 2),
            "final_balance": round(end_balance, 2),
            "censoring_note": "end_of_data معاملات برای equity نهایی بسته شده‌اند و جداگانه گزارش می‌شوند چون ادامه آینده دیتاست دیده نشده است.",
        }
