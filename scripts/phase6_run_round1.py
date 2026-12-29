#!/usr/bin/env python
"""Orchestrate the Phase 6 first-round studies A–F through the standard pipeline.

No study-specific execution code: every backtest is a generic Spec V2 YAML
compiled/registered/executed by the existing engine.  This script only:
loads configs, stamps the current data version, validates/compiles/registers,
records trial-ledger pre-registration/run events, runs the generic executor,
runs post-critic + diagnostics, and registers Alpha Library records.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path
from typing import Any

import yaml

from quantlab.config import Settings
from quantlab.engine import registry as ereg
from quantlab.engine.compiler import compile_spec_v2
from quantlab.engine.spec_v2 import validate_spec_v2
from quantlab.phase6 import alpha_library, critic, ledger
from quantlab.storage.store import DataStore

ROOT = Path(__file__).resolve().parents[1]
CFG_DIR = ROOT / "configs" / "research" / "phase6"
HYP_DIR = CFG_DIR / "hypotheses"
HYP_MAP = {
    "A": "phase6_h_a_reversal_tail",
    "B": "phase6_h_b_max_reversal",
    "C": "phase6_h_c_volatility",
    "D": "phase6_h_d_low_amount",
    "E": "phase6_h_e_signal_decay",
    "F": "phase6_h_f_tail_risk",
}
BUDGET_MAX_CONFIGS = 240


def _study_letter(name: str) -> str:
    return name[0].upper()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-version", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--max-configs", type=int, default=BUDGET_MAX_CONFIGS)
    ap.add_argument("--only", default="", help="Comma-separated config filenames to run.")
    ap.add_argument("--rerun", action="store_true", help="Re-run studies even if a completed run exists (reuses unchanged cache nodes; recomputes changed code-fingerprint nodes).")
    args = ap.parse_args()
    store = DataStore(Settings())
    store.init()
    dv = args.data_version or store.compute_data_version(record=False)
    files = sorted(CFG_DIR.glob("*.yaml"))
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        files = [f for f in files if f.name in wanted]
    out_dir = Path(store.settings.artifacts_dir) / "research" / "phase6"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "round1_run_summary.json"
    summary: dict[str, Any] = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {"schema": "quantlab.phase6_round1_runs.v1", "runs": {}, "total_configs": 0}
    summary["data_version"] = dv
    summary.setdefault("runs", {})
    t0 = time.monotonic()
    total_configs_used = 0
    for f in files:
        raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        raw["spec"]["data"]["version"] = dv
        # persist the stamped config so artifacts match registered YAML
        f.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
        try:
            spec = validate_spec_v2(raw)
            plan = compile_spec_v2(spec, store=store)
        except Exception as exc:  # noqa: BLE001
            summary["runs"][f.name] = {"status": "VALIDATION_FAILED", "error": f"{type(exc).__name__}: {exc}"}
            print(f"[FAIL] {f.name}: {exc}", flush=True)
            continue
        rid = spec["metadata"]["id"]
        n_exp = len(plan["experiment_plan"]["experiments"])
        if total_configs_used + n_exp > args.max_configs:
            summary["runs"][f.name] = {"status": "NOT_RUN", "reason": f"budget cap {args.max_configs} reached", "n_configs": n_exp}
            print(f"[NOT_RUN] {f.name}: budget cap reached", flush=True)
            continue
        letter = _study_letter(f.name)
        hyp_id = HYP_MAP.get(letter)
        family = f"phase6_round1_{letter.lower() if letter != 'E' else 'signal_decay'}"
        # register immutable spec
        reg = ereg.register_spec(store, spec, status="REGISTERED")
        if reg["created"]:
            spec_hash = reg["spec_hash"]
        else:
            rec = ereg.get_spec_record(store, rid)
            spec_hash = rec["spec_hash_stored"] if rec else reg["spec_hash"]
        ledger.record_pre_registration(
            store, hypothesis_id=hyp_id or rid, research_id=rid, family_id=family,
            spec_hash=spec_hash, acceptance={"acceptance_criteria": spec["spec"]["acceptance_criteria"], "rejection_criteria": spec["spec"]["rejection_criteria"]},
            observed_intervals=["2016-01-01..2025-12-31 (viewed history; exploratory)"],
            evidence_refs=[str(f)],
        )
        prev_events = [e for e in ledger.list_events(store, research_id=rid, limit=200) if e["kind"] == "run"]
        if prev_events and not args.force and not args.rerun and (Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid / "run_summary.json").exists():
            rs = json.loads((Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid / "run_summary.json").read_text(encoding="utf-8"))
            status = rs.get("status")
            print(f"[CACHED] {rid}: {status} n_exp={n_exp}", flush=True)
            elapsed = float(rs.get("elapsed_seconds") or 0.0)
            error = rs.get("error")
        else:
            print(f"[RUN] {f.name} -> {rid} ({n_exp} configs)", flush=True)
            run = ereg.run_registered(store, rid, force=args.force)
            status = run.get("status")
            elapsed = float(run.get("elapsed_seconds") or 0.0)
            error = run.get("error")
            print(f"      {rid}: {status} elapsed={elapsed:.1f}s error={error}", flush=True)
        ledger.record_run(
            store, research_id=rid, hypothesis_id=hyp_id, family_id=family, status="completed" if status == "COMPLETED" else "failed",
            parameters={"n_configs": n_exp, "config": str(f.name)},
            observed_intervals=["2016-01-01..2025-12-31 (viewed history; exploratory)"],
            evidence_refs=[str(Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid)],
            metadata={"elapsed_seconds": elapsed, "data_version": dv, "spec_hash": spec_hash, "n_configs": n_exp},
        )
        if status != "COMPLETED":
            ledger.record_failure(store, research_id=rid, reason=str(error), hypothesis_id=hyp_id, family_id=family)
        total_configs_used += n_exp
        entry: dict[str, Any] = {
            "status": status, "n_configs": n_exp, "elapsed_seconds": elapsed, "data_version": dv,
            "spec_hash": spec_hash, "plan_hash": reg.get("plan_hash"), "hypothesis_id": hyp_id,
            "family": family, "config_path": str(f), "error": error,
        }
        if status == "COMPLETED":
            try:
                post = critic.post_critic(store, rid, hypothesis_id=hyp_id, reviewer="phase6_round1_post_critic", independent_context=False)
                entry["post_critic_verdict"] = post["overall"]
                entry["negative_controls"] = {"n_pass": post["negative_controls"]["n_pass"], "n_unavailable": post["negative_controls"]["n_unavailable"], "n_fail": post["negative_controls"]["n_fail"]}
            except Exception as exc:  # noqa: BLE001
                entry["post_critic_error"] = f"{type(exc).__name__}: {exc}"
            try:
                alpha = alpha_library.register_from_research(store, rid, hypothesis_id=hyp_id)
                entry["alpha_id"] = alpha["alpha_id"]
                entry["alpha_status"] = alpha["status"]
            except Exception as exc:  # noqa: BLE001
                entry["alpha_register_error"] = f"{type(exc).__name__}: {exc}"
        summary["runs"][f.name] = entry
        # compute total from runs freshly
        summary["total_configs"] = sum(int(v.get("n_configs") or 0) for v in summary["runs"].values() if v.get("status") in ("COMPLETED", "FAILED"))
        summary["wall_seconds"] = round(time.monotonic() - t0, 3)
        summary["updated_at"] = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print(f"DONE total_configs={summary.get('total_configs')} wall={summary.get('wall_seconds')}s", flush=True)


if __name__ == "__main__":
    main()
