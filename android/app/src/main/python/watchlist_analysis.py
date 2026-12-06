"""End-to-end four-asset watchlist: AYAAR, configured silver ETF, BTC, ETH."""
import argparse,hashlib,os,math,time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from data_fetcher import fetch_tse_fund,fetch_tse_latest_quote,fetch_global_metal,fetch_usd_index,fetch_nobitex,fetch_nobitex_stats,fetch_nobitex_trades,fetch_crypto_ticker,fetch_usd_irr_proxy,fetch_usdt_irr_proxy,fetch_nobitex_dual_watchlist,generate_synthetic_data,build_cross_market_features,fetch_usd_irr_market_history,fetch_usdt_irt_intraday
from instrument_registry import resolve
from multi_factor import analyze_gold_silver_fund,analyze_crypto
from horizon import infer_timeframe_minutes
import trade_journal


def _fetch_crypto_history(asset, days_back=180):
    """Prefer Nobitex dual quotes; fall back to public Binance spot OHLCV without credentials."""
    from data_fetcher import fetch_nobitex_dual_quote, fetch_crypto
    asset = str(asset).upper().replace("/", "").strip()
    if asset not in {"BTC", "ETH"}:
        raise ValueError(f"Unsupported crypto asset: {asset}")
    try:
        market_data = fetch_nobitex_dual_quote(asset, resolution="60", days_back=int(days_back))
        required = {f"{asset}USDT", f"{asset}IRT"}
        if not required.issubset(market_data):
            raise ValueError(f"Nobitex dual quote incomplete: missing={sorted(required - set(market_data))}")
        if any(market_data[key] is None or market_data[key].empty for key in required):
            raise ValueError("Nobitex returned empty dual-quote history")
        return market_data, {"primary_provider":"Nobitex","fallback_used":False,"fallback_reason":None}
    except Exception as nobitex_error:
        limit = max(60, min(1000, int(days_back)))
        fallback = fetch_crypto(f"{asset}/USDT", exchange_id="binance", timeframe="1d", limit=limit)
        if fallback is None or fallback.empty:
            raise RuntimeError(
                f"Nobitex failed ({type(nobitex_error).__name__}: {nobitex_error}); "
                "Binance public fallback returned no candles"
            ) from nobitex_error
        fallback = fallback.copy()
        fallback.attrs.update({"provider":"Binance","source":"binance_public_rest","fallback_from":"Nobitex"})
        return {f"{asset}USDT":fallback}, {
            "primary_provider":"Binance","fallback_used":True,
            "fallback_reason":f"{type(nobitex_error).__name__}: {nobitex_error}"[:420],
        }


def _attach_probability(report, price_df, horizon_days, extra_features=None, cost_bps=None, *, research_fit=False, as_of=None):
    """Use read-only PIT-safe Champions by default; explicit research mode may train/persist candidates."""
    try:
        if getattr(report,"metadata",None) is None: report.metadata={}
        if as_of is not None:
            ts = pd.to_datetime(as_of, utc=True, errors="coerce")
        elif "date" in price_df.columns and len(price_df):
            ts = pd.to_datetime(price_df["date"].iloc[-1], utc=True, errors="coerce")
        else:
            ts = pd.NaT
        if pd.notna(ts):
            report.metadata["as_of"] = ts.isoformat()
        from runtime_config import DECISION_MODE
        from model_service import train_all_horizons, infer_all_horizons
        training_diagnostics = {}
        if research_fit:
            # Training is an explicit research action, never an implicit part of
            # a normal asset refresh or a historical point-in-time replay.
            if str(DECISION_MODE).lower() != "research":
                raise RuntimeError("research_fit_requires_TRADINGBOT_DECISION_MODE_research")
            if as_of is not None:
                raise RuntimeError("research_fit_forbidden_for_historical_as_of_replay")
            try:
                training_run = train_all_horizons(
                    report.symbol, price_df, extra_features=extra_features,
                    cost_bps=cost_bps, promote=True, dataset_label="explicit_asset_research",
                )
                training_errors = {
                    str(code): str(reason)
                    for code, reason in (training_run.get("horizon_errors") or {}).items()
                }
                training_results = training_run.get("results") or {}
                for code in ("SHORT", "MEDIUM", "LONG"):
                    item = training_results.get(code)
                    if item is None:
                        reason = training_errors.get(code, "model_not_generated_without_reported_reason")
                        training_diagnostics[code] = {
                            "promoted": False,
                            "candidate_version": "",
                            "oos_samples": 0,
                            "selection_auc": None,
                            "selection_brier_skill_score": None,
                            "error": reason,
                            "reasons": [reason],
                        }
                        continue
                    model_meta = item.get("model") or {}
                    promotion = item.get("promotion") or {}
                    training_diagnostics[str(code)] = {
                        "promoted": bool(promotion.get("promoted")),
                        "candidate_version": str(promotion.get("candidate_version") or model_meta.get("model_version") or ""),
                        "oos_samples": int(model_meta.get("oos_samples", 0) or 0),
                        "selection_auc": model_meta.get("selection_auc"),
                        "selection_brier_skill_score": model_meta.get("selection_brier_skill_score"),
                        "error": training_errors.get(str(code), ""),
                        "reasons": list(promotion.get("reasons") or ([training_errors[str(code)]] if str(code) in training_errors else [])),
                    }
                report.metadata["horizon_training_status"] = str(training_run.get("completion_status") or "unknown")
                report.metadata["horizon_training_candidate_count"] = int(training_run.get("candidate_count", len(training_results)) or 0)
                report.metadata["horizon_training_promoted_count"] = int(training_run.get("promoted_count", 0) or 0)
            except Exception as exc:
                training_diagnostics["all"] = {
                    "promoted": False,
                    "error": f"{type(exc).__name__}: {exc}"[:500],
                    "reasons": ["training_run_failed"],
                }
            report.metadata["horizon_training"] = training_diagnostics
            report.metadata["training_mode"] = "research_candidate_training_then_champion_inference"
            # Re-read only models actually promoted into the persistent registry.
            # Candidate predictions are never used directly for live decisions.
            try:
                all_meta = infer_all_horizons(
                    report.symbol, price_df, extra_features=extra_features,
                    allow_degraded=True, selected_horizon_days=horizon_days, as_of=None,
                )
            except Exception as exc:
                all_meta = {"horizon_models": {}, "horizon_errors": {"all": str(exc)}}
        else:
            try:
                all_meta = infer_all_horizons(
                    report.symbol, price_df, extra_features=extra_features,
                    allow_degraded=True, selected_horizon_days=horizon_days, as_of=as_of,
                )
            except Exception as exc:
                all_meta = {"horizon_models": {}, "horizon_errors": {"all": str(exc)}}
            report.metadata["training_mode"] = "champion_inference"
        report.metadata["decision_mode"] = str(DECISION_MODE).lower()
        report.metadata["probability_models_by_horizon"] = all_meta.get("horizon_models", {})
        merged_errors = dict(all_meta.get("horizon_errors") or {})
        training_errors = {
            str(code): str(reason)
            for code, reason in (locals().get("training_errors", {}) or {}).items()
        }
        for code, reason in training_errors.items():
            merged_errors[f"TRAINING_{code}"] = reason
        for code, diagnostic in training_diagnostics.items():
            if not diagnostic.get("promoted") and code not in training_errors:
                reasons = diagnostic.get("reasons") or [diagnostic.get("error") or "candidate_not_promoted"]
                merged_errors[f"TRAINING_{code}"] = "candidate_not_promoted: " + ", ".join(map(str, reasons))
        report.metadata["probability_horizon_errors"] = merged_errors
        selected_code = all_meta.get("selected_horizon")
        canonical=(all_meta.get("horizon_models") or {}).get(selected_code) or (all_meta.get("selected_horizon_model") or {}) or (all_meta.get("horizon_models") or {}).get("MEDIUM") or next(iter((all_meta.get("horizon_models") or {}).values()),{})
        if selected_code:
            report.metadata["selected_horizon"] = selected_code
        if not canonical:
            canonical={"probability_up":0.5,"probability_down":0.5,"fitted":False,"calibrated":False,"production_eligible":False,"degraded":True,"trained_in_live_path":False}
        raw_probability = canonical.get("probability_up")
        try:
            candidate_probability = float(raw_probability)
            valid_probability = (
                bool(canonical.get("fitted"))
                and bool(canonical.get("calibrated"))
                and math.isfinite(candidate_probability)
                and 0.0 <= candidate_probability <= 1.0
            )
        except (TypeError, ValueError, OverflowError):
            candidate_probability = None
            valid_probability = False
        # Only a fitted, calibrated, finite single-horizon model may influence
        # the final arbiter. Directional research remains available separately.
        report.probability_up = candidate_probability if valid_probability else None
        canonical["probability_status"] = (
            "calibrated" if valid_probability
            else "uncalibrated" if canonical.get("fitted")
            else "not_fitted"
        )
        report.metadata["probability_model"]=canonical
    except Exception as exc:
        report.probability_up = None
        report.metadata["probability_horizon_errors"] = {"all": f"{type(exc).__name__}: {exc}"[:300]}
        report.metadata["probability_model"]={"fitted":False,"calibrated":False,"probability_status":"unavailable","error":str(exc),"trained_in_live_path":False}

def _crypto_analysis_series(usdt_history, irt_history):
    """Return (analysis_series, local_quote_series, quote_code)."""
    if usdt_history is not None and not getattr(usdt_history, "empty", True):
        return usdt_history, irt_history, "USDT"
    if irt_history is not None and not getattr(irt_history, "empty", True):
        return irt_history, None, "IRT"
    raise ValueError("Neither USDT nor IRT crypto history is available")


def _cross_features_for_price(price_df,cross,asset):
    if cross is None or cross.empty: return None
    left=price_df[["date"]].copy(); left["date"]=pd.to_datetime(left["date"],utc=True,errors="coerce").astype("datetime64[ns, UTC]")
    right=cross.copy(); right["date"]=pd.to_datetime(right["date"],utc=True,errors="coerce").astype("datetime64[ns, UTC]")
    from data_integrity import tolerance_for_timeframe
    from runtime_config import CROSS_MARKET_MAX_AGE_MULTIPLIER
    timeframe = infer_timeframe_minutes(price_df.get("date", [])) or 1440
    out=pd.merge_asof(left.sort_values("date"),right.sort_values("date"),on="date",direction="backward",tolerance=pd.Timedelta(tolerance_for_timeframe(timeframe, multiplier=CROSS_MARKET_MAX_AGE_MULTIPLIER)))
    pref=asset.lower()+"_"
    return out[[c for c in out.columns if c!="date" and (c.startswith(pref) or c=="usdt_irt")]].reset_index(drop=True)


