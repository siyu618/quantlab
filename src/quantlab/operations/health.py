"""Phase 7.1 observability: unified run state model and system health.

States: HEALTHY / DEGRADED / WAITING / BLOCKED / FAILED / UNKNOWN.
No Prometheus, Grafana or Elasticsearch; structured JSON logs live in
:mod:`quantlab.operations.logs`; :class:`MetricsExporter` reserves a clean
exporter interface for future integration without coupling to a backend.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import resource
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Protocol

from quantlab.operations.logs import get_logger, read_logs
from quantlab.operations.readiness import assess_readiness
from quantlab.paper.util import CST, cst_now, fnum, iso_ts

HEALTH_STATES = ("HEALTHY", "DEGRADED", "WAITING", "BLOCKED", "FAILED", "UNKNOWN")
RUN_STATE_FIELDS = [
    "pipeline_run_id", "trading_date", "started_at", "completed_at", "duration", "status",
    "step_status", "data_version", "code_version", "retry_count", "last_success", "last_failure",
    "next_retry", "error_code", "error_summary", "affected_accounts", "blocked_reason",
]
logger = get_logger("health")


class MetricsExporter(Protocol):
    """Reserved metrics exporter interface (no backend implemented by default)."""

    name: str

    def export(self, snapshot: dict[str, Any]) -> str: ...


class NullMetricsExporter:
    name = "null"

    def export(self, snapshot: dict[str, Any]) -> str:
        return ""


class JsonMetricsExporter:
    name = "json"

    def export(self, snapshot: dict[str, Any]) -> str:
        return json.dumps(snapshot, ensure_ascii=False, sort_keys=True, default=str)


def get_metrics_exporter(name: str = "null") -> MetricsExporter:
    if name == "json":
        return JsonMetricsExporter()
    return NullMetricsExporter()


def code_version() -> dict[str, Any]:
    """Loaded code version (captured at process start; NEVER lazily re-read from git HEAD)."""
    from quantlab.operations.runtime_identity import process_identity

    p = process_identity()
    commit = p.get("process_start_commit")
    version = p.get("package_version") or "unknown"
    return {
        "package_version": version,
        "git_commit": commit,
        "git_branch": p.get("process_start_branch"),
        "git_dirty": p.get("process_start_dirty"),
        "build_id": p.get("build_id"),
        "build_commit": p.get("build_commit"),
        "process_start_time": p.get("process_start_time"),
        "process_start_commit": commit,
        "code_version": f"{version}+{commit[:12]}" if commit else str(version),
        "version_source": "PROCESS_START_SNAPSHOT",
    }


def _git_commit_short() -> str | None:
    return code_version().get("git_commit")


def _latest_backup(store: Any) -> dict[str, Any] | None:
    root = Path(store.settings.artifacts_dir) / "backups"
    if not root.exists():
        return None
    cands = [p for p in root.iterdir() if p.is_dir()]
    if not cands:
        return None
    latest = max(cands, key=lambda p: p.stat().st_mtime)
    manifest = latest / "manifest.json"
    info: dict[str, Any] = {"name": latest.name, "path": str(latest), "mtime": iso_ts(dt.datetime.fromtimestamp(latest.stat().st_mtime, tz=dt.UTC))}
    if manifest.exists():
        import contextlib

        with contextlib.suppress(Exception):
            mdata = json.loads(manifest.read_text(encoding="utf-8"))
            info["manifest_schema"] = mdata.get("schema")
            info["format"] = "quantlab.backup_manifest.v1" if mdata.get("schema") == "quantlab.backup_manifest.v1" else "legacy_simplified"
        with contextlib.suppress(Exception):
            from quantlab.operations.backup import verify_backup

            # hash-only verification: never open backup SQLite snapshots from health
            v = verify_backup(latest, verify_sqlite=False)
            info["verification_ok"] = bool(v.get("ok"))
            info["verified"] = bool(v.get("ok"))
            info["legacy_format"] = bool(v.get("legacy_format"))
            info["verification_mode"] = v.get("verification_mode", "hash_only_manifest")
            info["verification_issues"] = v.get("issues", [])[:3]
    return info


def _dir_size(path: Path) -> int:
    try:
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    except Exception:  # noqa: BLE001
        return 0


def _next_trigger(store: Any, now_cst: dt.datetime) -> str | None:
    try:
        from quantlab.paper.scheduler import load_scheduler_config

        cfg = load_scheduler_config(store)
        for t in sorted(cfg.get("times", [])):
            hh, mm = str(t).split(":")
            cand = dt.datetime.combine(now_cst.date(), dt.time(int(hh), int(mm)), tzinfo=CST)
            if cand > now_cst:
                return cand.isoformat()
    except Exception:  # noqa: BLE001
        return None
    return None


def build_run_state(store: Any, paper_store: Any, *, run_id: str | None = None, now: dt.datetime | None = None) -> dict[str, Any]:
    """Unified run state model derived from daily_runs + run_steps."""
    now_cst = (now or cst_now()).astimezone(CST)
    row = None
    if run_id:
        row = paper_store.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (run_id,))
    else:
        rows = paper_store.fetchall("SELECT * FROM daily_runs WHERE mode='FORWARD_PAPER' ORDER BY run_date DESC, started_at DESC LIMIT 1")
        row = rows[0] if rows else None
    if row is None:
        return {k: None for k in RUN_STATE_FIELDS} | {
            "pipeline_run_id": None, "status": "NOT_FOUND", "step_status": {}, "code_version": code_version()["code_version"],
            "last_success": None, "last_failure": None,
        }
    steps = paper_store.fetchall("SELECT step_no, step_name, status, reason, error_code, elapsed_s, retry_count, started_at, finished_at FROM run_steps WHERE run_id=? ORDER BY step_no", (row["run_id"],))
    step_status = {str(s["step_no"]): s["status"] for s in steps}
    started = row.get("started_at")
    finished = row.get("finished_at")
    duration = None
    try:
        if started:
            t0 = dt.datetime.fromisoformat(str(started).replace("Z", "+00:00"))
            t1 = dt.datetime.fromisoformat(str(finished).replace("Z", "+00:00")) if finished else now_cst.astimezone(dt.UTC)
            duration = round((t1 - t0).total_seconds(), 3)
    except Exception:  # noqa: BLE001
        duration = None
    meta = {}
    try:
        meta = json.loads(row.get("meta_json") or "{}")
    except Exception:  # noqa: BLE001
        meta = {}
    first_fail = next((s for s in steps if s["status"] == "FAILED"), None)
    waiting = [s for s in steps if str(s["status"]).startswith("WAITING")]
    blocked_accounts = [a["account_id"] for a in paper_store.fetchall("SELECT account_id FROM accounts WHERE status='RECONCILIATION_BLOCKED'")]
    err_steps = [s for s in steps if s["status"] == "COMPLETED_WITH_ERRORS"]
    blocked = [s for s in steps if (s["status"] == "FAILED" and s.get("error_code") in ("RECONCILIATION_BLOCKED",)) or "blocked" in str(s.get("reason") or "").lower()] + err_steps
    last_success_row = paper_store.fetchone("SELECT * FROM daily_runs WHERE mode=? AND status IN ('COMPLETED','COMPLETED_WITH_WARNINGS') ORDER BY run_date DESC LIMIT 1", (row["mode"],))
    last_failure_row = paper_store.fetchone("SELECT * FROM daily_runs WHERE mode=? AND status NOT IN ('COMPLETED','COMPLETED_WITH_WARNINGS','NO_TRADING_DAY') ORDER BY run_date DESC LIMIT 1", (row["mode"],))
    status = row["status"]
    if waiting:
        status = waiting[-1]["status"]
    accounts = meta.get("affected_accounts") or meta.get("accounts") or [a["account_id"] for a in paper_store.fetchall("SELECT account_id FROM accounts ORDER BY account_id")]
    state = {
        "pipeline_run_id": row["run_id"],
        "trading_date": row["run_date"],
        "started_at": started,
        "completed_at": finished,
        "duration": duration,
        "status": status,
        "step_status": step_status,
        "data_version": row.get("data_version") or meta.get("data_version"),
        "code_version": code_version()["code_version"],
        "retry_count": sum(int(s.get("retry_count") or 0) for s in steps),
        "last_success": (last_success_row or {}).get("run_date") if last_success_row else None,
        "last_failure": (last_failure_row or {}).get("run_date") if last_failure_row else None,
        "next_retry": _next_trigger(store, now_cst) if str(status).startswith("WAITING") else None,
        "error_code": (first_fail or {}).get("error_code") if first_fail else ((waiting[-1].get("error_code")) if waiting else None),
        "error_summary": ((first_fail or waiting[-1]).get("reason") if (first_fail or waiting) else None),
        "affected_accounts": accounts,
        "blocked_reason": ("; ".join([str(b.get("reason")) for b in blocked if b.get("reason")] + ([f"reconciliation-blocked accounts: {', '.join(blocked_accounts)}"] if blocked_accounts else [])) or None),
        "blocked_accounts": blocked_accounts,
        "trace_id": f"tr_{row['run_id']}",
        "steps": steps,
    }
    return state


def health_data(store: Any, *, now: dt.datetime | None = None) -> dict[str, Any]:
    now_cst = (now or cst_now()).astimezone(CST)
    try:
        from quantlab.paper.data import MarketData

        cal = MarketData(store).calendar()
    except Exception:  # noqa: BLE001
        cal = []
    today = now_cst.date()
    past = [d for d in cal if d <= today]
    expected = past[-1] if past else today
    rd = assess_readiness(store, expected, now=now_cst)
    ds = rd["datasets"]
    missing_count = sum(len(v.get("missing_symbols") or []) for v in ds.values())
    latest_stock = ds["stock_bars"].get("latest_date")
    latest_index = ds["index_bars"].get("latest_date")
    update_delay = None
    if latest_stock and expected:
        try:
            update_delay = max(0, (expected - dt.date.fromisoformat(str(latest_stock)[:10])).days)
        except Exception:  # noqa: BLE001
            update_delay = None
    overall = rd["overall_status"]
    state = {"READY": "HEALTHY", "PARTIAL": "DEGRADED", "DEGRADED": "DEGRADED", "WAITING_FOR_PROVIDER": "WAITING", "STALE": "DEGRADED", "BLOCKED": "BLOCKED"}.get(overall, "UNKNOWN")
    return {
        "state": state, "expected_trading_date": expected.isoformat(), "readiness_status": overall,
        "latest_stock_date": latest_stock, "latest_index_date": latest_index,
        "missing_count": missing_count, "update_delay_days": update_delay,
        "datasets": {k: {"readiness_status": v["readiness_status"], "missing": len(v.get("missing_symbols") or []), "latest_date": v.get("latest_date")} for k, v in ds.items()},
        "calendar_valid": rd.get("calendar_validation", {}).get("ok"),
    }


def health_forward(store: Any) -> dict[str, Any]:
    fdb = Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"
    if not fdb.exists():
        return {"state": "UNKNOWN", "present": False, "n_observations": 0}
    from quantlab.paper.db import read_only_uri

    con = sqlite3.connect(read_only_uri(fdb), uri=True)
    con.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(observations)").fetchall()}
        obs = [dict(r) for r in con.execute("SELECT * FROM observations").fetchall()]
        n_eval = con.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0]
    finally:
        con.close()
    by_prov: dict[str, int] = {}
    for o in obs:
        by_prov[o["provenance"]] = by_prov.get(o["provenance"], 0) + 1
    latencies = []
    for o in obs:
        if o.get("persistence_confirmed_at") and o.get("computed_at"):
            try:
                c = dt.datetime.fromisoformat(str(o["computed_at"]).replace("Z", "+00:00"))
                p = dt.datetime.fromisoformat(str(o["persistence_confirmed_at"]).replace("Z", "+00:00"))
                latencies.append((p - c).total_seconds())
            except Exception:  # noqa: BLE001
                pass
    latest_signal = max((str(o.get("signal_date"))[:10] for o in obs), default=None)
    pending = sum(1 for o in obs if o.get("lifecycle_status") in ("PENDING", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT", "WAITING_FOR_DATA"))
    state = "HEALTHY"
    if pending and not by_prov.get("TRUE_PROSPECTIVE"):
        state = "WAITING"
    if by_prov.get("INVALID", 0) > 0:
        state = "DEGRADED"
    return {
        "state": state, "present": True, "n_observations": len(obs), "by_provenance": by_prov,
        "n_true_prospective": by_prov.get("TRUE_PROSPECTIVE", 0), "n_evaluations": n_eval,
        "latest_signal_date": latest_signal, "pending_lifecycle": pending,
        "prediction_latency_s": (sum(latencies) / len(latencies)) if latencies else None,
        "columns": sorted(cols),
    }


def health_paper(store: Any, paper_store: Any, *, deep_reconcile: bool = False) -> dict[str, Any]:
    present = Path(paper_store.path).exists()
    if not present:
        return {"state": "UNKNOWN", "present": False}
    accs = paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")
    runs = paper_store.fetchall("SELECT run_id, run_date, status, finished_at FROM daily_runs WHERE mode='FORWARD_PAPER' ORDER BY run_date")
    latest_run = runs[-1] if runs else None
    blocked = [a["account_id"] for a in accs if a["status"] == "RECONCILIATION_BLOCKED"]
    waiting_accounts = [a["account_id"] for a in accs if a["status"] == "PENDING_START"]
    # consecutive success days / failures from daily run history
    consec_success = 0
    for r in reversed(runs):
        if r["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"):
            consec_success += 1
        elif r["status"] == "NO_TRADING_DAY":
            continue
        else:
            break
    consec_fail = 0
    for r in reversed(runs):
        if r["status"] in ("FAILED", "COMPLETED_WITH_ERRORS"):
            consec_fail += 1
        else:
            break
    dup_orders = len(paper_store.fetchall("SELECT idempotency_key, COUNT(*) c FROM orders WHERE idempotency_key IS NOT NULL GROUP BY 1 HAVING c>1"))
    dup_trades = len(paper_store.fetchall("SELECT order_id, trading_date, COUNT(*) c FROM trades GROUP BY 1,2 HAVING c>1"))
    dup_ledger = len(paper_store.fetchall("SELECT idempotency_key, COUNT(*) c FROM ledger WHERE idempotency_key IS NOT NULL GROUP BY 1 HAVING c>1"))
    dup_nav = len(paper_store.fetchall("SELECT account_id, trading_date, COUNT(*) c FROM nav_history GROUP BY 1,2 HAVING c>1"))
    unsettled = paper_store.scalar("SELECT COUNT(*) FROM orders WHERE status IN ('CREATED','VALIDATED','SUBMITTED','PARTIALLY_FILLED','DEFERRED')") or 0
    with contextlib.suppress(Exception):
        unsettled += paper_store.scalar("SELECT COUNT(*) FROM cash_settlements WHERE released=0") or 0
    long_susp = 0
    with contextlib.suppress(Exception):
        long_susp = paper_store.scalar("SELECT COUNT(*) FROM positions WHERE total_quantity>0 AND (suspension_status='SUSPENDED' OR stale_days>=10)") or 0
    recon_anomalies = len(blocked)
    with contextlib.suppress(Exception):
        recon_anomalies += paper_store.scalar("SELECT COUNT(*) FROM accounts a LEFT JOIN (SELECT account_id, total_equity FROM nav_history n WHERE trading_date=(SELECT MAX(trading_date) FROM nav_history WHERE account_id=n.account_id)) lv ON lv.account_id=a.account_id WHERE lv.total_equity IS NOT NULL AND ABS(CAST(a.total_equity AS REAL)-CAST(lv.total_equity AS REAL))>0.05") or 0
    if deep_reconcile:
        try:
            from quantlab.paper.account import AccountService

            svc = AccountService(paper_store)
            for a in accs:
                if a["account_type"] == "PAPER":
                    res = svc.reconcile(a["account_id"], block_on_failure=False)
                    if not res["ok"]:
                        recon_anomalies += 1
        except Exception:  # noqa: BLE001
            pass
    latest_td = None
    r = paper_store.fetchall("SELECT MAX(trading_date) AS d FROM nav_history")
    if r and r[0]["d"]:
        latest_td = r[0]["d"]
    step_failures = 0
    if latest_run:
        step_failures = paper_store.scalar("SELECT COUNT(*) FROM run_steps WHERE run_id=? AND status='FAILED'", (latest_run["run_id"],)) or 0
    duration = None
    if latest_run:
        st = paper_store.scalar("SELECT SUM(elapsed_s) FROM run_steps WHERE run_id=?", (latest_run["run_id"],))
        duration = round(st, 3) if st is not None else None
    state = "HEALTHY"
    if blocked or step_failures or dup_orders or dup_trades or dup_ledger or dup_nav or recon_anomalies > 0:
        state = "BLOCKED" if blocked else ("FAILED" if latest_run and latest_run["status"] == "FAILED" else "DEGRADED")
    elif (latest_run and str(latest_run["status"]).startswith("WAITING")) or waiting_accounts:
        state = "WAITING"
    return {
        "state": state, "present": True, "n_accounts": len(accs),
        "n_paper_accounts": sum(1 for a in accs if a["account_type"] == "PAPER"),
        "blocked_accounts": blocked, "pending_accounts": waiting_accounts,
        "latest_trading_day": latest_td, "latest_run": latest_run,
        "consecutive_success_days": consec_success, "consecutive_failures": consec_fail,
        "duplicate_orders": dup_orders, "duplicate_trades": dup_trades,
        "duplicate_ledger_keys": dup_ledger, "duplicate_nav_rows": dup_nav,
        "unsettled_items": int(unsettled), "long_suspended_holdings": int(long_susp),
        "reconciliation_anomalies": int(recon_anomalies), "step_failures": int(step_failures),
        "task_duration_s": duration,
    }


def health_scheduler(store: Any, paper_store: Any, *, now: dt.datetime | None = None) -> dict[str, Any]:
    try:
        from quantlab.paper.scheduler import read_heartbeat, scheduler_should_run, scheduler_status

        gate = scheduler_should_run(store, now=now, paper_store=paper_store)
        st = scheduler_status(store, paper_store)
        hb = read_heartbeat(store)
        state = "HEALTHY"
        if gate["action"] == "SKIP_BEFORE_CLOSE":
            state = "WAITING"
        if gate["action"] == "SKIP_LOCKED":
            state = "DEGRADED"
        elif gate["action"] == "RESUME_EXISTING_RUN":
            state = "WAITING"
        return {"state": state, "gate": gate, "lock": st.get("lock"), "heartbeat": hb, "plist_installed": st.get("launchd_plist_installed"), "timezone_conversion": st.get("timezone_conversion"), "deployment": st.get("deployment")}
    except Exception as exc:  # noqa: BLE001
        return {"state": "UNKNOWN", "error": f"{type(exc).__name__}: {exc}"}


def health_accounts(paper_store: Any) -> dict[str, Any]:
    if not Path(paper_store.path).exists():
        return {"state": "UNKNOWN", "accounts": []}
    rows = paper_store.fetchall("SELECT account_id, account_type, strategy_id, status, total_equity, nav, available_cash, market_value FROM accounts ORDER BY account_id")
    if any(a["status"] == "RECONCILIATION_BLOCKED" for a in rows):
        state = "BLOCKED"
    elif rows and all(a["status"] == "PENDING_START" for a in rows):
        state = "WAITING"
    elif any(a["status"] not in ("ACTIVE", "PENDING_START") for a in rows):
        state = "DEGRADED"
    else:
        state = "HEALTHY" if rows else "UNKNOWN"
    return {"state": state, "n_accounts": len(rows), "accounts": [{"account_id": a["account_id"], "account_type": a["account_type"], "strategy_id": a["strategy_id"], "status": a["status"], "nav": fnum(a["nav"]), "total_equity": fnum(a["total_equity"])} for a in rows]}


def _combine_state(states: list[str]) -> str:
    order = ["FAILED", "BLOCKED", "DEGRADED", "WAITING", "HEALTHY", "UNKNOWN"]
    for s in order:
        if s in states:
            if s == "UNKNOWN" and any(x in states for x in ("HEALTHY",)):
                continue
            return s
    return "UNKNOWN"


def collect_health(store: Any, section: str = "all", *, paper_store: Any = None, now: dt.datetime | None = None, deep_reconcile: bool = False) -> dict[str, Any]:
    """Collect health snapshot for all or one section."""
    from quantlab.paper.protocol import read_only_paper_store

    now_cst = (now or cst_now()).astimezone(CST)
    ps = paper_store or read_only_paper_store(store)
    sections: dict[str, Any] = {}
    if section in ("all", "data"):
        sections["data"] = health_data(store, now=now_cst)
    if section in ("all", "forward"):
        sections["forward"] = health_forward(store)
    if section in ("all", "paper"):
        sections["paper"] = health_paper(store, ps, deep_reconcile=deep_reconcile)
    if section in ("all", "scheduler"):
        sections["scheduler"] = health_scheduler(store, ps, now=now_cst)
    if section in ("all", "account"):
        sections["account"] = health_accounts(ps)
    if section == "paper" or section == "account":
        # metrics still need paper section values
        paper_metrics = sections.get("paper") or health_paper(store, ps, deep_reconcile=deep_reconcile)
    else:
        paper_metrics = sections.get("paper", {})
    data_metrics = sections.get("data", {})
    fwd = sections.get("forward", {})
    run_state = build_run_state(store, ps, now=now_cst) if Path(ps.path).exists() else {k: None for k in RUN_STATE_FIELDS}
    disk_free = shutil.disk_usage(str(Path(store.settings.artifacts_dir))).free if Path(store.settings.artifacts_dir).exists() else shutil.disk_usage(".").free
    db_size = _dir_size(Path(store.settings.artifacts_dir) / "paper") + _dir_size(Path(store.settings.artifacts_dir) / "forward")
    peak_rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_mb = round(peak_rss_kb / (1024 * 1024) if os.uname().sysname == "Darwin" else peak_rss_kb / 1024, 2) if hasattr(os, "uname") else None
    metrics = {
        "latest_trading_day": paper_metrics.get("latest_trading_day"),
        "latest_stock_date": data_metrics.get("latest_stock_date"),
        "latest_index_date": data_metrics.get("latest_index_date"),
        "missing_count": data_metrics.get("missing_count"),
        "consecutive_success_days": paper_metrics.get("consecutive_success_days", 0),
        "consecutive_failures": paper_metrics.get("consecutive_failures", 0),
        "update_delay_days": data_metrics.get("update_delay_days"),
        "prediction_latency_s": fwd.get("prediction_latency_s"),
        "reconciliation_anomalies": paper_metrics.get("reconciliation_anomalies", 0),
        "duplicate_orders": paper_metrics.get("duplicate_orders", 0),
        "duplicate_trades": paper_metrics.get("duplicate_trades", 0),
        "unsettled_items": paper_metrics.get("unsettled_items", 0),
        "long_suspended_holdings": paper_metrics.get("long_suspended_holdings", 0),
        "db_size_bytes": db_size,
        "disk_free_bytes": disk_free,
        "latest_backup": _latest_backup(store),
        "task_duration_s": paper_metrics.get("task_duration_s"),
        "peak_memory_mb": peak_mb,
    }
    states = [s.get("state", "UNKNOWN") for s in sections.values()]
    # data UNKNOWN shouldn't mask healthy others; combine by priority
    overall = _combine_state([s for s in states if s != "UNKNOWN"] or states)
    from quantlab.operations.runtime_identity import (
        compute_runtime_identity,
        sanitize_runtime_identity,
    )

    try:
        runtime_identity = compute_runtime_identity(store)
        runtime_public = sanitize_runtime_identity(runtime_identity)
    except Exception as exc:  # noqa: BLE001
        runtime_identity = {"consistency_state": "UNKNOWN", "warnings": [f"runtime identity unavailable: {type(exc).__name__}"], "code_version": code_version()["code_version"]}
        runtime_public = None
    result = {
        "schema": "quantlab.health.v1",
        "section": section,
        "generated_at": iso_ts(),
        "as_of_cst": now_cst.isoformat(),
        "overall_state": overall,
        "sections": sections,
        "run_state": run_state,
        "metrics": metrics,
        "metrics_exporter_interface": "quantlab.operations.health.MetricsExporter (reserved; no Prometheus/Grafana/ES)",
        "code_version": code_version(),
        "runtime_identity": runtime_identity,
        "runtime_identity_public": runtime_public,
        "recent_errors": len(read_logs(store, errors_only=True, limit=50)),
    }
    return result


def render_health_text(snapshot: dict[str, Any]) -> str:
    lines = [f"health [{snapshot['section']}]: {snapshot['overall_state']} at {snapshot['as_of_cst']}"]
    for name, sec in snapshot["sections"].items():
        lines.append(f"  - {name}: {sec.get('state')}")
    lines.append("  metrics:")
    for k, v in snapshot["metrics"].items():
        if k != "latest_backup":
            lines.append(f"    {k}: {v}")
    rb = snapshot["run_state"]
    if rb.get("pipeline_run_id"):
        lines.append(f"  latest run: {rb['pipeline_run_id']} date={rb['trading_date']} status={rb['status']} duration={rb['duration']} retries={rb['retry_count']}")
    return "\n".join(lines)


__all__ = [
    "HEALTH_STATES", "RUN_STATE_FIELDS", "MetricsExporter", "NullMetricsExporter", "JsonMetricsExporter",
    "get_metrics_exporter", "code_version", "build_run_state", "collect_health", "render_health_text",
]
