"""Multi-asset daily portfolio backtest engine (Phase 2).

Responsibilities kept deliberately separated:

* ``quantlab.universe`` — trading calendar, point-in-time eligibility, filters,
  tri-state status coverage.
* ``quantlab.factors`` — backward-looking factor panel.
* ``quantlab.strategies`` — selection specification (factor/direction/top-K).
* ``quantlab.execution`` — cost model (historical fees), slippage, lot sizing,
  order states, rejection reasons, limit-price rules.
* ``quantlab.accounting`` — corporate actions, weighted-average cost basis,
  realized/unrealized P&L, dividend receivables, account identity.
* ``quantlab.analytics`` — performance, risk, benchmark-relative metrics.

Core timing / pricing rules (unchanged from Phase 1):

* Signals/factors use data <= close of day *t*; target weights execute at the
  **open of the next trading day** *t+1*. The last day's signal is never filled.
* Raw unadjusted prices are used for execution, cash and valuation. Adjusted
  closes (raw close x total-return factor) are used only for signals/factors;
  corporate actions are applied separately (cash dividends + bonus/transfer
  shares) so returns are never double counted.
* Missing/excluded bars, zero-volume bars and delisted names block trading that
  day; valuation carries the last valid close (delisted holdings are frozen and
  optionally haircut per policy).
* Orders are attempted sells-first then buys, in deterministic symbol/weight
  order; cash never negative, long-only, no leverage, T+1 tracked explicitly.
"""

from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import math
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from quantlab.accounting.account import (
    bonus_shares_after,
    check_account_identity,
    cost_basis_after_buy,
    dividend_amounts,
    realized_pnl_on_sell,
)
from quantlab.analytics.performance import (
    compare_returns,
    comparison_metrics,
    compute_period_metrics,
    compute_portfolio_metrics,
    compute_yearly_returns,
)
from quantlab.errors import BacktestError
from quantlab.execution.costs import Broker, CostModel
from quantlab.execution.models import Order, OrderStatus, RejectionReason
from quantlab.execution.rules import (
    LotRule,
    board_of,
    ex_rights_reference_price,
    lot_rule_for,
    theoretical_limit_reason,
)
from quantlab.factors.compute import compute_factor_panel
from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.corporate_actions import resolve_corporate_actions
from quantlab.portfolio.data import prepare_bars
from quantlab.portfolio.selection import (
    align_values,
    assign_buckets,
    matched_random_pick,
    matched_random_pick_nearest,
    risk_filter_active,
    risk_filter_exclusions,
    seeded_permutation,
)
from quantlab.strategies.registry import strategy_spec
from quantlab.universe.calendar import TradingCalendar
from quantlab.universe.universe import build_reference_universe

DAILY_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "nav": pl.Float64,
    "total_assets": pl.Float64,
    "drawdown": pl.Float64,
    "cash": pl.Float64,
    "frozen_cash": pl.Float64,
    "dividends_receivable": pl.Float64,
    "position_value": pl.Float64,
    "position_weight": pl.Float64,
    "cash_weight": pl.Float64,
    "n_positions": pl.Int64,
    "dividend_cash": pl.Float64,
    "traded_notional": pl.Float64,
    "trade_count": pl.Int64,
    "order_count": pl.Int64,
    "rejected_order_count": pl.Int64,
    "commission": pl.Float64,
    "stamp_duty": pl.Float64,
    "transfer_fee": pl.Float64,
    "slippage_cost": pl.Float64,
    "realized_pnl": pl.Float64,
    "realized_pnl_daily": pl.Float64,
    "unrealized_pnl": pl.Float64,
    "cost_basis": pl.Float64,
    "benchmark_ew_nav": pl.Float64,
    "benchmark_ew_drawdown": pl.Float64,
    "benchmark_ew_cash": pl.Float64,
    "benchmark_ew_dividends_receivable": pl.Float64,
    "benchmark_ew_position_value": pl.Float64,
    "benchmark_ew_position_weight": pl.Float64,
    "benchmark_ew_dividend_cash": pl.Float64,
    "benchmark_index_nav": pl.Float64,
    "benchmark_index_drawdown": pl.Float64,
}

TRADE_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "signal_date": pl.Date,
    "symbol": pl.String,
    "side": pl.String,
    "shares": pl.Int64,
    "open_price": pl.Float64,
    "exec_price": pl.Float64,
    "notional": pl.Float64,
    "commission": pl.Float64,
    "stamp_duty": pl.Float64,
    "transfer_fee": pl.Float64,
    "slippage_cost": pl.Float64,
    "cash_after": pl.Float64,
    "shares_after": pl.Int64,
    "realized_pnl": pl.Float64,
    "cost_basis_after": pl.Float64,
    "reason": pl.String,
}

ORDER_SCHEMA: dict[str, pl.DataType] = {
    "order_id": pl.String,
    "date": pl.Date,
    "signal_date": pl.Date,
    "symbol": pl.String,
    "side": pl.String,
    "target_weight": pl.Float64,
    "signal_value": pl.Float64,
    "rank": pl.Int64,
    "factor": pl.String,
    "requested_shares": pl.Int64,
    "filled_shares": pl.Int64,
    "status": pl.String,
    "reason": pl.String,
    "open_price": pl.Float64,
    "exec_price": pl.Float64,
    "notional": pl.Float64,
    "commission": pl.Float64,
    "stamp_duty": pl.Float64,
    "transfer_fee": pl.Float64,
    "slippage_cost": pl.Float64,
    "cash_after": pl.Float64,
    "shares_after": pl.Int64,
}

SIGNAL_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "execution_date": pl.Date,
    "symbol": pl.String,
    "factor": pl.String,
    "factor_value": pl.Float64,
    "rank": pl.Int64,
    "selected": pl.Boolean,
    "target_weight": pl.Float64,
    "candidates": pl.Int64,
    "eligible": pl.Int64,
    "selected_count": pl.Int64,
}

POSITION_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "symbol": pl.String,
    "shares": pl.Int64,
    "sellable": pl.Int64,
    "close": pl.Float64,
    "mark_price": pl.Float64,
    "market_value": pl.Float64,
    "cost_basis": pl.Float64,
    "avg_cost": pl.Float64,
    "unrealized_pnl": pl.Float64,
    "weight": pl.Float64,
    "target_weight": pl.Float64,
    "delisted_frozen": pl.Boolean,
    "stale_days": pl.Int64,
}

CORPORATE_ACTION_SCHEMA: dict[str, pl.DataType] = {
    "date": pl.Date,
    "symbol": pl.String,
    "portfolio": pl.String,
    "event_type": pl.String,
    "shares_before": pl.Float64,
    "cash_dividend_per_share": pl.Float64,
    "bonus_shares_per_share": pl.Float64,
    "transfer_shares_per_share": pl.Float64,
    "gross_cash": pl.Float64,
    "tax": pl.Float64,
    "net_cash": pl.Float64,
    "cash_credited": pl.Float64,
    "receivable_added": pl.Float64,
    "receivable_released": pl.Float64,
    "shares_added": pl.Float64,
    "shares_after": pl.Float64,
    "record_date": pl.Date,
    "pay_date": pl.Date,
    "pay_date_assumed": pl.Boolean,
    "source": pl.String,
    "derived": pl.Boolean,
}


@dataclass
class PortfolioBacktestResult:
    daily: pl.DataFrame
    trades: pl.DataFrame
    orders: pl.DataFrame
    rejected_orders: pl.DataFrame
    signals: pl.DataFrame
    positions: pl.DataFrame
    corporate_actions: pl.DataFrame
    metrics: dict[str, Any]
    benchmark_metrics: dict[str, Any]
    comparison: dict[str, Any]
    yearly_returns: dict[str, Any]
    monthly_returns: dict[str, Any]
    sample_metrics: dict[str, Any]
    info: dict[str, Any]
    notes: list[str] = field(default_factory=list)


@dataclass
class _RebalancePlan:
    row: int
    date: dt.date
    signal_date: dt.date
    target_cols: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.int64))
    target_weights: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.float64))
    selection_info: dict[int, tuple[float, float | None, int]] = field(default_factory=dict)
    bench_candidates: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.int64))
    selection_stats: dict[str, int] = field(default_factory=dict)
    skipped: bool = False
    skip_reason: str | None = None
    hold_only: bool = False
    risk_excluded: int = 0
    risk_reasons: dict[str, int] = field(default_factory=dict)
    ranked_cols: np.ndarray | None = None
    ranked_allowed: np.ndarray | None = None
    ranked_vals: np.ndarray | None = None


def _empty(schema: dict[str, pl.DataType]) -> pl.DataFrame:
    return pl.DataFrame(schema=schema)


def _window_dates(
    trade_dates: list[dt.date], config: PortfolioConfig
) -> tuple[list[dt.date], list[dt.date], TradingCalendar]:
    cal = TradingCalendar(tuple(trade_dates))
    window = cal.dates_in_range(config.start_date, config.end_date)
    if not window:
        raise BacktestError(
            f"no trading dates in window {config.start_date}..{config.end_date}; "
            "check the trading calendar sync"
        )
    return list(cal.dates), window, cal


def _prepare_index_benchmark(
    index_bars: pl.DataFrame | None,
    config: PortfolioConfig,
    window: list[dt.date],
    notes: list[str],
) -> tuple[list[float | None], list[float | None], dict[str, Any]]:
    initial = float(config.initial_capital)
    n = len(window)
    nav: list[float | None] = [None] * n
    dd: list[float | None] = [None] * n
    info: dict[str, Any] = {
        "benchmark_index": config.benchmark_index or None,
        "available": False,
        "entry_date": None,
        "missing_days": 0,
        "note": (
            "Broad index buy-and-hold price benchmark (price index only; no dividend component, "
            "gross of costs); enters at the first window open and carries the last close on "
            "missing days."
        ),
    }
    if not config.benchmark_index:
        info["note"] = "Index benchmark disabled (benchmark_index is empty)."
        return nav, dd, info
    if index_bars is None or index_bars.height == 0:
        notes.append(
            f"Benchmark index {config.benchmark_index} bars unavailable; index benchmark omitted."
        )
        info["note"] = "Index bars unavailable."
        return nav, dd, info
    frame = index_bars
    if "symbol" in frame.columns:
        frame = frame.filter(pl.col("symbol") == config.benchmark_index)
    required = {"date", "open", "close"}
    if not required <= set(frame.columns) or frame.height == 0:
        notes.append(
            f"Benchmark index {config.benchmark_index} bars insufficient; index benchmark omitted."
        )
        info["note"] = "Index bars missing required columns or empty."
        return nav, dd, info
    frame = (
        frame.select(
            pl.col("date").cast(pl.Date),
            pl.col("open").cast(pl.Float64),
            pl.col("close").cast(pl.Float64),
        )
        .drop_nulls("date")
        .unique(subset=["date"], keep="last")
        .sort("date")
    )
    window_set = set(window)
    lookup: dict[dt.date, tuple[float | None, float | None]] = {}
    for row in frame.to_dicts():
        if row["date"] in window_set:
            lookup[row["date"]] = (row["open"], row["close"])
    entry_open: float | None = None
    entry_date: dt.date | None = None
    last_close: float | None = None
    peak = initial
    missing_days = 0
    for i, d in enumerate(window):
        op, cl = lookup.get(d, (None, None))
        if op is not None and op > 0 and entry_open is None:
            entry_open = float(op)
            entry_date = d
        if cl is not None and cl > 0:
            last_close = float(cl)
        elif entry_open is not None:
            missing_days += 1
        if entry_open is None or last_close is None:
            nav[i] = None if entry_open is None else initial
            dd[i] = None if entry_open is None else 0.0
            continue
        value = initial * last_close / entry_open
        peak = max(peak, value)
        nav[i] = value
        dd[i] = value / peak - 1.0
    if entry_open is None:
        notes.append(
            f"Benchmark index {config.benchmark_index} has no usable bar in the window; "
            "index benchmark omitted."
        )
        info["note"] = "Index bars present but no usable bar inside the window."
        return [None] * n, [None] * n, info
    if entry_date != window[0]:
        notes.append(
            f"Benchmark index {config.benchmark_index} first usable bar is {entry_date} "
            f"(window starts {window[0]}); prior days hold starting cash."
        )
    if missing_days:
        notes.append(
            f"Benchmark index {config.benchmark_index} missing on {missing_days} window day(s); "
            "last close carried forward."
        )
    info.update({"available": True, "entry_date": str(entry_date), "missing_days": missing_days})
    return nav, dd, info


def _snapshot_lookup(
    snap: dict[str, np.ndarray] | None, cols: np.ndarray
) -> dict[str, np.ndarray]:
    """Align signal-date snapshot arrays (sorted by col) to ``cols``."""
    n = len(cols)
    if snap is None or len(snap.get("cols", [])) == 0:
        return {
            "has": np.zeros(n, dtype=bool),
            "close": np.full(n, np.nan),
            "tradable": np.zeros(n, dtype=bool),
            "volume": np.zeros(n, dtype=np.float64),
            "avg_amount_20": np.full(n, np.nan),
        }
    snap_cols = snap["cols"]
    pos = np.searchsorted(snap_cols, cols)
    pos_clipped = np.clip(pos, 0, len(snap_cols) - 1)
    found = (pos < len(snap_cols)) & (snap_cols[pos_clipped] == cols)
    idx = pos_clipped
    return {
        "has": found,
        "close": np.where(found, snap["close"][idx], np.nan),
        "tradable": np.where(found, snap["tradable"][idx], False),
        "volume": np.where(found, snap["volume"][idx], 0.0),
        "avg_amount_20": np.where(found, snap["avg_amount_20"][idx], np.nan),
    }


def _filter_candidates(
    cols: np.ndarray,
    snap: dict[str, np.ndarray],
    *,
    list_ord: np.ndarray,
    delist_ord: np.ndarray,
    list_pos: np.ndarray,
    sig_ord: int,
    sig_list_pos: int,
    exec_ord: int,
    market_ok: np.ndarray,
    board_ok: np.ndarray,
    custom_ok: np.ndarray,
    st_true_mask: np.ndarray,
    st_unknown_mask: np.ndarray,
    config: PortfolioConfig,
) -> tuple[np.ndarray, Counter]:
    """Apply point-in-time universe filters; return (keep_mask, reason_counts)."""
    n = len(cols)
    reasons: Counter = Counter()
    if n == 0:
        return np.zeros(0, dtype=bool), reasons
    ok = np.ones(n, dtype=bool)
    has = snap["has"]
    close = snap["close"]
    tradable = snap["tradable"]
    avg_amt = snap["avg_amount_20"]

    def _fail(mask: np.ndarray, label: str) -> None:
        nonlocal ok
        m = mask & ok
        if m.any():
            reasons[label] += int(m.sum())
            ok &= ~mask

    _fail(~has, "missing_bar")
    _fail((list_ord[cols] > sig_ord) | (list_ord[cols] >= 10**9), "not_listed_or_unknown_list_date")
    _fail(exec_ord >= delist_ord[cols], "delisted_or_delisting")
    _fail(~market_ok[cols], "market_excluded")
    _fail(~board_ok[cols], "board_excluded")
    _fail(~custom_ok[cols], "custom_symbol_excluded")
    if config.min_listing_days > 0 or getattr(config, "max_listing_days", 0) > 0:
        listing_days = sig_list_pos - list_pos[cols]
    if config.min_listing_days > 0:
        _fail(listing_days < config.min_listing_days, "listing_days_below_min")
    if getattr(config, "max_listing_days", 0) > 0:
        _fail(listing_days > config.max_listing_days, "listing_days_above_max")
    if config.exclude_suspended or config.exclude_zero_volume:
        _fail(~tradable, "suspended_or_zero_volume")
    if config.min_price > 0:
        _fail(~np.isfinite(close) | (close < config.min_price), "below_min_price")
    if config.min_avg_amount_20 > 0:
        _fail(
            ~np.isfinite(avg_amt) | (avg_amt < config.min_avg_amount_20),
            "below_min_avg_amount_20",
        )
    if config.exclude_st:
        _fail(st_true_mask[cols], "st")
        if config.universe_mode == "strict":
            _fail(st_unknown_mask[cols], "st_unknown_strict")
    if getattr(config, "filter_exclude_st_unknown", False):
        _fail(st_unknown_mask[cols], "st_unknown_filter")
    return ok, reasons



def _prev_rolling_amount_mean(mat: np.ndarray, window: int) -> np.ndarray:
    """Trailing 20-day average traded amount over rows [r-window, r-1].

    Missing bars (suspension / no quote) count as zero turnover so the average
    stays defined for a stock that was suspended on some of the prior days and
    simply yields a lower, more conservative ADV.  NaN only when the window has
    no valid observation at all (no known liquidity -> order cannot be sized).
    """
    n_rows, n_cols = mat.shape
    out = np.full((n_rows, n_cols), np.nan, dtype=np.float64)
    if n_rows <= window:
        return out
    valid = np.isfinite(mat)
    vals = np.where(valid, mat, 0.0)
    csum = np.vstack([np.zeros((1, n_cols)), np.cumsum(vals, axis=0)])
    ccnt = np.vstack([np.zeros((1, n_cols), dtype=np.int64), np.cumsum(valid.astype(np.int64), axis=0)])
    rows = np.arange(n_rows)
    lo = np.maximum(rows - window, 0)
    s = csum[rows] - csum[lo]
    c = ccnt[rows] - ccnt[lo]
    ok = (rows[:, None] >= window) & (c > 0)
    out[ok] = s[ok] / float(window)
    return out


def _prev_rolling_std(mat: np.ndarray, window: int, min_obs: int | None = None) -> np.ndarray:
    """Std (ddof=1) of rows [r-window, r-1] per column.

    When ``min_obs`` is None the full window must be valid (Phase 2/3
    behaviour).  With ``min_obs`` set, the std is computed over the available
    observations in the window provided at least ``min_obs`` (>1) exist; this
    keeps volatility defined for stocks that were suspended on some days.
    """
    n_rows, n_cols = mat.shape
    out = np.full((n_rows, n_cols), np.nan, dtype=np.float64)
    if n_rows <= window:
        return out
    valid = np.isfinite(mat)
    vals = np.where(valid, mat, 0.0)
    csum = np.vstack([np.zeros((1, n_cols)), np.cumsum(vals, axis=0)])
    csum2 = np.vstack([np.zeros((1, n_cols)), np.cumsum(vals * vals, axis=0)])
    ccnt = np.vstack([np.zeros((1, n_cols), dtype=np.int64), np.cumsum(valid.astype(np.int64), axis=0)])
    rows = np.arange(n_rows)
    lo = np.maximum(rows - window, 0)
    s = csum[rows] - csum[lo]
    s2 = csum2[rows] - csum2[lo]
    c = ccnt[rows] - ccnt[lo]
    c_ok = c == window if min_obs is None else (c >= int(min_obs)) & (c > 1)
    ok = (rows[:, None] >= window) & c_ok & (window > 1)
    if not ok.any():
        return out
    n = c.astype(np.float64)
    mean = s / np.maximum(n, 1.0)
    var = (s2 - n * mean * mean) / np.maximum(n - 1.0, 1.0)
    out[ok] = np.sqrt(np.maximum(var[ok], 0.0))
    return out


def _reference_signature(reference: dict[str, Any] | None) -> str:
    """Cheap deterministic signature of the factor reference bundle.

    Factor-panel caches are shared across runs in a batch context; a run that
    computed a reference-dependent factor without reference data must not
    poison a later run that has the reference (or vice versa).
    """
    if not reference:
        return "none"
    parts: list[str] = []
    for key in sorted(reference.keys()):
        val = reference[key]
        if isinstance(val, pl.DataFrame):
            parts.append(f"{key}:df:{val.height}:{val.width}:{tuple(val.columns)}")
        else:
            try:
                seq = list(val)
                parts.append(
                    f"{key}:seq:{len(seq)}:{seq[0] if seq else None}:{seq[-1] if seq else None}"
                )
            except TypeError:
                parts.append(f"{key}:{type(val).__name__}")
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:12]


def _check_order(
    col: int,
    side: str,
    *,
    row: int,
    exec_ord: int,
    d: dt.date,
    open_price: float,
    valid_bar: bool,
    tradable: bool,
    delist_ord_col: int,
    limit_model: str,
    universe_mode: str,
    covered_rows: set[int],
    limit_up_by_row: dict[int, set[int]],
    limit_down_by_row: dict[int, set[int]],
    ref_price: float,
    symbol: str,
    board: str,
    st_known_true: bool,
    st_unknown: bool,
    listing_days_exec: int,
    limit_counters: dict[str, int],
    conservative_open: bool = False,
) -> str | None:
    """Return a rejection reason for an order attempt, or None if executable."""
    if delist_ord_col <= exec_ord and not valid_bar:
        return RejectionReason.DELISTED
    if not valid_bar:
        return RejectionReason.MISSING_BAR
    if not np.isfinite(open_price) or open_price <= 0:
        return RejectionReason.INVALID_PRICE
    if not tradable:
        return RejectionReason.SUSPENDED
    if conservative_open and limit_model != "theoretical":
        # Conservative open model: always reject opening at the theoretical limit
        # (buy at limit-up / sell at limit-down) even when the recorded pool is off.
        limit_counters["checked"] += 1
        reason_c = theoretical_limit_reason(
            date=d,
            symbol=symbol,
            board=board,
            is_st_known_true=st_known_true,
            listing_days=listing_days_exec,
            reference_price=ref_price,
            open_price=float(open_price),
            side=side,
        )
        if reason_c:
            return RejectionReason(reason_c)
    if limit_model == "off":
        return None
    if limit_model == "recorded":
        if row in covered_rows:
            if not conservative_open:
                limit_counters["checked"] += 1
            if side == "BUY" and col in limit_up_by_row.get(row, ()):
                return RejectionReason.LIMIT_UP
            if side == "SELL" and col in limit_down_by_row.get(row, ()):
                return RejectionReason.LIMIT_DOWN
            return None
        limit_counters["unknown"] += 1
        if universe_mode == "strict":
            return RejectionReason.LIMIT_STATUS_UNKNOWN
        return None
    # theoretical price-limit model
    limit_counters["checked"] += 1
    if st_unknown:
        limit_counters["theoretical_st_unknown_orders"] += 1
    reason = theoretical_limit_reason(
        date=d,
        symbol=symbol,
        board=board,
        is_st_known_true=st_known_true,
        listing_days=listing_days_exec,
        reference_price=ref_price,
        open_price=float(open_price),
        side=side,
    )
    if reason:
        return RejectionReason(reason)
    return None


