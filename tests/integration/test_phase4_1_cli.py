"""Phase 4.1 generic engine CLI contract tests (synthetic TEST DATA only, offline)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.phase41_helpers import mutation_spec, seed_mutation_store

runner = CliRunner()


def _cli(data_dir: Path, art_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), "--artifacts-dir", str(art_dir), *args])


@pytest.fixture
def seeded_cli(tmp_path: Path):
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    provider = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = dv
    cfg = tmp_path / "mutation_v2.yaml"
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return data_dir, art_dir, cfg, dv


def test_cli_v2_validate_compile_explain_and_operator_discovery(seeded_cli):
    data_dir, art_dir, cfg, dv = seeded_cli
    val = _cli(data_dir, art_dir, "research", "validate", "--config", str(cfg), "--json")
    assert val.exit_code == 0, val.output
    pv = json.loads(val.output)
    assert pv["success"] is True and pv["valid"] is True
    assert pv["metrics"]["apiVersion"] == "quantlab/v2"
    assert pv["metrics"]["n_nodes"] >= 10
    assert pv["parameter_bindings"]
    comp = _cli(data_dir, art_dir, "research", "compile", "--config", str(cfg), "--json")
    assert comp.exit_code == 0, comp.output
    pc = json.loads(comp.output)
    assert pc["plan_hash"] == pv["metrics"]["plan_hash"]
    assert {"stages", "nodes", "order", "experiment_plan", "parameter_bindings"} <= set(pc["plan"])
    ex = _cli(data_dir, art_dir, "research", "explain", "--config", str(cfg), "--json")
    assert ex.exit_code == 0, ex.output
    pe = json.loads(ex.output)
    assert "Compiler stages" in pe["explanation"] and "spec.portfolio.top_n" in pe["explanation"]
    # operator registry CLI
    ol = _cli(data_dir, art_dir, "operator", "list", "--json")
    assert ol.exit_code == 0
    ops_list = json.loads(ol.output)["operators"]
    assert any(o["name"] == "rolling_std" and o["available"] for o in ops_list)
    assert any(o["name"] == "lightgbm" and not o["available"] for o in ops_list)
    od = _cli(data_dir, art_dir, "operator", "describe", "neutralize", "--json")
    assert od.exit_code == 0 and json.loads(od.output)["operator"]["available"] is True
    os_ = _cli(data_dir, art_dir, "operator", "search", "matched", "--json")
    assert os_.exit_code == 0 and json.loads(os_.output)["metrics"]["count"] >= 1
    oe = _cli(data_dir, art_dir, "operator", "examples", "rolling_std", "--json")
    assert oe.exit_code == 0 and json.loads(oe.output)["examples"]
    cap = _cli(data_dir, art_dir, "capabilities", "--json")
    assert cap.exit_code == 0
    pcaps = json.loads(cap.output)
    assert pcaps["metrics"]["n_operators"] >= 105
    assert pcaps["metrics"]["n_unavailable"] > 0 and pcaps["unavailable_operators"]
    assert "theoretical_equal_weight" in pcaps["supported_benchmarks"]
    assert pcaps["data_gaps"]
    examples = _cli(data_dir, art_dir, "research", "examples", "--json")
    assert examples.exit_code == 0
    # invalid v2 spec returns clean JSON error with UNSUPPORTED_CAPABILITY
    bad = yaml.safe_load(cfg.read_text())
    bad["spec"]["benchmarks"] = ["not_a_benchmark"]
    bad_cfg = cfg.parent / "bad_v2.yaml"
    bad_cfg.write_text(yaml.safe_dump(bad, sort_keys=False), encoding="utf-8")
    r = _cli(data_dir, art_dir, "research", "validate", "--config", str(bad_cfg), "--json")
    assert r.exit_code == 1
    err = json.loads(r.output)
    assert err["success"] is False and err["errors"][0]["code"] == "UNSUPPORTED_CAPABILITY"
    # unsupported weighting fails compile with UNSUPPORTED_CAPABILITY
    bad2 = yaml.safe_load(cfg.read_text())
    bad2["spec"]["portfolio"]["weighting"] = "risk_parity"
    bad2_cfg = cfg.parent / "bad_v2_weighting.yaml"
    bad2_cfg.write_text(yaml.safe_dump(bad2, sort_keys=False), encoding="utf-8")
    r2 = _cli(data_dir, art_dir, "research", "compile", "--config", str(bad2_cfg), "--json")
    assert r2.exit_code == 1
    assert json.loads(r2.output)["errors"][0]["code"] == "UNSUPPORTED_CAPABILITY"


def test_cli_v2_register_plan_run_status_report_reproduce_artifacts(seeded_cli):
    data_dir, art_dir, cfg, _ = seeded_cli
    reg = _cli(data_dir, art_dir, "research", "register", "--config", str(cfg), "--json")
    assert reg.exit_code == 0, reg.output
    pr = json.loads(reg.output)
    assert pr["registration"]["version"] == 1 and pr["registration"]["immutable"] is True
    rid = pr["registration"]["research_id"]
    plan = _cli(data_dir, art_dir, "research", "plan", "--id", rid, "--json")
    assert plan.exit_code == 0, plan.output
    pp = json.loads(plan.output)
    assert pp["plan_hash"] == pr["registration"]["plan_hash"]
    run = _cli(data_dir, art_dir, "research", "run", "--study-id", rid, "--json")
    assert run.exit_code == 0, run.output
    runj = json.loads(run.output)
    assert runj["success"] is True and runj["status"] == "COMPLETED"
    assert runj["metrics"]["n_experiments"] == 1
    st = _cli(data_dir, art_dir, "research", "status", "--id", rid, "--json")
    assert st.exit_code == 0
    stj = json.loads(st.output)
    assert stj["study"]["status"] == "COMPLETED"
    assert stj["study"]["latest_run"]["status"] == "COMPLETED"
    assert stj["study"]["report"]["html"] and Path(stj["study"]["report"]["html"]).exists()
    rep = _cli(data_dir, art_dir, "research", "report", "--id", rid, "--json")
    assert rep.exit_code == 0, rep.output
    assert json.loads(rep.output)["success"] is True
    repro = _cli(data_dir, art_dir, "research", "reproduce", "--id", rid, "--mode", "cache_verification", "--json")
    assert repro.exit_code == 0, repro.output
    rj = json.loads(repro.output)
    assert rj["metrics"]["classification"] == "IDENTICAL"
    assert rj["reproduce"]["nodes_computed"] == 0
    repro_full = _cli(data_dir, art_dir, "research", "reproduce", "--id", rid, "--mode", "full", "--json")
    assert repro_full.exit_code == 0, repro_full.output
    assert json.loads(repro_full.output)["metrics"]["classification"] == "IDENTICAL"
    repro_report = _cli(data_dir, art_dir, "research", "reproduce", "--id", rid, "--mode", "report", "--json")
    assert repro_report.exit_code == 0
    assert json.loads(repro_report.output)["metrics"]["classification"] == "IDENTICAL"
    # artifact lineage CLI
    al = _cli(data_dir, art_dir, "artifact", "list", "--json")
    assert al.exit_code == 0
    arts = json.loads(al.output)["artifacts_list"]
    assert any(a["kind"] == "feature_matrix" for a in arts)
    feat = next(a for a in arts if a["kind"] == "feature_matrix")
    ash = _cli(data_dir, art_dir, "artifact", "show", "--id", feat["artifact_id"], "--json")
    assert ash.exit_code == 0 and json.loads(ash.output)["verification"]["status"] == "OK"
    ali = _cli(data_dir, art_dir, "artifact", "lineage", "--id", feat["artifact_id"], "--json")
    assert ali.exit_code == 0 and json.loads(ali.output)["lineage"]["n_nodes"] >= 2
    aver = _cli(data_dir, art_dir, "artifact", "verify", "--json")
    assert aver.exit_code == 0 and json.loads(aver.output)["metrics"]["ok"] is True
    # run --config on already registered identical spec reuses cache and succeeds
    rc = _cli(data_dir, art_dir, "research", "run", "--config", str(cfg), "--json")
    assert rc.exit_code == 0, rc.output
    assert json.loads(rc.output)["success"] is True
    # list/show via V2 registry
    show = _cli(data_dir, art_dir, "research", "show", "--id", rid, "--json")
    assert show.exit_code == 0 and json.loads(show.output)["study"]["research_id"] == rid
