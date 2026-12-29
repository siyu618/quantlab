"""Phase 6.4 Factor Factory: safe expression-only factor generation & metadata.

Uses the existing Phase 4.1 safe expression parser/evaluator.  Never executes
Agent-generated Python.  Budgeted generation only (depth / nodes / windows /
variants / candidates); no brute force, genetic evolution or random expression
enumeration by default.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from quantlab.engine import expressions as ex
from quantlab.phase6 import common

GENERATION_MODES = (
    "base",
    "transform",
    "cross_section_standardize",
    "time_window",
    "interaction",
    "residual",
    "conditional",
    "segmented",
    "style_neutralize",
    "nonlinear",
    "risk_filter",
    "combination",
)

DEFAULT_BUDGET = {
    "max_depth": 6,
    "max_nodes": 25,
    "max_windows": 3,
    "max_variants": 12,
    "max_candidates": 30,
    "allow_random_enumeration": False,
    "allow_genetic": False,
}

MONOTONE_WRAPPERS = {"rank", "percentile", "zscore", "normalize", "winsorize", "log", "clip", "exponential_mean"}
NEGATIVE_WRAPPERS = {"negate"}
COMMUTATIVE = {"add", "multiply", "maximum", "minimum"}


# ----------------------------------------------------------- canonicalization
def _num_key(v: Any) -> str:
    if isinstance(v, bool):
        return str(v)
    try:
        f = float(v)
    except Exception:  # noqa: BLE001
        return json.dumps(v, sort_keys=True)
    if f == 0:
        f = 0.0
    if abs(f - round(f)) < 1e-12:
        return str(int(round(f)))
    return repr(round(f, 12))


def _const_node(v: Any) -> dict[str, Any]:
    f = float(v)
    return {"op": "const", "value": int(round(f)) if abs(f - round(f)) < 1e-12 else f}


def canonicalize_ast(ast: dict[str, Any]) -> dict[str, Any]:
    """Algebraic canonical AST: flatten/sort commutative ops, negate->multiply(-1),
    constant folding, double-negation cancellation, subtract->add(a, -b)."""
    op = ast.get("op")
    args = [canonicalize_ast(a) for a in ast.get("args") or []]
    kwargs = {k: v for k, v in (ast.get("kwargs") or {}).items()}
    if op == "const":
        return _const_node(ast.get("value"))
    if op == "field":
        return {"op": "field", "name": str(ast["name"])}
    if op == "feature_ref":
        return {"op": "feature_ref", "name": str(ast["name"])}
    if op == "negate":
        inner = args[0]
        if inner.get("op") == "const":
            return _const_node(-float(inner["value"]))
        return canonicalize_ast({"op": "multiply", "args": [_const_node(-1), inner], "kwargs": {}})
    if op == "subtract" and len(args) == 2:
        return canonicalize_ast({"op": "add", "args": [args[0], canonicalize_ast({"op": "negate", "args": [args[1]], "kwargs": {}})], "kwargs": {}})
    if op == "divide" and len(args) == 2 and args[1].get("op") == "const" and float(args[1]["value"]) != 0:
        inv = 1.0 / float(args[1]["value"])
        return canonicalize_ast({"op": "multiply", "args": [_const_node(inv), args[0]], "kwargs": {}})
    if op in ("add", "multiply"):
        flat: list[dict[str, Any]] = []
        for a in args:
            if a.get("op") == op:
                flat.extend(a.get("args") or [])
            else:
                flat.append(a)
        consts = [float(a["value"]) for a in flat if a.get("op") == "const"]
        others = [a for a in flat if a.get("op") != "const"]
        if op == "multiply":
            factor = 1.0
            for c in consts:
                factor *= c
            # merge constants inside multiply args (e.g. multiply(2, multiply(3, x)))
            if factor == 0:
                return _const_node(0)
            if not others:
                return _const_node(factor)
            if factor != 1:
                others = [_const_node(factor)] + others
            if len(others) == 1:
                return others[0]
            others.sort(key=lambda n: ex.canonical_expression(n))
            return {"op": "multiply", "args": others, "kwargs": {}}
        else:  # add
            const_sum = sum(consts)
            if not others:
                return _const_node(const_sum)
            if const_sum != 0:
                others.append(_const_node(const_sum))
            if len(others) == 1:
                return others[0]
            others.sort(key=lambda n: ex.canonical_expression(n))
            return {"op": "add", "args": others, "kwargs": {}}
    if op in ("maximum", "minimum") and args:
        args.sort(key=lambda n: ex.canonical_expression(n))
    return {"op": op, "args": args, "kwargs": kwargs}


def ast_to_string(node: dict[str, Any]) -> str:
    op = node["op"]
    if op == "const":
        v = node["value"]
        return str(v)
    if op == "field":
        return str(node["name"])
    if op == "feature_ref":
        return str(node["name"])
    args = [ast_to_string(a) for a in node.get("args") or []]
    kws = []
    for k, v in sorted((node.get("kwargs") or {}).items()):
        if v is None:
            continue
        kws.append(f"{k}={ast_to_string({'op': 'const', 'value': v}) if not isinstance(v, bool) else str(v).lower()}" if not isinstance(v, str) else f'{k}="{v}"')
    inner = ", ".join(args + kws)
    return f"{op}({inner})"


def ast_stats(node: dict[str, Any]) -> dict[str, Any]:
    nodes = 1
    depth = 1
    windows = 0
    max_window = 0
    ops: set[str] = set()

    def walk(n: dict[str, Any], d: int) -> None:
        nonlocal nodes, depth, windows, max_window
        nodes += 1 if n is not node else 0
        depth = max(depth, d)
        ops.add(str(n.get("op")))
        kw = n.get("kwargs") or {}
        if n.get("op", "").startswith("rolling_") or n.get("op") in ("lag", "delta", "pct_change", "exponential_mean"):
            w = kw.get("window") or kw.get("n")
            if w:
                windows += 1
                max_window = max(max_window, int(w))
        for a in n.get("args") or []:
            nodes += 1
            walk(a, d + 1)

    for a in node.get("args") or []:
        nodes += 1
        walk(a, 2)
    return {"nodes": nodes, "depth": depth, "windows": windows, "max_window": max_window, "operators": sorted(ops)}


def parse_safe_expression(expr: Any) -> dict[str, Any]:
    """Parse with existing safe parser; rejects arbitrary Python by construction."""
    if isinstance(expr, dict):
        ast = ex.normalize_expression(expr)
    else:
        ast = ex.parse_expression(str(expr))
    # reject anything that is not registered operator/field/const
    allowed = set(ex.FIELDS) | set(ex.FUNCTIONS) | {"field", "const", "feature_ref"}
    for op in _walk_ops(ast):
        if op not in allowed:
            raise ValueError(f"operator not allowed: {op}")
    return ast


def _walk_ops(node: dict[str, Any]) -> list[str]:
    out = [str(node.get("op"))]
    for a in node.get("args") or []:
        out.extend(_walk_ops(a))
    return out


def factor_metadata(ast: dict[str, Any], *, factor_id: str | None = None, factor_version: str = "1.0.0", mode: str = "base", economic_rationale: str = "", expected_direction: str = "two_sided", source_hypothesis: str | None = None, source_papers: list[str] | None = None, known_limitations: list[str] | None = None) -> dict[str, Any]:
    canon = canonicalize_ast(ast)
    canon_expr = ast_to_string(canon)
    ast_hash = hashlib.sha256(ex.canonical_expression(canon).encode()).hexdigest()[:16]
    deps = ex.expression_deps(ast)
    fields = sorted(deps.get("fields") or [])
    required_datasets: set[str] = set()
    for f in fields:
        fs = ex.FIELDS.get(f)
        if fs:
            required_datasets.update(fs.deps)
    required_datasets.update({"stock_bars", "adj_factors", "stock_dividends", "trade_calendar"})
    lookback = int(deps.get("max_lag") or 0)
    stats = ast_stats(ast)
    fid = factor_id or f"f6_{mode}_{ast_hash}"
    return {
        "factor_id": fid,
        "factor_version": factor_version,
        "mode": mode,
        "expression": ex.canonical_expression(ast),
        "canonical_expression": canon_expr,
        "canonical_ast": canon,
        "ast_hash": ast_hash,
        "expression_hash": ex.expression_hash(ast),
        "required_fields": fields,
        "required_datasets": sorted(required_datasets),
        "required_history": {"max_trailing_lookback": lookback, "recommended_warmup_days": int(math.ceil(1.6 * lookback) + 20) if lookback > 1 else 0},
        "dependencies": {"functions": sorted(deps.get("functions") or []), "existing_factors": sorted(deps.get("existing_factors") or []), "feature_refs": sorted(deps.get("feature_refs") or [])},
        "economic_rationale": economic_rationale,
        "expected_direction": expected_direction,
        "source_hypothesis": source_hypothesis,
        "source_papers": source_papers or [],
        "complexity": {"nodes": stats["nodes"], "depth": stats["depth"], "windows": stats["windows"], "max_window": stats["max_window"], "operators": stats["operators"]},
        "known_limitations": known_limitations or ["expression factor only; no learned parameters; universe/time dependence must be pre-registered", "2016-2025 history viewed -> exploratory"],
    }


def validate_factor_expression(expr: Any, *, budget: dict[str, Any] | None = None) -> dict[str, Any]:
    b = {**DEFAULT_BUDGET, **(budget or {})}
    try:
        ast = parse_safe_expression(expr)
        meta = factor_metadata(ast)
    except Exception as exc:  # noqa: BLE001
        return {"valid": False, "errors": [f"{type(exc).__name__}: {exc}"], "mode_used": None}
    errors: list[str] = []
    warnings: list[str] = []
    if meta["complexity"]["depth"] > int(b["max_depth"]):
        errors.append(f"depth {meta['complexity']['depth']} > max_depth {b['max_depth']}")
    if meta["complexity"]["nodes"] > int(b["max_nodes"]):
        errors.append(f"nodes {meta['complexity']['nodes']} > max_nodes {b['max_nodes']}")
    if meta["complexity"]["windows"] > int(b["max_windows"]):
        errors.append(f"windows {meta['complexity']['windows']} > max_windows {b['max_windows']}")
    if meta["dependencies"]["feature_refs"]:
        warnings.append(f"feature_refs unresolved in standalone factor: {meta['dependencies']['feature_refs']}")
    return {"valid": not errors, "errors": errors, "warnings": warnings, "metadata": meta, "budget": b}


# ----------------------------------------------------------- generation
def _nan_expr() -> dict[str, Any]:
    return ex.parse_expression("log(negate(abs(volume)))")


def _generate_variants_for_base(base_expr: str, modes: list[str], budget: dict[str, Any], rationale: str = "") -> tuple[list[tuple[str, dict[str, Any], str]], dict[str, Any]]:
    base_ast = parse_safe_expression(base_expr)
    variants: list[tuple[str, dict[str, Any], str]] = []
    skipped: list[dict[str, Any]] = []
    window_count = 0
    max_variants = int(budget["max_variants"])
    recipes: list[tuple[str, dict[str, Any]]] = []
    for mode in modes:
        if mode == "base":
            recipes.append(("base", base_ast))
        elif mode == "transform":
            recipes.append(("transform", {"op": "negate", "args": [base_ast], "kwargs": {}}))
            recipes.append(("transform", {"op": "log", "args": [{"op": "abs", "args": [base_ast], "kwargs": {}}], "kwargs": {}}))
        elif mode == "cross_section_standardize":
            recipes.append(("cross_section_standardize", {"op": "rank", "args": [base_ast], "kwargs": {}}))
            recipes.append(("cross_section_standardize", {"op": "zscore", "args": [base_ast], "kwargs": {"min_names": 50}}))
        elif mode == "time_window":
            for w in (5, 20, 60):
                if window_count >= int(budget["max_windows"]):
                    skipped.append({"mode": mode, "reason": "max_windows budget reached"})
                    break
                window_count += 1
                recipes.append(("time_window", {"op": "rolling_mean", "args": [base_ast], "kwargs": {"window": w}}))
        elif mode == "interaction":
            recipes.append(("interaction", {"op": "multiply", "args": [{"op": "rank", "args": [base_ast], "kwargs": {}}, {"op": "rank", "args": [ex.parse_expression("rolling_max(daily_return, 21)")], "kwargs": {}}], "kwargs": {}}))
        elif mode == "residual":
            recipes.append(("residual", {"op": "neutralize", "args": [base_ast, ex.parse_expression("log_market_cap"), ex.parse_expression("rolling_mean(amount, 20)"), ex.parse_expression("rolling_std(daily_return, 20)")], "kwargs": {"rank": True, "min_names": 50}}))
        elif mode == "conditional":
            recipes.append(("conditional", {"op": "conditional", "args": [{"op": "subtract", "args": [ex.parse_expression("rolling_std(daily_return, 20)"), {"op": "const", "value": 0.04}], "kwargs": {}}, base_ast, _nan_expr()], "kwargs": {}}))
        elif mode == "segmented":
            recipes.append(("segmented", {"op": "conditional", "args": [{"op": "subtract", "args": [ex.parse_expression("rank(rolling_mean(amount, 20))"), {"op": "const", "value": 0.5}], "kwargs": {}}, base_ast, _nan_expr()], "kwargs": {}}))
        elif mode == "style_neutralize":
            recipes.append(("style_neutralize", {"op": "neutralize", "args": [base_ast, ex.parse_expression("log_market_cap"), ex.parse_expression("industry")], "kwargs": {"rank": True, "min_names": 50}}))
        elif mode == "nonlinear":
            recipes.append(("nonlinear", {"op": "power", "args": [base_ast, {"op": "const", "value": 3}], "kwargs": {}}))
            recipes.append(("nonlinear", {"op": "clip", "args": [base_ast], "kwargs": {"low": -0.5, "high": 0.5}}))
        elif mode == "risk_filter":
            recipes.append(("risk_filter", {"op": "conditional", "args": [{"op": "subtract", "args": [{"op": "const", "value": 0.05}, ex.parse_expression("rolling_std(daily_return, 20)")], "kwargs": {}}, base_ast, _nan_expr()], "kwargs": {}}))
        elif mode == "combination":
            recipes.append(("combination", {"op": "add", "args": [{"op": "zscore", "args": [base_ast], "kwargs": {"min_names": 50}}, {"op": "zscore", "args": [ex.parse_expression("negate(pct_change(close, 20))")], "kwargs": {"min_names": 50}}], "kwargs": {}}))
        else:
            skipped.append({"mode": mode, "reason": "unknown mode"})
    for mode, ast in recipes:
        if len(variants) >= max_variants:
            skipped.append({"mode": mode, "reason": "max_variants budget reached"})
            break
        variants.append((mode, ast, rationale))
    return variants, {"skipped": skipped, "variants_generated": len(variants), "windows_used": window_count}


def generate_candidates(
    store: Any,
    *,
    bases: list[str] | None = None,
    modes: list[str] | None = None,
    recipes: list[dict[str, Any]] | None = None,
    budget: dict[str, Any] | None = None,
    hypothesis_id: str | None = None,
    economic_rationale: str = "",
    expected_direction: str = "two_sided",
    source_papers: list[str] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Generate bounded candidate factors.

    Two structured paths (both safe-expression only):
    * ``recipes``: explicit list of {mode, expression|base, description?};
    * ``bases`` + ``modes``: deterministic built-in templates per mode (never random/brute force).
    """
    b = {**DEFAULT_BUDGET, **(budget or {})}
    if b.get("allow_genetic") or b.get("allow_random_enumeration"):
        return {"status": "REJECTED", "reason": "genetic/random brute-force enumeration is disabled by policy; use explicit recipes or deterministic templates"}
    candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    used_modes = modes or ["base"]
    if recipes:
        for i, r in enumerate(recipes):
            if len(candidates) >= int(b["max_candidates"]):
                skipped.append({"recipe": i, "reason": "max_candidates budget reached"})
                break
            mode = str(r.get("mode") or "base")
            expr = r.get("expression") or r.get("expr")
            if expr is None and r.get("base"):
                expr = r["base"]
            if expr is None:
                skipped.append({"recipe": i, "reason": "missing expression"})
                continue
            val = validate_factor_expression(expr, budget=b)
            if not val["valid"]:
                skipped.append({"recipe": i, "mode": mode, "reason": "; ".join(val["errors"])})
                continue
            meta = val["metadata"]
            meta.update({
                "mode": mode,
                "economic_rationale": r.get("economic_rationale") or economic_rationale,
                "expected_direction": r.get("expected_direction") or expected_direction,
                "source_hypothesis": r.get("source_hypothesis") or hypothesis_id,
                "source_papers": r.get("source_papers") or source_papers or [],
                "known_limitations": r.get("known_limitations") or meta["known_limitations"],
                "recipe_index": i,
                "factor_id": r.get("factor_id") or meta["factor_id"],
            })
            candidates.append(meta)
    else:
        base_exprs = bases or ["negate(pct_change(close, 20))"]
        for base_expr in base_exprs:
            if len(candidates) >= int(b["max_candidates"]):
                skipped.append({"base": base_expr, "reason": "max_candidates budget reached"})
                break
            variants, info = _generate_variants_for_base(base_expr, used_modes, b, rationale=economic_rationale)
            skipped.extend(info["skipped"])
            for mode, ast, rat in variants:
                if len(candidates) >= int(b["max_candidates"]):
                    skipped.append({"mode": mode, "reason": "max_candidates budget reached"})
                    break
                meta = factor_metadata(
                    ast, mode=mode, economic_rationale=rat or economic_rationale,
                    expected_direction=expected_direction, source_hypothesis=hypothesis_id,
                    source_papers=source_papers,
                )
                meta["base_expression"] = base_expr
                candidates.append(meta)
    now_ts = common.now()
    stored = []
    if persist:
        with common.db(store) as con:
            for c in candidates:
                cid = "fc_" + hashlib.sha256(f"{c['ast_hash']}:{c.get('mode')}:{c.get('source_hypothesis')}".encode()).hexdigest()[:12]
                c["candidate_id"] = cid
                con.execute(
                    """INSERT OR REPLACE INTO factor_candidates (candidate_id, factor_id, factor_version, payload_json, ast_hash, canonical_expression, status, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (cid, c["factor_id"], c["factor_version"], common.to_json(c), c["ast_hash"], c["canonical_expression"], "CANDIDATE", now_ts),
                )
                stored.append(cid)
    result = {
        "schema": "quantlab.factor_factory.v1",
        "status": "OK",
        "budget": b,
        "n_candidates": len(candidates),
        "n_skipped": len(skipped),
        "skipped": skipped,
        "candidates": candidates,
        "candidate_ids": stored,
        "source_hypothesis": hypothesis_id,
        "generated_at": now_ts,
        "policy": "safe existing expression parser only; no arbitrary Python; no genetic/random enumeration; budgets enforced",
    }
    if persist:
        common.write_json(common.artifacts_dir(store) / "factor_candidates.json", result)
    return result


def list_candidates(store: Any, *, mode: str | None = None, source_hypothesis: str | None = None) -> list[dict[str, Any]]:
    with common.db(store) as con:
        rows = con.execute("SELECT payload_json FROM factor_candidates ORDER BY created_at, candidate_id").fetchall()
    out = [common.from_json(r["payload_json"]) for r in rows]
    if mode:
        out = [c for c in out if c.get("mode") == mode]
    if source_hypothesis:
        out = [c for c in out if c.get("source_hypothesis") == source_hypothesis]
    return out


def factor_lineage(store: Any, factor_id_or_expr: str) -> dict[str, Any]:
    """Lineage: expression -> canonical AST -> candidate metadata -> hypothesis/papers."""
    matches = []
    for c in list_candidates(store):
        if factor_id_or_expr in (c.get("factor_id"), c.get("ast_hash"), c.get("canonical_expression"), c.get("expression")):
            matches.append(c)
    if not matches:
        try:
            ast = parse_safe_expression(factor_id_or_expr)
            meta = factor_metadata(ast)
            matches.append(meta)
        except Exception as exc:  # noqa: BLE001
            return {"found": False, "query": factor_id_or_expr, "error": str(exc)}
    c = matches[-1]
    hyp = None
    if c.get("source_hypothesis"):
        from quantlab.phase6.hypotheses import get_hypothesis

        hyp = get_hypothesis(store, str(c["source_hypothesis"]))
    return {
        "found": True,
        "factor_id": c.get("factor_id"),
        "expression": c.get("expression"),
        "canonical_expression": c.get("canonical_expression"),
        "ast_hash": c.get("ast_hash"),
        "required_fields": c.get("required_fields"),
        "required_datasets": c.get("required_datasets"),
        "complexity": c.get("complexity"),
        "economic_rationale": c.get("economic_rationale"),
        "expected_direction": c.get("expected_direction"),
        "source_hypothesis": c.get("source_hypothesis"),
        "source_papers": c.get("source_papers"),
        "hypothesis_status": hyp.get("status") if hyp else None,
        "chain": [f"expression:{c.get('expression')}", f"canonical:{c.get('canonical_expression')}", f"ast_hash:{c.get('ast_hash')}", f"source_hypothesis:{c.get('source_hypothesis')}"],
    }


def canonicalize_expression_api(expr: Any) -> dict[str, Any]:
    ast = parse_safe_expression(expr)
    meta = factor_metadata(ast)
    return {
        "expression": meta["expression"],
        "canonical_expression": meta["canonical_expression"],
        "canonical_ast": meta["canonical_ast"],
        "ast_hash": meta["ast_hash"],
        "required_fields": meta["required_fields"],
        "required_history": meta["required_history"],
        "complexity": meta["complexity"],
    }
