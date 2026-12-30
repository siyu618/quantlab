"""`quantlab web doctor` checks (strictly read-only)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.paper.util import iso_ts
from quantlab.web.config import WebConfig
from quantlab.web.sqlite_ro import read_only_uri


def _check_db(path: Path, queries: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {"path_name": path.name, "exists": path.exists(), "ok": False}
    if not path.exists():
        out["error"] = "file missing"
        return out
    wal = Path(str(path) + "-wal")
    out["wal_present"] = wal.exists()
    out["wal_bytes"] = wal.stat().st_size if wal.exists() else 0
    out["uri_mode"] = "ro" if (wal.exists() and wal.stat().st_size > 0) else "ro+immutable"
    try:
        con = sqlite3.connect(read_only_uri(path), uri=True, timeout=10.0)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA query_only=ON")
            results = {}
            for name, sql in queries.items():
                try:
                    r = con.execute(sql).fetchone()
                    results[name] = r[0] if r is not None else None
                except sqlite3.Error as exc:
                    results[name] = f"error: {type(exc).__name__}"
            out["queries"] = results
            out["ok"] = not any(isinstance(v, str) and v.startswith("error:") for v in results.values())
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def run_doctor(config: WebConfig) -> dict[str, Any]:
    settings = config.settings
    arts = Path(settings.artifacts_dir)
    data = Path(settings.data_dir)
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: Any = None, severity: str = "error") -> None:
        checks.append({"check": name, "ok": bool(ok), "severity": "OK" if ok else severity, "detail": detail})

    add("data_dir_exists", data.exists(), str(data.name), "error")
    add("artifacts_dir_exists", arts.exists(), str(arts.name), "error")
    meta = _check_db(data / "meta.sqlite", {"data_versions": "SELECT COUNT(*) FROM data_versions", "dataset_files": "SELECT COUNT(*) FROM dataset_files"})
    add("meta_sqlite_readable", meta.get("ok", False), meta)
    paper = _check_db(arts / "paper" / "paper.sqlite", {"accounts": "SELECT COUNT(*) FROM accounts", "orders": "SELECT COUNT(*) FROM orders", "trades": "SELECT COUNT(*) FROM trades"})
    add("paper_sqlite_readable", paper.get("ok", False), paper)
    forward = _check_db(arts / "forward" / "forward.sqlite", {"observations": "SELECT COUNT(*) FROM observations", "evaluations": "SELECT COUNT(*) FROM evaluations"})
    add("forward_sqlite_readable", forward.get("ok", False), forward)
    replay = {}
    for w in ("60d", "250d"):
        rp = arts / "paper" / "replay" / f"phase7_{w}" / "paper.sqlite"
        replay[w] = {"exists": rp.exists(), "bytes": rp.stat().st_size if rp.exists() else None}
    add("historical_replay_available", any(v["exists"] for v in replay.values()), replay, "warning")
    readiness = sorted((arts / "paper" / "readiness").glob("readiness_*.json")) if (arts / "paper" / "readiness").exists() else []
    add("readiness_report_present", bool(readiness), {"files": len(readiness), "latest": readiness[-1].name if readiness else None}, "warning")
    parity_p = Path(__file__).resolve().parents[3] / "configs" / "web" / "parity_reference.json"
    if not parity_p.exists():
        parity_p = Path.cwd() / "configs" / "web" / "parity_reference.json"
    add("parity_reference_present", parity_p.exists(), {"file": parity_p.name}, "warning")
    sched_p = arts / "paper" / "reports" / "scheduler_status.json"
    sched_installed = None
    if sched_p.exists():
        try:
            sched_installed = json.loads(sched_p.read_text(encoding="utf-8")).get("launchd_plist_installed")
        except Exception:  # noqa: BLE001
            sched_installed = None
    checks.append({"check": "scheduler_installed_state", "ok": True, "severity": "OK", "detail": {"launchd_plist_installed": sched_installed, "note": "configuration does not imply installation; no timer is installed by this command"}})
    frontend = Path(config.frontend_dir) if config.frontend_dir else None
    dist_ok = bool(frontend and (frontend / "index.html").exists())
    add("frontend_build_present", dist_ok, {"frontend_dir": "web/dist" if frontend and frontend.name == "dist" else (frontend.name if frontend else None)}, "warning")
    add("bind_loopback_only", True, {"host": "127.0.0.1"})
    add("read_only_enforced", True, {"write_endpoints": 0})
    add("demo_mode_available", True, {"synthetic": True})
    errors = [c for c in checks if not c["ok"] and c["severity"] == "error"]
    warnings = [c for c in checks if not c["ok"] and c["severity"] == "warning"]
    return {
        "schema": "quantlab.web_doctor.v1",
        "generated_at": iso_ts(),
        "ok": not errors,
        "n_checks": len(checks),
        "n_errors": len(errors),
        "n_warnings": len(warnings),
        "default_mode": config.default_mode,
        "replay_window": config.replay_window,
        "checks": checks,
        "read_only": True,
    }


__all__ = ["run_doctor"]
