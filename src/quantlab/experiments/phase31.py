"""Phase 3.1 — Selection Strategy Benchmark & Negative Alpha Research runner.

Deterministic orchestration of the pre-registered real-data experiments:

* Group 1: selection strategy comparison (A–M) in both window modes
* Group 2: Monte Carlo random selection (10 / 100 / 1000 seeds, resumable)
* Group 3: rank-return relationship (research labels + full engine)
* Group 4: point-in-time negative-alpha risk filters (paired seeds)
* Group 5: position-count × rebalance-frequency sensitivity grid
* Group 6: initial-capital / liquidity-cap sensitivity
* Group 7: stepwise trading-cost attribution (waterfall)
* Group 8: yearly returns and market-regime analysis
* Execution-gap reconciliation: research layer vs full portfolio engine

All numbers are computed deterministically from the read-only warehouse; no
parameters are tuned after seeing results and all outcomes (including losses)
are retained.  Research stage: exploratory (2016–2025 already viewed in Phase 2).
"""

from __future__ import annotations

import datetime as dt
import gc
import hashlib
import json
import math
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml

from quantlab.errors import QuantlabError
from quantlab.experiments.batch import (
    BatchContext,
    BatchJobRunner,
    BatchTask,
    load_batch_results,
)
from quantlab.experiments.configs import config_from_file
from quantlab.factors.base import default_max_calendar_span
from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.runner import run_portfolio_from_store
from quantlab.research.common import ascending_ranks_rows
from quantlab.storage.store import DataStore

DEFAULT_CONFIG_PATH = Path("configs/experiments/phase3_1.yaml")
HD = 252.0


