"""Operations Center service (Phase 8.3.2): runtime identity, daily operations,
data integrity, two-track forward summary and run manifests.

Strictly read-only.  Reuses existing services (operations, benchmark,
reconciliation, forward, readiness, backup) — no duplicated benchmark or job
logic.  Local absolute paths are never returned here.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

from quantlab.operations.forward_summary import (
    TRACK_DAILY_V3,
    TRACK_LEGACY,
)
from quantlab.operations.forward_summary import forward_summary as build_forward_summary
from quantlab.web.config import clean_number
from quantlab.web.serializers.common import envelope

SOURCE = "runtime identity (process start snapshot) + paper ledger + forward ledger + daily observation ledger + warehouse meta (read-only)"


def _artifacts_ctx(ctx: Any) -> Any:
    return SimpleNamespace(settings=ctx.settings)


def runtime_identity(ctx: Any) -> dict[str, Any]:
    """Actual loaded service version vs source HEAD vs frontend build, with consistency state."""
    from quantlab.operations.runtime_identity import (
        compute_runtime_identity,
        sanitize_runtime_identity,
    )

    frontend_dir = None
    try:
        frontend_dir = ctx.mode_ctx.config.frontend_dir
    except Exception:  # noqa: BLE001
        frontend_dir = None
    ident = compute_runtime_identity(_artifacts_ctx(ctx), frontend_dir=frontend_dir)
    public = sanitize_runtime_identity(ident)
    # ensure no local path leaks in local UI payload either
    lp = public.get("loaded_process") or {}
    for k in ("executable", "repo_root", "release_dir"):
        lp.pop(k, None)
    public["loaded_process"] = lp
    consistency = public.get("consistency") or {}
    return envelope(ctx, {
        "available": True,
        "runtime": public,
        "consistency_state": public.get("consistency_state"),
        "consistent": bool(consistency.get("consistent")),
        "restart_required": bool(consistency.get("restart_required")),
        "frontend_outdated": bool(consistency.get("frontend_outdated")),
        "mixed_version_risk": bool(consistency.get("mixed_version_risk")),
        "warnings": public.get("warnings") or [],
        "local_paths_hidden": True,
    }, source="quantlab.operations.runtime_identity (process start snapshot)")


def forward_tracks(ctx: Any) -> dict[str, Any]:
    """Two independent forward tracks exposed separately (never merged)."""
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        try:
            base = demo.forward_summary(ctx)
            m = base.get("metrics") or {}
        except Exception:  # noqa: BLE001
            m = {}
        legacy = {
            "track": TRACK_LEGACY, "source": "SYNTHETIC_DEMO", "available": True, "synthetic_demo": True,
            "provenance": "SYNTHETIC_DEMO", "proof_grade": "SYNTHETIC_DEMO", "model": "DEMO synthetic forward observations (not real evidence)",
            "cadence": "demo", "frozen_count": m.get("predictions_total", 0), "evaluated_count": m.get("valid_evaluations", 0),
            "partially_evaluated_count": 0, "pending_count": m.get("pending", 0), "missed_count": 0, "failed_count": 0,
            "valid_realized_return_count": m.get("valid_realized_returns", m.get("valid_evaluations", 0)),
            "latest_signal_date": m.get("latest_signal_date"), "latest_evaluation_date": None,
            "signal_date": m.get("latest_signal_date"), "target_execution_date": None, "data_cutoff": None,
            "data_version": None, "by_provenance": m.get("by_provenance") or {}, "proof_grade_counts": {},
            "per_day": [], "note": "SYNTHETIC DEMO data — never real forward evidence",
        }
        daily = {
            "track": TRACK_DAILY_V3, "source": "SYNTHETIC_DEMO", "available": True, "synthetic_demo": True,
            "provenance": "SYNTHETIC_DEMO", "proof_grade": "SYNTHETIC_DEMO", "model": "DEMO synthetic daily factor observations (not real evidence)",
            "cadence": "daily_trading_day", "frozen_count": 0, "evaluated_count": 0, "partially_evaluated_count": 0,
            "pending_count": 0, "missed_count": 0, "failed_count": 0, "valid_realized_return_count": 0,
            "latest_signal_date": None, "latest_evaluation_date": None, "signal_date": None,
            "target_execution_date": None, "data_cutoff": None, "data_version": "synthetic_demo",
            "by_provenance": {"SYNTHETIC_DEMO": 0}, "proof_grade_counts": {}, "per_day": [],
            "note": "SYNTHETIC DEMO data — no real V3 daily observations exist in DEMO mode",
        }
        return envelope(ctx, {
            "available": True, "synthetic_demo": True,
            "tracks": {TRACK_LEGACY: legacy, TRACK_DAILY_V3: daily}, "track_order": [TRACK_LEGACY, TRACK_DAILY_V3],
            "separation": {"independent_models": True, "merged_counts": False, "rule": "DEMO synthetic tracks are illustrative only; never real forward evidence"},
        }, source="DEMO synthetic dataset")
    summary = build_forward_summary(_artifacts_ctx(ctx))
    summary.setdefault("available", True)
    _web_sanitize_tracks(summary)
    summary["mode_context"] = ctx.mode
    if ctx.mode == "HISTORICAL_REPLAY":
        summary["mode_note"] = "HISTORICAL_REPLAY mode: forward tracks are shown for reference only and are never replay performance"
    return envelope(ctx, summary, source=SOURCE, as_of=((summary.get("tracks") or {}).get(TRACK_DAILY_V3) or {}).get("latest_signal_date"))


def _web_sanitize_tracks(summary: dict[str, Any]) -> None:
    """Replace relative storage filenames in web-facing labels (no *.sqlite / raw DB filenames in API text)."""
    labels = {TRACK_LEGACY: "legacy forward observation ledger", TRACK_DAILY_V3: "daily factor observation V3 ledger"}
    tracks = summary.get("tracks") or {}
    for key, t in tracks.items():
        if not isinstance(t, dict):
            continue
        if t.get("source"):
            t["source"] = labels.get(key, "read-only ledger")
        if t.get("note"):
            t["note"] = str(t["note"]).replace("forward.sqlite", "forward ledger").replace("daily.sqlite", "daily observation ledger").replace("paper.sqlite", "paper ledger")
        if t.get("data_version_note"):
            t["data_version_note"] = str(t["data_version_note"]).replace("forward.sqlite", "forward ledger")


def _next_trigger_iso(times: list[str], now_cst: dt.datetime) -> tuple[str | None, str | None]:
    from quantlab.paper.util import CST

    cands: list[dt.datetime] = []
    for t in sorted(str(x) for x in times or []):
        try:
            hh, mm = t.split(":")
            cands.append(dt.datetime.combine(now_cst.date(), dt.time(int(hh), int(mm)), tzinfo=CST))
            cands.append(dt.datetime.combine(now_cst.date() + dt.timedelta(days=1), dt.time(int(hh), int(mm)), tzinfo=CST))
        except Exception:  # noqa: BLE001
            continue
    nxt = min((c for c in cands if c > now_cst), default=None)
    return (nxt.isoformat() if nxt else None), ("Asia/Shanghai" if nxt else None)


def daily_operations(ctx: Any) -> dict[str, Any]:
    """Daily operations state: scheduler, last run, readiness, reconciliation, backup, errors."""
    from quantlab.web.services import data_center
    from quantlab.web.services import operations as svc_o
    from quantlab.web.services import reconciliation as recon_svc

    if ctx.mode == "DEMO":
        sched = svc_o.scheduler(ctx)
        return envelope(ctx, {
            "available": True, "synthetic_demo": True,
            "scheduler_installed": False, "scheduler_enabled": False, "scheduler_state": "NOT_INSTALLED",
            "scheduler_note": "DEMO synthetic dataset; no scheduler in DEMO",
            "last_execution_time": None, "last_successful_trading_day": None, "next_planned_time": None,
            "last_trigger_source": None, "data_readiness": "SYNTHETIC_DEMO", "reconciliation_result": {"status": "DEMO_SYNTHETIC_NOT_APPLICABLE"},
            "recent_error": None, "backup_status": None, "daily_runs": (sched.get("data") or {}).get("recent_runs", []),
        }, source="DEMO synthetic dataset")
    sched_res = svc_o.scheduler(ctx)
    sched = sched_res if "installed_state" in sched_res else (sched_res.get("data") or {})
    runs_res = svc_o.daily_runs(ctx, limit=5)
    runs = runs_res.get("items") or []
    latest = runs[0] if runs else None
    last_success = next((r for r in runs if r.get("status") in ("COMPLETED", "COMPLETED_WITH_WARNINGS")), None)
    recon = recon_svc.get_reconciliation_view(ctx)
    recon_status = recon.get("status")
    recon_errors = recon.get("errors") or []
    recon_codes: dict[str, int] = {}
    for e in recon_errors:
        c = str(e.get("code") or "UNKNOWN")
        recon_codes[c] = recon_codes.get(c, 0) + 1
    recon_reason = None
    if recon_status not in (None, "PASS", "DEMO_SYNTHETIC_NOT_APPLICABLE", "UNAVAILABLE") or recon_errors:
        rsum = recon.get("summary") or {}
        recon_reason = (
            f"Independent reconciliation {recon_status or 'ERROR'}: {len(recon_errors)} error(s), "
            f"{len(recon.get('warnings') or [])} warning(s), "
            f"{rsum.get('n_fail', 0)}/{rsum.get('n_results', rsum.get('n_results', 0))} result(s) FAIL "
            f"(accounting errors: {recon.get('n_accounting_errors', 0)}, benchmark restatement errors: {recon.get('n_benchmark_restatement_errors', 0)})."
        )
        if recon_codes:
            recon_reason += " Codes: " + ", ".join(f"{k}={v}" for k, v in sorted(recon_codes.items()))
        if recon.get("classification_note"):
            recon_reason += " " + str(recon.get("classification_note"))
    try:
        readiness = data_center.readiness_cached(ctx)
    except Exception:  # noqa: BLE001
        readiness = {}
    backups = svc_o.backups(ctx)
    latest_backup = (backups.get("items") or [None])[0]
    hb = sched.get("heartbeat") or {}
    detail = hb.get("detail") or {}
    trigger = detail.get("trigger") or ("heartbeat" if hb.get("present") else None)
    times = (sched.get("next_plan") or {}).get("retry_times_cst") or (sched.get("configured") or {}).get("times") or []
    if not times:
        try:
            from quantlab.paper.scheduler import DEFAULT_TIMES

            times = list(DEFAULT_TIMES)
        except Exception:  # noqa: BLE001
            times = []
    now_cst = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    next_iso, next_tz = _next_trigger_iso(times, now_cst)
    installed = bool(sched.get("installed"))
    # enabled/disabled state from read-only launchctl lookup (never installs/enables anything)
    launchd_state = "NOT_INSTALLED"
    if installed:
        try:
            from quantlab.paper.scheduler import launchd_state as _ls

            ls = _ls(_artifacts_ctx(ctx))
            launchd_state = str(ls.get("state") or "UNKNOWN")
        except Exception:  # noqa: BLE001
            launchd_state = "UNKNOWN"
    enabled = launchd_state == "INSTALLED_ENABLED" if installed else False
    recent_error = None
    if latest and latest.get("error"):
        recent_error = {"source": "daily_run", "run_id": latest.get("pipeline_run_id") or latest.get("run_id"), "trading_date": latest.get("trading_date"), "error": latest.get("error")}
    elif sched.get("last_failure"):
        recent_error = {"source": "scheduler", **(sched.get("last_failure") or {})}
    elif recon_reason and (recon.get("ok") is False):
        recent_error = {"source": "reconciliation", "run_id": None, "trading_date": recon.get("date"), "error": recon_reason, "code": "RECONCILIATION_ERROR"}
    return envelope(ctx, {
        "available": True,
        "scheduler_installed": installed,
        "scheduler_enabled": enabled,
        "scheduler_state": launchd_state if installed else "NOT_INSTALLED",
        "scheduler_note": "configuration does not imply installation; launchd timer is installed/enabled only via explicit owner-authorized `quantlab ops scheduler install`",
        "scheduler_times_cst": times,
        "last_execution_time": (latest or {}).get("started_at") or hb.get("time_utc"),
        "last_successful_trading_day": (last_success or {}).get("trading_date") or (latest or {}).get("trading_date"),
        "last_run_id": (latest or {}).get("pipeline_run_id") or (latest or {}).get("run_id"),
        "last_run_status": (latest or {}).get("status"),
        "next_planned_time": next_iso,
        "next_planned_timezone": next_tz,
        "last_trigger_source": trigger or "UNKNOWN",
        "data_readiness": readiness.get("overall_status") or "UNKNOWN",
        "data_expected_date": readiness.get("expected_trading_date"),
        "reconciliation_result": {
            "status": recon_status, "ok": recon.get("ok"), "date": recon.get("date"), "summary": recon.get("summary"),
            "n_errors": len(recon_errors), "n_warnings": len(recon.get("warnings") or []),
            "error_codes": dict(sorted(recon_codes.items())),
            "errors_sample": recon_errors[:20],
            "warnings_sample": (recon.get("warnings") or [])[:10],
            "reason": recon_reason,
            "accounting_ok": recon.get("accounting_ok"), "benchmark_restatement_ok": recon.get("benchmark_restatement_ok"),
            "n_accounting_errors": recon.get("n_accounting_errors"), "n_benchmark_restatement_errors": recon.get("n_benchmark_restatement_errors"),
            "publishable_absolute": recon.get("publishable_absolute"), "excess_publishable": recon.get("excess_publishable"),
            "classification_note": recon.get("classification_note"),
        },
        "recent_error": recent_error,
        "backup_status": {
            "latest_backup_id": latest_backup.get("backup_id") if latest_backup else None,
            "created_at": latest_backup.get("created_at") if latest_backup else None,
            "integrity_ok": latest_backup.get("integrity_ok") if latest_backup else None,
            "n_backups": backups.get("n_backups"),
            "last_daily_backup": next((b.get("backup_id") for b in backups.get("items") or [] if str(b.get("backup_id") or "").startswith("backup_daily_")), None),
        },
        "scheduler": {"installed_state": sched.get("installed_state"), "heartbeat": hb, "last_run": sched.get("last_run")},
        "daily_runs": runs[:5],
    }, source="paper ledger daily_runs + scheduler heartbeat + readiness + reconciliation + backups (read-only)")


def data_integrity(ctx: Any) -> dict[str, Any]:
    """Data integrity: benchmark derived view, historical placeholders, data quality warnings."""
    from quantlab.web.services import data_center
    from quantlab.web.services.benchmark import get_benchmark_view

    if ctx.mode == "DEMO":
        bm = get_benchmark_view(ctx)
        return envelope(ctx, {
            "available": True, "synthetic_demo": True, "data_version": "synthetic_demo", "latest_market_date": None,
            "benchmark_derived_view_used": bm.get("view_label"), "benchmark_calculation_version": (bm.get("formulas") and "quantlab.paper_benchmark.v2"),
            "benchmark_status": bm.get("status"), "historical_placeholders_present": False, "placeholder_rows": [],
            "original_paper_db_modified": False, "historical_data_quality_warnings": ["SYNTHETIC DEMO dataset — not real market data"],
            "warnings_count": 1,
        }, source="DEMO synthetic dataset")
    bm = get_benchmark_view(ctx)
    bm_date = bm.get("trading_date")
    placeholders: list[dict[str, Any]] = []
    for bid, b in (bm.get("benchmarks") or {}).items():
        if b.get("stored_placeholder") or b.get("stored_nav_is_placeholder") or b.get("stored_placeholder"):
            placeholders.append({"account_id": bid, "trading_date": bm_date, "original_stored_nav": clean_number(b.get("stored_nav")), "derived_nav": clean_number(b.get("authoritative_nav")), "kind": "first_day_stored_nav_placeholder"})
        series = b.get("authoritative_series") or []
        for row in series:
            if row.get("stored_is_placeholder"):
                placeholders.append({"account_id": bid, "trading_date": row.get("trading_date"), "original_stored_nav": clean_number(row.get("stored_nav")), "derived_nav": clean_number(row.get("nav")), "kind": "first_day_stored_nav_placeholder"})
    meta = ctx.warehouse_meta() if hasattr(ctx, "warehouse_meta") else {}
    try:
        readiness = data_center.readiness_cached(ctx)
    except Exception:  # noqa: BLE001
        readiness = {}
    warnings: list[str] = []
    for p in placeholders:
        warnings.append(f"historical benchmark placeholder preserved: {p['account_id']} {p['trading_date']} stored_nav={p['original_stored_nav']} derived_nav={p['derived_nav']} (original ledger immutable)")
    if bm.get("status") not in (None, "READY"):
        warnings.append(f"benchmark view status {bm.get('status')}: {bm.get('reason')}")
    if readiness.get("overall_status") not in (None, "READY"):
        warnings.append(f"data readiness {readiness.get('overall_status')} for {readiness.get('expected_trading_date')}")
    gaps_total = meta.get("gaps_count")
    if gaps_total:
        warnings.append(f"{gaps_total} known data gap(s) recorded in warehouse gaps table (documented limitations)")
    # legacy forward insufficient-data records are preserved history, not valid returns
    try:
        fs = build_forward_summary(_artifacts_ctx(ctx))
        leg = (fs.get("tracks") or {}).get(TRACK_LEGACY) or {}
        if leg.get("legacy_insufficient_data_evaluation_records"):
            warnings.append(f"legacy forward ledger preserves {leg.get('legacy_insufficient_data_evaluation_records')} INSUFFICIENT_DATA evaluation rows (excluded from valid realised returns)")
        if leg.get("backfilled_count"):
            warnings.append(f"legacy forward ledger contains {leg.get('backfilled_count')} BACKFILLED records (never true prospective evidence)")
    except Exception:  # noqa: BLE001
        pass
    latest_stock = meta.get("latest_stock_date")
    latest_index = meta.get("latest_index_date")
    latest_market = min(str(latest_stock)[:10], str(latest_index)[:10]) if latest_stock and latest_index else (latest_stock or latest_index)
    return envelope(ctx, {
        "available": True,
        "data_version": meta.get("data_version"),
        "latest_market_date": latest_market,
        "latest_stock_date": latest_stock,
        "latest_index_date": latest_index,
        "benchmark_derived_view_used": bm.get("view_label"),
        "benchmark_calculation_version": "quantlab.paper_benchmark.v2",
        "benchmark_source": bm.get("source"),
        "benchmark_status": bm.get("status"),
        "benchmark_reason": bm.get("reason") or bm.get("benchmark_reason"),
        "benchmark_restatement_reason": (bm.get("benchmarks") or {}).get("B002", {}).get("restatement_reason") or (bm.get("restatement") or {}).get("reason"),
        "benchmark_unavailable_reason": (bm.get("aggregate") or {}).get("benchmark_unavailable_reason") if bm.get("status") != "READY" else None,
        "benchmark_trading_date": bm_date,
        "benchmark_placeholders_count": len(placeholders),
        "historical_placeholders_present": bool(placeholders),
        "placeholder_rows": placeholders[:20],
        "original_paper_db_modified": False,
        "restatement_note": (bm.get("restatement") or {}).get("note"),
        "historical_data_quality_warnings": warnings,
        "warnings_count": len(warnings),
        "data_quality": {
            "gaps_total": gaps_total,
            "validation": meta.get("validation"),
            "readiness_status": readiness.get("overall_status"),
            "expected_trading_date": readiness.get("expected_trading_date"),
            "missing_count": sum(len(v.get("missing_symbols") or []) for v in (readiness.get("datasets") or {}).values()),
        },
    }, source="derived benchmark v2 + warehouse meta + readiness + forward ledger (read-only)")


def manifests(ctx: Any) -> dict[str, Any]:
    from quantlab.operations.run_manifest import manifests_headline

    if ctx.mode == "DEMO":
        return envelope(ctx, {"schema": "quantlab.run_manifest_headline.v1", "recorded_count": 0, "inferred_count": 0, "items": [], "synthetic_demo": True}, source="DEMO synthetic dataset")
    res = manifests_headline(_artifacts_ctx(ctx))
    res.setdefault("available", True)
    return envelope(ctx, res, source="run manifests + paper ledger daily_runs + daily observation rows (read-only)")


def deployment_info(ctx: Any) -> dict[str, Any]:
    """Read-only deployment state summary (release ids, last deploy time, lock)."""
    from quantlab.operations.deployment import list_releases, load_state, lock_status

    if ctx.mode == "DEMO":
        return {"available": False, "synthetic_demo": True, "status": "DEMO_SYNTHETIC_NOT_APPLICABLE"}
    store = _artifacts_ctx(ctx)
    try:
        state = load_state(store)
        cur = state.get("current") or {}
        releases = list_releases(store)
        last_deploy = state.get("last_deploy") or {}
        return {
            "available": True,
            "current": {k: cur.get(k) for k in ("release_id", "commit", "branch", "build_id", "port", "pid", "started_at") if k in cur} or None,
            "previous_release_id": state.get("previous_release_id"),
            "last_deploy": {k: last_deploy.get(k) for k in ("release_id", "commit", "at", "status", "previous_release_id", "rollback_at", "rolled_back_to", "rolled_back_from", "restart_at") if k in last_deploy} or None,
            "n_releases": len(releases),
            "releases": [{"release_id": r.get("release_id"), "commit": r.get("commit"), "created_at": r.get("created_at"), "dirty": r.get("dirty")} for r in releases[:10]],
            "lock": lock_status(store),
            "note": "deployment state is managed strictly via CLI (`quantlab ops deploy|rollback|restart`); the web UI is read-only",
        }
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": type(exc).__name__, "status": "UNAVAILABLE"}


def system_notices(ctx: Any) -> list[dict[str, Any]]:
    """Derived, non-persistent system notices for the Notification Center (never intrusive, no DB writes)."""
    notices: list[dict[str, Any]] = []
    if ctx.mode == "DEMO":
        return notices
    try:
        rt = runtime_identity(ctx)
        state = rt.get("consistency_state")
        if state and state != "CONSISTENT":
            sev = "WARNING" if state in ("SOURCE_AHEAD", "RESTART_REQUIRED", "FRONTEND_OUTDATED") else "ERROR"
            notices.append({
                "notification_id": "sys_runtime_consistency",
                "type": "DATA_QUALITY_WARNING",
                "severity": sev,
                "title": f"Runtime version consistency: {state}",
                "body": "; ".join(rt.get("warnings") or [])[:600] or "loaded service version differs from source/frontend build",
                "action_url": "/operations?tab=runtime",
                "created_at": (rt.get("runtime") or {}).get("generated_at"),
                "system": True, "read": True, "resolved": False, "requires_action": False,
            })
    except Exception:  # noqa: BLE001
        pass
    try:
        integ = data_integrity(ctx)
        if integ.get("historical_placeholders_present"):
            notices.append({
                "notification_id": "sys_benchmark_placeholders",
                "type": "DATA_QUALITY_WARNING",
                "severity": "INFO",
                "title": "Historical benchmark placeholder rows preserved (derived v2 restated view in use)",
                "body": f"{integ.get('benchmark_placeholders_count')} historical placeholder row(s) remain immutable; derived benchmark v2 is authoritative for display and relative returns.",
                "action_url": "/operations?tab=runtime",
                "created_at": (integ.get("generated_at") or None),
                "system": True, "read": True, "resolved": False, "requires_action": False,
            })
    except Exception:  # noqa: BLE001
        pass
    try:
        ft = forward_tracks(ctx)
        daily = ((ft.get("tracks") or {}).get(TRACK_DAILY_V3) or {})
        if daily.get("available") and daily.get("pending_count", 0) > 0:
            notices.append({
                "notification_id": "sys_daily_observation_pending",
                "type": "FORWARD_EVALUATED",
                "severity": "INFO",
                "title": f"V3 daily factor observations pending evaluation: {daily.get('pending_count')}",
                "body": f"latest signal {daily.get('latest_signal_date')} → target execution {daily.get('target_execution_date')}; pending observations are never counted as evaluated or as paper orders.",
                "action_url": "/forward",
                "created_at": None,
                "system": True, "read": True, "resolved": False, "requires_action": False,
            })
    except Exception:  # noqa: BLE001
        pass
    return notices


def ops_snapshot(ctx: Any) -> dict[str, Any]:
    """Combined Operations Center snapshot (runtime, daily, integrity, forward tracks, manifests)."""
    rt = runtime_identity(ctx)
    daily = daily_operations(ctx)
    integ = data_integrity(ctx)
    fwd = forward_tracks(ctx)
    man = manifests(ctx)
    dep = deployment_info(ctx)
    data = {
        "available": True,
        "runtime": rt.get("runtime"),
        "consistency_state": rt.get("consistency_state"),
        "runtime_warnings": rt.get("warnings") or [],
        "deployment": dep,
        "daily_operations": daily,
        "data_integrity": integ,
        "forward_tracks": fwd,
        "manifests": man,
    }
    return envelope(ctx, data, source=SOURCE)


def forward_health_sections(ctx: Any) -> dict[str, Any]:
    tracks = (forward_tracks(ctx) or {})
    return tracks


__all__ = ["SOURCE", "runtime_identity", "forward_tracks", "daily_operations", "data_integrity", "manifests", "deployment_info", "system_notices", "ops_snapshot"]
