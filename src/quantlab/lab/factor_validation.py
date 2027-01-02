"""Unified custom-factor validation (declarative expression + Python SDK).

Checks are generic (no factor-specific logic) and produce structured
``PASS | WARN | FAIL | SKIP`` results with samples/diffs.  Python code runs
only through the reviewed-code execution backend; expression factors use the
safe in-process expression engine (platform code, no approval needed).

No validation check can alone prove absence of look-ahead; checks are combined
with the data-access boundary (slices contain only trailing PIT data up to the
window end, never labels) and timestamp constraints.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import time
from typing import Any

import numpy as np

from quantlab.engine.expressions import (
    _rank01_row,
    evaluate_dense,
    expression_deps,
    expression_hash,
    normalize_expression,
    parse_expression,
)
from quantlab.lab.custom_factor import (
    DATA_PROVIDER_FIELDS,
    factor_reference_file,
    validate_factor_metadata,
    version_dir,
)
from quantlab.lab.factor_tools import DEFAULT_UNIVERSE
from quantlab.lab.research_data import (
    LoadedPanel,
    SlicePanel,
    effective_warmup,
    inject_nan_cells,
    load_panel,
    make_slice,
    permute_symbols,
    perturbed_slice,
    sample_slice,
    short_history_slice,
    truncate_slice,
    window_start_from_panel,
)
from quantlab.lab.research_execution import execute_code

VALIDATION_SCHEMA = "quantlab.factor_validation.v1"

TRUNCATION_ATOL = 1e-8
TRUNCATION_RTOL = 1e-7
DETERMINISM_ATOL = 1e-10
DETERMINISM_RTOL = 1e-9
PERMUTATION_ATOL = 1e-8
PERMUTATION_RTOL = 1e-7
REFERENCE_ATOL = 1e-8
REFERENCE_RTOL = 1e-6

_SUSPICIOUS_PATTERNS = (
    ("network", r"\b(?:import\s+(?:socket|requests|urllib|http|httpx|ftplib|telnetlib)|from\s+(?:socket|requests|urllib|http|httpx)\b)"),
    ("subprocess", r"\b(?:import\s+subprocess|from\s+subprocess\b|os\.system|os\.popen|os\.exec)"),
    ("dynamic_code", r"\b(?:eval|exec|compile|__import__)\s*\("),
    ("filesystem", r"\b(?:open\s*\(|Path\s*\(|os\.(?:listdir|walk|remove|unlink|rename|makedirs))\b"),
    ("native", r"\b(?:import\s+(?:ctypes|cffi)|from\s+(?:ctypes|cffi)\b)"),
)


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------
def _check(
    check_id: str,
    status: str,
    detail: str,
    *,
    evidence: Any = None,
    critical: bool = False,
) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "status": status,
        "critical": bool(critical),
        "detail": detail,
        "evidence": evidence,
    }


def _summarize(checks: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0, "SKIP": 0}
    for c in checks:
        counts[str(c.get("status"))] = counts.get(str(c.get("status")), 0) + 1
    return counts


VALIDATION_MIN_OVERLAP = 10


def compare_arrays(
    a: np.ndarray,
    b: np.ndarray,
    *,
    calendar: list[dt.date] | list[str],
    symbols: list[str],
    atol: float,
    rtol: float,
    max_samples: int = 10,
    min_overlap: int = 1,
) -> dict[str, Any]:
    """Compare two dense arrays with NaN-pattern + numerical tolerance.

    ``passed`` requires both zero mismatches AND at least ``min_overlap`` finite
    values compared in both arrays: an all-NaN / disjoint-support comparison is
    never a vacuous PASS.
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if a.shape != b.shape:
        return {
            "passed": False,
            "shape_mismatch": True,
            "shape_a": list(a.shape),
            "shape_b": list(b.shape),
            "n_compared": 0,
            "min_overlap": int(min_overlap),
            "insufficient_overlap": True,
            "max_abs_diff": None,
            "nan_pattern_mismatch": None,
            "samples": [],
            "tolerance": {"atol": atol, "rtol": rtol},
        }
    fa, fb = np.isfinite(a), np.isfinite(b)
    nan_mismatch_mask = fa != fb
    both = fa & fb
    diff = np.zeros_like(a)
    diff[both] = np.abs(a[both] - b[both])
    tol = atol + rtol * np.abs(b)
    bad = both & (diff > tol)
    both_n = int(both.sum())
    max_abs = float(diff[both].max()) if both_n else 0.0
    n_bad = int(bad.sum()) + int(nan_mismatch_mask.sum())
    samples: list[dict[str, Any]] = []
    if n_bad:
        rows, cols = np.where(bad | nan_mismatch_mask)
        for r, c in list(zip(rows.tolist(), cols.tolist(), strict=False))[:max_samples]:
            d = calendar[int(r)] if int(r) < len(calendar) else str(r)
            samples.append(
                {
                    "row": int(r),
                    "date": d.isoformat() if hasattr(d, "isoformat") else str(d),
                    "symbol": symbols[int(c)] if int(c) < len(symbols) else str(c),
                    "a": None if not np.isfinite(a[r, c]) else float(a[r, c]),
                    "b": None if not np.isfinite(b[r, c]) else float(b[r, c]),
                }
            )
    sufficient = both_n >= int(min_overlap)
    return {
        "passed": bool(n_bad == 0 and sufficient),
        "shape_mismatch": False,
        "n_compared": both_n,
        "min_overlap": int(min_overlap),
        "insufficient_overlap": bool(both_n < int(min_overlap)),
        "n_mismatch": n_bad,
        "nan_pattern_mismatch": int(nan_mismatch_mask.sum()),
        "max_abs_diff": max_abs,
        "n_nonfinite_a": int((~fa).sum()),
        "n_nonfinite_b": int((~fb).sum()),
        "samples": samples,
        "tolerance": {"atol": atol, "rtol": rtol},
    }


def _slice_arrays(sl: SlicePanel, field_names: list[str]) -> dict[str, np.ndarray]:
    from quantlab.lab.research_data import extract_fields

    return extract_fields(sl, field_names)


def _cadence_check(sl: SlicePanel) -> dict[str, Any]:
    dates = sl.calendar
    strictly_increasing = all(dates[i] < dates[i + 1] for i in range(len(dates) - 1))
    unique = len(set(dates)) == len(dates)
    return {
        "n_days": len(dates),
        "n_symbols": sl.n_syms,
        "first_date": dates[0].isoformat() if dates else None,
        "last_date": dates[-1].isoformat() if dates else None,
        "strictly_increasing": bool(strictly_increasing),
        "unique": bool(unique),
    }


def _slice_context(loaded: LoadedPanel, sl: SlicePanel, rec: dict[str, Any], parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "factor_id": rec.get("factor_id"),
        "factor_version": rec.get("factor_version"),
        "research_id": rec.get("research_id"),
        "frequency": rec.get("frequency"),
        "as_of": sl.calendar[-1].isoformat() if sl.calendar else None,
        "start": loaded.start.isoformat(),
        "end": loaded.end.isoformat(),
        "lookback": int(rec.get("lookback") or 1),
        "parameters": parameters,
        "data_version": loaded.data_version,
        "direction": rec.get("direction"),
    }


