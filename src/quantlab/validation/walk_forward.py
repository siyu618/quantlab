"""Unified walk-forward training/prediction with purge, embargo and stitching.

Each window independently fits:
1. data-quality check (universe coverage),
2. factor selection + direction + clustering (training/validation only, labels
   realized before ``label_cutoff_row``),
3. preprocessing/scaler and combiner/ML model (training only),
4. validation-based parameter choice (nested / explicit grid),
5. freeze, then predict the held-out test window.

Predictions from all test windows are stitched into one score panel and the
test periods are evaluated with **one continuous portfolio backtest** so cash
and holdings carry across window boundaries (capital is never reset per
window).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from quantlab.alpha.base import AlphaDataset, FactorSelectorConfig
from quantlab.alpha.combination import COMBINER_REGISTRY
from quantlab.alpha.evaluation import evaluate_scores
from quantlab.alpha.ml import MLAlphaModel
from quantlab.alpha.selection import FactorSelector
from quantlab.validation.purged_split import WalkForwardSplit, make_walk_forward_splits


@dataclass
class WindowResult:
    window_id: int
    split: dict[str, Any]
    n_train_dates: int
    n_valid_dates: int
    n_test_dates: int
    selected_factors: list[str]
    directions: dict[str, int]
    weights: dict[str, float]
    importances: dict[str, float]
    parameters: dict[str, Any]
    data_quality: dict[str, Any]
    test_evaluation: dict[str, Any]
    feature_importance_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "split": self.split,
            "n_train_dates": self.n_train_dates,
            "n_valid_dates": self.n_valid_dates,
            "n_test_dates": self.n_test_dates,
            "selected_factors": self.selected_factors,
            "directions": self.directions,
            "weights": self.weights,
            "importances": self.importances,
            "parameters": self.parameters,
            "data_quality": self.data_quality,
            "test_evaluation": self.test_evaluation,
            "feature_importance_note": self.feature_importance_note,
        }


def split_indices_for_dataset(
    split: WalkForwardSplit, dataset: AlphaDataset, calendar: list[dt.date]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (train_idx, valid_idx, test_idx) mapped to dataset dates.

    Training/validation dates are additionally purged so their labels are
    realized by ``split.label_cutoff_row`` (never overlapping the test window).
    """
    d_rows = dataset.rows
    dates = dataset.dates
    t_rows = np.array([d.toordinal() for d in dates], dtype=np.int64)
    tr_lo = split.train_start.toordinal()
    tr_hi = split.train_end.toordinal()
    va_lo = split.valid_start.toordinal() if split.valid_start else None
    va_hi = split.valid_end.toordinal() if split.valid_end else None
    te_lo = split.test_start.toordinal()
    te_hi = split.test_end.toordinal()
    train_all = np.flatnonzero((t_rows >= tr_lo) & (t_rows <= tr_hi))
    valid_all = (
        np.flatnonzero((t_rows >= va_lo) & (t_rows <= va_hi))
        if va_lo is not None and va_hi is not None
        else np.array([], dtype=np.int64)
    )
    test_idx = np.flatnonzero((t_rows >= te_lo) & (t_rows <= te_hi))
    cutoff = split.label_cutoff_row
    if cutoff is not None:
        train_idx = train_all[(d_rows[train_all] + int(dataset.horizon)) <= int(cutoff)]
        valid_idx = valid_all[(d_rows[valid_all] + int(dataset.horizon)) <= int(cutoff)]
    else:
        train_idx = train_all
        valid_idx = valid_all
    return train_idx, valid_idx, test_idx


def _data_quality(dataset: AlphaDataset, train_idx: np.ndarray, factors: list[str]) -> dict[str, Any]:
    if len(train_idx) == 0 or not factors:
        return {"eligible_mean": 0.0, "coverage": {}, "n_dates": int(len(train_idx))}
    elig = dataset.eligible[train_idx]
    cov = {}
    for f in factors:
        mat = dataset.features.get(f)
        if mat is None:
            cov[f] = 0.0
            continue
        cov[f] = float((np.isfinite(mat[train_idx]) & elig).sum() / max(int(elig.sum()), 1))
    return {
        "n_dates": int(len(train_idx)),
        "eligible_mean": float(elig.sum(axis=1).mean()),
        "coverage_min": float(min(cov.values())) if cov else None,
        "coverage_mean": float(np.mean(list(cov.values()))) if cov else None,
        "coverage": cov,
    }


