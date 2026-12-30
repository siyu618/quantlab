"""Optional real production read-only verification (skipped unless QUANTLAB_PHASE8_REAL_ROOT is set).

Run with:  QUANTLAB_PHASE8_REAL_ROOT="$HOME/quantlab" uv run pytest tests/integration/test_phase8_web_real.py -q
This test opens production DBs strictly read-only and verifies byte-identical hashes before/after.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

ROOT = os.environ.get("QUANTLAB_PHASE8_REAL_ROOT")
pytestmark = pytest.mark.skipif(not ROOT or not Path(ROOT).exists(), reason="QUANTLAB_PHASE8_REAL_ROOT not set")


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def test_real_production_read_only() -> None:
    from fastapi.testclient import TestClient

    from quantlab.config import Settings
    from quantlab.web.app import create_app
    from quantlab.web.config import WebConfig

    root = Path(str(ROOT))
    dbs = [
        root / "artifacts" / "paper" / "paper.sqlite",
        root / "artifacts" / "forward" / "forward.sqlite",
        root / "artifacts" / "papers" / "registry.sqlite",
        root / "artifacts" / "papers" / "knowledge.sqlite",
        root / "data" / "meta.sqlite",
        root / "data" / "quantlab.duckdb",
    ]
    before = {str(p): _sha(p) for p in dbs if p.exists()}
    # snapshot backup directory files (including any WAL/SHM sidecars) for mtime/hash invariance
    backup_root = root / "artifacts" / "backups"
    backup_before: dict[str, tuple[int, int, str]] = {}
    for p in sorted(backup_root.rglob("*")) if backup_root.exists() else []:
        if p.is_file():
            st = p.stat()
            backup_before[str(p.relative_to(backup_root))] = (st.st_size, st.st_mtime_ns, _sha(p))
    cfg = WebConfig(settings=Settings(data_dir=root / "data", artifacts_dir=root / "artifacts"), default_mode="FORWARD_PAPER", replay_window="60d")
    c = TestClient(create_app(cfg))
    h = {"X-QuantLab-Mode": "FORWARD_PAPER"}
    meta = c.get("/api/v1/meta/context", headers=h).json()
    assert meta["data_mode"] == "FORWARD_PAPER"
    assert meta["latest_trading_day"] == "2026-12-29"
    fwd = c.get("/api/v1/forward", headers=h).json()["metrics"]
    assert fwd["true_predictions"] == 9 and fwd["backfilled"] == 9 and fwd["invalid"] == 0
    assert fwd["valid_realized_returns"] == 0 and fwd["evaluation_records"] == 9
    assert fwd["legacy_insufficient_data_evaluations"] == 9
    assert fwd["pending"] == 9 and fwd["insufficient_data"] == 9
    ov = c.get("/api/v1/overview?range=3M", headers=h).json()
    assert ov["kpis"]["tradable_account_count"] == 7 and ov["kpis"]["initial_capital_cny"] == 7_000_000.0
    assert ov["kpis"]["total_assets_cny"] == 7_000_000.0
    assert ov["kpis"]["cumulative_return"] is None and ov["kpis"]["today_pnl_cny"] is None
    assert ov["kpis"]["active_strategy_count"] == 0 and ov["kpis"]["registered_strategy_count"] == 7
    assert ov["series"]["available"] is False
    accs = c.get("/api/v1/accounts", headers=h).json()
    assert accs["total"] == 9 and accs["summary"]["n_tradable"] == 7 and accs["summary"]["n_benchmark"] == 2
    # PENDING_START accounts expose no generated performance/risk ratios (null, never 100% placeholder)
    for a in accs["items"]:
        if a["status"] == "PENDING_START":
            assert a["metrics_pending"] is True
            assert a["cash_ratio"] is None and a["turnover"] is None and a["max_drawdown"] is None
            assert a["daily_return"] is None and a["cumulative_return"] is None
        else:
            assert a["metrics_pending"] is False
    p2_detail = c.get("/api/v1/accounts/P002", headers=h).json()["account"]
    assert p2_detail["metrics_pending"] is True and p2_detail["cash_ratio"] is None
    assert c.get("/api/v1/positions", headers=h).json()["total"] == 0
    assert c.get("/api/v1/orders", headers=h).json()["total"] == 0
    exp_list = c.get("/api/v1/experiments?limit=2", headers=h).json()
    assert exp_list["total"] >= 2
    eids = [r["run_id"] for r in exp_list["items"]]
    cmp_runs = c.get(f"/api/v1/experiments/compare?ids={eids[0]},{eids[1]}", headers=h).json()
    assert isinstance(cmp_runs.get("parameter_all"), list) and cmp_runs["parameter_all"]
    assert all(isinstance(p.get("differs"), bool) for p in cmp_runs["parameter_all"])
    assert [p["key"] for p in cmp_runs["parameter_diff"]] == [p["key"] for p in cmp_runs["parameter_all"] if p["differs"]]
    fac = c.get("/api/v1/factors", headers=h).json()
    assert fac["summary"]["n_registered"] == 64 and fac["summary"]["n_with_research_metrics"] == 64
    alphas = c.get("/api/v1/alphas", headers=h).json()
    assert alphas["total"] >= 18
    assert alphas["facets"]["primary_metric_statuses"].get("PENDING_CONFIRMATION", 0) == alphas["total"]
    papers = c.get("/api/v1/papers", headers=h).json()
    assert papers["total"] == 6
    ds = c.get("/api/v1/datasets", headers=h).json()
    assert ds["total"] >= 19
    sched = c.get("/api/v1/scheduler", headers=h).json()
    assert sched["installed"] is False and sched["installed_state"] == "NOT_INSTALLED"
    parity = c.get("/api/v1/parity", headers=h).json()
    assert parity["all_passed"] is False and parity["overall_status"] == "PARTIAL"
    # replay mode reads separate DB and reports real simulated accounts
    rep = c.get("/api/v1/overview?range=3M", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY"}).json()
    assert rep["data_mode"] == "HISTORICAL_REPLAY" and rep["series"]["available"] is True
    assert rep["kpis"]["tradable_account_count"] == 7
    # demo mode isolated
    demo = c.get("/api/v1/overview", headers={"X-QuantLab-Mode": "DEMO"}).json()
    assert demo["data_mode"] == "DEMO" and demo["synthetic_demo"] is True
    # health / operations overview / backups must not open backup SQLite or touch backup sidecars
    health = c.get("/api/v1/health", headers=h).json()
    assert health.get("available") is not False, health.get("error")
    lb = (health.get("metrics") or {}).get("latest_backup") or {}
    assert lb.get("verification_ok") is True and lb.get("verification_mode") == "hash_only_manifest"
    for url in ("/api/v1/operations/overview", "/api/v1/backups", "/api/v1/operations/backups"):
        assert c.get(url, headers=h).status_code == 200, url
    # real production daily run status (actual DB truth: COMPLETED, not COMPLETED_WITH_WARNINGS)
    run_prev = c.get("/api/v1/operations/daily-runs/day_forward_paper_20261229", headers=h).json()["run"]
    assert run_prev["status"] == "COMPLETED" and run_prev["ui_status"] == "SUCCESS" and len(run_prev["steps"]) == 17
    run_cur = c.get("/api/v1/operations/daily-runs/day_forward_paper_20261230", headers=h).json()["run"]
    assert run_cur["status"] == "WAITING_FOR_DATA" and run_cur["ui_status"] == "WAITING"
    # forward latest evaluation state fallback (pending observations report PENDING, not null)
    fwd_raw = c.get("/api/v1/forward", headers=h).json()["metrics"]
    assert all(v == "PENDING" for v in fwd_raw["latest_evaluation_state_by_strategy"].values())
    # trading logs are mode-filtered: all production log rows are HISTORICAL_REPLAY so FORWARD_PAPER shows none
    fwd_logs = c.get("/api/v1/operations/logs?limit=10", headers=h).json()
    assert fwd_logs["mode_filter"]["active_mode"] == "FORWARD_PAPER"
    assert all(i.get("record_mode") in ("FORWARD_PAPER", "UNKNOWN") for i in fwd_logs["items"])
    rep_logs = c.get("/api/v1/operations/logs?limit=10", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY"}).json()
    assert rep_logs["total"] > 0 and all(i.get("record_mode") in ("HISTORICAL_REPLAY", "UNKNOWN") for i in rep_logs["items"])
    after = {str(p): _sha(p) for p in dbs if p.exists()}
    assert after == before, "production database bytes changed during read-only web API access"
    backup_after: dict[str, tuple[int, int, str]] = {}
    for p in sorted(backup_root.rglob("*")) if backup_root.exists() else []:
        if p.is_file():
            st = p.stat()
            backup_after[str(p.relative_to(backup_root))] = (st.st_size, st.st_mtime_ns, _sha(p))
    assert set(backup_after) == set(backup_before), "production backup directory file set changed"
    for rel, (size, mtime_ns, sha) in backup_before.items():
        assert backup_after[rel] == (size, mtime_ns, sha), f"production backup file/sidecar changed: {rel}"
