"""
strategy.py
موتور استراتژی: قوانین ورود/خروج را از روی اندیکاتورها می‌سازد.
هر استراتژی یک تابع generate_signals دارد که ستون 'signal' را به DataFrame
اضافه می‌کند: 1 = خرید/لانگ، -1 = فروش/کلوز، 0 = بدون اقدام.

این کلاس فقط یک نمونه است، نه یک "سیستم تضمینی سود". هر استراتژی باید
قبل از استفاده واقعی با backtester.py روی داده تاریخی آزمایش شود.
"""

import pandas as pd
from indicators import sma, ema, rsi, macd, atr


class BaseStrategy:
    name = "base"

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        raise NotImplementedError


class TrendFollowRSIStrategy(BaseStrategy):
    """
    استراتژی روند + فیلتر RSI:
    - ورود لانگ وقتی EMA سریع از EMA کند عبور کند (کراس صعودی) و RSI بین 40 تا 70 باشد
      (یعنی نه اشباع خرید، نه روند ضعیف)
    - خروج وقتی EMA سریع زیر EMA کند برود یا RSI بالای 80 برود (اشباع خرید شدید)
    """

    name = "trend_follow_rsi"

    def __init__(self, fast_period=20, slow_period=50, rsi_period=14,
                 rsi_low=40, rsi_high=70, rsi_exit=80):
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.rsi_period = rsi_period
        self.rsi_low = rsi_low
        self.rsi_high = rsi_high
        self.rsi_exit = rsi_exit

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["ema_fast"] = ema(df["close"], self.fast_period)
        df["ema_slow"] = ema(df["close"], self.slow_period)
        df["rsi"] = rsi(df["close"], self.rsi_period)

        cross_up = (df["ema_fast"] > df["ema_slow"]) & (df["ema_fast"].shift(1) <= df["ema_slow"].shift(1))
        cross_down = (df["ema_fast"] < df["ema_slow"]) & (df["ema_fast"].shift(1) >= df["ema_slow"].shift(1))
        rsi_ok = df["rsi"].between(self.rsi_low, self.rsi_high)
        rsi_overbought = df["rsi"] > self.rsi_exit

        df["signal"] = 0
        df.loc[cross_up & rsi_ok, "signal"] = 1
        df.loc[cross_down | rsi_overbought, "signal"] = -1
        return df


class MeanReversionBollingerStrategy(BaseStrategy):
    """
    استراتژی بازگشت به میانگین با باندهای بولینگر:
    - ورود لانگ وقتی قیمت به باند پایین برخورد کند و RSI زیر 35 باشد (اشباع فروش)
    - خروج وقتی قیمت به باند میانی یا بالا برسد
    """

    name = "mean_reversion_bb"

    def __init__(self, bb_period=20, bb_std=2.0, rsi_period=14, rsi_oversold=35):
        self.bb_period = bb_period
        self.bb_std = bb_std
        self.rsi_period = rsi_period
        self.rsi_oversold = rsi_oversold

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        from indicators import bollinger_bands
        df = df.copy()
        upper, middle, lower = bollinger_bands(df["close"], self.bb_period, self.bb_std)
        df["bb_upper"], df["bb_middle"], df["bb_lower"] = upper, middle, lower
        df["rsi"] = rsi(df["close"], self.rsi_period)

        entry = (df["close"] <= df["bb_lower"]) & (df["rsi"] < self.rsi_oversold)
        exit_ = df["close"] >= df["bb_middle"]

        df["signal"] = 0
        df.loc[entry, "signal"] = 1
        df.loc[exit_, "signal"] = -1
        return df


class TurtleBreakoutStrategy(BaseStrategy):
    """
    سیستم Turtle Trading (نسخه ساده‌شده) - از کتاب مستند "Way of the Turtle" نوشته
    Curtis Faith، یکی از شاگردان اصلی Richard Dennis که این استراتژی را در دهه ۸۰
    روی معامله‌گران تازه‌کار آموزش داد تا ثابت کند ترید یک مهارت آموختنی است.

    - ورود: شکست قیمت به بالای بالاترین سقف N روز اخیر (Donchian Channel breakout)
    - خروج: شکست قیمت به پایین پایین‌ترین کف M روز اخیر

    هشدار صادقانه: این استراتژی روی کالاهای دهه ۸۰-۹۰ عالی جواب داد؛ در بازار امروز
    و به‌خصوص کریپتو، حتماً باید قبل از استفاده روی داده و بازار خودت بک‌تست شود.
    """

    name = "turtle_breakout"

    def __init__(self, entry_period=20, exit_period=10):
        self.entry_period = entry_period
        self.exit_period = exit_period

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["donchian_high"] = df["high"].rolling(self.entry_period).max().shift(1)
        df["donchian_low"] = df["low"].rolling(self.exit_period).min().shift(1)

        breakout_up = df["close"] > df["donchian_high"]
        breakdown = df["close"] < df["donchian_low"]

        df["signal"] = 0
        df.loc[breakout_up, "signal"] = 1
        df.loc[breakdown, "signal"] = -1
        return df


class EnsembleStrategy(BaseStrategy):
    """
    استراتژی ترکیبی: به‌جای اعتماد به یک اندیکاتور، سیگنال چند استراتژی را
    هم‌زمان می‌گیرد و فقط وقتی حداقل min_agree تا از آن‌ها هم‌جهت باشند وارد
    معامله می‌شود. هدف: کاهش سیگنال‌های کاذب (false positive) با گرفتن تأیید
    چندگانه - یک تکنیک واقعی و رایج به نام "signal confirmation" یا "voting".

    این باعث می‌شود تعداد معاملات کمتر شود اما معمولاً کیفیت‌شان بالاتر برود؛
    trade-off بین تعداد فرصت‌ها و دقت است، نه یک "جادو".
    """

    name = "ensemble_vote"

    def __init__(self, sub_strategies=None, min_agree=2):
        # پیش‌فرض: دو استراتژی روندی (trend_follow_rsi + turtle_breakout) که هر دو
        # دنبال ادامه حرکت هستن، پس منطقاً می‌تونن هم‌زمان تأیید بدن.
        # ترکیب یک استراتژی روندی با یک استراتژی بازگشتی (مثل mean_reversion) عملاً
        # هیچ‌وقت هم‌جهت نمی‌شن (چون فلسفه‌شون متضاده) و با min_agree=2 صفر معامله می‌گیری.
        self.sub_strategies = sub_strategies or [
            TrendFollowRSIStrategy(),
            TurtleBreakoutStrategy(),
        ]
        self.min_agree = min_agree

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        base = df.copy()
        votes = pd.DataFrame(index=base.index)

        for i, strat in enumerate(self.sub_strategies):
            sub_df = strat.generate_signals(df)
            votes[f"s{i}"] = sub_df["signal"].reindex(base.index).fillna(0)

        buy_votes = (votes > 0).sum(axis=1)
        sell_votes = (votes < 0).sum(axis=1)

        base["signal"] = 0
        base.loc[buy_votes >= self.min_agree, "signal"] = 1
        base.loc[sell_votes >= self.min_agree, "signal"] = -1
        return base


STRATEGIES = {
    "trend_follow_rsi": TrendFollowRSIStrategy,
    "mean_reversion_bb": MeanReversionBollingerStrategy,
    "turtle_breakout": TurtleBreakoutStrategy,
    "ensemble_vote": EnsembleStrategy,
}
