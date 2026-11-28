"""On-device news aggregation, Firecrawl web research and update discovery."""
from __future__ import annotations

import os
import re
import time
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


def news_snapshot(asset: str = "all", limit: int = 40) -> dict:
    import pandas as pd
    import news_analyzer

    limit = max(6, min(60, int(limit)))
    errors = []
    frames = []
    calls = [
        ("Iran news", lambda: news_analyzer.fetch_iran_market_news(asset, limit=limit // 2)),
        ("International news", lambda: news_analyzer.fetch_metals_macro_news(
            ["gold", "silver", "bitcoin", "ethereum", "Federal Reserve"], limit=limit
        )),
        ("Crypto news", lambda: news_analyzer.fetch_free_crypto_news(
            ["BTC", "ETH"] if asset in {"all", "crypto", "btc", "eth"} else [asset], limit=limit
        )),
    ]
    for name, fn in calls:
        try:
            frame = fn()
            if frame is not None and not frame.empty:
                frames.append(frame)
        except Exception as exc:
            errors.append({"source_group": name, "error": f"{type(exc).__name__}: {exc}"[:240]})
    if not frames:
        return {
            "asset": asset, "articles": [], "count": 0, "errors": errors,
            "message": "فعلاً از هیچ‌کدام از منابع خبر دریافت نشد؛ اتصال اینترنت و دسترسی ناشرها را بررسی کن.",
        }
    combined = pd.concat(frames, ignore_index=True, sort=False)
    combined = news_analyzer.deduplicate_news(combined)
    combined = combined.head(limit)
    records = []
    for row in combined.to_dict("records"):
        records.append({
            "title": str(row.get("title") or "")[:260],
            "description": re.sub(r"<[^>]+>", " ", str(row.get("description") or ""))[:900],
            "published_at": str(row.get("published_at") or ""),
            "source": str(row.get("source") or row.get("publisher_group") or "منبع خبری"),
            "url": str(row.get("url") or ""),
        })
    return {
        "asset": asset, "articles": records, "count": len(records),
        "configured_iran_sources": ["IRNA", "ISNA", "Tasnim"],
        "configured_global_sources": ["CoinDesk", "Mining.com", "Kitco News"],
        "errors": errors,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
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
