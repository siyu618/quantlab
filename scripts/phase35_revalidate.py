"""Phase 3.5 — revalidate 9 strategies before/after float-share remediation.

Runs the frozen Phase 3.3 base configuration with and without the Tencent
estimated float-share overlay for 253 delisted SH/SZ symbols.  Original Phase
3.3 artifacts are never modified; results are saved under
artifacts/experiments/phase3_5/revalidation/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import numpy as np
import polars as pl

from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import _base, load_phase33_config
from quantlab.storage.store import DataStore, Settings

ART = Path("/Users/zhiyutian/quantlab/artifacts")
DATA = Path("/Users/zhiyutian/quantlab/data")
OUT = ART / "experiments" / "phase3_5" / "revalidation"
OVERLAY_PATH = ART / "research" / "phase3_5" / "remediation" / "float_shares_remediated.parquet"

STRATEGIES = {
    "min_float_cap": {"strategy": "single_factor_bottom", "factor": "float_market_cap", "top_n": 30},
    "min_total_cap": {"strategy": "single_factor_bottom", "factor": "market_cap", "top_n": 30},
    "low_amount": {"strategy": "low_liquidity", "factor": "amount_mean_20", "top_n": 30},
    "low_turnover": {"strategy": "single_factor_bottom", "factor": "turnover_mean_20", "top_n": 30},
    "low_volatility": {"strategy": "cross_sectional_low_vol", "factor": "volatility_20", "top_n": 30},
    "reversal_20": {"strategy": "reversal_20", "factor": "reversal_20", "top_n": 30},
    "momentum_20": {"strategy": "cross_sectional_momentum", "factor": "momentum_20", "top_n": 30},
    "random_selection": {"strategy": "random_selection", "top_n": 30, "random_seed": 0},
    "equal_weight_universe": {"strategy": "equal_weight", "top_n": 0},
}


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)


def _clean(obj):
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if np.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def _run_side(
    ctx: BatchContext,
    exp: dict,
    delisted_syms: set[str],
    delisted_2016: set[str],
    label: str,
    out_dir: Path,
    *,
    force: bool = False,
    strategies: dict | None = None,
) -> dict:
    results: dict = {}
    side_dir = out_dir / label
    side_dir.mkdir(parents=True, exist_ok=True)
    for name, spec in (strategies or STRATEGIES).items():
        rec_path = side_dir / f"{name}.json"
        sig_path = side_dir / f"{name}_signals.parquet"
        if rec_path.exists() and sig_path.exists() and not force:
            results[name] = json.loads(rec_path.read_text(encoding="utf-8"))
            print(f"[{label}] reuse {name}", flush=True)
            continue
        t0 = time.time()
        cfg = _base(exp, **spec)
        res = ctx.run_backtest(
            cfg,
            factor_window_mode="trading_days",
            factor_max_calendar_span=None,
        )
        selected_rows = []
        if res.signals is not None and res.signals.height:
            sel = res.signals.filter(pl.col("selected") == True)  # noqa: E712
            selected_rows = [
                {"date": d, "symbol": s}
                for d, s in zip(sel["date"].to_list(), sel["symbol"].to_list(), strict=True)
            ]
            pl.DataFrame(selected_rows).write_parquet(sig_path)
        n_sel_rows = len(selected_rows)
        delisted_sel_rows = sum(1 for r in selected_rows if r["symbol"] in delisted_2016)
        delisted_sel_syms = sorted({r["symbol"] for r in selected_rows if r["symbol"] in delisted_2016})
        delisted_all_rows = sum(1 for r in selected_rows if r["symbol"] in delisted_syms)
        ca = (res.info or {}).get("corporate_actions") or {}
        m = res.metrics
        info = res.info or {}
        sel_info = info.get("selection") or {}
        rec = {
            "strategy": name,
            "side": label,
            "spec": spec,
            "run_config_hash": cfg.config_hash(),
            "metrics": {
                k: m.get(k)
                for k in (
                    "cumulative_return",
                    "annualized_return",
                    "annualized_volatility",
                    "sharpe",
                    "sortino",
                    "calmar",
                    "max_drawdown",
                    "total_costs",
                    "turnover_annualized",
                    "final_nav",
                    "avg_position_count",
                    "avg_cash_weight",
                    "n_trades",
                )
            },
            "yearly_returns": res.yearly_returns,
            "delisted_selection": {
                "selected_rows_total": n_sel_rows,
                "delisted_2016plus_selected_rows": delisted_sel_rows,
                "delisted_2016plus_selected_symbols": len(delisted_sel_syms),
                "delisted_2016plus_selected_symbol_list": delisted_sel_syms[:100],
                "delisted_any_selected_rows": delisted_all_rows,
                "delisting_settlement_count": ca.get("strategy_delisted_settlements", ca.get("delisted_settlements")),
                "delisting_settlement_proceeds": ca.get("strategy_delisted_settlement_proceeds", ca.get("delisted_settlement_proceeds")),
                "delisting_settlement_realized_pnl": ca.get("strategy_delisted_settlement_realized_pnl", ca.get("delisted_settlement_realized_pnl")),
            },
            "selection_stats": {
                "rebalances": sel_info.get("rebalances"),
                "avg_candidates": sel_info.get("avg_candidates"),
                "avg_eligible": sel_info.get("avg_eligible"),
                "avg_selected": sel_info.get("avg_selected"),
            },
            "elapsed_seconds": round(time.time() - t0, 2),
        }
        _write_json(rec_path, _clean(rec))
        results[name] = _clean(rec)
        print(
            f"[{label}] {name}: cum={rec['metrics']['cumulative_return']} sharpe={rec['metrics']['sharpe']} "
            f"delisted_sel_rows={delisted_sel_rows} t={rec['elapsed_seconds']}s",
            flush=True,
        )
    return results


def _compare(pre: dict, post: dict) -> dict:
    out = {}
    for name in pre:
        if name not in post:
            continue
        a = pre[name]
        b = post[name]
        ma = a["metrics"]
        mb = b["metrics"]
        # holdings overlap from saved signals
        pre_p = OUT / "pre" / f"{name}_signals.parquet"
        post_p = OUT / "post" / f"{name}_signals.parquet"
        jaccard = None
        same_frac = None
        if pre_p.exists() and post_p.exists():
            pa = pl.read_parquet(pre_p).group_by("date").agg(pl.col("symbol").alias("s"))
            pb = pl.read_parquet(post_p).group_by("date").agg(pl.col("symbol").alias("s"))
            j = pa.join(pb, on="date", how="inner", suffix="_b")
            vals = []
            same = []
            for sa, sb in zip(j["s"].to_list(), j["s_b"].to_list(), strict=True):
                A, B = set(sa), set(sb)
                if A or B:
                    vals.append(len(A & B) / len(A | B))
                if A:
                    same.append(len(A & B) / len(A))
            if vals:
                jaccard = float(np.mean(vals))
                same_frac = float(np.mean(same))
        out[name] = {
            "cumulative_pre": ma.get("cumulative_return"),
            "cumulative_post": mb.get("cumulative_return"),
            "cumulative_change": (
                (mb.get("cumulative_return") - ma.get("cumulative_return"))
                if ma.get("cumulative_return") is not None and mb.get("cumulative_return") is not None
                else None
            ),
            "annualized_pre": ma.get("annualized_return"),
            "annualized_post": mb.get("annualized_return"),
            "sharpe_pre": ma.get("sharpe"),
            "sharpe_post": mb.get("sharpe"),
            "max_drawdown_pre": ma.get("max_drawdown"),
            "max_drawdown_post": mb.get("max_drawdown"),
            "turnover_pre": ma.get("turnover_annualized"),
            "turnover_post": mb.get("turnover_annualized"),
            "cost_pre": ma.get("total_costs"),
            "cost_post": mb.get("total_costs"),
            "delisted_selected_rows_pre": a["delisted_selection"]["delisted_2016plus_selected_rows"],
            "delisted_selected_rows_post": b["delisted_selection"]["delisted_2016plus_selected_rows"],
            "delisted_selected_symbols_post": b["delisted_selection"]["delisted_2016plus_selected_symbols"],
            "delisting_settlement_pnl_pre": a["delisted_selection"]["delisting_settlement_realized_pnl"],
            "delisting_settlement_pnl_post": b["delisted_selection"]["delisting_settlement_realized_pnl"],
            "avg_candidates_pre": a["selection_stats"].get("avg_candidates"),
            "avg_candidates_post": b["selection_stats"].get("avg_candidates"),
            "holdings_jaccard_mean": jaccard,
            "holdings_unchanged_fraction_mean": same_frac,
            "yearly_returns_pre": a.get("yearly_returns"),
            "yearly_returns_post": b.get("yearly_returns"),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only-side", choices=["pre", "post"], default=None)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    exp = load_phase33_config()
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    overlay = load_overlay(OVERLAY_PATH)
    print(f"overlay rows={overlay.height} symbols={overlay['symbol'].n_unique() if overlay.height else 0}", flush=True)
    # delisted reference sets
    dl = store.read_dataset("delistings")
    delisted_all = set(dl["symbol"].to_list())
    delisted_2016 = set(
        dl.filter(pl.col("delist_date") >= dt.date(2016, 1, 1))["symbol"].to_list()
    )
    ctx_kwargs = dict(
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        warmup_calendar_days=250,
        benchmark_index="000905",
    )
    pre_results = post_results = None
    if args.only_side in (None, "pre"):
        print("loading pre-remediation context...", flush=True)
        ctx_pre = BatchContext(store, **ctx_kwargs)
        pre_results = _run_side(ctx_pre, exp, delisted_all, delisted_2016, "pre", OUT, force=args.force)
    if args.only_side in (None, "post"):
        print("loading post-remediation context (overlay)...", flush=True)
        ctx_post = BatchContext(store, **ctx_kwargs, float_shares_overlay=overlay)
        post_results = _run_side(ctx_post, exp, delisted_all, delisted_2016, "post", OUT, force=args.force)
    # assemble if both sides exist on disk
    if pre_results is None and (OUT / "pre").exists():
        pre_results = {
            n: json.loads((OUT / "pre" / f"{n}.json").read_text(encoding="utf-8"))
            for n in STRATEGIES
            if (OUT / "pre" / f"{n}.json").exists()
        }
    if post_results is None and (OUT / "post").exists():
        post_results = {
            n: json.loads((OUT / "post" / f"{n}.json").read_text(encoding="utf-8"))
            for n in STRATEGIES
            if (OUT / "post" / f"{n}.json").exists()
        }
    if pre_results and post_results:
        comp = _compare(pre_results, post_results)
        payload = {
            "schema": "phase3_5_survivorship_revalidation_v1",
            "research_stage": "exploratory",
            "data_version": store.compute_data_version(record=False),
            "overlay_version": "rem_phase35_v1",
            "overlay_symbols": int(overlay["symbol"].n_unique()) if overlay.height else 0,
            "base_config": exp.get("base_config"),
            "strategies": comp,
            "key_answers": {
                "min_float_cap_cumulative_pre": comp["min_float_cap"]["cumulative_pre"],
                "min_float_cap_cumulative_post": comp["min_float_cap"]["cumulative_post"],
                "min_total_cap_cumulative_pre": comp["min_total_cap"]["cumulative_pre"],
                "min_total_cap_cumulative_post": comp["min_total_cap"]["cumulative_post"],
                "low_amount_cumulative_pre": comp["low_amount"]["cumulative_pre"],
                "low_amount_cumulative_post": comp["low_amount"]["cumulative_post"],
                "min_float_cap_delisted_selected_post": comp["min_float_cap"]["delisted_selected_symbols_post"],
            },
            "notes": [
                "Pre = frozen warehouse without overlay; post = same config with Tencent-estimated delisted float shares overlay.",
                "Remediation float shares are estimates (volume/turnover), never official; see docs/SURVIVORSHIP_BIAS_REMEDIATION.md.",
                "Original Phase 3.3 artifacts are retained unchanged.",
            ],
        }
        _write_json(OUT / "revalidation.json", _clean(payload))
        print("saved", OUT / "revalidation.json")


if __name__ == "__main__":
    main()
