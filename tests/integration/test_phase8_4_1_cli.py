"""Phase 8.4.1 CLI integration tests (synthetic TEST DATA only, offline)."""

from __future__ import annotations

import json
import shlex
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


@pytest.fixture(scope="module")
def lab_cli(tmp_path_factory):
    base = tmp_path_factory.mktemp("labcli")
    data_dir, art_dir = base / "data", base / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    provider = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    spec = mutation_spec(provider)
    spec["spec"]["data"]["version"] = dv
    cfg = base / "mutation_v2.yaml"
    cfg.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    return {"data_dir": data_dir, "art_dir": art_dir, "store": store, "provider": provider, "dv": dv, "cfg": cfg, "base": base}


@pytest.fixture(scope="module")
def lab_study(lab_cli):
    """Self-contained mini study fixture for tests that need a completed study."""
    d, a, provider = lab_cli["data_dir"], lab_cli["art_dir"], lab_cli["provider"]
    rid = "cli_fixture_study"
    start, end = provider.dates[300].isoformat(), provider.dates[-1].isoformat()
    res = _cli(
        d, a, "lab", "backtest", "run", "--expression", "rolling_std(daily_return, 5)",
        "--research-id", rid, "--start", start, "--end", end, "--top-n", "5",
        "--benchmarks", "theoretical_equal_weight", "--min-listing-days", "100",
        "--warmup-days", "400", "--no-attribution", "--json",
    )
    assert res.exit_code == 0, res.output
    return rid


def _parse(res):
    try:
        return json.loads(res.output)
    except Exception as exc:  # pragma: no cover
        raise AssertionError(f"non-JSON output (exit={res.exit_code}): {res.output[:1000]}") from exc


def test_cli_discovery_data_and_doctor_envelopes(lab_cli):
    d, a = lab_cli["data_dir"], lab_cli["art_dir"]
    doc = _cli(d, a, "doctor", "--json")
    assert doc.exit_code == 0, doc.output
    p = _parse(doc)
    assert {"status", "run_id", "data_version", "metrics", "warnings", "artifacts", "next_actions", "checks"} <= set(p)
    assert p["success"] is True and p["status"] == "ok" and p["data_version"] == lab_cli["dv"]
    caps = _cli(d, a, "capabilities", "--json")
    assert caps.exit_code == 0
    pcaps = _parse(caps)
    assert "agent_native_research" in pcaps and pcaps["agent_native_research"]["entry_skill"] == "skills/quantlab/SKILL.md"
    cat = _cli(d, a, "data", "catalog", "--json")
    assert cat.exit_code == 0, cat.output
    pc = _parse(cat)
    assert {"status", "run_id", "data_version", "metrics", "warnings", "artifacts", "next_actions", "catalog"} <= set(pc)
    assert pc["data_version"] == lab_cli["dv"]
    dep = _cli(d, a, "data", "describe", "--dataset", "stock_bars", "--json")
    assert dep.exit_code == 0, dep.output
    pd = _parse(dep)
    assert pd["dataset"]["schema"]["primary_key"] == ["symbol", "date"]
    assert pd["dataset"]["coverage"]["rows"] == len(lab_cli["provider"].symbols) * len(lab_cli["provider"].dates)
    q = _cli(d, a, "data", "quality", "--json")
    assert q.exit_code == 0, q.output
    pq = _parse(q)
    assert pq["data_version"] == lab_cli["dv"] and "quality" in pq
    bad = _cli(d, a, "data", "describe", "--dataset", "nope", "--json")
    assert bad.exit_code == 1
    pb = _parse(bad)
    assert pb["success"] is False and pb["errors"][0]["code"] == "E_INVALID_INPUT"
    tools = _cli(d, a, "tools", "list", "--json")
    names = {t["name"] for t in _parse(tools)["tools"]}
    assert {"quantlab.doctor", "quantlab.factor_evaluate", "quantlab.lab_backtest_run"} <= names
    assert "benchmark_parameters" in pcaps and "neutralization_controls" in pcaps and "operator_names" in pcaps
    assert "every_n" in pcaps["rebalance_frequencies"]
    assert "csi500" in pcaps["benchmark_parameters"]
    helpout = _cli(d, a, "lab", "backtest", "run", "--help")
    assert helpout.exit_code == 0 and "Example:" in helpout.output
    helpq = _cli(d, a, "lab", "quality", "audit", "--help")
    assert helpq.exit_code == 0 and "Example:" in helpq.output
    od = _cli(d, a, "operator", "describe", "csi500", "--json")
    assert od.exit_code == 0, od.output
    pod = _parse(od)
    assert pod["benchmark"]["kind"] == "benchmark" and pod["benchmark"]["available"] is True
    od2 = _cli(d, a, "operator", "describe", "not_a_real_operator", "--json")
    assert od2.exit_code == 1
    pod2 = _parse(od2)
    assert pod2["success"] is False and pod2["next_actions"]


