"""Eight multi-factor alpha combiners with direction alignment and PIT weights."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np

from quantlab.alpha.base import AlphaDataset, FactorCombiner
from quantlab.alpha.selection import factor_family
from quantlab.alpha.weighting import (
    combine_weighted_scores,
    compute_ic_weights_as_of,
    cross_sectional_transform,
)


def _train_cutoff(dataset: AlphaDataset, train_idx: np.ndarray, label_cutoff_row: int | None) -> int:
    if label_cutoff_row is not None:
        return int(label_cutoff_row)
    return int(dataset.rows[np.asarray(train_idx, dtype=np.int64)].max())


class _BaseCombiner(FactorCombiner):
    transform_method = "zscore"
    weight_method = "equal"

    def __init__(
        self,
        factors: list[str],
        *,
        lookback: int | None = None,
        halflife: float = 26.0,
        min_dates: int = 20,
        min_names: int = 30,
        cov_ridge: float = 1e-3,
        missing_policy: str = "reweight",
    ) -> None:
        super().__init__(factors)
        self.lookback = lookback
        self.halflife = halflife
        self.min_dates = min_dates
        self.min_names = min_names
        self.cov_ridge = cov_ridge
        self.missing_policy = missing_policy
        self.fit_info: dict[str, Any] = {}

    def fit(
        self,
        dataset: AlphaDataset,
        train_idx: np.ndarray,
        *,
        label_cutoff_row: int | None = None,
    ) -> _BaseCombiner:
        train_idx = np.asarray(train_idx, dtype=np.int64)
        if len(train_idx) == 0:
            raise ValueError("train_idx is empty")
        cutoff = _train_cutoff(dataset, train_idx, label_cutoff_row)
        as_of_idx = int(train_idx.max())
        info = compute_ic_weights_as_of(
            dataset,
            self.factors,
            as_of_date_idx=as_of_idx,
            train_idx=train_idx,
            method=self.weight_method if self.weight_method in {"ic", "icir", "exp_ic", "cov_adj"} else "ic",
            lookback=self.lookback,
            halflife=self.halflife,
            label_cutoff_row=cutoff,
            min_dates=self.min_dates,
            min_names=self.min_names,
            cov_ridge=self.cov_ridge,
        )
        self.directions = {f: int(info["directions"].get(f, 1)) for f in self.factors}
        self.weights = {f: float(info["weights"].get(f, 0.0)) for f in self.factors}
        self.fit_diagnostics = info
        self.fit_info = info
        self.fitted_ = True
        return self

    def transform(self, dataset: AlphaDataset, date_indices: np.ndarray) -> np.ndarray:
        idx = np.asarray(date_indices, dtype=np.int64)
        out = np.full((len(idx), dataset.n_syms), np.nan, dtype=np.float64)
        for j, di in enumerate(idx):
            out[j] = combine_weighted_scores(
                dataset,
                int(di),
                self.factors,
                self.weights,
                self.directions,
                transform=self.transform_method,
                missing_policy=self.missing_policy,
            )
        return out


class EqualWeightCombiner(_BaseCombiner):
    name = "equal_weight"
    weight_method = "equal"

    def fit(self, dataset, train_idx, *, label_cutoff_row=None):
        super().fit(dataset, train_idx, label_cutoff_row=label_cutoff_row)
        k = max(len(self.factors), 1)
        self.weights = {f: 1.0 / k for f in self.factors}
        self.fit_diagnostics["weight_method"] = "equal_weight"
        return self


class EqualRankCombiner(_BaseCombiner):
    name = "equal_rank"
    transform_method = "rank"
    weight_method = "equal"

    def fit(self, dataset, train_idx, *, label_cutoff_row=None):
        super().fit(dataset, train_idx, label_cutoff_row=label_cutoff_row)
        k = max(len(self.factors), 1)
        self.weights = {f: 1.0 / k for f in self.factors}
        self.fit_diagnostics["weight_method"] = "equal_rank"
        return self


class FamilyEqualWeightCombiner(_BaseCombiner):
    name = "family_equal_weight"
    weight_method = "equal"

    def fit(self, dataset, train_idx, *, label_cutoff_row=None):
        super().fit(dataset, train_idx, label_cutoff_row=label_cutoff_row)
        families: dict[str, list[str]] = defaultdict(list)
        for f in self.factors:
            fam = dataset.factor_families.get(f) or factor_family(f)
            families[fam].append(f)
        n_fam = max(len(families), 1)
        weights = {}
        for _fam, fs in families.items():
            for f in fs:
                weights[f] = 1.0 / (n_fam * len(fs))
        self.weights = {f: weights.get(f, 0.0) for f in self.factors}
        self.fit_diagnostics["family_weights"] = {
            fam: {"factors": fs, "total_weight": 1.0 / n_fam if n_fam else 0.0}
            for fam, fs in sorted(families.items())
        }
        self.fit_diagnostics["weight_method"] = "family_equal_weight"
        return self


class HistoricalICWeightCombiner(_BaseCombiner):
    name = "historical_ic_weight"
    weight_method = "ic"


class HistoricalICIRWeightCombiner(_BaseCombiner):
    name = "historical_icir_weight"
    weight_method = "icir"


class ExponentialICWeightCombiner(_BaseCombiner):
    name = "exponential_ic_weight"
    weight_method = "exp_ic"


class CovarianceAdjustedCombiner(_BaseCombiner):
    name = "covariance_adjusted"
    weight_method = "cov_adj"


class OrthogonalizedCombiner(_BaseCombiner):
    name = "orthogonalized"
    weight_method = "ic"

    def __init__(self, factors: list[str], **kwargs: Any) -> None:
        super().__init__(factors, **kwargs)
        self.order: list[str] = list(factors)

    def fit(self, dataset, train_idx, *, label_cutoff_row=None):
        super().fit(dataset, train_idx, label_cutoff_row=label_cutoff_row)
        # order factors by absolute IC weight descending (ties by name)
        self.order = sorted(
            self.factors, key=lambda f: (-abs(self.weights.get(f, 0.0)), f)
        )
        self.fit_diagnostics["orthogonalization_order"] = list(self.order)
        return self

    def transform(self, dataset: AlphaDataset, date_indices: np.ndarray) -> np.ndarray:
        idx = np.asarray(date_indices, dtype=np.int64)
        out = np.full((len(idx), dataset.n_syms), np.nan, dtype=np.float64)
        for j, di in enumerate(idx):
            ii = int(di)
            elig = dataset.eligible[ii]
            n = dataset.n_syms
            num = np.zeros(n, dtype=np.float64)
            den = np.zeros(n, dtype=np.float64)
            prior_cols: list[np.ndarray] = []
            prior_ok: list[np.ndarray] = []
            for f in self.order:
                w = float(self.weights.get(f, 0.0))
                if w == 0.0:
                    continue
                mat = dataset.features.get(f)
                if mat is None:
                    continue
                z, ok = cross_sectional_transform(
                    mat[ii], elig, method="zscore"
                )
                if not ok.any():
                    continue
                direction = float(self.directions.get(f, 1))
                z = direction * np.where(ok, z, np.nan)
                # residualize z against previously orthogonalized factors on this date
                if prior_cols:
                    ok_res = ok.copy()
                    for _pc, po in zip(prior_cols, prior_ok, strict=True):
                        ok_res &= po
                    if ok_res.sum() >= 5:
                        X = np.column_stack([pc[ok_res] for pc in prior_cols])
                        y = z[ok_res]
                        try:
                            beta, *_ = np.linalg.lstsq(X, y, rcond=None)
                            pred = X @ beta
                            resid = np.full(n, np.nan)
                            resid[ok_res] = y - pred
                            # re-standardize residual cross-sectionally
                            rr = resid[ok_res]
                            sd = float(rr.std(ddof=0))
                            if sd > 1e-12:
                                resid[ok_res] = np.clip((rr - rr.mean()) / sd, -3.0, 3.0)
                            z = resid
                            ok = np.isfinite(z)
                        except np.linalg.LinAlgError:
                            pass
                num[ok] += w * z[ok]
                den[ok] += abs(w)
                prior_cols.append(np.nan_to_num(z, nan=0.0))
                prior_ok.append(ok)
            valid = elig & (den > 0)
            out[j, valid] = num[valid] / den[valid]
        return out


COMBINER_REGISTRY: dict[str, type[FactorCombiner]] = {
    "equal_weight": EqualWeightCombiner,
    "equal_rank": EqualRankCombiner,
    "family_equal_weight": FamilyEqualWeightCombiner,
    "historical_ic_weight": HistoricalICWeightCombiner,
    "historical_icir_weight": HistoricalICIRWeightCombiner,
    "exponential_ic_weight": ExponentialICWeightCombiner,
    "covariance_adjusted": CovarianceAdjustedCombiner,
    "orthogonalized": OrthogonalizedCombiner,
}
