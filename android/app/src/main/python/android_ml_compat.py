"""NumPy-only scikit-learn compatibility layer for the Android build.

The desktop application continues to use scikit-learn when available. On
Android, Chaquopy may not have wheels for SciPy/scikit-learn, so NOVA uses
these small estimators with the same subset of the estimator API used by
probability_scorer and evolutionary_learner.

This is a compatibility fallback, not a claim of bit-for-bit parity with
scikit-learn. The time-ordered split and holdout/calibration logic remains in
the calling modules.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Any

import numpy as np


def _array(value: Any, *, dtype=float) -> np.ndarray:
    if hasattr(value, "to_numpy"):
        value = value.to_numpy()
    result = np.asarray(value, dtype=dtype)
    if result.ndim == 1:
        result = result.reshape(-1, 1)
    if result.ndim != 2:
        raise ValueError("Expected a 2-D feature matrix")
    return np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)


def _sigmoid(value: np.ndarray) -> np.ndarray:
    value = np.clip(np.asarray(value, dtype=float), -35.0, 35.0)
    return 1.0 / (1.0 + np.exp(-value))


class StandardScaler:
    def fit(self, X, y=None):
        values = _array(X)
        if len(values) == 0:
            raise ValueError("Cannot fit StandardScaler on an empty matrix")
        self.mean_ = values.mean(axis=0)
        scale = values.std(axis=0)
        self.scale_ = np.where(scale > 1e-12, scale, 1.0)
        self.n_features_in_ = int(values.shape[1])
        return self

    def transform(self, X):
        values = _array(X)
        if values.shape[1] != self.n_features_in_:
            raise ValueError("Feature count does not match fitted StandardScaler")
        return (values - self.mean_) / self.scale_

    def fit_transform(self, X, y=None):
        return self.fit(X, y).transform(X)


class LogisticRegression:
    """Binary logistic regression trained with damped Newton/IRLS updates."""

    def __init__(
        self,
        max_iter: int = 1000,
        C: float = 1.0,
        class_weight=None,
        solver: str | None = None,
        **kwargs,
    ):
        self.max_iter = max(1, int(max_iter))
        self.C = max(1e-8, float(C))
        self.class_weight = class_weight
        self.solver = solver
        self.coef_ = None
        self.intercept_ = None
        self.classes_ = None

    def fit(self, X, y, sample_weight=None):
        values = _array(X)
        labels = np.asarray(y, dtype=int).reshape(-1)
        if len(values) != len(labels) or len(labels) < 2:
            raise ValueError("X/y size mismatch or not enough samples")
        classes = np.unique(labels)
        if len(classes) != 2:
            raise ValueError("Binary LogisticRegression requires exactly two classes")
        self.classes_ = classes
        target = (labels == classes[1]).astype(float)
        n, feature_count = values.shape

        weights = np.ones(n, dtype=float)
        if sample_weight is not None:
            sw = np.asarray(sample_weight, dtype=float).reshape(-1)
            if len(sw) != n or not np.all(np.isfinite(sw)) or np.any(sw < 0):
                raise ValueError("Invalid sample_weight")
            weights *= sw
        if self.class_weight == "balanced":
            counts = np.bincount(target.astype(int), minlength=2).astype(float)
            class_factors = np.array([
                n / (2.0 * max(1.0, counts[0])),
                n / (2.0 * max(1.0, counts[1])),
            ])
            weights *= class_factors[target.astype(int)]
        weight_sum = float(weights.sum())
        if weight_sum <= 0:
            raise ValueError("All sample weights are zero")
        weights /= float(weights.mean())

        design = np.column_stack([np.ones(n, dtype=float), values])
        beta = np.zeros(feature_count + 1, dtype=float)
        prevalence = float(np.clip(np.average(target, weights=weights), 1e-5, 1 - 1e-5))
        beta[0] = np.log(prevalence / (1.0 - prevalence))

        # L2 regularization is scaled by sample count, as in common logistic
        # regression objectives. The intercept is deliberately not penalized.
        ridge = 1.0 / (self.C * max(1.0, float(n)))
        penalty = np.eye(feature_count + 1, dtype=float) * ridge
        penalty[0, 0] = 0.0

        for _ in range(self.max_iter):
            probability = _sigmoid(design @ beta)
            error = (probability - target) * weights
            gradient = (design.T @ error) / max(1.0, weight_sum) + penalty @ beta
            variance_weight = weights * probability * (1.0 - probability)
            hessian = (design.T @ (design * variance_weight[:, None])) / max(1.0, weight_sum)
            hessian += penalty
            hessian.flat[:: hessian.shape[0] + 1] += 1e-9
            try:
                step = np.linalg.solve(hessian, gradient)
            except np.linalg.LinAlgError:
                step = np.linalg.lstsq(hessian, gradient, rcond=None)[0]
            if not np.all(np.isfinite(step)):
                break
            # Damping prevents oversized updates on near-separated samples.
            step_norm = float(np.linalg.norm(step))
            if step_norm > 5.0:
                step *= 5.0 / step_norm
            beta -= step
            if float(np.linalg.norm(step)) < 1e-7:
                break

        self.intercept_ = np.asarray([float(beta[0])], dtype=float)
        self.coef_ = np.asarray(beta[1:], dtype=float).reshape(1, -1)
        self.n_features_in_ = int(feature_count)
        return self

    def decision_function(self, X):
        values = _array(X)
        if values.shape[1] != self.n_features_in_:
            raise ValueError("Feature count does not match fitted LogisticRegression")
        return values @ self.coef_[0] + float(self.intercept_[0])

    def predict_proba(self, X):
        positive = _sigmoid(self.decision_function(X))
        return np.column_stack([1.0 - positive, positive])

    def predict(self, X):
        positive = self.predict_proba(X)[:, 1]
        return self.classes_[(positive >= 0.5).astype(int)]


class Pipeline:
    """Small subset of sklearn.pipeline.Pipeline used by NOVA."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.named_steps = OrderedDict(self.steps)
        if not self.steps:
            raise ValueError("Pipeline requires at least one step")

    def fit(self, X, y, **fit_params):
        values = X
        for _, transformer in self.steps[:-1]:
            transformer.fit(values, y)
            values = transformer.transform(values)
        final_name, estimator = self.steps[-1]
        estimator.fit(values, y, **fit_params)
        self._final_name = final_name
        return self

    def _transform(self, X):
        values = X
        for _, transformer in self.steps[:-1]:
            values = transformer.transform(values)
        return values

    def predict(self, X):
        return self.steps[-1][1].predict(self._transform(X))

    def predict_proba(self, X):
        return self.steps[-1][1].predict_proba(self._transform(X))


