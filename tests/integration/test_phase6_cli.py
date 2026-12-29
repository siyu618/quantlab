"""Phase 6 CLI contract tests (offline; synthetic TEST DATA only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.phase41_helpers import MutationSyntheticProvider, seed_mutation_store
from tests.unit.test_phase6_platform import _seed_gap_inputs, _valid_hypothesis

runner = CliRunner()


def _cli(data_dir: Path, art_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), "--artifacts-dir", str(art_dir), *args])


@pytest.fixture(scope="module")
def cli_env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    tmp = tmp_path_factory.mktemp("phase6_cli")
    data_dir, art_dir = tmp / "data", tmp / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    provider = seed_mutation_store(store)
    _seed_gap_inputs(store)
    return {"tmp": tmp, "data_dir": data_dir, "art_dir": art_dir, "provider": provider}


def test_cli_gap_and_hypothesis_and_critic_lifecycle(cli_env):
    data_dir, art_dir, tmp = cli_env["data_dir"], cli_env["art_dir"], cli_env["tmp"]
    d = _cli(data_dir, art_dir, "gap", "discover", "--json")
    assert d.exit_code == 0, d.output
    assert json.loads(d.output)["total_gaps"] >= 3
    for sub in (["list", "--limit", "5"], ["search", "--query", "synthetic"], ["prioritize"]):
        r = _cli(data_dir, art_dir, "gap", *sub, "--json")
        assert r.exit_code == 0, (sub, r.output)
    gl = json.loads(_cli(data_dir, art_dir, "gap", "list", "--limit", "5", "--json").output)
    gid = gl["gaps"][0]["gap_id"]
    assert _cli(data_dir, art_dir, "gap", "show", "--gap-id", gid, "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "gap", "resolve", "--gap-id", gid, "--status", "INVESTIGATING", "--resolution", "cli test", "--json").exit_code == 0
    # hypothesis lifecycle
    hp = tmp / "hyp.json"
    hp.write_text(json.dumps(_valid_hypothesis(None, "hyp_cli_one")), encoding="utf-8")
    p = _cli(data_dir, art_dir, "hypothesis", "propose", "--file", str(hp), "--json")
    assert p.exit_code == 0, p.output
    assert json.loads(p.output)["status"] == "DRAFT"
    v = _cli(data_dir, art_dir, "hypothesis", "validate", "--id", "hyp_cli_one", "--json")
    assert v.exit_code == 0 and json.loads(v.output)["valid"] is True
    pre = _cli(data_dir, art_dir, "critic", "pre", "--hypothesis-id", "hyp_cli_one", "--independent-context", "--json")
    assert pre.exit_code == 0, pre.output
    assert json.loads(pre.output)["overall"] == "PASS"
    reg = _cli(data_dir, art_dir, "hypothesis", "register", "--id", "hyp_cli_one", "--json")
    assert reg.exit_code == 0, reg.output
    assert json.loads(reg.output)["status"] == "REGISTERED"
    for sub in (["list"], ["show", "--id", "hyp_cli_one"], ["compare", "--id-a", "hyp_cli_one", "--id-b", "hyp_cli_one"]):
        r = _cli(data_dir, art_dir, "hypothesis", *sub, "--json")
        assert r.exit_code == 0, (sub, r.output)
    # duplicate rejected
    dup = tmp / "hyp_dup.json"
    hdup = _valid_hypothesis(None, "hyp_cli_dup")
    dup.write_text(json.dumps(hdup), encoding="utf-8")
    assert _cli(data_dir, art_dir, "hypothesis", "propose", "--file", str(dup), "--json").exit_code == 0
    _cli(data_dir, art_dir, "critic", "pre", "--hypothesis-id", "hyp_cli_dup", "--json")
    rr = _cli(data_dir, art_dir, "hypothesis", "register", "--id", "hyp_cli_dup", "--json")
    assert rr.exit_code != 0
    # pre critic already marked duplicate FAIL, so also test explicit reject command
    rej = _cli(data_dir, art_dir, "hypothesis", "reject", "--id", "hyp_cli_dup", "--reason", "duplicate", "--json")
    assert rej.exit_code == 0
    # post critic on synthetic report
    post = _cli(data_dir, art_dir, "critic", "post", "--research-id", "synthetic_study", "--hypothesis-id", "hyp_cli_one", "--independent-context", "--json")
    assert post.exit_code == 0, post.output
    pd = json.loads(post.output)
    assert pd["n_checks"] == 15
    assert _cli(data_dir, art_dir, "critic", "list", "--json").exit_code == 0


def test_cli_factor_factory_dedup_queue_autonomous_alpha_digest_dashboard(cli_env):
    data_dir, art_dir, tmp = cli_env["data_dir"], cli_env["art_dir"], cli_env["tmp"]
    # factor factory / dedup CLI
    val = _cli(data_dir, art_dir, "factor", "validate", "--expression", "negate(pct_change(close, 20))", "--json")
    assert val.exit_code == 0 and json.loads(val.output)["valid"] is True
    bad = _cli(data_dir, art_dir, "factor", "validate", "--expression", "__import__('os').system('id')", "--json")
    assert json.loads(bad.output)["valid"] is False
    can = _cli(data_dir, art_dir, "factor", "canonicalize", "--expression", "negate(pct_change(close, 20))", "--json")
    assert can.exit_code == 0 and json.loads(can.output)["ast_hash"]
    gen = _cli(data_dir, art_dir, "factor", "generate", "--base", "negate(pct_change(close, 20))", "--modes", "base,transform,residual,combination", "--max-candidates", "3", "--hypothesis-id", "hyp_cli_one", "--json")
    assert gen.exit_code == 0, gen.output
    gd = json.loads(gen.output)
    assert gd["n_candidates"] <= 3
    cands = _cli(data_dir, art_dir, "factor", "candidates", "--json")
    assert cands.exit_code == 0 and json.loads(cands.output)["n"] >= 1
    fid = gd["candidates"][0]["factor_id"]
    assert _cli(data_dir, art_dir, "factor", "lineage", "--factor", fid, "--json").exit_code == 0
    # structural + statistical similarity (synthetic dates window)
    prov: MutationSyntheticProvider = cli_env["provider"]
    start, end = prov.dates[350].isoformat(), prov.dates[-1].isoformat()
    sim = _cli(data_dir, art_dir, "factor", "similarity", "--a", "rolling_mean(amount, 20)", "--b", "rolling_std(daily_return, 20)", "--start", start, "--end", end, "--json")
    assert sim.exit_code == 0, sim.output
    sd = json.loads(sim.output)
    assert "structural" in sd and sd["structural"]["relation"] == "NONE"
    # queue CLI
    sub = _cli(data_dir, art_dir, "queue", "submit", "--kind", "noop", "--title", "cli noop", "--dedupe-key", "cli-k1", "--json")
    assert sub.exit_code == 0, sub.output
    jid = json.loads(sub.output)["job_id"]
    assert json.loads(_cli(data_dir, art_dir, "queue", "submit", "--kind", "noop", "--title", "cli noop", "--dedupe-key", "cli-k1", "--json").output)["idempotent_existing"] is True
    assert _cli(data_dir, art_dir, "queue", "list", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "queue", "status", "--job-id", jid, "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "queue", "run", "--max-jobs", "1", "--dry-run", "--json").exit_code == 0
    rr = _cli(data_dir, art_dir, "queue", "run", "--max-jobs", "1", "--json")
    assert rr.exit_code == 0, rr.output
    assert _cli(data_dir, art_dir, "queue", "history", "--json").exit_code == 0
    sub2 = _cli(data_dir, art_dir, "queue", "submit", "--kind", "noop", "--title", "pause me", "--dedupe-key", "cli-k2", "--json")
    j2 = json.loads(sub2.output)["job_id"]
    assert _cli(data_dir, art_dir, "queue", "pause", "--job-id", j2, "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "queue", "resume", "--job-id", j2, "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "queue", "cancel", "--job-id", j2, "--json").exit_code == 0
    # autonomous CLI
    ap = _cli(data_dir, art_dir, "autonomous", "plan", "--max-hypotheses", "2", "--max-experiments", "5", "--json")
    assert ap.exit_code == 0, ap.output
    assert json.loads(ap.output)["budgets"]["token_budget"] == "unknown"
    ar = _cli(data_dir, art_dir, "autonomous", "run", "--max-hypotheses", "2", "--max-experiments", "5", "--max-runtime-minutes", "1", "--max-memory-gb", "24", "--json")
    assert ar.exit_code == 0, ar.output
    assert json.loads(ar.output)["token_budget"] == "unknown"
    assert _cli(data_dir, art_dir, "autonomous", "status", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "autonomous", "report", "--json").exit_code == 0
    # alpha library CLI
    payload = {"name": "CLI Alpha", "formula": "negate(pct_change(close,20))", "RankIC": 0.04, "HAC_t": 3.0, "Sharpe": 0.5}
    ap_file = tmp / "alpha.json"
    ap_file.write_text(json.dumps(payload), encoding="utf-8")
    areg = _cli(data_dir, art_dir, "alpha", "register", "--payload-file", str(ap_file), "--id", "alpha_cli", "--json")
    assert areg.exit_code == 0, areg.output
    for sub in (["list"], ["show", "--id", "alpha_cli"], ["family"], ["lineage", "--id", "alpha_cli"], ["candidates"], ["rejected"], ["leaderboard", "--dimension", "predictive"], ["compare", "--alphas", "alpha_cli"]):
        r = _cli(data_dir, art_dir, "alpha", *sub, "--json")
        assert r.exit_code == 0, (sub, r.output)
    alist = json.loads(_cli(data_dir, art_dir, "alpha", "list", "--json").output)
    assert "combiners" in alist and "alphas" in alist and any(a["alpha_id"] == "alpha_cli" for a in alist["alphas"])
    # ledger CLI
    assert _cli(data_dir, art_dir, "ledger", "summary", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "ledger", "budget", "--json").exit_code == 0
    # digest and dashboard CLI
    dig = _cli(data_dir, art_dir, "research", "digest", "--json")
    assert dig.exit_code == 0, dig.output
    dd = json.loads(dig.output)
    assert Path(dd["json"]).exists() and Path(dd["markdown"]).exists() and Path(dd["html"]).exists()
    dash = _cli(data_dir, art_dir, "dashboard", "generate", "--json")
    assert dash.exit_code == 0, dash.output
    assert json.loads(dash.output)["n_sections"] == 20


def test_cli_forward_commands(cli_env):
    data_dir, art_dir = cli_env["data_dir"], cli_env["art_dir"]
    assert _cli(data_dir, art_dir, "forward", "init", "--json").exit_code == 0
    reg = _cli(data_dir, art_dir, "forward", "register", "--json")
    assert reg.exit_code == 0, reg.output
    assert json.loads(reg.output)["n_registered"] == 9
    gen = _cli(data_dir, art_dir, "forward", "generate", "--strategies", "low_amount_top30,random_top30_seed20260101,theoretical_ew_market,csi500_index", "--json")
    assert gen.exit_code == 0, gen.output
    gd = json.loads(gen.output)
    assert gd["created"] == 4
    st = _cli(data_dir, art_dir, "forward", "status", "--json")
    assert st.exit_code == 0 and json.loads(st.output)["n_observations"] == 4
    ev = _cli(data_dir, art_dir, "forward", "evaluate", "--json")
    assert ev.exit_code == 0, ev.output
    rep = _cli(data_dir, art_dir, "forward", "report", "--json")
    assert rep.exit_code == 0 and Path(json.loads(rep.output)["json"]).exists()
    au = _cli(data_dir, art_dir, "forward", "audit", "--json")
    assert au.exit_code == 0, au.output
    aud = json.loads(au.output)
    assert aud["n_observations_checked"] == 4
