"""On-device news aggregation, Firecrawl web research and update discovery."""
from __future__ import annotations

import os
import re
import copy
from threading import RLock
import time
import json
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

FIRECRAWL_SEARCH_URL = "https://api.firecrawl.dev/v2/search"
FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"
GITHUB_RELEASES_URL = "https://api.github.com/repos/mohsen-mozafari/Nova-/releases?per_page=20"
_CACHE = {}
_CACHE_SECONDS = 180
_NEWS_SNAPSHOT_CACHE = {}
_NEWS_SNAPSHOT_CACHE_SECONDS = 60
_NEWS_SNAPSHOT_CACHE_LOCK = RLock()
_WEB_SEARCH_CACHE = {}
_WEB_SEARCH_CACHE_SECONDS = 900


def record_research_activity(event: str, status: str = "success", **details) -> None:
    """Append a private, bounded event for NOVA's activity report."""
    try:
        from runtime_config import STATE_DIR
        path = Path(STATE_DIR) / "activity_log.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "at": datetime.now(timezone.utc).isoformat(),
            "event": str(event),
            "status": str(status),
            **details,
        }
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        if path.stat().st_size > 1_000_000:
            lines = path.read_text(encoding="utf-8").splitlines()[-500:]
            path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    except Exception:
        pass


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


def _firecrawl_search_post(payload: dict, headers: dict):
    """Retry only connection-establishment timeouts, never read timeouts.

    A connect timeout means the request did not reach the API endpoint, so one
    bounded retry is reasonable. Retrying read timeouts could duplicate a
    successful/billable search whose response was merely lost.
    """
    for attempt in range(2):
        try:
            return requests.post(
                FIRECRAWL_SEARCH_URL,
                headers=headers,
                json=payload,
                timeout=(5, 25),
            )
        except requests.exceptions.ConnectTimeout:
            if attempt:
                raise
            time.sleep(0.75)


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
    headers = {
        "Authorization": f"Bearer {_firecrawl_key()}",
        "Content-Type": "application/json",
    }
    search_payload = {
        "query": query,
        "limit": limit,
        "sources": ["web", "news"],
        "scrapeOptions": {"formats": ["markdown"]},
        "timeout": 25000,
        "highlights": True,
    }
    response = _firecrawl_search_post(search_payload, headers)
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
        ("Firecrawl", ("firecrawl",)),
        ("Reuters", ("reuters",)),
        ("Investing.com", ("investing.com",)),
        ("Cointelegraph", ("cointelegraph",)),
        ("World Gold Council", ("gold.org", "world gold council")),
        ("Silver Institute", ("silverinstitute", "silver institute")),
        ("The Block", ("theblock",)),
        ("CNBC", ("cnbc",)),
        ("MarketWatch", ("marketwatch",)),
        ("Bloomberg", ("bloomberg",)),
        ("Financial Times", ("ft.com", "financial times")),
        ("Yahoo Finance", ("finance.yahoo",)),
        ("دنیای اقتصاد", ("donya-e-eqtesad", "donya-eqtesad")),
        ("اقتصادآنلاین", ("eghtesadonline",)),
        ("تجارت‌نیوز", ("tejaratnews",)),
        ("اقتصادنیوز", ("eghtesadnews",)),
        ("بورس‌نیوز", ("boursenews",)),
        ("ایبِنا", ("ibena",)),
        ("سنا", ("sena.ir",)),
        ("خبرآنلاین", ("khabaronline",)),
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


