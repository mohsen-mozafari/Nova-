# NOVA Feature Preservation Matrix — GUI Patch 1

این جدول مسیرهای اصلی موجود را با رابط جدید ردیابی می‌کند. patch فعلی منطق مالی موجود را از نو پیاده‌سازی نمی‌کند؛ UI از service adapter به ماژول‌های قبلی متصل می‌شود.

| قابلیت موجود | ماژول هسته | نمایش/دسترسی GUI | سیاست حفظ |
|---|---|---|---|
| Watchlist عیار، سیلور، BTC، ETH | `watchlist_analysis.py`, `instrument_registry.py` | تحلیل بازار | حفظ؛ داده ناقص فقط مشاهده‌ای |
| دریافت و تطبیق quoteهای Nobitex | `data_fetcher.py`, `nobitex_stream.py` | تحلیل بازار و Health Check | حفظ؛ provider واقعی تأیید زنده نشده |
| صندوق طلا و نقره | `commodity_provider.py`, `data_fetcher.py`, `etf_fund_metrics.py` | تحلیل بازار | حفظ؛ SI=F جایگزین قیمت صندوق نیست |
| تحلیل چندعاملی و تکنیکال | `multi_factor.py`, `indicators.py`, `regime_engine.py` | جزئیات عوامل | حفظ؛ UI score جدید نمی‌سازد |
| احتمال و چندافقی | `probability_scorer.py`, `model_service.py`, `multi_horizon.py`, `horizon.py` | جزئیات مدل و وضعیت خروجی | حفظ؛ مدل unfitted به شکل احتمال ۵۰٪ نمایش داده نمی‌شود |
| تحلیل مستقل AI | `ai_router.py`, `ai_second_opinion.py` | گزینه اختیاری در تحلیل | حفظ؛ Gemini اجباری برای بازشدن GUI نیست |
| اخبار و رویداد | `news_analyzer.py`, `news_intelligence.py`, `event_intelligence.py`, `event_risk.py` | استفاده از گزینه خبر و فراداده عامل | حفظ؛ زمان خبر/PIT را هسته تعیین می‌کند |
| تصمیم نهایی و risk gates | `decision_engine.py`, `action_policy.py`, `risk_manager.py`, `portfolio_risk_manager.py` | نمایش metadata تصمیم | حفظ؛ `final_decision` برای مصرف UI به metadata گزارش افزوده شد |
| بک‌تست | `backtester.py`, `portfolio_backtester.py`, `bot.py`, `strategy.py` | صفحه بک‌تست | حفظ؛ از entry point موجود استفاده می‌شود |
| Paper Trading و state | `paper_trader.py`, `trading_engine.py`, `execution_state.py` | صفحه نمایش read-only state | حفظ؛ GUI فعلی loop معاملاتی را خودکار شروع نمی‌کند |
| دفتر تصمیم و نتایج | `trade_journal.py`, `prediction_registry.py`, `decision_snapshot.py` | جدول، ثبت نتیجه دستی | حفظ؛ داده‌های موجود پاک نمی‌شوند |
| یادگیری و source trust | `trade_journal.py`, `evolutionary_learner.py`, `source_trust.py` | اجرای صریح یادگیری | حفظ؛ آموزش خودکار در inference اضافه نشده |
| مدل Champion/Challenger | `model_registry.py`, `champion_challenger.py`, `baseline_tournament.py` | صفحه مدل‌ها (خواندنی) | حفظ؛ promotion از GUI فعال نشده |
| PIT، replay، provenance | `point_in_time_store.py`, `pit_event_store.py`, `historical_replay.py`, `full_stack_replay.py`, `provenance_chain.py` | بدون منطق جایگزین؛ از هسته استفاده می‌شود | حفظ |
| Provider health | `integration_health.py` | Health Check read-only | حفظ؛ status زنده باید روی اینترنت کاربر تأیید شود |
| CLI و ابزار پژوهش | `bot.py`, `run_*.py`, `compare_markets.py` | بدون حذف | تمام entry pointهای قبلی نگه داشته شده‌اند |
| اعلان تلگرام | `telegram_notifier.py` | قابلیت اختیاری CLI/هسته | حفظ؛ وابستگی رابط به Telegram وجود ندارد |
| Runtime state و مدل‌ها | `runtime_config.py`, `runtime_state/` | summary و نمایش read-only | حفظ؛ setup هیچ پاکسازی انجام نمی‌دهد |

## فایل‌های جدید/تغییریافته
- جدید: `nova_services.py`, `nova_app.py`, `nova_launcher.py`.
- جدید: `NOVA_SETUP.bat`, `NOVA_START.bat`, `NOVA_STOP.bat`, `create_shortcut.ps1`.
- جدید: `requirements-gui.txt`, `.env.example`, `NOVA_RUNBOOK.md`, گزارش‌های patch.
- تغییر محدود: `watchlist_analysis.py` فقط برای قرار دادن خروجی همان final arbiter در `report.metadata["final_decision"]` تا UI مجبور به اجرای دوباره تصمیم‌گیر نباشد.
- تغییر مستندات/محیط: `README.md`, `.gitignore`.
- هیچ ماژول موجود حذف نشده است.
