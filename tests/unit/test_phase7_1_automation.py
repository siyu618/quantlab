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
    assert calls2 and all(ds in ("stock_bars", "index_bars", "reference", "status_snapshot") for _, ds in calls2)
    assert any(ds == "index_bars" for _, ds in calls2)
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


def test_production_shaped_isolated_missing_symbols_auto_recover(tmp_path: Path) -> None:
    """P0-1 regression: isolated recently-traded missing symbols do not deadlock readiness/automation."""
    import polars as pl

    from quantlab.config import Settings
    from quantlab.operations.readiness import assess_readiness
    from quantlab.storage.store import DataStore, partition_key_for, write_parquet_atomic

    base = dt.date(2026, 12, 29)
    prev_days = [base - dt.timedelta(days=k) for k in range(1, 6)]
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "art"))
    store.init()
    n_syms = 700
    syms = [f"{i:06d}" for i in range(1, n_syms + 1)]
    missing = set(syms[:3])  # 3 recently-traded symbols absent on base (ratio 3/700 <= 0.005)
    cal = sorted(prev_days + [base])
    write_parquet_atomic(pl.DataFrame({"trade_date": cal}, schema={"trade_date": pl.Date}), store.standard_path("trade_calendar", partition_key_for("trade_calendar")))
    write_parquet_atomic(pl.DataFrame({
        "symbol": syms, "name": [f"SIM{s}" for s in syms], "exchange": ["SZ"] * n_syms, "board": ["main"] * n_syms,
        "list_date": [base - dt.timedelta(days=900)] * n_syms, "as_of_date": [base] * n_syms, "source": ["synthetic_test:prod_shape"] * n_syms,
    }), store.standard_path("stock_list", partition_key_for("stock_list")))
    write_parquet_atomic(pl.DataFrame(schema={"symbol": pl.String, "name": pl.String, "exchange": pl.String, "list_date": pl.Date, "delist_date": pl.Date, "source": pl.String}), store.standard_path("delistings", partition_key_for("delistings")))
    for i, s in enumerate(syms):
        rows = []
        for d in cal:
            if d == base and s in missing:
                continue
            rows.append({"symbol": s, "date": d, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0 + i * 0.001, "volume": 1000.0, "amount": 10000.0, "pct_chg_pct": None, "turnover_rate_pct": None, "source": "synthetic_test:prod_shape"})
        write_parquet_atomic(pl.DataFrame(rows, schema={"symbol": pl.String, "date": pl.Date, "open": pl.Float64, "high": pl.Float64, "low": pl.Float64, "close": pl.Float64, "volume": pl.Float64, "amount": pl.Float64, "pct_chg_pct": pl.Float64, "turnover_rate_pct": pl.Float64, "source": pl.String}), store.standard_path("stock_bars", partition_key_for("stock_bars", symbol=s)))
    for idx, s in enumerate(("000300", "000905", "000852", "932000")):
        write_parquet_atomic(pl.DataFrame([{"symbol": s, "date": base, "open": 3000.0 + idx, "high": 3010.0, "low": 2990.0, "close": 3005.0 + idx, "volume": 1e7, "amount": 1e10, "pct_chg_pct": None, "turnover_rate_pct": None, "source": "synthetic_test:prod_shape"}], schema={"symbol": pl.String, "date": pl.Date, "open": pl.Float64, "high": pl.Float64, "low": pl.Float64, "close": pl.Float64, "volume": pl.Float64, "amount": pl.Float64, "pct_chg_pct": pl.Float64, "turnover_rate_pct": pl.Float64, "source": pl.String}), store.standard_path("index_bars", partition_key_for("index_bars", symbol=s)))
    for s in syms[:5]:
        write_parquet_atomic(pl.DataFrame([{"symbol": s, "effective_date": dt.date(1900, 1, 1), "hfq_factor": 1.0, "source": "synthetic_test:prod_shape"}]), store.standard_path("adj_factors", partition_key_for("adj_factors", symbol=s)))
        write_parquet_atomic(pl.DataFrame([{"symbol": s, "ex_date": base, "cash_dividend_per_share": 0.0, "bonus_shares_per_share": 0.0, "transfer_shares_per_share": 0.0, "record_date": None, "pay_date": None, "plan_progress": "synthetic", "source": "synthetic_test:prod_shape"}]), store.standard_path("stock_dividends", partition_key_for("stock_dividends", symbol=s)))
    rd = assess_readiness(store, base, now=dt.datetime.combine(base, dt.time(22, 0), tzinfo=CST))
    sb = rd["datasets"]["stock_bars"]
    assert sb["readiness_status"] == "READY", sb["reason"]
    assert set(sb["missing_symbols"]) == missing  # missing still detected/reported
    assert set(sb["extra"]["non_trading_candidate_symbols"]) == missing  # reported, status not fabricated
    assert sb["extra"]["blocking_missing_symbols"] == []
    assert sb["suspended_symbols"] == []
    # partial provider failure affecting many recently-traded symbols still blocks (no weakening)
    for s in syms[3:150]:
        pth = store.standard_path("stock_bars", partition_key_for("stock_bars", symbol=s))
        df = pl.read_parquet(pth)
        write_parquet_atomic(df.filter(pl.col("date") != base), pth)
    rd_bad = assess_readiness(store, base, now=dt.datetime.combine(base, dt.time(22, 0), tzinfo=CST))
    assert rd_bad["datasets"]["stock_bars"]["readiness_status"] == "PARTIAL"
    assert len(rd_bad["datasets"]["stock_bars"]["extra"]["blocking_missing_symbols"]) >= 100


