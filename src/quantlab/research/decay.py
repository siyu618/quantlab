"""Factor decay: IC across horizons, autocorrelation, rank stability, turnover/cost."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from quantlab.research.common import pearson_rows, rank_rows, round_or_none
from quantlab.research.turnover import TurnoverConfig, roundtrip_cost_rates

DEFAULT_DECAY_HORIZONS = (1, 2, 3, 5, 10, 20, 40, 60)


@dataclass
class DecayConfig:
    horizons: tuple[int, ...] = DEFAULT_DECAY_HORIZONS
    top_fraction: float = 0.10
    top_n: int | None = None
    half_life_r2_min: float = 0.5
    cost: TurnoverConfig | None = None


def _turnover_for_horizon(
    ranks: np.ndarray,
    dates: list[dt.date],
    horizon: int,
    *,
    top_fraction: float,
    top_n: int | None,
    cfg: TurnoverConfig,
) -> dict[str, Any]:
    Tw, S = ranks.shape
    if Tw <= horizon:
        return {"n_rebalances": 0}
    valid = np.isfinite(ranks)
    n_valid = valid.sum(axis=1)
    if top_n is not None:
        member = valid & (ranks > (n_valid[:, None] - int(top_n)))
    else:
        threshold = (1.0 - float(top_fraction)) * n_valid
        member = valid & (ranks > threshold[:, None])
    rebal = np.arange(0, Tw, horizon)
    buy, sell, rt = roundtrip_cost_rates(dates, cfg)
    turnovers: list[float] = []
    costs: list[float] = []
    for i in range(1, len(rebal)):
        a = member[rebal[i - 1]]
        b = member[rebal[i]]
        na = int(a.sum())
        if na == 0:
            continue
        inter = int((a & b).sum())
        to = 1.0 - inter / na
        turnovers.append(to)
        costs.append(to * float(rt[rebal[i]]))
    rebalances_per_year = 252.0 / horizon
    mean_to = float(np.mean(turnovers)) if turnovers else None
    mean_cost = float(np.mean(costs)) if costs else None
    return {
        "n_rebalances": len(turnovers),
        "turnover_one_way": round_or_none(mean_to),
        "annualized_turnover": round_or_none(mean_to * rebalances_per_year if mean_to is not None else None, 3),
        "cost_drag_per_rebalance": round_or_none(mean_cost, 8),
        "annualized_cost_drag": round_or_none(
            mean_cost * rebalances_per_year if mean_cost is not None else None, 6
        ),
        "roundtrip_cost_rate": round_or_none(float(np.mean(rt)) if len(rt) else None, 8),
    }


def _autocorr_for_lag(a: np.ndarray, lag: int, *, rank: bool = False) -> dict[str, float | None]:
    if lag <= 0 or lag >= a.shape[0]:
        return {"mean": None, "std": None, "n_dates": 0}
    left = a[:-lag]
    right = a[lag:]
    mask = np.isfinite(left) & np.isfinite(right)
    corr = pearson_rows(left, right, mask=mask, min_count=10)
    corr = corr[np.isfinite(corr)]
    if corr.size == 0:
        return {"mean": None, "std": None, "n_dates": 0}
    return {
        "mean": float(corr.mean()),
        "std": float(corr.std(ddof=1)) if corr.size > 1 else 0.0,
        "n_dates": int(corr.size),
    }


def _estimate_half_life(
    horizons: list[int], values: list[float | None], *, r2_min: float
) -> dict[str, Any]:
    pts = [(h, v) for h, v in zip(horizons, values, strict=True) if v is not None and abs(v) > 1e-8]
    if len(pts) < 3:
        return {"half_life_days": None, "status": "insufficient_horizons"}
    sign = 1.0 if pts[0][1] > 0 else -1.0
    same = [(h, v) for h, v in pts if v * sign > 0]
    if len(same) < 3:
        return {"half_life_days": None, "status": "no_consistent_sign"}
    x = np.array([h for h, _ in same], dtype=np.float64)
    y = np.log(np.abs(np.array([v for _, v in same], dtype=np.float64)))
    slope, intercept = np.polyfit(x, y, 1)
    if slope >= 0:
        return {"half_life_days": None, "status": "no_decay", "log_slope": float(slope)}
    pred = intercept + slope * x
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - float(((y - pred) ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
    if r2 < r2_min:
        return {"half_life_days": None, "status": "poor_fit", "r2": float(r2), "log_slope": float(slope)}
    return {
        "half_life_days": float(math.log(2.0) / (-slope)),
        "status": "estimated",
        "r2": float(r2),
        "log_slope": float(slope),
    }


def decay_analysis(
    factor: np.ndarray,
    dates: list[dt.date],
    *,
    ic_by_horizon: dict[int, float | None],
    rank_ic_by_horizon: dict[int, float | None],
    spread_by_horizon: dict[int, float | None] | None = None,
    horizon_of_interest: int = 5,
    config: DecayConfig | None = None,
    precomputed_ranks: np.ndarray | None = None,
) -> dict[str, Any]:
    cfg = config or DecayConfig()
    cost_cfg = cfg.cost or TurnoverConfig()
    times = sorted(cfg.horizons)
    ranks = precomputed_ranks if precomputed_ranks is not None else rank_rows(factor)
    rows: list[dict[str, Any]] = []
    for h in times:
        ac = _autocorr_for_lag(factor, h)
        rac = _autocorr_for_lag(ranks, h)
        to = _turnover_for_horizon(
            ranks,
            dates,
            h,
            top_fraction=cfg.top_fraction,
            top_n=cfg.top_n,
            cfg=cost_cfg,
        )
        rows.append(
            {
                "horizon": int(h),
                "ic_mean": round_or_none(ic_by_horizon.get(h)),
                "rank_ic_mean": round_or_none(rank_ic_by_horizon.get(h)),
                "spread_top_minus_bottom": round_or_none(
                    (spread_by_horizon or {}).get(h)
                ),
                "factor_autocorrelation": round_or_none(ac["mean"]),
                "factor_autocorrelation_std": round_or_none(ac["std"]),
                "rank_autocorrelation": round_or_none(rac["mean"]),
                "rank_stability": round_or_none(rac["mean"]),
                "n_dates_autocorr": int(ac["n_dates"]),
                **{k: v for k, v in to.items()},
            }
        )
    rank_ics = [rank_ic_by_horizon.get(h) for h in times]
    ics = [ic_by_horizon.get(h) for h in times]
    half_rank = _estimate_half_life(times, rank_ics, r2_min=cfg.half_life_r2_min)
    half_ic = _estimate_half_life(times, ics, r2_min=cfg.half_life_r2_min)
    finite_rank = [(h, v) for h, v in zip(times, rank_ics, strict=True) if v is not None and math.isfinite(v)]
    peak = max(finite_rank, key=lambda x: abs(x[1])) if finite_rank else None
    # exploratory recommendation only: horizon where |rank IC| >= 50% of peak and same sign
    recommended: list[int] = []
    if peak and abs(peak[1]) > 0:
        for h, v in finite_rank:
            if v * peak[1] > 0 and abs(v) >= 0.5 * abs(peak[1]):
                recommended.append(h)
    summary = {
        "horizons": times,
        "peak_rank_ic_horizon_exploratory": int(peak[0]) if peak else None,
        "peak_rank_ic_exploratory": round_or_none(peak[1]) if peak else None,
        "horizons_at_least_half_peak_exploratory": recommended,
        "half_life_rank_ic": half_rank,
        "half_life_ic": half_ic,
        "cost_assumption": {
            "top_fraction": cfg.top_fraction,
            "top_n": cfg.top_n,
            "commission_rate": cost_cfg.commission_rate,
            "slippage_rate": cost_cfg.slippage_rate,
            "stamp_duty_mode": cost_cfg.stamp_duty_mode,
            "transfer_fee_mode": cost_cfg.transfer_fee_mode,
            "cost_multiplier": cost_cfg.cost_multiplier,
        },
        "warning": (
            "Peak horizon and half-life are in-sample exploratory diagnostics; selecting the "
            "best horizon on the full sample is not out-of-sample validation."
        ),
    }
    frame = pl.DataFrame(rows) if rows else pl.DataFrame()
    return {"summary": summary, "frame": frame, "rows": rows}
