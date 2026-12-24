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
from quantlab.providers.akshare_provider import AKShareProvider
from quantlab.providers.call import RateLimiter, RetryConfig
from quantlab.report.html import generate_report
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso, parse_date, utc_now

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
backtest_app = typer.Typer(help="Backtest commands.", no_args_is_help=True)
report_app = typer.Typer(help="Report commands.", no_args_is_help=True)
app.add_typer(data_app, name="data")
app.add_typer(backtest_app, name="backtest")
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
@backtest_app.command("run")
def backtest_run(
    ctx: typer.Context,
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
    """Run the MA timing backtest vs buy-and-hold and save artifacts."""
    state = _state(ctx)
    store = state.store()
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
    payload = {
        "run_id": result.run_id,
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


# ---------------------------------------------------------- report generate
@report_app.command("generate")
def report_generate(
    ctx: typer.Context,
    run_id: str | None = typer.Option(None, "--run-id", help="Backtest run id (default: latest)."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Output HTML path."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output."),
) -> None:
    """Regenerate the Plotly HTML report from saved backtest results."""
    state = _state(ctx)
    store = state.store()
    if not run_id:
        runs = store.db.list_backtest_runs(limit=1)
        if not runs:
            err_console.print("[red]no backtest runs found; run `quantlab backtest run` first[/red]")
            raise typer.Exit(code=1)
        run_id = runs[0]["run_id"]
    try:
        path = generate_report(store, run_id, output_path=output)
    except QuantlabError as exc:
        err_console.print(f"[red]report error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if as_json:
        _print_json({"run_id": run_id, "report_path": str(path)})
    else:
        console.print(f"Report for {run_id} written to {path}")


__all__ = ["app"]


if __name__ == "__main__":  # pragma: no cover
    app()