def test_update_result_partial_and_nonretryable_semantics_and_default_updater(monkeypatch, tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    day = prov.dates[300]
    calls: list[tuple[str, float]] = []
    sleeps: list[float] = []

    def partial_then_ok(d, ds):
        calls.append((ds, 0.0))
        if len(calls) == 1:
            return {"dataset": ds, "status": "partial", "counts": {"failed": 2, "partial": 1}}
        return {"dataset": ds, "status": "succeeded", "counts": {}}

    r = __import__("quantlab.operations.readiness", fromlist=["run_incremental_update"]).run_incremental_update(
        store, day, partial_then_ok, datasets=("stock_bars",), max_attempts=3, base_delay_s=1.5, sleep_fn=sleeps.append,
    )
    assert r["all_ok"] is True and r["n_attempts"] == 2 and sleeps == [1.5]
    # non-retryable result stops immediately
    calls2 = []
    r2 = __import__("quantlab.operations.readiness", fromlist=["run_incremental_update"]).run_incremental_update(
        store, day, lambda d, ds: (calls2.append(ds) or {"status": "failed", "counts": {"failed": 1}, "retryable": False}),
        datasets=("stock_bars",), max_attempts=3, sleep_fn=lambda _: None,
    )
    assert r2["all_ok"] is False and r2["n_attempts"] == 1 and len(calls2) == 1
    assert r2["datasets"]["stock_bars"]["attempts"][0]["retryable"] is False
    # real make_default_updater path: returned partial summary triggers retry with failed_only=True
    from quantlab.operations.automation import make_default_updater

    ups: list[dict] = []

    def fake_run_sync_all(store_arg, provider, opts, today_fn=None):
        ups.append({"failed_only": opts.failed_only, "datasets": list(opts.datasets), "end": str(opts.end)})
        if len(ups) == 1:
            return {"job_id": "j1", "status": "partial", "counts": {"failed": 2}, "finished_at": "2026-12-29T17:00:00+08:00", "state": {"elapsed_s": 1.0}}
        return {"job_id": "j2", "status": "succeeded", "counts": {"succeeded": 3}, "finished_at": "2026-12-29T17:01:00+08:00", "state": {"elapsed_s": 0.5}}

    import quantlab.data.fullmarket as fm

    monkeypatch.setattr(fm, "run_sync_all", fake_run_sync_all)
    updater = make_default_updater(store)
    res1 = updater(day, "index_bars")
    assert res1["status"] == "partial" and res1["failed_tasks"] == 2
    res2 = updater(day, "index_bars")
    assert res2["status"] == "succeeded" and ups[0]["failed_only"] is False and ups[1]["failed_only"] is True
    # updating reference/status datasets is supported by the updater mapping
    res3 = updater(day, "status_snapshot")
    assert res3["dataset"] == "status_snapshot" and ups[-1]["datasets"] == ["status_snapshot"]
    updater(day, "reference")
    assert ups[-1]["datasets"] == ["reference"]
    # P2-R1 cross-day: a new trading day's first attempt is NOT failed_only
    updater_day2 = make_default_updater(store)
    ups2: list[dict] = []

    def fake2(store_arg, provider, opts, today_fn=None):
        ups2.append({"failed_only": opts.failed_only, "end": str(opts.end), "datasets": list(opts.datasets)})
        return {"job_id": "j3", "status": "succeeded", "counts": {"succeeded": 1}, "finished_at": "2026-12-30T17:00:00+08:00", "state": {"elapsed_s": 0.1}}

    monkeypatch.setattr(fm, "run_sync_all", fake2)
    r_d2 = updater_day2(day + dt.timedelta(days=1), "stock_bars")
    assert r_d2["status"] == "succeeded" and ups2[0]["failed_only"] is False
    assert ups2[0]["end"] == str(day + dt.timedelta(days=1))
    # P2-R2 explicit retryable classification (not tautological)
    ups3: list[dict] = []

    def fake3(store_arg, provider, opts, today_fn=None):
        ups3.append({"failed_only": opts.failed_only})
        if len(ups3) == 1:
            return {"job_id": "j4", "status": "failed", "counts": {}, "retryable": False, "finished_at": "2026-12-30T17:00:00+08:00", "state": {}}
        return {"job_id": "j5", "status": "weird_unknown", "counts": {}, "finished_at": "2026-12-30T17:00:00+08:00", "state": {}}

    monkeypatch.setattr(fm, "run_sync_all", fake3)
    u3 = make_default_updater(store)
    res_nr = u3(day, "stock_bars")
    assert res_nr["status"] == "failed" and res_nr["retryable"] is False
    # unknown status is treated as non-retryable failure
    u4 = make_default_updater(store)
    ups3.clear()
    # first call returns failed retryable false -> still call once; test unknown with fresh fake
    def fake4(store_arg, provider, opts, today_fn=None):
        return {"job_id": "j6", "status": "weird_unknown", "counts": {}, "finished_at": "2026-12-30T17:00:00+08:00", "state": {}}

    monkeypatch.setattr(fm, "run_sync_all", fake4)
    res_unknown = u4(day, "stock_bars")
    assert res_unknown["status"] == "failed" and res_unknown["retryable"] is False
    # partial with failed task count is retryable
    def fake5(store_arg, provider, opts, today_fn=None):
        return {"job_id": "j7", "status": "partial", "counts": {"failed": 1}, "finished_at": "2026-12-30T17:00:00+08:00", "state": {}}

    monkeypatch.setattr(fm, "run_sync_all", fake5)
    res_partial = make_default_updater(store)(day, "stock_bars")
    assert res_partial["status"] == "partial" and res_partial["retryable"] is True


def _make_prod_shape_store(tmp_path: Path, *, n_syms: int = 700, missing_count: int = 5):
    """Production-shaped isolated fixture: n_syms symbols, missing_count recently-traded symbols absent on base day."""
    import polars as pl

    from quantlab.config import Settings
    from quantlab.storage.store import DataStore, partition_key_for, write_parquet_atomic

    base = dt.date(2026, 12, 29)
    prev_days = [base - dt.timedelta(days=k) for k in range(1, 6)]
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "art"))
    store.init()
    syms = [f"{i:06d}" for i in range(1, n_syms + 1)]
    missing = set(syms[:missing_count])
    trailing: list[dt.date] = []
    d = base + dt.timedelta(days=1)
    while len(trailing) < 20:
        if d.weekday() < 5:
            trailing.append(d)
        d += dt.timedelta(days=1)
    cal = sorted(prev_days + [base])
    calendar_all = sorted(prev_days + [base] + trailing)
    write_parquet_atomic(pl.DataFrame({"trade_date": calendar_all}, schema={"trade_date": pl.Date}), store.standard_path("trade_calendar", partition_key_for("trade_calendar")))
    write_parquet_atomic(pl.DataFrame({
        "symbol": syms, "name": [f"SIM{s}" for s in syms], "exchange": ["SZ"] * n_syms, "board": ["main"] * n_syms,
        "list_date": [base - dt.timedelta(days=900)] * n_syms, "as_of_date": [base] * n_syms, "source": ["synthetic_test:prod_shape"] * n_syms,
    }), store.standard_path("stock_list", partition_key_for("stock_list")))
    write_parquet_atomic(pl.DataFrame(schema={"symbol": pl.String, "name": pl.String, "exchange": pl.String, "list_date": pl.Date, "delist_date": pl.Date, "source": pl.String}), store.standard_path("delistings", partition_key_for("delistings")))
    schema = {"symbol": pl.String, "date": pl.Date, "open": pl.Float64, "high": pl.Float64, "low": pl.Float64, "close": pl.Float64, "volume": pl.Float64, "amount": pl.Float64, "pct_chg_pct": pl.Float64, "turnover_rate_pct": pl.Float64, "source": pl.String}
    frames: dict[str, pl.DataFrame] = {}
    for i, s in enumerate(syms):
        rows = []
        for d in cal:
            rows.append({"symbol": s, "date": d, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0 + i * 0.001, "volume": 1000.0, "amount": 10000.0, "pct_chg_pct": None, "turnover_rate_pct": None, "source": "synthetic_test:prod_shape"})
        frames[s] = pl.DataFrame(rows, schema=schema)
        to_write = frames[s].filter(pl.col("date") != base) if s in missing else frames[s]
        write_parquet_atomic(to_write, store.standard_path("stock_bars", partition_key_for("stock_bars", symbol=s)))
    idx_schema = schema
    for idx, s in enumerate(("000300", "000905", "000852", "932000")):
        write_parquet_atomic(pl.DataFrame([{"symbol": s, "date": base, "open": 3000.0 + idx, "high": 3010.0, "low": 2990.0, "close": 3005.0 + idx, "volume": 1e7, "amount": 1e10, "pct_chg_pct": None, "turnover_rate_pct": None, "source": "synthetic_test:prod_shape"}], schema=idx_schema), store.standard_path("index_bars", partition_key_for("index_bars", symbol=s)))
    for s in syms[:30]:
        write_parquet_atomic(pl.DataFrame([
            {"symbol": s, "effective_date": dt.date(1900, 1, 1), "hfq_factor": 1.0, "source": "synthetic_test:prod_shape"},
            {"symbol": s, "effective_date": base, "hfq_factor": 1.0, "source": "synthetic_test:prod_shape"},
        ]), store.standard_path("adj_factors", partition_key_for("adj_factors", symbol=s)))
        write_parquet_atomic(pl.DataFrame([{"symbol": s, "ex_date": base, "cash_dividend_per_share": 0.0, "bonus_shares_per_share": 0.0, "transfer_shares_per_share": 0.0, "record_date": None, "pay_date": None, "plan_progress": "synthetic", "source": "synthetic_test:prod_shape"}]), store.standard_path("stock_dividends", partition_key_for("stock_dividends", symbol=s)))
    return store, syms, base, cal, frames


