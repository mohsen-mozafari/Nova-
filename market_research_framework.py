"""NOVA V14 market-data backtest and validation framework.

Purpose:
    Turn acquired, point-in-time market data into reproducible research evidence.

Design goals:
    * Never random-split time series.
    * Purge label overlap and apply configurable embargo between train/validation/test.
    * Keep a truly locked final test set outside model/strategy selection.
    * Measure both statistical and economic performance after trading costs.
    * Compare against simple, deterministic baselines.
    * Preserve dataset/config/code hashes in a machine-readable report.

This module does not fetch data itself. Use historical_data_engine.py to acquire
real market data and provide a normalized OHLCV DataFrame here.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import pandas as pd

from backtester import Backtester
from indicators import atr
from trading_engine import TradingEngine
from baseline_tournament import evaluate_baselines
from research_validation import block_bootstrap_returns, bootstrap_metric_ci, calibration_diagnostics
from risk_manager import RiskConfig
from strategy import STRATEGIES


@dataclass(frozen=True)
class ResearchConfig:
    horizon_bars: int = 24
    n_folds: int = 5
    min_train_bars: int = 500
    validation_bars: int = 250
    embargo_bars: int = 0
    final_test_bars: int = 500
    cost_bps: float = 20.0
    initial_balance: float = 1_000_000.0
    confidence_alpha: float = 0.05
    bootstrap_iterations: int = 2000
    bootstrap_block: int = 5
    seed: int = 42


@dataclass(frozen=True)
class Fold:
    fold_id: int
    train_start: int
    train_end: int
    validation_start: int
    validation_end: int
    test_start: int
    test_end: int


class ResearchError(RuntimeError):
    pass


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dataframe_fingerprint(df: pd.DataFrame) -> str:
    """Stable content hash for research provenance."""
    x = df.copy()
    if "date" in x.columns:
        x["date"] = pd.to_datetime(x["date"], utc=True, errors="coerce").astype("int64")
    x = x.sort_values("date").reset_index(drop=True) if "date" in x.columns else x.reset_index(drop=True)
    payload = x.to_csv(index=False, float_format="%.12g").encode("utf-8")
    return _sha256_bytes(payload)


def code_revision() -> str | None:
    """Return git revision when available, otherwise None."""
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True
        ).strip()
    except Exception:
        return None


def validate_ohlcv(df: pd.DataFrame) -> None:
    required = {"date", "open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ResearchError(f"missing OHLCV columns: {sorted(missing)}")
    if df.empty:
        raise ResearchError("empty dataset")
    dates = pd.to_datetime(df["date"], utc=True, errors="coerce")
    if dates.isna().any():
        raise ResearchError("invalid timestamps")
    if not dates.is_monotonic_increasing:
        raise ResearchError("timestamps must be sorted ascending")
    if dates.duplicated().any():
        raise ResearchError("duplicate timestamps are not permitted in research input")
    for col in ["open", "high", "low", "close", "volume"]:
        vals = pd.to_numeric(df[col], errors="coerce")
        if vals.isna().any():
            raise ResearchError(f"non-numeric values in {col}")
    numeric = df[["open", "high", "low", "close", "volume"]].astype(float)
    if (numeric[["open", "high", "low", "close"]] <= 0).any().any():
        raise ResearchError("non-positive OHLC values")
    if (numeric["volume"] < 0).any():
        raise ResearchError("negative volume")
    if (numeric["high"] < numeric[["open", "close", "low"]].max(axis=1)).any():
        raise ResearchError("high below one of O/L/C")
    if (numeric["low"] > numeric[["open", "close", "high"]].min(axis=1)).any():
        raise ResearchError("low above one of O/H/C")


def make_folds(n_rows: int, cfg: ResearchConfig) -> list[Fold]:
    """Create expanding-window folds with purge and embargo.

    The test window is the period on which the fold is scored. Validation is
    immediately before test. Training is everything earlier, minus purge and
    embargo. Final locked test is excluded by the caller before fold creation.
    """
    if cfg.n_folds < 1:
        raise ValueError("n_folds must be >= 1")
    if n_rows <= cfg.final_test_bars + cfg.min_train_bars + cfg.horizon_bars:
        raise ResearchError("not enough rows for train + folds + locked final test")

    development_n = n_rows - cfg.final_test_bars
    available_for_tests = development_n - cfg.min_train_bars - cfg.validation_bars - cfg.horizon_bars - cfg.embargo_bars
    base_test = available_for_tests // cfg.n_folds
    if base_test < 1:
        raise ResearchError("not enough development data for the requested fold geometry")
    folds: list[Fold] = []

    first_test_start = cfg.min_train_bars + cfg.validation_bars + cfg.horizon_bars + cfg.embargo_bars
    for i in range(cfg.n_folds):
        test_start = first_test_start + i * base_test
        test_end = test_start + base_test
        if i == cfg.n_folds - 1:
            # Use all remaining development rows in the last OOS fold.
            test_end = development_n
        validation_end = test_start - cfg.embargo_bars
        validation_start = validation_end - cfg.validation_bars
        train_end = validation_start - cfg.horizon_bars
        if train_end < cfg.min_train_bars or test_end <= test_start:
            raise ResearchError(f"invalid fold geometry for fold {i + 1}")
        folds.append(Fold(
            fold_id=i + 1,
            train_start=0,
            train_end=train_end,
            validation_start=validation_start,
            validation_end=validation_end,
            test_start=test_start,
            test_end=test_end,
        ))

    if len(folds) != cfg.n_folds:
        raise ResearchError(f"could only construct {len(folds)} folds out of {cfg.n_folds}")
    return folds


def _trade_returns(trades: Iterable[dict]) -> np.ndarray:
    values = []
    for t in trades:
        if t.get("reason") == "end_of_data":
            continue
        pnl = t.get("pnl")
        entry = t.get("entry_price") or t.get("entry")
        if pnl is None or entry in (None, 0):
            continue
        values.append(float(pnl) / abs(float(entry)))
    return np.asarray(values, dtype=float)


def _summarize_backtest(metrics: dict, trades: Iterable[dict], cfg: ResearchConfig) -> dict:
    rets = _trade_returns(trades)
    stat = block_bootstrap_returns(rets, n_iter=cfg.bootstrap_iterations, block=cfg.bootstrap_block, seed=cfg.seed)
    return {
        **metrics,
        "trade_return_samples": int(len(rets)),
        "trade_mean_return": float(np.mean(rets)) if len(rets) else None,
        "trade_median_return": float(np.median(rets)) if len(rets) else None,
        "trade_bootstrap": stat,
        "trade_mean_ci": bootstrap_metric_ci(
            rets, statistic="mean", n_iter=cfg.bootstrap_iterations, seed=cfg.seed
        ),
    }


def _run_oos_engine(context: pd.DataFrame, strategy_name: str, *, test_start_date: pd.Timestamp, test_end_date: pd.Timestamp, cfg: ResearchConfig, symbol: str = ""):
    """Warm indicators/history before OOS, but prohibit new entries before OOS.

    This avoids carrying a pre-test position into the scored period while still
    allowing rolling indicators/strategy state to warm up honestly.
    """
    df = STRATEGIES[strategy_name]().generate_signals(context.copy())
    df["atr"] = atr(df, 14)
    df = df.dropna(subset=["atr", "signal"]).reset_index(drop=True)
    if df.empty:
        raise ResearchError("strategy produced no usable rows after ATR/signal warm-up")
    engine = TradingEngine(RiskConfig(account_balance=cfg.initial_balance), allow_short=False)
    equity_curve = []
    for _, row in df.iterrows():
        ts = pd.to_datetime(row.get("date"), utc=True, errors="coerce")
        if pd.isna(ts) or ts > test_end_date:
            continue
        engine.process_candle(
            open_price=row["open"], high=row["high"], low=row["low"], close=row["close"],
            date=row.get("date"), signal=row["signal"], atr_value=row["atr"],
            entries_allowed=bool(ts >= test_start_date),
        )
        equity_curve.append({"time": row.get("date"), "equity": engine.net_liquidation_equity(row["close"])})
    # Never score an unfinished position as a realized trade unless it was opened in OOS.
    if engine.state.position is not None:
        entry_ts = pd.to_datetime(engine.state.position.get("entry_time"), utc=True, errors="coerce")
        if pd.notna(entry_ts) and entry_ts >= test_start_date:
            last = df[df["date"].map(lambda x: pd.to_datetime(x, utc=True, errors="coerce")) <= test_end_date].iloc[-1]
            engine.close_open_position_at(last["close"], last.get("date"), reason="end_of_data")
    trades = []
    for trade in engine.state.trades:
        entry_ts = pd.to_datetime(trade.get("entry_time"), utc=True, errors="coerce")
        if pd.notna(entry_ts) and test_start_date <= entry_ts <= test_end_date:
            trades.append(trade)
    return engine, trades, equity_curve


def _metrics_from_engine(engine: TradingEngine, trades: list[dict], equity_curve: list[dict], cfg: ResearchConfig) -> dict:
    if not trades:
        return {
            "total_trades": 0, "realized_trades": 0, "net_profit": 0.0,
            "net_profit_pct": 0.0, "profit_factor": 0.0, "max_drawdown_pct": 0.0,
            "total_fees_paid": round(engine.state.total_fees_paid, 2),
            "final_balance": round(engine.state.balance, 2),
        }
    realized = [t for t in trades if t.get("reason") != "end_of_data"]
    wins = [float(t.get("pnl", 0.0)) for t in realized if float(t.get("pnl", 0.0)) > 0]
    losses = [-float(t.get("pnl", 0.0)) for t in realized if float(t.get("pnl", 0.0)) <= 0]
    eq = pd.DataFrame(equity_curve)
    if not eq.empty:
        peak = eq["equity"].cummax()
        dd = ((eq["equity"] - peak) / peak * 100).min()
    else:
        dd = 0.0
    net = float(sum(float(t.get("pnl", 0.0)) for t in trades))
    realized_net = float(sum(float(t.get("pnl", 0.0)) for t in realized))
    return {
        "total_trades": len(trades),
        "realized_trades": len(realized),
        "censored_end_of_data_trades": len(trades) - len(realized),
        "win_rate_pct": round(100.0 * len(wins) / len(realized), 2) if realized else None,
        "net_profit": round(net, 2),
        "realized_net_profit": round(realized_net, 2),
        "net_profit_pct": round(net / cfg.initial_balance * 100.0, 4),
        "profit_factor": round(sum(wins) / sum(losses), 4) if losses else float("inf"),
        "avg_win": round(float(np.mean(wins)), 2) if wins else 0.0,
        "avg_loss": round(-float(np.mean(losses)), 2) if losses else 0.0,
        "max_drawdown_pct": round(float(dd), 4),
        "total_fees_paid": round(engine.state.total_fees_paid, 2),
        "final_balance": round(engine.state.balance, 2),
    }


def run_strategy_oos(df: pd.DataFrame, strategy_name: str, cfg: ResearchConfig, *, symbol: str = "") -> dict:
    """Run a strategy on every fold's test window with honest indicator warm-up."""
    validate_ohlcv(df)
    folds = make_folds(len(df), cfg)
    fold_reports = []
    for fold in folds:
        context_start = max(0, fold.train_end - max(cfg.horizon_bars, 100))
        context = df.iloc[context_start:fold.test_end].copy().reset_index(drop=True)
        test_start_date = pd.to_datetime(df.iloc[fold.test_start]["date"], utc=True)
        test_end_date = pd.to_datetime(df.iloc[fold.test_end - 1]["date"], utc=True)
        engine, trades, equity = _run_oos_engine(
            context, strategy_name, test_start_date=test_start_date, test_end_date=test_end_date, cfg=cfg, symbol=symbol
        )
        metrics = _metrics_from_engine(engine, trades, equity, cfg)
        fold_reports.append({"fold": asdict(fold), "metrics": _summarize_backtest(metrics, trades, cfg)})
    net = np.asarray([f["metrics"]["net_profit"] for f in fold_reports], dtype=float)
    dd = np.asarray([f["metrics"].get("max_drawdown_pct", 0.0) for f in fold_reports], dtype=float)
    return {
        "strategy": strategy_name,
        "folds": fold_reports,
        "aggregate": {
            "fold_count": len(fold_reports),
            "total_test_net_profit": float(net.sum()),
            "mean_fold_net_profit": float(net.mean()),
            "median_fold_net_profit": float(np.median(net)),
            "worst_fold_net_profit": float(net.min()),
            "mean_fold_max_drawdown_pct": float(dd.mean()),
            "worst_fold_max_drawdown_pct": float(dd.min()),
            "fold_net_profit_ci": bootstrap_metric_ci(net, statistic="mean", n_iter=cfg.bootstrap_iterations, seed=cfg.seed),
        },
    }

