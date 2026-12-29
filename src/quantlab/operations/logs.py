"""Structured JSON operation logs with trace_id spanning the daily chain.

Log lines are single JSON objects appended to ``<artifacts>/logs/operations.jsonl``
(one file per deployment, deterministic structure)::

    {"ts": "...Z", "level": "INFO", "component": "daily_pipeline",
     "event": "step_finished", "trace_id": "tr_...", "run_id": "...", ...}

No external log service, Prometheus, Grafana or Elasticsearch is used.  A
metrics exporter interface is reserved in :mod:`quantlab.operations.health`.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import json
import threading
from pathlib import Path
from typing import Any

from quantlab.paper.util import atomic_write_text

_CURRENT_TRACE: contextvars.ContextVar[str | None] = contextvars.ContextVar("quantlab_trace_id", default=None)
_LOG_DIR: Path | None = None
_LOCK = threading.Lock()

STAGES = [
    "daily_run", "data_update", "signal", "prediction", "order", "trade",
    "settlement", "account", "report", "audit",
]


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def new_trace_id(prefix: str = "tr") -> str:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S")
    return f"{prefix}_{stamp}_{threading.get_ident() & 0xFFFF:04x}"


def set_current_trace(trace_id: str | None) -> None:
    _CURRENT_TRACE.set(trace_id)


def current_trace() -> str | None:
    return _CURRENT_TRACE.get()


def bind_log_dir(path: Path | str | None) -> None:
    global _LOG_DIR
    _LOG_DIR = Path(path) if path is not None else None


def log_dir_for(store: Any) -> Path:
    return Path(store.settings.artifacts_dir) / "logs"


def log_file_for(store_or_dir: Any) -> Path:
    if isinstance(store_or_dir, (str, Path)):
        p = Path(store_or_dir)
        if p.suffix == ".jsonl":
            return p
        if p.name == "logs":
            return p / "operations.jsonl"
        return p / "logs" / "operations.jsonl"
    return log_dir_for(store_or_dir) / "operations.jsonl"


class StructuredLogger:
    def __init__(self, component: str):
        self.component = component

    def _emit(self, level: str, event: str, fields: dict[str, Any]) -> None:
        rec: dict[str, Any] = {
            "ts": _now(), "level": level, "component": self.component, "event": event,
            "trace_id": fields.pop("trace_id", None) or current_trace(),
        }
        rec.update(fields)
        line = json.dumps(rec, ensure_ascii=False, sort_keys=True, default=str)
        directory = _LOG_DIR
        if directory is not None:
            try:
                directory.mkdir(parents=True, exist_ok=True)
                with _LOCK, (directory / "operations.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except Exception:  # noqa: BLE001
                pass

    def info(self, event: str, **fields: Any) -> dict[str, Any]:
        self._emit("INFO", event, fields)
        return {"event": event, **fields}

    def warning(self, event: str, **fields: Any) -> dict[str, Any]:
        self._emit("WARNING", event, fields)
        return {"event": event, **fields}

    def error(self, event: str, **fields: Any) -> dict[str, Any]:
        self._emit("ERROR", event, fields)
        return {"event": event, **fields}


def get_logger(component: str) -> StructuredLogger:
    return StructuredLogger(component)


def log_event(store: Any, component: str, event: str, level: str = "INFO", **fields: Any) -> None:
    """Write a structured log line to the store's artifacts log directory."""
    saved = _LOG_DIR
    bind_log_dir(log_dir_for(store))
    try:
        getattr(get_logger(component), "info" if level.upper() == "INFO" else "warning" if level.upper() == "WARNING" else "error")(event, **fields)
    finally:
        bind_log_dir(saved)


def read_logs(
    store_or_path: Any,
    *,
    limit: int = 200,
    level: str | None = None,
    errors_only: bool = False,
    trace_id: str | None = None,
    component: str | None = None,
    event: str | None = None,
) -> list[dict[str, Any]]:
    path = log_file_for(store_or_path)
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if errors_only and rec.get("level") not in ("ERROR", "CRITICAL"):
                continue
            if level and rec.get("level") != level.upper():
                continue
            if trace_id and rec.get("trace_id") != trace_id:
                continue
            if component and rec.get("component") != component:
                continue
            if event and rec.get("event") != event:
                continue
            out.append(rec)
    return out[-limit:] if limit else out


def trace_timeline(store_or_path: Any, trace_id: str, *, limit: int = 1000) -> dict[str, Any]:
    entries = read_logs(store_or_path, trace_id=trace_id, limit=limit)
    by_stage: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        stage = str(e.get("stage") or e.get("component") or "unknown")
        by_stage.setdefault(stage, []).append(e)
    return {
        "schema": "quantlab.trace_timeline.v1",
        "trace_id": trace_id,
        "n_entries": len(entries),
        "stages_seen": sorted(by_stage),
        "stage_order_expected": STAGES,
        "entries": entries,
        "by_stage": by_stage,
    }


def summarize_logs(store_or_path: Any) -> dict[str, Any]:
    entries = read_logs(store_or_path, limit=0)
    by_level: dict[str, int] = {}
    by_component: dict[str, int] = {}
    traces = set()
    for e in entries:
        by_level[str(e.get("level"))] = by_level.get(str(e.get("level")), 0) + 1
        by_component[str(e.get("component"))] = by_component.get(str(e.get("component")), 0) + 1
        if e.get("trace_id"):
            traces.add(e["trace_id"])
    return {
        "schema": "quantlab.log_summary.v1",
        "n_entries": len(entries),
        "by_level": by_level,
        "by_component": by_component,
        "n_traces": len(traces),
        "errors": by_level.get("ERROR", 0),
        "latest_ts": entries[-1]["ts"] if entries else None,
    }


def write_log_index(store: Any, entries: list[dict[str, Any]]) -> Path:
    path = log_dir_for(store) / f"index_{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    atomic_write_text(path, json.dumps(entries, ensure_ascii=False, indent=2, default=str) + "\n")
    return path