def test_cli_factor_commands_envelopes_and_lookahead(lab_cli):
    d, a, provider = lab_cli["data_dir"], lab_cli["art_dir"], lab_cli["provider"]
    start, end = provider.dates[300].isoformat(), provider.dates[-1].isoformat()
    ev = _cli(
        d, a, "factor", "evaluate", "--expression", "rolling_std(daily_return, 5)",
        "--start", start, "--end", end, "--horizon", "5", "--decay-horizons", "5",
        "--min-names", "10", "--check-lookahead", "--json",
    )
    assert ev.exit_code == 0, ev.output
    p = _parse(ev)
    assert p["success"] is True and p["data_version"] == lab_cli["dv"]
    assert p["metrics"]["lookahead_passed"] is True
    assert p["run_id"] and p["factor"]["expression_hash"]
    neu = _cli(
        d, a, "factor", "neutralize", "--expression", "rolling_std(daily_return, 5)",
        "--controls", "industry,liquidity", "--start", start, "--end", end,
        "--min-names", "10", "--json",
    )
    assert neu.exit_code == 0, neu.output
    pn = _parse(neu)
    assert pn["factor"]["neutralized_expression"].startswith("neutralize(")
    assert pn["metrics"]["mean_rank_ic"] is not None
    corr_out = lab_cli["base"] / "corr_out.json"
    corr = _cli(
        d, a, "factor", "correlate", "--expressions", "rolling_std(daily_return, 5);rolling_std(daily_return, 20)",
        "--start", start, "--end", end, "--min-names", "10", "--output", str(corr_out), "--json",
    )
    assert corr.exit_code == 0, corr.output
    pc = _parse(corr)
    assert pc["correlation"]["correlation_matrix"]["expr_1"]["expr_2"]["rank"]["mean"] is not None
    assert corr_out.exists() and json.loads(corr_out.read_text())["correlation_matrix"]["expr_1"]["expr_2"]["rank"]["mean"] is not None
    neu_out = lab_cli["base"] / "neu_out.json"
    neu2 = _cli(
        d, a, "factor", "neutralize", "--expression", "rolling_std(daily_return, 5)",
        "--controls", "industry,liquidity", "--start", start, "--end", end,
        "--min-names", "10", "--output", str(neu_out), "--json",
    )
    assert neu2.exit_code == 0, neu2.output
    assert neu_out.exists() and json.loads(neu_out.read_text())["neutralized_expression"].startswith("neutralize(")
    bad = _cli(d, a, "factor", "evaluate", "--expression", "bogus(close, 5)", "--start", start, "--end", end, "--json")
    assert bad.exit_code == 1
    pbad = _parse(bad)
    assert pbad["success"] is False and pbad["next_actions"] and any("capabilities" in x for x in pbad["next_actions"])


