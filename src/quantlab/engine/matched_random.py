"""Matched random controls: deterministic nearest vs randomized matched sampling.

Phase 4.1 P1 fix: the Phase 4 engine ``matched_random_pick_nearest`` perturbs
distances by only 1e-9 seeded jitter, so seeds almost always produce the same
selection (documented in study 002: seed 1 == seed 0).  This module makes the
two control semantics explicit and records honest diagnostics:

- ``deterministic_nearest_match``: per target, pick the nearest eligible peer
  (smallest deterministic column id breaks ties).  Seed is recorded but does
  not change the selection.
- ``randomized_matched_sampling``: per target, draw uniformly (or weighted by
  inverse distance) from the eligible candidate pool satisfying the same
  matching constraints (same industry when an industry variable is supplied,
  match distance <= max_distance).  Deterministic per (seed, date); different
  seeds give valid different controls when multiple candidates exist.

Diagnostics per date: target count, candidate pool size, eligible-pool size,
matched/unmatched counts, mean/max match error (normalized rank RMS distance),
unique selected names, effective independent draws (number of selections made
from an eligible pool of size > 1; duplicate picks are never counted as
independent), industry mismatches, missing-value exclusions.  Aggregates and a
Jaccard overlap vs deterministic nearest are included.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np


def _rank01_row(row: np.ndarray) -> np.ndarray:
    out = np.full(row.shape, np.nan, dtype=np.float64)
    ok = np.isfinite(row)
    n = int(ok.sum())
    if n == 0:
        return out
    vals = row[ok]
    order = np.argsort(vals, kind="mergesort")
    sv = vals[order]
    ranks = np.empty(n, dtype=np.float64)
    i = 0
    while i < n:
        j = i + 1
        while j < n and sv[j] == sv[i]:
            j += 1
        ranks[i:j] = 0.5 * (i + j - 1)
        i = j
    inv = np.empty(n, dtype=np.int64)
    inv[order] = np.arange(n)
    out[ok] = ranks[inv] / max(n - 1, 1)
    return out


def _rng(seed: int, date_str: str) -> np.random.Generator:
    try:
        ordv = dt.date.fromisoformat(date_str).toordinal()
    except Exception:  # noqa: BLE001
        ordv = abs(hash(date_str)) % (2**31)
    ss = np.random.SeedSequence([int(seed) & 0xFFFFFFFF, int(ordv) & 0xFFFFFFFF])
    return np.random.Generator(np.random.PCG64(ss))


def select_targets(
    target_values: np.ndarray,
    eligibility: np.ndarray,
    *,
    top_n: int,
    direction: str = "ascending",
) -> list[list[int]]:
    """Deterministic target selection per date (rank tie-break by column id)."""
    n_dates, n_syms = target_values.shape
    out: list[list[int]] = []
    for i in range(n_dates):
        ok = eligibility[i] & np.isfinite(target_values[i])
        idx = np.flatnonzero(ok)
        if len(idx) == 0:
            out.append([])
            continue
        vals = target_values[i][idx]
        order = np.lexsort((idx, vals if direction == "ascending" else -vals))
        out.append([int(idx[j]) for j in order[: min(int(top_n), len(idx))]])
    return out


def _date_diagnostics(
    *,
    n_targets: int,
    candidate_pool: int,
    matched: int,
    unmatched: int,
    errors: list[float],
    eligible_pool_sizes: list[int],
    unique_selected: int,
    effective_draws: int,
    industry_mismatch: int,
    missing_excluded: int,
    forced_nearest: int,
) -> dict[str, Any]:
    return {
        "n_targets": int(n_targets),
        "candidate_pool_size": int(candidate_pool),
        "matched": int(matched),
        "unmatched": int(unmatched),
        "match_rate": (float(matched) / n_targets) if n_targets else None,
        "match_error_mean": float(np.mean(errors)) if errors else None,
        "match_error_max": float(np.max(errors)) if errors else None,
        "match_error_p50": float(np.median(errors)) if errors else None,
        "eligible_pool_size_mean": float(np.mean(eligible_pool_sizes)) if eligible_pool_sizes else None,
        "eligible_pool_size_min": int(np.min(eligible_pool_sizes)) if eligible_pool_sizes else None,
        "eligible_pool_size_max": int(np.max(eligible_pool_sizes)) if eligible_pool_sizes else None,
        "n_unique_selected": int(unique_selected),
        "effective_independent_draws": int(effective_draws),
        "industry_mismatch": int(industry_mismatch),
        "missing_excluded": int(missing_excluded),
        "forced_nearest_fallback": int(forced_nearest),
    }


def _one_date(
    *,
    mode: str,
    target_cols: list[int],
    target_values: np.ndarray,
    match_vars: dict[str, np.ndarray],
    eligibility: np.ndarray,
    industry_row: np.ndarray | None,
    max_distance: float,
    rng: np.random.Generator,
    sampling: str,
    n_candidates: int,
    top_n: int,
) -> tuple[list[int], dict[str, Any]]:
    base_ok = eligibility & np.isfinite(target_values)
    for arr in match_vars.values():
        base_ok &= np.isfinite(arr)
    pool_mask = base_ok.copy()
    if target_cols:
        pool_mask[target_cols] = False
    pool_cols = np.flatnonzero(pool_mask)
    missing_excluded = int(np.sum(eligibility & ~base_ok))
    candidate_pool = int(len(pool_cols))
    if not target_cols:
        return [], _date_diagnostics(
            n_targets=0, candidate_pool=candidate_pool, matched=0, unmatched=0, errors=[],
            eligible_pool_sizes=[], unique_selected=0, effective_draws=0,
            industry_mismatch=0, missing_excluded=missing_excluded, forced_nearest=0,
        )
    # normalize variables over the eligible cross-section (targets + candidates)
    norm_targets: dict[str, np.ndarray] = {}
    norm_pool: dict[str, np.ndarray] = {}
    for name, arr in match_vars.items():
        ranks = _rank01_row(arr)
        # missing target value -> neutral 0.5
        tvals = np.where(np.isfinite(ranks[target_cols]), ranks[target_cols], 0.5)
        norm_targets[name] = tvals
        norm_pool[name] = np.where(np.isfinite(ranks[pool_cols]), ranks[pool_cols], 0.5) if candidate_pool else np.array([])
    ind_pool = industry_row[pool_cols].astype(str) if (industry_row is not None and candidate_pool) else None
    ind_targets = industry_row[target_cols].astype(str) if (industry_row is not None and target_cols) else None
    used = np.zeros(candidate_pool, dtype=bool)
    picked: list[int] = []
    errors: list[float] = []
    eligible_sizes: list[int] = []
    unmatched = 0
    industry_mismatch = 0
    effective_draws = 0
    forced = 0
    names = list(match_vars.keys())
    for ti, _tcol in enumerate(target_cols):
        avail = ~used
        if not avail.any():
            unmatched += 1
            continue
        if ind_pool is not None and ind_targets is not None:
            same = ind_pool == ind_targets[ti]
            if same.any() and (avail & same).any():
                avail = avail & same
            else:
                industry_mismatch += 1
        if names:
            # handle industry specially: it constrains, does not enter numeric distance
            d2 = np.zeros(candidate_pool, dtype=np.float64)
            n_var = 0
            for name in names:
                if name == "industry":
                    continue
                diff = norm_pool[name] - float(norm_targets[name][ti])
                d2 += diff * diff
                n_var += 1
            dist = np.sqrt(d2 / max(n_var, 1)) if n_var else np.zeros(candidate_pool)
        else:
            dist = np.zeros(candidate_pool)
        dist = np.where(avail, dist, np.inf)
        if not np.isfinite(dist).any():
            unmatched += 1
            continue
        within = avail & (dist <= float(max_distance)) if max_distance > 0 else avail
        pool_idx = np.flatnonzero(within)
        eligible_sizes.append(int(len(pool_idx)))
        if len(pool_idx) == 0:
            unmatched += 1
            continue
        if mode == "deterministic_nearest_match":
            # deterministic tie-break: smallest pool column id (pool_cols sorted ascending)
            best_local = int(pool_idx[np.argmin(dist[pool_idx])])
            chosen = int(pool_cols[best_local])
            best_d = float(dist[best_local])
        elif mode == "randomized_matched_sampling":
            cand = pool_idx
            if sampling == "weighted_nearest" or n_candidates > 0:
                order = cand[np.argsort(dist[cand], kind="mergesort")]
                if n_candidates > 0:
                    order = order[: min(int(n_candidates), len(order))]
                if sampling == "weighted_nearest":
                    dd = dist[order]
                    w = np.exp(-dd / max(float(max_distance) * 0.5, 1e-6))
                    if not np.isfinite(w).all() or w.sum() <= 0:
                        w = np.ones(len(order), dtype=np.float64)
                    probs = w / w.sum()
                    pick_pos = int(rng.choice(len(order), p=probs))
                    best_local = int(order[pick_pos])
                else:
                    best_local = int(order[int(rng.integers(0, len(order)))])
            else:
                best_local = int(cand[int(rng.integers(0, len(cand)))])
            chosen = int(pool_cols[best_local])
            best_d = float(dist[best_local])
            if len(pool_idx) > 1:
                effective_draws += 1
            else:
                forced += 1
        else:
            raise ValueError(f"unknown matched random mode {mode!r}")
        used[best_local] = True
        picked.append(chosen)
        errors.append(best_d)
        if len(picked) >= top_n:
            break
    diag = _date_diagnostics(
        n_targets=len(target_cols), candidate_pool=candidate_pool, matched=len(picked),
        unmatched=unmatched, errors=errors, eligible_pool_sizes=eligible_sizes,
        unique_selected=len(set(picked)), effective_draws=effective_draws,
        industry_mismatch=industry_mismatch, missing_excluded=missing_excluded,
        forced_nearest=forced,
    )
    return picked, diag


def run_matched_random(
    target_values: np.ndarray,
    match_vars: dict[str, np.ndarray],
    eligibility: np.ndarray,
    dates: list[str],
    *,
    mode: str,
    top_n: int,
    direction: str = "ascending",
    industry: np.ndarray | None = None,
    max_distance: float = 0.25,
    seed: int = 0,
    sampling: str = "random_eligible",
    n_candidates: int = 0,
    symbols: list[str] | None = None,
) -> dict[str, Any]:
    """Run matched random control selection over signal dates.

    Shapes: target_values/match_vars/eligibility/industry are [n_dates, n_syms]
    already restricted to signal dates.  ``industry`` categorical codes (0/NaN
    unknown); if ``"industry"`` is present in ``match_vars`` or an industry
    matrix is supplied it is used as a hard same-industry constraint when
    available.  ``match_vars`` should not include the "industry" entry (it is
    handled categorically); it is ignored for numeric distance.
    """
    n_dates, n_syms = target_values.shape
    targets = select_targets(target_values, eligibility, top_n=top_n, direction=direction)
    selections: dict[str, list[str]] = {}
    per_date: dict[str, Any] = {}
    for i in range(n_dates):
        rng = _rng(seed, dates[i])
        ind_row = industry[i] if industry is not None else None
        picked, diag = _one_date(
            mode=mode, target_cols=targets[i], target_values=target_values[i],
            match_vars={k: v[i] for k, v in match_vars.items() if k != "industry"},
            eligibility=eligibility[i], industry_row=ind_row, max_distance=max_distance,
            rng=rng, sampling=sampling, n_candidates=n_candidates, top_n=top_n,
        )
        per_date[dates[i]] = diag
        if symbols is not None:
            selections[dates[i]] = [symbols[c] for c in picked]
        else:
            selections[dates[i]] = [str(c) for c in picked]
    agg = _aggregate(per_date)
    return {
        "mode": mode,
        "seed": int(seed) if mode == "randomized_matched_sampling" else None,
        "seed_recorded": int(seed),
        "sampling": sampling if mode == "randomized_matched_sampling" else None,
        "top_n": int(top_n),
        "direction": direction,
        "max_distance": float(max_distance),
        "dates": list(dates),
        "selections": selections,
        "diagnostics": {"per_date": per_date, "aggregate": agg},
    }


def _aggregate(per_date: dict[str, Any]) -> dict[str, Any]:
    rows = list(per_date.values())
    n = len(rows)
    matched = sum(r["matched"] for r in rows)
    targets = sum(r["n_targets"] for r in rows)
    draws = sum(r["effective_independent_draws"] for r in rows)
    forced = sum(r["forced_nearest_fallback"] for r in rows)
    errs: list[float] = []
    for r in rows:
        if r["match_error_mean"] is not None and r["matched"] > 0:
            errs.append(float(r["match_error_mean"]))
    return {
        "n_dates": n,
        "n_targets": int(targets),
        "matched": int(matched),
        "unmatched": int(sum(r["unmatched"] for r in rows)),
        "match_rate": (matched / targets) if targets else None,
        "mean_date_match_error_mean": float(np.mean(errs)) if errs else None,
        "mean_date_match_error_max": float(np.mean([r["match_error_max"] for r in rows if r["match_error_max"] is not None])) if any(r["match_error_max"] is not None for r in rows) else None,
        "total_unique_selected": int(sum(r["n_unique_selected"] for r in rows)),
        "total_effective_independent_draws": int(draws),
        "forced_nearest_fallback": int(forced),
        "mean_candidate_pool_size": float(np.mean([r["candidate_pool_size"] for r in rows])) if rows else None,
        "mean_eligible_pool_size": float(np.mean([r["eligible_pool_size_mean"] for r in rows if r["eligible_pool_size_mean"] is not None])) if any(r["eligible_pool_size_mean"] is not None for r in rows) else None,
        "industry_mismatch": int(sum(r["industry_mismatch"] for r in rows)),
        "note": "effective_independent_draws counts selections made from an eligible pool > 1; duplicate/forced picks are not counted as independent draws",
    }


def jaccard_overlap(sel_a: dict[str, list[str]], sel_b: dict[str, list[str]]) -> dict[str, Any]:
    """Mean daily Jaccard overlap and identical-day share between two selections."""
    vals = []
    identical = 0
    n = 0
    for d, a in sel_a.items():
        b = sel_b.get(d, [])
        n += 1
        sa, sb = set(a), set(b)
        if sa == sb:
            identical += 1
        if sa or sb:
            vals.append(len(sa & sb) / len(sa | sb))
    return {
        "n_dates": n,
        "identical_day_share": (identical / n) if n else None,
        "mean_jaccard": float(np.mean(vals)) if vals else None,
    }


def selections_to_override_panel(selections: dict[str, list[str]], *, value: float = 0.0) -> list[dict[str, Any]]:
    """Rows (date, symbol, factor_value) for the engine override panel."""
    rows: list[dict[str, Any]] = []
    for d, syms in selections.items():
        dd = dt.date.fromisoformat(d)
        for s in syms:
            rows.append({"date": dd, "symbol": s, "factor_value": float(value)})
    return rows


__all__ = [
    "jaccard_overlap",
    "run_matched_random",
    "select_targets",
    "selections_to_override_panel",
]
