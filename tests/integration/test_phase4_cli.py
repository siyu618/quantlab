"""Phase 4 integration tests (synthetic TEST DATA only, offline)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from quantlab.agent import memory as mem
from quantlab.agent import report as report_mod
from quantlab.agent import shadow_eval
from quantlab.agent import spec as spec_mod
from quantlab.agent.envelope import ErrorCode
from quantlab.agent.workflow import Step, StepResult, run_workflow
from quantlab.cli import app
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.helpers import seed_portfolio_synthetic_store

runner = CliRunner()


def _cli(data_dir: Path, art_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), "--artifacts-dir", str(art_dir), *args])


@pytest.fixture
def seeded(tmp_path: Path):
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    info = seed_portfolio_synthetic_store(store)
    return store, data_dir, art_dir, info["provider"]


def _spec_yaml(rid: str = "study_cli_synthetic") -> str:
    return f"""
research_id: {rid}
title: "CLI synthetic test"
research_question: "q"
hypothesis: "h"
null_hypothesis: "h0"
economic_rationale: "e"
universe: {{definition: "SH+SZ", markets: [SH, SZ]}}
data_version: "dv_test"
data_cutoff: "2024-07-15"
required_datasets: [stock_bars]
factor_definitions: [f1]
feature_transformations: [rank]
neutralization: [none]
selection_rules: {{top_n: 3}}
portfolio_construction: {{weighting: equal}}
rebalance_frequency: weekly
execution_model: "next open"
transaction_costs: "3bp"
benchmark: ["theoretical EW"]
risk_constraints: {{max_weight: 0.5}}
train_period: none
validation_period: none
test_period: "2024"
walk_forward: false
robustness_tests: []
statistical_tests: []
acceptance_criteria: []
rejection_criteria: []
compute_budget: "seconds"
max_experiments: 10
random_seed: 1
research_stage: EXPLORATORY
known_limitations: ["synthetic test data only"]
"""


def test_cli_research_init_validate_register_plan_status(seeded, tmp_path: Path):
    store, data_dir, art_dir, _ = seeded
    cfg = tmp_path / "study_cli_synthetic.yaml"
    cfg.write_text(_spec_yaml(), encoding="utf-8")
    val = _cli(data_dir, art_dir, "research", "validate", "--config", str(cfg), "--json")
    assert val.exit_code == 0, val.output
    pv = json.loads(val.output)
    assert pv["success"] is True and pv["valid"] is True
    assert {"success", "status", "summary", "warnings", "errors", "metrics", "artifacts", "next_actions"} <= set(pv)
    reg = _cli(data_dir, art_dir, "research", "register", "--config", str(cfg), "--json")
    assert reg.exit_code == 0, reg.output
    pr = json.loads(reg.output)
    assert pr["registration"]["version"] == 1 and pr["registration"]["immutable"] is True
    # immutable: changed content without new version fails with E_SPEC_IMMUTABLE
    cfg2 = tmp_path / "study_cli_synthetic_changed.yaml"
    cfg2.write_text(_spec_yaml().replace("CLI synthetic test", "changed"), encoding="utf-8")
    bad = _cli(data_dir, art_dir, "research", "register", "--config", str(cfg2), "--json")
    assert bad.exit_code == 1
    assert json.loads(bad.output)["errors"][0]["code"] == ErrorCode.SPEC_IMMUTABLE
    # new version with parent + reason succeeds
    reg2 = _cli(data_dir, art_dir, "research", "register", "--config", str(cfg2), "--json", "--parent-version", "1", "--reason", "title change")
    assert reg2.exit_code == 0, reg2.output
    assert json.loads(reg2.output)["registration"]["version"] == 2
    plan = _cli(data_dir, art_dir, "research", "plan", "--id", "study_cli_synthetic", "--json")
    assert plan.exit_code == 1  # no study implementation for synthetic id (clean JSON error)
    p = json.loads(plan.output)
    assert p["errors"][0]["code"] == ErrorCode.SPEC_NOT_FOUND or p["success"] is False
    lst = _cli(data_dir, art_dir, "research", "list", "--scope", "study", "--json")
    assert lst.exit_code == 0
    assert json.loads(lst.output)["metrics"]["count"] == 1
    show = _cli(data_dir, art_dir, "research", "show", "--id", "study_cli_synthetic", "--json")
    assert show.exit_code == 0, show.output
    assert json.loads(show.output)["study"]["plan_hash"]
    # init creates template if missing
    new_cfg = tmp_path / "draft_new.yaml"
    init = _cli(data_dir, art_dir, "research", "init", "--config", str(new_cfg), "--research-id", "study_draft_new", "--json")
    assert init.exit_code == 0, init.output
    assert new_cfg.exists() and json.loads(init.output)["status"] == "DRAFT"


def test_cli_tools_memory_data_inspect_and_benchmark_envelopes(seeded):
    store, data_dir, art_dir, _ = seeded
    for args, key in (
        (("tools", "list", "--json"), "tools"),
        (("tools", "describe", "quantlab.research_run", "--json"), "tool"),
        (("data", "inspect", "--json"), "datasets"),
        (("memory", "import", "--json"), "import_result"),
    ):
        res = _cli(data_dir, art_dir, *args)
        assert res.exit_code == 0, (args, res.output)
        p = json.loads(res.output)
        assert p["success"] is True and key in p
        assert {"success", "status", "summary", "warnings", "errors", "metrics", "artifacts", "next_actions"} <= set(p)
    imp = _cli(data_dir, art_dir, "memory", "import", "--json")
    assert json.loads(imp.output)["metrics"]["already_present"] >= 14
    s = _cli(data_dir, art_dir, "memory", "search", "--query", "20日反转 亏损", "--json")
    assert s.exit_code == 0
    ps = json.loads(s.output)
    assert ps["metrics"]["n_results"] >= 1
    dup = _cli(data_dir, art_dir, "memory", "duplicates", "--question", "低成交额独立Alpha", "--factors", "amount_mean_20", "--json")
    assert dup.exit_code == 0
    assert json.loads(dup.output)["duplicate_check"]["duplicate_risk"] in ("low", "medium", "high")
    # bad tool name -> clean error exit 1
    bad = _cli(data_dir, art_dir, "tools", "describe", "nope", "--json")
    assert bad.exit_code == 1 and json.loads(bad.output)["errors"][0]["code"] == ErrorCode.SPEC_NOT_FOUND


def test_shadow_evaluate_classification_write_once_and_missed(seeded, tmp_path: Path):
    store, data_dir, art_dir, provider = seeded
    latest = provider.end_date
    calendar = provider.dates
    # target = next trading day after latest (fallback next weekday if beyond calendar)
    nxt = None
    for d in calendar:
        if d > latest:
            nxt = d
            break
    if nxt is None:
        nxt = latest + dt.timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += dt.timedelta(days=1)
    root = Path(art_dir) / "research" / "phase3_5" / "shadow"
    syms = ["000001", "000002", "600000"]
    weights = {s: 0.33 for s in syms}
    signal_iso = latest.isoformat()
    # TRUE_PROSPECTIVE: generated after signal close 07:00 UTC, before target open 01:30 UTC next day
    gen_true = f"{signal_iso}T08:00:00+00:00"
    p_true = {
        "candidate_id": "low_amount_30", "signal_date": signal_iso, "target_date": nxt.isoformat(),
        "generated_at": gen_true, "provenance_class": "true_prospective",
        "input_cutoff": signal_iso, "data_version": "dv_test", "model_version": "amount_mean_20:v1.0.0",
        "strategy": "factor", "symbols": syms, "weights": weights, "scores": {s: 1.0 for s in syms},
        "observation_only": False, "formal_candidate": True, "bias_audit_gate": {"status": "pass"},
    }
    # BACKFILLED: generated after target open
    gen_back = f"{nxt.isoformat()}T05:00:00+00:00"
    p_back = {**p_true, "candidate_id": "float_cap_30", "generated_at": gen_back, "provenance_class": "backfilled_post_target"}
    # INVALID: missing weights
    p_inv = {**p_true, "candidate_id": "family_equal_multi_factor_30", "weights": {}}
    files = {
        "low_amount_30": root / "predictions" / "low_amount_30" / f"{signal_iso}.json",
        "float_cap_30": root / "predictions" / "float_cap_30" / f"{signal_iso}.json",
        "family_equal_multi_factor_30": root / "predictions" / "family_equal_multi_factor_30" / f"{signal_iso}.json",
    }
    for cid, path in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = p_true if cid == "low_amount_30" else p_back if cid == "float_cap_30" else p_inv
        path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    before = {cid: p.read_bytes() for cid, p in files.items()}
    res = shadow_eval.evaluate_shadow(store)
    assert res["true_prospective_count"] == 1
    by_cid = {r["candidate_id"]: r for r in res["records"]}
    assert by_cid["low_amount_30"]["classification"] == "TRUE_PROSPECTIVE"
    assert by_cid["float_cap_30"]["classification"] == "BACKFILLED"
    assert by_cid["family_equal_multi_factor_30"]["classification"] == "INVALID"
    # required fields present
    for r in res["records"]:
        for k in ("generated_at", "data_cutoff", "target_execution_date", "model_version", "prediction", "target_weights", "expected_cost", "realized_execution", "realized_return"):
            assert k in r
    # predictions never overwritten
    for cid, p in files.items():
        assert p.read_bytes() == before[cid]
    # missed candidates recorded for latest legal signal date (existing candidates without record)
    assert len(res["missed"]) >= 1
    assert res["counts"]["MISSED"] >= 1
    # second evaluation does not overwrite differing existing evaluation files / idempotent count
    res2 = shadow_eval.evaluate_shadow(store)
    assert res2["true_prospective_count"] == 1
    # CLI envelope
    cli = _cli(data_dir, art_dir, "shadow", "evaluate", "--json")
    assert cli.exit_code == 0, cli.output
    pc = json.loads(cli.output)
    assert pc["success"] is True and pc["metrics"]["true_prospective_count"] == 1


def test_synthetic_end_to_end_research_workflow_reproducibility(seeded, tmp_path: Path):
    """Offline E2E with synthetic TEST DATA: workflow → gate → review pending → report → memory → reproduce."""
    store, data_dir, art_dir, provider = seeded
    plan = spec_mod.validate_spec({
        "research_id": "study_synthetic_e2e", "title": "Synthetic E2E", "research_question": "q",
        "hypothesis": "h", "null_hypothesis": "h0", "economic_rationale": "e",
        "universe": {"definition": "synthetic"}, "data_version": "dv_test", "data_cutoff": "2024-07-15",
        "required_datasets": ["stock_bars"], "factor_definitions": ["f1"],
        "feature_transformations": [], "neutralization": [], "selection_rules": {},
        "portfolio_construction": {}, "rebalance_frequency": "weekly", "execution_model": "next open",
        "transaction_costs": "3bp", "benchmark": "theoretical EW", "risk_constraints": {},
        "train_period": "none", "validation_period": "none", "test_period": "2024",
        "walk_forward": False, "robustness_tests": [], "statistical_tests": [],
        "acceptance_criteria": [], "rejection_criteria": [], "compute_budget": "s",
        "max_experiments": 10, "random_seed": 0, "research_stage": "EXPLORATORY",
        "known_limitations": ["synthetic test data only"],
    })
    out_dir = Path(art_dir) / "research" / "phase4" / "study_synthetic_e2e"
    out_dir.mkdir(parents=True, exist_ok=True)

    def data_step(ctx):
        dv = spec_mod.current_data_version(store)
        (out_dir / "data.json").write_text(json.dumps({"data_version": dv, "synthetic_test": True}), encoding="utf-8")
        return StepResult(summary="data ok", artifacts={"data": str(out_dir / "data.json")})

    def factor_step(ctx):
        rng = np.random.default_rng(0)
        f = rng.normal(size=500)
        y = 0.2 * f + rng.normal(size=500)
        ic = float(np.corrcoef(f, y)[0, 1])
        payload = {"synthetic_test": True, "n": 500, "ic": ic}
        (out_dir / "factor.json").write_text(json.dumps(payload), encoding="utf-8")
        return StepResult(summary=f"factor ic={ic:.3f}", metrics={"ic": ic}, artifacts={"factor": str(out_dir / "factor.json")}, outputs={"ic": ic})

    def gate_step(ctx):
        from quantlab.agent import quality_gate as qg

        res = qg.run_quality_gate(store, plan, {
            "look_ahead": {"passed": True}, "survivorship": {"status": "PASS"}, "selection": {"status": "PASS"},
            "benchmark_audit": {"overall_status": "PASS"}, "transaction_cost": {"status": "PASS"},
            "liquidity": {"status": "PASS"}, "capacity": {"status": "PASS"}, "delisting": {"status": "PASS"},
            "corporate_actions": {"status": "PASS"}, "missing_data": {"status": "PASS"},
            "multiple_testing": {"status": "PASS"}, "reproducibility": {"status": "PASS"},
            "target_vs_actual": {"status": "PASS"}, "label_leakage": {"status": "PASS"},
            "pit_availability": {"status": "PASS"}, "train_test_leakage": {"status": "PASS"},
            "overfitting": {"status": "PASS"}, "holdout_used": {"status": "PASS"},
        })
        (out_dir / "gate.json").write_text(json.dumps(res), encoding="utf-8")
        return StepResult(summary=f"gate {res['overall_status']}", metrics={"overall_status": res["overall_status"]}, artifacts={"gate": str(out_dir / "gate.json")})

    def review_step(ctx):
        from quantlab.agent import review as review_mod

        st = review_mod.review_state(store, "study_synthetic_e2e", 1)
        (out_dir / "review.json").write_text(json.dumps(st), encoding="utf-8")
        return StepResult(summary=f"review {st['status']}", artifacts={"review": str(out_dir / "review.json")})

    def report_step(ctx):
        payload = {
            "research_id": "study_synthetic_e2e", "title": "Synthetic E2E", "version": 1,
            "research_stage": "EXPLORATORY", "data_version": spec_mod.current_data_version(store),
            "plan_hash": spec_mod.plan_hash(plan), "executive_summary": "synthetic e2e summary",
            "factor_analysis": json.loads((out_dir / "factor.json").read_text(encoding="utf-8")),
            "quality_gate": json.loads((out_dir / "gate.json").read_text(encoding="utf-8")),
            "independent_review": json.loads((out_dir / "review.json").read_text(encoding="utf-8")),
            "conclusion": "synthetic test only",
        }
        res = report_mod.write_report(payload, out_dir / "report")
        return StepResult(summary="report ok", metrics={"n_sections": res["n_sections"]}, artifacts=res["artifacts"])

    def memory_step(ctx):
        return StepResult(summary="memory ok", outputs={"memory_item": mem.add_memory_item(store, {"source_key": "synthetic:e2e", "kind": "Observation", "title": "Synthetic E2E observation", "conclusion": "synthetic_test only"})})

    steps = [
        Step("data_audit", data_step),
        Step("factor_analysis", factor_step, deps=("data_audit",)),
        Step("quality_gate", gate_step, deps=("factor_analysis",)),
        Step("independent_review", review_step, deps=("quality_gate",)),
        Step("report", report_step, deps=("independent_review",)),
        Step("memory", memory_step, deps=("report",)),
    ]
    res = run_workflow(store, research_id="study_synthetic_e2e", version=1, plan=plan, steps=steps)
    assert res["status"] == "COMPLETED", "; ".join(f"{k}={v['status']}:{v.get('error')}" for k, v in res["steps"].items())
    assert res["steps"]["independent_review"]["summary"] == "review pending-review"
    html = (out_dir / "report" / "report.html").read_text(encoding="utf-8")
    assert "Synthetic E2E" in html and "http" not in html
    h1 = (out_dir / "report" / "report.html").read_bytes()
    # resume from new run reuses checkpoints and regenerates byte-identical report
    res2 = run_workflow(store, research_id="study_synthetic_e2e", version=1, plan=plan, steps=steps)
    assert all(v["status"] == "cached" for v in res2["steps"].values())
    report_mod.write_report(json.loads((out_dir / "report" / "report.json").read_text(encoding="utf-8")), out_dir / "report")
    assert (out_dir / "report" / "report.html").read_bytes() == h1