class _Executor:
    """Computes dense factor arrays on slices via expression engine or approved Python backend."""

    def __init__(
        self,
        store: Any,
        rec: dict[str, Any],
        loaded: LoadedPanel,
        *,
        backend: str,
        limits: dict[str, Any] | None,
        parameters: dict[str, Any] | None = None,
    ) -> None:
        self.store = store
        self.rec = rec
        self.loaded = loaded
        self.backend = backend
        self.limits = limits or {}
        self.parameters = dict(parameters if parameters is not None else (rec.get("parameters") or {}))
        self.runs: list[dict[str, Any]] = []
        self.definition_type = str(rec.get("definition_type") or "python")
        self.ast = None
        self.field_names = list(rec.get("required_fields") or [])
        if self.definition_type == "expression":
            self.ast = normalize_expression(parse_expression(str(rec.get("expression") or "")))
            deps = expression_deps(self.ast)
            self.field_names = sorted(set(deps.get("fields") or []))

    def compute(
        self,
        sl: SlicePanel,
        *,
        kind: str,
        window_start_row: int = 0,
        mode: str = "factor",
        extra_context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], np.ndarray | None]:
        if self.definition_type == "expression" and mode != "reference":
            t0 = time.perf_counter()
            try:
                dense = evaluate_dense(self.ast, sl, eligibility=sl._eligibility_mask)
                err = None
            except Exception as exc:  # noqa: BLE001
                dense = None
                err = f"{type(exc).__name__}: {exc}"
            rec = {
                "execution_id": f"expr_{kind}_{len(self.runs) + 1}",
                "kind": kind,
                "mode": mode,
                "backend": "EXPRESSION_ENGINE_IN_PROCESS",
                "isolation_claim": "SAFE_DECLARATIVE_EXPRESSION_ENGINE_NO_PYTHON_EVAL",
                "approved": True,
                "status": "SUCCEEDED" if dense is not None else "FAILED",
                "error": err,
                "wall_seconds": round(time.perf_counter() - t0, 4),
                "cpu_time_s": None,
                "peak_memory_mb": None,
                "resource_limits_requested": {},
                "limits_enforced": ["safe_expression_language_no_python"],
                "limits_not_enforced": [],
                "warnings": [],
                "n_days": sl.n_days,
                "n_syms": sl.n_syms,
                "field_names": list(self.field_names),
                "data_version": self.loaded.data_version,
            }
            self.runs.append(rec)
            return rec, dense
        ctx = _slice_context(self.loaded, sl, self.rec, self.parameters)
        try:
            exec_rec = execute_code(
                self.store,
                research_id=str(self.rec["research_id"]),
                factor_id=str(self.rec["factor_id"]),
                version_record=self.rec,
                kind=kind,
                mode=mode,
                sl=sl,
                field_names=self.field_names,
                parameters=self.parameters,
                context=ctx,
                window_start_row=int(window_start_row),
                backend=self.backend,
                limits=self.limits,
                keep_input=False,
                extra_context=extra_context,
            )
        except Exception as exc:  # noqa: BLE001
            from quantlab.lab.research_execution import ExecutionError

            if isinstance(exc, ExecutionError) and exc.code == "E_EXECUTION_BUSY":
                raise
            code = getattr(exc, "code", None) or "E_FACTOR_EXECUTION_FAILED"
            exec_rec = {
                "execution_id": f"error_{kind}_{len(self.runs) + 1}",
                "kind": kind,
                "mode": mode,
                "backend": self.backend,
                "isolation_claim": "UNAVAILABLE",
                "approved": False,
                "status": "FAILED",
                "error": f"{type(exc).__name__}: {exc}",
                "error_code": code,
                "wall_seconds": 0.0,
                "resource_limits_requested": {},
                "limits_enforced": [],
                "limits_not_enforced": [],
                "warnings": [],
                "n_days": sl.n_days,
                "n_syms": sl.n_syms,
                "field_names": list(self.field_names),
                "data_version": self.loaded.data_version,
            }
            self.runs.append(exec_rec)
            return exec_rec, None
        values = None
        if exec_rec.get("status") == "SUCCEEDED" and exec_rec.get("values_path"):
            try:
                with np.load(exec_rec["values_path"], allow_pickle=False) as z:
                    values = np.asarray(z["values"], dtype=np.float64)
            except Exception as exc:  # noqa: BLE001
                exec_rec = dict(exec_rec)
                exec_rec["status"] = "FAILED"
                exec_rec["error"] = f"cannot load result: {exc}"
                exec_rec["error_code"] = "E_OUTPUT_INVALID"
        self.runs.append(exec_rec)
        return exec_rec, values


def _compact_run(rec: dict[str, Any]) -> dict[str, Any]:
    out = {
        k: rec.get(k)
        for k in (
            "execution_id", "kind", "mode", "status", "backend", "isolation_claim", "approved",
            "error", "error_code", "wall_seconds", "cpu_time_s", "peak_memory_mb",
            "killed_for_timeout", "killed_for_memory", "killed_for_cancel", "killed_for_output_limit",
            "record_path", "reason", "available", "limits_enforced", "limits_not_enforced",
            "resource_limits_requested",
        )
        if k in rec and rec.get(k) is not None
    }
    approval = rec.get("approval") if isinstance(rec.get("approval"), dict) else None
    if approval:
        out["approver"] = approval.get("approver")
        out["approval_id"] = approval.get("approval_id")
        out["review_hash"] = approval.get("review_hash")
    return out


def _safety_scan(code_text: str) -> dict[str, Any]:
    hits: list[dict[str, Any]] = []
    for name, pattern in _SUSPICIOUS_PATTERNS:
        for m in re.finditer(pattern, code_text):
            line = code_text[: m.start()].count("\n") + 1
            hits.append({"category": name, "line": line, "match": m.group(0)[:80]})
            break
    return {
        "advisory_only": True,
        "note": (
            "Static scan is advisory only and is NOT a security sandbox. TrustedSubprocessBackend cannot "
            "prevent filesystem/network access by approved code; a working container backend is required "
            "for OS-level isolation (currently unavailable if backend_status reports so)."
        ),
        "hits": hits,
    }


def _builtin_candidates(store: Any) -> list[str]:
    ids: set[str] = set()
    try:
        from quantlab.factors.registry import FACTOR_SPECS

        ids |= set(FACTOR_SPECS)
    except Exception:  # noqa: BLE001
        pass
    try:
        from quantlab.factors.base import get_default_registry

        for d in get_default_registry().list():
            if d.get("factor_id"):
                ids.add(str(d["factor_id"]))
    except Exception:  # noqa: BLE001
        pass
    return sorted(ids)


def _duplicate_check(sl: SlicePanel, factor_values: np.ndarray) -> dict[str, Any]:
    """Heuristic duplicate check vs built-in factor library on a finite-rich sample.

    Rank correlation is the mean cross-sectional Spearman rank correlation across
    dates (fallback: pooled rank correlation), NOT a full-panel dedup; exact
    matches use max abs diff <= 1e-12.  Disclosure is non-blocking by policy.
    """
    fv = np.asarray(factor_values, dtype=np.float64)
    valid = np.isfinite(fv) & sl._eligibility_mask
    if int(valid.sum()) < 30:
        valid = np.isfinite(fv)
    if int(valid.sum()) < 10:
        return {
            "passed": True,
            "status": "SKIP",
            "blocking": False,
            "policy": "NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE",
            "reason": "too few finite sample values for duplicate check",
            "detail": "duplicate check SKIPPED: too few finite sample values (non-blocking heuristic; see coverage check)",
            "correlations": [],
            "n_candidates": 0,
            "sample": {"n_days": sl.n_days, "n_symbols": sl.n_syms, "n_finite": int(np.isfinite(fv).sum())},
        }
    vals = fv[valid]
    if np.std(vals) > 0:
        fv_rank = np.full_like(fv, np.nan)
        for r in range(sl.n_days):
            ok = np.isfinite(fv[r]) & sl._eligibility_mask[r]
            if int(ok.sum()) >= 3:
                fv_rank[r, ok] = _rank01_row(fv[r, ok])
    else:
        fv_rank = np.full_like(fv, np.nan)
    corrs: list[dict[str, Any]] = []
    for fid in _builtin_candidates(None):
        try:
            bv = np.asarray(sl.factor_dense(fid), dtype=np.float64)
        except Exception:  # noqa: BLE001
            continue
        if bv.shape != fv.shape:
            continue
        fb = np.isfinite(bv) & sl._eligibility_mask
        if int(fb.sum()) < 30:
            fb = np.isfinite(bv)
        both = valid & fb
        n = int(both.sum())
        if n < 10:
            continue
        # exact duplicate
        exact = bool(np.max(np.abs(fv[both] - bv[both])) <= 1e-12)
        # per-date cross-sectional ranks for the built-in
        ranks_b = np.full_like(bv, np.nan)
        for r in range(sl.n_days):
            ok = np.isfinite(bv[r]) & sl._eligibility_mask[r]
            if int(ok.sum()) >= 3:
                ranks_b[r, ok] = _rank01_row(bv[r, ok])
        # mean cross-sectional rank correlation
        row_corrs: list[float] = []
        for r in range(sl.n_days):
            ok = valid[r] & fb[r] & np.isfinite(fv_rank[r]) & np.isfinite(ranks_b[r])
            if int(ok.sum()) >= 3:
                a_ = fv_rank[r, ok]
                b_ = ranks_b[r, ok]
                if np.std(a_) > 0 and np.std(b_) > 0:
                    c_ = float(np.corrcoef(a_, b_)[0, 1])
                    if math.isfinite(c_):
                        row_corrs.append(c_)
        mean_cs = float(np.mean(row_corrs)) if len(row_corrs) >= 3 else None
        # pooled rank correlation (fallback / disclosure)
        rb = ranks_b[both]
        rf = fv_rank[both]
        okr = np.isfinite(rb) & np.isfinite(rf)
        pooled = None
        if int(okr.sum()) >= 10 and np.std(rb[okr]) > 0 and np.std(rf[okr]) > 0:
            pooled = float(np.corrcoef(rf[okr], rb[okr])[0, 1])
        rank_corr = mean_cs if mean_cs is not None else pooled
        pear = None
        if np.std(bv[both]) > 0 and np.std(fv[both]) > 0:
            pear = float(np.corrcoef(fv[both], bv[both])[0, 1])
        corrs.append({
            "factor_id": fid, "n_overlap": n, "exact_match": exact,
            "rank_corr": rank_corr, "mean_cross_section_rank_corr": mean_cs,
            "pooled_rank_corr": pooled, "n_dates_rank_corr": len(row_corrs),
            "pearson": pear,
        })
    corrs.sort(key=lambda c: -abs(c["rank_corr"] or 0.0))
    exact_dups = [c for c in corrs if c["exact_match"]]
    near_dups = [c for c in corrs if (c["rank_corr"] is not None and abs(c["rank_corr"]) >= 0.9999)]
    high_corr = [c for c in corrs if (c["rank_corr"] is not None and abs(c["rank_corr"]) >= 0.95 and not c["exact_match"] and c["factor_id"] not in {x["factor_id"] for x in near_dups})]
    policy = "NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE"
    matched: list[dict[str, Any]] = []
    if exact_dups or near_dups:
        matched = exact_dups or near_dups
        status = "WARN"
        dup_class = "EXACT_BUILTIN_DUPLICATE" if exact_dups else "NEAR_DUPLICATE_BUILTIN"
        match_desc = ", ".join(
            f"{c['factor_id']} (exact_match={c['exact_match']}, pearson={c['pearson']}, "
            f"rank_corr={c['rank_corr']}, n_overlap={c['n_overlap']})"
            for c in matched[:5]
        )
        detail = (
            f"non-blocking built-in duplicate disclosure: exact/near-identical to built-in factor(s): "
            f"{[c['factor_id'] for c in matched]}; matches=[{match_desc}]; policy={policy}; "
            "disclosed in warnings/lineage and does not block validation PASS or backtest"
        )
    elif high_corr:
        matched = high_corr[:10]
        status = "WARN"
        dup_class = "HIGH_CORRELATION_BUILTIN"
        detail = (
            f"very high rank correlation (>=0.95) with built-in factor(s): "
            f"{[(c['factor_id'], round(c['rank_corr'], 4)) for c in high_corr[:5]]}; policy={policy}"
        )
    else:
        status = "PASS"
        dup_class = "NO_BUILTIN_DUPLICATE"
        detail = (
            f"no duplicate built-in factor detected (checked {len(corrs)} candidates; "
            f"max |rank corr|={abs(corrs[0]['rank_corr']) if corrs and corrs[0]['rank_corr'] is not None else None})"
        )
    return {
        "passed": True,  # duplicate disclosure is non-blocking by policy (built-in duplicates are expected for replicas)
        "status": status,
        "blocking": False,
        "policy": policy,
        "duplicate_class": dup_class,
        "matched_factors": [str(c["factor_id"]) for c in matched],
        "matches": matched[:5],
        "detail": detail,
        "correlations": corrs[:12],
        "n_candidates": len(corrs),
        "method": "mean cross-sectional Spearman rank correlation across dates (fallback pooled rank correlation); exact_match=max abs diff <= 1e-12; heuristic on a sampled slice, not a full-panel dedup",
        "sample": {"n_days": sl.n_days, "n_symbols": sl.n_syms, "n_finite": int(np.isfinite(fv).sum())},
    }


