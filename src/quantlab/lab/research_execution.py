"""Controlled execution backends for Agent/user-generated research code.

Two replaceable backends implement one ``Research Execution Backend`` contract:

* ``TrustedSubprocessBackend`` - runs **explicitly reviewed and approved**
  trusted code in a restricted local subprocess.  It is **NOT an OS sandbox**:
  it enforces wall timeout, CPU rlimit, output-size rlimit, approximate RSS
  polling, single-process concurrency and sanitized environment, but a local
  process can still read other readable files or open network sockets.  The
  data boundary is API-level only.  Execution is refused unless an explicit
  approval record (code hash + metadata hash + approver + review hash) exists.
* ``IsolatedContainerBackend`` - intended for untrusted Agent-generated Python
  code via Docker/Podman with read-only mounts, no network, non-root user,
  CPU/memory/pids limits and tmpfs.  Availability is verified live; when no
  working runtime is present the backend reports ``UNAVAILABLE`` with exact
  install/enable instructions (never silently pretends isolation exists).

There is no bypass flag or auto-approval: the only way to execute reviewed
Agent-generated code where a container runtime is unavailable is to record an
explicit approval bound to the exact content hashes.

Resource limits: factor-compute profile defaults to 4 CPU / 8 GiB / 15 min /
single heavy task concurrency.  Full-backtest engine runs are NOT routed
through the 8 GiB factor profile (baseline full-market backtest peak RSS is
~8.3 GiB); see ``recommended_backtest_limits()``.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from quantlab.timeutil import now_iso

EXECUTION_SCHEMA = "quantlab.execution_record.v1"
BACKEND_TRUSTED = "trusted_subprocess"
BACKEND_CONTAINER = "isolated_container"

ISOLATION_TRUSTED = "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"
ISOLATION_CONTAINER = "OS_CONTAINER_ISOLATION_VERIFIED"
ISOLATION_UNAVAILABLE = "UNAVAILABLE"

TRUSTED_WARNING = (
    "Reviewed trusted local subprocess: NOT an OS sandbox. Filesystem and network access are "
    "not OS-enforced (data boundary is API-level only); only explicitly approved content hashes may run."
)
CONTAINER_WARNING = (
    "Isolated container backend: read-only input/code mounts, writable output only, no network, "
    "non-root user, CPU/memory/pids limits enforced by the container runtime."
)

DEFAULT_FACTOR_LIMITS: dict[str, Any] = {
    "profile": "factor_compute",
    "cpu_cores": 4,
    "memory_mb": 8192,
    "timeout_seconds": 900,
    "max_output_bytes": 512 * 1024 * 1024,
    "max_stdout_bytes": 64 * 1024,
    "max_stderr_bytes": 64 * 1024,
    "tmp_mb": 512,
    "concurrency": 1,
    "threads": 1,
}

# Documentation/reference only: full backtest engine runs are executed by the
# existing engine (in-process / job worker) and must NOT be capped at 8 GiB.
DEFAULT_BACKTEST_LIMITS: dict[str, Any] = {
    "profile": "full_backtest_engine",
    "cpu_cores": 8,
    "memory_mb": 32768,
    "timeout_seconds": 21600,
    "note": (
        "Baseline full-market backtest peak RSS was ~8297 MB; do not apply the 8 GiB factor-compute "
        "memory default to the full backtest engine. Backtest runs stay in the platform engine."
    ),
}

_BACKEND_CACHE: dict[str, Any] = {}
_PROBE_COMMANDS = ("docker", "podman")


class ExecutionError(RuntimeError):
    """Structured execution error with a stable code."""

    def __init__(self, message: str, *, code: str = "E_EXECUTION_FAILED", detail: Any = None):
        super().__init__(message)
        self.code = code
        self.detail = detail


def factor_limits(**overrides: Any) -> dict[str, Any]:
    limits = dict(DEFAULT_FACTOR_LIMITS)
    for k, v in overrides.items():
        if v is not None:
            limits[k] = v
    limits["cpu_cores"] = max(1, int(limits["cpu_cores"]))
    limits["memory_mb"] = max(64, int(limits["memory_mb"]))
    limits["timeout_seconds"] = max(1, int(limits["timeout_seconds"]))
    limits["max_output_bytes"] = max(1024, int(limits["max_output_bytes"]))
    limits["max_stdout_bytes"] = max(256, int(limits["max_stdout_bytes"]))
    limits["max_stderr_bytes"] = max(256, int(limits["max_stderr_bytes"]))
    limits["tmp_mb"] = max(16, int(limits["tmp_mb"]))
    limits["concurrency"] = 1
    return limits


def recommended_backtest_limits() -> dict[str, Any]:
    return dict(DEFAULT_BACKTEST_LIMITS)


# ---------------------------------------------------------------------------
# Paths / approvals
# ---------------------------------------------------------------------------
def _artifacts_root(store: Any) -> Path:
    return Path(store.settings.artifacts_dir)


def execution_root(store: Any, research_id: str) -> Path:
    from quantlab.lab.workspace import research_workspace_dir

    return research_workspace_dir(store, research_id) / "execution"


def approvals_path(store: Any) -> Path:
    return _artifacts_root(store) / "research" / "execution_approvals.json"


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_approvals(store: Any) -> list[dict[str, Any]]:
    data = _load_json(approvals_path(store), [])
    return data if isinstance(data, list) else []


def _aux_files_for(store: Any, research_id: str, factor_id: str) -> dict[str, Path]:
    """Workspace auxiliary code files that belong to this factor."""
    from quantlab.lab.custom_factor import factor_reference_file, factor_test_file

    out: dict[str, Path] = {}
    t = factor_test_file(store, research_id, factor_id)
    if t is not None:
        out[f"tests/{t.name}"] = t
    r = factor_reference_file(store, research_id, factor_id)
    if r is not None:
        out[f"tests/{r.name}"] = r
    return out


def record_approval(
    store: Any,
    *,
    research_id: str,
    factor_id: str,
    version: str | None = None,
    approver: str,
    review_hash: str | None = None,
    review_file: str | Path | None = None,
    notes: str = "",
    scope: str = "TRUSTED_SUBPROCESS_REVIEWED_CODE",
) -> dict[str, Any]:
    """Record an explicit review approval bound to exact content hashes.

    Requires a non-empty human/coordinator ``approver`` and an explicit
    ``review_hash`` (or a ``review_file`` whose sha256 is recorded).  There is
    no auto-approval path; approval never grants an OS-level isolation claim.
    """
    from quantlab.lab.custom_factor import FactorAssetError, resolve_version, version_dir

    approver = str(approver or "").strip()
    if not approver:
        raise ExecutionError(
            "explicit approver is required (--approver); Agent-generated code is never auto-approved",
            code="E_APPROVAL_INVALID",
        )
    rhash = str(review_hash or "").strip()
    if review_file:
        p = Path(review_file)
        if not p.is_file():
            raise ExecutionError(f"review file not found: {p}", code="E_APPROVAL_INVALID")
        rhash = _file_sha256(p)
    if not rhash:
        raise ExecutionError(
            "explicit review hash is required (--review-hash or --review-file); "
            "record what exactly was reviewed",
            code="E_APPROVAL_INVALID",
        )
    try:
        rec = resolve_version(store, research_id, factor_id, version)
    except FactorAssetError as exc:
        raise ExecutionError(str(exc), code=exc.code) from exc
    ver = rec["factor_version"]
    vdir = version_dir(store, research_id, factor_id, ver)
    code_path = vdir / "factor.py"
    if rec.get("definition_type") == "python":
        if not code_path.exists():
            raise ExecutionError("version snapshot factor.py missing", code="E_ARTIFACT_MISSING")
        code_hash = _file_sha256(code_path)
    else:
        code_hash = str(rec.get("code_hash"))
    if code_hash != rec.get("code_hash"):
        raise ExecutionError(
            "registered snapshot content hash mismatch (artifact modified?); re-register a new version",
            code="E_FACTOR_CONTENT_MISMATCH",
        )
    # Workspace tests/reference files must match the immutable registered version snapshot;
    # otherwise the reviewer would approve files that differ from what the version records.
    from quantlab.lab.custom_factor import (
        auxiliary_snapshot_mismatch_message,
        auxiliary_snapshot_mismatches,
    )

    mismatches = auxiliary_snapshot_mismatches(store, research_id, factor_id, ver)
    if mismatches:
        raise ExecutionError(
            auxiliary_snapshot_mismatch_message(mismatches, ver),
            code="E_FACTOR_CONTENT_MISMATCH",
            detail={"mismatches": mismatches, "factor_version": ver},
        )
    aux: dict[str, str] = {}
    for rel, path in _aux_files_for(store, research_id, factor_id).items():
        aux[rel] = _file_sha256(path)
    approvals = load_approvals(store)
    existing = None
    for a in approvals:
        if (
            a.get("research_id") == research_id
            and a.get("factor_id") == factor_id
            and a.get("factor_version") == ver
            and a.get("code_hash") == code_hash
            and a.get("metadata_hash") == rec.get("metadata_hash")
            and a.get("approver") == approver
            and a.get("review_hash") == rhash
            and a.get("auxiliary_hashes") == aux
        ):
            existing = a
            break
    if existing is not None:
        return existing
    record = {
        "approval_id": "apr_" + hashlib.sha256(
            f"{research_id}|{factor_id}|{ver}|{code_hash}|{approver}|{rhash}|{now_iso()}".encode()
        ).hexdigest()[:16],
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": ver,
        "code_hash": code_hash,
        "metadata_hash": rec.get("metadata_hash"),
        "content_hash": rec.get("content_hash"),
        "auxiliary_hashes": aux,
        "approver": approver,
        "review_hash": rhash,
        "review_file": str(review_file) if review_file else None,
        "notes": str(notes or ""),
        "scope": scope,
        "backend_allowed": [BACKEND_TRUSTED],
        "approved_at": now_iso(),
        "isolation_claim": ISOLATION_TRUSTED,
        "warning": TRUSTED_WARNING,
    }
    approvals.append(record)
    path = approvals_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, approvals)
    return record


def find_approval(
    store: Any,
    *,
    research_id: str,
    factor_id: str,
    factor_version: str,
    code_hash: str,
    metadata_hash: str,
    aux_hashes: dict[str, str] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Return (approval, reason_if_missing) for exact content hashes."""
    approvals = load_approvals(store)
    cands = [
        a for a in approvals
        if a.get("research_id") == research_id
        and a.get("factor_id") == factor_id
        and a.get("factor_version") == factor_version
        and a.get("code_hash") == code_hash
        and a.get("metadata_hash") == metadata_hash
    ]
    if not cands:
        reason = (
            "no review approval matches the exact code/metadata content hashes; "
            "record explicit approval with `quantlab research execution approve ...`"
        )
        # check whether an approval exists for same factor/version but different hash
        stale = [
            a for a in approvals
            if a.get("research_id") == research_id and a.get("factor_id") == factor_id
            and a.get("factor_version") == factor_version
        ]
        if stale:
            reason = (
                "approval exists for this factor/version but content hashes changed (code/metadata "
                "modified after review); re-review and record a new approval"
            )
        return None, reason
    approval = cands[-1]
    if aux_hashes:
        approved_aux = approval.get("auxiliary_hashes") or {}
        for rel, h in aux_hashes.items():
            if approved_aux.get(rel) != h:
                return None, (
                    f"auxiliary file {rel} hash is not covered by the approval record (added/changed "
                    "after review); re-review and record a new approval"
                )
    return approval, None


