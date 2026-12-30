"""Synthetic TEST DATA fixtures for Phase 8 web workspace tests (never real data)."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.config import Settings
from quantlab.paper.db import PaperStore
from quantlab.web.app import create_app
from quantlab.web.config import WebConfig


def _insert(con: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
    cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
    keys = [k for k in row if k in cols]
    sql = f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({', '.join('?' for _ in keys)})"
    con.execute(sql, [row[k] for k in keys])


def _make_warehouse(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    std = data_dir / "standardized"
    for sub in ("stock_list", "stock_bars", "index_bars", "industry_csrc", "adj_factors"):
        (std / sub).mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": ["000001", "600519"], "name": ["平安银行", "=HYPERLINK(\"http://evil.example\",\"x\")"], "exchange": ["SZ", "SH"],
        "board": ["main", "main"], "list_date": [dt.date(1991, 4, 3), dt.date(2001, 8, 27)], "as_of_date": [dt.date(2026, 12, 24), dt.date(2026, 12, 24)], "source": ["TEST_DATA", "TEST_DATA"],
    }).write_parquet(std / "stock_list" / "part-0.parquet")
    pl.DataFrame({
        "symbol": ["000001"] * 30, "date": [dt.date(2026, 11, i) for i in range(1, 31)], "open": [10.0 + i * 0.1 for i in range(30)],
        "high": [10.2 + i * 0.1 for i in range(30)], "low": [9.9 + i * 0.1 for i in range(30)], "close": [10.1 + i * 0.1 for i in range(30)],
        "volume": [1_000_000.0 + i for i in range(30)], "amount": [1e7 + i for i in range(30)], "pct_chg_pct": [0.5] * 30,
        "turnover_rate_pct": [1.2] * 30, "source": ["TEST_DATA"] * 30,
    }).write_parquet(std / "stock_bars" / "symbol=000001.parquet")
    pl.DataFrame({
        "symbol": ["000905"] * 30, "date": [dt.date(2026, 11, i) for i in range(1, 31)], "open": [5000.0 + i for i in range(30)],
        "high": [5010.0 + i for i in range(30)], "low": [4990.0 + i for i in range(30)], "close": [5005.0 + i for i in range(30)],
        "volume": [1e8] * 30, "amount": [None] * 30, "pct_chg_pct": [0.2] * 30, "turnover_rate_pct": [None] * 30, "source": ["TEST_DATA"] * 30,
    }).write_parquet(std / "index_bars" / "symbol=000905.parquet")
    pl.DataFrame({
        "symbol": ["000001", "600519"], "date": ["2025-09-30", "2025-09-30"], "effective_date": ["2025-09-29", "2025-09-29"],
        "industry_code": ["J66", "C15"], "industry_name": ["货币金融服务", "酒饮料"], "standard": ["TEST"] * 2, "source": ["TEST_DATA"] * 2, "retrieved_at": ["2026-12-25T00:00:00Z"] * 2,
    }).write_parquet(std / "industry_csrc" / "part-0.parquet")
    pl.DataFrame({
        "symbol": ["000001"] * 2, "effective_date": [dt.date(2026, 6, 12), dt.date(2026, 9, 24)], "hfq_factor": [1.5, 1.6], "source": ["TEST_DATA"] * 2,
    }).write_parquet(std / "adj_factors" / "symbol=000001.parquet")

    meta = data_dir / "meta.sqlite"
    con = sqlite3.connect(str(meta))
    con.executescript("""
    CREATE TABLE data_versions (version_id TEXT PRIMARY KEY, created_at TEXT, run_id TEXT, manifest_json TEXT, note TEXT);
    CREATE TABLE dataset_files (dataset TEXT, partition_key TEXT, rel_path TEXT, sha256 TEXT, rows INTEGER, min_date TEXT, max_date TEXT, updated_at TEXT, run_id TEXT, provider TEXT, source_function TEXT);
    CREATE TABLE provenance (id INTEGER PRIMARY KEY, run_id TEXT, dataset TEXT, partition_key TEXT, provider TEXT, provider_version TEXT, source_function TEXT, source_params_json TEXT, source_url TEXT, fetched_at TEXT, latency_s REAL, rows INTEGER, status TEXT, error TEXT, note TEXT, raw_rel_path TEXT);
    CREATE TABLE validation_reports (validation_id TEXT PRIMARY KEY, created_at TEXT, status TEXT, errors INTEGER, warnings INTEGER, report_path TEXT, report_json TEXT);
    CREATE TABLE gaps (dataset TEXT, code TEXT, message TEXT, recorded_at TEXT, run_id TEXT);
    CREATE TABLE runs (run_id TEXT PRIMARY KEY, command TEXT, status TEXT, started_at TEXT, finished_at TEXT, params_json TEXT, data_version TEXT, error TEXT, summary_json TEXT);
    CREATE TABLE jobs (job_id TEXT PRIMARY KEY, command TEXT, status TEXT, pid INTEGER, started_at TEXT, finished_at TEXT, heartbeat_at TEXT, params_json TEXT, progress_json TEXT, log_path TEXT, run_id TEXT, error TEXT);
    CREATE TABLE task_checkpoints (dataset TEXT, partition_key TEXT, signature TEXT, status TEXT, detail TEXT, updated_at TEXT, run_id TEXT);
    CREATE TABLE portfolio_runs (run_id TEXT PRIMARY KEY, created_at TEXT, config_json TEXT, config_hash TEXT, input_hash TEXT, data_version TEXT, metrics_json TEXT, artifacts_dir TEXT, report_path TEXT);
    """)
    manifest = [
        {"dataset": "stock_bars", "rows": 30, "min_date": "2026-11-01", "max_date": "2026-11-30", "sha256": "a" * 8},
        {"dataset": "index_bars", "rows": 30, "min_date": "2026-11-01", "max_date": "2026-11-30", "sha256": "b" * 8},
    ]
    con.execute("INSERT INTO data_versions VALUES (?,?,?,?,?)", ("dv_test_1", "2026-11-30T10:00:00Z", "run_1", json.dumps(manifest), "test sync"))
    manifest2 = [dict(manifest[0]), {**manifest[1], "rows": 31, "max_date": "2026-12-01", "sha256": "c" * 8}]
    con.execute("INSERT INTO data_versions VALUES (?,?,?,?,?)", ("dv_test_2", "2026-12-01T10:00:00Z", "run_2", json.dumps(manifest2), "test sync 2"))
    for ds, rows, min_d, max_d, updated in [("stock_bars", 30, "2026-11-01", "2026-11-30", "2026-11-30T09:00:00Z"), ("index_bars", 30, "2026-11-01", "2026-11-30", "2026-11-30T09:00:00Z"), ("stock_list", 2, None, None, "2026-11-30T09:00:00Z"), ("trade_calendar", 5, "2026-11-01", "2026-12-31", "2026-11-30T09:00:00Z")]:
        con.execute("INSERT INTO dataset_files VALUES (?,?,?,?,?,?,?,?,?,?,?)", (ds, "all", f"{ds}/part.parquet", "sha", rows, min_d, max_d, updated, "run_1", "test_provider", "test_fn"))
    con.execute("INSERT INTO provenance (run_id, dataset, partition_key, provider, provider_version, source_function, source_params_json, source_url, fetched_at, latency_s, rows, status, raw_rel_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", ("run_1", "stock_bars", "symbol=000001", "test_provider", "1.0", "test_fn", "{}", None, "2026-11-30T09:00:00Z", 1.25, 30, "ok", "raw/x.parquet"))
    con.execute("INSERT INTO validation_reports VALUES (?,?,?,?,?,?,?)", ("val_1", "2026-11-30T09:10:00Z", "passed_with_warnings", 0, 1, "/abs/path/report.json", "{\"checks\": []}"))
    con.execute("INSERT INTO gaps VALUES (?,?,?,?,?)", ("st_status", "sh_bj_history_unavailable", "Known gap: SH/BJ ST unknown", "2026-11-30T09:00:00Z", None))
    con.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)", ("run_1", "data sync", "succeeded", "2026-11-30T08:59:00Z", "2026-11-30T09:00:00Z", "{}", "dv_test_1", None, "{}"))
    con.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ("job_1", "data sync", "partial", 1, "2026-11-30T08:50:00Z", "2026-11-30T08:55:00Z", None, "{}", "{}", None, "run_1", "provider timeout TEST_DATA"))
    con.execute("INSERT INTO task_checkpoints VALUES (?,?,?,?,?,?,?)", ("stock_bars", "symbol=000001", "sig", "done", None, "2026-11-30T09:00:00Z", "run_1"))
    con.commit()
    con.close()


def _make_paper(artifacts: Path) -> None:
    db = artifacts / "paper" / "paper.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    ps = PaperStore(db)
    with ps.transaction() as con:
        _insert(con, "accounts", {"account_id": "P001", "strategy_id": "test_momentum", "strategy_version": "1.0.0", "account_type": "PAPER", "name": "P001 TEST", "benchmark_id": "000905", "initial_capital": "1000000.00", "currency": "CNY", "available_cash": "90000.00", "frozen_cash": "0.00", "unsettled_cash": "0.00", "market_value": "930000.00", "total_equity": "1020000.00", "realized_pnl": "5000.00", "unrealized_pnl": "15000.00", "daily_pnl": "20000.00", "cumulative_pnl": "20000.00", "total_cost": "300.00", "accumulated_dividend": "0.00", "nav": "1.020000", "inception_date": "2026-12-28", "current_trading_date": "2026-12-29", "status": "ACTIVE", "protocol_version": "test_protocol_v1", "rebalance_frequency": "weekly", "rebalance_every_n": 5, "config_json": "{\"role\":\"tradable\"}", "created_at": "2026-12-28T01:00:00Z", "updated_at": "2026-12-29T07:00:00Z"})
        _insert(con, "accounts", {"account_id": "P002", "strategy_id": "test_pending", "strategy_version": "1.0.0", "account_type": "PAPER", "name": "P002 TEST pending", "benchmark_id": "000905", "initial_capital": "1000000.00", "currency": "CNY", "available_cash": "1000000.00", "frozen_cash": "0.00", "unsettled_cash": "0.00", "market_value": "0.00", "total_equity": "1000000.00", "realized_pnl": "0.00", "unrealized_pnl": "0.00", "daily_pnl": "0.00", "cumulative_pnl": "0.00", "total_cost": "0.00", "accumulated_dividend": "0.00", "nav": "1.000000", "inception_date": "2026-12-30", "status": "PENDING_START", "protocol_version": "test_protocol_v1", "config_json": "{}", "created_at": "2026-12-29T01:00:00Z", "updated_at": "2026-12-29T01:00:00Z"})
        _insert(con, "accounts", {"account_id": "B002", "strategy_id": "csi500_index", "strategy_version": "1.0.0", "account_type": "BENCHMARK_THEORETICAL", "name": "B002 TEST csi500", "benchmark_id": "000905", "initial_capital": "1000000.00", "currency": "CNY", "available_cash": "1000000.00", "frozen_cash": "0.00", "unsettled_cash": "0.00", "market_value": "0.00", "total_equity": "1000000.00", "nav": "1.000000", "inception_date": "2026-12-28", "status": "ACTIVE", "created_at": "2026-12-28T01:00:00Z", "updated_at": "2026-12-29T07:00:00Z"})
        _insert(con, "accounts", {"account_id": "B001", "strategy_id": "theoretical_ew_market", "strategy_version": "1.0.0", "account_type": "BENCHMARK_THEORETICAL", "name": "B001 TEST benchmark", "benchmark_id": "000905", "initial_capital": "1000000.00", "currency": "CNY", "available_cash": "1000000.00", "frozen_cash": "0.00", "unsettled_cash": "0.00", "market_value": "0.00", "total_equity": "1000000.00", "nav": "1.000000", "inception_date": "2026-12-28", "status": "ACTIVE", "created_at": "2026-12-28T01:00:00Z", "updated_at": "2026-12-29T07:00:00Z"})
        for i, d in enumerate(["2026-12-28", "2026-12-29"]):
            _insert(con, "nav_history", {"account_id": "P001", "trading_date": d, "nav": "1.000000" if i == 0 else "1.020000", "total_equity": "1000000.00" if i == 0 else "1020000.00", "available_cash": "100000.00" if i == 0 else "90000.00", "frozen_cash": "0.00", "unsettled_cash": "0.00", "market_value": "900000.00" if i == 0 else "930000.00", "daily_return": "0.0" if i == 0 else "0.02", "daily_pnl": "0.0" if i == 0 else "20000.00", "cumulative_return": "0.0" if i == 0 else "0.02", "benchmark_nav": "1.0" if i == 0 else "1.01", "drawdown": "0.0" if i == 0 else "0.0", "created_at": f"{d}T07:00:00Z"})
            _insert(con, "nav_history", {"account_id": "B001", "trading_date": d, "nav": "1.000000" if i == 0 else "1.010000", "total_equity": "1000000.00" if i == 0 else "1010000.00", "available_cash": "1000000.00", "frozen_cash": "0.00", "unsettled_cash": "0.00", "market_value": "0.00", "daily_return": "0.0" if i == 0 else "0.01", "daily_pnl": "0.0" if i == 0 else "10000.00", "cumulative_return": "0.0" if i == 0 else "0.01", "benchmark_nav": "1.0" if i == 0 else "1.01", "drawdown": "0.0", "created_at": f"{d}T07:00:00Z"})
        for i, d in enumerate(["2026-12-28", "2026-12-29"]):
            _insert(con, "nav_history", {"account_id": "B002", "trading_date": d, "nav": "1.000000" if i == 0 else "1.010000", "total_equity": "1000000.00" if i == 0 else "1010000.00", "available_cash": "0.00", "frozen_cash": "0.00", "unsettled_cash": "0.00", "market_value": "1000000.00", "daily_return": "0.0" if i == 0 else "0.01", "daily_pnl": "0.0" if i == 0 else "10000.00", "cumulative_return": "0.0" if i == 0 else "0.01", "benchmark_nav": "1.0" if i == 0 else "1.01", "drawdown": "0.0", "created_at": f"{d}T07:00:00Z"})
        _insert(con, "positions", {"account_id": "P001", "symbol": "000001", "total_quantity": 1000, "available_quantity": 900, "frozen_quantity": 100, "today_buy_quantity": 100, "average_cost": "10.00", "cost_basis": "10000.00", "last_price": "11.00", "market_value": "11000.00", "target_weight": "0.5", "actual_weight": "0.0108", "unrealized_pnl": "1000.00", "realized_pnl": "0.00", "holding_days": 3, "entry_date": "2026-12-28", "last_trade_date": "2026-12-29", "valuation_status": "LIVE_PRICE", "suspension_status": "NORMAL", "delisting_status": "NONE", "stale_days": 0, "updated_at": "2026-12-29T07:00:00Z"})
        _insert(con, "paper_predictions", {"prediction_id": "pred_1", "strategy_id": "test_momentum", "strategy_version": "1.0.0", "signal_date": "2026-12-28", "target_execution_date": "2026-12-29", "target_execution_time": "2026-12-29T01:30:00Z", "payload_json": "{\"target_weights\": {\"000001\": 0.5}}", "content_hash": "h1", "data_version": "dv_test_1", "mode": "FORWARD_PAPER", "source": "test", "frozen_at": "2026-12-28T08:00:00Z"})
        _insert(con, "orders", {"order_id": "ord_1", "account_id": "P001", "prediction_id": "pred_1", "symbol": "000001", "side": "BUY", "requested_quantity": 1000, "filled_quantity": 1000, "remaining_quantity": 0, "reference_price": "10.00", "average_fill_price": "10.01", "order_type": "MARKET_OPEN", "submitted_at": "2026-12-29T01:30:01Z", "target_execution_time": "2026-12-29T01:30:00Z", "status": "FILLED", "reject_reason": None, "cost": "5.00", "source_signal": "TEST_DATA", "trading_date": "2026-12-29", "broker_model": "THEORETICAL_OPEN", "target_weight": "0.5", "meta_json": "{}", "created_at": "2026-12-29T01:30:01Z", "updated_at": "2026-12-29T01:30:02Z"})
        _insert(con, "orders", {"order_id": "ord_2", "account_id": "P001", "prediction_id": "pred_1", "symbol": "000001", "side": "SELL", "requested_quantity": 200, "filled_quantity": 0, "remaining_quantity": 200, "reference_price": "11.00", "status": "REJECTED", "reject_reason": "INSUFFICIENT_QUANTITY", "trading_date": "2026-12-29", "created_at": "2026-12-29T01:30:03Z", "updated_at": "2026-12-29T01:30:03Z", "target_weight": "0.1", "meta_json": "{}"})
        _insert(con, "order_events", {"order_id": "ord_1", "ts": "2026-12-29T01:30:01Z", "event_type": "CREATED", "detail_json": "{\"quantity\": 1000}"})
        _insert(con, "order_events", {"order_id": "ord_1", "ts": "2026-12-29T01:30:02Z", "event_type": "FILLED", "detail_json": "{\"filled_quantity\": 1000}"})
        _insert(con, "trades", {"trade_id": "tr_1", "order_id": "ord_1", "account_id": "P001", "symbol": "000001", "side": "BUY", "quantity": 1000, "price": "10.01", "notional": "10010.00", "commission": "5.00", "stamp_duty": "0.00", "transfer_fee": "0.10", "slippage_cost": "5.00", "impact_cost": "0.00", "total_cost": "5.10", "trading_date": "2026-12-29", "executed_at": "2026-12-29T09:30:00+08:00", "broker_model": "THEORETICAL_OPEN", "idempotency_key": "k1"})
        _insert(con, "ledger", {"event_id": "ev_1", "account_id": "P001", "trading_date": "2026-12-28", "effective_timestamp": "2026-12-28T01:00:00Z", "recorded_at": "2026-12-28T01:00:00Z", "event_type": "INITIAL_CAPITAL", "quantity": 0, "amount": "1000000.00", "fee": "0.00", "cash_before": "0.00", "cash_after": "1000000.00", "position_before": 0, "position_after": 0, "source_event": "account_open", "idempotency_key": "P001|INITIAL_CAPITAL"})
        _insert(con, "ledger", {"event_id": "ev_2", "account_id": "P001", "trading_date": "2026-12-29", "effective_timestamp": "2026-12-29T01:30:02Z", "recorded_at": "2026-12-29T01:30:02Z", "event_type": "BUY", "symbol": "000001", "quantity": 1000, "price": "10.01", "amount": "-10010.00", "fee": "0.00", "cash_before": "1000000.00", "cash_after": "989990.00", "position_before": 0, "position_after": 1000, "order_id": "ord_1", "trade_id": "tr_1", "source_event": "paper_broker", "idempotency_key": "tr_1|BUY"})
        _insert(con, "risk_snapshots", {"account_id": "P001", "trading_date": "2026-12-29", "payload_json": json.dumps({"metrics": {"account_id": "P001", "current_drawdown": 0.0, "max_drawdown": -0.01, "max_single_name_weight": 0.5, "cash_ratio": 0.088, "turnover": 0.2, "annualized_sharpe": None, "rolling_vol_20d_annualized": None, "stale_valuation_count": 0, "frozen_cash": 0.0, "total_equity": 1020000.0, "industry_exposure": {}}, "rules_version": "1.0.0"}), "created_at": "2026-12-29T07:00:00Z"})
        # PENDING_START account: stored placeholder zeros must be surfaced as null (not real 0).
        _insert(con, "risk_snapshots", {"account_id": "P002", "trading_date": "2026-12-29", "payload_json": json.dumps({"metrics": {"account_id": "P002", "current_drawdown": 0.0, "max_drawdown": 0.0, "max_single_name_weight": 0.0, "cash_ratio": 1.0, "gross_exposure": 0.0, "turnover": 0.0, "annualized_sharpe": 0.0, "rolling_vol_20d_annualized": 0.0, "stale_valuation_count": 0, "frozen_cash": 0.0, "total_equity": 1000000.0, "industry_exposure": {}}, "rules_version": "1.0.0"}), "created_at": "2026-12-29T07:00:00Z"})
        _insert(con, "risk_alerts", {"alert_id": "al_1", "account_id": "P001", "trading_date": "2026-12-29", "rule_id": "max_single_name_weight", "severity": "WARNING", "metric": "max_single_name_weight", "value": "0.500000", "threshold": "0.200000", "message": "TEST_DATA concentration warning", "action_taken": "recorded_alert_only_no_behaviour_change", "created_at": "2026-12-29T07:00:00Z"})
        _insert(con, "attribution", {"account_id": "P001", "trading_date": "2026-12-29", "payload_json": json.dumps({"account_id": "P001", "actual_daily_pnl": 20000.0, "components": {"security_selection": 15000.0, "market_return_contribution": 5000.0, "transaction_cost": -5.1, "slippage": -5.0, "corporate_action": 0.0, "delisting_loss": 0.0, "residual": 5.1}, "residual": 5.1, "per_symbol": [{"symbol": "000001", "prev_quantity": 0, "end_quantity": 1000, "price_pnl": 1000.0, "overnight_pnl": 0.0, "intraday_pnl": 1000.0, "fees": 5.1, "slippage": 0.0, "corporate_action": 0.0, "delisting": 0.0, "total_contribution": 1000.0}], "top_contributors": [{"symbol": "000001", "contribution": 1000.0}], "top_detractors": [], "informational_non_additive": {"cash_drag_vs_benchmark": -1.0, "overnight_pnl": 0.0, "intraday_pnl": 1000.0, "benchmark_return": 0.01, "gross_exposure_prev": 0.9, "cash_weight_prev": 0.1}, "reconciliation": {"matches_actual_daily_pnl": True}, "unfilled_orders": [], "anomalies": [], "schema": "quantlab.paper_attribution.v1", "status": "DECOMPOSED"}), "created_at": "2026-12-29T07:00:00Z"})
        _insert(con, "attribution", {"account_id": "P002", "trading_date": "2026-12-29", "payload_json": json.dumps({"account_id": "P002", "actual_daily_pnl": 0.0, "components": {"security_selection": 0.0, "market_return_contribution": 0.0, "transaction_cost": 0.0, "slippage": 0.0, "corporate_action": 0.0, "delisting_loss": 0.0, "residual": 0.0}, "residual": 0.0, "per_symbol": [], "top_contributors": [], "top_detractors": [], "informational_non_additive": {"cash_drag_vs_benchmark": 0.0, "overnight_pnl": 0.0, "intraday_pnl": 0.0, "benchmark_return": None, "gross_exposure_prev": None, "cash_weight_prev": 1.0}, "reconciliation": {"matches_actual_daily_pnl": True}, "unfilled_orders": [], "anomalies": [], "schema": "quantlab.paper_attribution.v1", "status": "NO_PRIOR_DAY"}), "created_at": "2026-12-29T07:00:00Z"})
        _insert(con, "daily_runs", {"run_id": "day_test_20261229", "run_date": "2026-12-29", "mode": "FORWARD_PAPER", "status": "COMPLETED_WITH_WARNINGS", "started_at": "2026-12-29T13:00:00Z", "finished_at": "2026-12-29T13:05:00Z", "config_hash": "cfg", "data_version": "dv_test_1", "meta_json": "{\"n_steps_completed\": 17, \"protocol\": \"test_protocol_v1\"}"})
        for no in range(1, 18):
            status = "COMPLETED_WITH_WARNINGS" if no == 10 else "COMPLETED"
            _insert(con, "run_steps", {"run_id": "day_test_20261229", "step_no": no, "step_name": f"Step {no}", "status": status, "started_at": "2026-12-29T13:00:00Z", "finished_at": "2026-12-29T13:00:01Z", "elapsed_s": 0.1, "retry_count": 0, "gate_ok": 1, "outputs_json": "{}"})
    ps2 = PaperStore(db, read_only=True)
    assert ps2.fetchone("SELECT COUNT(*) c FROM accounts")["c"] == 4


def _make_forward(artifacts: Path) -> None:
    db = artifacts / "forward" / "forward.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db))
    con.executescript("""
    CREATE TABLE observations (observation_id TEXT PRIMARY KEY, strategy_id TEXT, strategy_version TEXT, signal_date TEXT, target_execution_date TEXT, generated_at TEXT, data_available_at TEXT, data_cutoff TEXT, target_execution_time TEXT, provenance TEXT, lifecycle_status TEXT, immutable_prediction_hash TEXT, source_data_hash TEXT, source_code_hash TEXT, payload_path TEXT, insufficient_reason TEXT, created_at TEXT, started_at TEXT, computed_at TEXT, committed_at TEXT, proof_level TEXT, payload_created_at TEXT, persistence_started_at TEXT, persistence_confirmed_at TEXT, source_data_available_at TEXT);
    CREATE TABLE evaluations (evaluation_id TEXT PRIMARY KEY, observation_id TEXT, evaluated_at TEXT, status TEXT, realized_return REAL, payload_path TEXT);
    CREATE TABLE evaluation_attempts (attempt_id TEXT PRIMARY KEY, observation_id TEXT, attempted_at TEXT, lifecycle_state TEXT, reason TEXT, realized_return REAL, payload_path TEXT, data_signature TEXT, schema_version TEXT, created_at TEXT);
    CREATE TABLE strategies (strategy_id TEXT, strategy_version TEXT, content_hash TEXT, payload_json TEXT, registered_at TEXT);
    CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, event TEXT, observation_id TEXT, detail_json TEXT);
    CREATE TABLE publication_confirmations (observation_id TEXT PRIMARY KEY, confirmed INTEGER, proof_level TEXT, provenance TEXT, confirmed_at TEXT);
    """)
    obs = [
        ("o_valid", "s1", "2026-12-20", "2026-12-21", "TRUE_PROSPECTIVE", "EVALUATED"),
        ("o_pending", "s1", "2026-12-29", "2026-12-30", "TRUE_PROSPECTIVE", "PENDING"),
        ("o_wait", "s2", "2026-12-29", "2026-12-30", "TRUE_PROSPECTIVE", "WAITING_FOR_DATA"),
        ("o_failed", "s2", "2026-12-22", "2026-12-23", "TRUE_PROSPECTIVE", "FAILED"),
        ("o_insuff", "s1", "2026-12-10", "2026-12-11", "BACKFILLED", "INSUFFICIENT_DATA"),
        ("o_invalid", "s2", "2026-12-10", "2026-12-11", "INVALID", "INVALID"),
    ]
    for oid, sid, sig, tgt, prov, life in obs:
        con.execute("INSERT INTO observations (observation_id, strategy_id, strategy_version, signal_date, target_execution_date, generated_at, data_available_at, data_cutoff, target_execution_time, provenance, lifecycle_status, immutable_prediction_hash, source_data_hash, source_code_hash, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, sid, "1.0.0", sig, tgt, f"{sig}T07:05:00Z", f"{sig}T07:00:00Z", sig, f"{tgt}T01:30:00Z", prov, life, f"hash_{oid}", "dv_test", "code", f"{sig}T07:05:01Z"))
    con.execute("INSERT INTO evaluations VALUES (?,?,?,?,?,?)", ("e1", "o_valid", "2026-12-22T07:00:00Z", "EVALUATED", 0.0123, None))
    con.execute("INSERT INTO evaluations VALUES (?,?,?,?,?,?)", ("e2", "o_insuff", "2026-12-12T07:00:00Z", "INSUFFICIENT_DATA", None, None))
    con.execute("INSERT INTO evaluation_attempts VALUES (?,?,?,?,?,?,?,?,?,?)", ("a1", "o_valid", "2026-12-22T07:00:00Z", "EVALUATED", None, 0.0123, None, "sig", "v2", "2026-12-22T07:00:00Z"))
    con.execute("INSERT INTO strategies VALUES (?,?,?,?,?)", ("s1", "1.0.0", "h1", json.dumps({"title": "TEST strategy 1", "kind": "test", "factor_expression": "test_factor"}), "2026-12-01T00:00:00Z"))
    con.execute("INSERT INTO strategies VALUES (?,?,?,?,?)", ("s2", "1.0.0", "h2", json.dumps({"title": "TEST strategy 2", "kind": "test", "factor_expression": "test_factor_2"}), "2026-12-01T00:00:00Z"))
    con.execute("INSERT INTO publication_confirmations VALUES (?,?,?,?,?)", ("o_valid", 1, "V3_PERSISTENCE_CONFIRMED", "TRUE_PROSPECTIVE", "2026-12-20T07:06:00Z"))
    con.commit()
    con.close()


def _make_papers(artifacts: Path) -> None:
    reg = artifacts / "papers" / "registry.sqlite"
    reg.parent.mkdir(parents=True, exist_ok=True)
    (artifacts / "papers" / "files").mkdir(parents=True, exist_ok=True)
    (artifacts / "papers" / "files" / "testdoc.pdf").write_bytes(b"%PDF-1.4 TEST DATA ONLY\n")
    con = sqlite3.connect(str(reg))
    con.executescript("""
    CREATE TABLE papers (paper_id TEXT PRIMARY KEY, title TEXT, authors_json TEXT, publication_year INTEGER, journal TEXT, doi TEXT, arxiv_id TEXT, ssrn_id TEXT, source_url TEXT, publication_version TEXT, abstract TEXT, keywords_json TEXT, research_topics_json TEXT, asset_class TEXT, market TEXT, sample_period TEXT, data_sources_json TEXT, citation_metadata_json TEXT, license TEXT, local_file TEXT, content_hash TEXT, imported_at TEXT, extraction_status TEXT, replication_status TEXT, metadata_json TEXT);
    CREATE TABLE paper_versions (version_id TEXT PRIMARY KEY, paper_id TEXT, label TEXT, doi TEXT, arxiv_id TEXT, ssrn_id TEXT, source_url TEXT, publication_version TEXT, local_file TEXT, content_hash TEXT, imported_at TEXT, notes TEXT);
    CREATE TABLE evidence (evidence_id TEXT PRIMARY KEY, paper_id TEXT, document_version TEXT, evidence_type TEXT, page_number INTEGER, section TEXT, equation_number TEXT, table_number TEXT, bbox_json TEXT, source_text TEXT, source_hash TEXT, extraction_method TEXT, confidence TEXT, verification_status TEXT, note TEXT, created_at TEXT);
    """)
    con.execute("INSERT INTO papers (paper_id, title, authors_json, publication_year, journal, market, sample_period, research_topics_json, extraction_status, replication_status, local_file, content_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ("test_paper", "TEST DATA Paper", "[\"Test Author\"]", 2020, "TEST Journal", "Synthetic", "2020-2021", "[\"test\"]", "EXTRACTED", "COMPLETED_CROSS_MARKET", "files/testdoc.pdf", "hash"))
    con.execute("INSERT INTO papers (paper_id, title, authors_json, publication_year, journal, market, sample_period, research_topics_json, extraction_status, replication_status, local_file, content_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ("evil_paper", "TEST DATA traversal", "[]", 2020, "TEST", "Synthetic", "2020", "[]", "NO_FILE", "ACCESS_BLOCKED", "../outside.pdf", "hash2"))
    con.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("ev1", "test_paper", "v1", "result", 3, "Table 1", None, "1", None, "TEST_DATA original result +1.20%", "h", "test", "high", "VERIFIED", None, "2026-12-01T00:00:00Z"))
    con.commit()
    con.close()


def make_workspace(tmp_path: Path) -> WebConfig:
    data_dir = tmp_path / "data"
    artifacts = tmp_path / "artifacts"
    _make_warehouse(data_dir)
    _make_paper(artifacts)
    _make_forward(artifacts)
    _make_papers(artifacts)
    (artifacts / "logs").mkdir(parents=True, exist_ok=True)
    logs = [
        {"ts": "2026-12-29T13:00:00Z", "level": "INFO", "component": "daily_pipeline", "event": "run_started", "trace_id": "tr_test_1", "run_id": "day_test_20261229"},
        {"ts": "2026-12-29T13:00:01Z", "level": "ERROR", "component": "daily_pipeline", "event": "step_failed", "trace_id": "tr_test_1", "run_id": "day_test_20261229", "reason": "<script>alert(1)</script> /Users/secret/path"},
    ]
    (artifacts / "logs" / "operations.jsonl").write_text("\n".join(json.dumps(x) for x in logs) + "\n", encoding="utf-8")
    # Synthetic backup snapshot with a real SQLite file + WAL/SHM sidecars so web
    # health/backups endpoints can be regression-tested for zero sidecar mtime changes.
    import hashlib
    import shutil

    bdir = artifacts / "backups" / "backup_test"
    bdir.mkdir(parents=True, exist_ok=True)
    src_db = artifacts / "paper" / "paper.sqlite"
    snap = bdir / "paper.sqlite"
    shutil.copy2(src_db, snap)
    for suffix in ("-wal", "-shm"):
        side = Path(str(src_db) + suffix)
        if side.exists():
            shutil.copy2(side, Path(str(snap) + suffix))
    snap_bytes = snap.stat().st_size
    snap_sha = hashlib.sha256(snap.read_bytes()).hexdigest()
    files_manifest = [{"path": "paper.sqlite", "bytes": snap_bytes, "sha256": snap_sha}]
    for suffix in ("-wal", "-shm"):
        sp = Path(str(snap) + suffix)
        if sp.exists():
            files_manifest.append({"path": sp.name, "bytes": sp.stat().st_size, "sha256": hashlib.sha256(sp.read_bytes()).hexdigest()})
    (bdir / "manifest.json").write_text(json.dumps({
        "backup_id": "backup_test", "schema": "quantlab.backup_manifest.v1", "created_at": "2026-12-29T14:00:00Z",
        "data_version": "dv_test_1", "files": files_manifest,
        "databases": {"paper": {"present": True, "integrity_check": "ok", "table_counts": {"accounts": 4}, "size_bytes": snap_bytes}},
        "integrity_check": True, "verification": {"ok": True},
    }), encoding="utf-8")
    rl = artifacts / "research" / "res_factor_library_2016_2025"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "factor_summary.json").write_text(json.dumps({
        "research_data_version": "dv_test_1",
        "factors": {
            "reversal_20": {
                "quantile": {
                    "h5_g10": {"n_groups": 10, "horizon": 5, "groups": [{"quantile": i, "mean_forward_return": i * 0.001 - 0.004, "win_rate": 0.4 + i * 0.02, "turnover": 0.2, "n_dates": 100} for i in range(1, 11)]},
                    "h5_g5": {"n_groups": 5, "horizon": 5, "groups": [{"quantile": i, "mean_forward_return": i * 0.001, "win_rate": 0.5, "turnover": 0.1, "n_dates": 100} for i in range(1, 6)]},
                },
                "ic": {"by_horizon": {"h5": {"horizon": 5, "rank_ic": {"mean": -0.02, "t_stat": -2.1, "n_dates": 100, "monthly_mean": {"2024-01": -0.03, "2024-02": -0.01}}}}},
                "decay": {"horizons": []},
            },
        },
    }), encoding="utf-8")
    # Synthetic readiness report (TEST DATA) with full calendar validation for Health page tests.
    rdir = artifacts / "paper" / "readiness"
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / "readiness_2026-11-30.json").write_text(json.dumps({
        "schema": "quantlab.dataset_readiness.v1",
        "expected_trading_date": "2026-11-30",
        "assessed_at": "2026-11-30T09:05:00Z",
        "overall_status": "PARTIAL",
        "publication_cutoff_cst": "2026-11-30T21:00:00+08:00",
        "data_version": "dv_test_2",
        "note": "TEST_DATA readiness report",
        "datasets": {
            "stock_bars": {"dataset_name": "stock_bars", "readiness_status": "PARTIAL", "expected_trading_date": "2026-11-30", "latest_date": "2026-11-30", "coverage_ratio": 0.5, "expected_symbols": 2, "received_symbols": 1, "missing_symbols": ["600519"], "missing_symbols_count": 1, "suspended_symbols_count": 0, "delisted_symbols_count": 0, "duplicate_rows": 0, "invalid_rows": 0, "reason": "TEST_DATA partial stock bars"},
            "index_bars": {"dataset_name": "index_bars", "readiness_status": "READY", "expected_trading_date": "2026-11-30", "latest_date": "2026-11-30", "coverage_ratio": 1.0, "expected_symbols": 4, "received_symbols": 4, "missing_symbols": [], "missing_symbols_count": 0, "suspended_symbols_count": 0, "delisted_symbols_count": 0, "duplicate_rows": 0, "invalid_rows": 0, "reason": None, "extra": {"required_symbols": ["000300", "000905", "000852", "932000"]}},
            "corporate_actions": {"dataset_name": "corporate_actions", "readiness_status": "READY", "expected_trading_date": "2026-11-30", "latest_date": "2026-11-30", "coverage_ratio": 1.0, "expected_symbols": 0, "received_symbols": 0, "missing_symbols": [], "missing_symbols_count": 0, "reason": None},
            "trade_calendar": {"dataset_name": "trade_calendar", "readiness_status": "READY", "expected_trading_date": "2026-11-30", "latest_date": "2027-12-31", "coverage_ratio": 1.0, "expected_symbols": 1, "received_symbols": 1, "missing_symbols": [], "missing_symbols_count": 0, "reason": "TEST_DATA calendar covers horizon"},
        },
        "calendar_validation": {
            "ok": True, "n_dates": 5, "min_date": "2026-11-01", "max_date": "2027-12-31",
            "last_trading_day_2026": "2026-12-31", "first_trading_day_2027": "2027-01-04",
            "duplicate_dates": 0, "cross_year_continuous": True, "issues": [],
            "holiday_gaps": [], "large_gaps": [], "note": "TEST_DATA calendar validation",
        },
    }), encoding="utf-8")
    (artifacts / "paper" / "reports").mkdir(parents=True, exist_ok=True)
    (artifacts / "paper" / "reports" / "scheduler_status.json").write_text(json.dumps({"config": {"label": "com.quantlab.paper.daily", "timezone": "Asia/Shanghai", "times": ["17:30"], "max_retries_per_day": 3, "mode": "forward"}, "launchd_plist_installed": False, "lock": {"exists": True, "locked": False, "last_holder": "{\"pid\": 123, \"acquired_at\": \"2026-12-29T14:00:00Z\", \"host\": \"x\"}"}, "next_retry_times_cst": ["17:30"]}), encoding="utf-8")
    return WebConfig(settings=Settings(data_dir=data_dir, artifacts_dir=artifacts), default_mode="FORWARD_PAPER", replay_window="60d", frontend_dir=tmp_path / "no_frontend")


def client_for(cfg: WebConfig):
    from fastapi.testclient import TestClient

    app = create_app(cfg)
    return TestClient(app, raise_server_exceptions=False)
