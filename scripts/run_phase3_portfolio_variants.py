"""Run Phase 3 portfolio backtest variants (experiments 3, 4 and 5) on real data.

Usage:
  QUANTLAB_DATA_DIR=... QUANTLAB_ARTIFACTS_DIR=... uv run python scripts/run_phase3_portfolio_variants.py

Writes a JSON summary under artifacts/research/experiments/portfolio_variants.json.
Uses the frozen Phase 2 `reversal_20` strategy configuration
(configs/strategies/reversal_20.yaml) as the common reference; each run changes
exactly one variable.  No parameters are tuned on any period.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from quantlab.config import Settings
from quantlab.experiments.configs import config_from_file
from quantlab.portfolio.runner import run_portfolio_from_store
from quantlab.storage.store import DataStore

RUN_PREFIX = "p3_"


def _metric_summary(res: Any) -> dict[str, Any]:
    m = res.metrics
    return {
        "run_id": res.run_id,
        "cumulative_return": m.get("cumulative_return"),
        "annualized_return": m.get("annualized_return"),
        "sharpe": m.get("sharpe"),
        "max_drawdown": m.get("max_drawdown"),
        "final_nav": m.get("final_nav"),
        "total_costs": m.get("total_costs"),
        "costs_over_avg_nav": m.get("costs_over_avg_nav"),
        "turnover_annualized": m.get("turnover_annualized"),
        "trade_count": m.get("trade_count"),
        "avg_positions": m.get("avg_positions"),
        "total_return_excess_ew": (res.comparison.get("equal_weight") or {}).get("cumulative_return_excess"),
        "rejected_orders": (res.info or {}).get("rejected_order_count"),
        "config_hash": res.config_hash,
        "input_hash": res.input_hash,
        "data_version": res.data_version,
    }


def _run(store: DataStore, cfg: Any, run_id: str, **kwargs: Any) -> dict[str, Any]:
    art = store.settings.artifacts_dir / "backtests" / run_id / "metrics.json"
    if art.exists() and not kwargs.get("force"):
        data = json.loads(art.read_text(encoding="utf-8"))
        m = data.get("metrics") or {}
        compare = data.get("comparison") or {}
        return {
            "run_id": run_id,
            "cumulative_return": m.get("cumulative_return"),
            "annualized_return": m.get("annualized_return"),
            "sharpe": m.get("sharpe"),
            "max_drawdown": m.get("max_drawdown"),
            "final_nav": m.get("final_nav"),
            "total_costs": m.get("total_costs"),
            "costs_over_avg_nav": m.get("costs_over_avg_nav"),
            "turnover_annualized": m.get("turnover_annualized"),
            "trade_count": m.get("trade_count"),
            "avg_positions": m.get("avg_positions"),
            "total_return_excess_ew": (compare.get("equal_weight") or {}).get("cumulative_return_excess"),
            "config_hash": data.get("config_hash"),
            "input_hash": data.get("input_hash"),
            "data_version": data.get("data_version"),
            "reused_existing": True,
        }
    t = time.perf_counter()
    res = run_portfolio_from_store(store, cfg, run_id=run_id, generate_report=True, **kwargs)
    out = _metric_summary(res)
    out["elapsed_seconds"] = round(time.perf_counter() - t, 2)
    out["reused_existing"] = False
    return out


def main() -> None:
    store = DataStore(Settings())
    store.init()
    _, base = config_from_file(Path("configs/strategies/reversal_20.yaml"))
    out_dir = store.settings.artifacts_dir / "research" / "experiments"
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {"base_config_hash": base.config_hash(), "experiments": {}}

    # Experiment 1/5: baseline (valid_observations) and trading_days window mode
    result["experiments"]["exp1_baseline_valid_observations"] = _run(store, base, "p3_rev20_baseline")
    result["experiments"]["exp5_window_trading_days"] = _run(
        store, base, "p3_rev20_trading_days", factor_window_mode="trading_days"
    )
    # Cost reference (frozen Phase 2 cost0 run reused if present)
    cost0 = store.settings.artifacts_dir / "backtests" / "pf_rev_cost0" / "metrics.json"
    if cost0.exists():
        d = json.loads(cost0.read_text(encoding="utf-8"))
        m = d.get("metrics") or {}
        result["experiments"]["exp1_cost0_reference"] = {
            "run_id": "pf_rev_cost0",
            "cumulative_return": m.get("cumulative_return"),
            "annualized_return": m.get("annualized_return"),
            "sharpe": m.get("sharpe"),
            "max_drawdown": m.get("max_drawdown"),
            "reused_existing": True,
        }

    # Experiment 3: rebalance frequency (same frozen parameters)
    freq_cfg = {
        "daily": replace(base, rebalance="daily"),
        "weekly": base,
        "biweekly_every_10": replace(base, rebalance="every_n", rebalance_every_n=10),
        "monthly": replace(base, rebalance="monthly"),
    }
    for label, cfg in freq_cfg.items():
        run_id = "p3_rev20_baseline" if label == "weekly" else f"p3_exp3_{label}"
        result["experiments"][f"exp3_freq_{label}"] = _run(store, cfg, run_id)

    # Experiment 4: one-variable risk filters relative to an all-filters-off reference.
    # Note: engine PIT universe always requires a listed, non-delisted symbol with a
    # tradable bar; `reference_no_filters` turns off the optional filters only.
    ref_cfg = replace(
        base,
        exclude_st=False,
        exclude_suspended=False,
        exclude_zero_volume=False,
        min_listing_days=0,
        min_price=0.0,
        min_avg_amount_20=0.0,
    )
    result["experiments"]["exp4_reference_no_optional_filters"] = _run(store, ref_cfg, "p3_exp4_reference")
    filter_variants: dict[str, Any] = {
        "st_exclude_research": replace(ref_cfg, exclude_st=True, universe_mode="research"),
        "st_exclude_strict": replace(ref_cfg, exclude_st=True, universe_mode="strict"),
        "exclude_suspended": replace(ref_cfg, exclude_suspended=True),
        "exclude_zero_volume": replace(ref_cfg, exclude_zero_volume=True),
        "min_price_2": replace(ref_cfg, min_price=2.0),
        "min_price_5": replace(ref_cfg, min_price=5.0),
        "min_avg_amount_50m": replace(ref_cfg, min_avg_amount_20=5.0e7),
        "min_avg_amount_100m": replace(ref_cfg, min_avg_amount_20=1.0e8),
        "min_listing_days_250": replace(ref_cfg, min_listing_days=250),
        "min_listing_days_500": replace(ref_cfg, min_listing_days=500),
    }
    for label, cfg in filter_variants.items():
        result["experiments"][f"exp4_filter_{label}"] = _run(store, cfg, f"p3_exp4_{label}")

    # Combined frozen baseline for comparison
    result["experiments"]["exp4_frozen_baseline"] = result["experiments"]["exp1_baseline_valid_observations"]
    out_path = out_dir / "portfolio_variants.json"
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print(f"wrote {out_path}")
    for k, v in result["experiments"].items():
        print(
            f"{k:<44} cum={v.get('cumulative_return')} ann={v.get('annualized_return')} "
            f"sharpe={v.get('sharpe')} maxdd={v.get('max_drawdown')} turnover={v.get('turnover_annualized')}"
        )


if __name__ == "__main__":
    main()
