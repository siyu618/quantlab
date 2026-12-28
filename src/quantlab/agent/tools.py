"""Agent tool discovery: stable tool names, descriptions, CLI mapping and contracts.

An agent runtime can call ``quantlab tools list --json`` and
``quantlab tools describe <name> --json`` without reading source code.
"""

from __future__ import annotations

from typing import Any

TOOLS: list[dict[str, Any]] = [
    {
        "name": "quantlab.data_inspect",
        "category": "data",
        "description": "Summarize warehouse datasets, row counts, date ranges, partitions, gaps and data version (no raw OHLCV dump).",
        "cli": "uv run quantlab data inspect --json",
        "args": {"--json": "machine-readable envelope"},
        "returns": ["data_version", "datasets", "gaps", "warnings"],
        "json_contract": "phase4 envelope",
        "error_codes": ["E_DATA_UNAVAILABLE"],
    },
    {
        "name": "quantlab.data_coverage",
        "json_contract": "legacy_raw_json",
        "category": "data",
        "description": "Existing data coverage report (symbols, dates, missing partitions).",
        "cli": "uv run quantlab data coverage --report --json",
        "args": {"--report": "write report artifact", "--json": "envelope"},
        "returns": ["coverage", "artifacts"],
    },
    {
        "name": "quantlab.data_audit",
        "json_contract": "legacy_raw_json",
        "category": "data",
        "description": "Existing unified data audit of warehouse partitions.",
        "cli": "uv run quantlab data audit --json",
        "returns": ["audit", "gaps"],
    },
    {
        "name": "quantlab.factor_list",
        "json_contract": "legacy_raw_json",
        "category": "factor",
        "description": "List all registered factors with metadata, direction and availability.",
        "cli": "uv run quantlab factor list --json",
        "returns": ["factors"],
    },
    {
        "name": "quantlab.factor_describe",
        "category": "factor",
        "description": "Describe one factor: formula, window, implementation, coverage, known gaps/limitations.",
        "cli": "uv run quantlab factor describe --factor amount_mean_20 --json",
        "returns": ["factor_id", "description", "window", "implementation", "coverage", "limitations"],
    },
    {
        "name": "quantlab.factor_analyze",
        "json_contract": "legacy_raw_json",
        "category": "factor",
        "description": "Factor IC/RankIC/quantile/decay diagnostics through existing factor research analytics.",
        "cli": "uv run quantlab factor analyze --factor reversal_20 --start 2016-01-01 --end 2025-12-31 --json",
        "returns": ["ic", "rank_ic", "hac_t", "quantiles", "warnings"],
    },
    {
        "name": "quantlab.factor_compare",
        "json_contract": "legacy_raw_json",
        "category": "factor",
        "description": "Compare multiple factors (IC, decay, quantile spreads).",
        "cli": "uv run quantlab factor compare reversal_10 reversal_20 --json",
        "returns": ["comparison"],
    },
    {
        "name": "quantlab.research_spec_validate",
        "category": "research",
        "description": "Strictly validate a YAML/JSON research specification.",
        "cli": "uv run quantlab research validate --config configs/research/001_low_amount.yaml --json",
        "returns": ["valid", "errors", "plan_hash", "missing_fields"],
        "error_codes": ["E_INVALID_SPEC"],
    },
    {
        "name": "quantlab.research_register",
        "category": "research",
        "description": "Register an immutable research plan version (new version requires parent_version + change_reason).",
        "cli": "uv run quantlab research register --config configs/research/001_low_amount.yaml --json",
        "returns": ["research_id", "version", "plan_hash", "registered_at"],
        "error_codes": ["E_SPEC_IMMUTABLE", "E_SPEC_VERSION_CONFLICT"],
    },
    {
        "name": "quantlab.research_plan",
        "category": "research",
        "description": "Return the standard workflow DAG (steps, deps, gates, recoverability) for a registered study; dry-run.",
        "cli": "uv run quantlab research plan --id study_001_low_amount --json",
        "returns": ["order", "steps", "dependencies"],
    },
    {
        "name": "quantlab.research_run",
        "category": "research",
        "description": "Run a registered study: Research Spec V2 via generic compiler/executor, or legacy Phase 4 V1 workflow (supports --background/--dry-run).",
        "cli": "uv run quantlab research run --study-id study_001_low_amount --json",
        "args": {"--force": "invalidate step checkpoints", "--dry-run": "plan only", "--background": "detached resumable job"},
        "returns": ["run_id", "status", "steps", "metrics", "artifacts"],
        "error_codes": ["E_WORKFLOW_FAILED", "E_WORKFLOW_BUDGET_EXCEEDED"],
    },
    {
        "name": "quantlab.research_status",
        "category": "research",
        "description": "Run/step status for a study.",
        "cli": "uv run quantlab research status --id study_001_low_amount --json",
        "returns": ["status", "steps", "elapsed_seconds", "peak_memory_mb"],
    },
    {
        "name": "quantlab.research_resume",
        "category": "research",
        "description": "Resume a failed/interrupted study run reusing valid checkpoints.",
        "cli": "uv run quantlab research resume --id study_001_low_amount --json",
        "returns": ["run_id", "status", "steps"],
    },
    {
        "name": "quantlab.research_list",
        "category": "research",
        "description": "List studies (--scope study) or factor research runs (legacy default).",
        "cli": "uv run quantlab research list --scope study --json",
        "returns": ["studies"],
    },
    {
        "name": "quantlab.research_show",
        "category": "research",
        "description": "Show a study spec/status/artifacts or factor research run summary.",
        "cli": "uv run quantlab research show --id study_001_low_amount --json",
        "returns": ["study", "plan", "latest_run", "quality_gate", "review"],
    },
    {
        "name": "quantlab.research_compare",
        "category": "research",
        "description": "Compare two studies (plan diffs, conclusions, key metrics) or two factor runs.",
        "cli": "uv run quantlab research compare study_001_low_amount study_002_single_vs_multifactor --json",
        "returns": ["different_fields", "metrics", "conclusions"],
    },
    {
        "name": "quantlab.research_review",
        "category": "research",
        "description": "Record or inspect an independent review record (verdict SUPPORTED/REJECTED/INCONCLUSIVE).",
        "cli": "uv run quantlab research review --id study_001_low_amount --json",
        "returns": ["status", "verdict", "checklist"],
    },
    {
        "name": "quantlab.research_report",
        "category": "research",
        "description": "Generate self-contained offline 26-section HTML/Markdown/JSON research report.",
        "cli": "uv run quantlab research report --study-id study_001_low_amount --json",
        "returns": ["artifacts", "sections"],
    },
    {
        "name": "quantlab.research_reproduce",
        "category": "research",
        "description": "Reproduce a prior study/run with recorded config/data version and compare metrics.",
        "cli": "uv run quantlab research reproduce --id study_001_low_amount --json",
        "returns": ["run_id", "match", "metrics_diff"],
    },
    {
        "name": "quantlab.benchmark_audit",
        "category": "benchmark",
        "description": "Run benchmark system/audit (theoretical EW independent cross-validation, tradable EW, indices, random, style-matched, cash) and anomaly checks.",
        "cli": "uv run quantlab benchmark audit --json",
        "args": {"--run-id": "audit one backtest artifact", "--scope": "phase35|benchmarks"},
        "returns": ["benchmark_system", "audit_results", "cross_validation", "warnings"],
        "error_codes": ["E_BENCHMARK_INVALID"],
    },
    {
        "name": "quantlab.research_compile",
        "category": "research",
        "description": "Compile a Research Spec V2 YAML/JSON (or registered V2 id) into a typed DAG execution plan with cache keys and parameter-binding trace (dry-run).",
        "cli": "uv run quantlab research compile --config configs/research/v2/example_low_vol.yaml --json",
        "returns": ["plan_hash", "spec_hash", "stages", "experiment_plan", "parameter_bindings", "plan"],
        "error_codes": ["E_INVALID_SPEC", "UNSUPPORTED_CAPABILITY", "E_DATA_VERSION_MISMATCH", "E_WORKFLOW_BUDGET_EXCEEDED"],
    },
    {
        "name": "quantlab.research_explain",
        "category": "research",
        "description": "Explain the compiled plan: stages, data deps, experiments, DAG nodes/cache keys, and config-field -> operator binding trace.",
        "cli": "uv run quantlab research explain --config configs/research/v2/example_low_vol.yaml --json",
        "returns": ["explanation", "plan"],
    },
    {
        "name": "quantlab.research_examples",
        "category": "research",
        "description": "List executable Research Spec V2 example configs under configs/research/v2.",
        "cli": "uv run quantlab research examples --json",
        "returns": ["examples"],
    },
    {
        "name": "quantlab.capabilities",
        "category": "research",
        "description": "Show what the platform/data can currently do: usable operators by category, unavailable operators with reasons, fields, benchmarks, data gaps.",
        "cli": "uv run quantlab capabilities --json",
        "returns": ["metrics", "operators_by_category", "unavailable_operators", "fields", "supported_benchmarks", "data_gaps"],
    },
    {
        "name": "quantlab.operator_list",
        "category": "operator",
        "description": "List unified operator registry entries with category/availability/reason.",
        "cli": "uv run quantlab operator list --json",
        "returns": ["operators", "metrics"],
    },
    {
        "name": "quantlab.operator_describe",
        "category": "operator",
        "description": "Describe one operator (inputs/outputs, params schema, deps, cache policy, resource estimate, reproducibility, examples, availability).",
        "cli": "uv run quantlab operator describe rolling_std --json",
        "returns": ["operator"],
    },
    {
        "name": "quantlab.operator_search",
        "category": "operator",
        "description": "Search operators by name/category/description.",
        "cli": "uv run quantlab operator search rolling --json",
        "returns": ["operators"],
    },
    {
        "name": "quantlab.operator_examples",
        "category": "operator",
        "description": "Show operator usage examples.",
        "cli": "uv run quantlab operator examples rolling_std --json",
        "returns": ["examples"],
    },
    {
        "name": "quantlab.artifact_list",
        "category": "artifact",
        "description": "List content-addressed artifacts with kind, content hash, producer operator+version, inputs, data version, code fingerprint.",
        "cli": "uv run quantlab artifact list --json",
        "returns": ["artifacts_list", "metrics"],
    },
    {
        "name": "quantlab.artifact_show",
        "category": "artifact",
        "description": "Show one artifact record and its verification status (OK/MISSING/CORRUPTED).",
        "cli": "uv run quantlab artifact show --id <artifact_id> --json",
        "returns": ["artifact", "verification"],
    },
    {
        "name": "quantlab.artifact_lineage",
        "category": "artifact",
        "description": "Show artifact lineage graph (inputs -> artifact).",
        "cli": "uv run quantlab artifact lineage --id <artifact_id> --json",
        "returns": ["lineage"],
    },
    {
        "name": "quantlab.artifact_verify",
        "category": "artifact",
        "description": "Verify all recorded artifacts; detect missing/corrupted files.",
        "cli": "uv run quantlab artifact verify --json",
        "returns": ["missing", "corrupted", "metrics"],
    },
    {
        "name": "quantlab.memory_search",
        "category": "memory",
        "description": "Search research memory (FTS5 + Chinese substring) for prior studies, failures, biases and relations.",
        "cli": "uv run quantlab memory search --query '低成交额 独立 Alpha' --json",
        "returns": ["results", "n_results"],
    },
    {
        "name": "quantlab.memory_show",
        "category": "memory",
        "description": "Show a full memory item with relations and artifact references.",
        "cli": "uv run quantlab memory show --id 1 --json",
        "returns": ["item"],
    },
    {
        "name": "quantlab.memory_list",
        "category": "memory",
        "description": "List memory items (filters: kind).",
        "cli": "uv run quantlab memory list --json",
        "returns": ["items"],
    },
    {
        "name": "quantlab.memory_import",
        "category": "memory",
        "description": "Idempotently import Phase 2–3.5 key experiments into memory.",
        "cli": "uv run quantlab memory import --json",
        "returns": ["imported", "already_present", "total_memory_items"],
    },
    {
        "name": "quantlab.memory_duplicates",
        "category": "memory",
        "description": "Check duplicate research risk for a question/factors and surface prior failures.",
        "cli": "uv run quantlab memory duplicates --question '20日反转' --json",
        "returns": ["duplicate_check", "metrics"],
    },
    {
        "name": "quantlab.shadow_generate",
        "category": "shadow",
        "description": "Generate write-once next-trading-day shadow predictions from latest legal closed data.",
        "cli": "uv run quantlab shadow generate --json",
        "returns": ["predictions", "classification", "true_prospective_count"],
    },
    {
        "name": "quantlab.shadow_evaluate",
        "category": "shadow",
        "description": "Evaluate matured shadow predictions against realized execution/returns (TRUE_PROSPECTIVE/BACKFILLED/MISSED/INVALID).",
        "cli": "uv run quantlab shadow evaluate --json",
        "returns": ["evaluations", "counts", "true_prospective_count"],
    },
    {
        "name": "quantlab.shadow_status",
        "category": "shadow",
        "description": "Shadow ledger status and true prospective record count.",
        "cli": "uv run quantlab shadow status --json",
        "returns": ["counts", "true_prospective_count", "latest"],
    },
    {
        "name": "quantlab.shadow_report",
        "category": "shadow",
        "description": "Generate shadow forward-validation report.",
        "cli": "uv run quantlab shadow report --json",
        "returns": ["artifacts", "summary"],
    },
    {
        "name": "quantlab.tools_list",
        "category": "tools",
        "description": "List all agent-callable tools with CLI mapping and output contracts.",
        "cli": "uv run quantlab tools list --json",
        "returns": ["tools"],
    },
    {
        "name": "quantlab.tools_describe",
        "category": "tools",
        "description": "Describe one tool (args, returns, error codes, examples).",
        "cli": "uv run quantlab tools describe quantlab.research_run --json",
        "returns": ["tool"],
    },
]

_BY_NAME = {t["name"]: t for t in TOOLS}


def list_tools(category: str | None = None) -> list[dict[str, Any]]:
    if category:
        return [t for t in TOOLS if t["category"] == category]
    return list(TOOLS)


def describe_tool(name: str) -> dict[str, Any]:
    if name in _BY_NAME:
        return _BY_NAME[name]
    # allow short suffix (e.g. research_run)
    for t in TOOLS:
        if t["name"].endswith(name) or t["name"].split(".", 1)[-1] == name:
            return t
    raise KeyError(f"unknown tool: {name}")
