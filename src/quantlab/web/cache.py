"""Small in-process TTL cache keyed by data mode, versions and query params.

Cache keys explicitly include: data mode, replay window, warehouse data
version, source DB/artifact signature (mtime/size) and query parameters, so
writes to the underlying sources invalidate cached responses.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    evictions: int = 0
    entries: int = 0
    coalesced: int = 0


def file_signature(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in paths:
        try:
            st = p.stat()
            h.update(f"{p.name}:{st.st_size}:{st.st_mtime_ns};".encode())
        except OSError:
            h.update(f"{p.name}:missing;".encode())
        # include WAL/SHM sidecars so unmerged WAL commits invalidate too
        for suffix in ("-wal", "-shm"):
            sp = Path(str(p) + suffix)
            try:
                st = sp.stat()
                h.update(f"{p.name}{suffix}:{st.st_size}:{st.st_mtime_ns};".encode())
            except OSError:
                pass
    return h.hexdigest()[:24]


class TTLCache:
    def __init__(self, maxsize: int = 512, default_ttl: float = 15.0):
        self.maxsize = maxsize
        self.default_ttl = default_ttl
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.RLock()
        self._inflight: dict[str, threading.Event] = {}
        self.stats = CacheStats()

    def make_key(self, namespace: str, params: dict[str, Any], fingerprint: str) -> str:
        payload = json.dumps({"ns": namespace, "fp": fingerprint, "p": params}, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()

    def get(self, key: str) -> tuple[bool, Any]:
        now = time.time()
        with self._lock:
            item = self._data.get(key)
            if item is None:
                self.stats.misses += 1
                return False, None
            expires, value = item
            if expires < now:
                self._data.pop(key, None)
                self.stats.misses += 1
                return False, None
            self._data.move_to_end(key)
            self.stats.hits += 1
            return True, value

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        with self._lock:
            self._data[key] = (time.time() + (self.default_ttl if ttl is None else ttl), value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)
                self.stats.evictions += 1

    def get_or_set(self, key: str, loader: Callable[[], Any], ttl: float | None = None) -> Any:
        """Single-flight TTL cache: concurrent misses for the same key share one loader call.

        Heavy cold endpoints (e.g. /overview, /accounts, /health) can take several seconds;
        without coalescing, N concurrent browser tabs would launch N full recomputations.
        """
        ok, val = self.get(key)
        if ok:
            return val
        for _attempt in range(3):
            with self._lock:
                ev = self._inflight.get(key)
                if ev is None:
                    ev = threading.Event()
                    self._inflight[key] = ev
                    leader = True
                else:
                    leader = False
                    self.stats.coalesced += 1
            if leader:
                try:
                    val = loader()
                    self.set(key, val, ttl=ttl)
                    return val
                finally:
                    with self._lock:
                        self._inflight.pop(key, None)
                    ev.set()
            # follower waits for the leader, then re-reads the cache
            ev.wait(timeout=60.0)
            ok, val = self.get(key)
            if ok:
                return val
        val = loader()
        self.set(key, val, ttl=ttl)
        return val

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.stats.entries = 0

    def snapshot_stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "hits": self.stats.hits,
                "misses": self.stats.misses,
                "evictions": self.stats.evictions,
                "entries": len(self._data),
                "coalesced": self.stats.coalesced,
            }