def _restore_missing(store, frames, symbols):
    from quantlab.storage.store import partition_key_for, write_parquet_atomic

    for s in symbols:
        write_parquet_atomic(frames[s], store.standard_path("stock_bars", partition_key_for("stock_bars", symbol=s)))


def test_p1_5_partial_coverage_is_never_ready_and_blocks_trading(tmp_path: Path) -> None:
    """P1-5: stock_bars PARTIAL (even 0.99 coverage) must not bypass readiness -> no trades."""
    from quantlab.operations.readiness import assess_readiness
    from quantlab.paper.pipeline import DailyPipeline
    from quantlab.paper.protocol import latest_protocol

    false_readiness = {"datasets": {
        "stock_bars": {"readiness_status": "PARTIAL", "coverage_ratio": 0.99},
        "index_bars": {"readiness_status": "READY", "coverage_ratio": 1.0},
        "trade_calendar": {"readiness_status": "READY", "coverage_ratio": 1.0},
    }}
    assert DailyPipeline._core_ready(None, false_readiness) is False
    false_readiness["datasets"]["stock_bars"]["coverage_ratio"] = 0.979
    assert DailyPipeline._core_ready(None, false_readiness) is False
    false_readiness["datasets"]["stock_bars"]["readiness_status"] = "READY"
    assert DailyPipeline._core_ready(None, false_readiness) is True
    # 5 missing of 700 => coverage 0.992857 >= old 0.98 threshold, but blocking PARTIAL (>0.5%)
    store, syms, base, cal, frames = _make_prod_shape_store(tmp_path, n_syms=700, missing_count=5)
    ps, _, _ = make_paper_env(store, effective_from=base, paper_path=tmp_path / "art" / "paper" / "paper.sqlite")
    for sid in ["low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30", "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control", "random_top30_seed20260101"]:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[-2], target_date=base, targets={"000010": 0.5, "000011": 0.5}, mode="FORWARD_PAPER")
    rd = assess_readiness(store, base, now=dt.datetime.combine(base, dt.time(22, 0), tzinfo=CST))
    sb = rd["datasets"]["stock_bars"]
    assert sb["readiness_status"] == "PARTIAL" and sb["coverage_ratio"] > 0.98
    assert sb["extra"]["blocking_missing_count"] == 5
    pipe = DailyPipeline(store, paper_store=ps, mode="FORWARD_PAPER", protocol=latest_protocol(ps), config=PipelineConfig(compute_signals=False, allow_before_close=True))
    r1 = pipe.run(run_date=base)
    assert r1["status"] == "WAITING_FOR_DATA"
    assert {s["step_no"]: s["status"] for s in r1["steps"]}[2] == "WAITING_FOR_DATA"
    assert ps.scalar("SELECT COUNT(*) FROM orders") == 0 and ps.scalar("SELECT COUNT(*) FROM trades") == 0
    # updater restores missing 5 -> same run resumes and trades
    def updater(d, ds):
        if ds == "stock_bars":
            _restore_missing(store, frames, list(syms[:5]))
        return {"dataset": ds, "status": "succeeded"}

    r2 = run_daily_automation(
        store, run_date=base, mode="forward", paper_store=ps, auto_update=True, updater=updater,
        compute_signals=False, update_sleep_fn=lambda _: None, auto_catch_up=False, post_run=False,
        allow_before_close=True,
    )
    assert r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS") and r2["run_id"] == r1["run_id"]
    assert ps.scalar("SELECT COUNT(*) FROM trades") > 0