def run_baselines_oos(df: pd.DataFrame, cfg: ResearchConfig) -> dict:
    """Evaluate deterministic baselines with warm-up context and locked scoring windows."""
    validate_ohlcv(df)
    folds = make_folds(len(df), cfg)
    rows: dict[str, list[dict]] = {}
    for fold in folds:
        context_start = max(0, fold.train_end - max(cfg.horizon_bars, 30))
        context = df.iloc[context_start:fold.test_end].copy().reset_index(drop=True)
        split_date = pd.to_datetime(df.iloc[fold.test_start]["date"], utc=True)
        # evaluate_baselines returns one observation per bar; score only OOS bars.
        metrics = evaluate_baselines(context, horizon=cfg.horizon_bars, cost_bps=cfg.cost_bps)
        n_warm = int((context["date"].map(lambda x: pd.to_datetime(x, utc=True)) < split_date).sum())
        for name, item in metrics.items():
            row = dict(item)
            # Recompute the baseline metrics from only the OOS segment to avoid
            # letting pre-test outcomes influence reported performance.
            c = pd.to_numeric(context["close"], errors="coerce")
            future = c.shift(-cfg.horizon_bars) / c - 1.0 - cfg.cost_bps / 10000.0
            ret = c.pct_change().fillna(0.0)
            if name == "always_long":
                sig = pd.Series(1.0, index=context.index)
            elif name == "always_flat":
                sig = pd.Series(0.0, index=context.index)
            elif name == "momentum_3":
                sig = np.sign(ret.rolling(3).sum()).fillna(0.0)
            elif name == "ma_10_30":
                sig = np.sign(c.rolling(10).mean() - c.rolling(30).mean()).fillna(0.0)
            else:
                continue
            oos = (future * sig).iloc[n_warm:].dropna()
            vals = oos.to_numpy(dtype=float)
            row["samples"] = int(len(vals))
            row["mean_net_return"] = float(vals.mean()) if len(vals) else 0.0
            row["win_rate"] = float((vals > 0).mean()) if len(vals) else 0.0
            row["max_drawdown"] = float((np.cumsum(vals) - np.maximum.accumulate(np.cumsum(vals))).min()) if len(vals) else 0.0
            rows.setdefault(name, []).append({"fold": fold.fold_id, **row})
    out = {}
    for name, items in rows.items():
        net = np.asarray([x["mean_net_return"] for x in items], dtype=float)
        out[name] = {
            "folds": items,
            "mean_fold_return": float(net.mean()),
            "median_fold_return": float(np.median(net)),
            "worst_fold_return": float(net.min()),
            "mean_fold_return_ci": bootstrap_metric_ci(net, statistic="mean", n_iter=cfg.bootstrap_iterations, seed=cfg.seed),
        }
    return out

