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
from zoneinfo import ZoneInfo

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
    """Pure path builder (read-only callers must not create directories)."""
    return Path(store.settings.artifacts_dir) / "paper" / "scheduler"


def ensure_scheduler_dir(store: Any) -> Path:
    d = scheduler_dir(store)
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
    heartbeat_path(store).parent.mkdir(parents=True, exist_ok=True)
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
    p.parent.mkdir(parents=True, exist_ok=True)
    rotate_log_if_needed(p, max_bytes)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(f"{iso_ts()} {line}\n")


def read_log_tail(store: Any, *, lines: int = 100) -> list[str]:
    p = log_path(store)
    if not p.exists():
        return []
    return p.read_text(encoding="utf-8").splitlines()[-lines:]


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _resolve_host_timezone(host_tz_name: str | None = None) -> tuple[Any, str, str, bool]:
    """Resolve the DST-aware host timezone: explicit name, TZ env, /etc/localtime ZoneInfo, or fixed fallback."""
    if host_tz_name:
        return ZoneInfo(host_tz_name), host_tz_name, "explicit", True
    env_tz = os.environ.get("TZ")
    if env_tz:
        try:
            return ZoneInfo(env_tz), env_tz, "env.TZ", True
        except Exception:  # noqa: BLE001
            pass
    try:
        link = os.path.realpath("/etc/localtime")
        marker = "zoneinfo/"
        if marker in link:
            name = link.split(marker, 1)[1]
            return ZoneInfo(name), name, "/etc/localtime", True
    except Exception:  # noqa: BLE001
        pass
    fallback = dt.datetime.now().astimezone().tzinfo
    return fallback, str(fallback), "fixed_offset_fallback", False


def shanghai_times_to_local(times: list[str], host_tz_name: str | None = None, *, ref_date: dt.date | None = None) -> dict[str, Any]:
    """Explicit conversion from Asia/Shanghai trigger times to the host local timezone used by launchd."""
    host_tz, host_tz_label, host_tz_source, dst_checked = _resolve_host_timezone(host_tz_name)
    ref = ref_date or dt.date(2026, 1, 15)
    local: list[tuple[int, int]] = []
    for t in times:
        try:
            hh, mm = str(t).split(":")
            src = dt.datetime.combine(ref, dt.time(int(hh), int(mm)), tzinfo=SHANGHAI_TZ)
            loc = src.astimezone(host_tz)
            local.append((loc.hour, loc.minute))
        except Exception:  # noqa: BLE001
            continue
    uniq = sorted(set(local))
    if uniq and host_tz is not None and dst_checked:
        w = dt.datetime.combine(ref, dt.time(uniq[0][0], uniq[0][1]), tzinfo=host_tz)
        w2 = dt.datetime.combine(ref + dt.timedelta(days=180), dt.time(uniq[0][0], uniq[0][1]), tzinfo=host_tz)
        dst_variable = w.utcoffset() != w2.utcoffset()
    else:
        dst_variable = False
    return {
        "source_timezone": "Asia/Shanghai",
        "host_timezone": host_tz_label,
        "host_timezone_source": host_tz_source,
        "source_times": list(times),
        "local_times": [f"{h:02d}:{m:02d}" for h, m in uniq],
        "local_start_calendar": [{"Hour": h, "Minute": m} for h, m in uniq],
        "conversion_date_reference": ref.isoformat(),
        "dst_checked": bool(dst_checked),
        "dst_variable": bool(dst_variable),
        "timezone_reliable": bool(dst_checked and not dst_variable),
        "note": "launchd StartCalendarInterval fires in the system local timezone; times are converted explicitly from Asia/Shanghai; DST hosts require re-generation/wrapper (timezone_reliable=false when dst_variable)",
    }


