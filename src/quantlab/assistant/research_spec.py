"""Deterministic Research Spec V2 generation, validation, compilation and budgeting.

All specs produced here are EXPLORATORY (2016-2025 / loaded 2026 history already
viewed in earlier phases).  Generation is purely deterministic from explicit
parameters; no model-authored YAML is trusted or executed without validation.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from typing import Any

import yaml

BUDGET_DEFAULTS = {
    "max_backtest_configs": 30,
    "max_runtime_minutes": 60,
    "heavy_concurrency": 1,
    "max_memory_gb": 20,
}
MAX_BACKTEST_CONFIGS = int(BUDGET_DEFAULTS["max_backtest_configs"])
MAX_RUNTIME_SECONDS = int(BUDGET_DEFAULTS["max_runtime_minutes"] * 60)
MAX_MEMORY_MB = int(BUDGET_DEFAULTS["max_memory_gb"] * 1024)

FACTOR_ALIASES: dict[str, dict[str, str]] = {
    "low_vol": {"expr": 'existing_factor(factor="volatility_20")', "feature": "vol_20", "direction": "ascending", "label": "20日低波动"},
    "low_volatility": {"expr": 'existing_factor(factor="volatility_20")', "feature": "vol_20", "direction": "ascending", "label": "20日低波动"},
    "volatility_20": {"expr": 'existing_factor(factor="volatility_20")', "feature": "volatility_20", "direction": "ascending", "label": "20日波动率"},
    "max": {"expr": "rolling_max(daily_return, 21)", "feature": "max_lottery_21", "direction": "ascending", "label": "MAX低彩票（21日最大日收益最低）"},
    "max_lottery": {"expr": "rolling_max(daily_return, 21)", "feature": "max_lottery_21", "direction": "ascending", "label": "MAX低彩票"},
    "max_lottery_low": {"expr": "rolling_max(daily_return, 21)", "feature": "max_lottery_21", "direction": "ascending", "label": "MAX低彩票"},
    "ivol": {"expr": "rolling_residual_std(daily_return, market_return, window=21)", "feature": "ivol_21", "direction": "ascending", "label": "21日特质波动率"},
    "ivol_proxy": {"expr": "rolling_residual_std(daily_return, market_return, window=21)", "feature": "ivol_21", "direction": "ascending", "label": "21日特质波动率"},
    "low_amount": {"expr": 'existing_factor(factor="amount_mean_20")', "feature": "low_amount_20", "direction": "ascending", "label": "20日低成交额"},
    "amount_mean_20": {"expr": 'existing_factor(factor="amount_mean_20")', "feature": "amount_mean_20", "direction": "ascending", "label": "20日平均成交额"},
    "reversal_20": {"expr": 'existing_factor(factor="reversal_20")', "feature": "reversal_20", "direction": "descending", "label": "20日反转（负向对照）"},
    "momentum_20": {"expr": 'existing_factor(factor="momentum_20")', "feature": "momentum_20", "direction": "descending", "label": "20日动量"},
    "momentum": {"expr": 'existing_factor(factor="momentum_20")', "feature": "momentum_20", "direction": "descending", "label": "20日动量"},
    "amihud": {"expr": 'existing_factor(factor="amihud_20")', "feature": "amihud_20", "direction": "descending", "label": "20日Amihud非流动性"},
    "amihud_20": {"expr": 'existing_factor(factor="amihud_20")', "feature": "amihud_20", "direction": "descending", "label": "20日Amihud非流动性"},
    "min_float_market_cap": {"expr": 'existing_factor(factor="float_market_cap")', "feature": "float_market_cap", "direction": "ascending", "label": "最小流通市值"},
    "low_price": {"expr": 'existing_factor(factor="low_price")', "feature": "low_price", "direction": "ascending", "label": "低价股"},
    "turnover": {"expr": 'existing_factor(factor="turnover_mean_20")', "feature": "turnover_20", "direction": "ascending", "label": "20日低换手"},
    "price_volume_corr": {"expr": 'existing_factor(factor="price_volume_corr_20")', "feature": "price_volume_corr_20", "direction": "ascending", "label": "20日量价相关性"},
}


def _slug(text: str, prefix: str = "web") -> str:
    s = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(text).strip().lower()).strip("_.-")
    if not s or not re.match(r"[A-Za-z0-9]", s[0]):
        s = f"{prefix}_{s}"
    return s[:48]


def resolve_factor(name: str) -> dict[str, str] | None:
    key = str(name).strip().lower().replace(" ", "_").replace("-", "_")
    if key in FACTOR_ALIASES:
        return FACTOR_ALIASES[key]
    if re.match(r"^[a-z0-9_]{2,40}$", key):
        return {"expr": f'existing_factor(factor="{key}")', "feature": key, "direction": "ascending", "label": key}
    m = re.search(r"[A-Za-z][A-Za-z0-9_]{1,39}", str(name))
    if m:
        return {"expr": f'existing_factor(factor="{m.group(0).lower()}")', "feature": m.group(0).lower(), "direction": "ascending", "label": m.group(0).lower()}
    return None


def build_research_spec(
    *,
    topic: str,
    factors: list[str] | None = None,
    start: str = "2024-01-01",
    end: str = "2024-06-30",
    top_n: int = 30,
    rebalance: str = "weekly",
    data_version: str | None = None,
    max_configs: int = BUDGET_DEFAULTS["max_backtest_configs"],
) -> dict[str, Any]:
    raw_topic = str(topic or "controlled research").strip()[:160] or "controlled research"
    fnames = [f for f in (factors or []) if str(f).strip()]
    if not fnames:
        topic_low = raw_topic.lower()
        hits: list[str] = []
        keyword_map = [
            (("低波", "low_vol", "low-vol", "lowvol"), "low_vol"),
            (("max", "彩票", "lottery"), "max"),
            (("ivol", "特质", "残差波动"), "ivol"),
            (("低成交", "成交额", "low_amount"), "low_amount"),
            (("反转", "reversal"), "reversal_20"),
            (("动量", "momentum"), "momentum_20"),
            (("amihud", "非流动"), "amihud"),
            (("流通市值", "float_market_cap"), "min_float_market_cap"),
            (("量价", "price_volume"), "price_volume_corr"),
            (("换手", "turnover"), "turnover"),
        ]
        for keys, fid in keyword_map:
            if any(k in topic_low for k in keys) and fid not in hits:
                hits.append(fid)
        fnames = hits
    if not fnames:
        fnames = ["low_vol"]
    resolved = []
    for f in fnames[:4]:
        r = resolve_factor(f)
        if r is not None:
            resolved.append(r)
    if not resolved:
        resolved = [resolve_factor("low_vol") or FACTOR_ALIASES["low_vol"]]
    # unique feature names
    features: dict[str, dict[str, str]] = {}
    features_out = []
    for i, r in enumerate(resolved):
        fname = r["feature"]
        if fname in features:
            fname = f"{fname}_{i}"
        features[fname] = {"expr": r["expr"], "description": r["label"]}
        features_out.append({**r, "feature": fname})
    variations = []
    for r in features_out[1:]:
        variations.append({"name": r["feature"], "overrides": {"signals": {"primary": {"feature": r["feature"], "direction": r["direction"]}}}})
    n_configs = 1 + len(variations)
    if n_configs > max_configs:
        # clip variations to budget (never silently exceed)
        variations = variations[: max(0, max_configs - 1)]
        n_configs = 1 + len(variations)
    try:
        start_d = dt.date.fromisoformat(start[:10])
        end_d = dt.date.fromisoformat(end[:10])
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"invalid date range {start!r}..{end!r}") from exc
    if end_d <= start_d:
        raise ValueError("end date must be after start date")
    # keep controlled jobs bounded (<= 3 years)
    if (end_d - start_d).days > 1100:
        end_d = start_d + dt.timedelta(days=1095)
    research_id = _slug(f"web_{raw_topic[:24]}_{start_d.strftime('%Y%m%d')}_{end_d.strftime('%Y%m%d')}")
    primary = features_out[0]
    spec: dict[str, Any] = {
        "apiVersion": "quantlab/v2",
        "kind": "Research",
        "metadata": {
            "id": research_id,
            "name": f"Web AI Research — {raw_topic[:60]}",
            "version": 1,
            "description": "Generated by QuantLab Web AI Assistant research protocol; EXPLORATORY only; 2016-2025 history already viewed.",
            "tags": ["phase8_3", "web_assistant", "exploratory"],
            "parent_research": None,
            "created_at": dt.date.today().isoformat(),
        },
        "spec": {
            "question": f"{raw_topic} 在受控历史样本区间 {start_d.isoformat()}..{end_d.isoformat()} 的表现与风险特征如何？（探索性，非真实样本外）",
            "hypothesis": f"交易假设：基于 {', '.join(r['label'] for r in features_out)} 的横截面排序在成本后存在可检验的差异；需与基准/随机对照比较。",
            "null_hypothesis": "成本与执行约束后，该因子组合相对基准无稳定差异。",
            "economic_rationale": "行为/风险溢价或结构性约束可能产生横截面收益差异；需检验是否只是规模/行业/流动性代理。",
            "research_stage": "EXPLORATORY",
            "data": {
                "dataset": "stock_bars",
                "version": data_version or "current",
                "start": start_d.isoformat(),
                "end": end_d.isoformat(),
                "warmup_days": 120,
                "markets": ["SH", "SZ"],
                "label_horizon": 5,
                "adjustment": "total_return",
                "float_shares_overlay": True,
            },
            "universe": {
                "markets": ["SH", "SZ"], "exclude_st": True, "st_mode": "research",
                "exclude_suspended": True, "exclude_zero_volume": True, "min_listing_days": 250,
            },
            "features": features,
            "transformations": [],
            "signals": {"primary": {"feature": primary["feature"], "direction": primary["direction"]}},
            "portfolio": {
                "method": "top_n", "top_n": int(max(5, min(int(top_n), 100))), "weighting": "equal_weight",
                "rebalance": rebalance if rebalance in ("daily", "weekly", "monthly") else "weekly",
                "max_weight": 0.10, "cash_buffer": 0.01,
            },
            "execution": {
                "initial_capital": 1000000, "price": "next_open", "lot_size": 100, "board_lot_rules": True,
                "fill_model": "open_full", "lag_days": 1, "limit_price_model": "theoretical",
                "delisted_policy": "settle_last_close", "delisted_haircut": 0.0,
            },
            "costs": {
                "commission_rate": 0.0003, "min_commission": 5.0, "stamp_duty": "historical",
                "transfer_fee": "historical", "slippage_bps": 5.0, "cost_multiplier": 1.0,
            },
            "benchmarks": ["theoretical_equal_weight", "csi500"],
            "experiments": {
                "type": "paired_comparison",
                "baseline": {},
                "variations": variations,
                "periods": [{"name": "controlled", "start": start_d.isoformat(), "end": end_d.isoformat()}],
            },
            "validation": {"purge": True, "embargo_days": 5, "truncation_test": False},
            "statistics": ["rank_ic", "ic", "icir", "hac_t"],
            "attribution": {"enabled": False},
            "robustness": [],
            "quality_gates": ["all"],
            "acceptance_criteria": [],
            "rejection_criteria": [],
            "resources": {
                "max_experiments": int(max_configs), "max_total_backtests": int(max_configs),
                "threads": 1, "memory_budget_mb": 20480, "timeout_seconds": 3600,
                "random_seed": 0, "budget_policy": "error",
            },
            "reporting": {"formats": ["html", "markdown", "json"], "title": f"Web AI Research — {raw_topic[:60]}", "note": "EXPLORATORY; controlled web job"},
        },
    }
    return spec


def spec_to_yaml(spec: dict[str, Any]) -> str:
    return yaml.safe_dump(spec, allow_unicode=True, sort_keys=False)


def parse_spec_input(spec_yaml: str | None = None, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    if spec is not None:
        if not isinstance(spec, dict):
            raise ValueError("spec must be a JSON object")
        raw = spec
    elif spec_yaml:
        if len(str(spec_yaml)) > 120_000:
            raise ValueError("spec too large")
        raw = yaml.safe_load(str(spec_yaml))
        if not isinstance(raw, dict):
            raise ValueError("spec YAML must be a mapping")
    else:
        raise ValueError("spec or spec_yaml is required")
    return raw


def validate_spec_entry(raw: dict[str, Any]) -> dict[str, Any]:
    from quantlab.engine.spec_v2 import ResearchSpecV2Error, validate_spec_v2

    try:
        norm = validate_spec_v2(raw)
        sp = norm.get("spec") or {}
        ex = sp.get("experiments") or {}
        periods = ex.get("periods") or []
        return {
            "valid": True,
            "errors": [],
            "research_id": (norm.get("metadata") or {}).get("id"),
            "name": (norm.get("metadata") or {}).get("name"),
            "research_stage": sp.get("research_stage"),
            "data_version": (sp.get("data") or {}).get("version"),
            "periods": periods,
            "n_features": len(sp.get("features") or {}),
            "n_variations": len(ex.get("variations") or []),
            "spec_hash": hashlib.sha256(json.dumps(norm, sort_keys=True, default=str).encode()).hexdigest()[:16],
            "normalized": norm,
        }
    except ResearchSpecV2Error as exc:
        return {"valid": False, "errors": list(getattr(exc, "errors", None) or [str(exc)])[:20], "message": str(exc)[:500]}
    except Exception as exc:  # noqa: BLE001
        return {"valid": False, "errors": [f"{type(exc).__name__}: {exc}"], "message": str(exc)[:500]}


def compile_spec_entry(raw: dict[str, Any], *, store: Any = None) -> dict[str, Any]:
    from quantlab.engine.compiler import compile_spec_v2

    val = validate_spec_entry(raw)
    if not val.get("valid"):
        return {"valid": False, "compiled": False, "errors": val.get("errors")}
    try:
        plan = compile_spec_v2(raw, store=store, allow_data_mismatch=True)
        nodes = plan.get("nodes") or []
        ep = plan.get("experiment_plan") or {}
        stats = ep.get("stats") or {}
        return {
            "valid": True,
            "compiled": True,
            "plan_hash": plan.get("plan_hash"),
            "n_nodes": len(nodes),
            "node_ids": [n.get("node_id") for n in nodes if isinstance(n, dict)][:60],
            "experiment_stats": {k: stats.get(k) for k in list(stats.keys())[:12]},
            "periods": ep.get("periods"),
            "estimated_resources": plan.get("estimated_resources") or plan.get("budget") or {},
            "errors": [],
        }
    except Exception as exc:  # noqa: BLE001
        return {"valid": True, "compiled": False, "errors": [f"{type(exc).__name__}: {exc}"][:10]}


def estimate_cost(raw: dict[str, Any] | None, *, params: dict[str, Any] | None = None, n_configs_override: int | None = None) -> dict[str, Any]:
    """Deterministic, transparent cost/resource estimate (model-based, not measured)."""
    n_configs = 1
    start = "2024-01-01"
    end = "2024-06-30"
    if raw:
        sp = raw.get("spec") or raw
        ex = sp.get("experiments") or {}
        n_configs = max(1, 1 + len(ex.get("variations") or []))
        periods = ex.get("periods") or []
        d = sp.get("data") or {}
        start = str((periods[0] if periods else {}).get("start") or d.get("start") or start)
        end = str((periods[0] if periods else {}).get("end") or d.get("end") or end)
    elif params:
        n_configs = max(1, int(params.get("n_configs") or 1))
        start = str(params.get("start") or start)
        end = str(params.get("end") or end)
    if n_configs_override is not None:
        n_configs = max(1, int(n_configs_override))
    try:
        days = max(1, (dt.date.fromisoformat(end[:10]) - dt.date.fromisoformat(start[:10])).days)
    except Exception:  # noqa: BLE001
        days = 180
    try:
        cal_days = max(1.0, min(float(days) * 0.68, 1500.0))
    except Exception:  # noqa: BLE001
        cal_days = 120.0
    # transparent heuristic: ~0.12s per trading day per config for controlled single-factor panel + engine
    est_runtime_s = round(0.12 * cal_days * n_configs + 12.0, 1)
    est_runtime_min = round(est_runtime_s / 60.0, 2)
    est_memory_gb = 2.0 if n_configs <= 6 else 4.0
    within_budget = (
        n_configs <= BUDGET_DEFAULTS["max_backtest_configs"]
        and est_runtime_min <= BUDGET_DEFAULTS["max_runtime_minutes"]
        and est_memory_gb <= BUDGET_DEFAULTS["max_memory_gb"]
    )
    return {
        "schema": "quantlab.research_cost_estimate.v1",
        "method": "deterministic heuristic (model-based estimate, NOT a measured benchmark)",
        "n_backtest_configs": n_configs,
        "date_range": {"start": start[:10], "end": end[:10], "calendar_days": days},
        "estimated_runtime_seconds": est_runtime_s,
        "estimated_runtime_minutes": est_runtime_min,
        "estimated_memory_gb": est_memory_gb,
        "cost_model": {
            "backtest_cost": "local CPU only; no paid API; no brokerage cost; paper simulation cost model applied at execution",
            "llm_cost": "agent runtime LLM usage charged separately by the configured runtime provider if any",
            "budget_limits": dict(BUDGET_DEFAULTS),
        },
        "within_budget": within_budget,
        "budget_decision": "WITHIN_BUDGET" if within_budget else "EXCEEDS_BUDGET_REQUIRES_USER_DECISION",
        "limitations": [
            "Heuristic runtime is not a measured promise; actual runtime depends on warehouse size/cache/CPU.",
            "All 2016-2025 history (and loaded 2026) has been viewed in earlier phases; results are EXPLORATORY, not true out-of-sample.",
            "Simulation results do not imply real-market capacity or fillability.",
        ],
    }


def planned_config_count(raw: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Compile the spec and return the server-side planned backtest config count."""
    from quantlab.engine.compiler import compile_spec_v2

    plan = compile_spec_v2(raw, allow_data_mismatch=True)
    ep = plan.get("experiment_plan") or {}
    stats = ep.get("stats") or {}
    exps = ep.get("experiments") or []
    n = len(exps) if isinstance(exps, list) and exps else int(stats.get("n_planned_raw") or stats.get("n_unique") or 0)
    if n <= 0:
        sp = raw.get("spec") or raw
        ex = sp.get("experiments") or {}
        n = max(1, 1 + len(ex.get("variations") or []))
    info = {
        "plan_hash": plan.get("plan_hash"),
        "n_planned_configs": int(n),
        "experiment_stats": {k: stats.get(k) for k in ("n_planned_raw", "n_unique", "n_unrun", "n_scheduled", "n_cache_miss", "n_cache_reusable") if k in stats},
        "periods": ep.get("periods"),
    }
    return int(n), info


