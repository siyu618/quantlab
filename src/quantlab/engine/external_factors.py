"""Generic external frozen factor values for the Research Spec V2 engine.

A feature may reference **frozen factor values** produced by a reviewed custom
factor run (declarative expression or approved Python ``CustomFactor``) instead
of being evaluated from a safe expression AST:

.. code-block:: yaml

    features:
      signal:
        external_factor:
          factor_id: my_factor
          factor_version: "1.0.0"
          research_id: my_study
          factor_run_id: factor_...
          computed_at: "2027-01-01T00:00:00Z"
          as_of: "2025-12-31"
          definition_type: python
          source_type: AGENT_GENERATED
          code_hash: "<sha256>"
          metadata_hash: "<sha256>"
          content_hash: "<sha256>"
          data_version: "dv_..."
          values_path: "/abs/.../values/<run>.parquet"
          values_sha256: "<sha256>"
          values_meta_path: "/abs/.../values/<run>.meta.json"
          values_meta_sha256: "<sha256>"
          validation_evidence_path: "/abs/.../versions/<ver>/validation.json"
          validation_evidence_sha256: "<sha256>"
          validation_status: PASS
          lookahead:
            truncation_check: PASS
            future_data_perturbation: PASS
          approved: true
          approval_id: "apr_..."

The engine never re-implements factor computation: it hash-verifies and aligns
the frozen long-format values ``(date, symbol, factor_value)`` to the loaded
PIT panel, records lineage, applies the spec universe/PIT filters,
neutralization, costs, benchmarks and random controls exactly like any other
feature.  Forward-return labels and backtest analytics remain separate; values
after the spec data ``end`` are masked to NaN (no future leakage).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

EXTERNAL_FEATURE_SOURCE = "external_frozen_factor"
EXTERNAL_FEATURE_KEYS = (
    "factor_id", "factor_version", "research_id", "factor_run_id", "computed_at", "as_of",
    "definition_type", "source_type", "code_hash", "metadata_hash", "content_hash",
    "data_version", "values_path", "values_sha256", "values_meta_path", "values_meta_sha256",
    "validation_evidence_path", "validation_evidence_sha256", "validation_status",
    "lookahead", "approved", "approval_id", "parameters", "universe",
    "validation_warnings", "duplicate_factor_evidence",
)
REQUIRED_EXTERNAL_KEYS = (
    "factor_id", "factor_version", "research_id", "factor_run_id", "computed_at", "as_of",
    "definition_type", "source_type", "code_hash", "metadata_hash", "content_hash",
    "data_version", "values_path", "values_sha256", "values_meta_path", "values_meta_sha256",
    "validation_evidence_path", "validation_evidence_sha256", "validation_status", "lookahead",
)
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_CODE_HASH_RE = re.compile(r"^(?:[0-9a-f]{64}|[0-9a-f]{16})$")  # sha256 (python snapshot) or expression_hash (16 hex)
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")


class ExternalFactorError(ValueError):
    def __init__(self, message: str, *, code: str = "E_EXTERNAL_FACTOR_PROVENANCE", detail: Any = None):
        super().__init__(message)
        self.code = code
        self.detail = detail


def _is_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA_RE.match(value))


def normalize_external_ref(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """Structural normalization/validation of an external frozen factor reference."""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return {}, ["external_factor must be a mapping"]
    extra = sorted(set(raw) - set(EXTERNAL_FEATURE_KEYS))
    if extra:
        errors.append(f"external_factor has unknown key(s) {extra}; allowed: {list(EXTERNAL_FEATURE_KEYS)}")
    missing = [k for k in REQUIRED_EXTERNAL_KEYS if k not in raw or raw.get(k) in (None, "")]
    if missing:
        errors.append(f"external_factor missing required key(s): {missing}")
    out: dict[str, Any] = {}
    for k in EXTERNAL_FEATURE_KEYS:
        if k in raw and raw.get(k) is not None:
            out[k] = raw[k]
    for k in ("factor_id", "research_id"):
        v = out.get(k)
        if not isinstance(v, str) or not _SLUG_RE.match(v):
            errors.append(f"external_factor.{k} must be a slug string")
    if not isinstance(out.get("factor_version"), str) or not str(out.get("factor_version")).strip():
        errors.append("external_factor.factor_version must be a non-empty string")
    if not isinstance(out.get("factor_run_id"), str) or not str(out.get("factor_run_id")).strip():
        errors.append("external_factor.factor_run_id must be a non-empty string")
    if out.get("definition_type") not in ("python", "expression"):
        errors.append("external_factor.definition_type must be python | expression")
    if not isinstance(out.get("source_type"), str) or not out.get("source_type"):
        errors.append("external_factor.source_type must be a non-empty string")
    ch = out.get("code_hash")
    if not (isinstance(ch, str) and _CODE_HASH_RE.match(ch)):
        errors.append("external_factor.code_hash must be a 64-char sha256 or 16-char expression hash")
    for k in ("metadata_hash", "content_hash", "values_sha256", "values_meta_sha256", "validation_evidence_sha256"):
        if not _is_sha(out.get(k)):
            errors.append(f"external_factor.{k} must be a 64-char lowercase sha256 hex string")
    for k in ("values_path", "values_meta_path", "validation_evidence_path"):
        v = out.get(k)
        if not isinstance(v, str) or not v:
            errors.append(f"external_factor.{k} must be a non-empty path string")
    if not isinstance(out.get("data_version"), str) or not out.get("data_version"):
        errors.append("external_factor.data_version must be a non-empty string")
    if not isinstance(out.get("as_of"), str) or not re.match(r"^\d{4}-\d{2}-\d{2}", str(out.get("as_of"))):
        errors.append("external_factor.as_of must be an ISO date string")
    if out.get("validation_status") != "PASS":
        errors.append(
            f"external_factor.validation_status must be 'PASS' (got {out.get('validation_status')!r}); "
            "run `quantlab factor validate` and fix failures before backtesting"
        )
    la = out.get("lookahead")
    if not isinstance(la, dict) or la.get("truncation_check") != "PASS" or la.get("future_data_perturbation") != "PASS":
        errors.append(
            "external_factor.lookahead must record truncation_check=PASS and future_data_perturbation=PASS "
            "(3-way look-ahead validation evidence)"
        )
    if "approved" in out and not isinstance(out.get("approved"), bool):
        errors.append("external_factor.approved must be boolean")
    if "parameters" in out and not isinstance(out.get("parameters"), dict):
        errors.append("external_factor.parameters must be a mapping")
    if "universe" in out and not isinstance(out.get("universe"), dict):
        errors.append("external_factor.universe must be a mapping")
    if "validation_warnings" in out and not isinstance(out.get("validation_warnings"), list):
        errors.append("external_factor.validation_warnings must be a list")
    if "duplicate_factor_evidence" in out and not isinstance(out.get("duplicate_factor_evidence"), (dict, type(None))):
        errors.append("external_factor.duplicate_factor_evidence must be a mapping or null")
    return out, errors


def external_ref_hash(ext: dict[str, Any]) -> str:
    """Deterministic hash of the execution-relevant external lineage (for cache keys)."""
    core = {
        k: ext.get(k) for k in (
            "research_id", "factor_id", "factor_version", "factor_run_id", "code_hash",
            "metadata_hash", "content_hash", "data_version", "values_sha256",
            "values_meta_sha256", "validation_evidence_sha256", "as_of", "definition_type",
        )
    }
    blob = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def external_feature_display(ext: dict[str, Any]) -> str:
    return (
        f'external_factor(factor_id="{ext.get("factor_id")}", factor_version="{ext.get("factor_version")}", '
        f'content_hash="{str(ext.get("content_hash") or "")[:12]}", data_version="{ext.get("data_version")}")'
    )


def external_sentinel_ast(name: str) -> dict[str, Any]:
    """Sentinel AST for dependency ordering only; never passed to evaluate_dense."""
    return {"op": "external_factor", "name": name}


def is_external_feature(meta: Any) -> bool:
    return isinstance(meta, dict) and (meta.get("source") == EXTERNAL_FEATURE_SOURCE or "external_factor" in meta)


def external_meta_from_spec_feature(meta: dict[str, Any]) -> dict[str, Any] | None:
    if meta.get("source") == EXTERNAL_FEATURE_SOURCE and isinstance(meta.get("external_factor"), dict):
        return meta["external_factor"]
    if isinstance(meta.get("external_factor"), dict):
        return meta["external_factor"]
    ext = meta.get("external")
    return ext if isinstance(ext, dict) else None


def iter_external_features(spec: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out = []
    sp = spec.get("spec") if isinstance(spec, dict) and "spec" in spec else spec
    for name, meta in ((sp or {}).get("features") or {}).items():
        if isinstance(meta, dict):
            ext = external_meta_from_spec_feature(meta)
            if ext is not None:
                out.append((str(name), ext))
    return out


def has_external_factors(spec: dict[str, Any]) -> bool:
    return bool(iter_external_features(spec))


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def verify_validation_evidence(ext: dict[str, Any]) -> dict[str, Any]:
    """Verify the factor validation evidence file hash and required look-ahead checks."""
    p = Path(str(ext.get("validation_evidence_path")))
    if not p.is_file():
        raise ExternalFactorError(
            f"external factor validation evidence missing: {p}",
            code="E_EXTERNAL_FACTOR_PROVENANCE", detail={"path": str(p)},
        )
    actual = sha256_file(p)
    if actual != ext.get("validation_evidence_sha256"):
        raise ExternalFactorError(
            "external factor validation evidence sha256 mismatch (file modified after spec creation)",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
            detail={"expected": ext.get("validation_evidence_sha256"), "actual": actual},
        )
    val = _load_json(p)
    if not isinstance(val, dict):
        raise ExternalFactorError("external factor validation evidence is not a JSON object", code="E_EXTERNAL_FACTOR_PROVENANCE")
    checks = {c.get("check_id"): c.get("status") for c in (val.get("checks") or []) if isinstance(c, dict)}
    ok = (
        val.get("status") == "PASS"
        and bool(val.get("passed"))
        and not any(c.get("status") == "FAIL" for c in (val.get("checks") or []) if isinstance(c, dict))
        and checks.get("truncation_check") == "PASS"
        and checks.get("future_data_perturbation") == "PASS"
    )
    expected_identity = {
        "factor_id": ext.get("factor_id"),
        "factor_version": ext.get("factor_version"),
        "code_hash": ext.get("code_hash"),
        "content_hash": ext.get("content_hash"),
    }
    identity_ok = all(
        val.get(k) in (None, v) for k, v in expected_identity.items()
    ) if val.get("factor_id") else True
    if not ok:
        raise ExternalFactorError(
            "external factor validation evidence does not prove PASS with truncation_check/future_data_perturbation PASS",
            code="E_EXTERNAL_FACTOR_NOT_VALIDATED",
            detail={"status": val.get("status"), "checks": {k: checks.get(k) for k in ("truncation_check", "future_data_perturbation")}},
        )
    if not identity_ok:
        raise ExternalFactorError(
            "external factor validation evidence identity does not match spec lineage",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
        )
    return {
        "path": str(p),
        "sha256": actual,
        "status": val.get("status"),
        "truncation_check": checks.get("truncation_check"),
        "future_data_perturbation": checks.get("future_data_perturbation"),
        "validated_at": val.get("validated_at"),
    }


def verify_artifact_hashes(ext: dict[str, Any]) -> dict[str, Any]:
    """Verify values/meta/validation evidence files exist and match recorded sha256."""
    vals_p = Path(str(ext.get("values_path")))
    meta_p = Path(str(ext.get("values_meta_path")))
    if not vals_p.is_file():
        raise ExternalFactorError(
            f"external factor values file missing: {vals_p}", code="E_EXTERNAL_FACTOR_PROVENANCE",
            detail={"path": str(vals_p)},
        )
    if not meta_p.is_file():
        raise ExternalFactorError(
            f"external factor values meta file missing: {meta_p}", code="E_EXTERNAL_FACTOR_PROVENANCE",
            detail={"path": str(meta_p)},
        )
    v_sha = sha256_file(vals_p)
    if v_sha != ext.get("values_sha256"):
        raise ExternalFactorError(
            "external factor values sha256 mismatch (frozen values modified after spec creation)",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
            detail={"expected": ext.get("values_sha256"), "actual": v_sha},
        )
    m_sha = sha256_file(meta_p)
    if m_sha != ext.get("values_meta_sha256"):
        raise ExternalFactorError(
            "external factor values meta sha256 mismatch",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
            detail={"expected": ext.get("values_meta_sha256"), "actual": m_sha},
        )
    meta = _load_json(meta_p)
    if not isinstance(meta, dict):
        raise ExternalFactorError("external factor values meta is not a JSON object", code="E_EXTERNAL_FACTOR_PROVENANCE")
    for field in ("factor_id", "factor_version", "code_hash", "content_hash", "data_version", "run_id"):
        meta_field = {"run_id": "factor_run_id"}.get(field, field)
        ext_v = ext.get(meta_field if meta_field in ext else field)
        if field == "run_id":
            ext_v = ext.get("factor_run_id")
            if meta.get("run_id") not in (None, ext_v):
                raise ExternalFactorError(
                    f"values meta {field}={meta.get('run_id')!r} does not match lineage {ext_v!r}",
                    code="E_EXTERNAL_FACTOR_PROVENANCE",
                )
            continue
        if meta.get(field) not in (None, ext_v):
            raise ExternalFactorError(
                f"values meta {field}={meta.get(field)!r} does not match lineage {ext_v!r}",
                code="E_EXTERNAL_FACTOR_PROVENANCE",
            )
    if meta.get("metadata_hash") not in (None, ext.get("metadata_hash")):
        raise ExternalFactorError(
            "values meta metadata_hash does not match lineage", code="E_EXTERNAL_FACTOR_PROVENANCE"
        )
    if meta.get("values_sha256") not in (None, v_sha):
        raise ExternalFactorError(
            "values meta values_sha256 does not match the values file",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
            detail={"meta": meta.get("values_sha256"), "actual": v_sha},
        )
    ev = verify_validation_evidence(ext)
    return {"values_path": str(vals_p), "values_sha256": v_sha, "values_meta_path": str(meta_p), "values_meta_sha256": m_sha, "validation": ev, "meta": meta}


def verify_external_artifacts(
    ext: dict[str, Any],
    *,
    data_version: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """Compile-time provenance verification (files, hashes, data version, period coverage)."""
    got, errs = normalize_external_ref(ext)
    if errs:
        raise ExternalFactorError("; ".join(errs), code="E_INVALID_EXTERNAL_FACTOR", detail={"errors": errs})
    info = verify_artifact_hashes(got)
    meta = info["meta"]
    if data_version is not None and got.get("data_version") != data_version:
        raise ExternalFactorError(
            f"external factor values data_version {got.get('data_version')!r} != spec data.version {data_version!r}",
            code="E_DATA_VERSION_MISMATCH",
            detail={"factor": got.get("data_version"), "spec": data_version},
        )
    if start and end:
        period = meta.get("period") if isinstance(meta.get("period"), dict) else {}
        run_start = period.get("start")
        run_end = period.get("end") or meta.get("as_of")
        if run_start and str(run_start)[:10] > str(start)[:10]:
            raise ExternalFactorError(
                f"external factor values start {run_start} is after backtest start {start}; "
                "run the factor over a period covering the backtest window",
                code="E_EXTERNAL_FACTOR_COVERAGE",
            )
        if run_end and str(run_end)[:10] < str(end)[:10]:
            raise ExternalFactorError(
                f"external factor values end {run_end} is before backtest end {end} (PIT coverage); "
                "run the factor over a period covering the backtest window",
                code="E_EXTERNAL_FACTOR_COVERAGE",
            )
    return info


def load_external_dense(
    ext: dict[str, Any],
    panel: Any,
    *,
    start_date: Any,
    end_date: Any,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Load, hash-verify and align frozen factor values to the executor panel."""
    import datetime as dt

    import polars as pl

    got, errs = normalize_external_ref(ext)
    if errs:
        raise ExternalFactorError("; ".join(errs), code="E_INVALID_EXTERNAL_FACTOR", detail={"errors": errs})
    info = verify_external_artifacts(got, data_version=getattr(panel, "data_version", None))
    meta = info["meta"]
    panel_dv = str(getattr(panel, "data_version", "") or "")
    if got["data_version"] != panel_dv:
        raise ExternalFactorError(
            f"external factor values data_version {got['data_version']!r} != panel data_version {panel_dv!r}",
            code="E_DATA_VERSION_MISMATCH",
        )
    saved_cal = [dt.date.fromisoformat(str(d)[:10]) for d in (meta.get("calendar") or [])]
    saved_syms = [str(s) for s in (meta.get("symbols") or [])]
    if not saved_cal or not saved_syms:
        raise ExternalFactorError("external factor values meta lacks calendar/symbols", code="E_EXTERNAL_FACTOR_PROVENANCE")
    panel_syms = [str(s) for s in panel.symbols]
    if set(saved_syms) != set(panel_syms):
        missing = sorted(set(panel_syms) - set(saved_syms))
        extra = sorted(set(saved_syms) - set(panel_syms))
        raise ExternalFactorError(
            f"external factor symbol grid mismatch: missing={missing[:5]} ({len(missing)}), extra={extra[:5]} ({len(extra)})",
            code="E_EXTERNAL_FACTOR_ALIGNMENT",
            detail={"missing": missing[:20], "extra": extra[:20]},
        )
    start_d = start_date if isinstance(start_date, dt.date) else dt.date.fromisoformat(str(start_date)[:10])
    end_d = end_date if isinstance(end_date, dt.date) else dt.date.fromisoformat(str(end_date)[:10])
    saved_cal_set = set(saved_cal)
    missing_dates = [d for d in panel.calendar if start_d <= d <= end_d and d not in saved_cal_set]
    if missing_dates:
        raise ExternalFactorError(
            f"external factor values do not cover {len(missing_dates)} backtest date(s) "
            f"(e.g. {missing_dates[0].isoformat()}..{missing_dates[-1].isoformat()}); "
            "run the factor over a period covering the backtest window",
            code="E_EXTERNAL_FACTOR_COVERAGE",
            detail={"missing_dates": [d.isoformat() for d in missing_dates[:10]]},
        )
    as_of = dt.date.fromisoformat(str(got.get("as_of"))[:10])
    if as_of < end_d:
        raise ExternalFactorError(
            f"external factor as_of {as_of.isoformat()} precedes backtest end {end_d.isoformat()} (PIT boundary)",
            code="E_EXTERNAL_FACTOR_COVERAGE",
        )
    frame = pl.read_parquet(info["values_path"])
    if not {"symbol", "date", "factor_value"} <= set(frame.columns):
        raise ExternalFactorError(
            "external factor values parquet must have columns symbol, date, factor_value",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
        )
    if frame.height:
        dates_col = frame.select(pl.col("date").cast(pl.Date)).to_series()
        dup = frame.select(["date", "symbol"]).is_duplicated().sum()
        if int(dup) > 0:
            raise ExternalFactorError(
                f"external factor values contain {int(dup)} duplicate (date,symbol) row(s)",
                code="E_EXTERNAL_FACTOR_PROVENANCE",
            )
        _ = dates_col
    n_days, n_syms = int(panel.n_days), int(panel.n_syms)
    dense = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    date_map = pl.DataFrame({"date": list(panel.calendar), "row": np.arange(n_days, dtype=np.int64)})
    sym_map = pl.DataFrame({"symbol": panel_syms, "col": np.arange(n_syms, dtype=np.int64)})
    j = (
        frame.select(
            pl.col("symbol").cast(pl.String),
            pl.col("date").cast(pl.Date),
            pl.col("factor_value").cast(pl.Float64),
        )
        .join(date_map, on="date", how="inner")
        .join(sym_map, on="symbol", how="inner")
    )
    if j.height:
        rows = j["row"].to_numpy().astype(np.int64)
        cols = j["col"].to_numpy().astype(np.int64)
        vals = j["factor_value"].to_numpy().astype(np.float64)
        dense[rows, cols] = np.where(np.isfinite(vals), vals, np.nan)
    # PIT boundary: values after spec data end are never exposed to the engine
    end_mask = np.array([d > end_d for d in panel.calendar], dtype=bool)
    n_masked_after_end = int(np.isfinite(dense[end_mask]).sum()) if end_mask.any() else 0
    if end_mask.any():
        dense[end_mask, :] = np.nan
    prov = {
        "source": EXTERNAL_FEATURE_SOURCE,
        "research_id": got["research_id"],
        "factor_id": got["factor_id"],
        "factor_version": got["factor_version"],
        "factor_run_id": got["factor_run_id"],
        "definition_type": got["definition_type"],
        "source_type": got["source_type"],
        "code_hash": got["code_hash"],
        "metadata_hash": got["metadata_hash"],
        "content_hash": got["content_hash"],
        "data_version": got["data_version"],
        "as_of": got["as_of"],
        "computed_at": got["computed_at"],
        "values_path": info["values_path"],
        "values_sha256": info["values_sha256"],
        "values_meta_path": info["values_meta_path"],
        "values_meta_sha256": info["values_meta_sha256"],
        "validation_evidence_path": info["validation"]["path"],
        "validation_evidence_sha256": info["validation"]["sha256"],
        "validation_status": info["validation"]["status"],
        "truncation_check": info["validation"]["truncation_check"],
        "future_data_perturbation": info["validation"]["future_data_perturbation"],
        "approved": got.get("approved"),
        "approval_id": got.get("approval_id"),
        "validation_warnings": list(got.get("validation_warnings") or []),
        "duplicate_factor_evidence": got.get("duplicate_factor_evidence"),
        "rows_mapped": int(j.height),
        "n_finite_values_mapped": int(np.isfinite(dense[: max(0, n_days)]).sum()),
        "n_masked_after_end": n_masked_after_end,
        "window_start_row": meta.get("window_start_row"),
        "n_values_artifact": meta.get("n_values"),
        "pit_boundary": f"values masked to NaN after spec end {end_d.isoformat()}; forward labels computed separately by analytics",
    }
    return dense, prov


@dataclass
class ExternalProvenanceSummary:
    features: list[dict[str, Any]]


__all__ = [
    "EXTERNAL_FEATURE_KEYS",
    "EXTERNAL_FEATURE_SOURCE",
    "ExternalFactorError",
    "REQUIRED_EXTERNAL_KEYS",
    "external_feature_display",
    "external_meta_from_spec_feature",
    "external_ref_hash",
    "external_sentinel_ast",
    "has_external_factors",
    "is_external_feature",
    "iter_external_features",
    "load_external_dense",
    "normalize_external_ref",
    "sha256_file",
    "verify_artifact_hashes",
    "verify_external_artifacts",
    "verify_validation_evidence",
]
