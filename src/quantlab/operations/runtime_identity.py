"""Unified runtime identity for QuantLab (Phase 8.3.2).

The loaded process identity is captured **once at process start** (module import
time).  Git HEAD is *not* re-read lazily on every health request: doing so would
make an old running process impersonate newer code on disk.  Instead we keep
three concepts strictly separate:

* ``process_start_commit`` — code version captured when this process started;
* ``source_head_commit`` — current ``git rev-parse HEAD`` on disk (source tree);
* ``frontend_build_commit`` — commit recorded when the frontend bundle was built.

Consistency states
------------------
``CONSISTENT``           loaded process == source HEAD and frontend build matches.
``SOURCE_AHEAD``         source HEAD is ahead of the loaded process (commits exist
                         on disk that the running process has not loaded yet).
``RESTART_REQUIRED``     the working tree was modified after process start, or a
                         candidate deployment is waiting; restart to load it.
``FRONTEND_OUTDATED``    backend matches source but the built frontend bundle does
                         not match the source/built backend commit.
``MIXED_VERSION_RISK``   process commit and source HEAD diverged (branch switch,
                         rebase) — lazy imports could mix code versions.
``UNKNOWN``              version could not be determined (e.g. no git metadata).

Historical runs (a task recorded days ago under an older commit) are historical
facts and are reported as ``UNKNOWN``/``INFERRED`` with evidence — never as a
current fault and never retroactively fabricated.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from quantlab.paper.util import atomic_write_text, iso_ts

BUILD_SCHEMA = "quantlab.build_info.v1"
RUNTIME_IDENTITY_SCHEMA = "quantlab.runtime_identity.v1"

CONSISTENCY_STATES = (
    "CONSISTENT", "SOURCE_AHEAD", "RESTART_REQUIRED", "FRONTEND_OUTDATED",
    "MIXED_VERSION_RISK", "UNKNOWN",
)

EXECUTION_MODEL_VERSION = "THEORETICAL_OPEN_V2"


def _repo_root() -> Path:
    # A deployed release copy is not a git repo: QUANTLAB_SOURCE_ROOT points at the
    # source workspace whose Git HEAD is compared against the loaded release.
    env_root = os.environ.get("QUANTLAB_SOURCE_ROOT")
    if env_root:
        return Path(env_root)
    # src/quantlab/operations/runtime_identity.py -> repo root is 3 parents up
    return Path(__file__).resolve().parents[3]


def _git(repo: Path | str, args: list[str], *, timeout: float = 3.0) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=timeout,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def _git_info(repo: Path | str) -> dict[str, Any]:
    repo_p = Path(repo)
    commit = _git(repo_p, ["rev-parse", "HEAD"])
    branch = _git(repo_p, ["rev-parse", "--abbrev-ref", "HEAD"])
    status = _git(repo_p, ["status", "--porcelain"])
    dirty = bool(status) if status is not None else None
    dirty_fp = hashlib.sha256(status.encode("utf-8")).hexdigest()[:16] if status else None
    return {
        "commit": commit,
        "branch": branch if branch and branch != "HEAD" else None,
        "detached": branch == "HEAD",
        "dirty": dirty,
        "dirty_fingerprint": dirty_fp,
    }


def _is_ancestor(repo: Path | str, ancestor: str | None, descendant: str | None) -> bool | None:
    if not ancestor or not descendant:
        return None
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "merge-base", "--is-ancestor", ancestor, descendant],
            capture_output=True, timeout=3.0,
        )
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return None


def _package_version() -> str:
    try:
        import quantlab

        return str(quantlab.__version__)
    except Exception:  # noqa: BLE001
        return "unknown"


def _process_start_iso() -> tuple[str, str]:
    """Real OS process start time (captured once at process startup, never at first request)."""
    override = os.environ.get("QUANTLAB_PROCESS_START_TIME")
    if override:
        return override, "ENV_OVERRIDE"
    try:
        env = dict(os.environ)
        env["LC_ALL"] = "C"
        r = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(os.getpid())],
            capture_output=True, text=True, timeout=3.0, env=env,
        )
        raw = (r.stdout or "").strip()
        if r.returncode == 0 and raw:
            parsed = dt.datetime.strptime(" ".join(raw.split()), "%a %b %d %H:%M:%S %Y")
            local = parsed.astimezone()
            utc = local.astimezone(dt.UTC)
            return iso_ts(utc), "OS_PROCESS_START"
    except Exception:  # noqa: BLE001
        pass
    return iso_ts(), "CAPTURE_TIME"


_PROCESS_IDENTITY: dict[str, Any] | None = None


def _build_process_identity() -> dict[str, Any]:
    repo = _repo_root()
    gi = _git_info(repo)
    env_commit = os.environ.get("QUANTLAB_BUILD_COMMIT")
    env_branch = os.environ.get("QUANTLAB_BUILD_BRANCH")
    # Deployed release: the release was built from QUANTLAB_BUILD_COMMIT (explicit);
    # a source checkout: the commit captured at process startup.
    commit = env_commit or gi["commit"]
    started, started_source = _process_start_iso()
    build_commit = env_commit or commit
    build_timestamp = os.environ.get("QUANTLAB_BUILD_TIMESTAMP")
    build_id = os.environ.get("QUANTLAB_BUILD_ID") or ((f"{commit[:12]}-{build_timestamp}" if build_timestamp else f"{commit[:12]}-src") if commit else "unknown")
    env_name = os.environ.get("QUANTLAB_RUNTIME_ENV") or "local"
    branch = env_branch or gi["branch"]
    return {
        "captured_at": iso_ts(),
        "process_start_time": started,
        "process_start_time_source": started_source,
        "process_id": os.getpid(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.system(),
        "executable": sys.executable,
        "runtime_environment": env_name,
        "repo_root": str(repo),
        "package_version": _package_version(),
        "process_start_commit": commit,
        "process_start_branch": branch,
        "process_start_detached": (not branch) if env_branch else gi["detached"],
        "process_start_dirty": gi["dirty"],
        "process_start_dirty_fingerprint": gi["dirty_fingerprint"],
        "build_commit": build_commit,
        "build_timestamp": build_timestamp,
        "build_id": build_id,
        "deploy_id": os.environ.get("QUANTLAB_DEPLOY_ID"),
        "release_dir": os.environ.get("QUANTLAB_RELEASE_DIR"),
    }


def process_identity() -> dict[str, Any]:
    """Return the loaded-process identity captured once at process startup."""
    global _PROCESS_IDENTITY
    if _PROCESS_IDENTITY is None:
        _PROCESS_IDENTITY = _build_process_identity()
    return dict(_PROCESS_IDENTITY)


def reset_process_identity() -> None:
    """Testing helper: clear the captured identity so the next call re-captures."""
    global _PROCESS_IDENTITY
    _PROCESS_IDENTITY = None


# Capture eagerly when this module is first imported.  The package __init__ also imports
# this module at interpreter startup so every entry point (web, CLI, daily, scheduler,
# job_exec) records the version loaded at process start — never lazily on the first
# health/runtime request (which would let an old process impersonate a newer git HEAD).
_PROCESS_IDENTITY = _build_process_identity()


def current_source_head(repo: Path | str | None = None) -> dict[str, Any]:
    return _git_info(repo or _repo_root())


def frontend_build_info(frontend_dir: Path | str | None) -> dict[str, Any]:
    if frontend_dir is None:
        env_dir = os.environ.get("QUANTLAB_WEB_FRONTEND_DIR")
        frontend_dir = env_dir if env_dir else (_repo_root() / "web" / "dist")
    base = Path(frontend_dir)
    out: dict[str, Any] = {
        "available": False, "frontend_dir_present": base.exists(),
        "commit": None, "branch": None, "build_timestamp": None, "build_id": None,
        "package_version": None, "source": None,
    }
    info = base / "build-info.json"
    if info.exists():
        try:
            d = json.loads(info.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                out.update({
                    "available": bool(d.get("commit")),
                    "commit": d.get("commit"), "branch": d.get("branch"),
                    "build_timestamp": d.get("build_timestamp"), "build_id": d.get("build_id"),
                    "package_version": d.get("package_version"), "source": "build-info.json",
                    "dirty": d.get("dirty"),
                })
        except Exception as exc:  # noqa: BLE001
            out["error"] = f"{type(exc).__name__}: {exc}"
    elif (base / "index.html").exists():
        out["source"] = "index.html (no build-info.json)"
    return out


def _read_meta_value(store: Any) -> dict[str, Any]:
    """Read lightweight warehouse metadata (data_version, latest dates) read-only."""
    out: dict[str, Any] = {"data_version": None, "latest_stock_date": None, "latest_index_date": None}
    if store is None:
        return out
    try:
        meta_db = Path(store.settings.data_dir) / "meta.sqlite"
    except Exception:  # noqa: BLE001
        return out
    if not meta_db.exists():
        return out
    import sqlite3

    from quantlab.paper.db import read_only_uri

    try:
        con = sqlite3.connect(read_only_uri(meta_db), uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "data_versions" in tables:
                r = con.execute("SELECT version_id FROM data_versions ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
                if r:
                    out["data_version"] = r["version_id"]
            if "dataset_files" in tables:
                for ds, key in (("stock_bars", "latest_stock_date"), ("index_bars", "latest_index_date")):
                    r = con.execute("SELECT MAX(max_date) d FROM dataset_files WHERE dataset=?", (ds,)).fetchone()
                    if r and r["d"]:
                        out[key] = str(r["d"])[:10]
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        pass
    return out


def _read_paper_history(store: Any) -> dict[str, Any]:
    """Read last daily-run version evidence, strategy versions and config hash (read-only)."""
    out: dict[str, Any] = {
        "last_daily_run": None, "last_daily_run_commit": None,
        "last_daily_run_code_source": "UNKNOWN",
        "strategy_version": None, "config_hash": None,
    }
    if store is None:
        return out
    try:
        paper_db = Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite"
    except Exception:  # noqa: BLE001
        return out
    if not paper_db.exists():
        return out
    import sqlite3

    from quantlab.paper.db import read_only_uri

    try:
        con = sqlite3.connect(read_only_uri(paper_db), uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "daily_runs" in tables:
                r_all = con.execute(
                    "SELECT * FROM daily_runs WHERE mode='FORWARD_PAPER' ORDER BY run_date DESC, started_at DESC LIMIT 1"
                ).fetchone()
                r = dict(r_all) if r_all is not None else None
                if r:
                    meta: dict[str, Any] = {}
                    with contextlib.suppress(Exception):
                        meta = json.loads(r["meta_json"] or "{}")
                    out["last_daily_run"] = {
                        "run_id": r["run_id"], "run_date": r["run_date"], "status": r["status"],
                        "config_hash": r["config_hash"], "data_version": r["data_version"],
                    }
                    out["config_hash"] = r["config_hash"]
                    recorded = meta.get("code_version") or meta.get("git_commit") or meta.get("process_start_commit") or meta.get("code_commit")
                    recorded = r.get("code_version") or recorded
                    if recorded:
                        out["last_daily_run_commit"] = str(recorded)[:40]
                        out["last_daily_run_code_source"] = "RECORDED"
                    else:
                        out["last_daily_run_code_source"] = "UNKNOWN"
                        out["last_daily_run_code_evidence"] = (
                            "daily_runs row has no code_version column/meta field; historical execution version is unknown "
                            "(not inferred from the current service version)"
                        )
            if "accounts" in tables:
                rows = con.execute("SELECT DISTINCT strategy_version FROM accounts ORDER BY strategy_version").fetchall()
                vers = [str(r[0]) for r in rows if r and r[0]]
                if vers:
                    out["strategy_version"] = ", ".join(vers)
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        pass
    return out


def _latest_manifest(store: Any) -> dict[str, Any] | None:
    if store is None:
        return None
    try:
        root = Path(store.settings.artifacts_dir) / "run_manifests"
    except Exception:  # noqa: BLE001
        return None
    if not root.exists():
        return None
    files = sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime)
    for p in reversed(files):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return {
                    "run_id": d.get("run_id"), "run_type": d.get("run_type"),
                    "code_version": d.get("code_version"), "start_time": d.get("start_time"),
                    "end_time": d.get("end_time"), "status": d.get("status"),
                    "source": "RUN_MANIFEST",
                }
        except Exception:  # noqa: BLE001
            continue
    return None


def _consistency(proc: dict[str, Any], src: dict[str, Any], frontend: dict[str, Any]) -> dict[str, Any]:
    p_commit = proc.get("process_start_commit")
    s_commit = src.get("commit")
    f_commit = frontend.get("commit")
    warnings: list[str] = []
    restart_required = False
    repo = proc.get("repo_root") or _repo_root()
    state: str
    if not p_commit:
        state = "UNKNOWN"
        warnings.append("process start commit could not be determined (no git metadata)")
    else:
        dirty_changed = bool(src.get("dirty")) and (
            src.get("dirty_fingerprint") != proc.get("process_start_dirty_fingerprint")
        )
        diverged = False
        if s_commit and s_commit != p_commit:
            anc = _is_ancestor(repo, p_commit, s_commit)
            if anc is True:
                state = "SOURCE_AHEAD"
                restart_required = True
                warnings.append(f"source HEAD {s_commit[:12]} is ahead of loaded process commit {p_commit[:12]}; restart required to load new code")
            else:
                diverged = True
                state = "MIXED_VERSION_RISK"
                restart_required = True
                warnings.append(f"loaded process commit {p_commit[:12]} and source HEAD {s_commit[:12]} diverged; lazy imports could mix versions")
        elif s_commit and s_commit == p_commit:
            if dirty_changed:
                state = "RESTART_REQUIRED"
                restart_required = True
                warnings.append("working tree changed on disk after process start; restart required to load changes")
            elif proc.get("process_start_dirty"):
                # Loaded code is not reproducible from the commit: the process started from a dirty
                # tree (even if the tree is unchanged or reverted to clean afterwards).
                state = "RESTART_REQUIRED"
                restart_required = True
                warnings.append("process started from a dirty working tree; loaded code is not reproducible from the commit — commit and redeploy clean code")
            elif f_commit and f_commit != s_commit:
                state = "FRONTEND_OUTDATED"
                warnings.append(f"frontend bundle built from {str(f_commit)[:12]} does not match backend/source {str(s_commit)[:12]}; rebuild frontend")
            else:
                state = "CONSISTENT"
        else:
            state = "UNKNOWN"
            warnings.append("source HEAD could not be read")
        if diverged:
            state = "MIXED_VERSION_RISK"
            warnings.append("MIXED_VERSION_RISK: code on disk differs from the loaded process; avoid lazy imports until restarted")
    restart_required = restart_required or state in ("SOURCE_AHEAD", "RESTART_REQUIRED", "MIXED_VERSION_RISK")
    return {
        "state": state,
        "consistent": state == "CONSISTENT",
        "restart_required": bool(restart_required),
        "source_ahead": state == "SOURCE_AHEAD",
        "frontend_outdated": state == "FRONTEND_OUTDATED",
        "mixed_version_risk": state == "MIXED_VERSION_RISK",
        "dirty_at_start": bool(proc.get("process_start_dirty")),
        "warnings": warnings,
    }


def compute_runtime_identity(
    store: Any = None,
    *,
    frontend_dir: Path | str | None = None,
    process: dict[str, Any] | None = None,
    source: dict[str, Any] | None = None,
    frontend: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute unified runtime identity (loaded process vs source vs frontend).

    ``process``/``source``/``frontend`` can be injected for deterministic tests.
    """
    proc = dict(process) if process is not None else process_identity()
    src = dict(source) if source is not None else current_source_head(proc.get("repo_root"))
    fe = dict(frontend) if frontend is not None else frontend_build_info(frontend_dir)
    meta = _read_meta_value(store)
    hist = _read_paper_history(store)
    manifest = _latest_manifest(store)
    consistency = _consistency(proc, src, fe)
    identity = {
        "schema": RUNTIME_IDENTITY_SCHEMA,
        "generated_at": iso_ts(),
        "loaded_process": {
            "process_start_time": proc.get("process_start_time"),
            "process_start_time_source": proc.get("process_start_time_source"),
            "process_id": proc.get("process_id"),
            "python_version": proc.get("python_version"),
            "python_implementation": proc.get("python_implementation"),
            "platform": proc.get("platform"),
            "executable": proc.get("executable"),
            "repo_root": proc.get("repo_root"),
            "runtime_environment": proc.get("runtime_environment"),
            "process_start_commit": proc.get("process_start_commit"),
            "process_start_branch": proc.get("process_start_branch"),
            "process_start_dirty": proc.get("process_start_dirty"),
            "package_version": proc.get("package_version"),
            "build_commit": proc.get("build_commit"),
            "build_id": proc.get("build_id"),
            "build_timestamp": proc.get("build_timestamp"),
            "deploy_id": proc.get("deploy_id"),
            "release_dir": proc.get("release_dir"),
        },
        "source": {
            "source_head_commit": src.get("commit"),
            "source_head_branch": src.get("branch"),
            "source_head_detached": src.get("detached"),
            "source_dirty": src.get("dirty"),
        },
        "frontend": {
            "frontend_build_commit": fe.get("commit"),
            "frontend_build_id": fe.get("build_id"),
            "frontend_build_timestamp": fe.get("build_timestamp"),
            "frontend_build_source": fe.get("source"),
            "frontend_available": fe.get("available"),
            "frontend_dir_present": fe.get("frontend_dir_present"),
        },
        # flat aliases (stable contract for UI / CLI / AI tools)
        "git_commit": proc.get("process_start_commit"),
        "git_branch": proc.get("process_start_branch"),
        "git_dirty": proc.get("process_start_dirty"),
        "package_version": proc.get("package_version"),
        "build_id": proc.get("build_id"),
        "build_commit": proc.get("build_commit"),
        "build_timestamp": proc.get("build_timestamp"),
        "process_start_time": proc.get("process_start_time"),
        "process_start_time_source": proc.get("process_start_time_source"),
        "process_id": proc.get("process_id"),
        "python_version": proc.get("python_version"),
        "executable": proc.get("executable"),
        "runtime_environment": proc.get("runtime_environment"),
        "source_head_commit": src.get("commit"),
        "process_start_commit": proc.get("process_start_commit"),
        "frontend_build_commit": fe.get("commit"),
        "last_daily_run_commit": hist.get("last_daily_run_commit"),
        "last_daily_run_code_source": hist.get("last_daily_run_code_source"),
        "last_daily_run_code_evidence": hist.get("last_daily_run_code_evidence"),
        "last_daily_run": hist.get("last_daily_run"),
        "snapshot_commit": (manifest or {}).get("code_version") if manifest else None,
        "latest_run_manifest": manifest,
        "data_version": meta.get("data_version"),
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "strategy_version": hist.get("strategy_version"),
        "config_hash": hist.get("config_hash"),
        "consistency": consistency,
        "consistency_state": consistency["state"],
        "restart_required": consistency["restart_required"],
        "warnings": list(consistency["warnings"]),
        "code_version": f"{proc.get('package_version', 'unknown')}+{str(proc.get('process_start_commit') or 'unknown')[:12]}",
        "note": (
            "process_start_commit is captured at process start; source_head_commit is read from disk now. "
            "Historical run versions without recorded evidence are UNKNOWN and never backfilled."
        ),
    }
    return identity


