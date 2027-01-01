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
from quantlab.errors import QuantlabError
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
    write_bytes_atomic,
    write_parquet_atomic,
)
from quantlab.timeutil import now_iso, to_iso

PARQUET_DIRS = ("raw", "standardized", "versions", "reports", "objects")
REVISION_POLICIES = {
    True: "snapshot_replace_newest_wins",
    False: "keyed_merge_newest_wins",
}
# Gap codes that describe a single partition's fetch outcome; stored with an
# ``@<partition_key>`` suffix so multiple failing symbols do not overwrite each
# other and one success does not clear another partition's gap.
SCOPED_GAP_CODES = frozenset(
    {
        "all_sources_failed",
        "fetch_incomplete",
        "incomplete_fetch",
        "source_fallback",
        "task_exception",
    }
)


def _row_equals_expr(col: str) -> pl.Expr:
    """Null-aware inequality between ``col`` (existing) and ``col__new``."""
    new_col = pl.col(f"{col}__new")
    old_col = pl.col(col)
    return (old_col != new_col) & ~(old_col.is_null() & new_col.is_null())


def detect_revisions(
    existing: pl.DataFrame,
    new: pl.DataFrame,
    *,
    primary_key: tuple[str, ...],
    columns: tuple[str, ...],
    snapshot: bool,
) -> list[dict[str, Any]]:
    """Detect value changes and removed rows between an existing partition and new data.

    Returns revision dicts with ``change_type`` (``value_changed`` / ``removed``),
    the primary key, changed field names and old/new row values. For keyed merge
    datasets only keys present in both frames can change; for snapshot datasets
    rows absent from the new frame are reported as removed.
    """
    if existing.height == 0 or new.height == 0 and not snapshot:
        if new.height == 0 and snapshot and existing.height:
            removed = existing
            return [
                {
                    "change_type": "removed",
                    "primary_key": {k: _jsonable(r[k]) for k in primary_key},
                    "changed_fields": ["__removed__"],
                    "old_values": {c: _jsonable(r[c]) for c in columns},
                    "new_values": None,
                }
                for r in removed.to_dicts()
            ]
        return []
    pk = list(primary_key)
    value_cols = [c for c in columns if c not in pk]
    revisions: list[dict[str, Any]] = []
    if new.height > 0 and value_cols:
        joined = existing.join(
            new.select([*pk, *value_cols]),
            on=pk,
            how="inner",
            suffix="__new",
        )
        if joined.height:
            changed_mask = pl.any_horizontal([_row_equals_expr(c) for c in value_cols])
            changed = joined.filter(changed_mask)
            for r in changed.to_dicts():
                fields = [
                    c
                    for c in value_cols
                    if not _scalar_equal(r.get(c), r.get(f"{c}__new"))
                ]
                if not fields:
                    continue
                revisions.append(
                    {
                        "change_type": "value_changed",
                        "primary_key": {k: _jsonable(r[k]) for k in pk},
                        "changed_fields": fields,
                        "old_values": {c: _jsonable(r.get(c)) for c in value_cols},
                        "new_values": {c: _jsonable(r.get(f"{c}__new")) for c in value_cols},
                    }
                )
    if snapshot and existing.height:
        removed = existing.join(new.select(pk), on=pk, how="anti")
        for r in removed.to_dicts():
            revisions.append(
                {
                    "change_type": "removed",
                    "primary_key": {k: _jsonable(r[k]) for k in pk},
                    "changed_fields": ["__removed__"],
                    "old_values": {c: _jsonable(r.get(c)) for c in columns},
                    "new_values": None,
                }
            )
    return revisions


def _scalar_equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    if isinstance(a, float) and isinstance(b, float) and a != a and b != b:  # NaN
        return True
    try:
        return bool(a == b)
    except Exception:  # noqa: BLE001
        return False


