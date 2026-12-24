"""Standalone Chinese Plotly HTML research report for portfolio backtests.

Built only from saved artifacts (``metrics.json``, ``nav.parquet``,
``trades.parquet``, ``orders.parquet``, ``positions.parquet``,
``corporate_actions.parquet``, ``rejected_orders.parquet``,
``metadata.json``) so ``quantlab report generate --run-id`` reproduces
byte-identical HTML without re-running the backtest.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
import polars as pl
from plotly.subplots import make_subplots

from quantlab.errors import QuantlabError
from quantlab.storage.store import DataStore

SERIES_1 = "#257de0"  # 策略
SERIES_2 = "#f47230"  # 等权基准
SERIES_3 = "#00b894"  # 指数基准
SERIES_CASH = "#7f8c8d"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e6e6e6"
MONTHS_CN = ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"]


def _esc(value: Any) -> str:
    return html.escape(str(value))


def _pct(x: Any, digits: int = 2) -> str:
    if x is None:
        return "-"
    return f"{float(x) * 100:.{digits}f}%"


def _num(x: Any, digits: int = 2) -> str:
    if x is None:
        return "-"
    return f"{float(x):,.{digits}f}"


def _ratio(x: Any, digits: int = 3) -> str:
    if x is None:
        return "-"
    return f"{float(x):.{digits}f}"


def _base_layout(fig: go.Figure, height: int, title: str) -> None:
    fig.update_layout(
        title={"text": title, "x": 0, "font": {"size": 16, "color": TEXT_PRIMARY}},
        height=height,
        template="plotly_white",
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font={"color": TEXT_PRIMARY, "size": 12, "family": "PingFang SC, Microsoft YaHei, Arial, sans-serif"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        margin={"l": 64, "r": 24, "t": 88, "b": 48},
        hovermode="x unified",
    )
    fig.update_xaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})
    fig.update_yaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})


def _table(headers: list[str], rows: list[list[str]], *, numeric_from: int = 1) -> str:
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = []
    for r in rows:
        cells = []
        for i, cell in enumerate(r):
            cls = ' class="num"' if i >= numeric_from else ""
            cells.append(f"<td{cls}>{_esc(cell)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<div class="table-wrap"><table><thead><tr>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )


def _nav_drawdown_chart(daily: pl.DataFrame, initial: float, index_label: str) -> go.Figure:
    dates = daily["date"].to_list()
    nav = [float(v) for v in daily["nav"].to_list()]
    ew = [float(v) for v in daily["benchmark_ew_nav"].to_list()]
    dd = [float(v) for v in daily["drawdown"].to_list()]
    ew_dd = [float(v) for v in daily["benchmark_ew_drawdown"].to_list()]
    idx_nav_raw = (
        daily["benchmark_index_nav"].to_list()
        if "benchmark_index_nav" in daily.columns
        else [None] * len(dates)
    )
    idx_dd_raw = (
        daily["benchmark_index_drawdown"].to_list()
        if "benchmark_index_drawdown" in daily.columns
        else [None] * len(dates)
    )
    has_index = any(v is not None for v in idx_nav_raw)
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.64, 0.36],
        vertical_spacing=0.09,
        subplot_titles=("累计净值（初始 = 1.0）", "回撤"),
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=[v / initial for v in nav],
            name="策略（扣除成本）",
            line={"color": SERIES_1, "width": 2},
            hovertemplate="%{x|%Y-%m-%d}<br>策略净值 %{y:.4f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=[v / initial for v in ew],
            name="等权全市场（毛收益）",
            line={"color": SERIES_2, "width": 1.7},
            hovertemplate="%{x|%Y-%m-%d}<br>等权 %{y:.4f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    if has_index:
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=[None if v is None else float(v) / initial for v in idx_nav_raw],
                name=f"{index_label} 价格指数（毛收益）",
                line={"color": SERIES_3, "width": 1.7},
                hovertemplate="%{x|%Y-%m-%d}<br>指数 %{y:.4f}<extra></extra>",
            ),
            row=1,
            col=1,
        )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=dd,
            name="策略回撤",
            line={"color": SERIES_1, "width": 1.5},
            fill="tozeroy",
            fillcolor="rgba(37,125,224,0.15)",
            hovertemplate="%{x|%Y-%m-%d}<br>策略回撤 %{y:.2%}<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=ew_dd,
            name="等权回撤",
            line={"color": SERIES_2, "width": 1.4},
            hovertemplate="%{x|%Y-%m-%d}<br>等权回撤 %{y:.2%}<extra></extra>",
        ),
        row=2,
        col=1,
    )
    if has_index:
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=[None if v is None else float(v) for v in idx_dd_raw],
                name=f"{index_label} 回撤",
                line={"color": SERIES_3, "width": 1.3, "dash": "dot"},
                hovertemplate="%{x|%Y-%m-%d}<br>指数回撤 %{y:.2%}<extra></extra>",
            ),
            row=2,
            col=1,
        )
    fig.update_yaxes(title_text="净值", row=1, col=1)
    fig.update_yaxes(tickformat=".0%", title_text="回撤", row=2, col=1)
    _base_layout(fig, 640, "策略、等权基准与宽基指数净值及回撤")
    return fig


def _excess_chart(daily: pl.DataFrame, initial: float, index_label: str) -> go.Figure:
    dates = daily["date"].to_list()
    strat = [float(v) / initial - 1.0 for v in daily["nav"].to_list()]
    ew = [float(v) / initial - 1.0 for v in daily["benchmark_ew_nav"].to_list()]
    has_index = "benchmark_index_nav" in daily.columns and any(
        v is not None for v in daily["benchmark_index_nav"].to_list()
    )
    idx_raw = daily["benchmark_index_nav"].to_list() if has_index else [None] * len(dates)
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=[a - b for a, b in zip(strat, ew, strict=True)],
            name="策略 - 等权（累计收益差）",
            line={"color": SERIES_2, "width": 1.8},
            hovertemplate="%{x|%Y-%m-%d}<br>超额 %{y:.2%}<extra></extra>",
        )
    )
    if has_index:
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=[
                    a - (float(b) / initial - 1.0) if b is not None else None
                    for a, b in zip(strat, idx_raw, strict=True)
                ],
                name=f"策略 - {index_label}（累计收益差）",
                line={"color": SERIES_3, "width": 1.8},
                hovertemplate="%{x|%Y-%m-%d}<br>超额 %{y:.2%}<extra></extra>",
            )
        )
    fig.add_hline(y=0, line_color=GRID, line_width=1)
    fig.update_yaxes(title_text="累计超额收益", tickformat=".0%")
    _base_layout(fig, 360, "累计超额收益曲线")
    return fig


def _yearly_chart(yearly: dict[str, dict[str, Any]], index_label: str) -> go.Figure | None:
    strat = yearly.get("strategy", {})
    years = sorted(strat)
    if not years:
        return None
    ew = yearly.get("equal_weight", {})
    idx = yearly.get("index", {})
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=years,
            y=[None if strat[y] is None else float(strat[y]) * 100 for y in years],
            name="策略",
            marker_color=SERIES_1,
            hovertemplate="%{x}<br>策略 %{y:.2f}%<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=years,
            y=[None if ew.get(y) is None else float(ew[y]) * 100 for y in years],
            name="等权全市场",
            marker_color=SERIES_2,
            hovertemplate="%{x}<br>等权 %{y:.2f}%<extra></extra>",
        )
    )
    if any(idx.get(y) is not None for y in years):
        fig.add_trace(
            go.Bar(
                x=years,
                y=[None if idx.get(y) is None else float(idx[y]) * 100 for y in years],
                name=f"{index_label} 价格指数",
                marker_color=SERIES_3,
                hovertemplate="%{x}<br>指数 %{y:.2f}%<extra></extra>",
            )
        )
    fig.update_layout(barmode="group")
    fig.update_yaxes(title_text="收益 %", ticksuffix="%")
    _base_layout(fig, 360, "年度收益")
    return fig


def _monthly_heatmap(monthly: dict[str, Any]) -> go.Figure | None:
    if not monthly:
        return None
    years = sorted({k[:4] for k in monthly})
    z: list[list[float | None]] = []
    text: list[list[str]] = []
    for y in years:
        row_z: list[float | None] = []
        row_t: list[str] = []
        for m in range(1, 13):
            v = monthly.get(f"{y}-{m:02d}")
            if v is None:
                row_z.append(None)
                row_t.append("")
            else:
                row_z.append(float(v) * 100)
                row_t.append(f"{float(v) * 100:.2f}%")
        z.append(row_z)
        text.append(row_t)
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=MONTHS_CN,
            y=years,
            text=text,
            texttemplate="%{text}",
            colorscale=[[0.0, "#1f8a4c"], [0.5, "#ffffff"], [1.0, "#c0392b"]],
            zmid=0.0,
            colorbar={"title": "收益 %", "ticksuffix": "%"},
            hovertemplate="%{y} %{x}<br>%{text}<extra></extra>",
        )
    )
    fig.update_yaxes(autorange="reversed")
    _base_layout(fig, max(300, 46 * len(years) + 130), "月度收益热力图（策略）")
    return fig


def _rolling_chart(daily: pl.DataFrame) -> go.Figure:
    dates = daily["date"].to_list()
    navs = [float(v) for v in daily["nav"].to_list()]
    rets: list[float | None] = []
    prev = None
    for v in navs:
        if prev is None:
            rets.append(None)
        else:
            rets.append(v / prev - 1.0 if prev else 0.0)
        prev = v
    window = min(60, max(2, len(navs) - 1))
    roll_sharpe: list[float | None] = []
    roll_vol: list[float | None] = []
    for i in range(len(rets)):
        if i < window:
            roll_sharpe.append(None)
            roll_vol.append(None)
            continue
        vals = [r for r in rets[i - window + 1 : i + 1] if r is not None]
        n = len(vals)
        if n < 2:
            roll_sharpe.append(None)
            roll_vol.append(None)
            continue
        mean = sum(vals) / n
        var = sum((r - mean) ** 2 for r in vals) / (n - 1)
        std = math.sqrt(var)
        roll_vol.append(std * math.sqrt(252))
        roll_sharpe.append(mean * 252 / (std * math.sqrt(252)) if std > 0 else 0.0)
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.5, 0.5],
        vertical_spacing=0.12,
        subplot_titles=(f"滚动 Sharpe（{window} 交易日）", f"滚动年化波动率（{window} 交易日）"),
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=roll_sharpe,
            name="滚动 Sharpe",
            line={"color": SERIES_1, "width": 1.6},
            hovertemplate="%{x|%Y-%m-%d}<br>Sharpe %{y:.3f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=[None if v is None else v * 100 for v in roll_vol],
            name="滚动年化波动率",
            line={"color": SERIES_2, "width": 1.6},
            hovertemplate="%{x|%Y-%m-%d}<br>波动率 %{y:.2f}%<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_yaxes(title_text="Sharpe", row=1, col=1)
    fig.update_yaxes(title_text="年化波动率 %", ticksuffix="%", row=2, col=1)
    _base_layout(fig, 540, "滚动风险指标（60 交易日窗口）")
    return fig


def _exposure_chart(daily: pl.DataFrame) -> go.Figure:
    dates = daily["date"].to_list()
    pos_w = [float(v) * 100.0 for v in daily["position_weight"].to_list()]
    cash_w = [float(v) * 100.0 for v in daily["cash_weight"].to_list()]
    n_pos = [int(v) for v in daily["n_positions"].to_list()]
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.58, 0.42],
        vertical_spacing=0.11,
        subplot_titles=("持仓权重与现金权重（占净值 %）", "每日持仓数量"),
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=pos_w,
            name="持仓权重",
            line={"color": SERIES_1, "width": 1.6},
            fill="tozeroy",
            fillcolor="rgba(37,125,224,0.15)",
            hovertemplate="%{x|%Y-%m-%d}<br>持仓 %{y:.1f}%<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=cash_w,
            name="现金+应收分红权重",
            line={"color": SERIES_CASH, "width": 1.4, "dash": "dot"},
            hovertemplate="%{x|%Y-%m-%d}<br>现金 %{y:.1f}%<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=n_pos,
            name="持仓数量",
            line={"color": SERIES_1, "width": 1.4},
            hovertemplate="%{x|%Y-%m-%d}<br>%{y} 只<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_yaxes(title_text="权重 %", range=[0, 105], row=1, col=1)
    fig.update_yaxes(title_text="数量", row=2, col=1)
    _base_layout(fig, 560, "持仓暴露与分散度")
    return fig


def _turnover_cost_chart(
    daily: pl.DataFrame, trades: pl.DataFrame, metrics: dict[str, Any]
) -> go.Figure:
    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("年度换手率（成交额 / 平均净值）", "交易成本构成（CNY）"),
        horizontal_spacing=0.14,
    )
    years: list[str] = []
    turnovers: list[float] = []
    if trades.height and "date" in trades.columns:
        q = (
            trades.with_columns(pl.col("date").dt.year().alias("year"))
            .group_by("year")
            .agg(pl.col("notional").sum().alias("notional"))
            .sort("year")
        )
        nav_by_year = (
            daily.with_columns(pl.col("date").dt.year().alias("year"))
            .group_by("year")
            .agg(pl.col("nav").mean().alias("avg_nav"))
            .sort("year")
        )
        joined = q.join(nav_by_year, on="year", how="left")
        for r in joined.to_dicts():
            years.append(str(int(r["year"])))
            turnovers.append(
                float(r["notional"]) / float(r["avg_nav"]) if r["avg_nav"] else 0.0
            )
    fig.add_trace(
        go.Bar(
            x=years,
            y=turnovers,
            name="年度换手率",
            marker_color=SERIES_1,
            hovertemplate="%{x}<br>换手率 %{y:.2f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    cost_labels = ["佣金", "印花税", "过户费", "滑点成本"]
    cost_vals = [
        float(metrics.get("total_commission") or 0.0),
        float(metrics.get("total_stamp_duty") or 0.0),
        float(metrics.get("total_transfer_fee") or 0.0),
        float(metrics.get("total_slippage_cost") or 0.0),
    ]
    fig.add_trace(
        go.Bar(
            x=cost_labels,
            y=cost_vals,
            name="成本金额",
            marker_color=SERIES_2,
            hovertemplate="%{x}<br>%{y:,.2f} CNY<extra></extra>",
        ),
        row=1,
        col=2,
    )
    fig.update_yaxes(title_text="换手率", row=1, col=1)
    fig.update_yaxes(title_text="CNY", row=1, col=2)
    _base_layout(fig, 380, "换手率与交易成本分布")
    return fig


def _rejection_chart(rejected: pl.DataFrame) -> go.Figure | None:
    if rejected is None or rejected.height == 0:
        return None
    grouped = (
        rejected.group_by("reason").len().sort("len", descending=True)
    )
    reasons = [str(r["reason"]) for r in grouped.to_dicts()]
    counts = [int(r["len"]) for r in grouped.to_dicts()]
    fig = go.Figure(
        go.Bar(
            x=reasons,
            y=counts,
            marker_color="#c0392b",
            hovertemplate="%{x}<br>订单数 %{y}<extra></extra>",
            name="被拒订单",
        )
    )
    fig.update_yaxes(title_text="订单数量")
    _base_layout(fig, 320, "订单拒绝原因分布")
    return fig


def build_portfolio_report_html(
    payload: dict[str, Any],
    daily: pl.DataFrame,
    trades: pl.DataFrame,
    orders: pl.DataFrame,
    rejected_orders: pl.DataFrame,
    positions: pl.DataFrame,
    corporate_actions: pl.DataFrame,
    metadata: dict[str, Any] | None = None,
) -> str:
    metadata = metadata or {}
    config = payload["config"]
    m = payload["metrics"]
    bms = payload.get("benchmark_metrics", {})
    ew = bms.get("equal_weight") or {}
    idx = bms.get("index")
    comp = payload.get("comparison", {})
    yearly = payload.get("yearly_returns", {})
    monthly = payload.get("monthly_returns", {})
    sample_metrics = payload.get("sample_metrics", {})
    info = payload.get("info", {})
    notes = payload.get("notes", [])
    sources = payload.get("data_sources", [])
    initial = float(config["initial_capital"])
    index_label = config.get("benchmark_index") or "指数"

    chart_nav = _nav_drawdown_chart(daily, initial, index_label).to_html(
        full_html=False,
        include_plotlyjs=True,
        div_id="pf-nav-chart",
        config={"displaylogo": False, "responsive": True},
    )
    chart_excess = _excess_chart(daily, initial, index_label).to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id="pf-excess-chart",
        config={"displaylogo": False, "responsive": True},
    )
    chart_exp = _exposure_chart(daily).to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id="pf-exposure-chart",
        config={"displaylogo": False, "responsive": True},
    )
    chart_roll = _rolling_chart(daily).to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id="pf-rolling-chart",
        config={"displaylogo": False, "responsive": True},
    )
    chart_tc = _turnover_cost_chart(daily, trades, m).to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id="pf-turnover-cost-chart",
        config={"displaylogo": False, "responsive": True},
    )
    fig_year = _yearly_chart(yearly, index_label)
    chart_year = (
        fig_year.to_html(
            full_html=False,
            include_plotlyjs=False,
            div_id="pf-yearly-chart",
            config={"displaylogo": False, "responsive": True},
        )
        if fig_year is not None
        else ""
    )
    fig_month = _monthly_heatmap(monthly.get("strategy", {}))
    chart_month = (
        fig_month.to_html(
            full_html=False,
            include_plotlyjs=False,
            div_id="pf-monthly-chart",
            config={"displaylogo": False, "responsive": True},
        )
        if fig_month is not None
        else ""
    )
    fig_rej = _rejection_chart(rejected_orders)
    chart_rej = (
        fig_rej.to_html(
            full_html=False,
            include_plotlyjs=False,
            div_id="pf-rejection-chart",
            config={"displaylogo": False, "responsive": True},
        )
        if fig_rej is not None
        else ""
    )

    metric_specs: list[tuple[str, str, Any]] = [
        ("期末净值 (CNY)", "final_nav", lambda v: _num(v)),
        ("累计收益率", "cumulative_return", lambda v: _pct(v)),
        ("年化收益率", "annualized_return", lambda v: _pct(v)),
        ("年化波动率", "annualized_volatility", lambda v: _pct(v)),
        ("Sharpe 比率", "sharpe", lambda v: _ratio(v)),
        ("Sortino 比率", "sortino", lambda v: _ratio(v)),
        ("Calmar 比率", "calmar", lambda v: _ratio(v)),
        ("最大回撤", "max_drawdown", lambda v: _pct(v)),
        ("最大回撤持续（交易日）", "max_drawdown_duration_days", lambda v: "-" if v is None else str(int(v))),
        ("最大回撤修复（交易日）", "max_drawdown_recovery_days", lambda v: "-" if v is None else str(int(v))),
        ("日胜率", "daily_win_rate", lambda v: _pct(v)),
        ("月胜率", "monthly_win_rate", lambda v: _pct(v)),
        ("持仓天数占比", "exposure", lambda v: _pct(v)),
        ("换手率（总成交额/平均净值）", "turnover", lambda v: _ratio(v)),
        ("年化换手率", "turnover_annualized", lambda v: _ratio(v)),
        ("交易次数", "trade_count", lambda v: "-" if v is None else str(int(v))),
        ("平均持仓周期（自然日）", "avg_holding_period_days", lambda v: _ratio(v, 1)),
        ("交易成功率（FIFO 卖出匹配）", "trade_success_rate", lambda v: _pct(v)),
        ("订单拒绝率", "order_rejection_rate", lambda v: _pct(v)),
        ("总佣金 (CNY)", "total_commission", lambda v: _num(v)),
        ("总印花税 (CNY)", "total_stamp_duty", lambda v: _num(v)),
        ("总过户费 (CNY)", "total_transfer_fee", lambda v: _num(v)),
        ("总滑点成本 (CNY)", "total_slippage_cost", lambda v: _num(v)),
        ("总交易成本 (CNY)", "total_costs", lambda v: _num(v)),
        ("总成本 / 平均净值", "total_cost_ratio_of_avg_nav", lambda v: _pct(v, 3)),
        ("总成本 / 总成交额", "total_cost_ratio_of_traded_notional", lambda v: _pct(v, 3)),
        ("现金分红收入 (CNY)", "dividends_received", lambda v: _num(v)),
    ]
    metric_rows = [
        [
            label,
            fn(m.get(key)),
            fn(ew.get(key)),
            fn(idx.get(key)) if idx else "-",
        ]
        for label, key, fn in metric_specs
    ]
    metrics_table = _table(
        [
            "指标",
            "策略（扣除成本）",
            "等权全市场（毛收益）",
            f"{index_label} 价格指数（毛收益）",
        ],
        metric_rows,
    )

    relative_rows: list[list[str]] = []
    for _name, bench_label, cblock in (
        ("equal_weight", "等权全市场", comp.get("equal_weight")),
        ("index", f"{index_label} 价格指数", comp.get("index")),
    ):
        if not cblock:
            continue
        rel = cblock.get("relative") or {}
        relative_rows.append(
            [
                bench_label,
                _pct(cblock.get("cumulative_return_excess")),
                _pct(cblock.get("annualized_return_excess")),
                _pct(rel.get("annualized_excess_return")),
                _pct(rel.get("tracking_error")),
                _ratio(rel.get("information_ratio")),
                _ratio(rel.get("beta")),
                _pct(rel.get("alpha")),
            ]
        )
    relative_table = (
        _table(
            [
                "对比基准",
                "累计超额",
                "年化超额差",
                "年化超额收益",
                "跟踪误差",
                "信息比率",
                "Beta",
                "Alpha",
            ],
            relative_rows,
        )
        if relative_rows
        else '<p class="muted">无基准对比数据。</p>'
    )

    sample_rows: list[list[str]] = []
    for key, label in (("in_sample", "样本内"), ("out_of_sample", "样本外")):
        block = sample_metrics.get(key)
        if not block:
            continue
        s = block.get("strategy") or {}
        e = block.get("equal_weight") or {}
        i = block.get("index") or {}
        w = block.get("window") or {}
        rel_idx = block.get("relative_index") or {}
        sample_rows.append(
            [
                label,
                f"{w.get('start')}..{w.get('end')}",
                str(w.get("trading_days")),
                _pct(s.get("cumulative_return")),
                _pct(s.get("annualized_return")),
                _pct(s.get("annualized_volatility")),
                _ratio(s.get("sharpe")),
                _pct(s.get("max_drawdown")),
                _pct(e.get("cumulative_return")),
                _pct(i.get("cumulative_return")) if i else "-",
                _ratio(rel_idx.get("information_ratio")),
            ]
        )
    sample_table = (
        _table(
            [
                "区间",
                "日期范围",
                "交易日数",
                "策略累计收益",
                "策略年化收益",
                "策略年化波动",
                "Sharpe",
                "最大回撤",
                "等权累计收益",
                "指数累计收益",
                "信息比率(vs指数)",
            ],
            sample_rows,
        )
        if sample_rows
        else '<p class="muted">未配置样本内/样本外区间。</p>'
    )

    year_rows = []
    for y in sorted(yearly.get("strategy", {})):
        year_rows.append(
            [
                y,
                _pct(yearly.get("strategy", {}).get(y)),
                _pct(yearly.get("equal_weight", {}).get(y)),
                _pct(yearly.get("index", {}).get(y)),
            ]
        )
    yearly_table = (
        _table(
            ["年份", "策略", "等权全市场", f"{index_label} 价格指数"],
            year_rows,
        )
        if year_rows
        else '<p class="muted">无年度收益数据。</p>'
    )

    cost_rows = [
        ["佣金 (CNY)", _num(m.get("total_commission"))],
        ["印花税（卖出侧，CNY）", _num(m.get("total_stamp_duty"))],
        ["过户费 (CNY)", _num(m.get("total_transfer_fee"))],
        ["滑点成本 (CNY)", _num(m.get("total_slippage_cost"))],
        ["总费用 = 佣金+印花税+过户费 (CNY)", _num(m.get("total_fees"))],
        ["总交易成本 (CNY)", _num(m.get("total_costs"))],
        ["总成交额 (CNY)", _num(m.get("total_traded_notional"))],
        ["总成本 / 平均净值", _pct(m.get("total_cost_ratio_of_avg_nav"), 3)],
        ["总成本 / 总成交额", _pct(m.get("total_cost_ratio_of_traded_notional"), 3)],
        ["现金分红收入，净额 (CNY)", _num(m.get("dividends_received"))],
        ["平均持仓数量 / 最大持仓数量", f"{_ratio(m.get('avg_position_count'), 2)} / {int(m.get('max_positions', 0) or 0)}"],
        ["平均持仓权重 / 平均现金权重", f"{_pct(m.get('avg_position_weight'))} / {_pct(m.get('avg_cash_weight'))}"],
        ["订单数 / 成交笔数 / 拒绝订单数", f"{int(m.get('order_count', 0) or 0)} / {int(m.get('trade_count', 0) or 0)} / {int(m.get('rejected_order_count', 0) or 0)}"],
    ]
    cost_table = _table(["成本与暴露项目", "数值"], cost_rows)

    rejection_rows = []
    for r in (m.get("rejected_orders_by_reason") or {}).items():
        rejection_rows.append([str(r[0]), str(r[1])])
    rejection_table = (
        _table(["拒绝原因", "订单数"], rejection_rows)
        if rejection_rows
        else '<p class="muted">无被拒绝订单。</p>'
    )

    trade_summary_rows: list[list[str]] = []
    if trades.height:
        grouped = (
            trades.with_columns(pl.col("date").dt.year().alias("year"))
            .group_by("year")
            .agg(
                pl.len().alias("n"),
                (pl.col("side") == "BUY").sum().alias("buys"),
                (pl.col("side") == "SELL").sum().alias("sells"),
                pl.col("notional").sum().alias("notional"),
                pl.col("commission").sum().alias("commission"),
                pl.col("stamp_duty").sum().alias("stamp"),
                pl.col("transfer_fee").sum().alias("transfer"),
                pl.col("slippage_cost").sum().alias("slip"),
            )
            .sort("year")
        )
        for r in grouped.to_dicts():
            trade_summary_rows.append(
                [
                    str(int(r["year"])),
                    str(int(r["n"])),
                    str(int(r["buys"])),
                    str(int(r["sells"])),
                    _num(r["notional"]),
                    _num(r["commission"]),
                    _num(r["stamp"]),
                    _num(r["transfer"]),
                    _num(r["slip"]),
                ]
            )
    trade_summary_table = (
        _table(
            [
                "年份",
                "成交笔数",
                "买入",
                "卖出",
                "成交额 CNY",
                "佣金 CNY",
                "印花税 CNY",
                "过户费 CNY",
                "滑点 CNY",
            ],
            trade_summary_rows,
        )
        if trade_summary_rows
        else '<p class="muted">区间内没有成交。</p>'
    )

    recent_rows: list[list[str]] = []
    if trades.height:
        for r in trades.sort(["date", "symbol", "side"]).tail(100).to_dicts():
            recent_rows.append(
                [
                    str(r["date"]),
                    str(r["signal_date"]) if r["signal_date"] is not None else "-",
                    str(r["symbol"]),
                    str(r["side"]),
                    f"{int(r['shares']):,}",
                    _num(r["open_price"], 3),
                    _num(r["exec_price"], 3),
                    _num(r["notional"]),
                    _num(r["commission"]),
                    _num(r["stamp_duty"]),
                    _num(r["transfer_fee"]),
                    _num(r["slippage_cost"]),
                    str(r["reason"]),
                ]
            )
    recent_trades_table = (
        _table(
            [
                "成交日",
                "信号日",
                "代码",
                "方向",
                "股数",
                "开盘价",
                "成交价",
                "成交额",
                "佣金",
                "印花税",
                "过户费",
                "滑点",
                "原因",
            ],
            recent_rows,
        )
        if recent_rows
        else '<p class="muted">区间内没有成交。</p>'
    )

    pos_rows: list[list[str]] = []
    if positions.height:
        last_date = positions["date"].max()
        last = positions.filter(pl.col("date") == last_date).sort("market_value", descending=True)
        for r in last.to_dicts():
            pos_rows.append(
                [
                    str(r["symbol"]),
                    f"{int(r['shares']):,}",
                    f"{int(r.get('sellable', 0)):,}",
                    _num(r["close"], 3),
                    _num(r.get("mark_price", r["close"]), 3),
                    _num(r["market_value"]),
                    _num(r.get("cost_basis")),
                    _num(r.get("unrealized_pnl")),
                    _pct(r["weight"]),
                    _pct(r.get("target_weight", 0.0)),
                    "是" if r.get("delisted_frozen") else "否",
                ]
            )
    positions_table = (
        _table(
            [
                "代码",
                "持股",
                "可卖",
                "收盘价",
                "估值价",
                "市值 CNY",
                "成本 CNY",
                "未实现盈亏 CNY",
                "权重",
                "目标权重",
                "退市冻结",
            ],
            pos_rows,
        )
        if pos_rows
        else '<p class="muted">无持仓明细（可能未启用每日持仓保存）。</p>'
    )

    ca_rows: list[list[str]] = []
    if corporate_actions.height:
        cg = (
            corporate_actions.group_by(["portfolio", "event_type"])
            .agg(
                pl.len().alias("n"),
                pl.col("gross_cash").sum().alias("gross"),
                pl.col("tax").sum().alias("tax"),
                pl.col("net_cash").sum().alias("net"),
                pl.col("shares_added").sum().alias("shares_added"),
            )
            .sort(["portfolio", "event_type"])
        )
        for r in cg.to_dicts():
            ca_rows.append(
                [
                    str(r["portfolio"]),
                    str(r["event_type"]),
                    str(int(r["n"])),
                    _num(r["gross"]),
                    _num(r["tax"]),
                    _num(r["net"]),
                    _num(r["shares_added"], 2),
                ]
            )
    ca_table = (
        _table(
            ["组合", "事件类型", "次数", "分红总额 CNY", "税 CNY", "净额 CNY", "送转股数"],
            ca_rows,
        )
        if ca_rows
        else '<p class="muted">区间内没有适用于持仓的公司行为。</p>'
    )

    config_rows = [
        ["策略", f"{config['strategy']}（因子：{config.get('factor') or '无'}）"],
        ["策略版本", info.get("strategy_version")],
        ["因子版本", info.get("factor_version")],
        ["信号 / 执行", "T 日收盘后计算信号（仅使用 ≤T 数据），T+1 交易日开盘尝试成交；最后一日信号不成交"],
        ["调仓频率", f"{config['rebalance']}"
         + (f"（每 {config.get('rebalance_every_n')} 个交易日）" if config["rebalance"] == "every_n" else "")],
        [
            "组合参数",
            f"window/lookback={config['lookback_days']} 个有效行情观测；top_n={config['top_n']}；"
            f"min_positions={config.get('min_positions', 0)}；max_positions={config.get('max_positions', 0)}；"
            f"weighting={config.get('weighting', 'equal')}；max_weight={config['max_weight']}；"
            f"cash_buffer={config['cash_buffer']}",
        ],
        ["区间", f"{config['start_date']}..{config['end_date']}（{info.get('window_trading_days', '-')} 个交易日）"],
        ["初始资金", f"CNY {_num(initial)}"],
        ["股票池模式", f"{config.get('universe_mode')}（{payload.get('research_label')}）"],
        [
            "股票池过滤",
            f"markets={config.get('markets')}; min_listing_days={config.get('min_listing_days')}; "
            f"exclude_st={config.get('exclude_st')}; exclude_suspended={config.get('exclude_suspended')}; "
            f"exclude_zero_volume={config.get('exclude_zero_volume')}; min_price={config.get('min_price')}; "
            f"min_avg_amount_20={config.get('min_avg_amount_20')}; custom_symbols={len(config.get('universe_symbols') or [])}",
        ],
        ["T+1", "启用" if config.get("t_plus_one") else "关闭"],
        ["涨跌停模型", f"{config.get('limit_price_model')}（enforce={config.get('enforce_limit_status')}）"],
        [
            "成交模型",
            f"{config.get('fill_model', 'open_full')}"
            + (
                f"（单笔不超过前一交易日成交量的 {config.get('max_participation', 0) * 100:.1f}%，超额部分部分成交/拒绝 liquidity）"
                if config.get("fill_model") == "prev_volume_cap"
                else "（通过规则检查的订单在次日开盘全额成交，含逆向滑点）"
            ),
        ],
        ["佣金", f"费率 {config['commission_rate'] * 10000:.2f} bps，最低 CNY {config['min_commission']}"],
        ["印花税", f"模式 {config.get('stamp_duty_mode')}；历史卖出侧 0.10%（2008-09-19..2023-08-27）/ 0.05%（2023-08-28 起）；固定值 {config.get('stamp_duty_rate')}"],
        ["过户费", f"模式 {config.get('transfer_fee_mode')}；历史双边 0.002%（2015-08-01 起）/0.001%（2022-04-29 起）"],
        ["滑点", f"模式 {config.get('slippage_mode')}；比例 {config.get('slippage_bps')} bps；固定 {config.get('slippage_fixed')} CNY/股；成本乘数 {config.get('cost_multiplier')}"],
        [
            "交易单位规则",
            f"board_lot_rules={config.get('board_lot_rules', True)}；默认 {config['lot_size']} 股整手；"
            "主板/创业板 100 股整手（清仓可卖零股）；科创板 单笔≥200 股后 1 股递增；北交所 单笔≥100 股后 1 股递增",
        ],
        ["股息税", f"{config['dividend_tax_rate'] * 100:.2f}%（送转股不计税）"],
        [
            "退市持仓政策",
            f"{config.get('delisted_policy')}（haircut={info.get('delisted_haircut', 0)}；"
            f"settlement={info.get('delisted_settlement', False)}；"
            f"已结算 {info.get('corporate_actions', {}).get('delisted_settlements', 0)} 笔）",
        ],
        [
            "长期停牌估值政策",
            f"stale_valuation_days={config.get('stale_valuation_days', 0)}（0=关闭）；"
            f"stale_haircut={config.get('stale_haircut', 0)}",
        ],
        ["基准指数", config.get("benchmark_index") or "关闭"],
        ["预热", f"{info.get('warmup_calendar_days', '-')} 个自然日"],
        ["config_hash", payload.get("config_hash", "")],
        ["input_hash", payload.get("input_hash", "")],
        ["data_version", payload.get("data_version", "")],
        ["run_id", payload.get("run_id", "")],
        ["created_at", payload.get("created_at", "")],
    ]
    config_table = _table(["配置项", "值"], config_rows, numeric_from=99)

    repro_rows = [
        ["运行状态", metadata.get("status", "succeeded")],
        ["开始 / 结束 (UTC)", f"{metadata.get('started_at', '-')} .. {metadata.get('finished_at', '-')}"],
        ["运行耗时 (s)", _ratio(metadata.get("elapsed_seconds"), 3)],
        ["峰值内存 (MB)", _num((metadata.get("peak_rss_bytes") or 0) / 1e6, 1) if metadata.get("peak_rss_bytes") else "-"],
        ["Git commit", (metadata.get("git") or {}).get("commit")],
        ["Git branch", (metadata.get("git") or {}).get("branch")],
        ["工作区脏", str((metadata.get("git") or {}).get("working_tree_dirty"))],
        ["脏指纹", (metadata.get("git") or {}).get("dirty_fingerprint")],
        ["Python", metadata.get("python_version")],
        ["依赖版本", json.dumps(metadata.get("packages", {}), ensure_ascii=False, sort_keys=True)],
        ["随机种子", metadata.get("random_seed")],
        ["时间分解 (s)", json.dumps(info.get("timings", {}), ensure_ascii=False, sort_keys=True)],
    ]
    repro_table = _table(["可复现信息", "值"], repro_rows, numeric_from=99)

    cost_model = payload.get("cost_model") or {}
    cost_model_table = _table(
        ["成本模型参数", "值"],
        [[str(k), json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)] for k, v in sorted(cost_model.items())],
        numeric_from=99,
    )

    source_rows = []
    for s in sources:
        source_rows.append(
            [
                str(s["dataset"]),
                str(s["partitions"]),
                f"{int(s['rows']):,}",
                f"{s.get('min_date') or '-'}..{s.get('max_date') or '-'}",
                ", ".join(s.get("providers", [])) or "-",
                ", ".join(s.get("source_functions", []))[:100] or "-",
            ]
        )
    source_table = (
        _table(["数据集", "分区数", "行数", "日期范围", "数据源", "来源函数"], source_rows)
        if source_rows
        else '<p class="muted">无数据溯源信息。</p>'
    )

    notes_html = (
        "<ul>" + "".join(f"<li>{_esc(n)}</li>" for n in notes) + "</ul>"
        if notes
        else '<p class="muted">无。</p>'
    )
    gaps_html = (
        "<ul>"
        + "".join(
            f"<li><strong>{_esc(g['dataset'])}/{_esc(g['code'])}</strong>：{_esc(g['message'])}</li>"
            for g in payload.get("gaps", [])
        )
        + "</ul>"
        if payload.get("gaps")
        else '<p class="muted">见 `quantlab data status` 查看已记录数据缺口。</p>'
    )
    caveats = payload.get("coverage_caveats", {})
    caveats_html = (
        "<ul>"
        + "".join(f"<li><strong>{_esc(k)}</strong>：{_esc(v)}</li>" for k, v in caveats.items())
        + "</ul>"
        if caveats
        else ""
    )
    bar_hygiene = info.get("bar_hygiene") or {}
    hygiene_rows = [
        [str(k), str(v)]
        for k, v in sorted(bar_hygiene.items())
        if not isinstance(v, list) and k not in ("fallback_factor_symbol_list",)
    ]
    hygiene_table = _table(["行情清洗项", "数值"], hygiene_rows, numeric_from=99) if hygiene_rows else ""

    cmp_ew = comp.get("equal_weight") or {}
    cmp_idx = comp.get("index") or {}
    summary_bits = [
        f"策略累计收益 {_pct(m.get('cumulative_return'))}，等权全市场 {_pct(ew.get('cumulative_return'))}"
        f"（超额 {_pct(cmp_ew.get('cumulative_return_excess'))}）",
        (
            f"{index_label} 价格指数 {_pct(idx.get('cumulative_return'))}"
            f"（超额 {_pct(cmp_idx.get('cumulative_return_excess'))}）"
            if idx
            else "基准指数不可用"
        ),
        f"最大回撤 {_pct(m.get('max_drawdown'))}；Sharpe {_ratio(m.get('sharpe'))}；"
        f"Sortino {_ratio(m.get('sortino'))}；Calmar {_ratio(m.get('calmar'))}",
    ]
    summary_text = "；".join(summary_bits) + "。"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>quantlab 组合回测研究报告 — {_esc(config['strategy'])} {_esc(config['start_date'])}..{_esc(config['end_date'])}</title>
<style>
:root {{
  --surface-1: #ffffff; --surface-2: #f6f7f9; --text-primary: {TEXT_PRIMARY};
  --text-secondary: {TEXT_SECONDARY}; --border: #e2e5e9;
}}
body {{ margin: 0; background: var(--surface-2); color: var(--text-primary);
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", Roboto, Arial, sans-serif; }}
main {{ max-width: 1200px; margin: 0 auto; padding: 28px 20px 60px; }}
h1 {{ font-size: 24px; margin: 0 0 6px; }}
h2 {{ font-size: 18px; margin: 32px 0 10px; }}
h3 {{ font-size: 15px; margin: 18px 0 8px; }}
.subtitle {{ color: var(--text-secondary); margin: 0 0 18px; }}
.cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin: 18px 0; }}
.card {{ background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }}
.card .label {{ color: var(--text-secondary); font-size: 12px; letter-spacing: .02em; }}
.card .value {{ font-size: 24px; font-weight: 600; margin-top: 4px; }}
.card .sub {{ color: var(--text-secondary); font-size: 12px; }}
.panel {{ background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; margin: 14px 0; }}
.table-wrap {{ overflow-x: auto; max-height: 520px; overflow-y: auto; }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
th, td {{ padding: 6px 10px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
th {{ background: var(--surface-2); font-weight: 600; position: sticky; top: 0; }}
td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
.muted {{ color: var(--text-secondary); }}
code {{ background: var(--surface-2); padding: 1px 4px; border-radius: 4px; font-size: 12px; }}
.callout {{ background: #fff8e6; border: 1px solid #f0d58c; border-radius: 10px; padding: 12px 16px; }}
.caveat {{ background: #fff1f0; border: 1px solid #f3b3ad; border-radius: 10px; padding: 12px 16px; }}
ul {{ margin: 6px 0 6px 18px; padding: 0; }}
li {{ margin: 4px 0; }}
footer {{ margin-top: 40px; color: var(--text-secondary); font-size: 12px; }}
</style>
</head>
<body>
<main>
  <h1>quantlab 组合回测研究报告 — {_esc(config['strategy'])}</h1>
  <p class="subtitle">多股票日频组合回测 · {_esc(config['start_date'])} 至 {_esc(config['end_date'])} · {_esc(config['rebalance'])} 调仓 · 运行 <code>{_esc(payload.get('run_id', ''))}</code></p>

  <div class="cards">
    <div class="card"><div class="label">策略累计收益率</div><div class="value">{_pct(m.get('cumulative_return'))}</div><div class="sub">等权 {_pct(ew.get('cumulative_return'))} · 指数 {_pct(idx.get('cumulative_return')) if idx else '-'}</div></div>
    <div class="card"><div class="label">年化收益率</div><div class="value">{_pct(m.get('annualized_return'))}</div><div class="sub">等权 {_pct(ew.get('annualized_return'))} · 指数 {_pct(idx.get('annualized_return')) if idx else '-'}</div></div>
    <div class="card"><div class="label">最大回撤</div><div class="value">{_pct(m.get('max_drawdown'))}</div><div class="sub">等权 {_pct(ew.get('max_drawdown'))} · 指数 {_pct(idx.get('max_drawdown')) if idx else '-'}</div></div>
    <div class="card"><div class="label">Sharpe 比率</div><div class="value">{_ratio(m.get('sharpe'))}</div><div class="sub">Sortino {_ratio(m.get('sortino'))} · Calmar {_ratio(m.get('calmar'))}</div></div>
    <div class="card"><div class="label">年化换手率</div><div class="value">{_ratio(m.get('turnover_annualized'))}</div><div class="sub">成交 {m.get('trade_count')} 笔 · 拒绝订单 {m.get('rejected_order_count')}</div></div>
  </div>

  <p class="callout"><strong>摘要。</strong> {_esc(summary_text)} 本研究仅为历史数据上的研究验证，不构成投资建议。阅读下文“数据质量与已知限制”后再解读结果。</p>
  <div class="caveat"><strong>数据覆盖与口径提示（未知 ≠ 正常）。</strong>{caveats_html}</div>

  <h2>1. 核心绩效：累计净值与回撤</h2>
  <div class="panel">{chart_nav}</div>
  <h2>2. 累计超额收益</h2>
  <div class="panel">{chart_excess}</div>

  <h2>3. 绩效指标</h2>
  <div class="panel">{metrics_table}</div>
  <h3>相对基准指标</h3>
  <div class="panel">{relative_table}</div>

  <h2>4. 样本内与样本外表现</h2>
  <div class="panel">{sample_table}</div>

  <h2>5. 年度收益与月度收益</h2>
  {('<div class="panel">' + chart_year + '</div>') if chart_year else ''}
  <div class="panel">{yearly_table}</div>
  {('<div class="panel">' + chart_month + '</div>') if chart_month else ''}

  <h2>6. 滚动风险指标</h2>
  <div class="panel">{chart_roll}</div>

  <h2>7. 持仓暴露与每日持仓数量</h2>
  <div class="panel">{chart_exp}</div>

  <h2>8. 换手率、交易成本与订单拒绝</h2>
  <div class="panel">{chart_tc}</div>
  <div class="panel">{cost_table}</div>
  {('<div class="panel">' + chart_rej + '</div>') if chart_rej else ''}
  <div class="panel">{rejection_table}</div>

  <h2>9. 成交、持仓与公司行为明细</h2>
  <h3>分年度成交汇总</h3>
  <div class="panel">{trade_summary_table}</div>
  <h3>最近 100 笔成交（完整明细见 artifacts/trades.parquet / orders.parquet）</h3>
  <div class="panel">{recent_trades_table}</div>
  <h3>期末持仓明细（完整每日持仓见 artifacts/positions.parquet）</h3>
  <div class="panel">{positions_table}</div>
  <h3>公司行为（分红、送转、到账）</h3>
  <div class="panel">{ca_table}</div>

  <h2>10. 数据质量与已知限制</h2>
  <div class="panel"><strong>说明与缺口：</strong>{notes_html}</div>
  <div class="panel"><strong>已记录数据缺口：</strong>{gaps_html}</div>
  <div class="panel"><strong>行情清洗统计：</strong>{hygiene_table}</div>

  <h2>11. 实验配置与可复现信息</h2>
  <div class="panel">{config_table}</div>
  <div class="panel"><strong>成本模型假设：</strong>{cost_model_table}</div>
  <div class="panel">{repro_table}</div>

  <h2>12. 数据溯源</h2>
  <div class="panel">{source_table}</div>

  <footer>
    {_esc(payload.get('disclaimer', ''))}<br>
    指标口径：年化因子 252 个交易日；夏普/Sortino 使用日净值收益、样本标准差（ddof=1）；最大回撤峰值以区间基准净值初始化；换手率 = 成交额 / 平均净值；持仓周期与交易成功率使用 FIFO 卖出匹配，持仓周期按自然日；交易成本包含佣金、印花税、过户费与滑点。复权价格仅用于信号/因子，实际成交与估值使用不复权价格及独立公司行为记账。
  </footer>
</main>
</body>
</html>
"""