# ---------------------------------------------------------------------------
# Backend availability probe
# ---------------------------------------------------------------------------
def _run_probe(cmd: list[str], timeout: float = 4.0) -> dict[str, Any]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return {
            "command": " ".join(cmd),
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "")[:400].strip(),
            "stderr": (proc.stderr or "")[:400].strip(),
        }
    except FileNotFoundError:
        return {"command": " ".join(cmd), "returncode": 127, "stdout": "", "stderr": "not found"}
    except subprocess.TimeoutExpired:
        return {"command": " ".join(cmd), "returncode": 124, "stdout": "", "stderr": "probe timed out"}
    except Exception as exc:  # noqa: BLE001
        return {"command": " ".join(cmd), "returncode": 1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


_CONTAINER_INSTRUCTIONS = [
    "No working Docker/Podman daemon or VM was verified on this host. Use the reviewed-code approval workflow (`quantlab research execution approve ...`) for trusted code, or enable a container runtime:",
    "Docker Desktop: start the Docker daemon (Docker.app) so ~/.docker/run/docker.sock responds, then verify `docker info`.",
    "Podman: `podman machine init && podman machine start` (Apple virtualization), then verify `podman info`.",
    "Alternative: install Lima/Colima (`limactl`/`colima`) and start a VM; verify the runtime socket is reachable.",
    "Build a sandbox image with Python 3.11 + numpy + polars + quantlab: `docker build -t quantlab-research-sandbox:latest -f docker/Dockerfile.research .` (minimal Dockerfile shipped in docker/Dockerfile.research; image itself is not prebuilt). Approval is still required for Python code on every backend in this phase.",
    "Set QUANTLAB_CONTAINER_RUNTIME=docker|podman and QUANTLAB_CONTAINER_IMAGE=quantlab-research-sandbox:latest, then re-run `quantlab research execution backends --json`.",
    "This platform never starts GUI apps or installs system services automatically.",
]


def detect_container_runtime(*, force: bool = False) -> dict[str, Any]:
    """Live probe for a usable OS-level container runtime (Docker or Podman)."""
    if not force and "container" in _BACKEND_CACHE:
        return _BACKEND_CACHE["container"]
    evidence: list[dict[str, Any]] = []
    runtime: str | None = None
    version: str | None = None
    requested = os.environ.get("QUANTLAB_CONTAINER_RUNTIME", "").strip().lower()
    candidates = [requested] if requested in _PROBE_COMMANDS else list(_PROBE_COMMANDS)
    for name in candidates:
        exe = shutil.which(name)
        if not exe:
            evidence.append({"runtime": name, "command": f"{name} --version", "returncode": 127, "stdout": "", "stderr": "binary not found"})
            continue
        ver = _run_probe([exe, "--version"])
        evidence.append({"runtime": name, **ver})
        if name == "docker":
            info = _run_probe([exe, "info", "--format", "{{.ServerVersion}}"])
            evidence.append({"runtime": name, "server": name, **info})
            if info["returncode"] == 0 and info["stdout"]:
                runtime, version = "docker", info["stdout"]
                break
        else:
            info = _run_probe([exe, "info", "--format", "json"])
            if info["returncode"] != 0:
                info = _run_probe([exe, "info"])
            evidence.append({"runtime": name, "server": name, **info})
            if info["returncode"] == 0 and info["stdout"]:
                runtime, version = "podman", info["stdout"][:120]
                break
    image = os.environ.get("QUANTLAB_CONTAINER_IMAGE", "quantlab-research-sandbox:latest")
    image_ready = False
    image_evidence: dict[str, Any] | None = None
    if runtime:
        exe = shutil.which(runtime) or runtime
        image_evidence = _run_probe([exe, "image", "inspect", image])
        image_evidence["runtime"] = runtime
        image_evidence["image"] = image
        image_ready = image_evidence.get("returncode") == 0
    available = bool(runtime and image_ready)
    reason = None
    if not runtime:
        reason = "no working container runtime daemon/VM detected (docker/podman server unreachable)"
    elif not image_ready:
        reason = f"container runtime {runtime!r} is running but sandbox image {image!r} is missing"
    result = {
        "available": available,
        "runtime": runtime,
        "runtime_version": version,
        "image": image,
        "image_ready": image_ready,
        "reason": reason,
        "evidence": evidence,
        "image_evidence": image_evidence,
        "checked_at": now_iso(),
        "install_instructions": list(_CONTAINER_INSTRUCTIONS),
        "host": {"platform": sys.platform, "python": sys.version.split()[0]},
    }
    _BACKEND_CACHE["container"] = result
    return result


def backend_status(*, force: bool = False) -> dict[str, Any]:
    container = detect_container_runtime(force=force)
    return {
        "schema": "quantlab.execution_backends.v1",
        "checked_at": now_iso(),
        "backends": {
            BACKEND_TRUSTED: {
                "available": True,
                "isolation_claim": ISOLATION_TRUSTED,
                "description": (
                    "Reviewed, explicitly approved trusted code only; NOT an OS sandbox. Enforces wall timeout, "
                    "RLIMIT_CPU, RLIMIT_FSIZE, approximate RSS polling kill, single-task concurrency lock, "
                    "sanitized env and process-group cleanup. Filesystem/network access is not OS-enforced."
                ),
                "requires_approval": True,
                "auto_approval": False,
                "enforced_controls": [
                    "explicit content-hash approval (code_hash + metadata_hash + auxiliary file hashes)",
                    "wall timeout with process-group kill",
                    "RLIMIT_CPU",
                    "RLIMIT_FSIZE (output/log size)",
                    "approximate RSS polling kill (0.2s interval)",
                    "single heavy task cross-process lock (concurrency=1)",
                    "sanitized environment (no inherited secrets vars)",
                    "process-group cleanup on abnormal exit",
                ],
                "not_enforced": [
                    "filesystem isolation (can read other readable paths)",
                    "network isolation",
                    "CPU affinity/hard CPU quota",
                    "hard multi-process restriction",
                    "tmp quota (tmp_mb is a container tmpfs limit only; trusted backend has no directory quota)",
                ],
                "limits_profile": DEFAULT_FACTOR_LIMITS,
            },
            BACKEND_CONTAINER: {
                "available": container["available"],
                "isolation_claim": ISOLATION_CONTAINER if container["available"] else ISOLATION_UNAVAILABLE,
                "requires_approval": True,
                "auto_approval": False,
                "reason": container["reason"],
                "runtime": container["runtime"],
                "runtime_version": container["runtime_version"],
                "image": container["image"],
                "image_ready": container["image_ready"],
                "evidence": container["evidence"],
                "image_evidence": container["image_evidence"],
                "install_instructions": container["install_instructions"],
                "description": (
                    "Intended backend for untrusted Agent-generated Python once a runtime is verified: no network, "
                    "read-only input/code mounts, writable output only, non-root user, CPU/memory/pids limits. "
                    "Reported available only after a live runtime probe. In this phase explicit review approval is "
                    "still required for Python code on every backend (fail-closed policy; unapproved requests return "
                    "APPROVAL_REQUIRED before backend selection)."
                ),
            },
        },
        "backtest_engine_limits": DEFAULT_BACKTEST_LIMITS,
        "honesty_note": (
            "Trusted subprocess isolation is NOT a security sandbox. When no container runtime is available, "
            "only explicitly reviewed/approved code may execute; arbitrary untrusted code execution is unavailable."
        ),
    }


def clear_backend_cache() -> None:
    _BACKEND_CACHE.clear()


def select_backend(store: Any, requested: str = "auto", *, force: bool = False) -> tuple[str, dict[str, Any]]:
    """Select execution backend. Never silently falls back from container to trusted."""
    req = str(requested or "auto").strip().lower()
    container = detect_container_runtime(force=force)
    if req == BACKEND_CONTAINER:
        if container["available"]:
            return BACKEND_CONTAINER, container
        return BACKEND_CONTAINER, container  # caller emits UNAVAILABLE with instructions
    if req == BACKEND_TRUSTED:
        return BACKEND_TRUSTED, container
    if req != "auto":
        raise ExecutionError(
            f"unknown backend {requested!r}; choose auto | {BACKEND_TRUSTED} | {BACKEND_CONTAINER}",
            code="E_INVALID_BACKEND",
        )
    if container["available"]:
        return BACKEND_CONTAINER, container
    return BACKEND_TRUSTED, container


# ---------------------------------------------------------------------------
# Process execution with limits
# ---------------------------------------------------------------------------
class _ExecutionLock:
    """Single-task heavy execution lock (concurrency=1) across processes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def __enter__(self) -> _ExecutionLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise ExecutionError(
                "another research execution is already running (heavy concurrency=1); "
                "wait for it to finish or cancel it via `quantlab research execution cancel`",
                code="E_EXECUTION_BUSY",
            ) from exc
        self._fd = fd
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._fd is not None:
            with contextlib.suppress(OSError):
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            with contextlib.suppress(OSError):
                os.close(self._fd)
            self._fd = None


def _package_src_root() -> str:
    import quantlab

    return str(Path(quantlab.__file__).resolve().parent.parent)


def _sanitized_env(work_dir: Path, extra_pythonpath: list[Path] | None = None) -> dict[str, str]:
    home = work_dir / "home"
    tmp = work_dir / "tmp"
    home.mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)
    pythonpath = [_package_src_root()] + [str(p) for p in (extra_pythonpath or [])]
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(pythonpath),
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "QUANTLAB_SANDBOX_EXECUTION": "1",
    }


def _preexec_limits(cpu_limit_s: int, fsize_bytes: int) -> Any:
    def _apply() -> None:
        with contextlib.suppress(Exception):
            resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_limit_s), int(cpu_limit_s) + 2))
        with contextlib.suppress(Exception):
            resource.setrlimit(resource.RLIMIT_FSIZE, (int(fsize_bytes), int(fsize_bytes)))
        with contextlib.suppress(Exception):
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return _apply


def _kill_group(proc: subprocess.Popen[Any]) -> None:
    try:
        pgid = os.getpgid(proc.pid)
    except Exception:  # noqa: BLE001
        pgid = None
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            if pgid is not None:
                os.killpg(pgid, sig)
            else:
                proc.kill()
        except ProcessLookupError:
            return
        except Exception:  # noqa: BLE001
            with contextlib.suppress(Exception):
                proc.kill()
        try:
            proc.wait(timeout=1.5 if sig == signal.SIGTERM else 1.0)
            return
        except Exception:  # noqa: BLE001
            continue


def _poll_rss_mb(pid: int) -> float | None:
    try:
        res = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=1.0, check=False
        )
        txt = (res.stdout or "").strip()
        if res.returncode == 0 and txt:
            return float(txt.splitlines()[0].strip()) / 1024.0
    except Exception:  # noqa: BLE001
        return None
    return None


def _read_capped(path: Path, limit: int) -> tuple[str, bool, int]:
    if not path.exists():
        return "", False, 0
    size = path.stat().st_size
    with path.open("rb") as fh:
        data = fh.read(limit + 1)
    truncated = len(data) > limit or size > limit
    text = data[:limit].decode("utf-8", errors="replace")
    return text, truncated, size


def _sanitize_text(text: str, work_dir: Path) -> str:
    out = text.replace(str(work_dir), "<workdir>")
    home = str(Path.home())
    if home and home != "/":
        out = out.replace(home, "<home>")
    # Scrub common secret-looking tokens (best-effort; never log env values).
    out = re.sub(r"(?i)(api[_-]?key|token|secret|password)\s*[=:]\s*\S+", r"\1=<redacted>", out)
    return out


def _run_monitored(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    work_dir: Path,
    limits: dict[str, Any],
    cancel_flag: Path,
    record_path: Path | None,
    record_base: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run a command with timeout, rlimits, RSS polling and cancellation."""
    stdout_path = work_dir / "stdout.log"
    stderr_path = work_dir / "stderr.log"
    timeout_s = int(limits.get("timeout_seconds", 900))
    memory_mb = int(limits.get("memory_mb", 8192))
    max_out = int(limits.get("max_output_bytes", 512 * 1024 * 1024))
    stdout_limit = int(limits.get("max_stdout_bytes", 64 * 1024))
    stderr_limit = int(limits.get("max_stderr_bytes", 64 * 1024))
    fsize = max_out + stdout_limit + stderr_limit + 2 * 1024 * 1024
    started_wall = time.time()
    started = time.perf_counter()
    status_flags: dict[str, Any] = {
        "killed_for_timeout": False,
        "killed_for_memory": False,
        "killed_for_cancel": False,
        "killed_for_output_limit": False,
        "peak_memory_mb_polled": None,
    }
    with stdout_path.open("wb") as out_fh, stderr_path.open("wb") as err_fh:
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                env=env,
                stdout=out_fh,
                stderr=err_fh,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                preexec_fn=_preexec_limits(max(timeout_s + 5, 10), fsize),
                close_fds=True,
            )
        except OSError as exc:
            return {
                "exit_code": 127,
                "status": "LAUNCH_FAILED",
                "error": f"{type(exc).__name__}: {exc}",
                "wall_seconds": round(time.perf_counter() - started, 4),
                **status_flags,
            }
        if record_path is not None and record_base is not None:
            rec = dict(record_base)
            rec.update(
                {
                    "status": "RUNNING",
                    "pid": proc.pid,
                    "pgid": proc.pid,
                    "started_at": now_iso(),
                    "started_wall_time": started_wall,
                    "command": cmd,
                    "cwd": str(cwd),
                }
            )
            _write_json(record_path, rec)
        deadline = started + timeout_s
        peak_polled = 0.0
        last_poll = 0.0
        while proc.poll() is None:
            now = time.perf_counter()
            if cancel_flag.exists() and not status_flags["killed_for_cancel"]:
                status_flags["killed_for_cancel"] = True
                _kill_group(proc)
                break
            if now >= deadline:
                status_flags["killed_for_timeout"] = True
                _kill_group(proc)
                break
            if now - last_poll >= 0.2:
                last_poll = now
                rss = _poll_rss_mb(proc.pid)
                if rss is not None:
                    peak_polled = max(peak_polled, rss)
                    if rss > memory_mb:
                        status_flags["killed_for_memory"] = True
                        _kill_group(proc)
                        break
            time.sleep(0.05)
        try:
            exit_code = proc.wait(timeout=2.0)
        except Exception:  # noqa: BLE001
            _kill_group(proc)
            exit_code = proc.poll()
        # cleanup any lingering process-group members
        with contextlib.suppress(Exception):
            os.killpg(proc.pid, signal.SIGKILL)
    wall = round(time.perf_counter() - started, 4)
    status_flags["peak_memory_mb_polled"] = round(peak_polled, 2) if peak_polled else None
    if cancel_flag.exists():
        # Cancellation flag may have been written just before the process exited on SIGTERM.
        status_flags["killed_for_cancel"] = True
    if status_flags["killed_for_cancel"]:
        status = "CANCELLED"
    elif status_flags["killed_for_timeout"]:
        status = "TIMEOUT"
    elif status_flags["killed_for_memory"]:
        status = "MEMORY_LIMIT_EXCEEDED"
    elif exit_code in (-signal.SIGXFSZ, -signal.SIGXCPU, 152, 153):
        if exit_code in (-signal.SIGXCPU, 152):
            status = "CPU_LIMIT_EXCEEDED"
        else:
            status_flags["killed_for_output_limit"] = True
            status = "OUTPUT_LIMIT_EXCEEDED"
    elif exit_code == 0:
        status = "SUCCEEDED"
    else:
        status = "FAILED"
    stdout_raw, out_trunc, out_size = _read_capped(stdout_path, stdout_limit)
    stderr_raw, err_trunc, err_size = _read_capped(stderr_path, stderr_limit)
    return {
        "exit_code": exit_code,
        "status": status,
        "wall_seconds": wall,
        "stdout": _sanitize_text(stdout_raw, work_dir),
        "stderr": _sanitize_text(stderr_raw, work_dir),
        "stdout_truncated": out_trunc,
        "stderr_truncated": err_trunc,
        "stdout_bytes": out_size,
        "stderr_bytes": err_size,
        **status_flags,
    }


