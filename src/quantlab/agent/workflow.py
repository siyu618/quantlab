"""Lightweight research workflow DAG with checkpoints, resume, retry,
timeout, cancel, parallel independent steps and cache invalidation.

No external scheduler.  Every step persists its state in SQLite
(``workflow_steps``) and a JSON checkpoint under
``artifacts/research/phase4/runs/<run_id>/steps/<step>.json``.  Cache keys
include the plan hash, warehouse data version, implementation code fingerprint
and step inputs, so a code/config/data-version change invalidates checkpoints.
"""

from __future__ import annotations

import concurrent.futures as cf
import contextlib
import datetime as dt
import hashlib
import json
import resource
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quantlab.agent.envelope import ErrorCode
from quantlab.agent.spec import current_data_version, git_commit, plan_hash
from quantlab.agent.store import connect, now_utc, phase4_root


@dataclass
class StepResult:
    status: str = "completed"  # completed | failed | skipped | blocked | timeout | cancelled
    summary: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)
    artifacts: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    gate: str | None = None
    blocking: bool = False
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "summary": self.summary,
            "metrics": self.metrics,
            "artifacts": self.artifacts,
            "outputs": self.outputs,
            "gate": self.gate,
            "blocking": self.blocking,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> StepResult:
        return cls(
            status=str(d.get("status", "completed")),
            summary=str(d.get("summary", "")),
            metrics=d.get("metrics") or {},
            artifacts=d.get("artifacts") or {},
            outputs=d.get("outputs") or {},
            gate=d.get("gate"),
            blocking=bool(d.get("blocking", False)),
            error=d.get("error"),
        )


@dataclass
class Step:
    name: str
    fn: Callable[[dict[str, Any]], StepResult | dict[str, Any]]
    deps: tuple[str, ...] = ()
    recoverable: bool = True
    retries: int = 0
    timeout_seconds: float | None = None
    cacheable: bool = True
    gate_required: bool = False
    description: str = ""


class WorkflowError(Exception):
    def __init__(self, message: str, *, code: str = ErrorCode.WORKFLOW_FAILED, payload: Any = None):
        super().__init__(message)
        self.code = code
        self.payload = payload


def _peak_memory_mb() -> float:
    try:
        rss = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        if sys.platform == "darwin":
            return round(rss / (1024.0 * 1024.0), 2)
        return round(rss / 1024.0, 2)
    except Exception:  # noqa: BLE001
        return 0.0


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        import math

        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    try:
        import numpy as np

        if isinstance(obj, np.floating):
            v = float(obj)
            return _clean(v)
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.ndarray):
            return [_clean(v) for v in obj.tolist()]
    except Exception:  # noqa: BLE001
        pass
    return obj


def implementation_fingerprint() -> str:
    try:
        from quantlab.agent.codefp import combined_implementation_fingerprint

        return combined_implementation_fingerprint()
    except Exception:  # noqa: BLE001
        return git_commit() or "unknown"


def step_cache_key(
    *,
    step_name: str,
    plan: dict[str, Any],
    data_version: str | None,
    inputs: dict[str, Any] | None = None,
    code_fingerprint: str | None = None,
) -> str:
    payload = {
        "step": step_name,
        "plan_hash": plan_hash(plan),
        "data_version": data_version or "",
        "code_fingerprint": code_fingerprint or implementation_fingerprint(),
        "inputs": _clean(inputs or {}),
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:20]


def _run_with_timeout(fn: Callable[[], Any], timeout: float | None) -> Any:
    if timeout is None:
        return fn()
    ex = cf.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn)
    try:
        return fut.result(timeout=timeout)
    except cf.TimeoutError as exc:
        fut.cancel()
        ex.shutdown(wait=False, cancel_futures=True)
        raise TimeoutError(f"step timed out after {timeout}s") from exc
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


