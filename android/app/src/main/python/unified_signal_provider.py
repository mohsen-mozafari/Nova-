"""Single live/paper decision path for Nobitex crypto signals.

The provider deliberately assembles all live evidence layers before the final
arbiter: dual quote data, cross-market premium, optional order-book/trade-flow,
news/event risk, calibrated multi-horizon models, regime and (optionally) an AI
challenger.  Historical callers should use the replay engine instead; this class
is a live/paper data provider and never silently substitutes present-day evidence
for a historical timestamp.
"""
from __future__ import annotations

import pandas as pd
from data_integrity import tolerance_for_timeframe
from runtime_config import CROSS_MARKET_MAX_AGE_MULTIPLIER

from data_fetcher import (
    build_cross_market_features,
    fetch_nobitex_dual_watchlist,
    fetch_usd_irr_proxy,
)
from decision_engine import make_final_decision
from horizon import HorizonSpec, infer_timeframe_minutes
from multi_factor import analyze_crypto
from model_service import infer_all_horizons, guard_live_training
from cost_model import round_trip_cost_bps
from regime_engine import detect_regime
from runtime_config import DECISION_MODE
from decision_snapshot import DecisionSnapshot


class UnifiedCryptoSignalProvider:
    def __init__(self, symbol: str, use_ai: bool = False, horizon_days: int = 5,
                 *, use_news: bool = False, use_orderbook: bool = False):
        self.symbol = symbol.replace("/", "").upper()
        self.asset = "BTC" if self.symbol.startswith("BTC") else "ETH"
        self.use_ai = bool(use_ai)
        self.use_news = bool(use_news)
        self.use_orderbook = bool(use_orderbook)
        self.horizon_days = int(horizon_days)
        self.last_decision = None

    def _align_cross_features(self, price_df, cross_df):
        if cross_df is None or cross_df.empty:
            return None
        left = price_df[["date"]].copy()
        left["date"] = pd.to_datetime(left["date"], utc=True, errors="coerce").astype("datetime64[ns, UTC]")
        right = cross_df.copy()
        right["date"] = pd.to_datetime(right["date"], utc=True, errors="coerce").astype("datetime64[ns, UTC]")
        return pd.merge_asof(
            left.sort_values("date"), right.sort_values("date"), on="date",
            direction="backward", tolerance=pd.Timedelta(tolerance_for_timeframe(infer_timeframe_minutes(price_df["date"]) or 1440, multiplier=CROSS_MARKET_MAX_AGE_MULTIPLIER)),
        )

    @staticmethod
    def _last_closed_timestamp(dates, now=None):
        parsed = pd.to_datetime(dates, utc=True, errors="coerce").dropna().sort_values()
        if len(parsed) < 2:
            return parsed.iloc[-1] if len(parsed) else None
        now_ts = pd.Timestamp.now(tz="UTC") if now is None else pd.to_datetime(now, utc=True, errors="coerce")
        interval = parsed.diff().dropna().median()
        if pd.isna(interval) or interval <= pd.Timedelta(0):
            return parsed.iloc[-1]
        candidates = parsed[parsed + interval <= now_ts]
        return candidates.iloc[-1] if len(candidates) else None

    @staticmethod
    def _closed_view(df, now=None):
        out = df.copy()
        out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce")
        out = out.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
        closed_ts = UnifiedCryptoSignalProvider._last_closed_timestamp(out["date"], now=now)
        if closed_ts is None:
            raise ValueError("no closed candle is available for unified live/paper inference")
        return out[out["date"] <= closed_ts].copy(), closed_ts

    def __call__(self, df, *, now=None):
        if df is None or len(df) < 30:
            raise ValueError("Unified signal provider needs a meaningful OHLCV history")
        df, input_closed_ts = self._closed_view(df, now=now)
        if len(df) < 30:
            raise ValueError("Unified signal provider needs >=30 closed candles")

        # Prefer the explicitly supplied dataframe for the chosen quote and
        # fetch the other quote + FX so that IRT/USDT divergence is always built.
        dual = fetch_nobitex_dual_watchlist()
        fx = dual["USDTIRT"]
        if self.symbol.endswith("USDT"):
            usdt, irt = df, dual[self.asset + "IRT"]
        else:
            irt, usdt = df, dual[self.asset + "USDT"]

        # Decision time is the newest observed bar, not wall-clock time.  This
        # timestamp is carried into news/event evidence and the decision audit.
        # Use the latest closed timestamp, never the currently forming candle.
        closed_irt, as_of = self._closed_view(irt, now=now)
        closed_usdt, usdt_as_of = self._closed_view(usdt, now=now)
        if abs((pd.Timestamp(as_of) - pd.Timestamp(usdt_as_of)).total_seconds()) > 2 * 3600:
            raise ValueError("dual quote timestamps are too far apart for a unified decision")
        irt = closed_irt
        usdt = closed_usdt
        if pd.isna(as_of):
            raise ValueError("input data has no valid point-in-time timestamp")
        as_of_iso = as_of.isoformat()

        nobitex_symbol = f"{self.asset}USDT" if self.use_orderbook else None
        report = analyze_crypto(
            f"{self.asset}/Nobitex", usdt, use_news=self.use_news,
            nobitex_symbol=nobitex_symbol, local_df=irt, usdt_irt_df=fx,
            as_of=as_of, horizon_days=self.horizon_days,
        )

        # Bring every cross-market input to the same closed-bar boundary.
        closed_dual = {}
        for key, frame in dual.items():
            try:
                closed_dual[key], _ = self._closed_view(frame, now=now)
            except Exception:
                closed_dual[key] = frame
        cross = build_cross_market_features({
            "BTCUSDT": closed_dual["BTCUSDT"], "BTCIRT": closed_dual["BTCIRT"],
            "ETHUSDT": closed_dual["ETHUSDT"], "ETHIRT": closed_dual["ETHIRT"],
            "USDTIRT": closed_dual["USDTIRT"],
        })
        aligned = self._align_cross_features(irt, cross)
        extras = None
        if aligned is not None:
            extras = aligned[[
                c for c in aligned.columns if c != "date" and
                (c.startswith(self.asset.lower() + "_") or c == "usdt_irt")
            ]].reset_index(drop=True)

        guard_live_training()
        # Inference only. The model service returns every horizon plus an explicit
        # selected horizon so the requested horizon is never silently replaced by MEDIUM.
        meta = infer_all_horizons(
            f"{self.asset}/Nobitex", irt, extra_features=extras,
            allow_degraded=(DECISION_MODE != "production"),
            selected_horizon_days=self.horizon_days,
        )
        candidates=meta.get("horizon_models") or {}
        selected_code=meta.get("selected_horizon")
        canonical=meta.get("selected_horizon_model") or candidates.get(selected_code) or {}
        meta=dict(canonical)
        meta["horizon_models"]=candidates
        meta["selected_horizon"]=selected_code
        # Preserve an explicit per-horizon audit view; the final decision may use
        # one selected horizon, but no other horizon is discarded.
        meta["trained_in_live_path"]=False
        report.probability_up = meta.get("probability_up")
        report.metadata["probability_model"] = meta
        report.metadata["probability_models_by_horizon"] = meta.get("horizon_models", {})
        report.metadata["cross_market_latest"] = cross.iloc[-1].to_dict() if not cross.empty else {}
        snapshot = DecisionSnapshot.from_timestamps(symbol=report.symbol, market_timestamp=as_of, decision_timestamp=now or pd.Timestamp.now(tz="UTC"), data_available_at=as_of, model_version=str(meta.get("model_version") or meta.get("version") or "unknown"))
        report.metadata["decision_snapshot"] = {**snapshot.to_dict(), "snapshot_hash": snapshot.hash()}
        report.metadata["as_of"] = as_of_iso
        report.metadata["decision_mode"] = DECISION_MODE
        report.metadata["production_mode"] = DECISION_MODE == "production"
        report.metadata["evidence_usage"] = {
            "dual_quote": True,
            "cross_market": not cross.empty,
            "news": self.use_news,
            "orderbook": self.use_orderbook,
            "trade_flow": self.use_orderbook,
            "regime": True,
            "closed_bar_only": True,
        }
        report.metadata["quotes"] = {
            "USDT": float(usdt.close.iloc[-1]),
            "IRT_toman": float(irt.close.iloc[-1]),
            "USDTIRT": float(fx.close.iloc[-1]),
        }
        report.metadata["regime"] = {"label": report.regime}

        ai = {"status": "unavailable", "error": "disabled"}
        if self.use_ai:
            from ai_second_opinion import get_independent_ai_opinion
            # Independent AI receives raw/derived evidence only.  Crucially, this
            # packet contains history and cross-market context, but never bot scores,
            # model probabilities, final labels, or trade decisions.  All histories are
            # cut at the same point-in-time boundary so the challenger cannot see the future.
            history_window = 120
            def _history(frame):
                if frame is None or frame.empty:
                    return []
                view = frame[frame["date"] <= as_of].tail(history_window).copy()
                return view.to_dict("records")
            evidence = {
                "symbol": report.symbol,
                "market_snapshot": report.metadata["quotes"],
                "market_history": {
                    "local_irt": _history(irt),
                    "quote_usdt": _history(usdt),
                    "usdt_irt": _history(fx),
                },
                "cross_market_history": _history(cross),
                "source_metadata": {
                    "as_of": as_of_iso,
                    "decision_mode": DECISION_MODE,
                    "regime": report.regime,
                    "timeframe": "derived_from_input",
                },
                "news": [
                    f.metadata.get("news")
                    for f in getattr(report, "factors", [])
                    if isinstance(getattr(f, "metadata", None), dict) and f.metadata.get("news")
                ],
                "orderbook": [
                    f.metadata
                    for f in getattr(report, "factors", [])
                    if f.name in {"فشار عمق بازار", "جریان معاملات اخیر"}
                ],
                "as_of": as_of_iso,
                "input_closed_timestamp": str(input_closed_ts),
                "independence_contract": "raw_evidence_only_no_bot_result",
            }
            try:
                ai = get_independent_ai_opinion(report.symbol, evidence=evidence)
                ai["status"] = "success"
            except Exception as exc:
                # AI is a challenger, never the source of truth.  An unavailable
                # AI must become an explicit state and must not masquerade as HOLD.
                ai = {"status": "unavailable", "recommendation": None, "confidence_pct": 0,
                      "horizon": None, "error": str(exc)[:300]}

        self.last_decision = make_final_decision(report, ai, decision_mode=DECISION_MODE)
        signal = 1 if self.last_decision.label == "خرید" else -1 if self.last_decision.label == "فروش" else 0
        out = df.copy()
        out["signal"] = 0
        # Place the decision on the last CLOSED candle. PaperTrader may remove
        # a still-forming last row after this provider returns; the signal must
        # therefore already live on the previous closed row.
        if len(out):
            out.loc[out.index[-1], "signal"] = signal
        return out
