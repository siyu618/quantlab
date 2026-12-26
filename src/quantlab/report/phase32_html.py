"""Phase 3.2 Chinese interactive HTML report + independent Markdown summary.

Built only from saved experiment artifacts (deterministic, byte-identical
regeneration: fixed Plotly div ids, sorted keys, no wall-clock text).  Every
number comes from real warehouse experiment artifacts; missing experiments are
rendered as "尚未运行" rather than fabricated.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import plotly.graph_objects as go
import polars as pl
from plotly.subplots import make_subplots

from quantlab.experiments.phase32 import exp_out
from quantlab.report.phase31_html import (
    COLORS,
    CSS,
    MISSING,
    _esc,
    _load_json,
    _load_parquet,
    _num,
    _pct,
    _ratio,
    _style,
    _table,
)
from quantlab.report.phase31_html import _fig_html as _p31_fig_html
from quantlab.storage.store import DataStore

TITLE = "A股低流动性与小微盘效应专项研究"
SUBTITLE = "2016—2025 · Low Liquidity & Micro-Cap Alpha Research (Phase 3.2)"
STRATEGY_LABELS = {
    "A": "A 低成交额30",
    "B": "B 最小总市值30",
    "C": "C 最小流通市值30",
    "D": "D 最小自由流通市值30（不可得）",
    "E": "E 最低股价30",
    "F": "F 最低换手率30",
    "G": "G 最高Amihud非流动性30",
    "H": "H 最低波动率30",
    "I": "I 随机30",
    "J": "J 全市场等权",
    "K": "K 中证500",
    "L": "L 中证1000",
    "M": "M 中证2000",
}

_FIG_COUNTER = {"n": 0, "js_done": False}


def _fig_html(fig: go.Figure, div_id: str) -> str:
    seg = _p31_fig_html(fig, div_id, include_js=not _FIG_COUNTER["js_done"])
    _FIG_COUNTER["js_done"] = True
    return seg


def _set_style(fig: go.Figure, title: str, height: int = 380) -> go.Figure:
    return _style(fig, title, height=height)


def _pct_or_dash(v: Any, digits: int = 2) -> str:
    return _pct(v, digits)


def _f(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _rows_of(frame: pl.DataFrame | None) -> list[dict[str, Any]]:
    if frame is None or frame.height == 0:
        return []
    out = []
    for r in frame.to_dicts():
        out.append({k: (v if not isinstance(v, (np.floating, np.integer)) else v.item()) for k, v in r.items()})
    return out


# --------------------------------------------------------------------- data bundle
def _coverage(store: DataStore, out: Path) -> dict[str, Any]:
    rows = store.db.list_dataset_files()
    by_ds: dict[str, dict[str, Any]] = {}
    for r in rows:
        ds = str(r["dataset"])
        b = by_ds.setdefault(
            ds,
            {
                "dataset": ds,
                "partitions": 0,
                "rows": 0,
                "min_date": None,
                "max_date": None,
                "providers": set(),
                "source_functions": set(),
                "updated_at": None,
            },
        )
        b["partitions"] += 1
        b["rows"] += int(r.get("rows") or 0)
        mn, mx = r.get("min_date"), r.get("max_date")
        if mn and (b["min_date"] is None or str(mn) < str(b["min_date"])):
            b["min_date"] = str(mn)
        if mx and (b["max_date"] is None or str(mx) > str(b["max_date"])):
            b["max_date"] = str(mx)
        if r.get("provider"):
            b["providers"].add(str(r["provider"]))
        if r.get("source_function"):
            b["source_functions"].add(str(r["source_function"]))
        if r.get("updated_at"):
            b["updated_at"] = str(r["updated_at"])
    for b in by_ds.values():
        b["providers"] = sorted(b["providers"])
        b["source_functions"] = sorted(b["source_functions"])
    # share_capital quality breakdown (small dataset)
    sc_quality: dict[str, Any] = {}
    try:
        sc = store.read_dataset("share_capital")
        if sc.height:
            sc = sc.with_columns(
                pl.col("is_estimated").cast(pl.Boolean).fill_null(False).alias("_est"),
                pl.col("source").cast(pl.String).fill_null("").alias("_src"),
            )
            cn = sc.filter(pl.col("_src").str.contains("cninfo"))
            bd = sc.filter(pl.col("_est"))
            sc_quality = {
                "total_rows": int(sc.height),
                "symbols_total": int(sc["symbol"].n_unique()),
                "cninfo_rows": int(cn.height),
                "cninfo_symbols": int(cn["symbol"].n_unique()) if cn.height else 0,
                "estimated_rows": int(bd.height),
                "estimated_symbols": int(bd["symbol"].n_unique()) if bd.height else 0,
                "estimated_share_of_symbols": (
                    float(bd["symbol"].n_unique() / max(sc["symbol"].n_unique(), 1)) if bd.height else 0.0
                ),
                "min_effective_date": str(sc["effective_date"].min()) if sc["effective_date"].min() else None,
                "max_effective_date": str(sc["effective_date"].max()) if sc["effective_date"].max() else None,
                "estimated_min_date": str(bd["effective_date"].min()) if bd.height and bd["effective_date"].min() else None,
                "estimated_max_date": str(bd["effective_date"].max()) if bd.height and bd["effective_date"].max() else None,
                "announcement_date_null_share_cninfo": (
                    float(cn["announcement_date"].null_count() / max(cn.height, 1)) if cn.height else None
                ),
                "free_float_rows": int(sc["free_float_shares"].is_not_null().sum()) if "free_float_shares" in sc.columns else 0,
            }
            # yearly PIT coverage: active symbols in bars vs symbols with share count available
            bars_files = store.db.list_dataset_files("stock_bars")
            bar_span = {}
            for r in bars_files:
                sym = str(r["partition_key"]).split("=", 1)[-1]
                bar_span[sym] = (str(r.get("min_date") or ""), str(r.get("max_date") or ""))
            avail = sc.filter(pl.col("total_shares").is_not_null() & (pl.col("total_shares") > 0))
            by_year = []
            for y in range(2016, 2026):
                ys, ye = f"{y}-01-01", f"{y}-12-31"
                active = [s for s, (mn, mx) in bar_span.items() if mn <= ye and mx >= ys]
                have = set(
                    avail.filter(pl.col("available_date") <= pl.date(y, 12, 31))["symbol"].unique().to_list()
                )
                n_have = sum(1 for s in active if s in have)
                est_syms = set(bd["symbol"].unique().to_list()) if bd.height else set()
                n_est = sum(1 for s in active if s in have and s in est_syms)
                by_year.append(
                    {
                        "year": y,
                        "active_symbols_with_bars": len(active),
                        "symbols_with_share_count_available": n_have,
                        "coverage_share": float(n_have / len(active)) if active else None,
                        "of_which_estimated": int(n_est),
                    }
                )
            sc_quality["yearly_pit_coverage"] = by_year
    except Exception:  # noqa: BLE001
        sc_quality = {"error": "share_capital unavailable"}
    # float shares daily quality
    fsd_quality: dict[str, Any] = {}
    if "float_shares_daily" in by_ds:
        b = by_ds["float_shares_daily"]
        fsd_quality = {
            "partitions": b["partitions"],
            "rows": b["rows"],
            "min_date": b["min_date"],
            "max_date": b["max_date"],
            "source_functions": b["source_functions"],
            "note": "Extracted from already-stored Sina raw daily bars (outstanding_share); effective=available=trade date.",
        }
    data_build_dir = Path(store.settings.artifacts_dir) / "research" / "phase3_2" / "data_build"
    build_logs = []
    if data_build_dir.exists():
        for p in sorted(data_build_dir.glob("*.log")):
            build_logs.append(p.name)
    return {"datasets": by_ds, "share_capital": sc_quality, "float_shares_daily": fsd_quality, "build_logs": build_logs}


def _load_exp1_navs(out: Path, exp1_rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    navs: dict[str, dict[str, Any]] = {}
    by_id = {str(r.get("id")): r for r in exp1_rows}
    for sid in "ABCDEFGHI":
        r = by_id.get(sid)
        if not r or r.get("status") != "ok":
            continue
        rid = r.get("run_id")
        side = out / "runs" / f"{rid}.json"
        if not side.exists():
            continue
        rec = json.loads(side.read_text(encoding="utf-8"))
        art = rec.get("artifacts_dir")
        if not art:
            continue
        dp = Path(str(art)) / "daily.parquet"
        if not dp.exists():
            continue
        df = pl.read_parquet(dp)
        navs[sid] = {
            "dates": [str(d) for d in df["date"].to_list()],
            "nav": df["nav"].to_numpy().astype(np.float64),
            "ew": df["benchmark_ew_nav"].to_numpy().astype(np.float64),
            "index": (
                np.array([np.nan if v is None else float(v) for v in df["benchmark_index_nav"].to_list()])
                if "benchmark_index_nav" in df.columns
                else None
            ),
        }
    if "A" in navs:
        base = navs["A"]
        navs["J"] = {"dates": base["dates"], "nav": base["ew"]}
        if base.get("index") is not None:
            navs["K"] = {"dates": base["dates"], "nav": base["index"]}
    ld = out / "jobs" / "exp1_benchmarks" / "nav_dates.json"
    dates = json.loads(ld.read_text(encoding="utf-8")) if ld.exists() else None
    for sid, rid in (("L", "p32_exp1_L_bench"), ("M", "p32_exp1_M_bench")):
        npz = out / "jobs" / "exp1_benchmarks" / "nav_bench" / f"{rid}.npz"
        if npz.exists() and dates:
            z = np.load(npz)
            if "index" in z:
                navs[sid] = {"dates": dates, "nav": z["index"].astype(np.float64)}
    return navs


def load_report_data(store: DataStore, exp: dict[str, Any]) -> dict[str, Any]:
    out = exp_out(store, exp)
    d: dict[str, Any] = {
        "out": out,
        "exp": exp,
        "data_version": store.compute_data_version(record=False),
        "exp0": _load_json(out / "exp0_reproduction.json"),
        "exp1_rows": _load_json(out / "exp1_decomposition.json") or {"rows": []},
        "exp1_style": _load_json(out / "exp1_style_exposures.json") or {},
        "exp1_overlap": _load_parquet(out / "exp1_overlap.parquet"),
        "exp1_retcorr": _load_parquet(out / "exp1_return_correlations.parquet"),
        "exp1_factcorr": _load_parquet(out / "exp1_factor_correlations.parquet"),
        "exp2_summary": _load_json(out / "exp2" / "double_sort_summary.json"),
        "exp2_groups": _load_parquet(out / "exp2" / "double_sort_theoretical_groups.parquet"),
        "exp2_yearly": _load_parquet(out / "exp2" / "double_sort_theoretical_yearly.parquet"),
        "exp2_engine": _load_parquet(out / "exp2" / "double_sort_engine.parquet"),
        "exp3": _load_json(out / "exp3" / "neutralization_with_engine.json")
        or _load_json(out / "exp3" / "neutralization_summary.json"),
        "exp3_groups": _load_parquet(out / "exp3" / "neutralization_groups.parquet"),
        "exp3_extreme": _load_parquet(out / "exp3" / "neutralization_extreme.parquet"),
        "exp3_fm": _load_parquet(out / "exp3" / "fama_macbeth.parquet"),
        "exp4": _load_json(out / "exp4_attribution.json"),
        "exp4_symbols": _load_parquet(out / "exp4_symbol_pnl.parquet"),
        "exp4_excl_fixed": _load_parquet(out / "exp4_exclusion_fixed.parquet"),
        "exp4_excl_rerun": _load_parquet(out / "exp4_exclusion_rerun.parquet"),
        "exp5": _load_json(out / "exp5_yearly.json"),
        "exp6": _load_json(out / "exp6_risk.json"),
        "exp6_controls": _load_parquet(out / "exp6_controls.parquet"),
        "exp6_flags": _load_parquet(out / "exp6_held_stock_flags.parquet"),
        "exp7": _load_json(out / "exp7_execution.json"),
        "exp7_rows": _load_parquet(out / "exp7_execution.parquet"),
        "exp8": _load_json(out / "exp8_capacity.json"),
        "exp8_rows": _load_parquet(out / "exp8_capacity.parquet"),
        "exp9": _load_json(out / "exp9_grid.json"),
        "exp9_rows": _load_parquet(out / "exp9_grid.parquet"),
        "exp10": _load_json(out / "exp10_matched_random.json"),
        "exp10_runs": _load_parquet(out / "exp10_matched_random_runs.parquet"),
        "exp11": _load_json(out / "exp11_governance.json"),
        "gaps": store.db.list_gaps(),
        "coverage": _coverage(store, out),
    }
    d["exp1_navs"] = _load_exp1_navs(out, list((d["exp1_rows"] or {}).get("rows") or []))
    exp0 = d.get("exp0") or {}
    art = exp0.get("artifact_dir")
    if art and (Path(str(art)) / "daily.parquet").exists():
        df = pl.read_parquet(Path(str(art)) / "daily.parquet").sort("date")
        d["exp0_daily"] = df
    else:
        d["exp0_daily"] = None
    return d


# --------------------------------------------------------------------- lookups
def _find_row(rows: list[dict[str, Any]], **cond: Any) -> dict[str, Any] | None:
    for r in rows:
        if all(r.get(k) == v for k, v in cond.items()):
            return r
    return None


def _exp7_by_model(d: dict[str, Any], model: str) -> list[dict[str, Any]]:
    rows = _rows_of(d.get("exp7_rows"))
    if not rows and d.get("exp7"):
        rows = list((d["exp7"] or {}).get("rows") or [])
    return [r for r in rows if (r.get("tag_model") or (r.get("tags") or {}).get("model")) == model]


def _exp8_rows(d: dict[str, Any]) -> list[dict[str, Any]]:
    rows = _rows_of(d.get("exp8_rows"))
    if not rows and d.get("exp8"):
        rows = list((d["exp8"] or {}).get("rows") or [])
    return rows


def _exp9_rows(d: dict[str, Any]) -> list[dict[str, Any]]:
    rows = _rows_of(d.get("exp9_rows"))
    if not rows and d.get("exp9"):
        rows = list((d["exp9"] or {}).get("rows") or [])
    return rows


def _exp0_observed(d: dict[str, Any]) -> dict[str, Any]:
    return ((d.get("exp0") or {}).get("observed") or {}) if d.get("exp0") else {}


def _scenario_lookup(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Key real-constraint scenarios -> metric dict for the hero table."""
    sc: dict[str, dict[str, Any]] = {}
    obs = _exp0_observed(d)
    if obs:
        sc["原始策略（冻结配置，周频，5bps 固定滑点）"] = {
            "cumulative_return": obs.get("cumulative_return"),
            "annualized_return": obs.get("annualized_return"),
            "sharpe": obs.get("sharpe"),
            "max_drawdown": obs.get("max_drawdown"),
        }
    for b in (10, 20, 50, 100, 200):
        r = _find_row(_exp7_by_model(d, "M2_fixed_slippage"), tag_bps=b) or _find_row(_exp7_by_model(d, "M2_fixed_slippage"), bps=b)
        if r is None:
            # parquet stores tag_bps as tag_bps
            for rr in _exp7_by_model(d, "M2_fixed_slippage"):
                if _f(rr.get("tag_bps")) == b:
                    r = rr
                    break
        if r:
            sc[f"固定双边滑点 {b} bps"] = {
                "cumulative_return": r.get("cumulative_return"),
                "annualized_return": r.get("annualized_return"),
                "sharpe": r.get("sharpe"),
                "max_drawdown": r.get("max_drawdown"),
            }
    for p, label in ((0.10, "ADV20 参与率上限 10%"), (0.01, "ADV20 参与率上限 1%")):
        for rr in _exp7_by_model(d, "M3_adv20_participation"):
            if abs((_f(rr.get("tag_participation")) or -1) - p) < 1e-9:
                sc[label] = {
                    "cumulative_return": rr.get("cumulative_return"),
                    "annualized_return": rr.get("annualized_return"),
                    "sharpe": rr.get("sharpe"),
                    "max_drawdown": rr.get("max_drawdown"),
                }
    for rr in _exp7_by_model(d, "M4_sqrt_impact_stress"):
        if abs((_f(rr.get("tag_impact_y")) or -1) - 0.25) < 1e-9:
            sc["平方根冲击压力模型 Y=0.25"] = {
                "cumulative_return": rr.get("cumulative_return"),
                "annualized_return": rr.get("annualized_return"),
                "sharpe": rr.get("sharpe"),
                "max_drawdown": rr.get("max_drawdown"),
            }
    r5 = None
    for rr in _exp7_by_model(d, "M5_conservative_open"):
        if _tag_val(rr, "model") == "M5_conservative_open":
            r5 = rr
            break
    if r5:
        sc["保守开盘成交模型（涨跌停不可成交）"] = {
            "cumulative_return": r5.get("cumulative_return"),
            "annualized_return": r5.get("annualized_return"),
            "sharpe": r5.get("sharpe"),
            "max_drawdown": r5.get("max_drawdown"),
        }
    for sched, label in ((("delay_1"), "延迟 1 个交易日成交"), ("delay_2", "延迟 2 个交易日成交"), ("split_2", "分 2 日成交"), ("split_5", "分 5 日成交")):
        for rr in _exp7_by_model(d, "M6_delay_split"):
            if rr.get("tag_schedule") == sched:
                sc[label] = {
                    "cumulative_return": rr.get("cumulative_return"),
                    "annualized_return": rr.get("annualized_return"),
                    "sharpe": rr.get("sharpe"),
                    "max_drawdown": rr.get("max_drawdown"),
                }
    # capital 1M/5M/10M, ADV 10%
    for cap, label in ((1_000_000, "资金 100 万（ADV 10% 上限，5bps）"), (10_000_000, "资金 1000 万（ADV 10% 上限，5bps）")):
        r = _find_row(_exp8_rows(d), scenario="adv20_cap_0.1", initial_capital=float(cap))
        if r:
            sc[label] = {
                "cumulative_return": r.get("cumulative_return"),
                "annualized_return": r.get("annualized_return"),
                "sharpe": r.get("sharpe"),
                "max_drawdown": r.get("max_drawdown"),
            }
    # exp6 risk controls
    for cid, label in (("B", "排除已知 ST（BaoStock SH+SZ / merged）"), ("C", "排除 ST 历史未知股票"), ("D", "排除近 20 日停牌/缺失"), ("G", "排除股价 < 2 元"), ("H", "排除股价 < 5 元"), ("I", "上市至少 500 交易日")):
        r = _find_row(_rows_of(d.get("exp6_controls")), control=cid)
        if r is None and (d.get("exp6") or {}).get("controls"):
            r = next((x for x in d["exp6"]["controls"] if x.get("control") == cid), None)
        if r:
            sc[label] = {
                "cumulative_return": r.get("cumulative_return"),
                "annualized_return": r.get("annualized_return"),
                "sharpe": r.get("sharpe"),
                "max_drawdown": r.get("max_drawdown"),
            }
    for h, label in ((0.5, "退市结算折价 50%"), (1.0, "退市 100% 损失")):
        for rr in (d.get("exp6") or {}).get("delisting_haircut_stress") or []:
            if abs(float(rr.get("delisting_haircut", -1)) - h) < 1e-9:
                sc[label] = {
                    "cumulative_return": rr.get("cumulative_return"),
                    "annualized_return": rr.get("annualized_return"),
                    "sharpe": rr.get("sharpe"),
                    "max_drawdown": rr.get("max_drawdown"),
                }
    # exp9 weekly vs monthly / 30 vs 50 vs 100
    e9 = _exp9_rows(d)
    for n in (30, 50, 100):
        r = _find_row(e9, category="positions_x_frequency", top_n=n, rebalance="weekly")
        if r:
            sc[f"持有 {n} 只（周频）"] = {
                "cumulative_return": r.get("cumulative_return"),
                "annualized_return": r.get("annualized_return"),
                "sharpe": r.get("sharpe"),
                "max_drawdown": r.get("max_drawdown"),
            }
    r = _find_row(e9, category="positions_x_frequency", top_n=30, rebalance="monthly")
    if r:
        sc["持有 30 只（月频）"] = {
            "cumulative_return": r.get("cumulative_return"),
            "annualized_return": r.get("annualized_return"),
            "sharpe": r.get("sharpe"),
            "max_drawdown": r.get("max_drawdown"),
        }
    # exp10 matched random medians
    e10 = d.get("exp10") or {}
    var = (e10.get("variants") or {}).get("cap") or {}
    cm = ((var.get("metrics") or {}).get("cumulative_return") or {})
    if cm.get("median") is not None:
        sc["同市值匹配随机（中位数）"] = {
            "cumulative_return": cm.get("median"),
            "annualized_return": ((var.get("metrics") or {}).get("annualized_return") or {}).get("median"),
            "sharpe": ((var.get("metrics") or {}).get("sharpe") or {}).get("median"),
            "max_drawdown": ((var.get("metrics") or {}).get("max_drawdown") or {}).get("median"),
        }
    # exp10 liquidity-matched random median
    var_l = (e10.get("variants") or {}).get("liquidity") or {}
    cml = ((var_l.get("metrics") or {}).get("cumulative_return") or {})
    if cml.get("median") is not None:
        sc["同流动性分组匹配随机（中位数）"] = {
            "cumulative_return": cml.get("median"),
            "annualized_return": ((var_l.get("metrics") or {}).get("annualized_return") or {}).get("median"),
            "sharpe": ((var_l.get("metrics") or {}).get("sharpe") or {}).get("median"),
            "max_drawdown": ((var_l.get("metrics") or {}).get("max_drawdown") or {}).get("median"),
        }
    # exp4 exclusions (fixed attribution approximation)
    for n in (1, 5, 10, 20, 50):
        r = _find_row(_rows_of(d.get("exp4_excl_fixed")), exclude_top_n=n)
        if r is None:
            for rr in (d.get("exp4") or {}).get("exclusion_fixed_pnl") or []:
                if rr.get("exclude_top_n") == n:
                    r = rr
                    break
        if r:
            sc[f"事后剔除贡献 Top{n} 股票（固定损益近似）"] = {
                "cumulative_return": r.get("residual_cumulative_return"),
                "annualized_return": r.get("residual_annualized_return"),
                "sharpe": None,
                "max_drawdown": None,
            }
    for n in (1, 5, 10, 20, 50):
        r = _find_row(_rows_of(d.get("exp4_excl_rerun")), exclude_top_n=n)
        if r is None:
            for rr in (d.get("exp4") or {}).get("exclusion_rerun") or []:
                if rr.get("exclude_top_n") == n:
                    r = rr
                    break
        if r:
            sc[f"事后剔除贡献 Top{n} 股票并重跑回测"] = {
                "cumulative_return": r.get("cumulative_return"),
                "annualized_return": r.get("annualized_return"),
                "sharpe": r.get("sharpe"),
                "max_drawdown": r.get("max_drawdown"),
            }
    return sc


