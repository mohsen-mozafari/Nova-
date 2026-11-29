"""End-to-end four-asset watchlist: AYAAR, configured silver ETF, BTC, ETH."""
import argparse,hashlib
import pandas as pd
from data_fetcher import fetch_tse_fund,fetch_global_metal,fetch_usd_index,fetch_nobitex,fetch_usd_irr_proxy,fetch_nobitex_dual_watchlist,generate_synthetic_data,build_cross_market_features,fetch_usdt_irr_proxy,fetch_usd_irr_market_history,fetch_usdt_irt_intraday
from multi_horizon import fit_all_horizons
from instrument_registry import resolve
from multi_factor import analyze_gold_silver_fund,analyze_crypto
from horizon import infer_timeframe_minutes
import trade_journal


def _attach_probability(report, price_df, horizon_days, extra_features=None, cost_bps=None, *, research_fit=True):
    """Attach model metadata. Research mode may fit; normal analysis is read-only champion inference."""
    try:
        if getattr(report,"metadata",None) is None: report.metadata={}
        if "date" in price_df.columns and len(price_df):
            ts=pd.to_datetime(price_df["date"].iloc[-1],utc=True,errors="coerce")
            if pd.notna(ts): report.metadata["as_of"]=ts.isoformat()
        from runtime_config import DECISION_MODE, ALLOW_LIVE_TRAINING
        from model_service import train_all_horizons, infer_all_horizons
        if research_fit:
            all_meta=fit_all_horizons(price_df,extra_features=extra_features,cost_bps=cost_bps)
            report.metadata["training_mode"]="research"; report.metadata["probability_models_by_horizon"]=all_meta.get("horizon_models",{})
        else:
            try:
                all_meta=infer_all_horizons(report.symbol,price_df,extra_features=extra_features,allow_degraded=True,selected_horizon_days=horizon_days)
            except Exception as exc:
                all_meta={"horizon_models":{},"horizon_errors":{"all":str(exc)}}
            report.metadata["training_mode"]="champion_inference"; report.metadata["probability_models_by_horizon"]=all_meta.get("horizon_models",{})
        selected_code = all_meta.get("selected_horizon")
        canonical=(all_meta.get("horizon_models") or {}).get(selected_code) or (all_meta.get("selected_horizon_model") or {}) or (all_meta.get("horizon_models") or {}).get("MEDIUM") or next(iter((all_meta.get("horizon_models") or {}).values()),{})
        if selected_code:
            report.metadata["selected_horizon"] = selected_code
        if not canonical:
            canonical={"probability_up":0.5,"probability_down":0.5,"fitted":False,"calibrated":False,"production_eligible":False,"degraded":True,"trained_in_live_path":False}
        report.probability_up=canonical.get("probability_up")
        report.metadata["probability_model"]=canonical
    except Exception as exc:
        report.metadata["probability_model"]={"fitted":False,"error":str(exc),"trained_in_live_path":False}

def _cross_features_for_price(price_df,cross,asset):
    if cross is None or cross.empty: return None
    left=price_df[["date"]].copy(); left["date"]=pd.to_datetime(left["date"],utc=True,errors="coerce")
    right=cross.copy(); right["date"]=pd.to_datetime(right["date"],utc=True,errors="coerce")
    from data_integrity import tolerance_for_timeframe
    from runtime_config import CROSS_MARKET_MAX_AGE_MULTIPLIER
    timeframe = infer_timeframe_minutes(price_df.get("date", [])) or 1440
    out=pd.merge_asof(left.sort_values("date"),right.sort_values("date"),on="date",direction="backward",tolerance=pd.Timedelta(tolerance_for_timeframe(timeframe, multiplier=CROSS_MARKET_MAX_AGE_MULTIPLIER)))
    pref=asset.lower()+"_"
    return out[[c for c in out.columns if c!="date" and (c.startswith(pref) or c=="usdt_irt")]].reset_index(drop=True)

