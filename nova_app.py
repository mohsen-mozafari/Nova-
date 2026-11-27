"""NOVA desktop dashboard (Streamlit UI; business logic stays in NOVA core)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from nova_services import (
    get_app_status,
    list_champion_models,
    load_journal_entries,
    record_manual_outcome,
    run_backtest_job,
    run_learning_job,
    run_readonly_health_check,
    run_watchlist_analysis,
)

ROOT = Path(__file__).resolve().parent

st.set_page_config(page_title="NOVA | داشبورد تحلیل بازار", page_icon="🧭", layout="wide", initial_sidebar_state="expanded")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], [data-testid="stAppViewContainer"] {font-family:'Vazirmatn',Tahoma,sans-serif;}
[data-testid="stAppViewContainer"] {direction:rtl;}
[data-testid="stSidebar"] {direction:rtl;}
.block-container {padding-top:1.6rem; padding-bottom:3rem; max-width:1500px;}
.nova-header {padding:1rem 1.2rem; border:1px solid rgba(128,128,128,.22); border-radius:16px; margin-bottom:1rem;}
.nova-muted {opacity:.72; font-size:.88rem;}
.nova-pill {display:inline-block; padding:.22rem .65rem; border-radius:999px; border:1px solid rgba(128,128,128,.3); font-size:.82rem;}
[data-testid="stMetric"] {direction:rtl; text-align:right;}
[data-testid="stDataFrame"] {direction:rtl;}
</style>
""", unsafe_allow_html=True)


def money(value):
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return "—"


def score_fmt(value):
    try:
        return f"{float(value):+.3f}"
    except (TypeError, ValueError):
        return "—"


def pct(value, digits=1):
    try:
        return f"{float(value) * (100 if abs(float(value)) <= 1 else 1):.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


def show_json(value):
    st.code(json.dumps(value, ensure_ascii=False, indent=2, default=str), language="json")


def render_header(status):
    st.markdown(
        f"<div class='nova-header'><div style='display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap'>"
        f"<div><div style='font-size:1.65rem;font-weight:800'>NOVA <span style='font-size:.9rem;font-weight:500;opacity:.7'>V{status['version']}</span></div>"
        f"<div class='nova-muted'>سامانه پژوهش، تحلیل چندبازاره و Paper Trading</div></div>"
        f"<div class='nova-pill'>حالت ایمن: فقط شبیه‌سازی / بدون سفارش واقعی</div></div></div>",
        unsafe_allow_html=True,
    )


status = get_app_status()
render_header(status)

with st.sidebar:
    st.title("NOVA")
    st.caption("پنل کنترل و تحلیل")
    page = st.radio(
        "بخش موردنظر",
        ["نمای کلی", "تحلیل بازار", "بک‌تست", "پیپر پورتفولیو", "دفتر تصمیم‌ها و یادگیری", "مدل‌ها", "سلامت اتصال و تنظیمات", "راهنما"],
        label_visibility="collapsed",
    )
    st.divider()
    st.caption(f"نسخه {status['version']} · {status['mode'].upper()}")
    st.caption("PAPER_ONLY = TRUE" if status["paper_only"] else "هشدار: وضعیت PAPER_ONLY غیرفعال است")

