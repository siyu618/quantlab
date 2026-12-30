"""Phase 7.1 backup & recovery tests: snapshot, manifest, corruption detection, isolated restore drill (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from quantlab.operations.automation import run_daily_automation
from quantlab.operations.backup import (
    backup_status,
    create_backup,
    list_backups,
    restore_drill,
    restore_dry_run,
    restore_to_isolated,
    verify_backup,
)
from quantlab.paper.util import CST
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _build_env(tmp_path: Path):
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target, paper_path=tmp_path / "art" / "paper" / "paper.sqlite")
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[299], target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    now = dt.datetime.combine(target, dt.time(16, 30), tzinfo=CST)
    res = run_daily_automation(store, run_date=target, mode="forward", paper_store=ps, auto_update=False, compute_signals=False, now_fn=lambda: now, allow_before_close=False, post_run=True)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    # minimal forward ledger + payload file for prediction-count/hash drill
    fdir = tmp_path / "art" / "forward"
    fdir.mkdir(parents=True, exist_ok=True)
    payload = fdir / "obs_payload.json"
    payload.write_text(json.dumps({"schema": "quantlab.forward_observation.v3", "observation_id": "obs_test_001", "immutable_prediction_hash": "abc123"}))
    con = sqlite3.connect(str(fdir / "forward.sqlite"))
    con.executescript(
        """
        CREATE TABLE observations (observation_id TEXT PRIMARY KEY, strategy_id TEXT, target_execution_date TEXT, provenance TEXT, immutable_prediction_hash TEXT, payload_path TEXT);
        CREATE TABLE evaluations (evaluation_id TEXT PRIMARY KEY);
        CREATE TABLE strategies (strategy_id TEXT);
        CREATE TABLE publication_confirmations (observation_id TEXT PRIMARY KEY, confirmation_path TEXT);
        """
    )
    con.execute("INSERT INTO observations VALUES (?,?,?,?,?,?)", ("obs_test_001", "low_amount_top30", target.isoformat(), "TRUE_PROSPECTIVE", "abc123", str(payload)))
    con.execute("INSERT INTO evaluations VALUES ('ev1')")
    con.commit()
    con.close()
    return store, ps, target


def test_backup_create_verify_list_status_and_restore_dry_run(tmp_path: Path) -> None:
    store, ps, target = _build_env(tmp_path)
    paper_hash_before = hashlib.sha256(ps.path.read_bytes()).hexdigest()
    created = create_backup(store, label="unit")
    assert created["status"] == "CREATED" and created["verification"]["ok"] is True
    bdir = Path(created["path"])
    manifest = json.loads((bdir / "manifest.json").read_text())
    assert manifest["schema"] == "quantlab.backup_manifest.v1"
    assert manifest["backup_id"] == created["backup_id"] and manifest["created_at"]
    assert manifest["data_version"] and manifest["code_version"]["code_version"]
    assert manifest["integrity_check"] is True
    names = {f["path"] for f in manifest["files"]}
    assert "paper.sqlite" in names and "forward.sqlite" in names
    assert manifest["forward_payload_count"] == 1
    for fe in manifest["files"]:
        p = bdir / fe["path"]
        assert p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == fe["sha256"]
    assert manifest["databases"]["paper"]["table_counts"]["accounts"] == 9
    assert manifest["databases"]["paper"]["table_counts"]["trades"] > 0
    assert manifest["databases"]["forward"]["table_counts"]["observations"] == 1
    ver = verify_backup(bdir)
    assert ver["ok"] is True and ver["recovery_ready"] is True and ver["issues"] == []
    # never mutates source
    assert hashlib.sha256(ps.path.read_bytes()).hexdigest() == paper_hash_before
    # list + space + retention report-only
    listing = list_backups(store)
    assert listing["n_backups"] == 1 and listing["backups"][0]["backup_id"] == created["backup_id"]
    assert listing["space"]["total_backup_bytes"] > 0 and listing["space"]["disk_free_bytes"] > 0
    assert listing["retention"]["auto_delete_performed"] is False
    st = backup_status(store)
    assert st["n_backups"] == 1 and st["latest_verification"]["ok"] is True
    # restore dry-run plan only; production untouched
    plan = restore_dry_run(store, bdir)
    assert plan["dry_run"] is True and plan["system_modified"] is False
    assert plan["verification"]["ok"] is True and len(plan["plan"]) == 3
    assert hashlib.sha256(ps.path.read_bytes()).hexdigest() == paper_hash_before
    # second backup never deletes the first
    created2 = create_backup(store, label="second")
    assert created2["backup_id"] != created["backup_id"]
    assert (bdir / "manifest.json").exists() and Path(created2["path"]).exists()
    assert list_backups(store)["n_backups"] == 2


def test_backup_isolated_restore_drill_comparisons(tmp_path: Path) -> None:
    store, ps, target = _build_env(tmp_path)
    created = create_backup(store, label="drill")
    bdir = Path(created["path"])
    isolated = tmp_path / "isolated_restore"
    res = restore_to_isolated(bdir, isolated, production_artifacts_dir=store.settings.artifacts_dir)
    drill = res["drill"]
    assert drill["ok"] is True, drill["comparisons"]
    assert all(drill["comparisons"].values()), drill["comparisons"]
    assert drill["paper_source"]["orders"] == drill["paper_restored"]["orders"] > 0
    assert drill["forward_source"]["n_observations"] == drill["forward_restored"]["n_observations"] == 1
    assert drill["daily_run_status_source"] == drill["daily_run_status_restored"]
    assert res["production_untouched"] is True
    assert (isolated / "paper" / "paper.sqlite").exists() and (isolated / "forward" / "forward.sqlite").exists()
    assert drill["comparisons"]["forward_payload_files"] is True
    # restored DB payload_path was rewritten to the isolated restored payload file
    con = sqlite3.connect(str(isolated / "forward" / "forward.sqlite"))
    restored_path = con.execute("SELECT payload_path FROM observations WHERE observation_id='obs_test_001'").fetchone()[0]
    con.close()
    assert Path(restored_path).exists() and str(isolated) in restored_path
    # direct drill against isolated path matches
    again = restore_drill(backup_dir=bdir, restored_root=isolated)
    assert again["ok"] is True
    # tampering with a restored payload file is detected by the drill
    Path(restored_path).write_text("tampered")
    tampered = restore_drill(backup_dir=bdir, restored_root=isolated)
    assert tampered["comparisons"]["forward_payload_files"] is False and tampered["ok"] is False
    # refusing to restore into production artifacts dir
    with pytest.raises(ValueError):
        restore_to_isolated(bdir, store.settings.artifacts_dir, production_artifacts_dir=store.settings.artifacts_dir)


def test_backup_corruption_detection_and_recovery_refusal(tmp_path: Path) -> None:
    store, ps, target = _build_env(tmp_path)
    created = create_backup(store, label="corrupt")
    bdir = Path(created["path"])
    # tamper with file bytes -> hash mismatch detected
    bad = tmp_path / "bad_backup"
    shutil.copytree(bdir, bad)
    with (bad / "paper.sqlite").open("r+b") as fh:
        fh.seek(100)
        fh.write(b"\x00\xffCORRUPTED-BYTES")
    ver = verify_backup(bad)
    assert ver["ok"] is False and ver["recovery_ready"] is False
    assert any("hash/size mismatch" in i or "integrity" in i for i in ver["issues"])
    with pytest.raises(RuntimeError):
        restore_to_isolated(bad, tmp_path / "isolated_bad")
    # tampered manifest hash
    bad2 = tmp_path / "bad_manifest"
    shutil.copytree(bdir, bad2)
    mf = json.loads((bad2 / "manifest.json").read_text())
    mf["files"][0]["sha256"] = "0" * 64
    (bad2 / "manifest.json").write_text(json.dumps(mf))
    ver2 = verify_backup(bad2)
    assert ver2["ok"] is False and any("hash/size mismatch" in i for i in ver2["issues"])
    # missing payload file
    bad3 = tmp_path / "bad_missing"
    shutil.copytree(bdir, bad3)
    payload = next((bad3 / "forward_payloads").iterdir())
    payload.unlink()
    ver3 = verify_backup(bad3)
    assert ver3["ok"] is False and any("missing file" in i for i in ver3["issues"])
    # invalid sqlite corruption: replace snapshot with garbage
    bad4 = tmp_path / "bad_sqlite"
    shutil.copytree(bdir, bad4)
    (bad4 / "paper.sqlite").write_bytes(b"not a sqlite database at all" * 10)
    ver4 = verify_backup(bad4)
    assert ver4["ok"] is False
    # missing manifest
    bad5 = tmp_path / "bad_no_manifest"
    bad5.mkdir()
    ver5 = verify_backup(bad5)
    assert ver5["ok"] is False and "manifest.json missing" in ver5["issues"][0]


def test_backup_cli_commands(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    store, ps, target = _build_env(tmp_path)
    args = ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir)]
    runner = CliRunner()
    rc = runner.invoke(app, [*args, "backup", "create", "--label", "cli", "--json"])
    assert rc.exit_code == 0, rc.output
    created = json.loads(rc.output)
    assert created["status"] == "CREATED" and created["verification"]["ok"] is True
    bid = created["backup_id"]
    rl = runner.invoke(app, [*args, "backup", "list", "--json"])
    assert rl.exit_code == 0 and json.loads(rl.output)["n_backups"] == 1
    rv = runner.invoke(app, [*args, "backup", "verify", "--backup-id", bid, "--json"])
    assert rv.exit_code == 0, rv.output
    assert json.loads(rv.output)["ok"] is True
    rs = runner.invoke(app, [*args, "backup", "status", "--json"])
    assert rs.exit_code == 0 and json.loads(rs.output)["n_backups"] == 1
    rr = runner.invoke(app, [*args, "backup", "restore", "--backup-id", bid, "--json"])
    assert rr.exit_code == 0, rr.output
    plan = json.loads(rr.output)
    assert plan["dry_run"] is True and plan["system_modified"] is False and plan["verification"]["ok"] is True
    isolated = tmp_path / "cli_isolated"
    ra = runner.invoke(app, [*args, "backup", "restore", "--backup-id", bid, "--apply", "--to", str(isolated), "--json"])
    assert ra.exit_code == 0, ra.output
    assert json.loads(ra.output)["drill"]["ok"] is True
    assert (isolated / "paper" / "paper.sqlite").exists()


def test_legacy_simplified_backup_manifest_handled_honestly(tmp_path: Path) -> None:
    store, ps, target = _build_env(tmp_path)
    root = store.settings.artifacts_dir / "backups"
    legacy = root / "phase7_1_pre_20261229T232731Z"
    legacy.mkdir(parents=True)
    shutil.copy2(ps.path, legacy / "paper.sqlite")
    fwd = tmp_path / "art" / "forward" / "forward.sqlite"
    shutil.copy2(fwd, legacy / "forward.sqlite")
    import hashlib

    def _sha(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    legacy_manifest = {
        "created_at": "20261229T232731Z",
        "files": {
            "forward": {"source": "artifacts/forward/forward.sqlite", "backup": f"artifacts/backups/{legacy.name}/forward.sqlite", "bytes": (legacy / "forward.sqlite").stat().st_size, "sha256": _sha(legacy / "forward.sqlite"), "integrity_check": "ok"},
            "paper": {"source": "artifacts/paper/paper.sqlite", "backup": f"artifacts/backups/{legacy.name}/paper.sqlite", "bytes": (legacy / "paper.sqlite").stat().st_size, "sha256": _sha(legacy / "paper.sqlite"), "integrity_check": "ok"},
        },
    }
    (legacy / "manifest.json").write_text(json.dumps(legacy_manifest))
    ver = verify_backup(legacy)
    assert ver["ok"] is False and ver["legacy_format"] is True and ver["valid_phase7_1_backup"] is False and ver["recovery_ready"] is False
    assert any("legacy/simplified manifest format" in i for i in ver["issues"])
    # file hashes/integrity are still checked where possible
    assert any(c.get("file") == "paper" and c.get("ok") is True for c in ver["checks"])
    listing = list_backups(store)
    entry = next(e for e in listing["backups"] if e["backup_id"] == legacy.name)
    assert entry["format"] == "legacy_simplified" and entry["valid_7_1_format"] is False
    st = backup_status(store)
    assert st["n_backups"] == 1 and st["valid_phase7_1_backup"] is False
    assert st["latest_verification"]["ok"] is False and st["latest_verification"]["legacy_format"] is True
    # corrupt legacy file is detected but never crashes
    (legacy / "paper.sqlite").write_text("corrupt")
    ver_bad = verify_backup(legacy)
    assert ver_bad["ok"] is False and any("sha256" in i or "integrity" in i for i in ver_bad["issues"])
    # restore refuses legacy/unverified backup
    with pytest.raises(RuntimeError):
        restore_to_isolated(legacy, tmp_path / "legacy_isolated")
    # creating a real 7.1 backup alongside never deletes the legacy backup
    created = create_backup(store, label="v71")
    assert created["verification"]["ok"] is True and (legacy / "manifest.json").exists()
    st2 = backup_status(store)
    assert st2["n_backups"] == 2 and st2["valid_phase7_1_backup"] is True