def run_portfolio_backtest(
    bars: pl.DataFrame,
    trade_dates: list[dt.date],
    config: PortfolioConfig,
    *,
    stock_list: pl.DataFrame | None = None,
    delistings: pl.DataFrame | None = None,
    universe: pl.DataFrame | None = None,
    adj_factors: pl.DataFrame | None = None,
    stock_dividends: pl.DataFrame | None = None,
    st_status: pl.DataFrame | None = None,
    limit_status: pl.DataFrame | None = None,
    limit_covered_dates: list[dt.date] | set[dt.date] | None = None,
    index_bars: pl.DataFrame | None = None,
    all_trade_dates: list[dt.date] | None = None,
    factor_window_mode: str = "valid_observations",
    factor_max_calendar_span: int | None = None,
    prepared: pl.DataFrame | None = None,
    prepared_stats: dict[str, Any] | None = None,
    prepared_notes: list[str] | None = None,
    factor_cache: dict[Any, pl.DataFrame] | None = None,
    factor_date_cache: dict[Any, dict[dt.date, tuple[np.ndarray, np.ndarray]]] | None = None,
    snapshot_cache: dict[Any, dict[dt.date, dict[str, np.ndarray]]] | None = None,
    dense_cache: dict[Any, dict[str, np.ndarray]] | None = None,
    presence_cache: dict[Any, tuple[np.ndarray, dict[dt.date, int]]] | None = None,
    factor_reference: dict[str, Any] | None = None,
    trading_status_history: pl.DataFrame | None = None,
    factor_panel_override: pl.DataFrame | None = None,
    target_weight_panel: pl.DataFrame | None = None,
) -> PortfolioBacktestResult:
    t_start = time.perf_counter()
    timings: dict[str, float] = {}
    notes: list[str] = []
    spec = strategy_spec(config.strategy)
    cal_dates, window, calendar = _window_dates(trade_dates, config)
    if factor_reference is not None and "calendar" not in factor_reference:
        factor_reference = {
            **factor_reference,
            "calendar": sorted({d for d in (all_trade_dates or cal_dates) if d is not None}),
        }
    listing_calendar = sorted({d for d in (all_trade_dates or cal_dates) if d is not None})
    window_set = set(window)
    window_date_to_row = {d: i for i, d in enumerate(window)}
    n_days = len(window)

    if universe is None:
        universe = build_reference_universe(stock_list, delistings)
    if universe is None or universe.height == 0:
        raise BacktestError(
            "universe is empty: stock_list/delistings are required for a portfolio backtest"
        )
    if "name" not in universe.columns:
        universe = universe.with_columns(pl.lit(None, dtype=pl.String).alias("name"))
    if config.universe_symbols:
        universe = universe.filter(pl.col("symbol").is_in(list(config.universe_symbols)))
        if universe.height == 0:
            raise BacktestError("config.universe_symbols do not match any reference symbol")
    universe = universe.select(
        pl.col("symbol").cast(pl.String),
        pl.col("name").cast(pl.String) if "name" in universe.columns else pl.lit(None, dtype=pl.String).alias("name"),
        pl.col("list_date").cast(pl.Date),
        pl.col("delist_date").cast(pl.Date),
        (
            pl.col("exchange").cast(pl.String).fill_null("unknown")
            if "exchange" in universe.columns
            else pl.lit("unknown", dtype=pl.String).alias("exchange")
        ),
        (
            pl.col("board").cast(pl.String)
            if "board" in universe.columns
            else pl.lit(None, dtype=pl.String).alias("board")
        ),
        (
            pl.col("is_delisted").cast(pl.Boolean).fill_null(False)
            if "is_delisted" in universe.columns
            else pl.lit(False, dtype=pl.Boolean).alias("is_delisted")
        ),
    ).unique(subset=["symbol"], keep="first")

    t0 = time.perf_counter()
    if prepared is not None:
        prep_stats = dict(prepared_stats or {})
        if prepared_notes:
            notes.extend(prepared_notes)
    else:
        prepared, prep_stats = prepare_bars(
            bars,
            trade_dates=cal_dates,
            universe=universe,
            adj_factors=adj_factors,
            stock_dividends=stock_dividends,
            notes=notes,
        )
    timings["prepare_bars"] = round(time.perf_counter() - t0, 4)
    if prepared.height == 0:
        raise BacktestError(
            "no usable stock bars in the requested window/warm-up; check stock_bars sync and range"
        )
    symbols = sorted(prepared["symbol"].unique().to_list())
    n_syms = len(symbols)
    # Shared in-memory batch caches are reused across runs that can have
    # different custom universes (e.g. Exp 4 leave-out reruns); every cache key
    # must therefore pin the exact symbol list (and order) it was built for.
    universe_sig = hashlib.sha1("|".join(symbols).encode("utf-8")).hexdigest()[:16]
    sym_to_idx = {s: i for i, s in enumerate(symbols)}
    sym_map = pl.DataFrame({"symbol": symbols, "col": np.arange(n_syms, dtype=np.int64)})

    # ---------------------------------------------------- universe metadata
    uni_meta = (
        pl.DataFrame({"symbol": symbols, "col": np.arange(n_syms, dtype=np.int64)})
        .join(universe, on="symbol", how="left")
        .sort("col")
    )
    list_dates = uni_meta["list_date"].to_list()
    delist_dates = uni_meta["delist_date"].to_list()
    BIG = 10**9
    list_ord = np.array(
        [d.toordinal() if isinstance(d, dt.date) else BIG for d in list_dates], dtype=np.int64
    )
    delist_ord = np.array(
        [d.toordinal() if isinstance(d, dt.date) else BIG for d in delist_dates], dtype=np.int64
    )
    list_pos = np.array(
        [
            bisect.bisect_left(listing_calendar, d) if isinstance(d, dt.date) else BIG
            for d in list_dates
        ],
        dtype=np.int64,
    )
    exchanges = [
        str(e).upper() if e is not None else "UNKNOWN"
        for e in uni_meta["exchange"].to_list()
    ]
    boards = [str(b) if b is not None else "" for b in uni_meta["board"].to_list()]
    board_kinds = [board_of(s, b) for s, b in zip(symbols, boards, strict=True)]
    default_lot_rule = lot_rule_for("main", default_lot=config.lot_size)
    lot_rules: list[LotRule] = [
        lot_rule_for(bk, default_lot=config.lot_size) if config.board_lot_rules else default_lot_rule
        for bk in board_kinds
    ]
    custom_weight_by_col: dict[int, float] = {}
    for sym, w in config.custom_weights:
        c = sym_to_idx.get(sym)
        if c is not None and w > 0:
            custom_weight_by_col[c] = float(w)
    uni_exchange_counts = Counter(
        str(x).upper() if x is not None else "UNKNOWN"
        for x in universe["exchange"].to_list()
    )
    market_ok = np.array([e in config.markets for e in exchanges], dtype=bool)
    board_ok = (
        np.array([bk in set(config.boards) for bk in board_kinds], dtype=bool)
        if config.boards
        else np.ones(n_syms, dtype=bool)
    )
    custom_ok = np.ones(n_syms, dtype=bool)
    if config.universe_symbols:
        allowed = set(config.universe_symbols)
        custom_ok = np.array([s in allowed for s in symbols], dtype=bool)
    universe_symbols = set(universe["symbol"].to_list())
    bar_symbol_set = set(symbols)
    delisted_symbols = set(universe.filter(pl.col("is_delisted"))["symbol"].to_list())
    delisted_without_bars = sorted(delisted_symbols - bar_symbol_set)
    current_without_bars = sorted(
        (universe_symbols - delisted_symbols) - bar_symbol_set
    )
    symbol_exchange = {
        r["symbol"]: (str(r["exchange"]).upper() if r["exchange"] is not None else "UNKNOWN")
        for r in universe.select("symbol", "exchange").to_dicts()
    }
    if delisted_without_bars:
        notes.append(
            f"{len(delisted_without_bars)} delisted universe symbol(s) have no usable stock_bars "
            "rows in the loaded window/warm-up (83 old delistings have no bars since 2015; others "
            "were delisted before the loaded warm-up); they are excluded from the investment "
            "universe (no synthetic bars)."
        )
    if current_without_bars:
        notes.append(
            f"{len(current_without_bars)} current universe symbol(s) have no stock_bars rows in "
            "the loaded window/warm-up (e.g. listed after the window); they cannot be traded in "
            "this window and are not included in the investment universe."
        )

    # ---------------------------------------------------------- ST intervals
    # legacy: SZSE name-change intervals (st_status); bao: BaoStock daily isST
    # intervals (trading_status_history, SH+SZ); merged: union of both.
    st_intervals_by_col: dict[int, list[tuple[int, int]]] = {}
    st_rows = 0
    st_legacy_rows = 0
    st_bao_rows = 0
    st_symbols_set: set[str] = set()
    st_source = str(getattr(config, "st_data_source", "legacy"))
    if (
        st_source in ("legacy", "merged")
        and st_status is not None
        and st_status.height
        and {"symbol", "start_date", "end_date"} <= set(st_status.columns)
    ):
        st_frame = (
            st_status.select(
                pl.col("symbol").cast(pl.String),
                pl.col("start_date").cast(pl.Date),
                pl.col("end_date").cast(pl.Date),
            )
            .drop_nulls(["symbol", "start_date"])
            .filter(pl.col("symbol").is_in(symbols))
        )
        for r in st_frame.to_dicts():
            col = sym_to_idx.get(r["symbol"])
            if col is None:
                continue
            start = r["start_date"].toordinal()
            end = r["end_date"].toordinal() if isinstance(r["end_date"], dt.date) else BIG
            st_intervals_by_col.setdefault(col, []).append((start, end))
            st_symbols_set.add(r["symbol"])
            st_rows += 1
            st_legacy_rows += 1
    bao_covered: set[str] = set()
    if (
        st_source in ("bao", "merged")
        and trading_status_history is not None
        and trading_status_history.height
        and {"symbol", "event_type", "start_date", "end_date"} <= set(trading_status_history.columns)
    ):
        # Coverage is per symbol: BaoStock queries succeeded for a subset of
        # symbols (a coverage marker row or an st/suspension interval row
        # exists); failed/blacklisted symbols remain UNKNOWN, never "not ST".
        bao_covered = {
            str(s) for s in trading_status_history["symbol"].cast(pl.String).to_list()
            if s is not None
        }
        tsh = (
            trading_status_history.filter(pl.col("event_type").cast(pl.String) == "st")
            .select(
                pl.col("symbol").cast(pl.String),
                pl.col("start_date").cast(pl.Date),
                pl.col("end_date").cast(pl.Date),
            )
            .drop_nulls(["symbol", "start_date"])
            .filter(pl.col("symbol").is_in(symbols))
        )
        for r in tsh.to_dicts():
            col = sym_to_idx.get(r["symbol"])
            if col is None:
                continue
            start = r["start_date"].toordinal()
            end = r["end_date"].toordinal() if isinstance(r["end_date"], dt.date) else BIG
            st_intervals_by_col.setdefault(col, []).append((start, end))
            st_symbols_set.add(r["symbol"])
            st_rows += 1
            st_bao_rows += 1
    st_symbols_by_exchange = Counter(
        symbol_exchange.get(s, "UNKNOWN") for s in sorted(st_symbols_set)
    )
    # Legacy exchange-wide coverage (SZ name-change history) applies only when
    # the legacy source is in use; BaoStock coverage is per-symbol above.
    legacy_exchange_covered = (
        {e.upper() for e in config.st_covered_exchanges}
        if st_source in ("legacy", "merged")
        else set()
    )
    st_known_mask = np.array(
        [
            (ex in legacy_exchange_covered)
            or (s in st_symbols_set)
            or (s in bao_covered)
            for s, ex in zip(symbols, exchanges, strict=True)
        ],
        dtype=bool,
    )
    st_unknown_mask = ~st_known_mask
    st_covered_exchanges = legacy_exchange_covered

    # --------------------------------------------------------- limit status
    limit_up_by_row: dict[int, set[int]] = {}
    limit_down_by_row: dict[int, set[int]] = {}
    limit_rows_in_window = 0
    if (
        limit_status is not None
        and limit_status.height
        and {"symbol", "trade_date", "limit_type"} <= set(limit_status.columns)
    ):
        ls = (
            limit_status.select(
                pl.col("symbol").cast(pl.String),
                pl.col("trade_date").cast(pl.Date),
                pl.col("limit_type").cast(pl.String),
            )
            .drop_nulls(["symbol", "trade_date", "limit_type"])
            .filter(
                pl.col("trade_date").is_in(list(window_set))
                & pl.col("symbol").is_in(symbols)
            )
        )
        for r in ls.to_dicts():
            col = sym_to_idx.get(r["symbol"])
            row = window_date_to_row.get(r["trade_date"])
            if col is None or row is None:
                continue
            lt = str(r["limit_type"]).strip().lower()
            if "up" in lt:
                limit_up_by_row.setdefault(row, set()).add(col)
            elif "down" in lt:
                limit_down_by_row.setdefault(row, set()).add(col)
            else:
                continue
            limit_rows_in_window += 1
    if limit_covered_dates is None:
        covered_dates: set[dt.date] = set()
        if limit_status is not None and limit_status.height and "trade_date" in limit_status.columns:
            covered_dates = {
                d
                for d in limit_status["trade_date"].cast(pl.Date).unique().to_list()
                if d in window_set
            }
    else:
        covered_dates = {d for d in limit_covered_dates if d in window_set}
    covered_rows = {window_date_to_row[d] for d in covered_dates}

    # --------------------------------------------------- corporate actions
    ca_events_by_row: dict[int, list[dict[str, Any]]] = {}
    ca_ref_by_row: dict[int, dict[int, list[float]]] = {}
    ca_stats = {
        "events_in_window": 0,
        "pay_date_deferred": 0,
        "pay_date_immediate_known": 0,
        "pay_date_unknown_assumed_ex_date": 0,
        "delisted_settlements": 0,
        "delisted_settlement_proceeds": 0.0,
        "delisted_settlement_realized_pnl": 0.0,
        "strategy_delisted_settlements": 0,
        "strategy_delisted_settlement_proceeds": 0.0,
        "strategy_delisted_settlement_realized_pnl": 0.0,
        "benchmark_delisted_settlements": 0,
        "benchmark_delisted_settlement_proceeds": 0.0,
    }
    ca_resolution_stats: dict[str, int] = {}
    resolved_ca, ca_resolution_stats = resolve_corporate_actions(
        symbols=symbols,
        stock_dividends=stock_dividends,
        adj_factors=adj_factors,
        bars=prepared,
        start_date=window[0],
        end_date=window[-1],
    )
    for r in resolved_ca:
        col = sym_to_idx.get(r["symbol"])
        row = window_date_to_row.get(r["ex_date"])
        if col is None or row is None:
            continue
        cash = float(r["cash"] or 0.0)
        bonus = float(r["bonus"] or 0.0)
        transfer = float(r["transfer"] or 0.0)
        if cash <= 0 and bonus <= 0 and transfer <= 0:
            continue
        pay_date = r["pay_date"] if isinstance(r["pay_date"], dt.date) else None
        record_date = r["record_date"] if isinstance(r["record_date"], dt.date) else None
        ca_events_by_row.setdefault(row, []).append(
            {
                "col": col,
                "symbol": r["symbol"],
                "cash": cash,
                "bonus": bonus,
                "transfer": transfer,
                "record_date": record_date,
                "pay_date": pay_date,
                "source": r.get("source"),
                "derived": bool(r.get("derived")),
            }
        )
        bucket = ca_ref_by_row.setdefault(row, {}).setdefault(col, [0.0, 0.0, 0.0])
        bucket[0] += cash
        bucket[1] += bonus
        bucket[2] += transfer
        ca_stats["events_in_window"] += 1
        if cash > 0:
            if pay_date is None:
                ca_stats["pay_date_unknown_assumed_ex_date"] += 1
            elif pay_date > r["ex_date"]:
                ca_stats["pay_date_deferred"] += 1
            else:
                ca_stats["pay_date_immediate_known"] += 1

    # -------------------------------------------------- rebalance schedule
    t0 = time.perf_counter()
    exec_pairs = calendar.rebalance_execution_dates(
        start=config.start_date,
        end=config.end_date,
        frequency=config.rebalance,
        every_n=config.rebalance_every_n,
        day_offset=int(getattr(config, "rebalance_day_offset", 0) or 0),
        anchor=str(getattr(config, "rebalance_anchor", "first") or "first"),
        months=tuple(getattr(config, "rebalance_months", ()) or ()),
    )
    plans: list[_RebalancePlan] = []
    delay_days = {"delay_1": 1, "delay_2": 2}.get(str(config.execution_schedule), 0)
    for exec_date, prev in exec_pairs:
        if prev is None:
            notes.append(
                f"No prior trading day before {exec_date} for the initial rebalance signal; "
                "the first rebalance is deferred to the next period boundary."
            )
            continue
        exec_row = window_date_to_row[exec_date]
        if delay_days:
            exec_row = exec_row + delay_days
            if exec_row >= n_days:
                notes.append(
                    f"Delayed execution ({config.execution_schedule}) for signal {prev} would "
                    "fall after the window end; skipped."
                )
                continue
            exec_date = window[exec_row]
        plans.append(
            _RebalancePlan(
                row=exec_row,
                date=exec_date,
                signal_date=prev,
            )
        )
    if delay_days and plans:
        # A later signal supersedes an earlier delayed signal landing on the same day.
        _dedup: dict[int, _RebalancePlan] = {}
        for _p in plans:
            cur = _dedup.get(_p.row)
            if cur is None or _p.signal_date > cur.signal_date:
                _dedup[_p.row] = _p
        if len(_dedup) < len(plans):
            notes.append(
                f"execution_schedule={config.execution_schedule}: later signals superseded "
                f"{len(plans) - len(_dedup)} earlier delayed rebalance(s)."
            )
        plans = sorted(_dedup.values(), key=lambda x: x.row)
    if not plans:
        notes.append("No rebalance execution dates were scheduled in the window.")
    signal_dates = sorted({p.signal_date for p in plans})
    # Phase 3.5: pre-indexed PIT target-weight panel (date = signal date).
    target_weights_by_date: dict[dt.date, dict[str, float]] = {}
    if target_weight_panel is not None and target_weight_panel.height:
        twp = target_weight_panel
        required_cols = {"date", "symbol", "target_weight"}
        if not required_cols <= set(twp.columns):
            raise BacktestError(
                "target_weight_panel must contain date, symbol, target_weight"
            )
        for rec in twp.select(
            pl.col("date").cast(pl.Date),
            pl.col("symbol").cast(pl.String),
            pl.col("target_weight").cast(pl.Float64),
        ).to_dicts():
            d = rec["date"]
            if not isinstance(d, dt.date):
                continue
            w = rec["target_weight"]
            if w is None or not np.isfinite(float(w)) or float(w) <= 0:
                continue
            target_weights_by_date.setdefault(d, {})[str(rec["symbol"])] = float(w)

    # ---------------------------------------- signal-date snapshot & factor
    t0 = time.perf_counter()
    lookup_key = (universe_sig, cal_dates[0], window[0], window[-1], tuple(signal_dates))
    if snapshot_cache is not None and lookup_key in snapshot_cache:
        snapshot_by_date = snapshot_cache[lookup_key]
    else:
        prep_ext = prepared.with_columns(
            pl.col("amount")
            .cast(pl.Float64)
            .fill_null(0.0)
            .rolling_mean(window_size=20, min_samples=20)
            .over("symbol")
            .alias("avg_amount_20")
        )
        snapshot_by_date = {}
        if signal_dates:
            snap_df = (
                prep_ext.filter(pl.col("date").is_in(signal_dates))
                .select(
                    "symbol",
                    "date",
                    "close",
                    "tradable",
                    "volume",
                    "amount",
                    "avg_amount_20",
                )
                .join(sym_map, on="symbol", how="inner")
            )
            for key, sub in snap_df.partition_by("date", as_dict=True).items():
                d = key[0] if isinstance(key, tuple) else key
                sub = sub.sort("col")
                snapshot_by_date[d] = {
                    "cols": np.asarray(sub["col"].to_numpy(), dtype=np.int64),
                    "close": np.asarray(sub["close"].to_numpy(), dtype=np.float64),
                    "tradable": np.asarray(sub["tradable"].to_numpy(), dtype=bool),
                    "volume": np.asarray(sub["volume"].to_numpy(), dtype=np.float64),
                    "avg_amount_20": np.asarray(
                        sub["avg_amount_20"].fill_null(float("nan")).to_numpy(),
                        dtype=np.float64,
                    ),
                }
        if snapshot_cache is not None:
            snapshot_cache[lookup_key] = snapshot_by_date

    # Override / reference identities are part of every factor-cache key so a
    # shared BatchContext cache can never leak one task's panel/override into
    # another task (e.g. raw factor vs neutralised residual override panels in
    # exp3, or a reference-less panel into a later reference-aware run).
    override_sig: str | None = None
    if (
        factor_panel_override is not None
        and {"symbol", "date", "factor_value"} <= set(factor_panel_override.columns)
    ):
        _ov_hash = (
            factor_panel_override.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("factor_value").cast(pl.Float64),
            )
            .sort(["symbol", "date"])
            .hash_rows(seed=0)
            .to_numpy()
        )
        override_sig = hashlib.sha1(
            _ov_hash.tobytes() + str(factor_panel_override.height).encode("utf-8")
        ).hexdigest()[:16]
    reference_sig = _reference_signature(factor_reference)

    def _get_factor_panel(factor_name: str, lookback: int) -> pl.DataFrame:
        if (
            factor_panel_override is not None
            and factor_name == config.factor
        ):
            required = {"symbol", "date", "factor_value"}
            if not required <= set(factor_panel_override.columns):
                raise BacktestError(
                    "factor_panel_override must contain symbol, date, factor_value"
                )
            return factor_panel_override
        key = (
            universe_sig,
            factor_name,
            int(lookback),
            str(factor_window_mode),
            factor_max_calendar_span,
            cal_dates[0],
            cal_dates[-1],
            override_sig if factor_name == config.factor else None,
            reference_sig,
        )
        if factor_cache is not None and key in factor_cache:
            return factor_cache[key]
        panel = compute_factor_panel(
            prepared,
            factor_name,
            lookback,
            window_mode=factor_window_mode,
            max_calendar_span=factor_max_calendar_span,
            calendar=cal_dates,
            reference=factor_reference,
        )
        if factor_cache is not None:
            factor_cache[key] = panel
        return panel

    def _factor_by_date(factor_name: str, lookback: int):
        dkey = (
            universe_sig,
            "fbd",
            factor_name,
            int(lookback),
            str(factor_window_mode),
            factor_max_calendar_span,
            cal_dates[0],
            tuple(signal_dates),
            override_sig if factor_name == config.factor else None,
            reference_sig,
        )
        if factor_date_cache is not None and dkey in factor_date_cache:
            return factor_date_cache[dkey]
        out: dict[dt.date, tuple[np.ndarray, np.ndarray]] = {}
        if not plans:
            if factor_date_cache is not None:
                factor_date_cache[dkey] = out
            return out
        panel = _get_factor_panel(factor_name, lookback)
        if panel is not None and panel.height:
            fp_sel = (
                panel.filter(pl.col("date").is_in(signal_dates))
                .join(sym_map, on="symbol", how="inner")
                .sort("col")
            )
            for key, sub in fp_sel.partition_by("date", as_dict=True).items():
                d = key[0] if isinstance(key, tuple) else key
                out[d] = (
                    np.asarray(sub["col"].to_numpy(), dtype=np.int64),
                    np.asarray(sub["factor_value"].to_numpy(), dtype=np.float64),
                )
        if factor_date_cache is not None:
            factor_date_cache[dkey] = out
        return out

    factor_by_date: dict[dt.date, tuple[np.ndarray, np.ndarray]] = {}
    factor_version = None
    if spec.requires_factor and plans:
        factor_by_date = _factor_by_date(config.factor, config.lookback_days)
        factor_version = f"{config.factor}_w{config.lookback_days}_v{spec.version}"
    # Phase 3.2 multi-factor strategies: load extra PIT factor panels (double sort /
    # matched random) and industry snapshots.
    extra_factor_names: set[str] = set()
    if spec.selection_mode == "matched_random" and plans:
        for _v in config.match_variables:
            if _v != "industry":
                extra_factor_names.add(_v)
        extra_factor_names.add("amount_mean_20")
        extra_factor_names.add(config.match_target_factor or "amount_mean_20")
    elif spec.selection_mode == "double_sort" and plans:
        extra_factor_names.add(config.double_sort_primary_factor)
        extra_factor_names.add(config.double_sort_secondary_factor)
    extra_factor_names.discard(config.factor)
    if spec.selection_mode == "matched_random" and plans:
        extra_factor_names.add(config.match_target_factor or "amount_mean_20")
    extra_factor_by_date: dict[str, dict[dt.date, tuple[np.ndarray, np.ndarray]]] = {}
    if extra_factor_names and plans:
        from quantlab.factors.registry import factor_spec as _factor_spec_lookup

        for _fn in sorted(extra_factor_names):
            _fdef = _factor_spec_lookup(_fn)
            extra_factor_by_date[_fn] = _factor_by_date(_fn, _fdef.window)
    industry_by_date: dict[dt.date, dict[str, str]] = {}
    if spec.selection_mode == "matched_random" and "industry" in config.match_variables and plans:
        _ind = (factor_reference or {}).get("industry_csrc")
        if _ind is None or not isinstance(_ind, pl.DataFrame) or _ind.height == 0:
            raise BacktestError(
                "matched_random with match_variables containing 'industry' requires historical "
                "industry_csrc data; none available (refusing to fabricate matched peers)"
            )
        _ind_df = (
            _ind.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("industry_code").cast(pl.String),
            )
            .drop_nulls(["symbol", "date", "industry_code"])
            .filter(pl.col("symbol").is_in(symbols))
        )
        _snap_dates = sorted(_ind_df["date"].unique().to_list())
        for _sd in signal_dates:
            _elig_dates = [x for x in _snap_dates if x <= _sd]
            if not _elig_dates:
                raise BacktestError(
                    f"industry_csrc has no snapshot on/before signal date {_sd}; refusing to "
                    "use future industry classifications"
                )
            _snap = _elig_dates[-1]
            _sub = _ind_df.filter(pl.col("date") == _snap)
            industry_by_date[_sd] = dict(
                zip(_sub["symbol"].to_list(), _sub["industry_code"].to_list(), strict=True)
            )

    # Extra factors needed only by point-in-time risk filters.
    filters_active = risk_filter_active(config)
    filter_reversal_by_date: dict[dt.date, tuple[np.ndarray, np.ndarray]] = {}
    filter_volatility_by_date: dict[dt.date, tuple[np.ndarray, np.ndarray]] = {}
    if filters_active and plans:
        if (
            config.filter_exclude_reversal_top_n > 0
            or config.filter_exclude_reversal_top_pct > 0
            or config.filter_exclude_decline_pct > 0
        ):
            filter_reversal_by_date = _factor_by_date("reversal_20", 20)
        if config.filter_exclude_high_volatility_pct > 0:
            filter_volatility_by_date = _factor_by_date("volatility_20", 20)

    # Trailing bar-presence matrix for PIT gap / recent-resume filters.
    presence: np.ndarray | None = None
    date_to_cal_row: dict[dt.date, int] | None = None
    if filters_active and plans and (
        config.filter_exclude_recent_gap_days > 0
        or config.filter_exclude_recent_resume_gap > 0
        or config.filter_exclude_long_suspension_run > 0
    ):
        pkey = (universe_sig, cal_dates[0], cal_dates[-1], int(prepared.height), n_syms)
        if presence_cache is not None and pkey in presence_cache:
            presence, date_to_cal_row = presence_cache[pkey]
        else:
            present = np.zeros((len(cal_dates), n_syms), dtype=bool)
            if prepared.height:
                dmap = pl.DataFrame(
                    {"date": cal_dates, "row": np.arange(len(cal_dates), dtype=np.int64)}
                )
                j = (
                    prepared.select(
                        pl.col("symbol").cast(pl.String), pl.col("date").cast(pl.Date)
                    )
                    .join(dmap, on="date", how="inner")
                    .join(sym_map, on="symbol", how="inner")
                )
                present[
                    j["row"].to_numpy().astype(np.int64),
                    j["col"].to_numpy().astype(np.int64),
                ] = True
            date_to_cal_row = {d: i for i, d in enumerate(cal_dates)}
            if presence_cache is not None:
                presence_cache[pkey] = (present, date_to_cal_row)
            presence = present
    timings["factor_and_snapshot"] = round(time.perf_counter() - t0, 4)
    timings["schedule"] = round(
        timings.get("schedule", 0.0) + (time.perf_counter() - t0), 4
    )

    # ------------------------------------------------------ selection plans
    t0 = time.perf_counter()
    filter_reason_counts: Counter = Counter()
    risk_filter_totals: Counter = Counter()
    risk_pool_total = 0
    risk_pool_after = 0
    risk_rebalances = 0
    buy_and_hold_holds = 0
    frozen_buy_hold_cols: np.ndarray | None = None
    signal_rows: list[dict[str, Any]] = []
    selection_candidates_total = 0
    eligible_total = 0
    selected_total = 0
    st_excluded_true_total = 0
    st_excluded_unknown_total = 0
    rebalances_skipped = 0
    benchmark_eligible_total = 0
    matched_stats_accum: dict[str, int] = {
        "rebalances": 0,
        "targets": 0,
        "exact": 0,
        "fallback_first_var": 0,
        "fallback_uniform": 0,
    }

    def _aligned_factor(
        by_date: dict[dt.date, tuple[np.ndarray, np.ndarray]],
        d: dt.date,
        cols: np.ndarray,
    ) -> np.ndarray:
        sub = by_date.get(d)
        if sub is None:
            return np.full(len(cols), np.nan, dtype=np.float64)
        return align_values(sub[0], sub[1], cols)

    for plan in plans:
        sig_ord = plan.signal_date.toordinal()
        exec_ord = plan.date.toordinal()
        sig_list_pos = bisect.bisect_right(listing_calendar, plan.signal_date)
        st_true_mask = np.zeros(n_syms, dtype=bool)
        if st_intervals_by_col:
            for col, intervals in st_intervals_by_col.items():
                for a, b in intervals:
                    if (a <= exec_ord <= b) or (a <= sig_ord <= b):
                        st_true_mask[col] = True
                        break
        snap = snapshot_by_date.get(plan.signal_date)
        sel_cols = np.array([], dtype=np.int64)
        sel_weights = np.array([], dtype=np.float64)
        selection_info: dict[int, tuple[float, float | None, int]] = {}
        sel_signal_rows: list[dict[str, Any]] = []
        candidates_plan = 0
        eligible_plan = 0
        st_excluded_true_plan = 0
        st_excluded_unknown_plan = 0

        # Base point-in-time eligible universe from the signal-date snapshot
        # (same base filters used for the equal-weight benchmark).
        universe_cols = np.array([], dtype=np.int64)
        if snap is not None and len(snap.get("cols", [])):
            cols = snap["cols"]
            snap_self = {
                "has": np.ones(len(cols), dtype=bool),
                "close": snap["close"],
                "tradable": snap["tradable"],
                "volume": snap["volume"],
                "avg_amount_20": snap["avg_amount_20"],
            }
            bkeep, breasons = _filter_candidates(
                cols,
                snap_self,
                list_ord=list_ord,
                delist_ord=delist_ord,
                list_pos=list_pos,
                sig_ord=sig_ord,
                sig_list_pos=sig_list_pos,
                exec_ord=exec_ord,
                market_ok=market_ok,
                board_ok=board_ok,
                custom_ok=custom_ok,
                st_true_mask=st_true_mask,
                st_unknown_mask=st_unknown_mask,
                config=config,
            )
            filter_reason_counts.update(breasons)
            st_excluded_true_plan = int(breasons.get("st", 0))
            st_excluded_unknown_plan = int(breasons.get("st_unknown_strict", 0)) + int(
                breasons.get("st_unknown_filter", 0)
            )
            universe_cols = np.sort(cols[bkeep])
        candidates_plan = len(universe_cols)

        # Phase 3.1 PIT risk filters over the base eligible universe.
        allowed = np.ones(candidates_plan, dtype=bool)
        plan_risk_reasons: dict[str, int] = {}
        if filters_active and candidates_plan:
            snap_u = _snapshot_lookup(snap, universe_cols)
            rev_vals = (
                _aligned_factor(filter_reversal_by_date, plan.signal_date, universe_cols)
                if filter_reversal_by_date
                else None
            )
            vol_vals = (
                _aligned_factor(filter_volatility_by_date, plan.signal_date, universe_cols)
                if filter_volatility_by_date
                else None
            )
            excluded, rc = risk_filter_exclusions(
                universe_cols,
                signal_date=plan.signal_date,
                reversal_vals=rev_vals,
                volatility_vals=vol_vals,
                amount20_vals=snap_u["avg_amount_20"],
                close_vals=snap_u["close"],
                present=presence,
                date_to_cal_row=date_to_cal_row,
                config=config,
            )
            allowed = ~excluded
            plan_risk_reasons = dict(rc)
            risk_filter_totals.update(rc)
            risk_pool_total += candidates_plan
            risk_pool_after += int(allowed.sum())
            risk_rebalances += 1
        plan.risk_excluded = int((~allowed).sum()) if candidates_plan else 0
        plan.risk_reasons = plan_risk_reasons

        if spec.selection_mode in ("factor_top_k", "factor_rank_band", "factor_quantile_group"):
            if candidates_plan:
                fv = _aligned_factor(factor_by_date, plan.signal_date, universe_cols)
                fidx = np.flatnonzero(np.isfinite(fv))
                fcols = universe_cols[fidx]
                fvals = fv[fidx]
                fallowed = allowed[fidx]
                eligible_plan = int(fallowed.sum())
                if len(fcols):
                    sort_key = -fvals if spec.direction == "top" else fvals
                    order = np.lexsort((fcols, sort_key))
                    rcols = fcols[order]
                    rvals = fvals[order]
                    rallowed = fallowed[order]
                    plan.ranked_cols = rcols
                    plan.ranked_allowed = rallowed
                    plan.ranked_vals = rvals
                    sel_fvals = np.array([], dtype=np.float64)
                    if spec.selection_mode == "factor_top_k":
                        if config.top_percentile > 0:
                            n_elig = int(rallowed.sum())
                            cap_k = max(
                                1, int(math.floor(n_elig * float(config.top_percentile) / 100.0))
                            )
                        else:
                            cap_k = config.top_n
                        if config.max_positions > 0:
                            cap_k = min(cap_k, config.max_positions)
                        sel_idx = np.flatnonzero(rallowed)[:cap_k]
                        sel_cols = rcols[sel_idx]
                        sel_fvals = rvals[sel_idx]
                    elif spec.selection_mode == "factor_rank_band":
                        end_r = config.rank_end if config.rank_end > 0 else len(rcols)
                        lo = config.rank_start - 1
                        hi = min(end_r, len(rcols))
                        if lo < hi:
                            bcols = rcols[lo:hi]
                            bvals = rvals[lo:hi]
                            ballowed = rallowed[lo:hi]
                            if config.rank_sample == "random":
                                perm = seeded_permutation(
                                    len(bcols), config.random_seed, plan.signal_date
                                )
                                picks: list[int] = []
                                for j in perm:
                                    if ballowed[int(j)]:
                                        picks.append(int(j))
                                        if len(picks) >= config.top_n:
                                            break
                                idx = np.asarray(picks, dtype=np.int64)
                                sel_cols = bcols[idx]
                                sel_fvals = bvals[idx]
                            else:
                                sel_cols = bcols[ballowed]
                                sel_fvals = bvals[ballowed]
                    else:  # factor_quantile_group
                        n_rank = len(rcols)
                        g = config.rank_group
                        groups = config.rank_groups
                        lo = int(math.floor((g - 1) * n_rank / groups))
                        hi = int(math.floor(g * n_rank / groups))
                        if hi <= lo and lo < n_rank:
                            hi = lo + 1
                        gcols = rcols[lo:hi]
                        gvals = rvals[lo:hi]
                        gallowed = rallowed[lo:hi]
                        sel_cols = gcols[gallowed]
                        sel_fvals = gvals[gallowed]
                    n_sel = len(sel_cols)
                    if n_sel:
                        w = min(config.max_weight, (1.0 - config.cash_buffer) / n_sel)
                        sel_weights = np.full(n_sel, w, dtype=np.float64)
                        for rank_i, (c, v) in enumerate(
                            zip(sel_cols, sel_fvals, strict=True), start=1
                        ):
                            c_int = int(c)
                            selection_info[c_int] = (float(w), float(v), rank_i)
                            sel_signal_rows.append(
                                {
                                    "date": plan.signal_date,
                                    "execution_date": plan.date,
                                    "symbol": symbols[c_int],
                                    "factor": config.factor,
                                    "factor_value": float(v),
                                    "rank": rank_i,
                                    "selected": True,
                                    "target_weight": float(w),
                                    "candidates": candidates_plan,
                                    "eligible": eligible_plan,
                                    "selected_count": n_sel,
                                }
                            )
                    else:
                        sel_weights = np.array([], dtype=np.float64)
        elif spec.selection_mode in ("random_selection", "random_buy_and_hold"):
            eligible_plan = int(allowed.sum())
            is_buy_hold = spec.selection_mode == "random_buy_and_hold"
            if is_buy_hold and frozen_buy_hold_cols is not None:
                plan.skipped = True
                plan.skip_reason = "buy_and_hold"
                plan.hold_only = True
                buy_and_hold_holds += 1
            else:
                if candidates_plan:
                    perm = seeded_permutation(
                        candidates_plan, config.random_seed, plan.signal_date
                    )
                    picks = []
                    for j in perm:
                        jj = int(j)
                        if allowed[jj]:
                            picks.append(jj)
                            if len(picks) >= config.top_n:
                                break
                    if picks:
                        sel_cols = universe_cols[np.asarray(picks, dtype=np.int64)]
                if is_buy_hold:
                    frozen_buy_hold_cols = sel_cols.copy()
                n_sel = len(sel_cols)
                if n_sel:
                    w = min(config.max_weight, (1.0 - config.cash_buffer) / n_sel)
                    sel_weights = np.full(n_sel, w, dtype=np.float64)
                    for rank_i, c in enumerate(sel_cols, start=1):
                        c_int = int(c)
                        selection_info[c_int] = (float(w), None, rank_i)
                        sel_signal_rows.append(
                            {
                                "date": plan.signal_date,
                                "execution_date": plan.date,
                                "symbol": symbols[c_int],
                                "factor": None,
                                "factor_value": None,
                                "rank": rank_i,
                                "selected": True,
                                "target_weight": float(w),
                                "candidates": candidates_plan,
                                "eligible": eligible_plan,
                                "selected_count": n_sel,
                            }
                        )
                else:
                    sel_weights = np.array([], dtype=np.float64)
        elif spec.selection_mode == "double_sort":
            eligible_plan = int(allowed.sum())
            if candidates_plan:
                _pf = extra_factor_by_date.get(config.double_sort_primary_factor, {})
                _sf = extra_factor_by_date.get(config.double_sort_secondary_factor, {})
                f1 = _aligned_factor(_pf, plan.signal_date, universe_cols)
                f2 = _aligned_factor(_sf, plan.signal_date, universe_cols)
                mask = allowed & np.isfinite(f1) & np.isfinite(f2)
                idx = np.flatnonzero(mask)
                eligible_plan = int(idx.size)
                if idx.size:
                    c_sel = universe_cols[idx]
                    v1 = f1[idx]
                    v2 = f2[idx]
                    b1 = assign_buckets(v1, c_sel, int(config.double_sort_buckets))
                    b2 = assign_buckets(v2, c_sel, int(config.double_sort_buckets))
                    keep = (b1 == int(config.double_sort_primary_bucket)) & (
                        b2 == int(config.double_sort_secondary_bucket)
                    )
                    sel_cols = c_sel[keep]
                    sel_fvals = v2[keep]
                    n_sel = len(sel_cols)
                    if n_sel:
                        w = min(config.max_weight, (1.0 - config.cash_buffer) / n_sel)
                        sel_weights = np.full(n_sel, w, dtype=np.float64)
                        for rank_i, (c, v) in enumerate(
                            zip(sel_cols, sel_fvals, strict=True), start=1
                        ):
                            c_int = int(c)
                            selection_info[c_int] = (float(w), float(v), rank_i)
                            sel_signal_rows.append(
                                {
                                    "date": plan.signal_date,
                                    "execution_date": plan.date,
                                    "symbol": symbols[c_int],
                                    "factor": config.double_sort_secondary_factor,
                                    "factor_value": float(v),
                                    "rank": rank_i,
                                    "selected": True,
                                    "target_weight": float(w),
                                    "candidates": candidates_plan,
                                    "eligible": eligible_plan,
                                    "selected_count": n_sel,
                                }
                            )
                    else:
                        sel_weights = np.array([], dtype=np.float64)
        elif spec.selection_mode == "matched_random":
            eligible_plan = int(allowed.sum())
            if candidates_plan:
                _target_factor = config.match_target_factor or "amount_mean_20"
                _amt = _aligned_factor(
                    extra_factor_by_date.get(_target_factor, {}), plan.signal_date, universe_cols
                )
                numeric_vars = [v for v in config.match_variables if v != "industry"]
                var_vals = [
                    _aligned_factor(extra_factor_by_date.get(v, {}), plan.signal_date, universe_cols)
                    for v in numeric_vars
                ]
                ind_vals: np.ndarray | None = None
                if "industry" in config.match_variables:
                    _mp = industry_by_date.get(plan.signal_date, {})
                    ind_vals = np.array(
                        [_mp.get(symbols[int(c)]) for c in universe_cols], dtype=object
                    )
                avail = allowed & np.isfinite(_amt)
                for arr in var_vals:
                    avail &= np.isfinite(arr)
                if ind_vals is not None:
                    avail &= np.array([x is not None for x in ind_vals], dtype=bool)
                idx_avail = np.flatnonzero(avail)
                eligible_plan = int(idx_avail.size)
                if idx_avail.size:
                    order_amt = np.lexsort((universe_cols[idx_avail], _amt[idx_avail]))
                    t_idx = idx_avail[order_amt[: min(int(config.top_n), int(idx_avail.size))]]
                    target_cols = universe_cols[t_idx]
                    candidate_cols = universe_cols[idx_avail]
                    if config.match_method == "nearest":
                        picked_cols, mstats = matched_random_pick_nearest(
                            target_cols=target_cols,
                            candidate_cols=candidate_cols,
                            target_values=[arr[t_idx] for arr in var_vals],
                            candidate_values=[arr[idx_avail] for arr in var_vals],
                            target_industry=ind_vals[t_idx] if ind_vals is not None else None,
                            candidate_industry=ind_vals[idx_avail] if ind_vals is not None else None,
                            seed=int(config.random_seed),
                            signal_date=plan.signal_date,
                            n_pick=int(config.top_n),
                            max_distance=float(config.match_max_distance),
                        )
                    else:
                        bucket_arrays_univ: list[np.ndarray] = []
                        for arr in var_vals:
                            b = np.zeros(len(universe_cols), dtype=np.int32)
                            b[idx_avail] = assign_buckets(
                                arr[idx_avail],
                                universe_cols[idx_avail],
                                int(config.match_buckets),
                            )
                            bucket_arrays_univ.append(b)
                        if ind_vals is not None:
                            uniq_ind = sorted({str(x) for x in ind_vals if x is not None})
                            ind_map = {u: i + 1 for i, u in enumerate(uniq_ind)}
                            b_ind = np.zeros(len(universe_cols), dtype=np.int32)
                            for _pos_i, _x in enumerate(ind_vals):
                                if _x is not None:
                                    b_ind[_pos_i] = ind_map[str(_x)]
                            bucket_arrays_univ.append(b_ind)
                        bucket_arrays_cand = [b[idx_avail] for b in bucket_arrays_univ]
                        picked_cols, mstats = matched_random_pick(
                            target_cols=target_cols,
                            candidate_cols=candidate_cols,
                            bucket_arrays=bucket_arrays_cand,
                            seed=int(config.random_seed),
                            signal_date=plan.signal_date,
                            n_pick=int(config.top_n),
                        )
                    sel_cols = picked_cols
                    matched_stats_accum["rebalances"] += 1
                    for _k in (
                        "targets", "exact", "fallback_first_var", "fallback_uniform",
                        "unmatched", "nearest_picked",
                    ):
                        matched_stats_accum[_k] = int(matched_stats_accum.get(_k, 0)) + int(mstats.get(_k, 0))
                    for _k in ("distance_sum", "distance_max", "distance_sq_sum", "industry_mismatch"):
                        if _k in mstats:
                            if _k == "distance_max":
                                # per-rebalance maximum distance: take the max, never sum
                                matched_stats_accum[_k] = max(
                                    float(matched_stats_accum.get(_k, 0.0)),
                                    float(mstats.get(_k, 0.0)),
                                )
                            else:
                                matched_stats_accum[_k] = float(matched_stats_accum.get(_k, 0.0)) + float(mstats.get(_k, 0.0))
                    # covariate balance (SMD) between target profile and picked peers
                    if var_vals:
                        tset = set(int(c) for c in target_cols)
                        pset = set(int(c) for c in sel_cols)
                        for _vi, _vname in enumerate(numeric_vars):
                            _arr = var_vals[_vi]
                            _t = _arr[np.array([int(c) in tset for c in universe_cols])]
                            _p = _arr[np.array([int(c) in pset for c in universe_cols])]
                            _t = _t[np.isfinite(_t)]
                            _p = _p[np.isfinite(_p)]
                            if len(_t) >= 3 and len(_p) >= 3:
                                _sd = float(np.sqrt((np.var(_t, ddof=1) + np.var(_p, ddof=1)) / 2.0))
                                if _sd > 0:
                                    _smd = float(abs(np.mean(_t) - np.mean(_p)) / _sd)
                                    matched_stats_accum[f"smd_sum_{_vname}"] = float(
                                        matched_stats_accum.get(f"smd_sum_{_vname}", 0.0)
                                    ) + _smd
                                    matched_stats_accum[f"smd_max_{_vname}"] = max(
                                        float(matched_stats_accum.get(f"smd_max_{_vname}", 0.0)), _smd
                                    )
                                    matched_stats_accum[f"smd_n_{_vname}"] = int(
                                        matched_stats_accum.get(f"smd_n_{_vname}", 0)
                                    ) + 1
                    n_sel = len(sel_cols)
                    if n_sel:
                        w = min(config.max_weight, (1.0 - config.cash_buffer) / n_sel)
                        sel_weights = np.full(n_sel, w, dtype=np.float64)
                        for rank_i, c in enumerate(sel_cols, start=1):
                            c_int = int(c)
                            selection_info[c_int] = (float(w), None, rank_i)
                            sel_signal_rows.append(
                                {
                                    "date": plan.signal_date,
                                    "execution_date": plan.date,
                                    "symbol": symbols[c_int],
                                    "factor": None,
                                    "factor_value": None,
                                    "rank": rank_i,
                                    "selected": True,
                                    "target_weight": float(w),
                                    "candidates": candidates_plan,
                                    "eligible": eligible_plan,
                                    "selected_count": n_sel,
                                }
                            )
                    else:
                        sel_weights = np.array([], dtype=np.float64)
        elif spec.selection_mode == "equal_weight_all":
            eligible_plan = int(allowed.sum())
            sel_cols = universe_cols[allowed]
            if config.max_positions > 0:
                sel_cols = sel_cols[: config.max_positions]
            n_sel = len(sel_cols)
            if n_sel:
                w = min(config.max_weight, (1.0 - config.cash_buffer) / n_sel)
                sel_weights = np.full(n_sel, w, dtype=np.float64)
                for rank_i, c in enumerate(sel_cols, start=1):
                    c_int = int(c)
                    selection_info[c_int] = (float(w), None, rank_i)
                    sel_signal_rows.append(
                        {
                            "date": plan.signal_date,
                            "execution_date": plan.date,
                            "symbol": symbols[c_int],
                            "factor": None,
                            "factor_value": None,
                            "rank": rank_i,
                            "selected": True,
                            "target_weight": float(w),
                            "candidates": candidates_plan,
                            "eligible": eligible_plan,
                            "selected_count": n_sel,
                        }
                    )
            else:
                sel_weights = np.array([], dtype=np.float64)
        elif spec.selection_mode == "weight_panel":
            eligible_plan = int(allowed.sum())
            wmap = target_weights_by_date.get(plan.signal_date, {})
            if candidates_plan and wmap:
                cand_cols = universe_cols[allowed]
                keep_cols = []
                keep_w = []
                for c in cand_cols:
                    sym = symbols[int(c)]
                    if sym in wmap and wmap[sym] > 0:
                        keep_cols.append(int(c))
                        keep_w.append(float(wmap[sym]))
                if keep_cols:
                    order = sorted(range(len(keep_cols)), key=lambda i: (-keep_w[i], keep_cols[i]))
                    sel_cols = np.asarray([keep_cols[i] for i in order], dtype=np.int64)
                    sel_weights = np.asarray([keep_w[i] for i in order], dtype=np.float64)
                    n_sel = len(sel_cols)
                    for rank_i, (c, w) in enumerate(
                        zip(sel_cols, sel_weights, strict=True), start=1
                    ):
                        c_int = int(c)
                        selection_info[c_int] = (float(w), None, rank_i)
                        sel_signal_rows.append(
                            {
                                "date": plan.signal_date,
                                "execution_date": plan.date,
                                "symbol": symbols[c_int],
                                "factor": None,
                                "factor_value": None,
                                "rank": rank_i,
                                "selected": True,
                                "target_weight": float(w),
                                "candidates": candidates_plan,
                                "eligible": eligible_plan,
                                "selected_count": n_sel,
                            }
                        )
            else:
                sel_weights = np.array([], dtype=np.float64)
        else:  # custom_weights
            eligible_plan = int(
                sum(1 for c in universe_cols[allowed] if int(c) in custom_weight_by_col)
            )
            cand_cols = np.array(
                sorted(int(c) for c in universe_cols[allowed] if int(c) in custom_weight_by_col),
                dtype=np.int64,
            )
            cand_order = sorted(
                range(len(cand_cols)),
                key=lambda i: (-custom_weight_by_col[int(cand_cols[i])], int(cand_cols[i])),
            )
            if config.max_positions > 0:
                cand_order = cand_order[: config.max_positions]
            if cand_order:
                sel_cols = cand_cols[cand_order]
                sel_weights = np.array(
                    [custom_weight_by_col[int(c)] for c in sel_cols], dtype=np.float64
                )
            n_sel = len(sel_cols)
            for rank_i, c in enumerate(sel_cols, start=1):
                c_int = int(c)
                w = float(custom_weight_by_col[c_int])
                selection_info[c_int] = (w, None, rank_i)
                sel_signal_rows.append(
                    {
                        "date": plan.signal_date,
                        "execution_date": plan.date,
                        "symbol": symbols[c_int],
                        "factor": None,
                        "factor_value": None,
                        "rank": rank_i,
                        "selected": True,
                        "target_weight": w,
                        "candidates": candidates_plan,
                        "eligible": eligible_plan,
                        "selected_count": n_sel,
                    }
                )

        # Minimum-holdings guard: skip the rebalance (keep current positions) when
        # fewer eligible/selected names exist than the configured minimum.
        if (
            not plan.skipped
            and config.min_positions > 0
            and len(sel_cols) < config.min_positions
        ):
            plan.skipped = True
            plan.skip_reason = "min_positions_not_met"
            sel_cols = np.array([], dtype=np.int64)
            sel_weights = np.array([], dtype=np.float64)
            selection_info = {}
        elif not plan.skipped:
            signal_rows.extend(sel_signal_rows)
        # Benchmark candidates: base eligible universe (optionally risk-filtered).
        if snap is not None and len(snap.get("cols", [])) and len(universe_cols):
            bench_candidates = (
                universe_cols[allowed]
                if config.apply_risk_filters_to_benchmark
                else universe_cols
            )
        else:
            bench_candidates = np.array([], dtype=np.int64)
        plan.target_cols = sel_cols
        plan.target_weights = sel_weights
        plan.selection_info = selection_info
        plan.bench_candidates = bench_candidates
        plan.selection_stats = {
            "candidates": int(candidates_plan),
            "eligible": int(eligible_plan),
            "selected": int(len(sel_cols)),
            "risk_excluded": int(plan.risk_excluded),
            "risk_pool": int(candidates_plan),
            "st_excluded_true": int(st_excluded_true_plan),
            "st_excluded_unknown": int(st_excluded_unknown_plan),
            "benchmark_eligible": int(len(bench_candidates)),
            "skipped_min_positions": 1 if plan.skip_reason == "min_positions_not_met" else 0,
            "buy_and_hold_hold": 1 if plan.hold_only else 0,
        }
        selection_candidates_total += candidates_plan
        eligible_total += eligible_plan
        selected_total += len(sel_cols)
        benchmark_eligible_total += len(bench_candidates)
        st_excluded_true_total += st_excluded_true_plan
        st_excluded_unknown_total += st_excluded_unknown_plan
        if plan.skip_reason == "min_positions_not_met":
            rebalances_skipped += 1
    plans_by_row = {p.row: p for p in plans}
    risk_filter_info = {
        "enabled": bool(filters_active),
        "rebalances": int(risk_rebalances),
        "pool_total": int(risk_pool_total),
        "pool_after_filters": int(risk_pool_after),
        "excluded_total": int(sum(risk_filter_totals.values())),
        "excluded_by_reason": dict(sorted(risk_filter_totals.items())),
        "rules": {
            "exclude_reversal_top_n": config.filter_exclude_reversal_top_n,
            "exclude_reversal_top_pct": config.filter_exclude_reversal_top_pct,
            "exclude_low_liquidity_pct": config.filter_exclude_low_liquidity_pct,
            "exclude_high_volatility_pct": config.filter_exclude_high_volatility_pct,
            "exclude_recent_gap_days": config.filter_exclude_recent_gap_days,
            "exclude_recent_resume_gap": config.filter_exclude_recent_resume_gap,
            "exclude_recent_resume_lookback": config.filter_exclude_recent_resume_lookback,
            "exclude_decline_pct": config.filter_exclude_decline_pct,
            "exclude_price_below": config.filter_exclude_price_below,
            "exclude_long_suspension_run": config.filter_exclude_long_suspension_run,
            "exclude_long_suspension_lookback": config.filter_exclude_long_suspension_lookback,
            "exclude_st_unknown": config.filter_exclude_st_unknown,
            "st_data_source": config.st_data_source,
            "apply_to_benchmark": config.apply_risk_filters_to_benchmark,
        },
        "note": (
            "Risk filters are point-in-time only (signal-date close/amount, trailing bar "
            "presence, backward-looking reversal_20/volatility_20). Cross-sectional top-N / "
            "percentile exclusions are computed on the base eligible universe at each signal "
            "date; future delisting/ST status is never used for selection."
        ),
    }
    timings["selection"] = round(time.perf_counter() - t0, 4)

    # -------------------------------------------------------- dense matrices
    t0 = time.perf_counter()
    mkey = (
        universe_sig,
        window[0],
        window[-1],
        n_days,
        symbols[0] if symbols else "",
        symbols[-1] if symbols else "",
        n_syms,
        int(prepared.height),
    )
    if dense_cache is not None and mkey in dense_cache:
        cached = dense_cache[mkey]
        close_mat = cached["close"]
        open_mat = cached["open"]
        volume_mat = cached["volume"]
        valid_mat = cached["valid"]
        tradable_mat = cached["tradable"]
        amount_mat = cached.get("amount")
        adj_close_mat = cached.get("adj_close")
        if amount_mat is None:
            date_map = pl.DataFrame({"date": window, "row": np.arange(n_days, dtype=np.int64)})
            wdf = (
                prepared.filter(pl.col("date").is_in(window))
                .join(date_map, on="date", how="inner")
                .join(sym_map, on="symbol", how="inner")
            )
            ri = wdf["row"].to_numpy().astype(np.int64)
            ci = wdf["col"].to_numpy().astype(np.int64)
            amount_mat = np.zeros((n_days, n_syms), dtype=np.float64)
            amount_mat[ri, ci] = wdf["amount"].to_numpy().astype(np.float64)
            adj_close_mat = np.full((n_days, n_syms), np.nan, dtype=np.float64)
            adj_close_mat[ri, ci] = wdf["adj_close"].to_numpy().astype(np.float64)
            cached["amount"] = amount_mat
            cached["adj_close"] = adj_close_mat
    else:
        date_map = pl.DataFrame({"date": window, "row": np.arange(n_days, dtype=np.int64)})
        win_df = (
            prepared.filter(pl.col("date").is_in(window))
            .join(date_map, on="date", how="inner")
            .join(sym_map, on="symbol", how="inner")
        )
        rows_idx = win_df["row"].to_numpy().astype(np.int64)
        cols_idx = win_df["col"].to_numpy().astype(np.int64)
        close_mat = np.full((n_days, n_syms), np.nan, dtype=np.float64)
        open_mat = np.full((n_days, n_syms), np.nan, dtype=np.float64)
        volume_mat = np.zeros((n_days, n_syms), dtype=np.float64)
        valid_mat = np.zeros((n_days, n_syms), dtype=bool)
        tradable_mat = np.zeros((n_days, n_syms), dtype=bool)
        close_mat[rows_idx, cols_idx] = win_df["close"].to_numpy().astype(np.float64)
        open_mat[rows_idx, cols_idx] = win_df["open"].to_numpy().astype(np.float64)
        volume_mat[rows_idx, cols_idx] = win_df["volume"].to_numpy().astype(np.float64)
        amount_mat = np.zeros((n_days, n_syms), dtype=np.float64)
        amount_mat[rows_idx, cols_idx] = win_df["amount"].to_numpy().astype(np.float64)
        adj_close_mat = np.full((n_days, n_syms), np.nan, dtype=np.float64)
        adj_close_mat[rows_idx, cols_idx] = win_df["adj_close"].to_numpy().astype(np.float64)
        valid_mat[rows_idx, cols_idx] = True
        tradable_mat[rows_idx, cols_idx] = win_df["tradable"].to_numpy().astype(bool)
        if dense_cache is not None:
            dense_cache[mkey] = {
                "close": close_mat,
                "open": open_mat,
                "volume": volume_mat,
                "amount": amount_mat,
                "adj_close": adj_close_mat,
                "valid": valid_mat,
                "tradable": tradable_mat,
            }
    timings["matrices"] = round(time.perf_counter() - t0, 4)

    index_nav, index_dd, index_info = _prepare_index_benchmark(index_bars, config, window, notes)
    index_available = bool(index_info.get("available"))

    # ------------------------------------------------------ portfolio states
    initial = float(config.initial_capital)
    cost_model = CostModel(
        commission_rate=config.commission_rate,
        min_commission=config.min_commission,
        stamp_duty_mode=config.stamp_duty_mode,
        stamp_duty_rate=config.stamp_duty_rate,
        transfer_fee_mode=config.transfer_fee_mode,
        transfer_fee_rate=config.transfer_fee_rate,
        slippage_mode=config.slippage_mode,
        slippage_bps=config.slippage_bps,
        slippage_fixed=config.slippage_fixed,
        cost_multiplier=config.cost_multiplier,
    )
    broker = Broker(cost_model=cost_model, lot_size=config.lot_size, t_plus_one=config.t_plus_one)
    div_tax = config.dividend_tax_rate
    limit_model = config.limit_price_model if config.enforce_limit_status else "off"
    settlement_haircut: float | None = None
    if config.delisted_policy == "settle_last_close":
        settlement_haircut = float(config.delisted_haircut)
    elif config.delisted_policy == "zero_write_off":
        settlement_haircut = 1.0
    delisted_haircut = (
        float(config.delisted_haircut) if config.delisted_policy == "haircut" else 0.0
    )

    strategy_shares = np.zeros(n_syms, dtype=np.int64)
    strategy_sellable = np.zeros(n_syms, dtype=np.int64)
    strategy_cost_basis = np.zeros(n_syms, dtype=np.float64)
    strategy_cash = float(initial)
    strategy_receivable = 0.0
    strategy_realized_cum = 0.0
    strategy_peak = float(initial)
    pending_strategy: list[tuple[dt.date, int, str, str, float]] = []
    bench_shares = np.zeros(n_syms, dtype=np.float64)
    bench_cash = float(initial)
    bench_receivable = 0.0
    bench_peak = float(initial)
    pending_bench: list[tuple[dt.date, int, str, str, float]] = []
    last_close = np.full(n_syms, np.nan, dtype=np.float64)
    last_volume = np.zeros(n_syms, dtype=np.float64)  # volume known BEFORE today's open
    target_weights_now = np.zeros(n_syms, dtype=np.float64)
    missing_streak = np.zeros(n_syms, dtype=np.int64)
    # Seed the prior-close / prior-volume state from warm-up bars strictly before
    # the window (information available before the first window open).
    pre_window = (
        prepared.filter(pl.col("date") < pl.lit(window[0], dtype=pl.Date))
        .sort("symbol", "date")
        .unique(subset=["symbol"], keep="last")
        .join(sym_map, on="symbol", how="inner")
    )
    if pre_window.height:
        pre_cols = pre_window["col"].to_numpy().astype(np.int64)
        last_close[pre_cols] = pre_window["close"].to_numpy().astype(np.float64)
        last_volume[pre_cols] = pre_window["volume"].to_numpy().astype(np.float64)

    trades: list[dict[str, Any]] = []
    orders: list[dict[str, Any]] = []
    positions: list[dict[str, Any]] = []
    ca_log: list[dict[str, Any]] = []
    daily_rows: list[dict[str, Any]] = []

    limit_counters = {
        "checked": 0,
        "unknown": 0,
        "theoretical_st_unknown_orders": 0,
    }
    rejection_counters = {
        "rejected": 0,
        "limit_up": 0,
        "limit_down": 0,
        "unknown_limit": 0,
    }
    cash_constrained_orders = 0
    min_commission_orders = 0
    min_commission_extra_cost = 0.0
    liquidity_reduced_orders = 0
    liquidity_rejected_orders = 0
    lot_rounding_gap_total = 0.0
    rebalance_equity_total = 0.0
    bench_rebalances = 0
    strategy_rebalances = 0
    order_counter = 0
    # ---- Phase 3.2 execution-realism state ---------------------------------
    split_n = int(str(config.execution_schedule).split("_")[1]) if str(config.execution_schedule).startswith("split_") else 0
    pending_split: dict[str, Any] | None = None
    min_hold_entry_row = np.full(n_syms, -10**9, dtype=np.int64)
    min_hold_protected_orders = 0
    buffer_active_rebalances = 0
    split_superseded_count = 0
    split_expired_residual_orders = 0
    split_expired_residual_notional = 0.0
    exec_stats: dict[str, float] = {
        "impact_cost_total": 0.0,
        "adv_ratio_sum": 0.0,
        "adv_ratio_count": 0.0,
        "adv_cap_reduced_orders": 0,
        "adv_cap_rejected_orders": 0,
        "conservative_capped_orders": 0,
    }
    need_adv = (
        config.fill_model == "adv20_amount_cap"
        or config.conservative_open
        or (config.impact_model == "sqrt" and config.impact_y > 0)
    )
    adv20_mat: np.ndarray | None = None
    sigma20_mat: np.ndarray | None = None
    if need_adv:
        # Include warm-up bars before the window so ADV20 / sigma are known from
        # the very first window day (strictly prior trading days; no look-ahead).
        _cal_map = pl.DataFrame(
            {"date": cal_dates, "crow": np.arange(len(cal_dates), dtype=np.int64)}
        )
        _ext = (
            prepared.filter(pl.col("date").is_in(cal_dates))
            .join(_cal_map, on="date", how="inner")
            .join(sym_map, on="symbol", how="inner")
        )
        _eri = _ext["crow"].to_numpy().astype(np.int64)
        _eci = _ext["col"].to_numpy().astype(np.int64)
        _n_ext = len(cal_dates)
        _ext_amt = np.full((_n_ext, n_syms), np.nan, dtype=np.float64)
        _ext_adj = np.full((_n_ext, n_syms), np.nan, dtype=np.float64)
        _ext_ok = np.zeros((_n_ext, n_syms), dtype=bool)
        _ext_amt[_eri, _eci] = _ext["amount"].to_numpy().astype(np.float64)
        _ext_adj[_eri, _eci] = _ext["adj_close"].to_numpy().astype(np.float64)
        _ext_ok[_eri, _eci] = True
        # Trailing 20-trading-day average amount; missing/suspended days count
        # as zero turnover (conservative), never NaN just for a gap.
        _adv_full = _prev_rolling_amount_mean(
            np.where(_ext_ok, _ext_amt, np.nan), 20
        )
        _e_ret = np.full_like(_ext_adj, np.nan)
        if _n_ext > 1:
            with np.errstate(divide="ignore", invalid="ignore"):
                _e_ret[1:] = _ext_adj[1:] / _ext_adj[:-1] - 1.0
        _e_ret[~np.isfinite(_e_ret)] = np.nan
        _sig_full = _prev_rolling_std(
            _e_ret,
            int(config.impact_sigma_window),
            min_obs=min(5, int(config.impact_sigma_window)),
        )
        _cal_pos = {d: i for i, d in enumerate(cal_dates)}
        _w_rows = np.asarray([_cal_pos.get(d, -1) for d in window], dtype=np.int64)
        if (_w_rows >= 0).all():
            adv20_mat = _adv_full[_w_rows]
            sigma20_mat = _sig_full[_w_rows]
        else:
            adv20_mat = _adv_full[-n_days:]
            sigma20_mat = _sig_full[-n_days:]

    def _check_order_cfg(*args: Any, **kwargs: Any) -> str | None:
        kwargs.setdefault("conservative_open", bool(config.conservative_open))
        return _check_order(*args, **kwargs)

    def _impact_frac(row_i: int, col: int, shares: int, open_price: float, side: str) -> float:
        if config.impact_model != "sqrt" or config.impact_y <= 0 or shares <= 0:
            return 0.0
        if adv20_mat is None or sigma20_mat is None:
            return 0.0
        adv = float(adv20_mat[row_i, col])
        sig = float(sigma20_mat[row_i, col])
        if not (np.isfinite(adv) and adv > 0 and np.isfinite(sig) and sig >= 0):
            return 0.0
        if not (np.isfinite(open_price) and open_price > 0):
            return 0.0
        return float(config.impact_y * sig * math.sqrt((shares * open_price) / adv))

    def _record_adv_ratio(row_i: int, col: int, shares: int, open_price: float) -> None:
        if adv20_mat is None or shares <= 0 or not (np.isfinite(open_price) and open_price > 0):
            return
        adv = float(adv20_mat[row_i, col])
        if np.isfinite(adv) and adv > 0:
            exec_stats["adv_ratio_sum"] += (shares * open_price) / adv
            exec_stats["adv_ratio_count"] += 1.0

    def _liquidity_cap_qty(
        col: int, side: str, requested_qty: int, open_price: float, row_i: int
    ) -> tuple[int, str]:
        """Return (allowed_qty, status) for the configured participation model.

        ``open_full``: no size cap.  ``prev_volume_cap`` / ``conservative_open``:
        cap by prior-day volume x max_participation (opening-auction volume is
        unavailable, so full-day volume/amount is never treated as open
        capacity).  ``adv20_amount_cap``: cap by trailing 20-trading-day
        average amount x max_participation, known strictly before the open;
        missing/suspended days count as zero turnover in that average.  When
        both conservative_open and adv20_amount_cap are enabled, the tighter of
        the two caps applies.
        """
        mode = config.fill_model
        rule = lot_rules[col]
        caps: list[int] = []
        adv_cap: int | None = None
        if config.conservative_open or mode == "prev_volume_cap":
            # No opening-auction volume data exists: never treat full-day volume /
            # amount as open capacity; cap by prior-day volume only.
            caps.append(
                int(math.floor(float(last_volume[col]) * config.max_participation + 1e-9))
            )
        if mode == "open_full":
            if not config.conservative_open:
                return requested_qty, "ok"
        elif mode == "adv20_amount_cap":
            # Cap by trailing 20-trading-day average amount known strictly
            # before today's open.
            adv = float("nan") if adv20_mat is None else float(adv20_mat[row_i, col])
            if (
                not np.isfinite(adv)
                or adv <= 0
                or not np.isfinite(open_price)
                or open_price <= 0
            ):
                exec_stats["adv_cap_rejected_orders"] += 1.0
                return 0, "rejected"
            adv_cap = int(
                math.floor(float(config.max_participation) * adv / float(open_price) + 1e-9)
            )
            caps.append(adv_cap)
        elif mode != "prev_volume_cap":
            return requested_qty, "ok"
        if not caps:
            return requested_qty, "ok"
        cap = min(caps)
        if cap >= requested_qty:
            return requested_qty, "ok"
        if side == "SELL":
            allowed = rule.align_sell_reduce(cap) if cap > 0 else 0
        else:
            allowed = rule.align_buy(cap)
        if allowed <= 0:
            if adv_cap is not None and cap == adv_cap:
                exec_stats["adv_cap_rejected_orders"] += 1.0
            return 0, "rejected"
        if adv_cap is not None and cap == adv_cap:
            exec_stats["adv_cap_reduced_orders"] += 1.0
        if config.conservative_open:
            exec_stats["conservative_capped_orders"] += 1.0
        return allowed, "reduced"

    def add_order(
        *,
        date: dt.date,
        signal_date: dt.date | None,
        symbol: str,
        side: str,
        requested: int,
        filled: int,
        status: OrderStatus,
        reason: str | None = None,
        target_weight: float | None = None,
        signal_value: float | None = None,
        rank: int | None = None,
        factor: str | None = None,
        open_price: float | None = None,
        exec_price: float | None = None,
        notional: float = 0.0,
        commission: float = 0.0,
        stamp_duty: float = 0.0,
        transfer_fee: float = 0.0,
        slippage_cost: float = 0.0,
        cash_after: float | None = None,
        shares_after: int | None = None,
    ) -> dict[str, Any]:
        nonlocal order_counter
        order_counter += 1
        order = Order(
            order_id=f"ord_{order_counter:07d}",
            date=date,
            signal_date=signal_date,
            symbol=symbol,
            side=side,
            requested_shares=int(requested),
            filled_shares=int(filled),
            status=status.value,
            reason=str(reason) if reason is not None else None,
            target_weight=target_weight,
            signal_value=signal_value,
            rank=rank,
            factor=factor,
            open_price=open_price,
            exec_price=exec_price,
            notional=float(notional),
            commission=float(commission),
            stamp_duty=float(stamp_duty),
            transfer_fee=float(transfer_fee),
            slippage_cost=float(slippage_cost),
            cash_after=cash_after,
            shares_after=shares_after,
        )
        row = order.to_dict()
        orders.append(row)
        return row

    def reject_order(
        *,
        col: int,
        side: str,
        requested: int,
        reason: str,
        date: dt.date,
        signal_date: dt.date | None,
        symbol: str,
        info_tuple: tuple[float, float | None, int] | None,
        selected_weight_map: dict[int, float],
        open_price: float | None,
        factor: str | None,
        counters: dict[str, int],
    ) -> None:
        counters["rejected"] += 1
        if reason == "limit_up":
            counters["limit_up"] += 1
        elif reason == "limit_down":
            counters["limit_down"] += 1
        elif reason == "limit_status_unknown":
            counters["unknown_limit"] += 1
        tw = info_tuple[0] if info_tuple else selected_weight_map.get(col)
        sv = info_tuple[1] if info_tuple else None
        rk = info_tuple[2] if info_tuple else None
        add_order(
            date=date,
            signal_date=signal_date,
            symbol=symbol,
            side=side,
            requested=requested,
            filled=0,
            status=OrderStatus.REJECTED,
            reason=reason,
            target_weight=tw,
            signal_value=sv,
            rank=rk,
            factor=factor,
            open_price=open_price,
        )

    # ------------------------------------------------------------- simulation
    t0 = time.perf_counter()
    for row, d in enumerate(window):
        open_row = open_mat[row]
        close_row = close_mat[row]
        volume_row = volume_mat[row]
        valid_row = valid_mat[row]
        tradable_row = tradable_mat[row]
        d_ord = d.toordinal()
        trade_today: list[dict[str, Any]] = []
        traded_notional_day = 0.0
        strategy_div_day = 0.0
        bench_div_day = 0.0
        commission_day = stamp_day = transfer_day = slip_day = 0.0
        realized_delta_day = 0.0
        order_count_day = 0
        rej_before_day = rejection_counters["rejected"]

        # 1) T+1: all shares held at previous close become sellable today.
        strategy_sellable = strategy_shares.copy()

        # 2) Release dividend receivables whose pay date has arrived.
        if pending_strategy:
            still: list[tuple[dt.date, int, str, str, float]] = []
            for pay_date, col, sym, pname, amount in pending_strategy:
                if pay_date <= d:
                    strategy_cash += amount
                    strategy_receivable = max(0.0, strategy_receivable - amount)
                    strategy_div_day += amount
                    ca_log.append(
                        {
                            "date": d,
                            "symbol": sym,
                            "portfolio": "strategy",
                            "event_type": "dividend_payment",
                            "shares_before": float(strategy_shares[col]),
                            "cash_dividend_per_share": 0.0,
                            "bonus_shares_per_share": 0.0,
                            "transfer_shares_per_share": 0.0,
                            "gross_cash": 0.0,
                            "tax": 0.0,
                            "net_cash": float(amount),
                            "cash_credited": float(amount),
                            "receivable_added": 0.0,
                            "receivable_released": float(amount),
                            "shares_added": 0.0,
                            "shares_after": float(strategy_shares[col]),
                            "record_date": None,
                            "pay_date": pay_date,
                            "pay_date_assumed": False,
                        "source": "automatic",
                        "derived": False,
                        }
                    )
                else:
                    still.append((pay_date, col, sym, pname, amount))
            pending_strategy = still
        if pending_bench:
            still_b: list[tuple[dt.date, int, str, str, float]] = []
            for pay_date, col, sym, pname, amount in pending_bench:
                if pay_date <= d:
                    bench_cash += amount
                    bench_receivable = max(0.0, bench_receivable - amount)
                    bench_div_day += amount
                    ca_log.append(
                        {
                            "date": d,
                            "symbol": sym,
                            "portfolio": "equal_weight_benchmark",
                            "event_type": "dividend_payment",
                            "shares_before": float(bench_shares[col]),
                            "cash_dividend_per_share": 0.0,
                            "bonus_shares_per_share": 0.0,
                            "transfer_shares_per_share": 0.0,
                            "gross_cash": 0.0,
                            "tax": 0.0,
                            "net_cash": float(amount),
                            "cash_credited": float(amount),
                            "receivable_added": 0.0,
                            "receivable_released": float(amount),
                            "shares_added": 0.0,
                            "shares_after": float(bench_shares[col]),
                            "record_date": None,
                            "pay_date": pay_date,
                            "pay_date_assumed": False,
                        "source": "automatic",
                        "derived": False,
                        }
                    )
                else:
                    still_b.append((pay_date, col, sym, pname, amount))
            pending_bench = still_b

        # 3) Corporate actions on holdings at the previous close.
        for ev in ca_events_by_row.get(row, []):
            col = ev["col"]
            sym = ev["symbol"]
            cash_ps = ev["cash"]
            bonus_ps = ev["bonus"]
            transfer_ps = ev["transfer"]
            pay_date = ev["pay_date"]
            record_date = ev["record_date"]
            s_before = int(strategy_shares[col])
            if s_before > 0:
                gross, tax, net = dividend_amounts(s_before, cash_ps, div_tax)
                new_s = int(bonus_shares_after(s_before, bonus_ps, transfer_ps, integer=True))
                added = new_s - s_before
                strategy_shares[col] = new_s
                strategy_sellable[col] = min(new_s, int(strategy_sellable[col]) + added)
                deferred = net > 0 and pay_date is not None and pay_date > d
                cash_credited = 0.0
                rec_added = 0.0
                rec_released = 0.0
                pay_assumed = pay_date is None and cash_ps > 0
                if net > 0:
                    if deferred:
                        strategy_receivable += net
                        rec_added = net
                        pending_strategy.append((pay_date, col, sym, "strategy", net))  # type: ignore[arg-type]
                    else:
                        strategy_cash += net
                        strategy_div_day += net
                        cash_credited = net
                if cash_ps > 0 and added > 0:
                    ev_type = "dividend_and_bonus"
                elif cash_ps > 0:
                    ev_type = "dividend"
                elif added > 0:
                    ev_type = "bonus_shares"
                else:
                    ev_type = "noop"
                if ev_type != "noop":
                    ca_log.append(
                        {
                            "date": d,
                            "symbol": sym,
                            "portfolio": "strategy",
                            "event_type": ev_type,
                            "shares_before": float(s_before),
                            "cash_dividend_per_share": float(cash_ps),
                            "bonus_shares_per_share": float(bonus_ps),
                            "transfer_shares_per_share": float(transfer_ps),
                            "gross_cash": float(gross),
                            "tax": float(tax),
                            "net_cash": float(net),
                            "cash_credited": float(cash_credited),
                            "receivable_added": float(rec_added),
                            "receivable_released": float(rec_released),
                            "shares_added": float(added),
                            "shares_after": float(new_s),
                            "record_date": record_date,
                            "pay_date": pay_date,
                            "pay_date_assumed": bool(pay_assumed),
                            "source": str(ev.get("source") or "stock_dividends"),
                            "derived": bool(ev.get("derived", False)),
                        }
                    )
            b_before = float(bench_shares[col])
            if b_before > 0:
                gross, tax, net = dividend_amounts(b_before, cash_ps, div_tax)
                new_b = float(bonus_shares_after(b_before, bonus_ps, transfer_ps, integer=False))
                added = new_b - b_before
                bench_shares[col] = new_b
                deferred = net > 0 and pay_date is not None and pay_date > d
                cash_credited = 0.0
                rec_added = 0.0
                pay_assumed = pay_date is None and cash_ps > 0
                if net > 0:
                    if deferred:
                        bench_receivable += net
                        rec_added = net
                        pending_bench.append((pay_date, col, sym, "equal_weight_benchmark", net))  # type: ignore[arg-type]
                    else:
                        bench_cash += net
                        bench_div_day += net
                        cash_credited = net
                if cash_ps > 0 and added > 0:
                    ev_type = "dividend_and_bonus"
                elif cash_ps > 0:
                    ev_type = "dividend"
                elif added > 0:
                    ev_type = "bonus_shares"
                else:
                    ev_type = "noop"
                if ev_type != "noop":
                    ca_log.append(
                        {
                            "date": d,
                            "symbol": sym,
                            "portfolio": "equal_weight_benchmark",
                            "event_type": ev_type,
                            "shares_before": float(b_before),
                            "cash_dividend_per_share": float(cash_ps),
                            "bonus_shares_per_share": float(bonus_ps),
                            "transfer_shares_per_share": float(transfer_ps),
                            "gross_cash": float(gross),
                            "tax": float(tax),
                            "net_cash": float(net),
                            "cash_credited": float(cash_credited),
                            "receivable_added": float(rec_added),
                            "receivable_released": 0.0,
                            "shares_added": float(added),
                            "shares_after": float(new_b),
                            "record_date": record_date,
                            "pay_date": pay_date,
                            "pay_date_assumed": bool(pay_assumed),
                            "source": str(ev.get("source") or "stock_dividends"),
                            "derived": bool(ev.get("derived", False)),
                        }
                    )

        # 4) Rebalance execution at today's open.
        plan = plans_by_row.get(row)
        # ---- Phase 3.2 split execution (split_2/3/5): start/replace a pending plan
        if split_n > 0 and plan is not None and not plan.skipped:
            if pending_split is not None:
                split_superseded_count += 1
            _val_p = np.where(np.isfinite(open_row), open_row, last_close)
            _val_p = np.nan_to_num(_val_p, nan=0.0)
            _eq_p = strategy_cash + float(
                np.dot(strategy_shares.astype(np.float64), _val_p)
            )
            _targets: dict[int, int] = {}
            for _c_raw, _w_raw in zip(plan.target_cols, plan.target_weights, strict=True):
                _c = int(_c_raw)
                _op = float(open_row[_c]) if np.isfinite(open_row[_c]) else float("nan")
                if not np.isfinite(_op) or _op <= 0:
                    continue
                _rule = lot_rules[_c]
                _max_sh = int(math.floor(float(_w_raw) * _eq_p / _op + 1e-9))
                _targets[_c] = max(0, _rule.align_buy(_max_sh))
            pending_split = {
                "targets": _targets,
                "selection_info": plan.selection_info,
                "signal_date": plan.signal_date,
                "tranches_total": int(split_n),
                "tranches_done": 0,
                "last_row": -1,
                "selected_weight_map": {
                    int(c): float(w)
                    for c, w in zip(plan.target_cols, plan.target_weights, strict=True)
                },
            }
            strategy_rebalances += 1
            rebalance_equity_total += _eq_p

        if pending_split is not None and int(pending_split["last_row"]) != row:
            _ps = pending_split
            _sig_date = _ps["signal_date"]
            _targets = _ps["targets"]
            _info_map = _ps["selection_info"]
            _sel_w_map = _ps["selected_weight_map"]
            _left = max(1, int(_ps["tranches_total"]) - int(_ps["tranches_done"]))
            _exec_ord = d_ord
            _exec_list_pos = bisect.bisect_right(listing_calendar, d)
            _st_true = np.zeros(n_syms, dtype=bool)
            if st_intervals_by_col:
                for _ci, _intervals in st_intervals_by_col.items():
                    for _a, _b in _intervals:
                        if (_a <= _exec_ord <= _b) or (_a <= _sig_date.toordinal() <= _b):
                            _st_true[_ci] = True
                            break
            _ref_prices = np.where(np.isfinite(last_close), last_close, 0.0).astype(np.float64)
            for _ci, _vals_ca in ca_ref_by_row.get(row, {}).items():
                _prev = _ref_prices[_ci]
                if _prev > 0:
                    _ref_prices[_ci] = ex_rights_reference_price(
                        float(_prev),
                        cash_dividend_per_share=_vals_ca[0],
                        bonus_shares_per_share=_vals_ca[1],
                        transfer_shares_per_share=_vals_ca[2],
                    )
            # ---- split sells first
            _held = np.nonzero(strategy_shares > 0)[0]
            for _col in sorted(int(c) for c in _held):
                _current = int(strategy_shares[_col])
                _tgt = int(_targets.get(_col, 0))
                if _current <= _tgt:
                    continue
                _desired = _current - _tgt
                _tranche = int(math.ceil(_desired / _left))
                _rule = lot_rules[_col]
                if _tgt == 0 and _tranche >= _current:
                    _sell_qty = _current
                elif _tranche >= _desired:
                    _sell_qty = _desired if _tgt == 0 else min(_current, _rule.align_sell_reduce(_desired))
                else:
                    _sell_qty = min(_desired, _rule.align_sell_reduce(_tranche))
                if _sell_qty <= 0:
                    continue
                if config.min_hold_days > 0 and (row - int(min_hold_entry_row[_col])) < config.min_hold_days:
                    min_hold_protected_orders += 1
                    continue
                _info = _info_map.get(_col)
                _op = float(open_row[_col]) if np.isfinite(open_row[_col]) else float("nan")
                _requested = int(_sell_qty)
                _reason = _check_order_cfg(
                    _col, "SELL", row=row, exec_ord=_exec_ord, d=d, open_price=_op,
                    valid_bar=bool(valid_row[_col]), tradable=bool(tradable_row[_col]),
                    delist_ord_col=int(delist_ord[_col]), limit_model=limit_model,
                    universe_mode=config.universe_mode, covered_rows=covered_rows,
                    limit_up_by_row=limit_up_by_row, limit_down_by_row=limit_down_by_row,
                    ref_price=float(_ref_prices[_col]), symbol=symbols[_col],
                    board=board_kinds[_col], st_known_true=bool(_st_true[_col]),
                    st_unknown=bool(st_unknown_mask[_col]),
                    listing_days_exec=int(_exec_list_pos - list_pos[_col]),
                    limit_counters=limit_counters,
                )
                order_count_day += 1
                if _reason is not None:
                    reject_order(
                        col=_col, side="SELL", requested=_requested, reason=str(_reason),
                        date=d, signal_date=_sig_date, symbol=symbols[_col], info_tuple=_info,
                        selected_weight_map=_sel_w_map, open_price=_op if np.isfinite(_op) else None,
                        factor=config.factor or None, counters=rejection_counters,
                    )
                    continue
                _t1_reduced = False
                if config.t_plus_one and _sell_qty > int(strategy_sellable[_col]):
                    _t1_reduced = True
                    _sell_qty = int(strategy_sellable[_col])
                    if _sell_qty <= 0:
                        reject_order(
                            col=_col, side="SELL", requested=_requested,
                            reason=str(RejectionReason.T_PLUS_ONE), date=d, signal_date=_sig_date,
                            symbol=symbols[_col], info_tuple=_info, selected_weight_map=_sel_w_map,
                            open_price=_op, factor=config.factor or None, counters=rejection_counters,
                        )
                        continue
                _allowed, _cap_status = _liquidity_cap_qty(_col, "SELL", _sell_qty, _op, row)
                if _cap_status == "rejected":
                    reject_order(
                        col=_col, side="SELL", requested=_requested,
                        reason=str(RejectionReason.LIQUIDITY), date=d, signal_date=_sig_date,
                        symbol=symbols[_col], info_tuple=_info, selected_weight_map=_sel_w_map,
                        open_price=_op, factor=config.factor or None, counters=rejection_counters,
                    )
                    liquidity_rejected_orders += 1
                    continue
                _liq_reduced = _cap_status == "reduced"
                _sell_qty = _allowed
                _impact = _impact_frac(row, _col, _sell_qty, _op, "SELL") if np.isfinite(_op) else 0.0
                _fees = broker.fees(
                    date=d, side="SELL", open_price=_op, shares=_sell_qty, impact_frac=_impact
                )
                exec_stats["impact_cost_total"] += float(_fees.get("impact_cost", 0.0))
                _record_adv_ratio(row, _col, _sell_qty, _op)
                _commission = _fees["commission"]
                _stamp = _fees["stamp_duty"]
                _transfer = _fees["transfer_fee"]
                _notional = _fees["notional"]
                if _liq_reduced:
                    liquidity_reduced_orders += 1
                if config.min_commission > 0 and _notional * config.commission_rate < config.min_commission:
                    min_commission_orders += 1
                    min_commission_extra_cost += _commission - round(_notional * config.commission_rate, 2)
                _proceeds = _notional - _commission - _stamp - _transfer
                _basis_before = float(strategy_cost_basis[_col])
                _remaining_basis, _sold_basis, _realized = realized_pnl_on_sell(
                    _basis_before, _current, _sell_qty, _proceeds
                )
                strategy_cost_basis[_col] = _remaining_basis
                strategy_realized_cum += _realized
                realized_delta_day += _realized
                strategy_cash += _proceeds
                strategy_shares[_col] = _current - _sell_qty
                if int(strategy_shares[_col]) == 0:
                    min_hold_entry_row[_col] = -10**9
                strategy_sellable[_col] = max(0, int(strategy_sellable[_col]) - _sell_qty)
                traded_notional_day += _notional
                commission_day += _commission
                stamp_day += _stamp
                transfer_day += _transfer
                slip_day += _fees["slippage_cost"]
                _status = OrderStatus.FILLED if _sell_qty == _requested else OrderStatus.PARTIALLY_FILLED
                _partial_reason = (
                    str(RejectionReason.T_PLUS_ONE) if _t1_reduced
                    else (str(RejectionReason.LIQUIDITY) if _liq_reduced else None)
                )
                add_order(
                    date=d, signal_date=_sig_date, symbol=symbols[_col], side="SELL",
                    requested=_requested, filled=_sell_qty, status=_status, reason=_partial_reason,
                    target_weight=_info[0] if _info else 0.0,
                    signal_value=_info[1] if _info else None, rank=_info[2] if _info else None,
                    factor=config.factor or None, open_price=_op, exec_price=_fees["exec_price"],
                    notional=_notional, commission=_commission, stamp_duty=_stamp,
                    transfer_fee=_transfer, slippage_cost=_fees["slippage_cost"],
                    cash_after=strategy_cash, shares_after=int(strategy_shares[_col]),
                )
                trade_today.append(
                    {
                        "date": d, "signal_date": _sig_date, "symbol": symbols[_col], "side": "SELL",
                        "shares": int(_sell_qty), "open_price": float(_op),
                        "exec_price": float(_fees["exec_price"]), "notional": float(_notional),
                        "commission": float(_commission), "stamp_duty": float(_stamp),
                        "transfer_fee": float(_transfer), "slippage_cost": float(_fees["slippage_cost"]),
                        "cash_after": float(strategy_cash), "shares_after": int(strategy_shares[_col]),
                        "realized_pnl": float(_realized), "cost_basis_after": float(_remaining_basis),
                        "reason": "rebalance_exit" if _tgt == 0 else "rebalance_reduce",
                    }
                )
            # ---- split buys (weight desc, symbol asc)
            for _col in sorted(
                _targets.keys(), key=lambda c: (-float(_sel_w_map.get(int(c), 0.0)), int(c))
            ):
                _current = int(strategy_shares[_col])
                _tgt = int(_targets[_col])
                if _current >= _tgt:
                    continue
                _desired = _tgt - _current
                _tranche = int(math.ceil(_desired / _left))
                _rule = lot_rules[_col]
                _want = _desired if _tranche >= _desired else _tranche
                _buy_qty = _rule.align_buy(int(_want))
                if _buy_qty <= 0 or _buy_qty > _desired:
                    _buy_qty = _rule.align_buy(_desired)
                if _buy_qty <= 0:
                    continue
                _info = _info_map.get(_col)
                _op = float(open_row[_col]) if np.isfinite(open_row[_col]) else float("nan")
                _order_count_snapshot = _buy_qty
                _reason = _check_order_cfg(
                    _col, "BUY", row=row, exec_ord=_exec_ord, d=d, open_price=_op,
                    valid_bar=bool(valid_row[_col]), tradable=bool(tradable_row[_col]),
                    delist_ord_col=int(delist_ord[_col]), limit_model=limit_model,
                    universe_mode=config.universe_mode, covered_rows=covered_rows,
                    limit_up_by_row=limit_up_by_row, limit_down_by_row=limit_down_by_row,
                    ref_price=float(_ref_prices[_col]), symbol=symbols[_col],
                    board=board_kinds[_col], st_known_true=bool(_st_true[_col]),
                    st_unknown=bool(st_unknown_mask[_col]),
                    listing_days_exec=int(_exec_list_pos - list_pos[_col]),
                    limit_counters=limit_counters,
                )
                order_count_day += 1
                if _reason is not None:
                    reject_order(
                        col=_col, side="BUY", requested=_order_count_snapshot, reason=str(_reason),
                        date=d, signal_date=_sig_date, symbol=symbols[_col], info_tuple=_info,
                        selected_weight_map=_sel_w_map, open_price=_op if np.isfinite(_op) else None,
                        factor=config.factor or None, counters=rejection_counters,
                    )
                    continue
                _allowed, _cap_status = _liquidity_cap_qty(_col, "BUY", _buy_qty, _op, row)
                if _cap_status == "rejected":
                    reject_order(
                        col=_col, side="BUY", requested=_order_count_snapshot,
                        reason=str(RejectionReason.LIQUIDITY), date=d, signal_date=_sig_date,
                        symbol=symbols[_col], info_tuple=_info, selected_weight_map=_sel_w_map,
                        open_price=_op, factor=config.factor or None, counters=rejection_counters,
                    )
                    liquidity_rejected_orders += 1
                    continue
                _liq_reduced = _cap_status == "reduced"
                _buy_qty = _allowed
                _impact = _impact_frac(row, _col, _buy_qty, _op, "BUY") if np.isfinite(_op) else 0.0
                _exec_px = broker.execution_price(_op, "BUY", _impact)
                _affordable = broker.max_affordable_shares(
                    cash=strategy_cash, exec_price=_exec_px, rule=_rule, date=d
                )
                _cash_reduced = False
                if _affordable < _buy_qty:
                    if _affordable > 0:
                        cash_constrained_orders += 1
                    _buy_qty = _affordable
                    _cash_reduced = True
                    if _buy_qty > 0 and np.isfinite(_op):
                        _impact = _impact_frac(row, _col, _buy_qty, _op, "BUY")
                        _exec_px = broker.execution_price(_op, "BUY", _impact)
                        _aff2 = broker.max_affordable_shares(
                            cash=strategy_cash, exec_price=_exec_px, rule=_rule, date=d
                        )
                        if _aff2 < _buy_qty:
                            _buy_qty = _aff2
                if _buy_qty <= 0:
                    reject_order(
                        col=_col, side="BUY", requested=_order_count_snapshot,
                        reason=str(RejectionReason.INSUFFICIENT_CASH), date=d,
                        signal_date=_sig_date, symbol=symbols[_col], info_tuple=_info,
                        selected_weight_map=_sel_w_map, open_price=_op,
                        factor=config.factor or None, counters=rejection_counters,
                    )
                    continue
                _impact = _impact_frac(row, _col, _buy_qty, _op, "BUY") if np.isfinite(_op) else 0.0
                _fees = broker.fees(
                    date=d, side="BUY", open_price=_op, shares=_buy_qty, impact_frac=_impact
                )
                exec_stats["impact_cost_total"] += float(_fees.get("impact_cost", 0.0))
                _record_adv_ratio(row, _col, _buy_qty, _op)
                _commission = _fees["commission"]
                _transfer = _fees["transfer_fee"]
                _notional = _fees["notional"]
                if _liq_reduced:
                    liquidity_reduced_orders += 1
                if config.min_commission > 0 and _notional * config.commission_rate < config.min_commission:
                    min_commission_orders += 1
                    min_commission_extra_cost += _commission - round(_notional * config.commission_rate, 2)
                _cost = _notional + _commission + _transfer
                if _cost > strategy_cash + 1e-6:
                    raise BacktestError(
                        f"cash constraint violated on {d} for {symbols[_col]}: "
                        f"cost {_cost} > cash {strategy_cash}"
                    )
                _was_flat = int(strategy_shares[_col]) == 0
                strategy_cash -= _cost
                strategy_cost_basis[_col] = cost_basis_after_buy(
                    float(strategy_cost_basis[_col]), _notional, _commission, _transfer
                )
                strategy_shares[_col] += _buy_qty
                if _was_flat:
                    min_hold_entry_row[_col] = row
                if not config.t_plus_one:
                    strategy_sellable[_col] += _buy_qty
                traded_notional_day += _notional
                commission_day += _commission
                transfer_day += _transfer
                slip_day += _fees["slippage_cost"]
                _status = OrderStatus.FILLED if _buy_qty == _order_count_snapshot else OrderStatus.PARTIALLY_FILLED
                _partial_reason = (
                    str(RejectionReason.INSUFFICIENT_CASH_REDUCED) if _cash_reduced
                    else (str(RejectionReason.LIQUIDITY) if _liq_reduced else None)
                )
                add_order(
                    date=d, signal_date=_sig_date, symbol=symbols[_col], side="BUY",
                    requested=_order_count_snapshot, filled=_buy_qty, status=_status,
                    reason=_partial_reason,
                    target_weight=_info[0] if _info else None,
                    signal_value=_info[1] if _info else None, rank=_info[2] if _info else None,
                    factor=config.factor or None, open_price=_op, exec_price=_fees["exec_price"],
                    notional=_notional, commission=_commission, stamp_duty=0.0,
                    transfer_fee=_transfer, slippage_cost=_fees["slippage_cost"],
                    cash_after=strategy_cash, shares_after=int(strategy_shares[_col]),
                )
                trade_today.append(
                    {
                        "date": d, "signal_date": _sig_date, "symbol": symbols[_col], "side": "BUY",
                        "shares": int(_buy_qty), "open_price": float(_op),
                        "exec_price": float(_fees["exec_price"]), "notional": float(_notional),
                        "commission": float(_commission), "stamp_duty": 0.0,
                        "transfer_fee": float(_transfer), "slippage_cost": float(_fees["slippage_cost"]),
                        "cash_after": float(strategy_cash), "shares_after": int(strategy_shares[_col]),
                        "realized_pnl": 0.0, "cost_basis_after": float(strategy_cost_basis[_col]),
                        "reason": "rebalance_entry" if _was_flat else "rebalance_add",
                    }
                )
            _ps["last_row"] = row
            _ps["tranches_done"] = int(_ps["tranches_done"]) + 1
            if int(_ps["tranches_done"]) >= int(_ps["tranches_total"]):
                _all_cols = set(int(c) for c in _targets) | {
                    int(c) for c in np.nonzero(strategy_shares > 0)[0]
                }
                for _c in _all_cols:
                    _resid = int(_targets.get(_c, 0)) - int(strategy_shares[_c])
                    if _resid != 0:
                        _px = float(open_row[_c]) if np.isfinite(open_row[_c]) else float(last_close[_c])
                        if not np.isfinite(_px):
                            _px = 0.0
                        split_expired_residual_orders += 1
                        split_expired_residual_notional += abs(_resid) * _px
                pending_split = None

        if plan is not None:
            exec_ord = d_ord
            exec_list_pos = bisect.bisect_right(listing_calendar, d)
            st_true_mask = np.zeros(n_syms, dtype=bool)
            if st_intervals_by_col:
                for col_i, intervals in st_intervals_by_col.items():
                    for a, b in intervals:
                        if (a <= exec_ord <= b) or (a <= plan.signal_date.toordinal() <= b):
                            st_true_mask[col_i] = True
                            break
            # Theoretical limit reference prices: previous close adjusted for
            # today's ex-date corporate actions (or last valid close).
            ref_prices = np.where(np.isfinite(last_close), last_close, 0.0).astype(np.float64)
            for col_i, vals_ca in ca_ref_by_row.get(row, {}).items():
                prev = ref_prices[col_i]
                if prev > 0:
                    ref_prices[col_i] = ex_rights_reference_price(
                        float(prev),
                        cash_dividend_per_share=vals_ca[0],
                        bonus_shares_per_share=vals_ca[1],
                        transfer_shares_per_share=vals_ca[2],
                    )

            if not plan.skipped and split_n == 0:
                val_prices = np.where(np.isfinite(open_row), open_row, last_close)
                val_prices = np.nan_to_num(val_prices, nan=0.0)
                equity_open = strategy_cash + float(
                    np.dot(strategy_shares.astype(np.float64), val_prices)
                )
                sel_cols = plan.target_cols
                sel_weights = plan.target_weights
                if (
                    config.buffer_exit_rank > 0
                    and plan.ranked_cols is not None
                    and plan.ranked_allowed is not None
                    and len(plan.ranked_cols)
                ):
                    ranked = plan.ranked_cols[plan.ranked_allowed]
                    rank_pos = {int(c): i + 1 for i, c in enumerate(ranked)}
                    top_k = int(config.top_n) if config.top_n > 0 else len(ranked)
                    top_names = [int(c) for c in ranked[:top_k]]
                    held_now = np.nonzero(strategy_shares > 0)[0]
                    keep = [
                        int(c)
                        for c in held_now
                        if int(c) in rank_pos and rank_pos[int(c)] <= int(config.buffer_exit_rank)
                    ]
                    target_list = list(dict.fromkeys([*top_names, *keep]))
                    buffer_active_rebalances += 1
                    n_t = len(target_list)
                    if n_t:
                        w_b = min(
                            float(config.max_weight),
                            (1.0 - float(config.cash_buffer)) / float(n_t),
                        )
                        sel_cols = np.asarray(target_list, dtype=np.int64)
                        sel_weights = np.full(n_t, w_b, dtype=np.float64)
                    else:
                        sel_cols = np.array([], dtype=np.int64)
                        sel_weights = np.array([], dtype=np.float64)
                selected_weight_map: dict[int, float] = {
                    int(c): float(w) for c, w in zip(sel_cols, sel_weights, strict=True)
                }
                target_shares_map: dict[int, int] = {}

                for col_raw, w_raw in zip(sel_cols, sel_weights, strict=True):
                    col = int(col_raw)
                    w = float(w_raw)
                    info_tuple = plan.selection_info.get(col)
                    op = float(open_row[col]) if np.isfinite(open_row[col]) else float("nan")
                    if not np.isfinite(op) or op <= 0:
                        if int(strategy_shares[col]) == 0:
                            order_count_day += 1
                            reason = _check_order_cfg(
                                col,
                                "BUY",
                                row=row,
                                exec_ord=exec_ord,
                                d=d,
                                open_price=op,
                                valid_bar=bool(valid_row[col]),
                                tradable=bool(tradable_row[col]),
                                delist_ord_col=int(delist_ord[col]),
                                limit_model=limit_model,
                                universe_mode=config.universe_mode,
                                covered_rows=covered_rows,
                                limit_up_by_row=limit_up_by_row,
                                limit_down_by_row=limit_down_by_row,
                                ref_price=float(ref_prices[col]),
                                symbol=symbols[col],
                                board=board_kinds[col],
                                st_known_true=bool(st_true_mask[col]),
                                st_unknown=bool(st_unknown_mask[col]),
                                listing_days_exec=int(exec_list_pos - list_pos[col]),
                                limit_counters=limit_counters,
                            )
                            reject_order(
                                col=col,
                                side="BUY",
                                requested=0,
                                reason=str(reason or RejectionReason.MISSING_BAR),
                                date=d,
                                signal_date=plan.signal_date,
                                symbol=symbols[col],
                                info_tuple=info_tuple,
                                selected_weight_map=selected_weight_map,
                                open_price=None,
                                factor=config.factor or None,
                                counters=rejection_counters,
                            )
                        continue
                    target_value = w * equity_open
                    rule = lot_rules[col]
                    max_shares = int(math.floor(target_value / op + 1e-9))
                    target_shares = max(0, rule.align_buy(max_shares))
                    target_shares_map[col] = target_shares
                    lot_rounding_gap_total += max(0.0, target_value - target_shares * op)
                rebalance_equity_total += equity_open
                scale_turnover = 1.0
                if config.max_turnover_per_rebalance > 0 and equity_open > 0:
                    abs_diff_notional = 0.0
                    _cols_all = {int(c) for c in np.nonzero(strategy_shares > 0)[0]}
                    _cols_all.update(int(c) for c in target_shares_map)
                    for _c in _cols_all:
                        _op = (
                            float(open_row[_c])
                            if np.isfinite(open_row[_c])
                            else float(last_close[_c])
                        )
                        if not np.isfinite(_op) or _op <= 0:
                            continue
                        _tgt = int(target_shares_map.get(_c, 0))
                        abs_diff_notional += abs(_tgt - int(strategy_shares[_c])) * _op
                    one_way = abs_diff_notional / 2.0
                    cap_notional = float(config.max_turnover_per_rebalance) * equity_open
                    if one_way > cap_notional and one_way > 0:
                        scale_turnover = max(0.0, cap_notional / one_way)
                if scale_turnover < 1.0:
                    adjusted_targets: dict[int, int] = {}
                    for _c, _t in target_shares_map.items():
                        _cur = int(strategy_shares[_c])
                        _diff = int(_t) - _cur
                        if _diff > 0:
                            adjusted_targets[_c] = _cur + lot_rules[_c].align_buy(
                                int(math.floor(_diff * scale_turnover))
                            )
                        elif _diff < 0:
                            adjusted_targets[_c] = _cur - lot_rules[_c].align_sell_reduce(
                                int(math.floor(-_diff * scale_turnover))
                            )
                        else:
                            adjusted_targets[_c] = int(_t)
                    target_shares_map = adjusted_targets

                # ---- sells first (symbol order)
                held_cols = np.nonzero(strategy_shares > 0)[0]
                for col in sorted(int(c) for c in held_cols):
                    current = int(strategy_shares[col])
                    if col in selected_weight_map:
                        if col not in target_shares_map:
                            continue  # selected but no usable price today: hold
                        target = target_shares_map[col]
                    else:
                        target = 0
                    if current <= target:
                        continue
                    if target == 0:
                        if scale_turnover < 1.0:
                            sell_qty = min(
                                current,
                                lot_rules[col].align_sell_reduce(
                                    int(math.floor(current * scale_turnover))
                                ),
                            )
                        else:
                            sell_qty = current
                    else:
                        sell_qty = min(current, lot_rules[col].align_sell_reduce(current - target))
                    if sell_qty <= 0:
                        continue
                    if (
                        config.min_hold_days > 0
                        and (row - int(min_hold_entry_row[col])) < config.min_hold_days
                    ):
                        min_hold_protected_orders += 1
                        continue
                    info_tuple = plan.selection_info.get(col)
                    requested = sell_qty
                    reason = _check_order_cfg(
                        col,
                        "SELL",
                        row=row,
                        exec_ord=exec_ord,
                        d=d,
                        open_price=float(open_row[col]) if np.isfinite(open_row[col]) else float("nan"),
                        valid_bar=bool(valid_row[col]),
                        tradable=bool(tradable_row[col]),
                        delist_ord_col=int(delist_ord[col]),
                        limit_model=limit_model,
                        universe_mode=config.universe_mode,
                        covered_rows=covered_rows,
                        limit_up_by_row=limit_up_by_row,
                        limit_down_by_row=limit_down_by_row,
                        ref_price=float(ref_prices[col]),
                        symbol=symbols[col],
                        board=board_kinds[col],
                        st_known_true=bool(st_true_mask[col]),
                        st_unknown=bool(st_unknown_mask[col]),
                        listing_days_exec=int(exec_list_pos - list_pos[col]),
                        limit_counters=limit_counters,
                    )
                    order_count_day += 1
                    if reason is not None:
                        reject_order(
                            col=col,
                            side="SELL",
                            requested=requested,
                            reason=str(reason),
                            date=d,
                            signal_date=plan.signal_date,
                            symbol=symbols[col],
                            info_tuple=info_tuple,
                            selected_weight_map=selected_weight_map,
                            open_price=float(open_row[col]) if np.isfinite(open_row[col]) else None,
                            factor=config.factor or None,
                            counters=rejection_counters,
                        )
                        continue
                    t1_reduced = False
                    if config.t_plus_one and sell_qty > int(strategy_sellable[col]):
                        t1_reduced = True
                        sell_qty = int(strategy_sellable[col])
                        if sell_qty <= 0:
                            reject_order(
                                col=col,
                                side="SELL",
                                requested=requested,
                                reason=str(RejectionReason.T_PLUS_ONE),
                                date=d,
                                signal_date=plan.signal_date,
                                symbol=symbols[col],
                                info_tuple=info_tuple,
                                selected_weight_map=selected_weight_map,
                                open_price=float(open_row[col]),
                                factor=config.factor or None,
                                counters=rejection_counters,
                            )
                            continue
                    op = float(open_row[col])
                    allowed_qty, cap_status = _liquidity_cap_qty(
                        col, "SELL", sell_qty, op, row
                    )
                    liquidity_reduced = cap_status == "reduced"
                    if cap_status == "rejected":
                        reject_order(
                            col=col,
                            side="SELL",
                            requested=requested,
                            reason=str(RejectionReason.LIQUIDITY),
                            date=d,
                            signal_date=plan.signal_date,
                            symbol=symbols[col],
                            info_tuple=info_tuple,
                            selected_weight_map=selected_weight_map,
                            open_price=op,
                            factor=config.factor or None,
                            counters=rejection_counters,
                        )
                        liquidity_rejected_orders += 1
                        continue
                    sell_qty = allowed_qty
                    impact_frac = _impact_frac(row, col, sell_qty, op, "SELL") if np.isfinite(op) else 0.0
                    fees = broker.fees(
                        date=d, side="SELL", open_price=op, shares=sell_qty,
                        impact_frac=impact_frac,
                    )
                    exec_stats["impact_cost_total"] += float(fees.get("impact_cost", 0.0))
                    _record_adv_ratio(row, col, sell_qty, op)
                    commission = fees["commission"]
                    stamp = fees["stamp_duty"]
                    transfer = fees["transfer_fee"]
                    notional = fees["notional"]
                    if liquidity_reduced:
                        liquidity_reduced_orders += 1
                    if config.min_commission > 0 and notional * config.commission_rate < config.min_commission:
                        min_commission_orders += 1
                        min_commission_extra_cost += commission - round(
                            notional * config.commission_rate, 2
                        )
                    proceeds = notional - commission - stamp - transfer
                    shares_before = current
                    basis_before = float(strategy_cost_basis[col])
                    remaining_basis, sold_basis, realized = realized_pnl_on_sell(
                        basis_before, shares_before, sell_qty, proceeds
                    )
                    strategy_cost_basis[col] = remaining_basis
                    strategy_realized_cum += realized
                    realized_delta_day += realized
                    strategy_cash += proceeds
                    strategy_shares[col] = current - sell_qty
                    if int(strategy_shares[col]) == 0:
                        min_hold_entry_row[col] = -10**9
                    strategy_sellable[col] = max(0, int(strategy_sellable[col]) - sell_qty)
                    traded_notional_day += notional
                    commission_day += commission
                    stamp_day += stamp
                    transfer_day += transfer
                    slip_day += fees["slippage_cost"]
                    status = (
                        OrderStatus.FILLED
                        if sell_qty == requested
                        else OrderStatus.PARTIALLY_FILLED
                    )
                    partial_reason = (
                        str(RejectionReason.T_PLUS_ONE)
                        if t1_reduced
                        else (str(RejectionReason.LIQUIDITY) if liquidity_reduced else None)
                    )
                    add_order(
                        date=d,
                        signal_date=plan.signal_date,
                        symbol=symbols[col],
                        side="SELL",
                        requested=requested,
                        filled=sell_qty,
                        status=status,
                        reason=partial_reason,
                        target_weight=info_tuple[0] if info_tuple else 0.0,
                        signal_value=info_tuple[1] if info_tuple else None,
                        rank=info_tuple[2] if info_tuple else None,
                        factor=config.factor or None,
                        open_price=op,
                        exec_price=fees["exec_price"],
                        notional=notional,
                        commission=commission,
                        stamp_duty=stamp,
                        transfer_fee=transfer,
                        slippage_cost=fees["slippage_cost"],
                        cash_after=strategy_cash,
                        shares_after=int(strategy_shares[col]),
                    )
                    trade_today.append(
                        {
                            "date": d,
                            "signal_date": plan.signal_date,
                            "symbol": symbols[col],
                            "side": "SELL",
                            "shares": int(sell_qty),
                            "open_price": float(op),
                            "exec_price": float(fees["exec_price"]),
                            "notional": float(notional),
                            "commission": float(commission),
                            "stamp_duty": float(stamp),
                            "transfer_fee": float(transfer),
                            "slippage_cost": float(fees["slippage_cost"]),
                            "cash_after": float(strategy_cash),
                            "shares_after": int(strategy_shares[col]),
                            "realized_pnl": float(realized),
                            "cost_basis_after": float(remaining_basis),
                            "reason": "rebalance_exit" if target == 0 else "rebalance_reduce",
                        }
                    )

                # ---- buys (weight desc, symbol asc; cash constrained)
                buy_candidates: list[tuple[int, float, int]] = []
                for col_raw, w_raw in zip(sel_cols, sel_weights, strict=True):
                    col = int(col_raw)
                    w = float(w_raw)
                    if col not in target_shares_map:
                        continue
                    current = int(strategy_shares[col])
                    desired = target_shares_map[col] - current
                    if desired <= 0:
                        continue
                    buy_qty = lot_rules[col].align_buy(desired)
                    if buy_qty <= 0:
                        continue
                    buy_candidates.append((col, w, int(buy_qty)))
                buy_candidates.sort(key=lambda x: (-x[1], x[0]))
                for col, _w, buy_qty_requested in buy_candidates:
                    buy_qty = buy_qty_requested
                    info_tuple = plan.selection_info.get(col)
                    op = float(open_row[col]) if np.isfinite(open_row[col]) else float("nan")
                    order_count_day += 1
                    reason = _check_order_cfg(
                        col,
                        "BUY",
                        row=row,
                        exec_ord=exec_ord,
                        d=d,
                        open_price=op,
                        valid_bar=bool(valid_row[col]),
                        tradable=bool(tradable_row[col]),
                        delist_ord_col=int(delist_ord[col]),
                        limit_model=limit_model,
                        universe_mode=config.universe_mode,
                        covered_rows=covered_rows,
                        limit_up_by_row=limit_up_by_row,
                        limit_down_by_row=limit_down_by_row,
                        ref_price=float(ref_prices[col]),
                        symbol=symbols[col],
                        board=board_kinds[col],
                        st_known_true=bool(st_true_mask[col]),
                        st_unknown=bool(st_unknown_mask[col]),
                        listing_days_exec=int(exec_list_pos - list_pos[col]),
                        limit_counters=limit_counters,
                    )
                    if reason is not None:
                        reject_order(
                            col=col,
                            side="BUY",
                            requested=buy_qty,
                            reason=str(reason),
                            date=d,
                            signal_date=plan.signal_date,
                            symbol=symbols[col],
                            info_tuple=info_tuple,
                            selected_weight_map=selected_weight_map,
                            open_price=op if np.isfinite(op) else None,
                            factor=config.factor or None,
                            counters=rejection_counters,
                        )
                        continue
                    buy_rule = lot_rules[col]
                    allowed_qty, cap_status = _liquidity_cap_qty(
                        col, "BUY", buy_qty, op, row
                    )
                    if cap_status == "rejected":
                        reject_order(
                            col=col,
                            side="BUY",
                            requested=buy_qty_requested,
                            reason=str(RejectionReason.LIQUIDITY),
                            date=d,
                            signal_date=plan.signal_date,
                            symbol=symbols[col],
                            info_tuple=info_tuple,
                            selected_weight_map=selected_weight_map,
                            open_price=op,
                            factor=config.factor or None,
                            counters=rejection_counters,
                        )
                        liquidity_rejected_orders += 1
                        continue
                    liquidity_reduced = cap_status == "reduced"
                    buy_qty = allowed_qty
                    impact_frac = _impact_frac(row, col, buy_qty, op, "BUY") if np.isfinite(op) else 0.0
                    exec_price = broker.execution_price(op, "BUY", impact_frac)
                    affordable = broker.max_affordable_shares(
                        cash=strategy_cash, exec_price=exec_price, rule=buy_rule, date=d
                    )
                    cash_reduced = False
                    if affordable < buy_qty:
                        if affordable > 0:
                            cash_constrained_orders += 1
                        buy_qty = affordable
                        cash_reduced = True
                        # Recompute impact on the reduced order size; re-check affordability.
                        if buy_qty > 0 and np.isfinite(op):
                            impact_frac = _impact_frac(row, col, buy_qty, op, "BUY")
                            exec_price = broker.execution_price(op, "BUY", impact_frac)
                            affordable2 = broker.max_affordable_shares(
                                cash=strategy_cash, exec_price=exec_price, rule=buy_rule, date=d
                            )
                            if affordable2 < buy_qty:
                                buy_qty = affordable2
                    if buy_qty <= 0:
                        reject_order(
                            col=col,
                            side="BUY",
                            requested=buy_qty_requested,
                            reason=str(RejectionReason.INSUFFICIENT_CASH),
                            date=d,
                            signal_date=plan.signal_date,
                            symbol=symbols[col],
                            info_tuple=info_tuple,
                            selected_weight_map=selected_weight_map,
                            open_price=op,
                            factor=config.factor or None,
                            counters=rejection_counters,
                        )
                        continue
                    impact_frac = _impact_frac(row, col, buy_qty, op, "BUY") if np.isfinite(op) else 0.0
                    fees = broker.fees(
                        date=d, side="BUY", open_price=op, shares=buy_qty,
                        impact_frac=impact_frac,
                    )
                    exec_stats["impact_cost_total"] += float(fees.get("impact_cost", 0.0))
                    _record_adv_ratio(row, col, buy_qty, op)
                    commission = fees["commission"]
                    transfer = fees["transfer_fee"]
                    notional = fees["notional"]
                    if liquidity_reduced:
                        liquidity_reduced_orders += 1
                    if config.min_commission > 0 and notional * config.commission_rate < config.min_commission:
                        min_commission_orders += 1
                        min_commission_extra_cost += commission - round(
                            notional * config.commission_rate, 2
                        )
                    cost = notional + commission + transfer
                    if cost > strategy_cash + 1e-6:
                        raise BacktestError(
                            f"cash constraint violated on {d} for {symbols[col]}: "
                            f"cost {cost} > cash {strategy_cash}"
                        )
                    was_flat = int(strategy_shares[col]) == 0
                    strategy_cash -= cost
                    strategy_cost_basis[col] = cost_basis_after_buy(
                        float(strategy_cost_basis[col]), notional, commission, transfer
                    )
                    strategy_shares[col] += buy_qty
                    if was_flat:
                        min_hold_entry_row[col] = row
                    if not config.t_plus_one:
                        strategy_sellable[col] += buy_qty
                    traded_notional_day += notional
                    commission_day += commission
                    transfer_day += transfer
                    slip_day += fees["slippage_cost"]
                    status = (
                        OrderStatus.FILLED
                        if buy_qty == buy_qty_requested
                        else OrderStatus.PARTIALLY_FILLED
                    )
                    partial_reason = (
                        str(RejectionReason.INSUFFICIENT_CASH_REDUCED)
                        if cash_reduced
                        else (str(RejectionReason.LIQUIDITY) if liquidity_reduced else None)
                    )
                    add_order(
                        date=d,
                        signal_date=plan.signal_date,
                        symbol=symbols[col],
                        side="BUY",
                        requested=buy_qty_requested,
                        filled=buy_qty,
                        status=status,
                        reason=partial_reason,
                        target_weight=info_tuple[0] if info_tuple else None,
                        signal_value=info_tuple[1] if info_tuple else None,
                        rank=info_tuple[2] if info_tuple else None,
                        factor=config.factor or None,
                        open_price=op,
                        exec_price=fees["exec_price"],
                        notional=notional,
                        commission=commission,
                        stamp_duty=0.0,
                        transfer_fee=transfer,
                        slippage_cost=fees["slippage_cost"],
                        cash_after=strategy_cash,
                        shares_after=int(strategy_shares[col]),
                    )
                    trade_today.append(
                        {
                            "date": d,
                            "signal_date": plan.signal_date,
                            "symbol": symbols[col],
                            "side": "BUY",
                            "shares": int(buy_qty),
                            "open_price": float(op),
                            "exec_price": float(fees["exec_price"]),
                            "notional": float(notional),
                            "commission": float(commission),
                            "stamp_duty": 0.0,
                            "transfer_fee": float(transfer),
                            "slippage_cost": float(fees["slippage_cost"]),
                            "cash_after": float(strategy_cash),
                            "shares_after": int(strategy_shares[col]),
                            "realized_pnl": 0.0,
                            "cost_basis_after": float(strategy_cost_basis[col]),
                            "reason": "rebalance_entry" if was_flat else "rebalance_add",
                        }
                    )
                if strategy_cash < -1e-6:
                    raise BacktestError(f"cash constraint violated on {d}: cash {strategy_cash}")
                if strategy_cash < 0:
                    strategy_cash = 0.0
                target_weights_now[:] = 0.0
                for c, w in zip(sel_cols, sel_weights, strict=True):
                    target_weights_now[int(c)] = float(w)
                strategy_rebalances += 1

            # ---- equal-weight universe benchmark (gross, fractional shares)
            cand = plan.bench_candidates
            if len(cand):
                ok = (
                    valid_row[cand]
                    & tradable_row[cand]
                    & np.isfinite(open_row[cand])
                    & (open_row[cand] > 0)
                )
                tgt = cand[ok]
                if len(tgt):
                    val_prices_b = np.where(np.isfinite(open_row), open_row, last_close)
                    val_prices_b = np.nan_to_num(val_prices_b, nan=0.0)
                    if delisted_haircut > 0:
                        frozen_b = (delist_ord <= d_ord) & (~valid_row)
                        val_prices_b = np.where(
                            frozen_b, val_prices_b * (1.0 - delisted_haircut), val_prices_b
                        )
                    equity_b = bench_cash + float(np.dot(bench_shares, val_prices_b))
                    new_shares = np.zeros(n_syms, dtype=np.float64)
                    new_shares[tgt] = equity_b * (1.0 / len(tgt)) / open_row[tgt]
                    bench_shares = new_shares
                    bench_cash = 0.0
                    bench_rebalances += 1

        trades.extend(trade_today)

        # 5) Mark to market at today's close (last valid close carried forward).
        last_close[valid_row] = close_row[valid_row]
        last_volume[valid_row] = volume_row[valid_row]
        missing_streak = np.where(valid_row, 0, missing_streak + 1)
        marks = np.where(np.isfinite(last_close), last_close, 0.0)
        frozen_mask = (delist_ord <= d_ord) & (~valid_row) & (settlement_haircut is None)
        if delisted_haircut > 0:
            marks = np.where(frozen_mask, marks * (1.0 - delisted_haircut), marks)
        if config.stale_valuation_days > 0 and config.stale_haircut > 0:
            stale_mask = (
                (~valid_row)
                & (missing_streak >= config.stale_valuation_days)
                & (delist_ord > d_ord)
            )
            marks = np.where(stale_mask, marks * (1.0 - config.stale_haircut), marks)

        # Delisting settlement: on/after delist_date (end of day, at the last valid
        # close x (1 - haircut)) remove the position and credit the proceeds as cash.
        # This keeps capital recyclable and audits the delisting exit explicitly;
        # `frozen_last_close`/`haircut` remain available as legacy mark-only policies.
        if settlement_haircut is not None:
            settle_cols = np.nonzero((strategy_shares > 0) & (delist_ord <= d_ord))[0]
            for col in sorted(int(c) for c in settle_cols):
                sh = int(strategy_shares[col])
                price = float(marks[col])
                gross = sh * price
                proceeds = gross * (1.0 - settlement_haircut)
                basis = float(strategy_cost_basis[col])
                realized = proceeds - basis
                strategy_cash += proceeds
                strategy_realized_cum += realized
                realized_delta_day += realized
                strategy_shares[col] = 0
                strategy_sellable[col] = 0
                strategy_cost_basis[col] = 0.0
                ca_stats["delisted_settlements"] += 1
                ca_stats["delisted_settlement_proceeds"] += proceeds
                ca_stats["delisted_settlement_realized_pnl"] += realized
                ca_stats["strategy_delisted_settlements"] += 1
                ca_stats["strategy_delisted_settlement_proceeds"] += proceeds
                ca_stats["strategy_delisted_settlement_realized_pnl"] += realized
                ca_log.append(
                    {
                        "date": d,
                        "symbol": symbols[col],
                        "portfolio": "strategy",
                        "event_type": "delisted_settlement",
                        "shares_before": float(sh),
                        "cash_dividend_per_share": 0.0,
                        "bonus_shares_per_share": 0.0,
                        "transfer_shares_per_share": 0.0,
                        "gross_cash": float(gross),
                        "tax": float(gross - proceeds),
                        "net_cash": float(proceeds),
                        "cash_credited": float(proceeds),
                        "receivable_added": 0.0,
                        "receivable_released": 0.0,
                        "shares_added": float(-sh),
                        "shares_after": 0.0,
                        "record_date": None,
                        "pay_date": d,
                        "pay_date_assumed": False,
                        "source": "automatic",
                        "derived": False,
                    }
                )
            bench_settle = np.nonzero((bench_shares > 0) & (delist_ord <= d_ord))[0]
            for col in sorted(int(c) for c in bench_settle):
                sh_b = float(bench_shares[col])
                price = float(marks[col])
                gross = sh_b * price
                proceeds = gross * (1.0 - settlement_haircut)
                bench_cash += proceeds
                bench_shares[col] = 0.0
                ca_stats["benchmark_delisted_settlements"] += 1
                ca_stats["benchmark_delisted_settlement_proceeds"] += proceeds
                ca_log.append(
                    {
                        "date": d,
                        "symbol": symbols[col],
                        "portfolio": "equal_weight_benchmark",
                        "event_type": "delisted_settlement",
                        "shares_before": sh_b,
                        "cash_dividend_per_share": 0.0,
                        "bonus_shares_per_share": 0.0,
                        "transfer_shares_per_share": 0.0,
                        "gross_cash": float(gross),
                        "tax": float(gross - proceeds),
                        "net_cash": float(proceeds),
                        "cash_credited": float(proceeds),
                        "receivable_added": 0.0,
                        "receivable_released": 0.0,
                        "shares_added": float(-sh_b),
                        "shares_after": 0.0,
                        "record_date": None,
                        "pay_date": d,
                        "pay_date_assumed": False,
                        "source": "automatic",
                        "derived": False,
                    }
                )
        strat_pv = float(np.dot(strategy_shares.astype(np.float64), marks))
        strat_nav = strategy_cash + strat_pv + strategy_receivable
        bench_pv = float(np.dot(bench_shares, marks))
        bench_nav = bench_cash + bench_pv + bench_receivable
        try:
            check_account_identity(
                cash=strategy_cash,
                position_value=strat_pv,
                dividends_receivable=strategy_receivable,
                total_assets=strat_nav,
            )
        except ValueError as exc:
            raise BacktestError(f"account identity check failed on {d}: {exc}") from exc
        strategy_peak = max(strategy_peak, strat_nav)
        bench_peak = max(bench_peak, bench_nav)
        strat_dd = strat_nav / strategy_peak - 1.0 if strategy_peak > 0 else 0.0
        bench_dd = bench_nav / bench_peak - 1.0 if bench_peak > 0 else 0.0
        cost_basis_total = float(np.sum(strategy_cost_basis))
        unrealized = strat_pv - cost_basis_total
        n_positions = int(np.count_nonzero(strategy_shares > 0))
        rejected_today = rejection_counters["rejected"] - rej_before_day
        daily_rows.append(
            {
                "date": d,
                "nav": float(strat_nav),
                "total_assets": float(strat_nav),
                "drawdown": float(strat_dd),
                "cash": float(strategy_cash),
                "frozen_cash": 0.0,
                "dividends_receivable": float(strategy_receivable),
                "position_value": float(strat_pv),
                "position_weight": float(strat_pv / strat_nav) if strat_nav > 0 else 0.0,
                "cash_weight": float((strategy_cash + strategy_receivable) / strat_nav)
                if strat_nav > 0
                else 0.0,
                "n_positions": n_positions,
                "dividend_cash": float(strategy_div_day),
                "traded_notional": float(traded_notional_day),
                "trade_count": len(trade_today),
                "order_count": int(order_count_day),
                "rejected_order_count": int(rejected_today),
                "commission": float(commission_day),
                "stamp_duty": float(stamp_day),
                "transfer_fee": float(transfer_day),
                "slippage_cost": float(slip_day),
                "realized_pnl": float(strategy_realized_cum),
                "realized_pnl_daily": float(realized_delta_day),
                "unrealized_pnl": float(unrealized),
                "cost_basis": float(cost_basis_total),
                "benchmark_ew_nav": float(bench_nav),
                "benchmark_ew_drawdown": float(bench_dd),
                "benchmark_ew_cash": float(bench_cash),
                "benchmark_ew_dividends_receivable": float(bench_receivable),
                "benchmark_ew_position_value": float(bench_pv),
                "benchmark_ew_position_weight": float(bench_pv / bench_nav)
                if bench_nav > 0
                else 0.0,
                "benchmark_ew_dividend_cash": float(bench_div_day),
                "benchmark_index_nav": index_nav[row] if index_available else None,
                "benchmark_index_drawdown": index_dd[row] if index_available else None,
            }
        )

        if config.store_daily_positions:
            held = np.nonzero(strategy_shares > 0)[0]
            for col in sorted(int(c) for c in held):
                shares_i = int(strategy_shares[col])
                last_c = float(last_close[col]) if np.isfinite(last_close[col]) else 0.0
                mark_i = float(marks[col])
                mv = shares_i * mark_i
                basis = float(strategy_cost_basis[col])
                positions.append(
                    {
                        "date": d,
                        "symbol": symbols[col],
                        "shares": shares_i,
                        "sellable": int(strategy_sellable[col]),
                        "close": last_c,
                        "mark_price": mark_i,
                        "market_value": mv,
                        "cost_basis": basis,
                        "avg_cost": float(basis / shares_i) if shares_i > 0 else 0.0,
                        "unrealized_pnl": float(mv - basis),
                        "weight": float(mv / strat_nav) if strat_nav > 0 else 0.0,
                        "target_weight": float(target_weights_now[col]),
                        "delisted_frozen": bool(frozen_mask[col]),
                        "stale_days": int(missing_streak[col]),
                    }
                )

    timings["simulation"] = round(time.perf_counter() - t0, 4)

    # ------------------------------------------------------------- frames
    t0 = time.perf_counter()
    daily = pl.DataFrame(daily_rows, schema=DAILY_SCHEMA)
    trades_df = pl.DataFrame(trades, schema=TRADE_SCHEMA) if trades else _empty(TRADE_SCHEMA)
    orders_df = pl.DataFrame(orders, schema=ORDER_SCHEMA) if orders else _empty(ORDER_SCHEMA)
    rejected_df = (
        orders_df.filter(pl.col("status") == OrderStatus.REJECTED.value)
        if orders_df.height
        else _empty(ORDER_SCHEMA)
    )
    signals_df = (
        pl.DataFrame(signal_rows, schema=SIGNAL_SCHEMA)
        if signal_rows
        else _empty(SIGNAL_SCHEMA)
    )
    positions_df = (
        pl.DataFrame(positions, schema=POSITION_SCHEMA) if positions else _empty(POSITION_SCHEMA)
    )
    ca_df = (
        pl.DataFrame(ca_log, schema=CORPORATE_ACTION_SCHEMA)
        if ca_log
        else _empty(CORPORATE_ACTION_SCHEMA)
    )

    # ------------------------------------------------------------- metrics
    analyzer_metrics = compute_portfolio_metrics(
        daily,
        trades_df,
        nav_col="nav",
        drawdown_col="drawdown",
        dividend_col="dividend_cash",
        exposure_series=[int(n) > 0 for n in daily["n_positions"].to_list()],
        initial_capital=initial,
        risk_free_rate=config.risk_free_rate,
        with_trades=True,
        orders=orders_df,
        positions=positions_df,
        end_date=window[-1],
    )
    strategy_monthly = analyzer_metrics.pop("monthly_returns", {})
    avg_positions = float(sum(daily["n_positions"].to_list())) / n_days
    avg_pos_w = float(sum(daily["position_weight"].to_list())) / n_days
    avg_cash_w = float(sum(daily["cash_weight"].to_list())) / n_days
    rejected_by_reason = (
        dict(Counter(rejected_df["reason"].to_list())) if rejected_df.height else {}
    )
    analyzer_metrics.update(
        {
            "avg_position_count": round(avg_positions, 10),
            "max_positions": int(max(daily["n_positions"].to_list())) if n_days else 0,
            "avg_position_weight": round(avg_pos_w, 10),
            "avg_cash_weight": round(avg_cash_w, 10),
            "rejected_orders_by_reason": rejected_by_reason,
            "cash_constrained_orders": int(cash_constrained_orders),
            "cost_breakdown": {
                "commission": analyzer_metrics["total_commission"],
                "stamp_duty": analyzer_metrics["total_stamp_duty"],
                "transfer_fee": analyzer_metrics["total_transfer_fee"],
                "slippage_cost": analyzer_metrics["total_slippage_cost"],
                "total_fees": analyzer_metrics["total_fees"],
                "total_costs": analyzer_metrics["total_costs"],
                "dividends_received": analyzer_metrics["dividends_received"],
            },
        }
    )
    ew_metrics = compute_portfolio_metrics(
        daily,
        None,
        nav_col="benchmark_ew_nav",
        drawdown_col="benchmark_ew_drawdown",
        dividend_col="benchmark_ew_dividend_cash",
        exposure_series=[
            v is not None and float(v) > 0
            for v in daily["benchmark_ew_position_value"].to_list()
        ],
        initial_capital=initial,
        risk_free_rate=config.risk_free_rate,
        with_trades=False,
    )
    ew_monthly = ew_metrics.pop("monthly_returns", {})
    ew_metrics["note"] = (
        "Gross equal-weight universe benchmark: fractional shares, zero costs/slippage/lots, "
        "same eligible universe, rebalance schedule, corporate actions, dividend pay-date "
        "handling and delisting policy as the strategy; dividends are held as cash/receivable "
        "and reinvested at the next rebalance."
    )
    index_metrics: dict[str, Any] | None = None
    index_monthly: dict[str, Any] = {}
    if index_available:
        index_metrics = compute_portfolio_metrics(
            daily,
            None,
            nav_col="benchmark_index_nav",
            drawdown_col="benchmark_index_drawdown",
            dividend_col=None,
            exposure_series=[v is not None for v in daily["benchmark_index_nav"].to_list()],
            initial_capital=initial,
            risk_free_rate=config.risk_free_rate,
            with_trades=False,
        )
        index_monthly = index_metrics.pop("monthly_returns", {})
        index_metrics["note"] = (
            f"Broad index {config.benchmark_index} buy-and-hold price benchmark (price index only; "
            "no dividend component, gross of costs); entry at the first window open."
        )
    benchmark_metrics: dict[str, Any] = {"equal_weight": ew_metrics, "index": index_metrics}
    comparison: dict[str, Any] = {
        "equal_weight": {
            **comparison_metrics(analyzer_metrics, ew_metrics),
            "relative": compare_returns(
                daily, "benchmark_ew_nav", nav_col="nav", risk_free_rate=config.risk_free_rate
            ),
        },
        "index": (
            {
                **comparison_metrics(analyzer_metrics, index_metrics),
                "relative": compare_returns(
                    daily,
                    "benchmark_index_nav",
                    nav_col="nav",
                    risk_free_rate=config.risk_free_rate,
                ),
            }
            if index_metrics is not None
            else None
        ),
    }
    yearly_returns = compute_yearly_returns(
        daily,
        columns={
            "strategy": "nav",
            "equal_weight": "benchmark_ew_nav",
            "index": "benchmark_index_nav",
        },
        initial_capital=initial,
    )
    monthly_returns = {
        "strategy": strategy_monthly,
        "equal_weight": ew_monthly,
        "index": index_monthly,
    }

    # ---------------------------------------------------------- sample splits
    sample_metrics: dict[str, Any] = {}
    period_columns = {"strategy": "nav", "equal_weight": "benchmark_ew_nav"}
    if index_available:
        period_columns["index"] = "benchmark_index_nav"
    if config.in_sample_start and config.in_sample_end:
        sample_metrics["in_sample"] = compute_period_metrics(
            daily,
            trades_df,
            start=config.in_sample_start,
            end=config.in_sample_end,
            columns=period_columns,
            initial_capital=initial,
            risk_free_rate=config.risk_free_rate,
            orders=orders_df,
            positions=positions_df,
        )
        sample_metrics["in_sample"]["label"] = (
            f"in_sample {config.in_sample_start}..{config.in_sample_end}"
        )
    if config.out_of_sample_start and config.out_of_sample_end:
        sample_metrics["out_of_sample"] = compute_period_metrics(
            daily,
            trades_df,
            start=config.out_of_sample_start,
            end=config.out_of_sample_end,
            columns=period_columns,
            initial_capital=initial,
            risk_free_rate=config.risk_free_rate,
            orders=orders_df,
            positions=positions_df,
        )
        sample_metrics["out_of_sample"]["label"] = (
            f"out_of_sample {config.out_of_sample_start}..{config.out_of_sample_end}"
        )

    # ------------------------------------------------------ info & notes
    covered_list = sorted(covered_dates)
    limit_info = {
        "model": limit_model,
        "enforcement": "enabled" if config.enforce_limit_status else "disabled",
        "universe_mode": config.universe_mode,
        "rows_in_window": int(limit_rows_in_window),
        "covered_window_days": len(covered_list),
        "window_trading_days": n_days,
        "covered_first_date": str(covered_list[0]) if covered_list else None,
        "covered_last_date": str(covered_list[-1]) if covered_list else None,
        "covered_dates": [str(d) for d in covered_list[:60]],
        "orders_total_tradable_checked": int(limit_counters["checked"]),
        "orders_limit_unknown": int(limit_counters["unknown"]),
        "theoretical_st_unknown_orders": int(
            limit_counters["theoretical_st_unknown_orders"]
        ),
        "orders_blocked_limit_up": int(rejection_counters["limit_up"]),
        "orders_blocked_limit_down": int(rejection_counters["limit_down"]),
        "orders_rejected_limit_status_unknown": int(rejection_counters["unknown_limit"]),
    }
    if limit_model == "off":
        notes.append(
            "Limit-up/limit-down enforcement is off (model=off); limit status is unknown on every "
            "date and was not checked."
        )
    elif limit_model == "recorded":
        notes.append(
            "Limit-up/limit-down constraints used recorded limit_status pools only on "
            f"{len(covered_list)} of {n_days} window trading days "
            f"({limit_info['covered_first_date']}..{limit_info['covered_last_date']}); on all "
            "other dates limit status is UNKNOWN (unavailable), NOT verified clean. "
            f"Orders checked on covered dates: {limit_counters['checked']}; orders on uncovered "
            f"dates: {limit_counters['unknown']}; "
            + (
                f"strict mode rejected {rejection_counters['unknown_limit']} order(s) with unknown limit status."
                if config.universe_mode == "strict"
                else "research mode allowed those orders and records this caveat."
            )
        )
    else:
        notes.append(
            "Limit-up/limit-down constraints used the THEORETICAL price-limit model on every date "
            "(previous close / ex-rights reference, board band, detected ST status): "
            f"{limit_counters['checked']} tradable order attempts checked"
            + (
                f"; {limit_counters['theoretical_st_unknown_orders']} order(s) were on symbols with "
                "UNKNOWN ST status and used the board band (approximate)."
                if limit_counters["theoretical_st_unknown_orders"]
                else "."
            )
            + " Opening at the theoretical limit price is treated conservatively as unfillable for "
            "that side; this is a model, not observed limit-pool membership."
        )
    notes.append(
        "ST exclusion: "
        + (
            f"used {st_rows} recorded st_status interval(s) across {len(st_symbols_set)} symbol(s) "
            f"(exchange mix: {dict(sorted(st_symbols_by_exchange.items()))}); covered exchanges "
            f"for FALSE status: {sorted(st_covered_exchanges)} (legacy exchange-wide only; BaoStock "
            f"coverage is per symbol: {len(bao_covered)} covered); universe exchange mix: "
            f"{dict(sorted(uni_exchange_counts.items()))}. "
            "Shanghai/Beijing historical ST status is unavailable; unknown ST status is NOT "
            "treated as clean (research mode keeps them with caveat; strict mode excludes them). "
            f"ST-excluded candidates across rebalances: true={st_excluded_true_total}, "
            f"unknown={(st_excluded_unknown_total)}."
            if config.exclude_st
            else "ST exclusion is disabled; ST status is unknown/not checked for all symbols."
        )
    )
    if settlement_haircut is not None:
        delist_note = (
            f"Delisted holdings policy: {config.delisted_policy} — on/after a held symbol's "
            "delist_date the position is settled at the last available close (today's close if "
            f"a bar exists, else the carried last close) with a {settlement_haircut * 100:.1f}% "
            "haircut, the net proceeds are credited to cash and the exit is logged as a "
            "delisted_settlement corporate action; settled positions are removed so capital "
            f"can be reinvested ({ca_stats['delisted_settlements']} settlement(s), proceeds "
            f"{ca_stats['delisted_settlement_proceeds']:,.2f}, realized P&L "
            f"{ca_stats['delisted_settlement_realized_pnl']:,.2f} CNY)."
        )
    else:
        delist_note = (
            "Delisted holdings policy: "
            f"{config.delisted_policy}"
            + (
                f" (ongoing valuation haircut {delisted_haircut * 100:.1f}% applied once a held "
                "symbol's delist_date has passed and it has no valid bar that day; position is "
                "held forever and cannot be sold)"
                if delisted_haircut > 0
                else " (holdings marked at last available close forever, never traded again; "
                "no haircut — legacy mark-only policy)"
            )
        )
    notes.append(
        delist_note
        + " No new purchases on or after a symbol's delist_date. Universe includes delisted "
        "symbols from the reference delistings table. Haircut sensitivity is reported in "
        "docs/PHASE2_RESULTS.md."
    )
    if config.stale_valuation_days > 0:
        notes.append(
            f"Long-suspension valuation: after {config.stale_valuation_days} consecutive missing "
            f"trading days a held (non-delisted) symbol is marked at last_close x "
            f"(1 - {config.stale_haircut * 100:.1f}%); the mark is restored when a valid bar "
            "returns. This is a configurable, auditable approximation, not a settlement event."
        )
    notes.append(
        "Corporate actions: cash dividends are credited from ex-date holdings at the previous "
        "close; when pay_date is known and later than ex-date the net dividend is held as "
        f"dividends_receivable and becomes spendable only on/after pay_date "
        f"({ca_stats['pay_date_deferred']} deferred event(s)); when pay_date is unavailable "
        f"({ca_stats['pay_date_unknown_assumed_ex_date']} event(s)) cash is credited on ex-date "
        "as a documented approximation. Bonus/transfer shares are added on ex-date; fractional "
        "shares are floored for the strategy and kept fractional for the gross benchmark. "
        "Events are reconciled against adj_factors: "
        f"{ca_resolution_stats.get('rows_from_dividend_table', 0)} row(s) from stock_dividends, "
        f"{ca_resolution_stats.get('derived_from_factor', 0)} derived from adj-factor ratio "
        "(missing stock_dividends record), "
        f"{ca_resolution_stats.get('reconciled_from_factor', 0)} reconciled to adj-factor ratio "
        "(row disagreed with the factor jump), "
        f"{ca_resolution_stats.get('ignored_non_adjusting_share_rows', 0)} non-adjusting share "
        "row(s) ignored (no adj-factor change), "
        f"{ca_resolution_stats.get('cash_only_without_factor_change', 0)} cash-only row(s) "
        "applied without a factor change. Derived events use transfer = factor_ratio - 1 "
        "(cash = 0), which preserves total return on the ex-date exactly; the cash/share split "
        "for those events is an approximation."
    )
    notes.append(
        "Daily account fields: cash = immediately available cash; frozen_cash = 0 because every "
        "order is attempted/rejected/filled at the next open with no resting orders; "
        "dividends_receivable = declared cash dividends not yet on their pay date; total_assets "
        "= cash + position_value + dividends_receivable (no liabilities / no leverage); "
        "realized_pnl is cumulative and realized_pnl_daily is the day's realized P&L."
    )
    notes.append(
        "Equal-weight universe benchmark is gross of transaction costs and lot constraints "
        "(fractional shares) over the same eligible universe, rebalance schedule, corporate "
        "actions, dividend pay-date handling and delisting policy; enters at the first window open."
    )
    if index_available:
        notes.append(
            f"Broad index benchmark {config.benchmark_index} is a gross price index (no dividend "
            "component) entering at the first window open; missing days carry the last close. "
            "It is NOT a total-return index."
        )
    if rejected_df.height:
        notes.append(
            f"Rejected/partially-filled orders: {rejected_df.height} rejected "
            f"({', '.join(f'{k}={v}' for k, v in sorted(rejected_by_reason.items()))}); "
            "missing bars and non-tradable bars block trading that day and are not retried."
        )
    if prep_stats["zero_volume_rows"]:
        notes.append(
            f"{prep_stats['zero_volume_rows']} valid-price bar(s) had zero volume and were marked "
            "non-tradable (used for valuation only)."
        )
    if config.fill_model == "prev_volume_cap":
        notes.append(
            "Conservative fill model: prev_volume_cap — each order is capped at "
            f"{config.max_participation * 100:.1f}% of the symbol's PRIOR trading day volume "
            "(data available before today's open); excess quantity is partially filled and "
            "reported with reason liquidity, zero prior volume is rejected as liquidity. "
            "Same-day volume is never used to size or block the open order."
        )
    else:
        notes.append(
            "Fill model: open_full — orders that pass the trading-rule checks fill in full at "
            "the next open (plus adverse slippage); partial fills only arise from cash "
            "constraints or T+1 sellable quantity."
        )
    if config.board_lot_rules:
        notes.append(
            "Board lot rules: main board/ChiNext buy/sell in 100-share lots (odd-lot remainder "
            "sold in one order when closing); STAR market single order >= 200 shares then "
            "1-share increments; BSE single order >= 100 shares then 1-share increments."
        )
    if rebalances_skipped:
        notes.append(
            f"min_positions={config.min_positions}: skipped {rebalances_skipped} rebalance(s) "
            "where fewer eligible/selected symbols were available; existing holdings were held."
        )
    notes.append(
        f"Universe mode: {config.universe_mode} "
        f"({'strict point-in-time' if config.universe_mode == 'strict' else 'research / approximate status coverage'}); "
        f"markets={config.markets}; min_listing_days={config.min_listing_days}; "
        f"exclude_suspended={config.exclude_suspended}; exclude_zero_volume={config.exclude_zero_volume}; "
        f"min_price={config.min_price}; min_avg_amount_20={config.min_avg_amount_20}; "
        f"T+1={config.t_plus_one}."
    )

    # ---------------------------------------------- execution-model diagnostics
    _n_orders = len(orders)
    _req_total = sum(int(o.get("requested_shares") or 0) for o in orders)
    _fill_total = sum(int(o.get("filled_shares") or 0) for o in orders)
    _filled_n = sum(1 for o in orders if o.get("status") == "FILLED")
    _partial_n = sum(1 for o in orders if o.get("status") == "PARTIALLY_FILLED")
    _rejected_n = sum(1 for o in orders if o.get("status") == "REJECTED")
    _calendar_pos = {d: i for i, d in enumerate(listing_calendar)}
    _lag_vals: list[int] = []
    for _o in orders:
        if _o.get("status") in ("FILLED", "PARTIALLY_FILLED"):
            _sd = _o.get("signal_date")
            _od = _o.get("date")
            _a = _calendar_pos.get(_sd) if isinstance(_sd, dt.date) else None
            _b = _calendar_pos.get(_od) if isinstance(_od, dt.date) else None
            if _a is not None and _b is not None and _b >= _a:
                _lag_vals.append(int(_b - _a))
    exec_model_info = {
        "execution_schedule": config.execution_schedule,
        "fill_model": config.fill_model,
        "max_participation": config.max_participation if (config.fill_model != "open_full" or config.conservative_open) else None,
        "impact_model": config.impact_model,
        "impact_y": config.impact_y,
        "impact_sigma_window": config.impact_sigma_window,
        "conservative_open": bool(config.conservative_open),
        "opening_auction_volume_available": False,
        "orders_total": int(_n_orders),
        "orders_filled": int(_filled_n),
        "orders_partially_filled": int(_partial_n),
        "orders_rejected": int(_rejected_n),
        "order_fill_rate_shares": (float(_fill_total) / float(_req_total)) if _req_total > 0 else None,
        "partial_fill_rate": (
            float(_partial_n) / float(_n_orders) if _n_orders > 0 else None
        ),
        "reject_rate": (float(_rejected_n) / float(_n_orders)) if _n_orders > 0 else None,
        "avg_execution_lag_trading_days": float(np.mean(_lag_vals)) if _lag_vals else None,
        "impact_cost_total": float(exec_stats["impact_cost_total"]),
        "avg_order_adv_ratio": (
            float(exec_stats["adv_ratio_sum"]) / float(exec_stats["adv_ratio_count"])
            if exec_stats["adv_ratio_count"] > 0
            else None
        ),
        "adv_cap_reduced_orders": int(exec_stats["adv_cap_reduced_orders"]),
        "adv_cap_rejected_orders": int(exec_stats["adv_cap_rejected_orders"]),
        "conservative_capped_orders": int(exec_stats["conservative_capped_orders"]),
        "split_superseded_rebalances": int(split_superseded_count),
        "split_expired_residual_orders": int(split_expired_residual_orders),
        "split_expired_residual_notional": float(split_expired_residual_notional),
        "min_hold_protected_sells": int(min_hold_protected_orders),
        "buffer_active_rebalances": int(buffer_active_rebalances),
        "avg_cash_weight": (
            float(np.mean([r["cash_weight"] for r in daily_rows])) if daily_rows else None
        ),
        "average_position_count": (
            float(np.mean([r["n_positions"] for r in daily_rows])) if daily_rows else None
        ),
    }
    if config.impact_model == "sqrt":
        notes.append(
            "Market-impact model sqrt: impact = Y * sigma * sqrt(order_value / ADV20) is a "
            "STRESS-TEST ASSUMPTION (Y is a scenario parameter, sigma/ADV20 use PIT trailing "
            f"{config.impact_sigma_window} trading days); it is not a calibrated real-world "
            "impact estimate."
        )
    if config.conservative_open:
        notes.append(
            "Conservative open model: opening-auction volume is unavailable, so full-day "
            "volume/amount is never treated as open capacity; orders are capped by prior-day "
            "volume participation and opening at the theoretical limit is unfillable."
        )
    if split_n > 0:
        notes.append(
            f"Split execution ({config.execution_schedule}): rebalance targets are executed in "
            f"{split_n} equal tranches over consecutive trading days; new signals supersede "
            "unfinished tranches; leftover unfilled quantity at expiry is recorded."
        )

    info: dict[str, Any] = {
        "strategy": config.strategy,
        "strategy_version": spec.version,
        "strategy_description": spec.description,
        "factor": config.factor or None,
        "factor_version": factor_version,
        "direction": spec.direction,
        "lookback_days": config.lookback_days if spec.requires_factor else None,
        "top_n": (
            config.top_n
            if (
                spec.requires_factor
                or spec.selection_mode in ("random_selection", "random_buy_and_hold")
                or (spec.selection_mode == "factor_rank_band" and config.rank_sample == "random")
            )
            else ("custom_weights" if spec.selection_mode == "custom_weights" else "all_eligible")
        ),
        "min_positions": config.min_positions,
        "max_positions": config.max_positions,
        "weighting": config.weighting,
        "custom_weights_count": len(config.custom_weights),
        "rebalance": config.rebalance,
        "rebalance_every_n": config.rebalance_every_n,
        "max_weight": config.max_weight,
        "cash_buffer": config.cash_buffer,
        "window_start": str(window[0]),
        "window_end": str(window[-1]),
        "window_trading_days": n_days,
        "first_rebalance_date": str(plans[0].date) if plans else None,
        "last_rebalance_date": str(plans[-1].date) if plans else None,
        "rebalance_execution_dates_count": len(plans),
        "rebalance_execution_dates": [str(p.date) for p in plans],
        "strategy_rebalances": int(strategy_rebalances),
        "equal_weight_rebalances": int(bench_rebalances),
        "execution": "next_open_after_close_signal",
        "signal_rule": (
            "factor/signal computed at close of signal day t from data <= t; executed at open of "
            "next trading day t+1; last-day signal not filled"
        ),
        "price_basis": "raw_prices_with_cash_dividends_and_bonus_shares",
        "signal_price_basis": "total_return_adjusted_close",
        "observation_window": "trailing valid-bar observations per symbol (missing bars not counted)",
        "bars_loaded": int(prepared.height),
        "symbols_with_bars": n_syms,
        "bar_hygiene": prep_stats,
        "warmup_calendar_days": config.effective_warmup_calendar_days,
        "universe_mode": config.universe_mode,
        "universe_filters": {
            "markets": list(config.markets),
            "boards": list(config.boards),
            "custom_symbols_count": len(config.universe_symbols),
            "min_listing_days": config.min_listing_days,
            "exclude_st": config.exclude_st,
            "st_covered_exchanges": list(config.st_covered_exchanges),
            "exclude_suspended": config.exclude_suspended,
            "exclude_zero_volume": config.exclude_zero_volume,
            "min_price": config.min_price,
            "min_avg_amount_20": config.min_avg_amount_20,
        },
        "universe": {
            "total": int(universe.height),
            "current": int(universe.filter(~pl.col("is_delisted")).height),
            "delisted": int(len(delisted_symbols)),
            "with_bars_in_window": n_syms,
            "delisted_with_bars_in_window": int(len(delisted_symbols & bar_symbol_set)),
            "delisted_without_bars_in_window": int(len(delisted_without_bars)),
            "delisted_without_bars_in_window_sample": delisted_without_bars[:20],
            "current_without_bars_in_window": int(len(current_without_bars)),
            "by_exchange": dict(sorted(uni_exchange_counts.items())),
            "symbols_with_null_list_date": int(
                uni_meta.filter(pl.col("list_date").is_null()).height
            ),
        },
        "selection": {
            "candidates_total": int(selection_candidates_total),
            "eligible_total": int(eligible_total),
            "selected_total": int(selected_total),
            "st_excluded_true_total": int(st_excluded_true_total),
            "st_excluded_unknown_total": int(st_excluded_unknown_total),
            "rebalances_skipped_min_positions": int(rebalances_skipped),
            "rebalances_scheduled": int(len(plans)),
            "benchmark_eligible_total": int(benchmark_eligible_total),
            "buy_and_hold_holds": int(buy_and_hold_holds),
            "filter_reason_counts": dict(sorted(filter_reason_counts.items())),
            "risk_filters": risk_filter_info,
            "selection_mode": spec.selection_mode,
            "random_seed": config.random_seed,
            "rank_start": config.rank_start,
            "rank_end": config.rank_end,
            "rank_sample": config.rank_sample,
            "rank_group": config.rank_group,
            "rank_groups": config.rank_groups,
        },
        "factor_window_mode": factor_window_mode,
        "factor_max_calendar_span": factor_max_calendar_span,
        "execution_capacity": {
            "min_commission_orders": int(min_commission_orders),
            "min_commission_extra_cost": round(float(min_commission_extra_cost), 10),
            "liquidity_reduced_orders": int(liquidity_reduced_orders),
            "liquidity_rejected_orders": int(liquidity_rejected_orders),
            "lot_rounding_gap_total": round(float(lot_rounding_gap_total), 10),
            "rebalance_equity_total": round(float(rebalance_equity_total), 10),
            "lot_rounding_gap_ratio": (
                round(float(lot_rounding_gap_total / rebalance_equity_total), 10)
                if rebalance_equity_total > 0
                else None
            ),
            "rejected_order_count": int(rejection_counters["rejected"]),
            "rejected_by_reason": rejected_by_reason,
            "order_count": int(order_counter),
            "rejected_order_ratio": (
                round(float(rejection_counters["rejected"] / order_counter), 10)
                if order_counter > 0
                else 0.0
            ),
            "cash_constrained_orders": int(cash_constrained_orders),
        },
        "st_status": {
            "exclude_st": bool(config.exclude_st),
            "intervals_loaded_in_universe": int(st_rows),
            "symbols_with_intervals": int(len(st_symbols_set)),
            "symbols_by_exchange": dict(sorted(st_symbols_by_exchange.items())),
            "covered_exchanges_false": sorted(st_covered_exchanges),
            "bao_covered_symbols": int(len(bao_covered)),
            "bao_unknown_symbols_in_universe": int(sum(1 for s in symbols if s not in bao_covered)) if st_source != "legacy" else 0,
            "st_excluded_true_candidates": int(st_excluded_true_total),
            "st_excluded_unknown_candidates": int(st_excluded_unknown_total),
        },
        "limit_status": limit_info,
        "corporate_actions": {
            **ca_stats,
            "resolution": ca_resolution_stats,
            "log_rows": int(ca_df.height),
            "log_rows_by_portfolio": dict(Counter(ca_df["portfolio"].to_list()))
            if ca_df.height
            else {},
            "strategy_cash_dividends_gross": round(
                float(ca_df.filter(pl.col("portfolio") == "strategy")["gross_cash"].sum())
                if ca_df.height
                else 0.0,
                10,
            ),
            "strategy_dividend_tax": round(
                float(ca_df.filter(pl.col("portfolio") == "strategy")["tax"].sum())
                if ca_df.height
                else 0.0,
                10,
            ),
            "strategy_shares_added": round(
                float(ca_df.filter(pl.col("portfolio") == "strategy")["shares_added"].sum())
                if ca_df.height
                else 0.0,
                10,
            ),
        },
        "delisted_policy": config.delisted_policy,
        "delisted_haircut": config.effective_delisted_haircut,
        "delisted_settlement": settlement_haircut is not None,
        "stale_valuation_days": config.stale_valuation_days,
        "stale_haircut": config.stale_haircut,
        "t_plus_one": config.t_plus_one,
        "board_lot_rules": bool(config.board_lot_rules),
        "fill_model": config.fill_model,
        "max_participation": config.max_participation if (config.fill_model != "open_full" or config.conservative_open) else None,
        "execution_model": exec_model_info,
        "matched_random": (
            dict(matched_stats_accum) if spec.selection_mode == "matched_random" else None
        ),
        "benchmark_index": index_info,
        "cost_model": cost_model.describe(),
        "sample_splits": {
            "in_sample": (
                [str(config.in_sample_start), str(config.in_sample_end)]
                if config.in_sample_start and config.in_sample_end
                else None
            ),
            "out_of_sample": (
                [str(config.out_of_sample_start), str(config.out_of_sample_end)]
                if config.out_of_sample_start and config.out_of_sample_end
                else None
            ),
        },
        "timings": timings,
    }
    timings["metrics"] = round(time.perf_counter() - t0, 4)
    total_elapsed = time.perf_counter() - t_start
    timings["engine_total"] = round(total_elapsed, 4)

    return PortfolioBacktestResult(
        daily=daily,
        trades=trades_df,
        orders=orders_df,
        rejected_orders=rejected_df,
        signals=signals_df,
        positions=positions_df,
        corporate_actions=ca_df,
        metrics=analyzer_metrics,
        benchmark_metrics=benchmark_metrics,
        comparison=comparison,
        yearly_returns=yearly_returns,
        monthly_returns=monthly_returns,
        sample_metrics=sample_metrics,
        info=info,
        notes=notes,
    )
