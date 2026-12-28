"""PIT-safe factor weighting, cross-sectional transforms and IC helpers.

Critical rule: forward-return labels used for historical IC / ICIR / covariance
weighting must be **fully realized before the signal date**.  For a label at
signal date index *s* with horizon *h* trading days, its return window ends at
calendar row ``rows[s] + h``; it may only be used at signal date *t* when
``rows[s] + h <= rows[t]`` (i.e. a 5-day label starting at T-1 cannot be used
at T).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from quantlab.alpha.base import AlphaDataset


def _rank01(x: np.ndarray) -> np.ndarray:
    out = np.full(len(x), np.nan, dtype=np.float64)
    ok = np.isfinite(x)
    if ok.sum() == 0:
        return out
    vals = x[ok]
    order = np.argsort(vals, kind="mergesort")
    ranks = np.empty(len(vals), dtype=np.float64)
    ranks[order] = np.arange(len(vals), dtype=np.float64)
    _, inv, counts = np.unique(vals, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    ranks = (sums / counts)[inv]
    out[ok] = ranks / max(len(vals) - 1, 1)
    return out


def cross_sectional_transform(
    values: np.ndarray,
    eligible: np.ndarray,
    *,
    method: str = "zscore",
    winsor_z: float = 3.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Per-date cross-sectional standardization (uses only that date's cross-section).

    Returns (transformed [n_syms], finite_mask [n_syms]).  Missing/non-eligible
    values are NaN; ``zscore`` winsorizes to ±winsor_z; ``rank`` maps to [0, 1].
    """
    v = np.asarray(values, dtype=np.float64)
    e = np.asarray(eligible, dtype=bool) & np.isfinite(v)
    out = np.full(len(v), np.nan, dtype=np.float64)
    if e.sum() < 2:
        return out, e
    vals = v[e]
    if method == "rank":
        out[e] = _rank01(vals)
        return out, e
    lo, hi = np.quantile(vals, [0.005, 0.995])
    vw = np.clip(vals, lo, hi)
    mu = float(vw.mean())
    sd = float(vw.std(ddof=0))
    if sd <= 1e-12:
        out[e] = 0.0
    else:
        out[e] = np.clip((vw - mu) / sd, -winsor_z, winsor_z)
    return out, e


def combine_weighted_scores(
    dataset: AlphaDataset,
    date_idx: int,
    factors: list[str],
    weights: dict[str, float],
    directions: dict[str, int],
    *,
    transform: str = "zscore",
    missing_policy: str = "reweight",
) -> np.ndarray:
    """Combine factors at one date with direction alignment and missing handling.

    ``reweight``: each stock's score divides by the absolute weights of the
    factors actually available for that stock (missing factors do not drag the
    score toward zero).  ``strict``: requires every factor to be finite.
    """
    elig = dataset.eligible[date_idx]
    n = dataset.n_syms
    num = np.zeros(n, dtype=np.float64)
    den = np.zeros(n, dtype=np.float64)
    avail = elig.copy()
    total_w = 0.0
    for f in factors:
        w = float(weights.get(f, 0.0))
        if w == 0.0:
            continue
        mat = dataset.features.get(f)
        if mat is None:
            continue
        direction = float(directions.get(f, 1))
        z, ok = cross_sectional_transform(mat[date_idx], elig, method=transform)
        contrib = direction * w * np.where(ok, z, 0.0)
        num[ok] += contrib[ok]
        den[ok] += abs(w)
        avail &= ok
        total_w += abs(w)
    out = np.full(n, np.nan, dtype=np.float64)
    if missing_policy == "strict":
        if total_w > 0:
            out[avail] = num[avail] / total_w
        return out
    valid = elig & (den > 0)
    out[valid] = num[valid] / den[valid]
    return out


def daily_rank_ic(
    factor_values: np.ndarray,
    forward_returns: np.ndarray,
    eligible: np.ndarray,
    *,
    min_names: int = 30,
) -> float | None:
    ok = (
        np.asarray(eligible, dtype=bool)
        & np.isfinite(factor_values)
        & np.isfinite(forward_returns)
    )
    if ok.sum() < min_names:
        return None
    f = _rank01(factor_values[ok].astype(np.float64))
    y = _rank01(forward_returns[ok].astype(np.float64))
    if np.std(f) <= 0 or np.std(y) <= 0:
        return None
    v = float(np.corrcoef(f, y)[0, 1])
    return v if math.isfinite(v) else None


def ic_series_for_factor(
    dataset: AlphaDataset,
    factor: str,
    indices: np.ndarray,
    *,
    min_names: int = 30,
    use_spearman: bool = True,
) -> list[tuple[int, float]]:
    mat = dataset.features.get(factor)
    if mat is None:
        return []
    out: list[tuple[int, float]] = []
    for i in indices:
        ii = int(i)
        fv = mat[ii]
        y = dataset.forward_return[ii]
        ok = dataset.eligible[ii] & np.isfinite(fv) & np.isfinite(y)
        if ok.sum() < min_names:
            continue
        if use_spearman:
            a = _rank01(fv[ok].astype(np.float64))
            b = _rank01(y[ok].astype(np.float64))
        else:
            a = fv[ok].astype(np.float64)
            b = y[ok].astype(np.float64)
        if np.std(a) <= 0 or np.std(b) <= 0:
            continue
        c = float(np.corrcoef(a, b)[0, 1])
        if math.isfinite(c):
            out.append((ii, c))
    return out


