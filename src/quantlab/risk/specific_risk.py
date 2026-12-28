"""Specific-risk estimation and diagnostics for the lightweight risk model."""

from __future__ import annotations

from typing import Any

import numpy as np

from quantlab.risk.base import RiskModelError


def ewma_specific_variance(
    residuals: np.ndarray,
    *,
    halflife: float = 13.0,
    annualization: float = 52.0,
    min_annual_vol: float = 0.05,
    fallback_median: bool = True,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Estimate diagonal specific variance from residual matrix [T, n].

    Missing residuals (NaN) are excluded from the weights.  Variance is floored
    at ``min_annual_vol**2`` and stocks with no residual history use the
    cross-sectional median specific variance.
    """
    e = np.asarray(residuals, dtype=np.float64)
    if e.ndim != 2:
        raise RiskModelError("residuals must be [T, n]")
    if e.shape[0] == 0:
        raise RiskModelError("no residual observations for specific risk")
    t = e.shape[0]
    lam = 0.5 ** (1.0 / max(float(halflife), 1e-6))
    w = lam ** np.arange(t - 1, -1, -1, dtype=np.float64)
    ok = np.isfinite(e)
    ww = ok * w[:, None]
    wsum = ww.sum(axis=0)
    ew = np.where(ok, e * e, 0.0)
    num = (ew * w[:, None]).sum(axis=0)
    var_weekly = np.where(wsum > 0, num / np.maximum(wsum, 1e-18), np.nan)
    var_annual = var_weekly * float(annualization)
    miss = ~np.isfinite(var_annual) | (var_annual <= 0)
    floor = float(min_annual_vol) ** 2
    if miss.all():
        med = None
        var_filled = np.full(e.shape[1], floor, dtype=np.float64)
    else:
        med = float(np.median(var_annual[~miss]))
        var_filled = np.where(miss & fallback_median, max(med, floor), var_annual)
        var_filled = np.where(np.isfinite(var_filled) & (var_filled > 0), var_filled, floor)
        var_filled = np.maximum(var_filled, floor)
    diag = {
        "method": "ewma_squared_residuals",
        "halflife": float(halflife),
        "n_periods": int(t),
        "annualization": float(annualization),
        "floor_annual_vol": float(min_annual_vol),
        "median_specific_annual_vol": float(np.sqrt(np.median(var_filled))),
        "mean_specific_annual_vol": float(np.sqrt(np.mean(var_filled))),
        "p90_specific_annual_vol": float(np.sqrt(np.quantile(var_filled, 0.90))),
        "missing_fraction": float(miss.mean()),
        "fallback_median_used": float(miss.mean()) if med is not None else 1.0,
    }
    return var_filled, diag
