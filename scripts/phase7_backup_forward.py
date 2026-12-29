"""Phase 7.0 Step 1: read-only audit + consistent backup of existing forward records.

Never mutates the production forward ledger. Uses the SQLite online backup API
for the database and byte copies for immutable payload files; records SHA-256
hashes of every file and observation content hash; verifies the backup DB is
readable and matches table row counts / hashes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_args() -> Path:
    import os
    return Path(os.environ.get("QUANTLAB_ARTIFACTS_DIR", "artifacts")) / "forward"


def main() -> int:
    forward_root = _parse_args()
    if not (forward_root / "forward.sqlite").exists():
        print(f"forward ledger not found at {forward_root}", file=sys.stderr)
        return 2
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    backup_root = forward_root / "backups" / f"pre_phase7_{stamp}"
    backup_root.mkdir(parents=True, exist_ok=False)
    # 1. SQLite backup API (consistent snapshot even with concurrent readers)
    src = sqlite3.connect(f"file:{forward_root / 'forward.sqlite'}?mode=ro", uri=True)
    dst = sqlite3.connect(str(backup_root / "forward.sqlite"))
    with dst:
        src.backup(dst)
    tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    counts = {}
    for t in tables:
        counts[t] = int(src.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
    observations = [dict(zip(["observation_id", "strategy_id", "strategy_version", "signal_date", "target_execution_date", "provenance", "lifecycle_status", "immutable_prediction_hash"], r, strict=False))
                    for r in src.execute("SELECT observation_id, strategy_id, strategy_version, signal_date, target_execution_date, provenance, lifecycle_status, immutable_prediction_hash FROM observations ORDER BY observation_id")]
    evaluations = [dict(zip(["evaluation_id", "observation_id", "status", "realized_return", "evaluated_at"], r, strict=False))
                   for r in src.execute("SELECT evaluation_id, observation_id, status, realized_return, evaluated_at FROM evaluations ORDER BY evaluation_id")]
    src.close()
    # 2. Copy immutable files (strategies, predictions, evaluations, manifest, reports)
    file_hashes = {}
    for sub in ("strategies", "predictions", "evaluations", "reports"):
        src_dir = forward_root / sub
        if not src_dir.exists():
            continue
        for p in sorted(src_dir.rglob("*")):
            if p.is_file():
                rel = p.relative_to(forward_root)
                dstp = backup_root / rel
                dstp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dstp)
                file_hashes[str(rel)] = sha256_file(p)
    manifest = forward_root / "manifest.json"
    if manifest.exists():
        shutil.copy2(manifest, backup_root / "manifest.json")
        file_hashes["manifest.json"] = sha256_file(manifest)
    # 3. Verify backup readable and identical row counts + observation hashes
    check = sqlite3.connect(str(backup_root / "forward.sqlite"))
    check_counts = {t: int(check.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]) for t in tables}
    backup_obs = [dict(zip(["observation_id", "immutable_prediction_hash"], r, strict=False))
                  for r in check.execute("SELECT observation_id, immutable_prediction_hash FROM observations ORDER BY observation_id")]
    check.close()
    obs_identical = all(a["observation_id"] == b["observation_id"] and a["immutable_prediction_hash"] == b["immutable_prediction_hash"] for a, b in zip(observations, backup_obs, strict=True)) and len(observations) == len(backup_obs)
    file_verify = all(sha256_file(backup_root / rel) == h for rel, h in file_hashes.items())
    report = {
        "schema": "quantlab.phase7_forward_backup_audit.v1",
        "created_at": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
        "source_root": str(forward_root),
        "backup_root": str(backup_root),
        "source_db_sha256": sha256_file(forward_root / "forward.sqlite"),
        "backup_db_sha256": sha256_file(backup_root / "forward.sqlite"),
        "table_counts": counts,
        "backup_table_counts": check_counts,
        "row_counts_match": counts == check_counts,
        "observations_identical": obs_identical,
        "n_files_hashed": len(file_hashes),
        "files_verified": file_verify,
        "file_hashes": file_hashes,
        "observations": observations,
        "evaluations": evaluations,
        "n_observations": len(observations),
        "n_true_prospective": sum(1 for o in observations if o["provenance"] == "TRUE_PROSPECTIVE"),
        "n_evaluated": sum(1 for e in evaluations if e["status"] == "EVALUATED"),
        "note": "Read-only pre-change snapshot. Original files untouched. Production ledger is read-only for Phase 7.",
    }
    report_path = backup_root / "audit_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    # Also copy report to stable latest location (does not touch originals)
    (forward_root / "backups" / "LATEST_PRE_PHASE7.txt").write_text(str(report_path) + "\n", encoding="utf-8")
    print(json.dumps({"backup_root": str(backup_root), "audit_report": str(report_path), "table_counts": counts,
                      "row_counts_match": counts == check_counts, "observations_identical": obs_identical,
                      "files_verified": file_verify, "n_true_prospective": report["n_true_prospective"]}, indent=2))
    return 0 if (counts == check_counts and obs_identical and file_verify) else 1


if __name__ == "__main__":
    raise SystemExit(main())
