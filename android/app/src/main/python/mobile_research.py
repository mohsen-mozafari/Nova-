"""On-device news aggregation, Firecrawl web research and update discovery."""
from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

FIRECRAWL_SEARCH_URL = "https://api.firecrawl.dev/v2/search"
FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"
GITHUB_RELEASES_URL = "https://api.github.com/repos/mohsen-mozafari/Nova-/releases/latest"
_CACHE = {}
_CACHE_SECONDS = 180
_WEB_SEARCH_CACHE = {}
_WEB_SEARCH_CACHE_SECONDS = 900


def _firecrawl_key():
    key = os.environ.get("FIRECRAWL_API_KEY", "").strip()
    if not key:
        raise RuntimeError("کلید Firecrawl وارد نشده است؛ آن را در تنظیمات NOVA ذخیره کن.")
    return key


def _response_error(response):
    try:
        data = response.json()
        error = data.get("error") or data.get("message") or data.get("detail")
        if isinstance(error, dict):
            error = error.get("message") or str(error)
    except Exception:
        error = response.text[:300]
    return f"Firecrawl HTTP {response.status_code}: {error or 'درخواست ناموفق بود'}"


def firecrawl_search(query: str, limit: int = 6) -> dict:
    query = str(query or "").strip()
    if len(query) < 2:
        raise ValueError("عبارت جست‌وجو را حداقل با دو نویسه وارد کن.")
    limit = max(1, min(10, int(limit)))
    cache_key = query.casefold()
    cached = _WEB_SEARCH_CACHE.get(cache_key)
    now = time.monotonic()
    if cached and (now - cached[0]) < _WEB_SEARCH_CACHE_SECONDS:
        result = dict(cached[1])
        result["cached"] = True
        return result
    response = requests.post(
        FIRECRAWL_SEARCH_URL,
        headers={"Authorization": f"Bearer {_firecrawl_key()}", "Content-Type": "application/json"},
        json={
            "query": query,
            "limit": limit,
            "sources": ["web", "news"],
            "scrapeOptions": {"formats": ["markdown"]},
            "timeout": 60000,
            "highlights": True,
        },
        timeout=75,
    )
    if response.status_code >= 400:
        raise RuntimeError(_response_error(response))
    payload = response.json()
    if payload.get("success") is False:
        raise RuntimeError(str(payload.get("error") or "Firecrawl search failed"))
    data = payload.get("data") or {}
    results = []
    for source_name in ("web", "news"):
        for item in data.get(source_name) or []:
            url = str(item.get("url") or "").strip()
            if not url.startswith(("https://", "http://")):
                continue
            results.append({
                "title": str(item.get("title") or item.get("metadata", {}).get("title") or "بدون عنوان")[:240],
                "description": str(item.get("description") or item.get("snippet") or "")[:1000],
                "url": url,
                "source": source_name,
                "published_at": item.get("date") or item.get("publishedDate"),
                "content_preview": str(item.get("markdown") or "")[:2600],
            })
    result = {
        "query": query,
        "results": results[:limit],
        "count": len(results[:limit]),
        "credits_used": payload.get("creditsUsed"),
        "provider": "Firecrawl v2",
        "cached": False,
        "note": "نتایج وب برای پژوهش هستند؛ قبل از استفاده، تاریخ و منبع اصلی را بازبینی کن.",
    }
    _WEB_SEARCH_CACHE[cache_key] = (time.monotonic(), result)
    return result


