"""Generic custom-factor -> portfolio backtest integration helpers.

Bridges registered custom factor versions (declarative expression or approved
Python ``CustomFactor``) into the existing generic Research Spec V2 engine via
**frozen factor values** (``quantlab.engine.external_factors``):

* ``resolve_external_factor_for_backtest`` validates that the factor version
  passed 3-way look-ahead validation and resolves the recorded frozen values
  artifact (lineage: factor_id/version, code/metadata/content hash,
  data_version, as_of, values/meta/validation sha256, approval), requiring the
  factor run period to cover the backtest window and matching data_version.
* ``prepare_full_reproduction`` recomputes the approved factor code through the
  controlled execution backend during a study `reproduce --mode full` and
  compares the recomputed values with the frozen artifact; the engine is then
  re-run on frozen (or numerically equivalent recomputed) values.

No factor-specific logic lives here; any registered custom factor works.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from quantlab.engine import external_factors as extf
from quantlab.lab.custom_factor import (
    FactorAssetError,
    latest_validation_record,
    resolve_version,
)
from quantlab.lab.custom_factor_tools import (
    read_runs,
    reproduce_factor,
)
from quantlab.lab.research_execution import ExecutionError
from quantlab.timeutil import now_iso


def sha256_file(path: str | Path) -> str:
    return extf.sha256_file(path)


def _load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _validation_checks(validation: dict[str, Any]) -> dict[str, str]:
    return {
        str(c.get("check_id")): str(c.get("status"))
        for c in (validation.get("checks") or [])
        if isinstance(c, dict)
    }


def resolve_external_factor_for_backtest(
    store: Any,
    *,
    factor_research_id: str,
    factor_id: str,
    factor_version: str | None = None,
    factor_run_id: str | None = None,
    start: str,
    end: str,
    data_version: str | None = None,
) -> dict[str, Any]:
    """Resolve a validated custom factor run into a frozen-external-feature reference."""
    dv = str(data_version or "")
    if not dv:
        raise FactorAssetError("data_version is required for custom factor backtest lineage", code="E_INVALID_INPUT")
    try:
        rec = resolve_version(store, factor_research_id, factor_id, factor_version)
    except FactorAssetError as exc:
        raise FactorAssetError(
            str(exc),
            code=exc.code,
            detail={"hint": "register the factor and run `quantlab factor validate` before backtesting"},
        ) from exc
    ver = str(rec["factor_version"])
    latest_val = latest_validation_record(store, factor_research_id, factor_id, ver)
    if latest_val is None:
        raise FactorAssetError(
            f"factor {factor_id}@{ver} has no validation evidence; run `quantlab factor validate --research-id "
            f"{factor_research_id} --factor-id {factor_id} --version {ver} --start <s> --end <e>` first",
            code="E_FACTOR_NOT_VALIDATED",
        )
    validation_path = Path(latest_val["path"])
    validation = latest_val["payload"]
    checks = _validation_checks(validation if isinstance(validation, dict) else {})
    if not (
        isinstance(validation, dict)
        and validation.get("status") == "PASS"
        and validation.get("passed") is True
        and not validation.get("failed_checks")
        and checks.get("truncation_check") == "PASS"
        and checks.get("future_data_perturbation") == "PASS"
    ):
        raise FactorAssetError(
            f"factor {factor_id}@{ver} must pass validation (including truncation_check and "
            f"future_data_perturbation) before it can drive a portfolio backtest; "
            f"status={validation.get('status') if isinstance(validation, dict) else None!r}, "
            f"failed_checks={validation.get('failed_checks') if isinstance(validation, dict) else None}",
            code="E_FACTOR_NOT_VALIDATED",
            detail={
                "validation_status": validation.get("status") if isinstance(validation, dict) else None,
                "failed_checks": validation.get("failed_checks") if isinstance(validation, dict) else None,
                "truncation_check": checks.get("truncation_check"),
                "future_data_perturbation": checks.get("future_data_perturbation"),
            },
        )
    # Validation period must cover the backtest window (a validation on a shorter
    # period does not establish look-ahead safety over the backtest period).
    val_start = str(validation.get("start") or "")[:10]
    val_end = str(validation.get("end") or "")[:10]
    if not (val_start and val_end and val_start <= str(start)[:10] and val_end >= str(end)[:10]):
        raise FactorAssetError(
            f"factor {factor_id}@{ver} validation period {val_start or '?'}..{val_end or '?'} does not cover "
            f"backtest window {start}..{end}; re-validate over a covering period "
            f"(`quantlab factor validate --research-id {factor_research_id} --factor-id {factor_id} "
            f"--version {ver} --start {start} --end {end} --json`)",
            code="E_FACTOR_NOT_VALIDATED",
            detail={
                "validation_period": {"start": val_start, "end": val_end},
                "backtest_period": {"start": str(start)[:10], "end": str(end)[:10]},
                "reason": "validation_period_does_not_cover_backtest_window",
            },
        )
    # Current explicit approval is required for Python factor versions; approval auxiliary
    # hashes must cover the immutable version snapshot tests/reference files that are
    # present in the workspace (absent optional files are not executed/required).
    from quantlab.lab.custom_factor import version_auxiliary_files, workspace_auxiliary_files

    ws_aux = workspace_auxiliary_files(store, factor_research_id, factor_id)
    snapshot_aux = {
        rel: sha256_file(p)
        for rel, p in version_auxiliary_files(store, factor_research_id, factor_id, ver).items()
        if rel in ws_aux
    }
    approval = None
    if rec.get("definition_type") == "python":
        try:
            from quantlab.lab.research_execution import load_approvals

            cands = [
                a for a in load_approvals(store)
                if a.get("research_id") == factor_research_id
                and a.get("factor_id") == factor_id
                and a.get("factor_version") == ver
                and a.get("code_hash") == rec.get("code_hash")
                and a.get("metadata_hash") == rec.get("metadata_hash")
            ]
            approval = cands[-1] if cands else None
        except Exception:  # noqa: BLE001
            approval = None
        if approval is None:
            raise FactorAssetError(
                f"factor {factor_id}@{ver} (python) has no current review approval matching code/metadata hashes; "
                f"record explicit approval before backtesting (`quantlab research execution approve --research-id "
                f"{factor_research_id} --factor-id {factor_id} --version {ver} --approver <name> --review-hash <hash> --json`)",
                code="E_APPROVAL_REQUIRED",
                detail={"hint": "approval must match the exact code_hash/metadata_hash of the registered version"},
            )
        approved_aux = approval.get("auxiliary_hashes") or {}
        if snapshot_aux:
            uncovered = [rel for rel, h in snapshot_aux.items() if approved_aux.get(rel) != h]
            if uncovered:
                raise FactorAssetError(
                    f"factor {factor_id}@{ver} approval auxiliary hashes do not cover registered version snapshot files: {uncovered}; "
                    "re-approve the registered snapshot",
                    code="E_APPROVAL_REQUIRED",
                    detail={"uncovered_auxiliary_files": uncovered},
                )
    runs = read_runs(store, factor_research_id, factor_id, ver)
    reasons: list[str] = []
    selected: dict[str, Any] | None = None
    for r in reversed(runs):
        if factor_run_id and r.get("run_id") != factor_run_id and r.get("experiment_id") != factor_run_id:
            continue
        vi = r.get("values_info") if isinstance(r.get("values_info"), dict) else None
        if not vi or not vi.get("values_path") or not vi.get("values_meta_path"):
            if factor_run_id:
                reasons.append(f"run {r.get('run_id')}: no saved frozen values (run with --save-values)")
            continue
        if not Path(str(vi["values_path"])).is_file() or not Path(str(vi["values_meta_path"])).is_file():
            reasons.append(f"run {r.get('run_id')}: frozen values artifact missing on disk")
            continue
        meta = _load_json(vi["values_meta_path"])
        if meta.get("data_version") != dv:
            reasons.append(f"run {r.get('run_id')}: values data_version {meta.get('data_version')!r} != current {dv!r}")
            continue
        r_start = str(r.get("start") or "")[:10]
        r_end = str(r.get("end") or "")[:10]
        if not (r_start and r_end and r_start <= str(start)[:10] and r_end >= str(end)[:10]):
            reasons.append(f"run {r.get('run_id')}: factor run period {r_start}..{r_end} does not cover {start}..{end}")
            continue
        if r.get("factor_code_hash") and r.get("factor_code_hash") != rec.get("code_hash"):
            reasons.append(f"run {r.get('run_id')}: recorded code_hash mismatch")
            continue
        selected = r
        break
    if selected is None:
        scope = f"run_id={factor_run_id!r}" if factor_run_id else f"any recorded run in {start}..{end} on data version {dv}"
        raise FactorAssetError(
            f"no frozen factor values found for {factor_id}@{ver} ({scope}); "
            f"run `quantlab factor run --research-id {factor_research_id} --factor-id {factor_id} "
            f"--version {ver} --start {start} --end {end} --json` (values saved by default). "
            + ("Details: " + "; ".join(reasons[:5]) if reasons else ""),
            code="E_FACTOR_VALUES_NOT_FOUND",
            detail={"reasons": reasons, "factor_id": factor_id, "version": ver, "run_id": factor_run_id},
        )
    vi = selected["values_info"]
    values_path = Path(str(vi["values_path"]))
    meta_path = Path(str(vi["values_meta_path"]))
    meta = _load_json(meta_path)
    if not isinstance(meta, dict):
        raise FactorAssetError("frozen factor values metadata is not a JSON object", code="E_FACTOR_VALUES_NOT_FOUND")
    for field, expected in (
        ("factor_id", factor_id),
        ("factor_version", ver),
        ("code_hash", rec.get("code_hash")),
        ("content_hash", rec.get("content_hash")),
    ):
        if meta.get(field) not in (None, expected):
            raise FactorAssetError(
                f"frozen values metadata {field}={meta.get(field)!r} does not match registered factor {expected!r}",
                code="E_EXTERNAL_FACTOR_PROVENANCE",
            )
    if meta.get("metadata_hash") not in (None, rec.get("metadata_hash")):
        raise FactorAssetError(
            "frozen values metadata_hash does not match registered factor metadata",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
        )
    if meta.get("data_version") != dv:
        raise FactorAssetError(
            f"frozen values data_version {meta.get('data_version')!r} != current warehouse data_version {dv!r}",
            code="E_DATA_VERSION_MISMATCH",
        )
    period = meta.get("period") if isinstance(meta.get("period"), dict) else {}
    run_start = period.get("start") or selected.get("start")
    run_end = period.get("end") or selected.get("end")
    if run_start and str(run_start)[:10] > str(start)[:10]:
        raise FactorAssetError(
            f"frozen values start {run_start} is after backtest start {start}", code="E_EXTERNAL_FACTOR_COVERAGE"
        )
    if run_end and str(run_end)[:10] < str(end)[:10]:
        raise FactorAssetError(
            f"frozen values end {run_end} is before backtest end {end}", code="E_EXTERNAL_FACTOR_COVERAGE"
        )
    as_of = str(meta.get("as_of") or run_end or end)[:10]
    if as_of < str(end)[:10]:
        raise FactorAssetError(
            f"frozen values as_of {as_of} precedes backtest end {end}", code="E_EXTERNAL_FACTOR_COVERAGE"
        )
    actual_values_sha = sha256_file(values_path)
    if meta.get("values_sha256") and meta.get("values_sha256") != actual_values_sha:
        raise FactorAssetError(
            "frozen values sha256 does not match its metadata (file modified); re-run the factor",
            code="E_EXTERNAL_FACTOR_PROVENANCE",
            detail={"meta": meta.get("values_sha256"), "actual": actual_values_sha},
        )
    actual_meta_sha = sha256_file(meta_path)
    actual_validation_sha = sha256_file(validation_path)
    approved_bool = bool(approval) if rec.get("definition_type") == "python" else True
    validation_warning_checks = [
        {"check_id": c.get("check_id"), "status": c.get("status"), "detail": str(c.get("detail") or "")[:600]}
        for c in (validation.get("checks") or [])
        if isinstance(c, dict) and c.get("status") == "WARN"
    ]
    validation_warnings: list[str] = []
    for w in validation.get("warnings") or []:
        ws = str(w)
        if ws and ws not in validation_warnings:
            validation_warnings.append(ws)
    for c in validation_warning_checks:
        msg = f"{c['check_id']} ({c['status']}): {c['detail']}"
        if msg not in validation_warnings:
            validation_warnings.append(msg)
    dup_check = next(
        (c for c in (validation.get("checks") or []) if isinstance(c, dict) and c.get("check_id") == "duplicate_factor"),
        None,
    )
    duplicate_factor_evidence: dict[str, Any] | None = None
    if dup_check is not None:
        ev = validation.get("duplicate_factor_evidence") if isinstance(validation.get("duplicate_factor_evidence"), dict) else None
        check_ev = dup_check.get("evidence") if isinstance(dup_check.get("evidence"), dict) else {}
        src = ev or check_ev
        duplicate_factor_evidence = {
            "status": dup_check.get("status"),
            "detail": str(dup_check.get("detail") or "")[:600],
            "blocking": False,
            "policy": src.get("policy") or "NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE",
            "duplicate_class": src.get("duplicate_class"),
            "matched_factors": src.get("matched_factors") or [],
            "correlations": (src.get("correlations") or [])[:5],
        }
    ext: dict[str, Any] = {
        "factor_id": factor_id,
        "factor_version": ver,
        "research_id": factor_research_id,
        "factor_run_id": str(selected.get("run_id") or selected.get("experiment_id")),
        "computed_at": str(selected.get("created_at") or meta.get("computed_at") or now_iso()),
        "as_of": as_of,
        "definition_type": str(rec.get("definition_type")),
        "source_type": str(rec.get("source_type") or "AGENT_GENERATED"),
        "code_hash": str(rec.get("code_hash")),
        "metadata_hash": str(rec.get("metadata_hash")),
        "content_hash": str(rec.get("content_hash")),
        "data_version": dv,
        "values_path": str(values_path.resolve()),
        "values_sha256": actual_values_sha,
        "values_meta_path": str(meta_path.resolve()),
        "values_meta_sha256": actual_meta_sha,
        "validation_evidence_path": str(validation_path.resolve()),
        "validation_evidence_sha256": actual_validation_sha,
        "validation_status": "PASS",
        "lookahead": {
            "truncation_check": "PASS",
            "future_data_perturbation": "PASS",
        },
        "approved": approved_bool,
        "approval_id": approval.get("approval_id") if approval else None,
        "parameters": dict(selected.get("parameters") or rec.get("parameters") or {}),
        "universe": {
            "policy": "factor values computed on full PIT panel with declared fields/trailing-only validation; backtest applies its own spec universe/PIT eligibility filters and neutralization",
            "labels_included": False,
        },
        "validation_warnings": validation_warnings,
        "duplicate_factor_evidence": duplicate_factor_evidence,
    }
    norm, errs = extf.normalize_external_ref(ext)
    if errs:
        raise FactorAssetError("; ".join(errs), code="E_INVALID_EXTERNAL_FACTOR", detail={"errors": errs})
    try:
        verified = extf.verify_external_artifacts(norm, data_version=dv, start=start, end=end)
    except extf.ExternalFactorError as exc:
        raise FactorAssetError(str(exc), code=exc.code, detail=exc.detail) from exc
    return {
        "external": norm,
        "factor_id": factor_id,
        "factor_version": ver,
        "factor_research_id": factor_research_id,
        "factor_run_id": norm["factor_run_id"],
        "lineage": {
            "research_id": factor_research_id,
            "factor_id": factor_id,
            "factor_version": ver,
            "factor_run_id": norm["factor_run_id"],
            "factor_code_hash": norm["code_hash"],
            "factor_metadata_hash": norm["metadata_hash"],
            "factor_content_hash": norm["content_hash"],
            "factor_definition_type": norm["definition_type"],
            "factor_source_type": norm["source_type"],
            "factor_parameters": norm.get("parameters") or {},
            "factor_values_sha256": norm["values_sha256"],
            "factor_values_meta_sha256": norm["values_meta_sha256"],
            "factor_data_version": norm["data_version"],
            "factor_as_of": norm["as_of"],
            "factor_approved": norm.get("approved"),
            "factor_approval_id": norm.get("approval_id"),
            "factor_validation_status": "PASS",
            "factor_validation_period": {"start": val_start, "end": val_end},
            "factor_validation_evidence_sha256": norm["validation_evidence_sha256"],
            "factor_lookahead": norm["lookahead"],
            "factor_validation_warnings": list(norm.get("validation_warnings") or []),
            "factor_duplicate_factor_evidence": norm.get("duplicate_factor_evidence"),
            "pit_boundary": "frozen factor values up to as_of; labels evaluated separately by the engine",
        },
        "verified": {k: v for k, v in verified.items() if k != "meta"},
        "validation_path": str(validation_path.resolve()),
    }


def _update_spec_external_refs(spec: dict[str, Any], updates: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Return a copy of a normalized spec with selected external feature refs replaced."""
    from quantlab.engine import spec_v2 as sv2

    spec_copy = copy.deepcopy(spec)
    sp = spec_copy["spec"]
    raw_features: dict[str, Any] = {}
    for fname, meta in sp["features"].items():
        ext = extf.external_meta_from_spec_feature(meta)
        if ext is not None:
            new_ext = updates.get(fname, ext)
            raw_features[fname] = {"external_factor": new_ext, "description": meta.get("description")}
        else:
            raw_features[fname] = meta["expression"]
    errors: list[str] = []
    new_features = sv2._norm_features(raw_features, errors)
    if errors:
        raise FactorAssetError("failed to rebuild features after external values update: " + "; ".join(errors), code="E_INVALID_SPEC")
    sp["features"] = new_features
    # rebuild derived transformation/signal references unchanged (names preserved)
    return spec_copy


