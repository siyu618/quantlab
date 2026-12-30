"""QuantLab read-only web workspace (Phase 8).

FastAPI backend + static React frontend.  Production sources (SQLite/Parquet,
artifacts) are opened strictly read-only; no write endpoints exist.
"""

from __future__ import annotations

__all__ = ["create_app"]

from quantlab.web.app import create_app  # noqa: E402
