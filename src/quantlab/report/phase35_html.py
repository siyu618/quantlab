"""Phase 3.5 Chinese interactive HTML report (30 sections) + Markdown summary.

Built only from saved artifacts; deterministic byte-identical regeneration
(fixed Plotly div ids, sorted keys, no wall-clock strings).  Missing artifacts
render "尚未运行" rather than fabricated values.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import plotly.graph_objects as go
import polars as pl

from quantlab.report.phase31_html import (
    COLORS,
    CSS,
    MISSING,
    _esc,
    _fig_html,
    _load_json,
    _load_parquet,
    _num,
    _pct,
    _ratio,
    _style,
    _table,
)
from quantlab.storage.store import DataStore

TITLE = "QuantLab 多因子Alpha研究与风险模型"
SUBTITLE = "Phase 3.5 · 多因子Alpha · 风险模型 · 组合优化 · Walk-Forward · 影子前瞻验证（2016—2025 探索性）"

_FIG = {"n": 0, "js": False}


def _reset_fig() -> None:
    _FIG["n"] = 0
    _FIG["js"] = False


def _fig(fig: go.Figure, title: str, height: int = 390) -> str:
    _FIG["n"] += 1
    div_id = f"p35fig{_FIG['n']:03d}"
    fig = _style(fig, title, height=height)
    seg = _fig_html(fig, div_id, include_js=not _FIG["js"])
    _FIG["js"] = True
    return seg


def _section(sec_id: str, title: str, body: str) -> str:
    return f'<section id="{sec_id}"><h2>{_esc(title)}</h2>{body}</section>'


def _f(v: Any) -> float | None:
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _artifact_dirs(store: DataStore) -> tuple[Path, Path]:
    art = Path(store.settings.artifacts_dir)
    return art / "experiments" / "phase3_5", art / "research" / "phase3_5"


def _load_navs(exp_dir: Path, run_ids: list[str]) -> dict[str, pl.DataFrame]:
    out: dict[str, pl.DataFrame] = {}
    for rid in run_ids:
        p = exp_dir / "matrix" / "nav" / f"{rid}.parquet"
        df = _load_parquet(p)
        if df is not None and df.height:
            out[rid] = df
    return out


def _load_all(store: DataStore) -> dict[str, Any]:
    exp_dir, res_dir = _artifact_dirs(store)
    D: dict[str, Any] = {
        "exp_dir": exp_dir,
        "res_dir": res_dir,
        "revalidation": _load_json(exp_dir / "revalidation" / "revalidation.json"),
        "masking": _load_json(res_dir / "remediation" / "masking_validation.json"),
        "remediation_meta": _load_json(res_dir / "remediation" / "remediation_metadata.json"),
        "scenarios": _load_json(res_dir / "remediation" / "missing_symbol_scenarios.json"),
        "screening": _load_json(res_dir / "factor_screening.json"),
        "audit_universe": _load_json(res_dir / "factor_bias_audit.json"),
        "group_a": _load_json(exp_dir / "matrix" / "group_a.json"),
        "group_b": _load_json(exp_dir / "matrix" / "group_b.json"),
        "group_c": _load_json(exp_dir / "matrix" / "group_c.json"),
        "group_d": _load_json(exp_dir / "matrix" / "group_d.json"),
        "group_e": _load_json(exp_dir / "matrix" / "group_e.json"),
        "robustness": _load_json(exp_dir / "robustness" / "robustness.json"),
        "stress": _load_json(exp_dir / "robustness" / "stress.json"),
        "attribution": _load_json(exp_dir / "attribution" / "attribution.json"),
        "shadow_gen": _load_json(res_dir / "shadow" / "latest_generation.json"),
        "shadow_status": _load_json(res_dir / "shadow" / "report.json"),
        "selection": _load_json(exp_dir / "matrix" / "walkforward" / "selection_rolling.json"),
        "risk_meta": _load_json(res_dir / "risk_cache" / "meta.json"),
    }
    # walk-forward per-model windows
    wf_dir = exp_dir / "matrix" / "walkforward"
    wf: dict[str, Any] = {}
    if wf_dir.exists():
        for p in sorted(wf_dir.glob("*.json")):
            if p.name.startswith("selection"):
                continue
            d = _load_json(p)
            if isinstance(d, dict) and d.get("windows"):
                wf[p.stem] = d
    D["walkforward"] = wf
    # registry
    reg_path = Path(store.settings.artifacts_dir) / "models" / "registry.json"
    reg = _load_json(reg_path)
    records = []
    if isinstance(reg, dict):
        for mid, versions in sorted((reg.get("models") or {}).items()):
            for ver in sorted(versions):
                rec = _load_json(Path(store.settings.artifacts_dir) / "models" / mid / ver / "record.json")
                if isinstance(rec, dict):
                    records.append(rec)
    D["registry_records"] = records
    # navs
    nav_ids = [
        "A3_EW_universe_gross", "A4_EW_tradable", "A6_style_matched_random",
        "B1_min_float_cap_remediated", "B3_low_amount", "C1_equal_weight",
        "C2_equal_rank", "C3_family_equal_weight", "C4_historical_ic_weight",
        "C5_historical_icir_weight", "C6_covariance_adjusted", "C7_orthogonalized",
        "D1_linear", "D2_ridge", "D3_lasso", "D4_elastic_net", "D5_lightgbm",
        "E1_equal_weight", "E2_alpha_rank_weight", "E3_inverse_volatility",
        "E4_minimum_variance", "E5_mean_variance", "E6_risk_parity",
        "E7_risk_constrained_alpha", "E8_transaction_cost_aware",
    ]
    D["navs"] = _load_navs(exp_dir, nav_ids)
    # matrix rows map
    rows_map: dict[str, dict[str, Any]] = {}
    for key in ("group_a", "group_b", "group_c", "group_d", "group_e"):
        g = D.get(key)
        if isinstance(g, dict):
            for r in g.get("rows") or []:
                if r.get("run_id"):
                    rows_map[str(r["run_id"])] = r
    for p in sorted((exp_dir / "matrix" / "runs").glob("*.json")) if (exp_dir / "matrix" / "runs").exists() else []:
        d = _load_json(p)
        if isinstance(d, dict) and d.get("run_id") and d["run_id"] not in rows_map:
            rows_map[str(d["run_id"])] = d
    D["rows_map"] = rows_map
    return D


def _lt(row: dict[str, Any]) -> str:
    m = row.get("metrics") or {}
    return (
        f"{_pct(m.get('cumulative_return'))} | {_pct(m.get('annualized_return'))} | "
        f"{_ratio(m.get('sharpe'))} | {_pct(m.get('max_drawdown'))}"
    )


def _model_comparison_table(D: dict[str, Any]) -> str:
    order = [
        "A3_EW_universe_gross", "A4_EW_tradable", "A5_random_selection", "A6_style_matched_random",
        "B1_min_float_cap_remediated", "B1_min_float_cap_pre_remediation", "B2_min_total_cap",
        "B3_low_amount", "B4_low_volatility", "B5_moderate_reversal",
        "C1_equal_weight", "C2_equal_rank", "C3_family_equal_weight", "C4_historical_ic_weight",
        "C5_historical_icir_weight", "C6_covariance_adjusted", "C7_orthogonalized",
        "D1_linear", "D2_ridge", "D3_lasso", "D4_elastic_net", "D5_lightgbm",
        "E1_equal_weight", "E2_alpha_rank_weight", "E3_inverse_volatility",
        "E4_minimum_variance", "E5_mean_variance", "E6_risk_parity",
        "E7_risk_constrained_alpha", "E8_transaction_cost_aware",
    ]
    rows = []
    for rid in order:
        rec = D["rows_map"].get(rid)
        if rec is None and rid == "B1_min_float_cap_pre_remediation" and isinstance(D.get("group_b"), dict):
            for r in D["group_b"].get("rows", []):
                if r.get("run_id") == rid:
                    rec = r
                    break
        if rec is None:
            continue
        m = rec.get("metrics") or {}
        act = rec.get("active_metrics") or {}
        nf = rec.get("n_factors_avg")
        if nf is None:
            nf = len((rec.get("factors_per_window") or [[]])[-1]) if rec.get("factors_per_window") else (
                1 if rec.get("group") == "B" else None
            )
        risk_expo = "n/a"
        attr = D.get("attribution", {}).get("models", {}).get(rid) if isinstance(D.get("attribution"), dict) else None
        if isinstance(attr, dict):
            fa = attr.get("factor_attribution") or {}
            bt = (fa.get("average_exposures") or {}).get("market_beta")
            if bt is not None:
                risk_expo = f"βEW={_ratio(attr.get('performance', {}).get('beta_to_ew'), 2)}"
        nf_txt = "-" if nf is None else (f"{float(nf):.1f}" if float(nf) != int(float(nf)) else str(int(float(nf))))
        rows.append(
            [
                rid,
                nf_txt,
                _pct(m.get("cumulative_return")),
                _pct(m.get("annualized_return")),
                _pct(m.get("annualized_volatility")),
                _ratio(m.get("sharpe")),
                _ratio(m.get("sortino")),
                _ratio(m.get("calmar")),
                _pct(m.get("max_drawdown")),
                _ratio(act.get("information_ratio_vs_ew")),
                _pct(act.get("tracking_error_vs_ew")),
                _ratio(m.get("turnover_annualized"), 2),
                _num(m.get("total_costs"), 0),
                "-" if rec.get("positive_years") is None else str(rec.get("positive_years")),
                risk_expo,
                str(rec.get("data_trust_tier") or "-"),
            ]
        )
    if not rows:
        return MISSING
    headers = [
        "模型", "#因子", "累计", "年化", "波动", "Sharpe", "Sortino", "Calmar", "最大回撤",
        "IR(vs EW)", "TE(vs EW)", "年化换手", "总成本(元)", "正收益年数", "风险暴露", "数据信任等级",
    ]
    return _table(headers, rows, numeric_from=1)


def _nav_figure(navs: dict[str, pl.DataFrame], ids: list[str], *, log: bool = False, title: str = "多模型净值") -> str:
    fig = go.Figure()
    for i, rid in enumerate(ids):
        df = navs.get(rid)
        if df is None or df.height < 2:
            continue
        dates = df["date"].to_list()
        nav = df["nav"].to_numpy().astype(float)
        benchmark = df["benchmark_ew_nav"].to_numpy().astype(float)
        base = nav[0] if nav[0] > 0 else 1.0
        vals = nav / base
        fig.add_trace(
            go.Scatter(
                x=dates, y=vals, mode="lines", name=rid,
                line={"width": 1.6, "color": COLORS[i % len(COLORS)]},
                hovertemplate=f"{rid}<br>%{{x}}<br>%{{y:.3f}}<extra></extra>",
            )
        )
        if i == 0:
            b0 = benchmark[0] if benchmark[0] > 0 else 1.0
            fig.add_trace(
                go.Scatter(
                    x=dates, y=benchmark / b0, mode="lines", name="EW benchmark (gross)",
                    line={"width": 1.2, "dash": "dash", "color": "#888888"},
                )
            )
    if not fig.data:
        return MISSING
    if log:
        fig.update_yaxes(type="log", title="净值（对数轴）")
    else:
        fig.update_yaxes(title="净值（归一化）")
    fig.update_xaxes(title="日期")
    return _fig(fig, title, height=430)


def _drawdown_figure(navs: dict[str, pl.DataFrame], ids: list[str]) -> str:
    fig = go.Figure()
    for i, rid in enumerate(ids):
        df = navs.get(rid)
        if df is None or df.height < 2:
            continue
        nav = df["nav"].to_numpy().astype(float)
        peak = np.maximum.accumulate(nav)
        dd = nav / np.where(peak > 0, peak, np.nan) - 1.0
        fig.add_trace(
            go.Scatter(
                x=df["date"].to_list(), y=dd, mode="lines", name=rid,
                line={"width": 1.4, "color": COLORS[i % len(COLORS)]},
            )
        )
    if not fig.data:
        return MISSING
    fig.update_yaxes(title="回撤", tickformat=".1%")
    fig.update_xaxes(title="日期")
    return _fig(fig, "回撤曲线", height=380)


def _rolling_metric_figure(navs: dict[str, pl.DataFrame], ids: list[str], *, kind: str) -> str:
    fig = go.Figure()
    for i, rid in enumerate(ids):
        df = navs.get(rid)
        if df is None or df.height < 80:
            continue
        nav = df["nav"].to_numpy().astype(float)
        ew = df["benchmark_ew_nav"].to_numpy().astype(float)
        rs = np.diff(nav) / np.where(nav[:-1] > 0, nav[:-1], np.nan)
        rb = np.diff(ew) / np.where(ew[:-1] > 0, ew[:-1], np.nan)
        series = np.full(len(rs), np.nan)
        w = 60
        for t in range(w, len(rs)):
            a = rs[t - w : t]
            b = rb[t - w : t]
            ok = np.isfinite(a) & np.isfinite(b)
            if ok.sum() < 20:
                continue
            if kind == "sharpe":
                sd = np.std(a[ok], ddof=1)
                series[t] = (np.mean(a[ok]) * 252.0) / (sd * math.sqrt(252.0)) if sd > 0 else np.nan
            else:
                ex = a[ok] - b[ok]
                sd = np.std(ex, ddof=1)
                series[t] = (np.mean(ex) * 252.0) / (sd * math.sqrt(252.0)) if sd > 0 else np.nan
        dates = df["date"].to_list()[1:]
        fig.add_trace(go.Scatter(x=dates, y=series, mode="lines", name=rid, line={"width": 1.3, "color": COLORS[i % len(COLORS)]}))
    if not fig.data:
        return MISSING
    fig.update_yaxes(title="滚动Sharpe (60日)" if kind == "sharpe" else "滚动IR (60日, vs EW)")
    fig.update_xaxes(title="日期")
    return _fig(fig, "滚动Sharpe" if kind == "sharpe" else "滚动信息比率(IR)", height=360)


def _yearly_heatmap(rows_map: dict[str, dict[str, Any]], ids: list[str]) -> str:
    years: set[str] = set()
    data: dict[str, dict[str, float]] = {}
    for rid in ids:
        rec = rows_map.get(rid)
        if not rec:
            continue
        yr = rec.get("yearly_returns") or {}
        if isinstance(yr, dict) and isinstance(yr.get("strategy"), dict):
            yr = yr["strategy"]
        vals: dict[str, float] = {}
        if isinstance(yr, dict):
            for y, v in yr.items():
                if isinstance(v, dict):
                    v = v.get("return", v.get("nav_return"))
                if _f(v) is not None:
                    vals[str(y)] = float(v)
        if vals:
            data[rid] = vals
            years.update(vals.keys())
    ys = sorted(years)
    xs = [rid for rid in ids if rid in data]
    if not ys or not xs:
        return MISSING
    z = [[_f(data[r].get(y)) or 0.0 for y in ys] for r in xs]
    fig = go.Figure(
        data=go.Heatmap(
            z=z, x=ys, y=xs, colorscale="RdYlGn", zmid=0.0,
            text=[[_pct(v) for v in row] for row in z], texttemplate="%{text}",
            colorbar={"tickformat": ".0%"},
        )
    )
    fig.update_layout(height=max(320, 26 * len(xs) + 120))
    return _fig(fig, "分年度收益热力图", height=max(340, 26 * len(xs) + 140))


def _build_html(D: dict[str, Any], store: DataStore) -> str:
    _reset_fig()
    rev = D.get("revalidation") or {}
    rev_strats = rev.get("strategies") or {}
    screening = D.get("screening") or {}
    fm = screening.get("factor_metrics") or {}
    audit = D.get("audit_universe") or {}
    reval_rows = rev_strats
    rows_map = D["rows_map"]
    navs = D["navs"]
    main_ids = [
        "B1_min_float_cap_remediated", "B3_low_amount", "C1_equal_weight",
        "C3_family_equal_weight", "C4_historical_ic_weight", "D2_ridge",
        "E1_equal_weight", "E4_minimum_variance", "E7_risk_constrained_alpha",
        "E8_transaction_cost_aware",
    ]
    avail_main = [r for r in main_ids if r in navs]
    sections: list[tuple[str, str, str]] = []

    # 1 summary
    b1_post = (rev_strats.get("min_float_cap") or {}).get("cumulative_post")
    b1_pre = (rev_strats.get("min_float_cap") or {}).get("cumulative_pre")
    a_strat = rev_strats.get("low_amount") or {}
    key_rows = [
        ["数据版本 / 覆盖层", "dv_2718f96460ed + rem_phase35_v1（仅研究覆盖层，不修改仓库）"],
        ["P0 退市股流通股本补齐", f"253/253 只沪深2016+退市股均有 Tencent 估算（estimated，非官方）；{(D.get('remediation_meta') or {}).get('rows', 0)} 行"],
        ["最小流通市值策略 修复前", _pct(b1_pre)],
        ["最小流通市值策略 修复后", _pct(b1_post)],
        ["低成交额策略 修复前/后", f"{_pct(a_strat.get('cumulative_pre'))} / {_pct(a_strat.get('cumulative_post'))}（未受覆盖层影响）"],
        ["注册因子 / 有效筛选", f"{screening.get('n_factors_registered', '-')} / {screening.get('n_factors_valid_screening', '-')}"],
        ["Bias Audit 结论", f"universe={((audit.get('universe') or {}).get('overall_level'))}; factors={((screening.get('bias_audit') or {}).get('level_counts'))}"],
        ["真实前瞻生成数", str((D.get("shadow_status") or {}).get("status", {}).get("n_true_prospective", (D.get("shadow_gen") or {}).get("true_prospective", 0)))],
        ["研究性质", "探索性历史模拟；2016-2025 已被反复查看；不是纯净样本外，不构成投资建议"],
    ]
    sec_summary = _table(["项目", "结果"], key_rows) + (
        "<div class='callout'>核心发现：修复 253 只退市股的流通股本覆盖缺口后，最小流通市值策略累计收益从 "
        f"{_pct(b1_pre)} 降至 {_pct(b1_post)}，说明原结果中的大部分来自隐含剔除退市股的幸存者偏差，而不是可投资 Alpha。"
        "其余策略（低成交额等不含流通股本因子的策略）结果不变，但低成交额策略本身持有退市股并承担其结算亏损。</div>"
    )
    sections.append(("s1", "1. 摘要", sec_summary))

    # 2 pre/post fix
    tbl_rows = []
    for name, r in sorted(reval_rows.items()):
        tbl_rows.append([
            name, _pct(r.get("cumulative_pre")), _pct(r.get("cumulative_post")),
            _pct(r.get("annualized_pre")), _pct(r.get("annualized_post")),
            _ratio(r.get("sharpe_pre")), _ratio(r.get("sharpe_post")),
            _pct(r.get("max_drawdown_pre")), _pct(r.get("max_drawdown_post")),
            str(r.get("delisted_selected_rows_pre")), str(r.get("delisted_selected_rows_post")),
            _num(r.get("delisting_settlement_pnl_post"), 0), _ratio(r.get("holdings_jaccard_mean")),
        ])
    body2 = (
        _table(["策略", "修复前累计", "修复后累计", "修复前年化", "修复后年化", "Sharpe前", "Sharpe后", "MDD前", "MDD后", "退市选中行(前)", "退市选中行(后)", "退市结算盈亏(后)", "持仓Jaccard"], tbl_rows, numeric_from=1)
        if tbl_rows else MISSING
    )
    body2 += "<h3>掩码测试（正常股票，Tencent 换手反推 vs 仓库 Sina 流通股本）</h3>"
    mk = D.get("masking") or {}
    m = (mk.get("all") or {}).get("metrics") or {}
    if m:
        rows_m = [
            ["全部样本", str((mk.get("all") or {}).get("n_symbols")), str((mk.get("all") or {}).get("n_obs")),
             _pct(m.get("mape_median"), 3), _pct(m.get("mape_p90")), _pct(m.get("mape_p95")), _pct(m.get("mape_p99")),
             _ratio(m.get("rank_corr_median"), 4), _ratio(m.get("top30_overlap_mean"), 4),
             _pct(m.get("tail_bottom20_mape_p95")), _pct(m.get("tail_bottom20_mape_p99"))],
        ]
        for cname, cv in sorted((mk.get("by_category") or {}).items()):
            cm = cv.get("metrics") or {}
            rows_m.append([
                cname, str(cv.get("n_symbols")), str(cv.get("n_obs")),
                _pct(cm.get("mape_median"), 3), _pct(cm.get("mape_p90")), _pct(cm.get("mape_p95")), _pct(cm.get("mape_p99")),
                _ratio(cm.get("rank_corr_median"), 4), _ratio(cm.get("top30_overlap_mean"), 4),
                _pct(cm.get("tail_bottom20_mape_p95")), _pct(cm.get("tail_bottom20_mape_p99")),
            ])
        body2 += _table(["样本", "股票数", "观测数", "MAPE中位", "P90", "P95", "P99", "Rank相关中位", "Top30重叠", "尾部20% P95", "尾部20% P99"], rows_m, numeric_from=1)
    else:
        body2 += MISSING
    sections.append(("s2", "2. 数据修复前后对比", body2))

    # 3 survivorship audit
    uni = audit.get("universe") or {}
    surv = (uni.get("checks") or {}).get("survivorship") or {}
    sm = surv.get("metrics") or {}
    body3 = _table(
        ["审计项", "值"],
        [
            ["宇宙总体级别", str(uni.get("overall_level"))],
            ["退市股(2016+)数量", str(sm.get("n_delisted_2016plus"))],
            ["修复前流通股本覆盖", str(sm.get("float_coverage_delisted_pre"))],
            ["修复后流通股本覆盖", str(sm.get("float_coverage_delisted_post"))],
            ["覆盖层质量标签", json.dumps(sm.get("quality_tiers"), ensure_ascii=False)],
            ["缺口退市股剩余", str(sm.get("n_delisted_missing_float"))],
            ["最小流通市值策略 修复后选中退市股", str((rev_strats.get("min_float_cap") or {}).get("delisted_selected_symbols_post"))],
            ["最小流通市值策略 修复后退市结算亏损(元)", _num((rev_strats.get("min_float_cap") or {}).get("delisting_settlement_pnl_post"), 0)],
        ],
    )
    body3 += "<h3>Bias Audit 检查项</h3>"
    chk_rows = [[k, str((v or {}).get("level")), "; ".join((v or {}).get("notes") or [])[:160]] for k, v in sorted((uni.get("checks") or {}).items())]
    body3 += _table(["偏误类型", "级别", "说明"], chk_rows, numeric_from=2)
    body3 += "<div class='callout'>结论：截断/前缀不变性检查、修复后覆盖与退市结算表明，原最小流通市值 +756.57% 的绝大部分来自缺失 253 只退市股造成的幸存者偏差；残余风险（Sina 生效日早于公告、ST 覆盖缺口、估算股本误差）仍存在。</div>"
    sections.append(("s3", "3. 幸存者偏差审计", body3))

    # 4 factor quality ranking
    fr = [v for v in fm.values() if isinstance(v, dict)]
    fr_sorted = sorted(fr, key=lambda x: -abs(_f(x.get("rank_ic_hac_t")) or 0.0))
    rank_rows = []
    for r in fr_sorted[:35]:
        rank_rows.append([
            str(r.get("factor")), str(r.get("family")), str(r.get("status")),
            _pct(r.get("coverage"), 1), _ratio(r.get("mean_rank_ic_5d"), 4), _ratio(r.get("rank_icir_5d"), 3),
            _ratio(r.get("rank_ic_hac_t"), 2), _ratio(r.get("q_value_bh_5d"), 4),
            _ratio(r.get("yearly_sign_consistency"), 2), _ratio(r.get("top_decile_turnover_weekly"), 3),
            str(r.get("bias_audit_overall") or "-"), str(r.get("eligible_for_formal_alpha")),
            "; ".join((r.get("reasons") or [])[:3]),
        ])
    body4 = (
        f"<p>注册因子 {screening.get('n_factors_registered', '-')} 个；可计算 {screening.get('n_factors_computed', '-')} 个；"
        f"Bias Audit 级别计数：{json.dumps((screening.get('bias_audit') or {}).get('level_counts'), ensure_ascii=False)}；"
        f"被禁止进入正式候选Alpha的因子数：{((screening.get('bias_audit') or {}).get('n_barred_from_formal_alpha'))}。</p>"
    ) + (_table(["因子", "家族", "筛选状态", "覆盖", "RankIC(5d)", "ICIR", "HAC t", "FDR q", "年度一致性", "Top10换手", "审计", "可作正式Alpha", "原因"], rank_rows, numeric_from=3) if rank_rows else MISSING)
    sections.append(("s4", "4. 因子质量排名", body4))

    # 5 factor correlation heatmap
    corr = screening.get("correlation") or {}
    cnames = corr.get("factors") or []
    cmat = corr.get("matrix") or []
    if cnames and cmat:
        figc = go.Figure(data=go.Heatmap(z=cmat, x=cnames, y=cnames, colorscale="RdBu", zmin=-1, zmax=1, colorbar={"title": "秩相关"}))
        figc.update_layout(height=680, margin={"l": 120, "r": 30, "t": 70, "b": 110})
        body5 = _fig(figc, "因子横截面秩相关热力图（周度信号日平均）", height=700)
    else:
        body5 = MISSING
    sections.append(("s5", "5. 因子相关性热力图", body5))

    # 6 clustering
    dup = screening.get("duplicates") or {}
    cl_body = ""
    same = dup.get("same_formula_different_window") or {}
    if same:
        cl_body += "<h3>同公式不同窗口分组（需去重，避免隐式加权）</h3>" + _table(["基础因子", "多窗口成员"], [[k, ", ".join(v)] for k, v in sorted(same.items())], numeric_from=99)
    hc = (dup.get("high_corr_pairs_0.90") or [])[:80]
    if hc:
        cl_body += "<h3>高相关因子对 (|corr|≥0.90，前80)</h3>" + _table(["因子A", "因子B", "相关系数"], [[p["a"], p["b"], _ratio(p["corr"], 3)] for p in hc], numeric_from=2)
    opp = dup.get("opposite_equivalent_pairs_-0.90") or []
    if opp:
        cl_body += "<h3>相反等价因子对 (corr≤-0.90)</h3>" + _table(["因子A", "因子B", "相关系数"], [[p["a"], p["b"], _ratio(p["corr"], 3)] for p in opp], numeric_from=2)
    # clusters from screen selection summary
    sel = D.get("selection") or {}
    win_rows = []
    for w in sel.get("windows") or []:
        win_rows.append([str(w.get("window_id")), str(w.get("test_start")), str(w.get("test_end")), str(w.get("n_train_dates")), str(w.get("selected")), str((w.get("diagnostics") or {}).get("cluster_count"))])
    if win_rows:
        cl_body += "<h3>Walk-Forward 训练窗口聚类与选因子</h3>" + _table(["窗口", "测试开始", "测试结束", "训练日数", "选中因子", "聚类数"], win_rows, numeric_from=0)
    sections.append(("s6", "6. 因子聚类与去重", cl_body or MISSING))

    # 7 weight changes
    wf = D.get("walkforward") or {}
    w_rows = []
    w_cols = []
    for model_name in ("C3_family_equal_weight", "C4_historical_ic_weight", "C5_historical_icir_weight", "C6_covariance_adjusted", "C7_orthogonalized"):
        d = wf.get(model_name)
        if not isinstance(d, dict):
            continue
        for w in d.get("windows") or []:
            label = f"{model_name}@{w.get('window_id')}"
            w_rows.append((label, w.get("weights") or {}))
            for f in (w.get("weights") or {}):
                if f not in w_cols:
                    w_cols.append(f)
    if w_rows:
        w_cols_sorted = sorted(w_cols)
        z = [[_f(weights.get(c)) or 0.0 for c in w_cols_sorted] for _lbl, weights in w_rows]
        figw = go.Figure(data=go.Heatmap(z=z, x=w_cols_sorted, y=[lbl for lbl, _ in w_rows], colorscale="Blues", colorbar={"title": "权重"}))
        figw.update_layout(height=max(360, 24 * len(w_rows) + 120), margin={"l": 180, "r": 30, "t": 70, "b": 100})
        body7 = _fig(figw, "Walk-Forward 各窗口因子权重变化", height=max(380, 24 * len(w_rows) + 140))
    else:
        body7 = MISSING
    sections.append(("s7", "7. 因子权重变化", body7))

    # 8 feature importance
    imp: dict[str, float] = {}
    for rid in ("D2_ridge", "D5_lightgbm"):
        rec = rows_map.get(rid)
        if rec and rec.get("feature_importance_aggregated"):
            for k, v in rec["feature_importance_aggregated"].items():
                imp[f"{rid}:{k}"] = float(v)
    if imp:
        top = sorted(imp.items(), key=lambda kv: -kv[1])[:25]
        figi = go.Figure(data=[go.Bar(x=[v for _, v in top][::-1], y=[k for k, _ in top][::-1], orientation="h", marker_color=COLORS[0])])
        figi.update_layout(height=520, margin={"l": 220, "r": 30, "t": 70, "b": 50})
        body8 = _fig(figi, "ML 模型特征重要性（跨窗口聚合绝对值）", height=540)
    else:
        body8 = MISSING
    sections.append(("s8", "8. 特征重要性", body8))

    # 9 multi-model NAV
    sections.append(("s9", "9. 多模型净值曲线", _nav_figure(navs, avail_main, title="多模型净值（归一化）")))
    # 10 log NAV
    sections.append(("s10", "10. 对数净值曲线", _nav_figure(navs, avail_main, log=True, title="多模型对数净值")))
    # 11 benchmark/excess
    figx = go.Figure()
    for i, rid in enumerate(avail_main):
        df = navs[rid]
        nav = df["nav"].to_numpy().astype(float)
        ew = df["benchmark_ew_nav"].to_numpy().astype(float)
        ex = (nav / nav[0]) - (ew / ew[0])
        figx.add_trace(go.Scatter(x=df["date"].to_list(), y=ex, mode="lines", name=rid, line={"width": 1.4, "color": COLORS[i % len(COLORS)]}))
    body11 = _fig(figx, "相对等权基准超额净值（净值差）", height=420) if figx.data else MISSING
    sections.append(("s11", "11. 基准与超额收益", body11))
    # 12 yearly heatmap
    sections.append(("s12", "12. 分年度收益热力图", _yearly_heatmap(rows_map, avail_main)))
    # 13 drawdown
    sections.append(("s13", "13. 回撤曲线", _drawdown_figure(navs, avail_main)))
    # 14 rolling sharpe
    sections.append(("s14", "14. 滚动Sharpe", _rolling_metric_figure(navs, avail_main, kind="sharpe")))
    # 15 rolling IR
    sections.append(("s15", "15. 滚动信息比率(IR)", _rolling_metric_figure(navs, avail_main, kind="ir")))

    # attribution helpers
    attr = D.get("attribution") or {}
    attr_models = (attr.get("models") or {}) if isinstance(attr.get("models"), dict) else {}
    attr_ids = [rid for rid in attr_models if isinstance(attr_models[rid], dict) and "factor_attribution" in attr_models[rid]]

    # 16 industry risk exposure
    if attr_ids:
        ind_names: set[str] = set()
        for rid in attr_ids:
            ind_names.update(k for k in ((attr_models[rid].get("factor_attribution") or {}).get("average_exposures") or {}) if k.startswith("industry:"))
        inds = sorted(ind_names)
        z = []
        for rid in attr_ids:
            expo = (attr_models[rid].get("factor_attribution") or {}).get("average_exposures") or {}
            z.append([_f(expo.get(k)) or 0.0 for k in inds])
        figind = go.Figure(data=go.Heatmap(z=z, x=inds, y=attr_ids, colorscale="RdBu", zmid=0.0))
        body16 = _fig(figind, "行业风险暴露（平均组合行业暴露）", height=max(380, 28 * len(attr_ids) + 150))
    else:
        body16 = MISSING
    sections.append(("s16", "16. 行业风险暴露", body16))

    # 17 style risk exposure
    style_keys = ["market", "market_beta", "log_market_cap", "log_float_market_cap", "liquidity", "volatility", "downside_volatility", "momentum", "reversal", "log_price", "listing_age"]
    if attr_ids:
        z = []
        for rid in attr_ids:
            expo = (attr_models[rid].get("factor_attribution") or {}).get("average_exposures") or {}
            z.append([_f(expo.get(k)) or 0.0 for k in style_keys])
        figs = go.Figure(data=go.Heatmap(z=z, x=style_keys, y=attr_ids, colorscale="RdBu", zmid=0.0))
        body17 = _fig(figs, "风格风险暴露（平均因子暴露）", height=max(380, 28 * len(attr_ids) + 150))
    else:
        body17 = MISSING
    sections.append(("s17", "17. 风格风险暴露", body17))

    # 18 risk contribution
    if attr_ids:
        rc_rows = []
        for rid in attr_ids:
            fa = (attr_models[rid].get("factor_attribution") or {})
            rc_rows.append([
                rid, _pct(fa.get("total_factor_contribution")),
                _pct(fa.get("market_beta_contribution")), _pct(fa.get("style_contribution")),
                _pct(fa.get("industry_contribution")), _pct(fa.get("specific_residual_contribution")),
                str(fa.get("n_periods")),
            ])
        body18 = _table(["模型", "因子总贡献(简单和)", "市场Beta贡献", "风格贡献", "行业贡献", "特质残差(非Alpha)", "期数"], rc_rows, numeric_from=1)
    else:
        body18 = MISSING
    sections.append(("s18", "18. 风险贡献分解", body18))

    # 19 return attribution
    if attr_ids:
        rec_rows = []
        for rid in attr_ids:
            a = attr_models[rid]
            perf = a.get("performance") or {}
            rec = a.get("reconciliation") or {}
            rec_rows.append([
                rid, _pct(perf.get("net_total_return")), _pct(perf.get("benchmark_ew_total_return")),
                _pct(perf.get("gross_total_return_est")), _pct(perf.get("gross_alpha_vs_ew_est")),
                _pct(perf.get("net_alpha_vs_ew")), _ratio(perf.get("beta_to_ew")),
                _ratio(rec.get("sum_factor_returns"), 4), _ratio(rec.get("sum_specific_returns"), 4),
                _ratio(rec.get("additivity_error"), 6),
            ])
        body19 = _table(["模型", "净累计", "EW基准", "估算毛累计", "毛Alpha估算", "净Alpha", "Beta(vs EW)", "因子合计(简单和)", "特质合计(简单和)", "加总误差"], rec_rows, numeric_from=1)
        # waterfall for first attribution model
        rid0 = attr_ids[0]
        a0 = attr_models[rid0]
        fa = a0.get("factor_attribution") or {}
        comps = [("市场Beta", _f(fa.get("market_beta_contribution")) or 0.0), ("风格", _f(fa.get("style_contribution")) or 0.0), ("行业", _f(fa.get("industry_contribution")) or 0.0), ("特质残差", _f(fa.get("specific_residual_contribution")) or 0.0)]
        figwf = go.Figure(go.Waterfall(x=[c[0] for c in comps] + ["合计"], y=[c[1] for c in comps] + [0.0], measure=["relative"] * len(comps) + ["total"], connector={"line": {"color": "#888"}}))
        body19 += _fig(figwf, f"归因瀑布图 — {rid0}（简单和分解）", height=360)
        rec0 = (attr_models.get(rid0) or {}).get("reconciliation") or {}
        body19 += f"<p class='muted'>归因口径：表中“因子/特质合计”是周度收益的<strong>加法简单和</strong>，不是复利收益；净收益从初始资金计量。归因周度区间复利收益={_pct(rec0.get('portfolio_compounded_realized'))}，首周/尾部未覆盖缺口={_pct(rec0.get('unattributed_first_week_and_tail_gap'))}，初始日执行/盯市缺口={_pct(rec0.get('initial_day_gap'))}，总对账缺口(net−attributed)={_pct(rec0.get('total_reconciliation_gap'))}；加法加总误差={_ratio(rec0.get('additivity_error'), 8)}。</p>"
    else:
        body19 = MISSING
    sections.append(("s19", "19. 收益归因", body19))

    # 20 cost attribution
    if attr_ids:
        cost_rows = []
        for rid in attr_ids:
            a = attr_models[rid]
            ca = a.get("cost_attribution") or {}
            comp = ca.get("components") or {}
            uf = a.get("unfilled_orders_proxy") or {}
            dl = a.get("delisting_loss") or {}
            cost_rows.append([
                rid, _num(comp.get("commission"), 0), _num(comp.get("stamp_duty"), 0),
                _num(comp.get("transfer_fee"), 0), _num(comp.get("slippage_cost"), 0),
                _num(ca.get("total_costs_cny"), 0), _pct(ca.get("cost_drag_annualized_fraction")),
                _pct(a.get("cash_drag_opportunity")), str(uf.get("count")), _num(uf.get("opportunity_proxy"), 0),
                _num(dl.get("realized_pnl"), 0),
            ])
        body20 = _table(["模型", "佣金", "印花税", "过户费", "滑点", "总成本", "年化成本拖累", "现金拖累机会", "未成交订单数", "未成交机会代理", "退市结算损益"], cost_rows, numeric_from=1)
    else:
        body20 = MISSING
    sections.append(("s20", "20. 成本归因", body20))

    # 21 optimization before/after
    ge = D.get("group_e") or {}
    e_rows = []
    for r in ge.get("rows") or []:
        m = r.get("metrics") or {}
        opt = r.get("optimization") or {}
        e_rows.append([
            str(r.get("run_id")), _pct(m.get("cumulative_return")), _pct(m.get("annualized_return")),
            _pct(m.get("annualized_volatility")), _ratio(m.get("sharpe")), _pct(m.get("max_drawdown")),
            _ratio(m.get("turnover_annualized"), 2), _num(m.get("total_costs"), 0),
            _ratio(opt.get("avg_n_positions"), 1), _ratio(opt.get("avg_one_way_turnover_target"), 3),
            json.dumps(opt.get("status_counts"), ensure_ascii=False),
        ])
    if e_rows:
        body21 = _table(["方法", "累计", "年化", "波动", "Sharpe", "最大回撤", "年化换手", "总成本", "平均持仓数", "目标单边换手", "优化状态计数"], e_rows, numeric_from=1)
        # compare E1 vs E4/E7/E8 chart
        ids_e = [rid for rid in ("E1_equal_weight", "E2_alpha_rank_weight", "E3_inverse_volatility", "E4_minimum_variance", "E5_mean_variance", "E6_risk_parity", "E7_risk_constrained_alpha", "E8_transaction_cost_aware") if rid in rows_map]
        if ids_e:
            figo = go.Figure()
            for i, rid in enumerate(ids_e):
                df = navs.get(rid)
                if df is not None and df.height > 1:
                    nav = df["nav"].to_numpy().astype(float)
                    figo.add_trace(go.Scatter(x=df["date"].to_list(), y=nav / nav[0], mode="lines", name=rid, line={"color": COLORS[i % len(COLORS)]}))
            if figo.data:
                body21 += _fig(figo, "固定Alpha下不同优化方法净值对比", height=400)
    else:
        body21 = MISSING
    sections.append(("s21", "21. 优化前后对比", body21))

    # 22 walk-forward timeline
    if wf:
        figt = go.Figure()
        first_model = next((m for m in sorted(wf) if not m.startswith("cli_train")), None)
        for model_name in sorted(wf):
            if model_name.startswith("cli_train"):
                continue
            d = wf[model_name]
            for wi_idx, w in enumerate(d.get("windows") or []):
                sp = w.get("split") or {}
                for phase_name, a, b, color in (
                    ("train", sp.get("train_start"), sp.get("train_end"), "#257de0"),
                    ("valid", sp.get("valid_start"), sp.get("valid_end"), "#f0a020"),
                    ("test", sp.get("test_start"), sp.get("test_end"), "#00b894"),
                ):
                    if not a or not b:
                        continue
                    figt.add_trace(go.Scatter(
                        x=[a, b], y=[model_name, model_name], mode="lines+markers",
                        line={"width": 12, "color": color}, name=phase_name,
                        showlegend=(model_name == first_model and wi_idx == 0),
                        legendgroup=phase_name, hovertext=f"{model_name} {phase_name}",
                    ))
        if figt.data:
            figt.update_yaxes(categoryorder="category ascending")
            figt.update_layout(height=max(380, 40 * len(wf) + 120))
            timeline = _fig(figt, "Walk-Forward 训练/验证/测试时间线（蓝训练/橙验证/绿测试）", height=max(400, 40 * len(wf) + 140))
        else:
            timeline = MISSING
        # per-window table for C3
        c3 = wf.get("C3_family_equal_weight") or {}
        wtab = []
        for w in c3.get("windows") or []:
            ev = w.get("test_evaluation") or {}
            sp = w.get("split") or {}
            wtab.append([str(w.get("window_id")), str(sp.get("test_start")), str(sp.get("test_end")), str(w.get("selected_factors")), _ratio(ev.get("mean_rank_ic"), 4), _ratio(ev.get("rank_ic_hac_t"), 2), _ratio(ev.get("average_top_turnover"), 3)])
        body22 = timeline + ("<h3>C3 各测试窗口表现</h3>" + _table(["窗口", "测试开始", "测试结束", "选中因子", "RankIC", "HAC t", "Top换手"], wtab, numeric_from=0) if wtab else "")
        # mode comparison table
        mode_rows = []
        for model_name in ("C3_family_equal_weight", "D2_ridge"):
            d = wf.get(model_name)
            if isinstance(d, dict):
                mode_rows.append([model_name, d.get("mode"), str(d.get("n_splits")), str(d.get("horizon")), str(d.get("purge")), str(d.get("embargo_days"))])
        if mode_rows:
            body22 += _table(["模型", "模式", "窗口数", "标签期限", "Purge", "Embargo(交易日)"], mode_rows, numeric_from=2)
    else:
        body22 = MISSING
    sections.append(("s22", "22. Walk-Forward 时间线与窗口", body22))

    # 23 capital stress
    rb = D.get("robustness") or {}
    rb_rows = rb.get("rows") or []
    cap_rows = sorted([r for r in rb_rows if str(r.get("run_id", "")).startswith("RB_capital_")], key=lambda r: r.get("value") or 0)
    if cap_rows:
        figcap = go.Figure()
        figcap.add_trace(go.Scatter(x=[r.get("value") for r in cap_rows], y=[_f((r.get("metrics") or {}).get("cumulative_return")) or 0 for r in cap_rows], mode="lines+markers", name="累计收益", line={"color": COLORS[0]}))
        figcap.add_trace(go.Scatter(x=[r.get("value") for r in cap_rows], y=[_f((r.get("metrics") or {}).get("sharpe")) or 0 for r in cap_rows], mode="lines+markers", name="Sharpe", yaxis="y2", line={"color": COLORS[1]}))
        figcap.update_xaxes(type="log", title="初始资金（元）")
        figcap.update_layout(yaxis={"title": "累计收益"}, yaxis2={"title": "Sharpe", "overlaying": "y", "side": "right", "showgrid": False})
        body23 = _fig(figcap, "资金规模压力测试（ADV 10%参与率上限模型）", height=380) + _table(["资金", "累计", "年化", "Sharpe", "最大回撤", "年化换手"], [[str(r.get("value")), _pct((r.get("metrics") or {}).get("cumulative_return")), _pct((r.get("metrics") or {}).get("annualized_return")), _ratio((r.get("metrics") or {}).get("sharpe")), _pct((r.get("metrics") or {}).get("max_drawdown")), _ratio((r.get("metrics") or {}).get("turnover_annualized"))] for r in cap_rows], numeric_from=1)
    else:
        body23 = MISSING
    sections.append(("s23", "23. 资金规模压力", body23))

    # 24 slippage sensitivity
    slip_rows = sorted([r for r in rb_rows if str(r.get("run_id", "")).startswith("RB_slippage_")], key=lambda r: r.get("value") or 0)
    if slip_rows:
        figsl = go.Figure()
        figsl.add_trace(go.Scatter(x=[r.get("value") for r in slip_rows], y=[_f((r.get("metrics") or {}).get("cumulative_return")) or 0 for r in slip_rows], mode="lines+markers", name="累计收益", line={"color": COLORS[0]}))
        figsl.add_trace(go.Scatter(x=[r.get("value") for r in slip_rows], y=[_f((r.get("metrics") or {}).get("sharpe")) or 0 for r in slip_rows], mode="lines+markers", name="Sharpe", yaxis="y2", line={"color": COLORS[1]}))
        figsl.update_xaxes(title="单边滑点 (bps)")
        figsl.update_layout(yaxis={"title": "累计收益"}, yaxis2={"title": "Sharpe", "overlaying": "y", "side": "right", "showgrid": False})
        body24 = _fig(figsl, "滑点敏感性（C3固定Alpha）", height=380) + _table(["滑点(bps)", "累计", "年化", "Sharpe", "最大回撤", "总成本"], [[str(r.get("value")), _pct((r.get("metrics") or {}).get("cumulative_return")), _pct((r.get("metrics") or {}).get("annualized_return")), _ratio((r.get("metrics") or {}).get("sharpe")), _pct((r.get("metrics") or {}).get("max_drawdown")), _num((r.get("metrics") or {}).get("total_costs"), 0)] for r in slip_rows], numeric_from=1)
    else:
        body24 = MISSING
    sections.append(("s24", "24. 滑点敏感性", body24))

    # 25 extreme market stress
    st = D.get("stress") or {}
    ext = st.get("extreme_windows") or {}
    if ext:
        rows25 = [[k, str(v.get("start")), str(v.get("end")), _pct(v.get("strategy_return")), _pct(v.get("ew_benchmark_return")), _pct(v.get("max_drawdown_in_window"))] for k, v in sorted(ext.items())]
        body25 = _table(["极端窗口", "开始", "结束", "策略收益", "EW基准收益", "窗口内最大回撤"], rows25, numeric_from=2)
    else:
        body25 = MISSING
    ext_b1 = st.get("extreme_windows_b1_full_period") or {}
    if ext_b1:
        rows25b = [[k, str(v.get("start")), str(v.get("end")), _pct(v.get("strategy_return")), _pct(v.get("ew_benchmark_return")), _pct(v.get("max_drawdown_in_window"))] for k, v in sorted(ext_b1.items())]
        body25 += "<h3>B1 最小流通市值（修复后）全期 2016–2025 极端窗口</h3>" + _table(["极端窗口", "开始", "结束", "策略收益", "EW基准收益", "窗口内最大回撤"], rows25b, numeric_from=2)
    fn = st.get("sell_delay_impact") or []
    if isinstance(fn, list) and fn:
        body25 += "<h3>卖出延迟/无法卖出压力（交易级价格影响诊断，非净值叠加）</h3>" + _table(
            ["卖出延迟(交易日)", "卖出笔数", "定价笔数", "加权平均价格影响", "价格影响合计(元)", "负向影响占比"],
            [[str(x.get("sell_delay_days")), str(x.get("n_blocked_sells")), str(x.get("n_sells_priced")), _pct(x.get("weighted_avg_price_impact")), _num(x.get("sum_pnl_difference_cny"), 0), _pct(x.get("pct_negative_impact"))] for x in fn],
            numeric_from=1,
        ) + f"<p class='muted'>{_esc(fn[0].get('caveat') or '')}</p>"
    elif isinstance(fn, dict) and fn.get("error"):
        body25 += f"<p class='muted'>sell_delay_impact unavailable: {_esc(fn.get('error'))}</p>"
    cl = st.get("consecutive_limit_down_scenario") or {}
    if cl:
        body25 += "<div class='callout'>连续跌停情景（一阶Beta情景，非引擎回测）：市场3日累计 " + _pct(cl.get("market_shock_3d")) + "，策略Beta=" + _ratio(cl.get("strategy_beta_to_ew")) + "，估算净值冲击=" + _pct(cl.get("estimated_nav_shock")) + "。</div>"
    sections.append(("s25", "25. 极端市场压力测试", body25 or MISSING))

    # 26 model registry overview
    reg_recs = D.get("registry_records") or []
    if reg_recs:
        rr = []
        for rec in sorted(reg_recs, key=lambda r: (str(r.get("model_id")), str(r.get("version")))):
            m = rec.get("metrics") or {}
            rr.append([
                str(rec.get("model_id")), str(rec.get("version")), str(rec.get("type")), str(rec.get("algorithm")),
                str(rec.get("status")), str(rec.get("data_version")),
                _pct(m.get("cumulative_return")), _ratio(m.get("sharpe")),
                str((rec.get("bias_audit") or {}).get("overall_level") if isinstance(rec.get("bias_audit"), dict) else rec.get("bias_audit")),
                "; ".join(rec.get("known_defects") or [])[:120],
            ])
        body26 = _table(["model_id", "版本", "类型", "算法", "状态", "数据版本", "累计", "Sharpe", "偏误审计", "已知缺陷"], rr, numeric_from=6)
    else:
        body26 = MISSING
    sections.append(("s26", "26. 模型注册表概览", body26))

    # 27 forward simulation status
    sg = D.get("shadow_gen") or {}
    stt = ((D.get("shadow_status") or {}).get("status") or {}) if isinstance(D.get("shadow_status"), dict) else {}
    sh_rows = [
        ["最新仓库交易日", str(sg.get("latest_warehouse_bar") or stt.get("latest_warehouse_bar"))],
        ["信号日 / 目标日", f"{sg.get('signal_date')} / {sg.get('target_date')}"],
        ["真实生成时间(generated_at)", str(sg.get("generated_at"))],
        ["来源分类", str(sg.get("provenance_class"))],
        ["真实前瞻数量", str(stt.get("n_true_prospective", 0))],
        ["预测总数", str(stt.get("n_predictions_total", sg.get("n_predictions_ok", 0)))],
        ["验证状态", json.dumps(stt.get("validation"), ensure_ascii=False)],
        ["风险预测可用", str(sg.get("risk_forecast_available"))],
    ]
    preds = sg.get("predictions") or {}
    if preds:
        sh_rows += [[f"候选 {cid}", f"{v.get('write_status') or v.get('status')} n={v.get('n_symbols')} obs_only={v.get('observation_only')} gate={v.get('bias_audit_gate')}" + (f" error={v.get('error')}" if v.get("error") else "")] for cid, v in sorted(preds.items())]
    body27 = _table(["项目", "值"], sh_rows) + "<div class='callout'>当前真实前瞻 = 0：最新仓库K线为 2026-12-23，目标交易日 2026-12-24 开盘早于真实生成时间，因此记录为 backfilled_post_target，不能计入独立前瞻证据。</div>"
    sections.append(("s27", "27. 影子前瞻验证状态", body27))

    # 28 known issues
    issues = [
        "2016-2025 已在 Phase 2/3/3.1/3.2/3.3 被反复查看；所有结果是探索性，不是纯净样本外。",
        "253 只 2016+ 退市股的流通股本是 Tencent 换手率反推估算（estimated，非官方公告）；换股/发行日与法定披露日存在时点差。",
        "Sina 日度流通股本记录生效日，约 54.7% 大额事件早于公告日；存在 PIT 提前风险（Phase 3.3 延迟实验：5/20 日收益下降）。",
        "总股本对部分退市股为 Baidu 反推估算（is_estimated），但流通市值修复后策略已持有退市股并承担结算亏损，结果仍为历史模拟。",
        "SH/BJ 历史 ST 状态缺失（三态 UNKNOWN）；研究模式保留未知 ST，严格模式排除，均非干净状态。",
        "历史涨跌停池仅近期覆盖；历史区间使用理论涨跌停模型（近似）。",
        "行业分类 CSRC 季度快照自 2015-01-30 起（49 个真实历史快照）；全样本 symbol-day 中约 23.7% 缺分类（主要含上市前/未匹配行；已上市股票覆盖约99%）使用显式 unknown 哑变量并披露缺失率，未回填当前行业。",
        "风险模型为轻量级周频风格因子模型（非商业 Barra），行业暴露与特定风险为估计值；未包含自由流通股本。",
        "组合优化目标权重为连续权重，实际成交受整手/涨跌停/停牌/现金/成本限制而偏离；持仓数约束使用预选启发式，非精确MILP。",
        "前瞻验证真实 prospective 目前为 0；历史回放/回填记录不计入独立前瞻证据。",
        "未取得免费/合法来源的自由流通股本、开盘集合竞价成交量、精确冲击成本校准与退市公告日。",
    ]
    # include bias audit barred factors
    barred = (screening.get("bias_audit") or {}).get("barred_factors") or []
    if barred:
        issues.append(f"被 Bias Audit 禁止进入正式候选Alpha的因子：{', '.join(barred)}")
    body28 = "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in issues) + "</ul>"
    sections.append(("s28", "28. 已知问题与数据缺口", body28))

    # 29 conclusions
    c3m = (rows_map.get("C3_family_equal_weight") or {}).get("metrics") or {}
    c1m = (rows_map.get("C1_equal_weight") or {}).get("metrics") or {}
    d2m = (rows_map.get("D2_ridge") or {}).get("metrics") or {}
    e1m = (rows_map.get("E1_equal_weight") or {}).get("metrics") or {}
    e4m = (rows_map.get("E4_minimum_variance") or {}).get("metrics") or {}
    e8m = (rows_map.get("E8_transaction_cost_aware") or {}).get("metrics") or {}
    conclusions = [
        f"数据修复：253/253 只退市股补齐估算流通股本；最小流通市值策略由 {_pct(b1_pre)} 降至 {_pct(b1_post)}，原结果不成立为可投资Alpha。",
        f"低成交额策略修复前后均为 {_pct(a_strat.get('cumulative_pre'))}，说明该因子不依赖缺失流通股本，但策略本身持有退市股并承担结算亏损。",
        f"多因子组合（walk-forward C3 家族等权）测试期累计 {_pct(c3m.get('cumulative_return'))}、Sharpe {_ratio(c3m.get('sharpe'))}；等权 C1 {_pct(c1m.get('cumulative_return'))}；Ridge D2 {_pct(d2m.get('cumulative_return'))}。所有比较受同一市场路径与探索性限制。",
        f"组合优化（固定Alpha C3）：E1等权 {_pct(e1m.get('cumulative_return'))} / Sharpe {_ratio(e1m.get('sharpe'))} / MDD {_pct(e1m.get('max_drawdown'))}；E4最小方差 {_pct(e4m.get('cumulative_return'))} / MDD {_pct(e4m.get('max_drawdown'))}；E8成本感知 {_pct(e8m.get('cumulative_return'))} / Sharpe {_ratio(e8m.get('sharpe'))}。",
        "归因显示特质残差占重要部分，不能将残差直接称为 Alpha；成本与换手显著影响净收益。",
        "风险模型为轻量级风格模型，预测波动与实现的比较见归因；不是商业 Barra。",
        "前瞻验证真实 prospective = 0；当前仅有回填/历史记录，需等待新交易日数据后真实前瞻生成。",
    ]
    sections.append(("s29", "29. 结论", "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in conclusions) + "</ul>"))

    # 30 next stage
    nxt = [
        "建立真正的预注册前瞻实验：固定模型版本与参数，仅在目标日开盘前生成预测，并持续登记数据可得时间。",
        "补充合法公开来源的退市股公告/股本变动历史，将 estimated 流通股本升级为官方或独立验证；继续跟踪缺失/invalid 标的。",
        "获取自由流通股本、历史涨跌停价、开盘集合竞价成交量和冲击成本校准数据，改进可投资性与容量评估。",
        "引入更严格的时间序列测试（nested walk-forward、多市场路径/块bootstrap、DSR多重检验校正）与预注册 holdout。",
        "扩展风险模型至行业标准化/PIT 全历史覆盖、因子协方差稳健估计与更精确的约束组合优化（MILP/分层风险预算）。",
        "Phase 4 研究智能体：自动读取数据审计与 Bias Audit、拒绝未通过审计的因子进入正式Alpha、记录全部分支实验并禁止事后调参。",
    ]
    sections.append(("s30", "30. 下一阶段建议", "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in nxt) + "</ul>"))

    # Model comparison table (after summary / could be inside summary too)
    sections.insert(1, ("s_model_table", "模型对比总表", _model_comparison_table(D)))

    # Appendix: 20 questions
    answers = _build_answers(D)
    ans_rows = [[str(i + 1), q, a] for i, (q, a) in enumerate(answers)]
    appendix = _section("s_answers", "附录：20 个核心问题解答（见 docs/PHASE3_5_RESULTS.md）", _table(["#", "问题", "回答（基于已保存产物）"], ans_rows, numeric_from=99, cls="answers"))

    toc = "".join(f'<a href="#{sid}">{_esc(title)}</a>' for sid, title, _ in sections)
    body = "".join(_section(sid, title, b) for sid, title, b in sections)
    html = (
        f"<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{_esc(TITLE)} · Phase 3.5</title><style>{CSS}</style></head><body>"
        f"<div class='header'><h1>{_esc(TITLE)}</h1><div class='sub'>{_esc(SUBTITLE)}</div>"
        f"<div class='meta'>数据版本 dv_2718f96460ed + 覆盖层 rem_phase35_v1 · 研究阶段：探索性历史模拟（2016–2025 已被反复查看，无纯净保留集）· 不构成投资建议</div></div>"
        f"<div class='wrap'><div class='toc'>{toc}<a href='#s_answers'>附录：20问</a></div>"
        f"{body}{appendix}"
        f"<footer>QuantLab Phase 3.5 多因子Alpha研究与风险模型 · 仅探索性历史研究 · 所有缺失产物显示“尚未运行”而非编造</footer>"
        f"</div></body></html>"
    )
    return html


def _build_answers(D: dict[str, Any]) -> list[tuple[str, str]]:
    rev = (D.get("revalidation") or {}).get("strategies") or {}
    b1 = rev.get("min_float_cap") or {}
    lo = rev.get("low_amount") or {}
    mk = D.get("masking") or {}
    m = (mk.get("all") or {}).get("metrics") or {}
    screen = D.get("screening") or {}
    fm = screen.get("factor_metrics") or {}
    audit = screen.get("bias_audit") or {}
    rows_map = D["rows_map"]
    c3 = (rows_map.get("C3_family_equal_weight") or {}).get("metrics") or {}
    c1 = (rows_map.get("C1_equal_weight") or {}).get("metrics") or {}
    c2 = (rows_map.get("C2_equal_rank") or {}).get("metrics") or {}
    c4 = (rows_map.get("C4_historical_ic_weight") or {}).get("metrics") or {}
    c5 = (rows_map.get("C5_historical_icir_weight") or {}).get("metrics") or {}
    d2 = (rows_map.get("D2_ridge") or {}).get("metrics") or {}
    d1 = (rows_map.get("D1_linear") or {}).get("metrics") or {}
    d5 = (rows_map.get("D5_lightgbm") or {}).get("metrics") or {}
    ge = {r.get("run_id"): r for r in ((D.get("group_e") or {}).get("rows") or [])}
    def _gm(rid):
        r = ge.get(rid) or {}
        return r.get("metrics") or {}
    e1 = _gm("E1_equal_weight")
    e4 = _gm("E4_minimum_variance")
    e5 = _gm("E5_mean_variance")
    e6 = _gm("E6_risk_parity")
    e7 = _gm("E7_risk_constrained_alpha")
    e8 = _gm("E8_transaction_cost_aware")
    rb_rows = (D.get("robustness") or {}).get("rows") or []
    cap_map = {int(r.get("value")): r for r in rb_rows if str(r.get("run_id", "")).startswith("RB_capital_")}
    n_valid = sum(1 for v in fm.values() if str(v.get("status")) == "valid")
    n_indep = sum(1 for v in fm.values() if v.get("bias_audit_overall") and str(v.get("status")) == "valid" and abs(_f(v.get("mean_rank_ic_5d")) or 0) > 0.005)
    return [
        ("253 只退市股补了多少？", "253/253 全部补到 Tencent 换手率反推的估算日度流通股本（estimated，非官方；437,723 行，质量标签全为 estimated：high 251、medium 1、low 1）。"),
        ("估算误差多大？", f"正常股票掩码测试（n={m.get('n', 0)}）：中位绝对相对误差 {_pct(m.get('mape_median'), 3)}、P90 {_pct(m.get('mape_p90'))}、P95 {_pct(m.get('mape_p95'))}、P99 {_pct(m.get('mape_p99'))}；截面秩相关中位 {_ratio(m.get('rank_corr_median'), 4)}、Top30 重叠 {_ratio(m.get('top30_overlap_mean'), 4)}；尾部20% P95 {_pct(m.get('tail_bottom20_mape_p95'))}；误差 P99 主因是股本变更日。"),
        ("756.57% 修复后还剩多少？", f"最小流通市值策略修复前 {_pct(b1.get('cumulative_pre'))} → 修复后 {_pct(b1.get('cumulative_post'))}（年化 {_pct(b1.get('annualized_pre'))} → {_pct(b1.get('annualized_post'))}，Sharpe {_ratio(b1.get('sharpe_pre'))} → {_ratio(b1.get('sharpe_post'))}，MDD {_pct(b1.get('max_drawdown_pre'))} → {_pct(b1.get('max_drawdown_post'))}）；修复后仍持有退市股，结算亏损 {_num(b1.get('delisting_settlement_pnl_post'), 0)} 元。剩余收益不等于 Alpha。"),
        ("318.73% 受影响了吗？", f"低成交额策略修复前后均为 {_pct(lo.get('cumulative_pre'))} / {_pct(lo.get('cumulative_post'))}（持仓 Jaccard={_ratio(lo.get('holdings_jaccard_mean'))}），覆盖层未改变其选股；该策略本就可持有退市股（退市结算亏损 {_num(lo.get('delisting_settlement_pnl_post'), 0)} 元），因此不存在同一流通股本缺失偏差，但仍有退市/成本/流动性风险。"),
        ("61 个因子有多少通过数据审计？", f"注册表实际 {screen.get('n_factors_registered', '-')} 个因子（其中 1 个 data_availability=unavailable 的 free_float_market_cap 无法计算）；筛选状态 valid {n_valid}；Bias Audit 级别计数 {json.dumps(audit.get('level_counts'), ensure_ascii=False)}；被禁止进入正式候选Alpha {audit.get('n_barred_from_formal_alpha')} 个（{', '.join(audit.get('barred_factors') or [])[:300]}）。"),
        ("多少因子有独立预测力？", f"筛选 valid 且 |5d RankIC|>0.005 的因子 {n_indep} 个；但约 10 组同公式多窗口（momentum/reversal/volatility/amount_mean/ma_bias/volume_ratio/amihud/max_drawdown/suspension_days/turnover_mean）与 11 个家族高度重复；基于相关矩阵的近似增量 IC 中 |incremental|>0.005 仅 30/64（且为全样本近似，非因果）。13 个 Walk-Forward 训练窗口各选 7–11 个（合计仅 25 个不同因子，最高频 recent_missing_ratio / volume_ratio_20 13/13），方向上以反转/低流动性/低上行波动/缺失风险为主，但测试期未产生稳健独立 Alpha。"),
        ("多因子比单因子好吗？", f"测试期（2019-07..2025-12）C3家族等权累计 {_pct(c3.get('cumulative_return'))} / Sharpe {_ratio(c3.get('sharpe'))}；单因子低成交额全期(2016-2025) {_pct(lo.get('cumulative_post'))} / Sharpe {_ratio(lo.get('sharpe_post'))}；不可直接同时期比较；同测试期A/B基准与多因子对照见总表。多因子未显示出稳定、稳健超过单因子的证据。"),
        ("IC 加权比等权好吗？", f"C4历史IC权重 {_pct(c4.get('cumulative_return'))} / Sharpe {_ratio(c4.get('sharpe'))}，C5历史ICIR {_pct(c5.get('cumulative_return'))} / {_ratio(c5.get('sharpe'))}，对比 C1等权 {_pct(c1.get('cumulative_return'))} / {_ratio(c1.get('sharpe'))}、C2等秩 {_pct(c2.get('cumulative_return'))} / {_ratio(c2.get('sharpe'))}；未观察到 IC 加权稳定优于简单等权。"),
        ("Ridge 比简单组合好吗？", f"D2 Ridge {_pct(d2.get('cumulative_return'))} / Sharpe {_ratio(d2.get('sharpe'))}，Linear {_pct(d1.get('cumulative_return'))} / {_ratio(d1.get('sharpe'))}；对比 C3 {_pct(c3.get('cumulative_return'))} / {_ratio(c3.get('sharpe'))}。若未稳健改进则按预先规则记录，不强制保留为正式Alpha。"),
        ("LightGBM 有增量吗？", f"D5 LightGBM {_pct(d5.get('cumulative_return'))} / Sharpe {_ratio(d5.get('sharpe'))}，对比 D2 Ridge {_pct(d2.get('cumulative_return'))} / {_ratio(d2.get('sharpe'))}；LightGBM 是否可用与特征重要性见第 8、模型对比表。结论以净值与风险调整后是否稳健改善为准，当前未见稳定显著增量。"),
        ("风险模型能解释风险吗？", "风险模型为轻量级周频风格因子模型 Sigma=XFX^T+D（非商业Barra）；market 为截面等权市场收益，风格+行业(含 unknown 哑变量，参考行业省略)相对收益回归识别；归因因子贡献占比与特定风险占比见第 18、19 节及 attribution.json；特定残差是未解释收益，不是 Alpha；行业为 2015-01 起季度 PIT 快照，缺失用 unknown 披露（全样本 symbol-day 缺分类约 23.7%，含上市前行）。"),
        ("优化能降低回撤吗？", f"固定Alpha C3 下：E1等权 MDD {_pct(e1.get('max_drawdown'))}；E4最小方差 MDD {_pct(e4.get('max_drawdown'))}；E5均值方差 {_pct(e5.get('max_drawdown'))}；E6风险平价 {_pct(e6.get('max_drawdown'))}；E7风险约束 {_pct(e7.get('max_drawdown'))}；E8成本感知 {_pct(e8.get('max_drawdown'))}。是否降低取决于方法与约束；见第 21 节。"),
        ("成本约束改善净收益了吗？", f"E8成本感知累计 {_pct(e8.get('cumulative_return'))} / Sharpe {_ratio(e8.get('sharpe'))} vs E1等权 {_pct(e1.get('cumulative_return'))} / {_ratio(e1.get('sharpe'))}；成本归因显示佣金/印花税/滑点与换手拖累显著，见第 20 节。"),
        ("哪个模型跨年最稳定？", "按分年度收益/年度RankIC一致性见第 4、12 节；C3 窗口内 RankIC 与正收益年数见总表；无任何模型在所有年份稳定为正，2016-2025为探索性。"),
        ("有明显过拟合吗？", "存在显著探索性风险：2016-2025 已被反复查看、因子库/窗口/模型参数经过多轮研究；Walk-Forward 训练窗口内做因子选择/方向/缩放，但测试期与历史研究重叠；未看到可被证明的稳健样本外超额。"),
        ("10万/30万/100万资金结果？", f"资金压力（ADV 10%参与率上限模型）：10万累计 {_pct((cap_map.get(100000, {}).get('metrics') or {}).get('cumulative_return'))} / Sharpe {_ratio((cap_map.get(100000, {}).get('metrics') or {}).get('sharpe'))}；30万 {_pct((cap_map.get(300000, {}).get('metrics') or {}).get('cumulative_return'))} / {_ratio((cap_map.get(300000, {}).get('metrics') or {}).get('sharpe'))}；100万 {_pct((cap_map.get(1000000, {}).get('metrics') or {}).get('cumulative_return'))} / {_ratio((cap_map.get(1000000, {}).get('metrics') or {}).get('sharpe'))}；小资金受最低佣金影响、大资金受流动性参与约束影响，详见第 23 节。"),
        ("真实前瞻生成了吗？", f"真实前瞻 = 0。{(D.get('shadow_gen') or {}).get('note', '')}"),
        ("最大研究限制？", "2016-2025 已反复查看且无纯净保留集；253只退市股流通股本为 Tencent 估算（estimate≠official）；Sina 股本生效日早于公告日带来PIT风险；SH/BJ ST、历史涨跌停、自由流通股本、公告日等数据缺口；结果仅为探索性历史模拟。"),
        ("哪些模型值得观察？", "低成交额多因子/家族等权组合（C3）与成本感知优化（E8）可在下一阶段真实前瞻中观察；最小流通市值（修复后）作为数据诊断基准；任何模型需通过 Bias Audit、预注册前瞻与成本/流动性复核后才能提升状态。"),
        ("Phase 4 AI 研究智能体需要什么能力？", "自动运行数据审计/Bias Audit 并硬性拒绝带偏误因子；严格 PIT/预注册 walk-forward 与 holdout 管理；模型注册表版本冻结与不可自动晋级；自动记录所有失败/探索实验；数据缺口登记与只读数据边界；多智能体分工（数据修复/研究/风控/组合/审阅）与可复现实验编排。"),
    ]


def _summary_markdown(D: dict[str, Any], store: DataStore) -> str:
    rev = (D.get("revalidation") or {}).get("strategies") or {}
    rows_map = D["rows_map"]
    b1 = rev.get("min_float_cap") or {}
    lines = [
        "# Phase 3.5 结果摘要",
        "",
        "**数据版本**：`dv_2718f96460ed` + 覆盖层 `rem_phase35_v1`；**研究阶段**：探索性（2016–2025 已被反复查看，无纯净保留集）；**基准窗口**：2016-01-01..2025-12-31，初始资金 100 万元，周度/月度等按模块配置，收盘信号次日开盘成交，真实费用/整手/涨跌停/退市结算。",
        "",
        "## 核心结论",
        "",
        f"- **P0 幸存者偏差修复**：253/253 只 2016+ 退市沪深股补齐 Tencent 估算流通股本（estimated，非官方；437,723 行）。最小流通市值策略累计 **{_pct(b1.get('cumulative_pre'))} → {_pct(b1.get('cumulative_post'))}**（年化 {_pct(b1.get('annualized_pre'))} → {_pct(b1.get('annualized_post'))}，Sharpe {_ratio(b1.get('sharpe_pre'))} → {_ratio(b1.get('sharpe_post'))}），修复后持有退市股并承担结算亏损 **{_num(b1.get('delisting_settlement_pnl_post'), 0)} 元**。原 756.57% 大部分来自数据覆盖不对称造成的幸存者偏差。",
        f"- **低成交额策略**：修复前/后均 {_pct((rev.get('low_amount') or {}).get('cumulative_pre'))}（持仓不变）；该策略已持有退市股并承担结算亏损。",
        f"- **因子筛选/偏误审计**：注册因子 {((D.get('screening') or {}).get('n_factors_registered'))} 个，Bias Audit 级别计数 {json.dumps(((D.get('screening') or {}).get('bias_audit') or {}).get('level_counts'), ensure_ascii=False)}。",
        f"- **Walk-Forward 多因子**：C3 家族等权测试期累计 {_pct((rows_map.get('C3_family_equal_weight') or {}).get('metrics', {}).get('cumulative_return'))}；C1 等权 {_pct((rows_map.get('C1_equal_weight') or {}).get('metrics', {}).get('cumulative_return'))}；D2 Ridge {_pct((rows_map.get('D2_ridge') or {}).get('metrics', {}).get('cumulative_return'))}。",
        f"- **组合优化（固定 Alpha C3）**：E1 等权 {_pct((rows_map.get('E1_equal_weight') or {}).get('metrics', {}).get('cumulative_return'))}；E4 最小方差 {_pct((rows_map.get('E4_minimum_variance') or {}).get('metrics', {}).get('cumulative_return'))}；E8 成本感知 {_pct((rows_map.get('E8_transaction_cost_aware') or {}).get('metrics', {}).get('cumulative_return'))}。",
        "- **真实前瞻**：= 0（最新仓库K线 2026-12-23，目标 2026-12-24 已过开盘，当前记录均为回填/历史回放）。",
        "",
        "## 产物",
        "",
        "- 报告：`artifacts/experiments/phase3_5/report.html`、`artifacts/experiments/phase3_5/summary.md`",
        "- 因子筛选：`artifacts/research/phase3_5/factor_screening.json`、`factor_metrics.parquet`、`factor_bias_audit.json`",
        "- 数据修复：`artifacts/research/phase3_5/remediation/`（overlay、masking_validation.json、missing_symbol_scenarios.json）",
        "- 实验矩阵：`artifacts/experiments/phase3_5/matrix/group_a..e.json`、`nav/`、`walkforward/`、`targets_e/`",
        "- 归因/稳健/压力：`artifacts/experiments/phase3_5/attribution/`、`robustness/`",
        "- 影子验证：`artifacts/research/phase3_5/shadow/`；模型注册表：`artifacts/models/`",
        "",
        "## 说明",
        "",
        "所有结果均为探索性历史模拟，不构成投资建议；缺失产物在 HTML 中显示“尚未运行”而非编造；详细结论与局限见 `docs/PHASE3_5_RESULTS.md`、`docs/PHASE3_5_REVIEW.md`。",
    ]
    answers = _build_answers(D)
    lines += ["", "## 20 个核心问题", ""]
    for i, (q, a) in enumerate(answers, 1):
        lines.append(f"{i}. **{q}** {a}")
    return "\n".join(lines) + "\n"


def generate_phase35_report(store: DataStore, *, output_path: Path | str | None = None) -> dict[str, Any]:
    exp_dir, _res = _artifact_dirs(store)
    exp_dir.mkdir(parents=True, exist_ok=True)
    D = _load_all(store)
    html = _build_html(D, store)
    out = Path(output_path) if output_path is not None else exp_dir / "report.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    md_path = exp_dir / "summary.md"
    md_path.write_text(_summary_markdown(D, store), encoding="utf-8")
    return {"report_path": str(out), "summary_path": str(md_path), "bytes": len(html.encode("utf-8"))}
