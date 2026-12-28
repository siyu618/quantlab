"""Load versioned inputs, run portfolio backtests / factor jobs, persist experiments.

Artifacts follow the Phase 2 experiment layout under
``artifacts/backtests/<run_id>/``: ``config.yaml``, ``config.json``,
``metadata.json``, ``metrics.json``, ``nav.parquet`` (and ``daily.parquet``
alias), ``positions.parquet``, ``orders.parquet``, ``trades.parquet``,
``signals.parquet``, ``rejected_orders.parquet``, ``corporate_actions.parquet``,
``data_quality.json``, ``report.html`` and ``summary.md`` (plus CSV mirrors).
"""

from __future__ import annotations

import datetime as dt
import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.data.portal import DataPortal
from quantlab.errors import BacktestError, ReproducibilityError
from quantlab.experiments.configs import dump_config_yaml
from quantlab.experiments.runtime import collect_runtime_metadata
from quantlab.factors.compute import (
    compute_factor_diagnostics,
    compute_factor_panel,
    factor_cache_path,
    factor_summary,
    factor_version_id,
    save_factor_panel,
)
from quantlab.factors.registry import factor_spec
from quantlab.portfolio.config import (
    FactorAnalysisConfig,
    FactorComputeConfig,
    PortfolioConfig,
)
from quantlab.portfolio.data import prepare_bars
from quantlab.portfolio.engine import PortfolioBacktestResult, run_portfolio_backtest
from quantlab.storage.parquet import write_parquet_atomic
from quantlab.storage.store import DataStore, hash_frames
from quantlab.strategies.registry import strategy_spec
from quantlab.timeutil import now_iso, utc_now


@dataclass
class PortfolioRunResult:
    run_id: str
    artifacts_dir: Path
    config: PortfolioConfig
    config_hash: str
    input_hash: str
    data_version: str
    factor_version: str | None
    metrics: dict[str, Any]
    benchmark_metrics: dict[str, Any]
    comparison: dict[str, Any]
    yearly_returns: dict[str, Any]
    monthly_returns: dict[str, Any]
    sample_metrics: dict[str, Any]
    info: dict[str, Any]
    notes: list[str]
    metrics_path: Path
    daily_path: Path
    trades_path: Path
    orders_path: Path
    rejected_orders_path: Path
    signals_path: Path
    positions_path: Path
    corporate_actions_path: Path
    metadata_path: Path
    data_quality_path: Path
    summary_path: Path
    report_path: Path | None = None


@dataclass
class FactorAnalysisRunResult:
    run_id: str
    artifacts_dir: Path
    config: FactorAnalysisConfig
    config_hash: str
    input_hash: str
    data_version: str
    factor_version: str
    stats: dict[str, Any]
    info: dict[str, Any]
    notes: list[str]
    metrics_path: Path
    ic_series_path: Path
    quantile_returns_path: Path


@dataclass
class FactorComputeRunResult:
    run_id: str
    artifacts_dir: Path
    config: FactorComputeConfig
    config_hash: str
    input_hash: str
    data_version: str
    factor_version: str
    summary: dict[str, Any]
    info: dict[str, Any]
    notes: list[str]
    factor_path: Path
    cache_path: Path
    cache_hit: bool
    metrics_path: Path


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )


def _portfolio_data_sources(store: DataStore, datasets: list[str]) -> list[dict[str, Any]]:
    prov = store.db.provenance_summary().get("by_function", [])
    out: list[dict[str, Any]] = []
    for ds in datasets:
        files = store.db.list_dataset_files(ds)
        if not files:
            continue
        rows = sum(int(f.get("rows") or 0) for f in files)
        mins = [str(f["min_date"]) for f in files if f.get("min_date")]
        maxs = [str(f["max_date"]) for f in files if f.get("max_date")]
        providers = sorted({str(f.get("provider")) for f in files if f.get("provider")})
        funcs = sorted(
            {fn for f in files for fn in str(f.get("source_function") or "").split(",") if fn}
        )
        calls = [
            {
                "function": p["source_function"],
                "status": p["status"],
                "calls": int(p["calls"]),
                "rows": int(p["rows"]),
            }
            for p in prov
            if p["dataset"] == ds
        ]
        out.append(
            {
                "dataset": ds,
                "partitions": len(files),
                "rows": rows,
                "min_date": min(mins) if mins else None,
                "max_date": max(maxs) if maxs else None,
                "providers": providers,
                "source_functions": funcs,
                "calls": calls,
            }
        )
    return out


def _input_hash_portfolio(
    inputs: Any,
    *,
    factor_reference: dict[str, Any] | None = None,
    trading_status: pl.DataFrame | None = None,
) -> str:
    frames: dict[str, pl.DataFrame] = {
        "bars": inputs.bars,
        "trade_calendar": inputs.calendar,
        "stock_list": inputs.stock_list,
        "delistings": inputs.delistings,
        "adj_factors": inputs.adj_factors,
        "stock_dividends": inputs.stock_dividends,
        "st_status": inputs.st_status,
        "limit_status": inputs.limit_status,
        "index_bars": inputs.index_bars,
    }
    # Phase 3.2 PIT reference inputs only enter the hash when the run actually
    # uses them, so legacy configs keep their Phase 3.1 input_hash unchanged.
    if factor_reference:
        for key in sorted(factor_reference):
            frame = factor_reference[key]
            if isinstance(frame, pl.DataFrame) and frame.height:
                frames[f"ref:{key}"] = frame
    if trading_status is not None and getattr(trading_status, "height", 0):
        frames["trading_status_history"] = trading_status
    return hash_frames(frames)


