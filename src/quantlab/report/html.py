"""Standalone Plotly HTML report built from saved backtest artifacts.

The report is generated from files on disk (``metrics.json``, ``daily.parquet``,
``trades.parquet``, ``dividends.parquet``) so ``quantlab report generate`` can
rebuild it without re-running the backtest.

Visual conventions: one y-axis per subplot (no dual axes), two categorical
colours (strategy = blue, buy-and-hold = orange) validated for lightness and
colour-vision separation, legends on every multi-series chart, and the metrics
table as the accessible table view.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
import polars as pl
from plotly.subplots import make_subplots

from quantlab.errors import QuantlabError
from quantlab.storage.store import DataStore

SERIES_1 = "#257de0"  # strategy (blue)
SERIES_2 = "#f47230"  # buy-and-hold (orange)
SERIES_3 = "#00b894"  # position weight / auxiliary (aqua)
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e6e6e6"


def _esc(value: Any) -> str:
    return html.escape(str(value))


def _pct(x: float, digits: int = 2) -> str:
    return f"{x * 100:.{digits}f}%"


def _num(x: float, digits: int = 2) -> str:
    return f"{x:,.{digits}f}"


def _ratio(x: float, digits: int = 3) -> str:
    return f"{x:.{digits}f}"


def _base_layout(fig: go.Figure, height: int, title: str) -> None:
    fig.update_layout(
        title={"text": title, "x": 0, "font": {"size": 16, "color": TEXT_PRIMARY}},
        height=height,
        template="plotly_white",
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font={"color": TEXT_PRIMARY, "size": 12},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        margin={"l": 60, "r": 24, "t": 80, "b": 48},
        hovermode="x unified",
    )
    fig.update_xaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})
    fig.update_yaxes(gridcolor=GRID, linecolor=GRID, tickfont={"color": TEXT_SECONDARY})


def _nav_chart(daily: pl.DataFrame, initial_capital: float) -> go.Figure:
    dates = daily["date"].to_list()
    nav = [float(v) for v in daily["nav"].to_list()]
    bench = [float(v) for v in daily["benchmark_nav"].to_list()]
    dd = [float(v) for v in daily["drawdown"].to_list()]
    bdd = [float(v) for v in daily["benchmark_drawdown"].to_list()]
    nav_n = [v / initial_capital for v in nav]
    bench_n = [v / initial_capital for v in bench]

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.66, 0.34],
        vertical_spacing=0.08,
        subplot_titles=("NAV indexed to initial capital (1.0 = 100% of starting cash)", "Drawdown"),
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=nav_n,
            name="MA timing strategy",
            line={"color": SERIES_1, "width": 2},
            hovertemplate="%{x|%Y-%m-%d}<br>Strategy %{y:.4f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=bench_n,
            name="Buy & hold (same costs)",
            line={"color": SERIES_2, "width": 2},
            hovertemplate="%{x|%Y-%m-%d}<br>Buy & hold %{y:.4f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=dd,
            name="Strategy drawdown",
            line={"color": SERIES_1, "width": 1.5},
            fill="tozeroy",
            fillcolor="rgba(37,125,224,0.15)",
            hovertemplate="%{x|%Y-%m-%d}<br>Strategy DD %{y:.2%}<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=bdd,
            name="Buy & hold drawdown",
            line={"color": SERIES_2, "width": 1.5},
            fill="tozeroy",
            fillcolor="rgba(244,114,48,0.12)",
            hovertemplate="%{x|%Y-%m-%d}<br>B&H DD %{y:.2%}<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_yaxes(tickformat=".0%", title_text="Drawdown", row=2, col=1)
    fig.update_yaxes(title_text="Index", row=1, col=1)
    _base_layout(fig, 600, "Strategy vs buy-and-hold NAV and drawdown")
    return fig


def _price_chart(
    daily: pl.DataFrame, trades: pl.DataFrame, ma_window: int
) -> go.Figure:
    dates = daily["date"].to_list()
    close = [float(v) for v in daily["close"].to_list()]
    ma = [float(v) if v is not None else None for v in daily["ma"].to_list()]
    weight = [float(v) * 100.0 for v in daily["position_weight"].to_list()]

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.68, 0.32],
        vertical_spacing=0.08,
        subplot_titles=(
            f"Raw close, adjusted-close MA{ma_window} (for signal) and trade executions",
            "Strategy exposure (% of NAV in position)",
        ),
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=close,
            name="Raw close (unadjusted)",
            line={"color": SERIES_1, "width": 2},
            hovertemplate="%{x|%Y-%m-%d}<br>Close %{y:.3f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=ma,
            name=f"MA{ma_window} of total-return adjusted close",
            line={"color": SERIES_2, "width": 1.5, "dash": "dot"},
            hovertemplate="%{x|%Y-%m-%d}<br>MA %{y:.3f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    if trades.height:
        buys = trades.filter(pl.col("side") == "BUY")
        sells = trades.filter(pl.col("side") == "SELL")
        if buys.height:
            fig.add_trace(
                go.Scatter(
                    x=buys["date"].to_list(),
                    y=buys["exec_price"].to_list(),
                    mode="markers",
                    name="BUY (next open)",
                    marker={
                        "symbol": "triangle-up",
                        "size": 11,
                        "color": SERIES_3,
                        "line": {"color": "#ffffff", "width": 2},
                    },
                    customdata=buys["shares"].to_list(),
                    hovertemplate="%{x|%Y-%m-%d}<br>BUY %{customdata:,} units @ %{y:.3f}<extra></extra>",
                ),
                row=1,
                col=1,
            )
        if sells.height:
            fig.add_trace(
                go.Scatter(
                    x=sells["date"].to_list(),
                    y=sells["exec_price"].to_list(),
                    mode="markers",
                    name="SELL (next open)",
                    marker={
                        "symbol": "triangle-down",
                        "size": 11,
                        "color": "#ee7fac",
                        "line": {"color": "#ffffff", "width": 2},
                    },
                    customdata=sells["shares"].to_list(),
                    hovertemplate="%{x|%Y-%m-%d}<br>SELL %{customdata:,} units @ %{y:.3f}<extra></extra>",
                ),
                row=1,
                col=1,
            )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=weight,
            name="Exposure",
            line={"color": SERIES_1, "width": 1.5},
            fill="tozeroy",
            fillcolor="rgba(37,125,224,0.15)",
            hovertemplate="%{x|%Y-%m-%d}<br>Exposure %{y:.1f}%<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_yaxes(title_text="Price (CNY)", row=1, col=1)
    fig.update_yaxes(title_text="Exposure %", range=[0, 105], row=2, col=1)
    _base_layout(fig, 620, "Price, moving average, trades and exposure")
    return fig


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


def build_report_html(
    metrics_payload: dict[str, Any],
    daily: pl.DataFrame,
    trades: pl.DataFrame,
    benchmark_trades: pl.DataFrame,
    dividends: pl.DataFrame,
) -> str:
    config = metrics_payload["config"]
    m = metrics_payload["metrics"]
    b = metrics_payload["benchmark_metrics"]
    comp = metrics_payload["comparison"]
    info = metrics_payload.get("info", {})
    notes = metrics_payload.get("notes", [])
    sources = metrics_payload.get("data_sources", [])
    initial = float(config["initial_capital"])

    fig_nav = _nav_chart(daily, initial)
    fig_price = _price_chart(daily, trades, int(config["ma_window"]))
    chart_nav = fig_nav.to_html(
        full_html=False,
        include_plotlyjs=True,
        div_id="nav-chart",
        config={"displaylogo": False, "responsive": True},
    )
    chart_price = fig_price.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id="price-chart",
        config={"displaylogo": False, "responsive": True},
    )

    metric_rows_spec = [
        ("Final NAV", lambda x: _num(x["final_nav"])),
        ("Cumulative return", lambda x: _pct(x["cumulative_return"])),
        ("Annualized return", lambda x: _pct(x["annualized_return"])),
        ("Annualized volatility", lambda x: _pct(x["annualized_volatility"])),
        ("Sharpe ratio (rf = 0 unless configured)", lambda x: _ratio(x["sharpe"])),
        ("Max drawdown", lambda x: _pct(x["max_drawdown"])),
        ("Exposure (share of days invested)", lambda x: _pct(x["exposure"])),
        ("Turnover (total traded notional / avg NAV)", lambda x: _ratio(x["turnover"])),
        ("Turnover (annualized)", lambda x: _ratio(x["turnover_annualized"])),
        (
            "Trades",
            lambda x: f"{int(x['trade_count'])} (buys {int(x['buy_count'])}, sells {int(x['sell_count'])})",
        ),
        ("Total commission (CNY)", lambda x: _num(x["total_commission"])),
        ("Total stamp duty (CNY)", lambda x: _num(x["total_stamp_duty"])),
        ("Total slippage cost (CNY)", lambda x: _num(x["total_slippage_cost"])),
        ("Cash dividends received (CNY)", lambda x: _num(x["dividends_received"])),
    ]
    metric_rows = [[name, fn(m), fn(b)] for name, fn in metric_rows_spec]
    metrics_table = _table(
        ["Metric", "MA timing strategy", "Buy & hold (same costs)"], metric_rows
    )

    trade_rows = []
    for row in trades.to_dicts():
        trade_rows.append(
            [
                str(row["date"]),
                str(row["signal_date"]) if row["signal_date"] is not None else "-",
                str(row["side"]),
                f"{int(row['shares']):,}",
                _num(row["open_price"], 3),
                _num(row["exec_price"], 3),
                _num(row["notional"]),
                _num(row["commission"]),
                _num(row["stamp_duty"]),
                _num(row["slippage_cost"]),
                _num(row["cash_after"]),
                str(row["reason"]),
            ]
        )
    trades_table = (
        _table(
            [
                "Date",
                "Signal date",
                "Side",
                "Shares",
                "Open",
                "Exec price",
                "Notional",
                "Commission",
                "Stamp duty",
                "Slippage cost",
                "Cash after",
                "Reason",
            ],
            trade_rows,
        )
        if trade_rows
        else '<p class="muted">No trades were executed in this window.</p>'
    )

    div_rows = []
    for row in dividends.to_dicts():
        div_rows.append(
            [
                str(row["date"]),
                str(row["portfolio"]),
                f"{int(row['shares']):,}",
                _num(row["dividend_per_share"], 4),
                _num(row["gross_amount"]),
                _num(row["tax"]),
                _num(row["net_amount"]),
            ]
        )
    dividends_table = (
        _table(
            ["Ex-date", "Portfolio", "Shares held", "Dividend / unit", "Gross CNY", "Tax CNY", "Net CNY"],
            div_rows,
        )
        if div_rows
        else '<p class="muted">No dividend events credited in this window.</p>'
    )

    source_items = []
    for s in sources:
        calls = ", ".join(
            f"{c['function']}({json.dumps(c['params'], ensure_ascii=False, sort_keys=True)}) "
            f"[{c['status']}, {c['rows']} rows]"
            for c in s.get("calls", [])[:5]
        )
        source_items.append(
            "<li>"
            f"<strong>{_esc(s['dataset'])}</strong> ({_esc(s['partition_key'])}): "
            f"{int(s['rows']):,} rows, {_esc(s['min_date'])}..{_esc(s['max_date'])}, "
            f"provider {_esc(s['provider'])}, sha256 <code>{_esc(str(s['sha256'])[:16])}…</code>, "
            f"updated {_esc(s['updated_at'])}<br><span class='muted'>calls: {_esc(calls)}</span>"
            "</li>"
        )
    notes_html = (
        "<ul>" + "".join(f"<li>{_esc(n)}</li>" for n in notes) + "</ul>"
        if notes
        else '<p class="muted">None.</p>'
    )
    gaps_html = (
        "<ul>"
        + "".join(
            f"<li><strong>{_esc(g['dataset'])}/{_esc(g['code'])}</strong>: {_esc(g['message'])}</li>"
            for g in metrics_payload.get("gaps", [])
        )
        + "</ul>"
        if metrics_payload.get("gaps")
        else '<p class="muted">See <code>quantlab data status</code> for the recorded data gaps.</p>'
    )

    config_rows = [
        ["Symbol", f"{config['symbol']} ({config['asset_type']})"],
        ["Strategy", f"Close > MA{config['ma_window']} of total-return adjusted close; otherwise cash"],
        ["Signal / execution", "Signal after close of t → executed at open of t+1"],
        ["Window", f"{config['start_date']} .. {config['end_date']} ({info.get('window_trading_days', '-')} trading days)"],
        ["Initial capital", f"CNY {_num(initial)}"],
        ["Commission", f"{config['commission_rate'] * 10000:.2f} bps (min CNY {_num(config['min_commission'])})"],
        ["Stamp duty (sell)", f"{config['stamp_duty_rate'] * 10000:.2f} bps"],
        ["Slippage", f"{config['slippage_bps']:.2f} bps per side (adverse)"],
        ["Lot size", f"{config['lot_size']} units"],
        ["Dividend tax", f"{config['dividend_tax_rate'] * 100:.2f}%"],
        ["Warm-up", f"{config['warmup_calendar_days']} calendar days loaded before start"],
        ["Config hash", metrics_payload.get("config_hash", "")],
        ["Input hash", metrics_payload.get("input_hash", "")],
        ["Data version", metrics_payload.get("data_version", "")],
        ["Run ID", metrics_payload.get("run_id", "")],
        ["Created", metrics_payload.get("created_at", "")],
    ]
    config_table = _table(["Setting", "Value"], config_rows, numeric_from=99)

    cmp_card = (
        f"Strategy cumulative return {_pct(m['cumulative_return'])} vs buy & hold "
        f"{_pct(b['cumulative_return'])} (excess {_pct(comp['cumulative_return_excess'])}); "
        f"max drawdown {_pct(m['max_drawdown'])} vs {_pct(b['max_drawdown'])}; "
        f"Sharpe {_ratio(m['sharpe'])} vs {_ratio(b['sharpe'])}."
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>quantlab backtest report — {_esc(config['symbol'])} {_esc(config['start_date'])}..{_esc(config['end_date'])}</title>
<style>
:root {{
  --surface-1: #ffffff;
  --surface-2: #f6f7f9;
  --text-primary: {TEXT_PRIMARY};
  --text-secondary: {TEXT_SECONDARY};
  --series-1: {SERIES_1};
  --series-2: {SERIES_2};
  --border: #e2e5e9;
}}
body {{
  margin: 0; background: var(--surface-2); color: var(--text-primary);
  font: 14px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
}}
main {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 60px; }}
h1 {{ font-size: 24px; margin: 0 0 6px; }}
h2 {{ font-size: 18px; margin: 32px 0 10px; }}
h3 {{ font-size: 15px; margin: 18px 0 8px; }}
.subtitle {{ color: var(--text-secondary); margin: 0 0 18px; }}
.cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin: 18px 0; }}
.card {{ background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }}
.card .label {{ color: var(--text-secondary); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
.card .value {{ font-size: 24px; font-weight: 600; margin-top: 4px; }}
.card .sub {{ color: var(--text-secondary); font-size: 12px; }}
.panel {{ background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; margin: 14px 0; }}
.table-wrap {{ overflow-x: auto; }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
th, td {{ padding: 6px 10px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
th {{ background: var(--surface-2); font-weight: 600; }}
td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
.muted {{ color: var(--text-secondary); }}
code {{ background: var(--surface-2); padding: 1px 4px; border-radius: 4px; font-size: 12px; }}
.callout {{ background: #fff8e6; border: 1px solid #f0d58c; border-radius: 10px; padding: 12px 16px; }}
ul {{ margin: 6px 0 6px 18px; padding: 0; }}
li {{ margin: 4px 0; }}
footer {{ margin-top: 40px; color: var(--text-secondary); font-size: 12px; }}
</style>
</head>
<body>
<main>
  <h1>quantlab backtest report — {_esc(config['symbol'])}</h1>
  <p class="subtitle">MA{_esc(config['ma_window'])} timing strategy vs buy-and-hold · {_esc(config['start_date'])} to {_esc(config['end_date'])} · run <code>{_esc(metrics_payload.get('run_id', ''))}</code></p>

  <div class="cards">
    <div class="card"><div class="label">Strategy cumulative return</div><div class="value">{_pct(m['cumulative_return'])}</div><div class="sub">buy &amp; hold {_pct(b['cumulative_return'])}</div></div>
    <div class="card"><div class="label">Annualized return</div><div class="value">{_pct(m['annualized_return'])}</div><div class="sub">buy &amp; hold {_pct(b['annualized_return'])}</div></div>
    <div class="card"><div class="label">Max drawdown</div><div class="value">{_pct(m['max_drawdown'])}</div><div class="sub">buy &amp; hold {_pct(b['max_drawdown'])}</div></div>
    <div class="card"><div class="label">Sharpe ratio</div><div class="value">{_ratio(m['sharpe'])}</div><div class="sub">buy &amp; hold {_ratio(b['sharpe'])}</div></div>
  </div>

  <p class="callout"><strong>Summary.</strong> {_esc(cmp_card)} Phase 1 research validation only — not investment advice. See data provenance and gaps below before interpreting results.</p>

  <h2>Performance</h2>
  <div class="panel">{chart_nav}</div>

  <h2>Price, signal and executions</h2>
  <div class="panel">{chart_price}</div>

  <h2>Metrics</h2>
  <div class="panel">{metrics_table}</div>

  <h2>Trade log ({trades.height} trades)</h2>
  <div class="panel">{trades_table}</div>

  <h2>Dividends credited ({dividends.height} events)</h2>
  <div class="panel">{dividends_table}</div>

  <h2>Configuration &amp; reproducibility</h2>
  <div class="panel">{config_table}</div>

  <h2>Data provenance</h2>
  <div class="panel"><ul>{''.join(source_items) or '<li class="muted">No provenance found.</li>'}</ul></div>

  <h2>Notes</h2>
  <div class="panel">{notes_html}</div>

  <h2>Recorded data gaps</h2>
  <div class="panel">{gaps_html}</div>

  <footer>
    {_esc(metrics_payload.get('disclaimer', ''))}<br>
    Metrics conventions: annualization uses 252 trading days; Sharpe uses daily NAV returns with sample std (ddof=1); max drawdown seeds the running peak with initial capital; turnover = traded notional / average NAV.
  </footer>
</main>
</body>
</html>
"""


