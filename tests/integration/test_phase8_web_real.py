"""Optional real production read-only verification (skipped unless QUANTLAB_PHASE8_REAL_ROOT is set).

Run with:  QUANTLAB_PHASE8_REAL_ROOT=/Users/zhiyutian/quantlab uv run pytest tests/integration/test_phase8_web_real.py -q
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
    assert c.get("/api/v1/positions", headers=h).json()["total"] == 0
    assert c.get("/api/v1/orders", headers=h).json()["total"] == 0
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
    after = {str(p): _sha(p) for p in dbs if p.exists()}
    assert after == before, "production database bytes changed during read-only web API access"