if page == "نمای کلی":
    st.subheader("نمای کلی سیستم")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("تحلیل‌های ثبت‌شده", status["journal_entries"])
    c2.metric("نتایج ارزیابی‌شده", status["resolved_entries"])
    c3.metric("مدل‌های Champion", status["champion_manifests"])
    c4.metric("حالت اجرا", status["mode"].upper())

    if status["journal_error"]:
        st.error(status["journal_error"])
    summary = status["summary"] or {}
    st.markdown("### وضعیت یادگیری و سابقه")
    s1, s2, s3 = st.columns(3)
    s1.metric("تعداد نمونه‌های دفتر", summary.get("total_entries", status["journal_entries"]))
    s2.metric("نمونه‌های resolve شده", summary.get("resolved", status["resolved_entries"]))
    s3.metric("دقت جهت‌گیری تاریخی", f"{summary.get('direction_accuracy_pct')}%" if summary.get("direction_accuracy_pct") is not None else "داده کافی نیست")
    st.info(summary.get("note", "برای مشاهده عملکرد، ابتدا تحلیل‌ها باید در دفتر ثبت شوند و پس از افق ارزیابی نتیجه بگیرند."))

    st.markdown("### وضعیت پیکربندی")
    cfg_rows = [
        {"مورد": "نسخه هسته", "وضعیت": status["version"]},
        {"مورد": "حالت تصمیم", "وضعیت": status["mode"]},
        {"مورد": "Paper-only", "وضعیت": "فعال" if status["paper_only"] else "غیرفعال"},
        {"مورد": "آموزش خودکار در مسیر زنده", "وضعیت": "ممنوع" if not status["live_training_enabled"] else "فعال - نیازمند بازبینی"},
        {"مورد": "Gemini API Key", "وضعیت": "تنظیم شده" if status["gemini_configured"] else "تنظیم نشده"},
        {"مورد": "NewsAPI Key", "وضعیت": "تنظیم شده" if status["newsapi_configured"] else "تنظیم نشده"},
        {"مورد": "مسیر داده و وضعیت", "وضعیت": status["state_dir"]},
    ]
    st.dataframe(pd.DataFrame(cfg_rows), use_container_width=True, hide_index=True)
    st.caption("بازشدن داشبورد به‌معنای تأیید اتصال اینترنت یا سلامت providerهای بازار نیست. برای آزمون زنده به بخش «سلامت اتصال و تنظیمات» برو.")

