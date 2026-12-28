"""Cross-paper standardized comparison for Phase 5 real studies.

Runs standardized methodology (2016-2025 full and 2019-07..2025-12 aligned,
common A-share universe) for every paper study config, enriches with engine
cross-market/tradable artifacts, computes factor-return correlation clusters,
and writes artifacts/papers/cross_paper/cross_paper_summary.json plus
docs/CROSS_PAPER_ANALYSIS.md tables (real observed numbers only).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from quantlab.config import Settings
from quantlab.engine.paper_methods import run_methodology
from quantlab.papers.compare import cross_paper_table
from quantlab.papers.spec_gen import load_paper_study
from quantlab.storage.store import DataStore

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = [
    "configs/papers/001_jegadeesh_titman_1993.yaml",
    "configs/papers/002_amihud_revisit.yaml",
    "configs/papers/003_ang_volatility.yaml",
    "configs/papers/004_jegadeesh_1990.yaml",
]


def _std_row(std: dict[str, Any] | None, aid: str) -> dict[str, Any]:
    if not std:
        return {}
    a = (std.get("analyses") or {}).get(aid) or {}
    res = a.get("result") or {}
    ls = res.get("long_short") or {}
    out = {
        "ls_mean_monthly": ls.get("mean_monthly"),
        "ls_hac_t": ls.get("hac_t"),
        "ls_hac_p": ls.get("hac_p_approx"),
        "annualized_return": ls.get("annualized_return_linear"),
        "sharpe": ls.get("sharpe_annualized_rf0"),
        "max_drawdown": ls.get("max_drawdown_monthly"),
        "monotonicity": (res.get("monotonicity") or {}).get("spearman_group_vs_return"),
        "n_months": ls.get("n_months"),
        "quantile_mean_monthly": res.get("quantile_mean_monthly"),
        "subperiods": res.get("subperiods"),
        "rolling_fraction_positive": (res.get("rolling_stability") or {}).get("fraction_windows_positive"),
    }
    series = (res.get("monthly_series") or {}).get("long_short")
    if series:
        out["series"] = series
    return out


def _engine_tradable(settings: Settings, cfg: dict[str, Any]) -> dict[str, Any]:
    raw = (cfg.get("specs") or {}).get("tradable") or {}
    rid = ((raw.get("metadata") or {}).get("id")) if isinstance(raw, dict) else None
    if not rid:
        return {}
    base = Path(settings.artifacts_dir) / "research" / "phase4_1" / str(rid)
    out: dict[str, Any] = {"research_id": rid}
    ep = base / "experiments.json"
    if ep.exists():
        exps = json.loads(ep.read_text(encoding="utf-8")).get("experiments") or []
        for per in ("full", "aligned"):
            row = next((r for r in exps if r.get("name") == "baseline" and r.get("period") == per), None)
            if row:
                m = row.get("metrics") or {}
                out[per] = {
                    "cumulative_return": m.get("cumulative_return"),
                    "annualized_return": m.get("annualized_return"),
                    "sharpe": m.get("sharpe"),
                    "max_drawdown": m.get("max_drawdown"),
                    "annualized_volatility": m.get("annualized_volatility"),
                    "total_costs": m.get("total_costs"),
                    "turnover_annualized": m.get("turnover_annualized"),
                    "trade_count": m.get("trade_count") if m.get("trade_count") is not None else m.get("n_trades"),
                    "fill_rate_proxy": row.get("fill_rate_proxy"),
                    "rejected_order_count": row.get("rejected_order_count"),
                    "avg_cash_weight": row.get("avg_cash_weight"),
                    "avg_positions": row.get("avg_positions"),
                }
    rp = base / "report" / "report.json"
    if rp.exists():
        rep = json.loads(rp.read_text(encoding="utf-8"))
        out["theoretical_ew_cumulative_return_full"] = (rep.get("headline_metrics") or {}).get("theoretical_ew_cumulative_return")
        out["quality_gate"] = {k: (rep.get("quality_gate") or {}).get(k) for k in ("overall_status", "formal_alpha_allowed", "exploratory_allowed", "failed_checks", "warning_checks", "inconclusive_checks")}
        out["rank_ic_table"] = ((rep.get("factor_analysis") or {}).get("rank_ic_table")) or {}
        out["benchmark_validity"] = {k: (v.get("overall_status") if isinstance(v, dict) else v) for k, v in (rep.get("benchmark_validity") or {}).items() if k in ("theoretical_equal_weight", "random_top_n")}
    return out


def _engine_rank_ic(settings: Settings, cfg: dict[str, Any], variant: str, feature: str) -> dict[str, Any] | None:
    raw = (cfg.get("specs") or {}).get(variant) or {}
    rid = ((raw.get("metadata") or {}).get("id")) if isinstance(raw, dict) else None
    if not rid:
        return None
    rp = Path(settings.artifacts_dir) / "research" / "phase4_1" / str(rid) / "report" / "report.json"
    if not rp.exists():
        return None
    rep = json.loads(rp.read_text(encoding="utf-8"))
    tbl = (rep.get("factor_analysis") or {}).get("rank_ic_table") or {}
    return tbl.get(feature)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--output-dir", type=Path, default=None)
    args = ap.parse_args()
    settings = Settings(
        data_dir=Path(os.environ.get("QUANTLAB_DATA_DIR", "/Users/zhiyutian/quantlab/data")),
        artifacts_dir=Path(os.environ.get("QUANTLAB_ARTIFACTS_DIR", "/Users/zhiyutian/quantlab/artifacts")),
    )
    store = DataStore(settings)
    store.init()
    art = Path(settings.artifacts_dir) / "papers"
    records: list[dict[str, Any]] = []
    aligned_records: list[dict[str, Any]] = []
    by_paper: dict[str, Any] = {}
    for cp in args.configs.split(","):
        cp = cp.strip()
        if not cp:
            continue
        cfg = load_paper_study(cp)
        pid = cfg["paper_id"]
        slug = cfg.get("study_slug") or pid
        std_dir = art / "studies" / slug
        std_dir.mkdir(parents=True, exist_ok=True)
        full = None
        fp = std_dir / "methods_standardized.json"
        if fp.exists():
            full = json.loads(fp.read_text(encoding="utf-8"))
        if full is None and cfg.get("standardized_methodology"):
            full = run_methodology(store, cfg["standardized_methodology"], paper_id=pid)
            fp.write_text(json.dumps(full, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        aligned = None
        apath = std_dir / "methods_standardized_aligned.json"
        if apath.exists():
            aligned = json.loads(apath.read_text(encoding="utf-8"))
        if aligned is None and cfg.get("standardized_methodology_aligned"):
            aligned = run_methodology(store, cfg["standardized_methodology_aligned"], paper_id=pid)
            apath.write_text(json.dumps(aligned, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        std_cfg = cfg.get("standardized_methodology") or cfg.get("standardized_methodology_aligned") or {}
        universe = std_cfg.get("universe")
        window = {"start": (std_cfg.get("data") or {}).get("start"), "end": (std_cfg.get("data") or {}).get("end")}
        aligned_window = {"start": ((cfg.get("standardized_methodology_aligned") or {}).get("data") or {}).get("start"), "end": ((cfg.get("standardized_methodology_aligned") or {}).get("data") or {}).get("end")}
        tradable = _engine_tradable(settings, cfg)
        paper_info = {
            "paper_id": pid, "study_slug": slug, "title": cfg.get("title"), "classification": "CROSS_MARKET_REPLICATION",
            "universe": universe, "window": window, "aligned_window": aligned_window,
            "tradable": tradable, "factors": [],
        }
        for factor in cfg.get("standardized_factors") or []:
            fname = factor["factor"]
            aid = factor["analysis_id"]
            a = _std_row(full, aid)
            b = _std_row(aligned, aid)
            eng_ic = None
            if factor.get("engine_variant") and factor.get("engine_feature"):
                eng_ic = _engine_rank_ic(settings, cfg, factor["engine_variant"], factor["engine_feature"])
            a.pop("series", None)
            rec = {
                "paper_id": pid, "factor": fname, "study_slug": slug,
                "standardized": a, "standardized_aligned": b,
                "engine_rank_ic": eng_ic,
                "engine_source": {"variant": factor.get("engine_variant"), "feature": factor.get("engine_feature")},
                "source": {"study_cfg": cp, "analysis_id": aid},
            }
            rec_full = dict(rec)
            rec_full["series"] = _std_row(full, aid).get("series")
            records.append(rec_full)
            ra = dict(rec)
            ra["standardized"] = b
            ra["series"] = _std_row(aligned, aid).get("series")
            aligned_records.append(ra)
            paper_info["factors"].append({
                "factor": fname, "standardized": a, "standardized_aligned": b,
                "engine_rank_ic": {k: (eng_ic or {}).get(k) for k in ("mean_rank_ic", "icir_weekly", "hac_t", "hac_p_approx", "n_dates")} if eng_ic else None,
            })
        by_paper[pid] = paper_info
    table = cross_paper_table(records)
    table_aligned = cross_paper_table(aligned_records)
    summary = {
        "schema": "phase5_cross_paper_analysis_v1",
        "data_version": "dv_2718f96460ed",
        "conditions": {
            "common_universe": "A-share SH/SZ, exclude known ST (SZ legacy research mode), suspended/zero-volume excluded, min_listing_days=250",
            "full_window": "2016-01-01..2025-12-31",
            "aligned_window": "2019-07-08..2025-12-31",
            "method": "monthly equal-weight decile sort, next-month holding, theoretical long-short spread (high-minus-low for high_long factors; low-minus-high for low_long factors), HAC lag 1; standardized engine tradable results: top30/50 monthly equal-weight, next-open, lots, T+1, costs (3bp min5, historical stamp/transfer, 5bp slippage)",
            "stage": "EXPLORATORY (history already viewed; not prospective; true prospective records = 0)",
        },
        "table_full": table,
        "table_aligned": table_aligned,
        "by_paper": by_paper,
        "notes": [
            "Cross-paper standardized results are EXPLORATORY historical A-share simulations.",
            "Theoretical long-short spreads are evaluation analytics, not tradable portfolios; tradable long-only engine results are reported separately per paper.",
            "Factor similarity clusters use monthly long-short return correlation |corr| >= 0.7; never judge independence by factor name.",
            "Original paper results are from original markets (US) and are never replicated by these A-share results.",
        ],
    }
    out_dir = args.output_dir or (art / "cross_paper")
    out_dir.mkdir(parents=True, exist_ok=True)
    sp = out_dir / "cross_paper_summary.json"
    sp.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"path": str(sp), "n_rows_full": len(table["rows"]), "n_rows_aligned": len(table_aligned["rows"]), "clusters_full": table["similarity_clusters_abs_corr_ge_0_7"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