def test_cli_lab_backtest_experiment_report_quality_flow(lab_cli):
    d, a, provider = lab_cli["data_dir"], lab_cli["art_dir"], lab_cli["provider"]
    start, end = provider.dates[300].isoformat(), provider.dates[-1].isoformat()
    rid = "cli_lab_low_vol_test"
    run = _cli(
        d, a, "lab", "backtest", "run",
        "--expression", "rolling_std(daily_return, 20)",
        "--research-id", rid,
        "--question", "Synthetic TEST DATA smoke question?",
        "--hypothesis", "H1 synthetic volatility relation (TEST DATA only)",
        "--start", start, "--end", end, "--top-n", "5",
        "--benchmarks", "theoretical_equal_weight",
        "--neutralize", "industry",
        "--min-listing-days", "100", "--warmup-days", "400",
        "--no-attribution", "--json",
    )
    assert run.exit_code == 0, run.output
    pr = _parse(run)
    assert {"status", "run_id", "data_version", "metrics", "warnings", "artifacts", "next_actions"} <= set(pr)
    assert pr["success"] is True and pr["status"] == "COMPLETED"
    assert pr["run_id"] == rid and pr["data_version"] == lab_cli["dv"]
    assert pr["metrics"]["n_experiments"] == 1 and pr["metrics"]["ingested_experiments"] == 1
    ws = a / "research" / rid
    for sub in ("manifest.json", "hypothesis.md", "configs", "runs", "metrics", "reports", "logs", "experiments"):
        assert (ws / sub).exists()
    # study artifacts live under existing phase4_1 output dir; workspace has exact spec copy
    spec_copy = yaml.safe_load((ws / "configs" / "spec_v2.yaml").read_text(encoding="utf-8"))
    assert spec_copy["apiVersion"] == "quantlab/v2" and spec_copy["spec"]["data"]["version"] == lab_cli["dv"]
    assert Path(pr["artifacts"]["report_json"]).exists()

    st = _parse(_cli(d, a, "lab", "backtest", "status", "--id", rid, "--json"))
    assert st["study"]["status"] == "COMPLETED"
    results_out = lab_cli["base"] / "results_out.json"
    res = _parse(_cli(d, a, "lab", "backtest", "results", "--id", rid, "--output", str(results_out), "--json"))
    assert res["metrics"]["cumulative_return"] is not None
    assert results_out.exists() and json.loads(results_out.read_text())["success"] is True
    assert len(res["results"]["experiments"]) == 1
    assert res["results"]["benchmarks"]["theoretical_equal_weight"]["cumulative_return"] is not None
    cost_row = res["results"]["trading_cost"]["baseline"]
    assert cost_row["total_costs"] is not None and cost_row["total_commission"] is not None
    assert cost_row["total_stamp_duty"] is not None and cost_row["total_slippage_cost"] is not None
    assert cost_row["commission"] == cost_row["total_commission"]
    assert res["results"]["trading_cost_policy"] and "never zero-filled" in res["results"]["trading_cost_policy"]
    exp_detail = _parse(_cli(d, a, "lab", "backtest", "results", "--id", rid, "--experiment", "baseline", "--json"))
    assert exp_detail["data_version"] == lab_cli["dv"] and exp_detail["results"]["data_version"] == lab_cli["dv"]
    assert exp_detail["results"]["experiment"]["metrics"]["total_commission"] is not None
    assert exp_detail["results"]["experiment"]["trading_cost"]["components_available"] is True
    exp_id = next(e["experiment_id"] for e in _parse(_cli(d, a, "lab", "experiment", "list", "--research-id", rid, "--json"))["experiments"])
    shown = _parse(_cli(d, a, "lab", "experiment", "show", exp_id, "--json"))
    assert shown["experiment"]["run_manifest"] is not None
    assert shown["experiment"]["artifact_status"][0]["exists"] is True
    rep = _parse(_cli(d, a, "lab", "experiment", "reproduce", exp_id, "--json"))
    assert rep["reproduce"]["classification"] in ("IDENTICAL", "NUMERICALLY_EQUIVALENT")
    # reproduction evidence is ingested by quality validate/audit (no more INCONCLUSIVE)
    aud_after_repro = _parse(_cli(d, a, "lab", "quality", "audit", "--id", rid, "--json"))
    repro_finding = next(f for f in aud_after_repro["audit"]["findings"] if f["check_id"] == "reproducibility")
    assert repro_finding["status"] == "PASS", repro_finding
    assert repro_finding["evidence"]["classification"] in ("IDENTICAL", "NUMERICALLY_EQUIVALENT")
    val_after_repro = _parse(_cli(d, a, "lab", "quality", "validate", "--id", rid, "--json"))
    rc = next(c for c in val_after_repro["validation"]["checks"] if c["check_id"] == "reproduction_evidence")
    assert rc["status"] == "PASS"

    insp = _parse(_cli(d, a, "lab", "report", "inspect", "--id", rid, "--json"))
    assert insp["report"]["research_stage"] == "EXPLORATORY" and insp["report"]["quality_gate"]["status"] in ("PASS", "WARN", "FAIL")
    sec = _parse(_cli(d, a, "lab", "report", "inspect", "--id", rid, "--section", "conclusion", "--json"))
    assert sec["report"]["section"] == "conclusion" and sec["report"]["value"]
    exp = _parse(_cli(d, a, "lab", "report", "export", "--id", rid, "--format", "all", "--json"))
    for fmt in ("markdown", "html", "json"):
        assert Path(exp["artifacts"][fmt]).exists()
    gen = _cli(d, a, "lab", "report", "generate", "--id", rid, "--json")
    assert gen.exit_code == 0 and _parse(gen)["success"] is True

    val = _parse(_cli(d, a, "lab", "quality", "validate", "--id", rid, "--json"))
    assert val["success"] is True and val["validation"]["valid"] is True
    aud = _parse(_cli(d, a, "lab", "quality", "audit", "--id", rid, "--json"))
    findings = {f["check_id"]: f["status"] for f in aud["audit"]["findings"]}
    assert findings["look_ahead"] == "PASS" and findings["data_version"] == "PASS"
    assert findings["forward_tuning"] == "PASS" and findings["synthetic_as_real"] == "PASS"
    assert findings["survivorship"] in ("FAIL", "WARN")  # data gap stays honestly reported (typically FAIL)
    bias = _parse(_cli(d, a, "lab", "quality", "bias-check", "--id", rid, "--json"))
    assert bias["audit"]["findings"]

    # experiment create/fail/list/show/compare + failure recovery
    payload_file = lab_cli["base"] / "exp_payload.json"
    payload_file.write_text(json.dumps({
        "factor_definition": "rolling_std(daily_return, 20)", "strategy_parameters": {"top_n": 10},
        "transaction_cost_model": {"slippage_bps": 5}, "benchmark": ["theoretical_equal_weight"],
        "metrics": {"cumulative_return": 0.12, "sharpe": 0.6}, "conclusion": "synthetic test record",
    }), encoding="utf-8")
    cr = _parse(_cli(d, a, "lab", "experiment", "create", "--research-id", rid, "--experiment-id", "cli_variant_1", "--name", "variant1", "--payload-file", str(payload_file), "--json"))
    assert cr["experiment"]["experiment_id"] == "cli_variant_1" and cr["success"] is True
    assert cr["experiment"]["metrics"] == {"cumulative_return": 0.12, "sharpe": 0.6}
    assert cr["experiment"]["conclusion"] == "synthetic test record"
    cmp = _parse(_cli(d, a, "lab", "experiment", "compare", exp_id, "cli_variant_1", "--json"))
    assert "strategy_parameters" in cmp["comparison"]["different_fields"]
    assert "cumulative_return" in cmp["comparison"]["metric_diffs"]
    fail = _parse(_cli(d, a, "lab", "experiment", "fail", "--research-id", rid, "--name", "failed_attempt", "--error", "simulated failure", "--json"))
    failed_id = fail["experiment"]["experiment_id"]
    fl = _parse(_cli(d, a, "lab", "experiment", "list", "--research-id", rid, "--status", "FAILED", "--json"))
    assert [e["experiment_id"] for e in fl["experiments"]] == [failed_id]

    # failed backtest run (bad data version) exits non-zero and records a FAILED experiment
    bad_spec = yaml.safe_load(lab_cli["cfg"].read_text(encoding="utf-8"))
    bad_spec["metadata"]["id"] = "cli_bad_version_test"
    bad_spec["spec"]["data"]["version"] = "dv_does_not_exist"
    bad_cfg = lab_cli["base"] / "bad_version.yaml"
    bad_cfg.write_text(yaml.safe_dump(bad_spec, sort_keys=False), encoding="utf-8")
    bad_run = _cli(d, a, "lab", "backtest", "run", "--config", str(bad_cfg), "--json")
    assert bad_run.exit_code == 1
    pb = _parse(bad_run)
    assert pb["success"] is False
    failed_list = _parse(_cli(d, a, "lab", "experiment", "list", "--research-id", "cli_bad_version_test", "--status", "FAILED", "--json"))
    assert failed_list["metrics"]["count"] >= 1

    # compare two studies (run second valid study)
    rid2 = "cli_lab_second_test"
    run2 = _cli(
        d, a, "lab", "backtest", "run", "--expression", "rolling_std(daily_return, 5)",
        "--research-id", rid2, "--start", start, "--end", end, "--top-n", "5",
        "--rebalance", "every_n", "--rebalance-every-n", "5",
        "--benchmarks", "theoretical_equal_weight", "--min-listing-days", "100",
        "--warmup-days", "400", "--no-attribution", "--json",
    )
    assert run2.exit_code == 0, run2.output
    scmp = _parse(_cli(d, a, "lab", "backtest", "compare", rid, rid2, "--json"))
    assert scmp["comparison"]["different_fields"]
    assert scmp["comparison"]["same_data_version"] is True


