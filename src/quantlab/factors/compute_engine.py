"""Phase 3 factor computation engine: 39-factor library + two window conventions.

Two observation-window modes (see :class:`FactorWindowConfig`):

* ``valid_observations`` — trailing ``w`` valid bar rows per symbol (Phase 2
  convention).  Suspended/missing days do not consume observations.
* ``trading_days`` — trailing ``w`` exchange trading-calendar rows.  Missing
  bars inside the window are null (never silently replaced); with
  ``missing_policy='carry'`` a lagged price may come from the most recent bar
  within ``max_staleness`` trading days and is flagged ``stale_flag``.

``max_calendar_span`` caps the calendar span of the window in both modes, so a
stock resuming after a half-year suspension cannot silently reuse a stale price
as a "20-trading-day" lookback.  Every output row carries window diagnostics
(``window_mode``, ``window_start_date``, ``window_span_days``, ``stale_flag``).

All expressions are strictly backward-looking (``shift`` / ``rolling_*`` with
``over("symbol")``); there are no negative shifts, no centred windows and no
full-sample statistics.  Prefix invariance is covered by tests for every factor.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from quantlab.errors import BacktestError
from quantlab.factors.base import (
    FactorDefinition,
    FactorWindowConfig,
    default_max_calendar_span,
    resolve_definition,
)

PANEL_COLUMNS = (
    "symbol",
    "date",
    "factor_value",
    "window_mode",
    "window_start_date",
    "window_span_days",
    "stale_flag",
)

PANEL_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String,
    "date": pl.Date,
    "factor_value": pl.Float64,
    "window_mode": pl.String,
    "window_start_date": pl.Date,
    "window_span_days": pl.Int32,
    "stale_flag": pl.Boolean,
}

# handlers whose lagged price may use missing_policy='carry' in trading_days mode
_CARRY_LAG_KINDS = {"reversal", "momentum", "overnight_return"}

# handlers whose single-lag day count differs from the window parameter
_LAG_OVERRIDES = {
    "momentum_skip": lambda w, p: w,
    "rolling_std_returns": lambda w, p: w,
    "downside_volatility": lambda w, p: w,
    "upside_volatility": lambda w, p: w,
    "amplitude": lambda w, p: w,
    "max_drawdown": lambda w, p: max(w - 1, 0),
    "volume_ratio": lambda w, p: w,
    "volume_volatility": lambda w, p: max(w - 1, 0),
    "amount_mean": lambda w, p: max(w - 1, 0),
    "amihud": lambda w, p: w,
    "zero_volume_ratio": lambda w, p: max(w - 1, 0),
    "rolling_corr_pv": lambda w, p: max(w - 1, 0),
    "rolling_corr_rv": lambda w, p: w,
    "rolling_corr_pa": lambda w, p: max(w - 1, 0),
    "close_location_value": lambda w, p: 0,
    "overnight_return": lambda w, p: 1,
    "intraday_return": lambda w, p: 0,
    "rsi": lambda w, p: w,
    "ma_bias": lambda w, p: max(w - 1, 0),
    "bollinger_position": lambda w, p: max(w - 1, 0),
    "atr": lambda w, p: w,
    "high_low_range": lambda w, p: max(w - 1, 0),
    "raw_close": lambda w, p: 0,
    "log_price": lambda w, p: 0,
    "low_price": lambda w, p: 0,
    "price_percentile": lambda w, p: 0,
    "listing_age": lambda w, p: 0,
    "market_cap": lambda w, p: 0,
    "log_market_cap": lambda w, p: 0,
    "float_market_cap": lambda w, p: 0,
    "log_float_market_cap": lambda w, p: 0,
    "float_ratio": lambda w, p: 0,
    "restricted_ratio": lambda w, p: 0,
    "share_change_60d": lambda w, p: w,
    "amount_median": lambda w, p: max(w - 1, 0),
    "turnover_mean": lambda w, p: max(w - 1, 0),
    "volume_mean": lambda w, p: max(w - 1, 0),
    "amount_volatility": lambda w, p: max(w - 1, 0),
    "suspension_days": lambda w, p: w,
    "days_since_resume": lambda w, p: w,
    "recent_missing_ratio": lambda w, p: w,
}

# Factor kinds that need point-in-time reference joins (share capital).
_REFERENCE_KINDS = {
    "market_cap", "log_market_cap", "float_market_cap", "log_float_market_cap",
    "float_ratio", "restricted_ratio", "share_change_60d",
}
# Factor kinds computed on a dense trading-calendar presence grid regardless of mode.
_CALENDAR_KINDS = {"suspension_days", "days_since_resume", "recent_missing_ratio"}


def lag_rows_for(definition: FactorDefinition) -> int:
    kind = definition.implementation_kind
    w = int(definition.window)
    params = definition.params_dict()
    fn = _LAG_OVERRIDES.get(kind)
    if fn is not None:
        return max(int(fn(w, params)), 0)
    return max(w, 0)


def _over(expr: pl.Expr) -> pl.Expr:
    return expr.over("symbol")


def _rolling_corr(x: pl.Expr, y: pl.Expr, w: int, min_obs: int) -> pl.Expr:
    valid = x.is_not_null() & y.is_not_null()
    xv = pl.when(valid).then(x).otherwise(None)
    yv = pl.when(valid).then(y).otherwise(None)
    n = valid.cast(pl.Float64).rolling_sum(w, min_samples=min_obs).over("symbol")
    sx = xv.fill_null(0.0).rolling_sum(w, min_samples=1).over("symbol")
    sy = yv.fill_null(0.0).rolling_sum(w, min_samples=1).over("symbol")
    sxx = (xv * xv).fill_null(0.0).rolling_sum(w, min_samples=1).over("symbol")
    syy = (yv * yv).fill_null(0.0).rolling_sum(w, min_samples=1).over("symbol")
    sxy = (xv * yv).fill_null(0.0).rolling_sum(w, min_samples=1).over("symbol")
    num = n * sxy - sx * sy
    vx = n * sxx - sx * sx
    vy = n * syy - sy * sy
    tol_x = (n * sxx).abs() * 1e-10 + 1e-30
    tol_y = (n * syy).abs() * 1e-10 + 1e-30
    den = (vx * vy).sqrt()
    return pl.when((n >= min_obs) & (vx > tol_x) & (vy > tol_y) & (den > 0)).then(num / den).otherwise(None)


def _prepare_frame(bars: pl.DataFrame, *, window_mode: str) -> pl.DataFrame:
    if bars.height == 0:
        return pl.DataFrame()
    cols = set(bars.columns)
    if "symbol" not in cols or "date" not in cols:
        raise BacktestError("bars must contain symbol and date columns")
    if "adj_close" not in cols and not {"close"} <= cols:
        raise BacktestError("bars must contain adj_close (or close)")
    frame = bars.select(
        pl.col("symbol").cast(pl.String),
        pl.col("date").cast(pl.Date),
        *[
            (
                pl.col(c).cast(pl.Float64)
                if c in cols
                else pl.lit(None, dtype=pl.Float64).alias(c)
            )
            for c in ("open", "high", "low", "close", "volume", "amount", "turnover_rate_pct")
        ],
        (
            pl.col("signal_factor").cast(pl.Float64)
            if "signal_factor" in cols
            else pl.lit(None, dtype=pl.Float64).alias("signal_factor")
        ),
        (
            pl.col("adj_close").cast(pl.Float64)
            if "adj_close" in cols
            else pl.lit(None, dtype=pl.Float64).alias("adj_close")
        ),
    ).drop_nulls(["symbol", "date"])
    frame = frame.unique(subset=["symbol", "date"], keep="last")
    # derive adjusted prices: prefer explicit adj_close; fall back to close*sf
    sf_from_adj = pl.when(pl.col("close") > 0).then(pl.col("adj_close") / pl.col("close")).otherwise(None)
    sf = (
        pl.when(pl.col("signal_factor").is_not_null())
        .then(pl.col("signal_factor"))
        .otherwise(sf_from_adj)
        .fill_null(1.0)
    )
    frame = frame.with_columns(
        sf.alias("signal_factor"),
        pl.when(pl.col("adj_close").is_not_null())
        .then(pl.col("adj_close"))
        .when(pl.col("close").is_not_null())
        .then(pl.col("close") * sf)
        .otherwise(None)
        .alias("adj_close"),
        (pl.col("open") * sf).alias("adj_open"),
        (pl.col("high") * sf).alias("adj_high"),
        (pl.col("low") * sf).alias("adj_low"),
    )
    # valid bar: finite positive adj_close; other fields optional per factor
    valid = (
        pl.col("adj_close").is_not_null()
        & pl.col("adj_close").is_finite()
        & (pl.col("adj_close") > 0)
    )
    frame = frame.with_columns(valid.alias("_valid_bar"))
    if window_mode == "valid_observations":
        frame = frame.filter(pl.col("_valid_bar"))
    return frame.sort("symbol", "date")


def _dense_grid(frame: pl.DataFrame, calendar: list) -> pl.DataFrame:
    """Reindex every symbol onto the trading calendar between its first/last bar."""
    cal_dates = sorted(d for d in calendar if d is not None)
    if not cal_dates:
        raise BacktestError("trading_days window mode requires a non-empty trading calendar")
    cal = pl.DataFrame({"date": cal_dates}).with_row_index("cal_idx").with_columns(
        pl.col("cal_idx").cast(pl.Int32)
    )
    c2 = cal.rename({"date": "dmin", "cal_idx": "imin"})
    c3 = cal.rename({"date": "dmax", "cal_idx": "imax"})
    ranges = (
        frame.group_by("symbol")
        .agg(pl.col("date").min().alias("dmin"), pl.col("date").max().alias("dmax"))
        .join(c2, on="dmin", how="left")
        .join(c3, on="dmax", how="left")
        .filter(pl.col("imin").is_not_null() & pl.col("imax").is_not_null())
        .sort("symbol")
    )
    if ranges.height == 0:
        raise BacktestError("no bars fall inside the supplied trading calendar")
    lengths = (ranges["imax"] - ranges["imin"] + 1).to_numpy().astype(np.int64)
    total = int(lengths.sum())
    symbols = ranges["symbol"].to_list()
    sym_codes = np.repeat(np.arange(len(symbols), dtype=np.int32), lengths)
    # build cal_idx = concatenate(arange(imin, imax+1))
    starts = ranges["imin"].to_numpy().astype(np.int64)
    offsets = np.concatenate([[0], np.cumsum(lengths)[:-1]])
    idx = np.arange(total, dtype=np.int64) - np.repeat(offsets, lengths) + np.repeat(starts, lengths)
    grid = pl.DataFrame(
        {"sym_code": sym_codes, "cal_idx": idx.astype(np.int32)}
    )
    sym_map = pl.DataFrame({"sym_code": np.arange(len(symbols), dtype=np.int32), "symbol": symbols})
    grid = (
        grid.join(sym_map, on="sym_code", how="left")
        .join(cal, on="cal_idx", how="left")
        .join(frame, on=["symbol", "date"], how="left")
        .sort("symbol", "date")
    )
    grid = grid.with_columns(
        pl.col("_valid_bar").fill_null(False).alias("_valid_bar")
    )
    return grid


def _add_aux(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.with_columns(
        pl.int_range(pl.len()).over("symbol").cast(pl.Int32).alias("_row"),
        pl.col("adj_close").shift(1).over("symbol").alias("_prev_adj"),
        (pl.col("adj_close") / pl.col("adj_close").shift(1).over("symbol") - 1.0)
        .alias("_ret1"),
    ).with_columns(
        pl.when(
            (pl.col("_prev_adj") > 0)
            & pl.col("adj_close").is_not_null()
            & pl.col("adj_close").is_finite()
        )
        .then(pl.col("_ret1"))
        .otherwise(None)
        .alias("_ret1")
    )


def _value_expression(
    defn: FactorDefinition, *, carry_lag: pl.Expr | None = None
) -> pl.Expr | None:
    """Return the Polars expression for the factor value (None => special handler)."""
    kind = defn.implementation_kind
    w = int(defn.window)
    min_obs = int(defn.min_observations)
    params = defn.params_dict()

    if kind in ("reversal", "momentum"):
        prev = carry_lag if carry_lag is not None else pl.col("adj_close").shift(w).over("symbol")
        mom = (
            pl.when(prev.is_not_null() & (prev > 0))
            .then(pl.col("adj_close") / prev - 1.0)
            .otherwise(None)
        )
        return -mom if kind == "reversal" else mom
    if kind == "momentum_skip":
        skip = int(params.get("skip", 20))
        p1 = pl.col("adj_close").shift(skip).over("symbol")
        p0 = pl.col("adj_close").shift(w).over("symbol")
        return pl.when((p0 > 0) & p1.is_not_null()).then(p1 / p0 - 1.0).otherwise(None)
    if kind == "rolling_std_returns":
        return pl.col("_ret1").rolling_std(window_size=w, min_samples=min_obs, ddof=1).over("symbol")
    if kind == "downside_volatility":
        sq = (
            pl.when(pl.col("_ret1").is_null())
            .then(None)
            .when(pl.col("_ret1") < 0)
            .then(pl.col("_ret1") * pl.col("_ret1"))
            .otherwise(0.0)
        )
        n = pl.col("_ret1").is_not_null().cast(pl.Float64).rolling_sum(w, min_samples=min_obs).over("symbol")
        s = sq.rolling_sum(w, min_samples=min_obs).over("symbol")
        return pl.when((n > 1) & (s >= 0)).then((s / (n - 1.0)).sqrt()).otherwise(None)
    if kind == "upside_volatility":
        sq = (
            pl.when(pl.col("_ret1").is_null())
            .then(None)
            .when(pl.col("_ret1") > 0)
            .then(pl.col("_ret1") * pl.col("_ret1"))
            .otherwise(0.0)
        )
        n = pl.col("_ret1").is_not_null().cast(pl.Float64).rolling_sum(w, min_samples=min_obs).over("symbol")
        s = sq.rolling_sum(w, min_samples=min_obs).over("symbol")
        return pl.when((n > 1) & (s >= 0)).then((s / (n - 1.0)).sqrt()).otherwise(None)
    if kind == "amplitude":
        amp = (
            pl.when(
                (pl.col("_prev_adj") > 0)
                & pl.col("adj_high").is_not_null()
                & pl.col("adj_low").is_not_null()
            )
            .then((pl.col("adj_high") - pl.col("adj_low")) / pl.col("_prev_adj"))
            .otherwise(None)
        )
        return amp.rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "volume_ratio":
        avg = (
            pl.col("volume")
            .shift(1)
            .rolling_mean(window_size=w, min_samples=min_obs)
            .over("symbol")
        )
        return (
            pl.when((avg > 0) & pl.col("volume").is_not_null())
            .then(pl.col("volume") / avg)
            .otherwise(None)
        )
    if kind == "volume_volatility":
        std = pl.col("volume").rolling_std(window_size=w, min_samples=min_obs, ddof=1).over("symbol")
        mean = pl.col("volume").rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
        return pl.when(mean > 0).then(std / mean).otherwise(None)
    if kind == "amount_mean":
        return pl.col("amount").rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "amihud":
        illiq = (
            pl.when(pl.col("_ret1").is_not_null() & (pl.col("amount") > 0))
            .then(pl.col("_ret1").abs() / pl.col("amount") * 1e9)
            .otherwise(None)
        )
        return illiq.rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "zero_volume_ratio":
        zv = (
            pl.when(pl.col("volume").is_null())
            .then(None)
            .when(pl.col("volume") <= 0)
            .then(1.0)
            .otherwise(0.0)
        )
        return zv.rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "rolling_corr_pv":
        return _rolling_corr(pl.col("adj_close"), pl.col("volume"), w, min_obs)
    if kind == "rolling_corr_rv":
        return _rolling_corr(pl.col("_ret1"), pl.col("volume"), w, min_obs)
    if kind == "rolling_corr_pa":
        return _rolling_corr(pl.col("adj_close"), pl.col("amount"), w, min_obs)
    if kind == "close_location_value":
        rng = pl.col("high") - pl.col("low")
        return (
            pl.when(rng > 0)
            .then(((pl.col("close") - pl.col("low")) - (pl.col("high") - pl.col("close"))) / rng)
            .otherwise(None)
        )
    if kind == "overnight_return":
        prev = carry_lag if carry_lag is not None else pl.col("_prev_adj")
        return (
            pl.when((prev > 0) & pl.col("adj_open").is_not_null())
            .then(pl.col("adj_open") / prev - 1.0)
            .otherwise(None)
        )
    if kind == "intraday_return":
        return (
            pl.when((pl.col("open") > 0) & pl.col("close").is_not_null())
            .then(pl.col("close") / pl.col("open") - 1.0)
            .otherwise(None)
        )
    if kind == "rsi":
        diff = pl.col("adj_close") - pl.col("_prev_adj")
        gain = (
            pl.when(diff.is_null())
            .then(None)
            .when(diff > 0)
            .then(diff)
            .otherwise(0.0)
        )
        loss = (
            pl.when(diff.is_null())
            .then(None)
            .when(diff < 0)
            .then(-diff)
            .otherwise(0.0)
        )
        ag = gain.rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
        al = loss.rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
        tot = ag + al
        return (
            pl.when(tot > 0)
            .then(100.0 * ag / tot)
            .when(ag.is_not_null() & al.is_not_null())
            .then(50.0)
            .otherwise(None)
        )
    if kind == "ma_bias":
        ma = pl.col("adj_close").rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
        return pl.when(ma > 0).then(pl.col("adj_close") / ma - 1.0).otherwise(None)
    if kind == "bollinger_position":
        ma = pl.col("adj_close").rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
        sd = pl.col("adj_close").rolling_std(window_size=w, min_samples=min_obs, ddof=1).over("symbol")
        return pl.when(sd > 0).then((pl.col("adj_close") - ma) / (2.0 * sd)).otherwise(None)
    if kind == "atr":
        tr = pl.when(
            pl.col("adj_high").is_not_null()
            & pl.col("adj_low").is_not_null()
            & pl.col("_prev_adj").is_not_null()
        ).then(
            pl.max_horizontal(
                pl.col("adj_high") - pl.col("adj_low"),
                (pl.col("adj_high") - pl.col("_prev_adj")).abs(),
                (pl.col("adj_low") - pl.col("_prev_adj")).abs(),
            )
        ).otherwise(None)
        return tr.rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "high_low_range":
        rng = (
            pl.when(
                pl.col("adj_high").is_not_null()
                & pl.col("adj_low").is_not_null()
                & (pl.col("adj_close") > 0)
            )
            .then((pl.col("adj_high") - pl.col("adj_low")) / pl.col("adj_close"))
            .otherwise(None)
        )
        return rng.rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "raw_close":
        return pl.when(pl.col("close") > 0).then(pl.col("close")).otherwise(None)
    if kind == "log_price":
        return (
            pl.when(pl.col("close") > 0)
            .then(pl.col("close").log())
            .otherwise(None)
        )
    if kind == "low_price":
        threshold = float(params.get("threshold", 5.0))
        return (
            pl.when(pl.col("close") > 0)
            .then((pl.col("close") < threshold).cast(pl.Float64))
            .otherwise(None)
        )
    if kind == "amount_median":
        return pl.col("amount").rolling_median(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "turnover_mean":
        return (
            pl.col("turnover_rate_pct")
            .rolling_mean(window_size=w, min_samples=min_obs)
            .over("symbol")
        )
    if kind == "volume_mean":
        return pl.col("volume").rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    if kind == "amount_volatility":
        std = pl.col("amount").rolling_std(window_size=w, min_samples=min_obs, ddof=1).over("symbol")
        mean = pl.col("amount").rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
        return pl.when(mean > 0).then(std / mean).otherwise(None)
    return None


def _empty_panel() -> pl.DataFrame:
    return pl.DataFrame(schema=PANEL_SCHEMA)


def _join_share_reference(frame: pl.DataFrame, reference: dict | None) -> tuple[pl.DataFrame, bool]:
    """Join PIT share capital as-of ``available_date <= date`` (never future)."""
    if not reference:
        return frame, False
    sc = reference.get("share_capital")
    if sc is None or not isinstance(sc, pl.DataFrame) or sc.height == 0:
        return frame, False
    cols = set(sc.columns)
    if not {"symbol", "available_date"} <= cols:
        return frame, False
    total_expr = (
        pl.col("total_shares").cast(pl.Float64)
        if "total_shares" in cols
        else pl.lit(None, dtype=pl.Float64)
    )
    float_expr = (
        pl.col("float_shares").cast(pl.Float64)
        if "float_shares" in cols
        else pl.lit(None, dtype=pl.Float64)
    )
    est_expr = (
        pl.col("is_estimated").cast(pl.Boolean).fill_null(False)
        if "is_estimated" in cols
        else pl.lit(False, dtype=pl.Boolean)
    )
    eff_expr = (
        pl.col("effective_date").cast(pl.Date)
        if "effective_date" in cols
        else pl.lit(None, dtype=pl.Date)
    )
    sc_df = (
        sc.select(
            pl.col("symbol").cast(pl.String),
            pl.col("available_date").cast(pl.Date).alias("_avail"),
            total_expr.alias("_total_shares_asof"),
            float_expr.alias("_float_shares_cninfo"),
            est_expr.alias("_is_est"),
            eff_expr.alias("_eff"),
        )
        .drop_nulls(["symbol", "_avail"])
        .filter((pl.col("_total_shares_asof") > 0) | (pl.col("_float_shares_cninfo") > 0))
        # Deterministic tie-break on duplicate available_date: prefer official
        # (is_estimated=False), then latest effective_date, then larger
        # total/float shares.  Prevents row-order / multithreading from changing
        # historical factor values when reference data are truncated.
        .sort(
            ["symbol", "_avail", "_is_est", "_eff", "_total_shares_asof", "_float_shares_cninfo"],
            descending=[False, False, True, True, True, True],
            nulls_last=False,
        )
        .unique(subset=["symbol", "_avail"], keep="last")
        .sort(["symbol", "_avail"])
        .drop("_eff")
    )
    joined = frame.sort(["symbol", "date"]).join_asof(
        sc_df,
        left_on="date",
        right_on="_avail",
        by="symbol",
        strategy="backward",
        check_sortedness=False,
    ).drop("_is_est")
    # Daily Sina outstanding_share is exact per traded day; prefer it for float shares.
    fsd = reference.get("float_shares_daily")
    if fsd is not None and isinstance(fsd, pl.DataFrame) and fsd.height:
        if {"symbol", "date", "float_shares"} <= set(fsd.columns):
            f_df = (
                fsd.select(
                    pl.col("symbol").cast(pl.String),
                    pl.col("date").cast(pl.Date),
                    pl.col("float_shares").cast(pl.Float64).alias("_float_shares_daily"),
                )
                .drop_nulls(["symbol", "date"])
                .filter(pl.col("_float_shares_daily") > 0)
                .unique(subset=["symbol", "date"], keep="last")
                .sort(["symbol", "date"])
            )
            joined = joined.join_asof(
                f_df,
                left_on="date",
                right_on="date",
                by="symbol",
                strategy="backward",
                check_sortedness=False,
            )
        else:
            joined = joined.with_columns(pl.lit(None, dtype=pl.Float64).alias("_float_shares_daily"))
    else:
        joined = joined.with_columns(pl.lit(None, dtype=pl.Float64).alias("_float_shares_daily"))
    joined = joined.with_columns(
        pl.coalesce(
            pl.when(pl.col("_float_shares_daily") > 0).then(pl.col("_float_shares_daily")),
            pl.when(pl.col("_float_shares_cninfo") > 0).then(pl.col("_float_shares_cninfo")),
        ).alias("_float_shares_asof")
    )
    return joined, True


def _reference_value_expr(kind: str) -> pl.Expr:
    close = pl.col("close")
    valid_close = pl.when(close > 0).then(close)
    total = pl.col("_total_shares_asof")
    flt = pl.col("_float_shares_asof")
    cap_total = (
        pl.when((valid_close.is_not_null()) & (total > 0))
        .then(close * total)
        .otherwise(None)
    )
    cap_float = (
        pl.when((valid_close.is_not_null()) & (flt > 0))
        .then(close * flt)
        .otherwise(None)
    )
    if kind == "market_cap":
        return cap_total
    if kind == "log_market_cap":
        return pl.when(cap_total.is_not_null() & (cap_total > 0)).then(cap_total.log()).otherwise(None)
    if kind == "float_market_cap":
        return cap_float
    if kind == "log_float_market_cap":
        return pl.when(cap_float.is_not_null() & (cap_float > 0)).then(cap_float.log()).otherwise(None)
    ratio = pl.when(
        valid_close.is_not_null()
        & (total > 0)
        & (flt > 0)
        & (flt.is_not_null())
        & (total.is_not_null())
    ).then(flt / total).otherwise(None)
    if kind == "float_ratio":
        return ratio
    if kind == "restricted_ratio":
        return pl.when(ratio.is_not_null()).then(1.0 - ratio).otherwise(None)
    raise BacktestError(f"unsupported reference factor kind {kind!r}")


def _compute_calendar_kind(
    bars: pl.DataFrame,
    *,
    kind: str,
    w: int,
    min_obs: int,
    calendar: list | None,
    cfg: FactorWindowConfig,
) -> pl.DataFrame:
    """Calendar-presence factors (suspension days / days since resume / missing ratio)."""
    cal_dates = sorted(d for d in (calendar or []) if d is not None)
    if not cal_dates:
        return _empty_panel()
    base = _prepare_frame(bars, window_mode="trading_days")
    if base.height == 0:
        return _empty_panel()
    frame = _dense_grid(base, cal_dates).sort(["symbol", "date"])
    frame = frame.with_columns(
        (~pl.col("_valid_bar")).cast(pl.Int8).alias("_missing"),
        pl.int_range(pl.len()).over("symbol").cast(pl.Int32).alias("_row"),
    )
    if kind == "suspension_days":
        val = pl.col("_missing").cast(pl.Float64).rolling_sum(window_size=w, min_samples=min_obs).over("symbol")
    elif kind == "recent_missing_ratio":
        val = pl.col("_missing").cast(pl.Float64).rolling_mean(window_size=w, min_samples=min_obs).over("symbol")
    elif kind == "days_since_resume":
        last_miss = (
            pl.when(pl.col("_missing") == 1)
            .then(pl.col("_row"))
            .otherwise(None)
            .forward_fill()
            .over("symbol")
        )
        frame = frame.with_columns(last_miss.alias("_last_miss"))
        raw_days = pl.col("_row") - pl.col("_last_miss") - 1
        val = (
            pl.when(pl.col("_row") < (min_obs - 1))
            .then(None)
            .when(pl.col("_missing") == 1)
            .then(None)
            .when(pl.col("_last_miss").is_null() | (raw_days >= w))
            .then(pl.lit(float(w)))
            .otherwise(raw_days.cast(pl.Float64))
        )
    else:  # pragma: no cover - guarded by caller
        return _empty_panel()
    # rolling_sum/mean at row r covers rows [r-w+1, r] (inclusive of the signal
    # row), so the window start date is shift(w-1), not shift(w).
    lag = max(int(w) - 1, 0)
    src_date = pl.col("date").shift(lag).over("symbol")
    span = (pl.col("date") - src_date).dt.total_days().cast(pl.Int32)
    frame = frame.with_columns(
        val.alias("_value"),
        src_date.alias("window_start_date"),
        span.alias("window_span_days"),
    )
    out = (
        frame.filter(
            pl.col("_valid_bar")
            & pl.col("_value").is_finite()
            & pl.col("_value").is_not_null()
        )
    )
    if cfg.max_calendar_span is not None:
        out = out.filter(
            pl.col("window_span_days").is_null()
            | (pl.col("window_span_days") <= int(cfg.max_calendar_span))
        )
    default_span = default_max_calendar_span(max(lag, 1))
    out = out.with_columns(
        pl.lit(cfg.window_mode, dtype=pl.String).alias("window_mode"),
        pl.when(pl.col("window_span_days").is_null())
        .then(pl.lit(False))
        .otherwise(pl.col("window_span_days") > default_span)
        .alias("stale_flag"),
        pl.col("_value").cast(pl.Float64).alias("factor_value"),
    )
    return out.select(
        "symbol", "date", "factor_value", "window_mode", "window_start_date",
        "window_span_days", "stale_flag",
    ).sort("symbol", "date")


def _compute_listing_age(
    bars: pl.DataFrame,
    *,
    reference: dict | None,
    calendar: list | None,
    cfg: FactorWindowConfig,
) -> pl.DataFrame:
    import bisect

    list_df = (reference or {}).get("list_dates")
    cal_dates = sorted(
        d for d in (((reference or {}).get("calendar")) or calendar or []) if d is not None
    )
    if list_df is None or not isinstance(list_df, pl.DataFrame) or list_df.height == 0:
        return _empty_panel()
    if not cal_dates or "list_date" not in list_df.columns:
        return _empty_panel()
    list_map: dict[str, dt.date] = {}
    for rec in list_df.select(
        pl.col("symbol").cast(pl.String), pl.col("list_date").cast(pl.Date)
    ).to_dicts():
        if rec["symbol"] and isinstance(rec["list_date"], dt.date):
            list_map[str(rec["symbol"])] = rec["list_date"]
    if not list_map:
        return _empty_panel()
    frame = _prepare_frame(bars, window_mode=cfg.window_mode)
    if frame.height == 0:
        return _empty_panel()
    if cfg.window_mode == "trading_days":
        frame = _dense_grid(frame, cal_dates)
    cal_pos = {d: i for i, d in enumerate(cal_dates)}
    rows = []
    for rec in frame.select("symbol", "date", "_valid_bar").to_dicts():
        if not rec["_valid_bar"]:
            continue
        sym = str(rec["symbol"])
        ld = list_map.get(sym)
        d = rec["date"]
        if ld is None or not isinstance(d, dt.date) or ld > d:
            continue
        di = cal_pos.get(d)
        if di is None:
            continue
        li = bisect.bisect_left(cal_dates, ld)
        if li >= len(cal_dates) or cal_dates[li] > d:
            continue
        age = float(di - li)
        if age < 0:
            continue
        rows.append(
            {
                "symbol": sym,
                "date": d,
                "factor_value": age,
                "window_mode": cfg.window_mode,
                "window_start_date": d,
                "window_span_days": 0,
                "stale_flag": False,
            }
        )
    if not rows:
        return _empty_panel()
    out = pl.DataFrame(rows, schema=PANEL_SCHEMA).sort("symbol", "date")
    if cfg.max_calendar_span is not None and int(cfg.max_calendar_span) < 0:
        return _empty_panel()
    return out


def _max_drawdown_column(frame: pl.DataFrame, w: int, min_obs: int) -> pl.Series:
    """Exact trailing-window max drawdown (numpy sliding window per symbol)."""
    n_rows = frame.height
    out = np.full(n_rows, np.nan, dtype=np.float64)
    if n_rows == 0:
        return pl.Series("_value", out)
    prices = frame["adj_close"].to_numpy().astype(np.float64)
    valid = frame["_valid_bar"].to_numpy()
    # group boundaries (frame sorted by symbol,date)
    symbols = frame["symbol"].to_numpy()
    change = np.concatenate([[0], np.flatnonzero(symbols[1:] != symbols[:-1]) + 1, [n_rows]])
    for gi in range(len(change) - 1):
        lo, hi = int(change[gi]), int(change[gi + 1])
        n = hi - lo
        if n < w:
            continue
        p = prices[lo:hi].copy()
        ok = valid[lo:hi]
        p = np.where(ok, p, np.nan)
        # forward-fill within the symbol only when dense carry-like gaps exist;
        # a window with any missing bar is treated as incomplete unless min_obs < w
        win = np.lib.stride_tricks.sliding_window_view(p, w)  # shape (n-w+1, w)
        counts = np.isfinite(win).sum(axis=1)
        good = counts >= min_obs
        if not good.any():
            continue
        # for complete windows vectorize; incomplete (min_obs < w) rows handled sparsely
        complete = counts == w
        if complete.any():
            wc = win[complete]
            peak = np.maximum.accumulate(wc, axis=1)
            dd = 1.0 - wc / peak
            out[lo + w - 1 : hi][complete] = np.nanmax(dd, axis=1)
        partial = good & ~complete
        if partial.any():
            rows = np.flatnonzero(partial)
            for r in rows:
                vals = p[r : r + w]
                vals = vals[np.isfinite(vals)]
                if vals.size >= 2:
                    peak = np.maximum.accumulate(vals)
                    out[lo + w - 1 + r] = float(np.max(1.0 - vals / peak))
                elif vals.size == 1:
                    out[lo + w - 1 + r] = 0.0
    return pl.Series("_value", out)


def compute_factor_panel_ex(
    bars: pl.DataFrame,
    definition: FactorDefinition,
    *,
    window_config: FactorWindowConfig | None = None,
    calendar: list | None = None,
    parameters: dict | None = None,
    reference: dict | None = None,
) -> pl.DataFrame:
    """Compute a factor with explicit window mode and diagnostics.

    Returns ``symbol, date, factor_value, window_mode, window_start_date,
    window_span_days, stale_flag``.  Missing/non-finite factor values are
    removed.  In ``trading_days`` mode only dates with a bar at ``t`` produce a
    factor value.
    """
    cfg = window_config or FactorWindowConfig()
    try:
        defn = resolve_definition(
            definition,
            parameters=parameters,
            window=cfg.window,
            min_observations=cfg.min_observations,
        )
    except Exception as exc:  # FactorError -> BacktestError for caller compat
        raise BacktestError(str(exc)) from exc
    if bars is None or bars.height == 0:
        return pl.DataFrame(schema=PANEL_SCHEMA)
    kind = defn.implementation_kind
    w = int(defn.window)
    min_obs = int(defn.min_observations)
    if kind == "unavailable" or defn.data_availability == "unavailable":
        # Missing required historical input: never fabricate values.
        return _empty_panel()
    if kind in ("rolling_std_returns", "volume_volatility") and w < 2:
        raise BacktestError(f"{defn.factor_id} requires window >= 2")
    if kind in _CALENDAR_KINDS:
        return _compute_calendar_kind(
            bars, kind=kind, w=w, min_obs=min_obs, calendar=calendar, cfg=cfg
        )
    if kind == "listing_age":
        return _compute_listing_age(bars, reference=reference, calendar=calendar, cfg=cfg)

    frame = _prepare_frame(bars, window_mode=cfg.window_mode)
    if frame.height == 0:
        return pl.DataFrame(schema=PANEL_SCHEMA)
    dense = cfg.window_mode == "trading_days"
    if dense:
        frame = _dense_grid(frame, calendar or [])
    frame = _add_aux(frame)
    reference_joined = False
    if kind in _REFERENCE_KINDS:
        frame, reference_joined = _join_share_reference(frame, reference)
        if not reference_joined:
            return _empty_panel()

    lag = lag_rows_for(defn)
    carry_active = (
        dense
        and cfg.missing_policy == "carry"
        and kind in _CARRY_LAG_KINDS
        and lag >= 1
    )
    carry_lag_expr: pl.Expr | None = None
    stale_rows_expr: pl.Expr | None = None
    actual_src_date_expr: pl.Expr | None = None
    if carry_active:
        bar_ok = pl.col("_valid_bar")
        last_row = (
            pl.when(bar_ok)
            .then(pl.col("_row"))
            .otherwise(None)
            .forward_fill()
            .over("symbol")
        )
        last_price = (
            pl.when(bar_ok)
            .then(pl.col("adj_close"))
            .otherwise(None)
            .forward_fill()
            .over("symbol")
        )
        last_date = (
            pl.when(bar_ok)
            .then(pl.col("date"))
            .otherwise(None)
            .forward_fill()
            .over("symbol")
        )
        frame = frame.with_columns(
            last_row.alias("_last_row"),
            last_price.alias("_last_price"),
            last_date.alias("_last_date"),
        )
        src_row = pl.col("_last_row").shift(lag).over("symbol")
        stale_rows_expr = (pl.col("_row") - lag - src_row).cast(pl.Int32)
        actual_src_date_expr = pl.col("_last_date").shift(lag).over("symbol")
        valid_carry = (
            src_row.is_not_null()
            & (stale_rows_expr >= 0)
            & (stale_rows_expr <= int(cfg.max_staleness))
        )
        carry_lag_expr = (
            pl.when(valid_carry)
            .then(pl.col("_last_price").shift(lag).over("symbol"))
            .otherwise(None)
        )

    value_expr = _value_expression(defn, carry_lag=carry_lag_expr)
    if kind == "max_drawdown":
        vals = _max_drawdown_column(frame, w, min_obs)
        frame = frame.with_columns(vals.alias("_value"))
    elif kind in ("float_ratio", "restricted_ratio"):
        frame = frame.with_columns(_reference_value_expr(kind).alias("_value"))
    elif kind == "share_change_60d":
        fs = pl.col("_float_shares_daily")
        prev = fs.shift(int(w)).over("symbol")
        frame = frame.with_columns(
            pl.when(fs.is_not_null() & (fs > 0) & prev.is_not_null() & (prev > 0))
            .then(fs / prev - 1.0)
            .otherwise(None)
            .alias("_value")
        )
    elif kind in _REFERENCE_KINDS:
        frame = frame.with_columns(_reference_value_expr(kind).alias("_value"))
    elif kind == "price_percentile":
        raw_val = pl.when(pl.col("close") > 0).then(pl.col("close")).otherwise(None)
        frame = frame.with_columns(raw_val.alias("_raw_value"))
        n_valid = pl.col("_raw_value").is_not_null().cast(pl.Float64).sum().over("date")
        frame = frame.with_columns(
            pl.when((n_valid > 0) & pl.col("_raw_value").is_not_null())
            .then(pl.col("_raw_value").rank("average").over("date") / n_valid)
            .otherwise(None)
            .alias("_value")
        )
    elif value_expr is not None:
        if carry_active and kind in ("reversal", "momentum"):
            # recompute using the carried lag price (masked when carry invalid)
            prev = carry_lag_expr
            mom = (
                pl.when(prev.is_not_null() & (prev > 0))
                .then(pl.col("adj_close") / prev - 1.0)
                .otherwise(None)
            )
            value_expr = -mom if kind == "reversal" else mom
        frame = frame.with_columns(value_expr.alias("_value"))
    else:
        raise BacktestError(f"unsupported factor implementation kind {kind!r}")

    # window start date / span / stale flag
    if actual_src_date_expr is not None:
        src_date_expr = actual_src_date_expr
    elif lag > 0:
        src_date_expr = pl.col("date").shift(lag).over("symbol")
    else:
        src_date_expr = pl.col("date")
    span_expr = (pl.col("date") - src_date_expr).dt.total_days().cast(pl.Int32)
    default_span = default_max_calendar_span(max(lag, w if lag == 0 and w > 1 else 1))
    stale_flag_expr = (
        pl.when(span_expr.is_null())
        .then(pl.lit(False))
        .otherwise(span_expr > default_span)
    )
    if stale_rows_expr is not None:
        stale_flag_expr = stale_flag_expr | (stale_rows_expr.fill_null(0) > 0)
        src_date_expr = pl.col("_last_date").shift(lag).over("symbol")
        span_expr = (pl.col("date") - src_date_expr).dt.total_days().cast(pl.Int32)
    frame = frame.with_columns(
        src_date_expr.alias("window_start_date"),
        span_expr.alias("window_span_days"),
        stale_flag_expr.alias("stale_flag"),
    )
    # finite check
    frame = frame.with_columns(
        pl.when(pl.col("_value").is_finite())
        .then(pl.col("_value"))
        .otherwise(None)
        .alias("factor_value")
    )
    if dense:
        # only emit on dates that actually have a bar
        frame = frame.filter(pl.col("_valid_bar"))
    if cfg.max_calendar_span is not None:
        frame = frame.filter(
            pl.col("window_span_days").is_null()
            | (pl.col("window_span_days") <= int(cfg.max_calendar_span))
        )
    if carry_active:
        # carry values beyond max_staleness are already null through carry_lag_expr
        pass
    out = frame.select(
        pl.col("symbol"),
        pl.col("date"),
        pl.col("factor_value"),
        pl.lit(cfg.window_mode, dtype=pl.String).alias("window_mode"),
        pl.col("window_start_date"),
        pl.col("window_span_days"),
        pl.col("stale_flag"),
    ).filter(pl.col("factor_value").is_not_null())
    return out.sort("symbol", "date")
