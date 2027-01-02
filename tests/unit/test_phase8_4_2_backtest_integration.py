"""Phase 8.4.2 custom Python factor -> generic portfolio backtest integration tests.

Synthetic TEST DATA only.  Verifies: evaluate -> validate -> portfolio backtest
(universe/PIT, neutralization, transaction costs, benchmarks incl. CSI500 and
random control, robustness sweeps) -> immutable experiment records -> report ->
experiment/study reproduction (cache + full factor-and-engine recomputation).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml

from quantlab import schemas
from quantlab.config import Settings
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.engine import external_factors as extf
from quantlab.engine import registry as ereg
from quantlab.lab.backtest_tools import run_backtest
from quantlab.lab.custom_factor import FactorAssetError, resolve_version, version_dir
from quantlab.lab.custom_factor_backtest import (
    prepare_full_reproduction,
    resolve_external_factor_for_backtest,
)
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
from quantlab.providers.base import FetchResult, SourceCall
from quantlab.storage.store import DataStore
from tests.phase41_helpers import MutationSyntheticProvider, seed_mutation_store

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


class _ShareCapitalSyntheticProvider(MutationSyntheticProvider):
    """Synthetic TEST DATA share_capital dataset (points per symbol) for cap neutralization tests."""

    def get_share_capital(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        row = {
            "symbol": symbol,
            "effective_date": dt.date(2010, 1, 4),
            "announcement_date": dt.date(2010, 1, 4),
            "available_date": dt.date(2010, 1, 4),
            "total_shares": 1.0e9,
            "float_shares": 8.0e8,
            "free_float_shares": None,
            "change_reason": "synthetic_test",
            "source": "synthetic_test:share_capital",
            "retrieved_at": "2026-01-01T00:00:00Z",
            "is_estimated": True,
        }
        df = schemas.normalize_frame(pl.DataFrame([row]), schemas.SPECS["share_capital"])
        call = SourceCall(
            dataset="share_capital", function="synthetic_test", params={"symbol": symbol},
            fetched_at="2026-01-01T00:00:00+00:00", status="ok", rows=1, latency_s=0.001,
        )
        return FetchResult(dataset="share_capital", standard=df, calls=[call])


def _seed_synthetic_share_capital(store: DataStore, prov: MutationSyntheticProvider) -> None:
    sc_prov = _ShareCapitalSyntheticProvider()
    run_sync(
        store, sc_prov,
        SyncOptions(
            datasets=["share_capital"], stock_symbols=list(prov.symbols),
            start=prov.dates[0], end=prov.dates[-1],
        ),
        today_fn=lambda: prov.today,
    )


@pytest.fixture(scope="module")
def bt_env(tmp_path_factory):
    base = tmp_path_factory.mktemp("p842bt")
    store = DataStore(Settings(data_dir=base / "data", artifacts_dir=base / "artifacts"))
    store.init()
    prov = seed_mutation_store(store)
    _seed_synthetic_share_capital(store, prov)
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


def _ensure_base_study(store, bt_env):
    """Ensure the base custom-factor study exists so tests are order-independent standalone."""
    rid = bt_env["rid"]
    if ereg.get_spec_record(store, rid) is not None:
        return
    bt = run_backtest(
        store, custom_factor=True, factor_id=bt_env["fid"], factor_research_id=rid, research_id=rid,
        start=bt_env["start"], end=bt_env["end"], horizon=5, top_n=5, rebalance="weekly",
        max_weight=0.25, min_listing_days=250, warmup_days=400, neutralize=["industry"],
        attribution=False, robustness=EXPECTED_ROBUSTNESS, seed=0,
    )
    assert bt["status"] == "COMPLETED", bt.get("error")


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
    rep_md_text = rep_md.read_text(encoding="utf-8")
    rep_html_text = rep_html.read_text(encoding="utf-8")
    assert "external_factor_provenance" in rep_md_text
    definition = "Excess ann vs EW = 252 * mean(daily strategy return - daily EW return)"
    assert report["excess_return"]["definition"].startswith(definition)
    assert definition in rep_md_text and definition in rep_html_text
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
    _ensure_base_study(store, bt_env)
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

    # validation period must cover the backtest window
    earlier = bt_env["prov"].dates[-170].isoformat()
    with pytest.raises(FactorAssetError) as e_period:
        resolve_external_factor_for_backtest(
            store, factor_research_id=rid, factor_id="bt_illiq", factor_version="1.0.0",
            factor_run_id=bt_env["factor_run"]["run_id"], start=earlier, end=end, data_version=dv,
        )
    assert e_period.value.code == "E_FACTOR_NOT_VALIDATED"
    assert (e_period.value.detail or {}).get("reason") == "validation_period_does_not_cover_backtest_window"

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
        # current approval is required for python factors at backtest resolution too
        with pytest.raises(FactorAssetError) as e_appr:
            resolve_external_factor_for_backtest(
                store, factor_research_id=rid, factor_id="bt_illiq", factor_version="1.0.0",
                factor_run_id=bt_env["factor_run"]["run_id"], start=start, end=end, data_version=dv,
            )
        assert e_appr.value.code == "E_APPROVAL_REQUIRED"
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
    val_json_path = version_dir(store, rid, fid, "1.0.0") / "validation.json"
    val_json_bytes = val_json_path.read_bytes()
    val_disk = json.loads(val_json_path.read_text(encoding="utf-8"))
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

    # idempotent rerun of the identical registered study reuses immutable experiment records cleanly
    bt_rerun = run_backtest(
        store, custom_factor=True, factor_id=fid, factor_research_id=rid, research_id=rid,
        start=start, end=end, horizon=5, top_n=5, rebalance="weekly", max_weight=0.25,
        min_listing_days=250, warmup_days=400, attribution=False,
    )
    assert bt_rerun["status"] == "COMPLETED", bt_rerun.get("error")
    assert bt_rerun["ingested_experiments"] == 1
    ingestion = bt_rerun.get("experiment_ingestion") or {}
    assert not (ingestion.get("errors") or [])
    assert not any("already exists with different content" in str(w) for w in (bt_rerun.get("warnings") or []))
    assert not any("already exists with different content" in str(w) for w in (bt_rerun.get("warnings") or []))

    # re-validating the same immutable version writes a NEW immutable record; validation.json bytes are pinned
    val_again = validate_factor(
        store, research_id=rid, factor_id=fid, start=start, end=end,
        warmup_days=120, horizon=5, frequency="weekly",
    )
    assert val_again["status"] == "PASS" and val_again["persisted"] is True
    assert val_json_path.read_bytes() == val_json_bytes
    meta_after = json.loads((version_dir(store, rid, fid, "1.0.0") / "metadata.json").read_text(encoding="utf-8"))
    assert meta_after["validation_status"] == "PASS"
    assert len(meta_after["validation_history"]) == 2
    assert meta_after["latest_validation_record"] != "validation.json"
    # completed study still verifies and reproduces (cache + full) after re-validation
    cache2 = ereg.reproduce_research(store, rid, mode="cache_verification")
    assert cache2["classification"] == "IDENTICAL", cache2
    full2 = ereg.reproduce_research(store, rid, mode="full")
    assert full2["classification"] in ("IDENTICAL", "NUMERICALLY_EQUIVALENT"), full2
    assert "safe expression engine" in full2["external_factor_reproduction"]["method"]


def test_rejected_immutable_spec_does_not_mutate_working_config_or_artifacts(bt_env):
    """Defect 1 regression: a conflicting second lab backtest on the same research_id fails
    with E_SPEC_IMMUTABLE BEFORE writing/modifying the workspace config, registry spec or study
    artifacts; the rejected attempt is still recorded as a failed experiment."""
    store = bt_env["store"]
    start, end = bt_env["start"], bt_env["end"]
    rid = "unit_immutable_conflict"
    kwargs = dict(
        start=start, end=end, horizon=5, top_n=5, rebalance="weekly", max_weight=0.25,
        min_listing_days=250, warmup_days=400, neutralize=["industry"], attribution=False,
    )
    first = run_backtest(store, expression="rolling_std(daily_return, 5)", research_id=rid, **kwargs)
    assert first["status"] == "COMPLETED", first.get("error")
    ws = research_workspace_dir(store, rid)
    cfg_path = ws / "configs" / "spec_v2.yaml"
    cfg_bytes = cfg_path.read_bytes()
    study_out = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid
    report_json = study_out / "report" / "report.json"
    report_bytes = report_json.read_bytes()
    experiments_json_bytes = (study_out / "experiments.json").read_bytes()
    run_summary_bytes = (study_out / "run_summary.json").read_bytes()
    rec_before = ereg.get_spec_record(store, rid)
    assert rec_before is not None
    recs_before = [r for r in list_experiment_records(store, research_id=rid) if r.get("study_id") == rid]
    assert len(recs_before) == 1
    cfg_stat_before = cfg_path.stat()

    # second run, same research_id, changed spec (different expression) -> immutable conflict
    with pytest.raises(ereg.RegistryError) as ei:
        run_backtest(store, expression="rolling_mean(amount, 3)", research_id=rid, **kwargs)
    assert ei.value.code == "E_SPEC_IMMUTABLE"

    # working config and all study artifacts/registry stayed untouched
    assert cfg_path.read_bytes() == cfg_bytes
    assert cfg_path.stat().st_ino == cfg_stat_before.st_ino
    assert report_json.read_bytes() == report_bytes
    assert (study_out / "experiments.json").read_bytes() == experiments_json_bytes
    assert (study_out / "run_summary.json").read_bytes() == run_summary_bytes
    rec_after = ereg.get_spec_record(store, rid)
    assert rec_after is not None
    assert rec_after["version"] == rec_before["version"] == 1
    assert rec_after["spec_hash_stored"] == rec_before["spec_hash_stored"]
    assert rec_after["plan_hash"] == rec_before["plan_hash"]
    # changed spec is NOT present in the working config
    saved = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    expr_saved = saved["spec"]["features"]["signal"]["expression"]
    assert expr_saved.startswith("rolling_std(daily_return") and "rolling_mean" not in expr_saved
    # rejected attempt is recorded as a FAILED experiment without touching the completed record
    recs_after = [r for r in list_experiment_records(store, research_id=rid) if r.get("study_id") == rid]
    assert len(recs_after) == 2
    failed = [r for r in recs_after if r.get("status") == "FAILED"]
    assert len(failed) == 1
    assert "E_SPEC_IMMUTABLE" in (failed[0].get("error") or "")
    assert failed[0]["experiment_id"] != recs_before[0]["experiment_id"]
    # completed baseline experiment record remains intact
    completed = next(r for r in recs_after if r["experiment_id"] == recs_before[0]["experiment_id"])
    assert completed["status"] == "SUCCEEDED"
    assert completed["metrics"] == recs_before[0]["metrics"]


def test_transformations_override_variation_removes_neutralization_generically(bt_env):
    """Defect 2 regression: variation overrides transformations=[] replace the transformation
    list for that expanded experiment (config_hash/plan/signal differ; truly unneutralized),
    nested mapping/list overrides work, and the baseline is unchanged."""
    store = bt_env["store"]
    start, end = bt_env["start"], bt_env["end"]
    kwargs = dict(
        start=start, end=end, horizon=5, top_n=5, rebalance="weekly", max_weight=0.25,
        min_listing_days=250, warmup_days=400, neutralize=["cap", "industry"], attribution=False,
    )
    variations = [
        {"name": "raw_unneutralized", "overrides": {"transformations": []}},
        {
            "name": "top_n_4_monthly_2x_cost",
            "overrides": {
                "portfolio": {"top_n": 4, "rebalance": "monthly"},
                "costs": {"cost_multiplier": 2.0},
            },
        },
    ]
    var_rid = "unit_var_neutral"
    bt = run_backtest(
        store, expression="rolling_std(daily_return, 5)", research_id=var_rid,
        variations=variations, **kwargs,
    )
    assert bt["status"] == "COMPLETED", bt.get("error")
    assert bt["n_experiments"] == 3 and bt["ingested_experiments"] == 3

    # baseline-only study with the identical base spec (no variations) for baseline invariance
    base_rid = "unit_var_neutral_base"
    base_only = run_backtest(
        store, expression="rolling_std(daily_return, 5)", research_id=base_rid, **kwargs,
    )
    assert base_only["status"] == "COMPLETED" and base_only["n_experiments"] == 1

    def _rows(rid: str) -> dict[str, dict]:
        p = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / rid / "experiments.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        return {r["name"]: r for r in data["experiments"]}

    rows = _rows(var_rid)
    base_rows = _rows(base_rid)
    assert set(rows) == {"baseline", "raw_unneutralized", "top_n_4_monthly_2x_cost"}
    baseline = rows["baseline"]
    raw = rows["raw_unneutralized"]
    nested = rows["top_n_4_monthly_2x_cost"]
    base_only_row = base_rows["baseline"]
    assert baseline["status"] == raw["status"] == nested["status"] == "ok"
    # baseline unchanged by the presence of variations
    assert baseline["config_hash"] == base_only_row["config_hash"]
    assert baseline["metrics"] == base_only_row["metrics"]
    # baseline transformations are cap+industry neutralization
    assert len(baseline["effective_transformations"]) == 1
    t0 = baseline["effective_transformations"][0]
    assert t0["op"] == "neutralize" and t0["include_industry"] is True
    assert t0["controls"] == ["log_market_cap"]
    assert baseline["effective_signal_feature"] == "signal_neutralized"
    # raw_unneutralized: transformations list truly replaced by []; signal falls back to raw factor
    assert raw["effective_transformations"] == []
    assert raw["effective_signal_feature"] == "signal"
    assert raw["config_hash"] != baseline["config_hash"]
    assert raw["config_hash"] != base_only_row["config_hash"]
    assert raw["effective_spec_hash"] != baseline["effective_spec_hash"]
    # portfolio config unchanged for raw (only transformations differ), but effective config hash differs
    assert raw["portfolio_config_hash"] == baseline["portfolio_config_hash"]
    # behavior really differs (not a no-op / cache reuse)
    assert raw["metrics"]["cumulative_return"] != baseline["metrics"]["cumulative_return"]
    assert raw["metrics"]["sharpe"] != baseline["metrics"]["sharpe"]
    assert raw["metrics"] != baseline["metrics"]
    # nested mapping + list overrides work and produce a distinct config/plan/metrics
    assert nested["config_hash"] not in (baseline["config_hash"], raw["config_hash"])
    assert nested["portfolio_config_hash"] != baseline["portfolio_config_hash"]
    assert len(nested["effective_transformations"]) == 1  # inherits baseline transformations
    assert nested["metrics"] != baseline["metrics"]
    assert nested["overrides"]["portfolio"] == {"top_n": 4, "rebalance": "monthly"}
    assert nested["overrides"]["costs"] == {"cost_multiplier": 2.0}

    # report records variation config hashes / effective transformations / signals correctly
    report = json.loads(Path(bt["artifacts"]["report_json"]).read_text(encoding="utf-8"))
    rep_exps = {e["name"]: e for e in report["experiment_design"]["experiments"]}
    assert rep_exps["baseline"]["config_hash"] == baseline["config_hash"]
    assert rep_exps["raw_unneutralized"]["config_hash"] == raw["config_hash"]
    assert rep_exps["raw_unneutralized"]["config_hash"] != rep_exps["baseline"]["config_hash"]
    assert rep_exps["raw_unneutralized"]["effective_transformations"] == []
    assert rep_exps["raw_unneutralized"]["effective_signal_feature"] == "signal"
    assert rep_exps["raw_unneutralized"]["portfolio_config_hash"] == baseline["portfolio_config_hash"]
    assert rep_exps["top_n_4_monthly_2x_cost"]["config_hash"] == nested["config_hash"]
    assert rep_exps["baseline"]["effective_transformations"] == baseline["effective_transformations"]
    assert len(report["robustness"]["table"]["rows"]) == 3
    # baseline report headline metrics equal baseline-only study headline metrics
    base_report = json.loads(Path(base_only["artifacts"]["report_json"]).read_text(encoding="utf-8"))
    for k in ("cumulative_return", "sharpe", "annualized_return", "total_costs"):
        assert report["headline_metrics"][k] == base_report["headline_metrics"][k]

    # immutable lab experiment records carry variation config hash + effective lineage
    lab_records = {
        r["experiment_name"]: r
        for r in list_experiment_records(store, research_id=var_rid)
        if r.get("study_id") == var_rid
    }
    assert set(lab_records) == {"baseline", "raw_unneutralized", "top_n_4_monthly_2x_cost"}
    assert lab_records["baseline"]["config_hash"] == baseline["config_hash"]
    assert lab_records["raw_unneutralized"]["config_hash"] == raw["config_hash"]
    assert lab_records["raw_unneutralized"]["effective_transformations"] == []
    assert lab_records["raw_unneutralized"]["effective_signal_feature"] == "signal"
    assert lab_records["raw_unneutralized"]["overrides"] == {"transformations": []}
    assert lab_records["top_n_4_monthly_2x_cost"]["config_hash"] == nested["config_hash"]
    assert lab_records["top_n_4_monthly_2x_cost"]["overrides"]["costs"] == {"cost_multiplier": 2.0}
    # saved workspace config keeps baseline transformations and records the variations
    saved_spec = yaml.safe_load(Path(bt["artifacts"]["config"]).read_text(encoding="utf-8"))
    assert len(saved_spec["spec"]["transformations"]) == 1
    assert saved_spec["spec"]["transformations"][0]["include_industry"] is True
    v0 = saved_spec["spec"]["experiments"]["variations"][0]
    assert v0["name"] == "raw_unneutralized" and v0["overrides"] == {"transformations": []}



def test_factor_reproduce_manifest_tamper_and_missing_external_artifact(bt_env, tmp_path):
    """D-P2-4: factor reproduce verifies saved parquet sha vs meta.values_sha256 and window metadata;
    D-P2-3: missing frozen artifact is MISSING_ARTIFACT (never NUMERICALLY_EQUIVALENT), no uncaught CompileError."""
    store = bt_env["store"]
    rid, fid = bt_env["rid"], bt_env["fid"]
    _ensure_base_study(store, bt_env)
    run_id = bt_env["factor_run"]["run_id"]
    meta_path = Path(bt_env["factor_run"]["artifacts"]["values_meta"])
    orig_meta_bytes = meta_path.read_bytes()
    try:
        meta = json.loads(orig_meta_bytes)
        meta["values_sha256"] = "0" * 64
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        rp_bad = reproduce_factor(store, rid, fid, run_id=run_id, record_reproduction=False)
        assert rp_bad["classification"] == "DIFFERENT"
        issues = rp_bad["values_comparison"]["manifest_issues"]
        assert any(i["issue"] == "saved_values_sha256_mismatch" for i in issues)
        meta2 = json.loads(orig_meta_bytes)
        meta2["window_start_row"] = int(meta2["window_start_row"]) + 1
        meta_path.write_text(json.dumps(meta2), encoding="utf-8")
        rp_bad2 = reproduce_factor(store, rid, fid, run_id=run_id, record_reproduction=False)
        assert rp_bad2["classification"] == "DIFFERENT"
        assert any(i["issue"] == "window_start_row_mismatch" for i in rp_bad2["values_comparison"]["manifest_issues"])
    finally:
        meta_path.write_bytes(orig_meta_bytes)
    # restored manifest reproduces IDENTICAL again
    rp_ok = reproduce_factor(store, rid, fid, run_id=run_id, record_reproduction=False)
    assert rp_ok["classification"] == "IDENTICAL"

    # D-P2-1: truncated/corrupt parquet is verified via manifest sha BEFORE parsing and
    # wrapped as structured DIFFERENT / MISSING_ARTIFACT (no uncaught polars error)
    values_path = Path(bt_env["factor_run"]["artifacts"]["values_parquet"])
    values_backup = values_path.read_bytes()
    try:
        values_path.write_bytes(values_backup[: max(8, len(values_backup) // 2)] + b"not-a-parquet")
        rp_corrupt = reproduce_factor(store, rid, fid, run_id=run_id, record_reproduction=False)
        assert rp_corrupt["classification"] == "DIFFERENT"
        vc = rp_corrupt["values_comparison"]
        assert any(i["issue"] == "saved_values_sha256_mismatch" for i in vc["manifest_issues"])
        assert vc["saved_values_parquet_parsed"] is False
        assert vc["parse_skipped_reason"] == "saved_values_sha256_mismatch"
        # cache verification also returns structured DIFFERENT when frozen values are tampered
        cache_tampered = ereg.reproduce_research(store, rid, mode="cache_verification")
        assert cache_tampered["classification"] == "DIFFERENT", cache_tampered
        assert cache_tampered["external_factor_reproduction"]["classification"] == "DIFFERENT"

        # corrupt bytes whose sha matches the manifest -> parse error wrapped as DIFFERENT
        bad_meta = json.loads(orig_meta_bytes)
        bad_meta["values_sha256"] = hashlib.sha256(values_path.read_bytes()).hexdigest()
        meta_path.write_text(json.dumps(bad_meta), encoding="utf-8")
        rp_corrupt2 = reproduce_factor(store, rid, fid, run_id=run_id, record_reproduction=False)
        assert rp_corrupt2["classification"] == "DIFFERENT"
        vc2 = rp_corrupt2["values_comparison"]
        assert any(i["issue"] == "saved_values_parquet_unreadable" for i in vc2["manifest_issues"])
        assert vc2["saved_values_parquet_parsed"] is False and vc2.get("parse_error")

        # corrupt/unreadable meta -> structured MISSING_ARTIFACT
        meta_path.write_text("{not json", encoding="utf-8")
        rp_meta_bad = reproduce_factor(store, rid, fid, run_id=run_id, record_reproduction=False)
        assert rp_meta_bad["classification"] == "MISSING_ARTIFACT"
        assert any(i["issue"] == "saved_values_meta_unreadable" for i in rp_meta_bad["values_comparison"]["manifest_issues"])
    finally:
        values_path.write_bytes(values_backup)
        meta_path.write_bytes(orig_meta_bytes)
    rp_ok2 = reproduce_factor(store, rid, fid, run_id=run_id, record_reproduction=False)
    assert rp_ok2["classification"] == "IDENTICAL"

    # missing frozen values artifact -> structured MISSING_ARTIFACT (never NUMERICALLY_EQUIVALENT)
    backup = values_path.with_suffix(".parquet.bak")
    values_path.rename(backup)
    try:
        rec = ereg.get_spec_record(store, rid)
        prep = prepare_full_reproduction(store, rec["spec"], tmp_path / "missing_repro")
        report = prep["report"]
        assert report["classification"] == "MISSING_ARTIFACT"
        assert report["features"][0]["classification"] == "MISSING_ARTIFACT"
        assert report["classification"] != "NUMERICALLY_EQUIVALENT"
        full_missing = ereg.reproduce_research(store, rid, mode="full")
        assert full_missing["classification"] == "MISSING_ARTIFACT", full_missing
        cache_missing = ereg.reproduce_research(store, rid, mode="cache_verification")
        assert cache_missing["classification"] == "MISSING_ARTIFACT", cache_missing
        assert cache_missing["external_factor_reproduction"]["classification"] == "MISSING_ARTIFACT"
        assert "missing" in (cache_missing.get("reason") or "").lower()
    finally:
        backup.rename(values_path)


def test_prepare_full_reproduction_classification_priority(monkeypatch, tmp_path):
    """FAILED/APPROVAL_REQUIRED are never downgraded by DIFFERENT; MISSING_ARTIFACT never becomes NUMERICALLY_EQUIVALENT."""
    from quantlab.lab import custom_factor_backtest as cfb

    def _spec():
        def ext(fid, run):
            return {"external_factor": {
                "research_id": "r", "factor_id": fid, "factor_version": "1.0.0",
                "factor_run_id": run, "definition_type": "python",
            }}
        return {"spec": {"features": {"a": ext("fa", "run_a"), "b": ext("fb", "run_b")}}}

    def _run(responses):
        calls = {"n": 0}

        def fake_reproduce(store, research_id, factor_id, **kwargs):
            calls["n"] += 1
            return responses[factor_id]
        monkeypatch.setattr(cfb, "reproduce_factor", fake_reproduce)
        return prepare_full_reproduction(object(), _spec(), tmp_path / f"repro_{calls['n']}")["report"]

    r = _run({
        "fa": {"classification": "DIFFERENT", "identical": False, "values_comparison": {}, "warnings": []},
        "fb": {"classification": "FAILED", "identical": False, "values_comparison": {}, "warnings": []},
    })
    assert r["classification"] == "FAILED"
    r = _run({
        "fa": {"classification": "FAILED", "identical": False, "values_comparison": {}, "warnings": []},
        "fb": {"classification": "DIFFERENT", "identical": False, "values_comparison": {}, "warnings": []},
    })
    assert r["classification"] == "FAILED"
    r = _run({
        "fa": {"classification": "MISSING_ARTIFACT", "identical": False, "values_comparison": {}, "warnings": []},
        "fb": {"classification": "IDENTICAL", "identical": True, "values_comparison": {}, "warnings": []},
    })
    assert r["classification"] == "MISSING_ARTIFACT"
    assert r["classification"] != "NUMERICALLY_EQUIVALENT"

def test_engine_backtest_report_horizon20_quantiles_and_excess_definition(bt_env):
    """A-P1-R1 / A-P2-5: engine backtest report quantiles pass the actual label horizon
    and signal spacing (no '5d' note / no weekly-compounded overlapping 20d returns) and
    the excess-return definition is rendered in report HTML/Markdown."""
    store = bt_env["store"]
    start, end = bt_env["start"], bt_env["end"]
    bt = run_backtest(
        store, expression="rolling_std(daily_return, 5)", research_id="unit_h20_report",
        start=start, end=end, horizon=20, top_n=5, rebalance="weekly", max_weight=0.25,
        min_listing_days=250, warmup_days=400, attribution=False,
    )
    assert bt["status"] == "COMPLETED", bt.get("error")
    report = json.loads(Path(bt["artifacts"]["report_json"]).read_text(encoding="utf-8"))
    quant = report["factor_analysis"]["quantiles"]
    assert "signal" in quant, sorted(quant)
    q = quant["signal"]
    assert q["horizon_days"] == 20 and q["signal_spacing_days"] == 5 and q["frequency"] == "weekly"
    assert "20d forward returns" in q["note"]
    assert "NOT weekly portfolio returns" in q["note"]
    assert q["overlapping_forward_returns"] is True
    assert q["metrics_basis"] == "non_overlapping_horizon_aligned_periods"
    assert q["group_mean_weekly_return"] is None
    assert q["group_mean_period_return"] is not None
    assert q["overlap_warning"] and "not weekly portfolio returns" in q["overlap_warning"].lower()
    assert q["periods_per_year"] == pytest.approx(252.0 / 20.0)
    md = Path(bt["artifacts"]["report_markdown"]).read_text(encoding="utf-8")
    html = Path(bt["artifacts"]["report_html"]).read_text(encoding="utf-8")
    assert "20d forward returns" in md and "Mean period" in md
    assert "not weekly portfolio returns" in md.lower()
    assert "Warning:" in md
    definition = "Excess ann vs EW = 252 * mean(daily strategy return - daily EW return)"
    assert report["excess_return"]["definition"].startswith(definition)
    assert definition in md and definition in html
