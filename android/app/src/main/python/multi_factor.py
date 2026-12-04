"""
multi_factor.py

موتور تحلیل عمیق و چندعاملی برای یک نماد مشخص (نه کل بازار). به‌جای یک عدد
جادویی «بخر/بفروش»، هر عامل را جدا محاسبه و وزن‌دهی می‌کند و نتیجه نهایی را
با شفافیت کامل (کدام عامل چی گفت) نشان می‌دهد - چون یه پیشنهاد بدون دلیل
شفاف دقیقاً همون چیزیه که سیگنال‌فروش‌ها می‌فروشن.

عوامل برای طلا/نقره (عیار، نقرین):
  1. تکنیکال خودِ صندوق (روند، RSI, ...)
  2. مومنتوم قیمت جهانی فلز (آیا طلا/نقره جهانی داره صعود/نزول می‌کنه)
  3. قدرت/ضعف دلار جهانی (DXY) - طلا معمولاً رابطه معکوس با دلار داره
  4. عامل ریالی/تورمی - آیا صندوق سریع‌تر یا کندتر از فلز جهانی حرکت کرده
     (این می‌تونه نشونه انتظار بازار از افت/رشد ارزش ریال باشه)
  5. اخبار (بانک‌های مرکزی، تصمیمات نرخ بهره فدرال رزرو که مستقیم رو طلا اثر داره)

عوامل برای کریپتو (BTC، ETH):
  1. تکنیکال خودِ نماد
  2. مومنتوم نسبت به کل بازار کریپتو (اگه فقط دیتای خودش رو داری، این رو می‌تونی نادیده بگیری)
  3. اخبار و رأی احساسات CryptoPanic

⚠️ هشدار مهم: خروجی این ماژول «توصیه قطعی خرید/فروش» نیست، یک "تجمیع شفاف چند
سیگنال" است. هر بخش از تحلیل، سهم خودش و دلیلش را نشان می‌دهد تا تو تصمیم نهایی
را با چشم باز بگیری - نه چون یک عدد گفت، بلکه چون فهمیدی چرا آن عدد به آنجا رسید.
هیچ‌کدام از این عوامل قطعیت ندارد.
"""

import math
import pandas as pd
import numpy as np
from dataclasses import dataclass, field

from indicators import rsi, ema, atr
from strategy import STRATEGIES
from regime_engine import detect_regime


@dataclass
class FactorResult:
    name: str
    score: float          # بین -1 (کاملاً نزولی) تا +1 (کاملاً صعودی)
    weight: float
    detail: str            # توضیح انسانی چرا این امتیاز داده شد
    metadata: dict = field(default_factory=dict)


@dataclass
class AnalysisReport:
    symbol: str
    factors: list = field(default_factory=list)
    final_score: float = 0.0
    recommendation: str = ""
    time_horizon: str = ""
    probability_up: float | None = None
    data_quality: float = 1.0
    regime: str = "unknown"
    metadata: dict = field(default_factory=dict)

    def add(self, factor: FactorResult):
        self.factors.append(factor)

    def finalize(self):
        # A decision may only use learned weights when the learning context is
        # fully known *before* weighting.  Missing context is fail-closed and
        # never silently treated as a valid exact-context lookup.
        self.metadata.setdefault("learning_context", {
            "symbol": self.symbol,
            "horizon_days": self.metadata.get("horizon_days"),
            "horizon": self.time_horizon,
            "regime": self.regime,
        })
        learning_context = dict(self.metadata.get("learning_context") or {})
        required_context = (learning_context.get("horizon_days") is not None and
                            str(learning_context.get("regime") or "unknown").lower() not in {"", "unknown", "none"})
        self.metadata["learning_context_ready"] = bool(required_context)

        # Freeze the raw evidence BEFORE applying learned directions/weights.
        # This prevents the learner from training on its own previously transformed
        # outputs and creating a self-confirming feedback loop.
        raw_factors = {
            f.name: {"score": float(f.score), "weight": float(f.weight)}
            for f in self.factors
        }
        self.metadata.setdefault("raw_factors", raw_factors)
        horizon_days = learning_context.get("horizon_days")
        learned = None
        if required_context:
            try:
                from trade_journal import load_learned_weights
                learned = load_learned_weights(
                    symbol=self.symbol,
                    horizon_days=int(horizon_days),
                    regime=learning_context.get("regime"),
                    strict_context=True,
                )
            except Exception as exc:
                self.metadata["learning_load_error"] = str(exc)[:300]
        else:
            self.metadata["learning_skipped_reason"] = "incomplete_context"

        self.metadata["learning_applied"] = bool(learned)
        if isinstance(learned, dict) and "_learning_selection" in learned:
            self.metadata["learning_selection"] = learned.get("_learning_selection")
        else:
            self.metadata["learning_selection"] = "exact_or_legacy" if learned else "none"

        if learned:
            for f in self.factors:
                entry = learned.get(f.name)
                if entry is None:
                    continue
                if isinstance(entry, dict):
                    f.weight = entry.get("weight", f.weight)
                    if entry.get("direction", 1) < 0:
                        f.score = -f.score
                        f.detail = f.detail + " [جهت این عامل طبق یادگیری مستقل قبلی معکوس شد]"
                else:
                    f.weight = entry

        total_weight = sum(f.weight for f in self.factors)
        if total_weight == 0:
            self.final_score = 0.0
        else:
            self.final_score = sum(f.score * f.weight for f in self.factors) / total_weight

        if self.final_score > 0.4:
            self.recommendation = "تمایل به خرید (سیگنال‌های صعودی غالب‌اند)"
        elif self.final_score < -0.4:
            self.recommendation = "تمایل به فروش (سیگنال‌های نزولی غالب‌اند)"
        elif self.final_score > 0.15:
            self.recommendation = "تمایل ضعیف به خرید - قطعیت کافی نیست"
        elif self.final_score < -0.15:
            self.recommendation = "تمایل ضعیف به فروش - قطعیت کافی نیست"
        else:
            self.recommendation = "خنثی / نگه‌داشتن - سیگنال‌ها با هم در تضادند یا ضعیف‌اند"

        self.time_horizon = _estimate_time_horizon(self.factors)
        # IMPORTANT: final_score is an evidence score, not a probability.
        # Probability is attached only by probability_scorer.fit_live_calibrated().
        self.probability_up = None
        qualities=[float(getattr(f,"metadata",{}).get("quality",1.0)) for f in self.factors if f.weight>0]
        self.data_quality=float(np.clip(np.mean(qualities) if qualities else 0.0,0,1))
        risk_factor = next((f for f in self.factors if f.name == "زمینهٔ نوسان و افت قیمت"), None)
        if risk_factor is not None:
            self.metadata["risk_context"] = dict(getattr(risk_factor, "metadata", {}) or {})
        self.metadata["factor_engine_version"] = "2.1"
        return self

    def print_report(self):
        print(f"\n{'='*60}\nگزارش تحلیل چندعاملی: {self.symbol}\n{'='*60}")
        for f in self.factors:
            bar_len = int(abs(f.score) * 10)
            bar = ("+" if f.score >= 0 else "-") * bar_len
            print(f"[{f.name:20s}] امتیاز: {f.score:+.2f} (وزن {f.weight:.1f}) {bar}")
            print(f"    دلیل: {f.detail}")
        print(f"\nامتیاز نهایی وزن‌دار: {self.final_score:+.3f}")
        print(f"نتیجه: {self.recommendation}")
        print(f"افق زمانی این تحلیل: {self.time_horizon}")
        print(
            "\n⚠️ این یک توصیه قطعی نیست. قبل از تصمیم، حتماً خودت دلایل بالا را "
            "بررسی کن و به شرایط خاص خودت (افق زمانی، تحمل ریسک) فکر کن."
        )


