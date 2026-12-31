"""Phase 7.1 backup and recovery.

Consistent SQLite snapshots use the SQLite online backup API (safe while the
WAL database is open), plus copied forward payload/confirmation files referenced
by observations.  Every backup writes a manifest with file sizes + SHA-256,
source data_version, code version, timestamps, per-database table counts and
content hashes, and SQLite integrity checks.  Historical backups are never
deleted automatically; retention/space is report-only.

Restore drills always target an isolated directory and compare prediction
count/hash, accounts, cash, positions, orders, trades, NAV, ledger and Daily
Run status against the source (read-only).  Production is never written by
restore verification.

CLI: ``quantlab backup create|list|verify|restore|status``.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.operations.health import code_version
from quantlab.paper.util import atomic_write_text, iso_ts, sha256_file

BACKUP_SCHEMA = "quantlab.backup_manifest.v1"
KEY_TABLES = {
    "forward": ["observations", "evaluations", "strategies", "publication_confirmations"],
    "paper": ["accounts", "positions", "orders", "trades", "ledger", "nav_history", "daily_runs", "run_steps", "paper_predictions", "protocols", "state_archive"],
    "publisher": ["publication_records"],
}


def _ro_connect(path: Path | str, timeout: float = 30.0) -> sqlite3.Connection:
    """Open a backup/source SQLite file read-only without touching sidecars when WAL is absent/empty.

    Uses :func:`quantlab.paper.db.read_only_uri`: ``immutable=1`` when the ``-wal``
    file is absent or empty (no ``-shm``/``-wal`` sidecar modification), and plain
    ``mode=ro`` when an unmerged non-empty WAL exists so committed WAL rows are read.
    """
    from quantlab.paper.db import read_only_uri

    return sqlite3.connect(read_only_uri(path), uri=True, timeout=timeout)


def backup_root(store: Any) -> Path:
    """Pure path builder (never creates directories; read paths must not write)."""
    return Path(store.settings.artifacts_dir) / "backups"


def ensure_backup_root(store: Any) -> Path:
    root = backup_root(store)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _new_backup_id(label: str | None = None) -> str:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    base = f"backup_{stamp}"
    if label:
        safe = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in str(label))[:40]
        base = f"{base}_{safe}"
    return base


def _sqlite_snapshot(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    from quantlab.paper.db import read_only_uri

    src_con = sqlite3.connect(read_only_uri(src), uri=True, timeout=30.0)
    try:
        dst_con = sqlite3.connect(str(dst))
        try:
            src_con.backup(dst_con)
        finally:
            dst_con.close()
    finally:
        src_con.close()
    return True


def _db_stats(path: Path, kind: str) -> dict[str, Any]:
    if not path.exists():
        return {"present": False}
    con = _ro_connect(path)
    con.row_factory = sqlite3.Row
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
        counts: dict[str, int] = {}
        hashes: dict[str, str] = {}
        for t in KEY_TABLES.get(kind, []):
            if t not in tables:
                continue
            cnt = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            counts[t] = int(cnt)
            rows = con.execute(f"SELECT * FROM {t}").fetchall()
            canon = [json.dumps({k: r[k] for k in r.keys()}, sort_keys=True, default=str) for r in rows]  # noqa: SIM118
            canon.sort()
            hashes[t] = hashlib.sha256("\n".join(canon).encode("utf-8")).hexdigest()
    finally:
        con.close()
    return {"present": True, "integrity_check": integrity, "table_counts": counts, "table_hashes": hashes, "n_tables": len(tables), "size_bytes": path.stat().st_size, "sha256": sha256_file(path)}


def _collect_forward_payloads(fdb: Path) -> list[Path]:
    if not fdb.exists():
        return []
    con = _ro_connect(fdb)
    try:
        rows = con.execute("SELECT payload_path FROM observations").fetchall()
        paths = [Path(r[0]) for r in rows if r and r[0]]
        with contextlib.suppress(sqlite3.OperationalError):
            crows = con.execute("SELECT confirmation_path FROM publication_confirmations").fetchall()
            paths += [Path(r[0]) for r in crows if r and r[0]]
    except Exception:  # noqa: BLE001
        paths = []
    finally:
        con.close()
    return [p for p in paths if p.exists()]


def create_backup(store: Any, *, label: str | None = None, backup_id: str | None = None) -> dict[str, Any]:
    """Create a consistent snapshot backup under artifacts/backups/<id>/ (never overwrites/deletes)."""
    arts = Path(store.settings.artifacts_dir)
    root = ensure_backup_root(store)
    bid = backup_id or _new_backup_id(label)
    target = root / bid
    if target.exists():
        raise FileExistsError(f"backup {bid} already exists; refusing to overwrite historical backup")
    target.mkdir(parents=True)
    created_at = iso_ts()
    files: list[dict[str, Any]] = []
    db_stats: dict[str, Any] = {}
    sources = {
        "forward": arts / "forward" / "forward.sqlite",
        "paper": arts / "paper" / "paper.sqlite",
        "publisher": arts / "predictions" / "publisher.sqlite",
    }
    for kind, src in sources.items():
        dst = target / f"{kind}.sqlite"
        if _sqlite_snapshot(src, dst):
            files.append({"path": dst.name, "bytes": dst.stat().st_size, "sha256": sha256_file(dst), "source": f"{kind}.sqlite", "kind": "sqlite_snapshot"})
            db_stats[kind] = _db_stats(dst, kind)
        else:
            db_stats[kind] = {"present": False}
    # referenced forward payload + confirmation files
    payload_dir = target / "forward_payloads"
    payload_manifest = []
    for p in _collect_forward_payloads(sources["forward"]):
        rel_name = hashlib.sha256(str(p).encode()).hexdigest()[:16] + "_" + p.name
        dst = payload_dir / rel_name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)
        h = sha256_file(dst)
        payload_manifest.append({"original_name": p.name, "backup_path": f"forward_payloads/{rel_name}", "bytes": dst.stat().st_size, "sha256": h})
        files.append({"path": f"forward_payloads/{rel_name}", "bytes": dst.stat().st_size, "sha256": h, "kind": "payload_file"})
    try:
        data_version = store.compute_data_version(record=False)
    except Exception:  # noqa: BLE001
        data_version = None
    manifest = {
        "schema": BACKUP_SCHEMA,
        "backup_id": bid,
        "label": label,
        "created_at": created_at,
        "data_version": data_version,
        "code_version": code_version(),
        "files": files,
        "databases": db_stats,
        "forward_payload_count": len(payload_manifest),
        "forward_payload_manifest": payload_manifest,
        "retention_policy": "manual/automatic pruning is never performed by this tool; historical backups are preserved",
        "integrity_check": all(v.get("integrity_check") in ("ok", None) for v in db_stats.values()),
    }
    manifest_path = target / "manifest.json"
    atomic_write_text(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    verification = verify_backup(target)
    manifest["verification"] = {"ok": verification["ok"], "issues": verification["issues"], "checked_at": iso_ts()}
    if verification["ok"]:
        atomic_write_text(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    return {
        "schema": "quantlab.backup_create_result.v1",
        "status": "CREATED" if verification["ok"] else "CREATED_WITH_WARNINGS",
        "backup_id": bid,
        "path": str(target),
        "created_at": created_at,
        "data_version": data_version,
        "code_version": code_version(),
        "n_files": len(files),
        "databases": {k: {"present": v.get("present"), "integrity_check": v.get("integrity_check"), "table_counts": v.get("table_counts", {})} for k, v in db_stats.items()},
        "verification": verification,
        "manifest_path": str(manifest_path),
    }


def _verify_legacy_manifest(bdir: Path, manifest: dict[str, Any], manifest_path: Path, *, verify_sqlite: bool = True) -> dict[str, Any]:
    """Handle legacy/simplified pre-7.1 backup manifests without crashing and without claiming verification."""
    checks: list[dict[str, Any]] = []
    issues: list[str] = [
        "legacy/simplified manifest format (not quantlab.backup_manifest.v1): cannot prove publisher DB, forward payload files, per-table counts/hashes; NOT a valid Phase 7.1 backup and verification is not claimed"
    ]
    files = manifest.get("files")
    entries: list[tuple[str, dict[str, Any]]] = []
    if isinstance(files, dict):
        entries = [(str(k), v if isinstance(v, dict) else {}) for k, v in files.items()]
    elif isinstance(files, list):
        entries = [(str(i), v if isinstance(v, dict) else {}) for i, v in enumerate(files)]
    for key, fe in entries:
        candidates = [bdir / f"{key}.sqlite"]
        if fe.get("backup"):
            candidates.append(bdir / Path(str(fe["backup"])).name)
        path = next((p for p in candidates if p.exists()), candidates[0])
        if not path.exists():
            checks.append({"file": key, "path": str(path), "ok": False, "reason": "missing"})
            issues.append(f"missing file for legacy backup entry {key}")
            continue
        sha = sha256_file(path)
        bytes_ok = fe.get("bytes") is None or path.stat().st_size == int(fe["bytes"])
        sha_ok = fe.get("sha256") is None or sha == fe.get("sha256")
        integrity = None
        if path.suffix == ".sqlite":
            if verify_sqlite:
                try:
                    con = _ro_connect(path, timeout=10.0)
                    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
                    con.close()
                except Exception as exc:  # noqa: BLE001
                    integrity = f"error:{type(exc).__name__}"
            else:
                integrity = fe.get("integrity_check") if fe.get("integrity_check") in ("ok", None) else fe.get("integrity_check")
        ok = bytes_ok and sha_ok and (integrity in (None, "ok"))
        checks.append({"file": key, "path": str(path), "ok": ok, "sha256": sha, "expected_sha256": fe.get("sha256"), "bytes": path.stat().st_size, "integrity_check": integrity})
        if not sha_ok:
            issues.append(f"legacy backup file {key} sha256 does not match manifest")
        if not bytes_ok:
            issues.append(f"legacy backup file {key} size does not match manifest")
        if integrity not in (None, "ok"):
            issues.append(f"legacy backup file {key} sqlite integrity_check failed: {integrity}")
    return {
        "schema": "quantlab.backup_verify.v1",
        "ok": False,
        "legacy_format": True,
        "valid_phase7_1_backup": False,
        "backup_id": manifest.get("backup_id") or bdir.name,
        "path": str(bdir),
        "created_at": manifest.get("created_at"),
        "data_version": manifest.get("data_version"),
        "code_version": manifest.get("code_version"),
        "issues": issues,
        "checks": checks,
        "recovery_ready": False,
        "note": "legacy pre-7.1 backup: file hashes/integrity checked where possible, but no table hashes, publisher DB or forward payload files are present; create a new 7.1 backup and run an isolated restore drill",
    }


def verify_backup(backup_dir: Path | str, *, verify_sqlite: bool = True) -> dict[str, Any]:
    """Verify manifest hashes (+ SQLite integrity when ``verify_sqlite``) and recovery readiness.

    ``verify_sqlite=False`` performs content-hash-only verification from the manifest
    and recorded integrity snapshots: it never opens backup SQLite files (used by the
    read-only web health/overview path so backup sidecars can never be touched).
    """
    bdir = Path(backup_dir)
    issues: list[str] = []
    checks: list[dict[str, Any]] = []
    manifest_path = bdir / "manifest.json"
    if not manifest_path.exists():
        return {"schema": "quantlab.backup_verify.v1", "ok": False, "issues": [f"manifest.json missing in {bdir}"], "checks": [], "backup_id": None}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"schema": "quantlab.backup_verify.v1", "ok": False, "issues": [f"manifest invalid JSON: {type(exc).__name__}: {exc}"], "checks": [], "backup_id": None}
    if manifest.get("schema") != BACKUP_SCHEMA:
        return _verify_legacy_manifest(bdir, manifest, manifest_path, verify_sqlite=verify_sqlite)
    base_dir = bdir.resolve()
    for fe in manifest.get("files", []):
        rel_path = str(fe.get("path") or "")
        p = (bdir / rel_path).resolve()
        try:
            p.relative_to(base_dir)
        except ValueError:
            issues.append(f"invalid manifest file path outside backup dir: {rel_path}")
            checks.append({"file": rel_path, "ok": False, "reason": "path_outside_backup_dir"})
            continue
        if not p.exists():
            checks.append({"file": fe["path"], "ok": False, "reason": "missing"})
            issues.append(f"missing file {fe['path']}")
            continue
        h = sha256_file(p)
        ok = h == fe.get("sha256") and p.stat().st_size == fe.get("bytes")
        checks.append({"file": fe["path"], "ok": ok, "sha256": h, "expected_sha256": fe.get("sha256"), "bytes": p.stat().st_size})
        if not ok:
            issues.append(f"hash/size mismatch for {fe['path']}")
    for kind, stats in (manifest.get("databases") or {}).items():
        if not stats.get("present"):
            continue
        p = bdir / f"{kind}.sqlite"
        if not p.exists():
            issues.append(f"database snapshot {kind}.sqlite missing")
            continue
        if not verify_sqlite:
            recorded = stats.get("integrity_check")
            ok = recorded in (None, "ok")
            checks.append({"database": kind, "ok": ok, "integrity_check": recorded, "counts_match": None, "sqlite_opened": False, "verification": "manifest_hash_only"})
            if recorded not in (None, "ok"):
                issues.append(f"sqlite integrity_check recorded as {recorded} in manifest for {kind}")
            continue
        try:
            con = _ro_connect(p)
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            # recovery check: key tables readable and counts match manifest
            counts_ok = True
            for t, expected in (stats.get("table_counts") or {}).items():
                if t not in tables:
                    counts_ok = False
                    issues.append(f"table {t} missing from {kind} backup snapshot")
                    continue
                actual = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                if actual != expected:
                    counts_ok = False
                    issues.append(f"table {t} count mismatch in {kind} backup: {actual} != {expected}")
            con.close()
            ok = integrity == "ok" and counts_ok
            checks.append({"database": kind, "ok": ok, "integrity_check": integrity, "counts_match": counts_ok, "sqlite_opened": True})
            if integrity != "ok":
                issues.append(f"sqlite integrity_check failed for {kind}: {integrity}")
        except Exception as exc:  # noqa: BLE001
            checks.append({"database": kind, "ok": False, "error": f"{type(exc).__name__}: {exc}", "sqlite_opened": True})
            issues.append(f"sqlite integrity check error for {kind}: {type(exc).__name__}: {exc}")
    return {
        "schema": "quantlab.backup_verify.v1",
        "ok": not issues,
        "backup_id": manifest.get("backup_id"),
        "path": str(bdir),
        "created_at": manifest.get("created_at"),
        "data_version": manifest.get("data_version"),
        "code_version": manifest.get("code_version"),
        "issues": issues,
        "checks": checks,
        "sqlite_opened": bool(verify_sqlite),
        "verification_mode": "full" if verify_sqlite else "hash_only_manifest",
        "recovery_ready": not issues,
    }


def list_backups(store: Any, *, retention_days: int = 30, keep_latest: int = 5) -> dict[str, Any]:
    root = backup_root(store)
    entries = []
    now = dt.datetime.now(dt.UTC)
    for p in sorted(root.iterdir()) if root.exists() else []:
        if not p.is_dir():
            continue
        manifest_p = p / "manifest.json"
        manifest = {}
        if manifest_p.exists():
            with contextlib.suppress(Exception):
                manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
        size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        age_days = (now - dt.datetime.fromtimestamp(p.stat().st_mtime, tz=dt.UTC)).total_seconds() / 86400.0
        files_field = manifest.get("files")
        n_files = len(files_field) if isinstance(files_field, (list, dict)) else 0
        is_v1 = manifest.get("schema") == BACKUP_SCHEMA
        created_raw = manifest.get("created_at")
        created_norm = None
        if isinstance(created_raw, str):
            try:
                created_norm = iso_ts(dt.datetime.strptime(created_raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.UTC))
            except ValueError:
                try:
                    created_norm = iso_ts(dt.datetime.fromisoformat(created_raw.replace("Z", "+00:00")))
                except ValueError:
                    created_norm = created_raw
        entries.append({
            "backup_id": p.name,
            "path": str(p),
            "created_at": created_norm or iso_ts(dt.datetime.fromtimestamp(p.stat().st_mtime, tz=dt.UTC)),
            "label": manifest.get("label"),
            "data_version": manifest.get("data_version"),
            "code_version": manifest.get("code_version"),
            "bytes": size,
            "age_days": round(age_days, 2),
            "has_manifest": manifest_p.exists(),
            "manifest_schema": manifest.get("schema"),
            "format": "quantlab.backup_manifest.v1" if is_v1 else ("legacy_simplified" if manifest_p.exists() else "missing_manifest"),
            "valid_7_1_format": is_v1,
            "n_files": n_files,
            "integrity_check": manifest.get("integrity_check"),
        })
    entries.sort(key=lambda e: e["created_at"], reverse=True)
    total = sum(e["bytes"] for e in entries)
    prune_candidates = [e["backup_id"] for i, e in enumerate(entries) if i >= keep_latest and e["age_days"] > retention_days]
    disk_probe = root if root.exists() else (Path(store.settings.artifacts_dir) if Path(store.settings.artifacts_dir).exists() else Path.cwd())
    disk_free = shutil.disk_usage(str(disk_probe)).free
    return {
        "schema": "quantlab.backup_list.v1",
        "backup_root": str(root),
        "n_backups": len(entries),
        "backups": entries,
        "retention": {
            "policy_days": retention_days, "keep_latest": keep_latest,
            "prune_candidates_report_only": prune_candidates,
            "auto_delete_performed": False,
            "note": "historical backups are never deleted by this tool; prune_candidates is a report only",
        },
        "space": {"total_backup_bytes": total, "disk_free_bytes": disk_free, "backup_root_bytes": total},
    }


def restore_dry_run(store: Any, backup_dir: Path | str) -> dict[str, Any]:
    bdir = Path(backup_dir)
    ver = verify_backup(bdir)
    manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8")) if (bdir / "manifest.json").exists() else {}
    arts = Path(store.settings.artifacts_dir)
    plan = []
    mapping = {"forward.sqlite": arts / "forward" / "forward.sqlite", "paper.sqlite": arts / "paper" / "paper.sqlite", "publisher.sqlite": arts / "predictions" / "publisher.sqlite"}
    for src_name, dst in mapping.items():
        src = bdir / src_name
        plan.append({"action": "restore" if src.exists() else "skip_missing", "source": str(src), "target": str(dst), "target_exists": dst.exists(), "source_sha256": sha256_file(src) if src.exists() else None, "source_bytes": src.stat().st_size if src.exists() else None})
    return {
        "schema": "quantlab.backup_restore_plan.v1",
        "dry_run": True,
        "backup_id": manifest.get("backup_id"),
        "backup_dir": str(bdir),
        "verification": ver,
        "plan": plan,
        "estimated_bytes": sum(x["source_bytes"] or 0 for x in plan),
        "note": "dry-run only: no files were modified; use an isolated target directory for restore drills",
        "system_modified": False,
    }


def restore_to_isolated(backup_dir: Path | str, target_root: Path | str, *, production_artifacts_dir: Path | str | None = None) -> dict[str, Any]:
    """Restore a backup into an isolated directory tree (never production) and run a comparison drill."""
    bdir = Path(backup_dir)
    troot = Path(target_root)
    prod_candidate = Path(production_artifacts_dir) if production_artifacts_dir is not None else (Path.home() / "quantlab" / "artifacts")
    if prod_candidate.exists() or production_artifacts_dir is not None:
        prod = prod_candidate.resolve()
        if prod == troot.resolve() or prod in troot.resolve().parents:
            raise ValueError("refusing to restore into the production artifacts directory; use an isolated target")
    ver = verify_backup(bdir)
    if not ver["ok"]:
        raise RuntimeError(f"backup verification failed; refusing restore: {ver['issues']}")
    manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
    troot.mkdir(parents=True, exist_ok=True)
    restored = []
    for name, rel in (("forward.sqlite", "forward/forward.sqlite"), ("paper.sqlite", "paper/paper.sqlite"), ("publisher.sqlite", "predictions/publisher.sqlite")):
        src = bdir / name
        if src.exists():
            dst = troot / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            restored.append({"source": name, "target": str(dst), "sha256": sha256_file(dst)})
    restored_payload_map: dict[str, str] = {}
    if (bdir / "forward_payloads").exists():
        dst_dir = troot / "forward" / "restored_payloads"
        dst_dir.mkdir(parents=True, exist_ok=True)
        for f in (bdir / "forward_payloads").iterdir():
            if f.is_file():
                shutil.copy2(f, dst_dir / f.name)
                restored_payload_map[f.name] = str(dst_dir / f.name)
        restored.append({"target": str(dst_dir), "n_files": len(list(dst_dir.iterdir()))})
    # rewrite restored forward DB payload/confirmation paths to the restored files (isolated copy only)
    frest = troot / "forward" / "forward.sqlite"
    if frest.exists() and restored_payload_map:
        by_name = {p["original_name"]: restored_payload_map.get(Path(p["backup_path"]).name) for p in manifest.get("forward_payload_manifest", [])}
        con = sqlite3.connect(str(frest))
        try:
            for oid, ppath in con.execute("SELECT observation_id, payload_path FROM observations").fetchall():
                newp = by_name.get(Path(str(ppath)).name) or restored_payload_map.get(Path(str(ppath)).name)
                if newp:
                    con.execute("UPDATE observations SET payload_path=? WHERE observation_id=?", (newp, oid))
            try:
                for oid, cpath in con.execute("SELECT observation_id, confirmation_path FROM publication_confirmations").fetchall():
                    if cpath:
                        newp = by_name.get(Path(str(cpath)).name) or restored_payload_map.get(Path(str(cpath)).name)
                        if newp:
                            con.execute("UPDATE publication_confirmations SET confirmation_path=? WHERE observation_id=?", (newp, oid))
            except sqlite3.OperationalError:
                pass
            con.commit()
        finally:
            con.close()
    drill = restore_drill(backup_dir=bdir, restored_root=troot)
    return {"schema": "quantlab.backup_restore_result.v1", "target_root": str(troot), "restored": restored, "drill": drill, "production_untouched": True}


def _paper_fingerprint(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"present": False}
    con = _ro_connect(path)
    con.row_factory = sqlite3.Row
    try:
        out: dict[str, Any] = {"present": True}
        out["accounts"] = [dict(r) for r in con.execute("SELECT account_id, status, available_cash, frozen_cash, unsettled_cash, total_equity, nav FROM accounts ORDER BY account_id").fetchall()]
        out["positions"] = [dict(r) for r in con.execute("SELECT account_id, symbol, total_quantity, available_quantity, market_value FROM positions ORDER BY account_id, symbol").fetchall()]
        out["orders"] = con.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        out["trades"] = con.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        out["ledger"] = con.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]
        out["nav_rows"] = con.execute("SELECT COUNT(*) FROM nav_history").fetchone()[0]
        out["daily_runs"] = [dict(r) for r in con.execute("SELECT run_id, run_date, status FROM daily_runs ORDER BY run_id").fetchall()]
        out["accounts_hash"] = hashlib.sha256(json.dumps(out["accounts"], sort_keys=True, default=str).encode()).hexdigest()
        out["positions_hash"] = hashlib.sha256(json.dumps(out["positions"], sort_keys=True, default=str).encode()).hexdigest()
        out["nav_hash"] = hashlib.sha256(json.dumps([dict(r) for r in con.execute("SELECT account_id, trading_date, nav, total_equity FROM nav_history ORDER BY account_id, trading_date").fetchall()], sort_keys=True, default=str).encode()).hexdigest()
        return out
    finally:
        con.close()


def _forward_fingerprint(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"present": False}
    con = _ro_connect(path)
    con.row_factory = sqlite3.Row
    try:
        obs = [dict(r) for r in con.execute("SELECT observation_id, strategy_id, target_execution_date, provenance, immutable_prediction_hash FROM observations ORDER BY observation_id").fetchall()]
        n_eval = con.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0] if con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='evaluations'").fetchone()[0] else 0
        return {
            "present": True, "n_observations": len(obs),
            "observations_hash": hashlib.sha256(json.dumps(obs, sort_keys=True, default=str).encode()).hexdigest(),
            "prediction_hashes": {o["observation_id"]: o["immutable_prediction_hash"] for o in obs},
            "n_evaluations": int(n_eval),
        }
    finally:
        con.close()


def restore_drill(*, backup_dir: Path | str, restored_root: Path | str) -> dict[str, Any]:
    """Compare source backup snapshot content against isolated restored files."""
    bdir = Path(backup_dir)
    troot = Path(restored_root)
    src_paper = _paper_fingerprint(bdir / "paper.sqlite")
    dst_paper = _paper_fingerprint(troot / "paper" / "paper.sqlite")
    src_forward = _forward_fingerprint(bdir / "forward.sqlite")
    dst_forward = _forward_fingerprint(troot / "forward" / "forward.sqlite")
    payload_checks: list[dict[str, Any]] = []
    payload_ok = True
    try:
        manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
        restored_dir = troot / "forward" / "restored_payloads"
        for pm in manifest.get("forward_payload_manifest", []):
            p = restored_dir / Path(pm["backup_path"]).name
            ok = p.exists() and sha256_file(p) == pm.get("sha256") and p.stat().st_size == pm.get("bytes")
            payload_checks.append({"original_name": pm.get("original_name"), "restored": str(p), "ok": bool(ok), "expected_sha256": pm.get("sha256")})
            payload_ok = payload_ok and ok
    except Exception:  # noqa: BLE001
        payload_ok = False
    comparisons = {
        "forward_payload_files": payload_ok,
        "paper_accounts": src_paper.get("accounts_hash") == dst_paper.get("accounts_hash"),
        "paper_cash_positions": src_paper.get("positions_hash") == dst_paper.get("positions_hash"),
        "paper_orders": src_paper.get("orders") == dst_paper.get("orders"),
        "paper_trades": src_paper.get("trades") == dst_paper.get("trades"),
        "paper_nav": src_paper.get("nav_hash") == dst_paper.get("nav_hash"),
        "paper_ledger": src_paper.get("ledger") == dst_paper.get("ledger"),
        "daily_run_status": src_paper.get("daily_runs") == dst_paper.get("daily_runs"),
        "forward_prediction_count": src_forward.get("n_observations") == dst_forward.get("n_observations"),
        "forward_prediction_hash": src_forward.get("observations_hash") == dst_forward.get("observations_hash"),
        "forward_evaluations": src_forward.get("n_evaluations") == dst_forward.get("n_evaluations"),
    }
    return {
        "schema": "quantlab.backup_restore_drill.v1",
        "ok": all(comparisons.values()),
        "comparisons": comparisons,
        "paper_source": {k: v for k, v in src_paper.items() if k.endswith("_hash") or k in ("orders", "trades", "ledger", "nav_rows", "present")},
        "paper_restored": {k: v for k, v in dst_paper.items() if k.endswith("_hash") or k in ("orders", "trades", "ledger", "nav_rows", "present")},
        "forward_source": {k: v for k, v in src_forward.items() if k in ("n_observations", "observations_hash", "n_evaluations", "present")},
        "forward_restored": {k: v for k, v in dst_forward.items() if k in ("n_observations", "observations_hash", "n_evaluations", "present")},
        "forward_payload_checks": payload_checks,
        "daily_run_status_source": src_paper.get("daily_runs"),
        "daily_run_status_restored": dst_paper.get("daily_runs"),
        "note": "comparison drill on isolated restored copies; production untouched",
    }


def backup_status(store: Any) -> dict[str, Any]:
    listing = list_backups(store)
    latest = listing["backups"][0] if listing["backups"] else None
    root = backup_root(store)
    pre = sorted(root.glob("phase7_1_pre_*")) if root.exists() else []
    latest_ver = verify_backup(latest["path"]) if latest else None
    return {
        "schema": "quantlab.backup_status.v1",
        "backup_root": str(root),
        "n_backups": listing["n_backups"],
        "latest_backup": latest,
        "latest_verification": latest_ver,
        "valid_phase7_1_backup": bool(latest and latest_ver and latest_ver.get("ok") and latest_ver.get("valid_phase7_1_backup", not latest_ver.get("legacy_format", False))),
        "pre_phase7_1_backups_present": [p.name for p in pre],
        "space": listing["space"],
        "retention": listing["retention"],
    }


__all__ = [
    "BACKUP_SCHEMA", "backup_root", "create_backup", "verify_backup", "list_backups",
    "restore_dry_run", "restore_to_isolated", "restore_drill", "backup_status",
]
