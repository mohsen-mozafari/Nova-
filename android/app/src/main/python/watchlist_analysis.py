"""End-to-end four-asset watchlist: AYAAR, configured silver ETF, BTC, ETH."""
import argparse,hashlib,os
import pandas as pd
from data_fetcher import fetch_tse_fund,fetch_tse_latest_quote,fetch_global_metal,fetch_usd_index,fetch_nobitex,fetch_nobitex_stats,fetch_nobitex_trades,fetch_crypto_ticker,fetch_usd_irr_proxy,fetch_nobitex_dual_watchlist,generate_synthetic_data,build_cross_market_features
from multi_horizon import fit_all_horizons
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


def _latest_crypto_quote(asset, fallback_price, provider="Nobitex", synthetic=False, fallback_timestamp=None):
    """Fresh spot quote with exchange event time where the provider exposes one."""
    import pandas as pd
    now = pd.Timestamp.now(tz="UTC")
    if synthetic:
        return float(fallback_price), {
            "provider": "Synthetic demo", "unit": "قیمت مصنوعی",
            "updated_at": now.isoformat(), "fetched_at": now.isoformat(),
            "is_live_quote": False, "day_change_pct": None, "timestamp_status": "synthetic",
        }
    errors = []
    try:
        stats = fetch_nobitex_stats(str(asset).lower(), "rls")
        raw = float(stats.get("latest_price") or 0.0)
        if raw > 0:
            last_trade_at, age_seconds = None, None
            try:
                trades = fetch_nobitex_trades(str(asset).upper() + "IRT")
                last_trade_at = trades.get("last_trade_at")
                if last_trade_at:
                    stamp = pd.to_datetime(last_trade_at, utc=True, errors="coerce")
                    if pd.notna(stamp):
                        last_trade_at = stamp.isoformat()
                        age_seconds = max(0.0, (now - stamp).total_seconds())
                    else:
                        last_trade_at = None
            except Exception as exc:
                errors.append(f"Nobitex trade timestamp: {type(exc).__name__}: {exc}")
            verified = last_trade_at is not None and age_seconds is not None
            return raw / 10.0, {
                "provider": "Nobitex /market/stats", "unit": "تومان",
                "updated_at": last_trade_at, "last_trade_at": last_trade_at,
                "fetched_at": now.isoformat(), "age_seconds": age_seconds,
                "timestamp_source": "Nobitex /v2/trades",
                "timestamp_status": "verified" if verified else "unverified",
                "is_live_quote": bool(verified and age_seconds <= 24 * 3600),
                "day_change_pct": float(stats.get("day_change_pct") or 0.0),
                "day_low": float(stats.get("day_low") or 0.0) / 10.0,
                "day_high": float(stats.get("day_high") or 0.0) / 10.0,
                "fallback_reason": " | ".join(errors)[:300] or None,
                "conversion_note": "Nobitex quote currency RLS (rial) divided by 10 to display toman",
            }
        errors.append("Nobitex returned no positive quote")
    except Exception as exc:
        errors.append(f"Nobitex: {type(exc).__name__}: {exc}")
    try:
        ticker = fetch_crypto_ticker(f"{asset}/USDT", "binance")
        stamp = pd.to_datetime(ticker.get("last_trade_at"), utc=True, errors="coerce")
        age_seconds = max(0.0, (now - stamp).total_seconds()) if pd.notna(stamp) else None
        verified = age_seconds is not None
        return float(ticker["price"]), {
            "provider": ticker.get("provider", "Binance public ticker"), "unit": "USDT",
            "updated_at": stamp.isoformat() if verified else None,
            "last_trade_at": stamp.isoformat() if verified else None,
            "fetched_at": now.isoformat(), "age_seconds": age_seconds,
            "timestamp_source": ticker.get("timestamp_source", "unknown"),
            "timestamp_status": "verified" if verified else "unverified",
            "is_live_quote": bool(verified and age_seconds <= 24 * 3600),
            "day_change_pct": None, "fallback_reason": " | ".join(errors)[:300] or None,
        }
    except Exception as exc:
        errors.append(f"Binance: {type(exc).__name__}: {exc}")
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
    """Build a transparent provisional research view; never confuse it with trade eligibility."""
    chart_values, news_values, macro_values, evidence_components = [], [], [], []
    category_raw_weight = {"chart": 0.0, "news": 0.0, "macro": 0.0}
    category_effective_weight = {"chart": 0.0, "news": 0.0, "macro": 0.0}
    minimum_component_quality = 0.35
    symbol = str(getattr(report, "symbol", "") or "")
    normalized_symbol = symbol.lower()
    target_asset = (
        "silver" if "سیلور" in symbol or "نقره" in symbol.lower() else
        "gold" if "عیار" in symbol or "طلا" in symbol.lower() else
        "btc" if "btc" in symbol.lower() else
        "eth" if "eth" in symbol.lower() else "crypto"
    )
    macro_tokens = (
        "dxy", "usd", "دلار", "ریال", "تتر", "فلز جهانی", "قدرت نسبی",
        "nav", "صرف/کسر", "واگرایی", "cross-market", "premium", "ارزش ریال",
    )
    risk_tokens = ("نوسان", "ریسک", "volatility", "drawdown")

    for factor in list(getattr(report, "factors", []) or []):
        name = str(getattr(factor, "name", "عامل"))
        normalized_name = name.lower()
        meta = getattr(factor, "metadata", {}) or {}
        try:
            quality = float(meta.get("quality", 1.0))
        except (TypeError, ValueError):
            quality = 0.0
        quality = max(0.0, min(1.0, quality)) if pd.notna(quality) else 0.0
        raw_weight = max(0.0, float(meta.get("raw_weight", getattr(factor, "weight", 0.0)) or 0.0))
        effective_weight = max(
            0.0,
            float(meta.get("effective_weight", raw_weight * quality) or 0.0),
        )
        score = max(-1.0, min(1.0, float(getattr(factor, "score", 0.0) or 0.0)))
        is_news = any(token in normalized_name for token in ("خبر", "اخبار", "news"))
        is_risk = bool(meta.get("directional") is False) or any(token in normalized_name for token in risk_tokens)
        kind = (
            "news" if is_news else
            "risk" if is_risk else
            "macro" if any(token in normalized_name for token in macro_tokens) else
            "chart"
        )
        if kind in category_raw_weight and raw_weight > 0:
            category_raw_weight[kind] += raw_weight
        eligible = (
            kind in category_raw_weight
            and raw_weight > 0
            and quality >= minimum_component_quality
            and effective_weight > 0
        )
        if eligible:
            category_effective_weight[kind] += effective_weight
            target_values = news_values if kind == "news" else macro_values if kind == "macro" else chart_values
            target_values.append((score, effective_weight))

        report_meta = getattr(report, "metadata", {}) or {}
        source_map = report_meta.get("data_sources") or {}
        crypto_source = report_meta.get("data_source") or {}
        if is_news:
            default_provider = str(meta.get("provider") or "RSS اقتصادی · ناشران ایرانی و بین‌المللی")
        elif kind == "risk":
            default_provider = "OHLCV دارایی · محاسبهٔ نوسان و افت"
        elif any(token in normalized_name for token in ("dxy", "قدرت دلار", "usd")):
            default_provider = str(source_map.get("usd_index") or "Yahoo Finance · شاخص دلار")
        elif any(token in normalized_name for token in ("ریال", "تتر", "usdt/irt")):
            default_provider = str(source_map.get("usdt_irt") or "Nobitex · نرخ USDT/IRT")
        elif any(token in normalized_name for token in ("فلز جهانی", "قدرت نسبی")):
            default_provider = str(source_map.get("global_metal") or "Yahoo Finance · قرارداد فلز جهانی")
        elif "nav" in normalized_name or "صرف/کسر" in normalized_name:
            default_provider = str(source_map.get("fund") or "TSETMC · اطلاعات صندوق و NAV")
        elif any(token in normalized_name for token in ("عمق بازار", "جریان معاملات", "order book", "trade flow")):
            default_provider = "Nobitex · دفتر سفارش و معاملات اجراشده"
        elif "btc" in normalized_symbol or "eth" in normalized_symbol:
            default_provider = str(crypto_source.get("primary_provider") or "منبع کندل ثبت‌شده برای دارایی")
        else:
            default_provider = str(source_map.get("fund") or "منبع تاریخچهٔ دارایی")
        if kind == "risk":
            exclusion_reason = "non_directional_risk_context"
        elif raw_weight <= 0:
            exclusion_reason = "factor_disabled_by_design"
        elif quality < minimum_component_quality:
            exclusion_reason = "component_quality_below_0.35"
        elif effective_weight <= 0:
            exclusion_reason = "non_positive_effective_weight"
        else:
            exclusion_reason = None
        evidence_components.append({
            "name": name, "kind": kind,
            "score": round(score, 4), "raw_weight": round(raw_weight, 4),
            "quality": round(quality, 4),
            "effective_weight": round(effective_weight if eligible else 0.0, 4),
            "included_in_score": bool(eligible),
            "exclusion_reason": exclusion_reason,
            "provider": str(meta.get("provider") or meta.get("source") or default_provider),
            "source": str(meta.get("source") or meta.get("data_source") or ""),
            "detail": str(getattr(factor, "detail", "") or "")[:500],
        })

    def weighted(items):
        total = sum(weight for _, weight in items)
        return sum(score * weight for score, weight in items) / total if total else None

    chart_score = weighted(chart_values)
    news_score = weighted(news_values)
    macro_score = weighted(macro_values)

    research = web_research if isinstance(web_research, dict) else {}
    requested_asset = symbol
    web_asset = str(research.get("asset") or "")
    web_matches_asset = bool(web_asset and (
        web_asset.lower() in requested_asset.lower() or requested_asset.lower() in web_asset.lower()
    ))
    web_items = (research.get("results") or [])[:30] if web_matches_asset else []
    web_scores, web_evidence = [], []
    try:
        from news_analyzer import _economic_news_relevance, score_text_sentiment
    except Exception:
        _economic_news_relevance = None
        score_text_sentiment = _web_result_sentiment
    for item in web_items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "")
        description = str(item.get("description") or "")
        preview = str(item.get("content_preview") or item.get("markdown") or "")
        text = f"{title} {description} {preview[:1800]}"
        try:
            relevance = (
                float(_economic_news_relevance(text, target_asset))
                if callable(_economic_news_relevance) else 1.0
            )
        except Exception:
            relevance = 0.0
        if relevance <= 0:
            continue
        try:
            sentiment = float(score_text_sentiment(text))
        except Exception:
            sentiment = _web_result_sentiment(item)
        web_scores.append((max(-1.0, min(1.0, sentiment)), relevance))
        url = str(item.get("url") or "")
        source = str(item.get("source") or item.get("domain") or "")
        if source.lower() in {"web", "news"}:
            try:
                from urllib.parse import urlparse
                source = urlparse(url).netloc or source
            except Exception:
                pass
        web_evidence.append({
            "title": title[:260],
            "source": source or "وب",
            "url": url,
            "published_at": str(item.get("published_at") or ""),
            "sentiment": round(float(sentiment), 4),
            "relevance": round(float(relevance), 3),
        })
    web_total = sum(weight for _, weight in web_scores)
    web_score = (
        sum(score * weight for score, weight in web_scores) / web_total
        if web_total else None
    )

    base_category_weights = {"chart": 0.45, "news": 0.25, "macro": 0.15, "web": 0.15}
    category_scores = {
        "chart": chart_score, "news": news_score,
        "macro": macro_score, "web": web_score,
    }
    category_coverage = {}
    for category, base_weight in base_category_weights.items():
        score = category_scores[category]
        if category in category_raw_weight:
            raw = category_raw_weight[category]
            ratio = min(1.0, category_effective_weight[category] / raw) if raw > 0 else 0.0
        elif category == "web":
            ratio = min(1.0, len(web_scores) / 2.0) if web_scores else 0.0
        else:
            ratio = 0.0
        category_coverage[category] = round(base_weight * ratio, 4) if score is not None else 0.0
    available = [
        (score, category_coverage[category])
        for category, score in category_scores.items()
        if score is not None and category_coverage[category] > 0
    ]
    coverage = sum(weight for _, weight in available)
    total = sum(weight for _, weight in available)
    combined = sum(score * weight for score, weight in available) / total if total else 0.0
    quality = float(data_quality if data_quality is not None else getattr(report, "data_quality", 0.0) or 0.0)
    quality = max(0.0, min(1.0, quality))
    limitations = []
    if chart_score is None:
        limitations.append("chart_evidence_unavailable_or_low_quality")
    if news_score is None:
        limitations.append("news_unavailable_or_low_quality")
    if macro_score is None:
        limitations.append("macro_evidence_unavailable_or_low_quality")
    if web_score is None:
        limitations.append("web_unavailable_or_asset_mismatch")
    minimum_coverage = 0.75
    if coverage < minimum_coverage:
        limitations.append("partial_evidence_coverage")
    stale_quote = price_age_seconds is not None and price_age_seconds > 24 * 3600
    unverified_quote = price_timestamp_status is not None and price_timestamp_status != "verified"
    if stale_quote:
        limitations.append("market_price_older_than_24_hours")
    if unverified_quote:
        limitations.append("quote_timestamp_unverified")

    # Give an initial research opinion from valid chart/economic evidence where
    # possible. This is deliberately separate from the stricter trade-eligibility gate.
    research_blocked = chart_score is None or quality < 0.35
    recommendation = "WAIT" if research_blocked else (
        "BUY" if combined >= 0.12 else "SELL" if combined <= -0.12 else "WAIT"
    )
    supported = (
        not research_blocked
        and coverage >= minimum_coverage
        and quality >= 0.65
        and not stale_quote
        and not unverified_quote
    )
    research_status = "UNAVAILABLE" if research_blocked else "SUPPORTED" if supported else "PRELIMINARY"
    trade_eligible = bool(supported)
    labels = {
        "BUY": "تمایل صعودی · نظر مقدماتی" if not supported else "تمایل صعودی · شواهد چندمنبعی",
        "SELL": "تمایل نزولی · نظر مقدماتی" if not supported else "تمایل نزولی · شواهد چندمنبعی",
        "WAIT": "خنثی یا متعارض · شواهد موجود",
    }
    return {
        "recommendation": recommendation, "label": labels[recommendation],
        "research_status": research_status, "trade_eligible": trade_eligible,
        "score": None if research_blocked else round(float(combined), 4),
        "evidence_strength_pct": None if research_blocked else round(abs(float(combined)) * 100.0, 1),
        "is_probability": False,
        "chart_score": None if chart_score is None else round(float(chart_score), 4),
        "news_score": None if news_score is None else round(float(news_score), 4),
        "macro_score": None if macro_score is None else round(float(macro_score), 4),
        "web_score": None if web_score is None else round(float(web_score), 4),
        "evidence_coverage": round(coverage, 2),
        "evidence_category_coverage": category_coverage,
        "minimum_directional_coverage": minimum_coverage,
        "minimum_component_quality": minimum_component_quality,
        "data_quality": round(quality, 3),
        "limitations": limitations,
        "method": "chart 45% · asset-relevant economic news 25% · macro/FX/cross-market 15% · asset-specific web 15%; component coverage is reduced by missing/low-quality factor inputs; factors below quality 0.35 excluded; available evidence renormalized; trade eligibility requires >=75% coverage and quality >=0.65",
        "evidence_components": evidence_components,
        "web_asset": web_asset if web_matches_asset else None,
        "web_evidence": web_evidence,
    }