def _latest_crypto_quote(asset, fallback_price, provider="Nobitex", synthetic=False, fallback_timestamp=None):
    """Prefer a fresh exchange-timestamped quote; never promote fetch time to trade time."""
    import pandas as pd

    now = pd.Timestamp.now(tz="UTC")
    # Crypto trades continuously; a 24-hour window made yesterday's quote look live.
    max_age_seconds = 15 * 60
    max_future_skew_seconds = 5 * 60
    if synthetic:
        return float(fallback_price), {
            "provider": "Synthetic demo", "unit": "قیمت مصنوعی",
            "updated_at": now.isoformat(), "fetched_at": now.isoformat(),
            "is_live_quote": False, "day_change_pct": None, "timestamp_status": "synthetic",
        }

    errors = []
    nobitex_stats = None
    nobitex_raw_price = None
    nobitex_trade_at = None
    nobitex_age_seconds = None
    nobitex_timestamp_status = "unverified"

    # Retain the local-currency quote, but only call it live when its exchange
    # event timestamp is credible and within the accepted freshness window.
    try:
        nobitex_stats = fetch_nobitex_stats(str(asset).lower(), "rls")
        nobitex_raw_price = float(nobitex_stats.get("latest_price") or 0.0)
        if nobitex_raw_price <= 0:
            errors.append("Nobitex returned no positive quote")
            nobitex_raw_price = None
        else:
            try:
                trades = fetch_nobitex_trades(str(asset).upper() + "IRT")
                raw_trade_at = trades.get("last_trade_at")
                stamp = pd.to_datetime(raw_trade_at, utc=True, errors="coerce") if raw_trade_at else pd.NaT
                latest_trade_price = float(trades.get("latest_trade_price") or 0.0)
                if latest_trade_price > 0:
                    nobitex_raw_price = latest_trade_price
                if pd.notna(stamp):
                    age = (now - stamp).total_seconds()
                    if age < -max_future_skew_seconds:
                        errors.append(f"Nobitex trade timestamp is in the future by {abs(age):.0f}s")
                    else:
                        nobitex_trade_at = stamp.isoformat()
                        nobitex_age_seconds = max(0.0, age)
                        nobitex_timestamp_status = "verified" if age <= max_age_seconds else "stale"
                        if age > max_age_seconds:
                            errors.append(f"Nobitex trade timestamp is stale ({age:.0f}s)")
                else:
                    errors.append("Nobitex trade timestamp is missing or invalid")
            except Exception as exc:
                errors.append(f"Nobitex trade timestamp: {type(exc).__name__}: {exc}")

            if nobitex_timestamp_status == "verified":
                return nobitex_raw_price / 10.0, {
                    "provider": "Nobitex /market/stats", "unit": "تومان",
                    "updated_at": nobitex_trade_at, "last_trade_at": nobitex_trade_at,
                    "fetched_at": now.isoformat(), "age_seconds": nobitex_age_seconds,
                    "timestamp_source": "Nobitex /v2/trades",
                    "timestamp_status": "verified", "is_live_quote": True,
                    "day_change_pct": float(nobitex_stats.get("day_change_pct") or 0.0),
                    "day_low": float(nobitex_stats.get("day_low") or 0.0) / 10.0,
                    "day_high": float(nobitex_stats.get("day_high") or 0.0) / 10.0,
                    "fallback_reason": None,
                    "conversion_note": "Nobitex quote currency RLS (rial) divided by 10 to display toman",
                }
    except Exception as exc:
        errors.append(f"Nobitex: {type(exc).__name__}: {exc}")

    # Binance is a fallback only when both price and exchange event time are
    # valid. A request/response timestamp is not a substitute for last trade time.
    try:
        ticker = fetch_crypto_ticker(f"{asset}/USDT", "binance")
        binance_price = float(ticker.get("price") or 0.0)
        stamp = pd.to_datetime(ticker.get("last_trade_at"), utc=True, errors="coerce")
        if binance_price <= 0:
            errors.append("Binance returned no positive ticker price")
        elif pd.isna(stamp):
            errors.append("Binance ticker has no valid exchange trade timestamp")
        else:
            age = (now - stamp).total_seconds()
            if age < -max_future_skew_seconds:
                errors.append(f"Binance trade timestamp is in the future by {abs(age):.0f}s")
            elif age > max_age_seconds:
                errors.append(f"Binance ticker timestamp is stale ({age:.0f}s)")
            else:
                age_seconds = max(0.0, age)
                return binance_price, {
                    "provider": ticker.get("provider", "Binance public ticker"),
                    "unit": "USDT", "updated_at": stamp.isoformat(),
                    "last_trade_at": stamp.isoformat(), "fetched_at": now.isoformat(),
                    "age_seconds": age_seconds,
                    "timestamp_source": ticker.get("timestamp_source", "exchange trade timestamp"),
                    "timestamp_status": "verified", "is_live_quote": True,
                    "day_change_pct": None,
                    "fallback_reason": " | ".join(errors)[:420] or None,
                }
    except Exception as exc:
        errors.append(f"Binance: {type(exc).__name__}: {exc}")

    # If both live sources are absent/stale, preserve the usable Nobitex
    # nominal quote in Toman, but expose that it is not live.
    if nobitex_raw_price is not None:
        return nobitex_raw_price / 10.0, {
            "provider": "Nobitex /market/stats", "unit": "تومان",
            "updated_at": nobitex_trade_at, "last_trade_at": nobitex_trade_at,
            "fetched_at": now.isoformat(), "age_seconds": nobitex_age_seconds,
            "timestamp_source": "Nobitex /v2/trades",
            "timestamp_status": nobitex_timestamp_status,
            "is_live_quote": False,
            "day_change_pct": float(nobitex_stats.get("day_change_pct") or 0.0),
            "day_low": float(nobitex_stats.get("day_low") or 0.0) / 10.0,
            "day_high": float(nobitex_stats.get("day_high") or 0.0) / 10.0,
            "fallback_reason": " | ".join(errors)[:420],
            "conversion_note": "Nobitex quote currency RLS (rial) divided by 10 to display toman",
        }

    stamp = pd.to_datetime(fallback_timestamp, utc=True, errors="coerce")
    age_seconds = max(0.0, (now - stamp).total_seconds()) if pd.notna(stamp) else None
    return float(fallback_price), {
        "provider": str(provider) + " historical candle",
        "unit": "تومان" if str(provider).lower().startswith("nobitex") else "USDT",
        "updated_at": stamp.isoformat() if pd.notna(stamp) else None,
        "last_trade_at": None, "fetched_at": now.isoformat(), "age_seconds": age_seconds,
        "timestamp_source": "historical_candle" if pd.notna(stamp) else "unknown",
        "timestamp_status": "historical" if pd.notna(stamp) else "unverified",
        "is_live_quote": False, "day_change_pct": None,
        "fallback_reason": " | ".join(errors)[:420],
    }


def _tsetmc_price_quote(frame, symbol=None):
    import pandas as pd
    last = frame.iloc[-1]
    fallback_price = float(pd.to_numeric(last.get("close"), errors="coerce") or 0.0)
    trade_at = pd.to_datetime(last.get("last_trade_at"), utc=True, errors="coerce")
    updated = trade_at
    if pd.isna(updated):
        day = pd.to_datetime(last.get("date"), utc=True, errors="coerce")
        updated = day if pd.notna(day) else pd.NaT
    age = max(0.0, (pd.Timestamp.now(tz="UTC") - updated).total_seconds()) if pd.notna(updated) else None
    fallback = {
        "provider": "TSETMC · آخرین تاریخچه",
        "unit": "ریال",
        "updated_at": updated.isoformat() if pd.notna(updated) else None,
        "last_trade_at": trade_at.isoformat() if pd.notna(trade_at) else None,
        "last_trade_time": str(last.get("last_trade_time") or ""),
        "age_seconds": age,
        "timestamp_status": "verified" if pd.notna(trade_at) else ("historical" if pd.notna(updated) else "unverified"),
        "timestamp_source": "TSETMC daily trade timestamp" if pd.notna(trade_at) else "historical candle date",
        "is_live_quote": bool(age is not None and age <= 6 * 3600 and pd.notna(trade_at)),
        "day_change_pct": None,
        "fallback_reason": None,
    }
    if symbol:
        try:
            quote = fetch_tse_latest_quote(symbol)
            price = float(quote.get("price") or 0.0)
            if price > 0:
                quote_trade_at = pd.to_datetime(quote.get("last_trade_at"), utc=True, errors="coerce")
                quote_age = quote.get("age_seconds")
                verified = pd.notna(quote_trade_at)
                return price, {
                    **quote,
                    "provider": quote.get("provider", "TSETMC /ClosingPrice/GetClosingPriceInfo"),
                    "unit": "ریال",
                    "last_trade_at": quote_trade_at.isoformat() if verified else None,
                    "timestamp_status": "verified" if verified else "unverified",
                    "timestamp_source": "TSETMC /ClosingPrice/GetClosingPriceInfo",
                    "is_live_quote": bool(verified and quote_age is not None and float(quote_age) <= 6 * 3600),
                }
        except Exception as exc:
            fallback["fallback_reason"] = f"{type(exc).__name__}: {exc}"[:360]
    return fallback_price, fallback


def _fund_analysis_reference(fund_frame, price_quote=None, *, now=None):
    """Choose a point-in-time cutoff from a verified fresh TSETMC trade.

    If no trustworthy live quote exists, fall back to the maximum valid
    historical trade/candle timestamp. Never use an unverified quote or the
    final DataFrame row as an implicit clock.
    """
    from market_quality import FUTURE_TIMESTAMP_TOLERANCE_SECONDS

    clock = pd.to_datetime(
        now if now is not None else pd.Timestamp.now(tz="UTC"),
        utc=True, errors="coerce",
    )
    if pd.isna(clock):
        raise ValueError("Cannot establish a valid UTC decision clock")

    quote = price_quote if isinstance(price_quote, dict) else {}
    quote_status = str(quote.get("timestamp_status") or "").lower()
    quote_is_live = quote.get("is_live_quote") is True
    quote_stamp = pd.to_datetime(
        quote.get("last_trade_at"), utc=True, errors="coerce"
    )
    if (
        quote_is_live
        and quote_status in {"verified", "valid", "within_clock_skew_tolerance"}
        and pd.notna(quote_stamp)
    ):
        quote_age = (clock - quote_stamp).total_seconds()
        if (
            -float(FUTURE_TIMESTAMP_TOLERANCE_SECONDS)
            <= quote_age
            <= 6 * 3600
        ):
            return min(quote_stamp, clock), "verified_tsetmc_trade_quote"

    if fund_frame is None or getattr(fund_frame, "empty", True):
        raise ValueError("No historical fund data is available for a safe time cutoff")

    if "last_trade_at" in fund_frame.columns:
        trade_times = pd.to_datetime(
            fund_frame["last_trade_at"], utc=True, errors="coerce"
        ).dropna()
        trade_times = trade_times[
            trade_times <= clock + pd.Timedelta(
                seconds=FUTURE_TIMESTAMP_TOLERANCE_SECONDS
            )
        ]
        if not trade_times.empty:
            return min(trade_times.max(), clock), "historical_tsetmc_trade_history"

    if "date" in fund_frame.columns:
        candle_times = pd.to_datetime(
            fund_frame["date"], utc=True, errors="coerce"
        ).dropna()
        candle_times = candle_times[
            candle_times <= clock + pd.Timedelta(
                seconds=FUTURE_TIMESTAMP_TOLERANCE_SECONDS
            )
        ]
        if not candle_times.empty:
            return min(candle_times.max(), clock), "historical_candle_fallback"

    raise ValueError("No valid non-future TSETMC timestamp is available")



