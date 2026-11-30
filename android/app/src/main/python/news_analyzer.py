"""
news_analyzer.py

⚠️ آپدیت مهم: پلن رایگان Developer نوبیتکس... نه ببخشید، منظور CryptoPanic
است - طبق اعلامیه خودشون، پلن رایگان Developer API از ۱ آوریل ۲۰۲۶ **کاملاً
حذف شده** و فقط پلن‌های پولی باقی مانده‌اند
(https://cryptopanic.com/developers/api/). برای همین منبع پیش‌فرض اخبار
کریپتوی این پروژه دیگر CryptoPanic نیست.

منبع پیش‌فرض جدید (کاملاً رایگان، بدون کلید/ثبت‌نام): فیدهای RSS عمومی
CoinDesk و Cointelegraph (`fetch_free_crypto_news`). چون RSS رأی
bullish/bearish واقعی کاربران را نمی‌دهد (برخلاف CryptoPanic)، امتیاز
احساسات از روی متن تیتر/خلاصه خبر با `score_text_sentiment` محاسبه می‌شود -
دقتش کمتر از رأی واقعی کاربرهاست، ولی رایگان و همیشه در دسترس است.

اگر خودت اشتراک پولی CryptoPanic داری، توابع `fetch_cryptopanic_posts` و
`cryptopanic_sentiment_score` هنوز موجودند و کار می‌کنند (چون منطقاً هیچ‌چیز
تو خودِ API عوض نشده، فقط پلن رایگانش دیگر وجود ندارد) - کافیه
CRYPTOPANIC_TOKEN را با کلید پلن پولی‌ات ست کنی.

- اخبار عمومی/بورس: NewsAPI.org -> https://newsapi.org/register (پلن رایگان محدود دارد)

روش کلیدها را در متغیر محیطی بگذار، نه داخل کد:
    export CRYPTOPANIC_TOKEN="..."   # فقط اگر پلن پولی CryptoPanic داری
    export NEWSAPI_KEY="..."

⚠️ محدودیت‌های صادقانه:
- منبع رایگان جدید (RSS) فقط تیتر/خلاصه خبر می‌دهد، نه رأی جمعی معامله‌گرها؛
  پس امتیازش از حدس NLP روی متن می‌آید، نه «نظر جمعی واقعی» مثل قبل.
- برای اخبار عمومی، اگر کتابخانه NLP نصب نباشد، از یک لیست کلمات مثبت/منفی ساده
  استفاده می‌شود که خیلی خام است (مثلاً طعنه یا نفی را نمی‌فهمد). برای دقت بهتر
  نصب کن: pip install vaderSentiment --break-system-packages
- اخبار به‌تنهایی یک استراتژی معاملاتی نیست؛ اینجا فقط یک «فیلتر» است که کنار
  سیگنال تکنیکال استفاده می‌شود، نه جایگزین آن.
"""

import os
import requests
import pandas as pd
import numpy as np
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus
import re
import hashlib
import time as _time
from concurrent.futures import ThreadPoolExecutor

from http_utils import get_with_retry


def _contains_persian(text: str) -> bool:
    """True if the text contains any character in the Persian/Arabic Unicode
    block (U+0600–U+06FF). Used to avoid scoring Persian text with the
    English-only VADER lexicon (which would report a misleading neutral)."""
    return any("\u0600" <= ch <= "\u06ff" for ch in (text or ""))


def _decay_reference_time(as_of=None) -> "pd.Timestamp":
    """Resolve the reference timestamp for news time-decay.

    Audit fix (stage-2 issue #4): in historical replay/backtest the decay of a
    news item must be measured from the *decision* time, never wall-clock
    ``now()`` — otherwise a 2025 decision would decay news using a 2026 clock.

    - If ``as_of`` is provided it is used (parsed as UTC).
    - Else, in historical mode we refuse to silently use ``now()`` (fail-closed):
      the caller must pass the decision time.
    - Else (live mode) wall-clock ``now()`` is the correct reference.
    """
    if as_of is not None:
        ts = pd.to_datetime(as_of, utc=True, errors="coerce")
        if pd.isna(ts):
            raise ValueError(f"invalid as_of for news decay: {as_of!r}")
        return ts
    try:
        from runtime_config import is_historical_mode
        if is_historical_mode():
            raise ValueError(
                "news decay requires an explicit as_of/decision_time in historical mode; "
                "refusing to fall back to wall-clock now()"
            )
    except ImportError:
        pass
    return pd.Timestamp.now(tz="UTC")

CRYPTOPANIC_BASE = "https://cryptopanic.com/api/v1/posts/"
NEWSAPI_BASE = "https://newsapi.org/v2/everything"

# فیدهای RSS عمومی و کاملاً رایگان (بدون کلید/ثبت‌نام) - جایگزین پیش‌فرض CryptoPanic
# ناشران خبری از RSS عمومی؛ نبود یک منبع نباید کل خبرخوان را متوقف کند.
# این سه منبع خارجی برای کریپتو/فلزات به‌صورت مستقیم خوانده می‌شوند.
CRYPTO_RSS_FEEDS = {
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "Mining.com": "https://www.mining.com/feed/",
    "Kitco News": "https://www.kitco.com/news/rss/kitconewsfeedextended.xml",
    "Cointelegraph": "https://cointelegraph.com/rss",
    "The Block": "https://www.theblock.co/rss.xml",
}
IRAN_NEWS_PUBLISHERS = {
    # Direct, public publisher feeds. These are not Google News site-searches.
    "IRNA": "https://www.irna.ir/rss",
    "ISNA": "https://www.isna.ir/rss",
    "Tasnim": "https://www.tasnimnews.ir/fa/rss/feed/0/0/8/1/TopStories",
}
FOREIGN_NEWS_PUBLISHERS = {
    "CoinDesk": "coindesk.com",
    "Mining.com": "mining.com",
    "Kitco News": "kitco.com",
    "Reuters": "reuters.com",
    "Investing.com": "investing.com",
    "Cointelegraph": "cointelegraph.com",
    "World Gold Council": "gold.org",
    "Silver Institute": "silverinstitute.org",
    "The Block": "theblock.co",
    "CNBC": "cnbc.com",
    "MarketWatch": "marketwatch.com",
    "Bloomberg": "bloomberg.com",
    "Financial Times": "ft.com",
    "Yahoo Finance": "finance.yahoo.com",
}
IRAN_MARKET_PUBLISHERS = {
    "دنیای اقتصاد": "donya-e-eqtesad.com",
    "اقتصادآنلاین": "eghtesadonline.com",
    "تجارت‌نیوز": "tejaratnews.com",
    "اقتصادنیوز": "eghtesadnews.com",
    "بورس‌نیوز": "boursenews.ir",
    "ایبِنا": "ibena.ir",
    "سنا": "sena.ir",
    "خبرآنلاین": "khabaronline.ir",
}

# لیست خام کلمات - فقط fallback وقتی هیچ کتابخانه NLP نصب نیست
_POSITIVE_WORDS = {
    "surge", "rally", "bullish", "gain", "gains", "growth", "soar", "jump",
    "record", "high", "profit", "boom", "recovery", "breakthrough", "adoption",
    "upgrade", "positive", "win", "approval", "approved", "success",
}
_NEGATIVE_WORDS = {
    "crash", "plunge", "bearish", "loss", "losses", "decline", "drop", "fall",
    "selloff", "sell-off", "ban", "hack", "hacked", "fraud", "scam", "lawsuit",
    "investigation", "collapse", "fear", "warning", "risk", "recession", "default",
}


