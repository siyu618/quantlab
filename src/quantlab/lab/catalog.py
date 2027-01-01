"""Data discovery: compact catalog, schema/coverage describe and quality summary.

All functions reuse the existing warehouse status/audit modules and never dump
raw OHLCV rows.  Read-only on the warehouse.
"""

from __future__ import annotations

from typing import Any

from quantlab import schemas
from quantlab.data.audit import collect_report
from quantlab.data.status import collect_status

KNOWN_LIMITATIONS: dict[str, list[str]] = {
    "stock_bars": [
        "raw/unadjusted prices; total-return adjustment lives in adj_factors + stock_dividends",
        "missing bars are not forward-filled; missing means unknown/non-tradable, never fabricated",
        "historical suspension completeness is unavailable (missing bars treated as non-tradable)",
    ],
    "adj_factors": [
        "multiplicative back-adjustment factors; use adjusted closes only for signals, never execution",
        "some symbols lack factor events (recorded gaps); ETF adjustment is stored as dividend events",
    ],
    "stock_dividends": [
        "dividend events used for cash dividends on ex-date; never double-count with adjusted prices",
    ],
    "st_status": [
        "legacy history covers SZSE only; SH/BJ ST is UNKNOWN (research mode keeps unknown, strict excludes)",
        "never backfill current ST status into history",
    ],
    "suspensions": [
        "historical suspension dataset is incomplete; missing rows are UNKNOWN, not proven tradable",
    ],
    "limit_status": [
        "limit status covers only recent dates (not 2016-2025); historical limit prices unavailable",
    ],
    "float_shares_daily": [
        "free-float shares for 2016+ delisted SH/SZ names are Tencent turnover-implied estimates (overlay), never official",
    ],
    "share_capital": [
        "historical A-share share capital from effective-dated series; PIT available-date join",
    ],
    "industry_csrc": [
        "PIT CSRC classification snapshots start 2015-01-30; early coverage is limited; unknown category kept",
    ],
    "industry_sw": [
        "SW industry snapshot is as-of/current; not a full historical PIT series for all years",
    ],
    "index_bars": [
        "price indices exclude dividends; CSI500 (000905) is not a total-return benchmark",
    ],
    "stock_list": [
        "current list snapshot (as-of), not historical point-in-time membership; combine with delistings",
    ],
    "etf_bars": ["ETF bars are raw; dividends in etf_dividends"],
    "trading_status_history": [
        "status history coverage varies by source; tri-state TRUE/FALSE/UNKNOWN semantics apply",
    ],
}


def _compact_gaps(gaps: list[dict[str, Any]], *, limit: int = 50) -> dict[str, Any]:
    by_dataset: dict[str, int] = {}
    by_code: dict[str, int] = {}
    for g in gaps:
        ds = str(g.get("dataset") or "unknown")
        code = str(g.get("code") or "unknown")
        by_dataset[ds] = by_dataset.get(ds, 0) + 1
        by_code[code] = by_code.get(code, 0) + 1
    samples = [
        {"dataset": g.get("dataset"), "code": g.get("code"), "message": str(g.get("message") or "")[:300]}
        for g in gaps[:limit]
    ]
    return {
        "n_gaps": len(gaps),
        "by_dataset": dict(sorted(by_dataset.items())),
        "by_code": dict(sorted(by_code.items(), key=lambda kv: (-kv[1], kv[0]))[:25]),
        "samples": samples,
    }


def _dtype_name(dtype: Any) -> str:
    try:
        return str(dtype).replace("String", "str").replace("Date", "date")
    except Exception:  # noqa: BLE001
        return str(dtype)


def catalog(store: Any) -> dict[str, Any]:
    """Compact dataset catalog: schema columns, coverage, sources, data_version, gaps."""
    status = collect_status(store, recent_runs=0)
    datasets: list[dict[str, Any]] = []
    for entry in status.get("datasets", []):
        name = entry["dataset"]
        spec = schemas.SPECS.get(name)
        if spec is None:
            continue
        datasets.append({
            "dataset": name,
            "present": bool(entry.get("present")),
            "rows": entry.get("rows"),
            "partitions": entry.get("partitions"),
            "date_range": {"min": entry.get("min_date"), "max": entry.get("max_date")},
            "symbol_count": entry.get("symbol_count"),
            "provider": entry.get("provider"),
            "source_functions": entry.get("source_functions") or [],
            "last_updated": entry.get("last_updated"),
            "description": spec.description or entry.get("description"),
            "schema": {
                "columns": [{"name": c, "dtype": _dtype_name(dt)} for c, dt in spec.columns],
                "primary_key": list(spec.primary_key),
                "partition_by": spec.partition_by,
                "snapshot": bool(spec.snapshot),
                "date_column": spec.date_column,
            },
            "known_limitations": KNOWN_LIMITATIONS.get(name, []),
        })
    gaps = status.get("gaps") or []
    latest_val = status.get("last_validation")
    return {
        "data_version": status.get("data_version"),
        "data_dir": status.get("data_dir"),
        "n_datasets": len(datasets),
        "datasets": datasets,
        "gaps": _compact_gaps(gaps),
        "last_validation": latest_val,
        "validation_status": (latest_val or {}).get("status"),
        "size_bytes": {
            "raw": status.get("raw_size_bytes"),
            "standardized": status.get("standardized_size_bytes"),
        },
    }