def test_skill_router_and_documented_examples_exist_and_run(lab_cli):
    root = Path(__file__).resolve().parents[2]
    skill_dir = root / "skills" / "quantlab"
    router = skill_dir / "SKILL.md"
    assert router.exists()
    refs = sorted((skill_dir / "references").glob("*.md"))
    names = {p.name for p in refs}
    assert {"data-discovery.md", "factor-research.md", "backtesting.md", "experiment-management.md", "research-validation.md", "research-report.md"} <= names
    text = router.read_text(encoding="utf-8") + "\n" + "\n".join(p.read_text(encoding="utf-8") for p in refs)
    assert "quantlab doctor --json" in text
    assert "lab backtest run" in text and "lab quality audit" in text and "factor evaluate" in text
    # execute the documented smoke commands that read / write synthetic data only
    d, a = lab_cli["data_dir"], lab_cli["art_dir"]
    smoke = [
        "uv run quantlab doctor --json",
        "uv run quantlab capabilities --json",
        "uv run quantlab data catalog --json",
        "uv run quantlab data describe --dataset stock_bars --json",
        "uv run quantlab data quality --json",
        "uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' --start 2016-01-01 --end 2025-12-31 --json",
        "uv run quantlab lab experiment list --json",
        "uv run quantlab tools list --json",
    ]
    for cmd in smoke:
        assert cmd in text, f"documented example missing from skills: {cmd}"
        args = shlex.split(cmd)
        assert args[:2] == ["uv", "run"]
        args = args[3:]  # strip `uv run quantlab`
        if "factor evaluate" in cmd:
            # lightweight synthetic window for the execution test
            provider = lab_cli["provider"]
            args = [
                "factor", "evaluate", "--expression", "rolling_std(daily_return, 20)",
                "--start", provider.dates[300].isoformat(), "--end", provider.dates[-1].isoformat(),
                "--min-names", "10", "--decay-horizons", "5", "--json",
            ]
        res = _cli(d, a, *args)
        assert res.exit_code == 0, f"documented example failed: {cmd}\n{res.output[:1000]}"


