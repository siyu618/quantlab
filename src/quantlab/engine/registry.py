"""Research Spec V2 registry, run records and reproduction classification.

Registry: immutable versioned specs in SQLite under
``artifacts/research/phase4_1/engine.sqlite`` (statuses DRAFT / REGISTERED /
RUNNING / BLOCKED / COMPLETED / REVIEWED / INCONCLUSIVE / REJECTED /
ARCHIVED).  Registered content is immutable; a change requires
``parent_version`` + ``change_reason`` and creates ``parent_version + 1``.

Reproduction classes (Phase 4.1 P1 fix): IDENTICAL, NUMERICALLY_EQUIVALENT,
DIFFERENT, MISSING_ARTIFACT, INVALID, FAILED.  Modes are separated:
``cache_verification`` (read cache, never recompute expected), ``report``
(regenerate report from stored payload without backtests) and ``full``
(uncached recompute into an isolated output directory, never overwriting the
baseline).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
import platform
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

from quantlab.engine import external_factors as extf
from quantlab.engine import spec_v2 as sv2
from quantlab.engine.compiler import compile_spec_v2
from quantlab.engine.executor import execute_plan
from quantlab.engine.lineage import LineageStore
from quantlab.engine.report import write_v2_report
from quantlab.errors import QuantlabError

STATUSES = ("DRAFT", "REGISTERED", "RUNNING", "BLOCKED", "COMPLETED", "REVIEWED", "INCONCLUSIVE", "REJECTED", "ARCHIVED")
REPRO_CLASSES = ("IDENTICAL", "NUMERICALLY_EQUIVALENT", "DIFFERENT", "MISSING_ARTIFACT", "INVALID", "FAILED")


class RegistryError(QuantlabError):
    def __init__(self, message: str, *, code: str = "E_INVALID_SPEC"):
        super().__init__(message)
        self.code = code


def _root(store: Any) -> Path:
    p = Path(store.settings.artifacts_dir) / "research" / "phase4_1"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _db(store: Any) -> sqlite3.Connection:
    con = sqlite3.connect(str(_root(store) / "engine.sqlite"), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS research_versions (
          research_id TEXT NOT NULL,
          version INTEGER NOT NULL,
          status TEXT NOT NULL,
          name TEXT,
          research_stage TEXT,
          spec_json TEXT NOT NULL,
          spec_hash TEXT NOT NULL,
          plan_hash TEXT NOT NULL,
          data_version TEXT,
          parent_version INTEGER,
          change_reason TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          registered_at TEXT,
          git_commit TEXT,
          runtime_env_json TEXT,
          PRIMARY KEY (research_id, version)
        );
        CREATE TABLE IF NOT EXISTS runs (
          run_id TEXT PRIMARY KEY,
          research_id TEXT NOT NULL,
          version INTEGER NOT NULL,
          plan_hash TEXT NOT NULL,
          spec_hash TEXT NOT NULL,
          status TEXT NOT NULL,
          started_at TEXT,
          finished_at TEXT,
          elapsed_seconds REAL,
          peak_memory_mb REAL,
          summary_json TEXT,
          error TEXT
        );
        """
    )
    return con


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git_commit() -> str | None:
    try:
        from quantlab.agent.spec import git_commit

        return git_commit()
    except Exception:  # noqa: BLE001
        return None


def _runtime_env() -> dict[str, str]:
    out = {"python": sys.version.split()[0], "platform": platform.platform()}
    for mod in ("numpy", "polars", "pandas", "duckdb", "scipy", "yaml"):
        try:
            m = __import__(mod)
            out[mod] = str(getattr(m, "__version__", "unknown"))
        except Exception:  # noqa: BLE001
            out[mod] = "unavailable"
    try:
        import importlib.metadata as md

        out["quantlab"] = md.version("quantlab")
    except Exception:  # noqa: BLE001
        out["quantlab"] = "editable"
    return out


def _row_to_spec(row: sqlite3.Row) -> dict[str, Any]:
    spec = json.loads(row["spec_json"])
    spec["metadata"]["version"] = int(row["version"])
    return spec


def _preflight_register(
    store: Any,
    spec: dict[str, Any],
    *,
    parent_version: int | None = None,
    change_reason: str | None = None,
) -> dict[str, Any]:
    """Validate/compile a spec and determine the registration action WITHOUT writes."""
    norm = sv2.validate_spec_v2(spec)
    research_id = norm["metadata"]["id"]
    spec_hash = sv2.spec_hash(norm)
    plan = compile_spec_v2(norm)
    plan_hash = plan["plan_hash"]
    con = _db(store)
    try:
        existing = [dict(r) for r in con.execute("SELECT * FROM research_versions WHERE research_id = ? ORDER BY version", (research_id,)).fetchall()]
    finally:
        con.close()
    if not existing:
        version = int(norm["metadata"]["version"])
        if version != 1:
            raise RegistryError("new research must start at metadata.version=1", code="E_INVALID_SPEC")
        return {"action": "create", "norm": norm, "research_id": research_id, "version": version, "spec_hash": spec_hash, "plan_hash": plan_hash, "latest": None}
    latest = existing[-1]
    if latest["spec_hash"] == spec_hash:
        action = "update_plan" if latest["plan_hash"] != plan_hash else "idempotent"
        return {"action": action, "norm": norm, "research_id": research_id, "version": int(latest["version"]), "spec_hash": spec_hash, "plan_hash": plan_hash, "latest": latest}
    if parent_version is None or not change_reason:
        raise RegistryError(
            f"research {research_id!r} already registered with different content (v{latest['version']}); provide --parent-version and --reason to create a new immutable version",
            code="E_SPEC_IMMUTABLE",
        )
    if int(parent_version) != int(latest["version"]):
        raise RegistryError(f"parent_version must equal latest version {latest['version']}", code="E_SPEC_VERSION_CONFLICT")
    new_version = int(latest["version"]) + 1
    if int(norm["metadata"]["version"]) != new_version:
        norm["metadata"]["version"] = new_version
        plan = compile_spec_v2(norm)
        plan_hash = plan["plan_hash"]
        spec_hash = sv2.spec_hash(norm)
    return {"action": "new_version", "norm": norm, "research_id": research_id, "version": new_version, "spec_hash": spec_hash, "plan_hash": plan_hash, "latest": latest}


