"""
probability_scorer.py

⚠️ خیلی مهم: این ماژول «پیش‌بینی قیمت» نیست. یک مدل رگرسیون لجستیک ساده است که
روی داده تاریخی خودِ نماد آموزش می‌بیند تا تخمین بزند: با توجه به فیچرهای فعلی
(RSI, فاصله از میانگین متحرک, نوسان اخیر, حجم نسبی)، احتمال آماری اینکه N کندل
بعدی close بالاتر از close فعلی باشد چقدر است.

محدودیت‌های واقعی که باید بدونی:
- دقت این مدل روی بازارهای مالی معمولاً فقط کمی بهتر از حدس تصادفی (50%) است -
  و این هم فقط "in-sample" (روی داده‌ای که باهاش تست شده)، نه تضمین آینده
- بازار مالی efficient-ish است: اگه یه مدل ساده مثل این واقعاً edge بزرگ داشت،
  همه از آن استفاده می‌کردن و edge از بین می‌رفت
- این ابزار را فقط به‌عنوان یک فیلتر کمکی کنار سیگنال‌های استراتژی استفاده کن،
  نه به‌عنوان منبع اصلی تصمیم
- هر بار قبل از استفاده واقعی، حتماً accuracy را روی داده out-of-sample (که مدل
  ندیده) چک کن - عدد train accuracy همیشه خوش‌بینانه‌تر از واقعیت است
"""

import pandas as pd
import hashlib
import os
import numpy as np

_USE_NUMPY_ML = os.environ.get("NOVA_USE_NUMPY_ML", "0").strip().lower() in {"1", "true", "yes"}
if not _USE_NUMPY_ML:
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.calibration import CalibratedClassifierCV, FrozenEstimator
        from sklearn.metrics import accuracy_score, brier_score_loss, log_loss, roc_auc_score
        _HAS_FROZEN_ESTIMATOR = True
    except ImportError:
        _USE_NUMPY_ML = True

if _USE_NUMPY_ML:
    from android_ml_compat import (
        LogisticRegression, Pipeline, StandardScaler, CalibratedClassifierCV,
        accuracy_score, brier_score_loss, log_loss, roc_auc_score,
    )
    _HAS_FROZEN_ESTIMATOR = False

from indicators import rsi, ema, atr
from runtime_config import ROUND_TRIP_COST_BPS
from research_validation import reliability_table, expected_calibration_error, brier_skill_score, calibration_diagnostics, block_bootstrap_returns


def _new_base_model():
    """Scale heterogeneous market features before logistic regression for numerical stability."""
    return Pipeline([
        ("scaler", StandardScaler()),
        ("logit", LogisticRegression(max_iter=2000, solver="lbfgs")),
    ])


def _calibration_table(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 5) -> list:
    """
    ⚠️ بخشی از اصلاح بررسی خارجی #4: یک "calibration curve" ساده به‌شکل جدول.
    نمونه‌ها را بر اساس probability_up پیش‌بینی‌شده به n_bins دسته مساوی
    تقسیم می‌کند و در هر دسته، میانگین احتمال پیش‌بینی‌شده را با نرخ واقعی
    وقوع (outcome واقعی) مقایسه می‌کند. اگه مدل واقعاً calibrated باشه،
    predicted_mean و actual_rate هر دسته باید نزدیک هم باشند (مثلاً دسته‌ای
    که مدل میانگین ۷۳٪ گفته، باید نرخ وقوع واقعی‌اش هم حدود ۷۳٪ باشد -
    دقیقاً همون چیزی که در بررسی خارجی مثال زده شده بود).
    """
    if len(y_true) == 0:
        return []
    order = np.argsort(probs)
    y_sorted = np.asarray(y_true)[order]
    p_sorted = np.asarray(probs)[order]
    bins = np.array_split(np.arange(len(p_sorted)), min(n_bins, len(p_sorted)))

    table = []
    for b in bins:
        if len(b) == 0:
            continue
        table.append({
            "n": int(len(b)),
            "predicted_mean": round(float(p_sorted[b].mean()), 3),
            "actual_rate": round(float(y_sorted[b].mean()), 3),
        })
    return table


def build_features(df: pd.DataFrame, horizon: int = 5, extra_features: pd.DataFrame | dict | None = None) -> pd.DataFrame:
    """ساخت فیچرها و لیبل (آیا close بعد از `horizon` کندل بالاتر رفت؟)"""
    df = df.copy()
    df["rsi_14"] = rsi(df["close"], 14)
    df["ema_20"] = ema(df["close"], 20)
    df["dist_from_ema"] = (df["close"] - df["ema_20"]) / df["ema_20"] * 100
    df["atr_14"] = atr(df, 14)
    df["atr_pct"] = df["atr_14"] / df["close"] * 100
    df["volume_change"] = df["volume"].pct_change(5) * 100
    df["momentum_5"] = df["close"].pct_change(5) * 100

    df["future_return"] = df["close"].shift(-horizon) / df["close"] - 1
    # نکته مهم: برای `horizon` کندل آخر، future_return هنوز معلوم نیست (NaN) چون
    # کندل آینده‌ای وجود نداره. قبلاً این ردیف‌ها به‌اشتباه label=0 (نزولی) می‌گرفتن
    # (چون NaN > 0 در پانداس False می‌شه) و مدل غلط یاد می‌گرفت. الان label هم NaN
    # می‌مونه تا موقع آموزش (fit) درست حذف بشه؛ ولی برای score_latest که فقط به
    # فیچرهای آخرین کندل نیاز داره نه label، این ردیف‌ها حذف نمی‌شن.
    df["label"] = np.where(df["future_return"].notna(), (df["future_return"] > 0).astype(float), np.nan)
    # Trade-outcome label: positive only when the future move clears the
    # configured estimated round-trip cost. This is intentionally distinct
    # from direction probability; P(up) is not P(profitable trade).
    cost = float(ROUND_TRIP_COST_BPS) / 10000.0
    df["profit_label"] = np.where(df["future_return"].notna(), (df["future_return"] > cost).astype(float), np.nan)

    feature_cols = ["rsi_14", "dist_from_ema", "atr_pct", "volume_change", "momentum_5"]
    # Optional point-in-time aligned external features. They are merged by row
    # position only after the caller has explicitly aligned them to this OHLCV frame.
    if extra_features is not None:
        ext = pd.DataFrame(extra_features).reset_index(drop=True)
        if len(ext) != len(df):
            raise ValueError("extra_features باید دقیقاً با طول دیتافریم قیمت برابر باشد")
        for col in ext.columns:
            name = str(col)
            if name in df.columns or name in feature_cols or name in {"close", "open", "high", "low", "volume", "date"}:
                name = f"ext_{name}"
            df[name] = pd.to_numeric(ext[col], errors="coerce")
            if name not in feature_cols:
                feature_cols.append(name)
    return df, feature_cols


