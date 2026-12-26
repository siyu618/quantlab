"""Deterministic selection & point-in-time risk-filter helpers (Phase 3.1).

Kept separate from the engine core so the trading/accounting rules stay intact.
All randomness is derived from ``(random_seed, signal_date)`` so the same
config reproduces the same selections and past selections never depend on
future bars (permutations/sampling are computed from the signal-date universe
only).  Risk filters use signal-date information only: trailing bar presence,
signal-date close, trailing average amount, and backward-looking reversal_20 /
volatility_20 factor values.  No future delisting/ST status is used to exclude.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any

import numpy as np


def seeded_rng(seed: int, signal_date: dt.date) -> np.random.Generator:
    """Deterministic Generator keyed by the experiment seed and signal date."""
    ss = np.random.SeedSequence([int(seed) & 0xFFFFFFFF, int(signal_date.toordinal())])
    return np.random.Generator(np.random.PCG64(ss))


def seeded_permutation(n: int, seed: int, signal_date: dt.date) -> np.ndarray:
    """Uniform random permutation of ``range(n)`` (deterministic per seed/date)."""
    if n <= 0:
        return np.array([], dtype=np.int64)
    return seeded_rng(seed, signal_date).permutation(n).astype(np.int64)


def align_values(
    col_sorted: np.ndarray | None,
    val_sorted: np.ndarray | None,
    cols: np.ndarray,
) -> np.ndarray:
    """Align values keyed by sorted dense column ids to ``cols`` (NaN when absent)."""
    out = np.full(len(cols), np.nan, dtype=np.float64)
    if col_sorted is None or val_sorted is None or len(col_sorted) == 0 or len(cols) == 0:
        return out
    pos = np.searchsorted(col_sorted, cols)
    pos_clipped = np.clip(pos, 0, len(col_sorted) - 1)
    found = (pos < len(col_sorted)) & (col_sorted[pos_clipped] == cols)
    out[found] = val_sorted[pos_clipped[found]]
    return out


def risk_filter_active(config: Any) -> bool:
    return bool(
        config.filter_exclude_reversal_top_n > 0
        or config.filter_exclude_reversal_top_pct > 0
        or config.filter_exclude_low_liquidity_pct > 0
        or config.filter_exclude_high_volatility_pct > 0
        or config.filter_exclude_recent_gap_days > 0
        or config.filter_exclude_recent_resume_gap > 0
        or config.filter_exclude_decline_pct > 0
        or config.filter_exclude_price_below > 0
        or config.filter_exclude_long_suspension_run > 0
    )


def _top_k_mask(
    cols: np.ndarray,
    values: np.ndarray,
    k: int,
    *,
    descending: bool,
) -> np.ndarray:
    """Mask the top-``k`` finite values (deterministic tie-break by column id)."""
    mask = np.zeros(len(cols), dtype=bool)
    finite = np.isfinite(values)
    idx = np.flatnonzero(finite)
    if k <= 0 or idx.size == 0:
        return mask
    order = np.lexsort((cols[idx], -values[idx] if descending else values[idx]))
    take = idx[order[: min(k, idx.size)]]
    mask[take] = True
    return mask


def risk_filter_exclusions(
    cols: np.ndarray,
    *,
    signal_date: dt.date,
    reversal_vals: np.ndarray | None,
    volatility_vals: np.ndarray | None,
    amount20_vals: np.ndarray | None,
    close_vals: np.ndarray | None = None,
    present: np.ndarray | None = None,
    date_to_cal_row: dict[dt.date, int] | None,
    config: Any,
) -> tuple[np.ndarray, Counter]:
    """Return (excluded_mask aligned to ``cols``, reason counts).

    ``cols`` are the base-eligible (point-in-time universe-filtered) candidates
    at the signal date, sorted by dense column id.  The cross-sectional
    percentile / top-N filters are computed on this eligible universe.
    """
    n = len(cols)
    excluded = np.zeros(n, dtype=bool)
    reasons: Counter = Counter()
    if n == 0:
        return excluded, reasons

    def _exclude(mask: np.ndarray, label: str) -> None:
        nonlocal excluded
        m = mask & ~excluded
        if m.any():
            reasons[label] += int(m.sum())
            excluded = excluded | m

    rev = reversal_vals if reversal_vals is not None else np.full(n, np.nan)
    if config.filter_exclude_reversal_top_n > 0:
        _exclude(
            _top_k_mask(cols, rev, int(config.filter_exclude_reversal_top_n), descending=True),
            "exclude_reversal_top_n",
        )
    if config.filter_exclude_reversal_top_pct > 0:
        finite = int(np.isfinite(rev).sum())
        k = int(np.floor(finite * float(config.filter_exclude_reversal_top_pct) / 100.0))
        _exclude(_top_k_mask(cols, rev, k, descending=True), "exclude_reversal_top_pct")
    if config.filter_exclude_decline_pct > 0:
        # reversal_20 = -(20-observation return); decline > X% <=> reversal > X/100.
        threshold = float(config.filter_exclude_decline_pct) / 100.0
        _exclude(
            np.isfinite(rev) & (rev > threshold + 1e-12),
            "exclude_decline_over_pct",
        )
    if config.filter_exclude_price_below > 0:
        px = close_vals if close_vals is not None else np.full(n, np.nan)
        _exclude(np.isfinite(px) & (px < float(config.filter_exclude_price_below)), "exclude_price_below")
    if config.filter_exclude_low_liquidity_pct > 0:
        amt = amount20_vals if amount20_vals is not None else np.full(n, np.nan)
        finite = int(np.isfinite(amt).sum())
        k = int(np.floor(finite * float(config.filter_exclude_low_liquidity_pct) / 100.0))
        _exclude(_top_k_mask(cols, amt, k, descending=False), "exclude_low_liquidity_pct")
    if config.filter_exclude_high_volatility_pct > 0:
        vol = volatility_vals if volatility_vals is not None else np.full(n, np.nan)
        finite = int(np.isfinite(vol).sum())
        k = int(np.floor(finite * float(config.filter_exclude_high_volatility_pct) / 100.0))
        _exclude(_top_k_mask(cols, vol, k, descending=True), "exclude_high_volatility_pct")
    if present is not None and date_to_cal_row is not None:
        r = date_to_cal_row.get(signal_date)
        if r is not None:
            if config.filter_exclude_recent_gap_days > 0:
                look = int(config.filter_exclude_recent_gap_days)
                lo = max(0, r - look + 1)
                win = present[lo : r + 1][:, cols]
                missing_any = (~win).any(axis=0) if win.size else np.zeros(n, dtype=bool)
                _exclude(missing_any, "exclude_recent_gap")
            if config.filter_exclude_long_suspension_run > 0:
                run = int(config.filter_exclude_long_suspension_run)
                look = int(config.filter_exclude_long_suspension_lookback)
                lo = max(0, r - look + 1)
                win = present[lo : r + 1][:, cols]
                if win.shape[0] >= run and win.shape[1] == n:
                    miss = (~win).astype(np.int32)
                    cs = np.vstack([np.zeros((1, n), dtype=np.int32), np.cumsum(miss, axis=0)])
                    sums = cs[run:] - cs[:-run]
                    had_long = (sums >= run).any(axis=0)
                    _exclude(had_long, "exclude_long_suspension")
            if config.filter_exclude_recent_resume_gap > 0:
                gap = int(config.filter_exclude_recent_resume_gap)
                look = int(config.filter_exclude_recent_resume_lookback)
                lo = max(0, r - look + 1)
                win = present[lo : r + 1][:, cols]
                if win.shape[0] >= gap and win.shape[1] == n:
                    miss = (~win).astype(np.int32)
                    cs = np.vstack([np.zeros((1, n), dtype=np.int32), np.cumsum(miss, axis=0)])
                    sums = cs[gap:] - cs[:-gap]
                    had_run = (sums >= gap).any(axis=0)
                    has_bar_now = win[-1]
                    _exclude(had_run & has_bar_now, "exclude_recent_resume")
    return excluded, reasons


def assign_buckets(
    values: np.ndarray, cols: np.ndarray, n_buckets: int, *, descending: bool = False
) -> np.ndarray:
    """Assign equal-count buckets (1..n_buckets) to finite values.

    Rows with non-finite values get 0 (unassigned).  Ordering is deterministic:
    ascending (or descending) value with column-id tie-break.  Bucket sizes
    differ by at most one; bucket 1 is the lowest (or highest if descending)
    values.
    """
    n = len(values)
    out = np.zeros(n, dtype=np.int32)
    finite = np.isfinite(values)
    idx = np.flatnonzero(finite)
    m = len(idx)
    if m == 0 or n_buckets < 1:
        return out
    key = -values[idx] if descending else values[idx]
    order = np.lexsort((cols[idx], key))
    ranks = np.empty(m, dtype=np.int64)
    ranks[order] = np.arange(m, dtype=np.int64)
    buckets = np.minimum(ranks * n_buckets // m, n_buckets - 1) + 1
    out[idx] = buckets.astype(np.int32)
    return out


def matched_random_pick(
    *,
    target_cols: np.ndarray,
    candidate_cols: np.ndarray,
    bucket_arrays: list[np.ndarray],
    seed: int,
    signal_date: dt.date,
    n_pick: int,
) -> tuple[np.ndarray, dict[str, int]]:
    """Draw matched random peers for ``target_cols`` from ``candidate_cols``.

    ``bucket_arrays`` are aligned to ``candidate_cols`` (same length/order);
    target buckets are looked up by matching column id.  Returns
    (picked_cols, stats).  Fallback order when a joint cell is too small:
    same bucket on the first variable, then uniform from remaining candidates.
    The target stocks themselves are excluded from the candidate pool.
    """
    stats = {"exact": 0, "fallback_first_var": 0, "fallback_uniform": 0, "targets": int(len(target_cols))}
    if len(target_cols) == 0:
        return np.array([], dtype=np.int64), stats
    cand_cols = np.asarray(candidate_cols, dtype=np.int64)
    # exclude target names from the peer pool
    target_set = set(int(c) for c in target_cols)
    keep = np.array([int(c) not in target_set for c in cand_cols], dtype=bool)
    pool_cols = cand_cols[keep]
    pool_buckets = [b[keep] for b in bucket_arrays]
    col_to_pos = {int(c): i for i, c in enumerate(cand_cols)}
    # target bucket tuples
    target_tuples = []
    for c in target_cols:
        pos = col_to_pos.get(int(c))
        if pos is None:
            target_tuples.append(tuple(-1 for _ in bucket_arrays))
        else:
            target_tuples.append(tuple(int(b[pos]) for b in bucket_arrays))
    rng = seeded_rng(seed, signal_date)
    picked: list[int] = []
    picked_set: set[int] = set()

    def _choose(pool_idx: np.ndarray, k: int) -> list[int]:
        if len(pool_idx) == 0 or k <= 0:
            return []
        perm = rng.permutation(len(pool_idx))[:k]
        return [int(pool_cols[int(pool_idx[j])]) for j in perm]

    # group targets by bucket tuple (deterministic order)
    groups: dict[tuple[int, ...], list[int]] = {}
    for pos_t, tup in enumerate(target_tuples):
        groups.setdefault(tup, []).append(int(target_cols[pos_t]))
    # precompute index arrays per tuple and per first-variable bucket
    tuple_to_pool: dict[tuple[int, ...], np.ndarray] = {}
    if len(pool_cols):
        all_tuples = list(zip(*[b.tolist() for b in pool_buckets], strict=True)) if pool_buckets else []
        for i, tup in enumerate(all_tuples):
            tuple_to_pool.setdefault(tup, []).append(i)  # type: ignore[arg-type]
        tuple_to_pool = {k: np.asarray(v, dtype=np.int64) for k, v in tuple_to_pool.items()}
    first_to_pool: dict[int, np.ndarray] = {}
    if len(pool_cols) and pool_buckets:
        first = pool_buckets[0]
        for i in range(len(pool_cols)):
            first_to_pool.setdefault(int(first[i]), []).append(i)  # type: ignore[arg-type]
        first_to_pool = {k: np.asarray(v, dtype=np.int64) for k, v in first_to_pool.items()}
    all_pool = np.arange(len(pool_cols), dtype=np.int64)

    for tup in sorted(groups.keys()):
        need = len(groups[tup])
        available_exact = [
            i
            for i in tuple_to_pool.get(tup, np.array([], dtype=np.int64)).tolist()
            if int(pool_cols[int(i)]) not in picked_set
        ]
        take = _choose(np.asarray(available_exact, dtype=np.int64), min(need, len(available_exact)))
        picked.extend(take)
        picked_set.update(take)
        stats["exact"] += len(take)
        need -= len(take)
        if need > 0:
            first_b = tup[0] if tup else -1
            avail_first = [
                i
                for i in first_to_pool.get(first_b, np.array([], dtype=np.int64)).tolist()
                if int(pool_cols[int(i)]) not in picked_set
            ]
            take2 = _choose(np.asarray(avail_first, dtype=np.int64), min(need, len(avail_first)))
            picked.extend(take2)
            picked_set.update(take2)
            stats["fallback_first_var"] += len(take2)
            need -= len(take2)
        if need > 0:
            avail_all = [
                int(i) for i in all_pool.tolist() if int(pool_cols[int(i)]) not in picked_set
            ]
            take3 = _choose(np.asarray(avail_all, dtype=np.int64), min(need, len(avail_all)))
            picked.extend(take3)
            picked_set.update(take3)
            stats["fallback_uniform"] += len(take3)
    picked_arr = np.asarray(picked[:n_pick], dtype=np.int64)
    return picked_arr, stats


def _rank01_series(values: np.ndarray) -> np.ndarray:
    out = np.full(len(values), np.nan, dtype=np.float64)
    ok = np.isfinite(values)
    n = int(ok.sum())
    if n == 0:
        return out
    order = np.argsort(values[ok], kind="mergesort")
    ranks = np.empty(n, dtype=np.float64)
    ranks[order] = (np.arange(n, dtype=np.float64) + 0.5) / n
    out[ok] = ranks
    return out


def matched_random_pick_nearest(
    *,
    target_cols: np.ndarray,
    candidate_cols: np.ndarray,
    target_values: list[np.ndarray],
    candidate_values: list[np.ndarray],
    target_industry: np.ndarray | None = None,
    candidate_industry: np.ndarray | None = None,
    seed: int,
    signal_date: dt.date,
    n_pick: int,
    max_distance: float = 0.0,
) -> tuple[np.ndarray, dict[str, float]]:
    """Nearest-neighbour matched random peers in normalized quantile space.

    Each numeric matching variable is mapped to its PIT cross-sectional
    percentile rank over the candidate universe; the distance between a target
    and a candidate is the root-mean-square rank difference (0..1).  When an
    industry is provided, candidates are restricted to the same industry first.
    If ``max_distance > 0`` and the nearest available candidate exceeds it, the
    target is marked unmatched and skipped (never silently substituted with a
    far-away peer).  Targets are excluded from the peer pool.
    """
    stats: dict[str, float] = {
        "exact": 0, "fallback_first_var": 0, "fallback_uniform": 0,
        "targets": int(len(target_cols)), "unmatched": 0, "nearest_picked": 0,
        "distance_sum": 0.0, "distance_max": 0.0, "distance_sq_sum": 0.0,
        "industry_mismatch": 0.0,
    }
    if len(target_cols) == 0:
        return np.array([], dtype=np.int64), stats
    cand_cols = np.asarray(candidate_cols, dtype=np.int64)
    target_set = set(int(c) for c in target_cols)
    keep = np.array([int(c) not in target_set for c in cand_cols], dtype=bool)
    pool_cols = cand_cols[keep]
    if len(pool_cols) == 0:
        stats["unmatched"] = float(len(target_cols))
        return np.array([], dtype=np.int64), stats
    # normalized rank values over the *pool* cross-section (PIT per date)
    pool_ranks: list[np.ndarray] = []
    for vals in candidate_values:
        arr = np.asarray(vals, dtype=np.float64)[keep]
        r = _rank01_series(arr)
        # missing candidate value -> neutral 0.5 only when the pool lacks data;
        # prefer excluding such candidates entirely
        if np.isnan(r).any():
            r = np.where(np.isnan(r), 0.5, r)
        pool_ranks.append(r)
    target_ranks: list[np.ndarray] = []
    for tvals, cvals in zip(target_values, candidate_values, strict=True):
        ref = np.asarray(cvals, dtype=np.float64)
        finite = np.sort(ref[np.isfinite(ref)])
        tv = np.asarray(tvals, dtype=np.float64)
        if len(finite) == 0:
            target_ranks.append(np.full(len(tv), 0.5))
            continue
        # percentile position within candidate distribution
        pos = np.searchsorted(finite, tv, side="left") / max(len(finite), 1)
        target_ranks.append(np.where(np.isfinite(tv), pos, 0.5))
    if candidate_industry is not None and target_industry is not None:
        cand_ind = np.asarray(candidate_industry)[keep].astype(str)
        tgt_ind = np.asarray(target_industry).astype(str)
    else:
        cand_ind = None
        tgt_ind = None
    rng = seeded_rng(seed, signal_date)
    picked: list[int] = []
    used = np.zeros(len(pool_cols), dtype=bool)
    for ti, _col in enumerate(target_cols):
        mask = ~used
        if cand_ind is not None and tgt_ind is not None:
            same = cand_ind == tgt_ind[ti]
            if same.any() and (mask & same).any():
                mask &= same
            else:
                stats["industry_mismatch"] += 1.0
        if not mask.any():
            stats["unmatched"] += 1.0
            continue
        d2 = np.zeros(len(pool_cols), dtype=np.float64)
        for tr, pr in zip(target_ranks, pool_ranks, strict=True):
            diff = pr - float(tr[ti])
            d2 += diff * diff
        d2 /= max(len(pool_ranks), 1)
        dist = np.sqrt(np.maximum(d2, 0.0))
        dist = np.where(mask, dist, np.inf)
        # deterministic jitter for ties
        jitter = rng.random(len(pool_cols)) * 1e-9
        best = int(np.argmin(dist + jitter))
        best_d = float(dist[best])
        if max_distance > 0 and best_d > max_distance:
            stats["unmatched"] += 1.0
            continue
        used[best] = True
        picked.append(int(pool_cols[best]))
        stats["nearest_picked"] += 1.0
        stats["distance_sum"] += best_d
        stats["distance_max"] = max(float(stats["distance_max"]), best_d)
        stats["distance_sq_sum"] += best_d * best_d
    return np.asarray(picked[:n_pick], dtype=np.int64), stats