elif page == "تحلیل بازار":
    st.subheader("تحلیل Watchlist اصلی NOVA")
    st.write("دارایی‌های اصلی: عیار، سیلور، BTC و ETH. هسته تحلیلی موجود پروژه استفاده می‌شود و رابط کاربری سیگنال مستقلی تولید نمی‌کند.")
    with st.expander("تنظیمات تحلیل", expanded=True):
        mode = st.radio("نوع داده", ["داده واقعی از providerها", "دموی مصنوعی (فقط آزمایش)"], index=0)
        synthetic = mode.startswith("دموی")
        use_news = st.checkbox("افزودن تحلیل اخبار", value=False, disabled=synthetic)
        use_orderbook = st.checkbox("افزودن داده Order Book نوبیتکس", value=False, disabled=synthetic)
        use_ai = st.checkbox("استفاده از Gemini به‌عنوان نظر دوم مستقل", value=False, disabled=synthetic or not status["gemini_configured"])
        record = st.checkbox("ثبت تحلیل واقعی در دفتر تصمیم‌ها", value=True, disabled=synthetic)
        if synthetic:
            st.warning("حالت دمو از قیمت‌های مصنوعی استفاده می‌کند. خروجی آن داده بازار واقعی نیست و در دفتر یادگیری ثبت نمی‌شود.")
        if use_ai and not status["gemini_configured"]:
            st.error("برای استفاده از Gemini باید GEMINI_API_KEY را در فایل .env محلی تنظیم کنی.")
        run_button = st.button("اجرای تحلیل NOVA", type="primary", use_container_width=True)
    if run_button:
        with st.spinner("هسته NOVA در حال تحلیل چهار دارایی است؛ زمان اجرا به providerها وابسته است..."):
            try:
                result = run_watchlist_analysis(
                    synthetic=synthetic,
                    use_news=use_news,
                    use_ai=use_ai,
                    use_orderbook=use_orderbook,
                    record_to_journal=record,
                )
                st.session_state["nova_last_analysis"] = result
                st.success("فرایند تحلیل به پایان رسید.")
            except Exception as exc:
                st.error(f"تحلیل کامل نشد: {type(exc).__name__}: {exc}")
                st.exception(exc)
    result = st.session_state.get("nova_last_analysis")
    if result:
        st.divider()
        if result["is_synthetic"]:
            st.warning(result["note"])
        else:
            st.info(result["note"])
        st.caption(f"زمان اجرا: {result['generated_at']} · نوع داده: {result['data_mode']} · دارایی دریافت‌شده: {result['asset_count']} از ۴")
        if result["asset_count"] < 4:
            st.error("Watchlist ناقص است. تحلیل ناقص به‌عنوان پیشنهاد نهایی قابل استفاده نیست؛ دارایی‌های مفقود را در سلامت اتصال بررسی کن.")
        for asset in result["assets"]:
            with st.expander(f"{asset['symbol']} | امتیاز شواهد: {score_fmt(asset['score'])}", expanded=True):
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("آخرین قیمت", money(asset["price"]))
                m2.metric("امتیاز عوامل (جهت‌دار)", score_fmt(asset["score"]))
                m3.metric("کیفیت داده", pct(asset["data_quality"]))
                m4.metric("احتمال صعود مدل" if asset.get("probability_status") == "calibrated" else "خروجی خام مدل", pct(asset["probability_up"]) if asset["probability_up"] is not None else "در دسترس نیست")
                st.write(f"**جهت عوامل:** {asset['factor_recommendation']}")
                if asset.get("decision_gate"):
                    gate = asset["decision_gate"]
                    if gate.get("status") == "NO_TRADE":
                        st.error("دروازه تصمیم: NO_TRADE — " + ", ".join(gate.get("reasons", [])))
                final_decision = asset.get("final_decision") or {}
                if final_decision:
                    st.write(f"**تصمیم نهایی:** {final_decision.get('label', 'نامشخص')} · **Risk gate:** {final_decision.get('risk_gate', 'نامشخص')}")
                    if final_decision.get("reasoning"):
                        st.write(final_decision["reasoning"])
                st.caption(f"افق: {asset['horizon'] or 'نامشخص'} · رژیم: {asset['regime']} · وضعیت probability: {asset.get('probability_status', 'unavailable')} · As-of: {asset['as_of'] or 'نامشخص'}")
                if asset.get("history"):
                    history_df = pd.DataFrame(asset["history"])
                    if {"date", "close"}.issubset(history_df.columns):
                        history_df["date"] = pd.to_datetime(history_df["date"], utc=True, errors="coerce")
                        history_df["close"] = pd.to_numeric(history_df["close"], errors="coerce")
                        history_df = history_df.dropna().set_index("date")
                        if not history_df.empty:
                            st.markdown("**روند قیمت (حداکثر ۱۲۰ داده آخر)**")
                            st.line_chart(history_df["close"], use_container_width=True)
                factor_tab, evidence_tab = st.tabs(["عوامل تحلیل", "کیفیت منبع و مدل"])
                with factor_tab:
                    factor_df = pd.DataFrame(asset["factors"])
                    if not factor_df.empty:
                        st.dataframe(factor_df[[c for c in ("name", "score", "weight", "detail") if c in factor_df.columns]].rename(columns={"name": "عامل", "score": "امتیاز", "weight": "وزن", "detail": "توضیح"}), use_container_width=True, hide_index=True)
                        for factor in asset["factors"]:
                            if factor.get("metadata"):
                                st.markdown(f"**فراداده عامل: {factor['name']}**")
                                st.json(factor["metadata"], expanded=False)
                with evidence_tab:
                    st.json({"source_quality": asset["source_quality"], "probability_model": asset["probability_model"], "quotes": asset["quotes"]}, expanded=False)
        if result.get("recorded"):
            st.success(f"تحلیل‌ها در دفتر ثبت ذخیره شدند: {result.get('journal_ids')}")