def _purged_train_end(split_idx: int, horizon: int) -> int:
    """
    ⚠️ اصلاح ایراد Critical بررسی خارجی دور سوم #3/#4 («Walk-forward هنوز
    purged نیست و لیبل‌ها به آینده‌ی test نشت می‌کنند» - این دقیقاً همان
    مفهوم «purging» در ادبیات financial ML است، مثل کار Marcos López de
    Prado): چون هر لیبل ردیف i از `close.shift(-horizon)` می‌آید (یعنی به
    قیمت `horizon` کندل *جلوتر* نیاز دارد)، اگر train تا دقیقاً split_idx-1
    برود، آخرین `horizon` نمونه‌ی train لیبلی دارند که از داخل خودِ بازه‌ی
    test محاسبه شده - یعنی train و test دیگر واقعاً مستقل نیستند و دقت
    out-of-sample اندازه‌گیری‌شده خوش‌بینانه (inflated) می‌شود.

    راه‌حل استاندارد: «purge» کردن - یعنی `horizon` نمونه‌ی آخر قبل از مرز
    test را از train حذف کردن، تا هیچ لیبل‌ای در train به داده‌ی داخل test
    نگاه نکند. این تابع فقط اندیس پایان *purge‌شده*‌ی train را برمی‌گرداند.
    """
    return max(0, split_idx - horizon)


def three_way_split(df: pd.DataFrame, horizon: int, test_frac: float = 0.15,
                     validation_frac: float = 0.15):
    """
    ⚠️ پیاده‌سازی ایراد بررسی خارجی دور سوم #7 («Journal holdout هنوز واقعاً
    model-selection protection نیست» / نبود سه‌بخشی Train/Validation/Final-Test
    مستقل): تا اینجا فقط یک train/holdout (یا چند fold walk-forward) وجود
    داشت - اگر در طول زمان feature/پارامتر/استراتژی چند بار عوض شود و هر بار
    دوباره روی همون holdout سنجیده شود، آن holdout به‌تدریج خودش وارد فرآیند
    tuning می‌شود (یعنی دیگر واقعاً "ندیده" نیست).

    این تابع داده‌ی خام OHLCV را زمانی (نه تصادفی) به سه بخش کاملاً غیرهم‌پوش
    تقسیم می‌کند:
        Train      -> برای fit()/walk_forward_validate() طی توسعه و tuning
        Validation -> برای مقایسه‌ی feature/پارامتر/استراتژی‌های مختلف طی توسعه
                      (می‌توانی بارها به آن نگاه کنی و بر اساسش تصمیم بگیری)
        Final Test -> فقط *یک‌بار*، در پایان، بعد از این‌که همه‌ی تصمیمات
                      (feature، horizon، هایپرپارامتر، حتی انتخاب استراتژی)
                      قطعی شدند - نگاه کن به ProbabilityScorer.evaluate_final_test

    بین هر دو بخش `horizon` ردیف purge می‌شود (همون منطق _purged_train_end)
    تا لیبل هیچ نمونه‌ای از یک بخش به داخل بخش بعدی نگاه نکند.

    ⚠️ این تابع فقط *مرزها* را برمی‌گرداند - رعایت قانون «Final Test فقط
    یک‌بار دیده شود» مسئولیت کد فراخواننده/تحلیل‌گر است؛ هیچ کدی نمی‌تواند
    به‌زور جلوی نگاه کردن مکرر انسان به یک عدد را بگیرد - این یک محدودیت
    روش‌شناختی است، نه یک باگ قابل‌رفع با کد بیشتر.

    برمی‌گرداند: (train_df, validation_df, final_test_df) - هر سه با
    reset_index، به همون فرمت OHLCV ورودی (هنوز build_features نشده‌اند).
    """
    n = len(df)
    test_size = max(1, int(n * test_frac))
    val_size = max(1, int(n * validation_frac))

    test_start = n - test_size
    val_end = _purged_train_end(test_start, horizon)
    val_start = max(0, val_end - val_size)
    train_end = _purged_train_end(val_start, horizon)

    if train_end < 30:
        raise ValueError(
            f"بعد از تقسیم سه‌بخشی + purge، داده‌ی train خیلی کم می‌ماند ({train_end} ردیف). "
            "test_frac/validation_frac را کاهش بده یا داده‌ی بیشتری بده."
        )

    train_df = df.iloc[:train_end].reset_index(drop=True)
    validation_df = df.iloc[val_start:val_end].reset_index(drop=True)
    final_test_df = df.iloc[test_start:].reset_index(drop=True)
    return train_df, validation_df, final_test_df


