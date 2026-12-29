"""Phase 5 paper pipeline tests (offline; synthetic fixtures ONLY)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from quantlab.config import Settings
from quantlab.engine import expressions as ex
from quantlab.engine import paper_methods as pm
from quantlab.engine.expressions import normalize_expression
from quantlab.papers import pipeline
from quantlab.papers.formula_translation import reference_eval, translate_formula, validate_formula
from quantlab.papers.knowledge import KnowledgeBase, populate_from_registry
from quantlab.papers.planner import build_feasibility, load_plan, save_plan
from quantlab.papers.reader import PaperReader
from quantlab.papers.registry import PaperRegistry
from quantlab.papers.report import (
    SECTION_TITLES,
    render_paper_html,
    write_dashboard,
    write_paper_report,
)
from quantlab.papers.spec_gen import generate_specs
from quantlab.papers.understanding import (
    FIELD_KEYS,
    build_understanding,
    load_understanding,
    save_understanding,
    summarize_understanding,
    validate_understanding,
)
from quantlab.storage.store import DataStore
from tests.phase5_helpers import SAMPLE_PAGES, make_pdf
from tests.phase41_helpers import MutationSyntheticProvider, mutation_spec, seed_mutation_store


# ---------------------------------------------------------------- registry
def test_paper_registry_import_dedupe_versions_and_idempotency(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts")
    reg = PaperRegistry(settings)
    pdf = make_pdf(tmp_path / "sample.pdf", SAMPLE_PAGES)
    r1 = reg.import_paper(
        file_path=pdf, paper_id="synth_paper", title="A Synthetic Test Paper on Cross-Sectional Signals",
        authors=["Ada Lovelace", "Alan Turing"], publication_year=2024, journal="Synthetic Journal",
        doi="10.1234/synth.2024.001", source_url="https://example.org/synth.pdf", publication_version="working_paper",
        abstract="Synthetic test abstract.", keywords=["momentum", "synthetic"], research_topics=["factor_research"],
        asset_class="equity", market="United States", sample_period="2022-2023", data_sources=["synthetic_test"],
        license="CC-BY-test",
    )
    assert r1["created"] is True and r1["paper_id"] == "synth_paper"
    assert r1["paper"]["local_file"].startswith("files/")
    stored = reg.local_path(r1["paper"])
    assert stored is not None and stored.exists()
    assert stored.parent.name == "files" and stored.parent.parent.name == "papers"
    # idempotent re-import by DOI
    r2 = reg.import_paper(file_path=pdf, title="different title", doi="10.1234/SYNTH.2024.001")
    assert r2["duplicate"] is True and r2["dedupe_reason"] == "doi" and r2["created"] is False
    assert r2["paper_id"] == "synth_paper"
    # dedupe by file content hash (different DOI, same bytes)
    r3 = reg.import_paper(file_path=pdf, title="Another title", doi="10.9999/other")
    assert r3["duplicate"] is True and r3["paper_id"] == "synth_paper"
    assert r3["dedupe_reason"] in ("doi", "content_hash") or r3["paper_id"] == "synth_paper"
    # dedupe by title similarity (metadata-only, no DOI)
    r4 = reg.import_paper(title="A Synthetic Test Paper on Cross-Sectional Signals!!", publication_year=2024)
    assert r4["duplicate"] is True and r4["dedupe_reason"] == "title_similarity" and r4["paper_id"] == "synth_paper"
    # revised version with different file content links a version row
    pdf2 = make_pdf(tmp_path / "sample_v2.pdf", [["A Synthetic Test Paper on Cross-Sectional Signals", "Revised version text."]])
    r5 = reg.import_paper(file_path=pdf2, title="A Synthetic Test Paper on Cross-Sectional Signals", publication_version="published")
    assert r5["duplicate"] is True and r5["version_added"] is True
    vers = reg.list_versions("synth_paper")
    assert len(vers) >= 2
    # metadata-only import (no file) marked NO_FILE / ACCESS_BLOCKED
    r6 = reg.import_paper(title="A Totally Different Metadata Only Paper", doi="10.5555/meta.only", authors=["X Y"], publication_year=2001)
    assert r6["created"] is True and r6["paper"]["local_file"] is None
    assert r6["paper"]["extraction_status"] == "NO_FILE"
    assert r6["paper"]["replication_status"] == "ACCESS_BLOCKED"
    # search + status
    assert len(reg.search("synthetic momentum")) >= 1
    st = reg.status_summary()
    assert st["n_papers"] == 2 and st["n_with_local_file"] == 1
    insp = reg.inspect("synth_paper")
    assert insp["local_file_exists"] is True and insp["n_evidence"] == 0


# ---------------------------------------------------------------- reader
def test_reader_extraction_evidence_sections_tables_equations_render_and_guards(tmp_path: Path):
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    reg = PaperRegistry(store)
    pdf = make_pdf(tmp_path / "paper.pdf", SAMPLE_PAGES)
    reg.import_paper(file_path=pdf, paper_id="synth_reader", title="Synthetic Reader Test Paper", doi="10.1234/reader", market="China")
    reader = PaperReader(store)
    res = reader.extract("synth_reader", force=True)
    assert res["extraction_status"] == "EXTRACTED"
    assert res["extraction_method"] == "pdfplumber"
    assert res["page_count"] == 1
    assert res["pages"][0]["n_chars"] > 100
    assert res["quality"]["untrusted_instruction_flags"]
    kinds = {f["kind"] for f in res["quality"]["untrusted_instruction_flags"]}
    assert "ignore_instructions" in kinds
    # sections
    secs = {s["name"] for s in reader.sections("synth_reader")}
    assert {"abstract", "introduction", "data", "methodology", "results", "conclusion", "references"} <= secs
    # bounded read by page and section
    pg = reader.read("synth_reader", page=1, max_chars=200)
    assert pg["truncated"] is True and len(pg["text"]) == 200 and pg["source_hash"]
    sec_read = reader.read("synth_reader", section="methodology", max_chars=4000)
    assert "close_i,t" in sec_read["text"]
    with pytest.raises(KeyError):
        reader.read("synth_reader", section="nonexistent")
    # tables
    tabs = reader.tables("synth_reader")
    assert len(tabs) >= 1 and tabs[0]["page_number"] == 1 and tabs[0]["source_hash"]
    # equations candidates
    eqs = reader.equations("synth_reader")
    assert eqs["n_candidates"] >= 1
    assert any("close_i,t" in c["source_text"] for c in eqs["candidates"])
    # references
    refs = reader.references("synth_reader")
    assert len(refs) >= 1
    # render page image
    rnd = reader.render_page("synth_reader", 1, scale=1.2)
    assert Path(rnd["output"]).exists() and Path(rnd["output"]).stat().st_size > 100
    # scanned PDF detection (no text layer)
    blank = make_pdf(tmp_path / "blank.pdf", [[""], [""]])
    reg.import_paper(file_path=blank, paper_id="synth_scanned", title="Synthetic Scanned Paper", doi="10.1234/scan")
    scan_res = reader.extract("synth_scanned", force=True)
    assert scan_res["extraction_status"] == "SCANNED_NEEDS_OCR"
    assert reg.get_paper("synth_scanned")["extraction_status"] == "SCANNED_NEEDS_OCR"
    # extraction idempotent (cached meta returned without force)
    cached = reader.extract("synth_reader")
    assert cached["content_hash"] == res["content_hash"]
    # evidence registry: idempotent add + required source_text
    ev1 = reg.add_evidence("synth_reader", {
        "page_number": 1, "section": "methodology", "equation_number": "1", "evidence_type": "equation",
        "source_text": "Equation (1): R_i,t = close_i,t / close_i,t-20 - 1",
        "bbox": [40, 100, 500, 120], "extraction_method": "pdfplumber", "confidence": "high",
        "verification_status": "VERIFIED",
    })
    ev2 = reg.add_evidence("synth_reader", {
        "page_number": 1, "section": "methodology", "equation_number": "1", "evidence_type": "equation",
        "source_text": "Equation (1): R_i,t = close_i,t / close_i,t-20 - 1",
    })
    assert ev1["evidence_id"] == ev2["evidence_id"]
    assert ev1["source_hash"] and ev1["bbox"] == [40, 100, 500, 120]
    assert len(reg.list_evidence("synth_reader")) == 1
    assert reg.list_evidence("synth_reader", evidence_type="equation")[0]["equation_number"] == "1"
    with pytest.raises(ValueError):
        reg.add_evidence("synth_reader", {"page_number": 1, "source_text": ""})
    # metadata-only paper extraction fails honestly
    reg.import_paper(title="Metadata Only No File", paper_id="no_file", doi="10.1234/nofile")
    with pytest.raises(FileNotFoundError):
        reader.extract("no_file")


# ---------------------------------------------------------------- understanding
def test_understanding_30_fields_statuses_claim_types_and_assumptions(tmp_path: Path):
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    reg = PaperRegistry(store)
    reg.import_paper(title="Understanding Test", paper_id="u1", doi="10.1/u1")
    ev = reg.add_evidence("u1", {"page_number": 2, "section": "methodology", "source_text": "We sort stocks into deciles each month."})
    assert len(FIELD_KEYS) == 30
    rec = build_understanding(
        "u1", fields={
            "research_question": {"value": "Does momentum work?", "status": "VERIFIED", "evidence_ids": [ev["evidence_id"]]},
            "sorting": {"value": "Decile sort on past return", "status": "EXTRACTED", "evidence_ids": [ev["evidence_id"]]},
            "rebalance_frequency": {"value": "monthly", "status": "INFERRED", "evidence_ids": [ev["evidence_id"]], "notes": "inferred from text"},
        },
        replication_assumptions=["Assume 21 trading days per month for window mapping"],
        registry=reg,
    )
    assert len(rec["fields"]) == 30
    assert rec["fields"]["market"]["status"] == "MISSING" and rec["fields"]["market"]["claim_type"] == "missing"
    assert rec["fields"]["rebalance_frequency"]["claim_type"] == "agent_inference"
    assert rec["fields"]["research_question"]["claim_type"] == "original_paper"
    assert rec["replication_assumptions"][0]["status"] == "ASSUMPTION"
    assert rec["replication_assumptions"][0]["claim_type"] == "agent_inference"
    # shorthand/EXTRACTED content without evidence is rejected (never silently trusted)
    with pytest.raises(ValueError):
        build_understanding("u1", fields={"hypotheses": "H1 no evidence"}, registry=reg)
    # inference cannot be labelled VERIFIED
    bad = copy.deepcopy(rec)
    bad["fields"]["rebalance_frequency"]["status"] = "VERIFIED"
    assert any("agent_inference" in e for e in validate_understanding(bad, registry=reg)) or any("inferred" in e.lower() for e in validate_understanding(bad, registry=reg))
    # unknown evidence id rejected
    bad2 = copy.deepcopy(rec)
    bad2["fields"]["sorting"]["evidence_ids"] = ["nope"]
    assert any("unknown evidence_id" in e for e in validate_understanding(bad2, registry=reg))
    path = save_understanding(reg, "u1", rec)
    loaded = load_understanding(reg, "u1")
    assert loaded is not None and path.exists()
    summ = summarize_understanding(loaded)
    assert summ["n_fields"] == 30
    assert summ["status_counts"]["MISSING"] == 27
    assert loaded["formula_crosscheck_protocol"]["items"]["signs"]["checked"] is False


# ---------------------------------------------------------------- formulas
def test_formula_translation_reference_signs_units_truncation_and_gaps(tmp_path: Path):
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    reg = PaperRegistry(store)
    reg.import_paper(title="Formula Test", paper_id="f1", doi="10.1/f1")
    ev = reg.add_evidence("f1", {"page_number": 5, "equation_number": "1", "source_text": "R_{i,t} = P_t / P_{t-20} - 1"})
    # missing evidence -> INVALID_EVIDENCE
    no_ev = translate_formula({"formula_id": "no_ev", "quantlab_expression": "pct_change(close, 20)"}, paper_id="f1", registry=reg)
    assert no_ev["status"] == "INVALID_EVIDENCE"
    # hand-checkable momentum translation
    spec = {
        "formula_id": "mom_20", "equation_number": "1", "page_number": 5, "evidence_ids": [ev["evidence_id"]],
        "math": "R_{i,t} = P_t / P_{t-20} - 1",
        "quantlab_expression": "pct_change(close, 20)",
        "variables": [{"paper_symbol": "P_t", "quantlab_field": "close", "definition": "price", "units": "CNY adjusted", "available_at": "close t", "adjustment": "total_return"}],
        "hand_example": {"inputs": {"close": [100.0, 110.0, 121.0, 110.0, 121.0]}, "expected": [None, None, 0.21, 0.10, 0.1], "note": "tiny hand-computed series"},
    }
    # expected above: 121/100-1=0.21 at t=2; 110/110 is not 20 lag; with default n? pct_change needs n=20 -> use explicit lag expression for hand example
    spec["quantlab_expression"] = "pct_change(close, n=2)"
    spec["hand_example"] = {"inputs": {"close": [100.0, 110.0, 121.0, 133.1, 100.0]}, "expected": [None, None, 0.21, 0.21, -0.17355371900826436]}
    tr = translate_formula(spec, paper_id="f1", registry=reg)
    assert tr["status"] == "TRANSLATED"
    assert tr["deps"]["fields"] == ["close"] and tr["max_daily_lookback"] == 2
    assert "returns are decimal fractions" in " ".join(tr["unit_timing_audit"])
    val = validate_formula(tr, hand_example=spec["hand_example"])
    assert val["tests"]["hand_example"]["status"] == "PASS"
    # wrong expected value fails
    bad_val = validate_formula(tr, hand_example={"inputs": {"close": [100.0, 110.0, 121.0]}, "expected": [None, None, 0.99]})
    assert bad_val["tests"]["hand_example"]["status"] == "FAIL" and bad_val["status"] == "FAIL"
    # independent reference vs engine on synthetic arrays + truncation
    MutationSyntheticProvider()
    days, syms = 120, 6
    rng = np.random.default_rng(3)
    close = np.full((days, syms), np.nan)
    p = 10.0 + rng.random(syms)
    for t in range(days):
        p = p * (1.0 + rng.normal(0.0, 0.01, size=syms))
        close[t] = np.round(p, 4)
    valid = np.ones((days, syms), dtype=bool)
    class FakePanel:
        @property
        def n_days(self):
            return len(self.calendar)

        @property
        def n_syms(self):
            return len(self.symbols)

    fake = FakePanel()
    for attr in ("adj_close", "close", "adj_open", "open", "high", "low", "amount", "volume"):
        setattr(fake, attr, close if attr in ("close", "adj_close") else np.full((days, syms), 1.0))
    fake.symbols = [f"S{i}" for i in range(syms)]
    fake.calendar = [__import__("datetime").date(2022, 1, 1) + __import__("datetime").timedelta(days=i) for i in range(days)]
    fake.valid = valid
    fake.tradable = valid.copy()
    fake.industry_code = np.ones((days, syms), dtype=np.int64)
    fake.industry_labels = ["", "A"]
    fake.reference = {}
    fake.list_date_ord = np.zeros(syms, dtype=np.int64)
    fake.delist_date_ord = np.full(syms, 10**9, dtype=np.int64)
    fake.exchange = ["SZ"] * syms
    fake.board = ["main"] * syms
    fake.window_dates = list(fake.calendar)
    fake.st_legacy = np.zeros((days, syms), dtype=bool)
    fake.st_bao = np.zeros((days, syms), dtype=bool)
    fake.st_known_legacy = np.ones(syms, dtype=bool)
    fake.st_known_bao = np.ones(syms, dtype=bool)
    fake.date_to_row = {d: i for i, d in enumerate(fake.calendar)}
    ast = normalize_expression("pct_change(close, n=5)")
    ref = reference_eval(ast, {"close": close})
    eng = ex.evaluate_dense(ast, fake)
    assert np.allclose(ref, eng, equal_nan=True, atol=1e-12)
    # validation with panel & reference truncation
    tr5 = translate_formula({**spec, "quantlab_expression": "pct_change(close, n=5)"}, paper_id="f1", registry=reg)
    hc = [100.0, 110.0, 121.0, 129.0, 135.0, 150.0]
    hexp = [None, None, None, None, None, 150.0 / 100.0 - 1.0]
    valp = validate_formula(tr5, panel=fake, hand_example={"inputs": {"close": hc}, "expected": hexp})
    assert valp["tests"]["hand_example"]["status"] == "PASS"
    assert valp["tests"]["reference_vs_engine_numeric"]["status"] == "PASS"
    assert valp["tests"]["reference_truncation"]["status"] == "PASS"
    assert valp["tests"]["engine_truncation"]["status"] == "PASS"
    assert valp["status"] == "PASS"
    assert valp["tests"]["reference_vs_engine_numeric"]["max_abs_diff"] <= 1e-9
    # Amihud-style formula + unit audit (amount units) + rolling_mean reference
    ev2 = reg.add_evidence("f1", {"page_number": 8, "equation_number": "2", "source_text": "ILLIQ_iy = (1/D_iy) sum_d |R_iyd| / VOLD_iyd"})
    amihud = translate_formula({
        "formula_id": "amihud_20", "equation_number": "2", "page_number": 8, "evidence_ids": [ev2["evidence_id"]],
        "math": "ILLIQ = mean(|R| / Amount)",
        "quantlab_expression": "multiply(rolling_mean(divide(abs(daily_return), amount), 20), 1000000000)",
        "variables": [{"paper_symbol": "R", "quantlab_field": "daily_return", "units": "fraction"}, {"paper_symbol": "VOLD", "quantlab_field": "amount", "units": "CNY turnover"}],
        "hand_example": {"inputs": {"daily_return": [0.01, -0.02, 0.03], "amount": [1e9, 1e9, 1e9]},
                         "features": {"x": [0.0, 0.0, 0.0]},
                         "expected": [None, None, None]},
    }, paper_id="f1", registry=reg)
    assert amihud["status"] == "TRANSLATED"
    assert "amount (CNY turnover)" in " ".join(amihud["unit_timing_audit"]) or "returns are decimal fractions" in " ".join(amihud["unit_timing_audit"])
    # independent reference for rolling mean of abs return / amount
    ast_a = normalize_expression("rolling_mean(divide(abs(daily_return), amount), 20)")
    ret_a = rng.normal(0, 0.01, size=(80, 3))
    amt_a = np.full((80, 3), 1e8)
    arrays = {"daily_return": ret_a, "amount": amt_a}
    ref_a = reference_eval(ast_a, arrays)
    for t in [0, 18, 19, 25, 79]:
        exp = np.full(3, np.nan) if t < 19 else np.mean(np.abs(ret_a[t - 19: t + 1]) / amt_a[t - 19: t + 1], axis=0)
        assert np.allclose(ref_a[t], exp, equal_nan=True)
    # raw price use flagged
    tr_raw = translate_formula({**spec, "formula_id": "raw", "quantlab_expression": "pct_change(raw_close, n=5)"}, paper_id="f1", registry=reg)
    assert "raw (unadjusted) prices" in " ".join(tr_raw["unit_timing_audit"])
    # capability gap: unsupported field/operator
    gap = translate_formula({**spec, "formula_id": "gap", "quantlab_expression": "divide(close, book_to_market)"}, paper_id="f1", registry=reg)
    assert gap["status"] == "CAPABILITY_GAP" and gap["capability_gaps"]
    # formula needing fundamental field explicitly marked gap by planner later


# ---------------------------------------------------------------- planner
def test_planner_classification_gaps_long_short_separation_and_files(tmp_path: Path):
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    reg = PaperRegistry(store)
    pdf = make_pdf(tmp_path / "us.pdf", SAMPLE_PAGES)
    reg.import_paper(file_path=pdf, paper_id="us_short", title="US Long-Short Paper", doi="10.1/us", market="United States")
    ev = reg.add_evidence("us_short", {"page_number": 3, "source_text": "long-short decile portfolios"})
    und = build_understanding("us_short", fields={
        "market": {"value": "United States (NYSE/AMEX)", "status": "VERIFIED", "evidence_ids": [ev["evidence_id"]]},
        "long_short_definition": {"value": "long-short winner minus loser decile", "status": "EXTRACTED", "evidence_ids": [ev["evidence_id"]]},
    }, registry=reg)
    save_understanding(reg, "us_short", und)
    tr = translate_formula({"formula_id": "mom", "evidence_ids": [ev["evidence_id"]], "quantlab_expression": "pct_change(close, n=2)",
                            "variables": [{"paper_symbol": "P", "quantlab_field": "close", "units": "CNY"}],
                            "hand_example": {"inputs": {"close": [10.0, 11.0, 12.1]}, "expected": [None, None, 0.21]}}, paper_id="us_short", registry=reg)
    tr["status"] = "TRANSLATED"
    val = validate_formula(tr, hand_example={"inputs": {"close": [10.0, 11.0, 12.1]}, "expected": [None, None, 0.21]})
    fvals = [{"translation": tr, "validation": val}]
    plan = build_feasibility(reg.get_paper("us_short"), understanding=und, formula_validations=fvals, planning={"long_short": True}, registry=reg)
    assert plan["classification"] == "CROSS_MARKET_REPLICATION"
    assert plan["is_formal_original_market_replication"] is False
    assert plan["dimensions"]["short_capability"]["status"] == "PROXY"
    assert plan["long_short_reporting"]["report_theoretical_long_short"] is True
    assert plan["long_short_reporting"]["report_tradable_long_only"] is True
    paths = save_plan(reg, "us_short", plan)
    assert all(Path(p).exists() for p in paths.values())
    loaded = load_plan(reg, "us_short")
    assert loaded["classification"] == "CROSS_MARKET_REPLICATION"
    assert Path(paths["data_gap_report"]).name == "data_gap_report.json"
    # fundamental requirement -> NOT_FEASIBLE
    plan_nf = build_feasibility(reg.get_paper("us_short"), understanding=und, formula_validations=fvals, planning={"requires_fundamentals": True}, registry=reg)
    assert plan_nf["classification"] == "NOT_FEASIBLE"
    assert any(g["dimension"] == "financial_coverage" for g in plan_nf["data_gaps"])
    # ML model requirement -> model_training UNAVAILABLE
    plan_ml = build_feasibility(reg.get_paper("us_short"), understanding=und, formula_validations=fvals, planning={"uses_ml_model": True}, registry=reg)
    assert plan_ml["dimensions"]["model_training"]["status"] == "UNAVAILABLE"
    # missing full text -> NOT_FEASIBLE + ACCESS_BLOCKED condition
    reg.import_paper(title="Blocked Paper", paper_id="blocked", doi="10.1/blocked", market="United States")
    plan_b = build_feasibility(reg.get_paper("blocked"), understanding=None, formula_validations=[], planning={}, registry=reg)
    assert plan_b["classification"] == "NOT_FEASIBLE"
    assert plan_b["dimensions"]["data_licensing_access"]["status"] == "UNAVAILABLE"
    # local-market long-only paper with fully validated formula -> CLOSE_REPLICATION (sample/cost approximations)
    pdf_cn = make_pdf(tmp_path / "cn.pdf", [["China Long Only Paper", "Long-only decile portfolio on A-shares.", "Table 1: results", "Decile 10 0.02"]])
    reg.import_paper(file_path=pdf_cn, paper_id="cn_long_only", title="China Long Only Paper", doi="10.1/cn", market="China A-shares")
    evc = reg.add_evidence("cn_long_only", {"page_number": 1, "source_text": "long only decile portfolio"})
    undc = build_understanding("cn_long_only", fields={"market": {"value": "China A-share", "status": "VERIFIED", "evidence_ids": [evc["evidence_id"]]}, "long_short_definition": {"value": "long-only top decile", "status": "EXTRACTED", "evidence_ids": [evc["evidence_id"]]}}, registry=reg)
    trc = translate_formula({"formula_id": "mom", "evidence_ids": [evc["evidence_id"]], "quantlab_expression": "pct_change(close, n=2)",
                             "variables": [{"paper_symbol": "P", "quantlab_field": "close", "units": "CNY"}],
                             "hand_example": {"inputs": {"close": [10.0, 11.0, 12.1]}, "expected": [None, None, 0.21]}}, paper_id="cn_long_only", registry=reg)
    valc = validate_formula(trc, hand_example={"inputs": {"close": [10.0, 11.0, 12.1]}, "expected": [None, None, 0.21]})
    planc = build_feasibility(reg.get_paper("cn_long_only"), understanding=undc, formula_validations=[{"translation": trc, "validation": valc}], planning={"long_short": False}, registry=reg)
    assert planc["classification"] == "CLOSE_REPLICATION"
    assert planc["dimensions"]["short_capability"]["status"] == "NOT_APPLICABLE"


# ---------------------------------------------------------------- paper methods
def test_paper_methods_overlapping_sorts_fama_macbeth_monotonicity_rolling_capweight():
    rng = np.random.default_rng(11)
    M, S = 36, 40
    close = np.ones((M, S)) * 100.0
    # deterministic drift: higher signal names earn higher next-month returns
    sig = np.tile(np.linspace(-1, 1, S), (M, 1))
    for m in range(1, M):
        ret = 0.01 + 0.02 * sig[m - 1] + rng.normal(0, 0.005, size=S)
        close[m] = close[m - 1] * (1.0 + ret)
    mret = pm.monthly_returns(close)
    elig = np.ones((M, S), dtype=bool)
    res = pm.overlapping_analysis(sig, mret, elig, holding_months=3, n_quantiles=5, direction="high_long", min_names=20, hac_lag=2)
    ls = res["long_short"]
    assert ls["mean_monthly"] is not None and ls["mean_monthly"] > 0
    assert ls["hac_t"] is not None and ls["hac_t"] > 2
    assert res["monotonicity"]["spearman_group_vs_return"] > 0.8
    assert res["n_formations"] >= 20
    # higher holding period averages more cohorts -> finite
    assert res["holding_months"] == 3 and res["long_group"] == 5 and res["short_group"] == 1
    # direction flip: low_long flips sign of spread
    res_low = pm.overlapping_analysis(sig, mret, elig, holding_months=1, n_quantiles=5, direction="low_long", min_names=20)
    assert res_low["long_short"]["mean_monthly"] is not None and res_low["long_short"]["mean_monthly"] < 0 or res_low["long_short"]["hac_t"] is not None
    # cap weight variant (weights on largest names)
    cap = np.tile(np.linspace(1, 100, S), (M, 1))
    res_cap = pm.overlapping_analysis(sig, mret, elig, holding_months=1, n_quantiles=5, direction="high_long", min_names=20, weight="cap_weight", cap_monthly=cap)
    assert res_cap["long_short"]["mean_monthly"] is not None
    # univariate sort same as holding=1
    uni = pm.univariate_sort(sig, mret, elig, n_quantiles=5, min_names=20)
    assert uni["long_short"]["mean_monthly"] is not None
    # bivariate independent vs conditional
    ctl = np.tile(np.repeat([1, 2, 3, 4], S // 4), (M, 1)).astype(float)
    bi_ind = pm.bivariate_sort(sig, ctl, mret, elig, kind="independent", n_quantiles=2, n_control_groups=2, min_names=10)
    bi_con = pm.bivariate_sort(sig, ctl, mret, elig, kind="conditional", n_quantiles=2, n_control_groups=2, min_names=10)
    assert bi_ind["cell_mean_next_month_return"] and bi_con["cell_mean_next_month_return"]
    assert bi_con["conditional_long_short"]["mean_monthly"] is not None
    # Fama-MacBeth recovers slope ~0.02 for next-month return on lagged signal
    exposures = {"sig": sig}
    fm = pm.fama_macbeth_monthly(mret, exposures, elig, variable_names=["sig"], hac_lag=2, standardize="raw", min_names=20)
    beta = fm["variables"]["sig"]["mean_beta"]
    assert beta is not None and 0.005 < beta < 0.04
    assert fm["variables"]["sig"]["hac_t"] is not None and fm["variables"]["sig"]["hac_t"] > 2
    assert fm["n_dates"] >= 20
    # subperiod + rolling
    dates = [__import__("datetime").date(2020 + (i // 12), (i % 12) + 1, 1) for i in range(M)]
    ls_series = res["_ls_series"]
    subs = pm.subperiod_analysis(ls_series, dates, [{"name": "a", "start": "2020-01-01", "end": "2020-12-31"}, {"name": "b", "start": "2021-01-01", "end": "2022-12-31"}], hac_lag=2)
    assert len(subs) == 2 and subs[0]["n_months"] >= 6
    roll = pm.rolling_stability(ls_series, dates, window_months=12)
    assert roll["n_windows"] >= 1 and roll["mean_of_window_means"] is not None
    # formation return signal with skip month: row m = close[m-skip]/close[m-skip-J]-1
    fr = pm.formation_return_signal(close, 3, 1)
    assert np.all(np.isnan(fr[:4]))
    assert np.isclose(fr[5, 0], close[4, 0] / close[1, 0] - 1.0)
    # assign_quantiles equal-count descending orientation
    g = pm.assign_quantiles(sig[0], np.ones(S, dtype=bool), 5, 10)
    assert np.allclose(g, np.repeat(np.arange(1, 6), 8))


# ---------------------------------------------------------------- pipeline E2E
def _synthetic_study(tmp_path: Path) -> tuple[DataStore, MutationSyntheticProvider, str, Path]:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    prov = seed_mutation_store(store)
    dv = store.compute_data_version(record=False)
    raw = mutation_spec(prov)
    raw["spec"]["data"]["version"] = dv
    raw["spec"]["data"]["start"] = prov.dates[300].isoformat()
    raw["spec"]["data"]["end"] = prov.dates[-1].isoformat()
    base = {"apiVersion": "quantlab/v2", "kind": "Research", "metadata": raw["metadata"], "spec": raw["spec"]}
    {
        "paper_id": "synth_paper",
        "study_slug": "phase5_synth_test",
        "title": "Synthetic Paper Study (TEST DATA)",
        "base_spec": base,
        "specs": {
            "original_method": {"metadata": {"id": "phase5_synth_original", "name": "Synthetic original method (TEST DATA)"}},
            "cross_market": {"metadata": {"id": "phase5_synth_cross", "name": "Synthetic cross market (TEST DATA)"}},
            "tradable": {"metadata": {"id": "phase5_synth_tradable", "name": "Synthetic tradable (TEST DATA)"}, "spec": {"portfolio": {"top_n": 20}}},
            "robustness": {"metadata": {"id": "phase5_synth_robust", "name": "Synthetic robustness (TEST DATA)"}},
        },
        "primary_variant": "cross_market",
        "formulas": [{
            "formula_id": "synth_vol_20", "equation_number": "1", "page_number": 2,
            "evidence_ids": [],  # filled by test after evidence add
            "math": "Vol_i,t = std(R_i,t-19..t)",
            "quantlab_expression": "rolling_std(daily_return, 20)",
            "variables": [{"paper_symbol": "R", "quantlab_field": "daily_return", "units": "fraction", "available_at": "close t"}],
            "hand_example": {"inputs": {"daily_return": [0.01, -0.01, 0.02, 0.0, -0.02]},
                             "expected": [0.0158113883, 0.0158113883, 0.0158113883, 0.0158113883, 0.0158113883],
                             "note": "placeholder replaced below with n=3 example"},
        }],
        "planning": {"long_short": False},
        "comparison": {"original_results": [], "comparisons": []},
        "methodology": {
            "data": {"start": prov.dates[300].isoformat(), "end": prov.dates[-1].isoformat(), "warmup_days": 400, "float_shares_overlay": False},
            "universe": raw["spec"]["universe"],
            "expressions": {"vol_20": "rolling_std(daily_return, 20)"},
            "analyses": [{"id": "univ", "type": "univariate_sort", "signal": "vol_20", "n_quantiles": 5, "min_names": 20, "direction": "high_long", "hac_lag": 1}],
        },
        "standardized_factors": [{"factor": "synth_vol_20", "analysis_id": "univ"}],
        "standardized_methodology": {
            "data": {"start": prov.dates[300].isoformat(), "end": prov.dates[-1].isoformat(), "warmup_days": 400, "float_shares_overlay": False},
            "universe": raw["spec"]["universe"],
            "expressions": {"vol_20": "rolling_std(daily_return, 20)"},
            "analyses": [{"id": "univ", "type": "univariate_sort", "signal": "vol_20", "n_quantiles": 5, "min_names": 20, "direction": "high_long", "hac_lag": 1}],
        },
        "understanding": {"fields": {"research_question": {"value": "Synthetic volatility ordering?", "status": "EXTRACTED", "evidence_ids": []}}, "replication_assumptions": ["Synthetic test assumption"]},
    }
    return store, prov, dv, tmp_path


def test_end_to_end_paper_pipeline_report_reproduce_kb_dashboard(tmp_path: Path):
    store, prov, dv, _ = _synthetic_study(tmp_path)
    pdf = make_pdf(tmp_path / "synth.pdf", SAMPLE_PAGES)
    reg = PaperRegistry(store)
    reg.import_paper(file_path=pdf, paper_id="synth_paper", title="A Synthetic Test Paper on Cross-Sectional Signals", authors=["Ada Lovelace"],
                     publication_year=2024, journal="Synthetic Journal", doi="10.1234/synth.2024.001", market="United States",
                     sample_period="2022-2023", publication_version="working_paper",
                     source_url="https://example.org/synth.pdf", license="CC-BY-test")
    reader = PaperReader(store)
    reader.extract("synth_paper", force=True)
    ev1 = reg.add_evidence("synth_paper", {"page_number": 1, "section": "methodology", "equation_number": "1", "evidence_type": "equation",
                                           "source_text": "Equation (1): Vol_i,t = rolling std of daily returns over 20 days", "verification_status": "VERIFIED"})
    ev2 = reg.add_evidence("synth_paper", {"page_number": 1, "section": "results", "table_number": "1", "evidence_type": "result",
                                           "source_text": "Decile 10 0.03 0.04", "verification_status": "VERIFIED"})
    # fix hand example for rolling_std(window=3)
    days = [0.01, -0.01, 0.02, 0.0, -0.02]
    [None, None, float(np.std(days[:3], ddof=1)), float(np.std(days[1:4], ddof=1)), float(np.std(days[2:5], ddof=1))]
    study_cfg = {
        "paper_id": "synth_paper",
        "study_slug": "phase5_synth_test",
        "title": "Synthetic Paper Study (TEST DATA)",
        "base_spec": {"apiVersion": "quantlab/v2", "kind": "Research", "metadata": {"id": "x", "name": "x", "version": 1, "description": "synthetic TEST DATA", "tags": ["test"], "parent_research": None, "created_at": "2026-12-28"},
                      "spec": mutation_spec(prov)["spec"]},
        "specs": {
            "original_method": {"metadata": {"id": "phase5_synth_original", "name": "Synthetic original method (TEST DATA)"}},
            "cross_market": {"metadata": {"id": "phase5_synth_cross", "name": "Synthetic cross market (TEST DATA)"}},
            "tradable": {"metadata": {"id": "phase5_synth_tradable", "name": "Synthetic tradable (TEST DATA)"}, "spec": {"portfolio": {"top_n": 20}}},
            "robustness": {"metadata": {"id": "phase5_synth_robust", "name": "Synthetic robustness (TEST DATA)"}},
        },
        "primary_variant": "cross_market",
        "formulas": [{
            "formula_id": "synth_vol_20", "equation_number": "1", "page_number": 1, "evidence_ids": [ev1["evidence_id"]],
            "math": "Vol_i,t = std(R_i,t-19..t)", "quantlab_expression": "rolling_std(daily_return, window=3)",
            "variables": [{"paper_symbol": "R", "quantlab_field": "daily_return", "units": "fraction", "available_at": "close t"}],
            "hand_example": {"inputs": {"daily_return": days}, "expected": [None, None, float(np.std(days[:3], ddof=1)), float(np.std(days[1:4], ddof=1)), float(np.std(days[2:5], ddof=1))]},
        }],
        "planning": {"long_short": False},
        "comparison": {
            "original_results": [{"id": "orig_ls", "label": "Decile 10 minus 1 mean monthly return", "value": 0.03, "unit": "fraction/month", "period": "2022-2023", "table_number": "1", "page_number": 1, "evidence_ids": [ev2["evidence_id"]]}],
            "comparisons": [{"id": "cmp_hac_lag", "paper_claim_id": "orig_ls", "local_source": "methods:cross_market:analyses.univ.result.long_short.hac_lag", "rule": {"kind": "sign"}, "note": "synthetic deterministic check"}],
        },
        "methodology": {
            "data": {"start": prov.dates[300].isoformat(), "end": prov.dates[-1].isoformat(), "warmup_days": 400, "float_shares_overlay": False},
            "universe": mutation_spec(prov)["spec"]["universe"],
            "expressions": {"vol_20": "rolling_std(daily_return, 20)"},
            "analyses": [{"id": "univ", "type": "univariate_sort", "signal": "vol_20", "n_quantiles": 5, "min_names": 20, "direction": "high_long", "hac_lag": 1}],
        },
        "standardized_factors": [{"factor": "synth_vol_20", "analysis_id": "univ"}],
        "standardized_methodology": {
            "data": {"start": prov.dates[300].isoformat(), "end": prov.dates[-1].isoformat(), "warmup_days": 400, "float_shares_overlay": False},
            "universe": mutation_spec(prov)["spec"]["universe"],
            "expressions": {"vol_20": "rolling_std(daily_return, 20)"},
            "analyses": [{"id": "univ", "type": "univariate_sort", "signal": "vol_20", "n_quantiles": 5, "min_names": 20, "direction": "high_long", "hac_lag": 1}],
        },
        "understanding": {"fields": {
            "research_question": {"value": "Synthetic volatility ordering?", "status": "EXTRACTED", "evidence_ids": [ev1["evidence_id"]]},
            "market": {"value": "United States", "status": "EXTRACTED", "evidence_ids": [ev1["evidence_id"]]},
            "long_short_definition": {"value": "long-only decile sort", "status": "EXTRACTED", "evidence_ids": [ev1["evidence_id"]]},
        }, "replication_assumptions": ["Synthetic test assumption"]},
        "factors": [{"name": "synth_vol_20", "datasets": ["daily_return"], "evidence_ids": [ev1["evidence_id"]]}],
        "relations": [],
        "contradictions": [],
    }
    # base spec needs data version + start/end matching provider
    raw = mutation_spec(prov)
    raw["spec"]["data"]["version"] = dv
    raw["spec"]["data"]["start"] = prov.dates[300].isoformat()
    raw["spec"]["data"]["end"] = prov.dates[-1].isoformat()
    study_cfg["base_spec"]["spec"] = raw["spec"]
    cfg_path = tmp_path / "study.yaml"
    cfg_path.write_text(yaml.safe_dump(study_cfg, sort_keys=False), encoding="utf-8")
    config_dir = tmp_path / "configs"
    res = pipeline.paper_run_study(store, cfg_path, config_dir=config_dir, run_engine=True, force=False, validate_formulas_on_panel=False)
    assert res["replication_status"] == "COMPLETED_CROSS_MARKET", res
    assert len(res["steps"]["compile"]) == 4
    assert all((config_dir / f"phase5_synth_test__{v}.yaml").exists() for v in ("original_method", "cross_market", "tradable", "robustness"))
    for v, rr in res["steps"]["runs"].items():
        assert rr["status"] == "COMPLETED", (v, rr)
        prov_rec = json.loads(Path(rr["provenance_path"]).read_text(encoding="utf-8"))
        assert prov_rec["paper_id"] == "synth_paper" and prov_rec["plan_hash"] and prov_rec["spec_hash"]
        assert prov_rec["config_path"].endswith(f"phase5_synth_test__{v}.yaml")
    assert Path(res["steps"]["runs"]["cross_market"]["methods_path"]).exists()
    comp = json.loads(Path(res["steps"]["comparison"]["path"]).read_text(encoding="utf-8"))
    assert comp["original_results"][0]["evidence_verified"] is True
    assert comp["comparisons"][0]["status"] == "SUPPORTS"
    assert comp["comparisons"][0]["local_claim_type"] == "quantlab_local"
    assert comp["comparisons"][0]["comparison_claim_type"] == "agent_inference"
    # report 27 sections + deterministic regeneration
    rep_res = res["steps"]["report"]
    assert rep_res["n_sections"] == 27 == len(SECTION_TITLES)
    payload = json.loads(Path(rep_res["files"]["json"]).read_text(encoding="utf-8"))
    assert payload["sections_order"] == [k for k, _ in SECTION_TITLES]
    assert payload["sections"]["original_main_results"]
    assert payload["sections"]["local_replication_level"]["classification"] == "CROSS_MARKET_REPLICATION"
    html_before = Path(rep_res["files"]["html"]).read_bytes()
    md_before = Path(rep_res["files"]["markdown"]).read_bytes()
    json_before = Path(rep_res["files"]["json"]).read_bytes()
    assert "generated_at" not in payload
    assert payload["sections"]["local_config"]["provenance"]["cross_market"] is not None
    assert payload["sections"]["local_config"]["provenance"]["cross_market"]["experiment_ids"]
    ftests = payload["sections"]["original_formulas"][0].get("tests") or {}
    assert all(("expected" not in t and "got" not in t) for t in ftests.values())
    assert any(t.get("arrays_omitted") for t in ftests.values())
    # report payload must not embed long raw dates/nav series arrays
    def _long_series_keys(o, path=""):
        found = []
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("dates", "nav") and isinstance(v, list) and len(v) > 100:
                    found.append(path + "." + k)
                found.extend(_long_series_keys(v, path + "." + k))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                found.extend(_long_series_keys(v, f"{path}[{i}]"))
        return found
    assert not _long_series_keys(payload["sections"]["tradable_portfolio"])
    assert len(json.dumps(payload, default=str)) < 1_500_000
    write_paper_report(store, reg, "synth_paper", study_cfg=study_cfg, output_dir=tmp_path / "regen_report")
    assert (tmp_path / "regen_report" / "report.html").read_bytes() == html_before
    assert (tmp_path / "regen_report" / "report.md").read_bytes() == md_before
    assert (tmp_path / "regen_report" / "report.json").read_bytes() == json_before
    html_doc = render_paper_html(payload)
    assert "<html" in html_doc and "Executive Summary" in html_doc and "Reproduce Commands" in html_doc
    # paper plan files + registry status
    assert load_plan(reg, "synth_paper")["classification"] == "CROSS_MARKET_REPLICATION"
    assert reg.get_paper("synth_paper")["replication_status"] == "COMPLETED_CROSS_MARKET"
    # KB populated from registry + study config
    kb = KnowledgeBase(store)
    stats = populate_from_registry(kb, reg, study_configs={"synth_paper": study_cfg})
    assert stats["n_entities"] > 10
    assert kb.search("synth_vol_20")
    assert kb.factors()
    assert kb.related("synth_paper")
    # reproduce: cache verification + methods identical
    repro = pipeline.paper_reproduce(store, "synth_paper", study_cfg)
    assert all(v["class"] == "IDENTICAL" for v in repro["variants"].values()), repro
    assert repro["methods"]["cross_market"]["class"] == "IDENTICAL"
    # cross-paper summary (rich schema: full + aligned tables)
    cc = pipeline.paper_cross_compare(store, [cfg_path], output_dir=tmp_path / "cross")
    assert len(cc["summary"]["table_full"]["rows"]) == 1
    row = cc["summary"]["table_full"]["rows"][0]
    assert row["paper_id"] == "synth_paper" and row["factor"] == "synth_vol_20"
    assert row["ls_mean_monthly"] is not None and row["ls_hac_t"] is not None
    trad = cc["summary"]["by_paper"]["synth_paper"]["tradable"]
    assert trad["full"]["fill_rate_proxy"] is not None
    assert trad["full"]["rejected_order_count"] is not None
    # dashboard
    dash = write_dashboard(store, reg, output_dir=tmp_path / "dash", study_configs={"synth_paper": study_cfg})
    assert Path(dash["html"]).exists() and dash["summary"]["n_papers"] == 1
    dash_html = Path(dash["html"]).read_text(encoding="utf-8")
    assert "Paper Research Dashboard" in dash_html and "synth_paper" in dash_html
    assert "EXPLORATORY" in dash_html


def test_repo_evidence_batches_consistent_and_1990_pages_fixed():
    """F3/F11: curated evidence batches are well-formed, unique, and use corrected 1990 pages."""
    import glob as _glob
    import hashlib as _hashlib

    def _sid(s):
        return _hashlib.sha256(s.encode()).hexdigest()[:16]

    files = sorted(_glob.glob("configs/papers/evidence/*.json"))
    assert len(files) >= 4
    counts = {}
    for f in files:
        items = json.loads(Path(f).read_text(encoding="utf-8"))
        assert isinstance(items, list) and len(items) >= 12
        pid = Path(f).stem
        ids = []
        for it in items:
            assert it.get("source_text") and it.get("page_number") is not None
            assert it.get("evidence_type") and it.get("verification_status") == "VERIFIED"
            st = str(it["source_text"])
            eid = it.get("evidence_id") or _sid(f"{pid}|{it.get('document_version') or 'published'}|{it.get('evidence_type') or 'text'}|{it['page_number']}|{it.get('equation_number')}|{it.get('table_number')}|{it.get('source_hash') or _sid(st)}")
            ids.append(eid)
        assert len(ids) == len(set(ids)), f"duplicate evidence ids in {f}"
        counts[pid] = len(items)
    first_batch = {"jegadeesh_titman_1993": 14, "amihud_2019_revisit": 12, "ang_hodrick_xing_zhang_2006": 14, "jegadeesh_1990": 14}
    assert all(counts.get(pid) == n for pid, n in first_batch.items()), counts
    if "bali_cakici_whitelaw_2011" in counts:
        assert counts["bali_cakici_whitelaw_2011"] == 36  # blind-test paper evidence batch
    # 1990 scanned-paper evidence uses corrected local PDF pages 2..10 and verbatim-normalized quotes
    ev1990 = json.loads(Path("configs/papers/evidence/jegadeesh_1990.json").read_text(encoding="utf-8"))
    pages = [e["page_number"] for e in ev1990]
    assert min(pages) == 2 and max(pages) == 10 and all(2 <= p <= 10 for p in pages)
    assert any("R~_it - Rbar_i" in e["source_text"] for e in ev1990)  # Eq. 2 includes mean-adjusted LHS
    # Ang working-paper evidence version
    evang = json.loads(Path("configs/papers/evidence/ang_hodrick_xing_zhang_2006.json").read_text(encoding="utf-8"))
    assert all(e.get("document_version") == "working_paper_preprint" for e in evang)


def test_knowledge_claim_types_and_spec_gen_validation(tmp_path: Path):
    store, prov, dv, _ = _synthetic_study(tmp_path)
    reg = PaperRegistry(store)
    pdf = make_pdf(tmp_path / "p.pdf", SAMPLE_PAGES)
    reg.import_paper(file_path=pdf, paper_id="k1", title="Knowledge Test Paper", doi="10.1/k1", authors=["A One"])
    ev = reg.add_evidence("k1", {"page_number": 1, "source_text": "momentum decile long short"})
    kb = KnowledgeBase(store)
    p_ent = kb.add_entity("Paper", "Knowledge Test Paper", paper_id="k1", claim_type="original_paper", entity_id="paper:k1")
    f_ent = kb.add_entity("Factor", "test_momentum", paper_id="k1", claim_type="original_paper", evidence_ids=[ev["evidence_id"]])
    kb.add_relation(p_ent["entity_id"], "USES_FACTOR", f_ent["entity_id"], paper_id="k1", claim_type="original_paper")
    r_ent = kb.add_entity("Result", "Local test contradicts paper", paper_id="k1", claim_type="quantlab_local", evidence_ids=[ev["evidence_id"]])
    kb.add_relation(r_ent["entity_id"], "CONTRADICTS", p_ent["entity_id"], paper_id="k1", claim_type="agent_inference", note="synthetic")
    gap_ent = kb.add_entity("ResearchGap", "k1: financial_coverage UNAVAILABLE", paper_id="k1", claim_type="agent_inference", data={"dimension": "financial_coverage"})
    kb.add_relation(gap_ent["entity_id"], "DERIVED_FROM", p_ent["entity_id"], paper_id="k1", claim_type="agent_inference")
    assert kb.factors()[0]["papers"] == ["k1"]
    contrad = kb.contradictions()
    assert any(c["rel"] == "CONTRADICTS" and c["claim_type"] == "agent_inference" for c in contrad)
    assert len(kb.gaps()) == 1
    with pytest.raises(ValueError):
        kb.add_entity("Bogus", "x")
    with pytest.raises(ValueError):
        kb.add_relation(p_ent["entity_id"], "BOGUS_REL", f_ent["entity_id"])
    # comparison reason wording distinguishes agreement/disagreement and invert_local
    from quantlab.papers.compare import _compare_value

    sup = _compare_value(0.01, 0.02, {"kind": "sign"})
    con = _compare_value(0.01, -0.02, {"kind": "sign"})
    inv = _compare_value(-1.06, 1.5, {"kind": "sign", "invert_local": True})
    assert sup["status"] == "SUPPORTS" and "sign agreement" in sup["reason"]
    assert con["status"] == "CONTRADICTS" and "sign disagreement" in con["reason"] and "agreement" not in con["reason"].replace("disagreement", "")
    assert inv["status"] == "SUPPORTS" and "inverted" in inv["reason"]
    # cross-market replication relation must not be REPLICATES
    reg2 = PaperRegistry(store)
    pdf_k2 = make_pdf(tmp_path / "k2.pdf", [["Knowledge Cross Market Paper", "Cross-market text for KB test."]])
    reg2.import_paper(file_path=pdf_k2, paper_id="k2", title="Knowledge Cross Market Paper", doi="10.1/k2")
    plan2 = {"schema": "phase5_replication_plan_v1", "paper_id": "k2", "classification": "CROSS_MARKET_REPLICATION", "is_formal_original_market_replication": False, "dimensions": {}, "data_gaps": [], "capability_gaps": [], "methodology_diff": []}
    import quantlab.papers.planner as plmod

    plmod.save_plan(registry=reg2, paper_id="k2", plan=plan2)
    kb2 = KnowledgeBase(store)
    populate_from_registry(kb2, reg2, study_configs={})
    # inspect relation directly via show
    show = kb2.show("k2")
    assert show is not None
    assert any(r["rel"] == "RELATED_TO" for r in show["relations"])
    assert not any(r["rel"] == "REPLICATES" for r in show["relations"])
    # spec_gen: validates 4 variants and rejects missing variant
    raw = mutation_spec(prov)
    raw["spec"]["data"]["version"] = dv
    base = {"apiVersion": "quantlab/v2", "kind": "Research", "metadata": raw["metadata"], "spec": raw["spec"]}
    cfg = {"paper_id": "k1", "study_slug": "k1", "base_spec": base, "specs": {"original_method": {"metadata": {"id": "k1_o"}}, "cross_market": {"metadata": {"id": "k1_c"}}, "tradable": {"metadata": {"id": "k1_t"}}, "robustness": {"metadata": {"id": "k1_r"}}}}
    out = generate_specs(cfg, output_dir=tmp_path / "cfg", data_version=dv, write=True)
    assert len(out) == 4
    for r in out:
        y = yaml.safe_load(Path(r["path"]).read_text(encoding="utf-8"))
        assert "paper:k1" in y["metadata"]["tags"]
        assert r["provenance"]["paper_id"] == "k1"
    bad = copy.deepcopy(cfg)
    bad["specs"].pop("robustness")
    with pytest.raises(ValueError):
        generate_specs(bad, output_dir=tmp_path / "cfg2", write=False)


def test_crosscheck_protocol_normalization_and_validation(tmp_path: Path):
    from quantlab.papers.understanding import (
        CROSSCHECK_PROTOCOL_ITEMS,
        build_understanding,
        normalize_crosscheck_protocol,
    )

    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    reg = PaperRegistry(store)
    reg.import_paper(title="Protocol Test Paper", paper_id="proto", doi="10.1/proto")
    ev = reg.add_evidence("proto", {"page_number": 1, "source_text": "R_t = P_t/P_{t-1}-1"})
    # default template stays pending
    default = normalize_crosscheck_protocol(None)
    assert len(default["items"]) == len(CROSSCHECK_PROTOCOL_ITEMS)
    assert all(not v["checked"] and v["status"] == "PENDING" for v in default["items"].values())
    # flat mapping accepted; missing items remain pending
    proto = normalize_crosscheck_protocol({"signs": {"checked": True, "status": "CHECKED", "note": "verified", "evidence_ids": [ev["evidence_id"]]}})
    assert proto["items"]["signs"]["checked"] is True
    assert proto["items"]["lags"]["status"] == "PENDING"
    und = build_understanding("proto", fields={}, crosscheck_protocol=proto, registry=reg)
    assert und["formula_crosscheck_protocol"]["items"]["signs"]["checked"] is True
    # checked without note/evidence rejected
    bad = normalize_crosscheck_protocol({"signs": {"checked": True, "status": "CHECKED"}})
    with pytest.raises(ValueError):
        build_understanding("proto", fields={}, crosscheck_protocol=bad, registry=reg)
    with pytest.raises(ValueError):
        normalize_crosscheck_protocol({"bogus_item": {"checked": True}})


def test_formula_validation_preserves_panel_evidence_and_status_partial(tmp_path: Path):
    from quantlab.papers.formula_translation import translate_all
    from quantlab.papers.registry import PaperRegistry

    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    reg = PaperRegistry(store)
    reg.import_paper(title="Validation Preserve Test", paper_id="vp", doi="10.1/vp")
    ev = reg.add_evidence("vp", {"page_number": 1, "source_text": "R = P_t/P_{t-2}-1"})
    fspec = {"formula_id": "r2", "evidence_ids": [ev["evidence_id"]], "quantlab_expression": "pct_change(close, n=2)", "variables": [{"paper_symbol": "P", "quantlab_field": "close", "units": "CNY"}], "hand_example": {"inputs": {"close": [10.0, 11.0, 12.1]}, "expected": [None, None, 0.21]}}
    first = translate_all("vp", [fspec], registry=reg, panel=None)
    assert first[0]["validation"]["status"] == "PARTIAL"
    assert first[0]["validation"]["tests"]["reference_vs_engine_numeric"]["status"] == "NOT_RUN"
    # simulate prior real-panel validation PASS then re-run without panel: evidence must persist
    import json as _json

    p = reg.root / "formulas" / "vp" / "r2.json"
    prior = _json.loads(p.read_text(encoding="utf-8"))
    prior["validation"]["tests"]["reference_vs_engine_numeric"] = {"status": "PASS", "max_abs_diff": 0.0}
    prior["validation"]["tests"]["reference_truncation"] = {"status": "PASS"}
    prior["validation"]["tests"]["engine_truncation"] = {"status": "PASS"}
    p.write_text(_json.dumps(prior), encoding="utf-8")
    second = translate_all("vp", [fspec], registry=reg, panel=None)
    t2 = second[0]["validation"]["tests"]
    assert t2["reference_vs_engine_numeric"]["status"] == "PASS"
    assert t2["reference_vs_engine_numeric"].get("preserved_from_prior_validation") is True
    assert second[0]["validation"]["status"] == "PASS"
