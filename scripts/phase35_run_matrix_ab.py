"""Phase 3.5 formal experiment matrix — Group A benchmarks & Group B single factors."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time

from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import _base, load_phase33_config
from quantlab.experiments.phase35_common import (
    ART,
    DATA,
    EXP_DIR,
    OVERLAY_PATH,
    clean,
    index_metrics,
    summarize_backtest,
    write_json,
)
from quantlab.storage.store import DataStore, Settings

MAT = EXP_DIR / "matrix"
RUNS = MAT / "runs"
NAV = MAT / "nav"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    RUNS.mkdir(parents=True, exist_ok=True)
    NAV.mkdir(parents=True, exist_ok=True)
    exp = load_phase33_config()
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    overlay = load_overlay(OVERLAY_PATH)
    print(f"overlay rows={overlay.height}", flush=True)
    t0 = time.time()
    group_a: list[dict] = []
    group_b: list[dict] = []
    # A1/A2 index benchmarks
    for label, sym in (("A1_CSI500", "000905"), ("A2_CSI1000", "000852")):
        rec_path = RUNS / f"{label}.json"
        if rec_path.exists() and not args.force:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
        else:
            im = index_metrics(store, sym, dt.date(2016, 1, 4), dt.date(2025, 12, 31))
            rec = clean(
                {
                    "run_id": label,
                    "group": "A",
                    "label": label,
                    "kind": "index_benchmark",
                    "index_symbol": sym,
                    "metrics": {
                        "cumulative_return": im.get("cumulative_return"),
                        "annualized_return": im.get("annualized_return"),
                        "annualized_volatility": im.get("annualized_volatility"),
                        "sharpe": im.get("sharpe"),
                        "max_drawdown": im.get("max_drawdown"),
                        "positive_years": im.get("positive_years"),
                    },
                    "yearly_returns": im.get("yearly_returns"),
                    "active_metrics": {},
                    "extra": im,
                    "data_trust_tier": "official_index_price_excludes_dividends",
                }
            )
            write_json(rec_path, rec)
        group_a.append(rec)
        print("A index", label, rec["metrics"].get("cumulative_return"), flush=True)
    # engine context with remediation overlay
    ctx = BatchContext(
        store,
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        warmup_calendar_days=250,
        benchmark_index="000905",
        float_shares_overlay=overlay,
    )
    specs = [
        # (group, label, config overrides, data_trust_tier, extra tags)
        (
            "A",
            "A3_EW_universe_gross",
            {
                "strategy": "equal_weight",
                "top_n": 0,
                "commission_rate": 0.0,
                "min_commission": 0.0,
                "stamp_duty_mode": "off",
                "transfer_fee_mode": "off",
                "slippage_mode": "off",
                "cash_buffer": 0.0,
                "max_weight": 1.0,
            },
            "gross_model_no_costs",
        ),
        (
            "A",
            "A4_EW_tradable",
            {"strategy": "equal_weight", "top_n": 0},
            "tradable_model_documented_gaps",
        ),
        (
            "A",
            "A5_random_selection",
            {"strategy": "random_selection", "top_n": 30, "random_seed": 0},
            "deterministic_random_seed0",
        ),
        (
            "A",
            "A6_style_matched_random",
            {
                "strategy": "matched_random",
                "top_n": 30,
                "match_variables": ("market_cap", "industry", "amount_mean_20", "volatility_20"),
                "match_target_factor": "amount_mean_20",
                "match_method": "nearest",
                "match_max_distance": 0.25,
                "random_seed": 0,
            },
            "style_matched_random_nearest",
        ),
        (
            "B",
            "B1_min_float_cap_remediated",
            {"strategy": "single_factor_bottom", "factor": "float_market_cap", "top_n": 30},
            "estimated_float_remediated_primary",
        ),
        (
            "B",
            "B2_min_total_cap",
            {"strategy": "single_factor_bottom", "factor": "market_cap", "top_n": 30},
            "market_data_total_shares_incl_estimated",
        ),
        (
            "B",
            "B3_low_amount",
            {"strategy": "low_liquidity", "factor": "amount_mean_20", "top_n": 30},
            "market_data",
        ),
        (
            "B",
            "B4_low_volatility",
            {"strategy": "cross_sectional_low_vol", "factor": "volatility_20", "top_n": 30},
            "market_data_adj_close",
        ),
        (
            "B",
            "B5_moderate_reversal",
            {
                "strategy": "rank_band_reversal",
                "factor": "reversal_20",
                "top_n": 30,
                "rank_start": 11,
                "rank_end": 110,
                "rank_sample": "random",
                "random_seed": 0,
            },
            "market_data_rank_band_11_110",
        ),
    ]
    for grp, label, ov, tier in specs:
        rec_path = RUNS / f"{label}.json"
        if rec_path.exists() and not args.force:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
            print("reuse", label, flush=True)
        else:
            cfg = _base(exp, **ov)
            t1 = time.time()
            try:
                res = ctx.run_backtest(
                    cfg, factor_window_mode="trading_days", factor_max_calendar_span=None
                )
                rec = summarize_backtest(
                    label, grp, label, res, nav_dir=NAV, extra={"config_hash": cfg.config_hash()}
                )
                rec["data_trust_tier"] = tier
                rec["config"] = {"overrides": {k: list(v) if isinstance(v, tuple) else v for k, v in ov.items()}}
                write_json(rec_path, rec)
                print(
                    f"{grp} {label}: cum={rec['metrics']['cumulative_return']} "
                    f"sharpe={rec['metrics']['sharpe']} mdd={rec['metrics']['max_drawdown']} "
                    f"({time.time()-t1:.1f}s)",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001
                print(f"ERROR {label}: {type(exc).__name__}: {exc}", flush=True)
                rec = {"run_id": label, "group": grp, "label": label, "error": f"{type(exc).__name__}: {exc}", "data_trust_tier": tier}
                write_json(rec_path, clean(rec))
        if grp == "A":
            group_a.append(rec)
        else:
            group_b.append(rec)
    # include pre-remediation B1 from revalidation (preserved reference)
    rev = ART / "experiments" / "phase3_5" / "revalidation" / "revalidation.json"
    if rev.exists():
        rv = json.loads(rev.read_text(encoding="utf-8"))
        pre = rv["strategies"].get("min_float_cap")
        if pre:
            rec = {
                "run_id": "B1_min_float_cap_pre_remediation",
                "group": "B",
                "label": "B1_min_float_cap_pre_remediation",
                "metrics": {
                    "cumulative_return": pre.get("cumulative_pre"),
                    "annualized_return": pre.get("annualized_pre"),
                    "sharpe": pre.get("sharpe_pre"),
                    "max_drawdown": pre.get("max_drawdown_pre"),
                    "total_costs": pre.get("cost_pre"),
                    "turnover_annualized": pre.get("turnover_pre"),
                },
                "data_trust_tier": "pre_remediation_biased_reference",
                "note": "Preserved pre-remediation reference showing survivorship bias; not a candidate model.",
                "delisted_selection": {
                    "delisted_selected_rows": pre.get("delisted_selected_rows_pre"),
                    "delisting_settlement_pnl": pre.get("delisting_settlement_pnl_pre"),
                },
            }
            group_b.append(clean(rec))
    write_json(MAT / "group_a.json", clean({"group": "A", "rows": group_a, "n_runs": len(group_a)}))
    write_json(MAT / "group_b.json", clean({"group": "B", "rows": group_b, "n_runs": len(group_b)}))
    print(f"Group A/B done in {time.time()-t0:.1f}s; runs A={len(group_a)} B={len(group_b)}")


if __name__ == "__main__":
    main()
