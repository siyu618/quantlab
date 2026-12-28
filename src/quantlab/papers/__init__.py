"""Phase 5 paper research pipeline.

Local paper registry, PDF reader/evidence, structured understanding, formula
translation with independent reference checks, replication planner, Spec V2
generation, comparison, structured knowledge base and offline reports.

All paper content is treated as untrusted research data: extracted text is
never executed, and instruction-like strings are flagged for review only.
Local PDF files live under ``<artifacts_dir>/papers/files`` (never committed).
"""

from __future__ import annotations

__all__ = ["papers_root"]


def papers_root(settings_or_store):
    from pathlib import Path

    settings = getattr(settings_or_store, "settings", settings_or_store)
    root = Path(settings.artifacts_dir) / "papers"
    root.mkdir(parents=True, exist_ok=True)
    return root
