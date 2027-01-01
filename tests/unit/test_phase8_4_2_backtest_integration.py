"""Phase 8.4.2 custom Python factor -> generic portfolio backtest integration tests.

Synthetic TEST DATA only.  Verifies: evaluate -> validate -> portfolio backtest
(universe/PIT, neutralization, transaction costs, benchmarks incl. CSI500 and
random control, robustness sweeps) -> immutable experiment records -> report ->
experiment/study reproduction (cache + full factor-and-engine recomputation).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from quantlab.config import Settings
from quantlab.engine import external_factors as extf
from quantlab.engine import registry as ereg
from quantlab.lab.backtest_tools import run_backtest
from quantlab.lab.custom_factor import FactorAssetError, resolve_version, version_dir
from quantlab.lab.custom_factor_backtest import resolve_external_factor_for_backtest
from quantlab.lab.custom_factor_tools import (
    create_workspace,
    init_factor,
    register,
    reproduce_factor,
    run_custom_factor,
    run_factor_test,
)
from quantlab.lab.experiment_tools import (
    list_experiment_records,
    reproduce_experiment_record,
)
from quantlab.lab.factor_validation import validate_factor
from quantlab.lab.research_data import load_panel
from quantlab.lab.research_execution import approvals_path, record_approval
from quantlab.lab.workspace import research_workspace_dir
from quantlab.storage.store import DataStore
from tests.phase41_helpers import seed_mutation_store

FACTOR_CODE = '''from __future__ import annotations

import numpy as np

from quantlab.lab.custom_factor import CustomFactor, FactorContext, FactorData


class Factor(CustomFactor):
    factor_id = "bt_illiq"
    factor_name = "BT synthetic illiq"
    factor_version = "1.0.0"
    description = "Synthetic TEST DATA mean abs return per scaled amount"
    mathematical_definition = "rolling_mean(|daily_return| / (amount/1e8), window)"
    required_fields = ("daily_return", "amount")
    lookback = 5
    frequency = "daily"
    parameters = {"window": 5}
    direction = "higher_is_better"
    source_type = "AGENT_GENERATED"
    source_reference = "unit-backtest-test"
    author_type = "agent"

    def validate_parameters(self, parameters):
        p = dict(self.parameters)
        p.update(parameters or {})
        w = int(p.get("window", 5))
        if w < 1:
            raise ValueError("window must be >= 1")
        p["window"] = w
        return p

    def compute(self, data: FactorData, context: FactorContext):
        w = int(context.parameters.get("window", 5))
        r = data.field("daily_return")
        a = data.field("amount")
        with np.errstate(divide="ignore", invalid="ignore"):
            x = np.abs(r) / (a / 1e8)
        n, m = r.shape
        out = np.full((n, m), np.nan, dtype=np.float64)
        for t in range(w - 1, n):
            win = x[t - w + 1 : t + 1]
            cnt = np.isfinite(win).sum(axis=0)
            with np.errstate(invalid="ignore"):
                mean = np.nansum(win, axis=0) / np.where(cnt > 0, cnt, np.nan)
            out[t] = np.where(cnt >= max(1, w // 2), mean, np.nan)
        return out
'''

REFERENCE_CODE = '''from __future__ import annotations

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

TEST_CODE = '''import numpy as np

from factor import Factor
from quantlab.lab.custom_factor import FactorContext, FactorData


def test_contract():
    f = Factor()
    n, m = 10, 2
    data = FactorData(
        calendar=tuple(f"2024-01-{i + 1:02d}" for i in range(n)), symbols=("A", "B"),
        fields={"daily_return": np.full((n, m), 0.01), "amount": np.full((n, m), 1e8)},
        eligible=np.ones((n, m), dtype=bool), window_start_row=0,
        parameters={"window": 5}, data_version="synthetic_test",
    )
    ctx = FactorContext(
        factor_id="x", factor_version="1.0.0", research_id="t", frequency="daily",
        as_of=data.calendar[-1], start=data.calendar[0], end=data.calendar[-1], lookback=5,
        parameters={"window": 5}, data_version="synthetic_test", warmup_rows=0, window_start_row=0,
    )
    out = f.compute(data, ctx)
    assert out.shape == (n, m)
'''

EXPECTED_ROBUSTNESS = [
    {"parameter": "portfolio.top_n", "values": [3]},
    {"parameter": "portfolio.rebalance", "values": ["monthly"]},
]


@pytest.fixture(scope="module")
def bt_env(tmp_path_factory):
    base = tmp_path_factory.mktemp("p842bt")
    store = DataStore(Settings(data_dir=base / "data", artifacts_dir=base / "artifacts"))
    store.init()
    prov = seed_mutation_store(store)
    rid = "unit_custom_bt"
    start, end = prov.dates[-160].isoformat(), prov.dates[-1].isoformat()
    create_workspace(store, rid, question="Synthetic TEST DATA backtest question?", hypothesis="H1 synthetic relation")
    res = init_factor(
        store, rid, "bt_illiq", description="Synthetic TEST DATA mean abs return per scaled amount",
        formula="rolling_mean(|daily_return| / (amount/1e8), window)", required_fields=["daily_return", "amount"],
        lookback=5, parameters={"window": 5}, source_type="AGENT_GENERATED",
        source_reference="unit-backtest-test", hypothesis="H1 synthetic",
    )
    fdir = Path(res["factor_dir"])
    ws = research_workspace_dir(store, rid)
    (fdir / "factor.py").write_text(FACTOR_CODE, encoding="utf-8")
    (ws / "tests" / "reference.py").write_text(REFERENCE_CODE, encoding="utf-8")
    (ws / "tests" / "test_factor.py").write_text(TEST_CODE, encoding="utf-8")
    reg = register(store, rid, "bt_illiq")
    approval = record_approval(
        store, research_id=rid, factor_id="bt_illiq", version="1.0.0",
        approver="unit-reviewer", review_hash="b" * 64, notes="synthetic unit test review",
    )
    tf = run_factor_test(store, rid, "bt_illiq")
    assert tf["status"] == "PASS", tf
    val = validate_factor(
        store, research_id=rid, factor_id="bt_illiq", start=start, end=end,
        warmup_days=120, horizon=5, frequency="weekly",
    )
    assert val["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in val["checks"] if c["status"] == "FAIL"]
    fr = run_custom_factor(
        store, rid, "bt_illiq", start=start, end=end, horizon=5, decay_horizons=[5],
        frequency="weekly", min_names=10, warmup_days=120,
    )
    assert fr["lifecycle_updated_to_researched"] is True
    assert fr["artifacts"]["values_parquet"] and Path(fr["artifacts"]["values_parquet"]).exists()
    return {
        "store": store, "prov": prov, "rid": rid, "fid": "bt_illiq", "start": start, "end": end,
        "reg": reg, "approval": approval, "factor_run": fr,
    }


def test_backtest_full_flow_report_experiments_and_full_reproduce(bt_env):
    store = bt_env["store"]
    rid, fid, start, end = bt_env["rid"], bt_env["fid"], bt_env["start"], bt_env["end"]
    rec = resolve_version(store, rid, fid)
    bt = run_backtest(
        store, custom_factor=True, factor_id=fid, factor_research_id=rid, research_id=rid,
        start=start, end=end, horizon=5, top_n=5, rebalance="weekly", max_weight=0.25,
        min_listing_days=250, warmup_days=400, neutralize=["industry"], attribution=False,
        robustness=EXPECTED_ROBUSTNESS, seed=0,
    )
    assert bt["status"] == "COMPLETED", bt.get("error")
    assert bt["custom_factor"] is True
    assert bt["factor_id"] == fid and bt["factor_version"] == "1.0.0"
    assert bt["factor_research_id"] == rid
    assert bt["factor_run_id"] == bt_env["factor_run"]["run_id"]
    ext_ref = bt["external_factor"]
    assert ext_ref["code_hash"] == rec["code_hash"] and ext_ref["content_hash"] == rec["content_hash"]
    assert ext_ref["metadata_hash"] == rec["metadata_hash"]
    assert ext_ref["factor_run_id"] == bt_env["factor_run"]["run_id"]
    assert ext_ref["data_version"] == bt["data_version"]
    assert ext_ref["as_of"] == end and ext_ref["computed_at"]
    assert ext_ref["definition_type"] == "python" and ext_ref["source_type"] == "AGENT_GENERATED"
    assert ext_ref["approved"] is True and ext_ref["approval_id"] == bt_env["approval"]["approval_id"]
    assert ext_ref["validation_status"] == "PASS"
    assert ext_ref["lookahead"] == {"truncation_check": "PASS", "future_data_perturbation": "PASS"}
    assert len(ext_ref["values_sha256"]) == 64 and len(ext_ref["validation_evidence_sha256"]) == 64
    assert bt["backtest_engine"].startswith("Research Spec V2 generic portfolio engine")
    assert bt["n_experiments"] == 3 and bt["ingested_experiments"] == 3
    assert bt["headline_metrics"]["cumulative_return"] is not None
    assert bt["headline_metrics"]["sharpe"] is not None

    # report artifacts and provenance
    rep_json = Path(bt["artifacts"]["report_json"])
    rep_md = Path(bt["artifacts"]["report_markdown"])
    rep_html = Path(bt["artifacts"]["report_html"])
    assert rep_json.exists() and rep_md.exists() and rep_html.exists()
    report = json.loads(rep_json.read_text(encoding="utf-8"))
    prov = report["external_factor_provenance"]
    assert prov and prov[0]["factor_id"] == fid and prov[0]["values_sha256"] == ext_ref["values_sha256"]
    assert prov[0]["data_version"] == bt["data_version"] and prov[0]["as_of"] == end
    assert prov[0]["validation_status"] == "PASS"
    assert "external_factor_provenance" in report["experiment_design"]
    assert "external_factor_provenance" in rep_md.read_text(encoding="utf-8")
    # benchmarks (EW, CSI500 index, random control) + costs + robustness + neutralization
    bv = report["benchmark_validity"]
    assert "theoretical_equal_weight" in bv and "random_top_n" in bv
    assert "csi500" in (bv.get("indices") or {})
    assert (bv["random_top_n"]["full"] if "full" in bv["random_top_n"] else list(bv["random_top_n"].values())[0]) is not None
    tc = report["trading_cost"]["baseline"]
    assert tc["total_costs"] > 0 and tc["total_commission"] is not None
    assert tc["total_stamp_duty"] is not None and tc["total_slippage_cost"] is not None
    assert tc["total_transfer_fee"] is not None
    assert tc["components_available"] is True
    rb_rows = report["robustness"]["table"]["rows"]
    assert len(rb_rows) == 3
    names = {r[0] for r in rb_rows}
    assert {"baseline", "portfolio_top_n_3", "portfolio_rebalance_monthly"} <= names
    assert "signal_neutralized" in report["factor_analysis"]["rank_ic_table"]
    # saved spec keeps universe/PIT/neutralization/robustness + external lineage
    import yaml

    spec_saved = yaml.safe_load(Path(bt["artifacts"]["config"]).read_text(encoding="utf-8"))
    sp = spec_saved["spec"]
    assert sp["universe"]["min_listing_days"] == 250 and sp["universe"]["exclude_st"] is True
    assert any(t["op"] == "neutralize" and t.get("include_industry") is True for t in sp["transformations"])
    assert sp["costs"]["commission_rate"] > 0 and sp["costs"]["slippage_bps"] > 0
    assert len(sp["robustness"]) == 2
    feat_ext = sp["features"]["signal"]["external_factor"]
    assert feat_ext["factor_id"] == fid and feat_ext["values_sha256"] == ext_ref["values_sha256"]
    assert feat_ext["factor_run_id"] == bt_env["factor_run"]["run_id"]

    # immutable experiment records include factor lineage (backtest experiments, not the factor run experiment)
    records = list_experiment_records(store, research_id=rid)
    bt_records = [r for r in records if r.get("study_id") == rid and r.get("experiment_name") in names]
    assert len(bt_records) == 3
    for r in bt_records:
        assert r["factor_id"] == fid and r["factor_version"] == "1.0.0"
        assert r["factor_research_id"] == rid
        assert r["factor_code_hash"] == rec["code_hash"]
        assert r["factor_content_hash"] == rec["content_hash"]
        assert r["factor_values_sha256"] == ext_ref["values_sha256"]
        assert r["factor_run_id"] == bt_env["factor_run"]["run_id"]
        assert r["factor_definition_type"] == "python"
        assert r["factor_definition"]["external_factor_provenance"][0]["factor_id"] == fid
        assert r["metrics"].get("cumulative_return") is not None
    # immutable: overwriting a completed backtest experiment record is refused
    from quantlab.lab.experiment_tools import create_experiment

    with pytest.raises(ValueError):
        create_experiment(store, rid, experiment_id=bt_records[0]["experiment_id"], name="different", payload={"metrics": {"x": 1}})

    # factor inspect now includes backtest experiments + lineage
    from quantlab.lab.custom_factor import inspect_factor

    insp = inspect_factor(store, rid, fid)
    exp_ids = {e["experiment_id"] for e in insp["experiments"]}
    assert {r["experiment_id"] for r in bt_records} <= exp_ids
    assert insp["latest_metrics"] is not None

    # cache verification (hash-verified frozen values, engine caches; no factor code recompute)
    cache = ereg.reproduce_research(store, rid, mode="cache_verification")
    assert cache["classification"] == "IDENTICAL", cache
    assert cache.get("external_factor_recomputation") is False

    # full reproduction: approved factor code recomputed + engine re-executed in isolated dir
    vdir = version_dir(store, rid, fid, "1.0.0")
    reproduct_before = (vdir / "reproductions.json").read_text(encoding="utf-8") if (vdir / "reproductions.json").exists() else None
    baseline_report_bytes = rep_json.read_bytes()
    t0 = __import__("time").time()
    full = ereg.reproduce_research(store, rid, mode="full")
    assert full["classification"] in ("IDENTICAL", "NUMERICALLY_EQUIVALENT"), full
    assert full["identical"] is (full["classification"] == "IDENTICAL")
    ext_rep = full["external_factor_reproduction"]
    assert ext_rep["classification"] == "IDENTICAL"
    assert ext_rep["recomputation_performed"] is True
    feat_rep = ext_rep["features"][0]
    assert feat_rep["factor_id"] == fid and feat_rep["classification"] == "IDENTICAL"
    assert feat_rep["execution"] and feat_rep["execution"].get("status") == "SUCCEEDED"
    assert feat_rep["code_hash"] == rec["code_hash"]
    assert Path(full["reproduced_dir"]).resolve() != (Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid).resolve()
    assert rep_json.read_bytes() == baseline_report_bytes  # baseline never overwritten
    after_repro = (vdir / "reproductions.json").read_text(encoding="utf-8") if (vdir / "reproductions.json").exists() else None
    if reproduct_before is None:
        # factor-level reproduction history was not mutated by the study full reproduction
        assert after_repro is None
    else:
        assert after_repro == reproduct_before
    assert __import__("time").time() - t0 < 120

    # experiment-level reproduction routes through the registered study
    exp_rep = reproduce_experiment_record(store, bt_records[0]["experiment_id"], mode="cache_verification")
    assert exp_rep["classification"] == "IDENTICAL" and exp_rep["study_linked"] is True
    assert exp_rep["recomputation_performed"] is True


def test_backtest_preflight_rejects_unvalidated_missing_tampered_and_pit_violations(bt_env):
    store = bt_env["store"]
    rid, start, end = bt_env["rid"], bt_env["start"], bt_env["end"]
    dv = store.compute_data_version(record=False)
    ext = resolve_external_factor_for_backtest(
        store, factor_research_id=rid, factor_id="bt_illiq", factor_version="1.0.0",
        factor_run_id=bt_env["factor_run"]["run_id"], start=start, end=end, data_version=dv,
    )["external"]

    # unvalidated factor refused: init/register only (fast, no approval/validation)
    rid2 = "unit_custom_bt_unvalidated"
    create_workspace(store, rid2)
    res = init_factor(
        store, rid2, "unvalidated_factor", description="Synthetic TEST DATA unvalidated",
        formula="x", required_fields=["daily_return"], lookback=5, parameters={},
        source_type="AGENT_GENERATED",
    )
    (Path(res["factor_dir"]) / "factor.py").write_text(
        FACTOR_CODE.replace("bt_illiq", "unvalidated_factor").replace('"window": 5', "{}").replace(
            "required_fields = (\"daily_return\", \"amount\")", "required_fields = (\"daily_return\",)"
        ),
        encoding="utf-8",
    )
    register(store, rid2, "unvalidated_factor")
    with pytest.raises(FactorAssetError) as e_unval:
        run_backtest(
            store, custom_factor=True, factor_id="unvalidated_factor", factor_research_id=rid2,
            research_id=rid2, start=start, end=end, top_n=5, max_weight=0.25, attribution=False,
        )
    assert e_unval.value.code == "E_FACTOR_NOT_VALIDATED"

    # unknown factor / missing --factor-id / zero run id
    with pytest.raises(FactorAssetError) as e_missing:
        run_backtest(
            store, custom_factor=True, factor_id="no_such_factor", factor_research_id=rid,
            research_id=rid, start=start, end=end,
        )
    assert e_missing.value.code == "E_FACTOR_NOT_REGISTERED"
    with pytest.raises(ValueError):
        run_backtest(store, custom_factor=True, factor_id=None, research_id=rid, start=start, end=end)
    with pytest.raises(FactorAssetError) as e_run:
        resolve_external_factor_for_backtest(
            store, factor_research_id=rid, factor_id="bt_illiq", factor_version="1.0.0",
            factor_run_id="run_does_not_exist", start=start, end=end, data_version=dv,
        )
    assert e_run.value.code == "E_FACTOR_VALUES_NOT_FOUND"

    # data version mismatch / period coverage rejected
    with pytest.raises(extf.ExternalFactorError) as e_dv:
        extf.verify_external_artifacts(ext, data_version="dv_wrong", start=start, end=end)
    assert e_dv.value.code == "E_DATA_VERSION_MISMATCH"
    later = "2099-12-31"
    with pytest.raises(extf.ExternalFactorError) as e_cov:
        extf.verify_external_artifacts(ext, data_version=dv, start=start, end=later)
    assert e_cov.value.code == "E_EXTERNAL_FACTOR_COVERAGE"

    # tampered frozen values / meta / validation evidence detected via hash verification
    tmp = Path(bt_env["store"].settings.data_dir).parent / "tamper_copies"
    tmp.mkdir(parents=True, exist_ok=True)
    for field_path, field_sha, label in (
        ("values_path", "values_sha256", "values"),
        ("values_meta_path", "values_meta_sha256", "meta"),
        ("validation_evidence_path", "validation_evidence_sha256", "validation"),
    ):
        src = Path(ext[field_path])
        cp = tmp / f"{label}{src.suffix}"
        shutil.copyfile(src, cp)
        with cp.open("ab") as fh:
            fh.write(b"\n# tampered\n")
        bad = dict(ext)
        bad[field_path] = str(cp)
        with pytest.raises(extf.ExternalFactorError) as e_t:
            extf.verify_external_artifacts(bad, data_version=dv, start=start, end=end)
        assert e_t.value.code == "E_EXTERNAL_FACTOR_PROVENANCE", label
        # keep the original recorded sha: hash mismatch must be detected
        _ = field_sha

    # PIT boundary: loaded dense values are masked to NaN after spec end (label-buffer rows)
    end_early = bt_env["prov"].dates[-10].isoformat()
    loaded = load_panel(store, start=start, end=end_early, warmup_days=60)
    dense, prov = extf.load_external_dense(ext, loaded.panel, start_date=start, end_date=end_early)
    assert dense.shape == (loaded.panel.n_days, loaded.panel.n_syms)
    after_end = np.array([d > __import__("datetime").date.fromisoformat(end_early) for d in loaded.panel.calendar])
    assert after_end.any() and np.isfinite(dense[after_end]).sum() == 0
    in_win = np.array([__import__("datetime").date.fromisoformat(start) <= d <= __import__("datetime").date.fromisoformat(end_early) for d in loaded.panel.calendar])
    assert np.isfinite(dense[in_win]).sum() > 0
    assert "masked to NaN after spec end" in prov["pit_boundary"]
    assert prov["code_hash"] == ext["code_hash"] and prov["values_sha256"] == ext["values_sha256"]
    assert prov["truncation_check"] == "PASS" and prov["future_data_perturbation"] == "PASS"

    # full reproduction requires the approved code: removing approvals makes recompute FAIL honestly
    approvals_file = approvals_path(store)
    backup = approvals_file.read_bytes()
    try:
        approvals_file.write_text("[]\n", encoding="utf-8")
        full = ereg.reproduce_research(store, rid, mode="full")
        assert full["classification"] == "FAILED"
        assert full["external_factor_reproduction"]["classification"] == "FAILED"
        feat = full["external_factor_reproduction"]["features"][0]
        assert feat["classification"] == "APPROVAL_REQUIRED"
        assert "approval" in (feat.get("error") or "").lower()
    finally:
        approvals_file.write_bytes(backup)

    # reproduce_factor on the factor itself remains IDENTICAL and records evidence
    rp = reproduce_factor(store, rid, "bt_illiq", run_id=bt_env["factor_run"]["run_id"])
    assert rp["classification"] == "IDENTICAL" and rp["recomputation_performed"] is True

def test_builtin_duplicate_factor_is_nonblocking_and_recorded_in_backtest_lineage(bt_env):
    """A built-in replica (e.g. exact built-in duplicate) validates PASS with a non-blocking
    duplicate WARN/evidence; critical failures still FAIL; backtest lineage/report/experiments
    retain the validation warnings and duplicate evidence."""
    store = bt_env["store"]
    start, end = bt_env["start"], bt_env["end"]
    rid = "unit_dup_bt"
    fid = "dup_momentum_20"
    create_workspace(store, rid, question="Synthetic TEST DATA duplicate disclosure?", hypothesis="H1 synthetic")
    res = init_factor(
        store, rid, fid, definition_type="expression",
        description="Synthetic TEST DATA reimplementation of built-in momentum_20",
        formula='existing_factor(factor="momentum_20")', required_fields=["daily_return"],
        lookback=20, parameters={}, source_type="EXPRESSION",
        expression='existing_factor(factor="momentum_20")', hypothesis="H1 synthetic",
    )
    assert res["metadata"]["definition_type"] == "expression"
    reg = register(store, rid, fid)
    assert reg["created"] is True
    val = validate_factor(
        store, research_id=rid, factor_id=fid, start=start, end=end,
        warmup_days=120, horizon=5, frequency="weekly",
    )
    assert val["status"] == "PASS", [(c["check_id"], c["status"], c["detail"]) for c in val["checks"] if c["status"] == "FAIL"]
    assert val["failed_checks"] == []
    assert "duplicate_factor" in val["warning_checks"]
    dup = {c["check_id"]: c for c in val["checks"]}["duplicate_factor"]
    assert dup["status"] == "WARN" and dup["critical"] is False
    assert dup["evidence"]["blocking"] is False
    assert "momentum_20" in (dup["evidence"]["matched_factors"] or [])
    assert any(c["factor_id"] == "momentum_20" and c["exact_match"] for c in dup["evidence"]["correlations"])
    assert val["duplicate_factor_evidence"]["status"] == "WARN"
    assert "momentum_20" in val["duplicate_factor_evidence"]["matched_factors"]
    assert any("duplicate_factor" in w for w in val["warnings"])
    rec = resolve_version(store, rid, fid)
    assert rec["validation_status"] == "PASS" and rec["lifecycle_status"] == "VALIDATED"
    val_disk = json.loads((version_dir(store, rid, fid, "1.0.0") / "validation.json").read_text(encoding="utf-8"))
    assert val_disk["status"] == "PASS" and val_disk["failed_checks"] == []
    assert val_disk["duplicate_factor_evidence"]["blocking"] is False
    assert any("duplicate_factor" in w for w in val_disk["warnings"])

    fr = run_custom_factor(
        store, rid, fid, start=start, end=end, horizon=5, decay_horizons=[5],
        frequency="weekly", min_names=10, warmup_days=120,
    )
    assert fr["lifecycle_updated_to_researched"] is True
    bt = run_backtest(
        store, custom_factor=True, factor_id=fid, factor_research_id=rid, research_id=rid,
        start=start, end=end, horizon=5, top_n=5, rebalance="weekly", max_weight=0.25,
        min_listing_days=250, warmup_days=400, attribution=False,
    )
    assert bt["status"] == "COMPLETED", bt.get("error")
    ext = bt["external_factor"]
    assert ext["validation_status"] == "PASS"
    assert ext["duplicate_factor_evidence"]["status"] == "WARN"
    assert "momentum_20" in ext["duplicate_factor_evidence"]["matched_factors"]
    assert ext["duplicate_factor_evidence"]["blocking"] is False
    assert any("duplicate_factor" in w for w in (ext.get("validation_warnings") or []))
    report = json.loads(Path(bt["artifacts"]["report_json"]).read_text(encoding="utf-8"))
    prov = report["external_factor_provenance"][0]
    assert prov["validation_status"] == "PASS"
    assert prov["duplicate_factor_evidence"]["status"] == "WARN"
    assert "momentum_20" in prov["duplicate_factor_evidence"]["matched_factors"]
    assert any("duplicate_factor" in w for w in (prov.get("validation_warnings") or []))
    import yaml

    spec_saved = yaml.safe_load(Path(bt["artifacts"]["config"]).read_text(encoding="utf-8"))
    saved_ext = spec_saved["spec"]["features"]["signal"]["external_factor"]
    assert saved_ext["duplicate_factor_evidence"]["blocking"] is False
    assert saved_ext["validation_warnings"]
    records = list_experiment_records(store, research_id=rid)
    bt_records = [r for r in records if r.get("study_id") == rid and r.get("factor_id") == fid and r.get("factor_run_id")]
    assert bt_records
    for r in bt_records:
        assert r["factor_validation_warnings"]
        assert r["factor_duplicate_factor_evidence"]["status"] == "WARN"
        assert "momentum_20" in r["factor_duplicate_factor_evidence"]["matched_factors"]
        assert r["factor_definition"]["external_factor_provenance"][0]["duplicate_factor_evidence"]["blocking"] is False

