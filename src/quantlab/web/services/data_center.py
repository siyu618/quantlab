"""Data center service: warehouse metadata, datasets, quality, read-only market query.

All warehouse access is read-only: metadata from ``data/meta.sqlite`` (SQLite
read-only) and Parquet files read with Polars.  Market bar queries are
backend-filtered and paginated for a single symbol/date range — the 12M-row
stock_bars dataset is never loaded wholesale into the browser.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

from quantlab.web.config import clean_number
from quantlab.web.serializers.common import (
    envelope,
    page_meta,
    paginate,
    sanitize_deep,
    sanitize_text,
)
from quantlab.web.services.context import read_warehouse_meta
from quantlab.web.sqlite_ro import ro_connection, table_exists

SOURCE = "data/meta.sqlite + data/standardized Parquet (read-only)"
SYMBOL_RE = re.compile(r"^[0-9]{6}$")
INDEX_SYMBOL_RE = re.compile(r"^[0-9]{6}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DATASET_GROUPS = {
    "stock_bars": "Market Prices", "index_bars": "Market Prices", "etf_bars": "Market Prices",
    "trade_calendar": "Reference", "stock_list": "Reference", "delistings": "Reference",
    "stock_dividends": "Corporate Actions", "adj_factors": "Corporate Actions", "etf_dividends": "Corporate Actions",
    "share_capital": "Market Cap", "float_shares_daily": "Market Cap",
    "industry_csrc": "Industry", "industry_sw": "Industry",
    "suspensions": "Trading Status", "st_status": "Trading Status", "limit_status": "Trading Status",
    "trading_status_history": "Trading Status", "name_changes": "Reference", "index_constituents": "Reference",
}
DATASET_LABELS = {
    "stock_bars": "A-share daily bars / A股日线",
    "index_bars": "Index daily bars / 指数日线",
    "trade_calendar": "Trading calendar / 交易日历",
    "stock_dividends": "Stock dividends / 股票分红 (corporate actions)",
    "adj_factors": "Adjustment factors / 复权因子 (corporate actions)",
    "etf_bars": "ETF daily bars / ETF日线",
    "etf_dividends": "ETF dividends / ETF分红",
    "share_capital": "Share capital / 股本 (market cap)",
    "float_shares_daily": "Float shares daily / 流通股本 (market cap)",
    "industry_csrc": "CSRC industry / 证监会行业",
    "industry_sw": "SW industry / 申万行业",
    "stock_list": "Stock list / 股票列表",
    "delistings": "Delistings / 退市列表",
    "suspensions": "Suspensions / 停牌",
    "st_status": "ST status / ST状态 (SZ covered; SH/BJ unknown)",
    "limit_status": "Limit status / 涨跌停",
    "trading_status_history": "Trading status history / 交易状态历史",
    "name_changes": "Name changes / 名称变更",
    "index_constituents": "Index constituents / 指数成分",
}


def _read_extended_meta(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_data_center_meta(ctx)

    def loader() -> dict[str, Any]:
        meta = read_warehouse_meta(ctx.mode_ctx.meta_db)
        out: dict[str, Any] = {"warehouse": meta, "validation_reports": [], "gaps": [], "data_versions": [], "runs": [], "jobs": [], "latency_providers": [], "latency_sources": [], "checkpoint_status": {}, "run_errors": []}
        db = ctx.mode_ctx.meta_db
        if not db.exists():
            return out
        try:
            with ro_connection(db, snapshot=True) as con:
                tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "validation_reports" in tables:
                    for r in con.execute("SELECT validation_id, created_at, status, errors, warnings FROM validation_reports ORDER BY created_at DESC").fetchall():
                        out["validation_reports"].append({"validation_id": r["validation_id"], "created_at": r["created_at"], "status": r["status"], "errors": int(r["errors"]), "warnings": int(r["warnings"])})
                if "gaps" in tables:
                    for r in con.execute("SELECT dataset, code, message, recorded_at, run_id FROM gaps ORDER BY dataset, code").fetchall():
                        out["gaps"].append({"dataset": r["dataset"], "code": r["code"], "message": sanitize_text(r["message"], max_len=1200), "recorded_at": r["recorded_at"], "run_id": r["run_id"]})
                if "data_versions" in tables:
                    for r in con.execute("SELECT version_id, created_at, run_id, note, manifest_json FROM data_versions ORDER BY created_at DESC, rowid DESC").fetchall():
                        try:
                            manifest = json.loads(r["manifest_json"] or "[]")
                        except Exception:  # noqa: BLE001
                            manifest = []
                        out["data_versions"].append({
                            "version_id": r["version_id"], "created_at": r["created_at"], "run_id": r["run_id"],
                            "note": sanitize_text(r["note"], max_len=300),
                            "n_datasets": len(manifest),
                            "total_rows": sum(int(x.get("rows") or 0) for x in manifest if isinstance(x, dict)),
                            "datasets": {str(x.get("dataset")): {"rows": x.get("rows"), "min_date": x.get("min_date"), "max_date": x.get("max_date"), "sha256": x.get("sha256")} for x in manifest if isinstance(x, dict)},
                        })
                if "runs" in tables:
                    for r in con.execute("SELECT run_id, command, status, started_at, finished_at, params_json, data_version, error, summary_json FROM runs ORDER BY started_at DESC LIMIT 30").fetchall():
                        out["runs"].append({
                            "run_id": r["run_id"], "command": r["command"], "status": r["status"], "started_at": r["started_at"], "finished_at": r["finished_at"],
                            "data_version": r["data_version"], "error": sanitize_text(r["error"], max_len=500),
                            "summary": sanitize_deep(_safe_json(r["summary_json"])),
                        })
                if "jobs" in tables:
                    for r in con.execute("SELECT job_id, command, status, pid, started_at, finished_at, heartbeat_at, error, params_json, progress_json FROM jobs ORDER BY started_at DESC LIMIT 60").fetchall():
                        out["jobs"].append({
                            "job_id": r["job_id"], "command": r["command"], "status": r["status"], "started_at": r["started_at"], "finished_at": r["finished_at"],
                            "heartbeat_at": r["heartbeat_at"], "error": sanitize_text(r["error"], max_len=500),
                            "progress": sanitize_deep(_safe_json(r["progress_json"])),
                        })
                if "provenance" in tables:
                    for r in con.execute("SELECT provider, COUNT(*) n, AVG(latency_s) avg_s, MAX(latency_s) max_s, SUM(CASE WHEN status != 'ok' THEN 1 ELSE 0 END) n_err FROM provenance GROUP BY provider ORDER BY n DESC").fetchall():
                        out["latency_providers"].append({"provider": r["provider"], "n_records": int(r["n"]), "avg_latency_s": clean_number(r["avg_s"]), "max_latency_s": clean_number(r["max_s"]), "n_errors": int(r["n_err"] or 0)})
                    for r in con.execute("SELECT provider, source_function, COUNT(*) n, AVG(latency_s) avg_s, MAX(latency_s) max_s FROM provenance WHERE latency_s IS NOT NULL GROUP BY provider, source_function ORDER BY avg_s DESC LIMIT 15").fetchall():
                        out["latency_sources"].append({"provider": r["provider"], "source_function": r["source_function"], "n_records": int(r["n"]), "avg_latency_s": clean_number(r["avg_s"]), "max_latency_s": clean_number(r["max_s"])})
                if "task_checkpoints" in tables:
                    try:
                        for r in con.execute("SELECT status, COUNT(*) FROM task_checkpoints GROUP BY status").fetchall():
                            out["checkpoint_status"][str(r[0])] = int(r[1])
                    except Exception:  # noqa: BLE001
                        pass
                if "runs" in tables:
                    for r in con.execute("SELECT run_id, command, started_at, error FROM runs WHERE error IS NOT NULL AND error != '' ORDER BY started_at DESC LIMIT 20").fetchall():
                        out["run_errors"].append({"run_id": r["run_id"], "command": r["command"], "started_at": r["started_at"], "error": sanitize_text(r["error"], max_len=500)})
        except Exception as exc:  # noqa: BLE001
            out["meta_error"] = f"{type(exc).__name__}"
        out["readiness"] = _read_readiness(ctx)
        return out

    return ctx.cached("data_center_meta", {}, loader, ttl=60.0)


def readiness_cached(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_data_center_meta(ctx).get("readiness") or {}
    return ctx.cached("readiness", {}, lambda: _read_readiness(ctx), ttl=30.0)


def storage_info(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_data_center_meta(ctx).get("storage") or {}
    return ctx.cached("storage_info", {}, lambda: _dir_sizes(ctx), ttl=300.0)



_PY_LIST_RE = re.compile(r"\[([^\[\]]*)\]")


def _humanize_reason(raw: Any) -> Any:
    if raw is None:
        return None
    txt = str(raw)
    def _join(m: re.Match[str]) -> str:
        inner = m.group(1)
        parts = [x.strip().strip("'\"") for x in inner.split(",") if x.strip()]
        if parts and all(re.fullmatch(r"[A-Za-z0-9_.\-]+", x) for x in parts):
            return ", ".join(parts)
        return m.group(0)
    return _PY_LIST_RE.sub(_join, txt)


def _reason_zh(raw: Any) -> str | None:
    """Best-effort zh rendering for known readiness reason patterns (falls back to None)."""
    if raw is None:
        return None
    txt = _humanize_reason(raw)
    if not isinstance(txt, str):
        return None
    m = re.match(r"^no (\w+) rows for (\d{4}-\d{2}-\d{2}); latest (\d{4}-\d{2}-\d{2})$", txt)
    if m:
        ds, d, latest = m.groups()
        return f"{d} 无 {ds} 数据；最新日期为 {latest}"
    m = re.match(r"^ex-date (\d{4}-\d{2}-\d{2}) dividend symbols missing adj_factor: (.+)$", txt)
    if m:
        d, syms = m.groups()
        n = len([x for x in syms.split(",") if x.strip()])
        return f"除权日 {d} 有 {n} 只分红股票缺少复权因子（adj_factor）：{syms}"
    if txt == "no index_bars rows for expected trading date; latest trading date is earlier":
        return "预期交易日无 index_bars 数据；最新交易日更早"
    return None


def _safe_json(value: Any) -> Any:
    if not value:
        return {}
    try:
        return json.loads(value)
    except Exception:  # noqa: BLE001
        return {}


def _read_readiness(ctx: Any) -> dict[str, Any]:
    rdir = ctx.artifacts_dir / "paper" / "readiness"
    if not rdir.exists():
        return {"available": False, "datasets": {}}
    files = sorted(rdir.glob("readiness_*.json"))
    if not files:
        return {"available": False, "datasets": {}}
    path = files[-1]
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"available": False, "datasets": {}}
    datasets: dict[str, Any] = {}
    for name, ds in (d.get("datasets") or {}).items():
        if not isinstance(ds, dict):
            continue
        extra = ds.get("extra") or {}
        datasets[name] = {
            "dataset_name": ds.get("dataset_name") or name,
            "readiness_status": ds.get("readiness_status"),
            "expected_trading_date": ds.get("expected_trading_date"),
            "latest_date": ds.get("latest_date"),
            "coverage_ratio": clean_number(ds.get("coverage_ratio")),
            "expected_symbols": ds.get("expected_symbols"),
            "received_symbols": ds.get("received_symbols"),
            "missing_symbols_count": len(ds.get("missing_symbols") or []),
            "missing_symbols_sample": (ds.get("missing_symbols") or [])[:20],
            "suspended_symbols_count": len(ds.get("suspended_symbols") or []),
            "delisted_symbols_count": len(ds.get("delisted_symbols") or []),
            "newly_listed_symbols_count": len(ds.get("newly_listed_symbols") or []),
            "duplicate_rows": ds.get("duplicate_rows"),
            "invalid_rows": ds.get("invalid_rows"),
            "reason": sanitize_text(_humanize_reason(ds.get("reason")), max_len=800),
            "reason_zh": sanitize_text(_reason_zh(ds.get("reason")), max_len=800),
            "ingested_at": ds.get("ingested_at"),
            "provider": ds.get("provider"),
            "data_version": ds.get("data_version"),
            "required_symbols": extra.get("required_symbols"),
        }
    cal = d.get("calendar_validation") or {}
    return {
        "available": True,
        "file_date": path.stem.replace("readiness_", ""),
        "schema": d.get("schema"),
        "assessed_at": d.get("assessed_at"),
        "expected_trading_date": d.get("expected_trading_date"),
        "overall_status": d.get("overall_status"),
        "publication_cutoff_cst": d.get("publication_cutoff_cst"),
        "data_version": d.get("data_version"),
        "note": sanitize_text(d.get("note"), max_len=500),
        "note_zh": "就绪状态按预期交易日与数据集逐项评估；WAITING_FOR_PROVIDER 表示数据源尚未发布当日数据，不代表失败。",
        "datasets": datasets,
        "calendar": {
            "ok": cal.get("ok"), "n_dates": cal.get("n_dates"), "min_date": cal.get("min_date"), "max_date": cal.get("max_date"),
            "last_trading_day_2026": cal.get("last_trading_day_2026"), "first_trading_day_2027": cal.get("first_trading_day_2027"),
            "duplicate_dates": cal.get("duplicate_dates"), "cross_year_continuous": cal.get("cross_year_continuous"),
            "issues": sanitize_deep(cal.get("issues") or []),
            "holiday_gaps_count": len(cal.get("holiday_gaps") or []),
            "large_gaps_count": len(cal.get("large_gaps") or []),
            "note": sanitize_text(cal.get("note"), max_len=500),
        },
    }


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    total += os.stat(os.path.join(root, f)).st_size
                except OSError:
                    continue
    except OSError:
        total = total
    return total


def _dir_sizes(ctx: Any) -> dict[str, Any]:
    data = ctx.data_dir
    arts = ctx.artifacts_dir
    data_size = _dir_size(data) if data.exists() else None
    arts_size = _dir_size(arts) if arts.exists() else None
    standardized = {}
    for sub in ("stock_bars", "index_bars", "adj_factors", "stock_dividends", "float_shares_daily", "share_capital"):
        p = data / "standardized" / sub
        if p.exists():
            standardized[sub] = _dir_size(p)
    return {"data_dir_bytes": data_size, "artifacts_dir_bytes": arts_size, "standardized_bytes": standardized, "measured_at": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")}


def _dataset_rows(ext: dict[str, Any]) -> list[dict[str, Any]]:
    wh = ext.get("warehouse", {})
    ds_map = wh.get("datasets", {})
    readiness = (ext.get("readiness") or {}).get("datasets", {})
    gaps_by_ds: dict[str, int] = {}
    for g in ext.get("gaps", []):
        gaps_by_ds[g["dataset"]] = gaps_by_ds.get(g["dataset"], 0) + 1
    rows = []
    for name in sorted(ds_map):
        d = ds_map[name]
        rd = readiness.get(name)
        rows.append({
            "dataset": name,
            "label": DATASET_LABELS.get(name, name),
            "logical_group": DATASET_GROUPS.get(name, "Other"),
            "present": bool(d.get("rows")),
            "files": d.get("files"),
            "rows": d.get("rows"),
            "min_date": d.get("min_date"),
            "max_date": d.get("max_date"),
            "updated_at": d.get("updated_at"),
            "readiness_status": rd.get("readiness_status") if rd else None,
            "latest_ready_date": rd.get("latest_date") if rd else None,
            "coverage_ratio": rd.get("coverage_ratio") if rd else None,
            "reason": _humanize_reason(rd.get("reason")) if rd else None,
            "reason_zh": _reason_zh(rd.get("reason")) if rd else None,
            "gaps_count": gaps_by_ds.get(name, 0),
        })
    return rows


def overview(ctx: Any) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    wh = ext.get("warehouse", {})
    ds_rows = _dataset_rows(ext)
    stock_list = wh.get("datasets", {}).get("stock_list", {})
    stock_bars = wh.get("datasets", {}).get("stock_bars", {})
    index_bars = wh.get("datasets", {}).get("index_bars", {})
    stock_meta = ctx.stock_meta()
    storage = storage_info(ctx)
    readiness = readiness_cached(ctx)
    total_rows = sum(int(d.get("rows") or 0) for d in ds_rows)
    return envelope(ctx, {
        "available": bool(wh.get("available")),
        "kpis": {
            "stock_count": stock_list.get("rows"),
            "index_count": _index_symbols(ctx)["count"],
            "history_rows": stock_bars.get("rows"),
            "total_dataset_rows": total_rows,
            "dataset_count": len(ds_rows),
            "earliest_date": stock_bars.get("min_date"),
            "latest_date": stock_bars.get("max_date"),
            "latest_index_date": index_bars.get("max_date"),
            "data_version": wh.get("data_version"),
            "data_version_created_at": wh.get("data_version_created_at"),
            "last_update_at": wh.get("data_updated_at"),
            "storage": {
                "data_dir_bytes": storage.get("data_dir_bytes"),
                "artifacts_dir_bytes": storage.get("artifacts_dir_bytes"),
                "standardized_bytes": storage.get("standardized_bytes"),
                "measured_at": storage.get("measured_at"),
                "note": "filesystem directory size (read-only stat walk); not a quota",
            },
            "gaps_total": wh.get("gaps_count"),
            "jobs": wh.get("jobs"),
            "validation": wh.get("validation"),
            "readiness_overall": readiness.get("overall_status"),
            "readiness_expected_trading_date": readiness.get("expected_trading_date"),
            "stock_meta_loaded": len(stock_meta),
        },
        "readiness": readiness,
        "recent_runs": (ext.get("runs") or [])[:10],
        "datasets_preview": ds_rows[:8],
        "layer": "REAL_WAREHOUSE_READ_ONLY",
    }, source=SOURCE, as_of=stock_bars.get("max_date"))


def _index_symbols(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_index_symbols()
    base = ctx.mode_ctx.standardized_dir / "index_bars"
    out = []
    if base.exists():
        for p in sorted(base.glob("symbol=*.parquet")):
            sym = p.stem.split("=", 1)[-1]
            if not INDEX_SYMBOL_RE.match(sym):
                continue
            try:
                import polars as pl

                lf = pl.scan_parquet(p).select(pl.col("date").min().alias("min_date"), pl.col("date").max().alias("max_date"), pl.len().alias("rows")).collect()
                r = lf.to_dicts()[0]
                out.append({"symbol": sym, "name": _INDEX_NAMES.get(sym, sym), "rows": int(r["rows"]), "min_date": str(r["min_date"])[:10], "max_date": str(r["max_date"])[:10]})
            except Exception:  # noqa: BLE001
                out.append({"symbol": sym, "name": _INDEX_NAMES.get(sym, sym), "rows": None, "min_date": None, "max_date": None})
    return {"count": len(out), "items": out}


_INDEX_NAMES = {"000001": "上证指数", "000300": "沪深300", "000852": "中证1000", "000905": "中证500", "399006": "创业板指", "932000": "中证2000"}


def list_datasets(ctx: Any, *, q: str | None = None, group: str | None = None, status: str | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    rows = _dataset_rows(ext)
    items = []
    for r in rows:
        if group and r["logical_group"] != group:
            continue
        if status and (r.get("readiness_status") or "NO_READINESS") != status:
            continue
        if q:
            ql = q.lower()
            hay = f"{r['dataset']} {r['label']} {r['logical_group']}".lower()
            if ql not in hay:
                continue
        items.append(r)
    page_items, page = paginate(items, limit, offset)
    groups: dict[str, int] = {}
    for r in rows:
        groups[r["logical_group"]] = groups.get(r["logical_group"], 0) + 1
    return envelope(ctx, {
        "available": bool(ext.get("warehouse", {}).get("available")),
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "group": group, "status": status},
        "facets": {"groups": dict(sorted(groups.items())), "statuses": _counts([str(r.get("readiness_status") or "NO_READINESS") for r in rows])},
        "logical_concepts": {
            "corporate_actions": ["stock_dividends", "adj_factors", "etf_dividends"],
            "market_cap": ["share_capital", "float_shares_daily"],
            "industry": ["industry_csrc", "industry_sw"],
        },
        "layer": "REAL_WAREHOUSE_READ_ONLY",
    }, source=SOURCE)


def _counts(vals: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in vals:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def dataset_detail(ctx: Any, name: str) -> dict[str, Any] | None:
    ext = _read_extended_meta(ctx)
    rows = _dataset_rows(ext)
    row = next((r for r in rows if r["dataset"] == name), None)
    if row is None:
        return None
    readiness = (ext.get("readiness") or {}).get("datasets", {}).get(name)
    gaps = [g for g in ext.get("gaps", []) if g["dataset"] == name]
    validations = [v for v in ext.get("validation_reports", [])]
    return envelope(ctx, {
        "available": True,
        "dataset": row,
        "readiness": readiness,
        "gaps": gaps,
        "n_gaps": len(gaps),
        "validation_reports": validations[:10],
        "metadata": ext.get("warehouse", {}).get("datasets", {}).get(name),
    }, source=SOURCE)


def dataset_coverage(ctx: Any, name: str) -> dict[str, Any] | None:
    detail = dataset_detail(ctx, name)
    if detail is None:
        return None
    ext = _read_extended_meta(ctx)
    parts = []
    db = ctx.mode_ctx.meta_db
    if db.exists() and ctx.mode != "DEMO":
        try:
            with ro_connection(db, snapshot=True) as con:
                if table_exists(con, "dataset_files"):
                    for r in con.execute("SELECT partition_key, rows, min_date, max_date, updated_at FROM dataset_files WHERE dataset=? ORDER BY partition_key LIMIT 30", (name,)).fetchall():
                        parts.append({"partition_key": r["partition_key"], "rows": int(r["rows"]), "min_date": r["min_date"], "max_date": r["max_date"], "updated_at": r["updated_at"]})
        except Exception:  # noqa: BLE001
            pass
    return envelope(ctx, {
        "available": True,
        "dataset": detail["dataset"],
        "readiness": detail.get("readiness"),
        "partitions_sample": parts,
        "n_partitions_sampled": len(parts),
        "calendar": (ext.get("readiness") or {}).get("calendar"),
        "gaps": detail.get("gaps"),
        "note": "coverage is computed from warehouse metadata + per-dataset readiness report for the expected trading date; no raw rows are returned",
    }, source=SOURCE)


def gaps(ctx: Any, *, dataset: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    all_gaps = ext.get("gaps", [])
    items = []
    for g in all_gaps:
        if dataset and g["dataset"] != dataset:
            continue
        if q:
            ql = q.lower()
            if ql not in f"{g['dataset']} {g['code']} {g['message']}".lower():
                continue
        items.append(g)
    page_items, page = paginate(items, limit, offset)
    by_ds = _counts([str(g["dataset"]) for g in all_gaps])
    return envelope(ctx, {"available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"dataset": dataset, "q": q}, "summary": {"n_gaps": len(all_gaps), "by_dataset": by_ds}, "note": "Known data gaps are recorded honestly; they are never silently substituted or fabricated."}, source=SOURCE)


def quality(ctx: Any) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    wh = ext.get("warehouse", {})
    readiness = ext.get("readiness") or {}
    return envelope(ctx, {
        "available": True,
        "validation_reports": ext.get("validation_reports", []),
        "validation_summary": wh.get("validation") or {},
        "readiness": {
            "overall_status": readiness.get("overall_status"),
            "expected_trading_date": readiness.get("expected_trading_date"),
            "assessed_at": readiness.get("assessed_at"),
            "publication_cutoff_cst": readiness.get("publication_cutoff_cst"),
            "datasets": list((readiness.get("datasets") or {}).values()),
            "calendar": readiness.get("calendar"),
        },
        "data_quality_flags": [
            "2016–2025 history has been viewed in earlier phases; all research is exploratory.",
            "ST status history is available for SZSE only (SH/BJ unknown); never written as current status.",
            "Float shares: official history partial; Tencent turnover-implied estimates overlay for delisted SH/SZ is estimated, never official.",
            "Limit prices / opening auction volume / calibrated impact are unavailable model gaps.",
        ],
        "gaps_summary": {"n_gaps": wh.get("gaps_count"), "top": _gap_summary(ext.get("gaps", []))},
    }, source=SOURCE)


def _gap_summary(gaps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    out = []
    for g in gaps:
        key = (g["dataset"], g["code"])
        if key in seen:
            continue
        seen.add(key)
        out.append({"dataset": g["dataset"], "code": g["code"], "message": g["message"]})
        if len(out) >= 12:
            break
    return out


def versions(ctx: Any, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    vers = ext.get("data_versions", [])
    items = []
    for v in vers:
        items.append({k: v[k] for k in ("version_id", "created_at", "run_id", "note", "n_datasets", "total_rows")})
    page_items, page = paginate(items, limit, offset)
    wh = ext.get("warehouse", {})
    return envelope(ctx, {"available": bool(vers), "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "latest_version": wh.get("data_version"), "data_version_created_at": wh.get("data_version_created_at"), "note": "immutable data versions; diffs compare recorded manifests (dataset rows/date-range/sha changes)"}, source=SOURCE)


def version_diff(ctx: Any, from_version: str, to_version: str) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    vers = {v["version_id"]: v for v in ext.get("data_versions", [])}
    if from_version not in vers or to_version not in vers:
        raise LookupError(f"data version not found: from={from_version} to={to_version}")
    a, b = vers[from_version]["datasets"], vers[to_version]["datasets"]
    datasets = []
    for name in sorted(set(a) | set(b)):
        da, db_ = a.get(name), b.get(name)
        if da is None:
            datasets.append({"dataset": name, "change": "ADDED", "from": None, "to": db_})
        elif db_ is None:
            datasets.append({"dataset": name, "change": "REMOVED", "from": da, "to": None})
        elif da.get("sha256") != db_.get("sha256") or da.get("rows") != db_.get("rows") or da.get("max_date") != db_.get("max_date") or da.get("min_date") != db_.get("min_date"):
            datasets.append({"dataset": name, "change": "CHANGED", "from": da, "to": db_, "rows_delta": (int(db_.get("rows") or 0) - int(da.get("rows") or 0))})
        else:
            datasets.append({"dataset": name, "change": "UNCHANGED", "from": da, "to": db_})
    return envelope(ctx, {
        "available": True,
        "from": {"version_id": from_version, "created_at": vers[from_version].get("created_at"), "note": vers[from_version].get("note")},
        "to": {"version_id": to_version, "created_at": vers[to_version].get("created_at"), "note": vers[to_version].get("note")},
        "datasets": datasets,
        "summary": {"added": sum(1 for d in datasets if d["change"] == "ADDED"), "removed": sum(1 for d in datasets if d["change"] == "REMOVED"), "changed": sum(1 for d in datasets if d["change"] == "CHANGED"), "unchanged": sum(1 for d in datasets if d["change"] == "UNCHANGED")},
    }, source=SOURCE)


def failures(ctx: Any) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    jobs = ext.get("jobs", [])
    bad_jobs = [j for j in jobs if j["status"] not in ("succeeded", "completed", "ok")]
    val_fail = [v for v in ext.get("validation_reports", []) if v["status"] != "passed"]
    readiness = ext.get("readiness") or {}
    ready_issues = []
    for name, ds in (readiness.get("datasets") or {}).items():
        if ds.get("readiness_status") not in ("READY", None):
            ready_issues.append({"dataset": name, "status": ds.get("readiness_status"), "reason": _humanize_reason(ds.get("reason")), "reason_zh": _reason_zh(ds.get("reason")), "expected_trading_date": ds.get("expected_trading_date"), "latest_date": ds.get("latest_date")})
    return envelope(ctx, {
        "available": True,
        "partial_or_failed_jobs": bad_jobs,
        "n_partial_or_failed_jobs": len(bad_jobs),
        "run_errors": ext.get("run_errors", []),
        "failed_or_warning_validation": val_fail,
        "readiness_issues": ready_issues,
        "checkpoint_status": ext.get("checkpoint_status", {}),
        "notes": [
            "Jobs recorded as running may be stale historical records; this read-only view never mutates job state.",
            "Failure reasons are reported exactly as recorded by the updater/validator.",
        ],
        "notes_zh": [
            "记录为 running 的任务可能是陈旧历史记录；本只读视图从不修改任务状态。",
            "失败原因按更新器/校验器原始记录展示（列表已整理为逗号分隔）。",
        ],
    }, source=SOURCE)


def provider_latency(ctx: Any) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    return envelope(ctx, {
        "available": bool(ext.get("latency_providers")),
        "by_provider": ext.get("latency_providers", []),
        "slowest_sources": ext.get("latency_sources", []),
        "note": "Aggregated from data/meta.sqlite provenance records (provided latency_s); excludes records without latency.",
    }, source=SOURCE)


def suspension_classification(ctx: Any) -> dict[str, Any]:
    ext = _read_extended_meta(ctx)
    rd = (ext.get("readiness") or {}).get("datasets", {})
    sb = rd.get("stock_bars") or {}
    ib = rd.get("index_bars") or {}
    susp = []
    if ctx.mode != "DEMO":
        sp = ctx.mode_ctx.standardized_dir / "suspensions"
        try:
            import polars as pl

            files = sorted(sp.glob("*.parquet")) if sp.exists() else []
            if files:
                df = pl.read_parquet(files)
                for r in df.head(100).iter_rows(named=True):
                    susp.append({
                        "symbol": r.get("symbol"), "name": r.get("name"), "exchange": r.get("exchange"),
                        "suspend_start": str(r.get("suspend_start"))[:10] if r.get("suspend_start") else None,
                        "suspend_end": str(r.get("suspend_end"))[:10] if r.get("suspend_end") else None,
                        "resume_date": str(r.get("resume_date"))[:10] if r.get("resume_date") else None,
                        "duration_label": r.get("duration_label"), "reason": sanitize_text(r.get("reason"), max_len=200),
                    })
        except Exception:  # noqa: BLE001
            pass
    return envelope(ctx, {
        "available": True,
        "expected_trading_date": (ext.get("readiness") or {}).get("expected_trading_date"),
        "stock_universe": {
            "expected_symbols": sb.get("expected_symbols"),
            "received_symbols": sb.get("received_symbols"),
            "missing_symbols_count": sb.get("missing_symbols_count"),
            "missing_symbols_sample": sb.get("missing_symbols_sample"),
            "suspended_symbols_count": sb.get("suspended_symbols_count"),
            "delisted_symbols_count": sb.get("delisted_symbols_count"),
            "newly_listed_symbols_count": sb.get("newly_listed_symbols_count"),
            "readiness_status": sb.get("readiness_status"),
            "reason": sb.get("reason"),
        },
        "index_symbols": {"required": ib.get("required_symbols"), "received": ib.get("received_symbols"), "missing_count": ib.get("missing_symbols_count"), "readiness_status": ib.get("readiness_status"), "reason": ib.get("reason")},
        "classification_rules": [
            {"class": "SUSPENDED", "meaning": "Known suspension interval covering the date (suspension ledger / trading status history).", "meaning_zh": "停牌台账/交易状态历史中存在覆盖该日期的已知停牌区间。"},
            {"class": "MISSING_BAR", "meaning": "Expected trading symbol with no bar on the date; counted in readiness missing_symbols (could be suspension, provider delay, or delisting; unknown is never guessed as normal).", "meaning_zh": "预期交易股票当日无行情；计入就绪检查的 missing_symbols（可能是停牌、数据源延迟或退市；未知状态绝不猜测为正常）。"},
            {"class": "DELISTED", "meaning": "Symbol in delistings list; settled at last close in paper accounting.", "meaning_zh": "股票在退市清单中；模拟盘会计按最后收盘价结算。"},
            {"class": "ST_UNKNOWN", "meaning": "ST status is tri-state: SZSE covered by name-change proxy; SH/BJ UNKNOWN (never written as FALSE).", "meaning_zh": "ST 状态为三态：深市以更名记录近似覆盖；沪市/北交所为 UNKNOWN（绝不写成 FALSE）。"},
            {"class": "READY", "meaning": "Bar present for expected date; not a guarantee of tradability.", "meaning_zh": "预期交易日行情存在；不保证可交易。"},
        ],
        "suspension_records_sample": susp[:50],
        "n_suspension_records": len(susp),
        "st_note": "Historical ST coverage is SZSE-only (name-change proxy); SH/BJ ST status is UNKNOWN, never backfilled from current snapshots.",
        "st_note_zh": "历史 ST 覆盖仅深市（以更名记录近似）；沪市/北交所 ST 状态为 UNKNOWN，绝不用当前快照回填。",
        "limit_status_note": "Historical limit prices are unavailable; limit_status dataset covers recent days only.",
        "limit_status_note_zh": "历史涨跌停价格不可用；limit_status 数据集仅覆盖近几个交易日。",
    }, source=SOURCE)


# ------------------------------------------------------------- market query

def list_stocks(ctx: Any, *, q: str | None = None, exchange: str | None = None, board: str | None = None, industry: str | None = None, sort: str = "symbol", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    meta = ctx.stock_meta()
    items_all = list(meta.values())
    items = []
    for m in items_all:
        if exchange and m.get("exchange") != exchange:
            continue
        if board and m.get("board") != board:
            continue
        if industry and m.get("industry") != industry:
            continue
        if q:
            ql = q.lower()
            if ql not in str(m.get("symbol") or "").lower() and ql not in str(m.get("name") or "").lower():
                continue
        items.append({"symbol": m.get("symbol"), "name": sanitize_text(m.get("name"), max_len=100), "exchange": m.get("exchange"), "board": m.get("board"), "list_date": m.get("list_date"), "industry": sanitize_text(m.get("industry"), max_len=100)})
    reverse = sort.startswith("-")
    key = sort[1:] if reverse else sort
    if key not in ("symbol", "name", "list_date", "exchange", "board"):
        raise ValueError(f"invalid sort field {sort!r}; allowed: ['board', 'exchange', 'list_date', 'name', 'symbol']")
    items.sort(key=lambda x: (x.get(key) is None, str(x.get(key) or "")), reverse=reverse)
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": bool(items_all),
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "exchange": exchange, "board": board, "industry": industry},
        "sort": sort,
        "facets": {"exchanges": _counts([str(m.get("exchange")) for m in items_all]), "boards": _counts([str(m.get("board")) for m in items_all])},
        "note": "stock list is the current registry snapshot for lookup/name display; it is not used as historical universe membership.",
    }, source=SOURCE)


def list_indexes(ctx: Any) -> dict[str, Any]:
    res = _index_symbols(ctx)
    return envelope(ctx, {"available": bool(res["items"]), **res}, source=SOURCE)


def _read_symbol_bars(ctx: Any, symbol: str, start: str | None, end: str | None, limit: int, offset: int, order: str, adjust: str, ma_windows: list[int]) -> dict[str, Any] | None:
    if not SYMBOL_RE.match(symbol):
        raise ValueError("invalid symbol; expected 6-digit code")
    for d in (start, end):
        if d is not None and not DATE_RE.match(d):
            raise ValueError("invalid date; expected YYYY-MM-DD")
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_stock_bars(ctx, symbol, start=start, end=end, limit=limit, offset=offset, order=order, adjust=adjust, ma_windows=ma_windows)
    p = ctx.mode_ctx.standardized_dir / "stock_bars" / f"symbol={symbol}.parquet"
    if not p.exists():
        return None
    import polars as pl

    df = pl.read_parquet(p)
    total_available = df.height
    if df.height and "date" in df.columns:
        df = df.with_columns(pl.col("date").cast(pl.Utf8).str.slice(0, 10).alias("date"))
    all_min_date = str(df["date"].min())[:10] if df.height and "date" in df.columns else None
    all_max_date = str(df["date"].max())[:10] if df.height and "date" in df.columns else None
    if start:
        df = df.filter(pl.col("date") >= start)
    if end:
        df = df.filter(pl.col("date") <= end)
    total = df.height
    if total == 0:
        return {"symbol": symbol, "rows": [], "total": 0, "available_range": {"min_date": None, "max_date": None, "rows": total_available}, "adjustment": adjust, "ma_windows": ma_windows, "source": None}
    df = df.sort("date")
    # adjustment factors (optional, real warehouse data)
    adj_note = None
    factor_values: dict[str, float] = {}
    if adjust in ("qfq", "hfq"):
        ap = ctx.mode_ctx.standardized_dir / "adj_factors" / f"symbol={symbol}.parquet"
        if ap.exists():
            try:
                adf = pl.read_parquet(ap).with_columns(pl.col("effective_date").cast(pl.Utf8).str.slice(0, 10).alias("effective_date")).sort("effective_date")
                for r in adf.iter_rows(named=True):
                    fv = clean_number(r.get("hfq_factor"))
                    if fv is not None and fv > 0:
                        factor_values[str(r["effective_date"])] = fv
            except Exception:  # noqa: BLE001
                adj_note = "adjustment factor file unreadable"
        else:
            adj_note = "no adjustment factor file for this symbol; adjusted close unavailable"
    dates = df["date"].to_list()
    if adjust in ("qfq", "hfq") and factor_values:
        fdates = sorted(factor_values)
        latest_factor = factor_values[fdates[-1]]
        factors = []
        idx = -1
        for d in dates:
            while idx + 1 < len(fdates) and fdates[idx + 1] <= d:
                idx += 1
            factors.append(factor_values[fdates[idx]] if idx >= 0 else 1.0)
        closes = df["close"].to_list()
        if adjust == "hfq":
            adj_closes = [c * f if (c is not None) else None for c, f in zip(closes, factors, strict=True)]
        else:
            adj_closes = [c * f / latest_factor if (c is not None) else None for c, f in zip(closes, factors, strict=True)]
        df = df.with_columns(pl.Series("adjusted_close", adj_closes, dtype=pl.Float64))
    else:
        df = df.with_columns(pl.col("close").alias("adjusted_close"))
    close_for_ma = "adjusted_close" if (adjust in ("qfq", "hfq") and adjust != "none") else "close"
    for w in ma_windows:
        df = df.with_columns(pl.col(close_for_ma).rolling_mean(window_size=w, min_samples=w).alias(f"ma{w}"))
    df = df.with_columns(
        (pl.col("close") / pl.col("close").shift(1) - 1.0).alias("_calc_pct_chg")
    )
    if order == "asc":
        pass
    else:
        df = df.reverse()
    sliced = df.slice(offset, limit)
    out_rows = []
    for r in sliced.iter_rows(named=True):
        row = {
            "date": str(r.get("date"))[:10],
            "open": clean_number(r.get("open")), "high": clean_number(r.get("high")), "low": clean_number(r.get("low")), "close": clean_number(r.get("close")),
            "adjusted_close": clean_number(r.get("adjusted_close")),
            "volume": clean_number(r.get("volume")), "amount": clean_number(r.get("amount")),
            "pct_chg_pct": clean_number(r.get("pct_chg_pct")),
            "turnover_rate_pct": clean_number(r.get("turnover_rate_pct")),
            "source": r.get("source"),
        }
        if row["pct_chg_pct"] is None and r.get("_calc_pct_chg") is not None:
            row["pct_chg_pct"] = round(float(r["_calc_pct_chg"]) * 100.0, 4)
        for w in ma_windows:
            row[f"ma{w}"] = clean_number(r.get(f"ma{w}"))
        out_rows.append(row)
    meta = ctx.enrich_symbol(symbol)
    return {
        "symbol": symbol, "name": meta.get("name"), "industry": meta.get("industry"), "board": meta.get("board"), "exchange": meta.get("exchange"),
        "rows": out_rows, "total": total, "available_range": {"min_date": all_min_date, "max_date": all_max_date, "rows": total_available},
        "filtered_range": {"min_date": dates[0], "max_date": dates[-1], "rows": total},
        "adjustment": adjust, "ma_windows": ma_windows, "adjustment_note": adj_note,
        "ma_basis": close_for_ma, "source": out_rows[0]["source"] if out_rows else None,
        "note": "raw unadjusted OHLCV by default; adjusted_close uses warehouse adj_factors (hfq_factor) when adjust=qfq|hfq; missing factor -> unavailable (never fabricated).",
    }


def stock_bars(ctx: Any, symbol: str, *, start: str | None = None, end: str | None = None, limit: int = 120, offset: int = 0, order: str = "desc", adjust: str = "none", ma_windows: list[int] | None = None) -> dict[str, Any] | None:
    if order not in ("asc", "desc"):
        raise ValueError("order must be 'asc' or 'desc'")
    if adjust not in ("none", "qfq", "hfq"):
        raise ValueError("adjust must be one of none|qfq|hfq")
    wins = ma_windows or [5, 10, 20, 60]
    if any(w < 1 or w > 500 for w in wins):
        raise ValueError("moving average windows must be within 1..500")
    res = _read_symbol_bars(ctx, symbol, start, end, limit, offset, order, adjust, wins)
    if res is None:
        return None
    return envelope(ctx, {
        "available": True,
        **res,
        "n_items": len(res["rows"]),
        "page": page_meta(res["total"], limit, offset),
        "filters": {"start": start, "end": end, "order": order, "adjust": adjust, "ma_windows": wins},
    }, source="data/standardized/stock_bars (read-only)", as_of=res["available_range"].get("max_date"))


def index_bars(ctx: Any, symbol: str, *, start: str | None = None, end: str | None = None, limit: int = 120, offset: int = 0, order: str = "desc") -> dict[str, Any] | None:
    if not INDEX_SYMBOL_RE.match(symbol):
        raise ValueError("invalid index symbol; expected 6-digit code")
    for d in (start, end):
        if d is not None and not DATE_RE.match(d):
            raise ValueError("invalid date; expected YYYY-MM-DD")
    if order not in ("asc", "desc"):
        raise ValueError("order must be 'asc' or 'desc'")
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_index_bars(ctx, symbol, start=start, end=end, limit=limit, offset=offset, order=order)
    p = ctx.mode_ctx.standardized_dir / "index_bars" / f"symbol={symbol}.parquet"
    if not p.exists():
        return None
    import polars as pl

    df = pl.read_parquet(p)
    total_available = df.height
    df = df.with_columns(pl.col("date").cast(pl.Utf8).str.slice(0, 10).alias("date"))
    all_min_date = str(df["date"].min())[:10] if df.height else None
    all_max_date = str(df["date"].max())[:10] if df.height else None
    if start:
        df = df.filter(pl.col("date") >= start)
    if end:
        df = df.filter(pl.col("date") <= end)
    total = df.height
    df = df.sort("date")
    if order != "asc":
        df = df.reverse()
    sliced = df.slice(offset, limit)
    rows = [{
        "date": str(r.get("date"))[:10], "open": clean_number(r.get("open")), "high": clean_number(r.get("high")),
        "low": clean_number(r.get("low")), "close": clean_number(r.get("close")),
        "volume": clean_number(r.get("volume")), "amount": clean_number(r.get("amount")),
        "pct_chg_pct": clean_number(r.get("pct_chg_pct")), "turnover_rate_pct": clean_number(r.get("turnover_rate_pct")),
        "source": r.get("source"),
    } for r in sliced.iter_rows(named=True)]
    return envelope(ctx, {
        "available": True, "symbol": symbol, "name": _INDEX_NAMES.get(symbol, symbol), "rows": rows, "total": total,
        "n_items": len(rows), "page": page_meta(total, limit, offset),
        "available_range": {"min_date": all_min_date, "max_date": all_max_date, "rows": total_available},
        "filtered_range": {"min_date": str(df["date"].min())[:10] if total else None, "max_date": str(df["date"].max())[:10] if total else None, "rows": total},
        "filters": {"start": start, "end": end, "order": order},
        "note": "index close is a price index (000905 excludes dividends); no adjustment applied",
    }, source="data/standardized/index_bars (read-only)")


__all__ = ["SOURCE", "overview", "list_datasets", "dataset_detail", "dataset_coverage", "gaps", "quality", "versions", "version_diff", "failures", "provider_latency", "suspension_classification", "list_stocks", "list_indexes", "stock_bars", "index_bars", "read_warehouse_meta"]
