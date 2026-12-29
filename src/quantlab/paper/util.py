"""Shared utilities for Phase 7 paper trading: decimals, time, ids, atomic IO."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

CST = dt.timezone(dt.timedelta(hours=8))
MARKET_OPEN = dt.time(9, 30)
MARKET_CLOSE = dt.time(15, 0)
MONEY_Q = Decimal("0.01")
PRICE_Q = Decimal("0.0001")
QTY_Q = Decimal("0.0001")
NAV_Q = Decimal("0.000001")


def D(value: Any) -> Decimal:
    """Convert int/float/str/Decimal to Decimal without binary float noise."""
    if isinstance(value, Decimal):
        return value
    if value is None:
        return Decimal("0")
    if isinstance(value, float):
        return Decimal(repr(value))
    return Decimal(str(value))


def money(value: Any) -> Decimal:
    return D(value).quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def price(value: Any) -> Decimal:
    return D(value).quantize(PRICE_Q, rounding=ROUND_HALF_UP)


def dec_str(value: Any, q: Decimal = MONEY_Q) -> str:
    """Canonical decimal string persisted in SQLite (never float drift)."""
    return format(D(value).quantize(q, rounding=ROUND_HALF_UP), "f")


def fnum(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def cst_now(now: dt.datetime | None = None) -> dt.datetime:
    n = now or dt.datetime.now(dt.UTC)
    return n.astimezone(CST)


def cst_dt(day: dt.date, t: dt.time) -> dt.datetime:
    return dt.datetime.combine(day, t, tzinfo=CST)


def iso_ts(t: dt.datetime | None = None) -> str:
    t = t or dt.datetime.now(dt.UTC)
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.UTC)
    return t.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def iso_day(d: dt.date | str | None) -> str | None:
    if d is None:
        return None
    if isinstance(d, str):
        return d[:10]
    return d.isoformat()


def parse_day(value: Any) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except Exception:  # noqa: BLE001
        return None


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_json(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_json(path: Path, payload: Any, *, indent: int = 2) -> None:
    atomic_write_text(Path(path), json.dumps(payload, ensure_ascii=False, indent=indent, sort_keys=True, default=str) + "\n")


def read_json(path: Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def write_once_json(path: Path, payload: dict[str, Any]) -> str:
    """Write-once JSON file; identical rewrite is a no-op, different content raises."""
    p = Path(path)
    if p.exists():
        old = read_json(p)
        if canonical_json(old) == canonical_json(payload):
            return "already_identical"
        raise RuntimeError(f"refusing to overwrite immutable file {p}: content differs")
    write_json(p, payload)
    return "written"
