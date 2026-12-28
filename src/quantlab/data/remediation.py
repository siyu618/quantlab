"""Phase 3.5 P0 survivorship-bias remediation: estimated historical float shares.

The Phase 3.3 audit found that 253 SH/SZ symbols delisted on/after 2016-01-01
have stock bars and (estimated) total shares in the warehouse but zero
``float_shares_daily`` rows.  This module estimates a causal daily float-share
series from independently published Tencent daily bars
(``volume`` in shares, ``turnover`` as a decimal fraction):

    implied_float_t = volume_t / turnover_t

and labels every estimate with an explicit quality tier.  Estimated values are
**never** labelled official; they are written to an overlay frame under
``artifacts/research/phase3_5/remediation/`` and never overwrite raw or
standardized warehouse files.

PIT rule: a daily implied estimate is observable after the close of day *t*
(same timing as the warehouse's Sina daily ``outstanding_share`` series used in
Phase 3.3).  Estimates are forward-filled causally (past -> future only), never
back-filled from future observations.
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

# Quality tiers (ordered from strongest to weakest evidence)
QUALITY_TIERS = (
    "official",
    "independently_verified",
    "estimated",
    "unknown",
    "invalid",
)

OVERLAY_SCHEMA = "phase3_5_float_share_overlay_v1"
OVERLAY_VERSION = "rem_phase35_v1"


@dataclass(frozen=True)
class RemediationConfig:
    min_turnover: float = 0.001  # turnover >= 0.1%/day limits 4-decimal rounding noise
    max_turnover: float = 1.0
    min_valid_obs: int = 10
    min_high_conf_obs: int = 100
    min_medium_conf_obs: int = 30
    high_conf_coverage: float = 0.5
    medium_conf_coverage: float = 0.2
    max_above_total_frac: float = 0.20
    above_total_tolerance: float = 1.05
    estimator: str = "raw_causal"


@dataclass
class SymbolQuality:
    symbol: str
    quality_tier: str
    confidence: str
    source: str
    method: str
    n_valid_obs: int
    n_bar_days: int
    coverage: float
    median_daily_dispersion: float | None
    above_total_frac: float | None
    first_date: str | None
    last_date: str | None
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "quality_tier": self.quality_tier,
            "confidence": self.confidence,
            "source": self.source,
            "method": self.method,
            "n_valid_obs": self.n_valid_obs,
            "n_bar_days": self.n_bar_days,
            "coverage": self.coverage,
            "median_daily_dispersion": self.median_daily_dispersion,
            "above_total_frac": self.above_total_frac,
            "first_date": self.first_date,
            "last_date": self.last_date,
            "reasons": self.reasons,
        }


def load_tencent_dir(directory: Path | str) -> pl.DataFrame:
    """Load cached Tencent parquet frames (date/symbol/open/close/volume/turnover/...)."""
    directory = Path(directory)
    files = sorted(directory.glob("symbol=*.parquet"))
    if not files:
        return pl.DataFrame(
            schema={
                "symbol": pl.String,
                "date": pl.Date,
                "open": pl.Float64,
                "close": pl.Float64,
                "high": pl.Float64,
                "low": pl.Float64,
                "volume": pl.Float64,
                "turnover": pl.Float64,
                "amount": pl.Float64,
            }
        )
    frames: list[pl.DataFrame] = []
    for f in files:
        try:
            df = pl.read_parquet(f)
        except Exception:  # noqa: BLE001 - skip corrupt/partial files
            continue
        if df.height == 0:
            continue
        if "symbol" not in df.columns:
            df = df.with_columns(pl.lit(f.stem.split("=")[-1]).alias("symbol"))
        frames.append(df)
    if not frames:
        return pl.DataFrame()
    out = pl.concat(frames, how="diagonal_relaxed")
    if "date" in out.columns:
        out = out.with_columns(pl.col("date").cast(pl.Date))
    for col in ("open", "close", "high", "low", "volume", "turnover", "amount"):
        if col in out.columns:
            out = out.with_columns(pl.col(col).cast(pl.Float64))
    out = out.with_columns(
        pl.col("symbol").cast(pl.String),
        pl.lit("tencent:stock_zh_a_hist_tx").alias("source"),
    )
    return (
        out.select(
            [
                c
                for c in (
                    "symbol",
                    "date",
                    "open",
                    "close",
                    "high",
                    "low",
                    "volume",
                    "turnover",
                    "amount",
                    "source",
                )
                if c in out.columns
            ]
        )
        .drop_nulls(["symbol", "date"])
        .unique(subset=["symbol", "date"], keep="last")
        .sort(["symbol", "date"])
    )


def implied_float_frame(
    tencent: pl.DataFrame,
    *,
    min_turnover: float = 0.001,
    max_turnover: float = 1.0,
) -> pl.DataFrame:
    """Daily implied float = volume / turnover on usable observations.

    Returns one row per (symbol, date) with ``implied_float`` non-null only when
    ``min_turnover <= turnover <= max_turnover``, ``volume > 0`` and the ratio is
    finite and positive.  Rows with unusable turnover are retained with a null
    implied value so the causal forward-fill can be built on the full bar grid.
    """
    if tencent.height == 0:
        return pl.DataFrame(
            schema={
                "symbol": pl.String,
                "date": pl.Date,
                "volume": pl.Float64,
                "turnover": pl.Float64,
                "close": pl.Float64,
                "implied_raw": pl.Float64,
                "implied_float": pl.Float64,
                "valid_obs": pl.Boolean,
            }
        )
    base = tencent.select(
        pl.col("symbol"),
        pl.col("date"),
        pl.col("volume").cast(pl.Float64).alias("volume"),
        pl.col("turnover").cast(pl.Float64).alias("turnover"),
        (
            pl.col("close").cast(pl.Float64)
            if "close" in tencent.columns
            else pl.lit(None, dtype=pl.Float64)
        ).alias("close"),
    )
    ratio = pl.when(
        (pl.col("turnover") > 0)
        & (pl.col("volume") > 0)
        & pl.col("turnover").is_finite()
        & pl.col("volume").is_finite()
    ).then(pl.col("volume") / pl.col("turnover")).otherwise(None)
    valid = (
        (pl.col("turnover") >= float(min_turnover))
        & (pl.col("turnover") <= float(max_turnover))
        & (pl.col("volume") > 0)
        & pl.col("volume").is_finite()
        & ratio.is_not_null()
        & (ratio > 0)
        & ratio.is_finite()
    )
    return (
        base.with_columns(ratio.alias("implied_raw"))
        .with_columns(
            pl.when(valid).then(pl.col("implied_raw")).otherwise(None).alias("implied_float"),
            valid.fill_null(False).alias("valid_obs"),
        )
        .sort(["symbol", "date"])
    )


def causal_fill_implied(implied: pl.DataFrame) -> pl.DataFrame:
    """Forward-fill the latest valid implied float within each symbol (past only).

    ``estimate`` is null before the first valid observation (never back-filled
    from the future).
    """
    if implied.height == 0:
        return implied
    return implied.sort(["symbol", "date"]).with_columns(
        pl.col("implied_float").forward_fill().over("symbol").alias("estimate")
    )


def _total_shares_asof(share_capital: pl.DataFrame, symbol: str) -> pl.DataFrame:
    if share_capital is None or share_capital.height == 0:
        return pl.DataFrame(schema={"available_date": pl.Date, "total_shares": pl.Float64})
    sub = share_capital.filter(pl.col("symbol").cast(pl.String) == symbol)
    if sub.height == 0:
        return pl.DataFrame(schema={"available_date": pl.Date, "total_shares": pl.Float64})
    date_col = "available_date" if "available_date" in sub.columns else "effective_date"
    return (
        sub.select(
            pl.col(date_col).cast(pl.Date).alias("available_date"),
            pl.col("total_shares").cast(pl.Float64).alias("total_shares"),
        )
        .drop_nulls("available_date")
        .filter(pl.col("total_shares") > 0)
        .sort("available_date")
        .unique(subset=["available_date"], keep="last")
    )


def build_symbol_estimates(
    tencent_bars: pl.DataFrame,
    *,
    bar_dates_by_symbol: dict[str, list[dt.date]] | None = None,
    share_capital: pl.DataFrame | None = None,
    config: RemediationConfig | None = None,
) -> tuple[pl.DataFrame, list[SymbolQuality]]:
    """Build causal daily float-share estimates + quality labels per symbol.

    ``bar_dates_by_symbol`` gives the warehouse trading-bar dates for each
    symbol.  When supplied, the estimate is emitted on every bar date from the
    first valid observation onward (causal forward-fill, null before the first
    valid observation), and coverage is computed against those bar days.
    Otherwise rows are emitted only on Tencent observation dates.
    """
    cfg = config or RemediationConfig()
    tencent_bars = tencent_bars.sort(["symbol", "date"]) if tencent_bars.height else tencent_bars
    implied = causal_fill_implied(
        implied_float_frame(
            tencent_bars,
            min_turnover=cfg.min_turnover,
            max_turnover=cfg.max_turnover,
        )
    )
    if implied.height == 0:
        return pl.DataFrame(
            schema={
                "symbol": pl.String,
                "date": pl.Date,
                "float_shares": pl.Float64,
                "float_shares_estimated": pl.Boolean,
                "source": pl.String,
                "method": pl.String,
                "quality_tier": pl.String,
                "confidence": pl.String,
                "available_date": pl.Date,
            }
        ), []
    out_frames: list[pl.DataFrame] = []
    qualities: list[SymbolQuality] = []
    symbols = sorted(implied["symbol"].unique().to_list())
    grouped = {k[0] if isinstance(k, tuple) else k: v for k, v in implied.partition_by("symbol", as_dict=True).items()}
    for sym in symbols:
        g = grouped.get(sym)
        if g is None or g.height == 0:
            continue
        g = g.sort("date")
        obs_dates = g["date"].to_list()
        est_vals = g["estimate"].to_numpy()
        raw_vals = g["implied_float"].to_numpy()
        valid_mask = np.isfinite(raw_vals) & (raw_vals > 0)
        n_valid = int(valid_mask.sum())
        # causal daily grid
        if bar_dates_by_symbol is not None:
            grid = sorted(d for d in bar_dates_by_symbol.get(sym, []) if isinstance(d, dt.date))
            if not grid:
                grid = obs_dates
        else:
            grid = obs_dates
        if n_valid > 0:
            first_valid_idx = int(np.flatnonzero(valid_mask)[0])
            first_valid_date = obs_dates[first_valid_idx]
            # For each grid date look up the latest obs.date <= grid date.
            pos = np.searchsorted(
                np.array([d.toordinal() for d in obs_dates], dtype=np.int64),
                np.array([d.toordinal() for d in grid], dtype=np.int64),
                side="right",
            ) - 1
            grid_est = np.full(len(grid), np.nan, dtype=np.float64)
            ok_pos = (pos >= 0) & (pos < len(obs_dates))
            grid_est[ok_pos] = est_vals[pos[ok_pos]]
            # drop dates before first valid observation (null)
            keep = np.isfinite(grid_est) & (np.array([d >= first_valid_date for d in grid]))
            grid_out = [d for d, k in zip(grid, keep, strict=True) if k]
            est_out = grid_est[keep]
        else:
            grid_out = []
            est_out = np.array([], dtype=np.float64)
        n_bar_days = len(grid)
        # coverage is measured against warehouse trading-bar days so missing
        # early Tencent history is not hidden by a shorter Tencent sample
        coverage = float(n_valid / n_bar_days) if n_bar_days else 0.0
        # dispersion of raw valid values vs trailing 5-observation median (diagnostic)
        dispersion: float | None = None
        if n_valid >= 5:
            prev_med = []
            buf: list[float] = []
            for v in raw_vals:
                if np.isfinite(v) and v > 0:
                    buf.append(float(v))
                    if len(buf) > 5:
                        buf.pop(0)
                    if len(buf) >= 3:
                        prev_med.append(abs(float(v) / float(np.median(buf)) - 1.0))
            if prev_med:
                dispersion = float(np.median(prev_med))
        # consistency with total shares (PIT available_date asof)
        above_total_frac: float | None = None
        if share_capital is not None and share_capital.height and grid_out:
            ts = _total_shares_asof(share_capital, sym)
            if ts.height:
                j = (
                    pl.DataFrame({"date": pl.Series(grid_out, dtype=pl.Date)})
                    .sort("date")
                    .join_asof(ts, left_on="date", right_on="available_date", strategy="backward")
                )
                tot = j["total_shares"].to_numpy()
                over = np.isfinite(tot) & (tot > 0) & (est_out > tot * (1.0 + (cfg.above_total_tolerance - 1.0)))
                denom = np.isfinite(tot) & (tot > 0)
                if denom.any():
                    above_total_frac = float(over[denom].sum() / denom.sum())
        reasons: list[str] = []
        tier = "estimated"
        confidence = "low"
        if n_valid == 0:
            tier = "unknown"
            confidence = "none"
            reasons.append("no_valid_turnover_observations")
        elif n_valid < cfg.min_valid_obs:
            tier = "invalid"
            confidence = "none"
            reasons.append(f"too_few_valid_obs:{n_valid}<{cfg.min_valid_obs}")
        elif above_total_frac is not None and above_total_frac > cfg.max_above_total_frac:
            tier = "invalid"
            confidence = "none"
            reasons.append(f"implied_above_total_fraction:{above_total_frac:.3f}")
        else:
            if (
                n_valid >= cfg.min_high_conf_obs
                and coverage >= cfg.high_conf_coverage
                and (above_total_frac is None or above_total_frac <= 0.05)
            ):
                confidence = "high"
            elif n_valid >= cfg.min_medium_conf_obs and coverage >= cfg.medium_conf_coverage:
                confidence = "medium"
            else:
                confidence = "low"
                reasons.append("sparse_coverage")
        # For invalid/unknown emit no usable estimate rows (never fake data);
        # for estimated rows clamp only tiny above-total excursions to total
        # shares and record it in method.
        if tier == "estimated":
            clamped = 0
            if share_capital is not None and share_capital.height and len(est_out):
                ts = _total_shares_asof(share_capital, sym)
                if ts.height:
                    j = (
                        pl.DataFrame({"date": pl.Series(grid_out, dtype=pl.Date)})
                        .sort("date")
                        .join_asof(ts, left_on="date", right_on="available_date", strategy="backward")
                    )
                    tot = j["total_shares"].to_numpy()
                    m = np.isfinite(tot) & (tot > 0) & (est_out > tot)
                    clamped = int(m.sum())
                    est_out = np.where(m, tot, est_out)
            frame = pl.DataFrame(
                {
                    "symbol": pl.Series([sym] * len(grid_out), dtype=pl.String),
                    "date": pl.Series(grid_out, dtype=pl.Date),
                    "float_shares": pl.Series(est_out, dtype=pl.Float64),
                    "float_shares_estimated": pl.Series(
                        [True] * len(grid_out), dtype=pl.Boolean
                    ),
                    "source": pl.Series(
                        ["tencent:stock_zh_a_hist_tx"] * len(grid_out), dtype=pl.String
                    ),
                    "method": pl.Series(
                        [
                            f"volume/turnover causal ffill; turnover>={cfg.min_turnover};"
                            f"clamped_to_total={clamped}"
                        ]
                        * len(grid_out),
                        dtype=pl.String,
                    ),
                    "quality_tier": pl.Series(["estimated"] * len(grid_out), dtype=pl.String),
                    "confidence": pl.Series([confidence] * len(grid_out), dtype=pl.String),
                    "available_date": pl.Series(grid_out, dtype=pl.Date),
                }
            )
            out_frames.append(frame)
        qualities.append(
            SymbolQuality(
                symbol=sym,
                quality_tier=tier,
                confidence=confidence,
                source="tencent:stock_zh_a_hist_tx turnover-implied",
                method=f"volume/turnover (min_turnover={cfg.min_turnover}, causal ffill)",
                n_valid_obs=n_valid,
                n_bar_days=n_bar_days,
                coverage=round(coverage, 6),
                median_daily_dispersion=round(dispersion, 6) if dispersion is not None else None,
                above_total_frac=round(above_total_frac, 6) if above_total_frac is not None else None,
                first_date=str(obs_dates[0]) if obs_dates else None,
                last_date=str(obs_dates[-1]) if obs_dates else None,
                reasons=reasons,
            )
        )
    frame_out = pl.concat(out_frames, how="vertical") if out_frames else pl.DataFrame(
        schema={
            "symbol": pl.String,
            "date": pl.Date,
            "float_shares": pl.Float64,
            "float_shares_estimated": pl.Boolean,
            "source": pl.String,
            "method": pl.String,
            "quality_tier": pl.String,
            "confidence": pl.String,
            "available_date": pl.Date,
        }
    )
    if frame_out.height:
        frame_out = (
            frame_out.sort(["symbol", "date"])
            .unique(subset=["symbol", "date"], keep="last")
            .sort(["symbol", "date"])
        )
    return frame_out, qualities


def _rank01(x: np.ndarray) -> np.ndarray:
    out = np.full(len(x), np.nan, dtype=np.float64)
    ok = np.isfinite(x)
    if ok.sum() == 0:
        return out
    vals = x[ok]
    order = np.argsort(vals, kind="mergesort")
    ranks = np.empty(len(vals), dtype=np.float64)
    ranks[order] = np.arange(len(vals), dtype=np.float64)
    # average ties
    _, inv, counts = np.unique(vals, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    ranks = (sums / counts)[inv]
    out[ok] = ranks / max(len(vals) - 1, 1)
    return out


def masking_validation(
    tencent_bars: pl.DataFrame,
    true_daily: pl.DataFrame,
    *,
    categories: dict[str, list[str]] | None = None,
    min_turnover: float = 0.001,
    min_years: tuple[int, int] = (2016, 2025),
    lead: int = 1,
) -> dict[str, Any]:
    """Masking test: pretend a normal stock lacks float shares and estimate them.

    ``true_daily`` must contain ``symbol, date, float_shares`` (warehouse Sina
    daily series, already independently cross-validated in Phase 3.3).  The
    estimator uses only Tencent volume/turnover and causal forward-fill with a
    one-day information lead (an estimate on date *t* may only be based on
    Tencent observations up to *t - lead* trading rows), making the test
    conservative with respect to same-day PIT availability.
    """
    if tencent_bars.height == 0 or true_daily.height == 0:
        return {"n_symbols": 0, "n_obs": 0, "metrics": {}}
    lo = dt.date(min_years[0], 1, 1)
    hi = dt.date(min_years[1], 12, 31)
    bars = tencent_bars.filter(pl.col("date").is_between(lo, hi)).sort(["symbol", "date"])
    true = true_daily.filter(pl.col("date").is_between(lo, hi)).sort(["symbol", "date"])
    implied = implied_float_frame(bars, min_turnover=min_turnover, max_turnover=1.0)
    symbols = sorted(set(implied["symbol"].to_list()) & set(true["symbol"].to_list()))
    if not symbols:
        return {"n_symbols": 0, "n_obs": 0, "metrics": {}}
    implied = implied.filter(pl.col("symbol").is_in(symbols))
    true = true.filter(pl.col("symbol").is_in(symbols))
    frames: list[pl.DataFrame] = []
    grouped = {
        (k[0] if isinstance(k, tuple) else k): v for k, v in implied.partition_by("symbol", as_dict=True).items()
    }
    tgrouped = {
        (k[0] if isinstance(k, tuple) else k): v for k, v in true.partition_by("symbol", as_dict=True).items()
    }
    for sym in symbols:
        g = grouped.get(sym)
        tg = tgrouped.get(sym)
        if g is None or tg is None or g.height == 0 or tg.height == 0:
            continue
        g = g.sort("date")
        # causal estimate with lead-day delay: estimate on date d uses latest
        # valid Tencent observation on/before d - `lead` bars.
        dates = g["date"].to_list()
        raw = g["implied_float"].to_numpy()
        valid_dates = [dates[i] for i in range(len(dates)) if np.isfinite(raw[i]) and raw[i] > 0]
        valid_vals = [float(raw[i]) for i in range(len(dates)) if np.isfinite(raw[i]) and raw[i] > 0]
        if not valid_dates:
            continue
        vd_ord = np.array([d.toordinal() for d in valid_dates], dtype=np.int64)
        vv = np.array(valid_vals, dtype=np.float64)
        td = tg.select(["symbol", "date", "float_shares"]).sort("date")
        tdates = td["date"].to_list()
        tvals = td["float_shares"].to_numpy().astype(np.float64)
        # lead: map target estimation date d -> cutoff d - lead (lead trading rows earlier)
        row_by_date = {d: i for i, d in enumerate(dates)}
        est = np.full(len(tdates), np.nan, dtype=np.float64)
        for j, d in enumerate(tdates):
            r = row_by_date.get(d)
            if r is None:
                # use previous trading row in Tencent data
                r = bisect.bisect_right(dates, d) - 1
                if r < 0:
                    continue
            cutoff_idx = r - int(lead) if lead > 0 else r
            if cutoff_idx < 0:
                continue
            cutoff_date = dates[cutoff_idx]
            pos = bisect.bisect_right(vd_ord, cutoff_date.toordinal()) - 1
            if pos >= 0:
                est[j] = vv[pos]
        ok = np.isfinite(est) & np.isfinite(tvals) & (tvals > 0) & (est > 0)
        if ok.any():
            frames.append(
                pl.DataFrame(
                    {
                        "symbol": [sym] * int(ok.sum()),
                        "date": pl.Series([d for d, k in zip(tdates, ok, strict=True) if k], dtype=pl.Date),
                        "true_float": tvals[ok],
                        "est_float": est[ok],
                    }
                )
            )
    if not frames:
        return {"n_symbols": 0, "n_obs": 0, "metrics": {}}
    df = pl.concat(frames, how="vertical").sort(["symbol", "date"])
    # attach close from Tencent (or warehouse bars not needed; use Tencent close)
    closes = bars.select(["symbol", "date", pl.col("close").alias("close")])
    df = df.join(closes, on=["symbol", "date"], how="left")
    df = df.with_columns(
        pl.when(pl.col("close") > 0).then(pl.col("true_float") * pl.col("close")).otherwise(None).alias("true_cap"),
        pl.when(pl.col("close") > 0).then(pl.col("est_float") * pl.col("close")).otherwise(None).alias("est_cap"),
    )
    rel = (df["est_float"].to_numpy() / df["true_float"].to_numpy() - 1.0)
    abs_rel = np.abs(rel)

    def _stats(arr: np.ndarray) -> dict[str, Any]:
        arr = arr[np.isfinite(arr)]
        if not len(arr):
            return {"n": 0}
        return {
            "n": int(len(arr)),
            "mape_median": float(np.median(arr)),
            "mape_p90": float(np.quantile(arr, 0.90)),
            "mape_p95": float(np.quantile(arr, 0.95)),
            "mape_p99": float(np.quantile(arr, 0.99)),
            "mape_mean": float(np.mean(arr)),
            "within_1pct": float(np.mean(arr <= 0.01)),
            "within_5pct": float(np.mean(arr <= 0.05)),
        }

    metrics = _stats(abs_rel)
    metrics["median_signed_error"] = float(np.median(rel[np.isfinite(rel)]))
    metrics["p99_signed_abs"] = float(np.quantile(rel[np.isfinite(rel)], 0.99))
    # per-date cross-sectional rank metrics (true vs estimated float cap)
    rank_corrs: list[float] = []
    top30_overlaps: list[float] = []
    tail_abs_rel: list[np.ndarray] = []
    for (_,), g in df.filter(
        pl.col("true_cap").is_not_null() & pl.col("est_cap").is_not_null()
    ).group_by(["date"]):
        if g.height < 30:
            continue
        t = g["true_cap"].to_numpy()
        e = g["est_cap"].to_numpy()
        rt = _rank01(t)
        re = _rank01(e)
        ok = np.isfinite(rt) & np.isfinite(re)
        if ok.sum() >= 10 and np.std(rt[ok]) > 0 and np.std(re[ok]) > 0:
            rank_corrs.append(float(np.corrcoef(rt[ok], re[ok])[0, 1]))
        n_top = min(30, g.height)
        ti = set(np.argsort(t, kind="mergesort")[:n_top].tolist())
        ei = set(np.argsort(e, kind="mergesort")[:n_top].tolist())
        top30_overlaps.append(len(ti & ei) / n_top)
        # bottom-20% tail MAPE
        thr = float(np.quantile(t, 0.20))
        m = t <= thr
        tail_abs_rel.append(np.abs(e[m] / t[m] - 1.0))
    if rank_corrs:
        metrics["rank_corr_median"] = float(np.median(rank_corrs))
        metrics["rank_corr_p05"] = float(np.quantile(rank_corrs, 0.05))
        metrics["rank_corr_min"] = float(np.min(rank_corrs))
    if top30_overlaps:
        metrics["top30_overlap_mean"] = float(np.mean(top30_overlaps))
        metrics["top30_overlap_min"] = float(np.min(top30_overlaps))
    if tail_abs_rel:
        tail = np.concatenate(tail_abs_rel)
        metrics["tail_bottom20_mape_median"] = float(np.median(tail))
        metrics["tail_bottom20_mape_p95"] = float(np.quantile(tail, 0.95))
        metrics["tail_bottom20_mape_p99"] = float(np.quantile(tail, 0.99))
    # share-change day diagnostics
    chg_parts: list[np.ndarray] = []
    for (_,), g in df.sort(["symbol", "date"]).with_columns(
        (pl.col("true_float") / pl.col("true_float").shift(1).over("symbol") - 1.0).alias("chg")
    ).group_by(["symbol"]):
        ch = g["chg"].to_numpy()
        m = np.isfinite(ch) & (np.abs(ch) > 0.20)
        if m.any():
            a = g["est_float"].to_numpy()[m]
            t = g["true_float"].to_numpy()[m]
            chg_parts.append(np.abs(a / t - 1.0))
    if chg_parts:
        c = np.concatenate(chg_parts)
        metrics["share_change_days_n"] = int(len(c))
        metrics["share_change_days_mape_median"] = float(np.median(c))
        metrics["share_change_days_mape_p95"] = float(np.quantile(c, 0.95))
        metrics["share_change_days_mape_p99"] = float(np.quantile(c, 0.99))
    # categories
    category_metrics: dict[str, Any] = {}
    if categories:
        for cname, syms in categories.items():
            sub = df.filter(pl.col("symbol").is_in(syms))
            if sub.height == 0:
                category_metrics[cname] = {"n_symbols": 0, "n_obs": 0}
                continue
            r = (sub["est_float"].to_numpy() / sub["true_float"].to_numpy() - 1.0)
            st = _stats(np.abs(r))
            st["n_symbols"] = int(sub["symbol"].n_unique())
            category_metrics[cname] = st
    return {
        "n_symbols": int(df["symbol"].n_unique()),
        "n_obs": int(df.height),
        "n_dates": int(df["date"].n_unique()),
        "lead_days": int(lead),
        "min_turnover": float(min_turnover),
        "metrics": metrics,
        "category_metrics": category_metrics,
        "notes": [
            "Ground truth is the warehouse Sina daily outstanding_share series (independently cross-validated in Phase 3.3; not official).",
            "Estimator uses only Tencent volume/turnover with a causal lead-day delay (no future information).",
            "Estimated float shares are labelled 'estimated', never official.",
        ],
    }


def merge_float_overlay(
    base_float_daily: pl.DataFrame | None,
    overlay: pl.DataFrame | None,
    *,
    overlay_wins: bool = True,
) -> pl.DataFrame:
    """Merge a remediation overlay into a warehouse float_shares_daily frame.

    Only rows for symbols/dates that exist in the overlay are added; existing
    warehouse rows are kept unless ``overlay_wins=True`` and the same
    (symbol, date) key exists in both.  Output columns are restricted to the
    canonical ``symbol, date, float_shares, source, retrieved_at`` schema plus
    optional quality metadata stripped by the factor join.
    """
    if overlay is None or overlay.height == 0:
        return base_float_daily if base_float_daily is not None else pl.DataFrame()
    ov = overlay.select(
        pl.col("symbol").cast(pl.String),
        pl.col("date").cast(pl.Date),
        pl.col("float_shares").cast(pl.Float64),
        (
            pl.col("source").cast(pl.String)
            if "source" in overlay.columns
            else pl.lit("phase3_5_remediation").alias("source")
        ),
    )
    base = (
        base_float_daily.select(
            pl.col("symbol").cast(pl.String),
            pl.col("date").cast(pl.Date),
            pl.col("float_shares").cast(pl.Float64),
            (
                pl.col("source").cast(pl.String)
                if "source" in base_float_daily.columns
                else pl.lit("warehouse").alias("source")
            ),
        )
        if base_float_daily is not None and base_float_daily.height
        else pl.DataFrame(schema={"symbol": pl.String, "date": pl.Date, "float_shares": pl.Float64, "source": pl.String})
    )
    out = pl.concat([base, ov], how="vertical")
    if overlay_wins:
        # overlay rows are appended last; keep last per key
        out = out.unique(subset=["symbol", "date"], keep="last")
    else:
        out = out.unique(subset=["symbol", "date"], keep="first")
    return out.sort(["symbol", "date"])


def load_overlay(path: Path | str) -> pl.DataFrame:
    p = Path(path)
    if not p.exists():
        return pl.DataFrame()
    return pl.read_parquet(p)


def write_overlay(
    overlay: pl.DataFrame,
    out_dir: Path | str,
    *,
    qualities: list[SymbolQuality] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    parquet_path = out / "float_shares_remediated.parquet"
    tmp = parquet_path.with_suffix(".parquet.tmp")
    overlay.write_parquet(tmp)
    tmp.replace(parquet_path)
    meta = {
        "schema": OVERLAY_SCHEMA,
        "overlay_version": OVERLAY_VERSION,
        "parquet_path": str(parquet_path),
        "rows": int(overlay.height),
        "symbols": int(overlay["symbol"].n_unique()) if overlay.height else 0,
        "estimated": True,
        "quality_note": "All remediation rows are Tencent turnover-implied estimates, never official.",
        "quality_labels": [q.to_dict() for q in (qualities or [])],
    }
    if metadata:
        meta.update(metadata)
    meta_path = out / "remediation_metadata.json"
    tmpj = meta_path.with_suffix(".json.tmp")
    tmpj.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )
    tmpj.replace(meta_path)
    return meta


def quality_counts(qualities: list[SymbolQuality]) -> dict[str, int]:
    counts = {t: 0 for t in QUALITY_TIERS}
    for q in qualities:
        counts[q.quality_tier] = counts.get(q.quality_tier, 0) + 1
    return counts
