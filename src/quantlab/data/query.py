"""Query helpers over DuckDB views of the standardized Parquet datasets."""

from __future__ import annotations

import datetime as dt

import polars as pl

from quantlab import schemas
from quantlab.errors import QuantlabError
from quantlab.storage.store import DataStore
from quantlab.timeutil import to_iso


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_dataset_sql(
    dataset: str,
    *,
    symbol: str | None = None,
    start: dt.date | None = None,
    end: dt.date | None = None,
    limit: int | None = 100,
) -> str:
    if dataset not in schemas.SPECS:
        raise QuantlabError(
            f"unknown dataset {dataset!r}; available: {', '.join(schemas.SPECS)}"
        )
    spec = schemas.SPECS[dataset]
    clauses: list[str] = []
    if symbol:
        if "symbol" not in spec.schema:
            raise QuantlabError(f"dataset {dataset} has no 'symbol' column")
        clauses.append(f"symbol = {_sql_literal(symbol)}")
    if spec.date_column:
        if start is not None:
            clauses.append(f"{spec.date_column} >= DATE {_sql_literal(to_iso(start)[:10])}")
        if end is not None:
            clauses.append(f"{spec.date_column} <= DATE {_sql_literal(to_iso(end)[:10])}")
    elif start is not None or end is not None:
        raise QuantlabError(f"dataset {dataset} has no date column for --start/--end")
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    order = ", ".join(spec.sort_keys)
    sql = f"SELECT * FROM {dataset}{where} ORDER BY {order}"
    if limit is not None and limit > 0:
        sql += f" LIMIT {int(limit)}"
    return sql


def run_dataset_query(store: DataStore, dataset: str, **kwargs) -> pl.DataFrame:
    sql = build_dataset_sql(dataset, **kwargs)
    return store.run_sql(sql)


def run_custom_query(store: DataStore, sql: str) -> pl.DataFrame:
    if not sql.strip():
        raise QuantlabError("empty SQL query")
    return store.run_sql(sql)


def available_views(store: DataStore) -> list[str]:
    return store.refresh_views()
