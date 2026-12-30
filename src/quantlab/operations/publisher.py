"""Unified Prediction Publisher (Phase 7.1.3).

Shared publication semantics for Forward Signal (``forward.sqlite``) and Paper
Trading Signal (``paper.sqlite``) predictions:

* timing semantics: ``computed_at <= payload_created_at <= persistence_started_at
  <= persistence_confirmed_at`` and ``source_data_available_at <= computed_at``;
* open cutoff: a prediction is TRUE_PROSPECTIVE only when persistence is
  *confirmed from the real clock* strictly before ``target_execution_time``;
  confirmation at/after the open is classified BACKFILLED (never prospective);
* immutable content hash (canonical payload hash stored in the DB row and in a
  write-once payload file);
* DB transaction commit verified from a fresh connection, filesystem
  persistence (write-once + fsync) verified by re-reading and hashing the file;
* publication confirmation time sampled only after verification and persisted in
  a write-once confirmation record + publisher SQLite table;
* missing-data classification (DATA_READY / INSUFFICIENT_DATA / STALE_DATA).

A bare ``frozen_at = iso_ts()`` column is NOT accepted as prospective proof.
Legacy records are graded conservatively and never upgraded in place:

    LEGACY_V1                 forward observations schema v1
    LEGACY_V2                 forward observations schema v2 (committed_at rule)
    PERSISTENCE_CONFIRMED_V3  v3 / publisher-confirmed publication (file+DB verified)
    UNVERIFIED                timing/content cannot be proven (e.g. bare frozen_at)
    INVALID                   structural/timing violation or failed persistence check

CLI: ``quantlab prediction audit|list|verify|lineage``.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.paper.util import atomic_write_text, iso_ts, sha256_json

PROOF_GRADES = ("LEGACY_V1", "LEGACY_V2", "PERSISTENCE_CONFIRMED_V3", "UNVERIFIED", "INVALID")
CLASSIFICATIONS = ("TRUE_PROSPECTIVE", "BACKFILLED", "INVALID", "HISTORICAL")
MISSING_DATA_CLASSES = ("DATA_READY", "INSUFFICIENT_DATA", "STALE_DATA")

PUBLISHER_SCHEMA = """
CREATE TABLE IF NOT EXISTS publication_records (
    record_id TEXT PRIMARY KEY,
    ledger TEXT NOT NULL,
    prediction_id TEXT NOT NULL,
    strategy_id TEXT,
    strategy_version TEXT,
    signal_date TEXT,
    target_execution_date TEXT,
    target_execution_time TEXT,
    source_data_available_at TEXT,
    started_at TEXT,
    computed_at TEXT,
    payload_created_at TEXT,
    persistence_started_at TEXT,
    persistence_confirmed_at TEXT,
    content_hash TEXT NOT NULL,
    payload_path TEXT,
    confirmation_path TEXT,
    protocol_version TEXT,
    mode TEXT,
    source TEXT,
    source_data_hash TEXT,
    data_version TEXT,
    classification TEXT NOT NULL,
    proof_grade TEXT NOT NULL,
    missing_data_classification TEXT NOT NULL DEFAULT 'DATA_READY',
    reasons_json TEXT,
    confirmed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(ledger, prediction_id)
);
CREATE INDEX IF NOT EXISTS idx_pub_ledger ON publication_records (ledger, target_execution_date);
"""


def publisher_dir(store: Any) -> Path:
    return Path(store.settings.artifacts_dir) / "predictions"


def publisher_db_path(store: Any) -> Path:
    return publisher_dir(store) / "publisher.sqlite"


def _connect_publisher(store: Any) -> sqlite3.Connection:
    path = publisher_db_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.executescript(PUBLISHER_SCHEMA)
    return con


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _write_once(path: Path, payload: dict[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n"
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if sha256_json(old) == sha256_json(payload):
            return "already_identical"
        raise RuntimeError(f"refusing to overwrite immutable publication file {path}: content differs")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)
    return "written"


def _parse_dt(value: Any) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        d = value
    else:
        try:
            d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.UTC)
    return d.astimezone(dt.UTC)


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def content_hash(payload: dict[str, Any], *, schema: str | None = None) -> str:
    """Canonical immutable content hash used by both ledgers."""
    schema = schema or str(payload.get("schema") or "")
    if schema.startswith("quantlab.forward_observation"):
        from quantlab.forward.observation import immutable_prediction_hash

        return immutable_prediction_hash(payload)
    return sha256_json(payload)


def classify_publication(
    *,
    source_data_available_at: str | dt.datetime | None,
    computed_at: str | dt.datetime | None,
    payload_created_at: str | dt.datetime | None,
    persistence_started_at: str | dt.datetime | None,
    persistence_confirmed_at: str | dt.datetime | None,
    target_execution_time: str | dt.datetime | None,
    signal_date: str | None = None,
    target_execution_date: str | None = None,
    missing_data: str = "DATA_READY",
    has_weights: bool | None = None,
    weights_valid: bool | None = None,
    started_at: str | dt.datetime | None = None,
) -> dict[str, Any]:
    """Shared timing/open-cutoff classification.

    Returns ``classification`` (TRUE_PROSPECTIVE | BACKFILLED | INVALID),
    ``proof_grade`` and structured reasons.  Confirmation before the target open
    is necessary for TRUE_PROSPECTIVE; a missing confirmation can never be
    upgraded later.
    """
    reasons: list[str] = []
    sda = _parse_dt(source_data_available_at)
    started = _parse_dt(started_at)
    comp = _parse_dt(computed_at)
    pc = _parse_dt(payload_created_at)
    ps = _parse_dt(persistence_started_at)
    conf = _parse_dt(persistence_confirmed_at)
    tgt = _parse_dt(target_execution_time)
    missing_cls = missing_data if missing_data in MISSING_DATA_CLASSES else ("DATA_READY" if not missing_data else "INSUFFICIENT_DATA")
    if conf is None:
        reasons.append("persistence_confirmed_at missing: publication not confirmed (never backfilled later)")
        return {"classification": "INVALID", "proof_grade": "UNVERIFIED", "reasons": reasons, "missing_data_classification": missing_cls, "prospective_accepted": False}
    if tgt is None:
        reasons.append("target_execution_time missing")
    if sda is None:
        reasons.append("source_data_available_at missing")
    if comp is None or pc is None or ps is None:
        reasons.append("timing field (computed_at/payload_created_at/persistence_started_at) missing")
    if reasons:
        return {"classification": "INVALID", "proof_grade": "INVALID", "reasons": reasons, "missing_data_classification": missing_cls, "prospective_accepted": False}
    assert comp is not None and pc is not None and ps is not None and sda is not None and tgt is not None
    if started is not None and started > comp:
        reasons.append("computed_at before started_at")
    if comp < sda:
        reasons.append("computed_at before source_data_available_at (look-ahead timing violation)")
    if comp > pc:
        reasons.append("payload_created_at before computed_at")
    if pc > ps:
        reasons.append("persistence_started_at before payload_created_at")
    if ps > conf:
        reasons.append("persistence_confirmed_at before persistence_started_at")
    if signal_date and target_execution_date and str(target_execution_date)[:10] <= str(signal_date)[:10]:
        reasons.append("target_execution_date is not after signal_date")
    if has_weights is False:
        reasons.append("no target weights at signal date")
    if weights_valid is False:
        reasons.append("target weights invalid (must be finite, non-negative and sum to 1 within 1e-6)")
    if missing_cls != "DATA_READY":
        reasons.append(f"missing-data classification={missing_cls}")
    if reasons:
        return {"classification": "INVALID", "proof_grade": "INVALID", "reasons": reasons, "missing_data_classification": missing_cls, "prospective_accepted": False}
    if conf < tgt:
        return {"classification": "TRUE_PROSPECTIVE", "proof_grade": "PERSISTENCE_CONFIRMED_V3", "reasons": ["persistence confirmed strictly before target open"], "missing_data_classification": missing_cls, "prospective_accepted": True}
    return {
        "classification": "BACKFILLED", "proof_grade": "PERSISTENCE_CONFIRMED_V3",
        "reasons": [f"persistence_confirmed_at {_iso(conf)} >= target_execution_time {_iso(tgt)} (crossed/open cutoff)"],
        "missing_data_classification": missing_cls, "prospective_accepted": False,
    }


def _payload_weights_valid(payload: dict[str, Any]) -> bool:
    """Validate target weights (finite, non-negative, sum to 1 within 1e-6; empty only for index/EW)."""
    try:
        from quantlab.forward.observation import STRATEGY_BY_ID

        kind = (STRATEGY_BY_ID.get(str(payload.get("strategy_id"))) or {}).get("kind")
    except Exception:  # noqa: BLE001
        kind = None
    w = payload.get("target_weights")
    if kind in ("index", "theoretical_ew") and not w:
        return True
    if isinstance(w, dict) and w:
        try:
            vals = [float(v) for v in w.values()]
            return all(v == v and v >= 0.0 for v in vals) and abs(sum(vals) - 1.0) <= 1e-6
        except (TypeError, ValueError):
            return False
    return False


def publish_paper_prediction_confirmation(
    store: Any,
    paper_store: Any,
    *,
    prediction_id: str,
    payload: dict[str, Any],
    target_execution_time: str | None,
    source_data_available_at: dt.datetime | str | None,
    started_at: dt.datetime | str,
    computed_at: dt.datetime | str,
    payload_created_at: dt.datetime | str | None = None,
    persistence_started_at: dt.datetime | str | None = None,
    clock: Any = None,
    fault_inject: str | None = None,
    protocol_version: str = "v3",
    missing_data: str = "DATA_READY",
    has_weights: bool | None = None,
    weights_valid: bool | None = None,
) -> dict[str, Any]:
    """Two-phase publication confirmation for a paper prediction already saved in ``paper.sqlite``.

    The row must already be committed by the caller.  This function writes the
    immutable payload file, verifies the committed DB row and file hash from
    fresh reads, samples ``persistence_confirmed_at`` from the real clock only
    after verification, then writes the immutable confirmation record and the
    publisher DB row.  A failure leaves the prediction UNVERIFIED/INVALID and is
    never backfilled later.
    """
    tick = clock or (lambda: dt.datetime.now(dt.UTC))
    # Never backfill or upgrade an existing publication record (crash-honest: unconfirmed stays unconfirmed).
    existing = {(r["ledger"], r["prediction_id"]): r for r in _read_publisher_records(store)}.get(("paper", prediction_id))
    if existing is not None:
        out = dict(existing)
        out["status"] = "already_recorded_no_retroactive_upgrade"
        return out
    pc_dt = _parse_dt(payload_created_at) or _parse_dt(started_at)
    ps_dt = _parse_dt(persistence_started_at) or _parse_dt(started_at)
    assert pc_dt is not None and ps_dt is not None
    pdir = publisher_dir(store)
    payload_path = pdir / "payloads" / f"{prediction_id}.json"
    conf_path = pdir / "confirmations" / f"{prediction_id}.json"
    ch = content_hash(payload)
    # recover an orphan confirmation file left by a crash between file write and DB insert:
    # recover the already-recorded confirmation time (never invent/upgrade a new one).
    if conf_path.exists():
        try:
            old = json.loads(conf_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            old = None
        if isinstance(old, dict) and old.get("confirmed") is True and old.get("content_hash") == ch and old.get("prediction_id") == prediction_id:
            _insert_publisher_record(store, old, ch)
            rec_old = dict(old)
            rec_old["status"] = "recovered_existing_confirmation_no_retroactive_change"
            return rec_old
        return {"schema": "quantlab.prediction_publication_record.v1", "ledger": "paper", "prediction_id": prediction_id, "content_hash": ch, "confirmed": False, "classification": "INVALID", "proof_grade": "UNVERIFIED", "status": "existing_confirmation_unverifiable", "reasons": ["existing confirmation file does not match payload/confirmation invariants; refusing overwrite or upgrade"], "persistence_confirmed_at": None}
    if weights_valid is None:
        weights_valid = _payload_weights_valid(payload)
    reasons: list[str] = []
    confirmed = False
    confirmed_at: dt.datetime | None = None
    if fault_inject == "file_write_fail":
        reasons.append("simulated payload file write failure")
    else:
        try:
            stored_payload = dict(payload)
            stored_payload.setdefault("_publication", {"prediction_id": prediction_id, "content_hash": ch, "protocol_version": protocol_version})
            _write_once(payload_path, stored_payload)
        except Exception as exc:  # noqa: BLE001
            reasons.append(f"payload file persistence failed: {type(exc).__name__}: {exc}")
    if not reasons and fault_inject != "crash_before_confirm":
        try:
            check = paper_store.fetchone("SELECT content_hash, payload_json FROM paper_predictions WHERE prediction_id=?", (prediction_id,))
            row_hash = json.loads(check["payload_json"]) if check else {}
            if check is None or check["content_hash"] != ch:
                raise RuntimeError("committed paper_predictions row hash mismatch")
            file_obj = json.loads(payload_path.read_text(encoding="utf-8"))
            file_obj.pop("_publication", None)
            if sha256_json(file_obj) != ch:
                raise RuntimeError("payload file hash mismatch after write")
            if fault_inject == "verify_fail":
                raise RuntimeError("simulated verification failure")
            confirmed_at = _parse_dt(tick())
            confirmed = confirmed_at is not None
            _ = row_hash
        except Exception as exc:  # noqa: BLE001
            reasons.append(f"persistence verification failed: {type(exc).__name__}: {exc}")
    cls = classify_publication(
        source_data_available_at=source_data_available_at, computed_at=computed_at,
        payload_created_at=pc_dt, persistence_started_at=ps_dt,
        persistence_confirmed_at=confirmed_at, target_execution_time=target_execution_time,
        signal_date=str(payload.get("signal_date")) if payload.get("signal_date") else None,
        target_execution_date=str(payload.get("target_execution_date")) if payload.get("target_execution_date") else None,
        missing_data=missing_data, has_weights=has_weights, weights_valid=weights_valid, started_at=started_at,
    )
    classification = cls["classification"] if confirmed else "INVALID"
    grade = cls["proof_grade"] if confirmed else "UNVERIFIED"
    if confirmed and reasons:
        classification = "INVALID"
        grade = "INVALID"
    rec = {
        "schema": "quantlab.prediction_publication_record.v1",
        "ledger": "paper",
        "prediction_id": prediction_id,
        "strategy_id": payload.get("strategy_id"),
        "strategy_version": payload.get("strategy_version"),
        "signal_date": payload.get("signal_date"),
        "target_execution_date": payload.get("target_execution_date"),
        "target_execution_time": target_execution_time or _iso(_parse_dt(payload.get("target_execution_time")) or dt.datetime.now(dt.UTC)),
        "source_data_available_at": _iso(_parse_dt(source_data_available_at) or ps_dt),
        "started_at": _iso(_parse_dt(started_at)),
        "computed_at": _iso(_parse_dt(computed_at)),
        "payload_created_at": _iso(pc_dt),
        "persistence_started_at": _iso(ps_dt),
        "persistence_confirmed_at": _iso(confirmed_at) if confirmed_at else None,
        "content_hash": ch,
        "payload_path": str(payload_path),
        "confirmation_path": str(conf_path),
        "protocol_version": protocol_version,
        "mode": payload.get("mode"),
        "source": "paper_signal_engine",
        "source_data_hash": payload.get("source_data_hash"),
        "data_version": payload.get("source_data_hash"),
        "classification": classification,
        "proof_grade": grade,
        "missing_data_classification": cls["missing_data_classification"],
        "reasons": reasons + cls["reasons"],
        "confirmed": confirmed,
        "confirmation_method": "committed paper_predictions row hash verified from fresh read + write-once payload file sha256 verified + real-clock confirmed_at sampled after verification",
        "recorded_at": iso_ts(),
    }
    if confirmed and fault_inject != "confirmation_write_fail":
        try:
            _write_once(conf_path, rec)
        except Exception as exc:  # noqa: BLE001
            rec["confirmed"] = False
            rec["classification"] = "INVALID"
            rec["proof_grade"] = "UNVERIFIED"
            rec["reasons"].append(f"confirmation file write failed: {type(exc).__name__}: {exc}")
    elif confirmed and fault_inject == "confirmation_write_fail":
        rec["confirmed"] = False
        rec["classification"] = "INVALID"
        rec["proof_grade"] = "UNVERIFIED"
        rec["reasons"].append("simulated confirmation file write failure")
    if confirmed and fault_inject == "crash_after_confirmation_file":
        # confirmation file is durable but publisher DB row is not yet written; recovery on a
        # later call must reuse this exact confirmation time (no retroactive upgrade)
        rec["status"] = "crash_after_confirmation_file_db_row_pending"
        return rec
    _insert_publisher_record(store, rec, ch)
    return rec


def _insert_publisher_record(store: Any, rec: dict[str, Any], ch: str) -> None:
    prediction_id = rec.get("prediction_id")
    con = _connect_publisher(store)
    try:
        con.execute(
            """INSERT INTO publication_records (record_id, ledger, prediction_id, strategy_id, strategy_version,
               signal_date, target_execution_date, target_execution_time, source_data_available_at, started_at,
               computed_at, payload_created_at, persistence_started_at, persistence_confirmed_at, content_hash,
               payload_path, confirmation_path, protocol_version, mode, source, source_data_hash, data_version,
               classification, proof_grade, missing_data_classification, reasons_json, confirmed, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(ledger, prediction_id) DO NOTHING""",
            (
                f"pub_paper_{prediction_id}", "paper", prediction_id, rec.get("strategy_id"), rec.get("strategy_version"),
                rec.get("signal_date"), rec.get("target_execution_date"), rec.get("target_execution_time"),
                rec.get("source_data_available_at"), rec.get("started_at"), rec.get("computed_at"), rec.get("payload_created_at"),
                rec.get("persistence_started_at"), rec.get("persistence_confirmed_at"), ch,
                str(rec.get("payload_path") or ""), str(rec.get("confirmation_path") or ""),
                rec.get("protocol_version") or "v3", rec.get("mode"), rec.get("source"), rec.get("source_data_hash"),
                rec.get("data_version"), rec.get("classification"), rec.get("proof_grade"),
                rec.get("missing_data_classification") or "DATA_READY",
                json.dumps(rec.get("reasons") or [], ensure_ascii=False, sort_keys=True),
                1 if rec.get("confirmed") else 0, rec.get("recorded_at") or iso_ts(),
            ),
        )
        con.commit()
    finally:
        con.close()


def _validate_orphan_confirmation_payload(rec: Any, row: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
    """Validate an orphan confirmation file against the committed paper prediction row.

    Returns (ok, normalized_record, reason). Never invents/upgrades confirmation time or
    classification: the original confirmed timestamp and stricter classification are kept.
    """
    if not isinstance(rec, dict):
        return False, {}, "confirmation file is not a JSON object"
    if rec.get("confirmed") is not True:
        return False, {}, "confirmation file is not confirmed"
    pid = rec.get("prediction_id")
    if not pid or pid != row.get("prediction_id"):
        return False, {}, "prediction_id mismatch"
    try:
        payload = json.loads(row.get("payload_json") or "{}")
    except Exception:  # noqa: BLE001
        return False, {}, "stored payload unreadable"
    ch = content_hash(payload, schema=str(payload.get("schema")))
    if ch != row.get("content_hash") or rec.get("content_hash") != ch:
        return False, {}, "content hash does not match committed prediction row"
    required = ("target_execution_time", "source_data_available_at", "computed_at", "payload_created_at", "persistence_started_at", "persistence_confirmed_at")
    missing = [k for k in required if not rec.get(k)]
    if missing:
        return False, {}, f"confirmation missing timing fields: {missing}"
    cls = classify_publication(
        source_data_available_at=rec.get("source_data_available_at"), computed_at=rec.get("computed_at"),
        payload_created_at=rec.get("payload_created_at"), persistence_started_at=rec.get("persistence_started_at"),
        persistence_confirmed_at=rec.get("persistence_confirmed_at"), target_execution_time=rec.get("target_execution_time"),
        signal_date=payload.get("signal_date"), target_execution_date=payload.get("target_execution_date"),
        has_weights=True, weights_valid=_payload_weights_valid(payload), started_at=rec.get("started_at"),
    )
    recomputed = cls["classification"]
    original = rec.get("classification")
    # never upgrade: keep the stricter of original vs recomputed; invalid always stays invalid
    if recomputed == "INVALID" or original == "INVALID":
        classification = "INVALID"
    elif original == "BACKFILLED" or recomputed == "BACKFILLED":
        classification = "BACKFILLED"
    else:
        classification = "TRUE_PROSPECTIVE"
    proof_grade = "INVALID" if classification == "INVALID" else "PERSISTENCE_CONFIRMED_V3"
    normalized = dict(rec)
    normalized["classification"] = classification
    normalized["proof_grade"] = proof_grade
    normalized["payload_path"] = rec.get("payload_path") or str(publisher_dir_from_rec(rec))
    if classification == "INVALID":
        normalized["reasons"] = list(rec.get("reasons") or []) + cls.get("reasons", [])
    return True, normalized, "ok"


def publisher_dir_from_rec(rec: dict[str, Any]) -> str:
    return str(rec.get("payload_path") or "")


def recover_orphan_confirmations(store: Any, paper_store: Any, *, prediction_id: str | None = None) -> dict[str, Any]:
    """Safe detection/recovery of orphan paper confirmation files (file written, publisher DB row missing).

    Only files matching a committed paper prediction's content hash, confirmed flag and valid
    timing are recovered; original persistence_confirmed_at and stricter classification are
    preserved (never a retroactive upgrade). Invalid/mismatched files are reported and left untouched.
    """
    conf_dir = publisher_dir(store) / "confirmations"
    if not conf_dir.exists():
        return {"schema": "quantlab.orphan_confirmation_recovery.v1", "n_scanned": 0, "recovered": [], "invalid": [], "skipped_existing": 0}
    existing = {(r["ledger"], r["prediction_id"]) for r in _read_publisher_records(store)}
    files = sorted(conf_dir.glob(f"{prediction_id}.json" if prediction_id else "*.json"))
    recovered, invalid, skipped = [], [], 0
    for path in files:
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            invalid.append({"file": path.name, "reason": f"unreadable JSON: {type(exc).__name__}: {exc}"})
            continue
        pid = str(rec.get("prediction_id") or "") if isinstance(rec, dict) else ""
        if not pid:
            invalid.append({"file": path.name, "reason": "missing prediction_id"})
            continue
        if ("paper", pid) in existing:
            skipped += 1
            continue
        row = paper_store.fetchone("SELECT * FROM paper_predictions WHERE prediction_id=?", (pid,))
        if row is None:
            invalid.append({"prediction_id": pid, "file": path.name, "reason": "no matching paper prediction row"})
            continue
        ok, normalized, reason = _validate_orphan_confirmation_payload(rec, row)
        if not ok:
            invalid.append({"prediction_id": pid, "file": path.name, "reason": reason})
            continue
        try:
            _insert_publisher_record(store, normalized, normalized["content_hash"])
        except Exception as exc:  # noqa: BLE001
            invalid.append({"prediction_id": pid, "file": path.name, "reason": f"insert failed: {type(exc).__name__}: {exc}"})
            continue
        existing.add(("paper", pid))
        recovered.append({"prediction_id": pid, "classification": normalized["classification"], "proof_grade": normalized["proof_grade"], "persistence_confirmed_at": normalized.get("persistence_confirmed_at")})
    return {"schema": "quantlab.orphan_confirmation_recovery.v1", "n_scanned": len(files), "recovered": recovered, "invalid": invalid, "skipped_existing": skipped}


def recover_orphan_confirmation_for_prediction(store: Any, paper_store: Any, prediction_id: str) -> dict[str, Any]:
    return recover_orphan_confirmations(store, paper_store, prediction_id=prediction_id)


def _read_publisher_records(store: Any, ledger: str | None = None) -> list[dict[str, Any]]:
    path = publisher_db_path(store)
    if not path.exists():
        return []
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        sql = "SELECT * FROM publication_records"
        params: tuple[Any, ...] = ()
        if ledger:
            sql += " WHERE ledger=?"
            params = (ledger,)
        rows = [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()
    for r in rows:
        with contextlib.suppress(Exception):
            r["reasons"] = json.loads(r.get("reasons_json") or "[]")
    return rows


def read_publisher_records(store: Any, ledger: str | None = None) -> list[dict[str, Any]]:
    return _read_publisher_records(store, ledger)


def _forward_grade(obs: dict[str, Any], payload: dict[str, Any] | None, conf: dict[str, Any] | None, payload_ok: bool | None) -> tuple[str, str, list[str]]:
    """Return (proof_grade, classification, reasons) for a forward observation."""
    schema = str((payload or {}).get("schema") or "")
    if schema == "quantlab.forward_observation.v3" or obs.get("proof_level") == "V3_PERSISTENCE_CONFIRMED":
        if payload_ok is False:
            return "INVALID", "INVALID", ["payload hash/file verification failed"]
        if conf is not None and int(conf.get("confirmed") or 0) == 1 and conf.get("proof_level") == "V3_PERSISTENCE_CONFIRMED":
            return "PERSISTENCE_CONFIRMED_V3", str(obs.get("provenance") or "INCONCLUSIVE"), []
        return "UNVERIFIED", str(obs.get("provenance") or "INCONCLUSIVE"), ["v3 record has no confirmed publication confirmation (never backfilled later)"]
    if schema == "quantlab.forward_observation.v1" or (not obs.get("committed_at") and not obs.get("proof_level")):
        return "LEGACY_V1", str(obs.get("provenance") or "UNKNOWN"), ["legacy v1 record preserved; not upgraded"]
    if obs.get("committed_at") is not None:
        return "LEGACY_V2", str(obs.get("provenance") or "UNKNOWN"), ["legacy v2 (committed_at) record preserved; not upgraded to v3"]
    return "UNVERIFIED", str(obs.get("provenance") or "UNKNOWN"), ["no persistence proof"]


def audit_predictions(store: Any, *, paper_store: Any = None, forward_db_path: Path | str | None = None, recover_orphans: bool = True) -> dict[str, Any]:
    """Audit both forward and paper predictions with conservative proof grades.

    By default runs safe orphan-confirmation recovery first (original confirmation time and
    stricter classification preserved; never a retroactive upgrade).
    """
    from quantlab.paper.protocol import default_paper_store

    ps = paper_store or default_paper_store(store)
    fdb = Path(forward_db_path) if forward_db_path else (Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite")
    orphan_recovery = None
    if recover_orphans:
        try:
            orphan_recovery = recover_orphan_confirmations(store, ps)
        except Exception as exc:  # noqa: BLE001
            orphan_recovery = {"schema": "quantlab.orphan_confirmation_recovery.v1", "error": f"{type(exc).__name__}: {exc}"}
    pub_records = {(r["ledger"], r["prediction_id"]): r for r in _read_publisher_records(store)}
    entries: list[dict[str, Any]] = []
    forward_by_obs: dict[str, dict[str, Any]] = {}
    if fdb.exists():
        con = sqlite3.connect(f"file:{fdb}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            obs_rows = [dict(r) for r in con.execute("SELECT * FROM observations ORDER BY signal_date, strategy_id").fetchall()]
            conf_rows = {}
            try:
                conf_rows = {r["observation_id"]: dict(r) for r in con.execute("SELECT * FROM publication_confirmations").fetchall()}
            except sqlite3.OperationalError:
                conf_rows = {}
        finally:
            con.close()
        for obs in obs_rows:
            payload = None
            payload_ok = None
            path = Path(obs.get("payload_path") or "")
            if path.exists():
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    payload_ok = content_hash(payload, schema=str(payload.get("schema"))) == obs.get("immutable_prediction_hash")
                except Exception:  # noqa: BLE001
                    payload_ok = False
            else:
                payload_ok = False
            grade, cls, reasons = _forward_grade(obs, payload, conf_rows.get(obs["observation_id"]), payload_ok)
            entry = {
                "ledger": "forward", "prediction_id": obs["observation_id"], "strategy_id": obs["strategy_id"],
                "strategy_version": obs["strategy_version"], "signal_date": obs["signal_date"],
                "target_execution_date": obs["target_execution_date"], "target_execution_time": obs.get("target_execution_time"),
                "content_hash": obs.get("immutable_prediction_hash"), "provenance": obs.get("provenance"),
                "proof_grade": grade, "classification": cls, "reasons": reasons,
                "payload_path": str(path), "payload_hash_verified": payload_ok,
                "persistence_confirmed_at": (conf_rows.get(obs["observation_id"]) or {}).get("persistence_confirmed_at"),
                "missing_data_classification": "DATA_READY",
            }
            entries.append(entry)
            forward_by_obs[obs["observation_id"]] = entry
    for row in ps.fetchall("SELECT * FROM paper_predictions ORDER BY target_execution_date, strategy_id"):
        try:
            payload = json.loads(row["payload_json"])
        except Exception:  # noqa: BLE001
            payload = {}
        pid = row["prediction_id"]
        if row.get("source") == "forward_ledger" and row.get("source_observation_id") in forward_by_obs:
            f = forward_by_obs[row["source_observation_id"]]
            grade = f["proof_grade"]
            cls = f["classification"] if f["classification"] in ("TRUE_PROSPECTIVE", "BACKFILLED", "INVALID") else "HISTORICAL"
            reasons = [f"imported read-only from forward observation {row['source_observation_id']} ({grade}); original grade preserved"] + f["reasons"]
            conf_at = f.get("persistence_confirmed_at")
        else:
            rec = pub_records.get(("paper", pid))
            if rec is not None:
                grade = rec["proof_grade"] if rec["proof_grade"] in PROOF_GRADES else "UNVERIFIED"
                cls = rec["classification"]
                reasons = rec.get("reasons") or []
                conf_at = rec.get("persistence_confirmed_at")
                if rec["confirmed"] and rec["confirmation_path"] and not Path(rec["confirmation_path"]).exists():
                    grade, cls = "INVALID", "INVALID"
                    reasons = reasons + ["confirmation file missing"]
            elif row["mode"] == "HISTORICAL_REPLAY":
                grade, cls, reasons = "UNVERIFIED", "HISTORICAL", ["historical replay prediction: never true prospective evidence"]
                conf_at = None
            else:
                grade, cls, reasons = "UNVERIFIED", "INVALID", ["bare frozen_at timestamp is not publication persistence proof"]
                conf_at = None
        entries.append({
            "ledger": "paper", "prediction_id": pid, "strategy_id": row["strategy_id"],
            "strategy_version": row["strategy_version"], "signal_date": row["signal_date"],
            "target_execution_date": row["target_execution_date"], "target_execution_time": row.get("target_execution_time"),
            "content_hash": row["content_hash"], "source": row["source"], "mode": row["mode"],
            "proof_grade": grade, "classification": cls, "reasons": reasons,
            "persistence_confirmed_at": conf_at, "missing_data_classification": "DATA_READY",
            "frozen_at": row.get("frozen_at"), "source_observation_id": row.get("source_observation_id"),
            "payload_hash_verified": content_hash(payload, schema=str(payload.get("schema"))) == row["content_hash"],
        })
    counts_by_grade: dict[str, int] = {}
    counts_by_ledger_grade: dict[str, dict[str, int]] = {}
    for e in entries:
        counts_by_grade[e["proof_grade"]] = counts_by_grade.get(e["proof_grade"], 0) + 1
        lg = counts_by_ledger_grade.setdefault(e["ledger"], {})
        lg[e["proof_grade"]] = lg.get(e["proof_grade"], 0) + 1
    accepted_true = [e for e in entries if e["classification"] == "TRUE_PROSPECTIVE" and e["proof_grade"] in ("PERSISTENCE_CONFIRMED_V3", "LEGACY_V2", "LEGACY_V1")]
    return {
        "schema": "quantlab.prediction_audit.v1",
        "audited_at": iso_ts(),
        "proof_grades": list(PROOF_GRADES),
        "n_records": len(entries),
        "counts_by_grade": counts_by_grade,
        "counts_by_ledger_grade": counts_by_ledger_grade,
        "n_true_prospective_accepted": len(accepted_true),
        "n_unverified": counts_by_grade.get("UNVERIFIED", 0),
        "n_invalid": counts_by_grade.get("INVALID", 0),
        "forward_ledger_present": fdb.exists(),
        "orphan_confirmation_recovery": orphan_recovery,
        "legacy_grade_preserved": all(e["proof_grade"] != "LEGACY_V2" or e["classification"] != "INVALID" for e in entries if e["ledger"] == "forward"),
        "entries": entries,
        "rules": {
            "prospective_requires": "PERSISTENCE_CONFIRMED_V3 (or preserved LEGACY_V1/V2 provenance) with classification TRUE_PROSPECTIVE",
            "bare_frozen_at_accepted": False,
            "retrospective_upgrade": False,
        },
    }


def list_predictions(store: Any, *, ledger: str | None = None, grade: str | None = None, paper_store: Any = None, forward_db_path: Path | str | None = None) -> list[dict[str, Any]]:
    audit = audit_predictions(store, paper_store=paper_store, forward_db_path=forward_db_path)
    out = audit["entries"]
    if ledger:
        out = [e for e in out if e["ledger"] == ledger]
    if grade:
        out = [e for e in out if e["proof_grade"] == grade]
    return out


def verify_prediction(store: Any, prediction_id: str, *, paper_store: Any = None, forward_db_path: Path | str | None = None) -> dict[str, Any]:
    """Independently verify content hash, payload file, DB row and confirmation for one prediction."""
    from quantlab.paper.protocol import default_paper_store

    ps = paper_store or default_paper_store(store)
    fdb = Path(forward_db_path) if forward_db_path else (Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite")
    checks: list[dict[str, Any]] = []
    record: dict[str, Any] | None = None
    if fdb.exists():
        con = sqlite3.connect(f"file:{fdb}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            row = con.execute("SELECT * FROM observations WHERE observation_id=?", (prediction_id,)).fetchone()
            conf = con.execute("SELECT * FROM publication_confirmations WHERE observation_id=?", (prediction_id,)).fetchone()
            if row is not None:
                record = dict(row)
                p = Path(row["payload_path"])
                exists = p.exists()
                file_hash_ok = False
                if exists:
                    try:
                        payload = json.loads(p.read_text(encoding="utf-8"))
                        file_hash_ok = content_hash(payload, schema=str(payload.get("schema"))) == row["immutable_prediction_hash"]
                    except Exception:  # noqa: BLE001
                        file_hash_ok = False
                checks.append({"check": "db_row_present", "ok": True})
                checks.append({"check": "payload_file_present", "ok": exists, "path": str(p)})
                checks.append({"check": "payload_hash_matches_db", "ok": file_hash_ok})
                if conf is not None:
                    checks.append({"check": "publication_confirmation", "ok": bool(conf["confirmed"]), "persistence_confirmed_at": conf["persistence_confirmed_at"], "provenance": conf["provenance"]})
                if conf is not None and conf["confirmation_path"]:
                    cp = Path(conf["confirmation_path"])
                    checks.append({"check": "confirmation_file_present", "ok": cp.exists(), "path": str(cp)})
        finally:
            con.close()
    if record is None:
        row = ps.fetchone("SELECT * FROM paper_predictions WHERE prediction_id=?", (prediction_id,))
        if row is not None:
            record = row
            payload = json.loads(row["payload_json"])
            ch = content_hash(payload, schema=str(payload.get("schema")))
            checks.append({"check": "db_row_present", "ok": True})
            checks.append({"check": "payload_hash_matches_db", "ok": ch == row["content_hash"]})
            recs = {(r["ledger"], r["prediction_id"]): r for r in _read_publisher_records(store)}
            rec = recs.get(("paper", prediction_id))
            if rec is not None:
                checks.append({"check": "publisher_record_present", "ok": True, "classification": rec["classification"], "proof_grade": rec["proof_grade"]})
                checks.append({"check": "publisher_content_hash_matches", "ok": rec["content_hash"] == row["content_hash"]})
                pp = Path(rec.get("payload_path") or "")
                p_ok = pp.exists()
                if p_ok:
                    try:
                        pobj = json.loads(pp.read_text(encoding="utf-8"))
                        pobj.pop("_publication", None)
                        p_ok = sha256_json(pobj) == row["content_hash"]
                    except Exception:  # noqa: BLE001
                        p_ok = False
                checks.append({"check": "payload_file_present_and_hash_matches", "ok": p_ok, "path": str(pp)})
                cp = Path(rec.get("confirmation_path") or "")
                checks.append({"check": "confirmation_file_present", "ok": cp.exists(), "path": str(cp)})
            elif row.get("source") == "forward_ledger":
                checks.append({"check": "imported_from_forward_ledger", "ok": True, "source_observation_id": row.get("source_observation_id")})
            else:
                orphan = publisher_dir(store) / "confirmations" / f"{prediction_id}.json"
                if orphan.exists():
                    try:
                        ok_orphan, norm_orphan, reason_orphan = _validate_orphan_confirmation_payload(json.loads(orphan.read_text(encoding="utf-8")), row)
                    except Exception as exc:  # noqa: BLE001
                        ok_orphan, norm_orphan, reason_orphan = False, {}, f"{type(exc).__name__}: {exc}"
                    checks.append({"check": "orphan_confirmation_file_present", "ok": True, "file": str(orphan), "recoverable": ok_orphan, "reason": reason_orphan, "classification": norm_orphan.get("classification") if ok_orphan else None})
                    checks.append({"check": "publication_confirmation", "ok": False, "reason": "orphan confirmation file present but no publisher record; recoverable via prediction audit / safe recovery"})
                else:
                    checks.append({"check": "publication_confirmation", "ok": False, "reason": "no publisher confirmation record (bare frozen_at is unverified)"})
    if record is None:
        return {"schema": "quantlab.prediction_verify.v1", "prediction_id": prediction_id, "found": False, "verified": False, "checks": []}
    ok = all(c["ok"] for c in checks)
    return {"schema": "quantlab.prediction_verify.v1", "prediction_id": prediction_id, "found": True, "verified": ok, "checks": checks}


def prediction_lineage(store: Any, prediction_id: str, *, paper_store: Any = None, forward_db_path: Path | str | None = None) -> dict[str, Any]:
    """Return the lineage chain: forward observation -> publication confirmation -> paper imports -> orders/trades."""
    from quantlab.paper.protocol import default_paper_store

    ps = paper_store or default_paper_store(store)
    fdb = Path(forward_db_path) if forward_db_path else (Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite")
    chain: list[dict[str, Any]] = []
    f_obs = None
    if fdb.exists():
        con = sqlite3.connect(f"file:{fdb}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            r = con.execute("SELECT * FROM observations WHERE observation_id=?", (prediction_id,)).fetchone()
            if r is not None:
                f_obs = dict(r)
                chain.append({"step": "forward_observation", "observation_id": prediction_id, "strategy_id": f_obs["strategy_id"], "provenance": f_obs["provenance"], "content_hash": f_obs["immutable_prediction_hash"], "payload_path": f_obs["payload_path"]})
                conf = con.execute("SELECT * FROM publication_confirmations WHERE observation_id=?", (prediction_id,)).fetchone()
                if conf is not None:
                    chain.append({"step": "publication_confirmation", "confirmed": bool(conf["confirmed"]), "proof_level": conf["proof_level"], "persistence_confirmed_at": conf["persistence_confirmed_at"], "confirmation_path": conf["confirmation_path"]})
        finally:
            con.close()
    paper_pred = None
    if f_obs is not None:
        paper_pred = ps.fetchone("SELECT * FROM paper_predictions WHERE source_observation_id=?", (prediction_id,))
        if paper_pred is None:
            paper_pred = ps.fetchone("SELECT * FROM paper_predictions WHERE prediction_id=?", (prediction_id,))
    else:
        paper_pred = ps.fetchone("SELECT * FROM paper_predictions WHERE prediction_id=?", (prediction_id,))
    if paper_pred is not None:
        chain.append({"step": "paper_prediction", "prediction_id": paper_pred["prediction_id"], "strategy_id": paper_pred["strategy_id"], "mode": paper_pred["mode"], "source": paper_pred["source"], "content_hash": paper_pred["content_hash"], "frozen_at": paper_pred["frozen_at"], "source_observation_id": paper_pred.get("source_observation_id")})
        orders = ps.fetchall("SELECT order_id, account_id, status, requested_quantity, symbol, side, trading_date FROM orders WHERE prediction_id=? ORDER BY order_id", (paper_pred["prediction_id"],))
        if orders:
            chain.append({"step": "orders", "n_orders": len(orders), "orders": orders[:50]})
            trades = ps.fetchall("SELECT t.trade_id, t.account_id, t.symbol, t.side, t.quantity, t.price, t.trading_date FROM trades t JOIN orders o ON o.order_id=t.order_id WHERE o.prediction_id=? ORDER BY t.trade_id", (paper_pred["prediction_id"],))
            if trades:
                chain.append({"step": "trades", "n_trades": len(trades), "trades": trades[:50]})
        links = ps.fetchall("SELECT observation_id, classification, continuous_eligible FROM protocol_links WHERE observation_id=?", (paper_pred.get("source_observation_id") or prediction_id,))
        if links:
            chain.append({"step": "protocol_link", **links[0]})
    for rec in _read_publisher_records(store):
        if rec["prediction_id"] == prediction_id:
            chain.append({"step": "publisher_record", "ledger": rec["ledger"], "classification": rec["classification"], "proof_grade": rec["proof_grade"], "confirmed": bool(rec["confirmed"]), "persistence_confirmed_at": rec["persistence_confirmed_at"], "payload_path": rec["payload_path"], "confirmation_path": rec["confirmation_path"]})
            break
    return {"schema": "quantlab.prediction_lineage.v1", "prediction_id": prediction_id, "found": bool(chain), "chain": chain}


def write_prediction_audit(store: Any, audit: dict[str, Any], *, out_dir: Path | str | None = None) -> dict[str, str]:
    root = Path(out_dir) if out_dir is not None else publisher_dir(store) / "audit"
    root.mkdir(parents=True, exist_ok=True)
    jp = root / "prediction_audit.json"
    atomic_write_text(jp, json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    lines = [
        "# Prediction Publication Audit",
        "",
        f"- Audited at: {audit['audited_at']}",
        f"- Records: {audit['n_records']} | accepted TRUE_PROSPECTIVE: {audit['n_true_prospective_accepted']} | UNVERIFIED: {audit['n_unverified']} | INVALID: {audit['n_invalid']}",
        f"- Counts by grade: {json.dumps(audit['counts_by_grade'], sort_keys=True)}",
        f"- Counts by ledger/grade: {json.dumps(audit['counts_by_ledger_grade'], sort_keys=True)}",
        "",
        "| ledger | prediction | strategy | target date | grade | classification | reasons |",
        "|---|---|---|---|---|---|---|",
    ]
    for e in audit["entries"][:200]:
        lines.append(f"| {e['ledger']} | {e['prediction_id']} | {e['strategy_id']} | {e['target_execution_date']} | {e['proof_grade']} | {e['classification']} | {'; '.join(e.get('reasons') or [])[:120]} |")
    mp = root / "prediction_audit.md"
    atomic_write_text(mp, "\n".join(lines) + "\n")
    return {"json": str(jp), "markdown": str(mp)}


__all__ = [
    "PROOF_GRADES", "CLASSIFICATIONS", "MISSING_DATA_CLASSES", "publisher_dir", "publisher_db_path",
    "content_hash", "classify_publication", "publish_paper_prediction_confirmation",
    "read_publisher_records", "audit_predictions", "list_predictions", "verify_prediction",
    "prediction_lineage", "write_prediction_audit",
]