def _attach_source_quality(report, market=None, **sources):
    """Record source timestamps/ages and conservative quality metadata.

    `market` is explicit for OHLCV quality evaluation; the previous implementation
    referenced an out-of-scope `symbol` variable and silently converted that bug into
    a 0.5 quality score. Quality failures are now fail-closed (0.0) and diagnosable.
    """
    import pandas as pd
    qualities=[]
    quality_map={}
    from market_quality import evaluate_ohlcv_quality
    explicit_market = str(market).lower() if market else None
    for name, df in sources.items():
        q=1.0
        last_ts=None
        error=None
        try:
            if df is None or len(df)==0:
                q=0.0
                error="empty_source"
            elif all(c in df.columns for c in ["date","open","high","low","close","volume"]):
                mkt = explicit_market or ("nobitex" if "irt" in name.lower() or "usdt" in name.lower() else "tse")
                q = float(evaluate_ohlcv_quality(df, market=mkt, as_of=report.metadata.get("as_of")).score)
                ts = pd.to_datetime(df["date"], utc=True, errors="coerce").dropna()
                if not ts.empty:
                    last_ts=ts.iloc[-1].isoformat()
            elif "date" in df.columns:
                ts=pd.to_datetime(df["date"], utc=True, errors="coerce").dropna()
                if not ts.empty:
                    last_ts=ts.iloc[-1].isoformat()
                    ref_ts = pd.to_datetime(report.metadata.get("as_of"), utc=True, errors="coerce") if report.metadata.get("as_of") else pd.Timestamp.now(tz="UTC")
                    if pd.isna(ref_ts): ref_ts = pd.Timestamp.now(tz="UTC")
                    age_hours=max(0.0,(ref_ts-ts.iloc[-1]).total_seconds()/3600)
                    if age_hours>168: q=0.7
                    elif age_hours>72: q=0.85
        except Exception as exc:
            q=0.0
            error=f"{type(exc).__name__}: {exc}"
        age_seconds=None
        if last_ts:
            try:
                reference = pd.to_datetime(report.metadata.get("as_of"), utc=True, errors="coerce") if report.metadata.get("as_of") else pd.NaT
                if pd.isna(reference): reference = pd.Timestamp.now(tz="UTC")
                age_seconds=max(0.0,(reference-pd.to_datetime(last_ts,utc=True)).total_seconds())
            except Exception:
                age_seconds=None
        quality_map[name]={
            "quality":round(max(0.0,min(1.0,q)),3),
            "last_timestamp":last_ts,
            "age_seconds":age_seconds,
            "freshness_score":round(max(0.0,min(1.0,1.0-(age_seconds/604800.0 if age_seconds is not None else 1.0))),3),
            "error":error,
        }
        qualities.append(max(0.0,min(1.0,q)))
    source_quality=float(sum(qualities)/len(qualities)) if qualities else 0.0
    report.data_quality=min(float(report.data_quality), source_quality)
    report.metadata["source_quality"] = quality_map
    report.metadata["data_quality_gate"] = {"value":round(report.data_quality,3)}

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