def _container_base_args(
    runtime: str,
    image: str,
    *,
    limits: dict[str, Any],
    container_name: str | None = None,
) -> list[str]:
    """Shared hardened container flags (no network, read-only root, non-root, dropped caps, limits)."""
    exe = shutil.which(runtime) or runtime
    cmd = [exe, "run", "--rm"]
    if container_name:
        cmd += ["--name", str(container_name)]
    cmd += [
        "--network", "none",
        "--read-only",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "65534:65534",
        "--cpus", str(limits.get("cpu_cores", 4)),
        "--memory", f"{int(limits.get('memory_mb', 8192))}m",
        "--pids-limit", "256",
        "--tmpfs", f"/tmp:rw,noexec,nosuid,size={int(limits.get('tmp_mb', 512))}m",
    ]
    return cmd


def _container_command(
    runtime: str,
    image: str,
    *,
    code_dir: Path | str,
    code_name: str,
    work_dir: Path | str,
    input_dir: Path | str,
    output_dir: Path | str,
    limits: dict[str, Any],
    mode: str,
    extra_mounts: list[tuple[Path, str]] | None = None,
    container_name: str | None = None,
) -> list[str]:
    """Build a hardened factor/reference container command.

    The host ``code_dir`` is bind-mounted read-only at ``/code`` and the runner
    receives ``--code /code/<code_name>`` so the host and container paths agree.
    """
    cmd = _container_base_args(runtime, image, limits=limits, container_name=container_name)
    cmd += [
        "-v", f"{input_dir}:/input:ro",
        "-v", f"{output_dir}:/output:rw",
        "-v", f"{code_dir}:/code:ro",
        "-w", "/tmp",
    ]
    if extra_mounts:
        for host, target in extra_mounts:
            cmd += ["-v", f"{host}:{target}:ro"]
    cmd += [
        image,
        "python", "-s", "-m", "quantlab.lab.custom_factor_runner",
        "--input", "/input", "--code", f"/code/{code_name}",
        "--output", "/output", "--mode", mode,
    ]
    return cmd


