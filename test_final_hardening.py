import json
import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from circuit_breaker import CircuitBreaker, CircuitBreakerConfig
from paper_trader import PaperTrader, MultiSymbolPaperTrader
from risk_manager import RiskConfig
from strategy import STRATEGIES
from trading_engine import TradingEngine


class ConstantSignalStrategy:
    name = "constant"

    def __init__(self, signal=1):
        self.signal = signal

    def generate_signals(self, df):
        out = df.copy()
        out["signal"] = self.signal
        return out


def bars(prices):
    rows = []
    base = pd.Timestamp("2020-01-01", tz="UTC")
    for i, p in enumerate(prices):
        rows.append({
            "date": base + pd.Timedelta(hours=i),
            "open": float(p), "high": float(p) * 1.01,
            "low": float(p) * 0.99, "close": float(p), "volume": 1000.0,
        })
    return pd.DataFrame(rows)


class FinalHardeningTests(unittest.TestCase):
    def test_first_paper_poll_is_warmup_and_next_bar_is_live(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "paper.json")
            rc = RiskConfig(account_balance=1000, risk_per_trade_pct=1)
            trader = PaperTrader(
                "BTC/USDT", "crypto", ConstantSignalStrategy(), rc, state_path=path
            )
            history = bars([100 + i for i in range(20)])
            n1 = trader.poll_once(history, now=pd.Timestamp("2020-01-01 21:00", tz="UTC").to_pydatetime())
            self.assertEqual(n1, 0)
            self.assertEqual(trader.status()["total_trades"], 0)

            live = bars([100 + i for i in range(21)])
            n2 = trader.poll_once(live, now=pd.Timestamp("2020-01-01 22:00", tz="UTC").to_pydatetime())
            self.assertEqual(n2, 1)
            self.assertEqual(trader.status()["total_trades"], 0)
            self.assertIsNotNone(trader.status()["open_position"])

    def test_gap_through_stop_fills_at_open(self):
        rc = RiskConfig(account_balance=1000, risk_per_trade_pct=1, atr_stop_multiplier=2.0)
        engine = TradingEngine(rc)
        engine.process_candle(100, 101, 99, 100, "2020-01-01T00:00:00Z", 1, 1.0)
        engine.process_candle(100, 101, 99, 100, "2020-01-01T01:00:00Z", 1, 1.0)
        self.assertIsNotNone(engine.state.position)
        stop = engine.state.position["stop_loss"]
        self.assertGreater(stop, 90)

        engine.process_candle(90, 91, 89, 90, "2020-01-01T02:00:00Z", 1, 1.0)
        self.assertIsNone(engine.state.position)
        trade = engine.state.trades[-1]
        self.assertEqual(trade["reason"], "stop")
        # With a gap below the stop, execution should use the bar open (then exit slippage).
        self.assertAlmostEqual(trade["exit_price"], 90 * (1 - rc.slippage_pct / 100), places=6)

    def test_stock_breaker_does_not_treat_weekend_gap_as_stale(self):
        cb = CircuitBreaker(CircuitBreakerConfig(max_stale_candles=2))
        allowed, reasons = cb.check(
            "AAPL", equity_now=1000, candles_behind=5,
            now=pd.Timestamp("2026-08-17T00:00:00Z").to_pydatetime(),
            continuous_market=False,
        )
        self.assertTrue(allowed)
        self.assertEqual(reasons, [])

    def test_portfolio_reconciles_from_symbol_journals_after_restart(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = {
                "BTC": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
                "ETH": {"market": "crypto", "strategy": STRATEGIES["trend_follow_rsi"]()},
            }
            first = MultiSymbolPaperTrader(cfg, total_cash=1000, max_portfolio_risk_pct=50, state_dir=d)
            # Build an engine-consistent open position, then persist.
            first.traders["BTC"].engine.state.position = {
                "side": "long", "position_size": 1.0,
                "entry_price": 100.0, "stop_loss": 98.0, "take_profit": 104.0,
                "entry_time": "2020-01-01T00:00:00Z", "entry_fee": 0.1,
                "reserved_cash_amount": 100.1, "reserved_risk_pct": 5.0,
            }
            first.traders["BTC"].engine.state.open_positions = 1
            first.traders["BTC"].engine.state.open_risk_pct = 5.0
            first.portfolio.reconcile_from_traders(1000, first.traders)
            first._save_portfolio_state()

            second = MultiSymbolPaperTrader(cfg, total_cash=1000, max_portfolio_risk_pct=50, state_dir=d)
            self.assertAlmostEqual(second.portfolio.total_reserved_cash, 100.1, places=6)
            self.assertEqual(second.portfolio.total_open_positions, 1)
            self.assertAlmostEqual(second.portfolio.total_open_risk_pct, 5.0, places=6)

    def test_deterministic_seed_helper_no_builtin_hash_dependency(self):
        path = Path("watchlist_analysis.py")
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("hash(symbol) % 1000", text)
        self.assertIn("hashlib.sha256(symbol.encode", text)


if __name__ == "__main__":
    unittest.main()