def _attach_source_quality(report, market=None, **sources):
    """Attach fail-closed source quality, including point-in-time timestamp validity."""
    import pandas as pd
    if getattr(report, "metadata", None) is None:
        report.metadata = {}

    from market_quality import (
        evaluate_ohlcv_quality,
        FUTURE_TIMESTAMP_TOLERANCE_SECONDS,
    )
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
            "last_timestamp": last_ts,
            "age_seconds": age_seconds,
            "timestamp_status": timestamp_status,
            "future_skew_seconds": round(future_skew_seconds, 3),
            "freshness_score": round(freshness_score, 3),
            "error": error,
        }
        qualities.append(max(0.0, min(1.0, q)))

    source_quality = float(sum(qualities) / len(qualities)) if qualities else 0.0
    report.data_quality = min(float(report.data_quality), source_quality)
    report.metadata["source_quality"] = quality_map
    report.metadata["data_quality_gate"] = {"value": round(report.data_quality, 3)}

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
    """Map a report symbol to one exact required watchlist identity."""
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


def _full_decision_evidence_gate(*, use_synthetic, use_news, use_ai, use_orderbook, reports, fx, usd):
    """Fail closed for decision mode when mandatory evidence is missing.

    Research/synthetic runs remain intentionally permissive; paper/shadow/production
    decision paths require complete, unique asset identities plus market, macro,
    news, and order-book evidence and AI when external AI is explicitly enabled.
    """
    from runtime_config import DECISION_MODE, REQUIRE_FULL_DECISION_EVIDENCE, ALLOW_EXTERNAL_AI
    asset_validation = validate_required_assets(reports or [])
    if use_synthetic or DECISION_MODE == "research" or not REQUIRE_FULL_DECISION_EVIDENCE:
        return {"ok": True, "reasons": [], "asset_validation": asset_validation}
    reasons=[]
    if fx is None: reasons.append("macro_fx_missing")
    if usd is None: reasons.append("global_market_context_missing")
    if not use_news: reasons.append("news_not_requested")
    if not use_orderbook: reasons.append("orderbook_not_requested")
    if ALLOW_EXTERNAL_AI and not use_ai: reasons.append("ai_not_requested")
    if not reports: reasons.append("no_asset_reports")
    if not asset_validation.get("ok"):
        reasons.append("four_asset_reports_incomplete")
    for item in reports or []:
        report = item[0] if isinstance(item, (tuple, list)) and item else item
        if report is None: reasons.append("null_asset_report")
    return {
        "ok": not reasons,
        "reasons": reasons,
        "asset_validation": asset_validation,
    }

