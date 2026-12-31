"""Seed clearly-labelled SYNTHETIC DEMO jobs for Phase 8.3 visual capture only.

This NEVER touches production artifacts: it requires an explicit --artifacts-dir that is a
temporary capture directory (contains web_agent/assistant.sqlite created by a DEMO server)
and refuses to run unless the server runtime directory is under /tmp or the directory name
contains 'capture'/'demo'/'e2e'. All inserted rows are labelled DEMO / synthetic_demo.

Usage:
  uv run python scripts/seed_phase83_capture_demo.py --artifacts-dir /tmp/ql_capture83_art
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any


def _now(offset_s: int = 0) -> str:
    return (dt.datetime.now(dt.UTC) + dt.timedelta(seconds=offset_s)).isoformat().replace("+00:00", "Z")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts-dir", required=True)
    args = ap.parse_args()
    art = Path(args.artifacts_dir).resolve()
    low = str(art).lower()
    if "/tmp/" not in str(art) and not any(tok in low for tok in ("capture", "demo", "e2e", "test")):
        raise SystemExit(f"refusing to seed non-temporary artifacts dir {art}")
    rdir = art / "web_agent"
    db = rdir / "assistant.sqlite"
    if not db.exists():
        raise SystemExit(f"assistant DB not found at {db}; start the DEMO server first")
    con = sqlite3.connect(str(db), timeout=30.0)
    con.row_factory = sqlite3.Row

    def insert(table: str, row: dict[str, Any]) -> None:
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
        keys = [k for k in row if k in cols]
        con.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(keys)}) VALUES ({', '.join('?' for _ in keys)})", [row[k] for k in keys])

    # ---------- rich DEMO job with tool calls + DAG (labelled synthetic)
    jid = "job_demo_dag_success"
    jdir = rdir / "jobs" / jid
    out = jdir / "out"
    out.mkdir(parents=True, exist_ok=True)
    nodes = [
        {"node_id": "data.load_market_data", "category": "data", "description": "Load PIT panel (synthetic DEMO)"},
        {"node_id": "feature.vol_20", "category": "feature", "deps": ["data.load_market_data"]},
        {"node_id": "feature.max_lottery_21", "category": "feature", "deps": ["data.load_market_data"]},
        {"node_id": "signal.primary", "category": "signal", "deps": ["feature.vol_20"]},
        {"node_id": "experiment.exp_demo_1", "category": "experiment", "deps": ["signal.primary"]},
        {"node_id": "experiment.exp_demo_2", "category": "experiment", "deps": ["feature.max_lottery_21"]},
        {"node_id": "analytics.ic.demo", "category": "analytics", "deps": ["experiment.exp_demo_1"]},
        {"node_id": "validation.quality_gate", "category": "validation", "deps": ["analytics.ic.demo"]},
        {"node_id": "report", "category": "report", "deps": ["validation.quality_gate"]},
    ]
    plan = {
        "schema": "quantlab.plan.v2", "synthetic_demo": True, "demo_label": "SYNTHETIC DEMO FIXTURE (visual capture only)",
        "research_id": "demo_low_vol_max_dag", "plan_hash": "demo0c4470f49aabb70ca",
        "data_version": "demo_dv_synthetic_v1", "nodes": nodes, "order": [n["node_id"] for n in nodes],
        "stages": {
            "capability_resolution": {"ok": True, "referenced_operators": ["existing_factor", "rolling_max", "ic"], "unavailable_referenced": []},
            "dag_construction": {"n_nodes": len(nodes), "ok": True},
            "execution_plan": {"ok": True, "order": [n["node_id"] for n in nodes]},
            "semantic_validation": {"ok": True, "required_warmup_calendar_days": 120, "warnings": []},
        },
        "experiment_plan": {"stats": {"n_unique": 2, "n_planned_raw": 2, "within_budget": True, "max_experiments": 30}},
    }
    spec = "apiVersion: quantlab/v2\nkind: Research\nmetadata:\n  id: demo_low_vol_max_dag\n  name: DEMO synthetic low-vol + MAX backtest\n  version: 1\n# SYNTHETIC DEMO FIXTURE for visual capture only\n"
    files = {
        "spec.yaml": spec,
        "plan.json": json.dumps(plan, ensure_ascii=False, indent=2),
        "run_summary.json": json.dumps({"synthetic_demo": True, "demo_label": "SYNTHETIC DEMO", "status": "COMPLETED", "n_experiments": 2, "data_version": "demo_dv_synthetic_v1"}, ensure_ascii=False, indent=2),
        "experiments.json": json.dumps({"synthetic_demo": True, "experiments": [{"id": "exp_demo_1", "name": "vol_20"}, {"id": "exp_demo_2", "name": "max_lottery_21"}]}, ensure_ascii=False, indent=2),
        "report/report.md": "# DEMO Synthetic Report\n\nSYNTHETIC DEMO FIXTURE for visual capture only — not real research results.\n",
        "report/report.html": "<!doctype html><meta charset='utf-8'><title>DEMO Synthetic Report</title><body><h1>DEMO Synthetic Report</h1><p>SYNTHETIC DEMO FIXTURE for visual capture only.</p></body>\n",
    }
    artifacts = []
    for rel, content in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        aid = "art_demo_" + hashlib.sha256(f"{jid}|{rel}".encode()).hexdigest()[:12]
        kind = "plan" if rel == "plan.json" else ("spec" if rel == "spec.yaml" else ("report_md" if rel.endswith(".md") else ("report_html" if rel.endswith(".html") else "artifact")))
        artifacts.append({"artifact_id": aid, "job_id": jid, "kind": kind, "name": rel, "path": str(p), "sha256": sha, "size_bytes": len(content.encode()), "created_at": _now(-20)})
    params = {"mode": "DEMO", "synthetic_demo": True, "spec_yaml": spec, "budget_acknowledged": True, "budget_estimate": {"n_backtest_configs": 2, "estimated_runtime_minutes": 0.45, "estimated_memory_gb": 2.0, "within_budget": True}}
    insert("jobs", {
        "job_id": jid, "job_type": "BACKTEST", "title": "DEMO 合成示例：低波动+MAX 回测（含工具调用与 DAG）",
        "submitted_at": _now(-26), "started_at": _now(-25), "completed_at": _now(-18), "status": "SUCCEEDED",
        "progress": 1.0, "current_step": "completed", "data_version": "demo_dv_synthetic_v1", "code_version": "demo-capture",
        "resource_usage_json": json.dumps({"wall_seconds": 6.8, "peak_memory_mb": 1840.5, "concurrency_slot": "heavy_jobs=1"}),
        "retry_count": 0, "max_retries": 2, "result_artifacts_json": json.dumps(artifacts),
        "params_json": json.dumps(params), "plan_json": json.dumps({"synthetic_demo": True, "source": "demo_capture_fixture", "validation": {"valid": True, "n_configs": 2}, "estimate": params["budget_estimate"]}),
        "cancel_requested": 0, "updated_at": _now(-18), "trace_id": "demo-trace-dag",
    })
    for a in artifacts:
        insert("job_artifacts", a)
    logs = [
        ("INFO", "job submitted: BACKTEST — DEMO synthetic capture fixture"),
        ("INFO", "job started (mode=DEMO)"),
        ("CHILD", "[compile_spec] validating and compiling DEMO synthetic spec"),
        ("CHILD", "[execute] DEMO synthetic engine step (not a real backtest)"),
        ("CHILD", "[summarize] collecting DEMO synthetic metrics"),
        ("INFO", "job succeeded in 6.8s; artifacts=6 (SYNTHETIC DEMO)"),
    ]
    for i, (lvl, msg) in enumerate(logs):
        insert("job_logs", {"job_id": jid, "ts": _now(-26 + i * 1.2), "level": lvl, "message": msg, "detail_json": None})
    for seq, (et, payload, off) in enumerate([
        ("job_submitted", {"job_type": "BACKTEST", "status": "QUEUED"}, -26),
        ("job_started", {"job_type": "BACKTEST", "mode": "DEMO"}, -25),
        ("job_progress", {"status": "RUNNING", "progress": 0.35, "current_step": "compile_spec"}, -23),
        ("job_progress", {"status": "RUNNING", "progress": 0.72, "current_step": "execute"}, -21),
        ("job_artifact_created", {"kind": "plan", "name": "plan.json"}, -20),
        ("job_completed", {"status": "SUCCEEDED"}, -18),
    ]):
        insert("events", {"event_id": f"evt_demo_dag_{seq}", "session_id": None, "job_id": jid, "event_type": et, "timestamp": _now(off), "payload_json": json.dumps(payload), "trace_id": "demo-trace-dag", "dedupe_key": f"demo-dag-evt-{seq}"})
    tools = [
        ("tc_demo_validate", "validate_research_spec", {"spec_yaml": "<synthetic demo spec>"}, {"validation": {"valid": True, "research_id": "demo_low_vol_max_dag", "errors": []}}, "Spec 校验通过：research_id=demo_low_vol_max_dag，错误 0 条。", 12),
        ("tc_demo_compile", "compile_research_spec", {"spec_yaml": "<synthetic demo spec>"}, {"compilation": {"valid": True, "compiled": True, "plan_hash": "demo0c4470f49aabb70ca", "n_nodes": len(nodes), "errors": []}}, "Spec 编译成功：节点 9，plan_hash demo0c4470f49aabb70ca。", 34),
        ("tc_demo_estimate", "estimate_research_cost", {"spec_yaml": "<synthetic demo spec>"}, {"estimate": params["budget_estimate"]}, "估算：2 个回测配置，预计耗时 ~0.45 分钟；预算决策 WITHIN_BUDGET。", 9),
    ]
    for i, (cid, name, args_, result, summary, dur) in enumerate(tools):
        insert("tool_invocations", {"tool_call_id": cid, "session_id": None, "job_id": jid, "turn_id": None, "tool_name": name, "arguments_json": json.dumps(args_, ensure_ascii=False), "result_json": json.dumps({"ok": True, "tool": name, "summary": summary, "data": result}, ensure_ascii=False), "summary": summary, "permission_level": "RESEARCH_WRITE" if "submit" in name else "ANALYZE", "status": "OK", "error_code": None, "started_at": _now(-25 + i), "completed_at": _now(-25 + i), "duration_ms": dur, "trace_id": "demo-trace-dag"})

    # ---------- DEMO running job (visible running/elapsed state; never claimed because status != QUEUED)
    jid2 = "job_demo_running_state"
    jdir2 = rdir / "jobs" / jid2 / "out"
    jdir2.mkdir(parents=True, exist_ok=True)
    insert("jobs", {
        "job_id": jid2, "job_type": "RESEARCH", "title": "DEMO 合成示例：运行中的受控研究任务",
        "submitted_at": _now(-40), "started_at": _now(-35), "completed_at": None, "status": "RUNNING",
        "progress": 0.42, "current_step": "execute", "data_version": "demo_dv_synthetic_v1", "code_version": "demo-capture",
        "resource_usage_json": json.dumps({"wall_seconds": 35.0, "concurrency_slot": "heavy_jobs=1"}),
        "retry_count": 0, "max_retries": 2, "params_json": json.dumps({"mode": "DEMO", "synthetic_demo": True, "spec_yaml": spec}),
        "plan_json": json.dumps({"synthetic_demo": True, "source": "demo_capture_fixture"}), "cancel_requested": 0, "updated_at": _now(-5), "trace_id": "demo-trace-running",
    })
    for i, (lvl, msg) in enumerate([("INFO", "job submitted: RESEARCH — DEMO synthetic running fixture"), ("INFO", "job started (mode=DEMO)"), ("CHILD", "[execute] DEMO synthetic step running (visual fixture)")]):
        insert("job_logs", {"job_id": jid2, "ts": _now(-40 + i * 5), "level": lvl, "message": msg, "detail_json": None})
    for seq, (et, payload, off) in enumerate([("job_submitted", {"job_type": "RESEARCH", "status": "QUEUED"}, -40), ("job_started", {"job_type": "RESEARCH", "mode": "DEMO"}, -35), ("job_progress", {"status": "RUNNING", "progress": 0.42, "current_step": "execute"}, -8)]):
        insert("events", {"event_id": f"evt_demo_run_{seq}", "session_id": None, "job_id": jid2, "event_type": et, "timestamp": _now(off), "payload_json": json.dumps(payload), "trace_id": "demo-trace-running", "dedupe_key": f"demo-run-evt-{seq}"})
    con.commit()
    con.close()
    print(f"seeded DEMO capture fixtures: {jid}, {jid2} under {art}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