def preflight_register_spec(
    store: Any,
    spec: dict[str, Any],
    *,
    parent_version: int | None = None,
    change_reason: str | None = None,
) -> dict[str, Any]:
    """Read-only registration preflight.

    Validates/compiles the spec and raises ``E_SPEC_IMMUTABLE`` (or related
    errors) BEFORE any registry row or working config file is written.  Returns
    a side-effect-free summary of the action registration would take.
    """
    pre = _preflight_register(store, spec, parent_version=parent_version, change_reason=change_reason)
    return {
        "research_id": pre["research_id"],
        "action": pre["action"],
        "would_create": pre["action"] in ("create", "new_version"),
        "idempotent": pre["action"] in ("idempotent", "update_plan"),
        "version": pre["version"],
        "spec_hash": pre["spec_hash"],
        "plan_hash": pre["plan_hash"],
        "immutable_conflict": False,
    }


def register_spec(
    store: Any,
    spec: dict[str, Any],
    *,
    status: str = "REGISTERED",
    parent_version: int | None = None,
    change_reason: str | None = None,
    spec_path: str | None = None,
) -> dict[str, Any]:
    if status not in ("DRAFT", "REGISTERED"):
        raise RegistryError(f"register status must be DRAFT or REGISTERED (got {status!r})", code="E_INVALID_SPEC")
    pre = _preflight_register(store, spec, parent_version=parent_version, change_reason=change_reason)
    action = pre["action"]
    research_id = pre["research_id"]
    norm = pre["norm"]
    version = pre["version"]
    spec_hash = pre["spec_hash"]
    plan_hash = pre["plan_hash"]
    latest = pre["latest"]
    now = _now()
    con = _db(store)
    try:
        if action == "create":
            con.execute(
                """INSERT INTO research_versions (research_id, version, status, name, research_stage, spec_json,
                   spec_hash, plan_hash, data_version, parent_version, change_reason, created_at, updated_at,
                   registered_at, git_commit, runtime_env_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    research_id, version, status, norm["metadata"]["name"], norm["spec"]["research_stage"],
                    json.dumps(norm, ensure_ascii=False, sort_keys=True, default=str), spec_hash, plan_hash,
                    norm["spec"]["data"]["version"], None, change_reason, now, now,
                    now if status == "REGISTERED" else None, _git_commit(),
                    json.dumps(_runtime_env(), sort_keys=True),
                ),
            )
            con.commit()
            return {"research_id": research_id, "version": version, "status": status, "plan_hash": plan_hash, "spec_hash": spec_hash, "created": True, "immutable": status == "REGISTERED", "config_path": spec_path}
        if action == "update_plan":
            con.execute("UPDATE research_versions SET plan_hash=?, updated_at=? WHERE research_id=? AND version=?", (plan_hash, now, research_id, int(latest["version"])))
            con.commit()
            return {"research_id": research_id, "version": int(latest["version"]), "status": latest["status"], "plan_hash": plan_hash, "spec_hash": spec_hash, "created": False, "immutable": latest["status"] == "REGISTERED", "config_path": spec_path}
        if action == "idempotent":
            return {"research_id": research_id, "version": int(latest["version"]), "status": latest["status"], "plan_hash": plan_hash, "spec_hash": spec_hash, "created": False, "immutable": latest["status"] == "REGISTERED", "config_path": spec_path}
        # action == "new_version"
        con.execute(
            """INSERT INTO research_versions (research_id, version, status, name, research_stage, spec_json,
               spec_hash, plan_hash, data_version, parent_version, change_reason, created_at, updated_at,
               registered_at, git_commit, runtime_env_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                research_id, version, status, norm["metadata"]["name"], norm["spec"]["research_stage"],
                json.dumps(norm, ensure_ascii=False, sort_keys=True, default=str), spec_hash, plan_hash,
                norm["spec"]["data"]["version"], int(parent_version), change_reason, now, now,
                now if status == "REGISTERED" else None, _git_commit(),
                json.dumps(_runtime_env(), sort_keys=True),
            ),
        )
        con.commit()
        return {"research_id": research_id, "version": version, "status": status, "plan_hash": plan_hash, "spec_hash": spec_hash, "created": True, "immutable": status == "REGISTERED", "parent_version": int(parent_version), "change_reason": change_reason}
    finally:
        con.close()


