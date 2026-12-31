"""Authenticated local execution APIs (Phase 8.3): AI Assistant, Jobs, Notifications.

Separate permission layer from the existing read-only GET APIs:
* local session cookie/token (issued at /auth/bootstrap) + CSRF header on writes;
* Host/Origin checks; request size limit enforced in app middleware;
* no arbitrary SQL/shell/path endpoints; artifacts served only by job/artifact id.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from quantlab.assistant.events import format_sse, list_events, serialize_event
from quantlab.assistant.research_spec import parse_spec_input, validate_research_job_spec
from quantlab.assistant.security import SESSION_COOKIE, LocalSession
from quantlab.assistant.service import AssistantService
from quantlab.web.config import query_time_payload
from quantlab.web.dependencies import resolve_mode

router = APIRouter(tags=["assistant"], include_in_schema=False)
SAFE = {"GET", "HEAD", "OPTIONS"}


def _svc(request: Request) -> AssistantService:
    svc = getattr(request.app.state, "assistant", None)
    if svc is None:
        raise HTTPException(status_code=503, detail={"code": "assistant_unavailable", "message": "assistant service not initialized"})
    svc.start()
    return svc


def _err(status: int, code: str, message: str, detail: Any = None) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, "detail": detail})


def _token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization")
    if auth and auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    return request.cookies.get(SESSION_COOKIE)


def get_session(request: Request) -> LocalSession:
    svc = _svc(request)
    sec = svc.security
    host = request.headers.get("host")
    if not sec.check_host(host):
        raise _err(403, "host_not_allowed", "Host header is not in the local allow-list")
    origin = request.headers.get("origin")
    if origin is not None and not sec.check_origin(origin, host):
        raise _err(403, "origin_not_allowed", "cross-origin request blocked (strict same-origin local policy)")
    sess = sec.verify_token(_token_from_request(request))
    if sess is None:
        raise _err(401, "auth_required", "local session required; call GET /api/v1/auth/bootstrap first")
    if request.method.upper() not in SAFE:
        csrf = request.headers.get("x-quantlab-csrf")
        if not csrf or csrf != sess.csrf_token:
            raise _err(403, "csrf_invalid", "missing or invalid X-QuantLab-CSRF header")
    return sess


def _base(svc: AssistantService, mode: str) -> dict[str, Any]:
    w = svc.wctx(mode if mode in ("FORWARD_PAPER", "HISTORICAL_REPLAY", "DEMO") else "FORWARD_PAPER", None)
    return {
        "data_mode": w.mode,
        "data_version": w.data_version(),
        "as_of": w.latest_complete_trading_day(),
        "read_only": False,
        "permission_layer": "local_authenticated_execution",
        "synthetic_demo": w.mode == "DEMO",
        **query_time_payload(),
    }


def _mode_for(request: Request, explicit: str | None = None) -> str:
    if explicit:
        return str(explicit).upper()
    try:
        mode, _ = resolve_mode(request)
        return mode
    except Exception:  # noqa: BLE001
        return request.app.state.web_config.default_mode


@router.get("/auth/bootstrap")
def auth_bootstrap(request: Request, response: Response) -> dict[str, Any]:
    svc = _svc(request)
    sec = svc.security
    host = request.headers.get("host")
    if not sec.check_host(host):
        raise _err(403, "host_not_allowed", "Host header is not in the local allow-list")
    origin = request.headers.get("origin")
    if origin is not None and not sec.check_origin(origin, host):
        raise _err(403, "origin_not_allowed", "cross-origin request blocked")
    sess, token = sec.issue_session()
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", secure=False, path="/", max_age=max(60, sess.expires_at - sess.issued_at))
    mode = _mode_for(request)
    out = {
        "ok": True,
        "session_id": sess.session_id,
        "csrf_token": sess.csrf_token,
        "session_token": token,
        "expires_at": sess.expires_at,
        "agents": svc.agents()["runtimes"],
        "default_mode": mode,
        "tools_count": len(svc.tools.specs),
        "auth": {"cookie": SESSION_COOKIE, "csrf_header": "X-QuantLab-CSRF", "local_only": True},
        **_base(svc, mode),
    }
    return out


# ------------------------------------------------------------------ agents/tools
@router.get("/assistant/agents")
def assistant_agents(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    mode = _mode_for(request)
    return {"ok": True, "data": svc.agents(), **_base(svc, mode)}


@router.get("/assistant/tools")
def assistant_tools(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    mode = _mode_for(request)
    return {"ok": True, "tools": svc.tools.list(), "count": len(svc.tools.specs), **_base(svc, mode)}


@router.get("/assistant/quick-query")
def assistant_quick_query(request: Request, q: str = Query(..., max_length=200), mode: str | None = Query(None), _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    m = _mode_for(request, mode)
    res = svc.quick_query(q, mode=m)
    return {"ok": True, **res, **_base(svc, m)}


@router.post("/assistant/quick-query")
async def assistant_quick_query_post(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    q = str(body.get("q") or "")[:200]
    m = _mode_for(request, body.get("mode"))
    res = svc.quick_query(q, mode=m)
    return {"ok": True, **res, **_base(svc, m)}


@router.get("/assistant/metrics")
def assistant_metrics(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    mode = _mode_for(request)
    return {"ok": True, "metrics": svc.performance_metrics(), **_base(svc, mode)}


# -------------------------------------------------------------------- context
@router.post("/assistant/context")
async def assistant_context(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    mode = _mode_for(request, body.get("mode"))
    rw = body.get("replay_window") or "60d"
    if rw not in ("60d", "250d"):
        raise _err(400, "invalid_replay_window", "replay_window must be 60d or 250d")
    try:
        ctx = svc.build_context(mode=mode, replay_window=rw, context_type=str(body.get("context_type") or ""), entity_id=str(body["entity_id"]) if body.get("entity_id") is not None else None, filters=body.get("filters") if isinstance(body.get("filters"), dict) else None)
    except ValueError as exc:
        raise _err(400, "invalid_context", str(exc)) from exc
    return {"ok": True, "context": ctx, **_base(svc, mode)}


# ------------------------------------------------------------------- sessions
@router.get("/assistant/sessions")
def assistant_sessions_list(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    return {"ok": True, "sessions": svc.list_sessions(), **_base(svc, _mode_for(request))}


@router.post("/assistant/sessions")
async def assistant_sessions_create(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    mode = str(body.get("mode") or _mode_for(request)).upper()
    try:
        sess = svc.create_session(title=body.get("title"), agent_runtime=body.get("agent_runtime"), mode=mode, context=body.get("context") if isinstance(body.get("context"), dict) else None)
    except ValueError as exc:
        raise _err(400, "invalid_session", str(exc)) from exc
    return {"ok": True, "session": sess, **_base(svc, mode)}


@router.get("/assistant/sessions/{session_id}")
def assistant_session_get(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    sess = svc.get_session(session_id, include_messages=True)
    if sess is None:
        raise _err(404, "session_not_found", f"session {session_id} not found")
    return {"ok": True, "session": sess, **_base(svc, sess["mode"])}


@router.patch("/assistant/sessions/{session_id}")
async def assistant_session_patch(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    patch: dict[str, Any] = {}
    for k in ("title", "agent_runtime", "context"):
        if k in body:
            patch[k] = body[k]
    if "agent_runtime" in patch and patch["agent_runtime"] is not None:
        try:
            svc.runtimes.get(str(patch["agent_runtime"]))
        except KeyError as exc:
            raise _err(400, "unknown_runtime", str(exc)) from exc
    try:
        sess = svc.update_session(session_id, patch)
    except ValueError as exc:
        raise _err(400, "invalid_session_update", str(exc)) from exc
    if sess is None:
        raise _err(404, "session_not_found", f"session {session_id} not found")
    return {"ok": True, "session": sess, **_base(svc, sess["mode"])}


@router.delete("/assistant/sessions/{session_id}")
def assistant_session_delete(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    res = svc.delete_session(session_id)
    if not res.get("ok"):
        raise _err(404, "session_not_found", res.get("error") or "session not found")
    return {"ok": True, **res, **_base(svc, _mode_for(request))}


@router.post("/assistant/sessions/{session_id}/messages")
async def assistant_session_send(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    try:
        res = svc.start_turn(
            session_id, str(body.get("content") or ""),
            context=body.get("context") if isinstance(body.get("context"), dict) else None,
            agent_runtime=body.get("agent_runtime"), model=body.get("model"),
            idempotency_key=body.get("idempotency_key"),
        )
    except LookupError as exc:
        raise _err(404, "session_not_found", str(exc)) from exc
    except KeyError as exc:
        raise _err(400, "unknown_runtime", str(exc)) from exc
    except RuntimeError as exc:
        raise _err(429, "too_many_agents", str(exc)) from exc
    except ValueError as exc:
        msg = str(exc)
        code = "turn_in_progress" if "already running" in msg else "invalid_message"
        raise _err(409 if code == "turn_in_progress" else 400, code, msg) from exc
    sess = svc.get_session(session_id)
    return {"ok": True, **res, "session": sess, **_base(svc, (sess or {}).get("mode") or _mode_for(request))}


@router.get("/assistant/sessions/{session_id}/messages")
def assistant_session_messages(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    sess = svc.get_session(session_id)
    if sess is None:
        raise _err(404, "session_not_found", f"session {session_id} not found")
    return {"ok": True, "messages": svc.list_messages(session_id), "session": sess, **_base(svc, sess["mode"])}


@router.post("/assistant/sessions/{session_id}/stop")
def assistant_session_stop(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    res = svc.stop_turn(session_id)
    sess = svc.get_session(session_id)
    if sess is None:
        raise _err(404, "session_not_found", f"session {session_id} not found")
    return {"ok": bool(res.get("ok")), "result": res, "session": sess, **_base(svc, sess["mode"])}


@router.post("/assistant/sessions/{session_id}/regenerate")
async def assistant_session_regenerate(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    try:
        res = svc.start_turn(session_id, "(regenerate)", regenerate=True, agent_runtime=body.get("agent_runtime"), model=body.get("model"))
    except LookupError as exc:
        raise _err(404, "session_not_found", str(exc)) from exc
    except RuntimeError as exc:
        raise _err(429, "too_many_agents", str(exc)) from exc
    except ValueError as exc:
        raise _err(400, "invalid_regenerate", str(exc)) from exc
    sess = svc.get_session(session_id)
    return {"ok": True, **res, "session": sess, **_base(svc, (sess or {}).get("mode") or _mode_for(request))}


@router.get("/assistant/sessions/{session_id}/tool-calls")
def assistant_session_tool_calls(request: Request, session_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    sess = svc.get_session(session_id)
    if sess is None:
        raise _err(404, "session_not_found", f"session {session_id} not found")
    return {"ok": True, "tool_calls": svc.tool_calls(session_id=session_id, limit=200), **_base(svc, sess["mode"])}


@router.get("/assistant/sessions/{session_id}/events")
async def assistant_session_events(
    request: Request,
    session_id: str,
    last_event_id: int | None = Query(None),
    max_seconds: float = Query(60.0, ge=0.1, le=300.0),
    close_on_terminal: bool = Query(True),
    _: LocalSession = Depends(get_session),
) -> StreamingResponse:
    svc = _svc(request)
    if svc.get_session(session_id) is None:
        raise _err(404, "session_not_found", f"session {session_id} not found")
    header_last = request.headers.get("last-event-id")
    try:
        after = int(header_last) if header_last else int(last_event_id or 0)
    except Exception:  # noqa: BLE001
        after = 0

    async def gen():
        nonlocal after
        started = time.time()
        last_hb = time.time()
        yield ": connected\n\n"
        while True:
            events = list_events(svc.store, session_id=session_id, after_sequence=after, limit=500)
            for e in events:
                after = int(e["sequence"])
                yield format_sse(serialize_event(e))
            if close_on_terminal:
                sess = svc.get_session(session_id)
                active = session_id in svc._active_turns and not svc._active_turns[session_id]["done"].is_set()
                if not active and sess is not None and sess["status"] not in ("INITIALIZING", "RUNNING", "WAITING_FOR_TOOL", "CANCELLING"):
                    # flush one more time then end
                    more = list_events(svc.store, session_id=session_id, after_sequence=after, limit=200)
                    for e in more:
                        after = int(e["sequence"])
                        yield format_sse(serialize_event(e))
                    break
            if time.time() - started >= max_seconds:
                break
            if time.time() - last_hb >= 10.0:
                last_hb = time.time()
                yield ": heartbeat\n\n"
            await asyncio.sleep(0.15)
        yield "event: stream_end\ndata: {\"ok\": true}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


# ---------------------------------------------------------------- research plans
@router.get("/assistant/research/plans")
def assistant_plans_list(request: Request, session_id: str | None = None, status: str | None = None, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    return {"ok": True, "plans": svc.list_plans(session_id=session_id, status=status), **_base(svc, _mode_for(request))}


@router.get("/assistant/research/plans/{plan_id}")
def assistant_plan_get(request: Request, plan_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    plan = svc.get_plan(plan_id)
    if plan is None:
        raise _err(404, "plan_not_found", f"plan {plan_id} not found")
    return {"ok": True, "plan_record": plan, **_base(svc, _mode_for(request))}


@router.post("/assistant/research/plans/{plan_id}/approve")
async def assistant_plan_approve(request: Request, plan_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    decision = str(body.get("decision") or "EXECUTE")
    try:
        res = svc.decide_plan(plan_id, decision, budget_acknowledged=bool(body.get("budget_acknowledged")), modifications=body.get("modifications") if isinstance(body.get("modifications"), dict) else None)
    except LookupError as exc:
        raise _err(404, "plan_not_found", str(exc)) from exc
    except ValueError as exc:
        msg = str(exc)
        if "budget_cap" in msg or "hard cap" in msg:
            raise _err(400, "budget_cap_exceeded", msg) from exc
        code = "budget_ack_required" if "budget_exceeded" in msg or "budget_ack" in msg else "invalid_plan_decision"
        raise _err(409 if code == "budget_ack_required" else 400, code, msg) from exc
    return {"ok": True, **res, **_base(svc, _mode_for(request))}


# ------------------------------------------------------------------------ jobs
@router.get("/jobs")
def jobs_list(request: Request, status: str | None = None, job_type: str | None = None, q: str | None = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    res = svc.jobs.list_jobs(status=status, job_type=job_type, q=q, limit=limit, offset=offset)
    return {"ok": True, **res, **_base(svc, _mode_for(request))}


@router.post("/jobs")
async def jobs_submit(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request)
    jt = str(body.get("job_type") or "").upper()
    if jt not in ("AI_ANALYSIS", "FACTOR_ANALYSIS", "BACKTEST", "RESEARCH", "PAPER_REPLICATION", "AUTONOMOUS_RESEARCH", "REPORT_GENERATION"):
        raise _err(400, "invalid_job_type", "invalid or missing job_type")
    mode = str(body.get("mode") or _mode_for(request)).upper()
    if mode not in ("FORWARD_PAPER", "HISTORICAL_REPLAY", "DEMO"):
        raise _err(400, "invalid_mode", "invalid mode")
    params = dict(body.get("params") if isinstance(body.get("params"), dict) else {})
    if len(json.dumps(params, default=str)) > 120_000:
        raise _err(413, "params_too_large", "job params too large")
    # Plan execution is ONLY allowed through the explicit approval endpoint; never via direct POST /jobs.
    if params.get("plan_id"):
        raise _err(409, "plan_approval_required", "plan_id execution requires POST /api/v1/assistant/research/plans/{plan_id}/approve with explicit user approval")
    for internal_key in ("_approved_plan", "_plan_approval", "_approved_by"):
        params.pop(internal_key, None)
    budget_ack = bool(body.get("budget_acknowledged")) or bool(params.get("budget_acknowledged"))
    # Never allow a client max_runtime_s above the server-side 3600s cap.
    if params.get("max_runtime_s") is not None:
        try:
            mrt = float(params["max_runtime_s"])
        except (TypeError, ValueError) as exc:
            raise _err(400, "invalid_runtime", "max_runtime_s must be numeric") from exc
        if mrt <= 0 or mrt > 3600:
            raise _err(400, "runtime_cap_exceeded", "max_runtime_s must be within (0, 3600] seconds")
        params["max_runtime_s"] = mrt
    plan_payload: dict[str, Any] | None = None
    if jt in ("BACKTEST", "RESEARCH"):
        spec_yaml = params.get("spec_yaml")
        if not isinstance(spec_yaml, str) or not spec_yaml.strip():
            raise _err(400, "spec_required", "BACKTEST/RESEARCH jobs require a validated spec_yaml (or use the research plan approval endpoint)")
        if len(spec_yaml) > 120_000:
            raise _err(413, "spec_too_large", "spec_yaml too large")
        try:
            raw = parse_spec_input(spec_yaml)
        except Exception as exc:  # noqa: BLE001
            raise _err(400, "invalid_spec", f"invalid spec_yaml: {type(exc).__name__}: {exc}") from exc
        validation = validate_research_job_spec(raw, max_runtime_s=params.get("max_runtime_s"), budget_acknowledged=budget_ack)
        if not validation.get("valid"):
            raise _err(400, "invalid_spec", "Research Spec V2 validation failed", detail={"errors": validation.get("errors")})
        if validation.get("hard_errors"):
            raise _err(400, "budget_cap_exceeded", "spec exceeds server-side hard budget caps", detail={"errors": validation.get("hard_errors"), "hard_caps": validation.get("estimate", {}).get("hard_caps")})
        if validation.get("budget_ack_required"):
            raise _err(409, "budget_ack_required", "estimated resource use exceeds default budget (30 configs / 60 min / 20 GB); pass budget_acknowledged=true after explicit user approval", detail={"estimate": validation.get("estimate")})
        params["budget_acknowledged"] = bool(budget_ack)
        params["budget_estimate"] = validation.get("estimate")
        plan_payload = {
            "validation": {"valid": True, "plan_hash": validation.get("plan_hash"), "n_configs": validation.get("n_configs"), "errors": []},
            "estimate": validation.get("estimate"),
            "budget_acknowledged": bool(budget_ack),
            "hard_caps": validation.get("estimate", {}).get("hard_caps"),
            "source": "direct_spec_yaml",
        }
    w = svc.wctx(mode, None)
    try:
        job = svc.jobs.submit_job(
            jt, str(body.get("title") or jt)[:160], params=params, plan=plan_payload, session_id=body.get("session_id"),
            agent_runtime=body.get("agent_runtime"), research_id=body.get("research_id"),
            idempotency_key=str(body["idempotency_key"])[:120] if body.get("idempotency_key") else None,
            data_version=w.data_version(), mode=mode, replay_window=body.get("replay_window") if body.get("replay_window") in ("60d", "250d") else None,
        )
    except PermissionError as exc:
        raise _err(409, "plan_approval_required", str(exc)) from exc
    except ValueError as exc:
        msg = str(exc)
        if "budget_ack" in msg:
            raise _err(409, "budget_ack_required", msg) from exc
        if "budget_cap" in msg or "hard cap" in msg or "runtime cap" in msg:
            raise _err(400, "budget_cap_exceeded", msg) from exc
        raise _err(400, "invalid_job", msg) from exc
    return {"ok": True, "job": job, **_base(svc, mode)}


@router.get("/jobs/{job_id}")
def jobs_detail(request: Request, job_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    detail = svc.jobs.job_detail(job_id)
    if detail is None:
        raise _err(404, "job_not_found", f"job {job_id} not found")
    return {"ok": True, "job": detail, **_base(svc, _mode_for(request))}


@router.post("/jobs/{job_id}/cancel")
async def jobs_cancel(request: Request, job_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    body = await _json_body(request, allow_empty=True)
    res = svc.jobs.cancel_job(job_id, reason=body.get("reason"))
    if not res.get("ok"):
        status = 404 if "not found" in str(res.get("error")) else 409
        raise _err(status, "job_cancel_failed", str(res.get("error")))
    return {"ok": True, **res, **_base(svc, _mode_for(request))}


@router.post("/jobs/{job_id}/retry")
def jobs_retry(request: Request, job_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    res = svc.jobs.retry_job(job_id)
    if not res.get("ok"):
        status = 404 if "not found" in str(res.get("error")) else 409
        raise _err(status, "job_retry_failed", str(res.get("error")))
    return {"ok": True, **res, **_base(svc, _mode_for(request))}


@router.get("/jobs/{job_id}/logs")
def jobs_logs(request: Request, job_id: str, limit: int = Query(200, ge=1, le=1000), _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    if svc.jobs.get_job(job_id) is None:
        raise _err(404, "job_not_found", f"job {job_id} not found")
    return {"ok": True, "logs": svc.jobs.logs(job_id, limit=limit), **_base(svc, _mode_for(request))}


@router.get("/jobs/{job_id}/events")
def jobs_events(request: Request, job_id: str, after_sequence: int = Query(0, ge=0), _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    if svc.jobs.get_job(job_id) is None:
        raise _err(404, "job_not_found", f"job {job_id} not found")
    return {"ok": True, "events": list_events(svc.store, job_id=job_id, after_sequence=after_sequence, limit=500), **_base(svc, _mode_for(request))}


@router.get("/jobs/{job_id}/artifacts/{artifact_id}")
def jobs_artifact(request: Request, job_id: str, artifact_id: str, _: LocalSession = Depends(get_session)) -> FileResponse:
    svc = _svc(request)
    if svc.jobs.get_job(job_id) is None:
        raise _err(404, "job_not_found", f"job {job_id} not found")
    row = svc.store.one("SELECT * FROM job_artifacts WHERE job_id=? AND artifact_id=?", (job_id, artifact_id))
    if not row:
        raise _err(404, "artifact_not_found", "artifact not found")
    jobs_dir = (svc.runtime_dir / "jobs").resolve()
    path = Path(row["path"]).resolve()
    try:
        path.relative_to(jobs_dir / job_id)
    except ValueError as exc:
        raise _err(403, "path_outside_job_dir", "artifact path outside job directory") from exc
    if not path.exists() or not path.is_file():
        raise _err(404, "artifact_missing", "artifact file missing")
    suffix = path.suffix.lower()
    if suffix == ".md":
        content = path.read_text(encoding="utf-8", errors="replace")[:500_000]
        return Response(content=content, media_type="text/plain; charset=utf-8", headers={"Content-Disposition": f'inline; filename="{row["name"]}"'})
    media = {".json": "application/json", ".html": "text/html; charset=utf-8", ".yaml": "text/plain; charset=utf-8", ".yml": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8"}.get(suffix, "application/octet-stream")
    headers = {"Content-Disposition": f'attachment; filename="{row["name"]}"'}
    if suffix == ".html":
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
    return FileResponse(str(path), media_type=media, headers=headers)


# ----------------------------------------------------------------- notifications
@router.get("/notifications")
def notifications_list(request: Request, unread_only: bool = Query(False), limit: int = Query(50, ge=1, le=200), _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    res = svc.notifications(unread_only=unread_only, limit=limit)
    notices: list[dict[str, Any]] = []
    try:
        from quantlab.web.services import ops as ops_svc

        notices = ops_svc.system_notices(svc.wctx(_mode_for(request)))
    except Exception:  # noqa: BLE001
        notices = []
    return {"ok": True, **res, "system_notices": notices, **_base(svc, _mode_for(request))}


@router.post("/notifications/{notification_id}/read")
def notification_read(request: Request, notification_id: str, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    res = svc.mark_notification(notification_id)
    if res is None:
        raise _err(404, "notification_not_found", f"notification {notification_id} not found")
    return {"ok": True, "notification": res, **_base(svc, _mode_for(request))}


@router.post("/notifications/read-all")
def notifications_read_all(request: Request, _: LocalSession = Depends(get_session)) -> dict[str, Any]:
    svc = _svc(request)
    res = svc.mark_all_notifications()
    return {"ok": True, **res, **_base(svc, _mode_for(request))}


async def _json_body(request: Request, *, allow_empty: bool = False) -> dict[str, Any]:
    ctype = request.headers.get("content-type", "")
    # Enforce the body limit BEFORE/WHILE reading; never read an unbounded body into memory.
    max_bytes = 256 * 1024
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > max_bytes:
                raise _err(413, "request_too_large", "request body exceeds 256 KiB limit")
        except ValueError as exc:
            raise _err(400, "invalid_content_length", "invalid Content-Length") from exc
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise _err(413, "request_too_large", "request body exceeds 256 KiB limit")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        if allow_empty:
            return {}
        raise _err(400, "empty_body", "JSON body required")
    if "application/json" not in ctype.lower():
        raise _err(415, "unsupported_media_type", "Content-Type must be application/json")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise _err(400, "invalid_json", "invalid JSON body") from exc
    if not isinstance(obj, dict):
        raise _err(400, "invalid_json", "JSON body must be an object")
    return obj


__all__ = ["router"]
