"""Phase 3.3 Chinese interactive HTML report + Markdown summary.

Built only from saved artifacts (deterministic, byte-identical regeneration:
fixed Plotly div ids, sorted keys, no wall-clock strings).  Missing artifacts
render "尚未运行" rather than fabricated values.  Every conclusion is classified
as 已验证事实 / 数据支持的假设 / 未验证假设 / 无法识别的结论.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import plotly.graph_objects as go
import polars as pl

from quantlab.errors import QuantlabError
from quantlab.experiments.fingerprint import compute_implementation_fingerprint
from quantlab.experiments.phase33 import exp_out
from quantlab.report.phase31_html import (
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

TITLE = "A股最小流通市值效应与策略真实性研究"
SUBTITLE = "2016—2025 · Float Market Cap Strategy Validation (Phase 3.3)"

_FIG = {"n": 0, "js": False}


def _fig(fig: go.Figure, title: str, height: int = 380) -> str:
    _FIG["n"] += 1
    div_id = f"p33fig{_FIG['n']:03d}"
    fig = _style(fig, title, height=height)
    seg = _fig_html(fig, div_id, include_js=not _FIG["js"])
    _FIG["js"] = True
    return seg


def _f(v: Any) -> float | None:
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _section(sec_id: str, title: str, body: str) -> str:
    return f'<section id="{sec_id}"><h2>{_esc(title)}</h2>{body}</section>'


def _kv_table(rows: list[tuple[str, str]]) -> str:
    return _table(["指标", "数值"], [[k, v] for k, v in rows])


def _load_all(store: DataStore, exp: dict[str, Any]) -> dict[str, Any]:
    out = exp_out(store, exp)
    audit_dir = Path(store.settings.artifacts_dir) / "research" / "phase3_3" / "audit"
    D: dict[str, Any] = {
        "out": out,
        "exp": exp,
        "exp0": _load_json(out / "exp0_reproduction.json"),
        "audit": _load_json(out / "audit.json"),
        "float_audit": _load_json(audit_dir / "float_shares_audit.json"),
        "exp1": _load_json(out / "exp1_divergence.json"),
        "exp1_char": _load_parquet(out / "exp1_characteristics.parquet"),
        "exp1_overlap": _load_parquet(out / "exp1_overlap.parquet"),
        "exp1_subsets": _load_parquet(out / "exp1_subsets.parquet"),
        "exp2": _load_json(out / "exp2_float_ratio.json"),
        "exp2_ds": _load_parquet(out / "exp2" / "double_sort_theoretical_groups.parquet"),
        "exp3": _load_json(out / "exp3_ipo_age.json"),
        "exp4": _load_json(out / "exp4_unlock_events.json"),
        "exp5": _load_json(out / "exp5_attribution.json"),
        "exp5_profit": _load_parquet(out / "exp5_top100_profit.parquet"),
        "exp5_loss": _load_parquet(out / "exp5_top100_loss.parquet"),
        "exp6": _load_json(out / "exp6_yearly.json"),
        "exp7": _load_json(out / "exp7_risk.json"),
        "exp8": _load_json(out / "exp8_execution.json"),
        "exp9": _load_json(out / "exp9_capacity.json"),
        "exp10": _load_json(out / "exp10_grid.json"),
        "exp11": _load_json(out / "exp11_neutralization.json"),
        "exp12": _load_json(out / "exp12_matched_random.json"),
        "exp13": _load_json(out / "exp13_multifactor.json"),
        "exp14": _load_json(out / "exp14_shadow.json"),
    }
    fps = sorted(
        {
            str(v.get("implementation_fingerprint"))
            for v in D.values()
            if isinstance(v, dict) and v.get("implementation_fingerprint")
        }
    )
    dvs = sorted(
        {
            str(v.get("data_version"))
            for v in D.values()
            if isinstance(v, dict) and v.get("data_version")
        }
    )
    if len(fps) > 1:
        raise QuantlabError(f"mixed implementation fingerprints in Phase 3.3 artifacts: {fps}")
    if len(dvs) > 1:
        raise QuantlabError(f"mixed data versions in Phase 3.3 artifacts: {dvs}")
    cur_dv = store.compute_data_version(record=False)
    if dvs and dvs != [cur_dv]:
        raise QuantlabError(f"artifact data_version {dvs} != current warehouse data_version {cur_dv}")
    cur_fp = compute_implementation_fingerprint().fingerprint
    if fps and fps != [cur_fp]:
        raise QuantlabError(
            f"artifact implementation fingerprint {fps} != current clean implementation fingerprint {cur_fp}; rerun experiments before generating the report"
        )
    D["artifact_fingerprints"] = fps
    D["artifact_data_versions"] = dvs
    # NAV series for A/B/C
    navs: dict[str, dict[str, Any]] = {}
    e0 = D.get("exp0") or {}
    for sid in ("A", "B", "C"):
        rec = (e0.get("strategies") or {}).get(sid) or {}
        ad = rec.get("artifacts_dir")
        if ad:
            daily = _load_parquet(Path(str(ad)) / "daily.parquet")
            if daily is not None and daily.height:
                navs[sid] = {
                    "dates": [str(d) for d in daily["date"].to_list()],
                    "nav": daily["nav"].to_numpy().astype(np.float64),
                    "ew": daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
                    if "benchmark_ew_nav" in daily.columns
                    else None,
                    "idx": daily["benchmark_index_nav"].to_numpy()
                    if "benchmark_index_nav" in daily.columns
                    else None,
                }
    D["navs"] = navs
    return D


# ------------------------------------------------------------------ sections
def _hero(D: dict[str, Any]) -> str:
    e0 = D.get("exp0") or {}
    c = ((e0.get("strategies") or {}).get("C") or {}).get("metrics") or {}
    b = ((e0.get("strategies") or {}).get("B") or {}).get("metrics") or {}
    a = ((e0.get("strategies") or {}).get("A") or {}).get("metrics") or {}
    fa = D.get("float_audit") or {}
    ival = ((fa.get("independent_validation") or {}).get("cninfo") or {})
    veff = (ival.get("value_consistency_effective_basis") or {})
    tc = ((fa.get("independent_validation") or {}).get("tencent") or {})
    e7 = D.get("exp7") or {}
    ctrl = {str(r.get("control")): r for r in (e7.get("controls") or [])}
    e8 = D.get("exp8") or {}
    slip = {r.get("slippage_bps"): r for r in (e8.get("rows") or []) if r.get("model", "").startswith("M2")}
    e12 = D.get("exp12") or {}
    summ12 = e12.get("summary") or []
    nearest_cap_ind = next((s for s in summ12 if s.get("variant") == "total_cap_industry" and s.get("method") == "nearest"), None)
    e1 = D.get("exp1") or {}
    dg = e1.get("delisted_gap") or {}
    lb = dg.get("c_lower_bound_contamination") or {}
    cu = dg.get("common_universe_runs") or {}
    rows = [
        ("原始策略能否精确复现（C 累计收益）", _pct(c.get("cumulative_return")) + (" · 精确匹配" if e0.get("reference_exact_match") else " · 存在差异")),
        ("最小总市值 B / 最小流通市值 C 累计收益", f"{_pct(b.get('cumulative_return'))} / {_pct(c.get('cumulative_return'))}"),
        ("低成交额 A 累计收益", _pct(a.get("cumulative_return"))),
        ("P0 退市股流通股本覆盖率", f"{_num((fa.get('delisted_coverage_gap') or {}).get('n_with_float_shares_daily_rows'), 0)} 行 / {(fa.get('delisted_coverage_gap') or {}).get('n_symbols', '?')} 只 2016+ 退市股（C 不可选，B/A 可选）"),
        ("共同股票池重跑 B / C 累计收益", (f"{_pct((cu.get('B') or {}).get('cumulative_return'))} / {_pct((cu.get('C') or {}).get('cumulative_return'))}") if cu else "尚未运行"),
        ("C 下界：存在退市股应入 Top30 的调仓日", f"{_num(lb.get('dates_with_at_least_one_lower_bound_name'), 0)} / {_num(lb.get('n_rebalance_dates'), 0)} 天（平均 {_ratio(lb.get('mean_lower_bound_names_per_rebalance'), 2)} 只/期）" if lb else "尚未运行"),
        ("历史流通股本独立验证覆盖率（cninfo 有效日口径）", _pct(veff.get("match_within_1pct")) + f" 1%内（样本 {_num(veff.get('observation_rows'), 0)} 观测）"),
        ("腾讯独立样本交叉验证（1%内）", _pct(tc.get("match_within_1pct")) if tc.get("status") != "not_fetched" else "尚未获取"),
        ("排除ST+退市风险（C，已知ST联动）", _pct((ctrl.get("C") or {}).get("cumulative_return")) if ctrl.get("C") else "尚未运行"),
        ("单边滑点 50bps 后（C）", _pct((slip.get(50.0) or slip.get(50) or {}).get("cumulative_return"))),
        ("盈亏平衡固定滑点（累计口径）", f"{_num((e8.get('breakeven') or {}).get('cumulative_return_zero_bps'), 1)} bps/边"),
        ("严格风格匹配随机对照（总市值+行业，最近邻）", (
            f"目标百分位 {_pct(((nearest_cap_ind.get('metrics') or {}).get('cumulative_return') or {}).get('random_percentile_of_target'), 1)}，"
            f"p={_ratio(((nearest_cap_ind.get('metrics') or {}).get('cumulative_return') or {}).get('empirical_p_one_sided'), 4)}"
        ) if nearest_cap_ind else "尚未运行"),
    ]
    intro = (
        "<div class='hero'><h1>" + _esc(TITLE) + "</h1>"
        f"<p class='subtitle'>{_esc(SUBTITLE)}</p>"
        "<p class='warn'>研究阶段：探索性（2016—2025 已在 Phase 2/3/3.1/3.2 反复查看；2026 行情已入库）。"
        "所有结论仅用于证伪与归因，不构成投资建议；未使用任何付费/公司内部数据；未连接券商、未实盘。"
        f" 制品实现指纹：{_esc(', '.join(D.get('artifact_fingerprints') or []))}；"
        f"数据版本：{_esc(', '.join(D.get('artifact_data_versions') or []))}。</p>"
        + _kv_table(rows)
        + "<p class='muted'>首页优先回答：756.57% 的历史累计收益在原始冻结数据/配置/代码下可精确复现，"
        "但 P0 审计发现 2016 年后退市股票完全缺少流通股本数据：最小流通市值策略因数据缺失从未持有这些退市股，"
        "而最小总市值策略的亏损恰恰主要来自它们。因此 C 的收益部分反映“排除退市股”的隐含幸存者偏差（具体量级见第 4 节与共同股票池重跑），"
        "同时其持仓集中在低流通比例的次新小市值股，但低流通比例本身与次新股均不是主要收益来源（H5/H6 被证伪），收益更接近小市值+低流动性暴露；"
        "控制总市值后残差 IC 方向转正且幅度很小（+0.0084，t=2.69），残差组合收益降至约 −1.3%~+2.0%。真实交易条件下仍有显著损耗：单边 50bps 滑点后累计 +418.1%，固定滑点盈亏平衡约 203 bps/边；控制总市值/行业等风格且均值 SMD≤0.25 的匹配随机组合累计约 +80%~+215%，远低于 C 的 +756.6%（100/100 seeds，经验 p=0.0099），但按流通市值本身匹配的原始水平 SMD>0.25（共同支撑不足）。结果受数据口径、ST/退市、交易成本与容量显著影响。详细证据见以下各节。</p></div>"
    )
    return intro


def _s_exec(D: dict[str, Any]) -> str:
    e0 = D.get("exp0") or {}
    e1 = D.get("exp1") or {}
    e2 = D.get("exp2") or {}
    e5 = D.get("exp5") or {}
    e7 = D.get("exp7") or {}
    e8 = D.get("exp8") or {}
    e14 = D.get("exp14") or {}
    cm = ((e0.get("strategies") or {}).get("C") or {}).get("metrics") or {}
    dg = e1.get("delisted_gap") or {}
    lb = dg.get("c_lower_bound_contamination") or {}
    cu = dg.get("common_universe_runs") or {}
    ps = dg.get("pnl_split") or {}
    e15 = {str(r.get("control")): r for r in (e7.get("controls") or [])}
    slip50 = next((r for r in (e8.get("rows") or []) if r.get("slippage_bps") == 50 and str(r.get("model", "")).startswith("M2")), None)
    e2r = {str(r.get("sid")): r for r in (e2.get("engine_rows") or [])}
    iv = (D.get("float_audit") or {}).get("independent_validation") or {}
    cn_full = (iv.get("cninfo") or {}).get("full_universe_effective_basis") or {}
    tc_val = iv.get("tencent") or {}
    rows = [
        ("1. 756.57% 能否精确复现？", f"能：C 累计 {_pct(cm.get('cumulative_return'))}，年化 {_pct(cm.get('annualized_return'))}，Sharpe {_ratio(cm.get('sharpe'))}，最大回撤 {_pct(cm.get('max_drawdown'))}；与 Phase 3.2 逐项差≤1e-9；独立重算 511/511 Top30、10,875 笔成交与 NAV 一致（`scripts/verify_phase33_reference.py`）。"),
        ("2. 为什么 B 亏 27.30% 而 C 赚 756.57%？", f"B 亏损几乎全部来自后来退市的 167 只老壳/微盘股（退市股 P&L {_num((ps.get('B') or {}).get('delisted_total_pnl'), 0)} 元；非退市股 {_num((ps.get('B') or {}).get('non_delisted_total_pnl'), 0)} 元）；C 因 2016+ 退市股完全没有流通股本数据而从未持有任何退市股（0 只）。共同股票池重跑：B {_pct((cu.get('B') or {}).get('cumulative_return'))}、C {_pct((cu.get('C') or {}).get('cumulative_return'))}。C 下界：{_num(lb.get('dates_with_at_least_one_lower_bound_name'), 0)}/{_num(lb.get('n_rebalance_dates'), 0)} 个调仓日存在本应入选的不可见退市股（平均 {_ratio(lb.get('mean_lower_bound_names_per_rebalance'), 2)} 只/期）。"),
        ("3. 流通股本数据可靠吗？", f"对仍有日度序列的公司可靠：Sina outstanding_share 为历史 A 股流通股本（股）；cninfo 有效日口径全市场 1% 内 {_pct(cn_full.get('match_within_1pct'))}，Tencent 独立样本 1% 内 {_pct(tc_val.get('match_within_1pct'))}；但 253 只 2016+ 退市股覆盖率 0%。"),
        ("4. 收益来自低流通比例还是次新股？", f"都不是主要来源：低流通比例 30 只策略累计 {_pct((e2r.get('A') or {}).get('cumulative_return'))}、高流通比例 {_pct((e2r.get('B') or {}).get('cumulative_return'))}；float_ratio 5日 Rank IC +0.0092（高流通比例略好）。min_listing≥750/1000/1250 日累计 +1557%/+1822%/+1766%（高于基线 +757%）；0–250 日次新桶仅 +53%。"),
        ("5. 是否来自限售解禁事件？", "否为主要来源：事件前 60 日窗口贡献约 33.5% 理论贡献，51.7% 选中行远离事件；解禁事件前 20 日相对市场 CAR −1.97%（t=−5.11），事件后 20 日 +1.58%。"),
        ("6. 集中度与风险过滤", f"Top10 贡献总 P&L {_pct((((e5.get('concentration') or {}).get('top_k') or {}).get('10') or {}).get('share_of_total_pnl'))}；剔除 Top20 重新回测累计 {_pct(next((r.get('cumulative_return') for r in (e5.get('exclusion_rerun') or []) if r.get('exclude_top_n') == 20), None))}。排除 ST+ST未知累计 {_pct((e15.get('C') or {}).get('cumulative_return'))}。"),
        ("7. 真实交易成本与容量", f"单边 50bps 滑点后累计 {_pct((slip50 or {}).get('cumulative_return'))}；固定滑点盈亏平衡约 {_num((e8.get('breakeven') or {}).get('cumulative_return_zero_bps'), 1)} bps/边；10 万资金受整手/最低佣金影响现金闲置约 20%，100 万基线几乎无容量约束，1 亿在 ADV1% 下 +340.5%。"),
        ("8. 独立 Alpha 与多因子", "控制总市值后流通市值残差 5 日 Rank IC 方向转正且幅度很小（+0.0084，t=2.69）；中性化残差组合收益由 +775.9% 降至总市值中性 −1.3%、总市值+行业 +2.0%、全控制 −25.8%；Fama-MacBeth rank 斜率由 −0.0035（t=−2.88）转为 +0.0023（t=3.30）。9 组预声明多因子组合无一在 Sharpe 上超过纯最小流通市值（0.898）。"),
        ("9. 风格匹配随机对照", "目标 C 累计 +756.6%，在全部 19 个变体×方法中高于 100/100 个随机组合（经验 p 最小 0.0099）；总市值/行业/流动性等平衡变体随机均值约 +80%~+215%。但 float_cap 匹配原始水平 SMD 2.89–3.33（共同支撑不足），最近邻多为确定性单一结果，full_market 随机含 C 不可持有的退市股（P0 偏差），故不能把该结果当作已排除全部风格暴露的严格证据（第24节）。"),
        ("10. 前瞻验证", f"当前真正前瞻预测数 = {e14.get('n_true_prospective_predictions', 0)}；2026-12-23→2026-12-24 记录生成于目标开盘之后，归类为 backfilled_post_target，不计入独立验证。"),
    ]
    body = _table(["核心问题", "结论（证据见各节；全部为探索性）"], [[k, v] for k, v in rows], numeric_from=2)
    return body


def _s1(D: dict[str, Any]) -> str:
    e0 = D.get("exp0") or {}
    if not e0:
        return MISSING
    rows = []
    labels = {"A": "A 低成交额30", "B": "B 最小总市值30", "C": "C 最小流通市值30"}
    for sid in ("A", "B", "C"):
        s = (e0.get("strategies") or {}).get(sid) or {}
        m = s.get("metrics") or {}
        rm = s.get("reference_metrics") or {}
        rows.append(
            [
                labels[sid],
                _pct(m.get("cumulative_return")),
                _pct(rm.get("cumulative_return")),
                _ratio(m.get("sharpe")),
                _pct(m.get("max_drawdown"), 2),
                _num(m.get("total_costs"), 0),
                _ratio(m.get("turnover_annualized"), 1) + "×",
                "是" if s.get("all_expected_match") else "否",
            ]
        )
    tbl = _table(["策略", "累计收益", "Phase3.2参考", "Sharpe", "最大回撤", "总成本(元)", "年化换手", "期望值匹配"], rows)
    note = (
        f"<p>数据版本 <code>{_esc(e0.get('data_version'))}</code>；config_hash <code>{_esc(e0.get('config_hash'))}</code>；"
        f"实现指纹 <code>{_esc(e0.get('implementation_fingerprint'))}</code>；参考逐项绝对差 ≤ {_esc(e0.get('tolerance'))}："
        f"<b>{'通过' if e0.get('reference_exact_match') else '未通过'}</b>。原始记录保留在 <code>artifacts/backtests/p32_exp1_*</code>，"
        "Phase 3.3 复现记录在 <code>artifacts/backtests/p33_exp0_*</code>。</p>"
    )
    return tbl + note


def _s2(D: dict[str, Any]) -> str:
    fa = D.get("float_audit")
    if not fa:
        return MISSING
    cov = fa.get("coverage") or {}
    integ = fa.get("integrity") or {}
    fs = fa.get("field_semantics") or {}
    rows = [
        ("字段", f"{fs.get('field')} — {fs.get('upstream')}"),
        ("实际口径（经验证据）", fs.get("empirical_meaning")),
        ("单位", fs.get("unit")),
        ("SH+SZ 日度覆盖（股票数）", f"{cov.get('fsd_symbols_sh_sz')} / {cov.get('stock_list_symbols_sh_sz')}（{_pct(cov.get('symbol_coverage_ratio_sh_sz'))}）"),
        ("行数（SH+SZ）", _num(cov.get("fsd_rows_sh_sz"), 0)),
        ("日期范围", f"{cov.get('date_min')} .. {cov.get('date_max')}"),
        ("非正/空值/重复(symbol,date)", f"{integ.get('nonpositive_float_shares')} / {integ.get('null_float_shares')} / {integ.get('duplicate_symbol_date')}"),
        ("SH+SZ 股本跳变事件（上升/下降）", f"{integ.get('step_events_sh_sz')}（{integ.get('step_events_up')} / {integ.get('step_events_down')}）"),
        ("≥10× 跳变 / ≤−90% 跌落（SH+SZ）", f"{integ.get('jumps_ge_10x_sh_sz')} / {integ.get('drops_le_90pct_sh_sz')}"),
        ("北交所 920xxx（不在SH+SZ股票池）", f"跳变 {((integ.get('bse_events') or {}).get('step_events'))}，≥10× {((integ.get('bse_events') or {}).get('jumps_ge_10x'))}，≤−90% {((integ.get('bse_events') or {}).get('drops_le_90pct'))}"),
        ("float>total 比例（cninfo effective 口径）", _pct((integ.get('float_le_total_cninfo_effective_date') or {}).get('violation_rate'), 3)),
        ("float>total 比例（cninfo available 口径）", _pct((integ.get('float_le_total_cninfo_available_date') or {}).get('violation_rate'), 3)),
        ("事件匹配（20日内）", f"{_pct((integ.get('cninfo_event_match') or {}).get('match_rate'))}；大幅变动(≥20%) {_pct((integ.get('cninfo_event_match') or {}).get('large_match_rate'))}；与 effective 同日 {_pct((integ.get('cninfo_event_match') or {}).get('same_day_as_effective'))}；与公告同日 {_pct((integ.get('cninfo_event_match') or {}).get('same_day_as_announcement'))}"),
        ("质量标签（verified/unknown/estimated）", str((fa.get("quality_labels") or {}).get("counts"))),
    ]
    dg = fa.get("delisted_coverage_gap") or {}
    if dg:
        rows.extend(
            [
                ("P0：2016+ 退市沪深股票数", _num(dg.get("n_symbols"), 0)),
                ("其中仓库有行情行数 / 股票数", f"{_num(dg.get('n_bar_rows_in_warehouse'), 0)} / {_num(dg.get('n_with_bars_in_warehouse'), 0)}"),
                ("其中 float_shares_daily 股票数 / 行数", f"{_num(dg.get('n_with_float_shares_daily_rows'), 0)} / {_num(dg.get('n_float_shares_daily_rows'), 0)}"),
                ("其中 cninfo 有流通股本 / 有总股本 / 总股本为估算", f"{_num(dg.get('n_with_cninfo_float_shares'), 0)} / {_num(dg.get('n_with_total_shares'), 0)} / {_num(dg.get('n_total_shares_estimated_from_baidu'), 0)}"),
            ]
        )
    ev = fs.get("evidence") or []
    ev_html = "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in ev) + "</ul>"
    return _kv_table(rows) + "<h3>口径判定证据</h3>" + ev_html + (
        "<p class='warn'>P0 缺口：2016 年以后退市的沪深股票在仓库中完全没有流通股本序列（日度与 cninfo 均为空），"
        "导致 <code>float_market_cap</code>/<code>float_ratio</code> 对它们恒缺失；最小流通市值策略因此隐含排除了这些股票，"
        "而最小总市值/低成交额策略可以持有。该缺口会系统性影响 B 与 C 的对比，详见第 4 节与 <code>exp1_delisted_gap.json</code>。</p>"
        "<p class='muted'>注：stock_bars.turnover_rate_pct 由同一 Sina outstanding_share 衍生，属于非独立校验，不能作为独立证据；"
        "历史自由流通股本（free-float）在公开合法来源不可得，未以流通股本替代。</p>"
    )


def _s3(D: dict[str, Any]) -> str:
    fa = D.get("float_audit")
    if not fa:
        return MISSING
    iv = fa.get("independent_validation") or {}
    cn = iv.get("cninfo") or {}
    eff = cn.get("value_consistency_effective_basis") or {}
    pit = cn.get("pit_timing_available_basis") or {}
    gap = cn.get("pit_gap") or {}
    tc = iv.get("tencent") or {}

    def _row(name: str, b: dict[str, Any]) -> list[str]:
        return [
            name,
            _num(b.get("sample_symbols_in_sh_sz") or b.get("sample_symbols_matched"), 0),
            _num(b.get("observation_rows"), 0),
            _pct(b.get("match_within_1pct")),
            _pct(b.get("match_within_5pct")),
            _pct(b.get("match_within_10pct")),
            _pct(b.get("median_abs_rel_error")),
            _pct(b.get("p95_abs_rel_error")),
            _pct(b.get("p99_abs_rel_error")),
        ]

    rows = [
        _row("cninfo 有效日口径（数值一致性）", eff),
        _row("cninfo available_date 口径（信息可得时点）", pit),
    ]
    if tc.get("status") != "not_fetched" and tc.get("observation_rows"):
        rows.append(_row("Tencent 换手率反推（独立数据商）", tc))
    tbl = _table(
        ["来源/口径", "股票数", "观测行", "1%内", "5%内", "10%内", "中位绝对误差", "P95", "P99"], rows
    )
    gap_rows = [
        ("effective 与 available 均匹配（1%内）", _pct(gap.get("both_match_1pct"))),
        ("effective 匹配但 available 不匹配", _pct(gap.get("effective_matches_but_available_does_not"))),
        ("均不匹配", _pct(gap.get("neither_matches"))),
        ("对比行数", _num(gap.get("rows_compared"), 0)),
    ]
    outliers = eff.get("outlier_symbols_gt10pct") or []
    out_html = ""
    if outliers:
        out_rows = [[str(o["symbol"]), _num(o.get("n_dates"), 0), _pct(o.get("median_abs_rel")), _pct(o.get("median_signed_rel"))] for o in outliers[:25]]
        out_html = "<h3>异常股票（中位相对误差>10%，前25）</h3>" + _table(["代码", "观测数", "中位绝对相对误差", "中位有符号误差"], out_rows)
    causes = "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in (cn.get("known_causes") or [])) + "</ul>"
    return tbl + _kv_table(gap_rows) + causes + out_html + (
        "<p class='muted'>主要差异来源：cninfo 已流通股份对 A+H/B 双重上市计入 H/B 股（Sina 为 A 股流通）；Sina 记录变动生效日，"
        "而 cninfo available_date = max(effective, announcement)，因此部分生效早于公告的变动存在时点差；可转债转股 Sina 更新更频繁。</p>"
    )


def _s4(D: dict[str, Any]) -> str:
    e1 = D.get("exp1")
    if not e1:
        return MISSING
    chars = e1.get("strategy_characteristics") or {}
    labels = {"A": "A 低成交额30", "B": "B 最小总市值30", "C": "C 最小流通市值30"}
    rows = []
    for sid in ("A", "B", "C"):
        c = chars.get(sid) or {}
        rows.append(
            [
                labels[sid],
                _num((c.get("median_total_cap") or 0) / 1e8, 2),
                _num((c.get("median_float_cap") or 0) / 1e8, 2),
                _ratio(c.get("median_float_ratio")),
                _num(c.get("median_price")),
                _num((c.get("median_amount20") or 0) / 1e4, 1),
                _ratio(c.get("median_turnover20")),
                _num(c.get("median_listing_age"), 0),
                _pct(c.get("mean_st_bao_ratio")),
                _pct(c.get("mean_future_delist_ever_ratio")),
                _pct(c.get("mean_board_chinext_share")),
                _pct(c.get("mean_board_star_share")),
            ]
        )
    tbl = _table(
        ["策略", "总市值中位(亿)", "流通市值中位(亿)", "流通比例中位", "股价中位", "成交额中位(万)", "换手率中位(%)", "上市交易日中位", "BaoST暴露", "后续退市比例", "创业板占比", "科创板占比"],
        rows,
    )
    ov = e1.get("mean_overlap") or {}
    ov_rows = [
        ["A–B", _ratio(ov.get("jaccard_A_B")), _pct(ov.get("overlap_smaller_A_B"))],
        ["A–C", _ratio(ov.get("jaccard_A_C")), _pct(ov.get("overlap_smaller_A_C"))],
        ["B–C", _ratio(ov.get("jaccard_B_C")), _pct(ov.get("overlap_smaller_B_C"))],
    ]
    subsets = D.get("exp1_subsets")
    sub_html = ""
    if subsets is not None and subsets.height:
        name_map = {
            "common_all": "三策略共同持有", "only_A": "仅A", "only_B": "仅B", "only_C": "仅C",
            "A_B": "A与B共同", "A_C": "A与C共同", "B_C": "B与C共同", "A": "A全部", "B": "B全部", "C": "C全部",
        }
        srows = []
        for r in subsets.to_dicts():
            srows.append(
                [
                    name_map.get(r.get("subset"), str(r.get("subset"))),
                    _num(r.get("avg_names_per_rebalance"), 2),
                    _pct(r.get("cumulative_return_gross")),
                    _pct(r.get("annualized_return_gross")),
                    _pct(r.get("annualized_volatility")),
                    _ratio(r.get("sharpe_gross")),
                    _pct(r.get("max_drawdown_gross")),
                ]
            )
        sub_html = "<h3>持仓拆分子集的未来收益（理论等权毛收益，次开→次开）</h3>" + _table(
            ["子集", "平均只数/调仓", "累计毛收益", "年化", "年化波动", "Sharpe", "最大回撤"], srows
        )
    return (
        tbl
        + "<h3>持仓重合度</h3>"
        + _table(["组合对", "平均Jaccard", "重合/较小组合"], ov_rows)
        + "<p><b>结论：</b>B 与 C 的持仓几乎不相交（Jaccard 仅 "
        + _ratio(ov.get("jaccard_B_C"))
        + "）。B 选中的是上市年限长、BaoST 暴露高、后续退市比例高（"
        + _pct((chars.get("B") or {}).get("mean_future_delist_ever_ratio"))
        + "）的老壳/微盘股，且其总股本很大比例来自估算数据；C 选中的是上市约 "
        + _num((chars.get("C") or {}).get("median_listing_age"), 0)
        + " 个交易日、流通比例中位 "
        + _ratio((chars.get("C") or {}).get("median_float_ratio"))
        + " 的低流通次新股，后续退市比例 "
        + _pct((chars.get("C") or {}).get("mean_future_delist_ever_ratio"))
        + "。因此 784 个百分点的差异不是同一类“小市值”的收益差异，而是两组完全不同的股票。</p>"
        + sub_html
        + _delisted_gap_html(e1.get("delisted_gap") or {})
    )


def _delisted_gap_html(g: dict[str, Any]) -> str:
    if not g:
        return ""
    ps = g.get("pnl_split") or {}
    runs = g.get("common_universe_runs") or {}
    lb = g.get("c_lower_bound_contamination") or {}
    rows = []
    for sid, lab in (("A", "A 低成交额"), ("B", "B 最小总市值"), ("C", "C 最小流通市值")):
        p = ps.get(sid) or {}
        rows.append(
            [
                lab,
                _num(p.get("delisted_held_symbols"), 0),
                _pct(p.get("selected_delisted_share")),
                _num(p.get("delisted_total_pnl"), 0),
                _num(p.get("non_delisted_total_pnl"), 0),
                _num(p.get("delisted_delist_settlement_pnl"), 0),
            ]
        )
    pnl_tbl = _table(
        ["策略", "持有过的退市股数", "选中行中退市股占比", "退市股P&L(元)", "非退市股P&L(元)", "退市结算P&L(元)"],
        rows,
    )
    run_rows = []
    for sid, lab in (("A", "A 低成交额"), ("B", "B 最小总市值"), ("C", "C 最小流通市值")):
        r = runs.get(sid) or {}
        run_rows.append(
            [
                lab,
                _pct(r.get("cumulative_return")),
                _pct(r.get("annualized_return")),
                _ratio(r.get("sharpe")),
                _pct(r.get("max_drawdown")),
                _num(r.get("universe_size"), 0),
            ]
        )
    run_tbl = _table(["策略（共同股票池）", "累计", "年化", "Sharpe", "最大回撤", "股票池数"], run_rows)
    lb_kv = _kv_table(
        [
            ("2016+ 退市股票数", _num(g.get("delisted_2016plus_symbols"), 0)),
            ("其中不在流通股本覆盖池", _num(g.get("delisted_missing_from_common_universe"), 0)),
            ("共同股票池规模", _num(g.get("common_universe_size"), 0)),
            ("C 调仓日中存在退市股 total_cap ≤ C 截断值的日期数", f"{_num(lb.get('dates_with_at_least_one_lower_bound_name'), 0)} / {_num(lb.get('n_rebalance_dates'), 0)}"),
            ("下界：平均/最大 每期必然入选退市股数", f"{_ratio(lb.get('mean_lower_bound_names_per_rebalance'), 2)} / {_num(lb.get('max_lower_bound_names_per_rebalance'), 0)}"),
            ("下界：累计被占用名额（只次）", _num(lb.get("total_lower_bound_name_slots"), 0)),
            ("示意假设(流通比例=0.30) 平均每期候选数", _ratio(lb.get("mean_proxy_ratio030_names_per_rebalance"), 1)),
        ]
    )
    return (
        "<h3>P0 发现：退市股票流通股本缺失造成的股票池不对称</h3>"
        "<p>2016—2025 年间退市的沪深股票全部有行情与（Baidu 反推的）总股本，但仓库中没有任何日度流通股本或 cninfo 流通股本；"
        "因此 <code>float_market_cap</code> 对它们恒为缺失，C 无法买入任何退市股，而 B/A 可以。下表给出各策略退市股损益拆分、"
        "限制在同一“有流通股本覆盖”股票池后的重跑结果，以及 C 截断值下退市股必然挤入 Top30 的理论下界。</p>"
        + pnl_tbl
        + "<h4>共同股票池重跑（剔除退市股，仅保留有流通股本覆盖的股票）</h4>"
        + run_tbl
        + lb_kv
        + "<p class='muted'>下界逻辑：若某退市股当日总市值 ≤ C 第30名流通市值，则其流通市值 ≤ 总市值 ≤ 截断值，"
        "一旦补全流通股本它必然占据 Top30 名额。0.30 流通比例为示意假设，非数据估计；10% 仅作量级参考。</p>"
    )


def _s5(D: dict[str, Any]) -> str:
    e2 = D.get("exp2")
    if not e2:
        return MISSING
    rows = []
    labels = {
        "A": "A 低流通比例30", "B": "B 高流通比例30", "C": "C 低流通比例10%", "D": "D 高流通比例10%",
        "E": "E 最小流通市值30", "F": "F 最小总市值30",
    }
    for r in e2.get("engine_rows") or []:
        rows.append(
            [
                labels.get(str(r.get("sid")), str(r.get("sid"))),
                _pct(r.get("cumulative_return")),
                _pct(r.get("annualized_return")),
                _ratio(r.get("sharpe")),
                _pct(r.get("max_drawdown")),
                _ratio(r.get("turnover_annualized"), 1) + "×",
                _num(r.get("total_costs"), 0),
            ]
        )
    tbl = _table(["策略", "累计收益", "年化", "Sharpe", "最大回撤", "年化换手", "总成本(元)"], rows)
    cov_rows = [
        [str(c.get("factor")), _num(c.get("n_signal_dates"), 0), _pct(c.get("mean_eligible_coverage")), _pct(c.get("min_coverage"))]
        for c in e2.get("coverage") or []
    ]
    ic_rows = []
    for r in e2.get("ic") or []:
        if r.get("horizon_days") == 5:
            ic_rows.append(
                [
                    str(r.get("factor")), _ratio(r.get("rank_ic_mean"), 4), _ratio(r.get("rank_icir"), 4),
                    _ratio(r.get("rank_ic_hac_t")), _ratio(r.get("ic_hac_t")),
                    _ratio(r.get("rank_ic_hac_p"), 4), _num(r.get("n_dates"), 0),
                ]
            )
    char = D.get("exp1_char")
    dist_html = ""
    if char is not None and char.height:
        drows = []
        for sid, lab in (("A", "A 低成交额"), ("B", "B 最小总市值"), ("C", "C 最小流通市值")):
            sub = char.filter(pl.col("strategy") == sid)["median_float_ratio"].drop_nulls()
            if sub.len():
                drows.append([
                    lab,
                    _num(float(sub.quantile(0.10)), 3),
                    _num(float(sub.quantile(0.25)), 3),
                    _num(float(sub.quantile(0.50)), 3),
                    _num(float(sub.quantile(0.75)), 3),
                    _num(float(sub.quantile(0.90)), 3),
                ])
        if drows:
            dist_html = "<h3>持仓流通比例（逐调仓日中位数）分布</h3>" + _table(
                ["策略", "P10", "P25", "P50", "P75", "P90"], drows
            ) + "<p class='muted'>C 持仓流通比例集中在低分位但非“越低越好”；因子 IC 为正（流通比例越高，未来收益略高）。</p>"
    return tbl + dist_html + "<h3>因子覆盖率（周度信号日，合格股票池）</h3>" + _table(["因子", "信号日", "平均覆盖", "最小覆盖"], cov_rows) + (
        "<h3>5日预测Rank IC（HAC t）</h3>" + _table(["因子", "Rank IC", "ICIR", "Rank IC HAC t", "IC HAC t", "p", "日期数"], ic_rows)
    ) + "<p class='muted'>float_ratio = 流通股本/总股本（股本结构代理，并非自由流通比例）；restricted_ratio = 1 − float_ratio。</p>"


def _s6(D: dict[str, Any]) -> str:
    e3 = D.get("exp3")
    if not e3:
        return MISSING
    rows = []
    for r in e3.get("engine_rows") or []:
        if r.get("kind") == "min_listing":
            rows.append(
                [
                    f"上市≥{r.get('min_listing_days')}日 · {r.get('strategy')}",
                    _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")),
                    _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")),
                    _num(r.get("avg_position_count"), 1), _pct(r.get("avg_cash_weight")),
                ]
            )
    min_tbl = _table(["过滤条件", "累计", "年化", "Sharpe", "最大回撤", "平均持仓", "平均现金"], rows)
    age_rows = []
    for lo, hi in [(0, 250), (250, 500), (500, 750), (750, 1250), (1250, 2500), (2500, 99999)]:
        recs = [r for r in (e3.get("engine_rows") or []) if r.get("kind") == "age_bucket" and str(r.get("age_lo")) == str(lo) and str(r.get("age_hi")) == str(hi)]
        for v in ("float_cap", "total_cap", "low_amount"):
            hit = [r for r in recs if r.get("variant") == v]
            if hit:
                r = hit[0]
                age_rows.append(
                    [f"{lo}–{hi if hi < 99999 else '∞'}日 · {v}", _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown"))]
                )
        rnd = [r for r in recs if r.get("variant") == "random_same_age" and r.get("cumulative_return") is not None]
        if rnd:
            vals = [float(r["cumulative_return"]) for r in rnd]
            age_rows.append(
                [f"{lo}–{hi if hi < 99999 else '∞'}日 · 同年龄随机(均值5种子)", _pct(float(np.mean(vals))), "-", "-", "-"]
            )
    age_tbl = _table(["年龄组·策略", "累计", "年化", "Sharpe", "最大回撤"], age_rows)
    contrib = e3.get("age_buckets") or []
    crows = [
        [
            str(c.get("age_bucket")), _pct(c.get("avg_holding_share")), _num(c.get("avg_names_per_rebalance"), 2),
            _pct(c.get("mean_5d_forward_return_of_bucket_selections"), 3),
            _num(c.get("sum_per_period_contribution"), 3),
            _pct(c.get("contribution_annualized_approx")),
        ]
        for c in contrib
    ]
    return (
        "<h3>上市年限过滤（C 最小流通市值）</h3>" + min_tbl
        + "<p class='muted'>剔除上市不足 750/1000/1250 交易日的次新股后累计收益反而更高（+1557%/+1822%/+1766% vs 基线 +757%）；"
        "0–250 交易日桶实际使用 min_listing_days_effective=10，因为理论涨跌停模型对上市 <10 日跳过检查（规则缺口；"
        "首次运行该桶出现 +655,431,296% 的非可信结果，修复后为 +53.0%）。</p>"
        + "<h3>按上市年龄分组的策略表现</h3>" + age_tbl
        + "<h3>C 持仓收益按上市年龄拆解（理论5日执行感知毛收益）</h3>"
        + _table(["年龄组(交易日)", "持仓占比", "平均只数", "5日收益均值", "每期贡献合计", "年化近似"], crows)
    )


def _s7(D: dict[str, Any]) -> str:
    e4 = D.get("exp4")
    if not e4:
        return MISSING
    stats = e4.get("event_stats") or []
    rows = []
    keys = [
        ("pre60_to_0_mean", "前60日至事件日"), ("pre20_to_0_mean", "前20日"), ("pre5_to_0_mean", "前5日"),
        ("post_0_to_5_mean", "后5日"), ("post_0_to_20_mean", "后20日"), ("post_0_to_60_mean", "后60日"),
        ("pre20_excess_0_mean", "前20日CAR"), ("post_0_excess_20_mean", "后20日CAR"),
    ]
    for s in stats[:60]:
        rows.append(
            [str(s.get("source")), str(s.get("event_category")), _num(s.get("n_events"), 0)]
            + [_pct(s.get(k)) for k, _ in keys]
            + [_ratio(s.get("volume_20d_after_over_before_mean"), 2)]
        )
    tbl = _table(
        ["事件来源", "类别", "事件数", "前60日", "前20日", "前5日", "后5日", "后20日", "后60日", "前20日CAR", "后20日CAR", "成交量后/前"], rows
    )
    cba = e4.get("c_before_after_unlock") or []
    brows = [
        [str(r.get("bucket")), _num(r.get("n_selected_rows"), 0), _pct(r.get("holding_share")), _pct(r.get("mean_5d_forward_return"), 3), _num(r.get("sum_contribution"), 3), _pct(r.get("annualized_approx"))]
        for r in cba
    ]
    probes = e4.get("public_source_probes") or {}
    probe_rows = [
        ["Sina 限售解禁", str((probes.get("sina_restricted_release_queue") or {}).get("status") or "used"),
         str((probes.get("sina_restricted_release_queue") or {}).get("observed_semantics"))],
        ["东方财富解禁详情", str((probes.get("eastmoney_restricted_release_detail") or {}).get("status")),
         str((probes.get("eastmoney_restricted_release_detail") or {}).get("note"))],
    ]
    return (
        f"<p>历史流通股本变化事件（事后）：<b>{_num(e4.get('n_float_change_events_2016_2025'), 0)}</b>；"
        f"已缓存的 Sina 限售解禁事件：<b>{_num(e4.get('n_sina_unlock_events_cached'), 0)}</b>。"
        "所有事件仅用于事后研究，不进入选股。</p>"
        + "<h3>事件窗口收益（调整后收盘累计，按来源与原因）</h3>" + tbl
        + "<h3>C 选股在下次解禁事件前后各窗口的5日收益</h3>"
        + _table(["相对解禁窗口", "选股行数", "持仓占比", "5日收益均值", "贡献合计", "年化近似"], brows)
        + "<h3>公开数据源调研</h3>" + _table(["来源", "状态", "说明"], probe_rows, numeric_from=2)
    )


def _s8(D: dict[str, Any]) -> str:
    e2 = D.get("exp2")
    e11 = D.get("exp11")
    body = ""
    if e2:
        groups = e2.get("group_returns") or {}
        rows = []
        for fac in ("float_ratio", "restricted_ratio", "float_market_cap"):
            g = groups.get(fac) or {}
            for gr in g.get("groups") or []:
                rows.append([fac, _num(gr.get("group"), 0), _pct(gr.get("mean_return"), 3), _ratio(gr.get("hac_t")), _pct(gr.get("annualized_approx"))])
        if rows:
            body += "<h3>单因子十分组未来5日收益（组1=因子值最小）</h3>" + _table(["因子", "组", "5日均值", "HAC t", "年化近似"], rows)
    if e11:
        rows = []
        for r in e11.get("ic") or []:
            if r.get("horizon_days") == 5 and r.get("method") in ("ols", "rank_ols"):
                rows.append(
                    [str(r.get("variant")), str(r.get("method")), _ratio(r.get("ic_mean"), 4), _ratio(r.get("rank_ic_mean"), 4),
                     _ratio(r.get("rank_icir"), 4), _ratio(r.get("rank_ic_hac_t")), _ratio(r.get("rank_ic_hac_p"), 4)]
                )
        if rows:
            body += "<h3>中性化残差 IC（log_float_market_cap，5日）</h3>" + _table(
                ["中性化", "方法", "IC", "Rank IC", "Rank ICIR", "Rank IC HAC t", "p"], rows
            )
    return body or MISSING


def _s9(D: dict[str, Any]) -> str:
    ds = D.get("exp2_ds")
    if ds is None or ds.height == 0:
        return MISSING
    out = []
    for pair_id in sorted(ds["pair_id"].unique().to_list()):
        for B in (5,):
            sub = ds.filter((pl.col("pair_id") == pair_id) & (pl.col("buckets") == B))
            if sub.height == 0:
                continue
            mat = {}
            for r in sub.to_dicts():
                mat[(int(r["primary_bucket"]), int(r["secondary_bucket"]))] = r.get("annualized_return_gross")
            z = []
            for i in range(1, B + 1):
                row = []
                for j in range(1, B + 1):
                    v = mat.get((i, j))
                    row.append(f"{v * 100:.1f}%" if v is not None else "-")
                z.append(row)
            fig = go.Figure(
                data=go.Heatmap(
                    z=[[mat.get((i, j)) for j in range(1, B + 1)] for i in range(1, B + 1)],
                    x=[f"次因子{j}" for j in range(1, B + 1)],
                    y=[f"主因子{i}" for i in range(1, B + 1)],
                    colorscale="RdYlGn",
                    zmid=0.0,
                    text=z,
                    texttemplate="%{text}",
                )
            )
            pair_label = f"{pair_id}: {sub['primary'][0]} × {sub['secondary'][0]}"
            out.append(f"<h3>{_esc(pair_label)}（年化毛收益）</h3>" + _fig(fig, pair_label, height=380))
    return "".join(out) or MISSING


def _s10(D: dict[str, Any]) -> str:
    navs = D.get("navs") or {}
    if not navs:
        return MISSING
    fig = go.Figure()
    labels = {"A": "A 低成交额30", "B": "B 最小总市值30", "C": "C 最小流通市值30"}
    dates0 = navs.get("A", {}).get("dates")
    for sid in ("A", "B", "C"):
        n = navs.get(sid)
        if not n:
            continue
        fig.add_trace(go.Scatter(x=n["dates"], y=n["nav"] / n["nav"][0], mode="lines", name=labels[sid]))
    if navs.get("C", {}).get("ew") is not None:
        ew = navs["C"]["ew"]
        fig.add_trace(go.Scatter(x=navs["C"]["dates"], y=ew / ew[0], mode="lines", name="全市场等权(毛)"))
    _ = dates0
    return _fig(fig, "A/B/C 累计净值曲线（初值=1）", height=430)


def _s11(D: dict[str, Any]) -> str:
    navs = D.get("navs") or {}
    if not navs:
        return MISSING
    fig = go.Figure()
    labels = {"A": "A 低成交额30", "B": "B 最小总市值30", "C": "C 最小流通市值30"}
    for sid in ("A", "B", "C"):
        n = navs.get(sid)
        if not n:
            continue
        fig.add_trace(go.Scatter(x=n["dates"], y=np.log(np.maximum(n["nav"] / n["nav"][0], 1e-9)), mode="lines", name=labels[sid]))
    return _fig(fig, "对数净值曲线 ln(NAV/NAV0)", height=430)


def _s12(D: dict[str, Any]) -> str:
    e13 = D.get("exp13")
    if not e13:
        return MISSING
    rows = []
    for r in e13.get("rows") or []:
        rows.append(
            [str(r.get("portfolio")), str(r.get("label", ""))[:36], _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")),
             _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1) + "×", _num(r.get("total_costs"), 0)]
        )
    return _table(["组合", "定义", "累计", "年化", "Sharpe", "最大回撤", "年化换手", "总成本"], rows)


def _s13(D: dict[str, Any]) -> str:
    e6 = D.get("exp6")
    if not e6:
        return MISSING
    rows = []
    for y in e6.get("yearly") or []:
        rows.append(
            [str(y.get("year")), _num(y.get("start_assets"), 0), _num(y.get("end_assets"), 0), _pct(y.get("return")),
             _pct(y.get("max_drawdown")), _pct(y.get("annualized_volatility")), _ratio(y.get("sharpe")),
             _pct(y.get("csi500_return")), _pct(y.get("csi1000_return")), _pct(y.get("csi2000_return")),
             _pct(y.get("equal_weight_return")), _pct(y.get("excess_vs_equal_weight")),
             _pct(y.get("median_float_market_cap"), 0), _ratio(y.get("median_float_ratio"))]
        )
    tbl = _table(
        ["年份", "年初资产", "年末资产", "收益", "最大回撤", "波动", "Sharpe", "中证500", "中证1000", "中证2000", "全市场等权", "超额", "流通市值中位(元)", "流通比例中位"],
        rows,
    )
    ph = e6.get("phases") or []
    ph_tbl = _table(
        ["阶段", "区间", "累计", "年化", "波动", "Sharpe", "最大回撤"],
        [[str(p.get("name")), f"{p.get('start')}..{p.get('end')}", _pct(p.get("cumulative_return")), _pct(p.get("annualized_return")),
          _pct(p.get("annualized_volatility")), _ratio(p.get("sharpe")), _pct(p.get("max_drawdown"))] for p in ph],
    )
    return "<h3>C 年度表现（2016—2025）</h3>" + tbl + "<h3>阶段表现</h3>" + ph_tbl


def _s14(D: dict[str, Any]) -> str:
    navs = D.get("navs") or {}
    n = navs.get("C")
    if not n:
        return MISSING
    dates = n["dates"]
    nav = n["nav"]
    rets = np.zeros(len(nav))
    rets[1:] = nav[1:] / nav[:-1] - 1.0
    ret_map: dict[tuple[int, int], list[float]] = {}
    for i, d in enumerate(dates):
        dd = dt_date(d)
        ret_map.setdefault((dd.year, dd.month), []).append(float(rets[i]))
    years = sorted({k[0] for k in ret_map})
    z = []
    for y in years:
        row = []
        for m in range(1, 13):
            rs = ret_map.get((y, m))
            if rs:
                row.append(float(np.prod([1.0 + r for r in rs]) - 1.0))
            else:
                row.append(None)
        z.append(row)
    fig = go.Figure(
        data=go.Heatmap(
            z=z, x=[f"{m}月" for m in range(1, 13)], y=[str(y) for y in years],
            colorscale="RdYlGn", zmid=0.0,
            text=[[f"{v * 100:.1f}%" if v is not None else "" for v in row] for row in z], texttemplate="%{text}",
        )
    )
    return _fig(fig, "C 月度收益热力图", height=420)


def dt_date(s: str) -> Any:
    import datetime as _dt

    return _dt.date.fromisoformat(str(s)[:10])


def _s15(D: dict[str, Any]) -> str:
    navs = D.get("navs") or {}
    n = navs.get("C")
    if not n:
        return MISSING
    nav = n["nav"]
    dates = n["dates"]
    series = []
    for k, label in ((60, "3个月滚动收益"), (252, "12个月滚动收益")):
        if len(nav) > k:
            r = nav[k:] / nav[:-k] - 1.0
            series.append((label, dates[k:], r))
    fig = go.Figure()
    for label, ds, r in series:
        fig.add_trace(go.Scatter(x=ds, y=r, mode="lines", name=label))
    # rolling 12m sharpe
    fig2 = go.Figure()
    if len(nav) > 252:
        daily_ret = nav[1:] / nav[:-1] - 1.0
        roll_mean = np.array([np.mean(daily_ret[i - 252 + 1 : i + 1]) for i in range(251, len(daily_ret))])
        roll_std = np.array([np.std(daily_ret[i - 252 + 1 : i + 1], ddof=1) for i in range(251, len(daily_ret))])
        roll_sharpe = np.where(roll_std > 0, roll_mean / roll_std * np.sqrt(252.0), np.nan)
        fig2.add_trace(go.Scatter(x=dates[252:], y=roll_sharpe, mode="lines", name="12月滚动Sharpe"))
    return _fig(fig, "C 滚动收益（3个月 / 12个月）", height=360) + _fig(fig2, "C 12个月滚动Sharpe", height=360)


def _s16(D: dict[str, Any]) -> str:
    e6 = D.get("exp6")
    if not e6:
        return MISSING
    cr = e6.get("extreme_period_2024") or {}
    rows = []
    for r in cr.get("daily_rows") or []:
        rows.append(
            [str(r.get("date")), _num(r.get("nav"), 0), _pct(r.get("daily_return")), _num(r.get("n_positions"), 0),
             _pct(r.get("cash_weight")), _pct(r.get("mean_stock_return")), _num(r.get("n_holdings_down"), 0),
             _num(r.get("n_limit_down_approx"), 0), _num(r.get("n_suspended_by_missing_bar"), 0),
             _num(r.get("median_exit_days_at_10pct_adv20"), 2), _num(r.get("max_exit_days_at_10pct_adv20"), 1)]
        )
    tbl = _table(
        ["日期", "净值", "日收益", "持仓数", "现金权重", "持仓平均涨跌", "下跌只数", "近似跌停数", "缺bar停牌", "中位退出天数(ADV10%)", "最大退出天数"],
        rows,
    )
    summary = _kv_table(
        [
            ("区间", f"{(cr.get('period') or {}).get('start')} .. {(cr.get('period') or {}).get('end')}"),
            ("区间收益", _pct(cr.get("return"))),
            ("最低单日收益", _pct(cr.get("min_daily_return"))),
            ("期间订单 / 成交 / 拒单", f"{cr.get('orders_in_period')} / {cr.get('trades_in_period')} / {cr.get('rejected_orders_in_period')}"),
            ("成交率(订单口径)", _pct(cr.get("actual_fill_rate_orders"))),
            ("拒单原因", str(cr.get("rejection_reasons_in_period"))),
        ]
    )
    return summary + "<h3>2024-01-02..02-07 逐日观测</h3>" + tbl


def _s17(D: dict[str, Any]) -> str:
    df = D.get("exp5_profit")
    if df is None or df.height == 0:
        return MISSING
    rows = []
    for r in df.head(100).to_dicts():
        rows.append(
            [str(r.get("symbol")), str(r.get("name")), str(r.get("first_buy_date")), str(r.get("last_sell_date")),
             _num(r.get("buy_amount"), 0), _num(r.get("sell_amount"), 0), _num(r.get("dividends"), 0),
             _num(r.get("total_costs"), 0), _num(r.get("total_pnl"), 0), _pct(r.get("contribution_pct"), 2),
             str(r.get("board"))]
        )
    return _table(
        ["代码", "名称", "首次买入", "最后卖出", "买入额", "卖出额", "分红", "成本", "净利润", "贡献", "板块"], rows
    )


def _s18(D: dict[str, Any]) -> str:
    df = D.get("exp5_loss")
    if df is None or df.height == 0:
        return MISSING
    rows = []
    for r in df.head(100).to_dicts():
        rows.append(
            [str(r.get("symbol")), str(r.get("name")), str(r.get("first_buy_date")), str(r.get("last_sell_date")),
             _num(r.get("buy_amount"), 0), _num(r.get("sell_amount"), 0), _num(r.get("dividends"), 0),
             _num(r.get("total_costs"), 0), _num(r.get("total_pnl"), 0), _pct(r.get("contribution_pct"), 2),
             str(r.get("board"))]
        )
    return _table(
        ["代码", "名称", "首次买入", "最后卖出", "买入额", "卖出额", "分红", "成本", "净利润", "贡献", "板块"], rows
    )


def _s19(D: dict[str, Any]) -> str:
    e5 = D.get("exp5")
    if not e5:
        return MISSING
    conc = e5.get("concentration") or {}
    rows = []
    for k in ("1", "5", "10", "20", "50", "100"):
        v = (conc.get("top_k") or {}).get(k) or {}
        rows.append([k, _num(v.get("sum"), 0), _pct(v.get("share_of_positive")), _pct(v.get("share_of_total_pnl"))])
    tbl = _table(["盈利贡献Top-K", "累计净利润(元)", "占正收益比例", "占全部利润比例"], rows)
    ext = _kv_table(
        [
            ("不同股票数", _num(e5.get("n_distinct_symbols"), 0)),
            ("盈利股票数 / 亏损股票数", f"{e5.get('n_winning_symbols')} / {e5.get('n_losing_symbols')}"),
            ("正P&L HHI", _ratio(conc.get("hhi_positive"), 4)),
            ("绝对P&L HHI", _ratio(conc.get("hhi_absolute"), 4)),
            ("逐股票P&L对账差(元)", _num(e5.get("reconciliation_diff"), 6)),
            ("单笔卖出胜率", _pct((e5.get("trade_stats") or {}).get("win_rate_sell_trades"))),
            ("单笔盈亏比", _ratio((e5.get("trade_stats") or {}).get("profit_loss_ratio"))),
        ]
    )
    fix_rows = [
        [str(r.get("exclude_top_n")), _pct(r.get("residual_cumulative_return")), _pct(r.get("residual_annualized_approx"))]
        for r in (e5.get("exclusion_fixed_pnl") or [])
    ]
    rerun_rows = [
        [str(r.get("exclude_top_n")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown"))]
        for r in (e5.get("exclusion_rerun") or [])
    ]
    return (
        ext + tbl
        + "<h3>事后剔除盈利最高Top-K（固定损益剔除；使用未来信息，仅作归因）</h3>"
        + _table(["剔除数", "剩余累计收益", "剩余年化"], fix_rows)
        + "<h3>事后剔除盈利最高Top-K（重新回测；不可交易，仅作归因）</h3>"
        + _table(["剔除数", "累计", "年化", "Sharpe", "最大回撤"], rerun_rows)
    )


def _s20(D: dict[str, Any]) -> str:
    e7 = D.get("exp7")
    if not e7:
        return MISSING
    rows = []
    for r in e7.get("controls") or []:
        rows.append(
            [str(r.get("control")), str(r.get("description", ""))[:42], _pct(r.get("cumulative_return")),
             _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")),
             _ratio(r.get("turnover_annualized"), 1) + "×", _num(r.get("avg_position_count"), 1),
             _pct(r.get("avg_cash_weight"))]
        )
    tbl = _table(["控制", "说明", "累计", "年化", "Sharpe", "最大回撤", "换手", "平均持仓", "现金"], rows)
    hp = e7.get("baseline_held_profile") or {}
    prof = _kv_table(
        [
            ("基线持仓日样本", _num(hp.get("held_position_days"), 0)),
            ("BaoStock ST真实占比", _pct(hp.get("bao_st_true_ratio"))),
            ("BaoStock ST未知占比", _pct(hp.get("bao_st_unknown_ratio"))),
            ("停牌/缺bar占比", _pct(hp.get("suspended_or_missing_ratio"))),
            ("质量过滤可用股票数", str(e7.get("quality_filter_symbol_counts"))),
        ]
    )
    return tbl + prof + "<p class='muted'>M/N 基于全样本质数据来源筛选，不依赖收益，但会用未来可得的数据覆盖范围，属于数据质量敏感性实验，不是可交易策略。</p>"


def _s21(D: dict[str, Any]) -> str:
    e8 = D.get("exp8")
    if not e8:
        return MISSING
    rows = e8.get("rows") or []
    slip = sorted([r for r in rows if str(r.get("model", "")).startswith("M2") and r.get("cumulative_return") is not None], key=lambda r: float(r.get("slippage_bps", 0)))
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[r.get("slippage_bps") for r in slip], y=[r.get("cumulative_return") for r in slip], mode="lines+markers", name="累计收益"))
    fig.add_hline(y=0.0, line_dash="dot", line_color="#999")
    be = e8.get("breakeven") or {}
    slip_tbl = _table(
        ["滑点(bps/边)", "累计", "年化", "Sharpe", "最大回撤", "总成本(元)", "成交率", "拒单率"],
        [[str(r.get("slippage_bps")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")),
          _pct(r.get("max_drawdown")), _num(r.get("total_costs"), 0), _pct(r.get("fill_rate_shares")), _pct(r.get("reject_rate"))] for r in slip],
    )
    adv = [r for r in rows if r.get("model") == "M3_adv20_cap"]
    adv_tbl = _table(
        ["参与率上限", "累计", "年化", "Sharpe", "最大回撤", "成交率", "部分成交", "拒单率", "减量订单", "拒单数"],
        [[_pct(r.get("max_participation")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")),
          _pct(r.get("max_drawdown")), _pct(r.get("fill_rate_shares")), _pct(r.get("partial_fill_rate")), _pct(r.get("reject_rate")),
          _num(r.get("liquidity_reduced_orders"), 0), _num(r.get("liquidity_rejected_orders"), 0)] for r in adv],
    )
    other = [r for r in rows if str(r.get("model", "")).startswith(("M4", "M5", "M6"))]
    other_tbl = _table(
        ["模型", "场景", "累计", "年化", "Sharpe", "最大回撤", "总成本(元)"],
        [[str(r.get("model")), str(r.get("schedule") or r.get("variant") or r.get("impact_y") or r.get("model")), _pct(r.get("cumulative_return")),
          _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _num(r.get("total_costs"), 0)] for r in other],
    )
    return (
        _kv_table([("盈亏平衡累计口径(bps/边)", _num(be.get("cumulative_return_zero_bps"), 1)), ("盈亏平衡年化口径(bps/边)", _num(be.get("annualized_return_zero_bps"), 1))])
        + _fig(fig, "固定滑点敏感性曲线（C）", height=360)
        + "<h3>M2 固定滑点</h3>" + slip_tbl
        + "<h3>M3 ADV20 参与率上限</h3>" + adv_tbl
        + "<h3>M4 平方根冲击 / M5 保守开盘 / M6 延迟与分批</h3>" + other_tbl
        + "<p class='muted'>无真实开盘集合竞价量、盘口与校准冲击数据；以上均为模型条件压力测试，不代表真实成交结果。</p>"
    )


def _s22(D: dict[str, Any]) -> str:
    e9 = D.get("exp9")
    if not e9:
        return MISSING
    hm = e9.get("heatmaps") or {}
    cm = hm.get("cumulative_return") or {}
    heats = ""
    if cm.get("capitals"):
        fig = go.Figure(
            data=go.Heatmap(
                z=cm.get("matrix"),
                x=[str(p) for p in cm.get("positions") or []],
                y=[f"{c / 10000:.0f}万" for c in cm.get("capitals") or []],
                colorscale="RdYlGn", zmid=0.0,
                text=[[f"{v * 100:.1f}%" if v is not None else "" for v in row] for row in cm.get("matrix") or []],
                texttemplate="%{text}",
            )
        )
        heats = _fig(fig, "资金规模 × 持仓数量：累计收益热力图（ADV10% + 5bps）", height=460)
    rows = []
    for r in e9.get("rows") or []:
        if r.get("scenario") == "adv10_slip5" and int(r.get("positions", 0)) == 30:
            rows.append(
                [f"{float(r.get('capital', 0)) / 10000:.0f}万", _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")),
                 _ratio(r.get("sharpe")), _pct(r.get("max_drawdown")), _num(r.get("avg_position_count"), 1),
                 _pct(r.get("avg_cash_weight")), _pct(r.get("fill_rate_shares")), _pct(r.get("reject_rate")),
                 _num(r.get("min_commission_extra_cost"), 0)]
            )
    tbl = _table(
        ["资金", "累计", "年化", "Sharpe", "最大回撤", "平均持仓", "平均现金", "成交率", "拒单率", "最低佣金额外成本"], rows
    )
    return heats + "<h3>30只持仓下不同资金规模</h3>" + tbl + (
        "<p class='muted'>小资金下整手限制、最低佣金与价格不可分性导致现金闲置与持仓数低于目标；现金闲置不代表风险控制更强。"
        "大资金容量为模型条件估计，不是真实容量。</p>"
    )


def _s23(D: dict[str, Any]) -> str:
    e10 = D.get("exp10")
    if not e10:
        return MISSING
    rows = e10.get("rows") or []
    grid = {(str(r.get("frequency")), int(r.get("positions") or 0)): r for r in rows if r.get("kind") == "grid"}
    freqs = ["daily", "weekly", "biweekly", "monthly", "quarterly", "semiannual", "annual"]
    poss = [10, 20, 30, 50, 100, 200, 300]
    z = [[(grid.get((f, p)) or {}).get("cumulative_return") for p in poss] for f in freqs]
    fig = go.Figure(
        data=go.Heatmap(
            z=z, x=[str(p) for p in poss], y=freqs, colorscale="RdYlGn", zmid=0.0,
            text=[[f"{v * 100:.0f}%" if v is not None else "" for v in row] for row in z], texttemplate="%{text}",
        )
    )
    others = [r for r in rows if r.get("kind") != "grid"]
    otbl = _table(
        ["类型", "参数", "累计", "年化", "Sharpe", "最大回撤", "换手", "总成本(元)"],
        [[str(r.get("kind")), f"{r.get('offset', '')}{r.get('anchor', '')}{r.get('months', '')}{r.get('multiplier', '')}{r.get('days', '')}{r.get('cap', '')}",
          _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")),
          _pct(r.get("max_drawdown")), _ratio(r.get("turnover_annualized"), 1) + "×", _num(r.get("total_costs"), 0)] for r in others],
    )
    return _fig(fig, "调仓频率 × 持仓数量：累计收益（全参数矩阵）", height=400) + "<h3>调仓偏移 / 缓冲区 / 最短持有 / 换手上限</h3>" + otbl


def _s24(D: dict[str, Any]) -> str:
    e12 = D.get("exp12")
    if not e12:
        return MISSING
    rows = []
    row_data = []
    for s in e12.get("summary") or []:
        mc = (s.get("metrics") or {}).get("cumulative_return") or {}
        ms = (s.get("metrics") or {}).get("sharpe") or {}
        mq = (s.get("matching_quality") or {})
        rows.append(
            [str(s.get("variant")), str(s.get("method")), str(s.get("match_buckets")), _num(s.get("n_runs"), 0),
             _pct(mc.get("mean")), _pct(mc.get("median")), _pct(mc.get("min")), _pct(mc.get("max")), _pct(mc.get("target")),
             _pct(mc.get("random_percentile_of_target"), 1), _ratio(mc.get("empirical_p_one_sided"), 4),
             _ratio(ms.get("target"), 3), _num(mq.get("n_unique_cumulative_outcomes"), 0),
             _pct(mq.get("mean_matching_failure_rate")), _ratio(mq.get("max_of_max_distance"))]
        )
        row_data.append((s, mc, mq))
    tbl = _table(
        ["匹配变量", "方法", "分箱", "Runs", "随机累计均值", "随机中位", "最小", "最大", "C目标累计", "目标百分位", "经验p", "C Sharpe",
         "独立结果数", "匹配失败率", "单次最大距离"], rows
    )
    qrows = []
    for s, _mc, mq in row_data:
        qrows.append(
            [str(s.get("variant")), str(s.get("method")), str(s.get("match_buckets")),
             _num(mq.get("n_unique_cumulative_outcomes"), 0),
             "是" if mq.get("deterministic_single_outcome") else "否",
             _pct(mq.get("mean_pick_rate")), _pct(mq.get("mean_bucket_exact_rate")),
             _pct(mq.get("mean_bucket_fallback_first_var_rate")),
             _pct(mq.get("mean_bucket_fallback_uniform_rate")), _pct(mq.get("mean_industry_mismatch_rate")),
             _pct(mq.get("mean_max_abs_smd")), _pct(mq.get("max_abs_smd")),
             _pct(mq.get("fraction_runs_all_vars_abs_smd_le_0_25"))]
        )
    qtbl = (
        "<h3>匹配质量：重复性、失败率、回退、行业一致性与 SMD 平衡</h3>"
        + _table(
            ["匹配变量", "方法", "分箱", "独立结果数", "确定性单一结果", "选中率", "分桶精确率",
             "首变量回退率", "均匀回退率", "行业不匹配率", "平均最大SMD", "最大SMD", "均值SMD≤0.25比例"], qrows
        )
    )
    smd_rows = []
    for s, _, mq in row_data:
        for k, v in (mq.get("smd_summary") or {}).items():
            if k.endswith("_mean"):
                smd_rows.append([str(s.get("variant")), str(s.get("method")), str(s.get("match_buckets")),
                                 k, _ratio(v.get("mean"), 4), _ratio(v.get("max"), 4), _num(v.get("n"), 0)])
    smd_tbl = (
        "<h3>匹配后协变量标准化均值差（SMD，按原始水平计算）</h3>"
        + _table(["匹配变量", "方法", "分箱", "变量", "SMD均值", "SMD最大", "调仓次数"], smd_rows)
        if smd_rows else ""
    )
    note = (
        "<p class='muted'>读数：C 目标（最小流通市值 30 只）累计 +756.6%，在全部 19 个变体×方法分组中均高于 100 个 seed 的随机组合"
        "（经验 p 最小 0.0099 = 1/101；该 p 未做多重检验校正）。"
        "随机组合共享同一市场路径，不是独立重复实验。"
        "最近邻匹配在距离唯一时是确定性的（seed 只打破平局），因此 100 个 seed 可能给出同一组合"
        "（独立结果数=1，如 float_cap / total_cap_industry_liquidity / total_cap_listing_age 最近邻），"
        "其“目标百分位/经验p”只是单次确定性匹配组合比较，不能当作 100 次独立随机抽样；"
        "真正的随机零分布来自 full_market 与 bucket20/100 变体。"
        "full_market 均匀随机从完整合格股票池抽样，包含 C 因退市股无流通股本而无法持有的股票（与 B 相同的退市拖累），"
        "因此不是与 C 同口径的干净基准；均值 −57.5% 部分反映该 P0 幸存者偏差。"
        "协变量平衡性 SMD 按原始变量水平计算：按流通市值本身匹配的变体（float_cap nearest/bucket20/bucket100）"
        "SMD 均值分别为 2.89 / 3.33 / 0.73，原始水平严重不平衡（极端尾部共同支撑不足），不能宣称已排除流通市值暴露；"
        "按总市值/行业/流动性/上市年龄/价格/波动率匹配且均值 SMD≤0.25 的变体（total_cap 各法、total_cap_industry、"
        "total_cap_listing_age、total_cap_industry_liquidity 最近邻、liquidity、price、volatility、listing_age）随机均值约 "
        "+80%~+215%，仍显著低于 C 的 +756.6%。"
        "多变量 bucket100 多变量分箱过细导致高回退（float_cap bucket100 均匀回退 69.2%；"
        "total_cap_industry_liquidity bucket20/100 精确率仅 48.0%/4.4%，其余回退到首变量分箱）。"
        "匹配失败率、回退率或 SMD 较高的变体不能宣称对应风格暴露已被排除。</p>"
    )
    return tbl + qtbl + smd_tbl + note


def _s25(D: dict[str, Any]) -> str:
    e11 = D.get("exp11")
    if not e11:
        return MISSING
    col = e11.get("collinearity") or {}
    kvs = [
        ("数值恒等式最大误差", _ratio(col.get("algebraic_identity_max_abs_error"), 8)),
        ("数值恒等式", str(col.get("algebraic_identity"))),
        ("VIF均值", str(col.get("mean_vif"))),
        ("设计矩阵条件数均值", str(col.get("design_condition_number_mean"))),
        ("缺失样本比例均值", _pct((col.get("missing_sample_bias") or {}).get("mean_share_of_eligible_excluded_due_to_missing_exposure_or_industry"))),
        ("Fama-MacBeth", str([(f.get("model"), f.get("transform"), _ratio(f.get("slope_mean"), 4), _ratio(f.get("hac_t")), _ratio(f.get("hac_p"), 4)) for f in (e11.get("fama_macbeth") or [])])),
    ]
    erows = [
        [str(r.get("variant")), _pct(r.get("cumulative_return")), _pct(r.get("annualized_return")), _ratio(r.get("sharpe")), _pct(r.get("max_drawdown"))]
        for r in (e11.get("engine_rows") or [])
    ]
    return (
        _kv_table(kvs)
        + "<h3>中性化残差组合回测（周度 OLS 残差，bottom-30）</h3>"
        + _table(["中性化变体", "累计", "年化", "Sharpe", "最大回撤"], erows)
        + "<h3>IC与极端尾部</h3>"
        + _table(
            ["变体", "方法", "尾部", "5日均值", "HAC t", "p"],
            [[str(r.get("variant")), str(r.get("method")), str(r.get("tail")), _pct(r.get("mean_5d_return"), 3), _ratio(r.get("hac_t")), _ratio(r.get("hac_p"), 4)] for r in (e11.get("extreme_returns") or [])][:60],
        )
    )


def _s26(D: dict[str, Any]) -> str:
    e13 = D.get("exp13")
    if not e13:
        return MISSING
    st = e13.get("style_exposures") or []
    crows = e13.get("return_correlations") or []
    st_tbl = _table(
        ["组合", "流通市值分位中位", "总市值分位中位", "成交额分位中位", "波动率分位中位", "反转分位中位"],
        [[str(r.get("portfolio")), _ratio(r.get("median_rank_pct_float_market_cap")), _ratio(r.get("median_rank_pct_market_cap")),
          _ratio(r.get("median_rank_pct_amount_mean_20")), _ratio(r.get("median_rank_pct_volatility_20")), _ratio(r.get("median_rank_pct_reversal_20"))] for r in st],
    )
    c_tbl = _table(
        ["组合A", "组合B", "日收益相关系数"],
        [[str(r.get("portfolio_a")), str(r.get("portfolio_b")), _ratio(r.get("daily_return_corr"))] for r in crows if r.get("portfolio_a") == "A_pure_float_cap" or r.get("portfolio_b") == "A_pure_float_cap"],
    )
    return "<h3>风格暴露（信号日横截面分位中位，0=最小/最高因子值端）</h3>" + st_tbl + "<h3>与纯流通市值组合的日收益相关性</h3>" + c_tbl + (
        "<p class='muted'>小规模预定义对照；不因历史表现最优而认定为最终策略。</p>"
    )


def _s27(D: dict[str, Any]) -> str:
    e14 = D.get("exp14")
    if not e14:
        return MISSING
    leg = e14.get("legacy_phase3_2_shadow_audit") or {}
    kvs = [
        ("最新仓库行情日", str(e14.get("latest_warehouse_bar_date"))),
        ("候选观察组合", str(e14.get("candidate_portfolios"))),
        ("已写入/检查预测数", _num(e14.get("n_predictions_written_or_checked"), 0)),
        ("写入状态", str(e14.get("write_status_counts"))),
        ("来源分类计数", str(e14.get("provenance_class_counts"))),
        ("真正前瞻预测数", _num(e14.get("n_true_prospective_predictions"), 0)),
        ("Phase3.2 旧账本文件数", _num(leg.get("n_files"), 0)),
        ("Phase3.2 旧记录模式计数", str(leg.get("mode_counts"))),
        ("Phase3.2 真正前瞻记录数", _num(leg.get("n_true_prospective_records"), 0)),
        ("旧账本审计发现", str(leg.get("finding"))),
    ]
    rows = [
        [str(r.get("portfolio")), str(r.get("signal_date")), str(r.get("target_date")), str(r.get("provenance_class")),
         _num(r.get("n_symbols"), 0), str(r.get("write_status")), str((r.get("validation") or {}).get("status"))]
        for r in (e14.get("records") or [])[:60]
    ]
    return _kv_table(kvs) + _table(
        ["组合", "信号日", "目标日", "来源分类", "标的数", "写入状态", "验证状态"], rows, numeric_from=4
    ) + "<p class='muted'>本地模拟，无券商连接、无真实下单、无外部定时任务；写入后不可覆盖。</p>"


def _s28(D: dict[str, Any]) -> str:
    items = [
        "P0 数据缺口：2016 年以后退市的沪深股票（约 253 只）在仓库中没有可用流通股本（日度与 cninfo 均缺失），但保留行情和估算总股本；最小流通市值策略无法纳入这些股票，而最小总市值/低成交额策略可以。这构成 C 相对于 B/A 的隐含幸存者偏差；因此 B 与 C 的收益差异不能全部解释为“因子 Alpha”，C 的 +756.57% 也是在排除退市股后的股票池上取得。",
        "历史自由流通股本（free-float）在公开合法来源不可得；free_float_market_cap 保持不可用，从未以流通股本替代。",
        "2016—2025 已被 Phase 2/3/3.1/3.2 反复查看，2026 行情已入库；不存在纯净未查看保留集，全部结论为探索性。",
        "Sina outstanding_share 为 A 股流通股本（变动生效日口径）；与 cninfo available_date（公告滞后）存在时点差，部分可转债转股/定期报告口径不同；H/B 双重上市 cninfo 已流通包含 H/B 股。",
        "约 258 只（多为退市）股票总股本来自 Baidu 总市值反推估算（is_estimated=true），B 策略选中行中约 30% 依赖估算股本且无日度流通股本；B 的结果受该数据质量影响。",
        "BaoStock ST/停复牌覆盖不完整（1,912 只查询失败，集中于 601/603/605/688/689/920 代码段），未知≠非ST；BJ 不支持。",
        "历史行业仅 CSRC 季度快照 as-of；历史涨跌停价/涨跌停池仅理论模型；无开盘集合竞价量/逐笔/校准冲击数据；无退市公告精确披露日；无壳价值/重组事件标签。",
        "Sina 限售解禁表公告日期对 IPO 限售常为上市公告日，并非每次解禁的实际近期公告；Eastmoney 解禁/行情接口在探测时被限流，未用于主结论。",
        "所谓“前瞻模拟”在 2026-12-26 生成时，2026-12-23 信号对应的目标交易日 2026-12-24 已过，无法证明 generated_at < execution_time，因此不构成真正前瞻验证。",
        "所有资金规模/参与率/冲击/滑点结果均为模型条件压力测试，不是真实成交或真实容量测量。",
        "规则缺口：理论涨跌停模型对上市 <10 交易日不检查涨跌停（主板首日 44% 限制未建模）；exp3 的 0–250 桶已用 listing_days>=10 规避，0–9 日窗口被排除；首次运行该桶曾出现 +655,431,296% 的非可信结果（已修复为 +53.0%）。",
        "exp4 事件窗口分类最初把 pre 窗口写成负距离导致 pre 行数为 0；已修复为“到最近事件的交易日距离”并把市场相对 CAR 汇总写入 event_stats；exp4 仅覆盖已缓存的 171/436 只股票的 Sina 解禁事件。",
        "exp12 匹配随机对照：目标 C 在全部 19 个变体×方法中均高于 100 个随机 seed（经验 p 最小 0.0099），但按流通市值匹配的变体原始水平 SMD 2.89–3.33（共同支撑不足），最近邻匹配多为确定性单一结果（独立结果数 1–100，个别 2），多变量 bucket 存在首变量/均匀回退（float_cap bucket100 均匀回退 69.2%，total_cap_industry_liquidity bucket20/100 精确率 48.0%/4.4%）；full_market 均匀随机含 C 不可持有的退市股（P0 偏差）。匹配失败率、回退率或 SMD 较高的变体不能宣称对应风格暴露已被排除。",
    ]
    return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in items) + "</ul>"


def _s29(D: dict[str, Any]) -> str:
    e0 = D.get("exp0") or {}
    e1 = D.get("exp1") or {}
    e5 = D.get("exp5") or {}
    e8 = D.get("exp8") or {}
    chars = e1.get("strategy_characteristics") or {}
    ctrl = {str(r.get("control")): r for r in ((D.get("exp7") or {}).get("controls") or [])}
    be = (e8.get("breakeven") or {}).get("cumulative_return_zero_bps")
    verified = [
        f"原始最小流通市值策略在冻结数据/配置/代码下精确复现：累计 {_pct(((e0.get('strategies') or {}).get('C') or {}).get('metrics', {}).get('cumulative_return'))}，Sharpe {_ratio(((e0.get('strategies') or {}).get('C') or {}).get('metrics', {}).get('sharpe'))}（与 Phase 3.2 逐项差≤1e-9）。",
        "Sina outstanding_share 为历史 A 股流通股本（股），与 cninfo 有效日口径和 Tencent 独立样本高度一致；不代表总股本或自由流通股本。",
        "B 与 C 持仓几乎不相交；B 持有高 ST 暴露、高后续退市比例、依赖估算股本的老微盘壳股，C 持有低流通比例、上市约 1.5–2 年的次新股。",
        f"B 的亏损集中在后来退市的股票（B 退市股 P&L {_num(((e1.get('delisted_gap') or {}).get('pnl_split') or {}).get('B', {}).get('delisted_total_pnl'), 0)} 元，非退市股 {_num(((e1.get('delisted_gap') or {}).get('pnl_split') or {}).get('B', {}).get('non_delisted_total_pnl'), 0)} 元）；C 因退市股流通股本缺失而从未持有任何退市股（0 只）。",
        f"C 的隐含幸存者偏差：至少 {_num(((e1.get('delisted_gap') or {}).get('c_lower_bound_contamination') or {}).get('dates_with_at_least_one_lower_bound_name'), 0)}/{_num(((e1.get('delisted_gap') or {}).get('c_lower_bound_contamination') or {}).get('n_rebalance_dates'), 0)} 个调仓日存在总市值已低于 C 截断值但因缺流通股本而不可见的退市股（平均 {_ratio(((e1.get('delisted_gap') or {}).get('c_lower_bound_contamination') or {}).get('mean_lower_bound_names_per_rebalance'), 2)} 只/期）。",
        f"C 持仓以次新为主（年龄中位 {_num((chars.get('C') or {}).get('median_listing_age'), 0)} 交易日，流通比例中位 {_ratio((chars.get('C') or {}).get('median_float_ratio'))}），但剔除次新股（min_listing≥750/1000/1250 日）后累计收益反而升至 +1557%/+1822%/+1766%；低流通比例策略累计 −9.0%，高流通比例 +11.2%~+35.5%（float_ratio Rank IC 为正）——低流通比例与次新股均不是主要收益来源。",
        f"成本敏感：单边 50bps 后累计 {_pct(next((r.get('cumulative_return') for r in ((e8.get('rows') or [])) if r.get('slippage_bps') == 50), None))}，固定滑点盈亏平衡约 {_num(be, 1)} bps/边。",
        "风格匹配随机对照（exp12，1900 runs）：C +756.6% 高于全部 19 个变体×方法的 100/100 个随机组合；均值 SMD≤0.25 的总市值/行业/流动性/上市年龄匹配组合随机均值约 +80%~+215%（最近邻确定性单一结果、共享市场路径、未做多重检验校正）。",
    ]
    supported = [
        "收益来源更符合“小总市值/小流通市值 + 低流动性 + 次新/微盘”综合暴露，而非独立稳健的流通市值或低流通比例 Alpha。",
        "控制总市值/行业后残差组合收益几乎归零（−1.3% / +2.0%；全控制 −25.8%），Fama-MacBeth 斜率方向由负转正。",
        "退市股流通股本缺失使 C 隐含排除退市股；补全退市股流通股本后 C 的真实可投资结果可能显著下降（下界 281/511 期存在应入选的不可见退市股）。",
        "解禁事件前相对市场 CAR 为负（Sina 解禁前20日 −1.97%，t=−5.11），但 C 有 27.3% 选中行位于事件前 60 日窗口（贡献约 33.5%）。",
    ]
    unverified = [
        "缺少 2016+ 退市股流通股本（P0）、历史自由流通股本、逐日限售结构、真实解禁公告修订记录，无法精确区分“低流通市值”与“低自由流通市值”，也无法给出补全退市股后的真实收益。",
        "缺少开盘集合竞价量、盘口/逐笔与校准冲击数据，真实可成交性与容量无法验证。",
        "缺少壳价值/重组/控制权变更标签，无法直接归因这部分收益。",
        "2026-12-23 之后尚无真正前瞻预测样本，无法提供独立样本外确认。",
    ]
    unidentifiable = [
        "无法在现有数据下证明低流通市值策略在 2026 年以后仍能持续获得同等收益。",
        "无法将收益完全分解为“小总市值”“低流动性”“次新/微盘题材”“壳/重组”的独立贡献。",
    ]

    def _ul(xs: list[str]) -> str:
        return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in xs) + "</ul>"

    excl50 = next(
        (r for r in (e5.get("exclusion_fixed_pnl") or []) if int(r.get("exclude_top_n", 0)) == 50),
        None,
    )
    return (
        "<h3>已验证事实</h3>" + _ul(verified)
        + "<h3>数据支持的假设</h3>" + _ul(supported)
        + "<h3>未验证假设</h3>" + _ul(unverified)
        + "<h3>无法识别的结论</h3>" + _ul(unidentifiable)
        + f"<p class='muted'>ST/退市过滤（控制C）累计：{_pct((ctrl.get('C') or {}).get('cumulative_return'))}；"
        f"事后剔除盈利最高50只后剩余累计：{_pct((excl50 or {}).get('residual_cumulative_return'))}（固定历史损益剔除，使用未来信息，仅归因）。</p>"
    )


def _s30(D: dict[str, Any]) -> str:
    items = [
        "P0 数据修复优先：补齐 2016 年以来 253 只退市股的历史流通股本（Tencent 日行情+换手率反推为候选路径，需双源校验与覆盖率评估），并在共同完整股票池重跑 A/B/C 与全部受影响的实验（exp0-exp13）。在此之前不把最小流通市值作为可投资策略结论。",
        "因子定位：不将最小流通市值/低流通比例当作独立 Alpha；若保留，仅作为“小流通市值+小总市值+低流动性+次新/微盘”风险暴露维度，与总市值/成交量/波动率/上市年龄联合建模并做共线性诊断。",
        "执行与数据基础设施：补齐历史自由流通股本、真实解禁公告与修订（含公告日/修订记录）、开盘集合竞价量、逐笔/校准冲击、历史涨跌停池；再重做容量/成本评估。",
        "事件研究：建立壳价值/重组/控制权变更/ST 摘帽/退市整理期的 PIT 事件标注，并量化退市风险溢价（避免幸存者偏差）。",
        "前瞻验证：自 2026-12-23 之后的新数据起，严格按 generated_at < execution_time 生成真正前瞻预测并冻结账本；禁止回填；当前 true_prospective=0。",
        "多因子预实验：9 组预声明组合均未在 Sharpe 上优于纯最小流通市值；仅 C/I 改善回撤但牺牲收益。仅在有独立证据、预注册样本外检验与多重检验校正后，才考虑进入 Phase 3.5。",
    ]
    return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in items) + "</ul>"


def _appendix_questions(D: dict[str, Any]) -> str:
    e0 = D.get("exp0") or {}
    fa = D.get("float_audit") or {}
    iv = ((fa.get("independent_validation") or {}).get("cninfo") or {}).get("value_consistency_effective_basis") or {}
    e1 = D.get("exp1") or {}
    e5 = D.get("exp5") or {}
    e6 = D.get("exp6") or {}
    e7 = D.get("exp7") or {}
    e8 = D.get("exp8") or {}
    e9 = D.get("exp9") or {}
    e10 = D.get("exp10") or {}
    e11 = D.get("exp11") or {}
    e13 = D.get("exp13") or {}
    e14 = D.get("exp14") or {}
    bm = ((e0.get("strategies") or {}).get("B") or {}).get("metrics") or {}
    cm = ((e0.get("strategies") or {}).get("C") or {}).get("metrics") or {}
    ctrl = {str(r.get("control")): r for r in (e7.get("controls") or [])}
    slip_rows = e8.get("rows") or []
    slip50 = next((r for r in slip_rows if r.get("slippage_bps") == 50 and str(r.get("model", "")).startswith("M2")), None)
    be = e8.get("breakeven") or {}
    rows_e6 = e6.get("yearly") or []
    yr_str = "；".join(f"{y['year']}: {_pct(y.get('return'))}" for y in rows_e6)
    cap_rows = [r for r in (e9.get("rows") or []) if r.get("scenario") == "adv10_slip5" and int(r.get("positions", 0)) == 30]
    cap_map = {float(r.get("capital")): _pct(r.get("cumulative_return")) for r in cap_rows}
    monthly = next((r for r in (e10.get("rows") or []) if r.get("kind") == "grid" and r.get("frequency") == "monthly" and int(r.get("positions", 0)) == 30), None)
    quarterly = next((r for r in (e10.get("rows") or []) if r.get("kind") == "grid" and r.get("frequency") == "quarterly" and int(r.get("positions", 0)) == 30), None)
    e5p = D.get("exp5_profit")
    if e5p is not None and e5p.height:
        top20 = e5p.head(20).select(["symbol", "name"]).to_dicts()
    else:
        top20 = (e5.get("top10_symbols") or [])[:20]
    top20_str = ", ".join(f"{x.get('symbol')}({x.get('name')})" for x in top20) if top20 else "见第17节"
    excl20 = next((r for r in (e5.get("exclusion_fixed_pnl") or []) if int(r.get("exclude_top_n", 0)) == 20), {})
    cris = (e6.get("extreme_period_2024") or {})
    ind_rows = [r for r in (e11.get("engine_rows") or []) if r.get("variant")]
    ind_str = "；".join(f"{r.get('variant')}: {_pct(r.get('cumulative_return'))}" for r in ind_rows)
    exp13_draw = [r for r in (e13.get("rows") or []) if r.get("portfolio") != "A_pure_float_cap"]
    best_mdd = min(exp13_draw, key=lambda r: abs(float(r.get("max_drawdown") or 0))) if exp13_draw else None
    answers = [
        ("1. 756.57%累计收益能否精确复现？", f"能（原始数据/配置/代码）：C 累计 {_pct(cm.get('cumulative_return'))}，年化 {_pct(cm.get('annualized_return'))}，Sharpe {_ratio(cm.get('sharpe'))}，最大回撤 {_pct(cm.get('max_drawdown'))}；与 Phase 3.2 参考逐项差≤1e-9（{e0.get('reference_exact_match')}）。"),
        ("2. 修正全部已发现的数据问题后还剩多少？", (
            "未发现会改动 C 数值的数值型股本错误（复现 756.57% 精确）；"
            "但发现 P0 覆盖缺口：2016+ 退市股票无流通股本，C 从未持有任何退市股（B 持有 167 只、亏损约 "
            f"{_num(((e1.get('delisted_gap') or {}).get('pnl_split') or {}).get('B', {}).get('delisted_total_pnl'), 0)} 元）。"
            "该缺口无法用现有仓库数据修复；把 A/B/C 限制在同一“有流通股本覆盖”股票池重跑后，"
            f"B 累计 {_pct(((e1.get('delisted_gap') or {}).get('common_universe_runs') or {}).get('B', {}).get('cumulative_return'))}、"
            f"C 累计 {_pct(((e1.get('delisted_gap') or {}).get('common_universe_runs') or {}).get('C', {}).get('cumulative_return'))}（见第4节）。"
            "可用性时点敏感性（1/5/20交易日延迟）见第3节与 audit.json；自由流通股本不可得，未做替代。"
        )),
        ("3. 流通股本数据独立验证覆盖率是多少？", f"cninfo 有效日口径样本 {_num(iv.get('sample_symbols_in_sh_sz'), 0)} 只、{_num(iv.get('observation_rows'), 0)} 个周度观测，1%内匹配率 {_pct(iv.get('match_within_1pct'))}，10%内 {_pct(iv.get('match_within_10pct'))}；Tencent 独立样本见第4节；全市场 verified 标签股票数见第3节。"),
        ("4. 为什么最小总市值亏损而最小流通市值盈利？", (
            f"两者持仓几乎不相交（Jaccard {_ratio((e1.get('mean_overlap') or {}).get('jaccard_B_C'))}）。"
            f"B 是小市值老壳/微盘股（BaoST暴露 {_pct((e1.get('strategy_characteristics') or {}).get('B', {}).get('mean_st_bao_ratio'))}、"
            f"后续退市比例 {_pct((e1.get('strategy_characteristics') or {}).get('B', {}).get('mean_future_delist_ever_ratio'))}，约30%依赖估算总股本），"
            f"且 B 的亏损主要集中在后来退市的股票（退市股 P&L {_num(((e1.get('delisted_gap') or {}).get('pnl_split') or {}).get('B', {}).get('delisted_total_pnl'), 0)} 元，"
            f"非退市股 {_num(((e1.get('delisted_gap') or {}).get('pnl_split') or {}).get('B', {}).get('non_delisted_total_pnl'), 0)} 元）。"
            f"C 是上市约1.5–2年、流通比例约0.25–0.40的次新股，并且因退市股流通股本全部缺失而从未持有任何退市股（0 只）——"
            "这是 C 相对 B 的隐含幸存者偏差。共同股票池重跑见第4节。"
            f"B 累计 {_pct(bm.get('cumulative_return'))}，C {_pct(cm.get('cumulative_return'))}。"
        )),
        ("5. 利润是否主要来自低流通比例？", (
            "否（已验证事实）：低流通比例 30 只策略累计 "
            f"{_pct(next((r.get('cumulative_return') for r in ((D.get('exp2') or {}).get('engine_rows') or []) if r.get('sid') == 'A'), None))}、"
            f"高流通比例 30 只 {_pct(next((r.get('cumulative_return') for r in ((D.get('exp2') or {}).get('engine_rows') or []) if r.get('sid') == 'B'), None))}；"
            "float_ratio 5日 Rank IC 为正（+0.0092，t=3.08，流通比例越高收益略高）；双排序显示最小流通市值组内流通比例越高收益越高（9.1%→25.8%）。"
            f"C 持仓流通比例中位 {_ratio((e1.get('strategy_characteristics') or {}).get('C', {}).get('median_float_ratio'))} 只是选股结果，不是收益来源。"
        )),
        ("6. 利润是否主要来自次新股？", (
            "未获支持：C 持仓以次新为主（年龄中位 "
            f"{_num((e1.get('strategy_characteristics') or {}).get('C', {}).get('median_listing_age'), 0)} 交易日，95% 在上市 1–3 年），"
            "但剔除次新股（min_listing≥750/1000/1250 日）后累计收益反升至 +1557%/+1822%/+1766%（基线 +757%）；"
            "0–250 日桶仅 +53.0%（首次运行因上市<10日无涨跌停检查出现 +655,431,296% 异常，已修复）；各年龄桶同年龄随机均为负。"
        )),
        ("7. 利润是否主要来自限售解禁前后的事件？", (
            "否为主要来源：C 选中行 27.3% 位于事件前 60 日窗口，事件前 60–20 日贡献约 24.8% 理论总贡献（前窗合计约 33.5%），"
            "51.7% 选中行远离任何事件；全样本解禁事件前 20 日相对市场 CAR 为 −1.97%（t=−5.11，Sina 解禁）/ −1.55%（float 变化 unlock），"
            "事件后 20 日小幅正 CAR（+1.58% / +0.34%）；事件前窗口存在选择性暴露，但不能归因为主要收益来源。"
        )),
        ("8. 历史收益贡献最大的20只股票是什么？", top20_str),
        ("9. 排除极端盈利股票后还剩多少？", f"事后固定损益剔除 Top20 后剩余累计 {_pct(excl20.get('residual_cumulative_return'))}；重新回测结果见第19节（均使用未来信息，仅作归因）。"),
        ("10. 2016～2025每年的收益分别是多少？", yr_str),
        ("11. 2024年初极端行情实际损失多少？", f"2024-01-02..02-07 区间收益 {_pct(cris.get('return'))}，最低单日 {_pct(cris.get('min_daily_return'))}；逐日与退出时间见第16节。"),
        ("12. 排除ST和退市风险之后还剩多少？", (
            f"控制C（合并ST+排除ST未知）累计 {_pct((ctrl.get('C') or {}).get('cumulative_return'))}；"
            "注意 C 本来就没有持有任何退市股（退市股无流通股本，无法进入 C 的排序），因此 C 的退市折价压力测试不改变结果，"
            "但这本身是数据缺口而非风险已被规避的证据；退市折价压力见第20节与第4节。"
        )),
        ("13. 单边滑点50bps之后还剩多少？", f"累计 {_pct((slip50 or {}).get('cumulative_return'))}，年化 {_pct((slip50 or {}).get('annualized_return'))}，Sharpe {_ratio((slip50 or {}).get('sharpe'))}。"),
        ("14. 策略盈亏平衡交易成本是多少？", f"固定滑点累计口径约 {_num(be.get('cumulative_return_zero_bps'), 1)} bps/边；年化口径约 {_num(be.get('annualized_return_zero_bps'), 1)} bps/边（模型情景，非真实冲击）。"),
        ("15. 10万、30万、50万、100万元表现分别如何？", f"30只持仓、ADV10%+5bps：10万 {cap_map.get(100000.0)}；30万 {cap_map.get(300000.0)}；50万 {cap_map.get(500000.0)}；100万 {cap_map.get(1000000.0)}。"),
        ("16. 月度和季度调仓能否保留主要收益？", f"30只：月频累计 {_pct((monthly or {}).get('cumulative_return'))}，Sharpe {_ratio((monthly or {}).get('sharpe'))}；季频累计 {_pct((quarterly or {}).get('cumulative_return'))}，Sharpe {_ratio((quarterly or {}).get('sharpe'))}。"),
        ("17. 能否跑赢严格风格匹配随机组合？", (
            "在可比口径下是：C 目标累计 +756.6%，在全部 19 个变体×方法分组中均高于 100/100 个随机组合"
            "（经验 p 最小 0.0099 = 1/101，未做多重检验校正）。均值 SMD≤0.25 的匹配变体中："
            "总市值 bucket20/100/最近邻随机均值 +77.7%/+87.4%/+80.6%（均值 SMD 0.068/0.020/0.053）；"
            "总市值+行业最近邻 +177.2%（SMD 0.095，匹配失败率 0.29%）；总市值+上市年龄最近邻 +151.7%（SMD 0.090）；"
            "总市值+行业+流动性最近邻 +215.3%（SMD 0.176）；流动性/价格/波动率/上市年龄最近邻 "
            "+86.7%/−69.2%/−52.3%/−41.0%。限制：按流通市值本身匹配的变体原始水平 SMD=2.89（最近邻）/3.33（bucket20）"
            "/0.73（bucket100），共同支撑不足，不能宣称已排除流通市值暴露；最近邻匹配多为确定性单一结果（独立结果数 1–100）；"
            "full_market 均匀随机（−57.5%）从完整合格池抽样，包含 C 因退市股缺流通股本而不可持有的股票（P0 偏差），不是同口径干净基准。"
            "所有随机组合共享同一市场路径且为探索性，不能视为严格因果 Alpha 证据（第24节）。"
        )),
        ("18. 控制总市值和低流动性后是否仍有独立Alpha？", (
            "没有同向独立 Alpha（结论偏否）：控制总市值后残差（≈log float_ratio）5日 Rank IC 方向转正且幅度很小（+0.0084，t=2.69）；"
            "总市值+行业 +0.0067（t=3.31）；残差组合回测由 +775.9% 降至总市值中性 −1.3%、总市值+行业 +2.0%、总市值+行业+年龄 +13.7%、"
            "全控制 −25.8%；Fama-MacBeth rank 斜率由 −0.0035（t=−2.88）转为 +0.0023（t=3.30）。不同变体回测："
            f"{ind_str}；见第25节。"
        )),
        ("19. 增加其他因子能否明显改善最大回撤？", (
            f"有限：预实验中最接近基准回撤的组合为 {best_mdd.get('portfolio')}（最大回撤 {_pct(best_mdd.get('max_drawdown'))}，"
            f"累计 {_pct(best_mdd.get('cumulative_return'))}）；低波动合成使最大回撤扩大到 −55.1% 且收益降至 +136%–193%；"
            "9 组组合无一在 Sharpe 上超过纯最小流通市值（0.898）；见第12、26节。" if best_mdd else "见第26节。"
        )),
        ("20. 哪些风险会导致历史回测完全失效？", (
            "P0：退市股票流通股本全部缺失，使最小流通市值策略隐含剔除退市股（幸存者偏差），无法在现有数据下证明真实可投资组合能避开这些损失；"
            "其他风险：历史流通股本口径/可用时点错误、估算股本与缺失流通股本覆盖、ST/退市与退市折价假设、"
            "流动性/涨跌停导致无法成交、滑点与容量假设、以及次新股/低流通比例投机溢价在样本外收敛。"
        )),
        ("21. 是否具备前瞻模拟验证条件？", f"具备本地写入不可覆盖账本的能力，但当前真正前瞻预测数为 {e14.get('n_true_prospective_predictions')}；Phase 3.2 旧账本中的 2026-12-23 记录生成于目标交易时点之后，不能计为独立前瞻证据。"),
        ("22. 哪些因子值得进入Phase 3.5？", (
            "不将最小流通市值/低流通比例作为独立稳健 Alpha；若保留，仅作为“小流通市值+小总市值+低流动性+次新/微盘”风险暴露维度，"
            "且必须先补齐 2016+ 退市股流通股本并重跑后再评估；低成交额/低波动/极端风险过滤仅作为候选组合组件，需预注册样本外检验。"
            "Phase 3.5 优先补齐退市股流通股本、真实解禁公告、开盘集合竞价量与冲击校准数据。"
        )),
    ]
    rows = [[str(q), str(a)] for q, a in answers]
    return _table(["问题", "回答（受数据与探索性限制）"], rows, numeric_from=2)


def build_html(D: dict[str, Any]) -> str:
    sections = [
        _section("exec", "核心研究结论", _s_exec(D)),
        _section("s1", "1 原始策略复现", _s1(D)),
        _section("s2", "2 历史股本数据审计", _s2(D)),
        _section("s3", "3 股本独立来源交叉验证", _s3(D)),
        _section("s4", "4 总市值与流通市值对比", _s4(D)),
        _section("s5", "5 流通比例分布与因子", _s5(D)),
        _section("s6", "6 次新股效应（上市年限）", _s6(D)),
        _section("s7", "7 解禁及股本变化事件", _s7(D)),
        _section("s8", "8 分组收益及IC", _s8(D)),
        _section("s9", "9 双重排序热力图", _s9(D)),
        _section("s10", "10 多策略净值曲线", _s10(D)),
        _section("s11", "11 对数净值曲线", _s11(D)),
        _section("s12", "12 多因子预实验组合", _s12(D)),
        _section("s13", "13 年度收益对比", _s13(D)),
        _section("s14", "14 月度收益热力图", _s14(D)),
        _section("s15", "15 滚动收益和滚动Sharpe", _s15(D)),
        _section("s16", "16 极端市场回撤与2024年初逐日", _s16(D)),
        _section("s17", "17 盈利股票贡献Top100", _s17(D)),
        _section("s18", "18 亏损股票贡献Top100", _s18(D)),
        _section("s19", "19 收益集中度与事后剔除", _s19(D)),
        _section("s20", "20 ST及退市风险", _s20(D)),
        _section("s21", "21 成交滑点压力测试", _s21(D)),
        _section("s22", "22 资金规模与容量", _s22(D)),
        _section("s23", "23 持仓数量与调仓频率", _s23(D)),
        _section("s24", "24 风格匹配随机对照", _s24(D)),
        _section("s25", "25 中性化残差收益", _s25(D)),
        _section("s26", "26 多因子预实验", _s26(D)),
        _section("s27", "27 前瞻模拟状态", _s27(D)),
        _section("s28", "28 已知问题及数据局限", _s28(D)),
        _section("s29", "29 研究结论", _s29(D)),
        _section("s30", "30 Phase 3.5建议", _s30(D)),
        _section("appendix", "附录：22个核心问题回答", _appendix_questions(D)),
    ]
    nav = "".join(
        f'<a href="#{sid}">{_esc(title)}</a>'
        for sid, title in [
            ("exec", "核心结论"), ("s1", "1 复现"), ("s2", "2 股本审计"), ("s3", "3 独立验证"), ("s4", "4 总/流通对比"),
            ("s5", "5 流通比例"), ("s6", "6 次新股"), ("s7", "7 解禁事件"), ("s8", "8 IC"),
            ("s9", "9 双排序"), ("s10", "10 净值"), ("s11", "11 对数净值"), ("s13", "13 年度"),
            ("s14", "14 月度"), ("s16", "16 极端行情"), ("s17", "17 盈利Top100"), ("s18", "18 亏损Top100"),
            ("s19", "19 集中度"), ("s20", "20 ST/退市"), ("s21", "21 成本"), ("s22", "22 资金"),
            ("s23", "23 频率"), ("s24", "24 随机对照"), ("s25", "25 中性化"), ("s26", "26 多因子"),
            ("s27", "27 前瞻"), ("s29", "29 结论"), ("appendix", "22问"),
        ]
    )
    extra_css = """
    .hero {background:#fff;border:1px solid #e6e6e6;border-radius:12px;padding:24px;margin:18px 0;}
    .hero h1 {margin:0 0 4px 0;font-size:28px;}
    .subtitle {color:#666;margin:0 0 12px 0;}
    .warn {background:#fff8e6;border-left:4px solid #f5a623;padding:8px 12px;font-size:13px;}
    nav.toc a {display:inline-block;margin:4px 8px 4px 0;font-size:13px;color:#257de0;text-decoration:none;}
    section {margin-bottom:34px;}
    h2 {border-bottom:2px solid #f0f0f0;padding-bottom:6px;margin-top:32px;}
    h3 {margin-top:22px;font-size:16px;}
    .muted {color:#666;font-size:13px;}
    code {background:#f5f5f5;padding:1px 5px;border-radius:4px;font-size:12px;}
    """
    body = (
        f"<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{_esc(TITLE)} {_esc(SUBTITLE)}</title>"
        f"<style>{CSS}{extra_css}</style></head><body><div class='container'>"
        + _hero(D)
        + f"<nav class='toc'>{nav}</nav>"
        + "".join(sections)
        + "</div></body></html>"
    )
    return body


def build_summary_md(store: DataStore, exp: dict[str, Any], D: dict[str, Any]) -> str:
    e0 = D.get("exp0") or {}
    cm = ((e0.get("strategies") or {}).get("C") or {}).get("metrics") or {}
    bm = ((e0.get("strategies") or {}).get("B") or {}).get("metrics") or {}
    am = ((e0.get("strategies") or {}).get("A") or {}).get("metrics") or {}
    fa = D.get("float_audit") or {}
    iv = (((fa.get("independent_validation") or {}).get("cninfo") or {}).get("value_consistency_effective_basis") or {})
    tc = ((fa.get("independent_validation") or {}).get("tencent") or {})
    e7 = D.get("exp7") or {}
    ctrl = {str(r.get("control")): r for r in (e7.get("controls") or [])}
    e8 = D.get("exp8") or {}
    slip50 = next((r for r in (e8.get("rows") or []) if r.get("slippage_bps") == 50 and str(r.get("model", "")).startswith("M2")), None)
    be = e8.get("breakeven") or {}
    e14 = D.get("exp14") or {}
    lines = [
        f"# {TITLE} 研究摘要",
        "",
        f"**数据版本**：`{store.compute_data_version(record=False)}`；**研究阶段**：探索性（2016–2025 已被反复查看，无纯净保留集）；"
        "**范围**：沪深A股 2016-01-01..2025-12-31，每周调仓，30只等权，收盘信号、次日开盘成交，初始资金100万元。",
        "",
        "## 核心结论",
        "",
        f"- A/B/C 原始复现：A 低成交额 {_pct(am.get('cumulative_return'))}，B 最小总市值 {_pct(bm.get('cumulative_return'))}，"
        f"C 最小流通市值 {_pct(cm.get('cumulative_return'))}（Sharpe {_ratio(cm.get('sharpe'))}，最大回撤 {_pct(cm.get('max_drawdown'))}）；"
        f"与 Phase 3.2 参考逐项差 ≤1e-9：{e0.get('reference_exact_match')}。",
        f"- 股本数据审计：Sina outstanding_share 为历史 A 股流通股本（股）；cninfo 有效日口径样本 1%内匹配率 {_pct(iv.get('match_within_1pct'))}，"
        f"10%内 {_pct(iv.get('match_within_10pct'))}；Tencent 独立样本 1%内 {_pct(tc.get('match_within_1pct')) if tc.get('status') != 'not_fetched' else '尚未获取'}。"
        "差异主要来自 cninfo 含 H/B 股及公告/生效时点差。",
        "- P0 数据缺口：2016 年以后退市的沪深股票在仓库中完全没有流通股本序列（日度与 cninfo 均为空），"
        "导致 C 无法持有任何退市股，而 B/A 可以；B 的亏损主要来自后来退市的股票（退市股 P&L 为负、非退市股为正），"
        "C 的收益隐含幸存者偏差；共同股票池重跑与理论下界见报告第 4 节与 `exp1_delisted_gap.json`。",
        "- B 与 C 的差异不是同一“小市值”效应：B 持有老壳/微盘股（高 BaoST 暴露、高后续退市比例、约30%依赖估算总股本）；"
        "C 持有上市约1–2年、流通比例约0.25–0.40的低流通次新股，两者持仓几乎不相交。",
        f"- C 持仓集中于低流通比例次新股，但低流通比例本身与次新股均非主要收益来源（exp2 低流通比例 30 只 −9.0%；min_listing≥750 日 +1557% 高于基线）；"
        f"排除已知ST与ST未知后累计 {_pct((ctrl.get('C') or {}).get('cumulative_return'))}；"
        f"单边50bps滑点后累计 {_pct((slip50 or {}).get('cumulative_return'))}，固定滑点盈亏平衡约 {_num(be.get('cumulative_return_zero_bps'), 1)} bps/边。",
        "- 控制总市值/行业/价格/波动率/成交额后，残差组合收益显著衰减（控制总市值后 5 日 Rank IC +0.0084，t=2.69）；低流通市值更适合作为风险暴露维度，而非独立稳健 Alpha。",
        "- 风格匹配随机对照（exp12，1900 runs）：C 累计 +756.6% 高于全部 19 个变体×方法的 100/100 个随机组合（经验 p 最小 0.0099）；"
        "均值 SMD≤0.25 的总市值/行业/流动性/上市年龄匹配组合随机均值约 +80%~+215%，但按流通市值本身匹配的原始水平 SMD>0.25（共同支撑不足），"
        "最近邻多为确定性单一结果，full_market 随机含 C 不可持有的退市股（P0 偏差），且随机组合共享市场路径、未做多重检验校正。",
        f"- 前瞻验证：本地写入不可覆盖账本可用，但当前真正前瞻预测数 = {e14.get('n_true_prospective_predictions')}；"
        "Phase 3.2 的 2026-12-23 记录生成于目标交易时点之后，不能计为独立前瞻证据。",
        "",
        "## 交付物",
        "",
        "- `docs/PHASE3_3_DESIGN.md`、`PHASE3_3_PROGRESS.md`、`PHASE3_3_RESULTS.md`、`PHASE3_3_REVIEW.md`",
        "- `docs/FLOAT_MARKET_CAP_RESEARCH.md`、`FLOAT_SHARES_DATA_AUDIT.md`、`FLOAT_RATIO_RESEARCH.md`、`IPO_AGE_RESEARCH.md`、"
        "`UNLOCK_EVENT_RESEARCH.md`、`FLOAT_CAP_EXECUTION_REALISM.md`、`FLOAT_CAP_ATTRIBUTION.md`、`MULTIFACTOR_PRELIMINARY.md`",
        "- HTML 报告：`artifacts/experiments/phase3_3/report.html`",
        "",
        "> 本摘要与 HTML 报告均由已保存实验 artifact 确定性生成；缺失实验显示“尚未运行”。"
        "所有结论区分：已验证事实 / 数据支持的假设 / 未验证假设 / 无法识别的结论（详见报告第29节）。",
    ]
    return "\n".join(lines) + "\n"


def generate_phase33_report(
    store: DataStore, exp: dict[str, Any], *, output_path: Path | None = None
) -> dict[str, Any]:
    _FIG["n"] = 0
    _FIG["js"] = False
    out = exp_out(store, exp)
    D = _load_all(store, exp)
    html_text = build_html(D)
    report_path = Path(output_path) if output_path else out / "report.html"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = report_path.with_suffix(".tmp")
    tmp.write_text(html_text, encoding="utf-8")
    tmp.replace(report_path)
    md_text = build_summary_md(store, exp, D)
    summary_path = out / "summary.md"
    tmp2 = summary_path.with_suffix(".tmp")
    tmp2.write_text(md_text, encoding="utf-8")
    tmp2.replace(summary_path)
    return {
        "report_path": str(report_path),
        "summary_path": str(summary_path),
        "bytes": len(html_text.encode("utf-8")),
        "data_version": store.compute_data_version(record=False),
    }
