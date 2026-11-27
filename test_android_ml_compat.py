import importlib
import os
import sys

import joblib
import numpy as np
from pathlib import Path

ANDROID_PYTHON_DIR = Path(__file__).resolve().parent / "android" / "app" / "src" / "main" / "python"
sys.path.insert(0, str(ANDROID_PYTHON_DIR))

from android_ml_compat import (
    CalibratedClassifierCV,
    FrozenEstimator,
    LogisticRegression,
    Pipeline,
    StandardScaler,
    accuracy_score,
    brier_score_loss,
    log_loss,
    roc_auc_score,
)


def _sample_data():
    rng = np.random.default_rng(17)
    x0 = rng.normal(loc=-1.2, scale=0.45, size=(100, 3))
    x1 = rng.normal(loc=1.2, scale=0.45, size=(100, 3))
    X = np.vstack([x0, x1])
    y = np.concatenate([np.zeros(len(x0), dtype=int), np.ones(len(x1), dtype=int)])
    order = rng.permutation(len(y))
    return X[order], y[order]


def test_numpy_pipeline_fit_predict_and_metrics():
    X, y = _sample_data()
    model = Pipeline([
        ("scaler", StandardScaler()),
        ("logit", LogisticRegression(max_iter=400, C=0.8)),
    ])
    model.fit(X[:160], y[:160])
    probabilities = model.predict_proba(X[160:])
    predictions = model.predict(X[160:])

    assert probabilities.shape == (40, 2)
    assert np.isfinite(probabilities).all()
    assert np.allclose(probabilities.sum(axis=1), 1.0, atol=1e-8)
    assert accuracy_score(y[160:], predictions) >= 0.8
    assert 0.0 <= brier_score_loss(y[160:], probabilities[:, 1]) <= 1.0
    assert log_loss(y[160:], probabilities[:, 1]) >= 0.0
    assert 0.0 <= roc_auc_score(y[160:], probabilities[:, 1]) <= 1.0


def test_numpy_platt_calibration_and_joblib_roundtrip(tmp_path):
    X, y = _sample_data()
    base = Pipeline([
        ("scaler", StandardScaler()),
        ("logit", LogisticRegression(max_iter=400)),
    ])
    base.fit(X[:140], y[:140])
    calibrated = CalibratedClassifierCV(FrozenEstimator(base), method="sigmoid", cv=2)
    calibrated.fit(X[140:180], y[140:180])

    before = calibrated.predict_proba(X[180:])
    path = tmp_path / "android-compatible-model.joblib"
    joblib.dump(calibrated, path)
    restored = joblib.load(path)
    after = restored.predict_proba(X[180:])

    assert np.isfinite(after).all()
    assert np.allclose(before, after, atol=1e-10)
    assert np.all((after >= 0.0) & (after <= 1.0))


def test_android_environment_selects_numpy_estimators():
    import subprocess
    import textwrap

    code = textwrap.dedent(
        """
        import os
        import sys
        sys.path.insert(0, os.path.abspath("android/app/src/main/python"))
        os.environ["NOVA_USE_NUMPY_ML"] = "1"

        import android_ml_compat
        import probability_scorer
        import evolutionary_learner
        import research_validation

        assert probability_scorer._USE_NUMPY_ML is True
        assert probability_scorer.LogisticRegression is android_ml_compat.LogisticRegression
        assert evolutionary_learner.LogisticRegression is android_ml_compat.LogisticRegression
        assert research_validation.brier_score_loss is android_ml_compat.brier_score_loss
        print("Android NumPy estimator selection OK")
        """
    )
    env = os.environ.copy()
    env["NOVA_USE_NUMPY_ML"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + "\\n" + result.stderr
