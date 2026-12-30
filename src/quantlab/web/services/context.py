"""Workspace context: warehouse metadata, latest dates, stock metadata, caching."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from quantlab.paper.util import CST
from quantlab.web.cache import TTLCache
from quantlab.web.config import ModeContext, query_time_payload
from quantlab.web.sqlite_ro import ro_connection


def read_warehouse_meta(meta_db: Path) -> dict[str, Any]:
    """Read lightweight warehouse metadata from data/meta.sqlite (read-only)."""
    out: dict[str, Any] = {
        "available": False,
        "data_version": None,
        "data_version_created_at": None,
        "data_version_note": None,
        "datasets": {},
        "latest_stock_date": None,
        "latest_index_date": None,
        "latest_calendar_date": None,
        "data_updated_at": None,
        "jobs": {},
        "runs": {},
        "gaps_count": None,
        "validation": {},
    }
    if not meta_db.exists():
        return out
    try:
        with ro_connection(meta_db, snapshot=True) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "data_versions" in tables:
                r = con.execute(
                    "SELECT version_id, created_at, note FROM data_versions ORDER BY created_at DESC, rowid DESC LIMIT 1"
                ).fetchone()
                if r:
                    out["data_version"] = r["version_id"]
                    out["data_version_created_at"] = r["created_at"]
                    out["data_version_note"] = r["note"]
            if "dataset_files" in tables:
                ds: dict[str, Any] = {}
                for r in con.execute(
                    "SELECT dataset, COUNT(*) AS n_files, COALESCE(SUM(rows),0) AS n_rows, MIN(min_date) AS min_date, "
                    "MAX(max_date) AS max_date, MAX(updated_at) AS updated_at FROM dataset_files GROUP BY dataset ORDER BY dataset"
                ).fetchall():
                    ds[r["dataset"]] = {
                        "dataset": r["dataset"],
                        "files": int(r["n_files"]),
                        "rows": int(r["n_rows"]),
                        "min_date": r["min_date"],
                        "max_date": r["max_date"],
                        "updated_at": r["updated_at"],
                    }
                out["datasets"] = ds
                out["latest_stock_date"] = (ds.get("stock_bars") or {}).get("max_date")
                out["latest_index_date"] = (ds.get("index_bars") or {}).get("max_date")
                out["latest_calendar_date"] = (ds.get("trade_calendar") or {}).get("max_date")
                dates = [v.get("updated_at") for v in ds.values() if v.get("updated_at")]
                out["data_updated_at"] = max(dates) if dates else out["data_version_created_at"]
            if "jobs" in tables:
                out["jobs"] = {str(r[0]): int(r[1]) for r in con.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall()}
            if "runs" in tables:
                out["runs"] = {str(r[0]): int(r[1]) for r in con.execute("SELECT status, COUNT(*) FROM runs GROUP BY status").fetchall()}
            if "gaps" in tables:
                out["gaps_count"] = int(con.execute("SELECT COUNT(*) FROM gaps").fetchone()[0])
            if "validation_reports" in tables:
                out["validation"] = {str(r[0]): int(r[1]) for r in con.execute("SELECT status, COUNT(*) FROM validation_reports GROUP BY status").fetchall()}
            out["available"] = True
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def load_stock_meta(standardized_dir: Path) -> dict[str, dict[str, Any]]:
    """symbol -> {name, exchange, board, list_date, industry} (cached separately by caller)."""
    import polars as pl

    meta: dict[str, dict[str, Any]] = {}
    sl = standardized_dir / "stock_list"
    if sl.exists():
        try:
            files = sorted(sl.glob("*.parquet"))
            if files:
                df = pl.read_parquet(files)
                for r in df.iter_rows(named=True):
                    sym = str(r.get("symbol") or "")
                    if not sym:
                        continue
                    meta[sym] = {
                        "symbol": sym,
                        "name": r.get("name"),
                        "exchange": r.get("exchange"),
                        "board": r.get("board"),
                        "list_date": str(r.get("list_date"))[:10] if r.get("list_date") is not None else None,
                        "industry": None,
                    }
        except Exception:  # noqa: BLE001
            pass
    ind = standardized_dir / "industry_csrc"
    if ind.exists():
        try:
            files = sorted(ind.glob("*.parquet"))
            if files:
                df = pl.read_parquet(files)
                cols = df.columns
                date_col = "effective_date" if "effective_date" in cols else ("date" if "date" in cols else None)
                if "symbol" in cols and "industry_name" in cols:
                    if date_col:
                        df = df.sort([date_col])
                    latest = df.group_by("symbol").last()
                    for r in latest.iter_rows(named=True):
                        sym = str(r.get("symbol") or "")
                        if sym in meta:
                            meta[sym]["industry"] = r.get("industry_name") or r.get("industry_code")
        except Exception:  # noqa: BLE001
            pass
    return meta


class WorkspaceContext:
    """Per-request context: mode paths, cache, data metadata."""

    def __init__(self, mode_ctx: ModeContext, cache: TTLCache):
        self.mode_ctx = mode_ctx
        self.cache = cache
        self.settings = mode_ctx.settings
        self.mode = mode_ctx.mode
        self.replay_window = mode_ctx.replay_window
        self.artifacts_dir = mode_ctx.artifacts_dir
        self.data_dir = mode_ctx.data_dir
        self._fingerprint: str | None = None

    @property
    def fingerprint(self) -> str:
        if self._fingerprint is None:
            self._fingerprint = self.mode_ctx.fingerprint()
        return self._fingerprint

    def cached(self, namespace: str, params: dict[str, Any], loader: Any, *, ttl: float | None = None) -> Any:
        key = self.cache.make_key(namespace, params, self.fingerprint)
        return self.cache.get_or_set(key, loader, ttl=ttl)

    # ---- warehouse metadata (shared across modes; demo overrides)
    def warehouse_meta(self) -> dict[str, Any]:
        if self.mode == "DEMO":
            from quantlab.web.services import demo

            return demo.demo_warehouse_meta()
        return self.cached(
            "warehouse_meta", {}, lambda: read_warehouse_meta(self.mode_ctx.meta_db), ttl=20.0
        )

    def data_version(self) -> str | None:
        if self.mode == "DEMO":
            return "demo_dv_synthetic_v1"
        return self.warehouse_meta().get("data_version")

    def latest_stock_date(self) -> str | None:
        if self.mode == "DEMO":
            return "2026-12-29"
        return self.warehouse_meta().get("latest_stock_date")

    def latest_index_date(self) -> str | None:
        if self.mode == "DEMO":
            return "2026-12-29"
        return self.warehouse_meta().get("latest_index_date")

    def latest_complete_trading_day(self) -> str | None:
        """Latest trading day for which BOTH stock_bars and index_bars exist.

        During a partial update one dataset can advance earlier than the other;
        the complete-day marker (used by topbar/meta/health "latest trading day")
        must not jump ahead to the partial date. Actual per-dataset dates remain
        exposed separately as latest_stock_date / latest_index_date.
        """
        stock = self.latest_stock_date()
        index = self.latest_index_date()
        if stock and index:
            return min(str(stock)[:10], str(index)[:10])
        return None

    def stock_meta(self) -> dict[str, dict[str, Any]]:
        if self.mode == "DEMO":
            from quantlab.web.services import demo

            return demo.demo_stock_meta()
        return self.cached(
            "stock_meta", {}, lambda: load_stock_meta(self.mode_ctx.standardized_dir), ttl=300.0
        )

    def enrich_symbol(self, symbol: str) -> dict[str, Any]:
        m = self.stock_meta().get(symbol) or {}
        return {
            "symbol": symbol,
            "name": m.get("name"),
            "industry": m.get("industry"),
            "exchange": m.get("exchange"),
            "board": m.get("board"),
        }

    def base_envelope(self) -> dict[str, Any]:
        meta = self.warehouse_meta()
        return {
            "data_mode": self.mode,
            "data_mode_label": self.mode_ctx.mode_info["label"],
            "replay_window": self.replay_window if self.mode == "HISTORICAL_REPLAY" else None,
            "data_version": meta.get("data_version"),
            "latest_trading_day": self.latest_complete_trading_day(),
            "latest_stock_date": meta.get("latest_stock_date"),
            "latest_index_date": meta.get("latest_index_date"),
            "data_updated_at": meta.get("data_updated_at"),
            "artifact_version": self.fingerprint,
            "read_only": True,
            **query_time_payload(),
        }

    def market_today_cst(self) -> str:
        return dt.datetime.now(CST).date().isoformat()