class FrozenEstimator:
    """Compatibility wrapper matching sklearn's FrozenEstimator constructor."""

    def __init__(self, estimator):
        self.estimator = estimator


class CalibratedClassifierCV:
    """Platt sigmoid calibration over an already-fitted binary estimator."""

    def __init__(self, estimator, method: str = "sigmoid", cv="prefit", **kwargs):
        if method != "sigmoid":
            raise ValueError("Android fallback currently supports sigmoid calibration only")
        self.estimator = estimator
        self.method = method
        self.cv = cv
        self.calibration_model = None

    def fit(self, X, y):
        base = self.estimator.estimator if isinstance(self.estimator, FrozenEstimator) else self.estimator
        raw = np.asarray(base.predict_proba(X)[:, 1], dtype=float)
        raw = np.clip(raw, 1e-6, 1.0 - 1e-6)
        logits = np.log(raw / (1.0 - raw)).reshape(-1, 1)
        self.calibration_model = LogisticRegression(max_iter=1000, C=100.0)
        self.calibration_model.fit(logits, y)
        self.base_estimator_ = base
        self.classes_ = self.calibration_model.classes_
        return self

    def predict_proba(self, X):
        if self.calibration_model is None:
            raise RuntimeError("CalibratedClassifierCV must be fitted before prediction")
        raw = np.asarray(self.base_estimator_.predict_proba(X)[:, 1], dtype=float)
        raw = np.clip(raw, 1e-6, 1.0 - 1e-6)
        logits = np.log(raw / (1.0 - raw)).reshape(-1, 1)
        return self.calibration_model.predict_proba(logits)

    def predict(self, X):
        probs = self.predict_proba(X)[:, 1]
        return self.classes_[(probs >= 0.5).astype(int)]


def accuracy_score(y_true, y_pred) -> float:
    y = np.asarray(y_true).reshape(-1)
    pred = np.asarray(y_pred).reshape(-1)
    if len(y) == 0 or len(y) != len(pred):
        raise ValueError("accuracy_score requires equally-sized non-empty inputs")
    return float(np.mean(y == pred))


def brier_score_loss(y_true, y_prob) -> float:
    y = np.asarray(y_true, dtype=float).reshape(-1)
    p = np.asarray(y_prob, dtype=float).reshape(-1)
    if len(y) == 0 or len(y) != len(p):
        raise ValueError("brier_score_loss requires equally-sized non-empty inputs")
    return float(np.mean((y - p) ** 2))


def log_loss(y_true, y_prob, labels=None) -> float:
    y = np.asarray(y_true, dtype=int).reshape(-1)
    p = np.asarray(y_prob, dtype=float).reshape(-1)
    if len(y) == 0 or len(y) != len(p):
        raise ValueError("log_loss requires equally-sized non-empty inputs")
    p = np.clip(p, 1e-15, 1.0 - 1e-15)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def roc_auc_score(y_true, y_score) -> float:
    y = np.asarray(y_true, dtype=int).reshape(-1)
    score = np.asarray(y_score, dtype=float).reshape(-1)
    if len(y) == 0 or len(y) != len(score) or len(np.unique(y)) != 2:
        raise ValueError("roc_auc_score requires both classes and equally-sized inputs")
    order = np.argsort(score, kind="mergesort")
    sorted_scores = score[order]
    ranks = np.empty(len(score), dtype=float)
    i = 0
    while i < len(score):
        j = i + 1
        while j < len(score) and sorted_scores[j] == sorted_scores[i]:
            j += 1
        # Average one-based ranks give the same tie behavior as the
        # Mann-Whitney definition of ROC AUC.
        ranks[order[i:j]] = (i + 1 + j) / 2.0
        i = j
    positives = int(np.sum(y == 1))
    negatives = int(np.sum(y == 0))
    positive_rank_sum = float(ranks[y == 1].sum())
    return float((positive_rank_sum - positives * (positives + 1) / 2.0) / (positives * negatives))
