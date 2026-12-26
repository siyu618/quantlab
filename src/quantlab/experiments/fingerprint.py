"""Unified implementation fingerprint for experiment result reuse (Phase 3.2).

Phase 3.1 batch jobs only keyed reuse on ``data_version`` + ``config_hash`` +
``spec_hash``.  Changing engine, execution, factor or selection code could
silently reuse stale results.  This module builds a deterministic fingerprint
of the *implementation* that affects backtest results:

* ``engine_hash`` — backtest/portfolio engine, bar preparation, config,
  corporate actions, accounting, universe filtering and runner orchestration;
* ``strategy_hash`` — strategy registry + selection / rebalancing logic;
* ``factor_hash`` — factor registry, library, computation and preprocessing;
* ``execution_hash`` — cost model, trading rules and order models;
* ``data_hash`` — data portal / loading / parquet processing logic;
* ``dependency_hash`` — versions of key numeric / data dependencies + Python.

Documentation-only changes (``docs/``, ``skills/``, ``*.md`` at repo root,
``README.md``/``AGENTS.md``/``CLAUDE.md``) do **not** change the fingerprint
and are ignored by the git dirty fingerprint.  The git commit SHA itself is
recorded as provenance metadata but is intentionally *not* part of the
fingerprint, so a docs-only commit does not invalidate results.

``compute_implementation_fingerprint`` supports content overrides so tests can
simulate implementation edits without touching source files.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Source-file groups (paths relative to the repository root).  Only files whose
# bytes influence backtest / factor results belong here.
CODE_GROUPS: dict[str, tuple[str, ...]] = {
    "engine_hash": (
        "src/quantlab/portfolio/engine.py",
        "src/quantlab/portfolio/data.py",
        "src/quantlab/portfolio/config.py",
        "src/quantlab/portfolio/corporate_actions.py",
        "src/quantlab/portfolio/metrics.py",
        "src/quantlab/portfolio/runner.py",
        "src/quantlab/portfolio/factors.py",
        "src/quantlab/accounting/account.py",
        "src/quantlab/universe/universe.py",
        "src/quantlab/universe/statuses.py",
        "src/quantlab/universe/calendar.py",
        "src/quantlab/backtest/engine.py",
        "src/quantlab/backtest/metrics.py",
        "src/quantlab/backtest/runner.py",
        "src/quantlab/experiments/batch.py",
    ),
    "strategy_hash": (
        "src/quantlab/strategies/registry.py",
        "src/quantlab/portfolio/selection.py",
    ),
    "factor_hash": (
        "src/quantlab/factors/base.py",
        "src/quantlab/factors/registry.py",
        "src/quantlab/factors/compute.py",
        "src/quantlab/factors/compute_engine.py",
        "src/quantlab/factors/preprocessing.py",
        "src/quantlab/factors/cache.py",
        "src/quantlab/factors/library/__init__.py",
        "src/quantlab/factors/library/common.py",
        "src/quantlab/factors/library/liquidity.py",
        "src/quantlab/factors/library/momentum.py",
        "src/quantlab/factors/library/price_volume.py",
        "src/quantlab/factors/library/technical.py",
        "src/quantlab/factors/library/volatility.py",
        "src/quantlab/factors/library/volume.py",
        "src/quantlab/factors/library/market_cap.py",
        "src/quantlab/factors/library/risk_liquidity.py",
        "src/quantlab/factors/library/float_structure.py",
        "src/quantlab/factors/share_pit.py",
    ),
    "execution_hash": (
        "src/quantlab/execution/costs.py",
        "src/quantlab/execution/models.py",
        "src/quantlab/execution/rules.py",
    ),
    "data_hash": (
        "src/quantlab/data/portal.py",
        "src/quantlab/data/sync.py",
        "src/quantlab/storage/store.py",
        "src/quantlab/storage/parquet.py",
        "src/quantlab/schemas.py",
    ),
}

KEY_DEPENDENCIES: tuple[str, ...] = (
    "numpy",
    "polars",
    "pandas",
    "pyarrow",
    "duckdb",
    "akshare",
    "typer",
    "pydantic",
    "PyYAML",
)

DOC_PREFIXES: tuple[str, ...] = ("docs/", "skills/", "artifacts/", "data/")
ROOT_DOC_NAMES: frozenset[str] = frozenset(
    {"README.md", "AGENTS.md", "CLAUDE.md", "CHANGELOG.md"}
)


def default_repo_root() -> Path:
    # src/quantlab/experiments/fingerprint.py -> repo root
    return Path(__file__).resolve().parents[3]


def is_documentation_path(path: str) -> bool:
    """True when a repo-relative path is documentation / non-code."""
    p = str(path).replace("\\", "/").lstrip("./")
    if p.startswith(DOC_PREFIXES):
        return True
    if "/" not in p and p in ROOT_DOC_NAMES:
        return True
    return p.lower().endswith((".md", ".mdx", ".rst", ".txt"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_hash(repo_root: Path, rel: str, overrides: Mapping[str, str | bytes] | None) -> str:
    if overrides and rel in overrides:
        val = overrides[rel]
        raw = val.encode("utf-8") if isinstance(val, str) else bytes(val)
        return _sha256_bytes(raw)
    path = repo_root / rel
    if not path.exists():
        return "missing"
    return _sha256_bytes(path.read_bytes())


def _group_hash(
    repo_root: Path,
    files: tuple[str, ...],
    overrides: Mapping[str, str | bytes] | None,
) -> str:
    entries = [(rel, _file_hash(repo_root, rel, overrides)) for rel in sorted(files)]
    blob = json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
    return _sha256_bytes(blob.encode("utf-8"))[:16]


def _dependency_versions(overrides: Mapping[str, str] | None) -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in KEY_DEPENDENCIES:
        if overrides and name in overrides:
            versions[name] = str(overrides[name])
            continue
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "missing"
    import sys

    versions["python"] = f"{sys.version_info.major}.{sys.version_info.minor}"
    return dict(sorted(versions.items()))


def _git(repo_root: Path, args: list[str]) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def git_state(
    repo_root: Path,
    *,
    overrides: Mapping[str, str | bytes] | None = None,
    run_git: bool = True,
) -> dict[str, Any]:
    """Return git commit + code-only dirty fingerprint.

    Dirty fingerprint hashes only modified/untracked files that are *not*
    documentation, so editing docs alone leaves it clean.  Overrides are
    treated as dirty code files when they are not documentation.
    """
    commit = None
    dirty_entries: list[tuple[str, str]] = []
    if run_git:
        commit_out = _git(repo_root, ["rev-parse", "HEAD"])
        commit = commit_out.strip() if commit_out else None
        status = _git(repo_root, ["status", "--porcelain=v1", "-z"])
        if status:
            tokens = status.split("\0")
            i = 0
            while i < len(tokens):
                tok = tokens[i]
                i += 1
                if not tok:
                    continue
                code = tok[:2]
                path = tok[3:] if len(tok) > 3 else ""
                if ("R" in code or "C" in code) and i < len(tokens):
                    # rename/copy: next token is source path
                    i += 1
                if not path or is_documentation_path(path):
                    continue
                full = repo_root / path
                if full.exists() and full.is_file():
                    dirty_entries.append((path, _sha256_bytes(full.read_bytes())))
                else:
                    dirty_entries.append((path, "deleted"))
    if overrides:
        for rel, val in overrides.items():
            if is_documentation_path(rel):
                continue
            raw = val.encode("utf-8") if isinstance(val, str) else bytes(val)
            dirty_entries.append((str(rel), _sha256_bytes(raw)))
    dirty_entries.sort()
    if dirty_entries:
        blob = json.dumps(dirty_entries, ensure_ascii=False, separators=(",", ":"))
        dirty_fp = _sha256_bytes(blob.encode("utf-8"))[:16]
    else:
        dirty_fp = "clean"
    return {
        "git_commit": commit,
        "git_dirty": bool(dirty_entries),
        "git_dirty_fingerprint": dirty_fp,
        "git_dirty_files": [p for p, _ in dirty_entries][:50],
    }


@dataclass(frozen=True)
class ImplementationFingerprint:
    fingerprint: str
    engine_hash: str
    strategy_hash: str
    factor_hash: str
    execution_hash: str
    data_hash: str
    dependency_hash: str
    git_commit: str | None
    git_dirty: bool
    git_dirty_fingerprint: str
    files: tuple[tuple[str, str], ...] = ()
    dependency_versions: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "engine_hash": self.engine_hash,
            "strategy_hash": self.strategy_hash,
            "factor_hash": self.factor_hash,
            "execution_hash": self.execution_hash,
            "data_hash": self.data_hash,
            "dependency_hash": self.dependency_hash,
            "git_commit": self.git_commit,
            "git_dirty": self.git_dirty,
            "git_dirty_fingerprint": self.git_dirty_fingerprint,
            "files": [[p, h] for p, h in self.files],
            "dependency_versions": dict(self.dependency_versions),
        }

    @property
    def metadata(self) -> dict[str, Any]:
        """Compact metadata fields recorded with experiments."""
        return {
            "implementation_fingerprint": self.fingerprint,
            "engine_hash": self.engine_hash,
            "strategy_hash": self.strategy_hash,
            "factor_hash": self.factor_hash,
            "execution_hash": self.execution_hash,
            "data_hash": self.data_hash,
            "dependency_hash": self.dependency_hash,
            "git_commit": self.git_commit,
            "git_dirty_fingerprint": self.git_dirty_fingerprint,
        }


def compute_implementation_fingerprint(
    repo_root: Path | str | None = None,
    *,
    overrides: Mapping[str, str | bytes] | None = None,
    dependency_overrides: Mapping[str, str] | None = None,
    git_commit: str | None = None,
    git_dirty_fingerprint: str | None = None,
    run_git: bool = True,
) -> ImplementationFingerprint:
    """Compute the implementation fingerprint.

    ``overrides`` maps repo-relative source paths to replacement contents
    (tests simulate strategy/execution/engine edits this way).  Documentation
    overrides never affect the fingerprint.  When git metadata is supplied
    explicitly it is used instead of invoking git.
    """
    root = Path(repo_root) if repo_root is not None else default_repo_root()
    code_overrides = (
        {k: v for k, v in overrides.items() if not is_documentation_path(k)}
        if overrides
        else None
    )
    group_hashes = {
        group: _group_hash(root, files, code_overrides)
        for group, files in sorted(CODE_GROUPS.items())
    }
    deps = _dependency_versions(dependency_overrides)
    dep_blob = json.dumps(deps, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    dependency_hash = _sha256_bytes(dep_blob.encode("utf-8"))[:16]
    if git_commit is not None or git_dirty_fingerprint is not None:
        gstate = {
            "git_commit": git_commit,
            "git_dirty": bool(
                git_dirty_fingerprint and git_dirty_fingerprint != "clean"
            ),
            "git_dirty_fingerprint": git_dirty_fingerprint or "clean",
            "git_dirty_files": [],
        }
    else:
        gstate = git_state(root, overrides=overrides, run_git=run_git)

    blob_obj = {
        "engine_hash": group_hashes["engine_hash"],
        "strategy_hash": group_hashes["strategy_hash"],
        "factor_hash": group_hashes["factor_hash"],
        "execution_hash": group_hashes["execution_hash"],
        "data_hash": group_hashes["data_hash"],
        "dependency_hash": dependency_hash,
        "git_dirty_fingerprint": gstate["git_dirty_fingerprint"],
    }
    canonical = json.dumps(blob_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    fingerprint = _sha256_bytes(canonical.encode("utf-8"))[:16]
    files = tuple(
        sorted(
            (rel, _file_hash(root, rel, code_overrides))
            for group_files in CODE_GROUPS.values()
            for rel in group_files
        )
    )
    return ImplementationFingerprint(
        fingerprint=fingerprint,
        engine_hash=group_hashes["engine_hash"],
        strategy_hash=group_hashes["strategy_hash"],
        factor_hash=group_hashes["factor_hash"],
        execution_hash=group_hashes["execution_hash"],
        data_hash=group_hashes["data_hash"],
        dependency_hash=dependency_hash,
        git_commit=gstate["git_commit"],
        git_dirty=bool(gstate["git_dirty"]),
        git_dirty_fingerprint=gstate["git_dirty_fingerprint"],
        files=files,
        dependency_versions=tuple(sorted(deps.items())),
    )


def merge_shard_records(
    shard_records: list[list[dict[str, Any]]],
    *,
    expected_fingerprint: str | None = None,
    require_same_implementation: bool = True,
    data_version: str | None = None,
) -> list[dict[str, Any]]:
    """Merge shard result lists, refusing to mix implementation versions.

    Raises ``ValueError`` if records carry different implementation
    fingerprints (or data versions when supplied), so shards computed under
    different code can never be silently combined.
    """
    fingerprints: set[str] = set()
    versions: set[str] = set()
    out: list[dict[str, Any]] = []
    for shard in shard_records:
        for rec in shard:
            if rec.get("status") not in ("ok", None):
                continue
            fp = rec.get("implementation_fingerprint")
            if fp:
                fingerprints.add(str(fp))
            dv = rec.get("data_version")
            if dv:
                versions.add(str(dv))
            out.append(rec)
    if require_same_implementation and len(fingerprints) > 1:
        raise ValueError(
            "refusing to merge shard results from different implementation fingerprints: "
            + ", ".join(sorted(fingerprints))
        )
    if expected_fingerprint is not None and fingerprints and fingerprints != {expected_fingerprint}:
        raise ValueError(
            f"shard results implementation {sorted(fingerprints)} != expected {expected_fingerprint}"
        )
    if data_version is not None and versions and versions != {data_version}:
        raise ValueError(
            f"shard results data_version {sorted(versions)} != expected {data_version}"
        )
    return out
