"""Shared numeric helpers for factor research analytics.

Pure NumPy / math implementations (no SciPy dependency) so statistics are
auditable and deterministic:

* row-wise Pearson / Spearman (average ranks for ties) on dense factor and
  forward-return matrices with an explicit joint-validity mask;
* row-wise tie-broken ranks for quantile / extreme group assignment;
* Student-t two-sided p-values via the regularised incomplete beta function;
* Newey-West (HAC) standard errors, non-overlapping sample t-stats, and
  deterministic circular block bootstrap confidence intervals;
* Benjamini-Hochberg FDR adjustment.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np


def rank_rows(a: np.ndarray) -> np.ndarray:
    """Average-rank each row of ``a`` (NaN ignored, ties get average rank 1-based)."""
    T, S = a.shape
    if T == 0 or S == 0:
        return np.full(a.shape, np.nan, dtype=np.float64)
    valid = np.isfinite(a)
    xf = np.where(valid, a, np.inf).astype(np.float64, copy=False)
    order = np.argsort(xf, axis=1, kind="quicksort")
    sv = np.take_along_axis(xf, order, axis=1)
    same = np.zeros((T, S), dtype=bool)
    if S > 1:
        same[:, 1:] = sv[:, 1:] == sv[:, :-1]
    colidx = np.arange(S)[None, :]
    start_idx = np.maximum.accumulate(np.where(~same, colidx, -1), axis=1)
    ns = np.where(~same, colidx, S)
    rev = np.minimum.accumulate(ns[:, ::-1], axis=1)[:, ::-1]
    next_start = np.full((T, S), S, dtype=start_idx.dtype)
    if S > 1:
        next_start[:, :-1] = rev[:, 1:]
    end_idx = next_start - 1
    avg = (start_idx + end_idx) / 2.0 + 1.0
    ranks_sorted = np.where(np.isfinite(sv), avg, np.nan)
    out = np.full((T, S), np.nan, dtype=np.float64)
    np.put_along_axis(out, order, ranks_sorted, axis=1)
    return out


def ascending_ranks_rows(a: np.ndarray, min_count: int = 2) -> np.ndarray:
    """1-based ascending rank per row (ties broken deterministically by column order)."""
    T, S = a.shape
    out = np.full((T, S), np.nan, dtype=np.float64)
    if T == 0 or S == 0:
        return out
    valid = np.isfinite(a)
    counts = valid.sum(axis=1)
    xf = np.where(valid, a, np.inf)
    order = np.argsort(xf, axis=1, kind="stable")
    pos = np.broadcast_to(np.arange(1, S + 1, dtype=np.float64)[None, :], (T, S)).copy()
    pos[~np.take_along_axis(valid, order, axis=1)] = np.nan
    np.put_along_axis(out, order, pos, axis=1)
    out[counts < min_count, :] = np.nan
    return out


def pearson_rows(
    a: np.ndarray,
    b: np.ndarray,
    mask: np.ndarray | None = None,
    min_count: int = 3,
) -> np.ndarray:
    """Row-wise Pearson correlation with explicit joint mask; NaN otherwise."""
    if a.dtype != np.float64:
        a = a.astype(np.float64)
    if b.dtype != np.float64:
        b = b.astype(np.float64)
    if mask is None:
        mask = np.isfinite(a) & np.isfinite(b)
    else:
        mask = mask & np.isfinite(a) & np.isfinite(b)
    n = mask.sum(axis=1).astype(np.float64)
    nn = np.maximum(n, 1.0)
    x = np.where(mask, a, 0.0)
    y = np.where(mask, b, 0.0)
    mx = x.sum(axis=1) / nn
    my = y.sum(axis=1) / nn
    dx = np.where(mask, a - mx[:, None], 0.0)
    dy = np.where(mask, b - my[:, None], 0.0)
    cov = (dx * dy).sum(axis=1)
    vx = (dx * dx).sum(axis=1)
    vy = (dy * dy).sum(axis=1)
    # relative variance tolerance: constant rows (including 0.3 etc.) -> NaN
    scale_x = np.where(mask, np.abs(np.where(np.isfinite(a), a, 0.0)), 0.0).max(axis=1, initial=0.0)
    scale_y = np.where(mask, np.abs(np.where(np.isfinite(b), b, 0.0)), 0.0).max(axis=1, initial=0.0)
    tol_x = (1e-12 * np.maximum(scale_x, 1.0)) ** 2 * nn
    tol_y = (1e-12 * np.maximum(scale_y, 1.0)) ** 2 * nn
    with np.errstate(invalid="ignore", divide="ignore"):
        den = np.sqrt(np.maximum(vx, 0.0) * np.maximum(vy, 0.0))
        corr = np.where(
            (n >= min_count) & (vx > tol_x) & (vy > tol_y) & (den > 0), cov / den, np.nan
        )
    return corr


def spearman_rows(
    a: np.ndarray,
    b: np.ndarray,
    mask: np.ndarray | None = None,
    min_count: int = 3,
) -> np.ndarray:
    if mask is None:
        mask = np.isfinite(a) & np.isfinite(b)
    else:
        mask = mask & np.isfinite(a) & np.isfinite(b)
    am = np.where(mask, a, np.nan)
    bm = np.where(mask, b, np.nan)
    return pearson_rows(rank_rows(am), rank_rows(bm), mask=mask, min_count=min_count)


def nanmean_rows(a: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        cnt = np.isfinite(a).sum(axis=1)
        s = np.nansum(a, axis=1)
        return np.where(cnt > 0, s / np.maximum(cnt, 1), np.nan)


def _betacf(a: float, b: float, x: float, max_iter: int = 200) -> float:
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < 1e-30:
        d = 1e-30
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def normal_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def t_two_sided_pvalue(t_stat: float, df: float) -> float:
    """Two-sided Student-t p-value."""
    if not math.isfinite(t_stat) or not math.isfinite(df) or df <= 0:
        return float("nan")
    x = df / (df + t_stat * t_stat)
    return float(min(1.0, max(0.0, betainc(df / 2.0, 0.5, x))))


def normal_two_sided_pvalue(z: float) -> float:
    if not math.isfinite(z):
        return float("nan")
    return float(2.0 * (1.0 - normal_cdf(abs(z))))


def newey_west_tstat(series: np.ndarray, lag: int) -> dict[str, float]:
    """HAC (Newey-West) t-statistic of the mean of a 1-D series."""
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 2:
        return {"mean": float(x.mean()) if n else float("nan"), "se": float("nan"), "t_stat": float("nan"), "p_value": float("nan"), "lag": int(lag), "n": int(n)}
    mean = float(x.mean())
    d = x - mean
    L = int(max(0, min(lag, n - 1)))
    gamma0 = float((d * d).sum() / n)
    var = gamma0
    for lag_i in range(1, L + 1):
        gamma = float((d[lag_i:] * d[:-lag_i]).sum() / n)
        var += 2.0 * (1.0 - lag_i / (L + 1.0)) * gamma
    if var <= 0:
        var = gamma0
    se = math.sqrt(var / n)
    t = mean / se if se > 0 else 0.0
    return {
        "mean": mean,
        "se": se,
        "t_stat": t,
        "p_value": t_two_sided_pvalue(t, n - 1),
        "lag": L,
        "n": int(n),
    }


def non_overlap_tstat(series: np.ndarray, step: int) -> dict[str, float]:
    """t-stat using every ``step``-th observation (non-overlapping labels)."""
    x = np.asarray(series, dtype=np.float64)
    valid_idx = np.flatnonzero(np.isfinite(x))
    if valid_idx.size == 0:
        return {"mean": float("nan"), "std": float("nan"), "t_stat": float("nan"), "p_value": float("nan"), "n": 0, "step": int(step)}
    # take every step-th *valid observation* (calendar spacing may be irregular,
    # but valid series is dense in normal data; record step)
    chosen = x[valid_idx[:: max(1, int(step))]]
    n = chosen.size
    mean = float(chosen.mean())
    if n < 2:
        return {"mean": mean, "std": float("nan"), "t_stat": float("nan"), "p_value": float("nan"), "n": int(n), "step": int(step)}
    std = float(chosen.std(ddof=1))
    t = mean / std * math.sqrt(n) if std > 0 else 0.0
    return {
        "mean": mean,
        "std": std,
        "t_stat": t,
        "p_value": t_two_sided_pvalue(t, n - 1),
        "n": int(n),
        "step": int(step),
    }


def block_bootstrap_ci(
    series: np.ndarray,
    *,
    block_size: int,
    n_boot: int = 500,
    seed: int = 20260101,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Circular block bootstrap CI for the mean (deterministic seed)."""
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 2 or n_boot <= 1:
        return {"mean": float(x.mean()) if n else float("nan"), "ci_low": None, "ci_high": None, "n_boot": 0, "block_size": int(block_size)}
    bs = max(1, min(int(block_size), n))
    rng = np.random.default_rng(int(seed))
    n_blocks = int(math.ceil(n / bs))
    idx_base = np.arange(bs)
    boot_means = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        idx = (starts[:, None] + idx_base[None, :]).ravel()[:n] % n
        boot_means[b] = x[idx].mean()
    lo = float(np.quantile(boot_means, alpha / 2.0))
    hi = float(np.quantile(boot_means, 1.0 - alpha / 2.0))
    return {
        "mean": float(x.mean()),
        "ci_low": lo,
        "ci_high": hi,
        "n_boot": int(n_boot),
        "block_size": int(bs),
        "seed": int(seed),
    }