def prepare_full_reproduction(
    store: Any,
    spec: dict[str, Any],
    repro_root: Path | str,
    *,
    backend: str = "auto",
    limits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recompute external frozen factors via the approved backend for `reproduce --mode full`."""
    ext_feats = extf.iter_external_features(spec)
    if not ext_feats:
        return {"spec": spec, "report": None}
    seen: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    feature_updates: dict[str, dict[str, Any]] = {}
    feature_reports: list[dict[str, Any]] = []
    out_base = Path(repro_root) / "external_factors"
    overall = "IDENTICAL"

    def _rank(cls: str) -> int:
        if cls in ("FAILED", "APPROVAL_REQUIRED"):
            return 4
        if cls == "MISSING_ARTIFACT":
            return 3
        if cls == "DIFFERENT":
            return 2
        if cls == "NUMERICALLY_EQUIVALENT":
            return 1
        return 0

    for fname, ext in ext_feats:
        key = (
            str(ext.get("research_id")), str(ext.get("factor_id")),
            str(ext.get("factor_version")), str(ext.get("factor_run_id")),
        )
        if key not in seen:
            try:
                res = reproduce_factor(
                    store, key[0], key[1], run_id=key[3], version=key[2], backend=backend,
                    limits=limits, record_reproduction=False,
                    save_recomputed_to=out_base / f"{key[0]}__{key[1]}__{key[2]}__{key[3]}",
                )
                cls = str(res.get("classification"))
                rec_values = (res.get("values_comparison") or {}).get("recomputed_values")
                detail = {
                    "research_id": key[0],
                    "factor_id": key[1],
                    "factor_version": key[2],
                    "factor_run_id": key[3],
                    "classification": cls,
                    "identical": bool(res.get("identical")),
                    "metrics_max_abs_diff": res.get("metrics_max_abs_diff"),
                    "values_max_abs_diff": (res.get("values_comparison") or {}).get("max_abs_diff"),
                    "values_n_mismatch": (res.get("values_comparison") or {}).get("n_mismatch_exact"),
                    "data_version_recorded": res.get("data_version_recorded"),
                    "data_version_reproduced": res.get("data_version_reproduced"),
                    "code_hash": res.get("code_hash"),
                    "recomputed_values": rec_values,
                    "execution": res.get("execution"),
                    "warnings": res.get("warnings") or [],
                }
            except ExecutionError as exc:
                cls = "APPROVAL_REQUIRED" if exc.code == "E_APPROVAL_REQUIRED" else "FAILED"
                rec_values = None
                detail = {
                    "research_id": key[0], "factor_id": key[1], "factor_version": key[2],
                    "factor_run_id": key[3], "classification": cls,
                    "error": str(exc), "error_code": exc.code,
                    "next_actions": (exc.detail or {}).get("next_actions") if isinstance(exc.detail, dict) else None,
                }
            except Exception as exc:  # noqa: BLE001
                cls = "FAILED"
                rec_values = None
                detail = {
                    "research_id": key[0], "factor_id": key[1], "factor_version": key[2],
                    "factor_run_id": key[3], "classification": cls,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            seen[key] = {
                "definition_type": ext.get("definition_type"),
                "classification": cls, "detail": detail, "recomputed_values": rec_values,
            }
        info = seen[key]
        cls = info["classification"]
        norm_cls = "FAILED" if cls in ("FAILED", "APPROVAL_REQUIRED") or cls.startswith("FAILED") else cls
        if _rank(norm_cls) > _rank(overall):
            overall = norm_cls
        rec_values = info["recomputed_values"]
        if cls == "NUMERICALLY_EQUIVALENT" and isinstance(rec_values, dict):
            new_ext = dict(ext)
            new_ext["values_path"] = rec_values["values_path"]
            new_ext["values_sha256"] = rec_values["values_sha256"]
            new_ext["values_meta_path"] = rec_values["values_meta_path"]
            new_ext["values_meta_sha256"] = rec_values["values_meta_sha256"]
            norm, errs = extf.normalize_external_ref(new_ext)
            if errs:
                raise FactorAssetError("; ".join(errs), code="E_INVALID_EXTERNAL_FACTOR")
            feature_updates[fname] = norm
        feature_reports.append({"feature": fname, **info["detail"]})
    spec_to_run = _update_spec_external_refs(spec, feature_updates) if feature_updates else spec
    has_expression = any(info.get("definition_type") == "expression" for info in seen.values())
    has_python = any(info.get("definition_type") != "expression" for info in seen.values())
    if has_expression and not has_python:
        method = (
            "declarative expression external factor recomputed in-process by the safe expression engine (no Python "
            "execution); recomputed frozen values compared to recorded artifact; portfolio engine re-executed on "
            "frozen (IDENTICAL) or numerically equivalent recomputed values"
        )
    elif has_expression and has_python:
        method = (
            "external factor values recomputed (approved Python factor code through the controlled execution backend; "
            "expression factors in-process by the safe expression engine); recomputed frozen values compared to "
            "recorded artifact; portfolio engine re-executed on frozen (IDENTICAL) or numerically equivalent recomputed values"
        )
    else:
        method = (
            "approved factor code recomputed through the controlled execution backend; recomputed frozen values "
            "compared to recorded artifact; portfolio engine re-executed on frozen (IDENTICAL) or numerically "
            "equivalent recomputed values"
        )
    report = {
        "classification": overall,
        "recomputation_performed": True,
        "method": method,
        "features": feature_reports,
        "unique_factors": list(seen.values()),
    }
    if overall in ("DIFFERENT", "FAILED", "MISSING_ARTIFACT"):
        report["reason"] = (
            "one or more external factor recomputations were "
            + ("MISSING_ARTIFACT (frozen artifact missing; never classified as equivalent)" if overall == "MISSING_ARTIFACT"
               else "DIFFERENT/FAILED/APPROVAL_REQUIRED")
        )
    return {"spec": spec_to_run, "report": report}


__all__ = [
    "prepare_full_reproduction",
    "resolve_external_factor_for_backtest",
    "sha256_file",
]
