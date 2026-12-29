"""Phase 7.9 local scheduler helpers: launchd template, single-instance lock, heartbeat, doctor.

No system timer, cron entry or login item is installed unless the owner explicitly
authorizes it (``--apply`` plus ``QUANTLAB_ALLOW_TIMER_INSTALL=1``).  All dates
and scheduling checks use Asia/Shanghai (CST), never the OS timezone for trading
calendar decisions.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

from quantlab.paper.util import CST, atomic_write_text, iso_ts

DEFAULT_TIMES = ["16:30", "17:00", "17:30", "18:00", "19:00", "20:00"]
DEFAULT_LABEL = "com.quantlab.paper.daily"
DEFAULT_TIMEOUT_MINUTES = 30
DEFAULT_LOG_MAX_BYTES = 5 * 1024 * 1024


def load_scheduler_config(store: Any | None = None) -> dict[str, Any]:
    candidates = []
    if store is not None:
        candidates.append(Path(store.settings.artifacts_dir).parent / "configs" / "paper" / "scheduler.yaml")
    candidates.append(Path("configs/paper/scheduler.yaml"))
    for p in candidates:
        if p.exists():
            try:
                import yaml

                loaded = yaml.safe_load(p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
            except Exception:  # noqa: BLE001
                pass
    return {
        "label": DEFAULT_LABEL, "times": DEFAULT_TIMES, "timezone": "Asia/Shanghai",
        "max_retries_per_day": len(DEFAULT_TIMES), "timeout_minutes": DEFAULT_TIMEOUT_MINUTES,
        "log_max_bytes": DEFAULT_LOG_MAX_BYTES,
    }


def scheduler_dir(store: Any) -> Path:
    d = Path(store.settings.artifacts_dir) / "paper" / "scheduler"
    d.mkdir(parents=True, exist_ok=True)
    return d


def lock_path(store: Any) -> Path:
    return scheduler_dir(store) / "daily.lock"


def heartbeat_path(store: Any) -> Path:
    return scheduler_dir(store) / "heartbeat.json"


def log_path(store: Any) -> Path:
    return scheduler_dir(store) / "scheduler.log"


class SingleInstanceLock:
    """Advisory flock lock; duplicate launches exit gracefully without duplicate runs."""

    def __init__(self, path: Path, *, timeout_s: float = 0.0):
        self.path = path
        self.timeout_s = timeout_s
        self._fh: Any = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a+")
        deadline = dt.datetime.now().timestamp() + self.timeout_s
        while True:
            try:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fh.seek(0)
                self._fh.truncate()
                self._fh.write(json.dumps({"pid": os.getpid(), "acquired_at": iso_ts(), "host": socket.gethostname()}))
                self._fh.flush()
                return True
            except OSError:
                if dt.datetime.now().timestamp() >= deadline:
                    return False
                import time

                time.sleep(0.5)

    def release(self) -> None:
        if self._fh is not None:
            try:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            finally:
                self._fh.close()
                self._fh = None

    def __enter__(self) -> bool:
        return self.acquire()

    def __exit__(self, *args: Any) -> None:
        self.release()


def lock_status(store: Any) -> dict[str, Any]:
    p = lock_path(store)
    if not p.exists():
        return {"exists": False, "locked": False}
    try:
        with p.open("r") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            holder = p.read_text(encoding="utf-8").strip()
            return {"exists": True, "locked": False, "last_holder": holder}
    except OSError:
        return {"exists": True, "locked": True, "holder": p.read_text(encoding="utf-8").strip()}


def write_heartbeat(store: Any, *, run_id: str | None = None, status: str = "running", detail: dict[str, Any] | None = None) -> dict[str, Any]:
    hb = {
        "pid": os.getpid(), "host": socket.gethostname(),
        "time_utc": iso_ts(), "time_cst": dt.datetime.now(CST).isoformat(),
        "run_id": run_id, "status": status, "detail": detail or {},
    }
    atomic_write_text(heartbeat_path(store), json.dumps(hb, ensure_ascii=False, sort_keys=True) + "\n")
    return hb


def read_heartbeat(store: Any) -> dict[str, Any] | None:
    p = heartbeat_path(store)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def rotate_log_if_needed(path: Path, max_bytes: int = DEFAULT_LOG_MAX_BYTES) -> None:
    if path.exists() and path.stat().st_size > max_bytes:
        bak = path.with_suffix(path.suffix + ".1")
        if bak.exists():
            bak.unlink()
        path.rename(bak)


def append_log(store: Any, line: str, *, max_bytes: int = DEFAULT_LOG_MAX_BYTES) -> None:
    p = log_path(store)
    rotate_log_if_needed(p, max_bytes)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(f"{iso_ts()} {line}\n")


def read_log_tail(store: Any, *, lines: int = 100) -> list[str]:
    p = log_path(store)
    if not p.exists():
        return []
    return p.read_text(encoding="utf-8").splitlines()[-lines:]


def launchd_plist(store: Any, config: dict[str, Any] | None = None, *, workdir: str | None = None) -> dict[str, Any]:
    cfg = config or load_scheduler_config(store)
    label = cfg.get("label", DEFAULT_LABEL)
    times = cfg.get("times", DEFAULT_TIMES)
    intervals = []
    for t in times:
        try:
            hh, mm = str(t).split(":")
            intervals.append({"Hour": int(hh), "Minute": int(mm)})
        except Exception:  # noqa: BLE001
            continue
    wd = workdir or str(Path(__file__).resolve().parents[3])
    log_file = str(scheduler_dir(store) / "launchd.out.log")
    return {
        "Label": label,
        "ProgramArguments": [
            "/bin/zsh", "-lc",
            f"cd '{wd}' && QUANTLAB_DATA_DIR='{store.settings.data_dir}' QUANTLAB_ARTIFACTS_DIR='{store.settings.artifacts_dir}' uv run quantlab daily run --date auto --mode forward",
        ],
        "WorkingDirectory": wd,
        "StartCalendarInterval": intervals,
        "EnvironmentVariables": {"TZ": "Asia/Shanghai"},
        "StandardOutPath": log_file,
        "StandardErrorPath": log_file,
        "ProcessType": "Background",
        "RunAtLoad": False,
    }


def plist_xml(plist: dict[str, Any]) -> str:
    import plistlib

    return plistlib.dumps(plist).decode("utf-8")


def plist_install_path(label: str = DEFAULT_LABEL) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"


def install_scheduler(store: Any, *, dry_run: bool = True, apply: bool = False, label: str | None = None) -> dict[str, Any]:
    cfg = load_scheduler_config(store)
    label = label or cfg.get("label", DEFAULT_LABEL)
    plist = launchd_plist(store, cfg)
    plist["Label"] = label
    xml = plist_xml(plist)
    target = plist_install_path(label)
    allowed = os.environ.get("QUANTLAB_ALLOW_TIMER_INSTALL") == "1"
    if not apply or dry_run:
        return {
            "status": "DRY_RUN_NOT_INSTALLED",
            "label": label, "target_path": str(target), "plist_xml": xml,
            "times": cfg.get("times"), "timezone_warning": "launchd StartCalendarInterval uses the system local timezone; keep macOS timezone Asia/Shanghai (verified by scheduler doctor)",
            "instructions": [
                "Review the plist above; to install: run with --apply and QUANTLAB_ALLOW_TIMER_INSTALL=1",
                f"Then: launchctl bootstrap gui/{os.getuid()} {target}",
                "Owner authorization is required; this command never installs timers by default.",
            ],
            "system_modified": False,
        }
    if not allowed:
        return {"status": "REFUSED_NOT_AUTHORIZED", "reason": "set QUANTLAB_ALLOW_TIMER_INSTALL=1 only with explicit owner authorization", "system_modified": False}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(xml, encoding="utf-8")
    return {"status": "INSTALLED_FILE_ONLY", "target_path": str(target), "system_modified": True, "next": f"launchctl bootstrap gui/{os.getuid()} {target}"}


def uninstall_scheduler(store: Any, *, dry_run: bool = True, apply: bool = False, label: str | None = None) -> dict[str, Any]:
    cfg = load_scheduler_config(store)
    label = label or cfg.get("label", DEFAULT_LABEL)
    target = plist_install_path(label)
    allowed = os.environ.get("QUANTLAB_ALLOW_TIMER_INSTALL") == "1"
    if not apply or dry_run or not allowed:
        return {
            "status": "DRY_RUN_NOT_INSTALLED" if (dry_run or not apply) else "REFUSED_NOT_AUTHORIZED",
            "target_path": str(target), "exists": target.exists(),
            "instructions": [f"launchctl bootout gui/{os.getuid()} {target}", f"rm {target}"],
            "system_modified": False,
        }
    if target.exists():
        target.unlink()
        return {"status": "UNINSTALLED_FILE", "target_path": str(target), "system_modified": True}
    return {"status": "NOT_INSTALLED", "target_path": str(target), "system_modified": False}


def scheduler_status(store: Any, paper_store: Any | None = None) -> dict[str, Any]:
    cfg = load_scheduler_config(store)
    plist = plist_install_path(cfg.get("label", DEFAULT_LABEL))
    hb = read_heartbeat(store)
    runs = []
    if paper_store is not None:
        try:
            runs = paper_store.fetchall("SELECT * FROM daily_runs WHERE mode='FORWARD_PAPER' ORDER BY run_date DESC LIMIT 5")
        except Exception:  # noqa: BLE001
            runs = []
    return {
        "schema": "quantlab.paper_scheduler_status.v1",
        "time_utc": iso_ts(),
        "time_cst": dt.datetime.now(CST).isoformat(),
        "system_timezone": dt.datetime.now().astimezone().tzname(),
        "config": cfg,
        "lock": lock_status(store),
        "heartbeat": hb,
        "launchd_plist_installed": plist.exists(),
        "launchd_plist_path": str(plist),
        "recent_runs": runs,
        "next_retry_times_cst": cfg.get("times", DEFAULT_TIMES),
        "note": "no timer is installed unless owner authorized; scheduler status never modifies system config",
    }


def scheduler_doctor(store: Any, paper_store: Any | None = None) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    cfg = load_scheduler_config(store)

    def add(name: str, ok: bool, detail: Any = None, severity: str = "ERROR") -> None:
        checks.append({"check": name, "ok": bool(ok), "severity": "OK" if ok else severity, "detail": detail})

    # timezone
    local_tz = dt.datetime.now().astimezone().tzinfo
    offset = dt.datetime.now().astimezone().utcoffset()
    cst_offset = dt.datetime.now(CST).utcoffset()
    add("system_timezone_is_asia_shanghai", offset == cst_offset, {"system_offset": str(offset), "cst_offset": str(cst_offset), "local_tz": str(local_tz)}, severity="WARN")
    # writable dirs
    for name, p in (("data_dir", store.settings.data_dir), ("artifacts_dir", store.settings.artifacts_dir), ("scheduler_dir", scheduler_dir(store))):
        try:
            test = p / ".doctor_write_test"
            test.write_text("ok", encoding="utf-8")
            test.unlink()
            add(f"writable_{name}", True, str(p))
        except Exception as exc:  # noqa: BLE001
            add(f"writable_{name}", False, f"{type(exc).__name__}: {exc}")
    # lock / heartbeat
    ls = lock_status(store)
    add("single_instance_lock_available", not ls.get("locked"), ls, severity="WARN")
    hb = read_heartbeat(store)
    if hb:
        try:
            age = (dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(hb["time_utc"].replace("Z", "+00:00"))).total_seconds()
            add("heartbeat_recent_lt_2h", age < 7200, {"age_seconds": age, "status": hb.get("status")}, severity="WARN")
        except Exception:  # noqa: BLE001
            add("heartbeat_recent_lt_2h", False, hb, severity="WARN")
    else:
        add("heartbeat_exists", False, "no heartbeat yet (no scheduled run executed)", severity="INFO")
    # data freshness via paper store / files
    try:
        from quantlab.config import Settings  # noqa: F401
        from quantlab.storage.store import DataStore

        ds = DataStore(store.settings)
        latest = {}
        for dataset, col in (("stock_bars", "date"), ("index_bars", "date"), ("trade_calendar", "trade_date")):
            df = ds.read_dataset(dataset)
            m = df[col].max() if df.height and col in df.columns else None
            latest[dataset] = m.isoformat() if hasattr(m, "isoformat") else str(m)[:10]
        add("warehouse_datasets_present", all(latest.values()), latest)
        today_cst = dt.datetime.now(CST).date()
        expected = [d for d in ds.read_dataset("trade_calendar")["trade_date"].to_list() if isinstance(d, dt.date) and d < today_cst]
        exp_day = max(expected).isoformat() if expected else None
        add("warehouse_data_fresh", bool(exp_day and latest["stock_bars"] >= exp_day), {"latest": latest, "expected_latest_closed": exp_day}, severity="WARN")
    except Exception as exc:  # noqa: BLE001
        add("warehouse_data_fresh", False, f"{type(exc).__name__}: {exc}", severity="WARN")
    # sqlite lock / readability
    if paper_store is not None:
        try:
            paper_store.scalar("SELECT COUNT(*) FROM accounts")
            add("paper_db_readable", True, str(paper_store.path))
            runs = paper_store.fetchall("SELECT status FROM daily_runs ORDER BY started_at DESC LIMIT 1")
            add("recent_run_not_stuck_running", not (runs and runs[0]["status"] == "RUNNING" and not ls.get("locked")), runs, severity="WARN")
        except Exception as exc:  # noqa: BLE001
            add("paper_db_readable", False, f"{type(exc).__name__}: {exc}")
    # disk / python
    usage = shutil.disk_usage(str(Path(store.settings.artifacts_dir)))
    add("disk_free_gt_1gb", usage.free > 1024 ** 3, {"free_bytes": usage.free}, severity="WARN")
    add("python_version", sys.version_info >= (3, 11), platform.python_version())
    add("launchd_plist_installed", plist_install_path(cfg.get("label", DEFAULT_LABEL)).exists(), {"path": str(plist_install_path(cfg.get("label", DEFAULT_LABEL)))}, severity="INFO")
    ok = all(c["ok"] for c in checks if c["severity"] == "ERROR")
    return {
        "schema": "quantlab.paper_scheduler_doctor.v1",
        "ok": ok,
        "n_checks": len(checks), "n_failed": sum(1 for c in checks if not c["ok"]),
        "checks": checks, "time_utc": iso_ts(),
    }


def install_cron_example() -> str:
    return (
        "# Example cron (owner-installed only; crontab uses the system local timezone — set Asia/Shanghai)\n"
        "# 30 16-20 * * 1-5 cd '<repo>' && uv run quantlab daily run --date auto --mode forward >> artifacts/paper/scheduler/cron.log 2>&1\n"
    )


__all__ = [
    "SingleInstanceLock", "lock_path", "heartbeat_path", "log_path", "write_heartbeat", "read_heartbeat",
    "append_log", "read_log_tail", "launchd_plist", "plist_xml", "install_scheduler", "uninstall_scheduler",
    "scheduler_status", "scheduler_doctor", "load_scheduler_config", "install_cron_example",
    "subprocess",
]