def _input_hash_factor(inputs: dict[str, Any]) -> str:
    return hash_frames(
        {
            "bars": inputs["bars"],
            "trade_calendar": inputs["calendar"],
            "stock_list": inputs["stock_list"],
            "delistings": inputs["delistings"],
            "adj_factors": inputs["adj_factors"],
            "stock_dividends": inputs["stock_dividends"],
        }
    )


def _summary_markdown(payload: dict[str, Any]) -> str:
    cfg = payload["config"]
    m = payload["metrics"]
    ew = (payload.get("benchmark_metrics") or {}).get("equal_weight") or {}
    idx = (payload.get("benchmark_metrics") or {}).get("index")
    comp = payload.get("comparison") or {}

    def pct(x: Any) -> str:
        return "-" if x is None else f"{float(x) * 100:.2f}%"

    def num(x: Any) -> str:
        return "-" if x is None else f"{float(x):,.2f}"

    def ratio(x: Any) -> str:
        return "-" if x is None else f"{float(x):.3f}"

    lines = [
        f"# quantlab experiment summary — {payload['run_id']}",
        "",
        f"- Strategy: `{cfg['strategy']}` (factor `{cfg.get('factor') or 'none'}`, lookback {cfg.get('lookback_days')}, top_n {cfg.get('top_n')})",
        f"- Window: `{cfg['start_date']}..{cfg['end_date']}`, rebalance `{cfg['rebalance']}`",
        f"- Data version: `{payload['data_version']}`",
        f"- config_hash: `{payload['config_hash']}` · input_hash: `{payload['input_hash']}`",
        f"- factor_version: `{payload['info'].get('factor_version')}` · strategy_version: `{payload['info'].get('strategy_version')}`",
        f"- Created: `{payload['created_at']}`",
        "",
        "## Core metrics",
        "",
        "| Metric | Strategy | Equal-weight universe (gross) | Index benchmark (gross) |",
        "|---|---:|---:|---:|",
        f"| Final NAV (CNY) | {num(m.get('final_nav'))} | {num(ew.get('final_nav'))} | {num(idx.get('final_nav')) if idx else '-'} |",
        f"| Cumulative return | {pct(m.get('cumulative_return'))} | {pct(ew.get('cumulative_return'))} | {pct(idx.get('cumulative_return')) if idx else '-'} |",
        f"| Annualized return | {pct(m.get('annualized_return'))} | {pct(ew.get('annualized_return'))} | {pct(idx.get('annualized_return')) if idx else '-'} |",
        f"| Annualized volatility | {pct(m.get('annualized_volatility'))} | {pct(ew.get('annualized_volatility'))} | {pct(idx.get('annualized_volatility')) if idx else '-'} |",
        f"| Sharpe | {ratio(m.get('sharpe'))} | {ratio(ew.get('sharpe'))} | {ratio(idx.get('sharpe')) if idx else '-'} |",
        f"| Sortino | {ratio(m.get('sortino'))} | {ratio(ew.get('sortino'))} | {ratio(idx.get('sortino')) if idx else '-'} |",
        f"| Calmar | {ratio(m.get('calmar'))} | {ratio(ew.get('calmar'))} | {ratio(idx.get('calmar')) if idx else '-'} |",
        f"| Max drawdown | {pct(m.get('max_drawdown'))} | {pct(ew.get('max_drawdown'))} | {pct(idx.get('max_drawdown')) if idx else '-'} |",
        f"| Turnover (annualized) | {ratio(m.get('turnover_annualized'))} | - | - |",
        f"| Trades / orders / rejected | {m.get('trade_count')} / {m.get('order_count')} / {m.get('rejected_order_count')} | - | - |",
        f"| Total costs (CNY) | {num(m.get('total_costs'))} | - | - |",
        f"| Dividends received (CNY) | {num(m.get('dividends_received'))} | {num(ew.get('dividends_received'))} | - |",
        "",
        "## Comparison",
        "",
    ]
    if comp.get("equal_weight"):
        lines.append(
            f"- vs equal-weight: cumulative excess {pct(comp['equal_weight'].get('cumulative_return_excess'))}, "
            f"tracking error {pct((comp['equal_weight'].get('relative') or {}).get('tracking_error'))}, "
            f"information ratio {ratio((comp['equal_weight'].get('relative') or {}).get('information_ratio'))}"
        )
    if comp.get("index"):
        lines.append(
            f"- vs index: cumulative excess {pct(comp['index'].get('cumulative_return_excess'))}, "
            f"tracking error {pct((comp['index'].get('relative') or {}).get('tracking_error'))}, "
            f"information ratio {ratio((comp['index'].get('relative') or {}).get('information_ratio'))}, "
            f"beta {ratio((comp['index'].get('relative') or {}).get('beta'))}, "
            f"alpha {pct((comp['index'].get('relative') or {}).get('alpha'))}"
        )
    lines += ["", "## Notes and caveats", ""]
    for n in payload.get("notes", []):
        lines.append(f"- {n}")
    lines += ["", "## Artifacts", ""]
    for name in (
        "config.yaml",
        "config.json",
        "metadata.json",
        "metrics.json",
        "nav.parquet",
        "positions.parquet",
        "orders.parquet",
        "trades.parquet",
        "signals.parquet",
        "rejected_orders.parquet",
        "corporate_actions.parquet",
        "data_quality.json",
        "report.html",
    ):
        lines.append(f"- `{name}`")
    lines.append("")
    lines.append(payload.get("disclaimer", ""))
    return "\n".join(lines)


