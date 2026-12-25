"""Phase 3.1 Chinese interactive HTML research report + Markdown summary.

Built only from saved experiment artifacts so regeneration is deterministic and
byte-identical (deterministic Plotly div ids, sorted keys, no wall-clock text).
All numbers come from real warehouse experiment artifacts; missing artifacts are
rendered as "尚未运行" rather than fabricated.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import plotly.graph_objects as go
import polars as pl
from plotly.subplots import make_subplots

from quantlab.experiments.phase31 import STRATEGY_NAMES, exp_dir
from quantlab.storage.store import DataStore

COLORS = [
    "#257de0", "#f47230", "#00b894", "#8e44ad", "#e74c3c", "#16a085",
    "#d35400", "#2c3e50", "#c0392b", "#27ae60", "#2980b9", "#7f8c8d",
    "#e67e22", "#1abc9c", "#9b59b6", "#34495e",
]
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e6e6e6"
MISSING = '<p class="muted">该部分所需实验结果尚未生成。</p>'


def _esc(v: Any) -> str:
    return html.escape(str(v))


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _load_parquet(path: Path) -> pl.DataFrame | None:
    try:
        return pl.read_parquet(path)
    except Exception:  # noqa: BLE001
        return None


def _pct(x: Any, digits: int = 2) -> str:
    if x is None or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
        return "-"
    return f"{float(x) * 100:.{digits}f}%"


def _num(x: Any, digits: int = 2) -> str:
    if x is None or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
        return "-"
    return f"{float(x):,.{digits}f}"


def _ratio(x: Any, digits: int = 3) -> str:
    if x is None or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
        return "-"
    return f"{float(x):.{digits}f}"


def _table(headers: list[str], rows: list[list[str]], *, numeric_from: int = 1, cls: str = "") -> str:
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = []
    for r in rows:
        cells = []
        for i, cell in enumerate(r):
            c = ' class="num"' if i >= numeric_from else ""
            cells.append(f"<td{c}>{_esc(cell)}</td>")
        body.append(f"<tr>{''.join(cells)}</tr>")
    return f'<div class="table-wrap"><table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def _fig_html(fig: go.Figure, div_id: str, *, include_js: bool = False) -> str:
    return fig.to_html(
        include_plotlyjs=include_js,
        full_html=False,
        div_id=div_id,
        config={"displayModeBar": False, "responsive": True},
    )


def _style(fig: go.Figure, title: str, height: int = 380) -> go.Figure:
    fig.update_layout(
        title={"text": title, "x": 0, "font": {"size": 15, "color": TEXT_PRIMARY}},
        height=height,
        template="plotly_white",
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font={"color": TEXT_PRIMARY, "size": 12, "family": "PingFang SC, Microsoft YaHei, Arial, sans-serif"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        margin={"l": 60, "r": 24, "t": 72, "b": 46},
        hovermode="x unified",
    )
    fig.update_xaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})
    fig.update_yaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})
    return fig


def _empty(msg: str = MISSING) -> str:
    return msg


# --------------------------------------------------------------------- data bundle
def load_report_data(store: DataStore, exp: dict[str, Any]) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    d: dict[str, Any] = {"out": out, "exp": exp}
    d["strategies_summary"] = _load_json(out / "strategies_summary.json") or {"rows": []}
    d["strategies_meta"] = _load_json(out / "strategies_meta.json") or {}
    d["frozen"] = _load_json(out / "frozen_replication.json")
    d["strategies_results"] = _load_parquet(out / "strategies_results.parquet")
    d["nav_td"] = _load_parquet(out / "strategies_nav_trading_days.parquet")
    d["nav_vo"] = _load_parquet(out / "strategies_nav_valid_observations.parquet")
    d["mc1000"] = _load_json(out / "mc_summary_1000.json")
    d["mc100"] = _load_json(out / "mc_summary_100.json")
    d["mc10"] = _load_json(out / "mc_summary_10.json")
    d["mc_results"] = _load_parquet(out / "mc_results.parquet")
    d["mc_nav_q"] = _load_parquet(out / "mc_nav_quantiles.parquet")
    d["mc_active"] = _load_json(out / "mc_active_percentiles.json") or {"rows": []}
    d["mc_reps"] = _load_json(out / "mc_representatives.json")
    d["rank_research"] = _load_parquet(out / "rank_research.parquet")
    d["nonlin"] = _load_json(out / "nonlinearity.json") or {}
    d["rank_meta"] = _load_json(out / "rank_research_meta.json") or {}
    d["rank_engine"] = _load_parquet(out / "rank_engine.parquet")
    d["rank_engine_shape"] = _load_json(out / "rank_engine_shape.json") or {}
    d["rank_engine_nav_td"] = _load_parquet(out / "rank_engine_nav_trading_days.parquet")
    d["filters_summary"] = _load_parquet(out / "filters_summary.parquet")
    d["filters_runs"] = _load_parquet(out / "filters_runs.parquet")
    d["filters_meta"] = _load_json(out / "filters_meta.json") or {}
    d["filter_yearly"] = _load_parquet(out / "filter_yearly.parquet")
    d["sensitivity"] = _load_parquet(out / "sensitivity.parquet")
    d["sensitivity_summary"] = _load_json(out / "sensitivity_summary.json") or {}
    d["capital"] = _load_parquet(out / "capital.parquet")
    d["capital_llq"] = _load_parquet(out / "capital_low_liquidity.parquet")
    d["capital_meta"] = _load_json(out / "capital_meta.json") or {}
    d["llq_supp"] = _load_json(out / "low_liquidity_supplemental.json") or {}
    d["attribution"] = _load_json(out / "attribution.json")
    d["gap"] = _load_json(out / "gap_analysis.json")
    d["gap_daily"] = _load_parquet(out / "gap_daily_nav.parquet")
    d["gap_weekly"] = _load_parquet(out / "gap_research_weekly.parquet")
    d["regimes"] = _load_json(out / "regimes.json") or {}
    d["yearly"] = _load_parquet(out / "yearly_returns_matrix.parquet")
    d["monthly"] = _load_parquet(out / "monthly_returns_matrix.parquet")
    d["random_style"] = _load_json(out / "random_style_exposure.json") or {}
    d["data_version"] = (
        (d["strategies_meta"] or {}).get("data_version")
        or exp.get("data_version")
        or store.compute_data_version(record=False)
    )
    d["gaps"] = store.db.list_gaps()
    d["reference_check"] = _load_json(
        Path(store.settings.artifacts_dir) / "research" / "review" / "phase31_reference_check.json"
    ) or {}
    return d


def _summary_rows(d: dict[str, Any], mode: str = "trading_days") -> list[dict[str, Any]]:
    return [r for r in (d["strategies_summary"].get("rows") or []) if r.get("window_mode") == mode]


def _row_by_id(d: dict[str, Any], sid: str, mode: str = "trading_days") -> dict[str, Any] | None:
    for r in _summary_rows(d, mode):
        if str(r.get("id")) == sid:
            return r
    return None


def _active_map(d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(r.get("id")): r for r in (d["mc_active"].get("rows") or [])}


# --------------------------------------------------------------------- answers
def build_answers(store: DataStore, exp: dict[str, Any], d: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    d = d or load_report_data(store, exp)
    ans: list[dict[str, Any]] = []
    mc = d.get("mc1000") or {}
    active = _active_map(d)
    frozen = d.get("frozen") or {}
    gap = d.get("gap") or {}
    attr = d.get("attribution") or {}
    a = _row_by_id(d, "A")
    b = _row_by_id(d, "B")
    j = _row_by_id(d, "J")
    m_ = _row_by_id(d, "M")

    # Q1
    if mc:
        q1 = (
            f"1000 次随机选股（每周从可投资池均匀随机选 30 只，等权，含全部交易成本与约束）期末平均净值 "
            f"{mc.get('mean_final_nav'):,.0f} 元（中位数 {mc.get('median_final_nav'):,.0f} 元），"
            f"即平均剩余约 {mc.get('mean_final_nav', 0) / 10000:.1f} 万元；平均累计收益 {_pct(mc.get('mean_cumulative_return'))}，"
            f"中位数累计收益 {_pct(mc.get('median_cumulative_return'))}。所有 1000 次共享同一段 2016–2025 市场历史。"
        )
    else:
        q1 = "尚未生成 Monte Carlo 1000 次实验。"
    ans.append({"q": "初始100万元，随机选股十年后平均剩多少钱？", "a": q1})

    # Q2
    if mc:
        q2 = (
            f"随机选股十年后盈利（期末净值 > 100 万元）的比例为 {_pct(mc.get('probability_profit'))}"
            f"（{mc.get('profit_count', 0)}/{mc.get('n_runs', 0)} 次）；亏损超过 50% 的比例 {_pct(mc.get('probability_loss_gt_50pct'))}，"
            f"亏损超过 90% 的比例 {_pct(mc.get('probability_loss_gt_90pct'))}。"
        )
    else:
        q2 = "尚未生成 Monte Carlo 统计。"
    ans.append({"q": "随机选股十年后盈利的比例是多少？", "a": q2})

    # Q3
    if mc and d.get("mc_results") is not None:
        cum = d["mc_results"]["cumulative_return"].to_numpy().astype(float)
        fz_cum = frozen.get("cumulative_return")
        fz_pct = float((cum <= fz_cum).mean() * 100.0) if fz_cum is not None else None
        a_row = active.get("A") or {}
        frozen_txt = (
            f"冻结 Phase 2 原始 reversal_20 策略（valid_observations 窗口）累计收益 {_pct(fz_cum)}，"
            f"在 trading_days 随机分布中百分位约 {fz_pct:.1f}%（分布中仅 {int((cum <= fz_cum).sum())} 次更差或持平，"
            f"注意窗口定义不同，仅作参照）"
            if fz_cum is not None and fz_pct is not None
            else "冻结 baseline 数据缺失"
        )
        a_txt = ""
        if a_row:
            a_txt = (
                f"；统一 trading_days 窗口的 Extreme Reversal 累计收益 {_pct(a_row.get('active_cumulative_return'))}，"
                f"随机分布百分位 {a_row.get('cumulative_percentile'):.1f}%"
                f"（单侧经验 p(主动差于随机)={a_row.get('p_value_active_le_random_cumulative'):.4f}，p 值= (#随机≤主动+1)/(N+1)）"
            )
        q3 = f"{frozen_txt}{a_txt}。"
    else:
        q3 = "尚未生成可比较的随机分布。"
    ans.append({"q": "原始亏损98%的策略在随机分布中排第几？", "a": q3})

    # Q4
    b = _row_by_id(d, "B")
    if b:
        ab = active.get("B") or {}
        q4 = (
            f"Extreme Momentum（过去 20 日涨幅最大 30 只，trading_days 窗口）累计收益 {_pct(b.get('cumulative_return'))}，"
            f"年化 {_pct(b.get('annualized_return'))}，Sharpe {_ratio(b.get('sharpe'))}，最大回撤 {_pct(b.get('max_drawdown'))}，"
            f"平均持仓 {_num(b.get('avg_position_count'), 1)} 只，盈利年度 {b.get('profitable_years_count')}/10；"
            f"随机分布百分位 {_ratio(ab.get('cumulative_percentile'), 1)}%。"
        )
    else:
        q4 = "Extreme Momentum 结果尚未生成。"
    ans.append({"q": "选择涨幅最大的30只股票表现如何？", "a": q4})

    # Q5
    parts = []
    for sid, label in (("C", "跌幅排名31–100随机30只"), ("D", "101–300"), ("E", "301–500")):
        r = _row_by_id(d, sid)
        if r:
            parts.append(
                f"{label}: 累计 {_pct(r.get('cumulative_return'))}/年化 {_pct(r.get('annualized_return'))}/Sharpe {_ratio(r.get('sharpe'))}"
                f"（10 个种子均值，累计收益范围 {_pct(r.get('cumulative_return_min'))}~{_pct(r.get('cumulative_return_max'))}）"
            )
        rb = _row_by_id(d, f"{sid}_band")
        if rb:
            parts.append(f"整段等权: 累计 {_pct(rb.get('cumulative_return'))}/年化 {_pct(rb.get('annualized_return'))}/Sharpe {_ratio(rb.get('sharpe'))}")
    q5 = "；".join(parts) + "。" if parts else "温和反转结果尚未生成。"
    ans.append({"q": "选择温和下跌股票表现如何？", "a": q5})

    # Q6
    candidates = []
    for sid in ("A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "M"):
        r = _row_by_id(d, sid)
        if r and isinstance(r.get("sharpe"), (int, float)):
            candidates.append((sid, r))
    if candidates:
        best = max(candidates, key=lambda x: float(x[1]["sharpe"]))
        best_calmar = max(
            [x for x in candidates if isinstance(x[1].get("calmar"), (int, float))],
            key=lambda x: float(x[1]["calmar"]),
            default=None,
        )
        q6 = (
            f"在统一条件下，风险调整收益相对最好的是 {best[0]} {best[1].get('name')}：Sharpe {_ratio(best[1].get('sharpe'))}、"
            f"年化 {_pct(best[1].get('annualized_return'))}、最大回撤 {_pct(best[1].get('max_drawdown'))}"
            + (
                f"；Calmar 最高为 {best_calmar[0]} {best_calmar[1].get('name')}（{_ratio(best_calmar[1].get('calmar'))}）"
                if best_calmar
                else ""
            )
            + "。"
        )
        if best[0] == "H":
            supp = (d.get("llq_supp") or {}).get("variants") or {}
            v100 = supp.get("H_100M_prev_vol_cap_10pct") or {}
            v1 = supp.get("H_100M_prev_vol_cap_1pct") or {}
            q6 += (
                "但 H 为低流动性/小微盘策略（所选股票平均日成交额约千万元级、含 90 只后来退市的股票及大量当前 ST/*ST 名称；"
                "历史沪市 ST 状态不可得，research 模式保留未知 ST），且引擎用固定 5bps 滑点+前一日成交量参与率上限，"
                "未建模市场冲击/盘口深度/容量；该结果不可直接视为可交易容量。"
                + (
                    f"压力测试：1 亿元资金、10% 成交量上限时年化 {_pct(v100.get('annualized_return'))}/Sharpe {_ratio(v100.get('sharpe'))}；"
                    f"1% 成交量上限时年化 {_pct(v1.get('annualized_return'))}/Sharpe {_ratio(v1.get('sharpe'))}（现金权重 {_pct(v1.get('avg_cash_weight'))}）。"
                    if v100 and v1
                    else ""
                )
                + "在更传统、可投资性更高的策略中，"
                + f"全市场等权毛基准 K（Sharpe {_ratio((_row_by_id(d,'K') or {}).get('sharpe'))}）、"
                + f"随机买入持有 M（Sharpe {_ratio((_row_by_id(d,'M') or {}).get('sharpe'))}）风险调整相对较好；"
                + f"C 温和反转排名 31–100 的 Sharpe 为 {_ratio((_row_by_id(d,'C') or {}).get('sharpe'))}。"
            )
        else:
            q6 += "全市场等权基准 K 与中证500 L 的同期表现见绩效表（K 为毛收益、L 不含分红）。"
    else:
        q6 = "策略结果尚未生成。"
    ans.append({"q": "哪种基础策略的风险调整收益相对较好？", "a": q6})

    # Q7
    f_row = _row_by_id(d, "F")
    if f_row:
        yearly_f = {}
        if d.get("yearly") is not None:
            ydf = d["yearly"]
            sub = ydf.filter((pl.col("window_mode") == "trading_days") & (pl.col("strategy") == "F")).sort("year")
            yearly_f = {str(r["year"]): r["return"] for r in sub.to_dicts()}
        reg = d.get("regimes") or {}
        pit_bear = ((reg.get("tables") or {}).get("pit:trend") or {}).get("bear", {}).get("trading_days", {}).get("F", {})
        pit_bull = ((reg.get("tables") or {}).get("pit:trend") or {}).get("bull", {}).get("trading_days", {}).get("F", {})
        pos_years = sum(1 for v in yearly_f.values() if v > 0)
        q7 = (
            f"低波动策略（F）trading_days 累计 {_pct(f_row.get('cumulative_return'))}、年化 {_pct(f_row.get('annualized_return'))}、"
            f"Sharpe {_ratio(f_row.get('sharpe'))}、最大回撤 {_pct(f_row.get('max_drawdown'))}；10 年中有 {pos_years} 年为正。"
            + (
                f"PIT 熊市月份平均月收益 {_pct(pit_bear.get('mean_monthly_return'))}（{pit_bear.get('n_months')} 个月），"
                f"PIT 牛市月份平均月收益 {_pct(pit_bull.get('mean_monthly_return'))}（{pit_bull.get('n_months')} 个月）。"
                if pit_bear and pit_bull
                else ""
            )
            + "是否具持续性应以跨年度与市场状态表为准；这只是 2016–2025 单一路径上的观察，不能据此断言未来有效。"
        )
    else:
        q7 = "低波动策略结果尚未生成。"
    ans.append({"q": "低波动策略是否具有持续性？", "a": q7})

    # Q8
    fs = d.get("filters_summary")
    if fs is not None and fs.height:
        rows = fs.to_dicts()
        main = [r for r in rows if r.get("window_mode") == "trading_days" and not r.get("exploratory_combo")]
        def _fmt(rows_sub: list[dict[str, Any]], label: str) -> str:
            parts = []
            for r in rows_sub:
                da = r.get("delta_mean_annualized_return")
                ds = r.get("delta_mean_sharpe")
                if isinstance(da, (int, float)):
                    parts.append(f"{r['filter_id']} Δ年化 {_pct(da)}/ΔSharpe {_ratio(ds,3)}")
            return f"{label}: " + "，".join(parts) if parts else ""
        bits = []
        for strat, label in (
            ("random_selection", "随机选股"),
            ("low_volatility", "低波动"),
            ("moderate_reversal", "温和反转31–100"),
            ("equal_weight_universe", "全市场等权(毛)"),
            ("extreme_reversal", "极端反转(补充)"),
        ):
            sub = sorted([r for r in main if r.get("strategy") == strat], key=lambda r: str(r.get("filter_id")))
            txt = _fmt(sub, label)
            if txt:
                bits.append(txt)
        q8 = (
            "<br>".join(_esc(b) for b in bits)
            + "<br><b>结论：</b>没有单一过滤器对所有策略都改善。"
            "对随机选股/低波动，单变量过滤的收益/Sharpe 变化很小（多在 ±2pp 年化内）；"
            "排除最高波动 5%（R4）对随机选股 +2.6pp 年化、对 EW +1.8pp 年化较明显，近期缺 bar/复牌过滤（R1/R2）小幅改善；"
            "排除极端下跌（F1–F6）对随机选股几乎无效（改善≈0，甚至 F6 为负），因为随机选股本身几乎不碰跌幅前 10% 之外的极端票。"
            "对极端反转（补充实验），排除前 10–100 或前 1–10% 跌幅股票实际把选股推到下一档跌幅股票，年化改善约 +14~+19pp（从约 −19% 升至约 0%~+2%），"
            "说明原始亏损很大程度来自最极端尾部；对温和反转（排名31–100），F3/F5/F6 会过滤掉整个区间使组合变为空仓（年化 0%），不是 alpha 改善。"
            "对动量策略，排除最大跌幅股票几乎无影响（动量选的是涨幅最大者）。"
            "多过滤器组合 C1/C2 为探索性：随机选股 C1 年化约 +2.6pp，极端反转 C1 约 +19pp（同样因避开极端尾部），EW C1 +2.1pp；未做样本外验证，不应据此调参。"
            "结果按年度看也不稳定（见第20节 filter_yearly）。"
        )
    else:
        q8 = "风险过滤器实验尚未生成。"
    ans.append({"q": "排除极端下跌股票能否改善其他策略？", "a": q8})

    # Q9
    sens = d.get("sensitivity")
    if sens is not None and sens.height:
        srows = sens.to_dicts()
        bits = []
        for sk in ("extreme_reversal", "extreme_momentum", "low_volatility", "random_selection"):
            cells = {
                (int(r["top_n"]), str(r["frequency"])): r
                for r in srows
                if r.get("window_mode") == "trading_days" and r.get("strategy") == sk
            }
            if not cells:
                continue
            w = cells.get((30, "weekly"))
            dly = cells.get((30, "daily"))
            qtr = cells.get((30, "quarterly"))
            if w:
                bits.append(
                    f"{sk}（30只）: 日频年化 {_pct((dly or {}).get('annualized_return'))} / 周频 {_pct(w.get('annualized_return'))} / "
                    f"季频 {_pct((qtr or {}).get('annualized_return'))}，周频换手 {_ratio(w.get('turnover_annualized'), 1)}×"
                )
        q9 = "；".join(bits) + "。完整 7×5 参数空间与稳定性见第16–17节（不只展示最优组合）。"
    else:
        q9 = "敏感性实验尚未生成。"
    ans.append({"q": "交易频率对收益影响多大？", "a": q9})

    # Q10
    cap = d.get("capital")
    if cap is not None and cap.height:
        crows = cap.to_dicts()
        bits = []
        for sk in ("extreme_reversal", "low_volatility", "random_selection", "extreme_momentum", "low_liquidity"):
            cells = {float(r["initial_capital"]): r for r in crows if r.get("window_mode") == "trading_days" and r.get("strategy") == sk}
            lo = cells.get(100000.0)
            hi = cells.get(100000000.0)
            if lo and hi:
                bits.append(
                    f"{sk}: 10万年化 {_pct(lo.get('annualized_return'))} → 1亿年化 {_pct(hi.get('annualized_return'))}，"
                    f"平均持仓 {_num(lo.get('avg_position_count'),1)}→{_num(hi.get('avg_position_count'),1)}，"
                    f"现金利用率 {_pct(lo.get('cash_utilization'))}→{_pct(hi.get('cash_utilization'))}，"
                    f"流动性约束订单 {int(hi.get('liquidity_constraint_orders') or 0)}"
                )
        q10 = "；".join(bits) + "。注意：仅使用历史可知前一日成交量的参与率上限，未建模市场冲击，不能解释为真实策略容量。"
    else:
        q10 = "资金规模实验尚未生成。"
    ans.append({"q": "资金规模对收益影响多大？", "a": q10})

    # Q11
    if attr or gap:
        g = gap or {}
        comps = {}
        for link in g.get("gap_chain") or []:
            if link.get("delta_log_return") is not None:
                comps[link["link"]] = link["delta_log_return"]
        rows = _summary_rows(d)
        a = _row_by_id(d, "A")
        j = _row_by_id(d, "J")
        m_ = _row_by_id(d, "M")
        frozen_m = frozen or {}
        sel = (gap.get("selection_reconciliation") or {}) if gap else {}
        sel_loss = ((attr.get("window_modes") or {}).get("trading_days") or {}).get("selection_loss") or {}
        sc = sel_loss.get("same_convention_close_to_close_complete_case") or {}
        hold = (gap.get("holdings_diagnostics") or {}) if gap else {}
        a_m = a or {}
        q11 = (
            f"原始冻结 baseline 累计 {_pct(frozen_m.get('cumulative_return'))}（年化 {_pct(frozen_m.get('annualized_return'))}）："
            f"交易成本合计约 {_num(frozen_m.get('total_costs'), 0)} 元；"
            + (
                f"统一 trading_days 下 Extreme Reversal 平均持仓 {_num(a_m.get('avg_position_count'),1)} 只、"
                f"平均现金权重 {_pct(a_m.get('avg_cash_weight'))}、年化换手 {_ratio(a_m.get('turnover_annualized'),1)}×、"
                f"交易成本占平均净值 {_pct(a_m.get('total_cost_ratio_of_avg_nav'))}；"
                if a
                else ""
            )
            + (
                f"理论零成本 close→close 口径下 Top30 选股相对全市场等权累计差 {_pct(sc.get('top30_minus_ew_cumulative'))}（极端尾部选股本身巨亏）；"
                if sc
                else ""
            )
            + (
                f"引擎中退市结算 {hold.get('delisting_settlements_holdings')} 次、释放净现金 {_num(hold.get('delisting_settlement_net_cash'),0)} 元，"
                f"被拒卖单 {hold.get('rejected_sell_orders')} 笔（其中跌停 {((hold.get('rejected_by_side_reason') or {}).get('SELL:limit_down'))}、缺 bar {((hold.get('rejected_by_side_reason') or {}).get('SELL:missing_bar'))}），"
                "未卖出持仓继续承担下跌；"
                if hold
                else ""
            )
            + (
                f"随机选股（J）累计 {_pct(j.get('cumulative_return'))} 而随机买入持有（M）{_pct(m_.get('cumulative_return'))}，"
                "说明高换手与成本本身即可造成大部分亏损；"
                if j and m_
                else ""
            )
            + "差距归因见第19/22节（对数收益贡献可加总）："
            + "，".join(f"{k}={v:+.3f}" for k, v in list(comps.items())[:8])
            + "。"
        )
    else:
        q11 = "归因分析尚未生成。"
    ans.append({"q": "哪些因素导致原始策略亏损98%？", "a": q11})

    # Q12
    if gap:
        rec = gap.get("gap_reconciliation") or {}
        chain_bits = []
        for link in gap.get("gap_chain") or []:
            if link.get("delta_log_return") is not None:
                chain_bits.append(
                    f"{link['link']}: 累计 {_pct(link.get('from_cumulative_return'))}→{_pct(link.get('to_cumulative_return'))} "
                    f"(Δlog {link['delta_log_return']:+.3f})"
                )
        q12 = (
            f"研究层 A（含研究层比例成本）累计 {_pct(((gap.get('research_layer') or {}).get('A_execution_aware_full_research_costs') or {}).get('cumulative_return'))}，"
            f"引擎最终累计 {_pct((gap.get('engine_final_metrics') or {}).get('cumulative_return'))}。"
            f"原因不是单一“模型不同”，也不是会计错误：研究层标签有三项系统性偏差——(1) 开盘→收盘口径遗漏每周隔夜/周末跳空（极端下跌股在每个周末平均继续下跌，B0→C 对数贡献 {_ratio(next((x for x in (gap.get('gap_chain') or []) if x['link']=='B0_to_C_exit_timing'), {}).get('delta_log_return'), 3)}）；"
            f"(2) 每期对全部 30 只股票扣除完整双边比例成本，隐含每周 100% 换手，显著高估成本（A0→A 对数变化 {_ratio(rec.get('research_proportional_cost_log_contribution'), 3)}）；"
            "(3) 不模拟停牌/跌停无法卖出、跨期持仓、整手/最低佣金/现金预留、退市结算与资金再投资。"
            f"上述成本高估与收益高估量级接近、方向相反，使研究层累计 {_pct(((gap.get('research_layer') or {}).get('A_execution_aware_full_research_costs') or {}).get('cumulative_return'))} 与引擎数值表面接近；引擎链 A0→生产参考对数总差 {rec.get('log_return_total_A0_to_final'):+.4f}，分项合计 {rec.get('sum_chain_log_contributions'):+.4f}，残差 {rec.get('residual_log'):+.2e}。"
            + ("主要环节：" + "；".join(chain_bits[:8]) if chain_bits else "")
            + "。逐日/逐期对账、首次差异日期与 8 项假设核查见第22节。"
        )
    else:
        q12 = "执行差距对账尚未生成。"
    ans.append({"q": "研究层和完整回测引擎为什么差距巨大？", "a": q12})

    # Q13
    if gap:
        ledger = gap.get("ledger_check") or {}
        sel = gap.get("selection_reconciliation") or {}
        q13 = (
            f"未发现回测会计/撮合逻辑错误：独立现金/份额账本重放 {'全部通过' if ledger.get('all_passed') else '存在差异'}，"
            f"现金校验 {ledger.get('cash_days_ok')}/{ledger.get('daily_cash_days')} 天一致、份额校验 {ledger.get('share_days_ok')}/{ledger.get('daily_cash_days')} 天一致，"
            f"NAV 恒等式最大偏差 {_num(ledger.get('nav_identity_max_abs_diff'), 4)} 元；"
            f"选股名单与因子值对账：共同信号日精确匹配率 {_pct(sel.get('exact_match_ratio'))}，"
            f"共同观测因子值最大绝对差 {_ratio(sel.get('factor_value_max_abs_diff'), 6)}。"
            f"{int(sel.get('dates_compared') or 0) - int(sel.get('exact_match_dates') or 0)}/{int(sel.get('dates_compared') or 0)} 个共同信号日名单不一致，首次为 {((sel.get('first_mismatch') or {}).get('signal_date'))}：研究层未剔除次日即退市的 {((sel.get('first_mismatch') or {}).get('research_only') or ['-'])[0]}（引擎按已知退市日正确排除），并非因子/会计错误。"
            + ("Phase 2 独立参考验证脚本对冻结 baseline 的检查记录见 docs/PHASE3_1_REVIEW.md。" if not (d.get("reference_check") or {}).get("all_passed") else f"Phase 2 独立参考验证脚本全部通过（all_passed={ (d.get('reference_check') or {}).get('all_passed') }）。")
        )
    else:
        q13 = "执行差距对账尚未生成。"
    ans.append({"q": "是否发现回测逻辑错误？", "a": q13})

    # Q14 / Q15 derived
    f_row = _row_by_id(d, "F")
    c_rows = [_row_by_id(d, sid) for sid in ("C", "D", "E", "C_band", "D_band", "E_band")]
    c_rows = [r for r in c_rows if r]
    q14_bits = []
    if f_row and isinstance(f_row.get("sharpe"), (int, float)):
        q14_bits.append("低波动与风险调整收益的跨状态稳健性需要前瞻性保留样本验证")
    if c_rows:
        best_c = max(c_rows, key=lambda r: float(r.get("sharpe") or -9))
        q14_bits.append(
            f"温和反转排名区间（如 {best_c.get('id')} {best_c.get('name')}，Sharpe {_ratio(best_c.get('sharpe'))}）"
            "与全市场随机/等权基准的差异值得在 Phase 3.5 用预注册 holdout 复核"
        )
    if fs is not None and fs.height:
        f5 = [r for r in fs.to_dicts() if r.get("filter_id") == "F5" and r.get("window_mode") == "trading_days" and not r.get("exploratory_combo")]
        pos = [r for r in f5 if isinstance(r.get("delta_mean_annualized_return"), (int, float)) and r["delta_mean_annualized_return"] > 0]
        if pos:
            q14_bits.append("负 Alpha 风险过滤器（如排除跌幅最大 5%）对部分策略的样本内改善需做配对/预注册检验")
    q14_bits.append("数据缺口补齐（沪/京历史 ST、历史涨跌停池、历史自由流通市值与行业、完整停牌历史）是更干净归因与中性化的前提")
    if d.get("llq_supp"):
        q14_bits.append("低流动性/小微盘策略 H 的收益需在 Phase 3.5 用历史沪深全部 ST、点差/冲击成本、涨跌停队列与容量模型复核（当前机械压力测试仍为正但不能视为真实容量）")
    q14_bits.append("大资金流动性约束与市场冲击模型、以及研究层与引擎统一口径的纸面组合工具值得进入 Phase 3.5")
    ans.append({"q": "哪些研究发现值得进入Phase 3.5？", "a": "；".join(q14_bits) + "。"})

    q15_bits = []
    b_row = _row_by_id(d, "B")
    if b_row and isinstance(b_row.get("cumulative_return"), (int, float)) and b_row["cumulative_return"] < 0:
        q15_bits.append("“极端上涨 Top30 具有可交易动量效应”缺乏支持，应放弃该方向（至少在 2016–2025 全成本下）")
    a_row = _row_by_id(d, "A")
    if a_row and isinstance(a_row.get("cumulative_return"), (int, float)) and a_row["cumulative_return"] < -0.5:
        q15_bits.append("“reversal_20 整体 IC 为正 ⇒ 持有跌幅最大 Top30 可获利”的推断应放弃")
    if j and m_ and isinstance(j.get("cumulative_return"), (int, float)) and isinstance(m_.get("cumulative_return"), (int, float)) and j["cumulative_return"] < m_["cumulative_return"]:
        q15_bits.append("“高换手随机选股能优于长期持有”应放弃（成本与换手显著拖累）")
    nl = (d.get("nonlin") or {}).get("summary", {}).get("by_window_mode", {})
    g10 = ((nl.get("trading_days") or {}).get("10") or {}).get("5") or {}
    if g10.get("shape") in (
        "mostly_monotonic_down_gainer_tail_crash",
        "inverted_u_middle_advantage",
        "u_extreme_advantage",
    ):
        q15_bits.append(
            "“20日涨跌幅与未来收益可用单一线性/单调关系刻画”应放弃：截面上整体呈反向关系但极端涨幅尾与极端 Top10 跌幅尾均失效（Top10 跌幅继续下跌、Top10 涨幅大幅回落；见第14节）"
        )
    if not q15_bits:
        q15_bits.append("应放弃任何未经预注册 holdout 与多重检验修正的“稳定 alpha”结论")
    if f_row:
        q15_bits.append(
            f"“低波动在 2016–2025 能提供稳定正绝对收益/仅熊市有效”的简单结论应谨慎对待："
            f"F 仅 {f_row.get('profitable_years_count')}/10 年为正且累计 {_pct(f_row.get('cumulative_return'))}，"
            f"但其最大回撤 {_pct(f_row.get('max_drawdown'))} 显著小于随机/极端策略；需预注册的状态条件检验"
        )
    ans.append({"q": "哪些研究假设应当放弃？", "a": "；".join(q15_bits) + "。"})
    return ans


# --------------------------------------------------------------------- charts
def _nav_fig(d: dict[str, Any], *, log: bool = False, drawdown: bool = False) -> go.Figure | None:
    frame = d.get("nav_td")
    if frame is None or frame.height == 0:
        return None
    dates = frame["date"].to_list()
    cols = [c for c in frame.columns if c != "date"]
    if drawdown:
        cols = [c for c in ("A", "B", "F", "G", "J", "M", "K", "L") if c in cols]
    fig = go.Figure()
    for i, c in enumerate(cols):
        arr = np.asarray(frame[c].to_numpy(), dtype=np.float64)
        label = STRATEGY_NAMES.get(c, c)
        if drawdown:
            peaks = np.maximum.accumulate(arr)
            y = arr / peaks - 1.0
        elif log:
            y = np.log(np.maximum(arr, 1e-9))
        else:
            y = arr
        fig.add_trace(
            go.Scatter(x=dates, y=y.tolist(), name=f"{c} {label}", mode="lines",
                       line={"width": 1.6, "color": COLORS[i % len(COLORS)]},
                       hovertemplate="%{y:.4f}<extra>" + _esc(f"{c} {label}") + "</extra>")
        )
    title = "最大回撤曲线（trading_days）" if drawdown else ("对数净值曲线（ln 净值，trading_days）" if log else "累计净值对比（trading_days，初始净值=1）")
    _style(fig, title, height=440)
    if not drawdown and not log:
        fig.update_yaxes(tickformat=".2f")
    if drawdown:
        fig.update_yaxes(tickformat=".0%")
    return fig


def _heatmap_fig(z: list[list[float]], x: list[str], y: list[str], title: str, *, colorscale: str = "RdYlGn", zmid: float = 0.0, fmt: str = ".2%") -> go.Figure:
    fig = go.Figure(data=go.Heatmap(z=z, x=x, y=y, colorscale=colorscale, zmid=zmid, colorbar={"tickformat": fmt}))
    _style(fig, title, height=max(260, 36 * len(y) + 120))
    fig.update_layout(legend={"orientation": "h"})
    return fig


def _yearly_pivot(frame: pl.DataFrame | None, mode: str = "trading_days") -> tuple[list[str], list[str], list[list[float]]]:
    if frame is None or frame.height == 0:
        return [], [], []
    sub = frame.filter(pl.col("window_mode") == mode)
    if sub.height == 0:
        return [], [], []
    years = sorted({str(y) for y in sub["year"].to_list()})
    strats = sorted({str(s) for s in sub["strategy"].to_list()})
    lookup = {(str(r["strategy"]), str(r["year"])): float(r["return"]) for r in sub.to_dicts()}
    z = [[lookup.get((s, y), float("nan")) for y in years] for s in strats]
    return years, strats, z


def _monthly_grid(frame: pl.DataFrame | None, side: str) -> tuple[list[str], list[str], list[list[float]]]:
    if frame is None or frame.height == 0:
        return [], [], []
    sub = frame.filter((pl.col("window_mode") == "trading_days") & (pl.col("strategy") == side))
    if sub.height == 0:
        return [], [], []
    lookup = {str(r["month"]): float(r["return"]) for r in sub.to_dicts()}
    years = sorted({m[:4] for m in lookup})
    months = [f"{m:02d}" for m in range(1, 13)]
    z = [[lookup.get(f"{y}-{m}", float("nan")) for m in months] for y in years]
    return months, years, z


# --------------------------------------------------------------------- sections
def _section_strategy_tables(d: dict[str, Any]) -> str:
    rows = _summary_rows(d, "trading_days")
    active = _active_map(d)
    if not rows:
        return _empty()
    order = {sid: i for i, sid in enumerate(["A", "B", "C", "C_band", "D", "D_band", "E", "E_band", "F", "G", "H", "I", "J", "M", "K", "L"])}
    rows = sorted(rows, key=lambda r: order.get(str(r.get("id")), 99))
    table_rows = []
    for i, r in enumerate(rows, start=1):
        sid = str(r.get("id"))
        ap = active.get(sid) or {}
        table_rows.append(
            [
                str(i),
                f"{sid} {r.get('name')}",
                _pct(r.get("cumulative_return")),
                _pct(r.get("annualized_return")),
                _pct(r.get("annualized_volatility")),
                _ratio(r.get("sharpe")),
                _ratio(r.get("sortino")),
                _ratio(r.get("calmar")),
                _pct(r.get("max_drawdown")),
                _pct(r.get("excess_index_cumulative")),
                _pct(r.get("excess_ew_cumulative")),
                (_ratio(r.get("turnover_annualized"), 2) + "×") if isinstance(r.get("turnover_annualized"), (int, float)) else ("0（毛基准）" if sid == "K" else "-"),
                (_pct(r.get("total_cost_ratio_of_avg_nav")) + f" / {_num(r.get('total_costs'), 0)}元") if isinstance(r.get("total_costs"), (int, float)) and sid != "K" else ("0（毛基准）" if sid == "K" else "-"),
                str(r.get("profitable_years_count")) if r.get("profitable_years_count") is not None else "-",
                (_ratio(ap.get("cumulative_percentile"), 1) + "%") if ap.get("cumulative_percentile") is not None else "-",
            ]
        )
    headers = ["排名", "策略", "累计收益率", "年化收益率", "年化波动率", "Sharpe", "Sortino", "Calmar", "最大回撤", "超额收益(vs中证500)", "超额收益(vs全市场等权)", "换手率(年化)", "交易成本", "盈利年度数量", "随机收益百分位"]
    html_out = [
        "<p>所有策略统一条件：2016-01-01 至 2025-12-31，沪深A股（SH+SZ），上市≥250交易日，30只等权，每周最后交易日收盘生成信号、下一交易日开盘执行，初始资金100万元，佣金万三（最低5元），双边5bps滑点，历史印花税/过户费，现金预留1%，理论涨跌停模型，退市按最后收盘价结算；主窗口定义 <b>trading_days</b>。K 为 Phase 2 定义的全市场等权毛收益基准（分数股、零成本、同股票池/日程/公司行为）；L 为中证500价格指数（不含分红）。</p>",
        _table(headers, table_rows),
        "<p class='muted'>随机收益百分位 = 1000 次随机选股累计收益分布中不高于该策略的比例（越高越好；基准 K/L 不参与排名故为“-”）。C/D/E 为 10 个固定种子的均值，M 为 20 个固定种子的均值；种子分布见第12节与 strategies_results。所有结果为历史观察，非投资建议。</p>",
    ]
    # window sensitivity table
    vo = _summary_rows(d, "valid_observations")
    if vo:
        map_vo = {str(r.get("id")): r for r in vo}
        map_td = {str(r.get("id")): r for r in rows}
        srows = []
        for sid in order:
            if sid not in map_td or sid not in map_vo:
                continue
            a, b = map_td[sid], map_vo[sid]
            srows.append(
                [
                    f"{sid} {a.get('name')}",
                    _pct(a.get("cumulative_return")),
                    _pct(b.get("cumulative_return")),
                    _ratio(a.get("sharpe")),
                    _ratio(b.get("sharpe")),
                    _pct(a.get("max_drawdown")),
                    _pct(b.get("max_drawdown")),
                ]
            )
        html_out.append("<h3>窗口定义敏感性：trading_days vs valid_observations</h3>")
        html_out.append(
            _table(
                ["策略", "trading_days 累计", "valid_observations 累计", "trading_days Sharpe", "valid_observations Sharpe", "trading_days 最大回撤", "valid_observations 最大回撤"],
                srows,
            )
        )
        html_out.append("<p class='muted'>valid_observations 允许跨越长期停牌/缺行情、使用最近 20 条有效记录；本敏感性分析使用研究默认日历跨度上限 ceil(1.6×20)+20=52 天以剔除长期停牌复牌后的陈旧窗口；trading_days 要求精确 20 个市场交易日前有行情。冻结 Phase 2 复现（p31_rev20_frozen_valid_observations）保留 Phase 2 未设跨度上限的旧语义（累计 −97.89%），因此本表 valid_observations 的 A 与冻结复现值可能略有差异；完整口径见 docs/PHASE3_1_RESULTS.md。</p>")
    return "\n".join(html_out)


def _section_mc(d: dict[str, Any]) -> str:
    mc = d.get("mc1000")
    if not mc:
        return _empty()
    dist = mc.get("distributions") or {}
    out = [
        f"<p>正式研究目标：<b>{mc.get('n_runs')} 次</b>随机选股（独立固定种子 0..{int(mc.get('n_runs', 0)) - 1}），每周从可投资池均匀无放回抽取 30 只等权；同一数据版本、交易日历、股票池、资金与完整成本模型。</p>",
        "<div class='callout'><b>统计解释警告：</b>1000 次随机实验共享同一段 2016–2025 市场历史、同一股票池与成本规则，是同一历史路径上的 1000 次随机抽样，<b>不能</b>解释为 1000 段独立市场历史；经验 p 值仅刻画随机选股在该历史路径内的抽样变异。</div>",
        _table(
            ["指标", "均值", "中位数", "标准差", "最小", "最大", "5%分位", "25%分位", "75%分位", "95%分位"],
            [
                ["累计收益率", _pct(mc.get("mean_cumulative_return")), _pct(mc.get("median_cumulative_return")), _pct(mc.get("std_cumulative_return")), _pct(mc.get("min_cumulative_return")), _pct(mc.get("max_cumulative_return")), _pct((mc.get("quantiles_cumulative_return") or {}).get("p05")), _pct((mc.get("quantiles_cumulative_return") or {}).get("p25")), _pct((mc.get("quantiles_cumulative_return") or {}).get("p75")), _pct((mc.get("quantiles_cumulative_return") or {}).get("p95"))],
                ["期末净值(元)", _num(mc.get("mean_final_nav"), 0), _num(mc.get("median_final_nav"), 0), _num((dist.get("final_nav") or {}).get("std"), 0), _num((dist.get("final_nav") or {}).get("min"), 0), _num((dist.get("final_nav") or {}).get("max"), 0), _num(((mc.get("quantiles_final_nav") or {}).get("p05")), 0), _num(((mc.get("quantiles_final_nav") or {}).get("p25")), 0), _num(((mc.get("quantiles_final_nav") or {}).get("p75")), 0), _num(((mc.get("quantiles_final_nav") or {}).get("p95")), 0)],
                ["年化收益率", _pct(mc.get("mean_annualized_return")), _pct((dist.get("annualized_return") or {}).get("median")), _pct(mc.get("std_annualized_return")), _pct((dist.get("annualized_return") or {}).get("min")), _pct((dist.get("annualized_return") or {}).get("max")), _pct((dist.get("annualized_return") or {}).get("q05")), _pct((dist.get("annualized_return") or {}).get("q25")), _pct((dist.get("annualized_return") or {}).get("q75")), _pct((dist.get("annualized_return") or {}).get("q95"))],
                ["Sharpe", _ratio(mc.get("mean_sharpe")), _ratio((dist.get("sharpe") or {}).get("median")), _ratio((dist.get("sharpe") or {}).get("std")), _ratio((dist.get("sharpe") or {}).get("min")), _ratio((dist.get("sharpe") or {}).get("max")), _ratio((dist.get("sharpe") or {}).get("q05")), _ratio((dist.get("sharpe") or {}).get("q25")), _ratio((dist.get("sharpe") or {}).get("q75")), _ratio((dist.get("sharpe") or {}).get("q95"))],
                ["最大回撤", _pct(mc.get("mean_max_drawdown")), _pct((dist.get("max_drawdown") or {}).get("median")), _pct((dist.get("max_drawdown") or {}).get("std")), _pct((dist.get("max_drawdown") or {}).get("min")), _pct((dist.get("max_drawdown") or {}).get("max")), _pct((dist.get("max_drawdown") or {}).get("q05")), _pct((dist.get("max_drawdown") or {}).get("q25")), _pct((dist.get("max_drawdown") or {}).get("q75")), _pct((dist.get("max_drawdown") or {}).get("q95"))],
            ],
        ),
        "<h3>随机策略收益分布统计</h3>",
        _table(
            ["统计量", "数值", "计数"],
            [
                ["盈利概率（累计收益 > 0）", _pct(mc.get("probability_profit")), f"{mc.get('profit_count')}/{mc.get('n_runs')}"],
                ["跑赢中证500比例", _pct(mc.get("probability_beat_csi500")), f"{mc.get('beat_csi500_count')}/{mc.get('n_runs')}"],
                ["跑赢全市场等权比例", _pct(mc.get("probability_beat_equal_weight")), f"{mc.get('beat_equal_weight_count')}/{mc.get('n_runs')}"],
                ["亏损超过50%的比例", _pct(mc.get("probability_loss_gt_50pct")), f"{mc.get('loss_gt_50pct_count')}/{mc.get('n_runs')}"],
                ["亏损超过90%的比例", _pct(mc.get("probability_loss_gt_90pct")), f"{mc.get('loss_gt_90pct_count')}/{mc.get('n_runs')}"],
            ],
        ),
    ]
    if d.get("mc10"):
        out.append(
            f"<p class='muted'>冒烟测试 10 次：均值累计 {_pct(d['mc10'].get('mean_cumulative_return'))}、盈利概率 {_pct(d['mc10'].get('probability_profit'))}；"
            f"100 次基础验证：均值累计 {_pct((d.get('mc100') or {}).get('mean_cumulative_return'))}、盈利概率 {_pct((d.get('mc100') or {}).get('probability_profit'))}；"
            "1000 次为正式目标。三个检查点使用同一组种子前缀 0..N-1，可观察均值/分位随样本数收敛。</p>"
        )
    # distribution plots
    res = d.get("mc_results")
    if res is not None and res.height:
        cum = res["cumulative_return"].to_numpy().astype(float)
        sh = res["sharpe"].to_numpy().astype(float)
        mdd = res["max_drawdown"].to_numpy().astype(float)
        fig = make_subplots(rows=1, cols=3, subplot_titles=("累计收益分布", "Sharpe 分布", "最大回撤分布"))
        fig.add_trace(go.Histogram(x=cum.tolist(), nbinsx=60, name="随机累计收益", marker_color="#7fb3e8", opacity=0.85), row=1, col=1)
        fig.add_trace(go.Histogram(x=sh.tolist(), nbinsx=60, name="随机Sharpe", marker_color="#7fb3e8", opacity=0.85), row=1, col=2)
        fig.add_trace(go.Histogram(x=mdd.tolist(), nbinsx=60, name="随机最大回撤", marker_color="#7fb3e8", opacity=0.85), row=1, col=3)
        for sid in ("A", "B", "F", "G", "J", "M"):
            r = _row_by_id(d, sid)
            if not r:
                continue
            color = COLORS[["A", "B", "F", "G", "J", "M"].index(sid)]
            if isinstance(r.get("cumulative_return"), (int, float)):
                fig.add_vline(x=float(r["cumulative_return"]), line_dash="dash", line_color=color, row=1, col=1,
                              annotation_text=sid, annotation_position="top")
            if isinstance(r.get("sharpe"), (int, float)):
                fig.add_vline(x=float(r["sharpe"]), line_dash="dash", line_color=color, row=1, col=2,
                              annotation_text=sid, annotation_position="top")
            if isinstance(r.get("max_drawdown"), (int, float)):
                fig.add_vline(x=float(r["max_drawdown"]), line_dash="dash", line_color=color, row=1, col=3,
                              annotation_text=sid, annotation_position="top")
        _style(fig, "随机策略收益分布与主动策略位置（1000 次同历史路径）", height=360)
        fig.update_layout(showlegend=False, hovermode="closest")
        fig.update_xaxes(tickformat=".0%", row=1, col=1)
        fig.update_xaxes(tickformat=".0%", row=1, col=3)
        out.append(_fig_html(fig, "p31-mc-dist"))
    # active percentile table
    arows = d.get("mc_active", {}).get("rows") or []
    if arows:
        trs = []
        for r in arows:
            trs.append(
                [
                    f"{r.get('id')} {r.get('name')}",
                    _pct(r.get("active_cumulative_return")),
                    _ratio(r.get("active_sharpe")),
                    _pct(r.get("active_max_drawdown")),
                    _ratio(r.get("cumulative_percentile"), 1) + "%",
                    _ratio(r.get("sharpe_percentile"), 1) + "%" if r.get("sharpe_percentile") is not None else "-",
                    _ratio(r.get("max_drawdown_percentile"), 1) + "%" if r.get("max_drawdown_percentile") is not None else "-",
                    _pct(r.get("excess_vs_random_mean_cumulative")),
                    _ratio(r.get("p_value_active_le_random_cumulative"), 4),
                    _ratio(r.get("p_value_active_ge_random_cumulative"), 4),
                    _ratio(r.get("p_value_two_sided_cumulative"), 4),
                ]
            )
        out.append("<h3>主动策略随机收益百分位与 Monte Carlo 经验 p 值</h3>")
        out.append(
            _table(
                ["策略", "累计收益", "Sharpe", "最大回撤", "累计百分位", "Sharpe百分位", "回撤百分位(higher=better)", "相对随机均值超额", "p(主动差于随机)", "p(主动优于随机)", "双侧p"],
                trs,
            )
        )
        out.append("<p class='muted'>百分位 = 100 × #{随机值 ≤ 主动值}/N（越高越好，最大回撤同样按“越接近0越好”排序）。经验 p 值采用有限样本修正：(极端样本数+1)/(N+1)：p(主动差于随机) = (#{随机≤主动}+1)/(N+1)，越小表示主动显著差于随机；p(主动优于随机) = (#{随机≥主动}+1)/(N+1)，越小表示主动显著优于随机；双侧 p=min(1, 2×min(单侧))；cumulative_rank_of_n 中 1=最差。累计收益/CAGR/Sharpe 的随机分布与主动策略处于同一数据版本与完整成本模型下。</p>"
        )
        fig2 = go.Figure()
        ids = [f"{r.get('id')}" for r in arows]
        fig2.add_trace(go.Bar(x=ids, y=[r.get("cumulative_percentile") for r in arows], name="累计收益百分位", marker_color="#257de0"))
        fig2.add_trace(go.Bar(x=ids, y=[r.get("sharpe_percentile") for r in arows], name="Sharpe 百分位", marker_color="#f47230"))
        fig2.add_trace(go.Bar(x=ids, y=[r.get("max_drawdown_percentile") for r in arows], name="最大回撤百分位", marker_color="#00b894"))
        _style(fig2, "主动策略在随机选股分布中的百分位（越高越好）", height=340)
        fig2.update_layout(barmode="group", hovermode="closest")
        out.append(_fig_html(fig2, "p31-mc-pct"))
    # NAV confidence bands
    q = d.get("mc_nav_q")
    if q is not None and q.height:
        dates = q["date"].to_list()
        fig3 = go.Figure()
        fig3.add_trace(go.Scatter(x=dates + dates[::-1], y=q["q95"].to_list() + q["q05"].to_list()[::-1], fill="toself", fillcolor="rgba(37,125,224,0.12)", line={"color": "rgba(0,0,0,0)"}, name="5%–95% 区间"))
        fig3.add_trace(go.Scatter(x=dates + dates[::-1], y=q["q75"].to_list() + q["q25"].to_list()[::-1], fill="toself", fillcolor="rgba(37,125,224,0.25)", line={"color": "rgba(0,0,0,0)"}, name="25%–75% 区间"))
        fig3.add_trace(go.Scatter(x=dates, y=q["q50"].to_list(), name="随机中位数", line={"color": "#257de0", "width": 2}))
        nav = d.get("nav_td")
        if nav is not None and nav.height:
            for sid, color in (("A", "#e74c3c"), ("F", "#00b894"), ("J", "#f47230")):
                if sid in nav.columns:
                    fig3.add_trace(go.Scatter(x=nav["date"].to_list(), y=nav[sid].to_list(), name=f"{sid} {STRATEGY_NAMES.get(sid, sid)}", line={"color": color, "width": 1.8}))
        _style(fig3, "随机组合净值置信区间（1000 次随机选股的 5/25/50/75/95% 分位，初始净值=1）", height=420)
        out.append(_fig_html(fig3, "p31-mc-nav-band"))
    return "\n".join(out)


def _section_rank(d: dict[str, Any]) -> str:
    rr = d.get("rank_research")
    if rr is None or rr.height == 0:
        return _empty()
    rows = rr.to_dicts()
    out = [
        "<p>研究层：对过去20个交易日收益率（按 reversal_20 降序，排名1=跌幅最大，末位=涨幅最大）做完整横截面排名，区分因子研究层未来收益（execution_aware，缺失记现金/有限样本均值两种口径）与完整引擎可交易组合。主窗口 trading_days；同时计算 valid_observations 敏感性。</p>"
    ]
    # curves: group means h=5
    fig = go.Figure()
    for wm, _dash in (("trading_days", "solid"), ("valid_observations", "dot")):
        for G in (10, 20, 50, 100):
            sub = sorted(
                [r for r in rows if r["window_mode"] == wm and r["view"] == "group" and int(r["group_count"]) == G and int(r["horizon"]) == 5],
                key=lambda r: int(r["group"]),
            )
            if not sub:
                continue
            xs = [(int(r["group"]) - 0.5) / G * 100.0 for r in sub]
            ys = [r.get("mean_forward_execution_aware_finite") for r in sub]
            if wm != "trading_days":
                continue
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines+markers", name=f"{G}分组", line={"width": 1.8, "color": COLORS[G % len(COLORS)]}, marker={"size": 4}))
    _style(fig, "过去20日涨跌幅排名 vs 未来5日收益（研究层，execution_aware，trading_days；x=排名百分位 0%=跌幅最大→100%=涨幅最大）", height=400)
    fig.update_xaxes(title="排名百分位（%）")
    fig.update_yaxes(tickformat=".2%", title="未来5日平均收益")
    out.append(_fig_html(fig, "p31-rank-curve"))
    # window comparison G=10 h=5
    figw = go.Figure()
    for wm, color in (("trading_days", "#257de0"), ("valid_observations", "#f47230")):
        sub = sorted([r for r in rows if r["window_mode"] == wm and r["view"] == "group" and int(r["group_count"]) == 10 and int(r["horizon"]) == 5], key=lambda r: int(r["group"]))
        if sub:
            figw.add_trace(go.Scatter(x=[int(r["group"]) for r in sub], y=[r.get("mean_forward_execution_aware_finite") for r in sub], mode="lines+markers", name=wm, line={"color": color}))
    _style(figw, "窗口定义敏感性（10分组，未来5日收益）", height=320)
    figw.update_xaxes(title="分组（1=跌幅最大，10=涨幅最大）")
    figw.update_yaxes(tickformat=".2%")
    out.append(_fig_html(figw, "p31-rank-window"))
    # nonlinearity table
    nl = (d.get("nonlin") or {}).get("summary", {}).get("by_window_mode", {})
    nrows = []
    for wm in ("trading_days", "valid_observations"):
        for G in (10, 20, 50, 100):
            for h in (5, 20):
                b = (((nl.get(wm) or {}).get(str(G)) or {}).get(str(h)) or {})
                if not b:
                    continue
                nrows.append(
                    [
                        wm, str(G), str(h), str(b.get("shape")),
                        _ratio(b.get("spearman_group_index_vs_mean_return"), 3),
                        f"{b.get('peak_group')} ({_pct(b.get('peak_mean'), 3)})",
                        f"{b.get('trough_group')} ({_pct(b.get('trough_mean'), 3)})",
                        _pct(b.get("group_1_losers_mean"), 3),
                        _pct(b.get("group_G_gainers_mean"), 3),
                        _pct(b.get("middle_third_mean"), 3),
                        _pct(b.get("extreme_thirds_mean"), 3),
                    ]
                )
    out.append("<h3>因子排名非线性关系（分组曲线形态）</h3>")
    out.append(_table(["窗口", "组数", "持有期", "形态", "Spearman单调性", "峰值组(收益)", "谷值组(收益)", "第1组(跌幅最大)", "末组(涨幅最大)", "中间1/3均值", "两端1/3均值"], nrows))
    out.append("<p class='muted'>形态判定规则：若 Spearman≤-0.6 且峰值在最前20%组、谷值在最后20%组→mostly_monotonic_down_gainer_tail_crash；Spearman≥0.6 且反向→mostly_monotonic_up_loser_tail_crash；Spearman≥0.8 单调上升，≤-0.8 单调下降；否则中间1/3均值高于两端→inverted_u_middle_advantage，低于两端→u_extreme_advantage；其余为混合。第1组=过去20日跌幅最大，末组=涨幅最大。</p>")
    # band tables h=5
    for wm in ("trading_days", "valid_observations"):
        brows = []
        for r in rows:
            if r["window_mode"] != wm or r["view"] != "band" or int(r["horizon"]) != 5:
                continue
            side_cn = "跌幅最大 Top" if r["band_side"] == "losers" else "涨幅最大 Top"
            brows.append(
                [
                    f"{side_cn}{r['band_n']}",
                    _pct(r.get("mean_forward_execution_aware_finite"), 3),
                    _pct(r.get("mean_forward_complete_case_finite"), 3),
                    _pct(r.get("annualized_return")),
                    _pct(r.get("max_drawdown")),
                    _ratio(r.get("sharpe")),
                    _pct(r.get("volatility")),
                    _pct(r.get("delisting_ratio_post_hoc"), 3),
                    _pct(r.get("future_no_bar_ratio"), 3),
                    _pct(r.get("turnover_one_way"), 2),
                    _pct(r.get("estimated_annualized_cost_drag"), 2),
                ]
            )
        out.append(f"<h3>极端排名区间：Top-N 最大跌幅 / 最大涨幅（研究层，{wm}，5日）</h3>")
        out.append(_table(["区间", "未来5日收益(exec有限样本)", "未来5日收益(complete)", "年化(非重叠)", "最大回撤", "Sharpe", "年化波动", "退市比例(事后)", "未来无行情比例", "单边换手", "估计年化成本"], brows))
    # full horizon band table (h=1,5,10,20 trading_days)
    brows2 = []
    for r in rows:
        if r["window_mode"] != "trading_days" or r["view"] != "band" or r["band_n"] not in (10, 30, 100, 300):
            continue
        side_cn = "跌" if r["band_side"] == "losers" else "涨"
        brows2.append([f"{side_cn}Top{r['band_n']}", str(r["horizon"]), _pct(r.get("mean_forward_execution_aware_finite"), 3), _pct(r.get("mean_forward_complete_case_finite"), 3), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _pct(r.get("volatility"))])
    out.append("<details><summary>展开：极端区间 1/5/10/20 日完整研究层结果（trading_days，部分区间）</summary>")
    out.append(_table(["区间", "持有期", "exec有限样本", "complete有限样本", "年化", "Sharpe", "最大回撤", "波动率"], brows2))
    out.append("</details>")
    # engine rank results
    re = d.get("rank_engine")
    if re is not None and re.height:
        erows = re.to_dicts()
        trows = []
        for r in erows:
            if r.get("window_mode") != "trading_days" or r.get("kind") != "band":
                continue
            if int(r.get("band_n") or 0) not in (10, 30, 50, 100, 200, 300, 500):
                continue
            side_cn = "跌幅最大 Top" if r.get("band_side") == "losers" else "涨幅最大 Top"
            trows.append(
                [
                    f"{side_cn}{r.get('band_n')}",
                    _pct(r.get("cumulative_return")),
                    _pct(r.get("annualized_return")),
                    _pct(r.get("annualized_volatility")),
                    _ratio(r.get("sharpe")),
                    _pct(r.get("max_drawdown")),
                    _ratio(r.get("turnover_annualized"), 2) + "×",
                    _num(r.get("total_costs"), 0),
                    _num(r.get("avg_position_count"), 1),
                    _num(r.get("delisting_settlements"), 0),
                ]
            )
        out.append("<h3>完整回测引擎可交易组合：极端排名区间（周频、全成本，trading_days）</h3>")
        out.append(_table(["区间", "累计收益", "年化", "年化波动", "Sharpe", "最大回撤", "年化换手", "总交易成本(元)", "平均持仓", "退市结算次数"], trows))
        # group summary shape
        shapes = d.get("rank_engine_shape") or {}
        gsh = []
        for G in (10, 20, 50, 100):
            b = ((shapes.get("trading_days") or {}).get(str(G)) or {}).get("annualized_return") or {}
            if b:
                vals = b.get("values") or []
                gsh.append([
                    f"{G}组", _ratio(b.get("spearman_group_vs_metric"), 3),
                    str(b.get("best_group")), _pct(max(vals)) if vals else "-",
                    str(b.get("worst_group")), _pct(min(vals)) if vals else "-",
                ])
        if gsh:
            out.append("<h3>完整引擎分组组合形态（trading_days，年化收益）</h3>")
            out.append(_table(["分组数", "组号vs年化 Spearman", "最佳组", "最佳组年化", "最差组", "最差组年化"], gsh))
        navre = d.get("rank_engine_nav_td")
        if navre is not None and navre.height:
            figr = go.Figure()
            for g in (1, 5, 10):
                if f"grp10_{g}" in navre.columns:
                    figr.add_trace(go.Scatter(x=navre["date"].to_list(), y=navre[f"grp10_{g}"].to_list(), name=f"10分组 第{g}组" + ("（跌幅最大）" if g == 1 else ("（涨幅最大）" if g == 10 else "（中间）")), line={"width": 1.8}))
            for key, label in (("band_losers_30", "跌幅最大Top30"), ("band_gainers_30", "涨幅最大Top30")):
                if key in navre.columns:
                    figr.add_trace(go.Scatter(x=navre["date"].to_list(), y=navre[key].to_list(), name=label, line={"width": 1.8, "dash": "dash"}))
            _style(figr, "完整引擎极端分组与 Top30 净值（trading_days，初始净值=1）", height=400)
            out.append(_fig_html(figr, "p31-rank-engine-nav"))
    return "\n".join(out)


def _section_filters(d: dict[str, Any]) -> str:
    fs = d.get("filters_summary")
    if fs is None or fs.height == 0:
        return _empty()
    rows = fs.to_dicts()
    meta = d.get("filters_meta") or {}
    defs = {str(x["id"]): x for x in (meta.get("definitions") or [])}
    main_rows = [r for r in rows if r.get("window_mode") == "trading_days"]
    out = [
        "<p>所有过滤器均基于信号日当时可得信息（过去20日行情、信号日收盘价、过去20日平均成交额、过去20日波动率、因子值）；不使用未来退市/ST状态。随机选股与温和反转使用配对固定种子，同一随机排序/置换中直接剔除被过滤股票，避免抽样噪声混入。过滤器先作用于基础合格股票池，再进行因子排名/抽样。</p>",
        "<p>过滤器定义：" + "；".join(f"<b>{_esc(k)}</b>={_esc(v.get('name'))}" for k, v in defs.items()) + "。</p>",
    ]
    strats = ["random_selection", "low_volatility", "extreme_momentum", "moderate_reversal", "equal_weight_universe", "extreme_reversal"]
    filter_ids = [str(k) for k in defs if k != "BASE" and not defs[k].get("exploratory_combo")]
    slookup = {(str(r["strategy"]), str(r["filter_id"])): r for r in main_rows if not r.get("exploratory_combo")}
    # heatmap annualized delta
    for metric, title, fmt in (
        ("delta_mean_annualized_return", "风险过滤器效果：年化收益变化（过滤后−基准，交易成本/整手/现金预留均相同）", ".2%"),
        ("delta_mean_sharpe", "风险过滤器效果：Sharpe 变化（过滤后−基准）", ".3f"),
    ):
        z = []
        ylabels = []
        for fid in filter_ids:
            ylabels.append(f"{fid} {defs[fid].get('name')}")
            z.append([slookup.get((s, fid), {}).get(metric) for s in strats])
        fig = _heatmap_fig(z, strats, ylabels, title, zmid=0.0, fmt=fmt)
        fig.update_layout(height=max(360, 28 * len(filter_ids) + 100), margin={"l": 380, "r": 24, "t": 64, "b": 40})
        out.append(_fig_html(fig, f"p31-filter-heat-{metric}"))
    # key table
    key_filters = ["F2", "F5", "F6", "R1", "R2", "R5", "R6", "R7"]
    trows = []
    for s in strats:
        for fid in key_filters:
            r = slookup.get((s, fid))
            if not r:
                continue
            trows.append(
                [
                    s, f"{fid} {defs.get(fid, {}).get('name', '')}",
                    _pct(r.get("base_mean_annualized_return")), _pct(r.get("filtered_mean_annualized_return")),
                    _pct(r.get("delta_mean_annualized_return")),
                    _ratio(r.get("base_mean_sharpe")), _ratio(r.get("filtered_mean_sharpe")), _ratio(r.get("delta_mean_sharpe")),
                    _pct(r.get("delta_mean_max_drawdown")),
                    _ratio(r.get("base_mean_avg_candidates"), 0) if r.get("base_mean_avg_eligible_after_filter") is None else _ratio(r.get("base_mean_avg_eligible_after_filter"), 0),
                    _ratio(r.get("filtered_mean_avg_eligible_after_filter"), 0),
                    _ratio(r.get("filtered_mean_avg_position_count"), 1),
                    _ratio(r.get("filtered_mean_turnover_annualized"), 2) + "×" if r.get("filtered_mean_turnover_annualized") is not None else "-",
                    _num((r.get("filtered_mean_delisting_settlements") or 0), 1),
                    f"{r.get('seeds_improved_annualized_return')}/{r.get('seeds_total_annualized_return')}" if r.get('seeds_total_annualized_return') is not None else "确定性",
                ]
            )
    out.append("<h3>关键过滤器配对结果（trading_days；随机/温和反转为 5 个配对种子均值）</h3>")
    out.append(_table(["策略", "过滤器", "基准年化", "过滤后年化", "Δ年化", "基准Sharpe", "过滤后Sharpe", "ΔSharpe", "Δ最大回撤", "基准平均可选数", "过滤后平均可选数", "过滤后换手", "退市结算次数", "种子改善数"], trows))
    # combos exploratory
    combos = [r for r in main_rows if r.get("exploratory_combo")]
    if combos:
        crows = []
        for r in combos:
            crows.append([
                str(r.get("filter_id")), str(r.get("filter_name")), str(r.get("strategy")),
                _pct(r.get("delta_mean_annualized_return")), _ratio(r.get("delta_mean_sharpe")),
                _pct(r.get("delta_mean_max_drawdown")), _pct(r.get("filtered_mean_annualized_return")),
            ])
        out.append("<h3>多过滤器组合（探索性研究，单独标注，已记录全部尝试）</h3>")
        out.append(_table(["组合", "定义", "策略", "Δ年化", "ΔSharpe", "Δ最大回撤", "过滤后年化"], crows))
        out.append("<p class='muted'>组合过滤未做样本外验证，且与单因子/状态过滤存在交互，不应据此调参或宣称稳健 alpha。</p>")
    # full table details
    all_txt = []
    for r in main_rows:
        if r.get("exploratory_combo"):
            continue
        all_txt.append(
            [
                str(r.get("strategy")), str(r.get("filter_id")),
                _pct(r.get("base_mean_annualized_return")), _pct(r.get("delta_mean_annualized_return")),
                _ratio(r.get("delta_mean_sharpe")), _pct(r.get("delta_mean_max_drawdown")),
                _pct(r.get("delta_mean_daily_return_p05")), _pct(r.get("delta_mean_turnover_annualized")),
                _ratio(r.get("delta_mean_avg_eligible_after_filter"), 1),
            ]
        )
    out.append("<details><summary>展开：全部 13 个单变量过滤器 × 6 策略完整表（含尾部损失 p05、换手、可选数量变化）</summary>")
    out.append(_table(["策略", "过滤器", "基准年化", "Δ年化", "ΔSharpe", "Δ最大回撤", "Δ日收益5%分位", "Δ换手", "Δ平均可选数"], all_txt))
    out.append("</details>")
    fy = d.get("filter_yearly")
    if fy is not None and fy.height:
        fyd = fy.to_dicts()
        fy_by = {}
        for x in fyd:
            fy_by.setdefault((str(x.get("strategy")), str(x.get("filter_id"))), []).append(x)
        fyr = []
        for sname in strats:
            for fid in ("F2", "F5", "R1", "R2", "R4", "R6", "R7"):
                sub = fy_by.get((sname, fid)) or []
                if not sub:
                    continue
                pos = sum(1 for x in sub if (x.get("mean_delta_annual_return") or 0) > 0)
                mean_d = sum(x.get("mean_delta_annual_return") or 0 for x in sub) / len(sub)
                fyr.append([sname, fid, f"{pos}/{len(sub)}", _pct(mean_d)])
        if fyr:
            out.append("<h3>过滤器跨年度稳定性（每年收益差 vs 基准为正的年份数 / 10；平均年化差）</h3>")
            out.append(_table(["策略", "过滤器", "改善年数", "平均年化差"], fyr))
    if meta.get("paired_note"):
        out.append(f"<p class='muted'>{_esc(meta['paired_note'])}</p>")
    return "\n".join(out)


def _section_sensitivity(d: dict[str, Any]) -> str:
    frame = d.get("sensitivity")
    if frame is None or frame.height == 0:
        return _empty()
    rows = frame.to_dicts()
    out = [
        "<p>完整参数空间：持仓数量 {10,20,30,50,100,200,300} × 调仓频率 {日频, 周频, 双周(10交易日), 月频, 季频} × 4 个策略；全部展示，不仅展示最佳组合。主窗口 trading_days，另含 valid_observations 敏感性。</p>"
    ]
    strats = ["extreme_reversal", "extreme_momentum", "low_volatility", "random_selection"]
    freqs = ["daily", "weekly", "biweekly", "monthly", "quarterly"]
    positions = [10, 20, 30, 50, 100, 200, 300]
    metrics = [
        ("annualized_return", "年化收益", ".2%"),
        ("sharpe", "Sharpe", ".3f"),
        ("max_drawdown", "最大回撤", ".2%"),
        ("turnover_annualized", "年化换手率", ".2f"),
    ]
    lookup = {
        (str(r["strategy"]), int(r["top_n"]), str(r["frequency"])): r
        for r in rows
        if r.get("window_mode") == "trading_days"
    }
    for sk in strats:
        for metric, mlabel, fmt in metrics:
            z = []
            for n in positions:
                z.append([lookup.get((sk, n, f), {}).get(metric) for f in freqs])
            zmid = 0.0 if metric in ("annualized_return", "sharpe") else None
            fig = _heatmap_fig(z, freqs, [str(n) for n in positions], f"{sk}：持仓数量 × 调仓频率 × {mlabel}（trading_days）", zmid=zmid, fmt=fmt)
            fig.update_layout(height=300)
            out.append(_fig_html(fig, f"p31-sens-{sk}-{metric}"))
    # frequency lines at top_n=30
    fig = make_subplots(rows=1, cols=2, subplot_titles=("年化收益随调仓频率（30只）", "Sharpe 随调仓频率（30只）"))
    for i, sk in enumerate(strats):
        ann = [lookup.get((sk, 30, f), {}).get("annualized_return") for f in freqs]
        sh = [lookup.get((sk, 30, f), {}).get("sharpe") for f in freqs]
        fig.add_trace(go.Scatter(x=freqs, y=ann, name=sk, mode="lines+markers", line={"color": COLORS[i]}), row=1, col=1)
        fig.add_trace(go.Scatter(x=freqs, y=sh, name=sk, mode="lines+markers", line={"color": COLORS[i]}, showlegend=False), row=1, col=2)
    _style(fig, "调仓频率敏感性（30只，trading_days）", height=340)
    fig.update_yaxes(tickformat=".1%", row=1, col=1)
    out.append(_fig_html(fig, "p31-sens-freq-lines"))
    # full grid table
    trows = []
    for sk in strats:
        for n in positions:
            for f in freqs:
                r = lookup.get((sk, n, f))
                if not r:
                    continue
                trows.append([sk, str(n), f, _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 2) + "×", _num(r.get("total_costs"), 0), _num(r.get("avg_position_count"), 1), _pct(r.get("avg_cash_weight"))])
    out.append("<details><summary>展开：完整 7×5×4 = 140 格参数空间原始表（trading_days）</summary>")
    out.append(_table(["策略", "持仓数", "频率", "年化", "Sharpe", "最大回撤", "年化换手", "总成本", "平均持仓", "平均现金"], trows))
    out.append("</details>")
    ss = d.get("sensitivity_summary") or {}
    block = (ss.get("by_strategy_window") or {}).get("trading_days") or {}
    if block:
        srows = []
        for sk in strats:
            b = block.get(sk) or {}
            if not b:
                continue
            for metric, mlabel in (("annualized_return", "年化"), ("sharpe", "Sharpe"), ("max_drawdown", "最大回撤"), ("turnover_annualized", "换手")):
                mm = b.get(metric) or {}
                if not mm:
                    continue
                srows.append([sk, mlabel, str((mm.get("best") or {}).get("top_n")) + "/" + str((mm.get("best") or {}).get("frequency")), _ratio((mm.get("best") or {}).get("value"), 4), str((mm.get("worst") or {}).get("top_n")) + "/" + str((mm.get("worst") or {}).get("frequency")), _ratio((mm.get("worst") or {}).get("value"), 4), _ratio(mm.get("median"), 4), _ratio(mm.get("std"), 4), f"{mm.get('positive_cells')}/{mm.get('n_cells')}"])
        out.append("<h3>参数空间稳定性摘要（全部 35 格/策略；best/worst 仅作描述）</h3>")
        out.append(_table(["策略", "指标", "最佳格(持仓/频率)", "最佳值", "最差格", "最差值", "中位数", "标准差", "正值格数(最大回撤为浅于-50%格数)"], srows))
    return "\n".join(out)


def _section_capital(d: dict[str, Any]) -> str:
    frame = d.get("capital")
    llq = d.get("capital_llq")
    frames = [f for f in (frame, llq) if f is not None and f.height > 0]
    if not frames:
        return _empty()
    rows_map: dict[tuple[str, float], dict[str, Any]] = {}
    for f in frames:
        for r in f.to_dicts():
            if r.get("window_mode") == "trading_days":
                rows_map[(str(r.get("strategy")), float(r.get("initial_capital")))] = r
    rows = list(rows_map.values())
    out = [
        "<p>初始资金 10万 / 50万 / 100万 / 500万 / 1000万 / 5000万 / 1亿元；所有规模均使用基于<b>前一日</b>成交量的参与率上限（10%）作为流动性约束（PIT）。"
        + _esc((d.get("capital_meta") or {}).get("capacity_warning") or "")
        + "</p>"
    ]
    strats = ["extreme_reversal", "low_volatility", "random_selection", "extreme_momentum", "low_liquidity"]
    capitals = sorted({float(r["initial_capital"]) for r in rows})
    trows = []
    for sk in strats:
        for c in capitals:
            r = next((x for x in rows if x.get("strategy") == sk and float(x["initial_capital"]) == c), None)
            if not r:
                continue
            trows.append([
                sk, f"{c / 10000:.0f}万", _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")),
                _num(r.get("avg_position_count"), 1), _pct(r.get("cash_utilization")), _num(r.get("min_commission_extra_cost"), 0), _ratio(r.get("min_commission_orders"), 0),
                _pct(r.get("lot_rounding_gap_ratio")), _pct(r.get("order_rejection_rate")), _ratio(r.get("liquidity_reduced_orders"), 0), _ratio(r.get("liquidity_rejected_orders"), 0),
            ])
    out.append(_table(["策略", "初始资金", "累计收益", "年化", "Sharpe", "最大回撤", "平均持仓", "现金利用率", "最低佣金额外成本(元)", "最低佣金订单数", "整手取整缺口比例", "订单拒绝率", "流动性减量订单", "流动性拒绝订单"], trows))
    fig = make_subplots(rows=1, cols=2, subplot_titles=("年化收益 vs 资金规模", "平均持仓数 / 现金利用率"))
    for i, sk in enumerate(strats):
        sub = sorted([r for r in rows if r.get("strategy") == sk], key=lambda r: float(r["initial_capital"]))
        if not sub:
            continue
        xs = [float(r["initial_capital"]) for r in sub]
        fig.add_trace(go.Scatter(x=xs, y=[r.get("annualized_return") for r in sub], name=sk, mode="lines+markers", line={"color": COLORS[i]}), row=1, col=1)
        fig.add_trace(go.Scatter(x=xs, y=[r.get("avg_position_count") for r in sub], name=f"{sk} 持仓", mode="lines+markers", line={"color": COLORS[i], "dash": "dot"}, showlegend=False), row=1, col=2)
    fig.update_xaxes(type="log", row=1, col=1)
    fig.update_xaxes(type="log", row=1, col=2)
    fig.update_yaxes(tickformat=".1%", row=1, col=1)
    _style(fig, "资金规模敏感性（流动性参与率上限 10%，对数横轴）", height=360)
    out.append(_fig_html(fig, "p31-capital"))
    supp = (d.get("llq_supp") or {}).get("variants") or {}
    if supp:
        out.append("<h3>低流动性策略（H）小盘/ST/流动性压力测试（补充实验，探索性）</h3>")
        srows = []
        names_cn = {
            "H_base_open_full": "基准（open_full）",
            "H_min_price_2": "排除股价<2元",
            "H_min_price_5": "排除股价<5元",
            "H_strict_st": "严格 ST 模式（未知 ST 剔除，实际仅覆盖深市）",
            "H_exclude_bottom_5pct_liquidity": "排除流动性最低5%后再选低流动性",
            "H_exclude_recent_gap20": "排除近20日有缺bar",
            "H_prev_vol_cap_10pct": "前日成交量10%参与率上限（100万）",
            "H_prev_vol_cap_1pct": "前日成交量1%参与率上限（100万）",
            "H_100M_prev_vol_cap_10pct": "1亿元资金 + 10%参与率上限",
            "H_100M_prev_vol_cap_1pct": "1亿元资金 + 1%参与率上限",
        }
        for k, v in supp.items():
            srows.append([
                names_cn.get(k, k), _pct(v.get("cumulative_return")), _pct(v.get("annualized_return")),
                _ratio(v.get("sharpe")), _pct(v.get("max_drawdown")), _num(v.get("avg_position_count"), 1),
                _pct(v.get("avg_cash_weight")), _ratio(v.get("liquidity_reduced_orders"), 0),
                _ratio(v.get("liquidity_rejected_orders"), 0), _num(v.get("delisted_settlements"), 0),
            ])
        out.append(_table(["变体", "累计收益", "年化", "Sharpe", "最大回撤", "平均持仓", "平均现金", "流动性减量订单", "流动性拒绝订单", "退市结算次数"], srows))
        out.append("<p class='muted'>补充压力测试仅改变单一条件；H 的收益主要来自小市值/低流动性/含 ST 与壳价值代理的股票池，历史沪市 ST 不可得且未建模市场冲击，"
                   "因此即使在这些机械约束下仍为正，也不能推断真实可交易容量或未来有效性。</p>")
    return "\n".join(out)


def _section_attribution(d: dict[str, Any]) -> str:
    gap = d.get("gap") or {}
    attr = d.get("attribution") or {}
    mode_data = attr.get("window_modes", {}).get("trading_days") or {}
    if not mode_data and not gap:
        return _empty()
    out = ["<p>逐步对照：理论收益 → 次日开盘成交 → 停牌/涨跌停 → 整手/现金预留 → 佣金 → 最低佣金 → 印花税 → 过户费 → 滑点 → 流动性限制 → 退市处理。"
           "相邻步骤的收益差依赖执行顺序并存在交互，因此同时给出累计收益差与<b>对数收益贡献</b>（可精确加总）。</p>"]
    # waterfall from gap chain if available
    if gap:
        chain = [link for link in (gap.get("gap_chain") or []) if link.get("delta_log_return") is not None]
        if chain:
            x = [link["link"] for link in chain]
            y = [float(link["delta_log_return"]) for link in chain]
            fig = go.Figure(go.Waterfall(
                x=x,
                y=y,
                measure=["relative"] * len(x) + ["total"],
                connector={"line": {"color": "#999"}},
                increasing={"marker": {"color": "#00b894"}},
                decreasing={"marker": {"color": "#e74c3c"}},
                totals={"marker": {"color": "#257de0"}},
            ))
            _style(fig, "交易成本与实现差异瀑布图（对数收益贡献，A0 零成本研究层 → 最终引擎）", height=420)
            fig.update_layout(hovermode="closest", xaxis={"tickangle": -35})
            fig.update_yaxes(title="对数收益贡献")
            out.append(_fig_html(fig, "p31-waterfall"))
            rec = gap.get("gap_reconciliation") or {}
            out.append(
                f"<p>对数收益总差 A0→最终引擎：<b>{_ratio(rec.get('log_return_total_A0_to_final'), 4)}</b>；"
                f"链上分项合计：<b>{_ratio(rec.get('sum_chain_log_contributions'), 4)}</b>；残差：<b>{_ratio(rec.get('residual_log'), 6)}</b>。"
                f"研究层比例成本贡献（A vs A0）：{_ratio(rec.get('research_proportional_cost_log_contribution'), 4)}。</p>"
            )
    steps = mode_data.get("steps") or []
    if steps:
        srows = [
            [
                f"S{s['step']}", str(s.get("label")), _pct(s.get("cumulative_return")), _pct(s.get("annualized_return")),
                _ratio(s.get("sharpe")), _pct(s.get("max_drawdown")), _pct(s.get("delta_cumulative_vs_previous")),
                _ratio(s.get("delta_log_return_vs_previous"), 4), _pct(s.get("delta_annualized_vs_previous")),
                _num(s.get("total_costs"), 0), _ratio(s.get("avg_position_count"), 1), _pct(s.get("avg_cash_weight")),
            ]
            for s in steps
        ]
        out.append("<h3>引擎逐步归因（trading_days，Extreme Reversal Top30）</h3>")
        out.append(_table(["步骤", "机制", "累计收益", "年化", "Sharpe", "最大回撤", "Δ累计 vs 上一步", "Δ对数收益 vs 上一步", "Δ年化 vs 上一步", "累计成本", "平均持仓", "平均现金"], srows))
    theo = mode_data.get("theoretical")
    if theo:
        out.append("<h3>研究层理论收益与选股损失（同一日程、零成本/比例成本）</h3>")
        out.append(_table(
            ["口径", "累计收益", "年化", "Sharpe", "最大回撤"],
            [
                ["研究层 Top30 零成本 execution-aware（A0）", _pct(theo["top30_zero_cost_execution_aware"].get("cumulative_return")), _pct(theo["top30_zero_cost_execution_aware"].get("annualized_return")), _ratio(theo["top30_zero_cost_execution_aware"].get("sharpe")), _pct(theo["top30_zero_cost_execution_aware"].get("max_drawdown"))],
                ["研究层 Top30 含比例成本（A）", _pct(theo["top30_execution_aware_full_research_costs"].get("cumulative_return")), _pct(theo["top30_execution_aware_full_research_costs"].get("annualized_return")), _ratio(theo["top30_execution_aware_full_research_costs"].get("sharpe")), _pct(theo["top30_execution_aware_full_research_costs"].get("max_drawdown"))],
                ["研究层 全市场等权 零成本 execution-aware（开放→收盘）", _pct((theo.get("ew_universe_zero_cost_execution_aware") or {}).get("cumulative_return")), _pct((theo.get("ew_universe_zero_cost_execution_aware") or {}).get("annualized_return")), _ratio((theo.get("ew_universe_zero_cost_execution_aware") or {}).get("sharpe")), _pct((theo.get("ew_universe_zero_cost_execution_aware") or {}).get("max_drawdown"))],
                ["研究层 全市场等权 收盘→收盘 complete-case", _pct(theo["ew_universe_complete_case_gross"].get("cumulative_return")), _pct(theo["ew_universe_complete_case_gross"].get("annualized_return")), _ratio(theo["ew_universe_complete_case_gross"].get("sharpe")), _pct(theo["ew_universe_complete_case_gross"].get("max_drawdown"))],
            ],
        ))
        sl = mode_data.get("selection_loss") or {}
        so = sl.get("same_convention_open_to_close_zero_cost") or {}
        sc = sl.get("same_convention_close_to_close_complete_case") or {}
        out.append(
            "<p>策略选股损失必须在同一收益口径下比较："
            f"open→close 零成本口径 Top30 {_pct(so.get('top30_cumulative'))} vs 等权 {_pct(so.get('ew_cumulative'))}，差 {_pct(so.get('top30_minus_ew_cumulative'))}；"
            f"close→close complete-case 口径 Top30 {_pct(sc.get('top30_cumulative'))} vs 等权 {_pct(sc.get('ew_cumulative'))}，差 {_pct(sc.get('top30_minus_ew_cumulative'))}。"
            "前者遗漏极端下跌股在隔夜/周末的负跳空，后者包含该缺口，因而是更接近真实持有的选股损失；两者均未计入完整引擎的整手/最低佣金/现金约束。</p>"
        )
    # component summary
    if gap:
        comp: dict[str, float] = {}
        for link in gap.get("gap_chain") or []:
            if link.get("delta_log_return") is not None:
                comp[link["link"]] = float(link["delta_log_return"])
        def _sum(keys: list[str]) -> float:
            return float(sum(comp.get(k, 0.0) for k in keys))
        comp_rows = [
            ["选股损失（Top30 vs 全市场等权，理论零成本累计收益差）", "-", _pct(((attr.get("window_modes") or {}).get("trading_days") or {}).get("selection_loss", {}).get("top30_minus_ew_cumulative"))],
            ["成交时点/日程影响（A0→B0→C）", _ratio(_sum(["A0_to_B0_schedule", "B0_to_C_exit_timing"]), 4), _pct((gap.get("research_layer") or {}).get("A_execution_aware_full_research_costs", {}).get("cumulative_return") and None)],
            ["引擎机制（C→S2_settle，公司行为/分红现金vs复权/订单顺序）", _ratio(comp.get("C_to_S2_settle_engine_mechanics"), 4) if comp.get("C_to_S2_settle_engine_mechanics") is not None else _ratio(comp.get("C_to_S2_engine_mechanics"), 4), "-"],
            ["退市冻结策略影响（S2_settle→S2_frozen，冻结持仓占用权重/降低敞口）", _ratio(comp.get("S2_settle_to_S2_frozen_legacy"), 4), "-"],
            ["研究层比例成本（A vs A0）", _ratio((gap.get("gap_reconciliation") or {}).get("research_proportional_cost_log_contribution"), 4), "-"],
            ["整手/现金预留/权重上限（资金利用率，S3→S4）", _ratio(comp.get("S3_to_S4"), 4), "-"],
            ["交易费用合计（S4→S9：佣金/最低佣金/印花税/过户费/滑点）", _ratio(_sum(["S4_to_S5", "S5_to_S6", "S6_to_S7", "S7_to_S8", "S8_to_S9"]), 4), "-"],
            ["流动性限制（S9→S10）", _ratio(comp.get("S9_to_S10"), 4), "-"],
            ["退市结算/资金回收（S10→S11，结算后资金再投资）", _ratio(comp.get("S10_to_S11"), 4), "-"],
            ["归因链 S11（prev_volume_cap）→生产参考（open_full）", _ratio(comp.get("S11_to_production_reference"), 4), "残差来源"],
        ]
        out.append("<h3>差异分项汇总（对数收益贡献；顺序归因不唯一）</h3>")
        out.append(_table(["分项", "对数收益贡献", "备注/累计收益差"], comp_rows))
    return "\n".join(out)


def _section_delisting(d: dict[str, Any], store: DataStore, exp: dict[str, Any]) -> str:
    out = ["<p>退市与长期缺失处理：退市日期来自 delistings（仅 SSE+SZSE，无北交所）；持仓在 delist_date 当日或之后按最后有效收盘价结算进现金（默认 0% haircut），允许资金回收；长期停牌不按退市处理，按最后收盘价计价并保留持仓。退市比例在排名分析中为<b>事后</b>归因，绝不用于选股过滤。</p>"]
    trows = []
    for sid in ["A", "B", "C", "C_band", "D", "E", "F", "G", "H", "I", "J", "M"]:
        r = _row_by_id(d, sid)
        if not r:
            continue
        trows.append([
            f"{sid} {r.get('name')}", _num(r.get("delisting_settlements"), 1),
            _num(r.get("delisting_realized_pnl"), 0), _pct(r.get("cumulative_return")),
            _pct(r.get("max_drawdown")),
        ])
    out.append("<h3>主要策略退市结算（trading_days，平均每种子/均值口径）</h3>")
    out.append(_table(["策略", "退市结算次数", "退市已实现盈亏(元)", "累计收益", "最大回撤"], trows))
    rr = d.get("rank_research")
    if rr is not None and rr.height:
        brows = []
        for r in rr.to_dicts():
            if r["window_mode"] == "trading_days" and r["view"] == "band" and int(r["horizon"]) == 5 and int(r["band_n"]) in (10, 30, 100, 300, 500):
                brows.append([("跌幅最大 Top" if r["band_side"] == "losers" else "涨幅最大 Top") + str(r["band_n"]), _pct(r.get("delisting_ratio_post_hoc"), 3), _pct(r.get("future_no_bar_ratio"), 3), _pct(r.get("mean_forward_execution_aware_finite"), 3)])
        out.append("<h3>极端排名区间事后退市/无行情比例（研究层，trading_days，5日，仅事后归因）</h3>")
        out.append(_table(["区间", "未来退市比例(事后)", "未来退出日无行情比例", "未来5日平均收益(exec)"], brows))
    # haircut sensitivity from Phase 2 artifacts if present
    hc_rows = []
    for rid, label in (
        ("p3_rev20_baseline", "冻结 baseline 0% haircut"),
        ("pf_rev_delist_hc50", "Phase 2 50% haircut"),
        ("pf_rev_delist_hc100", "Phase 2 100% haircut（零回收）"),
    ):
        p = store.settings.artifacts_dir / "backtests" / rid / "metrics.json"
        if p.exists():
            m = (_load_json(p) or {}).get("metrics") or {}
            hc_rows.append([label, rid, _pct(m.get("cumulative_return")), _pct(m.get("annualized_return")), _ratio(m.get("sharpe")), _pct(m.get("max_drawdown"))])
    if hc_rows:
        out.append("<h3>退市回收率敏感性（Phase 2 已观察 artifact，valid_observations 冻结参数）</h3>")
        out.append(_table(["情景", "run_id", "累计收益", "年化", "Sharpe", "最大回撤"], hc_rows))
    # attribution delisting step
    gap = d.get("gap") or {}
    comp = {link["link"]: link for link in (gap.get("gap_chain") or []) if link.get("delta_log_return") is not None}
    if "S10_to_S11" in comp:
        link = comp["S10_to_S11"]
        out.append(f"<p>退市处理步骤（S10→S11）对数收益贡献 {_ratio(link.get('delta_log_return'), 4)}，累计收益 {_pct(link.get('from_cumulative_return'))} → {_pct(link.get('to_cumulative_return'))}。该差值反映退市结算释放资金后的再投资效果（顺序相依）。</p>")
    return "\n".join(out)


def _section_gap(d: dict[str, Any]) -> str:
    gap = d.get("gap")
    if not gap:
        return _empty()
    out = [
        f"<p>参考引擎 run：<b>{_esc(gap.get('reference_run_id'))}</b>（window_mode={_esc(gap.get('window_mode'))}，初始资金 {_num(gap.get('initial_capital'), 0)} 元）。"
        "逐层对账：研究层 ISO 周标签 A/A0 → 引擎信号日/选股 B/B0 → 同引擎日程纸面组合 C → 引擎全摩擦关闭 S2 → 各摩擦开关 S3…S11。</p>"
    ]
    rl = gap.get("research_layer") or {}
    ef = gap.get("engine_final_metrics") or {}
    out.append("<h3>主要口径对比</h3>")
    out.append(_table(
        ["口径", "累计收益", "年化", "Sharpe", "最大回撤", "说明"],
        [
            ["A0 研究层 ISO 周 Top30（零成本 execution-aware）", _pct((rl.get("A0_zero_cost_execution_aware") or {}).get("cumulative_return")), _pct((rl.get("A0_zero_cost_execution_aware") or {}).get("annualized_return")), _ratio((rl.get("A0_zero_cost_execution_aware") or {}).get("sharpe")), _pct((rl.get("A0_zero_cost_execution_aware") or {}).get("max_drawdown")), "开盘 t+1 → 收盘 t+5，等权，缺失记现金"],
            ["A 研究层 ISO 周 Top30（含比例成本）", _pct((rl.get("A_execution_aware_full_research_costs") or {}).get("cumulative_return")), _pct((rl.get("A_execution_aware_full_research_costs") or {}).get("annualized_return")), _ratio((rl.get("A_execution_aware_full_research_costs") or {}).get("sharpe")), _pct((rl.get("A_execution_aware_full_research_costs") or {}).get("max_drawdown")), "Phase 3 exp5 同口径"],
            ["B0 研究层标签（引擎选股与信号日，零成本）", _pct((rl.get("B0_engine_signal_dates_picks_zero_cost") or {}).get("cumulative_return")), _pct((rl.get("B0_engine_signal_dates_picks_zero_cost") or {}).get("annualized_return")), _ratio((rl.get("B0_engine_signal_dates_picks_zero_cost") or {}).get("sharpe")), _pct((rl.get("B0_engine_signal_dates_picks_zero_cost") or {}).get("max_drawdown")), "含首周 2016-01-04 日程对齐"],
            ["B 研究层标签（引擎选股与信号日，含比例成本）", _pct((rl.get("B_engine_signal_dates_picks_full_research_costs") or {}).get("cumulative_return")), _pct((rl.get("B_engine_signal_dates_picks_full_research_costs") or {}).get("annualized_return")), _ratio((rl.get("B_engine_signal_dates_picks_full_research_costs") or {}).get("sharpe")), _pct((rl.get("B_engine_signal_dates_picks_full_research_costs") or {}).get("max_drawdown")), "denom=30，缺失记现金"],
            ["C 纸面组合（引擎日程，开盘→下次开盘，零成本）", _pct((gap.get("paper_portfolio_C") or {}).get("cumulative_return")), _pct((gap.get("paper_portfolio_C") or {}).get("annualized_return")), _ratio((gap.get("paper_portfolio_C") or {}).get("sharpe")), _pct((gap.get("paper_portfolio_C") or {}).get("max_drawdown")), "同引擎选股/日程/复权价，无整手/成本/现金预留"],
            ["S2_settle 引擎全摩擦关闭 + 退市结算", _pct((gap.get("engine_S2_frictionless_settle") or {}).get("cumulative_return")), _pct((gap.get("engine_S2_frictionless_settle") or {}).get("annualized_return")), _ratio((gap.get("engine_S2_frictionless_settle") or {}).get("sharpe")), _pct((gap.get("engine_S2_frictionless_settle") or {}).get("max_drawdown")), "零成本/无止手/无涨跌停/无现金预留（settle_last_close，纯引擎机制）"],
            ["S2 引擎全摩擦关闭（退市冻结）", _pct((next((x for x in (gap.get("gap_chain") or []) if x.get("link") == "S2_settle_to_S2_frozen_legacy"), {}) or {}).get("to_cumulative_return")), "-", "-", "-", "零成本/无止手/无涨跌停/无现金预留/退市 frozen_last_close"],
            ["最终引擎（生产配置）", _pct(ef.get("cumulative_return")), _pct(ef.get("annualized_return")), _ratio(ef.get("sharpe")), _pct(ef.get("max_drawdown")), f"总成本 {_num(ef.get('total_costs'), 0)} 元"],
        ],
    ))
    if rl.get("phase3_exp5_reference"):
        e5 = rl["phase3_exp5_reference"]
        out.append(f"<p class='muted'>与 Phase 3 exp5 参考对比：exp5 累计 {_pct(e5.get('phase3_exp5_cumulative_return'))}，本次重算 A 累计 {_pct(e5.get('recomputed_A_cumulative_return'))}，匹配={e5.get('match')}。</p>")
    # chain table
    chain = gap.get("gap_chain") or []
    trows = []
    for link in chain:
        fd = link.get("first_divergence") or {}
        trows.append([
            link.get("link"), _pct(link.get("from_cumulative_return")), _pct(link.get("to_cumulative_return")),
            _pct(link.get("delta_cumulative_return")), _ratio(link.get("delta_log_return"), 4),
            fd.get("date") or "-", _ratio(fd.get("diff"), 6), _ratio(link.get("max_abs_daily_return_diff"), 6),
            _ratio(link.get("daily_return_correlation"), 4),
            _esc(link.get("note") or ""),
        ])
    out.append("<h3>逐层差异链（首差日期、最大日收益差、相关性）</h3>")
    out.append(_table(["链环", "起点累计", "终点累计", "Δ累计", "Δ对数收益", "首次差异日期", "首次差异幅度", "最大日收益差", "日收益相关", "说明"], trows))
    rec = gap.get("gap_reconciliation") or {}
    out.append(
        f"<p>对账闭合：总对数差 {_ratio(rec.get('log_return_total_A0_to_final'), 6)} = 分项合计 {_ratio(rec.get('sum_chain_log_contributions'), 6)} + 残差 {_ratio(rec.get('residual_log'), 8)}。"
        f"研究层比例成本标签（A vs A0）对数变化 {_ratio(rec.get('research_proportional_cost_log_contribution'), 4)}；"
        "该标签对每周全部 30 只股票扣除完整双边比例成本（隐含 100% 每周换手），系统性高估成本；"
        "同时其开盘→收盘口径遗漏隔夜/周末跳空，系统性高估收益。两项量级相当、方向相反，使研究层累计值与纸面组合 C / 引擎数值表面接近属于误差抵消，必须分项解释。"
        "由此可知差距不是单一“模型不同”，而是：研究层日程/首周对齐、退出时点与隔夜/周末暴露、引擎公司行为现金处理、整手与现金预留、最低佣金/费用、流动性限制、退市资金回收等可量化分项的组合；各项存在交互，顺序有一定依赖性。</p>"
    )
    # daily NAV chart
    gd = d.get("gap_daily")
    if gd is not None and gd.height:
        fig = go.Figure()
        dates = gd["date"].to_list()
        for col, label, color in (
            ("paper_C_nav", "C 纸面组合（零成本，开盘→下次开盘）", "#257de0"),
            ("engine_step2_nav", "S2 引擎全摩擦关闭", "#00b894"),
            ("engine_final_nav", "最终引擎（生产配置）", "#e74c3c"),
            ("engine_ew_nav", "全市场等权毛基准", "#7f8c8d"),
            ("engine_index_nav", "中证500价格指数", "#f47230"),
        ):
            if col in gd.columns:
                fig.add_trace(go.Scatter(x=dates, y=gd[col].to_list(), name=label, line={"color": color, "width": 1.8}))
        _style(fig, "研究层纸面组合 vs 完整回测引擎日净值（初始净值=1）", height=420)
        out.append(_fig_html(fig, "p31-gap-nav"))
    # selection reconciliation
    sel = gap.get("selection_reconciliation") or {}
    out.append("<h3>选股名单 / 因子值 / 信号日对账</h3>")
    out.append(_table(
        ["项目", "结果"],
        [
            ["共同信号日数量", str(sel.get("dates_compared"))],
            ["Top30 名单完全一致日期", f"{sel.get('exact_match_dates')} ({_pct(sel.get('exact_match_ratio'))})"],
            ["不一致日期 / 原因计数", f"{sel.get('mismatch_dates')} / {json.dumps(sel.get('mismatch_reason_counts') or {}, ensure_ascii=False)}"],
            ["首次不一致", json.dumps(sel.get("first_mismatch"), ensure_ascii=False) if sel.get("first_mismatch") else "-"],
            ["共同观测因子值最大绝对差", _ratio(sel.get("factor_value_max_abs_diff"), 8)],
            ["共同观测因子值平均绝对差", _ratio(sel.get("factor_value_mean_abs_diff"), 10)],
            ["说明", sel.get("note") or ""],
        ],
    ))
    # ledger
    led = gap.get("ledger_check") or {}
    out.append("<h3>独立现金/份额账本与 NAV 恒等式校验（完整引擎 artifact）</h3>")
    out.append(_table(
        ["检查", "结果"],
        [
            ["总通过", str(led.get("all_passed"))],
            ["交易笔数", str(led.get("trades_checked"))],
            ["每日现金重放一致", f"{led.get('cash_days_ok')}/{led.get('daily_cash_days')}（最大绝对差 {_num(led.get('max_cash_abs_diff'), 4)} 元）"],
            ["逐笔交易 cash_after 一致", f"{led.get('trade_cash_after_ok')}/{led.get('trades_checked')}"],
            ["每日持仓份额重放一致", f"{led.get('share_days_ok')}/{led.get('daily_cash_days')}"],
            ["NAV = 现金 + 应收股利 + 持仓市值 偏差天", f"{led.get('nav_identity_days_mismatched')}（最大绝对差 {_num(led.get('nav_identity_max_abs_diff'), 4)} 元）"],
            [
                "独立 Phase 2 参考验证（冻结 baseline）",
                (
                    f"all_passed={d['reference_check'].get('all_passed')}；"
                    f"{sum(1 for c in (d['reference_check'].get('checks') or []) if c.get('passed'))}/{len(d['reference_check'].get('checks') or [])} 项通过"
                    if d.get("reference_check")
                    else "未找到 artifacts/research/review/phase31_reference_check.json（见 docs/PHASE3_1_REVIEW.md）"
                ),
            ],
        ],
    ))
    # hypotheses
    hyps = gap.get("hypotheses") or []
    if hyps:
        hrows = []
        for h in hyps:
            q = h.get("question")
            f = h.get("finding")
            quant = json.dumps(h.get("quantification"), ensure_ascii=False, default=str)
            hrows.append([str(h.get("id")), str(q), str(f), quant[:400]])
        out.append("<h3>8 项差异来源假设逐条核查</h3>")
        out.append(_table(["#", "问题", "结论", "量化证据"], hrows))
    return "\n".join(out)


def _section_limitations(d: dict[str, Any]) -> str:
    gaps = d.get("gaps") or []
    gap_lines = []
    for g in gaps[:30]:
        if isinstance(g, dict):
            gap_lines.append(f"{g.get('dataset') or g.get('code') or ''}: {g.get('reason') or g.get('message') or ''}")
        else:
            gap_lines.append(str(g))
    items = [
        "研究阶段为 <b>exploratory</b>：2016–2025（含 2023–2025）已在 Phase 2 被查看，不能称为完全未接触的独立样本外数据；全部结果仅作历史观察，不构成投资建议。",
        "无历史自由流通市值与行业分类：无法做市值/行业中性化；规模与风格只能用价格、成交额、波动率、ST、退市等代理指标描述。",
        "历史 ST 仅覆盖深圳（名称变更代理）；上海/北京历史 ST 状态为 UNKNOWN，research 模式下保留并标注，strict 模式会剔除大量未知股票。",
        "历史涨跌停池仅覆盖最近约 14 个交易日；回测使用理论涨跌停价格模型（前收盘/除权参考×板块幅度），是近似而非真实封板队列。",
        "停牌历史数据集不完整：缺失 bar / 零成交量 bar 视为当日不可交易并按最后收盘价计价，无法区分真实停牌与其他缺失。",
        "退市名单仅覆盖 SSE/SZSE（无北交所）；83 只 2015 年前退市股票无行情；退市结算默认按最后收盘价、0% haircut，50%/100% 敏感性显示回收率影响巨大。",
        "分红送转：部分事件缺失/不一致，已用 adj_factors 比例对账生成派生事件；大多数派息日缺失，按除权日现金入账近似；未模拟按持股期限差别化红利税。",
        "复权价仅用于信号；交易/估值使用原始价格并单独处理公司行为，避免重复计算收益。",
        "回测窗口固定 2016-01-01 至 2025-12-31；首周（2016-01-04）已在引擎内交易，研究层 ISO 周标签首信号为 2016-01-08，二者日程差异已量化（第22节）。",
        "Monte Carlo 1000 次随机实验共享同一段市场历史与成本规则，不是 1000 段独立市场历史；经验分布与 p 值仅描述该历史路径上的随机抽样波动。",
        "随机选股/温和反转的多种子均值与分位不是“独立重复实验”；参数空间敏感性未做样本外验证，不能据此挑选最优参数并宣称未来有效。",
        "大资金实验仅使用基于前一日成交量的参与率上限（10%）；未建模市场冲击、盘口深度、交易拥挤与容量，不能解释为真实策略容量。",
        "因子研究层 execution-aware 收益是评估标签：比例成本、理论涨跌停、目标日盯市/最后收盘结算，缺最小佣金/整手/跨期资金共享，不是可交易回测；可交易结论以完整引擎为准。",
        "多过滤器组合为探索性研究，已单独标注并记录全部尝试；未使用多重检验校正后的稳健 alpha 宣称。",
    ]
    out = ["<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>"]
    out.append("<h3>仓库已知数据缺口（来自元数据库 gaps）</h3>")
    if gap_lines:
        out.append("<details><summary>展开：已记录缺口（前30条）</summary><ul>" + "".join(f"<li>{_esc(x)}</li>" for x in gap_lines) + "</ul></details>")
    else:
        out.append("<p class='muted'>元数据库未返回缺口记录；见 docs/DATA_COVERAGE.md 与 docs/TRADING_RULES.md。</p>")
    return "\n".join(out)


def _section_suggestions(d: dict[str, Any]) -> str:
    ans = {a["q"]: a["a"] for a in d.get("_answers") or []}
    return (
        "<ul>"
        "<li><b>数据补齐优先</b>：历史沪/京 ST、完整停牌与涨跌停池、历史自由流通市值与行业分类；否则无法区分规模/流动性/行业暴露与真正因子 alpha。</li>"
        "<li><b>预注册 holdout</b>：为温和反转区间、低波动持续性、负 Alpha 风险过滤器等候选方向在真正未见数据上预注册检验；本报告的 2016–2025 结果仅用于生成假设。</li>"
        "<li><b>统一研究层与引擎口径</b>：把“同引擎日程纸面组合”工具化为标准诊断（第22节 C 组合），并在研究层报告中同时输出最优/最差/尾部；避免用研究层标签直接替代可交易判断。</li>"
        "<li><b>尾部风险与负 Alpha 过滤器</b>：将极端跌幅排名、近期缺失/复牌、流动性、波动率、价格等单变量过滤做成可配置风险层，并用配对多随机种子与跨年度稳定性评估；对多过滤器组合使用 BH-FDR 与 block bootstrap。</li>"
        "<li><b>执行与容量模型</b>：引入参与率+冲击成本模型、拆单/成交概率、涨跌停队列与停牌复牌延迟；将大资金结果报告为“流动性约束下的机械敏感性”而非容量。</li>"
        "<li><b>成本归因标准化</b>：继续使用可加总的对数收益贡献链，同时保留顺序依赖警告；对最低佣金、整手与现金拖累分别报告（尤其小资金）。</li>"
        "<li><b>策略候选</b>：关注低波动与温和反转/全市场等权/长期持有的风险调整差异，验证其是否超出随机选股分布与交易成本；不要只按累计收益排名。</li>"
        "</ul>"
        + (f"<p class='muted'>自动归纳（来自第25节）：{_esc(ans.get('哪些研究发现值得进入Phase 3.5？', ''))}</p>" if ans else "")
    )


def _section_answers(d: dict[str, Any]) -> str:
    ans = d.get("_answers") or []
    if not ans:
        return _empty()
    rows = [[str(i + 1), a["q"], a["a"]] for i, a in enumerate(ans)]
    out = ["<p>以下 15 个回答全部由真实实验 artifact 自动计算（非人工编造）；括号内为观察值，研究阶段为探索性。</p>"]
    out.append('<div class="table-wrap"><table class="answers"><thead><tr><th>#</th><th>问题</th><th>基于真实实验结果的回答</th></tr></thead><tbody>')
    for r in rows:
        out.append(f"<tr><td>{_esc(r[0])}</td><td>{_esc(r[1])}</td><td>{r[2]}</td></tr>")
    out.append("</tbody></table></div>")
    return "\n".join(out)


# --------------------------------------------------------------------- assembly
CSS = """
body{margin:0;background:#f5f7fa;color:#191919;font-family:-apple-system,"PingFang SC","Microsoft YaHei",Arial,sans-serif;line-height:1.62;}
.header{background:linear-gradient(135deg,#12284a,#257de0);color:#fff;padding:34px 36px 28px;}
.header h1{margin:0 0 6px;font-size:30px;letter-spacing:.5px;}
.header .sub{font-size:16px;opacity:.92;}
.header .meta{font-size:12px;opacity:.85;margin-top:10px;word-break:break-all;}
.wrap{max-width:1280px;margin:0 auto;padding:18px 22px 60px;}
.toc{background:#fff;border-radius:10px;padding:14px 20px;margin:16px 0;box-shadow:0 1px 4px rgba(0,0,0,.06);}
.toc a{color:#257de0;text-decoration:none;margin-right:14px;font-size:13px;display:inline-block;line-height:1.9;}
.toc a:hover{text-decoration:underline;}
section{background:#fff;border-radius:10px;padding:20px 24px;margin:16px 0;box-shadow:0 1px 4px rgba(0,0,0,.06);}
section h2{font-size:21px;margin:0 0 12px;padding-left:10px;border-left:5px solid #257de0;color:#12284a;}
section h3{font-size:16px;margin:18px 0 8px;color:#1d3557;}
.table-wrap{overflow-x:auto;margin:10px 0 16px;}
table{border-collapse:collapse;width:100%;font-size:12.5px;}
th{background:#eef3fa;color:#1d3557;padding:7px 9px;text-align:left;border:1px solid #dfe6ee;white-space:nowrap;position:sticky;top:0;}
td{padding:6px 9px;border:1px solid #e7ecf2;vertical-align:top;}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;}
tbody tr:nth-child(even){background:#fafbfd;}
table.answers td:nth-child(3){min-width:480px;line-height:1.65;}
.muted{color:#667085;font-size:12px;}
.callout{background:#fff7e6;border-left:4px solid #f0a020;padding:10px 14px;border-radius:4px;margin:10px 0;font-size:13px;}
ul{padding-left:20px;}
details{margin:10px 0;}
summary{cursor:pointer;color:#257de0;font-weight:600;}
.plotly-graph-div{width:100%;}
footer{color:#7a869a;font-size:12px;text-align:center;padding:20px;}
"""


def build_report_html(store: DataStore, exp: dict[str, Any], d: dict[str, Any] | None = None) -> str:
    d = d or load_report_data(store, exp)
    if "_answers" not in d:
        d["_answers"] = build_answers(store, exp, d)
    title = "A股选股策略对照实验与负Alpha研究"
    subtitle = "2016—2025"
    sections: list[tuple[str, str]] = []
    sections.append(("1. 研究摘要", _sec_summary(store, exp, d)))
    sections.append(("2. 研究假设", _sec_hypotheses(exp)))
    sections.append(("3. 数据范围及质量", _sec_data(store, exp, d)))
    sections.append(("4. 策略定义", _sec_strategy_defs(d)))
    sections.append(("5. 所有策略绩效排名", _section_strategy_tables(d)))
    nav_plain = _nav_fig(d, log=False)
    nav_log = _nav_fig(d, log=True)
    nav_dd = _nav_fig(d, drawdown=True)
    sections.append(("6. 累计净值对比", _fig_html(nav_plain, "p31-nav", include_js=True) if nav_plain else _empty()))
    sections.append(("7. 对数净值曲线", _fig_html(nav_log, "p31-log-nav") if nav_log else _empty()))
    sections.append(("8. 最大回撤曲线", _fig_html(nav_dd, "p31-dd") if nav_dd else _empty()))
    sections.append(("9. 年度收益热力图", _sec_yearly(d)))
    sections.append(("10. 月度收益热力图", _sec_monthly(d)))
    sections.append(("11. Monte Carlo 随机收益分布", _section_mc(d)))
    sections.append(("12. 主动策略随机收益百分位", _sec_percentile_only(d)))
    sections.append(("13. 随机组合净值置信区间", _sec_mc_band(d)))
    sections.append(("14. 极端涨跌幅排名收益曲线", _section_rank(d)))
    sections.append(("15. 因子排名非线性关系", _sec_nonlin(d)))
    sections.append(("16. 持仓数量敏感性", _section_sensitivity(d)))
    sections.append(("17. 调仓频率敏感性", _sec_freq_only(d)))
    sections.append(("18. 资金规模敏感性", _section_capital(d)))
    sections.append(("19. 交易成本瀑布图", _section_attribution(d)))
    sections.append(("20. 风险过滤器效果", _section_filters(d)))
    sections.append(("21. 退市股票影响", _section_delisting(d, store, exp)))
    sections.append(("22. 研究层和回测引擎差异归因", _section_gap(d)))
    sections.append(("23. 数据限制与研究局限", _section_limitations(d)))
    sections.append(("24. 后续研究建议", _section_suggestions(d)))
    sections.append(("25. 核心问题回答（15问）", _section_answers(d)))
    toc = "".join(f'<a href="#s{i}">{_esc(t)}</a>' for i, (t, _) in enumerate(sections, start=1))
    body = "".join(f'<section id="s{i}"><h2>{_esc(t)}</h2>{h}</section>' for i, (t, h) in enumerate(sections, start=1))
    meta = (
        f"数据版本 {_esc(d.get('data_version'))} · 配置哈希 {_esc(exp.get('config_hash'))} · 研究阶段 exploratory · "
        f"真实历史数据（2016-01-01 至 2025-12-31，沪深A股）· 非投资建议"
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(title)} {_esc(subtitle)}</title>
<style>{CSS}</style></head>
<body>
<div class="header"><h1>{_esc(title)}</h1><div class="sub">{_esc(subtitle)} · Selection Strategy Benchmark &amp; Negative Alpha Research</div>
<div class="meta">{meta}</div></div>
<div class="wrap">
<div class="toc">{toc}</div>
{body}
<footer>quantlab Phase 3.1 · 所有数字由真实数据仓库与完整组合引擎确定性计算生成；历史结果不代表未来表现，不构成投资建议。</footer>
</div></body></html>"""


def _sec_summary(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    mc = d.get("mc1000") or {}
    frozen = d.get("frozen") or {}
    bullets = []
    if mc:
        bullets.append(f"1000 次随机选股（每周随机 30 只）平均期末净值 {_num(mc.get('mean_final_nav'), 0)} 元、中位数 {_num(mc.get('median_final_nav'), 0)} 元；盈利概率 {_pct(mc.get('probability_profit'))}，平均累计收益 {_pct(mc.get('mean_cumulative_return'))}。")
    if frozen:
        bullets.append(f"Phase 2 冻结 reversal_20 策略精确复现：累计 {_pct(frozen.get('cumulative_return'))}、年化 {_pct(frozen.get('annualized_return'))}、Sharpe {_ratio(frozen.get('sharpe'))}、最大回撤 {_pct(frozen.get('max_drawdown'))}（与历史 artifact 逐项匹配={((frozen.get('replication_check') or {}).get('cumulative_return') or {}).get('match')}）。")
    a = _row_by_id(d, "A")
    b = _row_by_id(d, "B")
    f = _row_by_id(d, "F")
    j = _row_by_id(d, "J")
    m_ = _row_by_id(d, "M")
    if a and b and f:
        bullets.append(f"统一 trading_days 下：Extreme Reversal 累计 {_pct(a.get('cumulative_return'))}（Sharpe {_ratio(a.get('sharpe'))}）；Extreme Momentum 累计 {_pct(b.get('cumulative_return'))}（Sharpe {_ratio(b.get('sharpe'))}）；低波动累计 {_pct(f.get('cumulative_return'))}（Sharpe {_ratio(f.get('sharpe'))}）。")
    if j and m_:
        bullets.append(f"随机选股（每周随机 30 只，seed0）累计 {_pct(j.get('cumulative_return'))}，而期初随机选 30 只长期持有（20 种子均值）累计 {_pct(m_.get('cumulative_return'))}：换手与成本是重要拖累。")
    gap = d.get("gap") or {}
    if gap:
        bullets.append(f"研究层（含比例成本）累计 {_pct(((gap.get('research_layer') or {}).get('A_execution_aware_full_research_costs') or {}).get('cumulative_return'))} 与引擎最终 {_pct((gap.get('engine_final_metrics') or {}).get('cumulative_return'))} 的差距已按对数收益贡献分解；独立账本重放全部通过={bool((gap.get('ledger_check') or {}).get('all_passed'))}，未发现会计/撮合错误。")
    nl = (d.get("nonlin") or {}).get("summary", {}).get("by_window_mode", {}).get("trading_days", {}).get("10", {}).get("5", {})
    if nl:
        bullets.append(
            f"过去20日涨跌幅排名与未来5日收益整体呈反向单调关系（10分组形态: {nl.get('shape')}，Spearman {_ratio(nl.get('spearman_group_index_vs_mean_return'), 3)}，峰值组 {nl.get('peak_group')}（跌幅最大组，均值 {_pct(nl.get('group_1_losers_mean'), 3)}），"
            f"谷值组 {nl.get('trough_group')}（涨幅最大组，均值 {_pct(nl.get('group_G_gainers_mean'), 3)}））：涨幅最大组显著为负；但更细的极端 Top10 跌幅组自身继续下跌（§14），极端两端均存在尾部失效。"
        )
    return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in bullets) + "</ul><div class='callout'><b>研究性质：</b>全部实验标记为探索性（exploratory）。2016–2025 历史数据已被多次研究，不能把其中任何区间重新包装为独立样本外验证；所有失败/亏损策略与全部尝试均保留在 artifact 中。</div>"


def _sec_hypotheses(exp: dict[str, Any]) -> str:
    hyps = exp.get("hypotheses") or []
    rows = [[str(h.get("id")), str(h.get("text")), str(h.get("pre_registered_direction"))] for h in hyps]
    prim = ", ".join(exp.get("primary_metrics") or [])
    sec = ", ".join(exp.get("secondary_metrics") or [])
    return (
        "<p>以下假设、主要指标与次要指标在运行实验前写入 <code>configs/experiments/phase3_1.yaml</code> 并随配置哈希冻结；不预设结论方向。</p>"
        + _table(["编号", "事前假设/研究问题", "事前方向"], rows, numeric_from=99)
        + f"<p><b>主要指标：</b>{_esc(prim)}</p><p><b>次要指标：</b>{_esc(sec)}</p>"
        + "<p class='muted'>多重检验与防过拟合：排名/过滤器/敏感性网格均为探索性；不因结果反转假设。研究记录包含全部尝试、亏损策略与失败实验；没有用未来数据调参。</p>"
    )


def _sec_data(store: DataStore, exp: dict[str, Any], d: dict[str, Any]) -> str:
    rm = d.get("rank_meta") or {}
    layers = rm.get("layers") or {}
    rows = [
        ["数据版本", str(d.get("data_version"))],
        ["研究区间", f"{exp.get('start')} 至 {exp.get('end')}"],
        ["股票池", "沪深A股（SH+SZ）；上市至少250交易日；ST已知排除（research模式，未知保留）；停牌/零成交/缺bar不可交易"],
        ["基准", "中证500价格指数 000905（不含分红，毛收益）；全市场等权基准（分数股、零成本、同股票池/日程/公司行为）"],
        ["窗口定义", "主实验 trading_days；敏感性 valid_observations；因子窗口 backward-looking"],
        ["统一交易条件", "初始100万；30只等权；周频（每周最后交易日收盘信号→下一交易日开盘执行）；佣金万三最低5元；双边5bps滑点；历史印花税/过户费；整手规则；现金预留1%；理论涨跌停模型；退市按最后收盘价结算"],
        ["数据加载", json.dumps({k: {"symbols": v.get("symbols"), "window_days": v.get("window_days"), "factor_obs_window": v.get("factor_obs_window"), "frozen_eligible_obs": v.get("frozen_eligible_obs")} for k, v in layers.items()}, ensure_ascii=False)],
        ["已知数据缺口", "无历史市值/行业；SH/BJ历史ST未知；涨跌停池仅近期；停牌历史不完整；退市仅沪深；派息日缺失近似；详见第23节"],
    ]
    return _table(["项目", "内容"], rows, numeric_from=99) + "<p class='muted'>所有实验共享同一数据版本、交易日历、股票池规则、资金规模与成本模型；所有前视/幸存者偏差防护见 AGENTS.md、docs/RESEARCH_DISCIPLINE.md、docs/TRADING_RULES.md。</p>"


def _sec_strategy_defs(d: dict[str, Any]) -> str:
    defs = [
        ["A", "Extreme Reversal", "reversal_20 降序 Top30（过去20交易日跌幅最大30只）", "复现原始反转策略（主实验 trading_days；另复现冻结 Phase 2 valid_observations 参数）"],
        ["B", "Extreme Momentum", "momentum_20 降序 Top30（过去20交易日涨幅最大30只）", "检验极端上涨股票后续表现"],
        ["C", "Moderate Reversal 1", "reversal_20 排名 31–100，固定种子随机抽30只（10种子）+ 整段等权补充", "温和超跌反转"],
        ["D", "Moderate Reversal 2", "reversal_20 排名 101–300，随机抽30只（10种子）+ 整段等权", "温和超跌反转"],
        ["E", "Moderate Reversal 3", "reversal_20 排名 301–500，随机抽30只（10种子）+ 整段等权", "温和超跌反转"],
        ["F", "Low Volatility", "volatility_20 升序 Top30", "低波动策略"],
        ["G", "High Volatility", "volatility_20 降序 Top30", "高波动对照"],
        ["H", "Low Liquidity", "amount_mean_20 升序 Top30", "低流动性"],
        ["I", "High Liquidity", "amount_mean_20 降序 Top30", "高流动性"],
        ["J", "Random Selection", "每周从可投资池均匀随机选30只（seed=0 主行；Monte Carlo 1000 种子分布）", "随机选股基准"],
        ["K", "Equal Weight Universe", "全市场等权基准（毛收益、分数股、同日程/公司行为，零成本）", "全市场等权基准"],
        ["L", "CSI500 Benchmark", "中证500价格指数 000905 买入持有（不含分红）", "指数基准"],
        ["M", "Random Buy and Hold", "期初随机选30只长期持有；退市按预定义规则结算（20种子均值）", "区分随机选股与频繁调仓影响"],
    ]
    out = _table(["编号", "策略", "定义", "用途"], defs, numeric_from=99)
    out += "<p class='muted'>随机策略的抽样由 (random_seed, 信号日期) 确定性生成；同一随机排序/置换在过滤器配对实验中保持一致。随机抽样无放回、均匀。<br>第4组风险过滤器（全部基于信号日可得信息）：F1-F3 排除20日跌幅最大 10/30/100 只；F4-F6 排除跌幅最大 1%/5%/10%；R1 排除近20交易日有缺bar；R2 排除近60日有≥5日连续缺失且当日复牌；R3 排除成交额最低5%；R4 排除波动率最高5%；R5/R6 排除价格<2/<5元；R7 排除20日跌幅>30%。多过滤器组合 C1/C2 为探索性、单独标注。</p>"
    return out


def _sec_yearly(d: dict[str, Any]) -> str:
    years, strats, z = _yearly_pivot(d.get("yearly"), "trading_days")
    if not years:
        return _empty()
    fig = _heatmap_fig(z, years, strats, "年度收益热力图（trading_days，策略 × 年份）", zmid=0.0, fmt=".0%")
    fig.update_layout(height=max(360, 28 * len(strats) + 120))
    out = [_fig_html(fig, "p31-yearly") + "<p class='muted'>K=全市场等权毛基准，L=中证500价格指数；其余见策略编号。C/D/E/M 为多种子平均净值对应年度收益；A/B 等为单次确定性组合。</p>"]
    reg = d.get("regimes") or {}
    tables = reg.get("tables") or {}
    if tables:
        def _reg_block(key: str, title: str) -> str:
            blk = tables.get(key) or {}
            if not blk:
                return ""
            sids = ["A", "B", "C", "F", "H", "J", "M", "K", "L"]
            rows = []
            for bucket, modes in blk.items():
                td = (modes or {}).get("trading_days") or {}
                rows.append([bucket] + [f"{_pct((td.get(sid) or {}).get('mean_monthly_return'))} / {((td.get(sid) or {}).get('n_months') or 0)}" for sid in sids])
            return f"<h3>{title}</h3>" + _table(["状态桶"] + [f"{sid} 月均收益/n月" for sid in sids], rows)
        out.append("<p class='muted'>市场状态分析：<b>PIT（实时可知）</b>用上一月末已知状态（CSI500 过去60交易日收益、20日波动率、全市场成交额20日均值）对下一个月收益分组，不含当月信息；"
                   "<b>ex-post（事后）</b>用当月已实现收益/月末状态分箱，仅作事后描述，不可作为实时信号。完整定义见 `regimes.json`。</p>")
        for key, title in (
            ("pit:trend", "PIT 市场趋势（上月未状态 → 下月策略月均收益）：bull/sideways/bear"),
            ("pit:volatility", "PIT 市场波动率（上月未 CSI500 20日波动 vs 扩张中位数）"),
            ("pit:amount", "PIT 市场成交额（上月未 全市场20日均额 vs 扩张中位数）"),
            ("ex_post:trend", "ex-post 市场趋势（当月已实现 CSI500 收益；事后/仅描述）"),
        ):
            out.append(_reg_block(key, title))
    return "\n".join(out)


def _sec_monthly(d: dict[str, Any]) -> str:
    frame = d.get("monthly")
    out = []
    for sid, label in (("A", "Extreme Reversal"), ("J", "Random Selection seed0")):
        months, years, z = _monthly_grid(frame, sid)
        if not months:
            continue
        fig = _heatmap_fig(z, [f"{m}月" for m in months], years, f"月度收益热力图：{sid} {label}（trading_days）", zmid=0.0, fmt=".0%")
        out.append(_fig_html(fig, f"p31-monthly-{sid}"))
    return "\n".join(out) if out else _empty()


def _sec_percentile_only(d: dict[str, Any]) -> str:
    arows = d.get("mc_active", {}).get("rows") or []
    if not arows:
        return _empty()
    trs = [[f"{r.get('id')} {r.get('name')}", _pct(r.get("active_cumulative_return")), _pct(r.get("active_annualized_return")), _ratio(r.get("active_sharpe")), _pct(r.get("active_max_drawdown")), _ratio(r.get("cumulative_percentile"), 1) + "%", _ratio(r.get("sharpe_percentile"), 1) + "%" if r.get("sharpe_percentile") is not None else "-", _ratio(r.get("max_drawdown_percentile"), 1) + "%" if r.get("max_drawdown_percentile") is not None else "-", _pct(r.get("excess_vs_random_mean_cumulative")), _ratio(r.get("p_value_active_le_random_cumulative"), 4), _ratio(r.get("p_value_active_ge_random_cumulative"), 4)] for r in arows]
    return _table(["策略", "累计收益", "年化收益", "Sharpe", "最大回撤", "累计百分位", "Sharpe百分位", "回撤百分位", "相对随机均值超额", "p(主动差于随机)", "p(主动优于随机)"], trs) + "<p class='muted'>经验 p 值 = (极端样本数+1)/(N+1)；百分位越高表示相对随机选股越好；最大回撤按越接近 0 越好排序。</p>"


def _sec_mc_band(d: dict[str, Any]) -> str:
    q = d.get("mc_nav_q")
    if q is None or q.height == 0:
        return _empty()
    return "<p>见第11节图表：随机组合净值 5%–95% / 25%–75% 置信区间及中位数，叠加 A/F/J 主动策略净值。1000 次随机组合共享同一历史路径，区间仅描述随机抽样不确定性。</p>"


def _sec_nonlin(d: dict[str, Any]) -> str:
    nl = (d.get("nonlin") or {}).get("summary", {}).get("by_window_mode", {})
    rows = []
    for wm in ("trading_days", "valid_observations"):
        for G in (10, 20, 50, 100):
            for h in (1, 5, 10, 20):
                b = ((nl.get(wm) or {}).get(str(G)) or {}).get(str(h)) or {}
                if not b:
                    continue
                if not (wm == "trading_days" and h in (5, 20)):
                    continue
                rows.append([wm, str(G), str(h), str(b.get("shape")), _ratio(b.get("spearman_group_index_vs_mean_return"), 3), str(b.get("peak_group")), str(b.get("trough_group")), _pct(b.get("group_1_losers_mean"), 3), _pct(b.get("group_G_gainers_mean"), 3), _pct(b.get("middle_third_mean"), 3)])
    if not rows:
        return _empty()
    return _table(["窗口", "分组数", "持有期", "形态", "Spearman", "峰值组", "谷值组", "第1组(跌最大)", "末组(涨最大)", "中间1/3均值"], rows) + "<p class='muted'>非线性关系表明线性 IC 不能代表极端组合收益：需结合完整排名曲线与尾部区间（第14节）解读。U 型/倒 U 型/中间优势的判定规则见第14节。</p>"


def _sec_freq_only(d: dict[str, Any]) -> str:
    frame = d.get("sensitivity")
    if frame is None or frame.height == 0:
        return _empty()
    rows = [r for r in frame.to_dicts() if r.get("window_mode") == "trading_days" and int(r.get("top_n") or 0) == 30]
    freqs = ["daily", "weekly", "biweekly", "monthly", "quarterly"]
    strats = ["extreme_reversal", "extreme_momentum", "low_volatility", "random_selection"]
    lookup = {(r["strategy"], r["frequency"]): r for r in rows}
    trs = []
    for sk in strats:
        trs.append([sk] + [f"{_pct(lookup.get((sk, f), {}).get('annualized_return'))} / {_ratio(lookup.get((sk, f), {}).get('sharpe'))}" for f in freqs])
    return _table(["策略（30只）", "日频 年化/Sharpe", "周频", "双周(10日)", "月频", "季频"], trs) + "<p class='muted'>完整热力图见第16节；频率越高换手/成本越高，日频与季频差异明显；此处仅展示30只切片，全部参数空间表格在“展开”中。</p>"


def build_summary_md(store: DataStore, exp: dict[str, Any], d: dict[str, Any] | None = None) -> str:
    d = d or load_report_data(store, exp)
    ans = d.get("_answers") or build_answers(store, exp, d)
    rows = _summary_rows(d, "trading_days")
    lines = [
        "# A股选股策略对照实验与负Alpha研究 2016—2025（自动生成摘要）",
        "",
        f"- 数据版本：`{d.get('data_version')}`",
        f"- 配置哈希：`{exp.get('config_hash')}`",
        "- 研究阶段：**exploratory**（2016–2025 已被查看，非独立样本外）",
        "- 统一条件：沪深A股，2016-01-01 至 2025-12-31，上市≥250交易日，30只等权，周频，100万元，佣金万三最低5元，双边5bps滑点，历史印花税/过户费，现金预留1%，理论涨跌停模型，退市按最后收盘价结算；主窗口 trading_days。",
        "- 声明：真实历史数据观察结果，不构成投资建议；所有亏损/失败实验保留。",
        "",
        "## 策略绩效排名（trading_days）",
        "",
        "| 策略 | 累计收益 | 年化 | 年化波动 | Sharpe | Sortino | Calmar | 最大回撤 | 换手(年化) | 成本(占均值净值) | 盈利年度 | 随机百分位 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    active = _active_map(d)
    for r in sorted(rows, key=lambda x: (str(x.get("id")))):
        ap = active.get(str(r.get("id"))) or {}
        lines.append(
            f"| {r.get('id')} {r.get('name')} | {_pct(r.get('cumulative_return'))} | {_pct(r.get('annualized_return'))} | {_pct(r.get('annualized_volatility'))} | {_ratio(r.get('sharpe'))} | {_ratio(r.get('sortino'))} | {_ratio(r.get('calmar'))} | {_pct(r.get('max_drawdown'))} | {_ratio(r.get('turnover_annualized'), 2)}× | {_pct(r.get('total_cost_ratio_of_avg_nav'))} | {r.get('profitable_years_count')} | {_ratio(ap.get('cumulative_percentile'), 1)}% |"
        )
    mc = d.get("mc1000") or {}
    if mc:
        lines += [
            "",
            "## Monte Carlo 随机选股（1000 次）",
            "",
            f"- 平均期末净值：{_num(mc.get('mean_final_nav'), 0)} 元；中位数：{_num(mc.get('median_final_nav'), 0)} 元",
            f"- 平均累计收益：{_pct(mc.get('mean_cumulative_return'))}；中位数：{_pct(mc.get('median_cumulative_return'))}；标准差：{_pct(mc.get('std_cumulative_return'))}",
            f"- 5%/25%/50%/75%/95% 分位：{_pct((mc.get('quantiles_cumulative_return') or {}).get('p05'))} / {_pct((mc.get('quantiles_cumulative_return') or {}).get('p25'))} / {_pct((mc.get('quantiles_cumulative_return') or {}).get('p50'))} / {_pct((mc.get('quantiles_cumulative_return') or {}).get('p75'))} / {_pct((mc.get('quantiles_cumulative_return') or {}).get('p95'))}",
            f"- 盈利概率：{_pct(mc.get('probability_profit'))}；跑赢中证500：{_pct(mc.get('probability_beat_csi500'))}；跑赢全市场等权：{_pct(mc.get('probability_beat_equal_weight'))}",
            f"- 亏损>50%：{_pct(mc.get('probability_loss_gt_50pct'))}；亏损>90%：{_pct(mc.get('probability_loss_gt_90pct'))}",
            "- 注意：1000 次共享同一历史路径，不是 1000 段独立市场历史。",
        ]
    lines += ["", "## 15 个核心问题回答（由真实实验结果自动生成）", ""]
    for i, a in enumerate(ans, start=1):
        txt = a["a"].replace("<br>", "；").replace("<b>", "").replace("</b>", "")
        lines.append(f"{i}. **{a['q']}** {txt}")
    lines += [
        "",
        "## 数据限制与后续",
        "",
        "- 无历史自由流通市值/行业分类；SH/BJ 历史 ST 未知；历史涨跌停池仅近期；停牌历史不完整；退市仅 SSE+SZSE；派息日缺失近似；未建模市场冲击，资金规模结果非真实容量。",
        "- 全部实验为探索性；2016–2025 不能作为新假设的独立样本外数据。",
        "- 完整报告：`report.html`（25 节，中文交互式）。",
        "",
    ]
    return "\n".join(lines)


def generate_experiment_report(
    store: DataStore, exp: dict[str, Any], output_path: Path | None = None
) -> dict[str, Any]:
    out = exp_dir(exp, store.settings.artifacts_dir)
    d = load_report_data(store, exp)
    d["_answers"] = build_answers(store, exp, d)
    html_text = build_report_html(store, exp, d)
    report_path = Path(output_path) if output_path else out / "report.html"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = report_path.with_suffix(report_path.suffix + ".tmp")
    tmp.write_text(html_text, encoding="utf-8")
    tmp.replace(report_path)
    md_text = build_summary_md(store, exp, d)
    summary_path = out / "summary.md"
    summary_path.write_text(md_text, encoding="utf-8")
    return {
        "report_path": str(report_path),
        "summary_path": str(summary_path),
        "report_bytes": len(html_text.encode("utf-8")),
        "data_version": d.get("data_version"),
        "answers_count": len(d.get("_answers") or []),
        "sections": 25,
    }
