# NOVA Dead-Code / Duplication Audit — GUI Patch 1

## نتیجه محافظه‌کارانه
در این patch هیچ ماژول، تابع، کلاس، runner، تست، فایل runtime یا مسیر CLI موجود حذف نشده است.

دلیل: پروژه از importهای پویا، entry pointهای CLI، plugin/providerها، مسیرهای تحقیق و خواندن config استفاده می‌کند. جست‌وجوی ساده برای نام یک تابع نمی‌تواند ثابت کند که آن قابلیت dead code است. حذف بی‌مدرک برخلاف اولویت اصلی مالک پروژه (حفظ همه قابلیت‌ها) خواهد بود.

## موارد تأییدشده
- لایه جدید `nova_services.py` منطق مالی جدیدی پیاده‌سازی نمی‌کند؛ فقط توابع core را فراخوانی و خروجی را برای UI serialize می‌کند.
- `nova_app.py` شامل UI است و تصمیم/استراتژی/ریسک را خودش محاسبه نمی‌کند.
- `nova_launcher.py` فقط lifecycle فرایند داشبورد را مدیریت می‌کند.
- تعدادی entry point قدیمی ممکن است در GUI مستقیماً استفاده نشوند، اما برای سازگاری CLI/research حفظ شده‌اند.

## موارد نیازمند بررسی تکمیلی
| مورد | وضعیت | دلیل عدم حذف |
|---|---|---|
| Runnerهای قدیمی `run_*.py` | potentially unused by GUI | ابزارهای CLI/research مستقل‌اند |
| ماژول‌های replay/PIT | intentionally core/research | مسیرهای historical و audit |
| provider adapterهای مختلف | dynamically selected | انتخاب بر اساس config/market |
| helperهای آزمایشگاهی | test/research references | ممکن است از تست‌ها و audit استفاده شوند |

## سیاست ادامه
برای حذف کد نیاز به شواهد call/import/config/test و regression coverage است. این patch پاکسازی انبوه انجام نداده و بنابراین قابلیت‌های قبلی را به خطر نینداخته است. این گزارش ادعای اثبات بی‌استفاده بودن تمام ماژول‌ها را نمی‌کند.