def validate_required_assets(reports, *, required_symbols=("عیار", "سیلور", "BTC", "ETH")):
    """Fail-closed validation for the mandatory four-asset watchlist."""
    symbols={str(getattr(r,"symbol","")).strip().upper() for r,_ in reports}
    missing=[]
    joined=" ".join(symbols)
    for required in required_symbols:
        if str(required).upper() not in joined:
            missing.append(str(required))
    return {"ok": not missing and len(reports)==4, "missing": missing, "count": len(reports), "symbols": sorted(symbols)}


def _full_decision_evidence_gate(*, use_synthetic, use_news, use_ai, use_orderbook, reports, fx, usd, ai_results=None):
    """Require the four core assets; optional research feeds never erase local analysis."""
    required_ok=len(reports or [])==4 and all(report is not None for report,_ in reports)
    optional_missing=[]
    if fx is None: optional_missing.append("macro_fx_missing")
    if usd is None: optional_missing.append("global_market_context_missing")
    if not use_news: optional_missing.append("news_not_requested")
    if not use_orderbook: optional_missing.append("orderbook_not_requested")
    if use_ai and (not ai_results or len(ai_results)<len(reports or [])): optional_missing.append("ai_second_opinion_unavailable")
    return {"ok":bool(required_ok),"reasons":[] if required_ok else ["four_asset_reports_incomplete"],"optional_missing":optional_missing,"decision_policy":"research_signal_separate_from_trade_risk_gate"}


