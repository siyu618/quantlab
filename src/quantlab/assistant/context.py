"""Context Builder (Phase 8.3).

Frontend sends only ``context_type`` + ``entity_id`` + small filter snapshot.
The backend re-fetches *everything* from trusted read-only sources with the
request's DataMode; frontend numbers/DOM are never trusted.

Layers:
  Level 1 — page summary (compact, returned to UI + prompt)
  Level 2 — requested aggregates (built on demand by tools)
  Level 3 — local tool calls for details
  Level 4 — artifact / report references (IDs and safe routes only)

Mode isolation: FORWARD_PAPER / HISTORICAL_REPLAY / DEMO are strictly separate.
A context fetched under one mode carries that mode; the session records a
warning when the user switches page context across modes.
"""

from __future__ import annotations

import json
from typing import Any

from quantlab.assistant.security import scrub_secrets
from quantlab.web.cache import TTLCache
from quantlab.web.config import ModeContext
from quantlab.web.serializers.common import sanitize_text
from quantlab.web.services.context import WorkspaceContext

CONTEXT_TYPES = [
    "Overview", "Account", "Position", "Order", "Trade", "Forward", "Factor",
    "Research", "Experiment", "Paper", "Dataset", "Pipeline", "Error",
]

ALLOWED_TOOLS_BY_TYPE: dict[str, list[str]] = {
    "Overview": ["get_account_summary", "get_account_performance", "get_forward_summary", "get_system_health", "get_pipeline_status", "get_data_quality", "list_factors", "search_research"],
    "Account": ["get_account_summary", "get_account_positions", "get_account_performance", "get_account_daily_pnl", "get_account_attribution", "get_account_risk", "get_order_details", "get_rejected_orders", "compare_accounts"],
    "Position": ["get_account_positions", "get_account_summary", "get_account_risk", "get_order_details"],
    "Order": ["get_order_details", "get_rejected_orders", "compare_accounts", "get_account_summary"],
    "Trade": ["get_account_summary", "get_account_daily_pnl", "get_account_attribution", "get_order_details"],
    "Forward": ["get_forward_summary", "get_forward_observations", "get_forward_evaluations", "get_prediction_lineage", "get_forward_quality"],
    "Factor": ["describe_factor", "get_factor_metrics", "get_factor_correlation", "get_factor_lineage", "get_factor_research", "compare_factors", "list_factors"],
    "Research": ["get_research_details", "search_research", "search_memory", "find_related_research", "list_hypotheses", "get_research_gaps", "get_experiment_details", "compare_experiments"],
    "Experiment": ["get_experiment_details", "compare_experiments", "get_research_details", "get_factor_research"],
    "Paper": ["get_paper_summary", "get_paper_equations", "get_replication_status", "check_replication_feasibility", "search_papers"],
    "Dataset": ["get_data_coverage", "get_data_quality", "get_pipeline_status", "get_system_health"],
    "Pipeline": ["get_pipeline_status", "get_job_status", "get_system_health", "get_data_quality", "get_data_coverage", "get_backup_status"],
    "Error": ["get_system_health", "get_pipeline_status", "get_data_quality", "get_job_status"],
}


def _mk_context(
    *, wctx: WorkspaceContext, ctx_type: str, entity_id: str | None, display_name: str,
    route: str, as_of: str | None, summary: dict[str, Any], reference_ids: dict[str, Any] | None = None,
    filter_snapshot: dict[str, Any] | None = None, warnings: list[str] | None = None,
    level4: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "context_type": ctx_type,
        "entity_id": entity_id,
        "display_name": display_name,
        "route": route,
        "data_mode": wctx.mode,
        "replay_window": wctx.replay_window if wctx.mode == "HISTORICAL_REPLAY" else None,
        "as_of": as_of or wctx.latest_complete_trading_day(),
        "data_version": wctx.data_version(),
        "data_updated_at": wctx.warehouse_meta().get("data_updated_at"),
        "filter_snapshot": filter_snapshot or {},
        "summary": summary,
        "reference_ids": reference_ids or {},
        "allowed_tools": ALLOWED_TOOLS_BY_TYPE.get(ctx_type, []),
        "warnings": warnings or [],
        "level4_artifacts": level4 or [],
        "synthetic_demo": wctx.mode == "DEMO",
    }


