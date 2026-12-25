"""Research-layer (factor forward-return) helpers for Phase 3.1.

Shared by the rank-return analysis, the cost-attribution reference and the
research-vs-engine gap reconciliation.  Everything here is evaluation-only:
factor values are strictly backward-looking; forward returns never enter
selection.  The research-layer numbers are *labels*, not portfolio backtests;
tradable claims use the Phase 2 portfolio engine.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

import numpy as np
import polars as pl

from quantlab.execution.costs import historical_stamp_duty_rates, historical_transfer_fee_rate
from quantlab.factors.base import (
    FactorWindowConfig,
    default_max_calendar_span,
    get_default_registry,
    resolve_definition,
)
from quantlab.factors.compute_engine import compute_factor_panel_ex
from quantlab.research.forward_returns import ForwardReturnCalculator, ForwardReturnConfig
from quantlab.research.panel import load_research_panel
from quantlab.storage.store import DataStore

HD = 252.0


def load_layer(
    store: DataStore,
    *,
    start_date: dt.date,
    end_date: dt.date,
    window_mode: str = "trading_days",
    markets: tuple[str, ...] = ("SH", "SZ"),
    warmup_calendar_days: int = 420,
    label_buffer_calendar_days: int = 120,
    max_calendar_span: int | None = None,
    apply_default_span_cap: bool = True,
) -> dict[str, Any]:
    """Load the research panel once and compute reversal_20 for one window mode."""
    panel = load_research_panel(
        store,
        start_date=start_date,
        end_date=end_date,
        warmup_calendar_days=warmup_calendar_days,
        label_buffer_calendar_days=label_buffer_calendar_days,
        markets=markets,
        benchmark_symbol="000905",
    )
    wr = panel.window_rows
    defn = resolve_definition(get_default_registry().get("reversal_20"))
    if max_calendar_span is None and apply_default_span_cap and window_mode == "valid_observations":
        max_calendar_span = default_max_calendar_span(20)
    panel_long = compute_factor_panel_ex(
        panel.bars,
        defn,
        window_config=FactorWindowConfig(
            window_mode=window_mode,
            max_calendar_span=max_calendar_span,
            missing_policy="drop",
        ),
        calendar=panel.calendar,
    )
    window_dates = set(panel.window_dates)
    panel_long = panel_long.filter(pl.col("date").is_in(list(window_dates)))
    factor_full = panel.matrix_from_long(panel_long, "factor_value")[wr]
    has_bar_w = panel.has_bar[wr]
    tradable_w = panel.tradable[wr]
    st_w = panel.st_matrix[wr]
    listing_w = panel.listing_days[wr]
    factor_valid = np.isfinite(factor_full)
    base = factor_valid & has_bar_w
    # Same point-in-time universe filters as the frozen Phase 2 strategy:
    # known ST excluded (research mode; SH/BJ unknown kept), listing >= 250,
    # tradable (missing/zero-volume bars excluded), factor valid.
    frozen = base & (st_w != 1) & (listing_w >= 250) & tradable_w
    calc = ForwardReturnCalculator(
        panel,
        ForwardReturnConfig(
            horizons=(1, 5, 10, 20),
            delisted_haircut=0.0,
            max_entry_delay_days=5,
            commission_rate=0.0003,
            slippage_rate=0.0005,
        ),
    )
    return {
        "panel": panel,
        "wr": wr,
        "window_mode": window_mode,
        "max_calendar_span": max_calendar_span,
        "dates": list(panel.window_dates),
        "factor": factor_full,
        "factor_valid": factor_valid,
        "base": base,
        "frozen": frozen,
        "has_bar": has_bar_w,
        "tradable": tradable_w,
        "st": st_w,
        "listing_days": listing_w,
        "price": panel.raw_close[wr],
        "amount20": panel.avg_amount(20)[wr].astype(np.float64),
        "vol20": panel.return_volatility(20)[wr].astype(np.float64),
        "calc": calc,
        "market": markets,
    }


def forward_matrix(layer: dict[str, Any], h: int, sample: str, return_mode: str = "close_to_close") -> np.ndarray:
    key = ("_fwd", int(h), sample, return_mode)
    cache = layer.setdefault("_fwd_cache", {})
    if key not in cache:
        full = layer["calc"].forward_returns(int(h), return_mode, sample)
        cache[key] = full[layer["wr"]]
    return cache[key]


def future_delisted_matrix(layer: dict[str, Any], h: int) -> np.ndarray:
    key = ("_futdel", int(h))
    cache = layer.setdefault("_fwd_cache", {})
    if key not in cache:
        cache[key] = layer["calc"].future_delisted_matrix(int(h))[layer["wr"]]
    return cache[key]


def weekly_iso_rows(layer: dict[str, Any]) -> list[int]:
    """Window-relative indices of the last trading day of each ISO week."""
    dates = layer["dates"]
    out: list[int] = []
    for i in range(len(dates)):
        is_last = i == len(dates) - 1 or (
            dates[i].isocalendar()[:2] != dates[i + 1].isocalendar()[:2]
        )
        if is_last:
            out.append(i)
    return out


def stride_rows(layer: dict[str, Any], h: int) -> list[int]:
    """Non-overlapping signal rows every ``h`` trading days inside the window."""
    n = len(layer["dates"])
    return list(range(0, max(n - h, 0) + 1, int(h)))


def descending_order(score_row: np.ndarray, eligible: np.ndarray) -> np.ndarray:
    """Eligible column indices ordered by score descending (ties by column id)."""
    valid = eligible & np.isfinite(score_row)
    cols = np.flatnonzero(valid)
    if cols.size == 0:
        return cols
    order = np.lexsort((cols, -score_row[cols]))
    return cols[order]


def group_slices(n: int, n_groups: int) -> list[tuple[int, int]]:
    return [(int(math.floor(g * n / n_groups)), int(math.floor((g + 1) * n / n_groups))) for g in range(n_groups)]


def group_bounds(n: int, n_groups: int, group: int) -> tuple[int, int]:
    """1-based equal-count group bounds [lo, hi) covering 0..n without gaps."""
    lo = int(math.floor((group - 1) * n / n_groups))
    hi = int(math.floor(group * n / n_groups))
    if hi <= lo and lo < n:
        hi = lo + 1
    return max(0, min(lo, n)), max(0, min(hi, n))


def band_slices(n: int, n_list: list[int]) -> dict[tuple[str, int], tuple[int, int]]:
    out: dict[tuple[str, int], tuple[int, int]] = {}
    for k in n_list:
        kk = min(k, n)
        out[("losers", k)] = (0, kk)
        out[("gainers", k)] = (max(n - kk, 0), n)
    return out


def nav_stats(period_returns: list[float] | np.ndarray, horizon: int) -> dict[str, Any]:
    r = np.asarray(
        [x for x in period_returns if x is not None and np.isfinite(x)], dtype=np.float64
    )
    n = r.size
    if n == 0:
        return {"n_periods": 0}
    nav = np.cumprod(1.0 + r)
    path = np.concatenate([[1.0], nav])
    peaks = np.maximum.accumulate(path)
    dd = float(np.min(path / peaks - 1.0))
    std = float(r.std(ddof=1)) if n > 1 else 0.0
    ann_factor = HD / float(horizon)
    return {
        "n_periods": int(n),
        "cumulative_return": round(float(nav[-1] - 1.0), 8),
        "annualized_return": round(float(nav[-1] ** (ann_factor / n) - 1.0), 8),
        "volatility": round(std * math.sqrt(ann_factor), 8),
        "sharpe": round(float(r.mean() / std * math.sqrt(ann_factor)), 6)
        if std > 0 and n > 1
        else None,
        "max_drawdown": round(dd, 8),
        "mean_period_return": round(float(r.mean()), 8),
        "win_rate": round(float((r > 0).mean()), 6),
    }


def _period_return(
    ret_row: np.ndarray,
    picks: np.ndarray,
    denom: int,
    missing_as_cash: bool = True,
) -> float:
    if picks.size == 0 or denom <= 0:
        return 0.0
    vals = ret_row[picks]
    finite = np.isfinite(vals)
    if missing_as_cash:
        return float(np.where(finite, vals, 0.0).sum() / denom)
    if finite.any():
        return float(vals[finite].mean())
    return float("nan")


def _mean_forward(
    ret_rows: np.ndarray, picks_list: list[np.ndarray]
) -> tuple[float | None, float | None, int]:
    """Mean forward return across observations (finite only) and as-cash."""
    vals: list[np.ndarray] = []
    cash_sum = 0.0
    denom = 0
    n_obs = 0
    for row, picks in zip(ret_rows, picks_list, strict=True):
        if picks.size == 0:
            continue
        v = row[picks]
        v = v[np.isfinite(v)]
        vals.append(v)
        n_obs += int(v.size)
        # missing-as-cash denominator = full equal-weight basket size
        cash_sum += float(row[picks][np.isfinite(row[picks])].sum() / max(picks.size, 1))
        denom += 1
    if n_obs == 0:
        return None, None, 0
    flat = np.concatenate(vals)
    mean_finite = float(flat.mean())
    mean_cash = float(cash_sum / max(denom, 1))
    return mean_finite, mean_cash, n_obs


def _future_no_bar_ratio(
    layer: dict[str, Any], signal_rows: list[int], picks_list: list[np.ndarray], h: int
) -> float | None:
    panel = layer["panel"]
    wr = layer["wr"]
    has_bar = panel.has_bar
    T = has_bar.shape[0]
    total = 0
    nobar = 0
    for r, picks in zip(signal_rows, picks_list, strict=True):
        if picks.size == 0:
            continue
        target = int(wr[r]) + int(h)
        total += int(picks.size)
        if target >= T:
            nobar += int(picks.size)
        else:
            nobar += int((~has_bar[target, picks]).sum())
    return (nobar / total) if total else None


def _avg_cost_drag(
    layer: dict[str, Any],
    rows: list[int],
    picks_list: list[np.ndarray],
    h: int,
) -> tuple[float | None, float | None]:
    """One-way turnover and estimated annualised proportional cost drag."""
    if len(rows) < 2:
        return None, None
    turnovers: list[float] = []
    costs: list[float] = []
    dates = layer["dates"]
    for i in range(1, len(rows)):
        prev = set(int(x) for x in picks_list[i - 1])
        cur = set(int(x) for x in picks_list[i])
        if not prev and not cur:
            continue
        base = max(len(prev), len(cur), 1)
        t = 1.0 - len(prev & cur) / base
        turnovers.append(t)
        d = dates[rows[i]]
        stamp = historical_stamp_duty_rates(d)[0]
        transfer = historical_transfer_fee_rate(d)
        # proportional per-side costs (commission 3bp + slippage 5bp + transfer)
        buy = 0.0003 + 0.0005 + transfer
        sell = 0.0003 + 0.0005 + transfer + stamp
        costs.append(t * (buy + sell))
    if not turnovers:
        return None, None
    t_mean = float(np.mean(turnovers))
    drag = float(np.mean(costs)) * (HD / float(h))
    return round(t_mean, 8), round(drag, 8)


def evaluate_selection_periods(
    layer: dict[str, Any],
    *,
    scheme: str,
    horizon: int,
    selection_fn: Any,
    sample: str = "execution_aware",
) -> dict[str, Any]:
    """Evaluate one selection rule on the research layer for a horizon.

    ``selection_fn(row, score_row, eligible_row) -> np.ndarray`` returns
    selected column indices (``row`` is the window-relative signal row).  For ``scheme='weekly_iso'`` all ISO week-end signal rows
    are evaluated (mean forward returns; overlapping for h > 5); for
    ``scheme='stride'`` non-overlapping signal rows every ``h`` trading days
    are used for portfolio NAV/turnover/cost statistics.
    """
    score = layer["factor"]
    eligible = layer["frozen"]
    rows = weekly_iso_rows(layer) if scheme == "weekly_iso" else stride_rows(layer, horizon)
    ret_exec = forward_matrix(layer, horizon, "execution_aware")
    ret_cc = forward_matrix(layer, horizon, "complete_case")
    picks_list: list[np.ndarray] = []
    periods: list[float] = []
    periods_cc_cash: list[float] = []
    for r in rows:
        picks = selection_fn(r, score[r], eligible[r])
        picks_list.append(picks)
        denom = int(picks.size) if picks.size else (30 if scheme == "weekly_iso" else 1)
        if scheme == "weekly_iso":
            # missing/unexecutable treated as cash over the equal-weight basket
            denom = max(int(picks.size), 1)
        periods.append(_period_return(ret_exec[r], picks, denom, missing_as_cash=True))
        periods_cc_cash.append(_period_return(ret_cc[r], picks, max(int(picks.size), 1), True))
    mean_exec_fin, mean_exec_cash, n_obs_exec = _mean_forward(
        ret_exec[rows], picks_list
    )
    mean_cc_fin, mean_cc_cash, n_obs_cc = _mean_forward(ret_cc[rows], picks_list)
    delist = future_delisted_matrix(layer, horizon)
    delist_vals: list[float] = []
    for r, picks in zip(rows, picks_list, strict=True):
        if picks.size:
            delist_vals.append(float(delist[r, picks].mean()))
    out: dict[str, Any] = {
        "scheme": scheme,
        "horizon": int(horizon),
        "n_signal_dates": len(rows),
        "avg_selected": round(float(np.mean([len(p) for p in picks_list if len(p)])), 2)
        if picks_list
        else 0.0,
        "mean_forward_execution_aware_finite": round(mean_exec_fin, 8)
        if mean_exec_fin is not None
        else None,
        "mean_forward_execution_aware_missing_as_cash": round(mean_exec_cash, 8)
        if mean_exec_cash is not None
        else None,
        "mean_forward_complete_case_finite": round(mean_cc_fin, 8) if mean_cc_fin is not None else None,
        "mean_forward_complete_case_missing_as_cash": round(mean_cc_cash, 8)
        if mean_cc_cash is not None
        else None,
        "n_obs_execution_aware": int(n_obs_exec),
        "n_obs_complete_case": int(n_obs_cc),
        "delisting_ratio_post_hoc": round(float(np.mean(delist_vals)), 8) if delist_vals else None,
        "future_no_bar_ratio": _future_no_bar_ratio(layer, rows, picks_list, horizon),
    }
    if scheme == "stride":
        stats = nav_stats(periods, horizon)
        out.update({k: v for k, v in stats.items() if k != "mean_period_return"})
        turnover, drag = _avg_cost_drag(layer, rows, picks_list, horizon)
        out["turnover_one_way"] = turnover
        out["estimated_annualized_cost_drag"] = drag
    return out


def theoretical_weekly_top30(
    store: DataStore,
    *,
    start_date: dt.date,
    end_date: dt.date,
    window_mode: str = "trading_days",
    top_n: int = 30,
) -> dict[str, Any]:
    """Research-level weekly Top-N and EW-universe gross close-to-close returns."""
    layer = load_layer(
        store, start_date=start_date, end_date=end_date, window_mode=window_mode
    )
    rows = weekly_iso_rows(layer)
    ret_cc = forward_matrix(layer, 5, "complete_case")
    ret_exec = forward_matrix(layer, 5, "execution_aware")
    score = layer["factor"]
    eligible = layer["frozen"]
    top_picks: list[np.ndarray] = []
    ew_returns: list[float] = []
    for r in rows:
        order = descending_order(score[r], eligible[r])
        picks = order[: min(top_n, order.size)]
        top_picks.append(picks)
        elig_cols = np.flatnonzero(eligible[r])
        v = ret_cc[r, elig_cols]
        v = v[np.isfinite(v)]
        ew_returns.append(float(v.mean()) if v.size else 0.0)
    top_periods = [_period_return(ret_cc[r], p, max(len(p), 1), True) for r, p in zip(rows, top_picks, strict=True)]
    top_exec = [_period_return(ret_exec[r], p, max(len(p), 1), True) for r, p in zip(rows, top_picks, strict=True)]
    n_dates = len(layer["dates"])
    return {
        "window_mode": window_mode,
        "schedule": "ISO-week last trading day signal; next-open entry; close t+5 exit (research label)",
        "n_signal_dates": len(rows),
        "first_signal_date": str(layer["dates"][rows[0]]) if rows else None,
        "last_signal_date": str(layer["dates"][rows[-1]]) if rows else None,
        "top_n": top_n,
        "top30_complete_case_gross": nav_stats(top_periods, 5),
        "top30_execution_aware": nav_stats(top_exec, 5),
        "ew_universe_complete_case_gross": nav_stats(ew_returns, 5),
        "universe_symbols": layer["panel"].n_symbols,
        "window_trading_days": n_dates,
        "layer": layer,
        "signal_rows": rows,
        "top_picks": top_picks,
    }


def layer_summary(layer: dict[str, Any]) -> dict[str, Any]:
    panel = layer["panel"]
    return {
        "window_mode": layer["window_mode"],
        "symbols": panel.n_symbols,
        "calendar_days": panel.n_dates,
        "window_days": len(layer["dates"]),
        "first_window_date": str(layer["dates"][0]),
        "last_window_date": str(layer["dates"][-1]),
        "data_version": panel.data_version,
        "factor_obs_window": int(np.isfinite(layer["factor"]).sum()),
        "frozen_eligible_obs": int(layer["frozen"].sum()),
        "stats": panel.stats.__dict__ if hasattr(panel.stats, "__dict__") else str(panel.stats),
    }
