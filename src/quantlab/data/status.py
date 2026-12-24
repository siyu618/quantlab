"""Warehouse status summary: coverage, versions, provenance, gaps."""

from __future__ import annotations

import json
from typing import Any

import polars as pl

from quantlab import schemas
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso


def _dir_size_bytes(path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def collect_status(store: DataStore, *, recent_runs: int = 5) -> dict[str, Any]:
    files = store.db.list_dataset_files()
    by_dataset: dict[str, list[dict[str, Any]]] = {name: [] for name in schemas.SPECS}
    for f in files:
        by_dataset.setdefault(f["dataset"], []).append(f)

    datasets: list[dict[str, Any]] = []
    for name, spec in schemas.SPECS.items():
        entries = sorted(by_dataset.get(name, []), key=lambda r: r["partition_key"])
        if not entries:
            datasets.append(
                {
                    "dataset": name,
                    "present": False,
                    "rows": 0,
                    "partitions": 0,
                    "min_date": None,
                    "max_date": None,
                    "symbols": [],
                    "symbol_count": 0,
                    "provider": None,
                    "last_updated": None,
                    "source_functions": [],
                    "description": spec.description,
                }
            )
            continue
        mins = [e["min_date"] for e in entries if e.get("min_date")]
        maxs = [e["max_date"] for e in entries if e.get("max_date")]
        symbols: list[str] = []
        symbol_count = 0
        if spec.partition_by == "symbol":
            symbols = sorted(e["partition_key"].split("=", 1)[-1] for e in entries)
            symbol_count = len(symbols)
        else:
            files_present = store.dataset_files(name)
            if files_present and "symbol" in spec.schema:
                try:
                    syms = (
                        pl.scan_parquet([str(p) for p in files_present])
                        .select(pl.col("symbol").drop_nulls().unique())
                        .collect()["symbol"]
                        .to_list()
                    )
                    symbol_count = len(syms)
                    symbols = sorted(str(s) for s in syms)[:50]
                except Exception:  # pragma: no cover - defensive only for status display
                    symbol_count = 0
        datasets.append(
            {
                "dataset": name,
                "present": True,
                "rows": sum(int(e["rows"]) for e in entries),
                "partitions": len(entries),
                "min_date": min(mins) if mins else None,
                "max_date": max(maxs) if maxs else None,
                "symbols": symbols,
                "symbol_count": symbol_count,
                "provider": sorted({e.get("provider") for e in entries if e.get("provider")})[0]
                if entries
                else None,
                "last_updated": max((e.get("updated_at") or "") for e in entries),
                "source_functions": sorted(
                    {
                        fn
                        for e in entries
                        for fn in (e.get("source_function") or "").split(",")
                        if fn
                    }
                ),
                "description": spec.description,
            }
        )

    latest_validation = store.db.latest_validation()
    validation_summary = None
    if latest_validation:
        validation_summary = {
            "validation_id": latest_validation["validation_id"],
            "created_at": latest_validation["created_at"],
            "status": latest_validation["status"],
            "errors": latest_validation["errors"],
            "warnings": latest_validation["warnings"],
            "report_path": latest_validation["report_path"],
        }

    gaps = store.db.list_gaps()
    data_version = store.compute_data_version(record=False)
    return {
        "generated_at": now_iso(),
        "data_dir": str(store.data_dir),
        "data_version": data_version,
        "raw_size_bytes": _dir_size_bytes(store.raw_dir),
        "standardized_size_bytes": _dir_size_bytes(store.standardized_dir),
        "datasets": datasets,
        "gaps": gaps,
        "last_runs": store.db.list_runs(limit=recent_runs),
        "last_validation": validation_summary,
        "backtest_runs": len(store.db.list_backtest_runs(limit=1000)),
    }


def render_status_text(status: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"Data dir:       {status['data_dir']}")
    lines.append(f"Data version:   {status['data_version']}")
    lines.append(
        f"Storage:        standardized={status['standardized_size_bytes']} B, "
        f"raw={status['raw_size_bytes']} B"
    )
    lines.append("")
    lines.append(f"{'dataset':<16} {'rows':>8} {'parts':>5} {'symbols':>7} {'range':<25} source")
    for d in status["datasets"]:
        if not d["present"]:
            lines.append(f"{d['dataset']:<16} {'-':>8} {'-':>5} {'-':>7} {'(not synced)':<25}")
            continue
        rng = f"{d['min_date']}..{d['max_date']}" if (d["min_date"] or d["max_date"]) else "-"
        sym = str(d["symbol_count"]) if d["symbol_count"] else "-"
        src = ",".join(d["source_functions"]) or "-"
        lines.append(f"{d['dataset']:<16} {d['rows']:>8} {d['partitions']:>5} {sym:>7} {rng:<25} {src}")
    if status["last_validation"]:
        v = status["last_validation"]
        lines.append("")
        lines.append(
            f"Last validation: {v['status']} at {v['created_at']} "
            f"(errors={v['errors']}, warnings={v['warnings']})"
        )
    else:
        lines.append("")
        lines.append("Last validation: none (run `quantlab data validate`)")
    lines.append("")
    lines.append(f"Recorded data gaps ({len(status['gaps'])}):")
    for g in status["gaps"]:
        msg = g["message"]
        if len(msg) > 150:
            msg = msg[:147] + "..."
        lines.append(f"  - [{g['dataset']}/{g['code']}] {msg}")
    if status["last_runs"]:
        lines.append("")
        lines.append("Recent runs:")
        for r in status["last_runs"]:
            lines.append(
                f"  - {r['run_id']} {r['command']} status={r['status']} started={r['started_at']} "
                f"data_version={r.get('data_version') or '-'}"
            )
    return "\n".join(lines)


def status_json(status: dict[str, Any]) -> str:
    return json.dumps(status, ensure_ascii=False, indent=2, default=str)
