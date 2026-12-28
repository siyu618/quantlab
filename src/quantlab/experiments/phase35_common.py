"""Shared helpers for Phase 3.5 experiment matrix, attribution and reporting."""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

ART = Path("/Users/zhiyutian/quantlab/artifacts")
DATA = Path("/Users/zhiyutian/quantlab/data")
EXP_DIR = ART / "experiments" / "phase3_5"
OVERLAY_PATH = ART / "research" / "phase3_5" / "remediation" / "float_shares_remediated.parquet"


def write_json(path: Path | str, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )
    tmp.replace(p)


def clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return clean(obj.tolist())
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    return obj


def active_return_metrics(daily: pl.DataFrame) -> dict[str, Any]:
    """Active return / tracking error / IR vs gross equal-weight benchmark NAV."""
    if daily is None or daily.height < 3:
        return {}
    nav = daily["nav"].to_numpy().astype(np.float64)
    ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
    idx = daily["benchmark_index_nav"]
    r_s = np.diff(nav) / np.where(nav[:-1] > 0, nav[:-1], np.nan)
    r_b = np.diff(ew) / np.where(ew[:-1] > 0, ew[:-1], np.nan)
    ok = np.isfinite(r_s) & np.isfinite(r_b)
    out: dict[str, Any] = {}
    if ok.sum() > 5:
        ex = r_s[ok] - r_b[ok]
        ann_ex = float(np.mean(ex) * 252.0)
        te = float(np.std(ex, ddof=1) * math.sqrt(252.0))
        out.update(
            {
                "active_annualized_return_vs_ew": ann_ex,
                "tracking_error_vs_ew": te,
                "information_ratio_vs_ew": (ann_ex / te) if te > 0 else None,
                "hit_rate_vs_ew_daily": float(np.mean(ex > 0)),
            }
        )
    idx_vals = idx.to_numpy() if idx is not None else None
    if idx_vals is not None and len(idx_vals) > 3:
        # pandas/polars nulls may come as None
        arr = np.array([np.nan if v is None else float(v) for v in idx_vals], dtype=np.float64)
        ok2 = np.isfinite(arr) & (arr > 0)
        if ok2.sum() > 3:
            ri = np.diff(arr) / np.where(arr[:-1] > 0, arr[:-1], np.nan)
            oki = np.isfinite(ri) & np.isfinite(r_s)
            if oki.sum() > 5:
                exi = r_s[oki] - ri[oki]
                ann_exi = float(np.mean(exi) * 252.0)
                tei = float(np.std(exi, ddof=1) * math.sqrt(252.0))
                out.update(
                    {
                        "active_annualized_return_vs_index": ann_exi,
                        "tracking_error_vs_index": tei,
                        "information_ratio_vs_index": (ann_exi / tei) if tei > 0 else None,
                    }
                )
    return out


