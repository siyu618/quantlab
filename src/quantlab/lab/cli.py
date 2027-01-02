"""CLI surface for agent-native research (top-level doctor + data/factor extensions + `lab`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer

from quantlab.agent import envelope as env
from quantlab.config import Settings
from quantlab.storage.store import DataStore

lab_app = typer.Typer(
    help="Agent-native research workspace: backtest, experiment records, reports, quality checks (thin wrappers over existing engines).",
    no_args_is_help=True,
)
lab_backtest_app = typer.Typer(help="Generic Research Spec V2 backtest run/status/results/compare.", no_args_is_help=True)
lab_exp_app = typer.Typer(help="Immutable experiment records (extends existing Run Manifest) + failure recording.", no_args_is_help=True)
lab_report_app = typer.Typer(help="Report generate/inspect/export (deterministic existing report generator).", no_args_is_help=True)
lab_quality_app = typer.Typer(help="Read-only research validate/audit/bias-check findings.", no_args_is_help=True)
lab_ws_app = typer.Typer(help="Isolated research workspace scaffold (artifacts/research/<research_id>/).", no_args_is_help=True)


def _settings(ctx: typer.Context) -> Settings:
    obj = ctx.obj
    if obj is None or not hasattr(obj, "settings"):
        raise typer.BadParameter("CLI state not initialised")
    return obj.settings


def _store(ctx: typer.Context) -> DataStore:
    return DataStore(_settings(ctx))


def _ok(
    summary: str,
    *,
    run_id: str | None = None,
    data_version: str | None = None,
    metrics: dict[str, Any] | None = None,
    artifacts: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    next_actions: list[str] | None = None,
    status: str = "ok",
    **extra: Any,
) -> dict[str, Any]:
    payload = env.ok(
        summary, status=status, metrics=metrics or {}, artifacts=artifacts or {},
        warnings=warnings or [], next_actions=next_actions or [], **extra,
    )
    payload["run_id"] = run_id
    payload["data_version"] = data_version
    return env._clean(payload)


def _err_from(exc: Exception) -> tuple[str, str, Any]:
    code = getattr(exc, "code", None)
    if not code:
        if isinstance(exc, KeyError):
            code = env.ErrorCode.SPEC_NOT_FOUND
        elif isinstance(exc, FileNotFoundError):
            code = "E_ARTIFACT_MISSING"
        elif isinstance(exc, (ValueError, TypeError)):
            code = "E_INVALID_INPUT"
        elif isinstance(exc, RuntimeError):
            code = env.ErrorCode.WORKFLOW_FAILED
        else:
            code = env.ErrorCode.INTERNAL
    detail = getattr(exc, "errors", None)
    return str(code), str(exc), detail


_ERROR_NEXT_ACTIONS: dict[str, list[str]] = {
    "E_INVALID_INPUT": ["run the command with --help", "uv run quantlab capabilities --json", "uv run quantlab doctor --json"],
    "E_INVALID_SPEC": ["uv run quantlab research validate --config <spec.yaml> --json", "uv run quantlab capabilities --json"],
    "UNSUPPORTED_CAPABILITY": ["uv run quantlab capabilities --json", "uv run quantlab operator search <name> --json"],
    "E_DATA_VERSION_MISMATCH": ["uv run quantlab data status --json", "set spec.data.version to the current data_version or restore the matching data version"],
    "E_ARTIFACT_MISSING": ["uv run quantlab lab backtest status --id <id> --json", "run the study first (`quantlab lab backtest run ...`)"],
    "E_SPEC_NOT_FOUND": ["uv run quantlab research list --scope study --json", "uv run quantlab lab experiment list --json"],
    "E_WORKFLOW_FAILED": ["inspect the study/experiment status and error detail", "uv run quantlab lab experiment list --status FAILED --json"],
    "E_SPEC_IMMUTABLE": [
        "reuse the existing research_id/config or choose a new research_id",
        "note: re-running factor validation changes the latest pinned validation record; use a new research_id for a new backtest study",
        "uv run quantlab research list --scope study --json",
    ],
    "E_REPRODUCTION_UNVERIFIED": ["presence-only checks are not recomputation; link the experiment to a registered study", "uv run quantlab research reproduce --id <study_id> --mode cache_verification|full --json"],
    "E_WORKFLOW_BUDGET_EXCEEDED": ["reduce variations/periods in the spec budget", "see `uv run quantlab lab experiment list --json` for retained attempts"],
    "E_LOOKAHEAD_FAILED": ["rewrite the expression using trailing-only operations", "uv run quantlab capabilities --json"],
    "E_DOCTOR_FAILED": ["uv run quantlab doctor --json", "check --data-dir / QUANTLAB_DATA_DIR points to a populated warehouse"],
}


def _emit_error(exc: Exception, *, as_json: bool, next_actions: list[str] | None = None) -> None:
    code, msg, detail = _err_from(exc)
    actions = list(next_actions or [])
    if not actions:
        actions = list(_ERROR_NEXT_ACTIONS.get(code, ["uv run quantlab doctor --json", "uv run quantlab --help"]))
    payload = env.fail(code, msg, detail=detail, next_actions=actions)
    payload["run_id"] = None
    payload["data_version"] = None
    env.emit(payload, as_json=as_json)


def _split(value: str | None) -> list[str]:
    if not value:
        return []
    return [x.strip() for x in str(value).split(",") if x.strip()]


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    """Split on ``sep`` only at bracket/brace/quote depth 0 (safe for JSON objects)."""
    out: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    esc = False
    for ch in text:
        if quote:
            buf.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in "{[(":
            depth += 1
            buf.append(ch)
        elif ch in "}])":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == sep and depth == 0:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf).strip())
    return [x for x in out if x]


def _parse_benchmarks_arg(value: str | None) -> list[Any]:
    """Parse --benchmarks: comma-separated names and/or JSON benchmark object(s)/array."""
    if not value or not str(value).strip():
        return []
    text = str(value).strip()
    if text.startswith("["):
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("--benchmarks JSON array must be a list")
        return data
    out: list[Any] = []
    for tok in _split_top_level(text, ","):
        if tok.startswith("{") or tok.startswith("["):
            out.append(json.loads(tok))
        else:
            out.append(tok)
    return out


def _json_arg(value: str | None, name: str) -> Any:
    if value is None:
        return None
    try:
        return json.loads(value)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"{name} must be valid JSON: {exc}") from exc


def _load_payload_file(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError("--payload-file must contain a JSON object")
    return d


# ----------------------------------------------------------------- doctor
def _register_doctor(app: typer.Typer) -> None:
    @app.command("doctor")
    def doctor_cmd(
        ctx: typer.Context,
        require_real: bool = typer.Option(False, "--require-real", help="Require real stock_bars data."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Environment and capability diagnostics (read-only)."""
        from quantlab.lab.doctor import run_doctor

        try:
            res = run_doctor(_settings(ctx), require_real=require_real)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab doctor --json"])
            return
        if res["ok"]:
            payload = _ok(
                res["summary"], data_version=res.get("data_version"),
                metrics=res.get("metrics") or {}, warnings=res.get("warnings") or [],
                next_actions=res.get("next_actions") or [], checks=res.get("checks"),
                capabilities=res.get("capabilities"), status="ok",
            )
            env.emit(payload, as_json=as_json)
        else:
            payload = env.fail(
                "E_DOCTOR_FAILED", res["summary"], detail=res.get("checks"),
                warnings=res.get("warnings") or [], next_actions=res.get("next_actions") or [],
                checks=res.get("checks"), capabilities=res.get("capabilities"),
            )
            payload["metrics"] = res.get("metrics") or {}
            payload["data_version"] = res.get("data_version")
            payload["run_id"] = None
            env.emit(payload, as_json=as_json)


