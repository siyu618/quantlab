"""Self-contained Chinese Plotly HTML reports for factor research.

Two artefacts, both built **only from saved files** so report regeneration is
deterministic:

* ``report.html`` — single-factor research report (24 content items: summary,
  definition/formula, coverage, cards, IC/RankIC/cumulative IC/histogram/monthly
  heatmap, quantile groups & non-overlapping NAV, theoretical long-short, decay,
  extreme ranks, factor-vs-return scatter, nonlinearity, yearly stability,
  turnover, costs, market-regime stability, correlation heatmap, missing-return
  & delisting bias, conclusions, limitations, next steps, reproducibility).
* ``factor_library_overview.html`` — static interactive overview over all
  factors in a research run (search, sort, filter, category grouping, row
  detail with definition + small quantile chart).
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

MONTHS_CN = ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"]
SERIES_1 = "#257de0"
SERIES_2 = "#f47230"
SERIES_3 = "#00b894"
SERIES_4 = "#8e44ad"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e6e6e6"
FONT_FAMILY = "PingFang SC, Microsoft YaHei, Arial, sans-serif"


def _esc(v: Any) -> str:
    return html.escape(str(v))


def _pct(v: Any, digits: int = 2) -> str:
    if v is None:
        return "-"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(f):
        return "-"
    return f"{f * 100:.{digits}f}%"


def _num(v: Any, digits: int = 4) -> str:
    if v is None:
        return "-"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(f):
        return "-"
    return f"{f:,.{digits}f}"


def _read_parquet(path: Path) -> pl.DataFrame:
    if path.exists():
        try:
            return pl.read_parquet(path)
        except Exception:  # noqa: BLE001
            return pl.DataFrame()
    return pl.DataFrame()


def _read_json(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def _base_layout(fig: go.Figure, height: int, title: str) -> None:
    fig.update_layout(
        title={"text": title, "x": 0, "font": {"size": 15, "color": TEXT_PRIMARY}},
        height=height,
        template="plotly_white",
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font={"color": TEXT_PRIMARY, "size": 12, "family": FONT_FAMILY},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        margin={"l": 60, "r": 24, "t": 78, "b": 44},
        hovermode="x unified",
    )
    fig.update_xaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})
    fig.update_yaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})


def _fig(fig: go.Figure, *, name: str, first: bool = False) -> str:
    return fig.to_html(
        full_html=False,
        include_plotlyjs=bool(first),
        div_id=f"fr-{name}-chart",
        config={"displaylogo": False, "responsive": True},
    )


def _table(headers: list[str], rows: list[list[Any]], *, numeric_from: int = 1, cls: str = "") -> str:
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = []
    for r in rows:
        cells = []
        for i, c in enumerate(r):
            c_cls = ' class="num"' if i >= numeric_from else ""
            cells.append(f"<td{c_cls}>{_esc(c)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (
        f'<div class="table-wrap {cls}"><table><thead><tr>{head}</tr></thead><tbody>'
        + "".join(body)
        + "</tbody></table></div>"
    )


def _empty_note(msg: str) -> str:
    return f'<p class="muted">（{_esc(msg)}）</p>'


def _ic_chart(ic: pl.DataFrame) -> go.Figure | None:
    if ic.height == 0 or "ic" not in ic.columns:
        return None
    dates = ic["date"].to_list()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.62, 0.38], vertical_spacing=0.08, subplot_titles=("IC 时间序列与滚动均值", "累计 IC（日度 IC 累加）"))
    fig.add_trace(go.Scatter(x=dates, y=ic["ic"].to_list(), mode="lines", name="IC", line={"color": SERIES_1, "width": 1.2}), row=1, col=1)
    for w, col in ((20, "rolling_ic_20"), (60, "rolling_ic_60")):
        if col in ic.columns:
            fig.add_trace(go.Scatter(x=dates, y=ic[col].to_list(), mode="lines", name=f"滚动{w}日", line={"width": 1.8, "color": SERIES_2 if w == 20 else SERIES_4}), row=1, col=1)
    fig.add_hline(y=0, line_color=GRID, row=1, col=1)
    if "cumulative_ic" in ic.columns:
        fig.add_trace(go.Scatter(x=dates, y=ic["cumulative_ic"].to_list(), mode="lines", name="累计 IC", line={"color": SERIES_3, "width": 2}), row=2, col=1)
    _base_layout(fig, 560, "IC 时间序列")
    return fig


def _rank_ic_chart(ic: pl.DataFrame) -> go.Figure | None:
    if ic.height == 0 or "rank_ic" not in ic.columns:
        return None
    dates = ic["date"].to_list()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.62, 0.38], vertical_spacing=0.08, subplot_titles=("Rank IC 时间序列与滚动均值", "累计 Rank IC"))
    fig.add_trace(go.Scatter(x=dates, y=ic["rank_ic"].to_list(), mode="lines", name="Rank IC", line={"color": SERIES_1, "width": 1.2}), row=1, col=1)
    for w, col in ((20, "rolling_rank_ic_20"), (60, "rolling_rank_ic_60")):
        if col in ic.columns:
            fig.add_trace(go.Scatter(x=dates, y=ic[col].to_list(), mode="lines", name=f"滚动{w}日", line={"width": 1.8, "color": SERIES_2 if w == 20 else SERIES_4}), row=1, col=1)
    fig.add_hline(y=0, line_color=GRID, row=1, col=1)
    if "cumulative_rank_ic" in ic.columns:
        fig.add_trace(go.Scatter(x=dates, y=ic["cumulative_rank_ic"].to_list(), mode="lines", name="累计 Rank IC", line={"color": SERIES_3, "width": 2}), row=2, col=1)
    _base_layout(fig, 560, "Rank IC 时间序列")
    return fig


def _hist_chart(ic: pl.DataFrame) -> go.Figure | None:
    if ic.height == 0:
        return None
    fig = make_subplots(rows=1, cols=2, subplot_titles=("IC 分布直方图", "Rank IC 分布直方图"))
    vals = [v for v in ic["ic"].to_list() if v is not None and math.isfinite(float(v))] if "ic" in ic.columns else []
    if vals:
        fig.add_trace(go.Histogram(x=vals, nbinsx=60, name="IC", marker_color=SERIES_1, opacity=0.8, showlegend=False), row=1, col=1)
        mean_v = sum(vals) / len(vals)
        fig.add_vline(x=mean_v, line_color=SERIES_2, line_dash="dash", row=1, col=1)
    rvals = [v for v in ic["rank_ic"].to_list() if v is not None and math.isfinite(float(v))] if "rank_ic" in ic.columns else []
    if rvals:
        fig.add_trace(go.Histogram(x=rvals, nbinsx=60, name="Rank IC", marker_color=SERIES_3, opacity=0.8, showlegend=False), row=1, col=2)
        mean_r = sum(rvals) / len(rvals)
        fig.add_vline(x=mean_r, line_color=SERIES_2, line_dash="dash", row=1, col=2)
    if not vals and not rvals:
        return None
    _base_layout(fig, 360, "IC / Rank IC 分布")
    return fig


def _monthly_heatmap(ic: pl.DataFrame, value_col: str = "ic", title: str = "IC 月度均值热力图") -> go.Figure | None:
    if ic.height == 0 or value_col not in ic.columns:
        return None
    frame = ic.with_columns(pl.col("date").dt.year().alias("year"), pl.col("date").dt.month().alias("month")).filter(pl.col(value_col).is_not_null())
    if frame.height == 0:
        return None
    # Deterministic float aggregation: a Polars parallel mean can sum in a
    # non-deterministic order and change the last ULP between processes.
    buckets: dict[tuple[int, int], list[float]] = {}
    for r in frame.sort(["date", value_col]).select(["year", "month", value_col]).iter_rows():
        buckets.setdefault((int(r[0]), int(r[1])), []).append(float(r[2]))
    grid: dict[tuple[int, int], float] = {
        key: math.fsum(vals) / len(vals) for key, vals in buckets.items()
    }
    years = sorted({y for y, _ in grid})
    z = [[grid.get((y, m)) for m in range(1, 13)] for y in years]
    text = [[("" if v is None else f"{v:.4f}") for v in row] for row in z]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=MONTHS_CN,
            y=[str(y) for y in years],
            text=text,
            texttemplate="%{text}",
            colorscale=[[0.0, "#1f8a4c"], [0.5, "#ffffff"], [1.0, "#c0392b"]],
            zmid=0.0,
            colorbar={"title": value_col},
            hovertemplate="%{y} %{x}<br>%{text}<extra></extra>",
        )
    )
    _base_layout(fig, max(280, 60 + 26 * len(years)), title)
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(showgrid=False, autorange="reversed")
    return fig


def _quantile_chart(q_primary: pl.DataFrame, groups: int, horizon: int) -> go.Figure | None:
    if q_primary.height == 0:
        return None
    q = q_primary.filter((pl.col("horizon") == horizon) & (pl.col("n_groups") == groups)).sort("quantile")
    if q.height == 0:
        return None
    fig = go.Figure(
        go.Bar(
            x=[str(x) for x in q["quantile"].to_list()],
            y=[(v * 100 if v is not None else None) for v in q["mean_forward_return"].to_list()],
            marker_color=[SERIES_2 if i == q.height - 1 else SERIES_1 for i in range(q.height)],
            text=[_pct(v, 3) for v in q["mean_forward_return"].to_list()],
            textposition="outside",
            hovertemplate="分位 %{x}<br>均值 %{text}<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_color=GRID)
    fig.update_yaxes(title_text="平均未来收益 %", ticksuffix="%")
    fig.update_xaxes(title_text="分位组（1=最不利端，G=最有利端，按 factor direction 定向）")
    _base_layout(fig, 380, f"分组平均未来收益（{groups} 组，持有 {horizon} 日）")
    return fig


def _quantile_nav_chart(nav: pl.DataFrame, groups: int, horizon: int) -> go.Figure | None:
    if nav.height == 0:
        return None
    q = nav.filter((pl.col("horizon") == horizon) & (pl.col("n_groups") == groups)).sort("date")
    if q.height == 0:
        return None
    fig = go.Figure()
    colors = [SERIES_1, "#2f80ed", "#56b4e9", "#6a9f58", "#9bbf30", "#d4b106", SERIES_2, "#c0504d", SERIES_4, "#8e44ad"]
    for g in sorted(q["quantile"].unique().to_list()):
        sub = q.filter(pl.col("quantile") == g).sort("date")
        if int(g) == 0:
            fig.add_trace(
                go.Scatter(
                    x=sub["date"].to_list(),
                    y=sub["nav"].to_list(),
                    mode="lines",
                    name="理论多空 (Top−Bottom)",
                    line={"width": 2.2, "color": "#111111", "dash": "dash"},
                    hovertemplate="理论多空 %{x|%Y-%m-%d} %{y:.4f}<extra></extra>",
                )
            )
            continue
        fig.add_trace(
            go.Scatter(
                x=sub["date"].to_list(),
                y=sub["nav"].to_list(),
                mode="lines",
                name=f"Q{g}",
                line={"width": 1.6, "color": colors[(int(g) - 1) % len(colors)]},
                hovertemplate=f"Q{g} %{{x|%Y-%m-%d}} %{{y:.4f}}<extra></extra>",
            )
        )
    _base_layout(fig, 420, f"分组累计净值（非重叠调仓，每 {horizon} 交易日）")
    fig.update_yaxes(title_text="净值")
    return fig


def _decay_chart(decay: pl.DataFrame) -> go.Figure | None:
    if decay.height == 0 or "horizon" not in decay.columns:
        return None
    h = decay["horizon"].to_list()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.6, 0.4], vertical_spacing=0.1, subplot_titles=("IC / Rank IC 衰减", "换手率与年化成本随持有周期"))
    if "ic_mean" in decay.columns:
        fig.add_trace(go.Scatter(x=h, y=decay["ic_mean"].to_list(), mode="lines+markers", name="IC Mean", line={"color": SERIES_1, "width": 2}), row=1, col=1)
    if "rank_ic_mean" in decay.columns:
        fig.add_trace(go.Scatter(x=h, y=decay["rank_ic_mean"].to_list(), mode="lines+markers", name="Rank IC Mean", line={"color": SERIES_2, "width": 2}), row=1, col=1)
    if "spread_top_minus_bottom" in decay.columns:
        fig.add_trace(go.Scatter(x=h, y=decay["spread_top_minus_bottom"].to_list(), mode="lines+markers", name="Top-Bottom 平均收益", line={"color": SERIES_3, "width": 1.6, "dash": "dot"}), row=1, col=1)
    fig.add_hline(y=0, line_color=GRID, row=1, col=1)
    if "turnover_one_way" in decay.columns:
        fig.add_trace(go.Scatter(x=h, y=decay["turnover_one_way"].to_list(), mode="lines+markers", name="单边换手率", line={"color": SERIES_4, "width": 2}), row=2, col=1)
    if "annualized_cost_drag" in decay.columns:
        fig.add_trace(go.Scatter(x=h, y=decay["annualized_cost_drag"].to_list(), mode="lines+markers", name="年化成本拖累", line={"color": SERIES_2, "width": 2}), row=2, col=1)
    fig.update_xaxes(title_text="预测周期（交易日）", row=2, col=1)
    _base_layout(fig, 560, "因子衰减、换手与成本")
    return fig


def _extreme_chart(ext: pl.DataFrame, horizon: int) -> go.Figure | None:
    if ext.height == 0 or "band_family" not in ext.columns:
        return None
    fig = make_subplots(rows=1, cols=2, subplot_titles=("互斥排名区间（绝对排名）", "累计排名区间（Top 1-N）"))
    excl = ext.filter((pl.col("band_family") == "exclusive_absolute_rank") & (pl.col("horizon") == horizon))
    if excl.height:
        fig.add_trace(
            go.Bar(
                x=excl["band"].to_list(),
                y=[(v * 100 if v is not None else None) for v in excl["mean_forward_return"].to_list()],
                marker_color=SERIES_1,
                name="互斥区间",
                text=[_pct(v, 2) for v in excl["mean_forward_return"].to_list()],
                textposition="outside",
                hovertemplate="%{x}<br>%{text}<extra></extra>",
            ),
            row=1,
            col=1,
        )
    cum = ext.filter((pl.col("band_family") == "cumulative_absolute_rank") & (pl.col("horizon") == horizon))
    if cum.height:
        fig.add_trace(
            go.Bar(
                x=cum["band"].to_list(),
                y=[(v * 100 if v is not None else None) for v in cum["mean_forward_return"].to_list()],
                marker_color=SERIES_2,
                name="累计区间",
                text=[_pct(v, 2) for v in cum["mean_forward_return"].to_list()],
                textposition="outside",
                hovertemplate="%{x}<br>%{text}<extra></extra>",
            ),
            row=1,
            col=2,
        )
    if excl.height == 0 and cum.height == 0:
        return None
    fig.add_hline(y=0, line_color=GRID, row=1, col=1)
    fig.add_hline(y=0, line_color=GRID, row=1, col=2)
    fig.update_yaxes(title_text="平均未来收益 %", ticksuffix="%", row=1, col=1)
    fig.update_yaxes(ticksuffix="%", row=1, col=2)
    _base_layout(fig, 420, f"极端排名区间收益（持有 {horizon} 日）")
    return fig


def _top_curve_chart(rank_curve: pl.DataFrame) -> go.Figure | None:
    if rank_curve.height == 0 or "top_n" not in rank_curve.columns:
        return None
    fig = go.Figure()
    colors = [SERIES_1, SERIES_2, SERIES_3, SERIES_4]
    for i, h in enumerate(sorted(rank_curve["horizon"].unique().to_list())):
        sub = rank_curve.filter(pl.col("horizon") == h).sort("top_n")
        fig.add_trace(
            go.Scatter(
                x=sub["top_n"].to_list(),
                y=[(v * 100 if v is not None else None) for v in sub["mean_forward_return"].to_list()],
                mode="lines+markers",
                name=f"{h}日",
                line={"color": colors[i % len(colors)], "width": 2},
                hovertemplate="Top %{x}<br>%{y:.3f}%<extra></extra>",
            )
        )
    fig.add_hline(y=0, line_color=GRID)
    fig.update_xaxes(title_text="Top N（累计排名）", type="log")
    fig.update_yaxes(title_text="平均未来收益 %", ticksuffix="%")
    _base_layout(fig, 380, "极端尾部收益曲线（Top N）")
    return fig


def _extreme_heatmap(heat: pl.DataFrame) -> go.Figure | None:
    if heat.height == 0 or "year" not in heat.columns:
        return None
    bands = []
    for b, *_ in [("Rank 1-10",), ("Rank 11-30",), ("Rank 31-50",), ("Rank 51-100",), ("Rank 101-200",), ("Rank 201-300",), ("Rank 301-500",), ("Rank 501-1000",), ("Rank >1000",)]:
        bands.append(b)
    for b in heat["band"].unique().to_list():
        if b not in bands:
            bands.append(b)
    years = sorted(heat["year"].unique().to_list())
    grid: dict[tuple[str, int], float | None] = {}
    for r in heat.to_dicts():
        grid[(r["band"], int(r["year"]))] = r["mean_forward_return"]
    z = [[(grid.get((b, y)) * 100 if grid.get((b, y)) is not None else None) for y in years] for b in bands if any((b, y) in grid for y in years)]
    used_bands = [b for b in bands if any((b, y) in grid for y in years)]
    if not used_bands:
        return None
    text = [[("" if v is None else f"{v:.2f}%") for v in row] for row in z]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=[str(y) for y in years],
            y=used_bands,
            text=text,
            texttemplate="%{text}",
            colorscale=[[0.0, "#1f8a4c"], [0.5, "#ffffff"], [1.0, "#c0392b"]],
            zmid=0.0,
            colorbar={"title": "收益 %", "ticksuffix": "%"},
            hovertemplate="%{y} %{x}<br>%{text}<extra></extra>",
        )
    )
    _base_layout(fig, 420, "排名区间 × 年度平均未来收益热力图")
    fig.update_yaxes(autorange="reversed")
    return fig


def _value_bins_chart(bins: pl.DataFrame, horizon: int) -> go.Figure | None:
    col = f"mean_forward_return_h{horizon}"
    if bins.height == 0 or col not in bins.columns:
        return None
    fig = go.Figure(
        go.Scatter(
            x=bins["factor_value_mean"].to_list(),
            y=[(v * 100 if v is not None else None) for v in bins[col].to_list()],
            mode="lines+markers",
            name=f"{horizon}日平均未来收益",
            line={"color": SERIES_1, "width": 2},
            hovertemplate="因子值 %{x:.4g}<br>收益 %{y:.3f}%<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_color=GRID)
    fig.update_xaxes(title_text="因子值（分位箱均值）")
    fig.update_yaxes(title_text="平均未来收益 %", ticksuffix="%")
    _base_layout(fig, 360, f"因子值 vs 未来 {horizon} 日收益（50 分位箱）")
    return fig


def _scatter_chart(scatter: pl.DataFrame, horizon: int) -> go.Figure | None:
    col = f"forward_return_h{horizon}"
    if scatter.height == 0 or col not in scatter.columns:
        return None
    x = scatter["factor_value"].to_list()
    y_raw = scatter[col].to_list()
    y = [(v * 100 if v is not None else None) for v in y_raw]
    fig = go.Figure(
        go.Scatter(
            x=x,
            y=y,
            mode="markers",
            marker={"size": 3, "color": SERIES_1, "opacity": 0.35},
            hovertemplate="因子值 %{x:.4g}<br>收益 %{y:.3f}%<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_color=GRID)
    fig.update_xaxes(title_text="因子值")
    fig.update_yaxes(title_text="未来收益 %", ticksuffix="%")
    _base_layout(fig, 360, f"因子值 vs 未来 {horizon} 日收益（确定性抽样散点）")
    return fig


def _yearly_ic_chart(yearly: pl.DataFrame, value_col: str = "mean_ic", title: str = "分年度 Rank IC") -> go.Figure | None:
    if yearly.height == 0 or "year" not in yearly.columns or value_col not in yearly.columns:
        return None
    y = yearly.sort("year")
    fig = go.Figure(
        go.Bar(
            x=[str(v) for v in y["year"].to_list()],
            y=[(v if v is not None else None) for v in y[value_col].to_list()],
            marker_color=[SERIES_3 if (v is not None and v > 0) else SERIES_2 for v in y[value_col].to_list()],
            hovertemplate="%{x}<br>%{y:.4f}<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_color=GRID)
    _base_layout(fig, 320, title)
    return fig


def _stability_chart(stab: pl.DataFrame, dimension: str) -> go.Figure | None:
    if stab.height == 0 or "dimension" not in stab.columns:
        return None
    sub = stab.filter(pl.col("dimension") == dimension)
    if sub.height == 0:
        return None
    fig = make_subplots(rows=1, cols=2, subplot_titles=("IC 均值", "Top-Bottom 平均收益"))
    fig.add_trace(
        go.Bar(x=sub["bucket"].to_list(), y=sub["ic_mean"].to_list(), marker_color=SERIES_1, name="IC", hovertemplate="%{x}<br>%{y:.4f}<extra></extra>"),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=sub["bucket"].to_list(),
            y=[(v * 100 if v is not None else None) for v in sub["top_minus_bottom_mean"].to_list()],
            marker_color=SERIES_2,
            name="Top-Bottom %",
            hovertemplate="%{x}<br>%{y:.3f}%<extra></extra>",
        ),
        row=1,
        col=2,
    )
    fig.add_hline(y=0, line_color=GRID, row=1, col=1)
    fig.add_hline(y=0, line_color=GRID, row=1, col=2)
    _base_layout(fig, 360, f"稳定性拆分：{dimension}")
    return fig


def _corr_heatmap(pair: pl.DataFrame, title: str = "因子相关性热力图") -> go.Figure | None:
    if pair.height == 0 or "factor_a" not in pair.columns:
        return None
    names = sorted(set(pair["factor_a"].to_list()) | set(pair["factor_b"].to_list()))
    if len(names) < 2:
        return None
    grid: dict[tuple[str, str], float | None] = {}
    for r in pair.to_dicts():
        v = r.get("pearson_mean")
        grid[(r["factor_a"], r["factor_b"])] = v
        grid[(r["factor_b"], r["factor_a"])] = v
    for n in names:
        grid[(n, n)] = 1.0
    z = [[grid.get((a, b)) for b in names] for a in names]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=names,
            y=names,
            colorscale=[[0.0, "#1f8a4c"], [0.5, "#ffffff"], [1.0, "#c0392b"]],
            zmin=-1.0,
            zmax=1.0,
            colorbar={"title": "Pearson"},
            hovertemplate="%{y} vs %{x}<br>%{z:.3f}<extra></extra>",
        )
    )
    height = max(360, 26 * len(names) + 140)
    _base_layout(fig, height, title)
    fig.update_xaxes(showgrid=False, tickangle=-35)
    fig.update_yaxes(showgrid=False, autorange="reversed")
    return fig


def _turnover_chart(turn: pl.DataFrame) -> go.Figure | None:
    if turn.height == 0 or "date" not in turn.columns:
        return None
    fig = make_subplots(rows=1, cols=2, subplot_titles=("单边换手率时间序列", "每次调仓成本拖累 (bps)"))
    fig.add_trace(go.Scatter(x=turn["date"].to_list(), y=turn["one_way_turnover"].to_list(), mode="lines", name="单边换手率", line={"color": SERIES_1, "width": 1.6}), row=1, col=1)
    if "cost_drag_bps" in turn.columns:
        fig.add_trace(go.Scatter(x=turn["date"].to_list(), y=turn["cost_drag_bps"].to_list(), mode="lines", name="成本 bps", line={"color": SERIES_2, "width": 1.6}), row=1, col=2)
    _base_layout(fig, 360, "换手率与成本")
    return fig


def _build_conclusions(summary: dict[str, Any], lib: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    """Generate evidence-based Chinese conclusions / limitations / next steps."""
    conclusions: list[str] = []
    limitations: list[str] = []
    next_steps: list[str] = []
    ic = summary.get("ic") or {}
    pric = ic.get("primary_rank_ic") or {}
    h = ic.get("primary_horizon", 5)
    rank_ic = pric.get("mean")
    nw = pric.get("newey_west") or {}
    if rank_ic is not None:
        direction = "为正" if rank_ic > 0 else "为负"
        conclusions.append(
            f"主预测周期 {h} 日 Rank IC 均值为 {rank_ic:.4f}（{direction}），普通 t={_num(pric.get('t_stat'), 2)}，"
            f"Newey-West t={_num(nw.get('t_stat'), 2)}（lag={nw.get('lag')}）；重叠持有期下应以 HAC/非重叠/block bootstrap 为准。"
        )
    else:
        conclusions.append("主预测周期 IC/Rank IC 样本不足，无法给出统计结论。")
    if summary.get("direction_used") == "lower_is_better":
        conclusions.append(
            "因子方向为 lower_is_better：IC/RankIC 按原始因子值计算（负值表示低值更有利）；"
            "分组、极端排名与换手分析已按 direction 定向，Top/G 组代表经济有利端（低值）。"
        )
    quant = summary.get("quantile") or {}
    qkey = f"h{h}_g{summary.get('config', {}).get('quantiles', 10)}"
    q = quant.get(qkey) or {}
    mono = q.get("monotonicity") or {}
    tmb = q.get("top_minus_bottom") or {}
    lo = (q.get("long_only_top") or {}).get("nav") or {}
    conclusions.append(
        f"10 分组单调性（组序号 vs 平均收益 Spearman）={_num(mono.get('spearman_group_index_vs_mean_return'), 3)}，"
        f"判定={mono.get('direction', '-')}；Top-Bottom 平均未来收益={_pct(tmb.get('mean_forward_return'), 3)}；"
        f"Top 组非重叠年化={_pct(lo.get('annualized_return'), 2)}，最大回撤={_pct(lo.get('max_drawdown'), 2)}，"
        f"Sharpe={_num(lo.get('sharpe'), 2)}。理论多空/累积收益与该非重叠组合口径不同，不能混用。"
    )
    ext = summary.get("extreme") or {}
    nl = (ext.get("nonlinearity") or {}).get(str(h)) or {}
    if nl:
        conclusions.append(
            f"非线性诊断（{h} 日）：关系={nl.get('relation')}，极端尾部失效={nl.get('extreme_tail_failure')}，"
            f"Top 1-10 平均收益={_pct(nl.get('top_1_10_mean'), 3)}，Rank 11-30 平均收益={_pct(nl.get('rank_11_30_mean'), 3)}。"
        )
    dec = summary.get("decay") or {}
    hl = dec.get("half_life_rank_ic") or {}
    conclusions.append(
        f"衰减：样本内探索峰值 Rank IC 周期={dec.get('peak_rank_ic_horizon_exploratory')} 日，"
        f"Rank IC 半衰期估计={_num(hl.get('half_life_days'), 2)} 日（状态={hl.get('status')}）；该峰值用于探索而非样本外验证。"
    )
    to = summary.get("turnover") or {}
    conclusions.append(
        f"换手与成本：{to.get('rebalance_frequency', '-')} 调仓单边换手均值={_pct(to.get('mean_one_way_turnover'), 2)}，"
        f"估算年化成本拖累={_pct(to.get('annualized_cost_drag_est'), 2)}（不含整手/资金约束，非完整回测）。"
    )
    # limitations
    limitations.extend(
        [
            "Phase 2 的 2016–2025 结果已被查看，2023–2025 不能视为完全未接触的独立样本外测试集；本阶段结论标注为探索性/验证性研究。",
            "仓库没有历史行业分类与历史流通市值；行业/市值中性化明确不可用，未用当前快照回填历史。",
            "历史 ST 状态仅能从深市简称变更重建（覆盖有限），未知状态按 tri-state 处理，不视为干净。",
            "历史涨跌停池覆盖仅有近期日期；执行感知收益使用理论涨跌停近似，存在模型误差；未建模整手、最小佣金与组合资金约束。",
            "未来收益在样本末端可能依赖样本截止日之后的数据（标签缓冲期），若缺失则按年份记录缺失比例；complete_case 样本存在幸存者式选择偏差，需结合 delisting_adjusted / execution_aware 对照阅读。",
            "dense 前向收益矩阵使用 float32 以控制内存；统计量单元测试使用 float64 独立参考实现交叉验证。",
        ]
    )
    # next steps
    if nl.get("extreme_tail_failure"):
        next_steps.append("针对极端尾部失效：使用历史可知的风险过滤（ST、低价、低流动性、高波动、长期停牌复牌、上市年限）逐项做分步对照，并保留原始结果。")
    next_steps.extend(
        [
            "使用既有组合回测引擎对因子头部组合做完整成本/涨跌停/整手/退市结算回测，与统计分组结果相互校验。",
            "在存在历史市值/行业数据源后，再开展市值与行业中性化对比实验（不得回填当前分类）。",
            "对高相关因子（|corr|>0.7）做正交化与增量预测能力检验，避免将同一 Alpha 的不同参数版本重复计数。",
            "采用 Purge + Embargo 的滚动/扩展窗口验证，并报告 BH-FDR 与 Deflated Sharpe 等样本外稳健性指标。",
        ]
    )
    return conclusions, limitations, next_steps


def _css() -> str:
    return """
