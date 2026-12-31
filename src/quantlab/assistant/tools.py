"""QuantLab Tool Registry for the Web AI Assistant (Phase 8.3).

Every tool has metadata: tool_name, description, input_schema, output_schema,
permission_level, timeout, estimated_cost, side_effect, required_context,
audit_policy.  Outputs are structured JSON + a concise summary and citations.
All numbers are read from local trusted sources; the model never fabricates
them.  Permissions: READ / ANALYZE / RESEARCH_WRITE / SYSTEM_ADMIN (not exposed)
/ FORBIDDEN (never in registry, e.g. shell/sql/file).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from quantlab.assistant.research_spec import (
    build_research_spec,
    compile_spec_entry,
    estimate_cost,
    parse_spec_input,
    spec_to_yaml,
    validate_spec_entry,
)
from quantlab.assistant.security import scrub_secrets
from quantlab.web.serializers.common import sanitize_deep, sanitize_text
from quantlab.web.sqlite_ro import ro_connection

PERMISSIONS = ("READ", "ANALYZE", "RESEARCH_WRITE", "SYSTEM_ADMIN", "FORBIDDEN")
RESEARCH_WRITE_TOOLS = {"submit_research_job", "submit_backtest_job", "cancel_research_job"}


@dataclass
class ToolSpec:
    tool_name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    permission_level: str
    timeout_s: float = 15.0
    estimated_cost: str = "low (local read-only; <1s typical)"
    side_effect: str = "none (read-only)"
    required_context: list[str] = field(default_factory=list)
    audit_policy: str = "log invocation (args sanitized, result summary + bounded JSON, trace_id, duration)"
    handler: Callable[..., dict[str, Any]] | None = None

    def metadata(self) -> dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "description": self.description,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "permission_level": self.permission_level,
            "timeout_s": self.timeout_s,
            "estimated_cost": self.estimated_cost,
            "side_effect": self.side_effect,
            "required_context": self.required_context,
            "audit_policy": self.audit_policy,
        }


def _obj(props: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props or {}, "required": required or [], "additionalProperties": False}


def _s(desc: str = "") -> dict[str, Any]:
    return {"type": "string", "description": desc}


def _i(desc: str = "") -> dict[str, Any]:
    return {"type": "integer", "description": desc}


def _b(desc: str = "") -> dict[str, Any]:
    return {"type": "boolean", "description": desc}


def _arr(desc: str = "") -> dict[str, Any]:
    return {"type": "array", "items": {"type": "string"}, "description": desc}


def _num(v: Any, default: float | None = None) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return default
        x = float(v)
        return x if math.isfinite(x) else default
    except Exception:  # noqa: BLE001
        return default


def _r(v: Any, nd: int = 2) -> float | None:
    x = _num(v)
    return round(x, nd) if x is not None else None


def _validate_args(spec: ToolSpec, args: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ValueError("arguments must be a JSON object")
    schema = spec.input_schema or {}
    props = schema.get("properties") or {}
    # tolerate model wrappers: {"arguments": {...}} or {"tool": ..., "arguments": {...}}
    if "arguments" in args and "arguments" not in props:
        nested = args.get("arguments")
        if isinstance(nested, str):
            try:
                nested = json.loads(nested)
            except Exception:  # noqa: BLE001
                nested = None
        if isinstance(nested, dict):
            merged = {k: v for k, v in args.items() if k not in ("arguments", "tool", "name")}
            merged.update(nested)
            args = merged
    # common argument aliases
    if "query" in args and "query" not in props and "q" in props and "q" not in args:
        args = {**args, "q": args.pop("query")}
    if "id" in args and "id" not in props and "factor_id" in props and "factor_id" not in args:
        args = {**args, "factor_id": args.pop("id")}
    out: dict[str, Any] = {}
    for k, v in args.items():
        if k not in props:
            raise ValueError(f"unknown argument {k!r}")
        p = props[k]
        typ = p.get("type")
        if v is None:
            continue
        if typ == "string":
            if not isinstance(v, str):
                raise ValueError(f"argument {k!r} must be a string")
            if len(v) > 100_000:
                raise ValueError(f"argument {k!r} too long")
            out[k] = v
        elif typ == "integer":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v:
                raise ValueError(f"argument {k!r} must be an integer")
            out[k] = int(v)
        elif typ == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                raise ValueError(f"argument {k!r} must be a finite number")
            out[k] = float(v)
        elif typ == "boolean":
            if not isinstance(v, bool):
                raise ValueError(f"argument {k!r} must be a boolean")
            out[k] = v
        elif typ == "array":
            if not isinstance(v, list) or len(v) > 20 or any(not isinstance(x, (str, int, float)) for x in v):
                raise ValueError(f"argument {k!r} must be an array of strings (max 20)")
            out[k] = [str(x)[:80] for x in v]
        elif typ == "object":
            if not isinstance(v, dict):
                raise ValueError(f"argument {k!r} must be an object")
            out[k] = v
        else:
            out[k] = v
    for req in schema.get("required") or []:
        if req not in out:
            raise ValueError(f"missing required argument {req!r}")
    return out


class ToolRegistry:
    def __init__(self, service: Any):
        self.service = service
        self.specs: dict[str, ToolSpec] = {}
        self._cache: dict[str, dict[str, Any]] = {}
        self._cache_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self.cache_hits = 0
        self.cache_misses = 0
        self._register_all()

    # ----------------------------------------------------------------- registry
    def _add(self, spec: ToolSpec) -> None:
        self.specs[spec.tool_name] = spec

    def list(self) -> list[dict[str, Any]]:
        return [self.specs[k].metadata() for k in sorted(self.specs)]

    def describe(self, name: str) -> dict[str, Any]:
        if name not in self.specs:
            raise KeyError(f"unknown tool {name!r}")
        return self.specs[name].metadata()

    def catalog_text(self, allowed: list[str] | None = None, *, compact: bool = False) -> str:
        lines = []
        for k in sorted(self.specs):
            if allowed is not None and k not in allowed:
                continue
            sp = self.specs[k]
            props = sp.input_schema.get("properties") or {}
            req = sp.input_schema.get("required") or []
            arg_bits = ", ".join(f"{a}{'*' if a in req else ''}:{props[a].get('type')}" for a in props)
            desc = sp.description
            if compact:
                # first sentence / <=110 chars keeps the prompt small without dropping tool names/signatures
                desc = re.split(r"(?<=[.!?])\s", desc, maxsplit=1)[0][:110]
            lines.append(f"- {k}({arg_bits}) [{sp.permission_level}] {desc}")
        return "\n".join(lines)

    # -------------------------------------------------------------- execution
    def execute(
        self,
        name: str,
        args: dict[str, Any] | None,
        *,
        svc: Any,
        wctx: Any,
        tool_call_id: str | None = None,
        session_id: str | None = None,
        turn_id: str | None = None,
        job_id: str | None = None,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        t0 = dt.datetime.now(dt.UTC)
        started_iso = t0.isoformat().replace("+00:00", "Z")
        tool_call_id = tool_call_id or f"tc_{dt.datetime.now(dt.UTC).strftime('%Y%m%d%H%M%S%f')}"
        store = self.service.store
        spec = self.specs.get(name)
        error_code = None
        error_msg = None
        result: dict[str, Any]
        args_clean: dict[str, Any] = {}
        if spec is None:
            error_code, error_msg = "UNKNOWN_TOOL", f"unknown tool {name!r}; only whitelisted QuantLab tools are available"
            result = {"ok": False, "tool": name, "error_code": error_code, "error": error_msg, "summary": error_msg, "data_mode": getattr(wctx, "mode", None)}
        elif spec.permission_level == "FORBIDDEN" or spec.permission_level == "SYSTEM_ADMIN":
            error_code, error_msg = "PERMISSION_DENIED", f"tool {name} is not exposed to the web agent"
            result = {"ok": False, "tool": name, "error_code": error_code, "error": error_msg, "summary": error_msg, "data_mode": getattr(wctx, "mode", None)}
        else:
            try:
                args_clean = _validate_args(spec, args or {})
                cacheable = (
                    spec.permission_level in ("READ", "ANALYZE")
                    and str(spec.side_effect or "").startswith("none")
                    and spec.handler is not None
                )
                cache_key = None
                cached = None
                if cacheable:
                    try:
                        fp = getattr(wctx, "fingerprint", None)
                        kv = json.dumps(args_clean, ensure_ascii=False, sort_keys=True, default=str)
                        cache_key = f"{wctx.mode}|{wctx.data_version()}|{fp}|{name}|{kv}"
                        with self._cache_lock:
                            cached = self._cache.get(cache_key)
                            if cached is not None and time.time() - cached["ts"] > 30.0:
                                cached = None
                    except Exception:  # noqa: BLE001
                        cache_key = None
                if cached is not None:
                    import copy

                    data = copy.deepcopy(cached["data"])
                    with self._cache_lock:
                        self.cache_hits += 1
                    result = {
                        "ok": True, "tool": name, "tool_call_id": tool_call_id,
                        "data_mode": wctx.mode, "data_version": wctx.data_version(),
                        "as_of": wctx.latest_complete_trading_day(),
                        "permission_level": spec.permission_level, "side_effect": spec.side_effect,
                        "cache_hit": True, "cache_ttl_s": 30,
                    }
                else:
                    if cacheable:
                        with self._cache_lock:
                            self.cache_misses += 1
                    data = spec.handler(svc, wctx, args_clean, {"session_id": session_id, "turn_id": turn_id, "job_id": job_id, "trace_id": trace_id, "tool_call_id": tool_call_id})  # type: ignore[misc]
                    if cache_key:
                        try:
                            with self._cache_lock:
                                if len(self._cache) >= 256:
                                    # drop oldest entry
                                    oldest = min(self._cache, key=lambda k: self._cache[k]["ts"])
                                    self._cache.pop(oldest, None)
                                self._cache[cache_key] = {"ts": time.time(), "data": data}
                        except Exception:  # noqa: BLE001
                            pass
                    result = {
                        "ok": True,
                        "tool": name,
                        "tool_call_id": tool_call_id,
                        "data_mode": wctx.mode,
                        "data_version": wctx.data_version(),
                        "as_of": wctx.latest_complete_trading_day(),
                        "permission_level": spec.permission_level,
                        "side_effect": spec.side_effect,
                    }
                result.update(data)
                if result.get("synthetic_demo") is None and wctx.mode == "DEMO":
                    result["synthetic_demo"] = True
                    result["demo_label"] = "SYNTHETIC DEMO DATA — not real market data, not forward evidence, not real fills"
            except (ValueError, KeyError, LookupError) as exc:
                error_code, error_msg = "INVALID_ARGUMENT", scrub_secrets(str(exc))[:400]
                result = {"ok": False, "tool": name, "tool_call_id": tool_call_id, "error_code": error_code, "error": error_msg, "summary": error_msg, "data_mode": wctx.mode}
            except Exception as exc:  # noqa: BLE001
                error_code, error_msg = "TOOL_EXECUTION_ERROR", scrub_secrets(f"{type(exc).__name__}: {exc}")[:400]
                result = {"ok": False, "tool": name, "tool_call_id": tool_call_id, "error_code": error_code, "error": error_msg, "summary": error_msg, "data_mode": wctx.mode}
        completed = dt.datetime.now(dt.UTC)
        duration_ms = int((completed - t0).total_seconds() * 1000)
        result = sanitize_deep(result, max_len=6000)
        summary = str(result.get("summary") or error_msg or "")[:500]
        with self._write_lock:
            store.execute(
                """INSERT OR REPLACE INTO tool_invocations (tool_call_id, session_id, job_id, turn_id, tool_name, arguments_json,
                   result_json, summary, permission_level, status, error_code, started_at, completed_at, duration_ms, trace_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    tool_call_id, session_id, job_id, turn_id, name,
                    json.dumps(_bounded_for_storage(args_clean), ensure_ascii=False, default=str),
                    json.dumps(_bounded_for_storage(result), ensure_ascii=False, default=str)[:120_000],
                    summary,
                    spec.permission_level if spec else "FORBIDDEN",
                    "OK" if result.get("ok") else "ERROR",
                    error_code, started_iso, completed.isoformat().replace("+00:00", "Z"), duration_ms, trace_id,
                ),
            )
            store.audit("tool_invocation", trace_id=trace_id, session_id=session_id, job_id=job_id, detail={"tool": name, "ok": bool(result.get("ok")), "error_code": error_code, "duration_ms": duration_ms})
        result["duration_ms"] = duration_ms
        return result

    # ----------------------------------------------------------- registration
    def _register_all(self) -> None:
        r = self._register_accounts
        r()
        self._register_forward()
        self._register_factor()
        self._register_research()
        self._register_papers()
        self._register_data_ops()
        self._register_research_exec()

    # ---------------------------------------------------------------- accounts
    def _register_accounts(self) -> None:
        reg = self._add
        reg(ToolSpec(
            "get_account_summary", "Account totals, per-account daily PnL/NAV, cash/market value identity, order/trade/fee aggregates, execution audit, market_reference (CSI500 000905 / CSI300 / CSI2000 open & close returns from local index_bars) and reconciliation checks for the latest trading date (or a given date).",
            _obj({"account_id": _s("optional account id"), "date": _s("YYYY-MM-DD; default latest nav date"), "include_fees": _b("include commission/transfer/stamp/slippage aggregates (default true)")}),
            _obj(), "READ", required_context=["Account", "Overview"], handler=self._get_account_summary,
        ))
        reg(ToolSpec(
            "get_account_positions", "Positions for one account (aggregated; bounded rows) with valuation status and weights.",
            _obj({"account_id": _s("required account id"), "limit": _i("max rows (<=100)")}, ["account_id"]),
            _obj(), "READ", required_context=["Account", "Position"], handler=self._get_account_positions,
        ))
        reg(ToolSpec(
            "get_account_performance", "NAV / cumulative return / drawdown / benchmark comparison for an account, plus market_reference (CSI500/CSI300/CSI2000 open-to-close and prev-close-to-close returns from local index_bars).",
            _obj({"account_id": _s("required account id"), "range": _s("1M|3M|6M|1Y|YTD|ALL")}, ["account_id"]),
            _obj(), "ANALYZE", required_context=["Account"], handler=self._get_account_performance,
        ))
        reg(ToolSpec(
            "get_account_daily_pnl", "Daily PnL time series and per-account PnL on a date with exact sum reconciliation (accounts table vs nav_history).",
            _obj({"account_id": _s("optional account id"), "date": _s("optional YYYY-MM-DD; default latest"), "limit": _i("days (<=60)")}),
            _obj(), "ANALYZE", required_context=["Account", "Overview"], handler=self._get_account_daily_pnl,
        ))
        reg(ToolSpec(
            "get_account_attribution", "Deterministic PnL attribution (stock selection / market / fees / slippage / residual) for an account and date.",
            _obj({"account_id": _s("optional account id"), "date": _s("optional YYYY-MM-DD")}),
            _obj(), "ANALYZE", required_context=["Account"], handler=self._get_account_attribution,
        ))
        reg(ToolSpec(
            "get_account_risk", "Risk snapshots and alerts per account (latest or date range).",
            _obj({"account_id": _s("optional account id"), "date": _s("optional YYYY-MM-DD")}),
            _obj(), "READ", required_context=["Account", "Position"], handler=self._get_account_risk,
        ))
        reg(ToolSpec(
            "get_order_details", "Order list/detail with status, fill price, cost, reject reason and timeline summary.",
            _obj({"order_id": _s("optional exact order id"), "account_id": _s("optional account id"), "status": _s("optional status filter"), "date": _s("optional trading date filter"), "limit": _i("<=100")}),
            _obj(), "READ", required_context=["Order"], handler=self._get_order_details,
        ))
        reg(ToolSpec(
            "get_rejected_orders", "All rejected / deferred / cancelled orders with reasons (abnormal fill check).",
            _obj({"date": _s("optional trading date"), "limit": _i("<=100")}),
            _obj(), "READ", required_context=["Order"], handler=self._get_rejected_orders,
        ))
        reg(ToolSpec(
            "compare_accounts", "Compare accounts side by side on PnL, return, drawdown, fees, positions, benchmark relative performance and market_reference index returns (CSI500 000905 etc from index_bars).",
            _obj({"account_ids": _arr("optional list of account ids; default all PAPER accounts"), "date": _s("optional YYYY-MM-DD")}),
            _obj(), "ANALYZE", required_context=["Overview", "Account"], handler=self._compare_accounts,
        ))
        reg(ToolSpec(
            "get_benchmark_check", "Derived benchmark v2 authority for a date: B001 equal-weight market and B002 CSI500 matched-interval returns/NAV, original stored placeholder vs derived values, restatement reasons, paper account excess returns and aggregate. Original ledger is immutable.",
            _obj({"date": _s("optional YYYY-MM-DD; default latest")}),
            _obj(), "ANALYZE", required_context=["Overview", "Account"], handler=self._get_benchmark_check,
        ))

    # helpers for paper read-only aggregates
    def _paper_rows(self, wctx: Any, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        db = wctx.mode_ctx.paper_db
        if not db.exists():
            return []
        with ro_connection(db, snapshot=True) as con:
            return [dict(r) for r in con.execute(sql, params).fetchall()]

    def _accounts_data(self, wctx: Any) -> dict[str, Any]:
        """Trusted account aggregates for the active mode (DEMO uses demo service)."""
        from quantlab.web.services import demo

        if wctx.mode == "DEMO":
            accs = (demo.list_accounts(wctx, limit=200) or {}).get("items") or []
            accounts = []
            for a in accs:
                accounts.append({
                    "account_id": a.get("account_id"), "strategy_id": a.get("strategy_id"), "account_type": a.get("account_type"),
                    "status": a.get("status"), "initial_capital": _num(a.get("initial_capital_cny", a.get("initial_capital"))),
                    "total_equity": _num(a.get("total_equity_cny", a.get("total_equity"))),
                    "available_cash": _num(a.get("available_cash_cny", a.get("available_cash"))),
                    "frozen_cash": _num(a.get("frozen_cash_cny", a.get("frozen_cash"))),
                    "unsettled_cash": _num(a.get("unsettled_cash_cny", a.get("unsettled_cash"))),
                    "market_value": _num(a.get("market_value_cny", a.get("market_value"))),
                    "daily_pnl": _num(a.get("daily_pnl_cny", a.get("daily_pnl"))),
                    "cumulative_pnl": _num(a.get("cumulative_pnl_cny", a.get("cumulative_pnl"))),
                    "nav": _num(a.get("nav")), "inception_date": a.get("inception_date"),
                    "current_trading_date": a.get("current_trading_date") or a.get("latest_trading_date"),
                    "rebalance_frequency": a.get("rebalance_frequency"),
                })
            trades = (demo.list_trades(wctx, limit=500) or {}).get("items") or []
            orders = (demo.list_orders(wctx, limit=500) or {}).get("items") or []
            dates = sorted({str(t.get("trading_date"))[:10] for t in trades if t.get("trading_date")}) or ["2026-12-29"]
            return {"accounts": accounts, "trades": trades, "orders": orders, "latest_date": dates[-1], "data_source": "DEMO synthetic dataset"}
        rows = self._paper_rows(wctx, "SELECT * FROM accounts ORDER BY account_id")
        accounts = []
        for a in rows:
            accounts.append({
                "account_id": a.get("account_id"), "strategy_id": a.get("strategy_id"), "account_type": a.get("account_type"),
                "status": a.get("status"), "initial_capital": _num(a.get("initial_capital")),
                "total_equity": _num(a.get("total_equity")), "available_cash": _num(a.get("available_cash")),
                "frozen_cash": _num(a.get("frozen_cash")), "unsettled_cash": _num(a.get("unsettled_cash")),
                "market_value": _num(a.get("market_value")), "daily_pnl": _num(a.get("daily_pnl")),
                "cumulative_pnl": _num(a.get("cumulative_pnl")), "nav": _num(a.get("nav")),
                "inception_date": a.get("inception_date"), "current_trading_date": a.get("current_trading_date"),
                "updated_at": a.get("updated_at"),
            })
        latest_trade_date = None
        try:
            r = self._paper_rows(wctx, "SELECT MAX(trading_date) AS d FROM trades")
            latest_trade_date = (r[0].get("d") if r else None)
        except Exception:  # noqa: BLE001
            latest_trade_date = None
        latest_nav_date = None
        try:
            r = self._paper_rows(wctx, "SELECT MAX(trading_date) AS d FROM nav_history")
            latest_nav_date = (r[0].get("d") if r else None)
        except Exception:  # noqa: BLE001
            latest_nav_date = None
        latest_date = str(latest_nav_date or latest_trade_date or wctx.latest_complete_trading_day() or "")[:10] or None
        trades = self._paper_rows(wctx, "SELECT * FROM trades ORDER BY trading_date, account_id, trade_id") if latest_date else []
        orders = self._paper_rows(wctx, "SELECT * FROM orders ORDER BY trading_date, account_id, order_id") if latest_date else []
        return {"accounts": accounts, "trades": trades, "orders": orders, "latest_date": latest_date, "data_source": "paper.sqlite (read-only)"}

    def _fee_summary(self, trades: list[dict[str, Any]], date: str | None = None) -> dict[str, Any]:
        rows = [t for t in trades if not date or str(t.get("trading_date"))[:10] == date]
        out = {
            "n_trades": len(rows), "buy_count": 0, "sell_count": 0,
            "buy_notional_cny": 0.0, "sell_notional_cny": 0.0, "total_notional_cny": 0.0,
            "commission_cny": 0.0, "transfer_fee_cny": 0.0, "stamp_duty_cny": 0.0,
            "slippage_cost_cny": 0.0, "impact_cost_cny": 0.0, "total_cost_cny": 0.0,
            "total_execution_cost_cny": 0.0,
            "by_account": {},
        }
        for t in rows:
            side = str(t.get("side") or "").upper()
            notional = _num(t.get("notional")) or 0.0
            comm = _num(t.get("commission")) or 0.0
            transfer = _num(t.get("transfer_fee")) or 0.0
            stamp = _num(t.get("stamp_duty")) or 0.0
            slip = _num(t.get("slippage_cost")) or 0.0
            impact = _num(t.get("impact_cost")) or 0.0
            total = _num(t.get("total_cost"))
            if total is None:
                total = comm + transfer + stamp
            if side == "BUY":
                out["buy_count"] += 1
                out["buy_notional_cny"] += notional
            elif side == "SELL":
                out["sell_count"] += 1
                out["sell_notional_cny"] += notional
            out["total_notional_cny"] += notional
            out["commission_cny"] += comm
            out["transfer_fee_cny"] += transfer
            out["stamp_duty_cny"] += stamp
            out["slippage_cost_cny"] += slip
            out["impact_cost_cny"] += impact
            out["total_cost_cny"] += total
            out["total_execution_cost_cny"] += total + slip + impact
            aid = str(t.get("account_id"))
            b = out["by_account"].setdefault(aid, {"n_trades": 0, "notional_cny": 0.0, "commission_cny": 0.0, "transfer_fee_cny": 0.0, "stamp_duty_cny": 0.0, "slippage_cost_cny": 0.0, "total_cost_cny": 0.0, "total_execution_cost_cny": 0.0})
            b["n_trades"] += 1
            b["notional_cny"] += notional
            b["commission_cny"] += comm
            b["transfer_fee_cny"] += transfer
            b["stamp_duty_cny"] += stamp
            b["slippage_cost_cny"] += slip
            b["total_cost_cny"] += total
            b["total_execution_cost_cny"] += total + slip + impact
        for key in ("buy_notional_cny", "sell_notional_cny", "total_notional_cny", "commission_cny", "transfer_fee_cny", "stamp_duty_cny", "slippage_cost_cny", "impact_cost_cny", "total_cost_cny", "total_execution_cost_cny"):
            out[key] = round(out[key], 2)
        for b in out["by_account"].values():
            for k in ("notional_cny", "commission_cny", "transfer_fee_cny", "stamp_duty_cny", "slippage_cost_cny", "total_cost_cny", "total_execution_cost_cny"):
                b[k] = round(b[k], 2)
        return out

    def _market_reference(self, wctx: Any, date: str | None) -> dict[str, Any] | None:
        """Read-only index-bar reference for same-period comparison (CSI500 000905 / CSI300 / CSI2000)."""
        if wctx.mode == "DEMO" or not date:
            return None
        out: dict[str, Any] = {"date": date[:10], "indices": {}, "note": "computed from standardized index_bars raw prices (standard close-to-close and open-to-close); B002 matched first-day interval = open-to-close; ORIGINAL stored B002 placeholder (nav=1) preserved, derived v2 view used for excess"}
        try:
            import polars as pl

            base = wctx.mode_ctx.standardized_dir / "index_bars"
            for sym, label in (("000905", "CSI500"), ("000300", "CSI300"), ("932000", "CSI2000")):
                p = base / f"symbol={sym}.parquet"
                if not p.exists():
                    continue
                df = pl.read_parquet(p).sort("date")
                df = df.filter(pl.col("date") <= dt.date.fromisoformat(date[:10]))
                if df.height == 0:
                    continue
                last = df.tail(1).to_dicts()[0]
                prev = df.tail(2).head(1).to_dicts()[0] if df.height >= 2 else None
                o, c = _num(last.get("open")), _num(last.get("close"))
                pc = _num(prev.get("close")) if prev else None
                out["indices"][sym] = {
                    "label": label, "date": str(last.get("date")), "open": o, "close": c, "prev_close": pc,
                    "return_close_to_close": round((c / pc - 1.0), 8) if (c and pc) else None,
                    "return_open_to_close": round((c / o - 1.0), 8) if (c and o) else None,
                }
        except Exception as exc:  # noqa: BLE001
            out["error"] = type(exc).__name__
        return out

    def _execution_audit(self, wctx: Any, date: str | None, accounts: list[dict[str, Any]] | None = None, trades: list[dict[str, Any]] | None = None, orders: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Deterministic read-only audit of orders/fills/fees/cash for a date."""
        if wctx.mode == "DEMO" or not date:
            return {"available": False, "reason": "DEMO mode synthetic data has no real execution audit"}
        trade_rows = [t for t in (trades or []) if str(t.get("trading_date"))[:10] == date[:10]]
        order_rows = [o for o in (orders or []) if str(o.get("trading_date"))[:10] == date[:10]]
        try:
            import polars as pl
        except Exception:  # noqa: BLE001
            pl = None  # type: ignore[assignment]
        meta = wctx.stock_meta()
        lot_violations: list[dict[str, Any]] = []
        fee_mismatch = 0
        stamp_on_buy = 0
        buy_notional = 0.0
        for t in trade_rows:
            sym = str(t.get("symbol"))
            qty = int(t.get("quantity") or 0)
            side = str(t.get("side") or "").upper()
            notional = _num(t.get("notional")) or 0.0
            board = str((meta.get(sym) or {}).get("board") or "")
            bad_lot = False
            if qty <= 0:
                bad_lot = True
            elif sym.startswith("688") or board.lower() == "star":
                bad_lot = qty < 200
            elif sym.startswith(("8", "4", "92")) or board.lower() == "bse":
                bad_lot = qty < 100
            else:
                bad_lot = (qty % 100) != 0
            if bad_lot:
                lot_violations.append({"symbol": sym, "quantity": qty, "board": board or "unknown"})
            comm = _num(t.get("commission")) or 0.0
            transfer = _num(t.get("transfer_fee")) or 0.0
            stamp = _num(t.get("stamp_duty")) or 0.0
            total = _num(t.get("total_cost")) or 0.0
            exp_comm = max(5.0, notional * 0.0003)
            if abs(comm - exp_comm) > max(0.02, notional * 0.00001) or abs(total - (comm + transfer + stamp)) > 0.02:
                fee_mismatch += 1
            if side == "BUY":
                buy_notional += notional
                if stamp > 0:
                    stamp_on_buy += 1
        # fill vs reference / day high-low (raw bars read-only if available)
        slippage_vs_open_bps: list[float] = []
        fill_vs_order_reference_bps: list[float] = []
        above_high: list[dict[str, Any]] = []
        below_low: list[dict[str, Any]] = []
        bars_checked = 0
        bar_map: dict[str, tuple[float | None, float | None, float | None]] = {}
        if pl is not None:
            bars_dir = wctx.mode_ctx.standardized_dir / "stock_bars"
            d = dt.date.fromisoformat(date[:10])
            for sym in sorted({str(o.get("symbol")) for o in order_rows}):
                if not re.match(r"^[0-9]{6}$", sym):
                    continue
                p = bars_dir / f"symbol={sym}.parquet"
                if not p.exists():
                    continue
                try:
                    df = pl.read_parquet(p, columns=["date", "open", "high", "low"]).filter(pl.col("date") == d)
                    if df.height:
                        row = df.row(0, named=True)
                        bar_map[sym] = (_num(row.get("open")), _num(row.get("high")), _num(row.get("low")))
                except Exception:  # noqa: BLE001
                    continue
        for o in order_rows:
            ref = _num(o.get("reference_price"))
            fill = _num(o.get("average_fill_price"))
            sym = str(o.get("symbol"))
            if ref and fill and ref > 0:
                # orders.reference_price is the pre-open/prior reference, NOT the raw open: keep separately
                fill_vs_order_reference_bps.append((fill / ref - 1.0) * 10000.0)
            if sym in bar_map and fill is not None:
                op, hi, lo = bar_map[sym]
                if op and op > 0:
                    slippage_vs_open_bps.append((fill / op - 1.0) * 10000.0)
                bars_checked += 1
                if hi is not None and fill > hi + 1e-9:
                    above_high.append({"order_id": o.get("order_id"), "symbol": sym, "fill": fill, "high": hi, "bps_above_high": round((fill / hi - 1.0) * 10000.0, 2)})
                if lo is not None and fill < lo - 1e-9:
                    below_low.append({"order_id": o.get("order_id"), "symbol": sym, "fill": fill, "low": lo, "bps_below_low": round((1.0 - fill / lo) * 10000.0, 2)})
        status_counts: dict[str, int] = {}
        for o in order_rows:
            st = str(o.get("status"))
            status_counts[st] = status_counts.get(st, 0) + 1
        accts = [a for a in (accounts or []) if a.get("account_type") == "PAPER"] or (accounts or [])
        min_cash = min((_num(a.get("available_cash")) or 0.0 for a in accts), default=None)
        neg_cash = [a.get("account_id") for a in accts if (_num(a.get("available_cash")) or 0.0) < -0.005]
        idem = [t.get("idempotency_key") for t in trade_rows if t.get("idempotency_key")]
        return {
            "available": True, "date": date[:10],
            "orders": {"n": len(order_rows), "status_counts": status_counts, "n_filled": status_counts.get("FILLED", 0)},
            "trades": {"n": len(trade_rows), "buy_count": sum(1 for t in trade_rows if str(t.get("side")).upper() == "BUY"), "sell_count": sum(1 for t in trade_rows if str(t.get("side")).upper() == "SELL"), "buy_notional_cny": round(buy_notional, 2), "duplicate_idempotency_keys": len(idem) - len(set(idem))},
            "checks": {
                "lot_violations": len(lot_violations), "lot_violations_sample": lot_violations[:5],
                "fee_mismatch_count": fee_mismatch, "stamp_duty_on_buy_count": stamp_on_buy,
                "negative_cash_accounts": neg_cash, "min_available_cash_cny": round(min_cash, 2) if min_cash is not None else None,
                "fill_vs_open_bps": {"min": round(min(slippage_vs_open_bps), 2) if slippage_vs_open_bps else None, "max": round(max(slippage_vs_open_bps), 2) if slippage_vs_open_bps else None, "mean": round(sum(slippage_vs_open_bps) / len(slippage_vs_open_bps), 2) if slippage_vs_open_bps else None, "basis": "average_fill_price vs raw stock_bars.open (theoretical open + adverse slippage)"},
                "fill_vs_order_reference_bps": {"min": round(min(fill_vs_order_reference_bps), 2) if fill_vs_order_reference_bps else None, "max": round(max(fill_vs_order_reference_bps), 2) if fill_vs_order_reference_bps else None, "mean": round(sum(fill_vs_order_reference_bps) / len(fill_vs_order_reference_bps), 2) if fill_vs_order_reference_bps else None, "basis": "average_fill_price vs orders.reference_price (pre-open/prior reference, NOT raw open; includes overnight gap — not execution slippage)"},
                "bars_checked": bars_checked, "fills_above_day_high": len(above_high), "fills_above_high_sample": above_high[:5], "fills_below_day_low": len(below_low), "fills_below_low_sample": below_low[:5],
            },
            "caveats": [
                "All fills are THEORETICAL_OPEN simulation at the raw open plus adverse slippage (fill_vs_open_bps ≈ +5 bps for BUY); orders.reference_price is an older pre-open reference and must not be used as slippage. 100% filled does NOT imply real-market fillability.",
                "V2 separates execution_price (= raw open) from effective_price (incl. slippage); high/low are used only for post-trade audit and never clip fills.",
                "No auction volume / queue / participation / calibrated impact was modeled; historical limit prices and opening auction volume are data gaps.",
                "Limit-status dataset does not cover 2026-12-30; suspension/ST tri-state limits apply (ST SH/BJ unknown).",
            ],
            "execution_model_v2": {
                "schema": "quantlab.execution_model.v2",
                "note": "V2 reference/execution price = raw open; effective price includes adverse slippage/impact once; the 23 fills above day high are effective prices when open=high (22/23) plus one 301322 case; execution_price above high = 0 in V2 replay.",
                "legacy_fills_above_high_effective": len(above_high),
            },
            "high_low_usage": "post_trade_audit_only",
        }

    def _benchmark_context(self, wctx: Any, date: str | None) -> dict[str, Any]:
        """Derived v2 benchmark + accounting checks (compact, read-only)."""
        out: dict[str, Any] = {"available": False}
        if wctx.mode == "DEMO":
            return {"available": False, "status": "SYNTHETIC_DEMO", "reason": "DEMO synthetic dataset; no real benchmark"}
        try:
            from quantlab.web.services.benchmark import get_benchmark_view
            from quantlab.web.services.reconciliation import get_reconciliation_view

            bv = get_benchmark_view(wctx, date=date)
            rv = get_reconciliation_view(wctx, date=date)
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "status": "UNAVAILABLE", "reason": type(exc).__name__}
        out = {
            "available": bool(bv.get("available")),
            "schema": bv.get("schema"), "view_label": bv.get("view_label"), "status": bv.get("status"), "reason": bv.get("reason"),
            "trading_date": bv.get("trading_date"), "previous_trading_day": bv.get("previous_trading_day"),
            "aggregate": bv.get("aggregate"),
            "accounts": bv.get("accounts") or {},
            "benchmarks": {k: {kk: v.get(kk) for kk in ("account_id", "strategy_id", "benchmark_id", "status", "benchmark_status", "benchmark_reason", "interval", "is_first_day", "matched_interval_return", "benchmark_return", "standard_daily_return", "open_to_close_return", "close_to_close_return", "evaluable", "reason", "reference", "authoritative_nav", "authoritative_prev_nav", "authoritative_daily_return", "authoritative_status", "authoritative_reason", "authoritative_source", "stored_nav", "stored_nav_is_placeholder", "stored_placeholder", "placeholder_dates", "original_stored_nav", "derived_nav", "original_daily_return", "derived_daily_return", "cumulative_return", "benchmark_source", "restatement_reason", "calculation_version", "matched_interval") if kk in v} for k, v in (bv.get("benchmarks") or {}).items()},
            "formulas": bv.get("formulas"),
            "restatement": bv.get("restatement"),
            "source": bv.get("source"),
            "accounting": {
                "status": rv.get("status"), "level": rv.get("level"), "ok": rv.get("ok"), "date": rv.get("date"),
                "publishable_absolute": rv.get("publishable_absolute"), "excess_publishable": rv.get("excess_publishable"),
                "summary": rv.get("summary"), "errors": (rv.get("errors") or [])[:20], "warnings": (rv.get("warnings") or [])[:20],
                "accounts": {k: {kk: v.get(kk) for kk in ("status", "ok", "valid", "n_errors", "n_warnings", "errors", "warnings", "totals") if kk in v} for k, v in (rv.get("accounts") or {}).items()},
                "source": rv.get("source"),
            },
        }
        return out

    def _get_account_summary(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        data = self._accounts_data(wctx)
        date = str(args.get("date") or data["latest_date"] or wctx.latest_complete_trading_day() or "")[:10]
        include_fees = bool(args.get("include_fees", True))
        accounts = data["accounts"]
        if wctx.mode != "DEMO" and date:
            # per-date truth from nav_history where available (deterministic read)
            nav = self._paper_rows(wctx, "SELECT * FROM nav_history WHERE trading_date=? ORDER BY account_id", (date,))
            nav_by = {str(r["account_id"]): r for r in nav}
            for a in accounts:
                n = nav_by.get(str(a["account_id"]))
                if n:
                    a["nav_total_equity"] = _num(n.get("total_equity"))
                    a["nav_daily_pnl"] = _num(n.get("daily_pnl"))
                    a["nav_daily_return"] = _num(n.get("daily_return"))
                    a["nav"] = _num(n.get("nav")) if a.get("nav") is None else a.get("nav")
        paper = [a for a in accounts if a.get("account_type") == "PAPER"]
        bench = [a for a in accounts if a.get("account_type") != "PAPER"]
        if args.get("account_id"):
            aid = str(args["account_id"])
            matched = [a for a in accounts if a.get("account_id") == aid]
            if not matched:
                raise LookupError(f"account {aid} not found")
            paper = [a for a in matched if a.get("account_type") == "PAPER"]
            bench = [a for a in matched if a.get("account_type") != "PAPER"]
        sum_daily = sum((a.get("daily_pnl") or 0.0) for a in paper)
        sum_nav_daily = sum((a.get("nav_daily_pnl") or 0.0) for a in paper if a.get("nav_daily_pnl") is not None)
        has_nav_daily = any(a.get("nav_daily_pnl") is not None for a in paper)
        total_equity = sum((a.get("total_equity") or 0.0) for a in paper)
        initial = sum((a.get("initial_capital") or 0.0) for a in paper)
        identity_checks = []
        for a in paper:
            eq = a.get("total_equity") or 0.0
            c = (a.get("available_cash") or 0.0) + (a.get("frozen_cash") or 0.0) + (a.get("unsettled_cash") or 0.0) + (a.get("market_value") or 0.0)
            identity_checks.append({"account_id": a.get("account_id"), "cash_plus_market_value": round(c, 2), "total_equity": round(eq, 2), "diff": round(eq - c, 2), "ok": abs(eq - c) <= 0.05})
        fee_summary = self._fee_summary(data["trades"], date) if include_fees else None
        if fee_summary is not None and args.get("account_id"):
            aid = str(args["account_id"])
            # recompute for single account
            acc_trades = [t for t in data["trades"] if str(t.get("account_id")) == aid]
            fee_summary = self._fee_summary(acc_trades, date)
        no_cost_analysis = None
        if fee_summary is not None:
            explicit_fees = round(fee_summary["commission_cny"] + fee_summary["stamp_duty_cny"] + fee_summary["transfer_fee_cny"] + fee_summary["impact_cost_cny"], 2)
            all_exec_cost = round(explicit_fees + fee_summary["slippage_cost_cny"], 2)
            pnl_excl_explicit = round(sum_daily + explicit_fees, 2)
            pnl_excl_all = round(sum_daily + all_exec_cost, 2)
            no_cost_analysis = {
                "actual_daily_pnl_cny": round(sum_daily, 2),
                "explicit_fees_and_impact_cny": explicit_fees,
                "slippage_cost_cny": round(fee_summary["slippage_cost_cny"], 2),
                "total_execution_cost_cny": all_exec_cost,
                "pnl_excluding_explicit_fees_only_cny": pnl_excl_explicit,
                "return_excluding_explicit_fees_only": (pnl_excl_explicit / initial) if initial > 0 else None,
                "pnl_excluding_all_execution_costs_cny": pnl_excl_all,
                "return_excluding_all_execution_costs": (pnl_excl_all / initial) if initial > 0 else None,
                "definition": "excluding explicit fees only keeps actual fill prices (slippage embedded in fill price); excluding all execution costs adds back slippage + impact + commission + stamp duty + transfer fee, i.e. assumes fills at raw opening price with zero costs",
                "note": "slippage is embedded once in effective fill prices, not a separate cash deduction; both views disclosed to avoid double counting",
            }
        orders_date = [o for o in data["orders"] if not date or str(o.get("trading_date"))[:10] == date]
        if args.get("account_id"):
            orders_date = [o for o in orders_date if str(o.get("account_id")) == str(args["account_id"])]
        order_status_counts: dict[str, int] = {}
        for o in orders_date:
            st = str(o.get("status") or "UNKNOWN")
            order_status_counts[st] = order_status_counts.get(st, 0) + 1
        out_accounts = []
        for a in paper + bench:
            out_accounts.append({
                k: (round(v, 2) if isinstance(v, float) and k not in ("nav", "nav_daily_return") else v)
                for k, v in a.items()
            })
        reconciliation = {
            "sum_account_daily_pnl_cny": round(sum_daily, 2),
            "sum_nav_history_daily_pnl_cny": round(sum_nav_daily, 2) if has_nav_daily else None,
            "accounts_vs_nav_history_diff_cny": round(sum_daily - sum_nav_daily, 2) if has_nav_daily else None,
            "accounts_vs_nav_history_matches": (abs(sum_daily - sum_nav_daily) <= 0.01) if has_nav_daily else None,
            "sum_total_equity_cny": round(total_equity, 2),
            "sum_initial_capital_cny": round(initial, 2),
            "sum_cumulative_pnl_cny": round(total_equity - initial, 2),
            "identity_checks": identity_checks,
            "all_identities_ok": all(c["ok"] for c in identity_checks) if identity_checks else None,
        }
        citations = [{"type": "paper_accounts", "source": data["data_source"], "date": date, "route": "/paper"}]
        market_ref = self._market_reference(wctx, date)
        execution_audit = self._execution_audit(wctx, date, accounts=accounts, trades=data["trades"], orders=data["orders"])
        bm_ctx = self._benchmark_context(wctx, date)
        bm_accounts = bm_ctx.get("accounts") or {}
        for a in out_accounts:
            aid = str(a.get("account_id"))
            if aid in bm_accounts:
                b = bm_accounts[aid]
                a.update({
                    "benchmark_return": b.get("benchmark_return"), "benchmark_interval": b.get("benchmark_interval"),
                    "benchmark_status": b.get("benchmark_status"), "benchmark_reason": b.get("benchmark_reason"),
                    "standard_csi500_daily_return": b.get("standard_daily_return"),
                    "absolute_return": b.get("absolute_return"),
                    "arithmetic_excess_return": b.get("arithmetic_excess_return"),
                    "geometric_relative_return": b.get("geometric_relative_return"),
                    "stored_benchmark_nav": b.get("stored_benchmark_nav"),
                    "stored_benchmark_nav_is_placeholder": b.get("stored_benchmark_nav_is_placeholder"),
                })
            elif aid in (bm_ctx.get("benchmarks") or {}):
                b = bm_ctx["benchmarks"][aid]
                a.update({"benchmark_status": b.get("status"), "benchmark_return": b.get("matched_interval_return"), "benchmark_interval": b.get("interval"), "benchmark_standard_daily_return": b.get("standard_daily_return")})
        agg = bm_ctx.get("aggregate") or {}
        if agg:
            reconciliation["benchmark"] = {
                "status": bm_ctx.get("status"), "interval": agg.get("benchmark_interval"), "view_label": bm_ctx.get("view_label"),
                "aggregate_absolute_return": agg.get("absolute_return"), "aggregate_benchmark_return": agg.get("benchmark_return"),
                "aggregate_arithmetic_excess_return": agg.get("arithmetic_excess_return"),
                "aggregate_geometric_relative_return": agg.get("geometric_relative_return"),
                "standard_csi500_return": agg.get("standard_csi500_return"),
                "matched_csi500_return": agg.get("matched_csi500_return"),
                "matched_equal_weight_return": agg.get("matched_equal_weight_return"),
                "stored_placeholder_count": sum(1 for a in out_accounts if a.get("stored_benchmark_nav_is_placeholder")),
                "reason": bm_ctx.get("reason"), "formulas": bm_ctx.get("formulas"),
            }
        accounting = bm_ctx.get("accounting") or {}
        summary = (
            f"{len(paper)} 个 PAPER 账户在 {date} 合计日盈亏 {round(sum_daily, 2):,.2f} 元（权益 {round(total_equity, 2):,.2f} / 初始 {round(initial, 2):,.2f}）。"
            + (f" 费用合计：佣金 {fee_summary['commission_cny']:,.2f}、过户费 {fee_summary['transfer_fee_cny']:,.2f}、印花税 {fee_summary['stamp_duty_cny']:,.2f}、滑点 {fee_summary['slippage_cost_cny']:,.2f}。" if fee_summary else "")
            + (f" 订单状态：{order_status_counts}。" if order_status_counts else "")
            + (f" 基准（{agg.get('benchmark_interval')}，{bm_ctx.get('status')}）：中证500 {agg.get('benchmark_return'):.4%}，等权市场 {agg.get('matched_equal_weight_return'):.4%}，组合绝对 {agg.get('absolute_return'):.4%}，算术超额 {agg.get('arithmetic_excess_return'):.4%}，几何相对 {agg.get('geometric_relative_return'):.4%}。" if agg and agg.get("benchmark_return") is not None and agg.get("absolute_return") is not None else (f" 基准不可用：{bm_ctx.get('reason')}。" if bm_ctx.get("status") not in ("READY", None) else ""))
            + (f" 独立账务核验：{accounting.get('status')}/level={accounting.get('level')}（errors={len(accounting.get('errors') or [])}, warnings={len(accounting.get('warnings') or [])}; publishable_absolute={accounting.get('publishable_absolute')}, excess_publishable={accounting.get('excess_publishable')}）。" if accounting else "")
        )
        return {
            "summary": summary,
            "data": {
                "date": date, "accounts": out_accounts, "paper_accounts": [a for a in out_accounts if a.get("account_type") == "PAPER"],
                "benchmark_accounts": [a for a in out_accounts if a.get("account_type") != "PAPER"],
                "totals": {"n_paper_accounts": len(paper), "sum_daily_pnl_cny": round(sum_daily, 2), "sum_total_equity_cny": round(total_equity, 2), "sum_initial_capital_cny": round(initial, 2), "sum_cumulative_pnl_cny": round(total_equity - initial, 2)},
                "fee_summary": fee_summary, "no_cost_analysis": no_cost_analysis, "order_status_counts": order_status_counts,
                "execution_audit": execution_audit, "market_reference": market_ref,
                "benchmark": bm_ctx, "accounting_reconciliation": accounting,
                "reconciliation": reconciliation, "data_source": data["data_source"],
            },
            "citations": citations,
        }

    def _get_account_positions(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import paper as svc_paper

        limit = max(1, min(int(args.get("limit") or 50), 100))
        res = svc_paper.list_positions(wctx, account_id=str(args["account_id"]), limit=limit)
        if res is None:
            raise LookupError(f"account {args['account_id']} not found")
        items = (res.get("items") or [])[:limit]
        total_mv = sum((_num(p.get("market_value_cny", p.get("market_value"))) or 0.0) for p in items)
        summary = f"账户 {args['account_id']} 返回 {len(items)} 条持仓（显示上限 {limit}，共 {res.get('total')} 条），市值合计 {total_mv:,.2f}。"
        return {"summary": summary, "data": {"account_id": args["account_id"], "total": res.get("total"), "items": items}, "citations": [{"type": "positions", "id": str(args["account_id"]), "source": "paper.sqlite (read-only)", "route": f"/paper/accounts/{args['account_id']}"}]}

    def _get_account_performance(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import paper as svc_paper

        res = svc_paper.performance(wctx, str(args["account_id"]), range_=args.get("range") or "ALL")
        if res is None:
            raise LookupError(f"account {args['account_id']} not found")
        data = res.get("data") if isinstance(res.get("data"), dict) else res
        # Keep compact summary; do not dump full nav points
        metrics = data.get("metrics") or data.get("summary") or {}
        points = data.get("points") or data.get("series") or []
        latest_pt = points[-1] if isinstance(points, list) and points else None
        ref_date = str((latest_pt or {}).get("date") or (latest_pt or {}).get("trading_date") or wctx.latest_complete_trading_day() or "")[:10]
        bm_ctx = self._benchmark_context(wctx, ref_date)
        bm_acct = (bm_ctx.get("accounts") or {}).get(str(args["account_id"])) or (bm_ctx.get("benchmarks") or {}).get(str(args["account_id"])) or None
        out = {
            "account_id": args["account_id"], "range": args.get("range") or "ALL",
            "metrics": metrics if isinstance(metrics, dict) else {},
            "n_points": len(points) if isinstance(points, list) else None,
            "benchmark": data.get("benchmark"),
            "benchmark_v2": bm_acct,
            "benchmark_view": {k: bm_ctx.get(k) for k in ("status", "view_label", "trading_date", "aggregate", "restatement") if k in bm_ctx},
            "market_reference": self._market_reference(wctx, ref_date),
            "latest_point": latest_pt,
            "first_point": points[0] if isinstance(points, list) and points else None,
        }
        summary = f"账户 {args['account_id']} 区间 {(args.get('range') or 'ALL')} 表现：{json.dumps(metrics, ensure_ascii=False, default=str)[:260] if metrics else '详细指标见数据'}。"
        return {"summary": summary, "data": out, "citations": [{"type": "performance", "id": str(args["account_id"]), "source": "paper.sqlite (read-only)", "route": f"/paper/accounts/{args['account_id']}"}]}

    def _get_account_daily_pnl(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        data = self._accounts_data(wctx)
        date = str(args.get("date") or data["latest_date"] or "")[:10]
        aid = args.get("account_id")
        known_ids = {str(a.get("account_id")) for a in data["accounts"]}
        if aid and str(aid) not in known_ids:
            raise LookupError(f"account {aid} not found")
        accounts = [a for a in data["accounts"] if a.get("account_type") == "PAPER"]
        if aid:
            accounts = [a for a in data["accounts"] if a.get("account_id") == str(aid)]
        per_account = [{"account_id": a["account_id"], "strategy_id": a.get("strategy_id"), "daily_pnl_cny": round(a.get("daily_pnl") or 0.0, 2), "total_equity_cny": round(a.get("total_equity") or 0.0, 2), "nav": a.get("nav")} for a in accounts]
        nav_rows: list[dict[str, Any]] = []
        if wctx.mode != "DEMO":
            rows = self._paper_rows(wctx, "SELECT account_id, trading_date, nav, total_equity, daily_return, daily_pnl, drawdown FROM nav_history ORDER BY trading_date DESC, account_id")
            # date series per account
            by_acc: dict[str, list[dict[str, Any]]] = {}
            for r in rows:
                if aid and str(r["account_id"]) != str(aid):
                    continue
                by_acc.setdefault(str(r["account_id"]), []).append({
                    "trading_date": str(r["trading_date"])[:10], "nav": _r(r.get("nav"), 6), "total_equity": _r(r.get("total_equity")),
                    "daily_return": _r(r.get("daily_return"), 8), "daily_pnl": _r(r.get("daily_pnl")), "drawdown": _r(r.get("drawdown"), 8),
                })
            nav_rows = [{"account_id": k, "points": v[: max(1, min(int(args.get("limit") or 10), 60))]} for k, v in by_acc.items()]
            if aid:
                nav_date = self._paper_rows(wctx, "SELECT account_id, daily_pnl FROM nav_history WHERE trading_date=? AND account_id=?", (date, str(aid)))
            else:
                nav_date = self._paper_rows(wctx, "SELECT account_id, daily_pnl FROM nav_history WHERE trading_date=?", (date,))
            nav_sum = round(sum((_num(r.get("daily_pnl")) or 0.0) for r in nav_date if not aid or str(r["account_id"]) == str(aid)), 2)
            nav_by = {str(r["account_id"]): _r(r.get("daily_pnl")) for r in nav_date}
        else:
            nav_sum = None
            nav_by = {}
        acct_sum = round(sum(p["daily_pnl_cny"] for p in per_account), 2)
        recon = {
            "date": date, "sum_accounts_daily_pnl_cny": acct_sum, "sum_nav_history_daily_pnl_cny": nav_sum,
            "diff_cny": round(acct_sum - nav_sum, 2) if nav_sum is not None else None,
            "matches": (abs(acct_sum - nav_sum) <= 0.01) if nav_sum is not None else None,
            "per_account_nav_daily_pnl": nav_by,
        }
        summary = f"{date} 账户日盈亏合计 {acct_sum:,.2f} 元" + (f"（nav_history 核对 {nav_sum:,.2f} 元，差 {recon['diff_cny']:.2f} 元）" if nav_sum is not None else "（DEMO 合成数据，无 nav_history 核对）") + "。"
        return {"summary": summary, "data": {"per_account": per_account, "nav_series": nav_rows, "reconciliation": recon}, "citations": [{"type": "daily_pnl", "source": data["data_source"], "date": date, "route": "/paper"}]}

    def _get_account_attribution(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import paper as svc_paper

        aid_arg = args.get("account_id")
        if aid_arg and str(aid_arg).upper() == "ALL":
            rows_out = []
            accs = self._accounts_data(wctx)["accounts"]
            for a in accs:
                if a.get("account_type") != "PAPER":
                    continue
                rr = svc_paper.attribution(wctx, account_id=str(a["account_id"]), date=args.get("date"), limit=1)
                if rr and rr.get("available"):
                    lt = rr.get("latest") or {}
                    pnl = lt.get("actual_daily_pnl_cny", lt.get("actual_daily_pnl"))
                    if pnl is None:
                        pnl = a.get("daily_pnl")
                    rows_out.append({
                        "account_id": a["account_id"], "strategy_id": a.get("strategy_id"), "trading_date": lt.get("trading_date"),
                        "account_daily_pnl_cny": pnl,
                        "actual_daily_pnl_cny": pnl,
                        "residual_cny": lt.get("residual_cny", lt.get("residual")) if lt.get("residual_cny") is not None else pnl,
                        "status": lt.get("status"),
                        "components": lt.get("components"), "note": lt.get("note"), "latest": lt,
                    })
            first_day_note = "首日开盘建仓归因（FIRST_DAY_OPEN_BUILD：隔夜=0、日内开→收、滑点、佣金、过户费、残差）；" if any(r.get("status") == "FIRST_DAY_OPEN_BUILD" for r in rows_out) else ""
            # deterministic aggregate across PAPER accounts (sum of mutually exclusive components)
            agg_comp = {k: 0.0 for k in ("overnight_pnl_cny", "intraday_market_pnl_cny", "commission_cny", "stamp_duty_cny", "transfer_fee_cny", "slippage_cny", "market_impact_cny", "corporate_action_cny", "delisting_cny", "residual_cny")}
            agg_pnl = 0.0
            agg_initial = 0.0
            top_det: dict[str, dict[str, Any]] = {}
            top_con: dict[str, dict[str, Any]] = {}
            bm_ref = None
            for a in accs:
                if a.get("account_type") != "PAPER":
                    continue
                agg_initial += float(a.get("initial_capital") or 0.0)
            for row in rows_out:
                lt = row.get("latest") or {}
                comps = lt.get("components") or {}
                for k in agg_comp:
                    v = comps.get(k)
                    if isinstance(v, (int, float)):
                        agg_comp[k] += float(v)
                if isinstance(lt.get("actual_daily_pnl_cny"), (int, float)):
                    agg_pnl += float(lt["actual_daily_pnl_cny"])
                if bm_ref is None and lt.get("benchmark_relative_view"):
                    bm_ref = lt.get("benchmark_relative_view")
                for c in (lt.get("top_detractors") or []):
                    sym = str(c.get("symbol"))
                    t = top_det.setdefault(sym, {"symbol": sym, "name": c.get("name"), "contribution_cny": 0.0, "accounts": []})
                    t["contribution_cny"] += float(c.get("contribution_cny") or 0.0)
                    t["accounts"].append(row["account_id"])
                for c in (lt.get("top_contributors") or []):
                    sym = str(c.get("symbol"))
                    t = top_con.setdefault(sym, {"symbol": sym, "name": c.get("name"), "contribution_cny": 0.0, "accounts": []})
                    t["contribution_cny"] += float(c.get("contribution_cny") or 0.0)
                    t["accounts"].append(row["account_id"])
            agg_comp = {k: round(v, 2) for k, v in agg_comp.items()}
            agg_abs_ret = (agg_pnl / agg_initial) if agg_initial > 0 else None
            bm_ret = bm_ref.get("benchmark_return") if bm_ref else None
            agg_arith = (agg_abs_ret - bm_ret) if (agg_abs_ret is not None and bm_ret is not None and bm_ref.get("benchmark_status") == "READY") else None
            agg_geo = ((1 + agg_abs_ret) / (1 + bm_ret) - 1) if (agg_arith is not None and (1 + bm_ret) != 0) else None
            explicit_cost = round(-(agg_comp["commission_cny"] + agg_comp["stamp_duty_cny"] + agg_comp["transfer_fee_cny"] + agg_comp["market_impact_cny"]), 2)
            all_cost = round(explicit_cost - agg_comp["slippage_cny"], 2)
            aggregate = {
                "n_accounts": len(rows_out), "sum_actual_daily_pnl_cny": round(agg_pnl, 2), "sum_initial_capital_cny": round(agg_initial, 2),
                "components": agg_comp,
                "sum_components_plus_residual_cny": round(sum(agg_comp.values()), 2),
                "identity_matches": abs(sum(agg_comp.values()) - agg_pnl) <= 0.5,
                "cost_summary": {
                    "commission_cny": agg_comp["commission_cny"], "stamp_duty_cny": agg_comp["stamp_duty_cny"],
                    "transfer_fee_cny": agg_comp["transfer_fee_cny"], "slippage_cny": agg_comp["slippage_cny"],
                    "market_impact_cny": agg_comp["market_impact_cny"],
                    "explicit_fees_and_impact_cny": -explicit_cost, "total_execution_cost_cny": -all_cost,
                    "share_of_loss_from_all_execution_costs": (all_cost / abs(agg_pnl)) if abs(agg_pnl) > 1e-9 else None,
                    "share_of_loss_from_explicit_fees_only": (explicit_cost / abs(agg_pnl)) if abs(agg_pnl) > 1e-9 else None,
                },
                "market_price_move_vs_costs": {
                    "intraday_market_pnl_cny": agg_comp["intraday_market_pnl_cny"],
                    "overnight_pnl_cny": agg_comp["overnight_pnl_cny"],
                    "total_execution_cost_cny": -all_cost,
                    "explanation": "intraday_market_pnl is the open→close market move on end holdings; slippage/impact/fees are separate additive costs; residual is disclosed",
                },
                "benchmark_relative_view": {
                    "benchmark_status": bm_ref.get("benchmark_status") if bm_ref else None,
                    "benchmark_interval": bm_ref.get("benchmark_interval") if bm_ref else None,
                    "benchmark_return": bm_ret, "absolute_return": agg_abs_ret,
                    "arithmetic_excess_return": agg_arith, "geometric_relative_return": agg_geo,
                    "note": "aggregate absolute return = sum actual daily PnL / sum initial capital; matched benchmark interval return; not added to attribution components",
                },
                "top_detractors_aggregated": sorted(top_det.values(), key=lambda x: x["contribution_cny"])[:10],
                "top_contributors_aggregated": sorted(top_con.values(), key=lambda x: -x["contribution_cny"])[:10],
            }
            summary = f"全部 {len(rows_out)} 个 PAPER 账户归因：{first_day_note}各项为互斥可加项，残差保留并披露；基准相对收益为独立说明视图，不重复计入。"
            return {"summary": summary, "data": {"accounts": rows_out, "aggregate": aggregate}, "citations": [{"type": "attribution", "source": "attribution table (paper.sqlite read-only)", "route": "/paper?tab=attribution"}]}
        res = svc_paper.attribution(wctx, account_id=aid_arg, date=args.get("date"), limit=5)
        if not res or not res.get("available"):
            return {"summary": "尚无归因数据可用。", "data": {"available": False}, "citations": []}
        latest = res.get("latest") or {}
        account_id = res.get("account_id") or args.get("account_id")
        data = {
            "account_id": account_id, "available_dates": (res.get("available_dates") or [])[:10],
            "latest": latest, "caveats": res.get("caveats") or [],
        }
        rec = latest.get("reconciliation") or {}
        summary = f"账户 {account_id} {latest.get('trading_date')} 归因：日盈亏 {latest.get('actual_daily_pnl_cny')}，残差 {latest.get('residual_cny')}，核对通过={rec.get('matches_actual_daily_pnl')}。"
        return {"summary": summary, "data": data, "citations": [{"type": "attribution", "id": str(account_id), "source": "attribution table (paper.sqlite read-only)", "date": latest.get("trading_date"), "route": f"/paper/accounts/{account_id}"}]}

    def _get_account_risk(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import paper as svc_paper

        res = svc_paper.risk(wctx, account_id=args.get("account_id"), end=args.get("date"), limit=50, latest_only=True)
        items = res.get("items") or []
        latest_by_account: dict[str, Any] = {}
        for r in items:
            aid = str(r.get("account_id"))
            latest_by_account.setdefault(aid, {"account_id": aid, "trading_date": r.get("trading_date"), "metrics": r.get("metrics"), "n_alerts": len(r.get("alerts") or [])})
        alerts = [a for a in (res.get("alerts") or []) if not args.get("account_id") or str(a.get("account_id")) == str(args["account_id"])][:30]
        summary = f"风险快照覆盖 {len(latest_by_account)} 个账户，风险告警 {len(alerts)} 条。"
        return {"summary": summary, "data": {"accounts": list(latest_by_account.values()), "alerts": alerts}, "citations": [{"type": "risk", "source": "risk_snapshots/risk_alerts (read-only)", "route": "/paper?tab=risk"}]}

    def _get_order_details(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import paper as svc_paper

        if args.get("order_id"):
            o = svc_paper.get_order(wctx, str(args["order_id"]))
            if o is None:
                raise LookupError(f"order {args['order_id']} not found")
            out = {k: v for k, v in o.items() if k not in ("raw",)}
            summary = f"订单 {args['order_id']}：{out.get('status')} {out.get('side')} {out.get('symbol')} 数量 {out.get('filled_quantity')}/{out.get('requested_quantity')} 均价 {out.get('average_fill_price')}。"
            return {"summary": summary, "data": out, "citations": [{"type": "order", "id": str(args["order_id"]), "source": "orders/trades (read-only)", "route": f"/paper?tab=orders&order_id={args['order_id']}"}]}
        limit = max(1, min(int(args.get("limit") or 50), 100))
        res = svc_paper.list_orders(wctx, account_id=args.get("account_id"), status=args.get("status"), start=args.get("date"), end=args.get("date"), limit=limit)
        items = res.get("items") or []
        status_counts: dict[str, int] = {}
        for o in items:
            st = str(o.get("status"))
            status_counts[st] = status_counts.get(st, 0) + 1
        date = args.get("date")
        audit = None
        if wctx.mode != "DEMO":
            acct_data = self._accounts_data(wctx)
            audit = self._execution_audit(wctx, str(date or acct_data.get("latest_date") or "")[:10], accounts=acct_data["accounts"], trades=acct_data["trades"], orders=acct_data["orders"])
        summary = f"返回 {len(items)} 条订单（共 {res.get('total')}），状态分布 {status_counts}。" + (f" 执行审计：成交 {audit['trades']['n']} 笔，费用不匹配 {audit['checks']['fee_mismatch_count']}，手数违规 {audit['checks']['lot_violations']}，高于当日最高价 {audit['checks']['fills_above_day_high']}。" if audit and audit.get("available") else "")
        return {"summary": summary, "data": {"total": res.get("total"), "status_counts": status_counts, "items": items[:limit], "execution_audit": audit}, "citations": [{"type": "orders", "source": "paper.sqlite (read-only)", "route": "/paper?tab=orders"}]}

    def _get_rejected_orders(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import paper as svc_paper

        limit = max(1, min(int(args.get("limit") or 100), 100))
        out_items = []
        total = 0
        for st in ("REJECTED", "DEFERRED", "CANCELLED"):
            res = svc_paper.list_orders(wctx, status=st, start=args.get("date"), end=args.get("date"), limit=limit)
            total += int(res.get("total") or 0)
            out_items.extend(res.get("items") or [])
        summary = f"未成交/异常订单共 {total} 条（REJECTED/DEFERRED/CANCELLED）。" if total else "未发现被拒绝、递延或取消的订单。"
        return {"summary": summary, "data": {"total": total, "items": out_items[:limit]}, "citations": [{"type": "orders", "source": "paper.sqlite (read-only)", "route": "/paper?tab=orders&status=REJECTED"}]}

    def _compare_accounts(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import paper as svc_paper

        data = self._accounts_data(wctx)
        paper = [a for a in data["accounts"] if a.get("account_type") == "PAPER"]
        ids = args.get("account_ids") or [a["account_id"] for a in paper]
        rows = []
        cdate = str(args.get("date") or data["latest_date"] or "")[:10]
        bm_ctx = self._benchmark_context(wctx, cdate)
        bm_accounts = bm_ctx.get("accounts") or {}
        fee = self._fee_summary(data["trades"], cdate)
        for a in data["accounts"]:
            if str(a.get("account_id")) not in {str(i) for i in ids}:
                continue
            perf: dict[str, Any] = {}
            try:
                p = svc_paper.performance(wctx, str(a["account_id"]), range_="ALL")
                if p:
                    pd = p.get("data") if isinstance(p.get("data"), dict) else p
                    perf = pd.get("metrics") or pd.get("summary") or {}
            except Exception:  # noqa: BLE001
                perf = {}
            b_acct = bm_accounts.get(str(a.get("account_id"))) or {}
            rows.append({
                "account_id": a.get("account_id"), "strategy_id": a.get("strategy_id"), "account_type": a.get("account_type"),
                "total_equity": round(a.get("total_equity") or 0.0, 2), "daily_pnl": round(a.get("daily_pnl") or 0.0, 2),
                "cumulative_pnl": round(a.get("cumulative_pnl") or 0.0, 2), "daily_return": _r((a.get("daily_pnl") or 0.0) / (a.get("initial_capital") or 1.0), 8),
                "fees_cny": (fee.get("by_account") or {}).get(str(a.get("account_id")), {}).get("total_cost_cny"),
                "performance_metrics": perf if isinstance(perf, dict) else {},
                "benchmark_return": b_acct.get("benchmark_return"), "benchmark_interval": b_acct.get("benchmark_interval"),
                "benchmark_status": b_acct.get("benchmark_status"),
                "arithmetic_excess_return": b_acct.get("arithmetic_excess_return"),
                "geometric_relative_return": b_acct.get("geometric_relative_return"),
                "standard_csi500_daily_return": b_acct.get("standard_daily_return"),
                "status": a.get("status"),
            })
        rows_sorted = sorted(rows, key=lambda x: (-(x["cumulative_pnl"] or 0.0)))
        market_ref = self._market_reference(wctx, cdate)
        agg = bm_ctx.get("aggregate") or {}
        beat = [r for r in rows_sorted if r.get("arithmetic_excess_return") is not None and r["arithmetic_excess_return"] > 0]
        below = [r for r in rows_sorted if r.get("arithmetic_excess_return") is not None and r["arithmetic_excess_return"] <= 0]
        summary = "账户对比：" + "；".join(f"{r['account_id']}({r['strategy_id']}) 累计 {r['cumulative_pnl']:,.2f}" for r in rows_sorted[:8]) + (f"；中证500 {cdate} 匹配区间({agg.get('benchmark_interval')}) {agg.get('benchmark_return'):.4%} / 标准前收到收 {agg.get('standard_csi500_return'):.4%}" if agg.get("benchmark_return") is not None else "") + (f"；跑赢中证500（算术超额>0）：{', '.join(r['account_id'] for r in beat) or '无'}；跑输：{', '.join(r['account_id'] for r in below) or '无'}。" if beat or below else "")
        return {"summary": summary, "data": {"date": cdate, "accounts": rows_sorted, "fee_summary": fee, "market_reference": market_ref, "benchmark_view": {k: bm_ctx.get(k) for k in ("status", "view_label", "trading_date", "aggregate", "accounts", "formulas", "restatement") if k in bm_ctx}}, "citations": [{"type": "accounts", "source": data["data_source"], "route": "/paper"}]}

    # ----------------------------------------------------------------- forward
    def _register_forward(self) -> None:
        reg = self._add
        reg(ToolSpec(
            "get_forward_summary", "Forward observation ledger summary (split counts: true prospective, backfilled, valid realised returns, pending) + daily factor observation status.",
            _obj({}), _obj(), "READ", required_context=["Forward"], handler=self._get_forward_summary,
        ))
        reg(ToolSpec(
            "get_forward_observations", "List forward observations with provenance, proof grade, lifecycle and maturity status.",
            _obj({"strategy_id": _s(), "provenance": _s("TRUE_PROSPECTIVE|BACKFILLED|INVALID|INCONCLUSIVE"), "limit": _i("<=50")}),
            _obj(), "READ", required_context=["Forward"], handler=self._get_forward_observations,
        ))
        reg(ToolSpec(
            "get_forward_evaluations", "Evaluation records and attempts for matured forward observations (realised returns only when EVALUATED).",
            _obj({"observation_id": _s("optional"), "status": _s("optional"), "limit": _i("<=50")}),
            _obj(), "READ", required_context=["Forward"], handler=self._get_forward_evaluations,
        ))
        reg(ToolSpec(
            "get_prediction_lineage", "Lineage for a prediction/observation: paper prediction payload metadata, frozen forward record, publication confirmation, evaluation links.",
            _obj({"prediction_id": _s("prediction or observation id")}, ["prediction_id"]),
            _obj(), "READ", required_context=["Forward", "Order"], handler=self._get_prediction_lineage,
        ))
        reg(ToolSpec(
            "get_forward_quality", "Forward quality audit: proof-grade counts, publication confirmations, legacy insufficient-data evaluations, daily observation schedule status and P0/P1 caveats.",
            _obj({}), _obj(), "ANALYZE", required_context=["Forward"], handler=self._get_forward_quality,
        ))

    def _forward_db_rows(self, wctx: Any, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        db = wctx.mode_ctx.forward_db
        if not db.exists():
            return []
        with ro_connection(db, snapshot=True) as con:
            return [dict(r) for r in con.execute(sql, params).fetchall()]

    def _get_forward_summary(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import ops as ops_svc

        tracks_res = ops_svc.forward_tracks(wctx)
        tracks = tracks_res.get("tracks") or {}
        legacy = tracks.get("CONTINUOUS_PAPER_ACCOUNT_FORWARD") or {}
        daily = tracks.get("DAILY_FACTOR_OBSERVATION_V3") or {}
        keep_legacy = ("track", "source", "available", "provenance", "proof_grade", "proof_grade_counts", "frozen_count", "evaluated_count", "partially_evaluated_count", "pending_count", "missed_count", "failed_count", "valid_realized_return_count", "true_prospective_count", "backfilled_count", "invalid_count", "legacy_insufficient_data_evaluation_records", "evaluation_records", "latest_signal_date", "latest_evaluation_date", "signal_date", "target_execution_date", "data_cutoff", "data_version", "by_provenance", "per_day", "note", "synthetic_demo")
        keep_daily = ("track", "source", "available", "provenance", "proof_grade", "proof_grade_counts", "frozen_count", "evaluated_count", "partially_evaluated_count", "pending_count", "missed_count", "failed_count", "valid_realized_return_count", "latest_signal_date", "latest_evaluation_date", "signal_date", "target_execution_date", "data_cutoff", "data_version", "by_provenance", "per_day", "note", "synthetic_demo")
        legacy_out = {k: legacy.get(k) for k in keep_legacy if k in legacy}
        daily_out = {k: daily.get(k) for k in keep_daily if k in daily}
        summary = (
            f"两条独立前向轨道（永不合并计数）：(1) 连续纸面账户前向台账 forward.sqlite：冻结 {legacy_out.get('frozen_count')}（TRUE_PROSPECTIVE {legacy_out.get('true_prospective_count')} / BACKFILLED {legacy_out.get('backfilled_count')}），"
            f"已评估 {legacy_out.get('evaluated_count')}，部分评估 {legacy_out.get('partially_evaluated_count')}，有效已实现收益 {legacy_out.get('valid_realized_return_count')}，最新信号日 {legacy_out.get('latest_signal_date')}。"
            f"(2) 每日因子观察 V3 daily.sqlite：冻结 {daily_out.get('frozen_count')}，已评估 {daily_out.get('evaluated_count')}，待评估 {daily_out.get('pending_count')}，证明等级 {daily_out.get('proof_grade')}，最新信号日 {daily_out.get('latest_signal_date')}，下一目标日 {daily_out.get('target_execution_date')}。"
            + (" 注意：当前为 DEMO 合成数据，非真实前向证据。" if wctx.mode == "DEMO" else "")
        )
        return {"summary": summary, "data": {"available": tracks_res.get("available", bool(tracks)), "synthetic_demo": bool(tracks_res.get("synthetic_demo")), "mode": wctx.mode, "tracks": {"CONTINUOUS_PAPER_ACCOUNT_FORWARD": legacy_out, "DAILY_FACTOR_OBSERVATION_V3": daily_out}, "separation": tracks_res.get("separation"), "merged_counts": False}, "citations": [{"type": "forward_summary", "source": "forward.sqlite + daily_observation/daily.sqlite (read-only, separate tracks)", "route": "/forward"}]}

    def _get_benchmark_check(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        ctx_bm = self._benchmark_context(wctx, args.get("date"))
        agg = ctx_bm.get("aggregate") or {}
        bms = ctx_bm.get("benchmarks") or {}
        b2 = bms.get("B002") or {}
        b1 = bms.get("B001") or {}
        summary = (
            f"衍生基准 v2（原始账本不可变）日期 {ctx_bm.get('trading_date')}："
            f"中证500 匹配区间 {ctx_bm.get('status')} 收益 {b2.get('derived_daily_return', b2.get('benchmark_return'))}，衍生净值 {b2.get('derived_nav')}（原始存储 {b2.get('original_stored_nav')}，占位标记 {b2.get('stored_placeholder')}）；"
            f"等权市场 衍生净值 {b1.get('derived_nav')}（原始存储 {b1.get('original_stored_nav')}）。"
            + f" 账户聚合：绝对收益 {agg.get('absolute_return')}，算术超额 {agg.get('arithmetic_excess_return')}，几何相对 {agg.get('geometric_relative_return')}。"
        )
        return {"summary": summary, "data": ctx_bm, "citations": [{"type": "benchmark_check", "source": "derived benchmark v2 from local standardized data (read-only)", "route": "/paper"}]}

    def _get_runtime_identity(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import ops as ops_svc

        res = ops_svc.runtime_identity(wctx)
        rt = res.get("runtime") or {}
        lp = rt.get("loaded_process") or {}
        summary = (
            f"实际加载进程版本：{rt.get('code_version')}（commit {rt.get('process_start_commit')}，启动于 {rt.get('process_start_time')}）；"
            f"源码 Git HEAD：{rt.get('source_head_commit')}；前端构建 commit：{rt.get('frontend_build_commit') or 'UNKNOWN'}；"
            f"一致性状态：{res.get('consistency_state')}；构建 {rt.get('build_id')}；数据版本 {rt.get('data_version')}；执行模型 {rt.get('execution_model_version')}；"
            f"最近每日运行版本证据：{rt.get('last_daily_run_commit') or 'UNKNOWN'}（{rt.get('last_daily_run_code_source')}）。"
        )
        return {"summary": summary, "data": {"runtime": rt, "consistency_state": res.get("consistency_state"), "warnings": res.get("warnings") or [], "loaded_process": lp, "local_paths_hidden": True}, "citations": [{"type": "runtime_identity", "source": "process-start snapshot + git HEAD + frontend build-info.json", "route": "/operations?tab=health"}]}

    def _get_daily_operations(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import ops as ops_svc

        res = ops_svc.daily_operations(wctx)
        summary = (
            f"每日运维：调度器 inst={res.get('scheduler_installed')} enabled={res.get('scheduler_enabled')} 状态 {res.get('scheduler_state')}；"
            f"最近运行 {(res.get('last_run_id'))} 状态 {res.get('last_run_status')} 于 {res.get('last_execution_time')}；"
            f"最近成功交易日 {res.get('last_successful_trading_day')}；下一计划时间 {res.get('next_planned_time')}；"
            f"数据就绪 {res.get('data_readiness')}；对账 {((res.get('reconciliation_result') or {}).get('status'))}；最近错误 {res.get('recent_error')}；"
            f"备份 {((res.get('backup_status') or {}).get('latest_backup_id'))}。"
        )
        return {"summary": summary, "data": {k: v for k, v in res.items() if k not in ("query_time", "query_time_cst", "data_mode", "data_mode_label", "read_only", "market_timezone", "source", "as_of")}, "citations": [{"type": "daily_operations", "source": "scheduler status/heartbeat + daily_runs + readiness + reconciliation + backups (read-only)", "route": "/operations?tab=overview"}]}

    def _get_data_integrity(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import ops as ops_svc

        res = ops_svc.data_integrity(wctx)
        summary = (
            f"数据完整性：数据版本 {res.get('data_version')}，最新市场日期 {res.get('latest_market_date')}；"
            f"基准视图 {res.get('benchmark_derived_view_used')} 状态 {res.get('benchmark_status')}，历史占位行 {res.get('benchmark_placeholders_count')} 条（原始账本未改写={not res.get('original_paper_db_modified')}）；"
            f"质量警告 {res.get('warnings_count')} 条。"
        )
        return {"summary": summary, "data": {k: v for k, v in res.items() if k not in ("query_time", "query_time_cst", "data_mode", "data_mode_label", "read_only", "market_timezone", "source", "as_of")}, "citations": [{"type": "data_integrity", "source": "derived benchmark v2 + warehouse meta + forward ledger (read-only)", "route": "/operations?tab=health"}]}

    def _get_run_manifests(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import ops as ops_svc

        res = ops_svc.manifests(wctx)
        items = res.get("items") or []
        summary = f"运行清单：已记录 {res.get('recorded_count')} 条，历史推断 {res.get('inferred_count')} 条；最近 {len(items)} 条（未知/推断版本明确标注）。"
        return {"summary": summary, "data": {k: v for k, v in res.items() if k not in ("query_time", "query_time_cst", "data_mode", "data_mode_label", "read_only", "market_timezone", "source", "as_of")}, "citations": [{"type": "run_manifests", "source": "artifacts/run_manifests + historical DB rows (read-only)", "route": "/operations?tab=pipeline"}]}

    def _get_forward_observations(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import forward as svc_fwd

        limit = max(1, min(int(args.get("limit") or 20), 50))
        res = svc_fwd.observations(wctx, strategy_id=args.get("strategy_id"), provenance=args.get("provenance"), limit=limit)
        items = res.get("items") or []
        summary = f"返回 {len(items)} 条前向观测（共 {res.get('total')}），provenance 分布 " + str({p: sum(1 for x in items if x.get("provenance") == p) for p in sorted({x.get("provenance") for x in items})})
        return {"summary": summary, "data": {"total": res.get("total"), "items": items[:limit]}, "citations": [{"type": "forward_observations", "source": "forward.sqlite (read-only)", "route": "/forward?tab=observations"}]}

    def _get_forward_evaluations(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        if wctx.mode == "DEMO":
            from quantlab.web.services import demo

            obs = (demo.forward_observations(wctx, limit=50) or {}).get("items") or []
            evals = [{"observation_id": o.get("observation_id"), "strategy_id": o.get("strategy_id"), "status": o.get("status"), "realized_return": o.get("realized_return")} for o in obs if o.get("evaluation_status") or o.get("status") == "EVALUATED"]
            return {"summary": f"DEMO 合成前向评估记录 {len(evals)} 条（非真实前向证据）。", "data": {"items": evals, "demo": True}, "citations": [{"type": "forward_evaluations", "source": "DEMO synthetic", "route": "/forward"}]}
        limit = max(1, min(int(args.get("limit") or 30), 50))
        rows = self._forward_db_rows(wctx, "SELECT * FROM evaluations ORDER BY evaluated_at DESC")
        attempts = self._forward_db_rows(wctx, "SELECT * FROM evaluation_attempts ORDER BY attempted_at DESC")
        obs = {str(r["observation_id"]): r for r in self._forward_db_rows(wctx, "SELECT observation_id, strategy_id, signal_date, target_execution_date, provenance, lifecycle_status FROM observations")}
        items = []
        for r in rows:
            oid = str(r.get("observation_id"))
            o = obs.get(oid) or {}
            if args.get("observation_id") and oid != str(args["observation_id"]):
                continue
            if args.get("status") and str(r.get("status")) != str(args["status"]):
                continue
            items.append({
                "evaluation_id": r.get("evaluation_id"), "observation_id": oid, "strategy_id": o.get("strategy_id"),
                "signal_date": o.get("signal_date"), "target_execution_date": o.get("target_execution_date"),
                "provenance": o.get("provenance"), "status": r.get("status"), "realized_return": _r(r.get("realized_return"), 8),
                "evaluated_at": r.get("evaluated_at"),
            })
        recent_attempts = []
        for a in attempts[:limit]:
            oid = str(a.get("observation_id"))
            if args.get("observation_id") and oid != str(args["observation_id"]):
                continue
            recent_attempts.append({"attempt_id": a.get("attempt_id"), "observation_id": oid, "lifecycle_state": a.get("lifecycle_state"), "reason": sanitize_text(a.get("reason"), max_len=200), "realized_return": _r(a.get("realized_return"), 8), "attempted_at": a.get("attempted_at")})
        valid = [i for i in items if i["realized_return"] is not None and i["status"] == "EVALUATED"]
        summary = f"评估记录 {len(items)} 条（其中有效已实现收益 {len(valid)} 条），近期尝试 {len(recent_attempts)} 条。"
        return {"summary": summary, "data": {"items": items[:limit], "attempts": recent_attempts, "valid_realized_returns": len(valid)}, "citations": [{"type": "forward_evaluations", "source": "forward.sqlite (read-only)", "route": "/forward"}]}

    def _get_prediction_lineage(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        pid = str(args["prediction_id"]).strip()
        lineage: dict[str, Any] = {"prediction_id": pid, "links": []}
        if wctx.mode == "DEMO":
            return {"summary": f"DEMO 合成模式无真实预测谱系（{pid}）。", "data": {**lineage, "demo": True}, "citations": []}
        paper_rows = self._paper_rows(wctx, "SELECT prediction_id, strategy_id, strategy_version, signal_date, target_execution_date, source, mode, content_hash, data_version, payload_json, frozen_at FROM paper_predictions WHERE prediction_id=?", (pid,))
        if paper_rows:
            p = paper_rows[0]
            payload = {}
            try:
                payload = json.loads(p.get("payload_json") or "{}")
            except Exception:  # noqa: BLE001
                payload = {}
            lineage["paper_prediction"] = {
                "prediction_id": p.get("prediction_id"), "strategy_id": p.get("strategy_id"), "strategy_version": p.get("strategy_version"),
                "signal_date": p.get("signal_date"), "target_execution_date": p.get("target_execution_date"),
                "source": p.get("source"), "mode": p.get("mode"), "content_hash": p.get("content_hash"),
                "data_version": p.get("data_version"), "frozen_at": p.get("frozen_at"),
                "full_cross_section_file": payload.get("full_cross_section_file"), "rank_ic_scope": payload.get("rank_ic_scope"),
                "n_eligible": payload.get("n_eligible"),
            }
            lineage["links"].append({"type": "paper_prediction", "route": f"/paper?prediction_id={pid}"})
            orders = self._paper_rows(wctx, "SELECT order_id, account_id, status, filled_quantity, average_fill_price FROM orders WHERE prediction_id=?", (pid,))
            if orders:
                lineage["orders"] = orders[:30]
        fwd_rows = self._forward_db_rows(wctx, "SELECT observation_id, strategy_id, strategy_version, signal_date, target_execution_date, provenance, proof_level, lifecycle_status, created_at FROM observations WHERE observation_id=?", (pid,))
        if fwd_rows:
            o = fwd_rows[0]
            lineage["forward_observation"] = o
            lineage["links"].append({"type": "forward_observation", "route": "/forward"})
            conf = self._forward_db_rows(wctx, "SELECT observation_id, confirmed, provenance, proof_level, persistence_confirmed_at FROM publication_confirmations WHERE observation_id=?", (pid,))
            lineage["publication_confirmation"] = conf[0] if conf else None
            ev = self._forward_db_rows(wctx, "SELECT evaluation_id, status, realized_return, evaluated_at FROM evaluations WHERE observation_id=?", (pid,))
            lineage["evaluations"] = ev
        if not lineage["links"]:
            raise LookupError(f"prediction/observation {pid} not found in paper or forward ledgers")
        summary = f"谱系 {pid}：关联记录 {len(lineage['links'])} 类" + (f"，关联订单 {len(lineage.get('orders') or [])} 条" if lineage.get("orders") else "") + "。"
        return {"summary": summary, "data": lineage, "citations": [{"type": "prediction_lineage", "id": pid, "source": "paper.sqlite + forward.sqlite (read-only)", "route": "/forward"}]}

    def _get_forward_quality(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        if wctx.mode == "DEMO":
            return {"summary": "DEMO 合成前向质量（非真实证据）。", "data": {"demo": True, "notes": ["DEMO uses synthetic observations"]}, "citations": []}
        obs = self._forward_db_rows(wctx, "SELECT provenance, proof_level, lifecycle_status, COUNT(*) AS n FROM observations GROUP BY provenance, proof_level, lifecycle_status")
        confs = self._forward_db_rows(wctx, "SELECT confirmed, COUNT(*) AS n FROM publication_confirmations GROUP BY confirmed")
        eval_rows = self._forward_db_rows(wctx, "SELECT status, COUNT(*) AS n FROM evaluations GROUP BY status")
        att_rows = self._forward_db_rows(wctx, "SELECT lifecycle_state, COUNT(*) AS n FROM evaluation_attempts GROUP BY lifecycle_state")
        daily: dict[str, Any] = {}
        try:
            from quantlab.paper.daily_observation import daily_observation_status

            daily = daily_observation_status(type("S", (), {"settings": wctx.settings})())
            daily = {k: daily.get(k) for k in ("available", "schedule", "n_observations", "n_evaluations", "latest_signal_date", "days")}
        except Exception as exc:  # noqa: BLE001
            daily = {"available": False, "error": type(exc).__name__}
        caveats = [
            "Bare frozen_at is not prospective proof; proof grade is derived from publication confirmations.",
            "Legacy BACKFILLED/INSUFFICIENT_DATA evaluation records are excluded from valid realised returns.",
            "Daily factor observations are stored separately from the legacy forward ledger and paper accounts.",
        ]
        summary = f"前向质量：观测组合 {len(obs)} 组，确认记录 {confs}，评估状态 {eval_rows}；每日因子观测最新信号日 {daily.get('latest_signal_date')}。"
        return {"summary": summary, "data": {"observation_groups": obs, "confirmations": confs, "evaluations": eval_rows, "evaluation_attempts": att_rows, "daily_observation": {k: v for k, v in daily.items() if k != "days"}, "daily_latest_days": (daily.get("days") or [])[:5], "caveats": caveats}, "citations": [{"type": "forward_quality", "source": "forward.sqlite + daily_observation (read-only)", "route": "/forward"}]}

    # ------------------------------------------------------------------ factor
    def _register_factor(self) -> None:
        reg = self._add
        reg(ToolSpec("list_factors", "List registered factors (metadata, lifecycle, availability).", _obj({"q": _s(), "family": _s(), "limit": _i("<=50")}), _obj(), "READ", required_context=["Factor"], handler=self._list_factors))
        reg(ToolSpec("describe_factor", "Full definition of a factor: formula, parameters, direction, implementation hash, availability, limitations.", _obj({"factor_id": _s("required")}, ["factor_id"]), _obj(), "READ", required_context=["Factor"], handler=self._describe_factor))
        reg(ToolSpec("get_factor_metrics", "Research metrics for a factor (Rank IC mean/IR/HAC t, yearly, quantiles, coverage) from stored exploratory artifacts.", _obj({"factor_id": _s("required")}, ["factor_id"]), _obj(), "ANALYZE", required_context=["Factor"], handler=self._get_factor_metrics))
        reg(ToolSpec("compare_factors", "Compare up to 5 factors: metrics, correlations, lifecycle and availability.", _obj({"factor_ids": _arr("2..5 factor ids")}, ["factor_ids"]), _obj(), "ANALYZE", required_context=["Factor"], handler=self._compare_factors))
        reg(ToolSpec("get_factor_correlation", "Correlation of a factor with the most correlated factors and requested peers.", _obj({"factor_id": _s("required"), "peers": _arr("optional peer factor ids")}, ["factor_id"]), _obj(), "ANALYZE", required_context=["Factor"], handler=self._get_factor_correlation))
        reg(ToolSpec("get_factor_lineage", "Factor lineage: registry metadata, implementation hash, source, related alphas and studies.", _obj({"factor_id": _s("required")}, ["factor_id"]), _obj(), "READ", required_context=["Factor"], handler=self._get_factor_lineage))
        reg(ToolSpec("get_factor_research", "Research evidence for a factor: study findings, memory entries, linked experiments and caveats.", _obj({"factor_id": _s("required")}, ["factor_id"]), _obj(), "ANALYZE", required_context=["Factor"], handler=self._get_factor_research))

    def _factor_detail(self, wctx: Any, factor_id: str) -> dict[str, Any]:
        from quantlab.web.services import factors as svc_f

        res = svc_f.get_factor(wctx, factor_id)
        if res is None:
            raise LookupError(f"factor {factor_id} not found")
        return res

    def _list_factors(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import factors as svc_f

        limit = max(1, min(int(args.get("limit") or 20), 50))
        res = svc_f.list_factors(wctx, q=args.get("q"), family=args.get("family"), limit=limit)
        items = [{"factor_id": x.get("factor_id"), "name": x.get("name"), "display_name": x.get("display_name"), "category": x.get("category"), "direction": x.get("direction"), "lifecycle": x.get("lifecycle"), "data_availability": x.get("data_availability")} for x in (res.get("items") or [])[:limit]]
        summary = f"返回 {len(items)} 个因子（共 {res.get('total')}）。"
        return {"summary": summary, "data": {"total": res.get("total"), "items": items}, "citations": [{"type": "factor_list", "source": "factor registry + research artifacts (read-only)", "route": "/alpha-library"}]}

    def _describe_factor(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._factor_detail(wctx, str(args["factor_id"]))
        factor = res.get("factor") if isinstance(res.get("factor"), dict) else res
        keep = {}
        for k in ("factor_id", "name", "display_name", "description", "category", "formula", "required_fields", "parameters", "lookback", "min_observations", "direction", "frequency", "version", "implementation_kind", "implementation_hash", "data_availability", "hypothesis", "notes", "lifecycle", "source"):
            if k in factor and factor[k] is not None:
                keep[k] = factor[k]
        keep.setdefault("factor_id", args["factor_id"])
        summary = f"因子 {args['factor_id']}：{sanitize_text(keep.get('display_name') or keep.get('name') or '', max_len=80)}；公式 {a if isinstance((a := keep.get('formula')), str) else ''}；方向 {keep.get('direction')}；可用性 {keep.get('data_availability')}。"
        return {"summary": summary, "data": {"factor": keep}, "citations": [{"type": "factor", "id": str(args["factor_id"]), "source": "factor registry (read-only)", "route": f"/alpha-library/factors/{args['factor_id']}"}]}

    def _get_factor_metrics(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._factor_detail(wctx, str(args["factor_id"]))
        factor = res.get("factor") if isinstance(res.get("factor"), dict) else res
        metrics = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
        if not metrics:
            metrics = {k: factor.get(k) for k in ("rank_ic_mean", "rank_ic_ir", "hac_t", "t_stat", "coverage", "n_periods", "yearly_rank_ic", "quantile_returns", "long_short_return") if k in factor}
        summary = f"因子 {args['factor_id']} 研究指标：" + ", ".join(f"{k}={v}" for k, v in list(metrics.items())[:8] if not isinstance(v, (dict, list)))
        if not summary.endswith("："):
            summary = f"因子 {args['factor_id']} 指标已读取（探索性 2016-2025 历史已查看）。"
        return {"summary": summary[:400], "data": {"factor_id": args["factor_id"], "metrics": metrics, "lifecycle": factor.get("lifecycle"), "note": "exploratory stored research metrics; not true out-of-sample"}, "citations": [{"type": "factor_metrics", "id": str(args["factor_id"]), "source": "phase3_5 factor metrics artifacts (read-only)", "route": f"/alpha-library/factors/{args['factor_id']}"}]}

    def _compare_factors(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import factors as svc_f

        ids = [str(x) for x in (args.get("factor_ids") or [])]
        if len(ids) < 2:
            raise ValueError("compare_factors requires at least 2 factor_ids")
        res = svc_f.compare_factors(wctx, ids[:5])
        data = {k: res.get(k) for k in ("factors", "correlation", "comparison", "ids") if k in res}
        summary = f"已比较因子 {', '.join(ids[:5])}；含相关性矩阵与关键指标。"
        return {"summary": summary, "data": data, "citations": [{"type": "factor_compare", "ids": ids[:5], "source": "factor artifacts (read-only)", "route": f"/alpha-library/compare?ids={','.join(ids[:5])}"}]}

    def _get_factor_correlation(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._factor_detail(wctx, str(args["factor_id"]))
        factor = res.get("factor") if isinstance(res.get("factor"), dict) else res
        pairs = res.get("correlation") or factor.get("correlations") or res.get("corr_pairs") or []
        peers = [str(p) for p in (args.get("peers") or [])]
        if peers:
            from quantlab.web.services import factors as svc_f

            cmp_res = svc_f.compare_factors(wctx, [str(args["factor_id"])] + peers[:4])
            return {"summary": f"因子 {args['factor_id']} 与 {peers} 的相关性已读取。", "data": {"factor_id": args["factor_id"], "peers": peers, "comparison": {k: cmp_res.get(k) for k in ("correlation", "factors") if k in cmp_res}}, "citations": [{"type": "factor_correlation", "id": str(args["factor_id"]), "source": "factor correlation artifacts (read-only)", "route": f"/alpha-library/factors/{args['factor_id']}"}]}
        summary = f"因子 {args['factor_id']} 最相关因子 {len(pairs)} 条（Top {min(len(pairs), 5)}）。"
        return {"summary": summary, "data": {"factor_id": args["factor_id"], "top_correlated": pairs[:10]}, "citations": [{"type": "factor_correlation", "id": str(args["factor_id"]), "source": "factor correlation artifacts (read-only)", "route": f"/alpha-library/factors/{args['factor_id']}"}]}

    def _get_factor_lineage(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._factor_detail(wctx, str(args["factor_id"]))
        factor = res.get("factor") if isinstance(res.get("factor"), dict) else res
        lineage = {k: factor.get(k) for k in ("factor_id", "name", "version", "implementation_kind", "implementation_hash", "source", "dependency", "parameters", "created_at", "author") if k in factor}
        for k in ("alphas", "linked_experiments", "linked_studies", "studies"):
            if k in res:
                lineage[k] = res[k]
        summary = f"因子 {args['factor_id']} 谱系：实现类型 {lineage.get('implementation_kind')}，哈希 {lineage.get('implementation_hash')}。"
        return {"summary": summary, "data": lineage, "citations": [{"type": "factor_lineage", "id": str(args["factor_id"]), "source": "factor registry/artifacts (read-only)", "route": f"/alpha-library/factors/{args['factor_id']}"}]}

    def _get_factor_research(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import research as svc_r

        fid = str(args["factor_id"])
        res = self._factor_detail(wctx, fid)
        factor = res.get("factor") if isinstance(res.get("factor"), dict) else res
        mem = svc_r.list_memory(wctx, q=fid, limit=10)
        studies = svc_r.list_studies(wctx, q=fid, limit=10)
        data = {
            "factor_id": fid,
            "metrics_summary": {k: factor.get(k) for k in ("rank_ic_mean", "rank_ic_ir", "hac_t", "lifecycle", "data_availability") if k in factor},
            "memory": [{"memory_id": m.get("memory_id"), "title": sanitize_text(m.get("title") or m.get("summary"), max_len=160), "kind": m.get("kind") or m.get("memory_type"), "stage": m.get("stage")} for m in (mem.get("items") or [])[:8]],
            "studies": [{"study_id": s.get("study_id") or s.get("id"), "title": sanitize_text(s.get("title") or s.get("name"), max_len=160), "status": s.get("status")} for s in (studies.get("items") or [])[:8]],
            "linked_experiments": res.get("linked_experiments", [])[:10],
            "note": "All 2016-2025 research is EXPLORATORY; causal/OOS claims require pre-registered holdout.",
        }
        summary = f"因子 {fid} 相关研究：记忆 {len(data['memory'])} 条，研究 {len(data['studies'])} 项。"
        return {"summary": summary, "data": data, "citations": [{"type": "factor_research", "id": fid, "source": "research artifacts + memory (read-only)", "route": f"/alpha-library/factors/{fid}"}]}

    # ---------------------------------------------------------------- research
    def _register_research(self) -> None:
        reg = self._add
        reg(ToolSpec("search_research", "Search research studies (and optionally related gaps/memory).", _obj({"query": _s(), "limit": _i("<=30")}), _obj(), "READ", required_context=["Research"], handler=self._search_research))
        reg(ToolSpec("get_research_details", "Details, verdict, experiments and artifacts of a research study.", _obj({"study_id": _s("required")}, ["study_id"]), _obj(), "READ", required_context=["Research"], handler=self._get_research_details))
        reg(ToolSpec("search_memory", "Search research memory entries (lessons, findings, decisions).", _obj({"query": _s(), "limit": _i("<=30")}), _obj(), "READ", required_context=["Research"], handler=self._search_memory))
        reg(ToolSpec("find_related_research", "Find related studies, hypotheses, gaps, papers and memory for a query/factor.", _obj({"query": _s(), "limit": _i("<=20")}), _obj(), "ANALYZE", required_context=["Research"], handler=self._find_related_research))
        reg(ToolSpec("list_hypotheses", "List research hypotheses with status (supported/refuted/inconclusive/draft).", _obj({"status": _s(), "limit": _i("<=50")}), _obj(), "READ", required_context=["Research"], handler=self._list_hypotheses))
        reg(ToolSpec("get_research_gaps", "List open research gaps prioritized.", _obj({"limit": _i("<=50")}), _obj(), "READ", required_context=["Research"], handler=self._get_research_gaps))
        reg(ToolSpec("get_experiment_details", "Details of a historical backtest/research experiment run.", _obj({"run_id": _s("required")}, ["run_id"]), _obj(), "READ", required_context=["Experiment"], handler=self._get_experiment_details))
        reg(ToolSpec("compare_experiments", "Compare 2..6 experiments on metrics and NAV summary.", _obj({"run_ids": _arr("2..6 run ids")}, ["run_ids"]), _obj(), "ANALYZE", required_context=["Experiment"], handler=self._compare_experiments))

    def _search_research(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import research as svc_r

        limit = max(1, min(int(args.get("limit") or 10), 30))
        res = svc_r.list_studies(wctx, q=args.get("query"), limit=limit)
        items = [{"study_id": x.get("study_id") or x.get("id"), "title": sanitize_text(x.get("title") or x.get("name"), max_len=160), "status": x.get("status"), "origin": x.get("origin"), "updated_at": x.get("updated_at"), "verdict": x.get("verdict")} for x in (res.get("items") or [])[:limit]]
        experiments: list[dict[str, Any]] = []
        try:
            from quantlab.web.services import experiments as svc_e

            er = svc_e.list_experiments(wctx, q=args.get("query") or None, limit=min(limit, 10))
            for x in (er.get("items") or [])[:10]:
                experiments.append({
                    "run_id": x.get("run_id"), "strategy": x.get("strategy"), "layer": x.get("layer"),
                    "status": x.get("status"), "created_at": x.get("created_at"),
                    "metrics": {k: v for k, v in (x.get("metrics") or {}).items() if k in ("total_return", "cagr", "sharpe", "max_drawdown", "calmar", "volatility", "final_equity")} if isinstance(x.get("metrics"), dict) else None,
                })
        except Exception:  # noqa: BLE001
            experiments = []
        summary = f"检索到 {len(items)} 项研究（共 {res.get('total')}），相关实验 {len(experiments)} 个" + ("：" + ", ".join(str(e.get('run_id')) for e in experiments[:5]) if experiments else "") + "。"
        return {"summary": summary, "data": {"total": res.get("total"), "items": items, "experiments": experiments}, "citations": [{"type": "research_search", "source": "research/experiment artifacts (read-only)", "route": "/research"}]}

    def _get_research_details(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import research as svc_r

        st = svc_r.get_study(wctx, str(args["study_id"]))
        if st is None:
            raise LookupError(f"research study {args['study_id']} not found")
        data = sanitize_deep(st)
        study = st.get("study") if isinstance(st.get("study"), dict) else st
        summary = f"研究 {args['study_id']}：{sanitize_text(study.get('title') or study.get('name') or '', max_len=100)}，状态 {study.get('status')}。"
        return {"summary": summary, "data": data, "citations": [{"type": "research_study", "id": str(args["study_id"]), "source": "research artifacts (read-only)", "route": f"/research?study_id={args['study_id']}"}]}

    def _search_memory(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import research as svc_r

        limit = max(1, min(int(args.get("limit") or 10), 30))
        res = svc_r.list_memory(wctx, q=args.get("query"), limit=limit)
        items = [{"memory_id": m.get("memory_id"), "title": sanitize_text(m.get("title") or m.get("summary"), max_len=180), "summary": sanitize_text(m.get("summary") or m.get("content"), max_len=300), "kind": m.get("kind") or m.get("memory_type"), "stage": m.get("stage"), "created_at": m.get("created_at") or m.get("ts")} for m in (res.get("items") or [])[:limit]]
        summary = f"记忆检索返回 {len(items)} 条（共 {res.get('total')}）。"
        return {"summary": summary, "data": {"total": res.get("total"), "items": items}, "citations": [{"type": "research_memory", "source": "research memory artifacts (read-only)", "route": "/research?tab=memory"}]}

    def _find_related_research(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import research as svc_r

        q = str(args.get("query") or "").strip()
        if not q:
            raise ValueError("query is required")
        limit = max(1, min(int(args.get("limit") or 5), 20))
        studies = svc_r.list_studies(wctx, q=q, limit=limit)
        hyps = svc_r.list_hypotheses(wctx, q=q, limit=limit)
        gaps = svc_r.list_gaps(wctx, q=q, limit=limit)
        mem = svc_r.list_memory(wctx, q=q, limit=limit)
        papers_res: dict[str, Any] = {}
        try:
            from quantlab.web.services import papers as svc_p

            papers_res = svc_p.list_papers(wctx, q=q, limit=limit)
        except Exception:  # noqa: BLE001
            papers_res = {}
        data = {
            "query": q,
            "studies": [{"study_id": s.get("study_id") or s.get("id"), "title": sanitize_text(s.get("title") or s.get("name"), max_len=140), "status": s.get("status")} for s in (studies.get("items") or [])[:limit]],
            "hypotheses": [{"hypothesis_id": h.get("hypothesis_id") or h.get("id"), "statement": sanitize_text(h.get("statement") or h.get("title"), max_len=160), "status": h.get("status")} for h in (hyps.get("items") or [])[:limit]],
            "gaps": [{"gap_id": g.get("gap_id") or g.get("id"), "title": sanitize_text(g.get("title") or g.get("description"), max_len=140), "priority": g.get("priority_score")} for g in (gaps.get("items") or [])[:limit]],
            "memory": [{"memory_id": m.get("memory_id"), "title": sanitize_text(m.get("title") or m.get("summary"), max_len=140)} for m in (mem.get("items") or [])[:limit]],
            "papers": [{"paper_id": p.get("paper_id"), "title": sanitize_text(p.get("title"), max_len=140)} for p in (papers_res.get("items") or [])[:limit]],
        }
        summary = f"与 '{q}' 相关：研究 {len(data['studies'])}、假设 {len(data['hypotheses'])}、缺口 {len(data['gaps'])}、记忆 {len(data['memory'])}、论文 {len(data['papers'])}。"
        return {"summary": summary, "data": data, "citations": [{"type": "related_research", "source": "research/paper artifacts (read-only)", "route": "/research"}]}

    def _list_hypotheses(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import research as svc_r

        limit = max(1, min(int(args.get("limit") or 20), 50))
        res = svc_r.list_hypotheses(wctx, status=args.get("status"), limit=limit)
        items = res.get("items") or []
        out = [{"hypothesis_id": h.get("hypothesis_id") or h.get("id"), "title": sanitize_text(h.get("title") or h.get("statement"), max_len=180), "statement": sanitize_text(h.get("statement") or h.get("hypothesis"), max_len=300), "status": h.get("status"), "result": sanitize_text(h.get("result") or h.get("verdict") or h.get("conclusion"), max_len=240), "created_at": h.get("created_at")} for h in items[:limit]]
        by_status: dict[str, int] = {}
        for h in out:
            by_status[str(h.get("status"))] = by_status.get(str(h.get("status")), 0) + 1
        summary = f"假设共 {res.get('total')} 条，返回 {len(out)} 条，状态分布 {by_status}。"
        return {"summary": summary, "data": {"total": res.get("total"), "status_counts": by_status, "items": out}, "citations": [{"type": "hypotheses", "source": "research artifacts (read-only)", "route": "/research?tab=hypotheses"}]}

    def _get_research_gaps(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import research as svc_r

        limit = max(1, min(int(args.get("limit") or 20), 50))
        res = svc_r.list_gaps(wctx, limit=limit)
        items = [{"gap_id": g.get("gap_id") or g.get("id"), "title": sanitize_text(g.get("title") or g.get("description"), max_len=160), "gap_type": g.get("gap_type") or g.get("type"), "priority_score": g.get("priority_score"), "status": g.get("status")} for g in (res.get("items") or [])[:limit]]
        summary = f"研究缺口共 {res.get('total')} 条，返回 {len(items)} 条。"
        return {"summary": summary, "data": {"total": res.get("total"), "items": items}, "citations": [{"type": "research_gaps", "source": "research artifacts (read-only)", "route": "/research?tab=gaps"}]}

    def _get_experiment_details(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import experiments as svc_e

        ex = svc_e.get_experiment(wctx, str(args["run_id"]))
        if ex is None:
            raise LookupError(f"experiment {args['run_id']} not found")
        data = sanitize_deep({k: v for k, v in ex.items() if k not in ("nav_series", "nav")})
        summary = f"实验 {args['run_id']}：策略 {ex.get('strategy') or ex.get('name')}，状态 {ex.get('status')}。"
        return {"summary": summary, "data": data, "citations": [{"type": "experiment", "id": str(args["run_id"]), "source": "backtest artifacts (read-only)", "route": f"/experiments/{args['run_id']}"}]}

    def _compare_experiments(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import experiments as svc_e

        ids = [str(x) for x in (args.get("run_ids") or [])]
        if len(ids) < 2:
            raise ValueError("compare_experiments requires at least 2 run_ids")
        res = svc_e.compare_experiments(wctx, ids[:6])
        summary = f"已比较 {len(ids[:6])} 个实验：{', '.join(ids[:6])}。"
        return {"summary": summary, "data": sanitize_deep({k: v for k, v in res.items() if k not in ("nav_series",)}), "citations": [{"type": "experiment_compare", "ids": ids[:6], "source": "backtest artifacts (read-only)", "route": f"/experiments/compare?ids={','.join(ids[:6])}"}]}

    # ------------------------------------------------------------------ papers
    def _register_papers(self) -> None:
        reg = self._add
        reg(ToolSpec("search_papers", "Search the paper registry.", _obj({"query": _s(), "limit": _i("<=30")}), _obj(), "READ", required_context=["Paper"], handler=self._search_papers))
        reg(ToolSpec("get_paper_summary", "Paper summary: metadata, understanding fields, evidence counts, replication status.", _obj({"paper_id": _s("required")}, ["paper_id"]), _obj(), "READ", required_context=["Paper"], handler=self._get_paper_summary))
        reg(ToolSpec("get_paper_equations", "Extracted formulas/equations for a paper with translation status.", _obj({"paper_id": _s("required")}, ["paper_id"]), _obj(), "READ", required_context=["Paper"], handler=self._get_paper_equations))
        reg(ToolSpec("get_replication_status", "Replication status and comparison summary for a paper.", _obj({"paper_id": _s("required")}, ["paper_id"]), _obj(), "READ", required_context=["Paper"], handler=self._get_replication_status))
        reg(ToolSpec("check_replication_feasibility", "Feasibility assessment for replicating a paper on the local A-share platform (drivers, gaps, classification).", _obj({"paper_id": _s("required")}, ["paper_id"]), _obj(), "ANALYZE", required_context=["Paper"], handler=self._check_replication_feasibility))

    def _paper_detail(self, wctx: Any, paper_id: str) -> dict[str, Any]:
        from quantlab.web.services import papers as svc_p

        p = svc_p.get_paper(wctx, paper_id)
        if p is None:
            raise LookupError(f"paper {paper_id} not found")
        return p

    def _search_papers(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import papers as svc_p

        limit = max(1, min(int(args.get("limit") or 10), 30))
        res = svc_p.list_papers(wctx, q=args.get("query"), limit=limit)
        items = [{"paper_id": x.get("paper_id"), "title": sanitize_text(x.get("title"), max_len=180), "authors": x.get("authors"), "publication_year": x.get("publication_year"), "market": x.get("market"), "replication_status": x.get("replication_status"), "extraction_status": x.get("extraction_status"), "research_topics": x.get("research_topics")} for x in (res.get("items") or [])[:limit]]
        summary = f"检索到 {len(items)} 篇论文（共 {res.get('total')}）。"
        return {"summary": summary, "data": {"total": res.get("total"), "items": items}, "citations": [{"type": "paper_search", "source": "paper registry (read-only)", "route": "/papers"}]}

    def _get_paper_summary(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._paper_detail(wctx, str(args["paper_id"]))
        paper = res.get("paper") if isinstance(res.get("paper"), dict) else res
        keep = {k: sanitize_deep(paper.get(k)) for k in ("paper_id", "title", "authors", "publication_year", "journal", "market", "research_topics", "replication_status", "extraction_status", "understanding_status", "n_evidence", "abstract") if k in paper}
        keep.setdefault("paper_id", args["paper_id"])
        if "abstract" in keep and isinstance(keep["abstract"], str):
            keep["abstract"] = sanitize_text(keep["abstract"], max_len=800)
        summary = f"论文 {args['paper_id']}：{sanitize_text(keep.get('title'), max_len=120)}；复现状态 {keep.get('replication_status')}。"
        return {"summary": summary, "data": {"paper": keep}, "citations": [{"type": "paper", "id": str(args["paper_id"]), "source": "paper registry (read-only)", "route": f"/papers/{args['paper_id']}"}]}

    def _get_paper_equations(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._paper_detail(wctx, str(args["paper_id"]))
        formulas = res.get("formulas") or res.get("equations") or res.get("formula_validations") or []
        if not formulas:
            paper = res.get("paper") if isinstance(res.get("paper"), dict) else res
            formulas = paper.get("formulas") or paper.get("equations") or []
        cleaned = sanitize_deep(formulas)[:20] if isinstance(formulas, list) else []
        summary = f"论文 {args['paper_id']} 提取公式 {len(cleaned)} 条。"
        return {"summary": summary, "data": {"paper_id": str(args["paper_id"]), "formulas": cleaned}, "citations": [{"type": "paper_equations", "id": str(args["paper_id"]), "source": "paper formula artifacts (read-only)", "route": f"/papers/{args['paper_id']}?tab=formulas"}]}

    def _get_replication_status(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._paper_detail(wctx, str(args["paper_id"]))
        data = {k: sanitize_deep(res.get(k)) for k in ("paper", "replication", "comparison", "linked_studies", "study") if k in res}
        paper = res.get("paper") if isinstance(res.get("paper"), dict) else res
        status = paper.get("replication_status") if isinstance(paper, dict) else None
        comparison = res.get("comparison") or {}
        summary = f"论文 {args['paper_id']} 复现状态：{status}；本地研究 {len(res.get('linked_studies') or [])} 项。"
        return {"summary": summary, "data": {"paper_id": str(args["paper_id"]), "replication_status": status, "comparison": sanitize_deep(comparison), **{k: v for k, v in data.items() if k not in ("comparison",)}}, "citations": [{"type": "paper_replication", "id": str(args["paper_id"]), "source": "paper registry + comparison artifacts (read-only)", "route": f"/papers/{args['paper_id']}?tab=replication"}]}

    def _check_replication_feasibility(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = self._paper_detail(wctx, str(args["paper_id"]))
        plan = res.get("plan") or res.get("feasibility") or res.get("feasibility_plan")
        if plan is None:
            # Try to find a saved feasibility plan artifact; otherwise derive honest structural assessment.
            if wctx.mode != "DEMO":
                try:
                    base = wctx.artifacts_dir / "papers"
                    pid = str(args["paper_id"])
                    if re.match(r"^[A-Za-z0-9_.-]+$", pid):
                        for p in sorted(base.glob(f"**/{pid}*feasibility*.json"))[:3]:
                            try:
                                plan = json.loads(p.read_text(encoding="utf-8"))
                                break
                            except Exception:  # noqa: BLE001
                                continue
                except Exception:  # noqa: BLE001
                    pass
            if plan is None:
                paper = res.get("paper") if isinstance(res.get("paper"), dict) else res
                formulas = res.get("formulas") or []
                plan = {
                    "classification": "NOT_EVALUATED_BY_PIPELINE",
                    "note": "No saved feasibility plan found for this paper; derived structural checks only (run paper feasibility pipeline for a full plan).",
                    "paper_market": paper.get("market"),
                    "replication_status": paper.get("replication_status"),
                    "n_formulas_extracted": len(formulas) if isinstance(formulas, list) else 0,
                    "capability_gaps": ["run `quantlab paper feasibility --id <paper>` to produce a full dimensioned feasibility plan"],
                    "dimensions": {},
                }
        summary = f"论文 {args['paper_id']} 可行性分类：{(plan or {}).get('classification') if isinstance(plan, dict) else 'unknown'}。"
        return {"summary": summary, "data": {"paper_id": str(args["paper_id"]), "feasibility": sanitize_deep(plan)}, "citations": [{"type": "paper_feasibility", "id": str(args["paper_id"]), "source": "paper feasibility artifacts / structural metadata (read-only)", "route": f"/papers/{args['paper_id']}"}]}

    # ------------------------------------------------------------------ data/ops
    def _register_data_ops(self) -> None:
        reg = self._add
        reg(ToolSpec("get_data_coverage", "Warehouse coverage overview or a specific dataset's coverage/status.", _obj({"dataset": _s("optional dataset name")}), _obj(), "READ", required_context=["Dataset"], handler=self._get_data_coverage))
        reg(ToolSpec("get_data_quality", "Data quality summary, open gaps and validation status.", _obj({}), _obj(), "ANALYZE", required_context=["Dataset", "Overview"], handler=self._get_data_quality))
        reg(ToolSpec("get_pipeline_status", "Daily pipeline status, latest run/steps, scheduler installation state and readiness.", _obj({"run_id": _s("optional")}), _obj(), "READ", required_context=["Pipeline"], handler=self._get_pipeline_status))
        reg(ToolSpec("get_job_status", "Background job status/list (Job Center).", _obj({"job_id": _s("optional"), "status": _s("optional"), "limit": _i("<=50")}), _obj(), "READ", required_context=["Pipeline"], handler=self._get_job_status))
        reg(ToolSpec("get_system_health", "System health snapshot across data/forward/paper/scheduler/account.", _obj({"section": _s("all|data|forward|paper|scheduler|account")}), _obj(), "READ", required_context=["Pipeline", "Overview"], handler=self._get_system_health))
        reg(ToolSpec("get_backup_status", "Backup inventory and latest verification status (hash-only).", _obj({}), _obj(), "READ", required_context=["Pipeline"], handler=self._get_backup_status))
        reg(ToolSpec("get_execution_parity", "Execution parity status (L1..L10) and honest caveats.", _obj({}), _obj(), "READ", required_context=["Pipeline"], handler=self._get_execution_parity))
        reg(ToolSpec("get_execution_replay", "Isolated V1/V2 frozen-order execution replay from validated historical state (multi-day supported). Returns per-day cash/equity/NAV/PnL/fees/turnover/anomalies/reconciliation, V1/V2 differences, prior-state provenance and explicit UNSUPPORTED status when historical state is missing. Read-only; no DB writes.", _obj({"start_date": _s("YYYY-MM-DD range start (default latest)"), "end_date": _s("YYYY-MM-DD range end (default start)"), "account_id": _s("optional account ID")}), _obj(), "READ", timeout_s=60.0, required_context=["Account", "Overview", "Pipeline"], handler=self._get_execution_replay))
        reg(ToolSpec("get_runtime_identity", "Actual loaded service runtime identity: process-start commit (NOT lazy current git HEAD), source HEAD, frontend build commit, consistency state (CONSISTENT/SOURCE_AHEAD/RESTART_REQUIRED/FRONTEND_OUTDATED/MIXED_VERSION_RISK/UNKNOWN), build id, process start time, data_version, execution model version, last daily run code evidence.", _obj({}), _obj(), "READ", required_context=["Pipeline", "Overview"], handler=self._get_runtime_identity))
        reg(ToolSpec("get_daily_operations", "Daily operations center state: scheduler installed/enabled state (configuration never implies installation), last run/success, next planned time, trigger source, data readiness, reconciliation result, recent error, backup status.", _obj({}), _obj(), "READ", required_context=["Pipeline"], handler=self._get_daily_operations))
        reg(ToolSpec("get_data_integrity", "Data integrity: benchmark derived v2 view used, historical placeholder rows preserved, data version, latest market date, known gaps/readiness warnings, legacy forward insufficient/backfilled warnings.", _obj({}), _obj(), "ANALYZE", required_context=["Dataset", "Overview", "Pipeline"], handler=self._get_data_integrity))
        reg(ToolSpec("get_run_manifests", "Run manifests / version provenance: recorded and inferred historical manifests with run_id, run_type, trigger, status, task execution code version vs data generation version, config hash, warnings, evidence.", _obj({"limit": _i("<=50")}), _obj(), "READ", required_context=["Pipeline"], handler=self._get_run_manifests))

    def _get_data_coverage(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import data_center as svc_d

        if args.get("dataset"):
            d = svc_d.dataset_detail(wctx, str(args["dataset"]))
            if d is None:
                raise LookupError(f"dataset {args['dataset']} not found")
            summary = f"数据集 {args['dataset']}：行数 {d.get('rows')}，日期 {d.get('min_date')}..{d.get('max_date')}。"
            return {"summary": summary, "data": sanitize_deep({k: v for k, v in d.items() if k not in ("coverage",)}), "citations": [{"type": "dataset", "id": str(args["dataset"]), "source": "warehouse metadata (read-only)", "route": f"/data-center?dataset={args['dataset']}"}]}
        ov = svc_d.overview(wctx)
        data = sanitize_deep({k: v for k, v in ov.items() if k in ("data_version", "storage", "datasets", "latest_stock_date", "latest_index_date", "latest_calendar_date", "readiness", "counts", "totals") or not isinstance(v, (dict, list))})
        summary = f"数据覆盖：data_version={ov.get('data_version')}，最新股票日期 {ov.get('latest_stock_date')}，最新指数日期 {ov.get('latest_index_date')}。"
        return {"summary": summary, "data": data, "citations": [{"type": "data_coverage", "source": "warehouse metadata (read-only)", "route": "/data-center"}]}

    def _get_data_quality(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import data_center as svc_d

        q = svc_d.quality(wctx)
        gaps = svc_d.gaps(wctx, limit=20)
        meta = wctx.warehouse_meta()
        data = {"quality": sanitize_deep(q), "gaps_total": gaps.get("total"), "gaps_sample": sanitize_deep((gaps.get("items") or [])[:15]), "validation": meta.get("validation"), "gaps_count_meta": meta.get("gaps_count")}
        pipeline_checks = None
        if wctx.mode != "DEMO":
            try:
                run = self._paper_rows(wctx, "SELECT run_id, run_date, status FROM daily_runs ORDER BY run_date DESC LIMIT 1")
                if run:
                    rid = run[0]["run_id"]
                    steps = {int(r["step_no"]): r for r in self._paper_rows(wctx, "SELECT step_no, status, outputs_json, reason FROM run_steps WHERE run_id=?", (rid,))}
                    def _out(no: int) -> dict[str, Any]:
                        try:
                            return json.loads((steps.get(no) or {}).get("outputs_json") or "{}")
                        except Exception:  # noqa: BLE001
                            return {}
                    s4 = _out(4)
                    s5 = _out(5)
                    ca_applied = [a for a in (s5.get("accounts") or []) if a.get("corporate_actions_applied")]
                    pipeline_checks = {
                        "run_id": rid, "run_date": run[0].get("run_date"), "run_status": run[0].get("status"),
                        "step2_reason": (steps.get(2) or {}).get("reason"),
                        "step4_anomaly_count": s4.get("anomaly_count"), "step4_issues": s4.get("issues"),
                        "step5_corporate_actions_applied_accounts": len(ca_applied),
                        "step12": _out(12), "step13_status": (steps.get(13) or {}).get("status"), "step14_status": (steps.get(14) or {}).get("status"),
                    }
            except Exception as exc:  # noqa: BLE001
                pipeline_checks = {"error": type(exc).__name__}
        data["pipeline_checks"] = pipeline_checks
        summary = f"数据质量：缺口总数 {gaps.get('total', meta.get('gaps_count'))}，验证状态 {meta.get('validation')}" + (f"，最新流水线异常 {pipeline_checks.get('step4_anomaly_count')} 项（{'; '.join((pipeline_checks.get('step4_issues') or [])[:2])}）" if pipeline_checks and pipeline_checks.get("step4_issues") else "") + "。"
        return {"summary": summary, "data": data, "citations": [{"type": "data_quality", "source": "warehouse metadata + gaps (read-only)", "route": "/data-center?tab=quality"}]}

    def _get_pipeline_status(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import operations as svc_o

        ov = svc_o.overview(wctx)
        run_detail = None
        if args.get("run_id"):
            run_detail = svc_o.daily_run_detail(wctx, str(args["run_id"]))
        latest = (ov.get("daily_runs") or {}).get("latest") or {}
        rid = args.get("run_id") or latest.get("run_id") or (ov.get("daily_runs") or {}).get("latest_run_id")
        if run_detail is None and rid:
            try:
                run_detail = svc_o.daily_run_detail(wctx, str(rid))
            except Exception:  # noqa: BLE001
                run_detail = None
        data = {"overview": sanitize_deep(ov), "run_detail": sanitize_deep(run_detail) if run_detail else None}
        status = (run_detail or {}).get("run", {}).get("status") if isinstance(run_detail, dict) else latest.get("status")
        summary = f"每日流水线最新运行：{(run_detail or {}).get('run', {}).get('run_id', rid)} 状态 {status}；自动化调度器已安装={(ov.get('scheduler') or {}).get('installed')}。"
        return {"summary": summary, "data": data, "citations": [{"type": "pipeline_status", "source": "paper.sqlite + operations artifacts (read-only)", "route": "/operations"}]}

    def _get_job_status(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        jm = svc.jobs
        if args.get("job_id"):
            job = jm.get_job(str(args["job_id"]))
            if job is None:
                raise LookupError(f"job {args['job_id']} not found")
            summary = f"任务 {job['job_id']} [{job['job_type']}] 状态 {job['status']}，进度 {round((job.get('progress') or 0) * 100)}%。"
            return {"summary": summary, "data": sanitize_deep(job), "citations": [{"type": "job", "id": str(args["job_id"]), "source": "job queue sqlite", "route": f"/jobs/{args['job_id']}"}]}
        limit = max(1, min(int(args.get("limit") or 20), 50))
        res = jm.list_jobs(status=args.get("status"), limit=limit)
        items = res.get("items") or []
        by_status: dict[str, int] = {}
        for j in items:
            by_status[str(j["status"])] = by_status.get(str(j["status"]), 0) + 1
        summary = f"任务中心共 {res.get('total')} 个任务，最近 {len(items)} 个状态分布 {by_status}。"
        return {"summary": summary, "data": {"total": res.get("total"), "counts": res.get("counts"), "items": sanitize_deep(items)}, "citations": [{"type": "jobs", "source": "job queue sqlite", "route": "/jobs"}]}

    def _get_system_health(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import operations as svc_o

        h = svc_o.health(wctx, section=str(args.get("section") or "all"))
        summary = f"系统健康总体状态：{h.get('overall_state')}；运行态 {h.get('run_state')}。"
        return {"summary": summary, "data": sanitize_deep(h), "citations": [{"type": "system_health", "source": "operations health (read-only)", "route": "/health"}]}

    def _get_backup_status(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import operations as svc_o

        b = svc_o.backups(wctx)
        latest = (b.get("items") or [None])[0] if b.get("items") else None
        summary = f"备份数量 {b.get('n_backups')}，最新 {latest.get('backup_id') if isinstance(latest, dict) else '—'}。"
        return {"summary": summary, "data": sanitize_deep({"n_backups": b.get("n_backups"), "latest": latest}), "citations": [{"type": "backups", "source": "backup manifests (read-only)", "route": "/operations"}]}

    def _get_execution_replay(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        if wctx.mode == "DEMO":
            return {"summary": "DEMO synthetic dataset has no real execution replay.", "data": {"available": False, "status": "SYNTHETIC_DEMO"}, "citations": []}
        from quantlab.paper.data import MarketData
        from quantlab.paper.execution_model import replay_v1_v2_multi_day
        from quantlab.storage.store import DataStore
        from quantlab.web.sqlite_ro import ro_connection

        db = wctx.mode_ctx.paper_db
        if not db.exists():
            return {"summary": "paper.sqlite not found", "data": {"available": False, "status": "UNAVAILABLE"}, "citations": []}
        with ro_connection(db, snapshot=True) as con:
            rows = con.execute("SELECT MAX(trading_date) d FROM nav_history").fetchone()
            latest = str(rows["d"])[:10] if rows and rows["d"] else None
            if not latest:
                return {"summary": "no nav_history rows yet", "data": {"available": False, "status": "WAITING_FOR_DATA"}, "citations": []}
            end = str(args.get("end_date") or args.get("start_date") or latest)[:10]
            start = str(args.get("start_date") or end)[:10]
            try:
                sd = dt.date.fromisoformat(start)
                ed = dt.date.fromisoformat(end)
            except Exception:  # noqa: BLE001
                raise ValueError("start_date/end_date must be YYYY-MM-DD") from None
            if ed < sd:
                raise ValueError("end_date must be >= start_date")
            if (ed - sd).days > 62:
                raise ValueError("replay range limited to 62 calendar days")
            if ed.isoformat() > latest:
                raise ValueError(f"end_date {ed.isoformat()} is after latest available nav date {latest}")

            class _RO:
                def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
                    return [dict(r) for r in con.execute(sql, params).fetchall()]
                def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
                    r = con.execute(sql, params).fetchone()
                    return dict(r) if r is not None else None

            data = MarketData(DataStore(wctx.settings))
            res = replay_v1_v2_multi_day(_RO(), data, start, end, account_id=str(args["account_id"]) if args.get("account_id") else None)
        if not res.get("ok"):
            summary = f"V1/V2 replay {start}..{end} unavailable: {res.get('status')} — {res.get('reason')}."
            return {"summary": summary, "data": {"available": False, **{k: res.get(k) for k in ("status", "reason", "schema", "replay_class", "unsupported") if k in res}}, "citations": [{"type": "execution_replay", "source": "paper.sqlite (read-only)", "date": end, "route": "/paper"}]}
        v1, v2 = res["v1"], res["v2"]
        data_out = {
            "available": True, "schema": res.get("schema"), "replay_class": res.get("replay_class"),
            "start_date": start, "end_date": end, "calendar": res.get("calendar"), "accounts": res.get("accounts"),
            "prior_states": res.get("prior_states"), "daily_differences_v2_minus_v1": res.get("daily_differences_v2_minus_v1"),
            "differences_v2_minus_v1": res.get("differences_v2_minus_v1"), "order_outcome_differences": res.get("order_outcome_differences"),
            "v1_totals": v1.get("totals"), "v2_totals": v2.get("totals"),
            "v2_daily": [{k: d.get(k) for k in ("trading_date", "cash", "market_value", "total_equity", "daily_pnl", "commission", "transfer_fee", "stamp_duty", "slippage", "impact", "n_trades", "reconciliation_all_pass", "anomalies")} for d in v2.get("daily", [])],
            "v1_daily": [{k: d.get(k) for k in ("trading_date", "cash", "market_value", "total_equity", "daily_pnl", "n_trades", "reconciliation_all_pass")} for d in v1.get("daily", [])],
            "note": "Frozen-order replay from validated prior nav_history snapshot; no DB writes; synthetic/historical replay is NOT forward evidence. Full-strategy replay is explicitly UNSUPPORTED.",
        }
        summary = (
            f"V1/V2 固定订单重放 {start}..{end}（{len(res.get('calendar') or [])} 个交易日，{len(res.get('accounts') or [])} 个账户）："
            f"V2 成交 {v2['totals']['n_trades']} 笔，期末权益 {v2['totals']['equity_total']:,.2f}，PnL {v2['totals']['pnl_total']:,.2f}；"
            f"V2−V1 差异：现金 {res['differences_v2_minus_v1'].get('cash_total', 0):.2f}、权益 {res['differences_v2_minus_v1'].get('equity_total', 0):.2f}、"
            f"commission {res['differences_v2_minus_v1'].get('commission', 0):.2f}、slippage {res['differences_v2_minus_v1'].get('slippage_cost', 0):.2f}、"
            f"execution_notional {res['differences_v2_minus_v1'].get('execution_notional', 0):.2f}（仅口径差异）。"
        )
        return {"summary": summary, "data": data_out, "citations": [{"type": "execution_replay", "source": "paper.sqlite (read-only) + local bars", "date": end, "route": "/paper"}]}

    def _get_execution_parity(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        from quantlab.web.services import operations as svc_o

        p = svc_o.parity(wctx)
        data = sanitize_deep({k: v for k, v in p.items() if k in ("overall_status", "all_passed", "summary", "layers", "experiments", "caveats", "notes") or not isinstance(v, (dict, list))})
        summary = f"执行一致性整体：{p.get('overall_status')}（all_passed={p.get('all_passed')}）；注意为 PARTIAL，legacy 引擎并非全量一致。"
        return {"summary": summary, "data": data, "citations": [{"type": "execution_parity", "source": "parity artifacts (read-only)", "route": "/operations"}]}

    # -------------------------------------------------------------- research write
    def _register_research_exec(self) -> None:
        reg = self._add
        reg(ToolSpec(
            "validate_research_spec", "Validate a Research Spec V2 (YAML or JSON dict) with the real engine validator; returns structured errors/summary.",
            _obj({"spec_yaml": _s("YAML string"), "spec": {"type": "object", "description": "spec object"}}),
            _obj(), "ANALYZE", estimated_cost="low (validation only)", side_effect="none", required_context=["Research"], handler=self._validate_research_spec,
        ))
        reg(ToolSpec(
            "compile_research_spec", "Validate + compile a Research Spec V2 into a typed DAG plan (returns plan hash, nodes, experiment stats; no execution).",
            _obj({"spec_yaml": _s("YAML string"), "spec": {"type": "object"}}),
            _obj(), "ANALYZE", estimated_cost="low (compile only)", side_effect="none", required_context=["Research"], handler=self._compile_research_spec,
        ))
        reg(ToolSpec(
            "estimate_research_cost", "Deterministic cost/budget estimate for a spec or parameters (configs, runtime, memory, budget check).",
            _obj({"spec_yaml": _s(), "spec": {"type": "object"}, "params": {"type": "object"}}),
            _obj(), "ANALYZE", estimated_cost="low (heuristic)", side_effect="none", required_context=["Research"], handler=self._estimate_research_cost,
        ))
        reg(ToolSpec(
            "submit_research_job", "Create a controlled RESEARCH job plan for user approval (does NOT execute until user clicks Execute; explicit budget authorization).",
            _obj({"topic": _s("research topic"), "factors": _arr("factor names"), "start": _s("YYYY-MM-DD"), "end": _s("YYYY-MM-DD"), "top_n": _i(), "rebalance": _s("weekly|daily|monthly"), "research_id": _s("optional")}),
            _obj(), "RESEARCH_WRITE", timeout_s=20.0, side_effect="creates pending plan; starts isolated job only after explicit user approval", required_context=["Research"], handler=self._submit_research_job,
        ))
        reg(ToolSpec(
            "submit_backtest_job", "Create a controlled BACKTEST job plan (low-vol/MAX etc.) for user approval; isolated output dir; never touches paper accounts.",
            _obj({"topic": _s("backtest description"), "factors": _arr("factor names e.g. low_vol, max"), "start": _s("YYYY-MM-DD"), "end": _s("YYYY-MM-DD"), "top_n": _i(), "rebalance": _s("weekly|daily|monthly")}),
            _obj(), "RESEARCH_WRITE", timeout_s=20.0, side_effect="creates pending plan; starts isolated job only after explicit user approval", required_context=["Research"], handler=self._submit_backtest_job,
        ))
        reg(ToolSpec(
            "cancel_research_job", "Cancel a queued/running research or backtest job (controlled cancellation; kills subprocess group).",
            _obj({"job_id": _s("required")}, ["job_id"]),
            _obj(), "RESEARCH_WRITE", side_effect="requests cancellation of the specified job", required_context=["Pipeline"], handler=self._cancel_research_job,
        ))

    def _validate_research_spec(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        raw = parse_spec_input(args.get("spec_yaml"), args.get("spec"))
        val = validate_spec_entry(raw)
        val.pop("normalized", None)
        summary = f"Spec 校验{'通过' if val.get('valid') else '失败'}：research_id={val.get('research_id')}，错误 {len(val.get('errors') or [])} 条。"
        return {"summary": summary, "data": {"validation": val, "spec_preview": {"research_id": val.get("research_id"), "name": val.get("name"), "periods": val.get("periods"), "n_features": val.get("n_features"), "n_variations": val.get("n_variations")}}, "citations": [{"type": "research_spec_validation", "source": "quantlab.engine.spec_v2.validate_spec_v2"}]}

    def _compile_research_spec(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        raw = parse_spec_input(args.get("spec_yaml"), args.get("spec"))
        comp = compile_spec_entry(raw)
        summary = f"Spec 编译{'成功' if comp.get('compiled') else '失败'}：节点 {comp.get('n_nodes')}，plan_hash {comp.get('plan_hash')}。"
        return {"summary": summary, "data": {"compilation": comp}, "citations": [{"type": "research_spec_compile", "source": "quantlab.engine.compiler.compile_spec_v2"}]}

    def _estimate_research_cost(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        raw = None
        if args.get("spec_yaml") or args.get("spec"):
            raw = parse_spec_input(args.get("spec_yaml"), args.get("spec"))
        est = estimate_cost(raw, params=args.get("params") or {})
        summary = f"估算：{est['n_backtest_configs']} 个回测配置，预计耗时 ~{est['estimated_runtime_minutes']} 分钟，内存 ~{est['estimated_memory_gb']} GB；预算决策 {est['budget_decision']}。"
        return {"summary": summary, "data": {"estimate": est}, "citations": [{"type": "research_cost_estimate", "source": "deterministic heuristic"}]}

    def _build_plan(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any], *, job_type: str) -> dict[str, Any]:
        topic = str(args.get("topic") or ("受控低波动历史回测" if job_type == "BACKTEST" else "受控历史研究"))
        stage = "EXPLORATORY"
        data_version = None if wctx.mode == "DEMO" else wctx.data_version()
        try:
            spec = build_research_spec(
                topic=topic, factors=args.get("factors") or None,
                start=str(args.get("start") or ("2024-01-01" if wctx.mode == "DEMO" else "2024-01-01")),
                end=str(args.get("end") or "2024-06-30"),
                top_n=int(args.get("top_n") or 30), rebalance=str(args.get("rebalance") or "weekly"),
                data_version=data_version,
            )
            raw = spec
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"invalid research parameters: {exc}") from exc
        val = validate_spec_entry(raw)
        comp = compile_spec_entry(raw) if val.get("valid") else {"compiled": False, "errors": val.get("errors")}
        est = estimate_cost(raw)
        spec_yaml = spec_to_yaml(raw)
        plan_card = {
            "schema": "quantlab.web_research_plan.v1",
            "job_type": job_type,
            "title": f"{'回测' if job_type == 'BACKTEST' else '研究'}计划 — {topic[:60]}",
            "hypothesis": (raw.get("spec") or {}).get("hypothesis"),
            "research_stage": stage,
            "data_range": (raw.get("spec") or {}).get("data", {}).get("start", "") + " .. " + (raw.get("spec") or {}).get("data", {}).get("end", ""),
            "universe": (raw.get("spec") or {}).get("universe"),
            "factors": list(((raw.get("spec") or {}).get("features") or {}).keys()),
            "controls": "无市值/行业中性化（历史市值/行业暴露数据限制；仅展示原始因子与基准对照）",
            "n_experiments": est["n_backtest_configs"],
            "cost_model": est["cost_model"],
            "estimate": est,
            "validation": val,
            "compilation": {k: comp.get(k) for k in ("compiled", "plan_hash", "n_nodes", "experiment_stats", "errors")},
            "spec_yaml": spec_yaml,
            "limitations": [
                "2016-2025（含已加载 2026）历史已在前期查看 → 探索性研究，非真正样本外。",
                "受控 web 任务：隔离输出目录，不修改纸面交易账户、冻结预测或生产报告。",
                "回测为理论 next-open / 手数 / T+1 / 成本模型模拟，不代表真实市场可成交性或容量。",
                "预算默认：最多 30 个回测配置、最长 60 分钟、重任务并发 1、内存 20GB；超出需用户决定。",
            ],
        }
        plan_id = f"plan_{dt.datetime.now(dt.UTC).strftime('%Y%m%d%H%M%S')}_{json.loads(json.dumps(meta or {})).get('turn_id') or 'x'}"[:64]
        svc.create_research_plan(
            plan_id=plan_id, session_id=meta.get("session_id"), turn_id=meta.get("turn_id"),
            job_type=job_type, title=plan_card["title"], spec_yaml=spec_yaml, plan_card=plan_card,
            budget=est, params={"topic": topic, "factors": args.get("factors") or [], "start": args.get("start"), "end": args.get("end"), "top_n": args.get("top_n")},
            mode=wctx.mode, replay_window=wctx.replay_window if wctx.mode == "HISTORICAL_REPLAY" else None,
        )
        return {
            "summary": f"已生成{('回测' if job_type == 'BACKTEST' else '研究')}计划 {plan_id}（{est['n_backtest_configs']} 个配置，预计 ~{est['estimated_runtime_minutes']} 分钟）。等待用户确认执行 / 修改 / 取消。",
            "requires_user_action": True,
            "action_type": "RESEARCH_PLAN_APPROVAL",
            "data": {"plan_id": plan_id, "status": "WAITING_FOR_USER", "plan": plan_card, "spec_yaml": spec_yaml, "budget": est, "validation": val, "compilation": plan_card["compilation"], "mode": wctx.mode},
            "citations": [{"type": "research_plan", "id": plan_id, "source": "deterministic spec generator + engine validate/compile"}],
        }

    def _submit_research_job(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        return self._build_plan(svc, wctx, args, meta, job_type="RESEARCH")

    def _submit_backtest_job(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        return self._build_plan(svc, wctx, args, meta, job_type="BACKTEST")

    def _cancel_research_job(self, svc: Any, wctx: Any, args: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        res = svc.jobs.cancel_job(str(args["job_id"]), reason="cancelled via agent tool")
        if not res.get("ok"):
            raise LookupError(res.get("error") or "job not found or cannot be cancelled")
        summary = f"任务 {args['job_id']} 已请求取消（状态 {res.get('status')}）。"
        return {"summary": summary, "data": res, "citations": [{"type": "job_cancel", "id": str(args["job_id"]), "source": "job queue sqlite", "route": f"/jobs/{args['job_id']}"}]}


def _bounded_for_storage(obj: Any, *, max_list: int = 40, max_depth: int = 5, depth: int = 0) -> Any:
    if depth > max_depth:
        return "…"
    if isinstance(obj, str):
        return scrub_secrets(obj)[:4000]
    if isinstance(obj, dict):
        return {str(k)[:80]: _bounded_for_storage(v, max_list=max_list, max_depth=max_depth, depth=depth + 1) for k, v in list(obj.items())[:80]}
    if isinstance(obj, (list, tuple)):
        return [_bounded_for_storage(v, max_list=max_list, max_depth=max_depth, depth=depth + 1) for v in list(obj)[:max_list]]
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    return obj


__all__ = ["ToolRegistry", "ToolSpec", "RESEARCH_WRITE_TOOLS", "PERMISSIONS"]