def test_acceptance_deliverables_sanitized_and_present():
    root = Path(__file__).resolve().parents[2] / "docs" / "research" / "phase8_4_1"
    expected = [
        "acceptance_A_low_volatility.md", "acceptance_A_low_volatility.json",
        "acceptance_B_short_term_reversal.md", "acceptance_B_short_term_reversal.json",
        "acceptance_C_new_factor_research.md", "acceptance_C_new_factor_research.json",
        "charts/acceptance_A_nav.svg",
    ]
    for rel in expected:
        p = root / rel
        assert p.exists(), f"missing acceptance deliverable {rel}"
        assert "/Users/" not in p.read_text(encoding="utf-8", errors="ignore"), f"private absolute path in {rel}"
    for rel in ("acceptance_A_low_volatility.json", "acceptance_B_short_term_reversal.json", "acceptance_C_new_factor_research.json"):
        data = json.loads((root / rel).read_text(encoding="utf-8"))
        assert isinstance(data, dict) and data.get("research_id")
        assert data.get("research_stage") in ("EXPLORATORY", None) or rel.startswith("acceptance_C")
    a = json.loads((root / "acceptance_A_low_volatility.json").read_text(encoding="utf-8"))
    assert a["key_metrics"]["main_baseline_strategy"]["cumulative_return"] == pytest.approx(-0.3589364091)
    b = json.loads((root / "acceptance_B_short_term_reversal.json").read_text(encoding="utf-8"))
    assert b["key_metrics"]["factor_rank_ic_weekly_h20"]["mean_rank_ic"] == pytest.approx(0.06556, abs=1e-4)
    c = json.loads((root / "acceptance_C_new_factor_research.json").read_text(encoding="utf-8"))
    assert c["research_id"] == "acceptance_C_amount_surprise20"