def _container_test_command(
    runtime: str,
    image: str,
    *,
    work_dir: Path | str,
    test_name: str,
    limits: dict[str, Any],
    container_name: str | None = None,
) -> list[str]:
    """Hardened pytest-mode container command (same flags as factor mode + PYTHONPATH=/work)."""
    cmd = _container_base_args(runtime, image, limits=limits, container_name=container_name)
    cmd += [
        "-e", "PYTHONPATH=/work:/opt/quantlab/src",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-v", f"{work_dir}:/work:ro",
        "-w", "/tmp",
        image,
        "python", "-s", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"/work/{test_name}",
    ]
    return cmd


def _load_result_values(output_dir: Path) -> tuple[Any, dict[str, Any] | None, dict[str, Any] | None]:
    stats = None
    err = None
    sp = output_dir / "stats.json"
    ep = output_dir / "error.json"
    if sp.exists():
        stats = _load_json(sp, None)
    if ep.exists():
        err = _load_json(ep, None)
    values = None
    rp = output_dir / "result.npz"
    if rp.exists():
        try:
            import numpy as np

            with np.load(rp, allow_pickle=False) as z:
                values = np.asarray(z["values"], dtype=np.float64)
        except Exception as exc:  # noqa: BLE001
            err = {"error_code": "E_OUTPUT_INVALID", "message": f"cannot read result.npz: {exc}"}
    return values, stats, err


