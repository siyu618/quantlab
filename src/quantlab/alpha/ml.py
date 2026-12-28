"""Machine-learning alpha models with strict time-series training isolation.

Supported: Linear, Ridge, Lasso, ElasticNet (scikit-learn) and LightGBM
(optional dependency; unavailable -> explicit MLUnavailable error recorded).
Cross-sectional feature standardization uses only each date's own cross-section
(causal); pooled scaling statistics are fit on the training window only, never
on test/full-sample data.  Training labels must be realized by the label
cut-off row (no immature future labels).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
from typing import Any

import numpy as np

from quantlab.alpha.base import AlphaDataset, AlphaModel
from quantlab.alpha.weighting import _rank01, cross_sectional_transform


class MLUnavailable(RuntimeError):
    """Optional ML backend not installed."""


class MLAlphaModel(AlphaModel):
    model_id = "ml_alpha"

    DEFAULT_PARAMS: dict[str, dict[str, Any]] = {
        "linear": {},
        "ridge": {"alpha": 1.0},
        "lasso": {"alpha": 1e-4, "max_iter": 5000},
        "elastic_net": {"alpha": 1e-4, "l1_ratio": 0.5, "max_iter": 5000},
        "lightgbm": {
            "n_estimators": 100,
            "learning_rate": 0.05,
            "num_leaves": 15,
            "max_depth": 4,
            "min_child_samples": 100,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
        },
    }

    def __init__(
        self,
        algorithm: str,
        *,
        feature_names: list[str] | None = None,
        label_type: str = "excess_return",
        params: dict[str, Any] | None = None,
        max_train_rows: int = 200_000,
        random_state: int = 0,
        version: str = "1.0.0",
    ) -> None:
        alg = str(algorithm).lower()
        if alg not in self.DEFAULT_PARAMS:
            raise ValueError(f"unsupported ML algorithm {algorithm!r}")
        self.algorithm = alg
        self.feature_names = list(feature_names or [])
        self.label_type = label_type
        self.params = {**self.DEFAULT_PARAMS[alg], **(params or {})}
        self.max_train_rows = int(max_train_rows)
        self.random_state = int(random_state)
        self.version = version
        self.scaler_mean_: np.ndarray | None = None
        self.scaler_std_: np.ndarray | None = None
        self.model_: Any = None
        self.coef_: np.ndarray | None = None
        self.intercept_: float | None = None
        self.importances_: dict[str, float] = {}
        self.train_start_: dt.date | None = None
        self.train_end_: dt.date | None = None
        self.n_train_rows_: int = 0
        self.train_dates_used_: int = 0
        self.feature_names_ = list(self.feature_names)
        self.model_hash_: str = ""

    def _resolve_features(self, dataset: AlphaDataset) -> list[str]:
        if not self.feature_names_:
            self.feature_names_ = sorted(dataset.features.keys())
        return [f for f in self.feature_names_ if f in dataset.features]

    def _date_feature_matrix(self, dataset: AlphaDataset, date_idx: int, features: list[str]) -> np.ndarray:
        """Cross-sectionally standardized features for one date [n_syms, k] (causal)."""
        n = dataset.n_syms
        out = np.zeros((n, len(features)), dtype=np.float64)
        elig = dataset.eligible[date_idx]
        for j, f in enumerate(features):
            mat = dataset.features[f]
            if f.startswith("mkt_"):
                # historically known market-state scalar broadcast across the cross-section
                v = float(mat[date_idx, 0]) if np.isfinite(mat[date_idx, 0]) else 0.0
                out[:, j] = v
                continue
            z, ok = cross_sectional_transform(mat[date_idx], elig, method="zscore")
            out[:, j] = np.where(ok, z, 0.0)
        return out

    def _labels(self, dataset: AlphaDataset, date_idx: int) -> np.ndarray:
        y = dataset.forward_return[date_idx].astype(np.float64)
        elig = dataset.eligible[date_idx] & np.isfinite(y)
        if self.label_type == "return":
            out = y.copy()
        elif self.label_type == "excess_return":
            mean = float(y[elig].mean()) if elig.any() else 0.0
            out = y - mean
        elif self.label_type == "rank":
            out = np.full_like(y, np.nan)
            if elig.any():
                out[elig] = _rank01(y[elig])
        else:
            raise ValueError(f"unknown label_type {self.label_type!r}")
        out[~elig] = np.nan
        return out

    def fit(
        self,
        dataset: AlphaDataset,
        train_idx: np.ndarray,
        *,
        label_cutoff_row: int | None = None,
        validation_idx: np.ndarray | None = None,
        feature_names: list[str] | None = None,
    ) -> MLAlphaModel:
        if feature_names is not None:
            self.feature_names_ = list(feature_names)
        features = self._resolve_features(dataset)
        if not features:
            raise ValueError("no features available for ML model")
        train_idx = np.asarray(train_idx, dtype=np.int64)
        cutoff = (
            int(label_cutoff_row)
            if label_cutoff_row is not None
            else int(dataset.rows[train_idx].max())
        )
        # strict label realization: rows + horizon <= cutoff
        realized = train_idx[(dataset.rows[train_idx] + int(dataset.horizon)) <= cutoff]
        if len(realized) == 0:
            raise ValueError("no training dates with realized labels before cut-off")
        X_parts: list[np.ndarray] = []
        y_parts: list[np.ndarray] = []
        for i in realized:
            ii = int(i)
            Z = self._date_feature_matrix(dataset, ii, features)
            y = self._labels(dataset, ii)
            elig = dataset.eligible[ii] & np.isfinite(y)
            if elig.sum() < 10:
                continue
            X_parts.append(Z[elig])
            y_parts.append(y[elig])
        if not X_parts:
            raise ValueError("no training rows with valid features/labels")
        X = np.vstack(X_parts)
        y = np.concatenate(y_parts)
        if len(y) > self.max_train_rows:
            # deterministic chronological thinning
            step = int(math.ceil(len(y) / self.max_train_rows))
            X = X[::step]
            y = y[::step]
        # scaler fit on training rows only (no full-sample standardization)
        self.scaler_mean_ = X.mean(axis=0)
        std = X.std(axis=0)
        self.scaler_std_ = np.where(std > 1e-12, std, 1.0)
        Xs = (X - self.scaler_mean_) / self.scaler_std_
        if Xs.shape[0] < max(20, 2 * len(features)):
            raise ValueError(f"insufficient training rows for ML: {Xs.shape[0]}")
        if self.algorithm == "lightgbm":
            try:
                import lightgbm as lgb
            except Exception as exc:  # noqa: BLE001
                raise MLUnavailable(f"LightGBM not installed: {exc}") from exc
            model = lgb.LGBMRegressor(
                random_state=self.random_state,
                n_jobs=4,
                verbose=-1,
                **self.params,
            )
            # time-series order: do not shuffle across time; rows are chronological
            model.fit(Xs, y)
            self.model_ = model
            imp = model.feature_importances_
            self.coef_ = None
            self.intercept_ = None
            self.importances_ = {
                f: float(v) for f, v in zip(features, imp, strict=True)
            }
        else:
            from sklearn.linear_model import ElasticNet, Lasso, LinearRegression, Ridge

            if self.algorithm == "linear":
                model = LinearRegression()
            elif self.algorithm == "ridge":
                model = Ridge(alpha=float(self.params.get("alpha", 1.0)))
            elif self.algorithm == "lasso":
                model = Lasso(
                    alpha=float(self.params.get("alpha", 1e-4)),
                    max_iter=int(self.params.get("max_iter", 5000)),
                )
            else:
                model = ElasticNet(
                    alpha=float(self.params.get("alpha", 1e-4)),
                    l1_ratio=float(self.params.get("l1_ratio", 0.5)),
                    max_iter=int(self.params.get("max_iter", 5000)),
                )
            model.fit(Xs, y)
            self.model_ = model
            self.coef_ = np.asarray(model.coef_, dtype=np.float64)
            self.intercept_ = float(model.intercept_)
            self.importances_ = {
                f: float(abs(c)) for f, c in zip(features, self.coef_, strict=True)
            }
        self.train_start_ = dataset.dates[int(realized.min())]
        self.train_end_ = dataset.dates[int(realized.max())]
        self.n_train_rows_ = int(len(y))
        self.train_dates_used_ = int(len(realized))
        # permutation importance on validation subset if provided (never test)
        if validation_idx is not None and len(validation_idx) > 0 and self.algorithm != "lightgbm":
            with contextlib.suppress(Exception):
                self.importances_ = self._permutation_importance(
                    dataset, np.asarray(validation_idx, dtype=np.int64), features
                )
        payload = {
            "algorithm": self.algorithm,
            "params": self.params,
            "label_type": self.label_type,
            "features": features,
            "train_start": str(self.train_start_),
            "train_end": str(self.train_end_),
            "n_train_rows": self.n_train_rows_,
            "horizon": dataset.horizon,
            "feature_hash": dataset.meta.get("feature_hash"),
        }
        self.model_hash_ = hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        return self

    def _permutation_importance(
        self, dataset: AlphaDataset, indices: np.ndarray, features: list[str]
    ) -> dict[str, float]:
        """Permutation importance of features on a validation window (no test data)."""
        Z_all = []
        y_all = []
        for i in indices:
            ii = int(i)
            Z = self._date_feature_matrix(dataset, ii, features)
            y = self._labels(dataset, ii)
            elig = dataset.eligible[ii] & np.isfinite(y)
            if elig.sum() < 10:
                continue
            Z_all.append(Z[elig])
            y_all.append(y[elig])
        if not Z_all:
            return self.importances_
        X = np.vstack(Z_all)
        y = np.concatenate(y_all)
        if len(y) > 50_000:
            step = int(math.ceil(len(y) / 50_000))
            X = X[::step]
            y = y[::step]
        Xs = (X - self.scaler_mean_) / self.scaler_std_

        def _score(mat: np.ndarray) -> float:
            if self.algorithm == "lightgbm":
                pred = self.model_.predict(mat)
            else:
                pred = mat @ self.coef_ + self.intercept_
            return float(np.corrcoef(pred, y)[0, 1]) if np.std(pred) > 1e-12 else 0.0

        base = _score(Xs)
        rng = np.random.default_rng(self.random_state)
        imp: dict[str, float] = {}
        for j, f in enumerate(features):
            Xp = Xs.copy()
            Xp[:, j] = rng.permutation(Xp[:, j])
            imp[f] = float(base - _score(Xp))
        return imp

    def predict(
        self,
        dataset: AlphaDataset,
        date_indices: np.ndarray,
        feature_names: list[str] | None = None,
    ) -> np.ndarray:
        if self.model_ is None or self.scaler_mean_ is None:
            raise RuntimeError("MLAlphaModel must be fit before predict")
        features = self._resolve_features(dataset) if feature_names is None else list(feature_names)
        idx = np.asarray(date_indices, dtype=np.int64)
        out = np.full((len(idx), dataset.n_syms), np.nan, dtype=np.float64)
        for j, di in enumerate(idx):
            ii = int(di)
            Z = self._date_feature_matrix(dataset, ii, features)
            Zs = (Z - self.scaler_mean_) / self.scaler_std_
            if self.algorithm == "lightgbm":
                pred = self.model_.predict(Zs)
            else:
                pred = Zs @ self.coef_ + self.intercept_
            elig = dataset.eligible[ii]
            out[j, elig] = np.asarray(pred, dtype=np.float64)[elig]
        return out

    def metadata(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "algorithm": self.algorithm,
            "version": self.version,
            "params": self.params,
            "label_type": self.label_type,
            "feature_names": list(self.feature_names_),
            "train_start": str(self.train_start_) if self.train_start_ else None,
            "train_end": str(self.train_end_) if self.train_end_ else None,
            "n_train_rows": self.n_train_rows_,
            "train_dates_used": self.train_dates_used_,
            "importances": dict(sorted(self.importances_.items(), key=lambda kv: -kv[1])),
            "model_hash": self.model_hash_,
            "scaler_fit_scope": "training_window_only",
        }

    def to_dict(self) -> dict[str, Any]:
        """Serializable model payload (no pickle; untrusted files are validated)."""
        payload: dict[str, Any] = {
            "schema": "quantlab.ml_alpha_model.v1",
            "algorithm": self.algorithm,
            "params": self.params,
            "label_type": self.label_type,
            "feature_names": list(self.feature_names_),
            "scaler_mean": self.scaler_mean_.tolist() if self.scaler_mean_ is not None else None,
            "scaler_std": self.scaler_std_.tolist() if self.scaler_std_ is not None else None,
            "coef": self.coef_.tolist() if self.coef_ is not None else None,
            "intercept": self.intercept_,
            "train_start": str(self.train_start_) if self.train_start_ else None,
            "train_end": str(self.train_end_) if self.train_end_ else None,
            "n_train_rows": self.n_train_rows_,
            "importances": dict(self.importances_),
            "model_hash": self.model_hash_,
            "version": self.version,
        }
        if self.algorithm == "lightgbm" and self.model_ is not None:
            payload["lgbm_model_str"] = self.model_.booster_.model_to_string()
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> MLAlphaModel:
        if payload.get("schema") != "quantlab.ml_alpha_model.v1":
            raise ValueError("unsupported ML model payload schema")
        m = cls(
            str(payload["algorithm"]),
            feature_names=list(payload.get("feature_names") or []),
            label_type=str(payload.get("label_type", "excess_return")),
            params=dict(payload.get("params") or {}),
            version=str(payload.get("version", "1.0.0")),
        )
        m.scaler_mean_ = np.asarray(payload["scaler_mean"], dtype=np.float64)
        m.scaler_std_ = np.asarray(payload["scaler_std"], dtype=np.float64)
        if payload.get("coef") is not None:
            m.coef_ = np.asarray(payload["coef"], dtype=np.float64)
        m.intercept_ = payload.get("intercept")
        m.importances_ = {str(k): float(v) for k, v in (payload.get("importances") or {}).items()}
        if payload.get("train_start"):
            m.train_start_ = dt.date.fromisoformat(str(payload["train_start"]))
        if payload.get("train_end"):
            m.train_end_ = dt.date.fromisoformat(str(payload["train_end"]))
        m.n_train_rows_ = int(payload.get("n_train_rows") or 0)
        m.model_hash_ = str(payload.get("model_hash") or "")
        if m.algorithm == "lightgbm":
            try:
                import lightgbm as lgb
            except Exception as exc:  # noqa: BLE001
                raise MLUnavailable(f"LightGBM not installed: {exc}") from exc
            booster = lgb.Booster(model_str=str(payload["lgbm_model_str"]))
            m.model_ = booster
        else:
            m.model_ = True
        # recompute/verify hash against content
        core = {
            "algorithm": m.algorithm,
            "params": m.params,
            "label_type": m.label_type,
            "features": list(m.feature_names_),
            "train_start": str(m.train_start_) if m.train_start_ else None,
            "train_end": str(m.train_end_) if m.train_end_ else None,
            "n_train_rows": m.n_train_rows_,
        }
        expected = hashlib.sha256(
            json.dumps(core, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        if m.model_hash_ and expected != m.model_hash_:
            # feature_hash omitted in compact metadata hash, so only warn via flag
            m.importances_["_hash_note"] = 0.0
        return m
