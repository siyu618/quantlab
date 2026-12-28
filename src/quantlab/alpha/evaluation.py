"""Alpha signal evaluation: IC, quantile spreads, turnover, yearly stability."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np

from quantlab.alpha.base import AlphaDataset
from quantlab.alpha.weighting import _rank01, hac_t_and_p


def evaluate_scores(
    dataset: AlphaDataset,
    scores: np.ndarray,
    date_indices: np.ndarray,
    *,
    top_n: int = 30,
    n_groups: int = 5,
    min_names: int = 40,
) -> dict[str, Any]:
    """Evaluate alpha scores on the given dates using dataset forward returns."""
    idx = np.asarray(date_indices, dtype=np.int64)
    if scores.shape[0] != len(idx):
        raise ValueError("scores rows must align with date_indices")
    ic_vals: list[float] = []
    ric_vals: list[float] = []
    group_rets: dict[int, list[float]] = defaultdict(list)
    top_ret: list[float] = []
    ew_ret: list[float] = []
    top_sets: list[set[int]] = []
    yearly: dict[int, list[float]] = defaultdict(list)
    for j, di in enumerate(idx):
        ii = int(di)
        sc = scores[j]
        y = dataset.forward_return[ii].astype(np.float64)
        ok = dataset.eligible[ii] & np.isfinite(sc) & np.isfinite(y)
        cols = np.flatnonzero(ok)
        if len(cols) < min_names:
            continue
        s = sc[cols].astype(np.float64)
        yy = y[cols]
        if np.std(s) <= 0 or np.std(yy) <= 0:
            continue
        ic = float(np.corrcoef(s, yy)[0, 1])
        rs = _rank01(s)
        ry = _rank01(yy)
        ric = float(np.corrcoef(rs, ry)[0, 1]) if np.std(rs) > 0 and np.std(ry) > 0 else np.nan
        if np.isfinite(ic):
            ic_vals.append(ic)
        if np.isfinite(ric):
            ric_vals.append(ric)
            yearly[dataset.dates[ii].year].append(ric)
        # quantile groups by score ascending -> group n_groups = highest score
        order = np.argsort(s, kind="mergesort")
        gs = np.array_split(order, int(n_groups))
        for gi, grp in enumerate(gs):
            if len(grp):
                group_rets[gi + 1].append(float(yy[grp].mean()))
        k = min(int(top_n), len(cols))
        top_cols = cols[order[-k:]]
        top_ret.append(float(y[top_cols].mean()))
        ew_ret.append(float(yy.mean()))
        top_sets.append(set(top_cols.tolist()))
    n = len(ric_vals)
    if n == 0:
        return {"n_dates": 0, "horizon_days": dataset.horizon}
    ric_arr = np.asarray(ric_vals, dtype=np.float64)
    ic_arr = np.asarray(ic_vals, dtype=np.float64) if ic_vals else np.array([np.nan])
    t, p = hac_t_and_p(ric_vals, max(int(dataset.horizon) - 1, 0))
    sd = float(ric_arr.std(ddof=1)) if n > 1 else None
    # turnover of top-k set between consecutive evaluation dates
    overlaps = []
    for a, b in zip(top_sets[:-1], top_sets[1:], strict=True):
        if a and b:
            overlaps.append(1.0 - len(a & b) / max(len(a | b), 1))
    group_mean = {g: float(np.mean(v)) for g, v in sorted(group_rets.items()) if v}
    spread = None
    if group_mean:
        hi = group_mean.get(max(group_mean))
        lo = group_mean.get(min(group_mean))
        if hi is not None and lo is not None:
            spread = hi - lo
    # monotonicity: fraction of adjacent group increases
    gm = [group_mean[g] for g in sorted(group_mean)]
    mono = None
    if len(gm) >= 2:
        mono = float(sum(1 for a, b in zip(gm[:-1], gm[1:], strict=True) if b >= a) / (len(gm) - 1))
    yearly_mean = {str(y): float(np.mean(v)) for y, v in sorted(yearly.items()) if v}
    yearly_consistency = None
    if yearly_mean:
        sign = 1 if ric_arr.mean() >= 0 else -1
        yearly_consistency = float(
            sum(1 for v in yearly_mean.values() if (v >= 0) == (sign > 0)) / len(yearly_mean)
        )
    return {
        "n_dates": n,
        "horizon_days": dataset.horizon,
        "mean_ic": float(np.nanmean(ic_arr)),
        "mean_rank_ic": float(ric_arr.mean()),
        "rank_ic_std": sd,
        "rank_icir": float(ric_arr.mean() / sd) if sd and sd > 0 else None,
        "rank_ic_hac_t": t,
        "rank_ic_hac_p": p,
        "quantile_returns": group_mean,
        "top_minus_bottom": spread,
        "monotonicity": mono,
        "top_n": int(top_n),
        "top_n_mean_forward_return": float(np.mean(top_ret)) if top_ret else None,
        "ew_universe_mean_forward_return": float(np.mean(ew_ret)) if ew_ret else None,
        "average_top_turnover": float(np.mean(overlaps)) if overlaps else None,
        "yearly_rank_ic": yearly_mean,
        "yearly_sign_consistency": yearly_consistency,
    }


def summarize_signal_evaluation(ev: dict[str, Any]) -> list[str]:
    lines = [
        f"dates={ev.get('n_dates')} horizon={ev.get('horizon_days')} "
        f"RankIC={ev.get('mean_rank_ic')} HAC t={ev.get('rank_ic_hac_t')}",
    ]
    return lines