def _fit_calibrated_model(X_train, y_train, horizon: int, calibration_frac: float = 0.2,
                           min_inner_train: int = 30, min_calib: int = 20):
    """
    ⚠️ اصلاح ایراد Critical بررسی خارجی دور سوم #6 («Calibration هنوز واقعاً
    "calibration" انجام نمی‌دهد»): نسخه‌ی قبلی فقط Brier score/log loss/جدول
    calibration را *اندازه‌گیری* می‌کرد (یعنی می‌گفت مدل چقدر calibrated
    هست)، ولی هیچ‌جا خودِ مدل را calibrate نمی‌کرد - `probability_up` مستقیم
    خروجی خام `LogisticRegression.predict_proba` بود (که خودش می‌تواند
    نسبتاً calibrated باشد، ولی تضمینی نیست، خصوصاً با فیچرهای همبسته یا
    داده‌ی نامتوازن). الان یک لایه‌ی calibration واقعی (Platt scaling، یعنی
    `CalibratedClassifierCV(..., method="sigmoid")`) روی مدل پایه اعمال
    می‌شود.

    نکته‌ی مهم (که به‌سادگی نادیده گرفته می‌شود): calibration خودش هم به یک
    مجموعه‌داده‌ی جداگانه نیاز دارد (نباید مدل را روی همان داده‌ای که با آن
    calibrate می‌کنیم fit کنیم - وگرنه احتمالات calibrated به‌اشتباه
    خوش‌بینانه می‌شوند). پس X_train/y_train ورودی (که خودش از قبل purge شده و
    از X_test جداست) به‌صورت زمانی (نه تصادفی) به دو بخش «inner-train» (برای
    fit مدل پایه) و «calibration» (برای یادگیری تابع calibration) تقسیم
    می‌شود - و بین این دو هم دوباره purge (`horizon` نمونه) اعمال می‌شود،
    چون همان مشکل نشت لیبل بین هر دو مرز زمانی صادق است.

    اگر داده برای این تقسیم دوگانه کافی نباشد، بدون calibration واقعی، فقط
    یک LogisticRegression معمولی (fit شده روی کل X_train) برمی‌گردد - بهتر
    از یک calibration بی‌کیفیت روی نمونه‌ی خیلی کم است. برمی‌گرداند
    (model, calibration_used: bool, calibration_samples: int).
    """
    n = len(X_train)
    calib_split = int(n * (1 - calibration_frac))
    inner_train_end = _purged_train_end(calib_split, horizon)

    X_inner, y_inner = X_train.iloc[:inner_train_end], y_train.iloc[:inner_train_end]
    X_calib, y_calib = X_train.iloc[calib_split:], y_train.iloc[calib_split:]

    enough_data = (
        len(X_inner) >= min_inner_train and len(X_calib) >= min_calib
        and y_inner.nunique() > 1 and y_calib.nunique() > 1
    )
    if not enough_data:
        model = _new_base_model()
        model.fit(X_train, y_train)
        return model, False, 0

    base_model = _new_base_model()
    base_model.fit(X_inner, y_inner)

    if _HAS_FROZEN_ESTIMATOR:
        calibrated = CalibratedClassifierCV(FrozenEstimator(base_model), method="sigmoid", cv=2)
    else:
        # سازگاری با نسخه‌های قدیمی‌تر scikit-learn (<1.6) که هنوز
        # cv="prefit" را پشتیبانی می‌کنند (در نسخه‌های خیلی جدید حذف شده).
        calibrated = CalibratedClassifierCV(base_model, method="sigmoid", cv="prefit")
    calibrated.fit(X_calib, y_calib)
    # A fitted calibration wrapper is not enough: small calibration windows can
    # collapse Platt scaling toward a near-constant probability. Validate the
    # calibrated probabilities before exposing calibrated=True.
    try:
        p_base = np.asarray(base_model.predict_proba(X_calib)[:, 1], dtype=float)
        p_calib = np.asarray(calibrated.predict_proba(X_calib)[:, 1], dtype=float)
        auc_base = float(roc_auc_score(y_calib, p_base))
        auc_cal = float(roc_auc_score(y_calib, p_calib))
        spread = float(np.nanpercentile(p_calib, 95) - np.nanpercentile(p_calib, 5))
        collapsed = bool(float(np.nanstd(p_calib)) < 0.02 or spread < 0.02 or len(np.unique((p_calib >= 0.5).astype(int))) <= 1)
        if collapsed or auc_cal < auc_base - 0.02:
            return base_model, False, 0
    except Exception:
        return base_model, False, 0
    return calibrated, True, len(X_calib)


def probability_from_factor_score(score: float) -> float:
    score=float(np.clip(score,-1,1)); p=1/(1+np.exp(-2.2*score)); return float(np.clip(p,.05,.95))

def classify_probability(probability_up: float, flat_band: float=.05) -> str:
    p=float(probability_up); return "UP" if p>=.5+flat_band else "DOWN" if p<=.5-flat_band else "FLAT"

