# V7 Real Data + Walk-Forward Runbook

این فایل مسیر اجرای واقعی را از دانلود داده تا اعتبارسنجی مشخص می‌کند.

## 1) نصب

```bash
pip install -r requirements.txt
```

برای TSE باید `pytse-client` نصب و در محیطی اجرا شود که provider آن در دسترس باشد.

## 2) دریافت کل universe

```bash
python acquire_core_history.py --start 2023-01-01 --end 2026-08-17 --resolution 60
```

این دستور پنج بازار نوبیتکس را با کندل ساعتی و طلا/نقره/DXY را روزانه می‌گیرد و سپس تاریخچه `عیار` و `سیلور` را از TSE provider می‌گیرد.

برای تست سریع:

```bash
python acquire_core_history.py --start 2026-01-01 --end 2026-08-17 --skip-tse
```

## 3) قرارداد داده

برای هر فایل:
- `date` در UTC ذخیره می‌شود؛
- قیمت‌ها و volume عددی و مثبت‌اند؛
- duplicate timestamp حذف می‌شود؛
- OHLC نامعتبر حذف و شمارش می‌شود؛
- gapها گزارش می‌شوند؛
- SHA-256 در manifest ثبت می‌شود.

## 4) نکته مهم درباره خبر

RSS فعلی پروژه برای **دریافت زنده/forward collection** مناسب است، اما RSS عمومی آرشیو تاریخی کامل و point-in-time تضمین‌شده ارائه نمی‌کند. برای بک‌تست چندساله نباید خبرهای امروز را به گذشته نسبت داد. اگر NewsAPI یا provider آرشیوی با `published_at` و `available_at` دارید، آن را به PIT store وارد کنید.

## 5) اجرای Walk-Forward

`probability_scorer.py` شامل walk-forward validation و purge است. بعد از acquisition، dataframe هر asset باید با timestampهای واقعی وارد همان pipeline شود. از `historical_replay.py` برای replay تصمیمات استفاده کنید و نتیجه را فقط با اطلاعات موجود تا timestamp تصمیم بسنجید.

### قانون طلایی
هیچ feature، خبر، NAV، macro release یا price آینده نباید هنگام تصمیم قابل مشاهده باشد.

## 6) چیزی که نباید با این داده انجام شود

- tuning روی final test؛
- انتخاب مدل بر اساس کل بازه و سپس گزارش همان بازه به‌عنوان OOS؛
- استفاده از close کندل تصمیم برای اجرای همان لحظه؛
- استفاده از خبر با `published_at > decision_time`؛
- حذف gapها بدون ثبت علت؛
- ادعای سوددهی صرفاً از روی accuracy.