def get_spec_record(store: Any, research_id: str, version: int | None = None) -> dict[str, Any] | None:
    con = _db(store)
    if version is None:
        row = con.execute("SELECT * FROM research_versions WHERE research_id = ? ORDER BY version DESC LIMIT 1", (research_id,)).fetchone()
    else:
        row = con.execute("SELECT * FROM research_versions WHERE research_id = ? AND version = ?", (research_id, int(version))).fetchone()
    con.close()
    if row is None:
        return None
    rec = dict(row)
    rec["spec"] = _row_to_spec(row)
    rec["spec_hash_stored"] = rec.pop("spec_hash")
    rec["runtime_env"] = json.loads(rec.pop("runtime_env_json") or "{}")
    rec["spec_json"] = json.loads(rec["spec_json"])
    return rec


def set_status(store: Any, research_id: str, version: int, status: str) -> None:
    if status not in STATUSES:
        raise RegistryError(f"unknown status {status!r}")
    con = _db(store)
    con.execute("UPDATE research_versions SET status=?, updated_at=? WHERE research_id=? AND version=?", (status, _now(), research_id, int(version)))
    con.commit()
    con.close()


def list_research(store: Any) -> list[dict[str, Any]]:
    con = _db(store)
    rows = con.execute("SELECT research_id, version, status, name, research_stage, spec_hash, plan_hash, data_version, created_at, registered_at FROM research_versions ORDER BY research_id, version").fetchall()
    con.close()
    out = []
    for r in rows:
        d = dict(r)
        d["spec_hash"] = d.pop("spec_hash")
        out.append(d)
    return out


