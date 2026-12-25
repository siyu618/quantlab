"""Sync orchestration: planning, incremental ranges, checkpoints/resume.

Design:

* Each dataset is split into *tasks* (one symbol-partition or one date-partition).
* Every task has a deterministic signature (provider version + dataset +
  partition + request params) and writes a checkpoint row in SQLite.
* ``resume=True`` skips tasks whose checkpoint status for the same signature is
  ``done``; ``partial`` / ``failed`` tasks are retried.
* Standardized writes are idempotent: keyed partitions are merged with
  ``unique(keep="last")`` on the dataset primary key and written atomically, so
  re-running the same sync never creates duplicate rows.
* Incremental bar sync fetches only missing head/tail ranges (plus an optional
  ``refresh_days`` overlap); snapshot partitions (calendar, lists, factors,
  dividends) are refetched and replaced atomically.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from quantlab import schemas
from quantlab.errors import QuantlabError
from quantlab.providers.base import DataProvider, FetchResult, GapRecord
from quantlab.providers.call import RetryConfig
from quantlab.schemas import (
    BAR_DATASETS,
    FACTOR_DATASETS,
    REFERENCE_DATASETS,
    SPECS,
    STATUS_DATASETS,
)
from quantlab.storage.store import DataStore, partition_key_for
from quantlab.symbols import normalize_symbols
from quantlab.timeutil import now_iso, to_iso, utc_now

LIMIT_POOL_LOOKBACK_DAYS = 30


@dataclass
class SyncOptions:
    datasets: list[str] = field(default_factory=lambda: ["all"])
    stock_symbols: list[str] = field(default_factory=list)
    etf_symbols: list[str] = field(default_factory=list)
    index_symbols: list[str] = field(default_factory=list)
    start: dt.date | None = None
    end: dt.date | None = None
    full: bool = False
    resume: bool = False
    refresh_days: int = 0
    suspension_dates: list[str] = field(default_factory=list)
    snapshot_dates: list[str] = field(default_factory=list)
    limit_days: int = 10
    refresh_factors: bool = False
    failed_only: bool = False
    concurrency: int = 1


@dataclass
class SyncTask:
    dataset: str
    partition_key: str
    signature: str
    params: dict[str, Any]
    run: Callable[[], FetchResult] | None = None
    skip_reason: str | None = None


def new_run_id(prefix: str) -> str:
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    return f"{prefix}_{stamp}_{uuid.uuid4().hex[:6]}"


def _split_tokens(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        for tok in str(v).split(","):
            tok = tok.strip()
            if tok:
                out.append(tok)
    return out


def resolve_datasets(
    requested: list[str],
    *,
    stock_symbols: list[str],
    etf_symbols: list[str],
    index_symbols: list[str],
) -> list[str]:
    tokens = _split_tokens(requested) or ["all"]
    out: list[str] = []

    def add(name: str) -> None:
        if name not in out:
            out.append(name)

    def add_bars() -> None:
        if stock_symbols:
            add("stock_bars")
        if etf_symbols:
            add("etf_bars")
        if index_symbols:
            add("index_bars")

    def add_factors() -> None:
        if stock_symbols:
            add("adj_factors")
            add("stock_dividends")
        if etf_symbols:
            add("etf_dividends")

    for tok in tokens:
        if tok == "all":
            for d in REFERENCE_DATASETS:
                add(d)
            add_bars()
            add_factors()
            for d in STATUS_DATASETS:
                add(d)
        elif tok == "reference":
            for d in REFERENCE_DATASETS:
                add(d)
        elif tok == "bars":
            add_bars()
        elif tok == "factors":
            add_factors()
        elif tok == "status":
            for d in STATUS_DATASETS:
                add(d)
        elif tok in SPECS:
            add(tok)
        else:
            raise QuantlabError(
                f"unknown dataset {tok!r}; valid: all, reference, bars, factors, status, "
                + ", ".join(SPECS)
            )
    return out


def task_signature(
    provider_id: str, dataset: str, partition_key: str, params: dict[str, Any]
) -> str:
    blob = json.dumps(
        {
            "provider": provider_id,
            "dataset": dataset,
            "partition": partition_key,
            "params": params,
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def compute_bar_ranges(
    start: dt.date,
    end: dt.date,
    existing_min: dt.date | None,
    existing_max: dt.date | None,
    *,
    full: bool = False,
    refresh_days: int = 0,
) -> list[tuple[dt.date, dt.date]]:
    """Return date ranges that still need fetching for an incremental sync."""
    if start > end:
        raise QuantlabError(f"start_date {start} is after end_date {end}")
    if full or existing_min is None or existing_max is None:
        return [(start, end)]
    ranges: list[tuple[dt.date, dt.date]] = []
    if start < existing_min:
        head_end = min(end, existing_min - dt.timedelta(days=1))
        if start <= head_end:
            ranges.append((start, head_end))
    if refresh_days > 0:
        r_start = max(start, existing_max - dt.timedelta(days=refresh_days - 1))
        r_end = min(end, existing_max)
        if end > existing_max:
            r_end = end
        if r_start <= r_end:
            ranges.append((r_start, r_end))
    elif end > existing_max:
        r_start = max(start, existing_max + dt.timedelta(days=1))
        if r_start <= end:
            ranges.append((r_start, end))
    merged: list[tuple[dt.date, dt.date]] = []
    for r in sorted(ranges):
        if merged and r[0] <= merged[-1][1] + dt.timedelta(days=1):
            merged[-1] = (merged[-1][0], max(merged[-1][1], r[1]))
        else:
            merged.append(r)
    return merged


def _existing_range(store: DataStore, dataset: str, partition_key: str) -> tuple[dt.date | None, dt.date | None]:
    row = store.db.get_dataset_file(dataset, partition_key)
    if not row or not row.get("min_date") or not row.get("max_date"):
        return None, None
    return (
        dt.date.fromisoformat(str(row["min_date"])[:10]),
        dt.date.fromisoformat(str(row["max_date"])[:10]),
    )


def _require_range(options: SyncOptions, dataset: str) -> tuple[dt.date, dt.date]:
    if options.start is None or options.end is None:
        raise QuantlabError(
            f"dataset {dataset} requires --start and --end dates (YYYY-MM-DD)"
        )
    if options.start > options.end:
        raise QuantlabError(f"--start {options.start} is after --end {options.end}")
    return options.start, options.end


def plan_core_tasks(
    store: DataStore, provider: DataProvider, options: SyncOptions, datasets: list[str]
) -> list[SyncTask]:
    provider_id = provider.provider_id
    tasks: list[SyncTask] = []

    def add_task(
        dataset: str,
        partition_key: str,
        params: dict[str, Any],
        run: Callable[[], FetchResult] | None,
        skip_reason: str | None = None,
    ) -> None:
        sig = task_signature(provider_id, dataset, partition_key, params)
        tasks.append(
            SyncTask(
                dataset=dataset,
                partition_key=partition_key,
                signature=sig,
                params=params,
                run=run,
                skip_reason=skip_reason,
            )
        )

    stock_symbols = normalize_symbols(options.stock_symbols)
    etf_symbols = normalize_symbols(options.etf_symbols)
    index_symbols = normalize_symbols(options.index_symbols)

    # Order matters: reference data first, then status, bars, factors.
    ordered = [d for d in REFERENCE_DATASETS if d in datasets]
    ordered += [d for d in STATUS_DATASETS if d in datasets and d != "limit_status"]
    ordered += [d for d in BAR_DATASETS if d in datasets]
    ordered += [d for d in FACTOR_DATASETS if d in datasets]
    for name in datasets:
        if name not in ordered and name != "limit_status":
            ordered.append(name)

    for dataset in ordered:
        if dataset == "trade_calendar":
            pkey = partition_key_for(dataset)
            add_task(dataset, pkey, {}, provider.get_trade_calendar)
        elif dataset == "stock_list":
            pkey = partition_key_for(dataset)
            add_task(dataset, pkey, {}, provider.get_stock_list)
        elif dataset == "delistings":
            pkey = partition_key_for(dataset)
            add_task(dataset, pkey, {}, provider.get_delistings)
        elif dataset == "st_status":
            pkey = partition_key_for(dataset)
            params = {"symbols": stock_symbols or None}
            add_task(
                dataset, pkey, params, lambda s=stock_symbols: provider.get_st_status(s or None)
            )
        elif dataset == "suspensions":
            pkey = partition_key_for(dataset)
            susp_dates = list(options.suspension_dates)
            params = {"symbols": stock_symbols or None, "dates": susp_dates}
            add_task(
                dataset,
                pkey,
                params,
                lambda s=stock_symbols, d=susp_dates: provider.get_suspensions(s or None, d or None),
            )
        elif dataset in ("stock_bars", "etf_bars", "index_bars"):
            symbols = {
                "stock_bars": stock_symbols,
                "etf_bars": etf_symbols,
                "index_bars": index_symbols,
            }[dataset]
            if not symbols:
                flag = {
                    "stock_bars": "--stock-symbols",
                    "etf_bars": "--etf-symbols",
                    "index_bars": "--index-symbols",
                }[dataset]
                raise QuantlabError(f"dataset {dataset} requires {flag}")
            start, end = _require_range(options, dataset)
            # Clamp requested bounds to actual trading days in the stored
            # calendar so we do not generate empty head-range tasks for
            # non-trading days (e.g. start=2015-01-01 when the first trading
            # day is 2015-01-05 and all bars already start there).
            if store.has_rows("trade_calendar"):
                cal = store.read_dataset("trade_calendar", start=start, end=end)
                cal_dates = [d for d in cal["trade_date"].to_list() if d is not None] if cal.height else []
                if cal_dates:
                    start, end = min(cal_dates), max(cal_dates)
            fetch = {
                "stock_bars": provider.get_stock_bars,
                "etf_bars": provider.get_etf_bars,
                "index_bars": provider.get_index_bars,
            }[dataset]
            for sym in symbols:
                pkey = partition_key_for(dataset, symbol=sym)
                emin, emax = _existing_range(store, dataset, pkey)
                ranges = compute_bar_ranges(
                    start, end, emin, emax, full=options.full, refresh_days=options.refresh_days
                )
                if not ranges:
                    sig_params = {
                        "symbol": sym,
                        "start": to_iso(start)[:10],
                        "end": to_iso(end)[:10],
                        "up_to_date": True,
                    }
                    sig = task_signature(provider_id, dataset, pkey, sig_params)
                    tasks.append(
                        SyncTask(
                            dataset=dataset,
                            partition_key=pkey,
                            signature=sig,
                            params={"symbol": sym},
                            run=None,
                            skip_reason=(
                                f"up to date: existing data covers {emin}..{emax} "
                                f"for requested {start}..{end}"
                            ),
                        )
                    )
                    continue
                for r_start, r_end in ranges:
                    params = {
                        "symbol": sym,
                        "start": to_iso(r_start)[:10],
                        "end": to_iso(r_end)[:10],
                    }
                    add_task(
                        dataset,
                        pkey,
                        params,
                        lambda f=fetch, s=sym, a=r_start, b=r_end: f(s, a, b),
                    )
        elif dataset in ("adj_factors", "etf_dividends", "stock_dividends"):
            symbols = (
                etf_symbols if dataset == "etf_dividends" else stock_symbols
            )
            if not symbols:
                flag = "--etf-symbols" if dataset == "etf_dividends" else "--stock-symbols"
                raise QuantlabError(f"dataset {dataset} requires {flag}")
            fetch = {
                "adj_factors": provider.get_adj_factors,
                "etf_dividends": provider.get_etf_dividends,
                "stock_dividends": provider.get_stock_dividends,
            }[dataset]
            force = options.full or options.refresh_factors
            for sym in symbols:
                pkey = partition_key_for(dataset, symbol=sym)
                if not force and store.db.get_dataset_file(dataset, pkey):
                    sig = task_signature(
                        provider_id, dataset, pkey, {"symbol": sym, "up_to_date": True}
                    )
                    tasks.append(
                        SyncTask(
                            dataset=dataset,
                            partition_key=pkey,
                            signature=sig,
                            params={"symbol": sym},
                            run=None,
                            skip_reason="up to date: partition exists (use --full to refetch)",
                        )
                    )
                    continue
                add_task(
                    dataset,
                    pkey,
                    {"symbol": sym},
                    lambda f=fetch, s=sym: f(s),
                )
        elif dataset == "share_capital":
            if not stock_symbols:
                raise QuantlabError("dataset share_capital requires --stock-symbols")
            start = options.start or dt.date(1990, 1, 1)
            end = options.end or dt.date.today()
            for sym in stock_symbols:
                pkey = partition_key_for(dataset, symbol=sym)
                params = {"symbol": sym, "start": to_iso(start)[:10], "end": to_iso(end)[:10]}
                add_task(
                    dataset,
                    pkey,
                    params,
                    lambda s=sym, a=start, b=end: provider.get_share_capital(s, a, b),
                )
        elif dataset == "float_shares_daily":
            raise QuantlabError(
                "dataset float_shares_daily is derived from already-stored raw stock_bars "
                "payloads (outstanding_share); run "
                "`uv run python scripts/build_phase32_reference_data.py float-shares`"
            )
        elif dataset == "trading_status_history":
            if not stock_symbols:
                raise QuantlabError("dataset trading_status_history requires --stock-symbols")
            start = options.start or dt.date(2015, 1, 1)
            end = options.end or dt.date.today()
            for sym in stock_symbols:
                pkey = partition_key_for(dataset, symbol=sym)
                if not options.full and store.db.get_dataset_file(dataset, pkey):
                    sig = task_signature(
                        provider_id, dataset, pkey, {"symbol": sym, "up_to_date": True}
                    )
                    tasks.append(
                        SyncTask(
                            dataset=dataset,
                            partition_key=pkey,
                            signature=sig,
                            params={"symbol": sym},
                            run=None,
                            skip_reason="up to date: partition exists (use --full to refetch)",
                        )
                    )
                    continue
                params = {"symbol": sym, "start": to_iso(start)[:10], "end": to_iso(end)[:10]}
                add_task(
                    dataset,
                    pkey,
                    params,
                    lambda s=sym, a=start, b=end: provider.get_trading_status_history(s, a, b),
                )
        elif dataset == "industry_sw":
            pkey = partition_key_for(dataset)
            add_task(dataset, pkey, {}, provider.get_industry_sw)
        elif dataset == "name_changes":
            pkey = partition_key_for(dataset)
            add_task(dataset, pkey, {}, provider.get_name_changes)
        elif dataset == "industry_csrc":
            dates = _parse_snapshot_dates(options.snapshot_dates)
            if not dates:
                raise QuantlabError(
                    "dataset industry_csrc requires --snapshot-dates YYYY-MM-DD,..."
                )
            for d in dates:
                pkey = partition_key_for(dataset, trade_date=d)
                params = {"date": to_iso(d)[:10]}
                add_task(dataset, pkey, params, lambda dd=d: provider.get_industry_csrc(dd))
        elif dataset == "index_constituents":
            if not index_symbols:
                raise QuantlabError("dataset index_constituents requires --index-symbols")
            dates = _parse_snapshot_dates(options.snapshot_dates)
            for idx in index_symbols:
                pkey = partition_key_for(dataset, symbol=idx)
                params = {"index": idx, "dates": [to_iso(d)[:10] for d in dates] or ["latest"]}
                if idx in ("000300", "000905"):
                    if not dates:
                        raise QuantlabError(
                            "historical index_constituents for 000300/000905 requires "
                            "--snapshot-dates (as-of dates)"
                        )
                    add_task(
                        dataset,
                        pkey,
                        params,
                        lambda i=idx, ds=dates: _fetch_index_constituents_historical(
                            provider, i, ds
                        ),
                    )
                else:
                    add_task(
                        dataset,
                        pkey,
                        params,
                        lambda i=idx: provider.get_index_constituents_snapshot(i),
                    )
        else:  # pragma: no cover - exhaustive because datasets are validated
            raise QuantlabError(f"unsupported dataset {dataset!r}")
    return tasks


def _parse_snapshot_dates(values: list[str]) -> list[dt.date]:
    out: list[dt.date] = []
    for raw in values:
        s = str(raw).strip()
        if not s:
            continue
        for tok in s.split(","):
            tok = tok.strip()
            if not tok or tok.lower() in ("latest", "today", "now"):
                continue
            compact = tok.replace("-", "")
            try:
                out.append(dt.date(int(compact[:4]), int(compact[4:6]), int(compact[6:8])))
            except (ValueError, IndexError) as exc:
                raise QuantlabError(f"invalid snapshot date {tok!r}; use YYYY-MM-DD") from exc
    return sorted(set(out))


def _fetch_index_constituents_historical(provider: Any, index_symbol: str, dates: list[dt.date]) -> FetchResult:
    standards: list[Any] = []
    calls: list[Any] = []
    raws: list[Any] = []
    gaps: list[Any] = []
    complete = True
    for d in dates:
        res = provider.get_index_constituents_historical(index_symbol, d)
        standards.append(res.standard)
        calls.extend(res.calls)
        raws.extend(res.raws)
        gaps.extend(res.gaps)
        complete = complete and res.complete
    if standards:
        non_empty = [s for s in standards if s.height]
        standard = (
            pl.concat(non_empty, how="vertical")
            if non_empty
            else schemas.empty_frame("index_constituents")
        )
    else:
        standard = schemas.empty_frame("index_constituents")
    return FetchResult(
        dataset="index_constituents",
        standard=standard,
        raws=raws,
        calls=calls,
        gaps=gaps,
        complete=complete,
        provider_name="baostock",
        provider_id=provider._baostock_provider().provider_id
        if hasattr(provider, "_baostock_provider")
        else None,
    )


def plan_limit_tasks(
    store: DataStore,
    provider: DataProvider,
    options: SyncOptions,
    *,
    today: dt.date,
    run_id: str,
) -> tuple[list[SyncTask], dict[str, Any] | None]:
    """Limit-pool tasks are planned after the calendar is available."""
    start, end = _require_range(options, "limit_status")
    effective_end = min(end, today)
    cal = store.read_dataset("trade_calendar", start=start, end=effective_end)
    dates = [d for d in cal["trade_date"].to_list() if d is not None] if cal.height else []
    window_start = today - dt.timedelta(days=LIMIT_POOL_LOOKBACK_DAYS)
    eligible = sorted(d for d in dates if window_start <= d <= today)
    if not eligible:
        gap = GapRecord(
            dataset="limit_status",
            code="outside_retention_window",
            message=(
                f"Requested range {start}..{end} has no trade dates within the last "
                f"{LIMIT_POOL_LOOKBACK_DAYS} calendar days (window {window_start}..{today}); "
                "Eastmoney limit pools only retain recent trading days, so no limit_status rows "
                "were fetched. Missing dates mean 'unavailable', not 'no limit event'."
            ),
        )
        store.db.upsert_gaps([gap], run_id=run_id, recorded_at=now_iso())
        return [], {
            "dataset": "limit_status",
            "status": "skipped",
            "detail": gap.message,
        }
    limit_days = max(1, int(options.limit_days))
    selected = eligible[-limit_days:]
    stock_symbols = normalize_symbols(options.stock_symbols) or None
    provider_id = provider.provider_id
    tasks: list[SyncTask] = []
    for d in selected:
        pkey = partition_key_for("limit_status", trade_date=d)
        params = {"date": to_iso(d)[:10], "symbols": stock_symbols}
        tasks.append(
            SyncTask(
                dataset="limit_status",
                partition_key=pkey,
                signature=task_signature(provider_id, "limit_status", pkey, params),
                params=params,
                run=lambda dd=d: provider.get_limit_status([dd], stock_symbols),
            )
        )
    return tasks, {
        "dataset": "limit_status",
        "status": "planned",
        "detail": (
            f"{len(tasks)} date partition(s) within retention window "
            f"{window_start}..{today}: {selected[0]}..{selected[-1]}"
        ),
    }


def _execute_task(
    store: DataStore,
    provider: DataProvider,
    task: SyncTask,
    *,
    run_id: str,
    provider_id: str,
    resume: bool,
    lock: threading.RLock | None = None,
) -> dict[str, Any]:
    spec = SPECS[task.dataset]
    lock = lock or threading.RLock()
    with lock:
        cp = store.db.get_checkpoint(task.dataset, task.partition_key, task.signature)
        if resume and cp and cp["status"] == "done":
            return {
                "dataset": task.dataset,
                "partition_key": task.partition_key,
                "status": "skipped_resume",
                "detail": "checkpoint done",
            }
        if task.run is None:
            store.db.set_checkpoint(
                dataset=task.dataset,
                partition_key=task.partition_key,
                signature=task.signature,
                status="done",
                detail=task.skip_reason,
                updated_at=now_iso(),
                run_id=run_id,
            )
            return {
                "dataset": task.dataset,
                "partition_key": task.partition_key,
                "status": "up_to_date",
                "detail": task.skip_reason,
            }

    t0 = time.monotonic()
    try:
        result = task.run()
    except Exception as exc:  # noqa: BLE001 - recorded as task failure
        detail = f"{type(exc).__name__}: {exc}"[:500]
        with lock:
            store.db.set_checkpoint(
                dataset=task.dataset,
                partition_key=task.partition_key,
                signature=task.signature,
                status="failed",
                detail=detail,
                updated_at=now_iso(),
                run_id=run_id,
            )
            store.db.upsert_gaps(
                [
                    GapRecord(
                        task.dataset,
                        f"task_exception@{task.partition_key}",
                        f"{task.partition_key}: {detail}",
                    )
                ],
                run_id=run_id,
                recorded_at=now_iso(),
            )
        return {
            "dataset": task.dataset,
            "partition_key": task.partition_key,
            "status": "failed",
            "error": detail,
            "elapsed_s": round(time.monotonic() - t0, 3),
        }

    with lock:
        # Snapshot datasets must not be overwritten by an incomplete fetch.
        write_standard = True
        if spec.snapshot and not result.complete:
            write_standard = False
        stats = store.save_fetch_result(
            result,
            run_id=run_id,
            provider_id=result.provider_id or provider_id,
            partition_key=task.partition_key,
            provider_name=result.provider_name or provider.name,
            write_standard=write_standard,
        )
        status = "done" if result.complete else "partial"
        if status == "done":
            # A later successful fetch supersedes earlier transient failure gaps
            # for *this partition only* (other symbols keep their own gaps).
            # Keep fallback gaps recorded by this successful result itself;
            # only clear earlier transient failure/fallback gaps for this partition.
            current_scoped = {
                f"{g.code}@{task.partition_key}"
                for g in result.gaps
                if g.code in ("fetch_incomplete", "incomplete_fetch", "task_exception", "all_sources_failed", "source_fallback")
            }
            scoped = [
                f"{code}@{task.partition_key}"
                for code in (
                    "fetch_incomplete",
                    "incomplete_fetch",
                    "task_exception",
                    "all_sources_failed",
                    "source_fallback",
                )
                if f"{code}@{task.partition_key}" not in current_scoped
            ]
            store.db.delete_gaps(task.dataset, scoped)
        errors = [
            f"{c.function}({c.params}): {c.error}" for c in result.calls if c.status == "error"
        ]
        detail = (
            "; ".join(errors)[:500]
            if errors
            else ("empty result" if stats["rows_in"] == 0 else None)
        )
        store.db.set_checkpoint(
            dataset=task.dataset,
            partition_key=task.partition_key,
            signature=task.signature,
            status=status,
            detail=detail,
            updated_at=now_iso(),
            run_id=run_id,
        )
    call_counts: dict[str, int] = {}
    for c in result.calls:
        call_counts[c.status] = call_counts.get(c.status, 0) + 1
    out: dict[str, Any] = {
        "dataset": task.dataset,
        "partition_key": task.partition_key,
        "status": status,
        "rows_in": stats["rows_in"],
        "rows_before": stats["rows_before"],
        "rows_after": stats["rows_after"],
        "net_new": stats["net_new"],
        "rows_changed": stats.get("rows_changed", 0),
        "rows_removed": stats.get("rows_removed", 0),
        "revisions_recorded": stats.get("revisions_recorded", 0),
        "written": stats["written"],
        "calls": call_counts,
        "elapsed_s": round(time.monotonic() - t0, 3),
        "errors": errors,
    }
    if not write_standard and result.standard.height > 0:
        out["note"] = "standard rows not written because snapshot fetch was incomplete"
    return out


def _apply_failed_only_filter(
    store: DataStore, tasks: list[SyncTask]
) -> tuple[list[SyncTask], list[dict[str, Any]]]:
    """Keep only tasks whose latest checkpoint for the partition failed/partial."""
    latest = store.db.latest_checkpoint_statuses()
    keep: list[SyncTask] = []
    skipped: list[dict[str, Any]] = []
    for task in tasks:
        status = latest.get((task.dataset, task.partition_key))
        if task.run is not None and status in ("failed", "partial"):
            keep.append(task)
        else:
            skipped.append(
                {
                    "dataset": task.dataset,
                    "partition_key": task.partition_key,
                    "status": "skipped_failed_only",
                    "detail": f"latest checkpoint status={status or 'none'}",
                }
            )
    return keep, skipped


def run_sync(
    store: DataStore,
    provider: DataProvider,
    options: SyncOptions,
    *,
    today_fn: Callable[[], dt.date] = dt.date.today,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    phase_label: str = "sync",
) -> dict[str, Any]:
    started_at = now_iso()
    run_id = new_run_id("sync")
    datasets = resolve_datasets(
        options.datasets,
        stock_symbols=normalize_symbols(options.stock_symbols),
        etf_symbols=normalize_symbols(options.etf_symbols),
        index_symbols=normalize_symbols(options.index_symbols),
    )
    params = {
        "datasets": datasets,
        "stock_symbols": normalize_symbols(options.stock_symbols),
        "etf_symbols": normalize_symbols(options.etf_symbols),
        "index_symbols": normalize_symbols(options.index_symbols),
        "start": str(options.start) if options.start else None,
        "end": str(options.end) if options.end else None,
        "full": options.full,
        "resume": options.resume,
        "refresh_days": options.refresh_days,
        "suspension_dates": options.suspension_dates,
        "snapshot_dates": options.snapshot_dates,
        "limit_days": options.limit_days,
        "refresh_factors": options.refresh_factors,
        "failed_only": options.failed_only,
        "concurrency": options.concurrency,
    }
    store.db.create_run(run_id, "data sync", started_at, params)
    provider_id = provider.provider_id
    task_results: list[dict[str, Any]] = []
    t_start = time.monotonic()
    lock = threading.RLock()
    concurrency = max(1, int(options.concurrency or 1))
    try:
        core_tasks = plan_core_tasks(store, provider, options, datasets)
        limit_task_list: list[SyncTask] = []
        limit_note: dict[str, Any] | None = None
        # Ensure the trading calendar exists before planning limit dates.
        if (
            "limit_status" in datasets
            and not store.has_rows("trade_calendar")
            and "trade_calendar" not in datasets
        ):
            cal_task = plan_core_tasks(store, provider, options, ["trade_calendar"])[0]
            core_tasks = [cal_task] + core_tasks

        skipped_by_filter: list[dict[str, Any]] = []
        if options.failed_only:
            core_tasks, skipped_by_filter = _apply_failed_only_filter(store, core_tasks)

        completed = 0

        def _emit(_result: dict[str, Any], total: int) -> None:
            nonlocal completed
            completed += 1
            if progress_cb is None:
                return
            counts_now: dict[str, int] = {}
            for r in task_results:
                counts_now[r["status"]] = counts_now.get(r["status"], 0) + 1
            elapsed = time.monotonic() - t_start
            eta = (
                round(elapsed / completed * (total - completed), 1)
                if completed and total > completed
                else 0.0
            )
            progress_cb(
                {
                    "phase": phase_label,
                    "run_id": run_id,
                    "completed": completed,
                    "total": total,
                    "counts": counts_now,
                    "failed": counts_now.get("failed", 0) + counts_now.get("partial", 0),
                    "elapsed_s": round(elapsed, 1),
                    "eta_s": eta,
                }
            )

        def _run_sequential(tasks: list[SyncTask], total: int) -> None:
            for task in tasks:
                res = _execute_task(
                    store,
                    provider,
                    task,
                    run_id=run_id,
                    provider_id=provider_id,
                    resume=options.resume,
                    lock=lock,
                )
                task_results.append(res)
                _emit(res, total)

        def _run_parallel(tasks: list[SyncTask], total: int) -> None:
            with ThreadPoolExecutor(max_workers=concurrency) as ex:
                futures = {
                    ex.submit(
                        _execute_task,
                        store,
                        provider,
                        task,
                        run_id=run_id,
                        provider_id=provider_id,
                        resume=options.resume,
                        lock=lock,
                    ): idx
                    for idx, task in enumerate(tasks)
                }
                ordered: list[dict[str, Any] | None] = [None] * len(tasks)
                for fut in as_completed(futures):
                    idx = futures[fut]
                    res = fut.result()
                    ordered[idx] = res
                    task_results.append(res)
                    _emit(res, total)
                # Keep summary task order deterministic.
                task_results[-len(tasks):] = [r for r in ordered if r is not None]

        if concurrency <= 1:
            _run_sequential(core_tasks, max(len(core_tasks), 1))
        else:
            # Reference/status snapshot tasks first (sequential), then bars/factors
            # concurrently; the global rate limiter still caps request starts.
            pre_datasets = set(REFERENCE_DATASETS) | {"st_status", "suspensions"}
            pre_tasks = [t for t in core_tasks if t.dataset in pre_datasets]
            other_tasks = [t for t in core_tasks if t.dataset not in pre_datasets]
            if pre_tasks:
                _run_sequential(pre_tasks, max(len(core_tasks), 1))
            if other_tasks:
                _run_parallel(other_tasks, max(len(core_tasks), 1))

        if "limit_status" in datasets:
            if not store.has_rows("trade_calendar"):
                raise QuantlabError(
                    "limit_status requires the trade_calendar dataset; sync it first"
                )
            limit_task_list, limit_note = plan_limit_tasks(
                store, provider, options, today=today_fn(), run_id=run_id
            )
            if options.failed_only:
                limit_task_list, skipped_limit = _apply_failed_only_filter(store, limit_task_list)
                skipped_by_filter.extend(skipped_limit)
            total_all = len(core_tasks) + len(limit_task_list)
            if concurrency > 1 and len(limit_task_list) > 1:
                _run_parallel(limit_task_list, max(total_all, 1))
            else:
                _run_sequential(limit_task_list, max(total_all, 1))

        task_results.extend(skipped_by_filter)
        counts: dict[str, int] = {}
        for r in task_results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        failed = counts.get("failed", 0)
        non_attempted = ("up_to_date", "skipped_resume", "skipped_failed_only")
        attempted = sum(v for k, v in counts.items() if k not in non_attempted)
        if failed and failed == attempted:
            run_status = "failed"
        elif counts.get("partial", 0) or counts.get("failed", 0):
            run_status = "partial"
        else:
            run_status = "succeeded"
        data_version = store.compute_data_version(
            run_id=run_id, note=f"data sync: {', '.join(datasets)}"
        )
        views = store.refresh_views()
        summary: dict[str, Any] = {
            "run_id": run_id,
            "command": "data sync",
            "status": run_status,
            "data_version": data_version,
            "datasets": datasets,
            "tasks_total": len(task_results),
            "counts": counts,
            "tasks": task_results,
            "views": views,
        }
        if limit_note:
            summary["limit_status_plan"] = limit_note
        reports_dir = store.data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / f"sync_{run_id}.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        store.db.finish_run(
            run_id,
            run_status,
            now_iso(),
            data_version=data_version,
            summary=summary,
        )
        return summary
    except Exception as exc:  # noqa: BLE001 - always record run failure in metadata
        store.db.finish_run(run_id, "failed", now_iso(), error=f"{type(exc).__name__}: {exc}")
        raise


def default_retry_config() -> RetryConfig:
    return RetryConfig()


def summary_report_path(store: DataStore, run_id: str) -> Path:
    return store.data_dir / "reports" / f"sync_{run_id}.json"
