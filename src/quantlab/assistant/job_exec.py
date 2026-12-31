"""Isolated job execution entry point (run as subprocess by the Job Manager).

Reads ``request.json`` from the job directory, writes ``progress.json`` and
``result.json`` and artifacts inside that directory only.  Never modifies
paper accounts, frozen predictions, production reports or the legacy forward
ledger.

Usage: python -m quantlab.assistant.job_exec <request.json>
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

import yaml


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class Progress:
    def __init__(self, out_dir: Path):
        self.out_dir = out_dir
        self.progress = 0.0
        self.step = "starting"

    def update(self, progress: float, step: str, detail: str | None = None) -> None:
        self.progress = max(0.0, min(1.0, float(progress)))
        self.step = step
        _write_json(self.out_dir / "progress.json", {"progress": self.progress, "current_step": step, "detail": detail, "updated_at": _now()})
        if detail:
            with (self.out_dir / "job.log").open("a", encoding="utf-8") as fh:
                fh.write(f"{_now()} [{step}] {detail}\n")


def _scalar_metrics_from_experiments(res: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        exps = (((res.get("experiments") or {}).get("by_id")) or {})
        for eid, periods in list(exps.items())[:6]:
            if not isinstance(periods, dict):
                continue
            for pname, rec in list(periods.items())[:2]:
                if not isinstance(rec, dict):
                    continue
                m = rec.get("metrics") or {}
                if isinstance(m, dict):
                    head = {k: m.get(k) for k in list(m.keys())[:8] if isinstance(m.get(k), (int, float, str, bool)) or m.get(k) is None}
                    if head:
                        out[f"{eid}:{pname}"] = head
    except Exception:  # noqa: BLE001
        pass
    return out


def run_research_engine(req: dict[str, Any], out_dir: Path, prog: Progress) -> dict[str, Any]:
    from quantlab.config import Settings
    from quantlab.engine.compiler import compile_spec_v2
    from quantlab.engine.executor import execute_plan
    from quantlab.engine.lineage import LineageStore
    from quantlab.storage.store import DataStore

    settings = Settings(data_dir=Path(req["data_dir"]), artifacts_dir=Path(req["artifacts_dir"]))
    store = DataStore(settings)
    raw = yaml.safe_load(req["spec_yaml"])
    if not isinstance(raw, dict):
        raise ValueError("invalid spec yaml")
    dv = store.compute_data_version(record=False)
    with __import__("contextlib").suppress(Exception):
        raw.setdefault("spec", {}).setdefault("data", {})["version"] = dv
    # ensure isolated research id suffix to avoid clobbering production research artifacts
    raw.setdefault("metadata", {})["id"] = f"webjob_{req['job_id']}"
    prog.update(0.08, "compile_spec", "validating and compiling Research Spec V2")
    plan = compile_spec_v2(raw, store=store, allow_data_mismatch=True)
    # remove memory node: isolated web jobs never write production research memory
    plan["nodes"] = [n for n in plan.get("nodes") or [] if n.get("node_id") != "memory"]
    _write_json(out_dir / "plan.json", {
        "research_id": plan.get("research_id"), "plan_hash": plan.get("plan_hash"),
        "n_nodes": len(plan.get("nodes") or []),
        "node_ids": [n.get("node_id") for n in plan.get("nodes") or []],
        "experiment_plan": {"stats": ((plan.get("experiment_plan") or {}).get("stats")), "periods": (plan.get("experiment_plan") or {}).get("periods")},
        "data_version": plan.get("data_version"),
    })
    prog.update(0.15, "execute", "running controlled historical research engine (isolated output dir)")
    lineage = LineageStore(store, root=out_dir / "lineage")
    res = execute_plan(store, plan, force=True, lineage=lineage, out_dir=out_dir)
    prog.update(0.9, "summarize", "collecting metrics and artifacts")
    summary = {
        "research_id": res.get("research_id"), "plan_hash": res.get("plan_hash"),
        "status": res.get("status"), "elapsed_seconds": res.get("elapsed_seconds"),
        "peak_memory_mb": res.get("peak_memory_mb"), "n_experiments": res.get("n_experiments"),
        "nodes_cached": res.get("nodes_cached"), "nodes_computed": res.get("nodes_computed"),
        "data_version": res.get("data_version"), "error": res.get("error"),
        "experiment_metrics": _scalar_metrics_from_experiments(res),
        "quality_gate": res.get("quality_gate") or (res.get("results") or {}).get("quality_gate"),
        "acceptance": res.get("acceptance"),
    }
    _write_json(out_dir / "run_summary.json", summary)
    if res.get("status") != "COMPLETED":
        return {"ok": False, "error_code": res.get("error_code") or "ENGINE_FAILED", "error": res.get("error") or "research engine failed", "summary": summary}
    return {"ok": True, "summary": summary}


def run_demo_job(req: dict[str, Any], out_dir: Path, prog: Progress) -> dict[str, Any]:
    """Synthetic DEMO job (clearly labelled; no real market data/engine run)."""
    params = req.get("params") or {}
    if params.get("demo_waiting_for_user"):
        prog.update(0.4, "waiting_for_user", "DEMO synthetic job waiting for user decision")
        return {"ok": False, "error_code": "WAITING_FOR_USER", "error": str(params.get("demo_waiting_for_user") if isinstance(params.get("demo_waiting_for_user"), str) else "DEMO synthetic job requires explicit user decision before continuing")}
    sleep_s = float(params.get("demo_sleep_seconds") or 0.0)
    if sleep_s > 0:
        steps = max(1, int(sleep_s / 0.2))
        for i in range(steps):
            if (out_dir / "cancel.signal").exists():
                return {"ok": False, "error_code": "CANCELLED", "error": "cancelled", "cancelled": True}
            time.sleep(0.2)
            prog.update(0.1 + 0.8 * (i + 1) / steps, "demo_steps", f"DEMO synthetic step {i + 1}/{steps}")
    prog.update(0.7, "demo_spec", "validating generated DEMO spec")
    spec_yaml = req.get("spec_yaml") or ""
    val = {}
    if spec_yaml:
        try:
            from quantlab.assistant.research_spec import (
                compile_spec_entry,
                parse_spec_input,
                validate_spec_entry,
            )

            raw = parse_spec_input(spec_yaml)
            val = validate_spec_entry(raw)
            comp = compile_spec_entry(raw)
            val["compiled"] = comp.get("compiled")
            val["n_nodes"] = comp.get("n_nodes")
            val["plan_hash"] = comp.get("plan_hash")
        except Exception as exc:  # noqa: BLE001
            val = {"valid": False, "errors": [str(exc)]}
    summary = {
        "synthetic_demo": True, "demo_label": "SYNTHETIC DEMO JOB — not real research results, not real market data",
        "job_type": req.get("job_type"), "note": "DEMO mode executes a synthetic labelled job only; switch to FORWARD_PAPER/HISTORICAL_REPLAY for real engine execution.",
        "spec_validation": val, "metrics": {"demo_metric": None, "note": "no fabricated metrics in DEMO"},
    }
    _write_json(out_dir / "run_summary.json", summary)
    return {"ok": True, "summary": summary, "synthetic_demo": True}


def run_report_job(req: dict[str, Any], out_dir: Path, prog: Progress) -> dict[str, Any]:
    """Deterministic tool-derived report job (no model). Reads read-only services."""
    from quantlab.config import Settings
    from quantlab.paper.daily_observation import daily_observation_status
    from quantlab.web.cache import TTLCache
    from quantlab.web.config import ModeContext, WebConfig
    from quantlab.web.services.context import WorkspaceContext

    params = req.get("params") or {}
    settings = Settings(data_dir=Path(req["data_dir"]), artifacts_dir=Path(req["artifacts_dir"]))
    mode = req.get("mode") or "FORWARD_PAPER"
    wctx = WorkspaceContext(ModeContext(mode=mode, replay_window=req.get("replay_window") or "60d", config=WebConfig(settings=settings)), TTLCache(maxsize=64, default_ttl=5.0))
    prog.update(0.25, "collect", "collecting read-only account/forward/metrics summaries")
    lines = ["# Controlled Job Report", "", f"- job_id: {req['job_id']}", f"- job_type: {req.get('job_type')}", f"- data_mode: {mode}", f"- data_version: {wctx.data_version()}", f"- as_of: {wctx.latest_complete_trading_day()}", f"- generated_at: {_now()}", ""]
    facts: dict[str, Any] = {}
    try:
        from quantlab.web.services import paper as svc_paper

        acc = svc_paper.list_accounts(wctx, limit=100)
        facts["n_accounts"] = acc.get("total")
        items = acc.get("items") or []
        paper_accounts = [a for a in items if a.get("account_type") == "PAPER"]
        facts["paper_accounts"] = [{"account_id": a.get("account_id"), "strategy_id": a.get("strategy_id"), "total_equity": a.get("total_equity_cny", a.get("total_equity")), "daily_pnl": a.get("daily_pnl_cny", a.get("daily_pnl"))} for a in paper_accounts[:20]]
        lines += ["## Accounts", ""] + [f"- {a['account_id']} ({a['strategy_id']}): equity={a['total_equity']} daily_pnl={a['daily_pnl']}" for a in facts["paper_accounts"]] + [""]
    except Exception as exc:  # noqa: BLE001
        lines += [f"- account summary error: {type(exc).__name__}: {exc}", ""]
    try:
        from quantlab.web.services import forward as svc_fwd

        fs = svc_fwd.summary(wctx)
        facts["forward_metrics"] = fs.get("metrics")
        lines += ["## Forward ledger summary", "", "```json", json.dumps(fs.get("metrics") or {}, ensure_ascii=False, indent=2, default=str)[:2500], "```", ""]
    except Exception as exc:  # noqa: BLE001
        lines += [f"- forward summary error: {type(exc).__name__}: {exc}", ""]
    if mode != "DEMO":
        try:
            st = daily_observation_status(type("S", (), {"settings": settings})())
            facts["daily_observation"] = {k: st.get(k) for k in ("available", "schedule", "n_observations", "latest_signal_date", "days")}
            lines += ["## Daily factor observation (P0)", "", "```json", json.dumps(facts["daily_observation"], ensure_ascii=False, indent=2, default=str)[:2000], "```", ""]
        except Exception as exc:  # noqa: BLE001
            lines += [f"- daily observation status error: {type(exc).__name__}: {exc}", ""]
    topic = str(params.get("topic") or "").strip()
    if topic:
        lines += ["## Requested topic", "", topic[:1000].replace("<", "&lt;"), ""]
    lines += ["## Notes", "", "- Deterministic read-only report job (no LLM).", "- Values come from local read-only sources at job execution time.", "- All historical research is EXPLORATORY; not true prospective evidence.", ""]
    report_md = "\n".join(lines)
    (out_dir / "report.md").write_text(report_md, encoding="utf-8")
    summary = {"report_md": "report.md", "facts": facts, "topic": topic[:300], "data_mode": mode}
    _write_json(out_dir / "run_summary.json", summary)
    return {"ok": True, "summary": summary}


def run_proposal_job(req: dict[str, Any], out_dir: Path, prog: Progress) -> dict[str, Any]:
    """Autonomous research proposal: deterministic gap/hypothesis plan (no long execution)."""
    from quantlab.config import Settings
    from quantlab.web.cache import TTLCache
    from quantlab.web.config import ModeContext, WebConfig
    from quantlab.web.services import research as svc_r
    from quantlab.web.services.context import WorkspaceContext

    settings = Settings(data_dir=Path(req["data_dir"]), artifacts_dir=Path(req["artifacts_dir"]))
    mode = req.get("mode") or "FORWARD_PAPER"
    prog.update(0.3, "gather", "reading research gaps, hypotheses and memory (read-only)")
    wctx = WorkspaceContext(ModeContext(mode=mode, replay_window="60d", config=WebConfig(settings=settings)), TTLCache(maxsize=64, default_ttl=5.0))
    gaps = svc_r.list_gaps(wctx, limit=8)
    hyps = svc_r.list_hypotheses(wctx, limit=8)
    lines = ["# Autonomous Research Proposal (plan only)", "", f"- job_id: {req['job_id']}", f"- data_mode: {mode}", f"- generated_at: {_now()}", "", "## Open gaps (read-only)", ""]
    for g in (gaps.get("items") or [])[:8]:
        lines.append(f"- {g.get('gap_id') or g.get('id')}: {str(g.get('title') or g.get('description') or '')[:200]}")
    lines += ["", "## Existing hypotheses (avoid duplicates)", ""]
    for h in (hyps.get("items") or [])[:8]:
        lines.append(f"- {h.get('hypothesis_id') or h.get('id')} [{h.get('status')}]: {str(h.get('title') or h.get('statement') or '')[:200]}")
    lines += ["", "## Proposed next steps", "", "- Run `validate_research_spec` / `compile_research_spec` before any execution.", "- Pre-register hypothesis and budget; no execution without explicit user approval.", "- All historical data is EXPLORATORY; true prospective observation requires future data.", ""]
    (out_dir / "proposal.md").write_text("\n".join(lines), encoding="utf-8")
    summary = {"proposal_md": "proposal.md", "n_gaps": gaps.get("total"), "n_hypotheses": hyps.get("total")}
    _write_json(out_dir / "run_summary.json", summary)
    return {"ok": True, "summary": summary}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: python -m quantlab.assistant.job_exec <request.json>", file=sys.stderr)
        return 2
    req = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    out_dir = Path(req["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    prog = Progress(out_dir)
    job_type = str(req.get("job_type") or "RESEARCH")
    try:
        if (req.get("mode") or "FORWARD_PAPER") == "DEMO":
            res = run_demo_job(req, out_dir, prog)
        elif job_type in ("BACKTEST", "RESEARCH"):
            res = run_research_engine(req, out_dir, prog)
        elif job_type == "REPORT_GENERATION":
            res = run_report_job(req, out_dir, prog)
        elif job_type in ("AUTONOMOUS_RESEARCH", "PAPER_REPLICATION", "FACTOR_ANALYSIS"):
            res = run_proposal_job(req, out_dir, prog)
        elif job_type == "AI_ANALYSIS":
            res = run_report_job(req, out_dir, prog)
        else:
            res = {"ok": False, "error_code": "UNKNOWN_JOB_TYPE", "error": f"unknown job type {job_type}"}
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "error_code": getattr(exc, "code", "JOB_EXECUTION_ERROR"), "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1500:]}
    if res.get("error_code") != "WAITING_FOR_USER":
        prog.update(1.0, "finished", "job execution finished")
    _write_json(out_dir / "result.json", res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
