"""Probe the installed AKShare version and record live interface observations.

This is a verification tool, not part of the production pipeline. It:

1. records the installed AKShare version, Python version and function
   signatures/docstrings,
2. calls each endpoint the provider relies on (through ``AKShareProvider`` and
   a few direct raw calls for alternatives) with small parameters,
3. writes a Markdown report (default ``docs/AKSHARE_PROBE.md``) plus JSON,
   including columns, shapes, date ranges, sample rows, call status and exact
   error text for anything that failed.

Usage:
    uv run python scripts/probe_akshare.py
    uv run python scripts/probe_akshare.py --include-slow   # also stock_info_a_code_name
"""

from __future__ import annotations

import argparse
import datetime as dt
import inspect
import json
import platform
import sys
from pathlib import Path
from typing import Any

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quantlab.providers.akshare_provider import AKShareProvider  # noqa: E402
from quantlab.providers.call import RateLimiter, RetryConfig  # noqa: E402
from quantlab.timeutil import now_iso  # noqa: E402

USED_FUNCTIONS = [
    "calendar_trade_date_hist_sina",
    "stock_info_sh_name_code",
    "stock_info_sz_name_code",
    "stock_info_bj_name_code",
    "stock_info_a_code_name",
    "stock_info_sh_delist",
    "stock_info_sz_delist",
    "stock_info_sz_change_name",
    "stock_info_change_name",
    "stock_zh_a_hist_sina",
    "stock_zh_a_hist_tx",
    "stock_zh_a_hist_em",
    "fund_etf_hist_sina",
    "fund_etf_hist_em",
    "fund_etf_dividend_sina",
    "fund_etf_spot_em",
    "fund_etf_category_sina",
    "fund_etf_dividend_sina",
    "stock_history_dividend_detail",
    "stock_fhps_detail_em",
    "stock_dividend_cninfo",
    "index_zh_daily_sina",
    "index_zh_daily_tx",
    "index_zh_daily_em",
    "index_zh_hist_em",
    "stock_tfp_em",
    "stock_calendar_suspend_baidu",
    "stock_zt_pool_em",
    "stock_zt_pool_dtgc_em",
    "stock_zh_a_st_em",
    "stock_info_change_name",
]


def _jsonable(value: Any) -> Any:
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, float):
        return value
    return value


def _frame_summary(frame: pl.DataFrame, sample_rows: int = 3) -> dict[str, Any]:
    out: dict[str, Any] = {
        "rows": frame.height,
        "columns": frame.columns,
        "sample_rows": _jsonable(frame.head(sample_rows).to_dicts()),
    }
    date_cols = [
        c
        for c, dtype in frame.schema.items()
        if dtype in (pl.Date, pl.Datetime) or "date" in c.lower() or "日期" in c
    ]
    for c in date_cols[:3]:
        try:
            series = frame[c].drop_nulls()
            if series.len():
                out[f"min_{c}"] = str(series.min())
                out[f"max_{c}"] = str(series.max())
        except Exception:  # noqa: BLE001 - probe only
            pass
    return out


def _record_from_fetch(name: str, description: str, result, params: dict[str, Any]) -> dict[str, Any]:
    calls = [
        {
            "function": c.function,
            "params": _jsonable(c.params),
            "status": c.status,
            "rows": c.rows,
            "latency_s": c.latency_s,
            "error": c.error,
            "note": c.note,
        }
        for c in result.calls
    ]
    raw_cols = [r.frame.columns for r in result.raws]
    return {
        "name": name,
        "description": description,
        "params": _jsonable(params),
        "complete": result.complete,
        "standard": _frame_summary(result.standard),
        "raw_columns": raw_cols,
        "calls": calls,
        "gaps": [{"code": g.code, "message": g.message} for g in result.gaps],
    }


