"""SQLite persistence for the Phase 8.3 AI assistant workspace.

One consistent local SQLite database (no Redis/Celery/Kafka/K8s) stored under
``<artifacts>/web_agent/assistant.sqlite`` by default.  Every statement uses
parameter binding; user strings are never concatenated into SQL.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    agent_runtime TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'FORWARD_PAPER',
    data_version TEXT,
    status TEXT NOT NULL DEFAULT 'CREATED',
    runtime_session_id TEXT,
    resume_count INTEGER NOT NULL DEFAULT 0,
    context_json TEXT,
    active_turn_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    total_input_tokens INTEGER NOT NULL DEFAULT 0,
    total_output_tokens INTEGER NOT NULL DEFAULT 0,
    total_cost_usd REAL,
    meta_json TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    message_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'FINAL',
    turn_id TEXT,
    created_at TEXT NOT NULL,
    meta_json TEXT,
    UNIQUE(session_id, sequence)
);

CREATE TABLE IF NOT EXISTS events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    session_id TEXT,
    job_id TEXT,
    event_type TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    payload_json TEXT,
    trace_id TEXT,
    dedupe_key TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_events_dedupe ON events(dedupe_key) WHERE dedupe_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, sequence);
CREATE INDEX IF NOT EXISTS idx_events_job ON events(job_id, sequence);

CREATE TABLE IF NOT EXISTS tool_invocations (
    tool_call_id TEXT PRIMARY KEY,
    session_id TEXT,
    job_id TEXT,
    turn_id TEXT,
    tool_name TEXT NOT NULL,
    arguments_json TEXT,
    result_json TEXT,
    summary TEXT,
    permission_level TEXT,
    status TEXT NOT NULL,
    error_code TEXT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    duration_ms INTEGER,
    trace_id TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    parent_job_id TEXT,
    session_id TEXT,
    agent_runtime TEXT,
    job_type TEXT NOT NULL,
    title TEXT NOT NULL,
    research_id TEXT,
    submitted_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0,
    current_step TEXT,
    data_version TEXT,
    code_version TEXT,
    resource_usage_json TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 2,
    error_code TEXT,
    error_message TEXT,
    result_artifacts_json TEXT,
    params_json TEXT,
    plan_json TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    idempotency_key TEXT,
    updated_at TEXT NOT NULL,
    trace_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, submitted_at);

CREATE TABLE IF NOT EXISTS job_logs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'INFO',
    message TEXT NOT NULL,
    detail_json TEXT
);

CREATE TABLE IF NOT EXISTS job_artifacts (
    artifact_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT,
    size_bytes INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pending_plans (
    plan_id TEXT PRIMARY KEY,
    session_id TEXT,
    turn_id TEXT,
    status TEXT NOT NULL DEFAULT 'WAITING_FOR_USER',
    plan_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decision TEXT,
    job_id TEXT
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'INFO',
    title TEXT NOT NULL,
    body TEXT,
    session_id TEXT,
    job_id TEXT,
    report_path TEXT,
    action_url TEXT,
    dedupe_key TEXT UNIQUE,
    created_at TEXT NOT NULL,
    read_at TEXT,
    resolved_at TEXT,
    requires_action INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    trace_id TEXT,
    session_id TEXT,
    job_id TEXT,
    action TEXT NOT NULL,
    actor TEXT,
    detail_json TEXT
);

CREATE TABLE IF NOT EXISTS research_plans (
    plan_id TEXT PRIMARY KEY,
    session_id TEXT,
    turn_id TEXT,
    status TEXT NOT NULL,
    spec_yaml TEXT,
    plan_json TEXT,
    budget_json TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decision TEXT,
    job_id TEXT
);
"""


def now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class AssistantStore:
    """Thread-safe SQLite wrapper (one short-lived connection per operation)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        con = self._connect()
        try:
            con.executescript(SCHEMA)
            # lightweight additive migrations for existing local DBs
            for table, col, typ in (("research_plans", "decision", "TEXT"), ("notifications", "resolved_at", "TEXT")):
                cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
                if col not in cols:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            con.execute("INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('schema_version', '2')")
            con.commit()
        finally:
            con.close()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.path), timeout=30.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=30000")
        return con

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self._lock:
            con = self._connect()
            try:
                cur = con.execute(sql, params)
                con.commit()
                head = sql.lstrip().split(" ", 1)[0].upper()
                if head in ("UPDATE", "DELETE"):
                    return cur.rowcount or 0
                return cur.lastrowid or 0
            finally:
                con.close()

    def executemany(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        with self._lock:
            con = self._connect()
            try:
                con.executemany(sql, rows)
                con.commit()
            finally:
                con.close()

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        con = self._connect()
        try:
            return [dict(r) for r in con.execute(sql, params).fetchall()]
        finally:
            con.close()

    def one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def transaction(self) -> _Tx:
        return _Tx(self)

    def audit(self, action: str, *, trace_id: str | None = None, session_id: str | None = None, job_id: str | None = None, actor: str = "web", detail: Any = None) -> None:
        self.execute(
            "INSERT INTO audit_log (ts, trace_id, session_id, job_id, action, actor, detail_json) VALUES (?,?,?,?,?,?,?)",
            (now_iso(), trace_id, session_id, job_id, action, actor, json.dumps(detail or {}, ensure_ascii=False, default=str)),
        )


class _Tx:
    def __init__(self, store: AssistantStore):
        self.store = store
        self.con: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        self.store._lock.acquire()
        self.con = self.store._connect()
        self.con.execute("BEGIN IMMEDIATE")
        return self.con

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if self.con is not None:
                if exc_type is None:
                    self.con.commit()
                else:
                    self.con.rollback()
                self.con.close()
        finally:
            self.store._lock.release()


__all__ = ["AssistantStore", "SCHEMA", "now_iso", "new_id"]
