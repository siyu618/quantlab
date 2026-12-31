"""Operations service: daily pipeline, scheduler, logs, health, backups, parity.

Strictly read-only: SQLite via read-only URI, JSON/JSONL read from artifacts,
manifest file hashes verified with hashlib (never opening backup SQLite in the
web process).  Scheduler installed state is read from the recorded launchd
status — never inferred from configuration.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

from quantlab.web.config import clean_number
from quantlab.web.serializers.common import (
    envelope,
    page_meta,
    paginate,
    sanitize_deep,
    sanitize_text,
    sort_items,
)
from quantlab.web.sqlite_ro import ro_connection, table_exists

SOURCE = "paper ledger + artifacts/{paper,logs,backups} + configs/web/parity_reference.json (read-only)"

STEP_UI_STATUS = {
    "COMPLETED": "SUCCESS",
    "COMPLETED_WITH_WARNINGS": "DEGRADED",
    "DONE": "SUCCESS",
    "SUCCESS": "SUCCESS",
    "SKIPPED": "SKIPPED",
    "SKIPPED_GATE_CLOSED": "SKIPPED",
    "FAILED": "FAILED",
    "ERROR": "FAILED",
    "RUNNING": "RUNNING",
    "IN_PROGRESS": "RUNNING",
    "WAITING": "WAITING",
    "WAITING_FOR_DATA": "WAITING",
    "PENDING": "WAITING",
    "BLOCKED": "BLOCKED",
}

RUN_UI_STATUS = {
    "COMPLETED": "SUCCESS",
    "COMPLETED_WITH_WARNINGS": "DEGRADED",
    "FAILED": "FAILED",
    "RUNNING": "RUNNING",
    "WAITING_FOR_DATA": "WAITING",
    "PENDING": "WAITING",
    "BLOCKED": "BLOCKED",
    "SKIPPED": "SKIPPED",
}

STEP_NAMES = [
    "Calendar Check", "Data Availability", "Incremental Update", "Data Quality Audit", "Corporate Actions",
    "Apply Prior Frozen Orders", "Simulate Executions", "Update Positions", "Settle Trades", "Mark to Market",
    "Account Reconciliation", "Evaluate Matured Forward Predictions", "Compute New Signals", "Freeze Next-Day Predictions",
    "Risk Analysis", "Daily Report", "Archive State",
]


def _ui_status(raw: str | None) -> str:
    return STEP_UI_STATUS.get(str(raw or "").upper(), "WAITING")


def _run_ui_status(raw: str | None) -> str:
    return RUN_UI_STATUS.get(str(raw or "").upper(), "WAITING")


def _open_paper(ctx: Any):
    path = ctx.mode_ctx.paper_db
    if ctx.mode == "DEMO" or not path.exists():
        return None
    con = ro_connection(path, snapshot=True)
    return con


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _safe_paths(obj: Any) -> Any:
    return sanitize_deep(obj)


# ------------------------------------------------------------ overview

def overview(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.operations_overview(ctx)
    health = health_snapshot(ctx)
    sched = scheduler(ctx)
    backups = backup_list(ctx)
    runs = daily_runs(ctx, limit=5)
    logs = logs_list(ctx, limit=5)
    parity_data = parity(ctx)
    health_sections = {}
    for k, v in (health.get("sections") or {}).items():
        health_sections[k] = v.get("state") if isinstance(v, dict) else v
    ops_extra: dict[str, Any] = {}
    try:
        from quantlab.web.services import ops as ops_svc

        snap = ops_svc.ops_snapshot(ctx)
        ops_extra = {
            "runtime": snap.get("runtime"),
            "consistency_state": snap.get("consistency_state"),
            "runtime_warnings": snap.get("runtime_warnings"),
            "daily_operations": snap.get("daily_operations"),
            "data_integrity": snap.get("data_integrity"),
            "forward_tracks": (snap.get("forward_tracks") or {}).get("tracks"),
            "manifests": snap.get("manifests"),
        }
    except Exception:  # noqa: BLE001
        ops_extra = {}
    return envelope(ctx, {
        "available": True,
        "health": {"overall_state": health.get("overall_state"), "sections": health_sections, "run_state": health.get("run_state"), "code_version": health.get("code_version")},
        **ops_extra,
        "daily_runs": {"recent": runs.get("items", []), "total": runs.get("total"), "latest": runs.get("latest")},
        "scheduler": {"installed": sched.get("installed"), "installed_state": sched.get("installed_state"), "heartbeat": sched.get("heartbeat"), "last_run": sched.get("last_run"), "next_plan": sched.get("next_plan"), "consecutive_failures": sched.get("consecutive_failures")},
        "backups": {"n_backups": backups.get("n_backups"), "latest": (backups.get("items") or [None])[0] if backups.get("items") else None},
        "parity": {"overall_status": parity_data.get("overall_status"), "all_passed": parity_data.get("all_passed")},
        "recent_logs": logs.get("items", []),
        "recent_errors": logs.get("error_count", 0),
    }, source=SOURCE)


# ----------------------------------------------------------- daily runs

def _map_steps(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    steps = []
    by_no = {int(r["step_no"]): r for r in rows}
    for no in range(1, 18):
        r = by_no.get(no)
        name = (r or {}).get("step_name") or STEP_NAMES[no - 1]
        raw = (r or {}).get("status") or "NOT_RECORDED"
        steps.append({
            "step_no": no,
            "step_name": name,
            "status": raw,
            "ui_status": _ui_status(raw) if r else "SKIPPED",
            "recorded": r is not None,
            "started_at": (r or {}).get("started_at"),
            "finished_at": (r or {}).get("finished_at"),
            "elapsed_s": clean_number((r or {}).get("elapsed_s")),
            "retry_count": int((r or {}).get("retry_count") or 0),
            "gate_ok": bool((r or {}).get("gate_ok")) if r is not None else None,
            "error_code": (r or {}).get("error_code"),
            "reason": sanitize_text((r or {}).get("reason"), max_len=600),
            "inputs": _safe_paths(_json((r or {}).get("inputs_json"))),
            "outputs": _safe_paths(_json((r or {}).get("outputs_json"))),
            "is_blocked": raw in ("WAITING_FOR_DATA", "BLOCKED", "PENDING"),
            "is_failed": raw in ("FAILED", "ERROR"),
        })
    return steps


def _json(value: Any) -> Any:
    if not value:
        return {}
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:  # noqa: BLE001
        return {}


def _latest_run_failure(con: Any) -> dict[str, Any] | None:
    try:
        r = con.execute("SELECT run_id, run_date, status, finished_at, error FROM daily_runs WHERE status IN ('FAILED','ERROR') ORDER BY run_date DESC LIMIT 1").fetchone()
        return dict(r) if r else None
    except Exception:  # noqa: BLE001
        return None


def _run_detail(con: Any, run: dict[str, Any], layer: str) -> dict[str, Any]:
    rid = str(run["run_id"])
    step_rows = [dict(r) for r in con.execute("SELECT * FROM run_steps WHERE run_id=? ORDER BY step_no", (rid,)).fetchall()] if table_exists(con, "run_steps") else []
    steps = _map_steps(step_rows)
    meta = _json(run.get("meta_json"))
    first_problem = next((s for s in steps if s["is_failed"]), None)
    waiting = next((s for s in steps if s["is_blocked"]), None)
    current = first_problem or waiting or next((s for s in steps if s["ui_status"] == "RUNNING"), None) or next((s for s in steps if s["ui_status"] == "SUCCESS"), None)
    total_elapsed = sum((s.get("elapsed_s") or 0.0) for s in steps)
    return {
        "pipeline_run_id": rid,
        "trading_date": str(run.get("run_date"))[:10],
        "mode": run.get("mode"),
        "status": run.get("status"),
        "ui_status": _run_ui_status(run.get("status")),
        "started_at": run.get("started_at"),
        "completed_at": run.get("finished_at"),
        "duration_s": clean_number(total_elapsed) if step_rows else None,
        "data_version": run.get("data_version") or meta.get("data_version"),
        "config_hash": run.get("config_hash"),
        "protocol": meta.get("protocol"),
        "n_steps_completed": meta.get("n_steps_completed", sum(1 for s in steps if s["ui_status"] == "SUCCESS")),
        "error": sanitize_text(run.get("error"), max_len=500),
        "blocked_reason": (waiting or {}).get("reason") or (first_problem or {}).get("reason") or (sanitize_text(run.get("error"), max_len=500) if run.get("error") else None),
        "current_step": {"step_no": current["step_no"], "step_name": current["step_name"], "status": current["status"], "ui_status": current["ui_status"], "reason": current.get("reason")} if current else None,
        "steps": steps,
        "retries_total": sum(s["retry_count"] for s in steps),
        "n_retries": sum(1 for s in steps if s["retry_count"] > 0),
        "layer": "HISTORICAL_REPLAY" if run.get("mode") == "HISTORICAL_REPLAY" else layer,
        "note": "local daily pipeline; read-only view",
    }


def daily_runs(ctx: Any, *, status: str | None = None, start: str | None = None, end: str | None = None, q: str | None = None, sort: str = "-trading_date", limit: int = 30, offset: int = 0, detail: bool = False) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.daily_runs(ctx, status=status, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset, detail=detail)
    cm = _open_paper(ctx)
    if cm is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "latest": None, "reason": "paper database not found"}, source=SOURCE)
    try:
        with cm as con:
            if not table_exists(con, "daily_runs"):
                return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "latest": None, "reason": "daily_runs table missing"}, source=SOURCE)
            raw = [dict(r) for r in con.execute("SELECT * FROM daily_runs ORDER BY run_date DESC, started_at DESC").fetchall()]
            items = []
            for r in raw:
                d = str(r.get("run_date"))[:10]
                if status and r.get("status") != status:
                    continue
                if start and d < start:
                    continue
                if end and d > end:
                    continue
                if q and q.lower() not in f"{r.get('run_id')} {d} {r.get('status')} {r.get('mode')}".lower():
                    continue
                items.append(_run_detail(con, r, ctx.mode) if detail else _run_brief(con, r, ctx.mode))
    finally:
        pass
    try:
        items = sort_items(items, sort, {"trading_date": "trading_date", "started_at": "started_at", "status": "status", "duration_s": "duration_s", "pipeline_run_id": "pipeline_run_id"}, "-trading_date")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    status_counts: dict[str, int] = {}
    for r in raw:
        status_counts[str(r.get("status"))] = status_counts.get(str(r.get("status")), 0) + 1
    latest_full = None
    if raw:
        with ro_connection(ctx.mode_ctx.paper_db, snapshot=True) as con2:
            latest_full = _run_detail(con2, raw[0], ctx.mode)
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"status": status, "start": start, "end": end, "q": q},
        "sort": sort,
        "status_counts": status_counts,
        "latest": latest_full,
        "layer": ctx.mode,
    }, source=SOURCE)


def _run_brief(con: Any, run: dict[str, Any], layer: str) -> dict[str, Any]:
    rid = str(run["run_id"])
    rows = [dict(r) for r in con.execute("SELECT * FROM run_steps WHERE run_id=? ORDER BY step_no", (rid,)).fetchall()] if table_exists(con, "run_steps") else []
    steps = _map_steps(rows)
    meta = _json(run.get("meta_json"))
    waiting = next((s for s in steps if s["is_blocked"]), None)
    failed = next((s for s in steps if s["is_failed"]), None)
    return {
        "pipeline_run_id": rid,
        "trading_date": str(run.get("run_date"))[:10],
        "mode": run.get("mode"),
        "status": run.get("status"),
        "ui_status": _run_ui_status(run.get("status")),
        "started_at": run.get("started_at"),
        "completed_at": run.get("finished_at"),
        "duration_s": clean_number(sum((s.get("elapsed_s") or 0.0) for s in steps)) if steps else None,
        "data_version": run.get("data_version") or meta.get("data_version"),
        "config_hash": run.get("config_hash"),
        "n_steps_completed": meta.get("n_steps_completed", sum(1 for s in steps if s["ui_status"] == "SUCCESS")),
        "n_steps_total": 17,
        "retries_total": sum(s["retry_count"] for s in steps),
        "error": sanitize_text(run.get("error"), max_len=500),
        "blocked_reason": (waiting or failed or {}).get("reason") or (sanitize_text(run.get("error"), max_len=500) if run.get("error") else None),
        "current_step": {"step_no": (failed or waiting or {}).get("step_no"), "step_name": (failed or waiting or {}).get("step_name"), "ui_status": (failed or waiting or {}).get("ui_status"), "reason": (failed or waiting or {}).get("reason")} if (failed or waiting) else None,
        "steps_summary": [{"step_no": s["step_no"], "step_name": s["step_name"], "ui_status": s["ui_status"], "status": s["status"]} for s in steps],
        "layer": layer,
    }


def daily_run_detail(ctx: Any, run_id: str) -> dict[str, Any] | None:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.daily_run_detail(ctx, run_id)
    cm = _open_paper(ctx)
    if cm is None:
        return None
    with cm as con:
        r = con.execute("SELECT * FROM daily_runs WHERE run_id=?", (run_id,)).fetchone()
        if r is None:
            return None
        item = _run_detail(con, dict(r), ctx.mode)
    return envelope(ctx, {"available": True, "run": item}, source=SOURCE, as_of=item.get("trading_date"))


# ------------------------------------------------------------- scheduler

def scheduler(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.scheduler_status(ctx)
    arts = ctx.mode_ctx.artifacts_dir
    status_doc = _read_json(arts / "paper" / "reports" / "scheduler_status.json") or {}
    doctor_doc = _read_json(arts / "paper" / "reports" / "scheduler_doctor.json") or {}
    heartbeat = _read_json(arts / "paper" / "scheduler" / "heartbeat.json") or status_doc.get("heartbeat") or {}
    cfg = status_doc.get("config") or {}
    lock = status_doc.get("lock") or {}
    if not lock:
        lp = arts / "paper" / "scheduler" / "daily.lock"
        if lp.exists():
            holder = None
            try:
                holder = json.loads(lp.read_text(encoding="utf-8").splitlines()[0])
            except Exception:  # noqa: BLE001
                holder = None
            lock = {"exists": True, "locked": False, "last_holder": json.dumps(holder) if holder else None}
    holder = _json(lock.get("last_holder")) if isinstance(lock.get("last_holder"), str) else (lock.get("last_holder") or {})
    safe_lock = {"exists": lock.get("exists"), "locked": lock.get("locked"), "last_holder": {"pid": holder.get("pid"), "acquired_at": holder.get("acquired_at")} if isinstance(holder, dict) and holder else None}
    # installed state strictly from recorded launchd status; never inferred from config
    installed = status_doc.get("launchd_plist_installed")
    installed_state = "INSTALLED" if installed is True else ("NOT_INSTALLED" if installed is False else "UNKNOWN")
    recent_runs = []
    failures_consecutive = 0
    last_failure = None
    cm = _open_paper(ctx)
    if cm is not None:
        with cm as con:
            if table_exists(con, "daily_runs"):
                rows = [dict(r) for r in con.execute("SELECT run_id, run_date, mode, status, started_at, finished_at, data_version, error FROM daily_runs ORDER BY run_date DESC, started_at DESC").fetchall()]
                for r in rows[:20]:
                    recent_runs.append({"run_id": r["run_id"], "trading_date": str(r["run_date"])[:10], "mode": r["mode"], "status": r["status"], "ui_status": _run_ui_status(r["status"]), "started_at": r["started_at"], "finished_at": r["finished_at"], "data_version": r["data_version"], "error": sanitize_text(r["error"], max_len=300)})
                for r in rows:
                    if r["status"] == "FAILED":
                        if last_failure is None:
                            last_failure = {"run_id": r["run_id"], "trading_date": str(r["run_date"])[:10], "finished_at": r["finished_at"]}
                        if failures_consecutive == len([x for x in rows if x["status"] == "FAILED"][:1]):
                            pass
                    break
                # count consecutive FAILED runs from newest, ignoring WAITING entries
                for r in rows:
                    if r["status"] == "FAILED":
                        failures_consecutive += 1
                    elif r["status"] in ("WAITING_FOR_DATA", "PENDING", "RUNNING"):
                        continue
                    else:
                        break
                last_failure = next(({"run_id": r["run_id"], "trading_date": str(r["run_date"])[:10], "finished_at": r["finished_at"], "error": sanitize_text(r["error"], max_len=300)} for r in rows if r["status"] == "FAILED"), None)
    hb = {
        "present": bool(heartbeat),
        "status": heartbeat.get("status"),
        "run_id": heartbeat.get("run_id"),
        "time_utc": heartbeat.get("time_utc"),
        "time_cst": heartbeat.get("time_cst"),
        "pid": heartbeat.get("pid"),
        "detail": sanitize_deep(heartbeat.get("detail") or {}),
        "age_seconds": None,
    }
    if heartbeat.get("time_utc"):
        try:
            t = dt.datetime.fromisoformat(str(heartbeat["time_utc"]).replace("Z", "+00:00"))
            hb["age_seconds"] = round((dt.datetime.now(dt.UTC) - t).total_seconds(), 1)
        except Exception:  # noqa: BLE001
            pass
    next_plan = status_doc.get("next_retry_times_cst") or cfg.get("times") or []
    last_run = next((r for r in recent_runs if r["status"] != "WAITING_FOR_DATA" and r["status"] not in ("PENDING", "RUNNING")), recent_runs[0] if recent_runs else None)
    return envelope(ctx, {
        "available": bool(status_doc or recent_runs),
        "configured": {
            "label": cfg.get("label") or "com.quantlab.paper.daily",
            "timezone": cfg.get("timezone") or "Asia/Shanghai",
            "times": cfg.get("times") or [],
            "max_retries_per_day": cfg.get("max_retries_per_day"),
            "timeout_minutes": cfg.get("timeout_minutes"),
            "mode": cfg.get("mode"),
            "note": sanitize_text(cfg.get("note"), max_len=500),
        },
        "installed": installed is True,
        "installed_state": installed_state,
        "installed_note": "No launchd timer is installed unless recorded true in scheduler status; configuration does NOT imply installation." if installed is not True else "launchd timer reported installed by scheduler status.",
        "launchd_plist_path": None,
        "last_run": last_run,
        "recent_runs": recent_runs,
        "next_plan": {"retry_times_cst": next_plan, "timezone": cfg.get("timezone") or "Asia/Shanghai", "note": "configured retry plan; actual execution requires a scheduler/service"},
        "heartbeat": hb,
        "auto_update": {"enabled": cfg.get("auto_update"), "editable": False, "note": "read-only workspace — scheduler configuration cannot be changed here; actual enablement is whatever the recorded scheduler config states."},
        "timezone": {"configured": cfg.get("timezone") or "Asia/Shanghai", "system_timezone": status_doc.get("system_timezone"), "doctor_check": next((c for c in doctor_doc.get("checks", []) if c.get("check") == "system_timezone_is_asia_shanghai"), None)},
        "lock": safe_lock,
        "consecutive_failures": failures_consecutive,
        "last_failure": last_failure,
        "doctor": {"ok": doctor_doc.get("ok"), "n_checks": doctor_doc.get("n_checks"), "n_failed": doctor_doc.get("n_failed"), "checks": sanitize_deep([{"check": c.get("check"), "ok": c.get("ok"), "severity": c.get("severity")} for c in doctor_doc.get("checks", [])])},
        "log_tail": _log_tail(arts / "paper" / "scheduler" / "scheduler.log", 20),
        "note": "no timer is installed unless owner authorized; scheduler status never modifies system config",
    }, source="artifacts/paper/reports/scheduler_status.json + heartbeat (read-only)")


def _log_tail(path: Path, n: int = 20) -> list[str]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return [sanitize_text(x, max_len=400) for x in lines[-n:]]
    except Exception:  # noqa: BLE001
        return []


# ----------------------------------------------------------------- logs

def _iter_log_lines(ctx: Any) -> list[dict[str, Any]]:
    if ctx.mode == "DEMO":
        return []
    path = ctx.mode_ctx.artifacts_dir / "logs" / "operations.jsonl"
    if not path.exists():
        return []
    out = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-5000:]
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(rec, dict):
                out.append(rec)
    except Exception:  # noqa: BLE001
        pass
    return out


def _infer_log_mode(rec: dict[str, Any]) -> str:
    """Infer the data-mode scope of a log record (explicit mode first, then run_id prefix)."""
    explicit = str(rec.get("mode") or "").strip().upper()
    if explicit in ("HISTORICAL_REPLAY", "REPLAY"):
        return "HISTORICAL_REPLAY"
    if explicit in ("FORWARD_PAPER", "FORWARD"):
        return "FORWARD_PAPER"
    if explicit in ("DEMO", "SYNTHETIC", "SYNTHETIC_TEST"):
        return "DEMO"
    rid = str(rec.get("run_id") or "").lower()
    if rid.startswith("day_historical_replay") or "historical_replay" in rid:
        return "HISTORICAL_REPLAY"
    if rid.startswith("day_forward_paper") or "forward_paper" in rid:
        return "FORWARD_PAPER"
    return "UNKNOWN"


def _mode_filtered_logs(ctx: Any) -> tuple[list[dict[str, Any]], int, int]:
    """Return logs visible in the active mode: records of that mode + global/unknown telemetry.

    Historical replay logs are never shown in FORWARD_PAPER and forward logs are never
    shown in HISTORICAL_REPLAY.  Records with neither an explicit mode nor an inferable
    run_id prefix are mode-agnostic operations telemetry and are shown in both.
    """
    raw = _iter_log_lines(ctx)
    kept = []
    for r in raw:
        inferred = _infer_log_mode(r)
        if inferred in (ctx.mode, "UNKNOWN"):
            kept.append({**r, "record_mode": inferred})
    return kept, len(raw), len(raw) - len(kept)


def logs_list(ctx: Any, *, q: str | None = None, level: str | None = None, component: str | None = None, event: str | None = None, trace_id: str | None = None, run_id: str | None = None, sort: str = "-ts", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.logs_list(ctx, q=q, level=level, component=component, event=event, trace_id=trace_id, run_id=run_id, sort=sort, limit=limit, offset=offset)
    records, total_in_file, filtered_out = _mode_filtered_logs(ctx)
    levels: dict[str, int] = {}
    components: dict[str, int] = {}
    for r in records:
        levels[str(r.get("level") or "UNKNOWN")] = levels.get(str(r.get("level") or "UNKNOWN"), 0) + 1
        components[str(r.get("component") or "unknown")] = components.get(str(r.get("component") or "unknown"), 0) + 1
    items = []
    for r in records:
        if level and str(r.get("level")).upper() != level.upper():
            continue
        if component and str(r.get("component")) != component:
            continue
        if event and str(r.get("event")) != event:
            continue
        if trace_id and str(r.get("trace_id")) != trace_id:
            continue
        if run_id and str(r.get("run_id")) != run_id:
            continue
        if q:
            ql = q.lower()
            if ql not in json.dumps(r, ensure_ascii=False, default=str).lower():
                continue
        items.append(r)
    reverse = sort.startswith("-")
    key = sort[1:] if reverse else sort
    if key not in ("ts", "level", "component", "event"):
        raise ValueError(f"invalid sort field {sort!r}")
    items.sort(key=lambda x: str(x.get(key) or ""), reverse=reverse)
    page_items, page = paginate(items, limit, offset)
    safe_items = [sanitize_deep(x, max_len=600) for x in page_items]
    return envelope(ctx, {
        "available": bool(records),
        "items": safe_items,
        "n_items": len(safe_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "level": level, "component": component, "event": event, "trace_id": trace_id, "run_id": run_id},
        "sort": sort,
        "facets": {"levels": dict(sorted(levels.items())), "components": dict(sorted(components.items()))},
        "error_count": sum(1 for r in records if str(r.get("level")).upper() == "ERROR"),
        "warning_count": sum(1 for r in records if str(r.get("level")).upper() == "WARNING"),
        "scanned_records": len(records),
        "total_records_in_file": total_in_file,
        "filtered_out_by_mode": filtered_out,
        "mode_filter": {"active_mode": ctx.mode, "records_shown": len(records), "included_scopes": [ctx.mode, "UNKNOWN"], "note": "historical replay logs are hidden in FORWARD_PAPER and forward logs are hidden in HISTORICAL_REPLAY; mode-less records without a mode-inferable run_id are global telemetry"},
        "note": "untrusted log content sanitized (control chars/HTML blocks/paths removed); newest 5000 lines scanned",
    }, source="artifacts/logs/operations.jsonl (read-only)")


def trace(ctx: Any, trace_id: str, *, limit: int = 500) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.trace(ctx, trace_id)
    mode_records, _total, filtered_out = _mode_filtered_logs(ctx)
    records = [r for r in mode_records if str(r.get("trace_id")) == trace_id]
    records.sort(key=lambda x: str(x.get("ts") or ""))
    records = records[:limit]
    return envelope(ctx, {"available": bool(records), "trace_id": trace_id, "items": [sanitize_deep(x, max_len=800) for x in records], "n_items": len(records), "filtered_out_by_mode": filtered_out, "mode_filter": {"active_mode": ctx.mode, "included_scopes": [ctx.mode, "UNKNOWN"]}}, source="artifacts/logs/operations.jsonl (read-only)")


# --------------------------------------------------------------- health

def health_snapshot(ctx: Any, section: str = "all") -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.health(ctx, section)
    from quantlab.operations.health import collect_health
    from quantlab.paper.db import PaperStore
    from quantlab.storage.store import DataStore

    def loader() -> dict[str, Any]:
        store = DataStore(ctx.settings)
        ps = PaperStore(ctx.mode_ctx.paper_db, read_only=True) if ctx.mode_ctx.paper_db.exists() else None
        try:
            h = collect_health(store, section, paper_store=ps)
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "overall_state": "UNKNOWN", "error": f"{type(exc).__name__}: {sanitize_text(str(exc), max_len=300)}", "sections": {}}
        sections = {}
        for k, v in (h.get("sections") or {}).items():
            sections[k] = {
                "state": v.get("state"),
                "summary": sanitize_deep({kk: vv for kk, vv in v.items() if kk not in ("state", "columns", "accounts", "latest_backup")}),
            }
        run_state = h.get("run_state")
        if isinstance(run_state, dict):
            run_state = sanitize_deep(run_state)
        metrics = sanitize_deep(h.get("metrics") or {})
        if isinstance(metrics.get("latest_backup"), dict):
            metrics["latest_backup"] = {k: metrics["latest_backup"].get(k) for k in ("name", "mtime", "manifest_schema", "format", "verification_ok", "verified", "legacy_format", "verification_mode")}
        return {
            "available": True,
            "overall_state": h.get("overall_state"),
            "as_of_cst": h.get("as_of_cst"),
            "generated_at": h.get("generated_at"),
            "sections": sections,
            "section_states": {k: v.get("state") for k, v in sections.items()},
            "run_state": run_state,
            "metrics": metrics,
            "code_version": sanitize_deep(h.get("code_version") or {}),
            "runtime_identity": sanitize_deep(h.get("runtime_identity_public") or {}),
            "recent_errors": h.get("recent_errors"),
            "metrics_exporter_interface": h.get("metrics_exporter_interface"),
        }

    return ctx.cached("health_snapshot", {"section": section}, loader, ttl=20.0)


def health(ctx: Any, section: str = "all") -> dict[str, Any]:
    base = health_snapshot(ctx, section)
    if ctx.mode == "DEMO":
        return base
    # enrich with detailed per-area view required by the Health page
    from quantlab.web.services.context import read_warehouse_meta

    wh = ctx.cached("warehouse_meta", {}, lambda: read_warehouse_meta(ctx.mode_ctx.meta_db), ttl=20.0)
    readiness = _readiness_summary(ctx)
    complete_td = None
    if wh.get("latest_stock_date") and wh.get("latest_index_date"):
        complete_td = min(str(wh["latest_stock_date"])[:10], str(wh["latest_index_date"])[:10])
    base_metrics = dict(base.get("metrics") or {})
    base_metrics["latest_trading_day"] = complete_td
    base_metrics["latest_stock_date"] = wh.get("latest_stock_date")
    base_metrics["latest_index_date"] = wh.get("latest_index_date")
    forward_s = None
    try:
        from quantlab.web.services import forward

        forward_s = forward.summary(ctx).get("metrics") if ctx.mode != "HISTORICAL_REPLAY" else {k: v for k, v in forward.summary(ctx).get("metrics", {}).items() if k in ("true_predictions", "valid_evaluations", "pending", "waiting_for_data", "failed", "insufficient_data")}
    except Exception:  # noqa: BLE001
        forward_s = None
    runtime_info = None
    tracks_info = None
    try:
        from quantlab.web.services import ops as ops_svc

        runtime_info = ops_svc.runtime_identity(ctx)
        tracks_info = ops_svc.forward_tracks(ctx)
    except Exception:  # noqa: BLE001
        runtime_info = None
        tracks_info = None
    return envelope(ctx, {
        "available": bool(base.get("available", True)),
        "overall_state": base.get("overall_state"),
        "runtime_identity": runtime_info.get("runtime") if isinstance(runtime_info, dict) else None,
        "runtime_consistency_state": runtime_info.get("consistency_state") if isinstance(runtime_info, dict) else "UNKNOWN",
        "forward_tracks": tracks_info.get("tracks") if isinstance(tracks_info, dict) else None,
        "as_of_cst": base.get("as_of_cst"),
        "generated_at": base.get("generated_at"),
        "sections": base.get("sections", {}),
        "section_states": base.get("section_states", {}),
        "run_state": base.get("run_state"),
        "metrics": base_metrics,
        "code_version": base.get("code_version", {}),
        "health_areas": {
            "data": {"state": (base.get("section_states") or {}).get("data"), "latest_trading_day": complete_td, "latest_stock_date": wh.get("latest_stock_date"), "latest_index_date": wh.get("latest_index_date"), "data_version": wh.get("data_version"), "readiness": readiness},
            "stock_bars": {"state": (readiness.get("datasets") or {}).get("stock_bars", {}).get("readiness_status"), "actual_latest_date": wh.get("latest_stock_date"), **{k: (readiness.get("datasets") or {}).get("stock_bars", {}).get(k) for k in ("expected_trading_date", "latest_date", "expected_symbols", "received_symbols", "missing_symbols_count", "reason")}},
            "index_bars": {"state": (readiness.get("datasets") or {}).get("index_bars", {}).get("readiness_status"), "actual_latest_date": wh.get("latest_index_date"), **{k: (readiness.get("datasets") or {}).get("index_bars", {}).get(k) for k in ("expected_trading_date", "latest_date", "required_symbols", "received_symbols", "missing_symbols_count", "reason")}},
            "corporate_actions": {"state": (readiness.get("datasets") or {}).get("corporate_actions", {}).get("readiness_status"), **(readiness.get("datasets") or {}).get("corporate_actions", {})},
            "trade_calendar": {"state": (readiness.get("datasets") or {}).get("trade_calendar", {}).get("readiness_status"), **(readiness.get("datasets") or {}).get("trade_calendar", {}), "calendar": readiness.get("calendar")},
            "forward": {"state": (base.get("section_states") or {}).get("forward"), "metrics": forward_s},
            "paper": {"state": (base.get("section_states") or {}).get("paper"), "summary": (base.get("sections", {}).get("paper") or {}).get("summary")},
            "account_reconciliation": {"state": (base.get("section_states") or {}).get("account"), "summary": (base.get("sections", {}).get("account") or {}).get("summary")},
            "scheduler": {"state": (base.get("section_states") or {}).get("scheduler"), "summary": (base.get("sections", {}).get("scheduler") or {}).get("summary")},
            "backup": {"state": _backup_state(ctx), "latest": ((base.get("metrics") or {}).get("latest_backup"))},
        },
        "recent_errors": base.get("recent_errors"),
    }, source="quantlab.operations.health.collect_health (read-only)")


def _backup_state(ctx: Any) -> str:
    try:
        b = backup_list(ctx)
        latest = (b.get("items") or [None])[0]
        if latest is None:
            return "NO_BACKUP"
        return "HEALTHY" if latest.get("integrity_ok") else "DEGRADED"
    except Exception:  # noqa: BLE001
        return "UNKNOWN"


def _readiness_summary(ctx: Any) -> dict[str, Any]:
    from quantlab.web.services import data_center

    return data_center.readiness_cached(ctx)


_STATE_MAP = {"READY": "HEALTHY", "HEALTHY": "HEALTHY", "PARTIAL": "DEGRADED", "DEGRADED": "DEGRADED", "WAITING_FOR_PROVIDER": "WAITING", "WAITING": "WAITING", "STALE": "DEGRADED", "BLOCKED": "BLOCKED", "FAILED": "FAILED"}
_RUN_STATE_MAP = {"COMPLETED": "HEALTHY", "COMPLETED_WITH_WARNINGS": "DEGRADED", "WAITING_FOR_DATA": "WAITING", "PENDING": "WAITING", "RUNNING": "RUNNING", "FAILED": "FAILED", "BLOCKED": "BLOCKED"}


def quick_system_state(ctx: Any) -> dict[str, Any]:
    """Fast header state without the heavy collect_health scan."""
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        h = demo.health(ctx)
        return {"overall_state": h.get("overall_state"), "sections": h.get("section_states") or {}}
    readiness = _readiness_summary(ctx)
    data_state = _STATE_MAP.get(str(readiness.get("overall_status") or ""), "UNKNOWN")
    run_state = None
    paper_state = "UNKNOWN"
    forward_state = "UNKNOWN"
    sched_state = "UNKNOWN"
    cm = _open_paper(ctx)
    if cm is not None:
        with cm as con:
            if table_exists(con, "daily_runs"):
                r = con.execute("SELECT status FROM daily_runs ORDER BY run_date DESC, started_at DESC LIMIT 1").fetchone()
                if r is not None:
                    run_state = str(r["status"])
                    paper_state = _RUN_STATE_MAP.get(run_state, "UNKNOWN")
    fdb = ctx.mode_ctx.forward_db
    forward_state = "HEALTHY" if fdb.exists() else "UNKNOWN"
    sched = scheduler(ctx)
    hs = sched.get("heartbeat") or {}
    if sched.get("installed_state") == "NOT_INSTALLED":
        sched_state = "WAITING" if hs.get("status") in (None, "WAITING_FOR_DATA") else "HEALTHY"
    else:
        sched_state = _RUN_STATE_MAP.get(str(hs.get("status") or ""), "UNKNOWN")
    sections = {"data": data_state, "forward": forward_state, "paper": paper_state, "account": paper_state, "scheduler": sched_state}
    priority = ["FAILED", "BLOCKED", "DEGRADED", "WAITING", "UNKNOWN", "HEALTHY"]
    overall = "HEALTHY"
    for s in sections.values():
        if s in priority and priority.index(s) < priority.index(overall):
            overall = s
    if run_state == "WAITING_FOR_DATA" and overall == "HEALTHY":
        overall = "WAITING"
    return {"overall_state": overall, "sections": sections, "run_state": run_state}


# --------------------------------------------------------------- backups

def _backup_verify_local(bdir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Verify manifest file hashes read-only with hashlib (never opens SQLite)."""
    issues: list[str] = []
    checked = 0
    files = manifest.get("files") or []
    if isinstance(files, dict):
        # legacy manifests list files as a mapping without per-file hashes
        for rel in files:
            p = bdir / str(rel)
            if not p.exists():
                issues.append(f"missing file {rel}")
            else:
                checked += 1
        return {"ok": not issues, "issues": issues, "n_files_checked": checked, "legacy": True}
    for fe in files:
        rel = str(fe.get("path") or "")
        if rel.startswith("/") or ".." in rel.split("/"):
            issues.append(f"unexpected manifest path {rel}")
            continue
        p = bdir / rel
        if not p.exists():
            issues.append(f"missing file {rel}")
            continue
        h = hashlib.sha256()
        try:
            with p.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            checked += 1
            if h.hexdigest() != fe.get("sha256") or p.stat().st_size != fe.get("bytes"):
                issues.append(f"hash/size mismatch for {rel}")
        except OSError:
            issues.append(f"unreadable file {rel}")
    return {"ok": not issues, "issues": issues, "n_files_checked": checked}


