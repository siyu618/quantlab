"""quantlab command-line interface (Typer).

Commands:

    quantlab data init
    quantlab data sync
    quantlab data validate
    quantlab data status
    quantlab data query
    quantlab backtest run
    quantlab report generate
"""

import datetime as dt
import io
import json
import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import typer
from rich.console import Console
from rich.table import Table

from quantlab import __version__
from quantlab.backtest.config import BacktestConfig
from quantlab.backtest.runner import run_backtest_from_store
from quantlab.config import Settings
from quantlab.data.audit import collect_report, coverage_text, write_reports
from quantlab.data.fullmarket import FullMarketOptions, run_sync_all
from quantlab.data.status import collect_status, render_status_text, status_json
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.data.validate import run_validation
from quantlab.errors import QuantlabError
from quantlab.experiments import (
    compare_experiments,
    config_from_file,
    list_experiments,
    show_experiment,
)
from quantlab.factors import (
    FactorStore,
    PreprocessConfig,
    get_default_registry,
    list_all_factors,
    list_factors,
)
from quantlab.portfolio.config import (
    FactorAnalysisConfig,
    FactorComputeConfig,
    PortfolioConfig,
)
from quantlab.portfolio.runner import (
    run_factor_analysis_from_store,
    run_factor_compute_from_store,
    run_portfolio_from_store,
)
from quantlab.providers.akshare_provider import AKShareProvider
from quantlab.providers.call import RateLimiter, RetryConfig
from quantlab.report.html import generate_report
from quantlab.report.portfolio_html import generate_portfolio_report
from quantlab.storage.store import DataStore
from quantlab.strategies import list_strategies
from quantlab.timeutil import now_iso, parse_date, utc_now
from quantlab.universe.service import (
    universe_audit,
    universe_list,
    universe_show,
    universe_stats,
)
from quantlab.universe.universe import UniverseFilters

console = Console()
err_console = Console(stderr=True)


@dataclass
class AppState:
    settings: Settings
    retry: RetryConfig
    limiter: RateLimiter

    def store(self) -> DataStore:
        store = DataStore(self.settings)
        store.init()
        return store

    def read_store(self) -> DataStore:
        """Read-only store accessor: does not init schema, upsert gaps or refresh DuckDB."""
        return DataStore(self.settings)

    def provider(self) -> AKShareProvider:
        return AKShareProvider(retry=self.retry, limiter=self.limiter)


app = typer.Typer(
    name="quantlab",
    help="quantlab — AI-native quantitative research CLI (Phase 1: data infrastructure + daily backtest).",
    no_args_is_help=True,
    add_completion=False,
)
data_app = typer.Typer(help="Data warehouse commands (init, sync, validate, status, query).", no_args_is_help=True)
backtest_app = typer.Typer(help="Backtest commands (single-asset + config-driven portfolio + experiment ops).", no_args_is_help=True)
portfolio_app = typer.Typer(help="Multi-stock portfolio backtest commands (Phase 2).", no_args_is_help=True)
factor_app = typer.Typer(help="Factor framework: registry, compute/export/cache, diagnostics.", no_args_is_help=True)
universe_app = typer.Typer(help="Point-in-time dynamic stock universe commands.", no_args_is_help=True)
strategy_app = typer.Typer(help="Strategy registry commands.", no_args_is_help=True)
report_app = typer.Typer(help="Report commands.", no_args_is_help=True)
app.add_typer(data_app, name="data")
app.add_typer(backtest_app, name="backtest")
app.add_typer(portfolio_app, name="portfolio")
app.add_typer(factor_app, name="factor")
app.add_typer(universe_app, name="universe")
app.add_typer(strategy_app, name="strategy")
app.add_typer(report_app, name="report")


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"quantlab {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
    data_dir: Path | None = typer.Option(
        None, "--data-dir", envvar="QUANTLAB_DATA_DIR", help="Data directory (default: ./data)."
    ),
    artifacts_dir: Path | None = typer.Option(
        None,
        "--artifacts-dir",
        envvar="QUANTLAB_ARTIFACTS_DIR",
        help="Artifacts directory (default: ./artifacts).",
    ),
    min_interval: float = typer.Option(
        1.0, "--min-interval", help="Minimum seconds between provider HTTP calls."
    ),
    max_attempts: int = typer.Option(3, "--max-attempts", help="Retry attempts for transient errors."),
    retry_delay: float = typer.Option(1.0, "--retry-delay", help="Base backoff seconds."),
    rate_limit_delay: float = typer.Option(
        15.0, "--rate-limit-delay", help="Base backoff seconds for provider rate-limit errors."
    ),
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    ctx.obj = AppState(
        settings=Settings(data_dir=data_dir, artifacts_dir=artifacts_dir),
        retry=RetryConfig(
            max_attempts=max_attempts,
            base_delay=retry_delay,
            rate_limit_base_delay=rate_limit_delay,
        ),
        limiter=RateLimiter(min_interval_s=min_interval),
    )


def _state(ctx: typer.Context) -> AppState:
    if not isinstance(ctx.obj, AppState):
        raise typer.BadParameter("CLI state not initialised")
    return ctx.obj


def _parse_optional_date(value: str | None, name: str) -> dt.date | None:
    if value is None or not str(value).strip():
        return None
    try:
        return parse_date(value)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint=name) from exc


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [tok.strip() for tok in value.split(",") if tok.strip()]


def _print_json(payload: Any) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _is_v2_spec_file(path: Path | str | None) -> bool:
    if path is None:
        return False
    try:
        import yaml

        text = Path(path).read_text(encoding="utf-8")
        data = json.loads(text) if Path(path).suffix.lower() == ".json" else yaml.safe_load(text)
        return isinstance(data, dict) and data.get("apiVersion") == "quantlab/v2"
    except Exception:  # noqa: BLE001
        return False


def _v2_emit(ctx: typer.Context, payload_fn: Any, as_json: bool) -> bool:  # noqa: ARG001
    return bool(as_json)


def _load_v2_or_fail(store: Any, config: Path) -> dict[str, Any]:
    from quantlab.engine.spec_v2 import load_spec_v2

    spec = load_spec_v2(config)
    spec.pop("_config_path", None)
    return spec


def _v2_registered(store: Any, research_id: str | None) -> bool:
    if not research_id:
        return False
    try:
        from quantlab.engine import registry as ereg

        return ereg.get_spec_record(store, research_id) is not None
    except Exception:  # noqa: BLE001
        return False


def _frame_to_string(frame: pl.DataFrame, fmt: str) -> str:
    if fmt == "csv":
        buf = io.StringIO()
        frame.write_csv(buf)
        return buf.getvalue().rstrip("\n")
    if fmt == "json":
        return frame.write_json()
    table = Table(show_header=True, header_style="bold", row_styles=["", "dim"])
    for col in frame.columns:
        table.add_column(col, overflow="fold")
    for row in frame.iter_rows():
        table.add_row(*["" if v is None else str(v) for v in row])
    console.print(table)
    return ""


# ----------------------------------------------------------------- data init
@data_app.command("init")
def data_init(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Initialise the data directory, metadata DB, DuckDB views and known gaps."""
    state = _state(ctx)
    store = DataStore(state.settings)
    info = store.init()
    if as_json:
        _print_json(info)
        return
    console.print("[bold]quantlab data init[/bold]")
    console.print(f"  data dir:         {info['data_dir']}")
    console.print(f"  metadata (sqlite): {info['meta_db']}")
    console.print(f"  query (duckdb):   {info['duckdb']}")
    console.print(f"  standardized:     {info['standardized_dir']} (parquet)")
    console.print(f"  raw:              {info['raw_dir']} (parquet)")
    console.print(f"  known data gaps recorded: {info['known_gaps']}")
    console.print(
        "Next: [bold]quantlab data sync --datasets all --etf-symbols 510300 "
        "--start 2024-01-01 --end 2024-12-31[/bold]"
    )


# ----------------------------------------------------------------- data sync
@data_app.command("sync")
def data_sync(
    ctx: typer.Context,
    datasets: str = typer.Option(
        "all",
        "--datasets",
        "-d",
        help="Comma-separated: all, reference, bars, factors, status, or dataset names.",
    ),
    stock_symbols: str = typer.Option("", "--stock-symbols", help="Comma-separated stock codes (e.g. 600519,000001)."),
    etf_symbols: str = typer.Option("", "--etf-symbols", help="Comma-separated ETF codes (e.g. 510300)."),
    index_symbols: str = typer.Option("", "--index-symbols", help="Comma-separated index codes (e.g. 000300)."),
    start: str | None = typer.Option(None, "--start", help="Start date YYYY-MM-DD."),
    end: str | None = typer.Option(None, "--end", help="End date YYYY-MM-DD."),
    full: bool = typer.Option(False, "--full", help="Refetch full requested ranges (ignore existing coverage)."),
    resume: bool = typer.Option(False, "--resume", help="Skip tasks whose checkpoint is done; retry partial/failed."),
    refresh_days: int = typer.Option(0, "--refresh-days", help="Refetch this many trailing days (bar datasets)."),
    suspension_dates: str = typer.Option("", "--suspension-dates", help="Extra YYYYMMDD dates for Baidu suspension calendar."),
    snapshot_dates: str = typer.Option(
        "",
        "--snapshot-dates",
        help="Comma-separated YYYY-MM-DD dates for Phase 3.2 snapshot datasets (industry_csrc, index_constituents).",
    ),
    limit_days: int = typer.Option(10, "--limit-days", help="Most recent eligible limit-pool dates to fetch."),
    refresh_factors: bool = typer.Option(
        False, "--refresh-factors", help="Refetch factor/dividend snapshots even if present."
    ),
    failed_only: bool = typer.Option(
        False, "--failed-only", help="Only rerun tasks whose latest checkpoint failed/partial."
    ),
    concurrency: int = typer.Option(1, "--concurrency", help="Concurrent provider worker threads."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Sync datasets from AKShare into raw + standardized Parquet (incremental, resumable)."""
    state = _state(ctx)
    store = state.store()
    start_d = _parse_optional_date(start, "--start")
    end_d = _parse_optional_date(end, "--end")
    options = SyncOptions(
        datasets=[datasets],
        stock_symbols=_split_csv(stock_symbols),
        etf_symbols=_split_csv(etf_symbols),
        index_symbols=_split_csv(index_symbols),
        start=start_d,
        end=end_d,
        full=full,
        resume=resume,
        refresh_days=refresh_days,
        suspension_dates=_split_csv(suspension_dates),
        snapshot_dates=_split_csv(snapshot_dates),
        limit_days=limit_days,
        refresh_factors=refresh_factors,
        failed_only=failed_only,
        concurrency=concurrency,
    )
    provider = state.provider()
    try:
        summary = run_sync(store, provider, options)
    except QuantlabError as exc:
        err_console.print(f"[red]sync error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(summary)
    else:
        console.print(f"[bold]quantlab data sync[/bold] run_id={summary['run_id']}")
        console.print(
            f"  status={summary['status']}  data_version={summary['data_version']}  "
            f"tasks={summary['tasks_total']}  counts={summary['counts']}"
        )
        for t in summary["tasks"]:
            detail = ""
            if t.get("written"):
                detail = (
                    f" rows_in={t.get('rows_in')} rows_after={t.get('rows_after')} "
                    f"net_new={t.get('net_new')}"
                )
            elif t.get("detail"):
                detail = f" {t['detail']}"
            if t.get("errors"):
                detail += f" errors={t['errors'][:2]}"
            console.print(f"  - {t['dataset']:<15} {t['partition_key']:<26} {t['status']}{detail}")
        if summary.get("limit_status_plan"):
            plan = summary["limit_status_plan"]
            console.print(f"  limit_status: {plan['status']} {plan['detail']}")
        gaps_now = store.db.list_gaps()
        console.print(f"  recorded gaps: {len(gaps_now)} (see `quantlab data status`)")
    if summary["status"] != "succeeded":
        err_console.print(
            "[yellow]Sync finished with partial/failed tasks. "
            "Re-run with `--resume` to retry unfinished tasks.[/yellow]"
        )
        raise typer.Exit(code=1)


# ------------------------------------------------------------- data validate
@data_app.command("validate")
def data_validate(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON report."),
    strict: bool = typer.Option(False, "--strict", help="Treat warnings as failure."),
    show_info: bool = typer.Option(False, "--show-info", help="Also print info-level checks."),
) -> None:
    """Run data quality checks and store a validation report."""
    state = _state(ctx)
    store = state.store()
    report = run_validation(store)
    if as_json:
        _print_json(report.to_dict())
    else:
        console.print(f"[bold]quantlab data validate[/bold]  {report.validation_id}")
        console.print(
            f"  status={report.status}  errors={report.errors}  warnings={report.warnings}  "
            f"infos={report.infos}  data_version={report.data_version}"
        )
        shown = 0
        for c in report.checks:
            if c.severity == "info" and not show_info:
                continue
            if c.severity in ("error", "info"):
                style = "red" if c.severity == "error" else "dim"
            else:
                style = "yellow"
            line = f"  [{c.severity}] {c.dataset} :: {c.check} — {c.message}"
            if style == "dim":
                console.print(line, style="dim")
            elif style == "red":
                console.print(line, style="red")
            else:
                console.print(line, style="yellow")
            shown += 1
        if not shown:
            console.print("  no errors or warnings")
        console.print(f"  report saved under {store.data_dir / 'reports'}")
    failed = report.errors > 0 or (strict and report.warnings > 0)
    if failed:
        raise typer.Exit(code=1)


# --------------------------------------------------------------- data status
@data_app.command("status")
def data_status(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
    runs: int = typer.Option(5, "--runs", help="Number of recent runs to show."),
) -> None:
    """Show warehouse coverage, data version, gaps and recent runs."""
    state = _state(ctx)
    store = state.read_store()
    status = collect_status(store, recent_runs=runs)
    if as_json:
        typer.echo(status_json(status))
    else:
        console.print(render_status_text(status))


# ---------------------------------------------------------------- data query
@data_app.command("query")
def data_query(
    ctx: typer.Context,
    sql: str | None = typer.Argument(None, help="SQL query against DuckDB views (e.g. SELECT ...)."),
    dataset: str | None = typer.Option(None, "--dataset", help="Dataset/view name for a simple filtered query."),
    symbol: str | None = typer.Option(None, "--symbol", help="Filter by symbol."),
    start: str | None = typer.Option(None, "--start", help="Filter date >= YYYY-MM-DD."),
    end: str | None = typer.Option(None, "--end", help="Filter date <= YYYY-MM-DD."),
    limit: int = typer.Option(100, "--limit", help="Row limit (0 = no limit)."),
    fmt: str = typer.Option("table", "--format", help="table | csv | json"),
    list_datasets: bool = typer.Option(False, "--list", help="List available DuckDB views."),
) -> None:
    """Query standardized data via DuckDB (read-only, no view refresh/metadata writes)."""
    from quantlab.data.query import build_dataset_sql

    state = _state(ctx)
    store = state.read_store()
    if fmt not in ("table", "csv", "json"):
        raise typer.BadParameter("--format must be one of table, csv, json")
    if list_datasets:
        views = store.available_views_readonly()
        if fmt == "json":
            _print_json({"views": views})
        else:
            console.print("Available views: " + (", ".join(views) if views else "(none — run data sync)"))
        return
    try:
        if sql:
            frame = store.run_sql_readonly(sql)
        elif dataset:
            query_sql = build_dataset_sql(
                dataset,
                symbol=symbol,
                start=_parse_optional_date(start, "--start"),
                end=_parse_optional_date(end, "--end"),
                limit=limit if limit > 0 else None,
            )
            frame = store.run_sql_readonly(query_sql)
        else:
            raise typer.BadParameter("provide a SQL query argument, --dataset, or --list")
    except (QuantlabError, FileNotFoundError, ValueError) as exc:
        err_console.print(f"[red]query error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    rendered = _frame_to_string(frame, fmt)
    if rendered:
        typer.echo(rendered)


# ------------------------------------------------------- sync-all / update
def _new_job_id(prefix: str) -> str:
    return f"{prefix}_{utc_now().strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"


def _pid_alive(pid: int | None) -> bool | None:
    if not pid:
        return None
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None


def _job_status_payload(job: dict[str, Any]) -> dict[str, Any]:
    payload = dict(job)
    alive = _pid_alive(job.get("pid"))
    payload["process_alive"] = alive
    if job.get("status") == "running" and alive is False:
        payload["derived_status"] = "interrupted"
    else:
        payload["derived_status"] = job.get("status")
    prog = job.get("progress") or {}
    total = prog.get("total") or 0
    completed = prog.get("completed") or 0
    payload["percent"] = round(100.0 * completed / total, 2) if total else None
    return payload


def _render_job_status(p: dict[str, Any]) -> str:
    prog = p.get("progress") or {}
    lines = [
        f"job_id:    {p['job_id']}",
        f"command:   {p['command']}",
        f"status:    {p['derived_status']}" + (f" (pid={p.get('pid')})" if p.get("pid") else ""),
        f"started:   {p.get('started_at')}  finished: {p.get('finished_at') or '-'}",
        f"phase:     {prog.get('phase', '-')}",
    ]
    total = prog.get("total") or 0
    completed = prog.get("completed") or 0
    if total:
        lines.append(
            f"progress:  {completed}/{total} ({100.0 * completed / total:.1f}%) "
            f"elapsed={prog.get('elapsed_s', '-')}s eta={prog.get('eta_s', '-')}s"
        )
    else:
        lines.append(f"progress:  {completed}/{total}")
    if prog.get("counts"):
        lines.append(f"counts:    {prog['counts']}")
    if prog.get("phases_done"):
        lines.append(f"phases:    {prog['phases_done']}")
    if p.get("log_path"):
        lines.append(f"log:       {p['log_path']}")
    if p.get("error"):
        lines.append(f"error:     {p['error']}")
    if p["derived_status"] == "interrupted":
        lines.append(
            "note:      process is no longer running; rerun with `--resume` to continue "
            "(completed checkpoints are skipped)."
        )
    return "\n".join(lines)


def _spawn_background(
    state: AppState,
    *,
    subcommand: str,
    child_args: list[str],
    job_id: str,
    command_label: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    logs_dir = state.settings.artifacts_dir / "jobs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / f"{job_id}.log"
    global_args = [
        "--data-dir",
        str(state.settings.data_dir),
        "--artifacts-dir",
        str(state.settings.artifacts_dir),
        "--min-interval",
        str(state.limiter.min_interval_s),
        "--max-attempts",
        str(state.retry.max_attempts),
        "--retry-delay",
        str(state.retry.base_delay),
        "--rate-limit-delay",
        str(state.retry.rate_limit_base_delay),
    ]
    cmd = [
        sys.executable,
        "-m",
        "quantlab",
        *global_args,
        *subcommand.split(),
        *child_args,
        "--job-id",
        job_id,
    ]
    env = os.environ.copy()
    env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
    env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
    store = state.store()
    store.db.create_job(
        job_id=job_id,
        command=command_label,
        started_at=now_iso(),
        params=params,
        pid=None,
        log_path=str(log_path),
        status="running",
    )
    with open(log_path, "ab") as logf:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=env,
            cwd=os.getcwd(),
        )
    store.db.update_job(
        job_id, pid=proc.pid, progress={"phase": "launched", "pid": proc.pid}, heartbeat_at=now_iso()
    )
    return {
        "job_id": job_id,
        "pid": proc.pid,
        "log_path": str(log_path),
        "command": cmd,
        "status": "running",
    }


def _run_sync_all_command(
    ctx: typer.Context,
    *,
    update_mode: bool,
    start: str,
    end: str | None,
    concurrency: int,
    resume: bool,
    failed_only: bool,
    full: bool,
    delisted: bool,
    stock_symbols: str,
    stock_limit: int | None,
    etf_symbols: str,
    index_symbols: str,
    refresh_days: int,
    refresh_factors: bool,
    limit_days: int,
    datasets: str,
    background: bool,
    status: bool,
    job_id: str | None,
    as_json: bool,
) -> None:
    state = _state(ctx)
    store = state.store()
    command_label = "data update" if update_mode else "data sync-all"
    if status:
        job = store.db.get_job(job_id) if job_id else store.db.latest_job(command_label)
        if job is None:
            if job_id:
                err_console.print(f"[red]job not found:[/red] {job_id}")
                raise typer.Exit(code=1)
            console.print("No sync jobs recorded yet.")
            return
        payload = _job_status_payload(job)
        if as_json:
            _print_json(payload)
        else:
            typer.echo(_render_job_status(payload))
        return

    start_d = _parse_optional_date(start, "--start") or dt.date(2015, 1, 1)
    end_d = _parse_optional_date(end, "--end")
    if start_d > (end_d or dt.date.max):
        raise typer.BadParameter("--start is after --end")
    if concurrency < 1:
        raise typer.BadParameter("--concurrency must be >= 1")

    fm_options = FullMarketOptions(
        start=start_d,
        end=end_d,
        concurrency=concurrency,
        resume=resume,
        failed_only=failed_only,
        full=full,
        include_delisted=delisted,
        stock_symbols=_split_csv(stock_symbols) or None,
        stock_limit=stock_limit,
        etf_symbols=_split_csv(etf_symbols) or None,
        index_symbols=_split_csv(index_symbols) or None,
        refresh_days=refresh_days,
        refresh_factors=refresh_factors,
        limit_days=limit_days,
        datasets=_split_csv(datasets) or ["all"],
        update_mode=update_mode,
    )
    params = {
        "start": str(start_d),
        "end": str(end_d) if end_d else None,
        "concurrency": concurrency,
        "resume": resume,
        "failed_only": failed_only,
        "full": full,
        "include_delisted": delisted,
        "stock_symbols": _split_csv(stock_symbols) or None,
        "stock_limit": stock_limit,
        "etf_symbols": _split_csv(etf_symbols) or None,
        "index_symbols": _split_csv(index_symbols) or None,
        "refresh_days": refresh_days,
        "refresh_factors": refresh_factors,
        "limit_days": limit_days,
        "datasets": _split_csv(datasets) or ["all"],
        "update_mode": update_mode,
    }

    if background:
        job_id = job_id or _new_job_id("update" if update_mode else "syncall")
        child_args: list[str] = [
            "--start",
            str(start_d),
            "--concurrency",
            str(concurrency),
            "--limit-days",
            str(limit_days),
            "--datasets",
            datasets,
            "--refresh-days",
            str(refresh_days),
        ]
        if end_d:
            child_args += ["--end", str(end_d)]
        if resume:
            child_args.append("--resume")
        if failed_only:
            child_args.append("--failed-only")
        if full:
            child_args.append("--full")
        if not delisted:
            child_args.append("--no-delisted")
        if stock_symbols:
            child_args += ["--stock-symbols", stock_symbols]
        if stock_limit is not None:
            child_args += ["--stock-limit", str(stock_limit)]
        if etf_symbols:
            child_args += ["--etf-symbols", etf_symbols]
        if index_symbols:
            child_args += ["--index-symbols", index_symbols]
        if update_mode:
            child_args.append("--refresh-factors" if refresh_factors else "--no-refresh-factors")
        elif refresh_factors:
            child_args.append("--refresh-factors")
        info = _spawn_background(
            state,
            subcommand="data update" if update_mode else "data sync-all",
            child_args=child_args,
            job_id=job_id,
            command_label=command_label,
            params=params,
        )
        if as_json:
            _print_json(info)
        else:
            console.print(f"[bold]Started background job[/bold] job_id={info['job_id']} pid={info['pid']}")
            console.print(f"  log: {info['log_path']}")
            console.print(
                f"  status: quantlab data {'update' if update_mode else 'sync-all'} --status "
                f"--job-id {info['job_id']}"
            )
            console.print(
                f"  resume: quantlab data {'update' if update_mode else 'sync-all'} --resume "
                f"(or pass the same options again after interruption)"
            )
        return

    job_id = job_id or _new_job_id("update" if update_mode else "syncall")
    existing = store.db.get_job(job_id)
    if existing:
        store.db.update_job(
            job_id, status="running", pid=os.getpid(), heartbeat_at=now_iso(), error=None
        )
    else:
        store.db.create_job(
            job_id=job_id,
            command=command_label,
            started_at=now_iso(),
            params=params,
            pid=os.getpid(),
            status="running",
        )
    provider = state.provider()
    try:
        summary = run_sync_all(store, provider, fm_options, job_id=job_id)
    except QuantlabError as exc:
        store.db.update_job(
            job_id, status="failed", error=f"{type(exc).__name__}: {exc}", finished_at=now_iso()
        )
        err_console.print(f"[red]sync-all error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    except Exception as exc:  # noqa: BLE001
        store.db.update_job(
            job_id, status="failed", error=f"{type(exc).__name__}: {exc}", finished_at=now_iso()
        )
        raise
    last_run = summary["phases"][-1]["run_id"] if summary["phases"] else None
    store.db.update_job(
        job_id,
        status=summary["status"],
        progress=summary["state"],
        finished_at=summary["finished_at"],
        run_id=last_run,
    )
    payload = {"job_id": job_id, **summary}
    if as_json:
        _print_json(payload)
    else:
        console.print(
            f"[bold]quantlab {command_label}[/bold] job_id={job_id} status={summary['status']} "
            f"data_version={summary['data_version']}"
        )
        console.print(
            f"  window: {summary['start']}..{summary['end']}  concurrency={summary['concurrency']}  "
            f"universe={summary['universe']}"
        )
        for ps in summary["phases"]:
            console.print(
                f"  - phase {ps['phase']:<16} status={ps['status']:<9} tasks={ps['tasks_total']} "
                f"counts={ps['counts']} run_id={ps['run_id']}"
            )
        console.print(f"  report: {summary.get('report_path')}")
        console.print(f"  elapsed: {summary['state'].get('elapsed_s')}s")
    if summary["status"] != "succeeded":
        err_console.print(
            "[yellow]Some tasks failed or were partial. Re-run with `--resume` "
            "(or `--failed-only`) to retry unfinished tasks.[/yellow]"
        )
        raise typer.Exit(code=1)


@data_app.command("sync-all")
def data_sync_all(
    ctx: typer.Context,
    start: str = typer.Option("2015-01-01", "--start", help="Start date YYYY-MM-DD."),
    end: str | None = typer.Option(None, "--end", help="End date (default: latest closed trading day)."),
    concurrency: int = typer.Option(4, "--concurrency", help="Concurrent provider worker threads."),
    resume: bool = typer.Option(False, "--resume", help="Skip tasks whose checkpoint is done."),
    failed_only: bool = typer.Option(False, "--failed-only", help="Rerun only failed/partial tasks."),
    full: bool = typer.Option(False, "--full", help="Refetch full ranges/snapshots."),
    delisted: bool = typer.Option(True, "--delisted/--no-delisted", help="Include delisted stocks."),
    stock_symbols: str = typer.Option("", "--stock-symbols", help="Explicit stock symbols (overrides universe)."),
    stock_limit: int | None = typer.Option(None, "--stock-limit", help="Limit universe to first N stocks."),
    etf_symbols: str = typer.Option("", "--etf-symbols", help="Explicit ETF symbols."),
    index_symbols: str = typer.Option("", "--index-symbols", help="Explicit index symbols."),
    refresh_days: int = typer.Option(0, "--refresh-days", help="Trailing overlap days for bar refresh."),
    refresh_factors: bool = typer.Option(False, "--refresh-factors", help="Refetch factor/dividend snapshots."),
    limit_days: int = typer.Option(30, "--limit-days", help="Recent limit-pool dates to fetch."),
    datasets: str = typer.Option("all", "--datasets", help="Tokens: all, reference, stocks, etfs, indices, status, limits, bars, factors."),
    background: bool = typer.Option(False, "--background", help="Run detached in a background process."),
    status: bool = typer.Option(False, "--status", help="Show job status instead of running."),
    job_id: str | None = typer.Option(None, "--job-id", help="Job id (for --status or to attach a running job)."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Full-market historical sync (all exchanges, delisted names, ETFs, indices)."""
    _run_sync_all_command(
        ctx,
        update_mode=False,
        start=start,
        end=end,
        concurrency=concurrency,
        resume=resume,
        failed_only=failed_only,
        full=full,
        delisted=delisted,
        stock_symbols=stock_symbols,
        stock_limit=stock_limit,
        etf_symbols=etf_symbols,
        index_symbols=index_symbols,
        refresh_days=refresh_days,
        refresh_factors=refresh_factors,
        limit_days=limit_days,
        datasets=datasets,
        background=background,
        status=status,
        job_id=job_id,
        as_json=as_json,
    )


@data_app.command("update")
def data_update(
    ctx: typer.Context,
    start: str = typer.Option("2015-01-01", "--start", help="Earliest date for new symbols."),
    end: str | None = typer.Option(None, "--end", help="End date (default: latest closed trading day)."),
    concurrency: int = typer.Option(4, "--concurrency", help="Concurrent provider worker threads."),
    resume: bool = typer.Option(False, "--resume", help="Skip tasks whose checkpoint is done."),
    failed_only: bool = typer.Option(False, "--failed-only", help="Rerun only failed/partial tasks."),
    delisted: bool = typer.Option(True, "--delisted/--no-delisted", help="Include delisted stocks."),
    stock_symbols: str = typer.Option("", "--stock-symbols", help="Explicit stock symbols (overrides universe)."),
    stock_limit: int | None = typer.Option(None, "--stock-limit", help="Limit universe to first N stocks."),
    etf_symbols: str = typer.Option("", "--etf-symbols", help="Explicit ETF symbols."),
    index_symbols: str = typer.Option("", "--index-symbols", help="Explicit index symbols."),
    refresh_days: int = typer.Option(5, "--refresh-days", help="Trailing overlap days for bars."),
    refresh_factors: bool = typer.Option(True, "--refresh-factors/--no-refresh-factors", help="Refetch factor/dividend snapshots."),
    limit_days: int = typer.Option(30, "--limit-days", help="Recent limit-pool dates to fetch."),
    datasets: str = typer.Option("all", "--datasets", help="Tokens: all, reference, stocks, etfs, indices, status, limits."),
    background: bool = typer.Option(False, "--background", help="Run detached in a background process."),
    status: bool = typer.Option(False, "--status", help="Show job status instead of running."),
    job_id: str | None = typer.Option(None, "--job-id", help="Job id (for --status or to attach a running job)."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Daily incremental update to the latest closed trading day."""
    _run_sync_all_command(
        ctx,
        update_mode=True,
        start=start,
        end=end,
        concurrency=concurrency,
        resume=resume,
        failed_only=failed_only,
        full=False,
        delisted=delisted,
        stock_symbols=stock_symbols,
        stock_limit=stock_limit,
        etf_symbols=etf_symbols,
        index_symbols=index_symbols,
        refresh_days=refresh_days,
        refresh_factors=refresh_factors,
        limit_days=limit_days,
        datasets=datasets,
        background=background,
        status=status,
        job_id=job_id,
        as_json=as_json,
    )


# ------------------------------------------------ coverage / audit / versions
@data_app.command("coverage")
def data_coverage(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
    report: bool = typer.Option(False, "--report", help="Write Markdown + HTML + JSON reports under artifacts."),
    output_dir: Path | None = typer.Option(None, "--output-dir", help="Report output directory."),
) -> None:
    """Show warehouse coverage; optionally write Markdown/HTML reports."""
    state = _state(ctx)
    store = state.read_store()
    rep = collect_report(store)
    paths = None
    if report:
        paths = write_reports(store, rep, kind="data_coverage", output_dir=output_dir)
    if as_json:
        _print_json({"report": rep, "paths": paths} if report else rep)
        return
    typer.echo(coverage_text(rep))
    if paths:
        console.print(f"\nReports written:\n  markdown: {paths['markdown']}\n  html:     {paths['html']}\n  json:     {paths['json']}")


@data_app.command("readiness")
def data_readiness_cmd(
    ctx: typer.Context,
    date: str = typer.Option("auto", "--date", help="Expected trading date (auto = today CST or latest calendar day)."),
    write: bool = typer.Option(False, "--write", help="Write readiness JSON report under artifacts/paper/readiness/."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Per-trading-day, per-dataset readiness (never just MAX(stock_bars.date))."""
    from quantlab.operations.readiness import assess_readiness, write_readiness_report
    from quantlab.paper.util import cst_now

    try:
        store = _state(ctx).read_store()
        if date == "auto":
            from quantlab.paper.data import MarketData

            cal = MarketData(store).calendar()
            today = cst_now().date()
            past = [d for d in cal if d <= today]
            day = past[-1] if past else today
        else:
            day = dt.date.fromisoformat(date)
        rep = assess_readiness(store, day)
        path = write_readiness_report(store, rep) if write else None
    except Exception as exc:  # noqa: BLE001
        _p35_error("data readiness", exc)
        return
    out = dict(rep)
    if path is not None:
        out["report_path"] = str(path)
    if as_json:
        _print_json(out)
    else:
        console.print(f"readiness {rep['expected_trading_date']}: overall={rep['overall_status']} data_version={rep['data_version']}")
        for name, r in rep["datasets"].items():
            console.print(f"  {name:<18} {r['readiness_status']:<20} {r['received_symbols']}/{r['expected_symbols']} missing={len(r['missing_symbols'])} invalid={r['invalid_rows']} dup={r['duplicate_rows']} latest={r['latest_date']} {r['reason']}")


@data_app.command("calendar-check")
def data_calendar_check_cmd(
    ctx: typer.Context,
    year: int = typer.Option(2026, "--year", help="Reference year for rollover validation."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate trade calendar weekends, holidays, 2026 last day / 2027 first day and year rollover."""
    from quantlab.operations.readiness import validate_calendar

    try:
        rep = validate_calendar(_state(ctx).read_store(), reference_year=year)
    except Exception as exc:  # noqa: BLE001
        _p35_error("data calendar-check", exc)
        return
    _print_json(rep) if as_json else console.print(f"calendar ok={rep['ok']} last_2026={rep.get('last_trading_day_2026')} first_2027={rep.get('first_trading_day_2027')} issues={rep['issues']}")


@data_app.command("audit")
def data_audit(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
    write_report: bool = typer.Option(True, "--report/--no-report", help="Write Markdown + HTML + JSON reports under artifacts."),
    output_dir: Path | None = typer.Option(None, "--output-dir", help="Report output directory."),
) -> None:
    """Run a full data-quality audit and write Markdown + HTML reports."""
    state = _state(ctx)
    store = state.read_store()
    rep = collect_report(store)
    paths = write_reports(store, rep, kind="data_audit", output_dir=output_dir) if write_report else None
    if as_json:
        _print_json({"report": rep, "paths": paths} if write_report else rep)
        return
    typer.echo(coverage_text(rep))
    issues = rep["issues"]
    console.print(f"\nUnresolved issues / recorded gaps: {len(issues)}")
    for it in issues[:15]:
        console.print(f"  - [{it['kind']}] {it.get('dataset', '-')}/{it.get('code', '-')}: {it['message'][:160]}")
    if len(issues) > 15:
        console.print(f"  ... {len(issues) - 15} more (see report)")
    if paths:
        console.print(f"\nReports written:\n  markdown: {paths['markdown']}\n  html:     {paths['html']}\n  json:     {paths['json']}")


@data_app.command("versions")
def data_versions(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", help="Number of versions to show."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """List recorded data versions (restorable via `data restore --version`)."""
    state = _state(ctx)
    store = state.read_store()
    current = store.compute_data_version(record=False)
    versions = store.db.list_data_versions(limit=limit)
    for v in versions:
        v["is_current"] = v["version_id"] == current
    if as_json:
        _print_json({"current_data_version": current, "versions": versions})
        return
    console.print(f"Current data version: {current}")
    table = Table(show_header=True, header_style="bold")
    for col in ("version_id", "created_at", "run_id", "current", "note"):
        table.add_column(col)
    for v in versions:
        table.add_row(
            v["version_id"],
            v["created_at"],
            v.get("run_id") or "-",
            "yes" if v["is_current"] else "",
            (v.get("note") or "")[:80],
        )
    console.print(table)
    console.print("Restore a version with: quantlab data restore --version <version_id>")


@data_app.command("restore")
def data_restore(
    ctx: typer.Context,
    version: str = typer.Option(..., "--version", help="Data version id to restore (dv_...)."),
    note: str | None = typer.Option(None, "--note", help="Optional note recorded on the restore run."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Restore the standardized warehouse to a previously recorded data version."""
    state = _state(ctx)
    store = state.store()
    try:
        summary = store.restore_version(version, note=note)
    except QuantlabError as exc:
        err_console.print(f"[red]restore error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(summary)
    else:
        console.print(
            f"[bold]quantlab data restore[/bold] run_id={summary['run_id']} "
            f"version={summary['version_id']} restored={summary['restored_partitions']} "
            f"removed={summary['removed_partitions']}"
        )
        console.print(f"  current data version: {summary['data_version']} (verified)")


# -------------------------------------------------------------- backtest run
def _portfolio_payload(result) -> dict[str, Any]:
    return {
        "run_id": result.run_id,
        "run_kind": "portfolio",
        "artifacts_dir": str(result.artifacts_dir),
        "report_path": str(result.report_path) if result.report_path else None,
        "config_hash": result.config_hash,
        "input_hash": result.input_hash,
        "data_version": result.data_version,
        "factor_version": result.factor_version,
        "metrics": result.metrics,
        "benchmark_metrics": result.benchmark_metrics,
        "comparison": result.comparison,
        "yearly_returns": result.yearly_returns,
        "monthly_returns": result.monthly_returns,
        "sample_metrics": result.sample_metrics,
        "info": result.info,
        "notes": result.notes,
    }


def _render_portfolio_result(result) -> None:
    config = result.config
    console.print(f"[bold]quantlab portfolio run[/bold]  run_id={result.run_id}")
    console.print(
        f"  {config.strategy}  factor={config.factor or 'none'} lookback={config.lookback_days} "
        f"top_n={config.top_n} rebalance={config.rebalance}"
        + (f"(every {config.rebalance_every_n})" if config.rebalance == "every_n" else "")
        + f" max_weight={config.max_weight} cash_buffer={config.cash_buffer}"
    )
    console.print(
        f"  {config.start_date}..{config.end_date}  capital=CNY {config.initial_capital:,.0f}  "
        f"universe_mode={config.universe_mode}  cost_multiplier={config.cost_multiplier}"
    )
    console.print(
        f"  config_hash={result.config_hash}  input_hash={result.input_hash[:16]}…  "
        f"data_version={result.data_version}  factor_version={result.factor_version}"
    )
    ew = result.benchmark_metrics.get("equal_weight") or {}
    idx = result.benchmark_metrics.get("index")
    table = Table(show_header=True, header_style="bold")
    table.add_column("Metric")
    table.add_column("Strategy", justify="right")
    table.add_column("Equal-weight", justify="right")
    table.add_column(f"Index {config.benchmark_index or '-'}", justify="right")
    m = result.metrics

    def pct(x: Any) -> str:
        return "-" if x is None else f"{float(x) * 100:.2f}%"

    def num(x: Any) -> str:
        return "-" if x is None else f"{float(x):,.2f}"

    def ratio(x: Any) -> str:
        return "-" if x is None else f"{float(x):.3f}"

    rows = [
        ("Final NAV", num(m.get("final_nav")), num(ew.get("final_nav")), num(idx.get("final_nav")) if idx else "-"),
        ("Cumulative return", pct(m.get("cumulative_return")), pct(ew.get("cumulative_return")), pct(idx.get("cumulative_return")) if idx else "-"),
        ("Annualized return", pct(m.get("annualized_return")), pct(ew.get("annualized_return")), pct(idx.get("annualized_return")) if idx else "-"),
        ("Annualized volatility", pct(m.get("annualized_volatility")), pct(ew.get("annualized_volatility")), pct(idx.get("annualized_volatility")) if idx else "-"),
        ("Sharpe", ratio(m.get("sharpe")), ratio(ew.get("sharpe")), ratio(idx.get("sharpe")) if idx else "-"),
        ("Sortino", ratio(m.get("sortino")), ratio(ew.get("sortino")), ratio(idx.get("sortino")) if idx else "-"),
        ("Calmar", ratio(m.get("calmar")), ratio(ew.get("calmar")), ratio(idx.get("calmar")) if idx else "-"),
        ("Max drawdown", pct(m.get("max_drawdown")), pct(ew.get("max_drawdown")), pct(idx.get("max_drawdown")) if idx else "-"),
        ("Max DD duration / recovery days", f"{m.get('max_drawdown_duration_days')} / {m.get('max_drawdown_recovery_days')}", "-", "-"),
        ("Turnover (annualized)", ratio(m.get("turnover_annualized")), "-", "-"),
        ("Trades / orders / rejected", f"{m.get('trade_count')} / {m.get('order_count')} / {m.get('rejected_order_count')}", "-", "-"),
        ("Commission CNY", num(m.get("total_commission")), "-", "-"),
        ("Stamp duty CNY", num(m.get("total_stamp_duty")), "-", "-"),
        ("Transfer fee CNY", num(m.get("total_transfer_fee")), "-", "-"),
        ("Slippage cost CNY", num(m.get("total_slippage_cost")), "-", "-"),
        ("Total costs CNY", num(m.get("total_costs")), "-", "-"),
        ("Dividends received CNY", num(m.get("dividends_received")), num(ew.get("dividends_received")), "-"),
        ("Exposure", pct(m.get("exposure")), pct(ew.get("exposure")), pct(idx.get("exposure")) if idx else "-"),
        ("Avg positions", ratio(m.get("avg_position_count")), "-", "-"),
        ("Annualized excess vs index", pct(((result.comparison.get("index") or {}).get("annualized_return_excess")) if idx else None), "-", "-"),
        ("Tracking error / IR vs index", f"{pct(((result.comparison.get('index') or {}).get('relative') or {}).get('tracking_error'))} / {ratio(((result.comparison.get('index') or {}).get('relative') or {}).get('information_ratio'))}" if idx else "-", "-", "-"),
    ]
    for r in rows:
        table.add_row(*r)
    console.print(table)
    if result.yearly_returns.get("strategy"):
        ytable = Table(show_header=True, header_style="bold", title="Calendar-year returns")
        ytable.add_column("Year")
        ytable.add_column("Strategy", justify="right")
        ytable.add_column("Equal-weight", justify="right")
        ytable.add_column("Index", justify="right")
        ys = result.yearly_returns.get("strategy", {})
        for y in sorted(ys):
            ytable.add_row(
                y,
                pct(ys.get(y)),
                pct(result.yearly_returns.get("equal_weight", {}).get(y)),
                pct(result.yearly_returns.get("index", {}).get(y)),
            )
        console.print(ytable)
    if result.sample_metrics:
        stable = Table(show_header=True, header_style="bold", title="Sample splits")
        stable.add_column("Sample")
        stable.add_column("Window")
        stable.add_column("Strategy cum.", justify="right")
        stable.add_column("Annualized", justify="right")
        stable.add_column("Max DD", justify="right")
        stable.add_column("Sharpe", justify="right")
        stable.add_column("Index cum.", justify="right")
        for key, label in (("in_sample", "in-sample"), ("out_of_sample", "out-of-sample")):
            block = result.sample_metrics.get(key)
            if not block:
                continue
            s = block.get("strategy") or {}
            i = block.get("index") or {}
            w = block.get("window") or {}
            stable.add_row(
                label,
                f"{w.get('start')}..{w.get('end')}",
                pct(s.get("cumulative_return")),
                pct(s.get("annualized_return")),
                pct(s.get("max_drawdown")),
                ratio(s.get("sharpe")),
                pct(i.get("cumulative_return")) if i else "-",
            )
        console.print(stable)
    console.print(f"  artifacts: {result.artifacts_dir}")
    console.print(f"  report:    {result.report_path or '(not generated)'}")
    for note in result.notes:
        console.print(f"  note: {note}", style="dim")


@backtest_app.command("run")
def backtest_run(
    ctx: typer.Context,
    config_path: Path | None = typer.Option(
        None, "--config", help="Strategy YAML/JSON config (portfolio or single-asset)."
    ),
    symbol: str = typer.Option("510300", "--symbol", help="Security symbol (e.g. 510300)."),
    asset_type: str = typer.Option("etf", "--asset-type", help="etf | stock | index"),
    start: str = typer.Option("2024-01-01", "--start", help="Backtest start date YYYY-MM-DD."),
    end: str = typer.Option("2024-12-31", "--end", help="Backtest end date YYYY-MM-DD."),
    ma_window: int = typer.Option(20, "--ma-window", help="Moving-average window in trading days."),
    initial_capital: float = typer.Option(1_000_000.0, "--initial-capital", help="Starting cash (CNY)."),
    commission_rate: float = typer.Option(0.0003, "--commission-rate", help="Commission rate per side."),
    min_commission: float = typer.Option(5.0, "--min-commission", help="Minimum commission per trade (CNY)."),
    stamp_duty_rate: float = typer.Option(0.0, "--stamp-duty-rate", help="Sell-side stamp duty (ETFs: 0)."),
    slippage_bps: float = typer.Option(2.0, "--slippage-bps", help="Adverse slippage per side in bps."),
    lot_size: int = typer.Option(100, "--lot-size", help="Board lot size (ETF/stocks: 100)."),
    invest_fraction: float = typer.Option(1.0, "--invest-fraction", help="Fraction of cash deployed per entry."),
    dividend_tax_rate: float = typer.Option(0.0, "--dividend-tax-rate", help="Tax rate on cash dividends."),
    warmup_days: int = typer.Option(90, "--warmup-days", help="Calendar days loaded before start for MA warm-up."),
    run_id: str | None = typer.Option(None, "--run-id", help="Explicit run id (default: generated)."),
    expected_data_version: str | None = typer.Option(None, "--expected-data-version", help="Fail if warehouse version differs."),
    expected_input_hash: str | None = typer.Option(None, "--expected-input-hash", help="Fail if input data hash differs."),
    no_report: bool = typer.Option(False, "--no-report", help="Skip HTML report generation."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Run a backtest: single-asset MA timing or config-driven portfolio strategy."""
    state = _state(ctx)
    store = state.store()
    if config_path is not None:
        try:
            kind, cfg = config_from_file(config_path)
        except (ValueError, QuantlabError) as exc:
            raise typer.BadParameter(str(exc)) from exc
        try:
            if kind == "portfolio":
                result = run_portfolio_from_store(
                    store,
                    cfg,
                    run_id=run_id,
                    expected_data_version=expected_data_version,
                    expected_input_hash=expected_input_hash,
                    generate_report=not no_report,
                )
                if as_json:
                    _print_json(_portfolio_payload(result))
                else:
                    _render_portfolio_result(result)
                return
            result = run_backtest_from_store(
                store,
                cfg,
                run_id=run_id,
                expected_data_version=expected_data_version,
                expected_input_hash=expected_input_hash,
                generate_report=not no_report,
            )
        except QuantlabError as exc:
            err_console.print(f"[red]backtest error:[/red] {exc}")
            raise typer.Exit(code=1) from exc
        _print_single_asset_result(result, as_json)
        return
    try:
        config = BacktestConfig(
            symbol=symbol,
            asset_type=asset_type,
            start_date=parse_date(start),
            end_date=parse_date(end),
            ma_window=ma_window,
            initial_capital=initial_capital,
            commission_rate=commission_rate,
            min_commission=min_commission,
            stamp_duty_rate=stamp_duty_rate,
            slippage_bps=slippage_bps,
            lot_size=lot_size,
            invest_fraction=invest_fraction,
            dividend_tax_rate=dividend_tax_rate,
            warmup_calendar_days=warmup_days,
        )
    except (ValueError, QuantlabError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    try:
        result = run_backtest_from_store(
            store,
            config,
            run_id=run_id,
            expected_data_version=expected_data_version,
            expected_input_hash=expected_input_hash,
            generate_report=not no_report,
        )
    except QuantlabError as exc:
        err_console.print(f"[red]backtest error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    _print_single_asset_result(result, as_json)


def _print_single_asset_result(result: Any, as_json: bool) -> None:
    payload = {
        "run_id": result.run_id,
        "run_kind": "single_asset",
        "artifacts_dir": str(result.artifacts_dir),
        "report_path": str(result.report_path) if result.report_path else None,
        "config_hash": result.config_hash,
        "input_hash": result.input_hash,
        "data_version": result.data_version,
        "metrics": result.metrics,
        "benchmark_metrics": result.benchmark_metrics,
        "comparison": result.comparison,
        "info": result.info,
        "notes": result.notes,
    }
    if as_json:
        _print_json(payload)
        return
    config = result.config
    console.print(f"[bold]quantlab backtest run[/bold]  run_id={result.run_id}")
    console.print(
        f"  {config.symbol} ({config.asset_type})  {config.start_date}..{config.end_date}  "
        f"MA{config.ma_window}  capital=CNY {config.initial_capital:,.0f}"
    )
    console.print(
        f"  config_hash={result.config_hash}  input_hash={result.input_hash[:16]}…  "
        f"data_version={result.data_version}"
    )
    table = Table(show_header=True, header_style="bold")
    table.add_column("Metric")
    table.add_column("MA timing", justify="right")
    table.add_column("Buy & hold", justify="right")
    m, b = result.metrics, result.benchmark_metrics

    def pct(x: float) -> str:
        return f"{x * 100:.2f}%"

    rows = [
        ("Final NAV", f"{m['final_nav']:,.2f}", f"{b['final_nav']:,.2f}"),
        ("Cumulative return", pct(m["cumulative_return"]), pct(b["cumulative_return"])),
        ("Annualized return", pct(m["annualized_return"]), pct(b["annualized_return"])),
        ("Annualized volatility", pct(m["annualized_volatility"]), pct(b["annualized_volatility"])),
        ("Sharpe", f"{m['sharpe']:.3f}", f"{b['sharpe']:.3f}"),
        ("Max drawdown", pct(m["max_drawdown"]), pct(b["max_drawdown"])),
        ("Turnover", f"{m['turnover']:.3f}", f"{b['turnover']:.3f}"),
        ("Trades", str(m["trade_count"]), str(b["trade_count"])),
        ("Commission CNY", f"{m['total_commission']:,.2f}", f"{b['total_commission']:,.2f}"),
        ("Slippage cost CNY", f"{m['total_slippage_cost']:,.2f}", f"{b['total_slippage_cost']:,.2f}"),
        ("Dividends received CNY", f"{m['dividends_received']:,.2f}", f"{b['dividends_received']:,.2f}"),
        ("Exposure", pct(m["exposure"]), pct(b["exposure"])),
    ]
    for r in rows:
        table.add_row(*r)
    console.print(table)
    console.print(f"  artifacts: {result.artifacts_dir}")
    console.print(f"  report:    {result.report_path or '(not generated)'}")
    for note in result.notes:
        console.print(f"  note: {note}", style="dim")


@backtest_app.command("list")
def backtest_list(
    ctx: typer.Context,
    limit: int = typer.Option(30, "--limit", help="Maximum runs."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """List recorded single-asset and portfolio experiments."""
    store = _state(ctx).read_store()
    rows = list_experiments(store, limit=limit)
    if as_json:
        _print_json({"runs": rows})
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("run_id", "kind", "created_at", "strategy", "factor", "cum_return", "sharpe", "max_dd", "data_version"):
        table.add_column(col)
    for r in rows:
        m = r.get("metrics") or {}
        table.add_row(
            str(r["run_id"]),
            str(r["kind"]),
            str(r.get("created_at") or "-"),
            str(r.get("strategy") or "-"),
            str(r.get("factor") or "-"),
            "-" if m.get("cumulative_return") is None else f"{float(m['cumulative_return']) * 100:.2f}%",
            "-" if m.get("sharpe") is None else f"{float(m['sharpe']):.3f}",
            "-" if m.get("max_drawdown") is None else f"{float(m['max_drawdown']) * 100:.2f}%",
            str(r.get("data_version") or "-"),
        )
    console.print(table)
    if not rows:
        console.print("No experiments recorded yet.")


@backtest_app.command("show")
def backtest_show(
    ctx: typer.Context,
    run_id: str = typer.Option(..., "--run-id", help="Experiment run id."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Show an experiment's config, hashes, metrics and artifact paths."""
    store = _state(ctx).read_store()
    try:
        row = show_experiment(store, run_id)
    except QuantlabError as exc:
        err_console.print(f"[red]not found:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(row)
        return
    console.print(f"[bold]externment {row['run_id']}[/bold]  kind={row['kind']}  created={row['created_at']}")
    console.print(
        f"  strategy={row.get('strategy')} factor={row.get('factor')} "
        f"config_hash={row.get('config_hash')} input_hash={row.get('input_hash')} "
        f"data_version={row.get('data_version')}"
    )
    console.print(f"  artifacts: {row.get('artifacts_dir')}")
    console.print(f"  report: {row.get('report_path')}")
    table = Table(show_header=True, header_style="bold")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    for k in (
        "final_nav", "cumulative_return", "annualized_return", "annualized_volatility",
        "sharpe", "sortino", "calmar", "max_drawdown", "max_drawdown_duration_days",
        "turnover", "turnover_annualized", "trade_count", "order_count",
        "rejected_order_count", "order_rejection_rate", "total_fees", "total_costs",
        "dividends_received", "exposure", "avg_holding_period_days", "trade_success_rate",
    ):
        v = (row.get("metrics") or {}).get(k)
        if isinstance(v, float):
            table.add_row(k, f"{v:.6f}")
        else:
            table.add_row(k, str(v))
    console.print(table)
    console.print("  config: " + json.dumps(row.get("config") or {}, ensure_ascii=False, sort_keys=True))


@backtest_app.command("compare")
def backtest_compare(
    ctx: typer.Context,
    run_id_a: str = typer.Argument(..., help="First run id."),
    run_id_b: str = typer.Argument(..., help="Second run id."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Compare metrics of two experiments (delta = B - A)."""
    store = _state(ctx).read_store()
    try:
        res = compare_experiments(store, run_id_a, run_id_b)
    except QuantlabError as exc:
        err_console.print(f"[red]compare error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(res)
        return
    console.print(
        f"[bold]compare[/bold] A={res['a']['run_id']} ({res['a']['strategy']}, {res['a']['config_hash']}) "
        f"vs B={res['b']['run_id']} ({res['b']['strategy']}, {res['b']['config_hash']}); "
        f"same_data_version={res['same_data_version']}"
    )
    table = Table(show_header=True, header_style="bold")
    table.add_column("Metric")
    table.add_column("A", justify="right")
    table.add_column("B", justify="right")
    table.add_column("B - A", justify="right")
    for r in res["rows"]:
        def fmt(v: Any) -> str:
            return "-" if v is None else (f"{v:.6f}" if isinstance(v, float) else str(v))
        table.add_row(r["metric"], fmt(r["a"]), fmt(r["b"]), fmt(r["delta_b_minus_a"]))
    console.print(table)


@backtest_app.command("replay")
def backtest_replay(
    ctx: typer.Context,
    run_id: str = typer.Option(..., "--run-id", help="Experiment run id to replay."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Replay a recorded experiment with its saved config and verify determinism."""
    import uuid

    import polars as pl

    store = _state(ctx).store()
    prow = store.db.get_portfolio_run(run_id)
    brow = store.db.get_backtest_run(run_id)
    if prow is None and brow is None:
        err_console.print(f"[red]replay error:[/red] run {run_id!r} not found")
        raise typer.Exit(code=1)
    stamp = utc_now().strftime("%Y%m%dT%H%M%S")
    replay_id = f"replay_{run_id[:40]}_{stamp}_{uuid.uuid4().hex[:4]}"
    try:
        if prow is not None:
            config = PortfolioConfig.from_dict(json.loads(prow["config_json"]))
            result = run_portfolio_from_store(store, config, run_id=replay_id, generate_report=False)
            orig_metrics = json.loads(prow["metrics_json"])
            new_metrics = {
                "metrics": result.metrics,
                "benchmark_metrics": result.benchmark_metrics,
                "comparison": result.comparison,
                "yearly_returns": result.yearly_returns,
            }
            orig_dir = Path(prow["artifacts_dir"])
            orig_trades = pl.read_parquet(orig_dir / "trades.parquet") if (orig_dir / "trades.parquet").exists() else None
            new_trades = pl.read_parquet(result.trades_path)
            nav_path = orig_dir / "nav.parquet" if (orig_dir / "nav.parquet").exists() else orig_dir / "daily.parquet"
            orig_nav = pl.read_parquet(nav_path) if nav_path.exists() else None
            new_nav = pl.read_parquet(result.daily_path)
            metrics_match = all(
                orig_metrics.get(k) == new_metrics.get(k)
                for k in ("metrics", "benchmark_metrics", "comparison")
            )
            trades_match = orig_trades.equals(new_trades) if orig_trades is not None else None
            nav_match = orig_nav.equals(new_nav) if orig_nav is not None else None
            payload = {
                "original_run_id": run_id,
                "replay_run_id": result.run_id,
                "artifacts_dir": str(result.artifacts_dir),
                "config_hash_match": prow["config_hash"] == result.config_hash,
                "input_hash_match": prow["input_hash"] == result.input_hash,
                "data_version_match": prow.get("data_version") == result.data_version,
                "metrics_match": metrics_match,
                "trades_match": trades_match,
                "nav_match": nav_match,
            }
        else:
            assert brow is not None
            config = BacktestConfig.from_dict(json.loads(brow["config_json"]))
            result = run_backtest_from_store(store, config, run_id=replay_id, generate_report=False)
            orig_metrics = json.loads(brow["metrics_json"])
            new_metrics = {
                "metrics": result.metrics,
                "benchmark_metrics": result.benchmark_metrics,
                "comparison": result.comparison,
            }
            orig_dir = Path(brow["artifacts_dir"])
            orig_trades = pl.read_parquet(orig_dir / "trades.parquet") if (orig_dir / "trades.parquet").exists() else None
            new_trades = pl.read_parquet(result.trades_path)
            orig_daily = pl.read_parquet(orig_dir / "daily.parquet") if (orig_dir / "daily.parquet").exists() else None
            new_daily = pl.read_parquet(result.daily_path)
            metrics_match = orig_metrics == new_metrics
            trades_match = orig_trades.equals(new_trades) if orig_trades is not None else None
            nav_match = orig_daily.equals(new_daily) if orig_daily is not None else None
            payload = {
                "original_run_id": run_id,
                "replay_run_id": result.run_id,
                "artifacts_dir": str(result.artifacts_dir),
                "config_hash_match": brow["config_hash"] == result.config_hash,
                "input_hash_match": brow["input_hash"] == result.input_hash,
                "data_version_match": brow.get("data_version") == result.data_version,
                "metrics_match": metrics_match,
                "trades_match": trades_match,
                "nav_match": nav_match,
            }
    except QuantlabError as exc:
        err_console.print(f"[red]replay error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
    else:
        console.print(
            f"[bold]replay[/bold] {run_id} -> {payload['replay_run_id']}  "
            f"config_hash={payload['config_hash_match']} input_hash={payload['input_hash_match']} "
            f"metrics={payload['metrics_match']} trades={payload['trades_match']} nav={payload['nav_match']}"
        )
    if not (payload["config_hash_match"] and payload["metrics_match"]):
        err_console.print("[yellow]replay mismatch detected (data version may differ or code changed).[/yellow]")
        raise typer.Exit(code=1)


# ------------------------------------------------------- portfolio commands
@portfolio_app.command("strategies")
def portfolio_strategies(
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """List registered portfolio strategies and factors."""
    strategies = list_strategies()
    factors = list_factors()
    if as_json:
        _print_json({"strategies": strategies, "factors": factors})
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Strategy")
    table.add_column("Factor / direction")
    table.add_column("Default lookback")
    table.add_column("Description")
    for s in strategies:
        table.add_row(
            s["name"],
            f"{s['factor'] or 'none'} / {s['direction']}",
            str(s["default_lookback"]) if s["factor"] else "-",
            s["description"],
        )
    console.print(table)
    ftable = Table(show_header=True, header_style="bold", title="Factors")
    ftable.add_column("Factor")
    ftable.add_column("Window")
    ftable.add_column("Higher is better")
    ftable.add_column("Formula")
    for f in factors:
        ftable.add_row(
            f["name"],
            str(f["window"]),
            "yes" if f["higher_is_better"] else "no",
            f["formula"],
        )
    console.print(ftable)
    console.print(
        "Run: quantlab backtest run --config configs/strategies/reversal_20.yaml   "
        "(or `quantlab portfolio run --strategy ...`)"
    )


@portfolio_app.command("run")
def portfolio_run(
    ctx: typer.Context,
    strategy: str = typer.Option(
        "cross_sectional_momentum", "--strategy", help="Strategy name (see `quantlab strategy list`)."
    ),
    factor: str = typer.Option("", "--factor", help="Factor name (defaults to the strategy's factor)."),
    lookback_days: int = typer.Option(0, "--lookback-days", help="Factor window in trailing observations (0 = factor default)."),
    top_n: int = typer.Option(20, "--top-n", help="Number of stocks to hold (0 = all eligible for equal_weight)."),
    rebalance: str = typer.Option("monthly", "--rebalance", help="daily | weekly | monthly | every_n"),
    rebalance_every_n: int = typer.Option(5, "--rebalance-every-n", help="N trading days for rebalance=every_n."),
    max_weight: float = typer.Option(0.10, "--max-weight", help="Maximum target weight per stock."),
    cash_buffer: float = typer.Option(0.02, "--cash-buffer", help="Target cash buffer (fraction of NAV)."),
    start: str = typer.Option("2016-01-01", "--start", help="Backtest start date YYYY-MM-DD."),
    end: str = typer.Option("2026-12-23", "--end", help="Backtest end date YYYY-MM-DD."),
    initial_capital: float = typer.Option(1_000_000.0, "--initial-capital", help="Starting cash (CNY)."),
    commission_rate: float = typer.Option(0.0003, "--commission-rate", help="Commission rate per side."),
    min_commission: float = typer.Option(5.0, "--min-commission", help="Minimum commission per order (CNY)."),
    stamp_duty_mode: str = typer.Option("historical", "--stamp-duty-mode", help="historical | fixed | off"),
    stamp_duty_rate: float = typer.Option(0.0005, "--stamp-duty-rate", help="Fixed sell-side stamp duty when mode=fixed."),
    transfer_fee_mode: str = typer.Option("historical", "--transfer-fee-mode", help="historical | fixed | off"),
    transfer_fee_rate: float = typer.Option(0.0, "--transfer-fee-rate", help="Fixed transfer fee when mode=fixed."),
    slippage_mode: str = typer.Option("bps", "--slippage-mode", help="bps | fixed | off"),
    slippage_bps: float = typer.Option(2.0, "--slippage-bps", help="Adverse slippage per side in bps."),
    slippage_fixed: float = typer.Option(0.0, "--slippage-fixed", help="Adverse slippage in CNY per share (mode=fixed)."),
    cost_multiplier: float = typer.Option(1.0, "--cost-multiplier", help="Multiplier on commission/stamp/transfer/slippage (0/1/2 stress tests)."),
    lot_size: int = typer.Option(100, "--lot-size", help="Board lot size (stocks: 100)."),
    dividend_tax_rate: float = typer.Option(0.0, "--dividend-tax-rate", help="Tax rate on cash dividends."),
    warmup_days: int = typer.Option(0, "--warmup-days", help="Calendar days loaded before start (0 = auto)."),
    benchmark_index: str = typer.Option("000300", "--benchmark-index", help="Broad index benchmark symbol (or 'none')."),
    enforce_limit_status: bool = typer.Option(
        True, "--enforce-limit-status/--no-enforce-limit-status",
        help="Enable price-limit trading blocks (subject to limit_price_model).",
    ),
    limit_price_model: str = typer.Option(
        "recorded", "--limit-price-model", help="recorded | theoretical | off"
    ),
    exclude_st: bool = typer.Option(
        True, "--exclude-st/--no-exclude-st",
        help="Exclude recorded ST intervals from new buys (st_status coverage: SZ only).",
    ),
    st_covered_exchanges: str = typer.Option("SZ", "--st-covered-exchanges", help="Exchanges with ST FALSE coverage (default SZ)."),
    universe_mode: str = typer.Option("research", "--universe-mode", help="research | strict"),
    markets: str = typer.Option("SH,SZ,BJ", "--markets", help="Allowed exchanges, comma-separated."),
    universe_symbols: str = typer.Option("", "--universe-symbols", help="Optional custom symbol subset (comma-separated)."),
    min_listing_days: int = typer.Option(0, "--min-listing-days", help="Minimum trading days since listing."),
    exclude_suspended: bool = typer.Option(True, "--exclude-suspended/--no-exclude-suspended", help="Exclude missing/zero-volume stocks from selection."),
    exclude_zero_volume: bool = typer.Option(True, "--exclude-zero-volume/--no-exclude-zero-volume", help="Exclude zero-volume stocks from selection."),
    min_price: float = typer.Option(0.0, "--min-price", help="Minimum signal-day close price."),
    min_avg_amount_20: float = typer.Option(0.0, "--min-avg-amount-20", help="Minimum 20-observation average amount (CNY)."),
    delisted_policy: str = typer.Option("frozen_last_close", "--delisted-policy", help="frozen_last_close | haircut | zero_write_off"),
    delisted_haircut: float = typer.Option(0.0, "--delisted-haircut", help="Haircut fraction for delisted frozen holdings (policy=haircut)."),
    t_plus_one: bool = typer.Option(True, "--t-plus-one/--no-t-plus-one", help="Enforce T+1 sell restriction."),
    in_sample_start: str | None = typer.Option(None, "--in-sample-start", help="In-sample start YYYY-MM-DD."),
    in_sample_end: str | None = typer.Option(None, "--in-sample-end", help="In-sample end YYYY-MM-DD."),
    out_of_sample_start: str | None = typer.Option(None, "--out-of-sample-start", help="Out-of-sample start YYYY-MM-DD."),
    out_of_sample_end: str | None = typer.Option(None, "--out-of-sample-end", help="Out-of-sample end YYYY-MM-DD."),
    daily_positions: bool = typer.Option(
        True, "--daily-positions/--no-daily-positions", help="Persist daily position rows for the strategy."
    ),
    run_id: str | None = typer.Option(None, "--run-id", help="Explicit run id (default: generated)."),
    expected_data_version: str | None = typer.Option(None, "--expected-data-version", help="Fail if warehouse version differs."),
    expected_input_hash: str | None = typer.Option(None, "--expected-input-hash", help="Fail if input data hash differs."),
    no_report: bool = typer.Option(False, "--no-report", help="Skip HTML report generation."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Run a multi-stock portfolio backtest on the warehouse and save experiment artifacts."""
    state = _state(ctx)
    store = state.store()
    try:
        config = PortfolioConfig(
            start_date=parse_date(start),
            end_date=parse_date(end),
            strategy=strategy,
            factor=factor,
            lookback_days=lookback_days,
            top_n=top_n,
            rebalance=rebalance,
            rebalance_every_n=rebalance_every_n,
            max_weight=max_weight,
            cash_buffer=cash_buffer,
            initial_capital=initial_capital,
            commission_rate=commission_rate,
            min_commission=min_commission,
            stamp_duty_mode=stamp_duty_mode,
            stamp_duty_rate=stamp_duty_rate,
            transfer_fee_mode=transfer_fee_mode,
            transfer_fee_rate=transfer_fee_rate,
            slippage_mode=slippage_mode,
            slippage_bps=slippage_bps,
            slippage_fixed=slippage_fixed,
            cost_multiplier=cost_multiplier,
            lot_size=lot_size,
            dividend_tax_rate=dividend_tax_rate,
            warmup_calendar_days=warmup_days,
            benchmark_index=benchmark_index,
            enforce_limit_status=enforce_limit_status,
            limit_price_model=limit_price_model,
            exclude_st=exclude_st,
            st_covered_exchanges=tuple(_split_csv(st_covered_exchanges) or ["SZ"]),
            universe_mode=universe_mode,
            markets=tuple(_split_csv(markets) or ["SH", "SZ", "BJ"]),
            universe_symbols=tuple(_split_csv(universe_symbols)),
            min_listing_days=min_listing_days,
            exclude_suspended=exclude_suspended,
            exclude_zero_volume=exclude_zero_volume,
            min_price=min_price,
            min_avg_amount_20=min_avg_amount_20,
            delisted_policy=delisted_policy,
            delisted_haircut=delisted_haircut,
            t_plus_one=t_plus_one,
            store_daily_positions=daily_positions,
            in_sample_start=_parse_optional_date(in_sample_start, "--in-sample-start"),
            in_sample_end=_parse_optional_date(in_sample_end, "--in-sample-end"),
            out_of_sample_start=_parse_optional_date(out_of_sample_start, "--out-of-sample-start"),
            out_of_sample_end=_parse_optional_date(out_of_sample_end, "--out-of-sample-end"),
        )
    except (ValueError, QuantlabError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    try:
        result = run_portfolio_from_store(
            store,
            config,
            run_id=run_id,
            expected_data_version=expected_data_version,
            expected_input_hash=expected_input_hash,
            generate_report=not no_report,
        )
    except QuantlabError as exc:
        err_console.print(f"[red]portfolio error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(_portfolio_payload(result))
        return
    _render_portfolio_result(result)


# ---------------------------------------------------------- factor commands
@factor_app.command("list")
def factor_list(
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """List registered factors (Phase 2 + Phase 3 library + custom)."""
    raw = list_all_factors()
    factors = []
    for f in raw:
        row = dict(f)
        row.setdefault("name", f.get("factor_id"))
        row["higher_is_better"] = f.get("direction") == "higher_is_better"
        row.setdefault("kind", f.get("implementation_kind"))
        row.setdefault("window", (f.get("parameters") or {}).get("window"))
        factors.append(row)
    if as_json:
        _print_json({"count": len(factors), "factors": factors})
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Factor")
    table.add_column("Category")
    table.add_column("Window")
    table.add_column("Direction")
    table.add_column("Version")
    table.add_column("Formula")
    for f in factors:
        table.add_row(
            str(f["name"]),
            str(f.get("category", "")),
            str(f.get("window")),
            str(f.get("direction")),
            str(f.get("version")),
            str(f.get("formula")),
        )
    console.print(table)
    console.print(f"[dim]{len(factors)} factors registered[/dim]")


@factor_app.command("compute")
def factor_compute(
    ctx: typer.Context,
    factor_arg: str | None = typer.Argument(None, help="Factor name (optional positional form)."),
    factor: str = typer.Option("reversal_20", "--factor", help="Factor name (see `quantlab factor list`)."),
    lookback_days: int = typer.Option(0, "--lookback-days", help="Factor window (0 = factor default)."),
    start: str = typer.Option("2016-01-01", "--start", help="Start date YYYY-MM-DD."),
    end: str = typer.Option("2026-12-23", "--end", help="End date YYYY-MM-DD."),
    min_observations: int | None = typer.Option(None, "--min-observations", help="Minimum valid observations for rolling factors."),
    warmup_days: int = typer.Option(0, "--warmup-days", help="Warm-up calendar days before start (0 = auto; research default 420)."),
    window_mode: str = typer.Option("valid_observations", "--window-mode", help="valid_observations | trading_days."),
    max_calendar_span: int | None = typer.Option(None, "--max-calendar-span", help="Cap window calendar span (days); -1 disables."),
    max_staleness: int = typer.Option(0, "--max-staleness", help="trading_days carry staleness limit (trading days)."),
    missing_policy: str = typer.Option("drop", "--missing-policy", help="drop | carry."),
    no_cache: bool = typer.Option(False, "--no-cache", help="Recompute even if a cached factor version exists."),
    run_id: str | None = typer.Option(None, "--run-id", help="Explicit run id (default: generated)."),
    expected_data_version: str | None = typer.Option(None, "--expected-data-version", help="Fail if warehouse version differs."),
    expected_input_hash: str | None = typer.Option(None, "--expected-input-hash", help="Fail if input data hash differs."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Compute and export a factor panel (Parquet/CSV) with versioning and cache."""
    state = _state(ctx)
    store = state.store()
    if factor_arg:
        factor = factor_arg
    try:
        from quantlab.factors import factor_spec as _fspec

        default_window = _fspec(factor).window
    except (ValueError, QuantlabError) as exc:
        err_console.print(f"[red]factor compute error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    use_v3_path = (
        window_mode != "valid_observations"
        or max_calendar_span is not None
        or max_staleness != 0
        or missing_policy != "drop"
        or (lookback_days > 0 and lookback_days != default_window)
        or warmup_days > 0
    )
    if use_v3_path:
        from quantlab.research.quick import compute_all_factors

        try:
            rows, info = compute_all_factors(
                store,
                start=parse_date(start),
                end=parse_date(end),
                factors=[factor],
                window_mode=window_mode,
                warmup_calendar_days=warmup_days or 420,
                use_cache=not no_cache,
                window=lookback_days or None,
                min_observations=min_observations,
                max_calendar_span=(-1 if max_calendar_span == -1 else max_calendar_span),
            )
        except (QuantlabError, ValueError) as exc:
            err_console.print(f"[red]factor compute error:[/red] {exc}")
            raise typer.Exit(code=1) from exc
        row = rows[0]
        payload = {
            "run_id": run_id or f"fc_{row['factor_id']}",
            "artifacts_dir": str(Path(row["cache_path"]).parent) if row.get("cache_path") else None,
            "factor_path": row.get("cache_path"),
            "cache_path": row.get("cache_path"),
            "cache_hit": row.get("cache_hit"),
            "data_version": info.get("data_version"),
            "factor_version": row.get("implementation_hash"),
            "summary": {"rows": row["rows"], "symbols": row["symbols"], "min_date": row["min_date"], "max_date": row["max_date"]},
            "info": {"window_mode": row.get("window_mode"), "stale_rows": row.get("stale_rows"), **info},
            "notes": [
                f"window_mode={row.get('window_mode')}; max_calendar_span={max_calendar_span}; max_staleness={max_staleness}; missing_policy={missing_policy}"
            ],
        }
        if as_json:
            _print_json(payload)
            return
        console.print(f"[bold]quantlab factor compute[/bold]  factor={row['factor_id']} window_mode={row.get('window_mode')}")
        console.print(f"  rows={row['rows']:,} symbols={row['symbols']} dates={row['min_date']}..{row['max_date']} stale={row['stale_rows']}")
        console.print(f"  cache={row.get('cache_path')} cache_hit={row.get('cache_hit')}")
        return
    try:
        config = FactorComputeConfig(
            start_date=parse_date(start),
            end_date=parse_date(end),
            factor=factor,
            lookback_days=lookback_days,
            min_observations=min_observations,
            warmup_calendar_days=warmup_days,
            use_cache=not no_cache,
        )
    except (ValueError, QuantlabError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    try:
        result = run_factor_compute_from_store(
            store,
            config,
            run_id=run_id,
            expected_data_version=expected_data_version,
            expected_input_hash=expected_input_hash,
        )
    except QuantlabError as exc:
        err_console.print(f"[red]factor compute error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = {
        "run_id": result.run_id,
        "artifacts_dir": str(result.artifacts_dir),
        "factor_path": str(result.factor_path),
        "cache_path": str(result.cache_path),
        "cache_hit": result.cache_hit,
        "config_hash": result.config_hash,
        "input_hash": result.input_hash,
        "data_version": result.data_version,
        "factor_version": result.factor_version,
        "summary": result.summary,
        "info": result.info,
        "notes": result.notes,
    }
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab factor compute[/bold]  run_id={result.run_id}")
    console.print(
        f"  factor={config.factor} window={config.lookback_days} range={config.start_date}..{config.end_date} "
        f"factor_version={result.factor_version} cache_hit={result.cache_hit}"
    )
    console.print(
        f"  rows={result.summary.get('rows'):,} symbols={result.summary.get('symbols')} "
        f"dates={result.summary.get('min_date')}..{result.summary.get('max_date')}"
    )
    console.print(
        f"  config_hash={result.config_hash} input_hash={result.input_hash[:16]}… "
        f"data_version={result.data_version}"
    )
    console.print(f"  export: {result.factor_path}")
    console.print(f"  cache:  {result.cache_path}")
    for note in result.notes:
        console.print(f"  note: {note}", style="dim")


@factor_app.command("analyze")
def factor_analyze(
    ctx: typer.Context,
    factor_arg: str | None = typer.Argument(None, help="Factor name (positional => Phase 3 full analysis)."),
    factor: str = typer.Option("momentum_20", "--factor", help="Legacy Phase 2 factor analysis option."),
    lookback_days: int = typer.Option(0, "--lookback-days", help="Factor window (0 = factor default)."),
    start: str = typer.Option("2016-01-01", "--start", help="Analysis start date YYYY-MM-DD."),
    end: str = typer.Option("2026-12-23", "--end", help="Analysis end date YYYY-MM-DD."),
    horizon: int = typer.Option(5, "--horizon", help="Forward-return horizon in trading days."),
    sample: str = typer.Option("monthly", "--sample", help="Legacy sample: weekly | monthly sample dates."),
    quantiles: int = typer.Option(5, "--quantiles", help="Legacy/Phase 3 number of quantile buckets."),
    min_observations: int | None = typer.Option(None, "--min-observations", help="Minimum valid observations."),
    warmup_days: int = typer.Option(0, "--warmup-days", help="Calendar days loaded before start (0 = auto)."),
    full: bool = typer.Option(False, "--full", help="Run the Phase 3 full factor research analysis."),
    window_mode: str = typer.Option("valid_observations", "--window-mode", help="valid_observations | trading_days."),
    max_calendar_span: int | None = typer.Option(None, "--max-calendar-span", help="Cap window calendar span (days); -1 disables."),
    sample_mode: str = typer.Option("complete_case", "--sample-mode", help="complete_case | delisting_adjusted | execution_aware."),
    return_mode: str = typer.Option("close_to_close", "--return-mode", help="close_to_close | next_open_to_open | next_open_to_close | excess_return | market_adjusted_return."),
    groups: int = typer.Option(0, "--groups", help="Phase 3 quantile groups (0 = 10)."),
    bootstrap: int = typer.Option(0, "--bootstrap", help="Block bootstrap draws (0 = off)."),
    top_n: int = typer.Option(30, "--top-n", help="Top-N for turnover analysis."),
    no_extreme: bool = typer.Option(False, "--no-extreme", help="Skip extreme-rank analysis."),
    no_stability: bool = typer.Option(False, "--no-stability", help="Skip stability breakdowns."),
    no_turnover: bool = typer.Option(False, "--no-turnover", help="Skip turnover analysis."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Write full Phase 3 summary JSON to this path."),
    run_id: str | None = typer.Option(None, "--run-id", help="Explicit legacy run id (default: generated)."),
    expected_data_version: str | None = typer.Option(None, "--expected-data-version", help="Fail if warehouse version differs."),
    expected_input_hash: str | None = typer.Option(None, "--expected-input-hash", help="Fail if input data hash differs."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Analyze a factor.

    With a positional factor name (or ``--full``) runs the Phase 3 full research
    analysis: IC/RankIC across decay horizons, quantile groups, extreme ranks,
    decay, turnover and stability.  Without either, the legacy Phase 2
    weekly/monthly-sample diagnostic is preserved unchanged.
    """
    state = _state(ctx)
    store = state.store()
    if factor_arg is not None or full:
        from quantlab.research.quick import quick_analysis

        fid = factor_arg or factor
        try:
            cfg_full, res = quick_analysis(
                store,
                fid,
                start=parse_date(start),
                end=parse_date(end),
                horizon=horizon,
                window_mode=window_mode,
                window=lookback_days or None,
                min_observations=min_observations,
                max_calendar_span=(-1 if max_calendar_span == -1 else max_calendar_span),
                sample=sample_mode,
                return_mode=return_mode,
                quantiles=groups or 10,
                quantile_group_sets=tuple(sorted({5, groups or 10})),
                quantile_horizons=(horizon,),
                extreme_horizons=(horizon,),
                include_extreme=not no_extreme,
                include_stability=not no_stability,
                include_turnover=not no_turnover,
                top_n=top_n,
                min_obs=min_observations or 20,
                bootstrap=bootstrap,
                warmup_calendar_days=warmup_days or 420,
            )
        except (QuantlabError, ValueError) as exc:
            err_console.print(f"[red]factor analysis error:[/red] {exc}")
            raise typer.Exit(code=1) from exc
        payload = {
            "factor_id": res.factor_id,
            "definition": res.definition,
            "config": cfg_full.to_dict(),
            "config_hash": res.config_hash,
            "data_version": res.data_version,
            "summary": res.summary,
            "data_quality": res.data_quality,
            "frames": {k: v.shape for k, v in res.frames.items()},
        }
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
        if as_json:
            _print_json(payload)
            return
        s = res.summary
        ic = s["ic"]
        pic = ic["primary_ic"]
        pric = ic["primary_rank_ic"]
        console.print(f"[bold]quantlab factor analyze (Phase 3 full)[/bold]  factor={res.factor_id}")
        console.print(f"  data_version={res.data_version} window={start}..{end} horizon={horizon} sample={sample_mode} return_mode={return_mode}")
        console.print(f"  IC mean={pic.get('mean')} std={pic.get('std')} NW t={((pic.get('newey_west') or {}).get('t_stat'))}")
        console.print(f"  RankIC mean={pric.get('mean')} std={pric.get('std')} NW t={((pric.get('newey_west') or {}).get('t_stat'))} p={((pric.get('newey_west') or {}).get('p_value'))}")
        qk = f"h{horizon}_g{groups or 10}"
        q = (s.get("quantile") or {}).get(qk) or {}
        console.print(f"  groups={groups or 10} top-minus-bottom={((q.get('top_minus_bottom') or {}).get('mean_forward_return'))} monotonicity={((q.get('monotonicity') or {}).get('spearman_group_index_vs_mean_return'))}")
        if output is not None:
            console.print(f"  summary JSON: {output}")
        return
    try:
        config = FactorAnalysisConfig(
            start_date=parse_date(start),
            end_date=parse_date(end),
            factor=factor,
            lookback_days=lookback_days,
            horizon_days=horizon,
            sample=sample,
            quantiles=quantiles,
            warmup_calendar_days=warmup_days,
            min_observations=min_observations,
        )
    except (ValueError, QuantlabError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    try:
        result = run_factor_analysis_from_store(
            store,
            config,
            run_id=run_id,
            expected_data_version=expected_data_version,
            expected_input_hash=expected_input_hash,
        )
    except QuantlabError as exc:
        err_console.print(f"[red]factor analysis error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = {
        "run_id": result.run_id,
        "artifacts_dir": str(result.artifacts_dir),
        "config_hash": result.config_hash,
        "input_hash": result.input_hash,
        "data_version": result.data_version,
        "factor_version": result.factor_version,
        "metrics": result.stats,
        "info": result.info,
        "notes": result.notes,
    }
    if as_json:
        _print_json(payload)
        return
    s = result.stats
    console.print(f"[bold]quantlab factor analyze[/bold]  run_id={result.run_id}")
    console.print(
        f"  factor={config.factor} window={config.lookback_days} range={config.start_date}..{config.end_date} "
        f"horizon={config.horizon_days}d sample={config.sample} quantiles={config.quantiles} "
        f"factor_version={result.factor_version}"
    )
    console.print(
        f"  config_hash={result.config_hash}  input_hash={result.input_hash[:16]}…  "
        f"data_version={result.data_version}"
    )
    ic = s["ic"]
    ric = s["rank_ic"]
    console.print(
        f"  dates={s['n_dates']} observations={s['n_observations']:,} "
        f"sample_dates={s['n_sample_dates']}"
    )
    console.print(
        f"  IC mean={ic['mean']:.4f} std={ic['std']:.4f} IR={ic['ir']:.3f} "
        f"t={ic['t_stat']:.2f} positive={ic['positive_pct'] * 100:.1f}%"
    )
    console.print(
        f"  RankIC mean={ric['mean']:.4f} std={ric['std']:.4f} IR={ric['ir']:.3f} "
        f"t={ric['t_stat']:.3f} positive={ric['positive_pct'] * 100:.1f}%"
    )
    table = Table(show_header=True, header_style="bold", title="Quantile mean forward returns")
    table.add_column("Quantile")
    table.add_column("Mean forward return", justify="right")
    table.add_column("Arith. annualized approx", justify="right")
    table.add_column("Dates", justify="right")
    for q in s["quantile_returns"]:
        table.add_row(
            str(q["quantile"]),
            f"{q['mean_forward_return'] * 100:.3f}%",
            f"{q['mean_annualized_arith_approx'] * 100:.2f}%",
            str(q["n_dates"]),
        )
    console.print(table)
    console.print(
        f"  spread top-minus-bottom mean forward return="
        f"{s['spread_top_minus_bottom_mean_forward_return'] * 100:.3f}% "
        f"over {s['spread_top_minus_bottom_n_dates']} dates"
    )
    console.print(f"  artifacts: {result.artifacts_dir}")
    for note in result.notes:
        console.print(f"  note: {note}", style="dim")


# ---------------------------------------------------------- strategy commands
@strategy_app.command("list")
def strategy_list(
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """List registered strategies."""
    strategies = list_strategies()
    if as_json:
        _print_json({"strategies": strategies})
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Strategy")
    table.add_column("Factor / direction")
    table.add_column("Default top-K")
    table.add_column("Version")
    table.add_column("Description")
    for s in strategies:
        table.add_row(
            s["name"],
            f"{s['factor'] or 'none'} / {s['direction']}",
            str(s["default_top_n"]),
            str(s["version"]),
            s["description"],
        )
    console.print(table)


# ---------------------------------------------------------- universe commands
@universe_app.command("list")
def universe_list_cmd(
    ctx: typer.Context,
    exchange: str | None = typer.Option(None, "--exchange", help="Filter by exchange (SH/SZ/BJ)."),
    board: str | None = typer.Option(None, "--board", help="Filter by board."),
    current_only: bool = typer.Option(False, "--current-only", help="Exclude delisted symbols."),
    symbols: str = typer.Option("", "--symbols", help="Comma-separated symbols."),
    limit: int = typer.Option(0, "--limit", help="Row limit (0 = all)."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """List the reference universe (current stock_list + delistings)."""
    state = _state(ctx)
    store = state.read_store()
    try:
        frame, summary = universe_list(
            store,
            exchange=exchange,
            board=board,
            include_delisted=not current_only,
            symbols=_split_csv(symbols) or None,
        )
    except QuantlabError as exc:
        err_console.print(f"[red]universe error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if limit > 0:
        frame = frame.head(limit)
    if as_json:
        _print_json({"summary": summary, "rows": frame.to_dicts()})
        return
    console.print(f"[bold]universe list[/bold] rows={summary['rows']} current={summary['current']} delisted={summary['delisted']}")
    console.print(f"  by_exchange={summary['by_exchange']}")
    table = Table(show_header=True, header_style="bold")
    for col in ("symbol", "name", "exchange", "board", "list_date", "delist_date", "status"):
        table.add_column(col)
    for r in frame.to_dicts():
        table.add_row(
            str(r["symbol"]),
            str(r.get("name") or "-"),
            str(r.get("exchange") or "-"),
            str(r.get("board") or "-"),
            str(r.get("list_date") or "-"),
            str(r.get("delist_date") or "-"),
            str(r.get("status") or "-"),
        )
    console.print(table)


@universe_app.command("show")
def universe_show_cmd(
    ctx: typer.Context,
    date: str = typer.Option("2020-01-02", "--date", help="Evaluation date YYYY-MM-DD."),
    markets: str = typer.Option("SH,SZ,BJ", "--markets", help="Allowed exchanges."),
    boards: str = typer.Option("", "--boards", help="Optional allowed boards."),
    min_listing_days: int = typer.Option(0, "--min-listing-days", help="Minimum trading days since listing."),
    exclude_st: bool = typer.Option(True, "--exclude-st/--no-exclude-st", help="Exclude recorded ST."),
    exclude_suspended: bool = typer.Option(True, "--exclude-suspended/--no-exclude-suspended", help="Exclude suspended/zero-volume."),
    exclude_zero_volume: bool = typer.Option(True, "--exclude-zero-volume/--no-exclude-zero-volume", help="Exclude zero-volume."),
    min_price: float = typer.Option(0.0, "--min-price", help="Minimum close price."),
    min_avg_amount_20: float = typer.Option(0.0, "--min-avg-amount-20", help="Minimum 20-observation average amount."),
    mode: str = typer.Option("research", "--mode", help="research | strict"),
    st_covered_exchanges: str = typer.Option("SZ", "--st-covered-exchanges", help="Exchanges with ST FALSE coverage."),
    symbols: str = typer.Option("", "--symbols", help="Custom symbol list."),
    eligible_only: bool = typer.Option(False, "--eligible-only", help="Show only eligible symbols."),
    limit: int = typer.Option(200, "--limit", help="Row limit (0 = all)."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Show point-in-time universe eligibility and filter reasons for a date."""
    state = _state(ctx)
    store = state.read_store()
    try:
        d = parse_date(date)
        filters = UniverseFilters(
            markets=tuple(_split_csv(markets) or ["SH", "SZ", "BJ"]),
            boards=tuple(_split_csv(boards)),
            custom_symbols=tuple(_split_csv(symbols)),
            min_listing_days=min_listing_days,
            exclude_st=exclude_st,
            exclude_suspended=exclude_suspended,
            exclude_zero_volume=exclude_zero_volume,
            min_price=min_price,
            min_avg_amount_20=min_avg_amount_20,
            mode=mode,
            st_covered_exchanges=tuple(_split_csv(st_covered_exchanges) or ["SZ"]),
        )
        members, summary = universe_show(store, d, filters=filters)
    except (ValueError, QuantlabError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    view = members.filter(pl.col("eligible")) if eligible_only and members.height else members
    if limit > 0:
        view = view.head(limit)
    if as_json:
        _print_json({"summary": summary, "rows": view.to_dicts()})
        return
    console.print(
        f"[bold]universe show {d}[/bold] mode={summary['mode']} ({summary['label']}) "
        f"eligible={summary['eligible']}/{summary['reference_symbols']}"
    )
    console.print(f"  filtered={summary['filtered']} reasons={summary['reason_counts']}")
    console.print(f"  warnings={summary['warning_counts']} st_unknown={summary['st_unknown_symbols']}")
    console.print(f"  is_trading_day={summary.get('is_trading_day')}")
    table = Table(show_header=True, header_style="bold")
    for col in ("symbol", "exchange", "board", "listing_days", "close", "avg_amount_20", "eligible", "reasons"):
        table.add_column(col)
    for r in view.to_dicts():
        table.add_row(
            str(r["symbol"]),
            str(r.get("exchange") or "-"),
            str(r.get("board") or "-"),
            str(r.get("listing_days")),
            "-" if r.get("close") is None else f"{float(r['close']):.2f}",
            "-" if r.get("avg_amount_20") is None else f"{float(r['avg_amount_20']):,.0f}",
            "yes" if r.get("eligible") else "no",
            ",".join(r.get("reasons") or []),
        )
    console.print(table)
    for n in summary.get("notes", []):
        console.print(f"  note: {n}", style="dim")


@universe_app.command("stats")
def universe_stats_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Reference universe statistics by exchange/board and bar availability."""
    store = _state(ctx).read_store()
    try:
        stats = universe_stats(store)
    except QuantlabError as exc:
        err_console.print(f"[red]universe error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(stats)
        return
    ref = stats["reference"]
    console.print(f"[bold]universe stats[/bold] data_version={stats['data_version']}")
    console.print(
        f"  total={ref['total']} current={ref['current']} delisted={ref['delisted']} "
        f"with_bars={ref['with_bars_partition']} without_bars={ref['without_bars_partition']} "
        f"(current_without={ref['current_without_bars_partition']}, delisted_without={ref['delisted_without_bars_partition']})"
    )
    console.print(f"  by_exchange={ref['by_exchange']}")
    console.print(f"  by_board={ref['by_board']}")
    console.print(f"  bars={stats['bars']}")


@universe_app.command("audit")
def universe_audit_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Universe and data-quality audit (reference vs bars, completeness, missing days, anomalies)."""
    store = _state(ctx).read_store()
    try:
        report = universe_audit(store)
    except QuantlabError as exc:
        err_console.print(f"[red]universe audit error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(report)
        return
    console.print(f"[bold]universe audit[/bold] data_version={report['data_version']}")
    ref = report["reference"]
    console.print(
        f"  reference: current={ref['current_stocks']} delisted={ref['delistings']} "
        f"universe={ref['universe_current_plus_delisted']} missing_symbols={report['missing_symbols']['count']}"
    )
    comp = report["completeness"].get("stock_bars", {})
    if comp:
        console.print(
            f"  stock_bars completeness: {comp.get('completeness_rate_pct')}% "
            f"expected={comp.get('expected_listed_days')} have={comp.get('bar_days_in_listed_window')} "
            f"missing={comp.get('missing_days')} unclassified={comp.get('missing_unclassified_days')}"
        )
    dims = report.get("completeness_dimensions", {})
    if dims:
        console.print(f"  completeness dimensions: {json.dumps(dims, ensure_ascii=False)[:500]}")
    console.print(f"  issues: {len(report.get('issues', []))} (see --json for full report)")


# ---------------------------------------------------------- report generate
@report_app.command("generate")
def report_generate(
    ctx: typer.Context,
    run_id: str | None = typer.Option(None, "--run-id", help="Backtest or portfolio run id (default: latest)."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Output HTML path."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Regenerate the Plotly HTML report from saved single-asset or portfolio artifacts."""
    state = _state(ctx)
    store = state.store()
    kind: str | None = None
    if not run_id:
        br = store.db.list_backtest_runs(limit=1)
        pr = store.db.list_portfolio_runs(limit=1)
        candidates: list[tuple[str, str, str]] = []
        if br:
            candidates.append((str(br[0]["created_at"]), "backtest", br[0]["run_id"]))
        if pr:
            candidates.append((str(pr[0]["created_at"]), "portfolio", pr[0]["run_id"]))
        if not candidates:
            err_console.print(
                "[red]no backtest runs found; run `quantlab backtest run` or "
                "`quantlab portfolio run` first[/red]"
            )
            raise typer.Exit(code=1)
        candidates.sort(key=lambda x: (x[0], x[2]))
        _, kind, run_id = candidates[-1]
    else:
        if store.db.get_portfolio_run(run_id) is not None:
            kind = "portfolio"
        elif store.db.get_backtest_run(run_id) is not None:
            kind = "backtest"
    try:
        if kind == "portfolio":
            path = generate_portfolio_report(store, run_id, output_path=output)
        else:
            path = generate_report(store, run_id, output_path=output)
    except QuantlabError as exc:
        err_console.print(f"[red]report error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json({"run_id": run_id, "run_kind": kind or "backtest", "report_path": str(path)})
    else:
        console.print(f"Report for {run_id} written to {path}")


# ---------------------------------------------------------- Phase 3 factor commands
@factor_app.command("show")
def factor_show(
    factor: str = typer.Argument(..., help="Factor name / alias."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Show full metadata for one factor definition."""
    registry = get_default_registry()
    try:
        key = registry.resolve_id(factor)
        defn = registry.get(key, allow_disabled=True)
    except Exception as exc:  # noqa: BLE001
        err_console.print(f"[red]factor show error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = defn.to_dict()
    payload["aliases"] = sorted(a for a, t in registry._aliases.items() if t == key)
    payload["disabled"] = registry.is_disabled(key)
    if as_json:
        _print_json(payload)
        return
    table = Table(show_header=True, header_style="bold", title=f"{defn.factor_id} — {defn.display_name}")
    table.add_column("Field")
    table.add_column("Value")
    for k in (
        "factor_id", "name", "display_name", "category", "direction", "formula", "description",
        "required_fields", "parameters", "lookback", "min_observations", "version", "author",
        "created_at", "source", "hypothesis", "dependency", "implementation_kind",
        "implementation_hash", "enabled", "notes", "aliases", "disabled",
    ):
        table.add_row(k, json.dumps(payload.get(k), ensure_ascii=False) if isinstance(payload.get(k), (dict, list)) else str(payload.get(k)))
    console.print(table)


@factor_app.command("compute-all")
def factor_compute_all(
    ctx: typer.Context,
    factors: str | None = typer.Option(None, "--factors", help="Comma-separated factors (default: all built-in)."),
    start: str = typer.Option("2016-01-01", "--start", help="Start date YYYY-MM-DD."),
    end: str = typer.Option("2025-12-31", "--end", help="End date YYYY-MM-DD."),
    window_mode: str = typer.Option("valid_observations", "--window-mode", help="valid_observations | trading_days."),
    window: int | None = typer.Option(None, "--window", help="Override factor window."),
    min_observations: int | None = typer.Option(None, "--min-observations", help="Override min observations."),
    max_calendar_span: int | None = typer.Option(None, "--max-calendar-span", help="Window calendar span cap; -1 disables."),
    warmup_days: int = typer.Option(420, "--warmup-days", help="Warm-up calendar days."),
    markets: str = typer.Option("SH,SZ", "--markets", help="Comma-separated markets."),
    boards: str | None = typer.Option(None, "--boards", help="Comma-separated boards."),
    no_cache: bool = typer.Option(False, "--no-cache", help="Recompute all panels."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Batch-compute and cache raw factor panels for the built-in library."""
    from quantlab.research.quick import compute_all_factors

    state = _state(ctx)
    store = state.store()
    flist = [x.strip() for x in factors.split(",") if x.strip()] if factors else None
    try:
        rows, info = compute_all_factors(
            store,
            start=parse_date(start),
            end=parse_date(end),
            factors=flist,
            window_mode=window_mode,
            warmup_calendar_days=warmup_days,
            markets=tuple(x.strip().upper() for x in markets.split(",") if x.strip()),
            boards=tuple(x.strip() for x in (boards or "").split(",") if x.strip()),
            use_cache=not no_cache,
            window=window,
            min_observations=min_observations,
            max_calendar_span=(-1 if max_calendar_span == -1 else max_calendar_span),
        )
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]factor compute-all error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = {"info": info, "factors": rows}
    if as_json:
        _print_json(payload)
        return
    table = Table(show_header=True, header_style="bold", title="Factor compute-all")
    for col in ("Factor", "Rows", "Symbols", "Dates", "Stale", "Cache hit", "Seconds"):
        table.add_column(col)
    for r in rows:
        table.add_row(
            r["factor_id"], f"{r['rows']:,}", str(r["symbols"]), f"{r['min_date']}..{r['max_date']}",
            str(r["stale_rows"]), "yes" if r["cache_hit"] else "no", f"{r['elapsed_seconds']:.2f}",
        )
    console.print(table)
    console.print(f"[dim]window_mode={window_mode} data_version={info['data_version']} total={info['total_elapsed_seconds']:.2f}s[/dim]")


def _quick_research_config(
    factors: list[str],
    *,
    start: str,
    end: str,
    horizon: int,
    title: str,
    hypothesis: str,
    research_type: str,
    research_id: str | None,
    window_mode: str = "valid_observations",
    include_correlation: bool = True,
    quick: bool = True,
    top_n: int = 30,
    markets: str = "SH,SZ",
    sample: str = "complete_case",
    return_mode: str = "close_to_close",
    bootstrap: int = 0,
    research_stage: str = "exploratory",
    quantiles: int = 10,
    min_obs: int = 20,
):
    from quantlab.research.engine import FactorSpecConfig, ResearchConfig

    return ResearchConfig(
        research_id=research_id or "",
        title=title,
        hypothesis=hypothesis,
        research_type=research_type,
        research_stage=research_stage,
        factors=[FactorSpecConfig(f) for f in factors],
        start_date=parse_date(start),
        end_date=parse_date(end),
        markets=tuple(x.strip().upper() for x in markets.split(",") if x.strip()),
        window_mode=window_mode,
        preprocess=PreprocessConfig(),
        primary_horizon=horizon,
        quantile_horizons=(horizon,) if quick else (1, 5, 20),
        extreme_horizons=(horizon,) if quick else (1, 5, 10, 20),
        quantiles=quantiles,
        quantile_group_sets=(5, 10) if quick else (5, 10, 20),
        min_obs=min_obs,
        sample=sample,
        return_mode=return_mode,
        top_n=top_n,
        include_extreme=not quick,
        include_stability=not quick,
        include_turnover=True,
        include_correlation=include_correlation,
        include_quantile_median=not quick,
        include_characteristics=not quick,
        include_forward_sample_comparison=not quick,
        include_turnover_compare=not quick,
        bootstrap=bootstrap,
    )


@factor_app.command("analyze-all")
def factor_analyze_all(
    ctx: typer.Context,
    factors: str | None = typer.Option(None, "--factors", help="Comma-separated factors (default: all 39 built-in)."),
    start: str = typer.Option("2016-01-01", "--start", help="Start date YYYY-MM-DD."),
    end: str = typer.Option("2025-12-31", "--end", help="End date YYYY-MM-DD."),
    horizon: int = typer.Option(5, "--horizon", help="Primary horizon (trading days)."),
    window_mode: str = typer.Option("valid_observations", "--window-mode", help="valid_observations | trading_days."),
    full: bool = typer.Option(False, "--full", help="Full extreme/stability analyses (slower)."),
    top_n: int = typer.Option(30, "--top-n", help="Top-N for turnover."),
    min_observations: int = typer.Option(20, "--min-observations", help="Minimum cross-section observations."),
    markets: str = typer.Option("SH,SZ", "--markets", help="Comma-separated markets (universe)."),
    research_id: str | None = typer.Option(None, "--research-id", help="Explicit research id."),
    force: bool = typer.Option(False, "--force", help="Rerun even if a completed run exists."),
    bootstrap: int = typer.Option(0, "--bootstrap", help="Block bootstrap draws (0 = off)."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Batch-evaluate the factor library (IC/RankIC/quantiles/turnover/decay/correlation/FDR)."""
    from quantlab.research.engine import run_research
    from quantlab.research.quick import ALL_BUILTIN_FACTORS

    state = _state(ctx)
    store = state.store()
    flist = [x.strip() for x in factors.split(",") if x.strip()] if factors else list(ALL_BUILTIN_FACTORS)
    cfg = _quick_research_config(
        flist,
        start=start,
        end=end,
        horizon=horizon,
        title=f"Factor library batch evaluation {start}..{end}",
        hypothesis="批量评价内置量价因子库，识别信号、稳定性、换手与冗余；仅作研究记录。",
        research_type="batch_evaluation",
        research_id=research_id or f"res_factor_library_{start}_{end}_h{horizon}",
        window_mode=window_mode,
        include_correlation=True,
        quick=not full,
        top_n=top_n,
        bootstrap=bootstrap,
        min_obs=min_observations,
        markets=markets,
    )
    try:
        meta = run_research(store, cfg, force=force)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]factor analyze-all error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    rd = Path(meta["artifacts_dir"])
    summary = json.loads((rd / "factor_summary.json").read_text(encoding="utf-8")) if (rd / "factor_summary.json").exists() else {}
    lib = summary.get("library_summary") or []
    payload = {
        "research_id": meta["run_id"],
        "artifacts_dir": str(rd),
        "status": meta.get("status"),
        "data_version": meta.get("data_version"),
        "elapsed_seconds": meta.get("elapsed_seconds"),
        "n_factors": len(lib),
        "library_summary": lib,
        "report_path": str(rd / "report.html"),
        "overview_path": str(rd / "factor_library_overview.html"),
        "resumed": meta.get("resumed", False),
    }
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab factor analyze-all[/bold]  research_id={meta['run_id']} status={meta.get('status')}")
    console.print(f"  factors={len(lib)} data_version={meta.get('data_version')} elapsed={meta.get('elapsed_seconds')}s")
    console.print(f"  summary: {rd / 'factor_summary.json'}")
    console.print(f"  overview: {rd / 'factor_library_overview.html'}")
    console.print(f"  report:   {rd / 'report.html'}")


@factor_app.command("compare")
def factor_compare(
    ctx: typer.Context,
    factor_a: str = typer.Argument(..., help="First factor."),
    factor_b: str = typer.Argument(..., help="Second factor."),
    start: str = typer.Option("2016-01-01", "--start"),
    end: str = typer.Option("2025-12-31", "--end"),
    horizon: int = typer.Option(5, "--horizon"),
    window_mode: str = typer.Option("valid_observations", "--window-mode"),
    min_observations: int = typer.Option(20, "--min-observations"),
    markets: str = typer.Option("SH,SZ", "--markets"),
    force: bool = typer.Option(False, "--force"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compare two factors on the same data version and window."""
    from quantlab.research.engine import run_research

    state = _state(ctx)
    store = state.read_store()
    cfg = _quick_research_config(
        [factor_a, factor_b], start=start, end=end, horizon=horizon,
        title=f"Compare {factor_a} vs {factor_b}",
        hypothesis=f"比较 {factor_a} 与 {factor_b} 的预测能力、分组收益与相关性。",
        research_type="factor_comparison",
        research_id=f"res_compare_{factor_a}__{factor_b}_{start}_{end}_h{horizon}",
        window_mode=window_mode, include_correlation=True, quick=True, min_obs=min_observations,
        markets=markets,
    )
    try:
        meta = run_research(store, cfg, force=force)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]factor compare error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    rd = Path(meta["artifacts_dir"])
    summary = json.loads((rd / "factor_summary.json").read_text(encoding="utf-8"))
    payload = {
        "research_id": meta["run_id"],
        "artifacts_dir": str(rd),
        "data_version": meta.get("data_version"),
        "library_summary": summary.get("library_summary"),
        "correlation": summary.get("correlation"),
        "report_path": str(rd / "report.html"),
        "overview_path": str(rd / "factor_library_overview.html"),
    }
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab factor compare[/bold]  {factor_a} vs {factor_b}  research_id={meta['run_id']}")
    for r in summary.get("library_summary") or []:
        console.print(
            f"  {r['factor_id']}: IC={r.get('ic_mean')} RankIC={r.get('rank_ic_mean')} "
            f"NW t={r.get('rank_ic_nw_t_stat')} 10组多空={r.get('group10_spread')} mono={r.get('group10_monotonicity')}"
        )
    pairs = (summary.get("correlation") or {}).get("high_corr_pairs") or []
    console.print(f"  correlation artifacts: {rd / 'correlation.parquet'} (high_corr_pairs={len(pairs)})")


@factor_app.command("correlation")
def factor_correlation(
    ctx: typer.Context,
    factors: str | None = typer.Option(None, "--factors", help="Comma-separated factors (default: 8 legacy factors)."),
    start: str = typer.Option("2016-01-01", "--start"),
    end: str = typer.Option("2025-12-31", "--end"),
    horizon: int = typer.Option(5, "--horizon"),
    window_mode: str = typer.Option("valid_observations", "--window-mode"),
    min_observations: int = typer.Option(20, "--min-observations"),
    markets: str = typer.Option("SH,SZ", "--markets"),
    force: bool = typer.Option(False, "--force"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Correlation, redundancy, clustering and incremental prediction across factors."""
    from quantlab.research.engine import run_research

    state = _state(ctx)
    store = state.read_store()
    default_factors = ["reversal_5", "reversal_10", "reversal_20", "momentum_20", "momentum_60", "volatility_20", "amount_mean_20", "volume_ratio_20"]
    flist = [x.strip() for x in factors.split(",") if x.strip()] if factors else default_factors
    if len(flist) < 2:
        raise typer.BadParameter("correlation requires at least two factors")
    cfg = _quick_research_config(
        flist, start=start, end=end, horizon=horizon,
        title="Factor correlation analysis",
        hypothesis="分析因子间截面相关性、因子收益相关性、聚类与正交化增量预测能力，识别冗余因子。",
        research_type="correlation_analysis",
        research_id=f"res_correlation_{len(flist)}f_{start}_{end}_h{horizon}",
        window_mode=window_mode, include_correlation=True, quick=True, min_obs=min_observations,
        markets=markets,
    )
    try:
        meta = run_research(store, cfg, force=force)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]factor correlation error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    rd = Path(meta["artifacts_dir"])
    corr = json.loads((rd / "correlation_summary.json").read_text(encoding="utf-8")) if (rd / "correlation_summary.json").exists() else {}
    payload = {"research_id": meta["run_id"], "artifacts_dir": str(rd), "data_version": meta.get("data_version"), "correlation": corr, "correlation_path": str(rd / "correlation.parquet")}
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab factor correlation[/bold]  research_id={meta['run_id']}")
    console.print(f"  high correlation pairs (>=0.7): {len(corr.get('high_corr_pairs') or [])}")
    for p in (corr.get("high_corr_pairs") or [])[:20]:
        console.print(f"    {p['factor_a']} vs {p['factor_b']}: {p['correlation']:.3f} ({p['classification']})")
    console.print(f"  clusters: {json.dumps(corr.get('clusters', []), ensure_ascii=False)[:800]}")
    console.print(f"  artifacts: {rd}")


@factor_app.command("decay")
def factor_decay_cmd(
    ctx: typer.Context,
    factor: str = typer.Argument(..., help="Factor name."),
    start: str = typer.Option("2016-01-01", "--start"),
    end: str = typer.Option("2025-12-31", "--end"),
    window_mode: str = typer.Option("valid_observations", "--window-mode"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Factor IC decay, autocorrelation, half-life and turnover/cost vs horizon."""
    from quantlab.research.quick import quick_analysis

    state = _state(ctx)
    store = state.read_store()
    try:
        cfg, res = quick_analysis(
            store, factor, start=parse_date(start), end=parse_date(end), horizon=5,
            window_mode=window_mode, include_extreme=False, include_stability=False,
            include_turnover=False, include_quantile_median=False, quantile_horizons=(5,),
        )
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]factor decay error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = {"factor_id": res.factor_id, "data_version": res.data_version, "decay": res.summary["decay"], "rows": res.frames["factor_decay"].to_dicts()}
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab factor decay[/bold]  {res.factor_id}  data_version={res.data_version}")
    for r in payload["rows"]:
        console.print(
            f"  h={r['horizon']:>2} IC={r.get('ic_mean')} RankIC={r.get('rank_ic_mean')} "
            f"autocorr={r.get('factor_autocorrelation')} turnover={r.get('turnover_one_way')} "
            f"ann_cost={r.get('annualized_cost_drag')}"
        )
    console.print(f"  half-life RankIC: {json.dumps(res.summary['decay'].get('half_life_rank_ic'), ensure_ascii=False)}")


@factor_app.command("quantile")
def factor_quantile_cmd(
    ctx: typer.Context,
    factor: str = typer.Argument(..., help="Factor name."),
    groups: int = typer.Option(10, "--groups", help="Number of quantile groups (5/10/20/50/custom)."),
    horizon: int = typer.Option(5, "--horizon", help="Forward-return horizon (trading days)."),
    start: str = typer.Option("2016-01-01", "--start"),
    end: str = typer.Option("2025-12-31", "--end"),
    window_mode: str = typer.Option("valid_observations", "--window-mode"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Quantile group returns, risk, monotonicity and non-overlapping NAV."""
    from quantlab.research.quick import quick_analysis

    state = _state(ctx)
    store = state.read_store()
    try:
        cfg, res = quick_analysis(
            store, factor, start=parse_date(start), end=parse_date(end), horizon=horizon,
            window_mode=window_mode, quantiles=groups, quantile_group_sets=(groups,),
            quantile_horizons=(horizon,), include_extreme=False, include_stability=False,
            include_turnover=False,
        )
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]factor quantile error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    qkey = f"h{horizon}_g{groups}"
    q = (res.summary.get("quantile") or {}).get(qkey) or {}
    payload = {"factor_id": res.factor_id, "data_version": res.data_version, "horizon": horizon, "n_groups": groups, "quantile": q, "groups": res.frames["quantile_returns"].filter((pl.col("horizon") == horizon) & (pl.col("n_groups") == groups)).to_dicts()}
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab factor quantile[/bold]  {res.factor_id} groups={groups} horizon={horizon}")
    for g in q.get("groups") or []:
        console.print(
            f"  Q{g['quantile']:>2}: mean={g.get('mean_forward_return')} median={g.get('median_forward_return')} "
            f"ann={((g.get('nav') or {}).get('annualized_return'))} sharpe={((g.get('nav') or {}).get('sharpe'))} "
            f"maxdd={((g.get('nav') or {}).get('max_drawdown'))} n={g.get('avg_stocks_per_date')}"
        )
    console.print(f"  top-minus-bottom={((q.get('top_minus_bottom') or {}).get('mean_forward_return'))} monotonicity={((q.get('monotonicity') or {}).get('spearman_group_index_vs_mean_return'))}")


@factor_app.command("extreme")
def factor_extreme_cmd(
    ctx: typer.Context,
    factor: str = typer.Argument(..., help="Factor name."),
    horizon: int = typer.Option(5, "--horizon", help="Forward-return horizon (trading days)."),
    start: str = typer.Option("2016-01-01", "--start"),
    end: str = typer.Option("2025-12-31", "--end"),
    window_mode: str = typer.Option("valid_observations", "--window-mode"),
    window: int | None = typer.Option(None, "--window", help="Override factor window."),
    min_observations: int | None = typer.Option(None, "--min-observations", help="Minimum cross-section observations."),
    sample: str = typer.Option("complete_case", "--sample"),
    return_mode: str = typer.Option("close_to_close", "--return-mode"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Extreme rank bands (cumulative & exclusive) and nonlinearity diagnostics."""
    from quantlab.research.quick import quick_analysis

    state = _state(ctx)
    store = state.read_store()
    try:
        cfg, res = quick_analysis(
            store, factor, start=parse_date(start), end=parse_date(end), horizon=horizon,
            window_mode=window_mode, window=window, sample=sample, return_mode=return_mode,
            include_extreme=True, include_stability=False, include_turnover=False,
            quantile_horizons=(horizon,), extreme_horizons=(horizon,),
            min_obs=min_observations or 20,
        )
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]factor extreme error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = {
        "factor_id": res.factor_id,
        "data_version": res.data_version,
        "horizon": horizon,
        "extreme": res.summary.get("extreme"),
        "groups": res.frames["extreme_groups"].to_dicts(),
    }
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab factor extreme[/bold]  {res.factor_id} horizon={horizon} sample={sample}")
    for r in res.frames["extreme_groups"].filter(pl.col("band_family").is_in(["cumulative_absolute_rank", "exclusive_absolute_rank"])).to_dicts():
        console.print(
            f"  [{r['band_family'][:10]}] {r['band']:<10} mean={r.get('mean_forward_return')} "
            f"loss={r.get('prob_loss')} <-10%={r.get('prob_below_-10pct')} n={r.get('n_obs')} "
            f"delist={r.get('future_delisted_ratio')} supercent={r.get('st_ratio')}"
        )
    nl = (res.summary.get("extreme") or {}).get("nonlinearity") or {}
    console.print(f"  nonlinearity: {json.dumps(nl, ensure_ascii=False)}")


@factor_app.command("cache")
def factor_cache_cmd(
    ctx: typer.Context,
    action: str = typer.Argument("status", help="status | clear"),
    factor: str | None = typer.Option(None, "--factor", help="Filter/clear one factor."),
    layer: str | None = typer.Option(None, "--layer", help="raw | preprocessed."),
    data_version: str | None = typer.Option(None, "--data-version", help="Filter/clear a data version."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Inspect or invalidate the local FactorStore cache."""
    state = _state(ctx)
    fstore = FactorStore(state.settings.artifacts_dir)
    if action == "clear":
        n = fstore.invalidate(factor_id=factor, layer=layer, data_version=data_version)
        payload = {"action": "clear", "removed_entries": n, "status": fstore.status()}
    elif action == "status":
        payload = {"action": "status", "status": fstore.status(), "entries": fstore.entries(factor_id=factor, layer=layer, data_version=data_version)}
    else:
        raise typer.BadParameter("action must be status or clear")
    if as_json:
        _print_json(payload)
        return
    st = payload["status"]
    console.print(f"[bold]FactorStore[/bold]  root={st['root']}")
    console.print(f"  entries={st['entries']} by_layer={st['entries_by_layer']} missing_files={st['missing_files']} size={st['total_mb']} MB")
    console.print(f"  data_versions={st['data_versions']}")
    if action == "clear":
        console.print(f"  removed={payload['removed_entries']} entries")


# ---------------------------------------------------------- Phase 3 research commands
research_app = typer.Typer(help="Factor research experiments (run/list/show/compare/replay/report/overview/search).", no_args_is_help=True)
app.add_typer(research_app, name="research")


@research_app.command("run")
def research_run_cmd(
    ctx: typer.Context,
    config: Path | None = typer.Option(None, "--config", "-c", help="Factor research YAML config path (legacy) or study config."),
    study_id: str | None = typer.Option(None, "--study-id", help="Phase 4 registered study id (runs the DAG workflow)."),
    research_id: str | None = typer.Option(None, "--research-id", help="Explicit research id."),
    background: bool = typer.Option(False, "--background", help="Run detached and return immediately."),
    force: bool = typer.Option(False, "--force", help="Rerun even if a completed run exists."),
    resume: bool = typer.Option(True, "--resume/--no-resume", help="Reuse valid step checkpoints."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan only (study mode)."),
    max_workers: int = typer.Option(1, "--max-workers", help="Parallel independent steps (study mode)."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Run (or resume) a factor research experiment (legacy --config) or a Phase 4 study (--study-id)."""
    state = _state(ctx)
    store = state.store()
    # Phase 4.1 Research Spec V2: --config v2 or registered --study-id v2
    if config is not None and _is_v2_spec_file(config):
        from quantlab.agent import envelope as env
        from quantlab.engine import registry as ereg

        try:
            spec = _load_v2_or_fail(store, config)
            rid = research_id or spec["metadata"]["id"]
            spec["metadata"]["id"] = rid
            if background:
                job_dir = state.settings.artifacts_dir / "research" / "phase4_1" / rid
                job_dir.mkdir(parents=True, exist_ok=True)
                log_path = job_dir / "run.log"
                cmd = [
                    sys.executable, "-m", "quantlab",
                    "--data-dir", str(state.settings.data_dir), "--artifacts-dir", str(state.settings.artifacts_dir),
                    "research", "run", "--config", str(config), "--research-id", rid,
                ]
                if force:
                    cmd.append("--force")
                env_vars = dict(os.environ)
                env_vars["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
                env_vars["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
                with log_path.open("a", encoding="utf-8") as lf:
                    proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env_vars, start_new_session=True)
                env.emit(env.ok(f"research {rid} started in background pid={proc.pid}", status="running", metrics={"pid": proc.pid}, artifacts={"log": str(log_path)}, next_actions=[f"uv run quantlab research status --id {rid} --json"]), as_json=as_json)
                return
            reg = ereg.register_spec(store, spec, status="REGISTERED", spec_path=str(config))
            if dry_run:
                plan = ereg.compile_registered(store, reg["research_id"], reg["version"])
                env.emit(env.ok(f"dry-run plan for {reg['research_id']}: {len(plan['nodes'])} nodes", status="DRY_RUN", metrics={"plan_hash": plan["plan_hash"], "n_nodes": len(plan["nodes"]), "experiment_plan": plan["experiment_plan"]["stats"]}, artifacts={"plan": plan}, plan_hash=plan["plan_hash"]), as_json=as_json)
                return
            res = ereg.run_registered(store, reg["research_id"], reg["version"], force=force)
            payload = env.ok(
                f"research {reg['research_id']} run {res.get('status')}",
                status=str(res.get("status")),
                metrics={"elapsed_seconds": res.get("elapsed_seconds"), "peak_memory_mb": res.get("peak_memory_mb"), "n_experiments": res.get("n_experiments"), "nodes_cached": res.get("nodes_cached"), "nodes_computed": res.get("nodes_computed"), "plan_hash": res.get("plan_hash")},
                artifacts={"run_summary": res.get("run_summary_path"), "report_html": (res.get("report_files") or {}).get("html")},
                next_actions=[f"uv run quantlab research status --id {reg['research_id']} --json", f"uv run quantlab research report --id {reg['research_id']} --json"],
                run=res,
            )
            if res.get("status") != "COMPLETED":
                payload["success"] = False
                payload["errors"] = [{"code": res.get("error_code", env.ErrorCode.WORKFLOW_FAILED), "message": str(res.get("error") or res.get("status")), "detail": None}]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None)), as_json=as_json)
        return
    if study_id is not None and _v2_registered(store, study_id):
        from quantlab.agent import envelope as env
        from quantlab.engine import registry as ereg

        try:
            if dry_run:
                plan = ereg.compile_registered(store, study_id)
                env.emit(env.ok(f"dry-run plan for {study_id}: {len(plan['nodes'])} nodes", status="DRY_RUN", metrics={"plan_hash": plan["plan_hash"], "n_nodes": len(plan["nodes"]), "experiment_plan": plan["experiment_plan"]["stats"]}, artifacts={"plan": plan}, plan=plan), as_json=as_json)
                return
            res = ereg.run_registered(store, study_id, force=force)
            payload = env.ok(
                f"research {study_id} run {res.get('status')}",
                status=str(res.get("status")),
                metrics={"elapsed_seconds": res.get("elapsed_seconds"), "peak_memory_mb": res.get("peak_memory_mb"), "n_experiments": res.get("n_experiments"), "nodes_cached": res.get("nodes_cached"), "nodes_computed": res.get("nodes_computed"), "plan_hash": res.get("plan_hash")},
                artifacts={"run_summary": res.get("run_summary_path"), "report_html": (res.get("report_files") or {}).get("html")},
                next_actions=[f"uv run quantlab research status --id {study_id} --json"],
                run=res,
            )
            if res.get("status") != "COMPLETED":
                payload["success"] = False
                payload["errors"] = [{"code": res.get("error_code", env.ErrorCode.WORKFLOW_FAILED), "message": str(res.get("error") or res.get("status")), "detail": None}]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None)), as_json=as_json)
        return
    if study_id is not None:
        from quantlab.agent import envelope as env
        from quantlab.agent import runner as study_runner

        if background:
            job_dir = state.settings.artifacts_dir / "research" / "phase4" / study_id / "jobs"
            job_dir.mkdir(parents=True, exist_ok=True)
            log_path = job_dir / "run.log"
            cmd = [
                sys.executable, "-m", "quantlab",
                "--data-dir", str(state.settings.data_dir),
                "--artifacts-dir", str(state.settings.artifacts_dir),
                "research", "run", "--study-id", study_id,
            ]
            if force:
                cmd.append("--force")
            if dry_run:
                cmd.append("--dry-run")
            env_vars = dict(os.environ)
            env_vars["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
            env_vars["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
            with log_path.open("a", encoding="utf-8") as lf:
                proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env_vars, start_new_session=True)
            payload = env.ok(
                f"study {study_id} started in background pid={proc.pid}",
                status="running",
                metrics={"pid": proc.pid, "study_id": study_id},
                artifacts={"log": str(log_path)},
                next_actions=[f"uv run quantlab research status --id {study_id} --json"],
            )
            env.emit(payload, as_json=as_json)
            return
        try:
            res = study_runner.run_study(store, study_id, dry_run=dry_run, resume=resume, force=force, max_workers=max_workers)
            payload = env.ok(
                f"study {study_id} run {res.get('status')}",
                status=str(res.get("status", "ok")),
                metrics={"elapsed_seconds": res.get("elapsed_seconds"), "peak_memory_mb": res.get("peak_memory_mb"), "n_experiments": res.get("n_experiments"), "n_steps": len(res.get("steps") or {})},
                artifacts={"run_dir": res.get("run_dir"), "report_html": str(state.settings.artifacts_dir / "research" / "phase4" / study_id / "report" / "report.html")},
                next_actions=[f"uv run quantlab research status --id {study_id} --json", f"uv run quantlab research report --study-id {study_id} --json"],
                run=res,
            )
            if res.get("status") not in ("COMPLETED", "DRY_RUN"):
                payload["success"] = False
                payload["errors"] = [{"code": env.ErrorCode.WORKFLOW_FAILED, "message": str(res.get("error") or res.get("status")), "detail": None}]
            env.emit(payload, as_json=as_json)
            return
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", env.ErrorCode.WORKFLOW_FAILED)
            env.emit(env.fail(code, str(exc)), as_json=as_json)
            return
    if config is None:
        err_console.print("[red]research run error:[/red] pass --config (factor research) or --study-id (Phase 4 study)")
        raise typer.Exit(code=1)
    from quantlab.research.engine import default_research_id, load_research_config, run_research
    try:
        cfg = load_research_config(config)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]research config error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if research_id:
        cfg.research_id = research_id
    rid = default_research_id(cfg)
    if background:
        rd = state.settings.artifacts_dir / "research" / rid
        rd.mkdir(parents=True, exist_ok=True)
        log_path = rd / "job.log"
        cmd = [
            sys.executable, "-m", "quantlab",
            "--data-dir", str(state.settings.data_dir),
            "--artifacts-dir", str(state.settings.artifacts_dir),
            "research", "run", "--config", str(config), "--research-id", rid,
        ]
        if force:
            cmd.append("--force")
        env = dict(os.environ)
        env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
        env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
        with log_path.open("a", encoding="utf-8") as lf:
            proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        payload = {"research_id": rid, "status": "running", "pid": proc.pid, "log_path": str(log_path), "artifacts_dir": str(rd)}
        if as_json:
            _print_json(payload)
        else:
            console.print(f"[bold]research run (background)[/bold] research_id={rid} pid={proc.pid}")
            console.print(f"  log: {log_path}")
            console.print(f"  check: quantlab research show --id {rid}")
        return
    try:
        meta = run_research(store, cfg, research_id=rid or None, force=force)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]research run error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    rd = Path(meta['artifacts_dir'])
    summary = json.loads((rd / "factor_summary.json").read_text(encoding="utf-8")) if (rd / "factor_summary.json").exists() else {}
    payload = {
        "research_id": meta.get("run_id"),
        "status": meta.get("status"),
        "data_version": meta.get("data_version"),
        "config_hash": meta.get("config_hash"),
        "input_hash": meta.get("input_hash"),
        "elapsed_seconds": meta.get("elapsed_seconds"),
        "peak_rss_bytes": meta.get("peak_rss_bytes"),
        "artifacts_dir": str(rd),
        "resumed": meta.get("resumed", False),
        "library_summary": summary.get("library_summary"),
        "report_path": str(rd / "report.html"),
        "overview_path": str(rd / "factor_library_overview.html"),
    }
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]quantlab research run[/bold]  research_id={meta.get('run_id')} status={meta.get('status')}")
    console.print(f"  data_version={meta.get('data_version')} elapsed={meta.get('elapsed_seconds')}s resumed={meta.get('resumed', False)}")
    console.print(f"  artifacts: {rd}")
    console.print(f"  report:    {rd / 'report.html'}")
    console.print(f"  overview:  {rd / 'factor_library_overview.html'}")
    for r in summary.get("library_summary") or []:
        console.print(f"  {r['factor_id']}: IC={r.get('ic_mean')} RankIC={r.get('rank_ic_mean')} NW t={r.get('rank_ic_nw_t_stat')} q={r.get('fdr_q_value_rank_ic')}")


@research_app.command("list")
def research_list_cmd(
    ctx: typer.Context,
    status: str | None = typer.Option(None, "--status"),
    factor: str | None = typer.Option(None, "--factor"),
    research_type: str | None = typer.Option(None, "--type"),
    search: str | None = typer.Option(None, "--search"),
    scope: str = typer.Option("factor", "--scope", help="factor (legacy) | study (Phase 4)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List research experiments (legacy factor scope) or Phase 4 studies (--scope study)."""
    from quantlab.research.manager import list_research

    state = _state(ctx)
    if scope == "study":
        from quantlab.agent import envelope as env
        from quantlab.agent import spec as spec_mod

        store = state.read_store()
        studies = spec_mod.list_studies(store, status=status)
        try:
            from quantlab.engine import registry as ereg

            existing_ids = {str(s.get("research_id")) for s in studies}
            for v in ereg.list_research(store):
                if status and v.get("status") != status:
                    continue
                if v["research_id"] in existing_ids:
                    continue
                studies.append({
                    "research_id": v["research_id"], "version": v["version"], "status": v["status"],
                    "title": v.get("name"), "research_stage": v.get("research_stage"),
                    "plan_hash": v.get("plan_hash"), "spec_hash": v.get("spec_hash"),
                    "data_version": v.get("data_version"), "registered_at": v.get("registered_at"),
                    "spec_version": "quantlab/v2",
                })
        except Exception:  # noqa: BLE001
            pass
        if search:
            q = search.lower()
            studies = [x for x in studies if q in json.dumps(x, ensure_ascii=False, default=str).lower()]
        payload = env.ok(f"{len(studies)} study(ies)", metrics={"count": len(studies)}, studies=studies)
        env.emit(payload, as_json=as_json)
        return
    rows = list_research(state.settings.artifacts_dir, status=status, factor=factor, research_type=research_type, search=search)
    if as_json:
        _print_json({"research": rows, "count": len(rows)})
        return
    table = Table(show_header=True, header_style="bold")
    for col in ("Research ID", "Status", "Type", "Stage", "Factors", "Best RankIC", "Elapsed s", "Data version"):
        table.add_column(col)
    for r in rows:
        table.add_row(
            str(r["research_id"]), str(r["status"]), str(r.get("research_type") or ""),
            str(r.get("research_stage") or ""), ",".join(r.get("factors") or [])[:48],
            f"{r.get('best_factor_rank_ic'):.4f}" if isinstance(r.get("best_factor_rank_ic"), (int, float)) else "-",
            f"{r.get('elapsed_seconds'):.1f}" if isinstance(r.get("elapsed_seconds"), (int, float)) else "-",
            str(r.get("data_version") or ""),
        )
    console.print(table)
    console.print(f"[dim]{len(rows)} research experiment(s)[/dim]")


@research_app.command("show")
def research_show_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Research id (factor research or Phase 4 study)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show one research experiment (factor research legacy) or Phase 4 study (auto-detected)."""
    from quantlab.research.manager import show_research

    state = _state(ctx)
    if _v2_registered(state.read_store(), research_id):
        from quantlab.agent import envelope as env
        from quantlab.engine import registry as ereg

        try:
            st = ereg.research_status(state.read_store(), research_id)
            rec = ereg.get_spec_record(state.read_store(), research_id)
            st["plan"] = rec["spec"] if rec else None
            payload = env.ok(f"research {research_id} status={st.get('status')}", status=str(st.get("status")), metrics={"version": st.get("version"), "latest_run_status": (st.get("latest_run") or {}).get("status")}, artifacts={"artifacts_dir": st.get("artifacts_dir")}, study=st)
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)
        return
    if research_id.startswith("study_"):
        from quantlab.agent import envelope as env
        from quantlab.agent import runner as study_runner

        try:
            data = study_runner.study_show(state.read_store(), research_id)
            payload = env.ok(f"study {research_id} status={data.get('status')}", status=str(data.get("status")), metrics={"version": data.get("version"), "latest_run_status": (data.get("latest_run") or {}).get("status")}, artifacts={"artifacts_dir": data.get("artifacts_dir")}, study=data)
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)
        return
    try:
        payload = show_research(state.settings.artifacts_dir, research_id)
    except QuantlabError as exc:
        err_console.print(f"[red]research show error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    meta = payload.get("metadata") or {}
    console.print(f"[bold]{research_id}[/bold]  status={meta.get('status')} type={meta.get('research_type')} stage={meta.get('research_stage')}")
    console.print(f"  data_version={payload.get('data_version')} config_hash={meta.get('config_hash')} elapsed={meta.get('elapsed_seconds')}s")
    if payload.get("hypothesis"):
        console.print(f"  hypothesis: {str(payload['hypothesis']).splitlines()[0][:200]}")
    table = Table(show_header=True, header_style="bold")
    for col in ("Factor", "IC", "RankIC", "RankICIR", "NW t", "FDR q", "10组多空", "单调性", "Top年化", "换手", "年化成本"):
        table.add_column(col)
    for r in payload.get("library_summary") or []:
        def f(v, d=4):
            return f"{v:.{d}f}" if isinstance(v, (int, float)) else "-"
        table.add_row(
            str(r.get("factor_id")), f(r.get("ic_mean")), f(r.get("rank_ic_mean")), f(r.get("rank_icir"), 3),
            f(r.get("rank_ic_nw_t_stat"), 2), f(r.get("fdr_q_value_rank_ic")), f(r.get("group10_spread")),
            f(r.get("group10_monotonicity"), 3), f(r.get("long_only_top_annualized"), 3),
            f(r.get("turnover_one_way"), 3), f(r.get("annualized_cost_drag"), 3),
        )
    console.print(table)
    console.print(f"  artifacts: {payload.get('artifacts_dir')}")
    if meta.get("error"):
        console.print(f"  error: {meta['error']}", style="red")


@research_app.command("compare")
def research_compare_cmd(
    ctx: typer.Context,
    id_a: str = typer.Argument(..., help="First research id."),
    id_b: str = typer.Argument(..., help="Second research id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compare library metrics of two research experiments."""
    from quantlab.research.manager import compare_research

    state = _state(ctx)
    if id_a.startswith("study_") or id_b.startswith("study_"):
        from quantlab.agent import envelope as env
        from quantlab.agent import runner as study_runner

        try:
            data = study_runner.study_compare(state.read_store(), id_a, id_b)
            payload = env.ok(f"compared {id_a} vs {id_b}: {len(data.get('different_fields') or [])} differing plan fields", metrics={"different_fields": len(data.get("different_fields") or [])}, comparison=data)
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)
        return
    try:
        payload = compare_research(state.settings.artifacts_dir, id_a, id_b)
    except QuantlabError as exc:
        err_console.print(f"[red]research compare error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]research compare[/bold]  {id_a} vs {id_b}")
    console.print(f"  data_version: {payload.get('data_version_a')} vs {payload.get('data_version_b')}")
    table = Table(show_header=True, header_style="bold")
    for col in ("Factor", "Metric", "Run A", "Run B", "Delta"):
        table.add_column(col)
    for d in payload.get("metric_diffs") or []:
        va = f"{d['run_a']:.5f}" if isinstance(d.get("run_a"), (int, float)) else str(d.get("run_a"))
        vb = f"{d['run_b']:.5f}" if isinstance(d.get("run_b"), (int, float)) else str(d.get("run_b"))
        vd = f"{d['delta']:+.5f}" if isinstance(d.get("delta"), (int, float)) else "-"
        table.add_row(str(d["factor_id"]), str(d["metric"]), va, vb, vd)
    console.print(table)


@research_app.command("replay")
def research_replay_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Research id to replay."),
    keep: bool = typer.Option(False, "--keep", help="Keep replay artifacts."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Re-run a saved experiment config and verify artifact reproducibility."""
    from quantlab.research.manager import replay_research

    state = _state(ctx)
    store = state.store()
    try:
        payload = replay_research(store, research_id, keep=keep)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]research replay error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]research replay[/bold]  {research_id} -> {payload['replay_research_id']}  identical={payload['identical']}")
    for c in payload.get("checks") or []:
        console.print(f"  {c['artifact']}: {'OK' if c['identical'] else 'DIFF'}")
    if payload.get("mismatches"):
        console.print(f"  mismatches: {payload['mismatches']}", style="red")


@research_app.command("report")
def research_report_cmd(
    ctx: typer.Context,
    research_id: str | None = typer.Option(None, "--id", help="Factor research id."),
    study_id: str | None = typer.Option(None, "--study-id", help="Phase 4 study id."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Output HTML path (default: artifacts/research/<id>/report.html)."),
    overview: bool = typer.Option(False, "--overview", help="Generate the factor library overview instead."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Regenerate the HTML research report from saved artifacts (factor research or Phase 4 study)."""
    from quantlab.research.report_html import (
        generate_factor_library_overview,
        generate_factor_report,
    )

    state = _state(ctx)
    _store = state.store()
    _sid = study_id or research_id
    if _v2_registered(_store, _sid):
        from quantlab.agent import envelope as env
        from quantlab.engine import registry as ereg

        try:
            res = ereg.regenerate_report(_store, str(_sid), output=output)
            payload = env.ok(f"research report regenerated for {_sid} ({res.get('n_sections')} sections)", metrics={"n_sections": res.get("n_sections")}, artifacts=res.get("artifacts") or {})
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)
        return
    if study_id is not None or (research_id is not None and research_id.startswith("study_")):
        from quantlab.agent import envelope as env
        from quantlab.agent import runner as study_runner

        sid = study_id or research_id
        try:
            res = study_runner.regenerate_report(_store, str(sid), output=output)
            payload = env.ok(f"study report regenerated for {sid} ({res.get('n_sections')} sections)", metrics={"n_sections": res.get("n_sections")}, artifacts=res.get("artifacts") or {})
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)
        return
    if research_id is None:
        err_console.print("[red]research report error:[/red] pass --id or --study-id")
        raise typer.Exit(code=1)
    rd = state.settings.artifacts_dir / "research" / research_id
    if not (rd / "factor_summary.json").exists():
        err_console.print(f"[red]research report error:[/red] research {research_id!r} artifacts not found in {rd}")
        raise typer.Exit(code=1)
    try:
        path = generate_factor_library_overview(rd) if overview else generate_factor_report(rd)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(path.read_bytes())
            path = output
    except Exception as exc:  # noqa: BLE001
        err_console.print(f"[red]research report error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = {"research_id": research_id, "report_path": str(path), "kind": "overview" if overview else "factor_report"}
    if as_json:
        _print_json(payload)
    else:
        console.print(f"Report for {research_id} written to {path}")


@research_app.command("overview")
def research_overview_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Research id."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Output HTML path."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the static interactive Factor Library Overview HTML."""
    from quantlab.research.report_html import generate_factor_library_overview

    state = _state(ctx)
    rd = state.settings.artifacts_dir / "research" / research_id
    if not (rd / "factor_summary.json").exists():
        err_console.print(f"[red]research overview error:[/red] research {research_id!r} not found in {rd}")
        raise typer.Exit(code=1)
    try:
        path = generate_factor_library_overview(rd)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(path.read_bytes())
            path = output
    except Exception as exc:  # noqa: BLE001
        err_console.print(f"[red]research overview error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = {"research_id": research_id, "overview_path": str(path)}
    if as_json:
        _print_json(payload)
    else:
        console.print(f"Factor library overview for {research_id} written to {path}")


@research_app.command("export")
def research_export_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Research id."),
    output: Path = typer.Option(..., "--output", "-o", help="Output directory for JSON/CSV/HTML export."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Export key artifacts of a research experiment as JSON/CSV/HTML."""
    from quantlab.research.manager import export_research

    state = _state(ctx)
    try:
        payload = export_research(state.settings.artifacts_dir, research_id, output)
    except QuantlabError as exc:
        err_console.print(f"[red]research export error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
    else:
        console.print(f"Exported {payload['count']} files for {research_id} to {payload['output_dir']}")


@research_app.command("search")
def research_search_cmd(
    ctx: typer.Context,
    query: str = typer.Option(..., "--query", "-q", help="Search text (hypothesis / title / factors)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Search prior research records to see whether a similar hypothesis was tested."""
    from quantlab.research.manager import search_research

    state = _state(ctx)
    payload = search_research(state.settings.artifacts_dir, query)
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]research search[/bold]  query={query!r}  matches={payload['n_matches']}")
    for m in payload.get("matches") or []:
        console.print(f"  {m['research_id']} [{m.get('status')}] {m.get('title')} factors={m.get('factors')} score={m['match_score']}")



# ---------------------------------------------------- Phase 3.1 experiment commands
experiment_app = typer.Typer(
    help="Phase 3.1 selection-strategy experiments (run/status/resume/compare/monte-carlo/sensitivity/attribution/report).",
    no_args_is_help=True,
)
app.add_typer(experiment_app, name="experiment")

_P31_DEFAULT_CONFIG = Path("configs/experiments/phase3_1.yaml")


def _p31_load(ctx: typer.Context, config: Path) -> tuple[Any, Any, Any]:
    from quantlab.experiments.phase31 import exp_dir, load_phase31_config

    state = _state(ctx)
    store = state.store()
    try:
        exp = load_phase31_config(config)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]experiment config error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    exp_dir(exp, state.settings.artifacts_dir)
    return state, store, exp


def _p31_launch_background(
    state: Any, exp: dict[str, Any], subargs: list[str], log_name: str
) -> dict[str, Any]:
    from quantlab.experiments.phase31 import exp_dir

    out = exp_dir(exp, state.settings.artifacts_dir)
    jobs_dir = state.settings.artifacts_dir / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    log_path = jobs_dir / f"{log_name}.log"
    cmd = [
        sys.executable,
        "-m",
        "quantlab",
        "--data-dir",
        str(state.settings.data_dir),
        "--artifacts-dir",
        str(state.settings.artifacts_dir),
        *subargs,
    ]
    env = dict(os.environ)
    env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
    env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
    with log_path.open("a", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    return {"status": "running", "pid": proc.pid, "log_path": str(log_path), "artifacts_dir": str(out)}


def _p31_status_payload(settings: Any, exp: dict[str, Any]) -> dict[str, Any]:
    from quantlab.experiments.phase31 import exp_dir, read_json

    out = exp_dir(exp, settings.artifacts_dir)
    jobs = []
    for sp in sorted(out.glob("*/status.json")):
        try:
            st = read_json(sp)
        except Exception:  # noqa: BLE001
            continue
        jobs.append(
            {
                "job_name": st.get("job_name") or sp.parent.name,
                "status": st.get("status"),
                "total": st.get("total"),
                "completed_now": st.get("completed_now"),
                "failed": st.get("failed"),
                "remaining": st.get("remaining"),
                "elapsed_seconds": st.get("elapsed_seconds"),
                "avg_seconds_per_run": st.get("avg_seconds_per_run"),
                "eta_seconds": st.get("eta_seconds"),
                "last_run_id": st.get("last_run_id"),
                "last_status": st.get("last_status"),
                "updated_at": st.get("updated_at"),
            }
        )
    group_files = {
        "strategies": "strategies_meta.json",
        "attribution": "attribution.json",
        "gap_analysis": "gap_analysis.json",
        "rank_research": "rank_research_meta.json",
        "rank_engine": "rank_engine_meta.json",
        "filters": "filters_meta.json",
        "sensitivity": "sensitivity_meta.json",
        "capital": "capital_meta.json",
        "regimes": "regimes_meta.json",
        "monte_carlo_summary": "mc_summary_1000.json",
    }
    groups = {}
    for g, fname in group_files.items():
        fp = out / fname
        if fp.exists():
            try:
                d = read_json(fp)
                groups[g] = {"exists": True, "elapsed_seconds": d.get("elapsed_seconds") if isinstance(d, dict) else None}
            except Exception:  # noqa: BLE001
                groups[g] = {"exists": True}
        else:
            groups[g] = {"exists": False}
    meta = read_json(out / "run_meta.json") if (out / "run_meta.json").exists() else {}
    report = out / "report.html"
    return {
        "experiment_id": exp.get("experiment_id"),
        "config_hash": exp.get("config_hash"),
        "artifacts_dir": str(out),
        "jobs": jobs,
        "groups": groups,
        "runs": meta.get("runs") or [],
        "report_path": str(report) if report.exists() else None,
    }


@experiment_app.command("run")
def experiment_run_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c", help="Phase 3.1 experiment YAML config."),
    groups: str | None = typer.Option(None, "--groups", help="Comma-separated subset: strategies,attribution,gap_analysis,rank_research,rank_engine,filters,sensitivity,capital,regimes,monte_carlo."),
    force: bool = typer.Option(False, "--force", help="Rerun completed tasks/groups."),
    no_full_artifacts: bool = typer.Option(False, "--no-full-artifacts", help="Skip saving full artifacts for representative runs."),
    background: bool = typer.Option(False, "--background", help="Run detached in a background process."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Run (or resume) Phase 3.1 experiment groups with checkpointed resume."""
    from quantlab.experiments.phase31 import GROUP_ORDER, run_experiment

    state, store, exp = _p31_load(ctx, config)
    selected = [g.strip() for g in groups.split(",") if g.strip()] if groups else (GROUP_ORDER + ["monte_carlo"])
    unknown = [g for g in selected if g not in GROUP_ORDER and g != "monte_carlo"]
    if unknown:
        raise typer.BadParameter(f"unknown experiment group(s): {unknown}")
    if background:
        sub = ["experiment", "run", "--config", str(config)]
        if groups:
            sub += ["--groups", groups]
        if force:
            sub.append("--force")
        if no_full_artifacts:
            sub.append("--no-full-artifacts")
        payload = _p31_launch_background(state, exp, sub, f"experiment_{exp.get('experiment_id')}_run")
        if as_json:
            _print_json(payload)
        else:
            console.print(f"[bold]experiment run (background)[/bold] pid={payload['pid']} log={payload['log_path']}")
        return
    try:
        payload = run_experiment(store, exp, groups=selected, force=force, save_full=not no_full_artifacts)
    except QuantlabError as exc:
        err_console.print(f"[red]experiment run error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        compact = {
            "groups": payload.get("groups"),
            "elapsed_seconds": payload.get("elapsed_seconds"),
            "results": {
                k: {kk: vv for kk, vv in (v or {}).items() if kk in ("elapsed_seconds", "n_rows", "n_tasks", "data_version", "status")}
                for k, v in (payload.get("results") or {}).items()
            },
        }
        _print_json(compact)
        return
    console.print(f"[bold]Phase 3.1 run finished[/bold] groups={payload.get('groups')} elapsed={payload.get('elapsed_seconds')}s")
    for k, v in (payload.get("results") or {}).items():
        console.print(f"  {k}: {json.dumps(v, default=str)[:200]}")


@experiment_app.command("resume")
def experiment_resume_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c"),
    groups: str | None = typer.Option(None, "--groups"),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Resume an interrupted Phase 3.1 run (reuses completed tasks/checkpoints)."""
    experiment_run_cmd(ctx, config=config, groups=groups, force=False, no_full_artifacts=False, background=background, as_json=as_json)


@experiment_app.command("status")
def experiment_status_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show Phase 3.1 experiment job progress, ETA and completed groups."""
    from quantlab.experiments.phase31 import load_phase31_config

    state = _state(ctx)
    try:
        exp = load_phase31_config(config)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]experiment config error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    payload = _p31_status_payload(state.settings, exp)
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]Phase 3.1[/bold] {payload['experiment_id']}  artifacts={payload['artifacts_dir']}")
    for j in payload["jobs"]:
        console.print(
            f"  job {j['job_name']}: {j['completed_now']}/{j['total']} done, failed={j['failed']}, "
            f"remaining={j['remaining']}, elapsed={j['elapsed_seconds']}s, eta={j['eta_seconds']}s, {j['status']}"
        )
    for g, v in payload["groups"].items():
        console.print(f"  group {g}: {'done' if v.get('exists') else 'pending'}")
    if payload["report_path"]:
        console.print(f"  report: {payload['report_path']}")


@experiment_app.command("monte-carlo")
def experiment_monte_carlo_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c"),
    runs: int | None = typer.Option(None, "--runs", help="Number of random-selection seeds (default from config: 1000)."),
    shards: int = typer.Option(1, "--shards", help="Split seeds into N independent resumable shard jobs (controlled concurrency)."),
    shard: int = typer.Option(0, "--shard", help="Which shard (0-based) this process runs."),
    force: bool = typer.Option(False, "--force", help="Rerun even if completed."),
    summary_only: bool = typer.Option(False, "--summary-only", help="Only recompute summaries from completed seeds."),
    save_representatives: bool = typer.Option(False, "--save-representatives", help="Save full artifacts for best/worst/median/p05/p95 seeds."),
    background: bool = typer.Option(False, "--background", help="Run detached in a background process."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run checkpointed Monte Carlo random-selection experiments (10/100/1000 seeds)."""
    from quantlab.experiments.phase31 import (
        exp_dir,
        run_monte_carlo_group,
        save_mc_representatives,
        summarize_monte_carlo,
    )

    state, store, exp = _p31_load(ctx, config)
    if background:
        sub = ["experiment", "monte-carlo", "--config", str(config)]
        if runs is not None:
            sub += ["--runs", str(runs)]
        if shards > 1:
            sub += ["--shards", str(shards), "--shard", str(shard)]
        if force:
            sub.append("--force")
        if summary_only:
            sub.append("--summary-only")
        if save_representatives:
            sub.append("--save-representatives")
        payload = _p31_launch_background(state, exp, sub, f"experiment_mc_s{shard}of{shards}")
        if as_json:
            _print_json(payload)
        else:
            console.print(f"[bold]monte-carlo (background)[/bold] pid={payload['pid']} log={payload['log_path']}")
        return
    try:
        out = exp_dir(exp, state.settings.artifacts_dir)
        if summary_only:
            payload = summarize_monte_carlo(exp, out, runs=runs)
        else:
            payload = run_monte_carlo_group(
                store, exp, runs=runs, shards=shards, shard=shard, force=force, summarize=True
            )
        reps = None
        if save_representatives:
            reps = save_mc_representatives(store, exp, force=force)
            payload["representatives"] = reps
    except QuantlabError as exc:
        err_console.print(f"[red]monte-carlo error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        compact = {
            "checkpoints": (payload.get("summary") or payload).get("checkpoints")
            if isinstance(payload, dict)
            else None,
            "available_seeds": (payload.get("summary") or payload).get("available_seeds")
            if isinstance(payload, dict)
            else None,
            "shards": shards,
            "shard": shard,
            "representatives": payload.get("representatives") if isinstance(payload, dict) else None,
        }
        _print_json(compact)
        return
    console.print(f"[bold]monte-carlo[/bold] shard={shard}/{shards} -> {json.dumps(payload, default=str)[:300]}")


@experiment_app.command("sensitivity")
def experiment_sensitivity_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c"),
    window_mode: str | None = typer.Option(None, "--window-mode", help="trading_days | valid_observations (default: config list)."),
    force: bool = typer.Option(False, "--force"),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the position-count x rebalance-frequency sensitivity grid."""
    from quantlab.experiments.phase31 import run_sensitivity_group

    state, store, exp = _p31_load(ctx, config)
    if background:
        sub = ["experiment", "sensitivity", "--config", str(config)]
        if window_mode:
            sub += ["--window-mode", window_mode]
        if force:
            sub.append("--force")
        payload = _p31_launch_background(state, exp, sub, "experiment_sensitivity")
        if as_json:
            _print_json(payload)
        else:
            console.print(f"[bold]sensitivity (background)[/bold] pid={payload['pid']} log={payload['log_path']}")
        return
    try:
        payload = run_sensitivity_group(store, exp, force=force, window_mode=window_mode)
    except QuantlabError as exc:
        err_console.print(f"[red]sensitivity error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]sensitivity done[/bold] windows={payload.get('window_modes')} rows={payload.get('n_rows')} elapsed={payload.get('elapsed_seconds')}s")


@experiment_app.command("attribution")
def experiment_attribution_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c"),
    force: bool = typer.Option(False, "--force"),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the stepwise trading-cost attribution waterfall."""
    from quantlab.experiments.phase31 import run_attribution_group

    state, store, exp = _p31_load(ctx, config)
    if background:
        sub = ["experiment", "attribution", "--config", str(config)]
        if force:
            sub.append("--force")
        payload = _p31_launch_background(state, exp, sub, "experiment_attribution")
        if as_json:
            _print_json(payload)
        else:
            console.print(f"[bold]attribution (background)[/bold] pid={payload['pid']} log={payload['log_path']}")
        return
    try:
        payload = run_attribution_group(store, exp, force=force)
    except QuantlabError as exc:
        err_console.print(f"[red]attribution error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]attribution done[/bold] elapsed={payload.get('elapsed_seconds')}s")


@experiment_app.command("compare")
def experiment_compare_cmd(
    ctx: typer.Context,
    a: str = typer.Argument(..., help="Run id or strategy id (e.g. A/F/J)."),
    b: str = typer.Argument(..., help="Run id or strategy id."),
    window_mode: str = typer.Option("trading_days", "--window-mode"),
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compare two strategy rows (by id) from the saved Phase 3.1 summary, or two backtest run ids."""
    from quantlab.experiments.phase31 import exp_dir, load_phase31_config, read_json

    state = _state(ctx)
    store = state.store()
    if store.db.get_portfolio_run(a) is not None and store.db.get_portfolio_run(b) is not None:
        payload = compare_experiments(store, a, b)
    else:
        exp = load_phase31_config(config)
        out = exp_dir(exp, state.settings.artifacts_dir)
        sp = out / "strategies_summary.json"
        if not sp.exists():
            raise typer.BadParameter("strategies summary not found; run the strategies group first")
        rows = (read_json(sp) or {}).get("rows") or []
        ra = next((r for r in rows if str(r.get("id")) == a and r.get("window_mode") == window_mode), None)
        rb = next((r for r in rows if str(r.get("id")) == b and r.get("window_mode") == window_mode), None)
        if ra is None or rb is None:
            raise typer.BadParameter(f"strategy id not found in {window_mode}: {a!r}/{b!r}")
        keys = ["cumulative_return", "annualized_return", "annualized_volatility", "sharpe", "sortino", "calmar", "max_drawdown", "turnover_annualized", "total_costs", "profitable_years_count"]
        payload = {
            "a": {"id": a, "name": ra.get("name"), "window_mode": window_mode},
            "b": {"id": b, "name": rb.get("name"), "window_mode": window_mode},
            "rows": [
                {
                    "metric": k,
                    "a": ra.get(k),
                    "b": rb.get(k),
                    "delta_b_minus_a": (float(rb[k]) - float(ra[k]))
                    if isinstance(ra.get(k), (int, float)) and isinstance(rb.get(k), (int, float))
                    else None,
                }
                for k in keys
            ],
        }
    if as_json:
        _print_json(payload)
        return
    if "rows" in payload and payload["rows"] and "metric" in payload["rows"][0]:
        console.print(f"[bold]compare[/bold] {a} vs {b}")
        for r in payload["rows"]:
            console.print(f"  {r['metric']:<28} A={r.get('a')}  B={r.get('b')}  delta={r.get('delta_b_minus_a')}")


@experiment_app.command("report")
def experiment_report_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P31_DEFAULT_CONFIG, "--config", "-c"),
    output: Path | None = typer.Option(None, "--output", "-o", help="HTML output path."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the Chinese interactive HTML report and Markdown summary from saved artifacts."""
    from quantlab.report.phase31_html import generate_experiment_report

    state, store, exp = _p31_load(ctx, config)
    try:
        res = generate_experiment_report(store, exp, output_path=output)
    except QuantlabError as exc:
        err_console.print(f"[red]experiment report error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(res)
        return
    console.print(f"[bold]Phase 3.1 report[/bold] -> {res['report_path']}")
    console.print(f"  markdown summary: {res['summary_path']}")


# ---------------------------------------------------- Phase 3.2 experiment commands
phase32_app = typer.Typer(
    help="Phase 3.2 low-liquidity & micro-cap research (run/status/resume/summarize/report/shadow).",
    no_args_is_help=True,
)
app.add_typer(phase32_app, name="phase32")

_P32_DEFAULT_CONFIG = Path("configs/experiments/phase3_2.yaml")


def _p32_load(ctx: typer.Context, config: Path) -> tuple[Any, Any, Any]:
    from quantlab.experiments.phase32 import exp_out, load_phase32_config

    state = _state(ctx)
    store = state.store()
    try:
        exp = load_phase32_config(config)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]phase32 config error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    exp_out(store, exp)
    return state, store, exp


def _p32_launch_background(state: Any, exp: dict[str, Any], subargs: list[str], log_name: str) -> dict[str, Any]:
    out = state.settings.artifacts_dir / "experiments" / "phase3_2"
    jobs_dir = state.settings.artifacts_dir / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    log_path = jobs_dir / f"{log_name}.log"
    cmd = [
        sys.executable,
        "-m",
        "quantlab",
        "--data-dir",
        str(state.settings.data_dir),
        "--artifacts-dir",
        str(state.settings.artifacts_dir),
        *subargs,
    ]
    env = dict(os.environ)
    env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
    env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
    with log_path.open("a", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    return {"status": "running", "pid": proc.pid, "log_path": str(log_path), "artifacts_dir": str(out)}


@phase32_app.command("run")
def phase32_run_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P32_DEFAULT_CONFIG, "--config", "-c", help="Phase 3.2 experiment YAML config."),
    groups: str | None = typer.Option(
        None, "--groups",
        help="Comma-separated subset: exp0..exp11,report (default: all in order).",
    ),
    force: bool = typer.Option(False, "--force", help="Rerun completed tasks/groups."),
    background: bool = typer.Option(False, "--background", help="Run detached in a background process."),
    shards: int = typer.Option(1, "--shards", help="Number of shards (matched-random exp10 only)."),
    shard: int = typer.Option(0, "--shard", help="Shard index 0..shards-1 (matched-random exp10 only)."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Run (or resume) Phase 3.2 experiment groups with checkpointed resume."""
    from quantlab.experiments.phase32 import GROUP_ORDER, run_exp10, run_experiment

    state, store, exp = _p32_load(ctx, config)
    selected = [g.strip() for g in groups.split(",") if g.strip()] if groups else list(GROUP_ORDER)
    unknown = [g for g in selected if g not in GROUP_ORDER]
    if unknown:
        raise typer.BadParameter(f"unknown Phase 3.2 experiment group(s): {unknown}")
    if shards > 1 or shard != 0:
        if len(selected) != 1 or selected[0] != "exp10":
            raise typer.BadParameter("--shards/--shard only apply to --groups exp10")
        if not (0 <= shard < shards):
            raise typer.BadParameter("shard must satisfy 0 <= shard < shards")
        if background:
            sub = ["phase32", "run", "--config", str(config), "--groups", "exp10", "--shards", str(shards), "--shard", str(shard)]
            if force:
                sub.append("--force")
            payload = _p32_launch_background(state, exp, sub, f"phase32_exp10_s{shard}of{shards}")
            if as_json:
                _print_json(payload)
            else:
                console.print(f"[bold]phase32 exp10 shard (background)[/bold] pid={payload['pid']} log={payload['log_path']}")
            return
        try:
            payload = run_exp10(store, exp, shard=(shard, shards), force=force)
        except QuantlabError as exc:
            err_console.print(f"[red]phase32 run error:[/red] {exc}")
            raise typer.Exit(code=1) from exc
        if as_json:
            _print_json(payload)
        else:
            console.print(
                f"[bold]phase32 exp10 shard {shard}/{shards}[/bold] {payload.get('n_ok')}/{payload.get('n_tasks')} ok, "
                f"failed={payload.get('n_failed')}"
            )
        return
    if background:
        sub = ["phase32", "run", "--config", str(config)]
        if groups:
            sub += ["--groups", groups]
        if force:
            sub.append("--force")
        payload = _p32_launch_background(state, exp, sub, "phase32_run")
        if as_json:
            _print_json(payload)
        else:
            console.print(f"[bold]phase32 run (background)[/bold] pid={payload['pid']} log={payload['log_path']}")
        return
    try:
        payload = run_experiment(store, exp, groups=selected, force=force)
    except QuantlabError as exc:
        err_console.print(f"[red]phase32 run error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]Phase 3.2 run finished[/bold] groups={payload.get('groups')} elapsed={payload.get('elapsed_seconds')}s")


@phase32_app.command("resume")
def phase32_resume_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P32_DEFAULT_CONFIG, "--config", "-c"),
    groups: str | None = typer.Option(None, "--groups"),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Resume an interrupted Phase 3.2 run (reuses completed tasks/checkpoints)."""
    phase32_run_cmd(
        ctx, config=config, groups=groups, force=False, background=background,
        shards=1, shard=0, as_json=as_json,
    )


@phase32_app.command("status")
def phase32_status_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P32_DEFAULT_CONFIG, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show Phase 3.2 job progress, ETA and completed groups."""
    from quantlab.experiments.phase32 import experiment_status

    state, store, exp = _p32_load(ctx, config)
    payload = experiment_status(store, exp)
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]Phase 3.2[/bold] {payload['experiment_id']}  artifacts={payload['artifacts_dir']}")
    for j in payload["jobs"]:
        console.print(
            f"  job {j['job_name']}: {j['completed_now']}/{j['total']} done, failed={j['failed']}, "
            f"remaining={j['remaining']}, elapsed={j['elapsed_seconds']}s, eta={j['eta_seconds']}s, {j['status']}"
        )
    for g, v in payload["groups"].items():
        console.print(f"  group {g}: {'done' if v.get('exists') else 'pending'}")
    if payload["report_path"]:
        console.print(f"  report: {payload['report_path']}")


@phase32_app.command("summarize")
def phase32_summarize_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P32_DEFAULT_CONFIG, "--config", "-c"),
    group: str = typer.Option("exp10", "--group", help="Group to summarize (currently exp10)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Summarize sharded Phase 3.2 results (exp10 matched-random)."""
    from quantlab.experiments.phase32 import summarize_exp10

    state, store, exp = _p32_load(ctx, config)
    if group != "exp10":
        raise typer.BadParameter("only --group exp10 is supported")
    try:
        payload = summarize_exp10(store, exp)
    except QuantlabError as exc:
        err_console.print(f"[red]phase32 summarize error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]exp10 matched-random[/bold] records={payload.get('n_records')} variants={len(payload.get('variants') or {})}")


@phase32_app.command("report")
def phase32_report_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P32_DEFAULT_CONFIG, "--config", "-c"),
    output: Path | None = typer.Option(None, "--output", "-o", help="HTML output path."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the Phase 3.2 Chinese interactive HTML report and Markdown summary."""
    from quantlab.report.phase32_html import generate_phase32_report

    state, store, exp = _p32_load(ctx, config)
    try:
        res = generate_phase32_report(store, exp, output_path=output)
    except QuantlabError as exc:
        err_console.print(f"[red]phase32 report error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(res)
        return
    console.print(f"[bold]Phase 3.2 report[/bold] -> {res['report_path']}")
    console.print(f"  markdown summary: {res['summary_path']}")


phase32_shadow_app = typer.Typer(
    help="Local simulated shadow portfolio (generate immutable PIT predictions / validate).",
    no_args_is_help=True,
)
phase32_app.add_typer(phase32_shadow_app, name="shadow")


@phase32_shadow_app.command("generate")
def phase32_shadow_generate_cmd(
    ctx: typer.Context,
    start: str | None = typer.Option(None, "--start", help="Start signal date (YYYY-MM-DD)."),
    end: str | None = typer.Option(None, "--end", help="End signal date (YYYY-MM-DD)."),
    date: str | None = typer.Option(None, "--date", help="Single signal date (YYYY-MM-DD)."),
    latest: bool = typer.Option(False, "--latest", help="Use the latest trading day with warehouse bars."),
    top_n: int = typer.Option(30, "--top-n"),
    mode: str = typer.Option("historical_replay", "--mode", help="historical_replay | prospective_snapshot"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate write-once shadow predictions from PIT close data."""
    from quantlab.experiments.shadow import generate_predictions
    from quantlab.timeutil import parse_date

    state = _state(ctx)
    store = state.store()
    try:
        if latest:
            res = generate_predictions(store, latest=True, top_n=top_n, mode=mode)
        elif date:
            d = parse_date(date)
            res = generate_predictions(store, dates=[d], top_n=top_n, mode=mode)
        elif start and end:
            res = generate_predictions(
                store, start_date=parse_date(start), end_date=parse_date(end), top_n=top_n, mode=mode
            )
        else:
            raise typer.BadParameter("provide --latest, --date, or --start and --end")
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]shadow generate error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(res)
        return
    console.print(
        f"[bold]shadow generate[/bold] created={res.get('created')} identical={res.get('already_identical')} "
        f"skipped={res.get('n_skipped')} mode={res.get('mode')}"
    )


@phase32_shadow_app.command("validate")
def phase32_shadow_validate_cmd(
    ctx: typer.Context,
    start: str | None = typer.Option(None, "--start"),
    end: str | None = typer.Option(None, "--end"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate saved shadow predictions against actual subsequent bars."""
    from quantlab.experiments.shadow import validate_predictions
    from quantlab.timeutil import parse_date

    state = _state(ctx)
    store = state.store()
    res = validate_predictions(
        store,
        start_date=parse_date(start) if start else None,
        end_date=parse_date(end) if end else None,
    )
    if as_json:
        _print_json(res)
        return
    console.print(
        f"[bold]shadow validate[/bold] validated={res.get('n_validated')} pending={res.get('n_pending')} "
        f"status={res.get('status')}"
    )


@phase32_shadow_app.command("status")
def phase32_shadow_status_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show shadow prediction counts, date range and validation status."""
    from quantlab.experiments.shadow import shadow_status

    state = _state(ctx)
    store = state.store()
    res = shadow_status(store)
    if as_json:
        _print_json(res)
        return
    console.print(
        f"[bold]shadow status[/bold] predictions={res.get('n_predictions')} range={res.get('first_signal_date')}.."
        f"{res.get('last_signal_date')} validated={res.get('n_validated')}"
    )


# ==================================================================== Phase 3.3
phase33_app = typer.Typer(
    help="Phase 3.3 float-market-cap strategy validation (run/status/resume/report).",
    no_args_is_help=True,
)
app.add_typer(phase33_app, name="phase33")

_P33_DEFAULT_CONFIG = Path("configs/experiments/phase3_3.yaml")


def _p33_load(ctx: typer.Context, config: Path) -> tuple[Any, Any, Any]:
    from quantlab.experiments.phase33 import exp_out, load_phase33_config

    state = _state(ctx)
    store = state.store()
    try:
        exp = load_phase33_config(config)
    except (QuantlabError, ValueError) as exc:
        err_console.print(f"[red]phase33 config error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    exp_out(store, exp)
    return state, store, exp


def _p33_launch_background(state: Any, exp: dict[str, Any], subargs: list[str], log_name: str) -> dict[str, Any]:
    out = state.settings.artifacts_dir / "experiments" / "phase3_3"
    jobs_dir = state.settings.artifacts_dir / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    log_path = jobs_dir / f"{log_name}.log"
    cmd = [
        sys.executable, "-m", "quantlab",
        "--data-dir", str(state.settings.data_dir),
        "--artifacts-dir", str(state.settings.artifacts_dir),
        *subargs,
    ]
    env = dict(os.environ)
    env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
    env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
    with log_path.open("a", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    return {"status": "running", "pid": proc.pid, "log_path": str(log_path), "artifacts_dir": str(out)}


@phase33_app.command("run")
def phase33_run_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P33_DEFAULT_CONFIG, "--config", "-c", help="Phase 3.3 experiment YAML config."),
    groups: str | None = typer.Option(
        None, "--groups",
        help="Comma-separated subset: exp0,audit,exp1..exp14,report (default: all in order).",
    ),
    force: bool = typer.Option(False, "--force", help="Rerun completed tasks/groups."),
    background: bool = typer.Option(False, "--background", help="Run detached in a background process."),
    shards: int = typer.Option(1, "--shards", help="Number of shards (shardable groups exp2/3/7/8/9/10/11/12)."),
    shard: int = typer.Option(0, "--shard", help="Shard index 0..shards-1."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Run (or resume) Phase 3.3 experiment groups with checkpointed resume."""
    from quantlab.experiments.phase33 import GROUP_ORDER, run_experiment

    state, store, exp = _p33_load(ctx, config)
    selected = [g.strip() for g in groups.split(",") if g.strip()] if groups else list(GROUP_ORDER)
    unknown = [g for g in selected if g not in GROUP_ORDER]
    if unknown:
        raise typer.BadParameter(f"unknown Phase 3.3 experiment group(s): {unknown}")
    shard_arg = (int(shard), int(shards)) if (shards > 1 or shard != 0) else None
    if shard_arg is not None:
        if not (0 <= shard < shards):
            raise typer.BadParameter("shard must satisfy 0 <= shard < shards")
        if len(selected) != 1:
            raise typer.BadParameter("--shards/--shard require exactly one --groups value")
    if background:
        sub = ["phase33", "run", "--config", str(config)]
        if groups:
            sub += ["--groups", groups]
        if force:
            sub.append("--force")
        if shard_arg is not None:
            sub += ["--shards", str(shards), "--shard", str(shard)]
        payload = _p33_launch_background(state, exp, sub, f"phase33_{'_'.join(selected) or 'run'}_s{shard}of{shards}")
        if as_json:
            _print_json(payload)
        else:
            console.print(f"[bold]phase33 run (background)[/bold] pid={payload['pid']} log={payload['log_path']}")
        return
    try:
        payload = run_experiment(store, exp, groups=selected, force=force, shard=shard_arg)
    except QuantlabError as exc:
        err_console.print(f"[red]phase33 run error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(payload)
        return
    console.print(f"[bold]Phase 3.3 run finished[/bold] groups={payload.get('groups')} elapsed={payload.get('elapsed_seconds')}s")


@phase33_app.command("resume")
def phase33_resume_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P33_DEFAULT_CONFIG, "--config", "-c"),
    groups: str | None = typer.Option(None, "--groups"),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Resume an interrupted Phase 3.3 run (reuses completed tasks/checkpoints)."""
    phase33_run_cmd(ctx, config=config, groups=groups, force=False, background=background, shards=1, shard=0, as_json=as_json)


@phase33_app.command("status")
def phase33_status_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P33_DEFAULT_CONFIG, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show Phase 3.3 artifact and job status."""
    from quantlab.experiments.phase33 import experiment_status

    _state_, store, exp = _p33_load(ctx, config)
    res = experiment_status(store, exp)
    if as_json:
        _print_json(res)
        return
    console.print(f"[bold]Phase 3.3 status[/bold] out={res.get('artifacts_dir')} jobs={len(res.get('jobs') or [])}")


@phase33_app.command("report")
def phase33_report_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(_P33_DEFAULT_CONFIG, "--config", "-c"),
    output: Path | None = typer.Option(None, "--output", "-o", help="HTML output path."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the Phase 3.3 Chinese interactive HTML report and Markdown summary."""
    from quantlab.report.phase33_html import generate_phase33_report

    _state_, store, exp = _p33_load(ctx, config)
    try:
        res = generate_phase33_report(store, exp, output_path=output)
    except QuantlabError as exc:
        err_console.print(f"[red]phase33 report error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json(res)
        return
    console.print(f"[bold]Phase 3.3 report[/bold] -> {res['report_path']}")
    console.print(f"  markdown summary: {res['summary_path']}")




# ============================================================ Phase 3.5 CLI
audit_app = typer.Typer(help="Unified bias audit (universe/factor/strategy/all).", no_args_is_help=True)
alpha_app = typer.Typer(help="Multi-factor alpha models (list/train/predict/compare).", no_args_is_help=True)
risk_app = typer.Typer(help="Lightweight risk model (exposure/covariance/attribution/report).", no_args_is_help=True)
model_app = typer.Typer(help="Local model registry (list/show/compare).", no_args_is_help=True)
walkforward_app = typer.Typer(help="Walk-forward training/prediction.", no_args_is_help=True)
phase35_app = typer.Typer(help="Phase 3.5 multi-factor alpha/risk/optimization pipeline (run/status/resume/report).", no_args_is_help=True)
shadow_app = typer.Typer(help="Shadow forward validation local simulation (init/generate/validate/evaluate/status/compare/report).", no_args_is_help=True)
benchmark_app = typer.Typer(help="Benchmark system & audit (Phase 4 P0 correction).", no_args_is_help=True)
memory_app = typer.Typer(help="Research memory (FTS5 + Chinese substring search, relations, import).", no_args_is_help=True)
tools_app = typer.Typer(help="Agent tool discovery (list/describe) without reading source.", no_args_is_help=True)
app.add_typer(audit_app, name="audit")
app.add_typer(alpha_app, name="alpha")
app.add_typer(risk_app, name="risk")
app.add_typer(model_app, name="model")
app.add_typer(walkforward_app, name="walkforward")
app.add_typer(phase35_app, name="phase35")
app.add_typer(shadow_app, name="shadow")
app.add_typer(benchmark_app, name="benchmark")
app.add_typer(memory_app, name="memory")
app.add_typer(tools_app, name="tools")


def _p35_error(prefix: str, exc: Exception) -> None:
    payload = {"error": f"{type(exc).__name__}: {exc}", "code": "structured_error"}
    err_console.print(f"[red]{prefix}:[/red] {exc}")
    _print_json(payload)
    raise typer.Exit(code=1) from exc


@audit_app.command("universe")
def audit_universe_cmd(
    ctx: typer.Context,
    start: str | None = typer.Option(None, "--start"),
    end: str | None = typer.Option(None, "--end"),
    no_remediation: bool = typer.Option(False, "--no-remediation"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Audit universe-level biases."""
    from quantlab.validation.bias_audit import BiasAuditEngine

    try:
        store = _state(ctx).read_store()
        eng = BiasAuditEngine(
            store,
            start_date=parse_date(start) if start else None,
            end_date=parse_date(end) if end else None,
            use_remediation=not no_remediation,
        )
        res = eng.audit_universe()
    except Exception as exc:  # noqa: BLE001
        _p35_error("audit universe", exc)
        return
    _print_json(res) if as_json else console.print(f"universe audit: {res.get('overall_level')} eligible={res.get('eligible_for_formal_alpha')}")


@audit_app.command("factor")
def audit_factor_cmd(
    ctx: typer.Context,
    factor_id: str = typer.Argument(..., help="Registered factor id."),
    start: str | None = typer.Option(None, "--start"),
    end: str | None = typer.Option(None, "--end"),
    no_lookahead: bool = typer.Option(False, "--no-lookahead"),
    no_remediation: bool = typer.Option(False, "--no-remediation"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the unified bias audit for one factor."""
    from quantlab.validation.bias_audit import BiasAuditEngine

    try:
        store = _state(ctx).read_store()
        eng = BiasAuditEngine(
            store,
            start_date=parse_date(start) if start else None,
            end_date=parse_date(end) if end else None,
            use_remediation=not no_remediation,
            cache_factors=False,
        )
        res = eng.audit_factor(factor_id, run_lookahead=not no_lookahead, cache=False)
    except Exception as exc:  # noqa: BLE001
        _p35_error("audit factor", exc)
        return
    _print_json(res) if as_json else console.print(f"{res.get('factor')}: {res.get('overall_level')} eligible={res.get('eligible_for_formal_alpha')}")


@audit_app.command("strategy")
def audit_strategy_cmd(
    ctx: typer.Context,
    strategy: str = typer.Argument(..., help="Strategy name (or single_factor_top with --factor)."),
    factor: str | None = typer.Option(None, "--factor"),
    no_remediation: bool = typer.Option(False, "--no-remediation"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the unified bias audit for a strategy."""
    from quantlab.validation.bias_audit import BiasAuditEngine

    try:
        store = _state(ctx).read_store()
        eng = BiasAuditEngine(store, use_remediation=not no_remediation, cache_factors=False)
        res = eng.audit_strategy(strategy, factor=factor)
    except Exception as exc:  # noqa: BLE001
        _p35_error("audit strategy", exc)
        return
    _print_json(res) if as_json else console.print(f"{res.get('strategy')}: {res.get('overall_level')} eligible={res.get('eligible_for_formal_alpha')}")


@audit_app.command("all")
def audit_all_cmd(
    ctx: typer.Context,
    no_lookahead: bool = typer.Option(False, "--no-lookahead"),
    no_remediation: bool = typer.Option(False, "--no-remediation"),
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run universe + all registered factor + strategy bias audits and save JSON."""
    from quantlab.validation.bias_audit import BiasAuditEngine

    try:
        state = _state(ctx)
        store = state.read_store()
        eng = BiasAuditEngine(store, use_remediation=not no_remediation, cache_factors=False)
        out_dir = output or (state.settings.artifacts_dir / "research" / "phase3_5" / "audit")
        res = eng.audit_all(out_dir=out_dir, run_lookahead=not no_lookahead)
    except Exception as exc:  # noqa: BLE001
        _p35_error("audit all", exc)
        return
    _print_json(res.get("summary")) if as_json else console.print(f"audit all summary: {res.get('summary')}")


@alpha_app.command("list")
def alpha_list_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """List available alpha combiners and ML algorithms."""
    from quantlab.alpha.combination import COMBINER_REGISTRY
    from quantlab.alpha.ml import MLAlphaModel

    payload = {
        "combiners": sorted(COMBINER_REGISTRY),
        "ml_algorithms": sorted(MLAlphaModel.DEFAULT_PARAMS),
        "factor_selection": "roll_forward_training_only",
    }
    try:
        from quantlab.phase6.alpha_library import list_alphas

        payload["alphas"] = [{"alpha_id": a["alpha_id"], "version": a["version"], "name": a.get("name"), "status": a["status"], "family": a.get("family")} for a in list_alphas(_state(ctx).store())]
    except Exception:  # noqa: BLE001
        payload["alphas"] = []
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False))


@alpha_app.command("train")
def alpha_train_cmd(
    ctx: typer.Context,
    model: str = typer.Option(..., "--model", help="Combiner name or ML algorithm."),
    ml: bool = typer.Option(False, "--ml", help="Treat model as ML algorithm."),
    horizon: int = typer.Option(5, "--horizon"),
    max_factors: int = typer.Option(12, "--max-factors"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Train one alpha model on cached weekly panel (training-only selection)."""
    from quantlab.experiments.phase35_alpha_pipeline import (
        DEFAULT_SELECTION,
        WF_DIR,
        build_selection_cache,
        candidate_factors_from_screening,
        load_cached_alpha_dataset,
        make_splits,
        precompute_weekly_ic,
    )

    try:
        dataset = load_cached_alpha_dataset(horizon=horizon, include_risk_features=ml)
        cands = candidate_factors_from_screening()
        ic_pre = precompute_weekly_ic(dataset, cands)
        # require a lightweight trading calendar from the warehouse
        store = _state(ctx).store()
        cal_frame = store.read_dataset("trade_calendar")
        calendar = sorted(d for d in cal_frame["trade_date"].to_list() if isinstance(d, dt.date))
        panel_like = type("P", (), {"calendar": calendar})()
        splits = make_splits(panel_like, mode="rolling", horizon=horizon)
        sel_cache, _ = build_selection_cache(dataset, panel_like, cands, ic_pre, splits=splits, config=DEFAULT_SELECTION, max_factors=max_factors)
        from quantlab.validation.walk_forward import WalkForwardTrainer

        trainer = WalkForwardTrainer(
            mode="rolling", horizon=horizon, combiner_name=model,
            selection_config=DEFAULT_SELECTION, candidate_factors=cands, max_factors=max_factors,
            ml_algorithm=model if ml else None,
            ml_extra_features=([f for f in dataset.features if f.startswith(("risk_", "mkt_"))] if ml else None),
        )
        wf = trainer.run(dataset, calendar, dt.date(2016, 1, 1), dt.date(2025, 12, 31), precomputed_selection=lambda ds, tr, va, co: sel_cache.get(int(co), next(iter(sel_cache.values()))))
        out = {"model": model, "windows": len(wf["windows"]), "n_test_dates": len(wf["date_indices"])}
        if ml:
            out["ml_available"] = True
        WF_DIR.mkdir(parents=True, exist_ok=True)
        (WF_DIR / f"cli_train_{model}.json").write_text(json.dumps(wf["windows"], ensure_ascii=False, default=str, indent=2), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _p35_error("alpha train", exc)
        return
    _print_json(out) if as_json else console.print(f"alpha train {model}: windows={out['windows']} test_dates={out['n_test_dates']}")


@alpha_app.command("predict")
def alpha_predict_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date", help="Signal date (default latest warehouse bar)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate shadow candidate alpha predictions for the latest closed legal data."""
    from quantlab.experiments.phase35_shadow import generate_shadow

    try:
        store = _state(ctx).store()
        res = generate_shadow(store, as_of_date=parse_date(date) if date else None)
    except Exception as exc:  # noqa: BLE001
        _p35_error("alpha predict", exc)
        return
    _print_json(res) if as_json else console.print(f"predictions ok={res.get('n_predictions_ok')} class={res.get('provenance_class')}")


@alpha_app.command("compare")
def alpha_compare_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
    alphas: str = typer.Option("", "--alphas", help="Comma-separated Alpha Library ids to compare (legacy model compare when empty)."),
) -> None:
    """Compare Alpha Library records (or legacy Group C/D model results when --alphas empty)."""
    if alphas.strip():
        from quantlab.phase6.alpha_library import compare_alphas

        res = compare_alphas(_state(ctx).store(), [x.strip() for x in alphas.split(",") if x.strip()])
        _print_json(res) if as_json else console.print(json.dumps(res, ensure_ascii=False)[:2000])
        return
    rows = []
    mat = _state(ctx).settings.artifacts_dir / "experiments" / "phase3_5" / "matrix"
    for grp in ("group_c.json", "group_d.json"):
        p = mat / grp
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            for r in d.get("rows", []):
                rows.append({"run_id": r.get("run_id"), "metrics": r.get("metrics"), "error": r.get("error")})
    payload = {"models": rows, "n": len(rows)}
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False)[:2000])


@risk_app.command("exposure")
def risk_exposure_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show cached PIT risk exposure coverage and latest style means."""
    from quantlab.experiments.phase35_alpha_pipeline import RISK_CACHE

    try:
        meta_p = RISK_CACHE / "meta.json"
        if not meta_p.exists():
            raise QuantlabError("risk exposure cache missing; run phase35 group E/C/D first")
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        style = np.load(RISK_CACHE / "style.npy") if (RISK_CACHE / "style.npy").exists() else None
        latest_means = {}
        if style is not None:
            d = date or meta["dates"][-1]
            if d in meta["dates"]:
                idx = meta["dates"].index(d)
                for j, sn in enumerate(meta.get("style_names") or []):
                    arr = style[idx, :, j]
                    latest_means[sn] = float(np.nanmean(arr))
        payload = {
            "n_dates": len(meta.get("dates") or []),
            "n_symbols": len(meta.get("symbols") or []),
            "style_names": meta.get("style_names"),
            "industry_names": meta.get("industry_names"),
            "missing_rates": meta.get("missing_rates"),
            "industry_gap": meta.get("meta", {}).get("industry_gap_note"),
            "latest_style_means": latest_means,
            "date": date or (meta.get("dates") or [None])[-1],
        }
    except Exception as exc:  # noqa: BLE001
        _p35_error("risk exposure", exc)
        return
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False))


@risk_app.command("covariance")
def risk_covariance_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Fit the latest cached risk model forecast (factor covariance diagnostics)."""
    from quantlab.experiments.phase35_alpha_pipeline import RISK_CACHE

    try:
        fh_p = RISK_CACHE / "factor_history.npz"
        meta_p = RISK_CACHE / "meta.json"
        if not fh_p.exists() or not meta_p.exists():
            raise QuantlabError("risk cache missing; run phase35 group E first")
        import numpy as _np

        fh = _np.load(fh_p, allow_pickle=True)
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        from quantlab.risk.base import RiskModelSpec
        from quantlab.risk.exposures import ExposurePanel
        from quantlab.risk.factor_risk import FactorHistory, fit_risk_model_from_history

        dates = [dt.date.fromisoformat(x) for x in meta["dates"]]
        style = _np.load(RISK_CACHE / "style.npy")
        industry = _np.load(RISK_CACHE / "industry.npy")
        ep = ExposurePanel(
            dates=dates, symbols=list(meta["symbols"]), style_names=tuple(meta["style_names"]),
            style=style, industry_names=tuple(meta["industry_names"]), industry=industry,
            missing_rates=meta.get("missing_rates", {}), meta=meta.get("meta", {}),
        )
        hist = FactorHistory(
            dates=[dt.date.fromisoformat(str(x)) for x in fh["dates"].tolist()],
            factor_names=tuple(str(x) for x in fh["factor_names"].tolist()),
            factor_returns=fh["factor_returns"].astype(float),
            residuals=fh["residuals"].astype(_np.float32),
            row_counts=[int(x) for x in fh["row_counts"].tolist()],
        )
        fc = fit_risk_model_from_history(hist, ep, dates[-1], spec=RiskModelSpec(), factor_cov_method="ledoit_wolf")
        payload = {"date": str(dates[-1]), "n_assets": fc.n_assets, "n_factors": fc.n_factors, "factor_names": list(fc.factor_names), "diagnostics": fc.diagnostics}
    except Exception as exc:  # noqa: BLE001
        _p35_error("risk covariance", exc)
        return
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False)[:2000])


@risk_app.command("attribution")
def risk_attribution_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show Phase 3.5 attribution artifact summary."""
    p = _state(ctx).settings.artifacts_dir / "experiments" / "phase3_5" / "attribution" / "attribution.json"
    if not p.exists():
        _p35_error("risk attribution", QuantlabError("attribution artifact missing; run attribution group"))
        return
    d = json.loads(p.read_text(encoding="utf-8"))
    payload = {"models": list((d.get("models") or {}).keys()), "n_models": d.get("n_models")}
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False))


@risk_app.command("report")
def risk_report_cmd(
    ctx: typer.Context,
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Write a lightweight risk-model report JSON from the latest forecast."""
    from quantlab.experiments.phase35_alpha_pipeline import RISK_CACHE

    try:
        meta_p = RISK_CACHE / "meta.json"
        if not meta_p.exists():
            raise QuantlabError("risk cache missing")
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        out = output or (_state(ctx).settings.artifacts_dir / "research" / "phase3_5" / "risk_report.json")
        payload = {"schema": "phase3_5_risk_report_v1", "latest_date": (meta.get("dates") or [None])[-1], "n_dates": len(meta.get("dates") or []), "style_names": meta.get("style_names"), "industry_names": meta.get("industry_names"), "missing_rates": meta.get("missing_rates"), "industry_gap": meta.get("meta", {}).get("industry_gap_note")}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _p35_error("risk report", exc)
        return
    _print_json({"report_path": str(out)}) if as_json else console.print(f"risk report -> {out}")


def _load_registry(ctx: typer.Context):
    from quantlab.models.registry import ModelRegistry

    state = _state(ctx)
    return ModelRegistry(state.settings.artifacts_dir)


@model_app.command("list")
def model_list_cmd(
    ctx: typer.Context,
    status: str | None = typer.Option(None, "--status"),
    model_type: str | None = typer.Option(None, "--type"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List registered models."""
    try:
        reg = _load_registry(ctx)
        rows = reg.list_models(status=status, model_type=model_type)
    except Exception as exc:  # noqa: BLE001
        _p35_error("model list", exc)
        return
    payload = {"models": rows, "n": len(rows)}
    _print_json(payload) if as_json else console.print(f"models: {len(rows)}")


@model_app.command("show")
def model_show_cmd(
    ctx: typer.Context,
    model_id: str = typer.Argument(...),
    version: str | None = typer.Option(None, "--version"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show one model record and reproduction info."""
    try:
        reg = _load_registry(ctx)
        rec = reg.load_record(model_id, version)
        info = reg.reproduce_info(model_id, version)
    except Exception as exc:  # noqa: BLE001
        _p35_error("model show", exc)
        return
    payload = {"record": rec.to_dict(), "reproduce": info}
    _print_json(payload) if as_json else console.print(json.dumps(rec.to_dict(), ensure_ascii=False)[:2000])


@model_app.command("compare")
def model_compare_cmd(
    ctx: typer.Context,
    refs: str = typer.Argument(..., help="Comma-separated model_id or model_id@version references."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compare registered models' metrics."""
    try:
        reg = _load_registry(ctx)
        parsed = []
        for r in refs.split(","):
            r = r.strip()
            if not r:
                continue
            if "@" in r:
                mid, ver = r.split("@", 1)
                parsed.append((mid, ver))
            else:
                parsed.append((r, None))
        payload = reg.compare(parsed)
    except Exception as exc:  # noqa: BLE001
        _p35_error("model compare", exc)
        return
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False)[:2000])


@portfolio_app.command("optimize")
def portfolio_optimize_cmd(
    ctx: typer.Context,
    method: str = typer.Option(..., "--method", help="Optimizer method (equal_weight|alpha_rank_weight|inverse_volatility|minimum_variance|mean_variance|risk_parity|risk_constrained_alpha|transaction_cost_aware)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run (or resume) one Group E optimization method with fixed C3 alpha."""
    from quantlab.experiments.phase35_common import EXP_DIR
    from quantlab.experiments.phase35_common import clean as _clean
    from quantlab.optimization import OPTIMIZER_REGISTRY

    try:
        if method not in OPTIMIZER_REGISTRY:
            raise QuantlabError(f"unknown optimizer method {method!r}; available: {sorted(OPTIMIZER_REGISTRY)}")
        state = _state(ctx)
        scripts = Path(__file__).resolve().parents[2] / "scripts" / "phase35_run_matrix_e.py"
        env = dict(os.environ)
        env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
        env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
        proc = subprocess.run([sys.executable, str(scripts), "--methods", method], env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise QuantlabError(proc.stderr[-500:] or proc.stdout[-500:])
        rec_p = EXP_DIR / "matrix" / "runs" / f"E{ {'equal_weight':'1','alpha_rank_weight':'2','inverse_volatility':'3','minimum_variance':'4','mean_variance':'5','risk_parity':'6','risk_constrained_alpha':'7','transaction_cost_aware':'8'}[method] }_{method}.json"
        # map to actual E run id
        mapping = {
            "equal_weight": "E1_equal_weight", "alpha_rank_weight": "E2_alpha_rank_weight",
            "inverse_volatility": "E3_inverse_volatility", "minimum_variance": "E4_minimum_variance",
            "mean_variance": "E5_mean_variance", "risk_parity": "E6_risk_parity",
            "risk_constrained_alpha": "E7_risk_constrained_alpha",
            "transaction_cost_aware": "E8_transaction_cost_aware",
        }
        rec_p = EXP_DIR / "matrix" / "runs" / f"{mapping[method]}.json"
        payload = json.loads(rec_p.read_text(encoding="utf-8")) if rec_p.exists() else {"method": method, "note": "run finished"}
    except Exception as exc:  # noqa: BLE001
        _p35_error("portfolio optimize", exc)
        return
    _print_json(_clean(payload)) if as_json else console.print(f"optimize {method}: {payload.get('metrics')}")


@portfolio_app.command("analyze")
def portfolio_analyze_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Analyze Group E optimization results and constraint diagnostics."""
    p = _state(ctx).settings.artifacts_dir / "experiments" / "phase3_5" / "matrix" / "group_e.json"
    if not p.exists():
        _p35_error("portfolio analyze", QuantlabError("group_e.json missing; run phase35 group E"))
        return
    d = json.loads(p.read_text(encoding="utf-8"))
    rows = [{"run_id": r.get("run_id"), "metrics": r.get("metrics"), "status": (r.get("optimization") or {}).get("status_counts"), "error": r.get("error")} for r in d.get("rows", [])]
    payload = {"methods": rows, "n": len(rows)}
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False)[:2000])


@walkforward_app.command("run")
def walkforward_run_cmd(
    ctx: typer.Context,
    model: str = typer.Option("C3_family_equal_weight", "--model"),
    force: bool = typer.Option(False, "--force"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run one walk-forward model (C1..C7, D1..D5) on cached dataset & backtest."""
    try:
        state = _state(ctx)
        scripts = Path(__file__).resolve().parents[2] / "scripts" / "phase35_run_matrix_cd.py"
        env = dict(os.environ)
        env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
        env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
        args = [sys.executable, str(scripts), "--models", model]
        if force:
            args.append("--force")
        proc = subprocess.run(args, env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise QuantlabError(proc.stderr[-500:] or proc.stdout[-500:])
        rec_p = state.settings.artifacts_dir / "experiments" / "phase3_5" / "matrix" / "runs" / f"{model}.json"
        payload = json.loads(rec_p.read_text(encoding="utf-8")) if rec_p.exists() else {"model": model, "status": "completed"}
    except Exception as exc:  # noqa: BLE001
        _p35_error("walkforward run", exc)
        return
    _print_json(payload) if as_json else console.print(f"walkforward {model}: {payload.get('metrics')}")


@phase35_app.command("run")
def phase35_run_cmd(
    ctx: typer.Context,
    groups: str = typer.Option("revalidation,screening,ab,cd,e,robustness,attribution,shadow,report", "--groups", help="Comma list: revalidation,screening,ab,cd,e,robustness,attribution,shadow,report"),
    force: bool = typer.Option(False, "--force"),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run or resume Phase 3.5 pipeline groups (scripts are resumable via artifacts)."""
    try:
        state = _state(ctx)
        repo = Path(__file__).resolve().parents[2]
        mapping = {
            "revalidation": ["scripts/phase35_revalidate.py"],
            "screening": ["scripts/phase35_run_screening.py"],
            "ab": ["scripts/phase35_run_matrix_ab.py"],
            "cd": ["scripts/phase35_run_matrix_cd.py"],
            "e": ["scripts/phase35_run_matrix_e.py"],
            "robustness": ["scripts/phase35_run_robustness.py"],
            "attribution": ["scripts/phase35_run_attribution.py"],
            "shadow": ["scripts/phase35_shadow_cli.py", "generate"],
            "report": ["scripts/phase35_generate_report.py"],
        }
        selected = [g.strip().lower() for g in groups.split(",") if g.strip()]
        unknown = [g for g in selected if g not in mapping]
        if unknown:
            raise QuantlabError(f"unknown Phase 3.5 group(s): {unknown}")
        env = dict(os.environ)
        env["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
        env["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
        if background:
            log_dir = state.settings.artifacts_dir / "jobs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "phase35_run.log"
            cmd = [sys.executable, "-m", "quantlab", "--data-dir", str(state.settings.data_dir), "--artifacts-dir", str(state.settings.artifacts_dir), "phase35", "run", "--groups", groups, *(["--force"] if force else [])]
            with log_path.open("a", encoding="utf-8") as lf:
                proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            payload = {"status": "running", "pid": proc.pid, "log_path": str(log_path), "groups": selected}
            _print_json(payload) if as_json else console.print(f"phase35 run background pid={proc.pid} log={log_path}")
            return
        outputs = {}
        for g in selected:
            script_args = mapping[g]
            cmd = [sys.executable, str(repo / script_args[0]), *script_args[1:]]
            if force and g not in ("shadow", "report"):
                cmd.append("--force")
            proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
            outputs[g] = {"returncode": proc.returncode, "tail": (proc.stdout or proc.stderr)[-800:]}
            if proc.returncode != 0:
                raise QuantlabError(f"group {g} failed: {proc.stderr[-500:] or proc.stdout[-500:]}")
        payload = {"status": "ok", "groups": selected, "outputs": outputs}
    except Exception as exc:  # noqa: BLE001
        _p35_error("phase35 run", exc)
        return
    _print_json(payload) if as_json else console.print(f"phase35 run done groups={selected}")


@phase35_app.command("status")
def phase35_status_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show Phase 3.5 artifacts status."""
    try:
        art = _state(ctx).settings.artifacts_dir
        exp = art / "experiments" / "phase3_5"
        res = art / "research" / "phase3_5"
        payload = {
            "revalidation": (exp / "revalidation" / "revalidation.json").exists(),
            "factor_screening": (res / "factor_screening.json").exists(),
            "group_a": (exp / "matrix" / "group_a.json").exists(),
            "group_b": (exp / "matrix" / "group_b.json").exists(),
            "group_c": (exp / "matrix" / "group_c.json").exists(),
            "group_d": (exp / "matrix" / "group_d.json").exists(),
            "group_e": (exp / "matrix" / "group_e.json").exists(),
            "robustness": (exp / "robustness" / "robustness.json").exists(),
            "attribution": (exp / "attribution" / "attribution.json").exists(),
            "shadow": (res / "shadow" / "latest_generation.json").exists(),
            "report": (exp / "report.html").exists() or (exp / "phase3_5" / "report.html").exists(),
            "remediation_overlay": (res / "remediation" / "float_shares_remediated.parquet").exists(),
        }
    except Exception as exc:  # noqa: BLE001
        _p35_error("phase35 status", exc)
        return
    _print_json(payload) if as_json else console.print(json.dumps(payload, ensure_ascii=False, indent=2))


@phase35_app.command("resume")
def phase35_resume_cmd(
    ctx: typer.Context,
    groups: str = typer.Option("revalidation,screening,ab,cd,e,robustness,attribution,shadow,report", "--groups"),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Resume an interrupted Phase 3.5 pipeline (reuses saved artifacts/checkpoints)."""
    phase35_run_cmd(ctx, groups=groups, force=False, background=background, as_json=as_json)


@phase35_app.command("report")
def phase35_report_cmd(
    ctx: typer.Context,
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the Phase 3.5 Chinese interactive HTML report (30 sections) + Markdown summary."""
    try:
        from quantlab.report.phase35_html import generate_phase35_report

        store = _state(ctx).store()
        res = generate_phase35_report(store, output_path=output)
    except Exception as exc:  # noqa: BLE001
        _p35_error("phase35 report", exc)
        return
    _print_json(res) if as_json else console.print(f"report -> {res.get('report_path')}")


@shadow_app.command("init")
def shadow_init_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Initialize the local shadow ledger directories and manifest."""
    from quantlab.experiments.phase35_shadow import init_shadow

    try:
        res = init_shadow(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        _p35_error("shadow init", exc)
        return
    _print_json({"candidates": [c["id"] for c in res["candidates"]], "mode": res["mode"]}) if as_json else console.print("shadow initialized")


@shadow_app.command("generate")
def shadow_generate_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate write-once next-day target holdings for the latest closed data."""
    from quantlab.agent import envelope as env
    from quantlab.experiments.phase35_shadow import generate_shadow

    try:
        res = generate_shadow(_state(ctx).store(), as_of_date=parse_date(date) if date else None)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INTERNAL), str(exc)), as_json=as_json)
        return
    payload = env.ok(
        f"shadow generate: signal={res.get('signal_date')} target={res.get('target_date')} class={res.get('provenance_class')} n_ok={res.get('n_predictions_ok')}",
        status=str(res.get("provenance_class") or "ok"),
        metrics={"signal_date": res.get("signal_date"), "target_date": res.get("target_date"), "latest_warehouse_bar": res.get("latest_warehouse_bar"), "provenance_class": res.get("provenance_class"), "n_predictions_ok": res.get("n_predictions_ok"), "true_prospective": res.get("true_prospective")},
        artifacts={"latest_generation": str(_state(ctx).settings.artifacts_dir / "research" / "phase3_5" / "shadow" / "latest_generation.json")},
        warnings=[res.get("note")] if res.get("provenance_class") != "true_prospective" else [],
        result=res,
    )
    for k in ("schema", "signal_date", "target_date", "latest_warehouse_bar", "provenance_class", "n_predictions_ok", "true_prospective", "data_version"):
        if k in res:
            payload.setdefault(k, res[k])
    env.emit(payload, as_json=as_json)


@shadow_app.command("validate")
def shadow_validate_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Validate saved predictions against subsequently arrived bars."""
    from quantlab.agent import envelope as env
    from quantlab.experiments.phase35_shadow import validate_shadow

    try:
        res = validate_shadow(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INTERNAL), str(exc)), as_json=as_json)
        return
    payload = env.ok(
        f"shadow validate: {res.get('n_validated')} validated / {res.get('n_pending')} pending (true_prospective={res.get('n_true_prospective')})",
        metrics={k: res.get(k) for k in ("n_predictions", "n_validated", "n_pending", "n_true_prospective", "latest_warehouse_bar")},
        result=res,
    )
    env.emit(payload, as_json=as_json)


@shadow_app.command("status")
def shadow_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show shadow ledger status and provenance counts."""
    from quantlab.agent import envelope as env
    from quantlab.experiments.phase35_shadow import shadow_status

    try:
        res = shadow_status(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INTERNAL), str(exc)), as_json=as_json)
        return
    payload = env.ok(
        f"shadow status: predictions={res.get('n_predictions_total')} true_prospective={res.get('n_true_prospective')}",
        metrics={k: res.get(k) for k in ("n_predictions_total", "n_true_prospective", "latest_warehouse_bar")},
        result=res,
    )
    for k in ("schema", "shadow_dir", "initialized", "latest_warehouse_bar", "n_predictions_total", "n_candidates_with_predictions", "n_true_prospective", "candidates"):
        if k in res:
            payload.setdefault(k, res[k])
    env.emit(payload, as_json=as_json)


@shadow_app.command("compare")
def shadow_compare_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compare latest shadow candidate predictions (overlap/turnover)."""
    from quantlab.experiments.phase35_shadow import shadow_compare

    try:
        res = shadow_compare(_state(ctx).store(), signal_date=date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("shadow compare", exc)
        return
    _print_json(res) if as_json else console.print(f"shadow compare signal={res.get('signal_date')} candidates={res.get('n_predictions')}")


@shadow_app.command("report")
def shadow_report_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Write shadow status/compare/validation report."""
    from quantlab.agent import envelope as env
    from quantlab.experiments.phase35_shadow import shadow_report

    try:
        res = shadow_report(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INTERNAL), str(exc)), as_json=as_json)
        return
    payload = env.ok(
        f"shadow report -> {res.get('report_md')}",
        artifacts={k: v for k, v in res.items() if isinstance(v, str) and ("report" in k or "json" in k)},
        result=res,
    )
    env.emit(payload, as_json=as_json)



# ------------------------------------------------------- Phase 4 research (agent) commands
_P4_TEMPLATE = """research_id: {rid}
title: "TODO: study title"
research_question: "TODO: falsifiable research question"
hypothesis: "TODO: testable hypothesis"
null_hypothesis: "TODO: null hypothesis"
economic_rationale: "TODO: economic rationale"
universe:
  definition: "SH+SZ research universe (stock_list + delistings), min_listing_days=250, exclude known ST, exclude suspended/zero volume, delist last close"
  markets: [SH, SZ]
data_version: "{dv}"
data_cutoff: "{cutoff}"
required_datasets: [stock_bars, adj_factors, stock_dividends, stock_list, delistings, trade_calendar, st_status, limit_status]
factor_definitions: []
feature_transformations: []
neutralization: []
selection_rules: {{}}
portfolio_construction: {{}}
rebalance_frequency: weekly
execution_model: "next-open execution, board lots, T+1, long-only, no leverage"
transaction_costs: "commission min 5 CNY, historical stamp duty/transfer fee, 5bp slippage"
benchmark: "theoretical EW gross + CSI500 price index + tradable EW audited"
risk_constraints: "max_weight 10%, cash_buffer 1%"
train_period: "none"
validation_period: "none"
test_period: "exploratory historical window"
walk_forward: false
robustness_tests: []
statistical_tests: []
acceptance_criteria: []
rejection_criteria: []
compute_budget: "single workstation"
max_experiments: 20
random_seed: 0
research_stage: EXPLORATORY
known_limitations: ["TODO: limitations"]
"""


@research_app.command("init")
def research_init_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(..., "--config", "-c", help="Study spec YAML/JSON path (created as a draft template if missing)."),
    research_id: str | None = typer.Option(None, "--research-id", help="Study id (default: file stem)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Create a draft research spec template if missing and validate/register it as DRAFT."""
    from quantlab.agent import envelope as env
    from quantlab.agent import spec as spec_mod

    state = _state(ctx)
    store = state.store()
    rid = research_id or config.stem
    if not config.exists():
        config.parent.mkdir(parents=True, exist_ok=True)
        dv = spec_mod.current_data_version(store) or ""
        config.write_text(_P4_TEMPLATE.format(rid=rid, dv=dv, cutoff=dt.date.today().isoformat()), encoding="utf-8")
    try:
        spec = spec_mod.load_spec(config)
        if research_id:
            spec["research_id"] = research_id
        norm = spec_mod.validate_spec(spec)
        ph = spec_mod.plan_hash(norm)
        # Scaffold only: do NOT register an immutable plan yet so the user can edit the YAML
        # and then run `research register` without E_SPEC_IMMUTABLE.
        payload = env.ok(
            f"study draft {norm['research_id']} scaffold ready (plan_hash={ph}); edit the YAML then run research register",
            status="DRAFT",
            metrics={"plan_hash": ph},
            artifacts={"config": str(config)},
            next_actions=[f"uv run quantlab research validate --config {config} --json", f"uv run quantlab research register --config {config} --json"],
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None)), as_json=as_json)


@research_app.command("validate")
def research_validate_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(..., "--config", "-c", help="Research spec YAML/JSON path."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Strictly validate a Phase 4 research specification."""
    from quantlab.agent import envelope as env
    from quantlab.agent import spec as spec_mod

    state = _state(ctx)
    store = state.read_store()
    if _is_v2_spec_file(config):
        from quantlab.engine.compiler import compile_spec_v2
        from quantlab.engine.spec_v2 import load_spec_v2
        from quantlab.engine.spec_v2 import spec_hash as v2_spec_hash

        try:
            spec = load_spec_v2(config)
            spec.pop("_config_path", None)
            plan = compile_spec_v2(spec, store=store)
            payload = env.ok(
                f"spec valid: {spec['metadata']['id']} plan_hash={plan['plan_hash']} spec_hash={plan['spec_hash']}",
                status="valid",
                metrics={"plan_hash": plan["plan_hash"], "spec_hash": plan["spec_hash"], "apiVersion": "quantlab/v2", "n_nodes": len(plan["nodes"]), "experiment_plan": plan["experiment_plan"]["stats"], "required_datasets": plan["data_dependencies"]["required_datasets"]},
                warnings=plan["stages"]["semantic_validation"].get("warnings") or [],
                artifacts={"config": str(config)},
                valid=True,
                research_id=spec["metadata"]["id"],
                spec_hash=v2_spec_hash(spec),
                stages=plan["stages"],
                experiment_plan=plan["experiment_plan"],
                parameter_bindings=plan["parameter_bindings"],
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None), valid=False), as_json=as_json)
        return
    try:
        raw = spec_mod.load_spec(config)
        missing = [f for f in spec_mod.REQUIRED_FIELDS if f not in raw or raw.get(f) is None or (isinstance(raw.get(f), str) and not raw[f].strip())]
        spec = spec_mod.validate_spec(raw)
        warnings = spec_mod.validate_against_store(spec, store)
        # add captured spec back to store for consistency? validation does not write warehouse
        payload = env.ok(
            f"spec valid: {spec['research_id']} plan_hash={spec_mod.plan_hash(spec)}",
            status="valid",
            metrics={"plan_hash": spec_mod.plan_hash(spec), "n_required_fields": len(spec_mod.REQUIRED_FIELDS)},
            warnings=warnings,
            artifacts={"config": str(config)},
            valid=True,
            research_id=spec["research_id"],
            missing_fields=missing,
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None), valid=False), as_json=as_json)


@research_app.command("register")
def research_register_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(..., "--config", "-c", help="Research spec YAML/JSON path."),
    status: str = typer.Option("REGISTERED", "--status", help="DRAFT | REGISTERED."),
    parent_version: int | None = typer.Option(None, "--parent-version", help="Required for a new version of an existing study."),
    reason: str | None = typer.Option(None, "--reason", help="Change reason for new version."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Register an immutable research plan version."""
    from quantlab.agent import envelope as env
    from quantlab.agent import spec as spec_mod

    state = _state(ctx)
    store = state.store()
    if _is_v2_spec_file(config):
        from quantlab.engine import registry as ereg

        try:
            spec = _load_v2_or_fail(store, config)
            res = ereg.register_spec(store, spec, status=status, parent_version=parent_version, change_reason=reason, spec_path=str(config))
            payload = env.ok(
                f"research {res['research_id']} v{res['version']} {res['status']} plan_hash={res['plan_hash']} spec_hash={res['spec_hash']}",
                status=res["status"],
                metrics={"version": res["version"], "plan_hash": res["plan_hash"], "spec_hash": res["spec_hash"], "created": res.get("created")},
                artifacts={"config": str(config)},
                next_actions=[f"uv run quantlab research compile --config {config} --json", f"uv run quantlab research run --study-id {res['research_id']} --json"],
                registration=res,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None)), as_json=as_json)
        return
    try:
        spec = spec_mod.load_spec(config)
        res = spec_mod.register_spec(store, spec, status=status, parent_version=parent_version, change_reason=reason)
        payload = env.ok(
            f"study {res['research_id']} v{res['version']} {res['status']} plan_hash={res['plan_hash']}",
            status=res["status"],
            metrics={"version": res["version"], "plan_hash": res["plan_hash"], "created": res.get("created")},
            artifacts={"config": str(config)},
            next_actions=[f"uv run quantlab research plan --id {res['research_id']} --json", f"uv run quantlab research run --study-id {res['research_id']} --json"],
            registration=res,
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None)), as_json=as_json)


@research_app.command("plan")
def research_plan_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Registered study id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show the standard workflow DAG plan (steps/deps/cache keys) for a study (dry-run)."""
    from quantlab.agent import envelope as env
    from quantlab.agent import runner as study_runner

    state = _state(ctx)
    store = state.read_store()
    if _v2_registered(store, research_id):
        from quantlab.engine import registry as ereg

        try:
            plan = ereg.compile_registered(store, research_id)
            payload = env.ok(
                f"plan for {research_id}: {len(plan['nodes'])} nodes, {len(plan['experiment_plan']['experiments'])} experiment(s)",
                status="planned",
                metrics={"n_nodes": len(plan["nodes"]), "plan_hash": plan["plan_hash"], "spec_hash": plan["spec_hash"], "experiment_plan": plan["experiment_plan"]["stats"]},
                artifacts={"plan": plan},
                plan=plan,
                plan_hash=plan["plan_hash"],
                stages=plan["stages"],
                parameter_bindings=plan["parameter_bindings"],
                experiment_plan=plan["experiment_plan"],
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)
        return
    try:
        plan = study_runner.plan_study(store, research_id)
        payload = env.ok(
            f"plan for {research_id}: {len(plan['steps'])} steps",
            status="planned",
            metrics={"n_steps": len(plan["steps"]), "plan_hash": plan["plan_hash"]},
            artifacts={"plan": plan},
            order=plan["order"],
            steps=plan["steps"],
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)


@research_app.command("status")
def research_status_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Study id."),
    run_id: str | None = typer.Option(None, "--run-id", help="Specific run id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show study run/step status, quality gate, review and report paths."""
    from quantlab.agent import envelope as env
    from quantlab.agent import runner as study_runner

    state = _state(ctx)
    store = state.read_store()
    if _v2_registered(store, research_id):
        from quantlab.engine import registry as ereg

        try:
            st = ereg.research_status(store, research_id)
            lr = st.get("latest_run") or {}
            payload = env.ok(
                f"research {research_id} status={st.get('status')} run={lr.get('run_id')} run_status={lr.get('status')}",
                status=str(st.get("status")),
                metrics={"elapsed_seconds": lr.get("elapsed_seconds"), "peak_memory_mb": lr.get("peak_memory_mb"), "n_experiments": lr.get("n_experiments"), "nodes_cached": lr.get("nodes_cached"), "nodes_computed": lr.get("nodes_computed")},
                artifacts=st.get("report") or {},
                study=st,
            )
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)
        return
    try:
        st = study_runner.study_status(store, research_id, run_id=run_id)
        lr = st.get("latest_run") or {}
        payload = env.ok(
            f"study {research_id} status={st.get('status')} run={lr.get('run_id')} run_status={lr.get('status')}",
            status=str(st.get("status")),
            metrics={"elapsed_seconds": lr.get("elapsed_seconds"), "peak_memory_mb": lr.get("peak_memory_mb"), "n_experiments": lr.get("n_experiments"), "steps": len(lr.get("steps") or [])},
            artifacts=st.get("report") or {},
            study=st,
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)


@research_app.command("resume")
def research_resume_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Study id to resume."),
    background: bool = typer.Option(False, "--background"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Resume a study workflow reusing valid step checkpoints."""
    from quantlab.agent import runner as study_runner

    ctx_obj = ctx
    # delegate to run command logic by calling directly
    state = _state(ctx_obj)
    store = state.store()
    if background:
        research_run_cmd(ctx, config=None, study_id=research_id, background=True, force=False, resume=True, dry_run=False, max_workers=1, as_json=as_json)
        return
    from quantlab.agent import envelope as env
    if _v2_registered(store, research_id):
        from quantlab.engine import registry as ereg

        try:
            res = ereg.run_registered(store, research_id, force=False)
            payload = env.ok(
                f"research {research_id} resumed: status={res.get('status')}",
                status=str(res.get("status", "ok")),
                metrics={"elapsed_seconds": res.get("elapsed_seconds"), "peak_memory_mb": res.get("peak_memory_mb"), "nodes_cached": res.get("nodes_cached"), "nodes_computed": res.get("nodes_computed")},
                artifacts={"run_summary": res.get("run_summary_path"), "report_html": (res.get("report_files") or {}).get("html")},
                next_actions=[f"uv run quantlab research status --id {research_id} --json"],
                run=res,
            )
            if res.get("status") != "COMPLETED":
                payload["success"] = False
                payload["errors"] = [{"code": res.get("error_code", env.ErrorCode.WORKFLOW_FAILED), "message": str(res.get("error") or res.get("status")), "detail": None}]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.WORKFLOW_FAILED), str(exc)), as_json=as_json)
        return

    try:
        res = study_runner.run_study(store, research_id, resume=True, force=False)
        payload = env.ok(
            f"study {research_id} resumed: status={res.get('status')}",
            status=str(res.get("status", "ok")),
            metrics={"elapsed_seconds": res.get("elapsed_seconds"), "peak_memory_mb": res.get("peak_memory_mb")},
            artifacts={"run_dir": res.get("run_dir")},
            next_actions=[f"uv run quantlab research status --id {research_id} --json"],
            run=res,
        )
        if res.get("status") != "COMPLETED":
            payload["success"] = False
            payload["errors"] = [{"code": env.ErrorCode.WORKFLOW_FAILED, "message": str(res.get("error") or res.get("status")), "detail": None}]
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.WORKFLOW_FAILED), str(exc)), as_json=as_json)


@research_app.command("review")
def research_review_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Study id."),
    verdict: str | None = typer.Option(None, "--verdict", help="SUPPORTED | REJECTED | INCONCLUSIVE (omit to show current review state)."),
    reviewer: str | None = typer.Option(None, "--reviewer", help="Reviewer identity/agent/context."),
    role: str = typer.Option("Independent Reviewer", "--role", help="Reviewer role."),
    independent_context: bool = typer.Option(False, "--independent-context", help="Reviewer ran in an independent context."),
    checklist_file: Path | None = typer.Option(None, "--checklist-file", help="JSON checklist/evidence file."),
    conclusion: str | None = typer.Option(None, "--conclusion", help="Reviewer conclusion text."),
    findings_file: Path | None = typer.Option(None, "--findings-file", help="JSON list of findings."),
    evidence_file: Path | None = typer.Option(None, "--evidence-file", help="JSON with disconfirming_evidence/anomalies_reviewed/artifact_refs."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Inspect or record an independent research review (never fabricated)."""
    from quantlab.agent import envelope as env
    from quantlab.agent import review as review_mod
    from quantlab.agent import spec as spec_mod

    state = _state(ctx)
    store = state.read_store()
    try:
        study = spec_mod.load_study(store, research_id)
        if verdict is None and reviewer is None:
            st = review_mod.review_state(store, research_id, int(study["version"]))
            payload = env.ok(f"review status for {research_id}: {st.get('status')} verdict={st.get('verdict')}", status=str(st.get("status")), metrics={"verdict": st.get("verdict")}, review=st)
            env.emit(payload, as_json=as_json)
            return
        if verdict is None:
            env.emit(env.fail(env.ErrorCode.INVALID_SPEC, "verdict is required to record a review"), as_json=as_json)
            return
        checklist = None
        findings = None
        if checklist_file is not None and Path(checklist_file).exists():
            checklist = json.loads(Path(checklist_file).read_text(encoding="utf-8"))
        if findings_file is not None and Path(findings_file).exists():
            findings = json.loads(Path(findings_file).read_text(encoding="utf-8"))
        evidence = {}
        if evidence_file is not None and Path(evidence_file).exists():
            evidence = json.loads(Path(evidence_file).read_text(encoding="utf-8"))
        rec = review_mod.record_review(
            store, research_id=research_id, version=int(study["version"]),
            reviewer=reviewer or "unknown", reviewer_role=role,
            independent_context=independent_context, verdict=verdict,
            checklist=checklist, findings=findings,
            disconfirming_evidence=evidence.get("disconfirming_evidence"),
            anomalies_reviewed=evidence.get("anomalies_reviewed"),
            artifact_refs=evidence.get("artifact_refs"),
            conclusion=conclusion,
        )
        if rec.get("status") == "reviewed":
            spec_mod.set_study_status(store, research_id, "REVIEWED", int(study["version"]))
        payload = env.ok(
            f"review recorded for {research_id}: {verdict} (independent_context={independent_context})",
            status="reviewed",
            metrics={"verdict": verdict, "independent_context": independent_context},
            review=rec,
            next_actions=[f"uv run quantlab research report --study-id {research_id} --json"],
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@research_app.command("reproduce")
def research_reproduce_cmd(
    ctx: typer.Context,
    research_id: str = typer.Option(..., "--id", help="Study id to reproduce."),
    mode: str = typer.Option("cache_verification", "--mode", help="V2 modes: cache_verification | report | full."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Reproduce a study from recorded artifacts (classification: IDENTICAL/NUMERICALLY_EQUIVALENT/DIFFERENT/MISSING_ARTIFACT/INVALID/FAILED)."""
    from quantlab.agent import envelope as env
    from quantlab.agent import runner as study_runner

    state = _state(ctx)
    store = state.read_store()
    if _v2_registered(store, research_id):
        from quantlab.engine import registry as ereg

        try:
            res = ereg.reproduce_research(store, research_id, mode=mode)
            cls = res.get("classification")
            payload = env.ok(
                f"reproduce {research_id}: {cls}",
                status=str(cls),
                metrics={"classification": cls, "identical": res.get("identical"), "elapsed_seconds": res.get("elapsed_seconds")},
                reproduce=res,
            )
            if cls not in ("IDENTICAL", "NUMERICALLY_EQUIVALENT"):
                payload["success"] = False
                payload["errors"] = [{"code": env.ErrorCode.WORKFLOW_FAILED, "message": f"{cls}: {res.get('reason') or '; '.join(res.get('diffs') or [])}", "detail": res}]
            env.emit(payload, as_json=as_json)
        except Exception as exc:  # noqa: BLE001
            env.emit(env.fail(getattr(exc, "code", env.ErrorCode.WORKFLOW_FAILED), str(exc)), as_json=as_json)
        return
    try:
        res = study_runner.reproduce_study(store, research_id)
        cls = res.get("classification") or ("IDENTICAL" if res.get("identical") else "DIFFERENT")
        payload = env.ok(
            f"reproduce {research_id}: {cls}",
            status="reproduced" if cls in ("IDENTICAL", "NUMERICALLY_EQUIVALENT") else "diff",
            metrics={"classification": cls, "identical": res.get("identical"), "n_cached_steps": len(res.get("steps_cached") or []), "elapsed_seconds": res.get("elapsed_seconds")},
            reproduce=res,
        )
        if cls not in ("IDENTICAL", "NUMERICALLY_EQUIVALENT"):
            payload["success"] = False
            payload["errors"] = [{"code": env.ErrorCode.WORKFLOW_FAILED, "message": "; ".join(res.get("diffs") or [res.get("reason") or cls]), "detail": None}]
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.WORKFLOW_FAILED), str(exc)), as_json=as_json)


# ------------------------------------------------------------- data inspect
@data_app.command("inspect")
def data_inspect_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Summarize warehouse datasets/coverage/version (no raw OHLCV dump)."""
    from quantlab.agent import envelope as env
    from quantlab.schemas import SPECS

    state = _state(ctx)
    store = state.read_store()
    dv = store.compute_data_version(record=False)
    datasets = {}
    for name in sorted(SPECS):
        try:
            files = store.dataset_files(name)
        except Exception:  # noqa: BLE001
            files = []
        datasets[name] = {"present": bool(files), "n_files": len(files)}
    bars_summary = {}
    try:
        files = store.dataset_files("stock_bars")
        if files:
            lf = pl.scan_parquet([str(f) for f in files])
            bars_summary = {
                "rows": int(lf.select(pl.len()).collect().item()),
                "symbols": int(lf.select(pl.col("symbol").n_unique()).collect().item()),
                "start_date": str(lf.select(pl.col("date").min()).collect().item()),
                "end_date": str(lf.select(pl.col("date").max()).collect().item()),
            }
    except Exception as exc:  # noqa: BLE001
        bars_summary = {"error": f"{type(exc).__name__}: {exc}"}
    gaps = []
    try:
        gaps = [g for g in store.db.list_gaps()]
    except Exception:  # noqa: BLE001
        gaps = []
    payload = env.ok(
        f"data version {dv}; stock_bars {bars_summary.get('rows')} rows / {bars_summary.get('symbols')} symbols",
        status="ok",
        metrics={"data_version": dv, "stock_bars_rows": bars_summary.get("rows"), "stock_bars_symbols": bars_summary.get("symbols"), "n_gaps": len(gaps)},
        warnings=[f"{len(gaps)} recorded data gaps; see docs/DATA_COVERAGE.md and docs/BENCHMARK_AUDIT.md"],
        artifacts={"data_dir": str(state.settings.data_dir)},
        data_version=dv,
        datasets=datasets,
        stock_bars=bars_summary,
        n_gaps=len(gaps),
        known_gaps=[
            "free-float shares missing/estimated for 2016+ delisted names",
            "historical limit prices / opening-auction volume / delisting announcement dates / calibrated impact",
            "ST legacy covers SZSE only",
        ],
    )
    env.emit(payload, as_json=as_json)


# ---------------------------------------------------------- factor describe
@factor_app.command("describe")
def factor_describe_cmd(
    ctx: typer.Context,
    factor: str = typer.Option(..., "--factor", help="Factor name / alias."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Describe one factor: formula, window, implementation, coverage and limitations."""
    from quantlab.agent import envelope as env

    state = _state(ctx)
    registry = get_default_registry()
    try:
        key = registry.resolve_id(factor)
        defn = registry.get(key, allow_disabled=True)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.SPEC_NOT_FOUND, str(exc)), as_json=as_json)
        return
    payload_def = defn.to_dict()
    coverage = None
    try:
        cache = Path(state.settings.artifacts_dir) / "research" / "phase3_5" / "factor_cache"
        p = cache / f"{key}.npy"
        if p.exists():
            import numpy as _np

            arr = _np.load(p)
            elig_p = Path(state.settings.artifacts_dir) / "research" / "phase3_5" / "risk_cache" / "dataset_eligible.npy"
            elig = _np.load(elig_p).astype(bool) if elig_p.exists() else _np.isfinite(arr)
            coverage = {"cached_shape": list(arr.shape), "finite_rows": int(_np.isfinite(arr).any(axis=1).sum()), "finite_share": float(_np.isfinite(arr).sum() / max(arr.size, 1)), "mean_finite_eligible_names": float(_np.mean((_np.isfinite(arr) & elig).sum(axis=1))), "cache": str(p)}
    except Exception:  # noqa: BLE001
        coverage = None
    limitations = []
    if key in ("float_market_cap", "log_float_market_cap", "float_ratio"):
        limitations.append("free-float shares for 2016+ delisted SH/SZ are estimated overlay (rem_phase35_v1), never official; historical limit/auction data unavailable")
    if key == "free_float_market_cap":
        limitations.append("factor data_availability=unavailable (no historical free-float shares source)")
    if key in ("amount_mean_5", "amount_mean_10", "amount_mean_20", "amount_mean_60"):
        limitations.append("low-amount factor correlated with size/liquidity; capacity constrained for large capital (see research 001)")
    if "momentum" in key or "reversal" in key:
        limitations.append("short-horizon momentum/reversal has extreme-tail failure risk; see docs/REVERSAL_20_RESEARCH.md")
    payload = env.ok(
        f"factor {key}: direction={payload_def.get('direction')} window={payload_def.get('parameters')}",
        status="ok",
        metrics={"coverage": coverage},
        warnings=limitations,
        factor_id=key,
        description=payload_def.get("description"),
        formula=payload_def.get("formula"),
        direction=payload_def.get("direction"),
        category=payload_def.get("category"),
        window=(payload_def.get("parameters") or {}).get("window", payload_def.get("lookback")),
        implementation={"kind": payload_def.get("implementation_kind"), "hash": payload_def.get("implementation_hash"), "version": payload_def.get("version")},
        required_fields=payload_def.get("required_fields"),
        metadata=payload_def,
        coverage=coverage,
        limitations=limitations,
    )
    env.emit(payload, as_json=as_json)


# ----------------------------------------------------------- benchmark audit
@benchmark_app.command("audit")
def benchmark_audit_cmd(
    ctx: typer.Context,
    run_id: str | None = typer.Option(None, "--run-id", help="Audit one backtest artifact (or compact phase3.5 nav)."),
    scope: str = typer.Option("phase35", "--scope", help="phase35 correction or benchmarks."),
    role: str = typer.Option("strategy", "--role", help="Role label for single-run audit."),
    expected_fully_invested: bool = typer.Option(True, "--expected-fully-invested/--not-fully-invested"),
    force: bool = typer.Option(False, "--force", help="Recompute correction artifacts even if present."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run benchmark system/audit (theoretical EW independent cross-validation, audit checks)."""
    from quantlab.agent import benchmark as bm
    from quantlab.agent import envelope as env
    from quantlab.agent import phase35_corrections as corr

    state = _state(ctx)
    store = state.read_store()
    try:
        if run_id:
            res = bm.audit_backtest_artifact(store, run_id, role=role, expected_fully_invested=expected_fully_invested)
            payload = env.ok(
                f"benchmark audit {run_id}: {res.get('overall_status')}",
                status=str(res.get("overall_status")),
                metrics={"failed_checks": res.get("failed_checks"), "warning_checks": res.get("warning_checks")},
                warnings=[f"failed checks: {res.get('failed_checks')}"] if res.get("failed_checks") else [],
                audit=res,
            )
            if res.get("overall_status") == "FAIL":
                payload["success"] = False
                payload["errors"] = [{"code": env.ErrorCode.BENCHMARK_INVALID, "message": f"benchmark audit failed: {res.get('failed_checks')}", "detail": res.get("failed_checks")}]
            env.emit(payload, as_json=as_json)
            return
        out = Path(state.settings.artifacts_dir) / "experiments" / "phase3_5_benchmark_v2"
        summary_path = out / "benchmark_correction_v2.json"
        if summary_path.exists() and not force:
            res = json.loads(summary_path.read_text(encoding="utf-8"))
            status_note = "loaded_existing_correction_artifacts"
        else:
            res = corr.run_correction(store, force=force)
            status_note = "computed"
        bs = res.get("benchmark_system") or {}
        payload = env.ok(
            f"benchmark system ready ({status_note}); {len(bs)} benchmarks; theoretical EW cross-validation={((res.get('theoretical_ew_cross_validation') or {}).get('status'))}",
            status="ok" if (res.get("theoretical_ew_cross_validation") or {}).get("status") != "FAIL" else "warning",
            metrics={
                "n_benchmarks": len(bs),
                "theoretical_ew_cumulative": ((bs.get("1_theoretical_equal_weight") or {}).get("metrics") or {}).get("cumulative_return"),
                "cross_validation_status": (res.get("theoretical_ew_cross_validation") or {}).get("status"),
                "legacy_A3_audit": (res.get("legacy_A3_definition_audit") or {}).get("audit", {}).get("overall_status"),
                "legacy_A4_audit": (res.get("legacy_A4_definition_audit") or {}).get("audit", {}).get("overall_status"),
            },
            warnings=[
                "Legacy A3/A4 equal_weight_all at 1M CNY are cash-constrained (audit FAIL); use theoretical EW for market benchmark."
            ] if (res.get("legacy_A3_definition_audit") or {}).get("audit", {}).get("overall_status") == "FAIL" else [],
            artifacts={"correction_json": str(summary_path), "out_dir": str(out)},
            correction=res,
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.BENCHMARK_INVALID), str(exc)), as_json=as_json)


# -------------------------------------------------------------- memory tools
@memory_app.command("search")
def memory_search_cmd(
    ctx: typer.Context,
    query: str = typer.Option(..., "--query", "-q"),
    kind: str | None = typer.Option(None, "--kind"),
    limit: int = typer.Option(10, "--limit"),
    include_relations: bool = typer.Option(False, "--relations"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Search research memory (FTS5 + Chinese substring); duplicate risk surfaced."""
    from quantlab.agent import envelope as env
    from quantlab.agent import memory as mem

    state = _state(ctx)
    res = mem.search_memory(state.read_store(), query, limit=limit, kind=kind, include_relations=include_relations)
    dup = mem.detect_duplicates(state.read_store(), question=query) if query else {"duplicate_risk": "unknown", "matches": []}
    payload = env.ok(
        f"{res['n_results']} memory result(s) for {query!r}; duplicate_risk={dup.get('duplicate_risk')}",
        status="ok",
        metrics={"n_results": res["n_results"], "duplicate_risk": dup.get("duplicate_risk")},
        warnings=[f"prior failure/bias context: {dup['matches'][0]['title']}"] if dup.get("matches") and dup["matches"][0].get("prior_failure_or_bias") else [],
        results=res["results"],
        duplicate_check=dup,
    )
    env.emit(payload, as_json=as_json)


@memory_app.command("show")
def memory_show_cmd(
    ctx: typer.Context,
    item_id: int = typer.Option(..., "--id", help="Memory item id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    from quantlab.agent import envelope as env
    from quantlab.agent import memory as mem

    state = _state(ctx)
    try:
        item = mem.get_memory_item(state.read_store(), item_id)
        payload = env.ok(f"memory item {item_id}: {item.get('title')}", metrics={"id": item_id}, item=item)
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.MEMORY_NOT_FOUND), str(exc)), as_json=as_json)


@memory_app.command("list")
def memory_list_cmd(
    ctx: typer.Context,
    kind: str | None = typer.Option(None, "--kind"),
    limit: int = typer.Option(200, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    from quantlab.agent import envelope as env
    from quantlab.agent import memory as mem

    state = _state(ctx)
    items = mem.list_memory(state.read_store(), kind=kind, limit=limit)
    payload = env.ok(f"{len(items)} memory item(s)", metrics={"count": len(items)}, items=items)
    env.emit(payload, as_json=as_json)


@memory_app.command("import")
def memory_import_cmd(
    ctx: typer.Context,
    overwrite: bool = typer.Option(False, "--overwrite"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Idempotently import key Phase 2–3.5 experiments into research memory."""
    from quantlab.agent import envelope as env
    from quantlab.agent import memory as mem

    state = _state(ctx)
    store = state.store()
    try:
        res = mem.import_historical_memory(store, overwrite=overwrite)
        payload = env.ok(
            f"memory import: imported={res['imported']} already_present={res['already_present']} total={res['total_memory_items']}",
            metrics={"imported": res["imported"], "already_present": res["already_present"], "relations_added": res["relations_added"], "total_memory_items": res["total_memory_items"]},
            import_result=res,
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INTERNAL), str(exc)), as_json=as_json)


@memory_app.command("duplicates")
def memory_duplicates_cmd(
    ctx: typer.Context,
    question: str | None = typer.Option(None, "--question", "-q"),
    factors: str = typer.Option("", "--factors", help="Comma-separated factors."),
    keywords: str = typer.Option("", "--keywords"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Detect duplicate/related research and surface prior failures/biases."""
    from quantlab.agent import envelope as env
    from quantlab.agent import memory as mem

    state = _state(ctx)
    res = mem.detect_duplicates(
        state.read_store(), question=question,
        factors=[x.strip() for x in factors.split(",") if x.strip()],
        keywords=[x.strip() for x in keywords.split(",") if x.strip()],
    )
    payload = env.ok(
        f"duplicate risk={res.get('duplicate_risk')}; {len(res.get('matches') or [])} match(es)",
        status="ok",
        metrics={"duplicate_risk": res.get("duplicate_risk"), "n_matches": len(res.get("matches") or [])},
        warnings=[res.get("advice")] if res.get("duplicate_risk") == "high" else [],
        duplicate_check=res,
    )
    env.emit(payload, as_json=as_json)


@memory_app.command("relate")
def memory_relate_cmd(
    ctx: typer.Context,
    src: int = typer.Option(..., "--src", help="Source memory id."),
    dst: int = typer.Option(..., "--dst", help="Target memory id."),
    relation: str = typer.Option(..., "--relation", help="SUPPORTS|CONTRADICTS|EXTENDS|DUPLICATES|SUPERSEDES|DEPENDS_ON"),
    note: str | None = typer.Option(None, "--note"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    from quantlab.agent import envelope as env
    from quantlab.agent import memory as mem

    state = _state(ctx)
    try:
        rel = mem.add_relation(state.store(), src, dst, relation, note)
        payload = env.ok(f"relation added {src} -{relation}-> {dst}", relation=rel)
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


# --------------------------------------------------------------- tools list
@tools_app.command("list")
def tools_list_cmd(
    ctx: typer.Context,
    category: str | None = typer.Option(None, "--category"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List agent-callable tools and CLI contracts."""
    from quantlab.agent import envelope as env
    from quantlab.agent import tools as tools_mod

    items = tools_mod.list_tools(category)
    payload = env.ok(f"{len(items)} tool(s) available", metrics={"count": len(items)}, tools=items)
    env.emit(payload, as_json=as_json)


@tools_app.command("describe")
def tools_describe_cmd(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Tool name (e.g. quantlab.research_run)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Describe one agent tool (args, returns, error codes, examples)."""
    from quantlab.agent import envelope as env
    from quantlab.agent import tools as tools_mod

    try:
        tool = tools_mod.describe_tool(name)
        payload = env.ok(f"tool {tool['name']}: {tool['description']}", tool=tool)
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.SPEC_NOT_FOUND, str(exc)), as_json=as_json)


# ----------------------------------------------------------- shadow evaluate
@shadow_app.command("evaluate")
def shadow_evaluate_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Evaluate shadow predictions with TRUE_PROSPECTIVE/BACKFILLED/MISSED/INVALID classes."""
    from quantlab.agent import envelope as env
    from quantlab.agent import shadow_eval

    state = _state(ctx)
    try:
        res = shadow_eval.evaluate_shadow(state.store())
        payload = env.ok(
            f"shadow evaluate: true_prospective={res.get('true_prospective_count')} counts={res.get('counts')}",
            status="ok",
            metrics={"true_prospective_count": res.get("true_prospective_count"), "counts": res.get("counts"), "n_predictions": res.get("n_predictions")},
            artifacts={"evaluations_dir": res.get("evaluations_dir")},
            evaluation=res,
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INTERNAL), str(exc)), as_json=as_json)




# ------------------------------------------------ Phase 4.1 generic engine CLI
@research_app.command("compile")
def research_compile_cmd(
    ctx: typer.Context,
    config: Path | None = typer.Option(None, "--config", "-c", help="Research Spec V2 YAML/JSON path."),
    research_id: str | None = typer.Option(None, "--id", help="Registered V2 research id."),
    version: int | None = typer.Option(None, "--version", help="Registered version (default latest)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compile a Research Spec V2 (or registered spec) into a typed DAG execution plan."""
    from quantlab.agent import envelope as env
    from quantlab.engine import registry as ereg
    from quantlab.engine.compiler import compile_spec_v2, explain_plan
    from quantlab.engine.lineage import LineageStore

    state = _state(ctx)
    store = state.read_store()
    try:
        if config is not None:
            spec = _load_v2_or_fail(store, config)
            plan = compile_spec_v2(spec, store=store, lineage=LineageStore(store))
        elif research_id:
            plan = ereg.compile_registered(store, research_id, version)
        else:
            env.emit(env.fail(env.ErrorCode.INVALID_SPEC, "pass --config or --id"), as_json=as_json)
            return
        payload = env.ok(
            f"compiled {plan['research_id']}: {len(plan['nodes'])} nodes, {len(plan['experiment_plan']['experiments'])} experiment(s), plan_hash={plan['plan_hash']}",
            status="compiled",
            metrics={"plan_hash": plan["plan_hash"], "spec_hash": plan["spec_hash"], "n_nodes": len(plan["nodes"]), "n_experiments": len(plan["experiment_plan"]["experiments"]), "experiment_plan": plan["experiment_plan"]["stats"]},
            artifacts={"plan": plan},
            plan=plan,
            plan_hash=plan["plan_hash"],
            spec_hash=plan["spec_hash"],
            stages=plan["stages"],
            experiment_plan=plan["experiment_plan"],
            parameter_bindings=plan["parameter_bindings"],
            explanation=explain_plan(plan),
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None)), as_json=as_json)


@research_app.command("explain")
def research_explain_cmd(
    ctx: typer.Context,
    config: Path | None = typer.Option(None, "--config", "-c", help="Research Spec V2 YAML/JSON path."),
    research_id: str | None = typer.Option(None, "--id", help="Registered V2 research id."),
    version: int | None = typer.Option(None, "--version"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Explain the compiled plan in human-readable form (stages, experiments, nodes, parameter bindings)."""
    from quantlab.agent import envelope as env
    from quantlab.engine import registry as ereg
    from quantlab.engine.compiler import compile_spec_v2, explain_plan
    from quantlab.engine.lineage import LineageStore

    state = _state(ctx)
    store = state.read_store()
    try:
        if config is not None:
            spec = _load_v2_or_fail(store, config)
            plan = compile_spec_v2(spec, store=store, lineage=LineageStore(store))
        elif research_id:
            plan = ereg.compile_registered(store, research_id, version)
        else:
            env.emit(env.fail(env.ErrorCode.INVALID_SPEC, "pass --config or --id"), as_json=as_json)
            return
        text = explain_plan(plan)
        if as_json:
            env.emit(env.ok(f"explained {plan['research_id']}", status="explained", metrics={"plan_hash": plan["plan_hash"]}, explanation=text, plan=plan), as_json=True)
        else:
            typer.echo(text)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc), detail=getattr(exc, "errors", None)), as_json=as_json)


@research_app.command("examples")
def research_examples_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List executable Research Spec V2 example configs under configs/research/v2."""
    from quantlab.agent import envelope as env
    from quantlab.engine import registry as ereg

    items = ereg.examples()
    payload = env.ok(f"{len(items)} Research Spec V2 example(s)", metrics={"count": len(items)}, examples=items)
    if as_json:
        env.emit(payload, as_json=True)
    else:
        for it in items:
            if it.get("error"):
                console.print(f"  [{it['path']}] ERROR {it['error']}")
            else:
                console.print(f"  {it['research_id']} ({it['experiment_type']}, features={it['n_features']})  {it['path']}")


# ---------------------------------------------------------- operator commands
operator_app = typer.Typer(help="Phase 4.1 unified operator registry (list/describe/search/examples).", no_args_is_help=True)
app.add_typer(operator_app, name="operator")


@operator_app.command("list")
def operator_list_cmd(
    ctx: typer.Context,
    category: str | None = typer.Option(None, "--category"),
    available: bool | None = typer.Option(None, "--available/--unavailable"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List registered operators (availability flagged; unavailable ones carry a reason)."""
    from quantlab.agent import envelope as env
    from quantlab.engine import operators as ops

    items = ops.list_operators(category=category, available=available)
    summary = ops.get_registry().summary()
    payload = env.ok(f"{len(items)} operator(s)", metrics={"count": len(items), **summary}, operators=items)
    if as_json:
        env.emit(payload, as_json=True)
    else:
        for it in items:
            flag = "OK " if it["available"] else "N/A"
            console.print(f"  [{flag}] {it['category']:14s} {it['name']}  ({it['description'][:90]})")


@operator_app.command("describe")
def operator_describe_cmd(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Operator name."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Describe one operator (schemas, params, deps, cache policy, resources, examples, availability)."""
    from quantlab.agent import envelope as env
    from quantlab.engine import operators as ops
    from quantlab.engine.spec_v2 import BENCHMARK_PARAMETERS, SUPPORTED_BENCHMARKS

    if name in SUPPORTED_BENCHMARKS:
        descriptor = {
            "name": name, "kind": "benchmark", "available": True,
            "params": list(BENCHMARK_PARAMETERS.get(name, ())),
            "description": "Benchmark/control configured under spec.benchmarks (not an expression/portfolio operator).",
            "usage": "uv run quantlab capabilities --json (see benchmark_parameters) and uv run quantlab research examples --json",
        }
        env.emit(env.ok(
            f"benchmark {name}: configure under spec.benchmarks (not an operator)", metrics={"available": True, "kind": "benchmark"},
            benchmark=descriptor, operator=descriptor,
            next_actions=["uv run quantlab capabilities --json", "uv run quantlab research examples --json"],
        ), as_json=as_json)
        return
    try:
        op = ops.describe_operator(name)
        env.emit(env.ok(f"operator {name}: available={op['available']}", metrics={"available": op["available"]}, operator=op), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(
            env.ErrorCode.SPEC_NOT_FOUND,
            f"{exc}; benchmarks are configured under spec.benchmarks (try `quantlab capabilities --json`) and expression fields/functions are listed by `quantlab capabilities --json`",
            next_actions=["uv run quantlab capabilities --json", "uv run quantlab operator search <name> --json"],
        ), as_json=as_json)


@operator_app.command("search")
def operator_search_cmd(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Search text."),
    category: str | None = typer.Option(None, "--category"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Search operators by name/category/description."""
    from quantlab.agent import envelope as env
    from quantlab.engine import operators as ops

    items = ops.search_operators(query, category=category)
    payload = env.ok(f"{len(items)} match(es) for {query!r}", metrics={"count": len(items)}, operators=items)
    if not items:
        from quantlab.engine.spec_v2 import SUPPORTED_BENCHMARKS

        matching_benchmarks = sorted(b for b in SUPPORTED_BENCHMARKS if query.lower() in b.lower())
        if matching_benchmarks:
            payload["matching_benchmarks"] = matching_benchmarks
            payload["warnings"] = [f"{query!r} matches benchmark(s) {matching_benchmarks}: configure under spec.benchmarks, not operators"]
            payload["next_actions"] = ["uv run quantlab capabilities --json", "uv run quantlab research examples --json"]
    if as_json:
        env.emit(payload, as_json=True)
    else:
        for it in items:
            print_flag = "OK " if it["available"] else "N/A"
            console.print(f"  [{print_flag}] {it['category']:14s} {it['name']}  {it['description'][:90]}")


@operator_app.command("examples")
def operator_examples_cmd(
    ctx: typer.Context,
    name: str | None = typer.Argument(None, help="Operator name (default all)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show operator usage examples."""
    from quantlab.agent import envelope as env
    from quantlab.engine import operators as ops
    from quantlab.engine.spec_v2 import BENCHMARK_PARAMETERS, SUPPORTED_BENCHMARKS

    if name in SUPPORTED_BENCHMARKS:
        descriptor = {
            "name": name, "kind": "benchmark", "available": True,
            "params": list(BENCHMARK_PARAMETERS.get(name, ())),
            "usage": "benchmarks are configured under spec.benchmarks, not expression operators; see capabilities --json and research examples --json",
        }
        env.emit(env.ok(
            f"benchmark {name}: configure under spec.benchmarks (no operator examples)",
            metrics={"count": 0, "kind": "benchmark"}, examples=[], benchmark=descriptor,
            next_actions=["uv run quantlab capabilities --json", "uv run quantlab research examples --json"],
        ), as_json=as_json)
        return
    try:
        items = ops.operator_examples(name)
        env.emit(env.ok(f"{len(items)} example(s)", metrics={"count": len(items)}, examples=items), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(
            env.ErrorCode.SPEC_NOT_FOUND,
            f"{exc}; benchmarks are configured under spec.benchmarks (see `quantlab capabilities --json`)",
            next_actions=["uv run quantlab capabilities --json", "uv run quantlab operator search <name> --json"],
        ), as_json=as_json)


@app.command("capabilities")
def capabilities_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show what the platform/data can currently do (operators, fields, benchmarks, data gaps)."""
    from quantlab.agent import envelope as env
    from quantlab.engine import operators as ops
    from quantlab.engine.expressions import FIELDS
    from quantlab.engine.spec_v2 import (
        BENCHMARK_PARAMETERS,
        REBALANCE_FREQUENCIES,
        SUPPORTED_BENCHMARKS,
    )
    from quantlab.lab.factor_tools import CONTROL_ALIASES

    registry = ops.get_registry()
    summary = registry.summary()
    unavailable = [o for o in ops.list_operators(available=False)]
    benchmark_params = {k: list(v) for k, v in BENCHMARK_PARAMETERS.items()}
    try:
        from quantlab.factors.registry import list_all_factors

        registered_factor_ids = sorted(str(f.get("factor_id") or f.get("name")) for f in list_all_factors())
    except Exception:  # noqa: BLE001
        registered_factor_ids = []
    payload = env.ok(
        f"quantlab capabilities: {summary['n_available']} available / {summary['n_total'] if 'n_total' in summary else summary['n_operators']} operators",
        status="ok",
        metrics=summary,
        operator_names=sorted(o["name"] for o in ops.list_operators()),
        operators_by_category=summary["categories"],
        available_by_category=summary["available_by_category"],
        unavailable_operators=[{"name": o["name"], "category": o["category"], "reason": o["unavailable_reason"]} for o in unavailable],
        fields={k: {"unit": v.unit, "adjustment": v.adjustment, "available_at": v.available_at, "deps": list(v.deps)} for k, v in FIELDS.items()},
        field_names=sorted(FIELDS),
        supported_benchmarks=sorted(SUPPORTED_BENCHMARKS),
        benchmark_parameters={k: benchmark_params.get(k, []) for k in sorted(SUPPORTED_BENCHMARKS)},

        rebalance_frequencies=list(REBALANCE_FREQUENCIES),
        neutralization_controls={
            "aliases": dict(sorted(CONTROL_ALIASES.items())),
            "field_names": sorted(FIELDS),
            "registered_factor_ids_sample": registered_factor_ids[:20],
            "syntax_note": (
                "Spec V2 transformations and --neutralize controls accept field names, defined feature names, "
                "registered factor ids (e.g. amount_mean_20), or existing_factor(factor=\"...\") for registered factors. "
                "Use `quantlab capabilities --json` for benchmarks; `operator describe` describes expression/portfolio operators."
            ),
        },
        experiment_types=["baseline", "grid", "one_factor_at_a_time", "paired_comparison", "ablation", "seed_repetition", "parameter_sensitivity", "walk_forward"],
        data_gaps=[
            "float shares for 2016+ delisted SH/SZ are Tencent turnover-implied estimates (overlay, never official)",
            "ST history legacy SZSE only (SH/BJ unknown; research mode keeps unknown; strict mode excludes unknown)",
            "PIT industry CSRC snapshots start 2015-01-30 (~49 quarterly snapshots; early coverage limited)",
            "historical limit prices, opening-auction volume, delisting announcement dates, calibrated market impact unavailable",
            "true prospective shadow record count = 0 (latest warehouse bar 2026-12-23; no broker/live orders)",
        ],
        agent_native_research={
            "entry_skill": "skills/quantlab/SKILL.md",
            "doctor": "uv run quantlab doctor --json",
            "data_discovery": ["data catalog", "data describe --dataset <name>", "data quality"],
            "factor_research": ["factor evaluate --expression <expr>", "factor neutralize --expression <expr> --controls cap,industry,liquidity", "factor correlate --expressions '<a>;<b>'"],
            "backtest": ["lab backtest run --expression <expr> --research-id <id>", "lab backtest status --id <id>", "lab backtest results --id <id>", "lab backtest compare <a> <b>"],
            "experiments": ["lab experiment create|fail|list|show|compare|reproduce|import-study"],
            "reports": ["lab report generate|inspect|export --id <id>"],
            "quality": ["lab quality validate|audit|bias-check --id <id>"],
            "workspace_isolation": "artifacts/research/<research_id>/ (directory isolation only, NOT an OS sandbox; formal data/paper/forward DBs read-only)",
            "custom_factor_development": [
                "research workspace create --research-id <rid>", "factor init --research-id <rid> --factor-id <fid> --definition-type python|expression",
                "factor register --research-id <rid> --factor-id <fid>", "factor test --research-id <rid> --factor-id <fid>",
                "factor validate --research-id <rid> --factor-id <fid> --start <s> --end <e>",
                "factor run --research-id <rid> --factor-id <fid> --start <s> --end <e>",
                "factor inspect --research-id <rid> --factor-id <fid>", "factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id>",
                "factor versions|diff|restore --research-id <rid> --factor-id <fid>",
                "lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid> --factor-run-id <run_id> --research-id <study_id> --start <s> --end <e> --benchmarks theoretical_equal_weight,csi500,random_top_n --neutralize cap,industry --robustness '[{\"parameter\":\"portfolio.top_n\",\"values\":[20,50]}]'",
                "research reproduce --id <study_id> --mode full",
            ],
            "research_execution": [
                "research execution backends --json", "research execution approve --research-id <rid> --factor-id <fid> --version <ver> --approver <name> --review-hash <hash>",
                "research execution status|list|cancel --run-id <exec_id>",
            ],
            "custom_factor_skills": ["skills/custom-factor-development/SKILL.md", "skills/research-execution/SKILL.md", "skills/factor-validation/SKILL.md"],
            "custom_factor_execution_backends": "trusted_subprocess = reviewed/approved trusted code only, NOT an OS sandbox; isolated_container = Docker/Podman, availability live-probed and may be UNAVAILABLE with install instructions",
        },
        notes=[
            "New research within current capability needs only a Research Spec V2 YAML/JSON; no per-study Python file.",
            "Unsupported capabilities fail compile with UNSUPPORTED_CAPABILITY; unavailable operators are never silently substituted.",
        ],
    )
    if as_json:
        env.emit(payload, as_json=True)
    else:
        console.print(f"[bold]quantlab capabilities[/bold]  available={summary['n_available']}/{summary['n_operators']}")
        console.print(f"  categories: {summary['available_by_category']}")
        console.print(f"  unsupported: {', '.join(o['name'] for o in unavailable)}")
        console.print(f"  benchmarks: {', '.join(sorted(SUPPORTED_BENCHMARKS))}")
        console.print(f"  fields: {', '.join(sorted(FIELDS))}")


# ---------------------------------------------------------- artifact commands
artifact_app = typer.Typer(help="Phase 4.1 artifact lineage/cache registry (list/show/lineage/verify).", no_args_is_help=True)
app.add_typer(artifact_app, name="artifact")


@artifact_app.command("list")
def artifact_list_cmd(
    ctx: typer.Context,
    kind: str | None = typer.Option(None, "--kind"),
    limit: int = typer.Option(200, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List recorded artifacts with producer, content hash, data version and inputs."""
    from quantlab.agent import envelope as env
    from quantlab.engine.lineage import LineageStore

    state = _state(ctx)
    try:
        lin = LineageStore(state.read_store())
        items = lin.list_artifacts(kind=kind, limit=limit)
        payload = env.ok(f"{len(items)} artifact(s)", metrics={"count": len(items)}, artifacts_list=items)
        if as_json:
            env.emit(payload, as_json=True)
        else:
            for a in items:
                console.print(f"  {a['artifact_id']}  kind={a['kind']}  op={a['producer_operator']}@{a['producer_version']}  hash={a['content_hash'][:12]}  inputs={len(a['inputs'])}")
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.INTERNAL, str(exc)), as_json=as_json)


@artifact_app.command("show")
def artifact_show_cmd(
    ctx: typer.Context,
    artifact_id: str = typer.Option(..., "--id", help="Artifact id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show one artifact record and verification status."""
    from quantlab.agent import envelope as env
    from quantlab.engine.lineage import LineageStore

    state = _state(ctx)
    try:
        lin = LineageStore(state.read_store())
        rec = lin.get_record(artifact_id)
        ver = lin.verify_artifact(artifact_id)
        payload = env.ok(f"artifact {artifact_id} ({rec['kind']}) verify={ver['status']}", metrics={"verified": ver["ok"]}, artifact=rec, verification=ver)
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)


@artifact_app.command("lineage")
def artifact_lineage_cmd(
    ctx: typer.Context,
    artifact_id: str = typer.Option(..., "--id", help="Artifact id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show artifact lineage graph (inputs → artifact)."""
    from quantlab.agent import envelope as env
    from quantlab.engine.lineage import LineageStore

    state = _state(ctx)
    try:
        lin = LineageStore(state.read_store())
        lin_graph = lin.lineage(artifact_id)
        payload = env.ok(f"lineage for {artifact_id}: {lin_graph['n_nodes']} node(s), {lin_graph['n_edges']} edge(s)", metrics={"n_nodes": lin_graph["n_nodes"], "n_edges": lin_graph["n_edges"]}, lineage=lin_graph)
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.SPEC_NOT_FOUND), str(exc)), as_json=as_json)


@artifact_app.command("verify")
def artifact_verify_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Verify all recorded artifacts (missing/corrupted detection)."""
    from quantlab.agent import envelope as env
    from quantlab.engine.lineage import LineageStore

    state = _state(ctx)
    try:
        lin = LineageStore(state.read_store())
        res = lin.verify_all()
        payload = env.ok(
            f"artifact verify: ok={res['ok']} n={res['n_artifacts']} missing={len(res['missing'])} corrupted={len(res['corrupted'])}",
            status="ok" if res["ok"] else "failed",
            metrics={"ok": res["ok"], "n_artifacts": res["n_artifacts"], "n_ok": res["n_ok"], "n_missing": len(res["missing"]), "n_corrupted": len(res["corrupted"])},
            missing=res["missing"], corrupted=res["corrupted"],
        )
        if not res["ok"]:
            payload["success"] = False
            payload["errors"] = [{"code": env.ErrorCode.INTERNAL, "message": f"missing={len(res['missing'])} corrupted={len(res['corrupted'])}", "detail": None}]
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.INTERNAL, str(exc)), as_json=as_json)


# ------------------------------------------------ Phase 5 paper research CLI
paper_app = typer.Typer(help="Paper research pipeline: registry, reader/evidence, understanding, formulas, planner, Spec V2, reports.", no_args_is_help=True)
knowledge_app = typer.Typer(help="Paper knowledge base queries (local SQLite, no vector DB).", no_args_is_help=True)
app.add_typer(paper_app, name="paper")
app.add_typer(knowledge_app, name="knowledge")


def _csv_list(val: str | None) -> list[str]:
    if not val:
        return []
    return [x.strip() for x in val.split(",") if x.strip()]


@paper_app.command("import")
def paper_import_cmd(
    ctx: typer.Context,
    file: Path | None = typer.Option(None, "--file", "-f", help="Local PDF full text (stored under artifacts/papers/files; never committed)."),
    paper_id: str | None = typer.Option(None, "--paper-id"),
    title: str | None = typer.Option(None, "--title"),
    authors: str | None = typer.Option(None, "--authors", help="Comma-separated author names."),
    year: int | None = typer.Option(None, "--year"),
    journal: str | None = typer.Option(None, "--journal"),
    doi: str | None = typer.Option(None, "--doi"),
    arxiv_id: str | None = typer.Option(None, "--arxiv-id"),
    ssrn_id: str | None = typer.Option(None, "--ssrn-id"),
    source_url: str | None = typer.Option(None, "--source-url"),
    publication_version: str | None = typer.Option(None, "--publication-version", help="published|working_paper|working_paper_preprint|preprint|other"),
    abstract: str | None = typer.Option(None, "--abstract"),
    keywords: str | None = typer.Option(None, "--keywords"),
    research_topics: str | None = typer.Option(None, "--research-topics"),
    asset_class: str | None = typer.Option(None, "--asset-class"),
    market: str | None = typer.Option(None, "--market"),
    sample_period: str | None = typer.Option(None, "--sample-period"),
    data_sources: str | None = typer.Option(None, "--data-sources"),
    license: str | None = typer.Option(None, "--license"),
    fetch_metadata: str | None = typer.Option(None, "--fetch-metadata", help="Explicit network metadata lookup: crossref|openalex (no full-text download)."),
    notes: str | None = typer.Option(None, "--notes"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Import paper metadata and/or local PDF (idempotent; dedupe by DOI/hash/title similarity)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    state = _state(ctx)
    try:
        reg = PaperRegistry(state.store())
        res = reg.import_paper(
            file_path=file, paper_id=paper_id, title=title, authors=_csv_list(authors) or None,
            publication_year=year, journal=journal, doi=doi, arxiv_id=arxiv_id, ssrn_id=ssrn_id,
            source_url=source_url, publication_version=publication_version, abstract=abstract,
            keywords=_csv_list(keywords) or None, research_topics=_csv_list(research_topics) or None,
            asset_class=asset_class, market=market, sample_period=sample_period,
            data_sources=_csv_list(data_sources) or None, license=license,
            fetch_metadata=fetch_metadata, notes=notes,
        )
        payload = env.ok(
            f"paper {res['paper_id']} {'duplicate' if res.get('duplicate') else 'imported'}"
            + (f" ({res.get('dedupe_reason')})" if res.get("duplicate") else ""),
            status="duplicate" if res.get("duplicate") else "imported",
            metrics={"created": res.get("created"), "duplicate": res.get("duplicate"), "title_similarity": res.get("title_similarity")},
            artifacts={"registry_db": str(reg.db_path), "local_file": (res.get("paper") or {}).get("local_file")},
            paper=res.get("paper"), result={k: v for k, v in res.items() if k != "paper"},
        )
        env.emit(payload, as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("list")
def paper_list_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """List registered papers."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    state = _state(ctx)
    reg = PaperRegistry(state.read_store())
    papers = reg.list_papers()
    if as_json:
        env.emit(env.ok(f"{len(papers)} paper(s)", metrics={"n_papers": len(papers)}, papers=papers), as_json=True)
    else:
        tbl = Table("paper_id", "year", "title", "extraction", "replication")
        for p in papers:
            tbl.add_row(str(p["paper_id"]), str(p.get("publication_year") or ""), str(p.get("title") or "")[:60], str(p.get("extraction_status")), str(p.get("replication_status")))
        console.print(tbl)


@paper_app.command("show")
def paper_show_cmd(ctx: typer.Context, paper_id: str = typer.Option(..., "--paper-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show one paper record (metadata, versions, statuses)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    try:
        reg = PaperRegistry(_state(ctx).read_store())
        p = reg.get_paper(paper_id)
        if p is None:
            raise KeyError(f"unknown paper {paper_id}")
        env.emit(env.ok(f"{paper_id}: {p.get('title')}", paper=p, versions=reg.list_versions(paper_id)), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.SPEC_NOT_FOUND, str(exc)), as_json=as_json)


@paper_app.command("search")
def paper_search_cmd(ctx: typer.Context, query: str = typer.Option("", "--query", "-q"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Search papers by title/abstract/keywords/topics/authors."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    reg = PaperRegistry(_state(ctx).read_store())
    res = reg.search(query)
    env.emit(env.ok(f"{len(res)} match(es) for {query!r}", metrics={"n_results": len(res)}, results=res), as_json=as_json)


@paper_app.command("inspect")
def paper_inspect_cmd(ctx: typer.Context, paper_id: str = typer.Option(..., "--paper-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Inspect paper file/versions/evidence/extracted artifacts."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    try:
        reg = PaperRegistry(_state(ctx).read_store())
        info = reg.inspect(paper_id)
        env.emit(env.ok(
            f"paper {paper_id}: file={info['local_file_exists']} evidence={info['n_evidence']} extraction={info['paper'].get('extraction_status')}",
            metrics={"local_file_exists": info["local_file_exists"], "n_evidence": info["n_evidence"], "file_size_bytes": info["local_file_size_bytes"]},
            **info,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.SPEC_NOT_FOUND, str(exc)), as_json=as_json)


@paper_app.command("versions")
def paper_versions_cmd(ctx: typer.Context, paper_id: str = typer.Option(..., "--paper-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List linked versions (published/working paper/revisions) for a paper."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    try:
        reg = PaperRegistry(_state(ctx).read_store())
        if reg.get_paper(paper_id) is None:
            raise KeyError(f"unknown paper {paper_id}")
        vers = reg.list_versions(paper_id)
        env.emit(env.ok(f"{paper_id}: {len(vers)} version(s)", metrics={"n_versions": len(vers)}, versions=vers), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.SPEC_NOT_FOUND, str(exc)), as_json=as_json)


@paper_app.command("status")
def paper_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Paper registry status summary (extraction/replication counts)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    reg = PaperRegistry(_state(ctx).read_store())
    summary = reg.status_summary()
    env.emit(env.ok(
        f"papers={summary['n_papers']} with_file={summary['n_with_local_file']} extraction={summary['by_extraction_status']} replication={summary['by_replication_status']}",
        status="ok",
        metrics={"n_papers": summary["n_papers"], "n_with_local_file": summary["n_with_local_file"]},
        **summary,
    ), as_json=as_json)


@paper_app.command("extract")
def paper_extract_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    pages: str | None = typer.Option(None, "--pages", help="Comma-separated page numbers (default all)."),
    force: bool = typer.Option(False, "--force"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Extract PDF pages/text/sections/tables/equation candidates/references with quality flags."""
    from quantlab.agent import envelope as env
    from quantlab.papers.reader import PaperReader

    try:
        reader = PaperReader(_state(ctx).store())
        page_list = [int(x) for x in pages.split(",") if x.strip()] if pages else None
        res = reader.extract(paper_id, pages=page_list, force=force)
        env.emit(env.ok(
            f"extract {paper_id}: status={res.get('extraction_status')} pages={res.get('page_count')} tables={len(res.get('tables') or [])} eq_candidates={res.get('quality', {}).get('n_equation_candidates')}",
            status=str(res.get("extraction_status") or "unknown").lower(),
            metrics={"page_count": res.get("page_count"), "n_tables": len(res.get("tables") or []), "n_equation_candidates": (res.get("quality") or {}).get("n_equation_candidates")},
            **res,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.DATA_UNAVAILABLE, str(exc)), as_json=as_json)


@paper_app.command("sections")
def paper_sections_cmd(ctx: typer.Context, paper_id: str = typer.Option(..., "--paper-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List detected sections (heuristic, evidence-tracked)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.reader import PaperReader

    try:
        secs = PaperReader(_state(ctx).store()).sections(paper_id)
        env.emit(env.ok(f"{paper_id}: {len(secs)} section(s)", metrics={"n_sections": len(secs)}, sections=secs), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.DATA_UNAVAILABLE, str(exc)), as_json=as_json)


@paper_app.command("read")
def paper_read_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    page: int | None = typer.Option(None, "--page"),
    section: str | None = typer.Option(None, "--section"),
    max_chars: int = typer.Option(6000, "--max-chars"),
    offset: int = typer.Option(0, "--offset"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Read paper content by page or section with bounded output (never dump whole paper)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.reader import PaperReader

    try:
        res = PaperReader(_state(ctx).store()).read(paper_id, page=page, section=section, max_chars=max_chars, offset=offset)
        env.emit(env.ok(
            f"read {paper_id} {res['scope']} chars={res['returned_chars']}/{res['n_chars']} truncated={res['truncated']}",
            metrics={"returned_chars": res["returned_chars"], "n_chars": res["n_chars"], "truncated": res["truncated"]},
            **res,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.DATA_UNAVAILABLE, str(exc)), as_json=as_json)


@paper_app.command("tables")
def paper_tables_cmd(ctx: typer.Context, paper_id: str = typer.Option(..., "--paper-id"), page: int | None = typer.Option(None, "--page"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List extracted tables (with page/table number/source hash)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.reader import PaperReader

    try:
        tabs = PaperReader(_state(ctx).store()).tables(paper_id, page=page)
        env.emit(env.ok(f"{paper_id}: {len(tabs)} table(s)", metrics={"n_tables": len(tabs)}, tables=tabs), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.DATA_UNAVAILABLE, str(exc)), as_json=as_json)


@paper_app.command("equations")
def paper_equations_cmd(ctx: typer.Context, paper_id: str = typer.Option(..., "--paper-id"), page: int | None = typer.Option(None, "--page"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List equation localization candidates (heuristic; verify on rendered page)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.reader import PaperReader

    try:
        res = PaperReader(_state(ctx).store()).equations(paper_id, page=page)
        env.emit(env.ok(f"{paper_id}: {res['n_candidates']} equation candidate(s) (heuristic)", metrics={"n_candidates": res["n_candidates"]}, **res), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.DATA_UNAVAILABLE, str(exc)), as_json=as_json)


@paper_app.command("render")
def paper_render_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    page: int = typer.Option(..., "--page"),
    output: Path | None = typer.Option(None, "--output"),
    scale: float = typer.Option(2.0, "--scale"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Render a page to PNG for visual verification of formulas/tables (agent vision / OCR)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.reader import PaperReader

    try:
        res = PaperReader(_state(ctx).store()).render_page(paper_id, page, output=output, scale=scale)
        env.emit(env.ok(f"rendered {paper_id} page {page} -> {res['output']}", artifacts={"image": res["output"]}, **res), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.DATA_UNAVAILABLE, str(exc)), as_json=as_json)


@paper_app.command("references")
def paper_references_cmd(ctx: typer.Context, paper_id: str = typer.Option(..., "--paper-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List heuristic reference entries extracted from the References section."""
    from quantlab.agent import envelope as env
    from quantlab.papers.reader import PaperReader

    try:
        refs = PaperReader(_state(ctx).store()).references(paper_id)
        env.emit(env.ok(f"{paper_id}: {len(refs)} reference entry candidate(s)", metrics={"n_references": len(refs)}, references=refs), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.DATA_UNAVAILABLE, str(exc)), as_json=as_json)


@paper_app.command("evidence")
def paper_evidence_cmd(
    ctx: typer.Context,
    paper_id: str | None = typer.Option(None, "--paper-id"),
    evidence_type: str | None = typer.Option(None, "--type"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List paper evidence records (page/equation/table/bbox/source hash)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    reg = PaperRegistry(_state(ctx).store())
    evs = reg.list_evidence(paper_id, evidence_type=evidence_type)
    env.emit(env.ok(f"{len(evs)} evidence record(s)", metrics={"n_evidence": len(evs)}, evidence=evs), as_json=as_json)


@paper_app.command("add-evidence")
def paper_add_evidence_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    source_text: str = typer.Option(..., "--source-text", help="Verbatim quote or vision transcription."),
    page_number: int | None = typer.Option(None, "--page"),
    section: str | None = typer.Option(None, "--section"),
    equation_number: str | None = typer.Option(None, "--equation"),
    table_number: str | None = typer.Option(None, "--table"),
    evidence_type: str = typer.Option("text", "--type"),
    extraction_method: str = typer.Option("manual", "--method", help="manual|pdfplumber|pypdf|agent_vision|..."),
    confidence: str = typer.Option("medium", "--confidence"),
    verification_status: str = typer.Option("VERIFIED", "--status", help="VERIFIED|UNVERIFIED|CANDIDATE|CONFLICTING"),
    bbox: str | None = typer.Option(None, "--bbox", help="JSON list [x0,top,x1,bottom]."),
    document_version: str | None = typer.Option(None, "--document-version"),
    note: str | None = typer.Option(None, "--note"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Add one evidence record (idempotent by paper/page/quote hash)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    try:
        reg = PaperRegistry(_state(ctx).store())
        bbox_val = json.loads(bbox) if bbox else None
        ev = reg.add_evidence(paper_id, {
            "source_text": source_text, "page_number": page_number, "section": section,
            "equation_number": equation_number, "table_number": table_number, "evidence_type": evidence_type,
            "extraction_method": extraction_method, "confidence": confidence,
            "verification_status": verification_status, "bbox": bbox_val,
            "document_version": document_version, "note": note,
        })
        env.emit(env.ok(f"evidence {ev['evidence_id']} added for {paper_id} (page {ev.get('page_number')})", evidence=ev), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("evidence-import")
def paper_evidence_import_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    file: Path = typer.Option(..., "--file", help="JSON file: list of evidence records (or {evidence: [...]})."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Import several evidence records from a JSON file."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry

    try:
        reg = PaperRegistry(_state(ctx).store())
        data = json.loads(file.read_text(encoding="utf-8"))
        items = data.get("evidence") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError("evidence file must contain a list or {evidence: [...]}")
        added = []
        for it in items:
            if not isinstance(it, dict):
                continue
            rec = dict(it)
            rec.setdefault("extraction_method", "manual")
            rec.setdefault("verification_status", "VERIFIED")
            added.append(reg.add_evidence(paper_id, rec))
        env.emit(env.ok(f"imported {len(added)} evidence record(s) for {paper_id}", metrics={"n_imported": len(added)}, evidence=added), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.INVALID_SPEC, str(exc)), as_json=as_json)


@paper_app.command("analyze")
def paper_analyze_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Paper study config YAML (understanding/formulas/planning)."),
    validate_on_panel: bool = typer.Option(False, "--validate-on-panel", help="Validate translated formulas on the A-share research panel (slow)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Build 30-field understanding and translate/validate formulas for a paper."""
    from quantlab.agent import envelope as env
    from quantlab.papers.pipeline import paper_analyze
    from quantlab.papers.registry import PaperRegistry
    from quantlab.papers.spec_gen import load_paper_study

    state = _state(ctx)
    try:
        store = state.store()
        cfg = load_paper_study(config) if config else None
        res = paper_analyze(PaperRegistry(store), paper_id, study_cfg=cfg, store=store, validate_on_panel=validate_on_panel)
        env.emit(env.ok(f"analyze {paper_id}: actions={res.get('actions')}", status="ok", **res), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("formula")
def paper_formula_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show translated formula validations for a paper."""
    from quantlab.agent import envelope as env
    from quantlab.papers.formula_translation import load_formula_validations
    from quantlab.papers.registry import PaperRegistry

    reg = PaperRegistry(_state(ctx).store())
    items = load_formula_validations(reg, paper_id)
    env.emit(env.ok(f"{paper_id}: {len(items)} formula validation(s)", metrics={"n_formulas": len(items)}, formulas=items), as_json=as_json)


@paper_app.command("feasibility")
def paper_feasibility_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compute feasibility dimensions and replication classification without writing files."""
    from quantlab.agent import envelope as env
    from quantlab.papers.formula_translation import load_formula_validations
    from quantlab.papers.planner import build_feasibility
    from quantlab.papers.registry import PaperRegistry
    from quantlab.papers.spec_gen import load_paper_study
    from quantlab.papers.understanding import load_understanding

    store = _state(ctx).store()
    try:
        reg = PaperRegistry(store)
        paper = reg.get_paper(paper_id)
        if paper is None:
            raise KeyError(f"unknown paper {paper_id}")
        cfg = load_paper_study(config) if config else {}
        plan = build_feasibility(paper, understanding=load_understanding(reg, paper_id), formula_validations=load_formula_validations(reg, paper_id), planning=cfg.get("planning") or {}, registry=reg)
        env.emit(env.ok(
            f"feasibility {paper_id}: {plan['classification']}",
            status="ok",
            metrics={"classification": plan["classification"], "is_formal_original_market_replication": plan["is_formal_original_market_replication"]},
            plan=plan,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("plan")
def paper_plan_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Write replication_plan.yaml, data_gap_report.json, capability_gap_report.json, methodology_diff.json."""
    from quantlab.agent import envelope as env
    from quantlab.papers.pipeline import paper_plan
    from quantlab.papers.registry import PaperRegistry
    from quantlab.papers.spec_gen import load_paper_study

    store = _state(ctx).store()
    try:
        reg = PaperRegistry(store)
        cfg = load_paper_study(config) if config else None
        res = paper_plan(reg, paper_id, cfg)
        env.emit(env.ok(
            f"plan {paper_id}: {res['classification']}",
            status="ok",
            metrics={"classification": res["classification"]},
            artifacts=res["paths"],
            plan=res["plan"],
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("gaps")
def paper_gaps_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show data/capability gaps and methodology differences for a paper (computes if no saved plan)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.formula_translation import load_formula_validations
    from quantlab.papers.planner import build_feasibility, load_plan
    from quantlab.papers.registry import PaperRegistry
    from quantlab.papers.spec_gen import load_paper_study
    from quantlab.papers.understanding import load_understanding

    store = _state(ctx).store()
    try:
        reg = PaperRegistry(store)
        paper = reg.get_paper(paper_id)
        if paper is None:
            raise KeyError(f"unknown paper {paper_id}")
        plan = load_plan(reg, paper_id)
        if plan is None:
            cfg = load_paper_study(config) if config else {}
            plan = build_feasibility(paper, understanding=load_understanding(reg, paper_id), formula_validations=load_formula_validations(reg, paper_id), planning=cfg.get("planning") or {}, registry=reg)
        env.emit(env.ok(
            f"gaps {paper_id}: {len(plan.get('data_gaps') or [])} data gap(s), {len(plan.get('capability_gaps') or [])} capability gap(s)",
            metrics={"n_data_gaps": len(plan.get("data_gaps") or []), "n_capability_gaps": len(plan.get("capability_gaps") or [])},
            data_gaps=plan.get("data_gaps"), capability_gaps=plan.get("capability_gaps"), methodology_diff=plan.get("methodology_diff"),
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("validate")
def paper_validate_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(..., "--config", "-c", help="Paper study config YAML."),
    data_version: str | None = typer.Option(None, "--data-version"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate all four generated Spec V2 variants of a paper study config (no writes)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.spec_gen import generate_specs, load_paper_study

    try:
        cfg = load_paper_study(config)
        res = generate_specs(cfg, output_dir="/tmp/__paper_validate__", data_version=data_version, write=False)
        env.emit(env.ok(f"validated {len(res)} spec variant(s) for {cfg['paper_id']}", metrics={"n_variants": len(res)}, specs=[{"variant": r["variant"], "research_id": r["research_id"], "validation": r["validation"]} for r in res]), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("compile")
def paper_compile_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(..., "--config", "-c", help="Paper study config YAML."),
    config_dir: Path | None = typer.Option(None, "--config-dir", help="Output directory for generated Spec V2 YAMLs."),
    data_version: str | None = typer.Option(None, "--data-version"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the four Spec V2 YAML configs (original-method, cross-market, tradable, robustness)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.spec_gen import generate_specs, load_paper_study

    try:
        cfg = load_paper_study(config)
        out_dir = config_dir or Path("configs/research/phase5") / str(cfg.get("study_slug") or cfg["paper_id"])
        res = generate_specs(cfg, output_dir=out_dir, data_version=data_version, write=True)
        env.emit(env.ok(f"compiled {len(res)} spec variant(s) -> {out_dir}", metrics={"n_variants": len(res)}, artifacts={"config_dir": str(out_dir)}, specs=[{"variant": r["variant"], "research_id": r["research_id"], "path": r["path"], "validation": r["validation"]} for r in res]), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("run")
def paper_run_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(..., "--config", "-c", help="Paper study config YAML."),
    config_dir: Path | None = typer.Option(None, "--config-dir"),
    no_engine: bool = typer.Option(False, "--no-engine", help="Generate/register specs and run methodology only (skip Spec V2 engine)."),
    force: bool = typer.Option(False, "--force"),
    validate_formulas_on_panel: bool = typer.Option(False, "--validate-formulas-on-panel"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run a paper study generically: analyze -> plan -> compile -> register/run -> methods -> compare -> report -> KB."""
    from quantlab.agent import envelope as env
    from quantlab.papers.pipeline import paper_run_study
    from quantlab.papers.spec_gen import load_paper_study

    state = _state(ctx)
    try:
        store = state.store()
        cfg = load_paper_study(config)
        out_dir = config_dir or Path("configs/research/phase5") / str(cfg.get("study_slug") or cfg["paper_id"])
        res = paper_run_study(store, config, config_dir=out_dir, run_engine=not no_engine, force=force, validate_formulas_on_panel=validate_formulas_on_panel)
        env.emit(env.ok(
            f"paper study {res['paper_id']}: replication_status={res.get('replication_status')}",
            status="ok" if res.get("replication_status") not in ("FAILED",) else "failed",
            metrics={"elapsed_seconds_total": res.get("elapsed_seconds_total"), "replication_status": res.get("replication_status")},
            artifacts={"config_dir": str(out_dir)},
            **res,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.WORKFLOW_FAILED), str(exc)), as_json=as_json)


@paper_app.command("compare")
def paper_compare_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compare original paper claims (with evidence) against local QuantLab results."""
    from quantlab.agent import envelope as env
    from quantlab.papers.compare import build_comparison
    from quantlab.papers.registry import PaperRegistry
    from quantlab.papers.spec_gen import load_paper_study

    store = _state(ctx).store()
    try:
        reg = PaperRegistry(store)
        cfg = load_paper_study(config) if config else {}
        comp = build_comparison(store, reg, paper_id, cfg)
        out = reg.root / "comparisons" / f"{paper_id}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(comp, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        env.emit(env.ok(
            f"compare {paper_id}: {len(comp.get('comparisons') or [])} configured comparison(s), {len(comp.get('original_results') or [])} original result(s)",
            metrics={"n_comparisons": len(comp.get("comparisons") or []), "n_original_results": len(comp.get("original_results") or [])},
            artifacts={"comparison": str(out)},
            comparison=comp,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("reproduce")
def paper_reproduce_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Reproduce paper study artifacts (cache verification + deterministic methodology rerun)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.pipeline import paper_reproduce
    from quantlab.papers.spec_gen import load_paper_study

    store = _state(ctx).store()
    try:
        cfg = load_paper_study(config) if config else {}
        res = paper_reproduce(store, paper_id, cfg)
        classes = [v.get("class") for v in (res.get("variants") or {}).values()] + [v.get("class") for v in (res.get("methods") or {}).values()]
        ok_all = all(c in ("IDENTICAL", "NUMERICALLY_EQUIVALENT") for c in classes) if classes else False
        env.emit(env.ok(
            f"reproduce {paper_id}: variants={ {k: v.get('class') for k, v in (res.get('variants') or {}).items()} } methods={ {k: v.get('class') for k, v in (res.get('methods') or {}).items()} }",
            status="ok" if ok_all else "inconclusive",
            metrics={"all_identical": ok_all},
            **res,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.WORKFLOW_FAILED), str(exc)), as_json=as_json)


@paper_app.command("report")
def paper_report_cmd(
    ctx: typer.Context,
    paper_id: str = typer.Option(..., "--paper-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the deterministic offline 27-section HTML/Markdown/JSON paper report."""
    from quantlab.agent import envelope as env
    from quantlab.papers.registry import PaperRegistry
    from quantlab.papers.report import write_paper_report
    from quantlab.papers.spec_gen import load_paper_study

    store = _state(ctx).store()
    try:
        reg = PaperRegistry(store)
        cfg = load_paper_study(config) if config else None
        res = write_paper_report(store, reg, paper_id, study_cfg=cfg, output_dir=output)
        env.emit(env.ok(f"report {paper_id}: {res['n_sections']} sections -> {res['output_dir']}", metrics={"n_sections": res["n_sections"]}, artifacts=res["files"], **res), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(getattr(exc, "code", env.ErrorCode.INVALID_SPEC), str(exc)), as_json=as_json)


@paper_app.command("dashboard")
def paper_dashboard_cmd(
    ctx: typer.Context,
    config_dir: Path | None = typer.Option(None, "--config-dir", help="Directory of paper study configs for KB enrichment."),
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the offline Paper Research Dashboard HTML + summary JSON."""
    from quantlab.agent import envelope as env
    from quantlab.papers.pipeline import paper_dashboard

    store = _state(ctx).store()
    try:
        res = paper_dashboard(store, config_dir=config_dir, output_dir=output)
        env.emit(env.ok(
            f"dashboard: papers={res['summary']['n_papers']} completed_studies={res['summary']['n_completed_studies']}",
            metrics={"n_papers": res["summary"]["n_papers"], "n_completed_studies": res["summary"]["n_completed_studies"]},
            artifacts={"html": res["html"], "json": res["json"]},
            dashboard=res["summary"],
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.WORKFLOW_FAILED, str(exc)), as_json=as_json)


@paper_app.command("cross-compare")
def paper_cross_compare_cmd(
    ctx: typer.Context,
    configs: str = typer.Option(..., "--configs", help="Comma-separated paper study config paths."),
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Cross-paper standardized comparison (factor table, return correlations, similarity clusters)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.pipeline import paper_cross_compare

    store = _state(ctx).store()
    try:
        paths = _csv_list(configs)
        res = paper_cross_compare(store, paths, output_dir=output)
        table_full = res["summary"].get("table_full") or {"rows": []}
        table_aligned = res["summary"].get("table_aligned") or {"rows": []}
        env.emit(env.ok(
            f"cross-compare: {len(table_full['rows'])} full-window / {len(table_aligned['rows'])} aligned factor row(s)",
            metrics={"n_rows": len(table_full["rows"]), "n_rows_aligned": len(table_aligned["rows"])},
            artifacts={"summary": res["path"]},
            path=res["path"],
            cross_paper=res["summary"],
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.WORKFLOW_FAILED, str(exc)), as_json=as_json)


@paper_app.command("method")
def paper_method_cmd(
    ctx: typer.Context,
    config: Path = typer.Option(..., "--config", "-c", help="Methodology YAML/JSON (generic paper methods config)."),
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run a generic methodology config (overlapping portfolios, sorts, Fama-MacBeth, etc.)."""
    from quantlab.agent import envelope as env
    from quantlab.engine.paper_methods import run_methodology

    state = _state(ctx)
    try:
        cfg = json.loads(config.read_text(encoding="utf-8")) if config.suffix == ".json" else __import__("yaml").safe_load(config.read_text(encoding="utf-8"))
        res = run_methodology(state.store(), cfg, output_dir=output)
        env.emit(env.ok(
            f"methods: {len(res.get('analyses') or {})} analysis/analyses in {res.get('elapsed_seconds')}s",
            metrics={"n_analyses": len(res.get("analyses") or {}), "elapsed_seconds": res.get("elapsed_seconds"), "peak_memory_mb": res.get("peak_memory_mb")},
            methods=res,
        ), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.WORKFLOW_FAILED, str(exc)), as_json=as_json)


# ------------------------------------------------------- knowledge base CLI
@knowledge_app.command("rebuild")
def knowledge_rebuild_cmd(
    ctx: typer.Context,
    config_dir: Path | None = typer.Option(None, "--config-dir"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Rebuild structured KB entities/relations from registry, plans and paper study configs."""
    from quantlab.agent import envelope as env
    from quantlab.papers.pipeline import paper_rebuild_knowledge

    try:
        res = paper_rebuild_knowledge(_state(ctx).store(), config_dir=config_dir)
        env.emit(env.ok(f"knowledge rebuilt: {res['stats']['n_entities']} entities, {res['stats']['n_relations']} relations", metrics=res["stats"], artifacts={"db": res["db_path"]}), as_json=as_json)
    except Exception as exc:  # noqa: BLE001
        env.emit(env.fail(env.ErrorCode.WORKFLOW_FAILED, str(exc)), as_json=as_json)


@knowledge_app.command("search")
def knowledge_search_cmd(ctx: typer.Context, query: str = typer.Option("", "--query", "-q"), entity_type: str | None = typer.Option(None, "--type"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Search KB entities (papers, factors, equations, results, gaps)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.knowledge import KnowledgeBase

    kb = KnowledgeBase(_state(ctx).read_store())
    res = kb.search(query, entity_type=entity_type)
    env.emit(env.ok(f"{len(res)} KB entit(ies) for {query!r}", metrics={"n_results": len(res)}, results=res), as_json=as_json)


@knowledge_app.command("show")
def knowledge_show_cmd(ctx: typer.Context, entity: str = typer.Option(..., "--entity", help="Entity id or name."), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show one KB entity with incoming/outgoing relations and evidence."""
    from quantlab.agent import envelope as env
    from quantlab.papers.knowledge import KnowledgeBase

    res = KnowledgeBase(_state(ctx).read_store()).show(entity)
    if res is None:
        env.emit(env.fail(env.ErrorCode.SPEC_NOT_FOUND, f"KB entity not found: {entity}"), as_json=as_json)
        return
    env.emit(env.ok(f"{res['entity']['entity_type']}: {res['entity']['name']} ({len(res['relations'])} relation(s))", **res), as_json=as_json)


@knowledge_app.command("related")
def knowledge_related_cmd(ctx: typer.Context, entity: str = typer.Option(..., "--entity"), rel: str | None = typer.Option(None, "--rel"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List KB relations for an entity (optional relation filter)."""
    from quantlab.agent import envelope as env
    from quantlab.papers.knowledge import KnowledgeBase

    res = KnowledgeBase(_state(ctx).read_store()).related(entity, rel=rel)
    env.emit(env.ok(f"{len(res)} related relation(s)", metrics={"n_relations": len(res)}, relations=res), as_json=as_json)


@knowledge_app.command("factors")
def knowledge_factors_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """List KB factors and the papers that use them."""
    from quantlab.agent import envelope as env
    from quantlab.papers.knowledge import KnowledgeBase

    res = KnowledgeBase(_state(ctx).read_store()).factors()
    env.emit(env.ok(f"{len(res)} factor(s) in KB", metrics={"n_factors": len(res)}, factors=res), as_json=as_json)


@knowledge_app.command("contradictions")
def knowledge_contradictions_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """List CONTRADICTS/SUPPORTS relations with claim types and evidence."""
    from quantlab.agent import envelope as env
    from quantlab.papers.knowledge import KnowledgeBase

    res = KnowledgeBase(_state(ctx).read_store()).contradictions()
    env.emit(env.ok(f"{len(res)} contradiction/support relation(s)", metrics={"n_relations": len(res)}, relations=res), as_json=as_json)


@knowledge_app.command("gaps")
def knowledge_gaps_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """List research gaps recorded in the KB."""
    from quantlab.agent import envelope as env
    from quantlab.papers.knowledge import KnowledgeBase

    res = KnowledgeBase(_state(ctx).read_store()).gaps()
    env.emit(env.ok(f"{len(res)} research gap(s)", metrics={"n_gaps": len(res)}, gaps=res), as_json=as_json)


@knowledge_app.command("stats")
def knowledge_stats_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """KB entity/relation counts."""
    from quantlab.agent import envelope as env
    from quantlab.papers.knowledge import KnowledgeBase

    st = KnowledgeBase(_state(ctx).read_store()).stats()
    env.emit(env.ok(f"KB: {st['n_entities']} entities, {st['n_relations']} relations", metrics=st, **st), as_json=as_json)


# ------------------------------------------------------- Phase 6 forward
forward_app = typer.Typer(
    help="Phase 6.0 real forward observation (init/register/status/generate/evaluate/report/audit).",
    no_args_is_help=True,
)
app.add_typer(forward_app, name="forward")


@forward_app.command("init")
def forward_init_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Initialize the forward observation ledger directories and manifest."""
    from quantlab.forward import init_forward

    try:
        res = init_forward(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward init", exc)
        return
    _print_json(res) if as_json else console.print(f"forward initialized: {res['root']} ({len(res['strategies'])} strategies)")


@forward_app.command("register")
def forward_register_cmd(
    ctx: typer.Context,
    strategies: str = typer.Option("", "--strategies", help="Comma-separated strategy ids (default all 9)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Freeze/register forward observation strategy configs (immutable per version)."""
    from quantlab.forward import register_strategies

    ids = [x.strip() for x in strategies.split(",") if x.strip()] or None
    try:
        res = register_strategies(_state(ctx).store(), strategy_ids=ids)
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward register", exc)
        return
    _print_json(res) if as_json else console.print(f"forward register: {res['n_registered']} strategies at {res['root']}")


@forward_app.command("status")
def forward_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show forward prediction provenance/lifecycle counts and realized returns."""
    from quantlab.forward import forward_status

    try:
        res = forward_status(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward status", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(
            f"forward status: strategies={res['n_strategies_registered']} observations={res['n_observations']} "
            f"TRUE_PROSPECTIVE={res['n_true_prospective']} BACKFILLED={res['n_backfilled']} INVALID={res['n_invalid']} "
            f"warehouse_latest={res['warehouse_latest_bar']} expected_latest={res['expected_latest_closed_trading_day']} fresh={res['data_fresh']}"
        )


@forward_app.command("generate")
def forward_generate_cmd(
    ctx: typer.Context,
    strategies: str = typer.Option("", "--strategies", help="Comma-separated strategy ids (default all registered)."),
    signal_date: str | None = typer.Option(None, "--signal-date", help="Signal date YYYY-MM-DD (default latest warehouse bar)."),
    protocol: str = typer.Option("v3", "--protocol", help="Protocol version: v3 (persistence-time proof, default) or v2 (legacy commit timestamp)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate immutable next-open observation predictions using real current time."""
    from quantlab.forward import generate_forward

    ids = [x.strip() for x in strategies.split(",") if x.strip()] or None
    try:
        if protocol == "v3":
            from quantlab.forward.protocol_v3 import generate_forward_v3

            res = generate_forward_v3(
                _state(ctx).store(),
                strategy_ids=ids,
                signal_date=parse_date(signal_date) if signal_date else None,
            )
        else:
            res = generate_forward(
                _state(ctx).store(),
                strategy_ids=ids,
                signal_date=parse_date(signal_date) if signal_date else None,
            )
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward generate", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(
            f"forward generate: status={res.get('status')} signal={res.get('signal_date')} target={res.get('target_execution_date')} "
            f"true={res.get('n_true_prospective')} backfilled={res.get('n_backfilled')} insufficient={res.get('n_insufficient_data')} "
            f"created={res.get('created')} identical={res.get('already_identical')}"
            + (f" inconclusive={res.get('n_inconclusive')}" if "n_inconclusive" in res else "")
        )
        if res.get("blocker"):
            console.print(f"  blocker: {res['blocker']}")


@forward_app.command("daily-generate")
def forward_daily_generate_cmd(
    ctx: typer.Context,
    signal_date: str | None = typer.Option(None, "--signal-date", help="Signal date YYYY-MM-DD (default latest closed warehouse bar)."),
    mode: str = typer.Option("FORWARD_PAPER", "--mode"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Independent daily full-cross-section factor observation (every trading day, isolated store).

    Runs regardless of the paper rebalance schedule; writes only to
    artifacts/paper/daily_observation/. Records MISSED_SIGNAL (never backfills)
    when timing/data proof cannot be satisfied.
    """
    from quantlab.paper.daily_observation import generate_daily_observations

    try:
        res = generate_daily_observations(
            _state(ctx).store(),
            signal_date=parse_date(signal_date) if signal_date else None,
            mode=mode,
        )
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward daily-generate", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(
            f"forward daily-generate: status={res.get('status')} signal={res.get('signal_date')} target={res.get('target_execution_date')} "
            f"written={res.get('written')} true={res.get('n_true_prospective')} backfilled={res.get('n_backfilled')} invalid={res.get('n_invalid')}"
        )
        if res.get("reason"):
            console.print(f"  reason: {res['reason']}")


@forward_app.command("daily-evaluate")
def forward_daily_evaluate_cmd(
    ctx: typer.Context,
    as_of: str | None = typer.Option(None, "--as-of", help="Evaluation date YYYY-MM-DD (default latest warehouse bar)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Evaluate matured daily factor observations (append-only)."""
    from quantlab.paper.daily_observation import evaluate_daily_observations

    store = _state(ctx).store()
    try:
        from quantlab.forward.observation import _latest_bar_date

        day = parse_date(as_of) if as_of else (_latest_bar_date(store) or dt.date.today())
        res = evaluate_daily_observations(store, day, persist=True)
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward daily-evaluate", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"forward daily-evaluate: as_of={res.get('as_of_date')} evaluated={res.get('evaluated')} total={len(res.get('results', []))}")


@forward_app.command("daily-status")
def forward_daily_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show daily full-cross-section factor observation status."""
    from quantlab.paper.daily_observation import daily_observation_status

    res = daily_observation_status(_state(ctx).store())
    if as_json:
        _print_json(res)
        return
    console.print(
        f"forward daily-status: available={res.get('available')} observations={res.get('n_observations')} "
        f"evaluations={res.get('n_evaluations')} latest={res.get('latest_signal_date')}"
    )
    for d in res.get("days", [])[:10]:
        console.print(
            f"  {d['signal_date']} -> {d['target_execution_date']}: strategies={d['n_strategies']} "
            f"true={d['true_prospective']} backfilled={d['backfilled']} missed={d['missed']} invalid={d['invalid']}"
        )


@forward_app.command("evaluate")
def forward_evaluate_cmd(
    ctx: typer.Context,
    observation_id: str | None = typer.Option(None, "--observation-id"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Append realized open-to-next-open evaluations for matured predictions."""
    from quantlab.forward import evaluate_forward

    try:
        res = evaluate_forward(_state(ctx).store(), observation_id=observation_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward evaluate", exc)
        return
    _print_json(res) if as_json else console.print(f"forward evaluate: evaluated={res['n_evaluated']} insufficient={res['n_insufficient']}")


@forward_app.command("report")
def forward_report_cmd(
    ctx: typer.Context,
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Write JSON/Markdown/HTML forward observation report."""
    from quantlab.forward import forward_report

    try:
        res = forward_report(_state(ctx).store(), out_dir=output)
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward report", exc)
        return
    if as_json:
        _print_json({k: v for k, v in res.items() if k != "status"})
    else:
        console.print(f"forward report: {res['n_observations']} observations -> {res['markdown']} / {res['html']}")


@forward_app.command("audit")
def forward_audit_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Verify prediction immutability, timestamps, cutoffs, weights, duplicates and missed targets."""
    from quantlab.forward import audit_forward

    try:
        res = audit_forward(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward audit", exc)
        return
    _print_json(res) if as_json else console.print(f"forward audit: ok={res['audit_ok']} issues={res['n_issues']} missed_recent={res['n_missed_recent']}")


# ------------------------------------------------------- Phase 6 CLI (gaps/hypotheses/factory/scheduler/critic/alpha/digest)
gap_app = typer.Typer(help="Phase 6.2 research gap miner (discover/list/show/search/prioritize/resolve).", no_args_is_help=True)
hypothesis_app = typer.Typer(help="Phase 6.3 research hypothesis protocol (propose/validate/list/show/compare/register/reject).", no_args_is_help=True)
queue_app = typer.Typer(help="Phase 6.5 lightweight research queue (list/submit/status/run/pause/resume/cancel/history).", no_args_is_help=True)
autonomous_app = typer.Typer(help="Phase 6.5 finite autonomous research runner (plan/run/status/report).", no_args_is_help=True)
critic_app = typer.Typer(help="Phase 6.6 research critic (pre/post checklists, negative controls).", no_args_is_help=True)
ledger_app = typer.Typer(help="Phase 6.7 trial ledger & statistical corrections.", no_args_is_help=True)
app.add_typer(gap_app, name="gap")
app.add_typer(hypothesis_app, name="hypothesis")
app.add_typer(queue_app, name="queue")
app.add_typer(autonomous_app, name="autonomous")
app.add_typer(critic_app, name="critic")
app.add_typer(ledger_app, name="ledger")


@ledger_app.command("summary")
def ledger_summary_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show trial ledger counts, families, observed intervals and budget usage."""
    from quantlab.phase6 import ledger

    res = ledger.summary(_state(ctx).store())
    _print_json(res) if as_json else console.print(f"trial ledger: events={res['n_events']} families={len(res['families'])} budgets={len(res['budgets'])}")


@ledger_app.command("budget")
def ledger_budget_cmd(
    ctx: typer.Context,
    scope: str = typer.Option("autonomous_round", "--scope"),
    scope_id: str = typer.Option("current", "--scope-id"),
    max_hypotheses: int | None = typer.Option(None, "--max-hypotheses"),
    max_experiments: int | None = typer.Option(None, "--max-experiments"),
    max_configs: int | None = typer.Option(None, "--max-configs"),
    approved_by: str | None = typer.Option(None, "--approved-by"),
    note: str = typer.Option("", "--note"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Set/expand a research budget (expansion requires --approved-by)."""
    from quantlab.phase6 import ledger

    if max_hypotheses is None and max_experiments is None and max_configs is None:
        res = ledger.budget_status(_state(ctx).store())
    else:
        res = ledger.set_budget(_state(ctx).store(), scope, scope_id, max_hypotheses=max_hypotheses, max_experiments=max_experiments, max_configs=max_configs, approved_by=approved_by, note=note)
    _print_json(res) if as_json else console.print(json.dumps(res, ensure_ascii=False, default=str)[:2000])


@gap_app.command("discover")
def gap_discover_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Run deterministic evidence-backed gap discovery across memory/KB/registries/QG."""
    from quantlab.phase6.gaps import discover_gaps

    try:
        res = discover_gaps(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        _p35_error("gap discover", exc)
        return
    if as_json:
        _print_json({k: v for k, v in res.items() if k != "gaps"})
    else:
        console.print(f"gap discover: total={res['total_gaps']} new={res['new_gaps_created']} by_type={res['by_type']}")


@gap_app.command("list")
def gap_list_cmd(ctx: typer.Context, status: str | None = typer.Option(None, "--status"), gap_type: str | None = typer.Option(None, "--type"), min_priority: float | None = typer.Option(None, "--min-priority"), limit: int = typer.Option(200, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List research gaps ordered by priority."""
    from quantlab.phase6.gaps import list_gaps

    res = list_gaps(_state(ctx).store(), status=status, gap_type=gap_type, min_priority=min_priority, limit=limit)
    if as_json:
        _print_json({"n": len(res), "gaps": res})
    else:
        for g in res:
            console.print(f"{g['priority']:.3f} {g['gap_type']:<24} {g['gap_id']} {g['title'][:100]}")


@gap_app.command("show")
def gap_show_cmd(ctx: typer.Context, gap_id: str = typer.Option(..., "--gap-id", "--id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show one research gap with evidence references."""
    from quantlab.phase6.gaps import get_gap

    res = get_gap(_state(ctx).store(), gap_id)
    if res is None:
        _p35_error("gap show", KeyError(f"gap not found: {gap_id}"))
        return
    _print_json(res) if as_json else console.print(f"{res['gap_id']} [{res['gap_type']}] {res['title']}\n{res['description']}")


@gap_app.command("search")
def gap_search_cmd(ctx: typer.Context, query: str = typer.Option(..., "--query", "-q"), limit: int = typer.Option(100, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Search research gaps by text/type/factor."""
    from quantlab.phase6.gaps import search_gaps

    res = search_gaps(_state(ctx).store(), query, limit=limit)
    _print_json({"n": len(res), "gaps": res}) if as_json else console.print(f"{len(res)} gap(s) matched {query!r}")


@gap_app.command("prioritize")
def gap_prioritize_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Recompute evidence/cost-based gap priorities (not based on backtest returns)."""
    from quantlab.phase6.gaps import prioritize_gaps

    res = prioritize_gaps(_state(ctx).store())
    _print_json(res) if as_json else console.print(f"prioritized {res['n_gaps']} gaps")


@gap_app.command("resolve")
def gap_resolve_cmd(ctx: typer.Context, gap_id: str = typer.Option(..., "--gap-id", "--id"), status: str = typer.Option("RESOLVED", "--status"), resolution: str = typer.Option("", "--resolution"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Update gap status/resolution (OPEN/INVESTIGATING/RESOLVED/DUPLICATE/ARCHIVED/REJECTED)."""
    from quantlab.phase6.gaps import resolve_gap

    try:
        res = resolve_gap(_state(ctx).store(), gap_id, status=status, resolution=resolution)
    except Exception as exc:  # noqa: BLE001
        _p35_error("gap resolve", exc)
        return
    _print_json(res) if as_json else console.print(f"gap {gap_id} -> {res.get('status')}")


@hypothesis_app.command("propose")
def hypothesis_propose_cmd(ctx: typer.Context, file: Path = typer.Option(..., "--file", "-f", help="JSON/YAML hypothesis payload."), hypothesis_id: str | None = typer.Option(None, "--id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Create a DRAFT hypothesis from a structured JSON/YAML payload (full schema)."""
    import yaml as _yaml

    from quantlab.phase6.hypotheses import propose_hypothesis

    try:
        text = file.read_text(encoding="utf-8")
        payload = json.loads(text) if file.suffix.lower() == ".json" else _yaml.safe_load(text)
        res = propose_hypothesis(_state(ctx).store(), payload, hypothesis_id=hypothesis_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("hypothesis propose", exc)
        return
    _print_json(res) if as_json else console.print(f"hypothesis {res['hypothesis_id']} v{res['version']} status={res['status']}")


@hypothesis_app.command("validate")
def hypothesis_validate_cmd(ctx: typer.Context, hypothesis_id: str = typer.Option(..., "--id", "--hypothesis-id"), version: int | None = typer.Option(None, "--version"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Validate schema/falsifiability + duplicate similarity."""
    from quantlab.phase6.hypotheses import validate_hypothesis_by_id

    try:
        res = validate_hypothesis_by_id(_state(ctx).store(), hypothesis_id, version=version)
    except Exception as exc:  # noqa: BLE001
        _p35_error("hypothesis validate", exc)
        return
    _print_json(res) if as_json else console.print(f"hypothesis {hypothesis_id}: valid={res['valid']} extended={res['valid_extended']} duplicate={res['duplicate_check']['is_duplicate']}")


@hypothesis_app.command("list")
def hypothesis_list_cmd(ctx: typer.Context, status: str | None = typer.Option(None, "--status"), source: str | None = typer.Option(None, "--source"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List hypotheses."""
    from quantlab.phase6.hypotheses import list_hypotheses

    res = list_hypotheses(_state(ctx).store(), status=status, source=source)
    if as_json:
        _print_json({"n": len(res), "hypotheses": [{"hypothesis_id": h["hypothesis_id"], "version": h["version"], "status": h["status"], "source": h.get("source"), "title": h.get("title")} for h in res]})
    else:
        for h in res:
            console.print(f"{h['hypothesis_id']} v{h['version']} [{h['status']}] {h.get('title')}")


@hypothesis_app.command("show")
def hypothesis_show_cmd(ctx: typer.Context, hypothesis_id: str = typer.Option(..., "--id", "--hypothesis-id"), version: int | None = typer.Option(None, "--version"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show one hypothesis and lifecycle events."""
    from quantlab.phase6.hypotheses import get_hypothesis, list_hypothesis_events

    h = get_hypothesis(_state(ctx).store(), hypothesis_id, version=version)
    if h is None:
        _p35_error("hypothesis show", KeyError(f"hypothesis not found: {hypothesis_id}"))
        return
    payload = {"hypothesis": h, "events": list_hypothesis_events(_state(ctx).store(), hypothesis_id)}
    _print_json(payload) if as_json else console.print(f"{hypothesis_id} v{h['version']} [{h['status']}]\n{json.dumps(h, ensure_ascii=False, indent=2, default=str)[:3000]}")


@hypothesis_app.command("compare")
def hypothesis_compare_cmd(ctx: typer.Context, id_a: str = typer.Option(..., "--id-a"), id_b: str = typer.Option(..., "--id-b"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Compare two hypotheses (similarity + differing fields)."""
    from quantlab.phase6.hypotheses import compare_hypotheses

    try:
        res = compare_hypotheses(_state(ctx).store(), id_a, id_b)
    except Exception as exc:  # noqa: BLE001
        _p35_error("hypothesis compare", exc)
        return
    _print_json(res) if as_json else console.print(f"similarity={res['similarity']['similarity']} differing_fields={list(res['differing_fields'])}")


@hypothesis_app.command("register")
def hypothesis_register_cmd(ctx: typer.Context, hypothesis_id: str = typer.Option(..., "--id", "--hypothesis-id"), allow_duplicate: bool = typer.Option(False, "--allow-duplicate"), no_critic: bool = typer.Option(False, "--no-critic-requirement", help="Not recommended; only for synthetic tests."), as_json: bool = typer.Option(False, "--json")) -> None:
    """Pre-register a validated/criticized hypothesis (immutable thereafter)."""
    from quantlab.phase6.hypotheses import register_hypothesis

    try:
        res = register_hypothesis(_state(ctx).store(), hypothesis_id, allow_duplicate=allow_duplicate, require_critic=not no_critic)
    except Exception as exc:  # noqa: BLE001
        _p35_error("hypothesis register", exc)
        return
    _print_json(res) if as_json else console.print(f"hypothesis {hypothesis_id} -> {res['status']} v{res['version']}")


@hypothesis_app.command("reject")
def hypothesis_reject_cmd(ctx: typer.Context, hypothesis_id: str = typer.Option(..., "--id", "--hypothesis-id"), reason: str = typer.Option(..., "--reason"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Reject a hypothesis with an explicit reason."""
    from quantlab.phase6.hypotheses import reject_hypothesis

    try:
        res = reject_hypothesis(_state(ctx).store(), hypothesis_id, reason=reason)
    except Exception as exc:  # noqa: BLE001
        _p35_error("hypothesis reject", exc)
        return
    _print_json(res) if as_json else console.print(f"hypothesis {hypothesis_id} -> {res['status']}")


@queue_app.command("list")
def queue_list_cmd(ctx: typer.Context, status: str | None = typer.Option(None, "--status"), kind: str | None = typer.Option(None, "--kind"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List queue jobs by priority."""
    from quantlab.phase6.scheduler import list_jobs

    res = list_jobs(_state(ctx).store(), status=status, kind=kind)
    _print_json({"n": len(res), "jobs": res}) if as_json else [console.print(f"{j['priority']:.3f} {j['status']:<16} {j['job_id']} {j['kind']:<14} {j['title'][:70]}") for j in res]


@queue_app.command("submit")
def queue_submit_cmd(
    ctx: typer.Context,
    kind: str = typer.Option("research_spec", "--kind", help="research_spec|agent_step|gap_discovery|analysis|noop"),
    title: str = typer.Option(..., "--title"),
    payload_file: Path | None = typer.Option(None, "--payload-file"),
    research_id: str | None = typer.Option(None, "--research-id"),
    hypothesis_id: str | None = typer.Option(None, "--hypothesis-id"),
    dedupe_key: str | None = typer.Option(None, "--dedupe-key"),
    priority_components_file: Path | None = typer.Option(None, "--priority-components-file"),
    max_experiments: int | None = typer.Option(None, "--max-experiments"),
    dependencies: str = typer.Option("", "--dependencies", help="Comma job ids/dedupe keys."),
    retry_limit: int = typer.Option(0, "--retry-limit"),
    timeout_seconds: float | None = typer.Option(None, "--timeout-seconds"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Submit an idempotent DAG queue job."""
    from quantlab.phase6 import scheduler

    try:
        payload = json.loads(payload_file.read_text(encoding="utf-8")) if payload_file else {}
        if research_id:
            payload["research_id"] = research_id
        pc = json.loads(priority_components_file.read_text(encoding="utf-8")) if priority_components_file else None
        deps = [x.strip() for x in dependencies.split(",") if x.strip()]
        res = scheduler.submit_job(_state(ctx).store(), kind, title, payload, dedupe_key=dedupe_key, priority_components=pc, max_experiments=max_experiments, dependencies=deps, retry_limit=retry_limit, timeout_seconds=timeout_seconds, hypothesis_id=hypothesis_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("queue submit", exc)
        return
    _print_json(res) if as_json else console.print(f"queue job {res['job_id']} status={res['status']} priority={res['priority']}")


@queue_app.command("status")
def queue_status_cmd(ctx: typer.Context, job_id: str = typer.Option(..., "--job-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show one queue job."""
    from quantlab.phase6 import scheduler

    res = scheduler.get_job(_state(ctx).store(), job_id)
    if res is None:
        _p35_error("queue status", KeyError(f"job not found: {job_id}"))
        return
    _print_json(res) if as_json else console.print(f"{res['job_id']} [{res['status']}] {res['title']} attempts={res.get('attempts')} error={res.get('error')}")


@queue_app.command("run")
def queue_run_cmd(ctx: typer.Context, max_jobs: int | None = typer.Option(None, "--max-jobs"), max_experiments: int | None = typer.Option(None, "--max-experiments"), max_runtime_minutes: float | None = typer.Option(None, "--max-runtime-minutes"), max_memory_gb: float = typer.Option(24.0, "--max-memory-gb"), max_workers: int = typer.Option(1, "--max-workers"), dry_run: bool = typer.Option(False, "--dry-run"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Run the queue with finite, enforced budgets."""
    from quantlab.phase6 import scheduler

    try:
        res = scheduler.run_queue(_state(ctx).store(), max_jobs=max_jobs, max_experiments=max_experiments, max_runtime_minutes=max_runtime_minutes, max_memory_gb=max_memory_gb, max_workers=max_workers, dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001
        _p35_error("queue run", exc)
        return
    _print_json(res) if as_json else console.print(f"queue run: {res['status']} processed={res['n_processed']} experiments={res.get('experiments_used')} stopped={res.get('stopped_reason')}")


@queue_app.command("pause")
def queue_pause_cmd(ctx: typer.Context, job_id: str = typer.Option(..., "--job-id"), reason: str = typer.Option("", "--reason"), as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6 import scheduler

    try:
        res = scheduler.pause_job(_state(ctx).store(), job_id, reason=reason)
    except Exception as exc:  # noqa: BLE001
        _p35_error("queue pause", exc)
        return
    _print_json(res) if as_json else console.print(f"job {job_id} -> {res['status']}")


@queue_app.command("resume")
def queue_resume_cmd(ctx: typer.Context, job_id: str = typer.Option(..., "--job-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6 import scheduler

    try:
        res = scheduler.resume_job(_state(ctx).store(), job_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("queue resume", exc)
        return
    _print_json(res) if as_json else console.print(f"job {job_id} -> {res['status']}")


@queue_app.command("cancel")
def queue_cancel_cmd(ctx: typer.Context, job_id: str = typer.Option(..., "--job-id"), reason: str = typer.Option("", "--reason"), as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6 import scheduler

    try:
        res = scheduler.cancel_job(_state(ctx).store(), job_id, reason=reason)
    except Exception as exc:  # noqa: BLE001
        _p35_error("queue cancel", exc)
        return
    _print_json(res) if as_json else console.print(f"job {job_id} -> {res['status']}")


@queue_app.command("history")
def queue_history_cmd(ctx: typer.Context, limit: int = typer.Option(200, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6 import scheduler

    res = scheduler.history(_state(ctx).store(), limit=limit)
    _print_json({"n": len(res), "jobs": res}) if as_json else console.print(f"{len(res)} job history entries")


@autonomous_app.command("plan")
def autonomous_plan_cmd(ctx: typer.Context, max_hypotheses: int = typer.Option(5, "--max-hypotheses"), max_experiments: int = typer.Option(60, "--max-experiments"), max_runtime_minutes: float = typer.Option(120.0, "--max-runtime-minutes"), max_memory_gb: float = typer.Option(24.0, "--max-memory-gb"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Build a finite autonomous work package (WAITING_FOR_AGENT when external reasoning is required)."""
    from quantlab.phase6 import scheduler

    try:
        res = scheduler.autonomous_plan(_state(ctx).store(), max_hypotheses=max_hypotheses, max_experiments=max_experiments, max_runtime_minutes=max_runtime_minutes, max_memory_gb=max_memory_gb)
    except Exception as exc:  # noqa: BLE001
        _p35_error("autonomous plan", exc)
        return
    _print_json(res) if as_json else console.print(f"autonomous plan: status={res['status']} gaps={len(res['selected_gaps'])} hypotheses={len(res['existing_hypotheses'])}")


@autonomous_app.command("run")
def autonomous_run_cmd(ctx: typer.Context, max_hypotheses: int = typer.Option(5, "--max-hypotheses"), max_experiments: int = typer.Option(60, "--max-experiments"), max_runtime_minutes: float = typer.Option(120.0, "--max-runtime-minutes"), max_memory_gb: float = typer.Option(24.0, "--max-memory-gb"), dry_run: bool = typer.Option(False, "--dry-run"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Run one bounded finite autonomous loop (never infinite; flags are enforced)."""
    from quantlab.phase6 import scheduler

    try:
        res = scheduler.autonomous_run(_state(ctx).store(), max_hypotheses=max_hypotheses, max_experiments=max_experiments, max_runtime_minutes=max_runtime_minutes, max_memory_gb=max_memory_gb, dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001
        _p35_error("autonomous run", exc)
        return
    _print_json(res) if as_json else console.print(f"autonomous run: {res.get('status')} processed={res.get('n_processed', 0)} reason={res.get('reason') or res.get('stopped_reason')}")


@autonomous_app.command("status")
def autonomous_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6 import scheduler

    res = scheduler.autonomous_status(_state(ctx).store())
    _print_json(res) if as_json else console.print(f"autonomous status: {res['status']} jobs={res['jobs_total']} hypotheses={res['hypotheses_total']} token_budget={res['token_budget']}")


@autonomous_app.command("report")
def autonomous_report_cmd(ctx: typer.Context, output: Path | None = typer.Option(None, "--output"), as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6 import scheduler

    try:
        res = scheduler.autonomous_report(_state(ctx).store(), out_dir=output)
    except Exception as exc:  # noqa: BLE001
        _p35_error("autonomous report", exc)
        return
    _print_json(res) if as_json else console.print(f"autonomous report: {res}")


@critic_app.command("pre")
def critic_pre_cmd(ctx: typer.Context, hypothesis_id: str = typer.Option(..., "--hypothesis-id", "--id"), independent_context: bool = typer.Option(False, "--independent-context"), reviewer: str = typer.Option("phase6_critic", "--reviewer"), context_file: Path | None = typer.Option(None, "--context-file"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Run pre-research critic checklist for a hypothesis."""
    from quantlab.phase6.critic import pre_critic

    try:
        ctx_data = json.loads(context_file.read_text(encoding="utf-8")) if context_file else {}
        res = pre_critic(_state(ctx).store(), hypothesis_id, reviewer=reviewer, independent_context=independent_context, context=ctx_data)
    except Exception as exc:  # noqa: BLE001
        _p35_error("critic pre", exc)
        return
    _print_json(res) if as_json else console.print(f"pre-critic {hypothesis_id}: {res['overall']} fails={res['n_fail']}")


@critic_app.command("post")
def critic_post_cmd(ctx: typer.Context, research_id: str = typer.Option(..., "--research-id", "--id"), hypothesis_id: str | None = typer.Option(None, "--hypothesis-id"), independent_context: bool = typer.Option(False, "--independent-context"), reviewer: str = typer.Option("phase6_post_critic", "--reviewer"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Run post-research critic checklist + negative controls on a completed study report."""
    from quantlab.phase6.critic import post_critic

    try:
        res = post_critic(_state(ctx).store(), research_id, hypothesis_id=hypothesis_id, reviewer=reviewer, independent_context=independent_context)
    except Exception as exc:  # noqa: BLE001
        _p35_error("critic post", exc)
        return
    _print_json(res) if as_json else console.print(f"post-critic {research_id}: {res['overall']} fails={res['n_fail']} controls_pass={res['negative_controls']['n_pass']} controls_unavailable={res['negative_controls']['n_unavailable']}")


@critic_app.command("list")
def critic_list_cmd(ctx: typer.Context, stage: str | None = typer.Option(None, "--stage"), target_id: str | None = typer.Option(None, "--target-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6.critic import list_reviews

    res = list_reviews(_state(ctx).store(), stage=stage, target_id=target_id)
    _print_json({"n": len(res), "reviews": [{"review_id": r["review_id"], "stage": r["stage"], "target": r.get("hypothesis_id") or r.get("research_id"), "verdict": r["verdict"], "overall": r.get("overall")} for r in res]}) if as_json else console.print(f"{len(res)} critic review(s)")


# factor factory / dedup commands (extend existing factor factory app)
@factor_app.command("generate")
def factor_generate_cmd(ctx: typer.Context, base: str = typer.Option("negate(pct_change(close, 20))", "--base", help="Base expression (safe parser)."), modes: str = typer.Option("base,transform,cross_section_standardize,interaction,residual,style_neutralize,nonlinear,combination", "--modes"), recipes_file: Path | None = typer.Option(None, "--recipes-file"), hypothesis_id: str | None = typer.Option(None, "--hypothesis-id"), rationale: str = typer.Option("", "--rationale"), expected_direction: str = typer.Option("two_sided", "--expected-direction"), max_depth: int = typer.Option(6, "--max-depth"), max_nodes: int = typer.Option(25, "--max-nodes"), max_windows: int = typer.Option(3, "--max-windows"), max_variants: int = typer.Option(12, "--max-variants"), max_candidates: int = typer.Option(30, "--max-candidates"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Generate bounded safe-expression factor candidates (no arbitrary Python / no brute force)."""
    from quantlab.phase6.factor_factory import generate_candidates

    try:
        recipes = json.loads(recipes_file.read_text(encoding="utf-8")) if recipes_file else None
        res = generate_candidates(_state(ctx).store(), bases=[base] if base else None, modes=[x.strip() for x in modes.split(",") if x.strip()], recipes=recipes, budget={"max_depth": max_depth, "max_nodes": max_nodes, "max_windows": max_windows, "max_variants": max_variants, "max_candidates": max_candidates}, hypothesis_id=hypothesis_id, economic_rationale=rationale, expected_direction=expected_direction)
    except Exception as exc:  # noqa: BLE001
        _p35_error("factor generate", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"factor generate: candidates={res['n_candidates']} skipped={res['n_skipped']} budget={res['budget']}")


@factor_app.command("validate")
def factor_validate_cmd(
    ctx: typer.Context,
    expression: str | None = typer.Option(None, "--expression", "--expr"),
    max_depth: int = typer.Option(6, "--max-depth"),
    max_nodes: int = typer.Option(25, "--max-nodes"),
    max_windows: int = typer.Option(3, "--max-windows"),
    research_id: str | None = typer.Option(None, "--research-id", help="Custom factor validation: research workspace id."),
    factor_id: str | None = typer.Option(None, "--factor-id", help="Custom factor validation: registered factor id."),
    version: str | None = typer.Option(None, "--version", help="Custom factor validation: registered factor version."),
    start: str = typer.Option("2016-01-01", "--start"),
    end: str = typer.Option("2025-12-31", "--end"),
    warmup_days: int = typer.Option(400, "--warmup-days"),
    horizon: int = typer.Option(5, "--horizon"),
    frequency: str = typer.Option("weekly", "--frequency"),
    backend: str = typer.Option("auto", "--backend", help="auto | trusted_subprocess | isolated_container"),
    timeout_seconds: int | None = typer.Option(None, "--timeout"),
    memory_mb: int | None = typer.Option(None, "--memory-mb"),
    cpu_cores: int | None = typer.Option(None, "--cpu-cores"),
    max_output_bytes: int | None = typer.Option(None, "--max-output-bytes"),
    reference_file: Path | None = typer.Option(None, "--reference-file", help="Independent reference implementation file (copied to workspace tests/reference.py)."),
    unified: bool = typer.Option(False, "--unified", help="Unified Phase 8.4.2 expression/custom factor validation."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate a factor.

    Legacy (default): validate a safe expression against parser rules/complexity budget.
    Unified (--unified or --research-id/--factor-id): full Phase 8.4.2 factor validation
    (schema, NaN/Inf, coverage, constant, determinism, symbol permutation, 3-way truncation/future
    perturbation, duplicate, reference, resource limits). Python code requires explicit approval.
    """
    if unified or research_id or factor_id:
        from quantlab.lab.cli_custom import run_unified_validate

        run_unified_validate(
            ctx, expression=expression, research_id=research_id, factor_id=factor_id,
            version=version, start=start, end=end, warmup_days=warmup_days, horizon=horizon,
            frequency=frequency, backend=backend, timeout_seconds=timeout_seconds,
            memory_mb=memory_mb, cpu_cores=cpu_cores, max_output_bytes=max_output_bytes,
            reference_file=reference_file, as_json=as_json,
        )
        return
    if expression is None:
        raise typer.BadParameter("provide --expression (legacy validation) or --unified/--research-id/--factor-id (unified validation)")
    from quantlab.phase6.factor_factory import validate_factor_expression

    res = validate_factor_expression(expression, budget={"max_depth": max_depth, "max_nodes": max_nodes, "max_windows": max_windows})
    _print_json(res) if as_json else console.print(f"factor validate: valid={res['valid']} errors={res.get('errors')}")


@factor_app.command("canonicalize")
def factor_canonicalize_cmd(ctx: typer.Context, expression: str = typer.Option(..., "--expression", "--expr"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Canonicalize a factor expression (algebraic normalization + AST hash)."""
    from quantlab.phase6.factor_factory import canonicalize_expression_api

    try:
        res = canonicalize_expression_api(expression)
    except Exception as exc:  # noqa: BLE001
        _p35_error("factor canonicalize", exc)
        return
    _print_json(res) if as_json else console.print(f"canonical: {res['canonical_expression']} ast_hash={res['ast_hash']}")


@factor_app.command("similarity")
def factor_similarity_cmd(ctx: typer.Context, factor_a: str = typer.Option(..., "--a"), factor_b: str = typer.Option(..., "--b"), start: str = typer.Option("2016-01-01", "--start"), end: str = typer.Option("2025-12-31", "--end"), horizon: int = typer.Option(5, "--horizon"), top_n: int = typer.Option(30, "--top-n"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Structural + statistical factor similarity on a common universe/time window."""
    from quantlab.phase6.dedup import statistical_similarity

    try:
        res = statistical_similarity(_state(ctx).store(), factor_a, factor_b, start=start, end=end, horizon=horizon, top_n=top_n)
    except Exception as exc:  # noqa: BLE001
        _p35_error("factor similarity", exc)
        return
    _print_json(res) if as_json else console.print(f"factor similarity: relation={res.get('structural', {}).get('relation')} classification={res.get('classification')}")


@factor_app.command("lineage")
def factor_lineage_cmd(ctx: typer.Context, factor: str = typer.Option(..., "--factor", "--id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show factor candidate lineage (expression -> AST -> hypothesis/papers)."""
    from quantlab.phase6.factor_factory import factor_lineage

    res = factor_lineage(_state(ctx).store(), factor)
    _print_json(res) if as_json else console.print(f"factor lineage: found={res.get('found')} chain={res.get('chain')}")


@factor_app.command("candidates")
def factor_candidates_cmd(ctx: typer.Context, mode: str | None = typer.Option(None, "--mode"), hypothesis_id: str | None = typer.Option(None, "--hypothesis-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List generated factor candidates."""
    from quantlab.phase6.factor_factory import list_candidates

    res = list_candidates(_state(ctx).store(), mode=mode, source_hypothesis=hypothesis_id)
    _print_json({"n": len(res), "candidates": res}) if as_json else [console.print(f"{c.get('candidate_id')} {c.get('mode'):<24} {c.get('factor_id')} {c.get('canonical_expression','')[:80]}") for c in res]


@alpha_app.command("show")
def alpha_library_show_cmd(ctx: typer.Context, alpha_id: str = typer.Option(..., "--id", "--alpha-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show an Alpha Library record with dimensions and lifecycle events."""
    from quantlab.phase6.alpha_library import alpha_dimensions, alpha_events, get_alpha

    a = get_alpha(_state(ctx).store(), alpha_id)
    if a is None:
        _p35_error("alpha show", KeyError(f"alpha not found: {alpha_id}"))
        return
    payload = {"alpha": a, "dimensions": alpha_dimensions(a), "events": alpha_events(_state(ctx).store(), alpha_id)}
    _print_json(payload) if as_json else console.print(f"{alpha_id} v{a['version']} [{a['status']}] {a.get('name')}")


@alpha_app.command("family")
def alpha_library_family_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6.alpha_library import families

    res = families(_state(ctx).store())
    _print_json(res) if as_json else [console.print(f"{k}: {len(v)} alpha(s)") for k, v in res.items()]


@alpha_app.command("lineage")
def alpha_library_lineage_cmd(ctx: typer.Context, alpha_id: str = typer.Option(..., "--id", "--alpha-id"), as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6.alpha_library import alpha_lineage

    try:
        res = alpha_lineage(_state(ctx).store(), alpha_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("alpha lineage", exc)
        return
    _print_json(res) if as_json else console.print(f"alpha lineage: {res['lineage_chain']}")


@alpha_app.command("candidates")
def alpha_library_candidates_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6.alpha_library import candidates

    res = candidates(_state(ctx).store())
    _print_json({"n": len(res), "alphas": res}) if as_json else console.print(f"{len(res)} alpha candidate(s)")


@alpha_app.command("rejected")
def alpha_library_rejected_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    from quantlab.phase6.alpha_library import rejected

    res = rejected(_state(ctx).store())
    _print_json({"n": len(res), "alphas": res}) if as_json else console.print(f"{len(res)} rejected alpha(s)")


@alpha_app.command("leaderboard")
def alpha_library_leaderboard_cmd(ctx: typer.Context, dimension: str = typer.Option("predictive", "--dimension"), include_rejected: bool = typer.Option(True, "--include-rejected/--no-rejected"), limit: int = typer.Option(100, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Multi-dimensional Alpha Library leaderboard (predictive/independence/tradability/stability/data quality/forward evidence)."""
    from quantlab.phase6.alpha_library import leaderboard

    try:
        res = leaderboard(_state(ctx).store(), dimension=dimension, include_rejected=include_rejected, limit=limit)
    except Exception as exc:  # noqa: BLE001
        _p35_error("alpha leaderboard", exc)
        return
    if as_json:
        _print_json(res)
    else:
        for r in res["rows"][:30]:
            console.print(f"{r['alpha_id']} [{r['status']}] {r['dimension_scores']}")


@alpha_app.command("register")
def alpha_library_register_cmd(ctx: typer.Context, research_id: str | None = typer.Option(None, "--research-id"), alpha_id: str | None = typer.Option(None, "--id", "--alpha-id"), family: str | None = typer.Option(None, "--family"), hypothesis_id: str | None = typer.Option(None, "--hypothesis-id"), payload_file: Path | None = typer.Option(None, "--payload-file"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Register an alpha from a completed research report or structured payload (never auto FORWARD_VALIDATED)."""
    from quantlab.phase6.alpha_library import register_alpha, register_from_research

    try:
        store = _state(ctx).store()
        if research_id:
            res = register_from_research(store, research_id, alpha_id=alpha_id, family=family, hypothesis_id=hypothesis_id)
        elif payload_file:
            res = register_alpha(store, json.loads(payload_file.read_text(encoding="utf-8")), alpha_id=alpha_id)
        else:
            raise ValueError("provide --research-id or --payload-file")
    except Exception as exc:  # noqa: BLE001
        _p35_error("alpha register", exc)
        return
    _print_json(res) if as_json else console.print(f"alpha {res['alpha_id']} v{res['version']} [{res['status']}]")


# digest + dashboard on research app (Phase 6)
@research_app.command("digest")
def research_digest_cmd(ctx: typer.Context, output: Path | None = typer.Option(None, "--output"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Generate research digest (Markdown/HTML/JSON) answering 10 digest questions."""
    from quantlab.phase6.reporting import research_digest

    try:
        res = research_digest(_state(ctx).store(), out_dir=output)
    except Exception as exc:  # noqa: BLE001
        _p35_error("research digest", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"research digest: {res.get('markdown')} / {res.get('html')} / {res.get('json')}")


dashboard_app = typer.Typer(help="Phase 6 offline research dashboard (20 sections).", no_args_is_help=True)
app.add_typer(dashboard_app, name="dashboard")


@dashboard_app.command("generate")
def dashboard_generate_cmd(ctx: typer.Context, output: Path | None = typer.Option(None, "--output"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Generate the offline 20-section HTML research dashboard + JSON."""
    from quantlab.phase6.reporting import build_dashboard

    try:
        res = build_dashboard(_state(ctx).store(), out_dir=output)
    except Exception as exc:  # noqa: BLE001
        _p35_error("dashboard generate", exc)
        return
    _print_json(res) if as_json else console.print(f"dashboard: {res.get('html')} ({res.get('n_sections')} sections)")




# ------------------------------------------------------- Phase 7 paper trading CLI
def _paper_store(ctx: typer.Context):
    from quantlab.paper.protocol import default_paper_store

    return default_paper_store(_state(ctx).store())


account_app = typer.Typer(help="Phase 7 paper accounts (list/show/positions/ledger/transactions/performance/reconcile/init).", no_args_is_help=True)
orders_app = typer.Typer(help="Phase 7 OMS orders (list/show/rejected).", no_args_is_help=True)
trades_app = typer.Typer(help="Phase 7 simulated trades (list/export).", no_args_is_help=True)
daily_app = typer.Typer(help="Phase 7 resumable daily pipeline (plan/run/status/resume/audit/report/history/digest).", no_args_is_help=True)
scheduler_app = typer.Typer(help="Phase 7 local scheduler helpers (status/doctor/install/uninstall/log/example); never auto-installs timers.", no_args_is_help=True)
attribution_app = typer.Typer(help="Phase 7 daily attribution (daily/account/position).", no_args_is_help=True)
app.add_typer(account_app, name="account")
app.add_typer(orders_app, name="orders")
app.add_typer(trades_app, name="trades")
app.add_typer(daily_app, name="daily")
app.add_typer(scheduler_app, name="scheduler")
app.add_typer(attribution_app, name="attribution")


@account_app.command("init")
def account_init_cmd(
    ctx: typer.Context,
    freeze: bool = typer.Option(True, "--freeze-protocol/--no-freeze-protocol", help="Freeze the continuous paper protocol (write-once)."),
    import_forward: bool = typer.Option(True, "--import-forward/--no-import-forward", help="Read-only import of existing real TRUE_PROSPECTIVE forward predictions."),
    initial_capital: float = typer.Option(1_000_000.0, "--initial-capital"),
    broker_model: str = typer.Option("THEORETICAL_OPEN", "--broker-model"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Freeze continuous protocol, initialize P001..P007 + B001/B002 accounts, import real forward signals read-only."""
    from quantlab.paper.protocol import (
        freeze_protocol,
        import_forward_predictions_readonly,
        init_paper_accounts,
        latest_protocol,
        precheck_forward_import,
    )
    from quantlab.paper.util import cst_now

    store = _state(ctx).store()
    try:
        ps = _paper_store(ctx)
        fdb = Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"
        pre = precheck_forward_import(fdb) if fdb.exists() else {"ok": False, "issues": ["forward ledger missing"], "n_true_prospective_checked": 0}
        protocol = latest_protocol(ps)
        if protocol is None:
            if not freeze:
                raise RuntimeError("no frozen protocol; run with --freeze-protocol")
            from quantlab.paper.data import MarketData

            data = MarketData(store)
            cal = data.calendar()
            today_cst = cst_now().date()
            next_days = [d for d in cal if d > today_cst]
            eff = next_days[0] if next_days else today_cst + dt.timedelta(days=1)
            target_open = dt.datetime.combine(eff, dt.time(9, 30), tzinfo=dt.timezone(dt.timedelta(hours=8))).astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
            protocol = freeze_protocol(
                ps, forward_db_path=fdb, initial_capital=initial_capital, broker_model=broker_model,
                effective_from=eff.isoformat(), target_open_for_first_signal=target_open, calendar=cal,
            )
        init = init_paper_accounts(ps, protocol, inception_date=protocol.get("effective_from"))
        imp = import_forward_predictions_readonly(fdb, ps, protocol) if (import_forward and fdb.exists()) else None
    except Exception as exc:  # noqa: BLE001
        _p35_error("account init", exc)
        return
    res = {"precheck": pre, "protocol": {k: protocol.get(k) for k in ("frozen_protocol_id", "effective_from", "frozen_at", "pre_open_frozen", "content_hash", "continuous_start_rule")}, "accounts": init, "import": imp}
    if as_json:
        _print_json(res)
    else:
        console.print(f"account init: {init['n_accounts']} accounts; protocol={protocol.get('frozen_protocol_id')} effective={protocol.get('effective_from')} pre_open_frozen={protocol.get('pre_open_frozen')}; imported={imp['n_imported'] if imp else 0} real forward signals; precheck_ok={pre.get('ok')}")


@account_app.command("list")
def account_list_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """List paper and benchmark accounts."""
    from quantlab.paper.account import AccountService

    try:
        rows = AccountService(_paper_store(ctx)).list_accounts()
    except Exception as exc:  # noqa: BLE001
        _p35_error("account list", exc)
        return
    if as_json:
        _print_json(rows)
    else:
        console.print(f"accounts: {len(rows)}")
        for r in rows:
            console.print(f"  {r['account_id']} {r['strategy_id']} v{r['strategy_version']} type={r['account_type']} status={r['status']} equity={r['total_equity']} nav={r['nav']} inception={r['inception_date']}")


@account_app.command("show")
def account_show_cmd(ctx: typer.Context, account_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show one account."""
    from quantlab.paper.account import AccountService

    try:
        acc = AccountService(_paper_store(ctx)).get_account(account_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("account show", exc)
        return
    if acc is None:
        _p35_error("account show", KeyError(f"account {account_id} not found"))
        return
    _print_json(acc) if as_json else console.print(acc)


@account_app.command("positions")
def account_positions_cmd(ctx: typer.Context, account_id: str, include_zero: bool = typer.Option(False, "--include-zero"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show positions with valuation/tradability split."""
    from quantlab.paper.account import AccountService

    try:
        rows = AccountService(_paper_store(ctx)).positions(account_id, include_zero=include_zero)
    except Exception as exc:  # noqa: BLE001
        _p35_error("account positions", exc)
        return
    if as_json:
        _print_json(rows)
    else:
        table = Table(title=f"Positions {account_id}")
        for c in ("symbol", "total_quantity", "available_quantity", "today_buy_quantity", "average_cost", "last_price", "market_value", "actual_weight", "unrealized_pnl", "valuation_status", "suspension_status", "delisting_status", "stale_days"):
            table.add_column(c)
        for r in rows:
            table.add_row(*(str(r.get(c)) for c in ("symbol", "total_quantity", "available_quantity", "today_buy_quantity", "average_cost", "last_price", "market_value", "actual_weight", "unrealized_pnl", "valuation_status", "suspension_status", "delisting_status", "stale_days")))
        console.print(table)


@account_app.command("ledger")
def account_ledger_cmd(ctx: typer.Context, account_id: str, date: str | None = typer.Option(None, "--date"), event_type: str | None = typer.Option(None, "--event-type"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show append-only account ledger events."""
    from quantlab.paper.account import AccountService

    try:
        rows = AccountService(_paper_store(ctx)).ledger(account_id, trading_date=date, event_type=event_type)
    except Exception as exc:  # noqa: BLE001
        _p35_error("account ledger", exc)
        return
    if as_json:
        _print_json(rows)
    else:
        table = Table(title=f"Ledger {account_id} ({len(rows)} events)")
        for c in ("event_id", "trading_date", "event_type", "symbol", "quantity", "amount", "fee", "cash_before", "cash_after", "position_before", "position_after"):
            table.add_column(c)
        for r in rows:
            table.add_row(*(str(r.get(c)) for c in ("event_id", "trading_date", "event_type", "symbol", "quantity", "amount", "fee", "cash_before", "cash_after", "position_before", "position_after")))
        console.print(table)


@account_app.command("transactions")
def account_transactions_cmd(ctx: typer.Context, account_id: str, date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show simulated trades for an account."""
    from quantlab.paper.account import AccountService

    try:
        rows = AccountService(_paper_store(ctx)).transactions(account_id, trading_date=date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("account transactions", exc)
        return
    _print_json(rows) if as_json else console.print(f"transactions: {len(rows)}")


@account_app.command("performance")
def account_performance_cmd(ctx: typer.Context, account_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show account performance metrics and NAV history."""
    from quantlab.paper.account import AccountService

    try:
        res = AccountService(_paper_store(ctx)).performance(account_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("account performance", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print({k: v for k, v in res.items() if k != "nav_history"})


@account_app.command("unblock")
def account_unblock_cmd(ctx: typer.Context, account_id: str, note: str = typer.Option("manual unblock after reconciliation", "--note"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Clear RECONCILIATION_BLOCKED only when reconciliation currently passes (audited correction)."""
    from quantlab.paper.account import AccountService

    try:
        res = AccountService(_paper_store(ctx)).unblock_account(account_id, note=note)
    except Exception as exc:  # noqa: BLE001
        _p35_error("account unblock", exc)
        return
    _print_json(res) if as_json else console.print(f"account unblock {account_id}: {res['status']}")


@account_app.command("reconcile")
def account_reconcile_cmd(ctx: typer.Context, account_id: str, date: str | None = typer.Option(None, "--date"), block: bool = typer.Option(False, "--block", help="Block account settlement on failure."), as_json: bool = typer.Option(False, "--json")) -> None:
    """Reconcile cash/positions/ledger/fees conservation."""
    from quantlab.paper.account import AccountService

    try:
        res = AccountService(_paper_store(ctx)).reconcile(account_id, trading_date=date, block_on_failure=block)
    except Exception as exc:  # noqa: BLE001
        _p35_error("account reconcile", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"reconcile {account_id}: ok={res['ok']} errors={len(res['errors'])} blocked={res['blocked']}")
        for e in res["errors"]:
            console.print(f"  - {e}")


def _oms(ctx: typer.Context):
    from quantlab.paper.account import AccountService
    from quantlab.paper.broker import BrokerConfig
    from quantlab.paper.data import MarketData
    from quantlab.paper.oms import OMS

    store = _state(ctx).store()
    ps = _paper_store(ctx)
    return OMS(ps, AccountService(ps), MarketData(store), BrokerConfig())


@orders_app.command("list")
def orders_list_cmd(ctx: typer.Context, account: str | None = typer.Option(None, "--account"), status: str | None = typer.Option(None, "--status"), date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List orders."""
    try:
        rows = _oms(ctx).list_orders(account_id=account, status=status, trading_date=date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("orders list", exc)
        return
    if as_json:
        _print_json(rows)
    else:
        table = Table(title=f"Orders ({len(rows)})")
        for c in ("order_id", "account_id", "trading_date", "symbol", "side", "requested_quantity", "filled_quantity", "remaining_quantity", "status", "reject_reason", "cost"):
            table.add_column(c)
        for r in rows:
            table.add_row(*(str(r.get(c)) for c in ("order_id", "account_id", "trading_date", "symbol", "side", "requested_quantity", "filled_quantity", "remaining_quantity", "status", "reject_reason", "cost")))
        console.print(table)


@orders_app.command("show")
def orders_show_cmd(ctx: typer.Context, order_id: str, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show order detail with events and trades."""
    try:
        res = _oms(ctx).order_detail(order_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("orders show", exc)
        return
    _print_json(res) if as_json else console.print(res)


@orders_app.command("rejected")
def orders_rejected_cmd(ctx: typer.Context, account: str | None = typer.Option(None, "--account"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List rejected orders."""
    try:
        rows = _oms(ctx).rejected_orders(account_id=account)
    except Exception as exc:  # noqa: BLE001
        _p35_error("orders rejected", exc)
        return
    if as_json:
        _print_json(rows)
    else:
        console.print(f"rejected orders: {len(rows)}")
        for r in rows:
            console.print(f"  {r['order_id']} {r['account_id']} {r['trading_date']} {r['side']} {r['symbol']} qty={r['requested_quantity']} reason={r['reject_reason']}")


@trades_app.command("list")
def trades_list_cmd(ctx: typer.Context, account: str | None = typer.Option(None, "--account"), date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List simulated trades."""
    try:
        rows = _oms(ctx).list_trades(account_id=account, trading_date=date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("trades list", exc)
        return
    _print_json(rows) if as_json else console.print(f"trades: {len(rows)}")


@trades_app.command("export")
def trades_export_cmd(ctx: typer.Context, account: str | None = typer.Option(None, "--account"), date: str | None = typer.Option(None, "--date"), output: Path | None = typer.Option(None, "--output"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Export simulated trades to CSV."""
    import csv as _csv

    try:
        rows = _oms(ctx).list_trades(account_id=account, trading_date=date)
        out = output or (Path(_state(ctx).store().settings.artifacts_dir) / "paper" / "reports" / f"trades_{date or 'all'}.csv")
        out.parent.mkdir(parents=True, exist_ok=True)
        cols = list(rows[0].keys()) if rows else ["trade_id", "order_id", "account_id", "symbol", "side", "quantity", "price", "notional", "commission", "stamp_duty", "transfer_fee", "slippage_cost", "total_cost", "trading_date", "executed_at", "broker_model"]
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = _csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k) for k in cols})
    except Exception as exc:  # noqa: BLE001
        _p35_error("trades export", exc)
        return
    res = {"output": str(out), "n_trades": len(rows)}
    _print_json(res) if as_json else console.print(f"trades exported: {len(rows)} -> {out}")


def _daily_pipeline(ctx: typer.Context, mode: str, broker_model: str = "THEORETICAL_OPEN", isolated_db: str | None = None, compute_signals: bool = True, auto_update: bool = False):
    from quantlab.operations.automation import build_pipeline

    store = _state(ctx).store()
    return build_pipeline(
        store, mode=mode, broker_model=broker_model, isolated_db=isolated_db,
        auto_update=auto_update, compute_signals=compute_signals,
    )


@daily_app.command("plan")
def daily_plan_cmd(ctx: typer.Context, date: str = typer.Option("auto", "--date"), mode: str = typer.Option("forward", "--mode"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Dry-run plan for a date (trading day, data readiness, due accounts, steps)."""
    try:
        res = _daily_pipeline(ctx, mode).plan(date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily plan", exc)
        return
    _print_json(res) if as_json else console.print(f"daily plan {res['run_date']}: trading_day={res['is_trading_day']} data_ready={res['data_ready_for_date']} due_accounts={res['due_accounts']} latest={res['data_latest']}")


@daily_app.command("run")
def daily_run_cmd(
    ctx: typer.Context,
    date: str = typer.Option("auto", "--date"),
    mode: str = typer.Option("forward", "--mode"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    catch_up: bool = typer.Option(False, "--catch-up"),
    catch_up_from: str | None = typer.Option(None, "--catch-up-from"),
    broker_model: str = typer.Option("THEORETICAL_OPEN", "--broker-model"),
    isolated_db: str | None = typer.Option(None, "--isolated-db"),
    no_signals: bool = typer.Option(False, "--no-signals"),
    no_update: bool = typer.Option(False, "--no-update", help="Disable automatic incremental data update (wait for existing warehouse data)."),
    auto_update: bool = typer.Option(True, "--auto-update/--no-auto-update", help="Enable incremental stock/index/reference update when data is missing."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the full daily chain: market-time/trading-day check -> incremental data update -> readiness -> fills/settlement/reconciliation -> forward evaluation/signals/orders -> risk -> report -> dashboard -> audit.

    Supports --date auto, --dry-run, --no-update, resume of unfinished runs and missed-day catch-up.
    """
    from quantlab.operations.automation import run_daily_automation, run_with_lock

    store = _state(ctx).store()
    do_update = bool(auto_update and not no_update and mode == "forward")
    if not dry_run and str(date) == "auto" and mode == "forward":
        from quantlab.paper.scheduler import scheduler_should_run

        gate = scheduler_should_run(store)
        if not gate.get("should_run"):
            if gate.get("action") == "SKIP_ALREADY_COMPLETED":
                from quantlab.operations.automation import recover_post_run
                from quantlab.paper.protocol import default_paper_store

                rec = None
                recovery_error = None
                try:
                    ps = default_paper_store(store)
                    rec = recover_post_run(store, run_date=gate["run_date"], paper_store=ps, mode="forward")
                except Exception as exc:  # noqa: BLE001
                    recovery_error = f"{type(exc).__name__}: {exc}"
                if rec is not None and rec.get("status") == "POST_RUN_RECOVERED":
                    _print_json(rec) if as_json else console.print(f"daily run post-run recovered for {rec['run_id']}")
                    return
                if recovery_error:
                    gate = {**gate, "post_run_recovery_error": recovery_error}
            _print_json(gate) if as_json else console.print(f"daily run skipped: {gate.get('action')} ({gate.get('reason')})")
            return

    def _run() -> dict[str, Any]:
        return run_daily_automation(
            store, run_date=date, mode=mode, dry_run=dry_run, catch_up=catch_up,
            catch_up_from=catch_up_from, auto_catch_up=(str(date) == "auto"),
            auto_update=do_update, broker_model=broker_model, isolated_db=isolated_db,
            compute_signals=not no_signals, post_run=True, auto_backup=True,
        )

    try:
        if dry_run:
            res = _run()
        else:
            from quantlab.paper.scheduler import load_scheduler_config

            _tout_min = float(load_scheduler_config(store).get("timeout_minutes") or 0)
            res = run_with_lock(
                store, _run, trigger="cli_daily_run", detail={"run_date": str(date), "mode": mode, "auto_update": do_update},
                timeout_s=(_tout_min * 60.0 if _tout_min > 0 else None),
            )
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily run", exc)
        return
    if as_json:
        _print_json(res)
    elif dry_run:
        console.print(f"daily run DRY-RUN: {res['plan']}")
    elif res.get("status") == "DUPLICATE_SKIPPED":
        console.print(f"daily run SKIPPED: {res.get('reason')}")
    elif "results" in res:
        console.print(f"daily catch-up: {res['status']} dates={res.get('dates')} remaining={res.get('remaining_days')}")
    else:
        console.print(f"daily run {res.get('run_id')}: status={res.get('status')} mode={res.get('mode')} data_version={res.get('data_version')}")
        for s in res.get("steps", []):
            console.print(f"  {s['step_no']:>2} {s['step_name']:<32} {s['status']:<24} {s.get('reason') or ''}")


@daily_app.command("status")
def daily_status_cmd(ctx: typer.Context, run_id: str | None = typer.Option(None, "--run-id"), date: str | None = typer.Option(None, "--date"), mode: str = typer.Option("forward", "--mode"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show daily run status and step states."""
    try:
        res = _daily_pipeline(ctx, mode).status(run_id=run_id, run_date=date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily status", exc)
        return
    _print_json(res) if as_json else console.print(res)


@daily_app.command("resume")
def daily_resume_cmd(ctx: typer.Context, run_id: str | None = typer.Option(None, "--run-id"), mode: str = typer.Option("forward", "--mode"), isolated_db: str | None = typer.Option(None, "--isolated-db"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Resume a waiting/interrupted daily run (re-executes only non-completed steps)."""
    from quantlab.operations.automation import run_daily_automation, run_with_lock
    from quantlab.paper.db import PaperStore
    from quantlab.paper.protocol import default_paper_store

    store = _state(ctx).store()
    try:
        ps = PaperStore(isolated_db) if isolated_db else default_paper_store(store)
        run = ps.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (run_id,)) if run_id else None
        if run is None and run_id is None:
            rows = ps.fetchall("SELECT * FROM daily_runs WHERE status NOT IN ('COMPLETED','COMPLETED_WITH_WARNINGS','NO_TRADING_DAY') ORDER BY run_date DESC LIMIT 1")
            run = rows[0] if rows else None
        if run is None:
            raise KeyError(f"run {run_id} not found")
        from quantlab.paper.scheduler import load_scheduler_config

        _tout_min = float(load_scheduler_config(store).get("timeout_minutes") or 0)
        res = run_with_lock(
            store,
            lambda: run_daily_automation(
                store, run_date=run["run_date"], mode=mode, isolated_db=isolated_db,
                auto_update=(mode == "forward"), post_run=True, auto_backup=True,
            ),
            trigger="cli_daily_resume", detail={"run_id": run["run_id"], "run_date": run["run_date"]},
            timeout_s=(_tout_min * 60.0 if _tout_min > 0 else None),
        )
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily resume", exc)
        return
    _print_json(res) if as_json else console.print(f"daily resume {res.get('run_id')}: status={res.get('status')}")


@daily_app.command("doctor")
def daily_doctor_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Pre-flight diagnostics: calendar, readiness, market time, paper DB, forward ledger, backups, scheduler."""
    from quantlab.operations.automation import daily_doctor

    try:
        res = daily_doctor(_state(ctx).store())
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily doctor", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"daily doctor: ok={res['ok']} expected={res['expected_trading_date']} checks={res['n_checks']} failed={res['n_failed']}")
        for c in res["checks"]:
            console.print(f"  [{'OK' if c['ok'] else c['severity']}] {c['check']}: {str(c['detail'])[:160]}")


@daily_app.command("audit")
def daily_audit_cmd(ctx: typer.Context, run_id: str | None = typer.Option(None, "--run-id"), mode: str = typer.Option("forward", "--mode"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Audit duplicate fills/fees, reconciliation and frozen cash for a run."""
    try:
        res = _daily_pipeline(ctx, mode).audit(run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily audit", exc)
        return
    _print_json(res) if as_json else console.print(f"daily audit: ok={res['ok']} issues={len(res['issues'])}")


@daily_app.command("report")
def daily_report_cmd(ctx: typer.Context, date: str = typer.Option("latest", "--date"), mode: str = typer.Option("forward", "--mode"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Write daily report (JSON/Markdown) and digest for a date (or latest marked day)."""
    from quantlab.paper.data import MarketData
    from quantlab.paper.digest import build_digest, digest_markdown
    from quantlab.paper.pipeline import build_daily_report, daily_report_markdown
    from quantlab.paper.protocol import default_paper_store
    from quantlab.paper.util import cst_now

    try:
        store = _state(ctx).store()
        ps = default_paper_store(store)
        data = MarketData(store)
        if date == "latest":
            rows = ps.fetchall("SELECT MAX(trading_date) AS d FROM nav_history")
            d = rows[0]["d"] if rows and rows[0]["d"] else cst_now().date().isoformat()
        else:
            d = dt.date.fromisoformat(date).isoformat()
        report = build_daily_report(ps, data, d, "FORWARD_PAPER" if mode == "forward" else "HISTORICAL_REPLAY")
        out_dir = Path(store.settings.artifacts_dir) / "paper" / "reports" / "daily"
        out_dir.mkdir(parents=True, exist_ok=True)
        jpath = out_dir / f"{d}_{mode}.json"
        mpath = out_dir / f"{d}_{mode}.md"
        jpath.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
        mpath.write_text(daily_report_markdown(report), encoding="utf-8")
        dig = build_digest(ps, data, d, mode="FORWARD_PAPER" if mode == "forward" else "HISTORICAL_REPLAY")
        dpath = out_dir / f"digest_{d}_{mode}.md"
        dpath.write_text(digest_markdown(dig), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily report", exc)
        return
    res = {"json": str(jpath), "markdown": str(mpath), "digest_markdown": str(dpath), "trading_date": d, "digest": dig}
    _print_json(res) if as_json else console.print(f"daily report {d}: {mpath}")


@daily_app.command("history")
def daily_history_cmd(ctx: typer.Context, limit: int = typer.Option(100, "--limit"), mode: str = typer.Option("forward", "--mode"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show daily run history."""
    try:
        rows = _daily_pipeline(ctx, mode).history(limit=limit)
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily history", exc)
        return
    _print_json(rows) if as_json else console.print(f"daily runs: {len(rows)}")


@daily_app.command("digest")
def daily_digest_cmd(ctx: typer.Context, date: str = typer.Option("auto", "--date"), mode: str = typer.Option("forward", "--mode"), output: Path | None = typer.Option(None, "--output"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Generate the 14-question daily digest (Markdown + JSON) from local paper artifacts."""
    from quantlab.paper.data import MarketData
    from quantlab.paper.digest import build_digest, digest_markdown
    from quantlab.paper.protocol import default_paper_store
    from quantlab.paper.util import cst_now

    try:
        store = _state(ctx).store()
        ps = default_paper_store(store)
        data = MarketData(store)
        if date == "auto":
            today = cst_now().date()
            d = data.prev_trading_day(today) if today not in set(data.calendar()) else today
            d_s = (d or today).isoformat()
        else:
            d_s = dt.date.fromisoformat(date).isoformat()
        dig = build_digest(ps, data, d_s, mode="FORWARD_PAPER" if mode == "forward" else "HISTORICAL_REPLAY")
        out_dir = Path(output) if output else Path(store.settings.artifacts_dir) / "paper" / "reports" / "digest"
        out_dir.mkdir(parents=True, exist_ok=True)
        jp = out_dir / f"daily_digest_{d_s}.json"
        mp = out_dir / f"daily_digest_{d_s}.md"
        jp.write_text(json.dumps(dig, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
        mp.write_text(digest_markdown(dig), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily digest", exc)
        return
    res = {"json": str(jp), "markdown": str(mp), "digest": dig}
    _print_json(res) if as_json else console.print(f"daily digest {d_s}: {mp}")


@forward_app.command("digest")
def forward_digest_cmd(ctx: typer.Context, output: Path | None = typer.Option(None, "--output"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Read-only forward ledger digest (14 questions; local Markdown + JSON)."""
    from quantlab.paper.digest import digest_markdown, forward_digest

    try:
        store = _state(ctx).store()
        fdb = Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"
        dig = forward_digest(fdb)
        out_dir = Path(output) if output else Path(store.settings.artifacts_dir) / "paper" / "reports" / "digest"
        out_dir.mkdir(parents=True, exist_ok=True)
        jp = out_dir / "forward_digest.json"
        mp = out_dir / "forward_digest.md"
        jp.write_text(json.dumps(dig, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
        mp.write_text(digest_markdown(dig) if dig.get("answers") else "# Forward Digest\n\nNo forward ledger found.\n", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _p35_error("forward digest", exc)
        return
    res = {"json": str(jp), "markdown": str(mp), "digest": dig}
    _print_json(res) if as_json else console.print(f"forward digest: {mp}")


@scheduler_app.command("status")
def scheduler_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Show scheduler config, lock, heartbeat, launchd plist status and recent runs."""
    from quantlab.paper.scheduler import scheduler_status

    try:
        res = scheduler_status(_state(ctx).store(), _paper_store(ctx))
    except Exception as exc:  # noqa: BLE001
        _p35_error("scheduler status", exc)
        return
    _print_json(res) if as_json else console.print(json.dumps(res, ensure_ascii=False, indent=2, default=str))


@scheduler_app.command("doctor")
def scheduler_doctor_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Run unattended-readiness checks (timezone, locks, data freshness, dirs, DB, disk)."""
    from quantlab.paper.scheduler import scheduler_doctor

    try:
        res = scheduler_doctor(_state(ctx).store(), _paper_store(ctx))
    except Exception as exc:  # noqa: BLE001
        _p35_error("scheduler doctor", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"scheduler doctor: ok={res['ok']} failed={res['n_failed']}/{res['n_checks']}")
        for c in res["checks"]:
            console.print(f"  [{'OK' if c['ok'] else c['severity']}] {c['check']} {c['detail']}")


@scheduler_app.command("install")
def scheduler_install_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show launchd plist (default dry-run; never installs without explicit authorization)."""
    from quantlab.paper.scheduler import install_scheduler

    try:
        res = install_scheduler(_state(ctx).store(), dry_run=dry_run, apply=not dry_run, label=label)
    except Exception as exc:  # noqa: BLE001
        _p35_error("scheduler install", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(res.get("plist_xml") or json.dumps(res, ensure_ascii=False, indent=2, default=str))


@scheduler_app.command("uninstall")
def scheduler_uninstall_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Uninstall launchd plist (default dry-run; requires explicit authorization)."""
    from quantlab.paper.scheduler import uninstall_scheduler

    try:
        res = uninstall_scheduler(_state(ctx).store(), dry_run=dry_run, apply=not dry_run, label=label)
    except Exception as exc:  # noqa: BLE001
        _p35_error("scheduler uninstall", exc)
        return
    _print_json(res) if as_json else console.print(json.dumps(res, ensure_ascii=False, indent=2, default=str))


@scheduler_app.command("log")
def scheduler_log_cmd(ctx: typer.Context, lines: int = typer.Option(100, "--lines"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Query scheduler log tail."""
    from quantlab.paper.scheduler import read_log_tail

    res = {"lines": read_log_tail(_state(ctx).store(), lines=lines)}
    _print_json(res) if as_json else console.print("\n".join(res["lines"]) or "(no scheduler log yet)")


@scheduler_app.command("example")
def scheduler_example_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Print manual cron example (owner-installed only)."""
    from quantlab.paper.scheduler import install_cron_example, launchd_plist, plist_xml

    store = _state(ctx).store()
    res = {"cron_example": install_cron_example(), "launchd_plist_xml": plist_xml(launchd_plist(store))}
    _print_json(res) if as_json else console.print(res["cron_example"] + "\n" + res["launchd_plist_xml"])


@scheduler_app.command("simulate")
def scheduler_simulate_cmd(ctx: typer.Context, keep_dir: bool = typer.Option(False, "--keep-dir"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Run the isolated 13-step scheduler acceptance simulation (synthetic TEST DATA only; never production)."""
    from quantlab.operations.scheduler_sim import simulate_scheduler_scenario, summarize

    try:
        res = simulate_scheduler_scenario(keep_dir=keep_dir)
    except Exception as exc:  # noqa: BLE001
        _p35_error("scheduler simulate", exc)
        return
    _print_json(res) if as_json else console.print(summarize(res))


@scheduler_app.command("gate")
def scheduler_gate_cmd(ctx: typer.Context, date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Evaluate the scheduler gate for now CST (trading day, close time, lock, same-day success)."""
    from quantlab.paper.scheduler import scheduler_should_run

    try:
        now = dt.datetime.combine(dt.date.fromisoformat(date), dt.time(16, 30), tzinfo=dt.timezone(dt.timedelta(hours=8))) if date else None
        res = scheduler_should_run(_state(ctx).store(), now=now, paper_store=_paper_store(ctx))
    except Exception as exc:  # noqa: BLE001
        _p35_error("scheduler gate", exc)
        return
    _print_json(res) if as_json else console.print(f"scheduler gate: {res['action']} should_run={res['should_run']} {res.get('reason')}")


@attribution_app.command("daily")
def attribution_daily_cmd(ctx: typer.Context, account: str = typer.Option(..., "--account"), date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Compute/store daily attribution for one account."""
    from quantlab.paper.attribution import compute_attribution
    from quantlab.paper.data import MarketData
    from quantlab.paper.util import cst_now

    try:
        store = _state(ctx).store()
        ps = _paper_store(ctx)
        data = MarketData(store)
        d = date or (ps.scalar("SELECT MAX(trading_date) FROM nav_history WHERE account_id=?", (account,)) or cst_now().date().isoformat())
        res = compute_attribution(ps, data, account, d, persist=True)
    except Exception as exc:  # noqa: BLE001
        _p35_error("attribution daily", exc)
        return
    _print_json(res) if as_json else console.print({k: v for k, v in res.items() if k in ("account_id", "trading_date", "actual_daily_pnl", "components", "reconciliation", "top_contributors", "top_detractors", "anomalies")})


@attribution_app.command("account")
def attribution_account_cmd(ctx: typer.Context, account: str = typer.Option(..., "--account"), date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show stored daily attribution history for an account."""
    from quantlab.paper.attribution import attribution_for_account

    try:
        rows = attribution_for_account(_paper_store(ctx), account, date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("attribution account", exc)
        return
    _print_json(rows) if as_json else console.print(f"attribution rows: {len(rows)}")


@attribution_app.command("position")
def attribution_position_cmd(ctx: typer.Context, account: str = typer.Option(..., "--account"), symbol: str = typer.Option(..., "--symbol"), date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show attribution contributions for one symbol."""
    from quantlab.paper.attribution import attribution_for_position

    try:
        rows = attribution_for_position(_paper_store(ctx), account, symbol, date)
    except Exception as exc:  # noqa: BLE001
        _p35_error("attribution position", exc)
        return
    _print_json(rows) if as_json else console.print(rows)


@dashboard_app.command("paper")
def dashboard_paper_cmd(
    ctx: typer.Context,
    mode: str = typer.Option("forward", "--mode"),
    replay_label: str | None = typer.Option(None, "--replay-label"),
    output: Path | None = typer.Option(None, "--output"),
    as_of: str | None = typer.Option(None, "--as-of"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate the Phase 7 offline paper dashboard (formal forward data or DEMO-tagged replay)."""
    from quantlab.paper.dashboard import generate_dashboard
    from quantlab.paper.db import PaperStore
    from quantlab.paper.protocol import default_paper_store

    try:
        store = _state(ctx).store()
        if mode == "replay":
            if not replay_label:
                raise ValueError("--replay-label required for replay dashboard")
            ps = PaperStore(Path(store.settings.artifacts_dir) / "paper" / "replay" / replay_label / "paper.sqlite")
            res = generate_dashboard(ps, store, mode="HISTORICAL_REPLAY", output_path=output, as_of=as_of)
        else:
            ps = default_paper_store(store)
            res = generate_dashboard(ps, store, mode="FORWARD_PAPER", output_path=output, as_of=as_of)
    except Exception as exc:  # noqa: BLE001
        _p35_error("dashboard paper", exc)
        return
    _print_json(res) if as_json else console.print(f"paper dashboard: {res['html']} ({res['n_accounts']} accounts, real_data={res['has_real_trading_data']})")


@daily_app.command("replay")
def daily_replay_cmd(
    ctx: typer.Context,
    start: str = typer.Option(..., "--start"),
    end: str = typer.Option(..., "--end"),
    label: str = typer.Option("replay", "--label"),
    broker_model: str = typer.Option("THEORETICAL_OPEN", "--broker-model"),
    no_signals: bool = typer.Option(False, "--no-signals"),
    compare: bool = typer.Option(False, "--compare"),
    strategy: str = typer.Option("low_amount_top30", "--strategy"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run isolated HISTORICAL_REPLAY (never touches forward ledger/production paper DB)."""
    from quantlab.paper.replay import compare_replay_with_engine, run_replay

    try:
        store = _state(ctx).store()
        res = run_replay(store, start=start, end=end, label=label, broker_model=broker_model, compute_signals=not no_signals)
        cmp_res = compare_replay_with_engine(store, res, strategy_id=strategy) if compare else None
    except Exception as exc:  # noqa: BLE001
        _p35_error("daily replay", exc)
        return
    out = {"summary": {k: v for k, v in res.items() if k != "days"}, "comparison": cmp_res.get("summary") if cmp_res else None}
    _print_json(out) if as_json else console.print(f"replay {label}: {res['n_trading_days']} days {res['start']}..{res['end']} statuses={res['day_status_counts']}")


# ------------------------------------------------------- Phase 7.1 parity CLI
parity_app = typer.Typer(help="Phase 7.1 execution parity framework (run/compare/explain/report; L1..L10).", no_args_is_help=True)
app.add_typer(parity_app, name="parity")


@parity_app.command("run")
def parity_run_cmd(
    ctx: typer.Context,
    experiment: str = typer.Option("A", "--experiment", help="A=fixed signals execution parity, B=fixed factor+universe construction, C=full end-to-end."),
    paper_db: str | None = typer.Option(None, "--paper-db", help="Paper SQLite DB (default: artifacts/paper/paper.sqlite)."),
    account: str = typer.Option("P001", "--account", help="Paper account id (experiment A/C)."),
    input_file: Path | None = typer.Option(None, "--input", help="Input JSON for experiment B (date -> factor_values/universe)."),
    top_n: int = typer.Option(3, "--top-n"),
    weight_mode: str = typer.Option("equal", "--weight-mode", help="equal | factor"),
    output: Path | None = typer.Option(None, "--output", help="Write parity result JSON."),
    save_levels: Path | None = typer.Option(None, "--save-levels", help="Write actual L1..L10 level map JSON."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run a parity experiment and produce a per-day L1..L10 divergence record."""
    from quantlab.operations.parity import (
        experiment_a,
        experiment_b,
        experiment_c,
        paper_levels,
        save_parity_result,
    )
    from quantlab.paper.data import MarketData
    from quantlab.paper.db import PaperStore
    from quantlab.paper.protocol import default_paper_store

    try:
        store = _state(ctx).store()
        exp = experiment.upper()
        if exp in ("A", "C"):
            ps = PaperStore(paper_db) if paper_db else default_paper_store(store)
            data = MarketData(store)
            if save_levels is not None:
                lv = paper_levels(ps, account, data=data)
                save_parity_result(lv, save_levels)
            res = experiment_a(ps, account, data) if exp == "A" else experiment_c(store, ps, account, data)
        elif exp == "B":
            if input_file is None:
                raise ValueError("experiment B requires --input JSON (date -> {factor_values, universe})")
            days = json.loads(Path(input_file).read_text(encoding="utf-8"))
            res = experiment_b(days, top_n=top_n, weight_mode=weight_mode)
        else:
            raise ValueError(f"unknown experiment {experiment!r}; expected A|B|C")
        if output is not None:
            save_parity_result(res, output)
    except Exception as exc:  # noqa: BLE001
        _p35_error("parity run", exc)
        return
    if as_json:
        _print_json({k: res[k] for k in ("overall_identical", "dates_compared", "n_days_identical", "n_days_divergent", "parity_ratio", "first_divergence_date", "first_divergence_stage", "root_cause_counts")})
    else:
        console.print(f"parity {experiment}: identical={res['overall_identical']} days={res['dates_compared']} divergent={res['n_days_divergent']} first={res['first_divergence_date']}:{res['first_divergence_stage']} ratio={res['parity_ratio']:.4f}")


@parity_app.command("compare")
def parity_compare_cmd(
    ctx: typer.Context,
    left: Path = typer.Option(..., "--left", help="Expected side level JSON (date -> L1..L10 levels)."),
    right: Path = typer.Option(..., "--right", help="Actual side level JSON."),
    output: Path | None = typer.Option(None, "--output"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compare two per-day L1..L10 level maps."""
    from quantlab.operations.parity import compare_snapshot_files, save_parity_result

    try:
        res = compare_snapshot_files(left, right)
        if output is not None:
            save_parity_result(res, output)
    except Exception as exc:  # noqa: BLE001
        _p35_error("parity compare", exc)
        return
    if as_json:
        _print_json({k: res[k] for k in ("overall_identical", "dates_compared", "n_days_divergent", "first_divergence_date", "first_divergence_stage", "root_cause_counts")})
    else:
        console.print(f"parity compare: identical={res['overall_identical']} days={res['dates_compared']} first={res['first_divergence_date']}:{res['first_divergence_stage']}")


@parity_app.command("explain")
def parity_explain_cmd(
    ctx: typer.Context,
    result: Path = typer.Option(..., "--result", help="Parity result JSON."),
    date: str | None = typer.Option(None, "--date"),
    stage: str | None = typer.Option(None, "--stage"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Explain divergence rows with stage-level root causes and downstream impact."""
    from quantlab.operations.parity import explain_parity

    try:
        data = json.loads(Path(result).read_text(encoding="utf-8"))
        out = explain_parity(data, date=date, stage=stage)
    except Exception as exc:  # noqa: BLE001
        _p35_error("parity explain", exc)
        return
    if as_json:
        _print_json(out)
    else:
        console.print(f"parity explain: overall_identical={out['overall_identical']} first={out['first_divergence_date']}:{out['first_divergence_stage']} rows={len(out['rows'])}")
        for r in out["rows"][:10]:
            console.print(f"  {r['date']} {r.get('first_divergence_stage')} {r.get('root_cause_category')} affected={r.get('affected_symbols')} downstream={r.get('downstream_impact')}")


@parity_app.command("report")
def parity_report_cmd(
    ctx: typer.Context,
    result: Path = typer.Option(..., "--result", help="Parity result JSON."),
    out_dir: Path | None = typer.Option(None, "--out-dir"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Write JSON + Markdown parity report from a parity result."""
    from quantlab.operations.parity import write_parity_report

    try:
        store = _state(ctx).store()
        data = json.loads(Path(result).read_text(encoding="utf-8"))
        out = write_parity_report(data, out_dir or (Path(store.settings.artifacts_dir) / "parity" / "report"))
    except Exception as exc:  # noqa: BLE001
        _p35_error("parity report", exc)
        return
    _print_json(out) if as_json else console.print(f"parity report: {out['markdown']}")


# ------------------------------------------------------- Phase 7.1 prediction publisher CLI
prediction_app = typer.Typer(help="Phase 7.1 unified prediction publisher audit (audit/list/verify/lineage).", no_args_is_help=True)
app.add_typer(prediction_app, name="prediction")


def _prediction_context(ctx: typer.Context, paper_db: str | None = None):
    from quantlab.paper.db import PaperStore

    store = _state(ctx).store()
    if paper_db:
        p = Path(paper_db)
        ps = PaperStore(p, read_only=True) if p.exists() else PaperStore(p)
    else:
        from quantlab.paper.protocol import paper_root

        p = paper_root(store) / "paper.sqlite"
        ps = PaperStore(p, read_only=True) if p.exists() else PaperStore(p)
    return store, ps


@prediction_app.command("audit")
def prediction_audit_cmd(ctx: typer.Context, paper_db: str | None = typer.Option(None, "--paper-db"), write: bool = typer.Option(False, "--write"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Audit forward + paper predictions with conservative proof grades (no retrospective upgrades)."""
    from quantlab.operations.publisher import audit_predictions, write_prediction_audit

    try:
        store, ps = _prediction_context(ctx, paper_db)
        res = audit_predictions(store, paper_store=ps)
        paths = write_prediction_audit(store, res) if write else None
    except Exception as exc:  # noqa: BLE001
        _p35_error("prediction audit", exc)
        return
    out = dict(res)
    if paths:
        out["report_paths"] = paths
    if as_json:
        _print_json(out)
    else:
        console.print(f"prediction audit: records={res['n_records']} grades={res['counts_by_grade']} accepted_true={res['n_true_prospective_accepted']}")


@prediction_app.command("list")
def prediction_list_cmd(ctx: typer.Context, ledger: str | None = typer.Option(None, "--ledger"), grade: str | None = typer.Option(None, "--grade"), paper_db: str | None = typer.Option(None, "--paper-db"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List predictions with proof grade and classification."""
    from quantlab.operations.publisher import list_predictions

    try:
        store, ps = _prediction_context(ctx, paper_db)
        rows = list_predictions(store, ledger=ledger, grade=grade, paper_store=ps)
    except Exception as exc:  # noqa: BLE001
        _p35_error("prediction list", exc)
        return
    if as_json:
        _print_json(rows)
    else:
        console.print(f"predictions: {len(rows)}")
        for e in rows[:50]:
            console.print(f"  {e['ledger']} {e['prediction_id']} {e['strategy_id']} target={e['target_execution_date']} grade={e['proof_grade']} classification={e['classification']}")


@prediction_app.command("verify")
def prediction_verify_cmd(ctx: typer.Context, prediction_id: str = typer.Option(..., "--id"), paper_db: str | None = typer.Option(None, "--paper-db"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Verify content hash, payload file, DB row and publication confirmation for one prediction."""
    from quantlab.operations.publisher import verify_prediction

    try:
        store, ps = _prediction_context(ctx, paper_db)
        res = verify_prediction(store, prediction_id, paper_store=ps)
    except Exception as exc:  # noqa: BLE001
        _p35_error("prediction verify", exc)
        return
    _print_json(res) if as_json else console.print(f"prediction verify {prediction_id}: found={res['found']} verified={res['verified']} checks={len(res['checks'])}")


@prediction_app.command("lineage")
def prediction_lineage_cmd(ctx: typer.Context, prediction_id: str = typer.Option(..., "--id"), paper_db: str | None = typer.Option(None, "--paper-db"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show lineage chain from forward observation/publication to paper prediction/orders/trades."""
    from quantlab.operations.publisher import prediction_lineage

    try:
        store, ps = _prediction_context(ctx, paper_db)
        res = prediction_lineage(store, prediction_id, paper_store=ps)
    except Exception as exc:  # noqa: BLE001
        _p35_error("prediction lineage", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"lineage {prediction_id}: found={res['found']} steps={[c['step'] for c in res['chain']]}")


# ------------------------------------------------------- Phase 7.1 observability CLI
health_app = typer.Typer(help="Phase 7.1 system health (all|data|forward|paper|scheduler|account).", no_args_is_help=True)
logs_app = typer.Typer(help="Phase 7.1 structured JSON logs (list/show/errors).", no_args_is_help=True)
trace_app = typer.Typer(help="Phase 7.1 trace_id timeline across daily run steps.", no_args_is_help=True)
app.add_typer(health_app, name="health")
app.add_typer(logs_app, name="logs")
app.add_typer(trace_app, name="trace")


def _health_emit(ctx: typer.Context, section: str, deep_reconcile: bool, exporter: str, as_json: bool) -> None:
    from quantlab.operations.health import collect_health, get_metrics_exporter, render_health_text

    try:
        store = _state(ctx).store()
        snap = collect_health(store, section, deep_reconcile=deep_reconcile)
        exported = get_metrics_exporter(exporter).export(snap)
    except Exception as exc:  # noqa: BLE001
        _p35_error("health", exc)
        return
    if as_json:
        _print_json(snap)
    else:
        console.print(render_health_text(snap))
    if exported and not as_json:
        typer.echo(exported)


@health_app.command("all")
def health_all_cmd(ctx: typer.Context, deep_reconcile: bool = typer.Option(False, "--deep-reconcile"), exporter: str = typer.Option("null", "--exporter"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Health snapshot for all sections."""
    _health_emit(ctx, "all", deep_reconcile, exporter, as_json)


@health_app.command("data")
def health_data_cmd(ctx: typer.Context, deep_reconcile: bool = typer.Option(False, "--deep-reconcile"), exporter: str = typer.Option("null", "--exporter"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Data readiness/freshness health."""
    _health_emit(ctx, "data", deep_reconcile, exporter, as_json)


@health_app.command("forward")
def health_forward_cmd(ctx: typer.Context, deep_reconcile: bool = typer.Option(False, "--deep-reconcile"), exporter: str = typer.Option("null", "--exporter"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Forward ledger health."""
    _health_emit(ctx, "forward", deep_reconcile, exporter, as_json)


@health_app.command("paper")
def health_paper_cmd(ctx: typer.Context, deep_reconcile: bool = typer.Option(False, "--deep-reconcile"), exporter: str = typer.Option("null", "--exporter"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Paper trading DB health."""
    _health_emit(ctx, "paper", deep_reconcile, exporter, as_json)


@health_app.command("scheduler")
def health_scheduler_cmd(ctx: typer.Context, deep_reconcile: bool = typer.Option(False, "--deep-reconcile"), exporter: str = typer.Option("null", "--exporter"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Scheduler gate/lock/heartbeat health."""
    _health_emit(ctx, "scheduler", deep_reconcile, exporter, as_json)


@health_app.command("account")
def health_account_cmd(ctx: typer.Context, deep_reconcile: bool = typer.Option(False, "--deep-reconcile"), exporter: str = typer.Option("null", "--exporter"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Account status health."""
    _health_emit(ctx, "account", deep_reconcile, exporter, as_json)


@logs_app.command("list")
def logs_list_cmd(
    ctx: typer.Context,
    limit: int = typer.Option(200, "--limit"),
    level: str | None = typer.Option(None, "--level"),
    trace_id: str | None = typer.Option(None, "--trace-id"),
    component: str | None = typer.Option(None, "--component"),
    event: str | None = typer.Option(None, "--event"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List structured JSON log entries."""
    from quantlab.operations.logs import read_logs

    try:
        entries = read_logs(_state(ctx).store(), limit=limit, level=level, trace_id=trace_id, component=component, event=event)
    except Exception as exc:  # noqa: BLE001
        _p35_error("logs list", exc)
        return
    if as_json:
        _print_json(entries)
    else:
        console.print(f"log entries: {len(entries)}")
        for e in entries[-30:]:
            console.print(f"  {e.get('ts')} {e.get('level')} {e.get('component')} {e.get('event')} trace={e.get('trace_id')} stage={e.get('stage')}")


@logs_app.command("show")
def logs_show_cmd(ctx: typer.Context, trace_id: str | None = typer.Option(None, "--trace-id"), limit: int = typer.Option(100, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show log entries (or one trace timeline)."""
    from quantlab.operations.logs import read_logs, trace_timeline

    try:
        store = _state(ctx).store()
        if trace_id:
            res = trace_timeline(store, trace_id)
        else:
            res = {"schema": "quantlab.log_entries.v1", "entries": read_logs(store, limit=limit)}
    except Exception as exc:  # noqa: BLE001
        _p35_error("logs show", exc)
        return
    if as_json:
        _print_json(res)
    else:
        for e in res.get("entries", [])[-limit:]:
            console.print(json.dumps(e, ensure_ascii=False, sort_keys=True, default=str))


@logs_app.command("errors")
def logs_errors_cmd(ctx: typer.Context, limit: int = typer.Option(100, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show ERROR log entries."""
    from quantlab.operations.logs import read_logs

    try:
        entries = read_logs(_state(ctx).store(), limit=limit, errors_only=True)
    except Exception as exc:  # noqa: BLE001
        _p35_error("logs errors", exc)
        return
    if as_json:
        _print_json(entries)
    else:
        console.print(f"error log entries: {len(entries)}")
        for e in entries:
            console.print(f"  {e.get('ts')} {e.get('component')} {e.get('event')} trace={e.get('trace_id')}: {e.get('error') or e.get('reason') or ''}")


@trace_app.command("show")
def trace_show_cmd(ctx: typer.Context, trace_id: str | None = typer.Option(None, "--trace-id"), limit: int = typer.Option(1000, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show the trace timeline (Daily Run -> Data Update -> Signal -> Prediction -> Order -> Trade -> Settlement -> Account -> Report)."""
    from quantlab.operations.logs import read_logs, trace_timeline

    try:
        store = _state(ctx).store()
        tid = trace_id
        if not tid:
            entries = read_logs(store, limit=0)
            tids = [e.get("trace_id") for e in entries if e.get("trace_id")]
            tid = tids[-1] if tids else None
        if not tid:
            res = {"schema": "quantlab.trace_timeline.v1", "trace_id": None, "n_entries": 0, "entries": [], "stages_seen": [], "by_stage": {}}
        else:
            res = trace_timeline(store, tid, limit=limit)
    except Exception as exc:  # noqa: BLE001
        _p35_error("trace show", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"trace {res.get('trace_id')}: entries={res.get('n_entries')} stages={res.get('stages_seen')}")
        for e in res.get("entries", [])[:limit]:
            console.print(f"  {e.get('ts')} {e.get('level')} {e.get('component')}/{e.get('event')} stage={e.get('stage')} status={e.get('status')} step={e.get('step_no')}")


# ------------------------------------------------------- Phase 7.1 runtime export CLI
runtime_app = typer.Typer(help="Phase 7.1 sanitized runtime export (export/verify/summary/diff); read-only on sources.", no_args_is_help=True)
app.add_typer(runtime_app, name="runtime")


def _runtime_store_readonly(ctx: typer.Context):
    """Construct a DataStore WITHOUT init() so production metadata/views are never written."""
    from quantlab.storage.store import DataStore

    return DataStore(_state(ctx).settings)


@runtime_app.command("export")
def runtime_export_cmd(
    ctx: typer.Context,
    out_dir: Path = typer.Option(Path("docs/runtime"), "--out-dir"),
    layer: str | None = typer.Option(None, "--layer", help="FORWARD_PAPER | HISTORICAL_REPLAY | SYNTHETIC_TEST (auto-inferred if omitted; conflicts refused)."),
    paper_db: Path | None = typer.Option(None, "--paper-db"),
    forward_db: Path | None = typer.Option(None, "--forward-db"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Write sanitized runtime previews (allowlist fields only) into docs/runtime."""
    from quantlab.operations.runtime_export import export_runtime

    try:
        store = _runtime_store_readonly(ctx)
        res = export_runtime(store, out_dir=out_dir, layer=layer, paper_db=paper_db, forward_db=forward_db)
    except Exception as exc:  # noqa: BLE001
        _p35_error("runtime export", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"runtime export: layer={res['layer']} items={res['n_items']} files={len(res['files'])} total_bytes={res['total_bytes']} -> {res['out_dir']}")


@runtime_app.command("verify")
def runtime_verify_cmd(ctx: typer.Context, dir: Path = typer.Option(Path("docs/runtime"), "--dir"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Verify sanitized export has required files/items and no banned content or oversized files."""
    from quantlab.operations.runtime_export import verify_runtime_export

    try:
        res = verify_runtime_export(dir)
    except Exception as exc:  # noqa: BLE001
        _p35_error("runtime verify", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"runtime verify: ok={res['ok']} files={len(res['files'])} bytes={res['total_bytes']} banned_hits={res['n_banned_hits']} issues={res['issues']}")


@runtime_app.command("summary")
def runtime_summary_cmd(ctx: typer.Context, dir: Path = typer.Option(Path("docs/runtime"), "--dir"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Print the sanitized runtime summary."""
    from quantlab.operations.runtime_export import summary_runtime_export

    try:
        res = summary_runtime_export(dir)
    except Exception as exc:  # noqa: BLE001
        _p35_error("runtime summary", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"runtime summary: available={res.get('available')} layer={res.get('layer')} health={res.get('health_overall')} trading_day={res.get('trading_day')}")


@runtime_app.command("diff")
def runtime_diff_cmd(
    ctx: typer.Context,
    left: Path = typer.Option(..., "--left"),
    right: Path = typer.Option(..., "--right"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Diff two sanitized runtime export directories/files."""
    from quantlab.operations.runtime_export import diff_runtime_exports

    try:
        res = diff_runtime_exports(left, right)
    except Exception as exc:  # noqa: BLE001
        _p35_error("runtime diff", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"runtime diff: identical={res['identical']} changed_items={res['n_item_changes']}")


# ------------------------------------------------------- Phase 7.1 backup CLI
backup_app = typer.Typer(help="Phase 7.1 backup & recovery (create/list/verify/restore/status); never deletes historical backups.", no_args_is_help=True)
app.add_typer(backup_app, name="backup")


def _backup_store_readonly(ctx: typer.Context):
    from quantlab.storage.store import DataStore

    return DataStore(_state(ctx).settings)


def _resolve_backup_path(store, backup_id: str | None, path: Path | None) -> Path:
    from quantlab.operations.backup import backup_root

    if path is not None:
        return path
    if not backup_id:
        raise ValueError("provide --backup-id or --path")
    return backup_root(store) / backup_id


@backup_app.command("create")
def backup_create_cmd(ctx: typer.Context, label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Create a consistent snapshot backup with manifest, hashes and integrity checks."""
    from quantlab.operations.backup import create_backup

    try:
        res = create_backup(_backup_store_readonly(ctx), label=label)
    except Exception as exc:  # noqa: BLE001
        _p35_error("backup create", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"backup create: {res['backup_id']} status={res['status']} files={res['n_files']} verified={res['verification']['ok']}")


@backup_app.command("list")
def backup_list_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """List backups with retention/space report (never deletes)."""
    from quantlab.operations.backup import list_backups

    try:
        res = list_backups(_backup_store_readonly(ctx))
    except Exception as exc:  # noqa: BLE001
        _p35_error("backup list", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"backups: {res['n_backups']} total_bytes={res['space']['total_backup_bytes']} disk_free={res['space']['disk_free_bytes']}")
        for b in res["backups"]:
            console.print(f"  {b['backup_id']} created={b['created_at']} bytes={b['bytes']} data_version={b['data_version']}")


@backup_app.command("verify")
def backup_verify_cmd(ctx: typer.Context, backup_id: str | None = typer.Option(None, "--backup-id"), path: Path | None = typer.Option(None, "--path"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Verify manifest hashes, SQLite integrity and recovery readiness."""
    from quantlab.operations.backup import verify_backup

    try:
        store = _backup_store_readonly(ctx)
        bdir = _resolve_backup_path(store, backup_id, path)
        res = verify_backup(bdir)
    except Exception as exc:  # noqa: BLE001
        _p35_error("backup verify", exc)
        return
    if as_json:
        _print_json(res)
    else:
        console.print(f"backup verify {res.get('backup_id')}: ok={res['ok']} issues={res['issues']}")


@backup_app.command("restore")
def backup_restore_cmd(
    ctx: typer.Context,
    backup_id: str | None = typer.Option(None, "--backup-id"),
    path: Path | None = typer.Option(None, "--path"),
    dry_run: bool = typer.Option(True, "--dry-run/--apply"),
    to: Path | None = typer.Option(None, "--to", help="Isolated target directory for restore drill (never production)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Restore plan (--dry-run default) or isolated restore drill (--apply --to DIR)."""
    from quantlab.operations.backup import restore_dry_run, restore_to_isolated

    try:
        store = _backup_store_readonly(ctx)
        bdir = _resolve_backup_path(store, backup_id, path)
        if dry_run or to is None:
            res = restore_dry_run(store, bdir)
        else:
            res = restore_to_isolated(bdir, to, production_artifacts_dir=store.settings.artifacts_dir)
    except Exception as exc:  # noqa: BLE001
        _p35_error("backup restore", exc)
        return
    if as_json:
        _print_json(res)
    else:
        if "verification" in res and "dry_run" in res:
            console.print(f"backup restore dry-run: backup={res.get('backup_id')} verified={res['verification']['ok']} estimated_bytes={res['estimated_bytes']}")
        else:
            console.print(f"backup restore drill: ok={res['drill']['ok']} target={res['target_root']}")


@backup_app.command("status")
def backup_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Latest backup status, verification and space/retention summary."""
    from quantlab.operations.backup import backup_status

    try:
        res = backup_status(_backup_store_readonly(ctx))
    except Exception as exc:  # noqa: BLE001
        _p35_error("backup status", exc)
        return
    if as_json:
        _print_json(res)
    else:
        lb = res.get("latest_backup") or {}
        console.print(f"backup status: backups={res['n_backups']} latest={lb.get('backup_id')} verified={(res.get('latest_verification') or {}).get('ok')}")


# ----------------------------------------------------------------- Phase 8 web workspace

web_app = typer.Typer(
    help="Read-only QuantLab web workspace (FastAPI API + React UI). Default http://127.0.0.1:8787.",
    invoke_without_command=True,
    no_args_is_help=False,
)
app.add_typer(web_app, name="web")


def _web_config(ctx: typer.Context, *, mode: str | None, replay_window: str, frontend_dir: Path | None):
    from quantlab.web.config import WebConfig

    state = _state(ctx)
    resolved_mode = (mode or "FORWARD_PAPER").strip().upper()
    if resolved_mode not in ("FORWARD_PAPER", "HISTORICAL_REPLAY", "DEMO"):
        raise typer.BadParameter("--mode must be FORWARD_PAPER, HISTORICAL_REPLAY or DEMO")
    rw = replay_window.strip().lower()
    if rw not in ("60d", "250d"):
        raise typer.BadParameter("--replay-window must be 60d or 250d")
    return WebConfig(settings=state.settings, default_mode=resolved_mode, replay_window=rw, frontend_dir=frontend_dir)


@web_app.callback()
def web_serve(
    ctx: typer.Context,
    port: int = typer.Option(8787, "--port", min=1, max=65535, help="Port to bind on 127.0.0.1."),
    dev: bool = typer.Option(False, "--dev", help="Development mode: allow Vite dev origin and backend auto-reload."),
    demo: bool = typer.Option(False, "--demo", help="Start in isolated synthetic DEMO mode (clearly labelled DEMO)."),
    mode: str | None = typer.Option(None, "--mode", help="Default data mode: FORWARD_PAPER | HISTORICAL_REPLAY | DEMO."),
    replay_window: str = typer.Option("60d", "--replay-window", help="HISTORICAL_REPLAY window: 60d | 250d."),
    frontend_dir: Path | None = typer.Option(None, "--frontend-dir", help="Built frontend directory (default: web/dist)."),
) -> None:
    """Start the read-only web workspace server on 127.0.0.1."""
    if ctx.invoked_subcommand is not None:
        return
    import os

    import uvicorn

    state = _state(ctx)
    resolved_mode = "DEMO" if demo else (mode or "FORWARD_PAPER").strip().upper()
    cfg = _web_config(ctx, mode=resolved_mode, replay_window=replay_window, frontend_dir=frontend_dir)
    os.environ["QUANTLAB_DATA_DIR"] = str(state.settings.data_dir)
    os.environ["QUANTLAB_ARTIFACTS_DIR"] = str(state.settings.artifacts_dir)
    os.environ["QUANTLAB_WEB_MODE"] = resolved_mode
    os.environ["QUANTLAB_WEB_REPLAY_WINDOW"] = cfg.replay_window
    if frontend_dir is not None:
        os.environ["QUANTLAB_WEB_FRONTEND_DIR"] = str(frontend_dir)
    if dev:
        os.environ["QUANTLAB_WEB_AUTO_APP"] = "1"
        os.environ["QUANTLAB_WEB_DEV_ORIGINS"] = "http://127.0.0.1:5173,http://localhost:5173"
        console.print(f"QuantLab web (dev, mode={resolved_mode}) -> http://127.0.0.1:{port}  (Vite dev: cd web && npm run dev)")
        uvicorn.run("quantlab.web.app:app", host="127.0.0.1", port=port, reload=True, log_level="info")
        return
    from quantlab.web.app import create_app

    application = create_app(cfg)
    console.print(f"QuantLab web ({resolved_mode}, read-only) -> http://127.0.0.1:{port}")
    uvicorn.run(application, host="127.0.0.1", port=port, log_level="info")


@web_app.command("doctor")
def web_doctor(
    ctx: typer.Context,
    demo: bool = typer.Option(False, "--demo"),
    mode: str | None = typer.Option(None, "--mode"),
    replay_window: str = typer.Option("60d", "--replay-window"),
    frontend_dir: Path | None = typer.Option(None, "--frontend-dir"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Check data sources, read-only SQLite, replay availability and frontend build."""
    from quantlab.web.doctor import run_doctor

    resolved_mode = "DEMO" if demo else (mode or "FORWARD_PAPER").strip().upper()
    cfg = _web_config(ctx, mode=resolved_mode, replay_window=replay_window, frontend_dir=frontend_dir)
    res = run_doctor(cfg)
    if as_json:
        _print_json(res)
        if not res["ok"]:
            raise typer.Exit(code=1)
        return
    console.print(f"web doctor: ok={res['ok']} checks={res['n_checks']} errors={res['n_errors']} warnings={res['n_warnings']} mode={res['default_mode']}")
    for c in res["checks"]:
        mark = "OK" if c["ok"] else c["severity"].upper()
        detail = c.get("detail")
        summary = ""
        if isinstance(detail, dict):
            summary = ", ".join(f"{k}={v}" for k, v in detail.items() if k in ("uri_mode", "wal_bytes", "accounts", "observations", "latest", "launchd_plist_installed", "files", "host"))
        console.print(f"  [{mark}] {c['check']} {summary}")
    if not res["ok"]:
        raise typer.Exit(code=1)


# ----------------------------------------------------------------- Phase 8.3 agent / jobs CLI


agent_app = typer.Typer(help="Phase 8.3 agent runtime discovery/health (Claude Code, Codex CLI, Mock).", no_args_is_help=True)
app.add_typer(agent_app, name="agent")
jobs_app = typer.Typer(help="Phase 8.3 Job Center (list/status).", no_args_is_help=True)
app.add_typer(jobs_app, name="jobs")


def _runtime_dir_for(state: Any) -> Path:
    from quantlab.web.config import WebConfig

    cfg = WebConfig(settings=state.settings)
    return Path(cfg.runtime_dir) if cfg.runtime_dir else (Path(state.settings.artifacts_dir) / "web_agent")


@agent_app.command("doctor")
def agent_doctor_cmd(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json"),
    require_real: bool = typer.Option(False, "--require-real", help="Exit non-zero if neither Claude Code nor Codex CLI is available."),
) -> None:
    """Discover local agent runtimes, versions, capabilities and sandbox policy."""
    from quantlab.assistant.runtime import RuntimeManager

    state = _state(ctx)
    rm = RuntimeManager(_runtime_dir_for(state) / "sandbox")
    health = rm.health()
    discover = rm.discover()
    real_available = [r["runtime_id"] for r in health["runtimes"] if r["runtime_id"] in ("claude_code", "codex_cli") and r["available"]]
    out = {
        "ok": bool(real_available) or not require_real,
        "real_runtimes_available": real_available,
        "runtimes": discover,
        "health": health,
        "mock_policy": "mock is DEMO/tests only; never a silent fallback",
        "permissions_note": "CLI adapters never use --dangerously-skip-permissions / bypass flags; tools are whitelisted server-side.",
        "runtime_dir": str(_runtime_dir_for(state)),
    }
    if as_json:
        _print_json(out)
    else:
        console.print(f"agent doctor: real_available={real_available} active_processes={health['active_processes']}")
        for r in discover:
            console.print(f"  [{ 'AVAILABLE' if r['available'] else 'UNAVAILABLE' }] {r['runtime_id']} {r.get('version') or ''} — {r.get('reason') or r.get('capabilities', {}).get('tool_isolation', '')}")
        console.print(f"  mock_policy: {out['mock_policy']}")
    if require_real and not real_available:
        raise typer.Exit(code=1)


@jobs_app.command("list")
def jobs_list_cmd(
    ctx: typer.Context,
    status: str | None = typer.Option(None, "--status"),
    job_type: str | None = typer.Option(None, "--job-type"),
    limit: int = typer.Option(30, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List persisted Job Center jobs."""
    from quantlab.assistant.jobs import JobManager
    from quantlab.assistant.store import AssistantStore

    state = _state(ctx)
    rdir = _runtime_dir_for(state)
    store = AssistantStore(rdir / "assistant.sqlite")
    jm = JobManager(store, rdir, state.settings)
    res = jm.list_jobs(status=status, job_type=job_type, limit=limit)
    if as_json:
        _print_json(res)
        return
    console.print(f"jobs: {res['total']} total; waiting_for_user={res['waiting_for_user_count']}; counts={res['counts']}")
    for j in res["items"]:
        console.print(f"  {j['job_id']} [{j['job_type']}] {j['status']} progress={round((j['progress'] or 0) * 100)}% step={j.get('current_step')} title={j.get('title')}")


@jobs_app.command("status")
def jobs_status_cmd(
    ctx: typer.Context,
    job_id: str | None = typer.Argument(None),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show Job Center summary or one job's status/detail."""
    from quantlab.assistant.jobs import JobManager
    from quantlab.assistant.store import AssistantStore

    state = _state(ctx)
    rdir = _runtime_dir_for(state)
    store = AssistantStore(rdir / "assistant.sqlite")
    jm = JobManager(store, rdir, state.settings)
    if job_id:
        job = jm.job_detail(job_id)
        if job is None:
            if as_json:
                _print_json({"ok": False, "error": f"job {job_id} not found"})
            else:
                console.print(f"job {job_id} not found")
            raise typer.Exit(code=1)
        if as_json:
            _print_json(job)
        else:
            console.print(f"{job['job_id']} [{job['job_type']}] {job['status']} progress={round((job['progress'] or 0) * 100)}% step={job.get('current_step')} elapsed={job.get('elapsed_s')}s")
            if job.get("error_code"):
                console.print(f"  error: {job['error_code']} {job.get('error_message')}")
            for a in job.get("artifacts") or []:
                console.print(f"  artifact: {a['name']} ({a['kind']}, {a.get('size_bytes')} bytes)")
        return
    res = jm.list_jobs(limit=20)
    out = {"total": res["total"], "counts": res["counts"], "waiting_for_user": res["waiting_for_user"], "jobs": res["items"]}
    if as_json:
        _print_json(out)
    else:
        console.print(f"jobs status: total={out['total']} counts={out['counts']} waiting_for_user={len(out['waiting_for_user'])}")
        for j in out["jobs"][:10]:
            console.print(f"  {j['job_id']} [{j['job_type']}] {j['status']} {round((j['progress'] or 0) * 100)}% {j.get('current_step') or ''}")




# ------------------------------------------------------- Phase 8.3.1 paper integrity CLI
def _paper_ro_store(ctx: typer.Context, paper_db: Path | None = None):
    from quantlab.paper.db import PaperStore

    if paper_db is not None:
        p = Path(paper_db)
        if not p.exists():
            raise FileNotFoundError(f"paper DB not found: {p}")
        return PaperStore(p, read_only=True)
    store = _state(ctx).store()
    p = Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite"
    if not p.exists():
        raise FileNotFoundError(f"paper DB not found: {p}")
    return PaperStore(p, read_only=True)


def _paper_data(ctx: typer.Context):
    from quantlab.paper.data import MarketData

    return MarketData(_state(ctx).store())


def _latest_paper_date(ps: Any) -> str | None:
    for table, col in (("nav_history", "trading_date"), ("trades", "trading_date")):
        try:
            r = ps.fetchone(f"SELECT MAX({col}) d FROM {table}")
            if r and r["d"]:
                return str(r["d"])[:10]
        except Exception:  # noqa: BLE001
            continue
    return None


def _benchmark_markdown(res: dict[str, Any]) -> str:
    from quantlab.paper.benchmark import EXCESS_FORMULAS

    lines = [f"# Paper Benchmark Check — {res.get('trading_date')}", "", f"- schema: `{res.get('schema')}`", f"- previous trading day: {res.get('previous_trading_day')}", f"- summary: {res.get('summary')}", ""]
    lines.append("## Benchmark accounts")
    lines.append("| Account | Strategy | Interval | Status | Matched return | Standard daily (close-to-close) | Reason |")
    lines.append("|---|---|---|---|---:|---:|---|")
    for r in res.get("accounts", []):
        b = r.get("benchmark") or {}
        if r.get("account_type") != "PAPER":
            lines.append(f"| {r.get('account_id')} | {r.get('strategy_id')} | {b.get('interval')} | {b.get('status')} | {b.get('matched_interval_return')} | {b.get('standard_daily_return')} | {b.get('reason') or ''} |")
    lines.append("")
    lines.append("## Paper accounts (matched benchmark / excess)")
    lines.append("| Account | Strategy | Absolute | Benchmark | Interval | Arith excess | Geometric relative | Status | Stored placeholder |")
    lines.append("|---|---|---:|---:|---|---:|---:|---|---|")
    for r in res.get("accounts", []):
        if r.get("account_type") != "PAPER":
            continue
        b = r.get("benchmark") or {}
        e = r.get("excess") or {}
        lines.append(f"| {r.get('account_id')} | {r.get('strategy_id')} | {r.get('absolute_return')} | {b.get('matched_interval_return')} | {b.get('interval')} | {e.get('arithmetic_excess_return')} | {e.get('geometric_relative_return')} | {b.get('status')} | {r.get('stored_benchmark_nav_is_placeholder')} |")
    lines.append("")
    lines.append("## Formulas")
    for k, v in EXCESS_FORMULAS.items():
        lines.append(f"- **{k}**: {v}")
    return "\n".join(lines).rstrip() + "\n"


def _execution_markdown(res: dict[str, Any]) -> str:
    s = res.get("summary") or {}
    f = s.get("fee_totals") or {}
    lines = [f"# Paper Execution Audit — {res.get('trading_date')}", "", f"- schema: `{res.get('schema')}`", f"- status: **{s.get('status')}**", f"- orders={s.get('n_orders')} trades={s.get('n_trades')} buys={s.get('n_buy')} sells={s.get('n_sell')}", ""]
    lines.append("## Checks")
    for k in ("n_above_day_high_effective", "n_above_day_high_execution", "n_below_day_low_effective", "n_high_equals_open", "n_issue_rows", "n_fee_mismatch", "n_lot_violations", "n_notional_mismatch", "n_cost_identity_mismatch", "n_direction_violations", "n_duplicate_trade_ids", "n_duplicate_idempotency_keys"):
        lines.append(f"- {k}: {s.get(k)}")
    lines.append("")
    lines.append("## Public facts vs model assumptions (V2)")
    lines.append("- `reference_price` = legal raw open; `execution_price` = theoretical open market fill (= raw open); `effective_price` = economic price incl. adverse slippage/impact.")
    lines.append("- `execution_notional` = qty × execution_price; `effective_notional` (= trade.notional) = qty × effective_price; `total_execution_cost` = commission + stamp_duty + transfer_fee + slippage_cost + impact_cost; cash uses effective_notional ± explicit fees, so slippage is deducted exactly once.")
    lines.append("- High/low are used ONLY post-trade for audit; V2 `execution_price` above day high = 0; effective price above high counts adverse 5bps when open=high.")
    lines.append("")
    lines.append("## Costs")
    for k in ("commission_cny", "stamp_duty_cny", "transfer_fee_cny", "slippage_cost_cny", "impact_cost_cny", "total_cost_cny_legacy", "total_execution_cost_cny", "effective_notional_cny", "execution_notional_cny"):
        lines.append(f"- {k}: {f.get(k)}")
    lines.append("")
    if s.get("abnormal_fills"):
        lines.append("## Abnormal fills (post-trade audit only)")
        lines.append(f"- count: {s['abnormal_fills'].get('n_events')}")
        lines.append(f"- explanation: {s['abnormal_fills'].get('explanation')}")
        lines.append("")
    lines.append("## Per-account")
    lines.append("| Account | Trades | Above high (effective) | Above high (execution) | Notional | Total execution cost |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for aid, a in (s.get("by_account") or {}).items():
        lines.append(f"| {aid} | {a.get('n_trades')} | {a.get('n_above_high_effective')} | {a.get('n_above_high_execution')} | {a.get('notional_cny')} | {a.get('total_execution_cost_cny')} |")
    lines.append("")
    lines.append("## Unavailable capabilities")
    for c in res.get("unavailable_capabilities") or []:
        lines.append(f"- {c}")
    return "\n".join(lines).rstrip() + "\n"


@paper_app.command("reconcile")
def paper_reconcile_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date", help="YYYY-MM-DD (single date)"),
    start: str | None = typer.Option(None, "--start", help="YYYY-MM-DD range start"),
    end: str | None = typer.Option(None, "--end", help="YYYY-MM-DD range end"),
    account: str | None = typer.Option(None, "--account", help="Comma-separated account IDs (default all)"),
    paper_db: Path | None = typer.Option(None, "--paper-db", help="Optional read-only paper DB path"),
    as_json: bool = typer.Option(False, "--json", help="JSON output (default Markdown)"),
    output: Path | None = typer.Option(None, "--output", help="Write report to file"),
) -> None:
    """Independent accounting reconciliation (raw tables, no ledger-writer reuse). Non-zero exit on errors."""
    from quantlab.paper.reconciliation import reconcile_paper_store, reconciliation_markdown

    try:
        ps = _paper_ro_store(ctx, paper_db)
        data = _paper_data(ctx)
        accs = [a.strip() for a in (account or "").split(",") if a.strip()] or None
        res = reconcile_paper_store(ps, data, date=date, start=start, end=end, accounts=accs)
        text = json.dumps(res, ensure_ascii=False, indent=2, default=str) if as_json else reconciliation_markdown(res)
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8")
        typer.echo(text)
        if not res.get("valid"):
            raise typer.Exit(code=1)
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        _p35_error("paper reconcile", exc)


@paper_app.command("audit")
def paper_audit_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date", help="YYYY-MM-DD (default latest nav date)"),
    account: str | None = typer.Option(None, "--account", help="Comma-separated account IDs"),
    paper_db: Path | None = typer.Option(None, "--paper-db"),
    as_json: bool = typer.Option(False, "--json"),
    output: Path | None = typer.Option(None, "--output"),
) -> None:
    """Combined audit: independent reconciliation + execution audit + benchmark v2. Non-zero exit on blocking errors."""
    from quantlab.paper.reconciliation import audit_paper_store, reconciliation_markdown

    try:
        ps = _paper_ro_store(ctx, paper_db)
        data = _paper_data(ctx)
        d = date or _latest_paper_date(ps) or dt.date.today().isoformat()
        accs = [a.strip() for a in (account or "").split(",") if a.strip()] or None
        res = audit_paper_store(ps, data, date=d, accounts=accs)
        text = json.dumps(res, ensure_ascii=False, indent=2, default=str) if as_json else reconciliation_markdown(res)
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8")
        typer.echo(text)
        if not res.get("valid"):
            raise typer.Exit(code=1)
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        _p35_error("paper audit", exc)


@paper_app.command("recover")
def paper_recover_cmd(
    ctx: typer.Context,
    account: str = typer.Option(..., "--account", help="Blocked account ID"),
    date: str | None = typer.Option(None, "--date", help="YYYY-MM-DD (default latest nav date)"),
    apply: bool = typer.Option(False, "--apply", help="Actually clear RECONCILIATION_BLOCKED if both checks pass (default dry-run)"),
    paper_db: Path | None = typer.Option(None, "--paper-db"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Safe recovery: re-run independent + existing reconciliation, dry-run by default; --apply unblocks if both pass."""
    from quantlab.paper.reconciliation import recover_blocked_account

    try:
        ps = _paper_ro_store(ctx, paper_db) if paper_db is not None else None
        if apply:
            # unblocking writes the paper DB; never open it read-only for apply
            from quantlab.paper.db import PaperStore

            store = _state(ctx).store()
            dbp = Path(paper_db) if paper_db is not None else (Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite")
            if not dbp.exists():
                raise FileNotFoundError(f"paper DB not found: {dbp}")
            ps = PaperStore(dbp)
        else:
            ps = _paper_ro_store(ctx, paper_db)
        data = _paper_data(ctx)
        if date:
            d = date
        else:
            rr = ps.fetchone("SELECT MAX(trading_date) d FROM nav_history WHERE account_id=?", (account,))
            d = (str(rr["d"])[:10] if rr and rr.get("d") else None) or _latest_paper_date(ps) or dt.date.today().isoformat()
        res = recover_blocked_account(ps, data, account, d, apply=apply)
        typer.echo(json.dumps(res, ensure_ascii=False, indent=2, default=str) if as_json else f"recover {account} {d}: {res['status']} applied={res.get('applied')} errors={len(res.get('errors') or [])}")
        if not res.get("ok"):
            raise typer.Exit(code=1)
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        _p35_error("paper recover", exc)


@paper_app.command("execution-audit")
def paper_execution_audit_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date"),
    account: str | None = typer.Option(None, "--account"),
    paper_db: Path | None = typer.Option(None, "--paper-db"),
    replay: bool = typer.Option(False, "--replay", help="Include isolated V1/V2 replay comparison"),
    as_json: bool = typer.Option(False, "--json"),
    output: Path | None = typer.Option(None, "--output"),
) -> None:
    """Independent execution audit: V1/V2 fields, fees, cash, abnormal fills (high/low post-trade only)."""
    from quantlab.paper.execution_model import execution_audit, replay_v1_v2

    try:
        ps = _paper_ro_store(ctx, paper_db)
        data = _paper_data(ctx)
        d = date or _latest_paper_date(ps) or dt.date.today().isoformat()
        acc_ids = [a.strip() for a in (account or "").split(",") if a.strip()] or None
        res = execution_audit(ps, data, d, account_ids=acc_ids)
        if replay:
            res = {**res, "v1_v2_replay": replay_v1_v2(ps, data, d, account_id=(acc_ids[0] if acc_ids and len(acc_ids) == 1 else None))}
        text = json.dumps(res, ensure_ascii=False, indent=2, default=str) if as_json else _execution_markdown(res)
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8")
        typer.echo(text)
        s = res.get("summary") or {}
        if (s.get("n_issue_rows") or 0) > 0 or (s.get("n_duplicate_trade_ids") or 0) > 0 or (s.get("n_duplicate_idempotency_keys") or 0) > 0:
            raise typer.Exit(code=2)
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        _p35_error("paper execution-audit", exc)


@paper_app.command("execution-replay")
def paper_execution_replay_cmd(
    ctx: typer.Context,
    start: str | None = typer.Option(None, "--start", help="YYYY-MM-DD range start (default latest nav date)"),
    end: str | None = typer.Option(None, "--end", help="YYYY-MM-DD range end (default start)"),
    account: str | None = typer.Option(None, "--account", help="Optional account ID"),
    paper_db: Path | None = typer.Option(None, "--paper-db"),
    as_json: bool = typer.Option(False, "--json"),
    output: Path | None = typer.Option(None, "--output"),
) -> None:
    """Multi-day V1/V2 frozen-order replay from validated historical snapshots (read-only, no DB writes)."""
    from quantlab.paper.execution_model import replay_v1_v2_multi_day

    try:
        ps = _paper_ro_store(ctx, paper_db)
        data = _paper_data(ctx)
        d_end = end or start or _latest_paper_date(ps) or dt.date.today().isoformat()
        d_start = start or d_end
        res = replay_v1_v2_multi_day(ps, data, d_start, d_end, account_id=account)
        if as_json:
            text = json.dumps(res, ensure_ascii=False, indent=2, default=str)
        else:
            lines = [f"# Paper Execution Replay — {d_start} .. {d_end}", "", f"- ok: **{res.get('ok')}** status: {res.get('status') or 'OK'}", f"- replay_class: {res.get('replay_class')}", f"- accounts: {', '.join(res.get('accounts') or [])}", f"- days: {', '.join(res.get('calendar') or [])}", ""]
            if res.get("ok"):
                lines.append(f"- V1/V2 differences: {res.get('differences_v2_minus_v1')}")
                lines.append(f"- order outcome differences: {res.get('order_outcome_differences')}")
                lines.append("")
                lines.append("| Date | Equity | Daily PnL | Trades | Recon |")
                lines.append("|---|---:|---:|---:|---|")
                for d in res["v2"]["daily"]:
                    lines.append(f"| {d['trading_date']} | {d['total_equity']} | {d['daily_pnl']} | {d['n_trades']} | {d['reconciliation_all_pass']} |")
            else:
                lines.append(f"- reason: {res.get('reason')}")
            text = "\n".join(lines).rstrip() + "\n"
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8")
        typer.echo(text)
        if not res.get("ok"):
            raise typer.Exit(code=2)
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        _p35_error("paper execution-replay", exc)


@paper_app.command("benchmark-check")
def paper_benchmark_check_cmd(
    ctx: typer.Context,
    date: str | None = typer.Option(None, "--date"),
    account: str | None = typer.Option(None, "--account"),
    paper_db: Path | None = typer.Option(None, "--paper-db"),
    write_artifact: Path | None = typer.Option(None, "--write-artifact", help="Directory to write versioned computed benchmark JSON"),
    as_json: bool = typer.Option(False, "--json"),
    output: Path | None = typer.Option(None, "--output"),
) -> None:
    """Derived v2 benchmark check: matched interval (first-day open-to-close / later close-to-close), standard daily, excess. Non-zero if unavailable."""
    from quantlab.paper.benchmark import (
        BENCHMARK_DEFINITIONS,
        EXCESS_FORMULAS,
        READY,
        benchmark_check_for_paper_store,
    )

    try:
        ps = _paper_ro_store(ctx, paper_db)
        data = _paper_data(ctx)
        d = date or _latest_paper_date(ps) or dt.date.today().isoformat()
        accs = [a.strip() for a in (account or "").split(",") if a.strip()] or None
        res = benchmark_check_for_paper_store(ps, data, d, accounts=accs)
        res["definitions"] = BENCHMARK_DEFINITIONS
        res["formulas"] = EXCESS_FORMULAS
        res["view_label"] = "RESTATED_DERIVED_BENCHMARK_VIEW"
        res["note"] = "Derived v2 read-only check; ORIGINAL stored placeholder NAVs are preserved and flagged. First day uses open-to-close; later days close-to-close; standard close-to-close reported separately."
        if write_artifact:
            write_artifact.mkdir(parents=True, exist_ok=True)
            p = write_artifact / f"benchmark_v2_{d[:10]}.json"
            p.write_text(json.dumps(res, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            res["artifact_path"] = str(p)
        text = json.dumps(res, ensure_ascii=False, indent=2, default=str) if as_json else _benchmark_markdown(res)
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8")
        typer.echo(text)
        if any((r.get("benchmark") or {}).get("status") != READY for r in res.get("accounts", [])):
            raise typer.Exit(code=2)
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        _p35_error("paper benchmark-check", exc)


@paper_app.command("execution-migrate")
def paper_execution_migrate_cmd(
    ctx: typer.Context,
    apply: bool = typer.Option(False, "--apply/--dry-run", help="Dry-run by default; --apply requires --target-db (isolated copy)"),
    source_db: Path | None = typer.Option(None, "--source-db"),
    target_db: Path | None = typer.Option(None, "--target-db", help="Isolated copy path for --apply"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Dry-run / apply additive execution-v2 columns on an ISOLATED COPY (never the production DB in place)."""
    from quantlab.paper.execution_model import migrate_execution_schema

    try:
        src = source_db or (Path(_state(ctx).store().settings.artifacts_dir) / "paper" / "paper.sqlite")
        res = migrate_execution_schema(src, target_db=target_db, apply=apply)
        if as_json:
            _print_json(res)
        else:
            console.print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
        if not res.get("ok"):
            raise typer.Exit(code=1)
    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        _p35_error("paper execution-migrate", exc)



# ----------------------------------------------------------------- Phase 8.3.2 runtime operations

ops_app = typer.Typer(help="Phase 8.3.2 runtime identity, local deployment, scheduler, forward tracks & manifests.", no_args_is_help=True)
app.add_typer(ops_app, name="ops")
ops_sched_app = typer.Typer(help="Unified daily automation scheduler (launchd; dry-run by default; never installed without owner authorization).", no_args_is_help=True)
ops_app.add_typer(ops_sched_app, name="scheduler")


def _ro_store(ctx: typer.Context) -> Any:
    """Read-only settings-bearing store object (does not initialise or write anything)."""
    from types import SimpleNamespace

    return SimpleNamespace(settings=_state(ctx).settings)


@ops_app.command("version")
def ops_version_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json"), record_build: bool = typer.Option(False, "--record-build"), frontend_dir: Path | None = typer.Option(None, "--frontend-dir")) -> None:
    """Show unified runtime identity (loaded process vs Git HEAD vs frontend build) and consistency state."""
    from quantlab.operations.runtime_identity import (
        compute_runtime_identity,
        render_version_text,
        sanitize_runtime_identity,
        write_build_metadata,
    )

    store = _ro_store(ctx)
    if record_build:
        res = write_build_metadata(store, frontend_dir=frontend_dir)
        _print_json(res) if as_json else console.print(f"build metadata written: {res.get('build_id')} ({len(res.get('written') or [])} file(s))")
        return
    ident = compute_runtime_identity(store, frontend_dir=frontend_dir or os.environ.get("QUANTLAB_WEB_FRONTEND_DIR"))
    public = sanitize_runtime_identity(ident)
    _print_json(public) if as_json else console.print(render_version_text(ident))


@ops_app.command("doctor")
def ops_doctor_cmd(ctx: typer.Context, port: int | None = typer.Option(None, "--port"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Runtime/deployment diagnostics (read-only)."""
    from quantlab.operations.deployment import doctor

    store = _ro_store(ctx)
    res = doctor(store, port=port)
    if as_json:
        _print_json(res)
    else:
        console.print(f"ops doctor: ok={res['ok']} failed={res.get('n_failed', 0)} warnings={res.get('n_warnings', 0)}/{res['n_checks']} consistency={res['runtime_identity'].get('consistency_state')}")
        for c in res["checks"]:
            console.print(f"  [{'OK' if c['ok'] else c['severity']}] {c['check']} {c['detail']}")
    if not res["ok"]:
        raise typer.Exit(code=1)


@ops_app.command("status")
def ops_status_cmd(ctx: typer.Context, port: int | None = typer.Option(None, "--port"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show deployment state, current/previous releases, service process and runtime consistency."""
    from quantlab.operations.deployment import status

    res = status(_ro_store(ctx), port=port)
    if as_json:
        _print_json(res)
    else:
        cur = res.get("current") or {}
        print(f"ops status: port={res['port']} current_release={cur.get('release_id')} pid={cur.get('pid')} alive={res.get('current_pid_alive')} lock={res.get('lock')}")
        print(f"  service: listening={res['service'].get('listening')} is_quantlab={res['service'].get('is_quantlab')} foreign={res['service'].get('foreign_process')}")
        rt = res.get("runtime_local") or {}
        print(f"  runtime: {rt.get('code_version')} consistency={rt.get('consistency_state')} source_head={rt.get('source_head_commit')} frontend={rt.get('frontend_build_commit')}")
        print(f"  releases: {len(res.get('releases') or [])} previous={res.get('previous_release_id')}")


@ops_app.command("deploy")
def ops_deploy_cmd(
    ctx: typer.Context,
    dry_run: bool = typer.Option(True, "--dry-run/--apply", help="Dry-run by default; --apply performs the local deployment."),
    port: int = typer.Option(8787, "--port", help="Target local port (127.0.0.1 only)."),
    candidate_port: int | None = typer.Option(None, "--candidate-port"),
    allow_dirty: bool = typer.Option(False, "--allow-dirty", help="Explicitly allow deploying a dirty working tree (metadata records dirty=true)."),
    skip_frontend_build: bool = typer.Option(False, "--skip-frontend-build", help="Use existing web/dist without rebuilding."),
    frontend_dist: Path | None = typer.Option(None, "--frontend-dist", help="Use a prebuilt frontend directory instead of building."),
    accept_no_rollback: bool = typer.Option(False, "--accept-no-rollback", help="Explicitly acknowledge that an unmanaged running service has no preserved previous release (automatic rollback unavailable)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Local deployment: checks -> frontend build -> immutable release -> candidate smoke -> graceful switch -> verify -> rollback on failure (when a preserved previous release exists)."""
    from quantlab.operations.deployment import deploy

    res = deploy(
        _ro_store(ctx), port=port, dry_run=dry_run, allow_dirty=allow_dirty,
        skip_frontend_build=skip_frontend_build, frontend_dist=frontend_dist,
        candidate_port=candidate_port, allow_no_rollback=accept_no_rollback,
    )
    if as_json:
        _print_json(res)
    else:
        console.print(f"ops deploy: status={res.get('status')} dry_run={res.get('dry_run')} port={res.get('port')} commit={str(res.get('commit'))[:12]}")
        for i in res.get("hard_issues") or []:
            console.print(f"  BLOCK: {i}")
        for w in res.get("warnings") or []:
            console.print(f"  WARN: {w}")
        if res.get("release_id"):
            console.print(f"  release: {res.get('release_id')} pid={res.get('service_pid')}")
        if res.get("candidate"):
            console.print(f"  candidate: healthy={res['candidate'].get('healthy')} port={res['candidate'].get('port')}")
        if res.get("rollback"):
            console.print(f"  rollback: {res['rollback'].get('status')}")
        if res.get("rollback_target") is not None:
            rt = res.get("rollback_target") or {}
            console.print(f"  rollback_target: available={rt.get('available')} release={rt.get('release_id')} source={rt.get('source')}")
        if res.get("idempotent_noop"):
            console.print("  idempotent: release unchanged; service kept running")
    if res.get("status") not in ("DEPLOYED", "DRY_RUN_OK"):
        raise typer.Exit(code=1)


@ops_app.command("snapshot-previous")
def ops_snapshot_previous_cmd(
    ctx: typer.Context,
    commit: str = typer.Option(..., "--commit", help="Prior git commit to snapshot as a preserved rollback release (git archive; no checkout/reset)."),
    frontend_dist: Path | None = typer.Option(None, "--frontend-dist", help="Built frontend directory for the prior release (default repo web/dist)."),
    repo_root: Path | None = typer.Option(None, "--repo-root"),
    release_id: str | None = typer.Option(None, "--release-id"),
    dry_run: bool = typer.Option(True, "--dry-run/--apply"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Snapshot a prior commit (+ frontend bundle) as a preserved release so the FIRST ops deploy has a rollback target."""
    from quantlab.operations.deployment import snapshot_previous_release

    res = snapshot_previous_release(
        _ro_store(ctx), commit=commit, repo_root=repo_root, frontend_dist=frontend_dist,
        release_id=release_id, dry_run=dry_run,
    )
    if as_json:
        _print_json(res)
    else:
        console.print(f"ops snapshot-previous: status={res.get('status')} dry_run={res.get('dry_run')} commit={str(res.get('commit'))[:12]} release={res.get('release_id')}")
        for i in res.get("hard_issues") or []:
            console.print(f"  BLOCK: {i}")
        if res.get("warning"):
            console.print(f"  WARN: {res['warning']}")
    if res.get("status") not in ("CREATED", "DRY_RUN_OK"):
        raise typer.Exit(code=1)


@ops_app.command("restart")
def ops_restart_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), port: int = typer.Option(8787, "--port"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Restart the currently deployed release (graceful SIGTERM + timeout; refuses active jobs)."""
    from quantlab.operations.deployment import restart

    res = restart(_ro_store(ctx), port=port, dry_run=dry_run)
    _print_json(res) if as_json else console.print(f"ops restart: status={res.get('status')} port={res.get('port')}")
    if res.get("status") not in ("RESTARTED", "DRY_RUN_OK"):
        raise typer.Exit(code=1)


@ops_app.command("rollback")
def ops_rollback_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), port: int = typer.Option(8787, "--port"), to_release: str | None = typer.Option(None, "--to-release"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Rollback to a preserved previous release (no git reset --hard)."""
    from quantlab.operations.deployment import rollback

    res = rollback(_ro_store(ctx), port=port, dry_run=dry_run, to_release=to_release)
    _print_json(res) if as_json else console.print(f"ops rollback: status={res.get('status')} target={((res.get('target_release') or {}).get('release_id'))}")
    if res.get("status") not in ("ROLLED_BACK", "DRY_RUN_OK"):
        raise typer.Exit(code=1)


@ops_app.command("verify")
def ops_verify_cmd(ctx: typer.Context, port: int = typer.Option(8787, "--port"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Verify running service identity, frontend/backend consistency and key APIs."""
    from quantlab.operations.deployment import verify

    res = verify(_ro_store(ctx), port=port)
    _print_json(res) if as_json else console.print(f"ops verify: ok={res.get('ok')} checks={res.get('checks')}")
    if not res.get("ok"):
        raise typer.Exit(code=1)


@ops_app.command("forward-summary")
def ops_forward_summary_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Two independent forward tracks (legacy forward.sqlite + V3 daily.sqlite), never merged."""
    from quantlab.operations.forward_summary import forward_summary

    res = forward_summary(_ro_store(ctx))
    if as_json:
        _print_json(res)
    else:
        for name in res["track_order"]:
            t = res["tracks"][name]
            console.print(f"{name}: frozen={t.get('frozen_count')} evaluated={t.get('evaluated_count')} partial={t.get('partially_evaluated_count')} pending={t.get('pending_count')} missed={t.get('missed_count')} valid_returns={t.get('valid_realized_return_count')} latest_signal={t.get('latest_signal_date')}")
        console.print(res["separation"]["rule"])


@ops_app.command("benchmark")
def ops_benchmark_cmd(ctx: typer.Context, date: str | None = typer.Option(None, "--date"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Unified derived benchmark v2 authority view (reuses the canonical resolver; original ledger immutable)."""
    from quantlab.operations.benchmark_authority import build_benchmark_authority
    from quantlab.storage.store import DataStore

    store = DataStore(_state(ctx).settings)
    res = build_benchmark_authority(store, date=date)
    if as_json:
        _print_json(res)
    else:
        agg = res.get("aggregate") or {}
        console.print(f"benchmark authority [{res.get('status') or res.get('benchmark_status')}] date={res.get('trading_date')} available={res.get('available')} version={res.get('calculation_version')}")
        for bid, b in (res.get("benchmarks") or {}).items():
            console.print(f"  {bid}: derived_nav={b.get('derived_nav')} original_stored_nav={b.get('original_stored_nav')} derived_daily={b.get('derived_daily_return')} placeholder={b.get('is_placeholder_original')} reason={'yes' if b.get('restatement_reason') else None}")
        console.print(f"  aggregate: total_equity={agg.get('total_equity_cny')} initial={agg.get('initial_capital_cny')} cumulative={agg.get('cumulative_return')} csi500={agg.get('csi500_matched_return')} excess={agg.get('arithmetic_excess_return')}")


@ops_app.command("manifest")
def ops_manifest_cmd(ctx: typer.Context, run_id: str | None = typer.Option(None, "--run-id"), limit: int = typer.Option(20, "--limit"), as_json: bool = typer.Option(False, "--json")) -> None:
    """List run manifests (recorded + inferred historical with UNKNOWN/RECORDED evidence) or show one."""
    from quantlab.operations.run_manifest import collect_run_manifests, read_run_manifest

    store = _ro_store(ctx)
    if run_id:
        res = read_run_manifest(store, run_id)
        if res is None:
            _print_json({"found": False, "run_id": run_id}) if as_json else console.print(f"manifest not found: {run_id}")
            raise typer.Exit(code=1)
        _print_json(res) if as_json else console.print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
        return
    res = collect_run_manifests(store, limit=limit)
    if as_json:
        _print_json(res)
    else:
        console.print(f"manifests: recorded={res['recorded_count']} inferred={res['inferred_count']}")
        for it in res["items"]:
            console.print(f"  {it.get('run_id')} [{it.get('run_type')}] {it.get('status')} code={it.get('code_version')} data={it.get('data_version')} inferred={it.get('inferred')}")


@ops_sched_app.command("status")
def ops_sched_status_cmd(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")) -> None:
    """Scheduler status: installed/enabled state (configuration never implies installation), heartbeat and next plan."""
    from quantlab.paper.scheduler import scheduler_status

    res = scheduler_status(_ro_store(ctx))
    state = res.get("launchd_state") or ("INSTALLED" if res.get("launchd_plist_installed") else "NOT_INSTALLED")
    out = {"installed_state": "NOT_INSTALLED" if state == "NOT_INSTALLED" else "INSTALLED", "launchd_state": state, "enabled": bool(res.get("launchd_enabled")), "status": res}
    if as_json:
        _print_json(out)
    else:
        hb = res.get("heartbeat") or {}
        console.print(f"ops scheduler status: {state} installed={res.get('launchd_plist_installed')} enabled={res.get('launchd_enabled')} times={res.get('config', {}).get('times')}")
        console.print(f"  heartbeat: {hb.get('status')} at {hb.get('time_cst') or hb.get('time_utc')} trigger={(hb.get('detail') or {}).get('trigger')}")
        console.print(f"  lock: {res.get('lock')}")
        console.print("  note: configuration never implies installation; install only with explicit owner authorization (--apply + QUANTLAB_ALLOW_TIMER_INSTALL=1)")


@ops_sched_app.command("install")
def ops_sched_install_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Dry-run (default) or install the launchd plist (requires owner authorization)."""
    from quantlab.paper.scheduler import install_scheduler

    res = install_scheduler(_ro_store(ctx), dry_run=dry_run, apply=not dry_run, label=label)
    if as_json:
        _print_json(res)
    else:
        console.print(f"ops scheduler install: {res.get('status')} label={res.get('label')} system_modified={res.get('system_modified')}")
        if res.get("plist_xml"):
            console.print(res["plist_xml"])
    if res.get("status") in ("REFUSED_NOT_AUTHORIZED", "REFUSED_INVALID_LABEL"):
        raise typer.Exit(code=1)


@ops_sched_app.command("uninstall")
def ops_sched_uninstall_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Dry-run (default) or uninstall the launchd plist (requires owner authorization)."""
    from quantlab.paper.scheduler import uninstall_scheduler

    res = uninstall_scheduler(_ro_store(ctx), dry_run=dry_run, apply=not dry_run, label=label)
    _print_json(res) if as_json else console.print(f"ops scheduler uninstall: {res.get('status')} system_modified={res.get('system_modified')}")
    if res.get("status") in ("REFUSED_NOT_AUTHORIZED", "REFUSED_INVALID_LABEL"):
        raise typer.Exit(code=1)


@ops_sched_app.command("enable")
def ops_sched_enable_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Dry-run (default) or load/enable the installed launchd timer (owner authorization required)."""
    from quantlab.paper.scheduler import enable_scheduler

    res = enable_scheduler(_ro_store(ctx), dry_run=dry_run, apply=not dry_run, label=label)
    _print_json(res) if as_json else console.print(f"ops scheduler enable: {res.get('status')} system_modified={res.get('system_modified')} state={(res.get('state') or {}).get('state')}")
    if res.get("status") in ("REFUSED_NOT_AUTHORIZED", "REFUSED_PLIST_MISSING", "REFUSED_INVALID_LABEL", "ENABLE_FAILED"):
        raise typer.Exit(code=1)


@ops_sched_app.command("disable")
def ops_sched_disable_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Dry-run (default) or unload/disable the launchd timer (owner authorization required)."""
    from quantlab.paper.scheduler import disable_scheduler

    res = disable_scheduler(_ro_store(ctx), dry_run=dry_run, apply=not dry_run, label=label)
    _print_json(res) if as_json else console.print(f"ops scheduler disable: {res.get('status')} system_modified={res.get('system_modified')}")
    if res.get("status") in ("REFUSED_NOT_AUTHORIZED", "REFUSED_INVALID_LABEL", "DISABLE_FAILED"):
        raise typer.Exit(code=1)


@ops_sched_app.command("logs")
def ops_sched_logs_cmd(ctx: typer.Context, lines: int = typer.Option(100, "--lines"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Show scheduler log tail and resolved log paths."""
    from quantlab.paper.scheduler import log_path, read_log_tail

    store = _ro_store(ctx)
    res = {"lines": read_log_tail(store, lines=lines), "log_path": str(log_path(store)), "rotation": "rotated when exceeding max log bytes (see config log_max_bytes)"}
    _print_json(res) if as_json else console.print("\n".join(res["lines"]) or "(no scheduler log yet)")


# thin aliases on the existing `quantlab scheduler` group (same implementation; no duplicate logic)
@scheduler_app.command("enable")
def scheduler_enable_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Enable the installed launchd timer (dry-run default; owner authorization required)."""
    from quantlab.paper.scheduler import enable_scheduler

    res = enable_scheduler(_ro_store(ctx), dry_run=dry_run, apply=not dry_run, label=label)
    _print_json(res) if as_json else console.print(f"scheduler enable: {res.get('status')} system_modified={res.get('system_modified')}")


@scheduler_app.command("disable")
def scheduler_disable_cmd(ctx: typer.Context, dry_run: bool = typer.Option(True, "--dry-run/--apply"), label: str | None = typer.Option(None, "--label"), as_json: bool = typer.Option(False, "--json")) -> None:
    """Disable the launchd timer (dry-run default; owner authorization required)."""
    from quantlab.paper.scheduler import disable_scheduler

    res = disable_scheduler(_ro_store(ctx), dry_run=dry_run, apply=not dry_run, label=label)
    _print_json(res) if as_json else console.print(f"scheduler disable: {res.get('status')} system_modified={res.get('system_modified')}")



# Phase 8.4.1 agent-native research CLI (thin wrappers over existing engines)
from quantlab.lab.cli import attach_lab_cli as _attach_lab_cli  # noqa: E402

_attach_lab_cli(app, data_app, factor_app, research_app)


__all__ = ["app"]


if __name__ == "__main__":  # pragma: no cover
    app()
