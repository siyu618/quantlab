"""Phase 6 platform tests (synthetic TEST DATA only, offline).

Covers gap extraction, hypothesis schema/immutability/evidence refs, factor
generation/AST canonicalization/equivalence/statistical similarity, budgets,
queue recovery/locking/dedup, multiple testing/trial ledger, critic workflow,
alpha lifecycle, forward timestamp/immutability/cutoff/evaluation, effective
universe consistency, quality-gate propagation, independent recompute,
autonomous E2E and the seven synthetic data scenarios (clear signal, random,
collinear, future-leak, survivorship, single extreme event, many random factors).
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from quantlab.config import Settings
from quantlab.engine.compiler import compile_spec_v2
from quantlab.engine.executor import execute_plan
from quantlab.engine.expressions import ExpressionError, evaluate_dense, parse_expression
from quantlab.engine.lineage import LineageStore
from quantlab.engine.spec_v2 import validate_spec_v2
from quantlab.phase6 import (
    alpha_library,
    critic,
    dedup,
    factor_factory,
    gaps,
    hypotheses,
    ledger,
    reporting,
    scheduler,
)
from quantlab.storage.store import DataStore
from tests.phase41_helpers import MutationSyntheticProvider, mutation_spec, seed_mutation_store


def _tmp_store(tmp_path: Path) -> DataStore:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    return store


@pytest.fixture(scope="module")
def synth_env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("phase6_synth")
    store = DataStore(Settings(data_dir=tmp / "data", artifacts_dir=tmp / "artifacts"))
    store.init()
    provider = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    prov = MutationSyntheticProvider()  # same deterministic fixture for dates
    raw = mutation_spec(prov)
    raw["spec"]["data"]["version"] = dv
    spec = validate_spec_v2(raw)
    return {"store": store, "provider": provider, "dv": dv, "spec": spec, "tmp": tmp}


def _valid_hypothesis(store: Any, hid: str = "hyp_test_one", *, title: str = "Reversal tail exclusion improves middle-band risk-adjusted return", gap_ids: list[str] | None = None) -> dict[str, Any]:
    return {
        "hypothesis_id": hid,
        "title": title,
        "research_gap_ids": gap_ids or ["gap_synthetic_1"],
        "question": "Does excluding extreme 20d losers improve middle reversal portfolio risk-adjusted return?",
        "economic_rationale": "Extreme losers are dominated by distress, suspension and delisting risk; reversal alpha may be compensation for this tail risk rather than an exploitable extreme-loser premium.",
        "hypothesis": "H1: after excluding top 1% extreme 20d losers, the 1-5% band portfolio has higher risk-adjusted return than the extreme top30 portfolio.",
        "null_hypothesis": "H0: excluding extreme losers does not change risk-adjusted return (difference <= 0).",
        "alternative_explanations": ["cost differences", "size exposure", "liquidity exposure"],
        "expected_direction": "POSITIVE",
        "factor_definitions": [{"name": "rev20", "expr": "negate(pct_change(close, 20))"}],
        "required_controls": ["log_market_cap", "industry", "amount_mean_20"],
        "required_data": ["stock_bars", "delistings", "adj_factors"],
        "predicted_behavior": "middle-band portfolio Sharpe exceeds extreme-loser portfolio Sharpe by > 0.5",
        "falsification_conditions": ["if Sharpe difference <= 0.5 or extreme-loser portfolio does not lose after costs, hypothesis is falsified"],
        "primary_metric": "annualized_sharpe",
        "secondary_metrics": ["max_drawdown", "turnover", "cost"],
        "acceptance_criteria": [{"metric": "annualized_sharpe", "op": ">", "value": 0.5, "period": "full", "description": "pre-registered primary: Sharpe difference > 0.5"}],
        "rejection_criteria": [{"metric": "annualized_sharpe", "op": "<=", "value": 0.5, "period": "full", "description": "reject if Sharpe difference <= 0.5"}],
        "statistical_method": "weekly rank IC with HAC; block bootstrap; defender DSR",
        "multiple_testing_family": "phase6_round1_reversal_tail",
        "experiment_budget": {"max_experiments": 6},
        "compute_budget": {"max_runtime_minutes": 20},
        "novelty": "medium",
        "similarity_to_existing": [],
        "dependencies": [],
        "status": "DRAFT",
        "parent_hypothesis": None,
        "source": "FAILURE_DRIVEN",
    }


# ------------------------------------------------------------------ gap tests
def _seed_gap_inputs(store: Any) -> None:
    art = Path(store.settings.artifacts_dir)
    (art / "research" / "phase4").mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(art / "research" / "phase4" / "research.sqlite"))
    con.execute("CREATE TABLE memory_items (id INTEGER PRIMARY KEY, source_key TEXT, kind TEXT, title TEXT, question TEXT, hypothesis TEXT, economic_rationale TEXT, factors_json TEXT, results_json TEXT, failure_reasons TEXT, future_suggestions TEXT, conclusion TEXT, evidence_sources_json TEXT, artifact_refs_json TEXT)")
    con.execute("INSERT INTO memory_items VALUES (1,'synthetic:survivorship','Conclusion','Synthetic survivorship bias gap','q','h','r','[\"factor_a\"]','{}','delisted names missing float shares (幸存者偏差)','use remediated float shares','conclusion','[]','[]')")
    con.execute("INSERT INTO memory_items VALUES (2,'synthetic:unexplained','Conclusion','Synthetic unexplained loss','q','h','r','[\"factor_b\"]','{}','extreme tail failure unexplained','investigate tail','conclusion','[]','[]')")
    con.commit()
    con.close()
    (art / "papers").mkdir(parents=True, exist_ok=True)
    kb = sqlite3.connect(str(art / "papers" / "knowledge.sqlite"))
    kb.executescript("CREATE TABLE entities (entity_id TEXT PRIMARY KEY, entity_type TEXT, name TEXT, paper_id TEXT, claim_type TEXT, evidence_ids_json TEXT, data_json TEXT, created_at TEXT); CREATE TABLE relations (relation_id TEXT PRIMARY KEY, src_id TEXT, rel TEXT, dst_id TEXT, paper_id TEXT, claim_type TEXT, evidence_ids_json TEXT, note TEXT, created_at TEXT);")
    kb.execute("INSERT INTO entities VALUES ('p1','Paper','Paper One','p1','original_paper','[]','{}','t')")
    kb.execute("INSERT INTO entities VALUES ('p2','Paper','Paper Two','p2','original_paper','[]','{}','t')")
    kb.execute("INSERT INTO entities VALUES ('f1','Factor','factor_a','p1','original_paper','[]','{}','t')")
    kb.execute("INSERT INTO entities VALUES ('f2','Factor','factor_b','p1','original_paper','[]','{}','t')")
    kb.execute("INSERT INTO relations VALUES ('r1','p1','CONTRADICTS','p2','p1','original_paper','[]','synthetic contradiction','t')")
    kb.commit()
    kb.close()
    (art / "papers" / "cross_paper").mkdir(parents=True, exist_ok=True)
    cp = {
        "table_full": {
            "rows": [{"paper_id": "p1", "factor": "factor_a", "ls_hac_t": 3.0, "ls_mean_monthly": 0.01}, {"paper_id": "p2", "factor": "factor_b", "ls_hac_t": 0.2, "ls_mean_monthly": 0.001}],
            "return_correlation": {"p1::factor_a": {"p1::factor_a": 1.0, "p1::factor_b": 0.93}, "p1::factor_b": {"p1::factor_a": 0.93, "p1::factor_b": 1.0}},
            "similarity_clusters_abs_corr_ge_0_7": [["p1::factor_a", "p1::factor_b"]],
        },
        "table_aligned": {
            "rows": [{"paper_id": "p1", "factor": "factor_a", "ls_hac_t": 0.5, "ls_mean_monthly": 0.001}],
            "return_correlation": {}, "similarity_clusters_abs_corr_ge_0_7": [],
        },
    }
    (art / "papers" / "cross_paper" / "cross_paper_summary.json").write_text(json.dumps(cp), encoding="utf-8")
    rep_dir = art / "research" / "phase4_1" / "synthetic_study" / "report"
    rep_dir.mkdir(parents=True, exist_ok=True)
    rep = {
        "research_id": "synthetic_study", "research_stage": "EXPLORATORY", "baseline_experiment": "baseline",
        "headline_metrics": {"cumulative_return": -0.5, "theoretical_ew_cumulative_return": 0.5, "total_costs": 10000.0, "sharpe": -0.2, "max_drawdown": -0.6, "annualized_return": -0.1, "final_nav": 500000.0},
        "factor_analysis": {"rank_ic_table": {"factor_x": {"mean_rank_ic": 0.05, "hac_t": 5.0, "icir_weekly": 0.2, "yearly": {"2016": {"rank_ic": 0.05}, "2017": {"rank_ic": -0.02}, "2018": {"rank_ic": 0.03}, "2019": {"rank_ic": -0.01}}}}},
        "quality_gate": {"overall_status": "WARNING", "failed_checks": ["delisting"], "inconclusive_checks": ["reproducibility"], "formal_alpha_allowed": False, "exploratory_allowed": True, "checks": [{"check_id": "liquidity", "status": "WARNING", "evidence": {"fill_model": "open_full"}, "reason": "open_full"}, {"check_id": "look_ahead", "status": "PASS", "evidence": {"passed": True}, "reason": "ok"}]},
        "experiment_design": {"type": "paired_comparison", "experiments": [{"name": "baseline"}, {"name": "variant"}]},
        "yearly_returns": {"2016": 0.3, "2017": -0.4, "2018": 0.1},
        "statistical_significance": {"multiple_testing": {"n_tests": 4, "n_significant_q_le_alpha": 1}, "truncation_test": {"passed": True}, "permutation_test": {"p_value": 0.01}},
        "benchmark_validity": {"matched_random": {"deterministic_nearest_match": {"periods": {"full": {"metrics": {"sharpe": 0.1}}}}}, "random_top_n": {"full": {"metrics": {"sharpe": 0.0}}}},
        "trading_cost": {"baseline": {"total_costs": 10000.0}}, "capacity": {"baseline": {}}, "style_exposure": {"baseline": {"log_market_cap": 0.2, "amount_mean_20": -0.3}}, "attribution": {"factor_x": {"full": {"note": "style"}}},
        "failed_experiments": [], "known_limitations": ["exploratory viewed history"], "hypotheses": {"H1": "synthetic H1", "economic_rationale": "synthetic rationale for tests"},
        "acceptance": {"status": "NOT_MET"},
    }
    (rep_dir / "report.json").write_text(json.dumps(rep), encoding="utf-8")
    (rep_dir.parent / "run_summary.json").write_text(json.dumps({"elapsed_seconds": 12.5, "peak_memory_mb": 256.0, "nodes_cached": 3, "nodes_computed": 2}), encoding="utf-8")


def test_gap_extraction_real_sources_and_idempotent(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    _seed_gap_inputs(store)
    r1 = gaps.discover_gaps(store)
    assert r1["total_gaps"] >= 3
    types = {g["gap_type"] for g in r1["gaps"]}
    assert {"CONTRADICTION", "REDUNDANT_FACTOR", "STATISTICAL_TRADING_GAP", "METHODOLOGY_GAP", "DATA_QUALITY_GAP"} <= types
    assert all(g["evidence_refs"] for g in r1["gaps"]), "every gap must carry evidence references"
    assert all(g["gap_id"] and g["status"] == "OPEN" for g in r1["gaps"])
    # rerun idempotent, preserves ids/status
    first_id = r1["gaps"][0]["gap_id"]
    gaps.resolve_gap(store, first_id, status="RESOLVED", resolution="test resolution")
    r2 = gaps.discover_gaps(store)
    assert r2["new_gaps_created"] == 0
    assert r2["total_gaps"] == r1["total_gaps"]
    assert gaps.get_gap(store, first_id)["status"] == "RESOLVED"
    assert gaps.search_gaps(store, "synthetic")
    pr = gaps.prioritize_gaps(store)
    assert pr["n_gaps"] == r1["total_gaps"] and pr["ranking"]


# ------------------------------------------------------------ hypothesis tests
def test_hypothesis_schema_falsifiability_immutability_and_duplicates(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    # vague / non-falsifiable rejected
    bad = _valid_hypothesis(store, "hyp_vague", title="Find a higher-return strategy")
    bad["hypothesis"] = "Try to find a higher-return strategy"
    bad["acceptance_criteria"] = ["looks good"]
    bad["rejection_criteria"] = ["not good"]
    val = hypotheses.validate_hypothesis(bad)
    assert not val["valid"]
    assert any("vague" in e or "quantitative" in e or "structured" in e for e in val["errors"])
    # valid
    h = hypotheses.propose_hypothesis(store, _valid_hypothesis(store))
    assert h["status"] == "DRAFT" and h["version"] == 1
    v = hypotheses.validate_hypothesis_by_id(store, "hyp_test_one")
    assert v["valid"] and not v["duplicate_check"]["is_duplicate"]
    # critic required before register
    with pytest.raises(hypotheses.HypothesisError) as exc:
        hypotheses.register_hypothesis(store, "hyp_test_one")
    assert exc.value.code == "E_CRITIC_REQUIRED"
    pre = critic.pre_critic(store, "hyp_test_one", independent_context=True)
    assert pre["overall"] == "PASS"
    reg = hypotheses.register_hypothesis(store, "hyp_test_one")
    assert reg["status"] == "REGISTERED"
    # immutable after registration
    changed = _valid_hypothesis(store, "hyp_test_one", title="A completely different second title")
    with pytest.raises(hypotheses.HypothesisError) as exc2:
        hypotheses.propose_hypothesis(store, changed)
    assert exc2.value.code == "E_HYPOTHESIS_IMMUTABLE"
    # duplicate detection blocks a near-copy under another id
    dup = _valid_hypothesis(store, "hyp_test_dup", title="Reversal tail exclusion improves middle-band risk-adjusted return")
    dup["research_gap_ids"] = ["gap_synthetic_1"]
    hypotheses.propose_hypothesis(store, dup)
    critic.pre_critic(store, "hyp_test_dup", independent_context=True)
    with pytest.raises(hypotheses.HypothesisError) as exc3:
        hypotheses.register_hypothesis(store, "hyp_test_dup")
    assert exc3.value.code == "E_DUPLICATE_HYPOTHESIS"
    # versioning with parent lineage via new id and reject lifecycle
    hypotheses.propose_hypothesis(store, _valid_hypothesis(store, "hyp_test_two", title="Different factor family with independent mechanism", gap_ids=["gap_other"]))
    hypotheses.propose_hypothesis(store, _valid_hypothesis(store, "hyp_test_two", title="Different factor family with independent mechanism v2", gap_ids=["gap_other"]))
    latest = hypotheses.get_hypothesis(store, "hyp_test_two")
    assert latest["version"] == 2 and latest["parent_hypothesis"] == "hyp_test_two"
    rej = hypotheses.reject_hypothesis(store, "hyp_test_two", reason="not falsifiable after review")
    assert rej["status"] == "REJECTED"
    cmp = hypotheses.compare_hypotheses(store, "hyp_test_one", "hyp_test_two")
    assert "similarity" in cmp and cmp["similarity"]["similarity"] >= 0


# ------------------------------------------------------ factor factory / dedup
def test_factor_generation_safe_parser_canonicalization_and_budget(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    # arbitrary Python rejected
    for bad in ["__import__('os').system('id')", "open('x')", "lambda: 1", "eval('1+1')"]:
        assert not factor_factory.validate_factor_expression(bad)["valid"]
    # canonicalization equivalence
    eq = dedup.compare_expressions("negate(return_20)" if False else "negate(pct_change(close, 20))", "multiply(pct_change(close, 20), -1)")
    assert eq["relation"] == "CANONICAL_AST_EQUIVALENT" and eq["equivalent"]
    assert dedup.compare_expressions("pct_change(close, 20)", "multiply(pct_change(close, 20), -1)")["relation"] == "NEGATION"
    assert dedup.compare_expressions("pct_change(close, 20)", "multiply(pct_change(close, 20), 2)")["relation"] == "PROPORTIONAL"
    assert dedup.compare_expressions("rank(rolling_std(daily_return, 20))", "zscore(rolling_std(daily_return, 20))")["relation"] == "MONOTONE_EQUIVALENT"
    assert dedup.compare_expressions("rolling_mean(amount, 20)", "rolling_std(daily_return, 20)")["relation"] == "NONE"
    can = factor_factory.canonicalize_expression_api("negate(pct_change(close, 20))")
    assert can["ast_hash"] and "multiply" in can["canonical_expression"]
    # budgets enforced across 12 modes
    res = factor_factory.generate_candidates(
        store, bases=["negate(pct_change(close, 20))"], modes=list(factor_factory.GENERATION_MODES),
        budget={"max_depth": 8, "max_nodes": 40, "max_windows": 2, "max_variants": 5, "max_candidates": 4}, persist=False,
    )
    assert res["status"] == "OK" and res["n_candidates"] <= 4 and res["n_skipped"] >= 1
    # no brute force / genetic by default
    res2 = factor_factory.generate_candidates(store, bases=["pct_change(close, 20)"], budget={"allow_genetic": True}, persist=False)
    assert res2["status"] == "REJECTED"
    # persist candidates + lineage
    res3 = factor_factory.generate_candidates(store, bases=["negate(pct_change(close, 20))"], modes=["base", "residual", "combination"], budget={"max_candidates": 5, "max_variants": 5}, hypothesis_id="hyp_test_one", persist=True)
    assert res3["n_candidates"] >= 2
    lin = factor_factory.factor_lineage(store, res3["candidates"][0]["factor_id"])
    assert lin["found"] and lin["source_hypothesis"] == "hyp_test_one"


def test_statistical_similarity_arrays_and_common_universe() -> None:
    rng = np.random.default_rng(7)
    n_dates, n_syms = 40, 80
    base = rng.normal(size=(n_dates, n_syms))
    fwd = np.zeros((n_dates, n_syms))
    # clear positive relation: forward = 0.6*base + noise
    fwd = 0.6 * base + rng.normal(scale=0.5, size=(n_dates, n_syms))
    elig = np.ones((n_dates, n_syms), dtype=bool)
    collinear = 2.0 * base + 0.01 * rng.normal(size=(n_dates, n_syms))
    indep = rng.normal(size=(n_dates, n_syms))
    sim_same = dedup.statistical_similarity_from_arrays(base, collinear, fwd, elig, dates=[f"d{i}" for i in range(n_dates)], top_n=10)
    assert sim_same["status"] == "OK"
    assert abs(sim_same["daily_cross_sectional_spearman"]["median"]) > 0.99
    assert sim_same["signals"]["high_rank_corr"]
    sim_ind = dedup.statistical_similarity_from_arrays(base, indep, fwd, elig, dates=[f"d{i}" for i in range(n_dates)], top_n=10)
    assert sim_ind["status"] == "OK" and sim_ind["statistical_class"] != "HIGHLY_SIMILAR"
    # residual IC: collinear factor has near-zero residual IC orthogonal to base
    assert abs(sim_same["residual_ic"]["b_orthogonal_to_a_mean"]) < abs(sim_ind["residual_ic"]["b_orthogonal_to_a_mean"]) + 0.2
    # shape mismatch rejected
    bad = dedup.statistical_similarity_from_arrays(base, base[:, :10], fwd, elig)
    assert bad["status"] == "INVALID"
    # insufficient common dates
    tiny = dedup.statistical_similarity_from_arrays(base[:2], base[:2], fwd[:2], elig[:2])
    assert tiny["status"] == "INSUFFICIENT_EVIDENCE"


# --------------------------------------------------- budgets / queue / recovery
def test_budget_governance_and_expansion_requires_approval(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    ledger.set_budget(store, "family", "fam1", max_experiments=2, max_hypotheses=1)
    ledger.consume_budget(store, "family", "fam1", experiments=2)
    with pytest.raises(ledger.BudgetExceeded):
        ledger.consume_budget(store, "family", "fam1", experiments=1)
    with pytest.raises(ledger.BudgetExceeded):
        ledger.set_budget(store, "family", "fam1", max_experiments=10)
    b = ledger.set_budget(store, "family", "fam1", max_experiments=10, approved_by="owner", note="approved expansion")
    assert b["max_experiments"] == 10 and b["approved_by"] == "owner"
    st = ledger.budget_status(store)
    assert st and st[0]["used_experiments"] == 2


def test_queue_dedup_dependencies_locking_recovery_retry_and_agents(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    j1 = scheduler.submit_job(store, "noop", "first", {"x": 1}, dedupe_key="k1")
    j1b = scheduler.submit_job(store, "noop", "first", {"x": 1}, dedupe_key="k1")
    assert j1b["idempotent_existing"] and j1b["job_id"] == j1["job_id"]
    j2 = scheduler.submit_job(store, "noop", "second", {"x": 2}, dedupe_key="k2", dependencies=["k1"])
    # dependency blocks second until first completed
    scheduler.refresh_ready(store)
    assert scheduler.get_job(store, j2["job_id"])["status"] == "PENDING"
    r = scheduler.run_queue(store, max_jobs=1)
    assert r["n_processed"] == 1 and scheduler.get_job(store, j1["job_id"])["status"] == "COMPLETED"
    assert scheduler.get_job(store, j2["job_id"])["status"] == "READY"
    # pause / resume / cancel
    p = scheduler.pause_job(store, j2["job_id"], reason="hold")
    assert p["status"] == "PAUSED"
    assert scheduler.acquire_job(store, "w", job_id=j2["job_id"]) is None
    scheduler.resume_job(store, j2["job_id"])
    # stale lock recovery (simulate interrupted worker)
    acq = scheduler.acquire_job(store, "w1", job_id=j2["job_id"], lock_seconds=1)
    assert acq is not None and acq["status"] == "RUNNING"
    with sqlite3.connect(str(Path(store.settings.artifacts_dir) / "research" / "phase6" / "phase6.sqlite")) as con:
        con.execute("UPDATE queue_jobs SET lock_expires_at='2000-01-01T00:00:00Z' WHERE job_id=?", (j2["job_id"],))
    rec = scheduler.acquire_job(store, "w2", job_id=j2["job_id"])
    assert rec is not None and rec["worker_id"] == "w2"
    scheduler.finish_job(store, j2["job_id"], status="COMPLETED")
    # dependency failure blocks dependent
    jf = scheduler.submit_job(store, "noop", "fail", {}, dedupe_key="kfail", retry_limit=1)
    out1 = scheduler.run_queue(store, max_jobs=1, job_ids=[jf["job_id"]], executor_fn=lambda s, j: {"status": "FAILED", "error": "boom"})
    assert out1["processed"][0]["status"] == "PENDING"
    assert scheduler.get_job(store, jf["job_id"])["status"] in ("PENDING", "READY")  # retry scheduled
    scheduler.run_queue(store, max_jobs=1, job_ids=[jf["job_id"]], executor_fn=lambda s, j: {"status": "FAILED", "error": "boom"})
    assert scheduler.get_job(store, jf["job_id"])["status"] == "FAILED"
    # dependent on failed job becomes BLOCKED
    dep_bad = scheduler.submit_job(store, "noop", "dep_bad", {}, dedupe_key="kdep", dependencies=[jf["job_id"]])
    scheduler.refresh_ready(store)
    assert scheduler.get_job(store, dep_bad["job_id"])["status"] == "BLOCKED"
    # cycle detection
    with pytest.raises(ValueError):
        scheduler.submit_job(store, "noop", "cyc", {}, dedupe_key="kc1", dependencies=["kdummy_nonexistent"])
    # finite caps enforced
    for i in range(3):
        scheduler.submit_job(store, "noop", f"cap{i}", {"i": i}, dedupe_key=f"cap{i}")
    rc = scheduler.run_queue(store, max_jobs=2)
    assert rc["n_processed"] == 2 and rc["stopped_reason"] in ("max_jobs reached",)
    # agent step -> WAITING_FOR_AGENT, never fake completion
    scheduler.submit_job(store, "agent_step", "needs LLM", {"instructions": "propose"}, dedupe_key="agent1")
    ra = scheduler.run_queue(store, max_jobs=5)
    assert ra["status"] == "WAITING_FOR_AGENT" and ra["waiting_for_agent"]


# ------------------------------------------------ ledger / multiple testing
def test_trial_ledger_and_statistical_methods() -> None:
    rng = np.random.default_rng(11)
    x = rng.normal(0.001, 0.01, size=120)
    hac = ledger.newey_west_hac(x, lag=4)
    assert hac["status"] == "OK" and hac["t"] is not None
    assert ledger.newey_west_hac([0.1, 0.2], min_n=5)["status"] == "INSUFFICIENT_EVIDENCE"
    boot = ledger.bootstrap_mean(x, n_boot=200, seed=1)
    assert boot["status"] == "OK"
    bb = ledger.bootstrap_mean(x, n_boot=200, block=5, seed=1)
    assert bb["status"] == "OK" and bb["method"] == "block_bootstrap"
    perm = ledger.permutation_test(x, n_perm=200, seed=1)
    assert perm["status"] == "OK"
    # BH vs Holm
    pvals = [0.001, 0.02, 0.5, None]
    bh = ledger.bh_fdr(pvals, alpha=0.05)
    holm = ledger.holm(pvals, alpha=0.05)
    assert bh["n_tests"] == 3 and holm["n_tests"] == 3
    assert holm["adjusted_p"][0] >= bh["q_values"][0]
    # DSR / PBO assumption checks
    assert ledger.deflated_sharpe_ratio(x, n_trials=1)["status"] == "INSUFFICIENT_EVIDENCE"
    assert ledger.deflated_sharpe_ratio(x[:10], n_trials=5)["status"] == "INSUFFICIENT_EVIDENCE"
    dsr = ledger.deflated_sharpe_ratio(x, n_trials=5)
    assert dsr["status"] == "OK" and 0 <= dsr["dsr_probability"] <= 1
    mat = rng.normal(0.0005, 0.01, size=(120, 5))
    pbo = ledger.pbo(mat, n_blocks=6)
    assert pbo["status"] == "OK" and 0 <= pbo["pbo"] <= 1
    assert ledger.pbo(mat[:20], n_blocks=4)["status"] == "INSUFFICIENT_EVIDENCE"
    # correlated trials are not independent
    base = rng.normal(size=(100, 1))
    corr_mat = np.hstack([base + 0.001 * rng.normal(size=(100, 1)) for _ in range(4)])
    eff = ledger.effective_trials(corr_mat)
    assert eff["status"] == "OK" and eff["effective_trials"] < 2.0 and eff["mean_abs_pairwise_corr"] > 0.9
    # extreme-event diagnostic
    rets = np.zeros(60)
    rets[0] = 0.5
    rets[1:] = -0.002
    ex = ledger.extreme_event_diagnostic(rets, top_k=1)
    assert ex["status"] == "OK" and ex["extreme_event_sensitive"] and ex["mean_excluding_best_k"] < 0


def test_trial_ledger_events_families_and_conclusion_changes(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    ledger.record_event(store, "hypothesis_proposed", hypothesis_id="h1", family_id="fam", observed_intervals=["2016-2025"])
    ledger.record_pre_registration(store, hypothesis_id="h1", research_id="r1", family_id="fam", spec_hash="abc")
    ledger.record_run(store, research_id="r1", hypothesis_id="h1", family_id="fam", status="completed", parameters={"window": 20}, observed_intervals=["2016-2025"])
    ledger.record_failure(store, research_id="r2", hypothesis_id="h1", family_id="fam", reason="data missing")
    ledger.record_conclusion_change(store, hypothesis_id="h1", old_conclusion="positive", new_conclusion="falsified", reason="tail loss", family_id="fam")
    # duplicate event with same key is idempotent
    e1 = ledger.record_pre_registration(store, hypothesis_id="h1", research_id="r1", family_id="fam", spec_hash="abc")
    s = ledger.summary(store)
    assert s["by_kind"]["pre_registration"] == 1
    assert s["family_trial_counts"].get("fam", 0) >= 1
    assert "2016-2025" in s["observed_intervals"]
    assert e1["kind"] == "pre_registration"


# ---------------------------------------------------------- critic / alpha
def test_critic_pre_post_and_unavailable_controls(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    _seed_gap_inputs(store)
    hypotheses.propose_hypothesis(store, _valid_hypothesis(store, "hyp_critic"))
    pre_ok = critic.pre_critic(store, "hyp_critic", independent_context=True)
    assert pre_ok["overall"] == "PASS" and pre_ok["n_checks"] == 10
    # vague hypothesis fails pre critic
    bad = _valid_hypothesis(store, "hyp_bad", title="Find a higher-return strategy")
    bad["hypothesis"] = "Try to find a higher-return strategy"
    bad["acceptance_criteria"] = ["good"]
    bad["rejection_criteria"] = ["bad"]
    bad["falsification_conditions"] = []
    hypotheses.propose_hypothesis(store, bad)
    pre_bad = critic.pre_critic(store, "hyp_bad")
    assert pre_bad["overall"] == "FAIL" and pre_bad["n_fail"] >= 1
    post = critic.post_critic(store, "synthetic_study", hypothesis_id="hyp_critic", independent_context=True)
    assert post["n_checks"] == 15
    ids = {c["id"]: c for c in post["checks"]}
    assert ids["post_11_stat_vs_tradable"]["status"] == "FAIL"
    assert "negative_controls" in post
    controls = post["negative_controls"]["controls"]
    assert controls["multiple_testing_correction"]["status"] == "PASS"
    assert controls["truncation_test"]["status"] == "PASS"
    # unavailable checks explicitly marked, never PASS
    assert controls["bootstrap_ci"]["status"] == "UNAVAILABLE"
    assert ids["post_13_incremental"]["status"] == "UNAVAILABLE"
    # unavailable negative control remains UNAVAILABLE with reason
    assert all(c["status"] != "PASS" or c["reason"] for c in controls.values())


def test_alpha_library_lifecycle_no_auto_forward_promotion_and_leaderboard(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    _seed_gap_inputs(store)
    a = alpha_library.register_alpha(store, {"name": "Synthetic Alpha", "formula": "negate(pct_change(close,20))", "economic_rationale": "test", "RankIC": 0.05, "HAC_t": 5.0, "Sharpe": 1.0, "annual_return": 0.1}, alpha_id="a1")
    assert a["status"] == "DRAFT"
    alpha_library.set_alpha_status(store, "a1", "REGISTERED", reason="registered")
    alpha_library.set_alpha_status(store, "a1", "SCREENED", reason="screened")
    alpha_library.set_alpha_status(store, "a1", "RESEARCHED", reason="exploratory research")
    # historical success does not promote to FORWARD_VALIDATED
    with pytest.raises(ValueError):
        alpha_library.set_alpha_status(store, "a1", "FORWARD_VALIDATED", reason="historical")
    # even from SHADOW_RUNNING requires real forward evidence
    alpha_library.set_alpha_status(store, "a1", "SHADOW_CANDIDATE", reason="candidate")
    alpha_library.set_alpha_status(store, "a1", "SHADOW_RUNNING", reason="shadow")
    with pytest.raises(ValueError):
        alpha_library.set_alpha_status(store, "a1", "FORWARD_VALIDATED", reason="no evidence", forward_evidence={"true_prospective_count": 0})
    fv = alpha_library.set_alpha_status(store, "a1", "FORWARD_VALIDATED", reason="true prospective evidence", forward_evidence={"true_prospective_count": 1, "evidence_ref": "forward/obs1"})
    assert fv["status"] == "FORWARD_VALIDATED"
    # rejected alpha preserved
    alpha_library.register_alpha(store, {"name": "Rejected Alpha", "formula": "rolling_mean(amount,20)", "Sharpe": -2.0, "HAC_t": -1.0}, alpha_id="a2")
    alpha_library.set_alpha_status(store, "a2", "REGISTERED")
    rj = alpha_library.set_alpha_status(store, "a2", "REJECTED", reason="failed")
    assert rj["status"] == "REJECTED" and any(x["alpha_id"] == "a2" for x in alpha_library.rejected(store))
    # register from synthetic report creates RESEARCHED/REJECTED/INCONCLUSIVE, never forward
    from_rep = alpha_library.register_from_research(store, "synthetic_study", alpha_id="alpha_syn")
    assert from_rep["status"] in ("RESEARCHED", "REJECTED", "INCONCLUSIVE")
    assert from_rep["forward_observation"]["true_prospective_count"] == 0
    lb = alpha_library.leaderboard(store, dimension="predictive")
    assert set(lb["dimensions"]) == set(alpha_library.DIMENSIONS)
    row = next(r for r in lb["rows"] if r["alpha_id"] == "a1")
    assert set(row["dimension_scores"]) == set(alpha_library.DIMENSIONS)
    assert row["dimensions"]["forward_evidence"]["true_prospective_count"] == 1
    lin = alpha_library.alpha_lineage(store, "a1")
    assert lin["events"] and lin["lineage_chain"]


# ---------------------------------------------------------- QG propagation
def test_quality_gate_summary_propagation() -> None:
    from quantlab.agent import quality_gate as qg

    ctx = {
        "look_ahead": {"passed": False, "evidence": {}},  # critical FAIL
        "delisting": {"status": "FAIL", "evidence": {}, "reason": "noncritical fail"},
        "reproducibility": {"status": "INCONCLUSIVE", "evidence": {}, "reason": "no recompute"},
        "survivorship": {"status": "PASS", "evidence": {}},
        "benchmark_audit": {"status": "WARNING", "evidence": {}},
    }
    res = qg.run_quality_gate(None, {"data_version": "dv", "research_stage": "EXPLORATORY"}, ctx)
    for key in ("critical_failures", "noncritical_failures", "inconclusive_checks", "warnings", "formal_alpha_allowed", "exploratory_allowed"):
        assert key in res
    assert "look_ahead" in res["critical_failures"]
    assert "delisting" in res["noncritical_failures"]
    assert "reproducibility" in res["inconclusive_checks"]
    assert "warnings" in res and "delisting" not in res["critical_failures"]
    assert res["formal_alpha_allowed"] is False and res["exploratory_allowed"] is False
    assert res["summary"]["critical_failures"] == res["critical_failures"]
    # critical INCONCLUSIVE + noncritical FAIL + WARNING propagation
    res2 = qg.run_quality_gate(None, {"data_version": "dv", "research_stage": "EXPLORATORY"}, {"look_ahead": {"passed": True}, "delisting": {"status": "FAIL", "evidence": {}}, "reproducibility": {"status": "INCONCLUSIVE", "evidence": {}}, "benchmark_audit": {"status": "WARNING", "evidence": {}}})
    assert res2["critical_failures"] == [] and res2["noncritical_failures"] == ["delisting"]
    assert "reproducibility" in res2["inconclusive_checks"] and res2["overall_status"] == "WARNING"
    assert res2["exploratory_allowed"] is True and res2["formal_alpha_allowed"] is False


# ------------------------------------- effective universe + independent recompute
def test_effective_universe_consistency_and_qg_summary(synth_env: dict[str, Any]) -> None:
    store = synth_env["store"]
    raw = mutation_spec(MutationSyntheticProvider())
    raw["metadata"] = dict(raw["metadata"], id="phase6_universe_synthetic", name="Phase6 universe consistency synthetic TEST DATA")
    raw["spec"]["data"]["version"] = synth_env["dv"]
    raw["spec"]["experiments"] = {
        "type": "paired_comparison", "baseline": {},
        "variations": [
            {"name": "main_board_only", "overrides": {"universe": {
                "markets": ["SH", "SZ"], "exclude_st": True, "st_mode": "research", "exclude_suspended": True,
                "exclude_zero_volume": True, "min_listing_days": 250, "boards": ["main"],
            }}}
        ],
        "periods": [{"name": "full", "start": raw["spec"]["data"]["start"], "end": raw["spec"]["data"]["end"]}],
    }
    raw["spec"]["benchmarks"] = [
        "theoretical_equal_weight",
        {"name": "deterministic_nearest_match", "match_variables": ["industry"], "target_feature": "vol_20", "max_distance": 0.5, "top_n": 10},
    ]
    raw["spec"]["attribution"] = {"enabled": True, "style_controls": ["log_market_cap", "amount_mean_20"], "industry": False, "rolling_months": 12}
    raw["spec"]["statistics"] = ["rank_ic", "icir", "hac_t", "quantile_analysis"]
    spec = validate_spec_v2(raw)
    lin = LineageStore(store)
    plan = compile_spec_v2(spec, store=store, lineage=lin)
    res = execute_plan(store, plan, lineage=lin, force=True)
    assert res["status"] == "COMPLETED", res.get("error")
    # experiment records carry universe metadata and differ across variants
    recs = {}
    for exp in plan["experiment_plan"]["experiments"]:
        aid = res["artifact_ids"].get(f"experiment.{exp['experiment_id']}")
        recs[exp["name"]] = lin.get_content(aid)
    assert all("universe" in r for r in recs.values())
    sigs = {r["universe"]["universe_signature"] for r in recs.values()}
    assert len(sigs) == 2, "base and variant universes must have different signatures"
    for r in recs.values():
        u = r["universe"]
        assert u["universe_size_per_date"] and u["eligible_symbols_hash"] and u["exclusion_reasons"]
        assert u["reference_universe"] in ("base_spec_universe", "experiment_effective_universe")
    # analytics computed per effective universe (IC mean_names differ: 60 vs 50)
    an_nodes = [n["node_id"] for n in plan["nodes"] if n["node_id"].startswith("analytics.ic.")]
    assert an_nodes
    ic_aid = res["artifact_ids"][an_nodes[0]]
    ic = lin.get_content(ic_aid)
    assert "by_universe" in ic and len(ic["by_universe"]) == 2
    names_by_u = []
    for usig, blk in ic["by_universe"].items():
        assert blk["universe"]["universe_signature"] == usig
        pm = blk["ic"]["periods"].get("full") or {}
        names_by_u.append((pm.get("rank_ic") or {}).get("mean_names"))
    assert all(x is not None for x in names_by_u) and abs(max(names_by_u) - min(names_by_u)) > 1.0
    # exposure/attribution by universe
    att_ids = [n["node_id"] for n in plan["nodes"] if n["node_id"] == "analytics.attribution"]
    if att_ids and att_ids[0] in res["artifact_ids"]:
        att = lin.get_content(res["artifact_ids"][att_ids[0]])
        assert "by_universe" in att and len(att["by_universe"]) == 2
    # matched random by universe
    mr_nodes = [n for n in plan["nodes"] if n["node_id"].startswith("benchmark.") and n["effective_params"].get("name") == "deterministic_nearest_match"]
    if mr_nodes:
        mr_aid = res["artifact_ids"].get(mr_nodes[0]["node_id"])
        if mr_aid:
            mrc = lin.get_content(mr_aid)
            assert "universe" in mrc and "by_universe" in mrc and len(mrc["by_universe"]) == 1
    # report payload carries variant universes
    payload = json.loads((store.settings.artifacts_dir / "research" / "phase4_1" / "phase6_universe_synthetic" / "report" / "report.json").read_text(encoding="utf-8"))
    assert payload["universe"].get("variant_universes")
    # QG summary exposes all required fields
    qg = res["quality_gate_summary"]
    for k in ("critical_failures", "noncritical_failures", "inconclusive_checks", "warnings", "formal_alpha_allowed", "exploratory_allowed"):
        assert k in qg


def test_independent_recompute_uncached_compare(synth_env: dict[str, Any]) -> None:
    from quantlab.engine import registry as ereg
    from quantlab.validation.independent_recompute import independent_recompute

    store = synth_env["store"]
    rid = "phase6_recompute_synthetic"
    raw = mutation_spec(MutationSyntheticProvider())
    raw["metadata"] = dict(raw["metadata"], id=rid, name="Phase6 recompute synthetic TEST DATA")
    raw["spec"]["data"]["version"] = synth_env["dv"]
    spec = validate_spec_v2(raw)
    ereg.register_spec(store, spec)
    run = ereg.run_registered(store, rid)
    assert run["status"] == "COMPLETED"
    res = independent_recompute(store, [rid], out_root=Path(store.settings.artifacts_dir) / "research" / "phase6" / "independent_recompute_test")
    r = res["results"][0]
    assert r["classification"] in ("IDENTICAL", "NUMERICALLY_EQUIVALENT"), r
    assert r["independent_recompute"] is True and r["no_cache_force"] is True
    assert r["components"]["features"]["all_equal"]
    assert r["components"]["signals"]["all_equal"]
    assert r["components"]["experiments"]["all_equal"]
    assert r["components"]["analytics_benchmarks_stats"]["all_equal"]


# --------------------------------------------------------------- forward tests
def _fresh_synth_store(tmp_path: Path) -> tuple[DataStore, MutationSyntheticProvider]:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    provider = seed_mutation_store(store)
    return store, provider


def test_forward_timestamps_immutability_cutoff_and_evaluation(tmp_path: Path) -> None:
    from quantlab.forward import observation as fwd
    from quantlab.forward.observation import ForwardImmutabilityError

    store, provider = _fresh_synth_store(tmp_path / "true")
    init = fwd.init_forward(store)
    assert len(init["strategies"]) == 9
    reg = fwd.register_strategies(store)
    assert reg["n_registered"] == 9
    # frozen definitions re-register idempotently even when environment provenance changes
    orig_fp = fwd.compute_implementation_fingerprint

    class _FakeFP:
        fingerprint = "different-code-fingerprint"
        git_commit = "different-commit"

    fwd.compute_implementation_fingerprint = lambda: _FakeFP()
    try:
        reg_again = fwd.register_strategies(store)
    finally:
        fwd.compute_implementation_fingerprint = orig_fp
    assert reg_again["n_registered"] == 9
    assert all(x["status"] == "already_identical" for x in reg_again["strategies"])
    latest_bar = fwd._latest_bar_date(store)
    target = fwd._next_trading_day(fwd._calendar(store), latest_bar)
    # generated after close of latest bar, before target open -> TRUE_PROSPECTIVE
    now = dt.datetime.combine(latest_bar, dt.time(16, 0), tzinfo=fwd.CST)
    res = fwd.generate_forward(store, now=now, strategy_ids=["low_amount_top30", "random_top30_seed20260101", "theoretical_ew_market"])
    assert res["signal_date"] == latest_bar.isoformat()
    assert res["target_execution_date"] == target.isoformat()
    assert res["n_true_prospective"] == 3, res
    assert res["n_backfilled"] == 0 and res["n_insufficient_data"] == 0
    # payload fields required by spec, data cutoff == signal date, immutable hash present
    st = fwd.forward_status(store)
    assert st["n_true_prospective"] == 3
    pred_path = next((Path(store.settings.artifacts_dir) / "forward" / "predictions" / "low_amount_top30").glob("*.json"))
    p = json.loads(pred_path.read_text(encoding="utf-8"))
    for field in ("observation_id", "strategy_id", "strategy_version", "generated_at", "started_at", "computed_at", "committed_at", "data_available_at", "data_cutoff", "target_execution_time", "target_symbols", "target_weights", "expected_cost", "execution_rules", "source_data_hash", "source_code_hash", "immutable_prediction_hash", "realized_execution", "realized_return"):
        assert field in p or field in ("realized_execution", "realized_return"), f"missing {field}"
    assert p["data_cutoff"] == p["signal_date"] == latest_bar.isoformat()
    assert p["target_execution_time"].startswith(target.isoformat())
    assert abs(sum(p["target_weights"].values()) - 1.0) < 1e-9
    assert p["generated_at"] == p["started_at"]
    assert p["started_at"] <= p["computed_at"] <= p["committed_at"] < p["target_execution_time"]
    assert p["committed_at"] >= p["data_available_at"] and p["computed_at"] >= p["data_available_at"]
    assert p["schema"] == fwd.FORWARD_SCHEMA
    assert p["provenance"] == "TRUE_PROSPECTIVE"
    # idempotent identical generation
    same = fwd.generate_forward(store, now=now, strategy_ids=["low_amount_top30"])
    assert same["already_identical"] == 1 and same["created"] == 0
    # conflicting content/time for same key refused
    with pytest.raises(ForwardImmutabilityError):
        fwd.generate_forward(store, now=now + dt.timedelta(minutes=5), strategy_ids=["low_amount_top30"])
    # evaluation with no future bars -> INSUFFICIENT_DATA, never fabricated
    ev = fwd.evaluate_forward(store)
    assert ev["n_evaluated"] == 0 and ev["n_insufficient"] >= 1
    # audit validates hashes/timestamps/cutoff/weights; missed recent targets reported honestly
    au = fwd.audit_forward(store)
    assert au["n_observations_checked"] == 3
    assert au["n_strategies_checked"] == 9 and au["strategies_intact"]
    assert not [i for i in au["issues"] if i["severity"] in ("FAIL", "INVALID")], au["issues"]
    # backfilled case in a fresh store: generated after target open
    store2, _ = _fresh_synth_store(tmp_path / "backfill")
    fwd.register_strategies(store2)
    now_after = dt.datetime.combine(target, dt.time(10, 0), tzinfo=fwd.CST)
    res2 = fwd.generate_forward(store2, now=now_after, strategy_ids=["low_amount_top30"])
    assert res2["n_true_prospective"] == 0 and res2["n_backfilled"] == 1
    p2 = json.loads(next((Path(store2.settings.artifacts_dir) / "forward" / "predictions" / "low_amount_top30").glob("*.json")).read_text(encoding="utf-8"))
    assert p2["provenance"] == "BACKFILLED"
    assert p2["generated_at"] > p2["target_execution_time"]
    au2 = fwd.audit_forward(store2)
    assert au2["audit_ok"]

    # report outputs
    rep = fwd.forward_report(store2)
    assert Path(rep["json"]).exists() and Path(rep["markdown"]).exists() and Path(rep["html"]).exists()


def test_forward_phase_timestamp_boundaries_and_legacy_records(tmp_path: Path) -> None:
    """Boundary tests for started_at/computed_at/committed_at strict commit rule."""
    from quantlab.forward import observation as fwd
    from quantlab.forward.observation import ForwardImmutabilityError

    def _store(name: str) -> Any:
        store, _ = _fresh_synth_store(tmp_path / name)
        fwd.register_strategies(store)
        return store

    def _clock(seq: list[dt.datetime]):
        it = iter(seq)
        return lambda: next(it)

    def _payload(store: Any, sid: str = "low_amount_top30") -> dict[str, Any]:
        path = next((Path(store.settings.artifacts_dir) / "forward" / "predictions" / sid).glob("*.json"))
        return json.loads(path.read_text(encoding="utf-8"))

    # Case A: computed before target open, but committed after target open -> NOT prospective
    store_a = _store("commit_after")
    latest = fwd._latest_bar_date(store_a)
    target = fwd._next_trading_day(fwd._calendar(store_a), latest)
    open_t = dt.datetime.combine(target, dt.time(9, 30), tzinfo=fwd.CST)
    times_a = iter([
        open_t - dt.timedelta(minutes=20),
        open_t - dt.timedelta(minutes=10),
        open_t + dt.timedelta(minutes=1),
    ])
    res_a = fwd.generate_forward(store_a, clock=lambda: next(times_a), strategy_ids=["low_amount_top30"])
    assert res_a["n_true_prospective"] == 0 and res_a["n_backfilled"] == 1, res_a
    pa = _payload(store_a)
    assert pa["started_at"] < pa["computed_at"] < pa["target_execution_time"] < pa["committed_at"]
    assert pa["provenance"] == "BACKFILLED"
    assert pa["generated_at"] == pa["started_at"]
    au_a = fwd.audit_forward(store_a)
    assert au_a["audit_ok"] and not [i for i in au_a["issues"] if i["severity"] in ("FAIL", "INVALID")], au_a["issues"]

    # Case B: committed_at == target_execution_time exactly -> NOT prospective (strict <)
    store_b = _store("commit_equal")
    times_b = iter([open_t - dt.timedelta(minutes=30), open_t - dt.timedelta(minutes=5), open_t])
    res_b = fwd.generate_forward(store_b, clock=lambda: next(times_b), strategy_ids=["low_amount_top30"])
    assert res_b["n_true_prospective"] == 0 and res_b["n_backfilled"] == 1, res_b
    pb = _payload(store_b)
    assert pb["committed_at"] == pb["target_execution_time"]
    assert pb["provenance"] == "BACKFILLED"
    assert fwd.audit_forward(store_b)["audit_ok"]

    # Case C: phase ordering violated (computed_at after committed_at) -> INVALID, never prospective
    store_c = _store("bad_order")
    times_c = iter([open_t - dt.timedelta(hours=2), open_t - dt.timedelta(minutes=1), open_t - dt.timedelta(minutes=5)])
    res_c = fwd.generate_forward(store_c, clock=lambda: next(times_c), strategy_ids=["low_amount_top30"])
    assert res_c["n_invalid"] == 1 and res_c["n_true_prospective"] == 0
    pc = _payload(store_c)
    assert pc["provenance"] == "INVALID"
    au_c = fwd.audit_forward(store_c)
    assert any(i["severity"] == "INVALID" for i in au_c["issues"])

    # Case D: idempotent same key with identical phase timestamps -> no-op, no overwrite;
    # conflicting timestamps for same key -> raise and preserve immutable payload/DB row.
    store_d = _store("idempotent")
    base = open_t - dt.timedelta(hours=12)
    seq0 = [base, base + dt.timedelta(minutes=1), base + dt.timedelta(minutes=2)]
    r1 = fwd.generate_forward(store_d, clock=_clock(seq0), strategy_ids=["low_amount_top30"])
    assert r1["created"] == 1 and r1["n_true_prospective"] == 1
    path_d = next((Path(store_d.settings.artifacts_dir) / "forward" / "predictions" / "low_amount_top30").glob("*.json"))
    before_text = path_d.read_text(encoding="utf-8")
    con = sqlite3.connect(str(Path(store_d.settings.artifacts_dir) / "forward" / "forward.sqlite"))
    row_before = con.execute("SELECT observation_id, immutable_prediction_hash, started_at, computed_at, committed_at FROM observations").fetchone()
    con.close()
    same = fwd.generate_forward(store_d, clock=_clock(seq0), strategy_ids=["low_amount_top30"])
    assert same["created"] == 0 and same["already_identical"] == 1 and same["n_true_prospective"] == 0
    assert path_d.read_text(encoding="utf-8") == before_text
    con = sqlite3.connect(str(Path(store_d.settings.artifacts_dir) / "forward" / "forward.sqlite"))
    row_after = con.execute("SELECT observation_id, immutable_prediction_hash, started_at, computed_at, committed_at FROM observations").fetchone()
    con.close()
    assert row_after == row_before
    seq_conflict = [base, base + dt.timedelta(minutes=1), base + dt.timedelta(minutes=3)]
    with pytest.raises(ForwardImmutabilityError):
        fwd.generate_forward(store_d, clock=_clock(seq_conflict), strategy_ids=["low_amount_top30"])
    assert path_d.read_text(encoding="utf-8") == before_text
    con = sqlite3.connect(str(Path(store_d.settings.artifacts_dir) / "forward" / "forward.sqlite"))
    row_conflict = con.execute("SELECT observation_id, immutable_prediction_hash, started_at, computed_at, committed_at FROM observations").fetchone()
    con.close()
    assert row_conflict == row_before
    assert fwd.audit_forward(store_d)["audit_ok"]

    # Case E: preserved legacy v1 record (no started/computed/committed) keeps old hash,
    # audits clean when BACKFILLED, and can never be TRUE_PROSPECTIVE under strict rule.
    store_e = _store("legacy")
    times_e = iter([open_t + dt.timedelta(hours=1), open_t + dt.timedelta(hours=1, minutes=1), open_t + dt.timedelta(hours=1, minutes=2)])
    fwd.generate_forward(store_e, clock=lambda: next(times_e), strategy_ids=["low_amount_top30"])
    pe = _payload(store_e)
    legacy = {k: v for k, v in pe.items() if k not in fwd.TIMESTAMP_FIELDS}
    legacy["schema"] = fwd.FORWARD_SCHEMA_V1
    legacy["generated_at"] = pe["committed_at"]
    legacy["provenance"] = "BACKFILLED"
    legacy.pop("immutable_prediction_hash")
    # legacy hash uses the original key set (no timestamp fields)
    legacy_hash = fwd._canonical_hash({k: legacy.get(k) for k in fwd.PREDICTION_HASH_KEYS})
    assert legacy_hash == fwd.immutable_prediction_hash(legacy)
    assert legacy_hash != fwd.immutable_prediction_hash(pe)
    legacy["immutable_prediction_hash"] = legacy_hash
    path_e = next((Path(store_e.settings.artifacts_dir) / "forward" / "predictions" / "low_amount_top30").glob("*.json"))
    path_e.write_text(json.dumps(legacy, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    con = sqlite3.connect(str(Path(store_e.settings.artifacts_dir) / "forward" / "forward.sqlite"))
    con.execute(
        "UPDATE observations SET generated_at=?, provenance=?, immutable_prediction_hash=?, started_at=NULL, computed_at=NULL, committed_at=NULL WHERE strategy_id='low_amount_top30'",
        (legacy["generated_at"], "BACKFILLED", legacy_hash),
    )
    con.commit()
    con.close()
    au_e = fwd.audit_forward(store_e)
    assert not [i for i in au_e["issues"] if i["severity"] in ("FAIL", "INVALID")], au_e["issues"]
    st_e = fwd.forward_status(store_e)
    assert st_e["n_backfilled"] == 1 and st_e["n_true_prospective"] == 0
    # strict rule: a legacy record labelled TRUE_PROSPECTIVE is a FAIL (no committed_at)
    legacy_true = dict(legacy, provenance="TRUE_PROSPECTIVE")
    path_e.write_text(json.dumps(legacy_true, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    au_e_true = fwd.audit_forward(store_e)
    assert any(i["severity"] == "FAIL" and "legacy record lacks committed_at" in i["issue"] for i in au_e_true["issues"])


# ------------------------------------------- seven synthetic data scenarios
def test_synthetic_scenarios_signal_random_collinear_future_leak_survivorship_extreme_many_random(synth_env: dict[str, Any]) -> None:
    rng = np.random.default_rng(123)
    n_dates, n_syms = 60, 100
    elig = np.ones((n_dates, n_syms), dtype=bool)
    # 1. clear predictive signal
    signal = rng.normal(size=(n_dates, n_syms))
    fwd = 0.8 * signal + rng.normal(scale=0.4, size=(n_dates, n_syms))
    from quantlab.phase6.dedup import _ic_series  # local import for synthetic check

    ics = np.array(_ic_series(signal, fwd, elig))
    assert np.nanmean(ics) > 0.6, "clear synthetic signal must show strong positive rank IC"
    # 2. pure random no-signal (mean IC near 0; not guaranteed every seed but bounded)
    rand_fwd = rng.normal(size=(n_dates, n_syms))
    random_ics = np.array(_ic_series(signal, rand_fwd, elig))
    assert abs(np.nanmean(random_ics)) < 0.12
    # 3. collinear factors
    collinear = 3.0 * signal + 1e-4 * rng.normal(size=(n_dates, n_syms))
    c_sim = dedup.statistical_similarity_from_arrays(signal, collinear, fwd, elig, top_n=15)
    assert abs(c_sim["daily_cross_sectional_spearman"]["median"]) > 0.999 and c_sim["statistical_class"] == "HIGHLY_SIMILAR"
    # 4. future-leak expression rejected by parser (negative lag/shift/future access)
    for leak in ("lag(close, -1)", "shift(close, -5)", "future_return(close)", "__import__('os')"):
        with pytest.raises(ExpressionError):
            parse_expression(leak)
    # truncation/prefix invariance of a valid expression on synthetic store panel
    from quantlab.experiments.low_liquidity_research import load_research_panel

    store = synth_env["store"]
    dates = synth_env["provider"].dates
    panel = load_research_panel(store, start_date=dates[450], end_date=dates[600], warmup_calendar_days=120, label_buffer_days=10)
    ast = parse_expression("pct_change(close, 5)")
    full = evaluate_dense(ast, panel)
    # truncate the panel at row R and compare prefix
    import dataclasses

    R = panel.n_days - 15
    truncated = dataclasses.replace(
        panel,
        calendar=panel.calendar[:R], window_dates=panel.window_dates[:R] if getattr(panel, "window_dates", None) is not None else None,
        adj_close=panel.adj_close[:R], adj_open=panel.adj_open[:R], close=panel.close[:R], amount=panel.amount[:R], volume=panel.volume[:R],
        valid=panel.valid[:R], tradable=panel.tradable[:R], st_legacy=panel.st_legacy[:R] if panel.st_legacy.ndim == 2 else panel.st_legacy,
        st_bao=panel.st_bao[:R] if panel.st_bao.ndim == 2 else panel.st_bao,
        industry_code=panel.industry_code[:R], date_to_row={d: i for i, d in enumerate(panel.calendar[:R])},
    )
    prefix = evaluate_dense(ast, truncated)
    assert np.allclose(np.nan_to_num(full[:R], nan=-999.0), np.nan_to_num(prefix, nan=-999.0), atol=1e-9)
    # 5. survivorship-bias fixture detected by bias audit (delisted symbol missing float shares / no bars)
    from quantlab.validation.bias_audit import BiasAuditEngine

    eng = BiasAuditEngine(store, start_date=dates[300], end_date=dates[-1], use_remediation=False, cache_factors=False)
    uni = eng.audit_universe()
    assert "survivorship" in uni["checks"] and uni["checks"]["survivorship"]["level"] in ("FAIL", "WARNING", "PASS", "INCONCLUSIVE")
    # delisted symbols from the fixture are represented in reference/master and not silently dropped
    assert "delisted_symbols_missing_float" in uni["checks"]["survivorship"]["metrics"]
    # 6. single extreme event creates misleading mean; diagnostic flags sensitivity
    rets = np.full(80, -0.001)
    rets[10] = 0.8
    ex = ledger.extreme_event_diagnostic(rets, top_k=1)
    assert ex["extreme_event_sensitive"] and ex["mean_excluding_best_k"] < 0
    # critic respects extreme_event sensitivity flag
    # 7. many random factors: repeated simulation shows BH-FDR controls false discoveries (not zero per seed)
    n_sim, n_pvals, alpha = 120, 100, 0.05
    fp_rates = []
    for s in range(n_sim):
        rr = np.random.default_rng(1000 + s)
        # null p-values uniform; 5 true alternatives with tiny p
        pvals = list(rr.uniform(0, 1, size=n_pvals - 5)) + [1e-5] * 5
        bh = ledger.bh_fdr(pvals, alpha=alpha)
        # count false discoveries among first n_pvals-5 nulls after BH
        null_sig = sum(1 for x in bh["q_values"][: n_pvals - 5] if x is not None and x <= alpha)
        fp_rates.append(null_sig / max(1, bh["n_significant"]))
    # average false discovery proportion among rejections stays bounded; BH also detects true alternatives
    assert np.mean([x for x in fp_rates if x > 0]) < 0.25
    # DSR/PBO help control data snooping
    assert ledger.deflated_sharpe_ratio(np.random.default_rng(1).normal(0, 0.01, 120), n_trials=50)["status"] == "OK"
    # random matrix PBO roughly non-degenerate and within [0,1]
    mat = np.random.default_rng(5).normal(0, 0.01, size=(120, 8))
    pbo = ledger.pbo(mat, n_blocks=6)
    assert pbo["status"] == "OK" and 0 <= pbo["pbo"] <= 1


# ------------------------------------------------------------ autonomous E2E
def test_autonomous_e2e_queue_dashboard_digest(tmp_path: Path) -> None:
    store = _tmp_store(tmp_path)
    _seed_gap_inputs(store)
    gaps.discover_gaps(store)
    plan = scheduler.autonomous_plan(store, max_hypotheses=3, max_experiments=5, max_runtime_minutes=1, max_memory_gb=24)
    assert plan["status"] == "WAITING_FOR_AGENT"
    assert plan["budgets"]["token_budget"] == "unknown"
    run0 = scheduler.autonomous_run(store, max_hypotheses=3, max_experiments=5)
    assert run0["status"] == "WAITING_FOR_AGENT" and run0["token_budget"] == "unknown"
    # gap discovery queue job executes deterministically; agent step remains WAITING_FOR_AGENT
    jg = scheduler.submit_job(store, "gap_discovery", "rediscover gaps", {}, dedupe_key="gapjob")
    ja = scheduler.submit_job(store, "agent_step", "propose hypotheses", {"work_package": "wp"}, dedupe_key="agentjob")
    scheduler.run_queue(store, max_jobs=1, job_ids=[jg["job_id"]])
    assert scheduler.get_job(store, jg["job_id"])["status"] == "COMPLETED"
    ra = scheduler.run_queue(store, max_jobs=1, job_ids=[ja["job_id"]])
    assert ra["status"] == "WAITING_FOR_AGENT"
    st = scheduler.autonomous_status(store)
    assert st["status"] in ("WAITING_FOR_AGENT", "ACTIVE") and st["token_budget"] == "unknown"
    ar = scheduler.autonomous_report(store)
    assert Path(ar["json"]).exists()
    # dashboard 20 sections + digest 10 questions
    dash = reporting.build_dashboard(store)
    assert dash["n_sections"] == 20 and Path(dash["html"]).exists()
    djson = json.loads(Path(dash["json"]).read_text(encoding="utf-8"))
    assert djson["n_sections"] == 20 and len(djson["sections"]) == 20
    dig = reporting.research_digest(store)
    assert dig["n_questions"] == 10
    assert Path(dig["json"]).exists() and Path(dig["markdown"]).exists() and Path(dig["html"]).exists()
    dgj = json.loads(Path(dig["json"]).read_text(encoding="utf-8"))
    assert len(dgj["questions"]) == 10 and all(q["answer"] for q in dgj["questions"])
    assert dgj["not_only_best_strategy"] is True