def _safe_entity_id(value: Any, *, max_len: int = 80) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if len(s) > max_len or any(c in s for c in "/\\\x00") or ".." in s:
        raise ValueError("invalid entity id")
    return s


def build_context(
    mode_ctx: ModeContext,
    cache: TTLCache,
    context_type: str,
    entity_id: str | None = None,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a typed context from trusted read-only sources (never from frontend numbers)."""
    ctype = str(context_type or "").strip()
    matched = next((t for t in CONTEXT_TYPES if t.lower() == ctype.lower()), None)
    if matched is None:
        raise ValueError(f"unknown context_type {context_type!r}; expected one of {CONTEXT_TYPES}")
    ctype = matched
    eid = _safe_entity_id(entity_id)
    flt = {str(k)[:40]: (scrub_secrets(str(v))[:200] if v is not None else None) for k, v in (filters or {}).items() if k in ("date", "start", "end", "range", "account_id", "strategy_id", "status", "symbol", "tab", "q", "message")}
    wctx = WorkspaceContext(mode_ctx, cache)
    try:
        if ctype == "Overview":
            from quantlab.web.services import overview as svc

            data = svc.overview(wctx, range_=str(flt.get("range") or "3M"))
            k = data.get("kpis") or {}
            summary = {
                "headline": "总览 / Overview",
                "kpis": {key: k.get(key) for key in list(k.keys())[:12]},
                "n_accounts": len(data.get("ranking") or []),
                "top_findings": [sanitize_text(str(x.get("title") or x.get("label") or ""), max_len=120) for x in (data.get("research_findings") or [])[:3]],
                "data_issues": len(data.get("data_issues") or []),
                "risk_alerts": len(data.get("risk_alerts") or []),
            }
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=None, display_name="总览 Overview", route="/", as_of=wctx.latest_complete_trading_day(), summary=summary, filter_snapshot=flt)

        if ctype in ("Account", "Position", "Order", "Trade"):
            from quantlab.web.services import paper as svc

            if ctype == "Order" and eid:
                o = svc.get_order(wctx, eid)
                if o is None:
                    raise LookupError(f"order {eid} not found")
                order = o.get("order") or o.get("item") or o
                summary = {k: order.get(k) for k in ("order_id", "account_id", "symbol", "side", "status", "requested_quantity", "filled_quantity", "average_fill_price", "trading_date", "reject_reason")}
                return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"订单 {eid}", route=f"/paper?tab=orders&order_id={eid}", as_of=order.get("trading_date"), summary=summary, reference_ids={"order_id": eid, "account_id": order.get("account_id")}, filter_snapshot=flt)
            if ctype == "Trade" and eid:
                tr = svc.list_trades(wctx, q=eid, limit=5)
                items = tr.get("items") or []
                summary = {"query": eid, "n_matches": len(items), "sample": items[:2]}
                return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"成交 {eid}", route=f"/paper?tab=trades&q={eid}", as_of=None, summary=summary, reference_ids={"trade_id": eid}, filter_snapshot=flt)
            if eid and ctype in ("Account", "Position"):
                acc = svc.get_account(wctx, eid)
                if acc is None:
                    raise LookupError(f"account {eid} not found")
                a = acc.get("account") if isinstance(acc.get("account"), dict) else acc
                pos = svc.list_positions(wctx, account_id=eid, limit=5)
                summary = {
                    "account_id": a.get("account_id"), "strategy_id": a.get("strategy_id"), "account_type": a.get("account_type"),
                    "status": a.get("status"), "total_equity": a.get("total_equity_cny", a.get("total_equity")),
                    "available_cash": a.get("available_cash_cny", a.get("available_cash")),
                    "market_value": a.get("market_value_cny", a.get("market_value")),
                    "daily_pnl": a.get("daily_pnl_cny", a.get("daily_pnl")),
                    "cumulative_return": a.get("cumulative_return"), "n_positions": a.get("n_positions", pos.get("total")),
                    "latest_trading_date": a.get("latest_trading_date") or a.get("current_trading_date"),
                }
                return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"账户 {eid} ({a.get('strategy_id')})", route=f"/paper/accounts/{eid}", as_of=a.get("latest_trading_date") or wctx.latest_complete_trading_day(), summary=summary, reference_ids={"account_id": eid, "strategy_id": a.get("strategy_id")}, filter_snapshot=flt)
            data = svc.list_accounts(wctx, limit=20)
            items = data.get("items") or []
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name="纸面交易账户", route="/paper", as_of=wctx.latest_complete_trading_day(), summary={"n_accounts": len(items), "accounts": [{k: a.get(k) for k in ("account_id", "strategy_id", "account_type", "status", "total_equity_cny", "daily_pnl_cny")} for a in items[:10]]}, filter_snapshot=flt)

        if ctype == "Forward":
            from quantlab.web.services import forward as svc

            sm = svc.summary(wctx)
            metrics = sm.get("metrics") or {}
            summary = {"available": sm.get("available"), "metrics": {k: metrics.get(k) for k in list(metrics.keys())[:20]}, "n_observations": metrics.get("observations_total") or metrics.get("forward_predictions_total")}
            try:
                from quantlab.paper.daily_observation import daily_observation_status

                st = daily_observation_status(type("S", (), {"settings": wctx.settings})())
                summary["daily_observation"] = {k: st.get(k) for k in ("available", "schedule", "n_observations", "n_evaluations", "latest_signal_date")}
                if st.get("days"):
                    summary["daily_observation"]["latest_day"] = st["days"][0]
            except Exception:  # noqa: BLE001
                summary["daily_observation"] = {"available": False}
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name="前向观测", route="/forward", as_of=wctx.latest_complete_trading_day(), summary=summary, filter_snapshot=flt)

        if ctype == "Factor" and eid:
            from quantlab.web.services import factors as svc

            f = svc.get_factor(wctx, eid)
            if f is None:
                raise LookupError(f"factor {eid} not found")
            factor = f.get("factor") if isinstance(f.get("factor"), dict) else f
            summary = {k: factor.get(k) for k in ("factor_id", "name", "display_name", "category", "direction", "formula", "lifecycle", "data_availability", "rank_ic_mean", "rank_ic_ir", "hac_t")}
            summary = {k: v for k, v in summary.items() if v is not None}
            if not summary.get("factor_id"):
                summary["factor_id"] = eid
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"因子 {eid}", route=f"/alpha-library/factors/{eid}", as_of=wctx.latest_complete_trading_day(), summary=summary, reference_ids={"factor_id": eid}, filter_snapshot=flt)

        if ctype == "Research":
            from quantlab.web.services import research as svc

            if eid:
                st = svc.get_study(wctx, eid)
                if st is None:
                    raise LookupError(f"research study {eid} not found")
                study = st.get("study") if isinstance(st.get("study"), dict) else st
                summary = {k: study.get(k) for k in ("study_id", "title", "name", "status", "origin", "updated_at", "verdict", "summary", "n_experiments")}
                summary = {k: v for k, v in summary.items() if v is not None}
                summary.setdefault("study_id", eid)
                return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"研究 {eid}", route=f"/research?study_id={eid}", as_of=wctx.latest_complete_trading_day(), summary=summary, reference_ids={"study_id": eid}, filter_snapshot=flt)
            sm = svc.summary(wctx)
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=None, display_name="研究", route="/research", as_of=wctx.latest_complete_trading_day(), summary={k: sm.get(k) for k in list(sm.keys())[:12] if not isinstance(sm.get(k), (list, dict))}, filter_snapshot=flt)

        if ctype == "Experiment":
            from quantlab.web.services import experiments as svc

            if eid:
                ex = svc.get_experiment(wctx, eid)
                if ex is None:
                    raise LookupError(f"experiment {eid} not found")
                summary = {k: ex.get(k) for k in ("run_id", "strategy", "status", "data_version", "created_at", "metrics") if k in ex}
                return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"实验 {eid}", route=f"/experiments/{eid}", as_of=wctx.latest_complete_trading_day(), summary=summary, reference_ids={"run_id": eid}, filter_snapshot=flt)
            data = svc.list_experiments(wctx, limit=5)
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=None, display_name="实验", route="/experiments", as_of=wctx.latest_complete_trading_day(), summary={"n_experiments": data.get("total"), "recent": [x.get("run_id") for x in (data.get("items") or [])[:5]]}, filter_snapshot=flt)

        if ctype == "Paper":
            from quantlab.web.services import papers as svc

            if eid:
                p = svc.get_paper(wctx, eid)
                if p is None:
                    raise LookupError(f"paper {eid} not found")
                paper = p.get("paper") if isinstance(p.get("paper"), dict) else p
                summary = {k: paper.get(k) for k in ("paper_id", "title", "authors", "publication_year", "market", "replication_status", "extraction_status", "research_topics") if k in paper}
                summary.setdefault("paper_id", eid)
                return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"论文 {eid}", route=f"/papers/{eid}", as_of=wctx.latest_complete_trading_day(), summary=summary, reference_ids={"paper_id": eid}, filter_snapshot=flt)
            data = svc.list_papers(wctx, limit=10)
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=None, display_name="论文", route="/papers", as_of=wctx.latest_complete_trading_day(), summary={"n_papers": data.get("total"), "papers": [{"paper_id": x.get("paper_id"), "title": sanitize_text(x.get("title"), max_len=120)} for x in (data.get("items") or [])[:8]]}, filter_snapshot=flt)

        if ctype == "Dataset":
            from quantlab.web.services import data_center as svc

            if eid:
                d = svc.dataset_detail(wctx, eid)
                if d is None:
                    raise LookupError(f"dataset {eid} not found")
                summary = {k: d.get(k) for k in ("dataset", "name", "rows", "files", "min_date", "max_date", "updated_at", "status", "group") if k in d}
                summary.setdefault("dataset", eid)
                return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"数据集 {eid}", route=f"/data-center?dataset={eid}", as_of=wctx.latest_complete_trading_day(), summary=summary, reference_ids={"dataset": eid}, filter_snapshot=flt)
            ov = svc.overview(wctx)
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=None, display_name="数据中心", route="/data-center", as_of=wctx.latest_complete_trading_day(), summary={k: ov.get(k) for k in list(ov.keys())[:8] if not isinstance(ov.get(k), (list, dict))}, filter_snapshot=flt)

        if ctype == "Pipeline":
            from quantlab.web.services import operations as svc

            ov = svc.overview(wctx)
            latest = (ov.get("daily_runs") or {}).get("latest") or {}
            summary = {"health": ov.get("health"), "latest_run": {k: latest.get(k) for k in ("run_id", "trading_date", "status", "started_at", "finished_at") if k in latest}, "scheduler_installed": (ov.get("scheduler") or {}).get("installed")}
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name="每日流水线", route="/operations", as_of=wctx.latest_complete_trading_day(), summary=summary, filter_snapshot=flt)

        if ctype == "Error":
            summary = {"message": scrub_secrets(str(flt.get("message") or ""))[:500], "note": "error context from UI; backend re-checks health/pipeline via tools"}
            return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=None, display_name="错误上下文", route="/health", as_of=wctx.latest_complete_trading_day(), summary=summary, filter_snapshot=flt, warnings=["error context is user-interface supplied; backend does not trust frontend numbers"])

        # Fallback: generic context for types without entity
        return _mk_context(wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"{ctype} {eid or ''}".strip(), route="/", as_of=wctx.latest_complete_trading_day(), summary={"context_type": ctype, "entity_id": eid}, filter_snapshot=flt)
    except Exception as exc:  # noqa: BLE001
        return _mk_context(
            wctx=wctx, ctx_type=ctype, entity_id=eid, display_name=f"{ctype} {eid or ''}".strip(), route="/",
            as_of=wctx.latest_complete_trading_day(),
            summary={"error": scrub_secrets(f"{type(exc).__name__}: {exc}")[:300]},
            reference_ids={"entity_id": eid} if eid else {},
            filter_snapshot=flt,
            warnings=[f"context load issue: {type(exc).__name__}"],
        )


def context_brief(context: dict[str, Any] | None, *, max_chars: int = 2000) -> str:
    """Compact sanitized context block for the model prompt (never raw DB dumps)."""
    if not context:
        return "No page context attached."
    keep = {
        k: context.get(k)
        for k in ("context_type", "entity_id", "display_name", "route", "data_mode", "as_of", "data_version", "filter_snapshot", "summary", "allowed_tools", "warnings", "synthetic_demo")
    }
    text = json.dumps(keep, ensure_ascii=False, sort_keys=True, default=str)
    text = scrub_secrets(text)
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return text


__all__ = ["CONTEXT_TYPES", "ALLOWED_TOOLS_BY_TYPE", "build_context", "context_brief"]
