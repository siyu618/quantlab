"""SQLite metadata store: runs, provenance, checkpoints, versions, jobs."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sqlite3
import tempfile
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# Serializes in-process writes (sync workers) and retries are handled by WAL +
# busy_timeout for cross-process access (e.g. status queries beside a job).
_STORE_LOCK = threading.RLock()


def store_lock() -> threading.RLock:
    return _STORE_LOCK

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
CREATE TABLE IF NOT EXISTS data_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset TEXT NOT NULL,
    partition_key TEXT NOT NULL,
    primary_key_json TEXT NOT NULL,
    change_type TEXT NOT NULL,
    changed_fields_json TEXT NOT NULL,
    old_values_json TEXT,
    new_values_json TEXT,
    old_sha256 TEXT,
    new_sha256 TEXT,
    policy TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    run_id TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    command TEXT NOT NULL,
    status TEXT NOT NULL,
    pid INTEGER,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    heartbeat_at TEXT,
    params_json TEXT,
    progress_json TEXT,
    log_path TEXT,
    run_id TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS portfolio_runs (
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
CREATE INDEX IF NOT EXISTS idx_revisions_dataset ON data_revisions(dataset, partition_key);
CREATE INDEX IF NOT EXISTS idx_revisions_run ON data_revisions(run_id);
"""


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


