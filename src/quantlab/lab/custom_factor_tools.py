"""High-level custom factor workflow tools (init/test/run/inspect/versions/diff/restore/reproduce).

All operations are generic (no factor-specific branches) and reuse the existing
lab workspace, experiment registry, run manifest, expression engine, analytics
and PIT research panel.  Python custom factors run only through the reviewed
execution backend; declarative expressions run through the safe expression
engine with no approval required.
"""

from __future__ import annotations

import ast
import datetime as dt
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml

from quantlab.engine.expressions import (
    evaluate_dense,
    expression_deps,
    expression_hash,
    normalize_expression,
    parse_expression,
)
from quantlab.lab.custom_factor import (
    FactorAssetError,
    append_lifecycle,
    auxiliary_snapshot_mismatch_message,
    auxiliary_snapshot_mismatches,
    auxiliary_snapshot_missing_optional,
    diff_versions,
    factor_dir,
    factor_reference_file,
    factor_test_file,
    factor_working_files,
    find_factor_assets,
    lifecycle_events,
    list_versions,
    normalize_metadata,
    record_version_run,
    register_factor,
    resolve_version,
    sha256_bytes,
    validate_factor_metadata,
    version_dir,
    working_matches_version,
    write_version_file,
)
from quantlab.lab.experiment_tools import create_experiment
from quantlab.lab.factor_tools import (
    evaluate_dense_on_panel,
    evaluate_factor,
)
from quantlab.lab.factor_validation import _compact_run, _safety_scan, validate_factor
from quantlab.lab.research_data import (
    effective_warmup,
    load_panel,
    make_slice,
    sample_slice,
    window_start_from_panel,
)
from quantlab.lab.research_execution import ExecutionError, execute_code
from quantlab.lab.workspace import init_workspace, research_workspace_dir, workspace_manifest
from quantlab.timeutil import now_iso, parse_date

FACTOR_PYTHON_TEMPLATE = '''"""Custom factor: {factor_id} (v{factor_version}).

Edit this file inside the research workspace.  The SDK contract:

* subclass ``CustomFactor``;
* keep the class attributes below in sync with ``metadata.yaml``;
* ``compute(data, context)`` receives only the declared PIT input fields
  (``data.field("name")`` -> dense ``[n_days, n_syms]`` float64 array, NaN for
  missing; rows before ``data.window_start_row`` are warm-up history) and
  returns a dense ``[n_days, n_syms]`` float64 array (NaN for missing);
* use trailing information only (rows <= t); forward-return labels are never
  provided;
* this code is executed ONLY after explicit review approval
  (``quantlab research execution approve ...``).
"""

from __future__ import annotations

import numpy as np

from quantlab.lab.custom_factor import CustomFactor, FactorContext, FactorData


class Factor(CustomFactor):
    factor_id = {factor_id_repr}
    factor_name = {factor_name_repr}
    factor_version = {factor_version_repr}
    description = {description_repr}
    mathematical_definition = {formula_repr}
    required_fields = {required_fields_repr}
    lookback = {lookback!r}
    frequency = {frequency_repr}
    parameters = {parameters_repr}
    direction = {direction_repr}
    source_type = {source_type_repr}
    source_reference = {source_reference_repr}
    author_type = {author_type_repr}

    def validate_parameters(self, parameters):
        params = dict(self.parameters)
        params.update(parameters or {{}})
        # Validate/cast runtime parameters here; raise ValueError on invalid input.
        return params

    def compute(self, data: FactorData, context: FactorContext) -> np.ndarray:
        raise NotImplementedError(
            "TODO: implement the trailing-only factor computation in this workspace file, "
            "register a version and request explicit review approval before execution"
        )
'''

TEST_TEMPLATE = '''"""Workspace tests for the custom factor (executed only after review approval).

Run through: ``quantlab factor test --research-id <id> --factor-id <fid> --json``
(the test file is executed in the approved-code backend; it is not a sandbox).
"""

from __future__ import annotations

import numpy as np

from quantlab.lab.custom_factor import FactorContext, FactorData


def _synthetic_data(n_days: int = 80, n_syms: int = 3, fields=("daily_return", "amount")):
    calendar = tuple(f"2024-01-{i + 1:02d}" for i in range(n_days))
    symbols = tuple(f"S{j}" for j in range(n_syms))
    t = np.arange(n_days, dtype=np.float64)[:, None]
    x = np.arange(n_syms, dtype=np.float64)[None, :]
    data_fields = {}
    for name in fields:
        data_fields[name] = np.nan  # replaced below
    data_fields = {
        name: (np.sin(0.3 * t + 0.7 * x) + 2.0 + 0.1 * x) * (1.0 if name == "amount" else 0.01) * 100.0
        for name in fields
    }
    return FactorData(
        calendar=calendar, symbols=symbols, fields=data_fields,
        eligible=np.ones((n_days, n_syms), dtype=bool), window_start_row=0,
        parameters={}, data_version="synthetic_test",
    )


def _make_factor():
    from factor import Factor

    return Factor()


def test_metadata_contract():
    factor = _make_factor()
    assert factor.validate_metadata() == []
    assert factor.factor_id and factor.factor_version and factor.required_fields


def test_compute_contract():
    factor = _make_factor()
    data = _synthetic_data(fields=tuple(factor.required_fields))
    ctx = FactorContext(
        factor_id=factor.factor_id, factor_version=factor.factor_version,
        research_id="synthetic_test", frequency=factor.frequency, as_of=data.calendar[-1],
        start=data.calendar[0], end=data.calendar[-1], lookback=int(factor.lookback),
        parameters=dict(factor.parameters), data_version="synthetic_test",
        warmup_rows=0, window_start_row=0, direction=factor.direction,
    )
    out = factor.compute(data, ctx)
    assert isinstance(out, np.ndarray)
    assert out.shape == (data.n_days, data.n_syms)
    assert np.issubdtype(out.dtype, np.number)
    assert not np.isinf(out).any()
'''

REFERENCE_TEMPLATE = '''"""Independent reference implementation for the custom factor.

MUST NOT import factor.py or reuse the code under test.  Implement the
mathematical definition independently (usually a small clear loop) and return
a dense ``[n_days, n_syms]`` float array aligned to the sample slice.
Executed only after explicit review approval.
"""

from __future__ import annotations

import numpy as np


def compute_reference(data, context):
    raise NotImplementedError(
        "TODO: implement an independent reference calculation of the mathematical definition"
    )
'''


def _json_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def _approve_action(research_id: str, factor_id: str, version: str) -> str:
    return (
        f"uv run quantlab research execution approve --research-id {research_id} --factor-id {factor_id} "
        f"--version {version} --approver <reviewer-name> --review-hash <sha256-of-reviewed-diff> --json"
    )


