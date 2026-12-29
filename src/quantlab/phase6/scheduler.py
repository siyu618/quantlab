"""Phase 6.5 Research Scheduler: lightweight SQLite queue + finite autonomous runner.

No distributed system.  States: PENDING, READY, RUNNING, PAUSED, COMPLETED,
FAILED, CANCELLED, BLOCKED, BUDGET_EXCEEDED.  Priorities combine economic
rationale, evidence strength, novelty, difference, falsifiability, data
availability, cost and expected information gain — never historical return
alone.  Supports locks/idempotency/resume/retry/deps/timeout/resource budgets
and a finite autonomous loop with enforced caps.  External LLM reasoning is
handed off via structured work packages / WAITING_FOR_AGENT; token budget is
reported as ``unknown`` when the runtime does not expose it.
"""

from __future__ import annotations

import os
import resource
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from quantlab.phase6 import common

STATES = ("PENDING", "READY", "RUNNING", "PAUSED", "COMPLETED", "FAILED", "CANCELLED", "BLOCKED", "BUDGET_EXCEEDED")

COMPONENT_WEIGHTS = {
    "economic_rationale": 0.18,
    "historical_evidence": 0.15,
    "novelty": 0.15,
    "difference_from_existing": 0.12,
    "falsifiability": 0.15,
    "data_availability": 0.10,
    "expected_information_gain": 0.10,
    "cost_efficiency": 0.05,
}


def compute_priority(components: dict[str, Any] | None = None) -> tuple[float, dict[str, float]]:
    """Combine pre-registered priority inputs; never uses historical backtest return."""
    comp = {k: float((components or {}).get(k, 0.5)) for k in COMPONENT_WEIGHTS}
    for k in comp:
        comp[k] = max(0.0, min(1.0, comp[k]))
    score = sum(COMPONENT_WEIGHTS[k] * comp[k] for k in COMPONENT_WEIGHTS)
    return round(score, 6), comp


def _row(r: Any) -> dict[str, Any]:
    if r is None:
        return {}
    d = dict(r)
    for k in ("payload", "components", "dependencies", "resource_budget", "result", "resume_checkpoint"):
        jk = f"{k}_json"
        if jk in d:
            d[k] = common.from_json(d.pop(jk))
    return d


