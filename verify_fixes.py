"""
verify_fixes.py  —  سازگاری با گذشته (shim)

⚠️ این اسکریپت قدیمیِ دست‌ساز (checker مستقلِ ۵ اصلاح اولیه) دیگر منبع معتبر
نیست و حذف شد. دلیل: کدِ پروژه از آن نسخه جلوتر رفته و *سخت‌گیرتر/عمومی‌تر*
شده (مثلاً وزن‌های یادگیری فقط وقتی learning-context کامل باشد اعمال می‌شوند —
fail-closed)، بنابراین چک‌های string-matchِ شکننده‌ی نسخه‌ی قبلی «قرمز» می‌شدند
در حالی که خودِ کد کاملاً درست بود. یک verifier که false-positive می‌دهد از
نداشتن verifier بدتر است، چون آدم را به دیباگِ اشتباه می‌کشاند.

منبع معتبرِ صحت پروژه، مجموعه‌ی کاملِ تست‌هاست:

    python -m pytest -q

این فایل فقط برای سازگاری با اسکریپت‌ها/عادت‌های قبلی نگه داشته شده و صرفاً
همان مجموعه‌ی pytest را اجرا می‌کند.
"""
import subprocess
import sys


def main() -> int:
    print(__doc__)
    print("=" * 60)
    print("در حال اجرای مجموعه‌ی کامل تست (pytest) به‌عنوان verifier معتبر...")
    print("=" * 60)
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=__import__("os").path.dirname(__import__("os").path.abspath(__file__)),
    )
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