def test_p1_5_partial_progress_saved_resumable_without_trading(tmp_path: Path) -> None:
    """P1-5 + C recovery: partial update progress is saved, no trading while still PARTIAL, then completes."""
    store, syms, base, cal, frames = _make_prod_shape_store(tmp_path, n_syms=700, missing_count=20)
    ps, _, _ = make_paper_env(store, effective_from=base, paper_path=tmp_path / "art" / "paper" / "paper.sqlite")
    for sid in ["low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30", "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control", "random_top30_seed20260101"]:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[-2], target_date=base, targets={"000010": 0.5, "000011": 0.5}, mode="FORWARD_PAPER")
    state = {"phase": 0}

    def updater_partial(d, ds):
        if ds == "stock_bars":
            names = list(syms[:10]) if state["phase"] == 0 else list(syms[10:20])
            state["phase"] += 1
            _restore_missing(store, frames, names)
        return {"dataset": ds, "status": "succeeded"}

    r1 = run_daily_automation(
        store, run_date=base, mode="forward", paper_store=ps, auto_update=True, updater=updater_partial,
        compute_signals=False, update_sleep_fn=lambda _: None, auto_catch_up=False, post_run=False,
        allow_before_close=True,
    )
    assert r1["status"] == "WAITING_FOR_DATA"
    assert ps.scalar("SELECT COUNT(*) FROM orders") == 0 and ps.scalar("SELECT COUNT(*) FROM trades") == 0
    # first 10 restored bars persisted (progress saved) but 10/700 blocking missing remain
    import polars as pl

    from quantlab.storage.store import partition_key_for
    for s in list(syms[:10]):
        df = pl.read_parquet(store.standard_path("stock_bars", partition_key_for("stock_bars", symbol=s)))
        assert df.filter(pl.col("date") == base).height == 1
    rd = __import__("quantlab.operations.readiness", fromlist=["assess_readiness"]).assess_readiness(store, base)
    assert rd["datasets"]["stock_bars"]["readiness_status"] == "PARTIAL" and rd["datasets"]["stock_bars"]["extra"]["blocking_missing_count"] == 10
    r2 = run_daily_automation(
        store, run_date=base, mode="forward", paper_store=ps, auto_update=True, updater=updater_partial,
        compute_signals=False, update_sleep_fn=lambda _: None, auto_catch_up=False, post_run=False,
        allow_before_close=True,
    )
    assert r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS") and r2["run_id"] == r1["run_id"]
    assert ps.scalar("SELECT COUNT(*) FROM trades") > 0


