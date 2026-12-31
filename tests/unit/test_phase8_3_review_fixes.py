"""Regression tests for the Phase 8.3 independent review findings (P1-1/P1-2/P2)."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from quantlab.assistant.research_spec import build_research_spec, spec_to_yaml
from quantlab.assistant.runtime import RuntimeEvent, TurnResult
from quantlab.paper.daily_observation import (
    _index_level,
    _random_cross_section_scores,
    evaluate_daily_observations,
)
from quantlab.web.app import create_app
from quantlab.web.config import WebConfig
from tests.phase8_helpers import make_workspace


def _demo_cfg(tmp_path: Path) -> WebConfig:
    base = make_workspace(tmp_path)
    return WebConfig(settings=base.settings, default_mode="DEMO", replay_window="60d", frontend_dir=tmp_path / "nofe")


def _client(cfg: WebConfig) -> TestClient:
    app = create_app(cfg)
    return TestClient(app, raise_server_exceptions=False)


def _auth(client: TestClient) -> tuple[dict[str, str], dict]:
    r = client.get("/api/v1/auth/bootstrap")
    assert r.status_code == 200, r.text
    d = r.json()
    return {"X-QuantLab-CSRF": d["csrf_token"], "X-QuantLab-Mode": "DEMO"}, d


def _wait_job(client: TestClient, jid: str, timeout: float = 25.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/v1/jobs/{jid}").json()["job"]
        if last["status"] in ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"job did not settle: {last and last.get('status')}")


def _spec_dict(topic: str = "low vol test", factors: list[str] | None = None, start: str = "2024-01-01", end: str = "2024-03-31") -> dict:
    return build_research_spec(topic=topic, factors=factors or ["low_vol"], start=start, end=end, data_version="demo_dv_synthetic_v1")


def _with_variations(n_configs: int, declared_cap: int | None = None) -> dict:
    raw = _spec_dict()
    raw["spec"]["experiments"]["type"] = "grid"
    raw["spec"]["experiments"]["variations"] = [
        {"name": "topn", "parameter": "portfolio.top_n", "values": list(range(11, 11 + n_configs))}
    ]
    cap = declared_cap if declared_cap is not None else n_configs
    raw["spec"]["resources"]["max_experiments"] = cap
    raw["spec"]["resources"]["max_total_backtests"] = cap
    return raw


def _over_budget_long_spec(n_configs: int = 30) -> dict:
    raw = _with_variations(n_configs, declared_cap=n_configs)
    raw["spec"]["data"]["start"] = "2016-01-01"
    raw["spec"]["data"]["end"] = "2025-12-31"
    raw["spec"]["experiments"]["periods"] = [{"name": "long", "start": "2016-01-01", "end": "2025-12-31"}]
    return raw


# --------------------------------------------------------------------- P1-1 approval & budget
def test_p1_1_unapproved_plan_cannot_execute_via_direct_jobs_post(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        spec = _spec_dict()
        svc.create_research_plan(
            plan_id="plan_gate_unapproved", session_id=None, turn_id=None, job_type="BACKTEST", title="gate", spec_yaml=spec_to_yaml(spec),
            plan_card={"title": "gate", "estimate": {"within_budget": True}, "job_type": "BACKTEST"}, budget={"within_budget": True},
            params={"job_type": "BACKTEST", "mode": "DEMO"}, mode="DEMO", replay_window=None,
        )
        assert svc.store.one("SELECT status FROM research_plans WHERE plan_id='plan_gate_unapproved'")["status"] == "WAITING_FOR_USER"
        r = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "bypass", "mode": "DEMO", "params": {"plan_id": "plan_gate_unapproved"}}, headers=h)
        assert r.status_code == 409 and r.json()["error"]["code"] == "plan_approval_required"
        assert svc.store.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0
        assert svc.store.one("SELECT status FROM research_plans WHERE plan_id='plan_gate_unapproved'")["status"] == "WAITING_FOR_USER"
        # Even internal submit_job refuses an unapproved plan (defense-in-depth).
        with pytest.raises(PermissionError):
            svc.jobs.submit_job("BACKTEST", "internal bypass", params={"plan_id": "plan_gate_unapproved", "spec_yaml": spec_to_yaml(spec), "mode": "DEMO"}, idempotency_key="internal-bypass")
        # A pre-inserted QUEUED job referencing an unapproved plan must FAIL, never execute.
        svc.store.execute(
            "INSERT INTO jobs (job_id, job_type, title, submitted_at, status, progress, retry_count, max_retries, params_json, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("job_preinserted_unapproved", "BACKTEST", "preinserted", "2026-12-31T00:00:00Z", "QUEUED", 0.0, 0, 2, json.dumps({"plan_id": "plan_gate_unapproved", "spec_yaml": spec_to_yaml(spec), "mode": "DEMO", "job_type": "BACKTEST"}), "2026-12-31T00:00:00Z"),
        )
        svc.jobs._wake.set()
        bad = _wait_job(c, "job_preinserted_unapproved", timeout=10)
        assert bad["status"] == "FAILED" and bad["error_code"] == "PLAN_NOT_APPROVED"
        assert svc.store.one("SELECT status FROM research_plans WHERE plan_id='plan_gate_unapproved'")["status"] == "WAITING_FOR_USER"
        # Explicit approval works and is idempotent-rejected on repeat.
        ap = c.post("/api/v1/assistant/research/plans/plan_gate_unapproved/approve", json={"decision": "EXECUTE"}, headers=h)
        assert ap.status_code == 200 and ap.json()["status"] == "EXECUTED"
        job = _wait_job(c, ap.json()["job"]["job_id"])
        assert job["status"] == "SUCCEEDED"
        assert job["plan"]["source"] == "approved_plan"
        again = c.post("/api/v1/assistant/research/plans/plan_gate_unapproved/approve", json={"decision": "EXECUTE"}, headers=h)
        assert again.status_code == 400 and again.json()["error"]["code"] == "invalid_plan_decision"
    finally:
        c.close()


def test_p1_1_direct_spec_validated_budget_estimated_and_caps_enforced(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        # invalid spec rejected
        r = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "bad", "mode": "DEMO", "params": {"spec_yaml": "apiVersion: quantlab/v2\nkind: Research\n"}}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_spec"
        # >30 planned configs rejected as hard cap even with resources.max_experiments=1000 and ack=true
        over = _with_variations(31, declared_cap=1000)
        r = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "too many", "mode": "DEMO", "budget_acknowledged": True, "params": {"spec_yaml": spec_to_yaml(over)}}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "budget_cap_exceeded"
        # declared memory budget over 20GB rejected
        mem = _spec_dict()
        mem["spec"]["resources"]["memory_budget_mb"] = 999_999
        r = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "mem", "mode": "DEMO", "budget_acknowledged": True, "params": {"spec_yaml": spec_to_yaml(mem)}}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "budget_cap_exceeded"
        # runtime cap rejected on all job types and direct specs
        for jt, params in (("REPORT_GENERATION", {"max_runtime_s": 7200}), ("BACKTEST", {"spec_yaml": spec_to_yaml(_spec_dict()), "max_runtime_s": 3601}), ("REPORT_GENERATION", {"max_runtime_s": -1})):
            r = c.post("/api/v1/jobs", json={"job_type": jt, "title": "runtime cap", "mode": "DEMO", "params": params}, headers=h)
            assert r.status_code == 400 and r.json()["error"]["code"] == "runtime_cap_exceeded"
        # 30 configs + long range (estimator >60min) is soft over-budget -> requires explicit ack, then works
        long_spec = _over_budget_long_spec(30)
        r = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "over budget", "mode": "DEMO", "params": {"spec_yaml": spec_to_yaml(long_spec)}}, headers=h)
        assert r.status_code == 409 and r.json()["error"]["code"] == "budget_ack_required"
        r = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "over budget acked", "mode": "DEMO", "budget_acknowledged": True, "params": {"spec_yaml": spec_to_yaml(long_spec)}}, headers=h)
        assert r.status_code == 200
        job = _wait_job(c, r.json()["job"]["job_id"])
        assert job["status"] == "SUCCEEDED"
        assert job["params"]["budget_acknowledged"] is True
        assert job["params"]["budget_estimate"]["n_backtest_configs"] == 30
        assert job["plan"]["estimate"]["hard_caps"]["max_backtest_configs"] == 30
        # within-budget direct spec runs and records server-side estimate
        ok = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "direct ok", "mode": "DEMO", "params": {"spec_yaml": spec_to_yaml(_spec_dict())}}, headers=h)
        assert ok.status_code == 200
        job2 = _wait_job(c, ok.json()["job"]["job_id"])
        assert job2["status"] == "SUCCEEDED"
        assert job2["params"]["budget_estimate"]["n_backtest_configs"] == 1
        assert job2["plan"]["validation"]["valid"] is True
    finally:
        c.close()


def test_p1_1_plan_approval_over_budget_requires_ack_and_records_it(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        long_spec = _over_budget_long_spec(30)
        svc.create_research_plan(
            plan_id="plan_over_ack", session_id=None, turn_id=None, job_type="BACKTEST", title="over", spec_yaml=spec_to_yaml(long_spec),
            plan_card={"title": "over", "estimate": {"within_budget": False}}, budget={"within_budget": False},
            params={"job_type": "BACKTEST", "mode": "DEMO"}, mode="DEMO", replay_window=None,
        )
        blocked = c.post("/api/v1/assistant/research/plans/plan_over_ack/approve", json={"decision": "EXECUTE"}, headers=h)
        assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "budget_ack_required"
        assert svc.store.one("SELECT status FROM research_plans WHERE plan_id='plan_over_ack'")["status"] == "WAITING_FOR_USER"
        ok = c.post("/api/v1/assistant/research/plans/plan_over_ack/approve", json={"decision": "EXECUTE", "budget_acknowledged": True}, headers=h)
        assert ok.status_code == 200, ok.text
        job = _wait_job(c, ok.json()["job"]["job_id"])
        assert job["status"] == "SUCCEEDED"
        assert job["params"]["budget_acknowledged"] is True
        assert job["plan"]["budget_acknowledged"] is True
    finally:
        c.close()


# --------------------------------------------------------------------- P2 request limit
def test_p2_json_body_stream_limit_before_full_read() -> None:
    from quantlab.web.routers.assistant import _json_body

    class FakeRequest:
        headers = {"content-type": "application/json"}

        async def stream(self):
            chunk = b"x" * (200 * 1024)
            yield chunk
            yield chunk  # 400 KiB total > 256 KiB limit; must stop before full read completes
            raise AssertionError("should have raised before reading remaining chunks")

    with pytest.raises(HTTPException) as ei:
        asyncio.run(_json_body(FakeRequest()))  # type: ignore[arg-type]
    assert ei.value.status_code == 413 and ei.value.detail["code"] == "request_too_large"


# --------------------------------------------------------------------- P2 idempotency / mock / cancel / retry
def test_p2_message_idempotency_key_deduplicates_turns(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        sid = c.post("/api/v1/assistant/sessions", json={"title": "idem", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
        body = {"content": "有多少个账户？", "idempotency_key": "msg-idem-1"}
        r1 = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json=body, headers=h)
        assert r1.status_code == 200
        tid = r1.json()["turn_id"]
        # immediate replay returns same turn/message and creates no new messages
        r2 = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json=body, headers=h)
        assert r2.status_code == 200
        assert r2.json()["turn_id"] == tid and r2.json().get("idempotent_replay") is True
        for _ in range(100):
            time.sleep(0.1)
            sess = c.get(f"/api/v1/assistant/sessions/{sid}").json()["session"]
            if sess["status"] not in ("INITIALIZING", "RUNNING", "WAITING_FOR_TOOL", "CANCELLING"):
                break
        sess = c.get(f"/api/v1/assistant/sessions/{sid}").json()["session"]
        assert len(sess["messages"]) == 2
        # replay after completion still returns the same turn, no extra turn
        r3 = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json=body, headers=h)
        assert r3.json()["turn_id"] == tid and r3.json().get("idempotent_replay") is True
        assert len(c.get(f"/api/v1/assistant/sessions/{sid}/messages").json()["messages"]) == 2
        # different key creates a new turn
        r4 = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "有多少个账户？", "idempotency_key": "msg-idem-2"}, headers=h)
        assert r4.json()["turn_id"] != tid
    finally:
        c.close()


def test_p2_mock_runtime_restricted_to_demo_or_explicit_test_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(WebConfig(settings=make_workspace(tmp_path).settings, default_mode="FORWARD_PAPER", replay_window="60d", frontend_dir=tmp_path / "nofe"))
    try:
        r = c.get("/api/v1/auth/bootstrap")
        h = {"X-QuantLab-CSRF": r.json()["csrf_token"], "X-QuantLab-Mode": "FORWARD_PAPER"}
        monkeypatch.delenv("QUANTLAB_ALLOW_MOCK_RUNTIME", raising=False)
        r = c.post("/api/v1/assistant/sessions", json={"title": "mock not allowed", "mode": "FORWARD_PAPER", "agent_runtime": "mock"}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_session"
        # DEMO allows mock
        r = c.post("/api/v1/assistant/sessions", json={"title": "demo mock", "mode": "DEMO", "agent_runtime": "mock"}, headers=h)
        assert r.status_code == 200
        # switching an existing DEMO session to non-DEMO with mock? session mode is fixed; update runtime mock in FORWARD session rejected
        s2 = c.post("/api/v1/assistant/sessions", json={"title": "real mode", "mode": "FORWARD_PAPER", "agent_runtime": "claude_code"}, headers=h).json()["session"]["session_id"]
        r = c.patch(f"/api/v1/assistant/sessions/{s2}", json={"agent_runtime": "mock"}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_session_update"
        # explicit test-only env allows mock in non-DEMO
        monkeypatch.setenv("QUANTLAB_ALLOW_MOCK_RUNTIME", "1")
        r = c.post("/api/v1/assistant/sessions", json={"title": "test mock", "mode": "FORWARD_PAPER", "agent_runtime": "mock"}, headers=h)
        assert r.status_code == 200
    finally:
        c.close()


def test_p2_cancel_persists_partial_assistant_text(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        ad = svc.runtimes.get("mock")

        def fake_send(req: Any, on_event: Any = None) -> TurnResult:
            sid = req.runtime_session_id or "mock-sid-partial"
            if on_event:
                on_event(RuntimeEvent("session_started", session_id=sid))
                on_event(RuntimeEvent("text_delta", text="PARTIAL-VISIBLE-TEXT ", session_id=sid))
            for _ in range(200):
                if req.cancel_event is not None and req.cancel_event.is_set():
                    break
                time.sleep(0.02)
            cancelled = bool(req.cancel_event is not None and req.cancel_event.is_set())
            return TurnResult("mock", sid, "PARTIAL-VISIBLE-TEXT", cancelled=cancelled, error="cancelled" if cancelled else None, error_code="CANCELLED" if cancelled else None)

        ad.send_message = fake_send  # type: ignore[method-assign]
        sid = c.post("/api/v1/assistant/sessions", json={"title": "cancel partial", "mode": "DEMO", "agent_runtime": "mock"}, headers=h).json()["session"]["session_id"]
        r = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "启动一个可取消的长回答"}, headers=h)
        assert r.status_code == 200
        time.sleep(0.35)
        st = c.post(f"/api/v1/assistant/sessions/{sid}/stop", json={}, headers=h)
        assert st.status_code == 200
        sess = None
        for _ in range(100):
            time.sleep(0.05)
            sess = c.get(f"/api/v1/assistant/sessions/{sid}").json()["session"]
            if sess["status"] == "CANCELLED":
                break
        assert sess is not None and sess["status"] == "CANCELLED"
        last = sess["messages"][-1]
        assert last["role"] == "assistant" and last["status"] == "CANCELLED"
        assert "PARTIAL-VISIBLE-TEXT" in last["content"] and "已停止" in last["content"]
    finally:
        c.close()


def test_p2_retry_clears_logs_and_artifacts_without_session(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        slow = c.post("/api/v1/jobs", json={"job_type": "REPORT_GENERATION", "title": "no-session slow", "mode": "DEMO", "params": {"demo_sleep_seconds": 5}}, headers=h).json()["job"]
        jid = slow["job_id"]
        assert slow.get("session_id") is None
        for _ in range(80):
            time.sleep(0.1)
            if c.get(f"/api/v1/jobs/{jid}").json()["job"]["status"] == "RUNNING":
                break
        c.post(f"/api/v1/jobs/{jid}/cancel", json={"reason": "test"}, headers=h)
        job = _wait_job(c, jid, timeout=10)
        assert job["status"] == "CANCELLED"
        old_logs = len(job["logs"])
        assert old_logs >= 1
        retry = c.post(f"/api/v1/jobs/{jid}/retry", json={}, headers=h)
        assert retry.status_code == 200
        # Old logs/artifacts were cleared at retry time; the new attempt has only fresh rows.
        logs_now = c.get(f"/api/v1/jobs/{jid}/logs").json()["logs"]
        assert len(logs_now) < old_logs or all("requeued" in row["message"] or "started" in row["message"] or "submitted" in row["message"] for row in logs_now)
        assert all(row["seq"] > 0 for row in logs_now)
        c.post(f"/api/v1/jobs/{jid}/cancel", json={"reason": "again"}, headers=h)
        _wait_job(c, jid, timeout=10)
    finally:
        c.close()


def test_p2_tool_result_compaction_keeps_key_numeric_sections_intact() -> None:
    from quantlab.assistant.service import MAX_TOOL_RESULT_CHARS, _compact_result_for_model

    big = {
        "tool": "get_account_summary", "tool_call_id": "tc_x", "ok": True, "summary": "summary",
        "data_mode": "FORWARD_PAPER", "data_version": "dv_test", "as_of": "2026-12-30",
        "citations": [{"type": "paper_accounts", "route": "/paper"}],
        "data": {
            "date": "2026-12-30",
            "accounts": [{"account_id": f"P{i:03d}", "equity": 1000000.0, "notes": "x" * 300} for i in range(30)],
            "paper_accounts": [{"account_id": f"P{i:03d}", "daily_pnl": -1.5} for i in range(30)],
            "totals": {"n_paper_accounts": 7, "sum_daily_pnl_cny": -38234.21, "sum_total_equity_cny": 6961765.79},
            "fee_summary": {"commission_cny": 2052.62, "transfer_fee_cny": 68.35, "stamp_duty_cny": 0.0, "slippage_cost_cny": 3428.36, "total_cost_cny": 2120.97},
            "reconciliation": {"sum_account_daily_pnl_cny": -38234.21, "accounts_vs_nav_history_diff_cny": 0.0, "matches": True},
            "execution_audit": {"available": True, "checks": {"lot_violations": 0, "fee_mismatch_count": 0, "fills_above_day_high": 23, "fills_above_high_sample": [{"symbol": "[symbol]", "bps": 5.0}] * 30}},
            "market_reference": {
                "date": "2026-12-30",
                "indices": {
                    "000905": {"label": "CSI500", "open": 6284.892, "close": 6311.386, "prev_close": 6316.007, "return_open_to_close": 0.00421551, "return_close_to_close": -0.00073163},
                    "000300": {"label": "CSI300", "open": 3902.053, "close": 3950.52, "prev_close": 3912.007, "return_open_to_close": 0.0124209, "return_close_to_close": 0.00984482},
                },
            },
            "items": [{"symbol": "[symbol]", "x": "y" * 200} for _ in range(100)],
        },
    }
    text = _compact_result_for_model(big)
    assert len(text) <= MAX_TOOL_RESULT_CHARS
    obj = json.loads(text)
    d = obj["data"]
    assert d["totals"]["sum_daily_pnl_cny"] == pytest.approx(-38234.21)
    assert d["fee_summary"]["commission_cny"] == pytest.approx(2052.62)
    assert d["fee_summary"]["slippage_cost_cny"] == pytest.approx(3428.36)
    assert d["reconciliation"]["matches"] is True
    assert d["execution_audit"]["checks"]["fills_above_day_high"] == 23
    assert d["market_reference"]["indices"]["000905"]["open"] == pytest.approx(6284.892)
    assert d["market_reference"]["indices"]["000905"]["close"] == pytest.approx(6311.386)
    assert d["market_reference"]["indices"]["000905"]["prev_close"] == pytest.approx(6316.007)
    assert d["market_reference"]["indices"]["000905"]["return_open_to_close"] == pytest.approx(0.00421551)
    assert d["market_reference"]["indices"]["000300"]["return_close_to_close"] == pytest.approx(0.00984482)
    assert obj["citations"]
    # no depth-masking of nested dicts at depth 5+
    assert "…" not in json.dumps(d["market_reference"])


# --------------------------------------------------------------------- P1-2 daily observation
def _write_calendar(store: Any, days: list[dt.date]) -> None:
    p = Path(store.settings.data_dir) / "standardized" / "trade_calendar" / "all.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"trade_date": days}).write_parquet(p)


def _write_index_bars(store: Any, symbol: str, days: list[dt.date]) -> None:
    p = Path(store.settings.data_dir) / "standardized" / "index_bars" / f"symbol={symbol}.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": [symbol] * len(days), "date": days,
        "open": [5000.0 + i * 2 for i in range(len(days))],
        "high": [5010.0 + i * 2 for i in range(len(days))],
        "low": [4990.0 + i * 2 for i in range(len(days))],
        "close": [5005.0 + i * 2 for i in range(len(days))],
        "volume": [1e8] * len(days), "amount": [None] * len(days),
        "pct_chg_pct": [0.2] * len(days), "turnover_rate_pct": [None] * len(days),
        "source": ["TEST_DATA"] * len(days),
    }).write_parquet(p)


def _insert_daily_row(store: Any, *, obs_id: str, strategy_id: str, sig: str, tgt: str, payload: dict, cs_doc: dict) -> tuple[Path, Path]:
    from quantlab.paper.daily_observation import _connect, daily_root

    root = daily_root(store)
    payload_path = root / "payloads" / f"{obs_id}.json"
    cs_path = root / "cross_sections" / f"{obs_id}.json"
    payload_path.parent.mkdir(parents=True, exist_ok=True)
    cs_path.parent.mkdir(parents=True, exist_ok=True)
    payload_path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    cs_text = json.dumps(cs_doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    cs_path.write_text(cs_text, encoding="utf-8")
    cs_hash = hashlib.sha256(cs_text.strip().encode("utf-8")).hexdigest()
    con = _connect(store)
    with con:
        con.execute(
            """INSERT OR REPLACE INTO daily_observations (observation_id, strategy_id, strategy_version, signal_date, data_cutoff,
               target_execution_date, target_execution_time, source_data_available_at, data_version, code_version, status, provenance,
               proof_grade, reasons_json, n_eligible, eligible_symbols_sha256, n_symbols, content_hash, payload_path, cross_section_path,
               cross_section_sha256, started_at, computed_at, payload_created_at, persistence_started_at, persistence_confirmed_at, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (obs_id, strategy_id, "1.0.0", sig, sig, tgt, f"{tgt}T01:30:00Z", f"{sig}T07:00:00Z", "dv_test", "code",
             "FROZEN", "TRUE_PROSPECTIVE", "PERSISTENCE_CONFIRMED_V3", "[]", 2, "h", 1, "ch", str(payload_path), str(cs_path), cs_hash,
             f"{sig}T01:00:00Z", f"{sig}T01:00:00Z", f"{sig}T01:00:00Z", f"{sig}T01:00:00Z", f"{sig}T01:00:01Z", "2026-12-31T00:00:00Z"),
        )
    con.close()
    return payload_path, cs_path


