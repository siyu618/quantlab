"""Machine-readable JSON response envelope and stable error codes.

Every Phase 4 agent-callable CLI command supports ``--json`` and returns the
same top-level structure so an agent runtime never needs to parse prose or
dump raw price data into its context:

    {
      "success": bool,
      "status": str,
      "summary": str,
      "warnings": [str],
      "errors": [{"code": str, "message": str, "detail": ...}],
      "metrics": {...},
      "artifacts": {...},
      "next_actions": [str],
      ...command-specific keys...
    }
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np


class ErrorCode:
    INVALID_SPEC = "E_INVALID_SPEC"
    SPEC_NOT_FOUND = "E_SPEC_NOT_FOUND"
    SPEC_IMMUTABLE = "E_SPEC_IMMUTABLE"
    SPEC_VERSION_CONFLICT = "E_SPEC_VERSION_CONFLICT"
    DATA_UNAVAILABLE = "E_DATA_UNAVAILABLE"
    DATA_VERSION_MISMATCH = "E_DATA_VERSION_MISMATCH"
    BENCHMARK_INVALID = "E_BENCHMARK_INVALID"
    WORKFLOW_FAILED = "E_WORKFLOW_FAILED"
    WORKFLOW_STEP_FAILED = "E_WORKFLOW_STEP_FAILED"
    WORKFLOW_BUDGET_EXCEEDED = "E_WORKFLOW_BUDGET_EXCEEDED"
    MEMORY_NOT_FOUND = "E_MEMORY_NOT_FOUND"
    QUALITY_GATE_FAILED = "E_QUALITY_GATE_FAILED"
    REVIEW_PENDING = "E_REVIEW_PENDING"
    INTERNAL = "E_INTERNAL"


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return [_clean(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    return obj


def ok(
    summary: str,
    *,
    status: str = "ok",
    metrics: dict[str, Any] | None = None,
    artifacts: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    next_actions: list[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "success": True,
        "status": status,
        "summary": summary,
        "warnings": list(warnings or []),
        "errors": [],
        "metrics": metrics or {},
        "artifacts": artifacts or {},
        "next_actions": list(next_actions or []),
    }
    payload.update(extra)
    return _clean(payload)


def fail(
    code: str,
    message: str,
    *,
    status: str = "error",
    detail: Any = None,
    summary: str | None = None,
    warnings: list[str] | None = None,
    next_actions: list[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "success": False,
        "status": status,
        "summary": summary or f"{code}: {message}",
        "warnings": list(warnings or []),
        "errors": [{"code": code, "message": message, "detail": detail}],
        "metrics": {},
        "artifacts": {},
        "next_actions": list(next_actions or []),
    }
    payload.update(extra)
    return _clean(payload)


def emit(payload: dict[str, Any], *, as_json: bool, json_path: str | Path | None = None) -> None:
    import typer

    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str)
    if json_path is not None:
        p = Path(json_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if as_json:
        typer.echo(text)
    else:
        typer.echo(str(payload.get("summary") or ""))
        for w in payload.get("warnings") or []:
            typer.echo(f"WARNING: {w}")
        for e in payload.get("errors") or []:
            typer.echo(f"ERROR {e.get('code')}: {e.get('message')}")
        metrics = payload.get("metrics") or {}
        if metrics:
            typer.echo(json.dumps(metrics, ensure_ascii=False, indent=2, sort_keys=True, default=str))
        arts = payload.get("artifacts") or {}
        for k, v in arts.items():
            typer.echo(f"artifact[{k}]: {v}")
        for a in payload.get("next_actions") or []:
            typer.echo(f"next: {a}")
    if not payload.get("success"):
        raise typer.Exit(code=1)