def _point_in_time_frame(frame, as_of, *, source_name="source"):
    """Keep only observations knowable at the asset's decision cutoff.

    Prefer a TSETMC last-trade event timestamp when present. Its daily candle
    date is midnight and is not precise enough to determine whether the trade
    was known at an intraday decision cutoff. Daily bars without an event time
    are conservatively withheld for the cutoff day because the date alone does
    not say when that day's close became observable.
    """
    import pandas as pd

    if frame is None:
        return None, {
            "source": source_name, "status": "unavailable",
            "source_rows": 0, "included_rows": 0,
            "future_rows_excluded": 0, "invalid_timestamp_rows_excluded": 0,
            "unverified_same_day_rows_excluded": 0,
        }
    if not isinstance(frame, pd.DataFrame):
        try:
            source_rows = int(len(frame))
        except Exception:
            source_rows = 0
        return None, {
            "source": source_name, "status": "rejected_invalid_frame_type",
            "source_rows": source_rows, "included_rows": 0,
            "future_rows_excluded": 0,
            "invalid_timestamp_rows_excluded": source_rows,
            "unverified_same_day_rows_excluded": 0,
        }

    source_rows = int(len(frame))
    cutoff = pd.to_datetime(as_of, utc=True, errors="coerce")
    if pd.isna(cutoff):
        raise ValueError(f"{source_name} cannot be aligned without a valid UTC as_of")
    if frame.empty:
        return frame.copy(), {
            "source": source_name, "status": "empty_source",
            "reference_timestamp": cutoff.isoformat(),
            "source_rows": 0, "included_rows": 0,
            "future_rows_excluded": 0, "invalid_timestamp_rows_excluded": 0,
            "unverified_same_day_rows_excluded": 0,
        }
    if "date" not in frame.columns:
        return None, {
            "source": source_name, "status": "rejected_missing_timestamp",
            "reference_timestamp": cutoff.isoformat(),
            "source_rows": source_rows, "included_rows": 0,
            "future_rows_excluded": 0,
            "invalid_timestamp_rows_excluded": source_rows,
            "unverified_same_day_rows_excluded": 0,
        }

    date_times = pd.to_datetime(frame["date"], utc=True, errors="coerce")
    event_times = date_times.copy()
    has_reported_trade_time = pd.Series(False, index=frame.index, dtype=bool)
    timestamp_column = "date"
    if "last_trade_at" in frame.columns:
        raw_trade_times = frame["last_trade_at"]
        has_reported_trade_time = (
            raw_trade_times.notna()
            & raw_trade_times.astype(str).str.strip().ne("")
        )
        parsed_trade_times = pd.to_datetime(raw_trade_times, utc=True, errors="coerce")
        # A malformed explicit event timestamp is invalid; do not silently use midnight.
        event_times.loc[has_reported_trade_time] = parsed_trade_times.loc[
            has_reported_trade_time
        ]
        timestamp_column = "last_trade_at_or_date"

    # Provider daily OHLCV bars are commonly labelled at midnight even though
    # their close is only known at the end of the session. A date-only bar from
    # the current UTC day must therefore be excluded unless an explicit event
    # timestamp proves that it was already available at the cutoff.
    observed_dates = date_times.dropna().sort_values()
    deltas = observed_dates.diff().dt.total_seconds().dropna()
    median_interval = float(deltas.median()) if not deltas.empty else None
    single_midnight_bar = bool(
        len(observed_dates) == 1
        and observed_dates.iloc[0].hour == 0
        and observed_dates.iloc[0].minute == 0
    )
    daily_cadence = bool(
        (median_interval is not None and median_interval >= 20 * 3600)
        or single_midnight_bar
    )
    unverified_same_day = pd.Series(False, index=frame.index, dtype=bool)
    if daily_cadence:
        unverified_same_day = (
            ~has_reported_trade_time
            & date_times.notna()
            & (date_times >= cutoff.normalize())
            & (date_times < cutoff.normalize() + pd.Timedelta(days=1))
        )

    valid_timestamp = event_times.notna()
    future = valid_timestamp & (event_times > cutoff)
    keep = valid_timestamp & ~future & ~unverified_same_day
    aligned = frame.loc[keep].copy()
    aligned.attrs = dict(getattr(frame, "attrs", {}) or {})
    included_times = event_times.loc[keep]
    diagnostic = {
        "source": source_name,
        "status": "aligned" if not aligned.empty else "empty_after_cutoff",
        "reference_timestamp": cutoff.isoformat(),
        "timestamp_column": timestamp_column,
        "daily_cadence_detected": daily_cadence,
        "median_interval_seconds": median_interval,
        "source_rows": source_rows,
        "included_rows": int(len(aligned)),
        "future_rows_excluded": int(future.sum()),
        "invalid_timestamp_rows_excluded": int((~valid_timestamp).sum()),
        "unverified_same_day_rows_excluded": int(unverified_same_day.sum()),
        "latest_included_timestamp": (
            included_times.max().isoformat() if not included_times.empty else None
        ),
    }
    aligned.attrs["point_in_time_alignment"] = diagnostic
    return (aligned if not aligned.empty else None), diagnostic

def _point_in_time_sources(as_of, **sources):
    """Align independently fetched frames to one immutable decision time."""
    aligned, diagnostics = {}, {}
    for name, frame in sources.items():
        aligned[name], diagnostics[name] = _point_in_time_frame(
            frame, as_of, source_name=name
        )
    return aligned, {
        "reference_timestamp": pd.to_datetime(as_of, utc=True, errors="coerce").isoformat(),
        "sources": diagnostics,
        "policy": "strict_event_timestamp_at_or_before_decision_cutoff",
    }

def _web_result_sentiment(item):
    from news_analyzer import score_text_sentiment
    score=float(score_text_sentiment(f"{item.get('title','')} {item.get('description','')}"))
    try:
        import pandas as pd
        stamp=pd.to_datetime(item.get("published_at"),utc=True,errors="coerce")
        if pd.notna(stamp):
            age=max(0.0,(pd.Timestamp.now(tz="UTC")-stamp).total_seconds()/3600.0)
            score*=0.5**(age/48.0)
    except Exception:
        pass
    return max(-1.0,min(1.0,score))


