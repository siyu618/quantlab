"""Experiment summary, listing, detail and comparison helpers."""

from __future__ import annotations

import json
from typing import Any

from quantlab.errors import QuantlabError
from quantlab.storage.store import DataStore


def _load_metrics_row(row: dict[str, Any], kind: str) -> dict[str, Any]:
    try:
        metrics_json = json.loads(row.get("metrics_json") or "{}")
    except Exception:  # noqa: BLE001
        metrics_json = {}
    try:
        config = json.loads(row.get("config_json") or "{}")
    except Exception:  # noqa: BLE001
        config = {}
    return {
        "run_id": row["run_id"],
        "kind": kind,
        "created_at": row.get("created_at"),
        "config_hash": row.get("config_hash"),
        "input_hash": row.get("input_hash"),
        "data_version": row.get("data_version"),
        "strategy": config.get("strategy") or config.get("symbol"),
        "factor": config.get("factor"),
        "config": config,
        "metrics": metrics_json.get("metrics") or {},
        "benchmark_metrics": metrics_json.get("benchmark_metrics") or {},
        "comparison": metrics_json.get("comparison") or {},
        "yearly_returns": metrics_json.get("yearly_returns") or {},
        "artifacts_dir": row.get("artifacts_dir"),
        "report_path": row.get("report_path"),
    }


def list_experiments(store: DataStore, limit: int = 50) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in store.db.list_portfolio_runs(limit=limit):
        out.append(_load_metrics_row(r, "portfolio"))
    for r in store.db.list_backtest_runs(limit=limit):
        out.append(_load_metrics_row(r, "single_asset"))
    out.sort(key=lambda x: (str(x.get("created_at") or ""), str(x["run_id"])), reverse=True)
    return out[:limit]


def show_experiment(store: DataStore, run_id: str) -> dict[str, Any]:
    row = store.db.get_portfolio_run(run_id)
    if row is not None:
        out = _load_metrics_row(row, "portfolio")
    else:
        row = store.db.get_backtest_run(run_id)
        if row is None:
            raise QuantlabError(f"experiment run {run_id!r} not found in metadata database")
        out = _load_metrics_row(row, "single_asset")
    return out


def compare_experiments(store: DataStore, run_id_a: str, run_id_b: str) -> dict[str, Any]:
    a = show_experiment(store, run_id_a)
    b = show_experiment(store, run_id_b)
    keys = [
        "final_nav",
        "cumulative_return",
        "annualized_return",
        "annualized_volatility",
        "sharpe",
        "sortino",
        "calmar",
        "max_drawdown",
        "turnover",
        "trade_count",
        "total_fees",
        "total_costs",
        "dividends_received",
    ]
    rows = []
    for key in keys:
        va = a["metrics"].get(key)
        vb = b["metrics"].get(key)
        delta = None
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            delta = round(float(vb) - float(va), 10)
        rows.append({"metric": key, "a": va, "b": vb, "delta_b_minus_a": delta})
    return {
        "a": {
            "run_id": a["run_id"],
            "kind": a["kind"],
            "strategy": a["strategy"],
            "created_at": a["created_at"],
            "config_hash": a["config_hash"],
            "data_version": a["data_version"],
        },
        "b": {
            "run_id": b["run_id"],
            "kind": b["kind"],
            "strategy": b["strategy"],
            "created_at": b["created_at"],
            "config_hash": b["config_hash"],
            "data_version": b["data_version"],
        },
        "same_data_version": a["data_version"] == b["data_version"],
        "same_config": a["config_hash"] == b["config_hash"],
        "rows": rows,
    }