def sanitize_runtime_identity(identity: dict[str, Any]) -> dict[str, Any]:
    """Remove local paths/usernames for public runtime export."""
    out = json.loads(json.dumps(identity, ensure_ascii=False, default=str))
    out.pop("executable", None)
    lp = out.get("loaded_process") or {}
    for k in ("executable", "repo_root", "release_dir"):
        lp.pop(k, None)
    out["loaded_process"] = lp
    out.pop("executable", None)
    out.pop("latest_run_manifest", None)
    assert "sanitized" not in out
    out["sanitized"] = True
    return out


def write_build_metadata(
    store: Any = None,
    *,
    commit: str | None = None,
    branch: str | None = None,
    dirty: bool | None = None,
    build_timestamp: str | None = None,
    build_id: str | None = None,
    frontend_dir: Path | str | None = None,
    out_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Record build metadata for a built backend/frontend release.

    Writes ``<artifacts>/build/build_info.json`` (or ``out_dir``) and, when
    ``frontend_dir`` is given, ``<frontend_dir>/build-info.json`` so the running
    service can compare its loaded commit with the frontend bundle.
    """
    gi = _git_info(_repo_root())
    c = commit or gi.get("commit")
    ts = build_timestamp or iso_ts()
    bid = build_id or (f"{c[:12]}-{ts}" if c else "unknown")
    info = {
        "schema": BUILD_SCHEMA,
        "commit": c,
        "branch": branch if branch is not None else gi.get("branch"),
        "dirty": gi.get("dirty") if dirty is None else dirty,
        "build_timestamp": ts,
        "build_id": bid,
        "package_version": _package_version(),
        "frontend_version": "0.1.0",
    }
    targets: list[Path] = []
    if out_dir is not None:
        targets.append(Path(out_dir) / "build_info.json")
    elif store is not None:
        targets.append(Path(store.settings.artifacts_dir) / "build" / "build_info.json")
    if frontend_dir is not None:
        targets.append(Path(frontend_dir) / "build-info.json")
    written: list[str] = []
    for p in targets:
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(p, json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        written.append(str(p))
    info_out = dict(info)
    info_out["written"] = written
    return info_out


def render_version_text(identity: dict[str, Any]) -> str:
    lp = identity.get("loaded_process") or {}
    lines = [
        f"runtime identity: {identity.get('consistency_state')}",
        f"  loaded process: {identity.get('code_version')} (commit {identity.get('process_start_commit')}, "
        f"branch {identity.get('git_branch')}, dirty={identity.get('git_dirty')}, started {identity.get('process_start_time')} "
        f"[{identity.get('process_start_time_source')}], pid {identity.get('process_id')})",
        f"  source HEAD:    {identity.get('source_head_commit')} (branch {(identity.get('source') or {}).get('source_head_branch')}, dirty={(identity.get('source') or {}).get('source_dirty')})",
        f"  frontend build: {identity.get('frontend_build_commit') or 'UNKNOWN'} ({identity.get('frontend', {}).get('frontend_build_source')})",
        f"  build:          {identity.get('build_id')} (commit {identity.get('build_commit')}, ts {identity.get('build_timestamp')})",
        f"  data_version:   {identity.get('data_version')}  execution_model: {identity.get('execution_model_version')}",
        f"  last daily run: {(identity.get('last_daily_run') or {}).get('run_id')} code={identity.get('last_daily_run_commit') or 'UNKNOWN'} ({identity.get('last_daily_run_code_source')})"
        + (f" — {identity.get('last_daily_run_code_evidence')}" if identity.get("last_daily_run_code_evidence") else ""),
        f"  python:         {lp.get('python_version')}",
    ]
    for w in identity.get("warnings") or []:
        lines.append(f"  WARN: {w}")
    return "\n".join(lines)


__all__ = [
    "BUILD_SCHEMA", "RUNTIME_IDENTITY_SCHEMA", "CONSISTENCY_STATES", "EXECUTION_MODEL_VERSION",
    "process_identity", "reset_process_identity", "current_source_head", "frontend_build_info",
    "compute_runtime_identity", "sanitize_runtime_identity", "write_build_metadata",
    "render_version_text",
]
