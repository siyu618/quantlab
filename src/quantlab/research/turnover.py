"""Turnover and trading-cost analysis for factor portfolios.

One-way turnover at a rebalance = ``1 - |A ∩ B| / max(|A|, 1)`` where A is the
previous target set and B the new target set (fraction of the portfolio
replaced).  Two-way traded notional = 2 × one-way for equal-sized sets.  Cost
per rebalance ≈ one-way × (buy cost + sell cost) where buy = commission +
transfer fee + slippage and sell = commission + transfer fee + stamp duty +
slippage (same schedule assumptions as the execution-aware forward returns).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from quantlab.execution.costs import historical_stamp_duty_rates, historical_transfer_fee_rate
from quantlab.research.common import round_or_none

HD = 252.0


@dataclass
class TurnoverConfig:
    top_n: int = 30
    top_fraction: float | None = None  # if set, selects ceil(top_fraction * n_valid)
    min_obs: int = 20
    commission_rate: float = 0.0003
    slippage_rate: float = 0.0005
    stamp_duty_mode: str = "historical"
    transfer_fee_mode: str = "historical"
    cost_multiplier: float = 1.0

    def __post_init__(self) -> None:
        if int(self.top_n) < 1:
            raise ValueError("top_n must be >= 1")
        if self.top_fraction is not None and not (0 < float(self.top_fraction) <= 1):
            raise ValueError("top_fraction must be in (0, 1]")
        if int(self.min_obs) < 1:
            raise ValueError("min_obs must be >= 1")
        if self.commission_rate < 0 or self.slippage_rate < 0 or self.cost_multiplier < 0:
            raise ValueError("commission_rate, slippage_rate and cost_multiplier must be >= 0")
        if self.stamp_duty_mode not in ("historical", "fixed", "off"):
            raise ValueError("stamp_duty_mode must be historical|fixed|off")
        if self.transfer_fee_mode not in ("historical", "fixed", "off"):
            raise ValueError("transfer_fee_mode must be historical|fixed|off")


def rebalance_rows_for_dates(dates: list[dt.date], frequency: str, every_n: int = 5) -> list[int]:
    """Indices into ``dates`` for daily / weekly / monthly / every_n rebalancing."""
    n = len(dates)
    if n == 0:
        return []
    if frequency == "daily":
        return list(range(n))
    if frequency == "every_n":
        step = max(int(every_n), 1)
        return list(range(0, n, step))
    if frequency == "weekly":
        out = [0]
        for i in range(1, n):
            if dates[i].isocalendar()[:2] != dates[i - 1].isocalendar()[:2]:
                out.append(i)
        return out
    if frequency == "monthly":
        out = [0]
        for i in range(1, n):
            if (dates[i].year, dates[i].month) != (dates[i - 1].year, dates[i - 1].month):
                out.append(i)
        return out
    raise ValueError("frequency must be daily|weekly|monthly|every_n")


def roundtrip_cost_rates(
    dates: list[dt.date], cfg: TurnoverConfig
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-date (buy_rate, sell_rate, one_way_roundtrip_rate)."""
    cm = float(cfg.cost_multiplier)
    buy = np.full(len(dates), cm * (cfg.commission_rate + cfg.slippage_rate), dtype=np.float64)
    sell = np.full(len(dates), cm * (cfg.commission_rate + cfg.slippage_rate), dtype=np.float64)
    for i, d in enumerate(dates):
        if cfg.transfer_fee_mode == "historical":
            tf = historical_transfer_fee_rate(d) * cm
            buy[i] += tf
            sell[i] += tf
        if cfg.stamp_duty_mode == "historical":
            sell[i] += historical_stamp_duty_rates(d)[0] * cm
    return buy, sell, buy + sell


