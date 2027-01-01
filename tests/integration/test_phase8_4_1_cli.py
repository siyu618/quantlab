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
    pc = _parse(caps)
    assert "agent_native_research" in pc and pc["agent_native_research"]["entry_skill"] == "skills/quantlab/SKILL.md"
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
    corr = _cli(
        d, a, "factor", "correlate", "--expressions", "rolling_std(daily_return, 5);rolling_std(daily_return, 20)",
        "--start", start, "--end", end, "--min-names", "10", "--json",
    )
    assert corr.exit_code == 0, corr.output
    pc = _parse(corr)
    assert pc["correlation"]["correlation_matrix"]["expr_1"]["expr_2"]["rank"]["mean"] is not None
    bad = _cli(d, a, "factor", "evaluate", "--expression", "bogus(close, 5)", "--start", start, "--end", end, "--json")
    assert bad.exit_code == 1 and _parse(bad)["success"] is False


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
    res = _parse(_cli(d, a, "lab", "backtest", "results", "--id", rid, "--json"))
    assert res["metrics"]["cumulative_return"] is not None
    assert len(res["results"]["experiments"]) == 1
    assert res["results"]["benchmarks"]["theoretical_equal_weight"]["cumulative_return"] is not None
    exp_id = next(e["experiment_id"] for e in _parse(_cli(d, a, "lab", "experiment", "list", "--research-id", rid, "--json"))["experiments"])
    shown = _parse(_cli(d, a, "lab", "experiment", "show", exp_id, "--json"))
    assert shown["experiment"]["run_manifest"] is not None
    assert shown["experiment"]["artifact_status"][0]["exists"] is True
    rep = _parse(_cli(d, a, "lab", "experiment", "reproduce", exp_id, "--json"))
    assert rep["reproduce"]["classification"] in ("IDENTICAL", "NUMERICALLY_EQUIVALENT")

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
    cmp = _parse(_cli(d, a, "lab", "experiment", "compare", exp_id, "cli_variant_1", "--json"))
    assert "strategy_parameters" in cmp["comparison"]["different_fields"]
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
