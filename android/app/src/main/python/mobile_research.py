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
    result = {
        "asset": asset_key,
        "articles": records,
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
    """Fetch timestamp-verified public quotes for the four tracked assets."""
    import pandas as pd
    from data_fetcher import fetch_tse_fund, fetch_tse_latest_quote
    from watchlist_analysis import _latest_crypto_quote

    generated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    quotes = []
    provider_rows = []
    crypto_stats = {
        "nobitex": {"available": 0, "fresh": 0, "errors": []},
        "binance": {"attempted": 0, "available": 0, "fresh": 0, "errors": []},
    }

    for asset, label in (("BTC", "بیت‌کوین"), ("ETH", "اتریوم")):
        try:
            price, quote_meta = _latest_crypto_quote(
                asset, fallback_price=0.0, provider="Nobitex", synthetic=False,
            )
            price = float(price or 0.0)
            quote_meta = quote_meta if isinstance(quote_meta, dict) else {}
            if not price > 0:
                raise ValueError(quote_meta.get("fallback_reason") or "هیچ قیمت مثبتی از منابع بازار دریافت نشد")

            provider_name = str(quote_meta.get("provider") or "منبع عمومی")
            provider_id = "binance" if "binance" in provider_name.lower() else "nobitex"
            is_live = bool(quote_meta.get("is_live_quote"))
            crypto_stats[provider_id]["available"] += 1
            if is_live:
                crypto_stats[provider_id]["fresh"] += 1
            else:
                crypto_stats[provider_id]["errors"].append(
                    f"{asset}: زمان آخرین معامله تازه یا قابل‌تأیید نیست."
                )

            fallback_reason = str(quote_meta.get("fallback_reason") or "")
            if provider_id == "binance":
                crypto_stats["binance"]["attempted"] += 1
            if fallback_reason:
                crypto_stats["nobitex"]["errors"].append(f"{asset}: {fallback_reason[:260]}")
                if "binance" in fallback_reason.lower() and provider_id != "binance":
                    crypto_stats["binance"]["attempted"] += 1
                    crypto_stats["binance"]["errors"].append(f"{asset}: {fallback_reason[:260]}")

            updated_at = quote_meta.get("last_trade_at") or quote_meta.get("updated_at")
            quotes.append({
                "provider": provider_name,
                "provider_id": provider_id,
                "symbol": asset,
                "label": label,
                "price": price,
                "unit": str(quote_meta.get("unit") or "USDT"),
                "day_change_pct": quote_meta.get("day_change_pct"),
                "day_low": quote_meta.get("day_low"),
                "day_high": quote_meta.get("day_high"),
                "as_of": str(updated_at or ""),
                "updated_at": str(quote_meta.get("updated_at") or ""),
                "last_trade_at": str(quote_meta.get("last_trade_at") or ""),
                "age_seconds": quote_meta.get("age_seconds"),
                "timestamp_status": str(quote_meta.get("timestamp_status") or ("verified" if is_live else "stale")),
                "is_live_quote": is_live,
                "stale": not is_live,
                "fallback_reason": fallback_reason or None,
                "price_timestamp_type": "exchange_last_trade",
            })
        except Exception as exc:
            message = f"{asset}: {type(exc).__name__}: {exc}"[:300]
            crypto_stats["nobitex"]["errors"].append(message)
            crypto_stats["binance"]["attempted"] += 1
            crypto_stats["binance"]["errors"].append(message)

    def provider_status(provider_id, name, state, total):
        available = int(state.get("available", 0))
        fresh = int(state.get("fresh", 0))
        status = (
            "connected" if fresh >= total else
            "partial" if fresh > 0 else
            "stale" if available > 0 else "failed"
        )
        provider_rows.append({
            "id": provider_id, "name": name, "status": status,
            "markets_ok": fresh, "markets_available": available,
            "markets_total": total, "api_key_required": False,
            "errors": list(state.get("errors") or [])[:6],
        })

    provider_status("nobitex", "نوبیتکس · قیمت لحظه‌ای", crypto_stats["nobitex"], 2)
    if crypto_stats["binance"]["attempted"] > 0:
        provider_status(
            "binance", "بایننس · پشتیبان عمومی",
            crypto_stats["binance"], crypto_stats["binance"]["attempted"],
        )

    tse_symbols = [("عیار", "صندوق طلای عیار"), ("سیلور", "صندوق نقره سیلور")]
    tse_state = {"available": 0, "fresh": 0, "errors": []}
    for symbol, label in tse_symbols:
        try:
            frame = fetch_tse_fund(symbol)
            if frame is None or frame.empty:
                raise ValueError("تاریخچهٔ نماد خالی است")
            last = frame.iloc[-1]
            fallback_price = float(pd.to_numeric(last.get("close"), errors="coerce"))
            if not fallback_price > 0:
                raise ValueError("قیمت پایانی تاریخی معتبر نیست")
            try:
                price_meta = dict(fetch_tse_latest_quote(symbol) or {})
                live_price = float(price_meta.get("price") or 0.0)
                if live_price > 0:
                    price = live_price
                else:
                    raise ValueError("پاسخ مظنهٔ زنده قیمت مثبت ندارد")
            except Exception as quote_exc:
                price = fallback_price
                raw_time = last.get("last_trade_at")
                stamp = pd.to_datetime(raw_time, utc=True, errors="coerce")
                if pd.isna(stamp):
                    stamp = pd.to_datetime(last.get("date"), utc=True, errors="coerce")
                age = max(0.0, (pd.Timestamp.now(tz="UTC") - stamp).total_seconds()) if pd.notna(stamp) else None
                has_trade_time = pd.notna(pd.to_datetime(raw_time, utc=True, errors="coerce"))
                price_meta = {
                    "provider": "TSETMC · آخرین تاریخچهٔ روزانه",
                    "updated_at": stamp.isoformat() if pd.notna(stamp) else None,
                    "last_trade_at": str(raw_time or ""),
                    "last_trade_time": str(last.get("last_trade_time") or ""),
                    "age_seconds": age,
                    "timestamp_status": "historical" if pd.notna(stamp) else "unverified",
                    "is_live_quote": bool(has_trade_time and age is not None and age <= 6 * 3600),
                    "fallback_reason": f"{type(quote_exc).__name__}: {quote_exc}"[:300],
                }
            is_live = bool(price_meta.get("is_live_quote"))
            tse_state["available"] += 1
            if is_live:
                tse_state["fresh"] += 1
            else:
                tse_state["errors"].append(f"{symbol}: قیمت تاریخی/آخرین معامله نمایش داده شد؛ مظنهٔ زنده تأیید نشد.")
            if price_meta.get("fallback_reason"):
                tse_state["errors"].append(f"{symbol}: {str(price_meta['fallback_reason'])[:260]}")
            updated_at = price_meta.get("last_trade_at") or price_meta.get("updated_at") or str(last.get("date") or "")
            quotes.append({
                "provider": price_meta.get("provider", "TSETMC"),
                "provider_id": "tsetmc",
                "symbol": symbol,
                "label": label,
                "price": price,
                "unit": "ریال",
                "day_change_pct": price_meta.get("day_change_pct"),
                "volume": float(price_meta.get("volume") or pd.to_numeric(last.get("volume"), errors="coerce") or 0.0),
                "as_of": str(updated_at or ""),
                "updated_at": str(price_meta.get("updated_at") or updated_at or ""),
                "last_trade_at": str(price_meta.get("last_trade_at") or ""),
                "last_trade_time": str(price_meta.get("last_trade_time") or ""),
                "is_live_quote": is_live,
                "stale": not is_live,
                "age_seconds": price_meta.get("age_seconds"),
                "timestamp_status": str(price_meta.get("timestamp_status") or ("verified" if is_live else "historical")),
                "fallback_reason": price_meta.get("fallback_reason"),
                "price_timestamp_type": "last_exchange_trade",
            })
        except Exception as exc:
            tse_state["errors"].append(f"{symbol}: {type(exc).__name__}: {exc}"[:300])

    tse_status = (
        "connected" if tse_state["fresh"] == 2 else
        "partial" if tse_state["fresh"] > 0 else
        "stale" if tse_state["available"] > 0 else "failed"
    )
    provider_rows.append({
        "id": "tsetmc", "name": "بورس ایران · TSETMC",
        "status": tse_status, "markets_ok": tse_state["fresh"],
        "markets_available": tse_state["available"], "markets_total": 2,
        "api_key_required": False, "errors": tse_state["errors"][:6],
    })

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
            is_live = not bool(item.get("stale"))
            updated_at = str(item.get("updated_at") or "")
            quotes.append({
                "provider": item.get("provider", "منبع مستقل نرخ ارز"),
                "provider_id": "iran-fx-" + rate_id,
                "symbol": symbol, "label": label,
                "price": float(item.get("price") or 0.0),
                "unit": "تومان",
                "day_change_pct": item.get("change_pct"),
                "day_low": item.get("low_24h"), "day_high": item.get("high_24h"),
                "as_of": updated_at, "updated_at": updated_at, "last_trade_at": updated_at,
                "is_live_quote": is_live, "stale": not is_live,
                "age_seconds": item.get("age_seconds"),
                "timestamp_status": "verified" if is_live else "stale",
                "cross_source_divergence_pct": item.get("cross_source_divergence_pct"),
                "cross_checked_by": item.get("cross_checked_by"),
                "cross_check_ok": item.get("cross_check_ok"),
                "fallback_reason": item.get("quality_warning"),
            })
    except Exception as exc:
        provider_rows.append({
            "id": "iran-fx", "name": "دلار آزاد و تتر · منابع مستقل",
            "status": "failed", "markets_ok": 0, "markets_available": 0,
            "markets_total": 2, "api_key_required": False,
            "errors": [f"{type(exc).__name__}: {exc}"[:300]],
        })

    return {
        "generated_at": generated_at,
        "api_key_required": False,
        "read_only": True,
        "providers": provider_rows,
        "quotes": quotes,
        "note": (
            "قیمت BTC/ETH از آخرین معاملهٔ زمان‌دار نوبیتکس و در صورت کهنگی/اختلال از معاملهٔ عمومی بایننس می‌آید. "
            "قیمت صندوق‌ها از مظنهٔ زندهٔ TSETMC است؛ اگر فقط تاریخچه در دسترس باشد، قیمت با برچسب کهنه و زمان واقعی نمایش داده می‌شود. "
            "زمان دریافت پاسخ جای زمان آخرین معامله ثبت نمی‌شود."
        ),
    }

def _release_version_key(value: str) -> tuple[int, ...]:
    match = re.search(r"(\d+(?:\.\d+){1,3})", str(value or ""))
    if not match:
        return ()
    parts = [int(part) for part in match.group(1).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def latest_app_release() -> dict:
    """Discover the newest stable APK release and compare it with this install."""
    from VERSION import __version__ as current_version

    response = requests.get(
        GITHUB_RELEASES_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "NOVA-Android-Updater"},
        timeout=15,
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
            "message": "هنوز هیچ GitHub Release پایدار برای NOVA منتشر نشده است؛ فایل‌های آزمایشی Actions به‌عنوان Release معرفی نمی‌شوند.",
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
        "available": has_apk,
        "update_available": update_available,
        "current_version": current_version,
        "latest_version": latest_version,
        "tag": tag,
        "name": release.get("name") or tag,
        "published_at": release.get("published_at"),
        "release_url": release.get("html_url"),
        "apk_url": apk.get("browser_download_url") if has_apk else None,
        "message": message,
    }