def _read_parquet_or_empty(path: Path, schema: dict[str, pl.DataType] | None = None) -> pl.DataFrame:
    if path.exists():
        return pl.read_parquet(path)
    return pl.DataFrame(schema=schema)


def generate_portfolio_report(
    store: DataStore, run_id: str, output_path: Path | None = None
) -> Path:
    """Regenerate the Chinese portfolio HTML report from saved artifacts."""
    row = store.db.get_portfolio_run(run_id)
    if not row:
        raise QuantlabError(f"portfolio run {run_id!r} not found in metadata database")
    artifacts_dir = Path(row["artifacts_dir"])
    if not artifacts_dir.exists():
        raise QuantlabError(f"artifacts directory for {run_id} is missing: {artifacts_dir}")
    metrics_path = artifacts_dir / "metrics.json"
    if not metrics_path.exists():
        raise QuantlabError(f"missing metrics.json for run {run_id}: {metrics_path}")
    payload = json.loads(metrics_path.read_text(encoding="utf-8"))
    payload.setdefault("gaps", store.db.list_gaps())
    daily_path = artifacts_dir / "nav.parquet"
    if not daily_path.exists():
        daily_path = artifacts_dir / "daily.parquet"
    if not daily_path.exists():
        raise QuantlabError(f"missing nav.parquet for run {run_id}: {daily_path}")
    daily = pl.read_parquet(daily_path)
    trades = _read_parquet_or_empty(artifacts_dir / "trades.parquet")
    orders = _read_parquet_or_empty(artifacts_dir / "orders.parquet")
    rejected = _read_parquet_or_empty(artifacts_dir / "rejected_orders.parquet")
    positions = _read_parquet_or_empty(artifacts_dir / "positions.parquet")
    ca_path = artifacts_dir / "corporate_actions.parquet"
    corporate_actions = _read_parquet_or_empty(ca_path)
    metadata_path = artifacts_dir / "metadata.json"
    metadata = (
        json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
    )
    html_text = build_portfolio_report_html(
        payload, daily, trades, orders, rejected, positions, corporate_actions, metadata
    )
    out = output_path or (artifacts_dir / "report.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    store.db.update_portfolio_report_path(run_id, str(out))
    return out
