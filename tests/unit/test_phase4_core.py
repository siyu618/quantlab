"""Phase 4 core tests (synthetic TEST DATA only; offline)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from quantlab.agent import envelope as env
from quantlab.agent import memory as mem
from quantlab.agent import quality_gate as qg
from quantlab.agent import report as report_mod
from quantlab.agent import review as review_mod
from quantlab.agent import spec as spec_mod
from quantlab.agent import tools as tools_mod
from quantlab.agent.store import phase4_root
from quantlab.agent.workflow import (
    Step,
    StepResult,
    list_runs,
    load_run,
    run_workflow,
    step_cache_key,
)
from quantlab.storage.store import DataStore


def _base_spec(**overrides):
    spec = {
        "research_id": "study_test_synthetic",
        "title": "Synthetic test study",
        "research_question": "Does the synthetic factor work?",
        "hypothesis": "H1 synthetic factor has positive IC",
        "null_hypothesis": "No IC",
        "economic_rationale": "Test only",
        "universe": {"definition": "SH+SZ research", "markets": ["SH", "SZ"]},
        "data_version": "dv_test",
        "data_cutoff": "2025-12-31",
        "required_datasets": ["stock_bars"],
        "factor_definitions": ["test_factor"],
        "feature_transformations": ["rank"],
        "neutralization": ["none"],
        "selection_rules": {"top_n": 10},
        "portfolio_construction": {"weighting": "equal"},
        "rebalance_frequency": "weekly",
        "execution_model": "next open",
        "transaction_costs": "commission 3bp",
        "benchmark": ["theoretical EW"],
        "risk_constraints": {"max_weight": 0.1},
        "train_period": "none",
        "validation_period": "none",
        "test_period": "2024",
        "walk_forward": False,
        "robustness_tests": ["cost sweep"],
        "statistical_tests": ["HAC t"],
        "acceptance_criteria": ["|t|>=2"],
        "rejection_criteria": ["|t|<2"],
        "compute_budget": "seconds",
        "max_experiments": 5,
        "random_seed": 0,
        "research_stage": "EXPLORATORY",
        "known_limitations": ["synthetic"],
    }
    spec.update(overrides)
    return spec


def test_spec_validation_required_fields_and_types():
    spec = _base_spec()
    spec_mod.validate_spec(spec)
    bad = _base_spec()
    bad.pop("hypothesis")
    with pytest.raises(spec_mod.ResearchSpecError) as exc:
        spec_mod.validate_spec(bad)
    assert "hypothesis" in str(exc.value)
    with pytest.raises(spec_mod.ResearchSpecError):
        spec_mod.validate_spec(_base_spec(research_stage="PROSPECTIVE"))  # requires prospective_protocol
    spec_mod.validate_spec(_base_spec(research_stage="PROSPECTIVE", prospective_protocol={"generated_before_open": True}))
    with pytest.raises(spec_mod.ResearchSpecError):
        spec_mod.validate_spec(_base_spec(research_stage="EXPLORATORY", max_experiments=0))
    with pytest.raises(spec_mod.ResearchSpecError):
        spec_mod.validate_spec(_base_spec(research_stage="UNKNOWN_STAGE"))


def test_spec_registration_immutability_and_versioning(store: DataStore):
    spec = _base_spec()
    r1 = spec_mod.register_spec(store, spec, status="REGISTERED")
    assert r1["version"] == 1 and r1["created"] is True
    assert r1["registered_at"] is not None
    # identical re-registration is idempotent
    r1b = spec_mod.register_spec(store, spec, status="REGISTERED")
    assert r1b["version"] == 1 and r1b["created"] is False
    # modified content without new version rejected
    changed = _base_spec(title="changed title")
    with pytest.raises(spec_mod.ResearchSpecError) as exc:
        spec_mod.register_spec(store, changed, status="REGISTERED")
    assert exc.value.code == env.ErrorCode.SPEC_IMMUTABLE
    # changed content with parent + reason creates version 2, preserving v1
    r2 = spec_mod.register_spec(store, changed, status="REGISTERED", parent_version=1, change_reason="fix typo")
    assert r2["version"] == 2 and r2["parent_version"] == 1
    v1 = spec_mod.load_study(store, "study_test_synthetic", 1)
    v2 = spec_mod.load_study(store, "study_test_synthetic", 2)
    assert v1["plan"]["title"] == "Synthetic test study"
    assert v2["plan"]["title"] == "changed title"
    assert v2["runtime_env"] and "python" in v2["runtime_env"]
    # wrong parent version rejected
    with pytest.raises(spec_mod.ResearchSpecError):
        spec_mod.register_spec(store, _base_spec(title="v3"), status="REGISTERED", parent_version=1, change_reason="bad")
    # status transitions
    spec_mod.set_study_status(store, "study_test_synthetic", "RUNNING", 2)
    assert spec_mod.load_study(store, "study_test_synthetic")["study_status"] == "RUNNING"
    # compare
    cmp = spec_mod.compare_studies(store, "study_test_synthetic", "study_test_synthetic")
    assert "title" not in cmp["different_fields"]


def _steps(record: list[str]):
    def mk(name: str, deps: tuple[str, ...] = (), fail_times: int = 0, sleep: float = 0.0, retries: int = 0, timeout: float | None = None):
        state = {"n": 0}

        def fn(ctx):
            state["n"] += 1
            if sleep:
                time.sleep(sleep)
            record.append(name)
            if state["n"] <= fail_times:
                raise RuntimeError(f"boom {name} attempt {state['n']}")
            return StepResult(summary=f"{name} ok", metrics={"n": 1}, outputs={"name": name}, artifacts={"a": name})

        return Step(name, fn, deps=deps, retries=retries, timeout_seconds=timeout)

    return [
        mk("a"),
        mk("b", ("a",)),
        mk("c", ("a",)),
        mk("d", ("b", "c")),
    ]


def test_workflow_dag_parallel_resume_and_invalidation(store: DataStore):
    rec: list[str] = []
    plan = _base_spec()
    res = run_workflow(store, research_id="study_test_synthetic", version=1, plan=plan, steps=_steps(rec), max_workers=2)
    assert res["status"] == "COMPLETED"
    assert set(res["steps"]) == {"a", "b", "c", "d"}
    assert rec.index("a") < rec.index("b") < rec.index("d")
    # resume uses checkpoints (no function calls)
    rec.clear()
    res2 = run_workflow(store, research_id="study_test_synthetic", version=1, plan=plan, steps=_steps(rec), resume=True)
    assert res2["status"] == "COMPLETED"
    assert all(v["status"] == "cached" for v in res2["steps"].values())
    assert rec == []
    # cache key invalidates on plan/data-version/code changes
    k1 = step_cache_key(step_name="a", plan=plan, data_version="dv1", code_fingerprint="c1")
    assert k1 != step_cache_key(step_name="a", plan=plan, data_version="dv2", code_fingerprint="c1")
    assert k1 != step_cache_key(step_name="a", plan=plan, data_version="dv1", code_fingerprint="c2")
    assert k1 != step_cache_key(step_name="a", plan={**plan, "title": "x"}, data_version="dv1", code_fingerprint="c1")
    # force invalidates
    rec.clear()
    res3 = run_workflow(store, research_id="study_test_synthetic", version=1, plan=plan, steps=_steps(rec), force=True)
    assert res3["status"] == "COMPLETED" and "a" in rec
    assert load_run(store, run_id=res["run_id"]) is not None
    assert len(list_runs(store, research_id="study_test_synthetic")) >= 3


def test_workflow_retry_timeout_cancel(store: DataStore):
    rec: list[str] = []
    [
        Step("flaky", lambda ctx: (_ for _ in ()).throw(RuntimeError("fail once")) if not rec else StepResult(summary="ok"), retries=1),
        Step("slow", lambda ctx: (time.sleep(0.5) or StepResult(summary="slow")), timeout_seconds=0.05),
    ]
    # first test retry with a stateful function properly
    state = {"n": 0}

    def flaky(ctx):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("boom once")
        rec.append("flaky")
        return StepResult(summary="ok")

    res = run_workflow(store, research_id="study_test_synthetic", version=1, plan=_base_spec(), steps=[Step("flaky", flaky, retries=1)])
    assert res["status"] == "COMPLETED" and state["n"] == 2
    assert res["steps"]["flaky"]["attempts"] == 2
    res_to = run_workflow(store, research_id="study_test_synthetic", version=1, plan=_base_spec(), steps=[Step("slow", lambda ctx: (time.sleep(0.4), StepResult(summary="slow"))[1], timeout_seconds=0.05)], force=True)
    assert res_to["status"] == "FAILED"
    assert res_to["steps"]["slow"]["status"] == "timeout"
    # cancel flag
    run_id = "run_cancel_test"
    cancel_dir = phase4_root(store) / "runs" / run_id
    cancel_dir.mkdir(parents=True, exist_ok=True)
    (cancel_dir / "CANCEL").write_text("cancel", encoding="utf-8")
    res_c = run_workflow(store, research_id="study_test_synthetic", version=1, plan=_base_spec(), steps=[Step("a", lambda ctx: StepResult(summary="ok"))], run_id=run_id)
    assert res_c["status"] == "CANCELLED"


def test_memory_add_search_relations_duplicates_and_import(store: DataStore):
    r = mem.add_memory_item(store, {
        "source_key": "test:reversal_failure", "kind": "Conclusion", "title": "20日反转因子失败案例",
        "question": "为什么 20日反转 亏损？", "hypothesis": "极端尾部失效", "conclusion": "尾部困境股导致亏损与高换手成本",
        "failure_reasons": "极端尾部、退市、停牌", "factors": ["reversal_20"], "confidence": "high",
        "artifact_refs": ["artifacts/test.json"],
    })
    assert r["created"] is True
    # idempotent add
    r2 = mem.add_memory_item(store, {"source_key": "test:reversal_failure", "kind": "Conclusion", "title": "changed"}, overwrite=False)
    assert r2["created"] is False and r2["updated"] is False
    # Chinese substring search (no whitespace) and FTS
    res = mem.search_memory(store, "20日反转 亏损")
    assert res["n_results"] >= 1 and res["results"][0]["memory_id"] == r["memory_id"]
    res_cn = mem.search_memory(store, "反转因子")
    assert res_cn["n_results"] >= 1
    # duplicate detection surfaces prior failure
    dup = mem.detect_duplicates(store, question="20日反转 为什么亏损", factors=["reversal_20"])
    assert dup["duplicate_risk"] in ("medium", "high")
    assert dup["matches"][0]["prior_failure_or_bias"] is True
    # relation validation
    r3 = mem.add_memory_item(store, {"kind": "Evidence", "title": "尾部证据", "conclusion": "tail", "factors": ["reversal_20"]})
    rel = mem.add_relation(store, r3["memory_id"], r["memory_id"], "SUPPORTS", "test")
    assert rel["relation"] == "SUPPORTS"
    with pytest.raises(mem.MemoryError):
        mem.add_relation(store, r3["memory_id"], r["memory_id"], "INVALID_REL")
    item = mem.get_memory_item(store, r["memory_id"])
    assert any(x["src_id"] == r3["memory_id"] and x["relation"] == "SUPPORTS" for x in item["relations_in"])
    # historical import is idempotent (no artifacts -> documented fallback values)
    imp1 = mem.import_historical_memory(store)
    n_after_first = imp1["total_memory_items"]
    imp2 = mem.import_historical_memory(store)
    assert imp2["imported"] == 0 and imp2["already_present"] == imp1["imported"]
    assert imp2["total_memory_items"] == n_after_first
    assert n_after_first >= 15


def test_quality_gate_20_checks_and_rules(store: DataStore):
    spec = _base_spec(data_version=spec_mod.current_data_version(store) or "dv_test")
    ctx = {
        "look_ahead": {"passed": True},
        "survivorship": {"status": "PASS"},
        "selection": {"status": "PASS"},
        "benchmark_audit": {"overall_status": "PASS"},
        "transaction_cost": {"status": "PASS"},
        "liquidity": {"status": "PASS"},
        "capacity": {"status": "PASS"},
        "delisting": {"status": "PASS"},
        "corporate_actions": {"status": "PASS"},
        "missing_data": {"status": "PASS"},
        "multiple_testing": {"status": "PASS"},
        "reproducibility": {"status": "PASS"},
        "target_vs_actual": {"status": "PASS"},
        "label_leakage": {"status": "PASS"},
        "pit_availability": {"status": "PASS"},
        "train_test_leakage": {"status": "PASS"},
        "overfitting": {"status": "PASS"},
        "holdout_used": {"status": "PASS"},
    }
    res = qg.run_quality_gate(store, spec, ctx)
    assert res["n_checks"] == 20
    assert res["overall_status"] == "WARNING"  # data_snooping warning for EXPLORATORY
    assert res["formal_alpha_allowed"] is False  # formal Alpha requires overall PASS + prospective
    assert res["exploratory_allowed"] is True
    # PROSPECTIVE with protocol and all checks PASS can allow formal alpha
    spec_p = _base_spec(research_stage="PROSPECTIVE", prospective_protocol={"generated_before_open": True})
    ctx_p = {**ctx, "data_snooping": {"status": "PASS"}, "holdout_used": {"status": "PASS"}}
    res_p = qg.run_quality_gate(store, spec_p, {**ctx_p, "data_version_consistency": {"run_data_version": spec_mod.current_data_version(store) or "dv_test"}})
    assert res_p["formal_alpha_allowed"] is False  # empty-store dv_store missing -> INCONCLUSIVE critical
    # exploratory spec remains false regardless of context
    assert qg.run_quality_gate(store, spec, ctx_p)["formal_alpha_allowed"] is False
    # critical failure blocks formal alpha
    bad = dict(ctx)
    bad["look_ahead"] = {"passed": False}
    res_bad = qg.run_quality_gate(store, spec, bad)
    assert res_bad["overall_status"] == "FAIL"
    assert res_bad["formal_alpha_allowed"] is False
    assert "look_ahead" in res_bad["critical_failures"]
    # unavailable evidence -> INCONCLUSIVE not PASS
    res_inc = qg.run_quality_gate(store, spec, {})
    assert res_inc["checks"][1]["status"] == "INCONCLUSIVE"
    assert res_inc["formal_alpha_allowed"] is False
    # data version mismatch -> FAIL
    res_mis = qg.run_quality_gate(store, spec, {**ctx, "data_version_consistency": {"run_data_version": "dv_other"}})
    assert res_mis["overall_status"] == "FAIL"
    assert "data_version_consistency" in res_mis["failed_checks"]


def test_review_pending_and_record(store: DataStore):
    st = review_mod.review_state(store, "study_test_synthetic", 1)
    assert st["status"] == "pending-review" and st["verdict"] is None
    rec = review_mod.record_review(
        store, research_id="study_test_synthetic", version=1, reviewer="independent-agent",
        independent_context=True, verdict="INCONCLUSIVE", conclusion="no counterexample found, data gaps",
    )
    assert rec["status"] == "reviewed" and rec["verdict"] == "INCONCLUSIVE"
    st2 = review_mod.review_state(store, "study_test_synthetic", 1)
    assert st2["status"] == "reviewed" and st2["independent_context"] is True
    with pytest.raises(review_mod.ReviewError):
        review_mod.record_review(store, research_id="x", version=1, reviewer="a", independent_context=True, verdict="BAD")


def test_report_26_sections_offline_and_deterministic(tmp_path: Path):
    payload = {
        "research_id": "study_test_synthetic", "title": "Synthetic Report", "version": 1,
        "research_stage": "EXPLORATORY", "data_version": "dv_test", "plan_hash": "abc",
        "executive_summary": "summary", "research_question": "q", "hypotheses": {"H1": "h"},
        "data_quality": {"rows": 10}, "universe": {"n": 5},
        "experiment_design": {"n": 1}, "benchmark_validity": {"status": "PASS"},
        "factor_analysis": {"rank_ic_table": {"f": {"mean_rank_ic": 0.01}}},
        "nav_series": {"dates": ["2024-01-02", "2024-01-03"], "series": {"A": [1.0, 1.01]}},
        "excess_return": {"dates": ["2024-01-02", "2024-01-03"], "series": {"A": [0.0, 0.001]}},
        "max_drawdown": {"A": -0.01}, "yearly_returns": {"A": {"2024": 0.05}},
        "rolling_sharpe": {"A": {"12m": {"median_return": 0.1}}},
        "style_exposure": {"A": {"log_market_cap_median_pct": {"mean": 0.2}}},
        "industry_exposure": {"A": {"top_industries": []}}, "trading_cost": {"costs": 1.0},
        "capacity": {"note": "model conditional"}, "attribution": {"A": {"specific": 0.1}},
        "robustness": {"table": {"headers": ["x"], "rows": [["y"]]}},
        "statistical_significance": {"t": 2.0}, "failed_experiments": ["loss cell"],
        "independent_review": {"status": "pending-review"}, "quality_gate": {"overall_status": "WARNING"},
        "conclusion": "conclusion", "known_limitations": ["lim"], "next_directions": ["next"],
        "reproduce_commands": ["uv run quantlab research run --study-id study_test_synthetic --json"],
    }
    r1 = report_mod.write_report(payload, tmp_path / "r1")
    assert r1["n_sections"] == 26
    html = Path(r1["artifacts"]["html"]).read_text(encoding="utf-8")
    for sid, name in report_mod.SECTIONS:
        assert f"{sid}. {name}" in html
    assert "http://" not in html and "https://" not in html
    assert (tmp_path / "r1" / "report.md").exists()
    j = json.loads((tmp_path / "r1" / "report.json").read_text(encoding="utf-8"))
    assert j["research_id"] == "study_test_synthetic"
    # deterministic regeneration byte-identical
    r2 = report_mod.write_report(payload, tmp_path / "r2")
    for k in ("html", "markdown", "json"):
        assert Path(r1["artifacts"][k]).read_bytes() == Path(r2["artifacts"][k]).read_bytes()


def test_tools_registry_discovery():
    names = {t["name"] for t in tools_mod.list_tools()}
    for expected in ("quantlab.research_run", "quantlab.research_register", "quantlab.benchmark_audit", "quantlab.memory_search", "quantlab.shadow_evaluate", "quantlab.data_inspect", "quantlab.factor_describe"):
        assert expected in names
    t = tools_mod.describe_tool("research_run")
    assert t["name"] == "quantlab.research_run" and "--study-id" in t["cli"]
    with pytest.raises(KeyError):
        tools_mod.describe_tool("does_not_exist")


def test_envelope_contract():
    ok = env.ok("good", metrics={"a": 1}, warnings=["w"], next_actions=["n"])
    for key in ("success", "status", "summary", "warnings", "errors", "metrics", "artifacts", "next_actions"):
        assert key in ok
    assert ok["success"] is True
    fail = env.fail("E_INVALID_SPEC", "bad")
    assert fail["success"] is False and fail["errors"][0]["code"] == "E_INVALID_SPEC"


def test_workflow_critical_gate_fail_blocks_downstream_and_marks_blocked(store: DataStore):
    ran = []

    def gate(ctx):
        ran.append("gate")
        return StepResult(summary="gate fail", status="completed", gate="FAIL", blocking=True)

    def report(ctx):
        ran.append("report")
        return StepResult(summary="should not run")

    steps = [Step("quality_gate", gate), Step("report", report, deps=("quality_gate",))]
    res = run_workflow(store, research_id="study_test_gate", version=1, plan=_base_spec(), steps=steps, force=True)
    assert res["status"] == "BLOCKED"
    assert ran == ["gate"]
    assert res["steps"]["report"]["status"] == "blocked"


def test_workflow_real_parallel_independent_steps(store: DataStore):
    import threading

    barrier = threading.Barrier(2, timeout=1.5)

    def step_a(ctx):
        barrier.wait()
        return StepResult(summary="a")

    def step_b(ctx):
        barrier.wait()
        return StepResult(summary="b")

    t0 = time.time()
    res = run_workflow(
        store, research_id="study_test_parallel", version=1, plan=_base_spec(),
        steps=[Step("a", step_a), Step("b", step_b)], max_workers=2, force=True,
    )
    assert res["status"] == "COMPLETED"
    assert time.time() - t0 < 1.5
    assert res["steps"]["a"]["status"] == "completed" and res["steps"]["b"]["status"] == "completed"


def test_review_non_independent_stays_pending(store: DataStore):
    rec = review_mod.record_review(
        store, research_id="study_test_synthetic", version=1, reviewer="self-review",
        independent_context=False, verdict="SUPPORTED",
    )
    assert rec["status"] == "pending-review"
    assert review_mod.review_state(store, "study_test_synthetic", 1)["status"] == "pending-review"
    with pytest.raises(review_mod.ReviewError):
        review_mod.record_review(store, research_id="x", version=1, reviewer="unknown", independent_context=True, verdict="SUPPORTED")
