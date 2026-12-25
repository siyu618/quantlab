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
