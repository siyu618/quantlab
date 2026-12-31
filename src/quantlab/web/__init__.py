"""QuantLab web workspace (Phase 8): read-only workspace API + Phase 8.3 local
authenticated AI Assistant & Job Center APIs.

Production sources (SQLite/Parquet, artifacts) are opened strictly read-only by
the existing GET API; the assistant execution layer writes only its own isolated
runtime directory.
"""

from __future__ import annotations

from typing import Any

__all__ = ["create_app"]


def __getattr__(name: str) -> Any:
    if name == "create_app":
        from quantlab.web.app import create_app

        return create_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
