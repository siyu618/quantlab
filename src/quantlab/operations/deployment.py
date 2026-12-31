"""Local-only deployment and service management for QuantLab (Phase 8.3.2).

Design goals
------------
* **Local only** — binds 127.0.0.1; no Docker/Kubernetes/remote hosts.
* **No destructive git operations** — never ``git pull``, never
  ``git reset --hard``, never overwrite uncommitted changes.  Deploying a dirty
  working tree is refused unless the caller explicitly passes ``allow_dirty``.
* **Immutable release snapshots** — every deployment copies the source tree and
  built frontend into ``<artifacts>/deployments/releases/<release_id>/``.  A
  rollback simply starts a preserved previous release; no git checkout needed.
* **Safe process control** — only processes whose command line is verified as
  QuantLab web servers are ever signalled.  Non-QuantLab processes on the port
  cause a block.  Stop is graceful SIGTERM with a timeout, and deployment is
  refused while critical background jobs or the daily pipeline lock are active.
* **No data mutation** — no schema migrations, no trade/resettlement runs; the
  candidate and final service start read-only against the existing data and
  artifacts directories.
* **Idempotent** — deploying the same commit twice reuses the release snapshot
  and the service is restarted only if needed; a deploy lock prevents concurrent
  deployments.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from quantlab.operations.runtime_identity import (
    compute_runtime_identity,
    frontend_build_info,
    write_build_metadata,
)
from quantlab.paper.util import atomic_write_text, iso_ts

DEPLOY_SCHEMA = "quantlab.deployment.v1"
RELEASE_SCHEMA = "quantlab.deployment_release.v1"
DEPLOY_ROOT_NAME = "deployments"
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
ACTIVE_JOB_STATES = ("RUNNING", "STARTING", "CANCELING")


# ----------------------------------------------------------------- helpers
def deployment_root(store: Any) -> Path:
    """Pure path builder (read paths must not create directories)."""
    return Path(store.settings.artifacts_dir) / DEPLOY_ROOT_NAME


def releases_dir(store: Any) -> Path:
    """Pure path builder (read paths must not create directories)."""
    return deployment_root(store) / "releases"


def _ensure_deployment_root(store: Any) -> Path:
    root = deployment_root(store)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _ensure_releases_dir(store: Any) -> Path:
    d = releases_dir(store)
    d.mkdir(parents=True, exist_ok=True)
    return d


def state_path(store: Any) -> Path:
    return deployment_root(store) / "state.json"


def lock_path(store: Any) -> Path:
    return deployment_root(store) / "deploy.lock"


def history_path(store: Any) -> Path:
    return deployment_root(store) / "history.jsonl"


class DeployLock:
    """Advisory non-blocking deploy lock (duplicate deploy invocation is refused)."""

    def __init__(self, path: Path, *, timeout_s: float = 0.0):
        self.path = path
        self.timeout_s = timeout_s
        self._fh: Any = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a+")
        deadline = time.time() + self.timeout_s
        while True:
            try:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fh.seek(0)
                self._fh.truncate()
                self._fh.write(json.dumps({"pid": os.getpid(), "acquired_at": iso_ts()}))
                self._fh.flush()
                return True
            except OSError:
                if time.time() >= deadline:
                    self._fh.close()
                    self._fh = None
                    return False
                time.sleep(0.2)

    def release(self) -> None:
        if self._fh is not None:
            try:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            finally:
                self._fh.close()
                self._fh = None


def lock_status(store: Any) -> dict[str, Any]:
    p = lock_path(store)
    if not p.exists():
        return {"exists": False, "locked": False}
    try:
        with p.open("r+") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                return {"exists": True, "locked": False}
            except OSError:
                with contextlib.suppress(Exception):
                    fh.seek(0)
                    return {"exists": True, "locked": True, "holder": json.loads(fh.read() or "{}")}
                return {"exists": True, "locked": True}
    except Exception:  # noqa: BLE001
        return {"exists": p.exists(), "locked": False}


def load_state(store: Any) -> dict[str, Any]:
    p = state_path(store)
    if not p.exists():
        return {"schema": DEPLOY_SCHEMA, "current": None, "previous_release_id": None, "updated_at": None}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {"schema": DEPLOY_SCHEMA, "current": None, "previous_release_id": None}
    except Exception:  # noqa: BLE001
        return {"schema": DEPLOY_SCHEMA, "current": None, "previous_release_id": None, "error": "state unreadable"}


def save_state(store: Any, state: dict[str, Any]) -> None:
    state = {**state, "schema": DEPLOY_SCHEMA, "updated_at": iso_ts()}
    _ensure_deployment_root(store)
    atomic_write_text(state_path(store), json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")


def append_history(store: Any, entry: dict[str, Any]) -> None:
    p = history_path(store)
    _ensure_deployment_root(store)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": iso_ts(), **entry}, ensure_ascii=False, sort_keys=True, default=str) + "\n")


def list_releases(store: Any) -> list[dict[str, Any]]:
    root = releases_dir(store)
    out: list[dict[str, Any]] = []
    for d in sorted(root.iterdir()) if root.exists() else []:
        if not d.is_dir():
            continue
        meta = d / "release.json"
        if meta.exists():
            with contextlib.suppress(Exception):
                m = json.loads(meta.read_text(encoding="utf-8"))
                if isinstance(m, dict):
                    out.append(m)
    return sorted(out, key=lambda x: str(x.get("created_at") or ""), reverse=True)


def release_dir(store: Any, release_id: str) -> Path:
    return releases_dir(store) / release_id


# ------------------------------------------------------------- inspection
def _ps_table() -> list[tuple[int, str]]:
    try:
        r = subprocess.run(["ps", "-ax", "-o", "pid=,command="], capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            return []
    except Exception:  # noqa: BLE001
        return []
    rows: list[tuple[int, str]] = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            rows.append((int(parts[0]), parts[1]))
    return rows


def _cmd_port(cmd: str) -> int | None:
    toks = cmd.split()
    for i, t in enumerate(toks):
        if t == "--port" and i + 1 < len(toks) and toks[i + 1].isdigit():
            return int(toks[i + 1])
        if t.startswith("--port=") and t.split("=", 1)[1].isdigit():
            return int(t.split("=", 1)[1])
    return None


_GLOBAL_VALUE_OPTS = {
    "--data-dir", "--artifacts-dir", "--min-interval", "--max-attempts", "--retry-delay",
    "--rate-limit-delay", "--config", "-c",
}


def is_quantlab_web_command(cmd: str) -> bool:
    """A process is a QuantLab web server iff the CLI subcommand right after the global
    options is exactly ``web``.

    This intentionally does NOT match a shell command line that merely mentions the
    word ``web`` somewhere (e.g. ``quantlab ops deploy --port 8787 && cd web``).
    """
    toks = cmd.split()
    if not toks:
        return False
    start: int | None = None
    first_is_python = "python" in Path(toks[0]).name.lower()
    for i, t in enumerate(toks[:4]):
        if t == "-m" and i + 1 < len(toks) and toks[i + 1] == "quantlab":
            start = i + 2
            break
        base = Path(t).name
        if base == "quantlab" and (first_is_python or i == 0):
            # console-script form: <python> /path/bin/quantlab ... web  OR  /path/bin/quantlab ... web
            start = i + 1
            break
    if start is None:
        return False
    j = start
    while j < len(toks):
        t = toks[j]
        if t in _GLOBAL_VALUE_OPTS:
            j += 2
            continue
        if t.startswith("-") and "=" in t:
            j += 1
            continue
        if t.startswith("-"):
            j += 1
            continue
        return t == "web"
    return False


def find_quantlab_web_processes(*, port: int | None = None, artifacts_dir: str | None = None, exclude_pids: set[int] | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    protected = {os.getpid(), os.getppid()} | set(exclude_pids or set())
    for pid, cmd in _ps_table():
        if pid in protected:
            continue
        if not is_quantlab_web_command(cmd):
            continue
        p = _cmd_port(cmd)
        if port is not None and p != port:
            continue
        if artifacts_dir is not None and artifacts_dir not in cmd and f"--artifacts-dir {artifacts_dir}" not in cmd and port is None:
            # fall back to port match when port provided; otherwise skip unrelated artifacts
            continue
        out.append({"pid": pid, "command": cmd, "port": p})
    return out


def port_owner(port: int) -> dict[str, Any]:
    """Return listening process info for 127.0.0.1:port if determinable (read-only)."""
    procs = [p for p in _ps_table() if _cmd_port(p[1]) == port and is_quantlab_web_command(p[1])]
    listening = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            listening = True
    except OSError:
        listening = False
    return {
        "port": port,
        "listening": listening,
        "quantlab_processes": [{"pid": pid, "command": cmd} for pid, cmd in procs],
        "is_quantlab": bool(procs) if listening else False,
        "foreign_process": bool(listening and not procs),
    }


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return any(p == int(pid) for p, _ in _ps_table())


def check_git_workspace(repo_root: Path | str, *, allow_dirty: bool = False) -> dict[str, Any]:
    repo = Path(repo_root)
    from quantlab.operations.runtime_identity import _git_info

    gi = _git_info(repo)
    issues: list[str] = []
    warnings: list[str] = []
    if not gi.get("commit"):
        issues.append("not a git repository or HEAD unavailable")
    if gi.get("dirty"):
        if allow_dirty:
            warnings.append("working tree is dirty; explicit allow_dirty=true — release metadata records dirty=true")
        else:
            issues.append("uncommitted changes in working tree; commit first or pass --allow-dirty (deploy never overwrites uncommitted changes)")
    return {
        "repo_root": str(repo),
        "commit": gi.get("commit"),
        "branch": gi.get("branch"),
        "dirty": gi.get("dirty"),
        "ok": not issues,
        "issues": issues,
        "warnings": warnings,
    }


def check_active_jobs(store: Any) -> dict[str, Any]:
    """Detect active background jobs and the daily pipeline lock (deploy must not interrupt them)."""
    active_jobs: list[dict[str, Any]] = []
    job_db = Path(store.settings.artifacts_dir) / "web_agent" / "assistant.sqlite"
    if job_db.exists():
        import sqlite3

        from quantlab.paper.db import read_only_uri

        try:
            con = sqlite3.connect(read_only_uri(job_db), uri=True, timeout=5.0)
            con.row_factory = sqlite3.Row
            try:
                tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "jobs" in tables:
                    q = ",".join("?" for _ in ACTIVE_JOB_STATES)
                    cols = {r[1] for r in con.execute("PRAGMA table_info(jobs)").fetchall()}
                    ts_col = "submitted_at" if "submitted_at" in cols else ("created_at" if "created_at" in cols else None)
                    sel = f"job_id, job_type, status, {ts_col + ' AS submitted_at' if ts_col else 'NULL AS submitted_at'}"
                    for r in con.execute(f"SELECT {sel} FROM jobs WHERE status IN ({q}) ORDER BY submitted_at", ACTIVE_JOB_STATES).fetchall():
                        active_jobs.append({"job_id": r["job_id"], "job_type": r["job_type"], "status": r["status"], "created_at": r["submitted_at"]})
            finally:
                con.close()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "active_jobs": [], "error": f"job db unreadable: {type(exc).__name__}", "daily_lock": None, "issues": ["could not verify active jobs"]}
    daily_lock = {"locked": False}
    try:
        from quantlab.paper.scheduler import lock_status as scheduler_lock_status

        daily_lock = scheduler_lock_status(store)
    except Exception:  # noqa: BLE001
        daily_lock = {"locked": False}
    issues: list[str] = []
    if active_jobs:
        states = ", ".join(f"{j['job_id']}({j['job_type']}:{j['status']})" for j in active_jobs[:5])
        issues.append(f"active background job(s) running: {states}; wait for completion or cancel explicitly before deploying")
    if daily_lock.get("locked"):
        issues.append("daily pipeline single-instance lock is held (active trading/settlement run); refusing to interrupt")
    return {"ok": not issues, "active_jobs": active_jobs, "daily_lock": daily_lock, "issues": issues}


def check_config_db_compatibility(store: Any) -> dict[str, Any]:
    """Read-only compatibility checks — never migrates or modifies databases."""
    checks: list[dict[str, Any]] = []
    arts = Path(store.settings.artifacts_dir)
    data = Path(store.settings.data_dir)

    def add(name: str, ok: bool, detail: Any = None, severity: str = "error") -> None:
        checks.append({"check": name, "ok": bool(ok), "severity": "OK" if ok else severity, "detail": detail})

    add("data_dir_exists", data.exists(), data.name)
    add("artifacts_dir_exists", arts.exists(), arts.name)
    for label, db, tables in (
        ("paper", arts / "paper" / "paper.sqlite", ("accounts", "orders", "trades", "nav_history", "daily_runs")),
        ("forward", arts / "forward" / "forward.sqlite", ("observations", "evaluations")),
    ):
        if not db.exists():
            add(f"{label}_db_present", False, f"{db.name} missing", severity="warning")
            continue
        try:
            import sqlite3

            from quantlab.paper.db import read_only_uri

            con = sqlite3.connect(read_only_uri(db), uri=True, timeout=5.0)
            try:
                have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                missing = [t for t in tables if t not in have]
                add(f"{label}_db_compatible", not missing, {"missing_tables": missing, "read_only": True})
            finally:
                con.close()
        except Exception as exc:  # noqa: BLE001
            add(f"{label}_db_compatible", False, f"{type(exc).__name__}: {exc}")
    sched_cfg = Path(store.settings.artifacts_dir).parent / "configs" / "paper" / "scheduler.yaml"
    if not sched_cfg.exists():
        sched_cfg = Path("configs/paper/scheduler.yaml")
    add("scheduler_config_present", sched_cfg.exists(), sched_cfg.name, severity="warning")
    add("no_destructive_migration", True, "deploy performs no schema migration; existing databases stay untouched")
    bad = [c for c in checks if not c["ok"] and c["severity"] == "error"]
    return {"ok": not bad, "checks": checks, "issues": [f"{c['check']}: {c['detail']}" for c in bad]}


def check_backup(store: Any) -> dict[str, Any]:
    try:
        from quantlab.operations.backup import backup_status

        st = backup_status(store)
        latest = st.get("latest_backup")
        return {
            "ok": bool(latest),
            "latest_backup": latest,
            "valid_phase7_1_backup": bool(st.get("valid_phase7_1_backup")),
            "issues": [] if latest else ["no backup found; run `quantlab backup create` before production deploy"],
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "latest_backup": None, "issues": [f"backup status unavailable: {type(exc).__name__}"]}


def choose_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def build_frontend(web_dir: Path | str, *, npm: str = "npm", timeout_s: float = 300.0) -> dict[str, Any]:
    """Build the production frontend bundle (`npm run build`)."""
    wd = Path(web_dir)
    if not (wd / "package.json").exists():
        return {"ok": False, "error": "web/package.json not found", "dist": None}
    if not (wd / "node_modules").exists():
        return {"ok": False, "error": "web/node_modules missing; run `cd web && npm ci` first", "dist": None}
    try:
        r = subprocess.run([npm, "run", "build"], cwd=str(wd), capture_output=True, text=True, timeout=timeout_s)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "dist": None}
    dist = wd / "dist"
    ok = r.returncode == 0 and (dist / "index.html").exists()
    return {
        "ok": ok, "returncode": r.returncode, "dist": str(dist),
        "stdout_tail": r.stdout[-1500:], "stderr_tail": r.stderr[-1500:],
        "error": None if ok else (r.stderr[-500:] or "frontend build failed"),
    }


def _copy_tree(src: Path, dst: Path) -> None:
    def _ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in SKIP_DIRS or n.endswith(".pyc")}

    shutil.copytree(src, dst, ignore=_ignore, dirs_exist_ok=True)



def _tree_fingerprint(root: Path | str, *, exclude_names: set[str] | None = None) -> str:
    """Deterministic content fingerprint of a source/frontend tree (ignores pycache)."""
    base = Path(root)
    exclude = set(exclude_names or set())
    if not base.exists():
        return "missing"
    h = hashlib.sha256()
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.name in exclude or p.suffix == ".pyc":
            continue
        rel = p.relative_to(base).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        h.update(b"\0")
    return h.hexdigest()


def source_fingerprint(repo_root: Path | str) -> str:
    """Deterministic fingerprint of source + configs (both are copied into a release)."""
    base = Path(repo_root)
    src_fp = _tree_fingerprint(base / "src")
    cfg_dir = base / "configs"
    cfg_fp = _tree_fingerprint(cfg_dir) if cfg_dir.exists() else "missing"
    return hashlib.sha256(f"src:{src_fp};configs:{cfg_fp}".encode()).hexdigest()


def frontend_fingerprint(frontend_dist: Path | str) -> str:
    # build-info.json embeds a build timestamp; exclude it so identical bundles reuse releases.
    return _tree_fingerprint(frontend_dist, exclude_names={"build-info.json"})



def create_release(
    store: Any,
    *,
    repo_root: Path | str,
    commit: str,
    branch: str | None,
    dirty: bool | None,
    frontend_dist: Path | str,
    build_timestamp: str | None = None,
    build_id: str | None = None,
    python_version: str | None = None,
    release_id: str | None = None,
    record_build_info: bool = True,
) -> dict[str, Any]:
    """Create an immutable release snapshot (source + configs + built frontend).

    The release id is deterministic from commit + source/configs content + frontend bundle
    content, so deploying identical code/bundle twice reuses the same snapshot (no duplicate
    releases). ``record_build_info=False`` preserves the copied bundle's build-info as-is
    (used by snapshot-previous: never stamp metadata into an older bundle that had none).
    """
    ts = build_timestamp or iso_ts()
    src_src = Path(repo_root) / "src"
    if not src_src.exists():
        raise FileNotFoundError(f"source src directory not found under {repo_root}")
    fe = Path(frontend_dist)
    if not fe.exists() or not (fe / "index.html").exists():
        raise FileNotFoundError(f"frontend dist not found or missing index.html: {frontend_dist}")
    src_fp = source_fingerprint(repo_root)
    fe_fp = frontend_fingerprint(fe)
    rid = release_id or (f"rel_{str(commit or 'unknown')[:12]}_{src_fp[:8]}_{fe_fp[:8]}" if commit else f"rel_{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%SZ')}")
    _ensure_releases_dir(store)
    root = release_dir(store, rid)
    if root.exists() and (root / "release.json").exists():
        # idempotent: reuse existing snapshot for identical commit/source/frontend content
        meta = json.loads((root / "release.json").read_text(encoding="utf-8"))
        meta["reused"] = True
        return meta
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    _copy_tree(src_src, root / "src")
    cfg_src = Path(repo_root) / "configs"
    if cfg_src.exists():
        _copy_tree(cfg_src, root / "configs")
    _copy_tree(fe, root / "web_dist")
    # record build metadata in the release frontend bundle (skipped for prior snapshots)
    if record_build_info:
        fe_info = write_build_metadata(
            commit=commit, branch=branch, dirty=dirty, build_timestamp=ts, build_id=build_id,
            frontend_dir=root / "web_dist",
        )
    else:
        fe_info = frontend_build_info(root / "web_dist")
    meta = {
        "schema": RELEASE_SCHEMA,
        "release_id": rid,
        "commit": commit,
        "branch": branch,
        "dirty": dirty,
        "build_id": build_id or fe_info.get("build_id"),
        "build_timestamp": ts,
        "created_at": iso_ts(),
        "src_path": str(root / "src"),
        "configs_path": str(root / "configs") if (root / "configs").exists() else None,
        "frontend_dist": str(root / "web_dist"),
        "frontend_build_commit": fe_info.get("commit"),
        "python_version": python_version,
        "source_repo": str(repo_root),
        "source_fingerprint": src_fp,
        "frontend_fingerprint": fe_fp,
        "usable": True,
        "reused": False,
    }
    atomic_write_text(root / "release.json", json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    return meta


# --------------------------------------------------------- service control
# Loopback requests must never be routed through system HTTP(S)/SOCKS proxies.
_LOOPBACK_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_json(url: str, timeout: float = 5.0) -> tuple[int | None, Any]:
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with _LOOPBACK_OPENER.open(req, timeout=timeout) as resp:  # noqa: S310 - loopback only
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(body)
            except Exception:  # noqa: BLE001
                return resp.status, body
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:  # noqa: BLE001
        return None, None


def _http_status(url: str, timeout: float = 5.0) -> int | None:
    try:
        req = urllib.request.Request(url, headers={"Accept": "text/html,application/json"})
        with _LOOPBACK_OPENER.open(req, timeout=timeout) as resp:  # noqa: S310 - loopback only
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except Exception:  # noqa: BLE001
        return None


def start_release_service(
    store: Any,
    release: dict[str, Any],
    *,
    port: int,
    python_exe: str | None = None,
    smoke: bool = True,
    smoke_timeout_s: float = 30.0,
    candidate: bool = False,
    workspace_root: Path | str | None = None,
) -> dict[str, Any]:
    """Start a release's backend on 127.0.0.1:port and wait for health."""
    rid = release["release_id"]
    root = release_dir(store, rid)
    src = Path(release.get("src_path") or (root / "src"))
    fe = Path(release.get("frontend_dist") or (root / "web_dist"))
    log_dir = root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    out_path = log_dir / f"web_{port}{'_candidate' if candidate else ''}.log"
    artifacts = str(Path(store.settings.artifacts_dir).resolve())
    data = str(Path(store.settings.data_dir).resolve())
    exe = python_exe or sys.executable
    cmd = [exe, "-m", "quantlab", "--data-dir", data, "--artifacts-dir", artifacts, "web", "--port", str(port), "--frontend-dir", str(fe)]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["QUANTLAB_BUILD_COMMIT"] = str(release.get("commit") or "")
    env["QUANTLAB_BUILD_ID"] = str(release.get("build_id") or "")
    env["QUANTLAB_BUILD_TIMESTAMP"] = str(release.get("build_timestamp") or "")
    env["QUANTLAB_DEPLOY_ID"] = rid
    env["QUANTLAB_RELEASE_DIR"] = str(root)
    env["QUANTLAB_BUILD_BRANCH"] = str(release.get("branch") or "")
    env.setdefault("QUANTLAB_RUNTIME_ENV", "deployment_local")
    if workspace_root is not None:
        env["QUANTLAB_SOURCE_ROOT"] = str(workspace_root)
    if candidate:
        env["QUANTLAB_CANDIDATE_SMOKE"] = "1"
        env["QUANTLAB_SKIP_ASSISTANT_START"] = "1"
    else:
        env.pop("QUANTLAB_CANDIDATE_SMOKE", None)
        env.pop("QUANTLAB_SKIP_ASSISTANT_START", None)
    log_fh = out_path.open("ab")
    proc = subprocess.Popen(cmd, cwd=str(root), env=env, stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True)  # noqa: S603
    log_fh.close()
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + smoke_timeout_s
    healthy = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        code, body = _http_json(base + "/healthz", timeout=2.0)
        if code == 200 and isinstance(body, dict) and body.get("status") == "ok":
            healthy = True
            break
        time.sleep(0.25)
    result: dict[str, Any] = {
        "release_id": rid, "port": port, "pid": proc.pid, "cmd": cmd,
        "log_path": str(out_path), "healthy": healthy,
        "started_at": iso_ts(), "candidate": candidate,
    }
    if not healthy:
        result["error"] = "service did not become healthy within timeout"
        with contextlib.suppress(Exception):
            proc.terminate()
            proc.wait(timeout=5)
        with contextlib.suppress(Exception):
            proc.kill()
        result["returncode"] = proc.poll()
        return result
    if smoke:
        smoke_res = smoke_check(base, expected_commit=str(release.get("commit") or ""), release_id=rid, timeout_s=smoke_timeout_s)
        result["smoke"] = smoke_res
        result["healthy"] = bool(smoke_res.get("ok"))
    return result


