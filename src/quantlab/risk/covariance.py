"""Factor-covariance and specific-variance estimators (PSD-checked)."""

from __future__ import annotations

from typing import Any

import numpy as np

from quantlab.risk.base import CovarianceEstimator, RiskModelError


def nearest_psd(mat: np.ndarray, *, min_eig: float = 1e-12) -> tuple[np.ndarray, dict[str, Any]]:
    """Symmetrize and clip negative eigenvalues to obtain a PSD matrix."""
    a = np.asarray(mat, dtype=np.float64)
    if a.ndim != 2 or a.shape[0] != a.shape[1]:
        raise RiskModelError(f"nearest_psd expects a square matrix, got {a.shape}")
    sym = 0.5 * (a + a.T)
    if not np.isfinite(sym).all():
        raise RiskModelError("covariance matrix contains non-finite values")
    vals, vecs = np.linalg.eigh(sym)
    min_before = float(vals.min()) if vals.size else 0.0
    clipped = int((vals < min_eig).sum())
    vals_clipped = np.clip(vals, min_eig, None)
    out = (vecs * vals_clipped) @ vecs.T
    out = 0.5 * (out + out.T)
    diag = np.diag(out)
    if (diag <= 0).any():
        raise RiskModelError("PSD projection produced non-positive variances")
    return out, {
        "min_eigenvalue_before": min_before,
        "max_eigenvalue": float(vals.max()) if vals.size else 0.0,
        "n_eigenvalues_clipped": clipped,
        "condition_number": float(vals_clipped.max() / max(vals_clipped.min(), 1e-18)),
    }