def test_report_generate_output_formats_and_data_versions(lab_cli, lab_study):
    d, a = lab_cli["data_dir"], lab_cli["art_dir"]
    rid = lab_study
    base = lab_cli["base"]
    for ext, expected in ((".html", "<"), (".md", "#"), (".json", "{")):
        outp = base / f"generated_report{ext}"
        res = _cli(d, a, "lab", "report", "generate", "--id", rid, "--output", str(outp), "--json")
        assert res.exit_code == 0, res.output
        p = _parse(res)
        text = outp.read_text(encoding="utf-8")
        assert text.lstrip().startswith(expected), f"{ext} output wrong format"
        assert p["report"]["output_format"] == ("markdown" if ext == ".md" else ext[1:])
        assert p["report"]["artifacts"]["output_copy"] == str(outp)
        assert p["data_version"] == lab_cli["dv"]
        assert p["report"]["data_version"] == lab_cli["dv"]
    bad = _cli(d, a, "lab", "report", "generate", "--id", rid, "--output", str(base / "out.txt"), "--json")
    assert bad.exit_code == 1
    insp_out = base / "inspect_envelope.json"
    insp = _cli(d, a, "lab", "report", "inspect", "--id", rid, "--output", str(insp_out), "--json")
    assert insp.exit_code == 0 and _parse(insp)["data_version"] == lab_cli["dv"]
    envj = json.loads(insp_out.read_text(encoding="utf-8"))
    assert envj["success"] is True and envj["run_id"] == rid and "report" in envj
    aud_out = base / "audit_envelope.json"
    aud = _cli(d, a, "lab", "quality", "audit", "--id", rid, "--output", str(aud_out), "--json")
    pa = _parse(aud)
    assert aud.exit_code == 0 and pa["data_version"] == lab_cli["dv"]
    assert json.loads(aud_out.read_text(encoding="utf-8"))["success"] is True
    val = _parse(_cli(d, a, "lab", "quality", "validate", "--id", rid, "--json"))
    assert val["data_version"] == lab_cli["dv"]
    manual_payload = base / "manual_payload.json"
    manual_payload.write_text(json.dumps({
        "factor_definition": "manual", "metrics": {"sharpe": 0.1},
        "artifacts": [str(lab_cli["cfg"])], "conclusion": "manual record for presence-only test",
    }), encoding="utf-8")
    _parse(_cli(d, a, "lab", "experiment", "create", "--research-id", "cli_manual_no_study",
                "--experiment-id", "manual1", "--name", "manual", "--payload-file", str(manual_payload), "--json"))
    rep = _parse(_cli(d, a, "lab", "experiment", "reproduce", "manual1", "--json"))
    # manual record without a registered study: presence-only, never IDENTICAL/PASS
    assert rep["success"] is False and rep["errors"][0]["code"] == "E_REPRODUCTION_UNVERIFIED"
    assert rep["reproduce"]["classification"] == "PRESENCE_ONLY"
    assert rep["data_version"] == lab_cli["dv"]
    assert not list((a / "research" / "cli_manual_no_study" / "metrics").glob("reproduce*"))
    manual_aud = _parse(_cli(d, a, "lab", "quality", "audit", "--id", "cli_manual_no_study", "--json"))
    manual_rep = next(f for f in manual_aud["audit"]["findings"] if f["check_id"] == "reproducibility")
    assert manual_rep["status"] != "PASS"
    exported = _parse(_cli(d, a, "lab", "report", "export", "--id", rid, "--format", "json", "--json"))
    assert exported["data_version"] == lab_cli["dv"]