def _finite_stats(dense: np.ndarray, eligible: np.ndarray) -> dict[str, Any]:
    arr = dense[np.isfinite(dense) & eligible]
    if arr.size == 0:
        return {"n": 0}
    return {
        "n": int(arr.size),
        "mean": float(np.mean(arr)),
        "std": float(np.std(arr)),
        "min": float(np.min(arr)),
        "p01": float(np.percentile(arr, 1)),
        "p50": float(np.percentile(arr, 50)),
        "p99": float(np.percentile(arr, 99)),
        "max": float(np.max(arr)),
        "extreme_count_abs_gt_1e12": int((np.abs(arr) > 1e12).sum()),
    }


def _robust_sample_slice(
    loaded: LoadedPanel,
    full_values: np.ndarray,
    *,
    lookback: int,
    max_symbols: int = 10,
    max_rows: int = 0,
):
    # Choose a sample slice where the factor actually has finite output.
    # The default sample_slice takes the last rows / first symbols; a factor
    # whose finite support lies elsewhere would yield an all-NaN sample and make
    # determinism/permutation/reference comparisons vacuous.  Here the trailing
    # window with the most finite values is picked (latest window wins ties) and
    # the symbols with the most finite values in that window are selected.
    n_rows = int(full_values.shape[0])
    need = min(n_rows, max(int(max_rows or 0), int(lookback) * 3 + 40, 80))
    finite = np.isfinite(full_values)
    row_counts = finite.sum(axis=1)
    best_end = n_rows - 1
    best_score = -1
    for end in range(max(need - 1, 0), n_rows):
        start = end - need + 1
        score = int(row_counts[start : end + 1].sum())
        if score >= best_score:
            best_score = score
            best_end = end
    row_start = max(0, best_end - need + 1)
    if best_score > 0:
        sym_counts = finite[row_start : best_end + 1].sum(axis=0)
        order = np.argsort(-sym_counts, kind="stable")
        sym_idx = [int(i) for i in order[: max(1, int(max_symbols))]]
    else:
        sym_idx = list(range(min(int(full_values.shape[1]), max(1, int(max_symbols)))))
    return sample_slice(
        loaded, lookback=lookback, max_symbols=max_symbols,
        row_end=best_end, row_start=row_start, symbol_indices=sym_idx,
    )


def _robust_duplicate_slice(
    loaded: LoadedPanel, full_values: np.ndarray, *, lookback: int, max_symbols: int = 30, max_rows: int = 160
):
    # Larger finite-rich sample for the duplicate heuristic (reuses full_values; no extra execution).
    sl = _robust_sample_slice(loaded, full_values, lookback=lookback, max_symbols=max_symbols, max_rows=max_rows)
    vals = np.asarray(full_values)[np.ix_(sl.rows, sl.cols)]
    return sl, vals


def _choose_lookahead_cutoffs(
    full_values: np.ndarray,
    *,
    start_row: int,
    end_row: int,
    min_overlap: int = VALIDATION_MIN_OVERLAP,
) -> list[int]:
    # Finite-support-aware look-ahead cutoffs.
    # A cutoff is only meaningful when there are finite factor values on both
    # sides: enough finite values at/before the cutoff to compare (>= min_overlap)
    # and at least one finite value after the cutoff that perturbation can change.
    # Returns up to three cutoffs: nearest the midpoint, ~75% of finite support,
    # and finally the last row that still has a finite value after it (hi), so
    # look-ahead leaks activating in the late tail are compared too.  Empty list
    # means no valid cutoff exists and the look-ahead checks must not report PASS.
    arr = np.asarray(full_values[: end_row + 1])
    row_counts = np.isfinite(arr).sum(axis=1)
    total = int(row_counts.sum())
    if total == 0:
        return []
    cum = np.cumsum(row_counts)
    suffix = total - cum
    candidates: list[int] = []
    lo = max(1, int(start_row) + 1)
    for r in range(lo, int(end_row) + 1):
        if cum[r] >= int(min_overlap) and suffix[r] >= 1:
            candidates.append(r)
    if not candidates:
        return []
    mid = (int(start_row) + int(end_row)) // 2
    primary = min(candidates, key=lambda r: (abs(r - mid), -int(cum[r]), r))
    chosen = [primary]
    hi = max(candidates)
    target = int(round(candidates[0] + 0.75 * (hi - candidates[0])))
    second = min(candidates, key=lambda r: (abs(r - target), r == primary, r))
    if second != primary and abs(second - primary) >= 5:
        chosen.append(second)
    # Late-tail cutoff: the last candidate row (last finite row with at least one finite
    # value after it).  Comparing full vs truncated/perturbed through `hi` covers the
    # final quarter of finite support where a leak could otherwise escape the ~75% cutoff.
    if hi not in chosen:
        chosen.append(hi)
    return chosen


_REFERENCE_STUB_MARKERS = (
    "TODO: implement an independent reference calculation",
    "TODO: implement an independent reference",
)


def _reference_looks_like_stub(ref_text: str) -> bool:
    if any(m in ref_text for m in _REFERENCE_STUB_MARKERS):
        return True
    m = re.search(r"def\s+compute_reference\b", ref_text)
    if not m:
        return False
    body = ref_text[m.start():]
    if "NotImplementedError" not in body:
        return False
    # auto-created template raises NotImplementedError as its only body statement
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    meaningful = [
        ln for ln in lines
        if not ln.startswith(("def ", "raise ", "import ", "from ", "#", chr(34) * 3, chr(39) * 3, ")"))
    ]
    return len(meaningful) <= 2


def _reference_reuses_factor(ref_text: str) -> bool:
    patterns = (
        r"(?m)^\s*(?:from\s+factor\s+import|import\s+factor\b)",
        r"importlib\.import_module\(\s*['\"]factor['\"]",
        r"(?:spec_from_file_location|exec|run_path)\s*\([^\n]*factor\.py",
        r"(?m)^\s*from\s+\.?factor\b",
    )
    return any(re.search(pat, ref_text) for pat in patterns)