def smoke_check(base_url: str, *, expected_commit: str = "", release_id: str = "", timeout_s: float = 15.0) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: Any = None) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    req_timeout = max(10.0, min(60.0, float(timeout_s or 15.0)))
    code, body = _http_json(base_url + "/healthz", timeout=min(5.0, req_timeout))
    add("healthz", code == 200 and isinstance(body, dict) and body.get("status") == "ok", {"status": code})
    rt_code, rt = _http_json(base_url + "/api/v1/ops/runtime", timeout=req_timeout)
    rt_obj = rt.get("runtime") if isinstance(rt, dict) else None
    proc_commit = None
    if isinstance(rt_obj, dict):
        proc_commit = rt_obj.get("process_start_commit") or (rt_obj.get("loaded_process") or {}).get("process_start_commit")
    version_ok = rt_code == 200 and isinstance(rt_obj, dict) and (not expected_commit or proc_commit == expected_commit)
    add("runtime_identity", version_ok, {"status": rt_code, "process_start_commit": proc_commit, "expected_commit": expected_commit or None})
    if release_id and isinstance(rt_obj, dict):
        lp = rt_obj.get("loaded_process") or {}
        deploy_id = lp.get("deploy_id")
        rel = lp.get("release_dir") or ""
        matched = (deploy_id == release_id) or (Path(rel).name == release_id if rel else False)
        add("release_id_match", bool(matched), {"deploy_id": deploy_id, "release_dir_name": Path(rel).name if rel else None})
    f_code, _ = _http_json(base_url + "/api/v1/forward", timeout=req_timeout)
    add("api_forward", f_code == 200, {"status": f_code})
    # benchmark-check cold-start reads local standardized panels and can take several seconds; use the
    # full smoke timeout instead of the 5s default so a slow-but-healthy candidate is not killed.
    b_code, _ = _http_json(base_url + "/api/v1/benchmark-check", timeout=req_timeout)
    add("api_benchmark_check", b_code == 200, {"status": b_code})
    root_code = _http_status(base_url + "/", timeout=req_timeout)
    add("frontend_index", root_code == 200, {"status": root_code})
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "base_url": base_url, "checked_at": iso_ts()}