def fetch_cryptopanic_posts(currencies=None, filter_="rising", limit=50):
    """
    دریافت اخبار و رأی‌های bullish/bearish کاربران از CryptoPanic.
    ⚠️ نیاز به اشتراک پولی دارد (پلن رایگان از ۱ آوریل ۲۰۲۶ حذف شده). اگه
    اشتراک پولی نداری، از fetch_free_crypto_news استفاده کن که پیش‌فرض این
    پروژه است و کاملاً رایگان است.
    currencies: لیست نمادها مثل ['BTC', 'ETH']
    filter_: 'rising', 'hot', 'bullish', 'bearish', 'important', ...
    """
    token = os.environ.get("CRYPTOPANIC_TOKEN")
    if not token:
        raise EnvironmentError(
            "متغیر محیطی CRYPTOPANIC_TOKEN تنظیم نشده. توجه: پلن رایگان "
            "CryptoPanic از ۱ آوریل ۲۰۲۶ حذف شده، پس این کلید فقط اگه اشتراک "
            "پولی داری لازمه - export CRYPTOPANIC_TOKEN='...'. برای جایگزین "
            "رایگان از fetch_free_crypto_news استفاده کن."
        )

    params = {"auth_token": token, "filter": filter_, "public": "true"}
    if currencies:
        params["currencies"] = ",".join(currencies)

    resp = get_with_retry(CRYPTOPANIC_BASE, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    results = data.get("results", [])[:limit]

    rows = []
    for post in results:
        votes = post.get("votes", {})
        rows.append({
            "title": post.get("title"),
            "published_at": post.get("published_at"),
            "positive_votes": votes.get("positive", 0),
            "negative_votes": votes.get("negative", 0),
            "important_votes": votes.get("important", 0),
            "url": post.get("url"),
        })
    return pd.DataFrame(rows)


_FREE_CRYPTO_NEWS_CACHE = {}
_NEWSAPI_NEWS_CACHE = {}

def _assert_live_news_allowed(as_of=None, source_name="live news"):
    """Historical/replay code must use an archived PIT source, never a live feed."""
    try:
        from runtime_config import is_historical_mode
        historical = is_historical_mode()
    except Exception:
        historical = False
    if historical:
        raise RuntimeError(
            f"{source_name} is not point-in-time replay safe in historical mode. Use PIT news/event store for as_of={as_of!r}."
        )


def _filter_news_pit(df: pd.DataFrame, as_of=None) -> pd.DataFrame:
    """Fail-closed PIT filter for records carrying publication/availability timestamps."""
    if df is None or df.empty or as_of is None:
        return df if df is not None else pd.DataFrame()
    cutoff = pd.to_datetime(as_of, utc=True, errors="coerce")
    if pd.isna(cutoff):
        raise ValueError(f"invalid as_of={as_of!r}")
    out = df.copy()
    for field in ("event_time", "published_at", "available_at", "ingested_at", "ingestion_time"):
        if field not in out.columns:
            continue
        ts = pd.to_datetime(out[field], utc=True, errors="coerce")
        # Unknown timestamps are excluded in PIT mode; future timestamps are excluded too.
        out = out.loc[ts.notna() & (ts <= cutoff)].copy()
    return out.reset_index(drop=True)


def fetch_pit_news(as_of, *, assets=None, path=None, limit=100) -> pd.DataFrame:
    """Return archived news/events available at `as_of` from the PIT event store.

    Historical mode uses this function instead of live RSS/API sources. Each record
    must have an availability timestamp no later than the decision time.
    """
    from runtime_config import PIT_DATA_DIR
    store_path = path or (PIT_DATA_DIR / "news_events.json")
    try:
        from pit_event_store import PITEventStore
        rows = PITEventStore(store_path).query(as_of, assets=assets, require_available_at=True)
    except Exception:
        return pd.DataFrame(columns=["title", "description", "published_at", "available_at", "source", "url"])
    if not rows:
        return pd.DataFrame(columns=["title", "description", "published_at", "available_at", "source", "url"])
    df = pd.DataFrame(rows)
    if "text" in df.columns and "description" not in df.columns:
        df["description"] = df["text"]
    if "source" not in df.columns:
        df["source"] = "PITEventStore"
    # Historical consumers must have an explicit availability timestamp.
    # Falling back to publication time can create look-ahead whenever a provider
    # published first and delivered/indexed the item later.
    if "available_at" not in df.columns:
        return pd.DataFrame(columns=["title", "description", "published_at", "available_at", "source", "url"])
    df = _filter_news_pit(df, as_of=as_of)
    if as_of is not None and df.empty:
        return df
    return deduplicate_news(df).head(int(limit)).reset_index(drop=True)



def _feed_xml_local_name(node) -> str:
    """Return an XML local name independent of RSS/Atom namespace prefixes."""
    tag = getattr(node, "tag", "")
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].split(":", 1)[-1].strip().lower()


def _feed_child_text(entry, names) -> str:
    wanted = set(names)
    for child in list(entry):
        if _feed_xml_local_name(child) in wanted:
            return " ".join("".join(child.itertext()).split())
    return ""


def _feed_entry_link(entry) -> str:
    links = [child for child in list(entry) if _feed_xml_local_name(child) == "link"]
    # Atom feeds commonly expose the human-readable URL in rel="alternate";
    # rel="enclosure" may appear first and must not be mistaken for the story URL.
    for child in links:
        href = str(child.attrib.get("href") or "").strip()
        rel = str(child.attrib.get("rel") or "").strip().lower()
        if href and rel in {"", "alternate"}:
            return href
    for child in links:
        value = " ".join("".join(child.itertext()).split())
        if value:
            return value
        href = str(child.attrib.get("href") or "").strip()
        if href:
            return href
    return ""


def _parse_public_feed_entries(root, source_name: str, available_at: str) -> list[dict]:
    """Normalize RSS 2.0 <item> and Atom <entry> into one attributed schema."""
    rows = []
    for entry in root.iter():
        if _feed_xml_local_name(entry) not in {"item", "entry"}:
            continue
        title = _feed_child_text(entry, ("title",))
        if not title:
            continue
        description = _feed_child_text(
            entry, ("description", "summary", "content", "encoded", "subtitle")
        )
        published_at = _feed_child_text(
            entry, ("pubdate", "published", "date", "updated", "issued", "created")
        )
        row = {
            "title": title,
            "description": description,
            "published_at": published_at,
            "available_at": available_at,
            "ingested_at": available_at,
            "source": source_name,
            "url": _feed_entry_link(entry),
        }
        image_extractor = globals().get("_feed_item_image_url")
        if callable(image_extractor):
            try:
                row["image_url"] = image_extractor(entry) or None
            except Exception:
                row["image_url"] = None
        rows.append(row)
    return rows



