"""Research memory & daily digest: local Markdown + JSON answering 14 daily questions."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.util import D, fnum, iso_ts, parse_day


def _pct(x: float | None, digits: int = 2) -> str:
    if x is None:
        return "N/A"
    return f"{x * 100:.{digits}f}%"


def build_digest(paper_store: PaperStore, data: MarketData, trading_date: str, *, mode: str = "FORWARD_PAPER") -> dict[str, Any]:
    day = parse_day(trading_date)
    latest = data.latest_dates()
    accounts = paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")
    preds_next = paper_store.fetchall(
        "SELECT * FROM paper_predictions WHERE target_execution_date=? ORDER BY strategy_id",
        ((data.next_trading_day(day) or day).isoformat(),),
    )
    preds_today = paper_store.fetchall(
        "SELECT * FROM paper_predictions WHERE target_execution_date=? ORDER BY strategy_id", (trading_date,)
    )
    orders_today = paper_store.fetchall("SELECT * FROM orders WHERE trading_date=? ORDER BY account_id, order_id", (trading_date,))
    trades_today = paper_store.fetchall("SELECT * FROM trades WHERE trading_date=? ORDER BY account_id, trade_id", (trading_date,))
    buys = [t for t in trades_today if t["side"] == "BUY"]
    sells = [t for t in trades_today if t["side"] == "SELL"]
    unfilled = [o for o in orders_today if int(o["remaining_quantity"]) > 0 and o["status"] not in ("FILLED",)]
    nav_rows = paper_store.fetchall("SELECT * FROM nav_history WHERE trading_date=? ORDER BY account_id", (trading_date,))
    day_returns = {r["account_id"]: fnum(r["daily_return"]) for r in nav_rows}
    bench_return = None
    bench_status = "UNAVAILABLE"
    bench_source = None
    b002_acc = paper_store.fetchone("SELECT inception_date FROM accounts WHERE account_id='B002'")
    if b002_acc is not None:
        try:
            from quantlab.paper.benchmark import READY as _BM_READY
            from quantlab.paper.benchmark import benchmark_cumulative_nav

            authority = benchmark_cumulative_nav(
                data, account_id="B002", strategy_id="csi500_index",
                inception_date=b002_acc.get("inception_date") or trading_date, target_date=day,
            )
            bench_status = str(authority.get("status") or "UNAVAILABLE")
            bench_source = authority.get("source")
            if bench_status == _BM_READY and authority.get("daily_return") is not None:
                bench_return = fnum(authority.get("daily_return"))
        except Exception as exc:  # noqa: BLE001
            bench_status = f"UNAVAILABLE_{type(exc).__name__}"
            bench_source = "derived_benchmark_v2_failed"
    # Never use stored B002 nav_history.daily_return (placeholder-contaminated on 12-30).
    paper_returns = {k: v for k, v in day_returns.items() if k.startswith("P")}
    winners = sorted(paper_returns.items(), key=lambda kv: kv[1], reverse=True)[:3]
    losers = sorted(paper_returns.items(), key=lambda kv: kv[1])[:3]
    attribution_rows = paper_store.fetchall(
        "SELECT account_id, payload_json FROM attribution WHERE trading_date=?", (trading_date,)
    )
    top_contrib: list[dict[str, Any]] = []
    for r in attribution_rows:
        try:
            p = json.loads(r["payload_json"])
            for c in p.get("top_contributors", []):
                top_contrib.append({"account_id": r["account_id"], **c})
            for c in p.get("top_detractors", []):
                top_contrib.append({"account_id": r["account_id"], "detractor": True, **c})
        except Exception:  # noqa: BLE001
            pass
    top_contrib = sorted(top_contrib, key=lambda x: fnum(x.get("contribution")), reverse=True)
    alerts = paper_store.fetchall("SELECT * FROM risk_alerts WHERE trading_date=? ORDER BY account_id, rule_id", (trading_date,))
    anomalies: list[str] = []
    for a in alerts:
        anomalies.append(f"RISK {a['account_id']} {a['rule_id']}: {a['message']}")
    for acct in accounts:
        if acct["status"] == "RECONCILIATION_BLOCKED":
            anomalies.append(f"{acct['account_id']} is RECONCILIATION_BLOCKED")
    for o in orders_today:
        if o["status"] == "REJECTED" or o["status"] == "DEFERRED":
            anomalies.append(f"order {o['order_id']} {o['account_id']} {o['side']} {o['symbol']} {o['status']} reason={o['reject_reason']}")
    for pos in paper_store.fetchall("SELECT * FROM positions WHERE valuation_status IN ('STALE_PRICE','MISSING_PRICE')"):
        anomalies.append(f"stale valuation {pos['account_id']} {pos['symbol']} days={pos['stale_days']}")
    data_stale = []
    if not latest.get("stock_bars") or str(latest.get("stock_bars")) < trading_date:
        data_stale.append(f"stock_bars latest {latest.get('stock_bars')} < {trading_date}")
    if not latest.get("index_bars") or str(latest.get("index_bars")) < trading_date:
        data_stale.append(f"index_bars latest {latest.get('index_bars')} < {trading_date}")
    action_items: list[str] = []
    if data_stale:
        action_items.append("Update warehouse data before generating next-day predictions: " + "; ".join(data_stale))
    if any(a["status"] == "RECONCILIATION_BLOCKED" for a in accounts):
        action_items.append("Investigate reconciliation-blocked accounts; settlement is blocked until resolved")
    if alerts:
        action_items.append(f"Review {len(alerts)} risk alert(s)")
    if any(not (acct["available_cash"] >= 0) for acct in []):
        pass
    freeze_manifest = paper_store.path.parent / "freeze" / mode / f"{(data.next_trading_day(day) or day).isoformat()}.json"
    next_day_prep = {
        "target_execution_date": (data.next_trading_day(day) or day).isoformat(),
        "n_predictions_for_next_day": len(preds_next),
        "strategies": [p["strategy_id"] for p in preds_next],
        "freeze_manifest_exists": freeze_manifest.exists(),
        "complete": bool(preds_next) and freeze_manifest.exists(),
        "note": "next-day prep requires frozen predictions for the next trading day and a frozen target manifest" if not (preds_next and freeze_manifest.exists()) else "frozen predictions and manifest present",
    }
    strategies_with_predictions = sorted({p["strategy_id"] for p in preds_today} | {p["strategy_id"] for p in preds_next})
    answers = {
        "1_data_update_date": f"stock_bars={latest.get('stock_bars')}, index_bars={latest.get('index_bars')}, trade_calendar={latest.get('trade_calendar')}",
        "2_data_freshness": "fresh" if not data_stale else "; ".join(data_stale),
        "3_strategies_with_predictions": strategies_with_predictions,
        "4_rebalances": {
            "n_predictions_targeting_today": len(preds_today),
            "n_predictions_targeting_next_day": len(preds_next),
            "n_orders_today": len(orders_today),
            "accounts_with_orders": sorted({o["account_id"] for o in orders_today}),
        },
        "5_buys": {"n": len(buys), "notional": sum(fnum(t["notional"]) for t in buys), "details": [{"account": t["account_id"], "symbol": t["symbol"], "qty": int(t["quantity"]), "price": fnum(t["price"])} for t in buys[:50]]},
        "6_sells": {"n": len(sells), "notional": sum(fnum(t["notional"]) for t in sells), "details": [{"account": t["account_id"], "symbol": t["symbol"], "qty": int(t["quantity"]), "price": fnum(t["price"])} for t in sells[:50]]},
        "7_unfilled_orders": {"n": len(unfilled), "details": [{"order_id": o["order_id"], "account": o["account_id"], "symbol": o["symbol"], "side": o["side"], "remaining": int(o["remaining_quantity"]), "status": o["status"], "reason": o["reject_reason"]} for o in unfilled[:100]]},
        "8_winners_losers": {"winners": [{"account": k, "daily_return": v} for k, v in winners], "losers": [{"account": k, "daily_return": v} for k, v in losers]},
        "9_vs_csi500": {
            "benchmark_daily_return": bench_return,
            "benchmark_status": bench_status,
            "benchmark_source": bench_source,
            "calculation_version": "quantlab.paper_benchmark.v2",
            "restatement_note": "benchmark return uses derived v2 matched-interval resolver (open-to-close first day, close-to-close later); stored placeholder nav_history rows are never used",
            "accounts": {k: (v - bench_return if bench_return is not None else None) for k, v in paper_returns.items()},
        },
        "10_top_contributor": top_contrib[:5],
        "11_top_risk": [{"account_id": a["account_id"], "rule_id": a["rule_id"], "severity": a["severity"], "message": a["message"]} for a in alerts[:10]],
        "12_data_and_trade_anomalies": anomalies,
        "13_human_action_items": action_items,
        "14_next_day_prep_complete": next_day_prep,
    }
    return {
        "schema": "quantlab.paper_daily_digest.v1",
        "trading_date": trading_date,
        "mode": mode,
        "generated_at": iso_ts(),
        "answers": answers,
        "n_questions": len(answers),
        "note": "local reports only; no external notifications; paper simulation only",
    }


def digest_markdown(digest: dict[str, Any]) -> str:
    lines = [f"# Daily Digest — {digest['trading_date']} ({digest['mode']})", "", f"Generated: {digest['generated_at']}", ""]
    for k, v in digest["answers"].items():
        if isinstance(v, (dict, list)):
            lines.append(f"- **{k}**: `{json.dumps(v, ensure_ascii=False)}`")
        else:
            lines.append(f"- **{k}**: {v}")
    return "\n".join(lines) + "\n"


def forward_digest(forward_db_path: Path, *, as_of_date: str | None = None) -> dict[str, Any]:
    """Read-only forward ledger digest (does not mutate records)."""
    if not forward_db_path.exists():
        return {"schema": "quantlab.forward_digest.v1", "status": "NO_FORWARD_LEDGER", "answers": {}, "n_questions": 14}
    con = sqlite3.connect(f"file:{forward_db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        obs = [dict(r) for r in con.execute("SELECT * FROM observations ORDER BY signal_date, strategy_id").fetchall()]
        evals = [dict(r) for r in con.execute("SELECT * FROM evaluations ORDER BY evaluated_at").fetchall()]
        attempts = [dict(r) for r in con.execute("SELECT * FROM evaluation_attempts ORDER BY created_at").fetchall()]
        strats = [dict(r) for r in con.execute("SELECT strategy_id, strategy_version, content_hash, registered_at FROM strategies").fetchall()]
    finally:
        con.close()
    true_obs = [o for o in obs if o["provenance"] == "TRUE_PROSPECTIVE"]
    pending = [o for o in obs if o["lifecycle_status"] == "PENDING"]
    latest_sig = max((o["signal_date"] for o in obs), default=None)
    latest_target = max((o["target_execution_date"] for o in obs), default=None)
    validated = [a for a in attempts if a["lifecycle_state"] == "EVALUATED"]
    legacy_eval = [e for e in evals if e["status"] == "EVALUATED"]
    latest_attempts: dict[str, dict[str, Any]] = {}
    for a in attempts:
        latest_attempts[a["observation_id"]] = a
    answers = {
        "1_data_update_date": f"latest forward signal_date={latest_sig}, target={latest_target}",
        "2_strategies_with_predictions": sorted({o["strategy_id"] for o in obs if o["signal_date"] == latest_sig}),
        "3_true_prospective_count": len(true_obs),
        "4_backfilled_count": sum(1 for o in obs if o["provenance"] == "BACKFILLED"),
        "5_invalid_count": sum(1 for o in obs if o["provenance"] == "INVALID"),
        "6_inconclusive_count": sum(1 for o in obs if o["provenance"] == "INCONCLUSIVE"),
        "7_lifecycle_counts": _lifecycle_counts(obs),
        "8_completed_return_evaluations": len(validated) + len(legacy_eval),
        "9_latest_evaluation_states": {o["strategy_id"]: (latest_attempts.get(o["observation_id"], {}).get("lifecycle_state") or o["lifecycle_status"]) for o in obs if o["signal_date"] == latest_sig},
        "10_rebalances_or_new_signals": [{"strategy_id": o["strategy_id"], "signal_date": o["signal_date"], "target_execution_date": o["target_execution_date"], "provenance": o["provenance"]} for o in obs if o["signal_date"] == latest_sig],
        "11_biases_or_anomalies": [i for i in []],
        "12_pending_future_validation": {"n_pending": len(pending), "next_action": "After target+exit trading days and data update, run forward evaluate (auto-retries waiting states) then forward report"},
        "13_human_action_items": [],
        "14_next_day_prep": {"n_strategies_registered": len(strats), "note": "run data update before next signal generation; true prospective requires confirmed persistence strictly before target open"},
    }
    return {
        "schema": "quantlab.forward_digest.v1",
        "as_of_date": as_of_date or dt.date.today().isoformat(),
        "generated_at": iso_ts(),
        "answers": answers,
        "n_questions": len(answers),
        "read_only": True,
    }


def _lifecycle_counts(obs: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for o in obs:
        out[o["lifecycle_status"]] = out.get(o["lifecycle_status"], 0) + 1
    return out


__all__ = ["build_digest", "digest_markdown", "forward_digest", "D"]
