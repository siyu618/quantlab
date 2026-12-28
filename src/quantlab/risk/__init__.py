"""Lightweight style risk model (Phase 3.5).

Not a commercial Barra model: a transparent weekly cross-sectional factor
model with a small set of style exposures and PIT industry dummies, an
EWMA/Ledoit-Wolf factor covariance and diagonal specific risk.  The covariance
is always represented as ``Sigma = X F X^T + D`` and applied through matrix
operations on the low-rank factor block, never by dense inversion of the full
stock universe.
"""

from quantlab.risk.base import RiskModelError, RiskModelSpec
from quantlab.risk.covariance import (
    CovarianceEstimator,
    EwmaCovarianceEstimator,
    ShrinkageCovarianceEstimator,
    estimate_factor_covariance,
    ledoit_wolf_shrinkage,
    nearest_psd,
)
from quantlab.risk.exposures import ExposurePanel, compute_exposures
from quantlab.risk.factor_risk import RiskForecast, RiskModel

__all__ = [
    "CovarianceEstimator",
    "EwmaCovarianceEstimator",
    "ExposurePanel",
    "RiskForecast",
    "RiskModel",
    "RiskModelError",
    "RiskModelSpec",
    "ShrinkageCovarianceEstimator",
    "compute_exposures",
    "estimate_factor_covariance",
    "ledoit_wolf_shrinkage",
    "nearest_psd",
]
