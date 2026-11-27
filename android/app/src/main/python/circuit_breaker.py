"""
circuit_breaker.py

⚠️ اصلاح ایراد Critical بررسی خارجی #12: در کل پروژه هیچ مکانیزمی برای
موارد زیر وجود نداشت:
    - سقف ضرر روزانه (daily loss limit)
    - حداکثر باخت‌های متوالی (max consecutive losses)
    - داده بازار قدیمی/متوقف‌شده (stale data)
    - اسپرد غیرعادی (abnormal spread)
    - خرابی/عدم‌دسترسی API

این ماژول یک CircuitBreaker است که این شرایط را چک می‌کند و در صورت فعال شدن،
فقط جلوی ورود به معاملات *جدید* را می‌گیرد (نه بستن پوزیشن‌های باز - نگاه کن
به `entries_allowed` در trading_engine.TradingEngine.process_candle). این
دقیقاً مثل circuit breaker واقعی صرافی‌هاست: وقتی می‌زند، معاملات جدید متوقف
می‌شوند ولی مدیریت ریسک روی پوزیشن‌های موجود ادامه پیدا می‌کند.

⚠️ این پروژه هیچ مسیر معامله‌ی زنده با پول واقعی ندارد (فقط بک‌تست و پیپر
تریدینگ) - پس این CircuitBreaker معاملات *شبیه‌سازی‌شده* پیپر تریدینگ را
متوقف می‌کند، نه معامله واقعی (که اصلاً در این پروژه وجود ندارد).
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class CircuitBreakerConfig:
    daily_loss_limit_pct: float = 3.0       # اگه equity از ابتدای روز بیش از این درصد افت کنه، ورود جدید متوقف می‌شه
    max_consecutive_losses: int = 4          # این تعداد باخت متوالی -> ورود جدید متوقف می‌شه تا دستی ریست بشه
    max_stale_candles: int = 2                # اگه داده جدید بیش از این تعداد کندل عقب باشه (نسبت به الان)، "stale" حساب می‌شه
    max_spread_pct: float = 2.0               # اسپرد لحظه‌ای بالاتر از این درصد -> ورود جدید متوقف می‌شه (نقدینگی غیرعادی)
    max_consecutive_api_failures: int = 5     # این تعداد خطای پیاپی دریافت داده -> ورود جدید متوقف می‌شه


BREAKER_STATE_SCHEMA_VERSION = 1


@dataclass
class _SymbolBreakerState:
    day_start_equity: float = None
    day_start_date: str = None
    consecutive_losses: int = 0
    consecutive_api_failures: int = 0
    tripped_reasons: list = field(default_factory=list)


class CircuitBreaker:
    """
    استفاده در حلقه پیپر تریدینگ (برای هر نماد یا مشترک بین چند نماد):
        breaker = CircuitBreaker(CircuitBreakerConfig())
        ...هر poll...
        allowed, reasons = breaker.check(symbol, equity_now=..., last_trade_pnl=...,
                                          candles_behind=..., spread_pct=..., api_ok=True)
        engine.process_candle(..., entries_allowed=allowed)
    """

    def __init__(self, config: CircuitBreakerConfig = None):
        self.config = config or CircuitBreakerConfig()
        self._states: dict[str, _SymbolBreakerState] = {}

    def to_dict(self) -> dict:
        return {
            "schema_version": BREAKER_STATE_SCHEMA_VERSION,
            "config": {
                "daily_loss_limit_pct": self.config.daily_loss_limit_pct,
                "max_consecutive_losses": self.config.max_consecutive_losses,
                "max_stale_candles": self.config.max_stale_candles,
                "max_spread_pct": self.config.max_spread_pct,
                "max_consecutive_api_failures": self.config.max_consecutive_api_failures,
            },
            "states": {
                symbol: {
                    "day_start_equity": state.day_start_equity,
                    "day_start_date": state.day_start_date,
                    "consecutive_losses": state.consecutive_losses,
                    "consecutive_api_failures": state.consecutive_api_failures,
                    "tripped_reasons": list(state.tripped_reasons),
                }
                for symbol, state in self._states.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict, config: CircuitBreakerConfig = None) -> "CircuitBreaker":
        if not isinstance(data, dict):
            raise ValueError("Circuit breaker state must be a JSON object")
        breaker = cls(config or CircuitBreakerConfig(**data.get("config", {})))
        for symbol, raw in data.get("states", {}).items():
            breaker._states[symbol] = _SymbolBreakerState(
                day_start_equity=raw.get("day_start_equity"),
                day_start_date=raw.get("day_start_date"),
                consecutive_losses=int(raw.get("consecutive_losses", 0)),
                consecutive_api_failures=int(raw.get("consecutive_api_failures", 0)),
                tripped_reasons=list(raw.get("tripped_reasons", [])),
            )
        return breaker

    def _state(self, symbol: str) -> _SymbolBreakerState:
        if symbol not in self._states:
            self._states[symbol] = _SymbolBreakerState()
        return self._states[symbol]

    def record_api_result(self, symbol: str, ok: bool):
        """بعد از هر تلاش fetch داده صدا بزن - برای شمارش خطاهای پیاپی API."""
        state = self._state(symbol)
        if ok:
            state.consecutive_api_failures = 0
        else:
            state.consecutive_api_failures += 1

    def record_trade_result(self, symbol: str, pnl: float):
        """بعد از بسته شدن هر معامله صدا بزن - برای شمارش باخت‌های متوالی."""
        state = self._state(symbol)
        if pnl < 0:
            state.consecutive_losses += 1
        else:
            state.consecutive_losses = 0

    def reset_consecutive_losses(self, symbol: str):
        """ریست دستی شمارنده باخت‌های متوالی (مثلاً بعد از بررسی دستی وضعیت)."""
        self._state(symbol).consecutive_losses = 0

    def check(self, symbol: str, equity_now: float = None, candles_behind: int = 0,
              spread_pct: float = None, now: datetime = None,
              continuous_market: bool = True) -> tuple:
        """
        برمی‌گرداند (allowed: bool, reasons: list[str]).
        allowed=False یعنی ورود به معامله *جدید* روی این نماد باید متوقف بشه.
        هر شرط جداگانه چک می‌شه و *همه‌ی* دلایل فعال شده در reasons برگردونده می‌شه
        (نه فقط اولین مورد) تا وضعیت کامل شفاف باشه.
        """
        now = now or datetime.now(timezone.utc)
        today = now.date().isoformat()
        state = self._state(symbol)
        reasons = []

        # --- سقف ضرر روزانه ---
        if equity_now is not None:
            if state.day_start_date != today:
                state.day_start_date = today
                state.day_start_equity = equity_now
            if state.day_start_equity and state.day_start_equity > 0:
                daily_change_pct = (equity_now - state.day_start_equity) / state.day_start_equity * 100
                if daily_change_pct <= -abs(self.config.daily_loss_limit_pct):
                    reasons.append(
                        f"سقف ضرر روزانه رد شد: equity از ابتدای روز {daily_change_pct:+.2f}% "
                        f"(سقف مجاز: -{self.config.daily_loss_limit_pct}%)"
                    )

        # --- باخت‌های متوالی ---
        if state.consecutive_losses >= self.config.max_consecutive_losses:
            reasons.append(
                f"{state.consecutive_losses} باخت متوالی (سقف: {self.config.max_consecutive_losses}) - "
                "نیاز به بررسی دستی قبل از معامله بعدی"
            )

        # --- داده قدیمی/متوقف‌شده ---
        if continuous_market and candles_behind is not None and candles_behind > self.config.max_stale_candles:
            reasons.append(
                f"داده بازار {candles_behind} کندل عقب‌تر از انتظار است "
                f"(سقف: {self.config.max_stale_candles}) - احتمال قطعی دریافت داده"
            )

        # --- اسپرد غیرعادی ---
        if spread_pct is not None and spread_pct > self.config.max_spread_pct:
            reasons.append(
                f"اسپرد لحظه‌ای غیرعادی: {spread_pct:.2f}% (سقف: {self.config.max_spread_pct}%) - "
                "نقدینگی بازار احتمالاً غیرعادی/ناکافی است"
            )

        # --- خرابی پیاپی API ---
        if state.consecutive_api_failures >= self.config.max_consecutive_api_failures:
            reasons.append(
                f"{state.consecutive_api_failures} خطای پیاپی دریافت داده (سقف: "
                f"{self.config.max_consecutive_api_failures}) - منبع داده احتمالاً غیرقابل‌اعتماد است"
            )

        state.tripped_reasons = reasons
        return len(reasons) == 0, reasons

    def status(self, symbol: str) -> dict:
        state = self._state(symbol)
        return {
            "consecutive_losses": state.consecutive_losses,
            "consecutive_api_failures": state.consecutive_api_failures,
            "day_start_equity": state.day_start_equity,
            "tripped_reasons": state.tripped_reasons,
            "tripped": len(state.tripped_reasons) > 0,
        }
