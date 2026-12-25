"""Vectorized factor computation and forward-return diagnostics.

Observation window convention
-----------------------------
All factors use a trailing **valid-bar observation window per symbol** (rows in
the prepared panel after excluding non-calendar dates, zero-OHL placeholders and
non-positive prices). Missing/suspended days are not counted as observations and
are never back-filled; ``shift`` and ``rolling_*`` are strictly backward-looking
with ``over("symbol")``. A trading-day-calendar window is therefore not the same
as the observation window; this is stated in every report and factor export.

Cache / version
---------------
``factor_version_id`` hashes factor name, window, implementation version, data
version and input hash. Exported/cached factor files are keyed by that id.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.errors import BacktestError
from quantlab.factors.registry import FACTOR_SPECS, FactorSpec, factor_spec, normalize_factor
from quantlab.storage.parquet import write_parquet_atomic

FACTOR_PANEL_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String,
    "date": pl.Date,
    "factor_value": pl.Float64,
}


def factor_version_id(
    factor: str,
    window: int,
    data_version: str,
    input_hash: str,
    min_observations: int | None = None,
) -> str:
    spec = factor_spec(factor)
    blob = f"{spec.name}|w={window}|v={spec.version}|dv={data_version}|in={input_hash}"
    if min_observations is not None:
        blob += f"|min_obs={int(min_observations)}"
    return "fv_" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def factor_cache_path(
    artifacts_dir: Path, factor: str, window: int, version_id: str
) -> Path:
    return artifacts_dir / "factors" / "cache" / f"{factor}_w{window}_{version_id}.parquet"


def compute_factor_panel(
    bars: pl.DataFrame,
    factor: str,
    window: int | None = None,
    *,
    min_observations: int | None = None,
    window_mode: str = "valid_observations",
    max_calendar_span: int | None = None,
    max_staleness: int = 0,
    missing_policy: str = "drop",
    calendar: list | None = None,
    parameters: dict | None = None,
    return_diagnostics: bool = False,
    reference: dict | None = None,
) -> pl.DataFrame:
    """Compute a trailing factor per (symbol, date).

    ``bars`` must contain ``symbol, date, adj_close`` (and ``amount`` /
    ``volume`` / OHLC for the factors that need them) sorted by symbol, date.
    Returns ``symbol, date, factor_value`` with null/non-finite rows removed
    (or the full diagnostic panel when ``return_diagnostics=True``).

    The eight Phase 2 factors keep their exact Phase 2 computation when called
    with default arguments.  Passing a Phase 3 factor name, a non-default
    window mode/policy, parameter overrides or ``return_diagnostics=True``
    routes to :func:`quantlab.factors.compute_engine.compute_factor_panel_ex`.
    """
    key = normalize_factor(factor)
    from quantlab.factors.base import FactorWindowConfig

    use_v2 = (
        key not in FACTOR_SPECS
        or window_mode != "valid_observations"
        or max_calendar_span is not None
        or max_staleness != 0
        or missing_policy != "drop"
        or parameters is not None
        or return_diagnostics
        or reference is not None
    )
    if use_v2:
        from quantlab.factors.compute_engine import compute_factor_panel_ex
        from quantlab.factors.registry import factor_definition

        defn = factor_definition(key)
        try:
            cfg = FactorWindowConfig(
                window_mode=window_mode,
                window=window,
                min_observations=min_observations,
                max_calendar_span=max_calendar_span,
                max_staleness=max_staleness,
                missing_policy=missing_policy,
            )
        except Exception as exc:  # FactorError -> BacktestError for caller compat
            raise BacktestError(str(exc)) from exc
        out = compute_factor_panel_ex(
            bars, defn, window_config=cfg, calendar=calendar, parameters=parameters,
            reference=reference,
        )
        if return_diagnostics:
            return out
        return out.select("symbol", "date", "factor_value")
    spec = factor_spec(factor)
    w = int(window) if window is not None else spec.window
    if w < 1:
        raise BacktestError(f"factor window must be >= 1, got {w}")
    min_obs = int(min_observations) if min_observations is not None else w
    if min_obs < 1 or min_obs > w:
        raise BacktestError("min_observations must be in [1, window]")
    if spec.kind in ("volatility",) and w < 2:
        raise BacktestError(f"{spec.name} requires window >= 2")
    if bars.height == 0:
        return pl.DataFrame(schema=FACTOR_PANEL_SCHEMA)
    needed = {"symbol", "date", "adj_close"}
    if spec.kind == "amount_mean":
        needed.add("amount")
    if spec.kind == "volume_ratio":
        needed.add("volume")
    missing = needed - set(bars.columns)
    if missing:
        raise BacktestError(f"factor {spec.name} inputs missing columns: {sorted(missing)}")
    cols = ["symbol", "date", "adj_close", *sorted(needed - {"symbol", "date", "adj_close"})]
    frame = (
        bars.select(cols)
        .drop_nulls(["symbol", "date", "adj_close"])
        .filter(pl.col("adj_close") > 0)
        .unique(subset=["symbol", "date"], keep="last")
        .sort("symbol", "date")
    )
    if frame.height == 0:
        return pl.DataFrame(schema=FACTOR_PANEL_SCHEMA)

    if spec.kind in ("momentum", "reversal"):
        prev = pl.col("adj_close").shift(w).over("symbol")
        raw_mom = (
            pl.when(prev.is_not_null() & (prev > 0))
            .then(pl.col("adj_close") / prev - 1.0)
            .otherwise(None)
        )
        val = (-raw_mom) if spec.kind == "reversal" else raw_mom
        out = frame.with_columns(val.alias("factor_value"))
    elif spec.kind == "volatility":
        ret = (
            pl.when(pl.col("adj_close").shift(1).over("symbol") > 0)
            .then(pl.col("adj_close") / pl.col("adj_close").shift(1).over("symbol") - 1.0)
            .otherwise(None)
            .alias("ret")
        )
        out = frame.with_columns(ret).with_columns(
            pl.col("ret")
            .rolling_std(window_size=w, min_samples=min_obs)
            .over("symbol")
            .alias("factor_value")
        )
    elif spec.kind == "amount_mean":
        out = frame.with_columns(
            pl.col("amount")
            .cast(pl.Float64)
            .fill_null(0.0)
            .rolling_mean(window_size=w, min_samples=min_obs)
            .over("symbol")
            .alias("factor_value")
        )
    elif spec.kind == "volume_ratio":
        prev_avg = (
            pl.col("volume")
            .cast(pl.Float64)
            .fill_null(0.0)
            .shift(1)
            .rolling_mean(window_size=w, min_samples=min_obs)
            .over("symbol")
            .alias("avg_vol")
        )
        out = frame.with_columns(prev_avg).with_columns(
            pl.when(pl.col("avg_vol") > 0)
            .then(pl.col("volume").cast(pl.Float64) / pl.col("avg_vol"))
            .otherwise(None)
            .alias("factor_value")
        )
    else:  # pragma: no cover - registry guards kinds
        raise BacktestError(f"unsupported factor kind {spec.kind!r}")

    out = out.with_columns(
        pl.when(pl.col("factor_value").is_finite())
        .then(pl.col("factor_value"))
        .otherwise(None)
        .alias("factor_value")
    )
    return out.select("symbol", "date", "factor_value").filter(
        pl.col("factor_value").is_not_null()
    ).sort("symbol", "date")


def compute_factor_diagnostics(
    factor_panel: pl.DataFrame,
    adj_close_panel: pl.DataFrame,
    *,
    factor: str = "",
    calendar: list[dt.date],
    window_start: dt.date,
    window_end: dt.date,
    horizon_days: int,
    sample: str,
    quantiles: int = 5,
) -> dict[str, Any]:
    """Forward-return IC / RankIC and quantile spread for a factor.

    Forward returns are evaluation-only outcomes: total-return-adjusted close at
    the exact calendar date t+horizon / adj_close at t - 1; missing bars on
    either date drop the observation. Factor values at close t use data <= t.
    """
    if sample not in ("weekly", "monthly"):
        raise BacktestError(f"sample must be weekly|monthly, got {sample!r}")
    if horizon_days < 1:
        raise BacktestError("horizon_days must be >= 1")
    if quantiles < 2:
        raise BacktestError("quantiles must be >= 2")
    cal = sorted(d for d in calendar if window_start <= d <= window_end)
    if not cal:
        raise BacktestError("no trading dates in the factor analysis window")
    sample_dates: list[dt.date] = []
    if sample == "monthly":
        for i, d in enumerate(cal):
            if i == len(cal) - 1 or (cal[i + 1].year, cal[i + 1].month) != (d.year, d.month):
                sample_dates.append(d)
    else:
        for i, d in enumerate(cal):
            if i == len(cal) - 1 or cal[i + 1].isocalendar()[:2] != d.isocalendar()[:2]:
                sample_dates.append(d)
    cal_index = {d: i for i, d in enumerate(cal)}
    samples: list[tuple[dt.date, dt.date]] = []
    for d in sample_dates:
        i = cal_index[d]
        j = i + horizon_days
        if j < len(cal) and cal[j] <= window_end:
            samples.append((d, cal[j]))
    if not samples:
        raise BacktestError(
            f"factor analysis range {window_start}..{window_end} is too short for "
            f"horizon {horizon_days} trading days"
        )
    sample_frame = pl.DataFrame(
        {"date": [a for a, _ in samples], "fwd_date": [b for _, b in samples]},
        schema={"date": pl.Date, "fwd_date": pl.Date},
    )
    adj = (
        adj_close_panel.select("symbol", "date", "adj_close")
        .drop_nulls()
        .filter(pl.col("adj_close") > 0)
        .unique(subset=["symbol", "date"], keep="last")
    )
    base = adj.select("symbol", "date", pl.col("adj_close").alias("adj_close_t"))
    fwd = adj.select(
        "symbol", pl.col("date").alias("fwd_date"), pl.col("adj_close").alias("adj_close_fwd")
    )
    fp = factor_panel.select("symbol", "date", "factor_value").with_columns(
        pl.when(pl.col("factor_value").is_finite())
        .then(pl.col("factor_value"))
        .otherwise(None)
        .alias("factor_value")
    )
    obs = (
        fp.join(sample_frame, on="date", how="inner")
        .join(base, on=["symbol", "date"], how="inner")
        .join(fwd, on=["symbol", "fwd_date"], how="inner")
        .filter(
            pl.col("factor_value").is_not_null()
            & pl.col("adj_close_t").is_not_null()
            & pl.col("adj_close_fwd").is_not_null()
            & (pl.col("adj_close_t") > 0)
            & (pl.col("adj_close_fwd") > 0)
        )
        .with_columns(
            (pl.col("adj_close_fwd") / pl.col("adj_close_t") - 1.0).alias("forward_return")
        )
        .filter(pl.col("forward_return").is_finite())
        .sort("date", "symbol")
    )
    min_obs = max(3, quantiles)
    if obs.height == 0:
        raise BacktestError("no valid factor/forward-return observations in the analysis window")
    per_date = (
        obs.with_columns(
            pl.col("factor_value").rank(method="average").over("date").alias("factor_rank"),
            pl.col("forward_return").rank(method="average").over("date").alias("ret_rank"),
        )
        .group_by("date")
        .agg(
            pl.len().alias("n"),
            pl.corr("factor_value", "forward_return").alias("ic"),
            pl.corr("factor_rank", "ret_rank").alias("rank_ic"),
            pl.col("forward_return").mean().alias("mean_forward_return"),
        )
        .sort("date")
    )
    per_date = per_date.with_columns(
        pl.when((pl.col("n") >= min_obs) & pl.col("ic").is_finite())
        .then(pl.col("ic"))
        .otherwise(None)
        .alias("ic"),
        pl.when((pl.col("n") >= min_obs) & pl.col("rank_ic").is_finite())
        .then(pl.col("rank_ic"))
        .otherwise(None)
        .alias("rank_ic"),
    )
    obs_q = (
        obs.with_columns(
            pl.col("factor_value").rank(method="average").over("date").alias("factor_rank"),
            pl.len().over("date").alias("n_date"),
        )
        .filter(pl.col("n_date") >= min_obs)
        .with_columns(
            (
                ((pl.col("factor_rank") - 1.0) * quantiles / pl.col("n_date")).floor() + 1.0
            )
            .clip(1, quantiles)
            .cast(pl.Int64)
            .alias("quantile")
        )
    )
    q_means_by_date = (
        obs_q.group_by(["date", "quantile"])
        .agg(pl.col("forward_return").mean().alias("q_ret"))
        .sort("date", "quantile")
    )
    per_date_q: dict[dt.date, dict[int, float]] = {}
    for row in q_means_by_date.to_dicts():
        per_date_q.setdefault(row["date"], {})[int(row["quantile"])] = float(row["q_ret"])
    spread_values: list[float] = []
    for d in sorted(per_date_q):
        bins = per_date_q[d]
        if 1 in bins and quantiles in bins:
            spread_values.append(bins[quantiles] - bins[1])
    quantile_rows: list[dict[str, Any]] = []
    for q in range(1, quantiles + 1):
        vals = [per_date_q[d][q] for d in sorted(per_date_q) if q in per_date_q[d]]
        if vals:
            mean_q = sum(vals) / len(vals)
            quantile_rows.append(
                {
                    "quantile": q,
                    "mean_forward_return": round(mean_q, 10),
                    "mean_annualized_arith_approx": round(
                        mean_q * 252.0 / horizon_days, 10
                    ),
                    "n_dates": len(vals),
                }
            )

    def _ic_stats(col: str) -> dict[str, Any]:
        vals = [float(x) for x in per_date[col].drop_nulls().to_list()]
        n = len(vals)
        if n == 0:
            return {
                "mean": 0.0,
                "std": 0.0,
                "ir": 0.0,
                "t_stat": 0.0,
                "positive_pct": 0.0,
                "n_dates": 0,
            }
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / (n - 1) if n > 1 else 0.0
        std = math.sqrt(var)
        return {
            "mean": round(mean, 10),
            "std": round(std, 10),
            "ir": round(mean / std, 10) if std > 0 else 0.0,
            "t_stat": round(mean / std * math.sqrt(n), 10) if std > 0 else 0.0,
            "positive_pct": round(sum(1 for v in vals if v > 0) / n, 10),
            "n_dates": n,
        }

    fwd_returns = [float(x) for x in obs["forward_return"].to_list()]
    n_obs_total = len(fwd_returns)
    mean_fwd = sum(fwd_returns) / n_obs_total if n_obs_total else 0.0
    spread = sum(spread_values) / len(spread_values) if spread_values else 0.0
    q_schema = {
        "quantile": pl.Int64,
        "mean_forward_return": pl.Float64,
        "mean_annualized_arith_approx": pl.Float64,
        "n_dates": pl.Int64,
    }
    return {
        "factor": factor,
        "horizon_days": horizon_days,
        "sample": sample,
        "quantiles": quantiles,
        "window_start": str(window_start),
        "window_end": str(window_end),
        "n_sample_dates": len(samples),
        "n_dates": int(per_date.filter(pl.col("ic").is_not_null()).height),
        "n_dates_with_quantiles": len(per_date_q),
        "n_observations": n_obs_total,
        "mean_universe_forward_return": round(mean_fwd, 10),
        "ic": _ic_stats("ic"),
        "rank_ic": _ic_stats("rank_ic"),
        "quantile_returns": quantile_rows,
        "spread_top_minus_bottom_mean_forward_return": round(spread, 10),
        "spread_top_minus_bottom_n_dates": len(spread_values),
        "ic_series": per_date,
        "quantile_means": pl.DataFrame(quantile_rows, schema=q_schema)
        if quantile_rows
        else pl.DataFrame(schema=q_schema),
    }


def save_factor_panel(frame: pl.DataFrame, path: Path) -> Path:
    write_parquet_atomic(frame.sort("symbol", "date"), path)
    return path


def factor_summary(frame: pl.DataFrame) -> dict[str, Any]:
    if frame.height == 0:
        return {"rows": 0, "symbols": 0, "min_date": None, "max_date": None}
    return {
        "rows": int(frame.height),
        "symbols": int(frame["symbol"].n_unique()),
        "min_date": str(frame["date"].min()),
        "max_date": str(frame["date"].max()),
    }


def spec_for(factor: str) -> FactorSpec:
    return factor_spec(factor)