# نگاشت اینکه هر عامل معمولاً چه افق زمانی‌ای رو منعکس می‌کنه - این یه دسته‌بندی
# تقریبیه، نه علمی دقیق: سیگنال‌های تکنیکال/اخبار سریع اثر می‌ذارن و سریع هم
# محو می‌شن (روزها)؛ مومنتوم قیمت معمولاً چند روز تا چند هفته معتبره؛ عوامل
# ساختاری/کلان (افت ریال، قدرت نسبی صندوق، سیاست بانک مرکزی) کندتر جواب می‌دن
# ولی وقتی جواب بدن پایدارترن (چند هفته تا چند ماه).
_HORIZON_MAP = {
    "تکنیکال خودِ نماد": "کوتاه‌مدت",
    "مومنتوم کوتاه‌مدت (۵ کندل)": "کوتاه‌مدت",
    "اخبار/احساسات بازار": "کوتاه‌مدت",
    "فشار عمق بازار": "کوتاه‌مدت",
    "جریان معاملات اخیر": "کوتاه‌مدت",
    "مومنتوم فلز جهانی": "میان‌مدت",
    "مومنتوم قیمت خودِ نماد": "میان‌مدت",
    "قدرت دلار (DXY)": "میان‌مدت",
    "افت ارزش ریال (تتر)": "بلندمدت",
    "قدرت نسبی صندوق/فلز جهانی": "بلندمدت",
}
_HORIZON_LABELS = {
    "کوتاه‌مدت": "کوتاه‌مدت (امروز تا چند روز آینده)",
    "میان‌مدت": "میان‌مدت (این هفته تا چند هفته آینده)",
    "بلندمدت": "بلندمدت (چند هفته تا چند ماه آینده)",
}


def _estimate_time_horizon(factors: list) -> str:
    """افق زمانی غالب رو بر اساس اینکه کدوم دسته عامل بیشترین سهم رو تو امتیاز نهایی داشته تخمین می‌زنه"""
    contribution = {"کوتاه‌مدت": 0.0, "میان‌مدت": 0.0, "بلندمدت": 0.0}
    for f in factors:
        bucket = _HORIZON_MAP.get(f.name, "میان‌مدت")
        contribution[bucket] += abs(f.score) * f.weight

    if all(v == 0 for v in contribution.values()):
        return _HORIZON_LABELS["میان‌مدت"]

    dominant = max(contribution, key=contribution.get)
    return _HORIZON_LABELS[dominant]


def technical_factor(df: pd.DataFrame, strategy_name: str = "trend_follow_rsi") -> FactorResult:
    """سیگنال تکنیکال خودِ نماد از استراتژی موجود + وضعیت RSI برای توضیح خوانا"""
    strat = STRATEGIES[strategy_name]()
    signals = strat.generate_signals(df)
    last_signal = signals["signal"].iloc[-1] if not signals.empty else 0
    last_rsi = rsi(df["close"], 14).iloc[-1]

    score = float(last_signal)  # از قبل بین -1، 0، +1 است
    detail = f"سیگنال استراتژی {strategy_name}: {last_signal:+.0f} | RSI فعلی: {last_rsi:.1f}"
    return FactorResult("تکنیکال خودِ نماد", score, weight=2.0, detail=detail)


