"""Phase 7.0 P1 data completeness report (read-only warehouse inspection)."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quantlab.config import Settings  # noqa: E402
from quantlab.paper.util import iso_ts  # noqa: E402
from quantlab.storage.store import DataStore  # noqa: E402


def main() -> int:
    store = DataStore(Settings())
    dv = store.compute_data_version(record=False)
    datasets = ["stock_bars", "index_bars", "trade_calendar", "stock_dividends", "adj_factors", "suspensions", "st_status", "delistings", "stock_list", "limit_status", "trading_status_history"]
    out = {"schema": "quantlab.phase7_data_completeness.v1", "checked_at": iso_ts(), "data_version": dv, "datasets": {}}
    for ds in datasets:
        try:
            df = store.read_dataset(ds)
            date_cols = [c for c in ("date", "trade_date", "ex_date", "effective_date", "delist_date", "start_date", "suspend_start") if c in df.columns]
            latest = None
            for c in date_cols:
                m = df[c].max()
                if m is not None and (latest is None or str(m) > str(latest)):
                    latest = m
            files = store.dataset_files(ds)
            mtimes = [f.stat().st_mtime for f in files]
            out["datasets"][ds] = {
                "rows": df.height,
                "columns": df.columns,
                "latest_date": latest.isoformat() if isinstance(latest, dt.date) else (str(latest)[:10] if latest else None),
                "n_partition_files": len(files),
                "last_file_mtime_utc": iso_ts(dt.datetime.fromtimestamp(max(mtimes), tz=dt.UTC)) if mtimes else None,
                "status": "PRESENT" if df.height else "EMPTY",
            }
        except Exception as exc:  # noqa: BLE001
            out["datasets"][ds] = {"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"}
    idx = store.read_dataset("index_bars")
    out["index_symbols"] = sorted(idx["symbol"].unique().to_list()) if idx.height else []
    out["required_indices"] = {s: {
        "present": s in out["index_symbols"],
        "latest_date": (idx.filter(idx["symbol"] == s)["date"].max().isoformat() if idx.height and s in out["index_symbols"] else None),
    } for s in ("000300", "000905", "000852", "932000")}
    out["stock_bars_latest_date"] = out["datasets"].get("stock_bars", {}).get("latest_date")
    out["index_bars_latest_date"] = out["datasets"].get("index_bars", {}).get("latest_date")
    out["note"] = "exchange close 15:00 CST is not local publication time; warehouse latest dates and file mtimes are recorded explicitly"
    target = Path(store.settings.artifacts_dir) / "paper" / "data_completeness.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"data_version": dv, "stock_bars_latest": out["stock_bars_latest_date"], "index_bars_latest": out["index_bars_latest_date"], "required_indices": out["required_indices"], "report": str(target)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
