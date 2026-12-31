"""In-app Notification Center (Phase 8.3). No email/Slack/DingTalk/push."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from quantlab.assistant.events import emit_event
from quantlab.assistant.security import scrub_secrets

NOTIFICATION_TYPES = {
    "TASK_COMPLETED", "TASK_FAILED", "USER_INPUT_REQUIRED", "DATA_QUALITY_WARNING",
    "DAILY_PIPELINE_FAILED", "FORWARD_EVALUATED", "RESEARCH_COMPLETED", "BACKUP_FAILED",
}
ACTION_TYPES = {"USER_INPUT_REQUIRED", "TASK_FAILED", "DAILY_PIPELINE_FAILED", "BACKUP_FAILED"}


def now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def create_notification(
    store: Any,
    ntype: str,
    title: str,
    *,
    body: str | None = None,
    severity: str = "INFO",
    session_id: str | None = None,
    job_id: str | None = None,
    report_path: str | None = None,
    action_url: str | None = None,
    dedupe_key: str | None = None,
    requires_action: bool | None = None,
) -> dict[str, Any]:
    """Create an in-app notification; deduped on ``dedupe_key``. Never noisy for ordinary success."""
    t = str(ntype).upper()
    if t not in NOTIFICATION_TYPES:
        raise ValueError(f"unknown notification type {ntype!r}")
    if dedupe_key:
        existing = store.one("SELECT * FROM notifications WHERE dedupe_key=?", (dedupe_key,))
        if existing:
            return _row(existing)
    nid = f"ntf_{uuid.uuid4().hex[:16]}"
    req = ACTION_TYPES.__contains__(t) if requires_action is None else bool(requires_action)
    ts = now_iso()
    clean_title = scrub_secrets(title)[:200]
    clean_body = scrub_secrets(body)[:1000] if body else None
    try:
        store.execute(
            """INSERT INTO notifications (notification_id, type, severity, title, body, session_id, job_id,
               report_path, action_url, dedupe_key, created_at, read_at, resolved_at, requires_action)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (nid, t, severity.upper(), clean_title, clean_body, session_id, job_id, report_path, action_url, dedupe_key, ts, None, None, 1 if req else 0),
        )
    except Exception:  # noqa: BLE001 - race on dedupe_key
        if dedupe_key:
            existing = store.one("SELECT * FROM notifications WHERE dedupe_key=?", (dedupe_key,))
            if existing:
                return _row(existing)
        raise
    emit_event(store, "notification_created", session_id=session_id, job_id=job_id, payload={"notification_id": nid, "type": t, "title": clean_title, "severity": severity.upper(), "requires_action": req}, dedupe_key=f"ntf_evt:{dedupe_key}" if dedupe_key else None)
    row = store.one("SELECT * FROM notifications WHERE notification_id=?", (nid,))
    return _row(row or {})


def _row(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "notification_id": r.get("notification_id"),
        "type": r.get("type"),
        "severity": r.get("severity"),
        "title": r.get("title"),
        "body": r.get("body"),
        "session_id": r.get("session_id"),
        "job_id": r.get("job_id"),
        "report_path": r.get("report_path"),
        "action_url": r.get("action_url"),
        "created_at": r.get("created_at"),
        "read_at": r.get("read_at"),
        "resolved_at": r.get("resolved_at"),
        "read": bool(r.get("read_at")),
        "resolved": bool(r.get("resolved_at")),
        "requires_action": bool(r.get("requires_action")) and not bool(r.get("resolved_at")),
    }


def list_notifications(store: Any, *, unread_only: bool = False, limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(int(limit), 200))
    where = "WHERE read_at IS NULL AND resolved_at IS NULL" if unread_only else ""
    rows = store.query(f"SELECT * FROM notifications {where} ORDER BY created_at DESC, notification_id DESC LIMIT ?", (limit,))
    unread = store.one("SELECT COUNT(*) AS n FROM notifications WHERE read_at IS NULL AND resolved_at IS NULL")
    total = store.one("SELECT COUNT(*) AS n FROM notifications")
    action = store.one("SELECT COUNT(*) AS n FROM notifications WHERE read_at IS NULL AND resolved_at IS NULL AND requires_action=1")
    return {
        "items": [_row(r) for r in rows],
        "unread_count": int((unread or {}).get("n") or 0),
        "total": int((total or {}).get("n") or 0),
        "unread_action_count": int((action or {}).get("n") or 0),
        "in_app_only": True,
        "channels": ["in_app"],
    }


def mark_read(store: Any, notification_id: str) -> dict[str, Any] | None:
    row = store.one("SELECT * FROM notifications WHERE notification_id=?", (notification_id,))
    if not row:
        return None
    if not row.get("read_at"):
        store.execute("UPDATE notifications SET read_at=? WHERE notification_id=? AND read_at IS NULL", (now_iso(), notification_id))
        row = store.one("SELECT * FROM notifications WHERE notification_id=?", (notification_id,))
    return _row(row or {})


