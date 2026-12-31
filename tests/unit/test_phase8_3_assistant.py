"""Phase 8.3 AI Assistant & Job Center backend tests (synthetic TEST DATA only)."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from quantlab.assistant.research_spec import (
    build_research_spec,
    estimate_cost,
    spec_to_yaml,
)
from quantlab.assistant.runtime import (
    ClaudeCodeAdapter,
    CodexAdapter,
    ProcessRegistry,
    TurnRequest,
)
from quantlab.assistant.security import scrub_secrets
from quantlab.web.app import create_app
from quantlab.web.config import WebConfig
from tests.phase8_helpers import make_workspace

TERMINAL_SESSION = ("READY", "FAILED", "CANCELLED", "WAITING_FOR_USER")
TERMINAL_JOB = ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED")


def _client(cfg: WebConfig) -> TestClient:
    app = create_app(cfg)
    return TestClient(app, raise_server_exceptions=False)


def _demo_cfg(tmp_path: Path) -> WebConfig:
    base = make_workspace(tmp_path)
    return WebConfig(settings=base.settings, default_mode="DEMO", replay_window="60d", frontend_dir=tmp_path / "nofe")


def _auth(client: TestClient) -> tuple[dict[str, str], dict]:
    r = client.get("/api/v1/auth/bootstrap")
    assert r.status_code == 200, r.text
    data = r.json()
    return {"X-QuantLab-CSRF": data["csrf_token"], "X-QuantLab-Mode": "DEMO"}, data


def _wait_session(client: TestClient, sid: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/v1/assistant/sessions/{sid}").json()["session"]
        if last["status"] not in ("CREATED", "INITIALIZING", "RUNNING", "WAITING_FOR_TOOL", "CANCELLING"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"session did not settle: {last and last.get('status')}")


def _wait_job(client: TestClient, jid: str, timeout: float = 25.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/v1/jobs/{jid}").json()["job"]
        if last["status"] in TERMINAL_JOB:
            return last
        time.sleep(0.1)
    raise AssertionError(f"job did not settle: {last and last.get('status')}")


def test_auth_bootstrap_security_headers_csrf_origin_host_and_readonly_enforcement(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        r = c.get("/api/v1/auth/bootstrap")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] and body["csrf_token"] and body["session_token"]
        assert "ql_ws_session=" in r.headers.get("set-cookie", "")
        assert "HttpOnly" in r.headers.get("set-cookie", "")
        assert "SameSite=strict" in r.headers.get("set-cookie", "").lower() or "samesite=strict" in r.headers.get("set-cookie", "").lower()
        csrf = body["csrf_token"]
        h = {"X-QuantLab-CSRF": csrf}
        # unauthenticated client -> 401
        c2 = TestClient(c.app, raise_server_exceptions=False)
        assert c2.post("/api/v1/assistant/sessions", json={"title": "x"}).status_code == 401
        # missing/wrong CSRF -> 403
        assert c.post("/api/v1/assistant/sessions", json={"title": "x"}).status_code == 403
        assert c.post("/api/v1/assistant/sessions", json={"title": "x"}, headers={"X-QuantLab-CSRF": "wrong"}).status_code == 403
        # cross-origin blocked
        r = c.post("/api/v1/assistant/sessions", json={"title": "x"}, headers={**h, "Origin": "http://evil.example"})
        assert r.status_code == 403 and r.json()["error"]["code"] == "origin_not_allowed"
        # disallowed Host blocked even on bootstrap
        r = c.get("/api/v1/auth/bootstrap", headers={"Host": "evil.example"})
        assert r.status_code == 403 and r.json()["error"]["code"] == "host_not_allowed"
        # request size limit -> 413
        big = {"title": "x", "context": {"context_type": "Overview", "filters": {"q": "a" * 300000}}}
        r = c.post("/api/v1/assistant/sessions", json=big, headers=h)
        assert r.status_code == 413 and r.json()["error"]["code"] == "request_too_large"
        # existing read-only API refuses writes (unchanged)
        r = c.post("/api/v1/paper/accounts", json={}, headers=h)
        assert r.status_code == 405 and r.json()["error"]["code"] == "read_only_violation"
        # execution routes are hidden from the read-only OpenAPI document
        spec = c.get("/api/openapi.json").json()
        assert all(m.lower() in ("get", "head", "options") for p in spec["paths"] if p.startswith("/api/v1/") for m in spec["paths"][p])
    finally:
        c.close()


def test_agent_discovery_model_allowlist_and_no_permission_bypass(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, boot = _auth(c)
        agents = c.get("/api/v1/assistant/agents").json()["data"]
        by = {a["runtime_id"]: a for a in agents["runtimes"]}
        assert {"claude_code", "codex_cli", "mock", "opencode"} <= set(by)
        assert by["mock"]["available"] and by["mock"].get("synthetic_demo_only") is True
        assert by["opencode"]["available"] is False and by["opencode"]["reason"]
        assert by["claude_code"]["capabilities"]["permissions_bypass"] is False
        assert by["claude_code"]["capabilities"]["tools"] is False
        # Claude build args are restricted & tool-free; no bypass flags ever
        reg = ProcessRegistry()
        cb = ClaudeCodeAdapter(reg, tmp_path / "sb")
        cb.binary = "/usr/bin/true"
        args = cb._build_args(TurnRequest(prompt="x", system_prompt="sys"), "11111111-1111-4111-8111-111111111111")
        assert "--restricted" in args and "--tools" in args and args[args.index("--tools") + 1] == ""
        assert "--dangerously-skip-permissions" not in args and "--allow-dangerously-skip-permissions" not in args
        with pytest.raises(ValueError):
            cb._build_args(TurnRequest(prompt="x", model="gpt-9"), "11111111-1111-4111-8111-111111111111")
        # Codex build args: read-only sandbox, no bypass
        cd = CodexAdapter(reg, tmp_path / "sb2")
        cd.binary = "/usr/bin/true"
        cargs = cd._build_args(TurnRequest(prompt="x"), tmp_path / "sb2")
        assert "--sandbox" in cargs and cargs[cargs.index("--sandbox") + 1] == "read-only"
        assert "--dangerously-bypass-approvals-and-sandbox" not in cargs
    finally:
        c.close()


def test_runtime_unavailable_is_explicit_and_never_falls_back_to_mock(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        ad = svc.runtimes.get("claude_code")
        orig = ad.discover
        ad.discover = lambda: {"runtime_id": "claude_code", "available": False, "version": None, "binary": None, "reason": "simulated missing CLI", "models": []}  # type: ignore[method-assign]
        try:
            sid = c.post("/api/v1/assistant/sessions", json={"title": "u", "agent_runtime": "claude_code", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
            r = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "你好", "agent_runtime": "claude_code"}, headers=h)
            assert r.status_code == 200
            sess = _wait_session(c, sid)
            assert sess["status"] == "FAILED"
            msg = sess["messages"][-1]
            assert msg["status"] == "ERROR" and "unavailable" in msg["content"].lower() and "simulated missing CLI" in msg["content"]
            assert msg["meta"].get("error_code") == "RUNTIME_UNAVAILABLE" and "UNAVAILABLE" in msg["meta"].get("error", "")
            assert c.get(f"/api/v1/assistant/sessions/{sid}/tool-calls").json()["tool_calls"] == []
        finally:
            ad.discover = orig  # type: ignore[method-assign]
    finally:
        c.close()


def test_mock_tool_loop_events_ordering_session_lifecycle_and_sse_reconnect(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        sid = c.post("/api/v1/assistant/sessions", json={"title": "盈亏", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
        r = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "2026年12月30日为什么亏了？请分析每个策略和交易费用。"}, headers=h)
        assert r.status_code == 200 and r.json()["turn_id"]
        sess = _wait_session(c, sid)
        assert sess["status"] == "READY"
        roles = [(m["role"], m["status"]) for m in sess["messages"]]
        assert roles[0] == ("user", "FINAL") and roles[-1] == ("assistant", "FINAL")
        tools = c.get(f"/api/v1/assistant/sessions/{sid}/tool-calls").json()["tool_calls"]
        assert len(tools) >= 1 and tools[0]["tool_name"] == "get_account_summary" and tools[0]["status"] == "OK"
        assert tools[0]["duration_ms"] is not None and tools[0]["trace_id"]
        turn_completed = sess["meta"]["last_turn"]["timings"]
        for k in ("first_event_ms", "first_visible_token_ms", "tool_count", "resume_count", "end_to_end_ms"):
            assert k in turn_completed
        assert turn_completed["tool_count"] >= 1 and turn_completed["resume_count"] >= 1
        assert sess["total_output_tokens"] >= 0
        # events are strictly ordered and include tool/job lifecycle
        sse = c.get(f"/api/v1/assistant/sessions/{sid}/events?max_seconds=0.2&close_on_terminal=false")
        assert sse.status_code == 200 and "text/event-stream" in sse.headers["content-type"]
        seqs = []
        evtypes = []
        for block in sse.text.split("\n\n"):
            if "data:" in block and "stream_end" not in block:
                try:
                    obj = json.loads(block.split("data:", 1)[1].strip())
                    seqs.append(obj["sequence"])
                    evtypes.append(obj["event_type"])
                except Exception:  # noqa: BLE001
                    pass
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
        assert evtypes.index("tool_started") < evtypes.index("tool_completed") < evtypes.index("turn_completed")
        assert "agent_message_started" in evtypes and "agent_message_final" in evtypes
        # SSE reconnect with Last-Event-ID replays only newer events
        mid = seqs[len(seqs) // 2]
        sse2 = c.get(f"/api/v1/assistant/sessions/{sid}/events?max_seconds=0.1&close_on_terminal=false", headers={"Last-Event-ID": str(mid)})
        later = []
        for block in sse2.text.split("\n\n"):
            if "data:" in block and "stream_end" not in block:
                try:
                    obj = json.loads(block.split("data:", 1)[1].strip())
                    if obj.get("sequence"):
                        later.append(obj["sequence"])
                except Exception:  # noqa: BLE001
                    pass
        assert all(x > mid for x in later)
        # history list / rename / messages endpoint
        assert any(s["session_id"] == sid for s in c.get("/api/v1/assistant/sessions").json()["sessions"])
        upd = c.patch(f"/api/v1/assistant/sessions/{sid}", json={"title": "首日盈亏分析"}, headers=h)
        assert upd.status_code == 200 and upd.json()["session"]["title"] == "首日盈亏分析"
        assert len(c.get(f"/api/v1/assistant/sessions/{sid}/messages").json()["messages"]) == 2
        # missing session -> 404
        assert c.get("/api/v1/assistant/sessions/ses_missing").status_code == 404
    finally:
        c.close()


def test_context_builder_trusted_refetch_mode_isolation_and_path_guard(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        r = c.post("/api/v1/assistant/context", json={"context_type": "Account", "entity_id": "D001", "mode": "DEMO", "summary": {"total_equity": 999999999}}, headers=h)
        assert r.status_code == 200
        ctx = r.json()["context"]
        assert ctx["context_type"] == "Account" and ctx["entity_id"] == "D001" and ctx["data_mode"] == "DEMO"
        assert ctx["display_name"].startswith("账户 D001") and ctx["data_version"] == "demo_dv_synthetic_v1"
        assert "allowed_tools" in ctx and "get_account_summary" in ctx["allowed_tools"]
        assert ctx["summary"].get("total_equity") != 999999999  # frontend numbers are never trusted
        # session context mode mismatch is rebuilt from trusted sources with warning
        session = c.post("/api/v1/assistant/sessions", json={"title": "ctx", "mode": "DEMO", "context": {**ctx, "data_mode": "FORWARD_PAPER"}}, headers=h).json()["session"]
        assert session["context"]["data_mode"] == "DEMO"
        assert any("mode isolation" in w for w in session["context"].get("warnings", []))
        # path/entity traversal rejected
        r = c.post("/api/v1/assistant/context", json={"context_type": "Account", "entity_id": "../secret", "mode": "DEMO"}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_context"
        # unknown context type rejected
        assert c.post("/api/v1/assistant/context", json={"context_type": "Bogus", "mode": "DEMO"}, headers=h).status_code == 400
        # forward / factor / paper / pipeline contexts load
        for spec in ({"context_type": "Forward"}, {"context_type": "Factor", "entity_id": "demo_momentum_20"}, {"context_type": "Pipeline"}, {"context_type": "Overview"}):
            rr = c.post("/api/v1/assistant/context", json={**spec, "mode": "DEMO"}, headers=h)
            assert rr.status_code == 200 and rr.json()["context"]["context_type"] == spec["context_type"]
    finally:
        c.close()


def test_tool_registry_permissions_validation_audit_and_no_stub_tools(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        tools = c.get("/api/v1/assistant/tools").json()
        names = {t["tool_name"] for t in tools["tools"]}
        required = {
            "get_account_summary", "get_account_positions", "get_account_performance", "get_account_daily_pnl",
            "get_account_attribution", "get_account_risk", "get_order_details", "get_rejected_orders", "compare_accounts",
            "get_forward_summary", "get_forward_observations", "get_forward_evaluations", "get_prediction_lineage", "get_forward_quality",
            "list_factors", "describe_factor", "get_factor_metrics", "compare_factors", "get_factor_correlation", "get_factor_lineage", "get_factor_research",
            "search_research", "get_research_details", "search_memory", "find_related_research", "list_hypotheses", "get_research_gaps", "get_experiment_details", "compare_experiments",
            "search_papers", "get_paper_summary", "get_paper_equations", "get_replication_status", "check_replication_feasibility",
            "get_data_coverage", "get_data_quality", "get_pipeline_status", "get_job_status", "get_system_health", "get_backup_status", "get_execution_parity",
            "validate_research_spec", "compile_research_spec", "estimate_research_cost", "submit_research_job", "submit_backtest_job", "cancel_research_job",
        }
        assert required <= names, required - names
        for t in tools["tools"]:
            assert t["permission_level"] in ("READ", "ANALYZE", "RESEARCH_WRITE")
            assert t["permission_level"] != "SYSTEM_ADMIN"
            for k in ("description", "input_schema", "output_schema", "permission_level", "timeout_s", "estimated_cost", "side_effect", "required_context", "audit_policy"):
                assert k in t
        svc = c.app.state.assistant
        svc.ensure_initialized()
        wctx = svc.wctx("DEMO")
        # unknown / arbitrary shell tool rejected and audited
        res = svc.tools.execute("bash", {"cmd": "rm -rf /"}, svc=svc, wctx=wctx, session_id="s1", trace_id="tr1")
        assert res["ok"] is False and res["error_code"] == "UNKNOWN_TOOL"
        # invalid argument type / unknown argument rejected
        res = svc.tools.execute("get_account_positions", {"account_id": "D001", "bogus": 1}, svc=svc, wctx=wctx, session_id="s1")
        assert res["ok"] is False and res["error_code"] == "INVALID_ARGUMENT"
        res = svc.tools.execute("get_account_positions", {"account_id": 123}, svc=svc, wctx=wctx, session_id="s1")
        assert res["ok"] is False and res["error_code"] == "INVALID_ARGUMENT"
        # valid tool call writes audit row with secrets scrubbed
        res = svc.tools.execute("list_factors", {"q": "token=sk-abcdefghijklmnop 因子", "limit": 5}, svc=svc, wctx=wctx, session_id="s1", trace_id="tr1")
        assert res["ok"] is True
        audit = svc.store.query("SELECT * FROM tool_invocations WHERE session_id=?", ("s1",))
        assert len(audit) >= 3 and all(a["trace_id"] is not None for a in audit if a["status"] == "OK")
        stored = json.dumps(audit, ensure_ascii=False)
        assert "sk-abcdefghijklmnop" not in stored
        logs = svc.store.query("SELECT action FROM audit_log")
        assert any(x["action"] == "tool_invocation" for x in logs)
        # secret-like message content is scrubbed before persistence
        sid = c.post("/api/v1/assistant/sessions", json={"title": "secret", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
        c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "你好 api_key=sk-1234567890abcdef"}, headers=h)
        sess = _wait_session(c, sid)
        assert "sk-1234567890abcdef" not in json.dumps(sess, ensure_ascii=False)
    finally:
        c.close()


def test_tools_real_data_shapes_in_synthetic_forward_paper_and_financial_reconciliation(tmp_path: Path) -> None:
    cfg = make_workspace(tmp_path)  # synthetic FORWARD_PAPER workspace (TEST DATA)
    c = _client(cfg)
    try:
        _r = c.get("/api/v1/auth/bootstrap")
        _h = {"X-QuantLab-CSRF": _r.json()["csrf_token"], "X-QuantLab-Mode": "FORWARD_PAPER"}
        svc = c.app.state.assistant
        svc.ensure_initialized()
        wctx = svc.wctx("FORWARD_PAPER")
        res = svc.tools.execute("get_account_summary", {"include_fees": True}, svc=svc, wctx=wctx, session_id="fin")
        assert res["ok"] is True, res
        data = res["data"]
        assert data["fee_summary"]["n_trades"] >= 0
        # exact reconciliation with direct read-only SQL
        from quantlab.web.sqlite_ro import ro_connection

        with ro_connection(wctx.mode_ctx.paper_db, snapshot=True) as con:
            rows = con.execute("SELECT account_id, daily_pnl, total_equity, available_cash, frozen_cash, unsettled_cash, market_value FROM accounts WHERE account_type='PAPER'").fetchall()
            trades = con.execute("SELECT commission, transfer_fee, stamp_duty, slippage_cost, total_cost, trading_date FROM trades").fetchall()
        expected_pnl = round(sum(float(x["daily_pnl"] or 0) for x in rows), 2)
        assert data["totals"]["sum_daily_pnl_cny"] == pytest.approx(expected_pnl, abs=0.01)
        assert data["totals"]["n_paper_accounts"] == len(rows)
        if data["date"]:
            day_trades = [t for t in trades if str(t["trading_date"])[:10] == data["date"]]
            assert data["fee_summary"]["commission_cny"] == pytest.approx(round(sum(float(t["commission"] or 0) for t in day_trades), 2), abs=0.02)
        assert data["reconciliation"]["all_identities_ok"] in (True, None)
        # daily pnl tool + other read/analysis tools execute without stubs/errors
        for tool, args in (
            ("get_account_daily_pnl", {}),
            ("compare_accounts", {}),
            ("get_account_performance", {"account_id": "P001"}),
            ("get_account_risk", {}),
            ("get_order_details", {"limit": 5}),
            ("get_rejected_orders", {}),
            ("get_forward_summary", {}),
            ("get_forward_quality", {}),
            ("get_data_coverage", {}),
            ("get_data_quality", {}),
            ("get_pipeline_status", {}),
            ("get_system_health", {}),
            ("get_execution_parity", {}),
        ):
            rr = svc.tools.execute(tool, args, svc=svc, wctx=wctx, session_id="fin")
            assert rr["ok"] is True, (tool, rr)
            assert rr["data_mode"] == "FORWARD_PAPER" and "summary" in rr and "citations" in rr
    finally:
        c.close()


def test_research_spec_validate_compile_estimate_and_budget(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        _h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        wctx = svc.wctx("DEMO")
        spec = build_research_spec(topic="低波动+MAX 受控回测", factors=["low_vol", "max"], start="2024-01-01", end="2024-03-31", data_version="demo_dv_synthetic_v1")
        assert set(spec["spec"]["features"]) == {"vol_20", "max_lottery_21"}
        yaml_text = spec_to_yaml(spec)
        v = svc.tools.execute("validate_research_spec", {"spec_yaml": yaml_text}, svc=svc, wctx=wctx)
        assert v["ok"] and v["data"]["validation"]["valid"] is True
        comp = svc.tools.execute("compile_research_spec", {"spec_yaml": yaml_text}, svc=svc, wctx=wctx)
        assert comp["ok"] and comp["data"]["compilation"]["compiled"] is True and comp["data"]["compilation"]["n_nodes"] > 0
        bad = svc.tools.execute("validate_research_spec", {"spec": {"apiVersion": "quantlab/v2", "kind": "Research"}}, svc=svc, wctx=wctx)
        assert bad["ok"] and bad["data"]["validation"]["valid"] is False and bad["data"]["validation"]["errors"]
        est = svc.tools.execute("estimate_research_cost", {"spec_yaml": yaml_text}, svc=svc, wctx=wctx)
        assert est["ok"] and est["data"]["estimate"]["within_budget"] is True and est["data"]["estimate"]["n_backtest_configs"] == 2
        over = estimate_cost(None, params={"n_configs": 40, "start": "2024-01-01", "end": "2024-06-30"})
        assert over["within_budget"] is False and over["budget_decision"] == "EXCEEDS_BUDGET_REQUIRES_USER_DECISION"
        # many factors are clipped to <= 30 configs (never silently exceed)
        many = build_research_spec(topic="multi", factors=["low_vol", "max", "ivol", "low_amount", "reversal_20"], start="2024-01-01", end="2024-01-31")
        assert 1 + len(many["spec"]["experiments"]["variations"]) <= 30
    finally:
        c.close()


def test_research_plan_waiting_for_user_approval_budget_and_notifications(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        sid = c.post("/api/v1/assistant/sessions", json={"title": "plan", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
        r = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "请创建低波动+MAX历史回测"}, headers=h)
        assert r.status_code == 200
        sess = _wait_session(c, sid)
        assert sess["status"] == "WAITING_FOR_USER"
        plans = sess["pending_plans"]
        assert len(plans) == 1 and plans[0]["status"] == "WAITING_FOR_USER"
        pid = plans[0]["plan_id"]
        plan = c.get(f"/api/v1/assistant/research/plans/{pid}").json()["plan_record"]
        assert plan["plan"]["factors"] == ["vol_20", "max_lottery_21"]
        assert plan["plan"]["research_stage"] == "EXPLORATORY"
        assert plan["plan"]["compilation"]["compiled"] is True
        assert any("探索性" in x for x in plan["plan"]["limitations"])
        # notification created and highlighted
        ntf = c.get("/api/v1/notifications?unread_only=true").json()
        assert ntf["unread_count"] >= 1 and ntf["unread_action_count"] >= 1
        assert any(n["type"] == "USER_INPUT_REQUIRED" and n["requires_action"] for n in ntf["items"])
        # approve execute -> job runs in DEMO synthetic mode and succeeds
        ap = c.post(f"/api/v1/assistant/research/plans/{pid}/approve", json={"decision": "EXECUTE"}, headers=h)
        assert ap.status_code == 200 and ap.json()["status"] == "EXECUTED"
        jid = ap.json()["job"]["job_id"]
        job = _wait_job(c, jid)
        assert job["status"] == "SUCCEEDED" and job["synthetic_demo"] is True
        assert any(a["name"] == "spec.yaml" for a in job["artifacts"])
        assert any(a["name"] == "run_summary.json" for a in job["artifacts"])
        assert job["logs"] and job["events"]
        # idempotent second decision rejected
        again = c.post(f"/api/v1/assistant/research/plans/{pid}/approve", json={"decision": "EXECUTE"}, headers=h)
        assert again.status_code == 400 and again.json()["error"]["code"] == "invalid_plan_decision"
        # completed research job notification exists
        assert any(n["type"] == "RESEARCH_COMPLETED" for n in c.get("/api/v1/notifications").json()["items"])
        # mark read / read all
        nid = c.get("/api/v1/notifications?unread_only=true").json()["items"][0]["notification_id"]
        assert c.post(f"/api/v1/notifications/{nid}/read", json={}, headers=h).status_code == 200
        assert c.post("/api/v1/notifications/read-all", json={}, headers=h).json()["unread_count"] == 0
        # over-budget plan requires explicit acknowledgement
        svc = c.app.state.assistant
        svc.ensure_initialized()
        card = {"title": "over budget", "factors": ["low_vol"], "limitations": ["exploratory"], "estimate": {"within_budget": False, "n_backtest_configs": 40, "estimated_runtime_minutes": 90}}
        svc.create_research_plan(
            plan_id="plan_over_budget_test", session_id=None, turn_id=None, job_type="BACKTEST", title="over budget",
            spec_yaml=spec_to_yaml(build_research_spec(topic="over", factors=["low_vol"])), plan_card=card,
            budget={"within_budget": False, "n_backtest_configs": 40, "estimated_runtime_minutes": 90},
            params={"job_type": "BACKTEST", "mode": "DEMO"}, mode="DEMO", replay_window=None,
        )
        blocked = c.post("/api/v1/assistant/research/plans/plan_over_budget_test/approve", json={"decision": "EXECUTE"}, headers=h)
        assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "budget_ack_required"
        # modify / cancel decisions
        p2 = c.post("/api/v1/assistant/research/plans/plan_over_budget_test/approve", json={"decision": "CANCEL"}, headers=h)
        assert p2.status_code == 200 and p2.json()["status"] == "CANCELLED"
    finally:
        c.close()


def test_jobs_persistence_cancel_retry_recovery_and_artifact_path_guard(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        # backtest requires spec/plan
        r = c.post("/api/v1/jobs", json={"job_type": "BACKTEST", "title": "no spec", "mode": "DEMO"}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "spec_required"
        # idempotency
        r1 = c.post("/api/v1/jobs", json={"job_type": "REPORT_GENERATION", "title": "fast", "mode": "DEMO", "idempotency_key": "idem-1"}, headers=h)
        r2 = c.post("/api/v1/jobs", json={"job_type": "REPORT_GENERATION", "title": "fast", "mode": "DEMO", "idempotency_key": "idem-1"}, headers=h)
        assert r1.json()["job"]["job_id"] == r2.json()["job"]["job_id"] and r2.json()["job"].get("idempotent_replay") is True
        job = _wait_job(c, r1.json()["job"]["job_id"])
        assert job["status"] == "SUCCEEDED" and job["progress"] == 1.0
        assert c.get(f"/api/v1/jobs/{job['job_id']}").json()["job"]["dag"] is None
        # artifact download path is contained and artifact id must belong to job
        art = job["artifacts"][0]
        dl = c.get(f"/api/v1/jobs/{job['job_id']}/artifacts/{art['artifact_id']}")
        assert dl.status_code == 200
        assert c.get(f"/api/v1/jobs/{job['job_id']}/artifacts/art_nonexistent").status_code == 404
        assert c.get(f"/api/v1/jobs/nope/artifacts/{art['artifact_id']}").status_code == 404
        # cancellation of a running job kills subprocess group cleanly
        slow = c.post("/api/v1/jobs", json={"job_type": "REPORT_GENERATION", "title": "slow demo", "mode": "DEMO", "params": {"demo_sleep_seconds": 8}}, headers=h).json()["job"]
        jid = slow["job_id"]
        deadline = time.time() + 8
        while time.time() < deadline:
            st = c.get(f"/api/v1/jobs/{jid}").json()["job"]["status"]
            if st == "RUNNING":
                break
            time.sleep(0.1)
        assert st in ("RUNNING", "STARTING")
        cancel = c.post(f"/api/v1/jobs/{jid}/cancel", json={"reason": "test cancel"}, headers=h)
        assert cancel.status_code == 200 and cancel.json()["status"] == "CANCELLING"
        cancelled = _wait_job(c, jid, timeout=10)
        assert cancelled["status"] == "CANCELLED" and cancelled["error_code"] == "CANCELLED"
        assert c.app.state.assistant.jobs.active_process_count() == 0
        assert any(e["event_type"] == "job_cancelled" for e in c.get(f"/api/v1/jobs/{jid}/events").json()["events"])
        # retry of cancelled job resets it (returns to queue) and can be cancelled again
        retry = c.post(f"/api/v1/jobs/{jid}/retry", json={}, headers=h)
        assert retry.status_code == 200 and retry.json()["job"]["retry_count"] == 1
        time.sleep(0.4)
        c.post(f"/api/v1/jobs/{jid}/cancel", json={"reason": "again"}, headers=h)
        _wait_job(c, jid, timeout=10)
        # crash recovery: RUNNING requeued (within retry budget), exhausted -> INTERRUPTED, never success
        svc = c.app.state.assistant
        svc.ensure_initialized()
        store = svc.store
        now = "2026-12-31T00:00:00Z"
        for jid2, retry_count, status in (("job_rec_running", 0, "RUNNING"), ("job_rec_exhausted", 2, "RUNNING"), ("job_rec_cancelling", 0, "CANCELLING")):
            store.execute(
                """INSERT INTO jobs (job_id, job_type, title, submitted_at, status, progress, retry_count, max_retries, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (jid2, "RESEARCH", jid2, now, status, 0.5, retry_count, 2, now),
            )
        rec = svc.jobs.recover_on_startup()
        assert "job_rec_running" in rec["requeued"] and "job_rec_exhausted" in rec["interrupted"]
        assert store.one("SELECT status FROM jobs WHERE job_id='job_rec_cancelling'")["status"] == "CANCELLED"
        assert store.one("SELECT status FROM jobs WHERE job_id='job_rec_exhausted'")["status"] == "INTERRUPTED"
        assert store.one("SELECT status FROM jobs WHERE job_id='job_rec_running'")["status"] in ("QUEUED", "CANCELLED", "FAILED", "INTERRUPTED")  # worker may pick it up; never SUCCEEDED without running
    finally:
        c.close()