def _balanced_news_records(frames, limit: int, pd, news_analyzer, expected_publishers=None):
    """Keep a fair, deterministic mix across publishers configured for this asset."""
    expected = list(expected_publishers or [
        "IRNA", "ISNA", "Tasnim", "CoinDesk", "Mining.com", "Kitco News"
    ])
    if not frames:
        return [], {name: 0 for name in expected}
    combined = pd.concat(frames, ignore_index=True, sort=False)
    combined = news_analyzer.deduplicate_news(combined)
    combined = _sort_news_frame(combined, pd)
    if combined is None or combined.empty:
        return [], {name: 0 for name in expected}

    selected = []
    selected_ids = set()
    quota = max(1, int(limit) // len(expected))
    for publisher in expected:
        bucket = combined.loc[combined["_nova_publisher"] == publisher]
        for index, row in bucket.head(quota).iterrows():
            selected.append(row)
            selected_ids.add(index)

    if len(selected) < limit:
        remainder = combined.loc[~combined.index.isin(selected_ids)]
        for index, row in remainder.head(limit - len(selected)).iterrows():
            selected.append(row)
            selected_ids.add(index)

    counts = {name: 0 for name in expected}
    records = []
    for row in selected[:limit]:
        publisher = str(row.get("_nova_publisher") or "منبع نامشخص")
        if publisher in counts:
            counts[publisher] += 1
        records.append({
            "title": str(row.get("title") or "")[:260],
            "description": re.sub(r"<[^>]+>", " ", str(row.get("description") or ""))[:900],
            "published_at": str(row.get("published_at") or ""),
            "available_at": str(row.get("available_at") or ""),
            "ingested_at": str(row.get("ingested_at") or row.get("available_at") or ""),
            "source": publisher,
            "url": str(row.get("url") or ""),
            "image_url": str(row.get("image_url") or ""),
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



def _news_intelligence_summary(records) -> dict:
    """Attach transparent, uncalibrated event clustering and asset-impact context."""
    try:
        import news_intelligence

        aggregate = news_intelligence.aggregate(list(records or []))
        clusters = list(aggregate.get("clusters") or [])
        clusters.sort(
            key=lambda row: (
                float(row.get("importance", 0.0) or 0.0)
                * float(row.get("novelty", 0.0) or 0.0),
                int(row.get("article_count", 0) or 0),
            ),
            reverse=True,
        )
        top_events = []
        for cluster in clusters[:6]:
            articles = list(cluster.get("articles") or [])
            top_events.append({
                "event_id": str(cluster.get("event_id") or ""),
                "event_types": list(cluster.get("event_types") or []),
                "article_count": int(cluster.get("article_count", len(articles)) or 0),
                "unique_sources": int(cluster.get("unique_sources", 0) or 0),
                "sources": list(cluster.get("sources") or [])[:8],
                "sentiment": float(cluster.get("sentiment", 0.0) or 0.0),
                "importance": float(cluster.get("importance", 0.0) or 0.0),
                "novelty": float(cluster.get("novelty", 0.0) or 0.0),
                "impact_confidence": float(cluster.get("impact_confidence", 0.0) or 0.0),
                "asset_impact": dict(cluster.get("asset_impact") or {}),
                "first_seen": cluster.get("first_seen"),
                "last_seen": cluster.get("last_seen"),
                "headlines": [
                    {
                        "title": str(article.get("title") or "")[:220],
                        "source": str(article.get("source") or ""),
                        "url": str(article.get("url") or ""),
                        "published_at": article.get("published_at"),
                    }
                    for article in articles[:4]
                ],
            })
        return {
            "status": "ok" if clusters else "empty",
            "method": "rule_based_event_clusters_v1",
            "calibrated": False,
            "warning": (
                "اثرها از قواعد نوع رویداد و متن خبر ساخته شده‌اند؛ "
                "احتمال سود، پیش‌بینی قیمت یا مجوز معامله نیستند."
            ),
            "article_count": int(aggregate.get("count", len(records or [])) or 0),
            "event_count": len(clusters),
            "event_types": list(aggregate.get("events") or []),
            "sentiment": float(aggregate.get("sentiment", 0.0) or 0.0),
            "relevance": float(aggregate.get("relevance", 0.0) or 0.0),
            "asset_impact": dict(aggregate.get("asset_impact") or {}),
            "top_events": top_events,
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "method": "rule_based_event_clusters_v1",
            "calibrated": False,
            "article_count": len(records or []),
            "event_count": 0,
            "event_types": [],
            "asset_impact": {},
            "top_events": [],
            "error": f"{type(exc).__name__}: {exc}"[:220],
        }


def news_snapshot(
    asset: str = "all", limit: int = 40, *, include_firecrawl: bool = False,
    as_of=None, enrich_images: bool = True,
) -> dict:
    """Fetch independent asset-filtered publisher feeds and optional Firecrawl research."""
    import pandas as pd
    import news_analyzer

    limit = max(6, min(60, int(limit)))
    errors = []
    source_status = []
    frames = []
    asset_key = str(asset or "all").strip().lower()
    if asset_key not in {"all", "gold", "silver", "crypto", "btc", "eth", "usd"}:
        asset_key = "all"

    cache_as_of = str(as_of.isoformat()) if hasattr(as_of, "isoformat") else str(as_of or "live")
    cache_key = (asset_key, limit, bool(include_firecrawl), cache_as_of)
    now = time.monotonic()
    with _NEWS_SNAPSHOT_CACHE_LOCK:
        cached_entry = _NEWS_SNAPSHOT_CACHE.get(cache_key)
        cached = copy.deepcopy(cached_entry[1]) if (
            cached_entry and now - cached_entry[0] < _NEWS_SNAPSHOT_CACHE_SECONDS
        ) else None
    if cached is not None:
        if enrich_images and cached.get("articles"):
            _enrich_missing_article_images(cached["articles"], max_lookup=min(6, limit))
        cached["cached"] = True
        return cached

    asset_queries = {
        "gold": "gold price bullion XAU ETF central bank purchases inflation Federal Reserve geopolitics",
        "silver": "silver price XAG ETF industrial demand solar panels supply deficit precious metals",
        "crypto": "Bitcoin Ethereum BTC ETH crypto market spot ETF regulation network",
        "btc": "Bitcoin BTC spot ETF mining network price market regulation",
        "eth": "Ethereum ETH staking ETF network price market regulation",
        "usd": "US dollar USD DXY dollar index Federal Reserve Treasury yields forex exchange rate",
        "all": "gold silver Bitcoin Ethereum precious metals crypto market inflation central bank US dollar DXY",
    }
    query = asset_queries[asset_key]
    iran_terms = {
        "gold": ["طلا", "طلای جهانی", "صندوق طلا", "عیار", "تورم", "دلار", "بانک مرکزی"],
        "silver": ["نقره", "سیلور", "صندوق نقره", "فلزات", "صنعت", "دلار"],
        "crypto": ["بیت کوین", "اتریوم", "رمزارز", "ارز دیجیتال", "تتر", "صرافی"],
        "btc": ["بیت کوین", "BTC", "ماینینگ", "صندوق ETF"],
        "eth": ["اتریوم", "ETH", "استیکینگ", "ETF"],
        "usd": ["دلار آزاد", "نرخ دلار", "شاخص دلار", "DXY", "نرخ ارز", "بازار ارز", "USD", "US dollar"],
        "all": ["طلا", "نقره", "بیت کوین", "اتریوم", "اقتصاد", "تورم", "دلار"],
    }[asset_key]

    calls = [
        ("Iran asset news", lambda: news_analyzer.fetch_iran_market_news(
            asset=asset_key, limit=limit, as_of=as_of, extra_keywords=iran_terms)),
        ("International asset news", lambda: news_analyzer.fetch_metals_macro_news(
            query.split(), limit=limit, as_of=as_of, asset=asset_key)),
    ]
    if asset_key in {"all", "crypto", "btc", "eth"}:
        currencies = ["BTC", "ETH"] if asset_key in {"all", "crypto"} else [asset_key.upper()]
        calls.append(("Direct crypto RSS", lambda: news_analyzer.fetch_free_crypto_news(
            currencies, limit=limit, as_of=as_of)))

    # Independent publisher groups run concurrently with a hard three-worker cap.
    with ThreadPoolExecutor(max_workers=min(3, len(calls))) as executor:
        futures = [(group, executor.submit(fn)) for group, fn in calls]
        for group, future in futures:
            try:
                frame = future.result()
                if frame is not None:
                    source_status.extend(list(getattr(frame, "attrs", {}).get("provider_status") or []))
                    if not frame.empty:
                        mask = frame.apply(
                            lambda row: news_analyzer.is_market_economic_news(
                                row.get("title", ""), row.get("description", ""), target=asset_key
                            ),
                            axis=1,
                        )
                        filtered = frame.loc[mask].copy()
                        filtered.attrs.update(getattr(frame, "attrs", {}) or {})
                        frames.append(filtered)
            except Exception as exc:
                errors.append({"source_group": group, "error": f"{type(exc).__name__}: {exc}"[:300]})

    firecrawl_count = 0
    firecrawl_status = "not_configured"
    if include_firecrawl and os.environ.get("FIRECRAWL_API_KEY", "").strip():
        try:
            web = firecrawl_search(query, limit=min(8, max(4, limit // 6)))
            firecrawl_count = int(web.get("count", 0))
            web_rows = []
            for item in web.get("results") or []:
                title = str(item.get("title") or "").strip()
                description = str(item.get("description") or item.get("content_preview") or "").strip()
                if not news_analyzer.is_market_economic_news(title, description, target=asset_key):
                    continue
                web_rows.append({
                    "title": title,
                    "description": description,
                    "published_at": item.get("published_at"),
                    "available_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "source": "Firecrawl",
                    "publisher_group": "Firecrawl",
                    "url": item.get("url"),
                    "image_url": None,
                })
            if web_rows:
                frames.append(pd.DataFrame(web_rows))
            firecrawl_status = "connected" if web_rows else "empty"
            source_status.append({
                "publisher": "Firecrawl", "status": firecrawl_status,
                "count": len(web_rows), "query": query,
                "error": None if web_rows else "در این جست‌وجو خبر مرتبط و قابل‌فیلتر پیدا نشد.",
            })
        except Exception as exc:
            firecrawl_status = "failed"
            errors.append({"source_group": "Firecrawl", "error": f"{type(exc).__name__}: {exc}"[:300]})
            source_status.append({
                "publisher": "Firecrawl", "status": "failed", "count": 0,
                "query": query, "error": f"{type(exc).__name__}: {exc}"[:220],
            })
    elif not include_firecrawl:
        firecrawl_status = "deferred"
        source_status.append({
            "publisher": "Firecrawl", "status": "deferred", "count": 0,
            "query": query,
            "error": "جست‌وجوی وب در این چرخه نوبت بعدی دارد؛ خبرخوان RSS مستقل به‌روز شد.",
        })
    else:
        source_status.append({
            "publisher": "Firecrawl", "status": "not_configured", "count": 0,
            "query": query,
            "error": "کلید Firecrawl اختیاری است؛ RSS همچنان بدون آن کار می‌کند.",
        })

    expected_iran = [
        "IRNA", "ISNA", "Tasnim", "دنیای اقتصاد", "اقتصادآنلاین", "تجارت‌نیوز",
        "اقتصادنیوز", "بورس‌نیوز", "ایبِنا", "سنا", "خبرآنلاین",
    ]
    expected_global = {
        "gold": ["Kitco News", "Mining.com", "Reuters", "Investing.com", "World Gold Council",
                 "CNBC", "MarketWatch", "Bloomberg", "Financial Times"],
        "silver": ["Kitco News", "Mining.com", "Reuters", "Investing.com", "Silver Institute",
                   "CNBC", "MarketWatch", "Bloomberg", "Financial Times"],
        "crypto": ["CoinDesk", "Reuters", "Investing.com", "Cointelegraph", "The Block",
                   "CNBC", "MarketWatch", "Bloomberg"],
        "btc": ["CoinDesk", "Reuters", "Investing.com", "Cointelegraph", "The Block",
                "CNBC", "MarketWatch", "Bloomberg"],
        "eth": ["CoinDesk", "Reuters", "Investing.com", "Cointelegraph", "The Block",
                "CNBC", "MarketWatch", "Bloomberg"],
        "usd": ["Reuters", "Investing.com", "CNBC", "MarketWatch", "Bloomberg",
                "Financial Times", "Yahoo Finance"],
        "all": ["CoinDesk", "Mining.com", "Kitco News", "Reuters", "Investing.com",
                "Cointelegraph", "World Gold Council", "Silver Institute", "The Block",
                "CNBC", "MarketWatch", "Bloomberg", "Financial Times", "Yahoo Finance"],
    }[asset_key]
    expected_publishers = expected_iran + expected_global
    if include_firecrawl and os.environ.get("FIRECRAWL_API_KEY", "").strip():
        expected_publishers.append("Firecrawl")
    records, source_counts = _balanced_news_records(
        frames, limit, pd, news_analyzer, expected_publishers=expected_publishers
    )
    if enrich_images:
        _enrich_missing_article_images(records, max_lookup=min(6, limit))
    iran_present = sum(1 for name in expected_iran if source_counts.get(name, 0) > 0)
    global_present = sum(1 for name in expected_global if source_counts.get(name, 0) > 0)
    missing = [name for name, count in source_counts.items() if count == 0]
    if not records:
        message = "از هیچ منبعی خبر مرتبط دریافت نشد. وضعیت هر ناشر و خطاهای منابع را در گزارش بررسی کن."
    elif len(records) < 2:
        message = "برای این فیلتر فقط یک خبر مرتبط از حداقل ۲ خبر لازم پیدا شد؛ پوشش برای تحلیل خبری جهت‌دار کافی نیست. خبر موجود نمایش داده می‌شود، اما عامل خبر در موتور با وزن صفر می‌ماند."
    elif missing:
        message = "خبر دریافت شده، اما تعدادی از ناشران برای این موضوع خبر مرتبط نداشتند یا پاسخ ندادند."
    else:
        message = ""
    intelligence = _news_intelligence_summary(records)
    result = {
        "asset": asset_key,
        "articles": records,
        "intelligence": intelligence,
        "count": len(records),
        "configured_iran_sources": expected_iran,
        "configured_global_sources": expected_global,
        "iranian_sources_present": iran_present,
        "international_sources_present": global_present,
        "source_counts": source_counts,
        "firecrawl_count": firecrawl_count,
        "firecrawl_status": firecrawl_status,
        "firecrawl_query": query,
        "missing_publishers": missing,
        "source_status": source_status,
        "errors": errors,
        "message": message,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "filters": {
            "economic_market_only": True,
            "sports_and_unrelated_news_excluded": True,
            "target_asset": asset_key,
            "minimum_articles_for_directional_factor": 2,
            "filter_method": "asset-specific keywords + financial context + independent publisher status",
        },
    }
    result["cached"] = False
    with _NEWS_SNAPSHOT_CACHE_LOCK:
        _NEWS_SNAPSHOT_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(result))
    return result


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

    # USD free-market and USDT/IRT are independent of Nobitex. Use a
    # multi-source aggregated local-rate API and cross-check USDT against
    # a second Iranian exchange ticker; do not silently label stale values live.
    fx_provider_errors = []
    try:
        from iran_fx_provider import latest_iran_fx_quotes
        fx_snapshot = latest_iran_fx_quotes()
        provider_rows.extend(fx_snapshot.get("providers") or [])
        for rate_id, symbol, label in (
            ("usd", "USD_IRR", "دلار آزاد / تومان"),
            ("usdt", "USDT_IRR", "تتر / تومان"),
        ):
            item = (fx_snapshot.get("quotes") or {}).get(rate_id)
            if not isinstance(item, dict):
                continue
            quotes.append({
                "provider": item.get("provider", "منبع مستقل نرخ ارز"),
                "provider_id": "iran-fx-" + rate_id,
                "symbol": symbol,
                "label": label,
                "price": float(item.get("price") or 0.0),
                "unit": "تومان",
                "day_change_pct": item.get("change_pct"),
                "day_low": item.get("low_24h"),
                "day_high": item.get("high_24h"),
                "as_of": str(item.get("updated_at") or generated_at),
                "is_live_quote": not bool(item.get("stale")),
                "age_seconds": item.get("age_seconds"),
                "stale": bool(item.get("stale")),
                "cross_source_divergence_pct": item.get("cross_source_divergence_pct"),
                "cross_checked_by": item.get("cross_checked_by"),
                "cross_check_ok": item.get("cross_check_ok"),
                "fallback_reason": item.get("quality_warning"),
            })
    except Exception as exc:
        fx_provider_errors.append(f"{type(exc).__name__}: {exc}"[:300])
        provider_rows.append({
            "id": "iran-fx",
            "name": "دلار آزاد و تتر · منابع مستقل",
            "status": "failed",
            "markets_ok": 0,
            "markets_total": 2,
            "api_key_required": False,
            "errors": fx_provider_errors,
        })

    return {
        "generated_at": generated_at,
        "api_key_required": False,
        "read_only": True,
        "providers": provider_rows,
        "quotes": quotes,
        "note": "قیمت BTC/ETH از نوبیتکس و در صورت اختلال از Binance؛ دلار آزاد و تتر از API تجمیعی NerkhAra و تأیید مستقل TGJU/Tabloo و Bitpin دریافت می‌شوند. نوبیتکس فقط fallback نهایی نرخ USDT/IRT است. همهٔ قیمت‌های IRT این کارت به تومان نمایش داده شده‌اند؛ منبع و زمان هر مظنه جداگانه ثبت می‌شود.",
    }

def _release_version_key(value: str) -> tuple[int, ...]:
    match = re.search(r"(\d+(?:\.\d+){1,3})", str(value or ""))
    if not match:
        return ()
    parts = [int(part) for part in match.group(1).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def _latest_release_html_fallback(current_version: str) -> dict:
    """Resolve the stable GitHub Releases page when the JSON API is unavailable."""
    page_url = "https://github.com/mohsen-mozafari/Nova-/releases/latest"
    response = requests.get(
        page_url,
        headers={"User-Agent": "NOVA-Android-Updater"},
        allow_redirects=True,
        timeout=10,
    )
    response.raise_for_status()
    html = str(getattr(response, "text", "") or "")
    final_url = str(getattr(response, "url", "") or page_url)
    tag_match = re.search(r"/releases/tag/([^/?#]+)", final_url)
    if not tag_match:
        tag_match = re.search(r"/releases/tag/([^\"'/?#<]+)", html)
    if not tag_match:
        raise ValueError("صفحهٔ آخرین انتشار، شناسهٔ نسخهٔ پایدار را برنگرداند.")
    tag = tag_match.group(1)
    latest_version = tag.lstrip("vV")
    asset_pattern = (
        r'href=["\']([^"\']*/releases/download/'
        + re.escape(tag)
        + r'/[^"\']+\.apk(?:\?[^"\']*)?)["\']'
    )
    apk_match = re.search(asset_pattern, html, re.IGNORECASE)
    apk_url = urljoin("https://github.com", apk_match.group(1).replace("&amp;", "&")) if apk_match else None
    release_url = f"https://github.com/mohsen-mozafari/Nova-/releases/tag/{tag}"
    current_key = _release_version_key(current_version)
    latest_key = _release_version_key(latest_version)
    newer = bool(apk_url and current_key and latest_key and latest_key > current_key)
    message = (
        f"نسخهٔ {latest_version} از صفحهٔ انتشار GitHub بازیابی شد و آمادهٔ دریافت است."
        if newer else
        "صفحهٔ انتشار GitHub بازیابی شد، اما APK جدیدتری از نسخهٔ نصب‌شده پیدا نشد."
    )
    return {
        "available": bool(apk_url), "update_available": newer,
        "current_version": current_version, "latest_version": latest_version,
        "tag": tag, "name": f"NOVA {tag}", "published_at": None,
        "release_url": release_url, "apk_url": apk_url,
        "check_status": "fallback", "error_message": None, "message": message,
    }


def latest_app_release() -> dict:
    """Discover the newest stable APK; fall back to the public HTML page on API failures."""
    from VERSION import __version__ as current_version

    api_error = None
    try:
        response = requests.get(
            GITHUB_RELEASES_URL,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "NOVA-Android-Updater"},
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("ساختار پاسخ GitHub Releases معتبر نیست.")
        stable = [
            item for item in payload
            if isinstance(item, dict) and not item.get("draft") and not item.get("prerelease")
            and _release_version_key(item.get("tag_name") or item.get("name"))
        ]
        stable.sort(key=lambda item: _release_version_key(item.get("tag_name") or item.get("name")), reverse=True)
        if not stable:
            return {
                "available": False, "update_available": False,
                "current_version": current_version, "latest_version": None,
                "check_status": "ok", "error_message": None,
                "message": "هنوز هیچ GitHub Release پایدار برای NOVA منتشر نشده است؛ بیلدهای آزمایشی Actions به‌عنوان Release معرفی نمی‌شوند.",
            }
        release = stable[0]
        tag = str(release.get("tag_name") or "")
        latest_version = tag.lstrip("vV")
        apk = next((asset for asset in (release.get("assets") or [])
                    if isinstance(asset, dict) and str(asset.get("name", "")).lower().endswith(".apk")), None)
        has_apk = bool(apk and str(apk.get("browser_download_url") or "").startswith("https://"))
        current_key = _release_version_key(current_version)
        latest_key = _release_version_key(latest_version)
        is_newer = bool(current_key and latest_key and latest_key > current_key)
        update_available = bool(has_apk and is_newer)
        if not has_apk:
            message = "نسخهٔ Release پیدا شد، اما فایل APK قابل نصب به آن پیوست نشده است."
        elif update_available:
            message = f"نسخهٔ {latest_version} جدیدتر از نسخهٔ نصب‌شدهٔ {current_version} است و آمادهٔ دریافت است."
        elif latest_key == current_key:
            message = "این نسخهٔ Release روی برنامه نصب است؛ به‌روزرسانی جدیدتری وجود ندارد."
        else:
            message = "نسخهٔ نصب‌شده از آخرین Release جدیدتر است؛ فایل قدیمی‌تر پیشنهاد نمی‌شود."
        return {
            "available": has_apk, "update_available": update_available,
            "current_version": current_version, "latest_version": latest_version,
            "tag": tag, "name": release.get("name") or tag,
            "published_at": release.get("published_at"), "release_url": release.get("html_url"),
            "apk_url": apk.get("browser_download_url") if has_apk else None,
            "check_status": "ok", "error_message": None, "message": message,
        }
    except Exception as exc:
        api_error = exc

    try:
        return _latest_release_html_fallback(current_version)
    except Exception as fallback_error:
        return {
            "available": False, "update_available": False,
            "current_version": current_version, "latest_version": None,
            "check_status": "failed",
            "error_message": f"{type(api_error).__name__}: {api_error}; fallback: {type(fallback_error).__name__}: {fallback_error}"[:320],
            "message": "بررسی نسخه از API و صفحهٔ انتشار GitHub ناموفق بود؛ اتصال شبکه را بررسی کن و دوباره تلاش کن.",
        }
