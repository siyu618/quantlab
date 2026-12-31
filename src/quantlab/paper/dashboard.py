"""Phase 7.8 self-contained offline HTML dashboard (no CDN, no external fonts).

Real artifacts only: when no real trading data exists the dashboard renders an
explicit empty state instead of fabricated returns.  Historical replay can be
rendered as a clearly DEMO-tagged separate dashboard.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.util import atomic_write_text, fnum, iso_ts, parse_day


def _forward_summary(forward_db_path: Path) -> dict[str, Any]:
    if not forward_db_path.exists():
        return {"available": False, "n_observations": 0, "n_true_prospective": 0, "by_date": []}
    con = sqlite3.connect(f"file:{forward_db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        obs = [dict(r) for r in con.execute("SELECT observation_id, strategy_id, signal_date, target_execution_date, provenance, lifecycle_status FROM observations ORDER BY signal_date, strategy_id").fetchall()]
    finally:
        con.close()
    by_date: dict[str, dict[str, int]] = {}
    for o in obs:
        b = by_date.setdefault(o["signal_date"], {"true_prospective": 0, "backfilled": 0, "other": 0})
        if o["provenance"] == "TRUE_PROSPECTIVE":
            b["true_prospective"] += 1
        elif o["provenance"] == "BACKFILLED":
            b["backfilled"] += 1
        else:
            b["other"] += 1
    return {
        "available": True,
        "n_observations": len(obs),
        "n_true_prospective": sum(1 for o in obs if o["provenance"] == "TRUE_PROSPECTIVE"),
        "n_backfilled": sum(1 for o in obs if o["provenance"] == "BACKFILLED"),
        "latest_signal_date": max((o["signal_date"] for o in obs), default=None),
        "by_date": [{"date": k, **v} for k, v in sorted(by_date.items())],
        "provenance_counts": {k: sum(1 for o in obs if o["provenance"] == k) for k in sorted({o["provenance"] for o in obs})},
    }


def build_dashboard_data(paper_store: PaperStore, store: Any, *, mode: str = "FORWARD_PAPER", as_of: str | None = None) -> dict[str, Any]:
    data = MarketData(store)
    latest = data.latest_dates()
    accounts = paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")
    today = as_of
    if today is None:
        r = paper_store.fetchall("SELECT MAX(trading_date) AS d FROM nav_history")
        today = r[0]["d"] if r and r[0]["d"] else None
    benchmark_navs: dict[str, float | None] = {}
    benchmark_source = "authoritative_recomputed"
    try:
        if today:
            b2 = paper_store.fetchall("SELECT trading_date, nav FROM nav_history WHERE account_id='B002' AND trading_date<=? ORDER BY trading_date", (today,))
        else:
            b2 = paper_store.fetchall("SELECT trading_date, nav FROM nav_history WHERE account_id='B002' ORDER BY trading_date")
        b2_acc = paper_store.fetchone("SELECT inception_date FROM accounts WHERE account_id='B002'")
        b2_inc = (b2_acc or {}).get("inception_date") or (str(b2[0]["trading_date"])[:10] if b2 else None)
        if b2 and b2_inc:
            from quantlab.paper.benchmark import benchmark_cumulative_nav

            for x in b2:
                d = str(x["trading_date"])[:10]
                resolved = benchmark_cumulative_nav(
                    data, account_id="B002", strategy_id="csi500_index", inception_date=b2_inc, target_date=d,
                )
                benchmark_navs[d] = float(resolved["nav"]) if resolved.get("status") == "READY" and resolved.get("nav") is not None else None
    except Exception:  # noqa: BLE001
        benchmark_navs = {}
        benchmark_source = "unavailable"
    if not benchmark_navs:
        benchmark_source = "unavailable"
    acc_list = []
    for a in accounts:
        aid = a["account_id"]
        hist = paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (aid,))
        positions = paper_store.fetchall("SELECT * FROM positions WHERE account_id=? AND total_quantity>0 ORDER BY market_value DESC", (aid,))
        today_row = hist[-1] if hist and hist[-1]["trading_date"] == today else (hist[-1] if hist else None)
        today_trades = paper_store.fetchall("SELECT * FROM trades WHERE account_id=? AND trading_date=?", (aid, today)) if today else []
        orders_today = paper_store.fetchall("SELECT * FROM orders WHERE account_id=? AND trading_date=?", (aid, today)) if today else []
        open_orders = paper_store.fetchall("SELECT * FROM orders WHERE account_id=? AND status IN ('CREATED','VALIDATED','SUBMITTED','PARTIALLY_FILLED','DEFERRED') ORDER BY trading_date DESC LIMIT 50", (aid,))
        risk_rows = paper_store.fetchall("SELECT * FROM risk_snapshots WHERE account_id=? ORDER BY trading_date DESC LIMIT 1", (aid,))
        risk = json.loads(risk_rows[0]["payload_json"]).get("metrics", {}) if risk_rows else {}
        alerts = paper_store.fetchall("SELECT * FROM risk_alerts WHERE account_id=? ORDER BY trading_date DESC LIMIT 20", (aid,))
        attribution_rows = paper_store.fetchall("SELECT * FROM attribution WHERE account_id=? ORDER BY trading_date DESC LIMIT 1", (aid,))
        attribution = json.loads(attribution_rows[0]["payload_json"]) if attribution_rows else {}
        init = fnum(a["initial_capital"], 1.0)
        auth_nav_map: dict[str, dict[str, Any]] = {}
        if a.get("account_type") != "PAPER" and hist:
            try:
                from quantlab.paper.benchmark import benchmark_cumulative_nav

                inc_d = a.get("inception_date") or str(hist[0]["trading_date"])[:10]
                for h in hist:
                    hd = str(h["trading_date"])[:10]
                    rr = benchmark_cumulative_nav(data, account_id=aid, strategy_id=a["strategy_id"], inception_date=inc_d, target_date=hd)
                    if rr.get("status") == "READY" and rr.get("nav") is not None:
                        auth_nav_map[hd] = rr
            except Exception:  # noqa: BLE001
                auth_nav_map = {}
        navs = [float(auth_nav_map[str(h["trading_date"])[:10]]["nav"]) if str(h["trading_date"])[:10] in auth_nav_map else fnum(h["nav"]) for h in hist]
        peak = 0.0
        mdd = 0.0
        for n in navs:
            peak = max(peak, n)
            if peak > 0:
                mdd = min(mdd, n / peak - 1.0)
        today_key = str(today_row["trading_date"])[:10] if today_row else None
        if today_key and today_key in auth_nav_map:
            nav = float(auth_nav_map[today_key]["nav"])
            eq = round(init * nav, 2)
            daily_ret = float(auth_nav_map[today_key].get("daily_return") or 0.0)
        else:
            eq = fnum(today_row["total_equity"]) if today_row else fnum(a["total_equity"])
            nav = fnum(today_row["nav"]) if today_row else fnum(a["nav"])
            daily_ret = fnum(today_row["daily_return"]) if today_row else None
        cum_ret = (nav - 1.0) if today_row else None
        bench_nav = benchmark_navs.get(today) if today else None
        rel_nav = (nav / bench_nav) if (today_row and bench_nav and bench_nav > 0) else None
        fee_total = sum(fnum(t["commission"]) + fnum(t["stamp_duty"]) + fnum(t["transfer_fee"]) + fnum(t["impact_cost"]) for t in paper_store.fetchall("SELECT * FROM trades WHERE account_id=?", (aid,)))
        n_positions = len(positions)
        cash_ratio = ((fnum(today_row["available_cash"]) + fnum(today_row["frozen_cash"]) + fnum(today_row["unsettled_cash"])) / eq) if (today_row and eq > 0) else None
        acc_list.append({
            "account_id": aid, "strategy_id": a["strategy_id"], "strategy_version": a["strategy_version"],
            "account_type": a["account_type"], "name": a["name"], "status": a["status"],
            "initial_capital": init, "total_equity": eq, "nav": nav, "daily_return": daily_ret,
            "cumulative_return": cum_ret, "relative_nav": rel_nav, "max_drawdown": mdd if today_row else None,
            "available_cash": fnum(a["available_cash"]), "market_value": fnum(a["market_value"]),
            "n_positions": n_positions, "cash_ratio": cash_ratio, "total_cost": fee_total,
            "realized_pnl": fnum(a["realized_pnl"]), "unrealized_pnl": fnum(a["unrealized_pnl"]),
            "risk_status": "ALERT" if alerts else ("OK" if risk else "N/A"),
            "n_alerts": len(alerts), "alerts": alerts, "risk": risk,
            "positions": [
                {"symbol": p["symbol"], "quantity": int(p["total_quantity"]), "available": int(p["available_quantity"]),
                 "avg_cost": fnum(p["average_cost"]), "last_price": fnum(p["last_price"]),
                 "market_value": fnum(p["market_value"]), "weight": fnum(p["actual_weight"]),
                 "target_weight": fnum(p["target_weight"]), "unrealized_pnl": fnum(p["unrealized_pnl"]),
                 "valuation_status": p["valuation_status"], "suspension_status": p["suspension_status"],
                 "delisting_status": p["delisting_status"], "stale_days": int(p["stale_days"])}
                for p in positions
            ],
            "nav_history": [
                {"date": h["trading_date"], "nav": (float(auth_nav_map[str(h["trading_date"])[:10]]["nav"]) if str(h["trading_date"])[:10] in auth_nav_map else fnum(h["nav"])),
                 "equity": (round(init * float(auth_nav_map[str(h["trading_date"])[:10]]["nav"]), 2) if str(h["trading_date"])[:10] in auth_nav_map else fnum(h["total_equity"])),
                 "daily_return": (float(auth_nav_map[str(h["trading_date"])[:10]].get("daily_return") or 0.0) if str(h["trading_date"])[:10] in auth_nav_map else fnum(h["daily_return"])),
                 "drawdown": fnum(h["drawdown"]),
                 "benchmark_nav": benchmark_navs.get(str(h["trading_date"])[:10]),
                 "cash_ratio": ((fnum(h["available_cash"]) + fnum(h["frozen_cash"]) + fnum(h["unsettled_cash"])) / fnum(h["total_equity"], 1.0)) if fnum(h["total_equity"]) > 0 else 0.0}
                for h in hist
            ],
            "today_trades": [
                {"trade_id": t["trade_id"], "symbol": t["symbol"], "side": t["side"], "quantity": int(t["quantity"]),
                 "price": fnum(t["price"]), "notional": fnum(t["notional"]), "commission": fnum(t["commission"]),
                 "stamp_duty": fnum(t["stamp_duty"]), "transfer_fee": fnum(t["transfer_fee"]),
                 "slippage": fnum(t["slippage_cost"]), "model": t["broker_model"]}
                for t in today_trades
            ],
            "open_orders": [
                {"order_id": o["order_id"], "symbol": o["symbol"], "side": o["side"],
                 "requested": int(o["requested_quantity"]), "filled": int(o["filled_quantity"]),
                 "remaining": int(o["remaining_quantity"]), "status": o["status"], "reject_reason": o["reject_reason"]}
                for o in open_orders
            ],
            "today_orders": len(orders_today),
            "today_rejected": sum(1 for o in orders_today if o["status"] == "REJECTED"),
            "attribution": {
                "daily_pnl": attribution.get("actual_daily_pnl"),
                "components": attribution.get("components", {}),
                "top_contributors": attribution.get("top_contributors", []),
                "top_detractors": attribution.get("top_detractors", []),
                "anomalies": attribution.get("anomalies", []),
            },
            "signal_source": (paper_store.fetchone("SELECT source, prediction_id, frozen_at FROM paper_predictions WHERE strategy_id=? ORDER BY target_execution_date DESC LIMIT 1", (a["strategy_id"],)) or {}),
        })
    alerts_all = paper_store.fetchall("SELECT * FROM risk_alerts ORDER BY trading_date DESC, account_id, rule_id LIMIT 200")
    day_orders = paper_store.fetchall("SELECT * FROM orders WHERE trading_date=?", (today,)) if today else []
    latest_run = paper_store.fetchall("SELECT * FROM daily_runs WHERE mode=? ORDER BY run_date DESC LIMIT 1", (mode,))
    steps = paper_store.fetchall("SELECT step_no, step_name, status, reason FROM run_steps WHERE run_id=? ORDER BY step_no", (latest_run[0]["run_id"],)) if latest_run else []
    forward = _forward_summary(Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite")
    # industry allocation aggregate across paper accounts (by latest position industry)
    try:
        ind: dict[str, float] = {}
        for acc in acc_list:
            if acc["account_type"] != "PAPER":
                continue
            for p in acc["positions"]:
                ind_name = data.industry(p["symbol"], parse_day(today) or dt.date.today()) or "UNKNOWN" if today else "UNKNOWN"
                ind[ind_name] = ind.get(ind_name, 0.0) + p["market_value"]
        industry_allocation = ind
    except Exception:  # noqa: BLE001
        industry_allocation = {}
    # ---- Phase 7.1 overview / operations panels (read-only summaries; no holdings in overview)
    steps_map = {int(s["step_no"]): s for s in steps}
    integrity_info: dict[str, Any] = {}
    try:
        integrity_info = (json.loads(steps_map.get(11, {}).get("outputs_json") or "{}").get("integrity") or {})
    except Exception:  # noqa: BLE001
        integrity_info = {}
    if not integrity_info and today:
        # Older pipeline runs (before integrated independent reconciliation) have no integrity block:
        # derive the read-only view for dashboard display; original run_steps rows are never rewritten.
        try:
            from quantlab.paper.reconciliation import reconcile_paper_store

            rr = reconcile_paper_store(paper_store, data, date=today)
            paper_rows = [x for x in (rr.get("results") or []) if x.get("account_type") == "PAPER"]
            bench_rows = [x for x in (rr.get("results") or []) if x.get("account_type") != "PAPER"]
            integrity_info = {
                "level": rr.get("level"), "accounting_ok": bool(paper_rows and all(x.get("level") != "ERROR" for x in paper_rows)),
                "benchmark_ok": bool(all(x.get("level") != "ERROR" for x in bench_rows)),
                "excess_publishable": bool(rr.get("excess_publishable")), "blocked_accounts": [],
                "errors": rr.get("errors") or [], "warnings": rr.get("warnings") or [],
                "derived_read_only": True, "note": "derived read-only from independent reconciliation; original step11 row predates integrated gate",
            }
        except Exception:  # noqa: BLE001
            integrity_info = {}
    expected_day = today or latest.get("stock_bars")
    readiness_status = None
    missing_count = None
    data_readiness_detail = {}
    try:
        from quantlab.operations.readiness import assess_readiness

        if expected_day:
            rd = assess_readiness(store, parse_day(expected_day) or dt.date.fromisoformat(str(expected_day)[:10]))
            readiness_status = rd.get("overall_status")
            data_readiness_detail = {k: v.get("readiness_status") for k, v in rd.get("datasets", {}).items()}
            missing_count = sum(len(v.get("missing_symbols") or []) for v in rd.get("datasets", {}).values())
    except Exception:  # noqa: BLE001
        pass
    next_pred_rows = paper_store.fetchall("SELECT target_execution_date, COUNT(*) c FROM paper_predictions WHERE target_execution_date>? GROUP BY 1 ORDER BY 1 ASC LIMIT 1", ((today or "0000-01-01"),))
    if not next_pred_rows:
        next_pred_rows = paper_store.fetchall("SELECT target_execution_date, COUNT(*) c FROM paper_predictions WHERE target_execution_date>=? GROUP BY 1 ORDER BY 1 DESC LIMIT 1", ((today or "0000-01-01"),))
    next_pred_date = str(next_pred_rows[0]["target_execution_date"])[:10] if next_pred_rows else None
    next_pred_count = int(next_pred_rows[0]["c"]) if next_pred_rows else 0
    manifest_path = (paper_store.path.parent / "freeze" / mode / f"{next_pred_date}.json") if next_pred_date else None
    manifest_written = bool(manifest_path and manifest_path.exists())
    waiting_steps = [{"step_no": s["step_no"], "step_name": s["step_name"], "status": s["status"], "reason": s.get("reason")} for s in steps if str(s["status"]).startswith("WAITING")]
    blocked_accs = [a["account_id"] for a in accounts if a["status"] == "RECONCILIATION_BLOCKED"]
    pending_accs = [a["account_id"] for a in accounts if a["status"] == "PENDING_START"]
    critical_alerts = [a for a in alerts_all if str(a.get("severity") or "").upper() == "CRITICAL"]
    recon_failures = len(blocked_accs) + (1 if steps_map.get(11, {}).get("status") in ("COMPLETED_WITH_ERRORS", "FAILED") else 0)
    run_status = latest_run[0]["status"] if latest_run else None
    if blocked_accs or steps_map.get(11, {}).get("status") == "COMPLETED_WITH_ERRORS":
        overall_state = "BLOCKED"
    elif run_status == "FAILED":
        overall_state = "FAILED"
    elif (run_status and str(run_status).startswith("WAITING")) or (readiness_status in ("WAITING_FOR_PROVIDER",)):
        overall_state = "WAITING"
    elif run_status in ("COMPLETED_WITH_WARNINGS", "COMPLETED_WITH_ERRORS") or readiness_status in ("PARTIAL", "DEGRADED", "STALE") or critical_alerts:
        overall_state = "DEGRADED"
    elif run_status in ("COMPLETED", "NO_TRADING_DAY"):
        overall_state = "HEALTHY"
    else:
        overall_state = "WAITING"
    overview = {
        "data_classification": mode,
        "today_normal": {"status": overall_state, "ok": overall_state == "HEALTHY", "detail": f"latest run {run_status or 'none'} · data readiness {readiness_status or 'unknown'}"},
        "data_up_to": {"stock_bars_latest": latest.get("stock_bars"), "index_bars_latest": latest.get("index_bars"), "calendar_latest": latest.get("trade_calendar"), "latest_trading_day": today, "readiness_status": readiness_status, "missing_count": missing_count, "datasets": data_readiness_detail},
        "trading_settlement_done": {"execution_step": steps_map.get(7, {}).get("status"), "settlement_step": steps_map.get(9, {}).get("status"), "reconciliation_step": steps_map.get(11, {}).get("status"), "done": (steps_map.get(7, {}).get("status") == "COMPLETED" and steps_map.get(9, {}).get("status") == "COMPLETED")},
        "next_predictions_generated": {"next_target_date": next_pred_date, "n_predictions": next_pred_count, "manifest_written": manifest_written},
        "waiting_tasks": {"n_waiting_steps": len(waiting_steps), "waiting_steps": waiting_steps, "pending_accounts": pending_accs, "latest_run_status": run_status},
        "critical_alerts": {"n_critical": len(critical_alerts), "n_total": len(alerts_all), "critical": [{"account_id": a.get("account_id"), "rule_id": a.get("rule_id"), "severity": a.get("severity"), "message": a.get("message")} for a in critical_alerts[:10]]},
        "reconciliation_failures": {"n_failed": recon_failures, "blocked_accounts": blocked_accs, "reconciliation_step_status": steps_map.get(11, {}).get("status"), "integrity_level": integrity_info.get("level"), "accounting_ok": integrity_info.get("accounting_ok"), "benchmark_ok": integrity_info.get("benchmark_ok"), "excess_publishable": integrity_info.get("excess_publishable"), "reasons": [f"{e.get('account_id')}:{e.get('code')}" for e in (integrity_info.get("errors") or [])[:8]]},
    }
    scheduler_info: dict[str, Any] = {"available": False}
    try:
        from quantlab.paper.scheduler import (
            lock_status,
            plist_install_path,
            read_heartbeat,
            read_log_tail,
        )

        scheduler_info = {
            "available": True, "lock": lock_status(store), "heartbeat": read_heartbeat(store),
            "plist_installed": plist_install_path().exists(), "times_cst": ["16:30", "17:00", "17:30", "18:00", "19:00", "20:00"],
            "updated_here": bool(read_log_tail(store, lines=3)), "note": "read-only status; no timer installed by dashboard",
        }
    except Exception as exc:  # noqa: BLE001
        scheduler_info = {"available": False, "error": type(exc).__name__}
    backup_info: dict[str, Any] = {"available": False}
    bdir_root = Path(store.settings.artifacts_dir) / "backups"
    if bdir_root.exists():
        bdirs = [p for p in bdir_root.iterdir() if p.is_dir()]
        if bdirs:
            latest_b = max(bdirs, key=lambda p: p.stat().st_mtime)
            bm = latest_b / "manifest.json"
            backup_info = {"available": True, "latest_backup_id": latest_b.name, "has_manifest": bm.exists(), "mtime": iso_ts(dt.datetime.fromtimestamp(latest_b.stat().st_mtime, tz=dt.UTC))}
            if bm.exists():
                try:
                    mf = json.loads(bm.read_text(encoding="utf-8"))
                    backup_info.update({"created_at": mf.get("created_at"), "verified": (mf.get("verification") or {}).get("ok"), "n_files": len(mf.get("files", []))})
                except Exception:  # noqa: BLE001
                    pass
    parity_info: dict[str, Any] = {"available": False, "status": "NOT_RUN"}
    proot = Path(store.settings.artifacts_dir) / "parity"
    if proot.exists():
        results = sorted(proot.rglob("parity_result.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if results:
            try:
                pr = json.loads(results[0].read_text(encoding="utf-8"))
                parity_info = {"available": True, "status": "IDENTICAL" if pr.get("overall_identical") else "DIVERGENT", "overall_identical": pr.get("overall_identical"), "first_divergence_date": pr.get("first_divergence_date"), "first_divergence_stage": pr.get("first_divergence_stage"), "dates_compared": pr.get("dates_compared"), "parity_ratio": pr.get("parity_ratio")}
            except Exception:  # noqa: BLE001
                pass
    broker_execution = {
        "broker_model_note": "LOCAL SIMULATION ONLY — no broker, no real orders, no real money",
        "n_orders_today": len(day_orders), "n_filled_today": sum(1 for o in day_orders if o["status"] == "FILLED"),
        "n_rejected_today": sum(1 for o in day_orders if o["status"] == "REJECTED"),
        "n_deferred_today": sum(1 for o in day_orders if o["status"] == "DEFERRED"),
        "n_trades_today": sum(len(a["today_trades"]) for a in acc_list),
        "fees_today_cny": round(sum(t["commission"] + t["stamp_duty"] + t["transfer_fee"] for a in acc_list for t in a["today_trades"]), 2),
        "slippage_today_cny": round(sum(t["slippage"] for a in acc_list for t in a["today_trades"]), 2),
    }
    reconciliation = {
        "status_counts": {s: sum(1 for a in accounts if a["status"] == s) for s in sorted({a["status"] for a in accounts})},
        "blocked_accounts": blocked_accs, "pending_accounts": pending_accs,
        "step_status": steps_map.get(11, {}).get("status"), "n_failures": recon_failures,
        "integrity": integrity_info,
        "integrity_level": integrity_info.get("level"),
        "accounting_ok": integrity_info.get("accounting_ok"),
        "benchmark_ok": integrity_info.get("benchmark_ok"),
        "excess_publishable": integrity_info.get("excess_publishable"),
        "integrity_reasons": [
            f"{e.get('account_id')}:{e.get('code')}:{e.get('message') or e.get('field')}"
            for e in (integrity_info.get("errors") or [])[:10]
        ],
        "integrity_warnings": sorted({str(w.get("code")) for w in (integrity_info.get("warnings") or []) if w.get("code")}),
    }
    return {
        "schema": "quantlab.paper_dashboard_data.v1",
        "generated_at": iso_ts(),
        "mode": mode,
        "benchmark_nav_source": benchmark_source,
        "demo_tag": mode == "HISTORICAL_REPLAY",
        "overview": overview,
        "data_freshness": {"stock_bars_latest": latest.get("stock_bars"), "index_bars_latest": latest.get("index_bars"), "calendar_latest": latest.get("trade_calendar"), "latest_trading_day": today, "readiness_status": readiness_status, "missing_count": missing_count, "datasets": data_readiness_detail},
        "pipeline_timeline": [{"step_no": s["step_no"], "step_name": s["step_name"], "status": s["status"], "reason": s.get("reason"), "elapsed_s": s.get("elapsed_s") if "elapsed_s" in s else None} for s in steps],
        "forward_timeline": forward.get("by_date", []),
        "broker_execution": broker_execution,
        "reconciliation": reconciliation,
        "scheduler": scheduler_info,
        "backup": backup_info,
        "execution_parity": parity_info,
        "latest_trading_date": today,
        "latest_quote_date": latest.get("stock_bars"),
        "latest_index_date": latest.get("index_bars"),
        "data_completeness": {
            "stock_bars_latest": latest.get("stock_bars"),
            "index_bars_latest": latest.get("index_bars"),
            "calendar_latest": latest.get("trade_calendar"),
            "lag_days_vs_latest_trading_date": None,
            "fresh": bool(latest.get("stock_bars") and today and latest["stock_bars"] >= today),
        },
        "latest_run": latest_run[0] if latest_run else None,
        "run_steps": steps,
        "accounts": acc_list,
        "n_paper_accounts": sum(1 for a in acc_list if a["account_type"] == "PAPER"),
        "filled_orders_total": sum(1 for a in acc_list for _ in a["today_trades"]),
        "n_filled_orders_today": sum(1 for o in day_orders if o["status"] == "FILLED"),
        "n_partial_orders_today": sum(1 for o in day_orders if o["status"] == "PARTIALLY_FILLED"),
        "n_rejected_orders_today": sum(1 for o in day_orders if o["status"] == "REJECTED"),
        "n_risk_alerts": len(alerts_all),
        "alerts": alerts_all,
        "industry_allocation": industry_allocation,
        "forward": forward,
        "has_real_trading_data": bool(today and any(a["nav_history"] for a in acc_list)),
    }


def render_dashboard_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    demo = data.get("demo_tag")
    demo_banner = (
        '<div class="demo-banner">DEMO — HISTORICAL REPLAY (not forward performance, not true prospective evidence)</div>'
        if demo else ""
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QuantLab Paper Trading Dashboard</title>
<style>
:root {{
  --bg:#f4f6fb; --panel:#ffffff; --ink:#0f172a; --muted:#64748b; --line:#e2e8f0;
  --brand:#0b2a4a; --brand2:#0e7490; --accent:#2563eb; --up:#16a34a; --down:#dc2626; --warn:#d97706;
  --chip:#eef2ff; --shadow:0 2px 10px rgba(15,23,42,.06);
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  background:var(--bg); color:var(--ink); font-size:13px; line-height:1.45; }}
header.top {{ background:linear-gradient(135deg,#0b2a4a,#0e4f6e); color:#fff; padding:18px 24px 16px; }}
header.top .row {{ display:flex; justify-content:space-between; align-items:flex-end; gap:16px; flex-wrap:wrap; max-width:1760px; margin:0 auto; }}
header.top h1 {{ margin:0; font-size:20px; letter-spacing:.3px; font-weight:650; }}
header.top .sub {{ color:#c7d7e6; font-size:12px; margin-top:3px; }}
.badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; background:rgba(255,255,255,.14); color:#e2eef8; margin-left:6px; }}
.demo-banner {{ background:#b45309; color:#fff; padding:7px 24px; font-weight:650; text-align:center; letter-spacing:.4px; }}
main {{ max-width:1760px; margin:0 auto; padding:16px 20px 40px; }}
.grid-kpi {{ display:grid; grid-template-columns:repeat(8, minmax(0,1fr)); gap:10px; margin-bottom:14px; }}
.kpi {{ background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:10px 12px; box-shadow:var(--shadow); min-width:0; }}
.kpi .k {{ color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.35px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.kpi .v {{ font-size:15px; font-weight:700; margin-top:3px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-variant-numeric:tabular-nums; }}
.kpi .s {{ font-size:11px; color:var(--muted); margin-top:1px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.panel {{ background:var(--panel); border:1px solid var(--line); border-radius:12px; box-shadow:var(--shadow); padding:14px 16px; margin-bottom:14px; min-width:0; }}
.panel h2 {{ margin:0 0 10px; font-size:14px; font-weight:650; color:var(--brand); display:flex; align-items:center; gap:8px; }}
.panel h2 .tag {{ font-size:11px; font-weight:500; color:var(--muted); }}
.row2 {{ display:grid; grid-template-columns:1.45fr 1fr; gap:14px; }}
.row2-eq {{ display:grid; grid-template-columns:1fr 1fr; gap:14px; }}
.row3 {{ display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:14px; }}
table {{ width:100%; border-collapse:collapse; font-size:12px; font-variant-numeric:tabular-nums; }}
th {{ text-align:right; color:var(--muted); font-weight:600; border-bottom:1px solid var(--line); padding:5px 6px; white-space:nowrap; background:#f8fafc; position:sticky; top:0; font-size:11px; }}
th:first-child, td:first-child {{ text-align:left; }}
td {{ text-align:right; padding:5px 6px; border-bottom:1px solid #f1f5f9; white-space:nowrap; font-size:11.5px; overflow:hidden; text-overflow:ellipsis; }}
tr:hover td {{ background:#f8fbff; }}
td.wrap {{ white-space:normal; min-width:120px; }}
.table-wrap {{ overflow-x:auto; max-height:420px; overflow-y:auto; border:1px solid var(--line); border-radius:8px; }}
.table-wrap.run-table table {{ table-layout:fixed; width:100%; }}
.table-wrap.run-table td.wrap {{ white-space:normal; word-break:break-word; max-width:none; }}
.num.up {{ color:var(--up); }} .num.down {{ color:var(--down); }}
.pill {{ display:inline-block; padding:1px 7px; border-radius:999px; font-size:11px; font-weight:600; background:var(--chip); color:#3730a3; }}
.pill.ok {{ background:#dcfce7; color:#166534; }} .pill.warn {{ background:#fef3c7; color:#92400e; }} .pill.bad {{ background:#fee2e2; color:#991b1b; }} .pill.muted {{ background:#f1f5f9; color:#475569; }}
.chart {{ width:100%; height:230px; display:block; }}
.chart.tall {{ height:270px; }}
.chart-empty {{ display:flex; align-items:center; justify-content:center; height:200px; color:var(--muted); background:#f8fafc; border:1px dashed var(--line); border-radius:8px; font-size:12px; }}
.legend {{ display:flex; flex-wrap:wrap; gap:10px; margin-top:6px; font-size:11px; color:var(--muted); }}
.legend span i {{ display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:4px; vertical-align:middle; }}
.acct-row {{ cursor:pointer; }}
.acct-row.active td {{ background:#eaf3ff !important; }}
.detail-grid {{ display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:10px; margin-bottom:10px; }}
.mini {{ background:#f8fafc; border:1px solid var(--line); border-radius:8px; padding:8px 10px; }}
.mini .k {{ color:var(--muted); font-size:11px; }} .mini .v {{ font-weight:650; font-size:14px; margin-top:2px; font-variant-numeric:tabular-nums; }}
.empty-state {{ text-align:center; padding:44px 20px; color:var(--muted); }}
.empty-state h3 {{ color:var(--ink); margin:0 0 8px; }}
.small {{ font-size:11px; color:var(--muted); }}
.alert-list {{ max-height:220px; overflow:auto; }}
.alert-item {{ border-left:3px solid var(--warn); background:#fffbeb; padding:7px 10px; border-radius:6px; margin-bottom:6px; font-size:12px; }}
.alert-item.CRITICAL {{ border-left-color:var(--down); background:#fef2f2; }}
.overview-grid {{ display:grid; grid-template-columns:repeat(7, minmax(0,1fr)); gap:10px; }}
.ov-card {{ border:1px solid var(--line); border-radius:10px; padding:10px 12px; background:#f8fafc; min-width:0; }}
.ov-card .q {{ font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.3px; }}
.ov-card .a {{ font-size:13px; font-weight:700; margin-top:4px; }}
.ov-card .d {{ font-size:11px; color:var(--muted); margin-top:3px; word-break:break-word; }}
.tabs {{ display:flex; gap:6px; flex-wrap:wrap; margin-bottom:8px; }}
.tab {{ border:1px solid var(--line); background:#fff; border-radius:8px; padding:4px 10px; cursor:pointer; font-size:12px; }}
.tab.active {{ background:var(--brand); color:#fff; border-color:var(--brand); }}
select {{ border:1px solid var(--line); border-radius:8px; padding:5px 8px; background:#fff; font-size:12px; }}
@media (max-width:1500px) {{ .grid-kpi {{ grid-template-columns:repeat(4, minmax(0,1fr)); }} }}
@media (max-width:1100px) {{ .row2, .row2-eq, .row3 {{ grid-template-columns:1fr; }} .grid-kpi {{ grid-template-columns:repeat(2, minmax(0,1fr)); }} .detail-grid {{ grid-template-columns:repeat(2, minmax(0,1fr)); }} }}
@media print {{ .table-wrap {{ max-height:none; overflow:visible; }} }}
</style>
</head>
<body>
<header class="top">
  <div class="row">
    <div>
      <h1>QuantLab 模拟盘 / Paper Trading Dashboard <span class="badge">LOCAL SIMULATION ONLY</span><span class="badge" id="modeBadge"></span></h1>
      <div class="sub">Latest trading date: <b id="latestTradeDate">—</b> · Latest quote date: <b id="latestQuoteDate">—</b> · Generated: <span id="generatedAt"></span></div>
    </div>
    <div class="sub">No broker · No real orders · No real money · Offline self-contained HTML</div>
  </div>
</header>
{demo_banner}
<main>
  <div id="emptyAll" class="panel empty-state" style="display:none">
    <h3>No real paper trading data yet</h3>
    <p>This dashboard only renders real artifacts. Initialize accounts, freeze the protocol and run the daily pipeline to populate it.</p>
    <p class="small">No fabricated returns are ever used to fill the formal dashboard.</p>
  </div>
  <div id="content">
    <div class="panel" id="overviewPanel">
      <h2>Daily Overview <span class="tag">first screen: is today normal?</span></h2>
      <div class="overview-grid" id="overviewGrid"></div>
    </div>
    <div class="row3">
      <div class="panel"><h2>Pipeline Timeline <span class="tag">latest daily run</span></h2><div id="pipelineTimeline" class="small"></div></div>
      <div class="panel"><h2>Data Freshness</h2><div id="dataFreshness" class="small"></div></div>
      <div class="panel"><h2>Forward Observation Timeline <span class="tag">TRUE_PROSPECTIVE vs BACKFILLED</span></h2><div id="forwardTimeline" class="small"></div></div>
    </div>
    <div class="row3">
      <div class="panel"><h2>Broker Execution <span class="tag">local simulation only</span></h2><div id="brokerExec" class="small"></div></div>
      <div class="panel"><h2>Account Reconciliation</h2><div id="reconcilePanel" class="small"></div></div>
      <div class="panel"><h2>Scheduler Status <span class="tag">read-only; no timer installed</span></h2><div id="schedulerPanel" class="small"></div></div>
    </div>
    <div class="row3">
      <div class="panel"><h2>Backup Status</h2><div id="backupPanel" class="small"></div></div>
      <div class="panel"><h2>Execution Parity <span class="tag">L1..L10</span></h2><div id="parityPanel" class="small"></div></div>
      <div class="panel"><h2>Risk Alerts <span class="tag">critical first</span></h2><div id="overviewAlerts" class="alert-list"></div></div>
    </div>
    <div class="grid-kpi" id="kpis"></div>
    <div class="panel">
      <h2>Strategy accounts <span class="tag">click a row for single-account detail</span></h2>
      <div class="table-wrap" style="max-height:340px">
        <table id="accountsTable" style="table-layout:fixed;width:100%"><colgroup><col style="width:27%"><col style="width:8.5%"><col style="width:9.5%"><col style="width:7.5%"><col style="width:8.5%"><col style="width:7.5%"><col style="width:7.5%"><col style="width:5.5%"><col style="width:6.5%"><col style="width:6.5%"><col style="width:5.5%"></colgroup><thead><tr>
          <th>Account / Strategy</th><th>Initial</th><th>Equity</th><th>Today</th><th>Cumulative</th><th>Rel NAV</th><th>MDD</th><th>Pos</th><th>Cash %</th><th>Cost</th><th>Risk</th>
        </tr></thead><tbody></tbody></table>
      </div>
      <div class="small" style="margin-top:8px">Relative NAV = account NAV / CSI 500 benchmark NAV (B002). Report separate Track A signal observation vs Track B continuous paper account.</div>
    </div>
    <div class="row2">
      <div class="panel">
        <h2>Today run status <span class="tag" id="runDateTag"></span></h2>
        <div id="runStatus"></div>
      </div>
      <div class="panel">
        <h2>Data completeness</h2>
        <div id="dataCompleteness" class="small"></div>
      </div>
    </div>
    <div class="row2">
      <div class="panel">
        <h2>Cumulative NAV <span class="tag">paper accounts vs benchmarks</span></h2>
        <div id="chartNav"></div>
      </div>
      <div class="panel">
        <h2>Relative NAV vs CSI 500 <span class="tag">account / 000905 benchmark</span></h2>
        <div id="chartRelNav"></div>
      </div>
    </div>
    <div class="row3">
      <div class="panel"><h2>Daily returns</h2><div id="chartDailyRet"></div></div>
      <div class="panel"><h2>Drawdown</h2><div id="chartDrawdown"></div></div>
      <div class="panel"><h2>Strategy comparison <span class="tag">cumulative</span></h2><div id="chartCompare"></div></div>
    </div>
    <div class="row3">
      <div class="panel"><h2>Industry allocation</h2><div id="chartIndustry"></div></div>
      <div class="panel"><h2>Cash utilization</h2><div id="chartCash"></div></div>
      <div class="panel"><h2>Turnover &amp; cost</h2><div id="chartCost"></div></div>
    </div>
    <div class="row2">
      <div class="panel"><h2>Stock contribution <span class="tag">latest attribution day</span></h2><div id="chartContrib"></div></div>
      <div class="panel"><h2>Forward sample accumulation <span class="tag">TRUE_PROSPECTIVE vs BACKFILLED</span></h2><div id="chartForward"></div></div>
    </div>
    <div class="row2">
      <div class="panel">
        <h2>Risk exposure <span class="tag">latest risk snapshot per account</span></h2>
        <div id="chartRisk"></div>
      </div>
      <div class="panel">
        <h2>Risk alerts</h2>
        <div class="alert-list" id="alertsList"></div>
      </div>
    </div>
    <div class="panel" id="accountDetailPanel">
      <h2>Single account detail <span class="tag" id="detailTitle"></span></h2>
      <div class="tabs" id="accountTabs"></div>
      <div class="detail-grid" id="detailMini"></div>
      <div class="row2-eq">
        <div>
          <h2 style="font-size:13px">Positions</h2>
          <div class="table-wrap" style="max-height:300px"><table id="posTable"><thead><tr><th>Symbol</th><th>Qty</th><th>Avail</th><th>Avg Cost</th><th>Last</th><th>MV</th><th>Weight</th><th>Target</th><th>Unreal PnL</th><th>Val Status</th><th>Susp</th></tr></thead><tbody></tbody></table></div>
        </div>
        <div>
          <h2 style="font-size:13px">Today's fills / pending orders</h2>
          <div class="table-wrap" style="max-height:150px"><table id="fillsTable"><thead><tr><th>Trade</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Price</th><th>Fee</th><th>Slippage</th></tr></thead><tbody></tbody></table></div>
          <h2 style="font-size:13px;margin-top:10px">Pending / deferred orders</h2>
          <div class="table-wrap" style="max-height:130px"><table id="ordersTable"><thead><tr><th>Order</th><th>Symbol</th><th>Side</th><th>Req</th><th>Filled</th><th>Remaining</th><th>Status</th><th>Reason</th></tr></thead><tbody></tbody></table></div>
        </div>
      </div>
      <div class="row2-eq" style="margin-top:12px">
        <div><h2 style="font-size:13px">NAV history</h2><div id="detailNavChart"></div></div>
        <div><h2 style="font-size:13px">Attribution &amp; anomalies</h2><div id="detailAttribution"></div></div>
      </div>
    </div>
  </div>
</main>
<script>
const DATA = {payload};
const fmt = (x, d=2) => (x===null || x===undefined || isNaN(x)) ? '—' : Number(x).toLocaleString('en-US', {{minimumFractionDigits:d, maximumFractionDigits:d}});
const pct = (x, d=2) => (x===null || x===undefined || isNaN(x)) ? '—' : (x*100).toFixed(d) + '%';
const cls = x => x>0 ? 'up' : (x<0 ? 'down' : '');
const esc = s => String(s===null||s===undefined?'':s).replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[c]);
const COLORS = ['#2563eb','#0e7490','#16a34a','#d97706','#7c3aed','#db2777','#0891b2','#65a30d','#475569','#b45309'];
function el(id){{ return document.getElementById(id); }}

function renderKPIs() {{
  const d = DATA;
  const cards = [
    ['Latest trade date', d.latest_trading_date || '—', d.mode],
    ['Latest quote date', d.latest_quote_date || '—', 'index: ' + (d.latest_index_date||'—')],
    ['Today run status', d.latest_run ? d.latest_run.status : 'NO RUN', d.latest_run ? d.latest_run.run_date : ''],
    ['Data completeness', d.data_completeness.fresh ? 'FRESH' : 'STALE', 'stock ' + (d.data_completeness.stock_bars_latest||'—')],
    ['Active paper accounts', String(d.n_paper_accounts), d.accounts.length + ' total incl. benchmarks'],
    ['Real forward records', String(d.forward.n_true_prospective), 'TRUE_PROSPECTIVE / ' + d.forward.n_observations + ' obs'],
    ['Filled orders today', String(d.n_filled_orders_today), d.n_partial_orders_today + ' partial'],
    ['Rejected / alerts', String(d.n_rejected_orders_today) + ' / ' + String(d.n_risk_alerts), 'orders rejected / risk alerts'],
  ];
  el('kpis').innerHTML = cards.map(c => `<div class="kpi"><div class="k">${{esc(c[0])}}</div><div class="v">${{esc(c[1])}}</div><div class="s">${{esc(c[2])}}</div></div>`).join('');
}}

function renderAccounts() {{
  const tb = document.querySelector('#accountsTable tbody');
  tb.innerHTML = DATA.accounts.map(a => `<tr class="acct-row" data-id="${{esc(a.account_id)}}">
    <td><b>${{esc(a.account_id)}}</b> · ${{esc(a.strategy_id)}} <span class="small">v${{esc(a.strategy_version)}} · ${{esc(a.account_type)}}</span></td>
    <td>${{fmt(a.initial_capital,0)}}</td>
    <td>${{fmt(a.total_equity,2)}}</td>
    <td class="num ${{cls(a.daily_return)}}">${{pct(a.daily_return)}}</td>
    <td class="num ${{cls(a.cumulative_return)}}">${{pct(a.cumulative_return)}}</td>
    <td>${{a.relative_nav===null?'—':fmt(a.relative_nav,4)}}</td>
    <td class="num ${{a.max_drawdown<0?'down':''}}">${{pct(a.max_drawdown)}}</td>
    <td>${{a.n_positions}}</td>
    <td>${{pct(a.cash_ratio)}}</td>
    <td>${{fmt(a.total_cost,2)}}</td>
    <td><span class="pill ${{a.risk_status==='ALERT'?'warn':(a.risk_status==='OK'?'ok':'muted')}}">${{esc(a.risk_status)}}</span></td></tr>`).join('');
  tb.querySelectorAll('tr').forEach(tr => tr.addEventListener('click', () => selectAccount(tr.dataset.id)));
}}

function renderRunStatus() {{
  const r = DATA.latest_run;
  if (!r) {{ el('runStatus').innerHTML = '<div class="chart-empty">No daily run yet</div>'; return; }}
  el('runDateTag').textContent = r.run_date + ' · ' + r.mode;
  el('runStatus').innerHTML = `<div class="small" style="margin-bottom:6px">run_id: <b>${{esc(r.run_id)}}</b> · status: <span class="pill ${{r.status==='COMPLETED'?'ok':(r.status.includes('WAIT')||r.status.includes('WARN')?'warn':'muted')}}">${{esc(r.status)}}</span> · data_version: ${{esc((r.data_version||'').slice(0,18))}}</div>` +
    '<div class="table-wrap run-table" style="max-height:200px"><table style="table-layout:fixed;width:100%"><colgroup><col style="width:8%"><col style="width:28%"><col style="width:22%"><col style="width:42%"></colgroup><thead><tr><th>#</th><th style="text-align:left">Step</th><th>Status</th><th style="text-align:left">Reason</th></tr></thead><tbody>' +
    DATA.run_steps.map(s => `<tr><td>${{s.step_no}}</td><td style="text-align:left">${{esc(s.step_name)}}</td><td><span class="pill ${{s.status==='COMPLETED'?'ok':(s.status.includes('WAITING')||s.status.includes('WARN')?'warn':'muted')}}">${{esc(s.status)}}</span></td><td class="wrap" style="text-align:left">${{esc(s.reason||'')}}</td></tr>`).join('') + '</tbody></table></div>';
}}

function renderDataCompleteness() {{
  const c = DATA.data_completeness; const f = DATA.forward;
  el('dataCompleteness').innerHTML = `<div><b>stock_bars:</b> ${{esc(c.stock_bars_latest||'—')}} · <b>index_bars:</b> ${{esc(c.index_bars_latest||'—')}} · <b>calendar:</b> ${{esc(c.calendar_latest||'—')}}</div>
    <div style="margin-top:4px"><b>Forward ledger:</b> ${{f.available?'available':'missing'}} · TRUE_PROSPECTIVE ${{f.n_true_prospective||0}} · BACKFILLED ${{f.n_backfilled||0}} · latest signal ${{esc(f.latest_signal_date||'—')}}</div>
    <div style="margin-top:4px" class="small">Exchange close ≠ local data availability; freshness is checked against warehouse data dates.</div>`;
}}

function svgOpen(w,h){{ return `<svg class="chart" viewBox="0 0 ${{w}} ${{h}}" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">`; }}
function axes(w,h,pad,minV,maxV,nX,labels) {{
  let g='';
  for(let i=0;i<=4;i++){{
    const y=pad.t+(h-pad.t-pad.b)*i/4; const v=maxV-(maxV-minV)*i/4;
    g+=`<line x1="${{pad.l}}" y1="${{y}}" x2="${{w-pad.r}}" y2="${{y}}" stroke="#e2e8f0" stroke-width="1"/>`;
    g+=`<text x="${{pad.l-6}}" y="${{y+3}}" text-anchor="end" font-size="9" fill="#64748b">${{Number(v).toFixed(3)}}</text>`;
  }}
  return g;
}}
function lineChart(series, labels, opts) {{
  const w=680,h=opts&&opts.h?opts.h:230,pad={{l:52,r:14,t:14,b:26}};
  const all = series.flatMap(s=>s.values.filter(v=>v!==null&&v!==undefined&&!isNaN(v)));
  if(!all.length) return null;
  let minV=Math.min(...all),maxV=Math.max(...all);
  if(minV===maxV){{minV-=0.01;maxV+=0.01;}}
  const padV=(maxV-minV)*0.08;
  if (minV >= 0) {{ minV = Math.max(0, minV - padV * 0.0); }} else {{ minV -= padV; }}
  maxV += padV;
  const n=Math.max(labels.length-1,1);
  const X=i=>pad.l+(w-pad.l-pad.r)*i/n;
  const Y=v=>pad.t+(h-pad.t-pad.b)*(1-(v-minV)/(maxV-minV));
  let g=svgOpen(w,h)+axes(w,h,pad,minV,maxV,series.length,labels);
  series.forEach((s,si)=>{{
    const pts=s.values.map((v,i)=> v===null||v===undefined||isNaN(v)?null:`${{X(i).toFixed(1)}},${{Y(v).toFixed(1)}}`).filter(Boolean).join(' ');
    if(pts) g+=`<polyline points="${{pts}}" fill="none" stroke="${{s.color||COLORS[si%COLORS.length]}}" stroke-width="${{s.width||1.8}}"/>`;
  }});
  const step=Math.max(1,Math.ceil(labels.length/7));
  labels.forEach((l,i)=>{{ if(i%step===0||i===labels.length-1) g+=`<text x="${{X(i)}}" y="${{h-8}}" text-anchor="middle" font-size="9" fill="#64748b">${{esc(l)}}</text>`; }});
  g+='</svg>';
  const legend = series.length>1 ? '<div class="legend">'+series.map((s,si)=>`<span><i style="background:${{s.color||COLORS[si%COLORS.length]}}"></i>${{esc(s.name)}}</span>`).join('')+'</div>' : '';
  return g+legend;
}}
function barChart(items, opts) {{
  const w=680,h=opts&&opts.h?opts.h:230,pad={{l:52,r:14,t:14,b:34}};
  if(!items.length) return null;
  const vals=items.map(i=>i.value); let minV=Math.min(0,...vals),maxV=Math.max(0,...vals);
  if(minV===maxV){{minV-=1;maxV+=1;}}
  const n=items.length; const bw=(w-pad.l-pad.r)/n*0.68;
  const Y=v=>pad.t+(h-pad.t-pad.b)*(1-(v-minV)/(maxV-minV));
  let g=svgOpen(w,h);
  for(let i=0;i<=4;i++){{const y=pad.t+(h-pad.t-pad.b)*i/4; const v=maxV-(maxV-minV)*i/4; g+=`<line x1="${{pad.l}}" y1="${{y}}" x2="${{w-pad.r}}" y2="${{y}}" stroke="#e2e8f0"/><text x="${{pad.l-6}}" y="${{y+3}}" text-anchor="end" font-size="9" fill="#64748b">${{Number(v).toFixed(2)}}</text>`;}}
  const zero=Y(0);
  items.forEach((it,i)=>{{
    const x=pad.l+(w-pad.l-pad.r)*(i+0.5)/n - bw/2;
    const y=Y(it.value); const top=Math.min(y,zero), hh=Math.max(Math.abs(y-zero),1);
    g+=`<rect x="${{x.toFixed(1)}}" y="${{top.toFixed(1)}}" width="${{bw.toFixed(1)}}" height="${{hh.toFixed(1)}}" rx="2" fill="${{it.color||(it.value>=0?'#16a34a':'#dc2626')}}"/>`;
    g+=`<text x="${{(x+bw/2).toFixed(1)}}" y="${{h-14}}" text-anchor="middle" font-size="9" fill="#475569" transform="rotate(-18 ${{(x+bw/2).toFixed(1)}} ${{h-14}})">${{esc(it.label)}}</text>`;
  }});
  g+=`<line x1="${{pad.l}}" y1="${{zero}}" x2="${{w-pad.r}}" y2="${{zero}}" stroke="#94a3b8"/></svg>`;
  return g;
}}
function hBarChart(items, opts) {{
  if(!items.length) return null;
  const w=680,rowH=24,pad={{l:110,r:50,t:8,b:8}}; const h=Math.max(80,pad.t+pad.b+items.length*rowH);
  const vals=items.map(i=>Math.abs(i.value)); const maxV=Math.max(...vals,1e-9);
  let g=svgOpen(w,h);
  items.forEach((it,i)=>{{
    const y=pad.t+i*rowH; const bw=(w-pad.l-pad.r)*Math.abs(it.value)/maxV;
    const x=it.value>=0?pad.l:pad.l;
    g+=`<text x="${{pad.l-8}}" y="${{y+15}}" text-anchor="end" font-size="10" fill="#334155">${{esc(it.label)}}</text>`;
    g+=`<rect x="${{x}}" y="${{y+4}}" width="${{Math.max(bw,1).toFixed(1)}}" height="14" rx="2" fill="${{it.color||(it.value>=0?'#2563eb':'#dc2626')}}"/>`;
    g+=`<text x="${{(x+bw+5).toFixed(1)}}" y="${{y+15}}" font-size="9" fill="#475569">${{fmt(it.value,2)}}</text>`;
  }});
  return g+'</svg>';
}}
function renderCharts() {{
  const accs = DATA.accounts;
  const paper = accs.filter(a=>a.account_type==='PAPER' && a.nav_history.length);
  const all = accs.filter(a=>a.nav_history.length);
  const dates = Array.from(new Set(all.flatMap(a=>a.nav_history.map(h=>h.date)))).sort();
  // cumulative NAV
  if (dates.length && all.length) {{
    const series = all.map((a,i)=>({{name:a.account_id+' '+a.strategy_id,color:COLORS[i%COLORS.length],values:dates.map(d=>{{const h=a.nav_history.find(x=>x.date===d); return h?h.nav:null;}})}}));
    el('chartNav').innerHTML = lineChart(series, dates.map(d=>d.slice(5))) || '<div class="chart-empty">No NAV data</div>';
  }} else el('chartNav').innerHTML = '<div class="chart-empty">No NAV history yet — run the daily pipeline after the first trading day</div>';
  // relative NAV
  const relSeries = paper.map((a,i)=>({{name:a.account_id,color:COLORS[i%COLORS.length],values:a.nav_history.map(h=> h.benchmark_nav && h.benchmark_nav>0 ? h.nav/h.benchmark_nav : null)}}));
  if (paper.length && relSeries.some(s=>s.values.some(v=>v!==null))) {{
    const relDates = paper[0].nav_history.map(h=>h.date);
    el('chartRelNav').innerHTML = lineChart(relSeries, relDates.map(d=>d.slice(5))) || '<div class="chart-empty">No relative data</div>';
  }} else el('chartRelNav').innerHTML = '<div class="chart-empty">No benchmark-relative data yet</div>';
  // daily returns / drawdown (average across paper accounts or B002 base)
  const base = paper[0] || all[0];
  if (base) {{
    const dts = base.nav_history.map(h=>h.date);
    el('chartDailyRet').innerHTML = barChart(base.nav_history.map(h=>({{label:h.date.slice(5), value:h.daily_return}})), {{h:210}}) || '<div class="chart-empty">No daily returns</div>';
    const ddSeries=[{{name:base.account_id+' drawdown', color:'#dc2626', values: base.nav_history.map(h=>h.drawdown)}}];
    el('chartDrawdown').innerHTML = lineChart(ddSeries, dts.map(d=>d.slice(5)), {{h:210}}) || '<div class="chart-empty">No drawdown</div>';
  }} else {{ el('chartDailyRet').innerHTML='<div class="chart-empty">No data</div>'; el('chartDrawdown').innerHTML='<div class="chart-empty">No data</div>'; }}
  // strategy comparison
  const cmp = paper.map(a=>({{label:a.account_id, value:a.cumulative_return}}));
  el('chartCompare').innerHTML = cmp.length ? barChart(cmp,{{h:210}}) : '<div class="chart-empty">No strategy returns yet</div>';
  // industry allocation horizontal bars
  const ind = Object.entries(DATA.industry_allocation||{{}}).sort((a,b)=>b[1]-a[1]).slice(0,10).map(([k,v])=>({{label:k.length>16?k.slice(0,15)+'…':k, value:v}}));
  el('chartIndustry').innerHTML = ind.length ? hBarChart(ind,{{}}) : '<div class="chart-empty">No positions / industry data yet</div>';
  // cash utilization
  if (base) {{
    el('chartCash').innerHTML = lineChart([{{name:'cash ratio', color:'#0e7490', values: base.nav_history.map(h=>h.cash_ratio)}}], base.nav_history.map(h=>h.date.slice(5)), {{h:210}}) || '<div class="chart-empty">No cash data</div>';
  }} else el('chartCash').innerHTML='<div class="chart-empty">No data</div>';
  // turnover & cost
  if (base) {{
    const trs = (DATA.accounts||[]).flatMap(a=>a.today_trades||[]);
    const totalFee = trs.reduce((s,t)=>s+t.commission+t.stamp_duty+t.transfer_fee,0);
    const totalSlip = trs.reduce((s,t)=>s+t.slippage,0);
    el('chartCost').innerHTML = barChart([{{label:'commission+tax', value:totalFee, color:'#d97706'}}, {{label:'slippage', value:totalSlip, color:'#b45309'}}],{{h:210}});
  }} else el('chartCost').innerHTML='<div class="chart-empty">No data</div>';
  // stock contribution
  const contrib = (DATA.accounts||[]).flatMap(a=>({{aid:a.account_id, ...(a.attribution.top_contributors||[])[0]}})).filter(x=>x.symbol).slice(0,8).map(x=>({{label:x.aid+' '+x.symbol, value:x.contribution}}));
  el('chartContrib').innerHTML = contrib.length ? hBarChart(contrib,{{}}) : '<div class="chart-empty">No attribution yet (requires at least 2 marked days)</div>';
  // forward accumulation
  const f = DATA.forward;
  if (f.available && f.by_date.length) {{
    const fdates = f.by_date.map(x=>x.date);
    el('chartForward').innerHTML = lineChart([
      {{name:'TRUE_PROSPECTIVE', color:'#16a34a', values: f.by_date.map(x=>x.true_prospective)}},
      {{name:'BACKFILLED', color:'#94a3b8', values: f.by_date.map(x=>x.backfilled)}},
    ], fdates.map(d=>d.slice(5)), {{h:220}}) || '<div class="chart-empty">No forward data</div>';
  }} else el('chartForward').innerHTML = '<div class="chart-empty">No forward ledger data</div>';
  // risk exposure: stacked simple bars per paper account using latest risk snapshot
  const ritems = paper.map(a=>({{label:a.account_id+' gross', value:(a.risk.gross_exposure||0)}})).concat(paper.map(a=>({{label:a.account_id+' stale', value:(a.risk.stale_valuation_ratio||0), color:'#d97706'}})));
  el('chartRisk').innerHTML = ritems.length ? barChart(ritems,{{h:200}}) : '<div class="chart-empty">No risk snapshots yet</div>';
}}

function renderAlerts() {{
  const al = DATA.alerts || [];
  el('alertsList').innerHTML = al.length ? al.slice(0,30).map(a=>`<div class="alert-item ${{esc(a.severity)}}"><b>${{esc(a.severity)}}</b> · ${{esc(a.account_id)}} · ${{esc(a.rule_id)}} · ${{esc(a.message)}}</div>`).join('') : '<div class="chart-empty" style="height:120px">No risk alerts</div>';
}}

let selectedAccountId = null;
function selectAccount(id) {{
  selectedAccountId = id;
  document.querySelectorAll('.acct-row').forEach(tr=>tr.classList.toggle('active', tr.dataset.id===id));
  renderDetail();
}}
function renderAccountTabs() {{
  el('accountTabs').innerHTML = DATA.accounts.map(a=>`<button class="tab ${{a.account_id===selectedAccountId?'active':''}}" data-id="${{esc(a.account_id)}}">${{esc(a.account_id)}} · ${{esc(a.strategy_id)}}</button>`).join('');
  el('accountTabs').querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>selectAccount(b.dataset.id)));
}}
function renderDetail() {{
  renderAccountTabs();
  const a = DATA.accounts.find(x=>x.account_id===selectedAccountId);
  if (!a) {{ el('detailMini').innerHTML=''; return; }}
  el('detailTitle').textContent = a.account_id + ' · ' + a.strategy_id + ' v' + a.strategy_version + ' · source: ' + ((a.signal_source||{{}}).source || '—');
  el('detailMini').innerHTML = [
    ['Total equity', fmt(a.total_equity,2)], ['NAV', fmt(a.nav,6)], ['Today return', pct(a.daily_return)], ['Cumulative', pct(a.cumulative_return)],
    ['Available cash', fmt(a.available_cash,2)],
    ['Realized PnL', fmt(a.realized_pnl,2)], ['Unrealized PnL', fmt(a.unrealized_pnl,2)], ['Total cost', fmt(a.total_cost,2)],
    ['Max drawdown', pct(a.max_drawdown)], ['Positions', String(a.n_positions)], ['Cash ratio', pct(a.cash_ratio)], ['Risk status', a.risk_status],
  ].map(([k,v])=>`<div class="mini"><div class="k">${{esc(k)}}</div><div class="v">${{esc(v)}}</div></div>`).join('');
  // positions
  document.querySelector('#posTable tbody').innerHTML = a.positions.map(p=>`<tr>
    <td>${{esc(p.symbol)}}</td><td>${{p.quantity}}</td><td>${{p.available}}</td><td>${{fmt(p.avg_cost,4)}}</td><td>${{fmt(p.last_price,4)}}</td>
    <td>${{fmt(p.market_value,2)}}</td><td>${{pct(p.weight)}}</td><td>${{pct(p.target_weight)}}</td><td class="num ${{cls(p.unrealized_pnl)}}">${{fmt(p.unrealized_pnl,2)}}</td>
    <td><span class="pill ${{p.valuation_status==='LIVE_PRICE'?'ok':'warn'}}">${{esc(p.valuation_status)}}</span></td><td>${{esc(p.suspension_status)}}</td></tr>`).join('') || '<tr><td colspan="11" class="small">No positions</td></tr>';
  document.querySelector('#fillsTable tbody').innerHTML = a.today_trades.map(t=>`<tr><td>${{esc(t.trade_id.slice(-10))}}</td><td>${{esc(t.symbol)}}</td><td>${{esc(t.side)}}</td><td>${{t.quantity}}</td><td>${{fmt(t.price,4)}}</td><td>${{fmt(t.commission+t.stamp_duty+t.transfer_fee,2)}}</td><td>${{fmt(t.slippage,2)}}</td></tr>`).join('') || '<tr><td colspan="7" class="small">No fills today</td></tr>';
  document.querySelector('#ordersTable tbody').innerHTML = a.open_orders.map(o=>`<tr><td>${{esc(o.order_id.slice(-8))}}</td><td>${{esc(o.symbol)}}</td><td>${{esc(o.side)}}</td><td>${{o.requested}}</td><td>${{o.filled}}</td><td>${{o.remaining}}</td><td>${{esc(o.status)}}</td><td>${{esc(o.reject_reason||'')}}</td></tr>`).join('') || '<tr><td colspan="8" class="small">No pending orders</td></tr>';
  // detail nav chart
  if (a.nav_history.length) {{
    el('detailNavChart').innerHTML = lineChart([{{name:'NAV', color:'#2563eb', values:a.nav_history.map(h=>h.nav)}}], a.nav_history.map(h=>h.date.slice(5)), {{h:200}});
  }} else el('detailNavChart').innerHTML='<div class="chart-empty">No NAV history</div>';
  const attr = a.attribution || {{}};
  const comps = attr.components || {{}};
  el('detailAttribution').innerHTML = `<div class="table-wrap" style="max-height:150px"><table><thead><tr><th>Component</th><th>Value</th></tr></thead><tbody>` +
    Object.entries(comps).map(([k,v])=>`<tr><td>${{esc(k)}}</td><td class="${{cls(v)}}">${{fmt(v,2)}}</td></tr>`).join('') + '</tbody></table></div>' +
    `<div class="small" style="margin-top:6px"><b>Anomalies:</b> ${{(attr.anomalies||[]).length ? esc((attr.anomalies||[]).slice(0,6).join('; ')) : 'none'}}</div>` +
    `<div class="small" style="margin-top:4px"><b>Risk:</b> vol ${{a.risk.rolling_vol_20d_annualized===undefined||a.risk.rolling_vol_20d_annualized===null?'N/A ('+esc(a.risk.rolling_vol_status||'INSUFFICIENT_HISTORY')+')':fmt(a.risk.rolling_vol_20d_annualized,4)}} · gross ${{pct(a.risk.gross_exposure)}} · stale ${{pct(a.risk.stale_valuation_ratio)}}</div>`;
}}

function renderOverview() {{
  const o = DATA.overview || {{}};
  const tone = st => st === 'HEALTHY' ? 'ok' : (st === 'DEGRADED' ? 'warn' : (st === 'BLOCKED' || st === 'FAILED' ? 'bad' : 'muted'));
  const cards = [
    ['Today normal?', (o.today_normal||{{}}).status || 'UNKNOWN', (o.today_normal||{{}}).detail || '', tone((o.today_normal||{{}}).status)],
    ['Data up to', (o.data_up_to||{{}}).stock_bars_latest || '—', 'index ' + ((o.data_up_to||{{}}).index_bars_latest || '—') + ' · readiness ' + ((o.data_up_to||{{}}).readiness_status || '—') + ' · missing ' + ((o.data_up_to||{{}}).missing_count===null||(o.data_up_to||{{}}).missing_count===undefined?'—':(o.data_up_to||{{}}).missing_count), 'muted'],
    ['Trading & settlement', ((o.trading_settlement_done||{{}}).done ? 'DONE' : 'PENDING'), 'exec ' + ((o.trading_settlement_done||{{}}).execution_step || '—') + ' · settle ' + ((o.trading_settlement_done||{{}}).settlement_step || '—'), (o.trading_settlement_done||{{}}).done ? 'ok' : 'warn'],
    ['Next predictions', String((o.next_predictions_generated||{{}}).n_predictions ?? 0), 'target ' + ((o.next_predictions_generated||{{}}).next_target_date || '—') + ' · manifest ' + ((o.next_predictions_generated||{{}}).manifest_written ? 'written' : 'missing'), (o.next_predictions_generated||{{}}).n_predictions ? 'ok' : 'muted'],
    ['Waiting tasks', String((o.waiting_tasks||{{}}).n_waiting_steps ?? 0), 'pending accounts ' + (((o.waiting_tasks||{{}}).pending_accounts||[]).length), ((o.waiting_tasks||{{}}).n_waiting_steps ? 'warn' : 'ok')],
    ['Critical alerts', String((o.critical_alerts||{{}}).n_critical ?? 0), 'total alerts ' + ((o.critical_alerts||{{}}).n_total ?? 0), ((o.critical_alerts||{{}}).n_critical ? 'bad' : 'ok')],
    ['Reconciliation', (o.reconciliation_failures||{{}}).integrity_level || (String((o.reconciliation_failures||{{}}).n_failed ?? 0) + ' failures'), 'step ' + ((o.reconciliation_failures||{{}}).reconciliation_step_status || '—') + ' · accounting ' + ((o.reconciliation_failures||{{}}).accounting_ok===false?'FAIL':((o.reconciliation_failures||{{}}).accounting_ok?'ok':'—')) + ' · benchmark ' + ((o.reconciliation_failures||{{}}).benchmark_ok===false?'FAIL':((o.reconciliation_failures||{{}}).benchmark_ok?'ok':'—')) + ' · excess ' + ((o.reconciliation_failures||{{}}).excess_publishable===false?'SUPPRESSED':((o.reconciliation_failures||{{}}).excess_publishable?'publishable':'—')), ((o.reconciliation_failures||{{}}).integrity_level==='ERROR'||(o.reconciliation_failures||{{}}).n_failed ? 'bad' : (((o.reconciliation_failures||{{}}).integrity_level==='WARNING'||(o.reconciliation_failures||{{}}).integrity_level==='UNAVAILABLE') ? 'warn' : 'ok'))],
  ];
  el('overviewGrid').innerHTML = cards.map(c => `<div class="ov-card"><div class="q">${{esc(c[0])}}</div><div class="a"><span class="pill ${{c[3]}}">${{esc(c[1])}}</span></div><div class="d">${{esc(c[2])}}</div></div>`).join('');
}}
function renderOpsPanels() {{
  const ov = DATA.overview || {{}};
  const pt = DATA.pipeline_timeline || [];
  el('pipelineTimeline').innerHTML = pt.length ? '<div class="table-wrap" style="max-height:220px"><table><thead><tr><th>#</th><th style="text-align:left">Step</th><th>Status</th><th>Seconds</th><th style="text-align:left">Reason</th></tr></thead><tbody>' + pt.map(s => `<tr><td>${{s.step_no}}</td><td style="text-align:left">${{esc(s.step_name)}}</td><td><span class="pill ${{s.status==='COMPLETED'?'ok':(String(s.status).includes('WAIT')||String(s.status).includes('WARN')?'warn':'muted')}}">${{esc(s.status)}}</span></td><td>${{s.elapsed_s===null||s.elapsed_s===undefined?'—':fmt(s.elapsed_s,2)}}</td><td class="wrap" style="text-align:left">${{esc(s.reason||'')}}</td></tr>`).join('') + '</tbody></table></div>' : '<div class="chart-empty" style="height:120px">No pipeline run yet</div>';
  const df = DATA.data_freshness || {{}};
  el('dataFreshness').innerHTML = `<div><b>stock_bars:</b> ${{esc(df.stock_bars_latest||'—')}}</div><div><b>index_bars:</b> ${{esc(df.index_bars_latest||'—')}}</div><div><b>calendar:</b> ${{esc(df.calendar_latest||'—')}}</div><div><b>expected trading day:</b> ${{esc(df.latest_trading_day||'—')}}</div><div><b>readiness:</b> ${{esc(df.readiness_status||'unknown')}} · missing ${{df.missing_count===null||df.missing_count===undefined?'—':df.missing_count}}</div><div class="small" style="margin-top:4px">Datasets: ${{esc(JSON.stringify(df.datasets||{{}}))}}</div>`;
  const ft = DATA.forward_timeline || [];
  el('forwardTimeline').innerHTML = ft.length ? '<div class="table-wrap" style="max-height:180px"><table><thead><tr><th>Signal date</th><th>TRUE_PROSPECTIVE</th><th>BACKFILLED</th><th>Other</th></tr></thead><tbody>' + ft.map(x => `<tr><td>${{esc(x.date)}}</td><td>${{x.true_prospective}}</td><td>${{x.backfilled}}</td><td>${{x.other}}</td></tr>`).join('') + '</tbody></table></div>' : '<div class="chart-empty" style="height:120px">No forward observations yet</div>';
  const be = DATA.broker_execution || {{}};
  el('brokerExec').innerHTML = `<div class="small" style="margin-bottom:4px">${{esc(be.broker_model_note||'')}}</div><div>Orders today: <b>${{be.n_orders_today ?? 0}}</b> · filled <b>${{be.n_filled_today ?? 0}}</b> · rejected <b>${{be.n_rejected_today ?? 0}}</b> · deferred <b>${{be.n_deferred_today ?? 0}}</b></div><div>Trades today: <b>${{be.n_trades_today ?? 0}}</b> · fees ${{fmt(be.fees_today_cny||0,2)}} · slippage ${{fmt(be.slippage_today_cny||0,2)}}</div>`;
  const rc = DATA.reconciliation || {{}};
  el('reconcilePanel').innerHTML = `<div>Step status: <b>${{esc(rc.step_status||'—')}}</b> · failures <b>${{rc.n_failures ?? 0}}</b> · integrity <b>${{esc(rc.integrity_level||'—')}}</b></div><div>Accounting: ${{rc.accounting_ok===true?'OK':(rc.accounting_ok===false?'FAIL':'—')}} · Benchmark: ${{rc.benchmark_ok===true?'OK':(rc.benchmark_ok===false?'FAIL':'—')}} · Excess: ${{rc.excess_publishable===true?'publishable':(rc.excess_publishable===false?'SUPPRESSED':'—')}}</div><div>Accounts: ${{esc(JSON.stringify(rc.status_counts||{{}}))}}</div><div>Blocked: ${{esc((rc.blocked_accounts||[]).join(', ')||'none')}}</div><div>Pending start: ${{esc((rc.pending_accounts||[]).join(', ')||'none')}}</div>${{(rc.integrity_reasons||[]).length ? '<div>Reasons: '+esc((rc.integrity_reasons||[]).join('; '))+'</div>' : ''}}${{(rc.integrity_warnings||[]).length ? '<div>Warnings: '+esc((rc.integrity_warnings||[]).join(', '))+'</div>' : ''}}`;
  const sc = DATA.scheduler || {{}};
  el('schedulerPanel').innerHTML = sc.available ? `<div>Lock: ${{(sc.lock||{{}}).locked ? 'HELD' : 'free'}} · plist installed: ${{sc.plist_installed ? 'yes' : 'no'}}</div><div>Times CST: ${{esc((sc.times_cst||[]).join(', '))}}</div><div>Heartbeat: ${{sc.heartbeat ? esc((sc.heartbeat.status||'') + ' ' + (sc.heartbeat.time_cst||'')) : 'none'}}</div><div class="small" style="margin-top:4px">${{esc(sc.note||'')}}</div>` : '<div class="chart-empty" style="height:120px">Scheduler status unavailable</div>';
  const bk = DATA.backup || {{}};
  el('backupPanel').innerHTML = bk.available ? `<div>Latest backup: <b>${{esc(bk.latest_backup_id)}}</b></div><div>Manifest: ${{bk.has_manifest ? 'present' : 'missing'}} · verified: ${{bk.verified===true?'yes':(bk.verified===false?'no':'—')}} · files ${{bk.n_files ?? '—'}}</div><div class="small">Created: ${{esc(bk.created_at || bk.mtime || '—')}}</div>` : '<div class="chart-empty" style="height:120px">No backups recorded yet — use `quantlab backup create`</div>';
  const pa = DATA.execution_parity || {{}};
  el('parityPanel').innerHTML = pa.available ? `<div>Status: <span class="pill ${{pa.status==='IDENTICAL'?'ok':'warn'}}">${{esc(pa.status)}}</span> · dates compared ${{pa.dates_compared ?? '—'}} · ratio ${{pa.parity_ratio===null||pa.parity_ratio===undefined?'—':fmt(pa.parity_ratio,4)}}</div><div>First divergence: ${{esc(pa.first_divergence_date||'none')}} · ${{esc(pa.first_divergence_stage||'none')}}</div>` : '<div class="chart-empty" style="height:120px">No parity run recorded yet — use `quantlab parity run`</div>';
  const allA = (DATA.alerts || []);
  const crit = allA.filter(a => String(a.severity||'').toUpperCase() === 'CRITICAL');
  const shown = crit.concat(allA.filter(a => String(a.severity||'').toUpperCase() !== 'CRITICAL')).slice(0, 30);
  el('overviewAlerts').innerHTML = shown.length ? shown.map(a => `<div class="alert-item ${{esc(a.severity)}}"><b>${{esc(a.severity)}}</b> · ${{esc(a.account_id)}} · ${{esc(a.rule_id)}} · ${{esc(a.message)}}</div>`).join('') : '<div class="chart-empty" style="height:120px">No risk alerts</div>';
}}
function init() {{
  el('modeBadge').textContent = DATA.mode;
  el('latestTradeDate').textContent = DATA.latest_trading_date || '—';
  el('latestQuoteDate').textContent = DATA.latest_quote_date || '—';
  el('generatedAt').textContent = DATA.generated_at;
  renderOverview(); renderOpsPanels();
  if (!DATA.accounts.length) {{
    el('content').style.display='none'; el('emptyAll').style.display='block'; return;
  }}
  renderKPIs(); renderAccounts(); renderRunStatus(); renderDataCompleteness(); renderCharts(); renderAlerts();
  if (!DATA.has_real_trading_data) {{
    el('emptyAll').style.display='block';
    el('emptyAll').querySelector('h3').textContent = 'Paper accounts initialized — no marked trading day yet';
    el('emptyAll').querySelector('p').textContent = 'Accounts exist but no NAV history has been recorded yet. Run the daily pipeline on the first legal trading day.';
  }}
  selectedAccountId = (DATA.accounts.find(a=>a.account_type==='PAPER')||DATA.accounts[0]).account_id;
  renderDetail();
}}
init();
</script>
</body></html>"""


def generate_dashboard(paper_store: PaperStore, store: Any, *, mode: str = "FORWARD_PAPER", output_path: Path | str | None = None, as_of: str | None = None) -> dict[str, Any]:
    data = build_dashboard_data(paper_store, store, mode=mode, as_of=as_of)
    html = render_dashboard_html(data)
    out = Path(output_path) if output_path else (Path(store.settings.artifacts_dir) / "paper" / "reports" / f"dashboard_{mode.lower()}.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(out, html)
    return {"html": str(out), "n_accounts": len(data["accounts"]), "has_real_trading_data": data["has_real_trading_data"], "mode": mode, "bytes": len(html.encode("utf-8"))}


__all__ = ["build_dashboard_data", "render_dashboard_html", "generate_dashboard", "iso_ts"]
