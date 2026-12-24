"""Parquet IO helpers: atomic writes, content hashing, deterministic merges."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import tempfile
from pathlib import Path

import polars as pl


def _atomic_write_bytes(data: bytes, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_name)
        raise


def frame_to_parquet_bytes(frame: pl.DataFrame) -> bytes:
    """Serialize a frame deterministically (no timestamps embedded)."""
    buf = io.BytesIO()
    frame.write_parquet(buf)
    return buf.getvalue()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_parquet_atomic(frame: pl.DataFrame, path: Path) -> str:
    """Write ``frame`` atomically to ``path`` and return sha256 of the bytes."""
    data = frame_to_parquet_bytes(frame)
    _atomic_write_bytes(data, path)
    return sha256_bytes(data)


def write_bytes_atomic(data: bytes, path: Path) -> str:
    """Write raw bytes atomically to ``path`` and return sha256 of the bytes."""
    _atomic_write_bytes(data, path)
    return sha256_bytes(data)


def read_parquet(path: Path) -> pl.DataFrame:
    return pl.read_parquet(path)


def merge_frames(
    existing: pl.DataFrame | None,
    new: pl.DataFrame,
    *,
    primary_key: tuple[str, ...],
    sort_keys: tuple[str, ...],
) -> pl.DataFrame:
    """Merge frames keeping the newest row for duplicate primary keys.

    ``new`` rows win over ``existing`` rows with the same key. The result is
    sorted by ``sort_keys`` so repeated runs produce byte-identical data.
    """
    schema = new.schema
    if existing is not None and existing.height > 0:
        existing = existing.cast(schema)
        combined = pl.concat([existing, new], how="vertical")
    else:
        combined = new
    combined = combined.unique(subset=list(primary_key), keep="last")
    return combined.sort(list(sort_keys))
