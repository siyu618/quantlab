"""Phase 8.3.1 regression tests: benchmark v2, execution model v2, reconciliation, first-day attribution, AI perf helpers.

All market/account data here is SYNTHETIC TEST DATA created in tmp_path via tests.phase7_helpers.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import time
from pathlib import Path

import pytest

from quantlab.paper.attribution import compute_attribution
from quantlab.paper.benchmark import (
    EXCESS_FORMULAS,
    MISSING,
    NOT_TRADING_DAY,
    READY,
    benchmark_for_account,
    ew_market_observation,
    excess_return_metrics,
)
from quantlab.paper.broker import BrokerConfig, PaperBroker
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.execution_model import (
    EXECUTION_V2_COLUMNS,
    execution_audit,
    migrate_execution_schema,
    replay_v1_v2,
    schema_status,
)
from quantlab.paper.pipeline import MODE_REPLAY, DailyPipeline, PipelineConfig
from quantlab.paper.protocol import latest_protocol
from quantlab.paper.reconciliation import audit_paper_store, reconcile_paper_store
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _freeze_all(ps: PaperStore, *, signal_date: dt.date, target_date: dt.date, targets: dict[str, float], mode: str = MODE_REPLAY) -> None:
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=signal_date, target_date=target_date, targets=targets, mode=mode)


def _pipeline(store, ps) -> DailyPipeline:
    return DailyPipeline(
        store, paper_store=ps, mode=MODE_REPLAY, protocol=latest_protocol(ps),
        config=PipelineConfig(compute_broker_model="THEORETICAL_OPEN", compute_signals=False) if False else PipelineConfig(broker_model="THEORETICAL_OPEN", compute_signals=False),
    )


# ---------------------------------------------------------------- benchmark v2
def test_benchmark_first_day_open_to_close_and_standard_daily(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    data = MarketData(store)
    start = prov.dates[270]
    b1 = benchmark_for_account(data, account_id="B001", strategy_id="theoretical_ew_market", trading_date=start, inception_date=start)
    b2 = benchmark_for_account(data, account_id="B002", strategy_id="csi500_index", trading_date=start, inception_date=start)
    # B002 from raw index bars (open-to-close matched; close-to-close standard)
    idx = data.index_day(start, ["000905"])["000905"]
    prev_idx = data.index_day(prov.dates[269], ["000905"])["000905"]
    exp_o2c = float(idx["close"]) / float(idx["open"]) - 1.0
    exp_c2c = float(idx["close"]) / float(prev_idx["close"]) - 1.0
    assert b2["status"] == READY and b2["interval"] == "open_to_close" and b2["is_first_day"] is True
    assert b2["matched_interval_return"] == pytest.approx(exp_o2c)
    assert b2["standard_daily_return"] == pytest.approx(exp_c2c)
    # B001 open-to-close equal weight from eligible stock bars
    bars = data.stock_day(start)
    rets = [float(r["close"]) / float(r["open"]) - 1.0 for r in bars.values() if float(r["open"]) > 0 and float(r["close"]) > 0]
    assert b1["status"] == READY and b1["interval"] == "open_to_close"
    assert b1["matched_interval_return"] == pytest.approx(sum(rets) / len(rets))
    assert b1["universe"]["open_coverage"] > 0.9
    # later day uses close-to-close as matched interval
    nxt = prov.dates[271]
    b2n = benchmark_for_account(data, account_id="B002", strategy_id="csi500_index", trading_date=nxt, inception_date=start, has_prior_nav=True)
    assert b2n["interval"] == "close_to_close" and b2n["is_first_day"] is False
    assert b2n["matched_interval_return"] == pytest.approx(b2n["close_to_close_return"])


def test_benchmark_missing_and_non_trading_never_fill_zero(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    data = MarketData(store)
    start = prov.dates[270]
    # missing index bar -> None + status, never 0
    orig_index_day = data.index_day
    data.index_day = lambda day, symbols=None: {} if day == start else orig_index_day(day, symbols)
    bm = benchmark_for_account(data, account_id="B002", strategy_id="csi500_index", trading_date=start, inception_date=start)
    assert bm["status"] == MISSING and bm["matched_interval_return"] is None and bm["evaluable"] is False
    ex = excess_return_metrics(0.01, bm["matched_interval_return"], benchmark_status=bm["status"], benchmark_reason=bm["reason"])
    assert ex["status"] == "UNAVAILABLE" and ex["arithmetic_excess_return"] is None and ex["geometric_relative_return"] is None
    data.index_day = orig_index_day
    weekend = dt.date(2025, 1, 4)
    if weekend in data.calendar():
        weekend = dt.date(2025, 1, 5)
    nt = benchmark_for_account(data, account_id="B002", strategy_id="csi500_index", trading_date=weekend, inception_date=start)
    assert nt["status"] == NOT_TRADING_DAY and nt["matched_interval_return"] is None
    # excess formulas
    m = excess_return_metrics(0.02, 0.01, benchmark_status=READY)
    assert m["arithmetic_excess_return"] == pytest.approx(0.01)
    assert m["geometric_relative_return"] == pytest.approx((1.02 / 1.01) - 1.0)
    assert set(EXCESS_FORMULAS) >= {"absolute_return", "benchmark_return", "arithmetic_excess_return", "geometric_relative_return"}


def test_benchmark_ew_pit_excludes_unlisted_delisted_and_missing_bars(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    data = MarketData(store)
    start = prov.dates[270]
    orig_stock_day = data.stock_day
    orig_frame = data.frame
    # list 000001 after start -> excluded; missing bar for 000002 -> excluded not 0; delist 600000 before day -> excluded
    def fake_frame(ds: str):
        df = orig_frame(ds)
        if ds == "stock_list":
            rows = df.to_dicts()
            for r in rows:
                if r["symbol"] == "000001":
                    r["list_date"] = start + dt.timedelta(days=10)
            import polars as pl
            return pl.DataFrame(rows, schema=df.schema)
        return df
    data.frame = fake_frame
    data.delistings_map = lambda: {"600000": {"delist_date": (start - dt.timedelta(days=1)).isoformat()}}
    def fake_stock_day(day, symbols=None):
        if day == start:
            m = orig_stock_day(day, symbols)
            m.pop("000002", None)
            return {k: v for k, v in m.items() if k not in symbols} if symbols else m
        return orig_stock_day(day, symbols)
    data.stock_day = fake_stock_day
    obs = ew_market_observation(data, start, prov.dates[269], first_day=True)
    # tiny synthetic universe: removing 3 of its symbols drops coverage below the READY threshold -> PARTIAL but still computed
    assert obs["status"] in (READY, "PARTIAL")
    assert obs["open_to_close_return"] is not None
    assert obs["universe"]["n_open_missing"] >= 1
    assert obs["universe"]["open_coverage"] < 1.0
    # expected exactly excludes 000001 (not listed), 000002 (missing), 600000 (delisted before day)
    bars = orig_stock_day(start)
    exp = []
    for sym, r in bars.items():
        if sym in ("000001", "000002", "600000"):
            continue
        if float(r["open"]) > 0 and float(r["close"]) > 0:
            exp.append(float(r["close"]) / float(r["open"]) - 1.0)
    assert obs["open_to_close_return"] == pytest.approx(sum(exp) / len(exp))


def test_benchmark_ew_universe_includes_delisted_symbols_absent_from_stock_list(tmp_path: Path) -> None:
    """stock_list is a current snapshot; names delisted before it exist only in delistings.

    They are still PIT-eligible on historical dates and must be included (no survivorship drop).
    """
    store, prov = seed_long_store(tmp_path)
    data = MarketData(store)
    start = prov.dates[270]
    orig_stock_day = data.stock_day
    orig_frame = data.frame
    removed = "000002"
    prior_bar = orig_stock_day(start).get(removed)
    assert prior_bar is not None

    def fake_frame(ds: str):
        df = orig_frame(ds)
        if ds == "stock_list":
            import polars as pl
            rows = [r for r in df.to_dicts() if r["symbol"] != removed]
            return pl.DataFrame(rows, schema=df.schema)
        return df

    data.frame = fake_frame
    data.delistings_map = lambda: {removed: {"list_date": (start - dt.timedelta(days=60)).isoformat(), "delist_date": (start + dt.timedelta(days=60)).isoformat()}}
    obs = ew_market_observation(data, start, prov.dates[269], first_day=True)
    assert obs["universe"]["n_listed_reference"] >= 1
    # the delisted-only name is in the day's cross-section and contributes its bar
    bar = prior_bar
    expected = float(bar["close"]) / float(bar["open"]) - 1.0
    bars = orig_stock_day(start)
    rets = []
    for sym, r in bars.items():
        if sym in (removed,):
            rets.append(expected)
        elif float(r["open"]) > 0 and float(r["close"]) > 0:
            rets.append(float(r["close"]) / float(r["open"]) - 1.0)
    assert obs["open_to_close_return"] == pytest.approx(sum(rets) / len(rets))


def test_pipeline_benchmark_first_day_is_computed_not_placeholder(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _pipeline(store, ps)
    res = pipe.run(run_date=start)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    data = MarketData(store)
    b2_expected = benchmark_for_account(data, account_id="B002", strategy_id="csi500_index", trading_date=start, inception_date=start)
    row_b2 = ps.fetchone("SELECT * FROM nav_history WHERE account_id='B002' AND trading_date=?", (start.isoformat(),))
    row_b1 = ps.fetchone("SELECT * FROM nav_history WHERE account_id='B001' AND trading_date=?", (start.isoformat(),))
    row_p = ps.fetchone("SELECT * FROM nav_history WHERE account_id='P001' AND trading_date=?", (start.isoformat(),))
    # synthetic index bars have open==close on the first day (0.0 is a valid computed return, not a placeholder),
    # while B001 equal-weight open-to-close is non-zero; snapshot detail must prove benchmark v2 was computed.
    snap_b2 = json.loads(row_b2["snapshot_json"] or "{}")
    assert snap_b2.get("detail", {}).get("first_day") is True
    assert snap_b2.get("detail", {}).get("interval") == "open_to_close"
    assert snap_b2.get("detail", {}).get("status") == READY
    assert float(row_b2["nav"]) == pytest.approx(1.0 + b2_expected["matched_interval_return"], abs=2e-6)
    assert row_b1["nav"] != "1.000000"
    assert float(row_p["benchmark_nav"]) == pytest.approx(float(row_b2["nav"]), abs=2e-6)
    # attribution on first day is computed (not NO_PRIOR_DAY)
    attr = compute_attribution(ps, data, "P001", start.isoformat(), persist=False)
    assert attr["status"] == "FIRST_DAY_OPEN_BUILD" and attr["reconciliation"]["matches_actual_daily_pnl"]
    assert attr["components"]["slippage"] < 0 and attr["components"]["commission"] < 0
    assert attr["components"]["residual"] == pytest.approx(0.0, abs=0.05)
    assert attr["benchmark_relative_view"]["benchmark_status"] == READY


# ---------------------------------------------------------------- execution model v2
def test_execution_v1_v2_economics_identical_fields_separated(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    data = MarketData(store)
    start = prov.dates[270]
    order = {
        "order_id": "ord_test", "account_id": "P001", "symbol": "000001", "side": "BUY", "remaining_quantity": 1000,
    }
    p1 = PaperBroker(data, BrokerConfig(model="THEORETICAL_OPEN", execution_model_version="THEORETICAL_OPEN_V1"))
    p2 = PaperBroker(data, BrokerConfig(model="THEORETICAL_OPEN", execution_model_version="THEORETICAL_OPEN_V2"))
    r1, t1 = p1.execute_order(order, trading_date=start, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    r2, t2 = p2.execute_order(order, trading_date=start, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert t1 and t2
    # same economics
    assert t1.price == t2.price and t1.notional == t2.notional
    assert t1.commission == t2.commission and t1.transfer_fee == t2.transfer_fee
    assert t1.slippage_cost == t2.slippage_cost and t1.total_cost == t2.total_cost and t1.total_execution_cost == t2.total_execution_cost
    # V1 execution_price == effective price; V2 execution_price == raw open, reference == open
    open_px = float(data.stock_day(start, ["000001"])["000001"]["open"])
    assert t1.execution_model_version == "THEORETICAL_OPEN_V1" and t1.execution_price == pytest.approx(t1.price)
    assert t2.execution_model_version == "THEORETICAL_OPEN_V2"
    assert t2.reference_price == pytest.approx(open_px, abs=1e-4)
    assert t2.execution_price == pytest.approx(open_px, abs=1e-4)
    assert t2.execution_notional == pytest.approx(round(open_px * 1000, 2), abs=0.02)
    assert t2.effective_price == pytest.approx(t2.price)
    # cash identity: execution_notional + total_execution_cost == effective_notional + explicit fees
    assert t2.execution_notional + t2.total_execution_cost == pytest.approx(t2.notional + t2.commission + t2.transfer_fee, abs=0.02)
    assert t2.total_execution_cost == pytest.approx(t2.commission + t2.stamp_duty + t2.transfer_fee + t2.slippage_cost + t2.impact_cost, abs=0.01)
    # BUY adverse direction: effective >= reference; execution == raw open within day range
    assert t2.effective_price >= t2.reference_price - 1e-9
    bar = data.stock_day(start, ["000001"])["000001"]
    assert float(bar["low"]) - 1e-6 <= t2.execution_price <= float(bar["high"]) + 1e-6


def test_execution_directions_fees_and_cash_identity_with_sell(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    data = MarketData(store)
    day1, day2 = prov.dates[270], prov.dates[271]
    ps, _, _ = make_paper_env(store, effective_from=day1)
    from quantlab.paper.account import AccountService
    svc = AccountService(ps, data_version="test")
    broker2 = PaperBroker(data, BrokerConfig(model="THEORETICAL_OPEN", execution_model_version="THEORETICAL_OPEN_V2"))
    buy = {"order_id": "b1", "account_id": "P001", "symbol": "000001", "side": "BUY", "remaining_quantity": 1000}
    rep, tb = broker2.execute_order(buy, trading_date=day1, available_cash=1_000_000, frozen_remaining=0, position_available=0, position_total=0, today_buy_qty=0)
    assert tb is not None and tb.commission >= 5.0 and tb.stamp_duty == 0
    svc.record_trade(tb)
    sell = {"order_id": "s1", "account_id": "P001", "symbol": "000001", "side": "SELL", "remaining_quantity": 1000}
    svc.start_new_day("P001", day2)
    rep_s, ts = broker2.execute_order(sell, trading_date=day2, available_cash=0, frozen_remaining=0, position_available=1000, position_total=1000, today_buy_qty=0)
    assert ts is not None and ts.stamp_duty > 0 and ts.effective_price <= ts.reference_price + 1e-9
    assert ts.total_execution_cost == pytest.approx(ts.commission + ts.stamp_duty + ts.transfer_fee + ts.slippage_cost + ts.impact_cost, abs=0.01)
    svc.record_trade(ts)
    # cash after sell = initial - buy cash out + sell cash in (using effective notional ± explicit fees)
    acct = svc.get_account("P001")
    expected_cash = 1_000_000 - (tb.notional + tb.commission + tb.transfer_fee) + (ts.notional - ts.commission - ts.stamp_duty - ts.transfer_fee)
    assert float(acct["available_cash"]) + float(acct["unsettled_cash"]) == pytest.approx(expected_cash, abs=0.05)


def test_execution_audit_migration_dry_run_and_replay(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _pipeline(store, ps)
    res = pipe.run(run_date=start)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    data = MarketData(store)
    audit = execution_audit(ps, data, start.isoformat())
    assert audit["summary"]["n_trades"] > 0 and audit["summary"]["status"] == "PASS"
    # schema new DB has V2 columns; old-style paper DB dry run / apply on copy
    db = ps.path
    st_before = schema_status(db)
    assert not st_before["missing_columns"], st_before
    orig_hash = hashlib.sha256(db.read_bytes()).hexdigest()
    dry = migrate_execution_schema(db, apply=False)
    assert dry["ok"] and dry["status"] == "DRY_RUN" and dry["source_sha256"] == orig_hash
    refused = migrate_execution_schema(db, target_db=db, apply=True)
    assert refused["ok"] is False and "refusing" in refused["error"]
    copy_path = tmp_path / "copy" / "paper.sqlite"
    copy_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(db, copy_path)
    # remove V2 columns from the copy by recreating old trades table? simpler: drop columns unsupported in old sqlite; emulate by checking dry-run on a legacy-schema mini DB
    import sqlite3
    legacy = tmp_path / "legacy.sqlite"
    con = sqlite3.connect(str(legacy))
    con.execute("CREATE TABLE trades (trade_id TEXT PRIMARY KEY, order_id TEXT, account_id TEXT, symbol TEXT, side TEXT, quantity INTEGER, price TEXT, notional TEXT, commission TEXT, stamp_duty TEXT, transfer_fee TEXT, slippage_cost TEXT, impact_cost TEXT, total_cost TEXT, trading_date TEXT, executed_at TEXT, broker_model TEXT, idempotency_key TEXT, meta_json TEXT)")
    con.execute("INSERT INTO trades VALUES ('t1','o1','P001','000001','BUY',100,'10.00','1000.00','5','0','0.10','0.50','0','5.10','2026-12-30','x','THEORETICAL_OPEN','k1',NULL)")
    con.commit()
    con.close()
    legacy_hash = hashlib.sha256(legacy.read_bytes()).hexdigest()
    dry2 = migrate_execution_schema(legacy, apply=False)
    assert dry2["ok"] and set(EXECUTION_V2_COLUMNS) <= set(dry2["columns_to_add"])
    out_path = tmp_path / "migrated" / "legacy.sqlite"
    applied = migrate_execution_schema(legacy, target_db=out_path, apply=True)
    assert applied["ok"] and applied["status"] == "APPLIED" and not applied["post_schema"]["missing_columns"]
    assert hashlib.sha256(legacy.read_bytes()).hexdigest() == legacy_hash  # source untouched
    # replay V1/V2 on synthetic first day
    rep = replay_v1_v2(ps, data, start.isoformat())
    assert rep["ok"] is True
    assert rep["v1"]["totals"]["n_trades"] == rep["v2"]["totals"]["n_trades"] > 0
    assert rep["differences_v2_minus_v1"]["effective_notional"] == pytest.approx(0.0, abs=0.01)
    assert rep["differences_v2_minus_v1"]["commission"] == pytest.approx(0.0, abs=0.01)
    assert rep["differences_v2_minus_v1"]["cash_total"] == pytest.approx(0.0, abs=0.01)
    assert rep["differences_v2_minus_v1"]["pnl_total"] == pytest.approx(0.0, abs=0.01)
    assert rep["differences_v2_minus_v1"]["slippage_cost"] == pytest.approx(0.0, abs=0.01)
    assert rep["differences_v2_minus_v1"]["execution_notional"] < 0  # V2 excludes slippage from execution notional


# ---------------------------------------------------------------- independent reconciliation
def test_reconciliation_passes_synthetic_pipeline_and_detects_corruption(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _pipeline(store, ps)
    res = pipe.run(run_date=start)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    data = MarketData(store)
    r = reconcile_paper_store(ps, data, date=start.isoformat())
    # Paper accounts must pass; benchmark warnings may exist for synthetic stored values
    assert r["summary"]["n_paper_accounts"] == 7
    assert all(x["ok"] for x in r["results"] if x["account_type"] == "PAPER"), [x["errors"] for x in r["results"] if x["account_type"] == "PAPER"]
    assert r["valid"] is True
    # corrupt account equity -> error with account/date/field/expected/actual
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET total_equity=CAST(total_equity AS REAL)+100 WHERE account_id='P001'")
    bad = reconcile_paper_store(ps, data, date=start.isoformat(), accounts=["P001"])
    assert bad["valid"] is False
    assert any(e["code"] in ("EQUITY_IDENTITY", "ACCOUNTS_VS_NAV_EQUITY") and e["account_id"] == "P001" for e in bad["errors"])
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET total_equity=CAST(total_equity AS REAL)-100 WHERE account_id='P001'")
    # later-dated rows are legitimate in a multi-day DB: as-of reconciliation excludes them and warns, never fails
    with ps.transaction() as con:
        con.execute("INSERT INTO ledger (event_id, account_id, trading_date, effective_timestamp, recorded_at, event_type, symbol, quantity, amount, fee, cash_before, cash_after, position_before, position_after, idempotency_key) VALUES ('ev_future','P001','2027-01-01','x','x','CORRECTION',NULL,0,'0','0','0','0',0,0,'future_key')")
    fut = reconcile_paper_store(ps, data, date=start.isoformat(), accounts=["P001"])
    assert fut["valid"] is True
    assert not any(e["code"].startswith("FUTURE_") for e in fut["errors"])
    assert any(w["code"] == "LATER_ROWS_EXCLUDED" for w in fut["warnings"])
    # vacuous checks must never report PASS
    unknown = reconcile_paper_store(ps, data, date=start.isoformat(), accounts=["NOPE"])
    assert unknown["valid"] is False and any(e["code"] == "UNKNOWN_ACCOUNT" for e in unknown["errors"])
    missing_day = reconcile_paper_store(ps, data, date="2027-01-05", accounts=["P001"])
    assert missing_day["valid"] is False and any(e["code"] == "NO_NAV_ROW" for e in missing_day["errors"])
    no_dates = reconcile_paper_store(ps, data, start="2027-02-01", end="2027-01-01")
    assert no_dates["valid"] is False and any(e["code"] == "INVALID_RANGE" for e in no_dates["errors"])
    # benchmark account: corrupting non-placeholder NAV must fail (not warning-only)
    with ps.transaction() as con:
        con.execute("UPDATE nav_history SET nav='1.500000' WHERE account_id='B002' AND trading_date=?", (start.isoformat(),))
    bm_bad = reconcile_paper_store(ps, data, date=start.isoformat(), accounts=["B002"])
    assert bm_bad["valid"] is False
    with ps.transaction() as con:
        con.execute("UPDATE nav_history SET nav='1.000000' WHERE account_id='B002' AND trading_date=?", (start.isoformat(),))
    # --account filter flows into the execution audit and include_benchmark is honoured
    audit = audit_paper_store(ps, data, date=start.isoformat(), accounts=["P001"])
    assert audit["execution_audit"]["accounts"] == ["P001"]
    nb = reconcile_paper_store(ps, data, date=start.isoformat(), include_benchmark=False)
    assert all(r.get("benchmark") is None for r in nb["results"])
    # combined audit
    audit = audit_paper_store(ps, data, date=start.isoformat())
    assert audit["schema"] == "quantlab.paper_audit.v2" and "execution_audit" in audit and "benchmark" in audit


def test_attribution_missing_bar_is_partial_and_keeps_residual(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    start = cal[270]
    ps, _, _ = make_paper_env(store, effective_from=start)
    _freeze_all(ps, signal_date=cal[269], target_date=start, targets={"000001": 0.5, "000002": 0.5})
    pipe = _pipeline(store, ps)
    pipe.run(run_date=start)
    data = MarketData(store)

    class _MissingBars:
        def __init__(self, inner):
            self.inner = inner
        def stock_day(self, day, symbols=None):
            return {}
        def __getattr__(self, item):
            return getattr(self.inner, item)
    attr = compute_attribution(ps, _MissingBars(data), "P001", start.isoformat(), persist=False)
    assert attr["status"] == "PARTIAL" and attr["availability"]["status"] == "PARTIAL"
    assert attr["missing_bars"]
    # accounting identity still holds with the unexplained part in residual
    assert attr["reconciliation"]["matches_actual_daily_pnl"] is True
    assert abs(attr["components"]["residual"]) > 0.01


# ---------------------------------------------------------------- AI perf helpers
def test_extract_tool_requests_supports_batch_and_single(tmp_path: Path) -> None:
    from quantlab.assistant.service import extract_tool_request, extract_tool_requests

    single = '{"quantlab_tool_request": {"tool": "get_account_summary", "arguments": {"date": "2026-12-30"}}}'
    assert extract_tool_request(single) == {"tool": "get_account_summary", "arguments": {"date": "2026-12-30"}}
    assert len(extract_tool_requests(single)) == 1
    batch = '{"quantlab_tool_requests": [{"tool": "get_account_summary", "arguments": {}}, {"tool": "compare_accounts", "arguments": {}}]}'
    reqs = extract_tool_requests(batch)
    assert [r["tool"] for r in reqs] == ["get_account_summary", "compare_accounts"]
    # array under singular key also accepted
    arr = '{"quantlab_tool_request": [{"tool": "get_account_summary", "arguments": {}}, {"tool": "list_factors", "arguments": {"limit": 5}}]}'
    assert [r["tool"] for r in extract_tool_requests(arr)] == ["get_account_summary", "list_factors"]
    assert extract_tool_requests("plain answer") == []
    # malformed items dropped, valid kept
    bad = '{"quantlab_tool_requests": [{"tool": "get_account_summary", "arguments": {}}, {"arguments": {}}, {"tool": 123}]}'
    assert len(extract_tool_requests(bad)) == 1


def test_tool_cache_compact_catalog_and_turn_timings(tmp_path: Path) -> None:
    from quantlab.assistant.service import AssistantService
    from quantlab.web.config import WebConfig
    from tests.phase8_helpers import make_workspace

    base = make_workspace(tmp_path)
    cfg = WebConfig(settings=base.settings, default_mode="DEMO", replay_window="60d", frontend_dir=tmp_path / "nofe")
    svc = AssistantService(cfg, runtime_dir=tmp_path / "runtime")
    svc.ensure_initialized()
    try:
        wctx = svc.wctx("DEMO")
        full = svc.tools.catalog_text(None)
        compact = svc.tools.catalog_text(None, compact=True)
        assert len(compact) < len(full)
        r1 = svc.tools.execute("list_factors", {"limit": 5}, svc=svc, wctx=wctx, session_id="perf")
        r2 = svc.tools.execute("list_factors", {"limit": 5}, svc=svc, wctx=wctx, session_id="perf")
        assert r1.get("ok") and r2.get("ok")
        assert not r1.get("cache_hit") and r2.get("cache_hit") is True
        assert svc.tools.cache_hits >= 1
        # Mock turn timings include breakdown (external model durations recorded separately)
        sess = svc.create_session(title="perf timing", mode="DEMO", agent_runtime="mock")
        sid = sess["session_id"]
        svc.start_turn(sid, "有多少个账户？", agent_runtime="mock")
        deadline = time.time() + 15
        while time.time() < deadline:
            cur = svc.get_session(sid)
            if cur and cur.get("status") not in ("INITIALIZING", "RUNNING", "WAITING_FOR_TOOL", "CANCELLING"):
                break
            time.sleep(0.1)
        cur = svc.get_session(sid, include_messages=True)
        meta = cur.get("meta") or {}
        last = meta.get("last_turn") or {}
        bd = (last.get("timings") or {}).get("breakdown") or {}
        for k in ("http_request_ingest_ms", "queue_wait_ms", "model_first_event_ms", "model_first_text_ms", "tool_execution_ms_total", "model_runtime_ms_total_recorded_only", "response_finalize_ms", "total_duration_ms", "rounds_detail"):
            assert k in bd, k
        assert bd["total_duration_ms"] >= 0 and isinstance(bd["rounds_detail"], list)
    finally:
        svc.shutdown()


# ------------------------------------------------- benchmark multi-day continuity (Phase 8.3.1 final review)
class _IndexOverrideData(MarketData):
    """Synthetic wrapper overriding 000905 bars for explicit continuity tests (TEST DATA)."""

    def __init__(self, store, overrides, drops=None):
        super().__init__(store)
        self._ov = overrides
        self._drops = set(drops or [])

    def index_day(self, day, symbols=None):
        if day in self._drops:
            return {}
        m = super().index_day(day, symbols)
        if day in self._ov and "000905" in m:
            row = dict(m["000905"])
            row.update(self._ov[day])
            m["000905"] = row
        return m


def _cont_split(store, prov, from_keys="theoretical_ew_market"):
    d1, d2, d3 = prov.dates[270], prov.dates[271], prov.dates[272]
    overrides = {
        d1: {"open": 100.0, "close": 101.0, "high": 102.0, "low": 99.0},
        d2: {"open": 101.2, "close": 102.01, "high": 102.5, "low": 100.8},
        d3: {"open": 102.0, "close": 99.9698, "high": 102.2, "low": 99.5},
    }
    return d1, d2, d3, _IndexOverrideData(store, overrides)


def test_benchmark_authoritative_cumulative_nav_ignores_placeholders_and_missing_days(tmp_path: Path) -> None:
    from quantlab.paper.benchmark import benchmark_cumulative_nav, clear_benchmark_path_cache

    store, prov = seed_long_store(tmp_path)
    d1, d2, d3, data = _cont_split(store, prov)
    clear_benchmark_path_cache()
    # B002: +1% d1 open->close, +1% d2 close->close, -2% d3 close->close
    r1 = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d1)
    r2 = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d2)
    r3 = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d3)
    assert r1["status"] == READY and r1["nav"] == pytest.approx(1.01, abs=1e-6)
    assert r2["status"] == READY and r2["prev_nav"] == pytest.approx(1.01, abs=1e-6)
    assert r2["nav"] == pytest.approx(1.01 * 1.01, abs=2e-6)
    assert r3["nav"] == pytest.approx(1.01 * 1.01 * 0.98, abs=2e-6)
    assert r3["daily_return"] == pytest.approx(-0.02, abs=1e-6)
    # as-of query for d2 is unaffected by future d3 data
    r2_again = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d2)
    assert r2_again["nav"] == r2["nav"] and r2_again["n_days"] == 2
    # B001 also compounds independently (day1 synthetic EW open->close nonzero)
    b1_1 = benchmark_cumulative_nav(data, account_id="B001", strategy_id="theoretical_ew_market", inception_date=d1, target_date=d1)
    b1_2 = benchmark_cumulative_nav(data, account_id="B001", strategy_id="theoretical_ew_market", inception_date=d1, target_date=d2)
    e1 = benchmark_for_account(data, account_id="B001", strategy_id="theoretical_ew_market", trading_date=d1, inception_date=d1, has_prior_nav=False)
    e2 = benchmark_for_account(data, account_id="B001", strategy_id="theoretical_ew_market", trading_date=d2, inception_date=d1, has_prior_nav=True)
    assert b1_1["status"] == READY and b1_2["status"] == READY
    assert b1_2["nav"] == pytest.approx((1 + e1["matched_interval_return"]) * (1 + e2["matched_interval_return"]), abs=2e-6)
    # weekend is explicitly NOT_TRADING_DAY, not 0 / fabricated
    weekend = next(d for d in (dt.date(2025, 1, 4), dt.date(2025, 1, 5)) if d not in prov.dates)
    wk = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=weekend)
    assert wk["status"] == NOT_TRADING_DAY and wk["nav"] is None
    # missing intermediate day must not be silently skipped; failure is not cached and recovers after data restore
    missing_data = _IndexOverrideData(store, _cont_split(store, prov)[3]._ov, drops=[d2])
    clear_benchmark_path_cache()
    miss = benchmark_cumulative_nav(missing_data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d3)
    assert miss["status"] != READY and miss["nav"] is None and miss["missing_date"] == d2.isoformat()
    # same data object, restore d2 -> retry succeeds (no negative caching)
    missing_data._drops = set()
    rec = benchmark_cumulative_nav(missing_data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d3)
    assert rec["status"] == READY and rec["nav"] == pytest.approx(r3["nav"], abs=1e-6)
    # cross-year path (calendar spans 2024-12 -> 2025-01) computes continuously
    cy1 = prov.dates[250]
    cy2 = prov.dates[300]
    assert cy1.year == 2024 and cy2.year == 2025
    cy = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=cy1, target_date=cy2)
    assert cy["status"] == READY and cy["n_days"] == 51


def test_pipeline_benchmark_continuity_ignores_legacy_placeholder_history(tmp_path: Path) -> None:
    """Day1 ORIGINAL placeholders (nav=1.0) must not contaminate Day2/Day3 compounding."""
    store, prov = seed_long_store(tmp_path)
    d1, d2, d3, data = _cont_split(store, prov)
    ps, _, _ = make_paper_env(store, effective_from=d1)
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=prov.dates[269], target_date=d1, targets={"000001": 0.5, "000002": 0.5}, mode=MODE_REPLAY)
    pipe = DailyPipeline(
        store, paper_store=ps, mode=MODE_REPLAY, protocol=latest_protocol(ps), data=data,
        config=PipelineConfig(broker_model="THEORETICAL_OPEN", compute_signals=False),
    )
    assert pipe.run(run_date=d1)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    # Simulate legacy ORIGINAL placeholder rows for B001/B002 on Day1
    with ps.transaction() as con:
        for bid in ("B001", "B002"):
            con.execute("UPDATE nav_history SET nav='1.000000', total_equity='1000000.00', daily_return='0.000000', daily_pnl='0.00', cumulative_return='0.000000' WHERE account_id=? AND trading_date=?", (bid, d1.isoformat()))
            con.execute("UPDATE accounts SET nav='1.000000', total_equity='1000000.00', daily_pnl='0.00' WHERE account_id=?", (bid,))
    assert pipe.run(run_date=d2)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    assert pipe.run(run_date=d3)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    from quantlab.paper.benchmark import benchmark_cumulative_nav, clear_benchmark_path_cache

    clear_benchmark_path_cache()
    for bid, sid in (("B001", "theoretical_ew_market"), ("B002", "csi500_index")):
        exp = benchmark_cumulative_nav(data, account_id=bid, strategy_id=sid, inception_date=d1, target_date=d3)
        row_d3 = ps.fetchone("SELECT * FROM nav_history WHERE account_id=? AND trading_date=?", (bid, d3.isoformat()))
        row_d2 = ps.fetchone("SELECT * FROM nav_history WHERE account_id=? AND trading_date=?", (bid, d2.isoformat()))
        row_d1_orig = ps.fetchone("SELECT * FROM nav_history WHERE account_id=? AND trading_date=?", (bid, d1.isoformat()))
        assert exp["status"] == READY
        assert float(row_d3["nav"]) == pytest.approx(exp["nav"], abs=2e-6)
        exp2 = benchmark_cumulative_nav(data, account_id=bid, strategy_id=sid, inception_date=d1, target_date=d2)
        assert float(row_d2["nav"]) == pytest.approx(exp2["nav"], abs=2e-6)
        # day3 daily pnl uses authoritative prev equity, not the placeholder predecessor
        prev_aut_eq = round(1_000_000 * exp["prev_nav"], 2)
        assert float(row_d3["total_equity"]) - prev_aut_eq == pytest.approx(float(row_d3["daily_pnl"]), abs=0.02)
        # ORIGINAL placeholder row preserved (no automatic rewrite)
        assert float(row_d1_orig["nav"]) == pytest.approx(1.0, abs=1e-9)
    # reconciliation treats prior placeholder as warning and verifies against authoritative path
    r = reconcile_paper_store(ps, data, date=d3.isoformat(), accounts=["B001", "B002"])
    assert r["valid"] is True
    assert any(w["code"] == "BENCHMARK_PRIOR_PLACEHOLDER" for w in r["warnings"])
    # Web benchmark check / overview-style auth series agrees on Day3
    from quantlab.paper.benchmark import benchmark_check_for_paper_store
    chk = benchmark_check_for_paper_store(ps, data, d3)
    b002 = next(x for x in chk["accounts"] if x["account_id"] == "B002")
    assert b002["authoritative_nav"] == pytest.approx(exp["nav"], abs=1e-6)
    assert [x["nav"] for x in b002["authoritative_series"]][-1] == pytest.approx(exp["nav"], abs=1e-6)


def test_benchmark_first_nav_row_after_inception_uses_authoritative_close_to_close_and_b001_mapping(tmp_path: Path) -> None:
    from quantlab.paper.benchmark import (
        benchmark_check_for_paper_store,
        benchmark_cumulative_nav,
        clear_benchmark_path_cache,
    )

    store, prov = seed_long_store(tmp_path)
    d1, d2, d3, data = _cont_split(store, prov)
    # Account inception is d1 but pipeline first runs on d2 (missing first NAV row) -> target-day
    # matched interval must be close-to-close from the authoritative resolver, not open-to-close.
    ps, _, _ = make_paper_env(store, effective_from=d1)
    freeze_simple_prediction(ps, strategy_id="low_amount_top30", signal_date=d1, target_date=d2, targets={"000001": 0.5, "000002": 0.5}, mode=MODE_REPLAY)
    pipe = DailyPipeline(
        store, paper_store=ps, mode=MODE_REPLAY, protocol=latest_protocol(ps), data=data,
        config=PipelineConfig(broker_model="THEORETICAL_OPEN", compute_signals=False),
    )
    assert pipe.run(run_date=d2)["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    clear_benchmark_path_cache()
    chk = benchmark_check_for_paper_store(ps, data, d2)
    p1 = next(x for x in chk["accounts"] if x["account_id"] == "P001")
    auth = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d1, target_date=d2)
    assert auth["status"] == READY and auth["first_day"] is False
    assert p1["benchmark"]["is_first_day"] is False
    assert p1["benchmark"]["interval"] == "close_to_close"
    assert p1["benchmark"]["matched_interval_return"] == pytest.approx(auth["daily_return"], abs=1e-9)
    r = reconcile_paper_store(ps, data, date=d2.isoformat(), accounts=["P001"])
    assert r["valid"] is True
    bm = r["results"][0]["benchmark"]
    assert bm["derived"]["interval"] == "close_to_close"
    assert bm["excess_publishable"] is True
    # PAPER account with benchmark_id=B001 resolves the B001 series consistently (not hard-coded CSI500)
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET benchmark_id='B001' WHERE account_id='P001'")
    clear_benchmark_path_cache()
    chk_b1 = benchmark_check_for_paper_store(ps, data, d2, accounts=["P001"])
    p1b = next(x for x in chk_b1["accounts"] if x["account_id"] == "P001")
    auth_b1 = benchmark_cumulative_nav(data, account_id="B001", strategy_id="theoretical_ew_market", inception_date=d1, target_date=d2)
    assert p1b["benchmark"]["benchmark_id"] == "EW_MARKET"
    assert p1b["benchmark"]["matched_interval_return"] == pytest.approx(auth_b1["daily_return"], abs=1e-9)
    # Pre-inception target and null-inception fallback
    pre = benchmark_cumulative_nav(data, account_id="B002", strategy_id="csi500_index", inception_date=d2, target_date=d1)
    assert pre["status"] == "BEFORE_INCEPTION" and pre["nav"] is None
    with ps.transaction() as con:
        con.execute("UPDATE accounts SET benchmark_id='000905', inception_date=NULL WHERE account_id='P001'")
    clear_benchmark_path_cache()
    chk_null = benchmark_check_for_paper_store(ps, data, d2, accounts=["P001"])
    p1n = next(x for x in chk_null["accounts"] if x["account_id"] == "P001")
    assert p1n["authoritative_nav"] is not None and p1n["authoritative_nav"] > 0
