"""Extreme-rank and nonlinearity analysis.

Rank convention: "Top" is the favourable end of the factor according to its
direction (higher factor value for ``higher_is_better``; lowest value for
``lower_is_better``).  Rank 1 = best.  Both **cumulative** bands (Top 1-10,
Top 1-30, ...: overlapping) and **mutually exclusive** bands (Rank 1-10,
11-30, ...) are reported, plus percentile bands (Top 0.1%, 0.5%, 1%, 2%, 5%,
10%, 20%) in cumulative and exclusive forms.  The band family is always
labelled so cumulative and exclusive numbers are never conflated.

Post-hoc attributes (ST, later delisting, future suspension) are attribution
variables only and never used to construct groups or as signals.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from quantlab.research.common import ascending_ranks_rows, describe_series, rank_rows, round_or_none

CUMULATIVE_ABS = [
    ("Top 1-10", 1, 10),
    ("Top 1-30", 1, 30),
    ("Top 1-50", 1, 50),
    ("Top 1-100", 1, 100),
    ("Top 1-200", 1, 200),
    ("Top 1-300", 1, 300),
    ("Top 1-500", 1, 500),
    ("Top 1-1000", 1, 1000),
    ("Rest >1000", 1001, None),
]
EXCLUSIVE_ABS = [
    ("Rank 1-10", 1, 10),
    ("Rank 11-30", 11, 30),
    ("Rank 31-50", 31, 50),
    ("Rank 51-100", 51, 100),
    ("Rank 101-200", 101, 200),
    ("Rank 201-300", 201, 300),
    ("Rank 301-500", 301, 500),
    ("Rank 501-1000", 501, 1000),
    ("Rank >1000", 1001, None),
]
CUMULATIVE_PCT = [
    ("Top 0.1%", 0.001),
    ("Top 0.5%", 0.005),
    ("Top 1%", 0.01),
    ("Top 2%", 0.02),
    ("Top 5%", 0.05),
    ("Top 10%", 0.10),
    ("Top 20%", 0.20),
]
EXCLUSIVE_PCT = [
    ("Top 0-0.1%", 0.0, 0.001),
    ("Top 0.1-0.5%", 0.001, 0.005),
    ("Top 0.5-1%", 0.005, 0.01),
    ("Top 1-2%", 0.01, 0.02),
    ("Top 2-5%", 0.02, 0.05),
    ("Top 5-10%", 0.05, 0.10),
    ("Top 10-20%", 0.10, 0.20),
    ("Rest >20%", 0.20, 1.0),
]
TOP_N_CURVE = (1, 2, 3, 5, 10, 20, 30, 50, 100, 200, 300, 500, 1000)


@dataclass
class ExtremeConfig:
    horizons: tuple[int, ...] = (1, 5, 10, 20)
    n_value_bins: int = 50
    include_characteristics: bool = True
    min_obs: int = 10
    seed: int = 20260101


def _band_family_positions(
    desc_rank: np.ndarray, n_valid: np.ndarray, n_cells: int
) -> dict[str, list[tuple[str, np.ndarray]]]:
    """Return family -> ordered list of (label, flat cell positions).

    Cumulative families deliberately overlap; every band has its own positions
    array.  Exclusive families partition the factor-valid cells (with a Rest
    bucket) so their positions are disjoint.
    """
    families: dict[str, list[tuple[str, np.ndarray]]] = {}
    frac = np.where(n_valid > 0, (desc_rank - 1.0) / np.maximum(n_valid, 1.0), np.nan)
    fam: list[tuple[str, np.ndarray]] = []
    for label, lo, hi in CUMULATIVE_ABS:
        m = desc_rank >= lo if hi is None else ((desc_rank >= lo) & (desc_rank <= hi))
        fam.append((label, np.flatnonzero(m)))
    families["cumulative_absolute_rank"] = fam
    fam = []
    for label, lo, hi in EXCLUSIVE_ABS:
        m = desc_rank >= lo if hi is None else ((desc_rank >= lo) & (desc_rank <= hi))
        fam.append((label, np.flatnonzero(m)))
    families["exclusive_absolute_rank"] = fam
    fam = []
    finite_frac = np.isfinite(frac)
    for label, p in CUMULATIVE_PCT:
        fam.append((label, np.flatnonzero(finite_frac & (frac < p))))
    families["cumulative_percentile"] = fam
    fam = []
    for label, lo, hi in EXCLUSIVE_PCT:
        if hi >= 1.0:
            m = finite_frac & (frac >= lo) & (frac <= 1.0)
        else:
            m = finite_frac & (frac >= lo) & (frac < hi)
        fam.append((label, np.flatnonzero(m)))
    families["exclusive_percentile"] = fam
    return families


def _stats_for_values(vals: np.ndarray) -> dict[str, Any]:
    vals = vals[np.isfinite(vals)]
    if vals.size == 0:
        return {"n_obs": 0}
    d = describe_series(vals)
    out: dict[str, Any] = {
        "n_obs": int(vals.size),
        "mean": d["mean"],
        "median": d["median"],
        "std": d["std"],
        "min": d["min"],
        "max": d["max"],
        "p01": d.get("p01"),
        "p05": d.get("p05"),
        "p95": d.get("p95"),
        "p99": d.get("p99"),
        "prob_loss": float((vals < 0).mean()),
        "prob_below_-10pct": float((vals < -0.10).mean()),
        "prob_below_-20pct": float((vals < -0.20).mean()),
    }
    return out


def extreme_analysis(
    factor: np.ndarray,
    forward_by_horizon: dict[int, np.ndarray],
    dates: list[dt.date],
    *,
    higher_is_better: bool = True,
    config: ExtremeConfig | None = None,
    future_delisted_by_horizon: dict[int, np.ndarray] | None = None,
    st_matrix: np.ndarray | None = None,
    raw_close: np.ndarray | None = None,
    amount: np.ndarray | None = None,
    volatility: np.ndarray | None = None,
    has_bar: np.ndarray | None = None,
    executable_by_horizon: dict[int, np.ndarray] | None = None,
    suspended_by_horizon: dict[int, np.ndarray] | None = None,
    recent_gap: np.ndarray | None = None,
    ever_delisted: np.ndarray | None = None,
) -> dict[str, Any]:
    cfg = config or ExtremeConfig()
    Tw, S = factor.shape
    score = factor if higher_is_better else -factor
    factor_valid = np.isfinite(score)
    ti, si = np.nonzero(factor_valid)
    n_cells = ti.size
    if n_cells == 0:
        return {
            "summary": {"n_observations": 0},
            "groups_frame": pl.DataFrame(),
            "value_bins_frame": pl.DataFrame(),
            "heatmap_frame": pl.DataFrame(),
            "rank_curve_frame": pl.DataFrame(),
            "scatter_frame": pl.DataFrame(),
        }
    asc = ascending_ranks_rows(score, min_count=cfg.min_obs)
    n_valid_mat = np.isfinite(asc).sum(axis=1, keepdims=True).astype(np.float64)
    desc = np.where(np.isfinite(asc), n_valid_mat - asc + 1.0, np.nan)
    desc_flat = desc[ti, si]
    n_valid_flat = np.broadcast_to(n_valid_mat, (Tw, S))[ti, si]
    ok_rank = np.isfinite(desc_flat)
    # keep only cells with enough cross-section
    ti = ti[ok_rank]
    si = si[ok_rank]
    desc_flat = desc_flat[ok_rank]
    n_valid_flat = n_valid_flat[ok_rank]
    n_cells = ti.size
    dates_arr = np.array([d.toordinal() for d in dates])[ti]
    years_arr = np.array([d.year for d in dates])[ti]
    family_positions: dict[str, list[tuple[str, np.ndarray]]] = _band_family_positions(
        desc_flat, n_valid_flat, n_cells
    )

    # characteristics per group (factor-valid cells; horizon-independent except future delisted)
    char_cache: dict[str, dict[int, dict[str, Any]]] = {}
    if cfg.include_characteristics:
        for fam in family_positions:
            char_cache[fam] = {}
            for k, (_label, pos) in enumerate(family_positions[fam]):
                ch: dict[str, Any] = {}
                if pos.size == 0:
                    char_cache[fam][k] = ch
                    continue
                if st_matrix is not None:
                    sv = st_matrix[ti[pos], si[pos]]
                    ch["st_ratio"] = float((sv == 1).mean())
                    ch["st_unknown_ratio"] = float((sv == -1).mean())
                if raw_close is not None:
                    pv = raw_close[ti[pos], si[pos]]
                    pv = pv[np.isfinite(pv)]
                    if pv.size:
                        ch["price_mean"] = float(pv.mean())
                        ch["price_median"] = float(np.median(pv))
                if amount is not None:
                    av = amount[ti[pos], si[pos]]
                    av = av[np.isfinite(av)]
                    if av.size:
                        ch["amount_mean"] = float(av.mean())
                        ch["amount_median"] = float(np.median(av))
                if volatility is not None:
                    vv = volatility[ti[pos], si[pos]]
                    vv = vv[np.isfinite(vv)]
                    if vv.size:
                        ch["volatility_mean"] = float(vv.mean())
                if ever_delisted is not None:
                    ch["ever_delisted_symbol_ratio"] = float(
                        ever_delisted[si[pos]].astype(np.float64).mean()
                    )
                if recent_gap is not None:
                    ch["recent_gap20_ratio"] = float(
                        recent_gap[ti[pos], si[pos]].astype(np.float64).mean()
                    )
                char_cache[fam][k] = ch

    rows: list[dict[str, Any]] = []
    for h, forward in forward_by_horizon.items():
        ret_flat = forward[ti, si].astype(np.float64)
        future_del = (
            future_delisted_by_horizon.get(int(h))[ti, si].astype(np.float64)
            if future_delisted_by_horizon and int(h) in future_delisted_by_horizon
            else None
        )
        exec_mat = (
            executable_by_horizon.get(int(h))
            if executable_by_horizon and int(h) in executable_by_horizon
            else None
        )
        exec_flat = exec_mat[ti, si].astype(np.float64) if exec_mat is not None else None
        susp_mat = (
            suspended_by_horizon.get(int(h))
            if suspended_by_horizon and int(h) in suspended_by_horizon
            else None
        )
        susp_flat = susp_mat[ti, si].astype(np.float64) if susp_mat is not None else None
        for fam in family_positions:
            for k, (label, pos) in enumerate(family_positions[fam]):
                if pos.size == 0:
                    continue
                r = ret_flat[pos]
                rv = r[np.isfinite(r)]
                stats = _stats_for_values(rv)
                n_missing = int((~np.isfinite(r)).sum())
                row: dict[str, Any] = {
                    "band_family": fam,
                    "band": label,
                    "horizon": int(h),
                    "n_obs": stats.get("n_obs", 0),
                    "n_dates": int(np.unique(dates_arr[pos][np.isfinite(r)]).size) if rv.size else 0,
                    "n_dates_total": int(np.unique(dates_arr[pos]).size),
                    "avg_stocks_per_date": round(float(pos.size / max(np.unique(dates_arr[pos]).size, 1)), 2),
                    "missing_returns": n_missing,
                    "missing_returns_ratio": round_or_none(n_missing / max(pos.size, 1)),
                    "mean_forward_return": round_or_none(stats.get("mean")),
                    "median_forward_return": round_or_none(stats.get("median")),
                    "std_forward_return": round_or_none(stats.get("std")),
                    "p01": round_or_none(stats.get("p01")),
                    "p05": round_or_none(stats.get("p05")),
                    "p95": round_or_none(stats.get("p95")),
                    "p99": round_or_none(stats.get("p99")),
                    "prob_loss": round_or_none(stats.get("prob_loss")),
                    "prob_below_-10pct": round_or_none(stats.get("prob_below_-10pct")),
                    "prob_below_-20pct": round_or_none(stats.get("prob_below_-20pct")),
                }
                if future_del is not None:
                    row["future_delisted_ratio"] = round_or_none(float(future_del[pos].mean()))
                if exec_flat is not None:
                    row["executable_ratio"] = round_or_none(float(exec_flat[pos].mean()))
                if susp_flat is not None:
                    row["future_suspended_ratio"] = round_or_none(float(susp_flat[pos].mean()))
                if cfg.include_characteristics:
                    for ck, cv in char_cache.get(fam, {}).get(k, {}).items():
                        row[ck] = round_or_none(cv) if isinstance(cv, float) else cv
                rows.append(row)

    groups_frame = pl.DataFrame(rows) if rows else pl.DataFrame()

    # top-N cumulative curve (absolute ranks)
    curve_rows: list[dict[str, Any]] = []
    for h, forward in forward_by_horizon.items():
        ret_flat = forward[ti, si].astype(np.float64)
        for n in TOP_N_CURVE:
            m = desc_flat <= n
            if not m.any():
                continue
            rv = ret_flat[m]
            rv = rv[np.isfinite(rv)]
            curve_rows.append(
                {
                    "horizon": int(h),
                    "top_n": int(n),
                    "n_obs": int(rv.size),
                    "mean_forward_return": round_or_none(float(rv.mean())) if rv.size else None,
                    "median_forward_return": round_or_none(float(np.median(rv))) if rv.size else None,
                    "prob_loss": round_or_none(float((rv < 0).mean())) if rv.size else None,
                }
            )
    rank_curve_frame = pl.DataFrame(curve_rows) if curve_rows else pl.DataFrame()

    # value bins (ascending quantile bins of factor value, e.g. 50 bins)
    B = max(2, int(cfg.n_value_bins))
    value_rows: list[dict[str, Any]] = []
    # use ascending ranks to assign equal-count bins across all valid observations per date
    counts = np.isfinite(asc).sum(axis=1, keepdims=True).astype(np.float64)
    asc_flat = asc[ti, si]
    val_flat = factor[ti, si]
    with np.errstate(invalid="ignore"):
        bin_flat = np.clip(np.floor((asc_flat - 1.0) * B / np.maximum(counts[ti, 0], 1.0)), 0, B - 1).astype(np.int64)
    for b in range(B):
        m = bin_flat == b
        if not m.any():
            continue
        row = {
            "bin": b + 1,
            "n_obs": int(m.sum()),
            "factor_value_mean": round_or_none(float(np.mean(val_flat[m]))),
            "factor_value_median": round_or_none(float(np.median(val_flat[m]))),
        }
        for h, forward in forward_by_horizon.items():
            rv = forward[ti[m], si[m]].astype(np.float64)
            rv = rv[np.isfinite(rv)]
            row[f"mean_forward_return_h{h}"] = round_or_none(float(rv.mean())) if rv.size else None
            row[f"median_forward_return_h{h}"] = round_or_none(float(np.median(rv))) if rv.size else None
        value_rows.append(row)
    value_bins_frame = pl.DataFrame(value_rows) if value_rows else pl.DataFrame()

    # group x year heatmap for the 10-band exclusive family at the middle horizon
    heat_h = 5 if 5 in forward_by_horizon else sorted(forward_by_horizon)[0]
    heat_rows: list[dict[str, Any]] = []
    ret_flat = forward_by_horizon[heat_h][ti, si].astype(np.float64)
    fam = "exclusive_absolute_rank"
    for _k, (label, pos) in enumerate(family_positions[fam]):
        for y in sorted(set(years_arr[pos].tolist())):
            m = pos[years_arr[pos] == y]
            rv = ret_flat[m]
            rv = rv[np.isfinite(rv)]
            heat_rows.append(
                {
                    "band": label,
                    "year": int(y),
                    "horizon": int(heat_h),
                    "mean_forward_return": round_or_none(float(rv.mean())) if rv.size else None,
                    "n_obs": int(rv.size),
                }
            )
    heatmap_frame = pl.DataFrame(heat_rows) if heat_rows else pl.DataFrame()

    # deterministic scatter sample (factor value vs forward return) for the report
    scatter_rows: list[dict[str, Any]] = []
    rng = np.random.default_rng(int(cfg.seed))
    valid_idx = np.flatnonzero(np.isfinite(factor[ti, si]))
    if valid_idx.size:
        sample_n = min(8000, valid_idx.size)
        pick = np.sort(rng.choice(valid_idx, size=sample_n, replace=False))
        for j in pick:
            row = {
                "factor_value": round_or_none(float(factor[ti[j], si[j]])),
                "date": dates[int(ti[j])],
            }
            for h, forward in forward_by_horizon.items():
                row[f"forward_return_h{h}"] = round_or_none(float(forward[ti[j], si[j]]))
            scatter_rows.append(row)
    scatter_frame = pl.DataFrame(scatter_rows) if scatter_rows else pl.DataFrame()

    # nonlinearity classification per horizon using the 50-bin curve
    nonlinear: dict[str, Any] = {}
    for h in forward_by_horizon:
        ys = []
        xs = []
        for row in value_rows:
            y = row.get(f"mean_forward_return_h{h}")
            if y is not None:
                ys.append(float(y))
                xs.append(float(row["bin"]))
        if len(ys) < 4:
            nonlinear[str(h)] = {"relation": "insufficient"}
            continue
        x = np.asarray(xs)
        y = np.asarray(ys)
        x_n = (x - x.mean()) / (x.std() if x.std() > 0 else 1.0)
        lin_coef = np.polyfit(x_n, y, 1)
        lin_pred = np.polyval(lin_coef, x_n)
        ss_tot = float(((y - y.mean()) ** 2).sum())
        r2_lin = 1.0 - float(((y - lin_pred) ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
        quad_coef = np.polyfit(x_n, y, 2)
        quad_pred = np.polyval(quad_coef, x_n)
        r2_quad = 1.0 - float(((y - quad_pred) ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
        if np.std(x) > 0 and np.std(y) > 0:
            rx = rank_rows(x[None, :])[0]
            ry = rank_rows(y[None, :])[0]
            rho = float(np.corrcoef(rx, ry)[0, 1]) if np.std(ry) > 0 else 0.0
        else:
            rho = 0.0
        curvature = float(quad_coef[0])
        if abs(rho) >= 0.8:
            relation = "monotone_increasing" if rho > 0 else "monotone_decreasing"
        elif r2_quad >= 0.5 and (r2_quad - r2_lin) >= 0.05 and curvature > 0:
            relation = "u_shape"
        elif r2_quad >= 0.5 and (r2_quad - r2_lin) >= 0.05 and curvature < 0:
            relation = "inverted_u"
        else:
            relation = "non_monotone"
        # extreme-tail failure: top 1-10 underperforms rank 11-30
        top_mean = next(
            (r["mean_forward_return"] for r in rows if r["band_family"] == "cumulative_absolute_rank" and r["band"] == "Top 1-10" and r["horizon"] == int(h)),
            None,
        )
        next_mean = next(
            (r["mean_forward_return"] for r in rows if r["band_family"] == "exclusive_absolute_rank" and r["band"] == "Rank 11-30" and r["horizon"] == int(h)),
            None,
        )
        tail_failure = bool(
            top_mean is not None and next_mean is not None and top_mean < next_mean
        )
        nonlinear[str(h)] = {
            "relation": relation,
            "spearman_bin_vs_return": round_or_none(rho),
            "linear_r2": round_or_none(r2_lin),
            "quadratic_r2": round_or_none(r2_quad),
            "quadratic_curvature": round_or_none(curvature),
            "top_1_10_mean": top_mean,
            "rank_11_30_mean": next_mean,
            "extreme_tail_failure": tail_failure,
        }

    summary = {
        "higher_is_better": bool(higher_is_better),
        "n_valid_observations": int(n_cells),
        "horizons": sorted(int(h) for h in forward_by_horizon),
        "band_families": {
            "cumulative_absolute_rank": [lab for lab, *_ in CUMULATIVE_ABS],
            "exclusive_absolute_rank": [lab for lab, *_ in EXCLUSIVE_ABS],
            "cumulative_percentile": [lab for lab, _ in CUMULATIVE_PCT],
            "exclusive_percentile": [lab for lab, *_ in EXCLUSIVE_PCT],
        },
        "nonlinearity": nonlinear,
    }
    return {
        "summary": summary,
        "groups_frame": groups_frame,
        "value_bins_frame": value_bins_frame,
        "heatmap_frame": heatmap_frame,
        "rank_curve_frame": rank_curve_frame,
        "scatter_frame": scatter_frame,
    }
