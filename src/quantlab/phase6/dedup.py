"""Phase 6.4 Factor Deduplication: expression/AST equivalence + statistical similarity.

Mathematical equivalence (exact/canonical/negation/proportional/monotone) is kept
separate from statistical similarity (cross-sectional Spearman, factor-return
correlation, signal/Top-N overlap, marginal/residual IC, exposure similarity).
Statistical similarity never deletes or overwrites factor records; it records
relationships, clusters and suggested families on an explicit common universe
and time window.  Selection/dedup on exploratory data never uses future holdout
data (2026+ is not used for factor selection here).
"""

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any

import numpy as np

from quantlab.engine import expressions as ex
from quantlab.phase6.factor_factory import (
    MONOTONE_WRAPPERS,
    ast_to_string,
    canonicalize_ast,
    parse_safe_expression,
)

RELATIONS = (
    "EXACT_IDENTICAL",
    "CANONICAL_AST_EQUIVALENT",
    "NEGATION",
    "PROPORTIONAL",
    "MONOTONE_EQUIVALENT",
    "NONE",
)


def _canon_hash(ast: dict[str, Any]) -> str:
    return hashlib.sha256(ex.canonical_expression(canonicalize_ast(ast)).encode()).hexdigest()[:16]


def _strip_scalar(ast: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    """Strip multiplicative scalar constants; returns (scalar, remaining AST)."""
    c = canonicalize_ast(ast)
    scalar = 1.0
    node = c
    if node.get("op") == "multiply":
        consts = []
        others = []
        for a in node.get("args") or []:
            if a.get("op") == "const":
                consts.append(float(a["value"]))
            else:
                others.append(a)
        for v in consts:
            scalar *= v
        if len(others) == 1:
            node = others[0]
        elif not others:
            return scalar, {"op": "const", "value": 1}
        else:
            node = {"op": "multiply", "args": others, "kwargs": {}}
    if node.get("op") == "negate":
        scalar *= -1.0
        node = canonicalize_ast(node["args"][0])
    return scalar, node


def _strip_monotone(ast: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    node = canonicalize_ast(ast)
    wrappers: list[str] = []
    while True:
        op = node.get("op")
        if op in MONOTONE_WRAPPERS and len(node.get("args") or []) == 1:
            wrappers.append(op)
            node = canonicalize_ast(node["args"][0])
        elif op == "negate" and len(node.get("args") or []) == 1:
            wrappers.append("negate")
            node = canonicalize_ast(node["args"][0])
        elif op == "multiply" and len(node.get("args") or []) == 2:
            args = node["args"]
            consts = [a for a in args if a.get("op") == "const"]
            others = [a for a in args if a.get("op") != "const"]
            if len(consts) == 1 and len(others) == 1:
                v = float(consts[0]["value"])
                if v < 0:
                    wrappers.append("negate")
                node = canonicalize_ast(others[0])
                continue
            break
        else:
            break
    return wrappers, node


def compare_expressions(expr_a: Any, expr_b: Any) -> dict[str, Any]:
    """Classify mathematical/structural relationship between two factor expressions."""
    ast_a = parse_safe_expression(expr_a)
    ast_b = parse_safe_expression(expr_b)
    ca, cb = canonicalize_ast(ast_a), canonicalize_ast(ast_b)
    ha, hb = _canon_hash(ast_a), _canon_hash(ast_b)
    str_a, str_b = ast_to_string(ca), ast_to_string(cb)
    if isinstance(expr_a, str) and isinstance(expr_b, str) and expr_a.strip() == expr_b.strip():
        return {"relation": "EXACT_IDENTICAL", "equivalent": True, "canonical_a": str_a, "canonical_b": str_b, "ast_hash_a": ha, "ast_hash_b": hb, "reason": "identical expression strings"}
    if ha == hb:
        return {"relation": "CANONICAL_AST_EQUIVALENT", "equivalent": True, "canonical_a": str_a, "canonical_b": str_b, "ast_hash_a": ha, "ast_hash_b": hb, "reason": "canonical ASTs are identical after algebraic normalization"}
    sa, base_a = _strip_scalar(ast_a)
    sb, base_b = _strip_scalar(ast_b)
    hb_a = _canon_hash(base_a)
    hb_b = _canon_hash(base_b)
    if hb_a == hb_b:
        ratio = sa / sb if sb != 0 else None
        if ratio is not None and ratio < 0:
            return {"relation": "NEGATION", "equivalent": True, "proportional_ratio": ratio, "canonical_a": str_a, "canonical_b": str_b, "ast_hash_a": ha, "ast_hash_b": hb, "reason": "same base expression multiplied by a negative constant"}
        if ratio is not None and abs(ratio - 1.0) > 1e-12:
            return {"relation": "PROPORTIONAL", "equivalent": True, "proportional_ratio": ratio, "canonical_a": str_a, "canonical_b": str_b, "ast_hash_a": ha, "ast_hash_b": hb, "reason": "same base expression multiplied by a positive scalar"}
    wa, ma = _strip_monotone(ast_a)
    wb, mb = _strip_monotone(ast_b)
    if _canon_hash(ma) == _canon_hash(mb) and (wa or wb):
        neg = ("negate" in wa) ^ ("negate" in wb)
        # opposite signs across two monotone transforms -> opposing monotone
        return {
            "relation": "NEGATION" if neg else "MONOTONE_EQUIVALENT",
            "equivalent": True,
            "monotone_wrappers_a": wa,
            "monotone_wrappers_b": wb,
            "canonical_a": str_a,
            "canonical_b": str_b,
            "ast_hash_a": ha,
            "ast_hash_b": hb,
            "reason": ("monotone increasing transforms of the same base" if not neg else "monotone transforms of the same base with opposite direction"),
        }
    return {
        "relation": "NONE", "equivalent": False, "canonical_a": str_a, "canonical_b": str_b,
        "ast_hash_a": ha, "ast_hash_b": hb,
        "reason": "no exact/AST/sign/proportional/monotone equivalence detected (statistical similarity may still exist)",
    }


def _rank_row(x: np.ndarray) -> np.ndarray:
    out = np.full(x.shape, np.nan, dtype=np.float64)
    ok = np.isfinite(x)
    if ok.sum() == 0:
        return out
    vals = x[ok]
    order = np.argsort(vals, kind="mergesort")
    ranks = np.empty(len(vals), dtype=np.float64)
    ranks[order] = np.arange(len(vals), dtype=np.float64)
    _, inv, counts = np.unique(vals, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    ranks = (sums / counts)[inv]
    out[ok] = ranks / max(len(vals) - 1, 1)
    return out


def _cs_spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 3:
        return None
    ra, rb = _rank_row(a[ok]), _rank_row(b[ok])
    if np.std(ra) <= 0 or np.std(rb) <= 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def _ic_series(sig: np.ndarray, fwd: np.ndarray, elig: np.ndarray) -> list[float]:
    out = []
    for i in range(sig.shape[0]):
        ok = elig[i] & np.isfinite(sig[i]) & np.isfinite(fwd[i])
        if ok.sum() < 30:
            out.append(float("nan"))
            continue
        s, y = _rank_row(sig[i][ok]), _rank_row(fwd[i][ok])
        if np.std(s) <= 0 or np.std(y) <= 0:
            out.append(float("nan"))
            continue
        out.append(float(np.corrcoef(s, y)[0, 1]))
    return out


def _ls_return(sig: np.ndarray, fwd: np.ndarray, elig: np.ndarray, top_n: int = 30) -> np.ndarray:
    out = np.full(sig.shape[0], np.nan)
    for i in range(sig.shape[0]):
        ok = elig[i] & np.isfinite(sig[i]) & np.isfinite(fwd[i])
        idx = np.flatnonzero(ok)
        if len(idx) < 2 * top_n:
            continue
        vals = sig[i][idx]
        order = np.argsort(vals, kind="mergesort")
        top = idx[order[-top_n:]]
        bot = idx[order[:top_n]]
        out[i] = float(np.nanmean(fwd[i][top]) - np.nanmean(fwd[i][bot]))
    return out


def _residual_ic(a: np.ndarray, b: np.ndarray, fwd: np.ndarray, elig: np.ndarray) -> tuple[list[float], int]:
    res_ics = []
    n_used = 0
    for i in range(a.shape[0]):
        ok = elig[i] & np.isfinite(a[i]) & np.isfinite(b[i]) & np.isfinite(fwd[i])
        if ok.sum() < 40:
            continue
        ra = _rank_row(a[i][ok])
        rb = _rank_row(b[i][ok])
        ry = _rank_row(fwd[i][ok])
        if np.std(ra) <= 0 or np.std(rb) <= 0 or np.std(ry) <= 0:
            continue
        X = np.column_stack([np.ones(len(rb)), rb])
        beta, *_ = np.linalg.lstsq(X, ra, rcond=None)
        resid = ra - X @ beta
        if np.std(resid) <= 0:
            continue
        res_ics.append(float(np.corrcoef(resid, ry)[0, 1]))
        n_used += 1
    return res_ics, n_used


def _topn_overlap(a: np.ndarray, b: np.ndarray, elig: np.ndarray, top_n: int = 30) -> dict[str, Any]:
    jac_top, jac_bot = [], []
    for i in range(a.shape[0]):
        ok = elig[i] & np.isfinite(a[i]) & np.isfinite(b[i])
        idx = np.flatnonzero(ok)
        if len(idx) < 2 * top_n:
            continue
        oa = np.argsort(a[i][idx], kind="mergesort")
        ob = np.argsort(b[i][idx], kind="mergesort")
        top_a = set(idx[oa[-top_n:]].tolist())
        top_b = set(idx[ob[-top_n:]].tolist())
        bot_a = set(idx[oa[:top_n]].tolist())
        bot_b = set(idx[ob[:top_n]].tolist())
        jac_top.append(len(top_a & top_b) / len(top_a | top_b))
        jac_bot.append(len(bot_a & bot_b) / len(bot_a | bot_b))
    return {
        "mean_top_n_jaccard": float(np.mean(jac_top)) if jac_top else None,
        "mean_bottom_n_jaccard": float(np.mean(jac_bot)) if jac_bot else None,
        "n_dates": len(jac_top),
    }


def statistical_similarity_from_arrays(
    a: np.ndarray,
    b: np.ndarray,
    fwd: np.ndarray,
    elig: np.ndarray,
    *,
    dates: list[str] | None = None,
    style_mats: dict[str, np.ndarray] | None = None,
    top_n: int = 30,
) -> dict[str, Any]:
    """Compute statistical similarity on aligned [dates x symbols] arrays."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    fwd = np.asarray(fwd, dtype=np.float64)
    elig = np.asarray(elig, dtype=bool)
    if a.shape != b.shape or a.shape != fwd.shape or a.shape != elig.shape:
        return {"status": "INVALID", "reason": "array shapes differ; comparison requires common universe/time grid"}
    n_dates = a.shape[0]
    sp, n_sp = [], 0
    for i in range(n_dates):
        ok = elig[i] & np.isfinite(a[i]) & np.isfinite(b[i])
        if ok.sum() < 30:
            continue
        v = _cs_spearman(a[i][ok], b[i][ok])
        if v is not None:
            sp.append(v)
            n_sp += 1
    if n_sp < 5:
        return {
            "status": "INSUFFICIENT_EVIDENCE",
            "reason": f"only {n_sp} dates with >=30 common eligible finite names; need >=5",
            "n_dates_common": n_sp, "common_universe_time": {"n_dates": n_dates, "dates": dates[:3] + dates[-3:] if dates else None},
        }
    ls_a, ls_b = _ls_return(a, fwd, elig, top_n=top_n), _ls_return(b, fwd, elig, top_n=top_n)
    ok_ls = np.isfinite(ls_a) & np.isfinite(ls_b)
    factor_corr = float(np.corrcoef(ls_a[ok_ls], ls_b[ok_ls])[0, 1]) if ok_ls.sum() >= 10 and np.std(ls_a[ok_ls]) > 0 and np.std(ls_b[ok_ls]) > 0 else None
    ic_a = _ic_series(a, fwd, elig)
    ic_b = _ic_series(b, fwd, elig)
    ic_a_arr, ic_b_arr = np.array(ic_a, dtype=np.float64), np.array(ic_b, dtype=np.float64)
    ok_ic = np.isfinite(ic_a_arr) & np.isfinite(ic_b_arr)
    ic_corr = float(np.corrcoef(ic_a_arr[ok_ic], ic_b_arr[ok_ic])[0, 1]) if ok_ic.sum() >= 10 and np.std(ic_a_arr[ok_ic]) > 0 and np.std(ic_b_arr[ok_ic]) > 0 else None
    res_a, n_res_a = _residual_ic(a, b, fwd, elig)
    res_b, n_res_b = _residual_ic(b, a, fwd, elig)
    overlap = _topn_overlap(a, b, elig, top_n=top_n)
    exposure_sim = {}
    exposure_cos = None
    if style_mats:
        exp_a, exp_b = [], []
        for name, s in sorted(style_mats.items()):
            s = np.asarray(s, dtype=np.float64)
            ca, cb = [], []
            for i in range(n_dates):
                ok = elig[i] & np.isfinite(a[i]) & np.isfinite(b[i]) & np.isfinite(s[i])
                if ok.sum() < 30:
                    continue
                va = _cs_spearman(a[i][ok], s[i][ok])
                vb = _cs_spearman(b[i][ok], s[i][ok])
                if va is not None and vb is not None:
                    ca.append(va)
                    cb.append(vb)
            ea = float(np.mean(ca)) if ca else None
            eb = float(np.mean(cb)) if cb else None
            exposure_sim[name] = {"a": ea, "b": eb, "abs_diff": abs(ea - eb) if (ea is not None and eb is not None) else None}
            if ea is not None and eb is not None:
                exp_a.append(ea)
                exp_b.append(eb)
        if len(exp_a) >= 2:
            va, vb = np.array(exp_a), np.array(exp_b)
            if np.std(va) > 0 and np.std(vb) > 0:
                exposure_cos = float(np.corrcoef(va, vb)[0, 1])
    med_sp = float(np.median(sp))
    factor_corr_abs = abs(factor_corr) if factor_corr is not None else 0.0
    sp_abs = abs(med_sp)
    signals = {
        "high_rank_corr": sp_abs >= 0.9,
        "high_factor_return_corr": factor_corr_abs >= 0.8,
        "high_top_n_overlap": (overlap.get("mean_top_n_jaccard") or 0) >= 0.7,
        "small_residual_ic": abs(float(np.mean(res_a))) < 0.005 if res_a else None,
    }
    n_sig = sum(1 for v in signals.values() if v)
    return {
        "status": "OK",
        "common_universe_time": {
            "n_dates": n_dates, "dates": dates[:3] + dates[-3:] if dates and len(dates) > 6 else dates,
            "universe_definition": "eligibility mask passed explicitly (common eligible rows only)",
            "n_dates_common": n_sp,
        },
        "daily_cross_sectional_spearman": {
            "mean": float(np.mean(sp)), "median": med_sp, "min": float(np.min(sp)), "max": float(np.max(sp)),
            "p10": float(np.quantile(sp, 0.10)), "p90": float(np.quantile(sp, 0.90)), "n_dates": n_sp,
        },
        "factor_return_correlation": factor_corr,
        "ic_series_correlation": ic_corr,
        "signal_overlap": overlap,
        "marginal_ic": {
            "ic_a_mean": float(np.nanmean(ic_a_arr)) if np.isfinite(ic_a_arr).any() else None,
            "ic_b_mean": float(np.nanmean(ic_b_arr)) if np.isfinite(ic_b_arr).any() else None,
            "ic_series_corr": ic_corr,
        },
        "residual_ic": {
            "a_orthogonal_to_b_mean": float(np.mean(res_a)) if res_a else None, "a_n_dates": n_res_a,
            "b_orthogonal_to_a_mean": float(np.mean(res_b)) if res_b else None, "b_n_dates": n_res_b,
            "note": "per-date cross-sectional rank-OLS residual of one factor on the other (common eligible names); residual IC vs forward returns",
        },
        "exposure_similarity": {"by_style": exposure_sim, "across_style_profile_corr": exposure_cos},
        "signals": signals,
        "statistical_class": "HIGHLY_SIMILAR" if n_sig >= 2 else ("MODERATELY_SIMILAR" if n_sig == 1 else "DISTINCT"),
        "note": "statistical similarity is not mathematical equivalence; differing records are never deleted",
    }


def _eval_expression_dense(panel: Any, expr: str) -> np.ndarray:
    from quantlab.engine.expressions import evaluate_dense
    from quantlab.factors.registry import normalize_factor

    try:
        ast = parse_safe_expression(expr)
        return np.asarray(evaluate_dense(ast, panel), dtype=np.float64)
    except Exception:  # noqa: BLE001
        try:
            fid = normalize_factor(expr)
            from quantlab.engine.expressions import EvalContext

            return np.asarray(EvalContext(panel).existing_factor(fid), dtype=np.float64)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"factor expression/factor not evaluable: {expr!r}: {exc}") from exc


def _prepare_common_window(store: Any, start: dt.date, end: dt.date, *, horizon: int = 5, universe: dict[str, Any] | None = None):
    from pathlib import Path

    import polars as pl

    from quantlab.engine import analytics as an
    from quantlab.engine.executor import OVERLAY_REL
    from quantlab.experiments.low_liquidity_research import (
        execution_aware_forward_returns,
        load_research_panel,
    )

    overlay = None
    op = Path(store.settings.artifacts_dir) / OVERLAY_REL
    if op.exists():
        overlay = pl.read_parquet(op)
    panel = load_research_panel(store, start_date=start, end_date=end, warmup_calendar_days=400, label_buffer_days=max(40, horizon + 5), float_shares_overlay=overlay)
    un = universe or {"markets": ["SH", "SZ"], "exclude_st": True, "st_mode": "research", "exclude_suspended": True, "exclude_zero_volume": True, "min_listing_days": 250}
    elig_full = an.eligible_mask(panel, un)
    schedule = an.signal_schedule(panel, start, end, frequency="weekly", every_n=5)
    rows = [int(s["signal_row"]) for s in schedule]
    dates = [panel.calendar[r].isoformat() for r in rows]
    fwd_full = execution_aware_forward_returns(panel, horizon)
    fwd = fwd_full[np.asarray(rows, dtype=np.int64)] if rows else np.zeros((0, panel.n_syms))
    elig = elig_full[np.asarray(rows, dtype=np.int64)] if rows else np.zeros((0, panel.n_syms), dtype=bool)
    return panel, rows, dates, fwd, elig, un


def _style_mats(panel: Any, rows: list[int]) -> dict[str, np.ndarray]:
    out = {}
    for name in ("log_market_cap", "amount_mean_20", "volatility_20", "momentum_20"):
        try:
            out[name] = np.asarray(panel.factor_dense(name, window_mode="trading_days", max_calendar_span=None), dtype=np.float64)[np.asarray(rows, dtype=np.int64)]
        except Exception:  # noqa: BLE001
            continue
    return out


def statistical_similarity(
    store: Any,
    expr_a: str,
    expr_b: str,
    *,
    start: str = "2016-01-01",
    end: str = "2025-12-31",
    horizon: int = 5,
    top_n: int = 30,
    universe: dict[str, Any] | None = None,
    common_dates: list[str] | None = None,
) -> dict[str, Any]:
    """Statistical comparison of two expressions/factors on an explicit common window."""
    structural = compare_expressions(expr_a, expr_b)
    try:
        panel, rows, dates, fwd, elig, un = _prepare_common_window(store, dt.date.fromisoformat(start), dt.date.fromisoformat(end), horizon=horizon, universe=universe)
        if not rows:
            return {"status": "INSUFFICIENT_EVIDENCE", "reason": "no weekly signal dates in window", "structural": structural}
        a = _eval_expression_dense(panel, expr_a)[np.asarray(rows, dtype=np.int64)]
        b = _eval_expression_dense(panel, expr_b)[np.asarray(rows, dtype=np.int64)]
        style = _style_mats(panel, rows)
    except Exception as exc:  # noqa: BLE001
        return {"status": "INSUFFICIENT_EVIDENCE", "reason": f"{type(exc).__name__}: {exc}", "structural": structural}
    sim = statistical_similarity_from_arrays(a, b, fwd, elig, dates=dates, style_mats=style, top_n=top_n)
    if sim.get("status") != "OK":
        return {**sim, "structural": structural}
    # exposure similarity per common window as returned
    final_class = "MATHEMATICALLY_EQUIVALENT" if structural.get("equivalent") else sim["statistical_class"]
    return {
        "schema": "quantlab.factor_similarity.v1",
        "factor_a": expr_a, "factor_b": expr_b,
        "structural": structural,
        "statistical": sim,
        "classification": final_class,
        "statistical_not_equivalent_note": "statistical similarity is not mathematical equivalence; records are retained (no deletion)",
        "window": {"start": start, "end": end, "horizon": horizon, "frequency": "weekly"},
        "universe": {"definition": un, "n_dates": len(rows)},
    }


def cluster_factors(
    store: Any,
    factors: list[str],
    *,
    start: str = "2016-01-01",
    end: str = "2025-12-31",
    horizon: int = 5,
    top_n: int = 30,
    corr_threshold: float = 0.85,
    universe: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pairwise structural + statistical similarity and deterministic clustering.

    Only the common eligible universe/time grid is used; no future data.
    """
    try:
        panel, rows, dates, fwd, elig, un = _prepare_common_window(store, dt.date.fromisoformat(start), dt.date.fromisoformat(end), horizon=horizon, universe=universe)
        if not rows:
            return {"status": "INSUFFICIENT_EVIDENCE", "reason": "no weekly signal dates"}
        arrays = {f: _eval_expression_dense(panel, f)[np.asarray(rows, dtype=np.int64)] for f in factors}
        style = _style_mats(panel, rows)
    except Exception as exc:  # noqa: BLE001
        return {"status": "INSUFFICIENT_EVIDENCE", "reason": f"{type(exc).__name__}: {exc}"}
    pairs = []
    n = len(factors)
    adj: dict[str, set[str]] = {f: set() for f in factors}
    for i in range(n):
        for j in range(i + 1, n):
            fa, fb = factors[i], factors[j]
            struct = compare_expressions(fa, fb)
            stat = statistical_similarity_from_arrays(arrays[fa], arrays[fb], fwd, elig, dates=dates, style_mats=style, top_n=top_n)
            med_sp = ((stat.get("daily_cross_sectional_spearman") or {}).get("median")) if stat.get("status") == "OK" else None
            fc = stat.get("factor_return_correlation") if stat.get("status") == "OK" else None
            score = max(abs(med_sp or 0.0), abs(fc or 0.0))
            similar = bool(struct.get("equivalent")) or score >= corr_threshold
            pairs.append({
                "a": fa, "b": fb, "structural_relation": struct.get("relation"),
                "mathematically_equivalent": bool(struct.get("equivalent")),
                "median_spearman": med_sp, "factor_return_correlation": fc,
                "statistical_status": stat.get("status"), "similarity_score": score,
                "clustered_together": similar,
                "statistical_detail": {k: stat.get(k) for k in ("signals", "statistical_class", "signal_overlap", "residual_ic", "exposure_similarity")} if stat.get("status") == "OK" else {"reason": stat.get("reason")},
            })
            if similar:
                adj[fa].add(fb)
                adj[fb].add(fa)
    # connected components / greedy clustering deterministic
    visited: set[str] = set()
    clusters: list[list[str]] = []
    for f in sorted(factors):
        if f in visited:
            continue
        stack = [f]
        comp = []
        while stack:
            x = stack.pop()
            if x in visited:
                continue
            visited.add(x)
            comp.append(x)
            stack.extend(sorted(adj[x] - visited))
        clusters.append(sorted(comp))
    family_map = {f: f"family_{i}" for i, comp in enumerate(clusters) for f in comp}
    return {
        "schema": "quantlab.factor_clustering.v1",
        "status": "OK",
        "window": {"start": start, "end": end, "horizon": horizon, "frequency": "weekly"},
        "universe": {"definition": un, "n_dates": len(rows), "n_factors": n},
        "threshold": corr_threshold,
        "pairs": pairs,
        "clusters": clusters,
        "family_assignment": family_map,
        "records_deleted": 0,
        "note": "clusters/families are metadata only; factor records are never deleted",
    }
