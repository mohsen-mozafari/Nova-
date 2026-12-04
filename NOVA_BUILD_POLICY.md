# سیاست قطعی ساخت APK در NOVA

این قاعده به درخواست صریح صاحب پروژه در ۴ دسامبر ۲۰۲۶ ثبت شده و برای تمام توسعه‌دهندگان، عامل‌های کدنویسی و Workflowهای مخزن لازم‌الاجراست.

## ممنوعیت Debug

- **هرگز APK از نوع Debug نسازید، امضا نکنید، بسته‌بندی نکنید، آپلود نکنید و به‌عنوان Artifact تولید نکنید.**
- اجرای Gradle taskهای `:app:assembleDebug`، `:app:packageDebug` و هر وظیفهٔ معادل Debug ممنوع است.
- ایجاد Job با نام یا هدف Debug build و تولید Artifact با نام‌هایی مانند `*-debug.apk` ممنوع است.
- این ممنوعیت فقط مخصوص CI نیست؛ در دستورهای محلی، اسکریپت‌ها، agentها و هر گردش‌کار دیگر هم رعایت شود.

## تنها خروجی مجاز Android

- تست‌های Python، بررسی‌های ایستا، compile و smoke test برای اعتبارسنجی اجرا شوند.
- در صورت نیاز به APK، فقط نسخهٔ نهایی **Release امضاشده با کلید دائمی NOVA** ساخته شود: `:app:assembleRelease`.
- پیش از آپلود Release، package name، version code، version name و تطابق گواهی امضا با keystore دائمی بررسی شود.
- فقط Artifact نسخهٔ Release امضاشده منتشر شود.

## الزام نگهداری CI

- Workflow اصلی Pull Request فقط Python quality/regression و APK نهایی Release امضاشده را اجرا کند.
- برای هر PR، با شروع اجرای تازه، اجرای قدیمی همان PR لغو شود تا بیلدهای تکراری ادامه پیدا نکنند.
- هیچ Workflow جدیدی نباید مسیر Debug build را دوباره اضافه کند. تست `test_ci_uses_release_only_and_never_assembles_debug_apks` این سیاست را محافظت می‌کند.