def test_waiting_day_extra_lists_are_normalized(tmp_path: Path) -> None:
    """P2-R7: WAITING/stale days keep readiness extras compact (counts, not repeated full lists)."""
    from quantlab.operations.readiness import assess_readiness
    store, syms, base, cal, frames = _make_prod_shape_store(tmp_path, n_syms=700, missing_count=0)
    # append a future calendar trading day with no bars at all -> WAITING_FOR_PROVIDER
    import polars as pl

    from quantlab.storage.store import partition_key_for, write_parquet_atomic
    future = dt.date(2026, 12, 30)
    cal_df = pl.read_parquet(store.standard_path("trade_calendar", partition_key_for("trade_calendar")))
    write_parquet_atomic(pl.concat([cal_df, pl.DataFrame({"trade_date": [future]}, schema={"trade_date": pl.Date})]), store.standard_path("trade_calendar", partition_key_for("trade_calendar")))
    rd = assess_readiness(store, future, now=dt.datetime.combine(future, dt.time(12, 0), tzinfo=CST))
    sb = rd["datasets"]["stock_bars"]
    assert sb["readiness_status"] == "WAITING_FOR_PROVIDER"
    assert sb["extra"]["non_trading_candidate_symbols"] == [] and sb["extra"]["blocking_missing_symbols"] == [] and sb["extra"]["unexplained_missing_symbols"] == []
    assert sb["extra"]["missing_count_total"] == 700 and sb["extra"]["non_trading_candidate_count"] == 0
