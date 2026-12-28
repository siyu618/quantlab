"""Base types for the Phase 3.5 lightweight risk model."""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class RiskModelError(ValueError):
    """Raised for invalid risk-model inputs / numerical failures."""


STYLE_FACTORS: tuple[str, ...] = (
    "market_beta",
    "log_market_cap",
    "log_float_market_cap",
    "liquidity",
    "volatility",
    "downside_volatility",
    "momentum",
    "reversal",
    "log_price",
    "listing_age",
)

STYLE_LABELS_ZH: dict[str, str] = {
    "market_beta": "市场Beta",
    "log_market_cap": "对数总市值",
    "log_float_market_cap": "对数流通市值",
    "liquidity": "流动性",
    "volatility": "波动率",
    "downside_volatility": "下行波动率",
    "momentum": "动量",
    "reversal": "反转",
    "log_price": "对数价格",
    "listing_age": "上市年龄",
}


@dataclass(frozen=True)
class RiskModelSpec:
    """Configuration for exposure/computation/estimation."""

    beta_window: int = 52  # weekly observations
    liquidity_window: int = 4  # weekly observations (20 trading days)
    vol_window: int = 4  # weekly observations (20 trading days)
    momentum_lookback: int = 24  # weeks (120 trading days)
    momentum_skip: int = 4  # weeks (20 trading days)
    reversal_window: int = 4  # weeks (20 trading days)
    factor_cov_window: int = 104  # trailing weeks
    factor_cov_halflife: float = 26.0  # weeks
    specific_window: int = 52  # trailing weeks
    specific_halflife: float = 13.0  # weeks
    shrinkage: str = "ledoit_wolf"  # ledoit_wolf | fixed | none
    fixed_shrinkage: float = 0.2
    min_specific_annual_vol: float = 0.05
    winsor_z: float = 3.0
    annualization: float = 52.0  # weekly -> annual
    industry_level: str = "sector"  # sector (first letter of CSRC code) | full
    max_industries: int = 24
    risk_free_rate: float = 0.02

    def to_dict(self) -> dict[str, Any]:
        return {
            k: getattr(self, k) for k in self.__dataclass_fields__  # type: ignore[attr-defined]
        }


@dataclass
class RiskExposure:
    """One date's stock exposures: style matrix + industry dummies."""

    date: dt.date
    symbols: list[str]
    style_names: tuple[str, ...]
    styles: Any  # np.ndarray [n, n_styles]
    industry_names: tuple[str, ...]
    industry: Any  # np.ndarray [n, n_industries]
    missing: dict[str, float] = field(default_factory=dict)

    @property
    def factor_names(self) -> tuple[str, ...]:
        return tuple(self.style_names) + tuple(f"industry:{x}" for x in self.industry_names)

    def matrix(self):
        import numpy as np

        return np.hstack([self.styles, self.industry])


class CovarianceEstimator(ABC):
    """Interface for factor-covariance estimators."""

    name: str = "base"

    @abstractmethod
    def estimate(self, factor_returns) -> tuple[Any, dict[str, Any]]:
        """Return (cov matrix [k,k], diagnostics)."""
        raise NotImplementedError


class PortfolioOptimizerBase(ABC):
    """Minimal optimizer interface (see quantlab.optimization)."""

    name: str = "base"

    @abstractmethod
    def optimize(self, *args: Any, **kwargs: Any):
        raise NotImplementedError