def momentum_factor(df: pd.DataFrame, lookback: int = 20, label: str = "مومنتوم قیمت") -> FactorResult:
    """مومنتوم N کندل اخیر؛ تاریخچهٔ ناکافی نباید به‌صورت سیگنال خنثی شمرده شود."""
    if df is None or "close" not in getattr(df, "columns", []):
        return FactorResult(
            label, 0.0, weight=0.0, detail="سری قیمت برای محاسبهٔ مومنتوم در دسترس نیست",
            metadata={"quality": 0.0, "status": "unavailable", "lookback": int(lookback)},
        )

    close = pd.to_numeric(df["close"], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    close = close[close > 0]
    required_samples = max(1, int(lookback)) + 1
    if len(close) < required_samples:
        available_samples = int(len(close))
        return FactorResult(
            label, 0.0, weight=0.0,
            detail=f"برای مومنتوم {lookback} کندلی، {required_samples} مشاهده لازم است؛ {available_samples} مشاهده معتبر موجود است",
            metadata={
                "quality": 0.0, "status": "insufficient_data",
                "lookback": int(lookback), "available_samples": available_samples,
                "required_samples": required_samples,
            },
        )

    lookback = max(1, int(lookback))
    change_pct = (float(close.iloc[-1]) / float(close.iloc[-lookback - 1]) - 1.0) * 100.0
    score = float(np.clip(change_pct / 10.0, -1.0, 1.0))
    detail = f"تغییر {lookback} کندل اخیر: {change_pct:+.2f}%"
    return FactorResult(
        label, score, weight=1.5, detail=detail,
        metadata={"quality": 1.0, "lookback": lookback, "sample_size": int(len(close))},
    )



def leading_momentum_factor(
    df: pd.DataFrame,
    fast_span: int = 8,
    slow_span: int = 21,
    signal_span: int = 5,
    lookback: int = 4,
) -> FactorResult:
    """Estimate early momentum change from MACD histogram acceleration and RSI slope.

    It deliberately does not follow the latest candle sign. Late, overextended moves
    are attenuated so a mature rally is not mistaken for an early entry opportunity.
    This is a directional feature, not a calibrated forecast probability.
    """
    label = "شتاب پیش‌نگر مومنتوم"
    try:
        if df is None or "close" not in getattr(df, "columns", []):
            raise ValueError("close column is unavailable")
        close = pd.to_numeric(df["close"], errors="coerce").replace([np.inf, -np.inf], np.nan)
        high = pd.to_numeric(df["high"], errors="coerce") if "high" in df.columns else close
        low = pd.to_numeric(df["low"], errors="coerce") if "low" in df.columns else close
        bars = pd.DataFrame({"close": close, "high": high, "low": low}).replace(
            [np.inf, -np.inf], np.nan
        ).dropna()
        bars = bars[(bars["close"] > 0) & (bars["high"] >= bars["low"])]
        if len(bars) < max(slow_span + 8, lookback + 20):
            return FactorResult(
                label, 0.0, 0.0, "برای محاسبهٔ شتاب پیش‌نگر تاریخچهٔ کافی نیست",
                {"quality": 0.0, "status": "insufficient_data", "predictive_signal": True},
            )

        prices = bars["close"]
        fast = prices.ewm(span=fast_span, adjust=False).mean()
        slow = prices.ewm(span=slow_span, adjust=False).mean()
        macd = fast - slow
        macd_signal = macd.ewm(span=signal_span, adjust=False).mean()
        histogram = macd - macd_signal
        previous_close = prices.shift(1)
        true_range = pd.concat(
            [
                bars["high"] - bars["low"],
                (bars["high"] - previous_close).abs(),
                (bars["low"] - previous_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr_series = true_range.rolling(14, min_periods=10).mean()
        atr_value = float(atr_series.iloc[-1])
        if not math.isfinite(atr_value) or atr_value <= 0:
            return FactorResult(
                label, 0.0, 0.0, "دامنهٔ واقعی برای نرمال‌سازی شتاب معتبر نیست",
                {"quality": 0.0, "status": "invalid_atr", "predictive_signal": True},
            )

        delta = prices.diff()
        gains = delta.clip(lower=0).ewm(alpha=1.0 / 14.0, adjust=False).mean()
        losses = -delta.clip(upper=0).ewm(alpha=1.0 / 14.0, adjust=False).mean()
        avg_gain = float(gains.iloc[-1])
        avg_loss = float(losses.iloc[-1])
        rsi_now = 100.0 if avg_loss <= 1e-12 and avg_gain > 0 else (
            50.0 if avg_loss <= 1e-12 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
        )
        rsi_series = 100.0 - 100.0 / (1.0 + gains / losses.replace(0, np.nan))
        rsi_series = rsi_series.replace([np.inf, -np.inf], np.nan).fillna(50.0)
        step = max(2, int(lookback))
        hist_acceleration = float(histogram.iloc[-1] - histogram.iloc[-step - 1]) / (atr_value * step)
        histogram_level = float(histogram.iloc[-1]) / atr_value
        rsi_slope = (float(rsi_series.iloc[-1]) - float(rsi_series.iloc[-step - 1])) / step
        last_close = float(prices.iloc[-1])
        price_extension_atr = (last_close - float(fast.iloc[-1])) / atr_value
        last_return_pct = (
            (last_close / float(prices.iloc[-2]) - 1.0) * 100.0
            if float(prices.iloc[-2]) > 0 else 0.0
        )

        raw_score = (
            0.55 * math.tanh(hist_acceleration * 8.0)
            + 0.25 * math.tanh(rsi_slope / 2.0)
            + 0.20 * math.tanh(histogram_level * 1.5)
        )
        overextended_up = price_extension_atr >= 1.8 or rsi_now >= 75.0
        overextended_down = price_extension_atr <= -1.8 or rsi_now <= 25.0
        overextended = (raw_score > 0 and overextended_up) or (raw_score < 0 and overextended_down)
        score = raw_score * 0.12 if overextended else raw_score
        score = float(np.clip(score, -1.0, 1.0))
        direction = "upturn" if score >= 0.08 else "downturn" if score <= -0.08 else "neutral"
        detail = (
            f"شتاب MACD={hist_acceleration:+.3f} ATR · شیب RSI={rsi_slope:+.2f} · "
            f"فاصله از EMA{fast_span}={price_extension_atr:+.2f} ATR · "
            f"بازده کندل آخر={last_return_pct:+.3f}% · وضعیت={direction}"
        )
        if overextended:
            detail += " · حرکت بیش‌ازحد کشیده؛ امتیاز پیش‌نگر تعدیل شد"
        return FactorResult(
            label, score, 0.90, detail,
            {
                "quality": 1.0, "predictive_signal": True,
                "predictive_horizon_bars": 1,
                "histogram_acceleration_atr": round(hist_acceleration, 6),
                "histogram_level_atr": round(histogram_level, 6),
                "rsi_14": round(rsi_now, 3),
                "rsi_slope_per_bar": round(rsi_slope, 6),
                "price_extension_atr": round(price_extension_atr, 6),
                "last_return_pct": round(last_return_pct, 6),
                "overextended": bool(overextended),
                "raw_score": round(raw_score, 6),
                "status": "overextended_attenuated" if overextended else direction,
            },
        )
    except Exception as exc:
        return FactorResult(
            label, 0.0, 0.0,
            f"محاسبهٔ شتاب پیش‌نگر ناموفق بود: {type(exc).__name__}",
            {"quality": 0.0, "status": "calculation_error", "predictive_signal": True},
        )



def trend_structure_factor(df: pd.DataFrame, fast_span: int = 12,
                           slow_span: int = 26, lookback: int = 20) -> FactorResult:
    """EMA structure + medium-term slope, bounded and independently auditable."""
    label = "ساختار روند و میانگین‌های نمایی"
    try:
        if df is None or "close" not in df:
            raise ValueError("close column is unavailable")
        close = pd.to_numeric(df["close"], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
        if len(close) < max(slow_span + 5, lookback + 1) or (close <= 0).any():
            return FactorResult(label, 0.0, 0.0, "برای سنجش ساختار روند دادهٔ کافی و معتبر وجود ندارد",
                                {"quality": 0.0, "status": "insufficient_data"})
        fast = close.ewm(span=fast_span, adjust=False, min_periods=fast_span).mean()
        slow = close.ewm(span=slow_span, adjust=False, min_periods=slow_span).mean()
        fast_last, slow_last = float(fast.iloc[-1]), float(slow.iloc[-1])
        spread_pct = (fast_last / slow_last - 1.0) * 100.0 if slow_last > 0 else 0.0
        slope_pct = (float(close.iloc[-1]) / float(close.iloc[-lookback]) - 1.0) * 100.0
        score = float(np.clip(0.62 * np.tanh(spread_pct / 2.0) +
                              0.38 * np.tanh(slope_pct / 6.0), -1.0, 1.0))
        alignment = "صعودی" if fast_last > slow_last else "نزولی" if fast_last < slow_last else "خنثی"
        return FactorResult(
            label, score, 0.85,
            f"EMA{fast_span}/EMA{slow_span}: {alignment} · فاصلهٔ میانگین‌ها {spread_pct:+.2f}% · بازده {lookback} کندل {slope_pct:+.2f}%",
            {"quality": 1.0, "fast_ema": fast_last, "slow_ema": slow_last,
             "spread_pct": round(spread_pct, 5), "slope_pct": round(slope_pct, 5),
             "lookback": lookback, "sample_size": int(len(close))},
        )
    except Exception as exc:
        return FactorResult(label, 0.0, 0.0, f"محاسبهٔ ساختار روند ناموفق بود: {type(exc).__name__}",
                            {"quality": 0.0, "status": "calculation_error"})


def volume_confirmation_factor(df: pd.DataFrame, lookback: int = 20) -> FactorResult:
    """Use relative volume only as confirmation; low/invalid volume is not bearish."""
    label = "تأیید حرکت با حجم معاملات"
    try:
        if df is None or not {"close", "volume"}.issubset(df.columns):
            return FactorResult(label, 0.0, 0.0, "حجم معاملات در منبع داده موجود نیست",
                                {"quality": 0.0, "status": "unavailable"})
        close = pd.to_numeric(df["close"], errors="coerce").replace([np.inf, -np.inf], np.nan)
        volume = pd.to_numeric(df["volume"], errors="coerce").replace([np.inf, -np.inf], np.nan)
        valid = pd.DataFrame({"close": close, "volume": volume}).dropna()
        valid = valid[(valid["close"] > 0) & (valid["volume"] >= 0)]
        if len(valid) < lookback + 2:
            return FactorResult(label, 0.0, 0.0, "برای مقایسهٔ حجم، تاریخچهٔ کافی وجود ندارد",
                                {"quality": 0.0, "status": "insufficient_data"})
        baseline = float(valid["volume"].iloc[-lookback-1:-1].median())
        current_volume = float(valid["volume"].iloc[-1])
        last_return_pct = (float(valid["close"].iloc[-1]) / float(valid["close"].iloc[-2]) - 1.0) * 100.0
        if baseline <= 0 or current_volume <= 0:
            return FactorResult(label, 0.0, 0.0, "حجم معتبر برای تأیید جهت حرکت در دسترس نیست",
                                {"quality": 0.0, "status": "zero_volume"})
        relative_volume = current_volume / baseline
        participation = float(np.clip((relative_volume - 0.80) / 2.20, 0.0, 1.0))
        move_strength = float(np.clip(abs(last_return_pct) / 1.25, 0.0, 1.0))
        score = float(np.sign(last_return_pct) * participation * move_strength)
        confirmation = "تأیید محدود" if participation < 0.35 else "تأیید مناسب" if participation < 0.75 else "مشارکت حجمی بالا"
        return FactorResult(
            label, score, 0.45,
            f"حجم آخرین کندل {relative_volume:.2f} برابر میانهٔ {lookback} کندل قبل است · بازده آخرین کندل {last_return_pct:+.2f}% · {confirmation}",
            {"quality": 1.0, "relative_volume": round(relative_volume, 5),
             "baseline_volume": baseline, "latest_volume": current_volume,
             "last_return_pct": round(last_return_pct, 5), "participation": round(participation, 5)},
        )
    except Exception as exc:
        return FactorResult(label, 0.0, 0.0, f"محاسبهٔ تأیید حجم ناموفق بود: {type(exc).__name__}",
                            {"quality": 0.0, "status": "calculation_error"})


def volatility_context_factor(df: pd.DataFrame, lookback: int = 20) -> FactorResult:
    """Non-directional volatility regime. Extreme expansion is exposed to the risk gate."""
    label = "زمینهٔ نوسان و افت قیمت"
    try:
        if df is None or "close" not in df:
            raise ValueError("close column is unavailable")
        close = pd.to_numeric(df["close"], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
        close = close[close > 0]
        if len(close) < lookback + 25:
            meta = {"quality": 0.0, "status": "unknown", "risk_status": "unknown"}
            return FactorResult(label, 0.0, 0.0, "تاریخچه برای سنجش رژیم نوسان کافی نیست", meta)
        returns = close.pct_change().replace([np.inf, -np.inf], np.nan)
        rolling_vol = returns.rolling(lookback, min_periods=max(10, lookback // 2)).std()
        current_vol = float(rolling_vol.iloc[-1]) if pd.notna(rolling_vol.iloc[-1]) else 0.0
        baseline_window = rolling_vol.dropna().iloc[:-lookback]
        baseline_vol = float(baseline_window.tail(100).median()) if not baseline_window.empty else 0.0
        if baseline_vol > 1e-12:
            volatility_ratio = current_vol / baseline_vol
        else:
            volatility_ratio = 1.0 if current_vol <= 1e-12 else 5.0
        tail = close.tail(60)
        drawdown_pct = float(((tail / tail.cummax()) - 1.0).min() * 100.0)
        volatility_pct = current_vol * 100.0
        risk_status = "extreme" if volatility_ratio >= 4.0 else "elevated" if volatility_ratio >= 2.0 else "normal"
        detail = (
            f"نوسان تحقق‌یافتهٔ {lookback} کندل: {volatility_pct:.2f}% · "
            f"نسبت به خط پایه: {volatility_ratio:.2f}x · افت از سقف اخیر: {drawdown_pct:.2f}% · وضعیت: {risk_status}"
        )
        meta = {"quality": 1.0, "risk_status": risk_status,
                "realized_volatility_pct": round(volatility_pct, 5),
                "baseline_volatility_pct": round(baseline_vol * 100.0, 5),
                "volatility_ratio": round(volatility_ratio, 5),
                "drawdown_60_pct": round(drawdown_pct, 5),
                "lookback": lookback, "sample_size": int(len(close))}
        return FactorResult(label, 0.0, 0.0, detail, meta)
    except Exception as exc:
        return FactorResult(label, 0.0, 0.0, f"سنجش نوسان ناموفق بود: {type(exc).__name__}",
                            {"quality": 0.0, "risk_status": "unknown", "status": "calculation_error"})

def inverse_momentum_factor(df: pd.DataFrame, lookback: int = 20, label: str = "قدرت دلار (DXY)") -> FactorResult:
    """
    برای DXY: وقتی دلار قوی می‌شه، معمولاً طلا/نقره ضعیف می‌شه (رابطه معکوس).
    پس امتیاز این عامل را برعکس مومنتوم خام حساب می‌کنیم.
    """
    base = momentum_factor(df, lookback, label)
    return FactorResult(
        label, -base.score, weight=(1.0 if base.weight > 0.0 else 0.0),
        detail=f"{base.detail} (رابطه معکوس با طلا/نقره اعمال شد)",
        metadata=dict(getattr(base, "metadata", {}) or {}),
    )


def relative_strength_factor(fund_df: pd.DataFrame, global_df: pd.DataFrame, lookback: int = 20) -> FactorResult:
    """Point-in-time-safe cross-market relative strength.

    The two series are first aligned on a common timestamp axis. If alignment
    cannot produce enough shared observations, the factor is neutral rather than
    silently falling back to independent ``iloc[-lookback:]`` windows. The latter
    can compare different calendar periods across TSE/global venues and creates a
    subtle research error.
    """
    label = "قدرت نسبی صندوق/فلز جهانی"
    if fund_df is None or global_df is None or len(fund_df) < lookback + 1 or len(global_df) < lookback + 1:
        return FactorResult(label, 0.0, weight=1.0, detail="داده کافی برای هم‌ترازی مشترک نیست", metadata={"quality": 0.0, "alignment": "insufficient_input"})

    try:
        from data_fetcher import align_time_series
        aligned = align_time_series({"fund": fund_df, "global": global_df})
        fund_aligned, global_aligned = aligned["fund"], aligned["global"]
    except Exception as exc:
        return FactorResult(label, 0.0, weight=1.0, detail=f"هم‌ترازی بازارها شکست خورد: {str(exc)[:180]}", metadata={"quality": 0.0, "alignment": "failed"})

    n = min(len(fund_aligned), len(global_aligned))
    if n < lookback + 1:
        return FactorResult(label, 0.0, weight=1.0, detail=f"پس از هم‌ترازی فقط {n} مشاهده مشترک باقی ماند", metadata={"quality": 0.0, "alignment": "insufficient_overlap", "shared_rows": n})

    fund_aligned = fund_aligned.tail(n).reset_index(drop=True)
    global_aligned = global_aligned.tail(n).reset_index(drop=True)
    fund_change = fund_aligned["close"].iloc[-1] / fund_aligned["close"].iloc[-lookback] - 1
    global_change = global_aligned["close"].iloc[-1] / global_aligned["close"].iloc[-lookback] - 1
    diff = (fund_change - global_change) * 100
    score = float(np.clip(diff / 15, -1, 1))
    detail = (
        f"بازده صندوق: {fund_change*100:+.1f}% در برابر بازده فلز جهانی: {global_change*100:+.1f}% "
        f"(فاصله: {diff:+.1f} واحد درصد، فقط تاریخ‌های هم‌تراز)"
    )
    return FactorResult(label, score, weight=1.0, detail=detail, metadata={"quality": 1.0, "alignment": "strict", "shared_rows": n})

def news_factor_crypto(currencies: list, label: str = "اخبار/احساسات بازار",
                        use_paid_cryptopanic: bool = False, as_of=None) -> FactorResult:
    """Score the same multi-publisher snapshot that the Android news tab displays."""
    try:
        from runtime_config import is_historical_mode
        from news_analyzer import fetch_pit_news, news_event_score
        asset = "eth" if any("ETH" in str(value).upper() for value in (currencies or [])) else "btc"
        if is_historical_mode():
            articles = fetch_pit_news(as_of, assets=currencies, limit=100)
            source = "point_in_time_news_store"
            source_counts = {}
        else:
            try:
                from mobile_research import news_snapshot
                snapshot = news_snapshot(
                    asset, limit=40, include_firecrawl=False, as_of=as_of, enrich_images=False
                )
                articles = pd.DataFrame(snapshot.get("articles") or [])
                source = "shared_android_news_snapshot"
                source_counts = snapshot.get("source_counts") or {}
            except Exception:
                from news_analyzer import fetch_free_crypto_news
                articles = fetch_free_crypto_news(currencies=currencies, limit=100, as_of=as_of)
                source = "free_crypto_rss_fallback"
                source_counts = {}
        result = news_event_score(articles, target=asset, as_of=as_of)
        count = int(result.get("article_count") or 0)
        score = result.get("score")
        eligible = count >= 2 and score is not None and float(result.get("coverage", 0.0)) >= 0.15
        detail = (
            f"{result.get('label', 'بدون خبر مرتبط')} · {count} خبر معتبر و تازه"
            if eligible else
            f"پوشش خبری ناکافی ({count} خبر معتبر از حداقل ۲ خبر لازم)؛ این عامل از امتیاز جهت‌دار حذف شد."
        )
        return FactorResult(
            label, float(score or 0.0), 1.0 if eligible else 0.0, detail,
            {
                "quality": float(result.get("coverage", 0.0)) if eligible else 0.0,
                "news": result, "source": source, "source_counts": source_counts,
                "status": "eligible" if eligible else "insufficient_relevant_news",
                "minimum_articles": 2,
            },
        )
    except Exception as exc:
        return FactorResult(
            label, 0.0, 0.0, f"اخبار در دسترس نبود: {type(exc).__name__}",
            {"quality": 0.0, "status": "unavailable"},
        )




def order_book_factor(nobitex_symbol: str, label: str = "فشار عمق بازار", use_rolling: bool = True) -> FactorResult:
    """
    عامل مبتنی بر عمق بازار لحظه‌ای نوبیتکس (order book) - نه تاریخچه‌ی OHLCV.
    وقتی حجم سفارش‌های خرید (bids) به‌طور محسوسی از حجم سفارش‌های فروش (asks)
    بیشتر است، نشانه‌ی فشار خرید لحظه‌ای است (و برعکس). این عامل عمداً وزن کم
    دارد چون خیلی زودگذر است (می‌تواند در چند ثانیه عوض شود)، ولی چیزی است که
    OHLCV تاریخی اصلاً نشان نمی‌دهد.

    ⚠️ اصلاح (بررسی خارجی #7 و #8):
    - قبلاً از عدم‌تعادل خام (هم‌وزن، بدون توجه به فاصله سفارش‌ها از قیمت) استفاده
      می‌شد. الان از `imbalance_distance_weighted` استفاده می‌شود که سفارش‌های
      نزدیک قیمت وزن بیشتری نسبت به سفارش‌های دور می‌گیرند.
    - قبلاً فقط یک snapshot لحظه‌ای می‌گرفت که می‌تواند noise باشد. با
      use_rolling=True (پیش‌فرض)، چند snapshot پشت‌سرهم گرفته و میانگین/میانه
      گرفته می‌شود (سیگنال پایدارتر). برای backward-compat یا تست سریع،
      use_rolling=False فقط یک snapshot می‌گیرد.
    """
    try:
        from data_fetcher import fetch_nobitex_orderbook, fetch_nobitex_orderbook_rolling
        if use_rolling:
            rolled = fetch_nobitex_orderbook_rolling(nobitex_symbol, snapshots=3, delay_seconds=1.0)
            score = float(np.clip(rolled["imbalance_distance_weighted_mean"], -1, 1))
            latest = rolled["latest"]
            spread_note = f"{latest['spread_pct']:.3f}%" if latest.get("spread_pct") is not None else "نامشخص"
            detail = (
                f"عدم‌تعادل وزن‌دار-فاصله (میانگین {rolled['snapshot_count']} snapshot): {score:+.2f} "
                f"(اسپرد آخرین snapshot: {spread_note})"
            )
        else:
            ob = fetch_nobitex_orderbook(nobitex_symbol)
            score = float(np.clip(ob["imbalance_distance_weighted"], -1, 1))
            spread_note = f"{ob['spread_pct']:.3f}%" if ob["spread_pct"] is not None else "نامشخص"
            detail = (
                f"عدم‌تعادل وزن‌دار-فاصله خرید/فروش عمق بازار: {score:+.2f} "
                f"(حجم خرید {ob['bid_volume']:.4f} / حجم فروش {ob['ask_volume']:.4f}, اسپرد: {spread_note})"
            )
        return FactorResult(label, score, weight=0.7, detail=detail)
    except Exception as e:
        return FactorResult(label, 0.0, weight=0.0, detail=f"در دسترس نبود: {e}")


def trade_flow_factor(nobitex_symbol: str, label: str = "جریان معاملات اخیر") -> FactorResult:
    """
    عامل مبتنی بر آخرین معاملات واقعاً انجام‌شده روی نوبیتکس (نه سفارش‌های
    باز، بلکه معاملاتی که واقعاً پر شده‌اند). نسبت حجم خرید به کل معاملات
    اخیر (buy_ratio) را به امتیاز -۱ تا +۱ تبدیل می‌کند. مثل order_book_factor
    خیلی کوتاه‌مدت است، پس وزن کمی دارد.
    """
    try:
        from data_fetcher import fetch_nobitex_trades
        tr = fetch_nobitex_trades(nobitex_symbol)
        # buy_ratio بین 0 و 1 است؛ 0.5 یعنی خنثی -> به بازه‌ی -1..+1 نگاشت می‌شود
        score = float(np.clip((tr["buy_ratio"] - 0.5) * 2, -1, 1))
        detail = (
            f"نسبت حجم خرید در {tr['trade_count']} معامله اخیر: {tr['buy_ratio']*100:.1f}% "
            f"(حجم خرید {tr['buy_volume']:.4f} / حجم فروش {tr['sell_volume']:.4f})"
        )
        return FactorResult(label, score, weight=0.7, detail=detail)
    except Exception as e:
        return FactorResult(label, 0.0, weight=0.0, detail=f"در دسترس نبود: {e}")


def rial_devaluation_factor(usdt_irt_df: pd.DataFrame, lookback: int = 20) -> FactorResult:
    """
    عامل افت ارزش ریال، از قیمت تتر به تومان نوبیتکس (چون تو ایران تتر و دلار
    آزاد عملاً یکی‌ان یا خیلی جزئی فرق دارن - طبق خواسته خودت). رشد قیمت تتر
    یعنی ریال ضعیف‌تر شده، که برای دارایی‌های ریالی مبتنی بر کالای دلاری
    (مثل صندوق طلا/نقره) به‌خودی‌خود یه فشار صعودی اسمی ایجاد می‌کنه.
    """
    if len(usdt_irt_df) < lookback + 1:
        return FactorResult("افت ارزش ریال (تتر)", 0.0, weight=1.0, detail="داده کافی نیست")

    change_pct = (usdt_irt_df["close"].iloc[-1] / usdt_irt_df["close"].iloc[-lookback] - 1) * 100
    score = float(np.clip(change_pct / 8, -1, 1))  # هر ۸٪ تغییر قیمت تتر = یک واحد امتیاز کامل
    detail = f"تغییر قیمت تتر/تومان در {lookback} کندل اخیر: {change_pct:+.2f}% (ریال {'ضعیف‌تر' if change_pct > 0 else 'قوی‌تر'} شده)"
    return FactorResult("افت ارزش ریال (تتر)", score, weight=1.2, detail=detail)


def nav_premium_factor(fund_df: pd.DataFrame, label: str = "صرف/کسر NAV") -> FactorResult:
    if "nav_premium_pct" not in fund_df.columns: return FactorResult(label,0,0,"NAV رسمی در داده موجود نیست؛ عامل غیرفعال است",{"quality":0.0})
    s=pd.to_numeric(fund_df["nav_premium_pct"],errors="coerce").dropna()
    if s.empty: return FactorResult(label,0,0,"NAV معتبر در داده موجود نیست",{"quality":0.0})
    premium=float(s.iloc[-1]); score=float(np.clip(-premium/5,-1,1))
    return FactorResult(label,score,1.2,f"صرف/کسر فعلی نسبت به NAV: {premium:+.2f}%",{"quality":.9,"premium_pct":premium})

def news_factor_metals(asset_keywords: list[str], label: str = "اخبار طلا/نقره و کلان", as_of=None) -> FactorResult:
    """Use the shared Iran + global publisher snapshot shown in the news tab."""
    try:
        from runtime_config import is_historical_mode
        from news_analyzer import fetch_pit_news, news_event_score
        target_asset = "silver" if "نقر" in label.lower() or "silver" in label.lower() else "gold"
        if is_historical_mode():
            articles = fetch_pit_news(as_of, assets=[target_asset], limit=100)
            source = "point_in_time_news_store"
            source_counts = {}
        else:
            from mobile_research import news_snapshot
            snapshot = news_snapshot(
                target_asset, limit=40, include_firecrawl=False, as_of=as_of, enrich_images=False
            )
            articles = pd.DataFrame(snapshot.get("articles") or [])
            source = "shared_android_news_snapshot"
            source_counts = snapshot.get("source_counts") or {}
        result = news_event_score(articles, target_asset, as_of=as_of)
        count = int(result.get("article_count") or 0)
        score = result.get("score")
        eligible = count >= 2 and score is not None and float(result.get("coverage", 0.0)) >= 0.15
        detail = (
            f"{result.get('label', 'بدون خبر مرتبط')} · {result.get('event_summary', '')} · {count} خبر معتبر"
            if eligible else
            f"پوشش خبری ناکافی ({count} خبر معتبر از حداقل ۲ خبر لازم)؛ عامل خبر در پیشنهاد جهت‌دار استفاده نشد."
        )
        return FactorResult(
            label, float(score or 0.0), 1.0 if eligible else 0.0, detail,
            {
                "quality": float(result.get("coverage", 0.0)) if eligible else 0.0,
                "news": result, "source": source, "source_counts": source_counts,
                "status": "eligible" if eligible else "insufficient_relevant_news",
                "minimum_articles": 2,
            },
        )
    except Exception as exc:
        return FactorResult(
            label, 0.0, 0.0, f"اخبار در دسترس نبود: {type(exc).__name__}",
            {"quality": 0.0, "status": "unavailable"},
        )




def cross_market_premium_factor(series: pd.Series, label="واگرایی قیمت ریالی/تتری") -> FactorResult:
    s=pd.to_numeric(series,errors="coerce").dropna()
    if s.empty: return FactorResult(label,0,0,"داده cross-market ندارد",{"quality":0.0})
    current=float(s.iloc[-1])
    recent_change=float(s.iloc[-1]-s.iloc[-4]) if len(s)>4 else 0.0
    mean=float(s.rolling(min(60, len(s)), min_periods=max(5, min(20, len(s))).mean().iloc[-1]) if len(s) >= 5 else s.mean())
    std=float(s.rolling(min(60, len(s)), min_periods=max(5, min(20, len(s))).std().iloc[-1]) if len(s) >= 5 else 0.0)
    z=(current-mean)/std if std and np.isfinite(std) else 0.0
    score=float(np.clip(-0.55*z - 0.15*np.sign(recent_change)*min(abs(recent_change), 5)/5, -1, 1))
    return FactorResult(label,score,.8,f"پرمیوم محلی {current:+.2f}% | z-score={z:+.2f} | تغییر ۳ گام: {recent_change:+.2f} واحد درصد",{"quality":.85,"premium_pct":current,"zscore":z,"velocity":recent_change})

def analyze_gold_silver_fund(
    fund_symbol: str,
    fund_df: pd.DataFrame,
    global_metal_df: pd.DataFrame | None,
    usd_index_df: pd.DataFrame = None,
    usdt_irt_df: pd.DataFrame = None,
    use_news: bool = False,
    as_of=None,
    horizon_days: int | None = None,
    usd_free_market_df: pd.DataFrame | None = None,
) -> AnalysisReport:
    """Analyze the Iranian fund using only rows available at the same decision time."""
    report = AnalysisReport(symbol=fund_symbol)
    report.metadata["horizon_days"] = horizon_days

    analysis_as_of = (
        pd.Timestamp.now(tz="UTC")
        if as_of is None
        else pd.to_datetime(as_of, utc=True, errors="coerce")
    )
    if pd.isna(analysis_as_of):
        raise ValueError("A valid UTC as_of timestamp is required for fund analysis.")
    report.metadata["as_of"] = analysis_as_of.isoformat()

    from data_integrity import filter_point_in_time
    point_in_time_diagnostics = {}

    def _pit_frame(name, frame):
        if frame is None:
            point_in_time_diagnostics[name] = {
                "ok": False, "reason": "not_provided", "input_rows": 0,
                "rows_retained": 0, "rows_rejected": 0,
                "future_rows_rejected": 0, "invalid_timestamp_rows": 0,
            }
            return None
        filtered, diagnostics = filter_point_in_time(
            frame, as_of=analysis_as_of
        )
        point_in_time_diagnostics[name] = diagnostics
        return filtered

    fund_df = _pit_frame("fund", fund_df)
    global_metal_df = _pit_frame("global_metal", global_metal_df)
    usd_index_df = _pit_frame("usd_index", usd_index_df)
    usdt_irt_df = _pit_frame("usdt_irt", usdt_irt_df)
    usd_free_market_df = _pit_frame("usd_free_market", usd_free_market_df)
    report.metadata["point_in_time_filter"] = point_in_time_diagnostics

    report.add(technical_factor(fund_df))
    report.add(leading_momentum_factor(fund_df))
    report.add(trend_structure_factor(fund_df))
    report.add(volume_confirmation_factor(fund_df))
    report.add(volatility_context_factor(fund_df))
    has_global_metal = (
        global_metal_df is not None
        and not getattr(global_metal_df, "empty", True)
        and "close" in global_metal_df.columns
    )
    if has_global_metal:
        report.add(momentum_factor(global_metal_df, label="مومنتوم فلز جهانی"))
        report.add(relative_strength_factor(fund_df, global_metal_df))
    else:
        report.add(FactorResult(
            "مومنتوم فلز جهانی", 0.0, 0.0,
            "دادهٔ فلز جهانی موقتاً در دسترس نیست یا در زمان تصمیم نقطه‌ای دادهٔ مجاز ندارد؛ تحلیل صندوق با دادهٔ مستقیم TSETMC ادامه یافت.",
            {"quality": 0.0, "status": "optional_provider_unavailable",
             "point_in_time_filter": point_in_time_diagnostics.get("global_metal")},
        ))
        report.add(FactorResult(
            "قدرت نسبی صندوق/فلز جهانی", 0.0, 0.0,
            "دادهٔ هم‌زمان و مجازِ فلز جهانی در دسترس نیست؛ این عامل از امتیازدهی کنار گذاشته شد.",
            {"quality": 0.0, "status": "optional_provider_unavailable",
             "point_in_time_filter": point_in_time_diagnostics.get("global_metal")},
        ))
    if usd_index_df is not None and not getattr(usd_index_df, "empty", True):
        report.add(inverse_momentum_factor(usd_index_df))
    if usdt_irt_df is not None and not getattr(usdt_irt_df, "empty", True):
        report.add(rial_devaluation_factor(usdt_irt_df))
    if usd_free_market_df is not None and not getattr(usd_free_market_df, "empty", True):
        usd_signal = momentum_factor(usd_free_market_df, lookback=20, label="روند دلار آزاد بازار ایران")
        report.add(FactorResult(
            usd_signal.name, usd_signal.score, min(float(usd_signal.weight), 0.8),
            usd_signal.detail + " · منبع مستقل نرخ بازار آزاد",
            {**(usd_signal.metadata or {}), "source_role": "iran_free_market_usd"},
        ))
    if "nav_premium_pct" in fund_df.columns:
        report.add(nav_premium_factor(fund_df))
    if use_news:
        metal = "silver" if "نقر" in fund_symbol.lower() or "silver" in fund_symbol.lower() else "gold"
        news_label = "اخبار نقره و کلان" if metal == "silver" else "اخبار طلا و کلان"
        report.add(news_factor_metals(
            [metal, "gold", "silver", "inflation", "federal reserve", "تحریم", "بانک مرکزی"],
            label=news_label, as_of=analysis_as_of,
        ))
    try:
        report.regime = detect_regime(fund_df).get("label", "unknown")
    except Exception:
        report.regime = "unknown"
    report.metadata["learning_context"] = {
        "symbol": report.symbol, "horizon_days": horizon_days,
        "horizon": report.time_horizon, "regime": report.regime,
    }
    report.metadata["global_metal_context_available"] = bool(has_global_metal)
    return report.finalize()

def analyze_crypto(
    symbol: str, df: pd.DataFrame, use_news: bool = False, nobitex_symbol: str = None,
    local_df: pd.DataFrame = None, usdt_irt_df: pd.DataFrame = None, as_of=None,
    horizon_days: int | None = None, usd_free_market_df: pd.DataFrame = None,
    usdt_irt_reference_df: pd.DataFrame = None,
) -> AnalysisReport:
    """Analyze crypto direction in its quote-currency history (USDT when available).

    Local USD/USDT-to-IRT series are valuation context. They must not cast a
    directional vote into a BTC/USDT or ETH/USDT signal, especially when the
    underlying history is already denominated in USDT/IRT.
    """
    def reference_snapshot(frame, source_name: str, lookback: int = 20):
        if frame is None or getattr(frame, "empty", True) or "close" not in getattr(frame, "columns", []):
            return {"available": False, "source": source_name}
        close = pd.to_numeric(frame["close"], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
        close = close[close > 0]
        if close.empty:
            return {"available": False, "source": source_name, "reason": "no_valid_positive_prices"}
        result = {
            "available": True,
            "source": str(getattr(frame, "attrs", {}).get("provider") or getattr(frame, "attrs", {}).get("source") or source_name),
            "latest_price": float(close.iloc[-1]), "observations": int(len(close)),
            "lookback": int(lookback), "directional_weight": 0.0,
        }
        if len(close) > lookback:
            result["change_lookback_pct"] = round((float(close.iloc[-1]) / float(close.iloc[-lookback - 1]) - 1.0) * 100.0, 4)
        else:
            result["change_lookback_pct"] = None
            result["reason"] = "insufficient_history_for_change"
        return result

    report = AnalysisReport(symbol=symbol)
    report.metadata["horizon_days"] = horizon_days
    report.metadata["as_of"] = pd.Timestamp(as_of).isoformat() if as_of is not None else None
    report.metadata["price_basis"] = "USDT"
    report.add(technical_factor(df))
    report.add(leading_momentum_factor(df))
    report.add(trend_structure_factor(df))
    report.add(volume_confirmation_factor(df))
    report.add(volatility_context_factor(df))
    report.add(momentum_factor(df, 20, "مومنتوم قیمت خودِ نماد"))
    report.add(momentum_factor(df, 5, "مومنتوم کوتاه‌مدت (۵ کندل)"))
    if use_news:
        report.add(news_factor_crypto([symbol.split("/")[0].split("-")[0]], as_of=as_of))
    if nobitex_symbol:
        report.add(order_book_factor(nobitex_symbol))
        report.add(trade_flow_factor(nobitex_symbol))

    # FX is kept for valuation/audit only. It is not a directional vote for a
    # quote-currency signal and must not make BTC/ETH recommendations converge.
    fx_reference = usdt_irt_reference_df if usdt_irt_reference_df is not None else usdt_irt_df
    report.metadata["currency_context"] = {
        "policy": "valuation_context_only", "directional_influence": False,
        "reason": "نرخ ارز برای تبدیل و مقایسهٔ مظنهٔ ریالی نگهداری می‌شود؛ جهت BTC/ETH از تاریخچهٔ جفت USDT محاسبه می‌شود.",
        "usdt_irt": reference_snapshot(fx_reference, "مرجع تتر/تومان"),
        "usd_free_market_irt": reference_snapshot(usd_free_market_df, "مرجع دلار آزاد/تومان"),
    }

    # Only calculate local-vs-USDT premium when df is USDT and local_df is its
    # paired IRT series. Never compare IRT against itself.
    if local_df is not None and usdt_irt_df is not None and not getattr(local_df, "empty", True):
        try:
            from data_fetcher import align_time_series
            from horizon import infer_timeframe_minutes
            tf_minutes = (
                infer_timeframe_minutes(pd.to_datetime(local_df["date"], utc=True, errors="coerce"))
                or infer_timeframe_minutes(pd.to_datetime(df["date"], utc=True, errors="coerce"))
                or 1440
            )
            aligned = align_time_series(
                {"local": local_df, "usdt": df, "fx": usdt_irt_df},
                timeframe=tf_minutes, tolerance_multiplier=CROSS_MARKET_MAX_AGE_MULTIPLIER,
            )
            if any(len(aligned[key]) < 2 for key in ("local", "usdt", "fx")):
                raise ValueError("insufficient point-in-time aligned dual-quote rows")
            local = pd.to_numeric(aligned["local"]["close"], errors="coerce").reset_index(drop=True)
            usdt = pd.to_numeric(aligned["usdt"]["close"], errors="coerce").reset_index(drop=True)
            fx = pd.to_numeric(aligned["fx"]["close"], errors="coerce").reset_index(drop=True)
            premium = (local / (usdt * fx).replace(0, np.nan) - 1.0) * 100.0
            report.add(cross_market_premium_factor(premium))
            report.metadata["dual_quote_alignment"] = {
                "status": "aligned", "rows": int(len(premium)),
                "analysis_quote": "USDT", "local_quote": "IRT",
            }
        except Exception as exc:
            report.add(FactorResult(
                "واگرایی قیمت ریالی/تتری", 0.0, 0.0,
                f"محاسبه نشد: {type(exc).__name__}: {str(exc)[:180]}",
                {"quality": 0.0, "status": "alignment_failed"},
            ))
            report.metadata["dual_quote_alignment"] = {
                "status": "failed", "reason": f"{type(exc).__name__}: {str(exc)[:240]}",
            }

    try:
        report.regime = detect_regime(df).get("label", "unknown")
    except Exception:
        report.regime = "unknown"
    report.metadata["learning_context"] = {
        "symbol": report.symbol, "horizon_days": horizon_days,
        "horizon": report.time_horizon, "regime": report.regime, "price_basis": "USDT",
    }
    return report.finalize()