def realized_indices_for_as_of(
    dataset: AlphaDataset,
    as_of_date_idx: int,
    train_idx: np.ndarray,
    *,
    label_cutoff_row: int | None = None,
) -> np.ndarray:
    """Training indices whose forward label is realized by ``as_of_date_idx``.

    Uses both ``rows + horizon <= rows[as_of]`` and an optional
    ``label_cutoff_row`` (e.g. purge boundary before a test window).
    """
    train = np.asarray(train_idx, dtype=np.int64)
    cutoff = int(dataset.rows[int(as_of_date_idx)])
    if label_cutoff_row is not None:
        cutoff = min(cutoff, int(label_cutoff_row))
    ok = (dataset.rows[train] + int(dataset.horizon)) <= cutoff
    return train[ok]


def hac_t_and_p(series: list[float], lag: int) -> tuple[float | None, float | None]:
    x = np.asarray([v for v in series if v is not None and math.isfinite(v)], dtype=np.float64)
    n = len(x)
    if n < 5:
        return None, None
    mu = float(x.mean())
    u = x - mu
    gamma0 = float(np.dot(u, u) / n)
    var = gamma0
    max_lag = min(int(lag), n - 1)
    for k in range(1, max_lag + 1):
        w = 1.0 - k / (max_lag + 1.0)
        var += 2.0 * w * float(np.dot(u[k:], u[:-k]) / n)
    se = math.sqrt(max(var, 0.0) / n)
    if se <= 0:
        return None, None
    t = mu / se
    try:
        from scipy.stats import norm

        p = float(2.0 * norm.sf(abs(t)))
    except Exception:  # noqa: BLE001
        p = float(math.erfc(abs(t) / math.sqrt(2.0)))
    return float(t), p


def _exp_weighted_mean(values: np.ndarray, halflife: float) -> float:
    n = len(values)
    if n == 0:
        return 0.0
    lam = 0.5 ** (1.0 / max(float(halflife), 1e-6))
    w = lam ** np.arange(n - 1, -1, -1, dtype=np.float64)
    return float((w @ values) / w.sum())


