"""Phase 8.3.1 final review: integrated reconciliation gate, failure injection, recovery, as-of, notifications.

All market/account data here is SYNTHETIC TEST DATA (tmp_path) created via tests.phase7_helpers.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quantlab.paper.account import AccountService
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.pipeline import MODE_REPLAY, DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from quantlab.paper.reconciliation import reconcile_paper_store, recover_blocked_account
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _setup(tmp_path: Path):
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    d1, d2 = cal[270], cal[271]
    ps, _, _ = make_paper_env(store, effective_from=d1)
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[269], target_date=d1, targets={"000001": 0.5, "000002": 0.5}, mode=MODE_REPLAY)
    pipe = DailyPipeline(
        store, paper_store=ps, mode=MODE_REPLAY, protocol=latest_protocol(ps),
        config=PipelineConfig(broker_model="THEORETICAL_OPEN", compute_signals=False),
    )
    r1 = pipe.run(run_date=d1)
    assert r1["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), r1
    return store, prov, ps, pipe, d1, d2


def _step11(ps: PaperStore, run_id: str) -> dict:
    row = ps.fetchone("SELECT outputs_json, status FROM run_steps WHERE run_id=? AND step_no=11", (run_id,))
    return {**json.loads(row["outputs_json"] or "{}"), "step_status": row["status"]}


def test_integrated_gate_blocks_cash_tamper_and_notifies(tmp_path: Path) -> None:
    from quantlab.assistant.store import AssistantStore

    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    astore = AssistantStore(Path(store.settings.artifacts_dir) / "web_agent" / "assistant.sqlite")
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id='P001'")
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash=CAST(available_cash AS REAL)+10000 WHERE account_id='P001'")
    r2 = pipe.run(run_date=d2)
    out = _step11(ps, r2["run_id"])
    assert out["step_status"] == "COMPLETED_WITH_ERRORS"
    assert "P001" in out["blocked_accounts"] and out["all_ok"] is False
    assert out["levels"]["P001"] == "ERROR" and out["integrity"]["level"] == "ERROR"
    assert out["integrity"]["accounting_ok"] is False
    codes = {e["code"] for e in out["errors"]}
    assert any(c.startswith("INDEPENDENT") or c == "EXISTING_RECONCILIATION_FAILED" or c == "CASH_REBUILD_FROM_TRADES" for c in codes)
    assert ps.fetchone("SELECT status FROM accounts WHERE account_id='P001'")["status"] == "RECONCILIATION_BLOCKED"
    assert ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id='P001'") == trades_before
    notes = astore.query("SELECT * FROM notifications WHERE type='DAILY_PIPELINE_FAILED'")
    assert notes and any("P001" in (n.get("title") or "") or "P001" in (n.get("body") or "") or "P001" in (n.get("action_url") or "") for n in notes)
    assert r2["status"] == "COMPLETED_WITH_ERRORS"


@pytest.mark.parametrize("fault", ["position_qty", "duplicate_trade", "duplicate_fee"])
def test_fault_injection_blocks_account(tmp_path: Path, fault: str) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    if fault == "position_qty":
        with ps.transaction() as con:
            con.execute("UPDATE positions SET total_quantity=total_quantity+100 WHERE account_id='P001' AND symbol=(SELECT symbol FROM positions WHERE account_id='P001' AND total_quantity>0 ORDER BY symbol LIMIT 1)")
    elif fault == "duplicate_trade":
        t = dict(ps.fetchone("SELECT * FROM trades WHERE account_id='P001' ORDER BY trade_id LIMIT 1"))
        cols = [c for c in t if c != "trade_id"]
        t2 = dict(t)
        t2["trade_id"] = "tr_dup_fault"
        if "idempotency_key" in t2:
            t2["idempotency_key"] = "k_dup_fault"
        with ps.transaction() as con:
            con.execute(f"INSERT INTO trades ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", tuple(t2[c] for c in cols))
    else:  # duplicate fee event
        tr = ps.fetchone("SELECT * FROM trades WHERE account_id='P001' ORDER BY trade_id LIMIT 1")
        # copy the COMMISSION ledger row for that trade with a new event id/key
        row = ps.fetchone("SELECT * FROM ledger WHERE account_id='P001' AND event_type='COMMISSION' AND trade_id=? LIMIT 1", (tr["trade_id"],))
        if row is None:
            # insert a duplicate explicit fee event directly
            with ps.transaction() as con:
                con.execute(
                    """INSERT INTO ledger (event_id, account_id, trading_date, effective_timestamp, recorded_at, event_type, symbol, quantity, amount, fee, cash_before, cash_after, position_before, position_after, trade_id, idempotency_key)
                       VALUES ('ev_dup_fee','P001',?,?,?,'COMMISSION',NULL,0,0,?,?,?,0,0,?,?)""",
                    (d1.isoformat(), d1.isoformat(), d1.isoformat(), tr["commission"], "0", "0", tr["trade_id"], "ev_dup_fee_key"),
                )
        else:
            r = dict(row)
            cols = [c for c in r if c not in ("event_id", "idempotency_key")]
            r["event_id"] = "ev_dup_fee"
            r["idempotency_key"] = "ev_dup_fee_key"
            with ps.transaction() as con:
                con.execute(f"INSERT INTO ledger ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", tuple(r[c] for c in cols))
    r2 = pipe.run(run_date=d2)
    out = _step11(ps, r2["run_id"])
    assert out["step_status"] == "COMPLETED_WITH_ERRORS"
    assert "P001" in out["blocked_accounts"]
    assert ps.fetchone("SELECT status FROM accounts WHERE account_id='P001'")["status"] == "RECONCILIATION_BLOCKED"
    assert out["levels"]["P001"] == "ERROR"


def test_wrong_benchmark_nav_is_detected_and_excess_is_not_publishable(tmp_path: Path) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    with ps.transaction() as con:
        con.execute("UPDATE nav_history SET nav='1.500000', total_equity='1500000.00', daily_pnl='500000.00' WHERE account_id='B002' AND trading_date=?", (d1.isoformat(),))
        con.execute("UPDATE accounts SET nav='1.500000', total_equity='1500000.00' WHERE account_id='B002'")
    r2 = pipe.run(run_date=d2)
    out = _step11(ps, r2["run_id"])
    assert out["step_status"] == "COMPLETED_WITH_ERRORS"
    assert out["levels"].get("B002") == "ERROR"
    assert out["integrity"]["benchmark_ok"] is False
    assert out["integrity"]["excess_publishable"] is False
    assert any(e["code"] == "BENCHMARK_HISTORY_MISMATCH" for e in out["integrity"]["benchmark_errors"])
    # paper absolute accounting is independent: no paper account needs to be blocked for a benchmark anomaly
    assert out["blocked_accounts"] == []


def test_future_dated_rows_are_asof_excluded_not_blocking(tmp_path: Path) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    with ps.transaction() as con:
        con.execute(
            """INSERT INTO ledger (event_id, account_id, trading_date, effective_timestamp, recorded_at, event_type, symbol, quantity, amount, fee, cash_before, cash_after, position_before, position_after, idempotency_key)
               VALUES ('ev_future_final','P001','2028-01-01','x','x','CORRECTION',NULL,0,'0','0','0','0',0,0,'future_final_key')"""
        )
    r2 = pipe.run(run_date=d2)
    out = _step11(ps, r2["run_id"])
    assert "P001" not in out["blocked_accounts"]
    assert any(w.get("code") == "LATER_ROWS_EXCLUDED" for w in out["warnings"])
    assert out["step_status"] in ("COMPLETED_WITH_WARNINGS", "COMPLETED")
    assert out["levels"]["P001"] in ("PASS", "WARNING")


def test_independent_reconciliation_exception_timeout_empty_block_all(tmp_path: Path, monkeypatch) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    store2, prov2, ps2, pipe2, d1b, d2b = _setup(tmp_path / "b")
    store3, prov3, ps3, pipe3, d1c, d2c = _setup(tmp_path / "c")
    import time as _time

    import quantlab.paper.reconciliation as rec_mod

    paper_ids = [f"P00{i}" for i in range(1, 8)]

    # exception
    monkeypatch.setattr(rec_mod, "reconcile_paper_store", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("injected independent failure")))
    r = pipe.run(run_date=d2)
    out = _step11(ps, r["run_id"])
    assert out["step_status"] == "COMPLETED_WITH_ERRORS"
    assert set(out["blocked_accounts"]) == set(paper_ids)
    assert any(e["code"] == "INDEPENDENT_RECONCILIATION_EXCEPTION" for e in out["errors"])
    assert all(ps.fetchone("SELECT status FROM accounts WHERE account_id=?", (aid,))["status"] == "RECONCILIATION_BLOCKED" for aid in paper_ids)

    # timeout
    def _slow(*a, **k):
        _time.sleep(0.5)
        return {"results": []}

    monkeypatch.setattr(rec_mod, "reconcile_paper_store", _slow)
    pipe2.config.reconciliation_timeout_s = 0.05
    out_t = pipe2._step11_reconcile({"run_date": d1b, "run_date_s": d1b.isoformat(), "run_id": "timeout_test"})
    assert out_t["status"] == "COMPLETED_WITH_ERRORS"
    assert any(e["code"] == "INDEPENDENT_RECONCILIATION_TIMEOUT" for e in out_t["errors"])
    assert set(out_t["blocked_accounts"]) == set(paper_ids)

    monkeypatch.setattr(rec_mod, "reconcile_paper_store", lambda *a, **k: {"results": [], "errors": [], "warnings": []})
    out_e = pipe3._step11_reconcile({"run_date": d1c, "run_date_s": d1c.isoformat(), "run_id": "empty_test"})
    assert out_e["status"] == "COMPLETED_WITH_ERRORS"
    assert any(e["code"] == "INDEPENDENT_RECONCILIATION_EMPTY" for e in out_e["errors"])
    assert set(out_e["blocked_accounts"]) == set(paper_ids)


def test_benchmark_missing_data_keeps_absolute_accounting_and_suppresses_excess(tmp_path: Path) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    from quantlab.paper.benchmark import clear_benchmark_path_cache

    clear_benchmark_path_cache()

    class _NoIndexDay(MarketData):
        def index_day(self, day, symbols=None):
            if day == d1:
                return {}
            return super().index_day(day, symbols)

    pipe2 = DailyPipeline(
        store, paper_store=ps, mode=MODE_REPLAY, protocol=latest_protocol(ps),
        data=_NoIndexDay(store),
        config=PipelineConfig(broker_model="THEORETICAL_OPEN", compute_signals=False),
    )
    out = pipe2._step11_reconcile({"run_date": d1, "run_date_s": d1.isoformat(), "run_id": "missing_bm_test"})
    assert out["blocked_accounts"] == []
    assert out["integrity"]["excess_publishable"] is False
    assert out["integrity"]["accounting_ok"] is True
    assert out["levels"].get("B002") == "UNAVAILABLE"
    assert out["integrity"]["level"] in ("UNAVAILABLE", "WARNING")
    assert any(w.get("code") == "BENCHMARK_UNAVAILABLE" for w in out["warnings"])


def test_crash_before_validation_recovers_on_retry_without_duplicate_trades(tmp_path: Path) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades")
    orig = pipe._step11_reconcile

    def _crash(rc):
        raise RuntimeError("simulated crash before validation")

    pipe._step11_reconcile = _crash  # type: ignore[method-assign]
    r = pipe.run(run_date=d2)
    steps = {s["step_no"]: s for s in r["steps"]}
    assert steps[11]["status"] == "FAILED"
    assert steps[12]["status"] == "SKIPPED_GATE_CLOSED"
    assert r["status"] in ("FAILED", "COMPLETED_WITH_ERRORS")
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_before
    pipe._step11_reconcile = orig  # type: ignore[method-assign]
    r2 = pipe.run(run_date=d2)
    steps2 = {s["step_no"]: s for s in r2["steps"]}
    assert steps2[11]["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_before
    # no duplicate orders/trades/ledger/nav from retry
    assert ps.scalar("SELECT COUNT(*) FROM trades") == trades_before
    assert ps.scalar("SELECT COUNT(*) FROM nav_history WHERE account_id='P001'") == 2


def test_safe_recovery_dry_run_and_apply(tmp_path: Path) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    svc = AccountService(ps)
    orig_cash = ps.fetchone("SELECT available_cash FROM accounts WHERE account_id='P001'")["available_cash"]
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash=CAST(available_cash AS REAL)+10000 WHERE account_id='P001'")
    rec = svc.reconcile("P001", trading_date=d1.isoformat(), block_on_failure=True)
    assert rec["blocked"] is True
    assert ps.fetchone("SELECT status FROM accounts WHERE account_id='P001'")["status"] == "RECONCILIATION_BLOCKED"
    # still inconsistent -> refused, no unblock, no rows deleted
    refused = recover_blocked_account(ps, pipe.data, "P001", d1.isoformat(), apply=True)
    assert refused["status"] == "REFUSED_STILL_INCONSISTENT" and refused["applied"] is False
    assert ps.fetchone("SELECT status FROM accounts WHERE account_id='P001'")["status"] == "RECONCILIATION_BLOCKED"
    trades_before = ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id='P001'")
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash=? WHERE account_id='P001'", (orig_cash,))
    dry = recover_blocked_account(ps, pipe.data, "P001", d1.isoformat(), apply=False)
    assert dry["status"] == "RECOVERABLE_DRY_RUN" and dry["applied"] is False
    assert ps.fetchone("SELECT status FROM accounts WHERE account_id='P001'")["status"] == "RECONCILIATION_BLOCKED"
    applied = recover_blocked_account(ps, pipe.data, "P001", d1.isoformat(), apply=True)
    assert applied["status"] == "ACTIVE" and applied["applied"] is True
    assert ps.fetchone("SELECT status FROM accounts WHERE account_id='P001'")["status"] == "ACTIVE"
    assert ps.scalar("SELECT COUNT(*) FROM trades WHERE account_id='P001'") == trades_before
    assert ps.scalar("SELECT COUNT(*) FROM ledger WHERE account_id='P001' AND source_event='reconciliation_unblock'") >= 1


def test_deleted_nav_record_is_detected_by_integrated_gate(tmp_path: Path) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    with ps.transaction() as con:
        con.execute("DELETE FROM nav_history WHERE account_id='P001' AND trading_date=?", (d1.isoformat(),))
    r2 = pipe.run(run_date=d2)
    out = _step11(ps, r2["run_id"])
    assert out["step_status"] == "COMPLETED_WITH_ERRORS"
    assert "P001" in out["blocked_accounts"]
    assert out["levels"]["P001"] == "ERROR"
    assert any(e.get("account_id") == "P001" and (e.get("code") or "").startswith(("DAILY_", "FIRST_DAY_", "INDEPENDENT", "NO_NAV", "CASH_REBUILD", "MISSING_NAV_HISTORY")) for e in out["errors"] if isinstance(e, dict))


def test_reconciliation_historical_asof_ignores_future_nav_and_current_accounts_tamper(tmp_path: Path) -> None:
    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    # Run day2 normally, then tamper future day2 B002 nav and current accounts table.
    r2 = pipe.run(run_date=d2)
    assert r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    with ps.transaction() as con:
        con.execute("UPDATE nav_history SET nav='1.500000', total_equity='1500000.00', daily_pnl='500000.00' WHERE account_id='B002' AND trading_date=?", (d2.isoformat(),))
        con.execute("UPDATE accounts SET total_equity='99999999.00', available_cash='88888888.00' WHERE account_id='P001'")
    before = reconcile_paper_store(ps, pipe.data, date=d1.isoformat(), accounts=["B002"])
    assert before["valid"] is True
    assert not any(e.get("code") == "BENCHMARK_HISTORY_MISMATCH" for e in before["errors"])
    p1 = reconcile_paper_store(ps, pipe.data, date=d1.isoformat(), accounts=["P001"])
    assert p1["valid"] is True and not any(e.get("code") == "EQUITY_IDENTITY" for e in p1["errors"])


def test_recovery_resolves_account_blocked_notification(tmp_path: Path) -> None:
    from quantlab.assistant.notifications import create_notification
    from quantlab.assistant.store import AssistantStore

    store, prov, ps, pipe, d1, d2 = _setup(tmp_path)
    astore = AssistantStore(Path(store.settings.artifacts_dir) / "web_agent" / "assistant.sqlite")
    svc = AccountService(ps)
    orig_cash = ps.fetchone("SELECT available_cash FROM accounts WHERE account_id='P001'")["available_cash"]
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash=CAST(available_cash AS REAL)+10000 WHERE account_id='P001'")
    svc.reconcile("P001", trading_date=d1.isoformat(), block_on_failure=True)
    create_notification(astore, "DAILY_PIPELINE_FAILED", "P001 blocked", body="test", severity="ERROR", action_url="/paper/accounts/P001", dedupe_key=f"pipeline:HISTORICAL_REPLAY:{d1.isoformat()}:P001:blocked", requires_action=True)
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET available_cash=? WHERE account_id='P001'", (orig_cash,))
    res = recover_blocked_account(ps, pipe.data, "P001", d1.isoformat(), apply=True)
    assert res["status"] == "ACTIVE" and res["resolved_notifications"] >= 1
    n = astore.one("SELECT * FROM notifications WHERE dedupe_key=?", (f"pipeline:HISTORICAL_REPLAY:{d1.isoformat()}:P001:blocked",))
    assert n and n["resolved_at"] is not None