def stop_process(pid: int, *, timeout_s: float = 15.0, force_after_timeout: bool = False) -> dict[str, Any]:
    """Gracefully stop a pid ONLY if it is a verified QuantLab web server."""
    procs = {p: c for p, c in _ps_table()}
    cmd = procs.get(int(pid))
    if cmd is None:
        return {"ok": True, "pid": pid, "status": "NOT_RUNNING"}
    if not is_quantlab_web_command(cmd):
        return {"ok": False, "pid": pid, "status": "REFUSED_NON_QUANTLAB", "reason": "process command is not a QuantLab web server; never killed"}
    try:
        os.kill(int(pid), signal.SIGTERM)
    except OSError as exc:
        return {"ok": True, "pid": pid, "status": "ALREADY_EXITED", "detail": str(exc)}
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if pid not in {p for p, _ in _ps_table()}:
            return {"ok": True, "pid": pid, "status": "STOPPED_GRACEFULLY"}
        time.sleep(0.2)
    if force_after_timeout:
        with contextlib.suppress(OSError):
            os.kill(int(pid), signal.SIGKILL)
        time.sleep(0.3)
        return {"ok": pid not in {p for p, _ in _ps_table()}, "pid": pid, "status": "KILLED_AFTER_TIMEOUT"}
    return {"ok": False, "pid": pid, "status": "STOP_TIMEOUT", "reason": "graceful stop timed out; process left running (no forced kill)"}


