"""Render a Markdown summary of a factor-library research run from its artifacts.

Usage:
  QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts uv run python \
      scripts/phase3_library_summary.py --id res_factor_library_2016_2025
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import polars as pl

from quantlab.config import Settings


def _f(v, d: int = 4, pct: bool = False) -> str:
    if v is None:
        return "-"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if x != x:
        return "-"
    return f"{x * 100:.2f}%" if pct else f"{x:.{d}f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", default="res_factor_library_2016_2025")
    args = ap.parse_args()
    rd = Path(Settings().artifacts_dir) / "research" / args.id
    lib = pl.read_parquet(rd / "library_summary.parquet")
    print("| factor | category | coverage | IC | RankIC | RankICIR | NW t | FDR q | 5组多空 | 10组多空 | 单调性 | Top年化 | Top最大回撤 | 换手 | 年化成本 | 峰值周期 | 年度正比 | 尾部失效(未启用) |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in lib.sort("factor_id").to_dicts():
        print(
            "| {fid} | {cat} | {cov} | {ic} | {ric} | {ir} | {nwt} | {q} | {g5} | {g10} | {mono} | {ann} | {dd} | {to} | {cost} | {peak} | {ypos} | {tail} |".format(
                fid=f"`{r['factor_id']}`",
                cat=r.get("category") or "",
                cov=_f(r.get("coverage_of_bars_in_window"), 1, pct=True),
                ic=_f(r.get("ic_mean")),
                ric=_f(r.get("rank_ic_mean")),
                ir=_f(r.get("rank_icir"), 3),
                nwt=_f(r.get("rank_ic_nw_t_stat"), 2),
                q=_f(r.get("fdr_q_value_rank_ic")),
                g5=_f(r.get("group5_spread"), 4, pct=True),
                g10=_f(r.get("group10_spread"), 4, pct=True),
                mono=_f(r.get("group10_monotonicity"), 3),
                ann=_f(r.get("long_only_top_annualized"), 2, pct=True),
                dd=_f(r.get("long_only_top_max_drawdown"), 2, pct=True),
                to=_f(r.get("turnover_one_way"), 3, pct=True),
                cost=_f(r.get("annualized_cost_drag"), 2, pct=True),
                peak=r.get("peak_rank_ic_horizon"),
                ypos=_f(r.get("yearly_rank_ic_positive_pct"), 1, pct=True),
                tail="-" if r.get("extreme_tail_failure_h5") is None else str(r.get("extreme_tail_failure_h5")),
            )
        )
    print()
    n_sig = sum(1 for r in lib.to_dicts() if r.get("fdr_reject_5pct"))
    print(f"Factors: {lib.height}; FDR 5% significant (RankIC NW p, BH): {n_sig}")
    print("Categories:", {c: lib.filter(pl.col("category") == c).height for c in sorted(lib['category'].unique().to_list())})
    corr_path = rd / "correlation_summary.json"
    if corr_path.exists():
        corr = json.loads(corr_path.read_text(encoding="utf-8"))
        print("\n### High-correlation pairs (|corr| >= 0.7)")
        for p in corr.get("high_corr_pairs") or []:
            print(f"- {p['factor_a']} vs {p['factor_b']}: corr={p['correlation']:.3f} spearman={p['spearman']:.3f} [{p['classification']}]")
        print("\n### Clusters")
        for cl in corr.get("clusters") or []:
            print(f"- C{cl['cluster']}: {', '.join(cl['factors'])}")
        inc = corr.get("incremental_prediction") or []
        print(f"\nIncremental orthogonalisation rows: {len(inc)}; sample top by |residual_ic|:")
        rows = sorted(inc, key=lambda r: -abs(r.get("residual_ic") or 0.0))[:10]
        for r in rows:
            print(f"- {r['factor']} ⊥ {r['orthogonalized_against']}: orig IC={_f(r.get('original_ic'))}, residual IC={_f(r.get('residual_ic'))}, gain={_f(r.get('incremental_ic_gain'))}")


if __name__ == "__main__":
    main()