def finite(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def round_or_none(x: Any, digits: int = 10) -> float | None:
    v = finite(x)
    return round(v, digits) if v is not None else None


def describe_series(x: np.ndarray) -> dict[str, Any]:
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = int(x.size)
    if n == 0:
        return {"n": 0}
    out: dict[str, Any] = {
        "n": n,
        "mean": float(x.mean()),
        "std": float(x.std(ddof=1)) if n > 1 else 0.0,
        "median": float(np.median(x)),
        "min": float(x.min()),
        "max": float(x.max()),
    }
    if n >= 3:
        out["p01"] = float(np.quantile(x, 0.01))
        out["p05"] = float(np.quantile(x, 0.05))
        out["p95"] = float(np.quantile(x, 0.95))
        out["p99"] = float(np.quantile(x, 0.99))
    return out


def benjamini_hochberg(pvalues: list[float], alpha: float = 0.05) -> list[dict[str, Any]]:
    """Benjamini-Hochberg FDR adjustment.  Returns q-values in input order."""
    out: list[dict[str, Any]] = [
        {"p_value": float(p) if p is not None and math.isfinite(float(p)) else None}
        for p in pvalues
    ]
    idx = [i for i, p in enumerate(pvalues) if p is not None and math.isfinite(float(p))]
    if not idx:
        return out
    order = sorted(idx, key=lambda i: float(pvalues[i]))
    m_valid = len(order)
    q_prev = 1.0
    q_by_idx: dict[int, float] = {}
    for rank_pos in range(m_valid - 1, -1, -1):
        i = order[rank_pos]
        rank = rank_pos + 1
        q = min(q_prev, float(pvalues[i]) * m_valid / rank)
        q = max(0.0, min(1.0, q))
        q_by_idx[i] = q
        q_prev = q
    for i, q in q_by_idx.items():
        out[i]["q_value"] = q
        out[i]["reject"] = bool(q <= alpha)
    for entry in out:
        entry.setdefault("q_value", None)
        entry.setdefault("reject", False)
    return out


__all__ = [
    "ascending_ranks_rows",
    "benjamini_hochberg",
    "betainc",
    "block_bootstrap_ci",
    "describe_series",
    "finite",
    "nanmean_rows",
    "newey_west_tstat",
    "non_overlap_tstat",
    "normal_cdf",
    "normal_two_sided_pvalue",
    "pearson_rows",
    "rank_rows",
    "round_or_none",
    "spearman_rows",
    "t_two_sided_pvalue",
]
