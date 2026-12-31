"""Unified Event Store + SSE helpers (Phase 8.3).

Event fields: event_id, sequence (strictly increasing), session_id, job_id,
event_type, timestamp, payload, trace_id.  Text deltas are coalesced by the
session runner (never one SQLite write per token).  Payloads are sanitized and
bounded; raw CLI output/credentials are never stored.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from quantlab.assistant.security import scrub_secrets
from quantlab.web.serializers.common import sanitize_deep

EVENT_TYPES = {
    "agent_message_started", "agent_delta", "agent_message_final", "agent_error", "agent_cancelled",
    "tool_started", "tool_completed", "tool_failed",
    "job_submitted", "job_started", "job_progress", "job_waiting_for_user", "job_artifact_created",
    "job_warning", "job_completed", "job_failed", "job_cancelled", "job_interrupted",
    "waiting_for_user", "research_plan_created", "research_plan_decided",
    "notification_created", "session_updated", "heartbeat", "turn_completed",
}


def now_iso() -> str:
    import datetime as dt

    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def emit_event(
    store: Any,
    event_type: str,
    *,
    session_id: str | None = None,
    job_id: str | None = None,
    payload: dict[str, Any] | None = None,
    trace_id: str | None = None,
    dedupe_key: str | None = None,
) -> dict[str, Any]:
    """Append an event; idempotent when dedupe_key is supplied."""
    if dedupe_key:
        existing = store.one("SELECT * FROM events WHERE dedupe_key=?", (dedupe_key,))
        if existing:
            return _row_to_event(existing)
    event_id = f"evt_{uuid.uuid4().hex[:20]}"
    clean_payload = sanitize_deep(payload or {}, max_len=4000)
    ts = now_iso()
    with store.transaction() as con:
        cur = con.execute(
            """INSERT INTO events (event_id, session_id, job_id, event_type, timestamp, payload_json, trace_id, dedupe_key)
               VALUES (?,?,?,?,?,?,?,?)""",
            (event_id, session_id, job_id, event_type, ts, json.dumps(clean_payload, ensure_ascii=False, default=str), trace_id, dedupe_key),
        )
        seq = int(cur.lastrowid)
    return {
        "event_id": event_id, "sequence": seq, "session_id": session_id, "job_id": job_id,
        "event_type": event_type, "timestamp": ts, "payload": clean_payload, "trace_id": trace_id,
    }


def _row_to_event(row: dict[str, Any]) -> dict[str, Any]:
    try:
        payload = json.loads(row.get("payload_json") or "{}")
    except Exception:  # noqa: BLE001
        payload = {}
    return {
        "event_id": row["event_id"], "sequence": int(row["sequence"]), "session_id": row.get("session_id"),
        "job_id": row.get("job_id"), "event_type": row["event_type"], "timestamp": row["timestamp"],
        "payload": payload, "trace_id": row.get("trace_id"),
    }


def list_events(
    store: Any,
    *,
    session_id: str | None = None,
    job_id: str | None = None,
    after_sequence: int = 0,
    limit: int = 500,
    event_types: list[str] | None = None,
) -> list[dict[str, Any]]:
    clauses = ["sequence > ?"]
    params: list[Any] = [int(after_sequence or 0)]
    if session_id:
        clauses.append("session_id = ?")
        params.append(session_id)
    if job_id:
        clauses.append("job_id = ?")
        params.append(job_id)
    if event_types:
        clauses.append("event_type IN (" + ",".join("?" for _ in event_types) + ")")
        params.extend(event_types)
    sql = f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY sequence LIMIT ?"
    params.append(max(1, min(int(limit), 2000)))
    return [_row_to_event(r) for r in store.query(sql, tuple(params))]


def latest_sequence(store: Any, *, session_id: str | None = None, job_id: str | None = None) -> int:
    clauses = ["1=1"]
    params: list[Any] = []
    if session_id:
        clauses.append("session_id = ?")
        params.append(session_id)
    if job_id:
        clauses.append("job_id = ?")
        params.append(job_id)
    row = store.one(f"SELECT MAX(sequence) AS s FROM events WHERE {' AND '.join(clauses)}", tuple(params))
    return int(row["s"] or 0) if row else 0


def format_sse(event: dict[str, Any]) -> str:
    data = json.dumps(event, ensure_ascii=False, default=str)
    return f"id: {event['sequence']}\nevent: {event['event_type']}\ndata: {data}\n\n"


def serialize_event(event: dict[str, Any]) -> dict[str, Any]:
    out = dict(event)
    if isinstance(out.get("payload"), dict):
        out["payload"] = sanitize_deep(out["payload"])
    return out


def sanitize_for_event(text: str, max_len: int = 8000) -> str:
    return scrub_secrets(str(text))[:max_len]


__all__ = [
    "EVENT_TYPES", "emit_event", "list_events", "latest_sequence", "format_sse",
    "serialize_event", "sanitize_for_event", "now_iso",
]
