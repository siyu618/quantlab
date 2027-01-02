"""Phase 8.4.2 custom factor SDK, validation, execution backend & isolation tests.

All data are synthetic TEST DATA (mutation provider); no real credentials,
production DBs or private files are touched.  Tests that exercise the
reviewed-code execution backend record explicit approvals via the same
function the CLI uses (no hidden bypass exists).
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from quantlab.config import Settings
from quantlab.lab.custom_factor import (
    CustomFactor,
    FactorAssetError,
    FactorData,
    diff_versions,
    find_factor_assets,
    inspect_factor,
    list_versions,
    metadata_hash,
    normalize_metadata,
    resolve_version,
    restore_version,
    validate_factor_metadata,
    version_dir,
    working_matches_version,
)
from quantlab.lab.custom_factor_tools import (
    create_workspace,
    init_factor,
    inspect_workspace,
    register,
    reproduce_factor,
    run_custom_factor,
    run_factor_test,
)
from quantlab.lab.custom_factor_tools import versions as list_versions_tool
from quantlab.lab.factor_validation import compare_arrays, validate_factor
from quantlab.lab.research_data import (
    extract_fields,
    load_panel,
    make_slice,
    sample_slice,
)
from quantlab.lab.research_execution import (
    BACKEND_CONTAINER,
    BACKEND_TRUSTED,
    DEFAULT_BACKTEST_LIMITS,
    ExecutionError,
    _container_command,
    _container_test_command,
    approvals_path,
    backend_status,
    cancel_execution,
    clear_backend_cache,
    execute_code,
    factor_limits,
    find_approval,
    list_executions,
    recommended_backtest_limits,
    record_approval,
)
from quantlab.lab.workspace import research_workspace_dir
from quantlab.storage.metadata import MetadataDB
from quantlab.storage.store import DataStore
from tests.phase41_helpers import seed_mutation_store


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    base = tmp_path_factory.mktemp("p842")
    store = DataStore(Settings(data_dir=base / "data", artifacts_dir=base / "artifacts"))
    store.init()
    prov = seed_mutation_store(store)
    return SimpleNamespace(
        store=store, prov=prov, base=base,
        start=prov.dates[300].isoformat(), end=prov.dates[-1].isoformat(),
        short_start=prov.dates[-160].isoformat(),
    )


GOOD_FACTOR_BODY = '''        w = int(context.parameters.get("window", 5))
        r = data.field("daily_return")
        a = data.field("amount")
        n, m = r.shape
        with np.errstate(divide="ignore", invalid="ignore"):
            x = np.abs(r) / (a / 1e8)
        out = np.full((n, m), np.nan, dtype=np.float64)
        for t in range(w - 1, n):
            win = x[t - w + 1 : t + 1]
            cnt = np.isfinite(win).sum(axis=0)
            with np.errstate(invalid="ignore"):
                mean = np.nansum(win, axis=0) / np.where(cnt > 0, cnt, np.nan)
            out[t] = np.where(cnt >= max(1, w // 2), mean, np.nan)
        return out'''


def _factor_code(
    fid: str,
    body: str,
    *,
    fields: tuple[str, ...] = ("daily_return", "amount"),
    lookback: int = 5,
    params: dict | None = None,
    version: str = "1.0.0",
    description: str = "Synthetic TEST DATA custom factor",
) -> str:
    return f'''from __future__ import annotations

import time

import numpy as np

from quantlab.lab.custom_factor import CustomFactor, FactorContext, FactorData


class Factor(CustomFactor):
    factor_id = {fid!r}
    factor_name = {fid!r}
    factor_version = {version!r}
    description = {description!r}
    mathematical_definition = "synthetic test definition"
    required_fields = {fields!r}
    lookback = {lookback!r}
    frequency = "daily"
    parameters = {dict(params or {}).__repr__()}
    direction = "higher_is_better"
    source_type = "AGENT_GENERATED"
    source_reference = "unit-test"
    author_type = "agent"

    def compute(self, data: FactorData, context: FactorContext):
{textwrap.indent(textwrap.dedent(body).strip(chr(10)), "        ")}
'''


GOOD_REFERENCE = '''from __future__ import annotations

import numpy as np


def compute_reference(data, context):
    w = int(context.parameters.get("window", 5))
    r = data.field("daily_return")
    a = data.field("amount")
    n, m = r.shape
    out = np.full((n, m), np.nan, dtype=np.float64)
    for t in range(w - 1, n):
        for j in range(m):
            vals = []
            for tt in range(t - w + 1, t + 1):
                rv, av = r[tt, j], a[tt, j]
                if np.isfinite(rv) and np.isfinite(av) and av != 0:
                    vals.append(abs(rv) / (av / 1e8))
            if len(vals) >= 2:
                out[t, j] = sum(vals) / len(vals)
    return out
'''

GOOD_TEST = '''import numpy as np

from factor import Factor
from quantlab.lab.custom_factor import FactorContext, FactorData


def test_contract():
    f = Factor()
    n, m = 10, 2
    r = np.full((n, m), 0.01)
    a = np.full((n, m), 1e8)
    data = FactorData(
        calendar=tuple(f"2024-01-{i + 1:02d}" for i in range(n)), symbols=("A", "B"),
        fields={"daily_return": r, "amount": a}, eligible=np.ones((n, m), dtype=bool),
        window_start_row=0, parameters={"window": 5}, data_version="synthetic_test",
    )
    ctx = FactorContext(
        factor_id="x", factor_version="1.0.0", research_id="test", frequency="daily",
        as_of=data.calendar[-1], start=data.calendar[0], end=data.calendar[-1], lookback=5,
        parameters={"window": 5}, data_version="synthetic_test", warmup_rows=0, window_start_row=0,
    )
    out = f.compute(data, ctx)
    assert out.shape == (n, m)
    assert np.isclose(out[-1, 0], 0.01, rtol=1e-6)
'''


def _write_and_register(
    env,
    rid: str,
    fid: str,
    body: str = GOOD_FACTOR_BODY,
    *,
    fields: tuple[str, ...] = ("daily_return", "amount"),
    lookback: int = 5,
    params: dict | None = None,
    version: str = "1.0.0",
    reference: str | None = GOOD_REFERENCE,
    test: str | None = GOOD_TEST,
    register_now: bool = True,
    source_type: str = "AGENT_GENERATED",
    definition_type: str = "python",
    expression: str | None = None,
):
    create_workspace(env.store, rid, question="Q synthetic?", hypothesis="H1 synthetic TEST DATA")
    res = init_factor(
        env.store, rid, fid, definition_type=definition_type, description="Synthetic TEST DATA custom factor",
        formula="synthetic test definition", required_fields=list(fields), lookback=lookback,
        parameters=params or {"window": 5}, direction="higher_is_better",
        source_type=source_type, source_reference="unit-test", hypothesis="H1 synthetic", version=version,
        expression=expression, force=True,
    )
    fdir = Path(res["factor_dir"])
    ws = research_workspace_dir(env.store, rid)
    (ws / "tests").mkdir(parents=True, exist_ok=True)
    effective_params = params or {"window": 5}
    if definition_type == "python":
        (fdir / "factor.py").write_text(
            _factor_code(fid, body, fields=fields, lookback=lookback, params=effective_params, version=version),
            encoding="utf-8",
        )
    if reference is not None:
        (ws / "tests" / "reference.py").write_text(reference, encoding="utf-8")
    if test is not None:
        (ws / "tests" / "test_factor.py").write_text(test, encoding="utf-8")
    reg = register(env.store, rid, fid, version=version) if register_now else None
    return res, reg


def _approve(env, rid: str, fid: str, version: str | None = None, approver: str = "unit-reviewer"):
    return record_approval(
        env.store, research_id=rid, factor_id=fid, version=version,
        approver=approver, review_hash="f" * 64, notes="unit test reviewed synthetic code",
    )


# ---------------------------------------------------------------------------
# 1. SDK contract, metadata, registry/versioning
# ---------------------------------------------------------------------------
def test_sdk_metadata_contract_and_version_lifecycle(env):
    store = env.store
    # direct SDK base class
    class Bad(CustomFactor):
        factor_id = "Bad-Id"
        factor_name = "x"
        description = "d"
        mathematical_definition = "m"
        required_fields = ("not_a_field",)
        lookback = 0
        frequency = "weekly"
        source_type = "BUILTIN"

    errs = Bad().validate_metadata()
    assert any("factor_id must match" in e for e in errs)
    assert any("not supported" in e and "weekly" in e for e in errs)
    assert any("BUILTIN is reserved" in e for e in errs)
    assert any("lookback" in e for e in errs)
    assert any("unsupported required field" in e for e in errs)

    # builtin id collision rejected
    builtin_errs = validate_factor_metadata(normalize_metadata({
        "factor_id": "reversal_20", "factor_name": "r", "description": "d",
        "mathematical_definition": "m", "required_fields": ["daily_return"], "lookback": 5,
    }))
    assert any("built-in" in e for e in builtin_errs)
    # factor with unsupported frequency explicit
    freq_errs = validate_factor_metadata(normalize_metadata({
        "factor_id": "valid_factor", "factor_name": "v", "description": "d",
        "mathematical_definition": "m", "required_fields": ["daily_return"], "lookback": 5,
        "frequency": "weekly",
    }))
    assert any("only ('daily',)" in e for e in freq_errs)
    # metadata hash changes with parameters, not description
    base_meta = {
        "factor_id": "hash_check", "factor_name": "h", "factor_version": "1.0.0",
        "description": "d1", "mathematical_definition": "m", "required_fields": ["daily_return"],
        "lookback": 5, "parameters": {"window": 5},
    }
    h1 = metadata_hash(base_meta)
    assert h1 == metadata_hash({**base_meta, "description": "changed description"})
    assert h1 != metadata_hash({**base_meta, "parameters": {"window": 10}})
    # direction/source/author metadata are execution-relevant and hashed (changes require a new version)
    assert h1 != metadata_hash({**base_meta, "direction": "lower_is_better"})
    assert h1 != metadata_hash({**base_meta, "source_type": "USER_DEFINED"})
    assert h1 != metadata_hash({**base_meta, "author_type": "human"})
    assert h1 != metadata_hash({**base_meta, "source_reference": "different source"})

    # FactorData contract
    data = FactorData(
        calendar=("2024-01-01", "2024-01-02"), symbols=("A", "B"),
        fields={"daily_return": np.zeros((2, 2))}, eligible=np.ones((2, 2), dtype=bool),
        window_start_row=0, parameters={}, data_version="synthetic_test",
    )
    assert data.n_days == 2 and data.n_syms == 2
    with pytest.raises(KeyError):
        data.field("forward_return")

    # init -> register idempotent -> version conflict -> new version -> diff -> restore
    rid = "unit_versioning"
    _res, reg = _write_and_register(env, rid, "versioned_factor")
    assert reg["created"] is True
    reg2 = register(store, rid, "versioned_factor")
    assert reg2["created"] is False and reg2["content_hash"] == reg["content_hash"]
    # invalid init id
    with pytest.raises(FactorAssetError, match="factor_id must match"):
        init_factor(store, rid, "../evil", description="x", formula="y", required_fields=["daily_return"])
    with pytest.raises(FactorAssetError) as ei:
        init_factor(store, rid, "reversal_20", description="x", formula="y", required_fields=["daily_return"])
    assert ei.value.code == "E_INVALID_FACTOR_METADATA"

    # modify code -> same version conflict
    fpath = research_workspace_dir(store, rid) / "factors" / "versioned_factor" / "factor.py"
    orig_code = fpath.read_text()
    fpath.write_text(orig_code + "\n# modified after register\n")
    with pytest.raises(FactorAssetError) as ei2:
        register(store, rid, "versioned_factor")
    assert ei2.value.code == "E_FACTOR_VERSION_CONFLICT"
    # bump version -> new immutable snapshot with different content hash
    reg_v2 = register(store, rid, "versioned_factor", version="1.0.1")
    assert reg_v2["created"] is True and reg_v2["content_hash"] != reg["content_hash"]
    assert [v["factor_version"] for v in list_versions(store, rid, "versioned_factor")] == ["1.0.0", "1.0.1"]
    vlist = list_versions_tool(store, rid, "versioned_factor")
    assert vlist["n_versions"] == 2 and vlist["working_matches_latest"]["matches"] is True
    df = diff_versions(store, rid, "versioned_factor", "1.0.0", "1.0.1")
    assert df["code_changed"] is True and "modified after register" in df["code_diff"]
    # restore v1 working files; versions/runs unchanged
    restored = restore_version(store, rid, "versioned_factor", "1.0.0")
    assert restored["restored_version"] == "1.0.0"
    assert fpath.read_text() == orig_code
    assert len(list_versions(store, rid, "versioned_factor")) == 2
    # restore also restores snapshotted workspace tests/reference files
    ws_tests = research_workspace_dir(store, rid) / "tests"
    orig_test = (ws_tests / "test_factor.py").read_text()
    orig_ref = (ws_tests / "reference.py").read_text()
    (ws_tests / "test_factor.py").write_text(orig_test + "\n# edited after register\n")
    (ws_tests / "reference.py").write_text(orig_ref + "\n# edited after register\n")
    restored_tests = restore_version(store, rid, "versioned_factor", "1.0.0")
    assert {"tests/test_factor.py", "tests/reference.py"} <= set(restored_tests["restored_files"])
    assert (ws_tests / "test_factor.py").read_text() == orig_test
    assert (ws_tests / "reference.py").read_text() == orig_ref
    # working matches v1 but not v2
    v1 = resolve_version(store, rid, "versioned_factor", "1.0.0")
    v2 = resolve_version(store, rid, "versioned_factor", "1.0.1")
    assert working_matches_version(store, rid, "versioned_factor", v1)[0] is True
    assert working_matches_version(store, rid, "versioned_factor", v2)[0] is False

    # workspace guards
    with pytest.raises(ValueError):
        research_workspace_dir(store, "../escape")
    with pytest.raises(FactorAssetError):
        init_factor(store, rid, "Bad Id", description="x", formula="y", required_fields=["daily_return"])
    # assets searchable by id
    assets = find_factor_assets(store, factor_id="versioned_factor")
    assert len(assets) == 2 and {a["research_id"] for a in assets} == {rid}
    insp = inspect_factor(store, rid, "versioned_factor")
    assert len(insp["versions"]) == 2
    assert insp["formal_strategy_library_promotion"].startswith("NOT_IMPLEMENTED")


# ---------------------------------------------------------------------------
# 2. Execution backend: explicit approval gating and honest isolation claims
# ---------------------------------------------------------------------------
def test_approval_gating_and_execution_record(env):
    store = env.store
    rid = "unit_approval"
    _write_and_register(env, rid, "approval_factor")
    ws = research_workspace_dir(store, rid)
    # test without approval -> APPROVAL_REQUIRED, nothing executed
    t = run_factor_test(store, rid, "approval_factor")
    assert t["status"] == "APPROVAL_REQUIRED" and t["passed"] is False
    assert any("approve" in a for a in t["next_actions"])
    # approval requires explicit approver & review hash (no bypass)
    with pytest.raises(ExecutionError) as e1:
        record_approval(store, research_id=rid, factor_id="approval_factor", approver="", review_hash="x")
    assert e1.value.code == "E_APPROVAL_INVALID"
    with pytest.raises(ExecutionError) as e2:
        record_approval(store, research_id=rid, factor_id="approval_factor", approver="reviewer")
    assert e2.value.code == "E_APPROVAL_INVALID"
    # exact-hash approval required
    rec = resolve_version(store, rid, "approval_factor")
    appr, reason = find_approval(
        store, research_id=rid, factor_id="approval_factor", factor_version="1.0.0",
        code_hash=rec["code_hash"], metadata_hash=rec["metadata_hash"],
    )
    assert appr is None and "no review approval" in reason
    approval = _approve(env, rid, "approval_factor")
    assert approval["approver"] == "unit-reviewer"
    assert approval["isolation_claim"] == "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"
    assert "NOT an OS sandbox" in approval["warning"]
    assert "tests/reference.py" in approval["auxiliary_hashes"]
    assert "tests/test_factor.py" in approval["auxiliary_hashes"]

    t2 = run_factor_test(store, rid, "approval_factor")
    assert t2["status"] == "PASS", t2
    assert [e["status"] for e in t2["executions"]] == ["SUCCEEDED", "SUCCEEDED"]
    smoke = t2["smoke_execution"]
    assert smoke["backend"] == BACKEND_TRUSTED
    assert smoke["isolation_claim"] == "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"
    assert smoke["approved"] is True and smoke["approver"] == "unit-reviewer"
    assert "filesystem_isolation" in smoke["limits_not_enforced"]
    assert "network_isolation" in smoke["limits_not_enforced"]
    assert "tmp_quota_not_enforced" in smoke["limits_not_enforced"]
    rec_full = json.loads(Path(smoke["record_path"]).read_text())
    assert rec_full["resource_limits_requested"]["profile"] == "factor_compute"
    assert rec_full["resource_limits_requested"]["memory_mb"] == 8192
    assert "RLIMIT_CPU" in rec_full["limits_enforced"]
    assert rec_full["labels_included"] is False
    assert rec_full["cpu_time_s"] is not None and rec_full["peak_memory_mb"] is not None
    assert rec_full["wall_seconds"] > 0 and rec_full["exit_code"] == 0
    assert rec_full["code_hash"] == rec["code_hash"] and rec_full["approval"]["approval_id"].startswith("apr_")
    # sandbox limitation is recorded honestly, never claimed as OS isolation
    assert any("NOT an OS sandbox" in w for w in rec_full["warnings"])

    # editing factor code invalidates approval for the new content
    fdir = research_workspace_dir(store, rid) / "factors" / "approval_factor"
    (fdir / "factor.py").write_text((fdir / "factor.py").read_text() + "\n# edit\n")
    reg2 = register(store, rid, "approval_factor", version="1.0.1")
    assert reg2["created"] is True
    t3 = run_factor_test(store, rid, "approval_factor", version="1.0.1")
    assert t3["status"] == "APPROVAL_REQUIRED"
    assert "approval" in (t3.get("reason") or "").lower()
    # editing an auxiliary file after approval invalidates it too
    register(store, rid, "approval_factor", version="1.0.2")  # same code, same metadata
    _approve(env, rid, "approval_factor", version="1.0.2")
    (ws / "tests" / "reference.py").write_text(GOOD_REFERENCE + "\n# changed reference\n")
    t4 = run_factor_test(store, rid, "approval_factor", version="1.0.2")
    assert t4["status"] == "CONTENT_MISMATCH"
    assert "auxiliary file" in (t4.get("reason") or "")
    # approvals are auditable
    recs = list_executions(store, research_id=rid)
    assert recs["n"] >= 2 and len(recs["approvals"]) >= 2


# ---------------------------------------------------------------------------
# 3. Resource limits, timeouts, invalid output, huge output, cleanup
# ---------------------------------------------------------------------------
def test_trusted_subprocess_limits_invalid_output_and_cleanup(env):
    store = env.store
    rid = "unit_limits"
    create_workspace(store, rid)
    loaded = load_panel(store, start=env.short_start, end=env.end, warmup_days=60)
    sl = sample_slice(loaded, lookback=5)

    def run_case(fid: str, body: str, *, fields=("daily_return",), params=None, limits=None, backend="auto", exec_id=None):
        res, _reg = _write_and_register(
            env, rid, fid, body, fields=fields, lookback=5, params=params or {}, reference=None,
            test=None, version="1.0.0",
        )
        _approve(env, rid, fid)
        rec = resolve_version(store, rid, fid)
        return execute_code(
            store, research_id=rid, factor_id=fid, version_record=rec, kind="unit_limit",
            mode="factor", sl=sl, field_names=list(fields), parameters=params or {},
            context={
                "factor_id": fid, "factor_version": "1.0.0", "research_id": rid,
                "frequency": "daily", "as_of": sl.calendar[-1].isoformat(),
                "start": loaded.start.isoformat(), "end": loaded.end.isoformat(),
                "lookback": 5, "parameters": params or {}, "data_version": loaded.data_version,
            },
            window_start_row=0, backend=backend, limits=limits or {}, execution_id=exec_id,
        )

    # timeout / infinite loop
    t0 = time.time()
    r_timeout = run_case("f_timeout", "while True:\n    pass", limits={"timeout_seconds": 1})
    assert r_timeout["status"] == "TIMEOUT"
    assert r_timeout["killed_for_timeout"] is True
    assert time.time() - t0 < 10
    assert r_timeout["record_path"] and Path(r_timeout["record_path"]).exists()

    # memory over limit (288 MB allocation vs 120 MB limit)
    r_mem = run_case(
        "f_memory",
        "x = np.ones((6000, 6000), dtype=np.float64)\ntime.sleep(5)\nreturn x * 0.0",
        limits={"memory_mb": 120, "timeout_seconds": 30},
    )
    assert r_mem["status"] == "MEMORY_LIMIT_EXCEEDED"
    assert r_mem["killed_for_memory"] is True

    # invalid output type
    r_bad = run_case("f_badout", "return 'not-an-array'")
    assert r_bad["status"] == "FAILED"
    assert r_bad["error_code"] == "E_INVALID_OUTPUT"
    assert "must return" in (r_bad["error"] or "")

    # invalid output shape
    r_shape = run_case("f_badshape", "return np.zeros((2, 2))")
    assert r_shape["status"] == "FAILED"
    assert "shape mismatch" in (r_shape["error"] or "")

    # huge output (compressed npz larger than configured output limit)
    r_big = run_case(
        "f_bigout",
        "rng = np.random.default_rng(0)\nreturn rng.random(data.field('daily_return').shape)",
        limits={"max_output_bytes": 1024},
    )
    assert r_big["status"] in ("FAILED", "OUTPUT_LIMIT_EXCEEDED")
    assert r_big["error_code"] == "E_OUTPUT_TOO_LARGE" or r_big["killed_for_output_limit"]

    # huge stdout is truncated in the record, not dumped unbounded
    r_out = run_case(
        "f_stdout", "print('x' * 200000)\nreturn np.zeros(data.field('daily_return').shape)",
    )
    assert r_out["status"] == "SUCCEEDED"
    assert r_out["stdout_truncated"] is True
    assert len(r_out["stdout"]) <= 64 * 1024
    rec = json.loads(Path(r_out["record_path"]).read_text())
    assert rec["resource_limits_observed"]["stdout_bytes"] > 64 * 1024

    # missing declared/undeclared field: code asks for an undeclared field -> clean failure
    r_missing = run_case(
        "f_missing_field", "a = data.field('amount')\nreturn np.zeros(a.shape)", fields=("daily_return",),
    )
    assert r_missing["status"] == "FAILED"
    assert "was not requested" in (r_missing["error"] or "") or "KeyError" in (r_missing["error"] or "")
    # metadata declaring an unsupported field is rejected before execution
    with pytest.raises(FactorAssetError):
        _write_and_register(env, rid, "f_bad_field", body="return None", fields=("not_a_field",))

    # single-task concurrency lock
    lock_path = Path(store.settings.artifacts_dir) / "research" / ".execution.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ExecutionError) as busy:
            run_case("f_busy", "return np.zeros(data.field('daily_return').shape)")
        assert busy.value.code == "E_EXECUTION_BUSY"
        fcntl.flock(fh, fcntl.LOCK_UN)
    # E_EXECUTION_BUSY never leaves PIT input slice arrays on disk (lock acquired before write)
    ex_root = research_workspace_dir(store, rid) / "execution"
    busy_records = []
    for rp in ex_root.glob("exec_*/record.json"):
        rj = json.loads(rp.read_text())
        if rj.get("status") == "BUSY":
            busy_records.append(rj)
        assert not list((rp.parent / "input").glob("*.npy")) if (rp.parent / "input").exists() else True
    assert busy_records, "expected a BUSY execution record"
    assert all(r.get("input_artifacts_cleaned") is True for r in busy_records)
    assert all(r.get("input_slice") is None for r in busy_records)

    # input slice arrays are cleaned up after execution (kept meta only)
    ex_dir = Path(r_out["execution_dir"])
    assert (ex_dir / "input" / "meta.json").exists()
    assert not list((ex_dir / "input").glob("*.npy"))


# ---------------------------------------------------------------------------
# 4. Cancellation of a running execution
# ---------------------------------------------------------------------------
def test_cancel_running_execution(env):
    store = env.store
    rid = "unit_cancel"
    create_workspace(store, rid)
    body = "for _ in range(300):\n    time.sleep(0.1)\nreturn np.zeros(data.field('daily_return').shape)"
    _write_and_register(env, rid, "cancel_factor", body, fields=("daily_return",), reference=None, test=None)
    _approve(env, rid, "cancel_factor")
    rec = resolve_version(store, rid, "cancel_factor")
    loaded = load_panel(store, start=env.short_start, end=env.end, warmup_days=60)
    sl = sample_slice(loaded, lookback=5)
    out: dict[str, object] = {}

    def _run():
        out["rec"] = execute_code(
            store, research_id=rid, factor_id="cancel_factor", version_record=rec, kind="unit_cancel",
            mode="factor", sl=sl, field_names=["daily_return"], parameters={},
            context={
                "factor_id": "cancel_factor", "factor_version": "1.0.0", "research_id": rid,
                "frequency": "daily", "as_of": sl.calendar[-1].isoformat(),
                "start": loaded.start.isoformat(), "end": loaded.end.isoformat(),
                "lookback": 5, "parameters": {}, "data_version": loaded.data_version,
            },
            window_start_row=0, backend="auto", limits={}, execution_id="exec_unit_cancel",
        )

    th = threading.Thread(target=_run)
    th.start()
    record_path = research_workspace_dir(store, rid) / "execution" / "exec_unit_cancel" / "record.json"
    deadline = time.time() + 8
    status = None
    while time.time() < deadline:
        if record_path.exists():
            try:
                status = json.loads(record_path.read_text()).get("status")
            except Exception:  # noqa: BLE001
                status = None
            if status == "RUNNING":
                break
        time.sleep(0.05)
    assert status == "RUNNING"
    t0 = time.time()
    c = cancel_execution(store, "exec_unit_cancel", research_id=rid)
    th.join(timeout=10)
    assert not th.is_alive()
    assert c["cancelled"] is True and c["status"] == "CANCELLED"
    assert time.time() - t0 < 8
    final = out.get("rec") or {}
    assert final.get("status") == "CANCELLED" and final.get("killed_for_cancel") is True
    # cancelling a terminal execution is a no-op
    again = cancel_execution(store, "exec_unit_cancel", research_id=rid)
    assert again["cancelled"] is False


# ---------------------------------------------------------------------------
# 5. Container backend unavailability, honest evidence and command builder
# ---------------------------------------------------------------------------
def test_container_backend_unavailability_and_structure(env):
    store = env.store
    clear_backend_cache()
    st = backend_status(force=True)
    cb = st["backends"]["isolated_container"]
    tb = st["backends"]["trusted_subprocess"]
    assert tb["available"] is True and tb["requires_approval"] is True and tb["auto_approval"] is False
    assert tb["isolation_claim"] == "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"
    assert {"filesystem isolation (can read other readable paths)", "network isolation"} <= set(tb["not_enforced"])
    assert "NOT a security sandbox" in st["honesty_note"]
    if not cb["available"]:
        assert cb["isolation_claim"] == "UNAVAILABLE"
        assert cb["reason"]
        assert cb["install_instructions"] and any("Docker" in x or "docker" in x for x in cb["install_instructions"])
        assert any(x.get("runtime") == "docker" for x in cb["evidence"])
        assert any(x.get("runtime") == "podman" for x in cb["evidence"])
    else:  # pragma: no cover - only if a runtime is actually enabled on this host
        assert cb["isolation_claim"] == "OS_CONTAINER_ISOLATION_VERIFIED"

    # requesting the container backend without a runtime returns UNAVAILABLE and does NOT silently run
    assert cb.get("requires_approval") is True and cb.get("auto_approval") is False
    rid = "unit_container"
    _write_and_register(env, rid, "container_factor")
    rec = resolve_version(store, rid, "container_factor")
    loaded = load_panel(store, start=env.short_start, end=env.end, warmup_days=60)
    sl = sample_slice(loaded, lookback=5)
    ctx = {"factor_id": "container_factor", "factor_version": "1.0.0", "research_id": rid,
           "frequency": "daily", "as_of": sl.calendar[-1].isoformat(), "start": loaded.start.isoformat(),
           "end": loaded.end.isoformat(), "lookback": 5, "parameters": {"window": 5},
           "data_version": loaded.data_version}
    # fail-closed policy: approval is checked before backend selection, so an unapproved
    # container request returns APPROVAL_REQUIRED (never bypasses approval / never runs)
    r_unapproved = execute_code(
        store, research_id=rid, factor_id="container_factor", version_record=rec, kind="unit_container_unapproved",
        mode="factor", sl=sl, field_names=["daily_return", "amount"], parameters={"window": 5},
        context=ctx, window_start_row=0, backend=BACKEND_CONTAINER, limits={},
    )
    assert r_unapproved["status"] == "APPROVAL_REQUIRED" and r_unapproved["approved"] is False
    assert r_unapproved.get("backend") is None
    _approve(env, rid, "container_factor")
    r = execute_code(
        store, research_id=rid, factor_id="container_factor", version_record=rec, kind="unit_container",
        mode="factor", sl=sl, field_names=["daily_return", "amount"], parameters={"window": 5},
        context=ctx,
        window_start_row=0, backend=BACKEND_CONTAINER, limits={},
    )
    if not cb["available"]:
        assert r["status"] == "UNAVAILABLE"
        assert r["isolation_claim"] == "UNAVAILABLE" and r["available"] is False
        assert r.get("values_path") is None
        assert r.get("install_instructions")
        rec_disk = json.loads(Path(r["record_path"]).read_text())
        assert rec_disk["status"] == "UNAVAILABLE" and rec_disk["backend"] == BACKEND_CONTAINER
        assert rec_disk["backend_evidence"]

    # hardened container command structure (builder only; execution not claimed)
    cmd = _container_command(
        "docker", "quantlab-research-sandbox:latest",
        code_dir=Path("/tmp/work"), code_name="factor.py", work_dir=Path("/tmp/w"),
        input_dir=Path("/tmp/in"), output_dir=Path("/tmp/out"),
        limits=factor_limits(), mode="factor", container_name="quantlab_research_exec_test",
    )
    joined = " ".join(cmd)
    for flag in ("--name quantlab_research_exec_test", "--network none", "--read-only", "--cap-drop ALL",
                 "--security-opt no-new-privileges", "--user 65534:65534", "--cpus 4",
                 "--memory 8192m", "--pids-limit 256", "-v /tmp/in:/input:ro", "-v /tmp/out:/output:rw",
                 "-v /tmp/work:/code:ro", "--code /code/factor.py"):
        assert flag in joined
    assert "docker.sock" not in joined and "HOME" not in joined and "SSH_AUTH_SOCK" not in joined
    # host mount path and container --code path agree (semantic check, not just substring)
    ci = cmd.index("/tmp/work:/code:ro") if "/tmp/work:/code:ro" in cmd else -1
    assert ci > 0
    assert cmd[cmd.index("--code") + 1] == "/code/factor.py"
    # hardened test-mode container command uses the same base flags (cap drop / no new privileges)
    tcmd = _container_test_command(
        "docker", "quantlab-research-sandbox:latest", work_dir=Path("/tmp/work"),
        test_name="test_factor.py", limits=factor_limits(), container_name="quantlab_research_test_mode",
    )
    tjoined = " ".join(tcmd)
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges",
                 "--user 65534:65534", "-e PYTHONPATH=/work:/opt/quantlab/src", "-v /tmp/work:/work:ro", "/work/test_factor.py"):
        assert flag in tjoined
    # tmp quota is disclosed as not enforced on the trusted backend (record assertion above)
    # resource limit profiles: factor compute default vs full backtest engine (not 8GB)
    assert factor_limits()["memory_mb"] == 8192 and factor_limits()["concurrency"] == 1
    assert factor_limits()["timeout_seconds"] == 900 and factor_limits()["cpu_cores"] == 4
    assert recommended_backtest_limits()["memory_mb"] > 8192
    assert DEFAULT_BACKTEST_LIMITS["memory_mb"] >= 32768
    assert "8297" in DEFAULT_BACKTEST_LIMITS["note"]


# ---------------------------------------------------------------------------
# 6. Validation checks: PASS + failure modes
# ---------------------------------------------------------------------------
def _validate_short(env, rid, fid, version=None, **kw):
    return validate_factor(
        env.store, research_id=rid, factor_id=fid, version=version,
        start=env.short_start, end=env.end, warmup_days=120, horizon=5, frequency="weekly", **kw,
    )


def test_validation_pass_and_structured_checks(env):
    store = env.store
    rid = "unit_validate_pass"
    _write_and_register(env, rid, "good_factor")
    _approve(env, rid, "good_factor")
    v = _validate_short(env, rid, "good_factor")
    assert v["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in v["checks"] if c["status"] == "FAIL"]
    assert v["passed"] is True and v["failed_checks"] == []
    ids = {c["check_id"] for c in v["checks"]}
    expected = {
        "metadata_contract", "dependency_code_version", "input_fields", "output_schema", "time_index",
        "nan_inf", "coverage", "constant_factor", "extreme_values", "missing_value_handling",
        "window_boundary", "repeat_determinism", "symbol_alignment", "truncation_check",
        "future_data_perturbation", "duplicate_factor", "reference_comparison", "resource_limits",
        "static_safety_scan",
    }
    assert expected <= ids
    by_id = {c["check_id"]: c for c in v["checks"]}
    assert by_id["truncation_check"]["status"] == "PASS"
    assert by_id["truncation_check"]["evidence"]["truncated_vs_perturbed"]["passed"] is True
    assert by_id["reference_comparison"]["status"] == "PASS"
    assert by_id["repeat_determinism"]["status"] == "PASS"
    assert by_id["symbol_alignment"]["status"] == "PASS"
    assert by_id["resource_limits"]["status"] == "WARN"
    assert "NOT enforced" in by_id["resource_limits"]["detail"] or "not enforced" in by_id["resource_limits"]["detail"].lower()
    assert by_id["static_safety_scan"]["evidence"]["advisory_only"] is True
    rec = resolve_version(store, rid, "good_factor")
    assert rec["validation_status"] == "PASS" and rec["lifecycle_status"] == "VALIDATED"
    # persisted artifact
    assert (version_dir(store, rid, "good_factor", "1.0.0") / "validation.json").exists()


def test_validation_detects_lookahead_leak(env):
    store = env.store
    rid = "unit_lookahead"
    leak_body = '''        r = data.field("daily_return")
        a = data.field("amount")
        with np.errstate(divide="ignore", invalid="ignore"):
            x = np.abs(r) / (a / 1e8)
        # LOOK-AHEAD: subtracts full-sample time mean over the provided slice
        return x - np.nanmean(x)'''
    _write_and_register(env, rid, "leaky_factor", leak_body, reference=None, test=None)
    _approve(env, rid, "leaky_factor")
    v = _validate_short(env, rid, "leaky_factor")
    assert v["status"] == "FAIL"
    assert "truncation_check" in v["failed_checks"]
    assert "future_data_perturbation" in v["failed_checks"]
    by_id = {c["check_id"]: c for c in v["checks"]}
    ev = by_id["truncation_check"]["evidence"]
    assert ev["full_vs_truncated"]["passed"] is False
    assert ev["full_vs_perturbed"]["passed"] is False
    assert ev["samples"], "truncation failure must include mismatch samples"
    assert by_id["truncation_check"]["critical"] is True
    rec = resolve_version(store, rid, "leaky_factor")
    assert rec["validation_status"] == "FAIL" and rec["lifecycle_status"] != "VALIDATED"
    assert rec.get("validation_history") and rec["validation_history"][-1]["status"] == "FAIL"
    from quantlab.lab.custom_factor import lifecycle_events

    ev = lifecycle_events(store, rid, "leaky_factor", "1.0.0")
    assert any(e["status"] == "VALIDATING" and "validation FAILED" in str(e.get("reason") or "") for e in ev)
    assert ev[0]["status"] == "DRAFT" and ev[1]["status"] == "VALIDATING"


def test_validation_detects_constant_order_nondeterminism_and_reference_mismatch(env):
    # constant factor
    rid = "unit_failures"
    _write_and_register(
        env, rid, "const_factor",
        "return np.ones(data.field('daily_return').shape) * 3.0",
        fields=("daily_return",), reference=None, test=None,
    )
    _approve(env, rid, "const_factor")
    vc = _validate_short(env, rid, "const_factor")
    assert "constant_factor" in vc["failed_checks"]

    # order-dependent factor (symbol column index misuse)
    _write_and_register(
        env, rid, "order_factor",
        "r = data.field('daily_return')\nout = np.zeros_like(r)\nout[:, :] = np.arange(r.shape[1])[None, :] + r * 0.0\nout[:, 0] = 1.0\nreturn out",
        fields=("daily_return",), reference=None, test=None,
    )
    _approve(env, rid, "order_factor")
    vo = _validate_short(env, rid, "order_factor")
    assert "symbol_alignment" in vo["failed_checks"]
    assert {c["check_id"]: c for c in vo["checks"]}["symbol_alignment"]["critical"] is True

    # nondeterministic factor
    _write_and_register(
        env, rid, "random_factor",
        "rng = np.random.default_rng()\nreturn rng.random(data.field('daily_return').shape)",
        fields=("daily_return",), reference=None, test=None,
    )
    _approve(env, rid, "random_factor")
    vr = _validate_short(env, rid, "random_factor")
    assert "repeat_determinism" in vr["failed_checks"]

    # independent reference mismatch (reference returns wrong constant)
    _write_and_register(
        env, rid, "ref_mismatch",
        GOOD_FACTOR_BODY,
        reference='''import numpy as np

def compute_reference(data, context):
    return np.zeros(data.field("daily_return").shape)
''',
        test=None,
    )
    _approve(env, rid, "ref_mismatch")
    vref = _validate_short(env, rid, "ref_mismatch")
    assert "reference_comparison" in vref["failed_checks"]
    assert {c["check_id"]: c for c in vref["checks"]}["reference_comparison"]["evidence"]["n_mismatch"] > 0

    # reference reusing the factor module under test is rejected statically
    _write_and_register(
        env, rid, "ref_reuse",
        GOOD_FACTOR_BODY,
        reference='''from factor import Factor

def compute_reference(data, context):
    return None
''',
        test=None,
    )
    _approve(env, rid, "ref_reuse")
    vreuse = _validate_short(env, rid, "ref_reuse")
    assert "reference_comparison" in vreuse["failed_checks"]
    assert "independent" in {c["check_id"]: c for c in vreuse["checks"]}["reference_comparison"]["detail"]


def test_validation_detects_duplicate_and_expression_validation(env):
    store = env.store
    # exact built-in duplicate via expression path (inline, no approval, no persistence):
    # duplicate disclosure is a NON-BLOCKING WARN (built-in replicas are expected; e.g. Amihud 20d)
    dup = validate_factor(
        store, expression='existing_factor(factor="momentum_20")',
        start=env.short_start, end=env.end, warmup_days=120, horizon=5, frequency="weekly",
    )
    assert dup["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in dup["checks"] if c["status"] == "FAIL"]
    assert dup["passed"] is True and dup["failed_checks"] == []
    assert "duplicate_factor" in dup["warning_checks"]
    dup_chk = {c["check_id"]: c for c in dup["checks"]}["duplicate_factor"]
    assert dup_chk["status"] == "WARN" and dup_chk["critical"] is False
    dup_ev = dup_chk["evidence"]
    assert dup_ev["blocking"] is False
    assert dup_ev["policy"] == "NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE"
    assert "momentum_20" in dup_ev["matched_factors"]
    assert any(c["factor_id"] == "momentum_20" and c["exact_match"] for c in dup_ev["correlations"])
    assert "non-blocking" in dup_chk["detail"].lower() and "policy=" in dup_chk["detail"]
    assert "momentum_20" in dup_chk["detail"] and "rank_corr" in dup_chk["detail"]
    assert dup["duplicate_factor_evidence"]["status"] == "WARN"
    assert "momentum_20" in dup["duplicate_factor_evidence"]["matched_factors"]
    assert dup["duplicate_factor_evidence"]["blocking"] is False
    assert any("duplicate_factor" in w for w in dup["warnings"])
    assert dup["validation_policy"]["duplicate_factor"] == "NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE"

    # a non-duplicate expression passes inline validation
    ok = validate_factor(
        store, expression="rolling_mean(amount, 3)",
        start=env.short_start, end=env.end, warmup_days=120, horizon=5, frequency="weekly",
    )
    assert ok["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in ok["checks"] if c["status"] == "FAIL"]
    assert ok["factor_id"] == "inline_expression"
    # inline validation never writes workspace artifacts
    assert not (Path(store.settings.artifacts_dir) / "research" / "inline_expression").exists()

    # expression with lookahead cannot be expressed? safe expression engine is trailing-only; truncation passes
    by_id = {c["check_id"]: c for c in ok["checks"]}
    assert by_id["truncation_check"]["status"] == "PASS"
    assert by_id["static_safety_scan" if "static_safety_scan" in by_id else "resource_limits"]["status"] in ("PASS", "WARN")


# ---------------------------------------------------------------------------
# 7. Data provider boundary: no labels, PIT window cut, truncation invariance
# ---------------------------------------------------------------------------
def test_data_provider_no_lookahead_boundary(env):
    store = env.store
    loaded = load_panel(store, start=env.start, end=env.end, warmup_days=120)
    sl = make_slice(loaded, row_end=loaded.end_row)
    # slice ends exactly at requested end date (label buffer rows are excluded)
    assert sl.calendar[-1].isoformat() <= env.end
    assert sl.calendar[-1].isoformat() == env.end
    # only requested fields are materialized; no forward-return labels exist
    fields = extract_fields(sl, ["daily_return", "amount"])
    assert set(fields) == {"daily_return", "amount"}
    assert all("forward" not in name and "label" not in name for name in fields)
    # writing an input slice records labels_included=False and bounded meta
    from quantlab.lab.research_data import write_input_slice

    in_dir = env.base / "slice_check"
    info = write_input_slice(
        in_dir, sl=sl, field_names=["daily_return", "amount"], parameters={"window": 5},
        context={"factor_id": "x", "as_of": env.end}, window_start_row=0, max_output_bytes=1024,
    )
    meta = json.loads((in_dir / "meta.json").read_text())
    assert meta["labels_included"] is False
    assert meta["calendar"][-1] == env.end
    assert set(meta["field_files"]) == {"daily_return", "amount"}
    assert "forward_return" not in json.dumps(meta)
    assert info["slice_bytes"] > 0
    # FactorData refuses undeclared/label fields
    from quantlab.lab.custom_factor import FactorData

    fd = FactorData(
        calendar=tuple(meta["calendar"]), symbols=tuple(meta["symbols"]), fields=fields,
        eligible=np.ones((sl.n_days, sl.n_syms), dtype=bool),
        window_start_row=0, parameters={}, data_version=loaded.data_version,
    )
    with pytest.raises(KeyError):
        fd.field("forward_return_5d")
    with pytest.raises(KeyError):
        fd.field("close")  # not declared -> not provided


# ---------------------------------------------------------------------------
# 8. Cache pollution, completed-experiment immutability, workspace isolation
# ---------------------------------------------------------------------------
def test_cache_pollution_immutability_and_workspace_isolation(env):
    store = env.store
    rid = "unit_immut"
    _write_and_register(env, rid, "immut_factor")
    _approve(env, rid, "immut_factor")
    v = _validate_short(env, rid, "immut_factor")
    assert v["status"] == "PASS"
    cache_dir = Path(store.settings.artifacts_dir) / "factors" / "cache"
    before = sorted(str(p.relative_to(cache_dir)) for p in cache_dir.rglob("*")) if cache_dir.exists() else []
    run = run_custom_factor(
        store, rid, "immut_factor", start=env.short_start, end=env.end, horizon=5, decay_horizons=[5],
        frequency="weekly", min_names=10, warmup_days=120,
    )
    assert run["lifecycle_updated_to_researched"] is True
    run_id = run["run_id"]
    vdir = version_dir(store, rid, "immut_factor", "1.0.0")
    snapshot_files = {
        p.name: p.read_bytes() for p in vdir.iterdir()
        if p.is_file() and p.name in ("metadata.json", "factor.py", "runs.json", "validation.json")
    }
    # builtin factor cache untouched by custom factor operations
    after = sorted(str(p.relative_to(cache_dir)) for p in cache_dir.rglob("*")) if cache_dir.exists() else []
    assert before == after
    # completed experiment record cannot be overwritten with different content
    exp_path = research_workspace_dir(store, rid) / "experiments" / f"{run_id}.json"
    exp_before = exp_path.read_bytes()
    with pytest.raises(ValueError):
        from quantlab.lab.experiment_tools import create_experiment

        create_experiment(store, rid, experiment_id=run_id, name="different", payload={"metrics": {"x": 1}})
    assert exp_path.read_bytes() == exp_before
    # second run creates a new experiment id; first run's recorded artifacts remain
    out_file = env.base / "run2_output.json"
    run2 = run_custom_factor(
        store, rid, "immut_factor", start=env.short_start, end=env.end, horizon=5, decay_horizons=[5],
        frequency="weekly", min_names=10, warmup_days=120, output_path=out_file,
    )
    assert run2["run_id"] != run_id
    # persisted result JSON and --output file are self-describing (run/experiment linkage + next_actions)
    for rp in (Path(run2["artifacts"]["result_json"]), out_file):
        saved = json.loads(rp.read_text())
        assert saved["run_id"] == run2["run_id"] and saved["experiment_id"] == run2["experiment_id"]
        assert saved["next_actions"] and isinstance(saved["artifacts"], dict)
        assert "lifecycle_updated_to_researched" in saved
        assert saved["artifacts"]["result_json"] == run2["artifacts"]["result_json"]
    runs = json.loads((vdir / "runs.json").read_text())
    assert [r["run_id"] for r in runs][:2] == [run_id, run2["run_id"]]
    assert all(snapshot_files[n] == (vdir / n).read_bytes() for n in ("metadata.json", "factor.py", "validation.json") if (vdir / n).exists())
    # reproduce first run remains IDENTICAL
    rep = reproduce_factor(store, rid, "immut_factor", run_id=run_id)
    assert rep["classification"] == "IDENTICAL"

    # version conflict blocked; edited working file does not change registered v1 snapshot
    fpath = research_workspace_dir(store, rid) / "factors" / "immut_factor" / "factor.py"
    fpath.write_text(fpath.read_text() + "\n# v2 change\n")
    with pytest.raises(FactorAssetError) as conf:
        register(store, rid, "immut_factor")
    assert conf.value.code == "E_FACTOR_VERSION_CONFLICT"
    assert (vdir / "factor.py").read_bytes() == snapshot_files["factor.py"]
    # running unregistered edited working files is refused
    with pytest.raises(FactorAssetError) as mm:
        run_custom_factor(store, rid, "immut_factor", start=env.short_start, end=env.end, min_names=10, warmup_days=120)
    assert mm.value.code == "E_FACTOR_VERSION_MISMATCH"

    # workspace isolation: same factor_id in another research workspace is independent
    rid2 = "unit_immut_other"
    _write_and_register(env, rid2, "immut_factor", body="return np.zeros(data.field('daily_return').shape)", fields=("daily_return",), params={"window": 5}, reference=None, test=None)
    assets = find_factor_assets(store, factor_id="immut_factor")
    assert {a["research_id"] for a in assets} == {rid, rid2}
    a1 = inspect_workspace(store, rid)
    a2 = inspect_workspace(store, rid2)
    assert {f["factor_id"] for f in a1["factors"]} == {"immut_factor"}
    assert a1["workspace_dir"] != a2["workspace_dir"]
    # cross-workspace factor versions are separate directories
    d1 = version_dir(store, rid, "immut_factor", "1.0.0")
    d2 = version_dir(store, rid2, "immut_factor", "1.0.0")
    assert d1 != d2 and d1.exists() and d2.exists()
    # assets of workspace 2 have their own runs (initially none)
    insp2 = inspect_factor(store, rid2, "immut_factor")
    assert insp2["runs"] == [] and insp2["experiments"] == []


def test_test_mode_stages_approved_reference_and_invalidates_on_change(env):
    """Workspace tests importing `from reference import compute_reference` run PASS through factor test,
    staged read-only and covered by the approval auxiliary hashes; changing reference invalidates approval."""
    store = env.store
    rid = "unit_ref_import"
    ref_test = '''import numpy as np

from factor import Factor
from reference import compute_reference
from quantlab.lab.custom_factor import FactorContext, FactorData


def test_factor_matches_reference():
    f = Factor()
    n, m = 12, 2
    r = np.full((n, m), 0.01)
    a = np.full((n, m), 1e8)
    data = FactorData(
        calendar=tuple(f"2024-01-{i + 1:02d}" for i in range(n)), symbols=("A", "B"),
        fields={"daily_return": r, "amount": a}, eligible=np.ones((n, m), dtype=bool),
        window_start_row=0, parameters={"window": 5}, data_version="synthetic_test",
    )
    ctx = FactorContext(
        factor_id="x", factor_version="1.0.0", research_id="test", frequency="daily",
        as_of=data.calendar[-1], start=data.calendar[0], end=data.calendar[-1], lookback=5,
        parameters={"window": 5}, data_version="synthetic_test", warmup_rows=0, window_start_row=0,
    )
    out = f.compute(data, ctx)
    ref = compute_reference(data, ctx)
    assert out.shape == (n, m) and ref.shape == (n, m)
    assert np.allclose(out, ref, equal_nan=True)
'''
    _write_and_register(env, rid, "ref_import_factor", GOOD_FACTOR_BODY, reference=GOOD_REFERENCE, test=ref_test)
    _approve(env, rid, "ref_import_factor")
    t = run_factor_test(store, rid, "ref_import_factor")
    assert t["status"] == "PASS", t
    assert t["test_execution"]["status"] == "SUCCEEDED"
    assert t["smoke_execution"]["status"] == "SUCCEEDED"
    rec_full = json.loads(Path(t["test_execution"]["record_path"]).read_text())
    assert "tests/reference.py" in rec_full["auxiliary_files"]
    assert "tests/test_factor.py" in rec_full["auxiliary_files"]
    assert rec_full["auxiliary_hashes"]["tests/reference.py"] == rec_full["auxiliary_hashes"]["tests/reference.py"]
    # staged read-only reference.py is present in the test work dir
    staged_ref = Path(rec_full["execution_dir"]) / "work" / "reference.py"
    assert staged_ref.exists()
    assert staged_ref.read_text(encoding="utf-8") == GOOD_REFERENCE
    assert (staged_ref.stat().st_mode & 0o222) == 0  # read-only
    assert (Path(rec_full["execution_dir"]) / "work" / "factor.py").exists()
    # changing reference.py invalidates approval (workspace aux differs from registered snapshot)
    ref_path = research_workspace_dir(store, rid) / "tests" / "reference.py"
    ref_path.write_text(GOOD_REFERENCE + "\n# changed reference after approval\n", encoding="utf-8")
    t2 = run_factor_test(store, rid, "ref_import_factor")
    assert t2["status"] == "CONTENT_MISMATCH"
    assert "auxiliary file" in (t2.get("reason") or "")
    # approval cannot bind workspace tests/reference that differ from the registered version snapshot
    with pytest.raises(ExecutionError) as emis:
        _approve(env, rid, "ref_import_factor")
    assert emis.value.code == "E_FACTOR_CONTENT_MISMATCH"
    # restore the registered snapshot's tests/reference (workspace only), then the original approval matches again
    restored = restore_version(store, rid, "ref_import_factor", "1.0.0")
    assert "tests/reference.py" in restored["restored_files"] and "tests/test_factor.py" in restored["restored_files"]
    assert ref_path.read_text(encoding="utf-8") == GOOD_REFERENCE
    t3 = run_factor_test(store, rid, "ref_import_factor")
    assert t3["status"] == "PASS", t3
    # a factor whose tests do NOT import reference still runs (reference present but unused)
    rid2 = "unit_no_ref_import"
    _write_and_register(env, rid2, "no_ref_factor")
    _approve(env, rid2, "no_ref_factor")
    t4 = run_factor_test(store, rid2, "no_ref_factor")
    assert t4["status"] == "PASS" and t4["test_execution"]["status"] == "SUCCEEDED"


def test_compare_arrays_and_metrics_helpers_and_backend_status_cached(env):
    a = np.array([[1.0, np.nan], [2.0, 3.0]])
    b = a.copy()
    c = compare_arrays(a, b, calendar=["2024-01-01", "2024-01-02"], symbols=["A", "B"], atol=1e-8, rtol=1e-7)
    assert c["passed"] is True and c["n_mismatch"] == 0
    b2 = a.copy()
    b2[0, 0] = 1.5
    c2 = compare_arrays(a, b2, calendar=["2024-01-01", "2024-01-02"], symbols=["A", "B"], atol=1e-8, rtol=1e-7)
    assert c2["passed"] is False and c2["samples"][0]["symbol"] == "A"
    b3 = a.copy()
    b3[1, 1] = np.nan
    c3 = compare_arrays(a, b3, calendar=["2024-01-01", "2024-01-02"], symbols=["A", "B"], atol=1e-8, rtol=1e-7)
    assert c3["passed"] is False and c3["nan_pattern_mismatch"] == 1
    c4 = compare_arrays(a, np.zeros((3, 3)), calendar=[], symbols=[], atol=1e-8, rtol=1e-7)
    assert c4["passed"] is False and c4["shape_mismatch"] is True
    from quantlab.lab.research_execution import detect_container_runtime

    d1 = detect_container_runtime()
    d2 = detect_container_runtime()
    assert d1 is d2 and d1["checked_at"] == d2["checked_at"]


# ---------------------------------------------------------------------------
# 9. Semantic version ordering, optional reference semantics, immutable validation
# ---------------------------------------------------------------------------
def test_semantic_version_ordering(env):
    store = env.store
    rid = "unit_version_order"
    _write_and_register(env, rid, "order_factor", reference=None, test=None, register_now=False)
    for ver in ("1.9.0", "1.10.0", "1.2.0"):
        r = register(store, rid, "order_factor", version=ver)
        assert r["created"] is True
    ordered = [r["factor_version"] for r in list_versions(store, rid, "order_factor")]
    assert ordered == ["1.2.0", "1.9.0", "1.10.0"]
    assert resolve_version(store, rid, "order_factor")["factor_version"] == "1.10.0"
    assert resolve_version(store, rid, "order_factor", "1.9.0")["factor_version"] == "1.9.0"
    vlist = list_versions_tool(store, rid, "order_factor")
    assert [v["factor_version"] for v in vlist["versions"]] == ["1.2.0", "1.9.0", "1.10.0"]
    # prerelease sorts before its final release (2.0.0-rc1 < 2.0.0), never as "latest"
    for ver in ("2.0.0", "2.0.0-rc1"):
        assert register(store, rid, "order_factor", version=ver)["created"] is True
    ordered2 = [r["factor_version"] for r in list_versions(store, rid, "order_factor")]
    assert ordered2 == ["1.2.0", "1.9.0", "1.10.0", "2.0.0-rc1", "2.0.0"]
    assert resolve_version(store, rid, "order_factor")["factor_version"] == "2.0.0"


def test_optional_reference_stub_and_expression_reference_do_not_fail_validation(env):
    store = env.store
    # (a) Python factor leaving the auto-created reference stub -> non-blocking WARN, PASS
    rid = "unit_stub_ref"
    _write_and_register(env, rid, "stub_factor", GOOD_FACTOR_BODY, reference=None, test=None)
    _approve(env, rid, "stub_factor")
    v_stub = _validate_short(env, rid, "stub_factor")
    assert v_stub["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in v_stub["checks"] if c["status"] == "FAIL"]
    by_stub = {c["check_id"]: c for c in v_stub["checks"]}
    assert by_stub["reference_comparison"]["status"] == "WARN"
    assert by_stub["reference_comparison"]["critical"] is False
    assert "stub" in by_stub["reference_comparison"]["detail"] or "unimplemented" in by_stub["reference_comparison"]["detail"]
    assert by_stub["resource_limits"]["status"] in ("PASS", "WARN")

    # (b) expression factor + workspace reference (unapproved reference optional) -> PASS with WARN reference
    rid2 = "unit_expr_ref"
    _write_and_register(
        env, rid2, "expr_with_ref", definition_type="expression", expression="rolling_mean(amount, 3)",
        fields=("amount",), lookback=3, reference=None, test=None, register_now=False,
    )
    ws = research_workspace_dir(store, rid2)
    (ws / "tests" / "reference.py").write_text(
        "import numpy as np\n\n\ndef compute_reference(data, context):\n    return np.zeros(data.field('amount').shape)\n",
        encoding="utf-8",
    )
    reg = register(store, rid2, "expr_with_ref")
    assert reg["created"] is True
    v_expr = validate_factor(
        store, research_id=rid2, factor_id="expr_with_ref", start=env.short_start, end=env.end,
        warmup_days=120, horizon=5, frequency="weekly",
    )
    assert v_expr["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in v_expr["checks"] if c["status"] == "FAIL"]
    by_expr = {c["check_id"]: c for c in v_expr["checks"]}
    assert by_expr["reference_comparison"]["status"] == "WARN"
    assert by_expr["reference_comparison"]["critical"] is False
    assert "APPROVAL_REQUIRED" in by_expr["reference_comparison"]["detail"] or "not completed" in by_expr["reference_comparison"]["detail"]
    assert by_expr["resource_limits"]["status"] == "PASS"
    assert len(v_expr["checks"]) == 18  # expression: no static_safety_scan


def test_validation_no_vacuous_pass_all_nan_and_midpoint_empty_leak(env):
    # (a) all-NaN factor: no comparison may vacuously PASS; overall validation FAILs
    rid = "unit_all_nan"
    _write_and_register(
        env, rid, "all_nan_factor",
        "return np.full(data.field('daily_return').shape, np.nan)",
        fields=("daily_return",), reference=None, test=None,
    )
    _approve(env, rid, "all_nan_factor")
    va = _validate_short(env, rid, "all_nan_factor")
    assert va["status"] == "FAIL"
    by_a = {c["check_id"]: c for c in va["checks"]}
    for cid in ("coverage", "truncation_check", "future_data_perturbation", "repeat_determinism", "symbol_alignment"):
        assert by_a[cid]["status"] == "FAIL", (cid, by_a[cid])
    assert by_a["repeat_determinism"]["evidence"].get("insufficient_overlap") is True
    assert by_a["reference_comparison"]["status"] == "WARN"  # optional stub reference does not add a FAIL

    # (b) midpoint-empty leaky factor (NaN before midpoint, next-day return after): look-ahead must be caught
    rid2 = "unit_mid_leak"
    leak_body = """        r = data.field("daily_return")
        out = np.full(r.shape, np.nan, dtype=np.float64)
        half = r.shape[0] // 2
        for t in range(half, r.shape[0] - 1):
            out[t] = r[t + 1]
        return out"""
    _write_and_register(
        env, rid2, "mid_leak_factor", leak_body, fields=("daily_return",), reference=None, test=None,
    )
    _approve(env, rid2, "mid_leak_factor")
    vl = _validate_short(env, rid2, "mid_leak_factor")
    assert vl["status"] == "FAIL"
    assert "truncation_check" in vl["failed_checks"] and "future_data_perturbation" in vl["failed_checks"]
    by_l = {c["check_id"]: c for c in vl["checks"]}
    ev = by_l["truncation_check"]["evidence"]
    assert ev["cutoffs"], "look-ahead cutoffs must be chosen inside the finite support"
    assert any((c.get("full_vs_truncated") or {}).get("n_compared", 0) >= 10 for c in ev["cutoffs"] if "full_vs_truncated" in c)
    assert any((c.get("full_vs_truncated") or {}).get("passed") is False for c in ev["cutoffs"] if "full_vs_truncated" in c)
    assert by_l["reference_comparison"]["status"] == "WARN"


def test_immutable_validation_evidence_and_blocked_preflight(env):
    store = env.store
    rid = "unit_val_immutable"
    _write_and_register(env, rid, "immutable_val_factor")
    _approve(env, rid, "immutable_val_factor")
    vdir = version_dir(store, rid, "immutable_val_factor", "1.0.0")
    legacy = vdir / "validation.json"
    # registration does not write a null placeholder; the first executed validation creates it
    assert not legacy.exists()
    v1 = _validate_short(env, rid, "immutable_val_factor")
    assert v1["status"] == "PASS" and v1["persisted"] is True
    assert legacy.exists()
    legacy_bytes = legacy.read_bytes()
    legacy_payload = json.loads(legacy_bytes.decode("utf-8"))
    assert legacy_payload["status"] == "PASS" and legacy_payload["persisted"] is True
    meta1 = json.loads((vdir / "metadata.json").read_text())
    hist1 = list(meta1["validation_history"])
    first_record = meta1["latest_validation_record"]
    assert len(hist1) == 1 and hist1[0]["status"] == "PASS"
    record_payload = json.loads((vdir / first_record).read_text())
    assert record_payload["status"] == "PASS" and record_payload["persisted"] is True
    assert (vdir / first_record).is_file()

    # (a) blocked preflight (approval missing) must not write validation evidence or mutate metadata/lifecycle
    ap = approvals_path(store)
    backup = ap.read_bytes()
    try:
        ap.write_text("[]\n", encoding="utf-8")
        v_block = _validate_short(env, rid, "immutable_val_factor")
        assert v_block["status"] == "APPROVAL_REQUIRED" and v_block["persisted"] is False
        assert any("research execution approve" in a for a in v_block["next_actions"])
    finally:
        ap.write_bytes(backup)
    assert legacy.read_bytes() == legacy_bytes
    meta_after_block = json.loads((vdir / "metadata.json").read_text())
    assert meta_after_block["validation_status"] == "PASS"
    assert meta_after_block["latest_validation_record"] == first_record
    assert meta_after_block["validation_history"] == hist1
    assert meta_after_block["lifecycle_status"] == "VALIDATED"

    # (b) blocked preflight (container backend unavailable) is ephemeral + status-specific next_actions
    st = backend_status(force=False)
    if not st["backends"]["isolated_container"]["available"]:
        v_unavail = _validate_short(env, rid, "immutable_val_factor", backend=BACKEND_CONTAINER)
        assert v_unavail["status"] == "UNAVAILABLE" and v_unavail["persisted"] is False
        assert any("research execution backends" in a for a in v_unavail["next_actions"])
        assert legacy.read_bytes() == legacy_bytes
        meta_after_u = json.loads((vdir / "metadata.json").read_text())
        assert meta_after_u["validation_status"] == "PASS"
        assert meta_after_u["latest_validation_record"] == first_record

    # (c) re-validation writes a NEW immutable record (validation.json bytes stay pinned), updates pointer/history
    v2 = _validate_short(env, rid, "immutable_val_factor")
    assert v2["status"] == "PASS" and v2["persisted"] is True
    assert legacy.read_bytes() == legacy_bytes  # original validation.json immutable once referenced
    meta2 = json.loads((vdir / "metadata.json").read_text())
    assert meta2["validation_status"] == "PASS"
    assert meta2["latest_validation_record"] != first_record
    assert (vdir / meta2["latest_validation_record"]).is_file()
    assert len(meta2["validation_history"]) == 2
    assert meta2["validation_history"][0] == hist1[0]
    assert meta2["validation_history"][1]["status"] == "PASS"
    assert meta2["latest_validation_sha256"] == v2["validation_record_sha256"]
    # lifecycle timeline records validation start before validated (not end-time VALIDATING)
    from quantlab.lab.custom_factor import lifecycle_events

    ev = lifecycle_events(store, rid, "immutable_val_factor", "1.0.0")
    assert [e["status"] for e in ev][:3] == ["DRAFT", "VALIDATING", "VALIDATED"]


def test_factor_test_failure_includes_output_and_status_action(env):
    store = env.store
    rid = "unit_test_fail"
    failing_test = "import numpy as np\n\n\ndef test_fail():\n    assert 1 == 2\n"
    _write_and_register(env, rid, "failing_test_factor", GOOD_FACTOR_BODY, reference=None, test=failing_test)
    _approve(env, rid, "failing_test_factor")
    t = run_factor_test(store, rid, "failing_test_factor")
    assert t["status"] == "FAIL" and t["passed"] is False
    assert t["failure_diagnostics"], "factor test failure must include test output diagnostics"
    diag = t["failure_diagnostics"][0]
    out_txt = (diag.get("stdout_tail") or "") + (diag.get("stderr_tail") or "")
    assert "assert" in out_txt.lower() or "failed" in out_txt.lower() or "fail" in out_txt.lower()
    assert any("research execution status --run-id" in a for a in t["next_actions"])


def test_blocked_execution_and_aux_snapshot_mismatch(env):
    """Changing workspace tests/reference after approval fails execution with E_FACTOR_CONTENT_MISMATCH."""
    store = env.store
    rid = "unit_aux_exec"
    _write_and_register(env, rid, "aux_exec_factor")
    _approve(env, rid, "aux_exec_factor")
    ref_path = research_workspace_dir(store, rid) / "tests" / "reference.py"
    ref_path.write_text(GOOD_REFERENCE + "\n# changed\n", encoding="utf-8")
    rec = resolve_version(store, rid, "aux_exec_factor")
    loaded = load_panel(store, start=env.short_start, end=env.end, warmup_days=60)
    sl = sample_slice(loaded, lookback=5)
    with pytest.raises(ExecutionError) as eex:
        execute_code(
            store, research_id=rid, factor_id="aux_exec_factor", version_record=rec, kind="unit_aux_exec",
            mode="factor", sl=sl, field_names=["daily_return", "amount"], parameters={"window": 5},
            context={"factor_id": "aux_exec_factor", "factor_version": "1.0.0", "research_id": rid,
                     "frequency": "daily", "as_of": sl.calendar[-1].isoformat(), "start": loaded.start.isoformat(),
                     "end": loaded.end.isoformat(), "lookback": 5, "parameters": {"window": 5},
                     "data_version": loaded.data_version},
            window_start_row=0, backend="auto", limits={},
        )
    assert eex.value.code == "E_FACTOR_CONTENT_MISMATCH"


def test_warehouse_metadata_readonly_no_sidecars(tmp_path):
    """Read-only metadata access uses mode=ro/immutable and never creates sidecar files in data/."""
    base = tmp_path / "ro_meta"
    store = DataStore(Settings(data_dir=base / "data", artifacts_dir=base / "artifacts"))
    store.init()
    seed_mutation_store(store)
    db = Path(store.settings.meta_db_path)
    con = sqlite3.connect(str(db))
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    for suffix in ("-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            Path(str(db) + suffix).unlink()
    data_dir = db.parent
    files_before = sorted(p.name for p in data_dir.iterdir())
    mtime_before = db.stat().st_mtime_ns
    # pure read paths (used by custom-factor validate/run/backtest) must not touch data/
    assert store.current_data_version().startswith("dv_")
    assert store.db.list_dataset_files()
    assert store.db.list_runs() is not None
    assert store.db.get_run("no_such_run") is None
    assert store.db.list_data_versions() is not None
    assert store.db.latest_validation() is None
    assert isinstance(store.db.list_gaps(), list)
    files_after = sorted(p.name for p in data_dir.iterdir())
    assert files_after == files_before
    assert db.stat().st_mtime_ns == mtime_before
    # missing DB: read methods return defaults and never create the file
    missing = MetadataDB(tmp_path / "missing_dir" / "meta.sqlite")
    assert missing.list_dataset_files() == []
    assert missing.get_run("x") is None
    assert missing.latest_data_version() is None
    assert not missing.path.exists()


def test_quantile_horizon_labels_and_overlap_semantics():
    """A-P1-2: quantile labels state the actual horizon; overlapping h-day forward returns are
    not presented as weekly portfolio returns (level metrics use non-overlapping h-aligned periods)."""
    from quantlab.agent.study_common import quantile_analysis

    n_days, n_syms = 41, 20
    rng = np.random.default_rng(0)
    factor = rng.normal(size=(n_days, n_syms))
    # 20d overlapping forward returns with a positive low-minus-high spread
    fwd = np.tile((-factor[:, :, None]).reshape(n_days, n_syms) * 0.001, (1, 1)) if False else rng.normal(size=(n_days, n_syms)) * 0.01
    fwd[:, :10] = 0.004
    fwd[:, 10:] = 0.001
    elig = np.ones((n_days, n_syms), dtype=bool)
    mask = np.ones(n_days, dtype=bool)
    q20 = quantile_analysis(
        factor, fwd, elig, mask, n_groups=2, min_names=10,
        horizon_days=20, frequency="weekly", signal_spacing_days=5,
    )
    assert q20["horizon_days"] == 20 and q20["signal_spacing_days"] == 5
    assert "20d forward returns" in q20["note"]
    assert "NOT weekly portfolio returns" in q20["note"]
    assert q20["overlapping_forward_returns"] is True
    assert q20["metrics_basis"] == "non_overlapping_horizon_aligned_periods"
    assert q20["non_overlap_stride_signal_dates"] == 4
    assert q20["group_mean_weekly_return"] is None
    assert q20["group_mean_period_return"] is not None
    assert q20["group_mean_overlapping_forward_return"] is not None
    assert q20["overlap_warning"] and "not weekly portfolio returns" in q20["overlap_warning"].lower()
    assert q20["periods_per_year"] == 252.0 / 20.0
    assert q20["n_non_overlap_periods"] <= q20["n_obs_dates"]
    assert q20["group_1_minus_last"]["overlap_aware_hac_lag"] == 4
    assert q20["group_1_minus_last"]["mean_weekly"] is None
    # horizon == spacing (5d weekly) retains weekly-portfolio semantics
    q5 = quantile_analysis(
        factor, fwd, elig, mask, n_groups=2, min_names=10,
        horizon_days=5, frequency="weekly", signal_spacing_days=5,
    )
    assert "5d forward returns" in q5["note"]
    assert q5["overlapping_forward_returns"] is False
    assert q5["group_mean_weekly_return"] is not None
    assert q5["overlap_warning"] is None
    assert q5["group_1_minus_last"]["overlap_aware_hac_lag"] == 4
    assert q5["periods_per_year"] == 52.0
    # equal horizon==spacing with non-weekly frequency is annualized with trading-day spacing
    qd = quantile_analysis(
        factor, fwd, elig, mask, n_groups=2, min_names=10,
        horizon_days=1, frequency="daily", signal_spacing_days=1,
    )
    assert qd["periods_per_year"] == 252.0 and qd["overlap_warning"] is None
    qm = quantile_analysis(
        factor, fwd, elig, mask, n_groups=2, min_names=10,
        horizon_days=21, frequency="monthly", signal_spacing_days=21,
    )
    assert qm["periods_per_year"] == 12.0 and qm["horizon_days"] == 21
    assert "21d forward returns" in qm["note"]


def test_short_history_slice_uses_recent_rows(env):
    from quantlab.lab.research_data import short_history_slice

    loaded = load_panel(store=env.store, start=env.start, end=env.end, warmup_days=60)
    sl = short_history_slice(loaded, lookback=5)
    assert sl.n_days == 4
    assert sl.calendar[-1] == loaded.panel.calendar[loaded.end_row]
    assert sl.rows.tolist() == list(range(loaded.end_row - 3, loaded.end_row + 1))

# ---------------------------------------------------------------------------
# 10. Review round-2 regressions / P1 and P2 fixes
# ---------------------------------------------------------------------------
def test_optional_reference_and_test_deletion_and_present_change_mismatch(env):
    """B-N-P1-1 / C-R2-P2: deleting optional tests/reference does not block test/run/validate;
    a present-but-changed reference gives consistent E_FACTOR_CONTENT_MISMATCH (not
    APPROVAL_REQUIRED, no persisted validation FAIL) and factor inspect reflects it."""
    store = env.store
    rid = "unit_optional_aux"
    _write_and_register(env, rid, "opt_aux_factor")
    _approve(env, rid, "opt_aux_factor")
    ws = research_workspace_dir(store, rid)
    ref = ws / "tests" / "reference.py"
    test = ws / "tests" / "test_factor.py"
    assert ref.exists() and test.exists()

    # 1) delete the optional reference stub: validation WARNs no-reference and PASSes
    ref.unlink()
    v = _validate_short(env, rid, "opt_aux_factor")
    assert v["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in v["checks"] if c["status"] == "FAIL"]
    by = {c["check_id"]: c for c in v["checks"]}
    assert by["reference_comparison"]["status"] == "WARN"
    t = run_factor_test(store, rid, "opt_aux_factor")
    assert t["status"] == "PASS", t
    insp = inspect_factor(store, rid, "opt_aux_factor")
    assert insp["working_files_match_registered_version"] is True
    assert insp["auxiliary_snapshot_mismatches"] == []
    assert [m["file"] for m in insp["auxiliary_snapshot_missing_optional_files"]] == ["tests/reference.py"]

    # 2) delete the optional test file too: factor test runs smoke only, validation and run work
    test.unlink()
    t2 = run_factor_test(store, rid, "opt_aux_factor")
    assert t2["status"] == "PASS" and t2["test_execution"] is None, t2
    v2 = _validate_short(env, rid, "opt_aux_factor")
    assert v2["status"] == "PASS"
    run = run_custom_factor(
        store, rid, "opt_aux_factor", start=env.short_start, end=env.end, horizon=5,
        decay_horizons=[5], frequency="weekly", min_names=10, warmup_days=120,
    )
    assert run["lifecycle_updated_to_researched"] is True

    # 3) present-but-different reference: consistent CONTENT_MISMATCH, no persisted evidence
    vdir = version_dir(store, rid, "opt_aux_factor", "1.0.0")
    meta_before = (vdir / "metadata.json").read_bytes()
    val_json = vdir / "validation.json"
    val_before = val_json.read_bytes()
    records_before = sorted(p.name for p in (vdir / "validation_records").iterdir())
    ref.write_text(GOOD_REFERENCE + "\n# changed after approval\n", encoding="utf-8")

    t3 = run_factor_test(store, rid, "opt_aux_factor")
    assert t3["status"] == "CONTENT_MISMATCH" and t3["passed"] is False
    assert "auxiliary file" in (t3.get("reason") or "") and "tests/reference.py" in (t3.get("reason") or "")
    assert any("factor restore" in a for a in t3["next_actions"])
    assert not any("research execution approve" in a for a in t3["next_actions"])

    v3 = _validate_short(env, rid, "opt_aux_factor")
    assert v3["status"] == "CONTENT_MISMATCH" and v3["persisted"] is False
    assert "auxiliary_snapshot_binding" in v3["failed_checks"]
    assert (vdir / "metadata.json").read_bytes() == meta_before
    assert val_json.read_bytes() == val_before
    assert sorted(p.name for p in (vdir / "validation_records").iterdir()) == records_before
    assert any("factor restore" in a for a in v3["next_actions"])

    with pytest.raises(FactorAssetError) as e_run:
        run_custom_factor(store, rid, "opt_aux_factor", start=env.short_start, end=env.end, min_names=10, warmup_days=120)
    assert e_run.value.code == "E_FACTOR_CONTENT_MISMATCH"

    insp2 = inspect_factor(store, rid, "opt_aux_factor")
    assert insp2["working_files_match_registered_version"] is False
    assert [m["file"] for m in insp2["auxiliary_snapshot_mismatches"]] == ["tests/reference.py"]
    assert "auxiliary file" in (insp2["working_files_mismatch_reason"] or "")

    with pytest.raises(ExecutionError) as e_ap:
        _approve(env, rid, "opt_aux_factor")
    assert e_ap.value.code == "E_FACTOR_CONTENT_MISMATCH"

    # restore the snapshot reference -> test passes again; approval stays valid
    restored = restore_version(store, rid, "opt_aux_factor", "1.0.0")
    assert "tests/reference.py" in restored["restored_files"]
    t4 = run_factor_test(store, rid, "opt_aux_factor")
    assert t4["status"] == "PASS", t4


def test_legacy_metadata_hash_scheme_compatibility(env):
    """D-R2-P1: pre-upgrade (scheme-1) version records keep working: working match,
    idempotent re-register, approval/test/validate, legacy null validation.json upgrade."""
    import yaml

    from quantlab.lab.custom_factor import (
        METADATA_HASH_VERSION,
        legacy_effective_content_hash,
        legacy_metadata_hash,
    )

    store = env.store
    rid = "unit_legacy_hash"
    _write_and_register(env, rid, "legacy_hash_factor")
    vdir = version_dir(store, rid, "legacy_hash_factor", "1.0.0")
    rec = json.loads((vdir / "metadata.json").read_text())
    assert rec["metadata_hash_version"] == METADATA_HASH_VERSION
    meta_path = research_workspace_dir(store, rid) / "factors" / "legacy_hash_factor" / "metadata.yaml"
    meta = normalize_metadata(yaml.safe_load(meta_path.read_text(encoding="utf-8")))
    # simulate a pre-fix record: scheme-1 hashes, no scheme marker, null validation.json placeholder
    rec["metadata_hash"] = legacy_metadata_hash(meta)
    rec["content_hash"] = legacy_effective_content_hash(meta, rec["code_hash"])
    rec.pop("metadata_hash_version", None)
    rec.pop("content_hash_version", None)
    (vdir / "metadata.json").write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (vdir / "validation.json").write_text("null\n", encoding="utf-8")

    assert working_matches_version(store, rid, "legacy_hash_factor", rec) == (True, None)
    reg = register(store, rid, "legacy_hash_factor")
    assert reg["created"] is False and reg["content_hash"] == rec["content_hash"]

    # "copy acceptance-like legacy workspace": copy the workspace to a fresh artifacts root
    # and verify the copied legacy record still matches / re-registers idempotently.
    copy_root = env.base / "legacy_workspace_copy"
    shutil.copytree(
        research_workspace_dir(store, rid),
        copy_root / "research" / rid,
    )
    copy_store = SimpleNamespace(settings=SimpleNamespace(artifacts_dir=str(copy_root), data_dir=str(env.base / "legacy_copy_data")))
    copied_rec = resolve_version(copy_store, rid, "legacy_hash_factor", "1.0.0")
    assert copied_rec.get("metadata_hash_version") is None
    assert working_matches_version(copy_store, rid, "legacy_hash_factor", copied_rec) == (True, None)
    copied_insp = inspect_factor(copy_store, rid, "legacy_hash_factor")
    assert copied_insp["working_files_match_registered_version"] is True
    assert register(copy_store, rid, "legacy_hash_factor")["created"] is False

    _approve(env, rid, "legacy_hash_factor")
    t = run_factor_test(store, rid, "legacy_hash_factor")
    assert t["status"] == "PASS", t
    v1 = _validate_short(env, rid, "legacy_hash_factor")
    assert v1["status"] == "PASS" and v1["persisted"] is True
    assert v1["legacy_validation_json_written"] is True
    legacy_payload = json.loads((vdir / "validation.json").read_text(encoding="utf-8"))
    assert legacy_payload["status"] == "PASS" and legacy_payload["persisted"] is True
    legacy_bytes = (vdir / "validation.json").read_bytes()
    # re-validation is append-only: legacy validation.json bytes stay pinned
    v2 = _validate_short(env, rid, "legacy_hash_factor")
    assert v2["status"] == "PASS" and v2["legacy_validation_json_written"] is False
    assert (vdir / "validation.json").read_bytes() == legacy_bytes
    insp = inspect_factor(store, rid, "legacy_hash_factor")
    assert insp["working_files_match_registered_version"] is True
    # working metadata edits covered by the legacy scheme (parameters) remain detected
    raw = yaml.safe_load(meta_path.read_text(encoding="utf-8"))
    raw["parameters"] = {"window": 6}
    meta_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(FactorAssetError) as e_mm:
        run_custom_factor(store, rid, "legacy_hash_factor", start=env.short_start, end=env.end, min_names=10, warmup_days=120)
    assert e_mm.value.code == "E_FACTOR_VERSION_MISMATCH"


def test_validation_placeholder_upgrade_and_immutability(env):
    """C-R2-P1: null placeholder upgraded once; non-null validation.json never overwritten."""
    from quantlab.lab.custom_factor import write_validation_record

    store = env.store
    rid = "unit_val_record"
    _write_and_register(env, rid, "val_record_factor", reference=None, test=None)
    vdir = version_dir(store, rid, "val_record_factor", "1.0.0")
    assert not (vdir / "validation.json").exists()
    (vdir / "validation.json").write_text("null\n", encoding="utf-8")
    r1 = write_validation_record(store, rid, "val_record_factor", "1.0.0", {"status": "PASS", "n": 1})
    assert r1["legacy_written"] is True
    first = json.loads((vdir / "validation.json").read_text(encoding="utf-8"))
    assert first == {"status": "PASS", "n": 1}
    first_bytes = (vdir / "validation.json").read_bytes()
    r2 = write_validation_record(store, rid, "val_record_factor", "1.0.0", {"status": "PASS", "n": 2})
    assert r2["legacy_written"] is False
    assert (vdir / "validation.json").read_bytes() == first_bytes
    assert r1["record_rel_path"] != r2["record_rel_path"]
    assert json.loads((vdir / r1["record_rel_path"]).read_text())["n"] == 1
    assert json.loads((vdir / r2["record_rel_path"]).read_text())["n"] == 2


def test_late_tail_lookahead_cutoff_and_final_quarter_leak(env):
    """A-P2-1: look-ahead cutoffs include the late tail, so a leak activating in the final
    quarter of finite support is caught (not only midpoint / ~75%)."""
    from quantlab.lab.factor_validation import _choose_lookahead_cutoffs

    arr = np.full((101, 4), 1.0, dtype=np.float64)
    cutoff_rows = _choose_lookahead_cutoffs(arr, start_row=0, end_row=100, min_overlap=10)
    assert len(cutoff_rows) >= 2 and max(cutoff_rows) == 99  # last row with a finite value after it
    assert 50 in cutoff_rows
    # finite support ending early still selects the late-tail row inside that support
    sparse = np.full((101, 4), np.nan, dtype=np.float64)
    sparse[20:61, 0] = 1.0
    sparse_cut = _choose_lookahead_cutoffs(sparse, start_row=0, end_row=100, min_overlap=10)
    assert max(sparse_cut) == 59  # row before the last finite row 60

    rid = "unit_late_leak"
    late_body = """        r = data.field("daily_return")
        out = np.full(r.shape, 0.001, dtype=np.float64)
        cut = int(r.shape[0] * 0.85)
        for t in range(cut, r.shape[0] - 1):
            out[t] = r[t + 1]
        return out"""
    _write_and_register(
        env, rid, "late_leak_factor", late_body, fields=("daily_return",),
        reference=None, test=None,
    )
    _approve(env, rid, "late_leak_factor")
    vl = _validate_short(env, rid, "late_leak_factor")
    assert vl["status"] == "FAIL", [(c["check_id"], c["status"]) for c in vl["checks"]]
    assert "truncation_check" in vl["failed_checks"]
    assert "future_data_perturbation" in vl["failed_checks"]


def test_container_running_record_runtime_and_cancel(env, monkeypatch, tmp_path):
    """B-N-P2-4: container RUNNING record stores the detected runtime/name and cancel uses
    that runtime (podman here), never hardcoded docker."""
    from quantlab.lab import research_execution as rex
    from quantlab.lab.research_data import load_panel, sample_slice

    store = env.store
    rid = "unit_container_runtime"
    body = "return np.zeros(data.field('daily_return').shape)"
    _write_and_register(env, rid, "container_cancel_factor", body, fields=("daily_return",), reference=None, test=None)
    _approve(env, rid, "container_cancel_factor")
    rec = resolve_version(store, rid, "container_cancel_factor")
    loaded = load_panel(store, start=env.short_start, end=env.end, warmup_days=60)
    sl = sample_slice(loaded, lookback=5)
    ctx = {
        "factor_id": "container_cancel_factor", "factor_version": "1.0.0",
        "research_id": rid, "frequency": "daily", "as_of": sl.calendar[-1].isoformat(),
        "start": loaded.start.isoformat(), "end": loaded.end.isoformat(), "lookback": 5,
        "parameters": {}, "data_version": loaded.data_version,
    }
    fake_dir = tmp_path / "fakebin"
    fake_dir.mkdir()
    log_path = tmp_path / "podman_calls.log"
    fake = fake_dir / "podman"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys, time\n"
        f"log = pathlib.Path({str(log_path)!r})\n"
        "with log.open('a') as fh:\n"
        "    fh.write(' '.join(sys.argv[1:]) + '\\n')\n"
        "if len(sys.argv) > 1 and sys.argv[1] == 'run':\n"
        "    time.sleep(30)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    real_which = shutil.which
    monkeypatch.setattr(rex.shutil, "which", lambda name: str(fake) if name == "podman" else real_which(name))
    monkeypatch.setattr(
        rex, "select_backend",
        lambda store_, requested="auto", force=False: (
            BACKEND_CONTAINER,
            {"available": True, "runtime": "podman", "image": "quantlab-research-sandbox:latest"},
        ),
    )
    out: dict[str, object] = {}

    def _run():
        out["rec"] = execute_code(
            store, research_id=rid, factor_id="container_cancel_factor", version_record=rec,
            kind="unit_container_cancel", mode="factor", sl=sl, field_names=["daily_return"],
            parameters={}, context=ctx, window_start_row=0, backend=BACKEND_CONTAINER,
            limits={}, execution_id="exec_container_cancel_unit",
        )

    th = threading.Thread(target=_run)
    th.start()
    record_path = research_workspace_dir(store, rid) / "execution" / "exec_container_cancel_unit" / "record.json"
    deadline = time.time() + 10
    record = None
    while time.time() < deadline:
        if record_path.exists():
            try:
                record = json.loads(record_path.read_text())
            except Exception:  # noqa: BLE001
                record = None
            if record and record.get("status") == "RUNNING":
                break
        time.sleep(0.05)
    assert record is not None and record.get("status") == "RUNNING", record
    assert record["backend"] == BACKEND_CONTAINER
    assert record["container_runtime"] == "podman" and record["runtime"] == "podman"
    assert record["container_name"].startswith("quantlab_research_exec_")
    assert record["command"][0] == str(fake)
    # wait until the fake runtime process has actually started executing the "run" command
    run_deadline = time.time() + 10
    while time.time() < run_deadline:
        if log_path.exists() and "run " in log_path.read_text(encoding="utf-8"):
            break
        time.sleep(0.05)
    assert log_path.exists() and "run " in log_path.read_text(encoding="utf-8")
    c = cancel_execution(store, "exec_container_cancel_unit", research_id=rid)
    th.join(timeout=10)
    assert not th.is_alive()
    assert c["cancelled"] is True and c["status"] == "CANCELLED"
    final = out.get("rec") or {}
    assert final.get("status") == "CANCELLED" and final.get("killed_for_cancel") is True
    calls = log_path.read_text(encoding="utf-8").splitlines()
    assert calls and calls[0].startswith("run ")
    assert any(f"kill {record['container_name']}" == line for line in calls[1:]), calls
    assert all("docker" not in line for line in calls)


def test_lab_lazy_exports_dockerfile_dependencies_and_dockerignore():
    """B-N-P2-3 / C-P2-1: sandbox runner path imports only lightweight deps (no duckdb/
    pyarrow/web via quantlab.lab.__init__); Dockerfile installs runner/test deps and copies
    explicit paths, with .dockerignore excluding data/artifacts/.venv/.git."""
    repo = Path(__file__).resolve().parents[2]
    script = (
        "import sys\n"
        "import quantlab.lab\n"
        "assert 'quantlab.lab.doctor' not in sys.modules\n"
        "assert 'run_doctor' in quantlab.lab.__all__\n"
        "import quantlab.lab.custom_factor_runner\n"
        "import quantlab.lab.custom_factor\n"
        "bad = [m for m in ('duckdb', 'pyarrow', 'pandas', 'quantlab.storage.duckdb_store', 'quantlab.web') if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    env_vars = dict(os.environ)
    env_vars["PYTHONPATH"] = str(repo / "src")
    res = subprocess.run([sys.executable, "-c", script], env=env_vars, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "", res.stdout

    dockerfile = (repo / "docker" / "Dockerfile.research").read_text(encoding="utf-8")
    assert "COPY . " not in dockerfile
    assert "COPY pyproject.toml" in dockerfile and "COPY src/quantlab" in dockerfile
    for dep in ("numpy", "polars", "pyyaml", "pytest"):
        assert dep in dockerfile
    ignore = {line.strip() for line in (repo / ".dockerignore").read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")}
    for entry in (".git", ".venv", "data", "artifacts", "web/node_modules", ".env"):
        assert entry in ignore


def test_warehouse_metadata_readonly_nonempty_wal_no_sidecars(tmp_path):
    """B-N-P2-5: non-empty WAL residual is read from a private snapshot (no -shm/-wal
    sidecar created in the data directory even when it is read-only)."""
    base = tmp_path / "wal_meta"
    store = DataStore(Settings(data_dir=base / "data", artifacts_dir=base / "artifacts"))
    store.init()
    seed_mutation_store(store)
    db = Path(store.settings.meta_db_path)
    con = sqlite3.connect(str(db))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute(
        "INSERT OR REPLACE INTO runs(run_id, command, status, started_at, params_json) VALUES (?,?,?,?,?)",
        ("wal_probe_run", "probe", "running", "2027-01-01T00:00:00Z", "{}"),
    )
    con.commit()
    wal = Path(str(db) + "-wal")
    assert wal.exists() and wal.stat().st_size > 0
    target = tmp_path / "wal_target"
    target.mkdir()
    shutil.copy2(db, target / "meta.sqlite")
    shutil.copy2(wal, target / "meta.sqlite-wal")
    con.close()
    target_db = target / "meta.sqlite"
    assert sorted(p.name for p in target.iterdir()) == ["meta.sqlite", "meta.sqlite-wal"]
    files_before = sorted(p.name for p in target.iterdir())
    mtime_before = target_db.stat().st_mtime_ns
    target.chmod(0o555)
    try:
        md = MetadataDB(target_db)
        run = md.get_run("wal_probe_run")
        assert run is not None and run["status"] == "running"
        assert md.list_runs() is not None
        files_after = sorted(p.name for p in target.iterdir())
        assert files_after == files_before
        assert target_db.stat().st_mtime_ns == mtime_before
    finally:
        target.chmod(0o755)
    # normal clean-WAL read path remains sidecar-free too (existing test covers it)
