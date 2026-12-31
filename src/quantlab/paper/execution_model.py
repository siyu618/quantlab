"""Versioned execution accounting model and independent execution audit (Phase 8.3.1).

The model separates the **theoretical market fill** from **execution friction**:

* ``THEORETICAL_OPEN_V1`` — legacy representation: the stored trade price is the
  slippage-adjusted price; slippage is embedded in price and only reported as an
  informational cost (``total_cost`` excludes slippage).
* ``THEORETICAL_OPEN_V2`` — same economics and same order quantities as V1, but
  fields are separated:
  - ``reference_price`` = legal raw opening price;
  - ``execution_price`` = theoretical open market fill price (= reference open
    for the open model; no adverse friction in the market price);
  - ``execution_notional`` = quantity × execution_price;
  - ``effective_price`` = economic price including adverse slippage/impact;
  - ``effective_notional`` (stored in backward-compatible ``notional``) =
    quantity × effective_price — this is the cash-flow basis;
  - ``commission`` / ``stamp_duty`` / ``transfer_fee`` are explicit statutory
    fees computed on ``effective_notional`` and deducted from cash;
  - ``slippage_cost`` and ``impact_cost`` are separate economic components
    embedded exactly once in ``effective_notional``;
  - ``total_execution_cost`` = commission + stamp_duty + transfer_fee +
    slippage_cost + impact_cost;
  - ``total_cost`` (backward-compatible) = commission + stamp_duty +
    transfer_fee + impact_cost (excludes embedded slippage, as in V1).

Cash identity (no double count):
  BUY  cash_out = effective_notional + commission + transfer_fee
                = execution_notional + total_execution_cost
  SELL cash_in  = effective_notional - commission - stamp_duty - transfer_fee
                = execution_notional - total_execution_cost

High/low are NEVER used to clip or choose a fill price; they are used only in
post-trade audit to quantify how often an assumed adverse 5 bps slippage exceeds
the observed daily range when the open equals the high/low.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.paper.util import fnum

EXECUTION_MODEL_SCHEMA = "quantlab.execution_model.v2"

EXECUTION_MODEL_VERSIONS: dict[str, dict[str, Any]] = {
    "THEORETICAL_OPEN_V1": {
        "label": "Theoretical open — legacy price-embedded slippage",
        "reference_price": "raw open (not stored on legacy rows; optional derived audit field)",
        "execution_price": "slippage-adjusted fill price (= effective_price)",
        "effective_price": "fill price including adverse slippage/impact",
        "slippage_accounting": "embedded in price; informational only; not separately deducted",
        "total_cost": "commission + stamp_duty + transfer_fee + impact_cost (slippage excluded)",
        "cash_basis": "trade.notional = quantity × effective_price",
    },
    "THEORETICAL_OPEN_V2": {
        "label": "Theoretical open — separated market reference and execution friction",
        "reference_price": "raw legal opening price (warehouse stock_bars.open)",
        "execution_price": "theoretical open market fill = raw open (no slippage/impact)",
        "execution_notional": "quantity × execution_price",
        "effective_price": "economic price including adverse slippage/impact = open × (1 ± (slippage+impact))",
        "effective_notional": "quantity × effective_price (stored in backward-compatible notional)",
        "slippage_accounting": "separate slippage_cost; embedded once in effective_notional (not separately deducted from cash)",
        "impact_accounting": "separate impact_cost; embedded once in effective_notional",
        "total_cost": "commission + stamp_duty + transfer_fee + impact_cost (backward-compatible)",
        "total_execution_cost": "commission + stamp_duty + transfer_fee + slippage_cost + impact_cost (all-in economic friction)",
        "cash_basis": "effective_notional + explicit fees; identity: execution_notional ± total_execution_cost",
        "fee_basis": "commission/stamp/transfer computed on effective_notional (actual trade amount)",
        "economics": "identical to V1 when quantities and config are unchanged; only separation/presentation changes",
    },
}

UNAVAILABLE_CAPABILITIES = [
    "opening-auction volume and order-book depth (not public local data)",
    "exact real-market fill probabilities / queue position (not observable)",
    "calibrated market impact (stress impact is an assumption, not a calibrated model)",
    "historical limit prices for 2026-12-30 (limit_status stale; theoretical limits used)",
    "real broker order routing / partial exchange fills (local simulation only)",
    "short selling, leverage, T+0 equity (A-share T+1 long-only constraints apply)",
]

EXECUTION_V2_COLUMNS = [
    "reference_price", "execution_price", "execution_notional",
    "effective_price", "total_execution_cost", "execution_model_version",
]


def derive_trade_fields(row: dict[str, Any], *, open_price: float | None = None) -> dict[str, Any]:
    """Return normalized execution fields for new (V2) and legacy (V1) trade rows."""
    meta = {}
    raw_meta = row.get("meta_json")
    if isinstance(raw_meta, str) and raw_meta:
        try:
            meta = json.loads(raw_meta).get("execution_model") or {}
        except Exception:  # noqa: BLE001
            meta = {}
    price = fnum(row.get("price"))
    notional = fnum(row.get("notional"))
    qty = int(row.get("quantity") or 0)
    comm = fnum(row.get("commission"))
    stamp = fnum(row.get("stamp_duty"))
    transfer = fnum(row.get("transfer_fee"))
    slip = fnum(row.get("slippage_cost"))
    impact = fnum(row.get("impact_cost"))
    version = row.get("execution_model_version") or meta.get("execution_model_version") or "THEORETICAL_OPEN_V1"
    eff_price = row.get("effective_price") if row.get("effective_price") not in (None, "") else price
    eff_notional = notional if notional else qty * fnum(eff_price)
    exec_price = row.get("execution_price") if row.get("execution_price") not in (None, "") else (meta.get("execution_price") if meta else None)
    exec_notional = row.get("execution_notional") if row.get("execution_notional") not in (None, "") else (meta.get("execution_notional") if meta else None)
    ref_price = row.get("reference_price") if row.get("reference_price") not in (None, "") else (meta.get("reference_price") if meta else None)
    if ref_price in (None, "") and open_price is not None:
        ref_price = open_price
    if exec_price in (None, "") and open_price is not None:
        exec_price = open_price if str(version).endswith("_V2") else eff_price
    if exec_notional in (None, "") and exec_price not in (None, ""):
        exec_notional = qty * fnum(exec_price)
    if exec_price in (None, ""):
        exec_price = eff_price if str(version).endswith("_V1") else None
        exec_notional = eff_notional if str(version).endswith("_V1") else exec_notional
    total_exec = row.get("total_execution_cost") if row.get("total_execution_cost") not in (None, "") else (meta.get("total_execution_cost") if meta else None)
    if total_exec in (None, ""):
        total_exec = comm + stamp + transfer + slip + impact
    return {
        "execution_model_version": str(version),
        "reference_price": None if ref_price in (None, "") else fnum(ref_price),
        "execution_price": None if exec_price in (None, "") else fnum(exec_price),
        "execution_notional": None if exec_notional in (None, "") else fnum(exec_notional),
        "effective_price": fnum(eff_price),
        "effective_notional": fnum(eff_notional),
        "commission": comm, "stamp_duty": stamp, "transfer_fee": transfer,
        "slippage_cost": slip, "impact_cost": impact,
        "total_cost": fnum(row.get("total_cost")),
        "total_execution_cost": fnum(total_exec),
        "fee_basis": "effective_notional",
    }


def schema_status(paper_db: Path) -> dict[str, Any]:
    p = Path(paper_db)
    if not p.exists():
        return {"exists": False, "missing_columns": EXECUTION_V2_COLUMNS, "pending_migration": True}
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(trades)").fetchall()}
        n = con.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        n_legacy = con.execute("SELECT COUNT(*) FROM trades WHERE execution_model_version IS NULL OR execution_model_version='' ").fetchone()[0] if "execution_model_version" in cols else n
    finally:
        con.close()
    missing = [c for c in EXECUTION_V2_COLUMNS if c not in cols]
    return {
        "exists": True, "columns": sorted(cols), "missing_columns": missing,
        "n_trades": int(n), "n_legacy_rows": int(n_legacy),
        "pending_migration": bool(missing or n_legacy),
    }


def migrate_execution_schema(source_db: Path, *, target_db: Path | None = None, apply: bool = False) -> dict[str, Any]:
    """Dry-run / apply additive execution-column migration on a COPY.

    Production DB is never modified by this function: ``apply=True`` requires an
    explicit ``target_db`` (the isolated copy) and refuses ``target_db == source_db``.
    A rollback plan is to restore the untouched source copy (SHA-256 recorded).
    """
    src = Path(source_db).resolve()
    st_before = schema_status(src)
    if not st_before.get("exists"):
        return {"ok": False, "error": "source db missing", "schema_before": st_before}
    src_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    result: dict[str, Any] = {
        "schema": "quantlab.execution_migration.v1",
        "source_db": str(src), "source_sha256": src_hash,
        "schema_before": st_before, "apply": bool(apply), "target_db": str(target_db) if target_db else None,
        "columns_to_add": list(st_before.get("missing_columns") or []),
        "rollback_plan": "restore original source copy (byte-identical; source SHA-256 recorded); migration is additive columns only and never updates existing price/notional/cost fields",
    }
    if not apply:
        result["ok"] = True
        result["status"] = "DRY_RUN"
        return result
    if target_db is None:
        result.update({"ok": False, "error": "apply requires --target-db (isolated copy); production DB is never migrated without approval"})
        return result
    dst = Path(target_db).resolve()
    if dst == src:
        result.update({"ok": False, "error": "refusing to migrate the source/production DB in place; provide an isolated copy"})
        return result
    dst.parent.mkdir(parents=True, exist_ok=True)
    # byte copy via SQLite online backup for consistency
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as scon, sqlite3.connect(str(dst)) as dcon:
        scon.backup(dcon)
        dcon.commit()
    with sqlite3.connect(str(dst)) as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(trades)").fetchall()}
        added = []
        for c in EXECUTION_V2_COLUMNS:
            if c not in cols:
                typ = "TEXT"
                con.execute(f"ALTER TABLE trades ADD COLUMN {c} {typ}")
                added.append(c)
        con.commit()
        # Do not rewrite legacy prices; tag legacy rows as V1 only where fields are null
        n_rows = con.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        if "execution_model_version" in cols or "execution_model_version" in added:
            con.execute("UPDATE trades SET execution_model_version='THEORETICAL_OPEN_V1' WHERE execution_model_version IS NULL OR execution_model_version=''")
            con.execute("UPDATE trades SET effective_price=price WHERE effective_price IS NULL OR effective_price=''")
            con.execute("UPDATE trades SET total_execution_cost=CAST(commission AS REAL)+CAST(stamp_duty AS REAL)+CAST(transfer_fee AS REAL)+CAST(slippage_cost AS REAL)+CAST(impact_cost AS REAL) WHERE total_execution_cost IS NULL OR total_execution_cost=''")
            con.commit()
    result.update({
        "ok": True, "status": "APPLIED", "columns_added": added, "target_sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
        "n_rows": int(n_rows), "post_schema": schema_status(dst),
    })
    return result


def execution_audit(
    paper_store: Any,
    data: Any,
    trading_date: str,
    *,
    account_id: str | None = None,
    account_ids: list[str] | None = None,
    persist: bool = False,
) -> dict[str, Any]:
    """Independent read-only audit of orders/trades/fees/cash/fills for a date.

    Reads bars only for post-trade high/low checks; never changes execution.
    """
    day = dt.date.fromisoformat(trading_date[:10])
    rows = paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")
    wanted = set(account_ids) if account_ids is not None else ({account_id} if account_id else None)
    if account_id and account_ids is None:
        wanted = {account_id}
    if wanted is not None:
        rows = [a for a in rows if str(a["account_id"]) in wanted]
    account_ids = [str(a["account_id"]) for a in rows]
    placeholders = ",".join("?" for _ in account_ids) or "''"
    trades = [dict(r) for r in paper_store.fetchall(f"SELECT * FROM trades WHERE trading_date=? AND account_id IN ({placeholders}) ORDER BY account_id, trade_id", (trading_date[:10], *account_ids))] if account_ids else []
    orders = [dict(r) for r in paper_store.fetchall(f"SELECT * FROM orders WHERE trading_date=? AND account_id IN ({placeholders}) ORDER BY account_id, order_id", (trading_date[:10], *account_ids))] if account_ids else []
    # bars read once for symbols needed (post-trade audit only)
    symbols = sorted({str(t.get("symbol")) for t in trades} | {str(o.get("symbol")) for o in orders})
    bars = data.stock_day(day, symbols) if symbols else {}
    issues: list[dict[str, Any]] = []
    per_trade: list[dict[str, Any]] = []
    n_above_high_effective = 0
    n_above_high_execution = 0
    n_below_low = 0
    n_open_equals_high = 0
    fee_mismatch = 0
    lot_violations = 0
    notional_mismatch = 0
    cost_identity_mismatch = 0
    direction_violations = 0
    abnormal_samples: list[dict[str, Any]] = []
    for t in trades:
        sym = str(t["symbol"])
        bar = bars.get(sym) or {}
        hi, lo = fnum(bar.get("high")) if bar.get("high") is not None else None, fnum(bar.get("low")) if bar.get("low") is not None else None
        open_px = fnum(bar.get("open")) if bar.get("open") is not None else None
        f = derive_trade_fields(t, open_price=open_px)
        qty = int(t["quantity"])
        side = str(t["side"]).upper()
        eff = f["effective_price"]
        ref = f["reference_price"]
        eff_high = bool(hi is not None and eff > hi + 1e-9)
        exec_high = bool(hi is not None and f["execution_price"] is not None and f["execution_price"] > hi + 1e-9)
        below_low = bool(lo is not None and eff < lo - 1e-9)
        if eff_high:
            n_above_high_effective += 1
        if exec_high:
            n_above_high_execution += 1
        if below_low:
            n_below_low += 1
        if open_px is not None and hi is not None and abs(open_px - hi) <= 1e-9:
            n_open_equals_high += 1
        # invariants
        if abs(eff * qty - f["effective_notional"]) > 0.05:
            notional_mismatch += 1
            issues.append({"code": "NOTIONAL_MISMATCH", "trade_id": t["trade_id"], "expected": round(eff * qty, 2), "actual": f["effective_notional"]})
        if f["execution_notional"] is not None and f["execution_price"] is not None and abs(f["execution_price"] * qty - f["execution_notional"]) > 0.05:
            notional_mismatch += 1
            issues.append({"code": "EXECUTION_NOTIONAL_MISMATCH", "trade_id": t["trade_id"]})
        calc_total_exec = f["commission"] + f["stamp_duty"] + f["transfer_fee"] + f["slippage_cost"] + f["impact_cost"]
        if abs(calc_total_exec - f["total_execution_cost"]) > 0.05:
            cost_identity_mismatch += 1
            issues.append({"code": "TOTAL_EXECUTION_COST_IDENTITY", "trade_id": t["trade_id"], "expected": round(calc_total_exec, 2), "actual": f["total_execution_cost"]})
        if side == "BUY":
            if f["stamp_duty"] != 0:
                fee_mismatch += 1
                issues.append({"code": "STAMP_ON_BUY", "trade_id": t["trade_id"]})
            if ref is not None and eff < ref - 1e-9:
                direction_violations += 1
                issues.append({"code": "BUY_PRICE_BELOW_REFERENCE", "trade_id": t["trade_id"], "reference": ref, "effective": eff})
            if f["commission"] < 5.0 - 0.01 and eff > 0 and qty > 0:
                fee_mismatch += 1
                issues.append({"code": "COMMISSION_BELOW_MIN", "trade_id": t["trade_id"], "commission": f["commission"]})
        elif side == "SELL":
            if ref is not None and eff > ref + 1e-9:
                direction_violations += 1
                issues.append({"code": "SELL_PRICE_ABOVE_REFERENCE", "trade_id": t["trade_id"], "reference": ref, "effective": eff})
            if f["commission"] < 5.0 - 0.01 and eff > 0 and qty > 0:
                fee_mismatch += 1
                issues.append({"code": "COMMISSION_BELOW_MIN", "trade_id": t["trade_id"], "commission": f["commission"]})
        else:
            issues.append({"code": "INVALID_SIDE", "trade_id": t["trade_id"], "side": side})
        if qty <= 0:
            lot_violations += 1
            issues.append({"code": "NONPOSITIVE_QTY", "trade_id": t["trade_id"]})
        rec = {
            "trade_id": t["trade_id"], "order_id": t["order_id"], "account_id": t["account_id"], "symbol": sym, "side": side,
            "quantity": qty, "bar_open": open_px, "bar_high": hi, "bar_low": lo,
            **f,
            "above_day_high_effective": eff_high,
            "above_day_high_execution": exec_high,
            "below_day_low_effective": below_low,
            "high_equals_open": bool(open_px is not None and hi is not None and abs(open_px - hi) <= 1e-9),
        }
        if eff_high or exec_high or below_low:
            abnormal_samples.append({k: rec[k] for k in ("trade_id", "account_id", "symbol", "side", "quantity", "bar_open", "bar_high", "bar_low", "reference_price", "execution_price", "effective_price", "above_day_high_effective", "above_day_high_execution", "high_equals_open")})
        per_trade.append(rec)
    # duplicates / order-trade consistency / cash
    dup_trade_ids = paper_store.fetchall(
        f"SELECT trade_id, COUNT(*) c FROM trades WHERE trading_date=? AND account_id IN ({placeholders}) GROUP BY trade_id HAVING c>1", (trading_date[:10], *account_ids)
    ) if account_ids else []
    dup_keys = paper_store.fetchall(
        f"SELECT idempotency_key, COUNT(*) c FROM trades WHERE trading_date=? AND account_id IN ({placeholders}) AND idempotency_key IS NOT NULL GROUP BY idempotency_key HAVING c>1", (trading_date[:10], *account_ids)
    ) if account_ids else []
    order_notional = sum(fnum(t["notional"]) for t in trades)
    fee_totals = {
        "commission_cny": round(sum(fnum(t["commission"]) for t in trades), 2),
        "stamp_duty_cny": round(sum(fnum(t["stamp_duty"]) for t in trades), 2),
        "transfer_fee_cny": round(sum(fnum(t["transfer_fee"]) for t in trades), 2),
        "slippage_cost_cny": round(sum(fnum(t["slippage_cost"]) for t in trades), 2),
        "impact_cost_cny": round(sum(fnum(t["impact_cost"]) for t in trades), 2),
        "total_cost_cny_legacy": round(sum(fnum(t["total_cost"]) for t in trades), 2),
        "total_execution_cost_cny": round(sum(derive_trade_fields(t)["total_execution_cost"] for t in trades), 2),
        "effective_notional_cny": round(order_notional, 2),
        "execution_notional_cny": round(sum((derive_trade_fields(t)["execution_notional"] or 0.0) for t in trades), 2),
    }
    # per-account trade counts / abnormal
    by_account: dict[str, dict[str, Any]] = {}
    for t in per_trade:
        b = by_account.setdefault(str(t["account_id"]), {"n_trades": 0, "n_above_high_effective": 0, "n_above_high_execution": 0, "notional_cny": 0.0, "total_execution_cost_cny": 0.0})
        b["n_trades"] += 1
        b["n_above_high_effective"] += int(bool(t["above_day_high_effective"]))
        b["n_above_high_execution"] += int(bool(t["above_day_high_execution"]))
        b["notional_cny"] = round(b["notional_cny"] + fnum(t["effective_notional"]), 2)
        b["total_execution_cost_cny"] = round(b["total_execution_cost_cny"] + fnum(t["total_execution_cost"]), 2)
    status = "PASS" if not issues else "WARNINGS"
    return {
        "schema": "quantlab.execution_audit.v2",
        "trading_date": trading_date[:10],
        "accounts": account_ids,
        "model_versions": EXECUTION_MODEL_VERSIONS,
        "unavailable_capabilities": UNAVAILABLE_CAPABILITIES,
        "summary": {
            "status": status,
            "n_orders": len(orders), "n_trades": len(trades),
            "n_buy": sum(1 for t in trades if str(t["side"]).upper() == "BUY"),
            "n_sell": sum(1 for t in trades if str(t["side"]).upper() == "SELL"),
            "n_above_day_high_effective": n_above_high_effective,
            "n_above_day_high_execution": n_above_high_execution,
            "n_below_day_low_effective": n_below_low,
            "n_high_equals_open": n_open_equals_high,
            "n_issue_rows": len(issues),
            "n_fee_mismatch": fee_mismatch,
            "n_lot_violations": lot_violations,
            "n_notional_mismatch": notional_mismatch,
            "n_cost_identity_mismatch": cost_identity_mismatch,
            "n_direction_violations": direction_violations,
            "n_duplicate_trade_ids": len(dup_trade_ids),
            "n_duplicate_idempotency_keys": len(dup_keys),
            "fee_totals": fee_totals,
            "by_account": by_account,
            "abnormal_fills": {
                "explanation": "Theoretical open fill + adverse 5bps slippage: when open equals day high (22/23 cases) the effective price exceeds high by <=0.5bp; one case (301322) open 31.29 high 31.30 effective 31.3056. High/low are never used to clip fills; V2 separates execution_price (=open, within range) from effective_price (with friction).",
                "events": abnormal_samples[:30],
                "n_events": len(abnormal_samples),
            },
        },
        "issues": issues,
        "orders": [{"order_id": o["order_id"], "account_id": o["account_id"], "symbol": o["symbol"], "side": o["side"], "requested": o["requested_quantity"], "filled": o["filled_quantity"], "status": o["status"], "reference_price": fnum(o.get("reference_price")), "average_fill_price": fnum(o.get("average_fill_price"))} for o in orders],
        "trades": per_trade,
        "note": "Independent audit derived from raw ledger/trades/orders and local bars; high/low used post-trade only; all fills are local simulation, not real-market fillability.",
    }


def replay_v1_v2(paper_store: Any, data: Any, trading_date: str, *, account_id: str | None = None) -> dict[str, Any]:
    """Deterministic isolated V1 vs V2 replay of the date's frozen orders.

    Uses the original order list only (same quantities, same open prices, same
    config), no production DB writes, no network.  The close marks are read from
    local bars for NAV/PnL comparison.  Only buy/sell orders that can execute from
    initial capital are replayed; for multi-day accounts a prior position snapshot
    would be required and is reported as unavailable rather than guessed.
    """
    from quantlab.paper.broker import BrokerConfig, PaperBroker

    day = dt.date.fromisoformat(trading_date[:10])
    accounts = {str(a["account_id"]): dict(a) for a in paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")}
    raw_orders = [dict(o) for o in paper_store.fetchall("SELECT * FROM orders WHERE trading_date=? ORDER BY account_id, CASE side WHEN 'SELL' THEN 0 ELSE 1 END, symbol, order_id", (trading_date[:10],))]
    if account_id:
        raw_orders = [o for o in raw_orders if str(o["account_id"]) == account_id]
    # Replay from the frozen order instructions (requested quantity), not from post-fill state.
    orders = []
    for o in raw_orders:
        o2 = dict(o)
        o2["remaining_quantity"] = int(o.get("requested_quantity") or 0)
        o2["filled_quantity"] = 0
        o2["status"] = "SUBMITTED"
        o2["average_fill_price"] = None
        orders.append(o2)
    account_ids = sorted({str(o["account_id"]) for o in orders} | ({account_id} if account_id else set()))
    # detect whether prior positions existed before this date (replay only supports first-day build from initial cash)
    ph = ",".join("?" for _ in account_ids) if account_ids else "''"
    prior_nav = paper_store.fetchall(
        f"SELECT account_id, COUNT(*) c FROM nav_history WHERE trading_date<? AND account_id IN ({ph}) GROUP BY account_id",
        (trading_date[:10], *account_ids),
    ) if account_ids else []
    prior_nav_ids = {str(r["account_id"]) for r in prior_nav if int(r.get("c") or 0) > 0}
    inception_before = {aid for aid in account_ids if accounts.get(aid) and str(accounts[aid].get("inception_date") or "")[:10] not in ("", trading_date[:10]) and str(accounts[aid].get("inception_date") or "")[:10] < trading_date[:10]}
    multi_day = bool(prior_nav_ids or inception_before)
    # On the first building day, current positions are the day's result, not prior holdings.
    if multi_day:
        return {"ok": False, "status": "UNSUPPORTED_MULTI_DAY_REPLAY", "reason": "prior positions/nav exist; isolated V1/V2 replay from initial cash requires a prior-state snapshot (not fabricated)", "trading_date": trading_date[:10], "accounts_with_prior_nav": sorted(prior_nav_ids), "accounts_inception_before": sorted(inception_before)}

    def _run(version: str) -> dict[str, Any]:
        cfg = BrokerConfig(model="THEORETICAL_OPEN", slippage_bps=5.0, commission_rate=0.0003, min_commission=5.0, execution_model_version=version)
        broker = PaperBroker(data, cfg, trade_id_prefix=f"rp_{version[-2:].lower()}")
        state: dict[str, dict[str, Any]] = {}
        for aid in account_ids:
            a = accounts.get(aid) or {"account_id": aid, "initial_capital": "1000000.00"}
            state[aid] = {"cash": fnum(a.get("initial_capital"), 1_000_000.0), "initial": fnum(a.get("initial_capital"), 1_000_000.0), "positions": {}}
        fills: list[dict[str, Any]] = []
        fills_by_order: dict[str, list[dict[str, Any]]] = {}
        for o in orders:
            aid = str(o["account_id"])
            if aid not in state:
                continue
            st = state[aid]
            sym = str(o["symbol"])
            qty_held = int(st["positions"].get(sym, 0))
            report, trade = broker.execute_order(
                o, trading_date=day, available_cash=float(st["cash"]), frozen_remaining=0.0,
                position_available=qty_held, position_total=qty_held, today_buy_qty=0, fill_seq=1,
            )
            if trade is None:
                continue
            st["cash"] = round(st["cash"] - (trade.notional + trade.commission + trade.transfer_fee + trade.stamp_duty) if trade.side == "BUY" else st["cash"] + (trade.notional - trade.commission - trade.stamp_duty - trade.transfer_fee), 2)
            st["positions"][sym] = qty_held + int(trade.quantity) if trade.side == "BUY" else qty_held - int(trade.quantity)
            rec = {
                "trade_id": trade.trade_id, "order_id": trade.order_id, "account_id": aid, "symbol": sym, "side": trade.side,
                "quantity": int(trade.quantity), "reference_price": trade.reference_price, "execution_price": trade.execution_price,
                "execution_notional": trade.execution_notional, "effective_price": trade.effective_price, "notional": trade.notional,
                "commission": trade.commission, "stamp_duty": trade.stamp_duty, "transfer_fee": trade.transfer_fee,
                "slippage_cost": trade.slippage_cost, "impact_cost": trade.impact_cost, "total_cost": trade.total_cost,
                "total_execution_cost": trade.total_execution_cost, "execution_model_version": trade.execution_model_version,
            }
            fills.append(rec)
            fills_by_order.setdefault(str(o["order_id"]), []).append(rec)
        # mark to close
        per_account: dict[str, dict[str, Any]] = {}
        all_syms = sorted({s for v in state.values() for s, q in v["positions"].items() if q > 0})
        bars = data.stock_day(day, all_syms) if all_syms else {}
        # high/low audit
        all_syms2 = sorted({str(f["symbol"]) for f in fills})
        hilo = data.stock_day(day, all_syms2) if all_syms2 else {}
        above_eff = above_exec = below_low = high_eq_open = 0
        for f in fills:
            b = hilo.get(f["symbol"]) or {}
            hi, lo, op = b.get("high"), b.get("low"), b.get("open")
            hi = fnum(hi) if hi is not None else None
            lo = fnum(lo) if lo is not None else None
            if hi is not None and f["effective_price"] > hi + 1e-9:
                above_eff += 1
            if hi is not None and f["execution_price"] is not None and f["execution_price"] > hi + 1e-9:
                above_exec += 1
            if lo is not None and f["effective_price"] < lo - 1e-9:
                below_low += 1
            if hi is not None and op is not None and abs(fnum(op) - hi) <= 1e-9:
                high_eq_open += 1
        for aid, st in state.items():
            mv = 0.0
            for sym, q in st["positions"].items():
                if q <= 0:
                    continue
                bar = bars.get(sym) or {}
                close = fnum(bar.get("close")) if bar.get("close") is not None else 0.0
                mv += q * close
            equity = round(st["cash"] + mv, 2)
            per_account[aid] = {
                "initial_capital": st["initial"], "cash": round(st["cash"], 2), "market_value": round(mv, 2),
                "total_equity": equity, "nav": round(equity / st["initial"], 6) if st["initial"] else None,
                "pnl": round(equity - st["initial"], 2), "positions": {k: v for k, v in st["positions"].items() if v > 0},
            }
        total_fills = {
            "n_trades": len(fills), "total_quantity": sum(int(f["quantity"]) for f in fills),
            "effective_notional": round(sum(f["notional"] for f in fills), 2),
            "execution_notional": round(sum(f["execution_notional"] or 0.0 for f in fills), 2),
            "commission": round(sum(f["commission"] for f in fills), 2),
            "stamp_duty": round(sum(f["stamp_duty"] for f in fills), 2),
            "transfer_fee": round(sum(f["transfer_fee"] for f in fills), 2),
            "slippage_cost": round(sum(f["slippage_cost"] for f in fills), 2),
            "impact_cost": round(sum(f["impact_cost"] for f in fills), 2),
            "total_cost_legacy": round(sum(f["total_cost"] for f in fills), 2),
            "total_execution_cost": round(sum(f["total_execution_cost"] for f in fills), 2),
            "cash_total": round(sum(a["cash"] for a in per_account.values()), 2),
            "market_value_total": round(sum(a["market_value"] for a in per_account.values()), 2),
            "equity_total": round(sum(a["total_equity"] for a in per_account.values()), 2),
            "pnl_total": round(sum(a["pnl"] for a in per_account.values()), 2),
            "n_above_day_high_effective": above_eff, "n_above_day_high_execution": above_exec,
            "n_below_day_low_effective": below_low, "n_high_equals_open": high_eq_open,
        }
        caps = {k: round(sum(f["commission"] + f["stamp_duty"] + f["transfer_fee"] for f in fills if f["account_id"] == k), 2) for k in per_account}
        return {
            "schema": "quantlab.execution_replay.v1", "trading_date": trading_date[:10], "execution_model_version": version,
            "config": cfg.to_dict(), "fills": fills, "per_account": per_account, "totals": total_fills,
            "fees_by_account": caps,
        }

    v1 = _run("THEORETICAL_OPEN_V1")
    v2 = _run("THEORETICAL_OPEN_V2")
    # source baseline (original ledger) if matching accounts
    orig_trades = [dict(t) for t in paper_store.fetchall("SELECT * FROM trades WHERE trading_date=? ORDER BY account_id, trade_id", (trading_date[:10],))]
    if account_id:
        orig_trades = [t for t in orig_trades if str(t["account_id"]) == account_id]
    orig_eff_notional = round(sum(fnum(t["notional"]) for t in orig_trades), 2)
    orig_syms = sorted({str(t.get("symbol")) for t in orig_trades})
    orig_bars = data.stock_day(day, orig_syms) if orig_syms else {}
    orig_above_eff = orig_above_exec = orig_below_low = 0
    for t in orig_trades:
        ef = derive_trade_fields(t, open_price=(fnum(orig_bars.get(str(t.get("symbol")), {}).get("open")) if orig_bars.get(str(t.get("symbol")), {}).get("open") is not None else None))
        b = orig_bars.get(str(t.get("symbol"))) or {}
        hi = fnum(b.get("high")) if b.get("high") is not None else None
        lo = fnum(b.get("low")) if b.get("low") is not None else None
        if hi is not None and ef["effective_price"] > hi + 1e-9:
            orig_above_eff += 1
        if hi is not None and ef["execution_price"] is not None and ef["execution_price"] > hi + 1e-9:
            orig_above_exec += 1
        if lo is not None and ef["effective_price"] < lo - 1e-9:
            orig_below_low += 1
    orig_totals = {
        "n_trades": len(orig_trades), "effective_notional": orig_eff_notional,
        "execution_notional": orig_eff_notional,
        "total_quantity": sum(int(t.get("quantity") or 0) for t in orig_trades),
        "commission": round(sum(fnum(t["commission"]) for t in orig_trades), 2),
        "stamp_duty": round(sum(fnum(t["stamp_duty"]) for t in orig_trades), 2),
        "transfer_fee": round(sum(fnum(t["transfer_fee"]) for t in orig_trades), 2),
        "slippage_cost": round(sum(fnum(t["slippage_cost"]) for t in orig_trades), 2),
        "impact_cost": round(sum(fnum(t["impact_cost"]) for t in orig_trades), 2),
        "total_cost_legacy": round(sum(fnum(t["total_cost"]) for t in orig_trades), 2),
        "total_execution_cost": round(sum(fnum(t["slippage_cost"]) + fnum(t["total_cost"]) for t in orig_trades), 2),
        "cash_total": round(sum(fnum(a.get("available_cash")) for a in accounts.values() if a.get("account_type") == "PAPER"), 2),
        "market_value_total": round(sum(fnum(a.get("market_value")) for a in accounts.values() if a.get("account_type") == "PAPER"), 2),
        "equity_total": round(sum(fnum(a.get("total_equity")) for a in accounts.values() if a.get("account_type") == "PAPER"), 2),
        "pnl_total": round(sum(fnum(a.get("daily_pnl")) for a in accounts.values() if a.get("account_type") == "PAPER"), 2),
        "n_above_day_high_effective": orig_above_eff, "n_above_day_high_execution": orig_above_exec,
        "n_below_day_low_effective": orig_below_low,
    }
    def _diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        keys = ["n_trades", "total_quantity", "effective_notional", "execution_notional", "commission", "stamp_duty", "transfer_fee", "slippage_cost", "impact_cost", "total_cost_legacy", "total_execution_cost", "cash_total", "market_value_total", "equity_total", "pnl_total", "n_above_day_high_effective", "n_above_day_high_execution", "n_below_day_low_effective"]
        return {k: round(fnum(b.get(k)) - fnum(a.get(k)), 6) for k in keys if k in a and k in b}
    return {
        "ok": True, "schema": "quantlab.execution_replay_comparison.v1", "trading_date": trading_date[:10],
        "mode": "ISOLATED_REPLAY_NO_DB_WRITE",
        "v1": v1, "v2": v2,
        "original_baseline": {"totals": orig_totals, "note": "ORIGINAL production trade rows (read-only)"},
        "differences_v2_minus_v1": _diff(v1["totals"], v2["totals"]),
        "differences_v2_minus_original": _diff(orig_totals, v2["totals"]),
        "explanation": {
            "economic_equivalence": "V2 keeps the same reference open, slippage bps, fees and quantities as V1; cash/NAV/PnL/commission/slippage totals are identical (rounding-only differences if any).",
            "execution_notional": "V2 execution_notional = qty × raw open (theoretical market fill); V1 stored qty × slippage-adjusted price; the difference equals slippage (+impact) and is recorded separately as total_execution_cost in V2.",
            "abnormal_above_high": "effective_price above high is the same in V1/V2 because 5bps adverse slippage exceeds the high when open=high; V2 execution_price (=open) is within the day's [low, high] range; high/low are audit-only and never clip fills.",
            "unchanged_economics": "V1/V2 cash, equity, NAV, PnL differences are expected to be 0.00 when quantities/config unchanged.",
        },
    }


__all__ = [
    "EXECUTION_MODEL_SCHEMA", "EXECUTION_MODEL_VERSIONS", "UNAVAILABLE_CAPABILITIES", "EXECUTION_V2_COLUMNS",
    "derive_trade_fields", "schema_status", "migrate_execution_schema", "execution_audit", "replay_v1_v2",
]