def _config_factor_names(config: PortfolioConfig) -> list[str]:
    from quantlab.strategies.registry import strategy_spec as _strategy_spec

    spec = _strategy_spec(config.strategy)
    names = [config.factor] if config.factor else []
    if spec.selection_mode == "matched_random":
        names += [v for v in config.match_variables if v != "industry"]
        names.append("amount_mean_20")
        names.append(config.match_target_factor or "amount_mean_20")
    elif spec.selection_mode == "double_sort":
        names += [config.double_sort_primary_factor, config.double_sort_secondary_factor]
    return names


def _portal_factor_reference(
    portal: DataPortal,
    inputs: Any,
    config: PortfolioConfig,
    *,
    float_shares_overlay: pl.DataFrame | None = None,
) -> dict[str, Any] | None:
    ref_kinds = {
        "market_cap", "log_market_cap", "float_market_cap", "log_float_market_cap",
        "float_ratio", "restricted_ratio", "share_change_60d", "listing_age",
    }
    float_kinds = {"float_market_cap", "log_float_market_cap", "float_ratio", "restricted_ratio", "share_change_60d"}
    from quantlab.strategies.registry import strategy_spec as _strategy_spec

    spec = _strategy_spec(config.strategy)
    names = _config_factor_names(config)
    need_ref = any(n in ref_kinds for n in names)
    need_float = any(n in float_kinds for n in names)
    need_industry = spec.selection_mode == "matched_random" and "industry" in config.match_variables
    if not (need_ref or need_industry):
        return None
    symbols = inputs.universe["symbol"].to_list()
    float_daily = (
        portal.float_shares_daily(symbols, inputs.warmup_start, config.end_date)
        if need_float
        else pl.DataFrame()
    )
    if need_float and float_shares_overlay is not None and getattr(float_shares_overlay, "height", 0):
        from quantlab.data.remediation import merge_float_overlay

        float_daily = merge_float_overlay(float_daily, float_shares_overlay)
    ref = {
        "share_capital": portal.share_capital(symbols),
        "float_shares_daily": float_daily,
        "list_dates": inputs.universe.select("symbol", "list_date"),
        "calendar": inputs.all_trade_dates,
    }
    if need_industry:
        ref["industry_csrc"] = portal.industry_csrc()
    delay = int(getattr(config, "float_share_delay_days", 0) or 0)
    if delay > 0:
        from quantlab.factors.share_pit import delay_share_reference

        ref = delay_share_reference(ref, delay, inputs.all_trade_dates) or ref
    return ref


