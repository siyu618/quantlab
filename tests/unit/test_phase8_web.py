"""Phase 8 read-only web workspace backend tests (synthetic TEST DATA only)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from quantlab.config import Settings
from quantlab.web.config import WebConfig
from quantlab.web.sqlite_ro import connect_ro, read_only_uri
from tests.phase8_helpers import client_for, make_workspace

MODE_H = {"X-QuantLab-Mode": "FORWARD_PAPER"}


def _hash_tree(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_demo_mode_all_endpoints_and_openapi(tmp_path: Path) -> None:
    cfg = WebConfig(settings=Settings(data_dir=tmp_path / "nodata", artifacts_dir=tmp_path / "noartifacts"), default_mode="DEMO", frontend_dir=tmp_path / "nofe")
    c = client_for(cfg)
    demo = {"X-QuantLab-Mode": "DEMO"}
    paths = [
        "/api/v1/meta/context", "/api/v1/overview?range=3M", "/api/v1/accounts", "/api/v1/accounts/D001", "/api/v1/accounts/D001/positions",
        "/api/v1/positions", "/api/v1/orders", "/api/v1/orders/demo_ord_0001", "/api/v1/trades", "/api/v1/ledger", "/api/v1/attribution", "/api/v1/risk",
        "/api/v1/forward", "/api/v1/forward/observations", "/api/v1/forward/observations/demo_obs_0001", "/api/v1/forward/performance",
        "/api/v1/factors", "/api/v1/factors/demo_momentum_20", "/api/v1/factors/compare?ids=demo_momentum_20,demo_reversal_10", "/api/v1/alphas",
        "/api/v1/research", "/api/v1/research/studies", "/api/v1/research/hypotheses", "/api/v1/research/gaps", "/api/v1/research/memory",
        "/api/v1/research/reviews", "/api/v1/research/ledger", "/api/v1/experiments", "/api/v1/experiments/compare?ids=demo_momentum_baseline,demo_momentum_lowcost",
        "/api/v1/experiments/demo_momentum_baseline", "/api/v1/papers", "/api/v1/papers/demo_paper_momentum",
        "/api/v1/data/overview", "/api/v1/datasets", "/api/v1/datasets/gaps", "/api/v1/datasets/quality", "/api/v1/datasets/versions",
        "/api/v1/datasets/versions/diff?from=demo_dv_synthetic_v1&to=demo_dv_synthetic_v2", "/api/v1/datasets/failures", "/api/v1/datasets/provider-latency",
        "/api/v1/datasets/suspension-classification", "/api/v1/market/stocks", "/api/v1/market/stocks/000001/bars?limit=5&adjust=qfq", "/api/v1/market/indexes",
        "/api/v1/operations", "/api/v1/operations/daily-runs", "/api/v1/operations/daily-runs/demo_day_20261230", "/api/v1/operations/scheduler",
        "/api/v1/operations/logs", "/api/v1/operations/trace/demo_trace_1", "/api/v1/health", "/api/v1/backups", "/api/v1/parity", "/api/v1/search?q=demo",
    ]
    for url in paths:
        r = c.get(url, headers=demo)
        assert r.status_code == 200, (url, r.status_code, r.text[:300])
        body = r.json()
        assert body.get("data_mode") == "DEMO", url
        assert body.get("read_only") is True, url
        assert body.get("synthetic_demo") is True, url
    ov = c.get("/api/v1/overview?range=3M", headers=demo).json()
    assert ov["kpis"]["tradable_account_count"] == 2
    assert ov["kpis"]["total_assets_cny"] == pytest.approx(2016110.91)
    assert ov["kpis"]["initial_capital_cny"] == 2000000.0
    assert {a["account_id"] for a in ov["ranking"]} == {"D001", "D002"}
    fwd = c.get("/api/v1/forward", headers=demo).json()
    assert fwd["metrics"]["true_predictions"] == 5
    assert fwd["metrics"]["valid_realized_returns"] == 2
    alphas = c.get("/api/v1/alphas", headers=demo).json()
    pending = [a for a in alphas["items"] if a["primary_metric_status"] == "PENDING_CONFIRMATION"]
    assert pending and pending[0]["primary_metric_selection"]["primary_metric"] is None
    # demo PDF must not be faked
    assert c.get("/api/v1/papers/demo_paper_momentum/document", headers=demo).status_code == 404
    spec = c.get("/api/openapi.json").json()
    assert "/api/v1/overview" in spec["paths"] and "/api/v1/factors/{factor_id}" in spec["paths"]


def test_synthetic_workspace_contracts(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    c = client_for(cfg)
    # meta context
    meta = c.get("/api/v1/meta/context", headers=MODE_H).json()
    assert meta["data_mode"] == "FORWARD_PAPER" and meta["data_version"] == "dv_test_2"
    assert meta["latest_trading_day"] == "2026-11-30" and meta["query_time"].endswith("Z")
    assert meta["read_only"] is True and len(meta["modes"]) == 3

    # accounts: pending account returns are null, not 0
    accs = c.get("/api/v1/accounts", headers=MODE_H).json()
    assert accs["total"] == 4 and accs["summary"]["n_tradable"] == 2 and accs["summary"]["n_benchmark"] == 2
    by_id = {a["account_id"]: a for a in accs["items"]}
    assert by_id["P001"]["cumulative_return"] == pytest.approx(0.02)
    assert by_id["P001"]["daily_return"] == pytest.approx(0.02)
    assert by_id["P001"]["max_drawdown"] == pytest.approx(0.0)
    assert by_id["P002"]["status"] == "PENDING_START"
    assert by_id["P002"]["daily_return"] is None and by_id["P002"]["cumulative_return"] is None
    assert by_id["P002"]["daily_pnl_cny"] is None
    assert c.get("/api/v1/accounts/P002/performance", headers=MODE_H).json()["points"] == []
    # overview aggregates tradable paper accounts only (2 accounts, benchmark excluded)
    ov = c.get("/api/v1/overview?range=ALL", headers=MODE_H).json()
    assert ov["kpis"]["total_assets_cny"] == pytest.approx(2_020_000.0)
    assert ov["kpis"]["initial_capital_cny"] == pytest.approx(2_000_000.0)
    assert ov["kpis"]["today_pnl_cny"] == pytest.approx(20_000.0)
    assert ov["kpis"]["cumulative_return"] == pytest.approx(0.01)
    assert ov["kpis"]["relative_csi500_return"] == pytest.approx(0.01 - 0.01)
    assert ov["account_types"]["excluded_from_total_assets"] == ["B001", "B002"]
    assert {r["account_id"] for r in ov["ranking"]} == {"P001", "P002"}
    assert any(s["account_id"] == "B001" for s in ov["series"]["benchmarks"])
    assert len(ov["recent_tasks"]) == 1

    # positions filters, pagination, CSV
    pos = c.get("/api/v1/positions", headers=MODE_H).json()
    assert pos["total"] == 1 and pos["items"][0]["name"] == "平安银行"
    assert pos["items"][0]["frozen_quantity"] == 100
    assert c.get("/api/v1/positions?frozen=true", headers=MODE_H).json()["total"] == 1
    assert c.get("/api/v1/positions?frozen=false", headers=MODE_H).json()["total"] == 0
    assert c.get("/api/v1/positions?profit=negative", headers=MODE_H).json()["total"] == 0
    assert c.get("/api/v1/positions?profit=positive", headers=MODE_H).json()["total"] == 1
    assert c.get("/api/v1/positions?limit=1&offset=1", headers=MODE_H).json()["n_items"] == 0
    csv_res = c.get("/api/v1/positions?format=csv", headers=MODE_H)
    assert csv_res.status_code == 200 and "text/csv" in csv_res.headers["content-type"]
    assert "account_id,symbol,name" in csv_res.text and "000001" in csv_res.text
    assert c.get("/api/v1/accounts/P001/positions?sort=nonexistent", headers=MODE_H).status_code == 400
    assert c.get("/api/v1/accounts/NOPE", headers=MODE_H).status_code == 404
    assert c.get("/api/v1/accounts/NOPE", headers=MODE_H).json()["error"]["code"] == "account_not_found"

    # orders / detail / trades / ledger
    orders = c.get("/api/v1/orders", headers=MODE_H).json()
    assert orders["total"] == 2 and orders["status_counts"] == {"FILLED": 1, "REJECTED": 1}
    assert c.get("/api/v1/orders?status=REJECTED", headers=MODE_H).json()["total"] == 1
    assert c.get("/api/v1/orders?side=BUY", headers=MODE_H).json()["total"] == 1
    od = c.get("/api/v1/orders/ord_1", headers=MODE_H).json()
    assert od["order"]["fill_price_cny"] == 10.01 and len(od["events"]) == 2 and len(od["trades"]) == 1
    assert od["signal"]["prediction_id"] == "pred_1" and od["signal"]["target_weight_for_symbol"] == 0.5
    assert len(od["timeline"]) == 2
    assert c.get("/api/v1/orders/missing", headers=MODE_H).status_code == 404
    trades = c.get("/api/v1/trades", headers=MODE_H).json()
    assert trades["total"] == 1 and trades["summary"]["total_notional_cny"] == 10010.0
    ledger = c.get("/api/v1/ledger", headers=MODE_H).json()
    assert ledger["total"] == 2 and "INITIAL_CAPITAL" in ledger["event_types"]
    assert len(ledger["reconciliation"]) == 4
    recon_p1 = next(r for r in ledger["reconciliation"] if r["account_id"] == "P001")
    assert any(c["name"] == "ledger_cash_vs_available_cash" for c in recon_p1["checks"])

    # risk / attribution
    risk = c.get("/api/v1/risk?latest_only=true", headers=MODE_H).json()
    assert risk["items"][0]["metrics"]["max_single_name_weight"] == 0.5
    assert risk["il" if False else "n_alerts"] == 1
    assert "annualized_sharpe" in risk["items"][0]["unavailable_fields"]
    attr = c.get("/api/v1/attribution?account_id=P001", headers=MODE_H).json()
    assert attr["latest"]["components"]["stock_selection_cny"] == 15000.0
    assert attr["latest"]["per_symbol"][0]["name"] == "平安银行"
    assert attr["latest"]["industry_contribution"][0]["industry"] == "货币金融服务"

    # forward counting split
    fwd = c.get("/api/v1/forward", headers=MODE_H).json()["metrics"]
    assert fwd["true_predictions"] == 4
    assert fwd["backfilled"] == 1 and fwd["invalid"] == 1
    assert fwd["valid_realized_returns"] == 1 and fwd["evaluation_records"] == 2
    assert fwd["pending"] == 1 and fwd["waiting_for_data"] == 1 and fwd["failed"] == 1 and fwd["insufficient_data"] == 1
    assert fwd["legacy_insufficient_data_evaluations"] == 1
    assert fwd["independent_observation_days"] == 3
    assert fwd["annualized_metrics_available"] is False
    obs = c.get("/api/v1/forward/observations?provenance=TRUE_PROSPECTIVE", headers=MODE_H).json()
    assert obs["total"] == 4
    pending = next(x for x in obs["items"] if x["observation_id"] == "o_pending")
    assert pending["realized_return"] is None and pending["evaluation_status"] == "PENDING"
    valid = next(x for x in obs["items"] if x["observation_id"] == "o_valid")
    assert valid["realized_return"] == pytest.approx(0.0123) and valid["proof_grade"] == "PERSISTENCE_CONFIRMED_V3"
    detail = c.get("/api/v1/forward/observations/o_valid", headers=MODE_H).json()["observation"]
    assert [s["key"] for s in detail["timeline"]] == ["data_available", "signal_computed", "prediction_persisted", "target_open", "evaluation_matured", "evaluated"]
    assert "payload_path" not in json.dumps(detail)
    perf = c.get("/api/v1/forward/performance", headers=MODE_H).json()
    assert perf["n_valid_realized_returns"] == 1
    assert perf["cross_section"]["available"] is False and perf["series"]["rolling_rank_ic"] == []

    # factors (registered registry works even without research artifacts; metrics unavailable -> null)
    fac = c.get("/api/v1/factors", headers=MODE_H).json()
    assert fac["summary"]["n_registered"] == 64
    assert fac["summary"]["n_forward_validated"] == 0
    row = next(x for x in fac["items"] if x["factor_id"] == "reversal_20")
    assert row["rank_ic"] is None and row["metrics_available"] is False
    fdetail = c.get("/api/v1/factors/reversal_20", headers=MODE_H).json()
    assert fdetail["sections"]["rolling_ic"]["available"] is False
    assert fdetail["sections"]["forward_validation"]["status"] == "NOT_FORWARD_VALIDATED"
    assert c.get("/api/v1/factors/does_not_exist", headers=MODE_H).status_code == 404
    comp = c.get("/api/v1/factors/compare?ids=reversal_20,momentum_20", headers=MODE_H).json()
    assert comp["factor_return_correlation"]["available"] is False and comp["top_n_overlap"]["available"] is False
    assert c.get("/api/v1/factors/compare?ids=reversal_20", headers=MODE_H).status_code == 400
    assert c.get("/api/v1/factors/compare?ids=" + ",".join(["reversal_5"] * 6), headers=MODE_H).status_code == 400
    assert c.get("/api/v1/alphas", headers=MODE_H).json()["available"] is False

    # research / experiments missing sources -> empty, not fake
    res = c.get("/api/v1/research", headers=MODE_H).json()
    assert res["kpis"]["completed_studies"] == 0
    assert c.get("/api/v1/research/studies", headers=MODE_H).json()["total"] == 0
    assert c.get("/api/v1/experiments", headers=MODE_H).json()["total"] == 0
    assert c.get("/api/v1/experiments/nope", headers=MODE_H).status_code == 404

    # papers + controlled document access + traversal
    papers = c.get("/api/v1/papers", headers=MODE_H).json()
    assert papers["total"] == 2
    pd = c.get("/api/v1/papers/test_paper", headers=MODE_H).json()
    assert pd["sections"]["core_question"] is None
    assert pd["evidence"][0]["page_number"] == 3
    doc = c.get("/api/v1/papers/test_paper/document", headers=MODE_H)
    assert doc.status_code == 200 and doc.headers["content-type"] == "application/pdf" and doc.content.startswith(b"%PDF")
    assert c.get("/api/v1/papers/evil_paper/document", headers=MODE_H).status_code == 404
    assert c.get("/api/v1/papers/..%2F..%2Fetc%2Fpasswd/document", headers=MODE_H).status_code in (400, 404)
    assert c.get("/api/v1/papers/not-exist", headers=MODE_H).status_code == 404

    # data center
    dov = c.get("/api/v1/data/overview", headers=MODE_H).json()
    assert dov["kpis"]["stock_count"] == 2 and dov["kpis"]["dataset_count"] == 4
    assert dov["kpis"]["data_version"] == "dv_test_2"
    ds = c.get("/api/v1/datasets", headers=MODE_H).json()
    assert ds["total"] == 4
    dd = c.get("/api/v1/datasets/stock_bars", headers=MODE_H).json()
    assert dd["dataset"]["rows"] == 30
    assert c.get("/api/v1/datasets/stock_bars/coverage", headers=MODE_H).json()["partitions_sample"][0]["partition_key"] == "all"
    assert c.get("/api/v1/datasets/nope", headers=MODE_H).status_code == 404
    assert c.get("/api/v1/datasets/bad-name!", headers=MODE_H).status_code in (400, 404)
    gaps = c.get("/api/v1/datasets/gaps", headers=MODE_H).json()
    assert gaps["total"] == 1 and gaps["items"][0]["dataset"] == "st_status"
    q = c.get("/api/v1/datasets/quality", headers=MODE_H).json()
    assert q["validation_reports"][0]["validation_id"] == "val_1"
    vers = c.get("/api/v1/datasets/versions", headers=MODE_H).json()
    assert vers["total"] == 2
    diff = c.get("/api/v1/datasets/versions/diff?from=dv_test_1&to=dv_test_2", headers=MODE_H).json()
    changed = next(d for d in diff["datasets"] if d["dataset"] == "index_bars")
    assert changed["change"] == "CHANGED" and changed["rows_delta"] == 1
    assert c.get("/api/v1/datasets/versions/diff?from=nope&to=dv_test_2", headers=MODE_H).status_code == 404
    fail = c.get("/api/v1/datasets/failures", headers=MODE_H).json()
    assert fail["n_partial_or_failed_jobs"] == 1
    lat = c.get("/api/v1/datasets/provider-latency", headers=MODE_H).json()
    assert lat["by_provider"][0]["provider"] == "test_provider"
    susp = c.get("/api/v1/datasets/suspension-classification", headers=MODE_H).json()
    assert len(susp["classification_rules"]) == 5
    # market query
    stocks = c.get("/api/v1/market/stocks?q=平安", headers=MODE_H).json()
    assert stocks["total"] == 1 and stocks["items"][0]["symbol"] == "000001"
    bars = c.get("/api/v1/market/stocks/000001/bars?limit=5&order=desc", headers=MODE_H).json()
    assert bars["total"] == 30 and len(bars["rows"]) == 5
    assert bars["rows"][0]["date"] == "2026-11-30" and bars["rows"][0]["ma5"] is not None
    hfq = c.get("/api/v1/market/stocks/000001/bars?limit=2&order=asc&adjust=hfq", headers=MODE_H).json()
    assert hfq["rows"][0]["adjusted_close"] == pytest.approx(hfq["rows"][0]["close"] * 1.6)
    qfq = c.get("/api/v1/market/stocks/000001/bars?limit=2&order=asc&adjust=qfq", headers=MODE_H).json()
    assert qfq["ma_basis"] == "adjusted_close" and qfq["rows"][0]["adjusted_close"] == pytest.approx(qfq["rows"][0]["close"])
    assert c.get("/api/v1/market/stocks/notasymbol/bars", headers=MODE_H).status_code in (400, 404, 422)
    assert c.get("/api/v1/market/stocks/000002/bars", headers=MODE_H).status_code == 404
    idx = c.get("/api/v1/market/indexes", headers=MODE_H).json()
    assert idx["count"] == 1 and idx["items"][0]["symbol"] == "000905"
    ib = c.get("/api/v1/market/indexes/000905/bars?limit=3", headers=MODE_H).json()
    assert len(ib["rows"]) == 3 and ib["rows"][0]["date"] == "2026-11-30"

    # operations
    runs = c.get("/api/v1/operations/daily-runs", headers=MODE_H).json()
    assert runs["total"] == 1 and runs["items"][0]["ui_status"] == "DEGRADED"
    rd = c.get("/api/v1/operations/daily-runs/day_test_20261229", headers=MODE_H).json()["run"]
    assert len(rd["steps"]) == 17 and rd["steps"][9]["ui_status"] == "DEGRADED"
    assert c.get("/api/v1/operations/daily-runs/missing", headers=MODE_H).status_code == 404
    sched = c.get("/api/v1/scheduler", headers=MODE_H).json()
    assert sched["installed"] is False and sched["installed_state"] == "NOT_INSTALLED"
    assert sched["configured"]["times"] == ["17:30"]
    logs = c.get("/api/v1/operations/logs", headers=MODE_H).json()
    assert logs["total"] == 2 and logs["error_count"] == 1
    assert "<script>" not in json.dumps(logs) and "/Users/secret" not in json.dumps(logs)
    assert "<path>" in logs["items"][0]["reason"] and "<script>" not in logs["items"][0]["reason"]
    trace = c.get("/api/v1/trace/tr_test_1", headers=MODE_H).json()
    assert trace["n_items"] == 2
    health = c.get("/api/v1/health", headers=MODE_H).json()
    assert "overall_state" in health and health["read_only"] is True
    backups = c.get("/api/v1/backups", headers=MODE_H).json()
    assert backups["n_backups"] == 1 and backups["items"][0]["integrity_ok"] is True
    assert "/Users" not in json.dumps({k: v for k, v in backups.items() if k != "restore_drill_note"})
    parity = c.get("/api/v1/parity", headers=MODE_H).json()
    assert parity["available"] is True and parity["all_passed"] is False and parity["overall_status"] == "PARTIAL"
    assert len(parity["levels"]) == 10
    # search
    s = c.get("/api/v1/search?q=平安", headers=MODE_H).json()
    assert s["total"] >= 1 and any(g["type"] == "stock" for g in s["groups"])
    assert c.get("/api/v1/search?q=", headers=MODE_H).status_code == 422

    # read-only enforcement and validation errors
    for method in ("post", "put", "patch", "delete"):
        r = getattr(c, method)("/api/v1/accounts", headers=MODE_H)
        assert r.status_code == 405 and r.json()["error"]["code"] == "read_only_violation"
    bad_mode = c.get("/api/v1/overview", headers={"X-QuantLab-Mode": "NOPE"})
    assert bad_mode.status_code == 400 and bad_mode.json()["error"]["code"] == "invalid_request"
    assert c.get("/api/v1/accounts?limit=0", headers=MODE_H).status_code == 422
    err = c.get("/api/v1/accounts?limit=0", headers=MODE_H).json()
    assert err["error"]["code"] == "validation_error" and err["status"] == 422
    assert c.get("/api/v1/nope", headers=MODE_H).json()["error"]["code"] == "not_found"
    sec = c.get("/api/v1/overview", headers=MODE_H)
    assert sec.headers["X-Content-Type-Options"] == "nosniff" and sec.headers["X-Frame-Options"] == "DENY"
    assert sec.headers["Cache-Control"] == "no-store"


def test_readonly_hash_invariance(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    artifacts = Path(cfg.settings.artifacts_dir)
    before = _hash_tree(artifacts)
    data_before = _hash_tree(Path(cfg.settings.data_dir))
    c = client_for(cfg)
    for url in ("/api/v1/overview?range=ALL", "/api/v1/accounts", "/api/v1/positions", "/api/v1/orders", "/api/v1/ledger", "/api/v1/forward", "/api/v1/backups", "/api/v1/papers/test_paper"):
        assert c.get(url, headers=MODE_H).status_code == 200
    assert c.get("/api/v1/papers/test_paper/document", headers=MODE_H).status_code == 200
    after = _hash_tree(artifacts)
    data_after = _hash_tree(Path(cfg.settings.data_dir))
    assert after == before, "artifacts changed during read-only API calls"
    assert data_after == data_before, "warehouse changed during read-only API calls"


def test_wal_readonly_semantics(tmp_path: Path) -> None:
    db = tmp_path / "wal.sqlite"
    writer = sqlite3.connect(str(db))
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    writer.execute("INSERT INTO t VALUES (1, 'committed')")
    writer.commit()
    wal = Path(str(db) + "-wal")
    assert wal.exists() and wal.stat().st_size > 0
    uri = read_only_uri(db)
    assert "mode=ro" in uri and "immutable=1" not in uri, "non-empty WAL must not use immutable=1"
    reader = connect_ro(db)
    assert [r["v"] for r in reader.execute("SELECT v FROM t").fetchall()] == ["committed"]
    # uncommitted writer data is not visible to a new reader
    writer.execute("BEGIN")
    writer.execute("INSERT INTO t VALUES (2, 'uncommitted')")
    reader2 = connect_ro(db)
    assert [r["v"] for r in reader2.execute("SELECT v FROM t").fetchall()] == ["committed"]
    reader2.close()
    reader.close()
    # writer commit still succeeds while readers can open; new reader sees committed WAL row
    writer.commit()
    reader3 = connect_ro(db)
    assert [r["v"] for r in reader3.execute("SELECT v FROM t ORDER BY id").fetchall()] == ["committed", "uncommitted"]
    reader3.close()
    writer.close()

    # empty/absent WAL -> immutable=1 and no sidecar creation for a non-WAL database
    db2 = tmp_path / "plain.sqlite"
    w2 = sqlite3.connect(str(db2))
    w2.execute("PRAGMA journal_mode=DELETE")
    w2.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    w2.execute("INSERT INTO t VALUES (7)")
    w2.commit()
    w2.close()
    for suffix in ("-wal", "-shm"):
        p = Path(str(db2) + suffix)
        if p.exists():
            p.unlink()
    assert "immutable=1" in read_only_uri(db2)
    con = connect_ro(db2)
    assert con.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1
    con.close()
    assert not Path(str(db2) + "-wal").exists() and not Path(str(db2) + "-shm").exists()


def test_concurrent_reader_writer_snapshot(tmp_path: Path) -> None:
    db = tmp_path / "concurrent.sqlite"
    writer = sqlite3.connect(str(db))
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA synchronous=NORMAL")
    writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v INTEGER)")
    writer.execute("INSERT INTO t VALUES (1, 10)")
    writer.commit()

    snap = connect_ro(db)
    snap.execute("BEGIN")
    first = snap.execute("SELECT SUM(v) FROM t").fetchone()[0]
    assert first == 10

    done: list[float] = []

    def write_more() -> None:
        w = sqlite3.connect(str(db), timeout=30.0)
        w.execute("INSERT INTO t VALUES (2, 20)")
        w.commit()
        w.close()
        done.append(time.time())

    t0 = time.time()
    th = threading.Thread(target=write_more)
    th.start()
    th.join(timeout=5)
    assert not th.is_alive() and done, "writer was blocked by reader"
    assert done[0] - t0 < 2.0
    # snapshot reader keeps a consistent view
    assert snap.execute("SELECT SUM(v) FROM t").fetchone()[0] == first
    snap.rollback()
    assert snap.execute("SELECT SUM(v) FROM t").fetchone()[0] == 30
    snap.close()
    writer.close()


def test_mode_isolation_and_missing_sources(tmp_path: Path) -> None:
    # Empty workspace: no production DBs at all
    cfg = WebConfig(settings=Settings(data_dir=tmp_path / "none_data", artifacts_dir=tmp_path / "none_art"), default_mode="FORWARD_PAPER", frontend_dir=tmp_path / "nofe")
    c = client_for(cfg)
    ov = c.get("/api/v1/overview", headers=MODE_H)
    assert ov.status_code == 200 and ov.json()["available"] is False
    assert c.get("/api/v1/accounts", headers=MODE_H).json()["available"] is False
    assert c.get("/api/v1/accounts/P001", headers=MODE_H).status_code == 404
    rep = c.get("/api/v1/accounts", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY", "X-QuantLab-Replay-Window": "250d"})
    assert rep.status_code == 200 and rep.json()["available"] is False and rep.json()["replay_window"] == "250d"
    fwd = c.get("/api/v1/forward", headers=MODE_H).json()
    assert fwd["available"] is False
    assert c.get("/api/v1/overview", headers={"X-QuantLab-Mode": "DEMO"}).json()["available"] is True
    # invalid replay window rejected
    assert c.get("/api/v1/overview", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY", "X-QuantLab-Replay-Window": "999d"}).status_code == 400


def test_replay_db_mode_isolation(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    replay_dir = Path(cfg.settings.artifacts_dir) / "paper" / "replay" / "phase7_60d"
    replay_dir.mkdir(parents=True, exist_ok=True)
    # copy paper db into replay location and mark predictions as HISTORICAL_REPLAY
    src = Path(cfg.settings.artifacts_dir) / "paper" / "paper.sqlite"
    con = sqlite3.connect(str(src))
    con.execute("UPDATE paper_predictions SET mode='HISTORICAL_REPLAY'")
    con.commit()
    con.close()
    import shutil

    shutil.copy2(src, replay_dir / "paper.sqlite")
    c = client_for(cfg)
    fwd = c.get("/api/v1/accounts", headers=MODE_H).json()
    assert fwd["data_mode"] == "FORWARD_PAPER" and fwd["items"][0]["layer"] == "FORWARD_PAPER"
    rep = c.get("/api/v1/accounts", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY"}).json()
    assert rep["data_mode"] == "HISTORICAL_REPLAY" and rep["items"][0]["layer"] == "HISTORICAL_REPLAY"
    assert rep["replay_window"] == "60d"
    ov = c.get("/api/v1/overview", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY"}).json()
    assert ov["data_mode"] == "HISTORICAL_REPLAY"
    # 250d missing -> honest unavailable, not fallback to 60d
    rep250 = c.get("/api/v1/accounts", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY", "X-QuantLab-Replay-Window": "250d"}).json()
    assert rep250["available"] is False


def test_web_doctor_cli_and_help(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    cfg = make_workspace(tmp_path)
    runner = CliRunner()
    args = ["--data-dir", str(cfg.settings.data_dir), "--artifacts-dir", str(cfg.settings.artifacts_dir)]
    res = runner.invoke(app, [*args, "web", "doctor", "--json", "--frontend-dir", str(tmp_path / "nofe")])
    assert res.exit_code == 0, res.output
    out = json.loads(res.output)
    assert out["ok"] is True and out["read_only"] is True
    checks = {c["check"]: c for c in out["checks"]}
    assert checks["paper_sqlite_readable"]["ok"] is True
    assert checks["meta_sqlite_readable"]["ok"] is True
    assert checks["frontend_build_present"]["ok"] is False  # warning only, not an error
    assert "host" in checks["bind_loopback_only"]["detail"]
    # doctor on empty dirs fails cleanly with exit code 1
    res2 = runner.invoke(app, ["--data-dir", str(tmp_path / "x"), "--artifacts-dir", str(tmp_path / "y"), "web", "doctor", "--json", "--frontend-dir", str(tmp_path / "nofe")])
    assert res2.exit_code == 1 and json.loads(res2.output)["ok"] is False
    help_res = runner.invoke(app, ["web", "--help"])
    assert help_res.exit_code == 0 and "--port" in help_res.output and "--demo" in help_res.output and "doctor" in help_res.output


def test_cache_keys_invalidation_and_stats(tmp_path: Path) -> None:
    import os
    import time

    cfg = make_workspace(tmp_path)
    c = client_for(cfg)
    # first calls fill cache, second calls hit
    assert c.get("/api/v1/overview?range=ALL", headers=MODE_H).status_code == 200
    s1 = c.get("/api/v1/meta/cache", headers=MODE_H).json()["stats"]
    assert c.get("/api/v1/overview?range=ALL", headers=MODE_H).status_code == 200
    s2 = c.get("/api/v1/meta/cache", headers=MODE_H).json()["stats"]
    assert s2["hits"] > s1["hits"], "second identical request should hit cache"
    # different time range is a distinct cache key
    before_misses = s2["misses"]
    assert c.get("/api/v1/overview?range=1M", headers=MODE_H).status_code == 200
    s3 = c.get("/api/v1/meta/cache", headers=MODE_H).json()["stats"]
    assert s3["misses"] > before_misses
    # different mode is a distinct cache key
    before_misses = s3["misses"]
    assert c.get("/api/v1/overview?range=ALL", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY"}).status_code == 200
    s4 = c.get("/api/v1/meta/cache", headers={"X-QuantLab-Mode": "HISTORICAL_REPLAY"}).json()["stats"]
    assert s4["misses"] > before_misses
    # changing a source artifact/DB signature invalidates (new signature -> miss)
    log_path = Path(cfg.settings.artifacts_dir) / "logs" / "operations.jsonl"
    log_path.write_text(log_path.read_text(encoding="utf-8") + json.dumps({"ts": "2026-12-29T14:00:00Z", "level": "INFO", "component": "test", "event": "touch"}) + "\n", encoding="utf-8")
    os.utime(log_path, (time.time() + 5, time.time() + 5))
    before_misses = s4["misses"]
    assert c.get("/api/v1/overview?range=ALL", headers=MODE_H).status_code == 200
    s5 = c.get("/api/v1/meta/cache", headers=MODE_H).json()["stats"]
    assert s5["misses"] > before_misses, "source signature change must invalidate cache key"
