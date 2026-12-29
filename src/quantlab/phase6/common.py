"""Shared utilities for Phase 6 ledgers (SQLite + JSON artifacts, no external services)."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
import sqlite3
from pathlib import Path
from typing import Any

REL = "research/phase6"


def _root(store: Any) -> Path:
    root = Path(store.settings.artifacts_dir) / REL
    root.mkdir(parents=True, exist_ok=True)
    return root


def root_path(store: Any) -> Path:
    return _root(store)


def artifacts_dir(store: Any) -> Path:
    p = _root(store) / "artifacts"
    p.mkdir(parents=True, exist_ok=True)
    return p


def connect(store: Any) -> sqlite3.Connection:
    con = sqlite3.connect(str(_root(store) / "phase6.sqlite"), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS gaps (
            gap_id TEXT PRIMARY KEY,
            signature TEXT UNIQUE,
            title TEXT NOT NULL,
            description TEXT,
            gap_type TEXT NOT NULL,
            source_research_ids_json TEXT,
            source_paper_ids_json TEXT,
            source_experiment_ids_json TEXT,
            evidence_refs_json TEXT,
            affected_factors_json TEXT,
            possible_explanations_json TEXT,
            required_data_json TEXT,
            required_operators_json TEXT,
            estimated_cost TEXT,
            confidence REAL,
            priority_score REAL,
            priority_components_json TEXT,
            status TEXT NOT NULL DEFAULT 'OPEN',
            resolution TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS hypotheses (
            hypothesis_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            parent_hypothesis TEXT,
            title TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            source TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (hypothesis_id, version)
        );
        CREATE TABLE IF NOT EXISTS hypothesis_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            hypothesis_id TEXT NOT NULL,
            version INTEGER,
            ts TEXT NOT NULL,
            event TEXT NOT NULL,
            detail_json TEXT
        );
        CREATE TABLE IF NOT EXISTS critic_reviews (
            review_id TEXT PRIMARY KEY,
            stage TEXT NOT NULL,
            target_id TEXT NOT NULL,
            hypothesis_id TEXT,
            research_id TEXT,
            independent_context INTEGER DEFAULT 0,
            reviewer TEXT,
            verdict TEXT,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS factor_candidates (
            candidate_id TEXT PRIMARY KEY,
            factor_id TEXT NOT NULL,
            factor_version TEXT,
            payload_json TEXT NOT NULL,
            ast_hash TEXT,
            canonical_expression TEXT,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS queue_jobs (
            job_id TEXT PRIMARY KEY,
            dedupe_key TEXT UNIQUE,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            priority REAL DEFAULT 0,
            components_json TEXT,
            novelty_score REAL,
            evidence_strength REAL,
            expected_information_gain REAL,
            economic_rationale_score REAL,
            falsifiability_score REAL,
            data_availability_score REAL,
            cost_score REAL,
            estimated_runtime_seconds REAL,
            estimated_memory_mb REAL,
            max_experiments INTEGER,
            experiments_used INTEGER DEFAULT 0,
            dependencies_json TEXT,
            retry_limit INTEGER DEFAULT 0,
            attempts INTEGER DEFAULT 0,
            timeout_seconds REAL,
            resource_budget_json TEXT,
            worker_id TEXT,
            lock_token TEXT,
            lock_expires_at TEXT,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            heartbeat_at TEXT,
            error TEXT,
            result_json TEXT,
            resume_checkpoint_json TEXT,
            parent_job_id TEXT,
            hypothesis_id TEXT
        );
        CREATE TABLE IF NOT EXISTS trial_events (
            event_id TEXT PRIMARY KEY,
            ts TEXT NOT NULL,
            kind TEXT NOT NULL,
            hypothesis_id TEXT,
            research_id TEXT,
            family_id TEXT,
            parameter TEXT,
            value_json TEXT,
            direction TEXT,
            status TEXT,
            observed_intervals_json TEXT,
            evidence_refs_json TEXT,
            metadata_json TEXT
        );
        CREATE TABLE IF NOT EXISTS trial_families (
            family_id TEXT PRIMARY KEY,
            description TEXT,
            trial_count INTEGER DEFAULT 0,
            hypothesis_count INTEGER DEFAULT 0,
            budget_limit INTEGER,
            used INTEGER DEFAULT 0,
            observed_intervals_json TEXT,
            pre_registrations_json TEXT,
            updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS budgets (
            scope TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            max_hypotheses INTEGER,
            max_experiments INTEGER,
            max_configs INTEGER,
            used_hypotheses INTEGER DEFAULT 0,
            used_experiments INTEGER DEFAULT 0,
            used_configs INTEGER DEFAULT 0,
            approved_by TEXT,
            approved_at TEXT,
            note TEXT,
            updated_at TEXT,
            PRIMARY KEY (scope, scope_id)
        );
        CREATE TABLE IF NOT EXISTS alphas (
            alpha_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (alpha_id, version)
        );
        CREATE TABLE IF NOT EXISTS alpha_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alpha_id TEXT NOT NULL,
            version INTEGER,
            ts TEXT NOT NULL,
            event TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT,
            detail_json TEXT
        );
        """
    )
    return con


def to_json(v: Any) -> str:
    return json.dumps(clean(v), ensure_ascii=False, sort_keys=True, default=str)


def from_json(s: Any) -> Any:
    if s is None:
        return None
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        return s


def clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    try:
        import numpy as np

        if isinstance(obj, np.floating):
            return clean(float(obj))
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.ndarray):
            return [clean(v) for v in obj.tolist()]
    except Exception:  # noqa: BLE001
        pass
    return obj


def canonical_hash(obj: Any) -> str:
    blob = json.dumps(clean(obj), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(clean(payload), ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)


def event(con: sqlite3.Connection, table: str, **cols: Any) -> None:
    names = ", ".join(cols)
    qs = ", ".join("?" for _ in cols)
    con.execute(f"INSERT INTO {table} ({names}) VALUES ({qs})", [to_json(v) if isinstance(v, (dict, list)) else v for v in cols.values()])


def source_hash(paths: tuple[str, ...] = ("src/quantlab", "scripts", "skills")) -> dict[str, Any]:
    """Deterministic hash over source files (used to freeze platform source)."""
    root = Path(__file__).resolve().parents[3]
    files: list[Path] = []
    for rel in paths:
        p = root / rel
        if p.is_file():
            files.append(p)
        elif p.exists():
            files.extend(sorted(x for x in p.rglob("*") if x.is_file() and "__pycache__" not in x.parts and x.suffix != ".pyc"))
    h = hashlib.sha256()
    for f in sorted(files):
        rel = f.relative_to(root).as_posix()
        h.update(rel.encode())
        h.update(b"\0")
        h.update(f.read_bytes())
        h.update(b"\0")
    return {"dirs": list(paths), "n_files": len(files), "source_hash": h.hexdigest()}


def latest_git_commit() -> str | None:
    import subprocess

    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(Path(__file__).resolve().parents[3]), text=True).strip()
    except Exception:  # noqa: BLE001
        return None


@contextlib.contextmanager
def db(store: Any):
    con = connect(store)
    try:
        yield con
        con.commit()
    finally:
        con.close()