def resolve_deployment_root(store: Any, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve a stable deployment path independent of temporary worktrees/Orca workspaces."""
    cfg = config or load_scheduler_config(store)
    repo_root = Path(__file__).resolve().parents[3]
    source = "current_repo_root"
    root = repo_root
    if cfg.get("deployment_root"):
        root = Path(cfg["deployment_root"]).expanduser()
        source = "config.deployment_root"
    elif os.environ.get("QUANTLAB_DEPLOY_ROOT"):
        root = Path(os.environ["QUANTLAB_DEPLOY_ROOT"]).expanduser()
        source = "env.QUANTLAB_DEPLOY_ROOT"
    else:
        try:
            out = subprocess.run(["git", "-C", str(repo_root), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, timeout=10)
            if out.returncode == 0:
                common = Path(out.stdout.strip())
                if common.name == ".git":
                    root = common.parent
                    source = "git_common_dir"
        except Exception:  # noqa: BLE001
            pass

    def _git(cmd: list[str]) -> str | None:
        try:
            r = subprocess.run(["git", "-C", str(root), *cmd], capture_output=True, text=True, timeout=10)
            return r.stdout.strip() if r.returncode == 0 else None
        except Exception:  # noqa: BLE001
            return None

    commit = _git(["rev-parse", "HEAD"])
    prev = _git(["rev-parse", "HEAD~1"])
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"])
    cur_commit = None
    try:
        r = subprocess.run(["git", "-C", str(repo_root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        cur_commit = r.stdout.strip() if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        pass
    temp_markers = ("/orca/workspaces/", "/.claude/", "/private/tmp/", "/var/folders/")
    is_temp = any(m in str(repo_root) for m in temp_markers) or any(m in str(root) for m in temp_markers)
    return {
        "repo_root_current": str(repo_root),
        "deployment_root": str(root),
        "source": source,
        "exists": root.exists(),
        "stable_path": (not is_temp) and root.exists(),
        "current_workspace_is_temporary": any(m in str(repo_root) for m in temp_markers),
        "workspace_commit": cur_commit,
        "deployment_commit": commit,
        "deployment_branch": branch,
        "previous_commit_for_rollback": prev,
        "rollback": {
            "strategy": "pin deployment_root to a release commit; rollback by checking out previous_commit and re-running `uv sync` (or swapping release directory symlink)",
            "rollback_command": f"cd '{root}' && git checkout {prev}" if prev else None,
            "suggested_release_dir": str(root.parent / f"{root.name}-releases" / (commit[:12] if commit else "current")),
        },
        "warning": None if (not is_temp and root.exists()) else "deployment_root is missing or in a temporary workspace; install only from a stable deployment path",
    }


def scheduler_env(store: Any, deployment_root: str | Path | None = None, config: dict[str, Any] | None = None) -> dict[str, str]:
    cfg = config or load_scheduler_config(store)
    root = Path(deployment_root) if deployment_root else Path(resolve_deployment_root(store, cfg)["deployment_root"])
    path_dirs = ["/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin", "/opt/homebrew/bin"]
    uv = shutil.which("uv")
    if uv:
        uv_dir = str(Path(uv).parent)
        if uv_dir not in path_dirs:
            path_dirs.append(uv_dir)
    venv_bin = root / ".venv" / "bin"
    if venv_bin.exists():
        path_dirs.insert(0, str(venv_bin))
    home = str(Path.home())
    return {
        "PATH": ":".join(path_dirs),
        "HOME": home,
        "TZ": "Asia/Shanghai",
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "QUANTLAB_DATA_DIR": str(store.settings.data_dir),
        "QUANTLAB_ARTIFACTS_DIR": str(store.settings.artifacts_dir),
        "QUANTLAB_NONINTERACTIVE": "1",
    }


def launchd_command(store: Any, config: dict[str, Any] | None = None, *, deployment_root: str | Path | None = None) -> list[str]:
    cfg = config or load_scheduler_config(store)
    root = Path(deployment_root) if deployment_root else Path(resolve_deployment_root(store, cfg)["deployment_root"])
    mode = cfg.get("mode", "forward")
    args = ["daily", "run", "--date", "auto", "--mode", mode]
    py = root / ".venv" / "bin" / "python"
    if py.exists():
        return [str(py), "-m", "quantlab", *args]
    uv = shutil.which("uv")
    if uv:
        return [uv, "run", "--directory", str(root), "quantlab", *args]
    return [sys.executable, "-m", "quantlab", *args]


def _minimal_path() -> str:
    return "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"


def simulate_launchd_environment(store: Any, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run non-interactive probes with a minimal launchd-like environment (no shell profile, no ORCA env)."""
    cfg = config or load_scheduler_config(store)
    dep = resolve_deployment_root(store, cfg)
    env = scheduler_env(store, dep["deployment_root"], cfg)
    root = Path(dep["deployment_root"])
    python_exe = str(root / ".venv" / "bin" / "python") if (root / ".venv" / "bin" / "python").exists() else sys.executable
    results: list[dict[str, Any]] = []
    try:
        r = subprocess.run([python_exe, "-c", "import sys, quantlab; print(sys.version.split()[0], quantlab.__version__)"], cwd=str(root) if root.exists() else None, env=env, capture_output=True, text=True, timeout=30)
        results.append({"check": "clean_env_python_import", "ok": r.returncode == 0, "returncode": r.returncode, "stdout": r.stdout.strip()[:200], "stderr": r.stderr.strip()[:300], "python": python_exe})
    except Exception as exc:  # noqa: BLE001
        results.append({"check": "clean_env_python_import", "ok": False, "error": f"{type(exc).__name__}: {exc}", "python": python_exe})
    uv_available = shutil.which("uv", path=_minimal_path() + ":" + env["PATH"])
    results.append({"check": "uv_resolvable_in_minimal_path", "ok": bool(uv_available) or (root / ".venv" / "bin" / "python").exists(), "uv_path": uv_available, "note": "venv python path does not require uv at trigger time"})
    results.append({"check": "cwd_exists", "ok": root.exists(), "cwd": str(root)})
    results.append({"check": "non_interactive_env", "ok": env.get("QUANTLAB_NONINTERACTIVE") == "1", "env_keys": sorted(env)})
    return {"ok": all(r["ok"] for r in results), "checks": results, "env": env, "command": launchd_command(store, cfg, deployment_root=root)}


def next_trigger_after(now_cst: dt.datetime, times: list[str]) -> dt.date | None:
    """Return the next trigger date for a Shanghai schedule (today if any time remains, else next weekday)."""
    for t in sorted(times):
        try:
            hh, mm = str(t).split(":")
            cand = dt.datetime.combine(now_cst.date(), dt.time(int(hh), int(mm)), tzinfo=SHANGHAI_TZ)
        except Exception:  # noqa: BLE001
            continue
        if cand > now_cst:
            return cand.date()
    d = now_cst.date() + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def scheduler_should_run(store: Any, *, now: dt.datetime | None = None, paper_store: Any | None = None) -> dict[str, Any]:
    """Gate used by triggers: trading day + market-close + lock + safe skip after same-day success."""
    cfg = load_scheduler_config(store)
    now_cst = (now.astimezone(SHANGHAI_TZ) if now is not None and now.tzinfo else (now.replace(tzinfo=dt.UTC).astimezone(SHANGHAI_TZ) if isinstance(now, dt.datetime) else dt.datetime.now(dt.UTC).astimezone(SHANGHAI_TZ)))
    day = now_cst.date()
    try:
        cal = sorted(d for d in store.read_dataset("trade_calendar")["trade_date"].to_list() if isinstance(d, dt.date)) if store.has_rows("trade_calendar") else []
    except Exception:  # noqa: BLE001
        cal = []
    base = {"now_cst": now_cst.isoformat(), "run_date": day.isoformat(), "next_trigger_date": (next_trigger_after(now_cst, cfg.get("times", DEFAULT_TIMES)) or day).isoformat()}
    if cal and day not in set(cal):
        if max(cal) < day:
            return {**base, "should_run": False, "action": "SKIP_CALENDAR_EXPIRED", "reason": f"trade_calendar ends at {max(cal).isoformat()} before {day.isoformat()}; refresh reference data"}
        return {**base, "should_run": False, "action": "SKIP_NOT_TRADING_DAY", "reason": f"{day.isoformat()} is not a trading day"}
    if now_cst.time() < dt.time(15, 5):
        return {**base, "should_run": False, "action": "SKIP_BEFORE_CLOSE", "reason": "before 15:05 CST market-close data check"}
    lk = lock_status(store)
    if lk.get("locked"):
        return {**base, "should_run": False, "action": "SKIP_LOCKED", "reason": "another run holds the single-instance lock", "lock": lk}
    run_id = f"day_forward_paper_{day.strftime('%Y%m%d')}"
    run = None
    try:
        if paper_store is not None:
            ps = paper_store
        else:
            # Read path: never construct a writable PaperStore. Missing db => no prior run.
            from quantlab.paper.protocol import default_paper_store_path, read_only_paper_store

            ps = read_only_paper_store(store) if default_paper_store_path(store).exists() else None
        if ps is not None:
            run = ps.fetchone("SELECT run_id, status FROM daily_runs WHERE run_id=?", (run_id,))
    except Exception:  # noqa: BLE001
        run = None
    if run is not None:
        if run["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "NO_TRADING_DAY"):
            return {**base, "should_run": False, "action": "SKIP_ALREADY_COMPLETED", "reason": f"same-day run {run_id} already {run['status']}; safe skip prevents duplicate work", "run_id": run_id, "run_status": run["status"]}
        return {**base, "should_run": True, "action": "RESUME_EXISTING_RUN", "run_id": run_id, "run_status": run["status"]}
    return {**base, "should_run": True, "action": "RUN_NEW", "run_id": run_id}


def launchd_plist(store: Any, config: dict[str, Any] | None = None, *, workdir: str | None = None) -> dict[str, Any]:
    cfg = config or load_scheduler_config(store)
    dep = resolve_deployment_root(store, cfg)
    root = workdir or dep["deployment_root"]
    times = cfg.get("times", DEFAULT_TIMES)
    host_tz_name = cfg.get("host_timezone")
    tzconv = shanghai_times_to_local(times, host_tz_name)
    intervals = tzconv["local_start_calendar"] or [
        {"Hour": int(str(t).split(":")[0]), "Minute": int(str(t).split(":")[1])} for t in times if ":" in str(t)
    ]
    label = cfg.get("label", DEFAULT_LABEL)
    log_dir = scheduler_dir(store)
    log_file = str(log_dir / "launchd.out.log")
    env = scheduler_env(store, root, cfg)
    cmd = launchd_command(store, cfg, deployment_root=root)
    return {
        "Label": label,
        "ProgramArguments": cmd,
        "WorkingDirectory": root,
        "StartCalendarInterval": intervals,
        "EnvironmentVariables": env,
        "StandardOutPath": log_file,
        "StandardErrorPath": log_file,
        "ProcessType": "Background",
        "RunAtLoad": False,
        "TimezoneConversion": tzconv,
        "Deployment": {
            "deployment_root": dep["deployment_root"], "deployment_commit": dep["deployment_commit"],
            "workspace_commit": dep["workspace_commit"], "rollback": dep["rollback"],
            "stable_path": dep["stable_path"],
        },
    }


def _plist_safe(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _plist_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plist_safe(v) for v in obj]
    if obj is None:
        return ""
    if isinstance(obj, (str, int, float, bool)):
        return obj
    return str(obj)


def plist_xml(plist: dict[str, Any]) -> str:
    import plistlib

    # Only standard launchd keys are emitted in the plist; diagnostic metadata stays in JSON results.
    standard = {k: v for k, v in plist.items() if k in ("Label", "ProgramArguments", "WorkingDirectory", "StartCalendarInterval", "EnvironmentVariables", "StandardOutPath", "StandardErrorPath", "ProcessType", "RunAtLoad", "Disabled")}
    return plistlib.dumps(_plist_safe(standard)).decode("utf-8")


_LABEL_RE = __import__("re").compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")


def validate_scheduler_label(label: str | None) -> str:
    """Validate a launchd label (prevents path traversal in ~/Library/LaunchAgents/<label>.plist)."""
    lbl = str(label if label is not None else DEFAULT_LABEL).strip()
    if not _LABEL_RE.match(lbl) or ".." in lbl:
        raise ValueError(f"invalid scheduler label {label!r}: must match ^[A-Za-z0-9][A-Za-z0-9._-]{{0,119}}$ and contain no '..'")
    return lbl


def plist_install_path(label: str = DEFAULT_LABEL) -> Path:
    lbl = validate_scheduler_label(label)
    return Path.home() / "Library" / "LaunchAgents" / f"{lbl}.plist"


def install_scheduler(store: Any, *, dry_run: bool = True, apply: bool = False, label: str | None = None) -> dict[str, Any]:
    cfg = load_scheduler_config(store)
    try:
        label = validate_scheduler_label(label if label is not None else cfg.get("label", DEFAULT_LABEL))
    except ValueError as exc:
        return {"status": "REFUSED_INVALID_LABEL", "reason": str(exc), "system_modified": False}
    plist = launchd_plist(store, cfg)
    plist["Label"] = label
    xml = plist_xml(plist)
    target = plist_install_path(label)
    allowed = os.environ.get("QUANTLAB_ALLOW_TIMER_INSTALL") == "1"
    dep = resolve_deployment_root(store, cfg)
    if not apply or dry_run:
        return {
            "status": "DRY_RUN_NOT_INSTALLED",
            "label": label, "target_path": str(target), "plist_xml": xml,
            "times": cfg.get("times"),
            "timezone_conversion": plist.get("TimezoneConversion"),
            "deployment": {
                "deployment_root": dep["deployment_root"], "deployment_commit": dep["deployment_commit"],
                "workspace_commit": dep["workspace_commit"], "stable_path": dep["stable_path"],
                "warning": dep["warning"], "rollback": dep["rollback"],
            },
            "timezone_warning": "launchd StartCalendarInterval uses the system local timezone; trigger times are explicitly converted from Asia/Shanghai and shown in timezone_conversion",
            "instructions": [
                "Review the plist above; to install: run with --apply and QUANTLAB_ALLOW_TIMER_INSTALL=1",
                f"Then: launchctl bootstrap gui/{os.getuid()} {target}",
                "Owner authorization is required; this command never installs timers by default.",
            ],
            "system_modified": False,
        }
    if not allowed:
        return {"status": "REFUSED_NOT_AUTHORIZED", "reason": "set QUANTLAB_ALLOW_TIMER_INSTALL=1 only with explicit owner authorization", "system_modified": False}
    ensure_scheduler_dir(store)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(xml, encoding="utf-8")
    return {"status": "INSTALLED_FILE_ONLY", "target_path": str(target), "system_modified": True, "next": f"launchctl bootstrap gui/{os.getuid()} {target}"}


def uninstall_scheduler(store: Any, *, dry_run: bool = True, apply: bool = False, label: str | None = None) -> dict[str, Any]:
    cfg = load_scheduler_config(store)
    try:
        label = validate_scheduler_label(label if label is not None else cfg.get("label", DEFAULT_LABEL))
    except ValueError as exc:
        return {"status": "REFUSED_INVALID_LABEL", "reason": str(exc), "system_modified": False}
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


def launchd_state(store: Any | None = None, label: str | None = None) -> dict[str, Any]:
    """Read-only launchd state for the scheduler timer (never installs/enables anything).

    States: NOT_INSTALLED / INSTALLED_ENABLED / INSTALLED_DISABLED / INSTALLED_NOT_LOADED / UNKNOWN.
    """
    cfg = load_scheduler_config(store)
    try:
        lbl = validate_scheduler_label(label if label is not None else cfg.get("label", DEFAULT_LABEL))
    except ValueError as exc:
        return {"state": "INVALID_LABEL", "installed": False, "enabled": False, "loaded": False, "label": str(label), "reason": str(exc), "source": "validation"}
    plist = plist_install_path(lbl)
    if not plist.exists():
        return {"state": "NOT_INSTALLED", "installed": False, "enabled": False, "loaded": False, "label": lbl, "plist_path": str(plist), "source": "launchd_plist_absent"}
    uid = os.getuid()
    loaded = False
    disabled: bool | None = None
    try:
        r = subprocess.run(["launchctl", "print", f"gui/{uid}/{lbl}"], capture_output=True, text=True, timeout=3)
        loaded = r.returncode == 0
    except Exception:  # noqa: BLE001
        loaded = False
    try:
        r2 = subprocess.run(["launchctl", "print-disabled", f"gui/{uid}"], capture_output=True, text=True, timeout=3)
        if r2.returncode == 0:
            for line in r2.stdout.splitlines():
                if f'"{lbl}"' in line:
                    disabled = "disabled" in line.lower() or "=> true" in line.lower()
                    break
    except Exception:  # noqa: BLE001
        disabled = None
    if disabled is True:
        state = "INSTALLED_DISABLED"
        enabled = False
    elif loaded:
        state = "INSTALLED_ENABLED"
        enabled = True
    elif disabled is False:
        state = "INSTALLED_NOT_LOADED"
        enabled = True
    else:
        state = "INSTALLED_NOT_LOADED"
        enabled = False
    return {"state": state, "installed": True, "enabled": enabled, "loaded": loaded, "label": lbl, "plist_path": str(plist), "source": "launchctl_read_only"}


def enable_scheduler(store: Any, *, dry_run: bool = True, apply: bool = False, label: str | None = None) -> dict[str, Any]:
    """Load/enable the installed launchd plist. Dry-run by default; requires explicit owner authorization."""
    cfg = load_scheduler_config(store)
    try:
        lbl = validate_scheduler_label(label if label is not None else cfg.get("label", DEFAULT_LABEL))
    except ValueError as exc:
        return {"status": "REFUSED_INVALID_LABEL", "reason": str(exc), "system_modified": False}
    plist = plist_install_path(lbl)
    uid = os.getuid()
    allowed = os.environ.get("QUANTLAB_ALLOW_TIMER_INSTALL") == "1"
    cmds = [["launchctl", "enable", f"gui/{uid}/{lbl}"], ["launchctl", "bootstrap", f"gui/{uid}", str(plist)]]
    if not apply or dry_run:
        return {"status": "DRY_RUN_NOT_ENABLED", "label": lbl, "plist_exists": plist.exists(), "commands": [" ".join(c) for c in cmds], "system_modified": False, "instructions": ["Owner authorization required: re-run with --apply and QUANTLAB_ALLOW_TIMER_INSTALL=1 after `ops scheduler install --apply`"], "state": launchd_state(store, lbl)}
    if not allowed:
        return {"status": "REFUSED_NOT_AUTHORIZED", "reason": "set QUANTLAB_ALLOW_TIMER_INSTALL=1 only with explicit owner authorization", "system_modified": False}
    if not plist.exists():
        return {"status": "REFUSED_PLIST_MISSING", "reason": "install the plist first (ops scheduler install --apply)", "system_modified": False}
    results = []
    for c in cmds:
        r = subprocess.run(c, capture_output=True, text=True, timeout=10)
        results.append({"cmd": " ".join(c), "returncode": r.returncode, "ok": r.returncode == 0, "stdout": r.stdout[-400:], "stderr": r.stderr[-400:]})
    final = launchd_state(store, lbl)
    commands_ok = all(x["ok"] for x in results)
    enabled = final.get("state") == "INSTALLED_ENABLED"
    return {"status": "ENABLED" if (enabled and commands_ok) else "ENABLE_FAILED", "label": lbl, "results": results, "commands_ok": commands_ok, "system_modified": True, "state": final}


def disable_scheduler(store: Any, *, dry_run: bool = True, apply: bool = False, label: str | None = None) -> dict[str, Any]:
    """Unload/disable the launchd timer without deleting the plist. Dry-run by default."""
    cfg = load_scheduler_config(store)
    try:
        lbl = validate_scheduler_label(label if label is not None else cfg.get("label", DEFAULT_LABEL))
    except ValueError as exc:
        return {"status": "REFUSED_INVALID_LABEL", "reason": str(exc), "system_modified": False}
    plist = plist_install_path(lbl)
    uid = os.getuid()
    allowed = os.environ.get("QUANTLAB_ALLOW_TIMER_INSTALL") == "1"
    cmds = [["launchctl", "bootout", f"gui/{uid}/{lbl}"], ["launchctl", "disable", f"gui/{uid}/{lbl}"]]
    if not apply or dry_run:
        return {"status": "DRY_RUN_NOT_DISABLED", "label": lbl, "plist_exists": plist.exists(), "commands": [" ".join(c) for c in cmds], "system_modified": False, "state": launchd_state(store, lbl)}
    if not allowed:
        return {"status": "REFUSED_NOT_AUTHORIZED", "reason": "set QUANTLAB_ALLOW_TIMER_INSTALL=1 only with explicit owner authorization", "system_modified": False}
    results = []
    for c in cmds:
        r = subprocess.run(c, capture_output=True, text=True, timeout=10)
        results.append({"cmd": " ".join(c), "returncode": r.returncode, "ok": r.returncode == 0, "stdout": r.stdout[-400:], "stderr": r.stderr[-400:]})
    final = launchd_state(store, lbl)
    disabled = final.get("state") in ("INSTALLED_DISABLED", "INSTALLED_NOT_LOADED")
    commands_ok = all(x["ok"] for x in results)
    return {"status": "DISABLED" if (disabled and commands_ok) else "DISABLE_FAILED", "label": lbl, "results": results, "commands_ok": commands_ok, "system_modified": True, "state": final}


def scheduler_status(store: Any, paper_store: Any | None = None, *, now: dt.datetime | None = None) -> dict[str, Any]:
    cfg = load_scheduler_config(store)
    plist = plist_install_path(cfg.get("label", DEFAULT_LABEL))
    lstate = launchd_state(store, cfg.get("label", DEFAULT_LABEL))
    hb = read_heartbeat(store)
    runs = []
    if paper_store is not None:
        try:
            runs = paper_store.fetchall("SELECT * FROM daily_runs WHERE mode='FORWARD_PAPER' ORDER BY run_date DESC LIMIT 5")
        except Exception:  # noqa: BLE001
            runs = []
    if now is not None:
        now_cst = (now.astimezone(SHANGHAI_TZ) if now.tzinfo else now.replace(tzinfo=dt.UTC).astimezone(SHANGHAI_TZ))
    else:
        now_cst = dt.datetime.now(dt.UTC).astimezone(SHANGHAI_TZ)
    dep = resolve_deployment_root(store, cfg)
    gate = scheduler_should_run(store, now=now_cst, paper_store=paper_store)
    return {
        "schema": "quantlab.paper_scheduler_status.v1",
        "time_utc": iso_ts(),
        "time_cst": now_cst.isoformat(),
        "system_timezone": dt.datetime.now().astimezone().tzname(),
        "config": cfg,
        "timezone_conversion": shanghai_times_to_local(cfg.get("times", DEFAULT_TIMES), cfg.get("host_timezone")),
        "deployment": dep,
        "gate": gate,
        "lock": lock_status(store),
        "heartbeat": hb,
        "launchd_plist_installed": plist.exists(),
        "launchd_plist_path": str(plist),
        "launchd_state": lstate.get("state"),
        "launchd_enabled": lstate.get("enabled"),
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
            if name == "scheduler_dir":
                p = ensure_scheduler_dir(store)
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
        from quantlab.operations.readiness import assess_readiness
        from quantlab.storage.store import DataStore

        ds = DataStore(store.settings)
        latest = {}
        for dataset, col in (("stock_bars", "date"), ("index_bars", "date"), ("trade_calendar", "trade_date")):
            df = ds.read_dataset(dataset)
            m = df[col].max() if df.height and col in df.columns else None
            latest[dataset] = m.isoformat() if hasattr(m, "isoformat") else str(m)[:10]
        add("warehouse_datasets_present", all(latest.values()), latest)
        today_cst = dt.datetime.now(CST).date()
        cal_dates = [d for d in ds.read_dataset("trade_calendar")["trade_date"].to_list() if isinstance(d, dt.date)]
        expected = [d for d in cal_dates if d < today_cst]
        exp_day = max(expected) if expected else None
        rd = assess_readiness(ds, exp_day) if exp_day is not None else None
        stock_ok = bool(rd and rd["datasets"]["stock_bars"]["readiness_status"] == "READY" and rd["datasets"]["index_bars"]["readiness_status"] == "READY")
        add("warehouse_readiness_ready_for_latest_closed_day", stock_ok, {"expected_closed_day": exp_day.isoformat() if exp_day else None, "overall": rd["overall_status"] if rd else None, "stock": rd["datasets"]["stock_bars"]["readiness_status"] if rd else None, "index": rd["datasets"]["index_bars"]["readiness_status"] if rd else None, "missing": len(rd["datasets"]["stock_bars"]["missing_symbols"]) if rd else None}, severity="WARN")
    except Exception as exc:  # noqa: BLE001
        add("warehouse_readiness_ready_for_latest_closed_day", False, f"{type(exc).__name__}: {exc}", severity="WARN")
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
    # Phase 7.1 launchd-like environment, timezone conversion, stable deployment path, rollback version
    dep = resolve_deployment_root(store, cfg)
    add("deployment_path_stable", bool(dep["stable_path"]), {"deployment_root": dep["deployment_root"], "source": dep["source"], "warning": dep["warning"]}, severity="WARN")
    add("rollback_version_recorded", bool(dep["rollback"].get("rollback_command") or dep["deployment_commit"]), dep["rollback"], severity="WARN")
    tzconv = shanghai_times_to_local(cfg.get("times", DEFAULT_TIMES), cfg.get("host_timezone"))
    add("timezone_conversion_explicit", bool(tzconv["local_start_calendar"]), tzconv, severity="WARN")
    host_offset = dt.datetime.now().astimezone().utcoffset()
    cst_offset = dt.datetime.now(CST).utcoffset()
    reliable = bool(host_offset == cst_offset or tzconv.get("timezone_reliable"))
    add("timezone_conversion_reliable", reliable, {"host_offset": str(host_offset), "cst_offset": str(cst_offset), "timezone_reliable": tzconv.get("timezone_reliable"), "dst_checked": tzconv.get("dst_checked"), "host_timezone": tzconv.get("host_timezone"), "source": tzconv.get("host_timezone_source")})
    envsim = simulate_launchd_environment(store, cfg)
    add("launchd_clean_environment", bool(envsim["ok"]), envsim["checks"], severity="WARN")
    try:
        logd = scheduler_dir(store)
        add("log_dir_writable", os.access(logd, os.W_OK), str(logd))
    except Exception as exc:  # noqa: BLE001
        add("log_dir_writable", False, f"{type(exc).__name__}: {exc}")
    add("sleep_recovery_policy", len(cfg.get("times", DEFAULT_TIMES)) >= 2, {"n_daily_triggers": len(cfg.get("times", DEFAULT_TIMES)), "note": "multiple triggers per evening + idempotent resume recover from missed/slept triggers; heartbeat shows last run"}, severity="WARN")
    add("network_probe", True, {"status": "NOT_PROBED_BY_DOCTOR", "note": "provider availability is tested on real update attempts with retry/backoff; doctor never calls external network"}, severity="INFO")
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
    "launchd_state", "enable_scheduler", "disable_scheduler", "validate_scheduler_label", "ensure_scheduler_dir",
    "scheduler_status", "scheduler_doctor", "load_scheduler_config", "install_cron_example",
    "subprocess",
]
