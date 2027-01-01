"""Phase 8.4.2 read-only Web API support for custom research factor assets (TEST DATA only)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tests.phase8_helpers import client_for, make_workspace

MODE_H = {"X-QuantLab-Mode": "FORWARD_PAPER"}


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _seed_custom_factor(artifacts: Path) -> None:
    rid = "web_custom_research"
    fid = "demo_custom_momentum"
    ver = "1.0.0"
    vdir = artifacts / "research" / rid / "factors" / fid / "versions" / ver
    _write_json(vdir / "metadata.json", {
        "schema": "quantlab.custom_factor.v1",
        "factor_id": fid,
        "factor_name": "Demo custom momentum",
        "factor_version": ver,
        "description": "Synthetic TEST DATA custom factor for web read-only view",
        "mathematical_definition": "trailing mean(daily_return, window)",
        "required_fields": ["daily_return"],
        "lookback": 5,
        "frequency": "daily",
        "parameters": {"window": 5},
        "author_type": "agent",
        "source_type": "AGENT_GENERATED",
        "source_reference": "TEST_DATA prompt",
        "definition_type": "python",
        "expression": None,
        "direction": "higher_is_better",
        "hypothesis": "H1 synthetic TEST DATA",
        "research_id": rid,
        "code_hash": "a" * 64,
        "python_code_hash": "a" * 64,
        "metadata_hash": "b" * 64,
        "content_hash": "c" * 64,
        "dependency_version": {"package_version": "0.1.0"},
        "lifecycle_status": "RESEARCHED",
        "validation_status": "PASS",
        "validation_passed": True,
        "created_at": "2027-01-01T00:00:00Z",
        "registered_at": "2027-01-01T00:00:00Z",
    })
    (vdir / "factor.py").write_text(
        "from quantlab.lab.custom_factor import CustomFactor\n\nclass Factor(CustomFactor):\n"
        "    factor_id = 'demo_custom_momentum'\n"
        "    factor_version = '1.0.0'\n"
        "    # TEST DATA example source (read-only web view)\n",
        encoding="utf-8",
    )
    _write_json(vdir / "validation.json", {
        "schema": "quantlab.factor_validation.v1",
        "status": "PASS",
        "passed": True,
        "summary": {"PASS": 18, "WARN": 1, "FAIL": 0, "SKIP": 0},
        "failed_checks": [],
        "validated_at": "2027-01-01T00:02:00Z",
        "elapsed_seconds": 3.2,
        "next_actions": ["uv run quantlab factor run --research-id web_custom_research --factor-id demo_custom_momentum --json"],
        "warnings": ["Validation checks cannot alone prove absence of look-ahead."],
        "checks": [
            {"check_id": "truncation_check", "status": "PASS", "critical": True, "detail": "trailing-only invariance holds"},
            {"check_id": "resource_limits", "status": "WARN", "critical": False, "detail": "trusted subprocess: filesystem & network isolation NOT enforced"},
            {"check_id": "duplicate_factor", "status": "WARN", "critical": False, "detail": "non-blocking built-in duplicate disclosure: duplicate to builtin momentum_5"},
        ],
    })
    _write_json(vdir / "runs.json", [{
        "run_id": "factor_demo_custom_momentum_1.0.0_weekly_20270101T000300000000Z",
        "experiment_id": "factor_demo_custom_momentum_1.0.0_weekly_20270101T000300000000Z",
        "factor_id": fid,
        "factor_version": ver,
        "factor_code_hash": "a" * 64,
        "data_version": "dv_test_2",
        "start": "2023-01-01",
        "end": "2024-06-01",
        "horizon": 5,
        "frequency": "weekly",
        "parameters": {"window": 5},
        "metrics": {"mean_rank_ic": 0.0123, "hac_t": 1.45, "coverage_ratio": 0.97, "mean_one_way_turnover": 0.42},
        "result_path": str(artifacts / "research" / rid / "metrics" / "factor_run.json"),
        "values_info": {"values_path": str(vdir / "values" / "run.parquet")},
        "execution_id": "exec_web_1",
        "backend": "trusted_subprocess",
        "isolation_claim": "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX",
        "created_at": "2027-01-01T00:03:00Z",
    }])
    _write_json(vdir / "reproductions.json", [{
        "reproduced_at": "2027-01-01T00:05:00Z",
        "run_id": "factor_demo_custom_momentum_1.0.0_weekly_20270101T000300000000Z",
        "classification": "IDENTICAL",
        "identical": True,
        "metrics_max_abs_diff": 0.0,
        "data_version_recorded": "dv_test_2",
        "data_version_reproduced": "dv_test_2",
        "code_hash": "a" * 64,
        "execution_id": "exec_web_1",
    }])
    _write_json(vdir / "lifecycle.json", [
        {"status": "DRAFT", "at": "2027-01-01T00:00:00Z", "reason": "registered", "actor": "quantlab"},
        {"status": "VALIDATING", "at": "2027-01-01T00:02:00Z", "reason": "validation started", "actor": "quantlab"},
        {"status": "VALIDATED", "at": "2027-01-01T00:02:01Z", "reason": "all validation checks passed", "actor": "quantlab"},
        {"status": "RESEARCHED", "at": "2027-01-01T00:03:00Z", "reason": "evaluated (exploratory)", "actor": "quantlab"},
    ])
    _write_json(artifacts / "research" / rid / "execution" / "exec_web_1" / "record.json", {
        "execution_id": "exec_web_1",
        "kind": "factor_run",
        "mode": "factor",
        "research_id": rid,
        "factor_id": fid,
        "factor_version": ver,
        "status": "SUCCEEDED",
        "backend": "trusted_subprocess",
        "isolation_claim": "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX",
        "approved": True,
        "approval": {"approval_id": "apr_test", "approver": "coordinator", "review_hash": "d" * 64},
        "data_version": "dv_test_2",
        "created_at": "2027-01-01T00:03:00Z",
        "started_at": "2027-01-01T00:03:01Z",
        "finished_at": "2027-01-01T00:03:05Z",
        "wall_seconds": 4.2,
        "cpu_time_s": 3.1,
        "peak_memory_mb": 180.5,
        "exit_code": 0,
        "resource_limits_requested": {"profile": "factor_compute", "cpu_cores": 4, "memory_mb": 8192, "timeout_seconds": 900},
        "limits_not_enforced": ["filesystem_isolation", "network_isolation"],
        "reason": "unit seeded execution reason",
        "warnings": ["unit seeded warning"],
        "stdout": "ok",
        "stderr": "",
    })
    _write_json(artifacts / "research" / rid / "experiments" / "exp_web_1.json", {
        "experiment_id": "exp_web_1",
        "experiment_name": "factor_demo_custom_momentum_1.0.0_weekly",
        "status": "SUCCEEDED",
        "created_at": "2027-01-01T00:03:00Z",
        "dataset_version": "dv_test_2",
        "factor_id": fid,
        "factor_version": ver,
        "factor_code_hash": "a" * 64,
        "factor_definition": {"factor_id": fid, "factor_version": ver},
        "metrics": {"mean_rank_ic": 0.0123, "hac_t": 1.45},
        "conclusion": "EXPLORATORY factor evaluation recorded; not an alpha verdict.",
        "warnings": ["2016-2025 history EXPLORATORY"],
    })


def _hash_tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def test_web_custom_factor_assets_read_only(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    artifacts = Path(cfg.settings.artifacts_dir)
    _seed_custom_factor(artifacts)
    before = _hash_tree(artifacts / "research" / "web_custom_research")
    c = client_for(cfg)

    lst = c.get("/api/v1/factors?q=demo_custom", headers=MODE_H)
    assert lst.status_code == 200, lst.text[:300]
    body = lst.json()
    custom = next((x for x in body["items"] if x["factor_id"] == "demo_custom_momentum"), None)
    assert custom is not None
    assert custom["source"] == "custom_research" and custom["is_agent_generated"] is True
    assert custom["family"] == "Custom Research"
    assert custom["factor_version"] == "1.0.0" and custom["validation_status"] == "PASS"
    assert custom["lifecycle"] == "RESEARCHED"
    assert custom["rank_ic"] == 0.0123 and custom["hac_t"] == 1.45
    assert custom["formal_strategy_library"].startswith("NOT_PROMOTED")
    assert body["facets"]["families"] and any(f["family"] == "Custom Research" for f in body["facets"]["families"])
    assert body["read_only"] is True and body["data_mode"] == "FORWARD_PAPER"
    # family filter works for custom research family
    fam = c.get("/api/v1/factors?family=Custom%20Research", headers=MODE_H).json()
    assert any(x["factor_id"] == "demo_custom_momentum" for x in fam["items"])
    assert all(x["family"] == "Custom Research" for x in fam["items"])

    det = c.get("/api/v1/factors/demo_custom_momentum", headers=MODE_H)
    assert det.status_code == 200, det.text[:400]
    d = det.json()
    assert d["available"] is True and d["read_only"] is True
    f = d["factor"]
    assert f["factor_id"] == "demo_custom_momentum" and f["source"] == "custom_research"
    cf = d["sections"]["custom_factor"]
    assert cf["research_id"] == "web_custom_research"
    assert cf["definition_type"] == "python" and "class Factor" in cf["python_code"]
    assert cf["code_hash"] == "a" * 64 and cf["content_hash"] == "c" * 64
    assert cf["validation"]["status"] == "PASS"
    assert cf["validation"]["failed_checks"] == []
    dup_warn = next(w for w in cf["validation"]["warning_checks"] if w["check_id"] == "duplicate_factor")
    assert "non-blocking built-in duplicate disclosure" in dup_warn["detail"]
    assert len(cf["runs"]) == 1
    run = cf["runs"][0]
    assert run["run_id"].startswith("factor_demo_custom_momentum")
    assert run["execution"]["status"] == "SUCCEEDED"
    assert run["execution"]["backend"] == "trusted_subprocess"
    assert run["execution"]["isolation_claim"] == "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX"
    assert run["execution"]["wall_seconds"] == 4.2 and run["execution"]["peak_memory_mb"] == 180.5
    assert "filesystem_isolation" in run["execution"]["limits_not_enforced"]
    assert cf["experiments"][0]["experiment_id"] == "exp_web_1"
    assert cf["reproduction"]["status"] == "IDENTICAL"
    assert cf["reproduction"]["latest"]["classification"] == "IDENTICAL"
    assert cf["failure_reason"] is None
    assert cf["latest_execution"]["approved"] is True and cf["latest_execution"]["approver"] == "coordinator"
    assert cf["report"]["result_path"].endswith("factor_run.json")
    # artifact paths are relativized (never absolute local paths)
    assert not str(cf["report"]["result_path"]).startswith("/")
    assert str(cf["report"]["result_path"]).startswith("artifacts/research/")
    assert not str(cf["report"]["values_path"]).startswith("/")
    # execution reason/warnings/output tail are surfaced (why a run failed/unavailable)
    assert run["execution"]["reason"] == "unit seeded execution reason"
    assert "unit seeded warning" in run["execution"]["warnings"]
    assert run["execution"]["stdout_tail"] == "ok"
    assert d["sections"]["forward_validation"]["status"] == "NOT_FORWARD_VALIDATED"
    assert any("NOT an OS sandbox" in n for n in d["sections"]["limitations"]["notes"])
    assert d["sections"]["source_paper"]["research_source"] == "custom_research:AGENT_GENERATED"

    # unknown factor still 404
    assert c.get("/api/v1/factors/no_such_custom_factor", headers=MODE_H).status_code == 404
    # read-only: non-safe methods rejected, artifacts bytes unchanged
    assert c.post("/api/v1/factors/demo_custom_momentum", headers=MODE_H).status_code == 405
    assert c.delete("/api/v1/factors/demo_custom_momentum", headers=MODE_H).status_code == 405
    after = _hash_tree(artifacts / "research" / "web_custom_research")
    assert before == after


def test_web_custom_factor_failure_reason_and_demo_isolation(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    artifacts = Path(cfg.settings.artifacts_dir)
    _seed_custom_factor(artifacts)
    # mark validation FAIL with failed checks to surface failure reason
    vpath = artifacts / "research" / "web_custom_research" / "factors" / "demo_custom_momentum" / "versions" / "1.0.0" / "metadata.json"
    meta = json.loads(vpath.read_text())
    meta["validation_status"] = "FAIL"
    meta["validation_passed"] = False
    meta["lifecycle_status"] = "VALIDATING"
    vpath.write_text(json.dumps(meta), encoding="utf-8")
    val_path = vpath.parent / "validation.json"
    val = json.loads(val_path.read_text())
    val["status"] = "FAIL"
    val["passed"] = False
    val["failed_checks"] = ["truncation_check"]
    for chk in val["checks"]:
        if chk["check_id"] == "truncation_check":
            chk["status"] = "FAIL"
            chk["detail"] = "truncation invariance FAILED: look-ahead leak"
    val_path.write_text(json.dumps(val), encoding="utf-8")
    c = client_for(cfg)
    d = c.get("/api/v1/factors/demo_custom_momentum", headers=MODE_H).json()
    assert d["factor"]["validation_status"] == "FAIL"
    assert d["factor"]["failure_reason"] and "truncation_check" in d["factor"]["failure_reason"]
    assert d["sections"]["custom_factor"]["failure_reason"]
    # DEMO mode is isolated: custom artifacts are not exposed in synthetic demo data
    demo = c.get("/api/v1/factors", headers={"X-QuantLab-Mode": "DEMO"})
    assert demo.status_code == 200
    body = demo.json()
    assert body.get("synthetic_demo") is True
    assert all(x.get("source") != "custom_research" for x in body.get("items", []))