def turnover_analysis(
    factor: np.ndarray,
    dates: list[dt.date],
    *,
    rebalance_frequency: str = "weekly",
    every_n: int = 5,
    higher_is_better: bool = True,
    config: TurnoverConfig | None = None,
) -> dict[str, Any]:
    cfg = config or TurnoverConfig()
    Tw, S = factor.shape
    score = factor if higher_is_better else -factor
    rebal_rows = rebalance_rows_for_dates(dates, rebalance_frequency, every_n)
    buy_rate, sell_rate, rt_rate = roundtrip_cost_rates(dates, cfg)
    rows: list[dict[str, Any]] = []
    prev_set: set[int] | None = None
    prev_row: int | None = None
    turnovers: list[float] = []
    costs: list[float] = []
    for r in rebal_rows:
        row = score[r] if r < Tw else np.full(S, np.nan)
        valid = np.isfinite(row)
        n_valid = int(valid.sum())
        if n_valid < cfg.min_obs:
            continue
        if cfg.top_fraction is not None:
            k = max(1, int(np.ceil(cfg.top_fraction * n_valid)))
        else:
            k = min(int(cfg.top_n), n_valid)
        vals = row[valid]
        syms = np.flatnonzero(valid)
        # deterministic tie-break by symbol index (ascending) for equal values
        order = np.lexsort((syms, -vals))[:k]
        curr_set = set(syms[order].tolist())
        if prev_set is not None and prev_set:
            inter = len(prev_set & curr_set)
            one_way = 1.0 - inter / max(len(prev_set), 1)
            cost = one_way * float(rt_rate[r])
            placed = cost * 10000.0  # bps
            rows.append(
                {
                    "date": dates[r],
                    "n_valid": n_valid,
                    "n_selected": len(curr_set),
                    "n_traded_out": len(prev_set - curr_set),
                    "n_traded_in": len(curr_set - prev_set),
                    "one_way_turnover": round_or_none(one_way),
                    "roundtrip_cost_rate": round_or_none(float(rt_rate[r]), 8),
                    "cost_drag_per_rebalance": round_or_none(cost, 8),
                    "cost_drag_bps": round_or_none(placed, 4),
                    "n_days_since_prev": int(r - prev_row) if prev_row is not None else None,
                }
            )
            turnovers.append(one_way)
            costs.append(cost)
        prev_set = curr_set
        prev_row = r
    spacing = []
    for i in range(1, len(rows)):
        d0 = rows[i - 1]["date"]
        d1 = rows[i]["date"]
        spacing.append(max((d1 - d0).days, 1))
    avg_spacing_calendar = float(np.mean(spacing)) if spacing else None
    rebalances_per_year = (
        HD / float(np.mean([rr["n_days_since_prev"] for rr in rows if rr["n_days_since_prev"]]))
        if rows and any(rr["n_days_since_prev"] for rr in rows)
        else None
    )
    mean_to = float(np.mean(turnovers)) if turnovers else None
    mean_cost = float(np.mean(costs)) if costs else None
    summary = {
        "rebalance_frequency": rebalance_frequency,
        "every_n": int(every_n) if rebalance_frequency == "every_n" else None,
        "top_n": cfg.top_n if cfg.top_fraction is None else None,
        "top_fraction": cfg.top_fraction,
        "n_rebalances": len(rebal_rows),
        "n_turnover_observations": len(turnovers),
        "mean_one_way_turnover": round_or_none(mean_to),
        "median_one_way_turnover": round_or_none(float(np.median(turnovers))) if turnovers else None,
        "max_one_way_turnover": round_or_none(float(np.max(turnovers))) if turnovers else None,
        "mean_cost_drag_per_rebalance": round_or_none(mean_cost, 8),
        "mean_cost_drag_bps": round_or_none(mean_cost * 10000.0 if mean_cost is not None else None, 4),
        "rebalances_per_year_est": round_or_none(rebalances_per_year, 3),
        "annualized_turnover_est": round_or_none(
            mean_to * rebalances_per_year if (mean_to is not None and rebalances_per_year is not None) else None, 3
        ),
        "annualized_cost_drag_est": round_or_none(
            mean_cost * rebalances_per_year if (mean_cost is not None and rebalances_per_year is not None) else None, 6
        ),
        "avg_calendar_days_between_rebalances": round_or_none(avg_spacing_calendar, 2),
        "effective_holding_period_rebalances": (
            round_or_none(1.0 / mean_to, 3) if (mean_to is not None and mean_to > 0) else None
        ),
        "cost_assumption": {
            "commission_rate": cfg.commission_rate,
            "slippage_rate": cfg.slippage_rate,
            "stamp_duty_mode": cfg.stamp_duty_mode,
            "transfer_fee_mode": cfg.transfer_fee_mode,
            "cost_multiplier": cfg.cost_multiplier,
            "note": "cost drag = one-way turnover x (buy + sell transaction cost rate); not a backtest",
        },
        "turnover_definition": "one_way = 1 - |prev ∩ curr| / max(|prev|, 1); deterministic tie-break by symbol",
    }
    frame = pl.DataFrame(rows) if rows else pl.DataFrame()
    return {"summary": summary, "frame": frame}


def compare_rebalance_frequencies(
    factor: np.ndarray,
    dates: list[dt.date],
    *,
    frequencies: tuple[tuple[str, int], ...] = (
        ("daily", 1),
        ("weekly", 1),
        ("every_n", 10),
        ("monthly", 1),
    ),
    higher_is_better: bool = True,
    config: TurnoverConfig | None = None,
) -> dict[str, Any]:
    out_rows = []
    details = {}
    for freq, n in frequencies:
        res = turnover_analysis(
            factor,
            dates,
            rebalance_frequency=freq,
            every_n=n,
            higher_is_better=higher_is_better,
            config=config,
        )
        label = f"{freq}" if freq != "every_n" else f"every_{n}"
        details[label] = res["summary"]
        out_rows.append({"frequency": label, **{k: v for k, v in res["summary"].items() if k not in ("cost_assumption",)}})
    return {"summary": {"comparison": out_rows}, "details": details}