def ewma_covariance(
    returns: np.ndarray,
    *,
    halflife: float = 26.0,
    demean: bool = True,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Exponentially weighted covariance of rows of ``returns`` [T, k]."""
    x = np.asarray(returns, dtype=np.float64)
    if x.ndim != 2:
        raise RiskModelError("ewma_covariance expects [T, k] returns")
    if x.shape[0] < 2:
        raise RiskModelError("at least 2 observations are required for covariance")
    if not np.isfinite(x).all():
        raise RiskModelError("returns contain non-finite values")
    t = x.shape[0]
    if demean:
        # EWMA mean
        lam = 0.5 ** (1.0 / max(float(halflife), 1e-6))
        w = lam ** np.arange(t - 1, -1, -1, dtype=np.float64)
        w = w / w.sum()
        mu = w @ x
        xc = x - mu
    else:
        w = np.ones(t, dtype=np.float64)
        w = w / w.sum()
        xc = x
    cov = (xc * w[:, None]).T @ xc
    cov = 0.5 * (cov + cov.T)
    eff_n = float(1.0 / np.sum(w * w))
    return cov, {
        "method": "ewma",
        "halflife": float(halflife),
        "n_observations": int(t),
        "effective_n": eff_n,
    }


def ledoit_wolf_shrinkage(
    x: np.ndarray, *, target: str = "constant_correlation"
) -> tuple[np.ndarray, dict[str, Any]]:
    """Ledoit-Wolf (2004) analytic shrinkage of a [T, k] return sample covariance.

    ``constant_correlation`` shrinks toward the constant-correlation matrix and
    ``diagonal`` toward the diagonal sample covariance.  The intensity is the
    analytic LW estimator clipped to [0, 1]; the result is not assumed PSD yet
    (callers pass it through :func:`nearest_psd`).
    """
    data = np.asarray(x, dtype=np.float64)
    if data.ndim != 2 or data.shape[0] < 2:
        raise RiskModelError("ledoit_wolf_shrinkage expects [T,k] with T>=2")
    if not np.isfinite(data).all():
        raise RiskModelError("returns contain non-finite values")
    t, k = data.shape
    xc = data - data.mean(axis=0, keepdims=True)
    sample = (xc.T @ xc) / float(t)
    sample = np.atleast_2d(sample)
    if k == 1:
        return sample, {
            "method": "ledoit_wolf",
            "target": target,
            "shrinkage_intensity": 0.0,
            "n_observations": int(t),
            "n_assets": 1,
        }
    diag = np.diag(sample)
    if (diag <= 0).any() or not np.isfinite(sample).all():
        raise RiskModelError("sample covariance has non-positive variance")
    sd = np.sqrt(diag)
    corr = sample / np.outer(sd, sd)
    np.fill_diagonal(corr, 1.0)
    rbar = float((corr.sum() - k) / (k * (k - 1)))
    # target matrix F
    if target == "constant_correlation":
        target_m = rbar * np.outer(sd, sd)
        np.fill_diagonal(target_m, diag)
    elif target == "diagonal":
        target_m = np.diag(diag)
    else:
        raise RiskModelError(f"unknown shrinkage target {target!r}")
    # pi_hat = sum_{i,j} pi_ij with pi_ij = mean_t (x_ti x_tj - S_ij)^2
    y2 = xc**2
    sumsq = y2.T @ y2 / float(t)
    pi_mat = sumsq - sample * sample
    pi_mat = 0.5 * (pi_mat + pi_mat.T)
    pi_hat = float(pi_mat.sum())
    if target == "diagonal":
        rho_hat = float(np.diag(pi_mat).sum())
    else:
        # Ledoit-Wolf (2004) constant-correlation rho_hat:
        # diag(pi) + sum_{i!=j} (rbar/2) * (sqrt(S_jj/S_ii) + sqrt(S_ii/S_jj)) * pi_ij
        # where the ordered double sum equals rbar * sum_{i!=j} sqrt(S_jj/S_ii) * pi_ij.
        sqrt_ratio = np.sqrt(np.outer(1.0 / diag, diag))  # [i,j] = sqrt(S_jj/S_ii)
        off = 0.5 * rbar * (sqrt_ratio + sqrt_ratio.T) * pi_mat
        np.fill_diagonal(off, 0.0)
        rho_hat = float(np.diag(pi_mat).sum() + off.sum())
    gamma_hat = float(((target_m - sample) ** 2).sum())
    if gamma_hat <= 0:
        delta = 0.0
    else:
        delta = float(max(0.0, min(1.0, (pi_hat - rho_hat) / (float(t) * gamma_hat))))
    shrunk = delta * target_m + (1.0 - delta) * sample
    shrunk = 0.5 * (shrunk + shrunk.T)
    return shrunk, {
        "method": "ledoit_wolf",
        "target": target,
        "shrinkage_intensity": delta,
        "n_observations": int(t),
        "n_assets": int(k),
        "average_correlation": rbar,
    }

class EwmaCovarianceEstimator(CovarianceEstimator):
    name = "ewma"

    def __init__(self, halflife: float = 26.0) -> None:
        self.halflife = float(halflife)

    def estimate(self, factor_returns) -> tuple[np.ndarray, dict[str, Any]]:
        cov, diag = ewma_covariance(factor_returns, halflife=self.halflife)
        psd, pdiag = nearest_psd(cov)
        diag.update(pdiag)
        return psd, diag


class ShrinkageCovarianceEstimator(CovarianceEstimator):
    name = "shrinkage"

    def __init__(
        self,
        *,
        halflife: float = 26.0,
        method: str = "ledoit_wolf",
        target: str = "constant_correlation",
        fixed_shrinkage: float = 0.2,
    ) -> None:
        self.halflife = float(halflife)
        self.method = method
        self.target = target
        self.fixed_shrinkage = float(fixed_shrinkage)

    def estimate(self, factor_returns) -> tuple[np.ndarray, dict[str, Any]]:
        x = np.asarray(factor_returns, dtype=np.float64)
        if x.ndim != 2 or x.shape[0] < 2:
            raise RiskModelError("factor returns need [T,k] with T>=2")
        # time-decay weights via exponentially weighted influence: rescale rows
        t = x.shape[0]
        lam = 0.5 ** (1.0 / max(self.halflife, 1e-6))
        w = lam ** np.arange(t - 1, -1, -1, dtype=np.float64)
        w = w / w.mean()  # mean weight 1; effective sample size preserved
        sw = np.sqrt(w)[:, None]
        xw = x * sw
        if self.method == "ledoit_wolf":
            cov, diag = ledoit_wolf_shrinkage(xw, target=self.target)
        elif self.method == "fixed":
            cov, diag = ewma_covariance(x, halflife=self.halflife)
            target_cov, _ = ewma_covariance(x, halflife=self.halflife)
            cov = (1.0 - self.fixed_shrinkage) * cov + self.fixed_shrinkage * np.diag(
                np.diag(target_cov)
            )
            diag = {"method": "fixed_shrinkage", "target": "diagonal", "shrinkage_intensity": self.fixed_shrinkage}
        elif self.method == "none":
            cov, diag = ewma_covariance(x, halflife=self.halflife)
        else:
            raise RiskModelError(f"unknown covariance method {self.method!r}")
        psd, pdiag = nearest_psd(cov)
        diag.update(pdiag)
        diag["halflife"] = self.halflife
        diag["n_observations"] = int(t)
        return psd, diag


def estimate_factor_covariance(
    factor_returns: np.ndarray,
    *,
    method: str = "ledoit_wolf",
    halflife: float = 26.0,
    target: str = "constant_correlation",
    fixed_shrinkage: float = 0.2,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Convenience dispatcher for covariance estimation."""
    x = np.asarray(factor_returns, dtype=np.float64)
    if method == "ewma":
        return EwmaCovarianceEstimator(halflife=halflife).estimate(x)
    if method in ("ledoit_wolf", "fixed", "none"):
        return ShrinkageCovarianceEstimator(
            halflife=halflife,
            method=method,
            target=target,
            fixed_shrinkage=fixed_shrinkage,
        ).estimate(x)
    raise RiskModelError(f"unknown covariance method {method!r}")