# ---------------------------------------------------------------------------
# High-level execution entrypoint
# ---------------------------------------------------------------------------
def execute_code(
    store: Any,
    *,
    research_id: str,
    factor_id: str,
    version_record: dict[str, Any],
    kind: str,
    mode: str,  # factor | reference | test
    sl: Any,
    field_names: list[str],
    parameters: dict[str, Any],
    context: dict[str, Any],
    window_start_row: int,
    backend: str = "auto",
    limits: dict[str, Any] | None = None,
    keep_input: bool = False,
    extra_context: dict[str, Any] | None = None,
    execution_id: str | None = None,
) -> dict[str, Any]:
    """Execute approved factor/reference/test code on a PIT slice; return execution record.

    The returned record always carries honest backend/isolation metadata.
    ``record['values_path']`` points to ``result.npz`` when computation succeeded.
    """
    from quantlab.lab.research_data import write_input_slice

    lim = factor_limits(**(limits or {}))
    version = str(version_record.get("factor_version"))
    ver_dir = Path(store.settings.artifacts_dir) / "research" / research_id / "factors" / factor_id / "versions" / version
    # Validate version directory through the store path helper
    from quantlab.lab.custom_factor import version_dir

    ver_dir = version_dir(store, research_id, factor_id, version)
    code_hash = str(version_record.get("code_hash"))
    metadata_hash = str(version_record.get("metadata_hash"))
    code_snapshot = ver_dir / "factor.py"
    if version_record.get("definition_type") == "python":
        if not code_snapshot.exists():
            raise ExecutionError(
                f"registered snapshot missing: {code_snapshot}", code="E_ARTIFACT_MISSING"
            )
        actual_hash = _file_sha256(code_snapshot)
        if actual_hash != code_hash:
            raise ExecutionError(
                "registered factor snapshot hash mismatch (snapshot modified); re-register a new version",
                code="E_FACTOR_CONTENT_MISMATCH",
            )
    # Resolve auxiliary code (reference/test) from the workspace and hash it.
    from quantlab.lab.custom_factor import factor_reference_file

    aux_path: Path | None = None
    aux_rel: str | None = None
    reference_path: Path | None = None
    aux_paths: dict[str, Path] = {}
    if mode == "reference":
        aux_path = factor_reference_file(store, research_id, factor_id)
        if aux_path is None:
            raise ExecutionError(
                "reference.py not found in workspace tests/; add tests/reference.py "
                "(independent implementation defining compute_reference(data, context))",
                code="E_REFERENCE_MISSING",
            )
        aux_rel = f"tests/{aux_path.name}"
        aux_paths[aux_rel] = aux_path
    elif mode == "test":
        from quantlab.lab.custom_factor import factor_test_file

        aux_path = factor_test_file(store, research_id, factor_id)
        if aux_path is None:
            raise ExecutionError(
                "test file not found in workspace tests/ (tests/test_factor.py)",
                code="E_TEST_FILE_MISSING",
            )
        aux_rel = f"tests/{aux_path.name}"
        aux_paths[aux_rel] = aux_path
        # workspace tests may import the independent reference (`from reference import ...`);
        # stage the approved reference file read-only and verify its hash is approval-covered.
        reference_path = factor_reference_file(store, research_id, factor_id)
        if reference_path is not None:
            aux_paths[f"tests/{reference_path.name}"] = reference_path
    aux_hashes = {rel: _file_sha256(path) for rel, path in aux_paths.items()}
    # Present-but-changed/extra workspace tests/reference files must match the immutable
    # registered version snapshot; otherwise execution fails with E_FACTOR_CONTENT_MISMATCH
    # (restore or register a new version).  Absent optional files are not mismatches.
    from quantlab.lab.custom_factor import (
        auxiliary_snapshot_mismatch_message,
        auxiliary_snapshot_mismatches,
    )

    aux_mismatches = auxiliary_snapshot_mismatches(store, research_id, factor_id, version)
    if aux_mismatches:
        raise ExecutionError(
            auxiliary_snapshot_mismatch_message(aux_mismatches, version),
            code="E_FACTOR_CONTENT_MISMATCH",
            detail={"mismatches": aux_mismatches, "factor_version": version},
        )
    approval, reason = find_approval(
        store,
        research_id=research_id,
        factor_id=factor_id,
        factor_version=version,
        code_hash=code_hash,
        metadata_hash=metadata_hash,
        aux_hashes=aux_hashes,
    )
    exec_id = execution_id or (
        "exec_" + dt.datetime.now().strftime("%Y%m%d%H%M%S") + "_" + hashlib.sha256(
            f"{research_id}|{factor_id}|{version}|{kind}|{mode}|{time.time_ns()}".encode()
        ).hexdigest()[:8]
    )
    ex_root = execution_root(store, research_id)
    ex_dir = ex_root / exec_id
    input_dir = ex_dir / "input"
    output_dir = ex_dir / "output"
    work_dir = ex_dir / "work"
    for d in (input_dir, output_dir, work_dir):
        d.mkdir(parents=True, exist_ok=True)
    record_path = ex_dir / "record.json"
    cancel_flag = ex_dir / "cancel.flag"

    base_record: dict[str, Any] = {
        "schema": EXECUTION_SCHEMA,
        "execution_id": exec_id,
        "kind": kind,
        "mode": mode,
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": version,
        "code_hash": code_hash,
        "metadata_hash": metadata_hash,
        "auxiliary_file": aux_rel,
        "auxiliary_hash": aux_hashes.get(aux_rel) if aux_rel else None,
        "auxiliary_files": sorted(aux_hashes),
        "auxiliary_hashes": dict(aux_hashes),
        "created_at": now_iso(),
        "started_at": None,
        "finished_at": None,
        "requested_backend": backend,
        "data_version": context.get("data_version"),
        "resource_limits_requested": lim,
        "approved": approval is not None,
        "approval": (
            {k: approval.get(k) for k in ("approval_id", "approver", "review_hash", "approved_at", "scope", "isolation_claim")}
            if approval
            else None
        ),
        "warnings": [],
        "record_path": str(record_path),
    }
    if approval is None:
        rec = dict(base_record)
        rec.update(
            {
                "status": "APPROVAL_REQUIRED",
                "backend": None,
                "isolation_claim": ISOLATION_UNAVAILABLE,
                "available": False,
                "reason": reason,
                "finished_at": now_iso(),
                "warnings": [TRUSTED_WARNING],
            }
        )
        _write_json(record_path, rec)
        return rec

    req_backend = str(backend or "auto").strip().lower()
    selected, container_info = select_backend(store, req_backend)
    if selected == BACKEND_CONTAINER and not container_info.get("available"):
        rec = dict(base_record)
        rec.update(
            {
                "status": "UNAVAILABLE",
                "backend": BACKEND_CONTAINER,
                "isolation_claim": ISOLATION_UNAVAILABLE,
                "available": False,
                "reason": container_info.get("reason"),
                "install_instructions": container_info.get("install_instructions"),
                "finished_at": now_iso(),
                "backend_evidence": container_info.get("evidence"),
                "warnings": [
                    "Isolated container backend is UNAVAILABLE on this host; nothing was executed. "
                    "Use the reviewed-code approval workflow with trusted_subprocess, or enable a container runtime."
                ],
            }
        )
        _write_json(record_path, rec)
        return rec

    # Prepare work dir code copies (small; no PIT market data) before acquiring the lock
    code_copy: Path
    if mode == "factor":
        code_copy = work_dir / "factor.py"
        shutil.copyfile(code_snapshot, code_copy)
        code_copy.chmod(0o444)
    elif mode == "reference":
        assert aux_path is not None
        code_copy = work_dir / "reference.py"
        shutil.copyfile(aux_path, code_copy)
        code_copy.chmod(0o444)
    else:
        assert aux_path is not None
        code_copy = work_dir / "test_factor.py"
        shutil.copyfile(aux_path, code_copy)
        code_copy.chmod(0o444)
        shutil.copyfile(code_snapshot, work_dir / "factor.py")
        (work_dir / "factor.py").chmod(0o444)
        if reference_path is not None:
            # staged as reference.py so `from reference import compute_reference` resolves;
            # its sha256 is part of the approval auxiliary hash check above.
            ref_copy = work_dir / "reference.py"
            shutil.copyfile(reference_path, ref_copy)
            ref_copy.chmod(0o444)

    env = _sanitized_env(work_dir, extra_pythonpath=[] if mode != "test" else [work_dir])
    if mode == "test":
        cmd = [
            sys.executable, "-s", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header",
            str(code_copy.name),
        ]
    else:
        cmd = [
            sys.executable, "-s", "-m", "quantlab.lab.custom_factor_runner",
            "--input", str(input_dir), "--code", str(code_copy),
            "--output", str(output_dir), "--mode", mode,
        ]
    container_name: str | None = None
    container_runtime: str | None = None
    if selected == BACKEND_CONTAINER:
        image = str(container_info.get("image"))
        runtime = str(container_info.get("runtime"))
        container_runtime = runtime
        container_name = f"quantlab_research_{exec_id}"
        # container user 65534 needs read access to ro mounts and write access to /output
        with contextlib.suppress(OSError):
            os.chmod(output_dir, 0o777)
            os.chmod(input_dir, 0o755)
            os.chmod(work_dir, 0o755)
        if mode == "test":
            cmd = _container_test_command(
                runtime, image, work_dir=work_dir, test_name=code_copy.name,
                limits=lim, container_name=container_name,
            )
        else:
            cmd = _container_command(
                runtime, image, code_dir=work_dir, code_name=code_copy.name,
                work_dir=work_dir, input_dir=input_dir, output_dir=output_dir,
                limits=lim, mode=mode, container_name=container_name,
            )

    # Write bounded PIT input slice (never labels) INSIDE the execution lock:
    # a busy rejection (E_EXECUTION_BUSY) must never leave PIT input arrays on disk,
    # and every exit path cleans up input/*.npy unless keep_input is requested.
    ctx = dict(context)
    ctx["expected_metadata"] = {
        "factor_id": version_record.get("factor_id"),
        "factor_name": version_record.get("factor_name"),
        "factor_version": version,
        "description": version_record.get("description"),
        "mathematical_definition": version_record.get("mathematical_definition"),
        "required_fields": version_record.get("required_fields"),
        "lookback": version_record.get("lookback"),
        "frequency": version_record.get("frequency"),
        "parameters": version_record.get("parameters"),
        "direction": version_record.get("direction"),
        "source_type": version_record.get("source_type"),
        "source_reference": version_record.get("source_reference") or "",
        "author_type": version_record.get("author_type") or "agent",
        **({} if version_record.get("definition_type") == "python" else {"expression": version_record.get("expression")}),
    }
    if extra_context:
        ctx.update(extra_context)

    base_record.update(
        {
            "backend": selected,
            "isolation_claim": ISOLATION_TRUSTED if selected == BACKEND_TRUSTED else ISOLATION_CONTAINER,
            "available": True,
            "input_slice": None,
            "fields_requested": sorted(field_names),
            "labels_included": False,
            "container_name": container_name,
            "container_runtime": container_runtime,
            "runtime": container_runtime,
            "limits_enforced": (
                ["wall_timeout", "RLIMIT_CPU", "RLIMIT_FSIZE", "rss_poll_kill_approximate", "concurrency_lock", "sanitized_env", "process_group_cleanup"]
                if selected == BACKEND_TRUSTED
                else ["container:cpus", "container:memory", "container:pids", "container:no_network", "container:read_only_mounts", "container:non_root", "wall_timeout"]
            ),
            "limits_not_enforced": (
                ["filesystem_isolation", "network_isolation", "tmp_quota_not_enforced"] if selected == BACKEND_TRUSTED else []
            ),
            "warnings": [TRUSTED_WARNING] if selected == BACKEND_TRUSTED else [CONTAINER_WARNING],
        }
    )
    record_base_for_monitor = {k: v for k, v in base_record.items() if k != "record_path"}

    def _cleanup_input() -> bool:
        for f in list(input_dir.glob("*.npy")):
            with contextlib.suppress(OSError):
                f.unlink()
        return not list(input_dir.glob("*.npy"))

    run: dict[str, Any] | None = None
    try:
        with _ExecutionLock(_artifacts_root(store) / "research" / ".execution.lock"):
            slice_info = write_input_slice(
                input_dir,
                sl=sl,
                field_names=field_names,
                parameters=parameters,
                context=ctx,
                window_start_row=window_start_row,
                max_output_bytes=int(lim["max_output_bytes"]),
            )
            if selected == BACKEND_CONTAINER:
                with contextlib.suppress(OSError):
                    for f in input_dir.iterdir():
                        if f.is_file():
                            os.chmod(f, 0o644)
            base_record["input_slice"] = {k: v for k, v in slice_info.items() if k != "fields"}
            record_base_for_monitor["input_slice"] = base_record["input_slice"]
            run = _run_monitored(
                cmd,
                cwd=work_dir,
                env=env,
                work_dir=work_dir,
                limits=lim,
                cancel_flag=cancel_flag,
                record_path=record_path,
                record_base=record_base_for_monitor,
            )
    except ExecutionError as exc:
        cleaned = _cleanup_input() if not keep_input else False
        rec = dict(base_record)
        rec.update(
            {
                "status": "BUSY" if exc.code == "E_EXECUTION_BUSY" else "FAILED",
                "isolation_claim": ISOLATION_TRUSTED if selected == BACKEND_TRUSTED else (
                    ISOLATION_CONTAINER if container_info.get("available") else ISOLATION_UNAVAILABLE
                ),
                "available": True,
                "finished_at": now_iso(),
                "error": str(exc),
                "error_code": exc.code,
                "input_artifacts_cleaned": cleaned,
            }
        )
        _write_json(record_path, rec)
        if exc.code == "E_EXECUTION_BUSY":
            raise
        return rec
    except BaseException:
        if not keep_input:
            _cleanup_input()
        raise
    assert run is not None

    values, stats, err = _load_result_values(output_dir) if mode != "test" else (None, None, None)
    status = run["status"]
    error_payload = err
    if status == "SUCCEEDED" and mode != "test" and (stats is None or values is None):
        status = "FAILED"
        error_payload = err or {"error_code": "E_OUTPUT_MISSING", "message": "runner produced no result/stats"}
    if status == "SUCCEEDED" and mode == "test":
        stats = {"status": "ok", "mode": "test", "exit_code": run["exit_code"]}
    observed = {
        "wall_seconds": run["wall_seconds"],
        "cpu_time_s": (stats or {}).get("cpu_time_s"),
        "peak_memory_mb": max(
            [x for x in ((stats or {}).get("peak_memory_mb"), run.get("peak_memory_mb_polled")) if x is not None],
            default=None,
        ),
        "exit_code": run["exit_code"],
        "stdout_bytes": run.get("stdout_bytes"),
        "stderr_bytes": run.get("stderr_bytes"),
        "output_bytes": (stats or {}).get("output_bytes") if isinstance(stats, dict) else None,
        "cpu_time_source": "runner_rusage" if (stats or {}).get("cpu_time_s") is not None else "unavailable",
    }
    rec = dict(base_record)
    rec.update(
        {
            "status": status,
            "finished_at": now_iso(),
            "exit_code": run["exit_code"],
            "wall_seconds": run["wall_seconds"],
            "cpu_time_s": observed["cpu_time_s"],
            "peak_memory_mb": observed["peak_memory_mb"],
            "resource_limits_observed": observed,
            "cpu_time_source": observed["cpu_time_source"],
            "killed_for_timeout": run.get("killed_for_timeout"),
            "killed_for_memory": run.get("killed_for_memory"),
            "killed_for_cancel": run.get("killed_for_cancel"),
            "killed_for_output_limit": run.get("killed_for_output_limit"),
            "stdout": run.get("stdout"),
            "stderr": run.get("stderr"),
            "stdout_truncated": run.get("stdout_truncated"),
            "stderr_truncated": run.get("stderr_truncated"),
            "error": (error_payload or {}).get("message") if isinstance(error_payload, dict) else None,
            "error_code": (error_payload or {}).get("error_code") if isinstance(error_payload, dict) else None,
            "output_artifacts": {
                k: str(v) for k, v in {
                    "result_npz": output_dir / "result.npz" if (output_dir / "result.npz").exists() else None,
                    "stats_json": output_dir / "stats.json" if (output_dir / "stats.json").exists() else None,
                    "error_json": output_dir / "error.json" if (output_dir / "error.json").exists() else None,
                    "stdout_log": work_dir / "stdout.log",
                    "stderr_log": work_dir / "stderr.log",
                }.items() if v is not None
            },
            "values_path": str(output_dir / "result.npz") if status == "SUCCEEDED" and mode != "test" and values is not None else None,
            "result_stats": stats if isinstance(stats, dict) else None,
        }
    )
    if status == "SUCCEEDED" and mode == "factor" and isinstance(stats, dict) and int(stats.get("n_inf", 0)) > 0:
        rec["warnings"].append(
            f"factor returned {stats.get('n_inf')} +/-Inf values (converted to NaN; validation marks Inf as FAIL)"
        )
    if status == "FAILED" and error_payload is None:
        rec["error"] = f"process exited with code {run['exit_code']}"
        rec["error_code"] = "E_FACTOR_EXECUTION_FAILED"
    if not keep_input:
        rec["input_artifacts_cleaned"] = _cleanup_input()
    # Keep record path fields out of the persisted record body copy
    persisted = dict(rec)
    persisted["record_path"] = str(record_path)
    persisted["execution_dir"] = str(ex_dir)
    _write_json(record_path, persisted)
    rec["record_path"] = str(record_path)
    rec["execution_dir"] = str(ex_dir)
    return rec