def run_workflow(
    store: Any,
    *,
    research_id: str,
    version: int,
    plan: dict[str, Any],
    steps: list[Step],
    context: dict[str, Any] | None = None,
    run_id: str | None = None,
    dry_run: bool = False,
    resume: bool = True,
    force: bool = False,
    max_workers: int = 1,
    default_retries: int = 0,
    default_timeout: float | None = None,
) -> dict[str, Any]:
    """Execute a DAG of steps.  Returns a run summary dict."""
    names = [s.name for s in steps]
    if len(set(names)) != len(names):
        raise WorkflowError("duplicate step names")
    by_name = {s.name: s for s in steps}
    for s in steps:
        for d in s.deps:
            if d not in by_name:
                raise WorkflowError(f"step {s.name} depends on unknown step {d}")
    # cycle detection (Kahn)
    order: list[str] = []
    indeg = {n: 0 for n in names}
    for s in steps:
        indeg[s.name] = len(set(s.deps))
    children: dict[str, list[str]] = {n: [] for n in names}
    for s in steps:
        for d in set(s.deps):
            children[d].append(s.name)
    ready = sorted([n for n in names if indeg[n] == 0])
    while ready:
        n = ready.pop(0)
        order.append(n)
        for c in children[n]:
            indeg[c] -= 1
            if indeg[c] == 0:
                ready.append(c)
                ready.sort()
    if len(order) != len(names):
        raise WorkflowError("workflow dependency cycle detected")

    root = phase4_root(store)
    if run_id is None:
        import uuid

        run_id = f"run_{research_id}_v{version}_{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    run_dir = root / "runs" / run_id
    steps_dir = run_dir / "steps"
    steps_dir.mkdir(parents=True, exist_ok=True)
    ckpt_dir = root / "checkpoints" / research_id / f"v{version}"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    cancel_flag = run_dir / "CANCEL"
    dv = current_data_version(store)
    code_fp = implementation_fingerprint()
    git_sha = git_commit()
    t_start = time.time()
    ctx = dict(context or {})
    ctx.update({"store": store, "research_id": research_id, "version": version, "plan": plan, "run_id": run_id, "run_dir": str(run_dir), "force": bool(force)})

    conn = connect(store)
    try:
        now = now_utc()
        conn.execute(
            """INSERT OR REPLACE INTO runs
            (run_id, research_id, version, status, started_at, finished_at, elapsed_seconds, peak_memory_mb,
             data_version, plan_hash, config_hash, git_commit, n_experiments, summary_json, artifacts_dir, error)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, research_id, version, "DRY_RUN" if dry_run else "RUNNING", now, None, None, None,
             dv, plan_hash(plan), None, git_sha, 0, None, str(run_dir), None),
        )
        conn.commit()
    finally:
        conn.close()

    results: dict[str, StepResult] = {}
    statuses: dict[str, str] = {}
    durations: dict[str, float] = {}
    attempts_log: dict[str, int] = {}
    stopped = False
    stop_reason: str | None = None

    if dry_run:
        for n in order:
            s = by_name[n]
            statuses[n] = "planned"
            results[n] = StepResult(status="planned", summary=f"dry-run: {s.name}", outputs={"deps": list(s.deps)})
        elapsed = round(time.time() - t_start, 3)
        _finish_run(store, run_id, "DRY_RUN", elapsed, None, results, dv, error=None)
        return {
            "run_id": run_id, "status": "DRY_RUN", "order": order,
            "steps": {n: {"status": "planned", "deps": list(by_name[n].deps)} for n in order},
            "elapsed_seconds": elapsed, "run_dir": str(run_dir),
        }

    def deps_done(n: str) -> bool:
        return all(statuses.get(d) in ("completed", "skipped", "cached") for d in by_name[n].deps)

    def _execute_step(s: Step, n: str, step_ctx: dict[str, Any], n_retries: int, timeout: float | None) -> tuple[StepResult, float, int]:
        t0 = time.time()
        res: StepResult | None = None
        err_text: str | None = None
        attempts = 0
        for attempt in range(1, n_retries + 2):
            attempts = attempt
            if cancel_flag.exists():
                res = StepResult(status="cancelled", summary=f"cancelled before {n}", error="cancelled")
                break
            try:
                _fn_run = s.fn
                _ctx_run = step_ctx
                raw = _run_with_timeout(lambda _f=_fn_run, _c=_ctx_run: _f(_c), timeout)
                if isinstance(raw, StepResult):
                    res = raw
                elif isinstance(raw, dict):
                    res = StepResult(
                        status=str(raw.get("status", "completed")),
                        summary=str(raw.get("summary", "")),
                        metrics=raw.get("metrics") or {},
                        artifacts=raw.get("artifacts") or {},
                        outputs=raw.get("outputs") or {},
                        gate=raw.get("gate"),
                        blocking=bool(raw.get("blocking", False)),
                        error=raw.get("error"),
                    )
                else:
                    res = StepResult(summary=str(raw or ""))
                if res.status == "failed" and attempt <= n_retries:
                    raise RuntimeError(res.error or "step returned failed")
                break
            except TimeoutError as exc:
                err_text = str(exc)
                res = StepResult(status="timeout", summary=f"{n} timeout: {err_text}", error=err_text)
                if attempt <= n_retries:
                    continue
                break
            except Exception as exc:  # noqa: BLE001
                err_text = f"{type(exc).__name__}: {exc}"
                res = StepResult(status="failed", summary=f"{n} failed: {err_text}", error=err_text)
                if attempt <= n_retries:
                    time.sleep(min(0.2 * attempt, 1.0))
                    continue
                break
        dur = round(time.time() - t0, 3)
        assert res is not None
        if res.status == "failed":
            import traceback

            res.outputs.setdefault("traceback", traceback.format_exc(limit=5) if err_text else None)
        return res, dur, attempts

    pending = list(order)
    while pending and not stopped:
        if cancel_flag.exists():
            stopped = True
            stop_reason = "cancelled"
            break
        runnable = [n for n in pending if deps_done(n)]
        if not runnable:
            stopped = True
            stop_reason = "dependency_blocked"
            break
        batch = runnable[:max(1, max_workers)] if max_workers > 1 else runnable[:1]
        for n in batch:
            pending.remove(n)
        # prepare each step; cached/blocked handled now, executing steps may run in parallel
        to_run: list[tuple[str, Step, dict[str, Any], str, Path, str, int, float | None]] = []
        for n in batch:
            s = by_name[n]
            if any(statuses.get(d) not in ("completed", "skipped", "cached") for d in s.deps):
                results[n] = StepResult(status="blocked", summary=f"dependency failed for {n}", error="dependency_failed")
                statuses[n] = "blocked"
                _record_step(store, run_id, n, results[n], 0.0, dv, "", "", inputs=_clean({"deps": list(s.deps)}), status="blocked", attempts=0, started_at=now_utc(), recoverable=s.recoverable)
                if not s.recoverable:
                    stopped = True
                    stop_reason = f"step {n} blocked"
                continue
            step_inputs = ctx.get("step_inputs", {}).get(n) if isinstance(ctx.get("step_inputs"), dict) else None
            ck = step_cache_key(step_name=n, plan=plan, data_version=dv, inputs=step_inputs, code_fingerprint=code_fp)
            ckpt = ckpt_dir / f"{n}.json"
            if resume and not force and s.cacheable and ckpt.exists():
                try:
                    saved = json.loads(ckpt.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    saved = None
                if saved and saved.get("cache_key") == ck and saved.get("status") == "completed":
                    res = StepResult.from_dict(saved.get("result") or {})
                    results[n] = res
                    statuses[n] = "cached"
                    durations[n] = 0.0
                    _record_step(store, run_id, n, res, 0.0, dv, ck, str(ckpt), inputs=_clean({"deps": list(s.deps), **(step_inputs or {})}), status="cached", attempts=0, started_at=now_utc(), recoverable=s.recoverable)
                    continue
            step_ctx = dict(ctx)
            step_ctx["step_outputs"] = {k: v.outputs for k, v in results.items()}
            step_ctx["step_metrics"] = {k: v.metrics for k, v in results.items()}
            step_ctx["step_artifacts"] = {k: v.artifacts for k, v in results.items()}
            step_ctx["deps"] = {d: results[d] for d in s.deps if d in results}
            n_retries = max(s.retries, default_retries)
            timeout = s.timeout_seconds if s.timeout_seconds is not None else default_timeout
            to_run.append((n, s, step_ctx, ck, ckpt, str(ckpt), n_retries, timeout))
        executed: dict[str, tuple[StepResult, float, int]] = {}
        if len(to_run) > 1 and max_workers > 1:
            with cf.ThreadPoolExecutor(max_workers=min(max_workers, len(to_run))) as ex:
                futs = {
                    ex.submit(_execute_step, s, n, step_ctx, n_retries, timeout): n
                    for (n, s, step_ctx, ck, ckpt, ckpt_s, n_retries, timeout) in to_run
                }
                for fut, n in futs.items():
                    executed[n] = fut.result()
        else:
            for (n, s, step_ctx, _ck, _ckpt, _ckpt_s, n_retries, timeout) in to_run:
                executed[n] = _execute_step(s, n, step_ctx, n_retries, timeout)
        for item in to_run:
            n, s, ck, ckpt, ckpt_s = item[0], item[1], item[3], item[4], item[5]
            res, dur, attempts = executed[n]
            durations[n] = dur
            attempts_log[n] = attempts
            results[n] = res
            statuses[n] = res.status
            ckpt.write_text(
                json.dumps(_clean({"cache_key": ck, "step": n, "status": res.status, "result": res.to_dict(), "completed_at": now_utc()}), ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            _record_step(store, run_id, n, res, dur, dv, ck, ckpt_s, inputs=_clean({"deps": list(s.deps)}), status=res.status, attempts=attempts, started_at=None, recoverable=s.recoverable)
            if res.status != "completed" and ((not s.recoverable) or res.blocking or res.status in ("failed", "timeout")):
                stopped = True
                stop_reason = f"step {n} {res.status}"
                break
            if res.blocking and res.gate == "FAIL":
                stopped = True
                stop_reason = f"gate FAIL at {n}"
                break

    # mark blocked remaining
    for n in pending:
        if n not in statuses:
            statuses[n] = "blocked" if stopped else "pending"
            results[n] = StepResult(status=statuses[n], summary=f"not executed ({stop_reason or 'stopped'})", error=stop_reason)
    peak_mb = _peak_memory_mb()
    elapsed = round(time.time() - t_start, 3)
    failed = [n for n in order if statuses.get(n) in ("failed", "timeout", "blocked", "cancelled")]
    if stop_reason == "cancelled":
        final_status = "CANCELLED"
    elif failed:
        final_status = "FAILED" if any(statuses.get(n) in ("failed", "timeout") for n in order) else "BLOCKED"
    elif stopped and stop_reason:
        final_status = "BLOCKED"
    else:
        final_status = "COMPLETED"
    # experiment counts across steps double-count cached/aggregated metrics; use max per-step
    # count (steps report total attempts/experiments for their stage).
    n_exp = 0
    for r in results.values():
        if isinstance(r.metrics, dict):
            n_exp = max(n_exp, int(r.metrics.get("n_experiments", 0) or 0))
    _finish_run(store, run_id, final_status, elapsed, peak_mb, results, dv, error=stop_reason if failed else None, n_experiments=n_exp)
    return {
        "run_id": run_id,
        "status": final_status,
        "order": order,
        "steps": {
            n: {
                "status": statuses.get(n),
                "duration_seconds": durations.get(n, 0.0),
                "attempts": attempts_log.get(n, 0),
                "summary": results[n].summary,
                "metrics": results[n].metrics,
                "artifacts": results[n].artifacts,
                "gate": results[n].gate,
                "error": results[n].error,
            }
            for n in order
            if n in results
        },
        "elapsed_seconds": elapsed,
        "peak_memory_mb": peak_mb,
        "n_experiments": n_exp,
        "run_dir": str(run_dir),
        "error": stop_reason,
    }


def _record_step(
    store: Any, run_id: str, name: str, res: StepResult, dur: float, dv: str | None,
    ck: str, ckpt: str, *, inputs: Any, status: str, attempts: int,
    started_at: str | None = None, recoverable: bool = True,
) -> None:
    conn = connect(store)
    try:
        conn.execute(
            """INSERT OR REPLACE INTO workflow_steps
            (run_id, step_name, status, started_at, finished_at, duration_seconds, attempts, error,
             inputs_json, outputs_json, artifacts_json, recoverable, gate, data_version, cache_key, checkpoint_path)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                run_id, name, status, started_at or now_utc(), now_utc(), dur, attempts, res.error,
                json.dumps(_clean(inputs), ensure_ascii=False, default=str) if inputs is not None else None,
                json.dumps(_clean(res.outputs), ensure_ascii=False, default=str),
                json.dumps(_clean(res.artifacts), ensure_ascii=False, default=str),
                1 if recoverable else 0, res.gate, dv, ck, ckpt,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _finish_run(
    store: Any, run_id: str, status: str, elapsed: float, peak_mb: float | None,
    results: dict[str, StepResult], dv: str | None, *, error: str | None,
    n_experiments: int = 0,
) -> None:
    conn = connect(store)
    try:
        summary = {n: {"status": r.status, "summary": r.summary, "gate": r.gate} for n, r in results.items()}
        conn.execute(
            """UPDATE runs SET status=?, finished_at=?, elapsed_seconds=?, peak_memory_mb=?,
               n_experiments=?, summary_json=?, error=? WHERE run_id=?""",
            (
                status, now_utc(), elapsed, peak_mb, n_experiments,
                json.dumps(_clean(summary), ensure_ascii=False), error, run_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def load_run(store: Any, run_id: str | None = None, research_id: str | None = None) -> dict[str, Any] | None:
    conn = connect(store)
    try:
        if run_id:
            row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        elif research_id:
            row = conn.execute(
                "SELECT * FROM runs WHERE research_id=? ORDER BY started_at DESC LIMIT 1", (research_id,)
            ).fetchone()
        else:
            row = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()
        if row is None:
            return None
        d = dict(row)
        d["summary"] = json.loads(d["summary_json"]) if d.get("summary_json") else None
        steps = conn.execute(
            "SELECT * FROM workflow_steps WHERE run_id=? ORDER BY rowid", (d["run_id"],)
        ).fetchall()
        d["steps"] = []
        for s in steps:
            sd = dict(s)
            for k in ("inputs_json", "outputs_json", "artifacts_json"):
                if sd.get(k):
                    with contextlib.suppress(Exception):
                        sd[k.replace("_json", "")] = json.loads(sd[k])
            d["steps"].append(sd)
        return d
    finally:
        conn.close()


def list_runs(store: Any, research_id: str | None = None) -> list[dict[str, Any]]:
    conn = connect(store)
    try:
        if research_id:
            rows = conn.execute(
                "SELECT * FROM runs WHERE research_id=? ORDER BY started_at DESC", (research_id,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def cancel_run(store: Any, run_id: str) -> bool:
    p = phase4_root(store) / "runs" / run_id / "CANCEL"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("cancel requested\n", encoding="utf-8")
    return True