def stop_service_on_port(store: Any, port: int, *, timeout_s: float = 15.0, force_after_timeout: bool = False) -> dict[str, Any]:
    """Stop verified QuantLab web server(s) listening on port. Refuses foreign processes."""
    owner = port_owner(port)
    if owner["foreign_process"]:
        return {"ok": False, "status": "PORT_OCCUPIED_BY_FOREIGN_PROCESS", "port": port, "reason": "port is listening but no QuantLab process owns it; refusing to touch non-QuantLab processes"}
    procs = [p for p in find_quantlab_web_processes(port=port)]
    state = load_state(store)
    cur = state.get("current") or {}
    if cur.get("pid") and cur.get("port") == port and pid_alive(cur.get("pid")) and not any(p["pid"] == cur["pid"] for p in procs):
        cmd = {pid: c for pid, c in _ps_table()}.get(int(cur["pid"]))
        # Never signal a stale state PID unless its live command is a QuantLab web server on THIS port.
        if cmd and is_quantlab_web_command(cmd) and _cmd_port(cmd) == port:
            procs.append({"pid": cur["pid"], "port": port})
    stopped: list[dict[str, Any]] = []
    for p in procs:
        stopped.append(stop_process(int(p["pid"]), timeout_s=timeout_s, force_after_timeout=force_after_timeout))
    ok = all(s.get("ok") for s in stopped)
    return {"ok": ok, "port": port, "stopped": stopped, "status": "STOPPED" if ok and stopped else ("NOT_RUNNING" if not stopped else "STOP_FAILED")}



def _extract_release_from_cmd(cmd: str) -> str | None:
    toks = cmd.split()
    for i, t in enumerate(toks):
        fe: str | None = None
        if t == "--frontend-dir" and i + 1 < len(toks):
            fe = toks[i + 1]
        elif t.startswith("--frontend-dir="):
            fe = t.split("=", 1)[1]
        if fe:
            p = Path(fe)
            cand = p.parent if p.name == "web_dist" else p
            if (cand / "release.json").exists():
                return cand.name
            # tolerate a frontend dir nested inside the release (e.g. <release>/dist)
            for anc in list(p.parents)[:3]:
                if (anc / "release.json").exists():
                    return anc.name
    return None


def rollback_target_info(store: Any, state: dict[str, Any], service: dict[str, Any] | None, port: int) -> dict[str, Any]:
    """Determine a restorable previous release for the currently running service (read-only)."""
    releases = list_releases(store)
    by_id = {str(r.get("release_id")): r for r in releases if r.get("usable", True)}
    svc = service or {}
    running = bool(svc.get("listening") and svc.get("is_quantlab"))
    cur = state.get("current") or {}
    if running:
        # 1) managed current release (the service we are about to replace)
        if cur.get("release_id") in by_id:
            return {"available": True, "release_id": cur["release_id"], "release": by_id[cur["release_id"]], "source": "managed_current_release"}
        # 2) release dir referenced by the running process command line
        for p in svc.get("quantlab_processes") or []:
            rid = _extract_release_from_cmd(str(p.get("command") or ""))
            if rid and rid in by_id:
                return {"available": True, "release_id": rid, "release": by_id[rid], "source": "running_process_release_dir"}
        # 3) deploy_id reported by a running new-code service
        code, rt = _http_json(f"http://127.0.0.1:{port}/api/v1/ops/runtime", timeout=2.0)
        if code == 200 and isinstance(rt, dict):
            rid = (((rt.get("runtime") or {}).get("loaded_process") or {}).get("deploy_id"))
            if rid and rid in by_id:
                return {"available": True, "release_id": rid, "release": by_id[rid], "source": "running_deploy_id"}
        # 4) preserved previous release (e.g. snapshot-previous for an unmanaged running service)
        prev_id = state.get("previous_release_id")
        if prev_id in by_id:
            return {"available": True, "release_id": prev_id, "release": by_id[prev_id], "source": "preserved_previous_release"}
        for r in releases:
            if r.get("usable", True) and r.get("prior_snapshot"):
                return {"available": True, "release_id": r.get("release_id"), "release": r, "source": "preserved_prior_snapshot"}
        return {"available": False, "release_id": None, "release": None, "source": None, "reason": "running service is not managed by ops and has no preserved release snapshot"}
    # nothing running: report any preserved previous/current release (rollback target informational)
    for key in (state.get("previous_release_id"), cur.get("release_id")):
        if key in by_id:
            return {"available": True, "release_id": key, "release": by_id[key], "source": "preserved_release"}
    if by_id:
        rid = next(iter(by_id))
        return {"available": True, "release_id": rid, "release": by_id[rid], "source": "preserved_release"}
    return {"available": False, "release_id": None, "release": None, "source": None, "reason": "no preserved release snapshot exists"}