def locked_final_test(df: pd.DataFrame, strategy_name: str, cfg: ResearchConfig, *, symbol: str = "") -> dict:
    """Score the final locked test exactly once from an input DataFrame.

    The function deliberately returns a `locked=true` marker and requires a
    lockfile path at the CLI layer. It does not protect against human data
    leakage by itself; governance is enforced by the report/lock metadata.
    """
    validate_ohlcv(df)
    if cfg.final_test_bars >= len(df):
        raise ResearchError("final_test_bars must be smaller than dataset")
    test = df.iloc[-cfg.final_test_bars:].copy().reset_index(drop=True)
    cls = STRATEGIES[strategy_name]
    bt = Backtester(
        test,
        cls(),
        RiskConfig(account_balance=cfg.initial_balance),
        allow_short=False,
        symbol=symbol or None,
        as_of=pd.to_datetime(test.iloc[-1]["date"], utc=True),
    )
    metrics = bt.run()
    return {
        "locked": True,
        "strategy": strategy_name,
        "rows": len(test),
        "start": pd.Timestamp(test.date.iloc[0]).isoformat(),
        "end": pd.Timestamp(test.date.iloc[-1]).isoformat(),
        "metrics": _summarize_backtest(metrics, bt.trades, cfg),
    }


def build_validation_report(df: pd.DataFrame, *, strategy_name: str, cfg: ResearchConfig, symbol: str = "") -> dict:
    """Full development report: OOS folds + baselines + locked-test metadata.

    No model/strategy selection is performed here. This is an evidence builder;
    selection rules belong in research_governance.py and human review.
    """
    validate_ohlcv(df)
    folds = make_folds(len(df), cfg)
    return {
        "schema_version": "nova-v14-research-1",
        "dataset": {
            "rows": len(df),
            "start": pd.Timestamp(df.date.iloc[0]).isoformat(),
            "end": pd.Timestamp(df.date.iloc[-1]).isoformat(),
            "sha256": dataframe_fingerprint(df),
            "symbol": symbol,
        },
        "code_revision": code_revision(),
        "config": asdict(cfg),
        "folds": [asdict(f) for f in folds],
        "oos_strategy": run_strategy_oos(df, strategy_name, cfg, symbol=symbol),
        "oos_baselines": run_baselines_oos(df, cfg),
        "locked_test": {
            "reserved": True,
            "rows": cfg.final_test_bars,
            "start": pd.Timestamp(df.iloc[-cfg.final_test_bars]["date"]).isoformat(),
            "end": pd.Timestamp(df.iloc[-1]["date"]).isoformat(),
            "status": "not_scored_in_build_report",
        },
    }


def write_report(report: dict, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return p
