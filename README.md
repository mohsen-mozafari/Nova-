# NOVA V15.18.0 — Predictive Research Engine + Reliable Android Analysis

## سیاست قطعی ساخت APK: فقط Release، هرگز Debug

به درخواست صریح صاحب پروژه، در هیچ شرایطی APK دیباگ نسازید. اجرای `:app:assembleDebug`، ایجاد Job ساخت Debug و آپلود Artifact دیباگ ممنوع است. CI فقط تست‌ها و اعتبارسنجی‌ها را اجرا می‌کند و در صورت ساخت APK، تنها نسخهٔ Release امضاشده با کلید دائمی NOVA را تولید و بررسی می‌کند. اجرای قدیمی همان PR با شروع اجرای جدید لغو می‌شود. جزئیات در `NOVA_BUILD_POLICY.md` ثبت شده است.

## اجرای گرافیکی در Windows 11 (GUI Patch 1)

NOVA علاوه بر ابزارهای CLI، دارای داشبورد محلی و لانچر دسکتاپ است. برای نصب اولیه، `NOVA_SETUP.bat` را فقط یک بار اجرا کنید. سپس میانبر `NOVA Desktop` یا فایل `NOVA_START.bat` را باز کنید. در لانچر روی «شروع NOVA» کلیک کنید تا داشبورد در مرورگر باز شود. اجرای روزمره نیازی به تایپ دستور در CMD ندارد.

راهنمای کامل نصب، تنظیم فایل `.env`، اجرای داشبورد، توقف سرویس و عیب‌یابی در `NOVA_RUNBOOK.md` قرار دارد. رابط گرافیکی با Streamlit اجرا می‌شود و وابستگی‌های آن در `requirements-gui.txt` آمده‌اند.

**ایمنی:** این patch فقط رابط کاربری و راه‌اندازی را اضافه می‌کند. NOVA همچنان research/shadow/paper-only است و مسیر ثبت سفارش واقعی ندارد. داده مصنوعی صرفاً برای smoke/demo است و نباید به‌عنوان اطلاعات بازار یا مبنای تصمیم مالی استفاده شود.

## اجرای نسخه اندروید 15.15.7 (On-device APK)

برای نسخه‌ای که هستهٔ Python را داخل خود APK و روی گوشی اجرا می‌کند، پوشهٔ `android/` و گردش‌کار `.github/workflows/bootstrap-android.yml` را ببین. این نسخه به سرور NOVA نیاز ندارد؛ قیمت و خبر عمومی، پژوهش Firecrawl و سرویس‌های دوم هوش مصنوعی در صورت فعال‌شدن، مستقیماً از APIهای بیرونی و از اینترنت گوشی دریافت می‌شوند. گزارش تبدیل در `NOVA_ANDROID_PORT_REPORT.md` است.

## آخرین اصلاحات 15.15.7
- وضعیت Debug/Release در صفحهٔ آپدیت از نوع نصب و نسخهٔ واقعی برنامه خوانده می‌شود؛ برچسب Debug دیگر به‌صورت ثابت روی Release نمایش داده نمی‌شود.
- مدل پیش‌فرض fallback برای Cloudflare Workers AI به مدل فعال Llama 3.3 70B منتقل شد؛ شناسهٔ قبلی Llama 3.1 بازنشسته شده بود. مدل انتخابی کاربر همچنان از `CLOUDFLARE_MODEL` قابل override است.
- updater آخرین Release پایدار GitHub را می‌خواند، نسخهٔ نصب‌شده را با آن مقایسه می‌کند و فقط APK نسخهٔ جدیدتر را پیشنهاد می‌دهد.
- مشاهده‌های معتبر هر دارایی حتی وقتی گیت مشترک معامله متوقف است، به‌صورت NO_ACTION در دفتر یادگیری ثبت می‌شوند؛ گیت BUY/SELL تغییر نکرده است.
- تحلیل‌های آرشیوی فقط وقتی قابل بازیابی‌اند که عوامل خام، قیمت، زمان، کیفیت و پوشش کامل چهار دارایی موجود باشد؛ آرشیو قدیمی فاقد عوامل خام عمداً از آموزش کنار گذاشته می‌شود.
- مشاهده‌های تکراری همان ورودی بازار deduplicate می‌شوند؛ نتیجهٔ بازار فقط پس از سررسید واقعی و دریافت داده ثبت می‌شود.
- صفحهٔ یادگیری تعداد کل مشاهده‌ها، نتایج resolveشده، موارد در انتظار و بازیابی آرشیو را جداگانه نشان می‌دهد.
- آزمون زندهٔ چهار دارایی، علت WAIT، تعداد عوامل هم‌جهت و قدرت پشتیبانی هر نماد را در ماتریس تصمیم ثبت می‌کند؛ آستانه‌ها برای تولید سیگنال پایین آورده نشده‌اند.

## هدف
V13 پروژه را از یک pipeline ترکیبی به یک معماری تفکیک‌شده‌ی research → deployment → live inference تبدیل می‌کند.

### مرزهای اجباری
- Live / paper inference هرگز مدل را fit یا promote نمی‌کند.
- Training فقط از `model_service.train_all_horizons` انجام می‌شود.
- Historical mode تمام external AI/search و داده‌ی بدون timestamp را مسدود می‌کند.
- `سیلور` دیگر با provider بورس تهران جعل نمی‌شود و provider تخصصی بورس کالا نیاز دارد.
- USDT/IRR صریحاً proxy است و در هیچ جای کد به‌عنوان USD/IRR واقعی معرفی نمی‌شود.
- Gemini یک challenger است، نه source of truth؛ quota، rate-limit و fallback policy دارد.

### مسیرها
`Raw/PIT Data → Feature Store → Research Training → Candidate → Development OOS Gates → Champion → Read-only Inference → Risk/Execution → Journal → Learning/Challenger`