def snapshot_previous_release(
    store: Any,
    *,
    commit: str,
    repo_root: Path | str | None = None,
    frontend_dist: Path | str | None = None,
    release_id: str | None = None,
    branch: str | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Snapshot a prior git commit as a preserved release (for rollback before first ops deploy).

    Uses ``git archive <commit> src configs`` (read-only on the worktree; never checkout/reset) and
    a built frontend directory (default repo/web/dist).  Dry-run by default; never changes the
    running service.
    """
    repo = Path(repo_root) if repo_root else Path(__file__).resolve().parents[3]
    from quantlab.operations.runtime_identity import _git_info

    gi = _git_info(repo)
    rid = release_id or f"rel_previous_{str(commit)[:12]}"
    fe = Path(frontend_dist) if frontend_dist else (repo / "web" / "dist")
    fe_info = frontend_build_info(fe)
    verify = subprocess.run(["git", "-C", str(repo), "cat-file", "-t", str(commit)], capture_output=True, text=True, timeout=5)
    commit_ok = verify.returncode == 0 and verify.stdout.strip() == "commit"
    base = {
        "schema": DEPLOY_SCHEMA, "action": "snapshot_previous", "dry_run": bool(dry_run), "commit": str(commit),
        "repo_root": str(repo), "release_id": rid, "frontend_dist": str(fe),
        "frontend_build_commit": fe_info.get("commit"),
        "frontend_matches_commit": bool(fe_info.get("commit") == str(commit)),
        "branch": branch or gi.get("branch"),
    }
    issues: list[str] = []
    if not commit_ok:
        issues.append(f"commit {commit!r} not found in git repository")
    if not (fe.exists() and (fe / "index.html").exists()):
        issues.append(f"frontend dist not found or missing index.html: {fe}")
    base["hard_issues"] = issues
    if issues:
        base["status"] = "BLOCKED"
        return base
    if dry_run:
        base["status"] = "DRY_RUN_OK"
        base["would_create_release_id"] = rid
        base["system_modified"] = False
        return base
    tmpdir = Path(tempfile.mkdtemp(prefix="quantlab_prev_snapshot_"))
    try:
        r = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", str(commit), "src", "configs"], capture_output=True, timeout=30)
        if r.returncode != 0:
            base["status"] = "FAILED_GIT_ARCHIVE"
            base["error"] = r.stderr.decode("utf-8", errors="replace")[-300:]
            return base
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tf:
            for member in tf.getmembers():
                name = Path(member.name)
                if name.is_absolute() or ".." in name.parts or (name.parts and name.parts[0] not in ("src", "configs")):
                    base["status"] = "FAILED_UNSAFE_ARCHIVE"
                    base["error"] = f"unexpected archive member {member.name}"
                    return base
            tf.extractall(tmpdir)  # noqa: S202 - validated members above
        ts = iso_ts()
        meta = create_release(
            store, repo_root=tmpdir, commit=str(commit), branch=branch or gi.get("branch"), dirty=False,
            frontend_dist=fe, build_timestamp=ts, build_id=None, release_id=rid,
            python_version=sys.version.split()[0], record_build_info=False,
        )
        meta["source_repo"] = str(repo)
        meta["prior_snapshot"] = True
        meta["frontend_build_commit"] = fe_info.get("commit")
        meta["frontend_matches_commit"] = bool(fe_info.get("commit") == str(commit))
        if not meta["frontend_matches_commit"]:
            meta["warning"] = "frontend build-info commit differs from snapshot commit; rollback will serve this frontend bundle with the previous backend"
        atomic_write_text(release_dir(store, rid) / "release.json", json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
        state = load_state(store)
        state["previous_release_id"] = rid
        save_state(store, state)
        append_history(store, {"action": "snapshot_previous", "status": "CREATED", "release_id": rid, "commit": str(commit), "frontend_matches_commit": meta["frontend_matches_commit"]})
        base.update({
            "status": "CREATED", "release": meta, "release_id": rid, "system_modified": True,
            "state_previous_release_id": rid, "frontend_matches_commit": meta["frontend_matches_commit"],
            "warning": meta.get("warning"),
        })
        return base
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)



# ---------------------------------------------------------------- deploy
def _check_summary(checks: dict[str, Any]) -> dict[str, Any]:
    return checks


def deploy(
    store: Any,
    *,
    repo_root: Path | str | None = None,
    port: int = 8787,
    dry_run: bool = True,
    allow_dirty: bool = False,
    skip_frontend_build: bool = False,
    frontend_dist: Path | str | None = None,
    frontend_builder: Any = None,
    python_exe: str | None = None,
    candidate_port: int | None = None,
    stop_timeout_s: float = 15.0,
    smoke_timeout_s: float = 30.0,
    workspace_root: Path | str | None = None,
    allow_no_rollback: bool = False,
) -> dict[str, Any]:
    """Deploy the current workspace code to a local QuantLab web service.

    ``dry_run=True`` performs all read-only checks (no directories/files created) and
    returns the plan without changing anything.  Actual deployment builds the
    frontend, snapshots an immutable release, smoke-tests a candidate on an isolated
    port, re-checks active jobs, gracefully replaces the service on ``port``, verifies
    it, and rolls back to the preserved previous release on failure **when one is
    available**.  If an unmanaged service is running with no restorable previous
    release, deploy refuses unless the caller explicitly passes
    ``allow_no_rollback=True`` (CLI ``--accept-no-rollback``) and the failure result is
    reported as ``FAILED_NO_ROLLBACK_AVAILABLE`` (never claimed as rolled back).
    """
    repo = Path(repo_root) if repo_root else Path(__file__).resolve().parents[3]
    ws_root = Path(workspace_root) if workspace_root else repo
    lock = DeployLock(lock_path(store))
    locked = load_state(store)  # read state before lock is held
    checks: dict[str, Any] = {
        "git": check_git_workspace(repo, allow_dirty=allow_dirty),
        "active_jobs": check_active_jobs(store),
        "config_db": check_config_db_compatibility(store),
        "backup": check_backup(store),
        "service": port_owner(port),
        "lock": lock_status(store),
    }
    hard_issues: list[str] = []
    warnings: list[str] = []
    hard_issues += checks["git"]["issues"]
    hard_issues += checks["active_jobs"].get("issues", [])
    hard_issues += checks["config_db"].get("issues", [])
    if checks["service"]["foreign_process"]:
        hard_issues.append(f"port {port} is occupied by a non-QuantLab process")
    if checks["lock"].get("locked"):
        hard_issues.append("another deploy holds the deploy lock")
    for w in checks["git"].get("warnings", []):
        warnings.append(w)
    for issue in checks["backup"].get("issues", []):
        warnings.append(issue)
    rb_target = rollback_target_info(store, locked, checks["service"], port)
    running_quantlab = bool(checks["service"].get("listening") and checks["service"].get("is_quantlab"))
    if running_quantlab and not rb_target.get("available"):
        msg = (
            f"running unmanaged QuantLab service on port {port} has no restorable previous release; "
            "automatic rollback is unavailable. Snapshot the previous build first "
            "(`quantlab ops snapshot-previous --commit <rev> --frontend-dist <dist> --apply --json`) "
            "or pass --accept-no-rollback to proceed explicitly (failure then leaves the service stopped)"
        )
        if allow_no_rollback:
            warnings.append("explicit --accept-no-rollback: " + msg)
        else:
            hard_issues.append(msg)
    elif not running_quantlab and not rb_target.get("available"):
        warnings.append("no preserved previous release and no running service on target port; if the new service fails to start nothing remains to restore")
    commit = checks["git"].get("commit") or ""
    plan = {
        "schema": DEPLOY_SCHEMA,
        "action": "deploy",
        "dry_run": bool(dry_run),
        "port": port,
        "candidate_port": candidate_port,
        "commit": commit,
        "branch": checks["git"].get("branch"),
        "dirty": checks["git"].get("dirty"),
        "allow_dirty": allow_dirty,
        "repo_root": str(repo),
        "current": locked.get("current"),
        "previous_release_id": locked.get("previous_release_id"),
        "allow_no_rollback": allow_no_rollback,
        "rollback_target": {k: rb_target.get(k) for k in ("available", "release_id", "source", "reason")},
        "checks": checks,
        "hard_issues": hard_issues,
        "warnings": warnings,
        "steps": [
            "verify git workspace / dependencies / config-db compatibility / backup / active jobs",
            "build frontend bundle (`npm run build`) unless --skip-frontend-build or --frontend-dist",
            "snapshot immutable release under artifacts/deployments/releases/<release_id>",
            "start candidate on isolated port and smoke-test /healthz, /api/v1/ops/runtime, /api/v1/forward, /api/v1/benchmark-check, /",
            "gracefully stop previous QuantLab web service on target port (SIGTERM + timeout; never non-QuantLab)",
            "re-check active jobs / daily lock immediately before switching",
            "start new release on target port; verify backend/frontend version consistency and key APIs",
            "record deployment result; on failure stop candidate and restore the preserved previous release when available",
        ],
    }
    if dry_run:
        plan["status"] = "DRY_RUN_BLOCKED" if hard_issues else "DRY_RUN_OK"
        plan["would_deploy"] = not hard_issues
        return plan
    if hard_issues:
        append_history(store, {"action": "deploy", "status": "BLOCKED", "commit": commit, "port": port, "issues": hard_issues})
        plan["status"] = "BLOCKED"
        return plan
    if not lock.acquire():
        plan["status"] = "BLOCKED"
        plan["hard_issues"] = ["deploy lock held by another process"]
        return plan
    try:
        # 1. frontend build (unless provided / skipped)
        if frontend_dist is not None:
            fe_dist = Path(frontend_dist)
            fe_info = frontend_build_info(fe_dist)
            build_res = {"ok": (fe_dist / "index.html").exists(), "dist": str(fe_dist), "provided": True}
        elif skip_frontend_build:
            fe_dist = repo / "web" / "dist"
            build_res = {"ok": (fe_dist / "index.html").exists(), "dist": str(fe_dist), "skipped": True}
        else:
            builder = frontend_builder or build_frontend
            build_res = builder(repo / "web")
            fe_dist = Path(build_res.get("dist") or (repo / "web" / "dist"))
        if not build_res.get("ok"):
            plan["status"] = "FAILED_FRONTEND_BUILD"
            plan["frontend_build"] = build_res
            plan["deployment_result"] = "NOT_DEPLOYED"
            append_history(store, {"action": "deploy", "status": "FAILED_FRONTEND_BUILD", "commit": commit, "port": port, "error": build_res.get("error")})
            return plan
        # write build-info into the workspace dist so frontend identity is recorded
        ts = iso_ts()
        fe_info = write_build_metadata(
            commit=commit, branch=checks["git"].get("branch"), dirty=checks["git"].get("dirty"),
            build_timestamp=ts, frontend_dir=fe_dist,
        )
        plan["frontend_build"] = {k: build_res.get(k) for k in ("ok", "dist", "provided", "skipped")} | {"build_id": fe_info["build_id"]}
        # 2. release snapshot
        try:
            release = create_release(
                store, repo_root=repo, commit=commit, branch=checks["git"].get("branch"),
                dirty=checks["git"].get("dirty"), frontend_dist=fe_dist, build_timestamp=ts,
                build_id=fe_info["build_id"], python_version=sys.version.split()[0],
            )
        except Exception as exc:  # noqa: BLE001
            plan["status"] = "FAILED_RELEASE_SNAPSHOT"
            plan["error"] = f"{type(exc).__name__}: {exc}"
            append_history(store, {"action": "deploy", "status": "FAILED_RELEASE_SNAPSHOT", "commit": commit, "port": port, "error": plan["error"]})
            return plan
        rid = release["release_id"]
        plan["release"] = release
        # 2b. idempotent redeploy: same deterministic release already current and healthy -> no-op
        cur_state = load_state(store)
        cur_entry = cur_state.get("current") or {}
        if cur_entry.get("release_id") == rid and cur_entry.get("pid") and pid_alive(cur_entry.get("pid")):
            owner_now = port_owner(port)
            if owner_now.get("listening") and owner_now.get("is_quantlab"):
                sm = smoke_check(f"http://127.0.0.1:{port}", expected_commit=commit, release_id=rid, timeout_s=max(5.0, smoke_timeout_s / 2))
                if sm.get("ok"):
                    plan["status"] = "DEPLOYED"
                    plan["deployment_result"] = "UNCHANGED_ALREADY_DEPLOYED"
                    plan["idempotent_noop"] = True
                    plan["release_id"] = rid
                    plan["service_pid"] = cur_entry.get("pid")
                    append_history(store, {"action": "deploy", "status": "DEPLOYED", "deployment_result": "UNCHANGED_ALREADY_DEPLOYED", "release_id": rid, "commit": commit, "port": port, "pid": cur_entry.get("pid")})
                    return plan
        # 3. candidate smoke on isolated port
        cport = candidate_port or choose_free_port()
        cand = start_release_service(
            store, release, port=cport, python_exe=python_exe, smoke=True,
            smoke_timeout_s=smoke_timeout_s, candidate=True, workspace_root=ws_root,
        )
        plan["candidate"] = {k: cand.get(k) for k in ("release_id", "port", "pid", "healthy", "smoke", "error", "log_path")}
        if not cand.get("healthy"):
            with contextlib.suppress(Exception):
                stop_process(int(cand["pid"]), timeout_s=5.0, force_after_timeout=True)
            plan["status"] = "FAILED_CANDIDATE_SMOKE"
            plan["deployment_result"] = "PREVIOUS_SERVICE_UNCHANGED"
            append_history(store, {"action": "deploy", "status": "FAILED_CANDIDATE_SMOKE", "release_id": rid, "commit": commit, "port": port, "smoke": cand.get("smoke"), "error": cand.get("error")})
            return plan
        # candidate verified — stop it before touching production port
        with contextlib.suppress(Exception):
            stop_process(int(cand["pid"]), timeout_s=5.0, force_after_timeout=True)
        # re-check active jobs / daily lock immediately before switching (jobs may have started during build/smoke)
        recheck = check_active_jobs(store)
        plan["active_jobs_recheck"] = recheck
        if not recheck.get("ok"):
            plan["status"] = "BLOCKED_ACTIVE_JOBS"
            plan["deployment_result"] = "PREVIOUS_SERVICE_UNCHANGED"
            plan["hard_issues"] = list(plan.get("hard_issues") or []) + list(recheck.get("issues") or [])
            append_history(store, {"action": "deploy", "status": "BLOCKED_ACTIVE_JOBS", "release_id": rid, "commit": commit, "port": port, "issues": recheck.get("issues")})
            return plan
        # 4. graceful switch
        prev_state = load_state(store)
        prev_current = prev_state.get("current") or {}
        prev_release = None
        if prev_current.get("release_id"):
            prev_meta_p = release_dir(store, str(prev_current["release_id"])) / "release.json"
            if prev_meta_p.exists():
                with contextlib.suppress(Exception):
                    prev_release = json.loads(prev_meta_p.read_text(encoding="utf-8"))
        if prev_release is None:
            rb_now = rollback_target_info(store, prev_state, port_owner(port), port)
            prev_release = rb_now.get("release") if rb_now.get("available") else None
        plan["rollback_planned_to"] = (prev_release or {}).get("release_id")
        stop_res = stop_service_on_port(store, port, timeout_s=stop_timeout_s)
        plan["stop_previous"] = stop_res
        if not stop_res.get("ok"):
            plan["status"] = "FAILED_STOP_PREVIOUS"
            plan["deployment_result"] = "PREVIOUS_SERVICE_UNCHANGED"
            append_history(store, {"action": "deploy", "status": "FAILED_STOP_PREVIOUS", "release_id": rid, "commit": commit, "port": port, "stop": stop_res})
            return plan
        new_svc = start_release_service(
            store, release, port=port, python_exe=python_exe, smoke=True,
            smoke_timeout_s=smoke_timeout_s, candidate=False, workspace_root=ws_root,
        )
        plan["service"] = {k: new_svc.get(k) for k in ("release_id", "port", "pid", "healthy", "smoke", "error", "log_path")}
        if not new_svc.get("healthy"):
            with contextlib.suppress(Exception):
                stop_process(int(new_svc["pid"]), timeout_s=5.0, force_after_timeout=True)
            # rollback to previous release if available
            rb = _restore_previous(store, prev_release, port=port, python_exe=python_exe, smoke_timeout_s=smoke_timeout_s, workspace_root=ws_root) if prev_release else {"ok": False, "status": "NO_PREVIOUS_RELEASE", "rollback_available": False}
            plan["rollback"] = rb
            plan["rollback_available"] = bool(prev_release)
            plan["status"] = "FAILED_ROLLED_BACK" if rb.get("ok") else "FAILED_ROLLBACK_UNAVAILABLE"
            plan["deployment_result"] = "ROLLED_BACK" if rb.get("ok") else ("FAILED_NO_ROLLBACK_AVAILABLE" if not prev_release else "FAILED_ROLLBACK_START_FAILED")
            append_history(store, {"action": "deploy", "status": plan["status"], "release_id": rid, "commit": commit, "port": port, "rollback": rb.get("status"), "rolled_back_to": (rb.get("release") or {}).get("release_id") if rb.get("ok") else None, "error": new_svc.get("error")})
            return plan
        # 5. record success
        now = iso_ts()
        used = [r for r in list_releases(store) if r.get("usable", True) and r.get("release_id") != rid]
        state = {
            "current": {
                "release_id": rid, "commit": commit, "branch": checks["git"].get("branch"),
                "build_id": release.get("build_id"), "port": port, "pid": new_svc.get("pid"),
                "started_at": now, "log_path": new_svc.get("log_path"),
            },
            "previous_release_id": (prev_release or {}).get("release_id") or (used[0]["release_id"] if used else None),
            "last_deploy": {"release_id": rid, "commit": commit, "at": now, "status": "DEPLOYED", "previous_release_id": (prev_release or {}).get("release_id"), "rollback_available": bool(prev_release)},
        }
        save_state(store, state)
        plan["status"] = "DEPLOYED"
        plan["deployment_result"] = "SUCCESS"
        plan["release_id"] = rid
        plan["service_pid"] = new_svc.get("pid")
        plan["rollback_available"] = bool(prev_release)
        append_history(store, {"action": "deploy", "status": "DEPLOYED", "release_id": rid, "commit": commit, "port": port, "pid": new_svc.get("pid"), "previous_release_id": state["previous_release_id"], "build_id": release.get("build_id"), "rollback_available": bool(prev_release)})
        return plan
    finally:
        lock.release()


def _restore_previous(
    store: Any, prev_release: dict[str, Any] | None, *, port: int, python_exe: str | None = None,
    smoke_timeout_s: float = 30.0, workspace_root: Path | str | None = None,
) -> dict[str, Any]:
    if not prev_release or not prev_release.get("release_id"):
        return {"ok": False, "status": "NO_PREVIOUS_RELEASE"}
    rid = str(prev_release["release_id"])
    root = release_dir(store, rid)
    if not root.exists() or not (root / "release.json").exists():
        return {"ok": False, "status": "PREVIOUS_RELEASE_MISSING", "release_id": rid}
    ws_root = workspace_root or prev_release.get("source_repo") or Path(__file__).resolve().parents[3]
    svc = start_release_service(
        store, prev_release, port=port, python_exe=python_exe, smoke=True,
        smoke_timeout_s=smoke_timeout_s, candidate=False, workspace_root=ws_root,
    )
    if svc.get("healthy"):
        state = load_state(store)
        state["current"] = {
            "release_id": rid, "commit": prev_release.get("commit"), "branch": prev_release.get("branch"),
            "build_id": prev_release.get("build_id"), "port": port, "pid": svc.get("pid"),
            "started_at": iso_ts(), "log_path": svc.get("log_path"), "restored_rollback": True,
        }
        state.setdefault("last_deploy", {})["rollback_at"] = iso_ts()
        save_state(store, state)
        return {"ok": True, "status": "RESTORED_PREVIOUS_RELEASE", "release_id": rid, "pid": svc.get("pid"), "service": {k: svc.get(k) for k in ("healthy", "smoke")}}
    return {"ok": False, "status": "PREVIOUS_RELEASE_START_FAILED", "release_id": rid, "service": {k: svc.get(k) for k in ("healthy", "smoke", "error")}}


def rollback(store: Any, *, port: int = 8787, dry_run: bool = True, to_release: str | None = None, python_exe: str | None = None, stop_timeout_s: float = 15.0, smoke_timeout_s: float = 30.0, workspace_root: Path | str | None = None) -> dict[str, Any]:
    """Rollback to the previous usable preserved release (no git reset)."""
    state = load_state(store)
    cur = state.get("current") or {}
    target_id = to_release or state.get("previous_release_id")
    releases = list_releases(store)
    target = next((r for r in releases if r.get("release_id") == target_id and r.get("usable", True)), None)
    if target is None:
        within = releases if (cur.get("release_id") or to_release) else []
        usable = [r for r in within if r.get("release_id") != cur.get("release_id") and r.get("usable", True)]
        target = usable[0] if usable else None
    lock = DeployLock(lock_path(store))
    jobs = check_active_jobs(store)
    plan: dict[str, Any] = {
        "schema": DEPLOY_SCHEMA,
        "action": "rollback",
        "dry_run": bool(dry_run),
        "port": port,
        "current_release_id": cur.get("release_id"),
        "target_release": target,
        "active_jobs": jobs,
        "available_releases": [{"release_id": r.get("release_id"), "commit": r.get("commit"), "created_at": r.get("created_at"), "usable": r.get("usable", True)} for r in releases],
        "lock": lock_status(store),
    }
    if target is None:
        plan["status"] = "NO_USABLE_PREVIOUS_RELEASE"
        return plan
    if dry_run:
        reasons: list[str] = []
        if plan["lock"].get("locked"):
            reasons.append("deploy lock held")
        reasons.extend(jobs.get("issues") or [])
        plan["status"] = "DRY_RUN_BLOCKED" if reasons else "DRY_RUN_OK"
        plan["blocked_reasons"] = reasons
        plan["would_rollback_to"] = target.get("release_id")
        return plan
    if plan["lock"].get("locked"):
        plan["status"] = "BLOCKED"
        plan["reason"] = "deploy lock held"
        return plan
    if not jobs.get("ok"):
        plan["status"] = "BLOCKED_ACTIVE_JOBS"
        plan["blocked_reasons"] = jobs.get("issues") or []
        return plan
    if not lock.acquire():
        plan["status"] = "BLOCKED"
        plan["reason"] = "deploy lock held"
        return plan
    try:
        jobs_recheck = check_active_jobs(store)
        plan["active_jobs_recheck"] = jobs_recheck
        if not jobs_recheck.get("ok"):
            plan["status"] = "BLOCKED_ACTIVE_JOBS"
            plan["blocked_reasons"] = jobs_recheck.get("issues") or []
            return plan
        stop_res = stop_service_on_port(store, port, timeout_s=stop_timeout_s)
        plan["stop_current"] = stop_res
        if not stop_res.get("ok"):
            plan["status"] = "FAILED_STOP_CURRENT"
            append_history(store, {"action": "rollback", "status": "FAILED_STOP_CURRENT", "port": port})
            return plan
        res = _restore_previous(store, target, port=port, python_exe=python_exe, smoke_timeout_s=smoke_timeout_s, workspace_root=workspace_root)
        plan["result"] = res
        new_state = load_state(store)
        prev_of_target = next((r for r in releases if r.get("release_id") not in (cur.get("release_id"), target.get("release_id")) and r.get("usable", True)), None)
        new_state["previous_release_id"] = prev_of_target.get("release_id") if prev_of_target else (cur.get("release_id") if cur.get("release_id") and cur.get("release_id") != target.get("release_id") else None)
        new_state["last_deploy"] = {**(new_state.get("last_deploy") or {}), "rollback_at": iso_ts(), "rolled_back_to": target.get("release_id"), "rolled_back_from": cur.get("release_id")}
        save_state(store, new_state)
        plan["status"] = "ROLLED_BACK" if res.get("ok") else "ROLLBACK_FAILED"
        plan["release_id"] = target.get("release_id")
        append_history(store, {"action": "rollback", "status": plan["status"], "from": cur.get("release_id"), "to": target.get("release_id"), "port": port, "ok": res.get("ok")})
        return plan
    finally:
        lock.release()


def restart(store: Any, *, port: int = 8787, dry_run: bool = True, python_exe: str | None = None, stop_timeout_s: float = 15.0, smoke_timeout_s: float = 30.0, workspace_root: Path | str | None = None) -> dict[str, Any]:
    """Restart the currently deployed release (or refuse if none is recorded)."""
    state = load_state(store)
    cur = state.get("current") or {}
    rid = cur.get("release_id")
    target = next((r for r in list_releases(store) if r.get("release_id") == rid), None) if rid else None
    jobs_static = check_active_jobs(store)
    plan: dict[str, Any] = {
        "schema": DEPLOY_SCHEMA, "action": "restart", "dry_run": bool(dry_run), "port": port,
        "current": cur, "target_release": target, "lock": lock_status(store), "active_jobs": jobs_static,
    }
    if target is None:
        plan["status"] = "NO_CURRENT_RELEASE"
        return plan
    if dry_run:
        reasons: list[str] = []
        if plan["lock"].get("locked"):
            reasons.append("deploy lock held")
        reasons.extend(jobs_static.get("issues") or [])
        plan["status"] = "DRY_RUN_BLOCKED" if reasons else "DRY_RUN_OK"
        plan["blocked_reasons"] = reasons
        return plan
    lock = DeployLock(lock_path(store))
    if not lock.acquire():
        plan["status"] = "BLOCKED"
        return plan
    try:
        jobs = check_active_jobs(store)
        if not jobs.get("ok"):
            plan["status"] = "BLOCKED_ACTIVE_JOBS"
            plan["active_jobs"] = jobs
            return plan
        stop_res = stop_service_on_port(store, port, timeout_s=stop_timeout_s)
        plan["stop"] = stop_res
        if not stop_res.get("ok"):
            plan["status"] = "FAILED_STOP"
            return plan
        ws_root = workspace_root or target.get("source_repo") or Path(__file__).resolve().parents[3]
        start_res = start_release_service(store, target, port=port, python_exe=python_exe, smoke=True, smoke_timeout_s=smoke_timeout_s, workspace_root=ws_root)
        plan["start"] = {k: start_res.get(k) for k in ("healthy", "pid", "smoke", "error")}
        if start_res.get("healthy"):
            state["current"] = {**cur, "pid": start_res.get("pid"), "started_at": iso_ts(), "log_path": start_res.get("log_path")}
            state.setdefault("last_deploy", {})["restart_at"] = iso_ts()
            save_state(store, state)
            plan["status"] = "RESTARTED"
            plan["pid"] = start_res.get("pid")
        else:
            plan["status"] = "FAILED_START"
        append_history(store, {"action": "restart", "status": plan["status"], "release_id": target.get("release_id"), "port": port})
        return plan
    finally:
        lock.release()


def verify(store: Any, *, port: int = 8787, frontend_dir: Path | str | None = None, base_url: str | None = None) -> dict[str, Any]:
    """Verify running service identity, frontend/backend consistency and key APIs."""
    if base_url:
        code, rt = _http_json(base_url.rstrip("/") + "/api/v1/ops/runtime")
        smoke = smoke_check(base_url.rstrip("/"), expected_commit="", timeout_s=10.0)
        rt_obj = rt.get("runtime") if isinstance(rt, dict) else None
        return {"schema": DEPLOY_SCHEMA, "action": "verify", "base_url": base_url, "reachable": code == 200, "runtime": rt_obj, "smoke": smoke, "ok": bool(code == 200 and smoke.get("ok"))}
    owner = port_owner(port)
    base = f"http://127.0.0.1:{port}"
    reachable = False
    runtime_remote = None
    smoke = None
    if owner["listening"]:
        code, rt = _http_json(base + "/api/v1/ops/runtime")
        reachable = code == 200
        runtime_remote = rt.get("runtime") if isinstance(rt, dict) else None
        smoke = smoke_check(base, expected_commit="", timeout_s=10.0) if reachable else None
    local_identity = compute_runtime_identity(store, frontend_dir=frontend_dir or os.environ.get("QUANTLAB_WEB_FRONTEND_DIR"))
    checks = {
        "service_listening": owner["listening"],
        "service_is_quantlab": owner["is_quantlab"] if owner["listening"] else None,
        "runtime_api_reachable": reachable,
        "local_runtime_consistency": local_identity.get("consistency_state"),
        "local_consistent": local_identity.get("consistency_state") == "CONSISTENT",
        "smoke_ok": bool(smoke and smoke.get("ok")),
    }
    ok = bool(reachable and smoke and smoke.get("ok") and owner["is_quantlab"]) if owner["listening"] else False
    return {
        "schema": DEPLOY_SCHEMA, "action": "verify", "port": port, "base_url": base,
        "checks": checks, "runtime_remote": runtime_remote, "runtime_local": local_identity,
        "smoke": smoke, "ok": ok,
    }


def status(store: Any, *, port: int | None = None, frontend_dir: Path | str | None = None) -> dict[str, Any]:
    state = load_state(store)
    cur = state.get("current") or {}
    target_port = int(port or cur.get("port") or 8787)
    owner = port_owner(target_port)
    pid = cur.get("pid") if cur.get("port") in (None, target_port) else None
    alive = pid_alive(pid)
    identity = compute_runtime_identity(store, frontend_dir=frontend_dir or os.environ.get("QUANTLAB_WEB_FRONTEND_DIR"))
    remote = None
    if owner["listening"]:
        code, rt = _http_json(f"http://127.0.0.1:{target_port}/api/v1/ops/runtime", timeout=2.0)
        if code == 200 and isinstance(rt, dict):
            remote = rt.get("runtime")
    return {
        "schema": DEPLOY_SCHEMA,
        "deployment_root": str(deployment_root(store)),
        "port": target_port,
        "current": cur,
        "current_pid_alive": alive,
        "previous_release_id": state.get("previous_release_id"),
        "last_deploy": state.get("last_deploy"),
        "lock": lock_status(store),
        "releases": [{"release_id": r.get("release_id"), "commit": r.get("commit"), "created_at": r.get("created_at"), "usable": r.get("usable", True), "dirty": r.get("dirty")} for r in list_releases(store)],
        "service": owner,
        "processes": find_quantlab_web_processes(port=target_port),
        "runtime_remote": remote,
        "runtime_local": {
            k: identity.get(k) for k in (
                "code_version", "process_start_commit", "process_start_time", "process_id", "source_head_commit",
                "frontend_build_commit", "consistency_state", "restart_required", "warnings", "build_id",
                "data_version", "execution_model_version", "last_daily_run_commit", "last_daily_run_code_source",
            )
        },
    }


def doctor(store: Any, *, port: int | None = None, frontend_dir: Path | str | None = None, repo_root: Path | str | None = None) -> dict[str, Any]:
    repo = Path(repo_root) if repo_root else Path(__file__).resolve().parents[3]
    st = status(store, port=port, frontend_dir=frontend_dir)
    git = check_git_workspace(repo, allow_dirty=True)
    identity = compute_runtime_identity(store, frontend_dir=frontend_dir or os.environ.get("QUANTLAB_WEB_FRONTEND_DIR"))
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: Any = None, severity: str = "ERROR") -> None:
        checks.append({"check": name, "ok": bool(ok), "severity": "OK" if ok else severity, "detail": detail})

    add("git_repository", bool(git.get("commit")), {"commit": git.get("commit"), "branch": git.get("branch"), "dirty": git.get("dirty")})
    add("runtime_identity_known", identity.get("consistency_state") != "UNKNOWN", {"state": identity.get("consistency_state"), "warnings": identity.get("warnings")}, severity="WARN")
    add("runtime_consistent", identity.get("consistency_state") == "CONSISTENT", {"state": identity.get("consistency_state"), "process_start_commit": identity.get("process_start_commit"), "source_head_commit": identity.get("source_head_commit"), "frontend_build_commit": identity.get("frontend_build_commit")}, severity="WARN")
    add("deployment_state_present", st.get("current") is not None, st.get("current"), severity="WARN")
    add("port_listening", bool((st.get("service") or {}).get("listening")), st.get("service"), severity="WARN")
    add("service_is_quantlab", bool((st.get("service") or {}).get("is_quantlab")) if (st.get("service") or {}).get("listening") else None, {"foreign_process": (st.get("service") or {}).get("foreign_process")}, severity="WARN")
    add("deploy_lock_free", not (st.get("lock") or {}).get("locked"), st.get("lock"), severity="WARN")
    jobs = check_active_jobs(store)
    add("no_active_jobs", bool(jobs.get("ok")), {"active_jobs": len(jobs.get("active_jobs") or []), "daily_lock": (jobs.get("daily_lock") or {}).get("locked")}, severity="WARN")
    cfg = check_config_db_compatibility(store)
    add("config_db_compatible", bool(cfg.get("ok")), cfg.get("issues"), severity="WARN")
    backup = check_backup(store)
    add("backup_present", bool(backup.get("ok")), (backup.get("latest_backup") or {}).get("backup_id"), severity="WARN")
    errors = [c for c in checks if not c["ok"] and c["severity"] == "ERROR"]
    warns = [c for c in checks if not c["ok"] and c["severity"] == "WARN"]
    return {
        "schema": DEPLOY_SCHEMA, "action": "doctor", "ok": not errors,
        "checks": checks, "n_checks": len(checks), "n_failed": len(errors), "n_errors": len(errors),
        "n_warnings": len(warns), "warning_checks": [c["check"] for c in warns],
        "status": st, "runtime_identity": identity,
    }


__all__ = [
    "DEPLOY_SCHEMA", "DeployLock", "deployment_root", "list_releases", "load_state", "save_state",
    "check_git_workspace", "check_active_jobs", "check_config_db_compatibility", "check_backup",
    "build_frontend", "create_release", "start_release_service", "smoke_check", "stop_process",
    "stop_service_on_port", "find_quantlab_web_processes", "port_owner", "deploy", "rollback",
    "restart", "verify", "status", "doctor", "choose_free_port", "is_quantlab_web_command",
    "rollback_target_info", "snapshot_previous_release", "source_fingerprint", "frontend_fingerprint",
]
