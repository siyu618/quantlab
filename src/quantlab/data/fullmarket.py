"""Full-market sync orchestration: universe selection, staged phases, progress.

This module drives ``quantlab data sync-all`` / ``quantlab data update``:

1. reference + status snapshots (calendar, stock list, delistings, ST, suspensions),
2. universe construction (current stocks + historically delisted stocks + major
   broad-based ETFs + benchmark indices),
3. bars/factors/dividends per symbol (concurrent provider calls behind one
   global rate limiter, checkpointed per task so interruptions can resume),
4. recent limit-up/down pools (provider retention window only).
"""

from __future__ import annotations

import datetime as dt
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from quantlab.data.sync import SyncOptions, run_sync
from quantlab.errors import QuantlabError
from quantlab.storage.store import DataStore
from quantlab.symbols import normalize_symbols
from quantlab.timeutil import now_iso, utc_now

PHASE_REFERENCE = "reference_status"
PHASE_UNIVERSE = "market_data"
PHASE_LIMITS = "limit_status"

# Major broad-based ETFs verified live via fund_etf_hist_sina / fund_etf_category_sina
# on 2026-12-24 (names and liquidity from the Sina ETF list; full history available).
DEFAULT_ETFS: tuple[tuple[str, str], ...] = (
    ("510300", "沪深300ETF华泰柏瑞 (CSI 300)"),
    ("510050", "上证50ETF华夏 (SSE 50)"),
    ("510500", "中证500ETF南方 (CSI 500)"),
    ("512100", "中证1000ETF南方 (CSI 1000)"),
    ("159915", "创业板ETF易方达 (ChiNext)"),
    ("588000", "科创50ETF华夏 (STAR 50)"),
    ("510880", "红利ETF华泰柏瑞 (dividend broad-market)"),
)

# Requested benchmark indices; 932000 (CSI 2000) is verified/attempted through
# the provider fallback chain and its availability is reported honestly.
DEFAULT_INDICES: tuple[tuple[str, str], ...] = (
    ("000001", "上证指数 (SSE Composite, sh000001)"),
    ("000300", "沪深300 (CSI 300)"),
    ("000905", "中证500 (CSI 500)"),
    ("000852", "中证1000 (CSI 1000)"),
    ("932000", "中证2000 (CSI 2000)"),
    ("399006", "创业板指 (ChiNext Index)"),
)


@dataclass
class FullMarketOptions:
    start: dt.date = dt.date(2015, 1, 1)
    end: dt.date | None = None
    concurrency: int = 4
    resume: bool = False
    failed_only: bool = False
    full: bool = False
    include_delisted: bool = True
    stock_symbols: list[str] | None = None
    stock_limit: int | None = None
    etf_symbols: list[str] | None = None
    index_symbols: list[str] | None = None
    refresh_days: int = 0
    refresh_factors: bool = False
    limit_days: int = 30
    datasets: list[str] = field(default_factory=lambda: ["all"])
    update_mode: bool = False


def latest_closed_trading_day(
    trade_dates: list[dt.date], now_utc: dt.datetime | None = None
) -> dt.date:
    """Latest fully closed A-share trading day (market closes 15:00 UTC+8).

    A day is only considered closed after 15:05 China Standard Time (UTC+8,
    no DST), using the published trading calendar.
    """
    if not trade_dates:
        raise QuantlabError("trading calendar is empty; sync reference data first")
    now = now_utc or utc_now()
    cst = now.astimezone(dt.timezone(dt.timedelta(hours=8)))
    today_cst = cst.date()
    cutoff = dt.time(15, 5)
    candidates = [d for d in trade_dates if d < today_cst]
    if today_cst in set(trade_dates) and cst.time() >= cutoff:
        candidates.append(today_cst)
    if not candidates:
        raise QuantlabError(f"no closed trading day on or before {today_cst}")
    return max(candidates)


def _expand_dataset_tokens(tokens: list[str]) -> set[str]:
    out: set[str] = set()
    mapping = {
        "all": {
            "reference",
            "status_snapshot",
            "stock_bars",
            "adj_factors",
            "stock_dividends",
            "etf_bars",
            "etf_dividends",
            "index_bars",
            "limits",
        },
        "reference": {"reference"},
        "status_snapshot": {"status_snapshot"},
        "status": {"status_snapshot", "limits"},
        "stocks": {"stock_bars", "adj_factors", "stock_dividends"},
        "etfs": {"etf_bars", "etf_dividends"},
        "indices": {"index_bars"},
        "limits": {"limits"},
        "limit_status": {"limits"},
        "bars": {"stock_bars", "etf_bars", "index_bars"},
        "factors": {"adj_factors", "etf_dividends", "stock_dividends"},
    }
    for ds in (
        "stock_bars",
        "adj_factors",
        "stock_dividends",
        "etf_bars",
        "etf_dividends",
        "index_bars",
    ):
        mapping[ds] = {ds}
    for raw in tokens or ["all"]:
        for tok in str(raw).split(","):
            tok = tok.strip()
            if not tok:
                continue
            if tok not in mapping:
                raise QuantlabError(
                    f"unknown sync-all dataset token {tok!r}; use all, reference, stocks, "
                    "etfs, indices, status, limits, bars, factors, or explicit dataset names"
                )
            out |= mapping[tok]
    return out