def validate_research_job_spec(
    raw: dict[str, Any],
    *,
    max_runtime_s: float | int | None = None,
    budget_acknowledged: bool = False,
) -> dict[str, Any]:
    """Server-side validation + budget enforcement for every BACKTEST/RESEARCH job path.

    Hard caps (always rejected, never bypassable): planned configs <= 30,
    declared resources.max_experiments/max_total_backtests <= 30,
    resources.memory_budget_mb <= 20480, requested max_runtime_s <= 3600.
    Soft budget (estimated runtime > 60 min or estimate > 20GB) requires explicit
    acknowledgement recorded by the caller/approval flow.
    """
    errors: list[str] = []
    hard_errors: list[str] = []
    val = validate_spec_entry(raw)
    if not val.get("valid"):
        return {
            "valid": False, "compiled": False, "errors": list(val.get("errors") or [])[:20],
            "hard_errors": ["invalid_spec"], "budget_ack_required": False, "within_budget": False,
        }
    try:
        n_configs, info = planned_config_count(raw)
    except Exception as exc:  # noqa: BLE001
        return {
            "valid": True, "compiled": False, "errors": [f"compile failed: {type(exc).__name__}: {exc}"],
            "hard_errors": ["compile_failed"], "budget_ack_required": False, "within_budget": False,
        }
    sp = raw.get("spec") or {}
    res = sp.get("resources") or {}
    declared_max_exp = int(res.get("max_experiments") or 0)
    declared_max_backtests = int(res.get("max_total_backtests") or 0)
    declared_mem_mb = int(res.get("memory_budget_mb") or 0)
    if n_configs > MAX_BACKTEST_CONFIGS:
        hard_errors.append(f"planned configs {n_configs} exceeds hard cap {MAX_BACKTEST_CONFIGS}")
    if declared_max_exp > MAX_BACKTEST_CONFIGS:
        hard_errors.append(f"resources.max_experiments {declared_max_exp} exceeds hard cap {MAX_BACKTEST_CONFIGS}")
    if declared_max_backtests > MAX_BACKTEST_CONFIGS:
        hard_errors.append(f"resources.max_total_backtests {declared_max_backtests} exceeds hard cap {MAX_BACKTEST_CONFIGS}")
    if declared_mem_mb > MAX_MEMORY_MB:
        hard_errors.append(f"resources.memory_budget_mb {declared_mem_mb} exceeds hard cap {MAX_MEMORY_MB} MB")
    req_runtime: float | None = None
    if max_runtime_s is not None:
        try:
            req_runtime = float(max_runtime_s)
        except (TypeError, ValueError):
            hard_errors.append("max_runtime_s must be numeric")
        else:
            if req_runtime <= 0 or req_runtime > MAX_RUNTIME_SECONDS:
                hard_errors.append(f"requested max_runtime_s {req_runtime:g} outside allowed range (0, {MAX_RUNTIME_SECONDS}]")
    est = estimate_cost(raw, n_configs_override=n_configs)
    declared_mem_gb = (declared_mem_mb / 1024.0) if declared_mem_mb else 0.0
    est_mem_gb = max(float(est.get("estimated_memory_gb") or 0.0), declared_mem_gb)
    est["estimated_memory_gb"] = round(est_mem_gb, 2)
    within_budget = (
        n_configs <= MAX_BACKTEST_CONFIGS
        and float(est["estimated_runtime_minutes"]) <= float(BUDGET_DEFAULTS["max_runtime_minutes"])
        and est_mem_gb <= float(BUDGET_DEFAULTS["max_memory_gb"])
    )
    est["within_budget"] = within_budget
    est["budget_decision"] = "WITHIN_BUDGET" if within_budget else "EXCEEDS_BUDGET_REQUIRES_USER_DECISION"
    est["hard_caps"] = {
        "max_backtest_configs": MAX_BACKTEST_CONFIGS, "max_runtime_seconds": MAX_RUNTIME_SECONDS,
        "max_memory_mb": MAX_MEMORY_MB, "heavy_concurrency": 1,
    }
    if hard_errors:
        errors.extend(hard_errors)
    ok = not hard_errors and (within_budget or bool(budget_acknowledged))
    return {
        "valid": True,
        "compiled": not hard_errors,
        "errors": errors,
        "hard_errors": hard_errors,
        "n_configs": n_configs,
        "plan_hash": info.get("plan_hash"),
        "plan_info": info,
        "estimate": est,
        "within_budget": within_budget,
        "budget_acknowledged": bool(budget_acknowledged),
        "budget_ack_required": (not within_budget) and not bool(budget_acknowledged),
        "ok": ok,
        "max_runtime_s": req_runtime,
    }


__all__ = [
    "BUDGET_DEFAULTS", "MAX_BACKTEST_CONFIGS", "MAX_RUNTIME_SECONDS", "MAX_MEMORY_MB",
    "FACTOR_ALIASES", "resolve_factor", "build_research_spec", "spec_to_yaml",
    "parse_spec_input", "validate_spec_entry", "compile_spec_entry", "estimate_cost",
    "planned_config_count", "validate_research_job_spec",
]
