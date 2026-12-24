"""High-level data store: raw + standardized Parquet, metadata, versions."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import polars as pl

from quantlab import schemas
from quantlab.config import Settings
from quantlab.gaps import static_gaps_for
from quantlab.providers.base import FetchResult
from quantlab.schemas import SPECS, DatasetSpec
from quantlab.storage import duckdb_store
from quantlab.storage.metadata import MetadataDB
from quantlab.storage.parquet import (
    frame_to_parquet_bytes,
    merge_frames,
    read_parquet,
    sha256_bytes,
    write_parquet_atomic,
)
from quantlab.timeutil import now_iso, to_iso

PARQUET_DIRS = ("raw", "standardized", "versions", "reports")


def _params_key(params: dict[str, Any]) -> str:
    canonical = json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]


def partition_key_for(
    dataset: str, *, symbol: str | None = None, trade_date: dt.date | None = None
) -> str:
    spec = SPECS[dataset]
    if spec.partition_by == "symbol":
        if not symbol:
            raise ValueError(f"dataset {dataset} requires a symbol partition")
        return f"symbol={symbol}"
    if spec.partition_by == "trade_date":
        if trade_date is None:
            raise ValueError(f"dataset {dataset} requires a trade_date partition")
        return f"trade_date={to_iso(trade_date)[:10]}"
    return "all"


class DataStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.data_dir = settings.data_dir
        self.raw_dir = settings.raw_dir
        self.standardized_dir = settings.standardized_dir
        self.versions_dir = settings.versions_dir
        self.db = MetadataDB(settings.meta_db_path)

    # ------------------------------------------------------------------ init
    def init(self) -> dict[str, Any]:
        for sub in PARQUET_DIRS:
            (self.data_dir / sub).mkdir(parents=True, exist_ok=True)
        self.db.init_schema()
        gaps = static_gaps_for()
        self.db.upsert_gaps(gaps, run_id=None, recorded_at=now_iso())
        views = duckdb_store.refresh_views(self.standardized_dir, self.settings.duckdb_path)
        return {
            "data_dir": str(self.data_dir),
            "meta_db": str(self.settings.meta_db_path),
            "duckdb": str(self.settings.duckdb_path),
            "standardized_dir": str(self.standardized_dir),
            "raw_dir": str(self.raw_dir),
            "views": views,
            "known_gaps": len(gaps),
        }

    # ----------------------------------------------------------------- paths
    def standard_path(self, dataset: str, partition_key: str) -> Path:
        return self.standardized_dir / dataset / f"{partition_key}.parquet"

    def raw_path(
        self, provider: str, dataset: str, partition_key: str, function: str, params: dict
    ) -> Path:
        return (
            self.raw_dir
            / provider
            / dataset
            / partition_key
            / f"{function}__{_params_key(params)}.parquet"
        )

    def _rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.data_dir))
        except ValueError:
            return str(path)

    # ----------------------------------------------------------- save result
    def save_fetch_result(
        self,
        result: FetchResult,
        *,
        run_id: str,
        provider_id: str,
        partition_key: str,
        provider_name: str = "akshare",
        write_standard: bool = True,
    ) -> dict[str, Any]:
        """Persist raw payloads, provenance, gaps, and standardized rows.

        The caller decides whether a result is safe to persist (e.g. snapshot
        datasets are not overwritten on partial failure) by passing
        ``write_standard=False``.
        """
        spec = SPECS[result.dataset]
        fetched_at = now_iso()

        # 1. Raw payloads (retained separately from standardized data).
        raw_rel_by_call: dict[tuple[str, str], str] = {}
        raw_rel_by_function: dict[str, list[str]] = {}
        for raw in result.raws:
            if raw.frame.width == 0 or raw.frame.height == 0:
                continue
            raw_file = self.raw_path(
                provider_name, result.dataset, partition_key, raw.function, raw.params
            )
            write_parquet_atomic(raw.frame, raw_file)
            rel = self._rel(raw_file)
            raw_rel_by_call[(raw.function, _params_key(raw.params))] = rel
            raw_rel_by_function.setdefault(raw.function, []).append(rel)

        # 2. Provenance: one row per upstream call (ok/empty/error/skipped).
        prov_rows: list[dict[str, Any]] = []
        for call in result.calls:
            raw_rel = None
            if call.status in ("ok", "empty"):
                raw_rel = raw_rel_by_call.get((call.function, _params_key(call.params)))
                if raw_rel is None:
                    candidates = raw_rel_by_function.get(call.function, [])
                    if len(candidates) == 1:
                        raw_rel = candidates[0]
            prov_rows.append(
                {
                    "run_id": run_id,
                    "dataset": result.dataset,
                    "partition_key": partition_key,
                    "provider": provider_name,
                    "provider_version": provider_id,
                    "source_function": call.function,
                    "source_params_json": json.dumps(
                        call.params, ensure_ascii=False, sort_keys=True, default=str
                    ),
                    "source_url": call.url,
                    "fetched_at": call.fetched_at,
                    "latency_s": call.latency_s,
                    "rows": call.rows,
                    "status": call.status,
                    "error": call.error,
                    "note": call.note,
                    "raw_rel_path": raw_rel,
                }
            )
        self.db.add_provenance(prov_rows)
        self.db.upsert_gaps(result.gaps, run_id=run_id, recorded_at=fetched_at)

        # 3. Standardized dataset partition.
        standard = schemas.normalize_frame(result.standard, spec)
        stats: dict[str, Any] = {
            "dataset": result.dataset,
            "partition_key": partition_key,
            "rows_in": standard.height,
            "rows_before": 0,
            "rows_after": 0,
            "net_new": 0,
            "written": False,
            "rel_path": None,
            "sha256": None,
        }
        if standard.height == 0 or not write_standard:
            return stats

        path = self.standard_path(result.dataset, partition_key)
        existing: pl.DataFrame | None = None
        if path.exists():
            existing = read_parquet(path)
            stats["rows_before"] = existing.height

        if spec.snapshot:
            final = standard
        else:
            final = merge_frames(
                existing, standard, primary_key=spec.primary_key, sort_keys=spec.sort_keys
            )
        # Snapshot datasets keep a deterministic sort order too.
        final = final.sort(list(spec.sort_keys))
        sha = write_parquet_atomic(final, path)

        min_date = max_date = None
        if spec.date_column and spec.date_column in final.columns and final.height:
            col = final[spec.date_column].drop_nulls()
            if col.len():
                min_date = str(col.min())
                max_date = str(col.max())
        source_function = ",".join(sorted({c.function for c in result.calls}))
        self.db.upsert_dataset_file(
            dataset=result.dataset,
            partition_key=partition_key,
            rel_path=self._rel(path),
            sha256=sha,
            rows=final.height,
            min_date=min_date,
            max_date=max_date,
            updated_at=fetched_at,
            run_id=run_id,
            provider=provider_id,
            source_function=source_function,
        )
        stats.update(
            {
                "rows_after": final.height,
                "net_new": final.height - stats["rows_before"],
                "written": True,
                "rel_path": self._rel(path),
                "sha256": sha,
            }
        )
        return stats

    # ---------------------------------------------------------------- read
    def dataset_files(self, dataset: str) -> list[Path]:
        ds_dir = self.standardized_dir / dataset
        if not ds_dir.exists():
            return []
        return sorted(ds_dir.glob("*.parquet"))

    def read_partition(self, dataset: str, partition_key: str) -> pl.DataFrame:
        spec = SPECS[dataset]
        path = self.standard_path(dataset, partition_key)
        if not path.exists():
            return spec.empty()
        return schemas.normalize_frame(read_parquet(path), spec)

    def read_dataset(
        self,
        dataset: str,
        *,
        symbols: list[str] | None = None,
        start: dt.date | None = None,
        end: dt.date | None = None,
    ) -> pl.DataFrame:
        """Read a standardized dataset, optionally filtered by symbol and date."""
        spec: DatasetSpec = SPECS[dataset]
        files = self.dataset_files(dataset)
        if not files:
            return spec.empty()
        if spec.partition_by == "symbol" and symbols:
            norm = [str(s).strip() for s in symbols]
            files = [f for f in files if f.stem.split("=", 1)[-1] in norm]
            if not files:
                return spec.empty()
        frame = pl.read_parquet(files, hive_partitioning=False)
        frame = schemas.normalize_frame(frame, spec)
        if symbols and "symbol" in frame.columns:
            norm = [str(s).strip() for s in symbols]
            frame = frame.filter(pl.col("symbol").is_in(norm))
        if spec.date_column and spec.date_column in frame.columns:
            if start is not None:
                frame = frame.filter(pl.col(spec.date_column) >= pl.lit(start, dtype=pl.Date))
            if end is not None:
                frame = frame.filter(pl.col(spec.date_column) <= pl.lit(end, dtype=pl.Date))
        return frame

    def has_rows(self, dataset: str) -> bool:
        return bool(self.dataset_files(dataset))

    # -------------------------------------------------------------- versions
    def _manifest(self) -> list[dict[str, Any]]:
        rows = self.db.list_dataset_files()
        manifest = []
        for r in rows:
            manifest.append(
                {
                    "dataset": r["dataset"],
                    "partition_key": r["partition_key"],
                    "sha256": r["sha256"],
                    "rows": r["rows"],
                    "min_date": r["min_date"],
                    "max_date": r["max_date"],
                }
            )
        manifest.sort(key=lambda m: (m["dataset"], m["partition_key"]))
        return manifest

    @staticmethod
    def _version_id(manifest: list[dict[str, Any]]) -> str:
        canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        return "dv_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]

    def current_data_version(self) -> str:
        return self._version_id(self._manifest())

    def compute_data_version(
        self, run_id: str | None = None, note: str | None = None, *, record: bool = True
    ) -> str:
        manifest = self._manifest()
        version_id = self._version_id(manifest)
        if record:
            created_at = now_iso()
            self.db.record_data_version(
                version_id=version_id,
                created_at=created_at,
                run_id=run_id,
                manifest=manifest,
                note=note,
            )
            out = self.versions_dir / f"{version_id}.json"
            out.write_text(
                json.dumps(
                    {
                        "version_id": version_id,
                        "created_at": created_at,
                        "run_id": run_id,
                        "note": note,
                        "manifest": manifest,
                    },
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
        return version_id

    # --------------------------------------------------------------- duckdb
    def refresh_views(self) -> list[str]:
        return duckdb_store.refresh_views(self.standardized_dir, self.settings.duckdb_path)

    def run_sql(self, sql: str) -> pl.DataFrame:
        self.refresh_views()
        return duckdb_store.run_sql(self.settings.duckdb_path, sql)

    # ------------------------------------------------------------------ misc
    def record_static_gaps(self) -> None:
        self.db.upsert_gaps(static_gaps_for(), run_id=None, recorded_at=now_iso())


def hash_frames(named_frames: dict[str, pl.DataFrame]) -> str:
    """Deterministic content hash for a set of named frames (backtest inputs)."""
    h = hashlib.sha256()
    for name in sorted(named_frames):
        frame = named_frames[name]
        canon = frame.select(sorted(frame.columns)).sort(frame.columns)
        h.update(name.encode("utf-8"))
        h.update(b"\0")
        h.update(frame_to_parquet_bytes(canon))
        h.update(b"\0")
    return h.hexdigest()


def frame_content_sha(frame: pl.DataFrame) -> str:
    return sha256_bytes(frame_to_parquet_bytes(frame))