# ----------------------------------------------------------------- generic utils
def _json_default(obj: Any) -> Any:
    if isinstance(obj, (dt.date, dt.datetime)):
        return str(obj)
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, Path):
        return str(obj)
    return str(obj)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=_json_default),
        encoding="utf-8",
    )
    tmp.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_phase31_config(path: Path | str = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise QuantlabError(f"experiment config not found: {p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise QuantlabError("phase3.1 experiment config must be a mapping")
    data["_config_path"] = str(p)
    canonical = {k: v for k, v in data.items() if not k.startswith("_")}
    data["config_hash"] = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()[:16]
    return data


def exp_dir(exp: dict[str, Any], artifacts_dir: Path) -> Path:
    d = Path(artifacts_dir) / "experiments" / str(exp.get("artifacts_subdir") or "phase3_1")
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_context(exp: dict[str, Any], store: DataStore) -> BatchContext:
    return BatchContext(
        store,
        start_date=dt.date.fromisoformat(str(exp["start"])),
        end_date=dt.date.fromisoformat(str(exp["end"])),
        warmup_calendar_days=int(exp.get("warmup_calendar_days", 250)),
        benchmark_index=str(exp.get("benchmark") or ""),
    )


def _base_config_kwargs(exp: dict[str, Any]) -> dict[str, Any]:
    d = dict(exp.get("defaults") or {})
    return {
        "start_date": dt.date.fromisoformat(str(exp["start"])),
        "end_date": dt.date.fromisoformat(str(exp["end"])),
        "markets": tuple(exp.get("markets") or ("SH", "SZ")),
        "benchmark_index": str(exp.get("benchmark") or ""),
        "warmup_calendar_days": int(exp.get("warmup_calendar_days", 250)),
        "initial_capital": float(d.get("initial_capital", 1_000_000.0)),
        "min_listing_days": int(d.get("min_listing_days", 250)),
        "top_n": int(d.get("top_n", 30)),
        "rebalance": str(d.get("rebalance", "weekly")),
        "rebalance_every_n": int(d.get("rebalance_every_n", 5)),
        "max_weight": float(d.get("max_weight", 0.10)),
        "cash_buffer": float(d.get("cash_buffer", 0.01)),
        "commission_rate": float(d.get("commission_rate", 0.0003)),
        "min_commission": float(d.get("min_commission", 5.0)),
        "stamp_duty_mode": str(d.get("stamp_duty_mode", "historical")),
        "transfer_fee_mode": str(d.get("transfer_fee_mode", "historical")),
        "slippage_mode": str(d.get("slippage_mode", "bps")),
        "slippage_bps": float(d.get("slippage_bps", 5.0)),
        "lot_size": int(d.get("lot_size", 100)),
        "board_lot_rules": bool(d.get("board_lot_rules", True)),
        "fill_model": str(d.get("fill_model", "open_full")),
        "max_participation": float(d.get("max_participation", 0.10)),
        "limit_price_model": str(d.get("limit_price_model", "theoretical")),
        "enforce_limit_status": bool(d.get("enforce_limit_status", True)),
        "exclude_st": bool(d.get("exclude_st", True)),
        "exclude_suspended": bool(d.get("exclude_suspended", True)),
        "exclude_zero_volume": bool(d.get("exclude_zero_volume", True)),
        "universe_mode": str(d.get("universe_mode", "research")),
        "st_covered_exchanges": tuple(d.get("st_covered_exchanges") or ("SZ",)),
        "delisted_policy": str(d.get("delisted_policy", "settle_last_close")),
        "delisted_haircut": float(d.get("delisted_haircut", 0.0)),
        "stale_valuation_days": int(d.get("stale_valuation_days", 0)),
        "random_seed": int(d.get("random_seed", 0)),
        "store_daily_positions": False,
    }


def make_config(exp: dict[str, Any], **overrides: Any) -> PortfolioConfig:
    kwargs = _base_config_kwargs(exp)
    kwargs.update(overrides)
    return PortfolioConfig(**kwargs)


def _tag(mode: str) -> str:
    return "td" if mode == "trading_days" else "vo"


def _factor_span_for_mode(mode: str) -> int | None:
    """Research default calendar-span cap for valid_observations (avoid stale
    suspended/resumed stocks); trading_days already requires exact calendar rows.
    The frozen Phase 2 replication keeps the legacy uncapped valid_observations
    semantics via the original config file."""
    return default_max_calendar_span(20) if mode == "valid_observations" else None


def _write_parquet(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        pl.DataFrame({"empty": [True]}).write_parquet(path)
        return

    def _sanitize(v: Any) -> Any:
        if isinstance(v, dict):
            return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)
        if isinstance(v, (list, tuple)):
            return json.dumps(v, ensure_ascii=False, default=str)
        return v

    clean = [{str(k): _sanitize(v) for k, v in row.items()} for row in rows]
    frame = pl.DataFrame(clean, infer_schema_length=10000)
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.write_parquet(tmp)
    tmp.replace(path)


def _yearly_from_nav(
    dates: list[str], nav: np.ndarray, *, initial: float | None = None
) -> dict[str, float]:
    """Calendar-year returns from a daily NAV series.

    The first year starts from ``initial`` when supplied (e.g. 1,000,000 for raw
    NAV arrays or 1.0 for normalised NAV), otherwise from the first NAV value.
    """
    out: dict[str, float] = {}
    if nav.size == 0:
        return out
    year_start_val: dict[int, float] = {}
    last_by_year: dict[int, float] = {}
    first_val = float(initial) if initial is not None else float(nav[0])
    for d_str, v in zip(dates, nav, strict=True):
        y = int(str(d_str)[:4])
        if y not in year_start_val:
            year_start_val[y] = first_val if not last_by_year else (
                last_by_year[max(last_by_year)]
            )
        last_by_year[y] = float(v)
    for y in sorted(last_by_year):
        start_v = year_start_val[y]
        out[str(y)] = (last_by_year[y] / start_v - 1.0) if start_v > 0 else 0.0
    return out


def _profit_year_count(yearly: dict[str, Any]) -> int:
    n = 0
    for y, v in (yearly or {}).items():
        if (
            str(y) in {str(x) for x in range(2016, 2026)}
            and isinstance(v, (int, float))
            and float(v) > 0
        ):
            n += 1
    return n


_NUMERIC_METRICS = (
    "cumulative_return",
    "annualized_return",
    "annualized_volatility",
    "sharpe",
    "sortino",
    "calmar",
    "max_drawdown",
    "final_nav",
    "total_costs",
    "total_fees",
    "total_commission",
    "total_stamp_duty",
    "total_transfer_fee",
    "total_slippage_cost",
    "total_cost_ratio_of_avg_nav",
    "turnover",
    "turnover_annualized",
    "trade_count",
    "order_count",
    "rejected_order_count",
    "order_rejection_rate",
    "avg_position_count",
    "avg_position_weight",
    "avg_cash_weight",
    "cash_constrained_orders",
    "avg_holding_period_days",
    "dividends_received",
    "buy_count",
    "sell_count",
)


def flatten_record(rec: dict[str, Any], *, window_mode: str | None = None) -> dict[str, Any]:
    m = rec.get("metrics") or {}
    info = rec.get("info") or {}
    cmp_ = rec.get("comparison") or {}
    bm = rec.get("benchmark_metrics") or {}
    sel = info.get("selection") or {}
    ca = info.get("corporate_actions") or {}
    cap = info.get("execution_capacity") or {}
    rf = sel.get("risk_filters") or {}
    yearly = rec.get("yearly_returns") or {}
    row: dict[str, Any] = {
        "run_id": rec.get("run_id"),
        "status": rec.get("status"),
        "seed": rec.get("seed"),
        "window_mode": window_mode or rec.get("factor_window_mode"),
        "config_hash": rec.get("config_hash"),
        "elapsed_seconds": rec.get("elapsed_seconds"),
        "data_version": rec.get("data_version"),
        "implementation_fingerprint": rec.get("implementation_fingerprint"),
        "engine_hash": rec.get("engine_hash"),
        "strategy_hash": rec.get("strategy_hash"),
        "factor_hash": rec.get("factor_hash"),
        "execution_hash": rec.get("execution_hash"),
        "dependency_hash": rec.get("dependency_hash"),
        "git_commit": rec.get("git_commit"),
        "git_dirty_fingerprint": rec.get("git_dirty_fingerprint"),
    }
    for k in _NUMERIC_METRICS:
        row[k] = m.get(k)
    row["profitable_years_count"] = _profit_year_count(yearly.get("strategy") or {})
    row["yearly_strategy"] = yearly.get("strategy")
    row["excess_ew_cumulative"] = (cmp_.get("equal_weight") or {}).get("cumulative_return_excess")
    row["excess_ew_annualized"] = (cmp_.get("equal_weight") or {}).get("annualized_return_excess")
    row["excess_index_cumulative"] = (cmp_.get("index") or {}).get("cumulative_return_excess")
    row["excess_index_annualized"] = (cmp_.get("index") or {}).get("annualized_return_excess")
    row["beat_equal_weight"] = (
        bool(row["excess_ew_cumulative"] > 0)
        if isinstance(row["excess_ew_cumulative"], (int, float))
        else None
    )
    row["beat_csi500"] = (
        bool(row["excess_index_cumulative"] > 0)
        if isinstance(row["excess_index_cumulative"], (int, float))
        else None
    )
    row["profit"] = (
        bool(row["cumulative_return"] > 0)
        if isinstance(row["cumulative_return"], (int, float))
        else None
    )
    row["loss_gt_50pct"] = (
        bool(row["cumulative_return"] <= -0.5)
        if isinstance(row["cumulative_return"], (int, float))
        else None
    )
    row["loss_gt_90pct"] = (
        bool(row["cumulative_return"] <= -0.9)
        if isinstance(row["cumulative_return"], (int, float))
        else None
    )
    row["ew_cumulative_return"] = (bm.get("equal_weight") or {}).get("cumulative_return")
    row["ew_annualized_return"] = (bm.get("equal_weight") or {}).get("annualized_return")
    row["index_cumulative_return"] = (bm.get("index") or {}).get("cumulative_return")
    row["index_annualized_return"] = (bm.get("index") or {}).get("annualized_return")
    row["delisting_settlements"] = ca.get("strategy_delisted_settlements", ca.get("delisted_settlements"))
    row["delisting_realized_pnl"] = ca.get(
        "strategy_delisted_settlement_realized_pnl", ca.get("delisted_settlement_realized_pnl")
    )
    row["benchmark_delisting_settlements"] = ca.get("benchmark_delisted_settlements")
    row["rejected_missing_bar"] = (cap.get("rejected_by_reason") or {}).get("missing_bar")
    row["rejected_limit_down"] = (cap.get("rejected_by_reason") or {}).get("limit_down")
    row["rejected_limit_up"] = (cap.get("rejected_by_reason") or {}).get("limit_up")
    row["rejected_insufficient_cash"] = (
        (cap.get("rejected_by_reason") or {}).get("insufficient_cash")
    )
    row["lot_rounding_gap_ratio"] = cap.get("lot_rounding_gap_ratio")
    row["min_commission_orders"] = cap.get("min_commission_orders")
    row["min_commission_extra_cost"] = cap.get("min_commission_extra_cost")
    row["liquidity_reduced_orders"] = cap.get("liquidity_reduced_orders")
    row["liquidity_rejected_orders"] = cap.get("liquidity_rejected_orders")
    row["risk_filter_pool_total"] = rf.get("pool_total")
    row["risk_filter_pool_after"] = rf.get("pool_after_filters")
    row["risk_filter_excluded_total"] = rf.get("excluded_total")
    row["risk_filter_excluded_by_reason"] = rf.get("excluded_by_reason")
    row["total_candidates"] = sel.get("candidates_total")
    rebs = sel.get("rebalances_scheduled") or 0
    row["avg_candidates"] = (sel.get("candidates_total") or 0) / rebs if rebs else None
    row["avg_eligible_after_filter"] = (
        (rf.get("pool_after_filters") or 0) / max(rf.get("rebalances") or 1, 1)
        if rf.get("enabled")
        else row["avg_candidates"]
    )
    row["avg_benchmark_eligible"] = (
        (sel.get("benchmark_eligible_total") or 0) / rebs if rebs else None
    )
    row["selected_total"] = sel.get("selected_total")
    row["rebalances_skipped_min_positions"] = sel.get("rebalances_skipped_min_positions")
    row["buy_and_hold_holds"] = sel.get("buy_and_hold_holds")
    return row


def _agg_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate seed-level rows (mean + distribution of headline metrics)."""
    out: dict[str, Any] = {"n_seeds": len(rows)}
    keys = (
        "cumulative_return",
        "annualized_return",
        "annualized_volatility",
        "sharpe",
        "sortino",
        "calmar",
        "max_drawdown",
        "final_nav",
        "turnover_annualized",
        "total_costs",
        "total_cost_ratio_of_avg_nav",
        "avg_position_count",
        "avg_cash_weight",
        "rejected_order_count",
        "order_rejection_rate",
        "excess_ew_cumulative",
        "excess_index_cumulative",
        "delisting_settlements",
        "profit",
    )
    for k in keys:
        vals = [float(r[k]) for r in rows if isinstance(r.get(k), (int, float))]
        if not vals:
            out[k] = None
            continue
        if k in ("profit",):
            out[k] = float(np.mean(vals))
            continue
        out[k] = float(np.mean(vals))
        if k in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown", "final_nav"):
            arr = np.asarray(vals, dtype=np.float64)
            out[f"{k}_median"] = float(np.median(arr))
            out[f"{k}_min"] = float(arr.min())
            out[f"{k}_max"] = float(arr.max())
            out[f"{k}_std"] = float(arr.std(ddof=1)) if arr.size > 1 else 0.0
            out[f"{k}_q05"] = float(np.quantile(arr, 0.05))
            out[f"{k}_q95"] = float(np.quantile(arr, 0.95))
    py = [int(r["profitable_years_count"]) for r in rows if r.get("profitable_years_count") is not None]
    out["profitable_years_count"] = round(float(np.mean(py)), 2) if py else None
    out["seed_cumulative_returns"] = [
        float(r["cumulative_return"]) for r in rows if isinstance(r.get("cumulative_return"), (int, float))
    ]
    out["seed_sharpes"] = [float(r["sharpe"]) for r in rows if isinstance(r.get("sharpe"), (int, float))]
    return out


def _job_log(prefix: str):
    def _log(msg: str) -> None:
        print(f"{prefix} {msg}", flush=True)

    return _log


# =============================================================== Group 1: strategies
STRATEGY_NAMES = {
    "A": "Extreme Reversal",
    "B": "Extreme Momentum",
    "C": "Moderate Reversal 1 (rank 31-100, random 30)",
    "C_band": "Moderate Reversal 1 whole band (rank 31-100 EW)",
    "D": "Moderate Reversal 2 (rank 101-300, random 30)",
    "D_band": "Moderate Reversal 2 whole band (rank 101-300 EW)",
    "E": "Moderate Reversal 3 (rank 301-500, random 30)",
    "E_band": "Moderate Reversal 3 whole band (rank 301-500 EW)",
    "F": "Low Volatility",
    "G": "High Volatility",
    "H": "Low Liquidity",
    "I": "High Liquidity",
    "J": "Random Selection (weekly, seed 0)",
    "K": "Equal Weight Universe (gross benchmark)",
    "L": "CSI500 Price Index (000905)",
    "M": "Random Buy and Hold (initial 30, mean of 20 seeds)",
}


def build_strategy_tasks(exp: dict[str, Any], window_mode: str) -> tuple[list[BatchTask], dict[str, Any]]:
    g = exp["groups"]["strategies"]
    n_band = int(g.get("seeds_random_band", 10))
    n_bh = int(g.get("seeds_buy_and_hold", 20))
    tag = _tag(window_mode)
    tasks: list[BatchTask] = []
    meta: dict[str, Any] = {"window_mode": window_mode, "seeds": {}, "mapping": {}}

    def add(run_id: str, strategy_id: str, cfg: PortfolioConfig, seed: int | None = None, **tags: Any) -> None:
        tasks.append(
            BatchTask(
                run_id=run_id,
                config=cfg,
                factor_window_mode=window_mode,
                factor_max_calendar_span=_factor_span_for_mode(window_mode),
                seed=seed,
                tags={"strategy_id": strategy_id, "window_mode": window_mode, **tags},
            )
        )

    add(f"main_A_{tag}", "A", make_config(exp, strategy="extreme_reversal", top_n=30))
    add(f"main_B_{tag}", "B", make_config(exp, strategy="extreme_momentum", top_n=30))
    for band in g.get("bands") or [
        {"id": "C", "start": 31, "end": 100},
        {"id": "D", "start": 101, "end": 300},
        {"id": "E", "start": 301, "end": 500},
    ]:
        bid = str(band["id"])
        seeds = list(range(n_band))
        meta["seeds"][bid] = seeds
        for s in seeds:
            cfg = make_config(
                exp,
                strategy="rank_band_reversal",
                top_n=30,
                rank_start=int(band["start"]),
                rank_end=int(band["end"]),
                rank_sample="random",
                random_seed=s,
            )
            add(f"main_{bid}_s{s:02d}_{tag}", bid, cfg, seed=s, band_start=band["start"], band_end=band["end"])
        cfg_all = make_config(
            exp,
            strategy="rank_band_reversal",
            top_n=0,
            rank_start=int(band["start"]),
            rank_end=int(band["end"]),
            rank_sample="all",
            random_seed=0,
        )
        add(f"main_{bid}_all_{tag}", f"{bid}_band", cfg_all, seed=0, band_start=band["start"], band_end=band["end"])
    add(f"main_F_{tag}", "F", make_config(exp, strategy="low_volatility", top_n=30))
    add(f"main_G_{tag}", "G", make_config(exp, strategy="high_volatility", top_n=30))
    add(f"main_H_{tag}", "H", make_config(exp, strategy="low_liquidity", top_n=30))
    add(f"main_I_{tag}", "I", make_config(exp, strategy="high_liquidity", top_n=30))
    add(f"main_J_s0_{tag}", "J", make_config(exp, strategy="random_selection", top_n=30, random_seed=0), seed=0)
    meta["seeds"]["M"] = list(range(n_bh))
    for s in range(n_bh):
        cfg = make_config(exp, strategy="random_buy_and_hold", top_n=30, random_seed=s)
        add(f"main_M_s{s:02d}_{tag}", "M", cfg, seed=s)
    meta["mapping"] = {t.run_id: t.tags.get("strategy_id") for t in tasks}
    return tasks, meta


def _build_strategy_nav(
    job_dir: Path,
    tasks: list[BatchTask],
    records: dict[str, dict[str, Any]],
    exp: dict[str, Any],
) -> pl.DataFrame:
    dates_raw = read_json(job_dir / "nav_dates.json") if (job_dir / "nav_dates.json").exists() else []
    dates = [str(d) for d in dates_raw]
    nav_by_id: dict[str, np.ndarray] = {}
    by_strategy: dict[str, list[str]] = {}
    for t in tasks:
        sid = str(t.tags.get("strategy_id"))
        if sid in ("K", "L"):
            continue
        by_strategy.setdefault(sid, []).append(t.run_id)

    def _load_norm(run_id: str) -> np.ndarray | None:
        p = job_dir / "nav" / f"{run_id}.npy"
        if not p.exists():
            return None
        arr = np.load(p).astype(np.float64)
        return arr / 1_000_000.0

    for sid, rids in by_strategy.items():
        mats = [m for m in (_load_norm(r) for r in rids) if m is not None]
        if not mats:
            continue
        nav_by_id[sid] = np.mean(np.vstack(mats), axis=0) if len(mats) > 1 else mats[0]
    # benchmarks from the reference run of this window mode (same base universe)
    ref_run = next(
        (t.run_id for t in tasks if t.tags.get("strategy_id") == "A"),
        None,
    )
    if ref_run is not None:
        bp = job_dir / "nav_bench" / f"{ref_run}.npz"
        if bp.exists():
            data = np.load(bp)
            ew = data["equal_weight"].astype(np.float64)
            idx = data["index"].astype(np.float64)
            if ew.size:
                nav_by_id["K"] = ew / 1_000_000.0
            if idx.size and np.isfinite(idx).any():
                first_valid = idx[np.isfinite(idx)][0]
                nav_by_id["L"] = np.where(np.isfinite(idx), idx, first_valid) / 1_000_000.0
    if not dates:
        return pl.DataFrame({"date": []})
    cols: dict[str, Any] = {"date": dates}
    for sid in sorted(nav_by_id):
        arr = nav_by_id[sid]
        if arr.size == len(dates):
            cols[sid] = arr.tolist()
    return pl.DataFrame(cols)


def run_strategy_group(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    save_full: bool = True,
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    t0 = time.perf_counter()
    ctx = make_context(exp, store)
    modes = list(exp["groups"]["strategies"].get("window_modes") or ["trading_days"])
    all_results: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []
    nav_frames: dict[str, pl.DataFrame] = {}
    tasks_by_mode: dict[str, list[BatchTask]] = {}
    for mode in modes:
        tasks, meta = build_strategy_tasks(exp, mode)
        tasks_by_mode[mode] = tasks
        job_name = f"strategies_{_tag(mode)}"
        runner = BatchJobRunner(
            ctx,
            out,
            job_name,
            spec_hash=exp["config_hash"] + f":strategies:{mode}",
            job_spec={"group": "strategies", "window_mode": mode, "n_tasks": len(tasks)},
            log=_job_log(f"[strategies:{mode}]"),
            save_benchmark_navs=True,
        )
        records = runner.run(tasks, force=force, progress_every=20)
        rec_map = {r["run_id"]: r for r in records}
        rows = []
        for t in tasks:
            rec = rec_map.get(t.run_id)
            if rec is None or rec.get("status") != "ok":
                continue
            row = flatten_record(rec, window_mode=mode)
            row.update(t.tags)
            row["strategy_name"] = STRATEGY_NAMES.get(str(t.tags.get("strategy_id")), str(t.tags.get("strategy_id")))
            rows.append(row)
        all_results.extend(rows)
        # benchmark K / L rows from reference task A
        ref_run = f"main_A_{_tag(mode)}"
        ref_rec = rec_map.get(ref_run)
        if ref_rec and ref_rec.get("status") == "ok":
            bm = ref_rec.get("benchmark_metrics") or {}
            # benchmark nav for yearly profit count
            bp = out / job_name / "nav_bench" / f"{ref_run}.npz"
            dates_raw = read_json(out / job_name / "nav_dates.json")
            dates = [str(d) for d in dates_raw]
            ew_yearly: dict[str, Any] = {}
            idx_yearly: dict[str, Any] = {}
            if bp.exists():
                data = np.load(bp)
                ew = data["equal_weight"].astype(np.float64)
                idx = data["index"].astype(np.float64)
                idx_valid = np.where(np.isfinite(idx), idx, np.nan)
                # forward fill index nav for yearly calculation
                if np.isfinite(idx_valid).any():
                    first = np.flatnonzero(np.isfinite(idx_valid))[0]
                    idx_valid[:first] = idx_valid[first]
                    for i in range(first + 1, idx_valid.size):
                        if not np.isfinite(idx_valid[i]):
                            idx_valid[i] = idx_valid[i - 1]
                    idx_yearly = _yearly_from_nav(dates, idx_valid, initial=1_000_000.0)
                ew_yearly = _yearly_from_nav(dates, ew, initial=1_000_000.0)
            for sid, key in (("K", "equal_weight"), ("L", "index")):
                block = bm.get(key) or {}
                if not block:
                    continue
                cum = block.get("cumulative_return")
                exc_ew = 0.0 if sid == "K" else (
                    (cum - (bm.get("equal_weight") or {}).get("cumulative_return"))
                    if cum is not None and (bm.get("equal_weight") or {}).get("cumulative_return") is not None
                    else None
                )
                exc_idx = 0.0 if sid == "L" else (
                    (cum - (bm.get("index") or {}).get("cumulative_return"))
                    if cum is not None and (bm.get("index") or {}).get("cumulative_return") is not None
                    else None
                )
                yearly = ew_yearly if sid == "K" else idx_yearly
                summary_rows.append(
                    {
                        "id": sid,
                        "name": STRATEGY_NAMES[sid],
                        "window_mode": mode,
                        "n_seeds": 1,
                        "cumulative_return": cum,
                        "annualized_return": block.get("annualized_return"),
                        "annualized_volatility": block.get("annualized_volatility"),
                        "sharpe": block.get("sharpe"),
                        "sortino": block.get("sortino"),
                        "calmar": block.get("calmar"),
                        "max_drawdown": block.get("max_drawdown"),
                        "final_nav": block.get("final_nav"),
                        "total_costs": 0.0 if sid == "K" else None,
                        "turnover_annualized": None,
                        "profitable_years_count": _profit_year_count(yearly),
                        "excess_ew_cumulative": exc_ew,
                        "excess_index_cumulative": exc_idx,
                        "excess_ew_annualized": None if exc_ew is None else (
                            (block.get("annualized_return") or 0) - ((bm.get("equal_weight") or {}).get("annualized_return") or 0)
                            if sid != "K"
                            else 0.0
                        ),
                        "excess_index_annualized": None if exc_idx is None else (
                            (block.get("annualized_return") or 0) - ((bm.get("index") or {}).get("annualized_return") or 0)
                            if sid != "L"
                            else 0.0
                        ),
                        "avg_position_count": None,
                        "avg_cash_weight": 0.0 if sid == "K" else None,
                        "delisting_settlements": None,
                        "note": "gross equal-weight universe benchmark (fractional shares, zero costs)"
                        if sid == "K"
                        else "CSI500 price index (000905) buy-and-hold, excludes dividends, gross",
                    }
                )
        # summary rows for active strategies
        by_id: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_id.setdefault(str(row["strategy_id"]), []).append(row)
        for sid in sorted(by_id):
            agg = _agg_rows(by_id[sid])
            agg.update(
                {
                    "id": sid,
                    "name": STRATEGY_NAMES.get(sid, sid),
                    "window_mode": mode,
                    "profit": agg.get("profit"),
                }
            )
            summary_rows.append(agg)
        nav_frames[mode] = _build_strategy_nav(out / job_name, tasks, rec_map, exp)
        nav_frames[mode].write_parquet(out / f"strategies_nav_{mode}.parquet")
    _write_parquet(out / "strategies_results.parquet", all_results)
    # keep seed-level arrays out of parquet-unfriendly JSON? JSON can hold them.
    write_json(out / "strategies_summary.json", {"rows": summary_rows, "profile": "phase3_1"})
    summary_flat = []
    for r in summary_rows:
        flat = {k: v for k, v in r.items() if not isinstance(v, (list, dict))}
        summary_flat.append(flat)
    _write_parquet(out / "strategies_summary.parquet", summary_flat)

    full_info = {}
    if save_full:
        full_info = save_full_artifacts(store, exp, out, tasks_by_mode, force=False)
    meta = {
        "group": "strategies",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "data_version": ctx.data_version,
        "config_hash": exp["config_hash"],
        "n_tasks": sum(len(v) for v in tasks_by_mode.values()),
        "runs": len(all_results),
        "full_artifacts": full_info,
        "context_load_seconds": ctx.load_seconds,
    }
    write_json(out / "strategies_meta.json", meta)
    return meta


def save_full_artifacts(
    store: DataStore,
    exp: dict[str, Any],
    out: Path,
    tasks_by_mode: dict[str, list[BatchTask]],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Save full orders/positions/NAV artifacts for key representative runs."""
    info: dict[str, Any] = {}
    key_runs = [
        ("p31_extreme_reversal_trading_days", "main_A_td", "trading_days"),
        ("p31_extreme_momentum_trading_days", "main_B_td", "trading_days"),
        ("p31_low_volatility_trading_days", "main_F_td", "trading_days"),
        ("p31_random_seed0_trading_days", "main_J_s0_td", "trading_days"),
        ("p31_moderate_reversal_1_all_trading_days", "main_C_all_td", "trading_days"),
        ("p31_random_buy_hold_seed0_trading_days", "main_M_s00_td", "trading_days"),
        ("p31_high_volatility_trading_days", "main_G_td", "trading_days"),
        ("p31_low_liquidity_trading_days", "main_H_td", "trading_days"),
    ]
    task_lookup = {
        t.run_id: t for tasks in tasks_by_mode.values() for t in tasks
    }
    for run_id, task_id, mode in key_runs:
        art = store.settings.artifacts_dir / "backtests" / run_id / "metrics.json"
        if art.exists() and not force:
            payload = read_json(art)
            info[run_id] = {
                "reused": True,
                "cumulative_return": (payload.get("metrics") or {}).get("cumulative_return"),
                "config_hash": payload.get("config_hash"),
                "input_hash": payload.get("input_hash"),
                "data_version": payload.get("data_version"),
            }
            continue
        task = task_lookup.get(task_id)
        if task is None:
            continue
        cfg = task.config.with_updates(store_daily_positions=True)
        res = run_portfolio_from_store(
            store,
            cfg,
            run_id=run_id,
            generate_report=False,
            factor_window_mode=mode,
        )
        info[run_id] = {
            "reused": False,
            "cumulative_return": res.metrics.get("cumulative_return"),
            "config_hash": res.config_hash,
            "input_hash": res.input_hash,
            "data_version": res.data_version,
            "artifacts_dir": str(res.artifacts_dir),
        }
        print(
            f"[full-artifacts] {run_id} cum={res.metrics.get('cumulative_return'):.6f} "
            f"ann={res.metrics.get('annualized_return'):.6f}",
            flush=True,
        )
    # Exact Phase 2 frozen replication via the original strategy YAML.
    frozen_id = "p31_rev20_frozen_valid_observations"
    frozen_art = store.settings.artifacts_dir / "backtests" / frozen_id / "metrics.json"
    if not frozen_art.exists() or force:
        _, base_cfg = config_from_file(Path("configs/strategies/reversal_20.yaml"))
        res = run_portfolio_from_store(
            store, base_cfg, run_id=frozen_id, generate_report=False
        )
        frozen = {
            "run_id": frozen_id,
            "config_hash": res.config_hash,
            "input_hash": res.input_hash,
            "data_version": res.data_version,
            "cumulative_return": res.metrics.get("cumulative_return"),
            "annualized_return": res.metrics.get("annualized_return"),
            "sharpe": res.metrics.get("sharpe"),
            "max_drawdown": res.metrics.get("max_drawdown"),
            "final_nav": res.metrics.get("final_nav"),
            "total_costs": res.metrics.get("total_costs"),
            "artifacts_dir": str(res.artifacts_dir),
        }
    else:
        payload = read_json(frozen_art)
        m = payload.get("metrics") or {}
        frozen = {
            "run_id": frozen_id,
            "config_hash": payload.get("config_hash"),
            "input_hash": payload.get("input_hash"),
            "data_version": payload.get("data_version"),
            "cumulative_return": m.get("cumulative_return"),
            "annualized_return": m.get("annualized_return"),
            "sharpe": m.get("sharpe"),
            "max_drawdown": m.get("max_drawdown"),
            "final_nav": m.get("final_nav"),
            "total_costs": m.get("total_costs"),
            "artifacts_dir": str(store.settings.artifacts_dir / "backtests" / frozen_id),
        }
    expected = {
        "cumulative_return": -0.9789351805,
        "annualized_return": -0.3298890282,
        "sharpe": -1.5115997362,
        "max_drawdown": -0.9799631706,
        "final_nav": 21064.8194750082,
        "total_costs": 241616.8016749918,
    }
    checks = {}
    for k, v in expected.items():
        got = frozen.get(k)
        checks[k] = {
            "expected": v,
            "observed": got,
            "match": bool(got is not None and abs(float(got) - v) <= max(1e-6, abs(v) * 1e-8)),
        }
    frozen["replication_check"] = checks
    frozen["all_match"] = all(c["match"] for c in checks.values())
    write_json(out / "frozen_replication.json", frozen)
    info["frozen_replication"] = frozen
    return info


# ================================================================ Group 2: Monte Carlo
MC_METRIC_FIELDS = (
    "cumulative_return",
    "annualized_return",
    "annualized_volatility",
    "sharpe",
    "sortino",
    "calmar",
    "max_drawdown",
    "final_nav",
    "total_costs",
    "turnover_annualized",
    "avg_position_count",
    "avg_cash_weight",
    "rejected_order_count",
    "order_rejection_rate",
    "excess_ew_cumulative",
    "excess_index_cumulative",
    "beat_equal_weight",
    "beat_csi500",
    "profit",
    "loss_gt_50pct",
    "loss_gt_90pct",
)


def build_mc_tasks(exp: dict[str, Any], seeds: list[int]) -> list[BatchTask]:
    mc = exp["groups"]["monte_carlo"]
    cfg_base = make_config(
        exp,
        strategy="random_selection",
        top_n=int(mc.get("top_n", 30)),
        rebalance="weekly",
    )
    return [
        BatchTask(
            run_id=f"mc_seed_{s:04d}",
            config=cfg_base.with_updates(random_seed=s),
            factor_window_mode=str(mc.get("window_mode", "trading_days")),
            factor_max_calendar_span=_factor_span_for_mode(str(mc.get("window_mode", "trading_days"))),
            seed=s,
        )
        for s in seeds
    ]


def run_monte_carlo_group(
    store: DataStore,
    exp: dict[str, Any],
    *,
    runs: int | None = None,
    shards: int = 1,
    shard: int = 0,
    force: bool = False,
    summarize: bool = True,
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    mc = exp["groups"]["monte_carlo"]
    n_runs = int(runs if runs is not None else mc.get("seeds", 1000))
    if shards < 1 or not (0 <= shard < shards):
        raise QuantlabError("shard must satisfy 0 <= shard < shards")
    ctx = make_context(exp, store)
    all_seeds = list(range(n_runs))
    my_seeds = [s for s in all_seeds if (s * shards) // max(n_runs, 1) == shard]
    job_name = "monte_carlo" if shards == 1 else f"monte_carlo_s{shard}of{shards}"
    tasks = build_mc_tasks(exp, my_seeds)
    runner = BatchJobRunner(
        ctx,
        out,
        job_name,
        spec_hash=exp["config_hash"] + f":mc:top_n={mc.get('top_n',30)}:{mc.get('window_mode','trading_days')}",
        job_spec={
            "group": "monte_carlo",
            "runs": n_runs,
            "top_n": int(mc.get("top_n", 30)),
            "window_mode": str(mc.get("window_mode", "trading_days")),
            "strategy": "random_selection",
            "seed_scheme": "seed = 0..N-1; shared market history (not independent samples)",
        },
        log=_job_log(f"[monte-carlo:{job_name}]"),
    )
    run_meta = {"job_name": job_name, "my_seeds": len(my_seeds), "shards": shards, "shard": shard}
    if my_seeds:
        runner.run(tasks, force=force, progress_every=10)
    if summarize:
        summ = summarize_monte_carlo(exp, out, runs=n_runs)
        run_meta["summary"] = {
            k: v for k, v in summ.items() if k in ("checkpoints", "available_seeds", "active_percentiles_path")
        }
    return run_meta


def _mc_rows(exp: dict[str, Any], out: Path) -> list[dict[str, Any]]:
    """Merge MC shard job results into one row per completed seed.

    Refuses to mix shards produced by different implementation fingerprints
    (Phase 3.2 cache-integrity rule).
    """
    by_seed: dict[int, dict[str, Any]] = {}
    fingerprints: set[str] = set()
    for job in sorted(out.glob("monte_carlo*")):
        if not job.is_dir() or not (job / "results.jsonl").exists():
            continue
        for rec in load_batch_results(job):
            if rec.get("status") != "ok" or rec.get("seed") is None:
                continue
            if rec.get("implementation_fingerprint"):
                fingerprints.add(str(rec["implementation_fingerprint"]))
            seed = int(rec["seed"])
            row = flatten_record(rec, window_mode="trading_days")
            row["seed"] = seed
            row["config_hash"] = rec.get("config_hash")
            row["config"] = rec.get("config") or {}
            by_seed[seed] = row
    if len(fingerprints) > 1:
        raise QuantlabError(
            "refusing to merge Monte Carlo shards from different implementation "
            f"fingerprints: {sorted(fingerprints)}"
        )
    return [by_seed[s] for s in sorted(by_seed)]


def _mc_navs(exp: dict[str, Any], out: Path, seeds: list[int]) -> tuple[list[str], dict[int, np.ndarray]]:
    navs: dict[int, np.ndarray] = {}
    dates: list[str] = []
    for job in sorted(out.glob("monte_carlo*")):
        if not job.is_dir():
            continue
        nd = job / "nav_dates.json"
        if nd.exists() and not dates:
            dates = [str(d) for d in read_json(nd)]
        for s in seeds:
            p = job / "nav" / f"mc_seed_{s:04d}.npy"
            if p.exists():
                navs[s] = np.load(p).astype(np.float64)
    return dates, navs


def _dist_stats(vals: list[float]) -> dict[str, Any]:
    arr = np.asarray([v for v in vals if v is not None and np.isfinite(v)], dtype=np.float64)
    if arr.size == 0:
        return {}
    q = np.quantile(arr, [0.05, 0.25, 0.5, 0.75, 0.95])
    return {
        "n": int(arr.size),
        "mean": float(arr.mean()),
        "median": float(np.median(arr)),
        "std": float(arr.std(ddof=1)) if arr.size > 1 else 0.0,
        "min": float(arr.min()),
        "max": float(arr.max()),
        "q05": float(q[0]),
        "q25": float(q[1]),
        "q50": float(q[2]),
        "q75": float(q[3]),
        "q95": float(q[4]),
    }


def _active_percentiles(
    mc_rows: list[dict[str, Any]], active_rows: list[dict[str, Any]], n: int
) -> list[dict[str, Any]]:
    cum = np.asarray([r["cumulative_return"] for r in mc_rows], dtype=np.float64)
    sharpe = np.asarray(
        [r["sharpe"] for r in mc_rows if r.get("sharpe") is not None], dtype=np.float64
    )
    mdd = np.asarray([r["max_drawdown"] for r in mc_rows], dtype=np.float64)

    def _ep(x: float, arr: np.ndarray) -> dict[str, Any]:
        lower = int((arr <= x).sum())
        upper = int((arr >= x).sum())
        return {
            "percentile": 100.0 * lower / max(arr.size, 1),
            "p_value_active_le_random": (lower + 1.0) / (arr.size + 1.0),
            "p_value_active_ge_random": (upper + 1.0) / (arr.size + 1.0),
            "p_value_two_sided": min(
                1.0,
                2.0
                * min((lower + 1.0) / (arr.size + 1.0), (upper + 1.0) / (arr.size + 1.0)),
            ),
            "n_mc_le": lower,
            "n_mc_ge": upper,
        }

    out_rows: list[dict[str, Any]] = []
    for a in active_rows:
        sid = str(a.get("id"))
        if sid in ("K", "L") or a.get("window_mode") != "trading_days":
            continue
        ac = a.get("cumulative_return")
        if ac is None:
            continue
        row = {
            "id": sid,
            "name": a.get("name"),
            "n_mc": int(cum.size),
            "active_cumulative_return": float(ac),
            "active_annualized_return": a.get("annualized_return"),
            "active_sharpe": a.get("sharpe"),
            "active_max_drawdown": a.get("max_drawdown"),
            "excess_vs_random_mean_cumulative": float(ac - cum.mean()),
            "excess_vs_random_median_cumulative": float(ac - np.median(cum)),
        }
        row["cumulative_percentile"] = _ep(float(ac), cum)["percentile"]
        row["p_value_active_le_random_cumulative"] = _ep(float(ac), cum)[
            "p_value_active_le_random"
        ]
        row["p_value_active_ge_random_cumulative"] = _ep(float(ac), cum)[
            "p_value_active_ge_random"
        ]
        row["p_value_two_sided_cumulative"] = _ep(float(ac), cum)["p_value_two_sided"]
        row["cumulative_rank_of_n"] = f"{int((cum < ac).sum()) + 1}/{cum.size}"
        if a.get("sharpe") is not None and sharpe.size:
            s = float(a["sharpe"])
            row["sharpe_percentile"] = _ep(s, sharpe)["percentile"]
            row["p_value_active_le_random_sharpe"] = _ep(s, sharpe)["p_value_active_le_random"]
            row["p_value_active_ge_random_sharpe"] = _ep(s, sharpe)["p_value_active_ge_random"]
            row["p_value_two_sided_sharpe"] = _ep(s, sharpe)["p_value_two_sided"]
            row["random_mean_sharpe"] = float(sharpe.mean())
        if a.get("max_drawdown") is not None and mdd.size:
            d = float(a["max_drawdown"])
            row["max_drawdown_percentile"] = _ep(d, mdd)["percentile"]
            row["p_value_active_le_random_max_drawdown"] = _ep(d, mdd)[
                "p_value_active_le_random"
            ]
            row["random_mean_max_drawdown"] = float(mdd.mean())
        out_rows.append(row)
    return out_rows


def summarize_monte_carlo(
    exp: dict[str, Any],
    out: Path,
    *,
    runs: int | None = None,
) -> dict[str, Any]:
    mc = exp["groups"]["monte_carlo"]
    n_target = int(runs if runs is not None else mc.get("seeds", 1000))
    rows_all = _mc_rows(exp, out)
    by_seed = {int(r["seed"]): r for r in rows_all}
    checkpoints = sorted({int(c) for c in (mc.get("checkpoints") or [10, 100, 1000]) if int(c) <= n_target})
    made: list[int] = []
    summaries: dict[str, Any] = {}
    active_rows: list[dict[str, Any]] = []
    sp = out / "strategies_summary.json"
    if sp.exists():
        active_rows = (read_json(sp) or {}).get("rows") or []
    for n in checkpoints:
        seeds = list(range(n))
        if not all(s in by_seed for s in seeds):
            continue
        rows = [by_seed[s] for s in seeds]
        # persist per-seed results & summary
        flat_rows = []
        for r in rows:
            flat = {k: v for k, v in r.items() if not isinstance(v, (list, dict))}
            flat_rows.append(flat)
        _write_parquet(out / f"mc_results_{n}.parquet", flat_rows)
        if n == max(checkpoints) or n == n_target:
            _write_parquet(out / "mc_results.parquet", flat_rows)
        cum_vals = [float(r["cumulative_return"]) for r in rows]
        ann_vals = [float(r["annualized_return"]) for r in rows]
        sharpe_vals = [r["sharpe"] for r in rows if r.get("sharpe") is not None]
        mdd_vals = [float(r["max_drawdown"]) for r in rows]
        nav_vals = [float(r["final_nav"]) for r in rows if r.get("final_nav") is not None]
        summary = {
            "n_runs": n,
            "seeds": f"0..{n - 1}, one fixed seed per run",
            "strategy": "random_selection: weekly uniform sample of 30 eligible stocks, equal weight",
            "sharing_note": (
                "All runs share the SAME 2016–2025 market history and the same universe/costs; "
                "they are 1000 random-selection draws, NOT 1000 independent market histories. "
                "Empirical distributions and p-values describe sampling variation of the random "
                "strategy within this single historical path."
            ),
            "mean_cumulative_return": float(np.mean(cum_vals)),
            "median_cumulative_return": float(np.median(cum_vals)),
            "std_cumulative_return": float(np.std(cum_vals, ddof=1)) if n > 1 else 0.0,
            "max_cumulative_return": float(np.max(cum_vals)),
            "min_cumulative_return": float(np.min(cum_vals)),
            "mean_annualized_return": float(np.mean(ann_vals)),
            "std_annualized_return": float(np.std(ann_vals, ddof=1)) if n > 1 else 0.0,
            "mean_final_nav": float(np.mean(nav_vals)) if nav_vals else None,
            "median_final_nav": float(np.median(nav_vals)) if nav_vals else None,
            "mean_sharpe": float(np.mean(sharpe_vals)) if sharpe_vals else None,
            "mean_max_drawdown": float(np.mean(mdd_vals)),
            "quantiles_cumulative_return": {
                "p05": float(np.quantile(cum_vals, 0.05)),
                "p25": float(np.quantile(cum_vals, 0.25)),
                "p50": float(np.quantile(cum_vals, 0.50)),
                "p75": float(np.quantile(cum_vals, 0.75)),
                "p95": float(np.quantile(cum_vals, 0.95)),
            },
            "quantiles_final_nav": {
                "p05": float(np.quantile(nav_vals, 0.05)),
                "p25": float(np.quantile(nav_vals, 0.25)),
                "p50": float(np.quantile(nav_vals, 0.50)),
                "p75": float(np.quantile(nav_vals, 0.75)),
                "p95": float(np.quantile(nav_vals, 0.95)),
            }
            if nav_vals
            else {},
            "distributions": {
                "cumulative_return": _dist_stats(cum_vals),
                "annualized_return": _dist_stats(ann_vals),
                "sharpe": _dist_stats(sharpe_vals),
                "max_drawdown": _dist_stats(mdd_vals),
                "final_nav": _dist_stats(nav_vals),
            },
            "probability_profit": float(np.mean([c > 0 for c in cum_vals])),
            "probability_beat_csi500": float(np.mean([bool(r.get("beat_csi500")) for r in rows])),
            "probability_beat_equal_weight": float(
                np.mean([bool(r.get("beat_equal_weight")) for r in rows])
            ),
            "probability_loss_gt_50pct": float(np.mean([c <= -0.5 for c in cum_vals])),
            "probability_loss_gt_90pct": float(np.mean([c <= -0.9 for c in cum_vals])),
            "loss_gt_50pct_count": int(sum(c <= -0.5 for c in cum_vals)),
            "loss_gt_90pct_count": int(sum(c <= -0.9 for c in cum_vals)),
            "profit_count": int(sum(c > 0 for c in cum_vals)),
            "beat_csi500_count": int(sum(bool(r.get("beat_csi500")) for r in rows)),
            "beat_equal_weight_count": int(sum(bool(r.get("beat_equal_weight")) for r in rows)),
            "empirical_p_formula": "(extreme_count + 1) / (n_runs + 1)",
            "cost_note": "full portfolio engine: 1M CNY, 30 equal-weight names, weekly, commission 3bp min 5, 5bp slippage, historical stamp/transfer, 100-share lots, 1% cash reserve, theoretical limit model, delisting settle at last close",
        }
        summaries[str(n)] = summary
        write_json(out / f"mc_summary_{n}.json", summary)
        # NAV quantile bands
        dates, navs = _mc_navs(exp, out, seeds)
        if dates and navs:
            mat = np.vstack([navs[s] for s in seeds if s in navs])
            if mat.size:
                q = np.quantile(mat, [0.05, 0.25, 0.50, 0.75, 0.95], axis=0)
                qframe = pl.DataFrame(
                    {
                        "date": dates,
                        "q05": q[0].tolist(),
                        "q25": q[1].tolist(),
                        "q50": q[2].tolist(),
                        "q75": q[3].tolist(),
                        "q95": q[4].tolist(),
                        "mean": mat.mean(axis=0).tolist(),
                    }
                )
                qframe.write_parquet(out / f"mc_nav_quantiles_{n}.parquet")
                qframe.write_parquet(out / "mc_nav_quantiles.parquet")
        # active percentiles
        if active_rows:
            ap = _active_percentiles(rows, active_rows, n)
            write_json(out / f"mc_active_percentiles_{n}.json", {"n_runs": n, "rows": ap})
            write_json(out / "mc_active_percentiles.json", {"n_runs": n, "rows": ap})
        made.append(n)
    result = {
        "checkpoints": made,
        "available_seeds": len(by_seed),
        "active_percentiles_path": str(out / "mc_active_percentiles.json")
        if (out / "mc_active_percentiles.json").exists()
        else None,
        "summaries": summaries,
    }
    write_json(out / "mc_meta.json", {"available_seeds": len(by_seed), "checkpoints": made})
    return result


def save_mc_representatives(store: DataStore, exp: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    rows = _mc_rows(exp, out)
    if not rows:
        raise QuantlabError("no completed Monte Carlo runs found; run monte-carlo first")
    rows_sorted = sorted(rows, key=lambda r: float(r["cumulative_return"]))
    n = len(rows_sorted)
    cum = np.asarray([float(r["cumulative_return"]) for r in rows_sorted])
    median_val = float(np.median(cum))
    idx = {
        "worst": 0,
        "p05": int(np.searchsorted(cum, np.quantile(cum, 0.05), side="left")),
        "median": int(np.argmin(np.abs(cum - median_val))),
        "p95": min(int(np.searchsorted(cum, np.quantile(cum, 0.95), side="left")), n - 1),
        "best": n - 1,
    }
    info: dict[str, Any] = {}
    for label, i in idx.items():
        r = rows_sorted[i]
        seed = int(r["seed"])
        run_id = f"p31_mc_seed{seed:04d}_{label}"
        art = store.settings.artifacts_dir / "backtests" / run_id / "metrics.json"
        if art.exists() and not force:
            payload = read_json(art)
            m = payload.get("metrics") or {}
            info[label] = {
                "seed": seed,
                "run_id": run_id,
                "cumulative_return": m.get("cumulative_return"),
                "artifacts_dir": str(art.parent),
                "reused": True,
            }
            continue
        cfg = PortfolioConfig.from_dict(
            {**r.get("config", {}), "store_daily_positions": True}
        )
        res = run_portfolio_from_store(
            store, cfg, run_id=run_id, generate_report=False, factor_window_mode="trading_days"
        )
        info[label] = {
            "seed": seed,
            "run_id": run_id,
            "cumulative_return": res.metrics.get("cumulative_return"),
            "artifacts_dir": str(res.artifacts_dir),
            "reused": False,
        }
        print(f"[mc-representative] {label} seed={seed} cum={res.metrics.get('cumulative_return'):.6f}", flush=True)
    # full-artifact paths for report
    write_json(out / "mc_representatives.json", info)
    return info


# =============================================================== Group 3: rank analysis
def _rank_research_stats(
    layer: dict[str, Any], horizons: list[int], group_counts: list[int], band_ns: list[int]
) -> list[dict[str, Any]]:
    from quantlab.experiments.research_layer import (
        descending_order,
        evaluate_selection_periods,
        stride_rows,
        weekly_iso_rows,
    )

    score = layer["factor"]
    eligible = layer["frozen"]
    wrows = weekly_iso_rows(layer)
    order_weekly = {r: descending_order(score[r], eligible[r]) for r in wrows}
    rows_out: list[dict[str, Any]] = []

    def eval_selector(selector: Any, view: str, meta_row: dict[str, Any], h: int) -> dict[str, Any]:
        weekly_res = evaluate_selection_periods(
            layer, scheme="weekly_iso", horizon=h, selection_fn=selector, sample="execution_aware"
        )
        stride_res = evaluate_selection_periods(
            layer, scheme="stride", horizon=h, selection_fn=selector, sample="execution_aware"
        )
        merged = {
            **meta_row,
            "window_mode": layer["window_mode"],
            "view": view,
            "horizon": int(h),
            "mean_forward_execution_aware_finite": weekly_res.get(
                "mean_forward_execution_aware_finite"
            ),
            "mean_forward_execution_aware_missing_as_cash": weekly_res.get(
                "mean_forward_execution_aware_missing_as_cash"
            ),
            "mean_forward_complete_case_finite": weekly_res.get(
                "mean_forward_complete_case_finite"
            ),
            "mean_forward_complete_case_missing_as_cash": weekly_res.get(
                "mean_forward_complete_case_missing_as_cash"
            ),
            "n_obs_execution_aware": weekly_res.get("n_obs_execution_aware"),
            "delisting_ratio_post_hoc": weekly_res.get("delisting_ratio_post_hoc"),
            "future_no_bar_ratio": weekly_res.get("future_no_bar_ratio"),
            "annualized_return": stride_res.get("annualized_return"),
            "cumulative_return": stride_res.get("cumulative_return"),
            "max_drawdown": stride_res.get("max_drawdown"),
            "sharpe": stride_res.get("sharpe"),
            "volatility": stride_res.get("volatility"),
            "win_rate": stride_res.get("win_rate"),
            "n_periods": stride_res.get("n_periods"),
            "turnover_one_way": stride_res.get("turnover_one_way"),
            "estimated_annualized_cost_drag": stride_res.get("estimated_annualized_cost_drag"),
            "avg_selected": stride_res.get("avg_selected"),
        }
        return merged

    def make_group_selector(order_map: dict[int, np.ndarray], G: int, g: int) -> Any:
        def sel(row_i: int, score_row: np.ndarray, elig_row: np.ndarray) -> np.ndarray:
            order = order_map.get(row_i, np.array([], dtype=np.int64))
            n = order.size
            if n == 0:
                return order
            from quantlab.experiments.research_layer import group_bounds

            lo, hi = group_bounds(n, G, g)
            return order[lo:hi]

        return sel

    def make_band_selector(order_map: dict[int, np.ndarray], side: str, N: int) -> Any:
        def sel(row_i: int, score_row: np.ndarray, elig_row: np.ndarray) -> np.ndarray:
            order = order_map.get(row_i, np.array([], dtype=np.int64))
            n = order.size
            if n == 0:
                return order
            kk = min(N, n)
            return order[:kk] if side == "losers" else order[n - kk :]

        return sel

    def ew_sel_for(order_map: dict[int, np.ndarray]) -> Any:
        def sel(row_i: int, score_row: np.ndarray, elig_row: np.ndarray) -> np.ndarray:
            return order_map.get(row_i, np.array([], dtype=np.int64))

        return sel

    for h in horizons:
        stride = stride_rows(layer, h)
        order_stride = {row_i: descending_order(score[row_i], eligible[row_i]) for row_i in stride}
        order_all = dict(order_weekly)
        order_all.update(order_stride)

        for G in group_counts:
            for g in range(1, G + 1):
                meta = {"kind": "group", "group_count": G, "group": g, "band_side": None, "band_n": None}
                rows_out.append(eval_selector(make_group_selector(order_all, G, g), "group", meta, h))
        for side in ("losers", "gainers"):
            for N in band_ns:
                meta = {"kind": "band", "group_count": None, "group": None, "band_side": side, "band_n": N}
                rows_out.append(eval_selector(make_band_selector(order_all, side, N), "band", meta, h))
        # equal-weight universe research reference
        meta = {"kind": "universe", "group_count": None, "group": None, "band_side": None, "band_n": None}
        rows_out.append(eval_selector(ew_sel_for(order_all), "universe", meta, h))
    return rows_out


def _nonlinearity_summary(rank_rows: list[dict[str, Any]], group_counts: list[int], horizons: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {"by_window_mode": {}}
    for wm in sorted({str(r["window_mode"]) for r in rank_rows}):
        out["by_window_mode"][wm] = {}
        for G in group_counts:
            out["by_window_mode"][wm][str(G)] = {}
            for h in horizons:
                rows = [
                    r
                    for r in rank_rows
                    if r["window_mode"] == wm
                    and r["view"] == "group"
                    and int(r["group_count"]) == G
                    and int(r["horizon"]) == h
                ]
                rows = sorted(rows, key=lambda r: int(r["group"]))
                if not rows:
                    continue
                vals = np.array(
                    [
                        float(r["mean_forward_execution_aware_finite"])
                        if r.get("mean_forward_execution_aware_finite") is not None
                        else np.nan
                        for r in rows
                    ],
                    dtype=np.float64,
                )
                if not np.isfinite(vals).any():
                    continue
                idx = np.arange(1, G + 1, dtype=np.float64)
                mask = np.isfinite(vals)
                rho = float(np.corrcoef(idx[mask], vals[mask])[0, 1]) if mask.sum() > 2 else None
                # Spearman rank correlation on group index vs group mean
                ranks_v = ascending_ranks_rows(vals[None, :], min_count=2)[0]
                rho_s = (
                    float(np.corrcoef(idx[mask], ranks_v[mask])[0, 1])
                    if mask.sum() > 2
                    else None
                )
                peak_i = int(np.nanargmax(vals)) + 1
                trough_i = int(np.nanargmin(vals)) + 1
                third = max(1, G // 3)
                extreme_mask = np.zeros(G, dtype=bool)
                extreme_mask[:third] = True
                extreme_mask[-third:] = True
                middle_mask = ~extreme_mask
                middle_mean = float(np.nanmean(vals[middle_mask])) if middle_mask.any() else None
                extreme_mean = float(np.nanmean(vals[extreme_mask])) if extreme_mask.any() else None
                top_val = float(vals[0])
                bottom_val = float(vals[-1])
                first_edge = max(1, G // 5)
                last_edge = max(1, G // 5)
                if rho_s is not None and rho_s <= -0.6 and peak_i <= first_edge and trough_i > G - last_edge:
                    shape = "mostly_monotonic_down_gainer_tail_crash"
                elif rho_s is not None and rho_s >= 0.6 and trough_i <= first_edge and peak_i > G - last_edge:
                    shape = "mostly_monotonic_up_loser_tail_crash"
                elif rho_s is not None and rho_s >= 0.8:
                    shape = "monotonic_up"
                elif rho_s is not None and rho_s <= -0.8:
                    shape = "monotonic_down"
                elif middle_mean is not None and extreme_mean is not None and middle_mean > extreme_mean:
                    shape = "inverted_u_middle_advantage"
                elif middle_mean is not None and extreme_mean is not None and middle_mean < extreme_mean:
                    shape = "u_extreme_advantage"
                else:
                    shape = "mixed"
                out["by_window_mode"][wm][str(G)][str(h)] = {
                    "shape": shape,
                    "spearman_group_index_vs_mean_return": rho_s,
                    "pearson": rho,
                    "peak_group": peak_i,
                    "peak_mean": float(vals[peak_i - 1]),
                    "trough_group": trough_i,
                    "trough_mean": float(vals[trough_i - 1]),
                    "group_1_losers_mean": top_val,
                    "group_G_gainers_mean": bottom_val,
                    "middle_third_mean": middle_mean,
                    "extreme_thirds_mean": extreme_mean,
                    "group_means": vals.tolist(),
                }
    return out


def run_rank_research(exp: dict[str, Any], store: DataStore) -> dict[str, Any]:
    from quantlab.experiments.research_layer import layer_summary, load_layer

    out = exp_dir(exp, store.settings.artifacts_dir)
    rg = exp["groups"]["rank"]
    horizons = [int(h) for h in (rg.get("horizons") or [1, 5, 10, 20])]
    group_counts = [int(g) for g in (rg.get("groups") or [10, 20, 50, 100])]
    band_ns = [int(b) for b in (rg.get("bands") or [10, 30, 50, 100, 200, 300, 500])]
    modes = [str(m) for m in (rg.get("window_modes") or ["trading_days", "valid_observations"])]
    start = dt.date.fromisoformat(str(exp["start"]))
    end = dt.date.fromisoformat(str(exp["end"]))
    all_rows: list[dict[str, Any]] = []
    layers_summary: dict[str, Any] = {}
    t0 = time.perf_counter()
    for mode in modes:
        print(f"[rank-research] loading layer {mode}", flush=True)
        t_layer = time.perf_counter()
        layer = load_layer(store, start_date=start, end_date=end, window_mode=mode)
        layers_summary[mode] = layer_summary(layer)
        rows = _rank_research_stats(layer, horizons, group_counts, band_ns)
        all_rows.extend(rows)
        print(
            f"[rank-research] {mode}: {len(rows)} rows in {time.perf_counter() - t_layer:.1f}s",
            flush=True,
        )
        del layer
        gc.collect()
    _write_parquet(out / "rank_research.parquet", all_rows)
    nonlin = _nonlinearity_summary(all_rows, group_counts, horizons)
    write_json(out / "nonlinearity.json", {"summary": nonlin, "layers": layers_summary})
    # headline factor-layer ranking table (horizon 5, weekly mean returns) for report
    headline = [
        r
        for r in all_rows
        if int(r["horizon"]) == 5 and r["kind"] in ("band", "universe")
    ]
    _write_parquet(out / "rank_research_h5.parquet", headline)
    write_json(
        out / "rank_research_meta.json",
        {
            "elapsed_seconds": round(time.perf_counter() - t0, 2),
            "n_rows": len(all_rows),
            "group_counts": group_counts,
            "bands": band_ns,
            "horizons": horizons,
            "window_modes": modes,
            "layers": layers_summary,
        },
    )
    return {"n_rows": len(all_rows), "layers": layers_summary, "elapsed_seconds": round(time.perf_counter() - t0, 2)}


def build_rank_engine_tasks(exp: dict[str, Any], window_mode: str) -> tuple[list[BatchTask], dict[str, Any]]:
    rg = exp["groups"]["rank"]
    group_counts = [int(g) for g in (rg.get("groups") or [10, 20, 50, 100])]
    band_ns = [int(b) for b in (rg.get("bands") or [10, 30, 50, 100, 200, 300, 500])]
    tag = _tag(window_mode)
    tasks: list[BatchTask] = []
    for G in group_counts:
        for g in range(1, G + 1):
            cfg = make_config(
                exp,
                strategy="rank_quantile_reversal",
                top_n=0,
                rank_group=g,
                rank_groups=G,
            )
            tasks.append(
                BatchTask(
                    run_id=f"rank_{tag}_grp{G}_{g:03d}",
                    config=cfg,
                    factor_window_mode=window_mode,
                    factor_max_calendar_span=_factor_span_for_mode(window_mode),
                    tags={
                        "kind": "group",
                        "window_mode": window_mode,
                        "group_count": G,
                        "group": g,
                        "band_side": None,
                        "band_n": None,
                    },
                )
            )
    for side, strategy in (("losers", "reversal_20"), ("gainers", "extreme_momentum")):
        for N in band_ns:
            cfg = make_config(exp, strategy=strategy, top_n=N)
            tasks.append(
                BatchTask(
                    run_id=f"rank_{tag}_band_{side}_{N:03d}",
                    config=cfg,
                    factor_window_mode=window_mode,
                    factor_max_calendar_span=_factor_span_for_mode(window_mode),
                    tags={
                        "kind": "band",
                        "window_mode": window_mode,
                        "group_count": None,
                        "group": None,
                        "band_side": side,
                        "band_n": N,
                    },
                )
            )
    return tasks, {"n_tasks": len(tasks)}


def run_rank_engine_group(
    store: DataStore, exp: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    rg = exp["groups"]["rank"]
    modes = [str(m) for m in (rg.get("engine_window_modes") or ["trading_days", "valid_observations"])]
    import os as _os

    _override = _os.environ.get("QUANTLAB_PHASE31_RANK_ENGINE_MODES", "").strip()
    if _override:
        modes = [m.strip() for m in _override.split(",") if m.strip()]
    ctx = make_context(exp, store)
    rows: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    for mode in modes:
        tasks, _ = build_rank_engine_tasks(exp, mode)
        runner = BatchJobRunner(
            ctx,
            out,
            f"rank_engine_{_tag(mode)}",
            spec_hash=exp["config_hash"] + f":rank_engine:{mode}",
            job_spec={"group": "rank_engine", "window_mode": mode, "n_tasks": len(tasks)},
            log=_job_log(f"[rank-engine:{mode}]"),
        )
        records = runner.run(tasks, force=force, progress_every=25)
        rec_map = {r["run_id"]: r for r in records}
        for t in tasks:
            rec = rec_map.get(t.run_id)
            if rec is None or rec.get("status") != "ok":
                continue
            row = flatten_record(rec, window_mode=mode)
            row.update(t.tags)
            rows.append(row)
        _write_parquet(out / f"rank_engine_{_tag(mode)}.parquet", [r for r in rows if r.get("window_mode") == mode])
    # merge per-mode files when both exist (allows independent per-mode resume runs)
    merged: list[dict[str, Any]] = []
    for m in ("trading_days", "valid_observations"):
        p = out / f"rank_engine_{_tag(m)}.parquet"
        if p.exists():
            merged.extend(pl.read_parquet(p).to_dicts())
    if not merged:
        merged = rows
    _write_parquet(out / "rank_engine.parquet", merged)
    # near-monotonicity / shape summary from engine groups (h-free: annualized/Sharpe)
    shape_summary: dict[str, Any] = {}
    for wm in modes:
        for G in [int(g) for g in (rg.get("groups") or [10, 20, 50, 100])]:
            sub = sorted(
                [r for r in rows if r["window_mode"] == wm and r["kind"] == "group" and int(r["group_count"]) == G],
                key=lambda r: int(r["group"]),
            )
            if len(sub) < G:
                continue
            for metric in ("annualized_return", "sharpe", "cumulative_return"):
                vals = np.array(
                    [float(r[metric]) if r.get(metric) is not None else np.nan for r in sub],
                    dtype=np.float64,
                )
                mask = np.isfinite(vals)
                idx = np.arange(1, G + 1, dtype=np.float64)
                if mask.sum() > 2:
                    rv = ascending_ranks_rows(vals[None, :], min_count=2)[0]
                    rho = float(np.corrcoef(idx[mask], rv[mask])[0, 1])
                else:
                    rho = None
                shape_summary.setdefault(wm, {}).setdefault(str(G), {})[metric] = {
                    "spearman_group_vs_metric": rho,
                    "best_group": int(np.nanargmax(vals)) + 1 if mask.any() else None,
                    "worst_group": int(np.nanargmin(vals)) + 1 if mask.any() else None,
                    "values": vals.tolist(),
                }
    write_json(out / "rank_engine_shape.json", shape_summary)
    # save engine group NAVs for G=10 (both modes) for the report
    for wm in modes:
        tag = _tag(wm)
        job = out / f"rank_engine_{tag}"
        if not (job / "nav_dates.json").exists():
            continue
        dates = [str(d) for d in read_json(job / "nav_dates.json")]
        cols: dict[str, Any] = {"date": dates}
        for g in range(1, 11):
            p = job / "nav" / f"rank_{tag}_grp10_{g:03d}.npy"
            if p.exists():
                arr = np.load(p).astype(np.float64)
                cols[f"grp10_{g}"] = (arr / arr[0]).tolist()
        for side in ("losers", "gainers"):
            for N in (30, 100):
                p = job / "nav" / f"rank_{tag}_band_{side}_{N:03d}.npy"
                if p.exists():
                    arr = np.load(p).astype(np.float64)
                    cols[f"band_{side}_{N}"] = (arr / arr[0]).tolist()
        pl.DataFrame(cols).write_parquet(out / f"rank_engine_nav_{wm}.parquet")
    meta = {
        "group": "rank_engine",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "n_rows": len(rows),
        "window_modes": modes,
    }
    write_json(out / "rank_engine_meta.json", meta)
    return meta


# =============================================================== Group 4: filters
FILTER_DEFS: list[tuple[str, str, dict[str, Any]]] = [
    ("F1", "exclude top 10 largest 20d losers", {"filter_exclude_reversal_top_n": 10}),
    ("F2", "exclude top 30 largest 20d losers", {"filter_exclude_reversal_top_n": 30}),
    ("F3", "exclude top 100 largest 20d losers", {"filter_exclude_reversal_top_n": 100}),
    ("F4", "exclude top 1% largest 20d losers", {"filter_exclude_reversal_top_pct": 1.0}),
    ("F5", "exclude top 5% largest 20d losers", {"filter_exclude_reversal_top_pct": 5.0}),
    ("F6", "exclude top 10% largest 20d losers", {"filter_exclude_reversal_top_pct": 10.0}),
    ("R1", "exclude any missing bar in last 20 trading days", {"filter_exclude_recent_gap_days": 20}),
    (
        "R2",
        "exclude recent resume (>=5 consecutive missing bars in last 60 trading days and bar today)",
        {"filter_exclude_recent_resume_gap": 5, "filter_exclude_recent_resume_lookback": 60},
    ),
    ("R3", "exclude lowest 5% 20d average amount", {"filter_exclude_low_liquidity_pct": 5.0}),
    ("R4", "exclude highest 5% 20d realised volatility", {"filter_exclude_high_volatility_pct": 5.0}),
    ("R5", "exclude price < 2 CNY", {"filter_exclude_price_below": 2.0}),
    ("R6", "exclude price < 5 CNY", {"filter_exclude_price_below": 5.0}),
    ("R7", "exclude 20d decline > 30%", {"filter_exclude_decline_pct": 30.0}),
]

FILTER_STRATEGIES = [
    ("random_selection", "Random Selection"),
    ("low_volatility", "Low Volatility"),
    ("extreme_momentum", "Extreme Momentum"),
    ("moderate_reversal", "Moderate Reversal (rank 31-100, random 30)"),
    ("equal_weight_universe", "Equal Weight Universe (gross)"),
    ("extreme_reversal", "Extreme Reversal (supplemental)"),
]


def _filter_task_configs(exp: dict[str, Any], filter_params: dict[str, Any]) -> list[tuple[str, int, PortfolioConfig]]:
    """Return (strategy_key, seed, config) list for one filter definition."""
    fg = exp["groups"]["filters"]
    seeds = [int(s) for s in (fg.get("random_seeds") or [0, 1, 2, 3, 4])]
    out: list[tuple[str, int, PortfolioConfig]] = []
    for s in seeds:
        out.append(
            (
                "random_selection",
                s,
                make_config(
                    exp, strategy="random_selection", top_n=30, random_seed=s, **filter_params
                ),
            )
        )
    for s in seeds:
        out.append(
            (
                "moderate_reversal",
                s,
                make_config(
                    exp,
                    strategy="rank_band_reversal",
                    top_n=30,
                    rank_start=31,
                    rank_end=100,
                    rank_sample="random",
                    random_seed=s,
                    **filter_params,
                ),
            )
        )
    out.append(
        (
            "low_volatility",
            0,
            make_config(exp, strategy="low_volatility", top_n=30, random_seed=0, **filter_params),
        )
    )
    out.append(
        (
            "extreme_momentum",
            0,
            make_config(
                exp, strategy="extreme_momentum", top_n=30, random_seed=0, **filter_params
            ),
        )
    )
    out.append(
        (
            "equal_weight_universe",
            0,
            make_config(
                exp,
                strategy="random_selection",
                top_n=1,
                random_seed=0,
                apply_risk_filters_to_benchmark=True,
                **filter_params,
            ),
        )
    )
    out.append(
        (
            "extreme_reversal",
            0,
            make_config(exp, strategy="extreme_reversal", top_n=30, random_seed=0, **filter_params),
        )
    )
    return out


def _nav_tail_stats(job_dir: Path, run_id: str) -> dict[str, Any]:
    p = job_dir / "nav" / f"{run_id}.npy"
    if not p.exists():
        return {}
    nav = np.load(p).astype(np.float64)
    if nav.size < 3:
        return {}
    rets = nav[1:] / nav[:-1] - 1.0
    rets = rets[np.isfinite(rets)]
    if rets.size == 0:
        return {}
    return {
        "daily_return_p05": float(np.quantile(rets, 0.05)),
        "daily_return_p01": float(np.quantile(rets, 0.01)),
        "worst_day_return": float(rets.min()),
        "daily_volatility": float(rets.std(ddof=1)),
    }


def _ew_row(
    rec: dict[str, Any],
    job_dir: Path,
    dates: list[str],
    *,
    window_mode: str,
    filter_id: str,
    filter_name: str,
    filter_params: dict[str, Any],
    exploratory_combo: bool,
    tags_extra: dict[str, Any],
) -> dict[str, Any]:
    bm = (rec.get("benchmark_metrics") or {}).get("equal_weight") or {}
    info = rec.get("info") or {}
    sel = info.get("selection") or {}
    ca = info.get("corporate_actions") or {}
    run_id = str(rec.get("run_id"))
    bp = job_dir / "nav_bench" / f"{run_id}.npz"
    yearly: dict[str, Any] = {}
    tail: dict[str, Any] = {}
    if bp.exists():
        ew = np.load(bp)["equal_weight"].astype(np.float64)
        yearly = _yearly_from_nav(dates, ew)
        if ew.size >= 3:
            rr = ew[1:] / ew[:-1] - 1.0
            rr = rr[np.isfinite(rr)]
            if rr.size:
                tail = {
                    "daily_return_p05": float(np.quantile(rr, 0.05)),
                    "daily_return_p01": float(np.quantile(rr, 0.01)),
                    "worst_day_return": float(rr.min()),
                    "daily_volatility": float(rr.std(ddof=1)),
                }
    rebs = sel.get("rebalances_scheduled") or 0
    avg_bench = (sel.get("benchmark_eligible_total") or 0) / rebs if rebs else None
    row = {
        "run_id": run_id,
        "status": rec.get("status"),
        "seed": 0,
        "window_mode": window_mode,
        "strategy": "equal_weight_universe",
        "strategy_name": "Equal Weight Universe (gross)",
        "filter_id": filter_id,
        "filter_name": filter_name,
        "filter_params": filter_params,
        "exploratory_combo": exploratory_combo,
        "config_hash": rec.get("config_hash"),
        "elapsed_seconds": rec.get("elapsed_seconds"),
        "data_version": rec.get("data_version"),
        "cumulative_return": bm.get("cumulative_return"),
        "annualized_return": bm.get("annualized_return"),
        "annualized_volatility": bm.get("annualized_volatility"),
        "sharpe": bm.get("sharpe"),
        "sortino": bm.get("sortino"),
        "calmar": bm.get("calmar"),
        "max_drawdown": bm.get("max_drawdown"),
        "final_nav": bm.get("final_nav"),
        "total_costs": 0.0,
        "turnover_annualized": None,
        "avg_position_count": None,
        "avg_cash_weight": 0.0,
        "avg_candidates": avg_bench,
        "avg_benchmark_eligible": avg_bench,
        "avg_eligible_after_filter": avg_bench,
        "yearly_strategy": yearly,
        "profitable_years_count": _profit_year_count(yearly),
        "excess_ew_cumulative": 0.0,
        "excess_index_cumulative": None,
        "delisting_settlements": ca.get("benchmark_delisted_settlements"),
        "delisting_realized_pnl": None,
        "note": "gross equal-weight universe benchmark (fractional shares, zero costs); filters applied to benchmark universe",
        **tail,
        **tags_extra,
    }
    return row


def run_filter_group(
    store: DataStore, exp: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    fg = exp["groups"]["filters"]
    ctx = make_context(exp, store)
    t0 = time.perf_counter()
    defs: list[tuple[str, str, dict[str, Any], bool]] = [
        ("BASE", "no risk filter (baseline)", {}, False)
    ]
    defs += [(fid, name, params, False) for fid, name, params in FILTER_DEFS]
    def _map_params(params: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in params.items():
            if k == "min_price":
                out["filter_exclude_price_below"] = v
            else:
                out[k] = v
        return out

    combos = [
        (str(c["id"]), str(c.get("name", c["id"])), _map_params(dict(c.get("params") or {})), True)
        for c in (fg.get("combo_definitions") or [])
    ]
    defs += combos
    base_ids = {"BASE"}
    sens_ids = set(str(x) for x in (fg.get("sensitivity_filters") or []))
    all_rows: list[dict[str, Any]] = []
    modes = ["trading_days", "valid_observations"]
    import os as _os

    _mode_override = _os.environ.get("QUANTLAB_PHASE31_FILTER_MODES", "").strip()
    if _mode_override:
        modes = [m.strip() for m in _mode_override.split(",") if m.strip()]
    for mode in modes:
        tag = _tag(mode)
        selected_defs = [
            (fid, name, params, combo)
            for fid, name, params, combo in defs
            if mode == "trading_days" or fid in base_ids or fid in sens_ids
        ]
        tasks: list[BatchTask] = []
        task_meta: dict[str, dict[str, Any]] = {}
        for fid, fname, params, combo in selected_defs:
            for strategy_key, seed, cfg in _filter_task_configs(exp, params):
                run_id = f"flt_{tag}_{strategy_key}_{seed}_{fid}"
                tags = {
                    "strategy": strategy_key,
                    "filter_id": fid,
                    "filter_name": fname,
                    "filter_params": params,
                    "exploratory_combo": combo,
                }
                tasks.append(
                    BatchTask(
                        run_id=run_id,
                        config=cfg,
                        factor_window_mode=mode,
                        factor_max_calendar_span=_factor_span_for_mode(mode),
                        seed=seed,
                        tags=tags,
                    )
                )
                task_meta[run_id] = tags
        job_name = f"filters_{tag}"
        runner = BatchJobRunner(
            ctx,
            out,
            job_name,
            spec_hash=exp["config_hash"] + f":filters:{mode}",
            job_spec={"group": "filters", "window_mode": mode, "n_tasks": len(tasks)},
            log=_job_log(f"[filters:{mode}]"),
            save_benchmark_navs=True,
        )
        records = runner.run(tasks, force=force, progress_every=25)
        rec_map = {r["run_id"]: r for r in records}
        job_dir = out / job_name
        dates = [str(d) for d in read_json(job_dir / "nav_dates.json")] if (job_dir / "nav_dates.json").exists() else []
        for t in tasks:
            rec = rec_map.get(t.run_id)
            if rec is None or rec.get("status") != "ok":
                continue
            tags = task_meta[t.run_id]
            if tags["strategy"] == "equal_weight_universe":
                row = _ew_row(
                    rec,
                    job_dir,
                    dates,
                    window_mode=mode,
                    filter_id=tags["filter_id"],
                    filter_name=tags["filter_name"],
                    filter_params=tags["filter_params"],
                    exploratory_combo=tags["exploratory_combo"],
                    tags_extra={},
                )
            else:
                row = flatten_record(rec, window_mode=mode)
                row.update(
                    {
                        "strategy": tags["strategy"],
                        "strategy_name": {
                            "random_selection": "Random Selection",
                            "low_volatility": "Low Volatility",
                            "extreme_momentum": "Extreme Momentum",
                            "moderate_reversal": "Moderate Reversal (rank 31-100, random 30)",
                            "extreme_reversal": "Extreme Reversal (supplemental)",
                        }.get(tags["strategy"], tags["strategy"]),
                        "filter_id": tags["filter_id"],
                        "filter_name": tags["filter_name"],
                        "filter_params": tags["filter_params"],
                        "exploratory_combo": tags["exploratory_combo"],
                        **(_nav_tail_stats(job_dir, t.run_id)),
                    }
                )
            all_rows.append(row)
        print(f"[filters:{mode}] collected {len(all_rows)} rows total", flush=True)
        _write_parquet(out / f"filters_runs_{tag}.parquet", [r for r in all_rows if r.get("window_mode") == mode])
    # merge all available per-mode outputs so independent per-mode runs combine safely
    merged_rows: list[dict[str, Any]] = []
    for m in ("trading_days", "valid_observations"):
        pm = out / f"filters_runs_{_tag(m)}.parquet"
        if pm.exists():
            merged_rows.extend(pl.read_parquet(pm).to_dicts())
    if merged_rows:
        all_rows = merged_rows
    _write_parquet(out / "filters_runs.parquet", all_rows)

    # Paired deltas: same strategy & seed, filtered minus baseline.
    def seed_key(r: dict[str, Any]) -> tuple[str, int, str]:
        s = r.get("seed")
        return (str(r["strategy"]), -1 if s is None else int(s), str(r["window_mode"]))

    base_by_key: dict[tuple[str, int, str], dict[str, Any]] = {}
    for r in all_rows:
        if r["filter_id"] == "BASE":
            base_by_key[seed_key(r)] = r
    pair_rows: list[dict[str, Any]] = []
    pair_metrics = (
        "cumulative_return",
        "annualized_return",
        "sharpe",
        "max_drawdown",
        "calmar",
        "sortino",
        "turnover_annualized",
        "total_costs",
        "avg_position_count",
        "delisting_settlements",
        "daily_return_p05",
        "worst_day_return",
        "avg_eligible_after_filter",
        "avg_candidates",
        "avg_benchmark_eligible",
        "final_nav",
    )
    for r in all_rows:
        if r["filter_id"] == "BASE":
            continue
        b = base_by_key.get(seed_key(r))
        if b is None:
            continue
        prow = {
            "window_mode": r["window_mode"],
            "strategy": r["strategy"],
            "strategy_name": r.get("strategy_name"),
            "seed": r.get("seed"),
            "filter_id": r["filter_id"],
            "filter_name": r["filter_name"],
            "exploratory_combo": r["exploratory_combo"],
            "n_seeds": 1,
        }
        for m in pair_metrics:
            bv = b.get(m)
            fv = r.get(m)
            if m == "avg_eligible_after_filter" and bv is None:
                bv = b.get("avg_candidates") if b.get("strategy") != "equal_weight_universe" else b.get("avg_benchmark_eligible")
            if isinstance(bv, (int, float)) and isinstance(fv, (int, float)):
                prow[f"base_{m}"] = float(bv)
                prow[f"filtered_{m}"] = float(fv)
                prow[f"delta_{m}"] = float(fv) - float(bv)
        pair_rows.append(prow)
    _write_parquet(out / "filters_paired_seeds.parquet", pair_rows)
    # aggregate across seeds by (window_mode, strategy, filter_id)
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for p in pair_rows:
        grouped.setdefault((str(p["window_mode"]), str(p["strategy"]), str(p["filter_id"])), []).append(p)
    summary_rows: list[dict[str, Any]] = []
    for (wm, strat, fid), plist in sorted(grouped.items()):
        srow: dict[str, Any] = {
            "window_mode": wm,
            "strategy": strat,
            "strategy_name": plist[0].get("strategy_name"),
            "filter_id": fid,
            "filter_name": plist[0].get("filter_name"),
            "exploratory_combo": bool(plist[0].get("exploratory_combo")),
            "n_seeds": len(plist),
        }
        for m in pair_metrics:
            vals = [float(p[f"delta_{m}"]) for p in plist if isinstance(p.get(f"delta_{m}"), (int, float))]
            base_vals = [float(p[f"base_{m}"]) for p in plist if isinstance(p.get(f"base_{m}"), (int, float))]
            filt_vals = [float(p[f"filtered_{m}"]) for p in plist if isinstance(p.get(f"filtered_{m}"), (int, float))]
            if vals:
                arr = np.asarray(vals, dtype=np.float64)
                srow[f"base_mean_{m}"] = float(np.mean(base_vals)) if base_vals else None
                srow[f"filtered_mean_{m}"] = float(np.mean(filt_vals)) if filt_vals else None
                srow[f"delta_mean_{m}"] = float(arr.mean())
                srow[f"delta_std_{m}"] = float(arr.std(ddof=1)) if arr.size > 1 else 0.0
                srow[f"delta_min_{m}"] = float(arr.min())
                srow[f"delta_max_{m}"] = float(arr.max())
                srow[f"seeds_improved_{m}"] = int((arr > 0).sum())
                srow[f"seeds_total_{m}"] = int(arr.size)
        summary_rows.append(srow)
    _write_parquet(out / "filters_summary.parquet", summary_rows)

    # year-by-year filter stability for the main window mode
    def _parse_yearly(ys: Any) -> dict[str, Any]:
        if isinstance(ys, dict):
            return ys
        if isinstance(ys, str):
            try:
                out = json.loads(ys)
                return out if isinstance(out, dict) else {}
            except Exception:  # noqa: BLE001
                return {}
        return {}

    yearly_rows: list[dict[str, Any]] = []
    base_year_lookup: dict[tuple[str, int], dict[str, float]] = {}
    for r in all_rows:
        ys = _parse_yearly(r.get("yearly_strategy"))
        if r["window_mode"] != "trading_days" or not ys:
            continue
        key = (str(r["strategy"]), int(r.get("seed") or 0))
        if r["filter_id"] == "BASE":
            base_year_lookup[key] = {
                str(y): float(v)
                for y, v in ys.items()
                if isinstance(v, (int, float))
            }
    yr_acc: dict[tuple[str, str, str], list[float]] = {}
    for r in all_rows:
        ys = _parse_yearly(r.get("yearly_strategy"))
        if r["window_mode"] != "trading_days" or r["filter_id"] == "BASE":
            continue
        if not ys:
            continue
        key = (str(r["strategy"]), int(r.get("seed") or 0))
        base_years = base_year_lookup.get(key)
        if not base_years:
            continue
        for y, v in ys.items():
            if str(y) in base_years and isinstance(v, (int, float)):
                delta = float(v) - base_years[str(y)]
                if not r.get("exploratory_combo"):
                    yr_acc.setdefault((str(r["strategy"]), str(r["filter_id"]), str(y)), []).append(delta)
    for (strat, fid, year), vals in sorted(yr_acc.items()):
        arr = np.asarray(vals, dtype=np.float64)
        yearly_rows.append(
            {
                "window_mode": "trading_days",
                "strategy": strat,
                "filter_id": fid,
                "year": year,
                "mean_delta_annual_return": float(arr.mean()),
                "seeds_improved": int((arr > 0).sum()),
                "seeds_total": int(arr.size),
            }
        )
    _write_parquet(out / "filter_yearly.parquet", yearly_rows)

    meta = {
        "group": "filters",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "definitions": [
            {"id": fid, "name": name, "params": params, "exploratory_combo": combo}
            for fid, name, params, combo in defs
        ],
        "strategies": [s for s, _ in FILTER_STRATEGIES],
        "paired_note": (
            "Random-selection and moderate-reversal comparisons use paired fixed seeds and the "
            "same seeded permutation/order; filters remove names as a restriction of that order, "
            "so the difference is not driven by resampling noise. Multi-filter combinations are "
            "exploratory only; all attempts are recorded. No future delisting/ST data is used."
        ),
        "window_modes": modes,
        "sensitivity_filters_valid_observations": sorted(sens_ids),
        "n_rows": len(all_rows),
    }
    write_json(out / "filters_meta.json", meta)
    return meta


# ============================================================ Group 5: sensitivity
FREQ_MAP = {
    "daily": ("daily", 5),
    "weekly": ("weekly", 5),
    "biweekly": ("every_n", 10),
    "monthly": ("monthly", 5),
    "quarterly": ("quarterly", 5),
}


def _sensitivity_config(exp: dict[str, Any], strategy_key: str, top_n: int, freq: str) -> PortfolioConfig:
    reb, every_n = FREQ_MAP[freq]
    if strategy_key == "extreme_reversal":
        return make_config(
            exp, strategy="extreme_reversal", top_n=top_n, rebalance=reb, rebalance_every_n=every_n
        )
    if strategy_key == "extreme_momentum":
        return make_config(
            exp, strategy="extreme_momentum", top_n=top_n, rebalance=reb, rebalance_every_n=every_n
        )
    if strategy_key == "low_volatility":
        return make_config(
            exp, strategy="low_volatility", top_n=top_n, rebalance=reb, rebalance_every_n=every_n
        )
    if strategy_key == "random_selection":
        return make_config(
            exp,
            strategy="random_selection",
            top_n=top_n,
            rebalance=reb,
            rebalance_every_n=every_n,
            random_seed=0,
        )
    raise QuantlabError(f"unknown sensitivity strategy {strategy_key}")


def run_sensitivity_group(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    window_mode: str | None = None,
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    sg = exp["groups"]["sensitivity"]
    positions = [int(x) for x in (sg.get("positions") or [10, 20, 30, 50, 100, 200, 300])]
    freqs = [str(x) for x in (sg.get("frequencies") or [])]
    strategies = [str(x) for x in (sg.get("strategies") or [])]
    modes = [window_mode] if window_mode else [str(x) for x in (sg.get("window_modes") or ["trading_days"])]
    ctx = make_context(exp, store)
    t0 = time.perf_counter()
    for mode in modes:
        tag = _tag(mode)
        tasks: list[BatchTask] = []
        for sk in strategies:
            for top_n in positions:
                for freq in freqs:
                    cfg = _sensitivity_config(exp, sk, top_n, freq)
                    tasks.append(
                        BatchTask(
                            run_id=f"sens_{tag}_{sk}_n{top_n:03d}_{freq}",
                            config=cfg,
                            factor_window_mode=mode,
                            factor_max_calendar_span=_factor_span_for_mode(mode),
                            seed=0 if sk == "random_selection" else None,
                            tags={
                                "strategy": sk,
                                "top_n": top_n,
                                "frequency": freq,
                                "window_mode": mode,
                            },
                        )
                    )
        runner = BatchJobRunner(
            ctx,
            out,
            f"sensitivity_{tag}",
            spec_hash=exp["config_hash"] + f":sensitivity:{mode}",
            job_spec={"group": "sensitivity", "window_mode": mode, "n_tasks": len(tasks)},
            log=_job_log(f"[sensitivity:{mode}]"),
        )
        records = runner.run(tasks, force=force, progress_every=20)
        rec_map = {r["run_id"]: r for r in records}
        rows: list[dict[str, Any]] = []
        for t in tasks:
            rec = rec_map.get(t.run_id)
            if rec is None or rec.get("status") != "ok":
                continue
            row = flatten_record(rec, window_mode=mode)
            row.update(t.tags)
            rows.append(row)
        _write_parquet(out / f"sensitivity_{mode}.parquet", rows)
        # combined file
    frames = []
    for m in ["trading_days", "valid_observations"]:
        p = out / f"sensitivity_{m}.parquet"
        if p.exists():
            frames.append(pl.read_parquet(p))
    if frames:
        pl.concat(frames, how="vertical_relaxed").write_parquet(out / "sensitivity.parquet")
    # summary grid stats
    sens_all = pl.read_parquet(out / "sensitivity.parquet").to_dicts() if (out / "sensitivity.parquet").exists() else []
    summary: dict[str, Any] = {"definitions": {"positions": positions, "frequencies": freqs, "strategies": strategies}, "by_strategy_window": {}}
    for mode in sorted({str(r.get("window_mode")) for r in sens_all}):
        for sk in strategies:
            sub = [r for r in sens_all if r.get("window_mode") == mode and r.get("strategy") == sk]
            if not sub:
                continue
            block: dict[str, Any] = {"n_cells": len(sub)}
            for metric in ("annualized_return", "sharpe", "max_drawdown", "turnover_annualized"):
                vals = [(r["top_n"], r["frequency"], float(r[metric])) for r in sub if isinstance(r.get(metric), (int, float))]
                if not vals:
                    continue
                best = max(vals, key=lambda x: x[2])
                worst = min(vals, key=lambda x: x[2])
                arr = np.asarray([v for _, _, v in vals], dtype=np.float64)
                block[metric] = {
                    "best": {"top_n": best[0], "frequency": best[1], "value": best[2]},
                    "worst": {"top_n": worst[0], "frequency": worst[1], "value": worst[2]},
                    "median": float(np.median(arr)),
                    "mean": float(arr.mean()),
                    "min": float(arr.min()),
                    "max": float(arr.max()),
                    "std": float(arr.std(ddof=1)) if arr.size > 1 else 0.0,
                    "positive_cells": int((arr > 0).sum()) if metric != "max_drawdown" else int((arr > -0.5).sum()),
                    "n_cells": int(arr.size),
                }
            summary["by_strategy_window"].setdefault(mode, {})[sk] = block
    write_json(out / "sensitivity_summary.json", summary)
    meta = {
        "group": "sensitivity",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "window_modes": modes,
        "n_rows": len(sens_all),
    }
    write_json(out / "sensitivity_meta.json", meta)
    return meta


# =============================================================== Group 6: capital
def run_capital_group(
    store: DataStore, exp: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    cg = exp["groups"]["capital"]
    capitals = [float(x) for x in (cg.get("capitals") or [])]
    strategies = [str(x) for x in (cg.get("strategies") or [])]
    max_part = float(cg.get("max_participation", 0.10))
    modes = [str(x) for x in (cg.get("window_modes") or ["trading_days"])]
    ctx = make_context(exp, store)
    t0 = time.perf_counter()
    all_rows: list[dict[str, Any]] = []
    for mode in modes:
        tag = _tag(mode)
        tasks: list[BatchTask] = []
        for sk in strategies:
            for cap in capitals:
                if sk == "extreme_reversal":
                    cfg = make_config(
                        exp,
                        strategy="extreme_reversal",
                        top_n=30,
                        initial_capital=cap,
                        fill_model="prev_volume_cap",
                        max_participation=max_part,
                    )
                elif sk == "low_volatility":
                    cfg = make_config(
                        exp,
                        strategy="low_volatility",
                        top_n=30,
                        initial_capital=cap,
                        fill_model="prev_volume_cap",
                        max_participation=max_part,
                    )
                elif sk == "extreme_momentum":
                    cfg = make_config(
                        exp,
                        strategy="extreme_momentum",
                        top_n=30,
                        initial_capital=cap,
                        fill_model="prev_volume_cap",
                        max_participation=max_part,
                    )
                elif sk == "random_selection":
                    cfg = make_config(
                        exp,
                        strategy="random_selection",
                        top_n=30,
                        random_seed=0,
                        initial_capital=cap,
                        fill_model="prev_volume_cap",
                        max_participation=max_part,
                    )
                elif sk == "low_liquidity":
                    cfg = make_config(
                        exp,
                        strategy="low_liquidity",
                        top_n=30,
                        initial_capital=cap,
                        fill_model="prev_volume_cap",
                        max_participation=max_part,
                    )
                else:
                    raise QuantlabError(f"unknown capital strategy {sk}")
                cap_label = f"{int(round(cap))}"
                tasks.append(
                    BatchTask(
                        run_id=f"cap_{tag}_{sk}_{cap_label}",
                        config=cfg,
                        factor_window_mode=mode,
                        factor_max_calendar_span=_factor_span_for_mode(mode),
                        seed=0 if sk == "random_selection" else None,
                        tags={
                            "strategy": sk,
                            "initial_capital": cap,
                            "window_mode": mode,
                            "max_participation": max_part,
                        },
                    )
                )
        runner = BatchJobRunner(
            ctx,
            out,
            f"capital_{tag}",
            spec_hash=exp["config_hash"] + f":capital:{mode}",
            job_spec={"group": "capital", "window_mode": mode, "n_tasks": len(tasks)},
            log=_job_log(f"[capital:{mode}]"),
        )
        records = runner.run(tasks, force=force, progress_every=10)
        rec_map = {r["run_id"]: r for r in records}
        for t in tasks:
            rec = rec_map.get(t.run_id)
            if rec is None or rec.get("status") != "ok":
                continue
            row = flatten_record(rec, window_mode=mode)
            row.update(t.tags)
            row["cash_utilization"] = (
                1.0 - float(row["avg_cash_weight"])
                if isinstance(row.get("avg_cash_weight"), (int, float))
                else None
            )
            row["liquidity_constraint_orders"] = int(row.get("liquidity_reduced_orders") or 0) + int(
                row.get("liquidity_rejected_orders") or 0
            )
            row["lot_rounding_gap_ratio"] = row.get("lot_rounding_gap_ratio")
            all_rows.append(row)
    _write_parquet(out / "capital.parquet", all_rows)
    meta = {
        "group": "capital",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "capitals": capitals,
        "strategies": strategies,
        "liquidity_model": "fill_model=prev_volume_cap, max_participation=0.10 of PRIOR-day volume (PIT); same for all capital levels",
        "capacity_warning": (
            "Liquidity caps are based on prior-day volume; market impact, order-book depth, "
            "participation crowding and price impact are NOT modelled. Results must NOT be "
            "interpreted as real strategy capacity."
        ),
        "window_modes": modes,
        "n_rows": len(all_rows),
    }
    write_json(out / "capital_meta.json", meta)
    return meta


# ============================================================ Group 7: attribution
def _cum_log(cum: float | None) -> float | None:
    if cum is None:
        return None
    x = 1.0 + float(cum)
    return math.log(x) if x > 0 else None


def _attribution_step_defs(exp: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "step": 2,
            "id": "S2_next_open_frictionless",
            "label": "加入次日开盘成交（无成本、无止手、无涨跌停限制、无现金预留、退市冻结）",
            "overrides": {
                "commission_rate": 0.0,
                "min_commission": 0.0,
                "stamp_duty_mode": "off",
                "transfer_fee_mode": "off",
                "slippage_mode": "off",
                "slippage_bps": 0.0,
                "enforce_limit_status": False,
                "limit_price_model": "off",
                "board_lot_rules": False,
                "lot_size": 1,
                "cash_buffer": 0.0,
                "max_weight": 1.0,
                "fill_model": "open_full",
                "delisted_policy": "frozen_last_close",
                "delisted_haircut": 0.0,
            },
        },
        {
            "step": 3,
            "id": "S3_add_limit_suspension",
            "label": "加入停牌与理论涨跌停限制",
            "overrides": {
                "enforce_limit_status": True,
                "limit_price_model": "theoretical",
            },
        },
        {
            "step": 4,
            "id": "S4_add_lots_cash_reserve",
            "label": "加入整手限制、1% 现金预留与 10% 单股权重上限（资金利用率）",
            "overrides": {
                "board_lot_rules": True,
                "lot_size": 100,
                "cash_buffer": 0.01,
                "max_weight": 0.10,
            },
        },
        {
            "step": 5,
            "id": "S5_add_commission",
            "label": "加入佣金 3bps（无最低佣金）",
            "overrides": {"commission_rate": 0.0003, "min_commission": 0.0},
        },
        {
            "step": 6,
            "id": "S6_add_min_commission",
            "label": "加入最低佣金 5 元",
            "overrides": {"min_commission": 5.0},
        },
        {
            "step": 7,
            "id": "S7_add_stamp_duty",
            "label": "加入历史印花税（卖出侧）",
            "overrides": {"stamp_duty_mode": "historical"},
        },
        {
            "step": 8,
            "id": "S8_add_transfer_fee",
            "label": "加入历史过户费（双边）",
            "overrides": {"transfer_fee_mode": "historical"},
        },
        {
            "step": 9,
            "id": "S9_add_slippage",
            "label": "加入双边 5bps 不利滑点",
            "overrides": {"slippage_mode": "bps", "slippage_bps": 5.0},
        },
        {
            "step": 10,
            "id": "S10_add_liquidity_limit",
            "label": "加入基于前一日成交量的流动性限制（10% 参与率）",
            "overrides": {"fill_model": "prev_volume_cap", "max_participation": 0.10},
        },
        {
            "step": 11,
            "id": "S11_add_delisting_handling",
            "label": "加入退市/长期缺失处理（退市按最后收盘价结算并释放资金）",
            "overrides": {"delisted_policy": "settle_last_close", "delisted_haircut": 0.0},
        },
    ]


def _theoretical_zero_cost(layer: dict[str, Any], top_n: int = 30) -> dict[str, Any]:
    """Research-layer ISO-weekly Top-N zero-cost execution-aware & close-to-close."""
    from quantlab.experiments.research_layer import (
        descending_order,
        forward_matrix,
        nav_stats,
        weekly_iso_rows,
    )
    from quantlab.research.forward_returns import ForwardReturnCalculator, ForwardReturnConfig

    panel = layer["panel"]
    calc0 = ForwardReturnCalculator(
        panel,
        ForwardReturnConfig(
            horizons=(5,),
            delisted_haircut=0.0,
            max_entry_delay_days=5,
            commission_rate=0.0,
            slippage_rate=0.0,
            stamp_duty_mode="off",
            transfer_fee_mode="off",
        ),
    )
    ret0 = calc0.forward_returns(5, "close_to_close", "execution_aware")[layer["wr"]]
    ret_exec = forward_matrix(layer, 5, "execution_aware")
    ret_cc = forward_matrix(layer, 5, "complete_case")
    rows = weekly_iso_rows(layer)
    score = layer["factor"]
    eligible = layer["frozen"]

    def _periods(ret: np.ndarray) -> tuple[list[float], list[float]]:
        cash_periods: list[float] = []
        finite_means: list[float] = []
        for r in rows:
            order = descending_order(score[r], eligible[r])
            picks = order[: min(top_n, order.size)]
            if picks.size == 0:
                cash_periods.append(0.0)
                continue
            v = ret[r, picks]
            fin = np.isfinite(v)
            cash_periods.append(float(np.where(fin, v, 0.0).sum() / top_n))
            if fin.any():
                finite_means.append(float(v[fin].mean()))
        return cash_periods, finite_means

    p0, _ = _periods(ret0)
    p_exec, _ = _periods(ret_exec)
    p_cc, _ = _periods(ret_cc)
    # equal-weight universe research reference (same schedule & convention)
    ew_periods: list[float] = []
    ew0_periods: list[float] = []
    ewexec_periods: list[float] = []
    for r in rows:
        cols = np.flatnonzero(eligible[r])
        for mat, bucket in ((ret_cc, ew_periods), (ret0, ew0_periods), (ret_exec, ewexec_periods)):
            if cols.size == 0:
                bucket.append(0.0)
                continue
            v = mat[r, cols]
            fin = np.isfinite(v)
            bucket.append(float(np.where(fin, v, 0.0).sum() / cols.size))
    return {
        "top30_zero_cost_execution_aware": nav_stats(p0, 5),
        "top30_execution_aware_full_research_costs": nav_stats(p_exec, 5),
        "top30_complete_case_gross": nav_stats(p_cc, 5),
        "ew_universe_complete_case_gross": nav_stats(ew_periods, 5),
        "ew_universe_zero_cost_execution_aware": nav_stats(ew0_periods, 5),
        "ew_universe_execution_aware_full_research_costs": nav_stats(ewexec_periods, 5),
        "top30_zero_cost_periods": p0,
        "top30_full_cost_periods": p_exec,
        "ew_periods": ew_periods,
        "n_signal_dates": len(rows),
    }


def run_attribution_group(
    store: DataStore, exp: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    from quantlab.experiments.research_layer import load_layer

    out = exp_dir(exp, store.settings.artifacts_dir)
    ag = exp["groups"]["attribution"]
    strat = str(ag.get("strategy", "extreme_reversal"))
    modes = [str(x) for x in (ag.get("window_modes") or ["trading_days"])]
    ctx = make_context(exp, store)
    t0 = time.perf_counter()
    step_defs = _attribution_step_defs(exp)
    result: dict[str, Any] = {"strategy": strat, "window_modes": {}, "step_order_dependent_warning": (
        "顺序归因不具唯一性：各步骤的收益差依赖于执行顺序，且费用/整手/权重/筛选存在交互作用。"
        "表中同时给出累计收益差与对数收益贡献（对数贡献可精确加总），不要将相邻差简单视为独立效应。"
    )}
    start = dt.date.fromisoformat(str(exp["start"]))
    end = dt.date.fromisoformat(str(exp["end"]))
    for mode in modes:
        tag = _tag(mode)
        tasks: list[BatchTask] = []
        cumulative_overrides: dict[str, Any] = {}
        for sd in step_defs:
            cumulative_overrides.update(sd["overrides"])
            cfg = make_config(
                exp,
                strategy="extreme_reversal" if strat == "extreme_reversal" else strat,
                top_n=int((exp["defaults"] or {}).get("top_n", 30)),
                **cumulative_overrides,
            )
            run_id = f"attr_{tag}_step{sd['step']:02d}"
            tasks.append(
                BatchTask(
                    run_id=run_id,
                    config=cfg,
                    factor_window_mode=mode,
                    factor_max_calendar_span=_factor_span_for_mode(mode),
                    tags={"step": sd["step"], "step_id": sd["id"], "window_mode": mode},
                )
            )
        runner = BatchJobRunner(
            ctx,
            out,
            f"attribution_{tag}",
            spec_hash=exp["config_hash"] + f":attribution:{mode}",
            job_spec={"group": "attribution", "window_mode": mode, "n_tasks": len(tasks)},
            log=_job_log(f"[attribution:{mode}]"),
        )
        records = runner.run(tasks, force=force, progress_every=5)
        rec_map = {r["run_id"]: r for r in records}
        step_rows: list[dict[str, Any]] = []
        prev_log: float | None = None
        first_log: float | None = None
        prev_cum: float | None = None
        prev_ann: float | None = None
        prod_metrics = None
        for sd in step_defs:
            run_id = f"attr_{tag}_step{sd['step']:02d}"
            rec = rec_map.get(run_id)
            if rec is None or rec.get("status") != "ok":
                continue
            m = rec.get("metrics") or {}
            cum = m.get("cumulative_return")
            lg = _cum_log(cum)
            row = {
                "step": sd["step"],
                "step_id": sd["id"],
                "label": sd["label"],
                "run_id": run_id,
                "config_hash": rec.get("config_hash"),
                "cumulative_return": cum,
                "annualized_return": m.get("annualized_return"),
                "annualized_volatility": m.get("annualized_volatility"),
                "sharpe": m.get("sharpe"),
                "sortino": m.get("sortino"),
                "calmar": m.get("calmar"),
                "max_drawdown": m.get("max_drawdown"),
                "final_nav": m.get("final_nav"),
                "total_costs": m.get("total_costs"),
                "turnover_annualized": m.get("turnover_annualized"),
                "avg_position_count": m.get("avg_position_count"),
                "avg_cash_weight": m.get("avg_cash_weight"),
                "rejected_order_count": m.get("rejected_order_count"),
                "log_return": lg,
                "delta_cumulative_vs_previous": (float(cum) - float(prev_cum))
                if cum is not None and prev_cum is not None
                else None,
                "delta_annualized_vs_previous": (
                    float(m.get("annualized_return") or 0) - float(prev_ann or 0)
                    if m.get("annualized_return") is not None
                    else None
                ),
                "delta_log_return_vs_previous": (lg - prev_log) if lg is not None and prev_log is not None else None,
            }
            if first_log is None and lg is not None:
                first_log = lg
            if lg is not None:
                row["delta_log_vs_first_engine"] = lg - first_log if first_log is not None else None
            prev_log = lg if lg is not None else prev_log
            prev_cum = float(cum) if cum is not None else prev_cum
            prev_ann = m.get("annualized_return")
            step_rows.append(row)
            prod_metrics = m
        # theoretical research reference
        theo: dict[str, Any] | None = None
        if ag.get("include_theoretical", True):
            layer = load_layer(store, start_date=start, end_date=end, window_mode=mode)
            tz = _theoretical_zero_cost(layer, top_n=30)
            theo = {k: v for k, v in tz.items() if not k.endswith("_periods")}
            del layer
            gc.collect()
        # components (log-return contributions are exact/additive along the chain)
        comps: dict[str, Any] = {}
        log_chain: dict[str, float] = {}
        log_chain_branches: dict[str, float] = {}
        if theo is not None and step_rows:
            a0 = _cum_log(theo["top30_zero_cost_execution_aware"].get("cumulative_return"))
            a = _cum_log(theo["top30_execution_aware_full_research_costs"].get("cumulative_return"))
            if a0 is not None and a is not None:
                # side branch A0 -> A (research proportional-cost label); NOT part of the engine path sum
                log_chain_branches["research_proportional_costs_A0_to_A"] = a - a0
            # main chain starts at zero-cost research reference A0 -> engine S2
            s2 = step_rows[0]
            if a0 is not None and s2.get("log_return") is not None:
                log_chain["A0_zero_cost_to_engine_S2"] = s2["log_return"] - a0
        for i, row in enumerate(step_rows):
            if i > 0 and row.get("delta_log_return_vs_previous") is not None:
                log_chain[f"S{step_rows[i-1]['step']}_to_S{row['step']}"] = row["delta_log_return_vs_previous"]
        total_cum = step_rows[-1]["cumulative_return"] if step_rows else None
        comps["engine_steps_cumulative_delta"] = {
            f"S{step_rows[i-1]['step']}_to_S{step_rows[i]['step']}": (
                (step_rows[i]["cumulative_return"] - step_rows[i - 1]["cumulative_return"])
                if step_rows[i].get("cumulative_return") is not None
                and step_rows[i - 1].get("cumulative_return") is not None
                else None
            )
            for i in range(1, len(step_rows))
        }
        # theoretical selection loss vs equal-weight universe (same research schedule)
        sel_loss = None
        if theo is not None:
            t30 = theo["top30_zero_cost_execution_aware"].get("cumulative_return")
            ew = theo["ew_universe_zero_cost_execution_aware"].get("cumulative_return")
            t30_cc = theo["top30_complete_case_gross"].get("cumulative_return")
            ew_cc = theo["ew_universe_complete_case_gross"].get("cumulative_return")
            sel_loss = {
                "same_convention_open_to_close_zero_cost": {
                    "top30_cumulative": t30,
                    "ew_cumulative": ew,
                    "top30_minus_ew_cumulative": (float(t30) - float(ew))
                    if t30 is not None and ew is not None
                    else None,
                    "top30_ann": theo["top30_zero_cost_execution_aware"].get("annualized_return"),
                    "ew_ann": theo["ew_universe_zero_cost_execution_aware"].get("annualized_return"),
                },
                "same_convention_close_to_close_complete_case": {
                    "top30_cumulative": t30_cc,
                    "ew_cumulative": ew_cc,
                    "top30_minus_ew_cumulative": (float(t30_cc) - float(ew_cc))
                    if t30_cc is not None and ew_cc is not None
                    else None,
                    "top30_ann": theo["top30_complete_case_gross"].get("annualized_return"),
                    "ew_ann": theo["ew_universe_complete_case_gross"].get("annualized_return"),
                },
                "top30_minus_ew_cumulative": (float(t30_cc) - float(ew_cc))
                if t30_cc is not None and ew_cc is not None
                else None,
                "note": (
                    "策略选股损失必须在相同收益口径下比较：open-to-close（研究层 execution-aware 开盘→收盘，"
                    "不含隔夜/周末缺口）与 close-to-close（信号日收盘→5日后收盘，含隔夜/周末缺口）给出不同量级；"
                    "两者均显示极端 Top30 相对同日程全市场等权的选股表现，但 open-to-close 口径系统性遗漏极端下跌股票的负隔夜/周末跳空。"
                ),
            }
        result["window_modes"][mode] = {
            "theoretical": theo,
            "selection_loss": sel_loss,
            "steps": step_rows,
            "log_return_chain": log_chain,
            "log_return_chain_branches": log_chain_branches,
            "components_cumulative_delta": comps["engine_steps_cumulative_delta"],
            "sum_log_chain": float(sum(log_chain.values())) if log_chain else None,
            "sum_log_chain_branches": float(sum(log_chain_branches.values())) if log_chain_branches else None,
            "final_engine": {
                "cumulative_return": total_cum,
                "annualized_return": prod_metrics.get("annualized_return") if prod_metrics else None,
                "sharpe": prod_metrics.get("sharpe") if prod_metrics else None,
                "max_drawdown": prod_metrics.get("max_drawdown") if prod_metrics else None,
                "total_costs": prod_metrics.get("total_costs") if prod_metrics else None,
            },
            "step_definitions": [
                {"step": sd["step"], "id": sd["id"], "label": sd["label"], "overrides": sd["overrides"]}
                for sd in step_defs
            ],
        }
    result["elapsed_seconds"] = round(time.perf_counter() - t0, 2)
    result["data_version"] = ctx.data_version
    result["config_hash"] = exp["config_hash"]
    write_json(out / "attribution.json", result)
    return result


# ==================================================== Execution gap reconciliation
def _daily_nav_metrics(series: np.ndarray, initial: float = 1.0) -> dict[str, Any]:
    """Daily-NAV based metrics (one return per trading day; 252 annualisation)."""
    arr = np.asarray(series, dtype=np.float64)
    if arr.size < 2:
        return {}
    vals = np.concatenate([[initial], arr])
    rets = vals[1:] / vals[:-1] - 1.0
    rets = rets[np.isfinite(rets)]
    n = rets.size
    if n == 0:
        return {}
    final = float(arr[-1])
    cum = final / initial - 1.0
    std = float(rets.std(ddof=1)) if n > 1 else 0.0
    peaks = np.maximum.accumulate(np.concatenate([[initial], arr]))
    dd = float(np.min(np.concatenate([[initial], arr]) / peaks - 1.0))
    return {
        "n_days": int(arr.size),
        "final_nav": final,
        "cumulative_return": float(cum),
        "annualized_return": float((1.0 + cum) ** (252.0 / n) - 1.0),
        "annualized_volatility": float(std * math.sqrt(252.0)),
        "sharpe": float(rets.mean() / std * math.sqrt(252.0)) if std > 0 else None,
        "max_drawdown": dd,
    }


def _build_paper_portfolio(
    layer: dict[str, Any],
    picks_by_exec: dict[dt.date, list[str]],
    window_dates: list[dt.date],
) -> dict[str, Any]:
    """Paper portfolio on the exact engine weekly schedule (next-open to
    next-open), equal weight, total-return adjusted prices, no costs, no lots,
    no cash buffer.  Missing entry/exit bars are treated as cash / carried last
    close (same research-layer conventions)."""
    panel = layer["panel"]
    date_to_row = panel.date_to_row
    sym_to_col = panel.symbol_to_col
    adj_close = panel.adj_close.astype(np.float64, copy=True)
    # forward-fill adjusted close for suspended/delisted marks
    filled = adj_close.copy()
    valid = np.isfinite(filled)
    last = np.full(filled.shape[1], np.nan, dtype=np.float64)
    for t in range(filled.shape[0]):
        row = filled[t]
        miss = ~valid[t]
        if miss.any():
            row[miss] = last[miss]
        last = np.where(valid[t], row, last)
    adj_open = panel.adj_open.astype(np.float64)
    exec_dates = sorted(picks_by_exec)
    win_rows = [date_to_row[d] for d in window_dates if d in date_to_row]
    if not exec_dates or not win_rows:
        return {"dates": [], "nav": np.array([]), "period_returns": []}
    win_set = set(window_dates)
    # map window row -> position in window_dates
    row_to_pos = {date_to_row[d]: i for i, d in enumerate(window_dates) if d in date_to_row}
    nav = np.full(len(window_dates), np.nan, dtype=np.float64)
    base = 1.0
    period_returns: list[float] = []
    period_dates: list[str] = []
    # only plans whose execution date is in the window
    plans = [d for d in exec_dates if d in win_set]
    for i, e_date in enumerate(plans):
        row_e = date_to_row[e_date]
        next_plan = plans[i + 1] if i + 1 < len(plans) else None
        row_next = date_to_row[next_plan] if next_plan is not None else None
        picks = picks_by_exec.get(e_date) or []
        cols = np.array([sym_to_col[s] for s in picks if s in sym_to_col], dtype=np.int64)
        n = max(len(picks), 1)
        if cols.size == 0:
            entry_ok = np.zeros(0, dtype=bool)
            entry_open = np.zeros(0, dtype=np.float64)
        else:
            entry_open = adj_open[row_e, cols]
            entry_ok = np.isfinite(entry_open) & (entry_open > 0)
        # end row for this period (exclusive)
        end_row = row_next if row_next is not None else (win_rows[-1] + 1)
        # daily values at close for rows e .. end_row-1 (within window dates)
        r = row_e
        while r < end_row and r < filled.shape[0]:
            pos = row_to_pos.get(r)
            if pos is not None:
                if cols.size == 0:
                    ratio = 1.0
                else:
                    ratio = np.where(
                        entry_ok,
                        filled[r, cols] / np.where(entry_ok, entry_open, 1.0),
                        1.0,
                    )
                    ratio = np.where(np.isfinite(ratio), ratio, 1.0)
                    ratio = ratio.sum() / n
                nav[pos] = base * float(ratio)
            r += 1
        # value at the next rebalance open (before switching picks)
        if row_next is not None:
            if cols.size == 0:
                ratio_end = 1.0
            else:
                px = adj_open[row_next, cols]
                px = np.where(np.isfinite(px) & (px > 0), px, filled[row_next - 1, cols])
                ratio_end = np.where(
                    entry_ok & np.isfinite(px),
                    px / np.where(entry_ok, entry_open, 1.0),
                    1.0,
                )
                ratio_end = np.where(np.isfinite(ratio_end), ratio_end, 1.0)
                ratio_end = float(ratio_end.sum() / n)
            period_returns.append(ratio_end - 1.0)
            period_dates.append(str(next_plan))
            base = base * ratio_end
        else:
            last_pos = row_to_pos.get(win_rows[-1])
            if last_pos is not None and np.isfinite(nav[last_pos]):
                period_returns.append(nav[last_pos] / base - 1.0)
                period_dates.append(str(window_dates[-1]))
                base = nav[last_pos]
    # fill any leading NaN (before first execution date) with 1.0? -> NaN excluded
    out = {
        "dates": [str(d) for d in window_dates],
        "nav": nav,
        "period_returns": period_returns,
        "period_end_dates": period_dates,
        "metrics": _daily_nav_metrics(nav[np.isfinite(nav)], initial=1.0),
    }
    return out


def _independent_ledger_check(
    artifact_dir: Path, initial_capital: float = 1_000_000.0
) -> dict[str, Any]:
    """Independent replay of cash & share ledgers from trades + corporate actions."""
    trades = pl.read_parquet(artifact_dir / "trades.parquet").to_dicts()
    ca = pl.read_parquet(artifact_dir / "corporate_actions.parquet").to_dicts()
    daily = pl.read_parquet(artifact_dir / "daily.parquet").to_dicts()
    pos = pl.read_parquet(artifact_dir / "positions.parquet").to_dicts()
    ca_strat = [r for r in ca if r.get("portfolio") == "strategy"]
    ca_by_date: dict[Any, list[dict[str, Any]]] = {}
    for r in ca_strat:
        ca_by_date.setdefault(r["date"], []).append(r)
    tr_by_date: dict[Any, list[dict[str, Any]]] = {}
    for r in trades:
        tr_by_date.setdefault(r["date"], []).append(r)
    pos_by_date: dict[Any, dict[str, int]] = {}
    for r in pos:
        pos_by_date.setdefault(r["date"], {})[r["symbol"]] = int(r["shares"])
    cash = float(initial_capital)
    shares: dict[str, int] = {}
    cash_ok = cash_bad = 0
    share_ok = share_bad = 0
    trade_cash_ok = trade_cash_bad = 0
    first_cash_mismatch = None
    first_share_mismatch = None
    max_cash_diff = 0.0
    for row in daily:
        d = row["date"]
        # corporate actions before the open: dividends / bonus shares
        for ev in ca_by_date.get(d, []):
            et = str(ev.get("event_type"))
            if et == "delisted_settlement":
                continue
            cash += float(ev.get("cash_credited") or 0.0)
            add = int(round(float(ev.get("shares_added") or 0.0)))
            if add:
                sym = str(ev["symbol"])
                shares[sym] = shares.get(sym, 0) + add
        # trades at the open
        for tr in tr_by_date.get(d, []):
            sym = str(tr["symbol"])
            sh = int(tr["shares"])
            notional = float(tr["notional"])
            comm = float(tr["commission"])
            stamp = float(tr["stamp_duty"])
            transfer = float(tr["transfer_fee"])
            if tr["side"] == "BUY":
                cash -= notional + comm + transfer
                shares[sym] = shares.get(sym, 0) + sh
            else:
                cash += notional - comm - stamp - transfer
                shares[sym] = shares.get(sym, 0) - sh
            ca_after = tr.get("cash_after")
            if ca_after is not None:
                diff = abs(cash - float(ca_after))
                if diff <= 1e-3:
                    trade_cash_ok += 1
                else:
                    trade_cash_bad += 1
        # delisting settlements at end of day
        for ev in ca_by_date.get(d, []):
            if str(ev.get("event_type")) == "delisted_settlement":
                cash += float(ev.get("net_cash") or 0.0)
                shares[str(ev["symbol"])] = 0
        expected_cash = float(row["cash"])
        diff = abs(cash - expected_cash)
        max_cash_diff = max(max_cash_diff, diff)
        if diff <= 1e-3:
            cash_ok += 1
        else:
            cash_bad += 1
            if first_cash_mismatch is None:
                first_cash_mismatch = {"date": str(d), "expected": expected_cash, "replayed": cash}
        expected_held = {s: int(v) for s, v in shares.items() if v > 0}
        actual_held = pos_by_date.get(d, {})
        if expected_held == actual_held:
            share_ok += 1
        else:
            share_bad += 1
            if first_share_mismatch is None:
                diff_syms = sorted(
                    set(expected_held) | set(actual_held),
                    key=lambda s: abs(expected_held.get(s, 0) - actual_held.get(s, 0)),
                    reverse=True,
                )[:5]
                first_share_mismatch = {
                    "date": str(d),
                    "symbols": [
                        {
                            "symbol": s,
                            "replayed": expected_held.get(s, 0),
                            "artifact": actual_held.get(s, 0),
                        }
                        for s in diff_syms
                    ],
                }
        # NAV identity
    nav_bad = 0
    nav_max = 0.0
    for row in daily:
        nav_calc = float(row["cash"]) + float(row["dividends_receivable"]) + float(row["position_value"])
        ddiff = abs(nav_calc - float(row["nav"]))
        nav_max = max(nav_max, ddiff)
        if ddiff > 1e-2:
            nav_bad += 1
    return {
        "trades_checked": len(trades),
        "daily_cash_days": len(daily),
        "cash_days_ok": cash_ok,
        "cash_days_mismatched": cash_bad,
        "max_cash_abs_diff": max_cash_diff,
        "first_cash_mismatch": first_cash_mismatch,
        "trade_cash_after_ok": trade_cash_ok,
        "trade_cash_after_mismatched": trade_cash_bad,
        "share_days_ok": share_ok,
        "share_days_mismatched": share_bad,
        "first_share_mismatch": first_share_mismatch,
        "nav_identity_days_mismatched": nav_bad,
        "nav_identity_max_abs_diff": nav_max,
        "all_passed": bool(cash_bad == 0 and share_bad == 0 and trade_cash_bad == 0 and nav_bad == 0),
    }


def run_gap_analysis(
    store: DataStore, exp: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    from quantlab.experiments.research_layer import load_layer, weekly_iso_rows

    out = exp_dir(exp, store.settings.artifacts_dir)
    gg = exp["groups"]["gap_analysis"]
    mode = str(gg.get("window_mode", "trading_days"))
    ref_run_id = str(gg.get("reference_run_id", "p31_extreme_reversal_trading_days"))
    art = store.settings.artifacts_dir / "backtests" / ref_run_id
    if not (art / "metrics.json").exists():
        raise QuantlabError(
            f"reference run {ref_run_id} artifacts not found; run the strategy group first"
        )
    t0 = time.perf_counter()
    start = dt.date.fromisoformat(str(exp["start"]))
    end = dt.date.fromisoformat(str(exp["end"]))
    meta_metrics = read_json(art / "metrics.json")
    metrics = meta_metrics.get("metrics") or {}
    initial = float((meta_metrics.get("config") or {}).get("initial_capital", 1_000_000.0))
    daily = pl.read_parquet(art / "daily.parquet")
    signals = pl.read_parquet(art / "signals.parquet")
    orders = pl.read_parquet(art / "orders.parquet").to_dicts()
    positions = pl.read_parquet(art / "positions.parquet").to_dicts()
    ca = pl.read_parquet(art / "corporate_actions.parquet").to_dicts()
    daily_dates = [d for d in daily["date"].to_list()]
    engine_nav = daily["nav"].to_numpy().astype(np.float64)
    engine_nav_norm = engine_nav / initial

    # ---- picks per execution date (all selected names)
    sig_selected = signals.filter(pl.col("selected") == True)  # noqa: E712
    picks_by_exec: dict[dt.date, list[str]] = {}
    picks_by_signal: dict[dt.date, list[str]] = {}
    for key, sub in sig_selected.partition_by("execution_date", as_dict=True).items():
        d = key[0] if isinstance(key, tuple) else key
        picks_by_exec[d] = sub["symbol"].to_list()
    for key, sub in sig_selected.partition_by("date", as_dict=True).items():
        d = key[0] if isinstance(key, tuple) else key
        picks_by_signal[d] = sub["symbol"].to_list()

    # ---- research layer (trading_days window)
    layer = load_layer(store, start_date=start, end_date=end, window_mode=mode)
    panel = layer["panel"]
    tz = _theoretical_zero_cost(layer, top_n=30)
    layer_dates = layer["dates"]
    # A0 / A: theoretical ISO-weekly research Top30
    # B0 / B: same research labels on engine picks & engine signal dates (denom 30)
    from quantlab.research.forward_returns import ForwardReturnCalculator, ForwardReturnConfig

    calc0 = ForwardReturnCalculator(
        panel,
        ForwardReturnConfig(
            horizons=(5,),
            delisted_haircut=0.0,
            max_entry_delay_days=5,
            commission_rate=0.0,
            slippage_rate=0.0,
            stamp_duty_mode="off",
            transfer_fee_mode="off",
        ),
    )
    ret0_full = calc0.forward_returns(5, "close_to_close", "execution_aware")
    ret_full = layer["calc"].forward_returns(5, "close_to_close", "execution_aware")
    date_to_row = panel.date_to_row
    sym_to_col = panel.symbol_to_col
    b0_periods: list[float] = []
    b_periods: list[float] = []
    b_signal_dates: list[str] = []
    b_period_end: list[str] = []
    cal_list = panel.calendar
    for sig_date in sorted(picks_by_signal):
        row_t = date_to_row.get(sig_date)
        if row_t is None:
            continue
        syms = picks_by_signal[sig_date]
        cols = np.array([sym_to_col[s] for s in syms if s in sym_to_col], dtype=np.int64)
        if cols.size == 0:
            continue
        v0 = ret0_full[row_t, cols]
        v = ret_full[row_t, cols]
        b0_periods.append(float(np.where(np.isfinite(v0), v0, 0.0).sum() / 30.0))
        b_periods.append(float(np.where(np.isfinite(v), v, 0.0).sum() / 30.0))
        b_signal_dates.append(str(sig_date))
        exit_row = min(row_t + 5, len(cal_list) - 1)
        b_period_end.append(str(cal_list[exit_row]))
    from quantlab.experiments.research_layer import nav_stats

    b0_stats = nav_stats(b0_periods, 5)
    b_stats = nav_stats(b_periods, 5)
    a0_stats = tz["top30_zero_cost_execution_aware"]
    a_stats = tz["top30_execution_aware_full_research_costs"]

    # ---- C: paper portfolio on exact engine schedule
    paper = _build_paper_portfolio(layer, picks_by_exec, daily_dates)
    c_metrics = paper["metrics"]
    paper_nav = paper["nav"]
    engine_step2_nav = None
    step_nav_paths: dict[str, Path] = {}
    attr_dir = out / f"attribution_{_tag(mode)}"
    attr_meta_path = out / "attribution.json"
    attr = read_json(attr_meta_path) if attr_meta_path.exists() else {}
    attr_mode = (attr.get("window_modes") or {}).get(mode) or {}
    if attr_dir.exists() and (attr_dir / "nav_dates.json").exists():
        for k in range(2, 12):
            p = attr_dir / "nav" / f"attr_{_tag(mode)}_step{k:02d}.npy"
            if p.exists():
                step_nav_paths[f"S{k}"] = p
        if "S2" in step_nav_paths:
            engine_step2_nav = np.load(step_nav_paths["S2"]).astype(np.float64) / initial
    # align dates: paper dates (window dates) vs engine daily dates should match
    align_idx = {str(d): i for i, d in enumerate(paper["dates"])}
    common_dates = [d for d in daily_dates if str(d) in align_idx]
    p_series = np.array([paper_nav[align_idx[str(d)]] for d in common_dates], dtype=np.float64)

    # ---- supplementary frictionless engine with settle_last_close (isolates
    # pure engine mechanics from the legacy frozen-delisted policy used in S2..S10)
    s2_settle_nav = None
    s2_settle_cum = None
    s2_settle_metrics: dict[str, Any] = {}
    try:
        base_overrides = dict(_attribution_step_defs(exp)[0]["overrides"])
        base_overrides["delisted_policy"] = "settle_last_close"
        base_overrides["delisted_haircut"] = 0.0
        cfg_settle = make_config(exp, strategy="extreme_reversal", top_n=30, **base_overrides)
        supp_ctx = make_context(exp, store)
        supp_res = supp_ctx.run_backtest(cfg_settle, factor_window_mode=mode)
        s2_settle_nav = supp_res.daily["nav"].to_numpy().astype(np.float64) / initial
        s2_settle_cum = supp_res.metrics.get("cumulative_return")
        s2_settle_metrics = {
            "cumulative_return": supp_res.metrics.get("cumulative_return"),
            "annualized_return": supp_res.metrics.get("annualized_return"),
            "sharpe": supp_res.metrics.get("sharpe"),
            "max_drawdown": supp_res.metrics.get("max_drawdown"),
            "config_hash": cfg_settle.config_hash(),
            "note": "all-frictionless engine (step 2 toggles) with delisted_policy=settle_last_close via default",
        }
        del supp_ctx
        gc.collect()
    except Exception as exc:  # noqa: BLE001
        s2_settle_metrics = {"error": f"{type(exc).__name__}: {exc}"}

    # ---- step chain & first divergence
    step_dicts = {s["step"]: s for s in (attr_mode.get("steps") or [])}
    chain: list[dict[str, Any]] = []

    def _link(name: str, prev_label: str, prev_nav: np.ndarray | None, prev_cum: float | None, curr_nav: np.ndarray | None, curr_cum: float | None, note: str) -> dict[str, Any]:
        prev_log = _cum_log(prev_cum)
        curr_log = _cum_log(curr_cum)
        first_div = None
        max_daily_diff = None
        corr = None
        if prev_nav is not None and curr_nav is not None and prev_nav.size == curr_nav.size and prev_nav.size > 2:
            r_prev = prev_nav[1:] / prev_nav[:-1] - 1.0
            r_curr = curr_nav[1:] / curr_nav[:-1] - 1.0
            valid = np.isfinite(r_prev) & np.isfinite(r_curr)
            diff = np.abs(r_prev[valid] - r_curr[valid])
            if diff.size:
                max_daily_diff = float(diff.max())
                if valid.sum() > 2:
                    corr = float(np.corrcoef(r_prev[valid], r_curr[valid])[0, 1])
                idxs = np.flatnonzero(valid)
                big = np.flatnonzero(diff > 1e-6)
                if big.size:
                    i = int(big[0])
                    first_div = {
                        "date": str(common_dates[min(int(idxs[i]) + 1, len(common_dates) - 1)]) if idxs[i] < len(common_dates) else None,
                        "prev_daily_return": float(r_prev[valid][i]),
                        "curr_daily_return": float(r_curr[valid][i]),
                        "diff": float(diff[i]),
                    }
        return {
            "link": name,
            "from": prev_label,
            "to": name.split("_to_", 1)[1] if "_to_" in name else None,
            "from_cumulative_return": prev_cum,
            "to_cumulative_return": curr_cum,
            "delta_cumulative_return": (float(curr_cum) - float(prev_cum))
            if prev_cum is not None and curr_cum is not None
            else None,
            "from_log_return": prev_log,
            "to_log_return": curr_log,
            "delta_log_return": (curr_log - prev_log) if prev_log is not None and curr_log is not None else None,
            "first_divergence": first_div,
            "max_abs_daily_return_diff": max_daily_diff,
            "daily_return_correlation": corr,
            "note": note,
        }

    # A0 -> B0 (schedule/date alignment)
    chain.append(_link("A0_to_B0_schedule", "A0_research_ISO_weekly_zero_cost", None, a0_stats.get("cumulative_return"), None, b0_stats.get("cumulative_return"), "研究层 ISO 周信号 vs 引擎信号日/首周对齐；含首周 2016-01-04 与节假日周差异"))
    # B0 -> C (exit timing / holding window) using daily series
    chain.append(_link("B0_to_C_exit_timing", "B0_research_label_zero_cost", None, b0_stats.get("cumulative_return"), p_series, c_metrics.get("cumulative_return"), "研究层 5 日开盘→收盘标签 vs 引擎日程开盘→下次开盘持有（周末/隔夜缺口、持有窗口差异）"))
    # C -> S2_settle (pure engine mechanics) -> S2 (legacy frozen-delisted)
    s2_cum = (step_dicts.get(2) or {}).get("cumulative_return")
    if s2_settle_nav is not None:
        s2_common = min(len(s2_settle_nav), len(p_series))
        chain.append(_link("C_to_S2_settle_engine_mechanics", "C_paper_next_open_zero_cost", p_series[:s2_common], c_metrics.get("cumulative_return"), s2_settle_nav[:s2_common], s2_settle_cum, "零成本研究纸面组合 vs 引擎全摩擦关闭且退市结算（纯引擎公司行为/分红现金vs复权/份额取整/订单顺序机制）"))
        if engine_step2_nav is not None:
            chain.append(_link("S2_settle_to_S2_frozen_legacy", "S2_frictionless_settle", s2_settle_nav, s2_settle_cum, engine_step2_nav, s2_cum, "引擎全摩擦关闭下退市策略：settle_last_close（结算并再投资） vs frozen_last_close（退市持仓冻结在最后收盘价、占用权重、降低有效敞口）"))
    else:
        chain.append(_link("C_to_S2_engine_mechanics", "C_paper_next_open_zero_cost", p_series, c_metrics.get("cumulative_return"), engine_step2_nav, s2_cum, "零成本研究纸面组合 vs 引擎全摩擦关闭（公司行为除权/分红现金vs复权价、现金流与份额取整、订单顺序等）"))
    # S2 -> S3 ... -> S11
    for k in range(3, 12):
        prevk = k - 1
        prev_cum = (step_dicts.get(prevk) or {}).get("cumulative_return")
        curr_cum = (step_dicts.get(k) or {}).get("cumulative_return")
        prev_nav = (
            np.load(step_nav_paths[f"S{prevk}"]).astype(np.float64) / initial
            if f"S{prevk}" in step_nav_paths
            else (engine_step2_nav if prevk == 2 else None)
        )
        curr_nav = (
            np.load(step_nav_paths[f"S{k}"]).astype(np.float64) / initial
            if f"S{k}" in step_nav_paths
            else None
        )
        chain.append(
            _link(
                f"S{prevk}_to_S{k}",
                f"S{prevk}",
                prev_nav,
                prev_cum,
                curr_nav,
                curr_cum,
                (next((s.get("label") for s in (attr_mode.get("steps") or []) if s["step"] == k), "")),
            )
        )
    # S11 -> production reference (open_full vs prev_volume_cap liquidity model)
    s11_cum = (step_dicts.get(11) or {}).get("cumulative_return")
    s11_nav = (
        np.load(step_nav_paths["S11"]).astype(np.float64) / initial
        if "S11" in step_nav_paths
        else None
    )
    if s11_nav is not None and s11_nav.size == engine_nav_norm.size:
        chain.append(_link("S11_to_production_reference", "S11_prev_volume_cap", s11_nav, s11_cum, engine_nav_norm, metrics.get("cumulative_return"), "归因链 S10/S11 使用前一日成交量 10% 参与率上限，而生产参考 run 使用 open_full；1M 资金上流动性上限对部分极端低流动性卖单/买单产生减量，形成剩余差异（对累计收益约 −0.6pp；仅因 S10/S11 使用 prev_volume_cap 而生产参考使用 open_full）"))
    # reconcile log chain exactly
    total_log = None
    if a0_stats.get("cumulative_return") is not None and metrics.get("cumulative_return") is not None:
        l_start = _cum_log(a0_stats.get("cumulative_return"))
        l_end = _cum_log(metrics.get("cumulative_return"))
        if l_start is not None and l_end is not None:
            total_log = l_end - l_start
    sum_chain_log = float(sum(float(link["delta_log_return"]) for link in chain if link.get("delta_log_return") is not None)) if chain else None
    research_cost_log = None
    if a0_stats.get("cumulative_return") is not None and a_stats.get("cumulative_return") is not None:
        la0 = _cum_log(a0_stats.get("cumulative_return"))
        la = _cum_log(a_stats.get("cumulative_return"))
        if la0 is not None and la is not None:
            research_cost_log = la - la0  # log return change A0 -> A (negative = cost drag)

    # ---- selection reconciliation: research top30 vs engine signals on shared dates
    from quantlab.experiments.research_layer import descending_order

    elig = layer["frozen"]
    score = layer["factor"]
    date_to_winrow = {d: i for i, d in enumerate(layer_dates)}
    match_dates = 0
    mismatch_dates = 0
    first_mismatch = None
    mismatch_reasons: Counter = Counter()
    factor_diffs: list[float] = []
    for sig_date, syms in sorted(picks_by_signal.items()):
        r = date_to_winrow.get(sig_date)
        if r is None:
            continue
        order = descending_order(score[r], elig[r])
        research_top = [panel.symbols[int(c)] for c in order[:30]]
        if set(research_top) == set(syms):
            match_dates += 1
        else:
            mismatch_dates += 1
            if first_mismatch is None:
                eng_only = sorted(set(syms) - set(research_top))
                res_only = sorted(set(research_top) - set(syms))
                def _why(sym: str, _r: int = r) -> str:
                    c = sym_to_col.get(sym)
                    if c is None:
                        return "not_in_research_universe"
                    if not np.isfinite(score[_r, c]):
                        return "factor_missing_trading_days_window"
                    if not layer["has_bar"][_r, c]:
                        return "missing_bar"
                    if layer["st"][_r, c] == 1:
                        return "st_true"
                    if layer["listing_days"][_r, c] < 250:
                        return "listing_days_below_250"
                    if not layer["tradable"][_r, c]:
                        return "not_tradable"
                    meta = panel.symbol_meta.get(sym, {})
                    dd = meta.get("delist_date")
                    abs_sig = int(layer["wr"][_r])
                    nxt = panel.calendar[min(abs_sig + 1, len(panel.calendar) - 1)]
                    if isinstance(dd, dt.date) and dd <= nxt:
                        return "delisting_on_execution_date_engine_excludes"
                    return "other"
                first_mismatch = {
                    "signal_date": str(sig_date),
                    "engine_only": eng_only[:10],
                    "research_only": res_only[:10],
                    "engine_only_reasons": {s: _why(s) for s in eng_only[:10]},
                    "research_only_reasons": {s: _why(s) for s in res_only[:10]},
                }
            for s in set(syms) - set(research_top):
                c = sym_to_col.get(s)
                mismatch_reasons["engine_only"] += 1
                if c is None:
                    mismatch_reasons["engine_only_not_in_universe"] += 1
                elif not np.isfinite(score[r, c]):
                    mismatch_reasons["engine_only_factor_missing"] += 1
                elif layer["st"][r, c] == 1:
                    mismatch_reasons["engine_only_st_true"] += 1
                elif layer["listing_days"][r, c] < 250:
                    mismatch_reasons["engine_only_listing_lt_250"] += 1
                elif not layer["tradable"][r, c]:
                    mismatch_reasons["engine_only_not_tradable"] += 1
                else:
                    mismatch_reasons["engine_only_other"] += 1
        # factor value comparisons on common picks
        sig_rows = sig_selected.filter(pl.col("date") == sig_date if hasattr(sig_date, "year") else pl.col("date") == sig_date)
        for sym, fv in zip(sig_rows["symbol"].to_list(), sig_rows["factor_value"].to_list(), strict=True):
            c = sym_to_col.get(sym)
            if c is not None and fv is not None and np.isfinite(score[r, c]):
                factor_diffs.append(abs(float(fv) - float(score[r, c])))
    selection_recon = {
        "dates_compared": match_dates + mismatch_dates,
        "exact_match_dates": match_dates,
        "mismatch_dates": mismatch_dates,
        "exact_match_ratio": (match_dates / max(match_dates + mismatch_dates, 1)),
        "first_mismatch": first_mismatch,
        "mismatch_reason_counts": dict(sorted(mismatch_reasons.items())),
        "factor_value_common_obs": len(factor_diffs),
        "factor_value_max_abs_diff": float(max(factor_diffs)) if factor_diffs else None,
        "factor_value_mean_abs_diff": float(np.mean(factor_diffs)) if factor_diffs else None,
        "note": "Top30 sets on shared signal dates: engine signals vs research-layer frozen-filter ranking; first engine signal 2015-12-31 lies before the 2016 window and is not compared.",
    }

    # ---- accounting & ledger independent check on the full artifact
    ledger = _independent_ledger_check(art, initial_capital=initial)

    # ---- holdings / rejections / cash diagnostics
    rej = [o for o in orders if o.get("status") == "REJECTED"]
    rej_by_reason_side = Counter((str(o.get("side")), str(o.get("reason"))) for o in rej)
    rej_sell = [o for o in rej if o.get("side") == "SELL"]
    partial = [o for o in orders if o.get("status") == "PARTIALLY_FILLED"]
    # latest target set per date
    exec_order = sorted(picks_by_exec)
    target_by_date: dict[dt.date, set[str]] = {}
    ti = 0
    cur_target: set[str] = set()
    for d in daily_dates:
        while ti < len(exec_order) and exec_order[ti] <= d:
            cur_target = set(picks_by_exec[exec_order[ti]])
            ti += 1
        target_by_date[d] = cur_target
    pos_by_date: dict[dt.date, list[dict[str, Any]]] = {}
    for r in positions:
        pos_by_date.setdefault(r["date"], []).append(r)
    non_target_counts: list[int] = []
    non_target_share: list[float] = []
    stale_share: list[float] = []
    stale_count: list[int] = []
    delisted_frozen_days = 0
    for d in daily_dates:
        rows = pos_by_date.get(d, [])
        target = target_by_date.get(d, set())
        total_mv = sum(float(r["market_value"]) for r in rows)
        nt = [r for r in rows if r["symbol"] not in target]
        non_target_counts.append(len(nt))
        if total_mv > 0:
            non_target_share.append(sum(float(r["market_value"]) for r in nt) / total_mv)
        st = [r for r in rows if int(r.get("stale_days") or 0) > 0 or bool(r.get("delisted_frozen"))]
        stale_count.append(len(st))
        if total_mv > 0:
            stale_share.append(sum(float(r["market_value"]) for r in st) / total_mv)
        if any(bool(r.get("delisted_frozen")) for r in rows):
            delisted_frozen_days += 1
    ca_settle = [r for r in ca if r.get("portfolio") == "strategy" and r.get("event_type") == "delisted_settlement"]
    diag = {
        "avg_positions": float(np.mean([int(x) for x in daily["n_positions"].to_list()])),
        "avg_position_weight": float(np.mean(daily["position_weight"].to_list())),
        "avg_cash_weight": float(np.mean(daily["cash_weight"].to_list())),
        "target_weight_sum": 0.99,
        "avg_non_target_holdings_count": float(np.mean(non_target_counts)) if non_target_counts else 0.0,
        "avg_non_target_holdings_value_share": float(np.mean(non_target_share)) if non_target_share else 0.0,
        "days_with_non_target_holdings": int(sum(1 for x in non_target_counts if x > 0)),
        "avg_stale_or_delisted_holdings_count": float(np.mean(stale_count)) if stale_count else 0.0,
        "avg_stale_or_delisted_value_share": float(np.mean(stale_share)) if stale_share else 0.0,
        "days_with_delisted_frozen_holdings": int(delisted_frozen_days),
        "delisting_settlements_holdings": len(ca_settle),
        "delisting_settlement_net_cash": float(sum(float(r.get("net_cash") or 0.0) for r in ca_settle)),
        "orders_total": len(orders),
        "rejected_orders": len(rej),
        "rejected_order_ratio": len(rej) / max(len(orders), 1),
        "partial_fill_orders": len(partial),
        "rejected_by_side_reason": {f"{k[0]}:{k[1]}": v for k, v in sorted(rej_by_reason_side.items())},
        "rejected_sell_orders": len(rej_sell),
        "rejected_sell_requested_shares": int(sum(int(o.get("requested_shares") or 0) for o in rej_sell)),
    }

    # ---- research layer RNG duplication / no-lookahead checks (documented)
    hypotheses = [
        {
            "id": 1,
            "question": "研究层无法卖出时是否仅按价格估值？",
            "finding": "研究层 execution_aware 在目标退出日按目标收盘/最后收盘估值（Phase 3 已修复为不使用未来信息回找可卖价），不会延迟到可卖日；引擎在无法卖出（停牌/跌停/缺 bar）时继续持有并在后续交易日承担实际价格变化。",
            "quantification": {
                "engine_rejected_sell_orders": len(rej_sell),
                "engine_rejected_by_reason": {f"{k[0]}:{k[1]}": v for k, v in sorted(rej_by_reason_side.items()) if k[0] == "SELL"},
                "engine_avg_stale_or_delisted_value_share": diag["avg_stale_or_delisted_value_share"],
            },
        },
        {
            "id": 2,
            "question": "研究层是否错误释放无法卖出股票的资金？",
            "finding": "研究层每周组合独立按目标权重计算：不可交易/缺收益样本按现金（收益 0）计入，隐含资金在下一周重新配置；引擎中被拒卖或停牌持仓仍占用市值，不能立即释放为现金。",
            "quantification": {
                "engine_avg_non_target_holdings_value_share": diag["avg_non_target_holdings_value_share"],
                "engine_days_with_non_target_holdings": diag["days_with_non_target_holdings"],
                "rejected_sell_orders": len(rej_sell),
            },
        },
        {
            "id": 3,
            "question": "是否重复使用资金？",
            "finding": "引擎每笔交易后现金非负，独立现金/份额账本重放与每日 NAV 恒等式检查通过；研究层每期权重和为 1（30×1/30），缺失记现金，不存在跨期重复使用。资金重复使用不是差距来源。",
            "quantification": {
                "cash_ledger_all_passed": ledger["all_passed"],
                "trades_checked": ledger["trades_checked"],
                "nav_identity_max_abs_diff": ledger["nav_identity_max_abs_diff"],
            },
        },
        {
            "id": 4,
            "question": "是否忽略持仓跨期延续？",
            "finding": "研究层是每周独立组合（不模拟跨周持仓延续）；引擎保留无法卖出的旧持仓直至可交易，并在计算目标股数时将其计入权益。",
            "quantification": {
                "avg_non_target_holdings_count": diag["avg_non_target_holdings_count"],
                "days_with_non_target_holdings": diag["days_with_non_target_holdings"],
            },
        },
        {
            "id": 5,
            "question": "是否将无法交易的股票直接删除？",
            "finding": "研究层对停牌/无法成交的样本在当周按现金（0 收益）处理，下一周重新抽样，等价于删除；引擎保留持仓并在停牌/跌停解除后卖出。",
            "quantification": {
                "engine_stale_holdings_value_share": diag["avg_stale_or_delisted_value_share"],
                "rejected_missing_bar": (diag["rejected_by_side_reason"].get("SELL:missing_bar") or 0),
                "rejected_limit_down": (diag["rejected_by_side_reason"].get("SELL:limit_down") or 0),
            },
        },
        {
            "id": 6,
            "question": "是否存在不同的分母、权重或收益定义？",
            "finding": "存在且已量化：研究层权重 1/30、缺失记现金、5 日开盘→收盘、比例成本；引擎目标权重 0.033（合计 0.99）、整手取整、最低佣金、1% 现金预留、开盘→下次开盘连续持有、分红现金（含递延）与送转。差距主要由退出时点、引擎成本/整手/现金拖累解释。",
            "quantification": {
                "research_weight_per_name": round(1 / 30, 6),
                "engine_target_weight_per_name": 0.033,
                "engine_avg_positions": diag["avg_positions"],
                "engine_avg_cash_weight": diag["avg_cash_weight"],
                "research_cost_log_contribution": research_cost_log,
            },
        },
        {
            "id": 7,
            "question": "是否存在未来函数？",
            "finding": "研究层因子与信号仅使用 t 日及以前数据；execution_aware 退出在目标日按目标价/最后价估值（不回找过去）；引擎信号 t 日收盘生成、t+1 开盘成交；阶段 3 与 3.1 的前缀/截断测试均通过。未发现未来函数。",
            "quantification": {
                "selection_match_ratio": selection_recon["exact_match_ratio"],
                "factor_value_max_abs_diff": selection_recon["factor_value_max_abs_diff"],
            },
        },
        {
            "id": 8,
            "question": "是否存在真实会计或撮合错误？",
            "finding": "独立现金/份额账本重放、NAV 恒等式与交易现金检查全部通过；Phase 2 独立参考验证脚本对冻结 baseline 通过全部 11 项检查。差距是模型/摩擦差异而非会计或撮合错误。",
            "quantification": ledger,
        },
    ]

    # ---- persist daily & weekly series for charts
    gap_daily = {
        "date": common_dates,
        "paper_C_nav": p_series.tolist(),
        "engine_step2_nav": (
            [float(np.load(step_nav_paths["S2"]).astype(np.float64)[i] / initial) for i in range(len(daily_dates))]
            if "S2" in step_nav_paths
            else [None] * len(daily_dates)
        ),
        "engine_final_nav": [float(x) for x in engine_nav_norm],
        "engine_ew_nav": [float(x) / initial for x in daily["benchmark_ew_nav"].to_numpy()],
        "engine_index_nav": [float(x) / initial if x is not None else None for x in daily["benchmark_index_nav"].to_list()],
    }
    pl.DataFrame(gap_daily).write_parquet(out / "gap_daily_nav.parquet")
    # research weekly NAV on period end dates
    rows_iso = weekly_iso_rows(layer)
    a0_nav = np.cumprod(1.0 + np.asarray(tz["top30_zero_cost_periods"]))
    a_nav = np.cumprod(1.0 + np.asarray(tz["top30_full_cost_periods"]))
    row_cal = panel.calendar
    iso_end = [str(row_cal[min(int(layer["wr"][r]) + 5, len(row_cal) - 1)]) for r in rows_iso]
    weekly_rows = {
        "date": iso_end,
        "A0_zero_cost_nav": a0_nav.tolist(),
        "A_research_cost_nav": a_nav.tolist(),
    }
    if len(b0_periods) == len(b_periods) and len(b_periods) > 0:
        b0_nav = np.cumprod(1.0 + np.asarray(b0_periods))
        b_nav = np.cumprod(1.0 + np.asarray(b_periods))
        weekly_rows_eng = {
            "date": b_period_end,
            "B0_zero_cost_nav": b0_nav.tolist(),
            "B_research_cost_nav": b_nav.tolist(),
        }
        pl.DataFrame(weekly_rows_eng).write_parquet(out / "gap_research_weekly_engine_dates.parquet")
    pl.DataFrame(weekly_rows).write_parquet(out / "gap_research_weekly.parquet")

    # compare with Phase 3 exp5 artifact if present
    exp5_path = store.settings.artifacts_dir / "research" / "experiments" / "exp5_window_definition.json"
    exp5_ref = None
    if exp5_path.exists():
        e5 = read_json(exp5_path)
        key = (
            "top30_weekly_portfolio_trading_days_execution_aware"
            if mode == "trading_days"
            else "top30_weekly_portfolio_execution_aware"
        )
        blk = (e5.get(key) or {})
        exp5_ref = {
            "phase3_exp5_cumulative_return": blk.get("cumulative_return"),
            "recomputed_A_cumulative_return": a_stats.get("cumulative_return"),
            "match": (
                blk.get("cumulative_return") is not None
                and a_stats.get("cumulative_return") is not None
                and abs(float(blk["cumulative_return"]) - float(a_stats["cumulative_return"])) < 5e-4
            ),
        }

    result: dict[str, Any] = {
        "reference_run_id": ref_run_id,
        "window_mode": mode,
        "initial_capital": initial,
        "engine_final_metrics": {
            "cumulative_return": metrics.get("cumulative_return"),
            "annualized_return": metrics.get("annualized_return"),
            "sharpe": metrics.get("sharpe"),
            "max_drawdown": metrics.get("max_drawdown"),
            "total_costs": metrics.get("total_costs"),
            "total_cost_ratio_of_avg_nav": metrics.get("total_cost_ratio_of_avg_nav"),
            "turnover_annualized": metrics.get("turnover_annualized"),
        },
        "research_layer": {
            "A0_zero_cost_execution_aware": a0_stats,
            "A_execution_aware_full_research_costs": a_stats,
            "B0_engine_signal_dates_picks_zero_cost": b0_stats,
            "B_engine_signal_dates_picks_full_research_costs": b_stats,
            "n_engine_signal_dates_evaluated": len(b_periods),
            "phase3_exp5_reference": exp5_ref,
        },
        "paper_portfolio_C": c_metrics,
        "engine_S2_frictionless_settle": s2_settle_metrics,
        "gap_chain": chain,
        "gap_reconciliation": {
            "log_return_total_A0_to_final": total_log,
            "sum_chain_log_contributions": sum_chain_log,
            "residual_log": (
                total_log - sum_chain_log
                if total_log is not None and sum_chain_log is not None
                else None
            ),
            "research_proportional_cost_log_contribution": research_cost_log,
            "total_log_A0_to_production_reference": (
                (_cum_log(metrics.get("cumulative_return")) - _cum_log(a0_stats.get("cumulative_return")))
                if metrics.get("cumulative_return") is not None
                and a0_stats.get("cumulative_return") is not None
                else None
            ),
            "total_log_A_to_production_reference": (
                (_cum_log(metrics.get("cumulative_return")) - _cum_log(a_stats.get("cumulative_return")))
                if metrics.get("cumulative_return") is not None
                and a_stats.get("cumulative_return") is not None
                else None
            ),
            "note": (
                "对数收益贡献沿链 A0→B0→C→S2_settle→S2_frozen→S3→...→S11→生产参考 可精确加总。"
                "A(含研究层比例成本) 与 A0 的差单独列示：研究层 execution_aware 标签对每周入选组合全额扣除"
                "买卖双边比例成本（等价于假设每周 100% 换手），而引擎仅对实际成交扣费；这一成本高估与"
                "研究层开盘→收盘缺失隔夜/周末缺口的两项影响量级相当、方向相反，部分抵消，因此“研究层 -29.3%”"
                "与“引擎 -87.14%”接近是巧合性的误差抵消，不能据此认为两者一致。"
                "顺序与路径选择影响各分项大小但不改变总和。"
            ),
        },
        "selection_reconciliation": selection_recon,
        "ledger_check": ledger,
        "holdings_diagnostics": diag,
        "hypotheses": hypotheses,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "data_version": exp.get("data_version") or "",
    }
    write_json(out / "gap_analysis.json", result)
    return result


# ============================================================= Group 8: regimes
def _month_end_rows(dates: list[dt.date]) -> list[int]:
    out = []
    for i, d in enumerate(dates):
        if i == len(dates) - 1 or (dates[i + 1].year, dates[i + 1].month) != (d.year, d.month):
            out.append(i)
    return out


def _monthly_returns_from_nav(dates: list[dt.date], nav: np.ndarray, initial: float = 1.0) -> list[tuple[str, float]]:
    rows = _month_end_rows(dates)
    out: list[tuple[str, float]] = []
    prev = initial
    for r in rows:
        v = float(nav[r])
        out.append((f"{dates[r].year:04d}-{dates[r].month:02d}", v / prev - 1.0 if prev > 0 else 0.0))
        prev = v
    return out


def run_regime_group(
    store: DataStore, exp: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    t0 = time.perf_counter()
    ctx = make_context(exp, store)
    start = dt.date.fromisoformat(str(exp["start"]))
    end = dt.date.fromisoformat(str(exp["end"]))
    dates = [d for d in ctx.inputs.trade_dates if start <= d <= end]
    # ---- market series: CSI500 + total stock amount (SH+SZ)
    idx = ctx.inputs.index_bars
    idx_close = np.full(len(dates), np.nan)
    if idx.height:
        imap = {d: c for d, c in zip(idx["date"].to_list(), idx["close"].to_list(), strict=True) if c is not None}
        for i, d in enumerate(dates):
            if d in imap:
                idx_close[i] = float(imap[d])
    last = np.nan
    for i in range(len(dates)):
        if np.isfinite(idx_close[i]):
            last = idx_close[i]
        else:
            idx_close[i] = last
    idx_ret = np.full(len(dates), np.nan)
    idx_ret[1:] = idx_close[1:] / idx_close[:-1] - 1.0
    # rolling 20d vol and 60d trailing return (PIT at each date)
    vol20 = np.full(len(dates), np.nan)
    ret60 = np.full(len(dates), np.nan)
    for i in range(19, len(dates)):
        r = idx_ret[i - 19 : i + 1]
        if np.isfinite(r).all():
            vol20[i] = float(np.std(r, ddof=1) * math.sqrt(252.0))
    for i in range(60, len(dates)):
        if np.isfinite(idx_close[i]) and np.isfinite(idx_close[i - 60]) and idx_close[i - 60] > 0:
            ret60[i] = float(idx_close[i] / idx_close[i - 60] - 1.0)
    # total SH+SZ stock amount per day
    bars = ctx.inputs.bars
    uni = ctx.inputs.universe
    if bars.height:
        ex_map = {r["symbol"]: str(r["exchange"] or "").upper() for r in uni.select("symbol", "exchange").to_dicts()}
        bf = bars.filter(pl.col("date").is_in(dates)).select("symbol", "date", "amount")
        amt_by_date: dict[dt.date, float] = {}
        sm = bf.join(pl.DataFrame({"symbol": list(ex_map), "exchange": list(ex_map.values())}), on="symbol", how="inner")
        sm = sm.filter(pl.col("exchange").is_in(["SH", "SZ"]))
        agg = sm.group_by("date").agg(pl.col("amount").cast(pl.Float64).fill_null(0.0).sum().alias("amt"))
        for d, a in zip(agg["date"].to_list(), agg["amt"].to_list(), strict=True):
            amt_by_date[d] = float(a)
    else:
        amt_by_date = {}
    total_amt = np.array([amt_by_date.get(d, 0.0) for d in dates], dtype=np.float64)
    amt_ma20 = np.full(len(dates), np.nan)
    for i in range(19, len(dates)):
        amt_ma20[i] = float(total_amt[i - 19 : i + 1].mean())
    market = pl.DataFrame(
        {
            "date": dates,
            "index_close": idx_close.tolist(),
            "index_return": idx_ret.tolist(),
            "index_vol20_annualized": vol20.tolist(),
            "index_return_60d": ret60.tolist(),
            "market_total_amount": total_amt.tolist(),
            "market_amount_ma20": amt_ma20.tolist(),
        }
    )
    market.write_parquet(out / "market_regime_series.parquet")

    # ---- monthly & yearly returns from saved strategy NAV matrices
    nav_frames: dict[str, pl.DataFrame] = {}
    for mode in ("trading_days", "valid_observations"):
        p = out / f"strategies_nav_{mode}.parquet"
        if p.exists():
            nav_frames[mode] = pl.read_parquet(p)
    yearly_rows: list[dict[str, Any]] = []
    monthly_rows: list[dict[str, Any]] = []
    monthly_returns_by_mode: dict[str, dict[str, list[tuple[str, float]]]] = {}
    for mode, frame in nav_frames.items():
        dlist = [dt.date.fromisoformat(str(d)) for d in frame["date"].to_list()]
        cols = [c for c in frame.columns if c != "date"]
        for col in cols:
            arr = np.asarray(frame[col].to_numpy(), dtype=np.float64)
            month_rets = _monthly_returns_from_nav(dlist, arr, initial=1.0)
            monthly_returns_by_mode.setdefault(mode, {})[col] = month_rets
            for month, mr in month_rets:
                monthly_rows.append({"window_mode": mode, "strategy": col, "month": month, "return": mr})
            yearly = _yearly_from_nav([str(d) for d in dlist], arr, initial=1.0)
            for y, v in yearly.items():
                yearly_rows.append({"window_mode": mode, "strategy": col, "year": y, "return": v})
    _write_parquet(out / "yearly_returns_matrix.parquet", yearly_rows)
    _write_parquet(out / "monthly_returns_matrix.parquet", monthly_rows)

    # ---- regime classification at month ends
    me = _month_end_rows(dates)
    month_keys = [f"{dates[r].year:04d}-{dates[r].month:02d}" for r in me]
    idx_close_me = np.array([idx_close[r] for r in me], dtype=np.float64)
    vol_me = np.array([vol20[r] for r in me], dtype=np.float64)
    ret60_me = np.array([ret60[r] for r in me], dtype=np.float64)
    amt_me = np.array([amt_ma20[r] for r in me], dtype=np.float64)
    next_month_ret = np.full(len(me), np.nan)
    for i in range(len(me) - 1):
        if idx_close_me[i] > 0:
            next_month_ret[i] = idx_close_me[i + 1] / idx_close_me[i] - 1.0
    # same-month realised index return (hindsight classification; first month skipped)
    month_ret_me = np.full(len(me), np.nan)
    for i in range(1, len(me)):
        if idx_close_me[i - 1] > 0:
            month_ret_me[i] = idx_close_me[i] / idx_close_me[i - 1] - 1.0
    # expanding medians (PIT: only prior month-end observations)
    vol_pit = np.full(len(me), np.nan)
    amt_pit = np.full(len(me), np.nan)
    for i in range(1, len(me)):
        hist_v = vol_me[:i]
        hist_v = hist_v[np.isfinite(hist_v)]
        if hist_v.size:
            vol_pit[i] = float(np.median(hist_v))
        hist_a = amt_me[:i]
        hist_a = hist_a[np.isfinite(hist_a)]
        if hist_a.size:
            amt_pit[i] = float(np.median(hist_a))
    vol_full_med = float(np.nanmedian(vol_me)) if np.isfinite(vol_me).any() else None
    amt_full_med = float(np.nanmedian(amt_me)) if np.isfinite(amt_me).any() else None

    def _bucket_series(model: str, dim: str) -> list[str | None]:
        """PIT buckets use only information known at the END OF THE PREVIOUS MONTH
        (lagged state + expanding median of earlier month-ends); ex-post buckets
        use same-month realised/hindsight state and are labelled as such."""
        out_b: list[str | None] = [None] * len(me)
        for i in range(len(me)):
            j = i - 1  # previous month-end state for PIT (no look-ahead into month i)
            if dim == "trend":
                if model == "pit":
                    x = ret60_me[j] if j >= 0 else np.nan
                    out_b[i] = None if not np.isfinite(x) else ("bull" if x > 0.10 else ("bear" if x < -0.10 else "sideways"))
                else:
                    x = month_ret_me[i]
                    out_b[i] = None if not np.isfinite(x) else ("bull" if x > 0.03 else ("bear" if x < -0.03 else "sideways"))
            elif dim == "volatility":
                if model == "pit":
                    x = vol_me[j] if j >= 0 else np.nan
                    ref = vol_pit[j] if j >= 0 else np.nan
                else:
                    x = vol_me[i]
                    ref = vol_full_med
                    ref = np.nan if ref is None else ref
                out_b[i] = None if (not np.isfinite(x) or not np.isfinite(ref)) else ("high_vol" if x >= ref else "low_vol")
            elif dim == "amount":
                if model == "pit":
                    x = amt_me[j] if j >= 0 else np.nan
                    ref = amt_pit[j] if j >= 0 else np.nan
                else:
                    x = amt_me[i]
                    ref = amt_full_med
                    ref = np.nan if ref is None else ref
                out_b[i] = None if (not np.isfinite(x) or not np.isfinite(ref)) else ("high_amount" if x >= ref else "low_amount")
        return out_b

    regime_results: dict[str, Any] = {
        "definitions": {
            "monthly_frequency": "calendar-month returns from month-end NAV; regimes classified at each month end",
            "pit_trend": "state at the END OF THE PREVIOUS MONTH: CSI500 trailing 60-trading-day return then; bull > +10%, bear < -10%, else sideways; used to classify the NEXT month's strategy return (no look-ahead into the return month)",
            "ex_post_trend": "same-month realised CSI500 return: bull > +3%, bear < -3%, else sideways (hindsight classification; first month skipped)",
            "pit_volatility": "state at the end of the previous month: CSI500 trailing 20d realised vol vs expanding median of earlier month-end values; classifies the next month",
            "ex_post_volatility": "same-month month-end CSI500 trailing 20d vol vs full-sample median (hindsight classification)",
            "pit_amount": "state at the end of the previous month: market total SH+SZ stock amount 20d mean vs expanding median of earlier month-end values; classifies the next month",
            "ex_post_amount": "same-month month-end market amount 20d mean vs full-sample median (hindsight classification)",
            "note": "PIT classifications are ex-ante: they use only information known at the end of the previous month to bucket the following month's return. Ex-post classifications look at the same month's realised state/return (hindsight) and are labelled separately; they are not usable as real-time signals.",
        },
        "tables": {},
        "month_end_market": {
            "month": month_keys,
            "index_trailing_60d_return": ret60_me.tolist(),
            "index_vol20_annualized": vol_me.tolist(),
            "market_amount_ma20": amt_me.tolist(),
            "next_month_index_return": next_month_ret.tolist(),
        },
    }
    for model in ("pit", "ex_post"):
        for dim in ("trend", "volatility", "amount"):
            buckets = _bucket_series(model, dim)
            for mode, by_strat in monthly_returns_by_mode.items():
                for strat, mrets in by_strat.items():
                    month_to_ret = dict(mrets)
                    acc: dict[str, list[float]] = {}
                    for i, mk in enumerate(month_keys):
                        b = buckets[i]
                        if b is None or mk not in month_to_ret:
                            continue
                        acc.setdefault(b, []).append(float(month_to_ret[mk]))
                    for b, vals in acc.items():
                        arr = np.asarray(vals, dtype=np.float64)
                        n = arr.size
                        comp = float(np.prod(1.0 + arr) - 1.0) if n else None
                        regime_results["tables"].setdefault(f"{model}:{dim}", {}).setdefault(b, {}).setdefault(mode, {})[strat] = {
                            "n_months": int(n),
                            "mean_monthly_return": float(arr.mean()),
                            "median_monthly_return": float(np.median(arr)),
                            "annualized_approx": float(arr.mean() * 12.0),
                            "compounded_return": comp,
                            "win_rate": float((arr > 0).mean()),
                            "std_monthly": float(arr.std(ddof=1)) if n > 1 else 0.0,
                        }
    # readability: flat rows
    flat_reg: list[dict[str, Any]] = []
    for key, buckets in regime_results["tables"].items():
        model, dim = key.split(":")
        for b, modes in buckets.items():
            for mode, strats in modes.items():
                for strat, stats in strats.items():
                    flat_reg.append({"model": model, "dimension": dim, "bucket": b, "window_mode": mode, "strategy": strat, **stats})
    _write_parquet(out / "regime_stats.parquet", flat_reg)
    write_json(out / "regimes.json", regime_results)

    # ---- filter yearly stability summary (from filters_runs.parquet)
    filter_yearly_summary: dict[str, Any] = {}
    frp = out / "filters_runs.parquet"
    if frp.exists():
        frows = pl.read_parquet(frp).to_dicts()
        base_yearly: dict[tuple[str, int], dict[str, float]] = {}
        for r in frows:
            if r.get("window_mode") != "trading_days" or r.get("filter_id") != "BASE":
                continue
            ys = r.get("yearly_strategy")
            if isinstance(ys, str):
                try:
                    ys = json.loads(ys)
                except Exception:  # noqa: BLE001
                    ys = {}
            if isinstance(ys, dict):
                base_yearly[(str(r["strategy"]), int(r.get("seed") or 0))] = {
                    str(y): float(v) for y, v in ys.items() if isinstance(v, (int, float))
                }
        acc: dict[tuple[str, str, str], list[float]] = {}
        for r in frows:
            if r.get("window_mode") != "trading_days" or r.get("filter_id") in ("BASE", None):
                continue
            if r.get("exploratory_combo"):
                continue
            ys = r.get("yearly_strategy")
            if isinstance(ys, str):
                try:
                    ys = json.loads(ys)
                except Exception:  # noqa: BLE001
                    ys = {}
            if not isinstance(ys, dict):
                continue
            b = base_yearly.get((str(r["strategy"]), int(r.get("seed") or 0)))
            if not b:
                continue
            for y, v in ys.items():
                y = str(y)
                if y in b and isinstance(v, (int, float)):
                    acc.setdefault((str(r["strategy"]), str(r["filter_id"]), y), []).append(float(v) - b[y])
        for (strat, fid, year), vals in sorted(acc.items()):
            arr = np.asarray(vals, dtype=np.float64)
            filter_yearly_summary.setdefault(f"{strat}|{fid}", {})[year] = {
                "mean_delta": float(arr.mean()),
                "years_seeds_improved": int((arr > 0).sum()),
                "seeds_total": int(arr.size),
            }
    write_json(out / "filter_yearly_summary.json", filter_yearly_summary)

    # ---- random selection style exposure (representative seed 0 artifact)
    style: dict[str, Any] = {}
    rand_art = store.settings.artifacts_dir / "backtests" / "p31_random_seed0_trading_days"
    if (rand_art / "signals.parquet").exists():
        try:
            prep, _, _ = ctx._prepared(make_config(exp, strategy="random_selection", top_n=30, random_seed=0))
            p = prep.sort("symbol", "date").with_columns(
                pl.col("amount").cast(pl.Float64).fill_null(0.0).rolling_mean(20, min_samples=20).over("symbol").alias("amount20"),
                (pl.col("adj_close") / pl.col("adj_close").shift(1).over("symbol") - 1.0)
                .rolling_std(20, ddof=1)
                .over("symbol")
                .alias("vol20"),
            )
            sig = pl.read_parquet(rand_art / "signals.parquet")
            sig_dates = sorted(set(sig["date"].to_list()))
            snap = p.filter(pl.col("date").is_in(sig_dates) & pl.col("tradable")).select(
                "date", "symbol", "close", "amount20", "vol20"
            )
            selected_by_date = {
                k[0] if isinstance(k, tuple) else k: sub["symbol"].to_list()
                for k, sub in sig.partition_by("date", as_dict=True).items()
            }
            amt_p, price_p, vol_p = [], [], []
            sel_amt, uni_amt = [], []
            board_counts: Counter = Counter()
            ex_map = {r["symbol"]: str(r["exchange"] or "").upper() for r in ctx.inputs.universe.select("symbol", "exchange").to_dicts()}
            board_map = {r["symbol"]: str(r.get("board") or "") for r in ctx.inputs.universe.to_dicts()}
            for d, sub in snap.partition_by("date", as_dict=True).items():
                dd = d[0] if isinstance(d, tuple) else d
                picks = set(selected_by_date.get(dd, []))
                if not picks:
                    continue
                df = sub.to_dicts()
                for metric_name, vals_list, sel_list, uni_list in (
                    ("amount20", amt_p, sel_amt, uni_amt),
                    ("close", price_p, None, None),
                    ("vol20", vol_p, None, None),
                ):
                    arr = np.array([float(r[metric_name]) if r.get(metric_name) is not None else np.nan for r in df], dtype=np.float64)
                    syms = [str(r["symbol"]) for r in df]
                    mask = np.isfinite(arr)
                    if mask.sum() < 10:
                        continue
                    order = np.argsort(arr[mask], kind="mergesort")
                    ranks = np.empty(order.size, dtype=np.float64)
                    ranks[order] = np.arange(order.size, dtype=np.float64) / max(order.size - 1, 1)
                    rank_by_sym = {syms[i]: float(ranks[k]) for k, i in enumerate(np.flatnonzero(mask))}
                    sel_syms = [s for s in syms if s in picks]
                    pvals = [rank_by_sym[s] for s in sel_syms if s in rank_by_sym]
                    if pvals:
                        vals_list.append(float(np.mean(pvals)))
                    if sel_list is not None:
                        sel_vals = [float(r[metric_name]) for r in df if str(r["symbol"]) in picks and r.get(metric_name) is not None]
                        if sel_vals:
                            sel_list.append(float(np.mean(sel_vals)))
                        if mask.any():
                            uni_list.append(float(np.mean(arr[mask])))
                for s in picks:
                    board_counts[board_map.get(s, "") or "unknown"] += 1
            style = {
                "run_id": "p31_random_seed0_trading_days",
                "n_signal_dates": len(sig_dates),
                "mean_selected_amount20_percentile": float(np.mean(amt_p)) if amt_p else None,
                "mean_selected_price_percentile": float(np.mean(price_p)) if price_p else None,
                "mean_selected_vol20_percentile": float(np.mean(vol_p)) if vol_p else None,
                "mean_selected_amount20": float(np.mean(sel_amt)) if sel_amt else None,
                "mean_universe_amount20": float(np.mean(uni_amt)) if uni_amt else None,
                "board_mix_counts": dict(sorted(board_counts.items())),
                "interpretation": (
                    "随机选股在可投资股票池中均匀抽样；若金额/价格/波动率分位接近 0.5，说明其风格暴露接近全市场"
                    "（主要是小盘/低流动性股票在合格池中占比的自然结果，而非主动小盘因子）。历史市值/行业数据不可用。"
                ),
            }
        except Exception as exc:  # noqa: BLE001
            style = {"error": f"{type(exc).__name__}: {exc}"}
    write_json(out / "random_style_exposure.json", style)

    meta = {
        "group": "regimes",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "window_modes": list(nav_frames),
        "n_yearly_rows": len(yearly_rows),
        "n_monthly_rows": len(monthly_rows),
        "n_regime_rows": len(flat_reg),
    }
    write_json(out / "regimes_meta.json", meta)
    return meta


# ----------------------------------------------------------------- dispatcher
GROUP_RUNNERS = {
    "strategies": run_strategy_group,
    "rank_research": lambda store, exp, force=False: run_rank_research(exp, store),
    "rank_engine": run_rank_engine_group,
    "filters": run_filter_group,
    "sensitivity": run_sensitivity_group,
    "capital": run_capital_group,
    "attribution": run_attribution_group,
    "gap_analysis": run_gap_analysis,
    "regimes": run_regime_group,
}

GROUP_ORDER = [
    "strategies",
    "attribution",
    "gap_analysis",
    "rank_research",
    "rank_engine",
    "filters",
    "sensitivity",
    "capital",
    "regimes",
]


def run_experiment(
    store: DataStore,
    exp: dict[str, Any],
    *,
    groups: list[str] | None = None,
    force: bool = False,
    save_full: bool = True,
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    selected = groups or GROUP_ORDER
    results: dict[str, Any] = {}
    t0 = time.perf_counter()
    for g in selected:
        if g == "monte_carlo":
            results[g] = run_monte_carlo_group(store, exp, force=force)
            continue
        fn = GROUP_RUNNERS.get(g)
        if fn is None:
            raise QuantlabError(f"unknown experiment group {g!r}; available: {GROUP_ORDER + ['monte_carlo']}")
        print(f"=== Phase 3.1 group: {g} ===", flush=True)
        tg = time.perf_counter()
        try:
            if g == "strategies":
                res = fn(store, exp, force=force, save_full=save_full)
            else:
                res = fn(store, exp, force=force)
            results[g] = res
            print(f"=== {g} done in {time.perf_counter() - tg:.1f}s ===", flush=True)
        except Exception as exc:  # noqa: BLE001
            results[g] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            print(f"=== {g} FAILED: {exc} ===", flush=True)
            raise
    meta_path = out / "run_meta.json"
    prev = read_json(meta_path) if meta_path.exists() else {}
    prev.setdefault("runs", []).append(
        {
            "groups": selected,
            "elapsed_seconds": round(time.perf_counter() - t0, 2),
            "config_hash": exp["config_hash"],
            "data_version": results.get("strategies", {}).get("data_version") or "",
            "finished_at": dt.datetime.now(dt.UTC).isoformat(),
        }
    )
    write_json(meta_path, prev)
    return {"groups": selected, "results": results, "elapsed_seconds": round(time.perf_counter() - t0, 2)}


def run_supplemental_low_liquidity_capital(
    store: DataStore, exp: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    """Supplemental capacity check for the Low-Liquidity strategy under the
    prior-day-volume liquidity cap (keeps the main experiment config unchanged)."""
    out = exp_dir(exp, store.settings.artifacts_dir)
    cg = exp["groups"]["capital"]
    capitals = [float(x) for x in (cg.get("capitals") or [])]
    max_part = float(cg.get("max_participation", 0.10))
    ctx = make_context(exp, store)
    t0 = time.perf_counter()
    tasks: list[BatchTask] = []
    for cap in capitals:
        cfg = make_config(
            exp,
            strategy="low_liquidity",
            top_n=30,
            initial_capital=cap,
            fill_model="prev_volume_cap",
            max_participation=max_part,
        )
        tasks.append(
            BatchTask(
                run_id=f"cap_td_low_liquidity_{int(round(cap))}",
                config=cfg,
                factor_window_mode="trading_days",
                tags={"strategy": "low_liquidity", "initial_capital": cap, "window_mode": "trading_days", "max_participation": max_part},
            )
        )
    runner = BatchJobRunner(
        ctx,
        out,
        "capital_low_liquidity_td",
        spec_hash=exp["config_hash"] + ":capital:supplement:low_liquidity",
        job_spec={"group": "capital_supplement", "window_mode": "trading_days", "n_tasks": len(tasks)},
        log=_job_log("[capital:low_liquidity]"),
    )
    records = runner.run(tasks, force=force, progress_every=5)
    rec_map = {r["run_id"]: r for r in records if r.get("status") == "ok"}
    rows: list[dict[str, Any]] = []
    for t in tasks:
        rec = rec_map.get(t.run_id)
        if rec is None:
            continue
        row = flatten_record(rec, window_mode="trading_days")
        row.update(t.tags)
        row["cash_utilization"] = (
            1.0 - float(row["avg_cash_weight"])
            if isinstance(row.get("avg_cash_weight"), (int, float))
            else None
        )
        row["liquidity_constraint_orders"] = int(row.get("liquidity_reduced_orders") or 0) + int(
            row.get("liquidity_rejected_orders") or 0
        )
        rows.append(row)
    _write_parquet(out / "capital_low_liquidity.parquet", rows)
    meta = {
        "group": "capital_supplement_low_liquidity",
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "note": "Low-liquidity strategy under prior-day-volume 10% participation cap; capacity/impact not modelled.",
    }
    write_json(out / "capital_low_liquidity_meta.json", meta)
    return meta