def run_portfolio_from_store(
    store: DataStore,
    config: PortfolioConfig,
    *,
    run_id: str | None = None,
    expected_data_version: str | None = None,
    expected_input_hash: str | None = None,
    generate_report: bool = True,
    factor_window_mode: str = "valid_observations",
    factor_max_calendar_span: int | None = None,
    factor_override_panel: pl.DataFrame | None = None,
    float_shares_overlay: pl.DataFrame | None = None,
    target_weight_panel: pl.DataFrame | None = None,
) -> PortfolioRunResult:
    started_at = now_iso()
    wall_t0 = time.perf_counter()
    portal = DataPortal(store)
    inputs = portal.load_portfolio_inputs(
        start_date=config.start_date,
        end_date=config.end_date,
        warmup_calendar_days=config.effective_warmup_calendar_days,
        benchmark_index=config.benchmark_index,
        universe_symbols=config.universe_symbols,
    )
    # Phase 3.2: PIT reference joins (market cap / float cap / industry) and
    # historical ST intervals must reach the engine for standalone runs too —
    # BatchContext already wires these, but the single-run path previously
    # passed neither, leaving market-cap factor strategies with an empty panel.
    factor_reference = _portal_factor_reference(
        portal, inputs, config, float_shares_overlay=float_shares_overlay
    )
    trading_status = (
        portal.trading_status_history(inputs.universe["symbol"].to_list())
        if str(getattr(config, "st_data_source", "legacy")) != "legacy"
        else None
    )
    h_t0 = time.perf_counter()
    input_hash = _input_hash_portfolio(
        inputs, factor_reference=factor_reference, trading_status=trading_status
    )
    hash_seconds = round(time.perf_counter() - h_t0, 4)
    data_version = store.compute_data_version(record=False)
    if expected_data_version and expected_data_version != data_version:
        raise ReproducibilityError(
            f"expected data version {expected_data_version} but current warehouse is {data_version}"
        )
    if expected_input_hash and expected_input_hash != input_hash:
        raise ReproducibilityError(
            f"expected input hash {expected_input_hash} but computed {input_hash}"
        )
    result: PortfolioBacktestResult = run_portfolio_backtest(
        inputs.bars,
        inputs.trade_dates,
        config,
        stock_list=inputs.stock_list,
        delistings=inputs.delistings,
        universe=inputs.universe,
        adj_factors=inputs.adj_factors,
        stock_dividends=inputs.stock_dividends,
        st_status=inputs.st_status,
        limit_status=inputs.limit_status,
        limit_covered_dates=inputs.limit_covered_dates,
        index_bars=inputs.index_bars,
        all_trade_dates=inputs.all_trade_dates,
        factor_window_mode=factor_window_mode,
        factor_max_calendar_span=factor_max_calendar_span,
        factor_reference=factor_reference,
        trading_status_history=trading_status,
        factor_panel_override=factor_override_panel,
        target_weight_panel=target_weight_panel,
    )
    created_at = now_iso()
    if run_id is None:
        stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        short = config.strategy.replace("cross_sectional_", "xs_")[:16]
        run_id = f"pf_{short}_{stamp}_{uuid.uuid4().hex[:6]}"
    artifacts_dir = store.settings.artifacts_dir / "backtests" / run_id
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    config_hash = config.config_hash()
    spec = strategy_spec(config.strategy)
    factor_version = None
    if spec.requires_factor:
        factor_version = factor_version_id(
            config.factor, config.lookback_days, data_version, input_hash
        )
    strategy_version = f"{config.strategy}:v{spec.version}"
    config_payload = {
        "run_id": run_id,
        "created_at": created_at,
        "run_kind": "portfolio",
        "config": config.to_dict(),
        "config_hash": config_hash,
        "input_hash": input_hash,
        "data_version": data_version,
        "strategy_version": strategy_version,
        "factor_version": factor_version,
    }
    _write_json(artifacts_dir / "config.json", config_payload)
    (artifacts_dir / "config.yaml").write_text(
        dump_config_yaml({"run_id": run_id, "created_at": created_at, **config_payload}),
        encoding="utf-8",
    )

    datasets = [
        "stock_bars",
        "trade_calendar",
        "stock_list",
        "delistings",
        "adj_factors",
        "stock_dividends",
        "st_status",
        "limit_status",
    ]
    if config.benchmark_index:
        datasets.append("index_bars")
    coverage_caveats = {
        "st_status": (
            "Shenzhen name-change proxy only; SH/BJ historical ST unavailable (UNKNOWN, not clean). "
            f"Universe mode: {config.universe_mode}."
        ),
        "limit_status": (
            f"Limit-price model: {config.limit_price_model}; recorded Eastmoney pools cover only "
            "recent trading days; other dates UNKNOWN (not verified clean)."
        ),
        "suspensions": "Suspension history unavailable; missing/zero-volume bars block trading that day.",
        "delistings": "SSE+SZSE only (no BSE); delisted symbols without bars in window excluded from universe.",
        "universe": "stock_list is an as-of snapshot; point-in-time eligibility uses list_date/delist_date.",
        "status_tri_state": "TRUE | FALSE | UNKNOWN; missing status rows are UNKNOWN, never clean.",
    }
    info = dict(result.info)
    info["strategy_version"] = strategy_version
    info["factor_version"] = factor_version or info.get("factor_version")
    timings = dict(info.get("timings") or {})
    timings.update({f"portal_{k}": v for k, v in portal.timings.items()})
    timings["input_hash"] = hash_seconds
    info["timings"] = timings
    metrics_payload = {
        "run_id": run_id,
        "created_at": created_at,
        "run_kind": "portfolio",
        "strategy": config.strategy,
        "factor": config.factor or None,
        "window": {
            "start_date": str(config.start_date),
            "end_date": str(config.end_date),
        },
        "config": config.to_dict(),
        "config_hash": config_hash,
        "input_hash": input_hash,
        "data_version": data_version,
        "strategy_version": strategy_version,
        "factor_version": factor_version,
        "metrics": result.metrics,
        "benchmark_metrics": result.benchmark_metrics,
        "comparison": result.comparison,
        "yearly_returns": result.yearly_returns,
        "monthly_returns": result.monthly_returns,
        "sample_metrics": result.sample_metrics,
        "info": info,
        "notes": result.notes,
        "data_sources": _portfolio_data_sources(store, datasets),
        "gaps": store.db.list_gaps(),
        "coverage_caveats": coverage_caveats,
        "cost_model": result.info.get("cost_model"),
        "universe_mode": config.universe_mode,
        "research_label": (
            "strict_point_in_time"
            if config.universe_mode == "strict"
            else "research_approximate_status_coverage"
        ),
        "disclaimer": (
            "Phase 2 multi-stock portfolio backtest on historical warehouse data with modeled "
            "costs and documented data gaps. Research validation only; not investment advice. "
            "Synthetic fixtures are TEST DATA labelled synthetic_test:* and are not research results."
        ),
    }
    metrics_path = artifacts_dir / "metrics.json"
    _write_json(metrics_path, metrics_payload)

    nav_path = artifacts_dir / "nav.parquet"
    daily_path = artifacts_dir / "daily.parquet"
    trades_path = artifacts_dir / "trades.parquet"
    orders_path = artifacts_dir / "orders.parquet"
    rejected_path = artifacts_dir / "rejected_orders.parquet"
    signals_path = artifacts_dir / "signals.parquet"
    positions_path = artifacts_dir / "positions.parquet"
    ca_path = artifacts_dir / "corporate_actions.parquet"
    t_write = time.perf_counter()
    write_parquet_atomic(result.daily, nav_path)
    write_parquet_atomic(result.daily, daily_path)
    write_parquet_atomic(result.trades, trades_path)
    write_parquet_atomic(result.orders, orders_path)
    write_parquet_atomic(result.rejected_orders, rejected_path)
    write_parquet_atomic(result.signals, signals_path)
    write_parquet_atomic(result.positions, positions_path)
    write_parquet_atomic(result.corporate_actions, ca_path)
    result.daily.write_csv(artifacts_dir / "daily.csv")
    result.trades.write_csv(artifacts_dir / "trades.csv")
    result.orders.write_csv(artifacts_dir / "orders.csv")
    result.rejected_orders.write_csv(artifacts_dir / "rejected_orders.csv")
    result.signals.write_csv(artifacts_dir / "signals.csv")
    result.positions.write_csv(artifacts_dir / "positions.csv")
    result.corporate_actions.write_csv(artifacts_dir / "corporate_actions.csv")
    info["timings"]["write_artifacts"] = round(time.perf_counter() - t_write, 4)
    data_quality = {
        "data_version": data_version,
        "input_hash": input_hash,
        "universe_mode": config.universe_mode,
        "research_label": metrics_payload["research_label"],
        "bar_hygiene": result.info.get("bar_hygiene"),
        "universe": result.info.get("universe"),
        "universe_filters": result.info.get("universe_filters"),
        "selection": result.info.get("selection"),
        "st_status": result.info.get("st_status"),
        "limit_status": result.info.get("limit_status"),
        "corporate_actions": result.info.get("corporate_actions"),
        "cost_model": result.info.get("cost_model"),
        "coverage_caveats": coverage_caveats,
        "gaps": store.db.list_gaps(),
        "notes": result.notes,
    }
    data_quality_path = artifacts_dir / "data_quality.json"
    _write_json(data_quality_path, data_quality)
    summary_path = artifacts_dir / "summary.md"
    summary_path.write_text(_summary_markdown(metrics_payload), encoding="utf-8")
    # rewrite metrics.json with updated timings (write_artifacts)
    _write_json(metrics_path, metrics_payload)

    store.db.record_portfolio_run(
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
                "yearly_returns": result.yearly_returns,
                "monthly_returns": result.monthly_returns,
                "sample_metrics": result.sample_metrics,
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        artifacts_dir=str(artifacts_dir),
        report_path=None,
    )
    report_path: Path | None = None
    report_seconds = 0.0
    metadata_path = artifacts_dir / "metadata.json"
    artifacts_map = {
        "config.yaml": str(artifacts_dir / "config.yaml"),
        "metrics.json": str(metrics_path),
        "nav.parquet": str(nav_path),
        "positions.parquet": str(positions_path),
        "orders.parquet": str(orders_path),
        "trades.parquet": str(trades_path),
        "signals.parquet": str(signals_path),
        "rejected_orders.parquet": str(rejected_path),
        "corporate_actions.parquet": str(ca_path),
        "data_quality.json": str(data_quality_path),
        "report.html": str(artifacts_dir / "report.html") if generate_report else None,
        "summary.md": str(summary_path),
    }
    # Write frozen metrics + metadata BEFORE the saved report is generated, then
    # regenerate the report once more after finalising timings: the report file
    # then equals a byte-identical regeneration from the saved artifacts.
    info["timings"]["report_generation"] = 0.0
    info["timings"]["total"] = round(time.perf_counter() - wall_t0, 4)
    metrics_payload["info"] = info
    _write_json(metrics_path, metrics_payload)
    metadata = collect_runtime_metadata(
        run_id=run_id,
        run_kind="portfolio",
        started_at=started_at,
        finished_at=now_iso(),
        elapsed_seconds=info["timings"]["total"],
        config_hash=config_hash,
        input_hash=input_hash,
        data_version=data_version,
        strategy_version=strategy_version,
        factor_version=factor_version,
        factor_name=config.factor or None,
        timings=info["timings"],
    )
    metadata["artifacts"] = artifacts_map
    metadata["report_generation_seconds"] = 0.0
    _write_json(metadata_path, metadata)
    if generate_report:
        from quantlab.report.portfolio_html import generate_portfolio_report

        t_rep = time.perf_counter()
        generate_portfolio_report(store, run_id)  # pass 1: measures generation time
        report_seconds = round(time.perf_counter() - t_rep, 4)
        report_path = artifacts_dir / "report.html"
        elapsed = time.perf_counter() - wall_t0
        info["timings"]["report_generation"] = report_seconds
        info["timings"]["total"] = round(elapsed, 4)
        metrics_payload["info"] = info
        _write_json(metrics_path, metrics_payload)
        metadata = collect_runtime_metadata(
            run_id=run_id,
            run_kind="portfolio",
            started_at=started_at,
            finished_at=now_iso(),
            elapsed_seconds=round(elapsed, 4),
            config_hash=config_hash,
            input_hash=input_hash,
            data_version=data_version,
            strategy_version=strategy_version,
            factor_version=factor_version,
            factor_name=config.factor or None,
            timings=info["timings"],
        )
        metadata["artifacts"] = artifacts_map
        metadata["report_generation_seconds"] = report_seconds
        _write_json(metadata_path, metadata)
        generate_portfolio_report(store, run_id)  # pass 2: reads frozen artifacts
    return PortfolioRunResult(
        run_id=run_id,
        artifacts_dir=artifacts_dir,
        config=config,
        config_hash=config_hash,
        input_hash=input_hash,
        data_version=data_version,
        factor_version=factor_version,
        metrics=result.metrics,
        benchmark_metrics=result.benchmark_metrics,
        comparison=result.comparison,
        yearly_returns=result.yearly_returns,
        monthly_returns=result.monthly_returns,
        sample_metrics=result.sample_metrics,
        info=info,
        notes=result.notes,
        metrics_path=metrics_path,
        daily_path=nav_path,
        trades_path=trades_path,
        orders_path=orders_path,
        rejected_orders_path=rejected_path,
        signals_path=signals_path,
        positions_path=positions_path,
        corporate_actions_path=ca_path,
        metadata_path=metadata_path,
        data_quality_path=data_quality_path,
        summary_path=summary_path,
        report_path=report_path,
    )