def analyze_watchlist(use_synthetic=False,use_news=False,use_ai=False,silver_fund_symbol="سیلور",record_to_journal=True,horizon_days=None,notify_telegram=False,use_orderbook=False,strict_required_assets=True):
    from runtime_config import DECISION_MODE
    if horizon_days is None:
        from runtime_config import MEDIUM_HORIZON_DAYS
        horizon_days = MEDIUM_HORIZON_DAYS
    reports=[]
    from cost_model import round_trip_cost_bps
    required_failures=[]
    macro_failures=[]
    ai_failures=[]
    provider_fallbacks=[]
    crypto_source_by_asset={}
    try:
        usd=generate_synthetic_data(seed=103,drift=-.0001,vol=.004,start_price=100) if use_synthetic else fetch_usd_index()
    except Exception as e:
        macro_failures.append({"provider":"DXY","error":f"{type(e).__name__}: {e}"[:320]})
        print("DXY رد شد:",e); usd=None
    try:
        fx=generate_synthetic_data(seed=104,drift=.002,vol=.01,start_price=60000) if use_synthetic else fetch_usd_irr_proxy()
    except Exception as e:
        macro_failures.append({"provider":"USDTIRT / نوبیتکس","error":f"{type(e).__name__}: {e}"[:320]})
        print("USDTIRT رد شد:",e); fx=None
    try:
        fund = generate_synthetic_data(seed=101,drift=.0015,vol=.012,start_price=50000) if use_synthetic else fetch_tse_fund("عیار")
    except Exception as exc:
        required_failures.append({"provider":"TSETMC · صندوق عیار","error":f"{type(exc).__name__}: {exc}"[:320]})
        fund = None
    if fund is not None:
        metal = None
        if use_synthetic:
            metal = generate_synthetic_data(seed=102,drift=.0006,vol=.008,start_price=2000)
        else:
            try: metal = fetch_global_metal("GC=F")
            except Exception as exc:
                macro_failures.append({"provider":"Yahoo Finance · طلای جهانی (اختیاری)","error":f"{type(exc).__name__}: {exc}"[:320]})
        try:
            r = analyze_gold_silver_fund("عیار (طلا)",fund,metal,usd,fx,use_news,as_of=pd.to_datetime(fund["date"].iloc[-1],utc=True,errors="coerce"),horizon_days=horizon_days)
            _attach_probability(r,fund,horizon_days,cost_bps=round_trip_cost_bps("عیار"),research_fit=False)
            sources={"fund":fund}
            if metal is not None: sources["global_metal"]=metal
            if usd is not None: sources["usd"]=usd
            if fx is not None: sources["fx"]=fx
            _attach_source_quality(r,market="عیار",**sources)
            r.metadata["data_sources"]={"fund":"TSETMC","global_metal":"Yahoo Finance" if metal is not None else None,"usd_index":"Yahoo Finance" if usd is not None else None,"usdt_irt":"Nobitex" if fx is not None else None}
            fund_price,price_quote=_tsetmc_price_quote(fund,"عیار")
            r.metadata["price_quote"]=price_quote
            r.metadata["evidence_snapshot"]={"fund_last":float(fund.close.iloc[-1]),"display_price":fund_price,"metal_last":float(metal.close.iloc[-1]) if metal is not None else None}
            r.metadata["_ai_price_history"]=fund.tail(168).copy()
            reports.append((r,float(fund_price)))
        except Exception as exc:
            required_failures.append({"provider":"تحلیل صندوق عیار","error":f"{type(exc).__name__}: {exc}"[:360]})
    try:
        fund = generate_synthetic_data(seed=201,drift=.0018,vol=.018,start_price=30000) if use_synthetic else _fetch_silver(silver_fund_symbol)
    except Exception as exc:
        required_failures.append({"provider":"TSETMC · صندوق سیلور","error":f"{type(exc).__name__}: {exc}"[:320]})
        fund = None
    if fund is not None:
        metal = None
        if use_synthetic:
            metal = generate_synthetic_data(seed=202,drift=.0005,vol=.014,start_price=25)
        else:
            try: metal = fetch_global_metal("SI=F")
            except Exception as exc:
                macro_failures.append({"provider":"Yahoo Finance · نقرهٔ جهانی (اختیاری)","error":f"{type(exc).__name__}: {exc}"[:320]})
        try:
            report = analyze_gold_silver_fund(f"{silver_fund_symbol} (نقره)",fund,metal,usd,fx,use_news,as_of=pd.to_datetime(fund["date"].iloc[-1],utc=True,errors="coerce"),horizon_days=horizon_days)
            _attach_probability(report,fund,horizon_days,cost_bps=round_trip_cost_bps("سیلور"),research_fit=False)
            sources={"fund":fund}
            if metal is not None: sources["global_metal"]=metal
            if usd is not None: sources["usd"]=usd
            if fx is not None: sources["fx"]=fx
            _attach_source_quality(report,market="iran_silver",**sources)
            report.metadata["data_sources"]={"fund":"TSETMC","global_metal":"Yahoo Finance" if metal is not None else None,"usd_index":"Yahoo Finance" if usd is not None else None,"usdt_irt":"Nobitex" if fx is not None else None}
            fund_price,price_quote=_tsetmc_price_quote(fund,silver_fund_symbol)
            report.metadata["price_quote"]=price_quote
            report.metadata["evidence_snapshot"]={"fund_last":float(fund.close.iloc[-1]),"display_price":fund_price,"metal_last":float(metal.close.iloc[-1]) if metal is not None else None}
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
            d={"BTCUSDT":btc_usdt,"BTCIRT":btc_irt,"ETHUSDT":eth_usdt,"ETHIRT":eth_irt,"USDTIRT":fx}
        else:
            # Fetch each asset independently; public Binance spot candles are the
            # no-key fallback when Nobitex cannot provide the dual quote.
            d={}
            for asset in ("BTC","ETH"):
                try:
                    asset_data, source_info = _fetch_crypto_history(asset, days_back=180)
                    d.update(asset_data)
                    crypto_source_by_asset[asset] = source_info
                    if source_info.get("fallback_used"):
                        provider_fallbacks.append({"asset":asset, **source_info})
                except Exception as exc:
                    required_failures.append({
                        "provider": f"نوبیتکس / Binance · {asset}",
                        "error": f"{type(exc).__name__}: {exc}"[:420],
                    })
            try:
                d["USDTIRT"] = fetch_nobitex("USDTIRT", resolution="60", days_back=180, to_toman=True)
            except Exception as exc:
                macro_failures.append({
                    "provider": "نوبیتکس · USDTIRT ساعتی",
                    "error": f"{type(exc).__name__}: {exc}"[:420],
                })
        crypto_fx=d.get("USDTIRT") if d.get("USDTIRT") is not None else fx
        if crypto_fx is not None:
            fx=crypto_fx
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
                primary_df=irt if irt is not None else usdt
                primary_is_nobitex=irt is not None
                provider_name="Nobitex" if primary_is_nobitex else source_info.get("primary_provider","Binance")
                report=analyze_crypto(
                    f"{asset}/{provider_name}",primary_df,use_news,
                    (f"{asset}USDT" if use_orderbook and not use_synthetic and primary_is_nobitex else None),
                    irt if primary_is_nobitex else None,
                    crypto_fx if primary_is_nobitex else None,
                    as_of=pd.to_datetime(primary_df["date"].iloc[-1],utc=True,errors="coerce"),
                    horizon_days=horizon_days,
                )
                extras=_cross_features_for_price(irt,cross,asset) if primary_is_nobitex and irt is not None and not cross.empty else None
                quote_symbol=f"{asset}IRT" if primary_is_nobitex else f"{asset}USDT"
                _attach_probability(report,primary_df,horizon_days,extra_features=extras,cost_bps=round_trip_cost_bps(quote_symbol),research_fit=False)
                quality_sources={"primary":primary_df}
                if usdt is not None and irt is not None:
                    quality_sources={"usdt":usdt,"irt":irt}
                    if crypto_fx is not None: quality_sources["fx"]=crypto_fx
                _attach_source_quality(report,market="nobitex" if primary_is_nobitex else "crypto",**quality_sources)
                report.metadata["quotes"]={}
                if usdt is not None: report.metadata["quotes"]["USDT"]=float(usdt.close.iloc[-1])
                if irt is not None: report.metadata["quotes"]["IRT_toman"]=float(irt.close.iloc[-1])
                live_price,live_quote=_latest_crypto_quote(asset,float(primary_df.close.iloc[-1]),provider=provider_name,synthetic=use_synthetic,fallback_timestamp=primary_df["date"].iloc[-1])
                report.metadata["price_quote"]=live_quote
                report.metadata["data_source"]=dict(source_info)
                report.metadata["cross_market_latest"]=cross.iloc[-1].to_dict() if primary_is_nobitex and not cross.empty else {}
                report.metadata["_ai_price_history"]=primary_df.tail(168).copy()
                report.metadata["_ai_cross_history"]=cross.tail(120).copy() if primary_is_nobitex and not cross.empty else None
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
            "message": "دادهٔ یک یا چند دارایی دریافت نشد؛ گزارش ناقص فقط برای عیب‌یابی است و تصمیم معاملاتی صادر نشده است.",
        }
        return reports, {"_diagnostics": diagnostics}
    # External web evidence is queried independently for each instrument.
    web_research_by_asset = {}
    if use_news and not use_synthetic and os.environ.get("FIRECRAWL_API_KEY", "").strip():
        from mobile_research import firecrawl_search
        for report, _price in reports:
            symbol = str(getattr(report, "symbol", ""))
            if "BTC" in symbol.upper():
                query, asset_key = "Bitcoin BTC spot market price liquidity ETF flows macro latest market research", "BTC"
            elif "ETH" in symbol.upper():
                query, asset_key = "Ethereum ETH spot market price network activity ETF flows macro latest market research", "ETH"
            elif "سیلور" in symbol or "نقره" in symbol:
                query, asset_key = "صندوق سیلور نقره ایران قیمت NAV معاملات TSETMC اخبار بازار جهانی نقره", "سیلور"
            else:
                query, asset_key = "صندوق عیار طلا ایران قیمت NAV معاملات TSETMC اخبار بازار جهانی طلا", "عیار"
            try:
                result = firecrawl_search(query, limit=8)
                web_research_by_asset[asset_key] = {
                    **(result if isinstance(result, dict) else {"results": []}),
                    "asset": asset_key, "query": query,
                }
            except Exception as exc:
                web_research_by_asset[asset_key] = {
                    "results": [], "count": 0, "asset": asset_key, "query": query,
                    "error": f"{type(exc).__name__}: {str(exc)[:220]}",
                }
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
            except Exception as e:
                ai_failures.append({"provider":"AI second opinion","symbol":str(r.symbol),"error":f"{type(e).__name__}: {e}"[:320]})
                print("AI رد شد:",e)
    ids={}
    gate = _full_decision_evidence_gate(use_synthetic=use_synthetic, use_news=use_news, use_ai=use_ai, use_orderbook=use_orderbook, reports=reports, fx=fx, usd=usd, ai_results=ai_results)
    if not gate["ok"]:
        for r, _price in reports:
            r.metadata["decision_gate"] = {"status": "NO_TRADE", "reasons": gate["reasons"]}
        if DECISION_MODE != "research" and record_to_journal:
            record_to_journal = False
    for r, price in reports:
        price_quote = r.metadata.get("price_quote") or {}
        research_signal = _build_internal_research_signal(
            r, r.metadata.get("web_research") or {},
            data_quality=getattr(r, "data_quality", 0.0),
            price_age_seconds=price_quote.get("age_seconds"),
            price_timestamp_status=price_quote.get("timestamp_status")
                if price_quote.get("timestamp_status") != "verified" else None,
        )
        r.metadata["internal_research_signal"] = research_signal

        from decision_engine import make_final_decision
        if r.symbol in ai_results:
            d = make_final_decision(r, ai_results[r.symbol])
            ai_score = d.ai_score
            r.metadata["ai_second_opinion"] = (
                dict(ai_results[r.symbol]) if isinstance(ai_results[r.symbol], dict)
                else {"summary": str(ai_results[r.symbol])[:1200]}
            )
        else:
            d = make_final_decision(r, {})
            ai_score = None

        reasons = []
        if not gate["ok"]:
            reasons.extend(gate["reasons"])
        if not research_signal.get("trade_eligible"):
            status = str(research_signal.get("research_status") or "PRELIMINARY")
            if status == "UNAVAILABLE":
                reasons.append("core_chart_evidence_unavailable_or_low_quality")
            if float(research_signal.get("evidence_coverage", 0.0)) < float(research_signal.get("minimum_directional_coverage", 0.75)):
                reasons.append("research_evidence_coverage_below_0.75")
            if float(research_signal.get("data_quality", 0.0)) < 0.65:
                reasons.append("research_data_quality_below_0.65")
            reasons.extend(
                item for item in research_signal.get("limitations", [])
                if item in {"market_price_older_than_24_hours", "quote_timestamp_unverified"}
            )

        decision_engine_blocked = str(getattr(d, "risk_gate", "")).startswith("blocked")
        if decision_engine_blocked and not reasons:
            reasons.append(str(getattr(d, "risk_gate", "blocked:decision_engine")))
        if reasons or decision_engine_blocked:
            unique_reasons = list(dict.fromkeys(reasons))
            r.metadata["decision_gate"] = {
                "status": "NO_TRADE",
                "reasons": unique_reasons,
                "optional_missing": list(gate.get("optional_missing") or []),
                "research_status": research_signal.get("research_status"),
                "trade_eligible": bool(research_signal.get("trade_eligible")),
            }
            # Preserve the decision engine's specific risk reason when the research
            # coverage itself is sufficient; otherwise explain the research block.
            if not research_signal.get("trade_eligible") or not gate["ok"]:
                d.label = "نظر پژوهشی موجود است؛ ورود معاملاتی مجاز نیست"
                d.reasoning = (
                    str(d.reasoning or "") + " | کنترل NOVA: "
                    + "، ".join(unique_reasons)
                    + ". نظر پژوهشی مقدماتی جداگانه نمایش داده می‌شود؛ تا تکمیل شواهد، معامله‌ای مجاز نیست."
                ).strip(" |")
                d.risk_gate = "blocked:research_evidence" if gate["ok"] else "blocked:evidence_gate"
                d.action_type = "NO_ACTION"
                d.confidence_pct = min(float(getattr(d, "confidence_pct", 0.0) or 0.0), 49.0)
                d.success_probability_pct = None
                d.probability_profitable_pct = None
                d.expected_net_return_pct = None
                d.expected_long_net_return_pct = None
                d.expected_exit_net_return_pct = None
            r.metadata["no_trade_reason_codes"] = unique_reasons
        else:
            r.metadata["decision_gate"] = {
                "status": "READY",
                "reasons": [],
                "optional_missing": list(gate.get("optional_missing") or []),
                "research_status": research_signal.get("research_status"),
                "trade_eligible": True,
            }

        r.metadata["final_decision"] = dict(getattr(d, "__dict__", {}) or {})
        print(
            f"{r.symbol}: research={research_signal['recommendation']} "
            f"({research_signal.get('research_status')}), decision={d.label}, risk_gate={d.risk_gate}"
        )
        if r.symbol in ai_results:
            decisions.append(d)
        if record_to_journal and gate["ok"] and research_signal.get("trade_eligible") and str(getattr(d, "risk_gate", "")) == "passed":
            ids[r.symbol] = trade_journal.record_analysis(
                r, float(price), horizon_days=horizon_days, ai_score=ai_score,
                timeframe_minutes=int((r.metadata.get("probability_model", {}) or {}).get("horizon_spec", {}).get("timeframe_minutes", 1440)),
                decision=d,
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
        "successful_assets": [str(getattr(report, "symbol", "")) for report, _ in reports],
        "analysis_available": bool(reports),
        "decision_gate": gate,
        "decision_status": "READY" if gate["ok"] else "NO_TRADE",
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
