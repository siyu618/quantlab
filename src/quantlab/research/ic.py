"""IC / Rank IC analysis with overlap-aware statistical inference.

Formulas (documented in docs/STATISTICAL_METHODS.md):

* Daily cross-sectional Pearson IC_t = corr(F_t, R_t) over valid stocks on date t.
* Spearman Rank IC_t = Pearson correlation of average ranks (ties averaged).
* ``ICIR = mean(IC) / std(IC)`` (ddof=1).  Because H-day forward returns overlap
  when sampled daily, the naive ``t = ICIR * sqrt(n)`` overstates significance.
  We therefore report: naive t, Newey-West HAC t (Bartlett kernel, lag = H-1 by
  default), a non-overlapping t-stat (every H-th valid observation), and an
  optional circular block bootstrap confidence interval (block size = H).
* Annualisation: overlapping `icir_annualized_overlapping = ICIR * sqrt(252)`;
  the non-overlapping annualised IR is `non_overlap_IR * sqrt(252 / H)`.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from quantlab.research.common import (
    block_bootstrap_ci,
    newey_west_tstat,
    non_overlap_tstat,
    pearson_rows,
    round_or_none,
    spearman_rows,
    t_two_sided_pvalue,
)

HD = 252.0


@dataclass
class IcConfig:
    min_obs: int = 20
    rolling_windows: tuple[int, ...] = (20, 60, 120, 250)
    hac_lag: int | None = None  # None => horizon - 1
    n_bootstrap: int = 0
    bootstrap_block: int | None = None
    bootstrap_seed: int = 20260101
    compute_rank_ic: bool = True


def cross_sectional_ic(
    factor: np.ndarray,
    forward: np.ndarray,
    *,
    min_obs: int = 20,
    compute_rank_ic: bool = True,
) -> dict[str, np.ndarray]:
    """Row-wise Pearson IC and Spearman Rank IC on dense window matrices."""
    mask = np.isfinite(factor) & np.isfinite(forward)
    ic = pearson_rows(factor, forward, mask=mask, min_count=min_obs)
    out = {"mask": mask, "ic": ic}
    if compute_rank_ic:
        out["rank_ic"] = spearman_rows(factor, forward, mask=mask, min_count=min_obs)
    return out


def summarize_ic(
    values: np.ndarray,
    dates: list[dt.date],
    *,
    horizon: int,
    config: IcConfig | None = None,
) -> dict[str, Any]:
    cfg = config or IcConfig()
    x = np.asarray(values, dtype=np.float64)
    finite_mask = np.isfinite(x)
    vals = x[finite_mask]
    n = int(vals.size)
    if n == 0:
        return {
            "n_dates": 0,
            "mean": None,
            "std": None,
            "icir": None,
            "t_stat": None,
            "p_value": None,
            "positive_pct": None,
            "negative_pct": None,
            "newey_west": {"t_stat": None, "p_value": None, "lag": None},
            "non_overlap": {"n": 0, "mean": None, "t_stat": None, "p_value": None},
        }
    mean = float(vals.mean())
    std = float(vals.std(ddof=1)) if n > 1 else 0.0
    ir = mean / std if std > 0 else 0.0
    t_stat = ir * math.sqrt(n) if std > 0 else 0.0
    p_value = t_two_sided_pvalue(t_stat, n - 1) if std > 0 else 1.0
    lag = int(config.hac_lag) if (config and config.hac_lag is not None) else max(int(horizon) - 1, 0)
    nw = newey_west_tstat(x, lag)
    non_ov = non_overlap_tstat(x, int(horizon))
    out: dict[str, Any] = {
        "n_dates": n,
        "mean": mean,
        "std": std,
        "icir": ir,
        "icir_annualized_overlapping": ir * math.sqrt(HD),
        "icir_annualized_non_overlapping": (
            non_ov["mean"] / non_ov["std"] * math.sqrt(HD / max(int(horizon), 1))
            if non_ov.get("std") and non_ov["std"] > 0
            else None
        ),
        "t_stat": t_stat,
        "p_value": p_value,
        "ci95_low": mean - 1.96 * std / math.sqrt(n) if n > 1 else None,
        "ci95_high": mean + 1.96 * std / math.sqrt(n) if n > 1 else None,
        "positive_pct": float((vals > 0).mean()),
        "negative_pct": float((vals < 0).mean()),
        "positive_dates": int((vals > 0).sum()),
        "negative_dates": int((vals < 0).sum()),
        "newey_west": {
            "lag": nw["lag"],
            "se": nw["se"],
            "t_stat": nw["t_stat"],
            "p_value": nw["p_value"],
        },
        "non_overlap": {
            "step": int(horizon),
            "n": non_ov["n"],
            "mean": non_ov["mean"],
            "std": non_ov["std"],
            "t_stat": non_ov["t_stat"],
            "p_value": non_ov["p_value"],
        },
        "annualization": {
            "trading_days_per_year": 252,
            "icir_overlapping": "mean(IC)/std(IC)*sqrt(252)",
            "icir_non_overlapping": "mean_non_overlap/std_non_overlap*sqrt(252/horizon)",
        },
    }
    if cfg.n_bootstrap and cfg.n_bootstrap > 0:
        block = cfg.bootstrap_block if cfg.bootstrap_block is not None else max(int(horizon), 1)
        out["block_bootstrap"] = block_bootstrap_ci(
            x,
            block_size=block,
            n_boot=cfg.n_bootstrap,
            seed=cfg.bootstrap_seed,
        )
    # monthly / yearly IC aggregates
    monthly: dict[str, list[float]] = {}
    yearly: dict[str, list[float]] = {}
    for d, v in zip(dates, x, strict=True):
        if not np.isfinite(v):
            continue
        monthly.setdefault(f"{d.year:04d}-{d.month:02d}", []).append(float(v))
        yearly.setdefault(f"{d.year:04d}", []).append(float(v))
    out["monthly_mean"] = {k: float(np.mean(v)) for k, v in sorted(monthly.items())}
    out["monthly_n"] = {k: len(v) for k, v in sorted(monthly.items())}
    out["yearly_mean"] = {k: float(np.mean(v)) for k, v in sorted(yearly.items())}
    out["yearly_n"] = {k: len(v) for k, v in sorted(yearly.items())}
    return out


def build_ic_frame(
    dates: list[dt.date],
    ic: np.ndarray,
    rank_ic: np.ndarray | None,
    *,
    min_obs: int = 20,
    rolling_windows: tuple[int, ...] = (20, 60, 120, 250),
) -> pl.DataFrame:
    """Time-series frame with rolling and cumulative IC columns."""
    n_dates = len(dates)
    # rolling means computed over the valid observations in calendar order
    def _rolling(series: np.ndarray, w: int) -> np.ndarray:
        out = np.full(n_dates, np.nan)
        valid_idx = np.flatnonzero(np.isfinite(series))
        vals = series[valid_idx]
        if vals.size == 0:
            return out
        cs = np.concatenate([[0.0], np.cumsum(vals)])
        for k in range(vals.size):
            if k + 1 < w:
                continue
            lo = k - w + 1
            out[valid_idx[k]] = (cs[k + 1] - cs[lo]) / w
        return out

    cols: dict[str, Any] = {
        "date": dates,
        "ic": ic,
        "cumulative_ic": np.nancumsum(np.where(np.isfinite(ic), ic, 0.0)),
    }
    for w in rolling_windows:
        cols[f"rolling_ic_{w}"] = _rolling(ic, w)
    if rank_ic is not None:
        cols["rank_ic"] = rank_ic
        cols["cumulative_rank_ic"] = np.nancumsum(np.where(np.isfinite(rank_ic), rank_ic, 0.0))
        for w in rolling_windows:
            cols[f"rolling_rank_ic_{w}"] = _rolling(rank_ic, w)
    frame = pl.DataFrame(cols)
    # deterministic column order
    order = ["date", "ic", "cumulative_ic"]
    order += [f"rolling_ic_{w}" for w in rolling_windows]
    if rank_ic is not None:
        order += ["rank_ic", "cumulative_rank_ic"]
        order += [f"rolling_rank_ic_{w}" for w in rolling_windows]
    return frame.select(order)


def analyze_ic(
    factor: np.ndarray,
    forward: np.ndarray,
    dates: list[dt.date],
    *,
    horizon: int,
    config: IcConfig | None = None,
) -> dict[str, Any]:
    """Cross-sectional IC / Rank IC analysis for one factor and horizon."""
    cfg = config or IcConfig()
    res = cross_sectional_ic(
        factor, forward, min_obs=cfg.min_obs, compute_rank_ic=cfg.compute_rank_ic
    )
    ic = res["ic"]
    rank_ic = res.get("rank_ic")
    valid_ic = np.isfinite(ic)
    out = {
        "horizon": int(horizon),
        "n_dates_total": len(dates),
        "n_dates_with_ic": int(valid_ic.sum()),
        "ic": summarize_ic(ic, dates, horizon=horizon, config=cfg),
        "rank_ic": (
            summarize_ic(rank_ic, dates, horizon=horizon, config=cfg) if rank_ic is not None else None
        ),
        "ic_frame": build_ic_frame(
            dates,
            ic,
            rank_ic,
            min_obs=cfg.min_obs,
            rolling_windows=cfg.rolling_windows,
        ),
        "ic_series": ic,
        "rank_ic_series": rank_ic,
    }
    return out


def _deterministic_group_table(
    frame: pl.DataFrame,
    keys: list[str],
    value_col: str,
    schema: dict[str, Any],
) -> pl.DataFrame:
    """Stable mean/std/count aggregation sorted by ``keys``.

    Polars parallel group-by reductions may sum floats in a non-deterministic
    order, changing the last ULP between processes; aggregated artifact hashes
    and HTML reports must be byte-reproducible, so use Python ``math.fsum`` in
    a fixed key/date order.
    """
    if frame.height == 0:
        return pl.DataFrame(schema=schema)
    buckets: dict[tuple[Any, ...], list[float]] = {}
    for row in frame.sort(["date", value_col]).select([*keys, value_col]).iter_rows():
        key = tuple(row[: len(keys)])
        bucket = buckets.setdefault(key, [])
        if row[-1] is not None:
            bucket.append(float(row[-1]))
    rows: list[dict[str, Any]] = []
    for key in sorted(buckets):
        vals = buckets[key]
        n = len(vals)
        mean: float | None
        std: float | None
        if n == 0:
            mean = None
            std = None
        else:
            mean = math.fsum(vals) / n
            if n > 1:
                var = math.fsum((v - mean) ** 2 for v in vals) / (n - 1)
                std = math.sqrt(max(var, 0.0))
            else:
                std = None
        row: dict[str, Any] = dict(zip(keys, key, strict=True))
        row.update({"mean_ic": mean, "std_ic": std, "n_days": n})
        rows.append(row)
    return pl.DataFrame(rows, schema=schema)


def monthly_ic_table(ic_frame: pl.DataFrame, value_col: str = "ic") -> pl.DataFrame:
    """Monthly aggregate table (mean, std, count) from a daily IC frame."""
    if ic_frame.height == 0:
        return pl.DataFrame()
    frame = ic_frame.with_columns(
        pl.col("date").dt.year().cast(pl.Int32).alias("year"),
        pl.col("date").dt.month().cast(pl.Int8).alias("month"),
    )
    return _deterministic_group_table(
        frame,
        ["year", "month"],
        value_col,
        {
            "year": pl.Int32,
            "month": pl.Int8,
            "mean_ic": pl.Float64,
            "std_ic": pl.Float64,
            "n_days": pl.UInt32,
        },
    )


def yearly_ic_table(ic_frame: pl.DataFrame, value_col: str = "ic") -> pl.DataFrame:
    if ic_frame.height == 0:
        return pl.DataFrame()
    frame = ic_frame.with_columns(pl.col("date").dt.year().cast(pl.Int32).alias("year"))
    return _deterministic_group_table(
        frame,
        ["year"],
        value_col,
        {
            "year": pl.Int32,
            "mean_ic": pl.Float64,
            "std_ic": pl.Float64,
            "n_days": pl.UInt32,
        },
    )


def seed_ic_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Round floats for JSON output while keeping structure."""
    out: dict[str, Any] = {}
    for k, v in summary.items():
        if isinstance(v, float):
            out[k] = round_or_none(v)
        elif isinstance(v, dict):
            out[k] = {kk: (round_or_none(vv) if isinstance(vv, float) else vv) for kk, vv in v.items()}
        elif isinstance(v, list):
            out[k] = [round_or_none(x) if isinstance(x, float) else x for x in v]
        else:
            out[k] = v
    return out