def _load_factor_inputs(
    store: DataStore,
    *,
    start_date: dt.date,
    end_date: dt.date,
    warmup_calendar_days: int,
    min_listing_days: int = 0,
) -> tuple[DataPortal, dict[str, Any]]:
    portal = DataPortal(store)
    warmup_start = start_date - dt.timedelta(days=warmup_calendar_days)
    calendar = portal.calendar(warmup_start, end_date)
    if calendar.height == 0:
        raise BacktestError(
            "trading calendar is not available for the requested range; run "
            "`quantlab data sync --datasets reference` first"
        )
    trade_dates = [d for d in calendar["trade_date"].to_list() if d is not None]
    stock_list, delistings, universe = portal.reference()
    if stock_list.height == 0:
        raise BacktestError(
            "stock_list is not available; run `quantlab data sync --datasets reference` first"
        )
    universe = universe.filter(
        pl.col("list_date").is_null()
        | (pl.col("list_date") <= pl.lit(end_date, dtype=pl.Date))
    )
    symbols = universe["symbol"].to_list()
    bars = portal.bars(symbols, warmup_start, end_date)
    if bars.height == 0:
        raise BacktestError(f"no stock_bars rows for the universe in {warmup_start}..{end_date}")
    adj = portal.adj_factors(symbols, end_date)
    divs = portal.stock_dividends(symbols, end_date)
    return portal, {
        "warmup_start": warmup_start,
        "calendar": calendar,
        "trade_dates": trade_dates,
        "stock_list": stock_list,
        "delistings": delistings,
        "universe": universe,
        "bars": bars,
        "adj_factors": adj,
        "stock_dividends": divs,
    }


