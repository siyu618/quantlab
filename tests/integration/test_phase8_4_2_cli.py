"""Phase 8.4.2 CLI integration tests (synthetic TEST DATA only, offline)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.phase41_helpers import seed_mutation_store

runner = CliRunner()
REPO = Path(__file__).resolve().parents[2]


def _cli(data_dir: Path, art_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), "--artifacts-dir", str(art_dir), *args])


def _parse(res):
    try:
        return json.loads(res.output)
    except Exception as exc:  # pragma: no cover
        raise AssertionError(f"non-JSON output (exit={res.exit_code}): {res.output[:1500]}") from exc


@pytest.fixture(scope="module")
def cli_env(tmp_path_factory):
    base = tmp_path_factory.mktemp("p842cli")
    data_dir, art_dir = base / "data", base / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    prov = seed_mutation_store(store)
    return {
        "data_dir": data_dir, "art_dir": art_dir, "store": store, "prov": prov,
        "start": prov.dates[-160].isoformat(), "end": prov.dates[-1].isoformat(),
    }


FACTOR_CODE = '''from __future__ import annotations

import numpy as np

from quantlab.lab.custom_factor import CustomFactor, FactorContext, FactorData


class Factor(CustomFactor):
    factor_id = "cli_illiq"
    factor_name = "CLI Synthetic illiq"
    factor_version = "1.0.0"
    description = "Synthetic TEST DATA mean abs return per scaled amount"
    mathematical_definition = "rolling_mean(|daily_return| / (amount/1e8), window)"
    required_fields = ("daily_return", "amount")
    lookback = 5
    frequency = "daily"
    parameters = {"window": 5}
    direction = "higher_is_better"
    source_type = "AGENT_GENERATED"
    source_reference = "cli-integration-test"
    author_type = "agent"

    def validate_parameters(self, parameters):
        params = dict(self.parameters)
        params.update(parameters or {})
        w = int(params.get("window", 5))
        if w < 1:
            raise ValueError("window must be >= 1")
        params["window"] = w
        return params

    def compute(self, data: FactorData, context: FactorContext):
        w = int(context.parameters.get("window", 5))
        r = data.field("daily_return")
        a = data.field("amount")
        n, m = r.shape
        with np.errstate(divide="ignore", invalid="ignore"):
            x = np.abs(r) / (a / 1e8)
        out = np.full((n, m), np.nan, dtype=np.float64)
        for t in range(w - 1, n):
            win = x[t - w + 1 : t + 1]
            cnt = np.isfinite(win).sum(axis=0)
            with np.errstate(invalid="ignore"):
                mean = np.nansum(win, axis=0) / np.where(cnt > 0, cnt, np.nan)
            out[t] = np.where(cnt >= max(1, w // 2), mean, np.nan)
        return out
'''

REFERENCE_CODE = '''from __future__ import annotations

import numpy as np


def compute_reference(data, context):
    w = int(context.parameters.get("window", 5))
    r = data.field("daily_return")
    a = data.field("amount")
    n, m = r.shape
    out = np.full((n, m), np.nan, dtype=np.float64)
    for t in range(w - 1, n):
        for j in range(m):
            vals = []
            for tt in range(t - w + 1, t + 1):
                rv, av = r[tt, j], a[tt, j]
                if np.isfinite(rv) and np.isfinite(av) and av != 0:
                    vals.append(abs(rv) / (av / 1e8))
            if len(vals) >= 2:
                out[t, j] = sum(vals) / len(vals)
    return out
'''

TEST_CODE = '''import numpy as np

from factor import Factor
from reference import compute_reference
from quantlab.lab.custom_factor import FactorContext, FactorData


def test_contract():
    f = Factor()
    n, m = 10, 2
    r = np.full((n, m), 0.01)
    a = np.full((n, m), 1e8)
    data = FactorData(
        calendar=tuple(f"2024-01-{i + 1:02d}" for i in range(n)), symbols=("A", "B"),
        fields={"daily_return": r, "amount": a}, eligible=np.ones((n, m), dtype=bool),
        window_start_row=0, parameters={"window": 5}, data_version="synthetic_test",
    )
    ctx = FactorContext(
        factor_id="x", factor_version="1.0.0", research_id="test", frequency="daily",
        as_of=data.calendar[-1], start=data.calendar[0], end=data.calendar[-1], lookback=5,
        parameters={"window": 5}, data_version="synthetic_test", warmup_rows=0, window_start_row=0,
    )
    out = f.compute(data, ctx)
    assert out.shape == (n, m)
    assert np.isclose(out[-1, 0], 0.01, rtol=1e-6)
    ref = compute_reference(data, ctx)
    assert ref.shape == (n, m)
    assert np.allclose(out, ref, equal_nan=True)
'''


def test_cli_custom_factor_end_to_end(cli_env):
    d, a = cli_env["data_dir"], cli_env["art_dir"]
    start, end = cli_env["start"], cli_env["end"]
    rid = "cli_custom_factor"

    # workspace create / inspect
    ws = _cli(d, a, "research", "workspace", "create", "--research-id", rid,
              "--question", "Synthetic TEST DATA question?", "--hypothesis", "H1 synthetic", "--json")
    assert ws.exit_code == 0, ws.output
    pw = _parse(ws)
    assert pw["success"] is True and pw["workspace"]["research_id"] == rid
    ws_dir = a / "research" / rid
    for sub in ("manifest.json", "hypothesis.md", "plan.json", "factors", "tests", "execution"):
        assert (ws_dir / sub).exists()

    # factor init (python)
    ini = _cli(
        d, a, "factor", "init",
        "--research-id", rid, "--factor-id", "cli_illiq", "--definition-type", "python",
        "--name", "CLI Synthetic illiq", "--description", "Synthetic TEST DATA mean abs return per scaled amount",
        "--formula", "rolling_mean(|daily_return| / (amount/1e8), window)",
        "--required-fields", "daily_return,amount", "--lookback", "5",
        "--parameters", '{"window": 5}', "--source-type", "AGENT_GENERATED",
        "--source-reference", "cli-integration-test", "--hypothesis", "H1 synthetic", "--json",
    )
    assert ini.exit_code == 0, ini.output
    pi = _parse(ini)
    assert pi["factor"]["factor_id"] == "cli_illiq"
    fdir = ws_dir / "factors" / "cli_illiq"
    assert (fdir / "metadata.yaml").exists() and (fdir / "factor.py").exists()
    assert (ws_dir / "tests" / "test_factor.py").exists() and (ws_dir / "tests" / "reference.py").exists()

    # agent edits the workspace files
    (fdir / "factor.py").write_text(FACTOR_CODE, encoding="utf-8")
    (ws_dir / "tests" / "reference.py").write_text(REFERENCE_CODE, encoding="utf-8")
    (ws_dir / "tests" / "test_factor.py").write_text(TEST_CODE, encoding="utf-8")

    # register
    reg = _parse(_cli(d, a, "factor", "register", "--research-id", rid, "--factor-id", "cli_illiq", "--json"))
    assert reg["success"] is True and reg["factor"]["created"] is True
    code_hash = reg["factor"]["code_hash"]

    # test/validate before approval -> APPROVAL_REQUIRED (no auto-approval, no bypass)
    t0 = _cli(d, a, "factor", "test", "--research-id", rid, "--factor-id", "cli_illiq", "--json")
    assert t0.exit_code == 1
    pt0 = _parse(t0)
    assert pt0["success"] is False and pt0["errors"][0]["code"] == "E_APPROVAL_REQUIRED"
    assert any("research execution approve" in x for x in pt0["next_actions"])
    v0 = _cli(d, a, "factor", "validate", "--research-id", rid, "--factor-id", "cli_illiq",
              "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert v0.exit_code == 1 and _parse(v0)["errors"][0]["code"] == "E_APPROVAL_REQUIRED"

    # backends status (live probe evidence, honest container availability)
    bk = _cli(d, a, "research", "execution", "backends", "--json")
    assert bk.exit_code == 0, bk.output
    pbk = _parse(bk)
    cb = pbk["backends"]["backends"]["isolated_container"]
    assert pbk["backends"]["backends"]["trusted_subprocess"]["available"] is True
    assert pbk["backends"]["backends"]["trusted_subprocess"]["requires_approval"] is True
    assert "NOT a security sandbox" in pbk["backends"]["honesty_note"]
    if not cb["available"]:
        assert cb["isolation_claim"] == "UNAVAILABLE" and cb["install_instructions"]
        assert any("Docker" in x or "docker" in x for x in pbk["next_actions"])

    # approval requires explicit approver + review hash
    bad_ap = _cli(d, a, "research", "execution", "approve", "--research-id", rid,
                  "--factor-id", "cli_illiq", "--version", "1.0.0", "--approver", "coordinator", "--json")
    assert bad_ap.exit_code == 1 and _parse(bad_ap)["errors"][0]["code"] == "E_APPROVAL_INVALID"
    ap = _cli(
        d, a, "research", "execution", "approve", "--research-id", rid, "--factor-id", "cli_illiq",
        "--version", "1.0.0", "--approver", "coordinator", "--review-hash", "a" * 64,
        "--notes", "reviewed synthetic TEST DATA factor code", "--json",
    )
    assert ap.exit_code == 0, ap.output
    pap = _parse(ap)
    assert pap["approval"]["code_hash"] == code_hash
    assert pap["approval"]["isolation_claim"] == "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"
    assert "NOT an OS sandbox" in pap["approval"]["warning"]

    # test / validate after approval
    t1 = _cli(d, a, "factor", "test", "--research-id", rid, "--factor-id", "cli_illiq", "--json")
    assert t1.exit_code == 0, t1.output
    pt1 = _parse(t1)
    assert pt1["success"] is True and pt1["factor_test"]["status"] == "PASS"
    assert [e["status"] for e in pt1["factor_test"]["executions"]] == ["SUCCEEDED", "SUCCEEDED"]
    assert pt1["factor_test"]["smoke_execution"]["isolation_claim"] == "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"

    v1 = _cli(d, a, "factor", "validate", "--research-id", rid, "--factor-id", "cli_illiq",
              "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert v1.exit_code == 0, v1.output
    pv1 = _parse(v1)
    assert pv1["success"] is True and pv1["status"] == "ok"
    assert pv1["factor_validation"]["status"] == "PASS"
    assert pv1["factor_validation"]["failed_checks"] == []
    assert pv1["data_version"] == cli_env["store"].compute_data_version(record=False)
    checks = {c["check_id"]: c for c in pv1["factor_validation"]["checks"]}
    assert checks["truncation_check"]["status"] == "PASS"
    assert checks["reference_comparison"]["status"] == "PASS"
    val_json = a / "research" / rid / "factors" / "cli_illiq" / "versions" / "1.0.0" / "validation.json"
    val_bytes = val_json.read_bytes()
    if not cb["available"]:
        # blocked preflight is ephemeral: no evidence overwrite, status-specific next_actions
        vu = _cli(d, a, "factor", "validate", "--research-id", rid, "--factor-id", "cli_illiq",
                  "--start", start, "--end", end, "--warmup-days", "120",
                  "--backend", "isolated_container", "--json")
        assert vu.exit_code == 1, vu.output
        pvu = _parse(vu)
        assert pvu["errors"][0]["code"] == "E_BACKEND_UNAVAILABLE"
        assert any("research execution backends" in str(x) for x in pvu["next_actions"])
        assert pvu["factor_validation"]["status"] == "UNAVAILABLE" and pvu["factor_validation"]["persisted"] is False
        assert val_json.read_bytes() == val_bytes

    # factor run -> experiment record + values + lifecycle RESEARCHED
    run = _cli(
        d, a, "factor", "run", "--research-id", rid, "--factor-id", "cli_illiq",
        "--start", start, "--end", end, "--warmup-days", "120", "--horizon", "5",
        "--decay-horizons", "5", "--frequency", "weekly", "--min-names", "10", "--json",
    )
    assert run.exit_code == 0, run.output
    prun = _parse(run)
    assert prun["success"] is True and prun["status"] == "ok"
    assert prun["metrics"]["mean_rank_ic"] is not None
    assert prun["factor_run"]["lifecycle_updated_to_researched"] is True
    run_id = prun["run_id"]
    fr = prun["factor_run"]
    assert Path(fr["artifacts"]["result_json"]).exists()
    assert Path(fr["artifacts"]["values_parquet"]).exists()
    assert Path(fr["artifacts"]["execution_record"]).exists()
    persisted_result = json.loads(Path(fr["artifacts"]["result_json"]).read_text(encoding="utf-8"))
    assert persisted_result["run_id"] == run_id and persisted_result["experiment_id"] == run_id
    assert persisted_result["next_actions"] and persisted_result["artifacts"]["result_json"] == fr["artifacts"]["result_json"]
    assert persisted_result["lifecycle_updated_to_researched"] is True

    # inspect asset query without --research-id resolves the workspace
    insp = _cli(d, a, "factor", "inspect", "--factor-id", "cli_illiq", "--json")
    assert insp.exit_code == 0, insp.output
    pinsp = _parse(insp)["factor"]
    assert pinsp["version"]["lifecycle_status"] == "RESEARCHED"
    assert pinsp["version"]["validation_status"] == "PASS"
    assert pinsp["version"]["source_type"] == "AGENT_GENERATED"
    assert pinsp["version"]["definition_type"] == "python"
    assert len(pinsp["experiments"]) == 1 and pinsp["experiments"][0]["experiment_id"] == run_id
    assert pinsp["experiments"][0]["factor_code_hash"] == code_hash
    assert pinsp["latest_metrics"]["mean_rank_ic"] is not None
    assert pinsp["correlated_factors"] is not None

    # reproduce -> IDENTICAL
    rep = _cli(d, a, "factor", "reproduce", "--research-id", rid, "--factor-id", "cli_illiq",
               "--run-id", run_id, "--json")
    assert rep.exit_code == 0, rep.output
    prep = _parse(rep)
    assert prep["reproduction"]["classification"] == "IDENTICAL"
    assert prep["reproduction"]["identical"] is True and prep["reproduction"]["recomputation_performed"] is True
    assert Path(prep["artifacts"]["reproduction"]).exists()

    # versions / conflict / diff / restore
    vers = _parse(_cli(d, a, "factor", "versions", "--research-id", rid, "--factor-id", "cli_illiq", "--json"))
    assert vers["factor"]["n_versions"] == 1
    (fdir / "factor.py").write_text(FACTOR_CODE + "\n# minor revision\n", encoding="utf-8")
    conf = _cli(d, a, "factor", "register", "--research-id", rid, "--factor-id", "cli_illiq", "--json")
    assert conf.exit_code == 1 and _parse(conf)["errors"][0]["code"] == "E_FACTOR_VERSION_CONFLICT"
    reg2 = _parse(_cli(d, a, "factor", "register", "--research-id", rid, "--factor-id", "cli_illiq",
                       "--version", "1.0.1", "--json"))
    assert reg2["success"] is True and reg2["factor"]["created"] is True
    diff = _parse(_cli(d, a, "factor", "diff", "--research-id", rid, "--factor-id", "cli_illiq",
                       "--from-version", "1.0.0", "--to-version", "1.0.1", "--json"))
    assert diff["diff"]["code_changed"] is True and "minor revision" in diff["diff"]["code_diff"]
    restored = _parse(_cli(d, a, "factor", "restore", "--research-id", rid, "--factor-id", "cli_illiq",
                           "--version", "1.0.0", "--json"))
    assert restored["restore"]["restored_version"] == "1.0.0"
    assert (fdir / "factor.py").read_text() == FACTOR_CODE
    vers2 = _parse(_cli(d, a, "factor", "versions", "--research-id", rid, "--factor-id", "cli_illiq", "--json"))
    assert vers2["factor"]["n_versions"] == 2
    assert vers2["factor"]["working_matches_latest"]["matches"] is False

    # workspace inspect + execution list/status/cancel error
    wi = _parse(_cli(d, a, "research", "workspace", "inspect", "--research-id", rid, "--json"))
    assert wi["workspace"]["research_id"] == rid
    assert len(wi["workspace"]["factors"]) == 1 and len(wi["workspace"]["experiments"]) >= 1
    el = _parse(_cli(d, a, "research", "execution", "list", "--research-id", rid, "--json"))
    assert el["executions"]["n"] >= 1 and len(el["executions"]["approvals"]) == 1
    ex_id = fr["execution"]["execution_id"]
    es = _parse(_cli(d, a, "research", "execution", "status", "--run-id", ex_id, "--research-id", rid, "--json"))
    rec = es["execution"]
    assert rec["status"] == "SUCCEEDED" and rec["approved"] is True
    assert rec["isolation_claim"] == "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"
    assert rec["resource_limits_requested"]["memory_mb"] == 8192
    assert rec["peak_memory_mb"] is not None and rec["cpu_time_s"] is not None
    assert "limits_not_enforced" in rec
    cbad = _cli(d, a, "research", "execution", "cancel", "--run-id", "exec_does_not_exist", "--json")
    assert cbad.exit_code == 1 and _parse(cbad)["errors"][0]["code"] == "E_EXECUTION_NOT_FOUND"


def test_cli_expression_validation_legacy_and_inline(cli_env):
    d, a = cli_env["data_dir"], cli_env["art_dir"]
    start, end = cli_env["start"], cli_env["end"]
    rid = "cli_expression_factor"
    ws = _parse(_cli(d, a, "research", "workspace", "create", "--research-id", rid, "--json"))
    assert ws["success"] is True
    ini = _cli(
        d, a, "factor", "init", "--research-id", rid, "--factor-id", "cli_amt3",
        "--definition-type", "expression", "--name", "CLI amount mean 3",
        "--description", "Synthetic TEST DATA rolling mean amount window 3",
        "--formula", "rolling_mean(amount, 3)", "--required-fields", "amount", "--lookback", "3",
        "--source-type", "EXPRESSION", "--expression", "rolling_mean(amount, 3)", "--json",
    )
    assert ini.exit_code == 0, ini.output
    pini = _parse(ini)
    # expression init next_actions: no approval / no reference advice; register action runnable
    assert not any("approve" in str(x) for x in pini["next_actions"])
    assert not any("reference" in str(x) for x in pini["next_actions"])
    assert any("factor register" in str(x) for x in pini["next_actions"])
    reg = _parse(_cli(d, a, "factor", "register", "--research-id", rid, "--factor-id", "cli_amt3", "--json"))
    assert reg["success"] is True and reg["factor"]["created"] is True
    # expression path needs no approval
    val = _cli(d, a, "factor", "validate", "--research-id", rid, "--factor-id", "cli_amt3",
               "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert val.exit_code == 0, val.output
    pv = _parse(val)
    assert pv["factor_validation"]["status"] == "PASS"
    checks = {c["check_id"]: c for c in pv["factor_validation"]["checks"]}
    assert checks["output_schema"]["detail"].startswith("dense output shape")
    run = _parse(_cli(
        d, a, "factor", "run", "--research-id", rid, "--factor-id", "cli_amt3",
        "--start", start, "--end", end, "--warmup-days", "120", "--horizon", "5",
        "--decay-horizons", "5", "--frequency", "weekly", "--min-names", "10", "--json",
    ))
    assert run["success"] is True and run["factor_run"]["lifecycle_updated_to_researched"] is True
    rep = _parse(_cli(d, a, "factor", "reproduce", "--research-id", rid, "--factor-id", "cli_amt3",
                      "--run-id", run["run_id"], "--json"))
    assert rep["reproduction"]["classification"] == "IDENTICAL"

    # unified inline expression validation (no registration)
    inline = _cli(d, a, "factor", "validate", "--unified", "--expression", "rolling_mean(amount, 3)",
                  "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert inline.exit_code == 0, inline.output
    pin = _parse(inline)
    assert pin["factor_validation"]["status"] == "PASS"
    assert pin["factor_validation"]["passed"] is True
    # inline validation next_actions are runnable (no empty --research-id; include factor evaluate/init)
    assert pin["next_actions"]
    assert all("--research-id  " not in str(a_) for a_ in pin["next_actions"])
    assert any("factor evaluate" in str(a_) for a_ in pin["next_actions"])
    assert any("factor init --research-id <rid>" in str(a_) for a_ in pin["next_actions"])
    dup = _cli(d, a, "factor", "validate", "--unified", "--expression",
               'existing_factor(factor="momentum_20")', "--start", start, "--end", end,
               "--warmup-days", "120", "--json")
    assert dup.exit_code == 0, dup.output
    pdup = _parse(dup)
    assert pdup["success"] is True and pdup["validation"]["status"] == "PASS"
    assert pdup["validation"]["failed_checks"] == []
    assert "duplicate_factor" in pdup["validation"]["warning_checks"]
    assert pdup["validation"]["duplicate_factor_evidence"]["blocking"] is False
    assert "momentum_20" in pdup["validation"]["duplicate_factor_evidence"]["matched_factors"]
    assert any("duplicate_factor" in w for w in pdup["warnings"])

    # legacy factor validate command remains backward compatible
    legacy = _cli(d, a, "factor", "validate", "--expression", "rolling_std(daily_return, 5)",
                  "--max-depth", "6", "--max-nodes", "25", "--max-windows", "3", "--json")
    assert legacy.exit_code == 0, legacy.output
    pleg = _parse(legacy)
    assert pleg["valid"] is True and "errors" in pleg

    # machine-readable error envelope for unknown factor
    bad = _cli(d, a, "factor", "inspect", "--factor-id", "does_not_exist", "--json")
    assert bad.exit_code == 1
    pbad = _parse(bad)
    assert pbad["success"] is False and pbad["errors"][0]["code"] == "E_FACTOR_NOT_REGISTERED"
    assert pbad["next_actions"]
    bad_ws = _cli(d, a, "research", "workspace", "inspect", "--research-id", "no_such_ws", "--json")
    assert bad_ws.exit_code == 1 and _parse(bad_ws)["errors"][0]["code"] == "E_WORKSPACE_NOT_FOUND"



def test_cli_python_custom_factor_portfolio_backtest_report_reproduce(cli_env):
    d, a = cli_env["data_dir"], cli_env["art_dir"]
    start, end = cli_env["start"], cli_env["end"]
    rid = "cli_custom_bt"
    fid = "cli_bt_illiq"
    ws = _parse(_cli(d, a, "research", "workspace", "create", "--research-id", rid,
                     "--question", "Synthetic TEST DATA portfolio backtest?",
                     "--hypothesis", "H1 synthetic custom factor relation", "--json"))
    assert ws["success"] is True
    ini = _cli(
        d, a, "factor", "init", "--research-id", rid, "--factor-id", fid, "--definition-type", "python",
        "--name", "CLI Synthetic illiq", "--description", "Synthetic TEST DATA mean abs return per scaled amount",
        "--formula", "rolling_mean(|daily_return| / (amount/1e8), window)", "--required-fields", "daily_return,amount",
        "--lookback", "5", "--parameters", '{"window": 5}', "--source-type", "AGENT_GENERATED",
        "--source-reference", "cli-integration-test", "--hypothesis", "H1 synthetic", "--json",
    )
    assert ini.exit_code == 0, ini.output
    fdir = a / "research" / rid / "factors" / fid
    ws_dir = a / "research" / rid
    (fdir / "factor.py").write_text(FACTOR_CODE.replace("cli_illiq", fid), encoding="utf-8")
    (ws_dir / "tests" / "reference.py").write_text(REFERENCE_CODE, encoding="utf-8")
    (ws_dir / "tests" / "test_factor.py").write_text(TEST_CODE, encoding="utf-8")
    reg = _parse(_cli(d, a, "factor", "register", "--research-id", rid, "--factor-id", fid, "--json"))
    assert reg["success"] is True and reg["factor"]["created"] is True
    code_hash = reg["factor"]["code_hash"]
    ap = _cli(d, a, "research", "execution", "approve", "--research-id", rid, "--factor-id", fid,
              "--version", "1.0.0", "--approver", "coordinator", "--review-hash", "e" * 64, "--json")
    assert ap.exit_code == 0, ap.output
    t = _cli(d, a, "factor", "test", "--research-id", rid, "--factor-id", fid, "--json")
    assert t.exit_code == 0, t.output
    v = _cli(d, a, "factor", "validate", "--research-id", rid, "--factor-id", fid,
             "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert v.exit_code == 0, v.output
    run = _parse(_cli(d, a, "factor", "run", "--research-id", rid, "--factor-id", fid,
                      "--start", start, "--end", end, "--warmup-days", "120", "--horizon", "5",
                      "--decay-horizons", "5", "--frequency", "weekly", "--min-names", "10", "--json"))
    assert run["success"] is True
    factor_run_id = run["run_id"]
    assert any("--custom-factor" in x for x in run["factor_run"]["next_actions"])

    robustness = json.dumps([{"parameter": "portfolio.top_n", "values": [3]}])
    bt = _cli(
        d, a, "lab", "backtest", "run", "--custom-factor",
        "--factor-research-id", rid, "--factor-id", fid, "--factor-version", "1.0.0",
        "--factor-run-id", factor_run_id, "--research-id", rid,
        "--start", start, "--end", end, "--horizon", "5", "--top-n", "5", "--rebalance", "weekly",
        "--max-weight", "0.25", "--min-listing-days", "250", "--warmup-days", "400",
        "--neutralize", "industry", "--benchmarks", "theoretical_equal_weight,csi500,random_top_n",
        "--robustness", robustness, "--no-attribution", "--seed", "0", "--json",
    )
    assert bt.exit_code == 0, bt.output
    pbt = _parse(bt)
    assert pbt["success"] is True and pbt["status"] == "COMPLETED"
    m = pbt["metrics"]
    assert m["custom_factor"] is True and m["factor_id"] == fid and m["factor_run_id"] == factor_run_id
    assert m["factor_code_hash"] == code_hash and len(m["factor_values_sha256"]) == 64
    assert m["n_experiments"] == 2 and m["ingested_experiments"] == 2
    assert m["headline"]["cumulative_return"] is not None and m["headline"]["sharpe"] is not None
    res = pbt["backtest"]
    assert res["external_factor"]["approved"] is True
    assert res["external_factor"]["data_version"] == cli_env["store"].compute_data_version(record=False)
    report_json = Path(pbt["artifacts"]["report_json"])
    report_md = Path(pbt["artifacts"]["report_markdown"])
    assert report_json.exists() and report_md.exists()
    rep = json.loads(report_json.read_text(encoding="utf-8"))
    assert rep["external_factor_provenance"][0]["factor_id"] == fid
    assert rep["external_factor_provenance"][0]["values_sha256"] == m["factor_values_sha256"]
    assert "csi500" in (rep["benchmark_validity"].get("indices") or {})
    assert "random_top_n" in rep["benchmark_validity"]
    assert rep["trading_cost"]["baseline"]["total_costs"] > 0
    assert len(rep["robustness"]["table"]["rows"]) == 2
    assert "external_factor_provenance" in report_md.read_text(encoding="utf-8")

    # results / experiments / factor inspect lineage
    results = _parse(_cli(d, a, "lab", "backtest", "results", "--id", rid, "--json"))
    assert results["success"] is True and results["metrics"]["cumulative_return"] is not None
    exps = _parse(_cli(d, a, "lab", "experiment", "list", "--research-id", rid, "--json"))
    bt_exps = [e for e in exps["experiments"] if e.get("study_id") == rid and e.get("factor_id") == fid]
    assert len(bt_exps) == 2
    assert all(e.get("factor_research_id") == rid and e.get("factor_code_hash") == code_hash for e in bt_exps)
    assert all(e.get("factor_values_sha256") == m["factor_values_sha256"] for e in bt_exps)
    insp = _parse(_cli(d, a, "factor", "inspect", "--research-id", rid, "--factor-id", fid, "--json"))
    assert len(insp["factor"]["experiments"]) >= 3  # factor evaluation run + 2 backtest experiments

    # cache + full study reproduction (full recomputes approved factor code and engine)
    cache = _cli(d, a, "research", "reproduce", "--id", rid, "--mode", "cache_verification", "--json")
    assert cache.exit_code == 0, cache.output
    assert _parse(cache)["metrics"]["classification"] == "IDENTICAL"
    full = _cli(d, a, "research", "reproduce", "--id", rid, "--mode", "full", "--json")
    assert full.exit_code == 0, full.output
    pfull = _parse(full)
    assert pfull["metrics"]["classification"] in ("IDENTICAL", "NUMERICALLY_EQUIVALENT")
    ext_rep = pfull["reproduce"]["external_factor_reproduction"]
    assert ext_rep["classification"] == "IDENTICAL"
    assert ext_rep["features"][0]["execution"]["status"] == "SUCCEEDED"
    exp_id = bt_exps[0]["experiment_id"]
    e_rep = _parse(_cli(d, a, "lab", "experiment", "reproduce", exp_id, "--mode", "cache_verification", "--json"))
    assert e_rep["success"] is True and e_rep["reproduce"]["classification"] == "IDENTICAL"

    # error envelopes: unvalidated factor, missing factor id, unknown factor
    rid2 = "cli_unvalidated"
    _parse(_cli(d, a, "research", "workspace", "create", "--research-id", rid2, "--json"))
    _parse(_cli(d, a, "factor", "init", "--research-id", rid2, "--factor-id", "unval_factor",
                "--description", "unvalidated", "--formula", "x", "--required-fields", "daily_return",
                "--lookback", "5", "--json"))
    (a / "research" / rid2 / "factors" / "unval_factor" / "factor.py").write_text(
        FACTOR_CODE.replace("cli_illiq", "unval_factor"), encoding="utf-8"
    )
    _parse(_cli(d, a, "factor", "register", "--research-id", rid2, "--factor-id", "unval_factor", "--json"))
    bad = _cli(d, a, "lab", "backtest", "run", "--custom-factor", "--factor-research-id", rid2,
               "--factor-id", "unval_factor", "--research-id", rid2, "--start", start, "--end", end, "--json")
    assert bad.exit_code == 1
    pbad = _parse(bad)
    assert pbad["errors"][0]["code"] == "E_FACTOR_NOT_VALIDATED" and pbad["next_actions"]
    # error-path next_actions preserve code-specific actions (no hard-coded generic validate/capabilities)
    assert any("factor validate" in str(x) for x in pbad["next_actions"])
    assert not any("research validate --config" in str(x) for x in pbad["next_actions"])
    bad2 = _cli(d, a, "lab", "backtest", "run", "--custom-factor", "--research-id", rid, "--start", start, "--end", end, "--json")
    assert bad2.exit_code == 1 and _parse(bad2)["errors"][0]["code"] == "E_INVALID_INPUT"
    bad3 = _cli(d, a, "lab", "backtest", "run", "--custom-factor", "--factor-research-id", rid,
                "--factor-id", "no_such_factor", "--research-id", rid, "--start", start, "--end", end, "--json")
    assert bad3.exit_code == 1 and _parse(bad3)["errors"][0]["code"] == "E_FACTOR_NOT_REGISTERED"
    assert any("factor register" in str(x) for x in _parse(bad3)["next_actions"])

def test_skills_exist_and_generic_example_runs():
    skill_files = {
        "skills/custom-factor-development/SKILL.md": ["factor init", "factor register", "factor validate", "research execution approve"],
        "skills/research-execution/SKILL.md": ["research execution approve", "research execution backends", "trusted_subprocess", "NOT an OS sandbox"],
        "skills/factor-validation/SKILL.md": ["factor validate", "truncation_check", "reference_comparison", "E_APPROVAL_REQUIRED"],
        "skills/quantlab/SKILL.md": ["custom-factor-development", "research-execution", "factor-validation"],
    }
    for rel, needles in skill_files.items():
        p = REPO / rel
        assert p.exists(), f"missing skill file {rel}"
        text = p.read_text(encoding="utf-8")
        for needle in needles:
            assert needle in text, f"{rel} missing {needle!r}"
    # no task-specific factor answers/conclusions in skill text
    for rel in ("skills/custom-factor-development/SKILL.md", "skills/research-execution/SKILL.md", "skills/factor-validation/SKILL.md"):
        text = (REPO / rel).read_text(encoding="utf-8").lower()
        for banned in ("amihud", "illiquidity", "downside beta", "residual volatility", "novel factor"):
            assert banned not in text, f"{rel} contains task-specific text {banned!r}"
    # generic example factor shipped with the skill executes on synthetic TEST DATA in-process
    ex = REPO / "skills/custom-factor-development/examples/example_trailing_zscore.py"
    assert ex.exists()
    spec = importlib.util.spec_from_file_location("skill_example_factor", ex)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    factor = mod.Factor()
    assert factor.validate_metadata() == []
    n, m = 60, 3
    t = np.arange(n, dtype=np.float64)[:, None]
    x = np.sin(0.2 * t + np.arange(m)[None, :]) + 2.0
    data = __import__("quantlab.lab.custom_factor", fromlist=["FactorData"]).FactorData(
        calendar=tuple(f"2024-01-{i + 1:02d}" for i in range(n)), symbols=("A", "B", "C"),
        fields={"close": x * 10.0}, eligible=np.ones((n, m), dtype=bool),
        window_start_row=10, parameters={"window": 10}, data_version="synthetic_test",
    )
    ctx = __import__("quantlab.lab.custom_factor", fromlist=["FactorContext"]).FactorContext(
        factor_id=factor.factor_id, factor_version=factor.factor_version, research_id="skill_example",
        frequency="daily", as_of=data.calendar[-1], start=data.calendar[10], end=data.calendar[-1],
        lookback=factor.lookback, parameters=dict(factor.parameters), data_version="synthetic_test",
        warmup_rows=10, window_start_row=10,
    )
    out = factor.compute(data, ctx)
    assert out.shape == (n, m)
    assert np.isfinite(out[10:]).all()
    assert np.isinf(out).sum() == 0
    # the example is clearly synthetic test usage only
    assert "synthetic" in ex.read_text(encoding="utf-8").lower()

def test_cli_optional_aux_deletion_and_content_mismatch_consistency(cli_env):
    """B-N-P1-1 / C-R2-P2: deleting optional reference/test files does not block CLI
    test/validate/run; a present-but-changed reference yields E_FACTOR_CONTENT_MISMATCH
    consistently from factor test / validate / inspect / approve (no persisted FAIL)."""
    d, a = cli_env["data_dir"], cli_env["art_dir"]
    start, end = cli_env["start"], cli_env["end"]
    rid = "cli_aux_mismatch"
    fid = "cli_aux_factor"
    assert _parse(_cli(d, a, "research", "workspace", "create", "--research-id", rid, "--json"))["success"] is True
    ini = _cli(
        d, a, "factor", "init", "--research-id", rid, "--factor-id", fid, "--definition-type", "python",
        "--name", "CLI Synthetic illiq", "--description", "Synthetic TEST DATA mean abs return per scaled amount",
        "--formula", "rolling_mean(|daily_return| / (amount/1e8), window)",
        "--required-fields", "daily_return,amount", "--lookback", "5",
        "--parameters", '{"window": 5}', "--source-type", "AGENT_GENERATED",
        "--source-reference", "cli-integration-test", "--json",
    )
    assert ini.exit_code == 0, ini.output
    ws_dir = a / "research" / rid
    fdir = ws_dir / "factors" / fid
    factor_code = FACTOR_CODE.replace("cli_illiq", fid)
    (fdir / "factor.py").write_text(factor_code, encoding="utf-8")
    reg = _parse(_cli(d, a, "factor", "register", "--research-id", rid, "--factor-id", fid, "--json"))
    assert reg["success"] is True and reg["factor"]["created"] is True
    ap = _cli(
        d, a, "research", "execution", "approve", "--research-id", rid, "--factor-id", fid,
        "--version", "1.0.0", "--approver", "coordinator", "--review-hash", "b" * 64, "--json",
    )
    assert ap.exit_code == 0, ap.output
    # delete the optional auto-created reference stub and test template AFTER approval
    (ws_dir / "tests" / "reference.py").unlink()
    (ws_dir / "tests" / "test_factor.py").unlink()
    t = _cli(d, a, "factor", "test", "--research-id", rid, "--factor-id", fid, "--json")
    assert t.exit_code == 0, t.output
    pt = _parse(t)
    assert pt["factor_test"]["status"] == "PASS" and pt["factor_test"]["test_execution"] is None
    v = _cli(d, a, "factor", "validate", "--research-id", rid, "--factor-id", fid,
             "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert v.exit_code == 0, v.output
    pv = _parse(v)
    assert pv["factor_validation"]["status"] == "PASS"
    checks = {c["check_id"]: c for c in pv["factor_validation"]["checks"]}
    assert checks["reference_comparison"]["status"] == "WARN"
    run = _cli(
        d, a, "factor", "run", "--research-id", rid, "--factor-id", fid,
        "--start", start, "--end", end, "--warmup-days", "120", "--horizon", "5",
        "--decay-horizons", "5", "--frequency", "weekly", "--min-names", "10", "--json",
    )
    assert run.exit_code == 0, run.output
    insp = _parse(_cli(d, a, "factor", "inspect", "--research-id", rid, "--factor-id", fid, "--json"))["factor"]
    assert insp["working_files_match_registered_version"] is True
    assert insp["auxiliary_snapshot_mismatches"] == []
    val_json = fdir / "versions" / "1.0.0" / "validation.json"
    val_bytes = val_json.read_bytes()
    meta_bytes = (fdir / "versions" / "1.0.0" / "metadata.json").read_bytes()

    # present-but-changed reference: consistent E_FACTOR_CONTENT_MISMATCH, no persisted FAIL
    (ws_dir / "tests" / "reference.py").write_text(REFERENCE_CODE, encoding="utf-8")
    t_bad = _cli(d, a, "factor", "test", "--research-id", rid, "--factor-id", fid, "--json")
    assert t_bad.exit_code == 1
    pt_bad = _parse(t_bad)
    assert pt_bad["errors"][0]["code"] == "E_FACTOR_CONTENT_MISMATCH"
    assert any("factor restore" in str(x) for x in pt_bad["next_actions"])
    v_bad = _cli(d, a, "factor", "validate", "--research-id", rid, "--factor-id", fid,
                 "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert v_bad.exit_code == 1
    pv_bad = _parse(v_bad)
    assert pv_bad["errors"][0]["code"] == "E_FACTOR_CONTENT_MISMATCH"
    assert pv_bad["factor_validation"]["status"] == "CONTENT_MISMATCH"
    assert pv_bad["factor_validation"]["persisted"] is False
    assert val_json.read_bytes() == val_bytes
    assert (fdir / "versions" / "1.0.0" / "metadata.json").read_bytes() == meta_bytes
    r_bad = _cli(d, a, "factor", "run", "--research-id", rid, "--factor-id", fid,
                 "--start", start, "--end", end, "--warmup-days", "120", "--json")
    assert r_bad.exit_code == 1 and _parse(r_bad)["errors"][0]["code"] == "E_FACTOR_CONTENT_MISMATCH"
    insp_bad = _parse(_cli(d, a, "factor", "inspect", "--research-id", rid, "--factor-id", fid, "--json"))["factor"]
    assert insp_bad["working_files_match_registered_version"] is False
    assert [m["file"] for m in insp_bad["auxiliary_snapshot_mismatches"]] == ["tests/reference.py"]
    ap_bad = _cli(
        d, a, "research", "execution", "approve", "--research-id", rid, "--factor-id", fid,
        "--version", "1.0.0", "--approver", "coordinator", "--review-hash", "b" * 64, "--json",
    )
    assert ap_bad.exit_code == 1 and _parse(ap_bad)["errors"][0]["code"] == "E_FACTOR_CONTENT_MISMATCH"
    # restore the snapshot stub -> test passes again
    restored = _parse(_cli(d, a, "factor", "restore", "--research-id", rid, "--factor-id", fid,
                           "--version", "1.0.0", "--json"))
    assert "tests/reference.py" in restored["restore"]["restored_files"]
    t_ok = _cli(d, a, "factor", "test", "--research-id", rid, "--factor-id", fid, "--json")
    assert t_ok.exit_code == 0, t_ok.output
