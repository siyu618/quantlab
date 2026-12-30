"""Phase 8 web API readiness: stable, read-only domain query interfaces.

No HTTP service is started here.  This module defines stable JSON schemas,
units, null semantics, pagination/filter/time-range/sort helpers and a strictly
read-only query layer over the local SQLite/Parquet artifacts so a future
read-only API or UI can consume the same contracts without touching execution
code paths.

Separation rules:
* forward observations (``forward.sqlite`` provenance TRUE_PROSPECTIVE /
  BACKFILLED / INCONCLUSIVE) are a separate source from paper/backtest data;
* paper predictions/accounts carry an explicit ``layer``
  (FORWARD_PAPER vs HISTORICAL_REPLAY) and are never merged into forward
  evidence;
* null means "unavailable/unknown/not yet observed" and is never 0 or a
  fabricated value;
* money units are CNY, ratios are decimal fractions (0.01 = 1%), dates are
  ISO-8601 ``YYYY-MM-DD`` and timestamps are UTC ISO-8601 ending in ``Z``.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quantlab.paper.util import atomic_write_text, fnum, iso_ts

NULL_SEMANTICS = {
    "null": "field unavailable, unknown, or not yet observed (never a fabricated or default value)",
    "empty_list": "query returned no matching records (valid result)",
    "missing_account": "account not found (HTTP-like 404 in a future API); no error stack exposed",
}

DOMAIN_SCHEMAS: dict[str, dict[str, Any]] = {
    "SystemHealth": {
        "schema": "quantlab.api.system_health.v1", "source": "health snapshot (read-only)",
        "fields": {
            "overall_state": "HEALTHY|DEGRADED|WAITING|BLOCKED|FAILED|UNKNOWN",
            "generated_at": "UTC ISO-8601 timestamp", "as_of_cst": "Asia/Shanghai ISO timestamp",
            "sections": "map section -> state", "metrics": "map metric -> value (units documented in keys: _bytes, _days, _s, _mb)",
            "run_state": "latest daily run unified state or null",
        },
    },
    "DailyRunSummary": {
        "schema": "quantlab.api.daily_run_summary.v1", "source": "paper.sqlite daily_runs + run_steps",
        "fields": {
            "pipeline_run_id": "string", "trading_date": "ISO date", "started_at": "UTC timestamp", "completed_at": "UTC timestamp or null",
            "duration_s": "seconds or null", "status": "string", "step_status": "map step_no -> status", "data_version": "string or null",
            "code_version": "string", "retry_count": "integer", "error_code": "string or null", "error_summary": "string or null",
        },
    },
    "AccountSummary": {
        "schema": "quantlab.api.account_summary.v1", "source": "paper.sqlite accounts + latest nav_history",
        "fields": {
            "account_id": "string", "strategy_id": "string", "account_type": "PAPER|BENCHMARK_THEORETICAL", "status": "string",
            "initial_capital_cny": "number (CNY)", "total_equity_cny": "number (CNY)", "nav": "number (ratio, 1.0 = initial)",
            "available_cash_cny": "number (CNY)", "market_value_cny": "number (CNY)", "daily_return": "ratio or null",
            "cumulative_return": "ratio", "layer": "FORWARD_PAPER|HISTORICAL_REPLAY",
        },
    },
    "PositionSummary": {
        "schema": "quantlab.api.position_summary.v1", "source": "paper.sqlite positions",
        "fields": {
            "account_id": "string", "symbol": "string (internal read-only API; never exported to runtime previews)", "total_quantity": "integer shares",
            "available_quantity": "integer shares", "average_cost_cny": "number (CNY/share)", "last_price_cny": "number (CNY/share) or null",
            "market_value_cny": "number (CNY)", "unrealized_pnl_cny": "number (CNY)", "valuation_status": "LIVE_PRICE|STALE_PRICE|MISSING_PRICE",
        },
    },
    "PerformanceSeries": {
        "schema": "quantlab.api.performance_series.v1", "source": "paper.sqlite nav_history",
        "fields": {
            "account_id": "string", "points": "list of {trading_date, nav, total_equity_cny, daily_return, drawdown, benchmark_nav}",
            "start_date": "ISO date or null", "end_date": "ISO date or null", "n_points": "integer",
        },
    },
    "RiskSummary": {
        "schema": "quantlab.api.risk_summary.v1", "source": "paper.sqlite risk_snapshots + risk_alerts",
        "fields": {
            "account_id": "string", "trading_date": "ISO date or null", "metrics": "map with ratios; unavailable metrics are null",
            "alerts": "list of risk alerts", "n_alerts": "integer",
        },
    },
    "ForwardObservation": {
        "schema": "quantlab.api.forward_observation.v1", "source": "forward.sqlite observations + evaluations (read-only)",
        "fields": {
            "observation_id": "string", "strategy_id": "string", "signal_date": "ISO date", "target_execution_date": "ISO date",
            "provenance": "TRUE_PROSPECTIVE|BACKFILLED|INCONCLUSIVE|INVALID", "lifecycle_status": "string",
            "immutable_prediction_hash": "string", "persistence_confirmed_at": "UTC timestamp or null",
            "realized_return": "ratio or null (null until evaluated)", "evaluation_status": "string or null",
            "data_layer": "FORWARD_OBSERVATION",
        },
    },
    "OrderSummary": {
        "schema": "quantlab.api.order_summary.v1", "source": "paper.sqlite orders",
        "fields": {
            "order_id": "string", "account_id": "string", "prediction_id": "string or null", "symbol": "string", "side": "BUY|SELL",
            "requested_quantity": "integer shares", "filled_quantity": "integer shares", "status": "string", "reject_reason": "string or null",
            "trading_date": "ISO date", "source_signal": "string or null",
        },
    },
    "TradeSummary": {
        "schema": "quantlab.api.trade_summary.v1", "source": "paper.sqlite trades (local simulation only)",
        "fields": {
            "trade_id": "string", "order_id": "string", "account_id": "string", "symbol": "string", "side": "BUY|SELL",
            "quantity": "integer shares", "price_cny": "number (CNY/share)", "notional_cny": "number (CNY)",
            "commission_cny": "number (CNY)", "stamp_duty_cny": "number (CNY)", "transfer_fee_cny": "number (CNY)",
            "total_cost_cny": "number (CNY)", "trading_date": "ISO date", "broker_model": "LOCAL_SIMULATION_MODEL",
        },
    },
    "AlphaSummary": {
        "schema": "quantlab.api.alpha_summary.v1", "source": "alpha library / research artifacts (read-only)",
        "fields": {"available": "boolean", "n_alphas": "integer", "items": "list of {alpha_id, status, family, primary_metric, primary_horizon, layer}", "note": "EXPLORATORY research only"},
    },
    "ResearchSummary": {
        "schema": "quantlab.api.research_summary.v1", "source": "research artifacts index (read-only)",
        "fields": {"available": "boolean", "n_studies": "integer", "items": "list of {research_id, status, layer}", "note": "historical research is exploratory"},
    },
    "PaperSummary": {
        "schema": "quantlab.api.paper_summary.v1", "source": "paper.sqlite aggregate",
        "fields": {
            "n_accounts": "integer", "n_paper_accounts": "integer", "n_benchmark_accounts": "integer",
            "status_counts": "map status -> count", "accounts": "list of AccountSummary",
            "layer_counts": "map FORWARD_PAPER|HISTORICAL_REPLAY -> prediction count",
            "latest_trading_date": "ISO date or null", "forward_evidence_separated": "boolean (always true)",
        },
    },
    "DataCoverage": {
        "schema": "quantlab.api.data_coverage.v1", "source": "warehouse Parquet datasets (read-only)",
        "fields": {"datasets": "map dataset -> {rows, latest_date, present}", "data_version": "string or null", "note": "counts and dates only; no raw bars returned"},
    },
    "AuditSummary": {
        "schema": "quantlab.api.audit_summary.v1", "source": "paper audit + publisher audit (read-only)",
        "fields": {"paper_audit_ok": "boolean or null", "duplicate_orders": "integer", "duplicate_trades": "integer", "publisher_grades": "map grade -> count", "issues": "list of strings"},
    },
}


@dataclass
class Page:
    limit: int = 50
    offset: int = 0

    def apply(self, items: list[Any]) -> dict[str, Any]:
        total = len(items)
        sliced = items[self.offset : self.offset + self.limit]
        return {
            "items": sliced, "n_items": len(sliced), "total": total,
            "page": {"limit": self.limit, "offset": self.offset, "total": total, "has_more": self.offset + self.limit < total},
        }


@dataclass
class DomainObject:
    schema: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"schema": self.schema, **self.data, "generated_at": iso_ts(), "read_only": True}


def _ro(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30.0)
    con.row_factory = sqlite3.Row
    return con


def _sort_items(items: list[dict[str, Any]], sort: str | None, allowed: tuple[str, ...], default: str) -> list[dict[str, Any]]:
    key = sort or default
    desc = key.startswith("-")
    k = key[1:] if desc else key
    if k not in allowed:
        raise ValueError(f"invalid sort field {key!r}; allowed: {sorted(allowed)}")
    def _val(r: dict[str, Any]) -> Any:
        v = r.get(k)
        return (v is None, v)  # nulls last
    return sorted(items, key=_val, reverse=desc)


class ReadOnlyQueryAPI:
    """Strictly read-only domain query layer (no writes, no execution paths)."""

    def __init__(self, store: Any, *, paper_db: Path | str | None = None, forward_db: Path | str | None = None, now: dt.datetime | None = None):
        self.store = store
        self.artifacts = Path(store.settings.artifacts_dir)
        self.paper_db = Path(paper_db) if paper_db else self.artifacts / "paper" / "paper.sqlite"
        self.forward_db = Path(forward_db) if forward_db else self.artifacts / "forward" / "forward.sqlite"
        self.now = now

    # ------------------------------------------------------------------ helpers
    def _paper_conn(self) -> sqlite3.Connection | None:
        return _ro(self.paper_db)

    def schemas(self) -> dict[str, Any]:
        return {"schema": "quantlab.api.schema_registry.v1", "generated_at": iso_ts(), "domains": DOMAIN_SCHEMAS, "null_semantics": NULL_SEMANTICS, "units": {"money": "CNY", "ratios": "decimal fraction (0.01 = 1%)", "dates": "YYYY-MM-DD", "timestamps": "UTC ISO-8601 Z"}, "read_only": True}

    def _paper_layer(self) -> str:
        con = self._paper_conn()
        if con is None:
            return "UNKNOWN"
        try:
            pmodes = [r[0] for r in con.execute("SELECT DISTINCT mode FROM paper_predictions").fetchall()]
            rmodes = [r[0] for r in con.execute("SELECT DISTINCT mode FROM daily_runs").fetchall()]
            if (pmodes and all(m == "HISTORICAL_REPLAY" for m in pmodes)) or ("HISTORICAL_REPLAY" in rmodes and "FORWARD_PAPER" not in rmodes):
                return "HISTORICAL_REPLAY"
            if "/replay/" in str(self.paper_db):
                return "HISTORICAL_REPLAY"
            return "FORWARD_PAPER"
        finally:
            con.close()

    # ------------------------------------------------------------------ queries
    def system_health(self, section: str = "all") -> dict[str, Any]:
        from quantlab.operations.health import collect_health
        from quantlab.paper.db import PaperStore

        ps = PaperStore(self.paper_db, read_only=True) if self.paper_db.exists() else None
        if ps is not None:
            snap = collect_health(self.store, section, paper_store=ps, now=self.now)
        else:
            snap = collect_health(self.store, "data", now=self.now)
        return DomainObject(DOMAIN_SCHEMAS["SystemHealth"]["schema"], {"overall_state": snap.get("overall_state"), "as_of_cst": snap.get("as_of_cst"), "sections": {k: v.get("state") for k, v in snap.get("sections", {}).items()}, "metrics": snap.get("metrics", {}), "run_state": snap.get("run_state", {})}).to_dict()

    def daily_runs(self, *, limit: int = 50, offset: int = 0, status: str | None = None, trading_date: str | None = None, start: str | None = None, end: str | None = None, sort: str = "-trading_date") -> dict[str, Any]:
        con = self._paper_conn()
        if con is None:
            return {"schema": DOMAIN_SCHEMAS["DailyRunSummary"]["schema"], "items": [], "page": {"limit": limit, "offset": offset, "total": 0, "has_more": False}, "filters": {}, "read_only": True}
        try:
            rows = [dict(r) for r in con.execute("SELECT * FROM daily_runs").fetchall()]
            steps_by: dict[str, list[dict[str, Any]]] = {}
            for s in con.execute("SELECT * FROM run_steps ORDER BY run_id, step_no").fetchall():
                steps_by.setdefault(s["run_id"], []).append(dict(s))
        finally:
            con.close()
        items = []
        for r in rows:
            d = str(r["run_date"])[:10]
            if status and r["status"] != status:
                continue
            if trading_date and d != trading_date:
                continue
            if start and d < start:
                continue
            if end and d > end:
                continue
            steps = steps_by.get(r["run_id"], [])
            items.append({
                "pipeline_run_id": r["run_id"], "trading_date": d, "mode": r["mode"], "started_at": r["started_at"],
                "completed_at": r.get("finished_at"), "duration_s": round(sum(fnum(s.get("elapsed_s")) for s in steps), 3) if steps else None,
                "status": r["status"], "step_status": {str(s["step_no"]): s["status"] for s in steps},
                "data_version": r.get("data_version"), "code_version": "current", "retry_count": sum(int(s.get("retry_count") or 0) for s in steps),
                "error_code": next((s.get("error_code") for s in steps if s["status"] == "FAILED"), None),
                "error_summary": next((s.get("reason") for s in steps if s["status"] == "FAILED"), None),
                "layer": r["mode"],
            })
        items = _sort_items(items, sort, ("trading_date", "started_at", "status", "duration_s"), "-trading_date")
        page = Page(limit=limit, offset=offset).apply(items)
        return {"schema": DOMAIN_SCHEMAS["DailyRunSummary"]["schema"], "data_layer": "DAILY_RUN", "filters": {"status": status, "trading_date": trading_date, "start": start, "end": end}, "sort": sort, **page, "read_only": True, "null_semantics": NULL_SEMANTICS["null"]}

    def accounts(self, *, account_type: str | None = None, status: str | None = None, limit: int = 50, offset: int = 0, sort: str = "account_id") -> dict[str, Any]:
        con = self._paper_conn()
        if con is None:
            return {"schema": DOMAIN_SCHEMAS["AccountSummary"]["schema"], "items": [], "page": {"limit": limit, "offset": offset, "total": 0, "has_more": False}, "read_only": True}
        layer = self._paper_layer()
        try:
            rows = [dict(r) for r in con.execute("SELECT * FROM accounts").fetchall()]
        finally:
            con.close()
        items = []
        for a in rows:
            if account_type and a["account_type"] != account_type:
                continue
            if status and a["status"] != status:
                continue
            init = fnum(a["initial_capital"], 1_000_000.0)
            items.append({
                "account_id": a["account_id"], "strategy_id": a["strategy_id"], "account_type": a["account_type"],
                "status": a["status"], "initial_capital_cny": init, "total_equity_cny": fnum(a["total_equity"]),
                "nav": fnum(a["nav"]), "available_cash_cny": fnum(a["available_cash"]), "market_value_cny": fnum(a["market_value"]),
                "daily_return": None if a["daily_pnl"] is None else round(fnum(a["daily_pnl"]) / init, 8) if init else None,
                "cumulative_return": round(fnum(a["nav"]) - 1.0, 8), "layer": layer,
            })
        items = _sort_items(items, sort, ("account_id", "nav", "total_equity_cny", "cumulative_return", "status"), "account_id")
        return {"schema": DOMAIN_SCHEMAS["AccountSummary"]["schema"], "data_layer": layer, "filters": {"account_type": account_type, "status": status}, "sort": sort, **Page(limit=limit, offset=offset).apply(items), "read_only": True, "null_semantics": NULL_SEMANTICS["null"]}

    def account(self, account_id: str) -> dict[str, Any] | None:
        res = self.accounts(limit=1000)
        for it in res["items"]:
            if it["account_id"] == account_id:
                return it
        return None

    def positions(self, account_id: str | None = None, *, include_zero: bool = False, limit: int = 100, offset: int = 0, sort: str = "account_id") -> dict[str, Any]:
        con = self._paper_conn()
        if con is None:
            return {"schema": DOMAIN_SCHEMAS["PositionSummary"]["schema"], "items": [], "page": {"limit": limit, "offset": offset, "total": 0, "has_more": False}, "read_only": True}
        try:
            rows = [dict(r) for r in con.execute("SELECT * FROM positions").fetchall()]
        finally:
            con.close()
        items = []
        for p in rows:
            if account_id and p["account_id"] != account_id:
                continue
            if not include_zero and int(p["total_quantity"]) == 0:
                continue
            items.append({
                "account_id": p["account_id"], "symbol": p["symbol"], "total_quantity": int(p["total_quantity"]),
                "available_quantity": int(p["available_quantity"]), "average_cost_cny": fnum(p["average_cost"]),
                "last_price_cny": fnum(p["last_price"]) if p.get("last_price") is not None else None,
                "market_value_cny": fnum(p["market_value"]), "unrealized_pnl_cny": fnum(p["unrealized_pnl"]),
                "valuation_status": p["valuation_status"], "layer": self._paper_layer(),
            })
        items = _sort_items(items, sort, ("account_id", "symbol", "market_value_cny", "total_quantity"), "account_id")
        return {"schema": DOMAIN_SCHEMAS["PositionSummary"]["schema"], "filters": {"account_id": account_id, "include_zero": include_zero}, "sort": sort, **Page(limit=limit, offset=offset).apply(items), "read_only": True, "note": "internal read-only API; never include in sanitized runtime exports"}

    def performance(self, account_id: str, *, start: str | None = None, end: str | None = None) -> dict[str, Any]:
        con = self._paper_conn()
        if con is None:
            return {"schema": DOMAIN_SCHEMAS["PerformanceSeries"]["schema"], "account_id": account_id, "points": [], "start_date": None, "end_date": None, "n_points": 0, "read_only": True}
        try:
            rows = [dict(r) for r in con.execute("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,)).fetchall()]
        finally:
            con.close()
        pts = []
        for r in rows:
            d = str(r["trading_date"])[:10]
            if start and d < start:
                continue
            if end and d > end:
                continue
            pts.append({"trading_date": d, "nav": fnum(r["nav"]), "total_equity_cny": fnum(r["total_equity"]), "daily_return": fnum(r["daily_return"]), "drawdown": fnum(r["drawdown"]) if r.get("drawdown") is not None else None, "benchmark_nav": fnum(r["benchmark_nav"]) if r.get("benchmark_nav") is not None else None})
        return {"schema": DOMAIN_SCHEMAS["PerformanceSeries"]["schema"], "account_id": account_id, "layer": self._paper_layer(), "points": pts, "start_date": pts[0]["trading_date"] if pts else None, "end_date": pts[-1]["trading_date"] if pts else None, "n_points": len(pts), "filters": {"start": start, "end": end}, "read_only": True, "null_semantics": NULL_SEMANTICS["null"]}

    def risk(self, account_id: str | None = None, *, start: str | None = None, end: str | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        con = self._paper_conn()
        if con is None:
            return {"schema": DOMAIN_SCHEMAS["RiskSummary"]["schema"], "items": [], "page": {"limit": limit, "offset": offset, "total": 0, "has_more": False}, "read_only": True}
        try:
            rows = [dict(r) for r in con.execute("SELECT * FROM risk_snapshots ORDER BY trading_date DESC").fetchall()]
            alerts = [dict(r) for r in con.execute("SELECT * FROM risk_alerts ORDER BY trading_date DESC").fetchall()]
        finally:
            con.close()
        by_acc: dict[str, list[dict[str, Any]]] = {}
        for a in alerts:
            d = str(a["trading_date"])[:10]
            if start and d < start:
                continue
            if end and d > end:
                continue
            by_acc.setdefault(a["account_id"], []).append(a)
        items = []
        for r in rows:
            d = str(r["trading_date"])[:10]
            if account_id and r["account_id"] != account_id:
                continue
            if start and d < start:
                continue
            if end and d > end:
                continue
            al = by_acc.get(r["account_id"], [])
            try:
                metrics = json.loads(r["payload_json"]).get("metrics", {})
            except Exception:  # noqa: BLE001
                metrics = {}
            items.append({"account_id": r["account_id"], "trading_date": d, "metrics": metrics, "alerts": al, "n_alerts": len(al), "layer": self._paper_layer()})
        return {"schema": DOMAIN_SCHEMAS["RiskSummary"]["schema"], "filters": {"account_id": account_id, "start": start, "end": end}, **Page(limit=limit, offset=offset).apply(items), "read_only": True, "null_semantics": NULL_SEMANTICS["null"]}

    def paper_summary(self) -> dict[str, Any]:
        con = self._paper_conn()
        if con is None:
            return {"schema": DOMAIN_SCHEMAS["PaperSummary"]["schema"], "available": False, "n_accounts": 0, "n_paper_accounts": 0, "n_benchmark_accounts": 0, "status_counts": {}, "accounts": [], "layer_counts": {}, "latest_trading_date": None, "forward_evidence_separated": True, "read_only": True}
        try:
            accs = [dict(r) for r in con.execute("SELECT account_id, strategy_id, account_type, status, initial_capital, total_equity, nav, available_cash, market_value, daily_pnl FROM accounts ORDER BY account_id").fetchall()]
            layer_rows = con.execute("SELECT mode, COUNT(*) c FROM paper_predictions GROUP BY mode").fetchall()
            layer_counts = {str(r[0]): int(r[1]) for r in layer_rows}
            latest = con.execute("SELECT MAX(trading_date) FROM nav_history").fetchone()[0]
            mode_rows = con.execute("SELECT mode, COUNT(*) c FROM daily_runs GROUP BY mode").fetchall()
        finally:
            con.close()
        sc: dict[str, int] = {}
        for a in accs:
            sc[a["status"]] = sc.get(a["status"], 0) + 1
        layer = self._paper_layer()
        accounts = [{
            "account_id": a["account_id"], "strategy_id": a["strategy_id"], "account_type": a["account_type"], "status": a["status"],
            "initial_capital_cny": fnum(a["initial_capital"], 1_000_000.0), "total_equity_cny": fnum(a["total_equity"]),
            "nav": fnum(a["nav"]), "available_cash_cny": fnum(a["available_cash"]), "market_value_cny": fnum(a["market_value"]),
            "daily_return": None, "cumulative_return": round(fnum(a["nav"]) - 1.0, 8), "layer": layer,
        } for a in accs]
        return {
            "schema": DOMAIN_SCHEMAS["PaperSummary"]["schema"], "available": True, "n_accounts": len(accs),
            "n_paper_accounts": sum(1 for a in accs if a["account_type"] == "PAPER"),
            "n_benchmark_accounts": sum(1 for a in accs if a["account_type"] != "PAPER"),
            "status_counts": dict(sorted(sc.items())), "accounts": accounts, "layer_counts": layer_counts,
            "run_mode_counts": {str(r[0]): int(r[1]) for r in mode_rows}, "latest_trading_date": latest,
            "forward_evidence_separated": True, "layer": layer, "read_only": True,
            "note": "FORWARD_PAPER and HISTORICAL_REPLAY modes are labelled separately and never merged with forward ledger evidence",
        }

    def forward_observations(self, *, provenance: str | None = None, strategy_id: str | None = None, start_target: str | None = None, end_target: str | None = None, limit: int = 50, offset: int = 0, sort: str = "-target_execution_date") -> dict[str, Any]:
        con = _ro(self.forward_db)
        if con is None:
            return {"schema": DOMAIN_SCHEMAS["ForwardObservation"]["schema"], "available": False, "items": [], "page": {"limit": limit, "offset": offset, "total": 0, "has_more": False}, "read_only": True, "data_layer": "FORWARD_OBSERVATION"}
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            obs = [dict(r) for r in con.execute("SELECT * FROM observations").fetchall()]
            evals = {r["observation_id"]: dict(r) for r in con.execute("SELECT * FROM evaluations").fetchall()} if "evaluations" in tables else {}
        finally:
            con.close()
        items = []
        for o in obs:
            td = str(o["target_execution_date"])[:10]
            if provenance and o.get("provenance") != provenance:
                continue
            if strategy_id and o.get("strategy_id") != strategy_id:
                continue
            if start_target and td < start_target:
                continue
            if end_target and td > end_target:
                continue
            ev = evals.get(o["observation_id"])
            items.append({
                "observation_id": o["observation_id"], "strategy_id": o.get("strategy_id"), "strategy_version": o.get("strategy_version"),
                "signal_date": str(o.get("signal_date"))[:10], "target_execution_date": td,
                "provenance": o.get("provenance"), "lifecycle_status": o.get("lifecycle_status"),
                "immutable_prediction_hash": o.get("immutable_prediction_hash"),
                "persistence_confirmed_at": o.get("persistence_confirmed_at"),
                "realized_return": (float(ev.get("realized_return")) if ev and ev.get("realized_return") is not None else None),
                "evaluation_status": ev.get("status") if ev else None, "data_layer": "FORWARD_OBSERVATION",
            })
        items = _sort_items(items, sort, ("target_execution_date", "signal_date", "strategy_id", "provenance"), "-target_execution_date")
        return {"schema": DOMAIN_SCHEMAS["ForwardObservation"]["schema"], "available": True, "data_layer": "FORWARD_OBSERVATION", "filters": {"provenance": provenance, "strategy_id": strategy_id, "start_target": start_target, "end_target": end_target}, "sort": sort, **Page(limit=limit, offset=offset).apply(items), "read_only": True, "null_semantics": NULL_SEMANTICS["null"]}

    def _ledger_table(self, table: str, *, account_id: str | None, status: str | None, start: str | None, end: str | None, limit: int, offset: int, sort: str, allowed: tuple[str, ...], default: str) -> dict[str, Any]:
        con = self._paper_conn()
        schema_name = DOMAIN_SCHEMAS["OrderSummary" if table == "orders" else "TradeSummary"]["schema"]
        if con is None:
            return {"schema": schema_name, "items": [], "page": {"limit": limit, "offset": offset, "total": 0, "has_more": False}, "read_only": True}
        try:
            rows = [dict(r) for r in con.execute(f"SELECT * FROM {table}").fetchall()]
        finally:
            con.close()
        items = []
        for r in rows:
            d = str(r["trading_date"])[:10]
            if account_id and r["account_id"] != account_id:
                continue
            if status and table == "orders" and r.get("status") != status:
                continue
            if start and d < start:
                continue
            if end and d > end:
                continue
            if table == "orders":
                items.append({
                    "order_id": r["order_id"], "account_id": r["account_id"], "prediction_id": r.get("prediction_id"),
                    "symbol": r["symbol"], "side": r["side"], "requested_quantity": int(r["requested_quantity"]),
                    "filled_quantity": int(r["filled_quantity"]), "status": r["status"], "reject_reason": r.get("reject_reason"),
                    "trading_date": d, "source_signal": r.get("source_signal"), "layer": self._paper_layer(),
                })
            else:
                items.append({
                    "trade_id": r["trade_id"], "order_id": r["order_id"], "account_id": r["account_id"], "symbol": r["symbol"],
                    "side": r["side"], "quantity": int(r["quantity"]), "price_cny": fnum(r["price"]), "notional_cny": fnum(r["notional"]),
                    "commission_cny": fnum(r["commission"]), "stamp_duty_cny": fnum(r["stamp_duty"]),
                    "transfer_fee_cny": fnum(r["transfer_fee"]), "total_cost_cny": fnum(r["total_cost"]),
                    "trading_date": d, "broker_model": r["broker_model"], "layer": self._paper_layer(),
                })
        items = _sort_items(items, sort, allowed, default)
        return {"schema": schema_name, "data_layer": self._paper_layer(), "filters": {"account_id": account_id, "status": status, "start": start, "end": end}, "sort": sort, **Page(limit=limit, offset=offset).apply(items), "read_only": True, "note": "local simulation only; no broker/live orders"}

    def orders(self, *, account_id: str | None = None, status: str | None = None, start: str | None = None, end: str | None = None, limit: int = 50, offset: int = 0, sort: str = "-trading_date") -> dict[str, Any]:
        return self._ledger_table("orders", account_id=account_id, status=status, start=start, end=end, limit=limit, offset=offset, sort=sort, allowed=("trading_date", "order_id", "account_id", "status", "requested_quantity"), default="-trading_date")

    def trades(self, *, account_id: str | None = None, start: str | None = None, end: str | None = None, limit: int = 50, offset: int = 0, sort: str = "-trading_date") -> dict[str, Any]:
        return self._ledger_table("trades", account_id=account_id, status=None, start=start, end=end, limit=limit, offset=offset, sort=sort, allowed=("trading_date", "trade_id", "account_id", "notional_cny", "total_cost_cny"), default="-trading_date")

    def data_coverage(self) -> dict[str, Any]:
        datasets = {}
        for ds in ("stock_bars", "index_bars", "trade_calendar", "stock_dividends", "adj_factors", "stock_list", "delistings", "suspensions"):
            try:
                df = self.store.read_dataset(ds)
                date_col = {"stock_bars": "date", "index_bars": "date", "trade_calendar": "trade_date", "stock_dividends": "ex_date", "adj_factors": "effective_date", "suspensions": "suspend_start"}.get(ds)
                latest = None
                if date_col and df.height and date_col in df.columns:
                    m = df[date_col].max()
                    latest = m.isoformat() if isinstance(m, dt.date) else str(m)[:10]
                datasets[ds] = {"rows": int(df.height), "latest_date": latest, "present": bool(df.height)}
            except Exception as exc:  # noqa: BLE001
                datasets[ds] = {"rows": None, "latest_date": None, "present": False, "error": type(exc).__name__}
        try:
            dv = self.store.compute_data_version(record=False)
        except Exception:  # noqa: BLE001
            dv = None
        return {"schema": DOMAIN_SCHEMAS["DataCoverage"]["schema"], "data_version": dv, "datasets": datasets, "read_only": True, "note": "counts and dates only; no raw bars returned", "null_semantics": NULL_SEMANTICS["null"]}

    def alpha_summary(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        found = list(self.artifacts.glob("research/**/alpha_library*.json")) + list(self.artifacts.glob("research/**/alphas.json"))
        items: list[dict[str, Any]] = []
        for p in found[:20]:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if isinstance(data, dict) and isinstance(data.get("alphas"), list):
                for a in data["alphas"][:200]:
                    items.append({"alpha_id": a.get("alpha_id") or a.get("id"), "status": a.get("status"), "family": a.get("family"), "primary_metric": a.get("primary_metric"), "primary_horizon": a.get("primary_horizon"), "layer": "RESEARCH_EXPLORATORY"})
            elif isinstance(data, list):
                for a in data[:200]:
                    if isinstance(a, dict):
                        items.append({"alpha_id": a.get("alpha_id") or a.get("id"), "status": a.get("status"), "family": a.get("family"), "primary_metric": a.get("primary_metric"), "primary_horizon": a.get("primary_horizon"), "layer": "RESEARCH_EXPLORATORY"})
        return {"schema": DOMAIN_SCHEMAS["AlphaSummary"]["schema"], "available": bool(found), "n_alphas": len(items), "items": Page(limit=limit, offset=offset).apply(items)["items"], "page": Page(limit=limit, offset=offset).apply(items)["page"], "note": "historical research only (EXPLORATORY); never forward evidence", "read_only": True}

    def research_summary(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        roots = [self.artifacts / "research"]
        items = []
        for root in roots:
            if not root.exists():
                continue
            for p in sorted(root.glob("*/*/report/report.json"))[:500]:
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    continue
                items.append({"research_id": data.get("research_id") or p.parents[2].name, "status": data.get("quality_gate", {}).get("overall_status") or data.get("status"), "layer": "RESEARCH_EXPLORATORY"})
        for p in sorted((self.artifacts / "research").glob("*/reports/*.json"))[:100] if (self.artifacts / "research").exists() else []:
            items.append({"research_id": p.stem, "status": "PRESENT", "layer": "RESEARCH_EXPLORATORY"})
        page = Page(limit=limit, offset=offset).apply(items)
        return {"schema": DOMAIN_SCHEMAS["ResearchSummary"]["schema"], "available": bool(items), "n_studies": len(items), "items": page["items"], "page": page["page"], "note": "historical research is exploratory", "read_only": True}

    def audit_summary(self) -> dict[str, Any]:
        issues: list[str] = []
        con = self._paper_conn()
        dup_o = dup_t = 0
        audit_ok = None
        if con is not None:
            try:
                dup_o = len(con.execute("SELECT 1 FROM orders WHERE idempotency_key IS NOT NULL GROUP BY idempotency_key HAVING COUNT(*)>1").fetchall())
                dup_t = len(con.execute("SELECT 1 FROM trades GROUP BY order_id, trading_date HAVING COUNT(*)>1").fetchall())
                blocked = con.execute("SELECT COUNT(*) FROM accounts WHERE status='RECONCILIATION_BLOCKED'").fetchone()[0]
                audit_ok = dup_o == 0 and dup_t == 0 and blocked == 0
                if blocked:
                    issues.append(f"{blocked} reconciliation-blocked accounts")
                if dup_o:
                    issues.append(f"{dup_o} duplicate order idempotency keys")
                if dup_t:
                    issues.append(f"{dup_t} duplicate trades")
            finally:
                con.close()
        grades: dict[str, int] = {}
        try:
            from quantlab.operations.publisher import audit_predictions

            au = audit_predictions(self.store, forward_db_path=self.forward_db)
            grades = au.get("counts_by_grade", {})
        except Exception:  # noqa: BLE001
            pass
        return {"schema": DOMAIN_SCHEMAS["AuditSummary"]["schema"], "paper_audit_ok": audit_ok, "duplicate_orders": dup_o, "duplicate_trades": dup_t, "publisher_grades": grades, "issues": issues, "read_only": True}

    def write_schema_doc(self, out_path: Path | str) -> Path:
        p = Path(out_path)
        lines = ["# Web API Readiness — Domain Schemas", "", "Read-only Phase 8 readiness contracts (no HTTP service started).", "", f"- Generated: {iso_ts()}", "- Units: money CNY; ratios decimal fraction; dates YYYY-MM-DD; timestamps UTC ISO-8601 Z", f"- Null semantics: {NULL_SEMANTICS['null']}", "", "| domain | schema | fields |", "|---|---|---|"]
        for name, spec in DOMAIN_SCHEMAS.items():
            fields = "; ".join(f"{k}: {v}" for k, v in spec["fields"].items())
            lines.append(f"| {name} | `{spec['schema']}` | {fields} |")
        lines += ["", "## Null semantics", ""] + [f"- `{k}`: {v}" for k, v in NULL_SEMANTICS.items()]
        lines += ["", "## Separation", "", "- Forward observations come only from `forward.sqlite` (`data_layer=FORWARD_OBSERVATION`).", "- Paper/backtest records carry explicit `layer` FORWARD_PAPER or HISTORICAL_REPLAY and are never merged into forward evidence.", "- All query methods open SQLite with `mode=ro` and never call execution functions.", ""]
        atomic_write_text(p, "\n".join(lines))
        return p


__all__ = ["DOMAIN_SCHEMAS", "NULL_SEMANTICS", "Page", "DomainObject", "ReadOnlyQueryAPI"]
