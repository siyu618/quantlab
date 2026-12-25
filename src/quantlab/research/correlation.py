"""Factor correlation, redundancy, clustering and incremental prediction.

All pairwise correlations are daily cross-sectional correlations averaged over
the window dates (Pearson on raw factor values; Spearman via full-cross-section
average ranks), plus optional rolling pair correlation and correlation of
factor long-short return series (top-decile minus bottom-decile forward
returns).  Orthogonalisation is a per-date cross-sectional OLS with intercept:
``resid = y - mean(y) - (cov(x,y)/var(x)) * (x - mean(x))``.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from quantlab.research.common import pearson_rows, rank_rows, round_or_none


@dataclass
class CorrelationConfig:
    min_obs: int = 20
    high_corr_threshold: float = 0.7
    rolling_window: int = 60
    cluster_distance: float = 0.5
    top_fraction: float = 0.10
    include_incremental: bool = True


def orthogonalize_rows(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Per-row OLS residual of ``y`` on ``x`` with intercept (NaN preserved)."""
    y = np.asarray(y, dtype=np.float64)
    x = np.asarray(x, dtype=np.float64)
    mask = np.isfinite(x) & np.isfinite(y)
    n = mask.sum(axis=1).astype(np.float64)
    xv = np.where(mask, x, 0.0)
    yv = np.where(mask, y, 0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mx = xv.sum(axis=1) / np.maximum(n, 1.0)
        my = yv.sum(axis=1) / np.maximum(n, 1.0)
        dx = np.where(mask, xv - mx[:, None], 0.0)
        dy = np.where(mask, yv - my[:, None], 0.0)
        var = (dx * dx).sum(axis=1)
        cov = (dx * dy).sum(axis=1)
        beta = np.where(var > 0, cov / var, 0.0)
        resid = dy - beta[:, None] * dx
    return np.where(mask, resid, np.nan)


def _pair_corr_summary(a: np.ndarray, b: np.ndarray, min_obs: int) -> np.ndarray:
    a64 = a if a.dtype == np.float64 else a.astype(np.float64)
    b64 = b if b.dtype == np.float64 else b.astype(np.float64)
    return pearson_rows(a64, b64, min_count=min_obs)


def _flat_corr(a: np.ndarray, b: np.ndarray) -> float | None:
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() <= 10:
        return None
    x = a[m]
    y = b[m]
    if np.std(x) == 0 or np.std(y) == 0:
        return None
    return round_or_none(float(np.corrcoef(x, y)[0, 1]))


def _agglomerative_clusters(
    names: list[str], corr: np.ndarray, distance_threshold: float
) -> list[dict[str, Any]]:
    clusters: list[list[str]] = [[n] for n in names]
    if len(names) <= 1:
        return [{"cluster": i + 1, "factors": c} for i, c in enumerate(clusters)]
    dist = 1.0 - np.abs(corr)
    members = [[i] for i in range(len(names))]
    active = list(range(len(names)))
    # average-linkage using matrix of distances on original members
    while len(active) > 1:
        best = None
        for ai in range(len(active)):
            for bi in range(ai + 1, len(active)):
                ca, cb = active[ai], active[bi]
                d = float(np.nanmean(dist[np.ix_(members[ca], members[cb])]))
                if not np.isfinite(d):
                    continue
                if best is None or d < best[0]:
                    best = (d, ca, cb)
        if best is None:
            break
        d, ca, cb = best
        if d > distance_threshold:
            break
        members[ca] = members[ca] + members[cb]
        active.remove(cb)
    return [
        {"cluster": i + 1, "factors": [names[j] for j in members[c]]}
        for i, c in enumerate(active)
    ]


def correlation_analysis(
    factors: dict[str, np.ndarray],
    forward: np.ndarray,
    dates: list[dt.date],
    *,
    higher_is_better: dict[str, bool] | None = None,
    config: CorrelationConfig | None = None,
    style_exposures: dict[str, np.ndarray] | None = None,
) -> dict[str, Any]:
    cfg = config or CorrelationConfig()
    names = list(factors.keys())
    if len(names) < 2:
        raise ValueError("correlation analysis requires at least two factors")
    n = len(names)
    Tw = next(iter(factors.values())).shape[0]
    pearson_mean = np.full((n, n), np.nan)
    pearson_median = np.full((n, n), np.nan)
    spearman_mean = np.full((n, n), np.nan)
    np.fill_diagonal(pearson_mean, 1.0)
    np.fill_diagonal(pearson_median, 1.0)
    np.fill_diagonal(spearman_mean, 1.0)
    ranks = {}
    for name in names:
        r = rank_rows(factors[name])
        ranks[name] = r
    pair_rows: list[dict[str, Any]] = []
    pair_series: dict[tuple[str, str], np.ndarray] = {}
    for i in range(n):
        for j in range(i + 1, n):
            a, b = names[i], names[j]
            p = _pair_corr_summary(factors[a], factors[b], cfg.min_obs)
            s = _pair_corr_summary(ranks[a], ranks[b], cfg.min_obs)
            pf = p[np.isfinite(p)]
            sf = s[np.isfinite(s)]
            pearson_mean[i, j] = pearson_mean[j, i] = float(pf.mean()) if pf.size else np.nan
            pearson_median[i, j] = pearson_median[j, i] = float(np.median(pf)) if pf.size else np.nan
            spearman_mean[i, j] = spearman_mean[j, i] = float(sf.mean()) if sf.size else np.nan
            pair_series[(a, b)] = p
            pair_rows.append(
                {
                    "factor_a": a,
                    "factor_b": b,
                    "pearson_mean": round_or_none(pearson_mean[i, j]),
                    "pearson_median": round_or_none(pearson_median[i, j]),
                    "spearman_mean": round_or_none(spearman_mean[i, j]),
                    "abs_corr": round_or_none(abs(pearson_mean[i, j])) if np.isfinite(pearson_mean[i, j]) else None,
                    "n_dates": int(pf.size),
                }
            )
    # factor long-short return series (top decile minus bottom decile)
    direction = higher_is_better or {name: True for name in names}
    ls_returns: dict[str, np.ndarray] = {}
    for name in names:
        f = factors[name]
        # reuse the ascending full-cross-section average ranks computed above
        asc = ranks[name]
        n_valid = np.isfinite(asc).sum(axis=1, keepdims=True).astype(np.float64)
        with np.errstate(invalid="ignore"):
            frac_asc = (asc - 1.0) / np.maximum(n_valid, 1.0)
        if direction.get(name, True):
            top_m = np.isfinite(frac_asc) & (frac_asc >= 1.0 - cfg.top_fraction)
            bot_m = np.isfinite(frac_asc) & (frac_asc < cfg.top_fraction)
        else:
            top_m = np.isfinite(frac_asc) & (frac_asc < cfg.top_fraction)
            bot_m = np.isfinite(frac_asc) & (frac_asc >= 1.0 - cfg.top_fraction)
        rv = np.isfinite(forward) & np.isfinite(f)
        top_m &= rv
        bot_m &= rv
        fwd64 = forward.astype(np.float64)
        n_top = top_m.sum(axis=1)
        n_bot = bot_m.sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            top_ret = np.where(n_top > 0, (np.where(top_m, fwd64, 0.0)).sum(axis=1) / np.maximum(n_top, 1), np.nan)
            bot_ret = np.where(n_bot > 0, (np.where(bot_m, fwd64, 0.0)).sum(axis=1) / np.maximum(n_bot, 1), np.nan)
        ls_returns[name] = top_ret - bot_ret
    ls_corr_mean = np.full((n, n), np.nan)
    np.fill_diagonal(ls_corr_mean, 1.0)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = names[i], names[j]
            x = ls_returns[a]
            y = ls_returns[b]
            m = np.isfinite(x) & np.isfinite(y)
            if m.sum() >= 3 and np.std(x[m]) > 0 and np.std(y[m]) > 0:
                c = float(np.corrcoef(x[m], y[m])[0, 1])
                ls_corr_mean[i, j] = ls_corr_mean[j, i] = c
    # high-correlation pairs & classifications
    high_pairs = []
    threshold = float(cfg.high_corr_threshold)
    for row in pair_rows:
        c = row["pearson_mean"]
        if c is not None and abs(c) >= threshold:
            a, b = row["factor_a"], row["factor_b"]
            if c <= -0.95:
                kind = "opposite_direction_equivalent"
            elif c >= 0.999:
                kind = "identical_or_scaled"
            else:
                # common prefix (same base family different parameter)
                pa = "_".join(a.split("_")[:-1])
                pb = "_".join(b.split("_")[:-1])
                kind = "same_family_different_parameters" if pa == pb and pa else "high_correlation"
            high_pairs.append(
                {
                    "factor_a": a,
                    "factor_b": b,
                    "correlation": c,
                    "spearman": row["spearman_mean"],
                    "classification": kind,
                }
            )
    clusters = _agglomerative_clusters(names, pearson_mean, cfg.cluster_distance)
    # orthogonalisation / incremental prediction for the most correlated pairs
    incremental_rows: list[dict[str, Any]] = []
    if cfg.include_incremental:
        ic_base: dict[str, float | None] = {}
        for name in names:
            ic = pearson_rows(factors[name], forward, min_count=cfg.min_obs)
            ic = ic[np.isfinite(ic)]
            ic_base[name] = round_or_none(float(ic.mean())) if ic.size else None
        candidates = sorted(
            [r for r in pair_rows if r["pearson_mean"] is not None],
            key=lambda r: -abs(r["pearson_mean"]),
        )[: min(len(pair_rows), 30)]
        seen: set[tuple[str, str]] = set()
        for r in candidates:
            key = (r["factor_a"], r["factor_b"])
            if key in seen:
                continue
            seen.add(key)
            a, b = key
            for target, base in ((b, a), (a, b)):
                resid = orthogonalize_rows(factors[target], factors[base])
                joint_mask = np.isfinite(resid) & np.isfinite(forward)
                icr = pearson_rows(resid, forward, mask=joint_mask, min_count=cfg.min_obs)
                icr = icr[np.isfinite(icr)]
                residual_ic = round_or_none(float(icr.mean())) if icr.size else None
                orig_on_joint = pearson_rows(factors[target], forward, mask=joint_mask, min_count=cfg.min_obs)
                orig_on_joint = orig_on_joint[np.isfinite(orig_on_joint)]
                base_ic = round_or_none(float(orig_on_joint.mean())) if orig_on_joint.size else None
                gain = (
                    round_or_none(residual_ic - base_ic)
                    if residual_ic is not None and base_ic is not None
                    else None
                )
                incremental_rows.append(
                    {
                        "factor": target,
                        "orthogonalized_against": base,
                        "original_ic": base_ic,
                        "residual_ic": residual_ic,
                        "incremental_ic_gain": gain,
                        "input_correlation": _flat_corr(factors[target], factors[base]),
                        "note": "cross-sectional OLS residual with intercept; Pearson IC",
                    }
                )
    # rolling pair correlation (default: all pairs if <= 15 factors else top 10 pairs)
    rolling_rows: list[dict[str, Any]] = []
    pairs_for_rolling = sorted(
        [(k, v) for k, v in pair_series.items()],
        key=lambda kv: -abs(pearson_mean[names.index(kv[0][0]), names.index(kv[0][1])])
        if np.isfinite(pearson_mean[names.index(kv[0][0]), names.index(kv[0][1])])
        else 0.0,
    )[: (len(pair_series) if n <= 15 else 10)]
    w = max(2, int(cfg.rolling_window))
    for (a, b), series in pairs_for_rolling:
        cs = np.nan_to_num(series, nan=0.0)
        cnt = np.isfinite(series).astype(np.float64)
        cm = cnt.cumsum()
        csum = cs.cumsum()
        # simple rolling mean of available values over last w dates
        for t in range(w - 1, Tw):
            lo = t - w + 1
            c = cm[t] - (cm[lo - 1] if lo > 0 else 0.0)
            if c >= w:
                s = csum[t] - (csum[lo - 1] if lo > 0 else 0.0)
                rolling_rows.append(
                    {"date": dates[t], "factor_a": a, "factor_b": b, "rolling_corr": round_or_none(s / c)}
                )
    # style exposures
    style_rows: list[dict[str, Any]] = []
    if style_exposures:
        for name in names:
            row: dict[str, Any] = {"factor": name}
            for sname, smat in style_exposures.items():
                c = pearson_rows(factors[name], smat, min_count=cfg.min_obs)
                c = c[np.isfinite(c)]
                row[f"corr_with_{sname}"] = round_or_none(float(c.mean())) if c.size else None
            style_rows.append(row)

    # matrix frames in long format
    mat_rows: list[dict[str, Any]] = []
    ls_rows: list[dict[str, Any]] = []
    for i in range(n):
        for j in range(n):
            mat_rows.append(
                {
                    "factor_a": names[i],
                    "factor_b": names[j],
                    "pearson_mean": round_or_none(pearson_mean[i, j]),
                    "pearson_median": round_or_none(pearson_median[i, j]),
                    "spearman_mean": round_or_none(spearman_mean[i, j]),
                    "long_short_return_corr": round_or_none(ls_corr_mean[i, j]),
                }
            )
            if i < j:
                ls_rows.append(
                    {
                        "factor_a": names[i],
                        "factor_b": names[j],
                        "long_short_return_corr": round_or_none(ls_corr_mean[i, j]),
                    }
                )
    summary = {
        "factors": names,
        "n_dates": len(dates),
        "high_corr_pairs": high_pairs,
        "clusters": clusters,
        "incremental_prediction": incremental_rows,
        "style_exposure": style_rows,
        "correlation_definitions": {
            "pearson": "mean daily cross-sectional Pearson correlation over common valid stocks",
            "spearman": "mean daily Pearson correlation of average ranks (ties averaged)",
            "long_short_return_corr": "Pearson correlation across dates of top-decile minus bottom-decile forward returns",
            "orthogonalization": "per-date cross-sectional OLS with intercept; residual IC = Pearson IC of residual",
        },
    }
    return {
        "summary": summary,
        "pair_frame": pl.DataFrame(pair_rows) if pair_rows else pl.DataFrame(),
        "matrix_frame": pl.DataFrame(mat_rows) if mat_rows else pl.DataFrame(),
        "long_short_corr_frame": pl.DataFrame(ls_rows) if ls_rows else pl.DataFrame(),
        "rolling_frame": pl.DataFrame(rolling_rows) if rolling_rows else pl.DataFrame(),
        "incremental_frame": pl.DataFrame(incremental_rows) if incremental_rows else pl.DataFrame(),
        "style_frame": pl.DataFrame(style_rows) if style_rows else pl.DataFrame(),
        "pearson_matrix": pearson_mean,
        "spearman_matrix": spearman_mean,
        "long_short_corr_matrix": ls_corr_mean,
        "factor_return_series": ls_returns,
    }
