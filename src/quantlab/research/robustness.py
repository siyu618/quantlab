"""Research discipline helpers: purged splits, multiple testing, DSR.

* Purge removes training observations whose forward-return label window
  (``t .. t+horizon``) overlaps the test window; embargo inserts a gap of
  ``embargo_days`` trading rows after the test window before later training
  observations are allowed.  Both are expressed in trading-row units.
* Multiple-testing correction: Benjamini-Hochberg FDR.
* Deflated Sharpe Ratio (Bailey & López de Prado, 2014): probability that the
  observed Sharpe exceeds the expected maximum Sharpe from ``n_trials``
  independent trials, adjusted for skewness and kurtosis.  Normal-approximation
  expected maximum uses the Gumbel quantile approximation.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from quantlab.research.common import benjamini_hochberg, normal_cdf


def purged_splits(
    n_dates: int,
    *,
    mode: str = "expanding",
    n_folds: int = 5,
    horizon: int = 5,
    purge_days: int | None = None,
    embargo_days: int = 0,
    rolling_window: int | None = None,
    validation_fraction: float = 0.2,
    test_fraction: float = 0.2,
) -> list[dict[str, Any]]:
    """Generate chronological train/test row-index splits with purge & embargo.

    Modes: ``in_sample_validation_oos``, ``walk_forward`` (alias
    ``expanding``), ``rolling_window``.  ``purge_days`` defaults to ``horizon``.
    """
    if n_dates < 10:
        raise ValueError("need at least 10 dates to split")
    purge = int(horizon if purge_days is None else purge_days)
    if purge < 0 or embargo_days < 0:
        raise ValueError("purge_days and embargo_days must be >= 0")
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    splits: list[dict[str, Any]] = []

    def _purge_train(train: np.ndarray, test_start: int) -> tuple[np.ndarray, int]:
        # remove training observations whose label window [t, t+horizon] touches
        # the test window (test starts at row test_start): keep t + purge < test_start
        keep = train[train + purge < test_start]
        return keep, int(train.size - keep.size)

    if mode == "in_sample_validation_oos":
        n_val = max(1, int(round(n_dates * validation_fraction)))
        n_test = max(1, int(round(n_dates * test_fraction)))
        n_train = n_dates - n_val - n_test
        if n_train < 2:
            raise ValueError("not enough dates for in-sample/validation/OOS split")
        train = np.arange(0, n_train)
        val_start = n_train
        val = np.arange(val_start, val_start + n_val)
        test_start = val_start + n_val + embargo_days
        test = np.arange(test_start, min(n_dates, test_start + n_test))
        # purge validation labels overlapping test, purge train labels overlapping validation
        val_keep = val[val + purge < test_start] if test.size else val
        train_keep = train[train + purge < val_start]
        splits = [
            {
                "fold": 1,
                "name": "train",
                "train_idx": train_keep.tolist(),
                "test_idx": val_keep.tolist(),
                "purged_train": int(train.size - train_keep.size),
                "purged_test": int(val.size - val_keep.size),
                "embargo_days": int(embargo_days),
                "purge_days": int(purge),
            },
            {
                "fold": 2,
                "name": "oos",
                "train_idx": np.concatenate([train_keep, val_keep]).tolist(),
                "test_idx": test.tolist(),
                "purged_train": int(train.size - train_keep.size),
                "purged_test": 0,
                "embargo_days": int(embargo_days),
                "purge_days": int(purge),
            },
        ]
        return splits

    if mode in ("walk_forward", "expanding", "rolling_window"):
        fold_size = max(2, n_dates // (n_folds + 1))
        for k in range(n_folds):
            test_start = fold_size * (k + 1) + embargo_days
            test_end = min(n_dates, test_start + fold_size)
            if test_start >= n_dates or test_end - test_start < 2:
                continue
            test = np.arange(test_start, test_end)
            if mode == "rolling_window":
                start = max(0, test_start - purge - int(rolling_window or fold_size * 2))
                train_all = np.arange(start, test_start)
            else:
                train_all = np.arange(0, test_start)
            train_keep, purged = _purge_train(train_all, test_start)
            splits.append(
                {
                    "fold": k + 1,
                    "name": f"fold_{k + 1}",
                    "train_idx": train_keep.tolist(),
                    "test_idx": test.tolist(),
                    "purged_train": purged,
                    "purged_test": 0,
                    "embargo_days": int(embargo_days),
                    "purge_days": int(purge),
                }
            )
        return splits
    raise ValueError("mode must be in_sample_validation_oos|walk_forward|expanding|rolling_window")


def fdr_adjust(pvalues: list[float | None], alpha: float = 0.05) -> list[dict[str, Any]]:
    """Benjamini-Hochberg FDR; ``None`` p-values get q=None, reject=False."""
    vals = [float(p) if p is not None and math.isfinite(float(p)) else None for p in pvalues]
    return benjamini_hochberg(vals, alpha=alpha)


def probabilistic_sharpe_ratio(sr: float, n: int, skew: float, kurt: float) -> float:
    """P(true SR > 0) for per-period Sharpe ``sr`` (not annualised)."""
    if n < 2 or not math.isfinite(sr):
        return float("nan")
    denom = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    if denom <= 0:
        return float("nan")
    z = sr * math.sqrt(n - 1) / math.sqrt(denom)
    return normal_cdf(z)


def deflated_sharpe_ratio(
    returns: np.ndarray, *, n_trials: int = 1, periods_per_year: float = 252.0
) -> dict[str, Any]:
    """Deflated Sharpe Ratio with skew/kurtosis adjustment (normal approximation).

    ``returns`` are per-period returns (e.g. daily), ``sr_annualized`` is
    ``mean/std * sqrt(periods_per_year)`` for display; DSR uses per-period SR
    and the expected maximum per-period SR under ``n_trials`` independent trials.
    """
    r = np.asarray(returns, dtype=np.float64)
    r = r[np.isfinite(r)]
    n = r.size
    if n < 3:
        return {"deflated_sharpe_ratio": None, "sharpe_annualized": None, "n": int(n)}
    std = float(r.std(ddof=1))
    if std <= 0:
        return {"deflated_sharpe_ratio": None, "sharpe_annualized": None, "n": int(n)}
    mean = float(r.mean())
    sr = mean / std  # per period
    sr_ann = sr * math.sqrt(periods_per_year)
    skew = float(((r - mean) ** 3).mean() / (std**3))
    kurt = float(((r - mean) ** 4).mean() / (std**4))
    psr = probabilistic_sharpe_ratio(sr, n, skew, kurt)
    if n_trials <= 1:
        sr0 = 0.0
    else:
        # expected maximum of N iid standard normals (Gumbel approximation)
        euler = 0.5772156649
        z1 = _norm_ppf(1.0 - 1.0 / n_trials)
        z2 = _norm_ppf(1.0 - 1.0 / (n_trials * math.e))
        max_z = (1.0 - euler) * z1 + euler * z2
        sr0 = max_z * math.sqrt(1.0 / max(n - 1, 1))  # per-period SR threshold
    denom = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    if denom <= 0:
        dsr = float("nan")
    else:
        z = (sr - sr0) * math.sqrt(max(n - 1, 1)) / math.sqrt(denom)
        dsr = normal_cdf(z)
    return {
        "n": int(n),
        "sharpe_per_period": sr,
        "sharpe_annualized": sr_ann,
        "skew": skew,
        "kurtosis": kurt,
        "probabilistic_sharpe_ratio": psr,
        "n_trials": int(n_trials),
        "expected_max_sharpe_per_period": sr0,
        "expected_max_sharpe_annualized": sr0 * math.sqrt(periods_per_year),
        "deflated_sharpe_ratio": dsr,
        "formula": "Bailey & Lopez de Prado (2014), normal approximation; expected max SR from Gumbel quantile",
    }


def _norm_ppf(p: float) -> float:
    """Acklam's rational approximation to the normal quantile (double precision)."""
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02, 1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02, 6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00, -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