def run_factor_analysis_from_store(
    store: DataStore,
    config: FactorAnalysisConfig,
    *,
    run_id: str | None = None,
    expected_data_version: str | None = None,
    expected_input_hash: str | None = None,
) -> FactorAnalysisRunResult:
    portal, inputs = _load_factor_inputs(
        store,
        start_date=config.start_date,
        end_date=config.end_date,
        warmup_calendar_days=config.effective_warmup_calendar_days,
    )
    input_hash = _input_hash_factor(inputs)
    data_version = store.compute_data_version(record=False)
    if expected_data_version and expected_data_version != data_version:
        raise ReproducibilityError(
            f"expected data version {expected_data_version} but current warehouse is {data_version}"
        )
    if expected_input_hash and expected_input_hash != input_hash:
        raise ReproducibilityError(
            f"expected input hash {expected_input_hash} but computed {input_hash}"
        )
    notes: list[str] = []
    prepared, prep_stats = prepare_bars(
        inputs["bars"],
        trade_dates=inputs["trade_dates"],
        universe=inputs["universe"],
        adj_factors=inputs["adj_factors"],
        stock_dividends=inputs["stock_dividends"],
        notes=notes,
    )
    if prepared.height == 0:
        raise BacktestError("no usable stock bars in the factor analysis window/warm-up")
    factor_reference = None
    _fa_ref_kinds = {
        "market_cap", "log_market_cap", "float_market_cap", "log_float_market_cap",
        "float_ratio", "restricted_ratio", "share_change_60d", "listing_age",
    }
    _fa_float_kinds = {
        "float_market_cap", "log_float_market_cap", "float_ratio", "restricted_ratio",
        "share_change_60d",
    }
    if config.factor in _fa_ref_kinds:
        ref_symbols = inputs["universe"]["symbol"].to_list()
        factor_reference = {
            "share_capital": portal.share_capital(ref_symbols),
            "float_shares_daily": (
                portal.float_shares_daily(ref_symbols, config.start_date - dt.timedelta(days=config.effective_warmup_calendar_days), config.end_date)
                if config.factor in _fa_float_kinds
                else pl.DataFrame()
            ),
            "list_dates": inputs["universe"].select("symbol", "list_date"),
            "calendar": inputs.get("all_trade_dates") or inputs["trade_dates"],
        }
    factor_panel = compute_factor_panel(
        prepared,
        config.factor,
        config.lookback_days,
        min_observations=config.min_observations,
        reference=factor_reference,
    )
    diag = compute_factor_diagnostics(
        factor_panel,
        prepared.select("symbol", "date", "adj_close"),
        factor=config.factor,
        calendar=inputs["trade_dates"],
        window_start=config.start_date,
        window_end=config.end_date,
        horizon_days=config.horizon_days,
        sample=config.sample,
        quantiles=config.quantiles,
    )
    ic_series = diag.pop("ic_series")
    quantile_means = diag.pop("quantile_means")
    fspec = factor_spec(config.factor)
    fversion = factor_version_id(
        config.factor,
        config.lookback_days,
        data_version,
        input_hash,
        min_observations=config.min_observations,
    )
    notes.append(
        f"Factor '{config.factor}' (window {config.lookback_days} valid-bar observations) is "
        f"computed at close t from data <= t only; higher_is_better={fspec.higher_is_better}; "
        f"factor_version={fversion}."
    )
    notes.append(
        "Forward return used for diagnostics only: total-return-adjusted close at the exact "
        f"calendar date t+{config.horizon_days} trading days / adj_close at t - 1; "
        "observations missing on either date are dropped. IC is Pearson correlation across "
        "the eligible cross-section per sample date; RankIC is Spearman (average ranks); "
        "quantile Q1 = lowest factor value, Q{quantiles} = highest."
    )
    notes.append(
        "Universe is the point-in-time reference universe (stock_list + delistings) with bars; "
        "delisted symbols without warehouse bars are excluded; ST/suspension/limit status do not "
        "filter the diagnostic cross-section and are unknown on most historical dates."
    )
    info = {
        "factor": config.factor,
        "factor_version": fversion,
        "lookback_days": config.lookback_days,
        "window_start": str(config.start_date),
        "window_end": str(config.end_date),
        "horizon_days": config.horizon_days,
        "sample": config.sample,
        "quantiles": config.quantiles,
        "higher_is_better": fspec.higher_is_better,
        "observation_window": "trailing valid-bar observations per symbol",
        "bars_loaded": int(prepared.height),
        "symbols_with_bars": int(prepared["symbol"].n_unique()),
        "universe_symbols": int(inputs["universe"].height),
        "bar_hygiene": prep_stats,
        "timings": {f"portal_{k}": v for k, v in portal.timings.items()},
    }
    created_at = now_iso()
    if run_id is None:
        stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        run_id = f"fa_{config.factor}_{stamp}_{uuid.uuid4().hex[:6]}"
    store.db.create_run(run_id, "factor analyze", created_at, params=config.to_dict())
    try:
        config_hash = config.config_hash()
        artifacts_dir = store.settings.artifacts_dir / "factors" / run_id
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        _write_json(
            artifacts_dir / "config.json",
            {
                "run_id": run_id,
                "created_at": created_at,
                "run_kind": "factor_analysis",
                "config": config.to_dict(),
                "config_hash": config_hash,
                "input_hash": input_hash,
                "data_version": data_version,
                "factor_version": fversion,
            },
        )
        stats_payload = {
            "run_id": run_id,
            "created_at": created_at,
            "run_kind": "factor_analysis",
            "config": config.to_dict(),
            "config_hash": config_hash,
            "input_hash": input_hash,
            "data_version": data_version,
            "factor_version": fversion,
            "metrics": diag,
            "info": info,
            "notes": notes,
            "data_sources": _portfolio_data_sources(
                store,
                [
                    "stock_bars",
                    "trade_calendar",
                    "stock_list",
                    "delistings",
                    "adj_factors",
                    "stock_dividends",
                ],
            ),
            "gaps": store.db.list_gaps(),
            "disclaimer": (
                "Factor diagnostic on historical warehouse data; forward returns are evaluation "
                "outcomes, not tradable results. Research validation only; not investment advice."
            ),
        }
        metrics_path = artifacts_dir / "metrics.json"
        _write_json(metrics_path, stats_payload)
        ic_series_path = artifacts_dir / "ic_series.parquet"
        write_parquet_atomic(ic_series, ic_series_path)
        ic_series.write_csv(artifacts_dir / "ic_series.csv")
        quantile_path = artifacts_dir / "quantile_returns.csv"
        quantile_means.write_csv(quantile_path)
        write_parquet_atomic(quantile_means, artifacts_dir / "quantile_returns.parquet")
        summary = {
            "metrics": diag,
            "info": info,
            "notes": notes,
            "artifacts_dir": str(artifacts_dir),
        }
        store.db.finish_run(
            run_id, "succeeded", now_iso(), data_version=data_version, summary=summary
        )
    except Exception as exc:  # noqa: BLE001
        store.db.finish_run(run_id, "failed", now_iso(), error=f"{type(exc).__name__}: {exc}")
        raise
    return FactorAnalysisRunResult(
        run_id=run_id,
        artifacts_dir=artifacts_dir,
        config=config,
        config_hash=config_hash,
        input_hash=input_hash,
        data_version=data_version,
        factor_version=fversion,
        stats=diag,
        info=info,
        notes=notes,
        metrics_path=metrics_path,
        ic_series_path=ic_series_path,
        quantile_returns_path=quantile_path,
    )