def _build_internal_research_signal(report, web_research=None, *, data_quality=None,
                                  price_age_seconds=None, price_timestamp_status=None):
    """Build a source-attributed research stance; this is not a calibrated probability."""
    chart_values, news_values, evidence_components = [], [], []
    minimum_component_quality = 0.35
    for factor in list(getattr(report, "factors", []) or []):
        name = str(getattr(factor, "name", "عامل"))
        normalized_name = name.lower()
        meta = getattr(factor, "metadata", {}) or {}
        quality = max(0.0, min(1.0, float(meta.get("quality", 0.75) or 0.0)))
        raw_weight = max(0.0, float(getattr(factor, "weight", 0.0) or 0.0))
        if raw_weight <= 0:
            continue
        effective_weight = raw_weight * quality
        score = max(-1.0, min(1.0, float(getattr(factor, "score", 0.0) or 0.0)))
        is_news = any(token in normalized_name for token in ("خبر", "اخبار", "news"))
        eligible = quality >= minimum_component_quality and effective_weight > 0
        if eligible:
            (news_values if is_news else chart_values).append((score, effective_weight))

        report_meta = getattr(report, "metadata", {}) or {}
        source_map = report_meta.get("data_sources") or {}
        crypto_source = report_meta.get("data_source") or {}
        symbol_upper = str(getattr(report, "symbol", "")).upper()
        if is_news:
            default_provider = "ماژول تحلیل خبر · فیدهای RSS"
        elif "BTC" in symbol_upper or "ETH" in symbol_upper:
            normalized = name.casefold()
            if "عمق بازار" in normalized or "جریان معاملات" in normalized:
                default_provider = "Nobitex · order book / recent trades"
            elif "واگرایی" in normalized or "تتر" in normalized:
                default_provider = str(source_map.get("usdt_irt_intraday") or source_map.get("usdt_irt_daily_reference") or "منبع نرخ تتر/تومان ثبت‌شده")
            else:
                default_provider = str(source_map.get("crypto_history") or crypto_source.get("primary_provider") or "منبع کندل ثبت‌شده برای دارایی")
        else:
            normalized = name.casefold()
            if "فلز جهانی" in normalized or "قدرت نسبی صندوق" in normalized:
                default_provider = str(source_map.get("global_metal") or "منبع فلز جهانی ثبت‌نشده")
            elif "قدرت دلار" in normalized or "dxy" in normalized:
                default_provider = str(source_map.get("usd_index") or "منبع شاخص دلار ثبت‌نشده")
            elif "دلار آزاد" in normalized:
                default_provider = str(source_map.get("usd_free_market_irt") or "منبع دلار آزاد ثبت‌نشده")
            elif "تتر" in normalized or "usdt" in normalized:
                default_provider = str(source_map.get("usdt_irt") or "منبع تتر/تومان ثبت‌نشده")
            else:
                default_provider = str(source_map.get("fund") or "منبع تاریخچهٔ دارایی")
        evidence_components.append({
            "name": name, "kind": "news" if is_news else "chart",
            "score": round(score, 4), "raw_weight": round(raw_weight, 4),
            "quality": round(quality, 4),
            "effective_weight": round(effective_weight if eligible else 0.0, 4),
            "included_in_score": bool(eligible),
            "exclusion_reason": None if eligible else "component_quality_below_0.35",
            "provider": str(meta.get("provider") or meta.get("source") or default_provider),
            "source": str(meta.get("source") or meta.get("data_source") or ""),
            "detail": str(getattr(factor, "detail", "") or "")[:500],
        })

    def weighted(items):
        total = sum(weight for _, weight in items)
        return sum(score * weight for score, weight in items) / total if total else None

    chart_score, news_score = weighted(chart_values), weighted(news_values)
    research = web_research if isinstance(web_research, dict) else {}
    requested_asset = str(getattr(report, "symbol", "") or "")
    web_asset = str(research.get("asset") or "")
    web_matches_asset = bool(web_asset and (
        web_asset.lower() in requested_asset.lower() or requested_asset.lower() in web_asset.lower()
    ))
    target_key = (
        "btc" if "btc" in requested_asset.casefold() else
        "eth" if "eth" in requested_asset.casefold() else
        "silver" if "silver" in requested_asset.casefold() or "سیلور" in requested_asset or "نقره" in requested_asset else
        "gold"
    )
    try:
        from news_analyzer import is_market_economic_news
        web_items = [
            item for item in (research.get("results") or [])[:20]
            if web_matches_asset and isinstance(item, dict)
            and is_market_economic_news(
                item.get("title", ""), item.get("description", ""), target=target_key
            )
        ]
    except Exception:
        web_items = []
    web_scores, web_evidence = [], []
    for item in web_items:
        if not isinstance(item, dict):
            continue
        try:
            sentiment = _web_result_sentiment(item)
        except Exception:
            continue
        web_scores.append(sentiment)
        web_evidence.append({
            "title": str(item.get("title") or "")[:260],
            "source": str(item.get("source") or item.get("domain") or "وب"),
            "url": str(item.get("url") or ""),
            "published_at": str(item.get("published_at") or ""),
            "sentiment": round(float(sentiment), 4),
        })
    web_score = sum(web_scores) / len(web_scores) if web_scores else None

    available, coverage = [], 0.0
    for score, weight in ((chart_score, 0.60), (news_score, 0.25), (web_score, 0.15)):
        if score is not None:
            available.append((score, weight))
            coverage += weight
    total = sum(weight for _, weight in available)
    combined = sum(score * weight for score, weight in available) / total if total else 0.0
    quality = float(data_quality if data_quality is not None else getattr(report, "data_quality", 0.0) or 0.0)
    limitations = []
    if chart_score is None: limitations.append("chart_evidence_unavailable_or_low_quality")
    if news_score is None: limitations.append("news_unavailable_or_low_quality")
    if web_score is None: limitations.append("web_unavailable_or_asset_mismatch")
    minimum_coverage = 0.75
    if coverage < minimum_coverage: limitations.append("partial_evidence_coverage")
    if price_age_seconds is not None and price_age_seconds > 24 * 3600:
        limitations.append("market_price_older_than_24_hours")
    if price_timestamp_status == "unverified":
        limitations.append("quote_timestamp_unverified")
    # Missing optional news/web must not silence a valid chart-based assessment.
    # Instead, it reduces the displayed evidence confidence. Only stale/unverified
    # quotes or missing/poor core chart quality suppress a directional stance.
    blocked = (
        chart_score is None or quality < 0.50
        or "market_price_older_than_24_hours" in limitations
        or "quote_timestamp_unverified" in limitations
    )
    recommendation = "WAIT" if blocked else (
        "BUY" if combined >= 0.12 else "SELL" if combined <= -0.12 else "WAIT"
    )
    labels = {
        "BUY": "تمایل صعودی · تحلیل شواهد موجود",
        "SELL": "تمایل نزولی · تحلیل شواهد موجود",
        "WAIT": "خنثی یا متعارض · شواهد موجود",
    }
    signal_scope = "multi_source_context" if coverage >= minimum_coverage else (
        "chart_led_partial_context" if chart_score is not None else "insufficient_core_evidence"
    )
    if recommendation in {"BUY", "SELL"} and coverage < minimum_coverage:
        labels[recommendation] = (
            "تمایل صعودی محدود · پوشش پژوهش ناقص"
            if recommendation == "BUY"
            else "تمایل نزولی محدود · پوشش پژوهش ناقص"
        )
    directional_strength = abs(float(combined)) * 100.0
    evidence_confidence = max(0.0, min(1.0, quality)) * coverage * 100.0
    return {
        "recommendation": recommendation, "label": labels[recommendation],
        "score": round(float(combined), 4),
        "evidence_strength_pct": round(directional_strength * coverage, 1),
        "directional_strength_pct": round(directional_strength, 1),
        "evidence_confidence_pct": round(evidence_confidence, 1),
        "signal_scope": signal_scope,
        "is_probability": False,
        "chart_score": None if chart_score is None else round(float(chart_score), 4),
        "news_score": None if news_score is None else round(float(news_score), 4),
        "web_score": None if web_score is None else round(float(web_score), 4),
        "evidence_coverage": round(coverage, 2),
        "minimum_directional_coverage": minimum_coverage,  # legacy display field; not a blocking gate
        "full_context_coverage_target": minimum_coverage,
        "minimum_component_quality": minimum_component_quality,
        "data_quality": round(max(0.0, min(1.0, quality)), 3),
        "limitations": limitations,
        "method": "chart 60% · news 25% · asset-specific web 15%; components below quality 0.35 excluded; available evidence renormalized; a valid chart can produce a qualified directional stance when optional sources are missing; 75% is the full-context target, not a hard gate",
        "evidence_components": evidence_components,
        "web_asset": web_asset if web_matches_asset else None,
        "web_evidence": web_evidence,
    }


def _attach_source_quality(report, market=None, **sources):
    """Attach fail-closed source quality, including point-in-time timestamp validity."""
    import pandas as pd
    if getattr(report, "metadata", None) is None:
        report.metadata = {}

    from market_quality import (
        evaluate_ohlcv_quality,
        FUTURE_TIMESTAMP_TOLERANCE_SECONDS,
    )
    from runtime_config import MIN_DATA_QUALITY
    qualities = []
    quality_map = {}
    explicit_market = str(market).lower() if market else None
    reference = pd.to_datetime(
        report.metadata.get("as_of"), utc=True, errors="coerce"
    ) if report.metadata.get("as_of") else pd.NaT
    if pd.isna(reference):
        reference = pd.Timestamp.now(tz="UTC")

    for name, df in sources.items():
        q = 1.0
        last_ts = None
        age_seconds = None
        error = None
        timestamp_status = "not_timestamped"
        future_skew_seconds = 0.0
        ohlcv_quality = None
        try:
            if df is None or len(df) == 0:
                q = 0.0
                error = "empty_source"
                timestamp_status = "empty"
            else:
                has_date = "date" in df.columns
                ts = (
                    pd.to_datetime(df["date"], utc=True, errors="coerce").dropna()
                    if has_date else pd.Series(dtype="datetime64[ns, UTC]")
                )
                latest_ts = ts.max() if not ts.empty else None
                if latest_ts is not None:
                    last_ts = latest_ts.isoformat()
                    future_skew_seconds = max(
                        0.0, (latest_ts - reference).total_seconds()
                    )
                    if future_skew_seconds > FUTURE_TIMESTAMP_TOLERANCE_SECONDS:
                        q = 0.0
                        timestamp_status = "future_dated"
                        error = "future_timestamp_after_reference"
                    elif future_skew_seconds > 0:
                        timestamp_status = "within_clock_skew_tolerance"
                    else:
                        timestamp_status = "valid"
                elif has_date:
                    q = 0.0
                    timestamp_status = "invalid_timestamp"
                    error = "no_valid_source_timestamp"

                if all(c in df.columns for c in ["date", "open", "high", "low", "close", "volume"]):
                    mkt = explicit_market or (
                        "nobitex" if "irt" in name.lower() or "usdt" in name.lower() else "tse"
                    )
                    evaluated = evaluate_ohlcv_quality(
                        df, market=mkt, as_of=report.metadata.get("as_of")
                    )
                    ohlcv_quality = evaluated.as_dict()
                    q = min(q, float(evaluated.score))
                    if getattr(evaluated, "timestamp_status", None) == "future_dated":
                        q = 0.0
                        timestamp_status = "future_dated"
                        error = "future_timestamp_after_reference"
                elif has_date and latest_ts is not None and timestamp_status != "future_dated":
                    age_hours = max(
                        0.0, (reference - latest_ts).total_seconds() / 3600.0
                    )
                    if age_hours > 168:
                        q = min(q, 0.7)
                    elif age_hours > 72:
                        q = min(q, 0.85)

                if last_ts and timestamp_status != "future_dated":
                    age_seconds = max(
                        0.0,
                        (reference - pd.to_datetime(last_ts, utc=True)).total_seconds(),
                    )
        except Exception as exc:
            q = 0.0
            error = f"{type(exc).__name__}: {exc}"

        freshness_score = (
            0.0 if timestamp_status == "future_dated"
            else max(0.0, min(1.0, 1.0 - (
                age_seconds / 604800.0 if age_seconds is not None else 1.0
            )))
        )
        quality_map[name] = {
            "quality": round(max(0.0, min(1.0, q)), 3),
            "quality_method": (
                "ohlcv_quality_components" if ohlcv_quality is not None
                else "timestamp_age_heuristic" if last_ts is not None
                else "non_timestamped_source"
            ),
            "last_timestamp": last_ts,
            "age_seconds": age_seconds,
            "timestamp_status": timestamp_status,
            "future_skew_seconds": round(future_skew_seconds, 3),
            "freshness_score": round(freshness_score, 3),
            "ohlcv_quality": ohlcv_quality,
            "error": error,
        }
        qualities.append(max(0.0, min(1.0, q)))

    source_quality = float(sum(qualities) / len(qualities)) if qualities else 0.0
    original_report_quality = float(getattr(report, "data_quality", 0.0) or 0.0)
    final_quality = min(original_report_quality, source_quality)
    report.data_quality = final_quality

    ordered_sources = sorted(
        quality_map.items(), key=lambda item: float(item[1].get("quality", 0.0))
    )
    summary = {
        "reference_timestamp": reference.isoformat(),
        "source_count": len(quality_map),
        "mean_source_quality": round(source_quality, 3),
        "lowest_quality_source": ordered_sources[0][0] if ordered_sources else None,
        "low_quality_sources": [
            name for name, item in quality_map.items()
            if float(item.get("quality", 0.0)) < MIN_DATA_QUALITY
        ],
        "future_dated_sources": [
            name for name, item in quality_map.items()
            if item.get("timestamp_status") == "future_dated"
        ],
        "empty_sources": [
            name for name, item in quality_map.items()
            if item.get("timestamp_status") == "empty"
        ],
        "quality_aggregation": "unweighted_mean_of_configured_sources",
    }
    report.metadata["source_quality"] = quality_map
    report.metadata["source_quality_summary"] = summary
    report.metadata["data_quality_gate"] = {
        "value": round(final_quality, 3),
        "original_report_quality": round(original_report_quality, 3),
        "mean_source_quality": round(source_quality, 3),
        "minimum_required": MIN_DATA_QUALITY,
        "passed": bool(final_quality >= MIN_DATA_QUALITY),
        "blocking_sources": summary["low_quality_sources"],
    }