### اجرای تست
```bash
pytest -q
```
اجرای کامل باید بدون وابستگی به ترتیب تست‌ها موفق باشد.

### آموزش صریح مدل
```python
from model_service import train_all_horizons
run = train_all_horizons("BTC/Nobitex", df, cost_bps=35, promote=True)
```

### inference فقط از champion
```python
from model_service import infer_all_horizons
out = infer_all_horizons("BTC/Nobitex", live_df)
```

### نکته تولید
Free tier در Gemini به معنی رایگان/نامحدود بودن production نیست. برای اجرای اقتصادی باید quota و billing را جداگانه مدیریت کرد.

**این پروژه تضمین سود نمی‌دهد. موفقیت باید روی داده‌ی کاملاً unseen، بعد از cost/slippage و shadow-live سنجیده شود.**


### V15.4.0 hardening — Claude review reconciliation
- Calibrated probability guard rejects near-constant Platt scaling and large AUC regressions; it falls back to the fitted base model instead of exposing a misleading calibrated=True state.
- Live PSI drift uses a persisted training reference, a minimum 200-sample recent window, and adaptive bins. Unknown drift is non-fatal in research/paper but fail-closed for any future production mode.
- Champion promotion and horizon participation use development-only AUC and Brier Skill Score instead of fixed-threshold accuracy as the primary gate.
- The Iranian `سیلور` instrument now has a verified local TSETMC fallback through the same TSE/pytse-client stack used for Iranian listed funds; global `SI=F` remains a reference market, never a substitute for the local fund.
- Iranian news queries use the real `site:` search operator and add source-targeted metals coverage from Kitco, Mining.com, Silver Institute, Reuters, and Iranian sources.
- A versioned 1405 Iranian holiday provider is enabled by default, with an environment override for additional calendars.
- Gemini 3.x request construction no longer sends the removed legacy `temperature` parameter; Gemini remains an external challenger and historical replay cannot call live AI/search.
- The cross-market BTC/ETH premium features were already wired into the probability pipeline in V15.3; they were verified rather than duplicated.

### V15.3.0 hardening
- Historical Nobitex acquisition checkpoints are crash-safe: a checkpoint advances only after a durable, hash-verified chunk is persisted; legacy cursor-only checkpoints are ignored rather than trusted.
- Research manifests fail closed on failed/incomplete datasets, coverage/gaps, missing artifacts, or SHA-256 mismatches.
- PIT event queries exclude future factual events and only allow future scheduled events when explicitly typed as scheduled; event timestamps accept both naive and timezone-aware inputs.
- SELL is never treated as a synthetic short in spot/ETF learning. Realized spot exits require an existing long position; short counterfactuals remain explicitly labeled as counterfactuals.
- Horizon weighting and champion promotion use development walk-forward metrics only; the locked final test is report-only.
- Sharpe/PSR diagnostics support frequency-aware annualization and the old DSR label is now an explicit approximate DSR diagnostic.
- A hash-addressed research experiment ledger records dataset/code/config/candidate provenance for explicit training runs.



## Android 15.10.1 hotfix
- Fixed Android's missing scikit-learn runtime imports by routing supported persisted estimator module paths to the bundled NumPy-only compatibility classes; no desktop scikit-learn wheel is required in the APK.
- News now reads general headlines from direct public IRNA, ISNA and Tasnim RSS feeds, with each publisher's connection status and article count visible.
- The market-analysis news factor retains Persian topic relevance filtering; the News tab is no longer restricted to market-keyword hits.

## Android 15.10.0
- Reworked the Android UI for readable dark-mode contrast, compact glyphs, and simpler navigation; analysis output now appears below the run action on Home and Analysis.
- Added on-demand public quote diagnostics for Nobitex and TSETMC with per-market values and provider errors; neither exchange requires a user API key.
- News output now tracks and balances three Iranian publishers (IRNA, ISNA, Tasnim) and three international publishers (CoinDesk, Mining.com, Kitco News), showing missing sources and errors.
- Local deterministic analysis is independent of optional AI and Firecrawl keys; provider failures are preserved, BTC/ETH fetching is isolated, and 180-day Nobitex history uses fewer bounded requests.
- Dashboard redesigned around four instruments: عیار، سیلور، BTC and ETH.
- Added public keyless publisher-scoped news coverage from three Iranian and three international sources.
- Added AI failover: Gemini → xAI/Grok → Cloudflare Workers AI → OpenRouter.
- Added Firecrawl web search and page extraction (requires the user's Firecrawl key).
- Replaced raw JSON output panels with Persian-labelled readable summaries.
- Public Nobitex and TSETMC market data does not require private API credentials.
- Stable signed releases use the protected GitHub Secrets documented in `android/README.md`.


### Android 15.7.0
- Rebuilt the native UI as a dark Material 3 dashboard with bottom navigation and a section menu.
- Uses real provider data by default while retaining read-only / paper-only execution.
- Connects RSS news, Nobitex order-book checks and optional Firecrawl web research to the four-asset analysis path.
- Keeps incomplete watchlists and unavailable required evidence fail-closed instead of presenting a complete signal.
- Adds a NOVA launcher icon, the `Developed by mozafari` settings credit, and APK signing/package checks in CI.


### Android 15.9.0
- Adds a visible Tools hub for every app section and comprehensive per-asset research reports.
- Shows horizon-model diagnostics, factor contribution shares, AI second opinion, event risk and market-source freshness.
- Adds EMA trend structure, relative-volume confirmation and volatility-regime diagnostics to the deterministic engine.
- Extreme volatility and incomplete mandatory evidence fail closed to no action.
- Expands automated checks for engine factors, duplicate timestamps and volatility safety gates.
