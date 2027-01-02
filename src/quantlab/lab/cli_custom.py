"""Phase 8.4.2 CLI commands: custom factor SDK, validation, execution control.

Attached to the existing CLI (factor app extensions + `research workspace` and
`research execution` groups) from ``quantlab.lab.cli.attach_lab_cli``.
All commands support ``--help`` and ``--json`` with the shared Phase 4 envelope.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer

from quantlab.agent import envelope as env
from quantlab.lab.cli import _ERROR_NEXT_ACTIONS, _ok, _split, _store

_EXTRA_NEXT_ACTIONS: dict[str, list[str]] = {
    "E_APPROVAL_REQUIRED": [
        "uv run quantlab research execution approve --research-id <rid> --factor-id <fid> --version <ver> --approver <name> --review-hash <hash> --json",
        "uv run quantlab research execution backends --json",
    ],
    "E_BACKEND_UNAVAILABLE": [
        "uv run quantlab research execution backends --json",
        "uv run quantlab factor run --research-id <rid> --factor-id <fid> --backend trusted_subprocess --json  # reviewed/approved code only",
    ],
    "E_FACTOR_NOT_FOUND": ["uv run quantlab factor init --research-id <rid> --factor-id <fid> --json"],
    "E_FACTOR_NOT_REGISTERED": ["uv run quantlab factor register --research-id <rid> --factor-id <fid> --json"],
    "E_FACTOR_VERSION_CONFLICT": [
        "bump factor_version in metadata.yaml",
        "uv run quantlab factor register --research-id <rid> --factor-id <fid> --json",
        "uv run quantlab factor diff --research-id <rid> --factor-id <fid> --from-version <old> --to-version <new> --json",
    ],
    "E_FACTOR_VERSION_MISMATCH": [
        "uv run quantlab factor register --research-id <rid> --factor-id <fid> --json",
        "uv run quantlab factor diff --research-id <rid> --factor-id <fid> --from-version <old> --to-version <new> --json",
    ],
    "E_EXECUTION_BUSY": ["uv run quantlab research execution list --json", "uv run quantlab research execution cancel --run-id <execution_id> --json"],
    "E_FACTOR_EXECUTION_FAILED": ["uv run quantlab research execution status --run-id <execution_id> --json"],
    "E_APPROVAL_INVALID": ["--approver and --review-hash/--review-file are required; Agent-generated code is never auto-approved"],
    "E_WORKSPACE_NOT_FOUND": ["uv run quantlab research workspace create --research-id <rid> --json"],
    "E_FACTOR_NOT_VALIDATED": [
        "uv run quantlab factor validate --research-id <rid> --factor-id <fid> --start <start> --end <end> --json",
        "fix FAIL checks, bump factor_version, re-register, re-approve",
    ],
    "E_FACTOR_VALUES_NOT_FOUND": [
        "uv run quantlab factor run --research-id <rid> --factor-id <fid> --start <start> --end <end> --json",
        "uv run quantlab factor inspect --research-id <rid> --factor-id <fid> --json",
    ],
    "E_EXTERNAL_FACTOR_PROVENANCE": [
        "re-run the recorded factor run/validation; frozen factor values/validation evidence must not be modified",
        "uv run quantlab factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id> --json",
    ],
    "E_EXTERNAL_FACTOR_COVERAGE": [
        "run the factor over a period covering the backtest window (`quantlab factor run ... --start <s> --end <e>`)",
        "use the same data_version as the current warehouse",
    ],
    "E_EXTERNAL_FACTOR_ALIGNMENT": [
        "re-run the factor with the current data_version/panel; symbol/date grids must match the warehouse panel",
    ],
    "E_INVALID_EXTERNAL_FACTOR": ["check the external_factor feature lineage fields in the spec YAML"],
    "E_FACTOR_EXISTS": [
        "uv run quantlab factor inspect --research-id <rid> --factor-id <fid> --json",
        "re-run factor init with --force to overwrite working files (registered versions are never overwritten)",
    ],
    "E_EXECUTION_NOT_FOUND": ["uv run quantlab research execution list --json"],
    "E_FACTOR_CONTENT_MISMATCH": [
        "uv run quantlab factor restore --research-id <rid> --factor-id <fid> --version <ver> --json",
        "or bump factor_version, register a new snapshot and re-approve",
    ],
    "E_FACTOR_VERSION_NOT_FOUND": ["uv run quantlab factor versions --research-id <rid> --factor-id <fid> --json"],
    "E_FACTOR_TEST_FAILED": [
        "uv run quantlab research execution status --run-id <execution_id> --json",
        "fix the failing workspace tests/smoke execution, bump factor_version, re-register and re-approve",
    ],
    "E_FACTOR_RUN_NOT_FOUND": [
        "uv run quantlab factor run --research-id <rid> --factor-id <fid> --start <start> --end <end> --json",
    ],
    "E_INVALID_BACKEND": ["uv run quantlab research execution backends --json"],
}
_ERROR_NEXT_ACTIONS.update(_EXTRA_NEXT_ACTIONS)


def _fail(
    exc: Exception,
    *,
    as_json: bool,
    next_actions: list[str] | None = None,
    data_version: str | None = None,
) -> None:
    code = getattr(exc, "code", None) or "E_INVALID_INPUT"
    detail = getattr(exc, "detail", None)
    actions = next_actions or _ERROR_NEXT_ACTIONS.get(str(code)) or [
        "uv run quantlab factor inspect --research-id <rid> --factor-id <fid> --json",
        "uv run quantlab --help",
    ]
    payload = env.fail(str(code), str(exc), detail=detail, next_actions=actions)
    payload["run_id"] = None
    payload["data_version"] = data_version
    env.emit(payload, as_json=as_json)


def _limits_from(timeout_seconds: int | None, memory_mb: int | None, cpu_cores: int | None, max_output_bytes: int | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if timeout_seconds is not None:
        out["timeout_seconds"] = int(timeout_seconds)
    if memory_mb is not None:
        out["memory_mb"] = int(memory_mb)
    if cpu_cores is not None:
        out["cpu_cores"] = int(cpu_cores)
    if max_output_bytes is not None:
        out["max_output_bytes"] = int(max_output_bytes)
    return out


def _parse_json_option(value: str | None, name: str) -> dict[str, Any]:
    if value is None or not str(value).strip():
        return {}
    try:
        parsed = json.loads(value)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"{name} must be valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{name} must be a JSON object")
    return parsed


def register_custom_commands(factor_app: typer.Typer, research_app: typer.Typer) -> None:
    # ------------------------------------------------------------------ factor
    @factor_app.command("init")
    def factor_init_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id", help="Research workspace id."),
        factor_id: str = typer.Option(..., "--factor-id", help="Custom factor id (lowercase letters/digits/underscore)."),
        definition_type: str = typer.Option("python", "--definition-type", help="python | expression"),
        name: str | None = typer.Option(None, "--name"),
        description: str | None = typer.Option(None, "--description"),
        formula: str | None = typer.Option(None, "--formula", "--mathematical-definition", help="Exact mathematical definition."),
        required_fields: str | None = typer.Option(None, "--required-fields", help="Comma-separated declared input fields (e.g. daily_return,amount)."),
        lookback: int = typer.Option(1, "--lookback", help="Trailing trading-day lookback in days."),
        frequency: str = typer.Option("daily", "--frequency", help="Only daily is supported (others are explicitly UNAVAILABLE)."),
        parameters: str | None = typer.Option(None, "--parameters", help="JSON object of default parameters."),
        direction: str = typer.Option("higher_is_better", "--direction", help="higher_is_better | lower_is_better | two_sided"),
        source_type: str = typer.Option("AGENT_GENERATED", "--source-type", help="AGENT_GENERATED | USER_DEFINED | EXPRESSION | PAPER_REPRODUCTION"),
        source_reference: str = typer.Option("", "--source-reference", help="Generation source reference (prompt/agent/conversation id)."),
        author_type: str = typer.Option("agent", "--author-type", help="agent | human | platform"),
        hypothesis: str = typer.Option("", "--hypothesis"),
        version: str = typer.Option("1.0.0", "--version"),
        expression: str | None = typer.Option(None, "--expression", help="Declarative expression (definition-type expression)."),
        force: bool = typer.Option(False, "--force", help="Overwrite working files (registered versions/runs are never overwritten)."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Initialize a generic custom factor in the isolated research workspace (SDK template + metadata)."""
        from quantlab.lab.custom_factor_tools import init_factor

        try:
            res = init_factor(
                _store(ctx), research_id, factor_id, definition_type=definition_type, name=name,
                description=description, formula=formula, required_fields=_split(required_fields),
                lookback=lookback, frequency=frequency, parameters=_parse_json_option(parameters, "--parameters"),
                direction=direction, source_type=source_type, source_reference=source_reference,
                author_type=author_type, hypothesis=hypothesis, version=version, expression=expression, force=force,
            )
            payload = _ok(
                f"factor init: {factor_id} ({definition_type}) in research {research_id}",
                run_id=f"{factor_id}@{res['factor_version']}",
                data_version=None,
                metrics={"definition_type": definition_type, "lookback": lookback, "n_created_files": len(res["created_files"])},
                artifacts={"factor_dir": res["factor_dir"], "metadata": str(Path(res["factor_dir"]) / "metadata.yaml")},
                warnings=[res["warning"]],
                next_actions=res["next_actions"],
                factor=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("register")
    def factor_register_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        version: str | None = typer.Option(None, "--version", help="Override factor_version for this snapshot."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Snapshot working factor files as an immutable registered version (content hashed)."""
        from quantlab.lab.custom_factor_tools import register

        try:
            res = register(_store(ctx), research_id, factor_id, version=version)
            payload = _ok(
                f"factor register: {factor_id}@{res['factor_version']} created={res['created']} content_hash={res['content_hash'][:12]}",
                run_id=f"{factor_id}@{res['factor_version']}",
                data_version=None,
                metrics={"created": res["created"], "lifecycle_status": res["lifecycle_status"]},
                artifacts={"version_dir": res["version_dir"]},
                warnings=[] if res["created"] else ["version already existed with identical content (idempotent)"],
                next_actions=res["next_actions"],
                factor=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("test")
    def factor_test_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        version: str | None = typer.Option(None, "--version"),
        backend: str = typer.Option("auto", "--backend", help="auto | trusted_subprocess | isolated_container"),
        timeout_seconds: int | None = typer.Option(None, "--timeout", help="Wall timeout seconds (default 900)"),
        memory_mb: int | None = typer.Option(None, "--memory-mb", help="Memory limit MB (default 8192)"),
        cpu_cores: int | None = typer.Option(None, "--cpu-cores"),
        max_output_bytes: int | None = typer.Option(None, "--max-output-bytes"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Run static checks + (after explicit approval) the workspace tests and a smoke compute."""
        from quantlab.lab.custom_factor_tools import run_factor_test

        try:
            limits = _limits_from(timeout_seconds, memory_mb, cpu_cores, max_output_bytes)
            res = run_factor_test(
                _store(ctx), research_id, factor_id, version=version, backend=backend,
                limits=limits or None,
            )
            status = res.get("status")
            if status == "PASS":
                payload = _ok(
                    f"factor test PASS: {factor_id}@{res['factor_version']}",
                    run_id=f"{factor_id}@{res['factor_version']}",
                    data_version=None,
                    metrics={"static_checks": len(res.get("static_checks") or []), "executions": len(res.get("executions") or [])},
                    warnings=[res.get("warning")] if res.get("warning") else [],
                    next_actions=res.get("next_actions") or [],
                    factor_test=res,
                )
                env.emit(payload, as_json=as_json)
                return
            code = (
                "E_FACTOR_CONTENT_MISMATCH" if status == "CONTENT_MISMATCH"
                else "E_APPROVAL_REQUIRED" if status == "APPROVAL_REQUIRED"
                else "E_BACKEND_UNAVAILABLE" if status == "UNAVAILABLE"
                else "E_FACTOR_TEST_FAILED"
            )
            payload = env.fail(
                code,
                res.get("reason") or f"factor test status={status}",
                detail=res,
                next_actions=res.get("next_actions") or _ERROR_NEXT_ACTIONS.get(code),
            )
            payload["run_id"] = f"{factor_id}@{res.get('factor_version')}"
            payload["data_version"] = None
            payload["factor_test"] = res
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("run")
    def factor_run_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        version: str | None = typer.Option(None, "--version"),
        start: str = typer.Option("2016-01-01", "--start"),
        end: str = typer.Option("2025-12-31", "--end"),
        horizon: int = typer.Option(5, "--horizon"),
        decay_horizons: str = typer.Option("1,2,5,10,20", "--decay-horizons", help="Comma-separated horizons; 'none' disables."),
        quantiles: int = typer.Option(5, "--quantiles"),
        frequency: str = typer.Option("weekly", "--frequency", help="daily | weekly | monthly"),
        top_n: int = typer.Option(30, "--top-n"),
        direction: str = typer.Option("ascending", "--direction"),
        min_names: int = typer.Option(30, "--min-names"),
        warmup_days: int = typer.Option(400, "--warmup-days"),
        backend: str = typer.Option("auto", "--backend"),
        timeout_seconds: int | None = typer.Option(None, "--timeout"),
        memory_mb: int | None = typer.Option(None, "--memory-mb"),
        cpu_cores: int | None = typer.Option(None, "--cpu-cores"),
        max_output_bytes: int | None = typer.Option(None, "--max-output-bytes"),
        save_values: bool = typer.Option(True, "--save-values/--no-save-values", help="Persist factor values parquet for reproduction."),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write full result JSON to path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Evaluate a registered custom factor (declarative or approved Python) on the PIT panel.

        Example: quantlab factor run --research-id my_study --factor-id my_factor --start 2024-01-01 --end 2024-12-31 --json
        """
        from quantlab.lab.custom_factor_tools import run_custom_factor
        from quantlab.lab.research_execution import ExecutionError

        try:
            horizons = None if str(decay_horizons).strip().lower() in ("none", "") else [int(x) for x in _split(decay_horizons)]
            res = run_custom_factor(
                _store(ctx), research_id, factor_id, version=version, start=start, end=end,
                horizon=horizon, decay_horizons=horizons, quantiles=quantiles, frequency=frequency,
                top_n=top_n, direction=direction, min_names=min_names, warmup_days=warmup_days,
                backend=backend, limits=_limits_from(timeout_seconds, memory_mb, cpu_cores, max_output_bytes) or None,
                save_values=save_values, output_path=output,
            )
            primary = res.get("primary_ic") or {}
            rank_ic = primary.get("rank_ic") or {} if isinstance(primary, dict) else {}
            payload = _ok(
                f"factor run {factor_id}@{res.get('factor_version')}: mean_rank_ic={rank_ic.get('mean_rank_ic')} hac_t={rank_ic.get('hac_t')} n_dates={rank_ic.get('n_dates')} experiment={res.get('experiment_id')}",
                run_id=res.get("run_id"),
                data_version=res.get("data_version"),
                metrics={
                    "mean_rank_ic": rank_ic.get("mean_rank_ic"),
                    "hac_t": rank_ic.get("hac_t"),
                    "icir_weekly": rank_ic.get("icir_weekly"),
                    "n_dates": rank_ic.get("n_dates"),
                    "coverage_ratio": (res.get("coverage") or {}).get("coverage_ratio"),
                    "mean_one_way_turnover": (res.get("turnover") or {}).get("mean_one_way_turnover"),
                    "lifecycle_updated_to_researched": res.get("lifecycle_updated_to_researched"),
                    "elapsed_seconds": res.get("elapsed_seconds"),
                },
                artifacts=res.get("artifacts") or {},
                warnings=res.get("warnings") or [],
                next_actions=res.get("next_actions") or [],
                factor_run=res,
            )
            env.emit(payload, as_json=as_json)
        except ExecutionError as exc:
            actions = (exc.detail or {}).get("next_actions") if isinstance(exc.detail, dict) else None
            _fail(exc, as_json=as_json, next_actions=actions)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("inspect")
    def factor_inspect_cmd(
        ctx: typer.Context,
        factor_id: str = typer.Option(..., "--factor-id"),
        research_id: str | None = typer.Option(None, "--research-id"),
        version: str | None = typer.Option(None, "--version"),
        correlate: bool = typer.Option(False, "--correlate", help="Reserved flag; stored validation correlations are shown."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Asset query: definition, code versions, formula, experiments, IC/RankIC, validation, reproduction, lifecycle."""
        from quantlab.lab.custom_factor import FactorAssetError, find_factor_assets, inspect_factor

        try:
            store = _store(ctx)
            rid = research_id
            if not rid:
                assets = find_factor_assets(store, factor_id=factor_id)
                rids = sorted({str(a.get("research_id")) for a in assets})
                if not rids:
                    raise FactorAssetError(
                        f"custom factor {factor_id!r} not found in any research workspace", code="E_FACTOR_NOT_REGISTERED"
                    )
                if len(rids) > 1:
                    raise FactorAssetError(
                        f"factor {factor_id!r} exists in multiple research workspaces: {rids}; pass --research-id",
                        code="E_INVALID_INPUT",
                    )
                rid = rids[0]
            res = inspect_factor(store, rid, factor_id, version=version, correlate=correlate)
            vrec = res["version"]
            payload = _ok(
                f"factor inspect: {factor_id}@{vrec.get('factor_version')} lifecycle={vrec.get('lifecycle_status')} validation={vrec.get('validation_status')}",
                run_id=f"{factor_id}@{vrec.get('factor_version')}",
                data_version=(res.get("latest_metrics") or {}).get("data_version") if isinstance(res.get("latest_metrics"), dict) else None,
                metrics={
                    "n_versions": len(res["versions"]),
                    "n_runs": len(res.get("runs") or []),
                    "n_experiments": len(res.get("experiments") or []),
                    "source_type": vrec.get("source_type"),
                    "definition_type": vrec.get("definition_type"),
                    "lifecycle_status": vrec.get("lifecycle_status"),
                    "validation_status": vrec.get("validation_status"),
                },
                warnings=[]
                if res.get("working_files_match_registered_version")
                else [f"working files differ from registered version: {res.get('working_files_mismatch_reason')}"],
                next_actions=[
                    f"uv run quantlab factor validate --research-id {rid} --factor-id {factor_id} --json",
                    f"uv run quantlab factor run --research-id {rid} --factor-id {factor_id} --start <start> --end <end> --json",
                ],
                factor=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("versions")
    def factor_versions_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """List registered versions (content/code hashes, lifecycle, validation) of a custom factor."""
        from quantlab.lab.custom_factor_tools import versions as list_versions_cmd

        try:
            res = list_versions_cmd(_store(ctx), research_id, factor_id)
            payload = _ok(
                f"factor versions: {factor_id} has {res['n_versions']} version(s)",
                run_id=factor_id,
                data_version=None,
                metrics={"n_versions": res["n_versions"]},
                artifacts={},
                warnings=[],
                next_actions=[
                    f"uv run quantlab factor diff --research-id {research_id} --factor-id {factor_id} --from-version <a> --to-version <b> --json",
                    f"uv run quantlab factor inspect --research-id {research_id} --factor-id {factor_id} --json",
                ],
                factor=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("diff")
    def factor_diff_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        from_version: str = typer.Option(..., "--from-version"),
        to_version: str = typer.Option(..., "--to-version"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Structured code + metadata diff between two registered factor versions."""
        from quantlab.lab.custom_factor_tools import factor_diff

        try:
            res = factor_diff(_store(ctx), research_id, factor_id, from_version, to_version)
            payload = _ok(
                f"factor diff {factor_id}: {from_version} -> {to_version} code_changed={res['code_changed']} changed_fields={list(res['metadata_field_diffs'])}",
                run_id=f"{factor_id}@{to_version}",
                data_version=None,
                metrics={"code_diff_lines": res["code_diff_lines"], "n_metadata_field_diffs": len(res["metadata_field_diffs"])},
                artifacts={},
                warnings=[],
                next_actions=[f"uv run quantlab factor versions --research-id {research_id} --factor-id {factor_id} --json"],
                diff=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("restore")
    def factor_restore_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        version: str = typer.Option(..., "--version"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Restore working factor files from a registered version (versions/runs/experiments untouched)."""
        from quantlab.lab.custom_factor import restore_version

        try:
            res = restore_version(_store(ctx), research_id, factor_id, version)
            payload = _ok(
                f"factor restore: {factor_id} working files restored from {version}",
                run_id=f"{factor_id}@{version}",
                data_version=None,
                metrics={"restored_files": len(res["restored_files"])},
                artifacts={},
                warnings=["registered versions, runs and completed experiments were not modified"],
                next_actions=[f"uv run quantlab factor inspect --research-id {research_id} --factor-id {factor_id} --json"],
                restore=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @factor_app.command("reproduce")
    def factor_reproduce_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        run_id: str | None = typer.Option(None, "--run-id", help="Experiment/run id (default: latest run)."),
        version: str | None = typer.Option(None, "--version"),
        backend: str = typer.Option("auto", "--backend"),
        timeout_seconds: int | None = typer.Option(None, "--timeout"),
        memory_mb: int | None = typer.Option(None, "--memory-mb"),
        cpu_cores: int | None = typer.Option(None, "--cpu-cores"),
        max_output_bytes: int | None = typer.Option(None, "--max-output-bytes"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Recompute a recorded custom-factor run and classify IDENTICAL / NUMERICALLY_EQUIVALENT / DIFFERENT."""
        from quantlab.lab.custom_factor_tools import reproduce_factor
        from quantlab.lab.research_execution import ExecutionError

        try:
            res = reproduce_factor(
                _store(ctx), research_id, factor_id, run_id=run_id, version=version, backend=backend,
                limits=_limits_from(timeout_seconds, memory_mb, cpu_cores, max_output_bytes) or None,
            )
            payload = _ok(
                f"factor reproduce: {factor_id}@{res['factor_version']} run={res.get('run_id')} classification={res['classification']}",
                run_id=res.get("run_id"),
                data_version=res.get("data_version_reproduced"),
                metrics={
                    "classification": res["classification"],
                    "identical": res["identical"],
                    "metrics_max_abs_diff": res.get("metrics_max_abs_diff"),
                    "values_max_abs_diff": (res.get("values_comparison") or {}).get("max_abs_diff"),
                },
                artifacts={"reproduction": res.get("reproduction_artifact")},
                warnings=res.get("warnings") or [],
                next_actions=res.get("next_actions") or [],
                reproduction=res,
            )
            if res["classification"] == "DIFFERENT":
                payload["warnings"] = [*(payload.get("warnings") or []), "reproduction DIFFERENT: recomputation does not match recorded values/metrics"]
            env.emit(payload, as_json=as_json)
        except ExecutionError as exc:
            actions = (exc.detail or {}).get("next_actions") if isinstance(exc.detail, dict) else None
            _fail(exc, as_json=as_json, next_actions=actions)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    # ------------------------------------------------------- research workspace
    ws_app = typer.Typer(help="Research workspace create/inspect (isolated artifacts/research/<id>/).", no_args_is_help=True)
    research_app.add_typer(ws_app, name="workspace")

    @ws_app.command("create")
    def research_workspace_create_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        question: str | None = typer.Option(None, "--question"),
        hypothesis: str | None = typer.Option(None, "--hypothesis"),
        stage: str = typer.Option("EXPLORATORY", "--research-stage"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Create/reuse an isolated research workspace with factor SDK layout + plan.json."""
        from quantlab.lab.custom_factor_tools import create_workspace

        try:
            res = create_workspace(_store(ctx), research_id, question=question, hypothesis=hypothesis, research_stage=stage)
            payload = _ok(
                f"research workspace ready: {research_id} at {res['workspace_dir']}",
                run_id=research_id,
                data_version=(res.get("manifest") or {}).get("data_version"),
                metrics={"n_factors": len(res.get("layout") or [])},
                artifacts={"workspace_dir": res["workspace_dir"], "manifest": str(Path(res["workspace_dir"]) / "manifest.json")},
                warnings=[res["note"]],
                next_actions=[
                    f"uv run quantlab factor init --research-id {research_id} --factor-id <fid> --definition-type python --required-fields daily_return,amount --lookback 20 --json"
                ],
                workspace=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @ws_app.command("inspect")
    def research_workspace_inspect_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Inspect workspace manifest, plan, factors, experiments and executions (read-only)."""
        from quantlab.lab.custom_factor_tools import inspect_workspace

        try:
            res = inspect_workspace(_store(ctx), research_id)
            payload = _ok(
                f"research workspace {research_id}: {len(res['factors'])} factor(s), {len(res['experiments'])} experiment(s), {len(res['executions'])} execution(s)",
                run_id=research_id,
                data_version=(res.get("manifest") or {}).get("data_version"),
                metrics={"n_factors": len(res["factors"]), "n_experiments": len(res["experiments"]), "n_executions": len(res["executions"])},
                artifacts={"workspace_dir": res["workspace_dir"]},
                warnings=["directory isolation only; NOT an OS sandbox"],
                next_actions=[f"uv run quantlab research workspace create --research-id {research_id} --json"],
                workspace=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    # ------------------------------------------------------- research execution
    ex_app = typer.Typer(help="Controlled research execution: backends, explicit approval, status/cancel.", no_args_is_help=True)
    research_app.add_typer(ex_app, name="execution")

    @ex_app.command("backends")
    def research_execution_backends_cmd(
        ctx: typer.Context,
        refresh: bool = typer.Option(False, "--refresh", help="Force a fresh live probe of Docker/Podman."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Show execution backend availability (live probe evidence) and resource limits."""
        from quantlab.lab.research_execution import backend_status

        try:
            st = backend_status(force=refresh)
            cb = st["backends"]["isolated_container"]
            payload = _ok(
                f"execution backends: trusted_subprocess=available (NOT OS sandbox, approval required); isolated_container={'available' if cb['available'] else 'UNAVAILABLE'} ({cb.get('reason') or 'runtime verified'})",
                run_id="execution_backends",
                data_version=None,
                metrics={"trusted_subprocess_available": True, "isolated_container_available": cb["available"], "container_runtime": cb.get("runtime")},
                artifacts={},
                warnings=[st["honesty_note"]],
                next_actions=(
                    list(cb.get("install_instructions") or [])
                    if not cb["available"]
                    else ["uv run quantlab research execution approve --research-id <rid> --factor-id <fid> --version <ver> --approver <name> --review-hash <hash> --json"]
                ),
                backends=st,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @ex_app.command("approve")
    def research_execution_approve_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        factor_id: str = typer.Option(..., "--factor-id"),
        version: str | None = typer.Option(None, "--version"),
        approver: str = typer.Option(..., "--approver", help="Explicit reviewer/coordinator name (never auto-filled)."),
        review_hash: str | None = typer.Option(None, "--review-hash", help="Hash of the reviewed artifact/diff."),
        review_file: Path | None = typer.Option(None, "--review-file", help="Review document/file (sha256 recorded)."),
        notes: str = typer.Option("", "--notes"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Record explicit review approval bound to exact code/metadata/aux file content hashes.

        Agent-generated code is never auto-approved. Approval is required for Python code on
        every backend in this phase (fail-closed: even a verified container backend requires
        approval); the trusted backend is NOT an OS sandbox.
        """
        from quantlab.lab.research_execution import record_approval

        try:
            res = record_approval(
                _store(ctx), research_id=research_id, factor_id=factor_id, version=version,
                approver=approver, review_hash=review_hash, review_file=review_file, notes=notes,
            )
            payload = _ok(
                f"review approval recorded: {factor_id}@{res['factor_version']} code_hash={res['code_hash'][:12]} approver={res['approver']}",
                run_id=f"{factor_id}@{res['factor_version']}",
                data_version=None,
                metrics={"approved": True, "scope": res["scope"]},
                artifacts={"approval_id": res["approval_id"]},
                warnings=[res["warning"]],
                next_actions=[
                    f"uv run quantlab factor test --research-id {research_id} --factor-id {factor_id} --version {res['factor_version']} --json",
                    f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {res['factor_version']} --json",
                ],
                approval=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @ex_app.command("list")
    def research_execution_list_cmd(
        ctx: typer.Context,
        research_id: str | None = typer.Option(None, "--research-id"),
        limit: int = typer.Option(50, "--limit"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """List recorded executions and explicit approvals."""
        from quantlab.lab.research_execution import list_executions

        try:
            res = list_executions(_store(ctx), research_id=research_id, limit=limit)
            payload = _ok(
                f"executions: {res['n']} recorded, {len(res['approvals'])} approval record(s)",
                run_id="execution_list",
                data_version=None,
                metrics={"n_executions": res["n"], "n_approvals": len(res["approvals"])},
                artifacts={},
                warnings=[],
                next_actions=["uv run quantlab research execution status --run-id <execution_id> --json"],
                executions=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @ex_app.command("status")
    def research_execution_status_cmd(
        ctx: typer.Context,
        run_id: str | None = typer.Option(None, "--run-id", help="Execution id (exec_...); omit to list."),
        research_id: str | None = typer.Option(None, "--research-id"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Full execution record (backend, approval, resource limits/observed, stdout/stderr) or compact list."""
        from quantlab.lab.research_execution import execution_status, list_executions

        try:
            store = _store(ctx)
            if run_id:
                rec = execution_status(store, run_id, research_id=research_id)
                payload = _ok(
                    f"execution {run_id}: status={rec.get('status')} backend={rec.get('backend')} isolation={rec.get('isolation_claim')}",
                    run_id=run_id,
                    data_version=None,
                    metrics={
                        "status": rec.get("status"),
                        "wall_seconds": rec.get("wall_seconds"),
                        "peak_memory_mb": rec.get("peak_memory_mb"),
                        "cpu_time_s": rec.get("cpu_time_s"),
                        "exit_code": rec.get("exit_code"),
                        "approved": rec.get("approved"),
                    },
                    artifacts={"record_path": rec.get("record_path")},
                    warnings=rec.get("warnings") or [],
                    next_actions=[
                        f"uv run quantlab research execution cancel --run-id {run_id} --research-id {rec.get('research_id')} --json"
                    ] if rec.get("status") == "RUNNING" else [
                        f"uv run quantlab factor inspect --research-id {rec.get('research_id')} --factor-id {rec.get('factor_id')} --json"
                    ],
                    execution=rec,
                )
            else:
                res = list_executions(store, research_id=research_id)
                payload = _ok(
                    f"executions: {res['n']} recorded",
                    run_id="execution_list",
                    data_version=None,
                    metrics={"n_executions": res["n"], "n_approvals": len(res["approvals"])},
                    artifacts={},
                    warnings=[],
                    next_actions=["uv run quantlab research execution status --run-id <execution_id> --json"],
                    executions=res,
                )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)

    @ex_app.command("cancel")
    def research_execution_cancel_cmd(
        ctx: typer.Context,
        run_id: str = typer.Option(..., "--run-id", help="Execution id (exec_...)."),
        research_id: str | None = typer.Option(None, "--research-id"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Cancel a running research execution (writes cancel flag and terminates its process group)."""
        from quantlab.lab.research_execution import cancel_execution

        try:
            res = cancel_execution(_store(ctx), run_id, research_id=research_id)
            payload = _ok(
                f"execution cancel: {run_id} status={res.get('status')} cancelled={res.get('cancelled')}",
                run_id=run_id,
                data_version=None,
                metrics={"cancelled": res.get("cancelled"), "status": res.get("status")},
                artifacts={"record_path": res.get("record_path")},
                warnings=[] if res.get("cancelled") else [res.get("reason") or "execution was not running"],
                next_actions=["uv run quantlab research execution list --json"],
                cancel=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _fail(exc, as_json=as_json)


def run_unified_validate(
    ctx: typer.Context,
    *,
    expression: str | None,
    research_id: str | None,
    factor_id: str | None,
    version: str | None,
    start: str,
    end: str,
    warmup_days: int,
    horizon: int,
    frequency: str,
    backend: str,
    timeout_seconds: int | None,
    memory_mb: int | None,
    cpu_cores: int | None,
    max_output_bytes: int | None,
    reference_file: Path | None,
    as_json: bool,
) -> None:
    """Dispatch for the unified `factor validate` (expression/custom) path."""
    from quantlab.lab.factor_validation import validate_factor

    try:
        store = _store(ctx)
        if reference_file is not None:
            if not reference_file.is_file():
                raise ValueError(f"reference file not found: {reference_file}")
            if not research_id:
                raise ValueError("--reference-file requires --research-id and --factor-id (workspace reference)")
            from quantlab.lab.workspace import research_workspace_dir

            dest = research_workspace_dir(store, research_id) / "tests" / "reference.py"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and dest.read_bytes() != reference_file.read_bytes():
                raise ValueError(
                    "workspace tests/reference.py already exists with different content; update it explicitly, "
                    "re-register/re-approve, or remove --reference-file"
                )
            if not dest.exists():
                dest.write_bytes(reference_file.read_bytes())
        limits = _limits_from(timeout_seconds, memory_mb, cpu_cores, max_output_bytes) or None
        if research_id and factor_id:
            res = validate_factor(
                store, research_id=research_id, factor_id=factor_id, version=version,
                start=start, end=end, warmup_days=warmup_days, horizon=horizon,
                frequency=frequency, backend=backend, limits=limits,
            )
        elif expression:
            res = validate_factor(
                store, expression=expression, start=start, end=end, warmup_days=warmup_days,
                horizon=horizon, frequency=frequency, backend=backend, limits=limits,
            )
        else:
            raise ValueError("provide --expression or --research-id + --factor-id")
        status = res.get("status")
        fid = res.get("factor_id")
        ver = res.get("factor_version")
        warnings = list(res.get("warnings") or [])
        warnings += [f"{c['check_id']}: {c['detail']}" for c in res.get("checks") or [] if c.get("status") == "WARN"]
        if status == "PASS":
            payload = _ok(
                f"factor validate PASS: {fid}@{ver} ({res['summary'].get('PASS')} PASS, {res['summary'].get('WARN')} WARN)",
                run_id=f"{fid}@{ver}",
                data_version=res.get("data_version"),
                metrics={
                    "passed": True,
                    "n_pass": res["summary"].get("PASS"),
                    "n_warn": res["summary"].get("WARN"),
                    "n_fail": res["summary"].get("FAIL"),
                },
                artifacts={},
                warnings=warnings,
                next_actions=res.get("next_actions") or [],
                validation=res,
                factor_validation=res,
            )
            env.emit(payload, as_json=as_json)
            return
        code = (
            "E_FACTOR_CONTENT_MISMATCH" if status == "CONTENT_MISMATCH"
            else "E_APPROVAL_REQUIRED" if status == "APPROVAL_REQUIRED"
            else "E_BACKEND_UNAVAILABLE" if status == "UNAVAILABLE"
            else "E_FACTOR_VALIDATION_FAILED"
        )
        mismatch_detail = next(
            (
                c.get("detail") for c in (res.get("checks") or [])
                if c.get("check_id") == "auxiliary_snapshot_binding"
            ),
            None,
        )
        payload = env.fail(
            code,
            (
                f"factor validation blocked (CONTENT_MISMATCH): {mismatch_detail}"
                if status == "CONTENT_MISMATCH"
                else f"factor validation {status}: failed checks={res.get('failed_checks')}"
            ),
            detail={
                "failed_checks": res.get("failed_checks"),
                "summary": res.get("summary"),
                "status": status,
                **({"reason": mismatch_detail} if mismatch_detail else {}),
            },
            next_actions=res.get("next_actions") or _ERROR_NEXT_ACTIONS.get(code),
            warnings=warnings,
        )
        payload["run_id"] = f"{fid}@{ver}"
        payload["data_version"] = res.get("data_version")
        payload["validation"] = res
        payload["factor_validation"] = res
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        _fail(exc, as_json=as_json)


__all__ = ["register_custom_commands", "run_unified_validate"]