def generate_report(store: DataStore, run_id: str, output_path: Path | None = None) -> Path:
    """Regenerate the HTML report from saved backtest artifacts."""
    row = store.db.get_backtest_run(run_id)
    if not row:
        raise QuantlabError(f"backtest run {run_id!r} not found in metadata database")
    artifacts_dir = Path(row["artifacts_dir"])
    if not artifacts_dir.exists():
        raise QuantlabError(f"artifacts directory for {run_id} is missing: {artifacts_dir}")
    metrics_path = artifacts_dir / "metrics.json"
    if not metrics_path.exists():
        raise QuantlabError(f"missing metrics.json for run {run_id}: {metrics_path}")
    payload = json.loads(metrics_path.read_text(encoding="utf-8"))
    payload.setdefault("gaps", store.db.list_gaps())
    daily = pl.read_parquet(artifacts_dir / "daily.parquet")
    trades = pl.read_parquet(artifacts_dir / "trades.parquet")
    bench_path = artifacts_dir / "benchmark_trades.parquet"
    benchmark_trades = (
        pl.read_parquet(bench_path)
        if bench_path.exists()
        else pl.DataFrame(schema={"date": pl.Date})
    )
    div_path = artifacts_dir / "dividends.parquet"
    dividends = (
        pl.read_parquet(div_path)
        if div_path.exists()
        else pl.DataFrame(
            schema={
                "date": pl.Date,
                "portfolio": pl.String,
                "shares": pl.Int64,
                "dividend_per_share": pl.Float64,
                "gross_amount": pl.Float64,
                "tax": pl.Float64,
                "net_amount": pl.Float64,
            }
        )
    )
    html_text = build_report_html(payload, daily, trades, benchmark_trades, dividends)
    out = output_path or (artifacts_dir / "report.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    store.db.update_backtest_report_path(run_id, str(out))
    return out
