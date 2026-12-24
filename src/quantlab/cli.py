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
from quantlab.data.query import available_views, run_custom_query, run_dataset_query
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
from quantlab.factors import list_factors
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
    store = state.store()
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
    """Query standardized data via DuckDB (custom SQL or simple dataset filter)."""
    state = _state(ctx)
    store = state.store()
    if fmt not in ("table", "csv", "json"):
        raise typer.BadParameter("--format must be one of table, csv, json")
    if list_datasets:
        views = available_views(store)
        if fmt == "json":
            _print_json({"views": views})
        else:
            console.print("Available views: " + (", ".join(views) if views else "(none — run data sync)"))
        return
    try:
        if sql:
            frame = run_custom_query(store, sql)
        elif dataset:
            frame = run_dataset_query(
                store,
                dataset,
                symbol=symbol,
                start=_parse_optional_date(start, "--start"),
                end=_parse_optional_date(end, "--end"),
                limit=limit if limit > 0 else None,
            )
        else:
            raise typer.BadParameter("provide a SQL query argument, --dataset, or --list")
    except QuantlabError as exc:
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
    store = state.store()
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


@data_app.command("audit")
def data_audit(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
    write_report: bool = typer.Option(True, "--report/--no-report", help="Write Markdown + HTML + JSON reports under artifacts."),
    output_dir: Path | None = typer.Option(None, "--output-dir", help="Report output directory."),
) -> None:
    """Run a full data-quality audit and write Markdown + HTML reports."""
    state = _state(ctx)
    store = state.store()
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
    store = state.store()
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
    store = _state(ctx).store()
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
    store = _state(ctx).store()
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
    store = _state(ctx).store()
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
    """List registered factors (name, window, formula, version)."""
    factors = list_factors()
    if as_json:
        _print_json({"factors": factors})
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Factor")
    table.add_column("Kind")
    table.add_column("Window")
    table.add_column("Higher is better")
    table.add_column("Version")
    table.add_column("Formula")
    for f in factors:
        table.add_row(
            f["name"],
            f["kind"],
            str(f["window"]),
            "yes" if f["higher_is_better"] else "no",
            str(f["version"]),
            f["formula"],
        )
    console.print(table)


@factor_app.command("compute")
def factor_compute(
    ctx: typer.Context,
    factor: str = typer.Option("reversal_20", "--factor", help="Factor name (see `quantlab factor list`)."),
    lookback_days: int = typer.Option(0, "--lookback-days", help="Factor window (0 = factor default)."),
    start: str = typer.Option("2016-01-01", "--start", help="Start date YYYY-MM-DD."),
    end: str = typer.Option("2026-12-23", "--end", help="End date YYYY-MM-DD."),
    min_observations: int | None = typer.Option(None, "--min-observations", help="Minimum valid observations for rolling factors."),
    warmup_days: int = typer.Option(0, "--warmup-days", help="Warm-up calendar days before start (0 = auto)."),
    no_cache: bool = typer.Option(False, "--no-cache", help="Recompute even if a cached factor version exists."),
    run_id: str | None = typer.Option(None, "--run-id", help="Explicit run id (default: generated)."),
    expected_data_version: str | None = typer.Option(None, "--expected-data-version", help="Fail if warehouse version differs."),
    expected_input_hash: str | None = typer.Option(None, "--expected-input-hash", help="Fail if input data hash differs."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Compute and export a factor panel (Parquet/CSV) with versioning and cache."""
    state = _state(ctx)
    store = state.store()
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
    factor: str = typer.Option("momentum_20", "--factor", help="Factor name (see `quantlab factor list`)."),
    lookback_days: int = typer.Option(0, "--lookback-days", help="Factor window (0 = factor default)."),
    start: str = typer.Option("2016-01-01", "--start", help="Analysis start date YYYY-MM-DD."),
    end: str = typer.Option("2026-12-23", "--end", help="Analysis end date YYYY-MM-DD."),
    horizon: int = typer.Option(5, "--horizon", help="Forward-return horizon in trading days."),
    sample: str = typer.Option("monthly", "--sample", help="weekly | monthly sample dates."),
    quantiles: int = typer.Option(5, "--quantiles", help="Number of quantile buckets."),
    min_observations: int | None = typer.Option(None, "--min-observations", help="Minimum valid observations."),
    warmup_days: int = typer.Option(0, "--warmup-days", help="Calendar days loaded before start (0 = auto)."),
    run_id: str | None = typer.Option(None, "--run-id", help="Explicit run id (default: generated)."),
    expected_data_version: str | None = typer.Option(None, "--expected-data-version", help="Fail if warehouse version differs."),
    expected_input_hash: str | None = typer.Option(None, "--expected-input-hash", help="Fail if input data hash differs."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Compute forward-return IC / RankIC and quantile spread for a factor."""
    state = _state(ctx)
    store = state.store()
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
    store = state.store()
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
    store = state.store()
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
    store = _state(ctx).store()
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
    store = _state(ctx).store()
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


__all__ = ["app"]


if __name__ == "__main__":  # pragma: no cover
    app()
