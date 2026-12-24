"""Experiment runtime metadata: git state, dependency versions, timing, memory."""

from __future__ import annotations

import hashlib
import importlib.metadata
import os
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _run_git(args: list[str], cwd: Path | None = None) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if out.returncode != 0:
            return None
        return out.stdout
    except Exception:  # noqa: BLE001
        return None


def git_info(cwd: Path | None = None) -> dict[str, Any]:
    commit = _run_git(["rev-parse", "HEAD"], cwd)
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd)
    status = _run_git(["status", "--porcelain"], cwd)
    diff = _run_git(["diff"], cwd)
    info = {
        "commit": commit.strip() if commit else None,
        "branch": branch.strip() if branch else None,
        "working_tree_dirty": bool(status and status.strip()),
        "status_porcelain_sha256": hashlib.sha256((status or "").encode("utf-8")).hexdigest()[:16],
        "diff_sha256": hashlib.sha256((diff or "").encode("utf-8")).hexdigest()[:16],
        "dirty_fingerprint": None,
    }
    if info["working_tree_dirty"]:
        info["dirty_fingerprint"] = hashlib.sha256(
            ((status or "") + (diff or "")).encode("utf-8")
        ).hexdigest()[:16]
    return info


def package_versions() -> dict[str, str | None]:
    names = ["quantlab", "polars", "duckdb", "pyarrow", "numpy", "plotly", "akshare", "pyyaml", "typer"]
    out: dict[str, str | None] = {}
    for name in names:
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            out[name] = None
    return out


def peak_rss_bytes() -> int | None:
    try:
        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # macOS reports bytes, Linux reports kilobytes
        if sys.platform == "darwin":
            return int(usage)
        return int(usage) * 1024
    except Exception:  # noqa: BLE001
        return None


def collect_runtime_metadata(
    *,
    run_id: str,
    run_kind: str,
    started_at: str,
    finished_at: str,
    elapsed_seconds: float,
    config_hash: str,
    input_hash: str,
    data_version: str,
    strategy_version: str | None,
    factor_version: str | None,
    factor_name: str | None,
    timings: dict[str, float],
    status: str = "succeeded",
    random_seed: int = 0,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "run_kind": run_kind,
        "status": status,
        "started_at": started_at,
        "finished_at": finished_at,
        "elapsed_seconds": round(elapsed_seconds, 4),
        "peak_rss_bytes": peak_rss_bytes(),
        "git": git_info(),
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": package_versions(),
        "pid": os.getpid(),
        "random_seed": random_seed,
        "deterministic": True,
        "strategy_version": strategy_version,
        "factor_name": factor_name,
        "factor_version": factor_version,
        "config_hash": config_hash,
        "input_hash": input_hash,
        "data_version": data_version,
        "timings": timings,
    }


class Timer:
    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.marks: dict[str, float] = {}

    def mark(self, name: str) -> float:
        now = time.perf_counter()
        self.marks[name] = round(now - self.t0, 4)
        return self.marks[name]

    def elapsed(self) -> float:
        return time.perf_counter() - self.t0
