"""SQLite persistence for Phase 7 paper trading accounts, orders, ledger and pipeline state.

Money/price values are persisted as canonical decimal TEXT to avoid floating-point
drift; callers convert via :func:`quantlab.paper.util.fnum`.  The paper database
is separate from the production forward ledger (``forward.sqlite``) and never
writes to it.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

PAPER_DB_REL = "paper/paper.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    strategy_content_hash TEXT,
    account_type TEXT NOT NULL DEFAULT 'PAPER',
    name TEXT,
    benchmark_id TEXT,
    initial_capital TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'CNY',
    available_cash TEXT NOT NULL DEFAULT '0.00',
    frozen_cash TEXT NOT NULL DEFAULT '0.00',
    unsettled_cash TEXT NOT NULL DEFAULT '0.00',
    market_value TEXT NOT NULL DEFAULT '0.00',
    total_equity TEXT NOT NULL DEFAULT '0.00',
    realized_pnl TEXT NOT NULL DEFAULT '0.00',
    unrealized_pnl TEXT NOT NULL DEFAULT '0.00',
    daily_pnl TEXT NOT NULL DEFAULT '0.00',
    cumulative_pnl TEXT NOT NULL DEFAULT '0.00',
    total_cost TEXT NOT NULL DEFAULT '0.00',
    accumulated_dividend TEXT NOT NULL DEFAULT '0.00',
    nav TEXT NOT NULL DEFAULT '1.000000',
    inception_date TEXT,
    current_trading_date TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING_START',
    protocol_version TEXT,
    rebalance_frequency TEXT NOT NULL DEFAULT 'weekly',
    rebalance_every_n INTEGER NOT NULL DEFAULT 5,
    last_rebalance_signal_date TEXT,
    last_target_hash TEXT,
    last_target_json TEXT,
    config_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS positions (
    account_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    total_quantity INTEGER NOT NULL DEFAULT 0,
    available_quantity INTEGER NOT NULL DEFAULT 0,
    frozen_quantity INTEGER NOT NULL DEFAULT 0,
    today_buy_quantity INTEGER NOT NULL DEFAULT 0,
    average_cost TEXT NOT NULL DEFAULT '0.0000',
    cost_basis TEXT NOT NULL DEFAULT '0.00',
    last_price TEXT NOT NULL DEFAULT '0.0000',
    market_value TEXT NOT NULL DEFAULT '0.00',
    target_weight TEXT NOT NULL DEFAULT '0.000000',
    actual_weight TEXT NOT NULL DEFAULT '0.000000',
    unrealized_pnl TEXT NOT NULL DEFAULT '0.00',
    realized_pnl TEXT NOT NULL DEFAULT '0.00',
    holding_days INTEGER NOT NULL DEFAULT 0,
    entry_date TEXT,
    last_trade_date TEXT,
    valuation_status TEXT NOT NULL DEFAULT 'LIVE_PRICE',
    suspension_status TEXT NOT NULL DEFAULT 'TRADING',
    delisting_status TEXT NOT NULL DEFAULT 'LISTED',
    stale_days INTEGER NOT NULL DEFAULT 0,
    price_as_of TEXT,
    last_valid_price TEXT NOT NULL DEFAULT '0.0000',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, symbol)
);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    prediction_id TEXT,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    requested_quantity INTEGER NOT NULL,
    filled_quantity INTEGER NOT NULL DEFAULT 0,
    remaining_quantity INTEGER NOT NULL,
    reference_price TEXT,
    average_fill_price TEXT,
    order_type TEXT NOT NULL DEFAULT 'MARKET_OPEN',
    submitted_at TEXT,
    target_execution_time TEXT,
    status TEXT NOT NULL,
    reject_reason TEXT,
    cost TEXT NOT NULL DEFAULT '0.00',
    source_signal TEXT,
    idempotency_key TEXT UNIQUE,
    trading_date TEXT NOT NULL,
    broker_model TEXT,
    target_weight TEXT,
    meta_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_account_date ON orders (account_id, trading_date);
CREATE TABLE IF NOT EXISTS order_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail_json TEXT
);
CREATE TABLE IF NOT EXISTS trades (
    trade_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    account_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price TEXT NOT NULL,
    notional TEXT NOT NULL,
    commission TEXT NOT NULL,
    stamp_duty TEXT NOT NULL,
    transfer_fee TEXT NOT NULL,
    slippage_cost TEXT NOT NULL,
    impact_cost TEXT NOT NULL,
    total_cost TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    executed_at TEXT NOT NULL,
    broker_model TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    meta_json TEXT,
    reference_price TEXT,
    execution_price TEXT,
    execution_notional TEXT,
    effective_price TEXT,
    total_execution_cost TEXT,
    execution_model_version TEXT
);
CREATE INDEX IF NOT EXISTS idx_trades_account_date ON trades (account_id, trading_date);
CREATE TABLE IF NOT EXISTS ledger (
    event_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    effective_timestamp TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    symbol TEXT,
    quantity INTEGER NOT NULL DEFAULT 0,
    price TEXT,
    amount TEXT NOT NULL DEFAULT '0.00',
    fee TEXT NOT NULL DEFAULT '0.00',
    cash_before TEXT NOT NULL,
    cash_after TEXT NOT NULL,
    position_before INTEGER NOT NULL DEFAULT 0,
    position_after INTEGER NOT NULL DEFAULT 0,
    order_id TEXT,
    trade_id TEXT,
    source_event TEXT,
    data_version TEXT,
    idempotency_key TEXT UNIQUE,
    detail_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_ledger_account_date ON ledger (account_id, trading_date);
CREATE TABLE IF NOT EXISTS nav_history (
    account_id TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    nav TEXT NOT NULL,
    total_equity TEXT NOT NULL,
    available_cash TEXT NOT NULL,
    frozen_cash TEXT NOT NULL,
    unsettled_cash TEXT NOT NULL,
    market_value TEXT NOT NULL,
    daily_return TEXT NOT NULL,
    daily_pnl TEXT NOT NULL,
    cumulative_return TEXT NOT NULL,
    benchmark_nav TEXT,
    drawdown TEXT,
    snapshot_json TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (account_id, trading_date)
);
CREATE TABLE IF NOT EXISTS risk_alerts (
    alert_id TEXT PRIMARY KEY,
    account_id TEXT,
    trading_date TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL,
    metric TEXT,
    value TEXT,
    threshold TEXT,
    message TEXT,
    action_taken TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (account_id, trading_date, rule_id)
);
CREATE TABLE IF NOT EXISTS risk_snapshots (
    account_id TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (account_id, trading_date)
);
CREATE TABLE IF NOT EXISTS attribution (
    account_id TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (account_id, trading_date)
);
CREATE TABLE IF NOT EXISTS daily_runs (
    run_id TEXT PRIMARY KEY,
    run_date TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    config_hash TEXT,
    data_version TEXT,
    error TEXT,
    meta_json TEXT
);
CREATE TABLE IF NOT EXISTS run_steps (
    run_id TEXT NOT NULL,
    step_no INTEGER NOT NULL,
    step_name TEXT NOT NULL,
    status TEXT NOT NULL,
    idempotency_key TEXT,
    started_at TEXT,
    finished_at TEXT,
    elapsed_s REAL,
    error_code TEXT,
    reason TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    gate_ok INTEGER NOT NULL DEFAULT 1,
    inputs_json TEXT,
    outputs_json TEXT,
    PRIMARY KEY (run_id, step_no)
);
CREATE TABLE IF NOT EXISTS paper_predictions (
    prediction_id TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    target_execution_date TEXT NOT NULL,
    target_execution_time TEXT,
    payload_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    data_version TEXT,
    mode TEXT NOT NULL,
    source TEXT NOT NULL,
    source_observation_id TEXT,
    source_immutable_hash TEXT,
    frozen_at TEXT NOT NULL,
    UNIQUE (strategy_id, strategy_version, target_execution_date)
);
CREATE TABLE IF NOT EXISTS protocols (
    protocol_id TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    frozen_at TEXT NOT NULL,
    effective_from TEXT,
    target_open TEXT,
    status TEXT NOT NULL DEFAULT 'FROZEN'
);
CREATE TABLE IF NOT EXISTS scheduler_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    trigger TEXT,
    pid INTEGER,
    detail_json TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS track_a_eval (
    prediction_id TEXT PRIMARY KEY,
    signal_date TEXT NOT NULL,
    target_execution_date TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS protocol_links (
    observation_id TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    classification TEXT NOT NULL,
    continuous_eligible INTEGER NOT NULL DEFAULT 0,
    reason TEXT,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cash_settlements (
    settlement_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    source_date TEXT NOT NULL,
    settle_date TEXT NOT NULL,
    amount TEXT NOT NULL,
    released INTEGER NOT NULL DEFAULT 0,
    trade_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS state_archive (
    archive_id TEXT PRIMARY KEY,
    trading_date TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def read_only_uri(path: Path | str) -> str:
    """SQLite read-only URI; adds immutable=1 when WAL is absent/empty to avoid sidecar writes."""
    p = Path(path)
    wal = Path(str(p) + "-wal")
    wal_empty = (not wal.exists()) or wal.stat().st_size == 0
    return f"file:{p}?mode=ro" + ("&immutable=1" if wal_empty else "")


class PaperStore:
    """Thin SQLite wrapper. Connections are short-lived and use WAL + busy timeout."""

    def __init__(self, path: Path | str, *, read_only: bool = False):
        self.path = Path(path)
        self.read_only = read_only
        if not read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(self.path), timeout=30.0)
            try:
                con.execute("PRAGMA journal_mode=WAL")
                con.execute("PRAGMA synchronous=NORMAL")
                con.executescript(SCHEMA)
                con.commit()
            finally:
                con.close()

    def connect(self) -> sqlite3.Connection:
        if self.read_only:
            con = sqlite3.connect(read_only_uri(self.path), uri=True, timeout=30.0)
        else:
            con = sqlite3.connect(str(self.path), timeout=30.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=30000")
        if not self.read_only:
            con.execute("PRAGMA foreign_keys=ON")
        return con

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Serialised write transaction (BEGIN IMMEDIATE) with commit/rollback."""
        con = self.connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        con = self.connect()
        try:
            return [dict(r) for r in con.execute(sql, params).fetchall()]
        finally:
            con.close()

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self.fetchall(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        con = self.connect()
        try:
            row = con.execute(sql, params).fetchone()
            return row[0] if row else None
        finally:
            con.close()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self.transaction() as con:
            con.execute(sql, params)

    def set_meta(self, key: str, value: Any) -> None:
        val = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        with self.transaction() as con:
            con.execute("INSERT INTO meta(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, val))

    def get_meta(self, key: str, default: Any = None) -> Any:
        v = self.scalar("SELECT value FROM meta WHERE key=?", (key,))
        return default if v is None else v

    def now(self) -> str:
        return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
