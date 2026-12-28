"""Artifact lineage, content-addressed cache and verification (Phase 4.1).

Records every intermediate/final artifact with: artifact id, content hash,
producer operator + version, input artifact ids, data version, config hash,
code fingerprint, schema version and creation time (SQLite under
``artifacts/research/phase4_1/lineage.sqlite`` + files under
``artifacts/research/phase4_1/artifacts/<kind>/``).

Cache keys bind operator id/version, effective params, input artifact content
hashes, data version, adjustment/trading-rule version, seed and per-component
code fingerprints, so:
- changing costs invalidates execution nodes but reuses factor/feature artifacts;
- changing a factor window invalidates that feature and downstream nodes;
- changing report style (engine/report.py or reporting config) invalidates only
  the report node, never backtests.
Missing/corrupted artifacts are detected on lookup (hash/schema verification)
and recomputed by the executor.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError

LINEAGE_REL = "research/phase4_1"
SCHEMA_VERSION = "phase4_1_artifact_v1"
TRADING_RULE_VERSION = "portfolio_engine_rules_v1"


class ArtifactError(QuantlabError):
    def __init__(self, message: str, *, code: str = "E_ARTIFACT_ERROR"):
        super().__init__(message)
        self.code = code


class ArtifactMissing(ArtifactError):
    def __init__(self, artifact_id: str):
        super().__init__(f"artifact {artifact_id!r} is missing", code="E_ARTIFACT_MISSING")
        self.artifact_id = artifact_id


class ArtifactCorrupted(ArtifactError):
    def __init__(self, artifact_id: str, reason: str):
        super().__init__(f"artifact {artifact_id!r} is corrupted: {reason}", code="E_ARTIFACT_CORRUPTED")
        self.artifact_id = artifact_id


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return [_clean(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _canon_json(payload: Any) -> str:
    return json.dumps(_clean(payload), ensure_ascii=False, sort_keys=True, indent=2, default=str) + "\n"


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------- code fingerprints
_COMPONENT_FILES: dict[str, tuple[str, ...]] = {
    "expression": ("engine/expressions.py",),
    "transform": ("engine/executor.py", "engine/expressions.py"),
    "spec": ("engine/spec_v2.py",),
    "compiler": ("engine/compiler.py", "engine/expander.py", "engine/operators.py"),
    "engine": (
        "portfolio/config.py", "portfolio/engine.py", "portfolio/data.py",
        "portfolio/selection.py", "portfolio/corporate_actions.py",
        "factors/base.py", "factors/compute.py", "factors/compute_engine.py",
        "factors/preprocessing.py", "factors/registry.py",
        "execution", "accounting", "universe", "strategies",
        "experiments/batch.py", "experiments/low_liquidity_research.py",
        "data/portal.py", "agent/benchmark.py",
    ),
    "analytics": ("engine/analytics.py", "engine/executor.py"),
    "report": ("engine/report.py", "agent/report.py"),
    "validation": ("engine/executor.py", "validation/bias_audit.py", "agent/quality_gate.py"),
}


def _pkg_root() -> Path:
    return Path(__file__).resolve().parents[1]


def component_code_fingerprint(component: str) -> str:
    """Hash the source files implementing a component (report edits don't touch backtests)."""
    files = _COMPONENT_FILES.get(component, (component,))
    if component == "engine":
        try:
            from quantlab.experiments.fingerprint import compute_implementation_fingerprint

            base = compute_implementation_fingerprint().fingerprint
        except Exception:  # noqa: BLE001
            base = "unknown"
    else:
        base = "unknown"
    root = _pkg_root()
    h = hashlib.sha256()
    h.update(f"{component}:{base}".encode())
    for rel in files:
        p = root / rel
        if p.is_dir():
            for sub in sorted(p.rglob("*.py")):
                h.update(str(sub.relative_to(root)).encode("utf-8"))
                h.update(sub.read_bytes())
        elif p.exists():
            h.update(rel.encode("utf-8"))
            h.update(p.read_bytes())
        else:
            h.update(f"missing:{rel}".encode())
    return h.hexdigest()[:16]


def cache_key(
    *,
    node_type: str,
    operator_id: str,
    operator_version: str = "1",
    effective_params: dict[str, Any] | None = None,
    input_artifact_ids: list[str] | None = None,
    data_version: str | None = None,
    config_hash: str | None = None,
    code_fingerprint: str | None = None,
    seed: int | None = None,
    adjustment_version: str = "total_return_v1",
    trading_rule_version: str = TRADING_RULE_VERSION,
    schema_version: str = SCHEMA_VERSION,
) -> str:
    """Content-addressed node cache key (dependency + code + param aware)."""
    payload = {
        "schema_version": schema_version,
        "node_type": node_type,
        "operator_id": operator_id,
        "operator_version": str(operator_version),
        "effective_params": _clean(effective_params or {}),
        "input_artifact_ids": sorted(input_artifact_ids or []),
        "data_version": data_version or "",
        "config_hash": config_hash or "",
        "code_fingerprint": code_fingerprint or "",
        "seed": seed,
        "adjustment_version": adjustment_version,
        "trading_rule_version": trading_rule_version,
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


class LineageStore:
    def __init__(self, settings_or_store: Any, *, root: Path | str | None = None):
        if root is None:
            ad = getattr(getattr(settings_or_store, "settings", settings_or_store), "artifacts_dir", None)
            if ad is None:
                ad = getattr(settings_or_store, "artifacts_dir", None)
            if ad is None:
                raise ArtifactError("cannot determine artifacts dir for lineage store")
            root = Path(ad) / LINEAGE_REL
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "lineage.sqlite"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path), timeout=30.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def _init_db(self) -> None:
        con = self._connect()
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS artifacts (
              artifact_id TEXT PRIMARY KEY,
              kind TEXT NOT NULL,
              content_hash TEXT NOT NULL,
              path TEXT NOT NULL,
              producer_operator TEXT,
              producer_version TEXT,
              inputs_json TEXT,
              data_version TEXT,
              config_hash TEXT,
              code_fingerprint TEXT,
              schema_version TEXT,
              created_at TEXT NOT NULL,
              metadata_json TEXT,
              status TEXT DEFAULT 'ok'
            );
            CREATE TABLE IF NOT EXISTS cache_entries (
              cache_key TEXT PRIMARY KEY,
              artifact_id TEXT NOT NULL,
              node_type TEXT NOT NULL,
              key_payload_json TEXT,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              event_type TEXT NOT NULL,
              artifact_id TEXT,
              detail TEXT,
              created_at TEXT NOT NULL
            );
            """
        )
        con.commit()
        con.close()

    def _event(self, event_type: str, artifact_id: str | None, detail: str | None = None) -> None:
        con = self._connect()
        con.execute(
            "INSERT INTO events (event_type, artifact_id, detail, created_at) VALUES (?, ?, ?, ?)",
            (event_type, artifact_id, detail, _now()),
        )
        con.commit()
        con.close()

    # ------------------------------------------------------------ put/get
    def put_artifact(
        self,
        *,
        kind: str,
        content: Any,
        producer_operator: str,
        producer_version: str = "1",
        inputs: list[str] | None = None,
        data_version: str | None = None,
        config_hash: str | None = None,
        code_fingerprint: str | None = None,
        metadata: dict[str, Any] | None = None,
        fmt: str | None = None,
        artifact_id: str | None = None,
    ) -> dict[str, Any]:
        """Write an artifact deterministically and record provenance."""
        if isinstance(content, pl.DataFrame):
            fmt = fmt or "parquet"
        elif isinstance(content, np.ndarray):
            fmt = fmt or "npy"
        elif isinstance(content, dict):
            # allow {"__npy__": array} wrapper used by feature matrices
            if set(content) == {"__npy__"}:
                content = np.asarray(content["__npy__"])
                fmt = fmt or "npy"
            else:
                fmt = fmt or "json"
        elif isinstance(content, list):
            fmt = fmt or "json"
        else:
            fmt = fmt or "json"
        if fmt not in ("json", "parquet", "npy"):
            raise ArtifactError(f"unsupported artifact format {fmt!r}")
        out_dir = self.root / "artifacts" / kind
        out_dir.mkdir(parents=True, exist_ok=True)
        ext = {"json": ".json", "parquet": ".parquet", "npy": ".npy"}[fmt]
        tmp = out_dir / f".tmp_{kind}_{_now().replace(':', '').replace('-', '')}"
        if fmt == "json":
            text = _canon_json(content)
            tmp = tmp.with_suffix(".json")
            tmp.write_text(text, encoding="utf-8")
            raw = text.encode("utf-8")
        elif fmt == "parquet":
            assert isinstance(content, pl.DataFrame)
            frame = content
            tmp = tmp.with_suffix(".parquet")
            frame.write_parquet(tmp)
            raw = tmp.read_bytes()
        else:
            arr = np.asarray(content)
            tmp = tmp.with_suffix(".npy")
            with tmp.open("wb") as fh:
                np.save(fh, arr, allow_pickle=False)
            raw = tmp.read_bytes()
        content_hash = _sha256_bytes(raw)
        aid = artifact_id or f"{kind}_{content_hash[:16]}"
        final = out_dir / f"{aid}{ext}"
        if final.exists():
            # verify existing identical content; overwrite only if different
            try:
                if _sha256_bytes(final.read_bytes()) != content_hash:
                    final.unlink()
                    tmp.replace(final)
            except OSError:
                tmp.replace(final)
        else:
            tmp.replace(final)
        if tmp.exists():
            tmp.unlink()
        inputs_list = sorted(dict.fromkeys(inputs or []))
        rec = {
            "artifact_id": aid,
            "kind": kind,
            "content_hash": content_hash,
            "path": str(final),
            "producer_operator": producer_operator,
            "producer_version": str(producer_version),
            "inputs": inputs_list,
            "data_version": data_version,
            "config_hash": config_hash,
            "code_fingerprint": code_fingerprint,
            "schema_version": SCHEMA_VERSION,
            "created_at": _now(),
            "metadata": metadata or {},
            "status": "ok",
        }
        con = self._connect()
        existing = con.execute("SELECT * FROM artifacts WHERE artifact_id = ?", (aid,)).fetchone()
        if existing is None:
            con.execute(
                """INSERT INTO artifacts (artifact_id, kind, content_hash, path, producer_operator,
                   producer_version, inputs_json, data_version, config_hash, code_fingerprint,
                   schema_version, created_at, metadata_json, status)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    aid, kind, content_hash, str(final), producer_operator, str(producer_version),
                    json.dumps(inputs_list), data_version, config_hash, code_fingerprint,
                    SCHEMA_VERSION, _now(), json.dumps(_clean(metadata or {}), sort_keys=True, ensure_ascii=False), "ok",
                ),
            )
            con.commit()
        else:
            # same content hash/kind: refresh provenance fields if producer changed
            if existing["content_hash"] != content_hash or existing["path"] != str(final):
                con.execute(
                    "UPDATE artifacts SET content_hash=?, path=?, status='ok' WHERE artifact_id=?",
                    (content_hash, str(final), aid),
                )
                con.commit()
        con.close()
        return rec

    def put_json(self, kind: str, payload: Any, **kw: Any) -> dict[str, Any]:
        return self.put_artifact(kind=kind, content=payload, fmt="json", **kw)

    def put_frame(self, kind: str, frame: pl.DataFrame, **kw: Any) -> dict[str, Any]:
        return self.put_artifact(kind=kind, content=frame, fmt="parquet", **kw)

    def put_array(self, kind: str, arr: np.ndarray, **kw: Any) -> dict[str, Any]:
        return self.put_artifact(kind=kind, content=np.asarray(arr), fmt="npy", **kw)

    def get_record(self, artifact_id: str) -> dict[str, Any]:
        con = self._connect()
        row = con.execute("SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,)).fetchone()
        con.close()
        if row is None:
            raise ArtifactMissing(artifact_id)
        return self._row_to_dict(row)

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["inputs"] = json.loads(d.pop("inputs_json") or "[]")
        d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
        return d

    def get_content(self, artifact_id: str) -> Any:
        rec = self.get_record(artifact_id)
        p = Path(rec["path"])
        if not p.exists():
            self._event("missing", artifact_id, f"file not found: {p}")
            raise ArtifactMissing(artifact_id)
        raw = p.read_bytes()
        if _sha256_bytes(raw) != rec["content_hash"]:
            self._event("corrupted", artifact_id, "content hash mismatch")
            raise ArtifactCorrupted(artifact_id, "content hash mismatch")
        if p.suffix == ".json":
            return json.loads(raw.decode("utf-8"))
        if p.suffix == ".parquet":
            return pl.read_parquet(p)
        if p.suffix == ".npy":
            return np.load(p, allow_pickle=False)
        raise ArtifactCorrupted(artifact_id, f"unknown suffix {p.suffix}")

    def verify_artifact(self, artifact_id: str) -> dict[str, Any]:
        try:
            rec = self.get_record(artifact_id)
        except ArtifactMissing:
            return {"artifact_id": artifact_id, "ok": False, "status": "MISSING", "reason": "no registry record"}
        p = Path(rec["path"])
        if not p.exists():
            return {"artifact_id": artifact_id, "ok": False, "status": "MISSING", "reason": f"file missing: {p}"}
        try:
            raw = p.read_bytes()
            h = _sha256_bytes(raw)
            if h != rec["content_hash"]:
                return {"artifact_id": artifact_id, "ok": False, "status": "CORRUPTED", "reason": "content hash mismatch", "expected": rec["content_hash"], "actual": h}
            # schema sanity: parse according to suffix
            if p.suffix == ".json":
                json.loads(raw.decode("utf-8"))
            elif p.suffix == ".parquet":
                pl.read_parquet(p)
            elif p.suffix == ".npy":
                np.load(p, allow_pickle=False)
            return {"artifact_id": artifact_id, "ok": True, "status": "OK", "content_hash": rec["content_hash"]}
        except Exception as exc:  # noqa: BLE001
            return {"artifact_id": artifact_id, "ok": False, "status": "CORRUPTED", "reason": f"{type(exc).__name__}: {exc}"}

    def verify_all(self) -> dict[str, Any]:
        con = self._connect()
        rows = [dict(r) for r in con.execute("SELECT artifact_id FROM artifacts ORDER BY artifact_id").fetchall()]
        con.close()
        results = [self.verify_artifact(r["artifact_id"]) for r in rows]
        missing = [r["artifact_id"] for r in results if r["status"] == "MISSING"]
        corrupted = [r["artifact_id"] for r in results if r["status"] == "CORRUPTED"]
        return {
            "ok": not missing and not corrupted,
            "n_artifacts": len(results),
            "n_ok": sum(1 for r in results if r["ok"]),
            "missing": missing,
            "corrupted": corrupted,
            "results": results,
        }

    def list_artifacts(self, *, kind: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        con = self._connect()
        if kind:
            rows = con.execute("SELECT * FROM artifacts WHERE kind = ? ORDER BY created_at, artifact_id LIMIT ?", (kind, limit)).fetchall()
        else:
            rows = con.execute("SELECT * FROM artifacts ORDER BY created_at, artifact_id LIMIT ?", (limit,)).fetchall()
        con.close()
        return [self._row_to_dict(r) for r in rows]

    def lineage(self, artifact_id: str, *, max_depth: int = 50) -> dict[str, Any]:
        seen: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, str]] = []

        def visit(aid: str, depth: int) -> None:
            if depth > max_depth or aid in seen:
                return
            try:
                rec = self.get_record(aid)
            except ArtifactMissing:
                seen[aid] = {"artifact_id": aid, "missing": True}
                return
            seen[aid] = {
                "artifact_id": aid, "kind": rec["kind"], "content_hash": rec["content_hash"],
                "producer_operator": rec["producer_operator"], "producer_version": rec["producer_version"],
                "data_version": rec["data_version"], "config_hash": rec["config_hash"],
                "code_fingerprint": rec["code_fingerprint"], "schema_version": rec["schema_version"],
                "created_at": rec["created_at"], "status": rec["status"],
            }
            for src in rec["inputs"]:
                edges.append({"from": src, "to": aid, "relation": "input_of"})
                visit(src, depth + 1)

        visit(artifact_id, 0)
        return {
            "artifact_id": artifact_id,
            "nodes": list(seen.values()),
            "edges": edges,
            "n_nodes": len(seen),
            "n_edges": len(edges),
        }

    # ---------------------------------------------------------- node cache
    def store_node(
        self,
        *,
        cache_key_value: str,
        artifact_id: str,
        node_type: str,
        key_payload: dict[str, Any] | None = None,
    ) -> None:
        con = self._connect()
        con.execute(
            """INSERT INTO cache_entries (cache_key, artifact_id, node_type, key_payload_json, created_at)
               VALUES (?,?,?,?,?)
               ON CONFLICT(cache_key) DO UPDATE SET artifact_id=excluded.artifact_id, created_at=excluded.created_at""",
            (cache_key_value, artifact_id, node_type, json.dumps(_clean(key_payload or {}), sort_keys=True), _now()),
        )
        con.commit()
        con.close()

    def lookup_node(self, cache_key_value: str) -> str | None:
        """Return artifact_id if cached and verifies; otherwise None (invalidates)."""
        con = self._connect()
        row = con.execute("SELECT artifact_id FROM cache_entries WHERE cache_key = ?", (cache_key_value,)).fetchone()
        con.close()
        if row is None:
            return None
        aid = str(row["artifact_id"])
        v = self.verify_artifact(aid)
        if not v["ok"]:
            self._event("cache_invalidated", aid, f"status={v['status']} reason={v.get('reason')}")
            con = self._connect()
            con.execute("DELETE FROM cache_entries WHERE cache_key = ?", (cache_key_value,))
            con.commit()
            con.close()
            return None
        return aid

    def events(self, limit: int = 200) -> list[dict[str, Any]]:
        con = self._connect()
        rows = con.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        con.close()
        return [dict(r) for r in rows]


__all__ = [
    "ArtifactCorrupted",
    "ArtifactError",
    "ArtifactMissing",
    "LINEAGE_REL",
    "LineageStore",
    "SCHEMA_VERSION",
    "TRADING_RULE_VERSION",
    "cache_key",
    "component_code_fingerprint",
]