def describe_dataset(store: Any, dataset: str) -> dict[str, Any]:
    if dataset not in schemas.SPECS:
        raise ValueError(f"unknown dataset {dataset!r}; available: {', '.join(sorted(schemas.SPECS))}")
    status = collect_status(store, recent_runs=0)
    entry = next((d for d in status.get("datasets", []) if d["dataset"] == dataset), None)
    spec = schemas.SPECS[dataset]
    gaps = [g for g in (status.get("gaps") or []) if g.get("dataset") == dataset]
    out: dict[str, Any] = {
        "dataset": dataset,
        "present": bool(entry and entry.get("present")),
        "description": spec.description,
        "schema": {
            "columns": [{"name": c, "dtype": _dtype_name(dt)} for c, dt in spec.columns],
            "primary_key": list(spec.primary_key),
            "partition_by": spec.partition_by,
            "snapshot": bool(spec.snapshot),
            "sort_keys": list(spec.sort_keys),
            "date_column": spec.date_column,
        },
        "coverage": {
            "rows": (entry or {}).get("rows"),
            "partitions": (entry or {}).get("partitions"),
            "date_range": {"min": (entry or {}).get("min_date"), "max": (entry or {}).get("max_date")},
            "symbol_count": (entry or {}).get("symbol_count"),
            "provider": (entry or {}).get("provider"),
            "source_functions": (entry or {}).get("source_functions") or [],
            "last_updated": (entry or {}).get("last_updated"),
        },
        "data_version": status.get("data_version"),
        "gaps": _compact_gaps(gaps, limit=30),
        "known_limitations": KNOWN_LIMITATIONS.get(dataset, []),
        "raw_data_policy": "schema/aggregates only; use `quantlab data query` with filters/limits for row samples",
    }
    # Optional concise quality/stats for bars datasets only (reuse audit, no writes).
    if dataset in ("stock_bars", "etf_bars", "index_bars"):
        try:
            report = collect_report(store)
            q = (report.get("quality") or {}).get(dataset)
            if q:
                out["quality"] = {k: v for k, v in q.items() if k not in ("extreme_samples",)}
            comp = ((report.get("bars") or {}).get("completeness") or {}).get(dataset)
            if comp:
                out["completeness"] = comp
        except Exception as exc:  # noqa: BLE001
            out["quality_error"] = f"{type(exc).__name__}: {exc}"
    return out


def quality_report(store: Any, *, full: bool = False) -> dict[str, Any]:
    """Compact data quality/availability report (reuses existing audit collector, no writes).

    Default output is capped/summarized for agent context (validation warning checks
    are reduced to counts; samples are limited). Pass ``full=True`` for detail.
    """
    report = collect_report(store)
    comp = {
        ds: (report.get("bars", {}).get("completeness", {}) or {}).get(ds)
        for ds in ("stock_bars", "etf_bars", "index_bars")
    }
    quality = {}
    for ds, q in (report.get("quality") or {}).items():
        if isinstance(q, dict):
            quality[ds] = {
                k: v for k, v in q.items()
                if k not in ("extreme_samples", "samples") and not isinstance(v, list)
            }
    tri = report.get("status_tri_state") or {}
    issues = report.get("issues") or []
    issue_by_severity: dict[str, int] = {}
    for it in issues:
        sev = str(it.get("severity") or it.get("level") or "info")
        issue_by_severity[sev] = issue_by_severity.get(sev, 0) + 1
    validation_raw = report.get("validation") if isinstance(report.get("validation"), dict) else {}
    warning_checks = validation_raw.get("warning_checks") or []
    validation_compact: dict[str, Any] = {
        k: validation_raw.get(k)
        for k in ("validation_id", "created_at", "status", "errors", "warnings", "report_path")
        if k in validation_raw
    }
    validation_compact["n_warning_checks"] = len(warning_checks)
    if full:
        validation_compact["warning_checks"] = warning_checks
    gaps_limit = 50 if full else 8
    issue_limit = 50 if full else 8
    out = {
        "data_version": report.get("data_version"),
        "generated_at": report.get("generated_at"),
        "detail_level": "full" if full else "compact",
        "scope": report.get("scope"),
        "completeness": comp,
        "quality": quality,
        "status_tri_state": tri,
        "st_status": report.get("st_status"),
        "suspensions": report.get("suspensions"),
        "limit_status": report.get("limit_status"),
        "delisted": report.get("delisted"),
        "gaps": _compact_gaps(report.get("gaps") or [], limit=gaps_limit),
        "validation": validation_compact,
        "issues_summary": {
            "n_issues": len(issues),
            "by_severity": issue_by_severity,
            "by_dataset": _issue_counts(issues, "dataset"),
            "by_code": _issue_counts(issues, "code"),
            "sample": [
                {"dataset": i.get("dataset"), "severity": i.get("severity"), "code": i.get("code"), "message": str(i.get("message") or "")[:240]}
                for i in issues[:issue_limit]
            ],
        },
        "reference": report.get("reference") if full else {
            k: (report.get("reference") or {}).get(k) for k in ("current_stocks", "delistings", "universe_current_plus_delisted") if k in (report.get("reference") or {})
        },
        "disclaimer": report.get("disclaimer"),
    }
    if not full:
        out["detail_hint"] = "compact summary; use `quantlab data quality --full` or `quantlab data audit --no-report` for full details"
    return out


def _issue_counts(issues: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in issues:
        k = str(it.get(key) or "unknown")
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))[:20])


__all__ = ["KNOWN_LIMITATIONS", "catalog", "describe_dataset", "quality_report"]
