"""Phase 3.5 benchmark anomaly correction (preserve old artifacts, new version).

Root cause (independently verified): Phase 3.5 A3/A4 used the engine
``equal_weight`` strategy with ``top_n=0`` (equal_weight_all) at 1,000,000 CNY
initial capital and integer 100-share lots over the full ~4,000-name SH/SZ
universe.  Target value per name (~250 CNY) is below one board lot, so ~98% of
capital stayed in cash and the resulting series was a cash proxy (+4.00% /
-0.75%, vol 0.57-0.63%), not an equal-weight market benchmark.  The engine's
fractional-share gross EW benchmark (``benchmark_ew_nav``) over 2016-2025 is
+55.85% with 24.64% annualized volatility; an independent raw-Parquet
implementation reproduces it (+56.93%, daily return corr 0.999996) within
threshold.

Old artifacts under ``artifacts/experiments/phase3_5`` are never modified.
This module writes the new experiment version to
``artifacts/experiments/phase3_5_benchmark_v2``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.agent.benchmark import (
    DEFAULT_THRESHOLDS,
    audit_benchmark_series,
    cash_benchmark,
    cross_validate_ew,
    independent_theoretical_ew,
    index_benchmark,
    series_metrics,
)
from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import _base, load_phase33_config
from quantlab.storage.store import DataStore

CORRECTION_SCHEMA = "phase4_phase35_benchmark_correction_v1"
SWEEP_CAPITALS = [100_000, 300_000, 1_000_000, 5_000_000, 10_000_000, 100_000_000, 1_000_000_000]
OVERLAY_REL = "research/phase3_5/remediation/float_shares_remediated.parquet"


def _out_dir(store: DataStore) -> Path:
    out = Path(store.settings.artifacts_dir) / "experiments" / "phase3_5_benchmark_v2"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def _ctx(store: DataStore) -> BatchContext:
    overlay_path = Path(store.settings.artifacts_dir) / OVERLAY_REL
    overlay = load_overlay(overlay_path) if overlay_path.exists() else None
    return BatchContext(
        store,
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        warmup_calendar_days=250,
        benchmark_index="000905",
        float_shares_overlay=overlay,
    )


def _compact_daily(daily: pl.DataFrame) -> pl.DataFrame:
    cols = [
        c
        for c in (
            "date", "nav", "cash", "position_value", "position_weight", "cash_weight",
            "n_positions", "benchmark_ew_nav", "benchmark_index_nav", "trade_count",
            "rejected_order_count",
        )
        if c in daily.columns
    ]
    return daily.select(cols)


def _metrics_with_audit(
    *,
    name: str,
    daily: pl.DataFrame,
    role: str,
    expected_fully_invested: bool,
    market_vol: float,
    start: dt.date,
    end: dt.date,
    extra_daily_col: str | None = None,
) -> dict[str, Any]:
    nav = daily["nav"].to_numpy().astype(np.float64)
    m = series_metrics(daily["date"].to_list(), nav, initial_nav=float(nav[0]) if False else 1_000_000.0)
    audit = audit_benchmark_series(
        name=name, daily=daily, role=role,
        expected_fully_invested=expected_fully_invested, market_vol=market_vol,
        benchmark_start=start, benchmark_end=end,
    )
    out = {
        "name": name,
        "role": role,
        "metrics": _clean(m),
        "avg_cash_weight": float(daily["cash_weight"].mean()) if "cash_weight" in daily.columns else None,
        "avg_positions": float(daily["n_positions"].mean()) if "n_positions" in daily.columns else None,
        "min_positions": int(daily["n_positions"].min()) if "n_positions" in daily.columns else None,
        "max_positions": int(daily["n_positions"].max()) if "n_positions" in daily.columns else None,
        "audit": audit,
    }
    if extra_daily_col and extra_daily_col in daily.columns:
        out["benchmark_ew_metrics"] = _clean(
            series_metrics(daily["date"].to_list(), daily[extra_daily_col].to_numpy().astype(np.float64), initial_nav=1_000_000.0)
        )
    return _clean(out)


def capital_sweep(store: DataStore, *, capitals: list[int] | None = None, force: bool = False) -> dict[str, Any]:
    """Run equal_weight_all tradable EW across initial capitals (checkpointed)."""
    out = _out_dir(store) / "capital_sweep"
    out.mkdir(parents=True, exist_ok=True)
    caps = capitals or SWEEP_CAPITALS
    exp = load_phase33_config()
    ctx = _ctx(store)
    dv = ctx.data_version
    rows: list[dict[str, Any]] = []
    for cap in caps:
        rec_path = out / f"cap_{int(cap)}.json"
        nav_path = out / f"cap_{int(cap)}.parquet"
        if rec_path.exists() and nav_path.exists() and not force:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
            if rec.get("data_version") == dv and rec.get("capital") == float(cap):
                rows.append(rec)
                continue
        t0 = time.time()
        cfg = _base(exp, strategy="equal_weight", top_n=0, initial_capital=float(cap))
        res = ctx.run_backtest(cfg, factor_window_mode="trading_days", factor_max_calendar_span=None)
        daily = res.daily
        m = series_metrics(daily["date"].to_list(), daily["nav"].to_numpy().astype(np.float64), initial_nav=float(cap))
        audit = audit_benchmark_series(
            name=f"tradable_EW_cap_{int(cap)}", daily=daily,
            role="tradable_equal_weight", expected_fully_invested=True,
            market_vol=float(res.benchmark_metrics["equal_weight"]["annualized_volatility"]),
            benchmark_start=dt.date(2016, 1, 4), benchmark_end=dt.date(2025, 12, 31),
        )
        rec = _clean({
            "schema": "phase4_capital_sweep_row_v1",
            "capital": float(cap),
            "run_id": f"p35v2_EW_tradable_cap_{int(cap)}",
            "config": {
                "strategy": "equal_weight", "top_n": 0, "initial_capital": float(cap),
                "commission_rate": cfg.commission_rate, "min_commission": cfg.min_commission,
                "slippage_bps": cfg.slippage_bps, "board_lot_rules": cfg.board_lot_rules,
            },
            "config_hash": cfg.config_hash(),
            "data_version": dv,
            "metrics": m,
            "avg_cash_weight": float(daily["cash_weight"].mean()),
            "min_cash_weight": float(daily["cash_weight"].min()),
            "avg_positions": float(daily["n_positions"].mean()),
            "max_positions": int(daily["n_positions"].max()),
            "total_trade_count": int(daily["trade_count"].sum()) if "trade_count" in daily.columns else None,
            "rejected_order_count": res.info.get("rejected_order_count"),
            "benchmark_ew_metrics": res.benchmark_metrics.get("equal_weight"),
            "audit": audit,
            "elapsed_seconds": round(time.time() - t0, 2),
        })
        _compact_daily(daily).write_parquet(nav_path)
        _write_json(rec_path, rec)
        rows.append(rec)
        print(
            f"[capital-sweep] cap={int(cap):,} cum={m.get('cumulative_return')} vol={m.get('annualized_volatility')} "
            f"cash={rec['avg_cash_weight']:.4f} pos={rec['avg_positions']:.0f} audit={audit['overall_status']} "
            f"({rec['elapsed_seconds']}s)",
            flush=True,
        )
    rows.sort(key=lambda r: r["capital"])
    payload = _clean({
        "schema": "phase4_phase35_capital_sweep_v1",
        "data_version": dv,
        "capitals": [float(c) for c in sorted(float(r["capital"]) for r in rows)],
        "rows": rows,
        "note": (
            "All cells retain real cash/lot/fee/suspension/limit rules.  Small capitals cannot hold "
            "thousands of names with 100-share lots; cash ratio is the diagnostic."
        ),
    })
    _write_json(out / "capital_sweep.json", payload)
    return payload


def run_correction(store: DataStore, *, force: bool = False, run_capitals: bool = True) -> dict[str, Any]:
    out = _out_dir(store)
    t_all = time.time()
    exp = load_phase33_config()
    ctx = _ctx(store)
    dv = ctx.data_version
    start, end = dt.date(2016, 1, 1), dt.date(2025, 12, 31)
    first_day = dt.date(2016, 1, 4)
    # 1) theoretical EW independent implementation
    ind = independent_theoretical_ew(store, start, end)
    theo = {
        "benchmark_id": "theoretical_equal_weight",
        "return_type": "total_return_portfolio",
        "method": ind["method"],
        "metrics": ind["metrics"],
        "n_symbols": ind["n_symbols"],
        "note": "Fractional shares, zero costs/lots, weekly open rebalance, full SH/SZ research universe.",
    }
    # 2) engine theoretical benchmark + old A3/A4 definitions rerun as new version
    cfg_old_a3 = _base(
        exp, strategy="equal_weight", top_n=0, commission_rate=0.0, min_commission=0.0,
        stamp_duty_mode="off", transfer_fee_mode="off", slippage_mode="off",
        cash_buffer=0.0, max_weight=1.0,
    )
    cfg_old_a4 = _base(exp, strategy="equal_weight", top_n=0)
    res_a3 = ctx.run_backtest(cfg_old_a3, factor_window_mode="trading_days", factor_max_calendar_span=None)
    res_a4 = ctx.run_backtest(cfg_old_a4, factor_window_mode="trading_days", factor_max_calendar_span=None)
    cross = cross_validate_ew(ind, res_a4.daily, engine_initial_capital=cfg_old_a4.initial_capital)
    market_vol = float(theo["metrics"]["annualized_volatility"])
    old_a3 = _metrics_with_audit(
        name="A3_EW_universe_gross", daily=res_a3.daily, role="equal_weight_universe_gross",
        expected_fully_invested=True, market_vol=market_vol, start=first_day, end=end,
        extra_daily_col="benchmark_ew_nav",
    )
    old_a3["label"] = "legacy A3 definition (equal_weight_all, integer lots @1M, costs off) — cash-constrained, NOT theoretical EW"
    old_a4 = _metrics_with_audit(
        name="A4_EW_tradable", daily=res_a4.daily, role="equal_weight_universe_tradable",
        expected_fully_invested=True, market_vol=market_vol, start=first_day, end=end,
        extra_daily_col="benchmark_ew_nav",
    )
    old_a4["label"] = "legacy A4 definition (equal_weight_all, integer lots @1M, standard costs) — tradable small-capital EW"
    # save corrected A3/A4 daily artifacts (new version prefix)
    _compact_daily(res_a3.daily).write_parquet(out / "p35v2_A3_legacy_definition_daily.parquet")
    _compact_daily(res_a4.daily).write_parquet(out / "p35v2_A4_legacy_definition_daily.parquet")
    # corrected benchmark daily: theoretical EW series
    pl.DataFrame(
        {
            "date": ind["dates"],
            "theoretical_ew_nav": ind["nav"] * 1_000_000.0,
            "engine_benchmark_ew_nav": res_a4.daily["benchmark_ew_nav"].to_numpy(),
        }
    ).write_parquet(out / "benchmark_theoretical_ew.parquet")
    # 3) index + cash benchmarks
    indices = {}
    for sym, bid in (("000300", "csi300"), ("000905", "csi500"), ("000852", "csi1000"), ("932000", "csi2000")):
        b = index_benchmark(store, sym, start, end)
        indices[bid] = _clean({
            "benchmark_id": bid,
            "symbol": sym,
            "return_type": "price_index",
            "metrics": b["metrics"],
            "note": b.get("note"),
        })
        pl.DataFrame({"date": b["dates"], "nav": b["nav"]}).write_parquet(out / f"benchmark_{bid}.parquet")
    dates = ind["dates"]
    cash = cash_benchmark(dates, annual_rate=0.0)
    pl.DataFrame({"date": dates, "nav": cash["nav"]}).write_parquet(out / "benchmark_cash.parquet")
    # 4) random Top30 / style-matched random rerun under corrected experiment version
    extras: dict[str, Any] = {}
    for rid, ov, role in (
        (
            "A5_random_selection",
            {"strategy": "random_selection", "top_n": 30, "random_seed": 0},
            "random_top_n",
        ),
        (
            "A6_style_matched_random",
            {
                "strategy": "matched_random", "top_n": 30,
                "match_variables": ("market_cap", "industry", "amount_mean_20", "volatility_20"),
                "match_target_factor": "amount_mean_20", "match_method": "nearest",
                "match_max_distance": 0.25, "random_seed": 0,
            },
            "style_matched_random",
        ),
    ):
        cfg = _base(exp, **ov)
        res = ctx.run_backtest(cfg, factor_window_mode="trading_days", factor_max_calendar_span=None)
        m = series_metrics(res.daily["date"].to_list(), res.daily["nav"].to_numpy().astype(np.float64), initial_nav=cfg.initial_capital)
        audit = audit_benchmark_series(
            name=rid, daily=res.daily, role=role, expected_fully_invested=True,
            market_vol=market_vol, benchmark_start=first_day, benchmark_end=end,
        )
        _compact_daily(res.daily).write_parquet(out / f"p35v2_{rid}_daily.parquet")
        extras[rid] = _clean({
            "run_id": f"p35v2_{rid}",
            "role": role,
            "metrics": m,
            "avg_cash_weight": float(res.daily["cash_weight"].mean()),
            "avg_positions": float(res.daily["n_positions"].mean()),
            "turnover_annualized": res.metrics.get("turnover_annualized"),
            "total_costs": res.metrics.get("total_costs"),
            "benchmark_ew_metrics": res.benchmark_metrics.get("equal_weight"),
            "audit": audit,
            "config_hash": cfg.config_hash(),
        })
    # 5) capital sweep (checkpointed; can be long)
    sweep = capital_sweep(store, force=force) if run_capitals else None
    # 6) before/after comparison + affected conclusions
    old_dir = Path(store.settings.artifacts_dir) / "experiments" / "phase3_5" / "matrix" / "runs"
    old_records: dict[str, Any] = {}
    for label in ("A3_EW_universe_gross", "A4_EW_tradable", "A5_random_selection", "A6_style_matched_random"):
        p = old_dir / f"{label}.json"
        if p.exists():
            old_records[label] = json.loads(p.read_text(encoding="utf-8"))
    before_after = _clean({
        "schema": "phase4_phase35_before_after_v1",
        "data_version": dv,
        "old_artifact_dir": str(old_dir.parent.parent),
        "new_artifact_dir": str(out),
        "old_definitions_preserved": True,
        "rows": {
            "A3_EW_universe_gross": {
                "old_cumulative_return": old_records.get("A3_EW_universe_gross", {}).get("metrics", {}).get("cumulative_return"),
                "old_annualized_volatility": old_records.get("A3_EW_universe_gross", {}).get("metrics", {}).get("annualized_volatility"),
                "old_average_cash_weight": old_records.get("A3_EW_universe_gross", {}).get("metrics", {}).get("avg_cash_weight"),
                "rerun_cumulative_return": old_a3["metrics"].get("cumulative_return"),
                "rerun_annualized_volatility": old_a3["metrics"].get("annualized_volatility"),
                "rerun_avg_cash_weight": old_a3["avg_cash_weight"],
                "audit_status": old_a3["audit"]["overall_status"],
                "correct_role": "tradable_capital_constrained_equal_weight_1M_not_theoretical_EW",
            },
            "A4_EW_tradable": {
                "old_cumulative_return": old_records.get("A4_EW_tradable", {}).get("metrics", {}).get("cumulative_return"),
                "old_annualized_volatility": old_records.get("A4_EW_tradable", {}).get("metrics", {}).get("annualized_volatility"),
                "old_average_cash_weight": old_records.get("A4_EW_tradable", {}).get("metrics", {}).get("avg_cash_weight"),
                "rerun_cumulative_return": old_a4["metrics"].get("cumulative_return"),
                "rerun_annualized_volatility": old_a4["metrics"].get("annualized_volatility"),
                "rerun_avg_cash_weight": old_a4["avg_cash_weight"],
                "audit_status": old_a4["audit"]["overall_status"],
                "correct_role": "tradable_capital_constrained_equal_weight_1M",
            },
        },
        "replacement_benchmarks": {
            "theoretical_equal_weight": theo["metrics"],
            "engine_benchmark_ew": res_a4.benchmark_metrics.get("equal_weight"),
            "cross_validation": cross,
            "csi300": indices["csi300"]["metrics"],
            "csi500": indices["csi500"]["metrics"],
            "csi1000": indices["csi1000"]["metrics"],
            "cash": cash["metrics"],
        },
        "affected_conclusions": [
            {
                "item": "Phase 3.5 benchmark table A3/A4 cumulative return / volatility",
                "status": "flagged_corrected_in_new_version",
                "detail": "A3 +4.00% / vol 0.63% and A4 -0.75% / vol 0.57% are cash-dominated capital-constrained runs, not equal-weight market benchmarks. True theoretical gross EW 2016-2025 is +55.85% (vol 24.64%); independent implementation +56.93%.",
            },
            {
                "item": "Model active return / tracking error vs EW in Phase 3.5 matrix",
                "status": "unaffected",
                "detail": "active_return_metrics used daily benchmark_ew_nav (fractional-share gross EW), which is independent of the A3/A4 strategy rows and was cross-validated.",
            },
            {
                "item": "Phase 3.1/3.2/3.3/3.5 equal_weight_universe strategy rows (-0.75%)",
                "status": "flagged_label",
                "detail": "Same equal_weight_all + 1M lots definition; must be labelled 'tradable small-capital EW (lots)' and never used as a market benchmark or as evidence that EW investing loses money.",
            },
            {
                "item": "Conclusions that single/multi-factor models beat/lose to 'EW benchmark' numerically",
                "status": "not_affected_if_vs_theoretical_or_must_recheck",
                "detail": "Reports quoting the theoretical/gross EW benchmark (+55.85% full period; engine benchmark_ew_nav for sub-periods) remain valid; reports quoting A3/A4 numbers must be re-read against the corrected benchmark set.",
            },
        ],
    })
    payload = _clean({
        "schema": CORRECTION_SCHEMA,
        "research_stage": "exploratory_historical_correction",
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "data_version": dv,
        "old_artifacts_preserved": True,
        "benchmark_system": {
            "1_theoretical_equal_weight": theo,
            "2_tradable_equal_weight": old_a4,
            "3_csi300": indices["csi300"],
            "4_csi500": indices["csi500"],
            "5_csi1000": indices["csi1000"],
            "5b_csi2000": indices["csi2000"],
            "6_random_top_n": extras.get("A5_random_selection"),
            "7_style_matched_random": extras.get("A6_style_matched_random"),
            "8_cash": {"benchmark_id": "cash", "return_type": "cash", "metrics": cash["metrics"]},
        },
        "legacy_A3_definition_audit": old_a3,
        "legacy_A4_definition_audit": old_a4,
        "theoretical_ew_cross_validation": cross,
        "capital_sweep_summary": {
            "schema": sweep["schema"],
            "capitals": sweep["capitals"],
            "rows": [
                {k: r[k] for k in ("capital", "metrics", "avg_cash_weight", "avg_positions", "audit") if k in r}
                for r in sweep["rows"]
            ],
        } if sweep else None,
        "thresholds": DEFAULT_THRESHOLDS,
        "elapsed_seconds": round(time.time() - t_all, 2),
    })
    _write_json(out / "benchmark_correction_v2.json", payload)
    _write_json(out / "before_after.json", before_after)
    _write_json(out / "audit_A3.json", old_a3["audit"])
    _write_json(out / "audit_A4.json", old_a4["audit"])
    return payload
