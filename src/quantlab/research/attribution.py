"""Return attribution for factor portfolios (stepwise controlled comparison).

Attribution is deliberately sequential: each step changes one rule (filter or
return convention) and reports the resulting non-overlapping rebalance NAV and
the increment versus the previous step.  Increments are **order-dependent**
when rules interact (e.g. costs depend on turnover which depends on filters),
so they are NOT claimed to be additive; the table records the order and notes
interactions explicitly.  This module only analyses existing forward-return
matrices and masks; it never fabricates results.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np
import polars as pl

from quantlab.research.common import round_or_none
from quantlab.research.quantile import _nav_stats
from quantlab.research.turnover import rebalance_rows_for_dates


def select_top_n(
    score_row: np.ndarray, eligible_row: np.ndarray, top_n: int
) -> np.ndarray:
    """Indices of top-N score names on one date among eligible stocks."""
    valid = np.isfinite(score_row) & eligible_row
    syms = np.flatnonzero(valid)
    if syms.size == 0:
        return np.array([], dtype=int)
    vals = score_row[syms]
    order = np.lexsort((syms, -vals))
    return syms[order[: min(top_n, syms.size)]]


def stepwise_portfolio_attribution(
    factor: np.ndarray,
    dates: list[dt.date],
    *,
    steps: list[dict[str, Any]],
    top_n: int = 30,
    rebalance_frequency: str = "weekly",
    horizon: int = 5,
    higher_is_better: bool = True,
) -> dict[str, Any]:
    """Evaluate an ordered list of attribution steps.

    Each step: ``{"label": str, "eligible": bool matrix | None,
    "returns": float matrix, "horizon": int (optional override),
    "note": str}`` where ``eligible`` is [Tw x S] boolean (None = all finite
    factor) and ``returns`` is [Tw x S] forward return matrix (same row dates).
    Rebalance rows use ``rebalance_frequency`` from ``dates``; each rebalance
    earns the mean forward return of the selected names over ``horizon``
    trading days (non-overlapping period selection is approximated by choosing
    rebalance dates and chaining each rebalance's H-day forward return; with
    overlapping rebalance schedules the NAV is labelled ``overlapping_schedule``
    and is not a tradable compounding result).
    """
    rows_rebal = rebalance_rows_for_dates(dates, rebalance_frequency)
    score = factor if higher_is_better else -factor
    out_rows: list[dict[str, Any]] = []
    prev_cum = None
    prev_label = None
    for step in steps:
        label = str(step.get("label", ""))
        elig = step.get("eligible")
        ret_mat = step["returns"]
        h = int(step.get("horizon", horizon))
        Tw = factor.shape[0]
        period_returns: list[float] = []
        n_selected: list[int] = []
        for r in rows_rebal:
            if r >= Tw:
                continue
            elig_row = np.isfinite(score[r]) if elig is None else (elig[r] & np.isfinite(score[r]))
            picks = select_top_n(score[r], elig_row, top_n)
            if picks.size == 0:
                continue
            vals = ret_mat[r, picks]
            vals = vals[np.isfinite(vals)]
            n_selected.append(picks.size)
            if vals.size:
                period_returns.append(float(vals.mean()))
            else:
                period_returns.append(np.nan)
        pr = np.asarray(period_returns, dtype=np.float64)
        # period spacing = trading rows between consecutive rebalance dates
        spacing_rows = []
        for i in range(1, len(rows_rebal)):
            spacing_rows.append(rows_rebal[i] - rows_rebal[i - 1])
        hold_rows = int(np.median(spacing_rows)) if spacing_rows else h
        overlapping_schedule = bool(spacing_rows and hold_rows < h)
        nav = _nav_stats(pr, max(hold_rows, 1))
        nav["overlapping_schedule"] = overlapping_schedule
        if overlapping_schedule:
            nav["compounding_note"] = "rebalance spacing < horizon: periods overlap; NAV is not a tradable compounding result"
        step_row: dict[str, Any] = {
            "step": len(out_rows) + 1,
            "label": label,
            "n_rebalances": len(pr),
            "avg_selected": round_or_none(float(np.mean(n_selected))) if n_selected else None,
            "mean_per_rebalance_return": round_or_none(float(np.nanmean(pr))) if np.isfinite(pr).any() else None,
            "cumulative_return": round_or_none(nav.get("cumulative_return")),
            "annualized_return": round_or_none(nav.get("annualized_return")),
            "sharpe": round_or_none(nav.get("sharpe")),
            "max_drawdown": round_or_none(nav.get("max_drawdown")),
            "increment_vs_previous_annualized": None,
            "increment_vs_previous_cumulative": None,
            "overlapping_schedule": overlapping_schedule,
            "cumulative_delta_vs_base": None,
            "note": step.get("note", ""),
        }
        if prev_cum is not None:
            step_row["increment_vs_previous_cumulative"] = round_or_none(
                (nav.get("cumulative_return") or 0.0) - prev_cum
            )
        if len(out_rows) > 0:
            prev_ann = out_rows[-1].get("annualized_return")
            if prev_ann is not None and nav.get("annualized_return") is not None:
                step_row["increment_vs_previous_annualized"] = round_or_none(
                    nav["annualized_return"] - prev_ann
                )
        if len(out_rows) > 0:
            base_cum = out_rows[0]["cumulative_return"]
            if base_cum is not None and nav.get("cumulative_return") is not None:
                step_row["cumulative_delta_vs_base"] = round_or_none(nav["cumulative_return"] - base_cum)
        out_rows.append(step_row)
        prev_cum = nav.get("cumulative_return")
        prev_label = label
    summary = {
        "top_n": int(top_n),
        "rebalance_frequency": rebalance_frequency,
        "horizon": int(horizon),
        "order_dependence_warning": (
            "Sequential attribution increments are order-dependent when rules interact "
            "(costs/turnover/filters); they are not assumed additive."
        ),
        "last_step": prev_label,
        "steps": out_rows,
    }
    return {"summary": summary, "frame": pl.DataFrame(out_rows) if out_rows else pl.DataFrame()}