def analyze_watchlist(use_synthetic=False,use_news=False,use_ai=False,silver_fund_symbol="سیلور",record_to_journal=True,horizon_days=None,notify_telegram=False,use_orderbook=False,strict_required_assets=True):
    from runtime_config import DECISION_MODE
    if horizon_days is None:
        from runtime_config import MEDIUM_HORIZON_DAYS
        horizon_days = MEDIUM_HORIZON_DAYS
    reports=[]
    try: usd=generate_synthetic_data(seed=103,drift=-.0001,vol=.004,start_price=100) if use_synthetic else fetch_usd_index()
    except Exception as e: print("DXY رد شد:",e); usd=None
    try: fx=generate_synthetic_data(seed=104,drift=.002,vol=.01,start_price=60000) if use_synthetic else fetch_usdt_irr_proxy(days_back=180)
    except Exception as e: print("USDT/IRT مستقل در دسترس نبود:",e); fx=None
    try: usd_irr=generate_synthetic_data(seed=105,drift=.001,vol=.008,start_price=58000) if use_synthetic else fetch_usd_irr_market_history(days_back=180)
    except Exception as e: print("USD آزاد در دسترس نبود:",e); usd_irr=None
    required_failures=[]
    try:
        fund=generate_synthetic_data(seed=101,drift=.0015,vol=.012,start_price=50000) if use_synthetic else fetch_tse_fund("عیار"); metal=generate_synthetic_data(seed=102,drift=.0006,vol=.008,start_price=2000) if use_synthetic else fetch_global_metal("GC=F"); r=analyze_gold_silver_fund("عیار (طلا)",fund,metal,usd,fx,use_news,as_of=pd.to_datetime(fund["date"].iloc[-1],utc=True,errors="coerce"),horizon_days=horizon_days,usd_free_market_df=usd_irr); from cost_model import round_trip_cost_bps; _attach_probability(r,fund,horizon_days,cost_bps=round_trip_cost_bps("عیار"),research_fit=False); _attach_source_quality(r,market="عیار",fund=fund,global_metal=metal,usd=usd,fx_usdt_irt=fx,usd_free_market_irt=usd_irr); r.metadata["data_sources"]={"usd_free_market_irt":usd_irr.attrs.get("provider") if usd_irr is not None else None,"usdt_irt":fx.attrs.get("provider") if fx is not None else None}; r.metadata["evidence_snapshot"]={"fund_last":float(fund.close.iloc[-1]),"metal_last":float(metal.close.iloc[-1]),"usd_free_market_irt_last":float(usd_irr.close.iloc[-1]) if usd_irr is not None else None,"usdt_irt_last":float(fx.close.iloc[-1]) if fx is not None else None}; r.metadata["_ai_price_history"]=fund.tail(168).copy(); reports.append((r,float(fund.close.iloc[-1])))
    except Exception as e:
        required_failures.append(f"عیار:{e}"); print("عیار رد شد:",e)
    try:
        fund=generate_synthetic_data(seed=201,drift=.0018,vol=.018,start_price=30000) if use_synthetic else _fetch_silver(silver_fund_symbol); metal=generate_synthetic_data(seed=202,drift=.0005,vol=.014,start_price=25) if use_synthetic else fetch_global_metal("SI=F"); r=analyze_gold_silver_fund(f"{silver_fund_symbol} (نقره)",fund,metal,usd,fx,use_news,as_of=pd.to_datetime(fund["date"].iloc[-1],utc=True,errors="coerce"),horizon_days=horizon_days); from cost_model import round_trip_cost_bps; _attach_probability(r,fund,horizon_days,cost_bps=round_trip_cost_bps("سیلور"),research_fit=False); _attach_source_quality(r,market="iran_silver",fund=fund,global_metal=metal,usd=usd,fx=fx); r.metadata["evidence_snapshot"]={"fund_last":float(fund.close.iloc[-1]),"metal_last":float(metal.close.iloc[-1])}; r.metadata["_ai_price_history"]=fund.tail(168).copy(); reports.append((r,float(fund.close.iloc[-1])))
    except Exception as e:
        required_failures.append(f"{silver_fund_symbol}:{e}"); print("سیلور رد شد:",e)
    try:
        if use_synthetic:
            btc_usdt=generate_synthetic_data(180,seed=301,drift=.0008,vol=.02,start_price=60000); btc_irt=generate_synthetic_data(180,seed=302,drift=.0008,vol=.02,start_price=3_600_000_000); eth_usdt=generate_synthetic_data(180,seed=401,drift=.0006,vol=.025,start_price=3000); eth_irt=generate_synthetic_data(180,seed=402,drift=.0008,vol=.025,start_price=180_000_000)
            crypto_fx_intraday=fx.copy() if fx is not None else None
        else:
            d=fetch_nobitex_dual_watchlist(); btc_usdt=d["BTCUSDT"]; btc_irt=d["BTCIRT"]; eth_usdt=d["ETHUSDT"]; eth_irt=d["ETHIRT"]
            try:
                crypto_fx_intraday=fetch_usdt_irt_intraday(days_back=180)
            except Exception as fx_error:
                crypto_fx_intraday=None
                print("USDT/IRT hourly cross-market feed unavailable:",fx_error)
        d={"BTCUSDT":btc_usdt,"BTCIRT":btc_irt,"ETHUSDT":eth_usdt,"ETHIRT":eth_irt}
        if crypto_fx_intraday is not None:
            d["USDTIRT"]=crypto_fx_intraday
        cross=build_cross_market_features(d) if "USDTIRT" in d else pd.DataFrame()
        for asset,usdt,irt in (("BTC",btc_usdt,btc_irt),("ETH",eth_usdt,eth_irt)):
            r=analyze_crypto(f"{asset}/Nobitex",usdt,use_news,use_orderbook and not use_synthetic and f"{asset}USDT",irt,crypto_fx_intraday,as_of=pd.to_datetime(irt["date"].iloc[-1],utc=True,errors="coerce"),horizon_days=horizon_days,usd_free_market_df=usd_irr,usdt_irt_reference_df=fx); extras=_cross_features_for_price(irt,cross,asset) if not cross.empty else None; _attach_probability(r,irt,horizon_days,extra_features=extras,cost_bps=round_trip_cost_bps(f"{asset}IRT"),research_fit=False); _attach_source_quality(r,market="nobitex",usdt=usdt,irt=irt,usdt_irt_reference=fx,usdt_irt_intraday=crypto_fx_intraday,usd_free_market_irt=usd_irr); r.metadata["quotes"]={"USDT":float(usdt.close.iloc[-1]),"IRT_toman":float(irt.close.iloc[-1])}; r.metadata["cross_market_latest"]=cross.iloc[-1].to_dict() if not cross.empty else {}; r.metadata["_ai_price_history"]=irt.tail(168).copy(); r.metadata["_ai_cross_history"]=cross.tail(120).copy(); reports.append((r,float(irt.close.iloc[-1])))
    except Exception as e: print("کریپتو دو-قیمتی رد شد:",e)
    validation = validate_required_assets(reports)
    if strict_required_assets and not validation["ok"]:
        raise RuntimeError(f"mandatory watchlist incomplete: missing={validation['missing']}, count={validation['count']}")
    if not strict_required_assets and not validation["ok"]:
        # Degraded observation mode is explicitly non-trading: partial watchlists
        # may be inspected but must never reach the decision/journal layers.
        return reports, ids if 'ids' in locals() else {}
    ai_results={}; decisions=[]
    if use_ai:
        from ai_second_opinion import get_independent_ai_opinion
        for r,_ in reports:
            try:
                ai_results[r.symbol]=get_independent_ai_opinion(
                    r.symbol, evidence=_ai_evidence(
                        r, r.metadata.get("quotes") or r.metadata.get("evidence_snapshot") or r.metadata.get("cross_market_latest"),
                        price_df=r.metadata.get("_ai_price_history"),
                        cross_df=r.metadata.get("_ai_cross_history"),
                    )
                )
            except Exception as e: print("AI رد شد:",e)
    ids={}
    gate = _full_decision_evidence_gate(use_synthetic=use_synthetic, use_news=use_news, use_ai=use_ai, use_orderbook=use_orderbook, reports=reports, fx=fx, usd=usd)
    if not gate["ok"]:
        for r, _price in reports:
            r.metadata["decision_gate"] = {"status": "NO_TRADE", "reasons": gate["reasons"]}
            r.recommendation = "HOLD"
            r.metadata["no_trade_reason_codes"] = list(gate["reasons"])
        if DECISION_MODE != "research" and record_to_journal:
            record_to_journal = False
    for r,price in reports:
        print(f"{r.symbol}: score={r.final_score:+.3f}, p_up={(r.probability_up or .5)*100:.1f}% -> {r.recommendation}")
        d = None
        if r.symbol in ai_results:
            from decision_engine import make_final_decision,print_final_decision; d=make_final_decision(r,ai_results[r.symbol]); print_final_decision(d); decisions.append(d); ai_score=d.ai_score
        else:
            from decision_engine import make_final_decision
            d=make_final_decision(r,{}); ai_score=None
        # Expose the exact core arbiter decision to downstream UI/API consumers.
        # This is metadata only: no scoring or risk logic is changed here.
        r.metadata["final_decision"] = dict(getattr(d, "__dict__", {}) or {})
        if record_to_journal:
            ids[r.symbol]=trade_journal.record_analysis(r,float(price),horizon_days=horizon_days,ai_score=ai_score,timeframe_minutes=(int((r.metadata.get("probability_model", {}) or {}).get("horizon_spec", {}).get("timeframe_minutes",1440))),decision=d)
    if notify_telegram and decisions:
        try:
            from telegram_notifier import send_watchlist_summary; send_watchlist_summary(decisions)
        except Exception as e: print("Telegram رد شد:",e)
    return reports,ids
def check_journal_and_learn(use_synthetic=False):
    trade_journal.auto_check_outcomes(lambda s:_current_price_for_journal(s,use_synthetic),history_fetcher_fn=lambda s:_history_for_journal(s,use_synthetic)); print(trade_journal.learn_from_journal()); print(trade_journal.learn_source_trust())
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--synthetic",action="store_true"); p.add_argument("--use-news",action="store_true"); p.add_argument("--use-ai",action="store_true"); p.add_argument("--use-orderbook",action="store_true"); p.add_argument("--silver-symbol",default="سیلور"); p.add_argument("--horizon-days",type=int,default=5); p.add_argument("--no-journal",action="store_true"); p.add_argument("--check-journal",action="store_true"); p.add_argument("--notify-telegram",action="store_true"); a=p.parse_args(); check_journal_and_learn(a.synthetic) if a.check_journal else analyze_watchlist(a.synthetic,a.use_news,a.use_ai,a.silver_symbol,not a.no_journal,a.horizon_days,a.notify_telegram,a.use_orderbook)
