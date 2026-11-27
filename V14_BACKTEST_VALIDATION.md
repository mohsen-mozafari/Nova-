# NOVA V14 — Real Market Backtest & Validation Framework

## هدف

این چارچوب برای سنجش ادعای edge روی داده‌ی واقعی تاریخی ساخته شده است؛ نه برای تولید یک عدد قشنگ از بک‌تست. هیچ split تصادفی استفاده نمی‌شود و final test بعد از ایجاد lock باید خارج از فرآیند انتخاب مدل/استراتژی باقی بماند.

## داده

داده باید قبل از پژوهش توسط `historical_data_engine.py` یا acquisition provider معتبر NOVA گرفته و با manifest/hash ذخیره شود. این چارچوب داده را جعل یا تکمیل نمی‌کند.

Nobitex برای داده‌های بازار عمومی API و WebSocket دارد و acquisition تاریخی NOVA از مسیر UDF تاریخی استفاده می‌کند. قرارداد provider باید در manifest ثبت شود. 

برای منابعی مثل Yahoo/yfinance، محدودیت‌های استفاده از داده‌ی Yahoo باید رعایت شود؛ yfinance خودش آن را ابزار عمومی پژوهشی می‌داند و شرایط استفاده Yahoo را ارجاع می‌دهد.

## هندسه‌ی اعتبارسنجی

برای هر fold:

```text
TRAIN
  │
  ├── purge = horizon
  │
VALIDATION
  │
  ├── embargo
  │
TEST (OOS)
```

و تمام این folds قبل از:

```text
FINAL LOCKED TEST
```

قرار دارند.

## چرا purge؟

اگر label نمونه‌ی `t` به `t+horizon` نگاه کند، آخرین `horizon` نمونه‌ی train نباید وارد آزمون بعدی شوند؛ در غیر این صورت بخشی از outcome test وارد labelهای train می‌شود.

## چرا embargo؟

برای جلوگیری از تماس زمانی بین validation/test و اجتناب از اثرات overlap در pipelineهایی که horizon یا feature window طولانی دارند.

## Warm-up بدون نشت

برای indicatorها از history قبل از مرز OOS به‌عنوان context استفاده می‌شود، اما `entries_allowed=False` است تا هیچ معامله‌ای قبل از شروع OOS باز نشود و position از دوره‌ی قبل وارد test نشود.

## Baselines

حداقل این baselineها با همان foldها مقایسه می‌شوند:

- always long
- always flat
- momentum(3)
- MA(10/30)

برای هرکدام هزینه‌ی معامله کسر می‌شود و metric فقط روی OOS window گزارش می‌شود.

## متریک‌های اصلی

### آماری

- sample count
- win rate
- mean/median return
- bootstrap CI
- fold dispersion
- calibration diagnostics در pipeline مدل

### اقتصادی

- net profit after costs
- profit factor
- max drawdown
- average win/loss
- realized vs censored end-of-data trades
- fees

## Final Test Lock

اجرای معمول پژوهش:

```bash
python run_market_research.py \
  --data data/historical/<dataset>.csv \
  --symbol BTCUSDT \
  --strategy trend_follow_rsi \
  --horizon 24 \
  --folds 5 \
  --min-train 500 \
  --validation 250 \
  --final-test 500 \
  --cost-bps 20 \
  --report reports/BTCUSDT_dev.json \
  --lock reports/BTCUSDT_final.lock.json
```

بعد از اتمام انتخاب و freeze کردن methodology:

```bash
python run_market_research.py \
  --data data/historical/<dataset>.csv \
  --symbol BTCUSDT \
  --strategy trend_follow_rsi \
  --horizon 24 \
  --folds 5 \
  --min-train 500 \
  --validation 250 \
  --final-test 500 \
  --cost-bps 20 \
  --report reports/BTCUSDT_final_test.json \
  --lock reports/BTCUSDT_final.lock.json \
  --score-final
```

اگر lock قبلاً scored شده باشد، سیستم آن را دوباره score نمی‌کند. برای آزمایش جدید باید lock جدید با dataset/config/strategy جدید ساخته شود.

## معیار مهمی که این چارچوب عمداً اثبات نمی‌کند

عبور از این گیت به معنی «سودآوری آینده تضمین شده» نیست. اثبات edge نیازمند پایداری در دوره‌های زمانی جدید، رژیم‌های جدید، هزینه‌های اجرای واقعی، داده‌ی out-of-distribution و در نهایت shadow/paper trading است.