# ------------------------------------------------------------- data additions
def _register_data_extensions(data_app: typer.Typer) -> None:
    @data_app.command("catalog")
    def data_catalog_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
        """Compact dataset catalog: schema columns, coverage, sources, data_version, gaps (no raw rows)."""
        from quantlab.lab.catalog import catalog

        try:
            res = catalog(_store(ctx))
            payload = _ok(
                f"data catalog: {res['n_datasets']} datasets, data_version={res['data_version']}, gaps={res['gaps']['n_gaps']}",
                data_version=res.get("data_version"),
                metrics={"n_datasets": res["n_datasets"], "n_gaps": res["gaps"]["n_gaps"], "size_bytes": res.get("size_bytes")},
                artifacts={"data_dir": res.get("data_dir")},
                warnings=[f"{res['gaps']['n_gaps']} recorded gaps; see `quantlab data describe --dataset <name> --json`"],
                next_actions=["uv run quantlab data describe --dataset stock_bars --json", "uv run quantlab data quality --json"],
                catalog=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab doctor --json"])

    @data_app.command("describe")
    def data_describe_cmd(
        ctx: typer.Context,
        dataset: str = typer.Option(..., "--dataset", help="Dataset name (see `quantlab data catalog --json`)."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Describe one dataset: schema, PK, coverage, sources, gaps, known limitations."""
        from quantlab.lab.catalog import describe_dataset

        try:
            res = describe_dataset(_store(ctx), dataset)
            payload = _ok(
                f"dataset {dataset}: {res['coverage'].get('rows')} rows, {res['coverage'].get('symbol_count')} symbols, "
                f"range {res['coverage']['date_range']['min']}..{res['coverage']['date_range']['max']}",
                data_version=res.get("data_version"),
                metrics={"rows": res["coverage"].get("rows"), "symbol_count": res["coverage"].get("symbol_count"), "n_gaps": res["gaps"]["n_gaps"]},
                warnings=res.get("known_limitations") or [],
                next_actions=["uv run quantlab data catalog --json", f"uv run quantlab data query --dataset {dataset} --limit 5 --format json"],
                dataset=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab data catalog --json"])

    @data_app.command("quality")
    def data_quality_cmd(
        ctx: typer.Context,
        full: bool = typer.Option(False, "--full", help="Include full validation warning checks and larger samples."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Compact data quality/availability report (completeness, tri-state status, gaps, issues).

        Example: quantlab data quality --json   (add --full for full validation warning checks)
        """
        from quantlab.lab.catalog import quality_report

        try:
            res = quality_report(_store(ctx), full=full)
            payload = _ok(
                f"data quality: data_version={res.get('data_version')}, gaps={res['gaps']['n_gaps']}, issues={res['issues_summary']['n_issues']}",
                data_version=res.get("data_version"),
                metrics={"n_gaps": res["gaps"]["n_gaps"], "n_issues": res["issues_summary"]["n_issues"], "by_severity": res["issues_summary"].get("by_severity")},
                warnings=[f"{res['gaps']['n_gaps']} recorded data gaps; missing means UNKNOWN, never fabricated"],
                next_actions=[
                    "uv run quantlab data describe --dataset st_status --json",
                    "uv run quantlab data describe --dataset limit_status --json",
                    "uv run quantlab data quality --full --json" if not full else "uv run quantlab data audit --no-report --json",
                ],
                quality=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab doctor --json"])


# ----------------------------------------------------------- factor additions
def _register_factor_extensions(factor_app: typer.Typer) -> None:
    @factor_app.command("evaluate")
    def factor_evaluate_cmd(
        ctx: typer.Context,
        expression: str | None = typer.Option(None, "--expression", "-e", help="Safe factor expression (see docs/FACTOR_EXPRESSION.md)."),
        factor: str | None = typer.Option(None, "--factor", help="Registered factor id (alternative to --expression)."),
        start: str = typer.Option("2016-01-01", "--start"),
        end: str = typer.Option("2025-12-31", "--end"),
        horizon: int = typer.Option(5, "--horizon", help="Primary forward-return horizon (trading days)."),
        decay_horizons: str = typer.Option("1,2,5,10,20,40,60", "--decay-horizons", help="Comma-separated horizons; 'none' disables decay."),
        quantiles: int = typer.Option(5, "--quantiles"),
        frequency: str = typer.Option("weekly", "--frequency", help="daily | weekly | monthly signal dates."),
        top_n: int = typer.Option(30, "--top-n", help="Top-N for turnover diagnostic."),
        direction: str = typer.Option("ascending", "--direction", help="ascending | descending (selected side for turnover)."),
        neutralize: str | None = typer.Option(None, "--neutralize", help="Comma-separated PIT controls: cap,float_cap,industry,liquidity or field/factor ids."),
        min_names: int = typer.Option(30, "--min-names"),
        warmup_days: int = typer.Option(400, "--warmup-days"),
        check_lookahead: bool = typer.Option(False, "--check-lookahead", help="Run truncation invariance check."),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write full JSON result to path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Evaluate any safe factor expression (IC/RankIC/ICIR/HAC/decay/quantiles/turnover/coverage/neutralisation).

        Example: quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' --start 2016-01-01 --end 2025-12-31 --check-lookahead --json
        """
        from quantlab.lab.factor_tools import evaluate_factor

        try:
            horizons = None if str(decay_horizons).strip().lower() in ("none", "") else [int(x) for x in _split(decay_horizons)]
            res = evaluate_factor(
                _store(ctx), expression=expression, factor=factor, start=start, end=end,
                horizon=horizon, decay_horizons=horizons, quantiles=quantiles, frequency=frequency,
                top_n=top_n, direction=direction, neutralization=_split(neutralize),
                min_names=min_names, warmup_days=warmup_days, check_lookahead=check_lookahead,
                output_path=output,
            )
            primary = res.get("primary_ic") or {}
            rank_ic = (primary.get("rank_ic") or {}) if isinstance(primary, dict) else {}
            artifacts = {"metrics_json": res["artifact_path"]} if res.get("artifact_path") else {}
            next_actions = [
                f"uv run quantlab factor evaluate --expression '{res['expression']}' --check-lookahead --json",
                f"uv run quantlab lab backtest run --expression '{res['base_expression']}' --research-id <id> --json",
            ]
            payload = _ok(
                f"factor evaluate: rank_ic={rank_ic.get('mean_rank_ic')} hac_t={rank_ic.get('hac_t')} n_dates={rank_ic.get('n_dates')}",
                run_id=res.get("expression_hash"),
                data_version=res.get("data_version"),
                metrics={
                    "mean_rank_ic": rank_ic.get("mean_rank_ic"),
                    "hac_t": rank_ic.get("hac_t"),
                    "icir_weekly": rank_ic.get("icir_weekly"),
                    "n_dates": rank_ic.get("n_dates"),
                    "coverage_ratio": res["coverage"].get("coverage_ratio"),
                    "missing_ratio": res["coverage"].get("missing_ratio"),
                    "mean_one_way_turnover": (res.get("turnover") or {}).get("mean_one_way_turnover"),
                    "lookahead_passed": (res.get("lookahead") or {}).get("passed") if res.get("lookahead") else None,
                    "elapsed_seconds": res.get("elapsed_seconds"),
                },
                artifacts=artifacts,
                warnings=res.get("warnings") or [],
                next_actions=next_actions,
                factor=res,
            )
            if res.get("lookahead") and res["lookahead"].get("passed") is False:
                payload["success"] = False
                payload["errors"] = [{"code": "E_LOOKAHEAD_FAILED", "message": "truncation look-ahead test failed", "detail": res["lookahead"]}]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab capabilities --json", "uv run quantlab factor list --json"])

    @factor_app.command("neutralize")
    def factor_neutralize_cmd(
        ctx: typer.Context,
        expression: str | None = typer.Option(None, "--expression", "-e"),
        factor: str | None = typer.Option(None, "--factor"),
        controls: str = typer.Option(..., "--controls", help="Comma-separated PIT controls: cap,float_cap,industry,liquidity or field/factor ids."),
        start: str = typer.Option("2016-01-01", "--start"),
        end: str = typer.Option("2025-12-31", "--end"),
        horizon: int = typer.Option(5, "--horizon"),
        frequency: str = typer.Option("weekly", "--frequency"),
        min_names: int = typer.Option(30, "--min-names"),
        evaluate: bool = typer.Option(True, "--evaluate/--no-evaluate", help="Also evaluate residual factor metrics."),
        check_lookahead: bool = typer.Option(False, "--check-lookahead"),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the full result JSON to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Neutralize any expression against PIT controls (size/industry/liquidity) and optionally evaluate."""
        from quantlab.lab.factor_tools import neutralize_factor

        try:
            ctrls = _split(controls)
            res = neutralize_factor(
                _store(ctx), expression=expression, factor=factor, controls=ctrls,
                start=start, end=end, horizon=horizon, frequency=frequency,
                evaluate=evaluate, check_lookahead=check_lookahead,
                min_names=min_names,
            )
            ev = res.get("evaluation") or {}
            primary = (ev.get("primary_ic") or {}) if isinstance(ev.get("primary_ic"), dict) else {}
            rank_ic = primary.get("rank_ic") or {}
            artifacts_out: dict[str, Any] = {}
            if output is not None:
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
                res["artifact_path"] = str(output)
                artifacts_out["metrics_json"] = str(output)
            payload = _ok(
                f"factor neutralize: controls={ctrls} mean_rank_ic={rank_ic.get('mean_rank_ic')} hac_t={rank_ic.get('hac_t')}",
                run_id=res.get("expression_hash"),
                data_version=res.get("data_version"),
                metrics={
                    "controls": ctrls,
                    "mean_rank_ic": rank_ic.get("mean_rank_ic"),
                    "hac_t": rank_ic.get("hac_t"),
                    "coverage_ratio": (ev.get("coverage") or {}).get("coverage_ratio"),
                },
                warnings=ev.get("warnings") or [],
                artifacts=artifacts_out,
                next_actions=[f"uv run quantlab factor evaluate --expression '{res['neutralized_expression']}' --check-lookahead --json"],
                factor=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab capabilities --json", "uv run quantlab factor list --json"])

    @factor_app.command("correlate")
    def factor_correlate_cmd(
        ctx: typer.Context,
        expressions: str | None = typer.Option(None, "--expressions", help="Semicolon-separated safe expressions (use ';' inside because expressions contain commas)."),
        factors: str | None = typer.Option(None, "--factors", help="Comma-separated registered factor ids."),
        start: str = typer.Option("2016-01-01", "--start"),
        end: str = typer.Option("2025-12-31", "--end"),
        frequency: str = typer.Option("weekly", "--frequency"),
        min_names: int = typer.Option(30, "--min-names"),
        warmup_days: int = typer.Option(400, "--warmup-days"),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the full correlation JSON to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Cross-sectional correlation matrix between factors/expressions."""
        from quantlab.lab.factor_tools import correlate_factors

        try:
            exprs = [x.strip() for x in expressions.split(";") if x.strip()] if expressions else None
            res = correlate_factors(
                _store(ctx), expressions=exprs, factors=_split(factors),
                start=start, end=end, frequency=frequency, min_names=min_names, warmup_days=warmup_days,
                output_path=output,
            )
            artifacts_out = {"metrics_json": res["artifact_path"]} if res.get("artifact_path") else {}
            payload = _ok(
                f"factor correlate: {len(res['items'])} series, elapsed={res['elapsed_seconds']}s",
                run_id="correlation",
                data_version=res.get("data_version"),
                metrics={"n_series": len(res["items"]), "elapsed_seconds": res.get("elapsed_seconds")},
                artifacts=artifacts_out,
                warnings=res.get("warnings") or [],
                next_actions=["uv run quantlab factor evaluate --expression '<expr>' --json"],
                correlation=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab factor list --json"])


# --------------------------------------------------------------- lab commands
def _register_lab_apps(app: typer.Typer) -> None:
    app.add_typer(lab_app, name="lab")
    lab_app.add_typer(lab_backtest_app, name="backtest")
    lab_app.add_typer(lab_exp_app, name="experiment")
    lab_app.add_typer(lab_report_app, name="report")
    lab_app.add_typer(lab_quality_app, name="quality")
    lab_app.add_typer(lab_ws_app, name="workspace")

    @lab_ws_app.command("init")
    def ws_init_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id", help="Research workspace id."),
        question: str = typer.Option(None, "--question"),
        hypothesis: str = typer.Option(None, "--hypothesis"),
        research_stage: str = typer.Option("EXPLORATORY", "--stage"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Create/reuse artifacts/research/<research_id>/ scaffold and freeze hypothesis."""
        from quantlab.lab.workspace import init_workspace, research_workspace_dir

        try:
            store = _store(ctx)
            m = init_workspace(store, research_id, question=question, hypothesis=hypothesis, research_stage=research_stage)
            payload = _ok(
                f"workspace {research_id} ready at {research_workspace_dir(store, research_id)}",
                run_id=research_id, data_version=m.get("data_version"),
                metrics={"experiments": len(m.get("experiments") or [])},
                artifacts={"workspace": str(research_workspace_dir(store, research_id)), "manifest": str(research_workspace_dir(store, research_id) / "manifest.json")},
                warnings=["directory isolation is NOT an OS-level security sandbox; run only reviewed research code"],
                next_actions=[f"uv run quantlab lab backtest run --research-id {research_id} --expression '<expr>' --json"],
                workspace=m,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json)

    @lab_ws_app.command("show")
    def ws_show_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Show a lab workspace manifest and files (no raw data)."""
        from quantlab.lab.workspace import research_workspace_dir, workspace_manifest

        try:
            store = _store(ctx)
            m = workspace_manifest(store, research_id)
            if m is None:
                raise KeyError(f"workspace {research_id!r} not found")
            ws = research_workspace_dir(store, research_id)
            payload = _ok(
                f"workspace {research_id}: {len(m.get('experiments') or [])} experiment(s)",
                run_id=research_id, data_version=m.get("data_version"),
                metrics={"experiments": len(m.get("experiments") or [])},
                artifacts={"workspace": str(ws), "manifest": str(ws / "manifest.json")},
                warnings=["directory isolation is NOT an OS-level sandbox"],
                workspace=m,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=[f"uv run quantlab lab workspace init --research-id {research_id} --json"])

    # ------------------------------------------------------------ backtest
    @lab_backtest_app.command("run")
    def lab_backtest_run_cmd(
        ctx: typer.Context,
        config: Path | None = typer.Option(None, "--config", "-c", help="Research Spec V2 YAML/JSON path."),
        expression: str | None = typer.Option(None, "--expression", "-e", help="Safe factor expression (builds a generic Spec V2 automatically)."),
        custom_factor: bool = typer.Option(False, "--custom-factor", help="Backtest a registered custom factor's frozen values (requires --factor-id and a validation PASS including look-ahead checks)."),
        factor_id: str | None = typer.Option(None, "--factor-id", help="Custom factor id (used with --custom-factor)."),
        factor_version: str | None = typer.Option(None, "--factor-version", help="Custom factor version (default latest registered)."),
        factor_run_id: str | None = typer.Option(None, "--factor-run-id", help="Recorded factor run id whose frozen values to use (default latest covering run on current data version)."),
        factor_research_id: str | None = typer.Option(None, "--factor-research-id", help="Workspace research id holding the custom factor (defaults to --research-id)."),
        robustness: str | None = typer.Option(None, "--robustness", help="JSON list of robustness sweeps, e.g. '[{\"parameter\": \"portfolio.top_n\", \"values\": [20, 50]}]'."),
        variations: str | None = typer.Option(None, "--variations", help="JSON list of experiment variations ({name, overrides} or {parameter/path, values})."),
        research_id: str | None = typer.Option(None, "--research-id", help="Research id (workspace + registry id). For --custom-factor this is the backtest study id; --factor-research-id defaults to it."),
        name: str | None = typer.Option(None, "--name"),
        question: str | None = typer.Option(None, "--question"),
        hypothesis: str | None = typer.Option(None, "--hypothesis"),
        start: str = typer.Option("2016-01-01", "--start"),
        end: str = typer.Option("2025-12-31", "--end"),
        warmup_days: int = typer.Option(400, "--warmup-days"),
        horizon: int = typer.Option(5, "--horizon"),
        direction: str = typer.Option("ascending", "--direction", help="ascending | descending"),
        top_n: int = typer.Option(30, "--top-n"),
        rebalance: str = typer.Option("weekly", "--rebalance", help="daily|weekly|biweekly|monthly|quarterly|semiannual|annual|every_n"),
        rebalance_every_n: int = typer.Option(5, "--rebalance-every-n", help="Used when --rebalance every_n (every N trading days)."),
        neutralize: str | None = typer.Option(None, "--neutralize", help="Comma-separated PIT controls: cap,float_cap,industry,liquidity."),
        benchmarks: str | None = typer.Option(None, "--benchmarks", help="Comma-separated benchmark names/JSON objects; default theoretical_equal_weight,csi500,random_top_n."),
        seed: int = typer.Option(0, "--seed"),
        max_weight: float = typer.Option(0.10, "--max-weight"),
        cash_buffer: float = typer.Option(0.01, "--cash-buffer"),
        initial_capital: float = typer.Option(1_000_000.0, "--initial-capital"),
        commission_rate: float = typer.Option(0.0003, "--commission-rate"),
        min_commission: float = typer.Option(5.0, "--min-commission"),
        slippage_bps: float = typer.Option(5.0, "--slippage-bps"),
        cost_multiplier: float = typer.Option(1.0, "--cost-multiplier"),
        min_listing_days: int = typer.Option(250, "--min-listing-days"),
        st_mode: str = typer.Option("research", "--st-mode", help="research | strict"),
        walk_forward: bool = typer.Option(False, "--walk-forward"),
        attribution: bool = typer.Option(True, "--attribution/--no-attribution"),
        force: bool = typer.Option(False, "--force"),
        dry_run: bool = typer.Option(False, "--dry-run"),
        config_out: Path | None = typer.Option(None, "--config-out", help="Write the resolved Spec V2 YAML here."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Run a generic V2 backtest (from spec YAML, expression, or a validated custom factor's frozen values) and ingest experiment records.

        Example: quantlab lab backtest run --expression 'rolling_std(daily_return, 20)' --research-id my_study --json
        Example (custom factor): quantlab lab backtest run --custom-factor --factor-id <fid> --research-id <rid> --start <s> --end <e> --benchmarks theoretical_equal_weight,csi500,random_top_n --neutralize cap,industry --robustness '[{"parameter":"portfolio.top_n","values":[20,50]}]' --json
        """
        from quantlab.lab.backtest_tools import run_backtest

        try:
            def _json_list_opt(value: str | None, opt: str) -> list[Any] | None:
                if not value or not str(value).strip():
                    return None
                try:
                    parsed = json.loads(value)
                except Exception as exc:  # noqa: BLE001
                    raise ValueError(f"{opt} must be valid JSON: {exc}") from exc
                if not isinstance(parsed, list):
                    raise ValueError(f"{opt} must be a JSON list")
                return parsed

            params: dict[str, Any] = {
                "config_path": config, "expression": expression, "custom_factor": custom_factor,
                "factor_id": factor_id, "factor_version": factor_version,
                "factor_run_id": factor_run_id, "factor_research_id": factor_research_id,
                "robustness": _json_list_opt(robustness, "--robustness"),
                "variations": _json_list_opt(variations, "--variations"),
                "research_id": research_id, "name": name,
                "question": question, "hypothesis": hypothesis, "start": start, "end": end,
                "warmup_days": warmup_days, "horizon": horizon, "direction": direction,
                "top_n": top_n, "rebalance": rebalance, "rebalance_every_n": rebalance_every_n,
                "neutralize": _split(neutralize),
                "seed": seed, "max_weight": max_weight, "cash_buffer": cash_buffer,
                "initial_capital": initial_capital, "commission_rate": commission_rate,
                "min_commission": min_commission, "slippage_bps": slippage_bps,
                "cost_multiplier": cost_multiplier, "min_listing_days": min_listing_days,
                "st_mode": st_mode, "walk_forward": walk_forward, "attribution": attribution,
                "force": force, "dry_run": dry_run, "config_out": config_out,
            }
            if benchmarks:
                parsed = []
                for item in _parse_benchmarks_arg(benchmarks):
                    if isinstance(item, str) and item == "random_top_n":
                        parsed.append({"name": "random_top_n", "top_n": top_n, "seed": seed})
                    else:
                        parsed.append(item)
                params["benchmarks"] = parsed
            res = run_backtest(_store(ctx), **params)
            status = str(res.get("status") or "")
            ok_run = status in ("COMPLETED", "DRY_RUN")
            if status == "DRY_RUN":
                next_actions = [
                    "re-run the same command without --dry-run to execute and register the study",
                    "uv run quantlab research examples --json",
                    "uv run quantlab capabilities --json",
                ]
            else:
                next_actions = [
                    f"uv run quantlab lab backtest results --id {res.get('research_id')} --json",
                    f"uv run quantlab lab report inspect --id {res.get('research_id')} --json",
                    f"uv run quantlab lab quality audit --id {res.get('research_id')} --json",
                    f"uv run quantlab research reproduce --id {res.get('research_id')} --mode full --json",
                ]
            payload = _ok(
                f"lab backtest {res.get('research_id')} {status} (n_experiments={res.get('n_experiments')}, elapsed={res.get('elapsed_seconds')}s)",
                run_id=res.get("research_id"), data_version=res.get("data_version"),
                metrics={
                    "n_experiments": res.get("n_experiments"),
                    "elapsed_seconds": res.get("elapsed_seconds"),
                    "peak_memory_mb": res.get("peak_memory_mb"),
                    "plan_hash": res.get("plan_hash"),
                    "custom_factor": res.get("custom_factor"),
                    "factor_id": res.get("factor_id"),
                    "factor_version": res.get("factor_version"),
                    "factor_run_id": res.get("factor_run_id"),
                    "factor_code_hash": ((res.get("external_factor") or {}).get("code_hash")),
                    "factor_values_sha256": ((res.get("external_factor") or {}).get("values_sha256")),
                    "headline": res.get("headline_metrics"),
                    "quality_gate": res.get("quality_gate_summary"),
                    "acceptance_status": res.get("acceptance_status"),
                    "ingested_experiments": res.get("ingested_experiments"),
                    "experiment_ingestion": res.get("experiment_ingestion"),
                    "side_effects": res.get("side_effects"),
                },
                artifacts=res.get("artifacts") or {},
                warnings=(["EXPLORATORY historical results; quality gate/data limitations apply"] if ok_run and status != "DRY_RUN" else []) + (res.get("warnings") or []),
                next_actions=next_actions,
                status=str(status or "FAILED"),
                backtest=res,
            )
            if not ok_run:
                payload["success"] = False
                payload["errors"] = [{"code": res.get("error_code") or env.ErrorCode.WORKFLOW_FAILED, "message": str(res.get("error") or status), "detail": None}]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json)

    @lab_backtest_app.command("status")
    def lab_backtest_status_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        run_id: str | None = typer.Option(None, "--run-id"),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Show study run status, quality gate and artifact paths."""
        from quantlab.lab.backtest_tools import backtest_status

        try:
            res = backtest_status(_store(ctx), research_id, run_id=run_id)
            payload = _ok(
                f"study {research_id} status={res.get('status')}",
                run_id=research_id, data_version=res.get("data_version"),
                metrics={"status": res.get("status"), "version": res.get("version")},
                artifacts=res.get("artifacts") or {},
                warnings=[] if res.get("latest_run") else ["study has no completed run yet"],
                next_actions=[f"uv run quantlab lab backtest results --id {research_id} --json"],
                study=res,
            )
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab research list --scope study --json"])

    @lab_backtest_app.command("results")
    def lab_backtest_results_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        experiment: str | None = typer.Option(None, "--experiment", help="Experiment name/id for detailed result."),
        include_experiments: bool = typer.Option(True, "--experiments/--no-experiments"),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Compact results: headline metrics, benchmarks, experiment table, quality gate, limitations."""
        from quantlab.lab.backtest_tools import backtest_results

        try:
            res = backtest_results(_store(ctx), research_id, experiment=experiment, include_experiments=include_experiments)
            payload = _ok(
                f"results {research_id}: {len(res.get('experiments') or [])} experiment(s), stage={res.get('research_stage')}",
                run_id=research_id, data_version=res.get("data_version"),
                metrics=res.get("headline_metrics") or {},
                artifacts=res.get("artifacts") or {},
                warnings=(res.get("known_limitations") or []) + (res.get("warnings") or []),
                next_actions=[
                    f"uv run quantlab lab report inspect --id {research_id} --json",
                    f"uv run quantlab lab quality audit --id {research_id} --json",
                ],
                results=res,
            )
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=[f"uv run quantlab lab backtest status --id {research_id} --json"])

    @lab_backtest_app.command("compare")
    def lab_backtest_compare_cmd(
        ctx: typer.Context,
        id_a: str = typer.Argument(...),
        id_b: str = typer.Argument(...),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Compare two studies (metric deltas + factor/portfolio/cost/data-version diffs), or two experiments."""
        from quantlab.lab.backtest_tools import compare_studies
        from quantlab.lab.experiment_tools import compare_experiment_records, find_experiment_record

        store = _store(ctx)
        try:
            try:
                res = compare_studies(store, id_a, id_b)
                kind = "studies"
            except FileNotFoundError:
                if find_experiment_record(store, id_a) and find_experiment_record(store, id_b):
                    res = compare_experiment_records(store, id_a, id_b)
                    kind = "experiments"
                else:
                    raise
            payload = _ok(
                f"compare {id_a} vs {id_b}: same_data_version={res.get('same_data_version')}, different_fields={res.get('different_fields')}",
                run_id=f"{id_a}~{id_b}",
                data_version=(res.get("a", {}).get("data_version") or res.get("a", {}).get("dataset_version")),
                metrics={"different_fields": res.get("different_fields")},
                next_actions=["uv run quantlab lab experiment compare <exp_a> <exp_b> --json"],
                comparison=res,
                compare_kind=kind,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab research list --scope study --json", "uv run quantlab lab experiment list --json"])

    # ---------------------------------------------------------- experiments
    @lab_exp_app.command("create")
    def lab_exp_create_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        experiment_id: str | None = typer.Option(None, "--experiment-id"),
        name: str | None = typer.Option(None, "--name"),
        question: str | None = typer.Option(None, "--question"),
        hypothesis: str | None = typer.Option(None, "--hypothesis"),
        factor_definition: str | None = typer.Option(None, "--factor-definition"),
        dataset_version: str | None = typer.Option(None, "--dataset-version"),
        universe_definition: str | None = typer.Option(None, "--universe-definition", help="JSON or string."),
        strategy_parameters: str | None = typer.Option(None, "--strategy-parameters", help="JSON."),
        transaction_cost_model: str | None = typer.Option(None, "--transaction-cost-model", help="JSON."),
        benchmark: str | None = typer.Option(None, "--benchmark", help="JSON or string."),
        random_seed: int | None = typer.Option(None, "--random-seed"),
        train_period: str | None = typer.Option(None, "--train-period", help="JSON."),
        validation_period: str | None = typer.Option(None, "--validation-period", help="JSON."),
        test_period: str | None = typer.Option(None, "--test-period", help="JSON."),
        execution_time_seconds: float | None = typer.Option(None, "--execution-time-seconds"),
        metrics: str | None = typer.Option(None, "--metrics", help="JSON object."),
        warnings: str | None = typer.Option(None, "--warnings", help="JSON list of strings."),
        artifacts: str | None = typer.Option(None, "--artifacts", help="JSON list."),
        conclusion: str | None = typer.Option(None, "--conclusion"),
        status: str = typer.Option("SUCCEEDED", "--status"),
        study_id: str | None = typer.Option(None, "--study-id"),
        payload_file: Path | None = typer.Option(None, "--payload-file", help="JSON file with full experiment fields."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Create an immutable experiment record (failed experiments use --status FAILED)."""
        from quantlab.lab.experiment_tools import create_experiment

        def _maybe_json(v: str | None) -> Any:
            if v is None:
                return None
            try:
                return json.loads(v)
            except Exception:  # noqa: BLE001
                return v

        try:
            payload = _load_payload_file(payload_file)
            for k, v in {
                "experiment_id": experiment_id, "dataset_version": dataset_version,
                "universe_definition": _maybe_json(universe_definition),
                "strategy_parameters": _maybe_json(strategy_parameters),
                "transaction_cost_model": _maybe_json(transaction_cost_model),
                "benchmark": _maybe_json(benchmark),
                "random_seed": random_seed,
                "train_period": _maybe_json(train_period),
                "validation_period": _maybe_json(validation_period),
                "test_period": _maybe_json(test_period),
                "execution_time_seconds": execution_time_seconds,
                "metrics": _maybe_json(metrics),
                "warnings": _maybe_json(warnings),
                "artifacts": _maybe_json(artifacts),
                "conclusion": conclusion, "factor_definition": _maybe_json(factor_definition),
                "study_id": study_id,
            }.items():
                if v is not None:
                    payload[k] = v
            rec = create_experiment(
                _store(ctx), research_id, experiment_id=experiment_id, name=name,
                question=question, hypothesis=hypothesis, status=status, payload=payload,
            )
            payload_env = _ok(
                f"experiment {rec['experiment_id']} recorded ({rec['status']})",
                run_id=rec["experiment_id"], data_version=rec.get("dataset_version"),
                metrics=rec.get("metrics") or {},
                warnings=rec.get("warnings") or [],
                next_actions=[
                    f"uv run quantlab lab experiment show {rec['experiment_id']} --json",
                    f"uv run quantlab lab backtest results --id {research_id} --json",
                ],
                experiment=rec,
            )
            env.emit(payload_env, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab lab experiment list --json"])

    @lab_exp_app.command("fail")
    def lab_exp_fail_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--research-id"),
        name: str = typer.Option(..., "--name"),
        error: str = typer.Option(..., "--error"),
        payload_file: Path | None = typer.Option(None, "--payload-file"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Record a failed experiment (retained for transparency, never discarded)."""
        from quantlab.lab.experiment_tools import record_failed_experiment

        try:
            rec = record_failed_experiment(_store(ctx), research_id, name=name, error=error, payload=_load_payload_file(payload_file))
            payload = _ok(
                f"failed experiment {rec['experiment_id']} recorded",
                run_id=rec["experiment_id"], data_version=rec.get("dataset_version"),
                metrics={"status": "FAILED"}, warnings=rec.get("warnings") or [],
                next_actions=[f"uv run quantlab lab experiment list --research-id {research_id} --status FAILED --json"],
                experiment=rec,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json)

    @lab_exp_app.command("list")
    def lab_exp_list_cmd(
        ctx: typer.Context,
        research_id: str | None = typer.Option(None, "--research-id"),
        status: str | None = typer.Option(None, "--status"),
        limit: int = typer.Option(100, "--limit"),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """List experiment records (all workspaces or one research_id)."""
        from quantlab.lab.experiment_tools import _compact, list_experiment_records

        try:
            recs = list_experiment_records(_store(ctx), research_id=research_id, limit=limit, status=status)
            payload = _ok(
                f"{len(recs)} experiment record(s)",
                run_id=research_id, data_version=next((r.get("dataset_version") for r in recs if r.get("dataset_version")), None),
                metrics={"count": len(recs)},
                warnings=["failed experiments are retained; all attempts count toward multiple-testing"],
                next_actions=["uv run quantlab lab experiment show <experiment_id> --json"],
                experiments=[_compact(r) for r in recs],
            )
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json)

    @lab_exp_app.command("show")
    def lab_exp_show_cmd(
        ctx: typer.Context,
        experiment_id: str = typer.Argument(...),
        research_id: str | None = typer.Option(None, "--research-id"),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Show one experiment record, artifact existence and Run Manifest link."""
        from quantlab.lab.experiment_tools import show_experiment_record

        try:
            rec = show_experiment_record(_store(ctx), experiment_id, research_id=research_id)
            payload = _ok(
                f"experiment {experiment_id}: status={rec.get('status')}",
                run_id=experiment_id, data_version=rec.get("dataset_version"),
                metrics=rec.get("metrics") or {},
                warnings=rec.get("warnings") or [],
                next_actions=[f"uv run quantlab lab experiment reproduce {experiment_id} --json"],
                experiment=rec,
            )
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab lab experiment list --json"])

    @lab_exp_app.command("compare")
    def lab_exp_compare_cmd(
        ctx: typer.Context,
        experiment_id_a: str = typer.Argument(...),
        experiment_id_b: str = typer.Argument(...),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Compare two experiment records: parameter/universe/cost/benchmark diffs and metric deltas."""
        from quantlab.lab.experiment_tools import compare_experiment_records

        try:
            res = compare_experiment_records(_store(ctx), experiment_id_a, experiment_id_b)
            payload = _ok(
                f"compare {experiment_id_a} vs {experiment_id_b}: different_fields={res['different_fields']}",
                run_id=f"{experiment_id_a}~{experiment_id_b}",
                data_version=res["a"].get("dataset_version"),
                metrics={"different_fields": res["different_fields"]},
                next_actions=[],
                comparison=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab lab experiment list --json"])

    @lab_exp_app.command("reproduce")
    def lab_exp_reproduce_cmd(
        ctx: typer.Context,
        experiment_id: str = typer.Argument(...),
        mode: str = typer.Option("cache_verification", "--mode", help="cache_verification | report | full"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Reproduce an experiment's study (or verify recorded artifacts if no study is linked)."""
        from quantlab.lab.experiment_tools import reproduce_experiment_record

        try:
            res = reproduce_experiment_record(_store(ctx), experiment_id, mode=mode)
            cls = res.get("classification")
            ok = cls in ("IDENTICAL", "NUMERICALLY_EQUIVALENT")
            if ok:
                actions = [f"uv run quantlab lab experiment show {experiment_id} --json"]
            elif cls == "PRESENCE_ONLY":
                actions = [
                    "link experiment to a registered study (study_id) and run `uv run quantlab research reproduce --id <study_id> --mode cache_verification|full --json`",
                    f"uv run quantlab lab experiment show {experiment_id} --json",
                ]
            else:
                actions = [f"uv run quantlab lab experiment show {experiment_id} --json"]
            payload = _ok(
                f"reproduce {experiment_id}: {cls}",
                run_id=experiment_id, data_version=res.get("dataset_version"),
                metrics={"classification": cls, "identical": res.get("identical"), "verification_level": res.get("verification_level")},
                warnings=[] if ok else [str(res.get("reason") or cls)],
                next_actions=actions,
                status=str(cls),
                reproduce=res,
            )
            if not ok:
                payload["success"] = False
                code = "E_REPRODUCTION_UNVERIFIED" if cls in ("PRESENCE_ONLY", "UNVERIFIED") else env.ErrorCode.WORKFLOW_FAILED
                payload["errors"] = [{"code": code, "message": f"{cls}: {res.get('reason')}", "detail": res.get("diffs")}]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab lab experiment list --json"])

    @lab_exp_app.command("import-study")
    def lab_exp_import_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Ingest an existing V2 study's experiments into lab experiment records (read-only on study)."""
        from quantlab.lab.experiment_tools import import_study_experiments

        try:
            res = import_study_experiments(_store(ctx), research_id)
            payload = _ok(
                f"imported {res['imported']} experiment(s) from study {research_id}",
                run_id=research_id, data_version=res.get("data_version"),
                metrics={"imported": res["imported"], "n_errors": len(res.get("errors") or [])},
                warnings=res.get("warnings") or [],
                artifacts={"workspace": res["workspace"]},
                next_actions=[f"uv run quantlab lab experiment list --research-id {research_id} --json"],
                import_result=res,
            )
            if res.get("errors"):
                payload["success"] = False
                payload["status"] = "partial_or_conflict"
                payload["errors"] = [
                    {"code": "E_EXPERIMENT_CONFLICT", "message": e, "detail": None}
                    for e in res["errors"]
                ]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=["uv run quantlab research list --scope study --json"])

    # -------------------------------------------------------------- reports
    @lab_report_app.command("generate")
    def lab_report_generate_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        output: Path | None = typer.Option(None, "--output", "-o"),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Regenerate deterministic report artifacts from saved study artifacts.

        Example: quantlab lab report generate --id my_study --output report.html --json
        """
        from quantlab.lab.report_tools import generate_report

        try:
            res = generate_report(_store(ctx), research_id, output=output)
            payload = _ok(
                f"report regenerated for {research_id}",
                run_id=research_id, data_version=res.get("data_version"),
                metrics={"n_sections": res.get("n_sections"), "output_format": res.get("output_format")},
                artifacts=res.get("artifacts") or {},
                next_actions=[f"uv run quantlab lab report inspect --id {research_id} --json"],
                report=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=[f"uv run quantlab lab backtest results --id {research_id} --json"])

    @lab_report_app.command("inspect")
    def lab_report_inspect_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        section: str | None = typer.Option(None, "--section", help="Return one report section instead of the compact overview."),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Compact report inspection (headline/quality gate/limitations), or one section."""
        from quantlab.lab.report_tools import inspect_report

        try:
            res = inspect_report(_store(ctx), research_id, section=section)
            payload = _ok(
                f"report {research_id}: stage={res.get('research_stage')} gate={(res.get('quality_gate') or {}).get('status')}",
                run_id=research_id, data_version=res.get("data_version"),
                metrics=res.get("headline_metrics") or {},
                artifacts=res.get("artifacts") or {},
                warnings=res.get("known_limitations") or [],
                next_actions=[f"uv run quantlab lab report export --id {research_id} --format all --json"],
                report=res,
            )
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=[f"uv run quantlab lab backtest results --id {research_id} --json"])

    @lab_report_app.command("export")
    def lab_report_export_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        fmt: str = typer.Option("markdown", "--format", help="markdown | html | json | all"),
        output: Path | None = typer.Option(None, "--output", "-o"),
        full: bool = typer.Option(False, "--full", help="For --format json: export full multi-MB report.json."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Export report as markdown/html/json (compact summary by default; --full for full JSON)."""
        from quantlab.lab.report_tools import export_report

        try:
            res = export_report(_store(ctx), research_id, fmt=fmt, output=output, full=full)
            payload = _ok(
                f"report export {research_id}: {res['formats']}",
                run_id=research_id, data_version=res.get("data_version"), metrics={"formats": res["formats"]},
                artifacts=res.get("artifacts") or {},
                next_actions=[],
                export=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json, next_actions=[f"uv run quantlab lab report inspect --id {research_id} --json"])

    # -------------------------------------------------------------- quality
    @lab_quality_app.command("validate")
    def lab_quality_validate_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        strict: bool = typer.Option(False, "--strict"),
        reproduce_evidence: list[str] | None = typer.Option(None, "--reproduce-evidence", help="Explicit reproduction evidence JSON file/dir (repeatable); auto-discovery also runs."),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Validate study/workspace structure and required experiment fields."""
        from quantlab.lab.quality_tools import validate_research

        try:
            res = validate_research(_store(ctx), research_id, strict=strict, reproduce_evidence=reproduce_evidence)
            payload = _ok(
                f"validate {research_id}: {res['status']} ({len(res['errors'])} error(s), {len(res['warnings'])} warning(s))",
                run_id=research_id, data_version=res.get("data_version"), metrics={"valid": res["valid"], "n_errors": len(res["errors"]), "n_warnings": len(res["warnings"]), "n_checks": len(res.get("checks") or [])},
                warnings=res.get("warnings") or [],
                next_actions=res.get("next_actions") or [],
                validation=res,
            )
            if not res["valid"]:
                payload["success"] = False
                payload["errors"] = [{"code": "E_INVALID_RESEARCH", "message": e, "detail": None} for e in res["errors"]]
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json)

    @lab_quality_app.command("audit")
    def lab_quality_audit_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        strict: bool = typer.Option(False, "--strict", help="Exit non-zero when critical FAIL findings exist."),
        reproduce_evidence: list[str] | None = typer.Option(None, "--reproduce-evidence", help="Explicit reproduction evidence JSON file/dir (repeatable); auto-discovery also runs."),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Evidence-based research audit: look-ahead, survivorship, data version, splits, multiplicity, failures, synthetic, forward tuning, reproducibility.

        Example: quantlab lab quality audit --id my_study --json
        """
        from quantlab.lab.quality_tools import audit_research

        try:
            res = audit_research(_store(ctx), research_id, strict=strict, reproduce_evidence=reproduce_evidence)
            payload = _ok(
                f"audit {research_id}: {res['status']} ({res.get('finding_counts')})",
                run_id=research_id, data_version=res.get("data_version"), metrics={"status": res["status"], "counts": res.get("finding_counts"), "critical_failures": res.get("critical_failures")},
                warnings=res.get("warnings") or [],
                next_actions=res.get("next_actions") or [],
                status=str(res["status"]),
                audit=res,
            )
            if res.get("errors"):
                payload["success"] = False
                payload["errors"] = [{"code": "E_SPEC_NOT_FOUND", "message": e, "detail": None} for e in res["errors"]]
            elif strict and res.get("critical_failures"):
                payload["success"] = False
                payload["errors"] = [{"code": "E_QUALITY_GATE_FAILED", "message": f"critical findings FAIL: {res['critical_failures']}", "detail": res.get("findings")}]
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json)

    @lab_quality_app.command("bias-check")
    def lab_quality_bias_cmd(
        ctx: typer.Context,
        research_id: str = typer.Option(..., "--id"),
        strict: bool = typer.Option(False, "--strict"),
        reproduce_evidence: list[str] | None = typer.Option(None, "--reproduce-evidence", help="Explicit reproduction evidence JSON file/dir (repeatable); auto-discovery also runs."),
        output: Path | None = typer.Option(None, "--output", "-o", help="Write the JSON envelope to this path."),
        as_json: bool = typer.Option(False, "--json"),
    ) -> None:
        """Bias-focused subset of lab quality audit (look-ahead/survivorship/splits/tuning/synthetic)."""
        from quantlab.lab.quality_tools import bias_check_research

        try:
            res = bias_check_research(_store(ctx), research_id, strict=strict, reproduce_evidence=reproduce_evidence)
            payload = _ok(
                f"bias-check {research_id}: {res['status']} ({res.get('finding_counts')})",
                run_id=research_id, data_version=res.get("data_version"), metrics={"status": res["status"], "counts": res.get("finding_counts")},
                warnings=res.get("warnings") or [],
                next_actions=res.get("next_actions") or [],
                status=str(res["status"]),
                audit=res,
            )
            if res.get("errors"):
                payload["success"] = False
                payload["errors"] = [{"code": "E_SPEC_NOT_FOUND", "message": e, "detail": None} for e in res["errors"]]
            elif strict and res.get("critical_failures"):
                payload["success"] = False
                payload["errors"] = [{"code": "E_QUALITY_GATE_FAILED", "message": f"critical findings FAIL: {res['critical_failures']}", "detail": res.get("findings")}]
            env.emit(payload, as_json=as_json, json_path=output)
        except Exception as exc:  # noqa: BLE001
            _emit_error(exc, as_json=as_json)


def attach_lab_cli(app: typer.Typer, data_app: typer.Typer, factor_app: typer.Typer, research_app: typer.Typer | None = None) -> None:
    """Attach Phase 8.4.1 + 8.4.2 commands to the existing CLI (reuses existing state/store)."""
    _register_doctor(app)
    _register_data_extensions(data_app)
    _register_factor_extensions(factor_app)
    _register_lab_apps(app)
    from quantlab.lab.cli_custom import register_custom_commands

    if research_app is None:
        import quantlab.cli as _cli

        research_app = getattr(_cli, "research_app", None)
    register_custom_commands(factor_app, research_app)


__all__ = ["attach_lab_cli"]
