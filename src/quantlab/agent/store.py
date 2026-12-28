"""SQLite state for Phase 4 studies, plans, runs, steps, reviews and memory."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.timeutil import now_iso

REL_DIR = "research/phase4"


def phase4_root(store: Any) -> Path:
    root = Path(store.settings.artifacts_dir) / REL_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def db_path(store: Any) -> Path:
    return phase4_root(store) / "research.sqlite"


SCHEMA = """
CREATE TABLE IF NOT EXISTS studies (
  research_id TEXT PRIMARY KEY,
  version INTEGER NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  research_stage TEXT NOT NULL,
  current_plan_hash TEXT,
  data_version TEXT,
  git_commit TEXT,
  config_path TEXT,
  parent_version INTEGER,
  change_reason TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_versions (
  research_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  status TEXT NOT NULL,
  plan_json TEXT NOT NULL,
  plan_hash TEXT NOT NULL,
  parent_version INTEGER,
  change_reason TEXT,
  registered_at TEXT,
  git_commit TEXT,
  data_version TEXT,
  runtime_env_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (research_id, version)
);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  research_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  elapsed_seconds REAL,
  peak_memory_mb REAL,
  data_version TEXT,
  plan_hash TEXT,
  config_hash TEXT,
  git_commit TEXT,
  n_experiments INTEGER DEFAULT 0,
  summary_json TEXT,
  artifacts_dir TEXT,
  error TEXT
);
CREATE TABLE IF NOT EXISTS workflow_steps (
  run_id TEXT NOT NULL,
  step_name TEXT NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  duration_seconds REAL,
  attempts INTEGER DEFAULT 0,
  error TEXT,
  inputs_json TEXT,
  outputs_json TEXT,
  artifacts_json TEXT,
  recoverable INTEGER DEFAULT 1,
  gate TEXT,
  data_version TEXT,
  cache_key TEXT,
  checkpoint_path TEXT,
  PRIMARY KEY (run_id, step_name)
);
CREATE TABLE IF NOT EXISTS experiment_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  research_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  attempt_key TEXT NOT NULL,
  label TEXT,
  params_json TEXT,
  result_json TEXT,
  status TEXT DEFAULT 'completed',
  created_at TEXT NOT NULL,
  UNIQUE (research_id, version, attempt_key)
);
CREATE TABLE IF NOT EXISTS reviews (
  review_id TEXT PRIMARY KEY,
  research_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  status TEXT NOT NULL,
  reviewer_role TEXT,
  independent_context INTEGER DEFAULT 0,
  verdict TEXT,
  payload_json TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_key TEXT UNIQUE,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  question TEXT,
  hypothesis TEXT,
  economic_rationale TEXT,
  data_used TEXT,
  factors_json TEXT,
  strategy_params_json TEXT,
  results_json TEXT,
  risk_metrics_json TEXT,
  failure_reasons TEXT,
  data_biases TEXT,
  known_defects TEXT,
  suitable_regimes TEXT,
  unsuitable_regimes TEXT,
  conclusion TEXT,
  future_suggestions TEXT,
  linked_experiments_json TEXT,
  evidence_sources_json TEXT,
  confidence TEXT,
  overturned_by TEXT,
  overturned_conclusions_json TEXT,
  attempted_parameter_ranges_json TEXT,
  artifact_refs_json TEXT,
  stage TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_relations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  src_id INTEGER NOT NULL,
  dst_id INTEGER NOT NULL,
  relation TEXT NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (src_id, dst_id, relation)
);
CREATE TABLE IF NOT EXISTS memory_fts (
  memory_id INTEGER,
  title TEXT,
  body TEXT
);
CREATE INDEX IF NOT EXISTS idx_memory_relations_src ON memory_relations(src_id);
CREATE INDEX IF NOT EXISTS idx_memory_relations_dst ON memory_relations(dst_id);
"""


def connect(store: Any) -> sqlite3.Connection:
    path = db_path(store)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts5 USING fts5(memory_id UNINDEXED, title, body)"
        )
    except sqlite3.OperationalError:
        pass
    return conn


def _row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


def _json_or_none(text: str | None) -> Any:
    if text is None:
        return None
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return text


def decode_row(row: sqlite3.Row | None, json_fields: tuple[str, ...] = ()) -> dict[str, Any] | None:
    d = _row_dict(row)
    if d is None:
        return None
    for f in json_fields:
        if f in d:
            d[f] = _json_or_none(d[f])
    return d


def now_utc() -> str:
    return now_iso()
