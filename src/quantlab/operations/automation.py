"""Phase 7.1 daily automation loop: one command runs the full forward chain.

Chain (``daily run --date auto --mode forward``):

market time check -> trading-day check -> missing trading-day check -> resume
unfinished runs -> incremental update of stock bars -> index bars -> reference
data (as needed) -> dataset readiness/integrity -> paper fills -> valuation ->
settlement -> reconciliation -> evaluate matured forward signals -> generate
new legal forward signals -> next-rebalance-day orders -> risk check -> daily
report -> dashboard -> run audit summary.

No broker, no real orders, no external services.  Replay mode remains strictly
isolated.  Failures keep the run record and step checkpoints; completed steps
are never re-executed on retry.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from quantlab.operations.logs import get_logger, set_current_trace
from quantlab.operations.readiness import (
    REQUIRED_INDEX_SYMBOLS,
    NonRetryableUpdateError,
    assess_readiness,
    validate_calendar,
)
from quantlab.paper.db import PaperStore
from quantlab.paper.pipeline import (
    MODE_FORWARD,
    MODE_REPLAY,
    DailyPipeline,
    PipelineConfig,
)
from quantlab.paper.protocol import default_paper_store
from quantlab.paper.scheduler import SingleInstanceLock, append_log, lock_path, write_heartbeat
from quantlab.paper.util import atomic_write_text, iso_ts

logger = get_logger("daily_automation")


def make_default_updater(store: Any, *, concurrency: int = 4, rate_limit_s: float = 0.0):
    """Build the real incremental updater used in FORWARD_PAPER automation.

    The provider is imported lazily so offline tests never touch the network
    unless an update is actually required.  Returned ``partial``/``failed``
    sync summaries are converted into explicit failures so bounded retries,
    exponential backoff and per-symbol failed-only recovery actually run; the
    first attempt fetches the normal incremental window, retries set
    ``failed_only=True`` to refetch only failed/partial tasks from checkpoints.
    """

    attempts: dict[tuple[str, str], int] = {}

    def updater(day: dt.date, dataset: str) -> dict[str, Any]:
        from quantlab.data.fullmarket import FullMarketOptions, run_sync_all
        from quantlab.providers.akshare_provider import AKShareProvider
        from quantlab.providers.call import RateLimiter, RetryConfig

        mapping: dict[str, tuple[list[str], dict[str, Any]]] = {
            "stock_bars": (["stock_bars"], {}),
            "index_bars": (["index_bars"], {"index_symbols": list(REQUIRED_INDEX_SYMBOLS)}),
            "reference": (["reference"], {}),
            "status_snapshot": (["status_snapshot"], {}),
            "corporate_actions": (["adj_factors", "stock_dividends"], {}),
        }
        if dataset not in mapping:
            raise NonRetryableUpdateError(f"unsupported update dataset {dataset!r}")
        tokens, extra = mapping[dataset]
        attempt_key = (day.isoformat(), dataset)
        attempt_no = attempts.get(attempt_key, 0) + 1
        attempts[attempt_key] = attempt_no
        provider = AKShareProvider(retry=RetryConfig(), limiter=RateLimiter(rate_limit_s))
        opts = FullMarketOptions(
            update_mode=True, datasets=tokens, start=dt.date(2015, 1, 1), end=day,
            refresh_days=5, concurrency=concurrency, resume=True,
            failed_only=(attempt_no > 1),
            refresh_factors=(dataset in ("corporate_actions", "reference")), **extra,
        )
        try:
            summary = run_sync_all(store, provider, opts, today_fn=lambda: day)
        except (ValueError, KeyError) as exc:
            raise NonRetryableUpdateError(f"non-retryable update configuration error: {exc}") from exc
        counts = dict(summary.get("counts") or {})
        status = str(summary.get("status") or "unknown").lower()
        failed = int(counts.get("failed") or 0) + int(counts.get("partial") or 0)
        result = {
            "dataset": dataset,
            "status": status,
            "job_id": summary.get("job_id"),
            "data_version": summary.get("data_version"),
            "counts": counts,
            "failed_tasks": failed,
            "finished_at": summary.get("finished_at"),
            "provider_publish_time": summary.get("finished_at"),
            "latency_s": (summary.get("state") or {}).get("elapsed_s"),
            "attempt": attempt_no,
            "failed_only_recovery": attempt_no > 1,
            "retryable": True,
        }
        known_status = status in ("succeeded", "partial", "failed")
        if status in ("failed", "partial") or failed > 0:
            result["status"] = "failed" if status == "failed" else "partial"
            result["failed_tasks"] = failed or 1
            # explicit failure classification: provider/task failures are retryable unless the
            # sync summary explicitly marks them non-retryable; unknown statuses are not retried.
            result["retryable"] = bool(known_status and summary.get("retryable", True) is not False)
        elif not known_status:
            result["status"] = "failed"
            result["failed_tasks"] = 1
            result["retryable"] = False
        return result

    return updater


def build_pipeline(
    store: Any,
    *,
    mode: str = "forward",
    broker_model: str = "THEORETICAL_OPEN",
    isolated_db: str | None = None,
    paper_store: PaperStore | None = None,
    auto_update: bool = True,
    updater: Any = None,
    compute_signals: bool = True,
    now_fn: Any = None,
    allow_before_close: bool = False,
    update_max_attempts: int = 3,
    update_base_delay_s: float = 1.0,
    update_max_delay_s: float = 30.0,
    update_sleep_fn: Any = None,
) -> DailyPipeline:
    m = MODE_FORWARD if mode == "forward" else MODE_REPLAY
    if paper_store is None:
        if m == MODE_REPLAY:
            if not isolated_db:
                raise ValueError("replay mode requires --isolated-db PATH (never uses production paper DB)")
            paper_store = PaperStore(isolated_db)
        else:
            paper_store = default_paper_store(store)
    if updater is None and auto_update and m == MODE_FORWARD:
        updater = make_default_updater(store)
    cfg = PipelineConfig(
        broker_model=broker_model, compute_signals=compute_signals,
        auto_update=bool(auto_update and m == MODE_FORWARD),
        now_fn=now_fn, allow_before_close=allow_before_close,
        update_max_attempts=update_max_attempts, update_base_delay_s=update_base_delay_s,
        update_max_delay_s=update_max_delay_s, update_sleep_fn=update_sleep_fn,
    )
    return DailyPipeline(store, paper_store=paper_store, mode=m, config=cfg, updater=updater)


def _days_to_run(
    pipe: DailyPipeline,
    target_day: dt.date,
    *,
    auto_catch_up: bool,
    catch_up: bool,
    catch_up_from: str | None,
    max_catch_up_days: int = 10,
) -> list[dt.date]:
    calendar = pipe.data.calendar()
    records = pipe._open_run_records(target_day, calendar)
    days: list[dt.date] = []
    if records["unfinished_runs"]:
        earliest = dt.date.fromisoformat(str(records["unfinished_runs"][0]["run_date"])[:10])
        if earliest <= target_day:
            days.append(earliest)
    if catch_up:
        missed = pipe._missed_days(target_day, catch_up_from)
    elif auto_catch_up:
        missed = [dt.date.fromisoformat(x) for x in records["missing_trading_days"]]
    else:
        missed = []
    if max_catch_up_days and max_catch_up_days > 0 and len(missed) > max_catch_up_days:
        missed = missed[-max_catch_up_days:]
    days.extend(missed)
    days.append(target_day)
    out: list[dt.date] = []
    for d in days:
        if d not in out:
            out.append(d)
    return out


def _post_run(pipe: DailyPipeline, res: dict[str, Any], *, trace_id: str | None, auto_backup: bool = True) -> dict[str, Any]:
    post: dict[str, Any] = {}
    run_id = res.get("run_id")
    audit = None
    if trace_id:
        set_current_trace(trace_id)
    try:
        if res.get("status") not in ("FAILED", "NO_TRADING_DAY", "WAITING_FOR_MARKET_CLOSE"):
            from quantlab.paper.dashboard import generate_dashboard

            dash = generate_dashboard(pipe.paper_store, pipe.store, mode=pipe.mode)
            post["dashboard"] = {k: dash.get(k) for k in ("html", "n_accounts", "has_real_trading_data", "mode")}
            audit = pipe.audit(run_id=run_id) if run_id else None
            post["audit"] = {k: audit.get(k) for k in ("ok", "issues", "run_id", "status")} if audit else None
            logger.info("post_run_complete", trace_id=trace_id, stage="report", run_id=run_id, dashboard_ok=True, audit_ok=bool(audit and audit.get("ok")))
    except Exception as exc:  # noqa: BLE001
        post["error"] = f"{type(exc).__name__}: {exc}"
        logger.error("post_run_failed", trace_id=trace_id, stage="report", run_id=run_id, error=post["error"])
    # --- daily backup: ONLY after a genuinely completed trading day (never on WAITING_FOR_DATA / failed / partial runs)
    run_status = str(res.get("status") or "")
    completed = run_status in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    if auto_backup and pipe.mode == MODE_FORWARD and completed and res.get("run_date"):
        try:
            from quantlab.operations.backup import create_backup

            day_s = str(res.get("run_date"))[:10]
            bid = f"backup_daily_{day_s.replace('-', '')}"
            existing = Path(pipe.store.settings.artifacts_dir) / "backups" / bid
            if existing.exists():
                post["backup"] = {"status": "ALREADY_EXISTS", "backup_id": bid, "idempotent_skip": True}
            else:
                b = create_backup(pipe.store, label=f"daily_after_{day_s}", backup_id=bid)
                post["backup"] = {k: b.get(k) for k in ("status", "backup_id", "n_files", "data_version", "created_at")} | {"verification_ok": bool((b.get("verification") or {}).get("ok"))}
        except Exception as exc:  # noqa: BLE001
            post["backup"] = {"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
            logger.error("post_run_backup_failed", trace_id=trace_id, stage="backup", run_id=run_id, error=post["backup"]["error"])
    elif auto_backup and pipe.mode == MODE_FORWARD:
        post["backup"] = {"status": "SKIPPED_NOT_COMPLETED", "run_status": run_status, "reason": "daily backup is created only after the trading day is fully settled (COMPLETED / COMPLETED_WITH_WARNINGS); a later resumed run will create it"}
    # --- unified run manifest (version provenance; never retroactively fabricated; resumed runs append a revision)
    if run_id:
        try:
            from quantlab.operations.run_manifest import (
                EXECUTION_MODEL_VERSION,
                record_run_manifest,
            )

            row = pipe.paper_store.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (run_id,)) or {}
            meta: dict[str, Any] = {}
            try:
                meta = json.loads(row.get("meta_json") or "{}")
            except Exception:  # noqa: BLE001
                meta = {}
            hb = None
            try:
                from quantlab.paper.scheduler import read_heartbeat

                hb = read_heartbeat(pipe.store)
            except Exception:  # noqa: BLE001
                hb = None
            warnings: list[str] = []
            if run_status == "COMPLETED_WITH_WARNINGS":
                warnings.append("run completed with warnings")
            for issue in ((audit or {}).get("issues") or [])[:10]:
                warnings.append(str(issue)[:200])
            if (post.get("backup") or {}).get("status") == "FAILED":
                warnings.append(f"backup failed: {(post.get('backup') or {}).get('error')}")
            accounts_versions: list[str] = []
            try:
                rows_v = pipe.paper_store.fetchall("SELECT DISTINCT strategy_version FROM accounts ORDER BY strategy_version") or []
                accounts_versions = [str(r["strategy_version"]) for r in rows_v if isinstance(r, dict) and r.get("strategy_version")]
            except Exception:  # noqa: BLE001
                accounts_versions = []
            strategy_version = ", ".join(accounts_versions) if accounts_versions else None
            manifest = record_run_manifest(
                pipe.store,
                run_id=str(run_id),
                run_type="DAILY_RUN",
                trigger=str((hb or {}).get("detail", {}).get("trigger") or "daily_pipeline"),
                status=run_status,
                start_time=row.get("started_at"),
                end_time=row.get("finished_at"),
                data_version=row.get("data_version") or res.get("data_version"),
                strategy_version=strategy_version,
                config_hash=row.get("config_hash"),
                execution_model_version=EXECUTION_MODEL_VERSION,
                input_snapshot={"mode": pipe.mode, "run_date": res.get("run_date"), "data_version": row.get("data_version") or res.get("data_version"), "n_steps_completed": meta.get("n_steps_completed"), "protocol": meta.get("protocol")},
                output_artifacts=(
                    (["dashboard.html"] if post.get("dashboard") else [])
                    + (["audit"] if post.get("audit") is not None else [])
                    + ["automation_summary.json"]
                ),
                warnings=warnings,
                error_reason=row.get("error"),
                update=True,
            )
            post["manifest"] = {k: manifest.get(k) for k in ("run_id", "run_type", "status", "code_version", "data_version", "config_hash", "inferred", "created_at")} | {"updates": len(manifest.get("updates") or []), "version_provenance": manifest.get("version_provenance")}
        except Exception as exc:  # noqa: BLE001
            post["manifest"] = {"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
    root = pipe.paper_store.path.parent / "runs"
    root.mkdir(parents=True, exist_ok=True)
    stamp = str(res.get("run_date") or "unknown")
    path = root / f"automation_{stamp}.json"
    summary = {
        "schema": "quantlab.daily_automation_summary.v1",
        "generated_at": iso_ts(),
        "mode": pipe.mode,
        "run_id": run_id,
        "run_date": res.get("run_date"),
        "status": res.get("status"),
        "trace_id": trace_id,
        "post_run": post,
    }
    try:
        atomic_write_text(path, json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
        post["automation_summary_path"] = str(path)
    except Exception:  # noqa: BLE001
        pass
    if trace_id:
        set_current_trace(None)
    return post


def run_daily_automation(
    store: Any,
    *,
    run_date: str | dt.date = "auto",
    mode: str = "forward",
    dry_run: bool = False,
    catch_up: bool = False,
    catch_up_from: str | None = None,
    auto_catch_up: bool = True,
    resume_unfinished: bool = True,
    auto_update: bool = True,
    updater: Any = None,
    broker_model: str = "THEORETICAL_OPEN",
    isolated_db: str | None = None,
    paper_store: PaperStore | None = None,
    compute_signals: bool = True,
    now_fn: Any = None,
    allow_before_close: bool = False,
    update_max_attempts: int = 3,
    update_base_delay_s: float = 1.0,
    update_max_delay_s: float = 30.0,
    update_sleep_fn: Any = None,
    post_run: bool = True,
    max_catch_up_days: int = 10,
    auto_backup: bool = False,
) -> dict[str, Any]:
    """Run the full daily automation loop (resume unfinished, catch up, post-run artifacts)."""
    pipe = build_pipeline(
        store, mode=mode, broker_model=broker_model, isolated_db=isolated_db,
        paper_store=paper_store, auto_update=auto_update, updater=updater,
        compute_signals=compute_signals, now_fn=now_fn, allow_before_close=allow_before_close,
        update_max_attempts=update_max_attempts, update_base_delay_s=update_base_delay_s,
        update_max_delay_s=update_max_delay_s, update_sleep_fn=update_sleep_fn,
    )
    target = pipe._resolve_date(run_date)
    if dry_run:
        return {"status": "DRY_RUN", "plan": pipe.plan(target.isoformat())}
    days = _days_to_run(pipe, target, auto_catch_up=auto_catch_up, catch_up=catch_up, catch_up_from=catch_up_from, max_catch_up_days=max_catch_up_days) if (resume_unfinished or auto_catch_up or catch_up) else [target]
    results: list[dict[str, Any]] = []
    for day in days:
        res = pipe.run(run_date=day)
        results.append(res)
        st = res.get("status")
        if st == "FAILED":
            break
        if str(st).startswith("WAITING"):
            # data not yet ready for this day: do not process later days which depend on it
            break
    final = results[-1]
    trace = final.get("trace_id")
    if len(results) == 1:
        out = dict(final)
        out["automation"] = {
            "days_considered": [d.isoformat() for d in days],
            "days_run": [r.get("run_date") for r in results],
            "auto_update": bool(pipe.config.auto_update),
            "resumed_unfinished": len(days) > 1 and str(final.get("run_date")) != target.isoformat(),
            "max_catch_up_days": max_catch_up_days,
        }
        if post_run and pipe.mode == MODE_FORWARD:
            out["post_run"] = _post_run(pipe, final, trace_id=trace, auto_backup=auto_backup)
        return out
    out = {
        "schema": "quantlab.paper_daily_catch_up.v1",
        "status": "CATCH_UP_DONE" if len(results) == len(days) and not str(final.get("status")).startswith("WAITING") and final.get("status") != "FAILED" else "CATCH_UP_INCOMPLETE",
        "run_date": target.isoformat(),
        "mode": pipe.mode,
        "dates": [r.get("run_date") for r in results],
        "remaining_days": [d.isoformat() for d in days[len(results):]],
        "results": results,
        "last": final,
        "trace_id": trace,
    }
    if post_run and pipe.mode == MODE_FORWARD:
        out["post_run"] = _post_run(pipe, final, trace_id=trace, auto_backup=auto_backup)
    return out


def run_with_lock(store: Any, fn: Any, *, trigger: str, detail: dict[str, Any] | None = None, timeout_s: float | None = None) -> dict[str, Any]:
    """Run ``fn()`` under the single-instance scheduler lock with heartbeat + log.

    ``timeout_s`` (from scheduler config ``timeout_minutes``) is enforced with SIGALRM on the
    main thread: on timeout the run aborts (heartbeat TIMEOUT, lock released, status TIMEOUT).
    """
    lock = SingleInstanceLock(lock_path(store))
    if not lock.acquire():
        return {
            "schema": "quantlab.daily_automation_lock.v1",
            "status": "DUPLICATE_SKIPPED",
            "reason": "another daily run holds the single-instance lock",
            "lock": str(lock_path(store)),
        }
    write_heartbeat(store, run_id="pending", status="running", detail={"trigger": trigger, **(detail or {})})
    append_log(store, f"{trigger} start {json.dumps(detail or {}, sort_keys=True, default=str)}")
    timer_armed = False
    old_handler: Any = None
    import threading

    if timeout_s and timeout_s > 0 and hasattr(__import__("signal"), "SIGALRM") and threading.current_thread() is threading.main_thread():
        import signal as _signal

        def _on_alarm(signum: int, frame: Any) -> None:  # noqa: ARG001
            raise TimeoutError(f"daily run exceeded timeout_minutes ({timeout_s / 60.0:.2f} min)")

        old_handler = _signal.signal(_signal.SIGALRM, _on_alarm)
        _signal.setitimer(_signal.ITIMER_REAL, float(timeout_s))
        timer_armed = True
    try:
        res = fn()
        write_heartbeat(store, run_id=res.get("run_id") or "automation", status=str(res.get("status")), detail={"trigger": trigger, **(detail or {})})
        append_log(store, f"{trigger} end status={res.get('status')}")
        return res
    except TimeoutError as exc:
        out = {"schema": "quantlab.daily_automation_lock.v1", "status": "TIMEOUT", "error": str(exc), "timeout_s": timeout_s, "trigger": trigger}
        write_heartbeat(store, run_id="timeout", status="TIMEOUT", detail={"trigger": trigger, "error": str(exc), "timeout_s": timeout_s, **(detail or {})})
        append_log(store, f"{trigger} TIMEOUT error={exc}")
        return out
    except Exception as exc:  # noqa: BLE001
        write_heartbeat(store, run_id="error", status="failed", detail={"trigger": trigger, "error": f"{type(exc).__name__}: {exc}", **(detail or {})})
        append_log(store, f"{trigger} FAILED error={type(exc).__name__}: {exc}")
        raise
    finally:
        if timer_armed:
            import signal as _signal

            _signal.setitimer(_signal.ITIMER_REAL, 0)
            if old_handler is not None:
                _signal.signal(_signal.SIGALRM, old_handler)
        lock.release()


def recover_post_run(store: Any, *, run_date: str | dt.date, paper_store: PaperStore, mode: str = "forward") -> dict[str, Any]:
    """Idempotently regenerate dashboard/audit/automation summary for a completed run (crash after COMPLETED)."""
    day = run_date if isinstance(run_date, dt.date) else dt.date.fromisoformat(str(run_date)[:10])
    day_s = day.isoformat()
    path = paper_store.path.parent / "runs" / f"automation_{day_s}.json"
    run_mode = "FORWARD_PAPER" if mode == "forward" else "HISTORICAL_REPLAY"
    run_id = f"day_{run_mode.lower()}_{day_s.replace('-', '')}"
    if path.exists():
        return {"status": "POST_RUN_PRESENT", "run_id": run_id, "path": str(path), "recovered": False}
    run = paper_store.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (run_id,))
    if run is None or run["status"] not in ("COMPLETED", "COMPLETED_WITH_WARNINGS"):
        return {"status": "NOT_RECOVERABLE", "run_id": run_id, "reason": "run not completed"}
    pipe = build_pipeline(store, mode=mode, paper_store=paper_store, auto_update=False, compute_signals=False)
    res = {"run_id": run_id, "run_date": day_s, "status": run["status"], "mode": run_mode}
    post = _post_run(pipe, res, trace_id=f"tr_{run_id}")
    post["run_id"] = run_id
    return {"status": "POST_RUN_RECOVERED", "run_id": run_id, "path": str(path), "recovered": True, "post_run": post}


def daily_doctor(store: Any, *, paper_store: PaperStore | None = None, now: dt.datetime | None = None) -> dict[str, Any]:
    """Pre-flight diagnostics for the daily automation loop."""
    from quantlab.operations.readiness import write_readiness_report
    from quantlab.paper.data import MarketData
    from quantlab.paper.scheduler import read_heartbeat, scheduler_doctor
    from quantlab.paper.util import CST

    ps = paper_store or default_paper_store(store)
    data = MarketData(store)
    calendar = data.calendar()
    now_cst = (now.astimezone(CST) if now is not None and now.tzinfo else (now.replace(tzinfo=CST) if isinstance(now, dt.datetime) else dt.datetime.now(dt.UTC).astimezone(CST)))
    today = now_cst.date()
    past = [d for d in calendar if d <= today]
    expected = past[-1] if past else today
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: Any = None, severity: str = "ERROR") -> None:
        checks.append({"check": name, "ok": bool(ok), "severity": "OK" if ok else severity, "detail": detail})

    cal = validate_calendar(store, reference_year=max(2026, today.year))
    add("trade_calendar_valid", cal["ok"], cal.get("issues"), severity="WARN")
    readiness = assess_readiness(store, expected, now=now_cst)
    add("dataset_readiness_ready", readiness["overall_status"] == "READY", {k: v["readiness_status"] for k, v in readiness["datasets"].items()}, severity="WARN")
    import contextlib

    with contextlib.suppress(Exception):
        write_readiness_report(store, readiness)
    add("market_time_check", True, {"now_cst": now_cst.isoformat(), "expected_date": expected.isoformat()})
    try:
        n_acc = ps.scalar("SELECT COUNT(*) FROM accounts")
        n_runs = ps.scalar("SELECT COUNT(*) FROM daily_runs")
        add("paper_db_readable", True, {"accounts": n_acc, "daily_runs": n_runs})
        latest = ps.fetchall("SELECT run_id, run_date, status FROM daily_runs WHERE mode='FORWARD_PAPER' ORDER BY run_date DESC LIMIT 3")
        add("no_stale_running_run", not any(r["status"] == "RUNNING" for r in latest), latest, severity="WARN")
    except Exception as exc:  # noqa: BLE001
        add("paper_db_readable", False, f"{type(exc).__name__}: {exc}")
    fdb = Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"
    add("forward_ledger_present", fdb.exists(), str(fdb), severity="WARN")
    from quantlab.operations.backup import backup_status

    bstat = backup_status(store)
    latest_b = bstat.get("latest_backup")
    latest_v = bstat.get("latest_verification") or {}
    add(
        "valid_phase7_1_backup_verified",
        bool(bstat.get("valid_phase7_1_backup")),
        {"latest_backup": (latest_b or {}).get("backup_id"), "format": (latest_b or {}).get("format"), "verification_ok": latest_v.get("ok"), "issues": (latest_v.get("issues") or [])[:2]},
        severity="WARN",
    )
    pre = sorted((Path(store.settings.artifacts_dir) / "backups").glob("phase7_1_pre_*")) if (Path(store.settings.artifacts_dir) / "backups").exists() else []
    add("legacy_pre_phase7_1_backup_present", bool(pre), {"names": [b.name for b in pre][-3:], "note": "legacy simplified manifest is not a verified 7.1 backup"}, severity="INFO")
    try:
        sch = scheduler_doctor(store, ps)
        add("scheduler_doctor_ok", bool(sch.get("ok")), {"n_checks": sch.get("n_checks"), "n_failed": sch.get("n_failed")}, severity="WARN")
    except Exception as exc:  # noqa: BLE001
        add("scheduler_doctor_ok", False, f"{type(exc).__name__}: {exc}", severity="WARN")
    hb = read_heartbeat(store)
    add("heartbeat", True, hb, severity="INFO")
    errors = [c for c in checks if not c["ok"] and c["severity"] == "ERROR"]
    return {
        "schema": "quantlab.daily_doctor.v1",
        "ok": not errors,
        "time_cst": now_cst.isoformat(),
        "expected_trading_date": expected.isoformat(),
        "readiness": readiness,
        "checks": checks,
        "n_checks": len(checks),
        "n_failed": sum(1 for c in checks if not c["ok"]),
    }
