"""Phase 7.1 dashboard overview contract + Phase 8 read-only web API readiness tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from quantlab.operations.automation import run_daily_automation
from quantlab.operations.webapi import DOMAIN_SCHEMAS, NULL_SEMANTICS, ReadOnlyQueryAPI
from quantlab.paper import dashboard as dash
from quantlab.paper.util import CST
from tests.phase7_helpers import freeze_simple_prediction, make_paper_env, seed_long_store

TRADABLE = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _env(tmp_path: Path):
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target, paper_path=tmp_path / "art" / "paper" / "paper.sqlite")
    for sid in TRADABLE:
        freeze_simple_prediction(ps, strategy_id=sid, signal_date=cal[299], target_date=target, targets={"000001": 0.5, "000002": 0.5}, mode="FORWARD_PAPER")
    now = dt.datetime.combine(target, dt.time(16, 30), tzinfo=CST)
    res = run_daily_automation(store, run_date=target, mode="forward", paper_store=ps, auto_update=False, compute_signals=False, now_fn=lambda: now, allow_before_close=False, post_run=True)
    assert res["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    return store, prov, ps, target, res


def _fake_forward_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(
        """
        CREATE TABLE observations (
            observation_id TEXT PRIMARY KEY, strategy_id TEXT, strategy_version TEXT, signal_date TEXT,
            target_execution_date TEXT, provenance TEXT, lifecycle_status TEXT, immutable_prediction_hash TEXT,
            persistence_confirmed_at TEXT
        );
        CREATE TABLE evaluations (evaluation_id TEXT PRIMARY KEY, observation_id TEXT, status TEXT, realized_return REAL);
        """
    )
    con.execute("INSERT INTO observations VALUES ('o1','low_amount_top30','1.0.0','2025-02-24','2025-02-25','TRUE_PROSPECTIVE','PENDING','h1',NULL)")
    con.execute("INSERT INTO observations VALUES ('o2','low_volatility_top30','1.0.0','2025-02-24','2025-02-25','BACKFILLED','EVALUATED','h2','2025-02-24T10:00:05Z')")
    con.execute("INSERT INTO evaluations VALUES ('e1','o2','EVALUATED',0.0123)")
    con.commit()
    con.close()


def test_dashboard_overview_and_operations_panels_contract(tmp_path: Path) -> None:
    store, prov, ps, target, res = _env(tmp_path)
    data = dash.build_dashboard_data(ps, store, mode="FORWARD_PAPER")
    ov = data["overview"]
    assert ov["data_classification"] == "FORWARD_PAPER"
    for key in ("today_normal", "data_up_to", "trading_settlement_done", "next_predictions_generated", "waiting_tasks", "critical_alerts", "reconciliation_failures"):
        assert key in ov, key
    assert ov["today_normal"]["status"] in ("HEALTHY", "DEGRADED", "WAITING", "BLOCKED", "FAILED", "UNKNOWN")
    assert ov["data_up_to"]["stock_bars_latest"] is not None
    assert ov["trading_settlement_done"]["done"] is True
    assert ov["next_predictions_generated"]["n_predictions"] >= 0
    assert ov["waiting_tasks"]["n_waiting_steps"] == 0
    assert ov["reconciliation_failures"]["n_failed"] == 0
    assert len(data["pipeline_timeline"]) == 17
    assert data["data_freshness"]["latest_trading_day"] == target.isoformat()
    assert isinstance(data["forward_timeline"], list)
    assert data["broker_execution"]["n_trades_today"] > 0
    assert "LOCAL SIMULATION ONLY" in data["broker_execution"]["broker_model_note"]
    assert data["reconciliation"]["n_failures"] == 0
    assert data["scheduler"]["available"] is True
    assert data["backup"]["available"] is False  # no backups yet -> polished empty state branch
    assert data["execution_parity"]["available"] is False and data["execution_parity"]["status"] == "NOT_RUN"
    html = dash.render_dashboard_html(data)
    for heading in ("Daily Overview", "Pipeline Timeline", "Data Freshness", "Forward Observation Timeline", "Broker Execution", "Account Reconciliation", "Scheduler Status", "Backup Status", "Execution Parity", "Risk Alerts"):
        assert heading in html, heading
    for q in ("Today normal?", "Data up to", "Trading & settlement", "Next predictions", "Waiting tasks", "Critical alerts", "Reconciliation"):
        assert q in html, q
    assert "overviewGrid" in html and "renderOverview" in html and "renderOpsPanels" in html
    assert "cdn" not in html.lower() and "https://" not in html
    assert "FORWARD_PAPER" in html
    # replay dashboard clearly labelled DEMO and separate from real forward
    replay_data = dict(data)
    replay_data["mode"] = "HISTORICAL_REPLAY"
    replay_data["demo_tag"] = True
    replay_html = dash.render_dashboard_html(replay_data)
    assert "DEMO — HISTORICAL REPLAY" in replay_html and "not forward performance" in replay_html
    # backup + parity populated panels render values
    bdir = tmp_path / "art" / "backups" / "backup_test"
    bdir.mkdir(parents=True)
    (bdir / "manifest.json").write_text(json.dumps({"created_at": "2026-01-01T00:00:00Z", "files": [{"path": "paper.sqlite"}], "verification": {"ok": True}}))
    pdir = tmp_path / "art" / "parity" / "run1"
    pdir.mkdir(parents=True)
    (pdir / "parity_result.json").write_text(json.dumps({"overall_identical": True, "dates_compared": 1, "parity_ratio": 1.0, "first_divergence_date": None, "first_divergence_stage": None}))
    data2 = dash.build_dashboard_data(ps, store, mode="FORWARD_PAPER")
    assert data2["backup"]["available"] is True and data2["backup"]["verified"] is True
    assert data2["execution_parity"]["available"] is True and data2["execution_parity"]["status"] == "IDENTICAL"


def test_webapi_domain_schemas_and_readonly_queries(tmp_path: Path) -> None:
    store, prov, ps, target, res = _env(tmp_path)
    expected_domains = {"SystemHealth", "DailyRunSummary", "AccountSummary", "PositionSummary", "PerformanceSeries", "RiskSummary", "ForwardObservation", "OrderSummary", "TradeSummary", "AlphaSummary", "ResearchSummary", "PaperSummary", "DataCoverage", "AuditSummary"}
    assert set(DOMAIN_SCHEMAS) == expected_domains
    fdb = tmp_path / "art" / "forward" / "forward.sqlite"
    _fake_forward_db(fdb)
    api = ReadOnlyQueryAPI(store, paper_db=ps.path, forward_db=fdb)
    schemas = api.schemas()
    assert schemas["read_only"] is True and set(schemas["domains"]) == expected_domains
    assert schemas["null_semantics"]["null"] == NULL_SEMANTICS["null"]
    paper_hash_before = hashlib.sha256(ps.path.read_bytes()).hexdigest()
    fwd_hash_before = hashlib.sha256(fdb.read_bytes()).hexdigest()

    h = api.system_health()
    assert h["schema"] == DOMAIN_SCHEMAS["SystemHealth"]["schema"] and h["overall_state"] in ("HEALTHY", "DEGRADED", "WAITING", "BLOCKED", "FAILED", "UNKNOWN")

    runs = api.daily_runs(limit=10)
    assert runs["schema"] == DOMAIN_SCHEMAS["DailyRunSummary"]["schema"]
    assert runs["total"] == 1 and runs["items"][0]["pipeline_run_id"] == res["run_id"]
    assert runs["items"][0]["trading_date"] == target.isoformat() and runs["items"][0]["layer"] == "FORWARD_PAPER"
    assert api.daily_runs(trading_date="1999-01-01")["total"] == 0
    assert api.daily_runs(status="FAILED")["total"] == 0

    accs = api.accounts(limit=3, offset=0)
    assert accs["schema"] == DOMAIN_SCHEMAS["AccountSummary"]["schema"]
    assert accs["total"] == 9 and len(accs["items"]) == 3 and accs["page"]["has_more"] is True
    assert api.accounts(account_type="PAPER")["total"] == 7
    assert api.accounts(sort="-nav")["items"][0]["nav"] >= api.accounts(sort="-nav")["items"][-1]["nav"]
    assert api.accounts(limit=50, offset=6)["page"]["has_more"] is False
    with pytest.raises(ValueError):
        api.accounts(sort="not_a_field")
    one = api.account("P001")
    assert one and one["layer"] == "FORWARD_PAPER" and one["total_equity_cny"] > 0
    assert api.account("ZZZ") is None  # missing -> null-like result, no exception

    pos = api.positions(account_id="P001")
    assert pos["schema"] == DOMAIN_SCHEMAS["PositionSummary"]["schema"]
    assert pos["total"] > 0 and all(p["account_id"] == "P001" for p in pos["items"])
    for key in ("account_id", "symbol", "total_quantity", "available_quantity", "average_cost_cny", "market_value_cny", "valuation_status"):
        assert key in pos["items"][0]
    assert api.positions(account_id="Z999")["total"] == 0

    perf = api.performance("P001", start=target.isoformat(), end=target.isoformat())
    assert perf["schema"] == DOMAIN_SCHEMAS["PerformanceSeries"]["schema"]
    assert perf["n_points"] == 1 and perf["points"][0]["trading_date"] == target.isoformat()
    assert perf["points"][0]["benchmark_nav"] is not None
    missing_perf = api.performance("Z999")
    assert missing_perf["n_points"] == 0 and missing_perf["start_date"] is None and missing_perf["end_date"] is None

    risk = api.risk(account_id="P001", limit=5)
    assert risk["schema"] == DOMAIN_SCHEMAS["RiskSummary"]["schema"]
    assert risk["items"] and risk["items"][0]["account_id"] == "P001"

    orders = api.orders(account_id="P001", limit=1)
    assert orders["schema"] == DOMAIN_SCHEMAS["OrderSummary"]["schema"]
    assert orders["total"] >= 2 and len(orders["items"]) == 1 and orders["page"]["has_more"] is True
    assert all(o["account_id"] == "P001" and o["layer"] == "FORWARD_PAPER" for o in orders["items"])
    trades = api.trades(account_id="P001", limit=5, sort="-notional_cny")
    assert trades["schema"] == DOMAIN_SCHEMAS["TradeSummary"]["schema"]
    assert trades["items"][0]["notional_cny"] >= trades["items"][-1]["notional_cny"]
    assert "local simulation only" in trades["note"]

    ps_sum = api.paper_summary()
    assert ps_sum["n_accounts"] == 9 and ps_sum["n_paper_accounts"] == 7 and ps_sum["n_benchmark_accounts"] == 2
    assert ps_sum["layer_counts"].get("FORWARD_PAPER", 0) > 0
    assert ps_sum["forward_evidence_separated"] is True and ps_sum["layer"] == "FORWARD_PAPER"
    assert ps_sum["latest_trading_date"] == target.isoformat()

    fo = api.forward_observations()
    assert fo["schema"] == DOMAIN_SCHEMAS["ForwardObservation"]["schema"]
    assert fo["data_layer"] == "FORWARD_OBSERVATION" and fo["total"] == 2
    assert fo["items"][0]["realized_return"] is None  # pending -> null, never fabricated
    assert fo["items"][1]["realized_return"] == 0.0123
    only_true = api.forward_observations(provenance="TRUE_PROSPECTIVE")
    assert only_true["total"] == 1 and only_true["items"][0]["observation_id"] == "o1"
    assert api.forward_observations(strategy_id="low_volatility_top30")["total"] == 1
    assert api.forward_observations(start_target="2030-01-01")["total"] == 0
    # no forward DB -> available false, empty list, not error
    empty_api = ReadOnlyQueryAPI(store, paper_db=ps.path, forward_db=tmp_path / "missing_forward.sqlite")
    assert empty_api.forward_observations()["available"] is False and empty_api.forward_observations()["items"] == []

    cov = api.data_coverage()
    assert cov["schema"] == DOMAIN_SCHEMAS["DataCoverage"]["schema"]
    assert cov["datasets"]["stock_bars"]["present"] is True and cov["datasets"]["stock_bars"]["rows"] > 0
    assert cov["datasets"]["stock_bars"]["latest_date"] is not None
    assert cov["data_version"]

    alpha = api.alpha_summary()
    assert alpha["schema"] == DOMAIN_SCHEMAS["AlphaSummary"]["schema"] and alpha["available"] is False and alpha["items"] == []
    research = api.research_summary()
    assert research["schema"] == DOMAIN_SCHEMAS["ResearchSummary"]["schema"] and research["items"] == []
    audit = api.audit_summary()
    assert audit["schema"] == DOMAIN_SCHEMAS["AuditSummary"]["schema"]
    assert audit["duplicate_orders"] == 0 and audit["duplicate_trades"] == 0 and audit["paper_audit_ok"] is True
    assert isinstance(audit["publisher_grades"], dict)

    # strictly read-only: source files unchanged
    assert hashlib.sha256(ps.path.read_bytes()).hexdigest() == paper_hash_before
    assert hashlib.sha256(fdb.read_bytes()).hexdigest() == fwd_hash_before
    doc = api.write_schema_doc(tmp_path / "webapi_schemas.md")
    text = doc.read_text()
    for name in expected_domains:
        assert name in text and DOMAIN_SCHEMAS[name]["schema"] in text


def test_webapi_historical_replay_layer_separation(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    cal = prov.dates
    target = cal[300]
    ps, _, _ = make_paper_env(store, effective_from=target)  # default path contains /replay/
    freeze_simple_prediction(ps, strategy_id="low_amount_top30", signal_date=cal[299], target_date=target, targets={"000001": 0.5}, mode="HISTORICAL_REPLAY")
    api = ReadOnlyQueryAPI(store, paper_db=ps.path)
    accs = api.accounts()
    assert accs["data_layer"] == "HISTORICAL_REPLAY"
    assert all(a["layer"] == "HISTORICAL_REPLAY" for a in accs["items"])
    summ = api.paper_summary()
    assert summ["layer"] == "HISTORICAL_REPLAY"
    assert summ["forward_evidence_separated"] is True
    # forward observations stay separate and empty without forward ledger
    assert api.forward_observations()["data_layer"] == "FORWARD_OBSERVATION"
    assert api.forward_observations()["available"] is False