# ---------------------------------------------------------------------------
# main validation entrypoint
# ---------------------------------------------------------------------------
def validate_factor(
    store: Any,
    *,
    research_id: str | None = None,
    factor_id: str | None = None,
    expression: str | None = None,
    version: str | None = None,
    start: str | dt.date = "2016-01-01",
    end: str | dt.date = "2025-12-31",
    warmup_days: int = 400,
    horizon: int = 5,
    frequency: str = "weekly",
    backend: str = "auto",
    limits: dict[str, Any] | None = None,
    universe: dict[str, Any] | None = None,
    save: bool = True,
) -> dict[str, Any]:
    """Run all structured validation checks for a registered custom factor version.

    Also supports inline expression validation (``expression=...`` without a
    registered workspace factor; nothing is persisted).
    """
    from quantlab.lab.custom_factor import (
        effective_content_hash,
        resolve_version,
        working_matches_version,
    )
    from quantlab.lab.custom_factor import metadata_hash as _mhash

    t0 = time.perf_counter()
    started_at_iso = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
    inline = False
    if expression is not None and research_id is None:
        inline = True
        ast0 = normalize_expression(parse_expression(str(expression)))
        deps0 = expression_deps(ast0)
        rec = {
            "factor_id": "inline_expression",
            "factor_name": "Inline expression",
            "factor_version": "expression",
            "description": "inline safe-expression validation (unregistered)",
            "mathematical_definition": str(expression),
            "required_fields": sorted(set(deps0.get("fields") or [])),
            "lookback": max(1, int(deps0.get("max_daily_lookback") or 1)),
            "frequency": "daily",
            "parameters": {},
            "author_type": "platform",
            "source_type": "EXPRESSION",
            "source_reference": "",
            "definition_type": "expression",
            "expression": str(expression),
            "direction": "two_sided",
            "research_id": None,
            "code_hash": expression_hash(ast0),
            "dependency_version": {"expression_version": "1"},
        }
        rec["metadata_hash"] = _mhash(rec)
        rec["content_hash"] = effective_content_hash(rec, rec["code_hash"])
        ver = "expression"
        vdir = None
        research_id = None
        factor_id = "inline_expression"
    else:
        if not research_id or not factor_id:
            raise ValueError("provide --expression or --research-id + --factor-id")
        rec = resolve_version(store, research_id, factor_id, version)
        ver = str(rec["factor_version"])
        vdir = version_dir(store, research_id, factor_id, ver)
    meta_errors = validate_factor_metadata(rec, allow_reserved_source=True)
    checks: list[dict[str, Any]] = []
    checks.append(
        _check(
            "metadata_contract",
            "PASS" if not meta_errors else "FAIL",
            "metadata contract valid" if not meta_errors else "; ".join(meta_errors),
            evidence={"errors": meta_errors, "definition_type": rec.get("definition_type")},
            critical=True,
        )
    )
    # code / dependency hashes
    import hashlib

    dep = rec.get("dependency_version") or {}
    if rec.get("definition_type") == "python":
        fp = vdir / "factor.py"
        actual = hashlib.sha256(fp.read_bytes()).hexdigest() if fp.exists() else None
        hash_ok = actual is not None and actual == rec.get("code_hash") and rec.get("python_code_hash") == actual
    else:
        ast_local = normalize_expression(parse_expression(str(rec.get("expression") or "")))
        actual = expression_hash(ast_local)
        hash_ok = actual == rec.get("code_hash")
    checks.append(
        _check(
            "dependency_code_version",
            "PASS" if hash_ok and bool(dep) else "FAIL",
            "registered snapshot hash matches metadata hash and dependency version is recorded"
            if hash_ok and bool(dep) else "code/content hash mismatch or missing dependency_version",
            evidence={"expected_code_hash": rec.get("code_hash"), "actual": actual, "dependency_version": dep},
            critical=True,
        )
    )
    working_ok, working_reason = (True, None) if inline else working_matches_version(store, research_id, factor_id, rec)
    warnings: list[str] = []
    if not working_ok:
        warnings.append(f"working workspace files differ from registered version: {working_reason}")

    from quantlab.timeutil import parse_date

    start_d = parse_date(start) if isinstance(start, str) else start
    end_d = parse_date(end) if isinstance(end, str) else end
    lookback = int(rec.get("lookback") or 1)
    un = dict(DEFAULT_UNIVERSE)
    if universe:
        un.update({k: v for k, v in universe.items() if v is not None})
    warm = effective_warmup(un, int(warmup_days), lookback)

    def _skip_rest(reason: str) -> list[dict[str, Any]]:
        out = []
        for cid in (
            "input_fields", "output_schema", "time_index", "nan_inf", "coverage", "constant_factor",
            "extreme_values", "missing_value_handling", "window_boundary", "repeat_determinism",
            "symbol_alignment", "truncation_check", "future_data_perturbation", "duplicate_factor",
            "reference_comparison", "resource_limits", "static_safety_scan",
        ):
            out.append(_check(cid, "SKIP", reason))
        return out

    # Present-but-changed/extra workspace tests/reference files are a blocked preflight
    # (E_FACTOR_CONTENT_MISMATCH), not an executed validation FAIL: nothing is persisted,
    # metadata/lifecycle are untouched, and no code is executed before restore/new version.
    if not inline and research_id and factor_id:
        from quantlab.lab.custom_factor import (
            auxiliary_snapshot_mismatch_message,
            auxiliary_snapshot_mismatches,
            auxiliary_snapshot_missing_optional,
        )

        aux_mismatches = auxiliary_snapshot_mismatches(store, research_id, factor_id, ver)
        if aux_mismatches:
            mismatch_msg = auxiliary_snapshot_mismatch_message(aux_mismatches, ver)
            checks.append(
                _check(
                    "auxiliary_snapshot_binding",
                    "FAIL",
                    mismatch_msg,
                    evidence={
                        "mismatches": aux_mismatches,
                        "missing_optional_files": auxiliary_snapshot_missing_optional(
                            store, research_id, factor_id, ver
                        ),
                    },
                    critical=True,
                )
            )
            checks.extend(_skip_rest("skipped because workspace auxiliary files differ from the registered version snapshot"))
            return _finalize_validation(
                store, research_id, factor_id, ver, rec, checks, warnings,
                executions=[], start_d=start_d, end_d=end_d,
                elapsed=time.perf_counter() - t0, status_override="CONTENT_MISMATCH",
                next_actions=_validation_next_actions(
                    research_id, factor_id, ver, "CONTENT_MISMATCH",
                ),
                save=False, validation_started_at=started_at_iso,
            )

    loaded = load_panel(store, start=start_d, end=end_d, warmup_days=warm, universe=un)
    full_slice = make_slice(loaded, row_end=loaded.end_row)
    window_start_row = window_start_from_panel(loaded, 0, start_d)
    start_row = next((i for i, d in enumerate(loaded.panel.calendar) if d >= start_d), 0)
    cutoff_row = max(start_row + 1, (start_row + loaded.end_row) // 2)
    cutoff_row = min(cutoff_row, loaded.end_row)

    # ---- input fields check (platform data extraction; before any code runs)
    field_names = list(rec.get("required_fields") or [])
    if rec.get("definition_type") == "expression":
        dep_expr = expression_deps(normalize_expression(parse_expression(str(rec.get("expression") or ""))))
        field_names = sorted(set(dep_expr.get("fields") or []))
    bad_fields = [f for f in field_names if f not in DATA_PROVIDER_FIELDS]
    field_extract_error: str | None = None
    field_coverage: dict[str, Any] = {}
    if bad_fields:
        checks.append(
            _check(
                "input_fields", "FAIL",
                f"unsupported required field(s): {bad_fields}; available: {list(DATA_PROVIDER_FIELDS)}",
                evidence={"bad_fields": bad_fields}, critical=True,
            )
        )
    else:
        try:
            extracted = _slice_arrays(full_slice, field_names) if field_names else {}
            for name, arr in extracted.items():
                elig = full_slice._eligibility_mask & np.isfinite(arr)
                field_coverage[name] = {
                    "finite_ratio_eligible": float(elig.sum() / max(1, int(full_slice._eligibility_mask.sum()))),
                    "n_finite": int(np.isfinite(arr).sum()),
                }
            checks.append(
                _check(
                    "input_fields",
                    "PASS",
                    f"declared fields available: {field_names}" if field_names else "expression has no field dependencies (constant expression)",
                    evidence={"fields": field_names, "coverage": field_coverage},
                    critical=True,
                )
            )
        except Exception as exc:  # noqa: BLE001
            field_extract_error = f"{type(exc).__name__}: {exc}"
            checks.append(
                _check(
                    "input_fields", "FAIL",
                    f"field extraction failed: {field_extract_error}",
                    evidence={"fields": field_names, "error": field_extract_error}, critical=True,
                )
            )

    executor = _Executor(store, rec, loaded, backend=backend, limits=limits)
    full_exec, full_values = (None, None)
    if field_extract_error is None:
        full_exec, full_values = executor.compute(
            full_slice, kind="factor_validation_full", window_start_row=window_start_row
        )
    if field_extract_error is not None or full_exec is None or full_exec.get("status") != "SUCCEEDED" or full_values is None:
        status = "APPROVAL_REQUIRED" if (full_exec or {}).get("status") == "APPROVAL_REQUIRED" else (
            "UNAVAILABLE" if (full_exec or {}).get("status") == "UNAVAILABLE" else "FAIL"
        )
        reason = (
            field_extract_error
            or (full_exec or {}).get("error")
            or (full_exec or {}).get("reason")
            or "full-slice factor execution failed"
        )
        checks.append(
            _check(
                "execution_backend",
                "FAIL" if status == "FAIL" else "WARN",
                f"factor execution {((full_exec or {}).get('status') or 'NOT_RUN')}: {reason}",
                evidence=_compact_run(full_exec or {}),
                critical=True,
            )
        )
        checks.extend(_skip_rest(f"skipped because full-slice execution failed/blocked: {reason}"))
        # Pre-flight blocks (APPROVAL_REQUIRED / UNAVAILABLE) are ephemeral: never write
        # validation evidence or mutate metadata/lifecycle for a non-executed attempt.
        persist = bool(save and not inline and status not in ("APPROVAL_REQUIRED", "UNAVAILABLE"))
        result = _finalize_validation(
            store, research_id, factor_id, ver, rec, checks, warnings,
            executions=[full_exec] if full_exec else [], start_d=start_d, end_d=end_d,
            elapsed=time.perf_counter() - t0, status_override=status,
            next_actions=_validation_next_actions(
                research_id or "", factor_id or "", ver, status,
                inline=inline, expression=(str(expression) if expression is not None else None),
            ),
            save=persist,
            validation_started_at=started_at_iso,
        )
        return result

    # ---- output schema (shape numeric) + time index
    expected_shape = (full_slice.n_days, full_slice.n_syms)
    stats_full = full_exec.get("result_stats") or {}
    shape_ok = full_values.shape == expected_shape and np.issubdtype(full_values.dtype, np.floating)
    checks.append(
        _check(
            "output_schema",
            "PASS" if shape_ok else "FAIL",
            f"dense output shape {tuple(full_values.shape)} aligned to slice ({expected_shape[0]} days x {expected_shape[1]} symbols), dtype float64"
            if shape_ok else f"output shape/dtype mismatch: got {full_values.shape} {full_values.dtype}, expected {expected_shape}",
            evidence={"shape": list(full_values.shape), "expected": list(expected_shape), "dtype": str(full_values.dtype)},
            critical=True,
        )
    )
    cad = _cadence_check(full_slice)
    checks.append(
        _check(
            "time_index",
            "PASS" if cad["strictly_increasing"] and cad["unique"] else "FAIL",
            f"slice calendar {cad['first_date']}..{cad['last_date']} strictly increasing and unique; output aligned by (date,symbol) grid",
            evidence=cad,
            critical=True,
        )
    )

    # ---- nan/inf
    n_inf = int(np.isinf(full_values).sum())
    nan_ratio = float(np.isnan(full_values).sum() / max(1, full_values.size))
    runner_n_inf = int(stats_full.get("n_inf") or 0)
    if n_inf == 0 and runner_n_inf == 0:
        nan_status = "PASS"
        nan_detail = f"no +/-Inf values; NaN ratio over full grid {nan_ratio:.4f}"
    else:
        nan_status = "FAIL"
        nan_detail = f"output contains +/-Inf values (runner recorded {runner_n_inf}); Inf is invalid and must be NaN"
    checks.append(
        _check("nan_inf", nan_status, nan_detail, evidence={"n_inf_after_coerce": n_inf, "runner_n_inf": runner_n_inf, "nan_ratio": nan_ratio}, critical=True)
    )

    # ---- coverage
    elig_window = full_slice._eligibility_mask.copy()
    elig_window[:window_start_row] = False
    finite_in_window = np.isfinite(full_values) & full_slice._eligibility_mask
    finite_in_window[:window_start_row] = False
    total_elig = int(elig_window.sum())
    valid_n = int(finite_in_window.sum())
    cov_ratio = float(valid_n / total_elig) if total_elig else 0.0
    if total_elig == 0:
        cov_status, cov_detail = "FAIL", "no eligible stock-days in window (universe/date range issue)"
    elif valid_n == 0:
        cov_status, cov_detail = "FAIL", "zero finite factor values in eligible window"
    elif cov_ratio < 0.01:
        cov_status, cov_detail = "WARN", f"very low coverage ratio {cov_ratio:.4f}"
    else:
        cov_status, cov_detail = "PASS", f"finite coverage ratio {cov_ratio:.4f} over {total_elig} eligible stock-days"
    checks.append(
        _check("coverage", cov_status, cov_detail, evidence={"coverage_ratio": cov_ratio, "valid_stock_days": valid_n, "eligible_stock_days": total_elig}, critical=True)
    )

    # ---- constant factor / extreme values
    fstats = _finite_stats(full_values, full_slice._eligibility_mask)
    cs_stds = []
    for r in range(window_start_row + 1, full_slice.n_days):
        row_vals = full_values[r][full_slice._eligibility_mask[r] & np.isfinite(full_values[r])]
        if row_vals.size >= 3:
            cs_stds.append(float(np.std(row_vals)))
    max_cs_std = max(cs_stds) if cs_stds else 0.0
    overall_std = float(fstats.get("std") or 0.0)
    is_constant = bool(fstats.get("n", 0) > 0 and (overall_std <= 1e-12 or max_cs_std <= 1e-12))
    checks.append(
        _check(
            "constant_factor",
            "FAIL" if is_constant else "PASS",
            f"factor varies (overall std={overall_std:.6g}, max cross-sectional std={max_cs_std:.6g})"
            if not is_constant else "constant/degenerate factor (zero variance overall or in every cross-section)",
            evidence={"overall_std": overall_std, "max_cross_section_std": max_cs_std, "n_dates_cross_section": len(cs_stds)},
            critical=True,
        )
    )
    extreme_n = int(fstats.get("extreme_count_abs_gt_1e12", 0))
    checks.append(
        _check(
            "extreme_values",
            "WARN" if extreme_n > 0 else "PASS",
            f"|value| > 1e12 in {extreme_n} observations (values are never clipped; reported honestly)" if extreme_n > 0
            else "no extreme values above 1e12; distribution reported",
            evidence=fstats,
        )
    )

    # ---- small sample runs: determinism / permutation / reference / NaN injection / short history
    # pick a sample slice where the factor actually has finite output (avoids vacuous comparisons)
    sample = _robust_sample_slice(loaded, full_values, lookback=lookback)
    sample_ws = 0
    sample_exec1, sample_vals1 = executor.compute(sample, kind="factor_validation_sample", window_start_row=sample_ws)
    if sample_exec1.get("status") == "APPROVAL_REQUIRED":
        # shouldn't happen after full succeeded (same approval), treat as failure
        checks.append(_check("sample_execution", "FAIL", "sample execution became unapproved", evidence=_compact_run(sample_exec1), critical=True))
    repeat_exec, repeat_vals = executor.compute(sample, kind="factor_validation_repeat", window_start_row=sample_ws)
    if sample_vals1 is not None and repeat_vals is not None:
        cmp_rep = compare_arrays(
            sample_vals1, repeat_vals, calendar=sample.calendar, symbols=sample.symbols,
            atol=DETERMINISM_ATOL, rtol=DETERMINISM_RTOL, min_overlap=VALIDATION_MIN_OVERLAP,
        )
        det_status = "PASS" if cmp_rep["passed"] else "FAIL"
        if cmp_rep.get("insufficient_overlap"):
            det_detail = (
                f"repeat determinism NOT verified: insufficient finite overlap "
                f"(n_compared={cmp_rep['n_compared']} < min_overlap={VALIDATION_MIN_OVERLAP})"
            )
        elif cmp_rep["passed"]:
            det_detail = f"repeat execution identical (n_compared={cmp_rep['n_compared']}, max_abs_diff={cmp_rep['max_abs_diff']})"
        else:
            det_detail = f"nondeterministic output across identical runs: mismatch={cmp_rep.get('n_mismatch')}"
    else:
        cmp_rep = {"passed": False, "error": (repeat_exec.get("error") or repeat_exec.get("reason") or "execution failed")}
        det_status, det_detail = "FAIL", f"repeat execution failed: {cmp_rep['error']}"
    checks.append(_check("repeat_determinism", det_status, det_detail, evidence=cmp_rep, critical=True))

    # symbol permutation
    perm_sl, order = permute_symbols(sample)
    perm_exec, perm_vals = executor.compute(perm_sl, kind="factor_validation_permuted", window_start_row=sample_ws)
    if sample_vals1 is not None and perm_vals is not None:
        inv = np.argsort(order)
        perm_back = perm_vals[:, inv]
        cmp_perm = compare_arrays(
            sample_vals1, perm_back, calendar=sample.calendar, symbols=sample.symbols,
            atol=PERMUTATION_ATOL, rtol=PERMUTATION_RTOL, min_overlap=VALIDATION_MIN_OVERLAP,
        )
        perm_status = "PASS" if cmp_perm["passed"] else "FAIL"
        if cmp_perm.get("insufficient_overlap"):
            perm_detail = (
                f"symbol-order invariance NOT verified: insufficient finite overlap "
                f"(n_compared={cmp_perm['n_compared']} < min_overlap={VALIDATION_MIN_OVERLAP})"
            )
        elif cmp_perm["passed"]:
            perm_detail = f"symbol-order invariant (permutation n={sample.n_syms}; max_abs_diff={cmp_perm['max_abs_diff']})"
        else:
            perm_detail = "output depends on symbol column order (alignment bug or index misuse)"
    else:
        cmp_perm = {"passed": False, "error": (perm_exec.get("error") or perm_exec.get("reason") or "execution failed")}
        perm_status, perm_detail = "FAIL", f"permutation execution failed: {cmp_perm['error']}"
    checks.append(_check("symbol_alignment", perm_status, perm_detail, evidence=cmp_perm, critical=True))

    # NaN injection / missing-value handling
    nan_rows = [sample.n_days - 1 - k for k in range(min(3, sample.n_days))]
    nan_cols = list(range(0, max(1, sample.n_syms // 2)))
    nan_sl = inject_nan_cells(sample, rows=nan_rows, symbol_cols=nan_cols)
    nan_exec, nan_vals = executor.compute(nan_sl, kind="factor_validation_nan_injected", window_start_row=sample_ws)
    if nan_vals is not None:
        n_inf_nan = int(np.isinf(nan_vals).sum())
        ok_nan = nan_exec.get("status") == "SUCCEEDED" and n_inf_nan == 0
        checks.append(
            _check(
                "missing_value_handling",
                "PASS" if ok_nan else "FAIL",
                f"execution handles NaN inputs without crashing/Inf (injected NaN into {len(nan_rows)}x{len(nan_cols)} cells; "
                f"output NaN ratio {float(np.isnan(nan_vals).sum() / max(1, nan_vals.size)):.4f})"
                if ok_nan else f"NaN-injected execution failed or produced Inf: {nan_exec.get('error') or nan_exec.get('reason')}",
                evidence={"status": nan_exec.get("status"), "n_inf": n_inf_nan, "error": nan_exec.get("error")},
                critical=True,
            )
        )
    else:
        checks.append(
            _check(
                "missing_value_handling", "FAIL",
                f"NaN-injected execution failed: {nan_exec.get('error') or nan_exec.get('reason')}",
                evidence=_compact_run(nan_exec), critical=True,
            )
        )

    # short history / window boundary
    short_sl = short_history_slice(loaded, lookback=lookback)
    short_exec, short_vals = executor.compute(short_sl, kind="factor_validation_short_history", window_start_row=0)
    if short_vals is not None:
        n_inf_short = int(np.isinf(short_vals).sum())
        ok_short = short_exec.get("status") == "SUCCEEDED" and n_inf_short == 0
        checks.append(
            _check(
                "window_boundary",
                "PASS" if ok_short else "FAIL",
                f"short-history slice ({short_sl.n_days} rows < lookback={lookback}) handled without crash/Inf; "
                f"finite values={int(np.isfinite(short_vals).sum())} (early rows may be NaN by design)"
                if ok_short else f"short-history execution failed or produced Inf: {short_exec.get('error') or short_exec.get('reason')}",
                evidence={"n_rows": short_sl.n_days, "lookback": lookback, "n_finite": int(np.isfinite(short_vals).sum()), "status": short_exec.get("status")},
                critical=True,
            )
        )
    else:
        checks.append(
            _check(
                "window_boundary", "FAIL",
                f"short-history execution failed: {short_exec.get('error') or short_exec.get('reason')}",
                evidence=_compact_run(short_exec), critical=True,
            )
        )

    # ---- truncation + future-perturbation (3-way compare at finite-support-aware cutoffs)
    cutoffs = _choose_lookahead_cutoffs(
        full_values, start_row=start_row, end_row=loaded.end_row, min_overlap=VALIDATION_MIN_OVERLAP,
    )
    if not cutoffs:
        n_finite_look = int(np.isfinite(full_values[: loaded.end_row + 1]).sum())
        reason = (
            f"no valid look-ahead cutoff: factor has {n_finite_look} finite value(s) and cannot be compared "
            f"on rows before a cutoff with finite output after it (need >= {VALIDATION_MIN_OVERLAP} finite before and >=1 after); "
            "look-ahead invariance NOT verified"
        )
        checks.append(
            _check("truncation_check", "FAIL", reason, evidence={"cutoffs": [], "n_finite": n_finite_look}, critical=True)
        )
        checks.append(
            _check("future_data_perturbation", "FAIL", reason, evidence={"cutoffs": [], "n_finite": n_finite_look}, critical=True)
        )
    else:
        cutoff_reports: list[dict[str, Any]] = []
        trunc_all_passed = True
        pert_all_passed = True
        any_insufficient = False
        for cutoff_row in cutoffs:
            cutoff_date = loaded.panel.calendar[cutoff_row].isoformat()
            n_cmp_rows = cutoff_row + 1
            trunc_sl = truncate_slice(loaded, cutoff_row)
            trunc_exec, trunc_vals = executor.compute(trunc_sl, kind="factor_validation_truncated", window_start_row=0)
            pert_sl = perturbed_slice(loaded, cutoff_row)
            pert_exec, pert_vals = executor.compute(pert_sl, kind="factor_validation_perturbed", window_start_row=0)
            full_cut = full_values[:n_cmp_rows]
            if trunc_vals is not None and pert_vals is not None:
                trunc_cut = trunc_vals[:n_cmp_rows]
                pert_cut = pert_vals[:n_cmp_rows]
                cmp_ft = compare_arrays(
                    full_cut, trunc_cut, calendar=full_slice.calendar[:n_cmp_rows], symbols=full_slice.symbols,
                    atol=TRUNCATION_ATOL, rtol=TRUNCATION_RTOL, min_overlap=VALIDATION_MIN_OVERLAP,
                )
                cmp_fp = compare_arrays(
                    full_cut, pert_cut, calendar=full_slice.calendar[:n_cmp_rows], symbols=full_slice.symbols,
                    atol=TRUNCATION_ATOL, rtol=TRUNCATION_RTOL, min_overlap=VALIDATION_MIN_OVERLAP,
                )
                cmp_tp = compare_arrays(
                    trunc_cut, pert_cut, calendar=full_slice.calendar[:n_cmp_rows], symbols=full_slice.symbols,
                    atol=TRUNCATION_ATOL, rtol=TRUNCATION_RTOL, min_overlap=VALIDATION_MIN_OVERLAP,
                )
                cut_passed = bool(cmp_ft["passed"] and cmp_fp["passed"] and cmp_tp["passed"])
                if cmp_ft.get("insufficient_overlap") or cmp_fp.get("insufficient_overlap"):
                    any_insufficient = True
                samples_all = (cmp_ft.get("samples") or [])[:5] + (cmp_fp.get("samples") or [])[:5]
                cutoff_reports.append({
                    "method": "3-way compare on rows <= cutoff: full-history vs truncated-at-cutoff vs future-perturbed-after-cutoff",
                    "cutoff_date": cutoff_date,
                    "cutoff_row": int(cutoff_row),
                    "rows_compared": int(n_cmp_rows),
                    "passed": cut_passed,
                    "full_vs_truncated": {k: v for k, v in cmp_ft.items() if k != "samples"} | {"samples": (cmp_ft.get("samples") or [])[:5]},
                    "full_vs_perturbed": {k: v for k, v in cmp_fp.items() if k != "samples"} | {"samples": (cmp_fp.get("samples") or [])[:5]},
                    "truncated_vs_perturbed": {k: v for k, v in cmp_tp.items() if k != "samples"},
                    "samples": samples_all,
                })
                if not (cmp_fp["passed"] and cmp_tp["passed"] and cmp_ft.get("insufficient_overlap") is False):
                    pert_all_passed = False
                if not cut_passed:
                    trunc_all_passed = False
            else:
                fail_which = "truncated" if trunc_vals is None else "perturbed"
                err_detail = (trunc_exec if trunc_vals is None else pert_exec).get("error") or "execution failed"
                cutoff_reports.append({
                    "cutoff_date": cutoff_date,
                    "cutoff_row": int(cutoff_row),
                    "passed": False,
                    "error": f"{fail_which} execution failed: {err_detail}",
                })
                trunc_all_passed = False
                pert_all_passed = False
        primary_rep = next((r for r in cutoff_reports if "full_vs_truncated" in r), cutoff_reports[0])
        trunc_ev = {
            "method": "3-way compare on rows <= cutoff: full-history vs truncated-at-cutoff vs future-perturbed-after-cutoff; finite-support-aware cutoffs",
            "cutoff_date": primary_rep.get("cutoff_date"),
            "cutoff_row": primary_rep.get("cutoff_row"),
            "rows_compared": primary_rep.get("rows_compared"),
            "cutoffs": cutoff_reports,
            "full_vs_truncated": primary_rep.get("full_vs_truncated"),
            "full_vs_perturbed": primary_rep.get("full_vs_perturbed"),
            "truncated_vs_perturbed": primary_rep.get("truncated_vs_perturbed"),
            "samples": primary_rep.get("samples") or [],
            "tolerance": {"atol": TRUNCATION_ATOL, "rtol": TRUNCATION_RTOL},
            "min_overlap": VALIDATION_MIN_OVERLAP,
        }
        if trunc_all_passed:
            tdetail = (
                f"trailing-only invariance holds on {primary_rep.get('rows_compared')} rows <= {primary_rep.get('cutoff_date')} "
                f"({len(cutoff_reports)} finite-support-aware cutoff(s); max_abs full-vs-trunc="
                f"{(primary_rep.get('full_vs_truncated') or {}).get('max_abs_diff')}, full-vs-perturbed="
                f"{(primary_rep.get('full_vs_perturbed') or {}).get('max_abs_diff')})"
            )
        elif any_insufficient:
            tdetail = "truncation invariance NOT verified: insufficient finite overlap (< min_overlap) at cutoff"
        else:
            tdetail = "truncation invariance FAILED: factor values before cutoff change when future data is removed/perturbed (look-ahead / global-time-statistic leak)"
        checks.append(_check("truncation_check", "PASS" if trunc_all_passed else "FAIL", tdetail, evidence=trunc_ev, critical=True))
        if pert_all_passed:
            pdetail = (
                f"perturbing rows after {primary_rep.get('cutoff_date')} does not change prior values "
                f"(max_abs_diff={(primary_rep.get('full_vs_perturbed') or {}).get('max_abs_diff')})"
            )
        elif any_insufficient:
            pdetail = "future data perturbation NOT verified: insufficient finite overlap (< min_overlap)"
        else:
            pdetail = "future data perturbation changed past factor values (look-ahead leak)"
        checks.append(
            _check(
                "future_data_perturbation", "PASS" if pert_all_passed else "FAIL", pdetail,
                evidence={
                    "cutoff_date": primary_rep.get("cutoff_date"),
                    "cutoff_row": primary_rep.get("cutoff_row"),
                    "cutoffs": cutoff_reports,
                    **{k: v for k, v in (primary_rep.get("full_vs_perturbed") or {}).items()},
                },
                critical=True,
            )
        )

    # ---- duplicate factor check (larger finite-rich sample; resampled from full_values)
    dup_sl, dup_vals = _robust_duplicate_slice(loaded, full_values, lookback=lookback)
    dup = _duplicate_check(dup_sl, dup_vals)
    checks.append(
        _check(
            "duplicate_factor",
            dup["status"],
            dup["detail"],
            evidence={
                "correlations": dup["correlations"],
                "n_candidates": dup["n_candidates"],
                "sample": dup["sample"],
                "method": dup.get("method"),
                "policy": dup.get("policy"),
                "blocking": False,
                "duplicate_class": dup.get("duplicate_class"),
                "matched_factors": dup.get("matched_factors") or [],
                "matches": dup.get("matches") or [],
                "reason": dup.get("reason"),
            },
            critical=False,
        )
    )

    # ---- reference comparison (optional; never causes validation FAIL unless the
    # reference imports the factor under test or numerically mismatches)
    ref_file = None if (inline or not research_id) else factor_reference_file(store, research_id, factor_id)
    if ref_file is None:
        checks.append(
            _check(
                "reference_comparison", "WARN",
                "no independent reference implementation found (tests/reference.py defining compute_reference(data, context)); "
                "manual/reference independent calculation is recommended for VALIDATED confidence",
                evidence={"expected_location": "tests/reference.py", "blocking": False},
            )
        )
    else:
        ref_text = ref_file.read_text(encoding="utf-8", errors="replace")
        reuse_hit = _reference_reuses_factor(ref_text)
        if reuse_hit:
            checks.append(
                _check(
                    "reference_comparison", "FAIL",
                    "reference.py imports/loads the factor module under test; reference must be an independent implementation",
                    evidence={"reference_file": ref_file.name}, critical=True,
                )
            )
        elif _reference_looks_like_stub(ref_text):
            checks.append(
                _check(
                    "reference_comparison", "WARN",
                    "no independent reference implementation (tests/reference.py is the unimplemented starter stub); "
                    "implement compute_reference or delete the file; non-blocking optional check",
                    evidence={"reference_file": ref_file.name, "stub": True, "blocking": False},
                )
            )
        elif sample_vals1 is None:
            checks.append(_check("reference_comparison", "FAIL", "sample execution unavailable for reference comparison", critical=True))
        else:
            ref_exec, ref_vals = executor.compute(sample, kind="factor_validation_reference", window_start_row=sample_ws, mode="reference")
            if ref_vals is None:
                st = ref_exec.get("status")
                checks.append(
                    _check(
                        "reference_comparison",
                        "WARN",
                        f"reference execution not completed ({st}): {ref_exec.get('reason') or ref_exec.get('error')}"
                        + ("; approve the reference file hash via `research execution approve` to enable reference comparison" if st == "APPROVAL_REQUIRED" else ""),
                        evidence={**_compact_run(ref_exec), "blocking": False},
                        critical=False,
                    )
                )
            else:
                cmp_ref = compare_arrays(
                    sample_vals1, ref_vals, calendar=sample.calendar, symbols=sample.symbols,
                    atol=REFERENCE_ATOL, rtol=REFERENCE_RTOL, min_overlap=VALIDATION_MIN_OVERLAP,
                )
                if cmp_ref.get("insufficient_overlap"):
                    checks.append(
                        _check(
                            "reference_comparison", "FAIL",
                            f"independent reference comparison NOT verified: insufficient finite overlap "
                            f"(n_compared={cmp_ref['n_compared']} < min_overlap={VALIDATION_MIN_OVERLAP})",
                            evidence=cmp_ref, critical=True,
                        )
                    )
                elif cmp_ref["passed"]:
                    checks.append(
                        _check(
                            "reference_comparison", "PASS",
                            f"independent reference matches on sample ({sample.n_days}x{sample.n_syms}; max_abs_diff={cmp_ref['max_abs_diff']}, n_compared={cmp_ref['n_compared']})",
                            evidence=cmp_ref, critical=True,
                        )
                    )
                else:
                    checks.append(
                        _check(
                            "reference_comparison", "FAIL",
                            f"independent reference mismatch: n_mismatch={cmp_ref.get('n_mismatch')} max_abs_diff={cmp_ref['max_abs_diff']} n_compared={cmp_ref.get('n_compared')}",
                            evidence=cmp_ref, critical=True,
                        )
                    )

    # ---- resource limits summary
    exec_records = [r for r in executor.runs if isinstance(r, dict)]
    statuses = [str(r.get("status")) for r in exec_records]
    # the independent reference file is optional; its approval/availability/execution
    # failure must not turn resource_limits into a blocking FAIL.
    optional_ref_excluded = [
        r for r in exec_records
        if r.get("kind") == "factor_validation_reference" and r.get("status") != "SUCCEEDED"
    ]
    required_records = [
        r for r in exec_records
        if not (r.get("kind") == "factor_validation_reference" and r.get("status") != "SUCCEEDED")
    ]
    statuses_required = [str(r.get("status")) for r in required_records]
    non_ok = [r for r in required_records if r.get("status") != "SUCCEEDED"]
    timeouts = [r for r in required_records if r.get("status") in ("TIMEOUT", "MEMORY_LIMIT_EXCEEDED", "OUTPUT_LIMIT_EXCEEDED", "CPU_LIMIT_EXCEEDED", "CANCELLED")]
    req_limits = next((r.get("resource_limits_requested") for r in exec_records if r.get("resource_limits_requested")), {}) or (
        {"profile": "safe_expression_engine"} if rec.get("definition_type") == "expression" else {}
    )
    enforced = sorted({x for r in exec_records for x in (r.get("limits_enforced") or [])})
    not_enforced = sorted({x for r in exec_records for x in (r.get("limits_not_enforced") or [])})
    is_python = rec.get("definition_type") == "python"
    if timeouts:
        rl_status = "FAIL"
        rl_detail = f"resource limit hit during validation: {[r.get('status') for r in timeouts]}"
    elif non_ok:
        rl_status = "FAIL"
        rl_detail = f"{len(non_ok)} validation execution(s) failed: {[r.get('status') for r in non_ok]}"
    elif is_python:
        rl_status = "WARN"
        rl_detail = (
            "executions within requested limits; trusted subprocess enforces wall timeout/RLIMIT_CPU/RLIMIT_FSIZE/"
            "RSS-poll/concurrency; filesystem & network isolation NOT enforced (no OS sandbox)"
        )
    else:
        rl_status = "PASS"
        rl_detail = "safe expression engine in-process; no Python code executed"
    checks.append(
        _check(
            "resource_limits",
            rl_status,
            rl_detail,
            evidence={
                "requested": req_limits,
                "enforced": enforced,
                "not_enforced": not_enforced,
                "executions": len(exec_records),
                "statuses": statuses,
                "required_executions": len(required_records),
                "required_statuses": statuses_required,
                "optional_reference_executions_excluded": [
                    {"status": r.get("status"), "error_code": r.get("error_code")} for r in optional_ref_excluded
                ],
                "max_wall_seconds": max([r.get("wall_seconds") or 0 for r in required_records], default=0),
                "max_peak_memory_mb": max([r.get("peak_memory_mb") or 0 for r in required_records], default=0),
            },
            critical=True,
        )
    )

    # ---- static safety scan (advisory only, python)
    if is_python:
        code_text = (vdir / "factor.py").read_text(encoding="utf-8", errors="replace")
        scan = _safety_scan(code_text)
        checks.append(
            _check(
                "static_safety_scan",
                "WARN" if scan["hits"] else "PASS",
                (
                    f"advisory static scan hits: {[h['category'] for h in scan['hits']]} - NOT a sandbox (no enforcement claim)"
                    if scan["hits"] else "advisory static scan: no suspicious patterns found (NOT a sandbox; not proof of safety)"
                ),
                evidence=scan,
            )
        )

    failed = [c for c in checks if c["status"] == "FAIL"]
    passed = len(failed) == 0
    result = _finalize_validation(
        store, research_id, factor_id, ver, rec, checks, warnings,
        executions=executor.runs, start_d=start_d, end_d=end_d,
        elapsed=time.perf_counter() - t0, status_override="PASS" if passed else "FAIL",
        next_actions=_validation_next_actions(
            research_id or "", factor_id or "", ver, "PASS" if passed else "FAIL",
            inline=inline, expression=(str(expression) if expression is not None else None),
        ),
        save=save and not inline,
        validation_started_at=started_at_iso,
    )
    return result


def _validation_next_actions(
    research_id: str,
    factor_id: str,
    version: str,
    status: str,
    *,
    inline: bool = False,
    expression: str | None = None,
) -> list[str]:
    if inline or not research_id:
        expr = (expression or "<expression>").replace("'", "")
        eval_action = (
            f"uv run quantlab factor evaluate --expression '{expr}' --start <start> --end <end> "
            "--horizon 5 --frequency weekly --json"
        )
        init_action = (
            "uv run quantlab factor init --research-id <rid> --factor-id <fid> --definition-type expression "
            f"--expression '{expr}' --description '<description>' --formula '<exact definition>' --json"
        )
        if status == "PASS":
            return [
                eval_action,
                init_action,
                "uv run quantlab factor register --research-id <rid> --factor-id <fid> --json",
            ]
        return [
            "fix the reported FAIL checks in the expression",
            eval_action,
            init_action,
        ]
    base = f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {version} --json"
    approve_action = (
        f"uv run quantlab research execution approve --research-id {research_id} --factor-id {factor_id} "
        f"--version {version} --approver <name> --review-hash <sha256-of-reviewed-diff> --json"
    )
    if status == "CONTENT_MISMATCH":
        return [
            f"uv run quantlab factor restore --research-id {research_id} --factor-id {factor_id} --version {version} --json",
            "or remove extra workspace tests/reference files / bump factor_version, register a new version and re-approve",
            base,
        ]
    if status == "APPROVAL_REQUIRED":
        return [
            approve_action,
            base,
            "uv run quantlab research execution backends --json  # check whether an isolated container backend is available",
        ]
    if status == "UNAVAILABLE":
        return [
            "uv run quantlab research execution backends --json  # read install_instructions / backend evidence",
            "install/enable a Docker/Podman runtime and build the sandbox image (see `docker/Dockerfile.research` / backends install_instructions), then re-run backends --json",
            f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {version} --backend trusted_subprocess --json  # approved reviewed code only",
        ]
    if status == "PASS":
        return [
            f"uv run quantlab factor run --research-id {research_id} --factor-id {factor_id} --version {version} --start <start> --end <end> --json",
            f"uv run quantlab factor inspect --research-id {research_id} --factor-id {factor_id} --json",
        ]
    return [
        "fix the reported FAIL checks in factor.py/tests (optional reference.py), bump factor_version, re-register and re-approve",
        f"uv run quantlab factor diff --research-id {research_id} --factor-id {factor_id} --from-version {version} --to-version <new_version> --json",
        base,
    ]


def _finalize_validation(
    store: Any,
    research_id: str,
    factor_id: str,
    version: str,
    rec: dict[str, Any],
    checks: list[dict[str, Any]],
    warnings: list[str],
    *,
    executions: list[dict[str, Any]],
    start_d: dt.date,
    end_d: dt.date,
    elapsed: float,
    status_override: str,
    next_actions: list[str],
    save: bool,
    validation_started_at: str | None = None,
) -> dict[str, Any]:
    counts = _summarize(checks)
    passed = status_override == "PASS"
    validated_at = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
    result = {
        "schema": VALIDATION_SCHEMA,
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": version,
        "definition_type": rec.get("definition_type"),
        "code_hash": rec.get("code_hash"),
        "metadata_hash": rec.get("metadata_hash"),
        "content_hash": rec.get("content_hash"),
        "data_version": next((e.get("data_version") for e in executions if isinstance(e, dict) and e.get("data_version")), None),
        "start": start_d.isoformat(),
        "end": end_d.isoformat(),
        "status": status_override,
        "passed": passed,
        "checks": checks,
        "summary": counts,
        "failed_checks": [c["check_id"] for c in checks if c["status"] == "FAIL"],
        "warning_checks": [c["check_id"] for c in checks if c["status"] == "WARN"],
        "warnings": warnings
        + [f"{c['check_id']}: {c['detail']}" for c in checks if c.get("status") == "WARN"]
        + [
            "Validation checks cannot alone prove absence of look-ahead; combined with PIT slice boundary (no labels) and truncation/perturbation tests.",
            "2016-2025 history is EXPLORATORY; validation is not an alpha verdict.",
        ],
        "validation_policy": {
            "duplicate_factor": "NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE",
            "reference_comparison": "OPTIONAL_REFERENCE_NON_BLOCKING_UNLESS_REUSE_OR_MISMATCH",
            "policy": "every FAIL check blocks validation PASS and backtest; critical flags mark the blocking checks "
                      "(schema, NaN/Inf, constant, lookahead/truncation, permutation, determinism, reference mismatch/reuse, "
                      "dependency hash, coverage, resource limits, input fields); built-in duplicate detection is a "
                      "non-blocking informational WARN with evidence; the independent reference is optional and a missing/"
                      "unimplemented/unapproved reference is a non-blocking WARN",
        },
        "duplicate_factor_evidence": next(
            (
                {
                    "status": c.get("status"),
                    "detail": c.get("detail"),
                    "method": (c.get("evidence") or {}).get("method"),
                    "blocking": False,
                    "policy": (c.get("evidence") or {}).get("policy"),
                    "duplicate_class": (c.get("evidence") or {}).get("duplicate_class"),
                    "matched_factors": (c.get("evidence") or {}).get("matched_factors") or [],
                    "correlations": ((c.get("evidence") or {}).get("correlations") or [])[:5],
                }
                for c in checks
                if c.get("check_id") == "duplicate_factor"
            ),
            None,
        ),
        "executions": [_compact_run(e) for e in executions if isinstance(e, dict)],
        "elapsed_seconds": round(elapsed, 3),
        "validation_tool_version": "1",
        "next_actions": next_actions,
        "validated_at": validated_at,
        # Set before the immutable record is serialized so the on-disk evidence says
        # persisted=true when written (path/hash linkage stays in the API response).
        "persisted": bool(save and research_id),
    }
    if save and research_id:
        from quantlab.lab.custom_factor import (
            append_lifecycle,
            lifecycle_events,
            update_validation_state,
            write_validation_record,
        )

        written = write_validation_record(store, research_id, factor_id, version, result)
        update_validation_state(
            store, research_id, factor_id, version,
            record_rel_path=written["record_rel_path"],
            record_sha256=written["record_sha256"],
            status=status_override,
            passed=passed,
            validated_at=validated_at,
            start=result["start"],
            end=result["end"],
        )
        events = lifecycle_events(store, research_id, factor_id, version)
        current = events[-1]["status"] if events else "DRAFT"
        if current == "DRAFT":
            append_lifecycle(
                store, research_id, factor_id, version, "VALIDATING",
                reason="validation started", actor="quantlab", at=validation_started_at,
            )
            current = "VALIDATING"
        if passed:
            if current in ("DRAFT", "VALIDATING"):
                append_lifecycle(
                    store, research_id, factor_id, version, "VALIDATED",
                    reason="all validation checks passed (no FAIL)", actor="quantlab",
                )
        else:
            failed_desc = ", ".join(result["failed_checks"][:8]) or "see validation evidence"
            superseded = current in ("VALIDATED", "RESEARCHED")
            append_lifecycle(
                store, research_id, factor_id, version, "VALIDATING",
                reason=(
                    f"validation FAILED (status={status_override}): {failed_desc}"
                    + ("; previous VALIDATED state superseded by failing re-validation" if superseded else "")
                ),
                actor="quantlab", force=True,
            )
        result["persisted"] = True
        result["validation_record_path"] = written["record_path"]
        result["validation_record_sha256"] = written["record_sha256"]
        result["validation_record_rel_path"] = written["record_rel_path"]
        result["legacy_validation_json"] = written["legacy_path"]
        result["legacy_validation_json_written"] = written["legacy_written"]
    return result


__all__ = [
    "VALIDATION_SCHEMA",
    "compare_arrays",
    "validate_factor",
]