:root { --surface-1:#ffffff; --surface-2:#f6f7f9; --text-primary:#191919; --text-secondary:#666666; --border:#e2e5e9; }
* { box-sizing: border-box; }
body { margin:0; background:var(--surface-2); color:var(--text-primary);
  font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Segoe UI",Roboto,Arial,sans-serif; }
main { max-width:1240px; margin:0 auto; padding:28px 20px 60px; }
h1 { font-size:24px; margin:0 0 6px; }
h2 { font-size:18px; margin:32px 0 10px; border-left:4px solid #257de0; padding-left:10px; }
h3 { font-size:15px; margin:18px 0 8px; }
.subtitle { color:var(--text-secondary); margin:0 0 18px; }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin:18px 0; }
.card { background:var(--surface-1); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }
.card .label { color:var(--text-secondary); font-size:12px; }
.card .value { font-size:22px; font-weight:600; margin-top:4px; }
.card .sub { color:var(--text-secondary); font-size:12px; }
.panel { background:var(--surface-1); border:1px solid var(--border); border-radius:10px; padding:10px 14px; margin:14px 0; }
.table-wrap { overflow-x:auto; max-height:560px; overflow-y:auto; }
table { border-collapse:collapse; width:100%; font-size:13px; }
th,td { padding:6px 10px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }
th { background:var(--surface-2); font-weight:600; position:sticky; top:0; z-index:1; }
td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; }
.muted { color:var(--text-secondary); }
code { background:var(--surface-2); padding:1px 4px; border-radius:4px; font-size:12px; }
.callout { background:#fff8e6; border:1px solid #f0d58c; border-radius:10px; padding:12px 16px; }
.caveat { background:#fff1f0; border:1px solid #f3b3ad; border-radius:10px; padding:12px 16px; }
ul { margin:6px 0 6px 18px; padding:0; } li { margin:4px 0; }
footer { margin-top:40px; color:var(--text-secondary); font-size:12px; }
"""


def generate_factor_report(research_dir: Path, cfg: Any | None = None) -> Path:
    """Build ``report.html`` for the primary factor from saved artifacts."""
    rd = Path(research_dir)
    summary = _read_json(rd / "factor_summary.json")
    meta = _read_json(rd / "metadata.json")
    factor_summary = summary.get("factors", {})
    cfg_factors = (summary.get("config") or {}).get("factors") or []
    primary_fid = cfg_factors[0].get("factor_id") if cfg_factors else ""
    if not primary_fid:
        factors_list = meta.get("factors") or []
        primary_fid = factors_list[0] if factors_list else (next(iter(factor_summary.keys())) if factor_summary else "")
    fs = factor_summary.get(primary_fid, {})
    lib_rows = summary.get("library_summary") or []
    lib = next((r for r in lib_rows if r.get("factor_id") == primary_fid), {})
    definition = fs.get("effective_definition") or next(
        (d for d in summary.get("factor_definitions", []) if d.get("factor_id") == primary_fid), {}
    )
    ic = _read_parquet(rd / "ic.parquet")
    if ic.height and "rank_ic" not in ic.columns:
        rk = _read_parquet(rd / "rank_ic.parquet")
        if rk.height:
            ic = ic.join(rk, on="date", how="left")
    q = _read_parquet(rd / "quantile_returns.parquet")
    qnav = _read_parquet(rd / "quantile_nav.parquet")
    decay = _read_parquet(rd / "factor_decay.parquet")
    ext = _read_parquet(rd / "extreme_groups.parquet")
    vbins = _read_parquet(rd / "extreme_value_bins.parquet")
    rcurve = _read_parquet(rd / "extreme_rank_curve.parquet")
    heat = _read_parquet(rd / "extreme_heatmap.parquet")
    scatter = _read_parquet(rd / "extreme_scatter.parquet")
    turnover = _read_parquet(rd / "turnover.parquet")
    stability = _read_parquet(rd / "stability.parquet")
    corr_pair = _read_parquet(rd / "correlation.parquet")
    yearly_rank = _read_parquet(rd / "yearly_rank_ic.parquet")
    fwd_samples = _read_parquet(rd / "forward_return_samples.parquet")
    dq = _read_json(rd / "factors" / primary_fid / "data_quality.json")
    if not dq:
        dq = _read_json(rd / "data_quality.json")
        if isinstance(dq.get("factors"), dict) and primary_fid in dq["factors"]:
            dq = dq["factors"][primary_fid]
    ic_cfg = fs.get("ic") or {}
    primary_h = int(ic_cfg.get("primary_horizon", 5))
    primary_groups = int((fs.get("config") or {}).get("quantiles", 10))
    pic = ic_cfg.get("primary_ic") or {}
    pric = ic_cfg.get("primary_rank_ic") or {}
    qkey = f"h{primary_h}_g{primary_groups}"
    qsum = (fs.get("quantile") or {}).get(qkey) or {}
    tmb = qsum.get("top_minus_bottom") or {}
    lo = (qsum.get("long_only_top") or {}).get("nav") or {}
    mono = qsum.get("monotonicity") or {}
    dq_sum = fs.get("data_quality_summary") or {}
    turnover_sum = fs.get("turnover") or {}
    fig_first = True
    charts: dict[str, str] = {}
    for name, f in (
        ("ic", _ic_chart(ic)),
        ("rank_ic", _rank_ic_chart(ic)),
        ("hist", _hist_chart(ic)),
        ("monthly_heat", _monthly_heatmap(ic, "ic", "IC 月度均值热力图")),
        ("monthly_heat_rank", _monthly_heatmap(ic, "rank_ic", "Rank IC 月度均值热力图")),
        ("quant_bar", _quantile_chart(q, primary_groups, primary_h)),
        ("quant_nav", _quantile_nav_chart(qnav, primary_groups, primary_h)),
        ("decay", _decay_chart(decay)),
        ("extreme", _extreme_chart(ext, primary_h)),
        ("top_curve", _top_curve_chart(rcurve)),
        ("extreme_heat", _extreme_heatmap(heat)),
        ("vbins", _value_bins_chart(vbins, primary_h)),
        ("scatter", _scatter_chart(scatter, primary_h)),
        ("yearly_rank", _yearly_ic_chart(yearly_rank, "mean_ic", "分年度 Rank IC")),
        ("stab_trend", _stability_chart(stability, "market_trend_regime")),
        ("stab_vol", _stability_chart(stability, "market_volatility_regime")),
        ("corr", _corr_heatmap(corr_pair)),
        ("turnover", _turnover_chart(turnover)),
    ):
        if f is None:
            charts[name] = ""
            continue
        charts[name] = _fig(f, name=name, first=fig_first)
        fig_first = False

    cards = f"""
  <div class="cards">
    <div class="card"><div class="label">IC 均值（{primary_h}日）</div><div class="value">{_num(pic.get('mean'), 4)}</div><div class="sub">ICIR {_num(pic.get('icir'), 3)} · 正比例 {_pct(pic.get('positive_pct'), 1)}</div></div>
    <div class="card"><div class="label">Rank IC 均值</div><div class="value">{_num(pric.get('mean'), 4)}</div><div class="sub">NW t {_num((pric.get('newey_west') or {}).get('t_stat'), 2)} · p {_num((pric.get('newey_west') or {}).get('p_value'), 4)}</div></div>
    <div class="card"><div class="label">Top-Bottom 平均收益</div><div class="value">{_pct(tmb.get('mean_forward_return'), 3)}</div><div class="sub">单调性 {_num(mono.get('spearman_group_index_vs_mean_return'), 3)} · {_esc(mono.get('direction', '-'))}</div></div>
    <div class="card"><div class="label">Top 组非重叠年化</div><div class="value">{_pct(lo.get('annualized_return'))}</div><div class="sub">Sharpe {_num(lo.get('sharpe'), 2)} · 最大回撤 {_pct(lo.get('max_drawdown'))}</div></div>
    <div class="card"><div class="label">单边换手率</div><div class="value">{_pct(turnover_sum.get('mean_one_way_turnover'), 1)}</div><div class="sub">{_esc(turnover_sum.get('rebalance_frequency', '-'))} 调仓 · 成本 {_pct(turnover_sum.get('annualized_cost_drag_est'), 2)}/年</div></div>
    <div class="card"><div class="label">数据覆盖率</div><div class="value">{_pct(dq_sum.get('coverage_of_bars_in_window'), 1)}</div><div class="sub">stale 行 {dq_sum.get('stale_rows', '-')} · 窗口 {_esc(fs.get('window_config', {}).get('window_mode', '-'))}</div></div>
  </div>"""

    # definition table
    def_rows = [
        ["factor_id", definition.get("factor_id", primary_fid)],
        ["display_name", definition.get("display_name", "")],
        ["category", definition.get("category", "")],
        ["formula", definition.get("formula", "")],
        ["direction", definition.get("direction", "")],
        ["parameters", json.dumps(definition.get("parameters", {}), ensure_ascii=False)],
        ["required_fields", ", ".join(definition.get("required_fields", []))],
        ["lookback / min_observations", f"{definition.get('lookback')} / {definition.get('min_observations')}"],
        ["version / implementation_hash", f"{definition.get('version')} / {definition.get('implementation_hash')}"],
        ["hypothesis", definition.get("hypothesis", "")],
        ["description", definition.get("description", "")],
        ["notes", definition.get("notes", "")],
    ]
    def_table = _table(["属性", "值"], def_rows, numeric_from=99)

    # coverage / data quality
    panel_meta = summary.get("panel") or {}
    cov_rows = [
        ["data_version", summary.get("data_version")],
        ["样本区间", f"{summary.get('window', {}).get('start')} .. {summary.get('window', {}).get('end')}"],
        ["交易日历（加载）", panel_meta.get("calendar_days")],
        ["分析窗口交易日", panel_meta.get("window_days")],
        ["预热交易日", panel_meta.get("warmup_days")],
        ["标签缓冲交易日", panel_meta.get("label_buffer_days")],
        ["股票数", panel_meta.get("symbols")],
        ["日线行数", panel_meta.get("bars_rows")],
        ["因子覆盖（窗口内 bar 占比）", _pct(dq_sum.get("coverage_of_bars_in_window"), 2)],
        ["stale 行数", dq_sum.get("stale_rows")],
        ["窗口跨度统计", json.dumps((dq.get("factor_computation") or {}).get("window_span_days", {}), ensure_ascii=False)],
        ["预处理", json.dumps((dq.get("preprocess") or {}), ensure_ascii=False)[:600]],
        ["市值中性化", "不可用" if not dq_sum.get("neutralization_market_cap_available") else "可用"],
        ["行业中性化", "不可用" if not dq_sum.get("neutralization_industry_available") else "可用"],
    ]
    cov_table = _table(["项目", "值"], cov_rows, numeric_from=99)

    ic_table_rows = []
    by_h = ic_cfg.get("by_horizon") or {}
    for h_str in sorted([k for k in by_h if k.startswith("h") and k[1:].isdigit()], key=lambda k: int(k[1:])):
        item = by_h[h_str]
        si = item.get("ic") or {}
        sr = item.get("rank_ic") or {}
        ic_table_rows.append([
            h_str[1:],
            _num(si.get("mean"), 4),
            _num(si.get("icir"), 3),
            _num(si.get("t_stat"), 2),
            _num((si.get("newey_west") or {}).get("t_stat"), 2),
            _num(sr.get("mean"), 4),
            _num(sr.get("icir"), 3),
            _num(sr.get("t_stat"), 2),
            _num((sr.get("newey_west") or {}).get("t_stat"), 2),
            _pct(sr.get("positive_pct"), 1),
        ])
    ic_table = _table(
        ["周期", "IC", "ICIR", "t", "NW t", "Rank IC", "RankICIR", "t", "NW t", "RankIC>0"],
        ic_table_rows,
    ) if ic_table_rows else _empty_note("IC 汇总不可用")
    ic_detail_rows = [
        ["IC 普通 t / p", f"{_num(pic.get('t_stat'), 3)} / {_num(pic.get('p_value'), 4)}"],
        ["IC 95% CI", f"{_num(pic.get('ci95_low'), 4)} .. {_num(pic.get('ci95_high'), 4)}"],
        ["IC NW t / p (lag)", f"{_num((pic.get('newey_west') or {}).get('t_stat'), 3)} / {_num((pic.get('newey_west') or {}).get('p_value'), 4)} (lag={(pic.get('newey_west') or {}).get('lag')})"],
        ["IC 非重叠 t / p / n", f"{_num((pic.get('non_overlap') or {}).get('t_stat'), 3)} / {_num((pic.get('non_overlap') or {}).get('p_value'), 4)} / {(pic.get('non_overlap') or {}).get('n')}"],
        ["Rank IC 普通 t / p", f"{_num(pric.get('t_stat'), 3)} / {_num(pric.get('p_value'), 4)}"],
        ["Rank IC NW t / p (lag)", f"{_num((pric.get('newey_west') or {}).get('t_stat'), 3)} / {_num((pric.get('newey_west') or {}).get('p_value'), 4)} (lag={(pric.get('newey_west') or {}).get('lag')})"],
        ["Rank IC 非重叠 t / p / n", f"{_num((pric.get('non_overlap') or {}).get('t_stat'), 3)} / {_num((pric.get('non_overlap') or {}).get('p_value'), 4)} / {(pric.get('non_overlap') or {}).get('n')}"],
        ["BH-FDR q (批量因子)", _num(lib.get("fdr_q_value_rank_ic"), 4)],
        ["Block Bootstrap", json.dumps(pric.get("block_bootstrap"), ensure_ascii=False) if pric.get("block_bootstrap") else "未启用"],
    ]
    ic_detail_table = _table(["统计量", "值"], ic_detail_rows, numeric_from=99)

    # quantile tables
    q_rows = []
    if q.height:
        subq = q.filter((pl.col("horizon") == primary_h) & (pl.col("n_groups") == primary_groups)).sort("quantile")
        for r in subq.to_dicts():
            q_rows.append([
                r.get("quantile"),
                _pct(r.get("mean_forward_return"), 3),
                _pct(r.get("median_forward_return"), 3),
                _num(r.get("avg_stocks_per_date"), 1),
                _pct(r.get("missing_returns_ratio"), 2),
                _pct(r.get("annualized_return"), 2),
                _pct(r.get("max_drawdown"), 2),
                _num(r.get("sharpe"), 2),
                _pct(r.get("win_rate"), 1),
                _pct(r.get("excess_vs_universe"), 3),
                _pct(r.get("turnover"), 2),
                _pct(r.get("future_delisted_ratio"), 2),
                _pct(r.get("st_ratio"), 2),
                _num(r.get("mean_price"), 2),
                _num(r.get("mean_amount"), 0),
                _num(r.get("mean_volatility"), 3),
                _pct(r.get("executable_ratio"), 2),
            ])
    q_table = _table(
        ["组", "均值", "中位数", "日均股票数", "缺失率", "年化(非重叠)", "最大回撤", "Sharpe", "胜率", "超额vs全市场", "组换手", "未来退市比", "ST比", "均价", "均成交额", "均波动", "可成交比"],
        q_rows,
    ) if q_rows else _empty_note("分组结果不可用")

    # extreme tables
    ext_rows = []
    if ext.height:
        for fam, fam_label in (
            ("cumulative_absolute_rank", "累计绝对排名"),
            ("exclusive_absolute_rank", "互斥绝对排名"),
            ("cumulative_percentile", "累计百分位"),
            ("exclusive_percentile", "互斥百分位"),
        ):
            sub = ext.filter((pl.col("band_family") == fam) & (pl.col("horizon") == primary_h))
            if sub.height == 0:
                continue
            for r in sub.to_dicts():
                ext_rows.append([
                    fam_label,
                    r.get("band"),
                    _num(r.get("n_obs"), 0),
                    _num(r.get("n_dates"), 0),
                    _pct(r.get("mean_forward_return"), 3),
                    _pct(r.get("median_forward_return"), 3),
                    _pct(r.get("prob_loss"), 2),
                    _pct(r.get("prob_below_-10pct"), 2),
                    _pct(r.get("prob_below_-20pct"), 2),
                    _pct(r.get("missing_returns_ratio"), 2),
                    _pct(r.get("future_delisted_ratio"), 2),
                    _pct(r.get("st_ratio"), 2),
                    _pct(r.get("st_unknown_ratio"), 2),
                    _pct(r.get("executable_ratio"), 2),
                    _pct(r.get("future_suspended_ratio"), 2),
                    _pct(r.get("recent_gap20_ratio"), 2),
                    _num(r.get("price_median"), 2),
                    _num(r.get("amount_median"), 0),
                    _num(r.get("volatility_mean"), 3),
                ])
    ext_table = _table(
        ["区间族", "区间", "观测数", "日期数", "均值", "中位", "亏损概率", "<-10%", "<-20%", "缺失率", "未来退市比", "ST比", "ST未知比", "可成交比", "未来停牌比", "近20日缺口比", "价格中位", "成交额中位", "波动率"],
        ext_rows,
    ) if ext_rows else _empty_note("极端分组结果不可用")

    nl = (fs.get("extreme") or {}).get("nonlinearity") or {}
    nl_rows = []
    for hk in sorted(nl, key=lambda x: int(x)):
        v = nl[hk]
        nl_rows.append([hk, v.get("relation"), _num(v.get("spearman_bin_vs_return"), 3), _num(v.get("linear_r2"), 3), _num(v.get("quadratic_r2"), 3), _num(v.get("quadratic_curvature"), 6), _pct(v.get("top_1_10_mean"), 3), _pct(v.get("rank_11_30_mean"), 3), str(v.get("extreme_tail_failure"))])
    nl_table = _table(["周期", "关系判定", "Spearman", "线性R²", "二次R²", "二次项", "Top1-10", "Rank11-30", "尾部失效"], nl_rows) if nl_rows else _empty_note("非线性分析不可用")

    # stability tables
    stab_table = _empty_note("稳定性结果不可用")
    if stability.height:
        rows = []
        for r in stability.to_dicts():
            rows.append([
                r.get("dimension"), r.get("bucket"), _num(r.get("n_dates"), 0), _num(r.get("n_obs"), 0),
                _num(r.get("ic_mean"), 4), _num(r.get("icir"), 3), _num(r.get("ic_t_stat"), 2),
                _pct(r.get("top_minus_bottom_mean"), 3), _pct(r.get("mean_forward_return"), 3),
                _pct(r.get("turnover_proxy"), 2), _pct(r.get("top_nav_annualized_return"), 2),
                _pct(r.get("top_nav_max_drawdown"), 2),
            ])
        stab_table = _table(["维度", "分组", "日期数", "观测数", "IC均值", "ICIR", "IC t", "Top-Bottom", "平均收益", "换手代理", "Top年化", "Top最大回撤"], rows)
    unavailable_rows = []
    for item in (fs.get("stability") or {}).get("unavailable_dimensions", []):
        unavailable_rows.append([item.get("dimension"), item.get("status", "unavailable"), item.get("reason", "")])
    unavail_table = _table(["维度", "状态", "原因"], unavailable_rows, numeric_from=99) if unavailable_rows else ""

    # turnover / cost tables
    to_compare = ((fs.get("turnover_compare") or {}).get("comparison")) or []
    to_rows = []
    for r in to_compare:
        to_rows.append([
            r.get("frequency"), r.get("n_rebalances"), _pct(r.get("mean_one_way_turnover"), 2),
            _num(r.get("rebalances_per_year_est"), 2), _num(r.get("annualized_turnover_est"), 2),
            _pct(r.get("annualized_cost_drag_est"), 2), _num(r.get("effective_holding_period_rebalances"), 2),
        ])
    to_table = _table(["调仓频率", "调仓次数", "单边换手", "年调仓次数", "年化换手", "年化成本", "有效持有期"], to_rows) if to_rows else _empty_note("换手对比不可用")
    decay_rows = []
    if decay.height:
        for r in decay.to_dicts():
            decay_rows.append([
                r.get("horizon"), _num(r.get("ic_mean"), 4), _num(r.get("rank_ic_mean"), 4),
                _pct(r.get("spread_top_minus_bottom"), 3), _num(r.get("factor_autocorrelation"), 4),
                _num(r.get("rank_autocorrelation"), 4), _num(r.get("turnover_one_way"), 3),
                _pct(r.get("annualized_cost_drag"), 3), _pct(r.get("annualized_turnover"), 1),
            ])
    decay_table = _table(["周期", "IC", "RankIC", "Top-Bottom", "因子自相关", "排序自相关", "换手率", "年化成本", "年化换手"], decay_rows) if decay_rows else _empty_note("衰减结果不可用")

    # forward return sample comparison
    smp_rows = []
    for r in fwd_samples.to_dicts():
        smp_rows.append([
            r.get("sample"), r.get("horizon"), r.get("return_mode"), _num(r.get("ic_mean"), 4),
            _num(r.get("rank_ic_mean"), 4), _num(r.get("ic_t_stat"), 2), r.get("n_dates"),
            _pct(r.get("mean_forward_return"), 3), _pct(r.get("missing_ratio"), 3),
        ])
    smp_table = _table(["样本口径", "周期", "收益口径", "IC", "RankIC", "IC t", "日期数", "平均收益", "缺失率"], smp_rows) if smp_rows else _empty_note("样本口径对比不可用")
    missing_rows = []
    missing = (dq.get("forward_return_missing") or {})
    for h_key in sorted(missing, key=lambda x: int(x)):
        ma = missing[h_key] or {}
        for year, yv in sorted((ma.get("by_year") or {}).items()):
            missing_rows.append([
                h_key, year, _num(yv.get("observations"), 0), _num(yv.get("valid"), 0),
                _pct(yv.get("missing_ratio"), 3), _num(yv.get("delisted_settled"), 0),
                _num(yv.get("suspended_at_target"), 0), _pct(ma.get("missing_ratio"), 3),
            ])
    missing_table = _table(["周期", "年份", "有bar观测", "有效收益", "缺失率(年)", "退市结算", "停牌缺bar", "缺失率(总)"], missing_rows) if missing_rows else _empty_note("缺失分析不可用")

    conclusions, limitations, next_steps = _build_conclusions(fs, lib)
    conclusions_html = "".join(f"<li>{_esc(x)}</li>" for x in conclusions)
    limitations_html = "".join(f"<li>{_esc(x)}</li>" for x in limitations)
    next_html = "".join(f"<li>{_esc(x)}</li>" for x in next_steps)

    # reproducibility
    rep_rows = [
        ["research_id", summary.get("research_id")],
        ["data_version", summary.get("data_version")],
        ["config_hash", summary.get("config_hash")],
        ["input_hash", summary.get("input_hash")],
        ["universe_hash", summary.get("universe_hash")],
        ["git commit", (meta.get("git") or {}).get("commit")],
        ["git dirty", (meta.get("git") or {}).get("working_tree_dirty")],
        ["elapsed_seconds", meta.get("elapsed_seconds")],
        ["peak_rss_bytes", meta.get("peak_rss_bytes")],
        ["timings", json.dumps(meta.get("timings", {}), ensure_ascii=False)],
        ["python / packages", json.dumps(meta.get("packages", {}), ensure_ascii=False)],
        ["window_config", json.dumps(fs.get("window_config", {}), ensure_ascii=False)],
        ["sample / return_mode", f"{ic_cfg.get('sample')} / {ic_cfg.get('return_mode')}"],
    ]
    rep_table = _table(["项目", "值"], rep_rows, numeric_from=99)

    def panel_html(key: str, fallback: str = "") -> str:
        c = charts.get(key, "")
        if c:
            return f'<div class="panel">{c}</div>'
        return f'<div class="panel">{_empty_note(fallback or "暂无数据")}</div>'

    html_text = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>quantlab 因子研究报告 — {_esc(primary_fid)} {_esc(summary.get('window', {}).get('start', ''))}..{_esc(summary.get('window', {}).get('end', ''))}</title>
<style>{_css()}</style>
</head>
<body>
<main>
  <h1>quantlab 因子研究报告 — {_esc(definition.get('display_name') or primary_fid)} <code>{_esc(primary_fid)}</code></h1>
  <p class="subtitle">样本区间 {_esc(summary.get('window', {}).get('start', ''))} 至 {_esc(summary.get('window', {}).get('end', ''))} · 主周期 {primary_h} 日 · 样本口径 <code>{_esc(ic_cfg.get('sample', ''))}</code> · 收益口径 <code>{_esc(ic_cfg.get('return_mode', ''))}</code> · research_id <code>{_esc(summary.get('research_id', ''))}</code> · 数据版本 <code>{_esc(summary.get('data_version', ''))}</code></p>
  {cards}
  <p class="callout"><strong>研究摘要。</strong>{_esc(summary.get('hypothesis') or '')} 当前因子在 {_esc(summary.get('window', {}).get('start', ''))}..{_esc(summary.get('window', {}).get('end', ''))} 的日均 Rank IC 为 {_num(pric.get('mean'), 4)}（NW t={_num((pric.get('newey_west') or {}).get('t_stat'), 2)}），10组 Top-Bottom 平均未来收益 {_pct(tmb.get('mean_forward_return'), 3)}，单调性 {_num(mono.get('spearman_group_index_vs_mean_return'), 3)}。本研究仅为历史数据研究记录，不构成投资建议。</p>
  <div class="caveat"><strong>口径提示。</strong>未来收益为评估结果，不进入因子或股票池构造；理论多空/分组统计与可交易组合口径不同；历史行业与流通市值不可用，未做市值/行业中性化回填；Phase 2 2016–2025 结果已被查看，2023–2025 非完全独立样本外集。</div>

  <h2>1. 因子定义与数学公式</h2>
  <div class="panel">{def_table}</div>

  <h2>2. 数据覆盖范围与数据质量</h2>
  <div class="panel">{cov_table}</div>

  <h2>3. 核心指标与 IC / Rank IC 分析</h2>
  {panel_html("ic", "IC 时间序列不可用")}
  {panel_html("rank_ic", "Rank IC 时间序列不可用")}
  <h3>各预测周期 IC 汇总</h3>
  <div class="panel">{ic_table}</div>
  <h3>重叠样本显著性修正（HAC / 非重叠 / Bootstrap）</h3>
  <div class="panel">{ic_detail_table}</div>
  {panel_html("hist", "IC 分布不可用")}
  {panel_html("monthly_heat", "月度 IC 热力图不可用")}
  {panel_html("monthly_heat_rank", "月度 Rank IC 热力图不可用")}

  <h2>4. 因子分组收益分析（分位数，按 factor direction 定向：组1=最不利端，G=最有利端）</h2>
  <div class="panel">{q_table}</div>
  {panel_html("quant_bar", "分组收益柱状图不可用")}
  {panel_html("quant_nav", "分组累计净值不可用")}
  <p class="muted">Tab 分组按经济方向定向（higher_is_better 用原值，lower_is_better 取相反数）；分组累计净值按每 {primary_h} 个交易日非重叠调仓构建；Top-Bottom 理论多空为平均未来收益差，非可交易净值。理论多空年化={_pct((tmb.get('theoretical_long_short_nav') or {}).get('annualized_return'))}，最大回撤={_pct((tmb.get('theoretical_long_short_nav') or {}).get('max_drawdown'))}。</p>

  <h2>5. 极端排名与非线性分析</h2>
  {panel_html("extreme", "极端分组图不可用")}
  <div class="panel">{ext_table}</div>
  {panel_html("top_curve", "Top-N 尾部曲线不可用")}
  {panel_html("extreme_heat", "排名区间年度热力图不可用")}
  <h3>因子值与未来收益关系</h3>
  {panel_html("vbins", "因子值分箱曲线不可用")}
  {panel_html("scatter", "散点图不可用")}
  <h3>非线性关系判定（不得预设结论）</h3>
  <div class="panel">{nl_table}</div>
  <p class="muted">区间族明确区分：累计区间（Top 1-10 包含于 Top 1-30 等）与互斥区间（Rank 1-10 与 Rank 11-30 不重叠）。未来退市/ST 等仅用于事后归因。</p>

  <h2>6. 因子衰减、换手率与交易成本</h2>
  {panel_html("decay", "衰减图不可用")}
  <div class="panel">{decay_table}</div>
  {panel_html("turnover", "换手率图不可用")}
  <div class="panel">{to_table}</div>
  <p class="muted">成本假设：{_esc(json.dumps((fs.get('decay') or {}).get('cost_assumption', {}), ensure_ascii=False))}；换手定义：单边换手 = 1 - |上一期∩本期| / max(|上一期|,1)。理论换手与成本为估算，不等同于组合回测。</p>

  <h2>7. 分年度表现与稳定性（市场环境、板块、上市年限、价格/成交额/波动分组）</h2>
  {panel_html("yearly_rank", "年度 Rank IC 不可用")}
  {panel_html("stab_trend", "市场趋势环境稳定性不可用")}
  {panel_html("stab_vol", "市场波动环境稳定性不可用")}
  <h3>全部稳定性拆分</h3>
  <div class="panel">{stab_table}</div>
  <h3>不可用维度（明确标注，不得以当前数据回填历史）</h3>
  <div class="panel">{unavail_table or _empty_note("无")}</div>

  <h2>8. 因子相关性与冗余分析</h2>
  {panel_html("corr", "相关性热力图需多因子研究")}
  <p class="muted">相关性定义为每日截面相关系数的均值；详见 <code>correlation_summary.json</code>、<code>correlation_incremental.parquet</code>。相同基础公式不同参数版本不应视为独立 Alpha 来源。</p>

  <h2>9. 缺失收益、退市偏差与样本选择</h2>
  <div class="panel">{smp_table}</div>
  <div class="panel">{missing_table}</div>
  <p class="muted">complete_case 仅保留未来收益存在的观测，会丢弃退市/停牌股票并造成样本选择偏差；delisting_adjusted 对终端退市按最后可得收盘结算（可配置 haircut），execution_aware 进一步考虑次日可成交、涨跌停、停牌、退市与往返成本。</p>

  <h2>10. 研究结论与局限</h2>
  <div class="panel"><strong>结论（仅基于本报告观察到的数值）：</strong><ul>{conclusions_html}</ul></div>
  <div class="panel caveat"><strong>研究局限：</strong><ul>{limitations_html}</ul></div>

  <h2>11. 后续研究建议</h2>
  <div class="panel"><ul>{next_html}</ul></div>

  <h2>12. 复现信息</h2>
  <div class="panel">{rep_table}</div>
  <footer>
    本报告由 <code>quantlab</code> Phase 3 因子研究平台根据已保存的 artifacts 自动生成；仅为研究记录，不构成投资建议。指标口径：IC 为每日截面 Pearson 相关，Rank IC 为平均秩的 Spearman 相关；年化因子 252 交易日；重叠未来收益的显著性需参考 HAC / 非重叠 / block bootstrap；分组累计净值使用非重叠调仓。因子/未来收益缺失均按记录原因统计，不视为干净。
  </footer>
</main>
</body>
</html>
"""
    out = rd / "report.html"
    out.write_text(html_text, encoding="utf-8")
    return out


def _extract_factor_detail(
    rd: Path, fid: str, primary_h: int, primary_groups: int = 10
) -> dict[str, Any]:
    """Pull small per-factor details embedded in the library overview."""
    detail: dict[str, Any] = {}
    fdir = rd / "factors" / fid
    summary = _read_json(fdir / "summary.json")
    if summary:
        definition = summary.get("effective_definition") or {}
        detail["formula"] = definition.get("formula")
        detail["description"] = definition.get("description")
        detail["hypothesis"] = definition.get("hypothesis")
        detail["required_fields"] = definition.get("required_fields")
        detail["parameters"] = definition.get("parameters")
        detail["lookback"] = definition.get("lookback")
        detail["min_observations"] = definition.get("min_observations")
        q = (summary.get("quantile") or {}).get(f"h{primary_h}_g{primary_groups}") or {}
        detail["quantile_groups_count"] = primary_groups
        groups = q.get("groups") or []
        detail["quantile_groups"] = [
            {"quantile": g.get("quantile"), "mean": g.get("mean_forward_return")} for g in groups
        ]
        nl = ((summary.get("extreme") or {}).get("nonlinearity") or {}).get(str(primary_h)) or {}
        detail["nonlinearity"] = nl.get("relation")
        detail["extreme_tail_failure"] = nl.get("extreme_tail_failure")
        detail["decay_peak_horizon"] = (summary.get("decay") or {}).get("peak_rank_ic_horizon_exploratory")
        detail["yearly_ic"] = summary.get("ic", {}).get("primary_rank_ic", {}).get("yearly_mean")
        detail["sample_comparison"] = {
            k: (v.get("rank_ic_mean")) for k, v in (summary.get("forward_return_sample_comparison") or {}).items()
        }
    return detail


def generate_factor_library_overview(research_dir: Path, cfg: Any | None = None) -> Path:
    """Build static interactive ``factor_library_overview.html``."""
    rd = Path(research_dir)
    lib = _read_parquet(rd / "library_summary.parquet")
    summary = _read_json(rd / "factor_summary.json")
    meta = _read_json(rd / "metadata.json")
    if lib.height == 0:
        (rd / "factor_library_overview.html").write_text(
            "<!DOCTYPE html><html lang='zh-CN'><meta charset='utf-8'><title>Factor Library Overview</title><body><p>无因子评价结果。</p></body></html>",
            encoding="utf-8",
        )
        return rd / "factor_library_overview.html"
    primary_h = int((summary.get("config") or {}).get("analysis", {}).get("primary_horizon", 5))
    primary_groups = int((summary.get("config") or {}).get("analysis", {}).get("quantiles", 10))
    records: list[dict[str, Any]] = []
    for r in lib.to_dicts():
        fid = r["factor_id"]
        rec = {k: (v if not isinstance(v, float) or math.isfinite(v) else None) for k, v in r.items()}
        rec["detail"] = _extract_factor_detail(rd, fid, primary_h, primary_groups)
        rec["detail_url"] = f"factors/{fid}/summary.json"
        records.append(rec)
    columns = list(lib.columns)
    payload = {
        "research_id": summary.get("research_id", meta.get("run_id")),
        "title": summary.get("title") or meta.get("title") or "Factor Library Overview",
        "data_version": summary.get("data_version"),
        "window": summary.get("window"),
        "primary_horizon": primary_h,
        "sample": (summary.get("config") or {}).get("analysis", {}).get("sample"),
        "return_mode": (summary.get("config") or {}).get("analysis", {}).get("return_mode"),
        "records": records,
        "columns": columns,
        "neutralization_availability": summary.get("neutralization_availability"),
        "limitations": summary.get("research_notes"),
    }
    payload_json = json.dumps(payload, ensure_ascii=False, default=str).replace("</", "<\\/")
    n_factors = len(records)
    categories = sorted({str(r.get("category")) for r in records if r.get("category")})
    n_sig = sum(1 for r in records if r.get("fdr_reject_5pct"))
    html_text = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>quantlab 因子库总览 — {_esc(payload['title'] or '')}</title>
<style>
{_css()}
.toolbar {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:14px 0; }}
.toolbar input, .toolbar select {{ padding:7px 10px; border:1px solid var(--border); border-radius:8px; font-size:13px; background:#fff; }}
.toolbar input[type=search] {{ min-width:260px; flex:1; }}
.badge {{ display:inline-block; padding:1px 8px; border-radius:999px; font-size:11px; background:#eef3fb; color:#1f5fa8; }}
.badge.sig {{ background:#e7f7ee; color:#1f8a4c; }}
.badge.fail {{ background:#fff1f0; color:#c0392b; }}
table.overview {{ font-size:12.5px; }}
table.overview th {{ cursor:pointer; user-select:none; white-space:nowrap; }}
table.overview th:hover {{ background:#eaf1fb; }}
table.overview td {{ white-space:nowrap; }}
table.overview td.wrap {{ white-space:normal; min-width:200px; max-width:360px; }}
table.overview tbody tr {{ cursor:pointer; }}
table.overview tbody tr:hover {{ background:#f0f6ff; }}
table.overview tbody tr.active {{ background:#e3efff; }}
#detail {{ position:sticky; bottom:0; }}
#detail .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:12px; }}
#detail .kv {{ font-size:13px; }}
#detail .kv b {{ color:var(--text-secondary); font-weight:500; }}
#qchart {{ display:flex; align-items:flex-end; gap:6px; height:130px; margin-top:8px; }}
#qchart .bar {{ flex:1; display:flex; flex-direction:column; justify-content:flex-end; align-items:center; font-size:10px; color:var(--text-secondary); }}
#qchart .bar i {{ display:block; width:100%; background:var(--series-1); border-radius:3px 3px 0 0; }}
#qchart .bar.neg i {{ background:#c0392b; }}
.summary-line {{ color:var(--text-secondary); font-size:13px; margin:4px 0 10px; }}
</style>
</head>
<body>
<main>
  <h1>quantlab 因子库总览 — {_esc(payload['title'] or '')}</h1>
  <p class="subtitle">research_id <code>{_esc(payload['research_id'] or '')}</code> · 区间 {_esc((payload.get('window') or {}).get('start', ''))}..{_esc((payload.get('window') or {}).get('end', ''))} · 主周期 {primary_h} 日 · 样本口径 <code>{_esc(payload.get('sample') or '')}</code> · 收益口径 <code>{_esc(payload.get('return_mode') or '')}</code> · data_version <code>{_esc(payload.get('data_version') or '')}</code></p>
  <div class="cards">
    <div class="card"><div class="label">因子数量</div><div class="value">{n_factors}</div><div class="sub">{len(categories)} 个类别</div></div>
    <div class="card"><div class="label">FDR 显著（RankIC NW p, BH 5%）</div><div class="value">{n_sig}</div><div class="sub">在 {n_factors} 个因子中校正多重检验</div></div>
    <div class="card"><div class="label">中性化</div><div class="value">不可用</div><div class="sub">历史市值 / 行业分类缺失</div></div>
    <div class="card"><div class="label">评价口径</div><div class="value">{_esc(str(payload.get('sample')))}</div><div class="sub">缺失/退市偏差见单因子报告</div></div>
  </div>
  <p class="callout">点击任意行查看因子定义与十分组收益；支持搜索、按类别过滤、点击表头排序。所有数值来自真实仓库数据与已保存 artifacts，仅为研究记录，不构成投资建议。相同基础公式不同参数版本不应视为独立 Alpha 来源。</p>
  <div class="toolbar">
    <input id="search" type="search" placeholder="搜索因子 / 类别 / 公式 / 假设 ...">
    <select id="category"><option value="">全部类别</option>{''.join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in categories)}</select>
    <select id="signal"><option value="">全部显著性</option><option value="yes">FDR 显著</option><option value="no">不显著</option></select>
    <label class="muted"><input type="checkbox" id="tailfail"> 仅极端尾部失效</label>
    <label class="muted"><input type="checkbox" id="mono"> 仅单调（|ρ|≥0.5）</label>
    <span id="count" class="muted"></span>
  </div>
  <div class="panel"><div class="table-wrap"><table class="overview" id="tbl"><thead></thead><tbody></tbody></table></div></div>
  <div class="panel" id="detail"><p class="muted">请选择一行查看因子详情。</p></div>
  <footer>由 quantlab Phase 3 因子研究平台生成 · 静态 HTML · 数据来源：本地版本化仓库 artifacts/research/{_esc(str(payload['research_id'] or ''))}</footer>
</main>
<script id="payload" type="application/json">{payload_json}</script>
<script>
const DATA = JSON.parse(document.getElementById('payload').textContent);
const COLS = [
  ["factor_id","因子"],
  ["category","类别"],
  ["display_name","名称"],
  ["coverage_of_bars_in_window","覆盖率"],
  ["ic_mean","IC均值"],
  ["rank_ic_mean","RankIC"],
  ["rank_icir","RankICIR"],
  ["rank_ic_t_stat","t"],
  ["rank_ic_nw_t_stat","NW t"],
  ["fdr_q_value_rank_ic","FDR q"],
  ["fdr_reject_5pct","显著"],
  ["group5_spread","5组多空"],
  ["group10_spread","10组多空"],
  ["group10_monotonicity","单调性"],
  ["long_only_top_annualized","Top年化"],
  ["long_only_top_max_drawdown","Top回撤"],
  ["turnover_one_way","换手"],
  ["annualized_cost_drag","年化成本"],
  ["peak_rank_ic_horizon","峰值周期"],
  ["half_life_rank_ic_days","半衰期(日)"],
  ["yearly_rank_ic_positive_pct","年度正比例"],
  ["nonlinearity_relation_h5","非线性"],
  ["extreme_tail_failure_h5","尾部失效"],
  ["formula","公式(截断)"],
];
const PCT_COLS = new Set(["coverage_of_bars_in_window","group5_spread","group10_spread","long_only_top_annualized","long_only_top_max_drawdown","turnover_one_way","annualized_cost_drag","yearly_rank_ic_positive_pct"]);
const state = {{ sortCol: "rank_ic_mean", sortDir: -1, selected: null }};
function esc(s) {{ return String(s === null || s === undefined ? "" : s).replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]); }}
function fmt(col, v) {{
  if (v === null || v === undefined || v === "") return "-";
  if (typeof v === "boolean") return v ? "是" : "否";
  if (typeof v === "number") {{
    if (!isFinite(v)) return "-";
    if (PCT_COLS.has(col)) return (v * 100).toFixed(2) + "%";
    if (col === "coverage_of_bars_in_window") return (v * 100).toFixed(1) + "%";
    if (col === "fdr_reject_5pct") return v ? "是" : "否";
    if (["ic_mean","rank_ic_mean","rank_ic_nw_t_stat","rank_ic_t_stat","fdr_q_value_rank_ic","group10_monotonicity"].includes(col)) return v.toFixed(4);
    if (["rank_icir","turnover_one_way"].includes(col)) return v.toFixed(3);
    return v.toFixed(2);
  }}
  return String(v);
}}
function getRecords() {{
  const q = document.getElementById('search').value.trim().toLowerCase();
  const cat = document.getElementById('category').value;
  const sig = document.getElementById('signal').value;
  const onlyTail = document.getElementById('tailfail').checked;
  const onlyMono = document.getElementById('mono').checked;
  let rows = DATA.records.filter(r => {{
    if (cat && r.category !== cat) return false;
    if (sig === "yes" && !r.fdr_reject_5pct) return false;
    if (sig === "no" && r.fdr_reject_5pct) return false;
    if (onlyTail && !r.extreme_tail_failure_h5) return false;
    if (onlyMono && !(typeof r.group10_monotonicity === "number" && Math.abs(r.group10_monotonicity) >= 0.5)) return false;
    if (q) {{
      const d = r.detail || {{}};
      const hay = [r.factor_id, r.display_name, r.category, r.formula, d.hypothesis, d.description].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});
  const col = state.sortCol, dir = state.sortDir;
  rows.sort((a, b) => {{
    let x = a[col], y = b[col];
    if (x === null || x === undefined) return 1;
    if (y === null || y === undefined) return -1;
    if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
    return String(x).localeCompare(String(y)) * dir;
  }});
  return rows;
}}
function render() {{
  const rows = getRecords();
  document.getElementById('count').textContent = `显示 ${{rows.length}} / ${{DATA.records.length}} 个因子`;
  const thead = document.querySelector('#tbl thead');
  thead.innerHTML = '<tr>' + COLS.map(([c, label]) => `<th data-col="${{c}}">${{esc(label)}}${{state.sortCol === c ? (state.sortDir > 0 ? ' ▲' : ' ▼') : ''}}</th>`).join('') + '</tr>';
  thead.querySelectorAll('th').forEach(th => th.addEventListener('click', () => {{
    const c = th.dataset.col;
    if (state.sortCol === c) state.sortDir = -state.sortDir; else {{ state.sortCol = c; state.sortDir = -1; }}
    render();
  }}));
  const tbody = document.querySelector('#tbl tbody');
  tbody.innerHTML = rows.map(r => {{
    const active = state.selected === r.factor_id ? ' class="active"' : '';
    return `<tr data-fid="${{esc(r.factor_id)}}"${{active}}>` + COLS.map(([c]) => {{
      if (c === "fdr_reject_5pct") return `<td><span class="badge ${{r[c] ? 'sig' : ''}}">${{r[c] ? '显著' : '否'}}</span></td>`;
      if (c === "extreme_tail_failure_h5") return `<td>${{r[c] === true ? '<span class="badge fail">是</span>' : (r[c] === false ? '否' : '-')}}</td>`;
      let text = fmt(c, r[c]);
      if (c === "formula") text = String(r[c] || "").slice(0, 46) + (String(r[c] || "").length > 46 ? "…" : "");
      const cls = c === "formula" ? ' class="wrap"' : "";
      return `<td${{cls}}>${{esc(text)}}</td>`;
    }}).join('') + '</tr>';
  }}).join('');
  tbody.querySelectorAll('tr').forEach(tr => tr.addEventListener('click', () => {{
    state.selected = tr.dataset.fid;
    render();
    renderDetail(DATA.records.find(r => r.factor_id === state.selected));
  }}));
}}
function barChart(groups) {{
  if (!groups || !groups.length) return '<p class="muted">（无分组数据）</p>';
  const vals = groups.map(g => g.mean === null || g.mean === undefined ? 0 : g.mean);
  const maxAbs = Math.max(...vals.map(v => Math.abs(v))) || 1;
  return '<div id="qchart">' + groups.map((g, i) => {{
    const v = vals[i];
    const h = Math.max(2, Math.round(Math.abs(v) / maxAbs * 100));
    return `<div class="bar ${{v < 0 ? 'neg' : ''}}" title="Q${{g.quantile}}: ${{(v * 100).toFixed(3)}}%"><span>${{(v * 100).toFixed(2)}}%</span><i style="height:${{h}}px"></i><span>Q${{g.quantile}}</span></div>`;
  }}).join('') + '</div>';
}}
function renderDetail(r) {{
  if (!r) return;
  const el = document.getElementById('detail');
  const d = r.detail || {{}};
  const nl = d.nonlinearity ? `${{d.nonlinearity}}${{d.extreme_tail_failure ? ' · 极端尾部失效' : ''}}` : "-";
  el.innerHTML = `
    <h3 style="margin-top:4px">${{esc(r.factor_id)}} — ${{esc(r.display_name || '')}} <span class="badge">${{esc(r.category || '')}}</span> ${{r.fdr_reject_5pct ? '<span class="badge sig">FDR 显著</span>' : ''}}</h3>
    <div class="grid">
      <div class="kv"><b>公式：</b><code>${{esc(d.formula || r.formula || '')}}</code><br><b>方向：</b>${{esc(r.direction || '')}} · <b>输入：</b>${{esc((d.required_fields || []).join(", "))}}<br><b>参数：</b>${{esc(JSON.stringify(d.parameters || {{}}))}} · <b>回看/最小观测：</b>${{esc(d.lookback)}} / ${{esc(d.min_observations)}}</div>
      <div class="kv"><b>假设：</b>${{esc(d.hypothesis || '-')}}<br><b>描述：</b>${{esc(d.description || '-')}}</div>
      <div class="kv"><b>IC / RankIC：</b>${{fmt("ic_mean", r.ic_mean)}} / ${{fmt("rank_ic_mean", r.rank_ic_mean)}} · <b>NW t：</b>${{fmt("rank_ic_nw_t_stat", r.rank_ic_nw_t_stat)}} · <b>FDR q：</b>${{fmt("fdr_q_value_rank_ic", r.fdr_q_value_rank_ic)}}<br><b>10组多空：</b>${{fmt("group10_spread", r.group10_spread)}} · <b>单调性：</b>${{fmt("group10_monotonicity", r.group10_monotonicity)}}<br><b>Top组年化/回撤：</b>${{fmt("long_only_top_annualized", r.long_only_top_annualized)}} / ${{fmt("long_only_top_max_drawdown", r.long_only_top_max_drawdown)}}<br><b>换手 / 年化成本：</b>${{fmt("turnover_one_way", r.turnover_one_way)}} / ${{fmt("annualized_cost_drag", r.annualized_cost_drag)}}<br><b>非线性：</b>${{esc(nl)}} · <b>峰值周期：</b>${{esc(r.peak_rank_ic_horizon)}} 日 · <b>半衰期：</b>${{fmt("half_life_rank_ic_days", r.half_life_rank_ic_days)}} 日</div>
    </div>
    <div style="margin-top:10px"><b>分组平均未来收益（${{DATA.primary_horizon}} 日，${{d.quantile_groups_count || 10}} 组，升序 Q1→Q${{d.quantile_groups_count || 10}}，Q${{d.quantile_groups_count || 10}}=最有利端）：</b></div>
    ${{barChart(d.quantile_groups)}}
    <p class="muted">完整结果：<code>${{esc(r.detail_url || '')}}</code>；样本口径对照：${{esc(JSON.stringify(d.sample_comparison || {{}}))}}</p>`;
}}
['search','category','signal'].forEach(id => document.getElementById(id).addEventListener('input', render));
['tailfail','mono'].forEach(id => document.getElementById(id).addEventListener('change', render));
render();
</script>
</body>
</html>
"""
    out = rd / "factor_library_overview.html"
    out.write_text(html_text, encoding="utf-8")
    return out
