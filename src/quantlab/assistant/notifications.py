"""In-app Notification Center (Phase 8.3). No email/Slack/DingTalk/push."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from typing import Any
from urllib.parse import parse_qs, urlparse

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


_PLAN_DEDUPE_RE = re.compile(r"^plan:([^:]+):")
_DECISION_LABELS = {"EXECUTE": "已执行", "EXECUTED": "已执行", "MODIFY": "已修改", "MODIFIED": "已修改", "CANCEL": "已取消", "CANCELLED": "已取消"}


def _plan_id_from_row(row: dict[str, Any]) -> str | None:
    m = _PLAN_DEDUPE_RE.match(str(row.get("dedupe_key") or ""))
    if m:
        return m.group(1)
    url = str(row.get("action_url") or "")
    if url:
        try:
            q = parse_qs(urlparse(url).query)
            vals = q.get("plan_id") or []
            if vals:
                return vals[0]
        except Exception:  # noqa: BLE001
            pass
    return None


def _effective_row(store: Any, row: dict[str, Any]) -> dict[str, Any]:
    """Derive resolved state for legacy rows without mutating the database.

    Older rows created before lifecycle resolution can still have `resolved_at=NULL`
    even though the linked research plan is already EXECUTED/MODIFIED/CANCELLED.
    Render them as resolved history (neutral labels, no pending wording/action).
    """
    out = dict(row)
    if out.get("resolved_at"):
        return out
    plan_id = _plan_id_from_row(out)
    if not plan_id:
        return out
    try:
        plan = store.one("SELECT plan_id, status, decision, job_id, decided_at FROM research_plans WHERE plan_id=?", (plan_id,))
    except Exception:  # noqa: BLE001 - table may be absent in minimal stores
        plan = None
    if not plan:
        return out
    status = str(plan.get("status") or "").upper()
    decision = str(plan.get("decision") or "").upper()
    terminal = status in ("EXECUTED", "MODIFIED", "CANCELLED") or (
        decision in ("EXECUTE", "MODIFY", "CANCEL") and status != "WAITING_FOR_USER"
    )
    if not terminal:
        return out
    out["resolved_at"] = out.get("resolved_at") or plan.get("decided_at") or out.get("created_at")
    out["requires_action"] = 0
    if not out.get("job_id") and plan.get("job_id"):
        out["job_id"] = plan.get("job_id")
    body = str(out.get("body") or "")
    if body:
        label = _DECISION_LABELS.get(decision) or _DECISION_LABELS.get(status) or "已处理"
        body = re.sub(r"等待\s*执行/修改/取消[。.]?", f"已处理（{label}）。", body)
        if "已处理" not in body:
            body = f"{body} [已处理 / resolved: {decision or status}]"
        out["body"] = body[:1000]
    return out


def list_notifications(store: Any, *, unread_only: bool = False, limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(int(limit), 200))
    rows = store.query("SELECT * FROM notifications ORDER BY created_at DESC, notification_id DESC")
    effective = [_effective_row(store, r) for r in rows]
    visible = effective
    if unread_only:
        visible = [r for r in effective if not r.get("read_at") and not r.get("resolved_at")]
    items = [_row(r) for r in visible[:limit]]
    unread_count = sum(1 for r in effective if not r.get("read_at") and not r.get("resolved_at"))
    unread_action_count = sum(1 for r in effective if not r.get("read_at") and not r.get("resolved_at") and r.get("requires_action"))
    return {
        "items": items,
        "unread_count": unread_count,
        "total": len(effective),
        "unread_action_count": unread_action_count,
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
