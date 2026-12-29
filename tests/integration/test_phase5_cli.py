"""Phase 5 paper/knowledge CLI contract tests (offline; synthetic fixtures only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.phase5_helpers import SAMPLE_PAGES, make_pdf

runner = CliRunner()


def _cli(data_dir: Path, art_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), "--artifacts-dir", str(art_dir), *args])


@pytest.fixture
def paper_env(tmp_path: Path):
    data_dir, art_dir = tmp_path / "data", tmp_path / "artifacts"
    store = DataStore(Settings(data_dir=data_dir, artifacts_dir=art_dir))
    store.init()
    pdf = make_pdf(tmp_path / "paper.pdf", SAMPLE_PAGES)
    return data_dir, art_dir, pdf, tmp_path


def test_cli_paper_import_list_extract_read_evidence_render_and_kb(paper_env):
    data_dir, art_dir, pdf, tmp = paper_env
    imp = _cli(data_dir, art_dir, "paper", "import", "--file", str(pdf), "--paper-id", "cli_synth", "--title", "CLI Synthetic Test Paper", "--authors", "Ada Lovelace,Alan Turing", "--year", "2024", "--doi", "10.1234/cli.synth", "--market", "United States", "--json")
    assert imp.exit_code == 0, imp.output
    pi = json.loads(imp.output)
    assert pi["success"] is True and pi["paper"]["paper_id"] == "cli_synth"
    # duplicate import idempotent
    dup = _cli(data_dir, art_dir, "paper", "import", "--file", str(pdf), "--title", "CLI Synthetic Test Paper", "--doi", "10.1234/cli.synth", "--json")
    assert dup.exit_code == 0
    assert json.loads(dup.output)["status"] == "duplicate"
    # list/show/search/inspect/versions/status
    lst = _cli(data_dir, art_dir, "paper", "list", "--json")
    assert lst.exit_code == 0 and json.loads(lst.output)["metrics"]["n_papers"] == 1
    for cmd in (["show", "--paper-id", "cli_synth"], ["inspect", "--paper-id", "cli_synth"], ["versions", "--paper-id", "cli_synth"], ["status"], ["search", "--query", "synthetic"]):
        r = _cli(data_dir, art_dir, "paper", *cmd, "--json")
        assert r.exit_code == 0, (cmd, r.output)
    # extract / sections / read / tables / equations / references
    ex = _cli(data_dir, art_dir, "paper", "extract", "--paper-id", "cli_synth", "--force", "--json")
    assert ex.exit_code == 0, ex.output
    exd = json.loads(ex.output)
    assert exd["extraction_status"] == "EXTRACTED"
    sec = _cli(data_dir, art_dir, "paper", "sections", "--paper-id", "cli_synth", "--json")
    assert sec.exit_code == 0 and any(s["name"] == "methodology" for s in json.loads(sec.output)["sections"])
    rd = _cli(data_dir, art_dir, "paper", "read", "--paper-id", "cli_synth", "--page", "1", "--max-chars", "120", "--json")
    assert rd.exit_code == 0
    rdd = json.loads(rd.output)
    assert rdd["truncated"] is True and len(rdd["text"]) == 120
    rd2 = _cli(data_dir, art_dir, "paper", "read", "--paper-id", "cli_synth", "--section", "abstract", "--json")
    assert rd2.exit_code == 0 and "synthetic test factor" in json.loads(rd2.output)["text"]
    tb = _cli(data_dir, art_dir, "paper", "tables", "--paper-id", "cli_synth", "--json")
    assert tb.exit_code == 0 and json.loads(tb.output)["metrics"]["n_tables"] >= 1
    eq = _cli(data_dir, art_dir, "paper", "equations", "--paper-id", "cli_synth", "--json")
    assert eq.exit_code == 0 and json.loads(eq.output)["metrics"]["n_candidates"] >= 1
    rnd = _cli(data_dir, art_dir, "paper", "render", "--paper-id", "cli_synth", "--page", "1", "--output", str(tmp / "p1.png"), "--json")
    assert rnd.exit_code == 0 and (tmp / "p1.png").exists()
    # evidence add/list
    ev = _cli(data_dir, art_dir, "paper", "add-evidence", "--paper-id", "cli_synth", "--page", "1", "--section", "methodology", "--equation", "1", "--type", "equation", "--source-text", "Equation (1): R_i,t = close_i,t / close_i,t-20 - 1", "--method", "pdfplumber", "--status", "VERIFIED", "--confidence", "high", "--json")
    assert ev.exit_code == 0, ev.output
    evd = json.loads(ev.output)["evidence"]
    assert evd["evidence_id"] and evd["source_hash"]
    evl = _cli(data_dir, art_dir, "paper", "evidence", "--paper-id", "cli_synth", "--type", "equation", "--json")
    assert evl.exit_code == 0 and json.loads(evl.output)["metrics"]["n_evidence"] == 1
    # analyze with config (understanding + formulas) + plan + formula + gaps
    cfg = {
        "paper_id": "cli_synth",
        "base_spec": {"apiVersion": "quantlab/v2", "kind": "Research", "metadata": {"id": "x", "name": "x", "version": 1, "description": "synthetic TEST DATA", "tags": [], "parent_research": None, "created_at": "2026-12-28"}, "spec": {}},
        "specs": {},
        "understanding": {"fields": {"research_question": {"value": "Synthetic test question?", "status": "VERIFIED", "evidence_ids": [evd["evidence_id"]]}}},
        "formulas": [{"formula_id": "synth_ret", "page_number": 1, "equation_number": "1", "evidence_ids": [evd["evidence_id"]], "math": "R = P_t/P_{t-2}-1", "quantlab_expression": "pct_change(close, n=2)",
                      "variables": [{"paper_symbol": "P", "quantlab_field": "close", "units": "CNY"}],
                      "hand_example": {"inputs": {"close": [10.0, 11.0, 12.1]}, "expected": [None, None, 0.21]}}],
        "planning": {"long_short": True},
    }
    cfg_path = tmp / "study.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    an = _cli(data_dir, art_dir, "paper", "analyze", "--paper-id", "cli_synth", "--config", str(cfg_path), "--json")
    assert an.exit_code == 0, an.output
    andata = json.loads(an.output)
    assert andata["success"] is True
    assert andata["formula_translations"][0]["validation_status"] in ("PASS", "PARTIAL")
    assert andata["formula_translations"][0]["tests"]["hand_example"]["status"] == "PASS"
    fm = _cli(data_dir, art_dir, "paper", "formula", "--paper-id", "cli_synth", "--json")
    assert fm.exit_code == 0 and json.loads(fm.output)["metrics"]["n_formulas"] == 1
    for sub in ("feasibility", "plan", "gaps"):
        r = _cli(data_dir, art_dir, "paper", sub, "--paper-id", "cli_synth", "--config", str(cfg_path), "--json")
        assert r.exit_code == 0, (sub, r.output)
    plan = json.loads(_cli(data_dir, art_dir, "paper", "plan", "--paper-id", "cli_synth", "--config", str(cfg_path), "--json").output)
    assert plan["plan"]["classification"] == "CROSS_MARKET_REPLICATION"
    assert Path(plan["artifacts"]["data_gap_report"]).exists()
    # cross-compare CLI must emit the unified rich schema keys (table_full/table_aligned)
    cc = _cli(data_dir, art_dir, "paper", "cross-compare", "--configs", str(cfg_path), "--json")
    assert cc.exit_code == 0, cc.output
    ccd = json.loads(cc.output)
    assert ccd["success"] is True and ccd["metrics"]["n_rows"] == 0 and ccd["metrics"]["n_rows_aligned"] == 0
    # report + dashboard + KB
    rep = _cli(data_dir, art_dir, "paper", "report", "--paper-id", "cli_synth", "--config", str(cfg_path), "--json")
    assert rep.exit_code == 0, rep.output
    repd = json.loads(rep.output)
    assert repd["metrics"]["n_sections"] == 27 and Path(repd["artifacts"]["html"]).exists()
    dash = _cli(data_dir, art_dir, "paper", "dashboard", "--config-dir", str(tmp), "--json")
    assert dash.exit_code == 0, dash.output
    assert Path(json.loads(dash.output)["artifacts"]["html"]).exists()
    kr = _cli(data_dir, art_dir, "knowledge", "rebuild", "--config-dir", str(tmp), "--json")
    assert kr.exit_code == 0, kr.output
    assert json.loads(kr.output)["metrics"]["n_entities"] > 0
    for sub in (["search", "--query", "synthetic"], ["show", "--entity", "cli_synth"], ["related", "--entity", "cli_synth"], ["factors"], ["contradictions"], ["gaps"], ["stats"]):
        r = _cli(data_dir, art_dir, "knowledge", *sub, "--json")
        assert r.exit_code == 0, (sub, r.output)
    # missing full text metadata-only import -> ACCESS_BLOCKED
    r = _cli(data_dir, art_dir, "paper", "import", "--paper-id", "cli_blocked", "--title", "Blocked Metadata Only", "--doi", "10.1234/blocked", "--json")
    assert r.exit_code == 0
    b = json.loads(r.output)
    assert b["paper"]["extraction_status"] == "NO_FILE" and b["paper"]["replication_status"] == "ACCESS_BLOCKED"