class MetadataDB:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def init_schema(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA_SQL)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(str(self.path), timeout=30.0)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA busy_timeout=30000")
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    @contextmanager
    def _connect_ro(self) -> Iterator[sqlite3.Connection | None]:
        """Read-only connection for pure reads; avoid new sidecars in the data directory.

        * WAL absent/empty: SQLite ``mode=ro&immutable=1`` (no -shm/-wal created).
        * Non-empty WAL with an existing ``-shm`` wal-index (normal active/uncheckpointed
          WAL): open the database directly with ``mode=ro`` (the sidecar already exists;
          no new data-dir files are created) and ``PRAGMA query_only=ON``.
        * Non-empty WAL **without** ``-shm`` (crash residual or read-only data directory):
          SQLite would need to create a wal-index sidecar in the data directory, so copy
          the database + WAL into a private temporary directory and read that snapshot
          there (``mode=ro`` + ``query_only=ON``); the temp directory is removed after the
          connection closes.  The copy is retried briefly because an active writer may
          checkpoint/remove the WAL mid-copy, in which case we fall back to the direct
          read-only URI.
        * Yields ``None`` when the database file does not exist so reads never create an
          empty database.
        """
        if not self.path.exists():
            yield None
            return
        wal = Path(str(self.path) + "-wal")
        shm = Path(str(self.path) + "-shm")
        try:
            wal_nonempty = wal.exists() and wal.stat().st_size > 0
        except OSError:
            wal_nonempty = False
        tmp_dir: Path | None = None
        con: sqlite3.Connection | None = None
        try:
            if not wal_nonempty:
                uri = f"file:{self.path}?mode=ro&immutable=1"
            elif shm.exists():
                uri = f"file:{self.path}?mode=ro"
            else:
                for _ in range(3):
                    try:
                        if not wal.exists() or wal.stat().st_size == 0:
                            break
                        cand_dir = Path(tempfile.mkdtemp(prefix="quantlab_meta_ro_"))
                        try:
                            snap = cand_dir / self.path.name
                            shutil.copy2(self.path, snap)
                            shutil.copy2(wal, Path(str(snap) + "-wal"))
                        except OSError:
                            shutil.rmtree(cand_dir, ignore_errors=True)
                            continue
                        tmp_dir = cand_dir
                        break
                    except OSError:
                        continue
                if tmp_dir is not None:
                    uri = f"file:{tmp_dir / self.path.name}?mode=ro"
                else:
                    try:
                        still_nonempty = wal.exists() and wal.stat().st_size > 0
                    except OSError:
                        still_nonempty = False
                    uri = (
                        f"file:{self.path}?mode=ro"
                        if still_nonempty
                        else f"file:{self.path}?mode=ro&immutable=1"
                    )
            con = sqlite3.connect(uri, uri=True, timeout=30.0)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA query_only=ON")
            con.execute("PRAGMA busy_timeout=30000")
            yield con
        finally:
            if con is not None:
                con.close()
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)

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
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return _row(row) if row else None

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect_ro() as con:
            if con is None:
                return []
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
        with store_lock(), self._connect() as con:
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
        with self._connect_ro() as con:
            if con is None:
                return []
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
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute(
                "SELECT * FROM dataset_files WHERE dataset=? AND partition_key=?",
                (dataset, partition_key),
            ).fetchone()
        return _row(row) if row else None

    def delete_dataset_file(self, dataset: str, partition_key: str) -> None:
        with store_lock(), self._connect() as con:
            con.execute(
                "DELETE FROM dataset_files WHERE dataset=? AND partition_key=?",
                (dataset, partition_key),
            )

    # ------------------------------------------------------- data revisions
    def add_revisions(self, records: Iterable[dict[str, Any]]) -> int:
        rows = list(records)
        if not rows:
            return 0
        cols = (
            "dataset",
            "partition_key",
            "primary_key_json",
            "change_type",
            "changed_fields_json",
            "old_values_json",
            "new_values_json",
            "old_sha256",
            "new_sha256",
            "policy",
            "detected_at",
            "run_id",
        )
        with store_lock(), self._connect() as con:
            con.executemany(
                f"INSERT INTO data_revisions({', '.join(cols)}) "
                f"VALUES ({', '.join('?' for _ in cols)})",
                [tuple(r.get(c) for c in cols) for r in rows],
            )
        return len(rows)

    def list_revisions(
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
        with self._connect_ro() as con:
            if con is None:
                return []
            rows = con.execute(
                f"SELECT * FROM data_revisions {where} ORDER BY id DESC LIMIT ?", params
            ).fetchall()
        return [_row(r) for r in rows]

    def revision_summary(self) -> list[dict[str, Any]]:
        with self._connect_ro() as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT dataset, change_type, COUNT(*) AS n FROM data_revisions "
                "GROUP BY dataset, change_type ORDER BY dataset, change_type"
            ).fetchall()
        return [_row(r) for r in rows]

    # ------------------------------------------------------------------ jobs
    def create_job(
        self,
        *,
        job_id: str,
        command: str,
        started_at: str,
        params: dict[str, Any] | None = None,
        pid: int | None = None,
        log_path: str | None = None,
        run_id: str | None = None,
        status: str = "running",
    ) -> None:
        with store_lock(), self._connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO jobs(job_id, command, status, pid, started_at, "
                "heartbeat_at, params_json, progress_json, log_path, run_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id,
                    command,
                    status,
                    pid,
                    started_at,
                    started_at,
                    _dumps(params or {}),
                    _dumps({}),
                    log_path,
                    run_id,
                ),
            )

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        progress: dict[str, Any] | None = None,
        heartbeat_at: str | None = None,
        run_id: str | None = None,
        error: str | None = None,
        finished_at: str | None = None,
        pid: int | None = None,
    ) -> None:
        sets: list[str] = []
        params: list[Any] = []
        if status is not None:
            sets.append("status=?")
            params.append(status)
        if progress is not None:
            sets.append("progress_json=?")
            params.append(_dumps(progress))
        if heartbeat_at is not None:
            sets.append("heartbeat_at=?")
            params.append(heartbeat_at)
        if run_id is not None:
            sets.append("run_id=?")
            params.append(run_id)
        if error is not None:
            sets.append("error=?")
            params.append(error)
        if finished_at is not None:
            sets.append("finished_at=?")
            params.append(finished_at)
        if pid is not None:
            sets.append("pid=?")
            params.append(pid)
        if not sets:
            return
        params.append(job_id)
        with store_lock(), self._connect() as con:
            con.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE job_id=?", params)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not row:
            return None
        out = _row(row)
        out["params"] = json.loads(out["params_json"] or "{}")
        out["progress"] = json.loads(out["progress_json"] or "{}")
        return out

    def latest_job(self, command_prefix: str | None = None) -> dict[str, Any] | None:
        with self._connect_ro() as con:
            if con is None:
                return None
            if command_prefix:
                row = con.execute(
                    "SELECT * FROM jobs WHERE command LIKE ? ORDER BY started_at DESC, job_id DESC LIMIT 1",
                    (command_prefix + "%",),
                ).fetchone()
            else:
                row = con.execute(
                    "SELECT * FROM jobs ORDER BY started_at DESC, job_id DESC LIMIT 1"
                ).fetchone()
        if not row:
            return None
        out = _row(row)
        out["params"] = json.loads(out["params_json"] or "{}")
        out["progress"] = json.loads(out["progress_json"] or "{}")
        return out

    def list_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect_ro() as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT * FROM jobs ORDER BY started_at DESC, job_id DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for row in rows:
            item = _row(row)
            item["params"] = json.loads(item["params_json"] or "{}")
            item["progress"] = json.loads(item["progress_json"] or "{}")
            out.append(item)
        return out

    # ------------------------------------------------------------ provenance
    def add_provenance(self, records: Iterable[dict[str, Any]]) -> None:
        rows = list(records)
        if not rows:
            return
        with store_lock():
            self._add_provenance_unlocked(rows)

    def _add_provenance_unlocked(self, rows: list[dict[str, Any]]) -> None:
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
        with self._connect_ro() as con:
            if con is None:
                return []
            rows = con.execute(
                f"SELECT * FROM provenance {where} ORDER BY id DESC LIMIT ?", params
            ).fetchall()
        return [_row(r) for r in rows]

    def provenance_summary(self) -> dict[str, Any]:
        """Aggregate upstream call stats by dataset/function/status."""
        with self._connect_ro() as con:
            if con is None:
                return {"by_function": [], "totals": {}}
            rows = con.execute(
                "SELECT dataset, source_function, status, COUNT(*) AS calls, "
                "COALESCE(SUM(rows), 0) AS rows, COALESCE(SUM(latency_s), 0.0) AS latency_s "
                "FROM provenance GROUP BY dataset, source_function, status "
                "ORDER BY dataset, source_function, status"
            ).fetchall()
            totals = con.execute(
                "SELECT COUNT(*) AS calls, COALESCE(SUM(latency_s), 0.0) AS latency_s, "
                "SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors, "
                "SUM(CASE WHEN status='empty' THEN 1 ELSE 0 END) AS empty, "
                "SUM(CASE WHEN status='skipped' THEN 1 ELSE 0 END) AS skipped "
                "FROM provenance"
            ).fetchone()
        return {
            "by_function": [_row(r) for r in rows],
            "totals": _row(totals) if totals else {},
        }

    def attempted_partitions(self, dataset: str) -> list[str]:
        """Partition keys for which at least one provider call was recorded."""
        with self._connect_ro() as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT DISTINCT partition_key FROM provenance WHERE dataset=? "
                "AND partition_key IS NOT NULL AND status IN ('ok','empty')",
                (dataset,),
            ).fetchall()
        return sorted(str(r["partition_key"]) for r in rows)

    def run_durations(self) -> dict[str, Any]:
        with self._connect_ro() as con:
            if con is None:
                return {}
            rows = con.execute(
                "SELECT command, status, started_at, finished_at FROM runs "
                "WHERE finished_at IS NOT NULL"
            ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            cmd = r["command"]
            entry = out.setdefault(
                cmd, {"runs": 0, "succeeded": 0, "partial": 0, "failed": 0, "wall_seconds": 0.0}
            )
            entry["runs"] += 1
            if r["status"] in entry:
                entry[r["status"]] += 1
            try:
                t0 = datetime_from_iso(r["started_at"])
                t1 = datetime_from_iso(r["finished_at"])
                entry["wall_seconds"] += max(0.0, (t1 - t0).total_seconds())
            except Exception:  # noqa: BLE001
                pass
        return {k: {**v, "wall_seconds": round(v["wall_seconds"], 2)} for k, v in out.items()}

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
        with store_lock(), self._connect() as con:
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
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute(
                "SELECT * FROM task_checkpoints WHERE dataset=? AND partition_key=? AND signature=?",
                (dataset, partition_key, signature),
            ).fetchone()
        return _row(row) if row else None

    def list_checkpoints(self, signature: str | None = None) -> list[dict[str, Any]]:
        with self._connect_ro() as con:
            if con is None:
                return []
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

    def latest_checkpoint_statuses(self) -> dict[tuple[str, str], str]:
        """Most recent checkpoint status per (dataset, partition_key) by insert order."""
        out: dict[tuple[str, str], str] = {}
        with self._connect_ro() as con:
            if con is None:
                return out
            rows = con.execute(
                "SELECT dataset, partition_key, status FROM task_checkpoints ORDER BY rowid"
            ).fetchall()
        for r in rows:
            out[(r["dataset"], r["partition_key"])] = r["status"]
        return out

    # ------------------------------------------------------------------ gaps
    def upsert_gaps(
        self, gaps: Iterable[Any], *, run_id: str | None, recorded_at: str
    ) -> None:
        with store_lock(), self._connect() as con:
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
        with self._connect_ro() as con:
            if con is None:
                return []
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
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute(
                "SELECT * FROM data_versions WHERE version_id=?", (version_id,)
            ).fetchone()
        if not row:
            return None
        out = _row(row)
        out["manifest"] = json.loads(out["manifest_json"])
        return out

    def latest_data_version(self) -> dict[str, Any] | None:
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute(
                "SELECT * FROM data_versions ORDER BY created_at DESC, version_id DESC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        out = _row(row)
        out["manifest"] = json.loads(out["manifest_json"])
        return out

    def list_data_versions(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect_ro() as con:
            if con is None:
                return []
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
        with self._connect_ro() as con:
            if con is None:
                return None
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
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute("SELECT * FROM backtest_runs WHERE run_id=?", (run_id,)).fetchone()
        return _row(row) if row else None

    def list_backtest_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect_ro() as con:
            if con is None:
                return []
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

    # --------------------------------------------------------- portfolio runs
    def record_portfolio_run(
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
                INSERT OR REPLACE INTO portfolio_runs(run_id, created_at, config_json,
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

    def get_portfolio_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect_ro() as con:
            if con is None:
                return None
            row = con.execute("SELECT * FROM portfolio_runs WHERE run_id=?", (run_id,)).fetchone()
        return _row(row) if row else None

    def list_portfolio_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect_ro() as con:
            if con is None:
                return []
            rows = con.execute(
                "SELECT * FROM portfolio_runs ORDER BY created_at DESC, run_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row(r) for r in rows]

    def update_portfolio_report_path(self, run_id: str, report_path: str) -> None:
        with self._connect() as con:
            con.execute(
                "UPDATE portfolio_runs SET report_path=? WHERE run_id=?", (report_path, run_id)
            )


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}  # noqa: SIM118 - sqlite3.Row iterates values


def datetime_from_iso(value: str) -> dt.datetime:
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return dt.datetime.fromisoformat(text)