def record_run(store: Any, summary: dict[str, Any]) -> str:
    run_id = str(summary.get("run_id") or f"run_{summary['research_id']}_{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%SZ')}_{hashlib.sha256(json.dumps(summary, sort_keys=True, default=str).encode()).hexdigest()[:6]}")
    con = _db(store)
    con.execute(
        """INSERT OR REPLACE INTO runs (run_id, research_id, version, plan_hash, spec_hash, status, started_at,
           finished_at, elapsed_seconds, peak_memory_mb, summary_json, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            run_id, summary["research_id"], int(summary.get("version", 1)), summary.get("plan_hash", ""),
            summary.get("spec_hash", ""), summary.get("status", "UNKNOWN"), summary.get("started_at"),
            summary.get("finished_at"), summary.get("elapsed_seconds"), summary.get("peak_memory_mb"),
            json.dumps(summary, ensure_ascii=False, sort_keys=True, default=str), summary.get("error"),
        ),
    )
    con.commit()
    con.close()
    return run_id


def latest_run(store: Any, research_id: str) -> dict[str, Any] | None:
    con = _db(store)
    row = con.execute("SELECT * FROM runs WHERE research_id = ? ORDER BY COALESCE(finished_at, started_at) DESC LIMIT 1", (research_id,)).fetchone()
    con.close()
    if row is None:
        return None
    d = dict(row)
    d["summary"] = json.loads(d.pop("summary_json") or "{}")
    return d


def list_runs(store: Any, research_id: str) -> list[dict[str, Any]]:
    con = _db(store)
    rows = con.execute("SELECT * FROM runs WHERE research_id = ? ORDER BY COALESCE(finished_at, started_at) DESC", (research_id,)).fetchall()
    con.close()
    out = []
    for r in rows:
        d = dict(r)
        d["summary"] = json.loads(d.pop("summary_json") or "{}")
        out.append(d)
    return out


def compile_registered(store: Any, research_id: str, version: int | None = None, *, lineage: LineageStore | None = None) -> dict[str, Any]:
    rec = get_spec_record(store, research_id, version)
    if rec is None:
        raise RegistryError(f"research {research_id!r} is not registered (run research register --config ...)", code="E_SPEC_NOT_FOUND")
    lin = lineage or LineageStore(store)
    plan = compile_spec_v2(rec["spec"], store=store, lineage=lin)
    plan["registered_version"] = rec["version"]
    plan["registered_status"] = rec["status"]
    return plan


def run_registered(store: Any, research_id: str, version: int | None = None, *, force: bool = False, dry_run: bool = False) -> dict[str, Any]:
    rec = get_spec_record(store, research_id, version)
    if rec is None:
        raise RegistryError(f"research {research_id!r} is not registered", code="E_SPEC_NOT_FOUND")
    if rec["status"] == "DRAFT":
        raise RegistryError(f"research {research_id} v{rec['version']} is DRAFT; register it before running", code="E_INVALID_SPEC")
    lin = LineageStore(store)
    plan = compile_spec_v2(rec["spec"], store=store, lineage=lin)
    plan["registered_version"] = rec["version"]
    if dry_run:
        return {"research_id": research_id, "version": rec["version"], "status": "DRY_RUN", "plan": plan, "plan_hash": plan["plan_hash"]}
    set_status(store, research_id, int(rec["version"]), "RUNNING")
    summary = execute_plan(store, plan, force=force, lineage=lin)
    summary["version"] = int(rec["version"])
    run_id = record_run(store, summary)
    summary["run_id"] = run_id
    if summary.get("status") == "COMPLETED":
        set_status(store, research_id, int(rec["version"]), "COMPLETED")
    elif summary.get("status") == "FAILED":
        set_status(store, research_id, int(rec["version"]), "BLOCKED")
    return summary


def research_status(store: Any, research_id: str, version: int | None = None) -> dict[str, Any]:
    rec = get_spec_record(store, research_id, version)
    if rec is None:
        raise RegistryError(f"research {research_id!r} is not registered", code="E_SPEC_NOT_FOUND")
    run = latest_run(store, research_id)
    out_dir = _root(store) / research_id
    return {
        "research_id": research_id,
        "version": rec["version"],
        "status": rec["status"],
        "name": rec["name"],
        "research_stage": rec["research_stage"],
        "spec_hash": rec["spec_hash_stored"],
        "plan_hash": rec["plan_hash"],
        "data_version": rec["data_version"],
        "parent_version": rec["parent_version"],
        "change_reason": rec["change_reason"],
        "registered_at": rec["registered_at"],
        "latest_run": {
            "run_id": run["run_id"], "status": run["status"], "started_at": run["started_at"],
            "finished_at": run["finished_at"], "elapsed_seconds": run["elapsed_seconds"],
            "peak_memory_mb": run["peak_memory_mb"], "error": run["error"],
            "n_experiments": run["summary"].get("n_experiments"),
            "nodes_cached": run["summary"].get("nodes_cached"),
            "nodes_computed": run["summary"].get("nodes_computed"),
            "acceptance_status": (run["summary"].get("acceptance") or {}).get("status"),
            "quality_gate": run["summary"].get("quality_gate_summary"),
        } if run else None,
        "report": {
            "html": str(out_dir / "report" / "report.html") if (out_dir / "report" / "report.html").exists() else None,
            "markdown": str(out_dir / "report" / "report.md") if (out_dir / "report" / "report.md").exists() else None,
            "json": str(out_dir / "report" / "report.json") if (out_dir / "report" / "report.json").exists() else None,
        },
        "artifacts_dir": str(out_dir),
    }


# --------------------------------------------------------------- reproduction
def _artifact_content(store: Any, research_id: str, node_id: str, lineage: LineageStore | None = None) -> Any:
    out_dir = _root(store) / research_id
    rs_p = out_dir / "run_summary.json"
    if not rs_p.exists():
        return None
    rs = json.loads(rs_p.read_text(encoding="utf-8"))
    aid = (rs.get("artifact_ids") or {}).get(node_id)
    if not aid:
        return None
    lin = lineage or LineageStore(store)
    return lin.get_content(aid)


def verify_baseline(store: Any, research_id: str, version: int | None = None) -> dict[str, Any]:
    """Verify required baseline artifacts exist, are valid and complete."""
    rec = get_spec_record(store, research_id, version)
    if rec is None:
        return {"ok": False, "classification": "INVALID", "reason": f"research {research_id!r} is not registered"}
    out_dir = _root(store) / research_id
    rs_p = out_dir / "run_summary.json"
    plan_p = out_dir / "plan.json"
    missing: list[str] = []
    invalid: list[str] = []
    if not rs_p.exists():
        missing.append(str(rs_p))
    if not plan_p.exists():
        missing.append(str(plan_p))
    if missing:
        return {"ok": False, "classification": "MISSING_ARTIFACT", "missing": missing, "reason": "run_summary.json or plan.json missing"}
    rs = json.loads(rs_p.read_text(encoding="utf-8"))
    plan = json.loads(plan_p.read_text(encoding="utf-8"))
    if rs.get("status") != "COMPLETED":
        return {"ok": False, "classification": "FAILED", "reason": f"baseline run status={rs.get('status')} error={rs.get('error')}", "missing": []}
    if rs.get("plan_hash") != plan.get("plan_hash") or rs.get("spec_hash") != sv2.spec_hash(rec["spec"]):
        return {"ok": False, "classification": "INVALID", "reason": "plan/spec hash mismatch between run_summary, plan and registered spec", "missing": []}
    # report artifacts
    formats = rec["spec"]["spec"]["reporting"]["formats"]
    fm = {"html": "report.html", "markdown": "report.md", "json": "report.json"}
    for f in formats:
        p = out_dir / "report" / fm[f]
        if not p.exists() or p.stat().st_size == 0:
            missing.append(str(p))
    # lineage artifacts for all nodes
    lin = LineageStore(store)
    artifact_ids = rs.get("artifact_ids") or {}
    for node in plan["nodes"]:
        nid = node["node_id"]
        if nid not in artifact_ids:
            missing.append(f"artifact:{nid}")
            continue
        v = lin.verify_artifact(artifact_ids[nid])
        if not v["ok"]:
            if v["status"] == "MISSING":
                missing.append(f"artifact:{nid}:{artifact_ids[nid]}")
            else:
                invalid.append(f"artifact:{nid}:{v['status']}:{v.get('reason')}")
    # experiment artifacts ok
    exp_records = {}
    for exp in plan["experiment_plan"]["experiments"]:
        nid = f"experiment.{exp['experiment_id']}"
        aid = artifact_ids.get(nid)
        if aid is None:
            missing.append(f"experiment:{exp['experiment_id']}")
            continue
        try:
            c = lin.get_content(aid)
            exp_records[exp["experiment_id"]] = c
            if c.get("status") != "ok":
                invalid.append(f"experiment {exp['experiment_id']} status={c.get('status')} error={c.get('error')}")
        except Exception as exc:  # noqa: BLE001
            invalid.append(f"experiment {exp['experiment_id']} unreadable: {exc}")
    if missing:
        return {"ok": False, "classification": "MISSING_ARTIFACT", "missing": missing, "invalid": invalid, "reason": f"{len(missing)} required artifact(s) missing"}
    if invalid:
        return {"ok": False, "classification": "INVALID", "missing": [], "invalid": invalid, "reason": "; ".join(invalid[:5])}
    return {"ok": True, "classification": None, "missing": [], "invalid": [], "run_summary": rs, "plan": plan, "experiment_records": exp_records, "out_dir": str(out_dir)}


def _num_compare(a: Any, b: Any, *, abs_tol: float, rel_tol: float) -> tuple[bool, bool, float | None]:
    """Return (exact_equal, within_tolerance, abs_diff)."""
    if a == b:
        return True, True, 0.0
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return False, a == b, None
    if not (math.isfinite(fa) and math.isfinite(fb)):
        return False, fa == fb or (math.isnan(fa) and math.isnan(fb)), None
    d = abs(fa - fb)
    tol = abs_tol + rel_tol * max(abs(fa), abs(fb))
    return False, d <= tol, d


def _compare_records(base: dict[str, Any], repro: dict[str, Any], *, abs_tol: float = 1e-9, rel_tol: float = 1e-7) -> dict[str, Any]:
    exact = True
    within = True
    diffs: list[str] = []
    numeric: list[dict[str, Any]] = []
    additive: list[dict[str, Any]] = []
    for eid, brec in base.items():
        rrec = repro.get(eid)
        if rrec is None:
            return {"exact": False, "within": False, "diffs": [f"missing reproduced experiment {eid}"], "numeric_diffs": [], "additive_fields": []}
        if rrec.get("status") != brec.get("status"):
            exact = within = False
            diffs.append(f"{eid}: status {brec.get('status')} != {rrec.get('status')}")
            continue
        bm = brec.get("metrics") or {}
        rm = rrec.get("metrics") or {}
        for k in sorted(set(bm) | set(rm)):
            if k not in bm and k in rm:
                # additive schema evolution: newer code records an extra metric absent from baseline.
                exact = False
                additive.append({"path": f"{eid}.metrics.{k}", "reproduced": rm.get(k), "note": "new metric field absent in baseline (additive)"})
                continue
            if k in bm and k not in rm:
                exact = within = False
                diffs.append(f"{eid}.metrics.{k}: baseline has {bm.get(k)!r} but reproduced is missing")
                continue
            eq, ok, d = _num_compare(bm.get(k), rm.get(k), abs_tol=abs_tol, rel_tol=rel_tol)
            if not eq:
                exact = False
                if not ok:
                    within = False
                    diffs.append(f"{eid}.metrics.{k}: {bm.get(k)} != {rm.get(k)}")
                else:
                    numeric.append({"path": f"{eid}.metrics.{k}", "baseline": bm.get(k), "reproduced": rm.get(k), "abs_diff": d})
        for field in ("nav_values", "nav_dates", "config_hash", "yearly_returns", "active_plus", "avg_cash_weight"):
            a, b = brec.get(field), rrec.get(field)
            if field in ("nav_dates", "config_hash"):
                if a != b:
                    exact = False
                    if field == "config_hash":
                        within = False
                        diffs.append(f"{eid}.{field}: {a} != {b}")
                    else:
                        numeric.append({"path": f"{eid}.{field}", "note": "date list differs"})
                continue
            if isinstance(a, list) and isinstance(b, list):
                if a == b:
                    continue
                exact = False
                if len(a) != len(b):
                    within = False
                    diffs.append(f"{eid}.{field}: length {len(a)} != {len(b)}")
                    continue
                max_d = 0.0
                ok_all = True
                for x, y in zip(a, b, strict=False):
                    eq, ok, d = _num_compare(x, y, abs_tol=abs_tol, rel_tol=rel_tol)
                    if not eq:
                        ok_all = ok_all and ok
                        if d is not None:
                            max_d = max(max_d, d)
                if not ok_all:
                    within = False
                    diffs.append(f"{eid}.{field}: values differ beyond tolerance (max abs diff {max_d})")
                else:
                    numeric.append({"path": f"{eid}.{field}", "max_abs_diff": max_d})
            else:
                eq, ok, d = _num_compare(a, b, abs_tol=abs_tol, rel_tol=rel_tol)
                if not eq:
                    exact = False
                    if not ok:
                        within = False
                        diffs.append(f"{eid}.{field}: {a} != {b}")
                    else:
                        numeric.append({"path": f"{eid}.{field}", "abs_diff": d})
    return {"exact": exact, "within": within, "diffs": diffs, "numeric_diffs": numeric, "additive_fields": additive}


def _record_reproduction_evidence(store: Any, research_id: str, result: dict[str, Any]) -> None:
    """Persist a machine-readable reproduction record under the existing reproductions dir."""
    if not isinstance(result, dict) or not result.get("classification"):
        return
    root = _root(store) / "reproductions" / research_id
    root.mkdir(parents=True, exist_ok=True)
    mode = str(result.get("mode") or "unknown")
    safe = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in mode)[:60]
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    payload = {
        "schema": "quantlab.reproduction_record.v1",
        "research_id": research_id,
        "source": "engine_registry",
        "study_linked": True,
        "provenance": {
            "generator": "quantlab.engine.registry.reproduce_research",
            "engine_verified": True,
            "study_linked": True,
        },
        "mode": result.get("mode"),
        "classification": result.get("classification"),
        "identical": bool(result.get("identical")),
        "recorded_at": _now(),
        "result": result,
    }
    path = root / f"reproduce_{safe}_{stamp}.json"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def reproduce_research(store: Any, research_id: str, version: int | None = None, *, mode: str = "cache_verification") -> dict[str, Any]:
    res = _reproduce_research_impl(store, research_id, version, mode=mode)
    with contextlib.suppress(Exception):
        _record_reproduction_evidence(store, research_id, res)
    return res


def _reproduce_research_impl(store: Any, research_id: str, version: int | None = None, *, mode: str = "cache_verification") -> dict[str, Any]:
    if mode not in ("cache_verification", "report", "full"):
        raise RegistryError(f"unknown reproduce mode {mode!r}; allowed cache_verification|report|full")
    base = verify_baseline(store, research_id, version)
    if not base["ok"]:
        return {
            "research_id": research_id, "mode": mode, "classification": base["classification"],
            "identical": False, "missing_artifacts": base.get("missing", []), "invalid": base.get("invalid", []),
            "reason": base.get("reason"), "diffs": [], "numeric_diffs": [],
        }
    rec = get_spec_record(store, research_id, version)
    assert rec is not None
    out_dir = Path(base["out_dir"])
    baseline_report = (out_dir / "report" / "report.json").read_bytes() if (out_dir / "report" / "report.json").exists() else None
    if mode == "report":
        # regenerate report files from stored payload into separate directory (never overwrite baseline)
        repro_dir = _root(store) / "reproductions" / research_id / "report"
        payload_p = out_dir / "report" / "report.json"
        if not payload_p.exists():
            return {"research_id": research_id, "mode": mode, "classification": "MISSING_ARTIFACT", "identical": False, "missing_artifacts": [str(payload_p)], "diffs": [], "numeric_diffs": []}
        payload = json.loads(payload_p.read_text(encoding="utf-8"))
        formats = rec["spec"]["spec"]["reporting"]["formats"]
        res = write_v2_report(payload, repro_dir, formats=formats)
        repro_report_path = Path(res["artifacts"]["json"]) if "json" in res["artifacts"] else None
        repro_bytes = repro_report_path.read_bytes() if repro_report_path and repro_report_path.exists() else None
        if baseline_report is not None and repro_bytes is not None:
            if baseline_report == repro_bytes:
                cls = "IDENTICAL"
            else:
                try:
                    same_payload = json.loads(baseline_report) == json.loads(repro_bytes)
                except Exception:  # noqa: BLE001
                    same_payload = False
                cls = "IDENTICAL" if same_payload else "DIFFERENT"
        else:
            cls = "IDENTICAL" if baseline_report is None and repro_bytes is None else "DIFFERENT"
        return {
            "research_id": research_id, "mode": "report_regeneration", "classification": cls, "identical": cls == "IDENTICAL",
            "reproduced_dir": str(repro_dir), "report_files": res.get("artifacts"), "diffs": [] if cls == "IDENTICAL" else ["report payload differs"], "numeric_diffs": [],
        }
    if mode == "cache_verification":
        lin = LineageStore(store)
        repro_out = _root(store) / "reproductions" / research_id / "cache"
        try:
            plan = compile_spec_v2(rec["spec"], store=store, lineage=lin)
            plan["registered_version"] = rec["version"]
            if repro_out.exists():
                shutil.rmtree(repro_out)
            run = execute_plan(store, plan, force=False, lineage=lin, out_dir=repro_out)
        except Exception as exc:  # noqa: BLE001
            # Provenance/compile failures (e.g. deleted/corrupted frozen external factor
            # values) return a structured classification instead of an uncaught error.
            err = f"{type(exc).__name__}: {exc}"
            code = getattr(exc, "code", None)
            msg = str(exc).lower()
            has_ext = extf.has_external_factors(rec["spec"])
            if code == "E_ARTIFACT_MISSING" or "missing" in msg or "not found" in msg:
                cls = "MISSING_ARTIFACT"
            elif has_ext and any(
                tok in msg
                for tok in ("sha256 mismatch", "modified", "does not match", "tampered", "mismatch")
            ):
                cls = "DIFFERENT"
            else:
                cls = "FAILED"
            ext_err = {"classification": cls, "error": err, "error_code": code} if has_ext else None
            return {
                "research_id": research_id, "mode": "cache_verification",
                "classification": cls, "identical": False,
                "reason": err, "error_code": code,
                "diffs": [err], "numeric_diffs": [],
                **({
                    "external_factor_reproduction": ext_err,
                    "external_factor_note": (
                        "cache_verification re-verifies frozen factor value hashes/data_version/lineage and engine caches; "
                        "use --mode full to recompute approved factor code"
                    ),
                    "external_factor_recomputation": False,
                } if has_ext else {}),
            }
        repro_records = {}
        for exp in plan["experiment_plan"]["experiments"]:
            aid = (run.get("artifact_ids") or {}).get(f"experiment.{exp['experiment_id']}")
            if aid:
                repro_records[exp["experiment_id"]] = lin.get_content(aid)
        cmp = _compare_records(base["experiment_records"], repro_records)
        repro_report_p = repro_out / "report" / "report.json"
        new_report = repro_report_p.read_bytes() if repro_report_p.exists() else None
        if run.get("status") != "COMPLETED":
            cls = "FAILED"
        elif not cmp["within"]:
            cls = "DIFFERENT"
        elif baseline_report == new_report:
            cls = "IDENTICAL" if cmp["exact"] else "NUMERICALLY_EQUIVALENT"
        else:
            same_payload = False
            try:
                bp = json.loads(baseline_report or b"{}")
                np_ = json.loads(new_report or b"{}")
                # ignore plan/spec hash metadata in payload (can change with code fingerprint)
                for k in ("plan_hash", "spec_hash"):
                    bp.pop(k, None)
                    np_.pop(k, None)
                same_payload = bp == np_
            except Exception:  # noqa: BLE001
                same_payload = False
            if same_payload:
                cls = "IDENTICAL" if cmp["exact"] else "NUMERICALLY_EQUIVALENT"
            else:
                cls = "NUMERICALLY_EQUIVALENT" if cmp["within"] else "DIFFERENT"
        return {
            "research_id": research_id, "mode": "cache_verification", "classification": cls, "identical": cls == "IDENTICAL",
            "nodes_cached": run.get("nodes_cached"), "nodes_computed": run.get("nodes_computed"),
            "elapsed_seconds": run.get("elapsed_seconds"), "diffs": cmp["diffs"], "numeric_diffs": cmp["numeric_diffs"],
            "additive_fields": cmp.get("additive_fields") or [],
            "run_status": run.get("status"), "reproduced_dir": str(repro_out),
            "baseline_report_unchanged": (out_dir / "report" / "report.json").read_bytes() == baseline_report if baseline_report is not None else None,
            **({"external_factor_note": "cache_verification re-verifies frozen factor value hashes/data_version/lineage and engine caches; use --mode full to recompute approved factor code", "external_factor_recomputation": False} if extf.has_external_factors(rec["spec"]) else {}),
        }
    # mode == full: uncached recompute into isolated output root (never overwrite baseline)
    from quantlab.config import Settings
    from quantlab.storage.store import DataStore

    repro_root = _root(store) / "reproductions" / research_id / "full"
    if repro_root.exists():
        shutil.rmtree(repro_root)
    repro_root.mkdir(parents=True, exist_ok=True)
    # make read-only derived overlay available (not baseline outputs)
    src_overlay_dir = Path(store.settings.artifacts_dir) / "research" / "phase3_5"
    if src_overlay_dir.exists():
        (repro_root / "research").mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            (repro_root / "research" / "phase3_5").symlink_to(src_overlay_dir)
    iso_settings = Settings(data_dir=store.settings.data_dir, artifacts_dir=repro_root)
    iso_store = DataStore(iso_settings)
    spec = rec["spec"]
    external_repro = None
    spec_to_run = spec
    if extf.has_external_factors(spec):
        try:
            from quantlab.lab.custom_factor_backtest import prepare_full_reproduction

            prep = prepare_full_reproduction(store, spec, repro_root)
            spec_to_run = prep["spec"]
            external_repro = prep["report"]
        except Exception as exc:  # noqa: BLE001
            err = f"{type(exc).__name__}: {exc}"
            return {
                "research_id": research_id, "mode": "full_uncached_recompute", "classification": "FAILED",
                "identical": False, "reason": f"external factor recomputation failed: {err}",
                "external_factor_reproduction": {"classification": "FAILED", "error": err},
                "reproduced_dir": str(repro_root), "diffs": [err], "numeric_diffs": [],
            }
        if external_repro and external_repro.get("classification") not in ("IDENTICAL", "NUMERICALLY_EQUIVALENT"):
            ext_cls = str(external_repro.get("classification") or "FAILED")
            return {
                "research_id": research_id, "mode": "full_uncached_recompute",
                "classification": ext_cls, "identical": False,
                "reason": external_repro.get("reason") or "external factor recomputation differ/failed/missing",
                "external_factor_reproduction": external_repro, "reproduced_dir": str(repro_root),
                "diffs": [external_repro.get("reason") or "external factor recomputation differ"],
                "numeric_diffs": [],
            }
    # metadata id same; compile fresh with isolated store
    try:
        plan = compile_spec_v2(spec_to_run, store=iso_store, lineage=None)
        run = execute_plan(iso_store, plan, force=True)
    except Exception as exc:  # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"
        code = getattr(exc, "code", None)
        return {
            "research_id": research_id, "mode": "full_uncached_recompute", "classification": "FAILED",
            "identical": False, "reason": f"full reproduction failed during compile/execute: {err}",
            "error_code": code,
            "external_factor_reproduction": external_repro,
            "reproduced_dir": str(repro_root), "diffs": [err], "numeric_diffs": [],
        }
    iso_out = repro_root / "research" / "phase4_1" / research_id
    repro_records = {}
    repro_report = None
    if run.get("status") == "COMPLETED":
        lin_iso = LineageStore(iso_store)
        rs_iso = json.loads((iso_out / "run_summary.json").read_text(encoding="utf-8"))
        for exp in plan["experiment_plan"]["experiments"]:
            aid = (rs_iso.get("artifact_ids") or {}).get(f"experiment.{exp['experiment_id']}")
            if aid:
                repro_records[exp["experiment_id"]] = lin_iso.get_content(aid)
        rp = iso_out / "report" / "report.json"
        repro_report = rp.read_bytes() if rp.exists() else None
    cmp = _compare_records(base["experiment_records"], repro_records) if repro_records else {"within": False, "exact": False, "diffs": ["no reproduced experiment records"], "numeric_diffs": []}
    if run.get("status") != "COMPLETED":
        cls = "FAILED"
    elif not cmp["within"]:
        cls = "DIFFERENT"
    elif baseline_report == repro_report:
        cls = "IDENTICAL" if cmp["exact"] else "NUMERICALLY_EQUIVALENT"
    else:
        try:
            same_payload = json.loads(baseline_report) == json.loads(repro_report)
        except Exception:  # noqa: BLE001
            same_payload = False
        cls = "IDENTICAL" if (cmp["exact"] and same_payload) else ("NUMERICALLY_EQUIVALENT" if cmp["within"] else "DIFFERENT")
    if external_repro and external_repro.get("classification") == "NUMERICALLY_EQUIVALENT" and cls == "IDENTICAL":
        cls = "NUMERICALLY_EQUIVALENT"
    elif external_repro and external_repro.get("classification") == "DIFFERENT":
        cls = "DIFFERENT"
    return {
        "research_id": research_id, "mode": "full_uncached_recompute", "classification": cls, "identical": cls == "IDENTICAL",
        "reproduced_dir": str(iso_out), "elapsed_seconds": run.get("elapsed_seconds"),
        "peak_memory_mb": run.get("peak_memory_mb"), "diffs": cmp["diffs"], "numeric_diffs": cmp["numeric_diffs"],
        "additive_fields": cmp.get("additive_fields") or [],
        "run_status": run.get("status"), "nodes_computed": run.get("nodes_computed"),
        **({"external_factor_reproduction": external_repro} if external_repro is not None else {}),
    }


def regenerate_report(store: Any, research_id: str, output: str | Path | None = None, version: int | None = None) -> dict[str, Any]:
    rec = get_spec_record(store, research_id, version)
    if rec is None:
        raise RegistryError(f"research {research_id!r} is not registered", code="E_SPEC_NOT_FOUND")
    out_dir = _root(store) / research_id
    payload_p = out_dir / "report" / "report.json"
    if not payload_p.exists():
        raise RegistryError(f"report payload not found for {research_id}; run the study first", code="E_ARTIFACT_MISSING")
    payload = json.loads(payload_p.read_text(encoding="utf-8"))
    res = write_v2_report(payload, out_dir / "report", formats=rec["spec"]["spec"]["reporting"]["formats"])
    if output is not None:
        outp = Path(output)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_bytes((out_dir / "report" / "report.html").read_bytes())
        res["artifacts"]["output_copy"] = str(outp)
    return res


def examples() -> list[dict[str, Any]]:
    root = Path(__file__).resolve().parents[3] / "configs" / "research" / "v2"
    out = []
    if root.exists():
        for p in sorted(root.glob("*.y*ml")):
            try:
                s = sv2.load_spec_v2(p)
                out.append({"path": str(p), "research_id": s["metadata"]["id"], "name": s["metadata"]["name"], "research_stage": s["spec"]["research_stage"], "tags": s["metadata"]["tags"], "n_features": len(s["spec"]["features"]), "experiment_type": s["spec"]["experiments"]["type"]})
            except Exception as exc:  # noqa: BLE001
                out.append({"path": str(p), "error": str(exc)})
        for p in sorted(root.glob("*.json")):
            try:
                s = sv2.load_spec_v2(p)
                out.append({"path": str(p), "research_id": s["metadata"]["id"], "name": s["metadata"]["name"], "research_stage": s["spec"]["research_stage"], "tags": s["metadata"]["tags"], "n_features": len(s["spec"]["features"]), "experiment_type": s["spec"]["experiments"]["type"]})
            except Exception as exc:  # noqa: BLE001
                out.append({"path": str(p), "error": str(exc)})
    return out


__all__ = [
    "REPRO_CLASSES",
    "RegistryError",
    "STATUSES",
    "compile_registered",
    "examples",
    "get_spec_record",
    "latest_run",
    "list_research",
    "list_runs",
    "record_run",
    "regenerate_report",
    "preflight_register_spec",
    "register_spec",
    "reproduce_research",
    "research_status",
    "run_registered",
    "set_status",
    "verify_baseline",
]
