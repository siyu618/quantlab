"""SQLite metadata store: runs, provenance, checkpoints, versions, jobs."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    command TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    params_json TEXT,
    data_version TEXT,
    error TEXT,
    summary_json TEXT
);
CREATE TABLE IF NOT EXISTS dataset_files (
    dataset TEXT NOT NULL,
    partition_key TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    rows INTEGER NOT NULL,
    min_date TEXT,
    max_date TEXT,
    updated_at TEXT NOT NULL,
    run_id TEXT,
    provider TEXT,
    source_function TEXT,
    PRIMARY KEY (dataset, partition_key)
);
CREATE TABLE IF NOT EXISTS provenance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    dataset TEXT NOT NULL,
    partition_key TEXT,
    provider TEXT,
    provider_version TEXT,
    source_function TEXT NOT NULL,
    source_params_json TEXT,
    source_url TEXT,
    fetched_at TEXT,
    latency_s REAL,
    rows INTEGER,
    status TEXT,
    error TEXT,
    note TEXT,
    raw_rel_path TEXT
);
CREATE TABLE IF NOT EXISTS data_versions (
    version_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    run_id TEXT,
    manifest_json TEXT NOT NULL,
    note TEXT
);
CREATE TABLE IF NOT EXISTS task_checkpoints (
    dataset TEXT NOT NULL,
    partition_key TEXT NOT NULL,
    signature TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    updated_at TEXT NOT NULL,
    run_id TEXT,
    PRIMARY KEY (dataset, partition_key, signature)
);
CREATE TABLE IF NOT EXISTS gaps (
    dataset TEXT NOT NULL,
    code TEXT NOT NULL,
    message TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    run_id TEXT,
    PRIMARY KEY (dataset, code)
);
CREATE TABLE IF NOT EXISTS validation_reports (
    validation_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    errors INTEGER NOT NULL,
    warnings INTEGER NOT NULL,
    report_path TEXT,
    report_json TEXT
);
CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    config_json TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    data_version TEXT,
    metrics_json TEXT NOT NULL,
    artifacts_dir TEXT NOT NULL,
    report_path TEXT
);
CREATE INDEX IF NOT EXISTS idx_provenance_dataset ON provenance(dataset, partition_key);
CREATE INDEX IF NOT EXISTS idx_provenance_run ON provenance(run_id);
"""


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


