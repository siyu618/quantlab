"""Common response envelopes, pagination, sanitization and CSV helpers."""

from __future__ import annotations

import csv
import io
import math
import re
from typing import Any

from quantlab.web.config import ModeContext, clean_number

_SCRIPT_RE = re.compile(r"(?is)<\s*(script|style|iframe|object|embed)[^>]*>.*?<\s*/\s*\1\s*>")
_TAG_RE = re.compile(r"(?s)<[^>]+>")
_JS_URL_RE = re.compile(r"(?i)javascript\s*:")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ABS_PATH_RE = re.compile(r"/(?:Users|home|private|var|tmp|Volumes|opt)/[^\s\"'<>]+")


def sanitize_text(value: Any, *, max_len: int = 20000) -> str | None:
    """Defensive text sanitizer for untrusted logs/markdown/report/paper text.

    This is API-side hygiene only (strip control chars, active HTML blocks,
    javascript: URLs and absolute local paths).  The frontend renders all text
    as text (never unsanitized HTML) and KaTeX only for validated formulas.
    """
    if value is None:
        return None
    text = str(value)
    text = _CTRL_RE.sub("", text)
    text = _SCRIPT_RE.sub("", text)
    text = _JS_URL_RE.sub("blocked:", text)
    text = _ABS_PATH_RE.sub("<path>", text)
    if len(text) > max_len:
        text = text[:max_len] + "…"
    return text


def sanitize_deep(value: Any, *, max_len: int = 8000, depth: int = 0) -> Any:
    """Recursively sanitize strings and drop NaN/inf numbers in JSON payloads."""
    if depth > 12:
        return None
    if isinstance(value, str):
        return sanitize_text(value, max_len=max_len)
    if isinstance(value, dict):
        return {
            sanitize_text(k, max_len=200) or "": sanitize_deep(v, max_len=max_len, depth=depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        if len(value) > 1000:
            value = value[:1000]
        return [sanitize_deep(v, max_len=max_len, depth=depth + 1) for v in value]
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    return value


def envelope(ctx: Any, payload: dict[str, Any], *, source: str, as_of: str | None = None) -> dict[str, Any]:
    base = ctx.base_envelope()
    out = dict(payload)
    out.update(base)  # mode/version fields are authoritative from context
    out["source"] = source
    if as_of is not None:
        out["as_of"] = as_of
    if getattr(ctx, "mode", None) == "DEMO":
        out["synthetic_demo"] = True
        out["demo_label"] = "SYNTHETIC DEMO DATA — not real market data, not forward evidence, not real fills"
    return out


def page_meta(total: int, limit: int, offset: int) -> dict[str, Any]:
    return {
        "limit": limit,
        "offset": offset,
        "total": total,
        "has_more": offset + limit < total,
        "page": offset // limit + 1 if limit else 1,
    }


def paginate(items: list[Any], limit: int, offset: int) -> tuple[list[Any], dict[str, Any]]:
    total = len(items)
    return items[offset : offset + limit], page_meta(total, limit, offset)


def sort_items(items: list[dict[str, Any]], sort: str | None, allowed: dict[str, str], default: str) -> list[dict[str, Any]]:
    key = sort or default
    desc = key.startswith("-")
    field = key[1:] if desc else key
    if field not in allowed:
        raise ValueError(f"invalid sort field {key!r}; allowed: {sorted(allowed)}")

    def _val(row: dict[str, Any]) -> tuple[bool, Any]:
        v = row.get(field)
        if v is None:
            return (True, 0)
        if isinstance(v, (int, float)):
            return (False, v)
        return (False, str(v))

    out = sorted(items, key=_val, reverse=desc)
    if desc:
        # keep nulls last even in descending order
        return [r for r in out if r.get(field) is not None] + [r for r in out if r.get(field) is None]
    return out


_PLAIN_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_FORMULA_PREFIX_RE = re.compile(r"^[=+\-@\t\r]")


def csv_safe_cell(value: Any) -> str:
    """Neutralise spreadsheet formula injection for untrusted CSV cell text.

    Mirrors the frontend ``rowsToCsv`` guard: cells beginning with ``= + - @``,
    TAB or CR are prefixed with an apostrophe, except plain numeric values such as
    ``-1.5``.  Null renders as an empty cell.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, float):
        text = f"{value:.8f}".rstrip("0").rstrip(".") if abs(value) < 1e-4 and value != 0 else str(value)
    else:
        text = str(value)
    if _FORMULA_PREFIX_RE.match(text) and not _PLAIN_NUMBER_RE.match(text):
        return "'" + text
    return text


def to_csv(columns: list[tuple[str, str]], rows: list[dict[str, Any]]) -> str:
    """Render rows as CSV (UTF-8 BOM + formula-injection guard) with a column allowlist."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([csv_safe_cell(label) for _, label in columns])
    for r in rows:
        writer.writerow([csv_safe_cell(r.get(key)) for key, _ in columns])
    return "\ufeff" + buf.getvalue()


def error_payload(code: str, message: str, *, status: int, detail: Any = None, mode: ModeContext | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "error": {
            "code": code,
            "message": sanitize_text(message),
            "detail": sanitize_deep(detail) if detail is not None else None,
            "status": status,
        },
        "status": status,
    }
    if mode is not None:
        body["data_mode"] = mode.mode
    return body


def compact_list(items: list[Any], limit: int = 20) -> dict[str, Any]:
    """Summarize a potentially long list without dumping thousands of rows."""
    return {"count": len(items), "items": items[:limit], "truncated": len(items) > limit}


def fnum(value: Any) -> float | None:
    return clean_number(value)
