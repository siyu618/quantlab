"""Persistent Job Manager + embedded worker (Phase 8.3).

Single SQLite-backed queue with one embedded daemon worker thread (heavy job
concurrency = 1).  Jobs execute in an isolated subprocess (process group) so
cancellation kills the whole group cleanly and HTTP/browser lifecycle is
decoupled.  Restart recovery requeues recoverable jobs (retry budget) and marks
unrecoverable running jobs INTERRUPTED (never success).  No Redis/Celery/Kafka.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from quantlab.assistant import events as ev_mod
from quantlab.assistant.notifications import notify_job_state
from quantlab.assistant.security import scrub_secrets
from quantlab.web.serializers.common import sanitize_deep

JOB_TYPES = ("AI_ANALYSIS", "FACTOR_ANALYSIS", "BACKTEST", "RESEARCH", "PAPER_REPLICATION", "AUTONOMOUS_RESEARCH", "REPORT_GENERATION")
STATUSES = ("QUEUED", "STARTING", "RUNNING", "WAITING_FOR_USER", "WAITING_FOR_DATA", "BLOCKED", "SUCCEEDED", "FAILED", "CANCELLING", "CANCELLED", "INTERRUPTED")
TERMINAL = ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED")
RECOVERABLE_TYPES = {"BACKTEST", "RESEARCH", "FACTOR_ANALYSIS", "REPORT_GENERATION", "AI_ANALYSIS", "AUTONOMOUS_RESEARCH", "PAPER_REPLICATION"}
DEFAULT_MAX_RUNTIME_S = 3600.0  # 60 minutes budget


def now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def _parse_iso(ts: str | None) -> dt.datetime | None:
    if not ts:
        return None
    try:
        return dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return None


class JobManager:
    def __init__(self, store: Any, runtime_dir: Path, settings: Any, *, mode: str = "FORWARD_PAPER", replay_window: str = "60d"):
        self.store = store
        self.runtime_dir = Path(runtime_dir)
        self.jobs_dir = self.runtime_dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.settings = settings
        self.mode = mode
        self.replay_window = replay_window
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._active: dict[str, dict[str, Any]] = {}
        self._started = False

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
        self.recover_on_startup()
        self._thread = threading.Thread(target=self._loop, name="quantlab-job-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def recover_on_startup(self) -> dict[str, Any]:
        now = now_iso()
        recovered: list[str] = []
        interrupted: list[str] = []
        for job in self.store.query("SELECT * FROM jobs WHERE status IN ('STARTING','RUNNING','CANCELLING')"):
            jid = str(job["job_id"])
            status = str(job["status"])
            if status == "CANCELLING":
                self.store.execute("UPDATE jobs SET status='CANCELLED', completed_at=?, updated_at=?, error_code='CANCELLED', error_message='cancelled before/during restart' WHERE job_id=?", (now, now, jid))
                ev_mod.emit_event(self.store, "job_cancelled", job_id=jid, session_id=job.get("session_id"), payload={"reason": "recovered cancelling on restart"})
                self._record_job_manifest(jid, "CANCELLED", error="cancelled before/during restart")
                continue
            rc = int(job.get("retry_count") or 0)
            max_r = int(job.get("max_retries") or 2)
            if job.get("job_type") in RECOVERABLE_TYPES and rc < max_r:
                self.store.execute(
                    "UPDATE jobs SET status='QUEUED', retry_count=?, current_step=?, progress=0, started_at=NULL, updated_at=?, error_code=NULL, error_message=NULL WHERE job_id=?",
                    (rc + 1, "requeued after web restart", now, jid),
                )
                self.add_log(jid, "WARN", "job requeued after web workspace restart", {"previous_status": status, "retry_count": rc + 1})
                ev_mod.emit_event(self.store, "job_warning", job_id=jid, session_id=job.get("session_id"), payload={"warning": "requeued_after_restart", "previous_status": status, "retry_count": rc + 1})
                recovered.append(jid)
            else:
                self.store.execute(
                    "UPDATE jobs SET status='INTERRUPTED', completed_at=?, updated_at=?, error_code='INTERRUPTED_ON_RESTART', error_message=? WHERE job_id=?",
                    (now, now, "process interrupted by web workspace restart; not marked success", jid),
                )
                self.add_log(jid, "ERROR", "job marked INTERRUPTED after restart (never success)", {"previous_status": status})
                ev_mod.emit_event(self.store, "job_interrupted", job_id=jid, session_id=job.get("session_id"), payload={"previous_status": status, "status": "INTERRUPTED"})
                self._record_job_manifest(jid, "INTERRUPTED", error="process interrupted by web workspace restart; not marked success")
                interrupted.append(jid)
        return {"requeued": recovered, "interrupted": interrupted}

    # ---------------------------------------------------------------- queries
    def get_job(self, job_id: str) -> dict[str, Any] | None:
        row = self.store.one("SELECT * FROM jobs WHERE job_id=?", (job_id,))
        if not row:
            return None
        return self._job_out(row)

    def _job_out(self, row: dict[str, Any]) -> dict[str, Any]:
        now = dt.datetime.now(dt.UTC)
        start = _parse_iso(row.get("started_at")) or _parse_iso(row.get("submitted_at"))
        end = _parse_iso(row.get("completed_at")) or now
        elapsed = max(0.0, (end - start).total_seconds()) if start else None
        out = {
            "job_id": row["job_id"], "parent_job_id": row.get("parent_job_id"), "session_id": row.get("session_id"),
            "agent_runtime": row.get("agent_runtime"), "job_type": row["job_type"], "title": row.get("title"),
            "research_id": row.get("research_id"), "submitted_at": row.get("submitted_at"), "started_at": row.get("started_at"),
            "completed_at": row.get("completed_at"), "status": row.get("status"), "progress": row.get("progress") or 0.0,
            "current_step": row.get("current_step"), "data_version": row.get("data_version"), "code_version": row.get("code_version"),
            "resource_usage": _loads(row.get("resource_usage_json"), {}), "retry_count": row.get("retry_count") or 0,
            "max_retries": int(row.get("max_retries") or 2), "error_code": row.get("error_code"), "error_message": row.get("error_message"),
            "result_artifacts": _loads(row.get("result_artifacts_json"), []), "params": _loads(row.get("params_json"), {}),
            "plan": _loads(row.get("plan_json"), None), "cancel_requested": bool(row.get("cancel_requested")),
            "idempotency_key": row.get("idempotency_key"), "updated_at": row.get("updated_at"), "trace_id": row.get("trace_id"),
            "elapsed_s": round(elapsed, 2) if elapsed is not None else None,
            "requires_user_action": row.get("status") == "WAITING_FOR_USER",
            "synthetic_demo": bool((_loads(row.get("params_json"), {}) or {}).get("synthetic_demo")) or str((_loads(row.get("params_json"), {}) or {}).get("mode")) == "DEMO",
        }
        return out

    def list_jobs(self, *, status: str | None = None, job_type: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        limit = max(1, min(int(limit), 200))
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(str(status).upper())
        if job_type:
            clauses.append("job_type = ?")
            params.append(str(job_type).upper())
        if q:
            clauses.append("(title LIKE ? OR job_id LIKE ? OR research_id LIKE ?)")
            like = f"%{str(q)[:80]}%"
            params.extend([like, like, like])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        total = self.store.one(f"SELECT COUNT(*) AS n FROM jobs {where}", tuple(params))
        rows = self.store.query(f"SELECT * FROM jobs {where} ORDER BY submitted_at DESC, job_id DESC LIMIT ? OFFSET ?", tuple(params + [limit, offset]))
        counts = {r["status"]: int(r["n"]) for r in self.store.query("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")}
        waiting = self.store.query("SELECT * FROM jobs WHERE status='WAITING_FOR_USER' ORDER BY submitted_at")
        return {
            "items": [self._job_out(r) for r in rows],
            "total": int((total or {}).get("n") or 0),
            "counts": counts,
            "waiting_for_user": [self._job_out(r) for r in waiting],
            "waiting_for_user_count": len(waiting),
            "filters": {"status": status, "job_type": job_type, "q": q},
        }

    def logs(self, job_id: str, limit: int = 200) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        rows = self.store.query("SELECT * FROM job_logs WHERE job_id=? ORDER BY seq DESC LIMIT ?", (job_id, limit))
        return [{"seq": r["seq"], "ts": r["ts"], "level": r["level"], "message": scrub_secrets(r["message"])[:1000], "detail": _loads(r.get("detail_json"), None)} for r in reversed(rows)]

    def artifacts(self, job_id: str) -> list[dict[str, Any]]:
        return self.store.query("SELECT * FROM job_artifacts WHERE job_id=? ORDER BY created_at, name", (job_id,))

    def job_detail(self, job_id: str) -> dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        detail = dict(job)
        detail["logs"] = self.logs(job_id, limit=300)
        detail["artifacts"] = self.artifacts(job_id)
        detail["events"] = ev_mod.list_events(self.store, job_id=job_id, limit=400)
        detail["tool_calls"] = self.store.query("SELECT tool_call_id, tool_name, summary, permission_level, status, error_code, started_at, completed_at, duration_ms, result_json FROM tool_invocations WHERE job_id=? ORDER BY started_at", (job_id,))
        dag: dict[str, Any] | None = None
        for a in detail["artifacts"]:
            if a.get("name") == "plan.json":
                try:
                    dag = json.loads(Path(a["path"]).read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    dag = None
                break
        detail["dag"] = dag
        report = next((a for a in detail["artifacts"] if a.get("kind") in ("report_html", "report_md")), None)
        detail["report_link"] = f"/api/v1/jobs/{job_id}/artifacts/{report['artifact_id']}" if report else None
        detail["chat_link"] = f"/assistant?session_id={job.get('session_id')}" if job.get("session_id") else None
        return detail

    # -------------------------------------------------------------- mutations
    def add_log(self, job_id: str, level: str, message: str, detail: Any = None) -> None:
        self.store.execute(
            "INSERT INTO job_logs (job_id, ts, level, message, detail_json) VALUES (?,?,?,?,?)",
            (job_id, now_iso(), str(level).upper()[:10], scrub_secrets(str(message))[:1500], json.dumps(sanitize_deep(detail), ensure_ascii=False, default=str) if detail is not None else None),
        )

    def add_artifact(self, job_id: str, kind: str, name: str, path: Path) -> dict[str, Any]:
        path = Path(path)
        aid = f"art_{hashlib.sha256(f'{job_id}|{name}'.encode()).hexdigest()[:16]}"
        sha = None
        size = None
        if path.exists() and path.is_file():
            data = path.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            size = len(data)
        self.store.execute(
            "INSERT OR REPLACE INTO job_artifacts (artifact_id, job_id, kind, name, path, sha256, size_bytes, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (aid, job_id, kind, name, str(path), sha, size, now_iso()),
        )
        ev_mod.emit_event(self.store, "job_artifact_created", job_id=job_id, payload={"artifact_id": aid, "kind": kind, "name": name, "size_bytes": size}, dedupe_key=f"art:{job_id}:{name}")
        return {"artifact_id": aid, "kind": kind, "name": name, "sha256": sha, "size_bytes": size}

    def submit_job(
        self,
        job_type: str,
        title: str,
        *,
        params: dict[str, Any] | None = None,
        plan: dict[str, Any] | None = None,
        session_id: str | None = None,
        agent_runtime: str | None = None,
        research_id: str | None = None,
        idempotency_key: str | None = None,
        parent_job_id: str | None = None,
        max_retries: int = 2,
        data_version: str | None = None,
        mode: str | None = None,
        replay_window: str | None = None,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        jt = str(job_type).upper()
        if jt not in JOB_TYPES:
            raise ValueError(f"invalid job_type {job_type!r}; expected one of {JOB_TYPES}")
        if idempotency_key:
            existing = self.store.one("SELECT * FROM jobs WHERE idempotency_key=?", (idempotency_key,))
            if existing:
                out = self._job_out(existing)
                out["idempotent_replay"] = True
                return out
        p = dict(params or {})
        # Defense-in-depth: a plan_id may only execute after explicit user approval atomically
        # claimed by the approval endpoint (status APPROVING/EXECUTED + decision EXECUTE).
        if p.get("plan_id"):
            pr = self.store.one("SELECT * FROM research_plans WHERE plan_id=?", (str(p["plan_id"]),))
            if pr is None:
                raise LookupError(f"research plan {p['plan_id']} not found")
            if str(pr.get("status")) not in ("APPROVING", "EXECUTED") or str(pr.get("decision") or "") != "EXECUTE":
                raise PermissionError(f"plan {p['plan_id']} is not approved for execution (status={pr.get('status')}); use POST /assistant/research/plans/{p['plan_id']}/approve")
            if not p.get("spec_yaml"):
                p["spec_yaml"] = pr.get("spec_yaml")
        # Server-side runtime cap on every job path (client value can never exceed 3600s).
        if p.get("max_runtime_s") is not None:
            try:
                mrt = float(p["max_runtime_s"])
            except (TypeError, ValueError) as exc:
                raise ValueError("runtime cap: max_runtime_s must be numeric") from exc
            if mrt <= 0 or mrt > DEFAULT_MAX_RUNTIME_S:
                raise ValueError(f"runtime cap exceeded: max_runtime_s must be within (0, {int(DEFAULT_MAX_RUNTIME_S)}]")
            p["max_runtime_s"] = mrt
        # Every BACKTEST/RESEARCH job is validated and budget-checked server-side (even internal callers).
        if jt in ("BACKTEST", "RESEARCH"):
            from quantlab.assistant.research_spec import (
                parse_spec_input,
                validate_research_job_spec,
            )

            if not p.get("spec_yaml"):
                raise ValueError("spec_required: BACKTEST/RESEARCH jobs require a validated spec_yaml")
            raw = parse_spec_input(str(p.get("spec_yaml")))
            validation = validate_research_job_spec(raw, max_runtime_s=p.get("max_runtime_s"), budget_acknowledged=bool(p.get("budget_acknowledged")))
            if not validation.get("valid"):
                raise ValueError("invalid_spec: " + "; ".join(str(x) for x in (validation.get("errors") or [])[:5]))
            if validation.get("hard_errors"):
                raise ValueError("budget_cap_exceeded: " + "; ".join(str(x) for x in validation.get("hard_errors")))
            if validation.get("budget_ack_required"):
                raise ValueError("budget_acknowledged_required: estimated resource use exceeds default budget; explicit approval is required")
            p.setdefault("budget_estimate", validation.get("estimate"))
            p["budget_acknowledged"] = bool(p.get("budget_acknowledged") or validation.get("within_budget"))
            if plan is None:
                plan = {
                    "validation": {"valid": True, "plan_hash": validation.get("plan_hash"), "n_configs": validation.get("n_configs")},
                    "estimate": validation.get("estimate"),
                    "budget_acknowledged": p["budget_acknowledged"],
                    "hard_caps": validation.get("estimate", {}).get("hard_caps"),
                }
        job_id = f"job_{dt.datetime.now(dt.UTC).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"
        ts = now_iso()
        p["mode"] = mode or p.get("mode") or self.mode
        p["replay_window"] = replay_window or p.get("replay_window") or self.replay_window
        title_clean = scrub_secrets(str(title or job_type))[:200]
        self.store.execute(
            """INSERT INTO jobs (job_id, parent_job_id, session_id, agent_runtime, job_type, title, research_id,
               submitted_at, status, progress, current_step, data_version, retry_count, max_retries,
               params_json, plan_json, idempotency_key, updated_at, trace_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id, parent_job_id, session_id, agent_runtime, jt, title_clean, research_id,
                ts, "QUEUED", 0.0, "queued", data_version, 0, max_retries,
                json.dumps(sanitize_deep(p), ensure_ascii=False, default=str),
                json.dumps(sanitize_deep(plan), ensure_ascii=False, default=str) if plan is not None else None,
                idempotency_key, ts, trace_id,
            ),
        )
        self.add_log(job_id, "INFO", f"job submitted: {jt} — {title_clean}", {"mode": p["mode"], "idempotency_key": idempotency_key})
        ev_mod.emit_event(self.store, "job_submitted", job_id=job_id, session_id=session_id, trace_id=trace_id, payload={"job_type": jt, "title": title_clean, "status": "QUEUED"}, dedupe_key=f"job_submitted:{job_id}")
        self._wake.set()
        job = self.get_job(job_id)
        return job or {"job_id": job_id, "status": "QUEUED"}

    def cancel_job(self, job_id: str, *, reason: str | None = None) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM jobs WHERE job_id=?", (job_id,))
        if not row:
            return {"ok": False, "error": f"job {job_id} not found"}
        status = str(row["status"])
        if status in TERMINAL:
            return {"ok": False, "error": f"job {job_id} already {status}", "status": status}
        ts = now_iso()
        if status in ("QUEUED", "WAITING_FOR_USER", "WAITING_FOR_DATA", "BLOCKED"):
            self.store.execute("UPDATE jobs SET status='CANCELLED', cancel_requested=1, completed_at=?, updated_at=?, error_code='CANCELLED', error_message=? WHERE job_id=?", (ts, ts, scrub_secrets(reason or "cancelled by user")[:300], job_id))
            self.add_log(job_id, "WARN", f"job cancelled before execution: {reason or 'user request'}")
            ev_mod.emit_event(self.store, "job_cancelled", job_id=job_id, session_id=row.get("session_id"), payload={"reason": reason or "user request", "status": "CANCELLED"})
            self._record_job_manifest(job_id, "CANCELLED", error=reason or "cancelled by user before execution")
            return {"ok": True, "status": "CANCELLED", "job_id": job_id}
        self.store.execute("UPDATE jobs SET status='CANCELLING', cancel_requested=1, updated_at=?, current_step='cancelling' WHERE job_id=?", (ts, job_id))
        job_dir = self.jobs_dir / job_id
        try:
            job_dir.mkdir(parents=True, exist_ok=True)
            (job_dir / "cancel.signal").write_text(ts, encoding="utf-8")
        except Exception:  # noqa: BLE001, SIM105
            pass
        with self._lock:
            entry = self._active.get(job_id)
        if entry is not None:
            entry["cancel_event"].set()
        self.add_log(job_id, "WARN", f"cancellation requested: {reason or 'user request'}")
        ev_mod.emit_event(self.store, "job_progress", job_id=job_id, session_id=row.get("session_id"), payload={"status": "CANCELLING", "current_step": "cancelling", "progress": row.get("progress") or 0.0})
        return {"ok": True, "status": "CANCELLING", "job_id": job_id}

    def retry_job(self, job_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM jobs WHERE job_id=?", (job_id,))
        if not row:
            return {"ok": False, "error": f"job {job_id} not found"}
        status = str(row["status"])
        if status not in ("FAILED", "INTERRUPTED", "CANCELLED"):
            return {"ok": False, "error": f"job {job_id} status {status} is not retryable"}
        rc = int(row.get("retry_count") or 0)
        if rc >= int(row.get("max_retries") or 2):
            return {"ok": False, "error": f"retry budget exhausted ({rc}/{row.get('max_retries')})"}
        ts = now_iso()
        # Retry is a fresh attempt for every job (with or without a chat session): clear old logs/artifacts rows.
        self.store.execute("DELETE FROM job_artifacts WHERE job_id=?", (job_id,))
        self.store.execute("DELETE FROM job_logs WHERE job_id=?", (job_id,))
        self.store.execute(
            """UPDATE jobs SET status='QUEUED', retry_count=?, cancel_requested=0, progress=0, current_step='requeued',
               started_at=NULL, completed_at=NULL, error_code=NULL, error_message=NULL, result_artifacts_json=NULL, updated_at=? WHERE job_id=?""",
            (rc + 1, ts, job_id),
        )
        self.add_log(job_id, "INFO", f"job requeued by user (attempt {rc + 2})")
        ev_mod.emit_event(self.store, "job_submitted", job_id=job_id, session_id=row.get("session_id"), payload={"retry": True, "retry_count": rc + 1, "status": "QUEUED"}, dedupe_key=f"job_retry:{job_id}:{rc + 1}")
        self._wake.set()
        return {"ok": True, "job": self.get_job(job_id)}

    # ------------------------------------------------------------------ worker
    def _loop(self) -> None:
        while not self._stop.is_set():
            row = self.store.one("SELECT * FROM jobs WHERE status='QUEUED' ORDER BY submitted_at, job_id LIMIT 1")
            if row is None:
                self._wake.wait(0.25)
                self._wake.clear()
                continue
            job_id = str(row["job_id"])
            ts = now_iso()
            cur = self.store.execute("UPDATE jobs SET status='STARTING', started_at=?, updated_at=?, current_step='starting' WHERE job_id=? AND status='QUEUED'", (ts, ts, job_id))
            if cur == 0:
                continue
            claimed = self.store.one("SELECT * FROM jobs WHERE job_id=?", (job_id,))
            if claimed is None:
                continue
            try:
                self._execute(claimed)
            except Exception as exc:  # noqa: BLE001
                self._finish_failed(job_id, "JOB_MANAGER_ERROR", f"{type(exc).__name__}: {exc}")

    def _execute(self, job: dict[str, Any]) -> None:
        job_id = str(job["job_id"])
        job_dir = self.jobs_dir / job_id
        out_dir = job_dir / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        params = _loads(job.get("params_json"), {}) or {}
        mode = params.get("mode") or self.mode
        spec_yaml = params.get("spec_yaml")
        if params.get("plan_id"):
            pr = self.store.one("SELECT * FROM research_plans WHERE plan_id=?", (str(params["plan_id"]),))
            if pr is None or str(pr.get("status")) not in ("APPROVING", "EXECUTED") or str(pr.get("decision") or "") != "EXECUTE":
                self._finish_failed(job_id, "PLAN_NOT_APPROVED", f"research plan {params.get('plan_id')} was not explicitly approved (status={pr.get('status') if pr else 'missing'})")
                return
            if not spec_yaml:
                spec_yaml = pr.get("spec_yaml")
        # write spec artifact
        if spec_yaml:
            (out_dir / "spec.yaml").write_text(str(spec_yaml), encoding="utf-8")
        req = {
            "job_id": job_id, "job_type": job["job_type"], "title": job.get("title"),
            "params": params, "spec_yaml": spec_yaml, "mode": mode, "replay_window": params.get("replay_window") or self.replay_window,
            "data_dir": str(self.settings.data_dir), "artifacts_dir": str(self.settings.artifacts_dir),
            "out_dir": str(out_dir),
        }
        req_path = job_dir / "request.json"
        req_path.write_text(json.dumps(req, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        cancel_event = threading.Event()
        ts = now_iso()
        self.store.execute("UPDATE jobs SET status='RUNNING', updated_at=?, current_step='running', data_version=?, code_version=? WHERE job_id=?", (ts, job.get("data_version"), _code_version(), job_id))
        self.add_log(job_id, "INFO", f"job started (mode={mode})")
        ev_mod.emit_event(self.store, "job_started", job_id=job_id, session_id=job.get("session_id"), payload={"job_type": job["job_type"], "mode": mode})
        proc: subprocess.Popen[Any] | None = None
        cancelled = False
        timed_out = False
        try:
            max_runtime = float(params.get("max_runtime_s") or DEFAULT_MAX_RUNTIME_S)
        except (TypeError, ValueError):
            max_runtime = DEFAULT_MAX_RUNTIME_S
        max_runtime = min(max(max_runtime, 1.0), DEFAULT_MAX_RUNTIME_S)
        started = time.time()
        last_progress: tuple[float, str] | None = None
        last_log_ts = 0.0
        try:
            env = dict(os.environ)
            env["PYTHONUNBUFFERED"] = "1"
            proc = subprocess.Popen(
                [sys.executable, "-m", "quantlab.assistant.job_exec", str(req_path)],
                cwd=str(job_dir), stdout=open(job_dir / "stdout.log", "w", encoding="utf-8"), stderr=open(job_dir / "stderr.log", "w", encoding="utf-8"),  # noqa: SIM115
                start_new_session=True, env=env,
            )
            with self._lock:
                self._active[job_id] = {"proc": proc, "cancel_event": cancel_event, "started": started}
            while True:
                cr = self.store.one("SELECT cancel_requested FROM jobs WHERE job_id=?", (job_id,)) or {}
                if cancel_event.is_set() or cr.get("cancel_requested"):
                    cancelled = True
                    break
                if self._stop.is_set():
                    # graceful web shutdown: leave job status; startup recovery will requeue/interrupt
                    self.add_log(job_id, "WARN", "web workspace shutdown while job running; startup recovery will requeue or mark INTERRUPTED")
                    with __import__("contextlib").suppress(Exception):
                        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                    return
                if time.time() - started > max_runtime:
                    timed_out = True
                    break
                if proc.poll() is not None:
                    break
                pfile = out_dir / "progress.json"
                if pfile.exists():
                    try:
                        pj = json.loads(pfile.read_text(encoding="utf-8"))
                        prog = float(pj.get("progress") or 0.0)
                        step = str(pj.get("current_step") or "running")
                        if last_progress is None or abs(prog - last_progress[0]) >= 0.02 or step != last_progress[1]:
                            last_progress = (prog, step)
                            self.store.execute("UPDATE jobs SET progress=?, current_step=?, updated_at=? WHERE job_id=?", (prog, step, now_iso(), job_id))
                            ev_mod.emit_event(self.store, "job_progress", job_id=job_id, session_id=job.get("session_id"), payload={"status": "RUNNING", "progress": prog, "current_step": step}, dedupe_key=f"prog:{job_id}:{step}:{int(prog * 100)}")
                    except Exception:  # noqa: BLE001, SIM105
                        pass
                lf = out_dir / "job.log"
                if lf.exists() and time.time() - last_log_ts > 0.5:
                    last_log_ts = time.time()
                    try:
                        lines = lf.read_text(encoding="utf-8").splitlines()
                        seen = self.store.one("SELECT COUNT(*) AS n FROM job_logs WHERE job_id=? AND level='CHILD'", (job_id,)) or {}
                        for line in lines[int(seen.get("n") or 0):][-20:]:
                            self.add_log(job_id, "CHILD", line[:400])
                    except Exception:  # noqa: BLE001, SIM105
                        pass
                time.sleep(0.15)
            if cancelled or timed_out:
                _kill_group(proc)
            try:
                exit_code = proc.wait(timeout=5.0)
            except Exception:  # noqa: BLE001
                _kill_group(proc)
                exit_code = proc.poll()
            # final progress/logs
            pfile = out_dir / "progress.json"
            if pfile.exists():
                try:
                    pj = json.loads(pfile.read_text(encoding="utf-8"))
                    self.store.execute("UPDATE jobs SET progress=?, current_step=?, updated_at=? WHERE job_id=?", (float(pj.get("progress") or 0.0), str(pj.get("current_step") or "finished"), now_iso(), job_id))
                except Exception:  # noqa: BLE001, SIM105
                    pass
        except Exception as exc:  # noqa: BLE001
            self._finish_failed(job_id, "JOB_EXECUTION_ERROR", f"{type(exc).__name__}: {exc}")
            return
        finally:
            with self._lock:
                self._active.pop(job_id, None)

        if cancelled:
            self.add_artifact(job_id, "log", "stdout.log", job_dir / "stdout.log") if (job_dir / "stdout.log").exists() else None
            ts = now_iso()
            self.store.execute("UPDATE jobs SET status='CANCELLED', completed_at=?, updated_at=?, error_code='CANCELLED', error_message='cancelled by user', current_step='cancelled' WHERE job_id=?", (ts, ts, job_id))
            self.add_log(job_id, "WARN", "job cancelled; subprocess group terminated")
            ev_mod.emit_event(self.store, "job_cancelled", job_id=job_id, session_id=job.get("session_id"), payload={"status": "CANCELLED", "reason": "user cancellation"})
            self._record_job_manifest(job_id, "CANCELLED", error="cancelled by user")
            return
        if timed_out:
            self._finish_failed(job_id, "JOB_TIMEOUT", f"job exceeded max runtime {int(max_runtime)}s; subprocess group terminated")
            return
        result_path = out_dir / "result.json"
        result = None
        if result_path.exists():
            try:
                result = json.loads(result_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                result = None
        if result is None:
            err_tail = ""
            for name in ("stderr.log", "stdout.log"):
                p = job_dir / name
                if p.exists():
                    with __import__("contextlib").suppress(Exception):
                        err_tail = scrub_secrets(p.read_text(encoding="utf-8")[-400:])
                    if err_tail.strip():
                        break
            self._finish_failed(job_id, "NO_RESULT", f"job subprocess exited {exit_code} without result: {err_tail[:300]}")
            return
        if result.get("cancelled"):
            ts = now_iso()
            self.store.execute("UPDATE jobs SET status='CANCELLED', completed_at=?, updated_at=?, error_code='CANCELLED', error_message='cancelled', current_step='cancelled' WHERE job_id=?", (ts, ts, job_id))
            ev_mod.emit_event(self.store, "job_cancelled", job_id=job_id, session_id=job.get("session_id"), payload={"status": "CANCELLED"})
            self._record_job_manifest(job_id, "CANCELLED", error="cancelled by subprocess")
            return
        if not result.get("ok"):
            if str(result.get("error_code")) == "WAITING_FOR_USER":
                ts = now_iso()
                self.store.execute("UPDATE jobs SET status='WAITING_FOR_USER', current_step=?, error_code=NULL, error_message=?, updated_at=? WHERE job_id=?", ("waiting_for_user", str(result.get("error") or "waiting for user decision")[:500], ts, job_id))
                self.add_log(job_id, "WARN", f"job paused WAITING_FOR_USER: {result.get('error')}")
                ev_mod.emit_event(self.store, "job_waiting_for_user", job_id=job_id, session_id=job.get("session_id"), payload={"status": "WAITING_FOR_USER", "current_step": "waiting_for_user", "message": result.get("error")})
                waiting_job = self.get_job(job_id)
                if waiting_job:
                    notify_job_state(self.store, waiting_job)
                return
            self._finish_failed(job_id, str(result.get("error_code") or "JOB_FAILED"), str(result.get("error") or "job failed"), result=result)
            return
        # collect artifacts (isolated job dir only)
        artifacts = []
        for p in sorted(out_dir.rglob("*")):
            if not p.is_file() or p.name in ("progress.json", "result.json", "job.log"):
                continue
            rel = p.relative_to(out_dir)
            if str(rel).startswith("lineage/"):
                continue
            kind = "report_html" if p.suffix == ".html" else ("report_md" if p.suffix == ".md" else ("plan" if p.name == "plan.json" else ("spec" if p.name == "spec.yaml" else "artifact")))
            artifacts.append(self.add_artifact(job_id, kind, str(rel), p))
        ts = now_iso()
        summary = result.get("summary")
        resource = {"wall_seconds": round(time.time() - started, 2), "peak_memory_mb": (summary or {}).get("peak_memory_mb") if isinstance(summary, dict) else None, "concurrency_slot": "heavy_jobs=1"}
        self.store.execute(
            "UPDATE jobs SET status='SUCCEEDED', completed_at=?, updated_at=?, progress=1.0, current_step='completed', result_artifacts_json=?, resource_usage_json=?, error_code=NULL, error_message=NULL WHERE job_id=?",
            (ts, ts, json.dumps(artifacts, ensure_ascii=False), json.dumps(resource, ensure_ascii=False), job_id),
        )
        self.add_log(job_id, "INFO", f"job succeeded in {resource['wall_seconds']}s; artifacts={len(artifacts)}")
        ev_mod.emit_event(self.store, "job_completed", job_id=job_id, session_id=job.get("session_id"), payload={"status": "SUCCEEDED", "summary": summary, "artifacts": artifacts, "resource_usage": resource})
        done = self.get_job(job_id)
        if done:
            notify_job_state(self.store, done)
        self._record_job_manifest(job_id, "SUCCEEDED", result=result, artifacts=artifacts)

    def _record_job_manifest(self, job_id: str, status: str, *, result: dict[str, Any] | None = None, error: str | None = None, artifacts: list[Any] | None = None) -> None:
        """Write an immutable Run Manifest for a finished AI Assistant/Research job (best-effort)."""
        try:
            import contextlib
            import json as _json
            from types import SimpleNamespace

            from quantlab.operations.run_manifest import record_run_manifest

            job = self.get_job(job_id) or {}
            payload: dict[str, Any] = {}
            with contextlib.suppress(Exception):
                payload = _json.loads(job.get("payload_json") or "{}")
            summary = (result or {}).get("summary") if isinstance(result, dict) else None
            data_version = None
            if isinstance(summary, dict):
                data_version = summary.get("data_version") or summary.get("dv")
            if data_version is None:
                data_version = payload.get("data_version")
            out_artifacts = []
            for a in artifacts or []:
                if isinstance(a, dict):
                    out_artifacts.append(a.get("name") or a.get("path") or a.get("kind"))
                else:
                    out_artifacts.append(str(a))
            job_type = str(job.get("job_type") or payload.get("job_type") or "AI_ASSISTANT")
            research_types = {"RESEARCH", "BACKTEST", "FACTOR_ANALYSIS", "AUTONOMOUS_RESEARCH", "PAPER_REPLICATION"}
            run_type = "RESEARCH_JOB" if job_type in research_types else "AI_ASSISTANT_JOB"
            record_run_manifest(
                SimpleNamespace(settings=self.settings),
                run_id=str(job_id),
                run_type=run_type,
                trigger=job_type,
                status=status,
                start_time=job.get("started_at") or job.get("created_at"),
                end_time=job.get("completed_at") or now_iso(),
                data_version=data_version,
                config_hash=payload.get("config_hash"),
                strategy_version=payload.get("strategy_version"),
                input_snapshot={k: payload.get(k) for k in ("job_type", "topic", "mode", "factors", "start", "end", "top_n", "rebalance", "spec_id", "plan_id", "research_spec") if k in payload},
                output_artifacts=out_artifacts,
                warnings=([str(error)[:200]] if error and status == "CANCELLED" else []),
                error_reason=(str(error)[:500] if (error and status in ("FAILED", "CANCELLED", "INTERRUPTED")) else None),
            )
        except Exception:  # noqa: BLE001
            pass

    def _finish_failed(self, job_id: str, code: str, message: str, *, result: dict[str, Any] | None = None) -> None:
        ts = now_iso()
        clean_msg = scrub_secrets(str(message))[:800]
        self.store.execute("UPDATE jobs SET status='FAILED', completed_at=?, updated_at=?, error_code=?, error_message=?, current_step='failed' WHERE job_id=?", (ts, ts, code[:60], clean_msg, job_id))
        self.add_log(job_id, "ERROR", f"job failed: {code}: {clean_msg}")
        ev_mod.emit_event(self.store, "job_failed", job_id=job_id, session_id=(self.get_job(job_id) or {}).get("session_id"), payload={"status": "FAILED", "error_code": code, "error": clean_msg})
        job = self.get_job(job_id)
        if job:
            notify_job_state(self.store, job)
        self._record_job_manifest(job_id, "FAILED", result=result, error=f"{code}: {clean_msg}")

    def set_waiting_for_user(self, job_id: str, *, current_step: str, message: str | None = None) -> dict[str, Any] | None:
        ts = now_iso()
        self.store.execute("UPDATE jobs SET status='WAITING_FOR_USER', current_step=?, updated_at=?, error_message=? WHERE job_id=?", (current_step[:120], ts, scrub_secrets(message or "")[:500], job_id))
        ev_mod.emit_event(self.store, "job_waiting_for_user", job_id=job_id, payload={"status": "WAITING_FOR_USER", "current_step": current_step, "message": message})
        job = self.get_job(job_id)
        if job:
            notify_job_state(self.store, job)
        return job

    def active_process_count(self) -> int:
        with self._lock:
            return sum(1 for v in self._active.values() if v["proc"].poll() is None)

    def shutdown_kill(self) -> None:
        with self._lock:
            entries = list(self._active.values())
        for e in entries:
            e["cancel_event"].set()
            _kill_group(e["proc"])
        self.stop()


def _kill_group(proc: subprocess.Popen[Any], grace_s: float = 3.0) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:  # noqa: BLE001
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            return
    deadline = time.time() + grace_s
    while time.time() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        with __import__("contextlib").suppress(Exception):
            proc.kill()
    with __import__("contextlib").suppress(Exception):
        proc.wait(timeout=2.0)


def _loads(text: Any, default: Any) -> Any:
    if text is None:
        return default
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return default


def _code_version() -> str | None:
    try:
        from quantlab.experiments.fingerprint import compute_implementation_fingerprint

        fp = compute_implementation_fingerprint()
        return f"{fp.fingerprint}:{fp.git_commit or ''}"[:80]
    except Exception:  # noqa: BLE001
        return None


__all__ = ["JobManager", "JOB_TYPES", "STATUSES", "TERMINAL"]