def firecrawl_scrape(url: str) -> dict:
    url = str(url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("آدرس وب باید با http:// یا https:// شروع شود.")
    response = requests.post(
        FIRECRAWL_SCRAPE_URL,
        headers={"Authorization": f"Bearer {_firecrawl_key()}", "Content-Type": "application/json"},
        json={"url": url, "formats": ["markdown"], "onlyMainContent": True},
        timeout=75,
    )
    if response.status_code >= 400:
        raise RuntimeError(_response_error(response))
    payload = response.json()
    if payload.get("success") is False:
        raise RuntimeError(str(payload.get("error") or "Firecrawl scrape failed"))
    data = payload.get("data") or {}
    return {
        "url": url,
        "title": (data.get("metadata") or {}).get("title") or url,
        "content": str(data.get("markdown") or "")[:14000],
        "source": "Firecrawl",
    }


def _canonical_publisher(row) -> str:
    """Resolve the publisher label rather than exposing Google News as the source."""
    raw = str(row.get("publisher_group") or row.get("source") or "").strip()
    url = str(row.get("url") or "").lower()
    haystack = f"{raw} {url}".lower()
    aliases = (
        ("IRNA", ("irna",)),
        ("ISNA", ("isna",)),
        ("Tasnim", ("tasnim",)),
        ("CoinDesk", ("coindesk",)),
        ("Mining.com", ("mining.com", "mining")),
        ("Kitco News", ("kitco",)),
    )
    for label, needles in aliases:
        if any(needle in haystack for needle in needles):
            return label
    return raw or "منبع نامشخص"


def _sort_news_frame(frame, pd):
    if frame is None or frame.empty:
        return frame
    out = frame.copy()
    out["_nova_publisher"] = out.apply(_canonical_publisher, axis=1)
    out["_nova_published"] = pd.to_datetime(out.get("published_at"), utc=True, errors="coerce")
    return out.sort_values("_nova_published", ascending=False, na_position="last", kind="stable")


def _balanced_news_records(frames, limit: int, pd, news_analyzer, asset: str = "all"):
    """Filter unrelated stories first, then balance relevant items across publishers."""
    expected = ["IRNA", "ISNA", "Tasnim", "CoinDesk", "Mining.com", "Kitco News"]
    counts = {name: 0 for name in expected}
    if not frames:
        return [], counts
    combined = pd.concat(frames, ignore_index=True, sort=False)
    combined = news_analyzer.deduplicate_news(combined)
    combined = _sort_news_frame(combined, pd)
    if combined is None or combined.empty:
        return [], counts

    now = pd.Timestamp.now(tz="UTC")
    if "_nova_published" in combined.columns:
        combined = combined.loc[
            combined["_nova_published"].isna() | (combined["_nova_published"] <= now)
        ].copy()
    if "available_at" in combined.columns:
        available_at = pd.to_datetime(combined["available_at"], utc=True, errors="coerce")
        combined = combined.loc[available_at.isna() | (available_at <= now)].copy()
    if combined.empty:
        return [], counts

    target = str(asset or "all").lower()
    if target not in {"all", "crypto"}:
        target_key = target
    elif target == "crypto":
        target_key = "crypto"
    else:
        target_key = ""

    relevance_fn = getattr(news_analyzer, "_economic_news_relevance", None)
    if callable(relevance_fn):
        combined["_nova_relevance"] = combined.apply(
            lambda row: float(relevance_fn(
                f"{row.get('title', '')} {row.get('description', '')}",
                target_key,
            )), axis=1
        )
    else:
        combined["_nova_relevance"] = 1.0
    combined = combined.loc[combined["_nova_relevance"] > 0].copy()
    if combined.empty:
        return [], counts

    selected = []
    selected_ids = set()
    # Equal first-pass quota prevents one highly prolific publisher taking over.
    active_publishers = [
        publisher for publisher in expected
        if bool((combined["_nova_publisher"] == publisher).any())
    ]
    quota = max(1, int(limit) // max(1, len(active_publishers)))
    for publisher in active_publishers:
        bucket = combined.loc[combined["_nova_publisher"] == publisher]
        for index, row in bucket.head(quota).iterrows():
            selected.append(row)
            selected_ids.add(index)

    if len(selected) < limit:
        remainder = combined.loc[~combined.index.isin(selected_ids)]
        remainder = remainder.sort_values(
            ["_nova_relevance", "_nova_published"],
            ascending=[False, False], na_position="last", kind="stable"
        )
        for index, row in remainder.head(limit - len(selected)).iterrows():
            selected.append(row)
            selected_ids.add(index)

    records = []
    for row in selected[:limit]:
        publisher = str(row.get("_nova_publisher") or "منبع نامشخص")
        if publisher in counts:
            counts[publisher] += 1
        records.append({
            "title": str(row.get("title") or "")[:260],
            "description": re.sub(r"<[^>]+>", " ", str(row.get("description") or ""))[:900],
            "published_at": str(row.get("published_at") or ""),
            "source": publisher,
            "url": str(row.get("url") or ""),
            "image_url": str(row.get("image_url") or ""),
            "relevance": round(float(row.get("_nova_relevance") or 0.0), 3),
        })
    return records, counts


def _fetch_open_graph_image(article_url: str) -> str:
    """Return one publisher's Open Graph image URL, or an empty string."""
    try:
        response = requests.get(
            article_url, timeout=4,
            headers={"User-Agent": "Mozilla/5.0 (compatible; NOVA-News/1.0)"},
            allow_redirects=True,
        )
        response.raise_for_status()
        html = response.text[:500_000]
        patterns = (
            r"""<meta[^>]+(?:property|name)=['"](?:og:image|twitter:image)['"][^>]+content=['"]([^'"]+)['"]""",
            r"""<meta[^>]+content=['"]([^'"]+)['"][^>]+(?:property|name)=['"](?:og:image|twitter:image)['"]""",
        )
        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                image_url = match.group(1).strip()
                if image_url.startswith("//"):
                    image_url = "https:" + image_url
                parsed = urlparse(image_url)
                if parsed.scheme in {"http", "https"} and parsed.netloc:
                    return image_url
    except Exception:
        pass
    return ""


def _enrich_missing_article_images(records, *, max_lookup: int = 12) -> None:
    """Fill missing RSS thumbnails concurrently, with a strict bounded workload."""
    candidates = [
        row for row in records
        if not row.get("image_url") and str(row.get("url", "")).startswith("https://")
    ][:max(0, int(max_lookup))]
    if not candidates:
        return

    # Six concurrent lookups cap worst-case latency while avoiding a thread per article.
    with ThreadPoolExecutor(max_workers=min(6, len(candidates))) as executor:
        image_urls = list(executor.map(
            _fetch_open_graph_image,
            (str(item["url"]) for item in candidates),
        ))
    for item, image_url in zip(candidates, image_urls):
        if image_url:
            item["image_url"] = image_url


def news_snapshot(asset: str = "all", limit: int = 40) -> dict:
    """Load finance-relevant stories for the selected asset from six fixed publishers."""
    import pandas as pd
    import news_analyzer

    asset = str(asset or "all").lower().strip()
    if asset not in {"all", "gold", "silver", "crypto", "btc", "eth"}:
        asset = "all"
    limit = max(6, min(60, int(limit)))
    errors = []
    source_status = []
    frames = []

    if asset in {"gold", "silver"}:
        iran_fetch = lambda: news_analyzer.fetch_iran_market_news(asset=asset, limit=limit)
        keywords = (
            ["gold", "bullion", "gold futures", "gold ETF", "Federal Reserve", "real yields", "DXY", "inflation", "طلا", "دلار", "اونس"]
            if asset == "gold" else
            ["silver", "silver futures", "solar demand", "industrial demand", "China manufacturing", "نقره", "سیلور", "تقاضای صنعتی"]
        )
        calls = [
            ("Iran market news", iran_fetch),
            ("International market news", lambda: news_analyzer.fetch_metals_macro_news(keywords, limit=limit)),
        ]
    elif asset in {"crypto", "btc", "eth"}:
        coins = ["BTC", "bitcoin", "ETH", "ethereum"] if asset == "crypto" else (["BTC", "bitcoin"] if asset == "btc" else ["ETH", "ethereum"])
        iran_fetch = lambda: news_analyzer.fetch_iran_market_news(asset=asset, limit=limit)
        calls = [
            ("Iran crypto market news", iran_fetch),
            ("International crypto market news", lambda: news_analyzer.fetch_free_crypto_news(coins, limit=limit)),
        ]
    else:
        calls = [
            ("Iran financial news", lambda: news_analyzer.fetch_iran_publisher_news(limit=limit)),
            ("International market news", lambda: news_analyzer.fetch_metals_macro_news(
                ["gold", "silver", "bitcoin", "ethereum", "Federal Reserve", "inflation", "dollar", "markets"], limit=limit
            )),
            ("Crypto market news", lambda: news_analyzer.fetch_free_crypto_news(["BTC", "ETH"], limit=limit)),
        ]

    for group, fn in calls:
        try:
            frame = fn()
            if frame is not None:
                provider_status = list(getattr(frame, "attrs", {}).get("provider_status") or [])
                source_status.extend(provider_status)
                if not frame.empty:
                    frames.append(frame.copy())
        except Exception as exc:
            errors.append({"source_group": group, "error": f"{type(exc).__name__}: {exc}"[:300]})

    records, source_counts = _balanced_news_records(frames, limit, pd, news_analyzer, asset=asset)
    _enrich_missing_article_images(records, max_lookup=min(12, limit))
    expected_iran = ["IRNA", "ISNA", "Tasnim"]
    expected_global = ["CoinDesk", "Mining.com", "Kitco News"]
    iran_present = sum(1 for name in expected_iran if source_counts.get(name, 0) > 0)
    global_present = sum(1 for name in expected_global if source_counts.get(name, 0) > 0)
    missing = [name for name, count in source_counts.items() if count == 0]
    message = ""
    if not records:
        message = "از هیچ منبعی خبر دریافت نشد. خطاهای هر ناشر را در بخش وضعیت منابع بررسی کن."
    elif missing:
        message = "خروجی خبر موجود است، اما یک یا چند ناشر پاسخ نداده‌اند؛ وضعیت هر ناشر در جزئیات زیر آمده است."

    return {
        "asset": asset,
        "articles": records,
        "count": len(records),
        "configured_iran_sources": expected_iran,
        "configured_global_sources": expected_global,
        "iranian_sources_present": iran_present,
        "international_sources_present": global_present,
        "source_counts": source_counts,
        "missing_publishers": missing,
        "source_status": source_status,
        "errors": errors,
        "message": message,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def market_sources_snapshot() -> dict:
    """Fetch read-only public market quotes; no private exchange keys are used."""
    import pandas as pd
    from data_fetcher import fetch_nobitex_stats, fetch_tse_fund, fetch_tse_latest_quote

    generated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    quotes = []
    provider_rows = []

    nobitex_pairs = [
        ("BTCUSDT", "btc", "usdt", "بیت‌کوین / تتر", "USDT", 1.0),
        ("BTCIRT", "btc", "rls", "بیت‌کوین / تومان", "تومان", 10.0),
        ("ETHUSDT", "eth", "usdt", "اتریوم / تتر", "USDT", 1.0),
        ("ETHIRT", "eth", "rls", "اتریوم / تومان", "تومان", 10.0),
    ]
    nobitex_errors = []
    for symbol, base, quote, label, unit, divisor in nobitex_pairs:
        try:
            stats = fetch_nobitex_stats(src_currency=base, dst_currency=quote)
            price = float(stats.get("latest_price") or 0.0) / divisor
            if not price > 0:
                raise ValueError("آخرین قیمت معتبر نیست")
            quotes.append({
                "provider": "نوبیتکس",
                "provider_id": "nobitex",
                "symbol": symbol,
                "label": label,
                "price": price,
                "unit": unit,
                "day_change_pct": float(stats.get("day_change_pct") or 0.0),
                "day_low": float(stats.get("day_low") or 0.0) / divisor,
                "day_high": float(stats.get("day_high") or 0.0) / divisor,
                "as_of": generated_at,
            })
        except Exception as exc:
            nobitex_errors.append(f"{symbol}: {type(exc).__name__}: {exc}"[:260])
    provider_rows.append({
        "id": "nobitex",
        "name": "نوبیتکس",
        "status": "connected" if len(nobitex_pairs) == len(nobitex_pairs) - len(nobitex_errors)
                  else "partial" if len(nobitex_pairs) > len(nobitex_errors) else "failed",
        "markets_ok": len(nobitex_pairs) - len(nobitex_errors),
        "markets_total": len(nobitex_pairs),
        "api_key_required": False,
        "errors": nobitex_errors,
    })

    tse_symbols = [("عیار", "صندوق طلای عیار"), ("سیلور", "صندوق نقره سیلور")]
    tse_errors = []
    for symbol, label in tse_symbols:
        try:
            frame = fetch_tse_fund(symbol)
            if frame is None or frame.empty:
                raise ValueError("تاریخچهٔ نماد خالی است")
            last = frame.iloc[-1]
            fallback_price = float(pd.to_numeric(last.get("close"), errors="coerce"))
            try:
                live_quote = fetch_tse_latest_quote(symbol)
                price = float(live_quote.get("price") or fallback_price)
                price_meta = live_quote
            except Exception as quote_exc:
                price = fallback_price
                raw_time = last.get("last_trade_at")
                stamp = pd.to_datetime(raw_time, utc=True, errors="coerce")
                age = max(0.0, (pd.Timestamp.now(tz="UTC") - stamp).total_seconds()) if pd.notna(stamp) else None
                price_meta = {
                    "provider": "TSETMC · تاریخچهٔ روزانه",
                    "updated_at": stamp.isoformat() if pd.notna(stamp) else None,
                    "last_trade_at": str(raw_time or ""),
                    "last_trade_time": str(last.get("last_trade_time") or ""),
                    "age_seconds": age,
                    "is_live_quote": bool(age is not None and age <= 6 * 3600),
                    "fallback_reason": f"{type(quote_exc).__name__}: {quote_exc}"[:300],
                }
            if not price > 0:
                raise ValueError("قیمت معتبر از TSETMC دریافت نشد")
            quotes.append({
                "provider": price_meta.get("provider", "TSETMC"),
                "provider_id": "tsetmc",
                "symbol": symbol,
                "label": label,
                "price": price,
                "unit": "ریال",
                "day_change_pct": price_meta.get("day_change_pct"),
                "volume": float(price_meta.get("volume") or pd.to_numeric(last.get("volume"), errors="coerce") or 0.0),
                "as_of": str(price_meta.get("last_trade_at") or price_meta.get("updated_at") or last.get("date") or generated_at),
                "last_trade_at": str(price_meta.get("last_trade_at") or ""),
                "last_trade_time": str(price_meta.get("last_trade_time") or ""),
                "is_live_quote": bool(price_meta.get("is_live_quote")),
                "age_seconds": price_meta.get("age_seconds"),
                "fallback_reason": price_meta.get("fallback_reason"),
                "price_timestamp_type": "last_exchange_trade",
            })
        except Exception as exc:
            tse_errors.append(f"{symbol}: {type(exc).__name__}: {exc}"[:260])
    provider_rows.append({
        "id": "tsetmc",
        "name": "بورس ایران · TSETMC",
        "status": "connected" if len(tse_symbols) == len(tse_symbols) - len(tse_errors)
                  else "partial" if len(tse_symbols) > len(tse_errors) else "failed",
        "markets_ok": len(tse_symbols) - len(tse_errors),
        "markets_total": len(tse_symbols),
        "api_key_required": False,
        "errors": tse_errors,
    })

    return {
        "generated_at": generated_at,
        "api_key_required": False,
        "read_only": True,
        "providers": provider_rows,
        "quotes": quotes,
        "note": "دریافت قیمت‌ها از endpointهای عمومی انجام می‌شود؛ ورود API Key نوبیتکس یا TSETMC لازم نیست. قیمت‌های IRT نوبیتکس از ریال به تومان تبدیل شده‌اند.",
    }

def latest_app_release() -> dict:
    response = requests.get(
        GITHUB_RELEASES_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "NOVA-Android-Updater"},
        timeout=15,
    )
    if response.status_code == 404:
        return {"available": False, "message": "هنوز نسخهٔ Release پایدار در GitHub منتشر نشده است."}
    response.raise_for_status()
    payload = response.json()
    assets = payload.get("assets") or []
    apk = next((a for a in assets if str(a.get("name", "")).lower().endswith(".apk")), None)
    return {
        "available": bool(apk),
        "tag": payload.get("tag_name"),
        "name": payload.get("name") or payload.get("tag_name"),
        "published_at": payload.get("published_at"),
        "release_url": payload.get("html_url"),
        "apk_url": apk.get("browser_download_url") if apk else None,
        "message": "نسخهٔ جدید آمادهٔ دریافت است." if apk else "نسخهٔ Release پیدا شد ولی فایل APK آن منتشر نشده است.",
    }