def build_universe(store: DataStore, options: FullMarketOptions) -> dict[str, Any]:
    """Resolve the symbol universe from the warehouse reference snapshots."""
    stock_list = store.read_dataset("stock_list")
    delistings = store.read_dataset("delistings")
    current_syms = set(stock_list["symbol"].to_list()) if stock_list.height else set()
    delisted_syms = set(delistings["symbol"].to_list()) if delistings.height else set()
    delisted_only = sorted(delisted_syms - current_syms)

    if options.stock_symbols:
        stocks = normalize_symbols(options.stock_symbols)
    else:
        stocks = sorted(current_syms | (delisted_syms if options.include_delisted else set()))
    if options.stock_limit is not None and options.stock_limit > 0:
        stocks = stocks[: options.stock_limit]

    etfs = normalize_symbols(options.etf_symbols) if options.etf_symbols else [
        code for code, _ in DEFAULT_ETFS
    ]
    indices = normalize_symbols(options.index_symbols) if options.index_symbols else [
        code for code, _ in DEFAULT_INDICES
    ]
    return {
        "stocks": stocks,
        "etfs": etfs,
        "indices": indices,
        "current_stock_count": len(current_syms),
        "delisted_count": len(delisted_syms),
        "delisted_only_count": len(delisted_only),
        "selected_delisted_count": sum(1 for s in stocks if s in delisted_only),
        "etf_names": {code: name for code, name in DEFAULT_ETFS},
        "index_names": {code: name for code, name in DEFAULT_INDICES},
    }


def _job_progress(store: DataStore, job_id: str | None, state: dict[str, Any]) -> None:
    if not job_id:
        return
    state["updated_at"] = now_iso()
    store.db.update_job(job_id, progress=state, heartbeat_at=now_iso())