def test_p1_2_random_cross_section_is_non_constant_and_matches_selection(tmp_path: Path) -> None:
    import numpy as np

    from quantlab.forward.observation import STRATEGY_BY_ID, _select_symbols

    sig = dt.date(2026, 11, 10)
    symbols = [f"{i:06d}" for i in range(1, 61)]
    eligible = np.ones(len(symbols), dtype=bool)
    strat = STRATEGY_BY_ID["random_top30_seed20260101"]
    scores = _random_cross_section_scores(strat, eligible, symbols, sig)
    assert len(scores) == 60 and len(set(scores.values())) == 60
    assert set(scores.values()) == {float(i) for i in range(60)}
    target_symbols, _tw, _legacy_scores = _select_symbols(strat, np.ones(len(symbols)), eligible, symbols, sig)
    assert len(target_symbols) == 30
    # selected members are exactly the lowest 30 permutation positions (0..29)
    assert set(target_symbols) == {sym for sym, sc in scores.items() if sc < 30}
    assert sorted(scores[sym] for sym in target_symbols) == [float(i) for i in range(30)]


def test_p1_2_index_evaluation_from_index_bars_including_legacy_payload(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    from quantlab.storage.store import DataStore

    store = DataStore(cfg.settings)
    days = [dt.date(2026, 11, d) for d in range(1, 21)]
    _write_calendar(store, days)
    _write_index_bars(store, "000905", days)
    assert _index_level(store, "000905", dt.date(2026, 11, 10)) == pytest.approx(5005.0 + 9 * 2)
    # Legacy-shaped csi500 payload (no index_symbol / index_level, empty targets, constant 1.0 scores)
    sig, tgt = "2026-11-10", "2026-11-11"
    payload = {"schema": "quantlab.daily_observation.v1", "strategy_id": "csi500_index", "signal_date": sig, "target_execution_date": tgt, "target_symbols": [], "target_weights": {}, "target_scores": {}}
    cs = {"eligible_symbols": ["000001", "600519"], "scores": {"000001": 1.0, "600519": 1.0}, "n_eligible": 2, "n_scores": 2}
    payload_path, _cs_path = _insert_daily_row(store, obs_id="obs_idx_legacy", strategy_id="csi500_index", sig=sig, tgt=tgt, payload=payload, cs_doc=cs)
    before = payload_path.read_bytes()
    res = evaluate_daily_observations(store, dt.date(2026, 11, 20), persist=True)
    idx = next(r for r in res["results"] if r["observation_id"] == "obs_idx_legacy")
    # signal 11-10 index close = 5005 + 9*2 = 5023; target 11-11 open = 5000+10*2=5020; exit 11-12 open = 5022
    sig_close = 5005.0 + 9 * 2
    entry_open = 5000.0 + 10 * 2
    exit_open = 5000.0 + 11 * 2
    assert idx["status"] == "EVALUATED"
    assert idx["index_symbol"] == "000905" and idx["index_evaluation_source"] == "standardized/index_bars"
    assert idx["index_level_signal_close"] == pytest.approx(sig_close)
    assert idx["frozen_index_level"] is None
    assert idx["next_open_return"] == pytest.approx(exit_open / entry_open - 1.0)
    assert idx["forward_returns"]["1"] == pytest.approx((5005.0 + 10 * 2) / sig_close - 1.0)
    assert idx["forward_returns"]["5"] == pytest.approx((5005.0 + 14 * 2) / sig_close - 1.0)
    assert idx["rank_ic_5d"] is None and idx["rank_ic_scope"] == "NOT_APPLICABLE_INDEX_LEVEL"
    assert any("payloads are never rewritten" in x for x in idx["evaluation_limitations"])
    # immutable payload file was not rewritten
    assert payload_path.read_bytes() == before
    # persisted evaluation row exists
    import sqlite3

    con = sqlite3.connect(str(Path(cfg.settings.artifacts_dir) / "paper" / "daily_observation" / "daily.sqlite"))
    assert con.execute("SELECT status FROM daily_evaluations WHERE observation_id='obs_idx_legacy'").fetchone()[0] == "EVALUATED"
    con.close()
    # A future-style payload with frozen index level is used directly and has no limitation note.
    payload2 = {**payload, "index_symbol": "000905", "index_level": 5023.0, "target_kind": "index"}
    _insert_daily_row(store, obs_id="obs_idx_frozen", strategy_id="csi500_index", sig=sig, tgt=tgt, payload=payload2, cs_doc={**cs, "scores": {}, "eligible_symbols": [], "cross_section_semantics": "INDEX_LEVEL_OBSERVATION_NOT_APPLICABLE"})
    res2 = evaluate_daily_observations(store, dt.date(2026, 11, 20), persist=False)
    idx2 = next(r for r in res2["results"] if r["observation_id"] == "obs_idx_frozen")
    assert all("payloads are never rewritten" not in x for x in idx2.get("evaluation_limitations", []))


def test_p1_2_constant_score_semantics_disclosed_and_rank_ic_not_fabricated(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)
    from quantlab.storage.store import DataStore

    store = DataStore(cfg.settings)
    days = [dt.date(2026, 11, d) for d in range(1, 21)]
    _write_calendar(store, days)
    # stock_bars only has 000001 for Nov 1..30 in the synthetic fixture; 000001 close rises; use target 000001
    sig, tgt = "2026-11-10", "2026-11-11"
    # Legacy EW constant scores: rank_ic not applicable, next_open_return still evaluated
    ew_payload = {"strategy_id": "theoretical_ew_market", "signal_date": sig, "target_execution_date": tgt, "target_symbols": ["000001"], "target_weights": {"000001": 1.0}}
    cs = {"eligible_symbols": ["000001", "600519"], "scores": {"000001": 1.0, "600519": 1.0}, "n_eligible": 2, "n_scores": 2}
    _insert_daily_row(store, obs_id="obs_ew_const", strategy_id="theoretical_ew_market", sig=sig, tgt=tgt, payload=ew_payload, cs_doc=cs)
    # Legacy random constant scores (old payload): explicit legacy note
    rnd_payload = {"strategy_id": "random_top30_seed20260101", "signal_date": sig, "target_execution_date": tgt, "target_symbols": ["000001"], "target_weights": {"000001": 1.0}}
    _insert_daily_row(store, obs_id="obs_rnd_legacy", strategy_id="random_top30_seed20260101", sig=sig, tgt=tgt, payload=rnd_payload, cs_doc=cs)
    # New-style random semantics with non-constant scores: Rank IC evaluable (if enough symbols >=5; only 2 here so note none)
    rnd_new_payload = {**rnd_payload, "signal_date": "2026-11-12", "target_execution_date": "2026-11-13", "cross_section_semantics": "SEEDED_RANDOM_PERMUTATION_POSITION", "rank_ic_evaluable": True}
    cs_new = {"eligible_symbols": ["000001", "600519"], "scores": {"000001": 0.0, "600519": 1.0}, "n_eligible": 2, "n_scores": 2, "cross_section_semantics": "SEEDED_RANDOM_PERMUTATION_POSITION", "rank_ic_evaluable": True}
    _insert_daily_row(store, obs_id="obs_rnd_new", strategy_id="random_top30_seed20260101", sig="2026-11-12", tgt="2026-11-13", payload=rnd_new_payload, cs_doc=cs_new)
    res = evaluate_daily_observations(store, dt.date(2026, 11, 14), persist=False)
    by = {r["observation_id"]: r for r in res["results"]}
    ew = by["obs_ew_const"]
    assert ew["scores_constant"] is True and ew["rank_ic_evaluable"] is False
    assert ew["rank_ic_5d"] is None and "constant_scores_uniform_theoretical_ew_rank_ic_not_applicable" in (ew["rank_ic_note"] or "")
    assert ew["next_open_return"] is not None and ew["status"] == "EVALUATED"
    legacy = by["obs_rnd_legacy"]
    assert legacy["scores_constant"] is True and legacy["rank_ic_evaluable"] is False
    assert "legacy_random_placeholder" in (legacy["rank_ic_note"] or "")
    new = by["obs_rnd_new"]
    assert new["scores_constant"] is False and new["rank_ic_evaluable"] is True
    assert new["cross_section_semantics"] == "SEEDED_RANDOM_PERMUTATION_POSITION"
    assert new["rank_ic_note"] is None


def test_visual_p1_2_plan_and_job_notifications_resolve_on_state_change(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        spec = _spec_dict()
        # MODIFY resolves waiting notification
        svc.create_research_plan(
            plan_id="plan_notif_modify", session_id=None, turn_id=None, job_type="BACKTEST", title="mod", spec_yaml=spec_to_yaml(spec),
            plan_card={"title": "mod", "estimate": {"within_budget": True}, "job_type": "BACKTEST"}, budget={"within_budget": True},
            params={"job_type": "BACKTEST", "mode": "DEMO"}, mode="DEMO", replay_window=None,
        )
        n0 = c.get("/api/v1/notifications").json()
        assert n0["unread_action_count"] == 1 and n0["unread_count"] == 1
        r = c.post("/api/v1/assistant/research/plans/plan_notif_modify/approve", json={"decision": "MODIFY"}, headers=h)
        assert r.status_code == 200
        n1 = c.get("/api/v1/notifications").json()
        assert n1["unread_action_count"] == 0 and n1["unread_count"] == 0
        item = next(x for x in n1["items"] if "mod" in (x.get("title") or "") or "mod" in (x.get("body") or ""))
        assert item["resolved"] is True and item["requires_action"] is False and "MODIFIED" in (item.get("body") or "")
        # CANCEL resolves waiting notification
        svc.create_research_plan(
            plan_id="plan_notif_cancel", session_id=None, turn_id=None, job_type="BACKTEST", title="can", spec_yaml=spec_to_yaml(spec),
            plan_card={"title": "can", "estimate": {"within_budget": True}, "job_type": "BACKTEST"}, budget={"within_budget": True},
            params={"job_type": "BACKTEST", "mode": "DEMO"}, mode="DEMO", replay_window=None,
        )
        assert c.get("/api/v1/notifications").json()["unread_action_count"] == 1
        assert c.post("/api/v1/assistant/research/plans/plan_notif_cancel/approve", json={"decision": "CANCEL"}, headers=h).status_code == 200
        assert c.get("/api/v1/notifications").json()["unread_action_count"] == 0
        # EXECUTE resolves waiting notification; job execution resolves any job waiting notifications
        svc.create_research_plan(
            plan_id="plan_notif_exec", session_id=None, turn_id=None, job_type="BACKTEST", title="exec", spec_yaml=spec_to_yaml(spec),
            plan_card={"title": "exec", "estimate": {"within_budget": True}, "job_type": "BACKTEST"}, budget={"within_budget": True},
            params={"job_type": "BACKTEST", "mode": "DEMO"}, mode="DEMO", replay_window=None,
        )
        ap = c.post("/api/v1/assistant/research/plans/plan_notif_exec/approve", json={"decision": "EXECUTE"}, headers=h)
        assert ap.status_code == 200
        jid = ap.json()["job"]["job_id"]
        _wait_job(c, jid)
        n2 = c.get("/api/v1/notifications").json()
        assert n2["unread_action_count"] == 0
        resolved = [x for x in n2["items"] if x["resolved"]]
        assert any("EXECUTED" in (x.get("body") or "") for x in resolved)
        # Waiting job notification resolves when job is cancelled
        from quantlab.assistant.notifications import create_notification
        create_notification(svc.store, "USER_INPUT_REQUIRED", "waiting custom", body="wait", job_id="job_custom_wait", dedupe_key="job:job_custom_wait:waiting:1", action_url="/jobs/job_custom_wait")
        assert c.get("/api/v1/notifications").json()["unread_action_count"] == 1
        from quantlab.assistant.notifications import notify_job_state
        notify_job_state(svc.store, {"job_id": "job_custom_wait", "job_type": "REPORT_GENERATION", "title": "waiting custom", "status": "CANCELLED"})
        assert c.get("/api/v1/notifications").json()["unread_action_count"] == 0
    finally:
        c.close()


def test_visual_p1_8_dsml_markup_never_returned_in_messages_or_previews(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        sid = c.post("/api/v1/assistant/sessions", json={"title": "legacy dsml", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
        raw_dsml = '<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="get_research_details">\n<｜｜DSML｜｜ parameter name="study_id" string="true">study_001_low_amount_v2</｜｜DSML｜｜ parameter>\n</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>'
        svc.store.execute("INSERT INTO messages (message_id, session_id, sequence, role, content, status, turn_id, created_at, meta_json) VALUES (?,?,?,?,?,?,?,?,?)", ("msg_legacy_dsml", sid, 1, "assistant", raw_dsml, "FINAL", "turn_x", "2026-12-31T00:00:00Z", "{}"))
        msgs = c.get(f"/api/v1/assistant/sessions/{sid}/messages").json()["messages"]
        content = msgs[-1]["content"]
        assert "DSML" not in content and "<｜" not in content and "invoke name" not in content
        assert "unparsed tool-request" in content
        sessions = c.get("/api/v1/assistant/sessions").json()["sessions"]
        s = next(x for x in sessions if x["session_id"] == sid)
        assert "DSML" not in (s.get("last_message_preview") or "") and "<｜" not in (s.get("last_message_preview") or "")
        # mixed text + markup keeps text and hides markup
        from quantlab.assistant.security import strip_tool_markup
        clean, had = strip_tool_markup('Prefix answer\n<invoke name="list_factors"><parameter name="q">x</parameter></invoke>\nSuffix')
        assert had and "Prefix answer" in clean and "Suffix" in clean and "invoke" not in clean
        # unpaired closing tag with full-width bars (legacy session payload)
        stray = '<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="get_data_quality">\n\n</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>'
        clean2, had2 = strip_tool_markup(stray)
        assert had2 and "DSML" not in clean2 and "｜" not in clean2
        assert "unparsed tool-request" in clean2
        clean3, had3 = strip_tool_markup('Answer text\n</｜｜DSML｜｜ calls>')
        assert had3 and "Answer text" in clean3 and "DSML" not in clean3 and "｜" not in clean3
        sid2 = c.post("/api/v1/assistant/sessions", json={"title": "legacy stray dsml", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
        svc.store.execute("INSERT INTO messages (message_id, session_id, sequence, role, content, status, turn_id, created_at, meta_json) VALUES (?,?,?,?,?,?,?,?,?)", ("msg_legacy_dsml2", sid2, 1, "assistant", stray, "FINAL", "turn_y", "2026-12-31T00:00:00Z", "{}"))
        msg2 = c.get(f"/api/v1/assistant/sessions/{sid2}/messages").json()["messages"][-1]["content"]
        assert "DSML" not in msg2 and "｜" not in msg2 and "unparsed tool-request" in msg2
        sess2 = next(x for x in c.get("/api/v1/assistant/sessions").json()["sessions"] if x["session_id"] == sid2)
        assert "DSML" not in (sess2.get("last_message_preview") or "") and "｜" not in (sess2.get("last_message_preview") or "")
    finally:
        c.close()


def test_visual_r2_legacy_executed_plan_notification_is_rendered_resolved_without_db_write(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        spec = _spec_dict()
        svc.create_research_plan(
            plan_id="plan_legacy_resolved", session_id=None, turn_id=None, job_type="BACKTEST", title="legacy plan", spec_yaml=spec_to_yaml(spec),
            plan_card={"title": "legacy plan", "estimate": {"within_budget": True}, "job_type": "BACKTEST"}, budget={"within_budget": True},
            params={"job_type": "BACKTEST", "mode": "DEMO"}, mode="DEMO", replay_window=None,
        )
        # simulate a pre-fix legacy row and already-executed plan without using lifecycle resolution
        svc.store.execute("UPDATE research_plans SET status='EXECUTED', decision='EXECUTE', decided_at='2026-12-31T02:00:00Z' WHERE plan_id='plan_legacy_resolved'")
        svc.store.execute(
            "UPDATE notifications SET read_at='2026-12-31T02:00:01Z', resolved_at=NULL, requires_action=1, body='计划 plan_legacy_resolved 等待 执行/修改/取消。' WHERE dedupe_key='plan:plan_legacy_resolved:waiting'"
        )
        before = svc.store.one("SELECT resolved_at, body, requires_action FROM notifications WHERE dedupe_key='plan:plan_legacy_resolved:waiting'")
        res = c.get("/api/v1/notifications").json()
        item = next(x for x in res["items"] if x.get("notification_id") and "plan_legacy_resolved" in (x.get("body") or ""))
        assert item["resolved"] is True and item["requires_action"] is False
        assert "DSML" not in (item.get("body") or "") and "等待" not in (item.get("body") or "")
        assert "已处理" in (item.get("body") or "") and "已执行" in (item.get("body") or "")
        assert res["unread_count"] == 0 and res["unread_action_count"] == 0
        after = svc.store.one("SELECT resolved_at, body, requires_action FROM notifications WHERE dedupe_key='plan:plan_legacy_resolved:waiting'")
        assert after == before and after["resolved_at"] is None and after["requires_action"] == 1
    finally:
        c.close()