class WalkForwardTrainer:
    """Run a combiner or ML alpha model across walk-forward windows."""

    def __init__(
        self,
        *,
        mode: str = "rolling",
        train_years: float = 3.0,
        valid_months: int = 6,
        test_months: int = 6,
        step_months: int | None = None,
        horizon: int = 5,
        embargo_days: int = 5,
        purge: bool = True,
        selection_config: FactorSelectorConfig | None = None,
        combiner_name: str = "equal_weight",
        ml_algorithm: str | None = None,
        ml_label_type: str = "excess_return",
        ml_params: dict[str, Any] | None = None,
        ml_extra_features: list[str] | None = None,
        selector: FactorSelector | None = None,
        candidate_factors: list[str] | None = None,
        min_factors: int = 3,
        max_factors: int = 12,
        combiner_kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.mode = mode
        self.train_years = float(train_years)
        self.valid_months = int(valid_months)
        self.test_months = int(test_months)
        self.step_months = step_months
        self.horizon = int(horizon)
        self.embargo_days = int(embargo_days)
        self.purge = bool(purge)
        self.selection_config = selection_config or FactorSelectorConfig(horizon=horizon)
        self.combiner_name = combiner_name
        self.ml_algorithm = ml_algorithm
        self.ml_label_type = ml_label_type
        self.ml_params = dict(ml_params or {})
        self.ml_extra_features = list(ml_extra_features or [])
        self.selector = selector or FactorSelector()
        self.candidate_factors = list(candidate_factors or [])
        self.min_factors = int(min_factors)
        self.max_factors = int(max_factors)
        self.combiner_kwargs = dict(combiner_kwargs or {})

    def splits(self, calendar: list[dt.date], start_date: dt.date, end_date: dt.date) -> list[WalkForwardSplit]:
        return make_walk_forward_splits(
            calendar,
            start_date=start_date,
            end_date=end_date,
            mode=self.mode,
            train_years=self.train_years,
            valid_months=self.valid_months,
            test_months=self.test_months,
            step_months=self.step_months,
            horizon=self.horizon,
            embargo_days=self.embargo_days,
            purge=self.purge,
            nested=(self.mode == "nested"),
        )

    def run(
        self,
        dataset: AlphaDataset,
        calendar: list[dt.date],
        start_date: dt.date,
        end_date: dt.date,
        *,
        precomputed_selection: Callable[[AlphaDataset, np.ndarray, np.ndarray, int | None], Any] | None = None,
    ) -> dict[str, Any]:
        splits = self.splits(calendar, start_date, end_date)
        if not splits:
            return {"splits": [], "windows": [], "scores": None, "date_indices": []}
        candidates = self.candidate_factors or sorted(dataset.features.keys())
        score_by_date: dict[int, np.ndarray] = {}
        windows: list[dict[str, Any]] = []
        for sp in splits:
            train_idx, valid_idx, test_idx = split_indices_for_dataset(sp, dataset, calendar)
            if len(test_idx) == 0 or len(train_idx) == 0:
                continue
            cutoff = sp.label_cutoff_row
            dq = _data_quality(dataset, train_idx, candidates)
            if precomputed_selection is not None:
                sel_res = precomputed_selection(dataset, train_idx, valid_idx, cutoff)
            else:
                sel_res = self.selector.select(
                    dataset,
                    candidates,
                    train_idx,
                    FactorSelectorConfig(
                        **{**self.selection_config.to_dict(), "horizon": dataset.horizon}
                    ),
                    label_cutoff_row=cutoff,
                )
            selected = list(sel_res.selected)[: self.max_factors]
            if len(selected) < min(self.min_factors, len(candidates)):
                # fallback to top-ranked candidates by selection score (never empty)
                ranked = sorted(
                    candidates,
                    key=lambda f: -abs(
                        float(
                            (sel_res.diagnostics.get("metrics", {}).get(f, {}) or {}).get(
                                "icir"
                            )
                            or 0.0
                        )
                    ),
                )
                for f in ranked:
                    if f not in selected:
                        selected.append(f)
                    if len(selected) >= min(self.min_factors, len(candidates)):
                        break
            selected = selected[: self.max_factors]
            directions = {f: int(sel_res.directions.get(f, 1)) for f in selected}
            if self.ml_algorithm is not None:
                ml_features = list(selected) + [
                    f for f in self.ml_extra_features if f in dataset.features and f not in selected
                ]
                model = MLAlphaModel(
                    self.ml_algorithm,
                    feature_names=ml_features,
                    label_type=self.ml_label_type,
                    params=self.ml_params,
                )
                model.fit(
                    dataset,
                    train_idx,
                    label_cutoff_row=cutoff,
                    validation_idx=valid_idx if len(valid_idx) else None,
                    feature_names=ml_features,
                )
                scores = model.predict(dataset, test_idx)
                params = {
                    "algorithm": self.ml_algorithm,
                    "label_type": self.ml_label_type,
                    "params": model.params,
                    "feature_names": ml_features,
                    "train_rows": model.n_train_rows_,
                    "model_hash": model.model_hash_,
                }
                importances = dict(
                    sorted(model.importances_.items(), key=lambda kv: -abs(kv[1]))[:30]
                )
                weights = {f: 1.0 for f in ml_features}  # ML model weights not linear
                note = "ML model feature importance (absolute coefficient or LightGBM split importance; permutation importance on validation for linear models)"
            else:
                cls = COMBINER_REGISTRY[self.combiner_name]
                if self.combiner_name == "family_equal_weight" and not dataset.factor_families:
                    from quantlab.alpha.selection import factor_family

                    dataset.factor_families = {f: factor_family(f) for f in candidates}
                combiner = cls(selected, **self.combiner_kwargs)
                combiner.fit(dataset, train_idx, label_cutoff_row=cutoff)
                # directions/weights frozen from train; use selection directions for missing
                scores = combiner.transform(dataset, test_idx)
                params = {
                    "combiner": self.combiner_name,
                    "lookback": self.combiner_kwargs.get("lookback"),
                    "halflife": self.combiner_kwargs.get("halflife"),
                    "fit_info_weight_method": combiner.fit_diagnostics.get("weight_method"),
                    "n_ic_dates": combiner.fit_diagnostics.get("n_dates_used_max"),
                }
                importances = dict(combiner.weights)
                weights = dict(combiner.weights)
                note = "combiner factor weights frozen from training/validation labels realized before test (purged)"
            for j, di in enumerate(test_idx):
                score_by_date[int(di)] = scores[j].astype(np.float64)
            test_eval = evaluate_scores(dataset, scores, test_idx)
            windows.append(
                WindowResult(
                    window_id=sp.window_id,
                    split=sp.to_dict(),
                    n_train_dates=int(len(train_idx)),
                    n_valid_dates=int(len(valid_idx)),
                    n_test_dates=int(len(test_idx)),
                    selected_factors=selected,
                    directions=directions,
                    weights=weights,
                    importances=importances,
                    parameters=params,
                    data_quality=dq,
                    test_evaluation=test_eval,
                    feature_importance_note=note,
                ).to_dict()
            )
        # stitch scores in date order (windows may be non-contiguous; disjoint)
        date_indices = sorted(score_by_date.keys())
        if date_indices:
            scores_all = np.vstack([score_by_date[i] for i in date_indices])
        else:
            scores_all = np.zeros((0, dataset.n_syms), dtype=np.float64)
        return {
            "splits": [s.to_dict() for s in splits],
            "windows": windows,
            "scores": scores_all,
            "date_indices": np.asarray(date_indices, dtype=np.int64),
            "mode": self.mode,
            "horizon": self.horizon,
            "purge": self.purge,
            "embargo_days": self.embargo_days,
            "note": (
                "Scores are stitched across non-overlapping test windows and must be backtested "
                "in one continuous run so cash/holdings carry across windows (no per-window capital reset)."
            ),
        }
