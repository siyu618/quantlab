"""Local FactorStore: versioned Parquet factor cache + SQLite index.

Cache key (core, separate from date range):
    factor_id, implementation_hash, parameters, window_config, data_version,
    preprocessing config hash, universe config hash, required dependency fields

Raw and preprocessed factor panels live in separate layers:
``artifacts/factors/store/raw/`` and ``artifacts/factors/store/preprocessed/``.
The date range is part of the record path so a cached panel covering the
requested range can be sliced without recomputation (incremental reuse);
a different data version / implementation / parameter / preprocessing /
universe configuration produces a different key and therefore a cache miss.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.storage.parquet import read_parquet, write_parquet_atomic
from quantlab.timeutil import now_iso

LAYERS = ("raw", "preprocessed")

_INDEX_SQL = """
CREATE TABLE IF NOT EXISTS factor_cache (
    cache_key TEXT NOT NULL,
    layer TEXT NOT NULL,
    factor_id TEXT NOT NULL,
    implementation_hash TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    window_config_json TEXT NOT NULL,
    data_version TEXT NOT NULL,
    preprocessing_hash TEXT NOT NULL,
    universe_hash TEXT NOT NULL,
    dependencies_json TEXT NOT NULL,
    range_start TEXT NOT NULL,
    range_end TEXT NOT NULL,
    path TEXT NOT NULL,
    rows INTEGER NOT NULL,
    symbols INTEGER NOT NULL,
    min_date TEXT,
    max_date TEXT,
    stale_rows INTEGER NOT NULL DEFAULT 0,
    factor_version TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (cache_key, layer, factor_id, range_start, range_end)
)
"""


def _canonical(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def _to_iso(value: dt.date | str) -> str:
    return value.isoformat() if isinstance(value, dt.date) else str(value)


def factor_cache_key(
    *,
    factor_id: str,
    implementation_hash: str,
    parameters: dict[str, Any] | None,
    window_config: dict[str, Any] | None,
    data_version: str,
    preprocessing_hash: str = "",
    universe_hash: str = "",
    dependencies: list[str] | tuple[str, ...] = (),
) -> str:
    """Stable core cache key (independent of the date range)."""
    blob = {
        "factor_id": factor_id,
        "implementation_hash": implementation_hash,
        "parameters": parameters or {},
        "window_config": window_config or {},
        "data_version": data_version,
        "preprocessing_hash": preprocessing_hash or "",
        "universe_hash": universe_hash or "",
        "dependencies": sorted(str(x) for x in dependencies),
    }
    return "fk_" + hashlib.sha256(_canonical(blob).encode("utf-8")).hexdigest()[:20]


@dataclass
class FactorStore:
    artifacts_dir: Path

    def __post_init__(self) -> None:
        self.artifacts_dir = Path(self.artifacts_dir)
        self.root = self.artifacts_dir / "factors" / "store"
        self._db_path = self.root / "index.sqlite"
        self.root.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute(_INDEX_SQL)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self._db_path))
        con.row_factory = sqlite3.Row
        return con

    # ------------------------------------------------------------- paths
    def _panel_path(
        self, layer: str, factor_id: str, core_key: str, start: dt.date, end: dt.date
    ) -> Path:
        if layer not in LAYERS:
            raise ValueError(f"layer must be one of {LAYERS}")
        return (
            self.root
            / layer
            / factor_id
            / f"{core_key}_{_to_iso(start)}_{_to_iso(end)}.parquet"
        )

    # -------------------------------------------------------------- save
    def save(
        self,
        panel: pl.DataFrame,
        *,
        layer: str,
        factor_id: str,
        implementation_hash: str,
        parameters: dict[str, Any] | None,
        window_config: dict[str, Any] | None,
        data_version: str,
        start: dt.date,
        end: dt.date,
        preprocessing_hash: str = "",
        universe_hash: str = "",
        dependencies: list[str] | tuple[str, ...] = (),
        factor_version: str = "",
        extra: dict[str, Any] | None = None,
        overwrite: bool = True,
    ) -> dict[str, Any]:
        core_key = factor_cache_key(
            factor_id=factor_id,
            implementation_hash=implementation_hash,
            parameters=parameters,
            window_config=window_config,
            data_version=data_version,
            preprocessing_hash=preprocessing_hash,
            universe_hash=universe_hash,
            dependencies=dependencies,
        )
        path = self._panel_path(layer, factor_id, core_key, start, end)
        record = {
            "cache_key": core_key,
            "layer": layer,
            "factor_id": factor_id,
            "implementation_hash": implementation_hash,
            "parameters_json": _canonical(parameters or {}),
            "window_config_json": _canonical(window_config or {}),
            "data_version": data_version,
            "preprocessing_hash": preprocessing_hash or "",
            "universe_hash": universe_hash or "",
            "dependencies_json": _canonical(sorted(str(x) for x in dependencies)),
            "range_start": _to_iso(start),
            "range_end": _to_iso(end),
            "path": str(path),
            "rows": int(panel.height),
            "symbols": int(panel["symbol"].n_unique()) if panel.height else 0,
            "min_date": _to_iso(panel["date"].min()) if panel.height else None,
            "max_date": _to_iso(panel["date"].max()) if panel.height else None,
            "stale_rows": int(panel["stale_flag"].sum()) if "stale_flag" in panel.columns else 0,
            "factor_version": factor_version or "",
            "extra_json": _canonical(extra or {}),
            "created_at": now_iso(),
        }
        existing = self.get(factor_id, layer, core_key, start, end)
        if existing is not None and not overwrite and Path(existing["path"]).exists():
            return existing
        write_parquet_atomic(panel.sort("symbol", "date"), path)
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO factor_cache (
                    cache_key, layer, factor_id, implementation_hash, parameters_json,
                    window_config_json, data_version, preprocessing_hash, universe_hash,
                    dependencies_json, range_start, range_end, path, rows, symbols,
                    min_date, max_date, stale_rows, factor_version, extra_json, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(cache_key, layer, factor_id, range_start, range_end) DO UPDATE SET
                    implementation_hash=excluded.implementation_hash,
                    parameters_json=excluded.parameters_json,
                    window_config_json=excluded.window_config_json,
                    data_version=excluded.data_version,
                    preprocessing_hash=excluded.preprocessing_hash,
                    universe_hash=excluded.universe_hash,
                    dependencies_json=excluded.dependencies_json,
                    path=excluded.path,
                    rows=excluded.rows,
                    symbols=excluded.symbols,
                    min_date=excluded.min_date,
                    max_date=excluded.max_date,
                    stale_rows=excluded.stale_rows,
                    factor_version=excluded.factor_version,
                    extra_json=excluded.extra_json,
                    created_at=excluded.created_at
                """,
                (
                    record["cache_key"],
                    record["layer"],
                    record["factor_id"],
                    record["implementation_hash"],
                    record["parameters_json"],
                    record["window_config_json"],
                    record["data_version"],
                    record["preprocessing_hash"],
                    record["universe_hash"],
                    record["dependencies_json"],
                    record["range_start"],
                    record["range_end"],
                    record["path"],
                    record["rows"],
                    record["symbols"],
                    record["min_date"],
                    record["max_date"],
                    record["stale_rows"],
                    record["factor_version"],
                    record["extra_json"],
                    record["created_at"],
                ),
            )
        return record

    # -------------------------------------------------------------- read
    def get(
        self,
        factor_id: str,
        layer: str,
        core_key: str,
        start: dt.date,
        end: dt.date,
    ) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                """SELECT * FROM factor_cache
                   WHERE cache_key=? AND layer=? AND factor_id=?
                     AND range_start=? AND range_end=?""",
                (core_key, layer, factor_id, _to_iso(start), _to_iso(end)),
            ).fetchone()
        return dict(row) if row else None

    def load_covering(
        self,
        *,
        layer: str,
        factor_id: str,
        implementation_hash: str,
        parameters: dict[str, Any] | None,
        window_config: dict[str, Any] | None,
        data_version: str,
        start: dt.date,
        end: dt.date,
        preprocessing_hash: str = "",
        universe_hash: str = "",
        dependencies: list[str] | tuple[str, ...] = (),
    ) -> tuple[pl.DataFrame | None, dict[str, Any] | None]:
        """Return a cached panel sliced to ``[start, end]`` if a covering entry exists."""
        core_key = factor_cache_key(
            factor_id=factor_id,
            implementation_hash=implementation_hash,
            parameters=parameters,
            window_config=window_config,
            data_version=data_version,
            preprocessing_hash=preprocessing_hash,
            universe_hash=universe_hash,
            dependencies=dependencies,
        )
        with self._connect() as con:
            rows = con.execute(
                """SELECT * FROM factor_cache
                   WHERE cache_key=? AND layer=? AND factor_id=?
                     AND range_start <= ? AND range_end >= ?
                   ORDER BY range_start ASC, range_end DESC""",
                (core_key, layer, factor_id, _to_iso(start), _to_iso(end)),
            ).fetchall()
        for row in rows:
            rec = dict(row)
            path = Path(rec["path"])
            if not path.exists():
                # stale index entry: remove and continue
                self._delete_entry(rec)
                continue
            frame = read_parquet(path)
            frame = frame.filter(
                (pl.col("date") >= pl.lit(start, dtype=pl.Date))
                & (pl.col("date") <= pl.lit(end, dtype=pl.Date))
            )
            return frame, rec
        return None, None

    def load_exact(
        self,
        *,
        layer: str,
        factor_id: str,
        implementation_hash: str,
        parameters: dict[str, Any] | None,
        window_config: dict[str, Any] | None,
        data_version: str,
        start: dt.date,
        end: dt.date,
        preprocessing_hash: str = "",
        universe_hash: str = "",
        dependencies: list[str] | tuple[str, ...] = (),
    ) -> tuple[pl.DataFrame | None, dict[str, Any] | None]:
        core_key = factor_cache_key(
            factor_id=factor_id,
            implementation_hash=implementation_hash,
            parameters=parameters,
            window_config=window_config,
            data_version=data_version,
            preprocessing_hash=preprocessing_hash,
            universe_hash=universe_hash,
            dependencies=dependencies,
        )
        rec = self.get(factor_id, layer, core_key, start, end)
        if rec is None:
            return None, None
        path = Path(rec["path"])
        if not path.exists():
            self._delete_entry(rec)
            return None, None
        return read_parquet(path), rec

    # ---------------------------------------------------------- management
    def _delete_entry(self, rec: dict[str, Any]) -> None:
        with self._connect() as con:
            con.execute(
                """DELETE FROM factor_cache WHERE cache_key=? AND layer=? AND factor_id=?
                   AND range_start=? AND range_end=?""",
                (rec["cache_key"], rec["layer"], rec["factor_id"], rec["range_start"], rec["range_end"]),
            )

    def invalidate(
        self,
        *,
        factor_id: str | None = None,
        layer: str | None = None,
        data_version: str | None = None,
        delete_files: bool = True,
    ) -> int:
        clauses: list[str] = []
        args: list[Any] = []
        if factor_id is not None:
            clauses.append("factor_id = ?")
            args.append(factor_id)
        if layer is not None:
            clauses.append("layer = ?")
            args.append(layer)
        if data_version is not None:
            clauses.append("data_version = ?")
            args.append(data_version)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._connect() as con:
            rows = [dict(r) for r in con.execute(f"SELECT * FROM factor_cache{where}", args).fetchall()]
            con.execute(f"DELETE FROM factor_cache{where}", args)
        if delete_files:
            for rec in rows:
                p = Path(rec["path"])
                if p.exists():
                    p.unlink()
        return len(rows)

    def entries(
        self,
        *,
        factor_id: str | None = None,
        layer: str | None = None,
        data_version: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        args: list[Any] = []
        if factor_id is not None:
            clauses.append("factor_id = ?")
            args.append(factor_id)
        if layer is not None:
            clauses.append("layer = ?")
            args.append(layer)
        if data_version is not None:
            clauses.append("data_version = ?")
            args.append(data_version)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._connect() as con:
            rows = [dict(r) for r in con.execute(f"SELECT * FROM factor_cache{where} ORDER BY factor_id, layer, range_start", args).fetchall()]
        return rows

    def status(self) -> dict[str, Any]:
        rows = self.entries()
        missing_files = [r for r in rows if not Path(r["path"]).exists()]
        total_bytes = sum(Path(r["path"]).stat().st_size for r in rows if Path(r["path"]).exists())
        by_layer: dict[str, int] = {}
        by_factor: dict[str, int] = {}
        for r in rows:
            by_layer[r["layer"]] = by_layer.get(r["layer"], 0) + 1
            by_factor[r["factor_id"]] = by_factor.get(r["factor_id"], 0) + 1
        return {
            "root": str(self.root),
            "entries": len(rows),
            "entries_by_layer": by_layer,
            "entries_by_factor": by_factor,
            "missing_files": len(missing_files),
            "total_bytes": total_bytes,
            "total_mb": round(total_bytes / 1024 / 1024, 3),
            "data_versions": sorted({r["data_version"] for r in rows}),
            "index_db": str(self._db_path),
        }

    def stats(self) -> dict[str, Any]:
        return self.status()
