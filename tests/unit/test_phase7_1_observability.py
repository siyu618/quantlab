"""Phase 7.1 observability tests: unified run state, health CLI, structured logs/trace (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from quantlab.operations.automation import run_daily_automation
from quantlab.operations.health import (
    HEALTH_STATES,
    RUN_STATE_FIELDS,
    JsonMetricsExporter,
    NullMetricsExporter,
    build_run_state,
    collect_health,
    get_metrics_exporter,
)
from quantlab.operations.logs import (
    bind_log_dir,
    get_logger,
    log_dir_for,
    read_logs,
    trace_timeline,
)
from quantlab.paper.util import CST
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _run_day(tmp_path: Path):
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[299], target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    now = dt.datetime.combine(target, dt.time(16, 30), tzinfo=CST)
    res = run_daily_automation(
        store, run_date=target, mode="forward", paper_store=ps, auto_update=False,
        compute_signals=False, now_fn=lambda: now, allow_before_close=False, post_run=True,
    )
    return store, ps, prov, target, now, res


def test_run_state_model_health_metrics_and_states(tmp_path: Path) -> None:
    store, ps, prov, target, now, res = _run_day(tmp_path)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    run_state = build_run_state(store, ps, now=now)
    for k in RUN_STATE_FIELDS:
        assert k in run_state, k
    assert run_state["pipeline_run_id"] == res["run_id"] and run_state["trading_date"] == target.isoformat()
    assert run_state["status"] == res["status"]
    assert run_state["step_status"]["1"] == "COMPLETED" and len(run_state["step_status"]) == 17
    assert run_state["data_version"] and run_state["code_version"]
    assert run_state["last_success"] == target.isoformat() and run_state["duration"] is not None
    assert run_state["affected_accounts"] and "P001" in run_state["affected_accounts"]
    h = collect_health(store, "all", paper_store=ps, now=now)
    assert h["overall_state"] in HEALTH_STATES
    assert h["overall_state"] == "HEALTHY", {k: v.get("state") for k, v in h["sections"].items()}
    for sec in ("data", "forward", "paper", "scheduler", "account"):
        assert sec in h["sections"]
    m = h["metrics"]
    for key in ("latest_trading_day", "latest_stock_date", "latest_index_date", "missing_count", "consecutive_success_days", "consecutive_failures", "update_delay_days", "prediction_latency_s", "reconciliation_anomalies", "duplicate_orders", "duplicate_trades", "unsettled_items", "long_suspended_holdings", "db_size_bytes", "disk_free_bytes", "latest_backup", "task_duration_s", "peak_memory_mb"):
        assert key in m, key
    assert m["latest_trading_day"] == target.isoformat()
    assert m["latest_stock_date"] >= target.isoformat() and m["latest_index_date"] >= target.isoformat()
    assert m["missing_count"] == 0 and m["update_delay_days"] == 0
    assert m["consecutive_success_days"] >= 1 and m["consecutive_failures"] == 0
    assert m["duplicate_orders"] == 0 and m["duplicate_trades"] == 0 and m["reconciliation_anomalies"] == 0
    assert m["db_size_bytes"] > 0 and m["disk_free_bytes"] > 0 and m["peak_memory_mb"] > 0
    assert m["task_duration_s"] is not None
    # section-specific query
    hp = collect_health(store, "paper", paper_store=ps, now=now)
    assert list(hp["sections"]) == ["paper"] and hp["sections"]["paper"]["state"] == "HEALTHY"
    hd = collect_health(store, "data", paper_store=ps, now=now)
    assert hd["sections"]["data"]["readiness_status"] == "READY"
    # blocked account propagates BLOCKED
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET status='RECONCILIATION_BLOCKED' WHERE account_id='P001'")
    hb = collect_health(store, "all", paper_store=ps, now=now)
    assert hb["sections"]["account"]["state"] == "BLOCKED" and hb["sections"]["paper"]["state"] == "BLOCKED"
    assert hb["overall_state"] == "BLOCKED"
    rs = build_run_state(store, ps, run_id=res["run_id"], now=now)
    assert rs["pipeline_run_id"] == res["run_id"]


def test_structured_logs_trace_chain_and_metrics_exporter(tmp_path: Path) -> None:
    store, ps, prov, target, now, res = _run_day(tmp_path)
    trace_id = res["trace_id"]
    assert trace_id and trace_id.startswith("tr_")
    entries = read_logs(store, trace_id=trace_id, limit=0)
    assert len(entries) >= 10
    stages = {e.get("stage") for e in entries}
    for expected in ("daily_run", "data_update", "account", "order", "trade", "settlement", "report", "audit"):
        assert expected in stages, (expected, sorted(str(s) for s in stages))
    tl = trace_timeline(store, trace_id)
    assert tl["trace_id"] == trace_id and tl["n_entries"] == len(entries)
    assert "daily_run" in tl["stages_seen"]
    # error logging and errors filter
    bind_log_dir(log_dir_for(store))
    get_logger("test_component").error("synthetic_test_error", trace_id="tr_err_test", error="boom", stage="daily_run")
    errs = read_logs(store, errors_only=True, trace_id="tr_err_test")
    assert len(errs) == 1 and errs[0]["event"] == "synthetic_test_error" and errs[0]["level"] == "ERROR"
    # reserved metrics exporter interface
    assert isinstance(get_metrics_exporter("null"), NullMetricsExporter)
    assert get_metrics_exporter("null").export({"a": 1}) == ""
    snap = collect_health(store, "all", paper_store=ps, now=now)
    out = get_metrics_exporter("json").export(snap)
    assert isinstance(get_metrics_exporter("json"), JsonMetricsExporter)
    assert json.loads(out)["schema"] == "quantlab.health.v1"


def test_observability_cli_health_logs_trace(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    store, ps, prov, target, now, res = _run_day(tmp_path)
    args = ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir)]
    runner = CliRunner()
    r = runner.invoke(app, [*args, "health", "all", "--json"])
    assert r.exit_code == 0, r.output
    h = json.loads(r.output)
    assert h["schema"] == "quantlab.health.v1" and h["overall_state"] in HEALTH_STATES
    for sub in ("data", "forward", "paper", "scheduler", "account"):
        rs = runner.invoke(app, [*args, "health", sub, "--json"])
        assert rs.exit_code == 0, (sub, rs.output)
        assert json.loads(rs.output)["section"] == sub
    rl = runner.invoke(app, [*args, "logs", "list", "--trace-id", res["trace_id"], "--json"])
    assert rl.exit_code == 0, rl.output
    assert len(json.loads(rl.output)) >= 10
    rs2 = runner.invoke(app, [*args, "logs", "show", "--trace-id", res["trace_id"], "--json"])
    assert rs2.exit_code == 0 and json.loads(rs2.output)["trace_id"] == res["trace_id"]
    re_ = runner.invoke(app, [*args, "logs", "errors", "--json"])
    assert re_.exit_code == 0 and isinstance(json.loads(re_.output), list)
    rt = runner.invoke(app, [*args, "trace", "show", "--trace-id", res["trace_id"], "--json"])
    assert rt.exit_code == 0, rt.output
    tl = json.loads(rt.output)
    assert tl["trace_id"] == res["trace_id"] and tl["n_entries"] >= 10
    # export metrics via reserved json exporter (non-json path includes exported JSON)
    rx = runner.invoke(app, [*args, "health", "all", "--json", "--exporter", "json"])
    assert rx.exit_code == 0 and json.loads(rx.output)["schema"] == "quantlab.health.v1"