# ---------------------------------------------------------------------------
# Workspace create / inspect
# ---------------------------------------------------------------------------
def create_workspace(
    store: Any,
    research_id: str,
    *,
    question: str | None = None,
    hypothesis: str | None = None,
    research_stage: str = "EXPLORATORY",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    manifest = init_workspace(
        store, research_id, question=question, hypothesis=hypothesis,
        research_stage=research_stage, metadata=metadata,
    )
    ws = research_workspace_dir(store, research_id)
    for sub in ("factors", "tests", "execution"):
        (ws / sub).mkdir(parents=True, exist_ok=True)
    plan = ws / "plan.json"
    if plan.exists():
        try:
            plan_data = json.loads(plan.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            plan_data = {}
    else:
        plan_data = {}
    plan_data.update(
        {
            "schema": "quantlab.research_plan.v1",
            "research_id": research_id,
            "question": manifest.get("question"),
            "hypothesis": manifest.get("hypothesis"),
            "research_stage": research_stage,
            "updated_at": now_iso(),
            "planned_steps": plan_data.get("planned_steps") or [],
        }
    )
    _json_write(plan, plan_data)
    return {
        "research_id": research_id,
        "workspace_dir": str(ws),
        "manifest": manifest,
        "plan": plan_data,
        "layout": ["manifest.json", "hypothesis.md", "plan.json", "factors/", "tests/", "configs/", "runs/", "metrics/", "reports/", "logs/", "experiments/", "execution/"],
        "isolation": manifest.get("isolation"),
        "note": (
            "Directory isolation only, NOT an OS sandbox. Factor Python code executes only via the "
            "reviewed-code execution backend (explicit content-hash approval; container backend unavailable "
            "unless `research execution backends --json` reports it available)."
        ),
    }


def inspect_workspace(store: Any, research_id: str) -> dict[str, Any]:
    ws = research_workspace_dir(store, research_id)
    manifest = workspace_manifest(store, research_id)
    if manifest is None and not ws.exists():
        raise FactorAssetError(
            f"research workspace {research_id!r} not found; create it with "
            f"`quantlab research workspace create --research-id {research_id} --json`",
            code="E_WORKSPACE_NOT_FOUND",
        )
    plan = None
    if (ws / "plan.json").exists():
        try:
            plan = json.loads((ws / "plan.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            plan = None
    assets = find_factor_assets(store, research_id=research_id)
    by_factor: dict[str, list[dict[str, Any]]] = {}
    for a in assets:
        by_factor.setdefault(str(a.get("factor_id")), []).append(a)
    factors = []
    for fid, recs in sorted(by_factor.items()):
        versions = list_versions(store, research_id, fid)
        latest = versions[-1] if versions else recs[-1]
        factors.append(
            {
                "factor_id": fid,
                "versions": [
                    {
                        "factor_version": r.get("factor_version"),
                        "content_hash": r.get("content_hash"),
                        "lifecycle_status": r.get("lifecycle_status"),
                        "validation_status": r.get("validation_status"),
                        "definition_type": r.get("definition_type"),
                        "source_type": r.get("source_type"),
                    }
                    for r in versions
                ],
                "latest": {
                    "factor_version": latest.get("factor_version"),
                    "lifecycle_status": latest.get("lifecycle_status"),
                    "validation_status": latest.get("validation_status"),
                },
            }
        )
    experiments = []
    exp_dir = ws / "experiments"
    if exp_dir.is_dir():
        for p in sorted(exp_dir.glob("*.json")):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
                experiments.append(
                    {
                        "experiment_id": rec.get("experiment_id"),
                        "experiment_name": rec.get("experiment_name"),
                        "status": rec.get("status"),
                        "factor_id": rec.get("factor_id"),
                        "factor_version": rec.get("factor_version"),
                        "created_at": rec.get("created_at"),
                    }
                )
            except Exception:  # noqa: BLE001
                continue
    executions = []
    ex_dir = ws / "execution"
    if ex_dir.is_dir():
        for rp in sorted(ex_dir.glob("exec_*/record.json")):
            try:
                rec = json.loads(rp.read_text(encoding="utf-8"))
                executions.append(_compact_run(rec))
            except Exception:  # noqa: BLE001
                continue
    return {
        "research_id": research_id,
        "workspace_dir": str(ws),
        "manifest": manifest,
        "plan": plan,
        "factors": factors,
        "experiments": experiments,
        "executions": executions,
        "isolation": (manifest or {}).get("isolation"),
        "formal_db_touched": False,
    }


# ---------------------------------------------------------------------------
# Factor init / register / versions / diff / restore
# ---------------------------------------------------------------------------
def init_factor(
    store: Any,
    research_id: str,
    factor_id: str,
    *,
    definition_type: str = "python",
    name: str | None = None,
    description: str | None = None,
    formula: str | None = None,
    required_fields: list[str] | None = None,
    lookback: int = 1,
    frequency: str = "daily",
    parameters: dict[str, Any] | None = None,
    direction: str = "higher_is_better",
    source_type: str = "AGENT_GENERATED",
    source_reference: str = "",
    author_type: str = "agent",
    hypothesis: str = "",
    version: str = "1.0.0",
    expression: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    create_workspace(store, research_id)
    fdir = factor_dir(store, research_id, factor_id)
    paths = factor_working_files(store, research_id, factor_id)
    if fdir.exists() and any(fdir.iterdir()) and not force:
        raise FactorAssetError(
            f"factor {factor_id!r} already exists in research {research_id!r}; use --force to overwrite "
            "working files (registered versions/runs/experiments are never overwritten) or factor inspect",
            code="E_FACTOR_EXISTS",
        )
    meta = normalize_metadata(
        {
            "factor_id": factor_id,
            "factor_name": name or factor_id.replace("_", " ").title(),
            "factor_version": version,
            "definition_type": definition_type,
            "description": description or f"Custom factor {factor_id} (populate description before research use)",
            "mathematical_definition": formula or "TODO: state the exact mathematical definition",
            "required_fields": required_fields or ["daily_return"],
            "lookback": lookback,
            "frequency": frequency,
            "parameters": parameters or {},
            "direction": direction,
            "source_type": source_type,
            "source_reference": source_reference,
            "author_type": author_type,
            "hypothesis": hypothesis,
            "research_id": research_id,
            "expression": expression,
        }
    )
    errors = validate_factor_metadata(meta)
    if errors:
        raise FactorAssetError("invalid factor metadata: " + "; ".join(errors), code="E_INVALID_FACTOR_METADATA", detail={"errors": errors})
    paths["dir"].mkdir(parents=True, exist_ok=True)
    meta_yaml = {k: v for k, v in meta.items() if v is not None}
    paths["metadata"].write_text(
        yaml.safe_dump(meta_yaml, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    created: list[str] = ["metadata.yaml"]
    if definition_type == "python":
        rf_repr = "(" + ", ".join(repr(f) for f in meta["required_fields"]) + ("," if len(meta["required_fields"]) == 1 else "") + ")"
        code = FACTOR_PYTHON_TEMPLATE.format(
            factor_id=factor_id,
            factor_version=meta["factor_version"],
            factor_id_repr=repr(factor_id),
            factor_name_repr=repr(meta["factor_name"]),
            factor_version_repr=repr(meta["factor_version"]),
            description_repr=repr(meta["description"]),
            formula_repr=repr(meta["mathematical_definition"]),
            required_fields_repr=rf_repr,
            lookback=int(meta["lookback"]),
            frequency_repr=repr(meta["frequency"]),
            parameters_repr=repr(dict(meta["parameters"])),
            direction_repr=repr(meta["direction"]),
            source_type_repr=repr(meta["source_type"]),
            source_reference_repr=repr(meta.get("source_reference") or ""),
            author_type_repr=repr(meta.get("author_type") or "agent"),
        )
        paths["python"].write_text(code, encoding="utf-8")
        created.append("factor.py")
    else:
        try:
            normalize_expression(parse_expression(str(meta.get("expression") or "")))
        except Exception as exc:  # noqa: BLE001
            raise FactorAssetError(f"invalid expression: {exc}", code="E_INVALID_EXPRESSION") from exc
    tdir = Path(store.settings.artifacts_dir) / "research" / research_id / "tests"
    tdir.mkdir(parents=True, exist_ok=True)
    if not (tdir / "test_factor.py").exists():
        (tdir / "test_factor.py").write_text(TEST_TEMPLATE, encoding="utf-8")
        created.append("tests/test_factor.py")
    if definition_type == "python" and not (tdir / "reference.py").exists():
        (tdir / "reference.py").write_text(REFERENCE_TEMPLATE, encoding="utf-8")
        created.append("tests/reference.py")
    if definition_type == "expression":
        next_actions = [
            f"edit {paths['metadata']} (expression + metadata)",
            f"uv run quantlab factor register --research-id {research_id} --factor-id {factor_id} --json",
            f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {meta['factor_version']} --json",
        ]
        warning = (
            "Factor files are DRAFT workspace files; expression factors run in the safe expression engine "
            "and need no approval (an optional tests/reference.py requires approval before it is executed)."
        )
    else:
        next_actions = [
            f"edit {paths['python']}, {paths['metadata']} and tests/reference.py (reference is optional; tests/test_factor.py recommended)",
            f"uv run quantlab factor register --research-id {research_id} --factor-id {factor_id} --json",
            _approve_action(research_id, factor_id, meta["factor_version"]) + "  # after review",
        ]
        warning = "Factor files are DRAFT workspace files; Python execution requires explicit recorded review approval."
    return {
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": meta["factor_version"],
        "definition_type": definition_type,
        "factor_dir": str(fdir),
        "metadata": meta,
        "created_files": created,
        "next_actions": next_actions,
        "warning": warning,
    }


def register(store: Any, research_id: str, factor_id: str, *, version: str | None = None) -> dict[str, Any]:
    res = register_factor(store, research_id, factor_id, version=version)
    rec = res["record"]
    return {
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": rec["factor_version"],
        "created": res["created"],
        "content_hash": rec["content_hash"],
        "code_hash": rec["code_hash"],
        "metadata_hash": rec["metadata_hash"],
        "lifecycle_status": rec["lifecycle_status"],
        "version_dir": str(version_dir(store, research_id, factor_id, rec["factor_version"])),
        "next_actions": (
            [f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {rec['factor_version']} --json"]
            if rec["definition_type"] == "expression"
            else [
                _approve_action(research_id, factor_id, rec["factor_version"]),
                f"uv run quantlab factor test --research-id {research_id} --factor-id {factor_id} --version {rec['factor_version']} --json",
                f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {rec['factor_version']} --json",
            ]
        ),
    }


def versions(store: Any, research_id: str, factor_id: str) -> dict[str, Any]:
    recs = list_versions(store, research_id, factor_id)
    if not recs:
        raise FactorAssetError(f"factor {factor_id!r} has no registered versions in {research_id!r}", code="E_FACTOR_NOT_REGISTERED")
    latest = recs[-1]
    latest_ver = str(latest.get("factor_version"))
    work_match, work_reason = working_matches_version(store, research_id, factor_id, latest)
    aux_mismatch = auxiliary_snapshot_mismatches(store, research_id, factor_id, latest_ver)
    aux_missing = auxiliary_snapshot_missing_optional(store, research_id, factor_id, latest_ver)
    effective_reason = work_reason
    if work_match and aux_mismatch:
        effective_reason = auxiliary_snapshot_mismatch_message(aux_mismatch, latest_ver)
    return {
        "research_id": research_id,
        "factor_id": factor_id,
        "n_versions": len(recs),
        "versions": [
            {
                "factor_version": r.get("factor_version"),
                "definition_type": r.get("definition_type"),
                "content_hash": r.get("content_hash"),
                "code_hash": r.get("code_hash"),
                "metadata_hash": r.get("metadata_hash"),
                "metadata_hash_version": r.get("metadata_hash_version"),
                "lifecycle_status": r.get("lifecycle_status"),
                "validation_status": r.get("validation_status"),
                "registered_at": r.get("registered_at"),
                "parameters": r.get("parameters"),
                "required_fields": r.get("required_fields"),
                "lookback": r.get("lookback"),
            }
            for r in recs
        ],
        "working_matches_latest": {
            "matches": bool(work_match and not aux_mismatch),
            "reason": effective_reason,
            "auxiliary_snapshot_mismatches": aux_mismatch,
            "auxiliary_snapshot_missing_optional_files": aux_missing,
        },
    }


def factor_diff(store: Any, research_id: str, factor_id: str, from_version: str, to_version: str) -> dict[str, Any]:
    return diff_versions(store, research_id, factor_id, from_version, to_version)


# ---------------------------------------------------------------------------
# Factor test
# ---------------------------------------------------------------------------
def _smoke_window(store: Any) -> tuple[dt.date, dt.date]:
    """Lightweight recent ~1-year window from the warehouse catalog for smoke tests."""
    try:
        from quantlab.lab.catalog import catalog

        cat = catalog(store)
        for d in cat.get("datasets") or []:
            if d.get("dataset") == "stock_bars":
                rng = d.get("date_range") or {}
                max_d = rng.get("max")
                if max_d:
                    end_d = dt.date.fromisoformat(str(max_d)[:10])
                    return end_d - dt.timedelta(days=365), end_d
    except Exception:  # noqa: BLE001
        pass
    return dt.date(2024, 1, 1), dt.date(2024, 12, 31)


def run_factor_test(
    store: Any,
    research_id: str,
    factor_id: str,
    *,
    version: str | None = None,
    backend: str = "auto",
    limits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rec = resolve_version(store, research_id, factor_id, version)
    ver = rec["factor_version"]
    matches, reason = working_matches_version(store, research_id, factor_id, rec)
    if not matches:
        raise FactorAssetError(
            f"working files do not match registered version {ver}: {reason}",
            code="E_FACTOR_VERSION_MISMATCH",
            detail={"hint": "run `quantlab factor register` (bump factor_version for changes) before testing"},
        )
    static_checks: list[dict[str, Any]] = []
    meta_errors = validate_factor_metadata(rec, allow_reserved_source=True)
    static_checks.append(
        {"check_id": "metadata_contract", "status": "PASS" if not meta_errors else "FAIL", "detail": "metadata valid" if not meta_errors else "; ".join(meta_errors)}
    )
    vdir = version_dir(store, research_id, factor_id, ver)
    test_file = factor_test_file(store, research_id, factor_id)
    ref_file = factor_reference_file(store, research_id, factor_id)
    static_checks.append(
        {
            "check_id": "workspace_test_file",
            "status": "PASS" if test_file is not None else "WARN",
            "detail": f"found {test_file.name}" if test_file else "no tests/test_factor.py in workspace",
        }
    )
    static_checks.append(
        {
            "check_id": "workspace_reference_file",
            "status": "PASS" if ref_file is not None else "WARN",
            "detail": f"found {ref_file.name}" if ref_file else "no independent tests/reference.py in workspace",
        }
    )
    if rec.get("definition_type") == "python":
        fp = vdir / "factor.py"
        try:
            ast.parse(fp.read_text(encoding="utf-8"))
            syntax_ok, syntax_detail = True, "factor.py parses"
        except SyntaxError as exc:
            syntax_ok, syntax_detail = False, f"syntax error: {exc}"
        static_checks.append({"check_id": "python_syntax", "status": "PASS" if syntax_ok else "FAIL", "detail": syntax_detail})
        scan = _safety_scan(fp.read_text(encoding="utf-8", errors="replace"))
        static_checks.append(
            {
                "check_id": "static_safety_scan",
                "status": "WARN" if scan["hits"] else "PASS",
                "detail": ("advisory hits: " + str([h["category"] for h in scan["hits"]])) if scan["hits"] else "advisory scan only, NOT a sandbox",
                "advisory_only": True,
            }
        )
    static_ok = not any(c["status"] == "FAIL" for c in static_checks)
    if not static_ok:
        return {
            "research_id": research_id,
            "factor_id": factor_id,
            "factor_version": ver,
            "status": "FAIL",
            "passed": False,
            "static_checks": static_checks,
            "executions": [],
            "next_actions": ["fix static checks, bump factor_version, register and re-approve"],
        }
    # Present-but-changed/extra workspace tests/reference files are a snapshot mismatch
    # for every definition type (absent optional files are not mismatches).
    aux_mismatch = auxiliary_snapshot_mismatches(store, research_id, factor_id, ver)
    if aux_mismatch:
        mismatch_msg = auxiliary_snapshot_mismatch_message(aux_mismatch, ver)
        return {
            "research_id": research_id,
            "factor_id": factor_id,
            "factor_version": ver,
            "status": "CONTENT_MISMATCH",
            "passed": False,
            "static_checks": static_checks,
            "executions": [],
            "reason": mismatch_msg,
            "auxiliary_snapshot_mismatches": aux_mismatch,
            "auxiliary_snapshot_missing_optional_files": auxiliary_snapshot_missing_optional(store, research_id, factor_id, ver),
            "next_actions": [
                f"uv run quantlab factor restore --research-id {research_id} --factor-id {factor_id} --version {ver} --json",
                "or remove extra workspace tests/reference files / bump factor_version, register a new version and re-approve",
            ],
            "warning": "Workspace tests/reference must match the registered version snapshot.",
        }
    smoke_start, smoke_end = _smoke_window(store)
    if rec.get("definition_type") == "expression":
        # Expression factors: platform-safe in-process smoke evaluation on a small slice (no approval needed)
        ast_obj = normalize_expression(parse_expression(str(rec.get("expression") or "")))
        loaded = load_panel(store, start=smoke_start, end=smoke_end, warmup_days=effective_warmup(None, 40, int(rec.get("lookback") or 1)))
        sl = sample_slice(loaded, lookback=int(rec.get("lookback") or 1))
        t0 = time.perf_counter()
        try:
            vals = evaluate_dense(ast_obj, sl, eligibility=sl._eligibility_mask)
            ok = vals.shape == (sl.n_days, sl.n_syms) and not np.isinf(vals).any()
            detail = f"expression evaluated on sample slice {sl.n_days}x{sl.n_syms}; finite={int(np.isfinite(vals).sum())}"
            status = "PASS" if ok else "FAIL"
        except Exception as exc:  # noqa: BLE001
            detail = f"expression evaluation failed: {type(exc).__name__}: {exc}"
            status = "FAIL"
        return {
            "research_id": research_id,
            "factor_id": factor_id,
            "factor_version": ver,
            "status": status,
            "passed": status == "PASS",
            "static_checks": static_checks,
            "expression_smoke": {"status": status, "detail": detail, "wall_seconds": round(time.perf_counter() - t0, 4)},
            "executions": [],
            "next_actions": [f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {ver} --json"],
        }
    # Python: approval must cover the workspace auxiliary files actually staged.
    from quantlab.lab.research_execution import _aux_files_for, find_approval

    aux_files = _aux_files_for(store, research_id, factor_id)
    aux_hashes = {rel: sha256_bytes(p.read_bytes()) for rel, p in aux_files.items()}
    approval, approve_reason = find_approval(
        store,
        research_id=research_id,
        factor_id=factor_id,
        factor_version=ver,
        code_hash=str(rec.get("code_hash")),
        metadata_hash=str(rec.get("metadata_hash")),
        aux_hashes=aux_hashes if test_file is not None else {},
    )
    if approval is None:
        return {
            "research_id": research_id,
            "factor_id": factor_id,
            "factor_version": ver,
            "status": "APPROVAL_REQUIRED",
            "passed": False,
            "static_checks": static_checks,
            "executions": [],
            "reason": approve_reason,
            "next_actions": [_approve_action(research_id, factor_id, ver)],
            "warning": "Python factor execution requires explicit recorded review approval (code_hash + metadata_hash); no auto-approval.",
        }
    # Approved: run workspace tests (if any) and a small smoke compute through the backend.
    loaded = load_panel(store, start=smoke_start, end=smoke_end, warmup_days=effective_warmup(None, 40, int(rec.get("lookback") or 1)))
    sl = sample_slice(loaded, lookback=int(rec.get("lookback") or 1))
    # sample slice starts later in history; window start is 0 for the sample
    params = dict(rec.get("parameters") or {})
    ctx = {
        "factor_id": factor_id, "factor_version": ver, "research_id": research_id,
        "frequency": rec.get("frequency"), "as_of": sl.calendar[-1].isoformat() if sl.calendar else None,
        "start": loaded.start.isoformat(), "end": loaded.end.isoformat(),
        "lookback": int(rec.get("lookback") or 1), "parameters": params,
        "data_version": loaded.data_version, "direction": rec.get("direction"),
    }
    executions = []
    test_exec = None
    content_mismatch: dict[str, Any] | None = None
    try:
        if test_file is not None:
            test_exec = execute_code(
                store, research_id=research_id, factor_id=factor_id, version_record=rec,
                kind="factor_test", mode="test", sl=sl, field_names=list(rec.get("required_fields") or []),
                parameters=params, context=ctx, window_start_row=0, backend=backend, limits=limits,
                keep_input=False,
            )
            executions.append(_compact_run(test_exec))
        smoke_exec = execute_code(
            store, research_id=research_id, factor_id=factor_id, version_record=rec,
            kind="factor_test_smoke", mode="factor", sl=sl,
            field_names=list(rec.get("required_fields") or []), parameters=params, context=ctx,
            window_start_row=0, backend=backend, limits=limits, keep_input=False,
        )
        executions.append(_compact_run(smoke_exec))
    except ExecutionError as exc:
        if exc.code == "E_FACTOR_CONTENT_MISMATCH":
            content_mismatch = {
                "code": exc.code,
                "error": str(exc),
                "mismatches": (exc.detail or {}).get("mismatches") if isinstance(exc.detail, dict) else None,
            }
            smoke_exec = {"status": "CONTENT_MISMATCH", "reason": str(exc), "error": str(exc), "error_code": exc.code}
            executions.append({"status": "CONTENT_MISMATCH", "error_code": exc.code, "error": str(exc)})
        elif exc.code == "E_EXECUTION_BUSY":
            raise
        else:
            smoke_exec = {"status": "FAILED", "reason": str(exc), "error": str(exc), "error_code": exc.code}
            executions.append({"status": "FAILED", "error_code": exc.code, "error": str(exc)})
    ok_test = test_exec is None or test_exec.get("status") == "SUCCEEDED"
    ok_smoke = smoke_exec.get("status") == "SUCCEEDED"
    if content_mismatch is not None:
        status = "CONTENT_MISMATCH"
    else:
        status = "PASS" if ok_test and ok_smoke else (
            "APPROVAL_REQUIRED" if any(e.get("status") == "APPROVAL_REQUIRED" for e in executions) else (
                "UNAVAILABLE" if any(e.get("status") == "UNAVAILABLE" for e in executions) else "FAIL"
            )
        )
    next_actions: list[str] = []
    if status == "PASS":
        next_actions = [f"uv run quantlab factor validate --research-id {research_id} --factor-id {factor_id} --version {ver} --json"]
    elif status == "CONTENT_MISMATCH":
        next_actions = [
            f"uv run quantlab factor restore --research-id {research_id} --factor-id {factor_id} --version {ver} --json",
            "or remove extra workspace tests/reference files / bump factor_version, register a new version and re-approve",
        ]
    elif status == "APPROVAL_REQUIRED":
        next_actions = [
            _approve_action(research_id, factor_id, ver),
            f"uv run quantlab factor restore --research-id {research_id} --factor-id {factor_id} --version {ver} --json  # if workspace tests/reference differ from the snapshot",
        ]
    elif status == "UNAVAILABLE":
        next_actions = [
            "uv run quantlab research execution backends --json",
            f"uv run quantlab factor test --research-id {research_id} --factor-id {factor_id} --version {ver} --backend trusted_subprocess --json  # approved reviewed code only",
        ]
    elif status == "FAIL":
        failed_ids = [
            str(e.get("execution_id")) for e in executions
            if e.get("status") not in (None, "SUCCEEDED") and e.get("execution_id")
        ]
        next_actions = [
            *([f"uv run quantlab research execution status --run-id {eid} --json" for eid in failed_ids[:2]]),
            "fix the failing workspace test/smoke execution, bump factor_version, register and re-approve",
        ]
    diagnostics: list[dict[str, Any]] = []
    for raw in (test_exec, smoke_exec):
        if isinstance(raw, dict) and raw.get("status") not in (None, "SUCCEEDED"):
            diagnostics.append({
                "kind": raw.get("kind"),
                "mode": raw.get("mode"),
                "execution_id": raw.get("execution_id"),
                "status": raw.get("status"),
                "error": raw.get("error") or raw.get("reason"),
                "error_code": raw.get("error_code"),
                "stdout_tail": str(raw.get("stdout") or "")[-2000:],
                "stderr_tail": str(raw.get("stderr") or "")[-2000:],
                "record_path": raw.get("record_path"),
            })
    return {
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": ver,
        "status": status,
        "passed": status == "PASS",
        "approval": {k: approval.get(k) for k in ("approval_id", "approver", "review_hash", "approved_at")},
        "static_checks": static_checks,
        "test_execution": _compact_run(test_exec) if test_exec else None,
        "smoke_execution": _compact_run(smoke_exec),
        "executions": executions,
        "reason": (content_mismatch or {}).get("error") if content_mismatch else None,
        **({"auxiliary_snapshot_mismatches": content_mismatch.get("mismatches")} if content_mismatch and content_mismatch.get("mismatches") else {}),
        "failure_diagnostics": diagnostics,
        "next_actions": next_actions,
        "warning": "Reviewed trusted local subprocess (or container if available): see execution isolation_claim; NOT an OS sandbox when trusted_subprocess.",
    }


# ---------------------------------------------------------------------------
# Factor run
# ---------------------------------------------------------------------------
def _dense_from_slice_rows(values: np.ndarray, slice_ndays: int, n_syms: int, panel_ndays: int) -> np.ndarray:
    dense = np.full((panel_ndays, n_syms), np.nan, dtype=np.float64)
    n = min(slice_ndays, panel_ndays, values.shape[0])
    dense[:n, : values.shape[1]] = values[:n]
    return dense


def _write_values_parquet(
    store: Any,
    research_id: str,
    factor_id: str,
    version: str,
    run_id: str,
    dense_in_window: np.ndarray,
    calendar: list[dt.date],
    symbols: list[str],
    *,
    window_start_row: int,
    code_hash: str,
    data_version: str | None,
    metadata_hash: str | None = None,
    content_hash: str | None = None,
    definition_type: str | None = None,
    source_type: str | None = None,
    parameters: dict[str, Any] | None = None,
    as_of: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    out_dir: Path | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if out_dir is None:
        vdir = version_dir(store, research_id, factor_id, version)
        out_dir = vdir / "values"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows_sym: list[str] = []
    rows_date: list[dt.date] = []
    rows_val: list[float] = []
    n_days = min(len(calendar), dense_in_window.shape[0])
    for r in range(window_start_row, n_days):
        row = dense_in_window[r]
        finite_cols = np.flatnonzero(np.isfinite(row))
        for c in finite_cols.tolist():
            rows_sym.append(symbols[c])
            rows_date.append(calendar[r])
            rows_val.append(float(row[c]))
    frame = pl.DataFrame({"symbol": rows_sym, "date": rows_date, "factor_value": rows_val}, schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64})
    pq = out_dir / f"{run_id}.parquet"
    frame.write_parquet(pq)
    meta = {
        "schema": "quantlab.factor_values.v1",
        "run_id": run_id,
        "factor_run_id": run_id,
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": version,
        "definition_type": definition_type,
        "source_type": source_type,
        "code_hash": code_hash,
        "metadata_hash": metadata_hash,
        "content_hash": content_hash,
        "data_version": data_version,
        "parameters": dict(parameters or {}),
        "as_of": as_of or (calendar[n_days - 1].isoformat() if n_days else None),
        "period": {"start": period_start, "end": period_end},
        "calendar": [d.isoformat() for d in calendar[:n_days]],
        "symbols": list(symbols),
        "window_start_row": int(window_start_row),
        "n_rows": int(n_days),
        "n_syms": int(len(symbols)),
        "n_values": len(rows_val),
        "values_sha256": hashlib.sha256(pq.read_bytes()).hexdigest(),
        "values_bytes": int(pq.stat().st_size),
        "computed_at": now_iso(),
        "labels_included": False,
        "note": "Frozen PIT factor values long format (symbol,date,factor_value); forward labels never included.",
        **(extra_meta or {}),
    }
    meta_for_file = {k: v for k, v in meta.items() if k not in ("values_path", "values_meta_path")}
    _json_write(out_dir / f"{run_id}.meta.json", meta_for_file)
    return {"values_path": str(pq), "values_meta_path": str(out_dir / f"{run_id}.meta.json"), **meta_for_file}


def _load_values_dense(parquet_path: str | Path, meta_path: str | Path) -> tuple[np.ndarray, dict[str, Any]]:
    meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    calendar = [dt.date.fromisoformat(d) for d in meta["calendar"]]
    symbols = list(meta["symbols"])
    dense = np.full((len(calendar), len(symbols)), np.nan, dtype=np.float64)
    date_map = {d: i for i, d in enumerate(calendar)}
    sym_map = {s: j for j, s in enumerate(symbols)}
    frame = pl.read_parquet(parquet_path)
    for rec in frame.iter_rows(named=True):
        d = rec["date"]
        if not isinstance(d, dt.date):
            d = dt.date.fromisoformat(str(d)[:10])
        r, c = date_map.get(d), sym_map.get(str(rec["symbol"]))
        if r is not None and c is not None:
            dense[r, c] = float(rec["factor_value"])
    return dense, meta


def run_custom_factor(
    store: Any,
    research_id: str,
    factor_id: str,
    *,
    version: str | None = None,
    start: str | dt.date = "2016-01-01",
    end: str | dt.date = "2025-12-31",
    horizon: int = 5,
    decay_horizons: list[int] | None = None,
    quantiles: int = 5,
    frequency: str = "weekly",
    top_n: int = 30,
    direction: str = "ascending",
    min_names: int = 30,
    warmup_days: int = 400,
    backend: str = "auto",
    limits: dict[str, Any] | None = None,
    save_values: bool = True,
    output_path: Path | str | None = None,
) -> dict[str, Any]:
    rec = resolve_version(store, research_id, factor_id, version)
    ver = str(rec["factor_version"])
    matches, reason = working_matches_version(store, research_id, factor_id, rec)
    if not matches:
        raise FactorAssetError(
            f"working files do not match registered version {ver}: {reason}",
            code="E_FACTOR_VERSION_MISMATCH",
            detail={"hint": "register the edited working files as a new version first"},
        )
    # Snapshot binding applies to every definition type at run time too: a present-but-changed
    # or extra workspace tests/reference file requires restore or a new registered version.
    aux_mismatch = auxiliary_snapshot_mismatches(store, research_id, factor_id, ver)
    if aux_mismatch:
        raise FactorAssetError(
            auxiliary_snapshot_mismatch_message(aux_mismatch, ver),
            code="E_FACTOR_CONTENT_MISMATCH",
            detail={"mismatches": aux_mismatch, "factor_version": ver},
        )
    lookback = int(rec.get("lookback") or 1)
    warm = effective_warmup(None, int(warmup_days), lookback)
    start_d = parse_date(start) if isinstance(start, str) else start
    end_d = parse_date(end) if isinstance(end, str) else end
    loaded = load_panel(store, start=start_d, end=end_d, warmup_days=warm)
    params = dict(rec.get("parameters") or {})
    t0 = time.perf_counter()
    execution_rec = None
    values_dense_window = None
    if rec.get("definition_type") == "expression":
        expr = str(rec.get("expression") or "")
        result = evaluate_factor(
            store, expression=expr, start=start_d, end=end_d, horizon=horizon,
            decay_horizons=decay_horizons, quantiles=quantiles, frequency=frequency,
            top_n=top_n, direction=direction, min_names=min_names, warmup_days=warm,
            universe=loaded.universe,
        )
        result["definition_type"] = "expression"
        result["factor_id"] = factor_id
        result["expression_hash"] = expression_hash(normalize_expression(parse_expression(expr)))
    else:
        solver = _PythonSolver(store, rec, loaded, backend=backend, limits=limits, parameters=params)
        execution_rec, values = solver.compute_full(start_d, end_d)
        if execution_rec.get("status") != "SUCCEEDED" or values is None:
            raise ExecutionError(
                f"factor execution {execution_rec.get('status')}: {execution_rec.get('error') or execution_rec.get('reason')}",
                code=(
                    "E_APPROVAL_REQUIRED" if execution_rec.get("status") == "APPROVAL_REQUIRED"
                    else "E_BACKEND_UNAVAILABLE" if execution_rec.get("status") == "UNAVAILABLE"
                    else "E_FACTOR_EXECUTION_FAILED"
                ),
                detail={"execution": _compact_run(execution_rec), "next_actions": (
                    [_approve_action(research_id, factor_id, ver)] if execution_rec.get("status") == "APPROVAL_REQUIRED" else [
                        "uv run quantlab research execution backends --json"
                    ]
                )},
            )
        dense_full = _dense_from_slice_rows(values, solver.slice_n_days, loaded.panel.n_syms, loaded.panel.n_days)
        values_dense_window = dense_full
        meta = {
            "expression": f"custom_python_factor({factor_id}@{ver})",
            "base_expression": f"custom_python_factor({factor_id}@{ver})",
            "neutralization": [],
            "expression_hash": str(rec.get("content_hash") or "")[:16],
            "dependencies": {"fields": list(rec.get("required_fields") or []), "functions": [], "existing_factors": [], "feature_refs": [], "max_daily_lookback": lookback, "cross_section": None},
        }
        result = evaluate_dense_on_panel(
            store, loaded.panel, dense_full, meta, factor_id=factor_id,
            start_d=start_d, end_d=end_d, horizon=horizon, decay_horizons=decay_horizons,
            quantiles=quantiles, frequency=frequency, top_n=top_n, direction=direction,
            min_names=min_names, mask=loaded.eligibility,
            lookahead=None, universe=loaded.universe,
            extra_warnings=[
                "Python custom factor executed via reviewed-code execution backend; "
                "see execution record for isolation_claim (NOT an OS sandbox when trusted_subprocess).",
            ],
            t0=t0,
        )
        result["definition_type"] = "python"
        result["factor_id"] = factor_id
        result["factor_code_hash"] = rec.get("code_hash")
        result["result_stats"] = execution_rec.get("result_stats")
        result["execution"] = _compact_run(execution_rec)
    result["factor_version"] = ver
    result["factor_source_type"] = rec.get("source_type")
    result["factor_metadata_hash"] = rec.get("metadata_hash")
    result["factor_content_hash"] = rec.get("content_hash")
    result["factor_lifecycle_status"] = rec.get("lifecycle_status")
    result["research_id"] = research_id
    result["parameters"] = params
    result["exploratory_warning"] = (
        "EXPLORATORY factor evaluation metrics (IC/quantiles/turnover; no portfolio costs applied in this record): "
        "2016-2025 history was viewed in earlier phases; not an alpha verdict; portfolio backtest is recorded "
        "separately by `lab backtest run --custom-factor`; custom factors never auto-enter paper trading or the formal strategy library."
    )
    result.setdefault("warnings", []).append(result["exploratory_warning"])

    # Persist values for in-window rows only (optional but default on)
    values_info: dict[str, Any] | None = None
    run_stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    exp_id = f"factor_{factor_id}_{ver}_{frequency}_{run_stamp}"
    lineage_kwargs = {
        "metadata_hash": rec.get("metadata_hash"),
        "content_hash": rec.get("content_hash"),
        "definition_type": rec.get("definition_type"),
        "source_type": rec.get("source_type"),
        "parameters": params,
        "as_of": end_d.isoformat(),
        "period_start": start_d.isoformat(),
        "period_end": end_d.isoformat(),
    }
    if save_values:
        tmp_run_id = exp_id
        if values_dense_window is not None:
            # execution path: slice-ended calendar (no label buffer)
            sl_calendar = loaded.panel.calendar[: loaded.end_row + 1]
            values_info = _write_values_parquet(
                store, research_id, factor_id, ver, tmp_run_id, values_dense_window,
                sl_calendar, loaded.panel.symbols,
                window_start_row=window_start_from_panel(loaded, 0, start_d),
                code_hash=str(rec.get("code_hash")), data_version=loaded.data_version,
                **lineage_kwargs,
            )
        else:
            # expression path: recompute dense on full panel (in-process safe expression)
            ast_obj = normalize_expression(parse_expression(str(rec.get("expression") or "")))
            dense_expr = evaluate_dense(ast_obj, loaded.panel, eligibility=loaded.eligibility)
            cal_end = loaded.panel.calendar[: loaded.end_row + 1]
            values_info = _write_values_parquet(
                store, research_id, factor_id, ver, tmp_run_id, dense_expr[: loaded.end_row + 1],
                cal_end, loaded.panel.symbols,
                window_start_row=window_start_from_panel(loaded, 0, start_d),
                code_hash=str(rec.get("code_hash")), data_version=loaded.data_version,
                **lineage_kwargs,
            )
    # Metrics summary for experiment record
    primary = result.get("primary_ic") or {}
    rank_ic = primary.get("rank_ic") or {} if isinstance(primary, dict) else {}
    metrics = {
        "mean_rank_ic": rank_ic.get("mean_rank_ic"),
        "hac_t": rank_ic.get("hac_t"),
        "icir_weekly": rank_ic.get("icir_weekly"),
        "n_dates": rank_ic.get("n_dates"),
        "coverage_ratio": (result.get("coverage") or {}).get("coverage_ratio"),
        "missing_ratio": (result.get("coverage") or {}).get("missing_ratio"),
        "mean_one_way_turnover": (result.get("turnover") or {}).get("mean_one_way_turnover"),
        "factor_mean": (result.get("factor_stats") or {}).get("mean"),
        "factor_std": (result.get("factor_stats") or {}).get("std"),
        "elapsed_seconds": result.get("elapsed_seconds"),
        "quantity_type": "factor_evaluation_metrics_not_portfolio_returns (backtest portfolio metrics are recorded by `lab backtest run --custom-factor`)",
    }
    ws_dir = research_workspace_dir(store, research_id)
    result_path = ws_dir / "metrics" / f"factor_{factor_id}_{ver}_{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%S%fZ')}.json"
    artifacts_list: list[dict[str, Any]] = [{"kind": "factor_run_result", "path": str(result_path)}]
    if values_info:
        artifacts_list.append({"kind": "factor_values", "path": values_info["values_path"]})
        artifacts_list.append({"kind": "factor_values_meta", "path": values_info["values_meta_path"]})
    if execution_rec:
        artifacts_list.append({"kind": "execution_record", "path": execution_rec.get("record_path")})

    manifest = workspace_manifest(store, research_id) or {}
    payload = {
        "name": f"factor_{factor_id}_{ver}_{frequency}",
        "question": manifest.get("question"),
        "hypothesis": rec.get("hypothesis") or manifest.get("hypothesis"),
        "factor_definition": {
            "factor_id": factor_id,
            "factor_version": ver,
            "definition_type": rec.get("definition_type"),
            "mathematical_definition": rec.get("mathematical_definition"),
            "expression": rec.get("expression"),
            "code_hash": rec.get("code_hash"),
            "parameters": params,
        },
        "factor_id": factor_id,
        "factor_version": ver,
        "factor_code_hash": rec.get("code_hash"),
        "factor_metadata_hash": rec.get("metadata_hash"),
        "factor_definition_type": rec.get("definition_type"),
        "factor_parameters": params,
        "factor_source_type": rec.get("source_type"),
        "dataset_version": result.get("data_version"),
        "universe_definition": result.get("universe"),
        "strategy_parameters": {
            "horizon": int(horizon), "frequency": frequency, "top_n": int(top_n),
            "direction": direction, "min_names": int(min_names), "parameters": params,
        },
        "transaction_cost_model": {"note": "factor evaluation record only (no costs applied here); portfolio backtest with costs/benchmarks is recorded separately by `lab backtest run --custom-factor`"},
        "benchmark": [],
        "random_seed": 0,
        "test_period": {"start": start_d.isoformat(), "end": end_d.isoformat()},
        "period": {"start": start_d.isoformat(), "end": end_d.isoformat()},
        "execution_time_seconds": result.get("elapsed_seconds"),
        "status": "SUCCEEDED",
        "metrics": metrics,
        "raw_metrics": {"primary_ic": result.get("primary_ic"), "factor_stats": result.get("factor_stats"), "coverage": result.get("coverage")},
        "warnings": result.get("warnings") or [],
        "artifacts": artifacts_list,
        "conclusion": (
            "EXPLORATORY factor evaluation recorded (factor metrics only here, no tradability/alpha claim); "
            "backtest via `lab backtest run --custom-factor`; custom factor never auto-promoted."
        ),
        "research_stage": "EXPLORATORY",
        "started_at": result.get("start"),
        "finished_at": now_iso(),
    }
    exp_rec = create_experiment(store, research_id, experiment_id=exp_id, name=payload["name"], payload=payload)
    run_entry = {
        "run_id": exp_rec["experiment_id"],
        "experiment_id": exp_rec["experiment_id"],
        "factor_id": factor_id,
        "factor_version": ver,
        "factor_code_hash": rec.get("code_hash"),
        "factor_content_hash": rec.get("content_hash"),
        "data_version": result.get("data_version"),
        "start": start_d.isoformat(),
        "end": end_d.isoformat(),
        "horizon": int(horizon),
        "decay_horizons": decay_horizons,
        "quantiles": int(quantiles),
        "frequency": frequency,
        "top_n": int(top_n),
        "direction": direction,
        "min_names": int(min_names),
        "warmup_days": warm,
        "parameters": params,
        "metrics": metrics,
        "result_path": str(result_path),
        "values_info": values_info,
        "execution_id": (execution_rec or {}).get("execution_id") if execution_rec else None,
        "execution_record_path": (execution_rec or {}).get("record_path") if execution_rec else None,
        "backend": (execution_rec or {}).get("backend") or "EXPRESSION_ENGINE_IN_PROCESS",
        "isolation_claim": (execution_rec or {}).get("isolation_claim") or "SAFE_DECLARATIVE_EXPRESSION_ENGINE_NO_PYTHON_EVAL",
        "created_at": now_iso(),
    }
    record_version_run(store, research_id, factor_id, ver, run_entry)
    # lifecycle: only VALIDATED -> RESEARCHED; never auto-validate or claim alpha
    events = lifecycle_events(store, research_id, factor_id, ver)
    current = events[-1]["status"] if events else rec.get("lifecycle_status") or "DRAFT"
    lifecycle_updated = False
    if current == "VALIDATED":
        append_lifecycle(store, research_id, factor_id, ver, "RESEARCHED", reason=f"evaluated in run {exp_rec['experiment_id']} (exploratory; not alpha verdict)", actor="quantlab")
        lifecycle_updated = True
    else:
        result["warnings"].append(
            f"lifecycle not advanced to RESEARCHED: current lifecycle={current}; run validation first (`quantlab factor validate ...`)"
        )
    result["experiment_id"] = exp_rec["experiment_id"]
    result["run_id"] = exp_rec["experiment_id"]
    result["lifecycle_updated_to_researched"] = lifecycle_updated
    result["artifacts"] = {
        "result_json": str(result_path),
        "values_parquet": (values_info or {}).get("values_path"),
        "values_meta": (values_info or {}).get("values_meta_path"),
        "execution_record": (execution_rec or {}).get("record_path"),
    }
    result["next_actions"] = [
        f"uv run quantlab factor inspect --research-id {research_id} --factor-id {factor_id} --json",
        f"uv run quantlab factor reproduce --research-id {research_id} --factor-id {factor_id} --run-id {exp_rec['experiment_id']} --json",
        (
            f"uv run quantlab lab backtest run --custom-factor --factor-research-id {research_id} "
            f"--factor-id {factor_id} --factor-version {ver} --factor-run-id {exp_rec['experiment_id']} "
            f"--research-id {research_id} --start {start_d.isoformat()} --end {end_d.isoformat()} --json"
        ),
        f"uv run quantlab lab experiment show {exp_rec['experiment_id']} --json",
    ]
    # Persist the final self-describing result (with run/experiment linkage, artifacts,
    # lifecycle status, warnings and next_actions) AFTER the experiment record exists.
    _json_write(result_path, result)
    if output_path is not None:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        result["artifact_path"] = str(p)
        _json_write(result_path, result)
    return result


class _PythonSolver:
    """Build full slice and execute approved Python factor code."""

    def __init__(self, store: Any, rec: dict[str, Any], loaded: Any, *, backend: str, limits: dict[str, Any] | None, parameters: dict[str, Any]) -> None:
        self.store = store
        self.rec = rec
        self.loaded = loaded
        self.backend = backend
        self.limits = limits
        self.parameters = parameters
        self.slice_n_days = 0
        self.execution: dict[str, Any] | None = None
        self.slice = None

    def compute_full(self, start_d: dt.date, end_d: dt.date) -> tuple[dict[str, Any], np.ndarray | None]:
        sl = make_slice(self.loaded, row_end=self.loaded.end_row)
        self.slice = sl
        self.slice_n_days = sl.n_days
        ws = window_start_from_panel(self.loaded, 0, start_d)
        ctx = {
            "factor_id": self.rec.get("factor_id"), "factor_version": self.rec.get("factor_version"),
            "research_id": self.rec.get("research_id"), "frequency": self.rec.get("frequency"),
            "as_of": sl.calendar[-1].isoformat() if sl.calendar else None,
            "start": start_d.isoformat(), "end": end_d.isoformat(),
            "lookback": int(self.rec.get("lookback") or 1), "parameters": self.parameters,
            "data_version": self.loaded.data_version, "direction": self.rec.get("direction"),
        }
        exec_rec = execute_code(
            self.store, research_id=str(self.rec["research_id"]), factor_id=str(self.rec["factor_id"]),
            version_record=self.rec, kind="factor_run", mode="factor", sl=sl,
            field_names=list(self.rec.get("required_fields") or []),
            parameters=self.parameters, context=ctx, window_start_row=ws,
            backend=self.backend, limits=self.limits, keep_input=False,
        )
        self.execution = exec_rec
        values = None
        if exec_rec.get("status") == "SUCCEEDED" and exec_rec.get("values_path"):
            with np.load(exec_rec["values_path"], allow_pickle=False) as z:
                values = np.asarray(z["values"], dtype=np.float64)
        return exec_rec, values


# ---------------------------------------------------------------------------
# Factor reproduce
# ---------------------------------------------------------------------------
_HEADLINE_METRIC_KEYS = (
    "mean_rank_ic", "hac_t", "icir_weekly", "n_dates", "coverage_ratio", "mean_one_way_turnover",
)


def _metric_diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in _HEADLINE_METRIC_KEYS:
        va, vb = a.get(k), b.get(k)
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            out[k] = {"recorded": va, "reproduced": vb, "abs_diff": abs(float(vb) - float(va))}
        elif va != vb:
            out[k] = {"recorded": va, "reproduced": vb, "abs_diff": None}
    return out


def reproduce_factor(
    store: Any,
    research_id: str,
    factor_id: str,
    *,
    run_id: str | None = None,
    version: str | None = None,
    backend: str = "auto",
    limits: dict[str, Any] | None = None,
    record_reproduction: bool = True,
    save_recomputed_to: Path | str | None = None,
) -> dict[str, Any]:
    # locate run across versions
    all_versions = list_versions(store, research_id, factor_id)
    if not all_versions:
        raise FactorAssetError(f"factor {factor_id!r} has no registered versions", code="E_FACTOR_NOT_REGISTERED")
    candidates = [r for r in all_versions if (not version or r.get("factor_version") == version)]
    run_entry = None
    rec = None
    for r in reversed(candidates):
        runs = read_runs(store, research_id, factor_id, str(r["factor_version"]))
        if run_id:
            match = [x for x in runs if x.get("run_id") == run_id or x.get("experiment_id") == run_id]
            if match:
                run_entry, rec = match[-1], r
                break
        elif runs:
            run_entry, rec = runs[-1], r
            break
    if rec is None or run_entry is None:
        raise FactorAssetError(
            f"no recorded run found for factor {factor_id!r}" + (f" run_id={run_id!r}" if run_id else "")
            + "; run the factor first with `quantlab factor run ...`",
            code="E_FACTOR_RUN_NOT_FOUND",
        )
    ver = str(rec["factor_version"])
    if rec.get("code_hash") != run_entry.get("factor_code_hash"):
        raise FactorAssetError(
            "verification failure: recorded run code_hash does not match registered snapshot hash",
            code="E_FACTOR_CONTENT_MISMATCH",
        )
    start_d = dt.date.fromisoformat(str(run_entry["start"])[:10])
    end_d = dt.date.fromisoformat(str(run_entry["end"])[:10])
    lookback = int(rec.get("lookback") or 1)
    warm = effective_warmup(None, int(run_entry.get("warmup_days") or 400), lookback)
    loaded = load_panel(store, start=start_d, end=end_d, warmup_days=warm)
    t0 = time.perf_counter()
    warnings: list[str] = []
    if loaded.data_version != run_entry.get("data_version"):
        warnings.append(
            f"reproduction data_version {loaded.data_version!r} differs from recorded {run_entry.get('data_version')!r}"
        )
    params = dict(run_entry.get("parameters") or rec.get("parameters") or {})
    execution_rec = None
    if rec.get("definition_type") == "expression":
        ast_obj = normalize_expression(parse_expression(str(rec.get("expression") or "")))
        dense_full = evaluate_dense(ast_obj, loaded.panel, eligibility=loaded.eligibility)
        meta = {
            "expression": run_entry.get("result_path") and rec.get("expression"),
            "base_expression": rec.get("expression"),
            "neutralization": [],
            "expression_hash": rec.get("code_hash"),
            "dependencies": expression_deps(ast_obj),
        }
        re_result = evaluate_dense_on_panel(
            store, loaded.panel, dense_full, meta, factor_id=factor_id,
            start_d=start_d, end_d=end_d, horizon=int(run_entry.get("horizon") or 5),
            decay_horizons=run_entry.get("decay_horizons"), quantiles=int(run_entry.get("quantiles") or 5),
            frequency=str(run_entry.get("frequency") or "weekly"),
            top_n=int(run_entry.get("top_n") or 30), direction=str(run_entry.get("direction") or "ascending"),
            min_names=int(run_entry.get("min_names") or 30), mask=loaded.eligibility,
            universe=loaded.universe, t0=t0,
        )
        rec_values_calendar = [loaded.panel.calendar[i] for i in range(min(len(loaded.panel.calendar), dense_full.shape[0]))]
        rec_values_symbols = list(loaded.panel.symbols)
    else:
        solver = _PythonSolver(store, rec, loaded, backend=backend, limits=limits, parameters=params)
        execution_rec, values = solver.compute_full(start_d, end_d)
        if execution_rec.get("status") != "SUCCEEDED" or values is None:
            status = execution_rec.get("status")
            raise ExecutionError(
                f"reproduction execution {status}: {execution_rec.get('error') or execution_rec.get('reason')}",
                code=(
                    "E_APPROVAL_REQUIRED" if status == "APPROVAL_REQUIRED"
                    else "E_BACKEND_UNAVAILABLE" if status == "UNAVAILABLE"
                    else "E_FACTOR_EXECUTION_FAILED"
                ),
                detail={"execution": _compact_run(execution_rec), "next_actions": (
                    [_approve_action(research_id, factor_id, ver)] if status == "APPROVAL_REQUIRED" else []
                )},
            )
        dense_full = _dense_from_slice_rows(values, solver.slice_n_days, loaded.panel.n_syms, loaded.panel.n_days)
        rec_values_calendar = list(solver.slice.calendar)
        rec_values_symbols = list(solver.slice.symbols)
        meta = {
            "expression": f"custom_python_factor({factor_id}@{ver})",
            "base_expression": f"custom_python_factor({factor_id}@{ver})",
            "neutralization": [],
            "expression_hash": str(rec.get("content_hash") or "")[:16],
            "dependencies": {"fields": list(rec.get("required_fields") or []), "functions": [], "existing_factors": [], "feature_refs": [], "max_daily_lookback": lookback, "cross_section": None},
        }
        re_result = evaluate_dense_on_panel(
            store, loaded.panel, dense_full, meta, factor_id=factor_id,
            start_d=start_d, end_d=end_d, horizon=int(run_entry.get("horizon") or 5),
            decay_horizons=run_entry.get("decay_horizons"), quantiles=int(run_entry.get("quantiles") or 5),
            frequency=str(run_entry.get("frequency") or "weekly"),
            top_n=int(run_entry.get("top_n") or 30), direction=str(run_entry.get("direction") or "ascending"),
            min_names=int(run_entry.get("min_names") or 30), mask=loaded.eligibility,
            universe=loaded.universe, t0=t0,
        )
    primary = re_result.get("primary_ic") or {}
    rank_ic = primary.get("rank_ic") or {} if isinstance(primary, dict) else {}
    repro_metrics = {
        "mean_rank_ic": rank_ic.get("mean_rank_ic"), "hac_t": rank_ic.get("hac_t"),
        "icir_weekly": rank_ic.get("icir_weekly"), "n_dates": rank_ic.get("n_dates"),
        "coverage_ratio": (re_result.get("coverage") or {}).get("coverage_ratio"),
        "mean_one_way_turnover": (re_result.get("turnover") or {}).get("mean_one_way_turnover"),
    }
    metric_diffs = _metric_diff(run_entry.get("metrics") or {}, repro_metrics)
    if any(v.get("abs_diff") is None for v in metric_diffs.values()):
        metrics_max_diff = float("inf")
    else:
        metrics_max_diff = max([v.get("abs_diff") or 0.0 for v in metric_diffs.values()], default=0.0)
    values_info = run_entry.get("values_info")
    value_cmp: dict[str, Any] | None = None
    classification = None
    expected_ws_row = int(window_start_from_panel(loaded, 0, start_d))
    values_path_obj = Path(str(values_info.get("values_path"))) if values_info else None
    meta_path_obj = Path(str(values_info.get("values_meta_path"))) if values_info else None
    if (
        values_info
        and values_path_obj is not None and meta_path_obj is not None
        and values_path_obj.is_file() and meta_path_obj.is_file()
    ):
        # Verify the saved values manifest BEFORE parsing the parquet: the parquet sha must
        # match meta.values_sha256, the saved window_start_row must match the lineage-derived
        # window, and identity fields must match the registered version.  A manifest mismatch
        # or corrupt/truncated parquet can never be classified IDENTICAL: it yields a
        # structured DIFFERENT (or MISSING_ARTIFACT for unreadable meta) without an uncaught
        # parser exception.
        manifest_issues: list[dict[str, Any]] = []
        saved_pq_actual_sha: str | None = None
        try:
            saved_pq_actual_sha = hashlib.sha256(values_path_obj.read_bytes()).hexdigest()
        except OSError as exc:
            manifest_issues.append({
                "issue": "saved_values_parquet_unreadable",
                "error": f"{type(exc).__name__}: {exc}",
            })
        saved_meta: dict[str, Any] | None = None
        meta_load_error: str | None = None
        try:
            loaded_meta = json.loads(meta_path_obj.read_text(encoding="utf-8"))
            if not isinstance(loaded_meta, dict):
                raise ValueError("values meta is not a JSON object")
            saved_meta = loaded_meta
        except Exception as exc:  # noqa: BLE001
            meta_load_error = f"{type(exc).__name__}: {exc}"
            manifest_issues.append({"issue": "saved_values_meta_unreadable", "error": meta_load_error})
        if saved_meta is None:
            classification = "MISSING_ARTIFACT"
            value_cmp = {
                "n_compared": None,
                "exact_match": False,
                "numerically_equivalent": False,
                "max_abs_diff": None,
                "n_mismatch_exact": None,
                "n_mismatch_tolerance": None,
                "samples": [],
                "tolerance": {"atol": 1e-8, "rtol": 1e-7},
                "saved_values_path": str(values_path_obj),
                "saved_values_sha256_actual": saved_pq_actual_sha,
                "recorded_values_sha256": None,
                "saved_window_start_row": None,
                "expected_window_start_row": expected_ws_row,
                "manifest_issues": manifest_issues,
                "manifest_valid": False,
                "saved_values_parquet_parsed": False,
                "parse_skipped_reason": "saved_values_meta_unreadable",
                "parse_error": None,
            }
            warnings.append(
                f"saved factor values metadata is unreadable/corrupt ({meta_load_error}); reproduction classified MISSING_ARTIFACT"
            )
        else:
            recorded_values_sha = saved_meta.get("values_sha256")
            if recorded_values_sha and saved_pq_actual_sha is not None and recorded_values_sha != saved_pq_actual_sha:
                manifest_issues.append({
                    "issue": "saved_values_sha256_mismatch",
                    "recorded_values_sha256": recorded_values_sha,
                    "actual_values_sha256": saved_pq_actual_sha,
                })
            saved_ws_row = int(saved_meta.get("window_start_row") or 0)
            if saved_ws_row != expected_ws_row:
                manifest_issues.append({
                    "issue": "window_start_row_mismatch",
                    "saved_window_start_row": saved_ws_row,
                    "expected_window_start_row": expected_ws_row,
                })
            for field_name, expected_val in (
                ("factor_id", factor_id),
                ("factor_version", ver),
                ("code_hash", rec.get("code_hash")),
                ("content_hash", rec.get("content_hash")),
            ):
                if saved_meta.get(field_name) not in (None, expected_val):
                    manifest_issues.append({
                        "issue": "saved_meta_identity_mismatch",
                        "field": field_name,
                        "saved": saved_meta.get(field_name),
                        "expected": expected_val,
                    })
            saved_dense: np.ndarray | None = None
            parse_error: str | None = None
            parse_skipped_reason: str | None = None
            sha_mismatch = any(i.get("issue") == "saved_values_sha256_mismatch" for i in manifest_issues)
            parquet_unreadable = any(i.get("issue") == "saved_values_parquet_unreadable" for i in manifest_issues)
            if sha_mismatch or parquet_unreadable:
                parse_skipped_reason = (
                    "saved_values_sha256_mismatch" if sha_mismatch else "saved_values_parquet_unreadable"
                )
            else:
                try:
                    saved_dense, _ = _load_values_dense(values_path_obj, meta_path_obj)
                except Exception as exc:  # noqa: BLE001
                    parse_error = f"{type(exc).__name__}: {exc}"
                    manifest_issues.append({"issue": "saved_values_parquet_unreadable", "error": parse_error})
            if saved_dense is None:
                classification = "DIFFERENT"
                value_cmp = {
                    "n_compared": None,
                    "exact_match": False,
                    "numerically_equivalent": False,
                    "max_abs_diff": None,
                    "n_mismatch_exact": None,
                    "n_mismatch_tolerance": None,
                    "samples": [],
                    "tolerance": {"atol": 1e-8, "rtol": 1e-7},
                    "saved_values_path": str(values_path_obj),
                    "saved_values_sha256_actual": saved_pq_actual_sha,
                    "recorded_values_sha256": recorded_values_sha,
                    "saved_window_start_row": saved_ws_row,
                    "expected_window_start_row": expected_ws_row,
                    "manifest_issues": manifest_issues,
                    "manifest_valid": False,
                    "saved_values_parquet_parsed": False,
                    "parse_skipped_reason": parse_skipped_reason,
                    "parse_error": parse_error,
                }
                warnings.append(
                    "saved factor values parquet could not be verified/parsed ("
                    + "; ".join(str(m.get("issue")) for m in manifest_issues)
                    + "); reproduction classified DIFFERENT, not IDENTICAL"
                )
            else:
                # align recomputed dense to saved grid
                new_dense = np.full_like(saved_dense, np.nan)
                cal_index = {d: i for i, d in enumerate(rec_values_calendar)}
                sym_index = {s: j for j, s in enumerate(rec_values_symbols)}
                saved_cal = [dt.date.fromisoformat(d) for d in saved_meta["calendar"]]
                saved_syms = list(saved_meta["symbols"])
                for r, d in enumerate(saved_cal):
                    rr = cal_index.get(d)
                    if rr is None:
                        continue
                    for c, s in enumerate(saved_syms):
                        cc = sym_index.get(s)
                        if cc is not None:
                            new_dense[r, c] = dense_full[rr, cc]
                from quantlab.lab.factor_validation import compare_arrays

                ws_row = saved_ws_row
                saved_cmp = saved_dense[ws_row:]
                new_cmp = new_dense[ws_row:]
                cal_cmp = saved_cal[ws_row:]
                exact = compare_arrays(
                    saved_cmp, new_cmp, calendar=cal_cmp, symbols=saved_syms, atol=0.0, rtol=0.0,
                )
                close = compare_arrays(
                    saved_cmp, new_cmp, calendar=cal_cmp, symbols=saved_syms, atol=1e-8, rtol=1e-7,
                )
                value_cmp = {
                    "n_compared": exact.get("n_compared"),
                    "exact_match": bool(exact.get("passed")),
                    "numerically_equivalent": bool(close.get("passed")),
                    "max_abs_diff": exact.get("max_abs_diff"),
                    "n_mismatch_exact": exact.get("n_mismatch"),
                    "n_mismatch_tolerance": close.get("n_mismatch"),
                    "samples": (close.get("samples") or [])[:5],
                    "tolerance": {"atol": 1e-8, "rtol": 1e-7},
                    "saved_values_path": values_info["values_path"],
                    "saved_values_sha256_actual": saved_pq_actual_sha,
                    "recorded_values_sha256": recorded_values_sha,
                    "saved_window_start_row": saved_ws_row,
                    "expected_window_start_row": expected_ws_row,
                    "manifest_issues": manifest_issues,
                    "manifest_valid": not manifest_issues,
                    "saved_values_parquet_parsed": True,
                    "parse_skipped_reason": None,
                    "parse_error": None,
                }
                if manifest_issues:
                    classification = "DIFFERENT"
                    warnings.append(
                        "saved values manifest verification failed ("
                        + "; ".join(str(m.get("issue")) for m in manifest_issues)
                        + "); reproduction classified DIFFERENT, not IDENTICAL"
                    )
                elif exact.get("passed") and metrics_max_diff <= 1e-12:
                    classification = "IDENTICAL"
                elif close.get("passed") and metrics_max_diff <= 1e-7:
                    classification = "NUMERICALLY_EQUIVALENT"
                else:
                    classification = "DIFFERENT"
                if save_recomputed_to is not None and classification in ("IDENTICAL", "NUMERICALLY_EQUIVALENT"):
                    out_dir = Path(save_recomputed_to)
                    out_dir.mkdir(parents=True, exist_ok=True)
                    recomputed = _write_values_parquet(
                        store, research_id, factor_id, ver, str(run_entry.get("run_id")), new_dense,
                        saved_cal, saved_syms,
                        window_start_row=ws_row,
                        code_hash=str(rec.get("code_hash")),
                        data_version=loaded.data_version,
                        metadata_hash=rec.get("metadata_hash"),
                        content_hash=rec.get("content_hash"),
                        definition_type=rec.get("definition_type"),
                        source_type=rec.get("source_type"),
                        parameters=params,
                        as_of=str(saved_meta.get("as_of") or saved_cal[-1].isoformat()),
                        period_start=(saved_meta.get("period") or {}).get("start"),
                        period_end=(saved_meta.get("period") or {}).get("end"),
                        out_dir=out_dir,
                        extra_meta={
                            "recomputed_at": now_iso(),
                            "reproduced_from_run": run_entry.get("run_id"),
                            "reproduction_classification": classification,
                            "original_values_sha256": saved_meta.get("values_sha256"),
                        },
                    )
                    meta_path = Path(recomputed["values_meta_path"])
                    recomputed_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    recomputed_meta["run_id"] = saved_meta.get("run_id", run_entry.get("run_id"))
                    _json_write(meta_path, recomputed_meta)
                    recomputed["values_meta_sha256"] = hashlib.sha256(meta_path.read_bytes()).hexdigest()
                    value_cmp["recomputed_values"] = {
                        "values_path": recomputed["values_path"],
                        "values_meta_path": str(meta_path),
                        "values_sha256": recomputed["values_sha256"],
                        "values_meta_sha256": recomputed["values_meta_sha256"],
                        "classification": classification,
                    }
    else:
        classification = "MISSING_ARTIFACT"
        warnings.append("saved factor values artifact missing; reproduction classified MISSING_ARTIFACT (metrics recomputed)")
    result = {
        "research_id": research_id,
        "factor_id": factor_id,
        "factor_version": ver,
        "definition_type": rec.get("definition_type"),
        "run_id": run_entry.get("run_id"),
        "experiment_id": run_entry.get("experiment_id"),
        "classification": classification,
        "identical": classification == "IDENTICAL",
        "recomputation_performed": True,
        "verification_level": "factor_recomputation",
        "data_version_recorded": run_entry.get("data_version"),
        "data_version_reproduced": loaded.data_version,
        "code_hash": rec.get("code_hash"),
        "parameters": params,
        "recorded_metrics": run_entry.get("metrics"),
        "reproduced_metrics": repro_metrics,
        "metric_diffs": metric_diffs,
        "metrics_max_abs_diff": None if metrics_max_diff == float("inf") else metrics_max_diff,
        "values_comparison": value_cmp,
        "execution": _compact_run(execution_rec) if execution_rec else None,
        "warnings": warnings + [
            "Reproduction verifies deterministic recomputation on current data version; it does not validate alpha.",
        ],
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }
    if record_reproduction:
        reproductions = read_reproductions(store, research_id, factor_id, ver)
        reproductions.append(
            {
                "reproduced_at": now_iso(),
                "run_id": run_entry.get("run_id"),
                "classification": classification,
                "identical": result["identical"],
                "metrics_max_abs_diff": metrics_max_diff,
                "data_version_recorded": run_entry.get("data_version"),
                "data_version_reproduced": loaded.data_version,
                "code_hash": rec.get("code_hash"),
                "execution_id": (execution_rec or {}).get("execution_id") if execution_rec else None,
            }
        )
        rp = write_version_file(store, research_id, factor_id, ver, "reproductions.json", reproductions)
        result["reproduction_artifact"] = str(rp)
    else:
        result["reproduction_artifact"] = None
        result["reproduction_recorded"] = False
    result["next_actions"] = [f"uv run quantlab factor inspect --research-id {research_id} --factor-id {factor_id} --json"]
    return result


def read_runs(store: Any, research_id: str, factor_id: str, version: str) -> list[dict[str, Any]]:
    p = version_dir(store, research_id, factor_id, version) / "runs.json"
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def read_reproductions(store: Any, research_id: str, factor_id: str, version: str) -> list[dict[str, Any]]:
    p = version_dir(store, research_id, factor_id, version) / "reproductions.json"
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


__all__ = [
    "create_workspace",
    "factor_diff",
    "init_factor",
    "inspect_workspace",
    "read_runs",
    "register",
    "reproduce_factor",
    "run_custom_factor",
    "run_factor_test",
    "validate_factor",
    "versions",
]
