"""Research Spec V2 — versioned, strict, typed YAML/JSON research description.

``apiVersion: quantlab/v2``, ``kind: Research``.  Three top-level keys:
``apiVersion``, ``kind``, ``metadata``, ``spec``.  Unknown keys at every level
are rejected (no silent ignore); every computing field has an explicit type,
valid range, default or required flag, and a consuming operator recorded in
``FIELD_CONSUMERS`` (also emitted by the compiler as a parameter binding trace).

See docs/RESEARCH_SPEC_V2.md.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import yaml

from quantlab.engine.expressions import (
    FIELDS,
    FUNCTIONS,
    ExpressionError,
    expression_deps,
    expression_hash,
    normalize_expression,
)
from quantlab.errors import QuantlabError

API_VERSION = "quantlab/v2"
KIND = "Research"
SPEC_V2_FIELDS = (
    "apiVersion", "kind", "metadata", "spec",
)
_META_KEYS = ("id", "name", "version", "description", "tags", "parent_research", "created_at")
_SPEC_KEYS = (
    "question", "hypothesis", "null_hypothesis", "economic_rationale", "research_stage",
    "data", "universe", "features", "transformations", "signals", "portfolio", "execution",
    "costs", "benchmarks", "experiments", "validation", "statistics", "attribution",
    "robustness", "quality_gates", "acceptance_criteria", "rejection_criteria", "resources",
    "reporting",
)
_REQUIRED_SPEC_KEYS = (
    "question", "hypothesis", "null_hypothesis", "economic_rationale", "research_stage",
    "data", "universe", "features", "signals", "portfolio", "execution", "costs",
    "benchmarks", "experiments", "validation", "statistics", "attribution", "robustness",
    "quality_gates", "acceptance_criteria", "rejection_criteria", "resources", "reporting",
)
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

RESEARCH_STAGES = ("EXPLORATORY", "HISTORICAL_VALIDATION", "PROSPECTIVE")
CHINA_MARKETS = ("SH", "SZ")
UNSUPPORTED_CAPABILITY = "UNSUPPORTED_CAPABILITY"

SUPPORTED_BENCHMARKS = {
    "theoretical_equal_weight", "tradable_equal_weight", "csi300", "csi500", "csi1000",
    "csi2000", "random_top_n", "deterministic_nearest_match", "randomized_matched_sampling",
    "cash",
}
BENCHMARK_PARAMETERS: dict[str, tuple[str, ...]] = {
    "theoretical_equal_weight": (),
    "tradable_equal_weight": (),
    "csi300": (), "csi500": (), "csi1000": (), "csi2000": (),
    "random_top_n": ("top_n", "seed"),
    "deterministic_nearest_match": ("match_variables", "target_feature", "max_distance", "top_n", "seed"),
    "randomized_matched_sampling": ("match_variables", "target_feature", "max_distance", "top_n", "seed", "sampling", "n_candidates", "max_draws"),
    "cash": ("annual_rate",),
}
UNIVERSE_DEFAULTS: dict[str, Any] = {
    "markets": ["SH", "SZ"],
    "exclude_st": True,
    "st_mode": "research",
    "exclude_suspended": True,
    "exclude_zero_volume": True,
    "min_listing_days": 250,
    "max_listing_days": 0,
    "min_price": 0.0,
    "min_avg_amount_20": 0.0,
    "min_market_cap": 0.0,
    "max_market_cap": 0.0,
    "boards": [],
    "float_share_delay_days": 0,
}
BENCHMARK_INDEX_SYMBOLS = {"csi300": "000300", "csi500": "000905", "csi1000": "000852", "csi2000": "932000"}
REBALANCE_FREQUENCIES = ("daily", "weekly", "biweekly", "monthly", "quarterly", "semiannual", "annual", "every_n")
DIRECTIONS = ("ascending", "descending")
PORTFOLIO_METHODS = (
    "top_n", "bottom_n", "quantile_select", "equal_weight",
)
PORTFOLIO_WEIGHTINGS = (
    "equal_weight", "inverse_volatility", "minimum_variance", "risk_parity",
    "mean_variance", "cost_aware_optimization",
)
TRANSFORM_OPS = (
    "neutralize", "residualize", "industry_neutralize", "market_cap_neutralize",
    "rank", "percentile", "zscore", "winsorize", "quantile_group", "clip", "log", "negate", "abs",
)
STATISTICS_OPS = (
    "rank_ic", "ic", "icir", "hac_t", "quantile_analysis", "annual_return", "sharpe",
    "sortino", "max_drawdown", "information_ratio", "turnover", "exposure", "attribution",
    "capacity", "rolling_metrics", "multiple_testing", "bootstrap", "permutation_test",
    "truncation_test", "bias_audit", "benchmark_audit", "quality_gate",
)
EXPERIMENT_TYPES = (
    "baseline", "grid", "one_factor_at_a_time", "paired_comparison", "ablation",
    "seed_repetition", "parameter_sensitivity", "walk_forward",
)
GATE_CHECK_IDS = (
    "look_ahead", "survivorship", "selection", "data_snooping", "overfitting",
    "train_test_leakage", "label_leakage", "pit_availability", "corporate_actions",
    "delisting", "tradability", "missing_data", "universe_construction", "benchmark_audit",
    "transaction_cost", "liquidity", "capacity", "target_vs_actual", "multiple_testing",
    "reproducibility", "data_version_consistency", "holdout_used_check", "holdout_used",
    "all",
)

# Consuming operator per config path (parameter binding trace; also docs).
FIELD_CONSUMERS: dict[str, str] = {
    "metadata.id": "registry.identity (not used for dispatch)",
    "spec.research_stage": "quality_gate, report",
    "spec.data.version": "load_market_data",
    "spec.data.start": "load_market_data, next_open_execution",
    "spec.data.end": "load_market_data, next_open_execution",
    "spec.data.warmup_days": "load_market_data",
    "spec.data.markets": "filter_market",
    "spec.data.label_horizon": "ic, rank_ic, quantile_analysis",
    "spec.data.adjustment": "load_adjusted_prices",
    "spec.data.float_shares_overlay": "load_market_cap",
    "spec.universe.markets": "filter_market",
    "spec.universe.exclude_st": "filter_st",
    "spec.universe.st_mode": "filter_st",
    "spec.universe.exclude_suspended": "filter_suspended",
    "spec.universe.exclude_zero_volume": "filter_suspended",
    "spec.universe.min_listing_days": "filter_listing_age",
    "spec.universe.max_listing_days": "filter_listing_age",
    "spec.universe.min_price": "filter_liquidity",
    "spec.universe.min_avg_amount_20": "filter_liquidity",
    "spec.universe.min_market_cap": "filter_market_cap",
    "spec.universe.max_market_cap": "filter_market_cap",
    "spec.universe.boards": "filter_market",
    "spec.features.*": "factor expression evaluator (rolling_*/cross-section/arithmetic ops)",
    "spec.transformations[*]": "cross_section operators (neutralize/rank/zscore/...)",
    "spec.transformations[*].reference_universe": "cross_section effective/base/fixed universe mask",
    "spec.transformations[*].fixed_universe": "cross_section explicit fixed reference universe filters",
    "spec.signals.*": "signal direction binding (top_n/bottom_n/quantile_select)",
    "spec.portfolio.method": "portfolio selection operator",
    "spec.portfolio.top_n": "top_n / bottom_n",
    "spec.portfolio.quantile": "quantile_select",
    "spec.portfolio.weighting": "equal_weight (others unavailable)",
    "spec.portfolio.rebalance": "rebalance",
    "spec.portfolio.max_weight": "position_limit",
    "spec.portfolio.cash_buffer": "portfolio construction",
    "spec.portfolio.max_positions": "position_limit",
    "spec.portfolio.min_positions": "portfolio construction",
    "spec.portfolio.buffer_exit_rank": "turnover_constraint",
    "spec.portfolio.min_hold_days": "turnover_constraint",
    "spec.portfolio.max_turnover_per_rebalance": "turnover_constraint",
    "spec.execution.initial_capital": "portfolio construction",
    "spec.execution.price": "next_open_execution",
    "spec.execution.lot_size": "board lot rules",
    "spec.execution.board_lot_rules": "board lot rules",
    "spec.execution.fill_model": "liquidity_constraint",
    "spec.execution.max_participation": "liquidity_constraint",
    "spec.execution.lag_days": "next_open_execution (maps to execution_schedule)",
    "spec.execution.limit_price_model": "limit constraint",
    "spec.execution.delisted_policy": "delisting_settlement",
    "spec.execution.delisted_haircut": "delisting_settlement",
    "spec.execution.stale_valuation_days": "delisting_settlement",
    "spec.execution.stale_haircut": "delisting_settlement",
    "spec.costs.commission_rate": "transaction_cost",
    "spec.costs.min_commission": "transaction_cost",
    "spec.costs.stamp_duty": "transaction_cost",
    "spec.costs.stamp_duty_rate": "transaction_cost",
    "spec.costs.transfer_fee": "transaction_cost",
    "spec.costs.transfer_fee_rate": "transaction_cost",
    "spec.costs.slippage_bps": "slippage",
    "spec.costs.cost_multiplier": "transaction_cost",
    "spec.costs.dividend_tax_rate": "transaction_cost",
    "spec.costs.risk_free_rate": "sharpe / sortino",
    "spec.benchmarks": "benchmark operators",
    "spec.experiments": "experiment expander",
    "spec.validation": "walk_forward / purge / embargo / truncation_test",
    "spec.statistics": "analytics operators",
    "spec.attribution": "attribution",
    "spec.robustness": "experiment expander (parameter_sensitivity)",
    "spec.quality_gates": "quality_gate",
    "spec.acceptance_criteria": "acceptance evaluator",
    "spec.rejection_criteria": "acceptance evaluator",
    "spec.resources.max_experiments": "experiment expander (budget)",
    "spec.resources.max_total_backtests": "experiment expander (budget)",
    "spec.resources.random_seed": "random_seed / matched random / seed_repetition",
    "spec.reporting": "report",
}


class ResearchSpecV2Error(QuantlabError):
    def __init__(self, message: str, *, code: str = "E_INVALID_SPEC", errors: list[str] | None = None, path: str | None = None):
        super().__init__(message)
        self.code = code
        self.errors = errors or [message]
        self.path = path


def _err(errors: list[str], path: str, msg: str) -> None:
    errors.append(f"{path}: {msg}")


def _as_date(v: Any, errors: list[str], path: str, *, required: bool = True) -> str | None:
    if v is None:
        if required:
            _err(errors, path, "is required")
        return None
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v.strip()).isoformat()
        except ValueError:
            _err(errors, path, f"must be ISO date YYYY-MM-DD (got {v!r})")
            return None
    _err(errors, path, f"must be a date string (got {type(v).__name__})")
    return None


def _check_keys(obj: Any, allowed: tuple[str, ...] | set[str], errors: list[str], path: str, *, required: tuple[str, ...] | None = None) -> bool:
    if not isinstance(obj, dict):
        _err(errors, path, f"must be a mapping (got {type(obj).__name__})")
        return False
    unknown = sorted(set(obj) - set(allowed))
    if unknown:
        _err(errors, path, f"unknown key(s) {unknown}; allowed: {sorted(allowed)}")
    if required:
        for k in required:
            if k not in obj or obj[k] is None:
                _err(errors, f"{path}.{k}", "is required")
    return True


def _get_num(obj: dict[str, Any], key: str, default: Any, lo: Any, hi: Any, errors: list[str], path: str, *, integer: bool = False) -> Any:
    v = obj.get(key, default)
    if v is None:
        v = default
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _err(errors, path, f"must be a {'integer' if integer else 'number'} (got {v!r})")
        return default
    if integer:
        if float(v) != int(v):
            _err(errors, path, f"must be an integer (got {v!r})")
            return default
        v = int(v)
    else:
        v = float(v)
        if v != v or v in (float("inf"), float("-inf")):
            _err(errors, path, "must be finite")
            return default
    if lo is not None and v < lo:
        _err(errors, path, f"must be >= {lo} (got {v})")
    if hi is not None and v > hi:
        _err(errors, path, f"must be <= {hi} (got {v})")
    return v


def _get_bool(obj: dict[str, Any], key: str, default: bool, errors: list[str], path: str) -> bool:
    v = obj.get(key, default)
    if v is None:
        return default
    if not isinstance(v, bool):
        _err(errors, path, f"must be a boolean (got {type(v).__name__})")
        return default
    return v


def _get_str(obj: dict[str, Any], key: str, default: str | None, errors: list[str], path: str, *, choices: tuple[str, ...] | None = None, required: bool = False, code: str = "E_INVALID_SPEC") -> str | None:
    v = obj.get(key, default)
    if v is None:
        if required:
            raise ResearchSpecV2Error(f"{path} is required", code=code, errors=[f"{path}: is required"])
        return default
    if not isinstance(v, str):
        _err(errors, path, f"must be a string (got {type(v).__name__})")
        return default
    if choices is not None and v not in choices:
        raise ResearchSpecV2Error(
            f"{path}: unsupported value {v!r}; allowed: {list(choices)}",
            code=code if code != "E_INVALID_SPEC" else "E_INVALID_SPEC",
            errors=[f"{path}: unsupported value {v!r}; allowed: {list(choices)}"],
        )
    return v


def _check_list_str(v: Any, errors: list[str], path: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or any(not isinstance(x, str) or not x.strip() for x in v):
        _err(errors, path, "must be a list of non-empty strings")
        return []
    return list(v)


# --------------------------------------------------------------- normalization
def _norm_data(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.data"
    if not _check_keys(raw, ("dataset", "version", "start", "end", "warmup_days", "markets", "label_horizon", "adjustment", "float_shares_overlay"), errors, path, required=("version", "start", "end")):
        return {}
    dataset = _get_str(raw, "dataset", "stock_bars", errors, f"{path}.dataset")
    if dataset != "stock_bars":
        raise ResearchSpecV2Error(f"{path}.dataset: unsupported dataset {dataset!r}", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.dataset: unsupported dataset {dataset!r}"])
    adjustment = _get_str(raw, "adjustment", "total_return", errors, f"{path}.adjustment")
    if adjustment != "total_return":
        raise ResearchSpecV2Error(f"{path}.adjustment: unsupported adjustment {adjustment!r} (only total_return)", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.adjustment: unsupported adjustment {adjustment!r}"])
    markets = raw.get("markets", ["SH", "SZ"])
    if not isinstance(markets, list) or not markets or any(not isinstance(m, str) for m in markets):
        _err(errors, f"{path}.markets", "must be a non-empty list of market codes")
        markets = ["SH", "SZ"]
    markets = sorted({m.upper() for m in markets})
    bad_markets = [m for m in markets if m not in CHINA_MARKETS]
    if bad_markets:
        raise ResearchSpecV2Error(f"{path}.markets: unsupported market(s) {bad_markets}; supported: {list(CHINA_MARKETS)}", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.markets: unsupported market(s) {bad_markets}"])
    start = _as_date(raw.get("start"), errors, f"{path}.start")
    end = _as_date(raw.get("end"), errors, f"{path}.end")
    out = {
        "dataset": dataset,
        "version": _get_str(raw, "version", None, errors, f"{path}.version", required=True),
        "start": start,
        "end": end,
        "warmup_days": _get_num(raw, "warmup_days", 400, 0, 2000, errors, f"{path}.warmup_days", integer=True),
        "markets": markets,
        "label_horizon": _get_num(raw, "label_horizon", 5, 1, 60, errors, f"{path}.label_horizon", integer=True),
        "adjustment": adjustment,
        "float_shares_overlay": _get_bool(raw, "float_shares_overlay", True, errors, f"{path}.float_shares_overlay"),
    }
    if out["start"] and out["end"] and out["start"] >= out["end"]:
        _err(errors, path, f"start ({out['start']}) must be < end ({out['end']})")
    return out


def _norm_universe(raw: Any, data: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    path = "spec.universe"
    allowed = ("markets", "exclude_st", "st_mode", "exclude_suspended", "exclude_zero_volume", "min_listing_days", "max_listing_days", "min_price", "min_avg_amount_20", "min_market_cap", "max_market_cap", "boards", "float_share_delay_days")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    markets = raw.get("markets", data.get("markets", UNIVERSE_DEFAULTS["markets"]))
    if not isinstance(markets, list) or not markets or any(m not in CHINA_MARKETS for m in markets):
        bad = [m for m in markets if m not in CHINA_MARKETS] if isinstance(markets, list) else markets
        raise ResearchSpecV2Error(f"{path}.markets: unsupported market(s) {bad}; supported: {list(CHINA_MARKETS)}", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.markets: unsupported market(s) {bad}"])
    boards = raw.get("boards", [])
    if not isinstance(boards, list) or any(not isinstance(x, str) for x in boards):
        _err(errors, f"{path}.boards", "must be a list of board names")
        boards = []
    bad_boards = sorted(set(boards) - {"main", "chinext", "star", "bse"})
    if bad_boards:
        raise ResearchSpecV2Error(f"{path}.boards: unsupported board(s) {bad_boards}", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.boards: unsupported board(s) {bad_boards}"])
    ud = UNIVERSE_DEFAULTS
    out = {
        "markets": sorted({m.upper() for m in markets}),
        "exclude_st": _get_bool(raw, "exclude_st", ud["exclude_st"], errors, f"{path}.exclude_st"),
        "st_mode": _get_str(raw, "st_mode", ud["st_mode"], errors, f"{path}.st_mode", choices=("research", "strict")),
        "exclude_suspended": _get_bool(raw, "exclude_suspended", ud["exclude_suspended"], errors, f"{path}.exclude_suspended"),
        "exclude_zero_volume": _get_bool(raw, "exclude_zero_volume", ud["exclude_zero_volume"], errors, f"{path}.exclude_zero_volume"),
        "min_listing_days": _get_num(raw, "min_listing_days", ud["min_listing_days"], 0, 5000, errors, f"{path}.min_listing_days", integer=True),
        "max_listing_days": _get_num(raw, "max_listing_days", ud["max_listing_days"], 0, 20000, errors, f"{path}.max_listing_days", integer=True),
        "min_price": _get_num(raw, "min_price", ud["min_price"], 0.0, 1e6, errors, f"{path}.min_price"),
        "min_avg_amount_20": _get_num(raw, "min_avg_amount_20", ud["min_avg_amount_20"], 0.0, 1e12, errors, f"{path}.min_avg_amount_20"),
        "min_market_cap": _get_num(raw, "min_market_cap", ud["min_market_cap"], 0.0, 1e15, errors, f"{path}.min_market_cap"),
        "max_market_cap": _get_num(raw, "max_market_cap", ud["max_market_cap"], 0.0, 1e15, errors, f"{path}.max_market_cap"),
        "boards": sorted({str(b).lower() for b in boards}),
        "float_share_delay_days": _get_num(raw, "float_share_delay_days", ud["float_share_delay_days"], 0, 60, errors, f"{path}.float_share_delay_days", integer=True),
    }
    if out["max_listing_days"] and out["max_listing_days"] <= out["min_listing_days"]:
        _err(errors, f"{path}.max_listing_days", "must be > min_listing_days when set")
    if out["max_market_cap"] and out["max_market_cap"] <= out["min_market_cap"]:
        _err(errors, f"{path}.max_market_cap", "must be > min_market_cap when set")
    return out


def _norm_features(raw: Any, errors: list[str]) -> dict[str, dict[str, Any]]:
    """Normalize feature definitions.

    Features may be:

    * safe expressions (optionally referencing other declared features), or
    * ``{"external_factor": {...}, "description": ...}`` referencing frozen
      factor values produced by a reviewed custom factor run (generic external
      frozen factor values: hash/data_version/PIT/validation lineage verified at
      compile/load time by :mod:`quantlab.engine.external_factors`).

    Expression features may reference other expression features (expanded
    inline) or external frozen features (kept as ``feature_ref`` nodes resolved
    from the pre-computed external array at evaluation time). Undefined
    references and cycles fail explicitly; dependency order and resolved
    provenance are recorded for evaluation reuse and truncation checks.
    """
    from quantlab.engine import external_factors as extf
    from quantlab.engine.expressions import (
        collect_feature_refs,
        feature_dependency_order,
    )

    path = "spec.features"
    if not isinstance(raw, dict) or not raw:
        _err(errors, path, "must be a non-empty mapping of feature name -> expression or {external_factor: ...}")
        return {}
    names: list[str] = []
    for name in raw:
        if not isinstance(name, str) or not SLUG_RE.match(name):
            _err(errors, f"{path}.{name}", "feature name must be a slug [A-Za-z0-9_.-]")
            continue
        if name in FIELDS or name in FUNCTIONS:
            _err(errors, f"{path}.{name}", "feature name collides with a built-in field/function")
            continue
        names.append(name)
    name_set = set(names)
    external_raw: dict[str, tuple[dict[str, Any], str | None]] = {}
    parsed: dict[str, tuple[dict[str, Any], dict[str, Any], str | None]] = {}
    for name in names:
        val = raw[name]
        if isinstance(val, dict) and "external_factor" in val:
            extra = set(val) - {"external_factor", "description", "notes"}
            if extra:
                _err(errors, f"{path}.{name}", f"unknown external feature option(s) {sorted(extra)}; allowed: external_factor, description, notes")
            ext_norm, ext_errs = extf.normalize_external_ref(val.get("external_factor"))
            for e in ext_errs:
                _err(errors, f"{path}.{name}.external_factor", e)
            if ext_errs:
                continue
            external_raw[name] = (ext_norm, val.get("description"))
            continue
        meta_desc = None
        if isinstance(val, dict) and "expr" in val:
            extra = set(val) - {"expr", "description", "notes"}
            if extra:
                _err(errors, f"{path}.{name}", f"unknown feature option(s) {sorted(extra)}")
            meta_desc = val.get("description")
            expr_src = val.get("expr")
        else:
            expr_src = val
        try:
            ast = normalize_expression(expr_src, feature_names=name_set)
        except ExpressionError as exc:
            code = getattr(exc, "code", "E_INVALID_EXPRESSION")
            if code in ("UNSUPPORTED_CAPABILITY", "E_UNSUPPORTED_CAPABILITY"):
                code = UNSUPPORTED_CAPABILITY
            _err(errors, f"{path}.{name}", str(exc))
            if code == UNSUPPORTED_CAPABILITY:
                raise ResearchSpecV2Error(str(exc), code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.{name}: {exc}"]) from exc
            continue
        parsed[name] = (ast, {"description": meta_desc}, expr_src)
    # cycle / dependency validation on the parsed DAG (external features are leaf nodes)
    asts: dict[str, dict[str, Any]] = {n: v[0] for n, v in parsed.items()}
    for n in external_raw:
        asts[n] = extf.external_sentinel_ast(n)
    try:
        order = feature_dependency_order(asts)
    except ExpressionError as exc:
        raise ResearchSpecV2Error(str(exc), code=getattr(exc, "code", "E_INVALID_SPEC"), errors=[str(exc)]) from exc
    external_names = set(external_raw)

    def _expand_preserving_external(ast: dict[str, Any], _stack: tuple[str, ...] = ()) -> dict[str, Any]:
        if ast.get("op") == "feature_ref":
            nm = str(ast["name"])
            if nm in external_names:
                # external frozen feature is resolved at evaluation time from feature_arrays
                return {"op": "feature_ref", "name": nm}
            if nm in FIELDS:
                raise ExpressionError(f"feature reference {nm!r} collides with a built-in field", code="E_INVALID_SPEC")
            if nm not in asts:
                raise ExpressionError(f"undefined feature reference {nm!r}", code="E_UNDEFINED_FEATURE")
            if nm in _stack:
                chain = " -> ".join([*_stack, nm])
                raise ExpressionError(f"cyclic feature reference detected: {chain}", code="E_CYCLE")
            return _expand_preserving_external(asts[nm], (*_stack, nm))
        out = dict(ast)
        if "args" in ast:
            out["args"] = [_expand_preserving_external(a, _stack) for a in ast.get("args", [])]
        return out

    out: dict[str, dict[str, Any]] = {}
    for name in order:
        if name in external_raw:
            ext_norm, meta_desc = external_raw[name]
            sentinel = extf.external_sentinel_ast(name)
            display = extf.external_feature_display(ext_norm)
            out[name] = {
                "name": name,
                "source": extf.EXTERNAL_FEATURE_SOURCE,
                "external_factor": ext_norm,
                "ast": sentinel,
                "expanded_ast": sentinel,
                "expression": display,
                "expanded_expression": display,
                "description": meta_desc,
                "deps": {
                    "fields": [], "functions": [], "existing_factors": [], "feature_refs": [],
                    "external_features": [], "max_daily_lookback": 0, "cross_section": False,
                },
                "referenced_features": [],
                "transitive_features": [],
                "external_features": [],
                "expression_hash": extf.external_ref_hash(ext_norm),
                "provenance": {
                    "fields": [],
                    "existing_factors": [],
                    "features": [],
                    "external_factor": {
                        k: ext_norm.get(k) for k in (
                            "research_id", "factor_id", "factor_version", "factor_run_id",
                            "definition_type", "source_type", "code_hash", "metadata_hash",
                            "content_hash", "data_version", "as_of", "values_sha256",
                            "validation_status", "approved", "approval_id",
                        )
                    },
                    "max_daily_lookback": 0,
                    "cross_section": False,
                    "available_at": "close of day t (frozen factor values; PIT/no-lookahead validated)",
                    "uses_future_data": False,
                },
                "time_dependency": {
                    "available_at": "close of day t",
                    "max_daily_lookback": 0,
                    "references_same_day_features_only": True,
                    "uses_future_data": False,
                },
            }
            continue
        if name not in parsed:
            continue
        ast = parsed[name][0]
        meta_desc = parsed[name][1].get("description")
        try:
            expanded = _expand_preserving_external(ast)
        except ExpressionError as exc:
            raise ResearchSpecV2Error(str(exc), code=getattr(exc, "code", "E_INVALID_SPEC"), errors=[str(exc)]) from exc
        deps = expression_deps(expanded)
        ext_refs = sorted(set(deps.get("feature_refs") or []) & external_names)
        if len(deps["fields"]) == 0 and not deps.get("existing_factors") and not deps.get("feature_refs"):
            raise ResearchSpecV2Error(
                f"{path}.{name}: expression has no market fields (constant feature not allowed)",
                code="E_INVALID_SPEC", errors=[f"{path}.{name}: expression has no market fields"],
            )
        direct = collect_feature_refs(ast)
        transitive: set[str] = set()
        stack = list(direct)
        while stack:
            r = stack.pop()
            if r in transitive:
                continue
            transitive.add(r)
            if r not in external_names:
                stack.extend(collect_feature_refs(asts.get(r, {})))
        out[name] = {
            "name": name,
            "ast": ast,
            "expanded_ast": expanded,
            "expression": _expr_to_string(ast),
            "expanded_expression": _expr_to_string(expanded),
            "description": meta_desc,
            "deps": deps,
            "referenced_features": direct,
            "transitive_features": sorted(transitive),
            "external_features": sorted((set(transitive) & external_names) | set(ext_refs)),
            "expression_hash": expression_hash(expanded),
            "provenance": {
                "fields": list(deps["fields"]),
                "existing_factors": list(deps.get("existing_factors") or []),
                "features": sorted(transitive),
                "external_features": sorted((set(transitive) & external_names) | set(ext_refs)),
                "max_daily_lookback": int(deps.get("max_daily_lookback") or 0),
                "cross_section": bool(deps.get("cross_section")),
                "available_at": "close of day t (same-t feature references; trailing-only windows)",
                "uses_future_data": False,
            },
            "time_dependency": {
                "available_at": "close of day t",
                "max_daily_lookback": int(deps.get("max_daily_lookback") or 0),
                "references_same_day_features_only": True,
                "uses_future_data": False,
            },
        }
    if not out and not errors:
        _err(errors, path, "must define at least one feature")
    # preserve declared order for readability while dependencies drive evaluation
    return {k: out[k] for k in names if k in out}


def _expr_to_string(node: dict[str, Any]) -> str:
    op = node["op"]
    if op == "const":
        return str(node["value"])
    if op == "field":
        return str(node["name"])
    if op == "feature_ref":
        return str(node["name"])
    args = [_expr_to_string(a) for a in node.get("args", [])]
    kw = node.get("kwargs") or {}
    parts = list(args) + [f"{k}={json.dumps(v)}" for k, v in sorted(kw.items())]
    return f"{op}({', '.join(parts)})"


_CONTROL_EXISTING_FACTOR_RE = re.compile(r"""^existing_factor\(\s*factor\s*=\s*["']([^"']+)["']\s*\)$""")


def _normalize_control_token(c: str) -> str:
    """Accept registered-factor-id syntax and the expression-layer existing_factor(...) form."""
    m = _CONTROL_EXISTING_FACTOR_RE.match(str(c).strip())
    if m:
        return m.group(1).strip()
    return c


def _control_allowed(c: str, features: dict[str, Any]) -> bool:
    if c in features:
        return True
    from quantlab.engine.expressions import FIELDS

    if c in FIELDS:
        return True
    try:
        from quantlab.factors.registry import normalize_factor

        normalize_factor(c)
        return True
    except Exception:  # noqa: BLE001
        return False


def _norm_transformations(raw: Any, features: dict[str, dict[str, Any]], errors: list[str]) -> list[dict[str, Any]]:
    path = "spec.transformations"
    if raw is None:
        return []
    if not isinstance(raw, list):
        _err(errors, path, "must be a list of transformation mappings")
        return []
    out: list[dict[str, Any]] = []
    seen_outputs = set(features)
    for i, item in enumerate(raw):
        p = f"{path}[{i}]"
        if not isinstance(item, dict):
            _err(errors, p, "must be a mapping")
            continue
        op = item.get("op")
        if not isinstance(op, str):
            _err(errors, f"{p}.op", "is required and must be a string")
            continue
        if op not in TRANSFORM_OPS:
            raise ResearchSpecV2Error(f"{p}.op: unsupported transformation operator {op!r}", code=UNSUPPORTED_CAPABILITY, errors=[f"{p}.op: unsupported transformation operator {op!r}"])
        input_name = item.get("input")
        if not isinstance(input_name, str) or input_name not in seen_outputs:
            _err(errors, f"{p}.input", f"must reference a defined feature/transformation output (got {input_name!r})")
            continue
        allowed = {"op", "input", "output", "description", "reference_universe", "fixed_universe"}
        if op in ("neutralize", "residualize"):
            allowed |= {"controls", "include_industry", "rank", "min_names", "scale"}
        elif op == "industry_neutralize":
            allowed |= {"rank", "min_names", "scale"}
        elif op == "market_cap_neutralize":
            allowed |= {"rank", "min_names", "scale", "field"}
        elif op == "winsorize":
            allowed |= {"lower", "upper"}
        elif op == "quantile_group":
            allowed |= {"groups"}
        elif op == "zscore":
            allowed |= {"min_names"}
        elif op == "clip":
            allowed |= {"low", "high"}
        if _check_keys(item, tuple(allowed), errors, p) is False:
            continue
        controls: list[str] = []
        include_industry = False
        if op in ("neutralize", "residualize"):
            raw_controls = item.get("controls", [])
            if not isinstance(raw_controls, list) or any(not isinstance(c, str) for c in raw_controls):
                _err(errors, f"{p}.controls", "must be a list of feature names or field names (e.g. industry)")
                raw_controls = []
            for raw_c in raw_controls:
                c = _normalize_control_token(raw_c)
                if c == "industry":
                    include_industry = True
                elif _control_allowed(c, features):
                    controls.append(c)
                else:
                    _err(
                        errors, f"{p}.controls",
                        f"unknown control {raw_c!r}; use a field name (e.g. log_market_cap, industry), "
                        "a defined feature name, or a registered factor id (e.g. amount_mean_20); "
                        "the existing_factor(factor=\"...\") wrapper is accepted only for registered factors",
                    )
            if item.get("include_industry") is not None:
                if not isinstance(item.get("include_industry"), bool):
                    _err(errors, f"{p}.include_industry", "must be a boolean")
                else:
                    include_industry = include_industry or bool(item["include_industry"])
        elif op == "industry_neutralize":
            include_industry = True
        elif op == "market_cap_neutralize":
            field_name = item.get("field", "log_market_cap")
            if not isinstance(field_name, str):
                _err(errors, f"{p}.field", "must be a string field name")
                field_name = "log_market_cap"
            controls = [field_name]
        output = item.get("output")
        if output is None:
            output = f"{input_name}__{op}" if not controls and not include_industry else f"{input_name}__{op}_{'_'.join(controls + (['industry'] if include_industry else []))}"
        if not isinstance(output, str) or not SLUG_RE.match(output):
            _err(errors, f"{p}.output", "must be a slug string")
            continue
        if output in seen_outputs:
            _err(errors, f"{p}.output", f"duplicate output name {output!r}")
            continue
        ref_universe = item.get("reference_universe", "effective")
        if ref_universe not in ("effective", "base", "fixed"):
            _err(errors, f"{p}.reference_universe", "must be one of ['effective', 'base', 'fixed']")
            ref_universe = "effective"
        fixed_universe = item.get("fixed_universe")
        if fixed_universe is not None:
            if not isinstance(fixed_universe, dict):
                _err(errors, f"{p}.fixed_universe", "must be a mapping of universe filter overrides")
                fixed_universe = None
            else:
                allowed_u = {
                    "markets", "exclude_st", "st_mode", "exclude_suspended", "exclude_zero_volume",
                    "min_listing_days", "max_listing_days", "min_price", "min_avg_amount_20",
                    "min_market_cap", "max_market_cap", "boards", "float_share_delay_days",
                }
                bad_u = sorted(set(fixed_universe) - allowed_u)
                if bad_u:
                    _err(errors, f"{p}.fixed_universe", f"unknown universe key(s) {bad_u}")
        if ref_universe == "fixed" and not isinstance(fixed_universe, dict):
            _err(errors, f"{p}.fixed_universe", "required when reference_universe='fixed'")
        norm: dict[str, Any] = {
            "op": op,
            "input": input_name,
            "output": output,
            "controls": controls,
            "include_industry": include_industry,
            "description": item.get("description"),
            "reference_universe": ref_universe,
            "fixed_universe": fixed_universe if isinstance(fixed_universe, dict) else None,
        }
        if op in ("neutralize", "residualize", "industry_neutralize", "market_cap_neutralize"):
            norm["rank"] = _get_bool(item, "rank", True, errors, f"{p}.rank")
            norm["min_names"] = _get_num(item, "min_names", 50, 2, 100000, errors, f"{p}.min_names", integer=True)
            norm["scale"] = _get_num(item, "scale", 100.0, 0.0, 1e9, errors, f"{p}.scale")
        elif op == "winsorize":
            lower = _get_num(item, "lower", 0.01, 0.0, 0.5, errors, f"{p}.lower")
            upper = _get_num(item, "upper", 0.99, 0.5, 1.0, errors, f"{p}.upper")
            if lower >= upper:
                _err(errors, p, "lower must be < upper")
            norm["lower"], norm["upper"] = lower, upper
        elif op == "quantile_group":
            norm["groups"] = _get_num(item, "groups", 10, 2, 100, errors, f"{p}.groups", integer=True)
        elif op == "zscore":
            norm["min_names"] = _get_num(item, "min_names", 2, 2, 100000, errors, f"{p}.min_names", integer=True)
        elif op == "clip":
            lo = item.get("low")
            hi = item.get("high")
            if lo is None and hi is None:
                _err(errors, p, "clip requires low and/or high")
            if lo is not None and (isinstance(lo, bool) or not isinstance(lo, (int, float))):
                _err(errors, f"{p}.low", "must be numeric")
                lo = None
            if hi is not None and (isinstance(hi, bool) or not isinstance(hi, (int, float))):
                _err(errors, f"{p}.high", "must be numeric")
                hi = None
            if lo is not None and hi is not None and float(lo) >= float(hi):
                _err(errors, p, "low must be < high")
            norm["low"], norm["high"] = (float(lo) if lo is not None else None), (float(hi) if hi is not None else None)
        seen_outputs.add(output)
        out.append(norm)
    return out


def _norm_signals(raw: Any, features: dict[str, dict[str, Any]] | list[str], errors: list[str]) -> dict[str, dict[str, Any]]:
    path = "spec.signals"
    available = set(features) if isinstance(features, (set, list)) else set(features.keys())
    if not isinstance(raw, dict) or not raw:
        _err(errors, path, "must be a non-empty mapping of signal name -> {feature, direction}")
        return {}
    out: dict[str, dict[str, Any]] = {}
    for name, val in raw.items():
        p = f"{path}.{name}"
        if not isinstance(name, str) or not SLUG_RE.match(name):
            _err(errors, p, "signal name must be a slug")
            continue
        if isinstance(val, str):
            item = {"feature": val}
        elif isinstance(val, dict):
            item = val
        else:
            _err(errors, p, "must be a mapping {feature, direction} or feature name")
            continue
        _check_keys(item, ("feature", "direction", "description"), errors, p)
        feat = item.get("feature")
        if not isinstance(feat, str) or feat not in available:
            _err(errors, f"{p}.feature", f"must reference a defined feature/transformation output (got {feat!r})")
            continue
        direction = item.get("direction", "ascending")
        if direction not in DIRECTIONS:
            _err(errors, f"{p}.direction", f"must be one of {list(DIRECTIONS)} (got {direction!r})")
            continue
        if not isinstance(item.get("description", ""), (str, type(None))):
            _err(errors, f"{p}.description", "must be a string")
        out[name] = {"name": name, "feature": feat, "direction": direction, "description": item.get("description")}
    if out and "primary" not in out:
        # first defined signal is primary if not explicitly named; keep explicit metadata
        first = next(iter(out))
        out["primary"] = dict(out[first])
        out["primary"]["alias_of"] = first
    return out


def _norm_portfolio(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.portfolio"
    allowed = ("method", "top_n", "quantile", "weighting", "rebalance", "max_weight", "cash_buffer", "max_positions", "min_positions", "buffer_exit_rank", "min_hold_days", "max_turnover_per_rebalance", "rebalance_every_n")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    method = _get_str(raw, "method", "top_n", errors, f"{path}.method")
    if method not in PORTFOLIO_METHODS:
        raise ResearchSpecV2Error(f"{path}.method: unsupported portfolio method {method!r}", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.method: unsupported portfolio method {method!r}"])
    weighting = _get_str(raw, "weighting", "equal_weight", errors, f"{path}.weighting")
    if weighting not in PORTFOLIO_WEIGHTINGS:
        _err(errors, f"{path}.weighting", f"must be one of {list(PORTFOLIO_WEIGHTINGS)}")
    rebalance = _get_str(raw, "rebalance", "weekly", errors, f"{path}.rebalance")
    if rebalance not in REBALANCE_FREQUENCIES:
        _err(errors, f"{path}.rebalance", f"must be one of {list(REBALANCE_FREQUENCIES)}")
    out = {
        "method": method,
        "top_n": _get_num(raw, "top_n", 30, 1, 5000, errors, f"{path}.top_n", integer=True),
        "quantile": _get_num(raw, "quantile", 0.1, 0.001, 1.0, errors, f"{path}.quantile"),
        "weighting": weighting,
        "rebalance": rebalance,
        "rebalance_every_n": _get_num(raw, "rebalance_every_n", 5, 1, 200, errors, f"{path}.rebalance_every_n", integer=True),
        "max_weight": _get_num(raw, "max_weight", 0.10, 0.0001, 1.0, errors, f"{path}.max_weight"),
        "cash_buffer": _get_num(raw, "cash_buffer", 0.01, 0.0, 0.99, errors, f"{path}.cash_buffer"),
        "max_positions": _get_num(raw, "max_positions", 0, 0, 5000, errors, f"{path}.max_positions", integer=True),
        "min_positions": _get_num(raw, "min_positions", 0, 0, 5000, errors, f"{path}.min_positions", integer=True),
        "buffer_exit_rank": _get_num(raw, "buffer_exit_rank", 0, 0, 5000, errors, f"{path}.buffer_exit_rank", integer=True),
        "min_hold_days": _get_num(raw, "min_hold_days", 0, 0, 5000, errors, f"{path}.min_hold_days", integer=True),
        "max_turnover_per_rebalance": _get_num(raw, "max_turnover_per_rebalance", 0.0, 0.0, 1.0, errors, f"{path}.max_turnover_per_rebalance"),
    }
    if out["max_weight"] * out["top_n"] < 1.0 - 1e-9 and method in ("top_n", "bottom_n", "quantile_select") and out["top_n"] > 0:
        # position limit can bind (allowed; cap ensures weights <= max_weight -> cash remainder) - only warn-style validation not error
        pass
    if method in ("top_n", "bottom_n") and out["top_n"] < 1:
        _err(errors, f"{path}.top_n", "must be >= 1 for top_n/bottom_n")
    if out["max_positions"] and out["min_positions"] > out["max_positions"]:
        _err(errors, f"{path}.min_positions", "must be <= max_positions")
    return out


def _norm_execution(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.execution"
    allowed = (
        "initial_capital", "price", "lot_size", "board_lot_rules", "fill_model",
        "max_participation", "lag_days", "limit_price_model", "delisted_policy",
        "delisted_haircut", "stale_valuation_days", "stale_haircut", "impact_model", "impact_y",
        "conservative_open",
    )
    if not _check_keys(raw, allowed, errors, path):
        return {}
    price = _get_str(raw, "price", "next_open", errors, f"{path}.price")
    if price != "next_open":
        raise ResearchSpecV2Error(f"{path}.price: unsupported execution price {price!r} (only next_open)", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.price: unsupported execution price {price!r}"])
    fill_model = _get_str(raw, "fill_model", "open_full", errors, f"{path}.fill_model")
    if fill_model not in ("open_full", "prev_volume_cap", "adv20_amount_cap"):
        _err(errors, f"{path}.fill_model", "must be open_full|prev_volume_cap|adv20_amount_cap")
        fill_model = "open_full"
    lag_days = _get_num(raw, "lag_days", 1, 1, 3, errors, f"{path}.lag_days", integer=True)
    limit_model = _get_str(raw, "limit_price_model", "theoretical", errors, f"{path}.limit_price_model")
    if limit_model not in ("theoretical", "recorded", "off"):
        _err(errors, f"{path}.limit_price_model", "must be theoretical|recorded|off")
        limit_model = "theoretical"
    delist_policy = _get_str(raw, "delisted_policy", "settle_last_close", errors, f"{path}.delisted_policy")
    if delist_policy not in ("settle_last_close", "haircut", "frozen_last_close", "zero_write_off"):
        _err(errors, f"{path}.delisted_policy", "must be settle_last_close|haircut|frozen_last_close|zero_write_off")
        delist_policy = "settle_last_close"
    impact_model = _get_str(raw, "impact_model", "none", errors, f"{path}.impact_model")
    if impact_model not in ("none", "sqrt"):
        _err(errors, f"{path}.impact_model", "must be none|sqrt")
        impact_model = "none"
    return {
        "initial_capital": _get_num(raw, "initial_capital", 1_000_000.0, 1000.0, 1e12, errors, f"{path}.initial_capital"),
        "price": price,
        "lot_size": _get_num(raw, "lot_size", 100, 1, 100000, errors, f"{path}.lot_size", integer=True),
        "board_lot_rules": _get_bool(raw, "board_lot_rules", True, errors, f"{path}.board_lot_rules"),
        "fill_model": fill_model,
        "max_participation": _get_num(raw, "max_participation", 0.10, 0.0001, 1.0, errors, f"{path}.max_participation"),
        "lag_days": lag_days,
        "limit_price_model": limit_model,
        "delisted_policy": delist_policy,
        "delisted_haircut": _get_num(raw, "delisted_haircut", 0.0, 0.0, 1.0, errors, f"{path}.delisted_haircut"),
        "stale_valuation_days": _get_num(raw, "stale_valuation_days", 0, 0, 10000, errors, f"{path}.stale_valuation_days", integer=True),
        "stale_haircut": _get_num(raw, "stale_haircut", 0.0, 0.0, 1.0, errors, f"{path}.stale_haircut"),
        "impact_model": impact_model,
        "impact_y": _get_num(raw, "impact_y", 0.0, 0.0, 1.0, errors, f"{path}.impact_y"),
        "conservative_open": _get_bool(raw, "conservative_open", False, errors, f"{path}.conservative_open"),
    }


def _norm_costs(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.costs"
    allowed = ("commission_rate", "min_commission", "stamp_duty", "stamp_duty_rate", "transfer_fee", "transfer_fee_rate", "slippage_bps", "cost_multiplier", "dividend_tax_rate", "risk_free_rate")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    stamp = _get_str(raw, "stamp_duty", "historical", errors, f"{path}.stamp_duty")
    if stamp not in ("historical", "fixed", "off"):
        _err(errors, f"{path}.stamp_duty", "must be historical|fixed|off")
        stamp = "historical"
    transfer = _get_str(raw, "transfer_fee", "historical", errors, f"{path}.transfer_fee")
    if transfer not in ("historical", "fixed", "off"):
        _err(errors, f"{path}.transfer_fee", "must be historical|fixed|off")
        transfer = "historical"
    return {
        "commission_rate": _get_num(raw, "commission_rate", 0.0003, 0.0, 0.05, errors, f"{path}.commission_rate"),
        "min_commission": _get_num(raw, "min_commission", 5.0, 0.0, 1000.0, errors, f"{path}.min_commission"),
        "stamp_duty": stamp,
        "stamp_duty_rate": _get_num(raw, "stamp_duty_rate", 0.0005, 0.0, 0.05, errors, f"{path}.stamp_duty_rate"),
        "transfer_fee": transfer,
        "transfer_fee_rate": _get_num(raw, "transfer_fee_rate", 0.0, 0.0, 0.05, errors, f"{path}.transfer_fee_rate"),
        "slippage_bps": _get_num(raw, "slippage_bps", 5.0, 0.0, 500.0, errors, f"{path}.slippage_bps"),
        "cost_multiplier": _get_num(raw, "cost_multiplier", 1.0, 0.0, 10.0, errors, f"{path}.cost_multiplier"),
        "dividend_tax_rate": _get_num(raw, "dividend_tax_rate", 0.0, 0.0, 1.0, errors, f"{path}.dividend_tax_rate"),
        "risk_free_rate": _get_num(raw, "risk_free_rate", 0.0, 0.0, 1.0, errors, f"{path}.risk_free_rate"),
    }


def _norm_benchmarks(raw: Any, errors: list[str]) -> list[dict[str, Any]]:
    path = "spec.benchmarks"
    if not isinstance(raw, list) or not raw:
        _err(errors, path, "must be a non-empty list of benchmark names/mappings")
        return []
    out: list[dict[str, Any]] = []
    for i, item in enumerate(raw):
        p = f"{path}[{i}]"
        if isinstance(item, str):
            name, params = item, {}
        elif isinstance(item, dict):
            params = dict(item)
            name = params.pop("name", None)
            if not isinstance(name, str):
                _err(errors, p, "benchmark mapping requires 'name'")
                continue
        else:
            _err(errors, p, "must be a string or mapping")
            continue
        if name not in SUPPORTED_BENCHMARKS:
            raise ResearchSpecV2Error(f"{p}: unsupported benchmark {name!r}; supported: {sorted(SUPPORTED_BENCHMARKS)}", code=UNSUPPORTED_CAPABILITY, errors=[f"{p}: unsupported benchmark {name!r}"])
        allowed = BENCHMARK_PARAMETERS[name]
        _check_keys(params, allowed, errors, p)
        norm_params: dict[str, Any] = {}
        if name in ("random_top_n", "deterministic_nearest_match", "randomized_matched_sampling"):
            norm_params["top_n"] = _get_num(params, "top_n", 30, 1, 5000, errors, f"{p}.top_n", integer=True)
            norm_params["seed"] = _get_num(params, "seed", 0, 0, 2**31 - 1, errors, f"{p}.seed", integer=True)
        if name in ("deterministic_nearest_match", "randomized_matched_sampling"):
            mv = params.get("match_variables", ["market_cap", "industry"])
            if not isinstance(mv, list) or any(not isinstance(x, str) for x in mv):
                _err(errors, f"{p}.match_variables", "must be a list of field/feature names")
                mv = []
            norm_params["match_variables"] = list(mv)
            tf = params.get("target_feature")
            if tf is not None and not isinstance(tf, str):
                _err(errors, f"{p}.target_feature", "must be a feature name or null")
                tf = None
            norm_params["target_feature"] = tf
            norm_params["max_distance"] = _get_num(params, "max_distance", 0.25, 0.0, 2.0, errors, f"{p}.max_distance")
        if name == "randomized_matched_sampling":
            sampling = params.get("sampling", "random_eligible")
            if sampling not in ("random_eligible", "weighted_nearest"):
                _err(errors, f"{p}.sampling", "must be random_eligible|weighted_nearest")
                sampling = "random_eligible"
            norm_params["sampling"] = sampling
            norm_params["n_candidates"] = _get_num(params, "n_candidates", 0, 0, 100, errors, f"{p}.n_candidates", integer=True)
            norm_params["max_draws"] = _get_num(params, "max_draws", 50, 1, 10000, errors, f"{p}.max_draws", integer=True)
        if name == "cash":
            norm_params["annual_rate"] = _get_num(params, "annual_rate", 0.0, 0.0, 0.5, errors, f"{p}.annual_rate")
        out.append({"name": name, "params": norm_params})
    # reject exact duplicate benchmark definitions instead of silently collapsing them
    seen: dict[str, int] = {}
    deduped = []
    for i, b in enumerate(out):
        key = json.dumps({"name": b["name"], "params": b["params"]}, sort_keys=True, default=str)
        if key in seen:
            first = seen[key]
            _err(
                errors, f"{path}[{i}]",
                f"duplicate benchmark definition for {b['name']!r} (same as {path}[{first}]); "
                "remove the duplicate or vary seed/match_variables/top_n to create distinct controls",
            )
            continue
        seen[key] = i
        deduped.append(b)
    return deduped


def _norm_periods(raw: Any, data: dict[str, Any], errors: list[str], path: str) -> list[dict[str, Any]]:
    if raw is None:
        return [{"name": "full", "start": data.get("start"), "end": data.get("end")}]
    if not isinstance(raw, list) or not raw:
        _err(errors, path, "must be a non-empty list of {name, start, end}")
        return []
    out: list[dict[str, Any]] = []
    seen = set()
    for i, p in enumerate(raw):
        pp = f"{path}[{i}]"
        if not isinstance(p, dict):
            _err(errors, pp, "must be a mapping {name, start, end}")
            continue
        _check_keys(p, ("name", "start", "end"), errors, pp, required=("name", "start", "end"))
        name = p.get("name")
        if not isinstance(name, str) or not SLUG_RE.match(name):
            _err(errors, f"{pp}.name", "must be a slug")
            continue
        if name in seen:
            _err(errors, f"{pp}.name", f"duplicate period name {name!r}")
            continue
        seen.add(name)
        start = _as_date(p.get("start"), errors, f"{pp}.start")
        end = _as_date(p.get("end"), errors, f"{pp}.end")
        if start and end and start >= end:
            _err(errors, pp, "start must be < end")
        if data.get("start") and data.get("end") and start and end and (start < data["start"] or end > data["end"]):
            _err(errors, pp, f"period [{start}, {end}] outside data range [{data['start']}, {data['end']}]")
        out.append({"name": name, "start": start, "end": end})
    return out


def _norm_experiments(raw: Any, features: dict[str, Any], portfolio: dict[str, Any], data: dict[str, Any], resources: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    path = "spec.experiments"
    allowed = ("type", "baseline", "variations", "periods", "max_experiments", "description")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    etype = _get_str(raw, "type", "baseline", errors, f"{path}.type")
    if etype not in EXPERIMENT_TYPES:
        raise ResearchSpecV2Error(f"{path}.type: unsupported experiment type {etype!r}", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}.type: unsupported experiment type {etype!r}"])
    baseline = raw.get("baseline") or {}
    if not isinstance(baseline, dict):
        _err(errors, f"{path}.baseline", "must be a mapping of parameter overrides")
        baseline = {}
    periods = _norm_periods(raw.get("periods"), data, errors, f"{path}.periods")
    variations = raw.get("variations") or []
    if not isinstance(variations, list):
        _err(errors, f"{path}.variations", "must be a list")
        variations = []
    norm_vars: list[dict[str, Any]] = []
    for i, v in enumerate(variations):
        p = f"{path}.variations[{i}]"
        if not isinstance(v, dict):
            _err(errors, p, "must be a mapping")
            continue
        if "parameter" in v or "path" in v:
            allowed_v = ("parameter", "path", "values", "name", "description", "kind")
            if _check_keys(v, allowed_v, errors, p) is False:
                continue
            pname = v.get("parameter", v.get("path"))
            if not isinstance(pname, str) or not pname:
                _err(errors, p, "variation requires 'parameter' or 'path'")
                continue
            vals = v.get("values")
            if not isinstance(vals, list) or not vals:
                _err(errors, f"{p}.values", "must be a non-empty list")
                continue
            norm_vars.append({
                "name": v.get("name") or _slug_from_path(pname),
                "path": pname,
                "values": list(vals),
                "kind": v.get("kind") or "grid",
                "description": v.get("description"),
            })
        elif "overrides" in v or "name" in v:
            allowed_v = ("name", "overrides", "description", "base")
            if _check_keys(v, allowed_v, errors, p) is False:
                continue
            name = v.get("name")
            if not isinstance(name, str) or not SLUG_RE.match(name):
                _err(errors, f"{p}.name", "must be a slug")
                continue
            ov = v.get("overrides")
            if not isinstance(ov, dict):
                _err(errors, f"{p}.overrides", "must be a mapping")
                continue
            norm_vars.append({"name": name, "overrides": ov, "description": v.get("description"), "base": v.get("base")})
        elif "seeds" in v:
            allowed_v = ("seeds", "name", "description")
            if _check_keys(v, allowed_v, errors, p) is False:
                continue
            seeds = v.get("seeds")
            if not isinstance(seeds, list) or not seeds or any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in seeds):
                _err(errors, f"{p}.seeds", "must be a non-empty list of non-negative integers")
                continue
            norm_vars.append({"name": v.get("name") or "seeds", "seeds": list(seeds), "description": v.get("description")})
        else:
            _err(errors, p, "variation must define {parameter/path, values} or {name, overrides} or {seeds}")
    max_exp = _get_num(raw, "max_experiments", resources.get("max_experiments", 60), 1, 1000, errors, f"{path}.max_experiments", integer=True)
    if resources.get("max_experiments") is not None and max_exp > resources["max_experiments"]:
        _err(errors, f"{path}.max_experiments", f"exceeds resources.max_experiments ({resources['max_experiments']})")
    return {
        "type": etype,
        "baseline": baseline,
        "variations": norm_vars,
        "periods": periods,
        "max_experiments": max_exp,
        "description": raw.get("description"),
    }


def _slug_from_path(p: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", p).strip("_") or "var"


def _norm_validation(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.validation"
    allowed = ("walk_forward", "purge", "embargo_days", "truncation_test")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    wf = raw.get("walk_forward") or {}
    if not isinstance(wf, dict):
        _err(errors, f"{path}.walk_forward", "must be a mapping")
        wf = {}
    _check_keys(wf, ("train_years", "validation_months", "test_months", "step_months", "embargo_days", "enabled"), errors, f"{path}.walk_forward")
    norm_wf = {
        "enabled": _get_bool(wf, "enabled", False, errors, f"{path}.walk_forward.enabled"),
        "train_years": _get_num(wf, "train_years", 3, 0, 20, errors, f"{path}.walk_forward.train_years", integer=True),
        "validation_months": _get_num(wf, "validation_months", 6, 0, 120, errors, f"{path}.walk_forward.validation_months", integer=True),
        "test_months": _get_num(wf, "test_months", 6, 1, 120, errors, f"{path}.walk_forward.test_months", integer=True),
        "step_months": _get_num(wf, "step_months", 6, 1, 120, errors, f"{path}.walk_forward.step_months", integer=True),
        "embargo_days": _get_num(wf, "embargo_days", 5, 0, 250, errors, f"{path}.walk_forward.embargo_days", integer=True),
    }
    return {
        "walk_forward": norm_wf,
        "purge": _get_bool(raw, "purge", True, errors, f"{path}.purge"),
        "embargo_days": _get_num(raw, "embargo_days", 5, 0, 250, errors, f"{path}.embargo_days", integer=True),
        "truncation_test": _get_bool(raw, "truncation_test", True, errors, f"{path}.truncation_test"),
    }


def _norm_statistics(raw: Any, errors: list[str]) -> list[str]:
    path = "spec.statistics"
    if not isinstance(raw, list) or not raw:
        _err(errors, path, "must be a non-empty list of analytics operator names")
        return []
    out: list[str] = []
    for i, item in enumerate(raw):
        name = item.get("name") if isinstance(item, dict) else item
        if not isinstance(name, str):
            _err(errors, f"{path}[{i}]", "must be a string or mapping with 'name'")
            continue
        if isinstance(item, dict):
            _check_keys(item, ("name",), errors, f"{path}[{i}]")
        if name not in STATISTICS_OPS:
            raise ResearchSpecV2Error(f"{path}[{i}]: unsupported statistics operator {name!r}", code=UNSUPPORTED_CAPABILITY, errors=[f"{path}[{i}]: unsupported statistics operator {name!r}"])
        if name not in out:
            out.append(name)
    return out


def _norm_attribution(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.attribution"
    allowed = ("enabled", "style_controls", "industry", "rolling_months")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    style = raw.get("style_controls", ["log_market_cap", "volatility_20", "momentum_20", "reversal_20"])
    if not isinstance(style, list) or any(not isinstance(x, str) for x in style):
        _err(errors, f"{path}.style_controls", "must be a list of feature/field names")
        style = []
    from quantlab.engine.expressions import FIELDS

    normalized_style: list[str] = []
    for raw_c in style:
        c = _normalize_control_token(raw_c)
        ok = c in FIELDS
        if not ok:
            try:
                from quantlab.factors.registry import normalize_factor

                normalize_factor(c)
                ok = True
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            _err(
                errors, f"{path}.style_controls",
                f"unknown control {raw_c!r}; use a field name (see `quantlab capabilities --json`) or registered factor id",
            )
        else:
            normalized_style.append(c)
    return {
        "enabled": _get_bool(raw, "enabled", True, errors, f"{path}.enabled"),
        "style_controls": normalized_style,
        "industry": _get_bool(raw, "industry", True, errors, f"{path}.industry"),
        "rolling_months": _get_num(raw, "rolling_months", 12, 1, 120, errors, f"{path}.rolling_months", integer=True),
    }


def _norm_robustness(raw: Any, errors: list[str]) -> list[dict[str, Any]]:
    path = "spec.robustness"
    if raw is None:
        return []
    if not isinstance(raw, list):
        _err(errors, path, "must be a list of robustness variation mappings")
        return []
    out: list[dict[str, Any]] = []
    for i, v in enumerate(raw):
        p = f"{path}[{i}]"
        if isinstance(v, dict) and ("parameter" in v or "path" in v):
            pname = v.get("parameter", v.get("path"))
            vals = v.get("values")
            if not isinstance(pname, str) or not isinstance(vals, list) or not vals:
                _err(errors, p, "robustness variation requires parameter/path and non-empty values")
                continue
            extra = set(v) - {"parameter", "path", "values", "name", "description"}
            if extra:
                _err(errors, p, f"unknown key(s) {sorted(extra)}")
            out.append({"name": _slug_from_path(pname), "path": pname, "values": list(vals)})
        else:
            _err(errors, p, "must be {parameter/path, values}")
    return out


def _norm_gates(raw: Any, errors: list[str]) -> list[str]:
    path = "spec.quality_gates"
    if raw is None:
        return ["all"]
    if not isinstance(raw, list) or not raw:
        _err(errors, path, "must be a non-empty list of quality gate check ids or ['all']")
        return ["all"]
    out: list[str] = []
    for i, item in enumerate(raw):
        if not isinstance(item, str) or item not in GATE_CHECK_IDS:
            _err(errors, f"{path}[{i}]", f"unknown quality gate check {item!r}; allowed: {sorted(GATE_CHECK_IDS)}")
            continue
        out.append(item)
    return out


def _norm_criteria(raw: Any, errors: list[str], path: str) -> list[Any]:
    if raw is None or not isinstance(raw, list):
        _err(errors, path, "must be a list of criteria (string or {metric, op, value, period})")
        return []
    out: list[Any] = []
    for i, c in enumerate(raw):
        p = f"{path}[{i}]"
        if isinstance(c, str):
            if not c.strip():
                _err(errors, p, "criterion string must be non-empty")
            out.append(c)
        elif isinstance(c, dict):
            _check_keys(c, ("metric", "op", "value", "period", "description"), errors, p, required=("metric", "op", "value"))
            opv = c.get("op")
            if opv not in (">=", "<=", ">", "<", "abs>=", "abs<=", "=="):
                _err(errors, f"{p}.op", "must be one of >=, <=, >, <, abs>=, abs<=, ==")
            if not isinstance(c.get("metric"), str):
                _err(errors, f"{p}.metric", "must be a string metric path")
            out.append(dict(c))
        else:
            _err(errors, p, "must be a string or mapping")
    return out


def _norm_resources(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.resources"
    allowed = ("max_experiments", "max_total_backtests", "threads", "memory_budget_mb", "timeout_seconds", "random_seed", "budget_policy")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    policy = _get_str(raw, "budget_policy", "error", errors, f"{path}.budget_policy")
    if policy not in ("error", "prioritize"):
        _err(errors, f"{path}.budget_policy", "must be error|prioritize")
        policy = "error"
    return {
        "max_experiments": _get_num(raw, "max_experiments", 60, 1, 1000, errors, f"{path}.max_experiments", integer=True),
        "max_total_backtests": _get_num(raw, "max_total_backtests", 120, 1, 5000, errors, f"{path}.max_total_backtests", integer=True),
        "threads": _get_num(raw, "threads", 1, 1, 64, errors, f"{path}.threads", integer=True),
        "memory_budget_mb": _get_num(raw, "memory_budget_mb", 0, 0, 1_000_000, errors, f"{path}.memory_budget_mb", integer=True),
        "timeout_seconds": _get_num(raw, "timeout_seconds", 0, 0, 1_000_000, errors, f"{path}.timeout_seconds", integer=True),
        "random_seed": _get_num(raw, "random_seed", 0, 0, 2**31 - 1, errors, f"{path}.random_seed", integer=True),
        "budget_policy": policy,
    }


def _norm_reporting(raw: Any, errors: list[str]) -> dict[str, Any]:
    path = "spec.reporting"
    allowed = ("formats", "title", "include_sections", "note")
    if not _check_keys(raw, allowed, errors, path):
        return {}
    formats = raw.get("formats", ["html", "markdown", "json"])
    if not isinstance(formats, list) or not formats or any(f not in ("html", "markdown", "json") for f in formats):
        _err(errors, f"{path}.formats", "must be a non-empty subset of html|markdown|json")
        formats = ["html", "markdown", "json"]
    inc = raw.get("include_sections", "all")
    if inc != "all" and not (isinstance(inc, list) and all(isinstance(x, str) for x in inc)):
        _err(errors, f"{path}.include_sections", "must be 'all' or a list of section names")
        inc = "all"
    title = raw.get("title")
    if title is not None and not isinstance(title, str):
        _err(errors, f"{path}.title", "must be a string or null")
        title = None
    note = raw.get("note")
    if note is not None and not isinstance(note, str):
        _err(errors, f"{path}.note", "must be a string or null")
    return {"formats": list(dict.fromkeys(formats)), "title": title, "include_sections": inc, "note": note}


# ----------------------------------------------------------------- validation
def is_normalized_spec(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and obj.get("apiVersion") == API_VERSION
        and isinstance(obj.get("spec"), dict)
        and isinstance(obj["spec"].get("features"), dict)
        and all(isinstance(v, dict) and "ast" in v for v in obj["spec"]["features"].values())
    )


def validate_spec_v2(raw: dict[str, Any], *, expand: bool = True) -> dict[str, Any]:
    """Strictly validate a Research Spec V2 document; returns normalized copy."""
    if not isinstance(raw, dict):
        raise ResearchSpecV2Error("research spec root must be a mapping")
    if is_normalized_spec(raw):
        out = copy.deepcopy(raw)
        out.pop("_config_path", None)
        return out
    errors: list[str] = []
    unknown_top = sorted(k for k in set(raw) - set(SPEC_V2_FIELDS) if not str(k).startswith("_"))
    if unknown_top:
        _err(errors, "root", f"unknown key(s) {unknown_top}; allowed: {list(SPEC_V2_FIELDS)}")
    for k in ("apiVersion", "kind", "metadata", "spec"):
        if k not in raw or raw.get(k) is None:
            _err(errors, k, "is required")
    if errors:
        raise ResearchSpecV2Error("; ".join(errors), errors=errors)
    api = raw.get("apiVersion")
    if api != API_VERSION:
        raise ResearchSpecV2Error(f"apiVersion must be {API_VERSION!r} (got {api!r})", errors=[f"apiVersion: must be {API_VERSION!r}"])
    if raw.get("kind") != KIND:
        raise ResearchSpecV2Error(f"kind must be {KIND!r} (got {raw.get('kind')!r})", errors=[f"kind: must be {KIND!r}"])
    meta_raw = raw.get("metadata")
    if not isinstance(meta_raw, dict):
        raise ResearchSpecV2Error("metadata must be a mapping", errors=["metadata: must be a mapping"])
    _check_keys(meta_raw, _META_KEYS, errors, "metadata", required=("id", "name", "version"))
    mid = meta_raw.get("id")
    if not isinstance(mid, str) or not SLUG_RE.match(mid):
        _err(errors, "metadata.id", "must be a slug matching [A-Za-z0-9][A-Za-z0-9_.-]*")
    name = meta_raw.get("name")
    if not isinstance(name, str) or not name.strip():
        _err(errors, "metadata.name", "must be a non-empty string")
    version = meta_raw.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        _err(errors, "metadata.version", "must be an integer >= 1")
    desc = meta_raw.get("description", "")
    if desc is not None and not isinstance(desc, str):
        _err(errors, "metadata.description", "must be a string")
    tags = meta_raw.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
        _err(errors, "metadata.tags", "must be a list of strings")
        tags = []
    parent = meta_raw.get("parent_research")
    if parent is not None and (not isinstance(parent, str) or not SLUG_RE.match(parent)):
        _err(errors, "metadata.parent_research", "must be a slug string or null")
    created_at = meta_raw.get("created_at")
    if created_at is not None:
        if isinstance(created_at, (dt.date, dt.datetime)):
            created_at = created_at.isoformat()
        elif not isinstance(created_at, str):
            _err(errors, "metadata.created_at", "must be an ISO date/time string or null")
            created_at = None
    metadata = {
        "id": mid, "name": name, "version": version, "description": desc or "",
        "tags": list(tags), "parent_research": parent, "created_at": created_at,
    }
    spec_raw = raw.get("spec")
    if not isinstance(spec_raw, dict):
        raise ResearchSpecV2Error("spec must be a mapping", errors=["spec: must be a mapping"])
    unknown_spec = sorted(set(spec_raw) - set(_SPEC_KEYS))
    if unknown_spec:
        _err(errors, "spec", f"unknown key(s) {unknown_spec}; allowed: {list(_SPEC_KEYS)}")
    for k in _REQUIRED_SPEC_KEYS:
        if k not in spec_raw or spec_raw.get(k) is None:
            _err(errors, f"spec.{k}", "is required")
    if errors:
        raise ResearchSpecV2Error("; ".join(errors), errors=errors)
    for k in ("question", "hypothesis", "null_hypothesis", "economic_rationale"):
        v = spec_raw.get(k)
        if not isinstance(v, str) or not v.strip():
            _err(errors, f"spec.{k}", "must be a non-empty string")
    stage = spec_raw.get("research_stage")
    if not isinstance(stage, str) or stage.upper() not in RESEARCH_STAGES:
        _err(errors, "spec.research_stage", f"must be one of {list(RESEARCH_STAGES)}")
        stage = str(stage).upper()
    else:
        stage = stage.upper()
    if stage == "PROSPECTIVE" and not spec_raw.get("prospective_protocol"):
        # prospective_protocol is validated separately if present; V2 uses validation.prospective_protocol? not in allowed keys -> PROSPECTIVE unsupported here
        _err(errors, "spec.research_stage", "PROSPECTIVE requires an explicit prospective protocol not yet expressible in Spec V2 (historical data only)")
    if errors:
        raise ResearchSpecV2Error("; ".join(errors), errors=errors)
    data = _norm_data(spec_raw.get("data"), errors)
    universe = _norm_universe(spec_raw.get("universe"), data, errors)
    resources = _norm_resources(spec_raw.get("resources"), errors)
    features = _norm_features(spec_raw.get("features"), errors)
    transformations = _norm_transformations(spec_raw.get("transformations"), features, errors)
    # expose transformation outputs for signal references
    available = dict(features)
    for t in transformations:
        available[t["output"]] = {"name": t["output"], "ast": None, "expression": t["op"], "depends_on": [t["input"], *t["controls"]]}
    signals = _norm_signals(spec_raw.get("signals"), available, errors)
    portfolio = _norm_portfolio(spec_raw.get("portfolio"), errors)
    execution = _norm_execution(spec_raw.get("execution"), errors)
    costs = _norm_costs(spec_raw.get("costs"), errors)
    benchmarks = _norm_benchmarks(spec_raw.get("benchmarks"), errors)
    experiments = _norm_experiments(spec_raw.get("experiments"), available, portfolio, data, resources, errors)
    validation = _norm_validation(spec_raw.get("validation"), errors)
    statistics = _norm_statistics(spec_raw.get("statistics"), errors)
    attribution = _norm_attribution(spec_raw.get("attribution"), errors)
    robustness = _norm_robustness(spec_raw.get("robustness"), errors)
    quality_gates = _norm_gates(spec_raw.get("quality_gates"), errors)
    acceptance = _norm_criteria(spec_raw.get("acceptance_criteria"), errors, "spec.acceptance_criteria")
    rejection = _norm_criteria(spec_raw.get("rejection_criteria"), errors, "spec.rejection_criteria")
    reporting = _norm_reporting(spec_raw.get("reporting"), errors)
    if errors:
        raise ResearchSpecV2Error("; ".join(errors), errors=errors)
    out = {
        "apiVersion": API_VERSION,
        "kind": KIND,
        "metadata": metadata,
        "spec": {
            "question": spec_raw["question"].strip(),
            "hypothesis": spec_raw["hypothesis"].strip(),
            "null_hypothesis": spec_raw["null_hypothesis"].strip(),
            "economic_rationale": spec_raw["economic_rationale"].strip(),
            "research_stage": stage,
            "data": data,
            "universe": universe,
            "features": features,
            "transformations": transformations,
            "signals": signals,
            "portfolio": portfolio,
            "execution": execution,
            "costs": costs,
            "benchmarks": benchmarks,
            "experiments": experiments,
            "validation": validation,
            "statistics": statistics,
            "attribution": attribution,
            "robustness": robustness,
            "quality_gates": quality_gates,
            "acceptance_criteria": acceptance,
            "rejection_criteria": rejection,
            "resources": resources,
            "reporting": reporting,
        },
    }
    return out


def expand_defaults(spec: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy with all defaults expanded (already done by validate_spec_v2)."""
    return copy.deepcopy(spec)