def mark_all_read(store: Any) -> dict[str, Any]:
    ts = now_iso()
    store.execute("UPDATE notifications SET read_at=? WHERE read_at IS NULL AND resolved_at IS NULL", (ts,))
    return list_notifications(store, limit=1)


def resolve_notifications(store: Any, *, dedupe_prefix: str | None = None, job_id: str | None = None, decision: str | None = None, ts: str | None = None) -> int:
    """Mark action notifications resolved when the underlying plan/job state changes.

    Resolved items remain as muted history, are excluded from unread/action counts and no
    longer look like pending user actions. Atomic with caller state transitions where used.
    """
    ts = ts or now_iso()
    n = 0
    if dedupe_prefix:
        rows = store.query("SELECT notification_id, body FROM notifications WHERE dedupe_key LIKE ? AND resolved_at IS NULL", (f"{dedupe_prefix}%",))
        for r in rows:
            body = (r.get("body") or "")
            suffix = f" [已处理 / resolved: {decision}]" if decision else " [已处理 / resolved]"
            store.execute("UPDATE notifications SET read_at=COALESCE(read_at, ?), resolved_at=?, body=? WHERE notification_id=?", (ts, ts, (body + suffix)[:1000], r["notification_id"]))
            n += 1
    if job_id:
        rows = store.query("SELECT notification_id, body, type FROM notifications WHERE job_id=? AND resolved_at IS NULL", (job_id,))
        for r in rows:
            # resolve pending action notifications once job reaches a non-action terminal state
            body = (r.get("body") or "")
            suffix = f" [已处理 / resolved: {decision}]" if decision else " [已处理 / resolved]"
            store.execute("UPDATE notifications SET read_at=COALESCE(read_at, ?), resolved_at=?, body=? WHERE notification_id=?", (ts, ts, (body + suffix)[:1000], r["notification_id"]))
            n += 1
    return n


def notify_job_state(store: Any, job: dict[str, Any]) -> None:
    """State-change notifications; ordinary success is silent unless it is a research result."""
    status = str(job.get("status") or "")
    jid = str(job.get("job_id"))
    jt = str(job.get("job_type") or "")
    title = str(job.get("title") or jid)
    if status == "SUCCEEDED":
        # A finished job no longer needs user action; resolve waiting/blocked notifications first.
        resolve_notifications(store, job_id=jid, decision=status)
        ntype = "RESEARCH_COMPLETED" if jt in ("RESEARCH", "BACKTEST", "AUTONOMOUS_RESEARCH", "FACTOR_ANALYSIS") else "TASK_COMPLETED"
        # ordinary success: only notify for research/backtest results (avoid noise)
        if jt in ("RESEARCH", "BACKTEST", "AUTONOMOUS_RESEARCH"):
            create_notification(
                store, ntype, f"任务完成：{title}", body=f"{jid} 已完成，结果位于隔离目录。",
                job_id=jid, session_id=job.get("session_id"), action_url=f"/jobs/{jid}",
                dedupe_key=f"job:{jid}:succeeded",
            )
        return
    if status in ("CANCELLED", "INTERRUPTED"):
        resolve_notifications(store, job_id=jid, decision=status)
        return
    if status == "FAILED":
        resolve_notifications(store, job_id=jid, decision=status)
        create_notification(
            store, "TASK_FAILED", f"任务失败：{title}", body=f"{jid} 失败：{job.get('error_code') or ''} {job.get('error_message') or ''}".strip()[:500],
            severity="ERROR", job_id=jid, session_id=job.get("session_id"), action_url=f"/jobs/{jid}",
            dedupe_key=f"job:{jid}:failed",
        )
    elif status == "WAITING_FOR_USER":
        create_notification(
            store, "USER_INPUT_REQUIRED", f"需要你的确认：{title}", body=f"{jid} 等待用户输入/授权。",
            severity="WARN", job_id=jid, session_id=job.get("session_id"), action_url=f"/jobs/{jid}",
            dedupe_key=f"job:{jid}:waiting:{job.get('current_step')}",
        )
    elif status == "BLOCKED":
        create_notification(
            store, "USER_INPUT_REQUIRED", f"任务受阻：{title}", body=f"{jid} 被阻塞：{job.get('error_message') or job.get('current_step') or ''}",
            severity="WARN", job_id=jid, session_id=job.get("session_id"), action_url=f"/jobs/{jid}",
            dedupe_key=f"job:{jid}:blocked",
        )


__all__ = [
    "NOTIFICATION_TYPES", "create_notification", "list_notifications", "mark_read", "mark_all_read", "notify_job_state",
]
