"""DuckDB view layer over standardized Parquet files."""

from __future__ import annotations

from pathlib import Path

import duckdb
import polars as pl

from quantlab import schemas


def _sql_quote(path: str) -> str:
    return path.replace("'", "''")


def refresh_views(standardized_dir: Path, duckdb_path: Path) -> list[str]:
    """Create/replace one DuckDB view per dataset that has Parquet files.

    Views are named exactly like the datasets (e.g. ``etf_bars``) and are the
    tables available to ``quantlab data query``.
    """
    import time

    duckdb_path.parent.mkdir(parents=True, exist_ok=True)
    views: list[str] = []
    last_exc: Exception | None = None
    for attempt in range(6):
        con = None
        try:
            con = duckdb.connect(str(duckdb_path))
            views = []
            for dataset in schemas.SPECS:
                ds_dir = standardized_dir / dataset
                files = sorted(ds_dir.glob("*.parquet")) if ds_dir.exists() else []
                if not files:
                    con.execute(f"DROP VIEW IF EXISTS {dataset}")
                    continue
                glob = _sql_quote(str(ds_dir / "*.parquet"))
                con.execute(
                    f"CREATE OR REPLACE VIEW {dataset} AS "
                    f"SELECT * FROM read_parquet('{glob}', hive_partitioning=false, union_by_name=true)"
                )
                views.append(dataset)
            return views
        except Exception as exc:  # noqa: BLE001 - retry on cross-process file lock
            last_exc = exc
            if "lock" not in str(exc).lower() or attempt >= 5:
                raise
            time.sleep(1.0 + attempt)
        finally:
            if con is not None:
                con.close()
    if last_exc is not None:  # pragma: no cover
        raise last_exc
    return views


def run_sql(duckdb_path: Path, sql: str) -> pl.DataFrame:
    con = duckdb.connect(str(duckdb_path))
    try:
        head = sql.lstrip().split(None, 1)[0].lower() if sql.strip() else ""
        if head in {"select", "with", "describe", "show", "pragma", "explain", "summarize"}:
            rel = con.sql(sql)
            if rel is None:
                return pl.DataFrame()
            arrow_table = rel.to_arrow_table()
            return pl.from_arrow(arrow_table, rechunk=True)  # type: ignore[return-value]
        con.execute(sql)
        return pl.DataFrame()
    finally:
        con.close()