def test_dry_run_is_side_effect_free_and_error_codes_preserved(lab_cli):
    d, a, provider = lab_cli["data_dir"], lab_cli["art_dir"], lab_cli["provider"]
    start, end = provider.dates[300].isoformat(), provider.dates[-1].isoformat()
    dry = _parse(_cli(
        d, a, "lab", "backtest", "run", "--expression", "rolling_std(daily_return, 5)",
        "--research-id", "cli_dryrun_only", "--start", start, "--end", end,
        "--benchmarks", '{"name":"random_top_n","top_n":5,"seed":1}', "--dry-run", "--json",
    ))
    assert dry["status"] == "DRY_RUN" and dry["success"] is True
    assert "without --dry-run" in " ".join(dry["next_actions"])
    assert not any("lab backtest results" in x for x in dry["next_actions"])
    assert dry["backtest"]["side_effects"].startswith("none")
    assert not (a / "research" / "cli_dryrun_only").exists()
    from quantlab.engine import registry as ereg
    assert ereg.get_spec_record(lab_cli["store"], "cli_dryrun_only") is None

    # documented historical v2 example (pinned dv_2718f96460ed) reports stable E_DATA_VERSION_MISMATCH
    repo_root = Path(__file__).resolve().parents[2]
    old_cfg = repo_root / "configs" / "research" / "v2" / "example_low_vol.yaml"
    mismatch = _cli(d, a, "lab", "backtest", "run", "--config", str(old_cfg), "--research-id", "cli_example_mismatch", "--dry-run", "--json")
    assert mismatch.exit_code == 1
    pm = _parse(mismatch)
    assert pm["errors"][0]["code"] == "E_DATA_VERSION_MISMATCH"
    assert not (a / "research" / "cli_example_mismatch").exists()

    # immutable registration conflict preserves E_SPEC_IMMUTABLE
    from quantlab.engine.spec_v2 import validate_spec_v2
    from tests.phase41_helpers import mutation_spec
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = lab_cli["dv"]
    raw["metadata"]["id"] = "cli_immutable_conflict"
    ereg.register_spec(lab_cli["store"], validate_spec_v2(raw), status="REGISTERED")
    conflict = _cli(
        d, a, "lab", "backtest", "run", "--expression", "rolling_std(daily_return, 5)",
        "--research-id", "cli_immutable_conflict", "--start", start, "--end", end, "--json",
    )
    assert conflict.exit_code == 1
    pc = _parse(conflict)
    assert pc["errors"][0]["code"] == "E_SPEC_IMMUTABLE", pc["errors"]


def test_operator_benchmark_hints_data_quality_compact_and_readonly_metadata(lab_cli, lab_study):
    d, a, provider = lab_cli["data_dir"], lab_cli["art_dir"], lab_cli["provider"]
    ex = _parse(_cli(d, a, "operator", "examples", "random_top_n", "--json"))
    assert ex["benchmark"]["kind"] == "benchmark" and ex["next_actions"]
    sr = _parse(_cli(d, a, "operator", "search", "random_top_n", "--json"))
    assert sr["metrics"]["count"] == 0 and sr["matching_benchmarks"] == ["random_top_n"]
    q = _parse(_cli(d, a, "data", "quality", "--json"))
    assert q["quality"]["detail_level"] == "compact"
    assert "warning_checks" not in q["quality"]["validation"] and "n_warning_checks" in q["quality"]["validation"]
    qf = _parse(_cli(d, a, "data", "quality", "--full", "--json"))
    assert qf["quality"]["detail_level"] == "full" and "warning_checks" in qf["quality"]["validation"]

    # read-only commands must not mutate warehouse metadata files (bytes or mtime)
    meta = d / "meta.sqlite"
    duck = d / "quantlab.duckdb"
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (meta, duck) if p.exists()}
    assert before, "expected metadata files in seeded store"
    cmds = [
        ("data", "status", "--json"), ("data", "coverage", "--json"), ("data", "inspect", "--json"),
        ("data", "audit", "--no-report", "--json"), ("data", "versions", "--json"),
        ("data", "readiness", "--date", provider.dates[-1].isoformat(), "--json"),
        ("data", "query", "--dataset", "trade_calendar", "--limit", "2", "--format", "json"),
        ("universe", "stats", "--json"), ("universe", "show", "--date", provider.dates[300].isoformat(), "--limit", "2", "--json"),
        ("research", "list", "--scope", "study", "--json"),
        ("research", "validate", "--config", str(lab_cli["cfg"]), "--json"),
        ("research", "reproduce", "--id", lab_study, "--mode", "cache_verification", "--json"),
        ("artifact", "list", "--json"),
    ]
    for cmd in cmds:
        res = _cli(d, a, *cmd)
        assert res.exit_code == 0, f"{cmd}: {res.output[:500]}"
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (meta, duck) if p.exists()}
    assert before == after, "read-only commands modified warehouse metadata bytes/mtime"