def spec_hash(spec: dict[str, Any]) -> str:
    """Stable plan/spec hash over canonical validated spec (without derived fields)."""
    canonical = _hashable(spec)
    blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _hashable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: _hashable(v)
            for k, v in obj.items()
            if k not in ("_config_path", "plan_hash", "spec_hash", "compiled_at")
        }
    if isinstance(obj, (list, tuple)):
        return [_hashable(v) for v in obj]
    if isinstance(obj, dt.date):
        return obj.isoformat()
    return obj


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_unique_mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                f"found duplicate key {key!r}", key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def load_spec_v2(path: Path | str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise ResearchSpecV2Error(f"spec file not found: {p}", code="E_SPEC_NOT_FOUND", errors=[f"spec file not found: {p}"])
    text = p.read_text(encoding="utf-8")
    try:
        if p.suffix.lower() == ".json":
            def _reject_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
                out: dict[str, Any] = {}
                for k, v in pairs:
                    if k in out:
                        raise ValueError(f"duplicate key {k!r}")
                    out[k] = v
                return out
            data = json.loads(text, object_pairs_hook=_reject_dup_pairs)
        else:
            data = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506
    except Exception as exc:  # noqa: BLE001
        raise ResearchSpecV2Error(f"cannot parse spec {p}: {exc}", errors=[str(exc)]) from exc
    if not isinstance(data, dict):
        raise ResearchSpecV2Error(f"spec root must be a mapping: {p}")
    spec = validate_spec_v2(data)
    spec["_config_path"] = str(p)
    return spec


def is_spec_v2(raw: Any) -> bool:
    return isinstance(raw, dict) and raw.get("apiVersion") == API_VERSION


def parameter_consumers(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Return flattened (path, effective_value, consuming_operator) binding rows."""
    rows: list[dict[str, Any]] = []

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k.startswith("_"):
                    continue
                p = f"{path}.{k}" if path else k
                if path == "spec.features" and isinstance(v, dict) and "expression" in v:
                    rows.append({"path": p, "value": v.get("expression"), "consuming_operator": "factor expression evaluator"})
                    continue
                if isinstance(v, dict):
                    walk(v, p)
                else:
                    rows.append({"path": p, "value": v, "consuming_operator": _consumer_for(p)})
        else:
            rows.append({"path": path, "value": obj, "consuming_operator": _consumer_for(path)})

    walk(spec, "")
    rows.sort(key=lambda r: (str(r.get("path")), str(r.get("consuming_operator"))))
    return rows


def _consumer_for(path: str) -> str:
    if path in FIELD_CONSUMERS:
        return FIELD_CONSUMERS[path]
    parts = path.split(".")
    for i in range(len(parts), 0, -1):
        key = ".".join(parts[:i])
        if key in FIELD_CONSUMERS:
            return FIELD_CONSUMERS[key]
    if path.startswith("spec.features."):
        return "factor expression evaluator (or frozen external factor loader for external_factor features)"
    if path.startswith("spec.transformations."):
        return "cross_section transformation"
    if path.startswith("spec.signals."):
        return "signal binding"
    if path.startswith("spec.experiments."):
        return "experiment expander"
    if path.startswith("spec.benchmarks."):
        return "benchmark operators"
    if path.startswith("spec.statistics."):
        return "analytics operators"
    return "engine (metadata/description; no computation)"


__all__ = [
    "API_VERSION",
    "FIELD_CONSUMERS",
    "KIND",
    "ResearchSpecV2Error",
    "SUPPORTED_BENCHMARKS",
    "UNSUPPORTED_CAPABILITY",
    "expand_defaults",
    "is_spec_v2",
    "load_spec_v2",
    "parameter_consumers",
    "spec_hash",
    "validate_spec_v2",
]