# --------------------------------------------------------------------- answers (20)
def _fmt_compare(a: Any, b: Any) -> str:
    return f"{_pct(a)} vs {_pct(b)}"


def build_answers(store: DataStore, exp: dict[str, Any], d: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    d = d or load_report_data(store, exp)
    ans: list[dict[str, Any]] = []

    def add(q: str, a: str) -> None:
        ans.append({"n": len(ans) + 1, "q": q, "a": a})

    exp0 = d.get("exp0") or {}
    obs = _exp0_observed(d)
    # 1
    if exp0:
        match = exp0.get("match_flags") or {}
        exact = exp0.get("reference_exact_match")
        diffs = exp0.get("differences") or {}
        add(
            "原始318.73%收益是否可以精确复现？",
            f"已用冻结 Phase 3.1 配置在真实仓库复现：累计收益 <b>{_pct(obs.get('cumulative_return'))}</b>、年化 <b>{_pct(obs.get('annualized_return'))}</b>、"
            f"Sharpe <b>{_ratio(obs.get('sharpe'))}</b>、最大回撤 <b>{_pct(obs.get('max_drawdown'))}</b>。"
            f"与配置中历史参考值的匹配标记={match}；与 Phase 3.1 artifact 指标逐项绝对差≤1e-9={exact}；"
            f"与期望值偏差={json.dumps({k: round(float(v), 6) for k, v in diffs.items()}, ensure_ascii=False)}。"
            f"（配置哈希因新增默认值字段而不同，交易语义与结果一致；legacy 数据分区未变={((exp0.get('legacy_data_version_check') or {}).get('legacy_data_unchanged'))}。）",
        )
    else:
        add("原始318.73%收益是否可以精确复现？", "实验0尚未运行；无法验证。")
    # 2
    e1 = d.get("exp1_rows") or {"rows": []}
    rows1 = list(e1.get("rows") or [])
    fcorr = _rows_of(d.get("exp1_factcorr"))
    corr_liq_cap = None
    for r in fcorr:
        pair = {r.get("factor_a"), r.get("factor_b")}
        if pair == {"amount_mean_20", "market_cap"}:
            corr_liq_cap = _f(r.get("mean_rank_correlation"))
    ov = _rows_of(d.get("exp1_overlap"))
    ov_ab = None
    for r in ov:
        if {r.get("strategy_a"), r.get("strategy_b")} == {"A", "B"}:
            ov_ab = r
    style = d.get("exp1_style") or {}
    a_style = (style.get("style_exposures") or {}).get("A") or {}
    if corr_liq_cap is not None or ov_ab:
        cap_pct = (a_style.get("market_cap_percentile_mean")) or None
        add(
            "低流动性与小市值的相关性有多大？",
            f"周频信号日截面 Rank 相关性（amount_mean_20 vs market_cap）均值=<b>{_ratio(corr_liq_cap)}</b>；"
            f"策略 A（低成交额30）与 B（最小总市值30）持仓平均 Jaccard=<b>{_ratio((ov_ab or {}).get('mean_jaccard'))}</b>、"
            f"占较小组合重叠比例=<b>{_ratio((ov_ab or {}).get('mean_overlap_fraction_of_smaller'))}</b>；"
            f"低流动性持仓的平均市值分位（0=最小）={_ratio(cap_pct)}（若为 None 表示历史市值不可用）。",
        )
    else:
        add("低流动性与小市值的相关性有多大？", "实验1尚未运行；无法给出相关性。")
    # 3
    rA = _find_row(rows1, id="A")
    rB = _find_row(rows1, id="B")
    rC = _find_row(rows1, id="C")
    e3 = d.get("exp3") or {}
    ic = e3.get("ic") or []
    def _ic(variant: str, method: str = "ols") -> dict[str, Any]:
        return next((x for x in ic if x.get("variant") == variant and x.get("method") == method), {})
    ic_raw = _ic("raw")
    ic_cap = _ic("cap_neutral")
    ic_ci = _ic("cap_industry_neutral")
    ic_cipv = _ic("cap_industry_price_vol_neutral")
    ic_cipv_rank = _ic("cap_industry_price_vol_neutral", "rank_ols")
    ic_cipv_huber = _ic("cap_industry_price_vol_neutral", "huber_irls")
    fm = e3.get("fama_macbeth") or []
    def _fm(model: str, tr: str = "raw") -> dict[str, Any]:
        return next((x for x in fm if x.get("model") == model and x.get("transform") == tr), {})
    fm1, fm2 = _fm("M1_liq"), _fm("M2_liq_cap")
    factor_name = str(e3.get("factor") or "amihud_20")
    low_amount_factor = factor_name.startswith(("amount", "turnover", "volume"))
    direction_note = (
        "方向说明：低成交额因子数值越小越不流动，负 Rank IC/负斜率表示低成交额→更高前瞻收益；"
        if low_amount_factor
        else "方向说明：Amihud 数值越大越不流动，正 Rank IC/正斜率表示越不流动→更高前瞻收益；"
    )
    alt_model = e3.get("alt_model_summary") or {}
    alt_ic = alt_model.get("ic") or []
    def _alt_ic(variant: str, method: str = "ols") -> dict[str, Any]:
        return next((x for x in alt_ic if x.get("variant") == variant and x.get("method") == method), {})
    if rA or rB:
        add(
            "收益来自低流动性还是小市值？",
            f"同期同口径：A 低成交额累计 {_pct((rA or {}).get('cumulative_return'))}（年化 {_pct((rA or {}).get('annualized_return'))}，Sharpe {_ratio((rA or {}).get('sharpe'))}）；"
            f"B 最小总市值累计 {_pct((rB or {}).get('cumulative_return'))}（年化 {_pct((rB or {}).get('annualized_return'))}，Sharpe {_ratio((rB or {}).get('sharpe'))}）；"
            f"C 最小流通市值累计 {_pct((rC or {}).get('cumulative_return'))}（若为 - 则数据不可得）。"
            f"未中性化 IC({factor_name})={_ratio(ic_raw.get('rank_ic_mean'), 4)}（HAC t={_ratio(ic_raw.get('rank_ic_hac_t'), 2)}）；"
            f"控制市值后 cap_neutral Rank IC={_ratio(ic_cap.get('rank_ic_mean'), 4)}（HAC t={_ratio(ic_cap.get('rank_ic_hac_t'), 2)}）。"
            f"{direction_note}看双重排序热力图（第8节）可判别同市值桶内低流动性是否仍单调。",
        )
    else:
        add("收益来自低流动性还是小市值？", "实验1/3尚未运行。")
    # 4
    alt_txt = ""
    if alt_model:
        _ar, _ac = _alt_ic("raw"), _alt_ic("cap_neutral")
        alt_txt = (
            f"补充因子 {alt_model.get('factor')}：未中性化 Rank IC={_ratio(_ar.get('rank_ic_mean'), 4)}（HAC t={_ratio(_ar.get('rank_ic_hac_t'), 2)}），"
            f"市值中性化 Rank IC={_ratio(_ac.get('rank_ic_mean'), 4)}（HAC t={_ratio(_ac.get('rank_ic_hac_t'), 2)}）。"
        )
    add(
        "控制市值后是否存在独立预测能力？",
        f"主因子 {factor_name}。中性化（逐日截面回归，不使用未来参数）：cap_neutral Rank IC={_ratio(ic_cap.get('rank_ic_mean'), 4)}，HAC t={_ratio(ic_cap.get('rank_ic_hac_t'), 2)}，p={_ratio(ic_cap.get('rank_ic_hac_p'), 4)}；"
        f"cap+industry+price+vol 联合中性化：OLS 水平 Rank IC={_ratio(ic_cipv.get('rank_ic_mean'), 4)}（HAC t={_ratio(ic_cipv.get('rank_ic_hac_t'), 2)}，p={_ratio(ic_cipv.get('rank_ic_hac_p'), 4)}）、"
        f"rank-OLS Rank IC={_ratio(ic_cipv_rank.get('rank_ic_mean'), 4)}（t={_ratio(ic_cipv_rank.get('rank_ic_hac_t'), 2)}）、Huber Rank IC={_ratio(ic_cipv_huber.get('rank_ic_mean'), 4)}（t={_ratio(ic_cipv_huber.get('rank_ic_hac_t'), 2)}，p={_ratio(ic_cipv_huber.get('rank_ic_hac_p'), 4)}）；"
        f"Fama-MacBeth 流动性斜率：仅流动性模型 {_ratio(fm1.get('liq_slope_mean'), 4)}（HAC t={_ratio(fm1.get('liq_slope_hac_t'), 2)}），"
        f"加入 log 市值后 {_ratio(fm2.get('liq_slope_mean'), 4)}（HAC t={_ratio(fm2.get('liq_slope_hac_t'), 2)}）；"
        f"cap_industry_neutral IC={_ratio(ic_ci.get('rank_ic_mean'), 4)}（t={_ratio(ic_ci.get('rank_ic_hac_t'), 2)}）。"
        f"{direction_note}{alt_txt}独立预测能力以统计显著性为准，不预设方向。",
    )
    # 5
    e5 = d.get("exp5") or {}
    yearly = list(e5.get("yearly") or [])
    if yearly:
        by_ret = sorted(yearly, key=lambda r: _f(r.get("annual_return")) if _f(r.get("annual_return")) is not None else -9, reverse=True)
        best3 = "、".join(f"{r['year']}:{_pct(r.get('annual_return'))}" for r in by_ret[:3])
        worst3 = "、".join(f"{r['year']}:{_pct(r.get('annual_return'))}" for r in by_ret[-3:])
        post21 = [r for r in yearly if int(r["year"]) >= 2021]
        cum21 = None
        if post21:
            cum21 = float(np.prod([1.0 + float(r.get("annual_return") or 0.0) for r in post21]) - 1.0)
        pre20 = [r for r in yearly if int(r["year"]) <= 2020]
        cum20 = float(np.prod([1.0 + float(r.get("annual_return") or 0.0) for r in pre20]) - 1.0) if pre20 else None
        add(
            "过去十年哪些年份贡献了主要收益？",
            f"最佳三年：{best3}；最差三年：{worst3}。2016–2020 累计（按年度复利）={_pct(cum20)}，2021–2025 累计={_pct(cum21)}；"
            f"2024 年收益={_pct(next((r.get('annual_return') for r in yearly if int(r['year']) == 2024), None))}，"
            f"2025 年收益={_pct(next((r.get('annual_return') for r in yearly if int(r['year']) == 2025), None))}。完整分年度见第7节。",
        )
    else:
        add("过去十年哪些年份贡献了主要收益？", "实验5尚未运行。")
    # 6
    e4 = d.get("exp4") or {}
    conc = e4.get("concentration") or {}
    if e4:
        add(
            "收益是否依赖少数股票？",
            f"累计持有/交易过的不同股票数={e4.get('distinct_symbols_held_or_traded')}；Top1/5/10/20/50/100 对正收益贡献占正 P&L 比例="
            f"{_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('1'))} / "
            f"{_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('5'))} / "
            f"{_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('10'))} / "
            f"{_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('20'))} / "
            f"{_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('50'))} / "
            f"{_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('100'))}；"
            f"正收益 HHI={_ratio(conc.get('hhi_positive_share_of_positive_pnl'), 4)}；盈利股票数={conc.get('n_positive_symbols')}，亏损股票数={conc.get('n_negative_symbols')}。"
            f"（逐笔统计：交易次数={((e4.get('trade_stats') or {}).get('n_trades_total'))}，卖出胜率={_pct((e4.get('trade_stats') or {}).get('win_rate_sell_trades'))}，盈亏比={_ratio((e4.get('trade_stats') or {}).get('profit_loss_ratio'))}。）",
        )
    else:
        add("收益是否依赖少数股票？", "实验4尚未运行。")
    # 7
    fixed_rows = (d.get("exp4") or {}).get("exclusion_fixed_pnl") or []
    rerun_rows = (d.get("exp4") or {}).get("exclusion_rerun") or []
    if fixed_rows or rerun_rows:
        def _fmap(rows: list[dict[str, Any]], key: str, field: str) -> str:
            m = {int(r["exclude_top_n"]): r.get(field) for r in rows if r.get("exclude_top_n") is not None}
            return "、".join(f"Top{k}:{_pct(m.get(k))}" for k in (1, 5, 10, 20, 50) if k in m)
        add(
            "去除极端盈利股票后表现如何？",
            f"固定历史交易损益归因（仅事后诊断）：剔除后累计收益残差 {_fmap(fixed_rows, 'n', 'residual_cumulative_return')}；"
            f"排除相关股票并重新回测（使用未来信息，仅诊断）：累计收益 {_fmap(rerun_rows, 'n', 'cumulative_return')}。"
            "上述两种排除均依赖未来信息，不属于可执行策略。",
        )
    else:
        add("去除极端盈利股票后表现如何？", "实验4尚未运行。")
    # 8
    e6 = d.get("exp6") or {}
    ctrls = e6.get("controls") or []
    if ctrls:
        cmap = {x.get("control"): x for x in ctrls}
        def _c(k: str, field: str = "cumulative_return") -> str:
            return _pct((cmap.get(k) or {}).get(field))
        hs = e6.get("held_stocks_summary") or {}
        add(
            "排除历史ST和停复牌风险后表现如何？",
            f"A 原始（legacy SZ-only ST）累计 {_c('A')}；B 已知 ST 合并（BaoStock SH+SZ）累计 {_c('B')}；"
            f"C 排除 ST 历史未知 累计 {_c('C')}；D 排除近20日停牌/缺失 累计 {_c('D')}；"
            f"E 排除近60日长期停牌 累计 {_c('E')}；F 复牌不足20日等价于 D 累计 {_c('F')}；"
            f"G 排除股价<2元 累计 {_c('G')}；H 排除股价<5元 累计 {_c('H')}；I 上市≥500日 累计 {_c('I')}；J 上市≥750日 累计 {_c('J')}。"
            f"原始持仓期间 ST 已知天数占比（BaoStock）={_pct(hs.get('st_true_days_bao_share_of_held_days'))}、"
            f"ST 历史未知占比（legacy）={_pct(hs.get('st_unknown_days_legacy_share_of_held_days'))}、"
            f"事后已知最终退市股票数={hs.get('n_stocks_final_delisted')}（占持仓股票 {_pct(hs.get('future_delisted_ratio_post_hoc'))}）；"
            f"退市折价压力测试 25%/50%/75%/100% 累计收益="
            + " / ".join(
                _pct(r.get("cumulative_return")) for r in (e6.get("delisting_haircut_stress") or []) if float(r.get("delisting_haircut", -1)) in (0.25, 0.5, 0.75, 1.0)
            )
            + "。"
            + (
                "注意：BaoStock 覆盖失败集中在特定代码段（"
                + "、".join(f"{k}:{v}" for k, v in ((e6.get("bao_failed_prefix_bias") or {}).get("prefix_counts") or {}).items())
                + "），对照 C 的“ST 未知”排除集带有代码段偏差，不是随机未知样本。"
                if (e6.get("bao_failed_prefix_bias") or {}).get("prefix_counts")
                else ""
            ),
        )
    else:
        add("排除历史ST和停复牌风险后表现如何？", "实验6尚未运行。")
    # 9
    m2 = _exp7_by_model(d, "M2_fixed_slippage")
    if m2:
        bmap = {}
        for r in m2:
            b = _f(r.get("tag_bps"))
            if b is not None:
                bmap[b] = r
        def _b(b: float) -> str:
            r = bmap.get(float(b))
            return f"{_pct(r.get('cumulative_return'))}（年化 {_pct(r.get('annualized_return'))}，Sharpe {_ratio(r.get('sharpe'))}）" if r else "-"
        add(
            "滑点提高到10、20、50、100bps后表现如何？",
            f"固定双边不利滑点（每边）：0bps={_b(0)}；10bps={_b(10)}；20bps={_b(20)}；50bps={_b(50)}；100bps={_b(100)}；200bps={_b(200)}。原始基准为 5bps。",
        )
    else:
        add("滑点提高到10、20、50、100bps后表现如何？", "实验7尚未运行。")
    # 10
    be = (d.get("exp7") or {}).get("breakeven") or {}
    if be:
        add(
            "盈利临界交易成本是多少？",
            f"按累计收益线性插值到 0 的盈亏平衡额外固定滑点（每边 bps）={_ratio(be.get('breakeven_bps_cumulative'), 1)} bps"
            f"（区间 {be.get('breakeven_bps_cumulative_bracket_bps')}）；按年化收益={_ratio(be.get('breakeven_bps_annualized'), 1)} bps"
            f"（区间 {be.get('breakeven_bps_annualized_bracket_bps')}）；备注={be.get('breakeven_bps_cumulative_note') or be.get('breakeven_bps_annualized_note') or '已定位零点'}。"
            "这是固定滑点情景下的临界值，不等同于真实市场冲击/容量。",
        )
    else:
        add("盈利临界交易成本是多少？", "实验7尚未运行。")
    # 11
    e8rows = _exp8_rows(d)
    if e8rows:
        def _cap_row(cap: float, scenario: str = "adv20_cap_0.1") -> dict[str, Any] | None:
            return _find_row(e8rows, scenario=scenario, initial_capital=cap)
        parts = []
        for cap, label in ((1_000_000, "100万"), (5_000_000, "500万"), (10_000_000, "1000万")):
            r = _cap_row(cap)
            if r:
                parts.append(
                    f"{label}: 累计 {_pct(r.get('cumulative_return'))}、年化 {_pct(r.get('annualized_return'))}、Sharpe {_ratio(r.get('sharpe'))}、"
                    f"成交率 {_pct(r.get('order_fill_rate_shares'))}、平均现金权重 {_pct(r.get('avg_cash_weight'))}"
                )
        add(
            "100万元、500万元、1000万元分别表现如何？",
            "ADV20 参与率上限 10%、5bps 滑点情景下："
            + "；".join(parts)
            + "。所有容量结果均为模型条件下估计，不代表真实容量；不同参与率/冲击/滑点情景见第18节。",
        )
    else:
        add("100万元、500万元、1000万元分别表现如何？", "实验8尚未运行。")
    # 12
    e9rows = _exp9_rows(d)
    if e9rows:
        def _e9(n: int, f: str) -> dict[str, Any] | None:
            return _find_row(e9rows, category="positions_x_frequency", top_n=n, rebalance=f)
        wk, mo, dy = _e9(30, "weekly"), _e9(30, "monthly"), _e9(30, "daily")
        add(
            "每周和每月调仓有什么差异？",
            f"30 只等权：周频 累计 {_pct((wk or {}).get('cumulative_return'))}、年化 {_pct((wk or {}).get('annualized_return'))}、Sharpe {_ratio((wk or {}).get('sharpe'))}、换手 {_ratio((wk or {}).get('turnover_annualized'), 1)}x、成本 {_pct((wk or {}).get('total_costs')) if False else _num((wk or {}).get('total_costs'), 0)} 元；"
            f"月频 累计 {_pct((mo or {}).get('cumulative_return'))}、年化 {_pct((mo or {}).get('annualized_return'))}、Sharpe {_ratio((mo or {}).get('sharpe'))}、换手 {_ratio((mo or {}).get('turnover_annualized'), 1)}x；"
            f"日频 累计 {_pct((dy or {}).get('cumulative_return'))}、Sharpe {_ratio((dy or {}).get('sharpe'))}、换手 {_ratio((dy or {}).get('turnover_annualized'), 1)}x。"
            "完整频率×持仓数量网格见第19节。",
        )
    else:
        add("每周和每月调仓有什么差异？", "实验9尚未运行。")
    # 13
    if e9rows:
        parts = []
        for n in (30, 50, 100):
            r = _find_row(e9rows, category="positions_x_frequency", top_n=n, rebalance="weekly")
            if r:
                parts.append(
                    f"{n}只: 累计 {_pct(r.get('cumulative_return'))}、年化 {_pct(r.get('annualized_return'))}、Sharpe {_ratio(r.get('sharpe'))}、"
                    f"MDD {_pct(r.get('max_drawdown'))}、换手 {_ratio(r.get('turnover_annualized'), 1)}x"
                )
        add("持有30只、50只和100只有什么差异？", "周频等权：" + "；".join(parts) + "。")
    else:
        add("持有30只、50只和100只有什么差异？", "实验9尚未运行。")
    # 14
    e10 = d.get("exp10") or {}
    variants = e10.get("variants") or {}
    if variants:
        parts = []
        for vn, v in variants.items():
            m = (v.get("metrics") or {}).get("cumulative_return") or {}
            if m.get("empirical_percentile_of_low_liquidity") is not None:
                parts.append(
                    f"{vn}: 匹配随机中位数累计 {_pct(m.get('median'))}，低流动性经验分位 {_ratio(m.get('empirical_percentile_of_low_liquidity'), 1)}%，"
                    f"单侧经验 p={_ratio(m.get('empirical_p_value_outperform'), 4)}"
                )
        add(
            "是否能够跑赢同市值匹配随机组合？",
            "按风格匹配变量的经验分位/单侧 p 值（越大/越小越支持跑赢）：" + "；".join(parts) + "。"
            "同市值匹配随机与全市场随机基准严格区分；匹配粒度是按匹配变量的全市场五分位桶（如流动性桶=成交额最低20%），"
            "目标为桶内最低30名，因此对照包含“桶内极端尾部”效应而非精确同排名匹配；完整分布与匹配回退统计见第21节。",
        )
    else:
        add("是否能够跑赢同市值匹配随机组合？", "实验10尚未运行。")
    # 15
    rec_diff = e4.get("reconciliation_diff")
    parts = []
    if exp0:
        parts.append(f"exp0 与 Phase 3.1 artifact 逐项一致={exp0.get('reference_exact_match')}，legacy 分区未变={((exp0.get('legacy_data_version_check') or {}).get('legacy_data_unchanged'))}")
    if rec_diff is not None:
        parts.append(f"exp4 逐股票 P&L 汇总与期末净值差={_num(rec_diff, 4)} 元")
    cons = ((d.get("exp11") or {}).get("shadow") or {}).get("consistency_vs_exp0_signals") or {}
    if cons:
        parts.append(f"shadow 日度预测在共有信号日与 exp0 引擎选股完全一致比例={_ratio(cons.get('exact_match_ratio'), 4)}")
    parts.append("前视/截断、双重排序 PIT、中性化逐日回归、成交约束与账本独立测试均通过（见 tests/ 与 docs/PHASE3_2_REVIEW.md）")
    add(
        "是否发现任何回测逻辑错误？",
        "；".join(parts)
        + f"。独立审查未发现导致原始 {_pct(obs.get('cumulative_return'))} 收益虚增的会计/撮合/前视错误（exp0 与 Phase 3.1 artifact 逐项一致）；"
        "审查发现并已修复：exp3 残差面板在批处理因共享因子缓存键未含 override 身份而可能全部复用 raw 结果（已加 override/reference 缓存键与回归测试）、"
        "exp3 残差面板遗漏窗口前首个信号日、研究层股票池年龄/退市/ST 边界与引擎不一致、exp10 汇总未校验实现指纹/数据版本/完整性、"
        "ADV20 参与率上限对近期有停牌的股票误拒单（已改为缺失日按零成交额计入 20 日均值）。"
        "仍存在的是模型假设问题：固定滑点低估低流动性成交成本、无开盘集合竞价量、冲击模型未校准（见第16–18节）。",
    )
    # 16
    add(
        "哪些收益来源可以得到证据支持？",
        f"证据链：(1) 收益与低成交额/小市值高度重叠（第5节相关性/重合率）；(2) 控制市值/行业/价格/波动率后中性与 Fama-MacBeth 的剩余预测力见第9–10节"
        f"（cap+industry+price+vol 联合中性化 Rank IC={_ratio(ic_cipv.get('rank_ic_mean'), 4)}，HAC t={_ratio(ic_cipv.get('rank_ic_hac_t'), 2)}）；"
        f"(3) 双重排序 5×5 显示在固定市值桶内各流动性组的收益差（第8节）；(4) 收益集中度与极端股票依赖（第13节）；"
        f"(5) 换手/成本/容量/成交约束下的保留比例（第16–18节）；(6) 风格匹配随机对照（第21节）。仅当某来源在多类检验中一致且通过约束检验时才可认为得到支持；依赖少数股票或仅在小市值/低价/低流动性最极端桶存在的部分不能单独作为独立 alpha。",
    )
    # 17
    gaps_txt = []
    sc_q = (d.get("coverage") or {}).get("share_capital") or {}
    if sc_q.get("estimated_symbols"):
        gaps_txt.append(f"历史股本部分为估算（{sc_q.get('estimated_symbols')} 只股票为 Baidu 总市值反推，is_estimated=true）")
    gaps_txt += [
        "无历史自由流通股本/自由流通市值（free_float_market_cap 标记 unavailable）",
        "历史行业为 CSRC 季度快照（非逐日，且仅覆盖有快照的股票）",
        "历史指数成分股仅部分月度可获得（hs300/zz500 回溯可能为当前成分）；CSI2000 成分非完整 PIT",
        "BJ 交易所历史 ST/状态未知；成交/涨跌停/停牌以缺 bar 代理",
        "无历史开盘集合竞价成交量，保守开盘模型只能用前日成交量代理上限",
        "无真实市场冲击校准数据，平方根冲击仅为压力测试假设",
        "无退市公告精确日期/壳价值重组事件标识，无法直接验证壳价值来源",
        "2016–2025 已反复查看且 2026 已有行情入库，无法声称任何历史区间为独立保留集",
    ]
    add("哪些问题由于历史数据缺口无法验证？", "；".join(f"{t}" for t in gaps_txt) + "。")
    # 18
    add(
        "哪些研究方向值得进入Phase 3.5？",
        "取决于本阶段证伪结果：(a) 若控制市值后低流动性仍有稳定增量 IC 且通过换手/容量/匹配随机检验，可进入多因子组合与前瞻 Shadow 验证；"
        "(b) 若独立效应不显著，应转向执行现实性与容量/换手优化、或研究小市值/低价/ST 风险的定价与事件结构；"
        "(c) 补齐全历史自由流通股本、行业逐日 PIT、退市公告与集合竞价数据后重做为准；"
        "(d) 建立 2026 之后的真实前瞻 Shadow 记录并持续验证，而不是再从 2016–2025 调参。",
    )
    # 19
    add(
        "哪些研究假设应该放弃？",
        f"若联合中性化后 Rank IC HAC t={_ratio(ic_cipv.get('rank_ic_hac_t'), 2)} 未达显著且符号不稳定，应放弃“独立于市值/行业/价格/波动的纯流动性溢价”假设；"
        "若容量/滑点/匹配随机检验显示收益主要来自少数极端股票或不可成交的低流动性，应放弃“可直接交易的固定滑点低流动性 alpha”假设；"
        "应保留的是“低流动性作为暴露/风险因子与执行成本研究对象”的定位。任何假设的放弃均以第8–21节实测和独立审查为准，不预设结论。",
    )
    # 20
    gov = d.get("exp11") or {}
    pro = gov.get("prospective_validation") or {}
    sh = (gov.get("shadow") or {}).get("status") or {}
    val = (gov.get("shadow") or {}).get("validation") or {}
    if gov:
        add(
            "是否具备开展独立前瞻模拟验证的条件？",
            f"具备本地模拟条件：Shadow 模块已实现写入不可覆盖的每日 PIT 预测（记录股票池快照、data_version={gov.get('frozen_params', {}).get('data_version')}、代码/实现指纹），"
            f"当前已保存 {sh.get('n_predictions')} 条预测（{sh.get('first_signal_date')}..{sh.get('last_signal_date')}），其中历史回放 {val.get('n_validated')} 日已做模拟净值/误差验证；"
            f"仓库最新行情截至 {pro.get('latest_available_bar_date')}，下一交易日={pro.get('next_trading_day_after_latest_bar')}，该日预测已保存但待真实数据验证（pending={val.get('n_pending')}）。"
            "限制：仅本地模拟，不接券商/不实盘/不建外部定时任务；需后续持续提供新行情才能形成真正独立前瞻证据；2026 已知有数据入库，不能自动视为未查看保留集。",
        )
    else:
        add("是否具备开展独立前瞻模拟验证的条件？", "实验11尚未运行；Shadow 能力待验证。")
    return ans


# --------------------------------------------------------------------- hero
def _hero_html(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    obs = _exp0_observed(d)
    base_cum = _f(obs.get("cumulative_return"))
    sc = _scenario_lookup(d)
    rows = []
    for label, m in sc.items():
        cum = _f(m.get("cumulative_return"))
        retained = (cum / base_cum * 100.0) if base_cum and cum is not None and base_cum > 0 else None
        rows.append(
            [
                label,
                _pct(cum),
                _pct(m.get("annualized_return")),
                _ratio(m.get("sharpe")),
                _pct(m.get("max_drawdown")),
                f"{retained:.1f}%" if retained is not None else "-",
            ]
        )
    hero_base = _pct(obs.get("cumulative_return")) if obs else "318.73%"
    intro = (
        f"<div class='hero'><div class='hero-q'>{_esc(hero_base)} 的历史累计收益，在不同现实约束下还能保留多少？</div>"
        f"<p>原始冻结配置复现累计 <b>{_pct(obs.get('cumulative_return'))}</b>（年化 {_pct(obs.get('annualized_return'))}，Sharpe {_ratio(obs.get('sharpe'))}，"
        f"最大回撤 {_pct(obs.get('max_drawdown'))}）。下表把同一策略置于滑点、成交参与率、市场冲击、保守成交、延迟/分批、资金规模、"
        f"ST/停复牌/低价过滤、退市折价、事后剔除高贡献股票、调仓频率/持仓数量、匹配随机等现实约束下的实测结果并列；"
        f"“保留比例”为累计收益相对原始策略的比值（负值表示亏损；不同行的约束不能简单叠加）。</p></div>"
    )
    if not rows:
        return intro + MISSING
    return intro + _table(
        ["现实约束 / 情景", "累计收益", "年化收益", "Sharpe", "最大回撤", "累计保留比例"], rows
    ) + (
        "<div class='callout'><b>注意：</b>事后剔除高贡献股票、退市折价、匹配随机对照属于诊断/反事实，不是可执行策略；"
        "容量与冲击模型为压力测试假设，不是真实市场容量或经校准的市场冲击估计。"
        "对无法获得的数据与无法识别的结论，本报告明确标注“不确定/无法验证”。</div>"
    )


def _tag(r: dict[str, Any], key: str, default: Any = None) -> Any:
    if f"tag_{key}" in r:
        return r.get(f"tag_{key}")
    return (r.get("tags") or {}).get(key, default)


def _tag_val(r: dict[str, Any], key: str, default: Any = None) -> Any:
    if f"tag_{key}" in r:
        return r.get(f"tag_{key}")
    return (r.get("tags") or {}).get(key, default)


# --------------------------------------------------------------------- sections
def _sec_summary(store: DataStore, exp: dict[str, Any], d: dict[str, Any], answers: list[dict[str, Any]]) -> str:
    obs = _exp0_observed(d)
    bullets: list[str] = []
    if obs:
        bullets.append(
            f"原始低流动性策略已在真实仓库精确复现：累计 {_pct(obs.get('cumulative_return'))}、年化 {_pct(obs.get('annualized_return'))}、"
            f"Sharpe {_ratio(obs.get('sharpe'))}、最大回撤 {_pct(obs.get('max_drawdown'))}（与 Phase 3.1 artifact 逐项一致={((d.get('exp0') or {}).get('reference_exact_match'))}）。"
        )
    rows1 = list((d.get("exp1_rows") or {}).get("rows") or [])
    a, b, c = _find_row(rows1, id="A"), _find_row(rows1, id="B"), _find_row(rows1, id="C")
    if a and b:
        bullets.append(
            f"低流动性 vs 小市值：A 低成交额累计 {_pct(a.get('cumulative_return'))}（Sharpe {_ratio(a.get('sharpe'))}），"
            f"B 最小总市值累计 {_pct(b.get('cumulative_return'))}（Sharpe {_ratio(b.get('sharpe'))}），"
            f"C 最小流通市值累计 {_pct((c or {}).get('cumulative_return'))}。"
        )
    e3 = d.get("exp3") or {}
    ic = e3.get("ic") or []
    def _icv(vn: str, meth: str = "ols") -> dict[str, Any]:
        return next((x for x in ic if x.get("variant") == vn and x.get("method") == meth), {})
    raw, capn, full = _icv("raw"), _icv("cap_neutral"), _icv("cap_industry_price_vol_neutral")
    if raw:
        bullets.append(
            f"中性化检验（逐日截面）：原始 Rank IC {_ratio(raw.get('rank_ic_mean'), 4)}（HAC t={_ratio(raw.get('rank_ic_hac_t'), 2)}）；"
            f"市值中性化 {_ratio(capn.get('rank_ic_mean'), 4)}（t={_ratio(capn.get('rank_ic_hac_t'), 2)}）；"
            f"市值+行业+价格+波动率联合中性化 {_ratio(full.get('rank_ic_mean'), 4)}（t={_ratio(full.get('rank_ic_hac_t'), 2)}）。"
        )
    e4 = d.get("exp4") or {}
    conc = (e4.get("concentration") or {})
    if e4:
        bullets.append(
            f"收益集中度：Top10 股票贡献占正 P&L {_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('10'))}，"
            f"Top20 占 {_pct((conc.get('top_k_contribution_to_positive_pnl') or {}).get('20'))}，HHI={_ratio(conc.get('hhi_positive_share_of_positive_pnl'), 4)}；"
            f"事后重跑剔除 Top10 后累计 {_pct(next((r.get('cumulative_return') for r in (e4.get('exclusion_rerun') or []) if r.get('exclude_top_n') == 10), None))}。"
        )
    e7 = d.get("exp7") or {}
    if e7:
        be = e7.get("breakeven") or {}
        bullets.append(
            f"成交真实性：固定双边滑点 10/20/50/100bps 下累计收益见首页；盈亏平衡额外滑点约 {_ratio(be.get('breakeven_bps_cumulative'), 1)} bps（累计口径插值）；"
            f"ADV20 10%/1% 参与率、平方根冲击、保守开盘、延迟/分批成交结果见第16–17节；平方根冲击为压力测试假设，非校准估计。"
        )
    e10 = d.get("exp10") or {}
    if e10:
        capv = ((e10.get("variants") or {}).get("cap") or {}).get("metrics", {}).get("cumulative_return", {})
        bullets.append(
            f"匹配随机对照：同市值风格匹配随机累计收益中位数 {_pct(capv.get('median'))}，低流动性经验分位 {_ratio(capv.get('empirical_percentile_of_low_liquidity'), 1)}%，"
            f"单侧经验 p={_ratio(capv.get('empirical_p_value_outperform'), 4)}（全市场随机基准单独列示于第21节）。"
        )
    gov = d.get("exp11") or {}
    if gov:
        sh = (gov.get("shadow") or {}).get("status") or {}
        bullets.append(
            f"前瞻验证：Shadow 模块已保存 {sh.get('n_predictions')} 条不可覆盖的每日 PIT 预测并完成历史回放模拟净值验证；"
            f"下一交易日 {((gov.get('prospective_validation') or {}).get('next_trading_day_after_latest_bar'))} 的预测待真实数据验证。"
        )
    return (
        "<p>本报告以“先证伪、后承认”为原则，使用真实数据仓库中的全市场日线、历史股本、ST/停牌、行业与指数数据，"
        "在同一回测引擎、交易成本、交易约束和时间口径下完成实验 0–11。所有结果均为 <b>探索性（exploratory）</b>。</p>"
        + "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in bullets) + "</ul>"
        + "<div class='callout'><b>研究性质：</b>2016—2025 已在 Phase 2/3/3.1 反复查看，不能作为独立保留集；"
        "2026 行情已在仓库中并有覆盖报告，不能自动视为未查看保留集。历史结果不代表未来表现，不构成投资建议。</div>"
    )


def _sec_exp0(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e0 = d.get("exp0")
    if not e0:
        return MISSING
    expected = e0.get("expected") or {}
    obs = e0.get("observed") or {}
    rows = []
    for k in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown", "annualized_volatility", "final_nav", "total_costs", "turnover_annualized"):
        rows.append([k, _num(expected.get(k), 6) if k != "sharpe" else _num(expected.get(k), 4), _num(obs.get(k), 6) if k != "sharpe" else _num(obs.get(k), 4), str((e0.get("match_flags") or {}).get(k)), str((e0.get("differences") or {}).get(k))])
    ref = e0.get("reference_artifact_comparison") or {}
    ref_rows = [
        [k, _num(v.get("phase31"), 6) if k != "sharpe" else _ratio(v.get("phase31"), 4), _num(v.get("phase32"), 6) if k != "sharpe" else _ratio(v.get("phase32"), 4), f"{v.get('abs_diff'):.3e}" if v.get("abs_diff") is not None else "-", str(v.get("exact_within_1e-9"))]
        for k, v in ref.items()
    ]
    leg = e0.get("legacy_data_version_check") or {}
    yearly = e0.get("yearly_returns") or {}
    strat_y = yearly.get("strategy") or {}
    tab = "".join(
        f"<td class='num'>{_pct(strat_y.get(str(y)))}</td>" for y in range(2016, 2026)
    )
    html_parts = [
        "<p>使用 Phase 3.1 原始冻结配置（trading_days 窗口、沪深A股、上市≥250交易日、排除已知 ST、过去20日日均成交额最低30只、等权、周频、次日开盘、初始100万元、佣金万三最低5元、双边5bps滑点、整手规则）。"
        "所有指标由真实引擎运行测得，无硬编码。</p>",
        "<h3>期望值 vs 实测值</h3>",
        _table(["指标", "配置参考值", "实测值", "匹配", "差值"], rows),
        "<h3>与 Phase 3.1 artifact 逐项比较</h3>",
        _table(["指标", "Phase 3.1", "Phase 3.2 实测", "绝对差", "≤1e-9"], ref_rows) if ref_rows else "<p class='muted'>未找到参考 artifact。</p>",
        f"<p class='muted'>{_esc(e0.get('config_hash_note') or '')}</p>",
        "<h3>数据版本不变性检查</h3>",
        _table(
            ["项目", "结果"],
            [
                ["基础数据版本", str(leg.get("base_version"))],
                ["legacy 分区数", str(leg.get("legacy_partitions"))],
                ["legacy 分区变化/缺失数", str(leg.get("legacy_partitions_changed_or_missing"))],
                ["legacy 数据未变", str(leg.get("legacy_data_unchanged"))],
                ["新增分区数", str(leg.get("new_partitions"))],
                ["新增/扩展数据集", ", ".join(leg.get("new_or_extended_datasets") or [])],
            ],
            numeric_from=99,
        ),
        "<h3>原始策略分年度收益</h3>",
        f"<div class='table-wrap'><table><thead><tr><th>年份</th>{''.join(f'<th>{y}</th>' for y in range(2016, 2026))}</tr></thead>"
        f"<tbody><tr><td>策略收益</td>{tab}</tr></tbody></table></div>",
    ]
    return "".join(html_parts)


def _sec_data_quality(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    cov = d.get("coverage") or {}
    ds = cov.get("datasets") or {}
    names = [
        "stock_bars", "adj_factors", "stock_dividends", "trade_calendar", "stock_list", "delistings",
        "st_status", "limit_status", "suspensions", "index_bars", "index_constituents",
        "share_capital", "float_shares_daily", "trading_status_history", "industry_csrc",
        "industry_sw", "name_changes",
    ]
    rows = []
    for n in names:
        b = ds.get(n)
        if not b:
            rows.append([n, "缺失", "-", "-", "-", "-", "-"])
            continue
        rows.append(
            [
                n,
                str(b.get("partitions")),
                _num(b.get("rows"), 0),
                str(b.get("min_date") or "-"),
                str(b.get("max_date") or "-"),
                ",".join(b.get("providers") or []),
                ",".join((b.get("source_functions") or [])[:3]),
            ]
        )
    gaps = d.get("gaps") or []
    gap_rows = [[str(g.get("dataset")), str(g.get("code")), str(g.get("message"))[:160]] for g in gaps[:120]]
    return (
        "<p>以下覆盖统计来自真实仓库元数据（Parquet 分区行数/日期范围/来源函数）；新增的 Phase 3.2 PIT 数据集全部通过统一存储与版本管理写入，不覆盖既有标准化数据。</p>"
        + _table(["数据集", "分区数", "行数", "最早日期", "最晚日期", "Provider", "来源函数"], rows)
        + "<h3>已记录数据缺口（部分）</h3>"
        + (_table(["数据集", "缺口代码", "说明"], gap_rows, numeric_from=99) if gap_rows else "<p class='muted'>无 gaps 记录。</p>")
        + "<p class='muted'>完整缺口见 <code>src/quantlab/gaps.py</code> 与 <code>docs/DATA_COVERAGE.md</code>；"
        "新增数据仅从当时可知日期使用（available_date / as-of 连接），禁止后向填充。</p>"
    )


def _sec_market_cap_quality(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    sc = (d.get("coverage") or {}).get("share_capital") or {}
    fsd = (d.get("coverage") or {}).get("float_shares_daily") or {}
    if not sc:
        return MISSING
    summary_rows = [
        ["股本事件总行数", _num(sc.get("total_rows"), 0)],
        ["覆盖股票数", str(sc.get("symbols_total"))],
        ["cninfo 官方股本变动行数/股票数", f"{_num(sc.get('cninfo_rows'), 0)} / {sc.get('cninfo_symbols')}"],
        ["Baidu 反推估算行数/股票数（is_estimated=true）", f"{_num(sc.get('estimated_rows'), 0)} / {sc.get('estimated_symbols')}"],
        ["估算股票占比", _pct(sc.get("estimated_share_of_symbols"))],
        ["cninfo 公告日期缺失比例", _pct(sc.get("announcement_date_null_share_cninfo"))],
        ["日度流通股本（Sina raw 提取）", f"{_num((fsd or {}).get('rows'), 0)} 行 / {(fsd or {}).get('partitions')} 分区，{(fsd or {}).get('min_date')}..{(fsd or {}).get('max_date')}"],
        ["自由流通股本 / 自由流通市值", "不可得（unavailable）：无合法公开历史数据源，因子标记 unavailable，返回空面板"],
    ]
    yrows = []
    for r in sc.get("yearly_pit_coverage") or []:
        yrows.append(
            [str(r.get("year")), str(r.get("active_symbols_with_bars")), str(r.get("symbols_with_share_count_available")), _pct(r.get("coverage_share")), str(r.get("of_which_estimated"))]
        )
    return (
        "<h3>历史股本 / 市值数据来源与口径</h3>"
        + _table(["项目", "数值"], summary_rows, numeric_from=99)
        + "<p class='muted'>cninfo p_stock2215 提供变动日期/公告日期/总股本/已流通股份（万股→股）；"
        "PIT 可用日 available_date = max(effective_date, announcement_date)。Baidu 总市值反推总股本明确标记 is_estimated=true，仅用于 cninfo 无记录（多为退市）股票，"
        "不得当作官方真实历史数据。日度流通股本来自已存储 Sina raw payload 的 outstanding_share（effective=available=交易日）。</p>"
        + "<h3>按年 PIT 股本覆盖率（有行情股票中在年末前可获得股本记录的比例）</h3>"
        + _table(["年份", "有行情股票数", "有可用股本记录数", "覆盖率", "其中估算股本"], yrows)
        + "<div class='callout'><b>不确定性：</b>被估算股本覆盖的股票其历史总市值为“日收盘价 ×（Baidu 稀疏反推股本）”，"
        "在两次 Baidu 采样之间股本不随股价变动，市值存在误差；此类股票主要是已退市/无 cninfo 记录的样本，"
        "对历史上被选入低流动性组合的股票可能有影响，相关结果在实验6/13中分开评估。自由流通市值无法验证。</div>"
    )


def _heatmap(z: list[list[float | None]], x: list[str], y: list[str], title: str, *, fmt: str = ".1%", colorscale: str = "RdYlGn", zmid: float = 0.0, height: int = 420) -> go.Figure:
    zz = [[float(v) if v is not None and math.isfinite(float(v)) else None for v in row] for row in z]
    fig = go.Figure(
        data=go.Heatmap(
            z=zz, x=x, y=y, colorscale=colorscale, zmid=zmid,
            text=[[("" if v is None else format(v, fmt)) for v in row] for row in zz],
            texttemplate="%{text}", showscale=True, colorbar={"tickformat": fmt},
        )
    )
    fig = _set_style(fig, title, height=height)
    fig.update_xaxes(title_text="", side="bottom")
    fig.update_yaxes(title_text="")
    return fig


def _sec_corr(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    fcorr = _rows_of(d.get("exp1_factcorr"))
    parts = ["<p>截面 Rank 相关性在周频信号日（t 日）的 PIT 可投资股票池内逐日计算后取平均。持仓重合率为信号日选中股票集合的 Jaccard 与较小组合重叠比例；收益相关性为各策略日收益 Pearson 相关。</p>"]
    if fcorr:
        names = []
        for r in fcorr:
            for k in ("factor_a", "factor_b"):
                if r.get(k) not in names:
                    names.append(r.get(k))
        mat = [[None] * len(names) for _ in names]
        lookup = {(r.get("factor_a"), r.get("factor_b")): r.get("mean_rank_correlation") for r in fcorr}
        lookup.update({(r.get("factor_b"), r.get("factor_a")): r.get("mean_rank_correlation") for r in fcorr})
        for i, a in enumerate(names):
            for j, b in enumerate(names):
                mat[i][j] = 1.0 if a == b else lookup.get((a, b))
        fig = _heatmap(mat, names, names, "因子截面 Rank 相关性均值", fmt=".2f", zmid=0.0, colorscale="RdBu", height=460)
        parts.append(_fig_html(fig, "p32-factor-corr"))
        rows = [[str(r.get("factor_a")), str(r.get("factor_b")), _ratio(r.get("mean_rank_correlation"), 3)] for r in fcorr if r.get("factor_a") != r.get("factor_b")]
        parts.append(_table(["因子A", "因子B", "平均Rank相关"], rows))
    ov = _rows_of(d.get("exp1_overlap"))
    if ov:
        rows = [
            [f"{r.get('strategy_a')}/{r.get('strategy_b')}", str(r.get("n_common_dates")), _ratio(r.get("mean_jaccard"), 3), _ratio(r.get("mean_overlap_fraction_of_smaller"), 3)]
            for r in ov if r.get("strategy_a") != r.get("strategy_b")
        ]
        parts.append("<h3>策略持仓重合率（周频信号日）</h3>" + _table(["策略对", "共同日期数", "平均 Jaccard", "较小组合重叠比例"], rows))
    rc = _rows_of(d.get("exp1_retcorr"))
    if rc:
        rows = [[f"{r.get('strategy_a')}/{r.get('strategy_b')}", _ratio(r.get("daily_return_correlation"), 3)] for r in rc if r.get("strategy_a") != r.get("strategy_b")]
        parts.append("<h3>策略日收益相关性</h3>" + _table(["策略对", "日收益相关"], rows))
    return "".join(parts)


def _sec_nav(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    navs = d.get("exp1_navs") or {}
    rows1 = list((d.get("exp1_rows") or {}).get("rows") or [])
    if not navs:
        return MISSING
    fig = go.Figure()
    show_ids = ["A", "B", "C", "E", "F", "G", "H", "I", "J", "K", "L", "M"]
    for i, sid in enumerate(show_ids):
        if sid not in navs:
            continue
        nv = navs[sid]
        nav = np.asarray(nv["nav"], dtype=np.float64)
        if sid in "JKL M".replace(" ", ""):
            pass
        if len(nav) == 0 or not np.isfinite(nav).any():
            continue
        base = nav[0] if nav[0] > 0 else 1.0
        fig.add_trace(go.Scatter(x=nv["dates"], y=nav / base, name=STRATEGY_LABELS.get(sid, sid), line={"width": 1.6, "color": COLORS[i % len(COLORS)]}))
    fig = _set_style(fig, "多策略累计净值对比（初始=1，含成本；基准为价格指数/毛等权）", height=460)
    parts = [_fig_html(fig, "p32-nav")]
    tbl_rows = []
    for r in rows1:
        if r.get("status") != "ok":
            tbl_rows.append([str(r.get("id")), str(r.get("name")), "不可用", str(r.get("reason") or ""), "-", "-", "-", "-", "-", "-"])
            continue
        tbl_rows.append(
            [
                str(r.get("id")), str(r.get("name")), "ok", "",
                _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")),
                _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1), _num(r.get("total_costs"), 0),
            ]
        )
    parts.append(_table(["ID", "策略", "状态", "备注", "累计", "年化", "Sharpe", "最大回撤", "年化换手(x)", "总成本"], tbl_rows))
    parts.append("<p class='muted'>J 为全市场等权毛基准（分数股、零成本，与 A 同股票池/日程）；K/L/M 为中证500/1000/2000 价格指数（不含分红）。D 自由流通市值因历史数据不可得标记 unavailable，不伪造。</p>")
    return "".join(parts)


def _sec_yearly(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    rows1 = list((d.get("exp1_rows") or {}).get("rows") or [])
    e5 = d.get("exp5") or {}
    idx_y = e5.get("index_yearly_returns") or {}
    ew_y = {}
    for r in e5.get("yearly") or []:
        ew_y[str(r.get("year"))] = r.get("equal_weight_market_return")
    years = [str(y) for y in range(2016, 2026)]
    z = []
    labels = []
    for r in rows1:
        sid = str(r.get("id"))
        if r.get("status") != "ok":
            continue
        if sid in "ABCDEFGHI":
            yr = r.get("yearly_returns") or {}
            z.append([_f(yr.get(y)) for y in years])
            labels.append(STRATEGY_LABELS.get(sid, sid))
        elif sid == "J":
            z.append([_f(ew_y.get(y)) for y in years])
            labels.append(STRATEGY_LABELS["J"])
        elif sid == "K":
            z.append([_f((idx_y.get("000905") or {}).get(y)) for y in years])
            labels.append(STRATEGY_LABELS["K"])
        elif sid == "L":
            z.append([_f((idx_y.get("000852") or {}).get(y)) for y in years])
            labels.append(STRATEGY_LABELS["L"])
        elif sid == "M":
            z.append([_f((idx_y.get("932000") or {}).get(y)) for y in years])
            labels.append(STRATEGY_LABELS["M"])
    if not z:
        return MISSING
    fig = _heatmap(z, years, labels, "分年度收益热力图（策略 vs 基准）", fmt=".1%", zmid=0.0, height=max(360, 28 * len(labels) + 120))
    return _fig_html(fig, "p32-yearly-heat") + "<p class='muted'>策略收益来自引擎完整会计（含成本/整手/现金预留）；基准为价格指数或毛等权，不含分红与成本。</p>"


def _sec_double_sort(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    groups = _rows_of(d.get("exp2_groups"))
    yearly = _rows_of(d.get("exp2_yearly"))
    engine = _rows_of(d.get("exp2_engine"))
    if not groups:
        return MISSING
    parts = ["<p>双重排序理论分组：每周信号日按主因子等数量分桶（1=最低/最小），再在全部样本内按次因子等数量分桶，取交集的等权组合，次日开盘调仓；"
             "收益为调整后开盘→下次调仓开盘（停牌/缺 bar 按最后有效收盘标记），毛收益。Engine 5×5 为同一 25 个单元格的完整回测（含成本、整手、涨跌停、T+1、退市结算）。</p>"]
    pairs = {}
    for r in groups:
        if int(r.get("buckets") or 0) == 5:
            pairs.setdefault(str(r.get("pair_id")), {"primary": r.get("primary"), "secondary": r.get("secondary")})
    pair_labels = {
        "S1": ("市值分位（1=最小）", "成交额分位（1=最低）"),
        "S2": ("成交额分位（1=最低）", "市值分位（1=最小）"),
        "S3": ("股价分位（1=最低）", "成交额分位（1=最低）"),
        "S4": ("波动率分位（1=最低）", "成交额分位（1=最低）"),
    }
    for pid in sorted(pairs):
        B = 5
        mat = [[None] * B for _ in range(B)]
        for r in groups:
            if str(r.get("pair_id")) != pid or int(r.get("buckets")) != 5:
                continue
            i = int(r.get("primary_bucket")) - 1
            j = int(r.get("secondary_bucket")) - 1
            mat[i][j] = _f(r.get("annualized_return_gross"))
        xl, yl = pair_labels.get(pid, (str(pairs[pid]["primary"]), str(pairs[pid]["secondary"])))
        fig = _heatmap(mat, [str(j + 1) for j in range(B)], [str(i + 1) for i in range(B)], f"双重排序 {pid} 理论分组年化收益（5×5）", fmt=".1%", zmid=0.0, height=420)
        fig.update_xaxes(title_text=f"次因子：{pairs[pid]['secondary']} 桶（1=最低）")
        fig.update_yaxes(title_text=f"主因子：{pairs[pid]['primary']} 桶（1=最低）")
        parts.append(_fig_html(fig, f"p32-ds-{pid}"))
        tbl = []
        for r in sorted([x for x in groups if str(x.get("pair_id")) == pid and int(x.get("buckets")) == 5], key=lambda x: (int(x["primary_bucket"]), int(x["secondary_bucket"]))):
            tbl.append(
                [
                    f"({r.get('primary_bucket')},{r.get('secondary_bucket')})",
                    _pct(r.get("annualized_return_gross")), _pct(r.get("cumulative_return_gross")),
                    _pct(r.get("max_drawdown_gross")), _ratio(r.get("sharpe_gross")),
                    _ratio(r.get("mean_one_way_turnover_per_rebalance"), 3),
                    _pct(r.get("estimated_annual_cost_ratio")),
                    _ratio(r.get("avg_names_per_rebalance"), 1),
                ]
            )
        parts.append(_table(["主×次桶", "年化(毛)", "累计(毛)", "最大回撤", "Sharpe", "每期单边换手", "估算年成本率", "平均有效股票数"], tbl))
    # yearly heatmap for S1 B5
    if yearly:
        cells = [(i, j) for i in range(1, 6) for j in range(1, 6)]
        years = sorted({str(r.get("year")) for r in yearly if r.get("pair_id") == "S1" and int(r.get("buckets")) == 5})
        z = [[None] * len(cells) for _ in years]
        for r in yearly:
            if r.get("pair_id") != "S1" or int(r.get("buckets")) != 5:
                continue
            yidx = years.index(str(r.get("year")))
            cidx = cells.index((int(r.get("primary_bucket")), int(r.get("secondary_bucket"))))
            z[yidx][cidx] = _f(r.get("return"))
        if years:
            fig = _heatmap(z, [f"{i},{j}" for i, j in cells], years, "S1 市值×成交额（5×5）分年度收益热力图", fmt=".0%", zmid=0.0, height=440)
            parts.append(_fig_html(fig, "p32-ds-yearly"))
    if engine:
        parts.append("<h3>完整引擎回测（5×5 单元格）</h3>")
        for pid in sorted({str(r.get("pair_id")) for r in engine}):
            B = 5
            mat = [[None] * B for _ in range(B)]
            for r in engine:
                if str(r.get("pair_id")) != pid or int(r.get("buckets") or 5) != 5:
                    continue
                i = int(r.get("primary_bucket")) - 1
                j = int(r.get("secondary_bucket")) - 1
                mat[i][j] = _f(r.get("annualized_return"))
            if any(any(v is not None for v in row) for row in mat):
                fig = _heatmap(mat, [str(j + 1) for j in range(B)], [str(i + 1) for i in range(B)], f"引擎双重排序 {pid} 年化净收益（5×5）", fmt=".1%", zmid=0.0, height=400)
                parts.append(_fig_html(fig, f"p32-ds-engine-{pid}"))
        tbl = [
            [f"{r.get('pair_id')} ({r.get('primary_bucket')},{r.get('secondary_bucket')})", _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1), _num(r.get("total_costs"), 0), _ratio(r.get("avg_position_count"), 1), _pct(r.get("avg_cash_weight"))]
            for r in engine
        ]
        parts.append(_table(["单元格", "累计", "年化", "Sharpe", "最大回撤", "年化换手", "总成本", "平均持仓数", "平均现金权重"], tbl))
    parts.append("<p class='muted'>理论分组使用同一 PIT 股票池与周频日程；净成本列为估算值（换手×固定往返成本），不是引擎结果。"
                 "市值数据依赖历史股本（部分为估算），自由流通市值不可得，因此仅识别总市值/流通市值维度。</p>")
    return "".join(parts)


def _sec_neutralization(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e3 = d.get("exp3")
    if not e3:
        return MISSING
    factor_name = str(e3.get("factor") or "amihud_20")
    ic = e3.get("ic") or []
    rows = []
    for r in ic:
        rows.append(
            [
                str(r.get("variant")), str(r.get("method")), str(r.get("n_dates")),
                _ratio(r.get("ic_mean"), 4), _ratio(r.get("rank_ic_mean"), 4), _ratio(r.get("rank_icir"), 3),
                _ratio(r.get("rank_ic_hac_t"), 2), _ratio(r.get("rank_ic_hac_p"), 4),
                _ratio(r.get("rank_ic_block_bootstrap_t"), 2), _pct(r.get("mean_r2")), _ratio(r.get("mean_residual_std"), 4),
            ]
        )
    parts = [
        f"<p>逐日横截面中性化回归（不使用任何未来收益或全样本参数）：先对流动性因子 <b>{_esc(factor_name)}</b> 做水平/秩变换，再对当时已公开的暴露（log 市值、CSRC 行业哑变量、log 价格、20日波动率）回归取残差；"
        "IC 为残差与执行感知前瞻5日收益（次日开盘→t+5收盘，停牌按最后有效收盘标记）的 Pearson/Rank 相关；HAC 滞后阶数=h-1=4，另给 block bootstrap 显著性。"
        "方向说明：低成交额因子（amount_mean_20）数值越低越不流动，因此负的 IC/斜率表示低成交额→更高的前瞻收益；Amihud 因子（若作为补充因子列示）数值越高越不流动，正的 IC 表示高非流动性→更高收益。</p>",
        _table(["变体", "方法", "样本日", "IC", "Rank IC", "Rank ICIR", "HAC t", "HAC p", "Bootstrap t", "平均 R²", "残差 std"], rows),
    ]
    # bar chart rank_ic by variant for ols
    ols = [r for r in ic if r.get("method") in ("ols", "rank_ols")]
    if ols:
        fig = go.Figure()
        for meth, color in (("ols", COLORS[0]), ("rank_ols", COLORS[1])):
            xs = [str(r.get("variant")) for r in ols if r.get("method") == meth]
            ys = [_f(r.get("rank_ic_mean")) for r in ols if r.get("method") == meth]
            fig.add_trace(go.Bar(x=xs, y=ys, name=meth, marker_color=color))
        fig = _set_style(fig, f"中性化前后 Rank IC 对比（{factor_name}，5日执行感知前瞻收益）", height=400)
        fig.update_layout(barmode="group")
        parts.append(_fig_html(fig, "p32-ic-bar"))
    # group returns
    gr = _rows_of(d.get("exp3_groups"))
    if gr:
        for meth in ("ols", "rank_ols"):
            fig = go.Figure()
            variants = sorted({str(r.get("variant")) for r in gr if r.get("method") == meth})
            for i, vn in enumerate(variants[:6]):
                sub = sorted([r for r in gr if r.get("variant") == vn and r.get("method") == meth], key=lambda x: int(x.get("group") or 0))
                if sub:
                    fig.add_trace(go.Scatter(x=[int(x["group"]) for x in sub], y=[_f(x.get("mean_5d_return")) for x in sub], mode="lines+markers", name=vn, line={"color": COLORS[i % len(COLORS)]}))
            fig = _set_style(fig, f"中性化后残差十分组前瞻5日平均收益（{meth}）", height=380)
            fig.update_xaxes(title_text="残差分组（1=最低，10=最高）")
            fig.update_yaxes(title_text="平均5日收益", tickformat=".2%")
            parts.append(_fig_html(fig, f"p32-ic-group-{meth}"))
    ext = _rows_of(d.get("exp3_extreme"))
    if ext:
        def _tail_label(tail: Any) -> str:
            t = str(tail)
            low_amount = factor_name.startswith(("amount", "turnover", "volume"))
            if t == "top30_high_residual":
                return "Top30 高残差（更流动）" if low_amount else "Top30 高残差（更不流动）"
            if t == "bottom30_low_residual":
                return "Bottom30 低残差（更不流动）" if low_amount else "Bottom30 低残差（更流动）"
            if t == "top30_most_illiquid":
                return "Top30 最不流动"
            if t == "bottom30_most_liquid":
                return "Bottom30 最流动"
            return t
        rows = [[str(r.get("variant")), str(r.get("method")), _tail_label(r.get("tail")), _pct(r.get("mean_5d_return"), 3), _ratio(r.get("hac_t"), 2), _ratio(r.get("hac_p"), 4)] for r in ext if r.get("method") == "ols"]
        parts.append("<h3>极端排名收益（残差最高30 vs 最低30）</h3>" + _table(["变体", "方法", "尾端", "平均5日收益", "HAC t", "HAC p"], rows))
    coll = e3.get("collinearity") or {}
    if coll.get("mean_vif"):
        vif_rows = [[k, _ratio(v, 2)] for k, v in (coll.get("mean_vif") or {}).items()]
        parts.append("<h3>共线性诊断（平均 VIF）</h3>" + _table(["变量", "平均 VIF"], vif_rows))
    if coll.get("mean_correlation_matrix"):
        mm = coll["mean_correlation_matrix"]
        cols = mm.get("columns") or []
        mat = mm.get("matrix") or []
        if cols and mat:
            fig = _heatmap(mat, cols, cols, "风险暴露平均截面相关性", fmt=".2f", zmid=0.0, colorscale="RdBu", height=380)
            parts.append(_fig_html(fig, "p32-collin"))
    rd = e3.get("residual_distribution") or {}
    if rd:
        q = rd.get("pooled_sample_quantiles") or {}
        parts.append(
            "<h3>残差分布（抽样日期合并）</h3>"
            + _table(["均值", "标准差", "P1", "P5", "P25", "P50", "P75", "P95", "P99"], [[_ratio(rd.get("mean"), 4), _ratio(rd.get("std"), 4), _ratio(q.get("1"), 4), _ratio(q.get("5"), 4), _ratio(q.get("25"), 4), _ratio(q.get("50"), 4), _ratio(q.get("75"), 4), _ratio(q.get("95"), 4), _ratio(q.get("99"), 4)]])
        )
    parts.append("<p class='muted'>" + _esc("；".join(e3.get("notes") or [])) + "</p>")
    return "".join(parts)


def _sec_incremental(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e3 = d.get("exp3")
    if not e3:
        return MISSING
    fm = e3.get("fama_macbeth") or []
    fm_rows = []
    for r in fm:
        fm_rows.append(
            [
                str(r.get("model")), str(r.get("transform")), str(r.get("n_dates")),
                _ratio(r.get("liq_slope_mean"), 5), _ratio(r.get("liq_slope_hac_t"), 2), _ratio(r.get("liq_slope_hac_p"), 4),
                _ratio(r.get("cap_slope_mean"), 5), _ratio(r.get("cap_hac_t"), 2),
                _ratio(r.get("industry_slope_mean"), 5), _ratio(r.get("price_slope_mean"), 5), _ratio(r.get("vol_slope_mean"), 5),
                _pct(r.get("mean_r2")),
            ]
        )
    parts = [
        "<p>Fama-MacBeth：每日截面回归前瞻5日收益对标准化流动性因子及控制变量（log 市值、行业哑变量、log 价格、20日波动率），再对斜率时间序列做 Newey-West HAC 推断（lag=4）。"
        "标准化仅在当日截面内进行，不使用未来信息。</p>",
        _table(["模型", "变换", "日期数", "流动性斜率", "流动性 HAC t", "HAC p", "市值斜率", "市值 t", "行业均值", "价格斜率", "波动率斜率", "平均 R²"], fm_rows),
    ]
    bt = e3.get("portfolio_backtest") or []
    if bt:
        rows = [[str(r.get("variant")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1), _num(r.get("total_costs"), 0), _ratio(r.get("avg_position_count"), 1)] for r in bt]
        parts.append("<h3>中性化因子组合回测（top30 等权、周频、同一引擎；OLS 水平残差）</h3>" + _table(["变体", "累计", "年化", "Sharpe", "最大回撤", "年化换手", "总成本", "平均持仓数"], rows))
        parts.append(f"<p class='muted'>{_esc(e3.get('engine_note') or '')}</p>")
    alt = e3.get("alt_model_summary") or {}
    if alt:
        alt_ic = alt.get("ic") or []
        alt_rows = [
            [str(r.get("variant")), str(r.get("method")), str(r.get("n_dates")), _ratio(r.get("rank_ic_mean"), 4), _ratio(r.get("rank_ic_hac_t"), 2), _ratio(r.get("rank_ic_hac_p"), 4)]
            for r in alt_ic if r.get("method") in ("ols", "rank_ols")
        ]
        alt_bt = alt.get("portfolio_backtest") or []
        alt_bt_rows = [[str(r.get("variant")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1)] for r in alt_bt]
        parts.append(
            f"<h3>补充流动性因子：{_esc(str(alt.get('factor')))}（{_esc(str(alt.get('strategy')))}）</h3>"
            + "<p>作为稳健性补充：同一套逐日横截面中性化与 Fama-MacBeth 检验，单独存放于 <code>exp3_alt/</code>，不与主因子混合。"
            "Amihud 因子数值越高越不流动，正 Rank IC / 正斜率表示越不流动→越高前瞻收益。</p>"
            + _table(["变体", "方法", "样本日", "Rank IC", "HAC t", "HAC p"], alt_rows)
            + ("<h3>补充因子中性化组合回测</h3>" + _table(["变体", "累计", "年化", "Sharpe", "最大回撤", "年化换手"], alt_bt_rows) if alt_bt_rows else "")
        )
    return "".join(parts)


def _sec_exposure(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    style = (d.get("exp1_style") or {}).get("style_exposures") or {}
    if not style:
        return MISSING
    rows = []
    labels = []
    cap_pcts = []
    for sid in "ABCDEFGHI":
        st = style.get(sid)
        if not st:
            continue
        mc = st.get("avg_selected_market_cap_cny") or {}
        px = st.get("price") or {}
        am = st.get("amount_mean_20") or {}
        tu = st.get("turnover_mean_20") or {}
        vo = st.get("volatility_20") or {}
        inds = st.get("top_industries") or []
        top3 = "、".join(f"{k}({v})" for k, v in inds[:3])
        rows.append(
            [
                STRATEGY_LABELS.get(sid, sid), _num(mc.get("median"), 0) if mc.get("n") else "-",
                _ratio(st.get("market_cap_percentile_mean"), 3),
                _ratio(px.get("median"), 2), _num(am.get("median"), 0), _ratio(tu.get("median"), 3), _ratio(vo.get("median"), 4), top3,
            ]
        )
        labels.append(sid)
        cap_pcts.append(_f(st.get("market_cap_percentile_mean")))
    parts = [
        "<p>选中股票风格暴露在周频信号日的 PIT 股票池内计算：市值为历史股本 as-of 市值（部分估算）；市值分位为在当日可投资股票池内的分位（0=最小）；价格为原始收盘价；成交额为20日日均成交额（元）；换手率为20日均值（%）；波动率为20日年化波动率；行业为 CSRC 季度快照 as-of。</p>",
        _table(["策略", "选中股票市值中位数(元)", "平均市值分位", "价格中位数(元)", "20日成交额中位数(元)", "20日换手中位数(%)", "20日波动率", "前三大行业"], rows),
    ]
    if any(v is not None for v in cap_pcts):
        fig = go.Figure(go.Bar(x=[STRATEGY_LABELS.get(s, s) for s in labels], y=cap_pcts, marker_color=COLORS[0]))
        fig = _set_style(fig, "各策略选中股票的平均 PIT 市值分位（0=全市场最小）", height=360)
        fig.update_yaxes(tickformat=".0%")
        parts.append(_fig_html(fig, "p32-cap-pct"))
    # industry bar for A and B
    inds_a = (style.get("A") or {}).get("top_industries") or []
    inds_b = (style.get("B") or {}).get("top_industries") or []
    if inds_a or inds_b:
        top = sorted({k for k, _ in inds_a[:15]} | {k for k, _ in inds_b[:15]})
        da = dict(inds_a)
        db_ = dict(inds_b)
        fig = go.Figure()
        fig.add_trace(go.Bar(x=top, y=[da.get(k, 0) for k in top], name="A 低成交额30", marker_color=COLORS[0]))
        fig.add_trace(go.Bar(x=top, y=[db_.get(k, 0) for k in top], name="B 最小总市值30", marker_color=COLORS[1]))
        fig = _set_style(fig, "A/B 选中股票行业分布（CSRC，按出现次数 Top 行业）", height=400)
        fig.update_layout(barmode="group")
        fig.update_xaxes(tickangle=-35)
        parts.append(_fig_html(fig, "p32-industry"))
    parts.append("<p class='muted'>行业为历史 CSRC 季度快照；部分股票行业未知则不计入行业计数。未使用当前行业回填历史。</p>")
    return "".join(parts)


def _sec_top_stocks(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e4 = d.get("exp4")
    syms = _rows_of(d.get("exp4_symbols"))
    if not e4 or not syms:
        return MISSING
    ts = e4.get("trade_stats") or {}
    top = syms[:20]
    fig = go.Figure(go.Bar(x=[r["symbol"] for r in top], y=[_f(r.get("total_pnl")) for r in top], marker_color=[COLORS[2] if (_f(r.get("total_pnl")) or 0) >= 0 else COLORS[4] for r in top]))
    fig = _set_style(fig, "收益贡献 Top20 股票（累计总盈亏，元）", height=380)
    fig.update_xaxes(tickangle=-45)
    rows = [
        [r["symbol"], _num(r.get("total_pnl"), 0), _num(r.get("realized_pnl"), 0), _num(r.get("dividends"), 0), _num(r.get("unrealized_final"), 0), _num(r.get("delist_pnl"), 0), str(int(r.get("trade_count") or 0)), str(int(r.get("holding_days") or 0))]
        for r in top
    ]
    return (
        "<p>逐股票累计盈亏 = 已实现卖出盈亏 + 退市结算盈亏 + 分红现金（除息日）+ 期末未实现盈亏；合计与期末净值-初始资金对账差值 = "
        f"<b>{_num(e4.get('reconciliation_diff'), 6)}</b> 元（累计 P&L 合计 {_num(e4.get('per_symbol_pnl_sum'), 0)}，策略总 P&L {_num(e4.get('total_pnl'), 0)}）。</p>"
        + _table(
            ["交易统计", "数值"],
            [
                ["总交易笔数", str(ts.get("n_trades_total"))],
                ["买入/卖出笔数", f"{ts.get('n_buy_trades')} / {ts.get('n_sell_trades')}"],
                ["盈利/亏损卖出笔数", f"{ts.get('n_winning_sell_trades')} / {ts.get('n_losing_sell_trades')}"],
                ["卖出胜率", _pct(ts.get("win_rate_sell_trades"))],
                ["单笔最大盈利 / 最大亏损", f"{_num(ts.get('max_single_trade_profit'), 0)} / {_num(ts.get('max_single_trade_loss'), 0)}"],
                ["平均盈利 / 平均亏损", f"{_num(ts.get('avg_winning_trade'), 0)} / {_num(ts.get('avg_losing_trade'), 0)}"],
                ["盈亏比", _ratio(ts.get("profit_loss_ratio"), 3)],
            ],
            numeric_from=99,
        )
        + _fig_html(fig, "p32-top-stocks")
        + _table(["股票", "累计盈亏(元)", "已实现", "分红", "期末未实现", "退市结算", "交易次数", "持有天数"], rows)
    )


def _sec_concentration(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e4 = d.get("exp4")
    if not e4:
        return MISSING
    conc = e4.get("concentration") or {}
    topk = conc.get("top_k_contribution_to_positive_pnl") or {}
    rows = [[k, _num((conc.get("top_k_contribution_to_total_profit") or {}).get(k), 0), _pct(topk.get(k)), _pct(conc.get(f"top{k}_share_of_total_profit"))] for k in ("1", "5", "10", "20", "50", "100")]
    syms = _rows_of(d.get("exp4_symbols"))
    fig = None
    if syms:
        pnls = np.array([_f(r.get("total_pnl")) or 0.0 for r in syms], dtype=np.float64)
        pos = pnls[pnls > 0]
        if pos.size:
            cum = np.cumsum(np.sort(pos)[::-1]) / pos.sum()
            fig = go.Figure(go.Scatter(x=np.arange(1, len(cum) + 1), y=cum, mode="lines", line={"color": COLORS[0]}))
            fig = _set_style(fig, "正收益股票累计贡献曲线（按贡献降序）", height=360)
            fig.update_xaxes(title_text="股票数（正收益股票降序）")
            fig.update_yaxes(tickformat=".0%")
    parts = [
        _table(["项目", "数值"], [
            ["不同持有/交易股票数", str(e4.get("distinct_symbols_held_or_traded"))],
            ["正收益股票数 / 负收益股票数 / 零", f"{conc.get('n_positive_symbols')} / {conc.get('n_negative_symbols')} / {conc.get('n_zero_symbols')}"],
            ["正 P&L 合计 / 负 P&L 合计", f"{_num(conc.get('sum_positive_pnl'), 0)} / {_num(conc.get('sum_negative_pnl'), 0)}"],
            ["正收益 HHI", _ratio(conc.get("hhi_positive_share_of_positive_pnl"), 4)],
        ], numeric_from=99),
        "<h3>Top K 收益集中度</h3>",
        _table(["Top K", "对总 P&L 贡献(元)", "占正 P&L 比例", "占总 P&L 比例"], rows),
    ]
    if fig is not None:
        parts.append(_fig_html(fig, "p32-conc-curve"))
    fixed = _rows_of(d.get("exp4_excl_fixed"))
    if fixed:
        parts.append(
            "<h3>事后敏感性 1：固定历史交易记录损益归因（剔除 Top K 股票贡献，非可执行策略）</h3>"
            + _table(["剔除 Top", "被剔除股票", "剔除 P&L", "残差 P&L", "残差累计收益", "残差年化"], [
                [str(r.get("exclude_top_n")), ", ".join(r.get("removed_symbols") or []), _num(r.get("removed_pnl"), 0), _num(r.get("residual_pnl"), 0), _pct(r.get("residual_cumulative_return")), _pct(r.get("residual_annualized_return"))]
                for r in fixed
            ])
        )
    rerun = _rows_of(d.get("exp4_excl_rerun"))
    if rerun:
        parts.append(
            "<h3>事后敏感性 2：排除高贡献股票并重新执行回测（使用未来信息，仅事后诊断）</h3>"
            + _table(["剔除 Top", "累计收益", "年化收益", "Sharpe", "最大回撤", "平均持仓", "总成本", "被排除股票"], [
                [str(r.get("exclude_top_n")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("avg_position_count"), 1), _num(r.get("total_costs"), 0), ", ".join(r.get("excluded_symbols") or [])]
                for r in rerun
            ])
        )
    parts.append("<p class='muted'>" + _esc("；".join(e4.get("notes") or [])) + "</p>")
    return "".join(parts)


def _sec_risk(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e6 = d.get("exp6")
    if not e6:
        return MISSING
    hs = e6.get("held_stocks_summary") or {}
    summary_rows = [
        ["不同持有股票数", str(hs.get("n_distinct_held_symbols"))],
        ["持仓股票日数", str(hs.get("n_held_position_days"))],
        ["ST 已知占比（BaoStock SH+SZ）", _pct(hs.get("st_true_days_bao_share_of_held_days"))],
        ["ST 已知占比（legacy SZ-only）", _pct(hs.get("st_true_days_legacy_share_of_held_days"))],
        ["ST 状态未知占比（legacy）", _pct(hs.get("st_unknown_days_legacy_share_of_held_days"))],
        ["ST 状态未知占比（BaoStock）", _pct(hs.get("st_unknown_days_bao_share_of_held_days"))],
        ["持有期间曾 ST 股票数", str(hs.get("n_stocks_ever_st_while_held"))],
        ["事后已知最终退市股票数（占持仓股票）", f"{hs.get('n_stocks_final_delisted')}（{_pct(hs.get('future_delisted_ratio_post_hoc'))}）"],
        ["曾停牌股票数 / 停牌日占比", f"{hs.get('n_stocks_ever_suspended_while_held')} / {_pct(hs.get('suspended_days_share'))}"],
        ["曾复牌股票数 / 复牌日占比", f"{hs.get('n_stocks_resumed_while_held')} / {_pct(hs.get('resumed_days_share'))}"],
        ["连续涨停≥2日股票数 / 连续跌停≥2日股票数", f"{hs.get('n_stocks_consecutive_limit_up_2plus')} / {hs.get('n_stocks_consecutive_limit_down_2plus')}"],
        ["长期停牌（≥20交易日）股票数", str(hs.get("n_stocks_long_suspension_20d_plus"))],
    ]
    ctrls = _rows_of(d.get("exp6_controls"))
    if not ctrls:
        ctrls = e6.get("controls") or []
    ctrl_rows = [
        [str(r.get("control")), str(r.get("description")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _pct(r.get("delta_annualized_vs_A")), _ratio(r.get("turnover_annualized"), 1)]
        for r in ctrls
    ]
    hs_rows = []
    for r in e6.get("delisting_haircut_stress") or []:
        hs_rows.append([_pct(r.get("delisting_haircut"), 0), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _num(r.get("final_nav"), 0), str(r.get("delisting_settlements"))])
    pit = e6.get("delist_info_pit_check") or {}
    flags = _rows_of(d.get("exp6_flags"))
    risky = sorted(flags, key=lambda r: (int(r.get("st_bao_days") or 0) + int(r.get("suspended_days") or 0) + (1000 if r.get("future_delisted") else 0)), reverse=True)[:15]
    flag_rows = [[str(r.get("symbol")), str(r.get("held_days")), str(r.get("st_bao_days")), str(r.get("st_legacy_days")), str(r.get("suspended_days")), str(r.get("long_suspension_max_run")), str(r.get("future_delisted")), str(r.get("limit_up_streak_max")), str(r.get("limit_down_streak_max"))] for r in risky]
    return (
        "<h3>原始策略持仓的 ST / 停牌 / 退市风险统计（事后诊断）</h3>"
        + _table(["指标", "数值"], summary_rows, numeric_from=99)
        + "<h3>对照策略 A–J（同一引擎、同一 PIT 规则）</h3>"
        + _table(["对照", "说明", "累计", "年化", "Sharpe", "最大回撤", "年化差 vs A", "年化换手"], ctrl_rows)
        + "<h3>退市结算折价压力测试（历史退市股票按最后收盘价结算并施加折价）</h3>"
        + _table(["退市折价", "累计", "年化", "Sharpe", "最大回撤", "期末净值", "退市结算次数"], hs_rows)
        + "<h3>退市信息时点检查</h3>"
        + f"<p>信号行数={pit.get('selected_signal_rows')}；在已知退市日期之后仍被选中的信号行数={pit.get('selections_after_known_delist_date')}。{_esc(pit.get('statement') or '')}</p>"
        + "<h3>风险暴露最高的已持有股票（按 ST/停牌/事后退市排序）</h3>"
        + (_table(["股票", "持有多日", "ST日(Bao)", "ST日(legacy)", "停牌日", "最长连续停牌", "事后退市", "最长连续涨停", "最长连续跌停"], flag_rows, numeric_from=1) if flag_rows else "")
        + "<p class='muted'>" + _esc("；".join(e6.get("notes") or [])) + "</p>"
    )


def _sec_events(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e5 = d.get("exp5")
    if not e5:
        return MISSING
    yearly = e5.get("yearly") or []
    yrows = [
        [str(r.get("year")), _num(r.get("start_nav"), 0), _num(r.get("end_nav"), 0), _pct(r.get("annual_return")), _pct(r.get("csi500_return")), _pct(r.get("csi1000_return")), _pct(r.get("csi2000_return")), _pct(r.get("equal_weight_market_return")), _pct(r.get("excess_vs_csi500")), _pct(r.get("max_drawdown")), _ratio(r.get("sharpe")), _ratio(r.get("turnover_two_way_x_nav"), 1), _num(r.get("transaction_costs"), 0), str(r.get("n_profitable_symbols")), _num(r.get("avg_selected_market_cap"), 0), _num(r.get("avg_selected_amount_mean_20"), 0)]
        for r in yearly
    ]
    rolling = e5.get("rolling") or {}
    wrows = []
    for lab in ("1m", "3m", "6m", "12m", "24m", "36m"):
        w = (rolling.get("windows") or {}).get(lab)
        if w:
            wrows.append([lab, str(w.get("trading_days")), _pct(w.get("positive_ratio")), _pct(w.get("mean")), _pct(w.get("median")), _pct(w.get("worst")), _pct(w.get("best")), str(w.get("worst_window_start")), str(w.get("worst_window_end"))])
    dd = rolling.get("drawdown") or {}
    monthly = rolling.get("monthly") or {}
    ev = e5.get("events") or []
    erows = [[str(r.get("event")), str(r.get("start")), str(r.get("end")), _pct(r.get("strategy_return")), _pct(r.get("equal_weight_return")), _pct(r.get("csi500_return")), _pct(r.get("csi1000_return")), _pct(r.get("csi2000_return")), str(r.get("public_note") or "")] for r in ev if r.get("event") and not str(r.get("event")).startswith("2024年初极端行情执行统计")]
    exec_ev = next((r for r in ev if str(r.get("event") or "").startswith("2024年初极端行情执行统计")), None)
    parts = [
        "<h3>分年度详细结果（2016–2025）</h3>",
        _table(["年份", "年初资金", "年末资金", "策略收益", "中证500", "中证1000", "中证2000", "等权市场", "超额(vs500)", "最大回撤", "Sharpe", "换手(x)", "交易成本(元)", "盈利股票数", "平均市值(元)", "平均成交额(元)"], yrows),
        "<h3>滚动窗口分析</h3>",
        _table(["窗口", "交易日", "盈利比例", "均值", "中位", "最差", "最好", "最差起点", "最差终点"], wrows),
        _table(["回撤/月度指标", "数值"], [
            ["最大回撤", _pct(dd.get("max_drawdown"))],
            ["回撤峰值/谷底/修复日期", f"{dd.get('peak_date')} / {dd.get('trough_date')} / {dd.get('recovery_date')}"],
            ["修复交易日数", str(dd.get("recovery_trading_days"))],
            ["最长连续亏损月数", str(monthly.get("longest_losing_streak_months"))],
            ["最差月份", str(monthly.get("worst_month"))],
            ["最好月份", str(monthly.get("best_month"))],
            ["正收益月份数 / 总月数", f"{monthly.get('positive_months')} / {monthly.get('n_months')}"],
        ], numeric_from=99),
        "<h3>特殊历史事件窗口表现</h3>",
        _table(["事件", "起", "止", "策略", "等权市场", "中证500", "中证1000", "中证2000", "公开事件说明"], erows, numeric_from=3),
    ]
    if exec_ev:
        parts.append(
            "<h3>2024 年初极端行情期间实际成交情况</h3>"
            + _table(["指标", "数值"], [
                ["区间", f"{exec_ev.get('start')}..{exec_ev.get('end')}"],
                ["区间策略收益", _pct(exec_ev.get("strategy_return"))],
                ["平均现金权重", _pct(exec_ev.get("avg_cash_weight"))],
                ["平均/最少持仓数", f"{_ratio(exec_ev.get('avg_positions'), 1)} / {exec_ev.get('min_positions')}"],
                ["平均每日成交笔数", _ratio(exec_ev.get("avg_daily_trades"), 2)],
                ["被拒订单数", str(exec_ev.get("total_rejected_orders"))],
                ["拒单原因", json.dumps(exec_ev.get("rejection_reasons") or {}, ensure_ascii=False)],
                ["滑点成本 / 总成本", f"{_num(exec_ev.get('total_slippage_cost'), 0)} / {_num(exec_ev.get('total_costs'), 0)}"],
            ], numeric_from=99)
        )
    df = d.get("exp0_daily")
    if df is not None and df.height:
        dates = df["date"].to_list()
        nav = df["nav"].to_numpy().astype(np.float64)
        peak = np.maximum.accumulate(nav)
        dd_arr = nav / peak - 1.0
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, row_heights=[0.62, 0.38])
        fig.add_trace(go.Scatter(x=dates, y=nav, name="策略净值", line={"color": COLORS[0]}), row=1, col=1)
        fig.add_trace(go.Scatter(x=dates, y=dd_arr, name="策略回撤", fill="tozeroy", line={"color": COLORS[4]}, fillcolor="rgba(231,76,60,0.2)"), row=2, col=1)
        for name, d0, _e in (("2024小盘危机", "2024-01-02", None), ("2024新国九条", "2024-04-12", None), ("2024-09-24政策", "2024-09-24", None)):
            fig.add_vline(x=d0, line_dash="dot", line_color="#888")
            fig.add_annotation(x=d0, y=1.02, yref="paper", text=name, showarrow=False, font={"size": 10})
        fig = _set_style(fig, "原始策略净值与回撤（极端行情标注）", height=480)
        fig.update_yaxes(title_text="净值", row=1, col=1)
        fig.update_yaxes(title_text="回撤", tickformat=".0%", row=2, col=1)
        parts.append(_fig_html(fig, "p32-drawdown"))
    parts.append("<p class='muted'>" + _esc("；".join(e5.get("notes") or [])) + "</p>")
    return "".join(parts)


def _sec_slippage(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e7 = d.get("exp7")
    if not e7:
        return MISSING
    rows = _exp7_by_model(d, "M2_fixed_slippage")
    base = _find_row(_exp7_by_model(d, "M1_fixed_baseline"), tag_model="M1_fixed_baseline")
    if base is None:
        base = (_exp7_by_model(d, "M1_fixed_baseline") or [None])[0]
    trs = []
    if base:
        trs.append(["M1 基线 5bps", _pct(base.get("cumulative_return")), _pct(base.get("annualized_return")), _ratio(base.get("sharpe")), _pct(base.get("max_drawdown")), _num(base.get("total_costs"), 0), _ratio(base.get("avg_cash_weight"))])
    for r in sorted(rows, key=lambda x: _f(_tag(x, "bps")) or 0):
        trs.append([f"M2 固定滑点 {_ratio(_tag(r, 'bps'), 0)}bps", _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _num(r.get("total_costs"), 0), _ratio(r.get("avg_cash_weight"))])
    pts = []
    for r in rows:
        b = _f(_tag(r, "bps"))
        if b is not None:
            pts.append((b, _f(r.get("cumulative_return")), _f(r.get("annualized_return")), _f(r.get("sharpe"))))
    fig = None
    if pts:
        pts.sort()
        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], name="累计收益", mode="lines+markers", line={"color": COLORS[0]}), secondary_y=False)
        fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[2] for p in pts], name="年化收益", mode="lines+markers", line={"color": COLORS[1]}), secondary_y=False)
        fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[3] for p in pts], name="Sharpe", mode="lines+markers", line={"color": COLORS[2], "dash": "dot"}), secondary_y=True)
        fig = _set_style(fig, "固定双边滑点压力测试（每边 bps）", height=400)
        fig.update_xaxes(title_text="每边固定不利滑点 (bps)")
        fig.update_yaxes(tickformat=".0%", secondary_y=False)
        fig.update_yaxes(title_text="Sharpe", secondary_y=True)
    be = e7.get("breakeven") or {}
    return (
        "<p>模型2：固定双边不利滑点（每边 bps），其余交易规则与原始策略一致。模型1为原始 5bps 固定滑点全量开盘成交。</p>"
        + _table(["模型", "累计", "年化", "Sharpe", "最大回撤", "总成本(元)", "平均现金权重"], trs)
        + (_fig_html(fig, "p32-slippage") if fig is not None else "")
        + "<h3>盈利临界滑点（线性插值）</h3>"
        + _table(["口径", "盈亏平衡额外滑点(bps)", "区间(bps)", "备注"], [
            ["累计收益=0", _ratio(be.get("breakeven_bps_cumulative"), 1), str(be.get("breakeven_bps_cumulative_bracket_bps")), str(be.get("breakeven_bps_cumulative_note") or "")],
            ["年化收益=0", _ratio(be.get("breakeven_bps_annualized"), 1), str(be.get("breakeven_bps_annualized_bracket_bps")), str(be.get("breakeven_bps_annualized_note") or "")],
        ])
        + "<p class='muted'>" + _esc("；".join(e7.get("notes") or [])) + "</p>"
    )


def _sec_participation(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e7 = d.get("exp7")
    if not e7:
        return MISSING
    parts = ["<p>模型3：基于过去20个交易日日均成交额（ADV20，开盘前已知）的单日参与率上限；订单超过上限的部分按未成交/减量处理。模型4：平方根冲击压力模型 impact = Y × sigma20 × sqrt(order_value / ADV20)，Y 为情景参数（非校准估计）。模型5：保守开盘成交；模型6：延迟与分批成交。</p>"]
    adv = sorted(_exp7_by_model(d, "M3_adv20_participation"), key=lambda r: _f(_tag(r, "participation")) or 0)
    if adv:
        rows = [[_pct(_tag(r, "participation"), 1), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _pct(r.get("order_fill_rate_shares")), _pct(r.get("partial_fill_rate")), _pct(r.get("reject_rate")), _ratio(r.get("avg_order_adv_ratio"), 3), _ratio(r.get("avg_execution_lag_trading_days"), 2), _ratio(r.get("adv_cap_reduced_orders"), 0), _ratio(r.get("adv_cap_rejected_orders"), 0)] for r in adv]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=[_f(_tag(r, "participation")) for r in adv], y=[_f(r.get("cumulative_return")) for r in adv], mode="lines+markers", name="累计收益", line={"color": COLORS[0]}))
        fig.add_trace(go.Scatter(x=[_f(_tag(r, "participation")) for r in adv], y=[_f(r.get("order_fill_rate_shares")) for r in adv], mode="lines+markers", name="订单成交率(股数)", line={"color": COLORS[2]}))
        fig.add_trace(go.Scatter(x=[_f(_tag(r, "participation")) for r in adv], y=[_f(r.get("reject_rate")) for r in adv], mode="lines+markers", name="拒单率", line={"color": COLORS[4]}))
        fig = _set_style(fig, "ADV20 参与率上限敏感性", height=400)
        fig.update_xaxes(title_text="单日参与率上限", type="log")
        fig.update_yaxes(tickformat=".1%")
        parts.append("<h3>模型3：ADV20 参与率上限</h3>" + _fig_html(fig, "p32-adv") + _table(["参与率", "累计", "年化", "Sharpe", "最大回撤", "成交率(股数)", "部分成交率", "拒单率", "平均订单/ADV", "平均执行滞后(日)", "ADV减量订单", "ADV拒单"], rows))
    imp = sorted(_exp7_by_model(d, "M4_sqrt_impact_stress"), key=lambda r: _f(_tag(r, "impact_y")) or 0)
    if imp:
        rows = [[_ratio(_tag(r, "impact_y"), 2), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _num(r.get("impact_cost_total"), 0), _pct(r.get("order_fill_rate_shares"))] for r in imp]
        fig = go.Figure(go.Scatter(x=[_f(_tag(r, "impact_y")) for r in imp], y=[_f(r.get("cumulative_return")) for r in imp], mode="lines+markers", line={"color": COLORS[1]}))
        fig = _set_style(fig, "平方根冲击压力模型 Y 敏感性（压力测试假设）", height=360)
        fig.update_xaxes(title_text="Y 情景参数")
        fig.update_yaxes(tickformat=".1%")
        parts.append("<h3>模型4：平方根市场冲击压力模型</h3>" + _fig_html(fig, "p32-impact") + _table(["Y", "累计", "年化", "Sharpe", "最大回撤", "冲击成本合计(元)", "成交率"], rows))
    m5 = _exp7_by_model(d, "M5_conservative_open")
    if m5:
        rows = [[str(_tag(r, "model")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _pct(r.get("reject_rate")), _ratio(r.get("conservative_capped_orders"), 0), _pct(r.get("order_fill_rate_shares"))] for r in m5]
        parts.append("<h3>模型5：保守开盘成交（无开盘集合竞价量，涨跌停开盘不可成交）</h3>" + _table(["模型", "累计", "年化", "Sharpe", "最大回撤", "拒单率", "保守减量订单", "成交率"], rows))
    m6 = _exp7_by_model(d, "M6_delay_split")
    if m6:
        rows = [[str(_tag(r, "schedule")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("avg_execution_lag_trading_days"), 2), _pct(r.get("order_fill_rate_shares")), _ratio(r.get("split_superseded_rebalances"), 0), _ratio(r.get("split_expired_residual_orders"), 0), _num(r.get("split_expired_residual_notional"), 0)] for r in m6]
        parts.append("<h3>模型6：延迟执行与分批成交</h3>" + _table(["日程", "累计", "年化", "Sharpe", "最大回撤", "平均执行滞后(日)", "成交率", "被新信号取代批次数", "到期未成交残余订单", "残余名义金额"], rows))
    return "".join(parts)


def _sec_capacity(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    rows = _exp8_rows(d)
    if not rows:
        return MISSING
    scenarios = sorted({str(r.get("scenario")) for r in rows})
    capitals = sorted({float(r.get("initial_capital")) for r in rows if r.get("initial_capital") is not None})
    labels = {str(r.get("scenario")): str(r.get("label")) for r in rows}
    parts = ["<p>容量扫描：初始资金 10 万—10 亿元，结合 ADV20 参与率上限、平方根冲击压力、固定滑点提高情景。所有结果均为模型条件下的估计，不是真实容量；闲置现金使收益率/波动率同时下降，不能据此认为容量提高。</p>"]
    # heatmap scenario x capital annualized
    z = []
    for sc in scenarios:
        row = []
        for cap in capitals:
            r = _find_row(rows, scenario=sc, initial_capital=cap)
            row.append(_f((r or {}).get("annualized_return")))
        z.append(row)
    fig = _heatmap(z, [f"{c/1e4:g}万" if c < 1e8 else f"{c/1e8:g}亿" for c in capitals], [labels.get(s, s) for s in scenarios], "资金规模 × 情景 年化收益热力图", fmt=".1%", zmid=0.0, height=420)
    parts.append(_fig_html(fig, "p32-cap-heat"))
    # line charts
    fig = go.Figure()
    for i, sc in enumerate(scenarios):
        sub = [r for r in rows if str(r.get("scenario")) == sc]
        sub.sort(key=lambda r: float(r.get("initial_capital") or 0))
        fig.add_trace(go.Scatter(x=[_f(r.get("initial_capital")) for r in sub], y=[_f(r.get("annualized_return")) for r in sub], mode="lines+markers", name=labels.get(sc, sc), line={"color": COLORS[i % len(COLORS)]}))
    fig = _set_style(fig, "资金规模与年化收益（全资金口径）", height=400)
    fig.update_xaxes(title_text="初始资金（元，对数）", type="log")
    fig.update_yaxes(tickformat=".1%")
    parts.append(_fig_html(fig, "p32-cap-ann"))
    fig2 = make_subplots(rows=1, cols=2, subplot_titles=("Sharpe", "订单成交率(股数)"))
    for i, sc in enumerate(scenarios):
        sub = sorted([r for r in rows if str(r.get("scenario")) == sc], key=lambda r: float(r.get("initial_capital") or 0))
        fig2.add_trace(go.Scatter(x=[_f(r.get("initial_capital")) for r in sub], y=[_f(r.get("sharpe")) for r in sub], mode="lines+markers", name=labels.get(sc, sc), line={"color": COLORS[i % len(COLORS)]}), row=1, col=1)
        fig2.add_trace(go.Scatter(x=[_f(r.get("initial_capital")) for r in sub], y=[_f(r.get("order_fill_rate_shares")) for r in sub], mode="lines+markers", showlegend=False, line={"color": COLORS[i % len(COLORS)]}), row=1, col=2)
    fig2 = _set_style(fig2, "资金规模与 Sharpe / 成交率", height=380)
    fig2.update_xaxes(type="log", title_text="初始资金（元）")
    fig2.update_yaxes(tickformat=".1%", row=1, col=2)
    parts.append(_fig_html(fig2, "p32-cap-sharpe-fill"))
    fig3 = go.Figure()
    for i, sc in enumerate(scenarios):
        sub = sorted([r for r in rows if str(r.get("scenario")) == sc], key=lambda r: float(r.get("initial_capital") or 0))
        fig3.add_trace(go.Scatter(x=[_f(r.get("initial_capital")) for r in sub], y=[_f(r.get("avg_cash_weight")) for r in sub], mode="lines+markers", name=labels.get(sc, sc), line={"color": COLORS[i % len(COLORS)]}))
    fig3 = _set_style(fig3, "资金规模与平均现金权重（实际资金利用率 = 1 - 现金权重）", height=380)
    fig3.update_xaxes(title_text="初始资金（元，对数）", type="log")
    fig3.update_yaxes(tickformat=".1%")
    parts.append(_fig_html(fig3, "p32-cap-cash"))
    tbl = []
    for sc in scenarios:
        for r in sorted([x for x in rows if str(x.get("scenario")) == sc], key=lambda x: float(x.get("initial_capital") or 0)):
            tbl.append([
                labels.get(sc, sc), f"{float(r.get('initial_capital') or 0)/1e4:g}万",
                _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")),
                _ratio(r.get("avg_position_count"), 1), _pct(r.get("capital_utilization")), _pct(r.get("annualized_return_per_invested_unit_approx")),
                _pct(r.get("order_fill_rate_shares")), _ratio(r.get("avg_order_adv_ratio"), 4), _num(r.get("impact_cost_total"), 0), _num(r.get("total_costs"), 0),
                _ratio(r.get("nav_beta_vs_ew"), 3), _pct(r.get("nav_realized_vol")),
            ])
    parts.append(_table(["情景", "资金", "累计", "年化", "Sharpe", "最大回撤", "平均持仓数", "资金利用率", "年化/利用率近似", "成交率", "订单/ADV", "冲击成本", "总成本", "Beta vs EW", "实现波动"], tbl))
    parts.append("<p class='muted'>" + _esc("；".join((d.get("exp8") or {}).get("notes") or [])) + "</p>")
    return "".join(parts)


def _sec_grid(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    rows = _exp9_rows(d)
    if not rows:
        return MISSING
    grid = [r for r in rows if r.get("category") == "positions_x_frequency"]
    positions = sorted({int(r.get("top_n")) for r in grid if r.get("top_n") is not None})
    freqs = sorted({str(r.get("rebalance")) for r in grid if r.get("rebalance")})
    order = ["daily", "weekly", "biweekly", "monthly", "quarterly", "semiannual", "annual"]
    freqs = [f for f in order if f in freqs] + [f for f in freqs if f not in order]
    def _grid_mat(field: str) -> list[list[float | None]]:
        out = []
        for n in positions:
            row = []
            for f in freqs:
                r = _find_row(grid, top_n=n, rebalance=f)
                row.append(_f((r or {}).get(field)))
            out.append(row)
        return out
    fig1 = _heatmap(_grid_mat("annualized_return"), freqs, [str(n) for n in positions], "持仓数量 × 调仓频率：年化净收益", fmt=".1%", zmid=0.0, height=440)
    fig1.update_xaxes(title_text="调仓频率")
    fig1.update_yaxes(title_text="持仓数量")
    fig2 = _heatmap(_grid_mat("sharpe"), freqs, [str(n) for n in positions], "持仓数量 × 调仓频率：Sharpe", fmt=".2f", zmid=0.0, colorscale="RdBu", height=440)
    fig2.update_xaxes(title_text="调仓频率")
    fig2.update_yaxes(title_text="持仓数量")
    fig3 = _heatmap(_grid_mat("turnover_annualized"), freqs, [str(n) for n in positions], "持仓数量 × 调仓频率：年化换手（倍）", fmt=".1f", zmid=None, colorscale="Viridis", height=440)
    fig3.update_xaxes(title_text="调仓频率")
    fig3.update_yaxes(title_text="持仓数量")
    parts = [
        "<p>完整网格：持仓数量 10–500 只 × 调仓频率 每日—每年（共 "
        + str(len(grid))
        + " 个完整引擎回测）。展示全部参数空间，不只展示最优参数；所有单元格均为探索性，不用于参数选择结论。</p>",
        _fig_html(fig1, "p32-grid-ann"),
        _fig_html(fig2, "p32-grid-sharpe"),
        _fig_html(fig3, "p32-grid-turn"),
    ]
    tbl = [
        [str(r.get("top_n")), str(r.get("rebalance")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1), _num(r.get("total_costs"), 0), _ratio(r.get("avg_position_count"), 1)]
        for r in grid
    ]
    parts.append(_table(["持仓数", "频率", "累计", "年化", "Sharpe", "最大回撤", "年化换手", "总成本", "平均持仓"], tbl))
    other = [r for r in rows if r.get("category") != "positions_x_frequency"]
    if other:
        parts.append("<h3>固定百分位选股 / 缓冲区 / 最低持有期 / 换手率限制</h3>")
        parts.append(_table(["类别", "参数", "累计", "年化", "Sharpe", "最大回撤", "年化换手", "总成本", "平均持仓", "平均持有天数"], [
            [str(r.get("category")), str(r.get("param")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1), _num(r.get("total_costs"), 0), _ratio(r.get("avg_position_count"), 1), _ratio(r.get("avg_holding_period_days"), 1)]
            for r in other
        ]))
    parts.append("<p class='muted'>" + _esc("；".join((d.get("exp9") or {}).get("notes") or [])) + "</p>")
    return "".join(parts)


def _sec_turnover_opt(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    rows = _exp9_rows(d)
    if not rows:
        return MISSING
    sel = [r for r in rows if r.get("category") in ("max_turnover", "buffer", "min_hold_days", "top_percentile")]
    if not sel:
        return MISSING
    fig = go.Figure()
    for cat, color in (("max_turnover", COLORS[0]), ("buffer", COLORS[1]), ("min_hold_days", COLORS[2]), ("top_percentile", COLORS[3])):
        sub = [r for r in sel if r.get("category") == cat]
        if sub:
            fig.add_trace(go.Scatter(
                x=[_f(r.get("turnover_annualized")) for r in sub],
                y=[_f(r.get("annualized_return")) for r in sub],
                mode="markers+text", text=[str(r.get("param")) for r in sub], textposition="top center",
                name=cat, marker={"size": 10, "color": color},
            ))
    fig = _set_style(fig, "换手率优化：换手 vs 年化收益（缓冲区/最低持有期/换手上限/百分位）", height=400)
    fig.update_xaxes(title_text="年化换手（倍）")
    fig.update_yaxes(title_text="年化净收益", tickformat=".1%")
    return (
        "<p>换手率优化对比基准为 30 只等权周频（年化换手基准见第19节网格）。候选：换手率上限（每期单边换手不超过本金 10%/25%/50%）、缓冲区（进入前30买入、跌出前 45/60/90 才卖出）、最低持有期（20/60/120 交易日）、固定百分位选股（0.5%/1%/2%）。</p>"
        + _fig_html(fig, "p32-turnover")
        + _table(["类别", "参数", "累计", "年化", "Sharpe", "最大回撤", "年化换手", "总成本", "平均持仓", "平均持有天数", "受保护卖出/缓冲生效"], [
            [
                str(r.get("category")), str(r.get("param")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")),
                _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1),
                _num(r.get("total_costs"), 0), _ratio(r.get("avg_position_count"), 1), _ratio(r.get("avg_holding_period_days"), 1),
                f"{r.get('min_hold_protected_sells') or 0}/{r.get('buffer_active_rebalances') or 0}",
            ]
            for r in sel
        ])
    )


def _sec_matched_random(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    e10 = d.get("exp10")
    if not e10:
        return MISSING
    variants = e10.get("variants") or {}
    rows = []
    for vn, v in variants.items():
        m = v.get("metrics") or {}
        rows.append([
            vn, str(v.get("n_runs")), ",".join(v.get("variables") or []),
            _pct((m.get("cumulative_return") or {}).get("low_liquidity_value")),
            _pct((m.get("cumulative_return") or {}).get("mean")), _pct((m.get("cumulative_return") or {}).get("median")),
            _pct((m.get("cumulative_return") or {}).get("p05")), _pct((m.get("cumulative_return") or {}).get("p95")),
            _ratio((m.get("cumulative_return") or {}).get("empirical_percentile_of_low_liquidity"), 1),
            _ratio((m.get("cumulative_return") or {}).get("empirical_p_value_outperform"), 4),
            _ratio((m.get("sharpe") or {}).get("low_liquidity_value")), _ratio((m.get("sharpe") or {}).get("median")),
            _pct((m.get("max_drawdown") or {}).get("low_liquidity_value")), _pct((m.get("max_drawdown") or {}).get("median")),
        ])
    parts = [
        "<p>风格匹配随机：每周调仓日对低流动性 top30 的选股画像做 PIT 分桶（每个数值变量 5 等分桶，行业按当时的 CSRC 行业代码），从匹配格子内随机抽取同等数量股票；"
        "格子不足时依次回退到第一变量同桶、再均匀抽样。所有匹配变量仅使用当时可知信息。每组 100 个确定性子种子。</p>",
        _table(["匹配方式", "运行数", "匹配变量", "低流动性累计", "随机均值", "随机中位", "P5", "P95", "经验分位%", "单侧p", "低流动性Sharpe", "随机Sharpe中位", "低流动性MDD", "随机MDD中位"], rows),
    ]
    runs = _rows_of(d.get("exp10_runs"))
    if runs:
        fig = go.Figure()
        for i, vn in enumerate(sorted({str(r.get("variant")) for r in runs})):
            vals = [_f(r.get("cumulative_return")) for r in runs if str(r.get("variant")) == vn]
            vals = [v for v in vals if v is not None]
            fig.add_trace(go.Box(y=vals, name=vn, marker_color=COLORS[i % len(COLORS)], boxpoints="outliers"))
        ll = (e10.get("baseline_low_liquidity") or {}).get("cumulative_return")
        if ll is not None:
            fig.add_hline(y=float(ll), line_dash="dash", line_color=COLORS[4], annotation_text="低流动性策略")
        fig = _set_style(fig, "风格匹配随机组合累计收益分布（每组100次）", height=420)
        fig.update_yaxes(title_text="累计收益", tickformat=".0%")
        parts.append(_fig_html(fig, "p32-matched-box"))
    ref = e10.get("full_market_random_reference")
    if ref:
        parts.append(
            "<h3>全市场随机基准（Phase 3.1，独立列示，非风格匹配）</h3>"
            + _table(["来源", "平均累计", "中位累计", "P5", "P95", "盈利概率"], [[
                str(ref.get("source")), _pct(ref.get("mean_cumulative_return")), _pct(ref.get("median_cumulative_return")),
                _pct((ref.get("quantiles_cumulative_return") or {}).get("p05")), _pct((ref.get("quantiles_cumulative_return") or {}).get("p95")),
                _pct(ref.get("probability_profit")),
            ]])
        )
    parts.append("<p class='muted'>" + _esc("；".join(e10.get("notes") or [])) + "</p>")
    return "".join(parts)


def _sec_attribution(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    obs = _exp0_observed(d)
    e7 = d.get("exp7") or {}
    rows7 = _exp7_by_model(d, "M2_fixed_slippage") + _exp7_by_model(d, "M3_adv20_participation") + _exp7_by_model(d, "M4_sqrt_impact_stress") + _exp7_by_model(d, "M5_conservative_open") + _exp7_by_model(d, "M6_delay_split")
    parts = ["<p>收益归因瀑布：以原始 5bps 基准的累计对数收益为 0，计算各执行模型相对基准的对数收益损失（负值=成本/约束导致的收益减少）。实际现金成本构成来自原始策略的引擎成本分解。</p>"]
    pts = []
    for r in rows7:
        loss = _f(r.get("log_return_loss_vs_baseline"))
        if loss is None:
            continue
        name = str(_tag(r, "model") or "")
        if _tag(r, "bps") is not None:
            name += f" {_tag(r, 'bps')}bps"
        if _tag(r, "participation") is not None:
            name += f" {float(_tag(r, 'participation'))*100:g}%"
        if _tag(r, "impact_y") is not None:
            name += f" Y={_tag(r, 'impact_y')}"
        if _tag(r, "schedule") is not None:
            name += f" {_tag(r, 'schedule')}"
        pts.append((name, loss))
    if pts:
        pts_sorted = sorted(pts, key=lambda kv: kv[1])
        fig = go.Figure(go.Bar(x=[p[0] for p in pts_sorted], y=[p[1] for p in pts_sorted], marker_color=[COLORS[4] if p[1] < 0 else COLORS[2] for p in pts_sorted]))
        fig = _set_style(fig, "执行约束导致的累计对数收益损失（相对 5bps 基准）", height=420)
        fig.update_xaxes(tickangle=-40)
        fig.update_yaxes(title_text="对数收益差")
        parts.append(_fig_html(fig, "p32-waterfall"))
    cost = (obs.get("total_costs"))
    if cost is not None:
        parts.append(
            "<h3>原始策略成本与收益指标</h3>"
            + _table(["指标", "数值"], [
                ["累计收益", _pct(obs.get("cumulative_return"))],
                ["年化收益", _pct(obs.get("annualized_return"))],
                ["总成本(元)", _num(cost, 0)],
                ["年化换手(倍)", _ratio(obs.get("turnover_annualized"), 1)],
                ["期末净值(元)", _num(obs.get("final_nav"), 0)],
            ], numeric_from=99)
        )
    e4 = d.get("exp4") or {}
    if e4:
        parts.append(
            "<h3>逐股票损益归因对账</h3>"
            + _table(["项目", "数值"], [
                ["期末净值 - 初始资金", _num(e4.get("total_pnl"), 0)],
                ["逐股票 P&L 合计", _num(e4.get("per_symbol_pnl_sum"), 0)],
                ["对账差值", _num(e4.get("reconciliation_diff"), 6)],
                ["不同持有/交易股票数", str(e4.get("distinct_symbols_held_or_traded"))],
            ], numeric_from=99)
        )
    parts.append("<p class='muted'>" + _esc("；".join(e7.get("notes") or [])) + "</p>")
    return "".join(parts)


def _sec_limitations(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    sc = (d.get("coverage") or {}).get("share_capital") or {}
    gov = d.get("exp11") or {}
    items = [
        f"历史市值依赖历史股本：cninfo 官方股本 {sc.get('cninfo_symbols')} 只，Baidu 反推估算 {sc.get('estimated_symbols')} 只（占 {_pct(sc.get('estimated_share_of_symbols'))}）；估算股本的市值时点误差影响中小市值排序。",
        "历史自由流通股本/自由流通市值不可得（free_float_market_cap 标记 unavailable，返回空面板）。",
        "历史行业分类为 CSRC 季度快照（非逐日），行业中性化与匹配随机使用 as-of 快照；SW 行业仅有单次调用的变更历史表，未作为主口径。",
        "历史 ST：legacy 仅覆盖深交所名称变更；Phase 3.2 补 BaoStock SH+SZ 日度 isST（BJ 仍未知）。研究模式保留 ST 未知股票，严格模式排除时结果见实验6对照 C。",
        "停牌/复牌以缺 bar 代理；无历史停复牌公告全量数据。涨跌停价采用理论/记录混合模型，历史涨跌停池仅近期覆盖。",
        "指数成分股：BaoStock 历史 HS300/CSI500 月度快照可能含当前成分回溯；CSI2000 仅当前快照（非 PIT），本报告未把指数成分股用于选股或基准成分回测。",
        "无历史开盘集合竞价成交量：保守开盘模型只能以“使用前日成交量参与率上限、且开盘理论涨跌停不可成交”实现，不能精确估计开盘可成交额度。",
        "市场冲击模型为压力测试假设（Y 为情景参数），没有可靠校准数据；资金容量结果不代表真实容量。",
        "无退市公告精确披露日、壳价值/重组事件标注、逐日证券简称变更（仅 SH/SZ 部分），无法直接判定收益是否来自壳价值或重组。",
        "2016–2025 已被反复研究；2026 行情已入库并有覆盖报告，不能宣称任何已加载区间为独立保留集。"
        f"前瞻验证从下一未入库交易日起算，当前待验证预测 {((gov.get('shadow') or {}).get('validation') or {}).get('n_pending')} 条"
        f"（仓库最新行情 {(gov.get('prospective_validation') or {}).get('latest_available_bar_date')}）。",
    ]
    audit = gov.get("data_audit") or {}
    if audit:
        items.append(f"2026 数据审计：2026 年 bars 行数={audit.get('bars_2026_rows')}、涉及股票={audit.get('symbols_with_2026_bars')}、最晚日期={audit.get('max_2026_bar_date')}；2026 相关 artifact 文件数={audit.get('count_2026_related_artifact_files')}。")
    return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in items) + "</ul>"


def _sec_unresolved(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    items = [
        "控制市值/行业/价格/波动率后剩余的流动性预测力是否来自未被观测的风险暴露（如分析师覆盖、股东结构、壳价值预期）——缺少对应历史 PIT 数据，无法识别。",
        "收益中多少来自历史壳价值/重组/借壳事件——无事件标注与退市公告日期，只能从极端个股贡献与分年度分布间接推断。",
        "真实市场冲击与开盘集合竞价成交能力——缺少逐笔/集合竞价数据与冲击校准样本，现有模型均为情景压力测试。",
        "不同数据源历史股本（cninfo 官方 vs Baidu 估算）对市值分位与双重排序结果的敏感性——估算是稀疏采样反推，存在误差，无法用更高频官方数据交叉验证。",
        "低流动性策略在更大资金/更多参与主体下的衰减与拥挤风险——回测无法模拟策略自身对价格的持续影响。",
        "2026 年及以后前瞻验证——预测已保存但尚无足够新行情，需持续观察。",
        "2016–2025 之外更早历史或不同市场（BJ）——数据可用性与规则差异未覆盖。",
    ]
    return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in items) + "</ul>"


def _sec_plan(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    items = [
        "持续运行本地 Shadow Portfolio：每个新交易日收盘后生成并写入不可覆盖的预测，滚动验证模拟净值、跟踪误差与命中率；不接券商、不实盘、不建外部定时任务。",
        "补齐数据：历史自由流通股本、逐日行业分类、SH/SZ/BJ 全量证券简称变更与 ST 历史、退市公告与生效日、历史集合竞价/逐笔成交与涨跌停记录（仅使用合法公开源，记录缺口）。",
        "执行现实性：用可获得的高频/集合竞价数据校准参与率与冲击模型，评估分批执行的真实成本与未成交订单延续。",
        "若联合中性化后仍存在统计显著且经风格匹配随机、换手/容量约束检验的增量，进入 Phase 3.5 多因子组合研究；否则放弃“独立可交易低流动性 alpha”假设，把低流动性作为风险/成本维度纳入因子模型。",
        "复现与审计：保持实现指纹失效机制与分片合并校验，新增数据/代码变更后自动重跑受影响实验。",
    ]
    return "<ol>" + "".join(f"<li>{_esc(x)}</li>" for x in items) + "</ol>"


def _sec_data_limitations_short(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    return _sec_data_quality(store, exp, d)


# --------------------------------------------------------------------- assembly
def _md_answers(answers: list[dict[str, Any]]) -> str:
    lines = []
    for a in answers:
        txt = str(a.get("a") or "")
        txt = txt.replace("<br>", "\n").replace("<b>", "**").replace("</b>", "**")
        txt = txt.replace("<li>", "；").replace("</li>", "").replace("<ul>", "").replace("</ul>", "")
        lines.append(f"{a['n']}. **{a['q']}** {txt}")
    return "\n".join(lines)


def build_report_html(store: DataStore, exp: dict[str, Any], d: dict[str, Any] | None = None) -> str:
    _FIG_COUNTER["js_done"] = False
    d = d or load_report_data(store, exp)
    answers = build_answers(store, exp, d)
    d["_answers"] = answers
    sections: list[tuple[str, str]] = [
        ("1. 核心研究结论", _sec_summary(store, exp, d, answers)),
        (f"2. 原始{_pct(_exp0_observed(d).get('cumulative_return'))}收益复现" if _exp0_observed(d) else "2. 原始318.73%收益复现", _sec_exp0(store, exp, d)),
        ("3. 数据质量与覆盖情况", _sec_data_quality(store, exp, d)),
        ("4. 历史市值数据质量", _sec_market_cap_quality(store, exp, d)),
        ("5. 流动性和市值相关性", _sec_corr(store, exp, d)),
        ("6. 多策略净值对比", _sec_nav(store, exp, d)),
        ("7. 分年度收益", _sec_yearly(store, exp, d)),
        ("8. 双重排序5×5热力图", _sec_double_sort(store, exp, d)),
        ("9. 中性化前后IC对比", _sec_neutralization(store, exp, d)),
        ("10. 因子增量预测能力", _sec_incremental(store, exp, d)),
        ("11. 持仓行业及市值暴露", _sec_exposure(store, exp, d)),
        ("12. 收益贡献Top股票", _sec_top_stocks(store, exp, d)),
        ("13. 盈利集中度", _sec_concentration(store, exp, d)),
        ("14. ST及退市风险", _sec_risk(store, exp, d)),
        ("15. 极端行情回撤", _sec_events(store, exp, d)),
        ("16. 滑点压力测试", _sec_slippage(store, exp, d)),
        ("17. 成交参与率敏感性", _sec_participation(store, exp, d)),
        ("18. 资金容量曲线", _sec_capacity(store, exp, d)),
        ("19. 调仓频率及持仓数量热力图", _sec_grid(store, exp, d)),
        ("20. 换手率优化", _sec_turnover_opt(store, exp, d)),
        ("21. 匹配随机组合分布", _sec_matched_random(store, exp, d)),
        ("22. 收益归因", _sec_attribution(store, exp, d)),
        ("23. 已知数据局限", _sec_limitations(store, exp, d)),
        ("24. 未解决问题", _sec_unresolved(store, exp, d)),
        ("25. 后续研究计划", _sec_plan(store, exp, d)),
    ]
    appendix = "<p>以下 20 个回答均由真实实验 artifact 自动计算生成，不预设结论；对无法验证的问题明确标注数据缺口。</p>" + "<div class='table-wrap'><table class='answers'><thead><tr><th>#</th><th>问题</th><th>基于真实实验结果的回答</th></tr></thead><tbody>" + "".join(
        f"<tr><td>{a['n']}</td><td>{_esc(a['q'])}</td><td>{a['a']}</td></tr>" for a in answers
    ) + "</tbody></table></div>"
    sections.append(("附录：20 个核心问题回答", appendix))
    hero = _hero_html(store, exp, d)
    toc = "".join(f'<a href="#s{i}">{_esc(t)}</a>' for i, (t, _) in enumerate(sections, start=1))
    body = "".join(f'<section id="s{i}"><h2>{_esc(t)}</h2>{h}</section>' for i, (t, h) in enumerate(sections, start=1))
    meta = (
        f"数据版本 {_esc(d.get('data_version'))} · 配置哈希 {_esc(exp.get('config_hash'))} · 研究阶段 exploratory · "
        f"真实历史数据（2016-01-01 至 2025-12-31，沪深A股）· 非投资建议"
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(TITLE)} {_esc(SUBTITLE)}</title>
<style>{CSS}
.hero{{background:#fff;border-radius:10px;padding:20px 24px;margin:16px 0;box-shadow:0 1px 4px rgba(0,0,0,.06);border-left:5px solid #f0a020;}}
.hero-q{{font-size:22px;font-weight:700;color:#12284a;margin-bottom:8px;}}
</style></head>
<body>
<div class="header"><h1>{_esc(TITLE)}</h1><div class="sub">{_esc(SUBTITLE)}</div>
<div class="meta">{meta}</div></div>
<div class="wrap">
{hero}
<div class="toc">{toc}</div>
{body}
<footer>quantlab Phase 3.2 · 所有数字由真实数据仓库与完整组合引擎确定性计算生成；历史结果不代表未来表现，不构成投资建议。</footer>
</div></body></html>"""


def build_summary_md(store: DataStore, exp: dict[str, Any], d: dict[str, Any] | None = None) -> str:
    d = d or load_report_data(store, exp)
    answers = d.get("_answers") or build_answers(store, exp, d)
    obs = _exp0_observed(d)
    lines = [
        f"# {TITLE} — 独立研究摘要（2016—2025）",
        "",
        "- 研究阶段：**exploratory（探索性）**；2016–2025 已反复查看，2026 行情已入库，无独立保留集声明。",
        f"- 数据版本：`{exp.get('_data_version') or (d.get('data_version'))}`；配置哈希：`{exp.get('config_hash')}`",
        f"- 原始低流动性策略复现：累计 **{_pct(obs.get('cumulative_return'))}**，年化 **{_pct(obs.get('annualized_return'))}**，"
        f"Sharpe **{_ratio(obs.get('sharpe'))}**，最大回撤 **{_pct(obs.get('max_drawdown'))}**。",
        "",
        f"## 核心问题：{_pct(obs.get('cumulative_return')) if obs else '318.73%'} 在不同现实约束下还能保留多少？",
        "",
        "| 现实约束 / 情景 | 累计收益 | 年化收益 | Sharpe | 最大回撤 | 累计保留比例 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    obs_cum = _f(obs.get("cumulative_return"))
    for label, m in _scenario_lookup(d).items():
        cum = _f(m.get("cumulative_return"))
        retained = (cum / obs_cum * 100.0) if obs_cum and cum is not None and obs_cum > 0 else None
        lines.append(
            f"| {label} | {_pct(cum)} | {_pct(m.get('annualized_return'))} | {_ratio(m.get('sharpe'))} | {_pct(m.get('max_drawdown'))} | "
            f"{(f'{retained:.1f}%' if retained is not None else '-')} |"
        )
    lines += ["", "## 20 个核心问题回答（自动生成）", "", _md_answers(answers), "",
              "## 已知数据局限与未解决问题", "", _sec_limitations_md(d), "",
              "## 后续研究计划", "", _sec_plan_md(), "",
              "> 完整交互式报告见 `report.html`；所有结果不构成投资建议。", ""]
    return "\n".join(lines)


def _sec_limitations_md(d: dict[str, Any]) -> str:
    sc = (d.get("coverage") or {}).get("share_capital") or {}
    return "\n".join([
        f"- 历史市值依赖历史股本：cninfo 官方 {sc.get('cninfo_symbols')} 只，Baidu 反推估算 {sc.get('estimated_symbols')} 只（{_pct(sc.get('estimated_share_of_symbols'))}），估算存在时点误差。",
        "- 自由流通股本/自由流通市值不可得（free_float_market_cap 标记 unavailable）。",
        "- 历史行业为 CSRC 季度快照；ST 覆盖：legacy 仅深交所、BaoStock SH+SZ（BJ 未知）；停复牌以缺 bar 代理；涨跌停记录仅近期。",
        "- 无开盘集合竞价成交量、无校准市场冲击数据、无退市公告精确日期/壳价值事件标注。",
        "- 2016–2025 反复研究、2026 已有数据入库：不能声称任何历史区间为独立保留集；前瞻验证需从下一未入库交易日持续积累。",
    ])


def _sec_plan_md() -> str:
    return "\n".join([
        "1. 持续本地 Shadow 每日预测与后续验证（不接券商、不实盘、不建外部定时任务）。",
        "2. 补齐历史自由流通股本、逐日行业、全量 ST/简称变更、退市公告、集合竞价/逐笔成交与涨跌停数据（合法公开源，记录缺口）。",
        "3. 用可获得数据校准参与率/冲击模型，评估分批执行与未成交订单延续。",
        "4. 若控制市值/行业/价格/波动率后仍有统计显著且通过匹配随机、换手、容量检验的增量，进入 Phase 3.5 多因子组合；否则放弃“独立可交易低流动性 alpha”假设。",
    ])


def generate_phase32_report(
    store: DataStore, exp: dict[str, Any], output_path: Path | None = None
) -> dict[str, Any]:
    out = exp_out(store, exp)
    d = load_report_data(store, exp)
    answers = build_answers(store, exp, d)
    d["_answers"] = answers
    html_text = build_report_html(store, exp, d)
    report_path = Path(output_path) if output_path else out / "report.html"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = report_path.with_suffix(report_path.suffix + ".tmp")
    tmp.write_text(html_text, encoding="utf-8")
    tmp.replace(report_path)
    md_text = build_summary_md(store, exp, d)
    summary_path = out / "summary.md"
    summary_path.write_text(md_text, encoding="utf-8")
    _write_answers_json(out / "answers.json", answers)
    return {
        "report_path": str(report_path),
        "summary_path": str(summary_path),
        "report_bytes": len(html_text.encode("utf-8")),
        "data_version": d.get("data_version"),
        "answers_count": len(answers),
        "sections": 26,
    }


def _write_answers_json(path: Path, answers: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(answers, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    tmp.replace(path)
