"""
http_utils.py

⚠️ اصلاح (ایراد بررسی خارجی #11): قبلاً همه‌ی فراخوانی‌های شبکه‌ای پروژه
(نوبیتکس، RSS، NewsAPI) مستقیم `requests.get(...)` می‌زدند و با یک بار خطا
(429 Too Many Requests، 500/502/503، timeout، connection reset) کل عملیات
شکست می‌خورد. برای اجرای طولانی‌مدت (پیپر تریدینگ که هر چند ثانیه/دقیقه poll
می‌شود)، این یعنی یک خطای موقت شبکه می‌تواند باعث از دست رفتن یک poll کامل شود.

این ماژول یک wrapper نازک روی `requests.get`/`requests.post` است که:
- روی کدهای HTTP قابل‌تلاش‌مجدد (429, 500, 502, 503, 504) و خطاهای شبکه‌ای
  (Timeout, ConnectionError) خودکار retry می‌کند.
- exponential backoff + jitter دارد (برای جلوگیری از thundering herd وقتی
  چند نماد هم‌زمان poll می‌شوند).
- هدر Retry-After (که برخی سرورها روی 429 برمی‌گردانند) را رعایت می‌کند.
- بعد از اتمام تلاش‌ها، خطای اصلی را raise می‌کند (رفتار قبلی برای caller حفظ می‌شود).

⚠️ اصلاح (بررسی خارجی دور سوم #12/#13 - «API retry روی Telegram اعمال نشده» و
«http_utils فقط GET است»): قبلاً این ماژول فقط `get_with_retry` داشت.
telegram_notifier.py مستقیم `requests.post(...)` می‌زد (بدون retry) - یعنی
اگه API تلگرام لحظه‌ای 429/500/timeout می‌داد (که برای یک ربات تلگرام با پیام
زیاد کاملاً محتمل است)، نوتیفیکیشن به‌سادگی از دست می‌رفت. الان `post_with_retry`
هم اضافه شده - هر دو از همون منطق retry/backoff مشترک (`_request_with_retry`)
استفاده می‌کنند، پس این wrapper دیگر واقعاً فقط GET نیست.

این عمداً یک کتابخانه سنگین (مثل urllib3 Retry/HTTPAdapter پیکربندی پیچیده)
نیست - چون شبکه در bash_tool این محیط غیرفعال است و نمی‌شود روی سیستم واقعی
تست کرد؛ منطق را عمداً ساده و قابل خواندن نگه داشتیم تا قابل تست واحد
(با mock) هم باشد.
"""

import random
import time

import requests

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _request_with_retry(method: str, url: str, max_retries: int, base_delay: float,
                         max_delay: float, timeout: float, sleep_fn, **kwargs) -> requests.Response:
    """
    هسته‌ی مشترک retry/backoff برای GET و POST (نگاه کن به get_with_retry و
    post_with_retry پایین‌تر). `getattr(requests, method)` عمداً *داخل* تابع
    و در لحظه‌ی هر تلاش صدا زده می‌شود (نه یک‌بار در ابتدای ماژول) - چون
    تست‌های واحد این پروژه (test_review_fixes.py) دقیقاً با جایگزین کردن
    `http_utils.requests.get`/`.post` با یک تابع fake کار می‌کنند؛ اگه اینجا
    رفرنس تابع را زودتر (مثلاً به‌عنوان default parameter) می‌گرفتیم، آن
    monkeypatch دیده نمی‌شد.
    """
    last_exc = None
    request_fn = getattr(requests, method)
    for attempt in range(max_retries + 1):
        try:
            resp = request_fn(url, timeout=timeout, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            last_exc = e
            if attempt == max_retries:
                raise
            _sleep_backoff(attempt, base_delay, max_delay, sleep_fn)
            continue

        if getattr(resp, "status_code", 200) not in RETRYABLE_STATUS_CODES:
            return resp  # موفق یا خطای غیرقابل‌تلاش‌مجدد - همون‌جا برگردون (raise_for_status با caller است)

        last_exc = requests.exceptions.HTTPError(
            f"HTTP {resp.status_code} از {url} (تلاش {attempt + 1}/{max_retries + 1})", response=resp
        )
        if attempt == max_retries:
            resp.raise_for_status()
            return resp  # فقط اگه raise_for_status چیزی raise نکنه (نباید برسه اینجا)

        retry_after = resp.headers.get("Retry-After")
        if retry_after is not None:
            try:
                delay = float(retry_after)
            except ValueError:
                delay = _backoff_delay(attempt, base_delay, max_delay)
        else:
            delay = _backoff_delay(attempt, base_delay, max_delay)
        sleep_fn(delay)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"{method}_with_retry: حالت غیرمنتظره (نه پاسخ، نه خطا)")  # نباید هیچ‌وقت برسه اینجا


def get_with_retry(url: str, max_retries: int = 3, base_delay: float = 0.5,
                    max_delay: float = 8.0, timeout: float = 15, sleep_fn=time.sleep,
                    **kwargs) -> requests.Response:
    """
    جایگزین امن‌تر `requests.get(url, **kwargs)` برای اجرای طولانی‌مدت/paper trading.

    max_retries: تعداد تلاش مجدد بعد از تلاش اول (پس جمعاً حداکثر max_retries+1 درخواست)
    base_delay/max_delay: پایه و سقف exponential backoff (ثانیه) - فرمول:
        min(max_delay, base_delay * 2**attempt) + jitter تصادفی
    sleep_fn: قابل override برای تست (بدون واقعاً خوابیدن در unit test)

    خطاهای غیرقابل‌تلاش‌مجدد (مثل 404 یا 401) بلافاصله raise می‌شوند - retry
    فقط برای مشکلات موقت/گذرا معنا دارد.
    """
    return _request_with_retry("get", url, max_retries, base_delay, max_delay, timeout, sleep_fn, **kwargs)


def post_with_retry(url: str, max_retries: int = 3, base_delay: float = 0.5,
                     max_delay: float = 8.0, timeout: float = 15, sleep_fn=time.sleep,
                     **kwargs) -> requests.Response:
    """
    معادل get_with_retry برای POST - نگاه کن به docstring بالای فایل (اصلاح
    #12/#13). استفاده‌ی اصلی: telegram_notifier.send_telegram_message، ولی
    هر جای دیگری از پروژه که به POST با retry نیاز داشته باشد هم می‌تواند
    از این استفاده کند.

    ⚠️ نکته‌ی مهم درباره‌ی idempotency: retry کردن POST فقط برای endpointهایی
    امن است که side effect تکراری در آنها بی‌ضرر یا قابل‌قبول باشد (مثل ارسال
    پیام تلگرام - در بدترین حالت یک پیام تکراری می‌رود، نه یک تراکنش مالی
    تکراری). این تابع را برای POSTهایی که واقعاً pay/place-order هستند
    استفاده نکن مگر این‌که سمت سرور idempotency key پشتیبانی کند - هرچند این
    پروژه اصلاً هیچ مسیر معامله‌ی زنده/پرداخت واقعی ندارد (نگاه کن به bot.py).
    """
    return _request_with_retry("post", url, max_retries, base_delay, max_delay, timeout, sleep_fn, **kwargs)


def _backoff_delay(attempt: int, base_delay: float, max_delay: float) -> float:
    delay = min(max_delay, base_delay * (2 ** attempt))
    jitter = random.uniform(0, delay * 0.25)
    return delay + jitter


def _sleep_backoff(attempt: int, base_delay: float, max_delay: float, sleep_fn):
    sleep_fn(_backoff_delay(attempt, base_delay, max_delay))
