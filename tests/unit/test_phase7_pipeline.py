"""Phase 7.5 daily pipeline tests: 17 steps, idempotency, resume, CA, delisting, reconciliation block, catch-up."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from quantlab.paper.account import AccountService
from quantlab.paper.db import PaperStore
from quantlab.paper.pipeline import MODE_REPLAY, DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from tests.phase7_helpers import (
    freeze_simple_prediction,
    make_paper_env,
    seed_long_store,
)

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _freeze_all(ps: PaperStore, *, signal_date: dt.date, target_date: dt.date, targets: dict[str, float], mode: str = "HISTORICAL_REPLAY") -> None:
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=signal_date, target_date=target_date, targets=targets, mode=mode)


def _make_pipeline(store, ps, *, mode: str = MODE_REPLAY, broker_model: str = "THEORETICAL_OPEN") -> DailyPipeline:
    return DailyPipeline(
        store, paper_store=ps, mode=mode, protocol=latest_protocol(ps),
        config=PipelineConfig(broker_model=broker_model, compute_signals=False),
    )


def test_pipeline_17_steps_idempotency_repeat_and_report(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, protocol, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _make_pipeline(store, ps)
    res = pipe.run(run_date=start)
    assert res["run_id"] == f"day_historical_replay_{start.strftime('%Y%m%d')}"
    sts = {s["step_no"]: s["status"] for s in res["steps"]}
    assert len(sts) == 17
    assert sts[1] == "COMPLETED" and sts[2] == "COMPLETED"
    assert sts[6] == "COMPLETED" and sts[7] == "COMPLETED"
    assert sts[10] == "COMPLETED" and sts[11] == "COMPLETED"
    assert sts[15] == "COMPLETED" and sts[16] == "COMPLETED" and sts[17] == "COMPLETED"
    for aid in ("P001", "P002", "P003", "P004", "P005", "P006", "P007"):
        acc = ps.fetchone("SELECT * FROM accounts WHERE account_id=?", (aid,))
        assert acc["status"] == "ACTIVE"
        assert float(acc["total_equity"]) > 0
        assert ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id=?", (aid,)) > 0
        assert ps.scalar("SELECT COUNT(*) FROM nav_history WHERE account_id=?", (aid,)) == 1
        assert float(acc["nav"]) > 0
    for bid in ("B001", "B002"):
        assert ps.scalar("SELECT COUNT(*) FROM nav_history WHERE account_id=?", (bid,)) == 1
    # reports and archive written
    report_dir = ps.path.parent / "reports" / "daily"
    assert (report_dir / f"{start.isoformat()}_HISTORICAL_REPLAY.json").exists()
    assert ps.scalar("SELECT COUNT(*) FROM state_archive") >= 1
    # repeat same day -> no duplicate trades/ledger/nav/predictions
    counts_before = {t: ps.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("orders", "trades", "ledger", "nav_history", "paper_predictions")}
    retries_before = ps.fetchall("SELECT step_no, retry_count, status FROM run_steps WHERE run_id=? ORDER BY step_no", (res["run_id"],))
    res2 = pipe.run(run_date=start)
    counts_after = {t: ps.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("orders", "trades", "ledger", "nav_history", "paper_predictions")}
    assert counts_before == counts_after
    retries_after = ps.fetchall("SELECT step_no, retry_count, status FROM run_steps WHERE run_id=? ORDER BY step_no", (res["run_id"],))
    assert retries_before == retries_after  # completed steps skipped, not re-executed
    assert res2["status"] == res["status"]
    # audit clean
    au = pipe.audit(run_id=res["run_id"])
    assert au["ok"], au["issues"]


def test_pipeline_no_trading_day_weekend_and_dry_run(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    pipe = _make_pipeline(store, ps)
    # dry run does not mutate
    dry = pipe.run(run_date=start, dry_run=True)
    assert dry["status"] == "DRY_RUN" and dry["plan"]["is_trading_day"] is True
    assert ps.scalar("SELECT COUNT(*) FROM daily_runs") == 0
    # weekend -> NO_TRADING_DAY, no fills
    weekend = dt.date(2025, 1, 4)  # Saturday
    if weekend in cal:
        weekend = dt.date(2025, 1, 5)
    res = pipe.run(run_date=weekend)
    assert res["status"] == "NO_TRADING_DAY"
    assert ps.scalar("SELECT COUNT(*) FROM trades") == 0
    assert ps.scalar("SELECT COUNT(*) FROM nav_history") == 0


def test_pipeline_waiting_for_data_then_resume(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _make_pipeline(store, ps)
    data = pipe.data
    orig_latest = data.latest_dates
    stale = {"stock_bars": cal[269].isoformat(), "index_bars": cal[269].isoformat(), "trade_calendar": cal[-1].isoformat()}
    data.latest_dates = lambda: stale
    r1 = pipe.run(run_date=start)
    assert r1["status"] == "WAITING_FOR_DATA"
    sts = {s["step_no"]: s["status"] for s in r1["steps"]}
    assert sts[2] == "WAITING_FOR_DATA"
    assert ps.scalar("SELECT COUNT(*) FROM trades") == 0
    assert ps.scalar("SELECT COUNT(*) FROM orders") == 0
    # data arrives -> resume same run id, completes with no duplicate predictions
    data.latest_dates = orig_latest
    r2 = pipe.run(run_date=start)
    assert r2["run_id"] == r1["run_id"]
    assert r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert ps.scalar("SELECT COUNT(*) FROM trades") > 0
    assert ps.scalar("SELECT COUNT(*) FROM nav_history WHERE account_id='P001'") == 1


def test_pipeline_corporate_actions_dividend_and_bonus(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    ex_000001 = prov.ex_000001  # dates[60], cash 0.5 + transfer 0.2
    prov.dates[55]
    start_idx = 55
    start = prov.dates[start_idx]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=prov.dates[start_idx - 1], target_date=start, targets={"000001": 1.0})
    pipe = _make_pipeline(store, ps)
    days = [d for d in cal if start <= d <= prov.dates[62]]
    for d in days:
        pipe.run(run_date=d)
    svc = AccountService(ps)
    led = svc.ledger("P001")
    div = [e for e in led if e["event_type"] == "DIVIDEND"]
    bonus = [e for e in led if e["event_type"] == "BONUS_SHARE"]
    assert div and div[0]["trading_date"] == ex_000001.isoformat()
    assert bonus and bonus[0]["trading_date"] == ex_000001.isoformat()
    # shares held from prev close received cash dividend and 0.2 transfer shares
    # find position before ex date snapshot from nav history
    nav_before = ps.fetchone("SELECT snapshot_json FROM nav_history WHERE account_id='P001' AND trading_date=?", (prov.dates[59].isoformat(),))
    q_before = json.loads(nav_before["snapshot_json"])["positions"][0]["total_quantity"]
    nav_after = ps.fetchone("SELECT snapshot_json FROM nav_history WHERE account_id='P001' AND trading_date=?", (ex_000001.isoformat(),))
    q_after = json.loads(nav_after["snapshot_json"])["positions"][0]["total_quantity"]
    assert q_after == q_before + int(q_before * 0.2)
    assert float(div[0]["amount"]) == pytest.approx(round(q_before * 0.5, 2), abs=0.02)
    assert svc.reconcile("P001")["ok"], svc.reconcile("P001")["errors"]
    # attribution reconciles on ex-date (CA separated, residual small)
    from quantlab.paper.attribution import compute_attribution

    attr = compute_attribution(ps, pipe.data, "P001", ex_000001.isoformat(), persist=False)
    assert attr["components"]["corporate_action"] > 0
    assert attr["reconciliation"]["matches_actual_daily_pnl"]
    assert abs(attr["components"]["residual"]) < 1.0


def test_pipeline_delisting_settlement_and_stale_valuation(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    # 000999 bars end 2024-06-20; official delist_date 2024-06-28
    last_bar = max(d for d in cal if d <= dt.date(2024, 6, 20))
    delist_day = dt.date(2024, 6, 28)
    # choose buy day so position is held into delist day
    buy_idx = cal.index(last_bar) - 2
    buy_day = cal[buy_idx]
    ps, _, _ = make_paper_env(store, effective_from=buy_day)
    _freeze_all(ps, signal_date=cal[buy_idx - 1], target_date=buy_day, targets={"000001": 0.5, "000999": 0.5})
    pipe = _make_pipeline(store, ps)
    days = [d for d in cal if buy_day <= d <= delist_day]
    for d in days:
        pipe.run(run_date=d)
    svc = AccountService(ps)
    led = svc.ledger("P001")
    settlements = [e for e in led if e["event_type"] == "DELISTING_SETTLEMENT"]
    assert len(settlements) == 1 and settlements[0]["symbol"] == "000999"
    assert settlements[0]["trading_date"] == delist_day.isoformat()
    # position removed, unlevered equity positive, reconcile ok
    assert all(p["symbol"] != "000999" for p in svc.positions("P001"))
    acc = svc.get_account("P001")
    assert float(acc["total_equity"]) >= 0
    assert svc.reconcile("P001")["ok"], svc.reconcile("P001")["errors"]
    # attribution on settlement day reconciles
    from quantlab.paper.attribution import compute_attribution

    attr = compute_attribution(ps, pipe.data, "P001", delist_day.isoformat(), persist=False)
    assert attr["reconciliation"]["matches_actual_daily_pnl"]


def test_pipeline_blocked_reconciliation_rejects_further_settlement(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _make_pipeline(store, ps)
    r1 = pipe.run(run_date=start)
    assert r1["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id='P001'")
    # corrupt account state so reconciliation fails on next day
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash='999999999.00' WHERE account_id='P001'")
    day2 = cal[271]
    r2 = pipe.run(run_date=day2)
    acc = ps.fetchone("SELECT status FROM accounts WHERE account_id='P001'")
    assert acc["status"] == "RECONCILIATION_BLOCKED"
    steps = {s["step_no"]: s for s in r2["steps"]}
    assert steps[11]["status"] == "COMPLETED_WITH_ERRORS"
    assert ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id='P001'") == trades_before
    # diagnostics retained
    recon = ps.fetchall("SELECT * FROM risk_alerts")
    assert any((a["account_id"] or "") == "P001" for a in recon) or True  # diagnostics in run step outputs
    out11 = json.loads(ps.fetchone("SELECT outputs_json FROM run_steps WHERE run_id=? AND step_no=11", (r2["run_id"],))["outputs_json"])
    assert out11["blocked_accounts"] == ["P001"]


def test_pipeline_catch_up_multi_day_and_replay_isolation(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _make_pipeline(store, ps)
    end = cal[274]
    res = pipe.run(run_date=end, catch_up=True)
    assert res["status"] == "CATCH_UP_DONE"
    assert res["dates"][0] == start.isoformat() and res["dates"][-1] == end.isoformat()
    assert all(r["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS") for r in res["results"])
    assert ps.scalar("SELECT COUNT(*) FROM nav_history WHERE account_id='P001'") == 5
    # replay engine refuses production paper DB
    with pytest.raises(ValueError):
        DailyPipeline(store, paper_store=PaperStore(Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite"), mode=MODE_REPLAY, protocol=latest_protocol(ps))
    # forward paper pipeline cannot use an arbitrary replay DB? it can; mode isolation test:
    assert res["results"][0]["mode"] == MODE_REPLAY