def run_sync_all(
    store: DataStore,
    provider: Any,
    options: FullMarketOptions,
    *,
    today_fn: Any = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Execute a full-market (or staged) sync and return a combined summary."""
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    job_id = job_id or f"syncall_{stamp}_{uuid.uuid4().hex[:6]}"
    tokens = _expand_dataset_tokens(options.datasets)
    start = options.start
    if options.update_mode:
        if options.refresh_days == 0:
            options.refresh_days = 5
        if not options.datasets or options.datasets == ["all"]:
            tokens = {
                "reference",
                "status_snapshot",
                "stock_bars",
                "adj_factors",
                "stock_dividends",
                "etf_bars",
                "etf_dividends",
                "index_bars",
                "limits",
            }

    started_at = now_iso()
    state: dict[str, Any] = {
        "job_id": job_id,
        "started_at": started_at,
        "phase": "starting",
        "completed": 0,
        "total": 0,
        "elapsed_s": 0.0,
        "eta_s": None,
        "counts": {},
        "phases_done": [],
        "current_phase": None,
    }
    _job_progress(store, job_id, state)
    t0 = time.monotonic()
    phase_summaries: list[dict[str, Any]] = []
    progress_offset = {"completed": 0, "total": 0}

    def _make_cb(phase_name: str):
        def cb(info: dict[str, Any]) -> None:
            state["phase"] = phase_name
            state["current_phase"] = info
            state["completed"] = progress_offset["completed"] + info["completed"]
            state["total"] = progress_offset["total"] + info["total"]
            state["counts"] = info.get("counts", {})
            state["elapsed_s"] = round(time.monotonic() - t0, 1)
            state["eta_s"] = info.get("eta_s")
            _job_progress(store, job_id, state)

        return cb

    _today_fn = today_fn or (lambda: utc_now().date())

    def _run_phase(name: str, opts: SyncOptions) -> dict[str, Any]:
        cb = _make_cb(name)
        summary = run_sync(
            store,
            provider,
            opts,
            today_fn=_today_fn,
            progress_cb=cb,
            phase_label=name,
        )
        progress_offset["completed"] = state["completed"]
        progress_offset["total"] = max(state["total"], state["completed"])
        phase_summaries.append(
            {
                "phase": name,
                "run_id": summary["run_id"],
                "status": summary["status"],
                "counts": summary["counts"],
                "tasks_total": summary["tasks_total"],
                "data_version": summary["data_version"],
            }
        )
        state["phases_done"].append(name)
        _job_progress(store, job_id, state)
        return summary

    try:
        # Phase 1: reference + status snapshots (needed for the universe).
        if tokens & {"reference", "status_snapshot"}:
            phase_datasets: list[str] = []
            if "reference" in tokens:
                phase_datasets.append("reference")
            if "status_snapshot" in tokens:
                phase_datasets.extend(["st_status", "suspensions"])
            if phase_datasets:
                _run_phase(
                    PHASE_REFERENCE,
                    SyncOptions(
                        datasets=phase_datasets,
                        full=options.full,
                        resume=options.resume,
                        refresh_factors=options.refresh_factors,
                        failed_only=options.failed_only,
                        concurrency=1,
                        limit_days=options.limit_days,
                    ),
                )
        elif not store.has_rows("trade_calendar"):
            _run_phase(
                PHASE_REFERENCE,
                SyncOptions(
                    datasets=["trade_calendar"],
                    resume=options.resume,
                    failed_only=options.failed_only,
                    concurrency=1,
                ),
            )

        # Determine end date = latest closed trading day when not specified.
        calendar = store.read_dataset("trade_calendar")
        trade_dates = [d for d in calendar["trade_date"].to_list() if d is not None]
        if options.end is not None:
            end = options.end
        else:
            if today_fn is not None:
                # Test-injectable clock: treat the date itself as closed.
                today_value = today_fn()
                eligible = [d for d in trade_dates if d <= today_value]
                if not eligible:
                    raise QuantlabError("no trading day on or before the requested end")
                end = max(eligible)
            else:
                end = latest_closed_trading_day(trade_dates, utc_now())
        if start > end:
            raise QuantlabError(f"start {start} is after end {end}")

        # Phase 2: market data over the universe.
        universe = build_universe(store, options)
        market_datasets: list[str] = [
            ds
            for ds in (
                "stock_bars",
                "adj_factors",
                "stock_dividends",
                "etf_bars",
                "etf_dividends",
                "index_bars",
            )
            if ds in tokens
        ]
        if market_datasets:
            opts_market = SyncOptions(
                datasets=market_datasets,
                stock_symbols=universe["stocks"]
                if any(d in market_datasets for d in ("stock_bars", "adj_factors", "stock_dividends"))
                else [],
                etf_symbols=universe["etfs"]
                if any(d in market_datasets for d in ("etf_bars", "etf_dividends"))
                else [],
                index_symbols=universe["indices"] if "index_bars" in market_datasets else [],
                start=start,
                end=end,
                full=options.full,
                resume=options.resume,
                refresh_days=options.refresh_days,
                refresh_factors=options.refresh_factors,
                failed_only=options.failed_only,
                concurrency=options.concurrency,
                limit_days=options.limit_days,
            )
            _run_phase(PHASE_UNIVERSE, opts_market)

        # Phase 3: recent limit pools (provider retention window only).
        if "limits" in tokens:
            limit_start = max(start, end - dt.timedelta(days=35))
            _run_phase(
                PHASE_LIMITS,
                SyncOptions(
                    datasets=["limit_status"],
                    start=limit_start,
                    end=end,
                    resume=options.resume,
                    failed_only=options.failed_only,
                    concurrency=options.concurrency,
                    limit_days=options.limit_days,
                ),
            )

        # Combined status.
        counts: dict[str, int] = {}
        statuses: set[str] = set()
        for ps in phase_summaries:
            statuses.add(ps["status"])
            for k, v in ps["counts"].items():
                counts[k] = counts.get(k, 0) + v
        if "failed" in statuses:
            overall = "failed"
        elif "partial" in statuses:
            overall = "partial"
        else:
            overall = "succeeded"
        data_version = store.compute_data_version(
            record=True,
            note=f"data sync-all job {job_id}",
        )
        state["phase"] = "finished"
        state["elapsed_s"] = round(time.monotonic() - t0, 1)
        state["eta_s"] = 0.0
        state["completed"] = state["total"]
        state["counts"] = counts
        _job_progress(store, job_id, state)
        summary = {
            "job_id": job_id,
            "command": "data update" if options.update_mode else "data sync-all",
            "status": overall,
            "data_version": data_version,
            "start": str(start),
            "end": str(end),
            "concurrency": options.concurrency,
            "resume": options.resume,
            "failed_only": options.failed_only,
            "update_mode": options.update_mode,
            "universe": {
                "stocks": len(universe["stocks"]),
                "etfs": len(universe["etfs"]),
                "indices": len(universe["indices"]),
                "current_stock_count": universe["current_stock_count"],
                "delisted_count": universe["delisted_count"],
                "delisted_only_count": universe["delisted_only_count"],
                "selected_delisted_count": universe["selected_delisted_count"],
            },
            "phases": phase_summaries,
            "counts": counts,
            "state": state,
            "finished_at": now_iso(),
        }
        reports_dir = store.data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / f"sync_all_{job_id}.json"
        report_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        summary["report_path"] = str(report_path)
        # Persist a compact summary in runs/jobs for status queries.
        # (Individual phase runs are already recorded in `runs`.)
        return summary
    except Exception as exc:  # noqa: BLE001
        state["phase"] = "failed"
        state["elapsed_s"] = round(time.monotonic() - t0, 1)
        state["error"] = f"{type(exc).__name__}: {exc}"
        _job_progress(store, job_id, state)
        raise