def submit_job(
    store: Any,
    kind: str,
    title: str,
    payload: dict[str, Any] | None = None,
    *,
    dedupe_key: str | None = None,
    priority_components: dict[str, Any] | None = None,
    novelty_score: float | None = None,
    evidence_strength: float | None = None,
    expected_information_gain: float | None = None,
    estimated_runtime_seconds: float = 60.0,
    estimated_memory_mb: float = 1024.0,
    max_experiments: int | None = None,
    dependencies: list[str] | None = None,
    retry_limit: int = 0,
    timeout_seconds: float | None = None,
    resource_budget: dict[str, Any] | None = None,
    parent_job_id: str | None = None,
    hypothesis_id: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    if kind not in ("research_spec", "agent_step", "gap_discovery", "analysis", "noop"):
        raise ValueError(f"unknown job kind {kind}")
    now = common.now()
    score, comps = compute_priority(priority_components)
    deps = list(dependencies or [])
    k = dedupe_key or f"{kind}:{title}:{common.canonical_hash(payload or {})[:12]}"
    with common.db(store) as con:
        ex = con.execute("SELECT * FROM queue_jobs WHERE dedupe_key=?", (k,)).fetchone()
        if ex is not None:
            out = _row(ex)
            out["idempotent_existing"] = True
            return out
        # cycle detection on deps (job_ids or dedupe_keys)
        dep_ids = []
        for d in deps:
            r = con.execute("SELECT job_id FROM queue_jobs WHERE job_id=? OR dedupe_key=?", (d, d)).fetchone()
            if r is None:
                raise ValueError(f"dependency not found: {d}")
            dep_ids.append(r["job_id"])
        # simple cycle check following dependencies
        def reaches(start: str, target: str, seen: set[str]) -> bool:
            if start == target:
                return True
            if start in seen:
                return False
            seen.add(start)
            r = con.execute("SELECT dependencies_json FROM queue_jobs WHERE job_id=?", (start,)).fetchone()
            if r is None:
                return False
            for nd in common.from_json(r["dependencies_json"]) or []:
                if reaches(str(nd), target, seen):
                    return True
            return False

        jid = job_id or f"job_{uuid.uuid4().hex[:12]}"
        for d in dep_ids:
            if reaches(d, jid, set()):
                raise ValueError("cyclic dependency detected")
        status = "PENDING"
        con.execute(
            """INSERT INTO queue_jobs (job_id, dedupe_key, kind, title, payload_json, status, priority, components_json,
               novelty_score, evidence_strength, expected_information_gain, economic_rationale_score, falsifiability_score,
               data_availability_score, cost_score, estimated_runtime_seconds, estimated_memory_mb, max_experiments,
               experiments_used, dependencies_json, retry_limit, attempts, timeout_seconds, resource_budget_json,
               created_at, parent_job_id, hypothesis_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                jid, k, kind, title, common.to_json(payload or {}), status, score, common.to_json(comps),
                novelty_score if novelty_score is not None else comps["novelty"],
                evidence_strength if evidence_strength is not None else comps["historical_evidence"],
                expected_information_gain if expected_information_gain is not None else comps["expected_information_gain"],
                comps["economic_rationale"], comps["falsifiability"], comps["data_availability"], comps["cost_efficiency"],
                estimated_runtime_seconds, estimated_memory_mb, max_experiments, 0, common.to_json(dep_ids),
                retry_limit, 0, timeout_seconds, common.to_json(resource_budget or {}), now, parent_job_id, hypothesis_id,
            ),
        )
        return _row(con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (jid,)).fetchone())


def get_job(store: Any, job_id: str) -> dict[str, Any] | None:
    with common.db(store) as con:
        r = con.execute("SELECT * FROM queue_jobs WHERE job_id=? OR dedupe_key=?", (job_id, job_id)).fetchone()
        return _row(r) if r is not None else None


def list_jobs(store: Any, *, status: str | None = None, kind: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    with common.db(store) as con:
        q = "SELECT * FROM queue_jobs WHERE 1=1"
        params: list[Any] = []
        if status:
            q += " AND status=?"
            params.append(status)
        if kind:
            q += " AND kind=?"
            params.append(kind)
        q += " ORDER BY priority DESC, created_at, job_id LIMIT ?"
        params.append(int(limit))
        return [_row(r) for r in con.execute(q, params).fetchall()]


def dependents_ready(store: Any, job: dict[str, Any]) -> bool:
    deps = job.get("dependencies") or []
    if not deps:
        return True
    with common.db(store) as con:
        for d in deps:
            r = con.execute("SELECT status FROM queue_jobs WHERE job_id=?", (d,)).fetchone()
            if r is None or r["status"] != "COMPLETED":
                return False
    return True


def refresh_ready(store: Any) -> None:
    """Promote PENDING jobs with satisfied deps to READY; block waiting on failed/cancelled deps."""
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM queue_jobs WHERE status IN ('PENDING','BLOCKED')").fetchall()
        for r in rows:
            deps = common.from_json(r["dependencies_json"]) or []
            dep_states = []
            for d in deps:
                dr = con.execute("SELECT status FROM queue_jobs WHERE job_id=?", (d,)).fetchone()
                dep_states.append(dr["status"] if dr else "MISSING")
            if any(s in ("FAILED", "CANCELLED") for s in dep_states):
                con.execute("UPDATE queue_jobs SET status='BLOCKED', error='dependency failed/cancelled' WHERE job_id=?", (r["job_id"],))
            elif all(s == "COMPLETED" for s in dep_states):
                con.execute("UPDATE queue_jobs SET status='READY' WHERE job_id=?", (r["job_id"],))


def _expire_locks(store: Any) -> None:
    """Recover jobs whose worker lock expired (interrupted process)."""
    now = common.now()
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM queue_jobs WHERE status='RUNNING'").fetchall()
        for r in rows:
            exp = r["lock_expires_at"]
            if exp and str(exp) < now:
                new_status = "PENDING" if int(r["attempts"] or 0) <= int(r["retry_limit"] or 0) + 1 else "FAILED"
                con.execute(
                    "UPDATE queue_jobs SET status=?, worker_id=NULL, lock_token=NULL, lock_expires_at=NULL, error='recovered expired lock', heartbeat_at=? WHERE job_id=?",
                    (new_status, now, r["job_id"]),
                )


def acquire_job(store: Any, worker_id: str = "worker", *, job_id: str | None = None, lock_seconds: float = 3600.0) -> dict[str, Any] | None:
    """Atomically claim a READY job (or PENDING with satisfied deps) using a SQLite lock token."""
    _expire_locks(store)
    refresh_ready(store)
    now_dt = __import__("datetime").datetime.now(__import__("datetime").UTC)
    expires = (now_dt + __import__("datetime").timedelta(seconds=float(lock_seconds))).strftime("%Y-%m-%dT%H:%M:%SZ")
    now = common.now()
    con = common.connect(store)
    try:
        con.execute("BEGIN IMMEDIATE")
        if job_id:
            r = con.execute("SELECT * FROM queue_jobs WHERE job_id=? AND status IN ('READY','PENDING','PAUSED')", (job_id,)).fetchone()
            if r is not None and r["status"] == "PENDING":
                deps = common.from_json(r["dependencies_json"]) or []
                ok = all((con.execute("SELECT status FROM queue_jobs WHERE job_id=?", (d,)).fetchone() or {"status": None})["status"] == "COMPLETED" for d in deps)
                if not ok:
                    r = None
            if r is not None and r["status"] == "PAUSED":
                r = None
        else:
            r = con.execute("SELECT * FROM queue_jobs WHERE status='READY' ORDER BY priority DESC, created_at, job_id LIMIT 1").fetchone()
        if r is None:
            con.commit()
            return None
        jid = r["job_id"]
        token = f"{worker_id}:{uuid.uuid4().hex[:12]}"
        con.execute(
            """UPDATE queue_jobs SET status='RUNNING', worker_id=?, lock_token=?, lock_expires_at=?, started_at=COALESCE(started_at, ?),
               heartbeat_at=?, attempts=attempts+1 WHERE job_id=?""",
            (worker_id, token, expires, now, now, jid),
        )
        con.commit()
        out = _row(con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (jid,)).fetchone())
        return out
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def finish_job(store: Any, job_id: str, *, status: str, result: dict[str, Any] | None = None, error: str | None = None, experiments_used: int | None = None) -> dict[str, Any]:
    if status not in STATES:
        raise ValueError(f"bad status {status}")
    now = common.now()
    with common.db(store) as con:
        cur = con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone()
        if cur is None:
            raise KeyError(f"job not found: {job_id}")
        r = int(cur["retry_limit"] or 0)
        attempts = int(cur["attempts"] or 0)
        if status == "FAILED" and attempts <= r:
            # retryable: requeue pending
            status = "PENDING"
            error = f"retry scheduled after attempt {attempts}/{r + 1}: {error}"
        con.execute(
            """UPDATE queue_jobs SET status=?, finished_at=?, error=?, result_json=?, experiments_used=COALESCE(?, experiments_used),
               worker_id=NULL, lock_token=NULL, lock_expires_at=NULL, heartbeat_at=? WHERE job_id=?""",
            (status, now if status in ("COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXCEEDED") else None, error,
             common.to_json(result or {}), experiments_used, now, job_id),
        )
        return _row(con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone())


def pause_job(store: Any, job_id: str, *, reason: str = "") -> dict[str, Any]:
    with common.db(store) as con:
        r = con.execute("SELECT status FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone()
        if r is None:
            raise KeyError(f"job not found: {job_id}")
        if r["status"] not in ("PENDING", "READY", "RUNNING"):
            raise ValueError(f"cannot pause job in status {r['status']}")
        con.execute("UPDATE queue_jobs SET status='PAUSED', error=?, resume_checkpoint_json=COALESCE(resume_checkpoint_json, ?) WHERE job_id=?", (reason or "paused by user", common.to_json({"paused_at": common.now(), "reason": reason}), job_id))
        return _row(con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone())


def resume_job(store: Any, job_id: str) -> dict[str, Any]:
    with common.db(store) as con:
        r = con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone()
        if r is None:
            raise KeyError(f"job not found: {job_id}")
        if r["status"] != "PAUSED":
            raise ValueError(f"cannot resume job in status {r['status']}")
        con.execute("UPDATE queue_jobs SET status='PENDING', worker_id=NULL, lock_token=NULL, lock_expires_at=NULL WHERE job_id=?", (job_id,))
        return _row(con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone())


def cancel_job(store: Any, job_id: str, *, reason: str = "") -> dict[str, Any]:
    now = common.now()
    with common.db(store) as con:
        r = con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone()
        if r is None:
            raise KeyError(f"job not found: {job_id}")
        if r["status"] in ("COMPLETED",):
            raise ValueError("cannot cancel completed job")
        con.execute("UPDATE queue_jobs SET status='CANCELLED', finished_at=?, error=?, worker_id=NULL, lock_token=NULL, lock_expires_at=NULL WHERE job_id=?", (now, reason or "cancelled", job_id))
        return _row(con.execute("SELECT * FROM queue_jobs WHERE job_id=?", (job_id,)).fetchone())


def history(store: Any, *, limit: int = 200) -> list[dict[str, Any]]:
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM queue_jobs ORDER BY COALESCE(finished_at, started_at, created_at) DESC LIMIT ?", (int(limit),)).fetchall()
        return [_row(r) for r in rows]


def _peak_rss_mb() -> float:
    try:
        rss = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return round(rss / (1024.0 * 1024.0) if sys.platform == "darwin" else rss / 1024.0, 2)
    except Exception:  # noqa: BLE001
        return 0.0


def _default_handler(store: Any, job: dict[str, Any]) -> dict[str, Any]:
    kind = job["kind"]
    payload = job.get("payload") or {}
    if kind == "noop":
        return {"status": "COMPLETED", "result": {"echo": payload}}
    if kind == "agent_step":
        return {"status": "WAITING_FOR_AGENT", "result": {"reason": "external Agent/LLM step required; structured handoff created", "work_package": payload}}
    if kind == "gap_discovery":
        from quantlab.phase6.gaps import discover_gaps

        res = discover_gaps(store)
        return {"status": "COMPLETED", "result": {"n_gaps": res["total_gaps"], "by_type": res.get("by_type")}}
    if kind == "research_spec":
        rid = payload.get("research_id")
        if not rid:
            return {"status": "FAILED", "error": "research_id missing in payload", "result": {}}
        from quantlab.engine import registry as ereg

        version = payload.get("version")
        force = bool(payload.get("force", False))
        max_exp = job.get("max_experiments")
        summary = ereg.run_registered(store, rid, version=version, force=force)
        n_exp = int(summary.get("n_experiments") or 0)
        if max_exp is not None and n_exp > int(max_exp):
            return {"status": "BUDGET_EXCEEDED", "error": f"n_experiments {n_exp} > job max_experiments {max_exp}", "result": {"run_id": summary.get("run_id"), "n_experiments": n_exp}, "experiments_used": n_exp}
        status_map = {"COMPLETED": "COMPLETED", "FAILED": "FAILED"}
        return {"status": status_map.get(str(summary.get("status")), "FAILED"), "result": {"run_id": summary.get("run_id"), "status": summary.get("status"), "n_experiments": n_exp, "quality_gate_summary": summary.get("quality_gate_summary")}, "error": summary.get("error"), "experiments_used": n_exp}
    if kind == "analysis":
        return {"status": "COMPLETED", "result": {"note": "analysis job recorded", "payload_keys": sorted(payload)}}
    return {"status": "FAILED", "error": f"unknown job kind {kind}"}


def _run_claimed(store: Any, claimed: dict[str, Any], executor_fn: Callable[[Any, dict[str, Any]], dict[str, Any]] | None = None) -> dict[str, Any]:
    job_id = claimed["job_id"]
    t0 = time.monotonic()
    try:
        out = (executor_fn or _default_handler)(store, claimed)
        status = str(out.get("status", "COMPLETED"))
        if status == "WAITING_FOR_AGENT":
            with common.db(store) as con:
                con.execute("UPDATE queue_jobs SET status='READY', worker_id=NULL, lock_token=NULL, lock_expires_at=NULL WHERE job_id=?", (job_id,))
            res = get_job(store, job_id) or claimed
            res["waiting_for_agent"] = True
            res["result"] = out.get("result")
            return res
        finished = finish_job(store, job_id, status=status, result=out.get("result"), error=out.get("error"), experiments_used=out.get("experiments_used"))
        finished["elapsed_seconds"] = round(time.monotonic() - t0, 3)
        finished["peak_memory_mb"] = _peak_rss_mb()
        return finished
    except Exception as exc:  # noqa: BLE001
        return finish_job(store, job_id, status="FAILED", error=f"{type(exc).__name__}: {exc}")


def execute_job(store: Any, job_id: str, *, executor_fn: Callable[[Any, dict[str, Any]], dict[str, Any]] | None = None) -> dict[str, Any]:
    job = get_job(store, job_id)
    if job is None:
        raise KeyError(f"job not found: {job_id}")
    if job["status"] == "PAUSED":
        return job
    claimed = acquire_job(store, worker_id=f"worker_{os.getpid()}", job_id=job_id)
    if claimed is None:
        return get_job(store, job_id) or job
    return _run_claimed(store, claimed, executor_fn)


def run_queue(
    store: Any,
    *,
    max_jobs: int | None = None,
    max_runtime_minutes: float | None = None,
    max_experiments: int | None = None,
    max_memory_gb: float = 24.0,
    max_workers: int = 1,
    executor_fn: Callable[[Any, dict[str, Any]], dict[str, Any]] | None = None,
    dry_run: bool = False,
    job_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Finite queue execution loop (no infinite default). Budgets are enforced."""
    refresh_ready(store)
    t0 = time.monotonic()
    max_workers = max(1, int(max_workers))
    processed: list[dict[str, Any]] = []
    waiting_for_agent: list[str] = []
    stopped_reason = None
    exp_used = 0
    if dry_run:
        ready = [j for j in list_jobs(store, limit=1000) if j["status"] in ("READY", "PENDING") and dependents_ready(store, j)]
        if job_ids:
            ready = [j for j in ready if j["job_id"] in job_ids]
        return {"status": "DRY_RUN", "n_ready": len(ready), "jobs": [{"job_id": j["job_id"], "title": j["title"], "priority": j["priority"], "kind": j["kind"]} for j in ready[: max_jobs or len(ready)]], "budgets": {"max_jobs": max_jobs, "max_experiments": max_experiments, "max_runtime_minutes": max_runtime_minutes, "max_memory_gb": max_memory_gb}}
    while True:
        if max_jobs is not None and len(processed) >= int(max_jobs):
            stopped_reason = "max_jobs reached"
            break
        if max_runtime_minutes is not None and (time.monotonic() - t0) / 60.0 >= float(max_runtime_minutes):
            stopped_reason = "max_runtime_minutes reached"
            break
        if max_experiments is not None and exp_used >= int(max_experiments):
            stopped_reason = "max_experiments reached"
            break
        if _peak_rss_mb() > float(max_memory_gb) * 1024.0:
            stopped_reason = "max_memory_gb reached"
            break
        _expire_locks(store)
        refresh_ready(store)
        if job_ids:
            pick = None
            for jid in job_ids:
                if any(p["job_id"] == jid for p in processed):
                    continue
                j = get_job(store, jid)
                if j and j["status"] in ("READY", "PENDING") and dependents_ready(store, j):
                    pick = j
                    break
            if pick is None:
                stopped_reason = "no runnable requested jobs"
                break
            claimed = acquire_job(store, worker_id=f"worker_{os.getpid()}", job_id=pick["job_id"])
        else:
            # select highest priority ready
            ready = [j for j in list_jobs(store, status="READY", limit=1000)]
            if not ready:
                stopped_reason = "queue empty"
                break
            claimed = acquire_job(store, worker_id=f"worker_{os.getpid()}", job_id=ready[0]["job_id"])
        if claimed is None:
            stopped_reason = "no claimable job"
            break
        jid = claimed["job_id"]
        kind = claimed["kind"]
        if kind == "agent_step":
            with common.db(store) as con:
                con.execute("UPDATE queue_jobs SET status='READY', worker_id=NULL, lock_token=NULL, lock_expires_at=NULL WHERE job_id=?", (jid,))
            waiting_for_agent.append(jid)
            processed.append({"job_id": jid, "kind": kind, "status": "WAITING_FOR_AGENT"})
            stopped_reason = "WAITING_FOR_AGENT"
            break
        out = _run_claimed(store, claimed, executor_fn)
        processed.append({"job_id": jid, "kind": kind, "status": out.get("status"), "experiments_used": out.get("experiments_used"), "error": out.get("error")})
        exp_used += int(out.get("experiments_used") or 0)
        if out.get("status") in ("FAILED", "BUDGET_EXCEEDED"):
            # continue independent jobs unless dependency chain blocks; record and keep going
            pass
        refresh_ready(store)
    summary = {
        "schema": "quantlab.queue_run.v1",
        "status": "WAITING_FOR_AGENT" if waiting_for_agent else "COMPLETED",
        "processed": processed,
        "n_processed": len(processed),
        "experiments_used": exp_used,
        "elapsed_seconds": round(time.monotonic() - t0, 3),
        "peak_memory_mb": _peak_rss_mb(),
        "stopped_reason": stopped_reason,
        "waiting_for_agent": waiting_for_agent,
        "budgets": {"max_jobs": max_jobs, "max_experiments": max_experiments, "max_runtime_minutes": max_runtime_minutes, "max_memory_gb": max_memory_gb, "max_workers": max_workers},
    }
    common.write_json(common.artifacts_dir(store) / "queue_runs" / f"run_{int(time.time())}.json", summary)
    return summary


# ------------------------------------------------------ autonomous runner
def autonomous_plan(
    store: Any,
    *,
    max_hypotheses: int = 5,
    max_experiments: int = 60,
    max_runtime_minutes: float = 120.0,
    max_memory_gb: float = 24.0,
    allow_agent_handoff: bool = True,
) -> dict[str, Any]:
    """Build a structured finite autonomous work package.

    Deterministic parts (gap ranking, hypothesis listing, budget assertion)
    are filled by QuantLab; reasoning steps (new hypotheses/specs) require an
    external Agent.  If none exist the status is explicitly WAITING_FOR_AGENT.
    """
    from quantlab.phase6.gaps import list_gaps
    from quantlab.phase6.hypotheses import list_hypotheses

    gaps = list_gaps(store, status="OPEN", limit=80)
    hyps = list_hypotheses(store, limit=500)
    ready_hyps = [h for h in hyps if h.get("status") in ("CRITICIZED", "REGISTERED", "QUEUED")]
    work_package = {
        "schema": "quantlab.autonomous_work_package.v1",
        "created_at": common.now(),
        "budgets": {
            "max_hypotheses": int(max_hypotheses), "max_experiments": int(max_experiments),
            "max_runtime_minutes": float(max_runtime_minutes), "max_memory_gb": float(max_memory_gb),
            "token_budget": "unknown",
            "token_budget_note": "runtime does not expose token usage; no fabricated token statistics",
        },
        "selected_gaps": gaps[: int(max_hypotheses) * 3],
        "existing_hypotheses": [
            {"hypothesis_id": h["hypothesis_id"], "version": h["version"], "status": h["status"], "title": h.get("title"), "source": h.get("source")}
            for h in hyps
        ],
        "runnable_hypotheses": [
            {"hypothesis_id": h["hypothesis_id"], "status": h["status"], "title": h.get("title")}
            for h in ready_hyps
        ][: int(max_hypotheses)],
        "agent_handoff": {
            "required": len(ready_hyps) == 0,
            "instructions": [
                "Read real research memory (memory list/search), Paper KB (knowledge search/contradictions), gap list (gap list --json), and failures.",
                "Propose >=10 evidence-backed hypotheses distinct from Phase 6 first-round studies A-F using the full hypothesis schema.",
                "Run duplicate check, independent pre-critic, select <=max_hypotheses by value/cost, pre-register before unknown results.",
                "Generate Spec V2 YAML configs under configs/research/phase6/autonomous/ (new configs only, no source edits).",
                "Submit research_spec jobs (queue submit) and run bounded autonomous run.",
            ],
            "hypothesis_schema_source": "src/quantlab/phase6/hypotheses.py:REQUIRED_FIELDS",
            "no_infinite_loop": True,
        },
    }
    status = "WAITING_FOR_AGENT" if (len(ready_hyps) == 0 and allow_agent_handoff) else "PLANNED"
    work_package["status"] = status
    common.write_json(common.artifacts_dir(store) / "autonomous" / "work_package.json", work_package)
    # register governance budget (manual approval needed to expand)
    import contextlib as _ctx

    from quantlab.phase6 import ledger
    with _ctx.suppress(Exception):
        ledger.set_budget(store, "autonomous_round", "current", max_hypotheses=int(max_hypotheses), max_experiments=int(max_experiments), note="autonomous plan budget; expansion requires manual approval")
    return work_package


def autonomous_run(
    store: Any,
    *,
    max_hypotheses: int = 5,
    max_experiments: int = 60,
    max_runtime_minutes: float = 120.0,
    max_memory_gb: float = 24.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Finite autonomous execution: only runs pre-registered research_spec jobs; caps enforced."""
    from quantlab.phase6.hypotheses import list_hypotheses

    t0 = time.monotonic()
    refresh_ready(store)
    reg_hyps = [h for h in list_hypotheses(store, limit=500) if h.get("status") in ("REGISTERED", "QUEUED")]
    # jobs already submitted that are runnable
    jobs = [j for j in list_jobs(store, limit=2000) if j["status"] in ("READY", "PENDING") and j["kind"] == "research_spec" and dependents_ready(store, j)]
    if not reg_hyps and not jobs:
        plan = autonomous_plan(store, max_hypotheses=max_hypotheses, max_experiments=max_experiments, max_runtime_minutes=max_runtime_minutes, max_memory_gb=max_memory_gb)
        return {
            "schema": "quantlab.autonomous_run.v1",
            "status": "WAITING_FOR_AGENT",
            "reason": "no registered/queued hypotheses or research_spec jobs; external Agent reasoning required (no fake autonomous reasoning)",
            "work_package": str(common.artifacts_dir(store) / "autonomous" / "work_package.json"),
            "budgets": plan["budgets"],
            "token_budget": "unknown",
        }
    if dry_run:
        ready = [{"job_id": j["job_id"], "title": j["title"], "priority": j["priority"], "kind": j["kind"]} for j in jobs[: int(max_experiments)]]
        return {"schema": "quantlab.autonomous_run.v1", "status": "DRY_RUN", "jobs": ready, "budgets": {"max_hypotheses": max_hypotheses, "max_experiments": max_experiments, "max_runtime_minutes": max_runtime_minutes, "max_memory_gb": max_memory_gb}, "token_budget": "unknown"}
    # cap jobs to max_experiments (configs/experiments counted at job level initially; runtime stops earlier if exceeded)
    selected_jobs = jobs[: max(0, int(max_experiments))]
    # limit by max_hypotheses families/hypothesis ids
    seen_h = set()
    capped = []
    for j in selected_jobs:
        hid = j.get("hypothesis_id") or (j.get("payload") or {}).get("hypothesis_id")
        if hid and hid not in seen_h and len(seen_h) >= int(max_hypotheses):
            continue
        if hid:
            seen_h.add(hid)
        capped.append(j["job_id"])
    res = run_queue(
        store, max_jobs=len(capped), max_runtime_minutes=max_runtime_minutes,
        max_experiments=max_experiments, max_memory_gb=max_memory_gb, max_workers=1,
        job_ids=capped or None,
    )
    res["schema"] = "quantlab.autonomous_run.v1"
    res["autonomous_budgets"] = {"max_hypotheses": max_hypotheses, "max_experiments": max_experiments, "max_runtime_minutes": max_runtime_minutes, "max_memory_gb": max_memory_gb}
    res["token_budget"] = "unknown"
    res["elapsed_seconds"] = round(time.monotonic() - t0, 3)
    common.write_json(common.artifacts_dir(store) / "autonomous" / "last_run.json", res)
    return res


def autonomous_status(store: Any) -> dict[str, Any]:
    from quantlab.phase6 import ledger
    from quantlab.phase6.hypotheses import list_hypotheses

    jobs = list_jobs(store, limit=2000)
    by_state: dict[str, int] = {}
    for j in jobs:
        by_state[j["status"]] = by_state.get(j["status"], 0) + 1
    hyps = list_hypotheses(store, limit=2000)
    hyp_states: dict[str, int] = {}
    for h in hyps:
        hyp_states[h["status"]] = hyp_states.get(h["status"], 0) + 1
    waiting = [j["job_id"] for j in jobs if j["status"] == "READY" and j["kind"] == "agent_step"]
    status = "WAITING_FOR_AGENT" if waiting or not any(h["status"] in ("REGISTERED", "QUEUED", "RUNNING") for h in hyps) else "ACTIVE"
    return {
        "schema": "quantlab.autonomous_status.v1",
        "status": status,
        "jobs_total": len(jobs),
        "jobs_by_state": by_state,
        "hypotheses_total": len(hyps),
        "hypotheses_by_status": hyp_states,
        "waiting_for_agent_jobs": waiting,
        "budgets": ledger.budget_status(store),
        "token_budget": "unknown",
        "last_work_package": str(common.artifacts_dir(store) / "autonomous" / "work_package.json"),
    }


def autonomous_report(store: Any, *, out_dir: Path | None = None) -> dict[str, Any]:
    from quantlab.phase6 import ledger

    st = autonomous_status(store)
    out = out_dir or (common.artifacts_dir(store) / "autonomous")
    out.mkdir(parents=True, exist_ok=True)
    payload = {"schema": "quantlab.autonomous_report.v1", "status": st, "ledger": ledger.summary(store), "jobs": history(store, limit=500)}
    common.write_json(out / "autonomous_report.json", payload)
    return {"json": str(out / "autonomous_report.json"), "status": st["status"], "jobs_total": st["jobs_total"], "hypotheses_total": st["hypotheses_total"]}