class MetadataDB:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def init_schema(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(SCHEMA_SQL)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(str(self.path), timeout=30.0)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    # ------------------------------------------------------------------ runs
    def create_run(
        self,
        run_id: str,
        command: str,
        started_at: str,
        params: dict[str, Any] | None = None,
    ) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO runs(run_id, command, status, started_at, params_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (run_id, command, "running", started_at, _dumps(params or {})),
            )

    def finish_run(
        self,
        run_id: str,
        status: str,
        finished_at: str,
        *,
        data_version: str | None = None,
        error: str | None = None,
        summary: dict[str, Any] | None = None,
    ) -> None:
        with self._connect() as con:
            con.execute(
                "UPDATE runs SET status=?, finished_at=?, data_version=?, error=?, summary_json=? "
                "WHERE run_id=?",
                (
                    status,
                    finished_at,
                    data_version,
                    error,
                    _dumps(summary) if summary is not None else None,
                    run_id,
                ),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return _row(row) if row else None

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT * FROM runs ORDER BY started_at DESC, run_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row(r) for r in rows]

    # --------------------------------------------------------- dataset files
    def upsert_dataset_file(
        self,
        *,
        dataset: str,
        partition_key: str,
        rel_path: str,
        sha256: str,
        rows: int,
        min_date: str | None,
        max_date: str | None,
        updated_at: str,
        run_id: str | None,
        provider: str | None,
        source_function: str | None,
    ) -> None:
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO dataset_files(dataset, partition_key, rel_path, sha256, rows,
                    min_date, max_date, updated_at, run_id, provider, source_function)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dataset, partition_key) DO UPDATE SET
                    rel_path=excluded.rel_path, sha256=excluded.sha256, rows=excluded.rows,
                    min_date=excluded.min_date, max_date=excluded.max_date,
                    updated_at=excluded.updated_at, run_id=excluded.run_id,
                    provider=excluded.provider, source_function=excluded.source_function
                """,
                (
                    dataset,
                    partition_key,
                    rel_path,
                    sha256,
                    rows,
                    min_date,
                    max_date,
                    updated_at,
                    run_id,
                    provider,
                    source_function,
                ),
            )

    def list_dataset_files(self, dataset: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as con:
            if dataset:
                rows = con.execute(
                    "SELECT * FROM dataset_files WHERE dataset=? ORDER BY partition_key",
                    (dataset,),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM dataset_files ORDER BY dataset, partition_key"
                ).fetchall()
        return [_row(r) for r in rows]

    def get_dataset_file(self, dataset: str, partition_key: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM dataset_files WHERE dataset=? AND partition_key=?",
                (dataset, partition_key),
            ).fetchone()
        return _row(row) if row else None

    # ------------------------------------------------------------ provenance
    def add_provenance(self, records: Iterable[dict[str, Any]]) -> None:
        rows = list(records)
        if not rows:
            return
        cols = (
            "run_id",
            "dataset",
            "partition_key",
            "provider",
            "provider_version",
            "source_function",
            "source_params_json",
            "source_url",
            "fetched_at",
            "latency_s",
            "rows",
            "status",
            "error",
            "note",
            "raw_rel_path",
        )
        with self._connect() as con:
            con.executemany(
                f"INSERT INTO provenance({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                [tuple(r.get(c) for c in cols) for r in rows],
            )

    def list_provenance(
        self,
        *,
        dataset: str | None = None,
        partition_key: str | None = None,
        run_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if dataset:
            clauses.append("dataset=?")
            params.append(dataset)
        if partition_key:
            clauses.append("partition_key=?")
            params.append(partition_key)
        if run_id:
            clauses.append("run_id=?")
            params.append(run_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as con:
            rows = con.execute(
                f"SELECT * FROM provenance {where} ORDER BY id DESC LIMIT ?", params
            ).fetchall()
        return [_row(r) for r in rows]

    # ----------------------------------------------------------- checkpoints
    def set_checkpoint(
        self,
        *,
        dataset: str,
        partition_key: str,
        signature: str,
        status: str,
        detail: str | None,
        updated_at: str,
        run_id: str,
    ) -> None:
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO task_checkpoints(dataset, partition_key, signature, status, detail,
                    updated_at, run_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dataset, partition_key, signature) DO UPDATE SET
                    status=excluded.status, detail=excluded.detail,
                    updated_at=excluded.updated_at, run_id=excluded.run_id
                """,
                (dataset, partition_key, signature, status, detail, updated_at, run_id),
            )

    def get_checkpoint(
        self, dataset: str, partition_key: str, signature: str
    ) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM task_checkpoints WHERE dataset=? AND partition_key=? AND signature=?",
                (dataset, partition_key, signature),
            ).fetchone()
        return _row(row) if row else None

    def list_checkpoints(self, signature: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as con:
            if signature:
                rows = con.execute(
                    "SELECT * FROM task_checkpoints WHERE signature=? ORDER BY dataset, partition_key",
                    (signature,),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM task_checkpoints ORDER BY dataset, partition_key"
                ).fetchall()
        return [_row(r) for r in rows]

    # ------------------------------------------------------------------ gaps
    def upsert_gaps(
        self, gaps: Iterable[Any], *, run_id: str | None, recorded_at: str
    ) -> None:
        with self._connect() as con:
            for g in gaps:
                dataset = g.dataset if hasattr(g, "dataset") else g["dataset"]
                code = g.code if hasattr(g, "code") else g["code"]
                message = g.message if hasattr(g, "message") else g["message"]
                con.execute(
                    """
                    INSERT INTO gaps(dataset, code, message, recorded_at, run_id)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(dataset, code) DO UPDATE SET
                        message=excluded.message, recorded_at=excluded.recorded_at,
                        run_id=excluded.run_id
                    """,
                    (dataset, code, message, recorded_at, run_id),
                )

    def delete_gaps(self, dataset: str, codes: Iterable[str]) -> None:
        codes = list(codes)
        if not codes:
            return
        placeholders = ", ".join("?" for _ in codes)
        with self._connect() as con:
            con.execute(
                f"DELETE FROM gaps WHERE dataset=? AND code IN ({placeholders})",
                [dataset, *codes],
            )

    def list_gaps(self, dataset: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as con:
            if dataset:
                rows = con.execute(
                    "SELECT * FROM gaps WHERE dataset=? ORDER BY dataset, code", (dataset,)
                ).fetchall()
            else:
                rows = con.execute("SELECT * FROM gaps ORDER BY dataset, code").fetchall()
        return [_row(r) for r in rows]

    # --------------------------------------------------------- data versions
    def record_data_version(
        self, *, version_id: str, created_at: str, run_id: str | None, manifest: Any, note: str | None
    ) -> None:
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO data_versions(version_id, created_at, run_id, manifest_json, note)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(version_id) DO UPDATE SET
                    created_at=excluded.created_at, run_id=excluded.run_id,
                    manifest_json=excluded.manifest_json, note=excluded.note
                """,
                (version_id, created_at, run_id, _dumps(manifest), note),
            )

    def get_data_version(self, version_id: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM data_versions WHERE version_id=?", (version_id,)
            ).fetchone()
        if not row:
            return None
        out = _row(row)
        out["manifest"] = json.loads(out["manifest_json"])
        return out

    def latest_data_version(self) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM data_versions ORDER BY created_at DESC, version_id DESC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        out = _row(row)
        out["manifest"] = json.loads(out["manifest_json"])
        return out

    def list_data_versions(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT version_id, created_at, run_id, note FROM data_versions "
                "ORDER BY created_at DESC, version_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row(r) for r in rows]

    # ------------------------------------------------------------ validation
    def record_validation(
        self,
        *,
        validation_id: str,
        created_at: str,
        status: str,
        errors: int,
        warnings: int,
        report_path: str | None,
        report_json: dict[str, Any],
    ) -> None:
        with self._connect() as con:
            con.execute(
                """
                INSERT OR REPLACE INTO validation_reports(
                    validation_id, created_at, status, errors, warnings, report_path, report_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    validation_id,
                    created_at,
                    status,
                    errors,
                    warnings,
                    report_path,
                    _dumps(report_json),
                ),
            )

    def latest_validation(self) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM validation_reports ORDER BY created_at DESC, validation_id DESC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        out = _row(row)
        out["report"] = json.loads(out["report_json"])
        return out

    # ----------------------------------------------------------- backtests
    def record_backtest_run(
        self,
        *,
        run_id: str,
        created_at: str,
        config_json: str,
        config_hash: str,
        input_hash: str,
        data_version: str | None,
        metrics_json: str,
        artifacts_dir: str,
        report_path: str | None,
    ) -> None:
        with self._connect() as con:
            con.execute(
                """
                INSERT OR REPLACE INTO backtest_runs(run_id, created_at, config_json,
                    config_hash, input_hash, data_version, metrics_json, artifacts_dir, report_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    created_at,
                    config_json,
                    config_hash,
                    input_hash,
                    data_version,
                    metrics_json,
                    artifacts_dir,
                    report_path,
                ),
            )

    def get_backtest_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute("SELECT * FROM backtest_runs WHERE run_id=?", (run_id,)).fetchone()
        return _row(row) if row else None

    def list_backtest_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT * FROM backtest_runs ORDER BY created_at DESC, run_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row(r) for r in rows]

    def update_backtest_report_path(self, run_id: str, report_path: str) -> None:
        with self._connect() as con:
            con.execute(
                "UPDATE backtest_runs SET report_path=? WHERE run_id=?", (report_path, run_id)
            )


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}  # noqa: SIM118 - sqlite3.Row iterates values
