"""Print key real-data Phase 3.1 experiment numbers from saved artifacts.

Read-only summary helper for documentation / review.  Usage:
  QUANTLAB_ARTIFACTS_DIR=... uv run python scripts/summarize_phase31.py
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from quantlab.config import Settings


def _j(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def main() -> None:
    out = Path(Settings().artifacts_dir) / "experiments" / "phase3_1"
    print(f"artifacts: {out}")
    strat = _j(out / "strategies_summary.json")
    if strat:
        print("\n== strategies (trading_days) ==")
        for r in sorted(strat.get("rows") or [], key=lambda x: (x.get("window_mode") != "trading_days", str(x.get("id")))):
            if r.get("window_mode") != "trading_days":
                continue
            print(
                f"{str(r.get('id')):<7} {str(r.get('name'))[:36]:<36} "
                f"cum={r.get('cumulative_return')} ann={r.get('annualized_return')} "
                f"sh={r.get('sharpe')} dd={r.get('max_drawdown')} "
                f"npx={r.get('avg_position_count')} cash={r.get('avg_cash_weight')} "
                f"cost={r.get('total_costs')} seeds={r.get('n_seeds')}"
            )
        print("\n== strategies (valid_observations) ==")
        for r in sorted(strat.get("rows") or [], key=lambda x: str(x.get("id"))):
            if r.get("window_mode") != "valid_observations":
                continue
            print(
                f"{str(r.get('id')):<7} cum={r.get('cumulative_return')} ann={r.get('annualized_return')} "
                f"sh={r.get('sharpe')} dd={r.get('max_drawdown')}"
            )
    frozen = _j(out / "frozen_replication.json")
    if frozen:
        print("\n== frozen replication ==", {k: frozen.get(k) for k in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown", "final_nav", "total_costs", "all_match")})
    mc = _j(out / "mc_summary_1000.json")
    if mc:
        print("\n== MC 1000 ==")
        for k in ("n_runs", "mean_cumulative_return", "median_cumulative_return", "std_cumulative_return", "min_cumulative_return", "max_cumulative_return", "mean_annualized_return", "mean_final_nav", "median_final_nav", "mean_sharpe", "mean_max_drawdown", "probability_profit", "probability_beat_csi500", "probability_beat_equal_weight", "probability_loss_gt_50pct", "probability_loss_gt_90pct"):
            print(f"  {k}: {mc.get(k)}")
        print("  quantiles:", mc.get("quantiles_cumulative_return"), mc.get("quantiles_final_nav"))
    act = _j(out / "mc_active_percentiles.json")
    if act:
        print("\n== MC active percentiles ==")
        for r in act.get("rows") or []:
            print(
                f"{r.get('id')}: cum_pct={r.get('cumulative_percentile'):.1f} sharpe_pct={r.get('sharpe_percentile')} "
                f"mdd_pct={r.get('max_drawdown_percentile')} p_le={r.get('p_value_active_le_random_cumulative'):.4f} "
                f"p_ge={r.get('p_value_active_ge_random_cumulative'):.4f} excess_mean={r.get('excess_vs_random_mean_cumulative')}"
            )
    nl = _j(out / "nonlinearity.json")
    if nl:
        print("\n== nonlinearity (trading_days h=5) ==")
        for G, d in sorted(((nl.get("summary") or {}).get("by_window_mode", {}).get("trading_days") or {}).items(), key=lambda x: int(x[0])):
            b = d.get("5") or {}
            print(f"G={G}: shape={b.get('shape')} spearman={b.get('spearman_group_index_vs_mean_return')} peak={b.get('peak_group')} trough={b.get('trough_group')} g1={b.get('group_1_losers_mean')} gG={b.get('group_G_gainers_mean')} mid={b.get('middle_third_mean')}")
    for name in ("filters_summary.parquet", "sensitivity.parquet", "capital.parquet", "capital_low_liquidity.parquet", "rank_engine.parquet"):
        p = out / name
        if p.exists():
            df = pl.read_parquet(p)
            print(f"\n== {name}: {df.shape} cols={len(df.columns)} ==")
    fs = out / "filters_summary.parquet"
    if fs.exists():
        df = pl.read_parquet(fs).filter(pl.col("window_mode") == "trading_days")
        print("\n== filters deltas (annualized / sharpe) ==")
        for r in df.to_dicts():
            if r.get("exploratory_combo"):
                continue
            if r.get("filter_id") in ("F2", "F5", "F6", "R1", "R2", "R6", "R7"):
                print(
                    f"  {r['strategy']:<24} {r['filter_id']:<3} d_ann={r.get('delta_mean_annualized_return')} "
                    f"d_sh={r.get('delta_mean_sharpe')} d_dd={r.get('delta_mean_max_drawdown')} "
                    f"elig {r.get('base_mean_avg_eligible_after_filter')}->{r.get('filtered_mean_avg_eligible_after_filter')}"
                )
    attr = _j(out / "attribution.json")
    if attr:
        print("\n== attribution steps ==")
        for s in ((attr.get("window_modes") or {}).get("trading_days") or {}).get("steps") or []:
            print(f"  S{s['step']}: cum={s.get('cumulative_return')} ann={s.get('annualized_return')} sh={s.get('sharpe')} dd={s.get('max_drawdown')} dlog={s.get('delta_log_return_vs_previous')} cost={s.get('total_costs')} npx={s.get('avg_position_count')} cash={s.get('avg_cash_weight')}")
    gap = _j(out / "gap_analysis.json")
    if gap:
        print("\n== gap chain ==")
        for link in gap.get("gap_chain") or []:
            print(f"  {link.get('link')}: {link.get('from_cumulative_return')} -> {link.get('to_cumulative_return')} dlog={link.get('delta_log_return')} first={link.get('first_divergence')}")
        print("  reconciliation:", gap.get("gap_reconciliation"))
        print("  selection:", {k: gap.get("selection_reconciliation", {}).get(k) for k in ("dates_compared", "exact_match_dates", "exact_match_ratio", "factor_value_max_abs_diff")})
        print("  ledger:", {k: gap.get("ledger_check", {}).get(k) for k in ("all_passed", "cash_days_ok", "daily_cash_days", "share_days_ok", "nav_identity_max_abs_diff")})
        print("  holdings:", gap.get("holdings_diagnostics"))
    reg = _j(out / "regimes.json")
    if reg:
        print("\n== regimes table keys ==", list((reg.get("tables") or {}).keys()))
        for dim in ("pit:trend", "ex_post:trend", "pit:volatility", "pit:amount"):
            blk = (reg.get("tables") or {}).get(dim) or {}
            print(f"  {dim}: buckets={list(blk.keys())}")
            for b, modes in blk.items():
                td = (modes or {}).get("trading_days") or {}
                for sid in ("A", "F", "J"):
                    if sid in td:
                        print(f"    {b:<12} {sid}: n={td[sid]['n_months']} mean_month={td[sid]['mean_monthly_return']:.4f} ann={td[sid]['annualized_approx']:.4f}")
    style = _j(out / "random_style_exposure.json")
    if style:
        print("\n== random style exposure ==", style)


if __name__ == "__main__":
    main()