def summarize_backtest(
    run_id: str,
    group: str,
    label: str,
    result: Any,
    *,
    extra: dict[str, Any] | None = None,
    nav_dir: Path | str | None = None,
) -> dict[str, Any]:
    m = result.metrics
    info = result.info or {}
    daily = result.daily
    active = active_return_metrics(daily)
    yearly = result.yearly_returns or {}
    pos_years = None
    if isinstance(yearly, dict) and yearly:
        strat_yr = yearly.get("strategy") if isinstance(yearly.get("strategy"), dict) else yearly
        if isinstance(strat_yr, dict):
            vals = []
            for v in strat_yr.values():
                if isinstance(v, dict):
                    v = v.get("return", v.get("nav_return"))
                if isinstance(v, (int, float)):
                    vals.append(float(v))
            if vals:
                pos_years = sum(1 for v in vals if v > 0)
    row = {
        "run_id": run_id,
        "group": group,
        "label": label,
        "metrics": {
            k: m.get(k)
            for k in (
                "cumulative_return",
                "annualized_return",
                "annualized_volatility",
                "sharpe",
                "sortino",
                "calmar",
                "max_drawdown",
                "final_nav",
                "total_costs",
                "turnover_annualized",
                "avg_position_count",
                "avg_cash_weight",
                "n_trades",
            )
        },
        "active_metrics": active,
        "yearly_returns": yearly,
        "positive_years": pos_years,
        "selection": info.get("selection"),
        "cost_model": info.get("cost_model"),
        "rejected_order_count": info.get("rejected_order_count"),
        "rejection_reasons": info.get("rejection_reasons"),
        "corporate_actions": info.get("corporate_actions"),
        "execution_capacity": info.get("execution_capacity"),
        "elapsed_seconds": (info.get("timings") or {}).get("total"),
        "benchmark_metrics": result.benchmark_metrics,
        "comparison": result.comparison,
    }
    if extra:
        row.update(extra)
    # save compact nav
    if nav_dir is not None and daily is not None and daily.height:
        nd = Path(nav_dir)
        nd.mkdir(parents=True, exist_ok=True)
        cols = ["date", "nav", "benchmark_ew_nav"]
        for c in (
            "benchmark_index_nav",
            "commission",
            "stamp_duty",
            "transfer_fee",
            "slippage_cost",
            "traded_notional",
            "n_positions",
            "cash_weight",
            "position_weight",
            "dividend_cash",
            "trade_count",
            "rejected_order_count",
            "realized_pnl",
            "drawdown",
        ):
            if c in daily.columns:
                cols.append(c)
        daily.select(cols).write_parquet(nd / f"{run_id}.parquet")
    return clean(row)


def index_metrics(store: Any, symbol: str, start: dt.date, end: dt.date) -> dict[str, Any]:
    """Price-index metrics from warehouse index_bars (excludes dividends)."""
    from quantlab.data.portal import DataPortal

    portal = DataPortal(store)
    df = portal.index_bars(symbol, start, end).sort("date")
    if df is None or df.height < 3:
        return {"symbol": symbol, "error": "no index bars"}
    closes = df["close"].to_numpy().astype(np.float64)
    dates = df["date"].to_list()
    ok = np.isfinite(closes) & (closes > 0)
    closes = closes[ok]
    dates = [d for d, k in zip(dates, ok, strict=True) if k]
    r = np.diff(closes) / closes[:-1]
    years = max((dates[-1] - dates[0]).days / 365.25, 1e-6)
    cum = float(closes[-1] / closes[0] - 1.0)
    ann = float((closes[-1] / closes[0]) ** (1.0 / years) - 1.0)
    vol = float(np.std(r, ddof=1) * math.sqrt(252.0))
    nav = closes / closes[0]
    peak = np.maximum.accumulate(nav)
    mdd = float(np.min(nav / peak - 1.0))
    yearly: dict[str, float] = {}
    by_year: dict[int, list[int]] = {}
    for i, d in enumerate(dates):
        by_year.setdefault(d.year, []).append(i)
    for y, idxs in sorted(by_year.items()):
        if len(idxs) >= 2 or y in by_year:
            base_i = idxs[0]
            # use previous year's last close if available
            prev = [i for i in range(base_i) if dates[i].year < y]
            start_i = prev[-1] if prev else idxs[0]
            yearly[str(y)] = float(closes[idxs[-1]] / closes[start_i] - 1.0)
    return {
        "symbol": symbol,
        "start_date": str(dates[0]),
        "end_date": str(dates[-1]),
        "n_days": len(dates),
        "cumulative_return": cum,
        "annualized_return": ann,
        "annualized_volatility": vol,
        "sharpe": (ann / vol) if vol > 0 else None,
        "max_drawdown": mdd,
        "positive_years": sum(1 for v in yearly.values() if v > 0),
        "yearly_returns": yearly,
        "note": "Price index (000905 CSI500 / 000852 CSI1000) excludes dividends; historical simulation benchmark only.",
    }