elif page == "بک‌تست":
    st.subheader("بک‌تست با موتور موجود NOVA")
    st.warning("نتیجه بک‌تست تضمین‌کننده عملکرد آینده نیست. در حالت دمو از داده مصنوعی استفاده می‌شود و هیچ سفارش واقعی ارسال نمی‌شود.")
    with st.form("backtest_form"):
        data_mode = st.radio("داده", ["دموی مصنوعی", "داده زنده از منبع strategy/bot موجود"], horizontal=True)
        symbol = st.text_input("نماد", "BTC/USDT")
        from strategy import STRATEGIES
        strategy = st.selectbox("استراتژی", list(STRATEGIES.keys()))
        balance = st.number_input("سرمایه فرضی", min_value=100.0, value=10000.0, step=500.0)
        risk = st.number_input("ریسک هر معامله (درصد)", min_value=0.1, max_value=5.0, value=1.0, step=0.1)
        submitted = st.form_submit_button("اجرای بک‌تست", type="primary", use_container_width=True)
    if submitted:
        with st.spinner("در حال اجرای بک‌تست..."):
            try:
                result = run_backtest_job(symbol=symbol, strategy_name=strategy, starting_balance=balance, risk_pct=risk, synthetic=data_mode.startswith("دمو"))
                st.session_state["nova_last_backtest"] = result
                st.success("بک‌تست پایان یافت.")
            except Exception as exc:
                st.error(f"بک‌تست ناموفق: {type(exc).__name__}: {exc}")
                st.exception(exc)
    result = st.session_state.get("nova_last_backtest")
    if result:
        st.caption(f"نوع داده: {result['data_mode']} · تعداد معاملات: {result['trade_count']}")
        if result["data_mode"] == "SYNTHETIC_DEMO":
            st.warning("این گزارش با داده مصنوعی ساخته شده و برای ارزیابی سودآوری بازار واقعی معتبر نیست.")
        metrics = result.get("results", {})
        cols = st.columns(4)
        for col, (label, key) in zip(cols, [("بازده خالص %", "net_profit_pct"), ("تعداد معاملات", "total_trades"), ("حداکثر افت سرمایه %", "max_drawdown_pct"), ("کارمزد پرداختی", "total_fees_paid")]):
            col.metric(label, money(metrics.get(key)) if key == "total_fees_paid" else (f"{metrics.get(key)}%" if key.endswith("pct") else metrics.get(key, "—")))
        st.json(metrics, expanded=True)
        trades_df = pd.DataFrame(result.get("trades") or [])
        if not trades_df.empty:
            st.markdown("### معاملات شبیه‌سازی‌شده")
            st.dataframe(trades_df, use_container_width=True, hide_index=True)

elif page == "پیپر پورتفولیو":
    st.subheader("وضعیت Paper Trading")
    st.warning("این صفحه فقط فایل‌های وضعیت موجود را می‌خواند؛ هیچ معامله‌ای اجرا یا stateای تغییر داده نمی‌شود.")
    from runtime_config import STATE_DIR
    state_root = Path(STATE_DIR)
    portfolio_file = state_root / "portfolio_state.json"
    if portfolio_file.exists():
        try:
            portfolio_state = json.loads(portfolio_file.read_text(encoding="utf-8"))
            st.markdown("### پورتفولیوی مشترک")
            st.json(portfolio_state, expanded=True)
        except Exception as exc:
            st.error(f"خواندن وضعیت پورتفولیو ناموفق بود: {exc}")
    else:
        st.info("هنوز فایل portfolio_state.json وجود ندارد؛ Paper Portfolio ساخته یا اجرا نشده است.")
    state_files = sorted(state_root.glob("paper_state_*.json"))
    state_files = [path for path in state_files if not path.name.endswith(".breaker.json")]
    if state_files:
        st.markdown("### وضعیت نمادها")
        for path in state_files:
            with st.expander(path.stem):
                try:
                    st.json(json.loads(path.read_text(encoding="utf-8")), expanded=True)
                except Exception as exc:
                    st.error(f"فایل وضعیت قابل خواندن نیست: {exc}")
    else:
        st.info("هیچ state مربوط به Paper Trader در مسیر داده فعلی پیدا نشد.")
    st.caption("NOVA در این نسخه مسیر سفارش واقعی ندارد. این صفحه فقط state فعلی را نمایش می‌دهد و Paper Trading خودکار را فعال نمی‌کند.")