def _record_direct_call(
    provider: AKShareProvider,
    *,
    name: str,
    description: str,
    function: str,
    params: dict[str, Any],
    allow_retry: bool = True,
) -> dict[str, Any]:
    fn = getattr(provider.ak, function)
    retry = provider.retry if allow_retry else RetryConfig(
        max_attempts=1, rate_limit_max_attempts=1, base_delay=0.5, rate_limit_base_delay=1.0
    )
    original_retry = provider.retry
    provider.retry = retry
    try:
        res = provider._call(
            dataset="probe",
            function=function,
            params=params,
            fn=lambda: fn(**params),
            note=description,
        )
    finally:
        provider.retry = original_retry
    out: dict[str, Any] = {
        "name": name,
        "description": description,
        "params": _jsonable(params),
        "call": {
            "function": function,
            "status": res.call.status,
            "rows": res.call.rows,
            "latency_s": res.call.latency_s,
            "error": res.call.error,
        },
    }
    if res.raw is not None:
        out["frame"] = _frame_summary(res.raw.frame)
    return out


def run_probes(*, include_slow: bool, min_interval: float) -> dict[str, Any]:
    import akshare

    provider = AKShareProvider(
        retry=RetryConfig(
            max_attempts=2,
            base_delay=1.0,
            rate_limit_max_attempts=1,
            rate_limit_base_delay=1.0,
        ),
        limiter=RateLimiter(min_interval_s=min_interval),
    )

    signatures: list[dict[str, Any]] = []
    for name in USED_FUNCTIONS:
        fn = getattr(akshare, name, None)
        if fn is None:
            signatures.append({"function": name, "exists": False})
            continue
        try:
            sig = str(inspect.signature(fn))
        except Exception as exc:  # noqa: BLE001
            sig = f"<unavailable: {exc}>"
        doc_lines = (inspect.getdoc(fn) or "").strip().splitlines()
        signatures.append(
            {
                "function": name,
                "exists": True,
                "signature": sig,
                "doc": " | ".join(doc_lines[:5])[:400],
            }
        )

    probes: list[dict[str, Any]] = []

    def _add_probe(entry: dict[str, Any]) -> None:
        probes.append(entry)
        print(f"[probe] {entry['name']} rows={entry['standard']['rows']}", flush=True)

    _add_probe(
        _record_from_fetch(
            "trade_calendar",
            "Trading calendar via provider",
            provider.get_trade_calendar(),
            {},
        )
    )
    _add_probe(
        _record_from_fetch(
            "stock_list",
            "Current A-share list from SSE main/STAR + SZSE A + BSE",
            provider.get_stock_list(),
            {},
        )
    )
    _add_probe(
        _record_from_fetch(
            "delistings",
            "Delisted companies from SSE + SZSE",
            provider.get_delistings(),
            {},
        )
    )
    _add_probe(
        _record_from_fetch(
            "stock_bars:600519",
            "Unadjusted daily bars for stock 600519",
            provider.get_stock_bars("600519", dt.date(2024, 1, 2), dt.date(2024, 2, 1)),
            {"symbol": "600519", "start": "2024-01-02", "end": "2024-02-01"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "adj_factors:600519",
            "Multiplicative hfq factor events for stock 600519",
            provider.get_adj_factors("600519"),
            {"symbol": "600519"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "etf_bars:510300",
            "Unadjusted daily bars for ETF 510300",
            provider.get_etf_bars("510300", dt.date(2024, 1, 2), dt.date(2024, 1, 10)),
            {"symbol": "510300", "start": "2024-01-02", "end": "2024-01-10"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "etf_dividends:510300",
            "Cumulative cash dividends for ETF 510300",
            provider.get_etf_dividends("510300"),
            {"symbol": "510300"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "stock_dividends:600519",
            "Stock cash dividends and bonus/transfer shares (Sina detail, per-10-share -> per-share)",
            provider.get_stock_dividends("600519"),
            {"symbol": "600519"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "stock_bars:000005_delisted",
            "Unadjusted daily bars for a delisted stock (000005, delisted 2024-04-26) — Sina serves it",
            provider.get_stock_bars("000005", dt.date(2015, 1, 1), dt.date(2026, 12, 23)),
            {"symbol": "000005", "start": "2015-01-01", "end": "2026-12-23"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "stock_bars:920000_bj",
            "Unadjusted daily bars for a Beijing Stock Exchange symbol (920000)",
            provider.get_stock_bars("920000", dt.date(2015, 1, 1), dt.date(2026, 12, 23)),
            {"symbol": "920000", "start": "2015-01-01", "end": "2026-12-23"},
        )
    )
    for idx_sym, idx_desc in [
        ("000001", "SSE Composite (上证指数, sh000001)"),
        ("000300", "CSI 300 (沪深300)"),
        ("000905", "CSI 500 (中证500)"),
        ("000852", "CSI 1000 (中证1000)"),
        ("399006", "ChiNext Index (创业板指, sz399006)"),
    ]:
        _add_probe(
            _record_from_fetch(
                f"index_bars:{idx_sym}",
                f"Index daily bars for {idx_desc}",
                provider.get_index_bars(idx_sym, dt.date(2024, 1, 2), dt.date(2024, 1, 10)),
                {"symbol": idx_sym, "start": "2024-01-02", "end": "2024-01-10"},
            )
        )
    _add_probe(
        _record_from_fetch(
            "etf_bars:510500",
            "Unadjusted daily bars for CSI 500 ETF (510500)",
            provider.get_etf_bars("510500", dt.date(2024, 1, 2), dt.date(2024, 1, 10)),
            {"symbol": "510500", "start": "2024-01-02", "end": "2024-01-10"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "etf_dividends:510500",
            "Cumulative cash dividends for 510500 (zero-cumulative placeholder rows filtered)",
            provider.get_etf_dividends("510500"),
            {"symbol": "510500"},
        )
    )
    _add_probe(
        _record_from_fetch(
            "st_status",
            "Historical ST intervals from SZSE short-name changes (SZ only)",
            provider.get_st_status(),
            {},
        )
    )
    _add_probe(
        _record_from_fetch(
            "suspensions",
            "Eastmoney suspension table (date filter checked)",
            provider.get_suspensions(),
            {},
        )
    )
    _add_probe(
        _record_from_fetch(
            "limit_status:recent+old",
            "Limit-up/down pools for a recent date and an old date",
            provider.get_limit_status([dt.date(2026, 12, 23), dt.date(2026, 12, 1)]),
            {"dates": ["2026-12-23", "2026-12-01"]},
        )
    )

    direct: list[dict[str, Any]] = []
    # Documented alternative/additional endpoints and observed failures.
    direct.append(
        _record_direct_call(
            provider,
            name="stock_info_a_code_name",
            description="Combined A-share code/name list (18 exchange requests; slow)",
            function="stock_info_a_code_name",
            params={},
            allow_retry=False,
        )
        if include_slow
        else {
            "name": "stock_info_a_code_name",
            "description": "Skipped (pass --include-slow); observed 5584 rows in an earlier manual probe on 2026-12-24 taking ~40-57s.",
            "skipped": True,
        }
    )
    direct.append(
        _record_direct_call(
            provider,
            name="stock_zh_a_hist_em",
            description="Eastmoney stock daily bars (raw) — alternative source",
            function="stock_zh_a_hist_em",
            params={
                "symbol": "600519",
                "period": "daily",
                "start_date": "20240102",
                "end_date": "20240201",
                "adjust": "",
            },
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="fund_etf_hist_em:hfq",
            description="Eastmoney ETF bars with adjust='hfq' — observed additive for 510300",
            function="fund_etf_hist_em",
            params={
                "symbol": "510300",
                "period": "daily",
                "start_date": "20240102",
                "end_date": "20241231",
                "adjust": "hfq",
            },
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="index_zh_hist_em",
            description="Eastmoney index daily bars — alternative source",
            function="index_zh_hist_em",
            params={
                "symbol": "000300",
                "period": "daily",
                "start_date": "20240102",
                "end_date": "20240201",
            },
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="stock_tfp_em:20240102",
            description="Eastmoney suspension table with a historical date (loose trailing-window result)",
            function="stock_tfp_em",
            params={"date": "20240102"},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="stock_info_sz_change_name",
            description="SZSE short-name change table (input for ST intervals)",
            function="stock_info_sz_change_name",
            params={"symbol": "简称变更"},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="stock_calendar_suspend_baidu:20240102",
            description="Baidu per-date suspension calendar (A-share rows filterable)",
            function="stock_calendar_suspend_baidu",
            params={"date": "20240102"},
            allow_retry=False,
        )
    )

    direct.append(
        _record_direct_call(
            provider,
            name="stock_history_dividend_detail:600519",
            description="Sina per-symbol dividend/bonus history (input for stock_dividends)",
            function="stock_history_dividend_detail",
            params={"symbol": "600519", "indicator": "分红"},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="stock_zh_a_st_em",
            description="Current ST/*ST snapshot only (no dates -> cannot be used as historical ST state)",
            function="stock_zh_a_st_em",
            params={},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="stock_info_change_name:600519",
            description="Sina former names (undated list -> cannot reconstruct dated ST intervals for SH)",
            function="stock_info_change_name",
            params={"symbol": "600519"},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="index_zh_daily_sina:sh932000",
            description="CSI 2000 via Sina — observed KeyError('date')",
            function="index_zh_daily_sina",
            params={"symbol": "sh932000"},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="index_zh_daily_tx:sh932000",
            description="CSI 2000 via Tencent — observed empty response",
            function="index_zh_daily_tx",
            params={"symbol": "sh932000", "start_date": "20240101", "end_date": "20241231"},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="index_zh_daily_em:csi932000",
            description="CSI 2000 via Eastmoney — observed SSLError/rate limit in this environment",
            function="index_zh_daily_em",
            params={"symbol": "csi932000", "start_date": "20240101", "end_date": "20241231"},
            allow_retry=False,
        )
    )
    direct.append(
        _record_direct_call(
            provider,
            name="fund_etf_category_sina",
            description="Sina ETF list used to verify major broad-based ETF liquidity/names",
            function="fund_etf_category_sina",
            params={"symbol": "ETF基金"},
            allow_retry=False,
        )
    )

    return {
        "meta": {
            "probed_at": now_iso(),
            "akshare_version": getattr(akshare, "__version__", "unknown"),
            "akshare_file": getattr(akshare, "__file__", "unknown"),
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "probe_parameters": {"include_slow": include_slow, "min_interval": min_interval},
        },
        "signatures": signatures,
        "probes": probes,
        "direct_probes": direct,
    }


def _fmt_calls(calls: list[dict[str, Any]]) -> str:
    lines = []
    for c in calls:
        err = f" — error: `{c['error']}`" if c.get("error") else ""
        note = f" (note: {c['note']})" if c.get("note") else ""
        lines.append(
            f"`{c['function']}` params=`{json.dumps(c['params'], ensure_ascii=False)}` "
            f"status={c['status']} rows={c['rows']}{err}{note}"
        )
    return "<br>".join(lines) if lines else "-"


def render_markdown(data: dict[str, Any]) -> str:
    meta = data["meta"]
    lines: list[str] = []
    lines.append("# AKShare live probe observations")
    lines.append("")
    lines.append(
        "Generated by `uv run python scripts/probe_akshare.py`. This file records what the "
        "installed AKShare version and its live endpoints actually returned in this environment; "
        "interfaces were **not** written from memory. Re-run the script after upgrading AKShare."
    )
    lines.append("")
    lines.append("## Environment")
    lines.append("")
    lines.append(f"- Probed at (UTC): `{meta['probed_at']}`")
    lines.append(f"- AKShare version: `{meta['akshare_version']}` (`{meta['akshare_file']}`)")
    lines.append(f"- Python: `{meta['python_version']}` on `{meta['platform']}`")
    lines.append(f"- Probe parameters: `{json.dumps(meta['probe_parameters'])}`")
    lines.append("")
    lines.append("## Observed function signatures")
    lines.append("")
    lines.append("| function | signature | doc (first lines) |")
    lines.append("|---|---|---|")
    for s in data["signatures"]:
        if not s.get("exists"):
            lines.append(f"| `{s['function']}` | **MISSING in this version** | |")
        else:
            sig = s["signature"].replace("|", "\\|")
            doc = s["doc"].replace("|", "\\|")
            lines.append(f"| `{s['function']}` | `{sig}` | {doc} |")
    lines.append("")
    lines.append("## Provider-level dataset probes")
    lines.append("")
    for p in data["probes"]:
        lines.append(f"### {p['name']}")
        lines.append("")
        lines.append(f"{p['description']}. Params: `{json.dumps(p['params'], ensure_ascii=False)}`")
        lines.append("")
        std = p["standard"]
        lines.append(f"- complete: `{p['complete']}`")
        lines.append(f"- standardized rows: **{std['rows']}**")
        lines.append(f"- standardized columns: `{std['columns']}`")
        range_bits = [
            f"{k}={v}" for k, v in std.items() if k.startswith("min_") or k.startswith("max_")
        ]
        if range_bits:
            lines.append(f"- observed date range: {', '.join(f'`{b}`' for b in range_bits)}")
        lines.append(f"- raw columns: `{p['raw_columns']}`")
        lines.append(f"- upstream calls: {_fmt_calls(p['calls'])}")
        if p["gaps"]:
            lines.append("- gaps recorded: " + "; ".join(f"`{g['code']}`: {g['message']}" for g in p["gaps"]))
        lines.append("")
        lines.append("Sample standardized rows (first 3):")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(std["sample_rows"], ensure_ascii=False, indent=2, default=str))
        lines.append("```")
        lines.append("")
    lines.append("## Direct endpoint probes (alternatives / gap evidence)")
    lines.append("")
    lines.append("| probe | function | params | status | rows | observed range | error |")
    lines.append("|---|---|---|---|---|---|---|")
    for d in data["direct_probes"]:
        if d.get("skipped"):
            lines.append(f"| {d['name']} | - | - | skipped | - | - | {d['description']} |")
            continue
        call = d["call"]
        frame = d.get("frame", {})
        range_bits = [
            f"{k}={v}" for k, v in frame.items() if k.startswith("min_") or k.startswith("max_")
        ]
        err = (call.get("error") or "").replace("|", "\\|")
        lines.append(
            f"| {d['name']} | `{call['function']}` | `{json.dumps(d['params'], ensure_ascii=False)}` | "
            f"{call['status']} | {call['rows']} | {', '.join(range_bits) or '-'} | {err or '-'} |"
        )
    lines.append("")
    lines.append("### Direct probe samples")
    lines.append("")
    for d in data["direct_probes"]:
        if d.get("skipped") or "frame" not in d:
            continue
        frame = d["frame"]
        lines.append(f"#### {d['name']}")
        lines.append("")
        lines.append(f"{d['description']}. Columns: `{frame['columns']}`")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(frame["sample_rows"], ensure_ascii=False, indent=2, default=str))
        lines.append("```")
        lines.append("")
    lines.append("## Key observations and gaps (as observed on the probe date)")
    lines.append("")
    lines.append(
        "- Function names in AKShare 1.20.94 differ from older releases: `stock_zh_a_hist_em`, "
        "`calendar_trade_date_hist_sina`, `index_zh_hist_em` (the shorter aliases no longer exist)."
    )
    lines.append(
        "- `fund_etf_hist_sina` returns full unadjusted history and ignores date ranges; "
        "`fund_etf_hist_em` accepts dates/adjust."
    )
    lines.append(
        "- `stock_zh_a_hist_sina(adjust='hfq-factor')` returns an event table (date, hfq_factor) "
        "for stocks; hfq price = raw price * latest factor with effective_date <= trade_date."
    )
    lines.append(
        "- `fund_etf_dividend_sina` returns cumulative dividends per share; per-event dividend is "
        "the consecutive difference. Sina's `hfq.js` is additive for ETFs, matching Eastmoney hfq."
    )
    lines.append(
        "- `stock_tfp_em` returns one record per security over a variable trailing window around "
        "the requested date (e.g. 14 rows for date=20261224, 977 rows for date=20240102); it is not "
        "a complete point-in-time suspension history."
    )
    lines.append(
        "- `stock_zt_pool_em` / `stock_zt_pool_dtgc_em` only retain recent trading days; older "
        "dates return empty or `ValueError('跌停股池只能获取最近 30 个交易日的数据')`."
    )
    lines.append(
        "- Historical ST status is only reconstructable for Shenzhen from "
        "`stock_info_sz_change_name('简称变更')`; no dated SH/BJ ST history exists in AKShare."
    )
    lines.append(
        "- Eastmoney push2his rate-limits aggressively (`Push2RateLimitError`); the provider "
        "uses Sina primary endpoints for bars/factors/dividends and records fallbacks."
    )
    lines.append(
        "- `stock_zh_a_hist_sina` serves delisted stocks (verified 000005, 600290, 300104) and "
        "Beijing Stock Exchange symbols (verified 920000, 430047) by symbol; some BJ/NEEQ legacy "
        "rows have all-zero OHLC and are preserved + flagged by validation."
    )
    lines.append(
        "- `stock_history_dividend_detail(symbol, indicator='分红')` returns implemented/planned "
        "cash dividends and bonus/transfer shares in per-10-share units (`派息`, `送股`, `转增`); "
        "`stock_fhps_detail_em(symbol)` is a per-symbol fallback. Both are converted to per-share."
    )
    lines.append(
        "- 中证2000 (932000) is unavailable in this environment: Sina raises KeyError('date'), "
        "Tencent returns empty, Eastmoney fails with SSLError/rate limit (`index_zh_daily_em` / "
        "`index_zh_hist_em`). The other five benchmark indices work via Sina, and Tencent "
        "`index_zh_daily_tx` is now a fallback with amount/turnover fields."
    )
    lines.append(
        "- `fund_etf_dividend_sina` returns zero-cumulative placeholder rows for some ETFs "
        "(510500: 2015-04-15, 2022-08-26, 2022-08-29 with 累计分红=0.0); rows with no positive "
        "increment are dropped as non-events."
    )
    lines.append(
        "- `stock_zh_a_st_em` is a current-only ST snapshot and `stock_info_change_name` is an "
        "undated former-name list: neither can provide dated SH/BJ ST history, so the SH/BJ "
        "historical ST gap remains (never substituted with current names)."
    )
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-md", default="docs/AKSHARE_PROBE.md")
    parser.add_argument("--output-json", default="artifacts/probe/akshare_probe.json")
    parser.add_argument("--min-interval", type=float, default=1.0)
    parser.add_argument("--include-slow", action="store_true")
    parser.add_argument(
        "--render-only-from-json",
        action="store_true",
        help="Re-render the Markdown from an existing JSON probe file without network calls.",
    )
    args = parser.parse_args()

    if args.render_only_from_json:
        data = json.loads(Path(args.output_json).read_text(encoding="utf-8"))
    else:
        data = run_probes(include_slow=args.include_slow, min_interval=args.min_interval)
    md_path = Path(args.output_md)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown(data), encoding="utf-8")
    json_path = Path(args.output_json)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(f"AKShare {data['meta']['akshare_version']}: wrote {md_path} and {json_path}")


if __name__ == "__main__":
    main()