def backup_list(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.backups(ctx)

    def loader() -> dict[str, Any]:
        root = ctx.mode_ctx.artifacts_dir / "backups"
        items = []
        if root.exists():
            for d in sorted(root.iterdir()):
                if not d.is_dir():
                    continue
                mp = d / "manifest.json"
                manifest = _read_json(mp) if mp.exists() else None
                files = [p for p in d.rglob("*") if p.is_file()]
                size = sum(p.stat().st_size for p in files)
                legacy = manifest is None or manifest.get("schema") != "quantlab.backup_manifest.v1"
                ver = _backup_verify_local(d, manifest) if manifest else {"ok": False, "issues": ["manifest.json missing or invalid"], "n_files_checked": 0}
                dbs = {}
                for kind, stats in ((manifest or {}).get("databases") or {}).items():
                    dbs[kind] = {"present": stats.get("present"), "integrity_check": stats.get("integrity_check"), "size_bytes": stats.get("size_bytes"), "table_counts": stats.get("table_counts")}
                restored = _read_json(d / "restore_drill.json") if (d / "restore_drill.json").exists() else None
                raw_created = (manifest or {}).get("created_at")
                if isinstance(raw_created, str) and len(raw_created) == 16 and raw_created[8] == "T" and raw_created.endswith("Z"):
                    raw_created = f"{raw_created[0:4]}-{raw_created[4:6]}-{raw_created[6:8]}T{raw_created[9:11]}:{raw_created[11:13]}:{raw_created[13:15]}Z"
                items.append({
                    "backup_id": d.name,
                    "path_name": d.name,
                    "created_at": raw_created or dt.datetime.fromtimestamp(d.stat().st_mtime, dt.UTC).isoformat().replace("+00:00", "Z"),
                    "label": (manifest or {}).get("label"),
                    "data_version": (manifest or {}).get("data_version"),
                    "code_version": sanitize_deep((manifest or {}).get("code_version")),
                    "schema": (manifest or {}).get("schema"),
                    "legacy_format": legacy,
                    "size_bytes": size,
                    "n_files": len(files),
                    "integrity_ok": bool(ver["ok"]) and bool((manifest or {}).get("verification", {}).get("ok", True)) and bool((manifest or {}).get("integrity_check", True)),
                    "integrity_issues": ver["issues"],
                    "n_files_checked": ver["n_files_checked"],
                    "recording_verification": sanitize_deep((manifest or {}).get("verification")),
                    "databases": dbs,
                    "forward_payload_count": (manifest or {}).get("forward_payload_count"),
                    "restore_drill": {
                        "recorded": restored is not None,
                        "result": sanitize_deep(restored),
                        "note": "Isolated restore drill evidence documented in docs/PHASE7_1_RESULTS.md (coordinator production drill); not re-run by the read-only web server.",
                    },
                })
        items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return {"items": items, "n_backups": len(items), "latest": items[0] if items else None, "space": {"total_bytes": sum(i["size_bytes"] for i in items)}}

    return ctx.cached("backups", {}, loader, ttl=60.0)


def backups(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.backups(ctx)
    data = backup_list(ctx)
    return envelope(ctx, {
        "available": bool(data["n_backups"]),
        "n_backups": data["n_backups"],
        "items": data["items"],
        "latest": data["latest"],
        "space": data["space"],
        "restore_drill_note": "Restore drill results are shown only if persisted in the backup directory; documented production drill (isolated --apply drill ok=true, all 11 comparisons matched, production untouched) is recorded in docs/PHASE7_1_RESULTS.md and is not re-executed by the web server.",
        "note": "Backup files are never modified; integrity is verified by manifest file hashing only (backup SQLite is not opened by the web process).",
    }, source="artifacts/backups (read-only)")


# ---------------------------------------------------------------- parity

def parity(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.parity(ctx)
    p = Path(__file__).resolve().parents[3] / "configs" / "web" / "parity_reference.json"
    if not p.exists():
        p = Path.cwd() / "configs" / "web" / "parity_reference.json"
    if not p.exists():
        return envelope(ctx, {"available": False, "reason": "parity reference summary not found", "regressions": {}}, source="configs/web/parity_reference.json")
    data = _read_json(p) or {}
    reg = data.get("regressions") or {}
    statuses = {k: v.get("status") for k, v in reg.items()}
    all_passed = all(s == "PASS" for s in statuses.values())
    overall = "PASS" if all_passed else ("PARTIAL" if any(s in ("PASS", "PARTIAL", "NOT_FULL_PARITY") for s in statuses.values()) else "NOT_RUN")
    levels_summary = []
    for lv in data.get("levels") or []:
        lid = lv["id"]
        levels_summary.append({
            "id": lid, "name": lv["name"], "description": lv["description"],
            "name_zh": lv.get("name_zh"), "description_zh": lv.get("description_zh"),
            "regressions": {
                k: ("PASS" if lid in (v.get("passed_levels") or []) else ("NOT_RUN" if lid in (v.get("not_run_levels") or []) else "FAIL"))
                for k, v in reg.items()
            },
        })
    return envelope(ctx, {
        "available": True,
        "overall_status": overall,
        "all_passed": all_passed,
        "scope_warning": "Not all levels/regressions are validated: 60d after-fix L1–L10 PASS; 250d covers independent L1–L5 only (after-fix full replay NOT re-run); legacy engine comparison is NOT full L1–L10 parity.",
        "scope_warning_zh": "并非所有层级/回归均已验证：60 日修复后 L1–L10 通过；250 日仅覆盖独立参考 L1–L5（未重新执行修复后完整回放）；旧版引擎对比不构成完整 L1–L10 对等性。",
        "levels": levels_summary,
        "engines": data.get("engines"),
        "regressions": reg,
        "before_60d_phase7_prefix": data.get("before_60d_phase7_prefix"),
        "before_250d_phase7_prefix": data.get("before_250d_phase7_prefix"),
        "before_after_fix_60d": data.get("before_after_fix_60d"),
        "root_causes": data.get("root_causes"),
        "disclosures": data.get("disclosures"),
        "disclosures_zh": data.get("disclosures_zh"),
        "source_doc": "docs/EXECUTION_PARITY.md",
        "raw_artifacts_available": False,
        "note": "Values are transcribed from documented real isolated-copy parity runs; raw temporary result JSONs are not committed. Never interpreted as forward validation.",
        "note_zh": data.get("note_zh"),
    }, source="configs/web/parity_reference.json (from docs/EXECUTION_PARITY.md)")


__all__ = ["SOURCE", "overview", "daily_runs", "daily_run_detail", "scheduler", "logs_list", "trace", "health", "health_snapshot", "backups", "parity"]
