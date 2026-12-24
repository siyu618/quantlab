"""Load inputs from the data store, run a backtest, persist reproducible artifacts."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.backtest.config import BacktestConfig
from quantlab.backtest.engine import BacktestResult, run_backtest
from quantlab.errors import BacktestError, ReproducibilityError
from quantlab.storage.parquet import write_parquet_atomic
from quantlab.storage.store import DataStore, hash_frames
from quantlab.symbols import normalize_symbol
from quantlab.timeutil import now_iso, utc_now

DATASET_FOR_ASSET = {"etf": "etf_bars", "stock": "stock_bars", "index": "index_bars"}


@dataclass
class BacktestRunResult:
    run_id: str
    artifacts_dir: Path
    config: BacktestConfig
    config_hash: str
    input_hash: str
    data_version: str
    metrics: dict[str, Any]
    benchmark_metrics: dict[str, Any]
    comparison: dict[str, Any]
    info: dict[str, Any]
    notes: list[str]
    metrics_path: Path
    daily_path: Path
    trades_path: Path
    benchmark_trades_path: Path
    dividends_path: Path
    report_path: Path | None = None


def _data_sources(
    store: DataStore, bars_dataset: str, symbol: str
) -> list[dict[str, Any]]:
    datasets = [bars_dataset, "trade_calendar"]
    if bars_dataset == "etf_bars":
        datasets.append("etf_dividends")
    elif bars_dataset == "stock_bars":
        datasets.append("adj_factors")
    out: list[dict[str, Any]] = []
    for ds in datasets:
        pkey = "all" if ds == "trade_calendar" else f"symbol={symbol}"
        meta = store.db.get_dataset_file(ds, pkey)
        if not meta:
            continue
        calls = [
            {
                "function": p["source_function"],
                "params": json.loads(p["source_params_json"]) if p.get("source_params_json") else {},
                "status": p["status"],
                "rows": p["rows"],
                "fetched_at": p["fetched_at"],
                "raw_rel_path": p["raw_rel_path"],
            }
            for p in store.db.list_provenance(dataset=ds, partition_key=pkey, limit=10)
        ]
        out.append(
            {
                "dataset": ds,
                "partition_key": pkey,
                "provider": meta.get("provider"),
                "source_functions": (meta.get("source_function") or "").split(","),
                "sha256": meta.get("sha256"),
                "rows": meta.get("rows"),
                "min_date": meta.get("min_date"),
                "max_date": meta.get("max_date"),
                "updated_at": meta.get("updated_at"),
                "calls": calls,
            }
        )
    return out


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def run_backtest_from_store(
    store: DataStore,
    config: BacktestConfig,
    *,
    run_id: str | None = None,
    expected_data_version: str | None = None,
    expected_input_hash: str | None = None,
    generate_report: bool = True,
) -> BacktestRunResult:
    sym = normalize_symbol(config.symbol)
    if sym != config.symbol:
        config = config.with_updates(symbol=sym)
    bars_dataset = DATASET_FOR_ASSET[config.asset_type]

    calendar = store.read_dataset(
        "trade_calendar", start=config.start_date, end=config.end_date
    )
    if calendar.height == 0:
        raise BacktestError(
            "trading calendar is not available for the window; run "
            "`quantlab data sync --datasets reference` first"
        )
    trade_dates: list[dt.date] = [
        d for d in calendar["trade_date"].to_list() if d is not None
    ]

    warmup_start = config.start_date - dt.timedelta(days=config.warmup_calendar_days)
    bars = store.read_dataset(
        bars_dataset, symbols=[sym], start=warmup_start, end=config.end_date
    )
    if bars.height == 0:
        raise BacktestError(
            f"no rows in {bars_dataset} for symbol {sym} in {warmup_start}..{config.end_date}; "
            "run `quantlab data sync` for this symbol and range first"
        )

    notes: list[str] = []
    dividends = pl.DataFrame(schema={"symbol": pl.String, "ex_date": pl.Date, "cumulative_dividend_per_share": pl.Float64, "dividend_per_share": pl.Float64, "source": pl.String})
    adj_factors = pl.DataFrame(schema={"symbol": pl.String, "effective_date": pl.Date, "hfq_factor": pl.Float64, "source": pl.String})
    if config.asset_type == "etf":
        dividends = store.read_dataset(
            "etf_dividends", symbols=[sym], start=warmup_start, end=config.end_date
        )
        if dividends.height == 0:
            notes.append(
                "No dividend events in the loaded window; total-return adjustment is a no-op. "
                "Existing dividends before the warm-up window are constant scaling factors and "
                "do not change MA comparisons."
            )
    elif config.asset_type == "stock":
        adj_factors = store.read_dataset("adj_factors", symbols=[sym])
        if adj_factors.height == 0:
            notes.append(
                "No adj_factors available for this stock; signals are computed on raw close "
                "and stock cash dividends are not modeled. Do not present such results as "
                "dividend-adjusted research."
            )

    window_frame = pl.DataFrame(
        {"trade_date": trade_dates}, schema={"trade_date": pl.Date}
    )
    input_hash = hash_frames(
        {
            "bars": bars,
            "trade_dates": window_frame,
            "dividends": dividends,
            "adj_factors": adj_factors,
        }
    )
    data_version = store.compute_data_version(record=False)
    if expected_data_version and expected_data_version != data_version:
        raise ReproducibilityError(
            f"expected data version {expected_data_version} but current warehouse is {data_version}"
        )
    if expected_input_hash and expected_input_hash != input_hash:
        raise ReproducibilityError(
            f"expected input hash {expected_input_hash} but computed {input_hash}"
        )

    result: BacktestResult = run_backtest(
        bars,
        trade_dates,
        config,
        dividends=dividends if config.asset_type == "etf" else None,
        adj_factors=adj_factors if config.asset_type == "stock" else None,
    )
    notes.extend(result.notes)

    created_at = now_iso()
    if run_id is None:
        stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        run_id = f"bt_{sym}_{stamp}_{uuid.uuid4().hex[:6]}"
    artifacts_dir = store.settings.artifacts_dir / "backtests" / run_id
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    config_hash = config.config_hash()
    config_payload = {
        "run_id": run_id,
        "created_at": created_at,
        "config": config.to_dict(),
        "config_hash": config_hash,
        "input_hash": input_hash,
        "data_version": data_version,
    }
    _write_json(artifacts_dir / "config.json", config_payload)

    metrics_payload = {
        "run_id": run_id,
        "created_at": created_at,
        "symbol": sym,
        "asset_type": config.asset_type,
        "strategy": config.strategy,
        "window": {
            "start_date": str(config.start_date),
            "end_date": str(config.end_date),
        },
        "config": config.to_dict(),
        "config_hash": config_hash,
        "input_hash": input_hash,
        "data_version": data_version,
        "metrics": result.metrics,
        "benchmark_metrics": result.benchmark_metrics,
        "comparison": result.comparison,
        "info": result.info,
        "notes": notes,
        "data_sources": _data_sources(store, bars_dataset, sym),
        "gaps": store.db.list_gaps(),
        "disclaimer": (
            "Backtest output on historical data with modeled costs. Phase 1 research "
            "validation only; not investment advice. See docs/DATA_COVERAGE.md for data gaps."
        ),
    }
    metrics_path = artifacts_dir / "metrics.json"
    _write_json(metrics_path, metrics_payload)

    daily_path = artifacts_dir / "daily.parquet"
    trades_path = artifacts_dir / "trades.parquet"
    bench_path = artifacts_dir / "benchmark_trades.parquet"
    div_path = artifacts_dir / "dividends.parquet"
    write_parquet_atomic(result.daily, daily_path)
    write_parquet_atomic(result.trades, trades_path)
    write_parquet_atomic(result.benchmark_trades, bench_path)
    write_parquet_atomic(result.dividends, div_path)
    result.daily.write_csv(artifacts_dir / "daily.csv")
    result.trades.write_csv(artifacts_dir / "trades.csv")
    result.benchmark_trades.write_csv(artifacts_dir / "benchmark_trades.csv")
    result.dividends.write_csv(artifacts_dir / "dividends.csv")

    store.db.record_backtest_run(
        run_id=run_id,
        created_at=created_at,
        config_json=json.dumps(config.to_dict(), ensure_ascii=False, sort_keys=True),
        config_hash=config_hash,
        input_hash=input_hash,
        data_version=data_version,
        metrics_json=json.dumps(
            {
                "metrics": result.metrics,
                "benchmark_metrics": result.benchmark_metrics,
                "comparison": result.comparison,
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        artifacts_dir=str(artifacts_dir),
        report_path=None,
    )

    report_path: Path | None = None
    if generate_report:
        from quantlab.report.html import generate_report

        report_path = generate_report(store, run_id)

    return BacktestRunResult(
        run_id=run_id,
        artifacts_dir=artifacts_dir,
        config=config,
        config_hash=config_hash,
        input_hash=input_hash,
        data_version=data_version,
        metrics=result.metrics,
        benchmark_metrics=result.benchmark_metrics,
        comparison=result.comparison,
        info=result.info,
        notes=notes,
        metrics_path=metrics_path,
        daily_path=daily_path,
        trades_path=trades_path,
        benchmark_trades_path=bench_path,
        dividends_path=div_path,
        report_path=report_path,
    )
