"""Phase 7 CLI contract tests (offline synthetic TEST DATA only)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from quantlab.cli import app
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

runner = CliRunner()


def _cli(data_dir: Path, art_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), "--artifacts-dir", str(art_dir), *args])


def test_cli_phase7_commands(tmp_path: Path) -> None:
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    store, prov = seed_long_store(tmp_path)
    # seed_long_store uses tmp/data + tmp/art; move paths consistent
    data_dir = Path(store.settings.data_dir)
    art_dir = Path(store.settings.artifacts_dir)
    cal = prov.dates
    start = cal[270]
    target = start
    ps, protocol, _ = make_paper_env(store, effective_from=start, paper_path=art_dir / "paper" / "paper.sqlite")
    for sid in ["low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30", "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control", "random_top30_seed20260101"]:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[269], target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    # account commands
    r = _cli(data_dir, art_dir, "account", "list", "--json")
    assert r.exit_code == 0, r.output
    assert len(json.loads(r.output)) == 9
    assert _cli(data_dir, art_dir, "account", "show", "P001", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "account", "positions", "P001", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "account", "ledger", "P001", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "account", "transactions", "P001", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "account", "performance", "P001", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "account", "reconcile", "P001", "--json").exit_code == 0
    # daily plan/run/status/audit/history/digest/report
    plan = _cli(data_dir, art_dir, "daily", "plan", "--date", start.isoformat(), "--json")
    assert plan.exit_code == 0, plan.output
    assert json.loads(plan.output)["is_trading_day"] is True
    dry = _cli(data_dir, art_dir, "daily", "run", "--date", start.isoformat(), "--dry-run", "--json")
    assert dry.exit_code == 0 and json.loads(dry.output)["status"] == "DRY_RUN"
    run = _cli(data_dir, art_dir, "daily", "run", "--date", start.isoformat(), "--json")
    assert run.exit_code == 0, run.output
    rd = json.loads(run.output)
    assert rd["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert _cli(data_dir, art_dir, "daily", "status", "--run-id", rd["run_id"], "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "daily", "resume", "--run-id", rd["run_id"], "--json").exit_code == 0
    aud = _cli(data_dir, art_dir, "daily", "audit", "--run-id", rd["run_id"], "--json")
    assert aud.exit_code == 0 and json.loads(aud.output)["ok"] is True
    assert _cli(data_dir, art_dir, "daily", "history", "--json").exit_code == 0
    dig = _cli(data_dir, art_dir, "daily", "digest", "--date", start.isoformat(), "--json")
    assert dig.exit_code == 0, dig.output
    assert json.loads(dig.output)["digest"]["n_questions"] == 14
    rep = _cli(data_dir, art_dir, "daily", "report", "--date", start.isoformat(), "--json")
    assert rep.exit_code == 0, rep.output
    # orders / trades
    ol = _cli(data_dir, art_dir, "orders", "list", "--json")
    assert ol.exit_code == 0 and len(json.loads(ol.output)) > 0
    oid = json.loads(ol.output)[0]["order_id"]
    assert _cli(data_dir, art_dir, "orders", "show", oid, "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "orders", "rejected", "--json").exit_code == 0
    tl = _cli(data_dir, art_dir, "trades", "list", "--json")
    assert tl.exit_code == 0 and len(json.loads(tl.output)) > 0
    te = _cli(data_dir, art_dir, "trades", "export", "--output", str(tmp_path / "trades.csv"), "--json")
    assert te.exit_code == 0 and (tmp_path / "trades.csv").exists()
    # attribution
    ad = _cli(data_dir, art_dir, "attribution", "daily", "--account", "P001", "--date", start.isoformat(), "--json")
    assert ad.exit_code == 0, ad.output
    ad_out = json.loads(ad.output)
    assert ad_out["account_id"] == "P001"
    assert ad_out.get("reconciliation", {}).get("matches_actual_daily_pnl") is True or ad_out.get("status") == "NO_PRIOR_DAY"
    assert _cli(data_dir, art_dir, "attribution", "account", "--account", "P001", "--json").exit_code == 0
    assert _cli(data_dir, art_dir, "attribution", "position", "--account", "P001", "--symbol", "000001", "--json").exit_code == 0
    # dashboard paper (real data)
    d = _cli(data_dir, art_dir, "dashboard", "paper", "--output", str(tmp_path / "dash.html"), "--json")
    assert d.exit_code == 0, d.output
    assert (tmp_path / "dash.html").exists()
    assert "QuantLab" in (tmp_path / "dash.html").read_text(encoding="utf-8")
    # scheduler commands never install
    for sub in (["status"], ["doctor"], ["install", "--dry-run"], ["uninstall", "--dry-run"], ["example"], ["log"]):
        rr = _cli(data_dir, art_dir, "scheduler", *sub, "--json")
        assert rr.exit_code == 0, (sub, rr.output)
    assert json.loads(_cli(data_dir, art_dir, "scheduler", "install", "--dry-run", "--json").output)["system_modified"] is False
    # forward digest read-only
    fd = _cli(data_dir, art_dir, "forward", "digest", "--json")
    assert fd.exit_code == 0, fd.output
    assert json.loads(fd.output)["digest"]["n_questions"] == 14