# ---------------------------------------------------------------------------
# Execution status / list / cancel
# ---------------------------------------------------------------------------
def _all_execution_records(store: Any) -> list[dict[str, Any]]:
    root = _artifacts_root(store) / "research"
    out: list[dict[str, Any]] = []
    if not root.exists():
        return out
    for rec_path in root.glob("*/execution/exec_*/record.json"):
        rec = _load_json(rec_path, None)
        if isinstance(rec, dict):
            rec.setdefault("record_path", str(rec_path))
            out.append(rec)
    out.sort(key=lambda r: (str(r.get("created_at") or ""), str(r.get("execution_id") or "")))
    return out


def list_executions(store: Any, *, research_id: str | None = None, limit: int = 50) -> dict[str, Any]:
    recs = _all_execution_records(store)
    if research_id:
        recs = [r for r in recs if r.get("research_id") == research_id]
    return {
        "n": len(recs),
        "executions": [_compact_execution(r) for r in recs[-int(limit):]],
        "approvals": [
            {
                "approval_id": a.get("approval_id"),
                "research_id": a.get("research_id"),
                "factor_id": a.get("factor_id"),
                "factor_version": a.get("factor_version"),
                "code_hash": a.get("code_hash"),
                "metadata_hash": a.get("metadata_hash"),
                "approver": a.get("approver"),
                "review_hash": a.get("review_hash"),
                "approved_at": a.get("approved_at"),
                "scope": a.get("scope"),
            }
            for a in load_approvals(store)
            if (not research_id or a.get("research_id") == research_id)
        ],
    }


