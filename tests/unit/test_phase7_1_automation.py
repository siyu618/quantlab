"""Phase 7.1 daily automation loop + WAITING_FOR_DATA recovery tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
import time
from pathlib import Path

import polars as pl

from quantlab.operations.automation import run_daily_automation, run_with_lock
from quantlab.operations.readiness import assess_readiness
from quantlab.paper.pipeline import DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from quantlab.paper.scheduler import SingleInstanceLock, lock_path
from quantlab.paper.util import CST
from quantlab.storage.store import partition_key_for, write_parquet_atomic
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _freeze_all(ps, *, signal_date, target_date, targets=None, mode="FORWARD_PAPER"):
    targets = targets or {"000001": 0.5, "000002": 0.5}
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=signal_date, target_date=target_date, targets=targets, mode=mode)


def _snapshot_partitions(store, dataset, symbols):
    out = {}
    for s in symbols:
        p = store.standard_path(dataset, partition_key_for(dataset, symbol=s))
        out[s] = pl.read_parquet(p)
    return out


def _drop_day_frames(store, dataset, frames, day):
    for s, df in frames.items():
        p = store.standard_path(dataset, partition_key_for(dataset, symbol=s))
        write_parquet_atomic(df.filter(pl.col("date") != day), p)


def _restore_frames(store, dataset, frames):
    for s, df in frames.items():
        p = store.standard_path(dataset, partition_key_for(dataset, symbol=s))
        write_parquet_atomic(df, p)


def _make_fake_updater(store, stock_frames, index_frames, *, fail_index_times=0, calls=None):
    state = {"fail_index": fail_index_times}
    calls = calls if calls is not None else []

    def updater(day, ds):
        calls.append((day.isoformat(), ds))
        if ds == "stock_bars":
            _restore_frames(store, "stock_bars", stock_frames)
            return {"dataset": "stock_bars", "status": "succeeded", "provider_publish_time": "2025-02-25T17:30:00+08:00", "latency_s": 0.1}
        if ds == "index_bars":
            if state["fail_index"] > 0:
                state["fail_index"] -= 1
                raise TimeoutError("index provider timeout")
            _restore_frames(store, "index_bars", index_frames)
            return {"dataset": "index_bars", "status": "succeeded", "provider_publish_time": "2025-02-25T18:00:00+08:00", "latency_s": 0.2}
        return {"dataset": ds, "status": "succeeded"}

    return updater, calls


def _run(store, ps, day, **kw):
    kw.setdefault("allow_before_close", True)
    kw.setdefault("update_sleep_fn", lambda _: None)
    return run_daily_automation(
        store, run_date=day, mode="forward", paper_store=ps,
        compute_signals=False, **kw,
    )


def test_waiting_for_data_four_run_recovery_idempotent(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _freeze_all(ps, signal_date=cal[299], target_date=target)
    stock_frames = _snapshot_partitions(store, "stock_bars", prov.symbols)
    index_frames = _snapshot_partitions(store, "index_bars", prov.index_symbols)
    _drop_day_frames(store, "stock_bars", stock_frames, target)
    _drop_day_frames(store, "index_bars", index_frames, target)
    # Run 1: missing data, auto update disabled -> WAITING_FOR_DATA, no orders/trades
    r1 = _run(store, ps, target, auto_update=False)
    assert r1["status"] == "WAITING_FOR_DATA"
    st1 = {s["step_no"]: s["status"] for s in r1["steps"]}
    assert st1[1] == "COMPLETED" and st1[2] == "WAITING_FOR_DATA"
    assert ps.scalar("SELECT COUNT(*) FROM orders") == 0
    assert ps.scalar("SELECT COUNT(*) FROM trades") == 0
    assert ps.scalar("SELECT COUNT(*) FROM nav_history") == 0
    run_id = r1["run_id"]
    # Run 2: partial progress saved: stock bars arrive, index provider transient failure
    _restore_frames(store, "stock_bars", stock_frames)
    updater, calls = _make_fake_updater(store, stock_frames, index_frames, fail_index_times=3)
    r2 = _run(store, ps, target, auto_update=True, updater=updater, update_max_attempts=2)
    assert r2["status"] == "WAITING_FOR_DATA"
    assert r2["run_id"] == run_id  # same run resumed
    st2 = {s["step_no"]: s["status"] for s in r2["steps"]}
    assert st2[2] == "NEEDS_UPDATE"
    assert st2[3] == "WAITING_FOR_DATA"
    # progress saved: stock readiness READY, index still missing rows
    rd = assess_readiness(store, target)
    assert rd["datasets"]["stock_bars"]["readiness_status"] == "READY"
    assert rd["datasets"]["index_bars"]["readiness_status"] != "READY"
    assert any(ds == "index_bars" for _, ds in calls)
    assert ps.scalar("SELECT COUNT(*) FROM orders") == 0
    assert ps.scalar("SELECT COUNT(*) FROM trades") == 0
    # Run 3: index provider recovers -> same run resumes through fills/settlement/attribution
    updater2, calls2 = _make_fake_updater(store, stock_frames, index_frames, fail_index_times=0)
    r3 = _run(store, ps, target, auto_update=True, updater=updater2)
    assert r3["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert r3["run_id"] == run_id
    st3 = {s["step_no"]: s["status"] for s in r3["steps"]}
    assert st3[3] == "COMPLETED"
    assert st3[7] == "COMPLETED" and st3[9] == "COMPLETED" and st3[16] == "COMPLETED"
    assert calls2 and all(ds in ("stock_bars", "index_bars") for _, ds in calls2)
    n_orders = ps.scalar("SELECT COUNT(*) FROM orders")
    n_trades = ps.scalar("SELECT COUNT(*) FROM trades")
    n_ledger = ps.scalar("SELECT COUNT(*) FROM ledger")
    n_nav = ps.scalar("SELECT COUNT(*) FROM nav_history")
    n_pred = ps.scalar("SELECT COUNT(*) FROM paper_predictions")
    assert n_orders > 0 and n_trades > 0 and n_nav > 0
    # attribution computed
    assert ps.scalar("SELECT COUNT(*) FROM attribution WHERE trading_date=?", (target.isoformat(),)) > 0
    assert r3.get("post_run", {}).get("audit", {}).get("ok") is True
    assert Path(r3["post_run"]["dashboard"]["html"]).exists()
    # Run 4: repeated trigger fully idempotent
    r4 = _run(store, ps, target, auto_update=True, updater=updater2)
    for table, before in (("orders", n_orders), ("trades", n_trades), ("ledger", n_ledger), ("nav_history", n_nav), ("paper_predictions", n_pred)):
        assert ps.scalar(f"SELECT COUNT(*) FROM {table}") == before, table
    assert r4["run_id"] == run_id
    assert ps.scalar("SELECT COUNT(*) FROM trades") == n_trades
    au = DailyPipeline(store, paper_store=ps, mode="FORWARD_PAPER", protocol=latest_protocol(ps), config=PipelineConfig(compute_signals=False)).audit(run_id=run_id)
    assert au["ok"], au["issues"]


def test_auto_update_full_chain_when_data_missing(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _freeze_all(ps, signal_date=cal[299], target_date=target)
    stock_frames = _snapshot_partitions(store, "stock_bars", prov.symbols)
    index_frames = _snapshot_partitions(store, "index_bars", prov.index_symbols)
    _drop_day_frames(store, "stock_bars", stock_frames, target)
    _drop_day_frames(store, "index_bars", index_frames, target)
    updater, calls = _make_fake_updater(store, stock_frames, index_frames)
    r = _run(store, ps, target, auto_update=True, updater=updater)
    assert r["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    st = {s["step_no"]: s["status"] for s in r["steps"]}
    assert st[1] == "COMPLETED" and st[2] == "NEEDS_UPDATE" and st[3] == "COMPLETED"
    assert ("stock_bars" in [ds for _, ds in calls]) and ("index_bars" in [ds for _, ds in calls])
    # data update chain order: stock first then index
    first_stock = next(i for i, (_, ds) in enumerate(calls) if ds == "stock_bars")
    first_index = next(i for i, (_, ds) in enumerate(calls) if ds == "index_bars")
    assert first_stock < first_index
    assert ps.scalar("SELECT COUNT(*) FROM trades") > 0
    # structured logs contain trace_id and data_update stage
    from quantlab.operations.logs import read_logs, trace_timeline

    logs = read_logs(store, limit=0)
    assert any(e.get("trace_id") == r["trace_id"] for e in logs)
    tl = trace_timeline(store, r["trace_id"])
    assert tl["n_entries"] >= 5


def test_market_time_check_blocks_before_close(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _freeze_all(ps, signal_date=cal[299], target_date=target)
    early = lambda: dt.datetime.combine(target, dt.time(10, 0), tzinfo=CST)  # noqa: E731
    r = _run(store, ps, target, auto_update=False, now_fn=early, allow_before_close=False)
    assert r["status"] == "WAITING_FOR_MARKET_CLOSE"
    st = {s["step_no"]: s["status"] for s in r["steps"]}
    assert st[1] == "WAITING_FOR_MARKET_CLOSE"
    assert ps.scalar("SELECT COUNT(*) FROM trades") == 0
    assert ps.scalar("SELECT COUNT(*) FROM orders") == 0
    late = lambda: dt.datetime.combine(target, dt.time(16, 30), tzinfo=CST)  # noqa: E731
    r2 = _run(store, ps, target, auto_update=False, now_fn=late, allow_before_close=False)
    assert r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert ps.scalar("SELECT COUNT(*) FROM trades") > 0


def test_crash_failure_resume_without_duplicate_orders_and_missing_days(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, protocol, _ = make_paper_env(store, effective_from=target)
    _freeze_all(ps, signal_date=cal[299], target_date=target)
    pipe = DailyPipeline(store, paper_store=ps, mode="FORWARD_PAPER", protocol=protocol, config=PipelineConfig(compute_signals=False, allow_before_close=True))
    orig = pipe._step7_executions

    def boom(rc):
        raise RuntimeError("simulated crash during execution")

    pipe._step7_executions = boom
    r1 = pipe.run(run_date=target)
    assert r1["status"] == "FAILED"
    st1 = {s["step_no"]: s["status"] for s in r1["steps"]}
    assert st1[6] == "COMPLETED" and st1[7] == "FAILED"
    # orders were created before crash, no fills
    n_orders = ps.scalar("SELECT COUNT(*) FROM orders")
    assert n_orders > 0
    assert ps.scalar("SELECT COUNT(*) FROM trades") == 0
    # resume after crash: step6 skipped (no duplicate orders), step7 fills
    pipe._step7_executions = orig
    r2 = pipe.run(run_date=target)
    assert r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert ps.scalar("SELECT COUNT(*) FROM orders") == n_orders
    n_trades = ps.scalar("SELECT COUNT(*) FROM trades")
    assert n_trades > 0
    # leave a RUNNING step (process kill) and rerun -> idempotent
    with ps.transaction() as con:
        con.execute("UPDATE run_steps SET status='RUNNING' WHERE run_id=? AND step_no=7", (r1["run_id"],))
    r3 = pipe.run(run_date=target)
    assert r3["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert ps.scalar("SELECT COUNT(*) FROM trades") == n_trades
    assert ps.scalar("SELECT COUNT(*) FROM orders") == n_orders


def test_missed_days_catch_up_and_missed_signal(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    day0, day1, day2 = cal[270], cal[271], cal[272]
    ps, _, _ = make_paper_env(store, effective_from=day0)
    _freeze_all(ps, signal_date=cal[269], target_date=day0)
    r0 = _run(store, ps, day0, auto_update=False)
    assert r0["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert ps.scalar("SELECT COUNT(*) FROM daily_runs WHERE run_date=?", (day0.isoformat(),)) == 1
    # missed two days, resolved via catch-up; no frozen prediction for due strategies -> MISSED_SIGNAL warnings
    rc = _run(store, ps, day2, auto_update=False, catch_up=True, catch_up_from=day1.isoformat())
    assert rc["status"] == "CATCH_UP_DONE"
    assert rc["dates"] == [day1.isoformat(), day2.isoformat()]
    runs = ps.fetchall("SELECT run_date, status FROM daily_runs WHERE mode='FORWARD_PAPER' AND run_date IN (?,?) ORDER BY run_date", (day1.isoformat(), day2.isoformat()))
    assert len(runs) == 2
    steps6 = ps.fetchall("SELECT outputs_json FROM run_steps WHERE run_id IN (?,?) AND step_no=6", (f"day_forward_paper_{day1.strftime('%Y%m%d')}", f"day_forward_paper_{day2.strftime('%Y%m%d')}"))
    reasons = " ".join((s["outputs_json"] or "") for s in steps6)
    assert "MISSED_SIGNAL" in reasons or "no_signal" in reasons
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades")
    # re-running same target idempotent, no duplicate days
    rc2 = _run(store, ps, day2, auto_update=False, catch_up=True, catch_up_from=day1.isoformat())
    assert ps.scalar("SELECT COUNT(*) FROM daily_runs WHERE mode='FORWARD_PAPER'") == 3
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_before
    assert rc2["status"] in ("CATCH_UP_DONE", "COMPLETED", "COMPLETED_WITH_WARNINGS") or rc2.get("results") is not None


def test_duplicate_trigger_lock_and_sqlite_lock_contention(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)
    _freeze_all(ps, signal_date=cal[299], target_date=target)
    # duplicate scheduler trigger -> DUPLICATE_SKIPPED while lock held
    lock = SingleInstanceLock(lock_path(store))
    assert lock.acquire()
    try:
        res = run_with_lock(store, lambda: {"status": "SHOULD_NOT_RUN"}, trigger="test")
        assert res["status"] == "DUPLICATE_SKIPPED"
    finally:
        lock.release()
    # real concurrent triggers: only one executes
    executed = []
    started = threading.Event()

    def slow():
        started.set()
        executed.append(1)
        time.sleep(0.25)
        return {"status": "OK", "run_id": "x"}

    t = threading.Thread(target=lambda: executed.append(run_with_lock(store, slow, trigger="t1")["status"]))
    t.start()
    started.wait(timeout=2)
    second = run_with_lock(store, slow, trigger="t2")
    t.join()
    assert second["status"] == "DUPLICATE_SKIPPED"
    assert executed.count(1) == 1
    # SQLite lock contention: hold a write transaction briefly; pipeline waits and succeeds
    ps2 = DailyPipeline(store, paper_store=ps, mode="FORWARD_PAPER", protocol=latest_protocol(ps), config=PipelineConfig(compute_signals=False, allow_before_close=True))
    release = threading.Event()
    acquired = threading.Event()

    def holder():
        con = sqlite3.connect(str(ps.path), timeout=30.0)
        con.execute("BEGIN IMMEDIATE")
        acquired.set()
        release.wait(timeout=5.0)
        con.commit()
        con.close()

    th = threading.Thread(target=holder)
    th.start()
    acquired.wait(timeout=2)
    time.sleep(0.1)
    res = ps2.run(run_date=target)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    release.set()
    th.join()
    assert ps.scalar("SELECT COUNT(*) FROM trades") > 0


def test_daily_doctor_cli(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    store, prov = seed_long_store(tmp_path)
    target = prov.dates[300]
    make_paper_env(store, effective_from=target, paper_path=Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite")
    runner = CliRunner()
    args = ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir)]
    r = runner.invoke(app, [*args, "daily", "doctor", "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["schema"] == "quantlab.daily_doctor.v1"
    assert out["n_checks"] >= 6
    # dry-run and --no-update are accepted
    r2 = runner.invoke(app, [*args, "daily", "run", "--date", prov.dates[300].isoformat(), "--dry-run", "--no-update", "--json"])
    assert r2.exit_code == 0, r2.output
    plan = json.loads(r2.output)["plan"]
    assert plan["dry_run"] is True and "readiness" in plan and "market_time_check" in plan
    # run with --no-update on missing forward paper DB continues to wait cleanly
    r3 = runner.invoke(app, [*args, "daily", "run", "--date", prov.dates[300].isoformat(), "--no-update", "--json"])
    assert r3.exit_code == 0, r3.output
