"""
telegram_notifier.py

راه‌حل «دسترسی بدون لپ‌تاپ» بدون اینکه قدرت پروژه کم بشه: خودِ اسکریپت پایتون
(با تمام قدرتش) رو یه سیستم همیشه‌روشن (مثلاً یه VPS ارزون یا مینی‌کامپیوتر
خونه) با cron اجرا می‌کنی، و نتیجه نهایی رو به‌جای فقط چاپ تو ترمینال، به ربات
تلگرام خودت هم می‌فرسته. این یعنی محاسبات سنگین (بک‌تست، تحلیل چندعاملی، تماس
با Gemini) همون‌جا با قدرت کامل اجرا می‌شه؛ تو فقط نتیجه نهایی رو تو گوشیت
می‌بینی - نه یه وب اپ سبک‌شده، نه اپ جدید، فقط یه پیام.

راه‌اندازی (۵ دقیقه، رایگان):
    ۱. تو تلگرام به @BotFather پیام بده، /newbot بزن، اسم انتخاب کن -> یه توکن می‌ده
    ۲. به ربات تازه‌ساخته‌ت پیام بده (هر چیزی، مثلاً /start) تا chat_id بگیری:
       برو به این آدرس تو مرورگر (به‌جای TOKEN توکن خودت رو بذار):
       https://api.telegram.org/botTOKEN/getUpdates
       تو جواب JSON دنبال "chat":{"id": ... بگرد
    ۳. export TELEGRAM_BOT_TOKEN="توکن-خودت"
       export TELEGRAM_CHAT_ID="chat-id-خودت"

استفاده:
    python3 watchlist_analysis.py --use-ai --notify-telegram
"""

import os
import requests

from http_utils import post_with_retry

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"


def send_telegram_message(text: str, parse_mode: str = None):
    """
    ⚠️ اصلاح (بررسی خارجی دور سوم #12 - «API retry روی Telegram اعمال
    نشده»): قبلاً مستقیم `requests.post(...)` بدون retry بود - یعنی اگه API
    تلگرام لحظه‌ای 429 (rate limit - که برای پیام‌های پرتکرار paper trading
    کاملاً محتمل است)، 500 یا timeout می‌داد، کل نوتیفیکیشن بدون هیچ تلاش
    دومی از دست می‌رفت. الان مثل بقیه‌ی فراخوانی‌های شبکه‌ای پروژه
    (نوبیتکس/RSS/NewsAPI) از `http_utils.post_with_retry` استفاده می‌کند.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise EnvironmentError(
            "TELEGRAM_BOT_TOKEN یا TELEGRAM_CHAT_ID تنظیم نشده. راهنمای بالای همین "
            "فایل (telegram_notifier.py) رو بخون، ۵ دقیقه بیشتر طول نمی‌کشه."
        )

    url = TELEGRAM_API.format(token=token)
    # تلگرام محدودیت طول پیام داره (۴۰۹۶ کاراکتر)؛ اگه طولانی‌تر بود تکه‌تکه می‌فرستیم
    max_len = 3900
    chunks = [text[i:i + max_len] for i in range(0, len(text), max_len)] or [""]

    for chunk in chunks:
        payload = {"chat_id": chat_id, "text": chunk}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        resp = post_with_retry(url, json=payload, timeout=15)
        resp.raise_for_status()


_AGREEMENT_TXT = {
    "agree": "✅ هر دو منبع هم‌جهت بودن",
    "partial": "🟡 یکی از دو منبع خنثی/HOLD بود (تأیید دوطرفه‌ی کامل نیست)",
    "disagree": "⚠️ دو منبع ضد هم بودن",
}


def format_decision_for_telegram(decision) -> str:
    # decision.agreement از نسخه قبل به "agree"/"partial"/"disagree" تغییر کرده
    # (قبلاً bool بود و partial رو هم اشتباهاً «موافق» حساب می‌کرد)
    agreement_txt = _AGREEMENT_TXT.get(decision.agreement, str(decision.agreement))
    return (
        f"📊 {decision.symbol}\n"
        f"تصمیم نهایی: {decision.label}\n"
        f"قدرت سیگنال (نه احتمال آماری): {decision.confidence_pct}%\n"
        f"افق زمانی: {getattr(decision, 'time_horizon', 'نامشخص')}\n"
        f"{agreement_txt}\n\n"
        f"دلیل: {decision.reasoning}\n"
        f"{'─'*30}"
    )


def send_watchlist_summary(decisions: list):
    """decisions: لیستی از FinalDecision (خروجی decision_engine.make_final_decision)"""
    header = "🤖 گزارش تحلیل امروز واچ‌لیست\n" + "=" * 30 + "\n\n"
    body = "\n\n".join(format_decision_for_telegram(d) for d in decisions)
    footer = "\n\n⚠️ یادآوری: این پیشنهاده، نه دستور قطعی. تصمیم نهایی با خودته."
    send_telegram_message(header + body + footer)