def run_factor_compute_from_store(
    store: DataStore,
    config: FactorComputeConfig,
    *,
    run_id: str | None = None,
    expected_data_version: str | None = None,
    expected_input_hash: str | None = None,
) -> FactorComputeRunResult:
    portal, inputs = _load_factor_inputs(
        store,
        start_date=config.start_date,
        end_date=config.end_date,
        warmup_calendar_days=config.effective_warmup_calendar_days,
    )
    input_hash = _input_hash_factor(inputs)
    data_version = store.compute_data_version(record=False)
    if expected_data_version and expected_data_version != data_version:
        raise ReproducibilityError(
            f"expected data version {expected_data_version} but current warehouse is {data_version}"
        )
    if expected_input_hash and expected_input_hash != input_hash:
        raise ReproducibilityError(
            f"expected input hash {expected_input_hash} but computed {input_hash}"
        )
    fversion = factor_version_id(
        config.factor,
        config.lookback_days,
        data_version,
        input_hash,
        min_observations=config.min_observations,
    )
    cache_path = factor_cache_path(
        store.settings.artifacts_dir, config.factor, config.lookback_days, fversion
    )
    cache_hit = False
    notes: list[str] = []
    prepared, prep_stats = prepare_bars(
        inputs["bars"],
        trade_dates=inputs["trade_dates"],
        universe=inputs["universe"],
        adj_factors=inputs["adj_factors"],
        stock_dividends=inputs["stock_dividends"],
        notes=notes,
    )
    if prepared.height == 0:
        raise BacktestError("no usable stock bars in the factor compute window/warm-up")
    if config.use_cache and cache_path.exists():
        panel = pl.read_parquet(cache_path)
        cache_hit = True
        notes.append(f"Loaded cached factor panel {cache_path} (factor_version={fversion}).")
    else:
        panel = compute_factor_panel(
            prepared,
            config.factor,
            config.lookback_days,
            min_observations=config.min_observations,
        )
        save_factor_panel(panel, cache_path)
    # Export only dates within the requested window (keep warmup out of export).
    calendar = inputs["trade_dates"]
    win_dates = [d for d in calendar if config.start_date <= d <= config.end_date]
    export_panel = panel.filter(pl.col("date").is_in(win_dates))
    summary = factor_summary(export_panel)
    createdAt = now_iso()
    if run_id is None:
        stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        run_id = f"fc_{config.factor}_{stamp}_{uuid.uuid4().hex[:6]}"
    config_hash = config.config_hash()
    artifacts_dir = store.settings.artifacts_dir / "factors" / run_id
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    factor_path = artifacts_dir / "factor.parquet"
    write_parquet_atomic(export_panel, factor_path)
    export_panel.write_csv(artifacts_dir / "factor.csv")
    info = {
        "factor": config.factor,
        "factor_version": fversion,
        "lookback_days": config.lookback_days,
        "min_observations": config.min_observations,
        "window_start": str(config.start_date),
        "window_end": str(config.end_date),
        "observation_window": "trailing valid-bar observations per symbol",
        "bars_loaded": int(prepared.height),
        "symbols_with_bars": int(prepared["symbol"].n_unique()),
        "universe_symbols": int(inputs["universe"].height),
        "bar_hygiene": prep_stats,
        "cache_path": str(cache_path),
        "cache_hit": cache_hit,
        "export_summary": summary,
    }
    notes.append(
        f"Factor '{config.factor}' window={config.lookback_days} computed on trailing valid-bar "
        "observations per symbol; factor_version=" + fversion + "."
    )
    payload = {
        "run_id": run_id,
        "created_at": createdAt,
        "run_kind": "factor_compute",
        "config": config.to_dict(),
        "config_hash": config_hash,
        "input_hash": input_hash,
        "data_version": data_version,
        "factor_version": fversion,
        "summary": summary,
        "info": info,
        "notes": notes,
        "gaps": store.db.list_gaps(),
        "disclaimer": "Factor export on historical warehouse data; not investment advice.",
    }
    metrics_path = artifacts_dir / "metrics.json"
    _write_json(metrics_path, payload)
    _write_json(
        artifacts_dir / "config.json",
        {
            "run_id": run_id,
            "created_at": createdAt,
            "run_kind": "factor_compute",
            "config": config.to_dict(),
            "config_hash": config_hash,
            "input_hash": input_hash,
            "data_version": data_version,
            "factor_version": fversion,
        },
    )
    store.db.create_run(run_id, "factor compute", createdAt, params=config.to_dict())
    store.db.finish_run(
        run_id,
        "succeeded",
        now_iso(),
        data_version=data_version,
        summary={"summary": summary, "info": info, "artifacts_dir": str(artifacts_dir)},
    )
    return FactorComputeRunResult(
        run_id=run_id,
        artifacts_dir=artifacts_dir,
        config=config,
        config_hash=config_hash,
        input_hash=input_hash,
        data_version=data_version,
        factor_version=fversion,
        summary=summary,
        info=info,
        notes=notes,
        factor_path=factor_path,
        cache_path=cache_path,
        cache_hit=cache_hit,
        metrics_path=metrics_path,
    )