def _jsonable(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, float) and value != value:
        return None
    return value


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
    if spec.partition_by == "index_symbol":
        if not symbol:
            raise ValueError(f"dataset {dataset} requires an index_symbol partition")
        return f"index_symbol={symbol}"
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

    def object_path(self, sha256: str) -> Path:
        """Content-addressed archive of a standardized partition (for version restore)."""
        return self.data_dir / "objects" / sha256[:2] / f"{sha256}.parquet"

    def _store_object(self, sha256: str, data: bytes) -> None:
        path = self.object_path(sha256)
        if not path.exists():
            write_bytes_atomic(data, path)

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
        # Failure/fallback gaps are scoped per partition so a success in one
        # partition cannot clear (or overwrite) another partition's failure.
        scoped_gaps: list[Any] = []
        for g in result.gaps:
            if g.code in SCOPED_GAP_CODES:
                scoped_gaps.append(
                    type(g)(dataset=g.dataset, code=f"{g.code}@{partition_key}", message=g.message)
                )
            else:
                scoped_gaps.append(g)
        self.db.upsert_gaps(scoped_gaps, run_id=run_id, recorded_at=fetched_at)

        # 3. Standardized dataset partition.
        standard = schemas.normalize_frame(result.standard, spec)
        stats: dict[str, Any] = {
            "dataset": result.dataset,
            "partition_key": partition_key,
            "rows_in": standard.height,
            "rows_before": 0,
            "rows_after": 0,
            "net_new": 0,
            "rows_changed": 0,
            "rows_removed": 0,
            "revisions_recorded": 0,
            "written": False,
            "rel_path": None,
            "sha256": None,
        }
        if standard.height == 0 or not write_standard:
            return stats

        path = self.standard_path(result.dataset, partition_key)
        existing: pl.DataFrame | None = None
        old_meta = self.db.get_dataset_file(result.dataset, partition_key)
        if path.exists():
            existing = schemas.normalize_frame(read_parquet(path), spec)
            stats["rows_before"] = existing.height

        # Detect upstream revisions against existing rows before applying the
        # documented newest-wins policy; revisions are recorded, not silently lost.
        revision_rows: list[dict[str, Any]] = []
        if existing is not None and existing.height:
            raw_revisions = detect_revisions(
                existing,
                standard,
                primary_key=spec.primary_key,
                columns=spec.column_names,
                snapshot=spec.snapshot,
            )
            for rev in raw_revisions:
                revision_rows.append(
                    {
                        "dataset": result.dataset,
                        "partition_key": partition_key,
                        "primary_key_json": json.dumps(
                            rev["primary_key"], ensure_ascii=False, sort_keys=True, default=str
                        ),
                        "change_type": rev["change_type"],
                        "changed_fields_json": json.dumps(rev["changed_fields"], ensure_ascii=False),
                        "old_values_json": json.dumps(
                            rev["old_values"], ensure_ascii=False, sort_keys=True, default=str
                        ),
                        "new_values_json": json.dumps(
                            rev["new_values"], ensure_ascii=False, sort_keys=True, default=str
                        )
                        if rev["new_values"] is not None
                        else None,
                        "old_sha256": old_meta.get("sha256") if old_meta else None,
                        "new_sha256": None,
                        "policy": REVISION_POLICIES[spec.snapshot],
                        "detected_at": fetched_at,
                        "run_id": run_id,
                    }
                )

        if spec.snapshot:
            final = standard
        else:
            final = merge_frames(
                existing, standard, primary_key=spec.primary_key, sort_keys=spec.sort_keys
            )
        # Snapshot datasets keep a deterministic sort order too.
        final = final.sort(list(spec.sort_keys))
        data = frame_to_parquet_bytes(final)
        sha = write_bytes_atomic(data, path)
        self._store_object(sha, data)

        if revision_rows:
            for r in revision_rows:
                r["new_sha256"] = sha
            self.db.add_revisions(revision_rows)
            stats["revisions_recorded"] = len(revision_rows)
            stats["rows_changed"] = sum(
                1 for r in revision_rows if r["change_type"] == "value_changed"
            )
            stats["rows_removed"] = sum(
                1 for r in revision_rows if r["change_type"] == "removed"
            )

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

    # -------------------------------------------------------------- restore
    def restore_version(
        self, version_id: str, *, run_id: str | None = None, note: str | None = None
    ) -> dict[str, Any]:
        """Materialise a previously recorded data version (rollback / roll-forward).

        Standardized partition bytes for every version are archived in the
        content-addressed ``data/objects/<sha[:2]>/<sha>.parquet`` store, so a
        manifest is sufficient to restore exact file bytes. Partitions that did
        not exist in the target manifest are removed. The method pre-validates
        every archived object before mutating anything.
        """
        rec = self.db.get_data_version(version_id)
        if rec is not None:
            manifest = rec["manifest"]
        else:
            manifest_file = self.versions_dir / f"{version_id}.json"
            if not manifest_file.exists():
                raise QuantlabError(f"data version {version_id!r} not found in metadata or versions/")
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))["manifest"]

        missing: list[str] = []
        corrupt: list[str] = []
        for m in manifest:
            obj = self.object_path(m["sha256"])
            if not obj.exists():
                missing.append(f"{m['dataset']}/{m['partition_key']} ({m['sha256'][:12]}…)")
                continue
            if sha256_bytes(obj.read_bytes()) != m["sha256"]:
                corrupt.append(f"{m['dataset']}/{m['partition_key']}")
        if missing or corrupt:
            raise QuantlabError(
                "cannot restore version: archived partition objects missing or corrupt: "
                f"missing={missing[:10]} corrupt={corrupt[:10]}"
            )

        started_at = now_iso()
        if run_id is None:
            run_id = f"restore_{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%SZ')}_{hashlib.sha256(version_id.encode()).hexdigest()[:6]}"
        self.db.create_run(
            run_id,
            "data restore",
            started_at,
            {"version_id": version_id, "note": note},
        )
        try:
            target_keys: set[tuple[str, str]] = set()
            restored = 0
            for m in manifest:
                dataset = m["dataset"]
                pkey = m["partition_key"]
                obj = self.object_path(m["sha256"])
                data = obj.read_bytes()
                path = self.standard_path(dataset, pkey)
                sha = write_bytes_atomic(data, path)
                if sha != m["sha256"]:
                    raise QuantlabError(f"restored bytes for {dataset}/{pkey} hash mismatch")
                old = self.db.get_dataset_file(dataset, pkey)
                self.db.upsert_dataset_file(
                    dataset=dataset,
                    partition_key=pkey,
                    rel_path=self._rel(path),
                    sha256=sha,
                    rows=int(m["rows"]),
                    min_date=m.get("min_date"),
                    max_date=m.get("max_date"),
                    updated_at=now_iso(),
                    run_id=run_id,
                    provider=(old or {}).get("provider") or "restored",
                    source_function=(old or {}).get("source_function") or "restored",
                )
                target_keys.add((dataset, pkey))
                restored += 1

            removed = 0
            for row in self.db.list_dataset_files():
                if (row["dataset"], row["partition_key"]) not in target_keys:
                    p = self.data_dir / row["rel_path"]
                    if p.exists():
                        p.unlink()
                    self.db.delete_dataset_file(row["dataset"], row["partition_key"])
                    removed += 1
            for dataset in SPECS:
                ds_dir = self.standardized_dir / dataset
                if not ds_dir.exists():
                    continue
                for f in ds_dir.glob("*.parquet"):
                    if (dataset, f.stem) not in target_keys:
                        f.unlink()
                        removed += 1

            views = self.refresh_views()
            current = self.current_data_version()
            if current != version_id:
                raise QuantlabError(
                    f"restore verification failed: expected {version_id}, got {current}"
                )
            summary = {
                "run_id": run_id,
                "version_id": version_id,
                "restored_partitions": restored,
                "removed_partitions": removed,
                "data_version": current,
                "views": views,
                "note": note,
            }
            self.db.finish_run(
                run_id, "succeeded", now_iso(), data_version=current, summary=summary
            )
            return summary
        except Exception as exc:  # noqa: BLE001 - record failure then re-raise
            self.db.finish_run(run_id, "failed", now_iso(), error=f"{type(exc).__name__}: {exc}")
            raise

    # --------------------------------------------------------------- duckdb
    def refresh_views(self) -> list[str]:
        return duckdb_store.refresh_views(self.standardized_dir, self.settings.duckdb_path)

    def run_sql(self, sql: str) -> pl.DataFrame:
        self.refresh_views()
        return duckdb_store.run_sql(self.settings.duckdb_path, sql)

    def run_sql_readonly(self, sql: str) -> pl.DataFrame:
        """Read-only SQL without refreshing/creating DuckDB views (no metadata writes)."""
        return duckdb_store.run_sql_readonly(self.settings.duckdb_path, sql)

    def available_views_readonly(self) -> list[str]:
        return duckdb_store.list_views(self.settings.duckdb_path)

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
