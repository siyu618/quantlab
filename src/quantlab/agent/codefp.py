"""Implementation fingerprint for Phase 4 agent/study code.

Combines the existing Phase 2-3.5 fingerprint with hashes of the Phase 4 agent
modules + CLI so code changes invalidate workflow checkpoints and study engine
caches even after a clean commit (existing fingerprint CODE_GROUPS do not list
the agent package).
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def _agent_files() -> list[Path]:
    root = Path(__file__).resolve().parents[3]
    files = sorted((root / "src" / "quantlab" / "agent").glob("*.py"))
    cli = root / "src" / "quantlab" / "cli.py"
    if cli.exists():
        files.append(cli)
    return files


def agent_code_hash() -> str:
    h = hashlib.sha256()
    for p in _agent_files():
        try:
            h.update(p.name.encode("utf-8"))
            h.update(p.read_bytes())
        except OSError:
            continue
    return h.hexdigest()[:16]


def combined_implementation_fingerprint() -> str:
    try:
        from quantlab.experiments.fingerprint import compute_implementation_fingerprint

        base = compute_implementation_fingerprint().fingerprint
    except Exception:  # noqa: BLE001
        base = "unknown"
    return f"{base}-{agent_code_hash()}"


def engine_code_fingerprint() -> str:
    """Fingerprint for portfolio-engine run caches: base engine/factor/data/execution code
    plus the Phase 4 study_common wrapper; narrative/report-only edits do not invalidate
    deterministic engine artifacts."""
    try:
        from quantlab.experiments.fingerprint import compute_implementation_fingerprint

        base = compute_implementation_fingerprint().fingerprint
    except Exception:  # noqa: BLE001
        base = "unknown"
    h = hashlib.sha256()
    p = Path(__file__).resolve().with_name("study_common.py")
    if p.exists():
        h.update(p.read_bytes())

    return f"{base}-{h.hexdigest()[:12]}"
