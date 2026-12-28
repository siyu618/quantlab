"""Alpha model abstractions: dataset, signal, selector result, combiner ABC."""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class AlphaDataset:
    """Cross-sectional alpha dataset on a set of signal dates.

    ``rows`` are the trading-calendar row indices of each signal date (used for
    strict label-realization checks: a label at signal date index *s* with
    horizon *h* trading days is realized at calendar row ``rows[s] + h``).
    Feature matrices are [n_dates, n_syms]; ``forward_return`` labels are
    precomputed PIT future returns for the configured horizon and are used for
    training/evaluation only.
    """

    dates: list[dt.date]
    symbols: list[str]
    features: dict[str, np.ndarray]
    eligible: np.ndarray  # [n_dates, n_syms] bool
    forward_return: np.ndarray  # [n_dates, n_syms] float32/float64
    rows: np.ndarray  # [n_dates] trading-calendar row index
    horizon: int = 5
    industries: np.ndarray | None = None  # [n_dates, n_syms] int/str object optional
    factor_families: dict[str, str] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        n_d = len(self.dates)
        n_s = len(self.symbols)
        self.eligible = np.asarray(self.eligible, dtype=bool)
        if self.eligible.shape != (n_d, n_s):
            raise ValueError("eligible shape mismatch")
        self.forward_return = np.asarray(self.forward_return, dtype=np.float32)
        if self.forward_return.shape != (n_d, n_s):
            raise ValueError("forward_return shape mismatch")
        self.rows = np.asarray(self.rows, dtype=np.int64)
        if len(self.rows) != n_d:
            raise ValueError("rows length mismatch")
        for k, v in self.features.items():
            arr = np.asarray(v)
            if arr.shape != (n_d, n_s):
                raise ValueError(f"feature {k} shape {arr.shape} != {(n_d, n_s)}")
            if arr.dtype != np.float32:
                self.features[k] = arr.astype(np.float32)

    @property
    def n_dates(self) -> int:
        return len(self.dates)

    @property
    def n_syms(self) -> int:
        return len(self.symbols)

    def subset_dates(self, indices: np.ndarray | list[int]) -> AlphaDataset:
        idx = np.asarray(indices, dtype=np.int64)
        return AlphaDataset(
            dates=[self.dates[int(i)] for i in idx],
            symbols=list(self.symbols),
            features={k: v[idx].copy() for k, v in self.features.items()},
            eligible=self.eligible[idx].copy(),
            forward_return=self.forward_return[idx].copy(),
            rows=self.rows[idx].copy(),
            horizon=self.horizon,
            industries=self.industries[idx].copy() if self.industries is not None else None,
            factor_families=dict(self.factor_families),
            meta=dict(self.meta),
        )

    def realized_label_mask(self, as_of_date_idx: int) -> np.ndarray:
        """Boolean [n_dates] of dates whose forward label is realized by as_of."""
        cutoff_row = int(self.rows[as_of_date_idx])
        return (self.rows + int(self.horizon)) <= cutoff_row


@dataclass
class AlphaSignal:
    date: dt.date
    symbols: list[str]
    scores: np.ndarray
    model_id: str = "alpha"
    version: str = "1"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_frame(self):
        import polars as pl

        return pl.DataFrame(
            {
                "date": [self.date] * len(self.symbols),
                "symbol": self.symbols,
                "score": self.scores.astype(np.float64),
            }
        )


@dataclass
class FactorSelectorConfig:
    min_coverage: float = 0.60
    min_abs_rank_ic: float = 0.005
    min_abs_icir: float = 0.0
    min_abs_t: float = 1.5
    fdr_alpha: float = 0.10
    max_corr: float = 0.85
    max_per_family: int = 1
    min_obs_dates: int = 60
    min_names_per_date: int = 50
    dedupe_same_base: bool = True
    incremental_ic_min: float = 0.0
    corr_max_dates: int = 24
    horizon: int = 5

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class FactorSelectorResult:
    selected: list[str]
    directions: dict[str, int]
    weights_hint: dict[str, float] = field(default_factory=dict)
    diagnostics: dict[str, Any] = field(default_factory=dict)
    rejected: dict[str, list[str]] = field(default_factory=dict)
    clusters: list[list[str]] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)


class AlphaModel(ABC):
    """Base class for alpha models (linear/ML/combiner models)."""

    model_id: str = "base"
    version: str = "0"

    @abstractmethod
    def fit(self, dataset: AlphaDataset, train_idx: np.ndarray, **kwargs: Any) -> AlphaModel:
        raise NotImplementedError

    @abstractmethod
    def predict(self, dataset: AlphaDataset, date_indices: np.ndarray) -> np.ndarray:
        """Return scores [len(date_indices), n_syms] for the given dates."""
        raise NotImplementedError

    def metadata(self) -> dict[str, Any]:
        return {"model_id": self.model_id, "version": self.version}


class FactorCombiner(ABC):
    """Base class for multi-factor score combiners."""

    name: str = "base"

    def __init__(self, factors: list[str], **kwargs: Any) -> None:
        self.factors = list(factors)
        self.kwargs = dict(kwargs)
        self.directions: dict[str, int] = {f: 1 for f in self.factors}
        self.weights: dict[str, float] = {f: 1.0 / max(len(self.factors), 1) for f in self.factors}
        self.fitted_ = False
        self.fit_diagnostics: dict[str, Any] = {}

    @abstractmethod
    def fit(
        self,
        dataset: AlphaDataset,
        train_idx: np.ndarray,
        *,
        label_cutoff_row: int | None = None,
    ) -> FactorCombiner:
        raise NotImplementedError

    @abstractmethod
    def transform(self, dataset: AlphaDataset, date_indices: np.ndarray) -> np.ndarray:
        """Return combined cross-sectional scores [len(date_indices), n_syms]."""
        raise NotImplementedError

    def predict(self, dataset: AlphaDataset, date_indices: np.ndarray) -> np.ndarray:
        if not self.fitted_:
            raise RuntimeError(f"{self.name} combiner must be fit before predict")
        return self.transform(dataset, date_indices)