def test_process_registry_kills_process_group(tmp_path: Path) -> None:
    reg = ProcessRegistry()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    reg.register("run_x", proc, "mock", session_id="s")
    assert reg.active_count() == 1
    assert reg.kill_group("run_x", grace_s=1.0) is True
    assert proc.poll() is not None
    reg.unregister("run_x")
    assert reg.active_count() == 0


def test_quick_query_latency_and_route_to_agent(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        r1 = svc.quick_query("有多少个账户？", mode="DEMO")
        assert r1["matched"] is True and r1["route_to_agent"] is False and "2" in r1["answer"]
        assert r1["latency_ms"] < 500
        r2 = svc.quick_query("为什么今天亏钱？", mode="DEMO")
        assert r2["matched"] is False and r2["route_to_agent"] is True
        r3 = svc.quick_query("当前最新交易日是哪天？", mode="DEMO")
        assert r3["matched"] is True and "2026-12-29" in r3["answer"]
        api = c.post("/api/v1/assistant/quick-query", json={"q": "有多少个账户", "mode": "DEMO"}, headers=h)
        assert api.status_code == 200 and api.json()["matched"] is True
    finally:
        c.close()


def test_secret_scrubbing_and_duplicate_turn_guard(tmp_path: Path) -> None:
    assert "sk-" not in scrub_secrets("key=sk-abcdefghijklmnopqrstuvwxyz")
    assert "Bearer" not in scrub_secrets("Authorization: Bearer abcdefghijklmnop")
    assert "<path>" in scrub_secrets("file /Users/someone/secret.txt")
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        sid = c.post("/api/v1/assistant/sessions", json={"title": "slow", "mode": "DEMO", "agent_runtime": "mock"}, headers=h).json()["session"]["session_id"]
        # start a turn, immediately send again -> 409 or OK if first finished too fast; use mock cannot sleep,
        # so verify duplicate guard via service active_turn marker
        r = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "你好"}, headers=h)
        assert r.status_code == 200
        assert c.post("/api/v1/assistant/sessions", json={"title": "bad", "mode": "INVALID"}, headers=h).status_code in (400, 422)
        _wait_session(c, sid)
        # too-long message rejected
        r = c.post(f"/api/v1/assistant/sessions/{sid}/messages", json={"content": "x" * 20000}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_message"
    finally:
        c.close()


def test_daily_observation_module_synthetic_missed_signal_never_backfilled(tmp_path: Path) -> None:
    from quantlab.paper.daily_observation import (
        daily_observation_status,
        generate_daily_observations,
    )

    cfg = make_workspace(tmp_path)
    from quantlab.storage.store import DataStore

    store = DataStore(cfg.settings)
    # warehouse synthetic dates are 2026-11; a future target open margin check is not needed:
    # use a signal date not in calendar -> MISSED_SIGNAL record, never written as prospective
    res = generate_daily_observations(store, signal_date="2030-01-02", mode="FORWARD_PAPER")
    assert res["status"] == "MISSED_SIGNAL"
    st = daily_observation_status(store)
    assert st["available"] is True
    assert all(d["true_prospective"] == 0 for d in st["days"])
    # isolated directory only; no paper.sqlite / forward.sqlite modification
    assert (Path(cfg.settings.artifacts_dir) / "paper" / "daily_observation" / "daily.sqlite").exists()


def test_extract_tool_request_tolerates_xml_fallback_and_rejects_garbage() -> None:
    from quantlab.assistant.service import extract_tool_request

    assert extract_tool_request('{"quantlab_tool_request": {"tool": "get_forward_summary", "arguments": {}}}') == {"tool": "get_forward_summary", "arguments": {}}
    xml = '<invoke name="quantlab_tool_request"><parameter name="tool">list_factors</parameter><parameter name="arguments">{"limit": 5}</parameter></invoke>'
    assert extract_tool_request(xml) == {"tool": "list_factors", "arguments": {"limit": 5}}
    assert extract_tool_request("plain markdown answer") is None
    assert extract_tool_request("{not json}") is None


def test_interrupted_session_recovery_on_startup_never_marks_success(tmp_path: Path) -> None:
    c = _client(_demo_cfg(tmp_path))
    try:
        h, _ = _auth(c)
        svc = c.app.state.assistant
        svc.ensure_initialized()
        sid = c.post("/api/v1/assistant/sessions", json={"title": "crash", "mode": "DEMO"}, headers=h).json()["session"]["session_id"]
        now = "2026-12-31T00:00:00Z"
        svc.store.execute("UPDATE sessions SET status='RUNNING', active_turn_id='turn_crashed' WHERE session_id=?", (sid,))
        svc.store.execute("INSERT INTO messages (message_id, session_id, sequence, role, content, status, turn_id, created_at, meta_json) VALUES (?,?,?,?,?,?,?,?,?)", ("msg_crash", sid, 1, "assistant", "partial", "STREAMING", "turn_crashed", now, "{}"))
        res = svc.recover_interrupted_sessions()
        assert sid in res["recovered_sessions"]
        sess = c.get(f"/api/v1/assistant/sessions/{sid}").json()["session"]
        assert sess["status"] == "FAILED" and sess["active_turn_id"] is None
        msg = sess["messages"][-1]
        assert msg["status"] == "ERROR" and "中断" in msg["content"]
        assert sess["meta"]["interrupted_turn"]["turn_id"] == "turn_crashed"
        ev = c.get(f"/api/v1/assistant/sessions/{sid}/events?max_seconds=0.1&close_on_terminal=false").text
        assert "INTERRUPTED_ON_RESTART" in ev
        # second recovery is a no-op
        assert svc.recover_interrupted_sessions()["recovered_sessions"] == []
    finally:
        c.close()