def _compact_execution(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "execution_id": rec.get("execution_id"),
        "kind": rec.get("kind"),
        "mode": rec.get("mode"),
        "research_id": rec.get("research_id"),
        "factor_id": rec.get("factor_id"),
        "factor_version": rec.get("factor_version"),
        "status": rec.get("status"),
        "backend": rec.get("backend"),
        "isolation_claim": rec.get("isolation_claim"),
        "approved": rec.get("approved"),
        "approver": (rec.get("approval") or {}).get("approver"),
        "started_at": rec.get("started_at") or rec.get("created_at"),
        "finished_at": rec.get("finished_at"),
        "wall_seconds": rec.get("wall_seconds"),
        "peak_memory_mb": rec.get("peak_memory_mb"),
        "error": rec.get("error"),
        "error_code": rec.get("error_code"),
        "record_path": rec.get("record_path"),
        "reason": rec.get("reason"),
    }


def execution_status(store: Any, execution_id: str, *, research_id: str | None = None) -> dict[str, Any]:
    recs = _all_execution_records(store)
    for rec in recs:
        if rec.get("execution_id") == execution_id and (not research_id or rec.get("research_id") == research_id):
            return rec
    raise ExecutionError(f"execution {execution_id!r} not found", code="E_EXECUTION_NOT_FOUND")