def test_current_example_config_parses_and_import_conflict_is_nonzero(lab_cli):
    from quantlab.engine.spec_v2 import load_spec_v2

    repo_root = Path(__file__).resolve().parents[2]
    current_cfg = repo_root / "configs" / "research" / "phase8_4_1" / "example_low_vol_current.yaml"
    spec = load_spec_v2(current_cfg)
    assert spec["metadata"]["id"] == "example_low_volatility_current"
    assert spec["spec"]["data"]["version"] == "dv_3d1780008440"
    feat = spec["spec"]["features"]["vol_20"]
    expr = feat.get("expression") or feat.get("expr")
    assert "rolling_std" in expr and "daily_return" in expr and "window=20" in expr
    # exact current-warehouse config was manually dry-run on the live warehouse (DRY_RUN, no side effects);
    # offline CI covers schema parsing here + synthetic-version lab --config/mismatch tests above.

    # import-study conflict returns explicit error/non-zero (not success=true with 0 imported)
    from quantlab.engine import registry as ereg
    from quantlab.engine.spec_v2 import validate_spec_v2
    from tests.phase41_helpers import mutation_spec

    d, a, provider = lab_cli["data_dir"], lab_cli["art_dir"], lab_cli["provider"]
    raw = mutation_spec(provider)
    raw["spec"]["data"]["version"] = lab_cli["dv"]
    raw["metadata"]["id"] = "cli_conflict_import_study"
    ereg.register_spec(lab_cli["store"], validate_spec_v2(raw), status="REGISTERED")
    out = a / "research" / "phase4_1" / "cli_conflict_import_study"
    out.mkdir(parents=True, exist_ok=True)
    (out / "experiments.json").write_text(json.dumps({"experiments": [{
        "name": "baseline", "experiment_id": "exp_c1", "period": "full", "status": "ok",
        "metrics": {"cumulative_return": 0.01}, "config_hash": "conflict1",
    }]}), encoding="utf-8")
    (out / "run_summary.json").write_text(json.dumps({"status": "COMPLETED", "n_experiments": 1}), encoding="utf-8")
    # pre-existing conflicting immutable record with the same generated id
    payload = lab_cli["base"] / "conflict_payload.json"
    payload.write_text(json.dumps({"factor_definition": "different", "metrics": {"sharpe": 9.9}, "conclusion": "conflict"}), encoding="utf-8")
    create = _cli(d, a, "lab", "experiment", "create", "--research-id", "cli_conflict_import_study",
                  "--experiment-id", "cli_conflict_import_study__baseline", "--name", "baseline",
                  "--payload-file", str(payload), "--json")
    assert create.exit_code == 0, create.output
    imp = _cli(d, a, "lab", "experiment", "import-study", "--id", "cli_conflict_import_study", "--json")
    assert imp.exit_code == 1
    pi = _parse(imp)
    assert pi["success"] is False and pi["errors"][0]["code"] == "E_EXPERIMENT_CONFLICT"
    assert pi["metrics"]["n_errors"] >= 1