def fetch_free_crypto_news(currencies=None, limit=40, *, cache_seconds=300.0, as_of=None) -> pd.DataFrame:
    """Fetch public crypto headlines from RSS 2.0 and Atom publishers concurrently.

    Live feeds are not an archived point-in-time source. In historical mode this
    function refuses live access; publication-time filtering below is explicitly
    marked as not replay-safe because historical provider-availability cannot be
    proven from a current feed response.
    """
    _assert_live_news_allowed(as_of=as_of, source_name="free crypto RSS/Atom")
    normalized_as_of = None if as_of is None else pd.to_datetime(as_of, utc=True, errors="coerce")
    if as_of is not None and pd.isna(normalized_as_of):
        raise ValueError(f"invalid as_of={as_of!r}")
    key = (
        tuple(sorted(str(x).upper() for x in (currencies or []))),
        int(limit),
        None if normalized_as_of is None else normalized_as_of.isoformat(),
    )
    now = _time.monotonic()
    cached = _FREE_CRYPTO_NEWS_CACHE.get(key)
    if cache_seconds > 0 and cached and now - cached[0] < float(cache_seconds):
        return cached[1].copy()

    def fetch_one_feed(spec):
        source_name, feed_url = spec
        try:
            response = get_with_retry(
                feed_url,
                max_retries=1,
                base_delay=0.25,
                max_delay=0.75,
                timeout=8,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            response.raise_for_status()
            root = ET.fromstring(response.content)
            # Record publisher availability after receipt and successful parsing,
            # not at request start (which can precede a slow response by seconds).
            available_at = pd.Timestamp.now(tz="UTC").isoformat()
            return _parse_public_feed_entries(root, source_name, available_at)
        except Exception:
            # One failing publisher must not block healthy publishers.
            return []

    feed_specs = list(CRYPTO_RSS_FEEDS.items())
    rows = []
    with ThreadPoolExecutor(max_workers=max(1, min(5, len(feed_specs)))) as executor:
        for feed_rows in executor.map(fetch_one_feed, feed_specs):
            rows.extend(feed_rows)

    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame

    if currencies:
        needles = [str(value).lower() for value in currencies if str(value).strip()]
        if needles:
            mask = frame.apply(
                lambda row: any(
                    needle in f"{row['title']} {row['description']}".lower()
                    for needle in needles
                ),
                axis=1,
            )
            frame = frame.loc[mask].copy()

    result = deduplicate_news(frame).head(int(limit)).reset_index(drop=True)
    if normalized_as_of is not None:
        published = pd.to_datetime(result["published_at"], utc=True, errors="coerce")
        result = result.loc[published.notna() & (published <= normalized_as_of)].copy()
        result.attrs["pit_safe"] = False
        result.attrs["pit_note"] = (
            "live RSS/Atom snapshot; publication-filtered only, not historically "
            "availability-proven"
        )
    _FREE_CRYPTO_NEWS_CACHE[key] = (now, result.copy())
    return result
def cryptopanic_sentiment_score(posts_df: pd.DataFrame, half_life_hours: float = 24.0, as_of=None) -> dict:
    """
    امتیاز احساسات بر پایه رأی واقعی کاربران، نه حدس NLP.
    خروجی بین -1 (کاملاً نزولی) تا +1 (کاملاً صعودی).

    ⚠️ اصلاح (بررسی خارجی #10): مثل newsapi_sentiment_score، رأی‌های پست‌های
    تازه‌تر با decay نمایی وزن بیشتری می‌گیرند (نیم‌عمر پیش‌فرض ۲۴ ساعت) -
    یک پست پرطرفدار از ۵ روز پیش نباید هم‌وزن یک پست همین‌الان باشد.
    """
    if posts_df.empty:
        return {"score": 0.0, "label": "بدون داده", "total_posts": 0}

    now = _decay_reference_time(as_of)
    weighted_pos, weighted_neg = 0.0, 0.0
    total_pos = posts_df["positive_votes"].sum()
    total_neg = posts_df["negative_votes"].sum()

    for _, row in posts_df.iterrows():
        weight = 1.0
        published_at = row.get("published_at")
        if published_at:
            ts = pd.to_datetime(published_at, utc=True, errors="coerce")
            if pd.notna(ts):
                age_hours = max(0.0, (now - ts).total_seconds() / 3600)
                weight = 0.5 ** (age_hours / half_life_hours)
        weighted_pos += row.get("positive_votes", 0) * weight
        weighted_neg += row.get("negative_votes", 0) * weight

    weighted_total = weighted_pos + weighted_neg
    if weighted_total == 0:
        return {"score": 0.0, "label": "خنثی (بدون رأی)", "total_posts": len(posts_df)}

    score = (weighted_pos - weighted_neg) / weighted_total
    if score > 0.3:
        label = "صعودی (bullish)"
    elif score < -0.3:
        label = "نزولی (bearish)"
    else:
        label = "خنثی"

    return {
        "score": round(float(score), 3), "label": label,
        "total_posts": len(posts_df), "positive_votes": int(total_pos),
        "negative_votes": int(total_neg),
        "note": f"وزن‌دار بر اساس تازگی رأی/پست (نیم‌عمر {half_life_hours} ساعت).",
    }


def fetch_newsapi_headlines(query, language="en", page_size=30, *, cache_seconds=120.0, as_of=None):
    """دریافت اخبار عمومی/اقتصادی از NewsAPI.org با کش مستقل و PIT-safe.

    در حالت تاریخی (`as_of` یا historical_mode) درخواست بدون کلید زمان‌بندی قابل
    اتکا نباید به دادهٔ امروز متصل شود؛ برای replay واقعی باید خبر PIT از store
    تاریخی وارد شود. این تابع بنابراین در historical mode سخت fail می‌کند.
    """
    from runtime_config import is_historical_mode
    if is_historical_mode():
        raise RuntimeError("live NewsAPI is disabled in historical mode; use a PIT news store")
    api_key = os.environ.get("NEWSAPI_KEY")
    if not api_key:
        raise EnvironmentError(
            "متغیر محیطی NEWSAPI_KEY تنظیم نشده. در newsapi.org ثبت‌نام کن: "
            "export NEWSAPI_KEY='...'"
        )

    import time as _time
    normalized_as_of = None if as_of is None else pd.to_datetime(as_of, utc=True, errors="coerce")
    if as_of is not None and pd.isna(normalized_as_of):
        raise ValueError(f"invalid as_of={as_of!r}")
    key = (str(query).strip(), str(language).lower(), int(page_size),
           None if normalized_as_of is None else normalized_as_of.isoformat())
    now = _time.monotonic()
    cached = _NEWSAPI_NEWS_CACHE.get(key)
    if cache_seconds > 0 and cached and now - cached[0] < float(cache_seconds):
        return cached[1].copy()

    params = {
        "q": query, "language": language, "sortBy": "publishedAt",
        "pageSize": page_size, "apiKey": api_key,
    }
    resp = get_with_retry(NEWSAPI_BASE, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "ok":
        raise ValueError(f"NewsAPI خطا داد: {data.get('message')}")

    articles = data.get("articles", [])
    ingested_at = pd.Timestamp.now(tz="UTC").isoformat()
    rows = [{
        "title": a.get("title"), "description": a.get("description"),
        "published_at": a.get("publishedAt"), "available_at": ingested_at, "ingested_at": ingested_at,
        "source": (a.get("source") or {}).get("name"),
        "url": a.get("url"),
    } for a in articles]
    result = pd.DataFrame(rows)
    if normalized_as_of is not None and not result.empty:
        # In normal/live mode retain the public function's compatibility contract:
        # `as_of` filters by publication time. This result is explicitly marked as
        # *not* replay-safe because provider availability before the cutoff cannot
        # be proven from a live NewsAPI response. Historical mode is blocked above.
        published = pd.to_datetime(result["published_at"], utc=True, errors="coerce")
        result = result.loc[published.notna() & (published <= normalized_as_of)].copy()
        result.attrs["pit_safe"] = False
        result.attrs["pit_note"] = "live NewsAPI response; publication-filtered only, not historically availability-proven"
    _NEWSAPI_NEWS_CACHE[key] = (now, result.copy())
    return result.reset_index(drop=True)


def score_text_sentiment(text: str) -> float:
    """
    امتیاز احساسات یک متن، بین -1 تا +1.
    اگر vaderSentiment نصب باشد از آن استفاده می‌شود (دقیق‌تر، چون منفی‌سازی و
    قیدهای تشدیدکننده مثل "very"/"not" را می‌فهمد)، وگرنه از یک لیست کلمات
    ساده (خام، فقط fallback) استفاده می‌شود.

    ⚠️ باگ واقعی که هنگام اجرای تست (نه در بررسی خارجی) کشف و اصلاح شد:
    لغت‌نامه‌ی عمومی VADER اصلاً برای متن مالی/کریپتو ساخته نشده و به‌شکل
    سیستماتیک نامتقارن است - کلمات منفی رایج مالی مثل crash/loss/drop/fear/
    hacked/fraud/scam/collapse در لغت‌نامه‌ی عمومی VADER هم هستند (چون در
    انگلیسی روزمره هم منفی‌اند)، ولی کلمات صعودی رایج مالی/کریپتو مثل surge/
    rally/soar/bullish/boom/breakthrough اصلاً در لغت‌نامه‌ی عمومی نیستند
    (امتیاز خنثی 0.0 می‌گیرند، چون خارج از زمینه‌ی مالی معنای احساسی قوی‌ای
    ندارند). نتیجه: یک تیتر «bitcoin surge rally record high» با VADER خام
    دقیقاً compound=0.0 می‌گیرد، در حالی که «bitcoin crash plunge fear» با
    همون VADER خام compound=-0.78 می‌گیرد - یعنی اخبار صعودی به‌طور سیستماتیک
    دست‌کم گرفته می‌شدند و فیلتر اخبار (apply_news_filter) و عامل اخبار در
    multi_factor.py هر دو به این سوگیری منفی آلوده بودند. الان یک لغت‌نامه‌ی
    مکمل مالی/کریپتو (فقط کلمات به‌وضوح یک‌طرفه، نه کلمات مبهم) به نسخه‌ی
    VADER اضافه می‌شود (`analyzer.lexicon.update(...)`) - VADER بعد از این
    آپدیت هنوز منفی‌سازی/قید تشدید را طبق منطق خودش اعمال می‌کند (فقط
    امتیاز پایه‌ی این کلمات خاص عوض شده)، پس چیزی از قدرت اصلی VADER گم نشده.
    """
    if not text:
        return 0.0
    # ⚠️ VADER (even with the finance lexicon additions) is an ENGLISH-only
    # lexicon: it contains zero Persian entries, so a Persian headline scores a
    # misleading ~0.0 (neutral) regardless of whether it is strongly bullish or
    # bearish. If the text is (partly) Persian, score it with the dedicated
    # Persian phrase counter from news_intelligence instead of silently letting
    # VADER report neutral. The result is normalized to the same [-1, 1] contract.
    # Mixed-language headlines are common. Score Persian and Latin spans separately
    # and combine only available evidence; do not let one language suppress the other.
    has_persian = _contains_persian(text)
    has_latin = any("a" <= ch.lower() <= "z" for ch in text)
    components = []
    if has_persian:
        try:
            from news_intelligence import _count_persian_sentiment
            pos, neg = _count_persian_sentiment(text.lower())
            total = pos + neg
            if total:
                components.append((pos - neg) / total)
        except Exception:
            pass
    if has_latin or not has_persian:
        try:
            analyzer = _get_finance_aware_vader()
            components.append(analyzer.polarity_scores(text)["compound"])
        except ImportError:
            words = text.lower().split()
            pos = sum(1 for w in words if w.strip(".,!?") in _POSITIVE_WORDS)
            neg = sum(1 for w in words if w.strip(".,!?") in _NEGATIVE_WORDS)
            total = pos + neg
            if total:
                components.append((pos - neg) / total)
    if components:
        return max(-1.0, min(1.0, sum(components) / len(components)))
    return 0.0


# --- مقادیر لغت‌نامه مالی/کریپتو مکمل ---------------------------------------
# فقط کلمات واقعاً یک‌طرفه (نه مبهم مثل "high"/"record"/"win" که بار احساسی
# قوی‌شون به‌شدت وابسته به زمینه‌ست) با مقیاس تقریباً هم‌ارز خودِ VADER (بین
# -4 تا +4؛ کلمات موجود مشابه مثل profit=1.9, crash=-1.7, fear=-2.2 به‌عنوان
# لنگر انتخاب شدند تا این کلمات جدید هم‌وزن/متعادل با بقیه لغت‌نامه باشند).
_FINANCE_LEXICON_ADDITIONS = {
    # صعودی
    "surge": 2.2, "rally": 2.0, "soar": 2.5, "bullish": 2.3, "boom": 2.2,
    "breakthrough": 2.3, "recovery": 1.7, "jump": 1.4, "adoption": 1.2,
    "upgrade": 1.1, "uptrend": 1.6, "moon": 1.8, "rebound": 1.6,
    # نزولی
    "plunge": -2.5, "bearish": -2.3, "selloff": -2.0, "sell-off": -2.0,
    "decline": -1.3, "fall": -1.0, "hack": -2.5, "investigation": -1.2,
    "default": -1.8, "downtrend": -1.6, "slump": -1.8, "tumble": -1.7,
}

_finance_vader_analyzer = None


def _get_finance_aware_vader():
    """
    نمونه‌ی SentimentIntensityAnalyzer را (فقط یک‌بار، چون ساختنش کمی هزینه دارد)
    با لغت‌نامه‌ی مکمل مالی/کریپتو بالا آپدیت می‌کند و برمی‌گرداند. اگر
    vaderSentiment نصب نباشد، ImportError را همون‌طور که caller انتظار داره
    (score_text_sentiment) دوباره raise می‌کنه.
    """
    global _finance_vader_analyzer
    if _finance_vader_analyzer is None:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
        analyzer = SentimentIntensityAnalyzer()
        analyzer.lexicon.update(_FINANCE_LEXICON_ADDITIONS)
        _finance_vader_analyzer = analyzer
    return _finance_vader_analyzer


def newsapi_sentiment_score(articles_df: pd.DataFrame, half_life_hours: float = 24.0, as_of=None) -> dict:
    """
    میانگین احساسات روی تیتر+توضیح خبرها.

    ⚠️ اصلاح (بررسی خارجی #10): قبلاً میانگین ساده (هم‌وزن) بین همه‌ی خبرها
    گرفته می‌شد - یعنی خبر ۳۰ دقیقه پیش دقیقاً همون وزن خبر ۵ روز پیش را
    داشت. الان با نمایی decay بر اساس `published_at`، خبرهای تازه‌تر وزن
    بیشتری می‌گیرند: وزن هر خبر = 0.5 ** (ساعت‌های گذشته / half_life_hours).
    یعنی با half_life_hours پیش‌فرض ۲۴، خبر یک روز پیش نصف وزن خبر همین‌الان
    را دارد، خبر دو روز پیش یک‌چهارم، و به همین ترتیب.

    اگه published_at یک خبر قابل‌پارس نباشد یا کلاً وجود نداشته باشد، آن خبر
    وزن ۱ (خنثی نسبت به decay، نه حذف) می‌گیرد - نه اینکه کل تابع خراب شود.
    """
    if articles_df.empty:
        return {"score": 0.0, "label": "بدون داده", "total_articles": 0}

    now = _decay_reference_time(as_of)
    scores, weights = [], []
    for _, row in articles_df.iterrows():
        text = f"{row.get('title', '')} {row.get('description', '')}"
        scores.append(score_text_sentiment(text))

        weight = 1.0
        published_at = row.get("published_at")
        if published_at:
            ts = pd.to_datetime(published_at, utc=True, errors="coerce")
            if pd.notna(ts):
                age_hours = max(0.0, (now - ts).total_seconds() / 3600)
                weight = 0.5 ** (age_hours / half_life_hours)
        weights.append(weight)

    total_weight = sum(weights)
    if total_weight <= 0:
        avg = sum(scores) / len(scores) if scores else 0.0
    else:
        avg = sum(s * w for s, w in zip(scores, weights)) / total_weight

    if avg > 0.15:
        label = "مثبت"
    elif avg < -0.15:
        label = "منفی"
    else:
        label = "خنثی"

    return {
        "score": round(avg, 3), "label": label, "total_articles": len(articles_df),
        "note": f"میانگین وزن‌دار بر اساس تازگی خبر (نیم‌عمر {half_life_hours} ساعت) - نه میانگین ساده هم‌وزن.",
    }


SOURCE_WEIGHTS={"Reuters":1.0,"Bloomberg":1.0,"CNBC":.9,"Financial Times":.95,"Kitco":.9,"CoinDesk":.85,"Cointelegraph":.75,"IRNA":.9,"ISNA":.8,"Tasnim":.75,"Google News":.55}
EVENT_RULES={"rate_hike":([ -2.5,-1.5],["rate hike","higher rates","interest rate increase","افزایش نرخ بهره"]),"rate_cut":([1.8,1.0],["rate cut","lower rates","interest rate reduction","کاهش نرخ بهره"]),"inflation":([1.2,-1.2],["inflation rises","inflation surge","تورم افزایش","تورم"]),"geopolitics":([1.0,-.5],["war","attack","conflict","تحریم","جنگ","درگیری"]),"regulation":([1.2,-1.4],["etf approval","approved","ban","regulation","ممنوعیت","تأیید"]),"central_bank_gold":([1.6,0],["central bank buys gold","gold reserves","خرید طلا توسط بانک مرکزی"]),"crypto_security":([-1.8,.8],["hack","exploit","breach","هک","آسیب پذیری"])}

def _normalize_title(text):
    text=re.sub(r"https?://\S+","",str(text or "").lower()); text=re.sub(r"[^\w\sآ-ی]"," ",text); return re.sub(r"\s+"," ",text).strip()

def deduplicate_news(df):
    if df is None or df.empty: return pd.DataFrame(columns=["title","description","published_at","source","url"])
    out=df.copy(); out["_key"]=out["title"].map(_normalize_title); out["_hash"]=out["_key"].map(lambda x:hashlib.sha1(x.encode("utf-8")).hexdigest()); out["_w"]=out["source"].map(lambda x:SOURCE_WEIGHTS.get(str(x),.55)); out=out.sort_values(["_hash","_w"],ascending=[True,False]); return out.drop_duplicates("_hash",keep="first").drop(columns=["_key","_hash","_w"]).reset_index(drop=True)

def _feed_item_image_url(item) -> str:
    """Extract publisher-provided images from RSS/Atom media and enclosure tags."""
    for child in item.iter():
        local = _xml_local_name(child.tag)
        attrs = getattr(child, "attrib", {}) or {}
        if local in {"thumbnail", "content", "image", "enclosure"}:
            candidate = attrs.get("url") or attrs.get("href") or attrs.get("src")
            media_type = str(attrs.get("type") or "").lower()
            if candidate and (local != "enclosure" or media_type.startswith("image/") or not media_type):
                value = str(candidate).strip()
                if value.startswith(("https://", "http://")):
                    return value
    return ""


def _google_news_rss(query, lang="fa", country="IR", limit=20, as_of=None, publisher=None):
    """Fetch one publisher-scoped Google News RSS query and preserve failures."""
    _assert_live_news_allowed(as_of=as_of, source_name="Google News RSS")
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl={lang}&gl={country}&ceid={country}:{lang}"
    label = str(publisher or query)
    try:
        response = get_with_retry(url, max_retries=1, base_delay=0.25, max_delay=0.75, timeout=8, headers={"User-Agent": "NOVA/15.10 Android Research"})
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except Exception as exc:
        frame = pd.DataFrame(columns=["title", "description", "published_at", "available_at", "source", "url", "image_url"])
        frame.attrs["provider_status"] = [{
            "publisher": label, "status": "failed", "count": 0,
            "error": f"{type(exc).__name__}: {exc}"[:260],
        }]
        return frame

    rows = []
    ingested_at = pd.Timestamp.now(tz="UTC").isoformat()
    for item in root.findall(".//item")[:max(0, int(limit))]:
        rows.append({
            "title": (item.findtext("title") or "").strip(),
            "description": (item.findtext("description") or "").strip(),
            "published_at": item.findtext("pubDate"),
            "available_at": ingested_at,
            "ingested_at": ingested_at,
            "source": (item.findtext("source") or publisher or "Google News"),
            "publisher_group": publisher or "",
            "url": item.findtext("link"),
            "image_url": _feed_item_image_url(item) or None,
        })
    frame = pd.DataFrame(rows, columns=[
        "title", "description", "published_at", "available_at", "ingested_at",
        "source", "publisher_group", "url", "image_url",
    ])
    frame.attrs["provider_status"] = [{
        "publisher": label,
        "status": "connected" if rows else "empty",
        "count": len(rows),
        "error": None if rows else "RSS پاسخ داد، اما برای عبارت فعلی خبری پیدا نشد.",
    }]
    return frame


def _empty_news_frame(provider_status):
    frame = pd.DataFrame(columns=[
        "title", "description", "published_at", "available_at",
        "source", "publisher_group", "url", "image_url",
    ])
    frame.attrs["provider_status"] = list(provider_status)
    return frame


def _xml_local_name(tag: str) -> str:
    return str(tag or "").rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()


def _feed_item_value(item, names: set[str]) -> str:
    for child in item.iter():
        if _xml_local_name(child.tag) in names:
            value = " ".join("".join(child.itertext()).split()).strip()
            if value:
                return value
            if child.attrib.get("href"):
                return str(child.attrib["href"]).strip()
    return ""


def _fetch_iran_publisher_feed(publisher: str, feed_url: str, limit: int) -> pd.DataFrame:
    columns = ["title", "description", "published_at", "available_at", "ingested_at", "source", "publisher_group", "url", "image_url"]
    try:
        response = get_with_retry(
            feed_url,
            max_retries=1, base_delay=0.25, max_delay=0.75,
            timeout=8,
            headers={
                "User-Agent": "Mozilla/5.0 (Linux; Android 13) NOVA/15.10 news-reader",
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
            },
        )
        response.raise_for_status()
        root = ET.fromstring(response.content)
        entries = [node for node in root.iter() if _xml_local_name(node.tag) in {"item", "entry"}]
        ingested_at = pd.Timestamp.now(tz="UTC").isoformat()
        rows = []
        for item in entries[:max(1, int(limit))]:
            title = _feed_item_value(item, {"title"})
            if not title:
                continue
            rows.append({
                "title": title[:400],
                "description": _feed_item_value(item, {"description", "summary", "encoded", "content"})[:2400],
                "published_at": _feed_item_value(item, {"pubdate", "published", "updated", "date"}),
                "available_at": ingested_at,
                "ingested_at": ingested_at,
                "source": publisher,
                "publisher_group": publisher,
                "url": _feed_item_value(item, {"link", "guid"}),
                "image_url": _feed_item_image_url(item) or None,
            })
        frame = pd.DataFrame(rows, columns=columns)
        frame.attrs["provider_status"] = [{
            "publisher": publisher,
            "status": "connected" if rows else "empty",
            "count": len(rows),
            "error": None if rows else "RSS پاسخ داد اما خبر قابل‌خواندن نداشت.",
            "feed_url": feed_url,
        }]
        return frame
    except Exception as exc:
        frame = pd.DataFrame(columns=columns)
        frame.attrs["provider_status"] = [{
            "publisher": publisher,
            "status": "failed",
            "count": 0,
            "error": f"{type(exc).__name__}: {exc}"[:280],
            "feed_url": feed_url,
        }]
        return frame


def fetch_iran_publisher_news(limit=40, *, as_of=None) -> pd.DataFrame:
    """Read current headlines directly from IRNA, ISNA and Tasnim public RSS feeds."""
    _assert_live_news_allowed(as_of=as_of, source_name="Iran direct publisher RSS")
    limit = max(3, min(120, int(limit)))
    per_source = max(12, min(60, (limit + 2) // 3 * 2))
    frames = []
    statuses = []
    publisher_specs = list(IRAN_NEWS_PUBLISHERS.items())
    with ThreadPoolExecutor(max_workers=max(1, min(3, len(publisher_specs)))) as executor:
        publisher_frames = list(executor.map(
            lambda spec: _fetch_iran_publisher_feed(spec[0], spec[1], per_source),
            publisher_specs,
        ))
    for frame in publisher_frames:
        statuses.extend(frame.attrs.get("provider_status") or [])
        if not frame.empty:
            frames.append(frame)
    if not frames:
        result = pd.DataFrame(columns=[
            "title", "description", "published_at", "available_at",
            "source", "publisher_group", "url",
        ])
    else:
        result = pd.concat(frames, ignore_index=True, sort=False)
        result["_published"] = pd.to_datetime(result["published_at"], utc=True, errors="coerce")
        result = result.sort_values("_published", ascending=False, na_position="last", kind="stable")
        result = result.drop(columns=["_published"]).head(limit).reset_index(drop=True)
    result.attrs["configured_publishers"] = list(IRAN_NEWS_PUBLISHERS)
    result.attrs["provider_status"] = statuses
    return result


def fetch_iran_market_news(asset="gold", limit=40, *, as_of=None, extra_keywords=None):
    """Filter direct Iranian publisher RSS plus asset-scoped economic publisher searches."""
    _assert_live_news_allowed(as_of=as_of, source_name="Iran direct publisher RSS")
    base = fetch_iran_publisher_news(limit=90, as_of=as_of)
    frames = [base] if base is not None and not base.empty else []
    statuses = list(getattr(base, "attrs", {}).get("provider_status") or []) if base is not None else []
    keyword_map = {
        "gold": ["طلا", "طلای جهانی", "صندوق طلا", "عیار", "دلار", "تورم", "اونس"],
        "silver": ["نقره", "سیلور", "صندوق نقره", "فلزات", "عرضه", "تقاضا"],
        "crypto": ["بیت کوین", "اتریوم", "رمزارز", "ارز دیجیتال", "تتر", "صرافی"],
        "btc": ["بیت کوین", "BTC", "ماینینگ", "ETF"],
        "eth": ["اتریوم", "ETH", "استیکینگ", "ETF"],
        "usd": ["دلار آزاد", "نرخ دلار", "شاخص دلار", "DXY", "نرخ ارز", "بازار ارز", "USD", "US dollar", "Federal Reserve", "بانک مرکزی"],
        "all": ["طلا", "نقره", "بیت کوین", "اتریوم", "اقتصاد", "تورم", "دلار"],
    }
    key = str(asset or "all").lower()
    terms = list(extra_keywords or keyword_map.get(key, keyword_map["all"]))
    query = " OR ".join(str(item) for item in terms[:10])
    publisher_specs = list(IRAN_MARKET_PUBLISHERS.items())
    def search_iran_publisher(spec):
        publisher, domain = spec
        frame = _google_news_rss(
            f"({query}) site:{domain}", "fa", "IR",
            max(6, min(14, int(limit) // 2)), as_of=as_of, publisher=publisher
        )
        return publisher, frame
    with ThreadPoolExecutor(max_workers=max(1, min(3, len(publisher_specs)))) as executor:
        for publisher, frame in executor.map(search_iran_publisher, publisher_specs):
            statuses.extend(frame.attrs.get("provider_status") or [])
            if not frame.empty:
                frame["publisher_group"] = publisher
                frames.append(frame)
    if not frames:
        return _empty_news_frame(statuses)
    combined = deduplicate_news(pd.concat(frames, ignore_index=True, sort=False))
    mask = combined.apply(
        lambda row: is_market_economic_news(
            row.get("title", ""), row.get("description", ""), target=asset
        ),
        axis=1,
    )
    relevant = combined.loc[mask].copy()
    if relevant.empty:
        relevant = combined.iloc[0:0].copy()
    relevant = relevant.head(int(limit)).reset_index(drop=True)
    relevant.attrs["configured_publishers"] = list(IRAN_NEWS_PUBLISHERS) + list(IRAN_MARKET_PUBLISHERS)
    relevant.attrs["provider_status"] = statuses
    return relevant

def fetch_metals_macro_news(asset_keywords, limit=50, *, as_of=None, asset="all"):
    """Search only publisher domains relevant to the selected asset."""
    _assert_live_news_allowed(as_of=as_of, source_name="international market RSS")
    asset_key = str(asset or "all").lower()
    selected = {
        "gold": {"Kitco News", "Mining.com", "Reuters", "Investing.com", "World Gold Council",
                 "CNBC", "MarketWatch", "Bloomberg", "Financial Times"},
        "silver": {"Kitco News", "Mining.com", "Reuters", "Investing.com", "Silver Institute",
                   "CNBC", "MarketWatch", "Bloomberg", "Financial Times"},
        "crypto": {"CoinDesk", "Reuters", "Investing.com", "Cointelegraph", "The Block",
                   "CNBC", "MarketWatch", "Bloomberg"},
        "btc": {"CoinDesk", "Reuters", "Investing.com", "Cointelegraph", "The Block",
                "CNBC", "MarketWatch", "Bloomberg"},
        "eth": {"CoinDesk", "Reuters", "Investing.com", "Cointelegraph", "The Block",
                "CNBC", "MarketWatch", "Bloomberg"},
        "usd": {"Reuters", "Investing.com", "CNBC", "MarketWatch", "Bloomberg",
                "Financial Times", "Yahoo Finance"},
    }.get(asset_key, set(FOREIGN_NEWS_PUBLISHERS))
    publishers = {name: domain for name, domain in FOREIGN_NEWS_PUBLISHERS.items() if name in selected}
    keywords = " OR ".join(str(x) for x in (asset_keywords or ["gold", "silver", "bitcoin", "ethereum"]))
    frames = []
    statuses = []
    per_source = max(6, min(18, int(limit) // max(1, len(publishers)) + 4))
    publisher_specs = list(publishers.items())
    def search_global_publisher(spec):
        name, domain = spec
        frame = _google_news_rss(
            f"({keywords}) site:{domain}", "en", "US", per_source,
            as_of=as_of, publisher=name
        )
        return name, frame
    with ThreadPoolExecutor(max_workers=max(1, min(6, len(publisher_specs)))) as executor:
        for name, frame in executor.map(search_global_publisher, publisher_specs):
            statuses.extend(frame.attrs.get("provider_status") or [])
            if not frame.empty:
                frame["publisher_group"] = name
                frames.append(frame)
    if not frames:
        return _empty_news_frame(statuses)
    combined = deduplicate_news(pd.concat(frames, ignore_index=True, sort=False))
    market_mask = combined.apply(
        lambda row: is_market_economic_news(
            row.get("title", ""), row.get("description", ""), target=asset_key
        ),
        axis=1,
    )
    combined = combined.loc[market_mask].head(int(limit)).reset_index(drop=True)
    combined.attrs["configured_publishers"] = list(publishers)
    combined.attrs["provider_status"] = statuses
    return combined

def is_market_economic_news(title: str, description: str = "", target: str = "all") -> bool:
    """Strictly allow financial-market and asset-relevant headlines; reject sports/general news."""
    text = f"{title or ''} {description or ''}".casefold()
    if not text.strip():
        return False
    sports_terms = (
        "football", "soccer", "basketball", "tennis", "cricket", "volleyball",
        "premier league", "champions league", "world cup", "sports news",
        "matchday", "goal scored", "gold medal", "فوتبال", "فوتبالی", "ورزش",
        "بازیکن", "مربی", "مسابقه ورزشی", "لیگ برتر", "جام جهانی", "قهرمانی",
        "بسکتبال", "والیبال", "تنیس", "کشتی", "تیم ملی", "گلزنی",
    )
    if any(term in text for term in sports_terms):
        return False
    market_context = (
        "price", "prices", "market", "markets", "trading", "trade", "commodity",
        "bullion", "spot", "futures", "etf", "exchange", "currency", "forex", "dollar",
        "economy", "economic", "inflation", "cpi", "pce", "interest rate",
        "rate cut", "rate hike", "central bank", "federal reserve", "fed",
        "treasury", "yield", "bond", "tariff", "sanction", "geopolit",
        "supply", "demand", "reserve", "liquidity", "earnings", "investment",
        "rally", "surge", "plunge", "decline", "rebound", "volatility", "bullish",
        "bearish", "selloff", "sell-off", "market cap", "trading volume",
        "liquidation", "open interest", "rise", "rises", "gains", "losses",
        "قیمت", "بازار", "معاملات", "اقتصاد", "اقتصادی", "تورم", "نرخ بهره",
        "بانک مرکزی", "فدرال رزرو", "اونس", "صندوق", "عرضه", "تقاضا",
        "تحریم", "ذخایر", "نقدینگی", "ریال", "دلار", "ارز", "بورس",
        "فلزات گرانبها", "نوبیتکس", "رمزارز", "ارز دیجیتال",
        "افزایش قیمت", "کاهش قیمت", "رشد قیمت", "افت قیمت", "صعود", "نزول",
        "نوسان", "حجم معاملات", "ارزش بازار", "ورود سرمایه", "خروج سرمایه",
    )
    macro_events = (
        "inflation", "interest rate", "rate cut", "rate hike", "central bank",
        "federal reserve", "fed", "treasury", "yield", "bond", "tariff",
        "sanction", "currency", "forex", "dollar", "usd", "oil", "energy",
        "gdp", "employment", "economic growth", "liquidity", "reserve",
        "تورم", "نرخ بهره", "بانک مرکزی", "فدرال رزرو", "تحریم", "دلار",
        "ارز", "نقدینگی", "ذخایر", "نفت", "انرژی", "تولید ناخالص",
        "اشتغال", "اقتصاد", "شاخص قیمت",
    )
    assets = {
        "gold": ("gold", "bullion", "gold etf", "طلای", "طلا", "سکه", "عیار", "اونس"),
        "silver": ("silver", "نقره", "سیلور", "فلزات نقره"),
        "btc": ("bitcoin", "btc", "بیت کوین", "بیت‌کوین", "بیتکوین"),
        "eth": ("ethereum", "ether", "eth", "اتریوم"),
        "crypto": ("bitcoin", "btc", "ethereum", "eth", "crypto", "cryptocurrency",
                   "رمزارز", "ارز دیجیتال", "بیت کوین", "بیت‌کوین", "اتریوم", "تتر"),
        "usd": ("usd", "us dollar", "dollar", "dxy", "dollar index", "forex",
                "exchange rate", "دلار", "شاخص دلار", "نرخ ارز", "بازار ارز", "ارز آزاد"),
        "all": ("gold", "silver", "bitcoin", "btc", "ethereum", "eth", "crypto",
                "bullion", "طلا", "نقره", "بیت کوین", "بیت‌کوین", "اتریوم",
                "رمزارز", "ارز دیجیتال", "تتر", "عیار", "سیلور", "سکه"),
    }
    normalized_target = str(target or "all").casefold()
    if "btc" in normalized_target or "bitcoin" in normalized_target or "بیت" in normalized_target:
        key = "btc"
    elif "eth" in normalized_target or "ethereum" in normalized_target or "اتریوم" in normalized_target:
        key = "eth"
    elif "silver" in normalized_target or "نقره" in normalized_target or "سیلور" in normalized_target:
        key = "silver"
    elif "gold" in normalized_target or "عیار" in normalized_target or "طلا" in normalized_target:
        key = "gold"
    elif "usd" in normalized_target or "dollar" in normalized_target or "دلار" in normalized_target:
        key = "usd"
    elif "crypto" in normalized_target or "کریپتو" in normalized_target or "رمزارز" in normalized_target:
        key = "crypto"
    else:
        key = "all"
    asset_hit = any(term in text for term in assets[key])
    context_hit = any(term in text for term in market_context)
    macro_hit = any(term in text for term in macro_events)
    if key == "usd":
        return bool(context_hit and asset_hit)
    return bool(context_hit and (asset_hit or macro_hit))


def _economic_news_relevance(text: str, target: str = "") -> float:
    """Return 0..1 relevance; unrelated and sports headlines are excluded."""
    if not is_market_economic_news(text, "", target):
        return 0.0
    low = str(text or "").lower()
    financial = [
        "price", "prices", "market", "markets", "trading", "trade", "commodity",
        "gold", "silver", "bullion", "metal", "metals", "dollar", "usd", "dxy",
        "inflation", "cpi", "pce", "interest rate", "rate cut", "rate hike",
        "central bank", "federal reserve", "fed", "treasury", "yield", "bond",
        "tariff", "sanction", "geopolit", "war", "reserve", "demand", "supply",
        "etf", "futures", "spot", "currency", "forex", "oil", "energy",
        "قیمت", "بازار", "معاملات", "طلا", "نقره", "دلار", "ارز", "تورم",
        "شاخص", "نرخ بهره", "بانک مرکزی", "فدرال رزرو", "اونس", "سکه",
        "صندوق", "عرضه", "تقاضا", "تحریم", "ذخایر", "نقدینگی", "ریال",
    ]
    specific = {
        "gold": ["gold", "bullion", "طلای", "طلا", "سکه", "gold etf", "gold reserve"],
        "silver": ["silver", "نقره", "سیلور"],
        "btc": ["bitcoin", "btc", "بیت کوین", "بیت‌کوین"],
        "eth": ["ethereum", "eth", "اتریوم"],
        "crypto": ["bitcoin", "btc", "ethereum", "eth", "crypto", "cryptocurrency", "رمزارز", "ارز دیجیتال"],
        "usd": ["usd", "us dollar", "dollar", "dxy", "dollar index", "forex", "exchange rate",
                "دلار", "شاخص دلار", "نرخ ارز", "بازار ارز", "ارز آزاد"],
    }
    market_hits = sum(1 for term in financial if term in low)
    target_key = str(target or "").lower()
    target_hits = sum(1 for term in specific.get(target_key, []) if term in low)
    # Generic economic context is weakly relevant; an explicit target mention is stronger.
    if market_hits == 0:
        return 0.0
    if target_key in specific and target_hits == 0:
        return 0.0
    return min(1.0, 0.35 + 0.15 * min(market_hits, 3) + 0.2 * bool(target_hits))



def _news_timestamp_weight(
    row,
    reference_time,
    *,
    half_life_hours: float = 36.0,
    max_age_hours: float = 336.0,
):
    """Return a conservative time weight and explicit timestamp provenance.

    Publication time is the preferred evidence. If it is absent or malformed,
    a recorded provider-availability timestamp may be used with a 0.35 penalty;
    local ingestion time is a weaker 0.25 fallback. An article with no usable
    time is never treated as fresh. Future-dated and older-than-14-day articles
    are excluded from directional scoring.
    """
    if float(half_life_hours) <= 0:
        raise ValueError("half_life_hours must be positive")
    if float(max_age_hours) < 0:
        raise ValueError("max_age_hours cannot be negative")

    def parse(value):
        return pd.to_datetime(value, utc=True, errors="coerce")

    published_ts = parse(row.get("published_at"))
    available_ts = parse(row.get("available_at"))
    ingested_ts = parse(row.get("ingested_at"))

    # The decision-time cutoff applies to every timestamp we can verify.
    if pd.notna(available_ts) and available_ts > reference_time:
        return 0.0, "future_available_at", None
    if pd.notna(ingested_ts) and ingested_ts > reference_time:
        return 0.0, "future_ingested_at", None
    if pd.notna(published_ts) and published_ts > reference_time:
        return 0.0, "future_published_at", None

    if pd.notna(published_ts):
        event_time = published_ts
        basis = "published_at"
        provenance_penalty = 1.0
    elif pd.notna(available_ts):
        event_time = available_ts
        basis = "available_at_fallback"
        provenance_penalty = 0.35
    elif pd.notna(ingested_ts):
        event_time = ingested_ts
        basis = "ingested_at_fallback"
        provenance_penalty = 0.25
    else:
        return 0.0, "unknown_timestamp", None

    age_hours = max(0.0, (reference_time - event_time).total_seconds() / 3600.0)
    if age_hours > float(max_age_hours):
        return 0.0, "stale", age_hours

    decay = 0.5 ** (age_hours / float(half_life_hours))
    return float(decay * provenance_penalty), basis, age_hours


def news_event_score(df,target="",as_of=None):
    empty_result = {
        "score": None, "label": "بدون خبر مرتبط", "article_count": 0,
        "input_article_count": 0, "deduplicated_article_count": 0,
        "future_filtered": 0, "unknown_timestamp_filtered": 0,
        "stale_filtered": 0, "timestamp_fallback_count": 0,
        "coverage": 0.0, "event_summary": "خبر اقتصادی مرتبط پیدا نشد",
        "articles": [], "filtered_out": 0,
    }
    if df is None or df.empty:
        return empty_result

    input_article_count = int(len(df))
    df = deduplicate_news(df)
    deduplicated_article_count = int(len(df))
    now = _decay_reference_time(as_of)
    vals = []
    total = 0.0
    events = []
    relevant_rows = []
    filtered_out = 0
    future_filtered = 0
    unknown_timestamp_filtered = 0
    stale_filtered = 0
    timestamp_fallback_count = 0

    for _, row in df.iterrows():
        text = f"{row.get('title','')} {row.get('description','')}"
        relevance = _economic_news_relevance(text, target)
        if relevance <= 0:
            filtered_out += 1
            continue

        freshness_weight, freshness_basis, age_hours = _news_timestamp_weight(row, now)
        if freshness_basis.startswith("future_"):
            future_filtered += 1
            continue
        if freshness_basis == "unknown_timestamp":
            unknown_timestamp_filtered += 1
            continue
        if freshness_basis == "stale":
            stale_filtered += 1
            continue
        if freshness_basis != "published_at":
            timestamp_fallback_count += 1

        weight = SOURCE_WEIGHTS.get(str(row.get("source","")), 0.55) * relevance * freshness_weight
        if weight <= 0:
            continue
        sentiment = score_text_sentiment(text)
        event = "economic_context"
        event_score = 0
        low = text.lower()
        for name, (directions, needles) in EVENT_RULES.items():
            if any(needle.lower() in low for needle in needles):
                event = name
                event_score = directions[0] if sentiment >= 0 else directions[1]
                break

        vals.append((0.6 * sentiment + 0.4 * np.tanh(event_score / 2) * relevance) * weight)
        total += weight
        events.append(event)
        enriched = row.to_dict()
        enriched["relevance"] = round(float(relevance), 3)
        enriched["event"] = event
        enriched["freshness_basis"] = freshness_basis
        enriched["freshness_weight"] = round(float(freshness_weight), 6)
        enriched["age_hours"] = None if age_hours is None else round(float(age_hours), 3)
        relevant_rows.append(enriched)

    final = float(sum(vals) / total) if total else None
    label = "بدون خبر مرتبط" if final is None else "مثبت" if final > 0.15 else "منفی" if final < -0.15 else "خنثی"
    from collections import Counter
    summary = ", ".join(f"{key}:{value}" for key, value in Counter(events).most_common(3)) if events else "هیچ رویداد اقتصادی مرتبطی تشخیص داده نشد"
    return {
        "score": None if final is None else round(float(np.clip(final, -1, 1)), 3),
        "label": label,
        "article_count": len(relevant_rows),
        "input_article_count": input_article_count,
        "deduplicated_article_count": deduplicated_article_count,
        "future_filtered": future_filtered,
        "unknown_timestamp_filtered": unknown_timestamp_filtered,
        "stale_filtered": stale_filtered,
        "timestamp_fallback_count": timestamp_fallback_count,
        "coverage": min(1.0, len(relevant_rows) / 12),
        "event_summary": summary,
        "articles": relevant_rows[:100],
        "filtered_out": filtered_out,
        "relevance_method": "economic context + explicit target mention; unrelated headlines excluded",
        "freshness_policy": "published_at preferred; provider/ingestion time fallback is penalized; unknown, future and >14-day news excluded",
    }


def apply_news_filter(signal: int, sentiment_score: float, bearish_threshold: float = -0.3) -> int:
    """
    فیلتر ساده: اگر احساسات بازار به‌شدت نزولی است، سیگنال خرید را نادیده بگیر
    (حتی اگر تکنیکال بگوید بخر). این یک قانون احتیاطی است، نه علم دقیق -
    اخبار می‌تواند به همان اندازه که هشدار می‌دهد، دیر هم برسد.
    """
    if signal == 1 and sentiment_score < bearish_threshold:
        return 0  # سیگنال خرید را به دلیل جو منفی اخبار لغو کن
    return signal