def compute_ic_weights_as_of(
    dataset: AlphaDataset,
    factors: list[str],
    *,
    as_of_date_idx: int,
    train_idx: np.ndarray,
    method: str = "ic",
    lookback: int | None = None,
    halflife: float = 26.0,
    label_cutoff_row: int | None = None,
    min_dates: int = 20,
    min_names: int = 30,
    cov_ridge: float = 1e-3,
) -> dict[str, Any]:
    """Compute direction-aligned factor weights from labels realized by as_of.

    ``method`` in ``ic | icir | exp_ic | cov_adj``.  Only dates satisfying
    ``rows[s] + horizon <= rows[as_of]`` (and ``label_cutoff_row``) are used;
    no future/unrealized label can influence the weights.
    """
    used = realized_indices_for_as_of(
        dataset, as_of_date_idx, train_idx, label_cutoff_row=label_cutoff_row
    )
    used = np.sort(used)
    if lookback is not None and len(used) > int(lookback):
        used = used[-int(lookback):]
    series_map: dict[str, list[tuple[int, float]]] = {}
    stats: dict[str, dict[str, Any]] = {}
    directions: dict[str, int] = {}
    for f in factors:
        s = ic_series_for_factor(dataset, f, used, min_names=min_names)
        series_map[f] = s
        vals = np.array([v for _, v in s], dtype=np.float64)
        if len(vals) >= 2:
            mean = float(vals.mean())
            sd = float(vals.std(ddof=1))
            icir = mean / sd if sd > 0 else 0.0
            t, p = hac_t_and_p(vals.tolist(), max(int(dataset.horizon) - 1, 0))
            exp_mean = _exp_weighted_mean(vals, halflife)
        elif len(vals) == 1:
            mean, sd, icir, t, p, exp_mean = float(vals[0]), None, None, None, None, float(vals[0])
        else:
            mean = sd = icir = t = p = exp_mean = None
        stats[f] = {
            "n_dates": int(len(vals)),
            "mean_ic": mean,
            "std_ic": sd,
            "icir": icir,
            "hac_t": t,
            "hac_p": p,
            "exp_weighted_ic": exp_mean,
        }
        directions[f] = 1 if (mean is not None and mean >= 0) else -1
    valid_factors = [
        f
        for f in factors
        if stats[f]["n_dates"] >= int(min_dates)
        and stats[f]["mean_ic"] is not None
        and abs(float(stats[f]["mean_ic"])) > 0
        and (method != "icir" or (stats[f]["icir"] is not None))
    ]
    raw: dict[str, float] = {f: 0.0 for f in factors}
    if method == "cov_adj":
        # cross-sectional factor-score correlation matrix on realized dates,
        # combined with the realized IC vector (ridge-regularized inv(Sigma) IC)
        valid_use = valid_factors or []
        k = len(valid_use)
        if k:
            corr_sum = np.zeros((k, k), dtype=np.float64)
            corr_n = 0
            dates_use = used[-min(len(used), 52):]
            for i in dates_use:
                ii = int(i)
                cols = []
                for f in valid_use:
                    mat = dataset.features.get(f)
                    if mat is None:
                        cols = []
                        break
                    z, ok = cross_sectional_transform(
                        mat[ii], dataset.eligible[ii], method="zscore"
                    )
                    z = np.where(ok, directions[f] * z, np.nan)
                    cols.append(z)
                if not cols:
                    continue
                okall = np.ones(dataset.n_syms, dtype=bool)
                for c in cols:
                    okall &= np.isfinite(c)
                if okall.sum() < max(30, k + 5):
                    continue
                arr = np.vstack([c[okall] for c in cols])
                if arr.shape[1] < 5:
                    continue
                c_mat = np.corrcoef(arr)
                if np.isfinite(c_mat).all():
                    corr_sum += c_mat
                    corr_n += 1
            m_vec = np.array(
                [abs(float(stats[f]["mean_ic"])) for f in valid_use], dtype=np.float64
            )
            c_avg = corr_sum / corr_n if corr_n > 0 else np.eye(k)
            c_avg = c_avg + float(cov_ridge) * np.eye(k)
            try:
                sol = np.linalg.solve(c_avg, m_vec)
            except np.linalg.LinAlgError:
                sol = np.linalg.pinv(c_avg) @ m_vec
            sol = np.maximum(sol, 0.0)
            if sol.sum() <= 0:
                sol = m_vec.copy()
            for j, f in enumerate(valid_use):
                raw[f] = float(sol[j])
    else:
        for f in valid_factors:
            if method == "ic":
                raw[f] = abs(float(stats[f]["mean_ic"]))
            elif method == "icir":
                raw[f] = abs(float(stats[f]["icir"]))
            elif method == "exp_ic":
                raw[f] = abs(float(stats[f]["exp_weighted_ic"]))
            else:
                raw[f] = abs(float(stats[f]["mean_ic"]))
    total = sum(raw.values())
    weights = {f: (raw[f] / total if total > 0 else 0.0) for f in factors}
    out_stats = {
        f: {**stats[f], "direction": directions[f], "weight": weights[f]} for f in factors
    }
    return {
        "weights": weights,
        "directions": directions,
        "stats": out_stats,
        "valid_factors": valid_factors,
        "weight_method": method,
        "n_dates_used_max": max([stats[f]["n_dates"] for f in factors] or [0]),
        "as_of_date_idx": int(as_of_date_idx),
        "as_of_date": str(dataset.dates[int(as_of_date_idx)]),
        "label_cutoff_row": (
            int(label_cutoff_row) if label_cutoff_row is not None else None
        ),
    }


def compute_factor_correlations(
    dataset: AlphaDataset,
    factors: list[str],
    indices: np.ndarray,
    *,
    min_names: int = 30,
) -> tuple[np.ndarray, np.ndarray]:
    """Average cross-sectional rank correlation matrix and observation counts."""
    k = len(factors)
    corr_sum = np.zeros((k, k), dtype=np.float64)
    obs = np.zeros((k, k), dtype=np.int64)
    for i in indices:
        ii = int(i)
        ranked = []
        ok_list = []
        for f in factors:
            mat = dataset.features.get(f)
            if mat is None:
                ranked.append(None)
                ok_list.append(None)
                continue
            v = mat[ii]
            ok = dataset.eligible[ii] & np.isfinite(v)
            r = np.full(dataset.n_syms, np.nan)
            if ok.sum() >= min_names:
                r[ok] = _rank01(v[ok].astype(np.float64))
            ranked.append(r)
            ok_list.append(ok)
        for a in range(k):
            if ranked[a] is None:
                continue
            for b in range(a, k):
                if ranked[b] is None:
                    continue
                ok = np.isfinite(ranked[a]) & np.isfinite(ranked[b])
                if ok.sum() < min_names:
                    continue
                x, y = ranked[a][ok], ranked[b][ok]
                if np.std(x) <= 0 or np.std(y) <= 0:
                    continue
                c = float(np.corrcoef(x, y)[0, 1])
                if np.isfinite(c):
                    corr_sum[a, b] += c
                    corr_sum[b, a] += c
                    obs[a, b] += 1
                    if a != b:
                        obs[b, a] += 1
    out = np.full((k, k), np.nan)
    for a in range(k):
        for b in range(k):
            if obs[a, b] > 0:
                out[a, b] = corr_sum[a, b] / obs[a, b]
    return out, obs