def _seed(symbol):
    return int.from_bytes(hashlib.sha256(symbol.encode("utf-8")).digest()[:4], "big") % 1000
def _history_for_journal(symbol,use_synthetic):
    if use_synthetic:return generate_synthetic_data(90,_seed(symbol))
    spec=resolve(str(symbol))
    if spec.instrument_id == "AYAR_TSETMC":
        return fetch_tse_fund(spec.symbol)
    if spec.instrument_id == "SILVER_NOVA":
        from commodity_provider import fetch_silver
        return fetch_silver(spec.symbol)
    return fetch_nobitex(spec.symbol,days_back=60)
def _current_price_for_journal(symbol,use_synthetic):
    if use_synthetic:return float(generate_synthetic_data(10,_seed(symbol))["close"].iloc[-1])
    spec=resolve(str(symbol))
    if spec.instrument_id == "AYAR_TSETMC":
        return float(fetch_tse_fund(spec.symbol)["close"].iloc[-1])
    if spec.instrument_id == "SILVER_NOVA":
        from commodity_provider import fetch_silver
        return float(fetch_silver(spec.symbol)["close"].iloc[-1])
    return float(fetch_nobitex(spec.symbol)["close"].iloc[-1])
def _ai_evidence(report, extra=None, price_df=None, cross_df=None):
    """Build a strictly independent second-opinion evidence packet.

    Internal probabilities, scores, model health, risk gates and recommendations are
    deliberately omitted so Gemini cannot anchor on the bot's own answer.
    """
    meta=getattr(report,"metadata",{}) or {}
    raw_sources={}
    for name, item in (meta.get("source_quality",{}) or {}).items():
        raw_sources[name]={k:item.get(k) for k in ("last_timestamp","age_seconds") if k in item}
    raw_news=[]
    for f in getattr(report,"factors",[]) or []:
        news=(getattr(f,"metadata",{}) or {}).get("news")
        if isinstance(news,dict):
            raw_news.extend(news.get("articles") or news.get("headlines") or [])
        elif isinstance(news,list):
            raw_news.extend(news)
    web_payload = meta.get("web_research") or {}
    if isinstance(web_payload, dict):
        for item in (web_payload.get("results") or [])[:20]:
            if isinstance(item, dict):
                raw_news.append({
                    "title": item.get("title", ""),
                    "description": item.get("description", ""),
                    "published_at": item.get("published_at"),
                    "source": item.get("source", "Firecrawl web search"),
                    "url": item.get("url", ""),
                    "research_type": "web_search",
                })
    target_text = str(report.symbol or "").casefold()
    target_key = (
        "btc" if "btc" in target_text else
        "eth" if "eth" in target_text else
        "silver" if "silver" in target_text or "سیلور" in target_text or "نقره" in target_text else
        "gold"
    )
    try:
        from news_analyzer import is_market_economic_news
        raw_news = [
            item for item in raw_news
            if isinstance(item, dict) and is_market_economic_news(
                item.get("title", ""), item.get("description", ""), target=target_key
            )
        ]
    except Exception:
        raw_news = []

    packet = {
        "symbol": report.symbol,
        "market_snapshot": extra or meta.get("evidence_snapshot",{}),
        "news": raw_news[:200],
        "source_metadata": raw_sources,
        "as_of": meta.get("as_of"),
        "independence_contract": {
            "forbidden_inputs": ["model probabilities","bot score","bot recommendation","trade quality","risk gate","expected return from bot"]
        },
        "provenance": {"as_of": meta.get("as_of"), "source_quality": raw_sources},
    }
    if price_df is not None and not price_df.empty:
        cols=[c for c in ("date","open","high","low","close","volume") if c in price_df.columns]
        history=price_df[cols].copy().tail(168)
        if "date" in history:
            history["date"]=pd.to_datetime(history["date"],utc=True,errors="coerce").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        if "close" in history.columns:
            history["return_1"] = pd.to_numeric(history["close"],errors="coerce").pct_change()
            history["range_pct"] = (pd.to_numeric(history.get("high"),errors="coerce")/pd.to_numeric(history.get("low"),errors="coerce")-1) if "high" in history and "low" in history else None
            history["realized_vol_20"] = pd.to_numeric(history["close"],errors="coerce").pct_change().rolling(20).std()
        packet["market_history"] = history.replace([float("inf"),float("-inf")],pd.NA).tail(168).to_dict("records")
    if cross_df is not None and not cross_df.empty:
        keep=[c for c in cross_df.columns if c == "date" or c.startswith(report.symbol.split("/")[0].lower()+"_") or c == "usdt_irt" or c.startswith("quote_") or "premium" in c]
        packet["cross_market_history"] = cross_df[keep].tail(120).to_dict("records") if keep else cross_df.tail(120).to_dict("records")
    return packet

def _fetch_silver(symbol):
    from commodity_provider import fetch_silver
    return fetch_silver(symbol)


def _required_asset_key(symbol):
    """Map a report symbol to one exact required watchlist identity.

    Crypto provider suffixes are allowed only after an exact BTC/ETH base token.
    Fund labels may carry a descriptive suffix, but substring lookalikes are rejected.
    """
    value = str(symbol or "").strip()
    upper = value.upper()
    if upper == "BTC" or upper.startswith("BTC/"):
        return "BTC"
    if upper == "ETH" or upper.startswith("ETH/"):
        return "ETH"
    if value == "عیار" or value.startswith("عیار "):
        return "عیار"
    if value == "سیلور" or value.startswith("سیلور "):
        return "سیلور"
    return None


def validate_required_assets(reports, *, required_symbols=("عیار", "سیلور", "BTC", "ETH")):
    """Fail closed unless each required instrument appears exactly once."""
    pairs = list(reports or [])
    symbols = []
    counts = {}
    unknown_symbols = []
    valid_reports = True

    for item in pairs:
        report = item[0] if isinstance(item, (tuple, list)) and item else None
        if report is None:
            valid_reports = False
            symbols.append("")
            unknown_symbols.append("")
            continue
        symbol = str(getattr(report, "symbol", "") or "").strip()
        symbols.append(symbol.upper())
        key = _required_asset_key(symbol)
        if key is None:
            unknown_symbols.append(symbol)
            continue
        counts[key] = counts.get(key, 0) + 1

    required = [
        (str(name), _required_asset_key(name) or str(name).strip().upper())
        for name in required_symbols
    ]
    missing = [name for name, key in required if counts.get(key, 0) == 0]
    duplicates = {
        key: count for key, count in sorted(counts.items()) if count > 1
    }
    ok = (
        len(pairs) == len(required)
        and valid_reports
        and not missing
        and not duplicates
        and not unknown_symbols
    )
    return {
        "ok": bool(ok),
        "missing": missing,
        "count": len(pairs),
        "symbols": sorted(symbols),
        "duplicate_assets": duplicates,
        "unknown_symbols": unknown_symbols,
        "matched_assets": {key: count for key, count in sorted(counts.items())},
    }


def _full_decision_evidence_gate(*, use_synthetic, use_news, use_ai, use_orderbook, reports, fx, usd, ai_results=None):
    """Require the four core assets; optional research feeds never erase local analysis."""
    asset_validation = validate_required_assets(reports or [])
    required_ok = bool(asset_validation.get("ok")) and all(
        report is not None for report, _price in (reports or [])
    )
    optional_missing=[]
    if fx is None: optional_missing.append("macro_fx_missing")
    if usd is None: optional_missing.append("global_market_context_missing")
    if not use_news: optional_missing.append("news_not_requested")
    if not use_orderbook: optional_missing.append("orderbook_not_requested")
    successful_ai = sum(1 for value in (ai_results or {}).values() if isinstance(value, dict) and str(value.get("status", "")).lower() == "success")
    if use_ai and successful_ai < len(reports or []): optional_missing.append("ai_second_opinion_unavailable")
    return {
        "ok": bool(required_ok),
        "reasons": [] if required_ok else ["four_asset_reports_incomplete"],
        "optional_missing": optional_missing,
        "asset_validation": asset_validation,
        "decision_policy": "research_signal_separate_from_trade_risk_gate",
    }


def _analyze_fund_with_macro_context(
    symbol, fund_df, global_metal_df, usd_index_df, usdt_irt_df,
    use_news, *, as_of, horizon_days, usd_free_market_df,
):
    """Use identical independent macro context for gold and silver fund research."""
    return analyze_gold_silver_fund(
        symbol, fund_df, global_metal_df, usd_index_df, usdt_irt_df, use_news,
        as_of=as_of, horizon_days=horizon_days, usd_free_market_df=usd_free_market_df,
    )



def _prefetch_live_inputs(silver_fund_symbol: str):
    """Fetch independent watchlist inputs concurrently, preserving each adapter's own validation."""
    tasks = {
        "usd_index": fetch_usd_index,
        "usdt_irr_proxy": lambda: fetch_usdt_irr_proxy(days_back=180),
        "usd_irr_history": lambda: fetch_usd_irr_market_history(days_back=180),
        "gold_fund": lambda: fetch_tse_fund("عیار"),
        "gold_metal": lambda: fetch_global_metal("GC=F"),
        "silver_fund": lambda: _fetch_silver(silver_fund_symbol),
        "silver_metal": lambda: fetch_global_metal("SI=F"),
        "crypto_btc": lambda: _fetch_crypto_history("BTC", days_back=180),
        "crypto_eth": lambda: _fetch_crypto_history("ETH", days_back=180),
        "crypto_fx_intraday": lambda: fetch_usdt_irt_intraday(days_back=180),
    }
    results, failures = {}, {}
    with ThreadPoolExecutor(max_workers=min(8, len(tasks))) as executor:
        futures = {name: executor.submit(loader) for name, loader in tasks.items()}
        for name, future in futures.items():
            try:
                results[name] = future.result()
            except Exception as exc:
                failures[name] = exc
    return results, failures


