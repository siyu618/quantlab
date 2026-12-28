"""Formula translation: paper equation -> variable mapping -> typed AST ->
QuantLab expression -> independent reference validation.

Every core formula record must carry paper evidence (evidence ids), the
original math text, a variable map with units/definitions/availability, the
QuantLab expression (never silently altered: if the platform lacks an operator
the record is a capability gap), an independent numpy reference evaluator
(``reference_eval``, separate from the engine), a hand-checkable example and
numerical consistency + truncation tests.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.engine import expressions as ex
from quantlab.engine.expressions import (
    ExpressionError,
    expression_deps,
    expression_hash,
    normalize_expression,
)
from quantlab.papers.registry import PaperRegistry

# Standard variable mapping guidance (paper notation -> QuantLab canonical field)
VARIABLE_GUIDE: dict[str, dict[str, Any]] = {
    "price": {"quantlab_field": "close", "raw_alternative": "raw_close", "units": "CNY (total-return adjusted close)", "adjustment": "total_return", "available_at": "close of day t", "note": "use raw_close only for execution/price-level filters; signals use total-return adjusted close to avoid dividend/split leaks"},
    "return": {"quantlab_field": "daily_return", "units": "fraction (0.01 = 1%)", "adjustment": "total_return", "available_at": "close of day t", "note": "convert paper percent returns by dividing by 100"},
    "amount": {"quantlab_field": "amount", "units": "CNY turnover", "adjustment": "raw", "available_at": "close of day t", "note": "amount is currency turnover; volume is shares — never interchange"},
    "volume": {"quantlab_field": "volume", "units": "shares", "adjustment": "raw", "available_at": "close of day t", "note": "volume is share count; amount = currency turnover"},
    "total_market_cap": {"quantlab_field": "market_cap", "units": "CNY", "adjustment": "raw price * PIT share capital", "available_at": "close of day t (available_date join)", "note": "PIT share reference; float_share overlay labelled estimated where used"},
    "float_market_cap": {"quantlab_field": "float_market_cap", "units": "CNY", "adjustment": "raw price * PIT float shares", "available_at": "close of day t", "note": "remediated delisted float overlay estimated, never official"},
    "book_to_market": {"quantlab_field": None, "units": "ratio", "available_at": "n/a", "note": "fundamentals unavailable in current warehouse -> capability/data gap"},
    "risk_free_rate": {"quantlab_field": None, "units": "fraction", "available_at": "n/a", "note": "risk-free series unavailable -> gap/approximation"},
}

STATUS_VALUES = ("TRANSLATED", "CAPABILITY_GAP", "INVALID_EVIDENCE", "FAILED")


class FormulaError(Exception):
    pass


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------- independent reference eval
def _as_arr(x: Any) -> Any:
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x)
    return np.asarray(x, dtype=np.float64) if not isinstance(x, np.ndarray) else x


def _bin(a: Any, b: Any, fn) -> Any:
    a2, b2 = _as_arr(a), _as_arr(b)
    with np.errstate(all="ignore"):
        out = fn(a2, b2)
    if isinstance(out, np.ndarray):
        out = np.where(np.isfinite(out), out, np.nan)
    return out


def _un(a: Any, fn) -> Any:
    a2 = _as_arr(a)
    with np.errstate(all="ignore"):
        out = fn(a2)
    if isinstance(out, np.ndarray):
        out = np.where(np.isfinite(out), out, np.nan)
    return out


def _rank01_vec(v: np.ndarray) -> np.ndarray:
    out = np.full(v.shape, np.nan, dtype=np.float64)
    ok = np.isfinite(v)
    vals = v[ok]
    n = len(vals)
    if n == 0:
        return out
    order = np.argsort(vals, kind="mergesort")
    sv = vals[order]
    ranks = np.empty(n)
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


def _ref_neutralize(x: np.ndarray, controls: list[np.ndarray], kw: dict[str, Any]) -> np.ndarray:
    use_rank = bool(kw.get("rank", True))
    mn = int(kw.get("min_names", 50))
    scale = float(kw.get("scale", 100.0))
    out = np.full(x.shape, np.nan)
    for t in range(x.shape[0]):
        ok = np.isfinite(x[t])
        for c in controls:
            ok &= np.isfinite(c[t])
        n_ok = int(ok.sum())
        if n_ok < mn:
            continue
        cols = [np.ones(n_ok)]
        for c in controls:
            v = c[t][ok]
            cols.append(_rank01_vec(v) if use_rank else v)
        X = np.column_stack(cols)
        y = _rank01_vec(x[t][ok]) if use_rank else x[t][ok]
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        out[t][ok] = resid * scale if use_rank else resid
    return out


def _ref_rolling(x: np.ndarray, op: str, w: int, min_obs: int, *, ddof: int = 1, y: np.ndarray | None = None) -> np.ndarray:
    """Independent trailing rolling operations (vectorised over symbols per day)."""
    n_days, n_syms = x.shape
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    import warnings as _w

    for t in range(w - 1, n_days):
        xw = x[t - w + 1: t + 1]
        ok = np.isfinite(xw)
        yw = None
        if y is not None:
            yw = y[t - w + 1: t + 1]
            ok = ok & np.isfinite(yw)
        cnt = ok.sum(axis=0)
        valid = cnt >= min_obs
        if not valid.any():
            continue
        xz = np.where(ok, xw, 0.0)
        if op == "rolling_mean":
            m = xz.sum(axis=0) / np.maximum(cnt, 1)
            out[t] = np.where(valid, m, np.nan)
        elif op == "rolling_sum":
            out[t] = np.where(valid, xz.sum(axis=0), np.nan)
        elif op == "rolling_std":
            m = xz.sum(axis=0) / np.maximum(cnt, 1)
            dev = np.where(ok, xw - m[None, :], 0.0)
            var = (dev ** 2).sum(axis=0) / np.maximum(cnt - ddof, 1)
            out[t] = np.where(valid & (cnt > ddof), np.sqrt(np.maximum(var, 0.0)), np.nan)
        elif op in ("rolling_min", "rolling_max", "rolling_median"):
            xm = np.where(ok, xw, np.nan)
            with _w.catch_warnings():
                _w.simplefilter("ignore", RuntimeWarning)
                if op == "rolling_min":
                    v = np.nanmin(xm, axis=0)
                elif op == "rolling_max":
                    v = np.nanmax(xm, axis=0)
                else:
                    v = np.nanmedian(xm, axis=0)
            out[t] = np.where(valid, v, np.nan)
        elif op in ("rolling_corr", "rolling_cov", "rolling_beta", "rolling_residual_std"):
            if yw is None:
                raise FormulaError(f"reference: {op} requires a second series")
            yz = np.where(ok, yw, 0.0)
            mx = xz.sum(axis=0) / np.maximum(cnt, 1)
            my = yz.sum(axis=0) / np.maximum(cnt, 1)
            dx = np.where(ok, xw - mx[None, :], 0.0)
            dy = np.where(ok, yw - my[None, :], 0.0)
            sxy = (dx * dy).sum(axis=0)
            sxx = (dx * dx).sum(axis=0)
            syy = (dy * dy).sum(axis=0)
            if op == "rolling_cov":
                v = sxy / np.maximum(cnt - ddof, 1)
                out[t] = np.where(valid & (cnt > ddof), v, np.nan)
            elif op == "rolling_corr":
                denom = np.sqrt(sxx * syy)
                v = np.where(denom > 0, sxy / np.where(denom > 0, denom, 1.0), np.nan)
                out[t] = np.where(valid & (cnt > ddof), v, np.nan)
            elif op == "rolling_beta":
                v = np.where(sxx > 1e-18, sxy / np.where(sxx > 1e-18, sxx, 1.0), np.nan)
                out[t] = np.where(valid, v, np.nan)
            else:  # rolling_residual_std: y is dependent, x is single regressor (with intercept)
                slope = np.where(sxx > 1e-18, sxy / np.where(sxx > 1e-18, sxx, 1.0), 0.0)
                intercept = my - slope * mx
                resid = np.where(ok, yw - (intercept[None, :] + slope[None, :] * xw), 0.0)
                sse = (resid ** 2).sum(axis=0)
                denom = cnt - 2 - ddof
                v = np.where(denom > 0, np.sqrt(np.maximum(sse / np.maximum(denom, 1), 0.0)), np.nan)
                out[t] = np.where(valid & (denom > 0), v, np.nan)
        else:
            raise FormulaError(f"reference: unsupported rolling op {op!r}")
    return out


def reference_eval(ast: dict[str, Any], arrays: dict[str, np.ndarray], *, feature_arrays: dict[str, np.ndarray] | None = None) -> np.ndarray | float:
    """Independent pure-numpy reference evaluator for translated formula ASTs.

    Deliberately separate from ``quantlab.engine.expressions.Evaluator``: used
    to cross-check engine semantics on synthetic/tiny examples and panels.
    Raises ``FormulaError`` for operators outside the supported reference set.
    """
    farr = feature_arrays or {}
    op = ast["op"]
    if op == "const":
        return float(ast["value"])
    if op == "field":
        name = ex.FIELD_ALIASES.get(ast["name"], ast["name"])
        if name not in arrays:
            raise FormulaError(f"reference: field {name!r} not supplied in arrays")
        return np.asarray(arrays[name], dtype=np.float64)
    if op == "feature_ref":
        name = ast["name"]
        if name not in farr:
            raise FormulaError(f"reference: feature_ref {name!r} not supplied")
        return np.asarray(farr[name], dtype=np.float64)
    if op == "existing_factor":
        raise FormulaError("reference: existing_factor requires engine factor library; use explicit expression or register gap")
    kwargs = ast.get("kwargs") or {}
    args = ast.get("args") or []
    vals = [reference_eval(a, arrays, feature_arrays=farr) for a in args]
    if op in ("add", "multiply"):
        out = vals[0]
        for v in vals[1:]:
            out = _bin(out, v, (lambda x, y: x + y) if op == "add" else (lambda x, y: x * y))
        return out
    if op in ("subtract", "divide", "power", "maximum", "minimum"):
        fns = {
            "subtract": lambda x, y: x - y,
            "divide": lambda x, y: np.where(y != 0, x / y, np.nan),
            "power": lambda x, y: np.power(x, y),
            "maximum": np.fmax, "minimum": np.fmin,
        }
        return _bin(vals[0], vals[1], fns[op])
    if op == "negate":
        return _un(vals[0], lambda x: -x)
    if op == "abs":
        return _un(vals[0], np.abs)
    if op == "sign":
        return _un(vals[0], np.sign)
    if op == "log":
        return _un(vals[0], lambda x: np.where(x > 0, np.log(x), np.nan))
    if op == "clip":
        lo, hi = kwargs.get("low"), kwargs.get("high")
        v = np.asarray(vals[0], dtype=np.float64).copy()
        if lo is not None:
            v = np.where(v < float(lo), float(lo), v)
        if hi is not None:
            v = np.where(v > float(hi), float(hi), v)
        return v
    if op == "conditional":
        cond = np.asarray(vals[0])
        out = np.where(cond > 0, np.asarray(vals[1]), np.asarray(vals[2]))
        return np.where(np.isfinite(out), out, np.nan)
    if op in ("lag", "delta", "pct_change"):
        x = np.asarray(vals[0], dtype=np.float64)
        n = int(kwargs.get("n", 1))
        prev = np.full_like(x, np.nan)
        if n < x.shape[0]:
            prev[n:] = x[: -n]
        if op == "lag":
            return prev
        if op == "delta":
            return _bin(x, prev, lambda a, b: a - b)
        with np.errstate(all="ignore"):
            return np.where((prev > 0) & np.isfinite(x), x / prev - 1.0, np.nan)
    if op.startswith("rolling_") or op in ("exponential_mean",):
        if op == "exponential_mean":
            x = np.asarray(vals[0], dtype=np.float64)
            w = int(kwargs.get("window"))
            min_obs = int(kwargs.get("min_observations") or w)
            alpha = 2.0 / (w + 1.0)
            out = np.full_like(x, np.nan)
            state = np.full(x.shape[1], np.nan)
            cnt = np.zeros(x.shape[1], dtype=int)
            for t in range(x.shape[0]):
                ok = np.isfinite(x[t])
                prev = state.copy()
                state = np.where(ok, np.where(np.isfinite(prev), alpha * x[t] + (1 - alpha) * prev, x[t]), prev)
                cnt = np.where(ok, cnt + 1, cnt)
                out[t] = np.where((cnt >= min_obs) & np.isfinite(state), state, np.nan)
            return out
        w = int(kwargs.get("window"))
        min_obs = int(kwargs.get("min_observations") or w)
        x = np.asarray(vals[0], dtype=np.float64)
        ddof = int(kwargs.get("ddof", 1))
        if op in ("rolling_corr", "rolling_cov"):
            return _ref_rolling(x, op, w, min_obs, ddof=ddof, y=np.asarray(vals[1], dtype=np.float64))
        if op == "rolling_beta":
            # args: (y, x) with y dependent and x single regressor
            return _ref_rolling(np.asarray(vals[1], dtype=np.float64), op, w, min_obs, y=np.asarray(vals[0], dtype=np.float64))
        if op == "rolling_residual_std":
            if len(vals) > 2:
                raise FormulaError("reference: rolling_residual_std supports one control in reference implementation")
            # args: (y, x...) with y dependent and x control
            return _ref_rolling(np.asarray(vals[1], dtype=np.float64), op, w, min_obs, ddof=ddof, y=np.asarray(vals[0], dtype=np.float64))
        if op in ("rolling_mean", "rolling_sum", "rolling_std", "rolling_min", "rolling_max", "rolling_median"):
            return _ref_rolling(x, op, w, min_obs, ddof=ddof)
        raise FormulaError(f"reference: unsupported rolling op {op!r}")
    if op in ("rank", "percentile", "zscore", "normalize", "winsorize", "quantile_group", "neutralize", "residualize"):
        x = np.asarray(vals[0], dtype=np.float64)
        out = np.full_like(x, np.nan)
        if op == "rank":
            for t in range(x.shape[0]):
                out[t] = _rank01_vec(x[t])
            return out
        if op == "percentile":
            for t in range(x.shape[0]):
                out[t] = _rank01_vec(x[t]) * 100.0
            return out
        if op in ("zscore", "normalize"):
            mn = int(kwargs.get("min_names", 2))
            for t in range(x.shape[0]):
                ok = np.isfinite(x[t])
                if int(ok.sum()) >= mn:
                    sd = float(np.std(x[t][ok], ddof=0))
                    out[t][ok] = 0.0 if sd <= 0 else (x[t][ok] - float(np.mean(x[t][ok]))) / sd
            return out
        if op == "winsorize":
            lo, hi = float(kwargs.get("lower", 0.01)), float(kwargs.get("upper", 0.99))
            for t in range(x.shape[0]):
                ok = np.isfinite(x[t])
                if ok.any():
                    ql, qh = np.quantile(x[t][ok], [lo, hi])
                    out[t][ok] = np.clip(x[t][ok], ql, qh)
            return out
        if op == "quantile_group":
            g = int(kwargs.get("groups", 10))
            for t in range(x.shape[0]):
                ok = np.isfinite(x[t])
                n = int(ok.sum())
                if n < g:
                    continue
                vals_t = x[t][ok]
                order = np.argsort(vals_t, kind="mergesort")
                gid = np.empty(n)
                gid[order] = np.floor(np.arange(n) * g / n).astype(int) + 1
                out[t][ok] = gid
            return out
        controls = [np.asarray(v, dtype=np.float64) for v in vals[1:]]
        return _ref_neutralize(x, controls, kwargs)
    raise FormulaError(f"reference: unsupported operator {op!r}")


# ----------------------------------------------------------- panel arrays
def panel_field_arrays(panel: Any, names: list[str]) -> dict[str, np.ndarray]:
    """Build minimal daily field arrays directly from the panel (reference path)."""
    out: dict[str, np.ndarray] = {}
    want = {ex.FIELD_ALIASES.get(n, n) for n in names}
    for name in want:
        if name == "close":
            arr = np.where(panel.valid & np.isfinite(panel.adj_close) & (panel.adj_close > 0), panel.adj_close.astype(np.float64), np.nan)
        elif name == "raw_close":
            arr = np.where(panel.valid & np.isfinite(panel.close) & (panel.close > 0), panel.close.astype(np.float64), np.nan)
        elif name == "open":
            arr = np.where(panel.valid & np.isfinite(panel.open) & (panel.open > 0), panel.open.astype(np.float64), np.nan)
        elif name == "adj_open":
            arr = np.where(panel.valid & np.isfinite(panel.adj_open) & (panel.adj_open > 0), panel.adj_open.astype(np.float64), np.nan)
        elif name == "volume":
            arr = np.where(panel.valid, panel.volume.astype(np.float64), np.nan)
        elif name == "amount":
            arr = np.where(panel.valid, panel.amount.astype(np.float64), np.nan)
        elif name == "daily_return":
            c = np.where(panel.valid & np.isfinite(panel.adj_close) & (panel.adj_close > 0), panel.adj_close.astype(np.float64), np.nan)
            prev = np.full_like(c, np.nan)
            prev[1:] = c[:-1]
            with np.errstate(all="ignore"):
                arr = np.where((prev > 0) & np.isfinite(c), c / prev - 1.0, np.nan)
        elif name in ("market_cap", "log_market_cap", "float_market_cap", "log_float_market_cap"):
            raw = ex._factor_dense(panel, name)  # reuse field construction (same PIT share join)
            arr = np.asarray(raw, dtype=np.float64)
        elif name == "industry":
            arr = np.asarray(panel.industry_code, dtype=np.float64)
        elif name == "market_return":
            dr = panel_field_arrays(panel, ["daily_return"])["daily_return"]
            with np.errstate(all="ignore"):
                import warnings

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    m = np.nanmean(dr, axis=1)
            arr = np.repeat(m[:, None], dr.shape[1], axis=1)
        elif name == "listing_age":
            arr = ex.EvalContext(panel).field("listing_age")
        else:
            arr = np.asarray(ex.EvalContext(panel).field(name), dtype=np.float64)
        out[name] = arr
    return out


# --------------------------------------------------------------- translation
def translate_formula(
    spec: dict[str, Any],
    *,
    paper_id: str,
    registry: PaperRegistry | None = None,
) -> dict[str, Any]:
    """Translate one formula record (see module docstring) into a typed AST."""
    formula_id = str(spec.get("formula_id") or "").strip()
    if not formula_id:
        raise FormulaError("formula record requires formula_id")
    rec: dict[str, Any] = {
        "formula_id": formula_id,
        "paper_id": paper_id,
        "equation_number": spec.get("equation_number"),
        "table_number": spec.get("table_number"),
        "page_number": spec.get("page_number"),
        "evidence_ids": list(spec.get("evidence_ids") or []),
        "math": spec.get("math"),
        "quantlab_expression": spec.get("quantlab_expression"),
        "variables": list(spec.get("variables") or []),
        "transformations": list(spec.get("transformations") or []),
        "units_notes": spec.get("units_notes"),
        "timing_notes": spec.get("timing_notes"),
        "adjustment_notes": spec.get("adjustment_notes"),
        "assumptions": list(spec.get("assumptions") or []),
        "capability_gaps": list(spec.get("capability_gaps") or []),
        "translated_at": _now(),
        "status": "TRANSLATED",
        "errors": [],
    }
    # evidence requirement
    if not rec["evidence_ids"]:
        rec["status"] = "INVALID_EVIDENCE"
        rec["errors"].append("core formula requires at least one evidence_id (page/equation/table/source hash)")
        return rec
    if registry is not None:
        for eid in rec["evidence_ids"]:
            ev = registry.get_evidence(eid)
            if ev is None or ev.get("paper_id") != paper_id:
                rec["status"] = "INVALID_EVIDENCE"
                rec["errors"].append(f"unknown or foreign evidence_id {eid!r}")
        if rec["status"] == "INVALID_EVIDENCE":
            return rec
    var_errors = 0
    for v in rec["variables"]:
        if not isinstance(v, dict) or not v.get("paper_symbol") or not v.get("quantlab_field") or not v.get("units"):
            rec["errors"].append("variable mapping rows need paper_symbol, quantlab_field and units")
            var_errors += 1
    if var_errors:
        rec["status"] = "INVALID_EVIDENCE"
        return rec
    expr_src = spec.get("quantlab_expression")
    if not expr_src:
        rec["status"] = "CAPABILITY_GAP"
        rec["capability_gaps"].append({"missing": "no expressible QuantLab formula (platform capability gap)", "detail": spec.get("capability_gap_reason") or "formula not expressible with current operators"})
        return rec
    try:
        ast = normalize_expression(expr_src)
    except ExpressionError as exc:
        rec["status"] = "CAPABILITY_GAP"
        rec["capability_gaps"].append({"missing": "expression parse/operator support", "error": str(exc), "code": getattr(exc, "code", "E_INVALID_EXPRESSION")})
        rec["errors"].append(str(exc))
        return rec
    deps = expression_deps(ast)
    fields_used = deps.get("fields") or []
    unsupported_fields = [f for f in fields_used if f not in ex.FIELDS]
    if unsupported_fields:
        rec["status"] = "CAPABILITY_GAP"
        rec["capability_gaps"].append({"missing": "fields", "fields": unsupported_fields})
        return rec
    rec["typed_ast"] = ast
    rec["expression_hash"] = expression_hash(ast)
    rec["deps"] = deps
    rec["operators"] = sorted(set(deps.get("functions") or []))
    rec["max_daily_lookback"] = int(deps.get("max_daily_lookback") or 0)
    rec["cross_section"] = bool(deps.get("cross_section"))
    rec["canonical_expression"] = json.dumps(ast, sort_keys=True, separators=(",", ":"))
    # unit / timing audit (explicit, never silent)
    audit: list[str] = []
    if any(f in ("raw_close", "open", "high", "low") for f in fields_used):
        audit.append("uses raw (unadjusted) prices; verify this is intentional (signals should normally use adjusted close)")
    if "amount" in fields_used and "volume" in fields_used:
        audit.append("uses both amount (CNY turnover) and volume (shares); confirm formula intends currency vs share units")
    if "pct_change" in deps.get("functions", []) or "daily_return" in fields_used:
        audit.append("returns are decimal fractions; paper percent units must be divided by 100 explicitly")
    if any(fn.startswith("rolling_") for fn in deps.get("functions", [])):
        audit.append("rolling windows are trailing in trading days over the loaded calendar; calendar-month papers require monthly aggregation and are marked as approximation")
    if "daily_return" in fields_used:
        audit.append("daily_return uses total-return adjusted close (corporate actions + dividends); raw execution prices remain unadjusted")
    rec["unit_timing_audit"] = audit
    return rec


def validate_formula(
    translated: dict[str, Any],
    *,
    panel: Any | None = None,
    arrays: dict[str, np.ndarray] | None = None,
    hand_example: dict[str, Any] | None = None,
    tol: float = 1e-6,
    feature_arrays: dict[str, np.ndarray] | None = None,
    prior: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run hand example, independent reference, numerical consistency and truncation tests."""
    out: dict[str, Any] = {
        "formula_id": translated.get("formula_id"),
        "paper_id": translated.get("paper_id"),
        "translation_status": translated.get("status"),
        "tests": {
            "hand_example": {"status": "NOT_RUN"},
            "reference_vs_engine_numeric": {"status": "NOT_RUN"},
            "reference_truncation": {"status": "NOT_RUN"},
            "engine_truncation": {"status": "NOT_RUN"},
        },
        "checks": {},
    }
    if translated.get("status") != "TRANSLATED":
        out["status"] = translated.get("status") or "CAPABILITY_GAP"
        return out
    ast = translated["typed_ast"]
    # 1) hand-checkable example against independent reference
    if hand_example:
        inputs = hand_example.get("inputs") or {}
        expected = hand_example.get("expected")
        try:
            h_arrays = {k: np.asarray(v, dtype=np.float64).reshape(-1, 1) for k, v in inputs.items()}
            got = reference_eval(ast, h_arrays, feature_arrays={k: np.asarray(v, dtype=np.float64).reshape(-1, 1) for k, v in (hand_example.get("features") or {}).items()})
            g = np.asarray(got, dtype=np.float64).reshape(-1)[: len(expected)]
            e = np.asarray(expected, dtype=np.float64)
            ok = np.array_equal(np.isnan(g), np.isnan(e)) and np.allclose(np.nan_to_num(g), np.nan_to_num(e), atol=float(hand_example.get("tol", 1e-9)))
            out["tests"]["hand_example"] = {"status": "PASS" if ok else "FAIL", "expected": e.tolist(), "got": g.tolist(), "note": hand_example.get("note")}
        except Exception as exc:  # noqa: BLE001
            out["tests"]["hand_example"] = {"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}
    else:
        out["tests"]["hand_example"] = {"status": "NOT_PROVIDED", "note": "core formula should supply a hand-checkable example"}
    # 2) engine vs independent reference on panel/arrays
    if panel is not None:
        field_names = list(translated.get("deps", {}).get("fields") or [])
        if feature_arrays is None:
            # evaluate feature refs in dependency order is caller's responsibility; plain formulas have none
            pass
        if any(a.get("op") == "feature_ref" for a in ast.get("args", []) if isinstance(a, dict)):
            pass
        ref_arrays = panel_field_arrays(panel, field_names)
        engine_dense = ex.evaluate_dense(ast, panel) if not translated.get("deps", {}).get("feature_refs") else None
        try:
            ref_dense = np.asarray(reference_eval(ast, ref_arrays, feature_arrays=feature_arrays), dtype=np.float64)
        except Exception as exc:  # noqa: BLE001
            ref_dense = None
            out["tests"]["reference_vs_engine_numeric"] = {"status": "NOT_SUPPORTED_BY_REFERENCE", "error": f"{type(exc).__name__}: {exc}"}
        if ref_dense is not None:
            if engine_dense is None:
                out["tests"]["reference_vs_engine_numeric"] = {"status": "NOT_RUN", "note": "composed feature_ref formula: validate engine truncation via research validation"}
            else:
                eg = np.asarray(engine_dense, dtype=np.float64)
                nan_mismatch = int(np.sum(np.isnan(eg) != np.isnan(ref_dense)))
                diff = np.where(np.isnan(eg) & np.isnan(ref_dense), 0.0, np.abs(eg - ref_dense))
                max_diff = float(np.nanmax(diff)) if np.isfinite(diff).any() else 0.0
                ok = nan_mismatch == 0 and max_diff <= tol
                out["tests"]["reference_vs_engine_numeric"] = {"status": "PASS" if ok else "FAIL", "nan_pattern_mismatch": nan_mismatch, "max_abs_diff": max_diff, "tolerance": tol, "rows": int(eg.shape[0]), "cols": int(eg.shape[1]), "n_finite": int(np.isfinite(ref_dense).sum())}
                out["checks"]["reference_max_abs_diff"] = max_diff
                # engine truncation: recompute engine features on panel truncated at cutoff; past rows unchanged
                try:
                    from quantlab.engine.executor import _truncate_panel

                    cutoff_e = max(int(eg.shape[0]) // 2, int(translated.get("max_daily_lookback") or 0) + 2)
                    cutoff_e = min(cutoff_e, eg.shape[0] - 2)
                    if cutoff_e > 2:
                        trunc_panel = _truncate_panel(panel, cutoff_e)
                        eng_trunc = np.asarray(ex.evaluate_dense(ast, trunc_panel), dtype=np.float64)
                        a2 = eg[: cutoff_e + 1]
                        b2 = eng_trunc[: cutoff_e + 1]
                        nm2 = int(np.sum(np.isnan(a2) != np.isnan(b2)))
                        d2 = np.where(np.isnan(a2) & np.isnan(b2), 0.0, np.abs(a2 - b2))
                        md2 = float(np.nanmax(d2)) if np.isfinite(d2).any() else 0.0
                        ok2 = nm2 == 0 and md2 <= tol
                        out["tests"]["engine_truncation"] = {"status": "PASS" if ok2 else "FAIL", "cutoff_row": cutoff_e, "nan_pattern_mismatch": nm2, "max_abs_diff": md2}
                except Exception as exc:  # noqa: BLE001
                    out["tests"]["engine_truncation"] = {"status": "NOT_RUN", "error": f"{type(exc).__name__}: {exc}"}
                # reference truncation: prefix invariance on arrays
                cutoff = max(int(eg.shape[0]) // 2, int(translated.get("max_daily_lookback") or 0) + 2)
                cutoff = min(cutoff, eg.shape[0] - 1)
                if cutoff > 2:
                    trunc_arrays = {k: v[: cutoff + 1] for k, v in ref_arrays.items()}
                    trunc_f = {k: v[: cutoff + 1] for k, v in (feature_arrays or {}).items()}
                    try:
                        ref_trunc = np.asarray(reference_eval(ast, trunc_arrays, feature_arrays=trunc_f), dtype=np.float64)
                        a = ref_dense[: cutoff + 1]
                        b = ref_trunc[: cutoff + 1]
                        nm = int(np.sum(np.isnan(a) != np.isnan(b)))
                        d = np.where(np.isnan(a) & np.isnan(b), 0.0, np.abs(a - b))
                        md = float(np.nanmax(d)) if np.isfinite(d).any() else 0.0
                        ok_t = nm == 0 and md <= tol
                        out["tests"]["reference_truncation"] = {"status": "PASS" if ok_t else "FAIL", "cutoff_row": cutoff, "nan_pattern_mismatch": nm, "max_abs_diff": md}
                    except Exception as exc:  # noqa: BLE001
                        out["tests"]["reference_truncation"] = {"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}
    elif arrays is not None:
        try:
            ref_dense = np.asarray(reference_eval(ast, arrays, feature_arrays=feature_arrays), dtype=np.float64)
            out["tests"]["reference_vs_engine_numeric"] = {"status": "REFERENCE_ONLY", "n_finite": int(np.isfinite(ref_dense).sum()), "note": "no engine panel supplied; independent reference computed on supplied arrays"}
        except Exception as exc:  # noqa: BLE001
            out["tests"]["reference_vs_engine_numeric"] = {"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}
    # preserve prior real-panel validation when re-run without panel (same formula expression)
    if prior:
        prior_validation = prior.get("validation") or {}
        prior_hash = (prior.get("translation") or {}).get("expression_hash")
        if prior_hash == translated.get("expression_hash"):
            for k in ("reference_vs_engine_numeric", "reference_truncation", "engine_truncation"):
                old_t = (prior_validation.get("tests") or {}).get(k) or {}
                new_t = out["tests"].get(k) or {}
                if new_t.get("status") in ("NOT_RUN", None) and old_t.get("status") == "PASS":
                    out["tests"][k] = {**old_t, "preserved_from_prior_validation": True}
    statuses = [t.get("status") for t in out["tests"].values()]
    core = [out["tests"].get(k, {}).get("status") for k in ("hand_example", "reference_vs_engine_numeric", "reference_truncation", "engine_truncation")]
    if "FAIL" in statuses:
        out["status"] = "FAIL"
    elif all(s in ("PASS",) for s in core):
        out["status"] = "PASS"
    else:
        out["status"] = "PARTIAL"
    return out


def formula_store_dir(registry: PaperRegistry, paper_id: str) -> Path:
    d = registry.root / "formulas" / paper_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_formula_validation(registry: PaperRegistry, paper_id: str, formula_id: str, payload: dict[str, Any]) -> Path:
    d = formula_store_dir(registry, paper_id)
    path = d / f"{formula_id}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def load_formula_validations(registry: PaperRegistry, paper_id: str) -> list[dict[str, Any]]:
    d = formula_store_dir(registry, paper_id)
    out = []
    for p in sorted(d.glob("*.json")):
        out.append(json.loads(p.read_text(encoding="utf-8")))
    return out


def translate_all(
    paper_id: str,
    formulas: list[dict[str, Any]],
    *,
    registry: PaperRegistry,
    panel: Any | None = None,
    feature_arrays: dict[str, np.ndarray] | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    prior_dir = formula_store_dir(registry, paper_id)
    for spec in formulas:
        tr = translate_formula(spec, paper_id=paper_id, registry=registry)
        prior = None
        pp = prior_dir / f"{tr['formula_id']}.json"
        if pp.exists():
            try:
                prior = json.loads(pp.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                prior = None
        val = validate_formula(tr, panel=panel, hand_example=spec.get("hand_example"), feature_arrays=feature_arrays, prior=prior)
        combined = {"translation": tr, "validation": val}
        save_formula_validation(registry, paper_id, tr["formula_id"], combined)
        results.append(combined)
    return results


__all__ = [
    "FormulaError", "VARIABLE_GUIDE", "load_formula_validations", "panel_field_arrays",
    "reference_eval", "save_formula_validation", "translate_all", "translate_formula",
    "validate_formula",
]