def cancel_execution(store: Any, execution_id: str, *, research_id: str | None = None) -> dict[str, Any]:
    rec = execution_status(store, execution_id, research_id=research_id)
    if rec.get("status") not in ("RUNNING", "STARTING"):
        return {
            "execution_id": execution_id,
            "status": rec.get("status"),
            "cancelled": False,
            "reason": f"execution already in terminal state {rec.get('status')!r}",
        }
    ex_dir = Path(rec.get("execution_dir") or Path(str(rec.get("record_path"))).parent)
    cancel_flag = ex_dir / "cancel.flag"
    cancel_flag.write_text(now_iso(), encoding="utf-8")
    pid = rec.get("pid")
    killed = False
    if isinstance(pid, int):
        try:
            os.killpg(pid, signal.SIGTERM)
            killed = True
        except Exception:  # noqa: BLE001
            with contextlib.suppress(Exception):
                os.kill(pid, signal.SIGTERM)
                killed = True
    # container executions: also ask the detected/stored runtime to stop the named container
    # (never assume "docker": use the runtime recorded on the execution, the env override, or
    # the live probe result; if no runtime is known, process-group kill is the fallback).
    container_name = rec.get("container_name")
    if rec.get("backend") == BACKEND_CONTAINER and container_name:
        runtime = str(rec.get("container_runtime") or rec.get("runtime") or "").strip().lower()
        if not runtime:
            runtime = os.environ.get("QUANTLAB_CONTAINER_RUNTIME", "").strip().lower()
        if not runtime:
            with contextlib.suppress(Exception):
                runtime = str(detect_container_runtime().get("runtime") or "").strip().lower()
        exe = shutil.which(runtime) if runtime else None
        if exe:
            with contextlib.suppress(Exception):
                subprocess.run([exe, "kill", str(container_name)], capture_output=True, text=True, timeout=3.0, check=False)
                killed = True
    deadline = time.time() + 3.0
    updated = rec
    while time.time() < deadline:
        updated = _load_json(Path(str(rec.get("record_path"))), rec)
        if updated.get("status") != "RUNNING":
            break
        time.sleep(0.1)
    if updated.get("status") == "RUNNING":
        if isinstance(pid, int):
            with contextlib.suppress(Exception):
                os.killpg(pid, signal.SIGKILL)
        updated = dict(updated)
        updated["status"] = "CANCELLED"
        updated["finished_at"] = now_iso()
        updated["killed_for_cancel"] = True
        _write_json(Path(str(rec.get("record_path"))), updated)
    return {
        "execution_id": execution_id,
        "status": updated.get("status"),
        "cancelled": updated.get("status") == "CANCELLED",
        "kill_signal_sent": killed,
        "record_path": rec.get("record_path"),
    }


__all__ = [
    "BACKEND_CONTAINER",
    "BACKEND_TRUSTED",
    "CONTAINER_WARNING",
    "DEFAULT_BACKTEST_LIMITS",
    "DEFAULT_FACTOR_LIMITS",
    "EXECUTION_SCHEMA",
    "ExecutionError",
    "ISOLATION_CONTAINER",
    "ISOLATION_TRUSTED",
    "ISOLATION_UNAVAILABLE",
    "TRUSTED_WARNING",
    "approvals_path",
    "backend_status",
    "cancel_execution",
    "clear_backend_cache",
    "detect_container_runtime",
    "execute_code",
    "execution_root",
    "execution_status",
    "factor_limits",
    "find_approval",
    "list_executions",
    "load_approvals",
    "recommended_backtest_limits",
    "record_approval",
    "select_backend",
]