elif page == "دفتر تصمیم‌ها و یادگیری":
    st.subheader("دفتر تصمیم‌ها و چرخه یادگیری")
    entries, error = load_journal_entries()
    if error:
        st.error(error)
    if not entries:
        st.info("هنوز رکوردی در دفتر تصمیم‌ها وجود ندارد. تحلیل‌های واقعی که از gateهای پروژه عبور کنند در اینجا ثبت خواهند شد.")
    else:
        df = pd.DataFrame(entries)
        preferred = [c for c in ["date", "symbol", "recommendation", "final_score", "price_at_analysis", "horizon_days", "outcome_price", "outcome_return_pct", "outcome_net_return_pct", "outcome_source"] if c in df.columns]
        st.dataframe(df[preferred].sort_values("date", ascending=False) if "date" in preferred else df[preferred], use_container_width=True, hide_index=True)
        unresolved = [e for e in entries if e.get("outcome_return_pct") is None]
        if unresolved:
            st.markdown("### ثبت دستی نتیجه یک تحلیل")
            options = {f"{e.get('symbol')} · {e.get('date','')[:19]} · {str(e.get('id',''))[:8]}": e for e in unresolved}
            with st.form("manual_outcome"):
                label = st.selectbox("تحلیل", list(options.keys()))
                selected = options[label]
                outcome_mode = st.radio("نوع نتیجه", ["قیمت نتیجه", "بازده درصدی"], horizontal=True)
                price_value = st.number_input("قیمت نتیجه (همان واحد قیمت تحلیل)", min_value=0.0, value=0.0, format="%.8f", disabled=outcome_mode != "قیمت نتیجه")
                return_value = st.number_input("بازده بازار به درصد", value=0.0, format="%.4f", disabled=outcome_mode != "بازده درصدی")
                feedback = st.text_area("بازخورد و توضیحات اختیاری")
                saved = st.form_submit_button("ثبت نتیجه", type="primary")
            if saved:
                try:
                    if outcome_mode == "قیمت نتیجه" and price_value <= 0:
                        raise ValueError("قیمت نتیجه باید بیشتر از صفر باشد.")
                    record_manual_outcome(selected["id"], outcome_price=price_value if outcome_mode == "قیمت نتیجه" else None, outcome_return_pct=return_value if outcome_mode == "بازده درصدی" else None, feedback=feedback or None)
                    st.success("نتیجه در دفتر ثبت شد.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"ثبت نتیجه ناموفق: {exc}")

    st.divider()
    st.markdown("### اجرای یادگیری")
    st.warning("یادگیری با نمونه کم به معنی مدل قابل اعتماد نیست. آموزش و promotion تابع gateها و حداقل نمونه‌های تعریف‌شده در هسته باقی می‌ماند.")
    update_outcomes = st.checkbox("ابتدا نتایج سررسیدشده را با providerهای واقعی به‌روزرسانی کن", value=False)
    min_samples = st.number_input("حداقل نمونه برای یادگیری", min_value=20, max_value=1000, value=120, step=10)
    if st.button("اجرای چرخه یادگیری", type="primary"):
        with st.spinner("در حال اجرای ارزیابی و یادگیری..."):
            try:
                result = run_learning_job(update_outcomes=update_outcomes, min_samples=int(min_samples))
                st.session_state["nova_last_learning"] = result
                st.success("فرایند یادگیری پایان یافت.")
            except Exception as exc:
                st.error(f"یادگیری کامل نشد: {type(exc).__name__}: {exc}")
                st.exception(exc)
    if st.session_state.get("nova_last_learning"):
        show_json(st.session_state["nova_last_learning"])

elif page == "مدل‌ها":
    st.subheader("وضعیت مدل‌ها و نسخه‌های Champion")
    models = list_champion_models()
    if not models:
        st.info("هنوز manifest مدل Champion در مسیر registry وجود ندارد. استنتاج در نبود مدل deployable باید طبق سیاست هسته degraded/fail-closed باقی بماند.")
    else:
        st.dataframe(pd.DataFrame([{k: row.get(k) for k in ("symbol", "horizon", "model_version", "role", "created_at", "model_available_at", "file", "error")} for row in models]), use_container_width=True, hide_index=True)
        for row in models:
            with st.expander(row.get("file", "مدل")):
                show_json(row)
    st.caption("این صفحه فقط وضعیت registry را می‌خواند. آموزش مدل یا ارتقای Champion از داخل این صفحه انجام نمی‌شود؛ این کار باید از مسیر Research کنترل‌شده موجود صورت گیرد.")

elif page == "سلامت اتصال و تنظیمات":
    st.subheader("سلامت providerها و اتصال")
    st.info("این بررسی فقط GET/اتصال عمومی و read-only انجام می‌دهد؛ هیچ سفارشی ثبت نمی‌کند. اجرای آن ممکن است چند ثانیه زمان ببرد.")
    include_gemini = st.checkbox("Gemini را هم بررسی کن", value=False, disabled=not status["gemini_configured"])
    timeout = st.slider("Timeout هر آزمون (ثانیه)", 3, 15, 5)
    if st.button("اجرای Read-only Health Check", type="primary", use_container_width=True):
        with st.spinner("در حال بررسی اتصال providerها..."):
            try:
                report = run_readonly_health_check(include_gemini=include_gemini, timeout=float(timeout))
                st.session_state["nova_health_report"] = report
            except Exception as exc:
                st.error(f"Health check ناموفق: {exc}")
    report = st.session_state.get("nova_health_report")
    if report:
        counts = report.get("counts", {})
        a, b, c, d = st.columns(4)
        a.metric("PASS", counts.get("PASS", 0))
        b.metric("WARN", counts.get("WARN", 0))
        c.metric("FAIL", counts.get("FAIL", 0))
        d.metric("SKIP", counts.get("SKIP", 0))
        st.caption(f"زمان: {report.get('generated_at')} · حالت: {report.get('mode')} · سفارش واقعی: {report.get('no_orders') is False and 'نامشخص' or 'غیرفعال'}")
        st.dataframe(pd.DataFrame(report.get("results", [])), use_container_width=True, hide_index=True)
        show_json(report)
    st.divider()
    st.markdown("### متغیرهای محیطی")
    st.code("""GEMINI_API_KEY=کلید Gemini در صورت نیاز
NEWSAPI_KEY=کلید NewsAPI در صورت نیاز
TRADINGBOT_DECISION_MODE=paper
TRADINGBOT_ALLOW_LIVE_TRAINING=0
TRADINGBOT_ALLOW_EXTERNAL_AI=1
TRADINGBOT_STATE_DIR=مسیر اختیاری داده‌های پایدار""", language="ini")
    st.caption("فایل .env محلی را در پوشه اصلی پروژه بساز. کلیدها را در چت، گزارش‌ها یا repository قرار نده. برنامه فایل .env را در صورت نصب python-dotenv بارگذاری می‌کند؛ در غیر این صورت آن را در محیط سیستم تعریف کن.")

else:
    st.subheader("راهنمای استفاده NOVA")
    st.markdown("""
### شروع سریع
1. یک بار `NOVA_SETUP.bat` را اجرا کن.
2. پس از نصب، میانبر **NOVA Desktop** را از دسکتاپ باز کن یا `NOVA_START.bat` را اجرا کن.
3. در پنجره لانچر روی Start NOVA کلیک کن؛ داشبورد در مرورگر باز می‌شود.
4. ابتدا بخش سلامت اتصال را اجرا کن.
5. برای آزمایش اولیه از حالت «دموی مصنوعی» استفاده کن؛ این حالت فقط مسیر نرم‌افزار را آزمایش می‌کند.
6. پس از تأیید providerهای واقعی، تحلیل واقعی را اجرا کن.

### معنی خروجی‌ها
- امتیاز عوامل (Final Score) یک امتیاز جهت‌دار است، نه احتمال سود.
- احتمال صعود تنها وقتی نمایش داده می‌شود که مدل مربوطه خروجی داشته باشد؛ مقدار خالی به معنی ۵۰٪ نیست.
- NO_TRADE یعنی شواهد/کیفیت/گیت‌ها برای پیشنهاد کافی نیستند.
- داده مصنوعی فقط برای تست رابط و مسیر کد است.
- نتیجه بک‌تست، به‌خصوص با داده مصنوعی، تضمین سود آینده نیست.
- NOVA در این نسخه فقط research، shadow و paper است؛ مسیر سفارش واقعی ندارد.

### داده و یادگیری
نتایج تحلیل واقعی می‌توانند با رعایت گیت‌های هسته در دفتر ثبت شوند. برای یادگیری، باید outcomeها پس از افق زمانی مشخص ثبت یا resolve شوند. یک یا چند نمونه محدود برای آموزش مدل قابل اعتماد کافی نیست.

### محدودیت‌ها
داشبورد local-only است و به `127.0.0.1` bind می‌شود. اتصال providerها به اینترنت و دسترسی API وابسته است. نبود API key اختیاری نباید مانع بازشدن برنامه شود. وضعیت providerها را فقط با health check واقعی بررسی کن.
""")

st.divider()
st.caption("NOVA V15.5.0 · GUI Patch 1 · پژوهشی و شبیه‌سازی בלבד · فاقد مسیر سفارش واقعی")