def analyze_watchlist(use_synthetic=False,use_news=False,use_ai=False,silver_fund_symbol="سیلور",record_to_journal=True,horizon_days=None,notify_telegram=False,use_orderbook=False,strict_required_assets=True):
    from runtime_config import DECISION_MODE
    if horizon_days is None:
        from runtime_config import MEDIUM_HORIZON_DAYS
        horizon_days = MEDIUM_HORIZON_DAYS
    reports=[]
    from cost_model import round_trip_cost_bps
    analysis_started = time.monotonic()
    prefetch_started = time.monotonic()
    prefetched_inputs, prefetch_errors = ({}, {}) if use_synthetic else _prefetch_live_inputs(silver_fund_symbol)
    prefetch_seconds = time.monotonic() - prefetch_started
    print(f"[NOVA_TIMING] parallel_market_prefetch={prefetch_seconds:.1f}s; failed_inputs={len(prefetch_errors)}")

    def _live_input(name):
        if name in prefetch_errors:
            raise prefetch_errors[name]
        if name not in prefetched_inputs:
            raise RuntimeError(f"parallel market input missing: {name}")
        return prefetched_inputs[name]

    required_failures=[]
    macro_failures=[]
    ai_failures=[]
    provider_fallbacks=[]
    crypto_source_by_asset={}
    try:
        usd=generate_synthetic_data(seed=103,drift=-.0001,vol=.004,start_price=100) if use_synthetic else _live_input("usd_index")
    except Exception as e:
        macro_failures.append({"provider":"DXY","error":f"{type(e).__name__}: {e}"[:320]})
        print("DXY رد شد:",e); usd=None
    try:
        fx=generate_synthetic_data(seed=104,drift=.002,vol=.01,start_price=60000) if use_synthetic else _live_input("usdt_irr_proxy")
    except Exception as e:
        macro_failures.append({"provider":"USDT/IRT · NerkhAra / Bitpin / Nobitex fallback","error":f"{type(e).__name__}: {e}"[:320]})
        print("USDT/IRT رد شد:",e); fx=None
    try:
        usd_irr = generate_synthetic_data(seed=105,drift=.001,vol=.008,start_price=58000) if use_synthetic else _live_input("usd_irr_history")
    except Exception as e:
        macro_failures.append({"provider":"USD آزاد / IRT · NerkhAra / TGJU fallback","error":f"{type(e).__name__}: {e}"[:320]})
        print("USD free-market rate unavailable:",e); usd_irr=None
    try:
        fund = generate_synthetic_data(seed=101,drift=.0015,vol=.012,start_price=50000) if use_synthetic else _live_input("gold_fund")
    except Exception as exc:
        required_failures.append({"provider":"TSETMC · صندوق عیار","error":f"{type(exc).__name__}: {exc}"[:320]})
        fund = None
    if fund is not None:
        metal = None
        if use_synthetic:
            metal = generate_synthetic_data(seed=102,drift=.0006,vol=.008,start_price=2000)
        else:
            try: metal = _live_input("gold_metal")
            except Exception as exc:
                macro_failures.append({"provider":"Yahoo Finance · طلای جهانی (اختیاری)","error":f"{type(exc).__name__}: {exc}"[:320]})
        try:
            fund_price, price_quote = _tsetmc_price_quote(fund, "عیار")
            analysis_as_of, analysis_as_of_source = _fund_analysis_reference(
                fund, None if use_synthetic else price_quote
            )
            aligned_inputs, point_in_time = _point_in_time_sources(
                analysis_as_of, fund=fund, global_metal=metal,
                usd_index=usd, usdt_irt=fx, usd_free_market_irt=usd_irr,
            )
            fund = aligned_inputs["fund"]
            metal = aligned_inputs["global_metal"]
            usd = aligned_inputs["usd_index"]
            fx = aligned_inputs["usdt_irt"]
            usd_irr = aligned_inputs["usd_free_market_irt"]
            if fund is None or fund.empty:
                raise ValueError("هیچ دادهٔ صندوق طلا در زمان تصمیم یا قبل از آن وجود ندارد.")
            r = _analyze_fund_with_macro_context(
                "عیار (طلا)", fund, metal, usd, fx, use_news,
                as_of=analysis_as_of,
                horizon_days=horizon_days, usd_free_market_df=usd_irr,
            )
            _attach_probability(
                r, fund, horizon_days, cost_bps=round_trip_cost_bps("عیار"),
                research_fit=False, as_of=analysis_as_of,
            )
            r.metadata["as_of_source"] = analysis_as_of_source
            r.metadata["point_in_time_alignment"] = point_in_time
            sources={"fund":fund}
            if metal is not None: sources["global_metal"]=metal
            if usd is not None: sources["usd"]=usd
            if fx is not None: sources["fx_usdt_irt"]=fx
            if usd_irr is not None: sources["usd_free_market_irt"]=usd_irr
            _attach_source_quality(r,market="عیار",**sources)
            r.metadata["data_sources"]={"fund":"TSETMC","global_metal":(metal.attrs.get("provider", "Yahoo Finance · GC=F") if metal is not None else None),"usd_index":(usd.attrs.get("provider", "Yahoo Finance · DXY") if usd is not None else None),"usd_free_market_irt":(usd_irr.attrs.get("provider") if usd_irr is not None else None),"usdt_irt":(fx.attrs.get("provider") if fx is not None else None)}
            r.metadata["price_quote"] = price_quote
            r.metadata["evidence_snapshot"]={"fund_last":float(fund.close.iloc[-1]),"display_price":fund_price,"metal_last":float(metal.close.iloc[-1]) if metal is not None else None,"usd_free_market_irt_last":float(usd_irr.close.iloc[-1]) if usd_irr is not None and not usd_irr.empty else None,"usdt_irt_last":float(fx.close.iloc[-1]) if fx is not None and not fx.empty else None}
            r.metadata["_ai_price_history"]=fund.tail(168).copy()
            reports.append((r,float(fund_price)))
        except Exception as exc:
            required_failures.append({"provider":"تحلیل صندوق عیار","error":f"{type(exc).__name__}: {exc}"[:360]})
    try:
        fund = generate_synthetic_data(seed=201,drift=.0018,vol=.018,start_price=30000) if use_synthetic else _live_input("silver_fund")
    except Exception as exc:
        required_failures.append({"provider":"TSETMC · صندوق سیلور","error":f"{type(exc).__name__}: {exc}"[:320]})
        fund = None
    if fund is not None:
        metal = None
        if use_synthetic:
            metal = generate_synthetic_data(seed=202,drift=.0005,vol=.014,start_price=25)
        else:
            try: metal = _live_input("silver_metal")
            except Exception as exc:
                macro_failures.append({"provider":"Yahoo Finance · نقرهٔ جهانی (اختیاری)","error":f"{type(exc).__name__}: {exc}"[:320]})
        try:
            fund_price, price_quote = _tsetmc_price_quote(fund, silver_fund_symbol)
            analysis_as_of, analysis_as_of_source = _fund_analysis_reference(
                fund, None if use_synthetic else price_quote
            )
            aligned_inputs, point_in_time = _point_in_time_sources(
                analysis_as_of, fund=fund, global_metal=metal,
                usd_index=usd, usdt_irt=fx, usd_free_market_irt=usd_irr,
            )
            fund = aligned_inputs["fund"]
            metal = aligned_inputs["global_metal"]
            usd = aligned_inputs["usd_index"]
            fx = aligned_inputs["usdt_irt"]
            usd_irr = aligned_inputs["usd_free_market_irt"]
            if fund is None or fund.empty:
                raise ValueError("هیچ دادهٔ صندوق نقره در زمان تصمیم یا قبل از آن وجود ندارد.")
            report = _analyze_fund_with_macro_context(
                f"{silver_fund_symbol} (نقره)", fund, metal, usd, fx, use_news,
                as_of=analysis_as_of,
                horizon_days=horizon_days, usd_free_market_df=usd_irr,
            )
            _attach_probability(
                report, fund, horizon_days, cost_bps=round_trip_cost_bps("سیلور"),
                research_fit=False, as_of=analysis_as_of,
            )
            report.metadata["as_of_source"] = analysis_as_of_source
            report.metadata["point_in_time_alignment"] = point_in_time
            sources={"fund":fund}
            if metal is not None: sources["global_metal"]=metal
            if usd is not None: sources["usd"]=usd
            if fx is not None: sources["fx_usdt_irt"]=fx
            if usd_irr is not None: sources["usd_free_market_irt"]=usd_irr
            _attach_source_quality(report,market="iran_silver",**sources)
            report.metadata["data_sources"]={"fund":"TSETMC","global_metal":(metal.attrs.get("provider", "Yahoo Finance · SI=F") if metal is not None else None),"usd_index":(usd.attrs.get("provider", "Yahoo Finance · DXY") if usd is not None else None),"usd_free_market_irt":(usd_irr.attrs.get("provider") if usd_irr is not None else None),"usdt_irt":(fx.attrs.get("provider") if fx is not None else None)}
            report.metadata["price_quote"] = price_quote
            report.metadata["evidence_snapshot"]={"fund_last":float(fund.close.iloc[-1]),"display_price":fund_price,"metal_last":float(metal.close.iloc[-1]) if metal is not None else None,"usd_free_market_irt_last":float(usd_irr.close.iloc[-1]) if usd_irr is not None and not usd_irr.empty else None,"usdt_irt_last":float(fx.close.iloc[-1]) if fx is not None and not fx.empty else None}
            report.metadata["_ai_price_history"]=fund.tail(168).copy()
            reports.append((report,float(fund_price)))
        except Exception as exc:
            required_failures.append({"provider":"تحلیل صندوق سیلور","error":f"{type(exc).__name__}: {exc}"[:360]})
    try:
        if use_synthetic:
            btc_usdt=generate_synthetic_data(180,seed=301,drift=.0008,vol=.02,start_price=60000)
            btc_irt=generate_synthetic_data(180,seed=302,drift=.0008,vol=.02,start_price=3_600_000_000)
            eth_usdt=generate_synthetic_data(180,seed=401,drift=.0006,vol=.025,start_price=3000)
            eth_irt=generate_synthetic_data(180,seed=402,drift=.0008,vol=.025,start_price=180_000_000)
            crypto_fx_intraday = fx.copy() if fx is not None else None
            d={"BTCUSDT":btc_usdt,"BTCIRT":btc_irt,"ETHUSDT":eth_usdt,"ETHIRT":eth_irt}
            if crypto_fx_intraday is not None:
                d["USDTIRT"] = crypto_fx_intraday
        else:
            # Fetch each asset independently; public Binance spot candles are the
            # no-key fallback when Nobitex cannot provide the dual quote.
            d={}
            for asset in ("BTC","ETH"):
                try:
                    asset_data, source_info = _live_input("crypto_btc" if asset == "BTC" else "crypto_eth")
                    d.update(asset_data)
                    crypto_source_by_asset[asset] = source_info
                    if source_info.get("fallback_used"):
                        provider_fallbacks.append({"asset":asset, **source_info})
                except Exception as exc:
                    required_failures.append({
                        "provider": f"نوبیتکس / Binance · {asset}",
                        "error": f"{type(exc).__name__}: {exc}"[:420],
                    })
            # Cross-market premium requires an hourly, point-in-time USDT/IRT series.
            # Never pass NerkhAra daily averages into this hourly alignment.
            try:
                crypto_fx_intraday = _live_input("crypto_fx_intraday")
                if crypto_fx_intraday is not None and not crypto_fx_intraday.empty:
                    d["USDTIRT"] = crypto_fx_intraday
            except Exception as exc:
                crypto_fx_intraday = None
                macro_failures.append({
                    "provider": "Bitpin / Nobitex · USDT/IRT hourly cross-market feed",
                    "error": f"{type(exc).__name__}: {exc}"[:420],
                })
        crypto_fx = d.get("USDTIRT")
        required_cross={"BTCUSDT","BTCIRT","ETHUSDT","ETHIRT","USDTIRT"}
        cross=pd.DataFrame()
        if required_cross.issubset(d):
            try:
                cross=build_cross_market_features(d)
            except Exception as exc:
                macro_failures.append({
                    "provider":"نوبیتکس · هم‌ترازی بین‌بازاری",
                    "error":f"{type(exc).__name__}: {exc}"[:360],
                })
        for asset in ("BTC","ETH"):
            usdt=d.get(f"{asset}USDT")
            irt=d.get(f"{asset}IRT")
            if usdt is None and irt is None:
                continue
            try:
                source_info=crypto_source_by_asset.get(asset) or {"primary_provider":"Synthetic" if use_synthetic else "Nobitex","fallback_used":False}
                # Directional indicators and models use USDT candles; local IRT
                # remains an independent quote for display and premium auditing.
                analysis_df, local_quote_df, analysis_quote = _crypto_analysis_series(usdt, irt)
                has_dual_nobitex=bool(
                    not use_synthetic and analysis_quote=="USDT" and local_quote_df is not None
                    and str(source_info.get("primary_provider","")).strip().lower()=="nobitex"
                )
                provider_name="Nobitex" if has_dual_nobitex else str(
                    source_info.get("primary_provider") or ("Nobitex" if analysis_quote=="IRT" else "Binance")
                )
                report=analyze_crypto(
                    f"{asset}/{provider_name}",analysis_df,use_news,
                    (f"{asset}USDT" if use_orderbook and has_dual_nobitex else None),
                    local_quote_df,
                    crypto_fx if local_quote_df is not None else None,
                    as_of=pd.to_datetime(analysis_df["date"].iloc[-1],utc=True,errors="coerce"),
                    horizon_days=horizon_days,
                    usd_free_market_df=usd_irr,
                    usdt_irt_reference_df=fx,
                )
                report.metadata["price_basis"]=analysis_quote
                extras=_cross_features_for_price(analysis_df,cross,asset) if has_dual_nobitex and not cross.empty else None
                quote_symbol=f"{asset}{analysis_quote}"
                _attach_probability(report,analysis_df,horizon_days,extra_features=extras,cost_bps=round_trip_cost_bps(quote_symbol),research_fit=False)
                quality_sources={"primary":analysis_df}
                if usdt is not None and irt is not None:
                    quality_sources={"usdt":usdt,"irt":irt}
                if crypto_fx is not None: quality_sources["usdt_irt_intraday"]=crypto_fx
                if fx is not None: quality_sources["usdt_irt_daily_reference"]=fx
                if usd_irr is not None: quality_sources["usd_free_market_irt"]=usd_irr
                _attach_source_quality(report,market="nobitex" if has_dual_nobitex else "crypto",**quality_sources)
                report.metadata["quotes"]={}
                if usdt is not None: report.metadata["quotes"]["USDT"]=float(usdt.close.iloc[-1])
                if irt is not None: report.metadata["quotes"]["IRT_toman"]=float(irt.close.iloc[-1])
                # Display the local quote without changing USDT-denominated inference.
                local_fallback=float(irt.close.iloc[-1]) if irt is not None else float(analysis_df.close.iloc[-1])
                local_timestamp=irt["date"].iloc[-1] if irt is not None else analysis_df["date"].iloc[-1]
                live_price,live_quote=_latest_crypto_quote(
                    asset,local_fallback,provider=provider_name,
                    synthetic=use_synthetic,fallback_timestamp=local_timestamp
                )
                report.metadata["price_quote"]=live_quote
                report.metadata["data_source"]=dict(source_info)
                report.metadata["cross_market_latest"]=cross.iloc[-1].to_dict() if has_dual_nobitex and not cross.empty else {}
                report.metadata["data_sources"] = {
                    "crypto_history": source_info.get("primary_provider"),
                    "analysis_quote": analysis_quote,
                    "local_quote": "IRT" if irt is not None else None,
                    "usdt_irt_intraday": crypto_fx.attrs.get("provider") if crypto_fx is not None else None,
                    "usdt_irt_daily_reference": fx.attrs.get("provider") if fx is not None else None,
                    "usd_free_market_irt": usd_irr.attrs.get("provider") if usd_irr is not None else None,
                }
                report.metadata["evidence_snapshot"] = {
                    "analysis_pair": f"{asset}/{analysis_quote}",
                    "primary_history_last": float(analysis_df.close.iloc[-1]),
                    "primary_history_unit": analysis_quote,
                    "usdt_history_last": float(usdt.close.iloc[-1]) if usdt is not None else None,
                    "irt_history_last": float(irt.close.iloc[-1]) if irt is not None else None,
                    "usdt_irt_intraday_last": float(crypto_fx.close.iloc[-1]) if crypto_fx is not None and not crypto_fx.empty else None,
                    "usdt_irt_daily_reference_last": float(fx.close.iloc[-1]) if fx is not None and not fx.empty else None,
                    "usd_free_market_irt_last": float(usd_irr.close.iloc[-1]) if usd_irr is not None and not usd_irr.empty else None,
                }
                report.metadata["_ai_price_history"]=analysis_df.tail(168).copy()
                report.metadata["_ai_cross_history"]=cross.tail(120).copy() if has_dual_nobitex and not cross.empty else None
                reports.append((report,float(live_price)))
            except Exception as exc:
                required_failures.append({"provider":f"تحلیل {asset}","error":f"{type(exc).__name__}: {exc}"[:420]})
    except Exception as e:
        required_failures.append({
            "provider":"نوبیتکس · دریافت یا تحلیل دادهٔ کریپتو",
            "error":f"{type(e).__name__}: {e}"[:420],
        })
        print("کریپتو دو-قیمتی رد شد:",e)
    validation = validate_required_assets(reports)
    if strict_required_assets and not validation["ok"]:
        raise RuntimeError(f"mandatory watchlist incomplete: missing={validation['missing']}, count={validation['count']}")
    if not strict_required_assets and not validation["ok"]:
        # Keep partial observations visible, but retain the exact provider failures
        # so Android can explain why a requested asset did not arrive.
        diagnostics = {
            "watchlist": validation,
            "market_errors": required_failures,
            "macro_errors": macro_failures,
            "provider_fallbacks": provider_fallbacks,
            "successful_assets": [str(getattr(report, "symbol", "")) for report, _ in reports],
            "analysis_available": bool(reports),
            "decision_status": "NOT_EVALUATED_INCOMPLETE_WATCHLIST",
            "market_prefetch_seconds": round(prefetch_seconds, 2),
            "analysis_elapsed_seconds": round(time.monotonic() - analysis_started, 2),
            "message": "دادهٔ یک یا چند دارایی دریافت نشد؛ گزارش ناقص فقط برای عیب‌یابی است و تصمیم معاملاتی صادر نشده است.",
        }
        return reports, {"_diagnostics": diagnostics}
    # External web evidence is queried independently for each instrument.
    web_research_by_asset = {}
    if use_news and not use_synthetic and os.environ.get("FIRECRAWL_API_KEY", "").strip():
        from mobile_research import firecrawl_search, record_research_activity

        def build_web_spec(report):
            symbol = str(getattr(report, "symbol", ""))
            if "BTC" in symbol.upper():
                return ("BTC", "Bitcoin BTC spot market price liquidity ETF flows macro latest market research", "btc")
            if "ETH" in symbol.upper():
                return ("ETH", "Ethereum ETH spot market price network activity ETF flows macro latest market research", "eth")
            if "سیلور" in symbol or "نقره" in symbol:
                return ("سیلور", "صندوق سیلور نقره ایران قیمت NAV معاملات TSETMC اخبار بازار جهانی نقره", "silver")
            return ("عیار", "صندوق عیار طلا ایران قیمت NAV معاملات TSETMC اخبار بازار جهانی طلا", "gold")

        web_specs = [build_web_spec(report) for report, _price in reports]

        def run_asset_web_search(spec):
            asset_key, query, target_key = spec
            try:
                result = firecrawl_search(query, limit=8)
                payload = result if isinstance(result, dict) else {"results": []}
                from news_analyzer import is_market_economic_news
                raw_results = payload.get("results") or []
                filtered_results = [
                    item for item in raw_results
                    if isinstance(item, dict) and is_market_economic_news(
                        item.get("title", ""), item.get("description", ""), target=target_key
                    )
                ]
                normalized = {
                    **payload,
                    "results": filtered_results,
                    "count": len(filtered_results),
                    "raw_count": len(raw_results),
                    "excluded_non_economic": max(0, len(raw_results) - len(filtered_results)),
                    "economic_market_filter": True,
                    "asset": asset_key,
                    "query": query,
                    "status": "success",
                }
                record_research_activity(
                    "جست‌وجوی وب مرتبط با تحلیل", "success",
                    asset=asset_key, query=query, count=len(filtered_results),
                    raw_count=len(raw_results), provider=payload.get("provider", "Firecrawl"),
                    cached=bool(payload.get("cached", False)),
                )
                return asset_key, normalized
            except Exception as exc:
                error = f"{type(exc).__name__}: {str(exc)[:220]}"
                record_research_activity(
                    "جست‌وجوی وب مرتبط با تحلیل", "failed",
                    asset=asset_key, query=query, provider="Firecrawl", error=error,
                )
                return asset_key, {
                    "results": [], "count": 0, "raw_count": 0,
                    "asset": asset_key, "query": query, "status": "failed",
                    "error": error,
                }

        with ThreadPoolExecutor(max_workers=max(1, min(4, len(web_specs)))) as executor:
            for asset_key, payload in executor.map(run_asset_web_search, web_specs):
                web_research_by_asset[asset_key] = payload
    for report, _price in reports:
        symbol = str(getattr(report, "symbol", ""))
        asset_key = "BTC" if "BTC" in symbol.upper() else (
            "ETH" if "ETH" in symbol.upper() else (
                "سیلور" if "سیلور" in symbol or "نقره" in symbol else "عیار"
            )
        )
        report.metadata["web_research"] = web_research_by_asset.get(
            asset_key,
            {"results": [], "count": 0, "asset": asset_key, "available": False,
             "note": "جست‌وجوی وب مستقل برای این دارایی در دسترس نیست."},
        )

    ai_results = {}
    decisions = []
    if use_ai:
        from ai_second_opinion import get_independent_ai_opinion
        from mobile_research import record_research_activity

        def request_ai_opinion(pair):
            report, _price = pair
            try:
                opinion = get_independent_ai_opinion(
                    report.symbol,
                    evidence=_ai_evidence(
                        report,
                        report.metadata.get("quotes") or report.metadata.get("evidence_snapshot") or report.metadata.get("cross_market_latest"),
                        price_df=report.metadata.get("_ai_price_history"),
                        cross_df=report.metadata.get("_ai_cross_history"),
                    ),
                )
                if not isinstance(opinion, dict):
                    raise TypeError("AI provider returned a non-object response")
                if str(opinion.get("status", "")).lower() != "success":
                    error = str(opinion.get("error") or opinion.get("summary") or opinion.get("errors") or "هیچ سرویس هوش مصنوعی پاسخ معتبر نداد")[:320]
                    record_research_activity(
                        "نظر دوم هوش مصنوعی", "failed",
                        asset=str(report.symbol), provider=opinion.get("provider", ""),
                        error=error, attempts=opinion.get("attempts", []),
                    )
                    return report.symbol, opinion, error
                record_research_activity(
                    "نظر دوم هوش مصنوعی", "success",
                    asset=str(report.symbol), provider=opinion.get("provider_label") or opinion.get("provider", ""),
                    model=opinion.get("model", ""), recommendation=opinion.get("recommendation", ""),
                    confidence_pct=opinion.get("confidence_pct", 0),
                )
                return report.symbol, opinion, None
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:320]
                failure = {
                    "symbol": str(report.symbol), "status": "failed",
                    "recommendation": "HOLD", "confidence_pct": 0,
                    "summary": "نظر دوم هوش مصنوعی دریافت نشد؛ تحلیل مستقل NOVA ادامه دارد.",
                    "error": error,
                }
                record_research_activity(
                    "نظر دوم هوش مصنوعی", "failed",
                    asset=str(report.symbol), provider="AI router", error=error,
                )
                return report.symbol, failure, error

        with ThreadPoolExecutor(max_workers=max(1, min(4, len(reports)))) as executor:
            for symbol, opinion, error in executor.map(request_ai_opinion, reports):
                ai_results[symbol] = opinion
                if error:
                    ai_failures.append({
                        "provider": str(opinion.get("provider_label") or opinion.get("provider") or "AI second opinion"),
                        "symbol": str(symbol), "error": str(error)[:320],
                        "attempts": opinion.get("attempts", []),
                    })
    ids={}
    gate = _full_decision_evidence_gate(use_synthetic=use_synthetic, use_news=use_news, use_ai=use_ai, use_orderbook=use_orderbook, reports=reports, fx=fx, usd=usd, ai_results=ai_results)
    if not gate["ok"]:
        for r, _price in reports:
            r.metadata["decision_gate"] = {"status": "NO_TRADE", "reasons": gate["reasons"]}
            r.recommendation = "HOLD"
            r.metadata["no_trade_reason_codes"] = list(gate["reasons"])
    for r,price in reports:
        from decision_engine import make_final_decision
        opinion = ai_results.get(r.symbol)
        opinion_is_successful = (
            isinstance(opinion, dict)
            and str(opinion.get("status", "")).lower() == "success"
        )
        d = make_final_decision(r, opinion if opinion_is_successful else {})
        ai_score = d.ai_score if opinion_is_successful else None
        if isinstance(opinion, dict):
            # Keep both successful opinions and provider failures visible to the report UI.
            r.metadata["ai_second_opinion"] = dict(opinion)

        if gate["ok"]:
            r.metadata["decision_gate"] = {
                "status": "READY", "reasons": [],
                "optional_missing": list(gate.get("optional_missing") or []),
            }
        else:
            # The evidence gate is authoritative. A model/AI direction must never
            # override missing mandatory evidence in the app-facing decision.
            r.metadata["decision_gate"] = {
                "status": "NO_TRADE", "reasons": list(gate["reasons"]),
                "optional_missing": list(gate.get("optional_missing") or []),
            }
            r.recommendation = "HOLD"
            d.label = "فعلاً تصمیمی صادر نشد"
            d.reasoning = "شواهد الزامی کامل نیست؛ خروجی جهت‌دار به عدم تصمیم تنزل داده شد: " + ", ".join(gate["reasons"])
            d.risk_gate = "blocked:evidence_gate"
            d.action_type = "NO_ACTION"
            d.confidence_pct = 0.0
            d.success_probability_pct = None
            d.probability_profitable_pct = None
            d.expected_net_return_pct = None
            r.metadata["no_trade_reason_codes"] = list(gate["reasons"])

        price_quote=r.metadata.get("price_quote") or {}
        r.metadata["internal_research_signal"]=_build_internal_research_signal(
            r,r.metadata.get("web_research") or {},
            data_quality=getattr(r,"data_quality",0.0),
            price_age_seconds=price_quote.get("age_seconds"),
            price_timestamp_status=price_quote.get("timestamp_status") if price_quote.get("timestamp_status") == "unverified" else None,
        )
        r.metadata["analysis_horizon_days"] = int(horizon_days)
        r.metadata["final_decision"] = dict(getattr(d, "__dict__", {}) or {})
        print(f"{r.symbol}: research={r.metadata['internal_research_signal']['recommendation']}, decision={d.label}, risk_gate={d.risk_gate}")
        if r.symbol in ai_results and str(ai_results[r.symbol].get("status", "")).lower() == "success":
            decisions.append(d)
        if record_to_journal and not use_synthetic:
            research_signal = r.metadata.get("internal_research_signal") or {}
            source_summary = r.metadata.get("source_quality_summary") or {}
            limitations = set(str(value) for value in (research_signal.get("limitations") or []))
            eligible_factors = []
            for factor in list(getattr(r, "factors", []) or []):
                try:
                    factor_weight = float(getattr(factor, "weight", 0.0) or 0.0)
                    factor_quality = float((getattr(factor, "metadata", {}) or {}).get("quality", 0.75) or 0.0)
                    if math.isfinite(factor_weight) and math.isfinite(factor_quality) and factor_weight > 0.0 and factor_quality >= 0.45:
                        eligible_factors.append(factor)
                except (TypeError, ValueError, OverflowError):
                    continue
            observation_ready = bool(
                research_signal
                and research_signal.get("chart_score") is not None
                and float(getattr(r, "data_quality", 0.0) or 0.0) >= 0.70
                and float(source_summary.get("mean_source_quality", 0.0) or 0.0) >= 0.50
                and len(eligible_factors) >= 3
                and "quote_timestamp_unverified" not in limitations
                and "market_price_older_than_24_hours" not in limitations
            )
            if observation_ready:
                # The research observation is useful for future outcome learning even
                # when the stricter report-wide trade gate blocks an actual BUY/SELL.
                # It is always recorded as NO_ACTION and never relaxes that gate.
                journal_decision = dict(getattr(d, "__dict__", {}) or {})
                research_direction = str(research_signal.get("recommendation", "WAIT")).upper()
                journal_decision["label"] = {
                    "BUY": "گرایش صعودی پژوهشی",
                    "SELL": "گرایش نزولی پژوهشی",
                    "WAIT": "خنثی یا شواهد متعارض",
                }.get(research_direction, "جهت پژوهشی نامشخص")
                journal_decision["action_type"] = "NO_ACTION"
                journal_decision["prediction_kind"] = "research_observation"
                ids[r.symbol] = trade_journal.record_analysis(
                    r, float(price), horizon_days=horizon_days, ai_score=ai_score,
                    timeframe_minutes=int((r.metadata.get("probability_model", {}) or {}).get("horizon_spec", {}).get("timeframe_minutes", 1440)),
                    decision=journal_decision,
                    ai_opinion=r.metadata.get("ai_second_opinion") or {},
                    prediction_kind="research_observation",
                    research_signal=research_signal,
                )
    if notify_telegram and decisions:
        try:
            from telegram_notifier import send_watchlist_summary; send_watchlist_summary(decisions)
        except Exception as e: print("Telegram رد شد:",e)
    ids["_diagnostics"] = {
        "watchlist": validation,
        "market_errors": required_failures,
        "macro_errors": macro_failures,
        "provider_fallbacks": provider_fallbacks,
        "ai_errors": ai_failures,
        "ai_opinions_successful": sum(1 for value in ai_results.values() if isinstance(value, dict) and value.get("status") == "success"),
        "research_observations_recorded": len([key for key in ids if not str(key).startswith("_")]),
        "successful_assets": [str(getattr(report, "symbol", "")) for report, _ in reports],
        "analysis_available": bool(reports),
        "decision_gate": gate,
        "decision_status": "READY" if gate["ok"] else "NO_TRADE",
        "market_prefetch_seconds": round(prefetch_seconds, 2),
        "analysis_elapsed_seconds": round(time.monotonic() - analysis_started, 2),
        "message": (
            "تحلیل محلی اجرا شد؛ نظر هوش مصنوعی خارجی اختیاری است."
            if not ai_failures else
            "تحلیل محلی اجرا شد، اما یک یا چند سرویس هوش مصنوعی پاسخ نداد."
        ),
    }
    return reports,ids
def check_journal_and_learn(use_synthetic=False):
    trade_journal.auto_check_outcomes(lambda s:_current_price_for_journal(s,use_synthetic),history_fetcher_fn=lambda s:_history_for_journal(s,use_synthetic)); print(trade_journal.learn_from_journal()); print(trade_journal.learn_source_trust())
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--synthetic",action="store_true"); p.add_argument("--use-news",action="store_true"); p.add_argument("--use-ai",action="store_true"); p.add_argument("--use-orderbook",action="store_true"); p.add_argument("--silver-symbol",default="سیلور"); p.add_argument("--horizon-days",type=int,default=5); p.add_argument("--no-journal",action="store_true"); p.add_argument("--check-journal",action="store_true"); p.add_argument("--notify-telegram",action="store_true"); a=p.parse_args(); check_journal_and_learn(a.synthetic) if a.check_journal else analyze_watchlist(a.synthetic,a.use_news,a.use_ai,a.silver_symbol,not a.no_journal,a.horizon_days,a.notify_telegram,a.use_orderbook)
