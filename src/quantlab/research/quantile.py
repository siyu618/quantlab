"""Quantile group analysis with non-overlapping NAV construction.

Group convention: groups are numbered 1..G by ascending factor value
(1 = lowest factor value, G = highest).  For factors whose metadata direction is
``lower_is_better`` the caller reverses the values so "top" always means the
economically favourable end.

Overlapping H-day forward returns are **never** compounded daily.  Cumulative
NAV for a group is built from **non-overlapping** rebalance dates spaced H
trading days apart (each period holds the group for H days and earns its
H-day forward return).  Daily cross-sectional group means are also reported for
monotonicity / stability, but they are overlapping statistics, not a tradable
NAV.  Theoretical long-short = top-minus-bottom mean forward return (not a
tradable portfolio); long-only top group uses the non-overlapping NAV.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from quantlab.research.common import (
    ascending_ranks_rows,
    newey_west_tstat,
    rank_rows,
    round_or_none,
)
from quantlab.research.ic import HD


@dataclass
class QuantileConfig:
    n_groups: int = 10
    min_obs: int = 20
    include_median: bool = True
    include_characteristics: bool = True


def assign_quantiles(
    factor: np.ndarray, n_groups: int, *, min_obs: int = 10
) -> tuple[np.ndarray, np.ndarray]:
    """Assign 0-based quantile bins (ascending factor) and 1-based ascending ranks."""
    ranks = ascending_ranks_rows(factor, min_count=min_obs)
    counts = np.isfinite(ranks).sum(axis=1, keepdims=True).astype(np.float64)
    with np.errstate(invalid="ignore"):
        bins = np.floor((ranks - 1.0) * n_groups / np.maximum(counts, 1.0)).astype(np.int64)
    bins = np.where(np.isfinite(ranks), np.clip(bins, 0, n_groups - 1), -1)
    return bins, ranks


def _segment_median(values: np.ndarray, keys: np.ndarray, n_keys: int) -> np.ndarray:
    out = np.full(n_keys, np.nan, dtype=np.float64)
    if values.size == 0:
        return out
    order = np.lexsort((values, keys))
    ks = keys[order]
    vs = values[order]
    # segment boundaries
    change = np.flatnonzero(ks[1:] != ks[:-1]) + 1
    starts = np.concatenate([[0], change])
    ends = np.concatenate([change, [ks.size]])
    uniq = ks[starts]
    for s, e, k in zip(starts, ends, uniq, strict=True):
        seg = vs[s:e]
        out[k] = float(np.median(seg))
    return out


def _nav_stats(period_returns: np.ndarray, horizon: int) -> dict[str, Any]:
    r = np.asarray(period_returns, dtype=np.float64)
    r = r[np.isfinite(r)]
    n = r.size
    if n == 0:
        return {
            "n_periods": 0,
            "cumulative_return": None,
            "annualized_return": None,
            "volatility": None,
            "sharpe": None,
            "max_drawdown": None,
            "win_rate": None,
        }
    nav = np.cumprod(1.0 + r)
    total = float(nav[-1] - 1.0)
    ann = float(nav[-1] ** (HD / (horizon * n)) - 1.0) if nav[-1] > 0 else -1.0
    vol = float(r.std(ddof=1) * math.sqrt(HD / horizon)) if n > 1 else 0.0
    sharpe = float((r.mean() / r.std(ddof=1)) * math.sqrt(HD / horizon)) if n > 1 and r.std(ddof=1) > 0 else 0.0
    peaks = np.maximum.accumulate(np.concatenate([[1.0], nav]))
    path = np.concatenate([[1.0], nav])
    dd = float(np.min(path / peaks - 1.0))
    return {
        "n_periods": int(n),
        "cumulative_return": total,
        "annualized_return": ann,
        "volatility": vol,
        "sharpe": sharpe,
        "max_drawdown": dd,
        "win_rate": float((r > 0).mean()),
    }


def quantile_analysis(
    factor: np.ndarray,
    forward: np.ndarray,
    dates: list[dt.date],
    *,
    horizon: int = 5,
    config: QuantileConfig | None = None,
    universe_return: np.ndarray | None = None,
    future_delisted: np.ndarray | None = None,
    st_matrix: np.ndarray | None = None,
    amount: np.ndarray | None = None,
    price: np.ndarray | None = None,
    volatility: np.ndarray | None = None,
    executable: np.ndarray | None = None,
) -> dict[str, Any]:
    """Quantile group returns, risk, composition, NAV and monotonicity."""
    cfg = config or QuantileConfig()
    G = int(cfg.n_groups)
    if G < 2:
        raise ValueError("n_groups must be >= 2")
    Tw, S = factor.shape
    if Tw == 0:
        raise ValueError("empty factor matrix")
    bins, ranks = assign_quantiles(factor, G, min_obs=cfg.min_obs)
    # cells only participate when the cross-section has enough valid observations
    factor_valid = np.isfinite(factor) & (bins >= 0)
    ret_valid = np.isfinite(forward) & factor_valid
    ti, si = np.nonzero(factor_valid)
    f_bins = bins[ti, si]
    total_groups = Tw * G
    idx_f = ti * G + f_bins
    counts_f = np.bincount(idx_f, minlength=total_groups)
    ti_v, si_v = np.nonzero(ret_valid)
    b_v = bins[ti_v, si_v]
    idx_v = ti_v * G + b_v
    r_v = forward[ti_v, si_v].astype(np.float64)
    counts_v = np.bincount(idx_v, minlength=total_groups)
    sums_v = np.bincount(idx_v, weights=r_v, minlength=total_groups)
    with np.errstate(invalid="ignore", divide="ignore"):
        means_grid = np.where(counts_v > 0, sums_v / np.maximum(counts_v, 1), np.nan).reshape(Tw, G)
    counts_grid = counts_v.reshape(Tw, G)
    missing_counts = np.bincount(idx_f, minlength=total_groups) - counts_v
    missing_grid = missing_counts.reshape(Tw, G)

    # optional composition characteristics (computed on all factor-valid rows)
    delisted_grid = st_grid = st_unknown_grid = amt_grid = px_grid = vol_grid = None
    amt_med_grid = px_med_grid = None
    if cfg.include_characteristics:
        if future_delisted is not None:
            w = future_delisted[ti, si].astype(np.float64)
            delisted_grid = np.bincount(idx_f, weights=w, minlength=total_groups).reshape(Tw, G)
        if st_matrix is not None:
            stv = st_matrix[ti, si]
            st_grid = np.bincount(idx_f, weights=(stv == 1).astype(np.float64), minlength=total_groups).reshape(Tw, G)
            st_unknown_grid = np.bincount(
                idx_f, weights=(stv == -1).astype(np.float64), minlength=total_groups
            ).reshape(Tw, G)
        if amount is not None:
            av = np.nan_to_num(amount[ti, si].astype(np.float64), nan=0.0)
            amt_grid = np.bincount(idx_f, weights=av, minlength=total_groups).reshape(Tw, G)
            if cfg.include_median:
                med = _segment_median(av, idx_f, total_groups)
                amt_med_grid = med.reshape(Tw, G)
        if price is not None:
            pv = np.nan_to_num(price[ti, si].astype(np.float64), nan=0.0)
            px_grid = np.bincount(idx_f, weights=pv, minlength=total_groups).reshape(Tw, G)
            if cfg.include_median:
                px_med_grid = _segment_median(pv, idx_f, total_groups).reshape(Tw, G)
        if volatility is not None:
            vv = np.nan_to_num(volatility[ti, si].astype(np.float64), nan=0.0)
            vol_grid = np.bincount(idx_f, weights=vv, minlength=total_groups).reshape(Tw, G)

    if universe_return is None:
        with np.errstate(invalid="ignore"):
            universe_return = np.nanmean(forward, axis=1)
    univ = np.asarray(universe_return, dtype=np.float64)
    rebal_rows = np.arange(0, Tw, max(int(horizon), 1))
    nav_dates = [dates[int(r)] for r in rebal_rows if int(r) < len(dates)]

    group_rows: list[dict[str, Any]] = []
    nav_rows: list[dict[str, Any]] = []
    for g in range(G):
        gm = means_grid[:, g]
        valid = np.isfinite(gm)
        mean_ret = float(np.nanmean(gm)) if valid.any() else None
        nav_periods = means_grid[rebal_rows, g] if rebal_rows.size else np.array([])
        nav = _nav_stats(nav_periods, int(horizon))
        rel = (gm - univ)[valid]
        row: dict[str, Any] = {
            "quantile": g + 1,
            "mean_forward_return": round_or_none(mean_ret),
            "median_forward_return": None,
            "n_dates": int(valid.sum()),
            "avg_stocks_per_date": round(float(counts_grid[:, g].mean()), 2),
            "missing_returns_total": int(missing_grid[:, g].sum()),
            "missing_returns_ratio": round(
                float(missing_grid[:, g].sum() / max(counts_grid[:, g].sum() + missing_grid[:, g].sum(), 1)), 6
            ),
            "win_rate": nav["win_rate"],
            "nav": nav,
            "excess_vs_universe": round_or_none(float(rel.mean())) if rel.size else None,
            "group_return_std": round_or_none(float(gm[valid].std(ddof=1))) if valid.sum() > 1 else None,
        }
        # median of all observation-level forward returns in the group
        if cfg.include_median:
            seg_keys = np.flatnonzero(b_v == g)
            row["median_forward_return"] = (
                round_or_none(float(np.median(r_v[seg_keys]))) if seg_keys.size else None
            )
        if delisted_grid is not None:
            tot = np.maximum(counts_f.reshape(Tw, G)[:, g], 1)
            row["future_delisted_ratio"] = round_or_none(float((delisted_grid[:, g] / tot).mean()))
        if st_grid is not None:
            tot = np.maximum(counts_f.reshape(Tw, G)[:, g], 1)
            row["st_ratio"] = round_or_none(float((st_grid[:, g] / tot).mean()))
            if st_unknown_grid is not None:
                row["st_unknown_ratio"] = round_or_none(float((st_unknown_grid[:, g] / tot).mean()))
        if amt_grid is not None:
            tot = np.maximum(counts_f.reshape(Tw, G)[:, g], 1)
            row["mean_amount"] = round_or_none(float((amt_grid[:, g] / tot).mean()))
            if amt_med_grid is not None:
                vals_m = amt_med_grid[:, g]
                vals_m = vals_m[np.isfinite(vals_m)]
                row["median_amount"] = round_or_none(float(vals_m.mean())) if vals_m.size else None
        if px_grid is not None:
            tot = np.maximum(counts_f.reshape(Tw, G)[:, g], 1)
            row["mean_price"] = round_or_none(float((px_grid[:, g] / tot).mean()))
            if px_med_grid is not None:
                vals_p = px_med_grid[:, g]
                vals_p = vals_p[np.isfinite(vals_p)]
                row["median_price"] = round_or_none(float(vals_p.mean())) if vals_p.size else None
        if vol_grid is not None:
            tot = np.maximum(counts_f.reshape(Tw, G)[:, g], 1)
            row["mean_volatility"] = round_or_none(float((vol_grid[:, g] / tot).mean()))
        if executable is not None:
            ex = executable[ti, si].astype(np.float64)
            ex_grid = np.bincount(idx_f, weights=ex, minlength=total_groups).reshape(Tw, G)
            row["executable_ratio"] = round_or_none(float((ex_grid[:, g] / np.maximum(counts_f.reshape(Tw, G)[:, g], 1)).mean()))
        group_rows.append(row)
        # NAV path rows for charting
        nav_val = 1.0
        nav_rows.append({"quantile": g + 1, "date": dates[0] if dates else None, "nav": 1.0, "period_return": None})
        for d, r in zip(nav_dates, nav_periods, strict=True):
            if np.isfinite(r):
                nav_val *= 1.0 + float(r)
                nav_rows.append({"quantile": g + 1, "date": d, "nav": nav_val, "period_return": float(r)})

    # spread / long-short / monotonicity
    top = means_grid[:, G - 1] if G > 1 else np.full(Tw, np.nan)
    bottom = means_grid[:, 0]
    spread = top - bottom
    spread_valid = spread[np.isfinite(spread)]
    spread_nw_lag = max(int(horizon) - 1, 0)
    spread_nw = newey_west_tstat(spread, spread_nw_lag)
    group_means = np.array([row["mean_forward_return"] if row["mean_forward_return"] is not None else np.nan for row in group_rows], dtype=np.float64)
    group_idx = np.arange(1, G + 1, dtype=np.float64)
    ok = np.isfinite(group_means)
    monotonicity = None
    if ok.sum() >= 2:
        x = group_idx[ok]
        y = group_means[ok]
        if np.std(x) > 0 and np.std(y) > 0:
            monotonicity = float(np.corrcoef(x, y)[0, 1])
    # per-date rank correlation between group index and group mean (stability)
    gm_rank = np.full_like(means_grid, np.nan)
    for t in range(Tw):
        row = means_grid[t]
        m = np.isfinite(row)
        if m.sum() >= 2:
            r = rank_rows(row[None, m]).ravel()
            if np.std(r) > 0:
                gm_rank[t, m] = r
    per_date_mono = []
    for t in range(Tw):
        m = np.isfinite(means_grid[t]) & np.isfinite(gm_rank[t])
        if m.sum() >= 2:
            x = group_idx[m]
            y = gm_rank[t, m]
            if np.std(y) > 0:
                per_date_mono.append(float(np.corrcoef(x, y)[0, 1]))
    spread_nav_periods = spread[rebal_rows] if rebal_rows.size else np.array([])
    long_only = _nav_stats(top[rebal_rows], int(horizon)) if rebal_rows.size else _nav_stats(np.array([]), horizon)
    summary = {
        "horizon": int(horizon),
        "n_groups": G,
        "group_convention": "1 = lowest factor value, G = highest factor value (ascending)",
        "groups": group_rows,
        "top_minus_bottom": {
            "mean_forward_return": round_or_none(float(spread_valid.mean())) if spread_valid.size else None,
            "n_dates": int(spread_valid.size),
            "newey_west": {
                "lag": spread_nw["lag"],
                "t_stat": round_or_none(spread_nw["t_stat"]),
                "p_value": round_or_none(spread_nw["p_value"]),
            },
            "theoretical_long_short_nav": _nav_stats(spread_nav_periods, int(horizon)),
        },
        "long_only_top": {
            "group": G,
            "mean_forward_return": round_or_none(float(np.nanmean(top))) if np.isfinite(top).any() else None,
            "nav": long_only,
            "excess_vs_universe": round_or_none(
                float(np.nanmean(top - univ)) if np.isfinite(top - univ).any() else np.nan
            ),
        },
        "universe_mean_forward_return": round_or_none(float(np.nanmean(univ))) if np.isfinite(univ).any() else None,
        "monotonicity": {
            "spearman_group_index_vs_mean_return": round_or_none(monotonicity),
            "direction": (
                "increasing"
                if monotonicity is not None and monotonicity > 0.5
                else "decreasing"
                if monotonicity is not None and monotonicity < -0.5
                else "non_monotone"
                if monotonicity is not None
                else "insufficient"
            ),
            "per_date_spearman_mean": round_or_none(float(np.mean(per_date_mono))) if per_date_mono else None,
            "per_date_spearman_std": round_or_none(float(np.std(per_date_mono, ddof=1))) if len(per_date_mono) > 1 else None,
            "per_date_n": len(per_date_mono),
        },
        "overlapping_warning": (
            "group mean returns use overlapping H-day forward returns; cumulative NAV uses "
            "non-overlapping rebalances every H trading days; theoretical long-short is not a "
            "tradable portfolio"
        ),
    }
    # per-date long table
    per_date_rows: list[dict[str, Any]] = []
    for t in range(Tw):
        for g in range(G):
            if counts_f[t * G + g] <= 0:
                continue
            per_date_rows.append(
                {
                    "date": dates[t],
                    "quantile": g + 1,
                    "mean_forward_return": round_or_none(means_grid[t, g]),
                    "n": int(counts_grid[t, g]),
                    "missing": int(missing_grid[t, g]),
                }
            )
    summary_frame = pl.DataFrame(
        [
            {
                "quantile": r["quantile"],
                "mean_forward_return": r["mean_forward_return"],
                "median_forward_return": r.get("median_forward_return"),
                "n_dates": r["n_dates"],
                "avg_stocks_per_date": r.get("avg_stocks_per_date"),
                "missing_returns_ratio": r.get("missing_returns_ratio"),
                "win_rate": r.get("win_rate"),
                "cumulative_return": (r["nav"] or {}).get("cumulative_return"),
                "annualized_return": (r["nav"] or {}).get("annualized_return"),
                "volatility": (r["nav"] or {}).get("volatility"),
                "sharpe": (r["nav"] or {}).get("sharpe"),
                "max_drawdown": (r["nav"] or {}).get("max_drawdown"),
                "excess_vs_universe": r.get("excess_vs_universe"),
                "future_delisted_ratio": r.get("future_delisted_ratio"),
                "st_ratio": r.get("st_ratio"),
                "mean_amount": r.get("mean_amount"),
                "mean_price": r.get("mean_price"),
                "mean_volatility": r.get("mean_volatility"),
                "executable_ratio": r.get("executable_ratio"),
            }
            for r in group_rows
        ]
    )
    return {
        "summary": summary,
        "group_frame": summary_frame,
        "per_date_frame": pl.DataFrame(per_date_rows) if per_date_rows else pl.DataFrame(),
        "nav_frame": pl.DataFrame(nav_rows) if nav_rows else pl.DataFrame(),
        "means_grid": means_grid,
        "bins": bins,
        "ranks": ranks,
    }