class ProbabilityScorer:
    def __init__(self, horizon: int = 5):
        self.horizon = horizon
        self.model = _new_base_model()
        self.feature_cols = None
        self.test_accuracy = None
        self.calibration_used = False
        self.is_fitted = False

    def fit(self, df: pd.DataFrame, test_size: float = 0.3, calibrate: bool = True):
        data, feature_cols = build_features(df, self.horizon)
        self.feature_cols = feature_cols
        # برای آموزش، ردیف‌هایی که label ندارن (future_return نامعلومه، یعنی
        # `horizon` کندل آخر) باید کاملاً حذف بشن - وگرنه مدل روی لیبل غلط آموزش می‌بینه
        data = data.dropna(subset=feature_cols + ["label"])

        if len(data) < 50:
            raise ValueError("داده کافی برای آموزش مدل نیست (حداقل ۵۰ ردیف معتبر لازم است)")

        X = data[feature_cols]
        y = data["label"].astype(int)

        # تقسیم زمانی (نه تصادفی) - چون داده مالی ترتیب زمانی دارد و shuffle کردن
        # باعث نشت اطلاعات از آینده به گذشته می‌شود (لوکینگ فوروارد بایاس)
        split_idx = int(len(X) * (1 - test_size))

        # ⚠️ اصلاح Critical (بررسی خارجی دور سوم #4 - leakage در تقسیم train/test):
        # قبلاً train دقیقاً تا split_idx-1 می‌رفت. چون لیبل هر ردیف i از
        # close.shift(-horizon) می‌آید، آخرین `horizon` نمونه‌ی train لیبلی
        # داشتند که از *داخل* بازه‌ی test محاسبه شده بود - یعنی train/test
        # واقعاً مستقل نبودند. الان `horizon` نمونه‌ی آخر قبل از مرز test
        # "purge" (حذف) می‌شوند - نگاه کن به _purged_train_end.
        train_end = _purged_train_end(split_idx, self.horizon)
        X_train, X_test = X.iloc[:train_end], X.iloc[split_idx:]
        y_train, y_test = y.iloc[:train_end], y.iloc[split_idx:]

        if len(X_train) < 30:
            raise ValueError(
                "بعد از purge کردن (حذف horizon نمونه‌ی آخر train برای جلوگیری از نشت لیبل)، "
                f"داده کافی برای آموزش نمی‌ماند (فقط {len(X_train)} نمونه). horizon را کوچک‌تر کن "
                "یا test_size را کاهش بده یا داده‌ی بیشتری بده."
            )
        if y_train.nunique() < 2:
            raise ValueError("داده‌ی train (بعد از purge) فقط یک کلاس دارد - نمی‌شود مدل را fit کرد.")

        # ⚠️ اصلاح Critical (بررسی خارجی دور سوم #6 - Calibration واقعی، نه
        # فقط اندازه‌گیری‌اش): نگاه کن به docstring کامل _fit_calibrated_model.
        if calibrate:
            self.model, calibration_used, calibration_samples = _fit_calibrated_model(
                X_train, y_train, self.horizon,
            )
        else:
            # Backward-compatible raw mode for diagnostics/tests; production path uses scaling+calibration.
            self.model = LogisticRegression(max_iter=2000)
            self.model.fit(X_train, y_train)
            calibration_used, calibration_samples = False, 0

        self.calibration_used = calibration_used
        preds = self.model.predict(X_test)
        probs = self.model.predict_proba(X_test)[:, 1]
        self.test_accuracy = round(accuracy_score(y_test, preds), 3)
        self.is_fitted = True

        # --- اصلاح (بررسی خارجی #4): قبلاً فقط accuracy سنجیده می‌شد. accuracy
        # به‌تنهایی نشون نمی‌ده که آیا خودِ عدد probability_up واقعاً calibrated
        # هست یا نه (یعنی وقتی مدل میگه "70% احتمال صعود"، آیا واقعاً در ~70%
        # این موارد صعود اتفاق می‌افته؟). Brier score و log loss دو معیار
        # استاندارد calibration هستن (هرچی کمتر، بهتر؛ حدس تصادفی روی داده
        # متوازن معمولاً Brier~0.25 و log loss~0.69 می‌ده).
        try:
            brier = round(float(brier_score_loss(y_test, probs)), 4)
        except ValueError:
            brier = None
        try:
            logloss = round(float(log_loss(y_test, probs, labels=[0, 1])), 4)
        except ValueError:
            logloss = None

        self.test_brier_score = brier
        self.test_log_loss = logloss
        self.calibration_table = _calibration_table(y_test.to_numpy(), probs)

        note = (
            "اگه test_accuracy خیلی نزدیک baseline_accuracy باشه، یعنی مدل عملاً edge واقعی نداره. "
            "test_brier_score/test_log_loss نشون می‌دن خودِ عدد probability_up چقدر calibrated است "
            "(نه فقط جهت درست/غلط) - این یک split زمانی تنهاست، برای تخمین پایدارتر از "
            "walk_forward_validate() استفاده کن. "
        )
        if calibration_used:
            note += (
                f"مدل با Platt scaling (sigmoid) روی {calibration_samples} نمونه‌ی جداگانه "
                "(purge‌شده از inner-train) واقعاً calibrate شده - probability_up دیگر خروجی خام "
                "LogisticRegression نیست."
            )
        else:
            note += (
                "داده کافی برای یک لایه‌ی calibration جداگانه (purge‌شده) نبود؛ probability_up "
                "خروجی خام LogisticRegression است - با نمونه‌ی بیشتر دوباره fit کن تا calibration واقعی اعمال شود."
            )

        return {
            "test_accuracy": self.test_accuracy,
            "baseline_accuracy": round(max(y_test.mean(), 1 - y_test.mean()), 3),
            "test_brier_score": brier,
            "test_log_loss": logloss,
            "calibration_table": self.calibration_table,
            "calibration_used": calibration_used,
            "train_samples": len(X_train),
            "test_samples": len(X_test),
            "purged_samples": split_idx - train_end,
            "note": note,
        }

    def walk_forward_validate(self, df: pd.DataFrame, n_folds: int = 5, min_train_size: int = 100):
        """
        ⚠️ اصلاح (بررسی خارجی #3): یک split ثابت train/test (که fit() انجام
        می‌دهد) فقط *یک* نمونه از عملکرد out-of-sample است - ممکن است آن یک
        بازه‌ی زمانی خاص (مثلاً یک رژیم بازار خاص) تصادفاً خوب/بد به نظر برسد.

        این متد یک walk-forward validation با پنجره‌ی گسترش‌یابنده (expanding
        window) انجام می‌دهد: fold اول را روی داده‌ی [0:min_train_size] آموزش
        می‌دهد و روی بلوک بعدی تست می‌کند، fold دوم را روی [0:min_train_size+block]
        آموزش می‌دهد و روی بلوک بعد از آن تست می‌کند، و به همین ترتیب - هیچ
        foldای هرگز روی داده‌ای که هنوز اتفاق نیفتاده آموزش نمی‌بیند (بدون
        lookahead bias، برخلاف k-fold تصادفی معمولی که برای داده‌ی زمانی نامعتبر است).

        ⚠️⚠️ اصلاح دوم (بررسی خارجی دور سوم #4 - «Walk-forward هنوز purged
        نیست»): مثل fit()، هر fold هم دقیقاً همین مشکل leakage را داشت - چون
        train هر fold دقیقاً تا `start-1` می‌رفت و لیبل آخرین `horizon` نمونه‌ی
        آن از داخل بازه‌ی test همان fold می‌آمد. الان از همان `_purged_train_end`
        استفاده می‌شود تا `horizon` نمونه‌ی آخر هر train (قبل از شروع test آن
        fold) حذف شوند.

        خروجی شامل میانگین/انحراف‌معیار accuracy، brier، log loss در بین
        foldهاست - عدد میانگین به‌تنهایی گمراه‌کننده است اگه foldها خیلی
        پراکنده باشن (یعنی مدل فقط در بعضی رژیم‌های بازار خوب کار می‌کنه)،
        پس per_fold هم برگردونده می‌شه تا این پراکندگی دیده بشه.
        """
        data, feature_cols = build_features(df, self.horizon)
        data = data.dropna(subset=feature_cols + ["label"]).reset_index(drop=True)

        n = len(data)
        if n < min_train_size + 20:
            return {
                "status": "insufficient_data", "have": n, "need": min_train_size + 20,
                "note": "داده کافی برای walk-forward validation نیست.",
            }

        remaining = n - min_train_size
        fold_size = max(10, remaining // n_folds)

        fold_results = []
        start = min_train_size
        while start < n - 5:  # حداقل ۵ نمونه تست برای هر fold لازم است
            end = min(n, start + fold_size)
            # ⚠️ اصلاح leakage: به‌جای train=data.iloc[:start] (که آخرین
            # horizon نمونه‌اش به داخل test همین fold نگاه می‌کرد)، تا
            # train_end (=start-horizon، حداقل صفر) purge می‌کنیم.
            train_end = _purged_train_end(start, self.horizon)
            train = data.iloc[:train_end]
            test = data.iloc[start:end]
            if len(test) < 5 or len(train) < 20 or train["label"].nunique() < 2:
                start = end
                continue

            X_train, y_train = train[feature_cols], train["label"].astype(int)
            X_test, y_test = test[feature_cols], test["label"].astype(int)

            model = _new_base_model()
            model.fit(X_train, y_train)
            probs = model.predict_proba(X_test)[:, 1]
            preds = (probs >= 0.5).astype(int)

            fold_results.append({
                "train_size": len(train), "test_size": len(test),
                "purged_samples": start - train_end,
                "accuracy": round(float(accuracy_score(y_test, preds)), 3),
                "baseline_accuracy": round(float(max(y_test.mean(), 1 - y_test.mean())), 3),
                "brier_score": round(float(brier_score_loss(y_test, probs)), 4) if y_test.nunique() > 1 else None,
                "log_loss": round(float(log_loss(y_test, probs, labels=[0, 1])), 4) if y_test.nunique() > 1 else None,
            })
            start = end

        if not fold_results:
            return {"status": "insufficient_data", "note": "هیچ fold معتبری ساخته نشد."}

        accs = [f["accuracy"] for f in fold_results]
        baselines = [f["baseline_accuracy"] for f in fold_results]
        briers = [f["brier_score"] for f in fold_results if f["brier_score"] is not None]

        return {
            "status": "ok",
            "n_folds": len(fold_results),
            "mean_accuracy": round(float(np.mean(accs)), 3),
            "std_accuracy": round(float(np.std(accs)), 3),
            "mean_baseline_accuracy": round(float(np.mean(baselines)), 3),
            "mean_brier_score": round(float(np.mean(briers)), 4) if briers else None,
            "per_fold": fold_results,
            "note": (
                "این تخمین out-of-sample واقعی (walk-forward، بدون lookahead) است، نه train "
                "accuracy. اگه std_accuracy بزرگ باشه (پراکندگی بالا بین foldها)، یعنی عملکرد "
                "مدل خیلی به رژیم بازار بستگی داره و به میانگین به‌تنهایی اعتماد نکن."
            ),
        }

    def evaluate_final_test(self, final_test_df: pd.DataFrame) -> dict:
        """
        ⚠️ ارزیابی نهایی روی داده‌ای که *هرگز* در fit()/walk_forward_validate()
        استفاده نشده (نگاه کن به three_way_split بالای فایل). این متد را فقط
        *یک‌بار*، بعد از قطعی‌شدن همه‌ی تصمیمات (feature، horizon، هایپرپارامتر)
        صدا بزن. اگر بر اساس نتیجه‌ی این متد چیزی را عوض کنی و دوباره صدایش
        بزنی، final_test_df دیگر واقعاً "final" نیست - دقیقاً همان مشکلی که
        بررسی خارجی درباره‌ی journal holdout مطرح کرده بود (#7).

        ورودی باید همون داده‌ی خام OHLCV باشد (نه build_features شده) - از
        بخش سوم خروجی three_way_split بده.
        """
        if not self.is_fitted:
            raise RuntimeError("اول باید fit() صدا زده بشه")

        data, feature_cols = build_features(final_test_df, self.horizon)
        data = data.dropna(subset=feature_cols + ["label"])
        if len(data) < 5:
            raise ValueError("final_test_df بعد از حذف ردیف‌های ناقص خیلی کم است (حداقل ۵ ردیف لازم است)")

        X_test = data[feature_cols]
        y_test = data["label"].astype(int)
        probs = self.model.predict_proba(X_test)[:, 1]
        preds = self.model.predict(X_test)

        try:
            brier = round(float(brier_score_loss(y_test, probs)), 4)
        except ValueError:
            brier = None
        try:
            logloss = round(float(log_loss(y_test, probs, labels=[0, 1])), 4)
        except ValueError:
            logloss = None

        return {
            "final_test_accuracy": round(float(accuracy_score(y_test, preds)), 3),
            "final_test_baseline_accuracy": round(float(max(y_test.mean(), 1 - y_test.mean())), 3),
            "final_test_brier_score": brier,
            "final_test_log_loss": logloss,
            "final_test_samples": len(data),
            "note": (
                "این عدد از داده‌ای می‌آید که مدل نه در fit() نه در هیچ تصمیم tuning ای ندیده - "
                "صادقانه‌ترین تخمین عملکرد آینده است. اگه این عدد را دیدی و چیزی در مدل عوض کردی، "
                "دیگر این داده 'final' نیست؛ برای سنجش دوباره باید یک three_way_split با داده‌ی جدیدتر بسازی."
            ),
        }

    def score_latest(self, df: pd.DataFrame) -> dict:
        if not self.is_fitted:
            raise RuntimeError("اول باید fit() صدا زده بشه")

        data, _ = build_features(df, self.horizon)
        # برخلاف fit، اینجا فقط به فیچرهای معتبر نیاز داریم نه label - آخرین کندل
        # همیشه label/future_return نامعلوم داره (چون آینده‌اش هنوز نیومده) و نباید حذف بشه
        data = data.dropna(subset=self.feature_cols)
        latest = data[self.feature_cols].iloc[[-1]]
        prob_up = self.model.predict_proba(latest)[0][1]

        return {
            "probability_up": round(float(prob_up), 3),
            "probability_down": round(float(1 - prob_up), 3),
            "model_confidence_note": (
                f"دقت مدل روی داده تست: {self.test_accuracy}. "
                "این عدد فقط یک تخمین آماریه، نه پیش‌بینی قطعی."
            ),
        }


def _oos_execution_metrics(final_df: pd.DataFrame, p_long, p_exit, cost: float) -> dict:
    """Evaluate a non-overlapping, stateful long-only portfolio on locked OOS data.

    Older releases treated each horizon return as an independent trade. That is
    statistically/economically invalid because adjacent horizon returns overlap.
    The new evaluator uses the actual close series, opens only while flat, exits
    only while long, applies round-trip costs once per completed trade, and reports
    compounded equity/drawdown.
    """
    from portfolio_backtester import backtest_long_only
    # Compatibility path for callers that only supplied `future_return` in older
    # tests/utilities. Production model evaluation always supplies the actual
    # close series and therefore uses the event-driven path below. This fallback
    # is deliberately labelled non-portfolio-realistic so it cannot be mistaken
    # for a deployable economic backtest.
    if "close" not in final_df.columns:
        future = pd.to_numeric(final_df.get("future_return"), errors="coerce").to_numpy(dtype=float)
        pl = np.asarray(p_long, dtype=float) if p_long is not None else np.full(len(future), np.nan)
        pe = np.asarray(p_exit, dtype=float) if p_exit is not None else np.full(len(future), np.nan)
        n=min(len(future),len(pl),len(pe)); future,pl,pe=future[:n],pl[:n],pe[:n]
        actions=[]; rets=[]
        for r,a,b in zip(future,pl,pe):
            if not np.isfinite(r): continue
            if np.isfinite(a) and a>=0.5: actions.append("LONG"); rets.append(float(r-cost))
            elif np.isfinite(b) and b>=0.5: actions.append("EXIT_PROXY"); rets.append(float(-r-cost))
            else: actions.append("FLAT"); rets.append(0.0)
        arr=np.asarray(rets,dtype=float); trades=arr[np.array(actions)!="FLAT"] if len(arr) else arr
        return {"status":"ok","samples":int(len(arr)),"trades":int(len(trades)),"trade_rate":round(float(len(trades)/max(1,len(arr))),4),
                "mean_net_return_pct":round(float(arr.mean()*100),5) if len(arr) else 0.0,
                "trade_mean_net_return_pct":round(float(trades.mean()*100),5) if len(trades) else 0.0,
                "max_drawdown_pct":round(float((np.cumsum(arr)-np.maximum.accumulate(np.cumsum(arr))).min()*100),5) if len(arr) else 0.0,
                "profit_factor":None,"win_rate_pct":round(float((trades>0).mean()*100),3) if len(trades) else None,
                "bootstrap_mean_lower_pct":None,"bootstrap_mean_upper_pct":None,
                "actions":{a:int(actions.count(a)) for a in ("LONG","EXIT_PROXY","FLAT")},
                "oos_method":"legacy_future_return_proxy","portfolio_realistic":False,"overlap_allowed":True}
    max_holding = 1
    try:
        max_holding = int(max(1, int(final_df.attrs.get("horizon", 1))))
    except Exception:
        max_holding = 1
    out = backtest_long_only(final_df, p_long, p_exit, round_trip_cost=cost, max_holding_bars=max_holding)
    if out.get("status") != "ok":
        return out
    # Preserve the legacy bootstrap keys, but base them on independent completed
    # trades rather than overlapping row-level horizon returns.
    rets=np.array([float(x["net_return"]) for x in out.get("trades_detail",[])],dtype=float)
    if len(rets) >= 20:
        boot = block_bootstrap_returns(rets, n_iter=2000, block=max(2,min(10,len(rets))))
    else:
        boot={"status":"insufficient_data","n":int(len(rets))}
    out["bootstrap_mean_lower_pct"] = None if boot.get("status") != "ok" else round(float(boot["p05"]*100),6)
    out["bootstrap_mean_upper_pct"] = None if boot.get("status") != "ok" else round(float(boot["p95"]*100),6)
    out["oos_method"] = "event_driven_non_overlapping_long_only"
    out["overlap_allowed"] = False
    return out

def _build_drift_reference(train_X: pd.DataFrame) -> dict:
    """Compact persisted PSI reference derived only from training features."""
    ref = {}
    for col in train_X.columns:
        a = pd.to_numeric(train_X[col], errors="coerce").dropna()
        if len(a) < 20:
            continue
        n_bins = max(5, min(10, len(a) // 20))
        edges = np.unique(np.quantile(a, np.linspace(0, 1, n_bins + 1)))
        if len(edges) < 3:
            continue
        edges[0], edges[-1] = -np.inf, np.inf
        counts = np.histogram(a, bins=edges)[0].astype(float) + 1e-6
        probs = counts / counts.sum()
        serial_edges = [None if not np.isfinite(x) else float(x) for x in edges]
        ref[col] = {"edges": serial_edges, "baseline_probs": [float(x) for x in probs]}
    return ref


def _feature_drift_score(train_X: pd.DataFrame | None, recent_X: pd.DataFrame, *, reference: dict | None = None, min_recent_samples: int = 200) -> dict:
    """PSI-style drift detector with a hard minimum recent-window requirement."""
    if recent_X is None or recent_X.empty:
        return {"status": "unknown", "mean_psi": None, "features": {}, "reason": "empty_recent_window"}
    if len(recent_X) < int(min_recent_samples):
        return {"status": "unknown", "mean_psi": None, "features": {},
                "reason": f"insufficient_samples:{len(recent_X)}", "required_samples": int(min_recent_samples)}
    reference = reference or (_build_drift_reference(train_X) if train_X is not None and not train_X.empty else {})
    feature_scores = {}
    for col, spec in reference.items():
        if col not in recent_X.columns:
            continue
        b = pd.to_numeric(recent_X[col], errors="coerce").dropna()
        if len(b) < int(min_recent_samples):
            continue
        raw_edges = spec.get("edges", [])
        if not raw_edges or len(spec.get("baseline_probs", [])) != len(raw_edges) - 1:
            continue
        edges = np.asarray([-np.inf if x is None else (np.inf if x is None else x) for x in raw_edges], dtype=float)
        # Stored finite edges come as numbers; the first/last boundaries need to be infinite.
        edges[0], edges[-1] = -np.inf, np.inf
        base_probs = np.asarray(spec.get("baseline_probs", []), dtype=float)
        counts = np.histogram(b, bins=edges)[0].astype(float) + 1e-6
        probs = counts / counts.sum()
        feature_scores[col] = round(float(np.sum((probs-base_probs)*np.log(probs/base_probs))), 4)
    mean_psi = float(np.mean(list(feature_scores.values()))) if feature_scores else None
    status = "high" if mean_psi is not None and mean_psi >= 0.25 else "warning" if mean_psi is not None and mean_psi >= 0.10 else "ok" if mean_psi is not None else "unknown"
    return {"status": status, "mean_psi": None if mean_psi is None else round(mean_psi,4),
            "features": feature_scores, "recent_samples": int(len(recent_X)), "required_samples": int(min_recent_samples)}


def _dataset_fingerprint(df: pd.DataFrame, feature_cols: list[str], horizon: int) -> str:
    """Stable fingerprint of the exact normalized training frame used by a model."""
    cols = [c for c in ["date", *feature_cols, "future_return", "label", "profit_label"] if c in df.columns]
    norm = df[cols].copy()
    if "date" in norm.columns:
        norm["date"] = norm["date"].astype(str)
    blob = norm.to_csv(index=False, float_format="%.12g").encode("utf-8")
    return hashlib.sha256((f"horizon={int(horizon)}\n".encode() + blob)).hexdigest()[:32]


def _fit_binary_profit_model(data: pd.DataFrame, feature_cols: list[str], label_col: str,
                             latest_X: pd.DataFrame, final_n: int, horizon: int,
                             min_final_test: int):
    """Train one direction-aware profitability model and return OOS metadata."""
    labeled = data.dropna(subset=feature_cols + ["future_return", label_col]).reset_index(drop=True)
    if len(labeled) <= final_n:
        return None
    final_start = len(labeled) - final_n
    work_end = _purged_train_end(final_start, horizon)
    work = labeled.iloc[:work_end].reset_index(drop=True)
    final = labeled.iloc[final_start:].reset_index(drop=True)
    if len(work) < 60 or len(final) < min_final_test or work[label_col].nunique() < 2 or final[label_col].nunique() < 2:
        return None
    model, calibrated, calib_samples = _fit_calibrated_model(
        work[feature_cols], work[label_col].astype(int), horizon
    )
    p_latest = float(model.predict_proba(latest_X)[:, 1][0])
    p_final = model.predict_proba(final[feature_cols])[:, 1]
    y_final = final[label_col].astype(int)
    final_pred = (p_final >= 0.5).astype(int)
    y_np = y_final.to_numpy()
    return {
        "model": model,
        "probability": p_latest,
        "oos_accuracy": round(float(accuracy_score(y_final, final_pred)), 4),
        "oos_brier": round(float(brier_score_loss(y_final, p_final)), 6),
        "oos_ece": round(float(expected_calibration_error(y_np, p_final, bins=10)), 6),
        "oos_brier_skill_score": brier_skill_score(y_np, p_final),
        "calibrated": bool(calibrated),
        "calibration_samples": int(calib_samples),
        "oos_samples": int(len(final)),
        "train_samples": int(len(work)),
    }


def fit_live_calibrated(df: pd.DataFrame, horizon: int = 5, final_test_frac: float = 0.20,
                        min_final_test: int = 40, extra_features: pd.DataFrame | dict | None = None, cost_bps: float | None = None) -> dict:
    """Fit a deployable calibrated directional model plus separate long/short profitability models.

    The final test block is locked out of fitting/calibration. Crucially, profitability is
    direction-aware: LONG is profitable only when future return clears costs, while SHORT is
    profitable only when future return falls below the negative cost threshold.
    """
    data, feature_cols = build_features(df, horizon, extra_features=extra_features)
    labeled = data.dropna(subset=feature_cols + ["label"]).reset_index(drop=True)
    latest = data.dropna(subset=feature_cols).tail(1)
    if len(labeled) < 100 or latest.empty:
        raise ValueError("برای مدل احتمال deployable حداقل 100 نمونه برچسب‌دار لازم است")
    final_n = max(min_final_test, int(len(labeled) * final_test_frac))
    if len(labeled) - final_n < 60:
        raise ValueError("داده کافی برای train/calibration و final test باقی نمی‌ماند")

    final_start = len(labeled) - final_n
    work_end = _purged_train_end(final_start, horizon)
    work = labeled.iloc[:work_end].reset_index(drop=True)
    final = labeled.iloc[final_start:].reset_index(drop=True)
    X_work, y_work = work[feature_cols], work["label"].astype(int)
    X_final, y_final = final[feature_cols], final["label"].astype(int)
    if y_work.nunique() < 2 or y_final.nunique() < 2:
        raise ValueError("هر دو بخش train و final test باید هر دو کلاس UP/DOWN را داشته باشند")

    # Development-only walk-forward metrics are used for model/ensemble selection.
    # The locked final block is evaluated exactly once below and must not feed back
    # into horizon weighting or other tuning decisions.
    selection_scorer = ProbabilityScorer(horizon=horizon)
    wf = selection_scorer.walk_forward_validate(work, n_folds=5, min_train_size=max(30, min(100, len(work)//3)))
    model, calibrated, calib_samples = _fit_calibrated_model(X_work, y_work, horizon)
    final_probs = model.predict_proba(X_final)[:, 1]
    final_preds = (final_probs >= 0.5).astype(int)
    acc = float(accuracy_score(y_final, final_preds))
    baseline = float(max(y_final.mean(), 1-y_final.mean()))
    brier = float(brier_score_loss(y_final, final_probs))
    ll = float(log_loss(y_final, final_probs, labels=[0, 1]))
    calibration_rows = reliability_table(y_final.to_numpy(), final_probs, bins=10)
    ece = expected_calibration_error(y_final.to_numpy(), final_probs, bins=10)
    calibration_diag = calibration_diagnostics(y_final.to_numpy(), final_probs, bins=10, n_bootstrap=750)
    bss = brier_skill_score(y_final.to_numpy(), final_probs)
    latest_X = latest[feature_cols]
    p_up = float(model.predict_proba(latest_X)[:, 1][0])

    # Direction-aware profitability labels.
    cost = float(ROUND_TRIP_COST_BPS if cost_bps is None else cost_bps) / 10000.0
    data = data.copy()
    data["long_profit_label"] = np.where(
        data["future_return"].notna(), (data["future_return"] > cost).astype(float), np.nan
    )
    data["short_profit_label"] = np.where(
        data["future_return"].notna(), (data["future_return"] < -cost).astype(float), np.nan
    )
    long_meta = _fit_binary_profit_model(data, feature_cols, "long_profit_label", latest_X, final_n, horizon, min_final_test)
    # For spot portfolios, EXIT/SELL has the same economic counterfactual as avoiding a future loss,
    # but it is NOT the same action as opening a short. Keep the probability explicitly named.
    exit_meta = _fit_binary_profit_model(data, feature_cols, "short_profit_label", latest_X, final_n, horizon, min_final_test)
    short_meta = None

    p_long = long_meta["probability"] if long_meta else None
    p_exit = exit_meta["probability"] if exit_meta else None

    final_p_long = long_meta["model"].predict_proba(X_final)[:, 1] if long_meta else None
    final_p_exit = exit_meta["model"].predict_proba(X_final)[:, 1] if exit_meta else None
    final = final.copy()
    final.attrs["horizon"] = int(horizon)
    oos_execution = _oos_execution_metrics(final, final_p_long, final_p_exit, cost)

    # Expected return is estimated directionally from the work block only.
    up_returns = pd.to_numeric(work.loc[work["label"] == 1, "future_return"], errors="coerce").dropna()
    down_returns = pd.to_numeric(work.loc[work["label"] == 0, "future_return"], errors="coerce").dropna()
    expected_asset_return = None
    expected_long = None
    expected_short = None
    return_distribution = pd.to_numeric(work["future_return"], errors="coerce").dropna()
    return_quantiles = {f"p{q}": float(return_distribution.quantile(q/100.0)) for q in (10,25,50,75,90)} if len(return_distribution) >= 10 else {}
    if len(up_returns) >= 5 and len(down_returns) >= 5:
        up_mean=float(up_returns.mean()); down_mean=float(down_returns.mean())
        expected_asset_return=p_up*up_mean+(1.0-p_up)*down_mean
        expected_long=expected_asset_return-cost; expected_short=-expected_asset_return-cost
        # Conditional-return uncertainty: bootstrap the two conditional means
        rng=np.random.default_rng(20260818+horizon+len(work))
        boots=[]
        for _ in range(500):
            u=rng.choice(up_returns.to_numpy(),size=len(up_returns),replace=True).mean()
            d=rng.choice(down_returns.to_numpy(),size=len(down_returns),replace=True).mean()
            boots.append(p_up*u+(1-p_up)*d-cost)
        expected_long_lower=float(np.quantile(boots,0.05)); expected_long_upper=float(np.quantile(boots,0.95))
    else:
        expected_long_lower=expected_long_upper=None

    drift_reference = _build_drift_reference(X_work)
    drift = {"status": "unknown", "mean_psi": None, "features": {}, "reason": "live_inference_only", "reference_features": len(drift_reference)}
    method = "platt_calibrated_logistic" if calibrated else "logistic_uncalibrated"
    dataset_hash = _dataset_fingerprint(data, feature_cols, horizon)
    feature_schema_hash = hashlib.sha256("|".join(feature_cols).encode("utf-8")).hexdigest()[:32]

    # Preserve legacy `probability_profitable` as LONG profitability only for compatibility,
    # but expose explicit fields used by the decision engine.
    return {
        "probability_up": p_up,
        "probability_down": 1.0 - p_up,
        "probability_profitable": p_long,
        "probability_long_profitable": p_long,
        "probability_exit_profitable": p_exit,
        # Legacy compatibility; explicitly documented as EXIT probability, not short-open probability.
        "probability_short_profitable": None,
        "expected_net_return_pct": None if expected_long is None else round(expected_long * 100.0, 4),
        "expected_long_net_return_pct": None if expected_long is None else round(expected_long * 100.0, 4),
        # EXIT is a spot risk-management action, not a short-open trade.  The
        # directional model can estimate the expected asset return, but that is
        # not an honest "exit return".  Expose only an avoided-loss diagnostic:
        # positive values mean the expected asset return is negative.
        "expected_exit_avoided_loss_pct": None if expected_asset_return is None else round(max(0.0, -expected_asset_return) * 100.0, 4),
        "expected_exit_net_return_pct": None,
        "expected_short_net_return_pct": None,
        "expected_asset_return_pct": None if expected_asset_return is None else round(expected_asset_return * 100.0, 4),
        "expected_long_net_return_lower_pct": None if expected_long_lower is None else round(expected_long_lower*100.0,4),
        "expected_long_net_return_upper_pct": None if expected_long_upper is None else round(expected_long_upper*100.0,4),
        "oos_execution": oos_execution,
        "oos_strategy_mean_net_return_pct": oos_execution.get("trade_mean_net_return_pct") if oos_execution else None,
        "oos_strategy_lower_return_pct": oos_execution.get("bootstrap_mean_lower_pct") if oos_execution else None,
        "oos_strategy_max_drawdown_pct": oos_execution.get("max_drawdown_pct") if oos_execution else None,
        "oos_strategy_profit_factor": oos_execution.get("profit_factor") if oos_execution else None,
        "estimated_round_trip_cost_bps": float(ROUND_TRIP_COST_BPS if cost_bps is None else cost_bps),
        "profit_model_method": {
            "long": "platt_calibrated_logistic" if p_long is not None and long_meta["calibrated"] else "logistic_uncalibrated" if p_long is not None else "unavailable",
            "exit": "platt_calibrated_logistic" if p_exit is not None and exit_meta["calibrated"] else "logistic_uncalibrated" if p_exit is not None else "unavailable",
            "short": "unavailable",
        },
        "profit_oos_accuracy": None if long_meta is None else long_meta["oos_accuracy"],
        "long_profit_oos_accuracy": None if long_meta is None else long_meta["oos_accuracy"],
        "exit_profit_oos_accuracy": None if exit_meta is None else exit_meta["oos_accuracy"],
        "short_profit_oos_accuracy": None,
        "method": method,
        "calibrated": bool(calibrated),
        "fitted": True,
        "horizon": horizon,
        "feature_cols": feature_cols,
        "train_samples": len(X_work),
        "training_start": pd.to_datetime(work["date"], utc=True).min().isoformat(),
        "training_end": pd.to_datetime(work["date"], utc=True).max().isoformat(),
        "calibration_samples": calib_samples,
        "oos_samples": len(X_final),
        "purged_train_final_boundary": int(final_start - work_end),
        "oos_accuracy": round(acc, 4),
        "oos_baseline": round(baseline, 4),
        # Selection metrics are deliberately derived from walk-forward development
        # and never from the locked final test. This keeps downstream horizon
        # weighting from contaminating the final holdout.
        "selection_accuracy": round(float(wf.get("mean_accuracy", 0.5) or 0.5), 4),
        "selection_baseline_accuracy": round(float(wf.get("mean_baseline_accuracy", 0.5) or 0.5), 4),
        "selection_edge_vs_baseline": round(float((wf.get("mean_accuracy", 0.5) or 0.5) - (wf.get("mean_baseline_accuracy", 0.5) or 0.5)), 4),
        "selection_brier": round(float(wf.get("mean_brier_score", 0.25) if wf.get("mean_brier_score") is not None else 0.25), 5),
        "selection_auc": None if wf.get("mean_auc") is None else round(float(wf.get("mean_auc")), 5),
        "selection_brier_skill_score": None if wf.get("mean_brier_skill_score") is None else round(float(wf.get("mean_brier_skill_score")), 5),
        "oos_brier": round(brier, 5),
        "oos_calibration_table": calibration_rows,
        "oos_ece": round(ece, 5),
        "oos_mce": round(float(calibration_diag.get("mce")), 5) if calibration_diag.get("mce") is not None else None,
        "calibration_diagnostics": calibration_diag,
        "oos_brier_skill_score": None if bss is None else round(bss, 5),
        "return_quantiles": {k: round(v*100.0, 4) for k,v in return_quantiles.items()},
        "profit_model_oos": {
            "long": None if long_meta is None else {k: long_meta.get(k) for k in ("oos_samples","oos_accuracy","calibrated","calibration_samples","oos_ece","oos_brier","oos_brier_skill_score")},
            "exit": None if exit_meta is None else {k: exit_meta.get(k) for k in ("oos_samples","oos_accuracy","calibrated","calibration_samples","oos_ece","oos_brier","oos_brier_skill_score")},
            "short": {"status": "disabled_by_default", "reason": "SELL is not SHORT in spot/ETF mode"},
        },
        "oos_log_loss": round(ll, 5),
        "edge_vs_baseline": round(acc - baseline, 4),
        "drift": drift,
        "drift_reference": drift_reference,
        "dataset_hash": dataset_hash,
        "feature_schema_hash": feature_schema_hash,
        "warning": "Final test is reserved for evaluation; long/short profitability labels are direction-aware and cost-adjusted.",
        "_artifacts": {
            "direction": model,
            "long_profit": long_meta.get("model") if long_meta else None,
            "exit_profit": exit_meta.get("model") if exit_meta else None,
            "short_profit": None,
        },
    }



def probability_semantics(result: dict | None) -> dict:
    """Return an explicit, user-safe probability contract.

    P(up)/P(down) are directional probabilities; P(profit) is a separate
    cost-aware outcome probability. AI confidence and ensemble scores are never
    exposed here as a win probability.
    """
    r = result or {}
    out = {
        "probability_up": None,
        "probability_down": None,
        "probability_long_profitable": r.get("probability_long_profitable", r.get("probability_profitable")),
        "probability_exit_profitable": r.get("probability_exit_profitable"),
        "semantics": {
            "probability_up": "calibrated probability that the defined directional outcome is UP over the selected horizon",
            "probability_down": "1 - probability_up for the same directional label",
            "probability_long_profitable": "calibrated probability that a LONG trade clears modeled round-trip costs over the defined horizon",
            "probability_exit_profitable": "calibrated probability for the defined exit/avoid-loss label; not a short-entry win probability",
            "ensemble_directional_score": "directional consensus score; not a calibrated probability",
            "confidence_pct": "evidence/model confidence diagnostic; not a win probability",
        },
    }
    if r.get("probability_up") is not None:
        p = max(0.0, min(1.0, float(r["probability_up"])))
        out["probability_up"] = p
        out["probability_down"] = round(1.0 - p, 12)
    return out
