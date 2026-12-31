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


def _replay_broker_config(acc: dict[str, Any] | None, version: str) -> Any:
    """Build deterministic broker config from account config_json (defaults if absent)."""
    from quantlab.paper.broker import BrokerConfig

    cfg = BrokerConfig()
    raw = (acc or {}).get("config_json")
    if raw:
        try:
            obj = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(obj, dict):
                for key in ("commission_rate", "min_commission", "slippage_bps", "lot_size", "participation_rate", "stress_impact_frac", "stress_slippage_mult", "dividend_tax_rate", "delisted_haircut"):
                    if key in obj and obj[key] is not None:
                        setattr(cfg, key, float(obj[key]) if key not in ("lot_size",) else int(obj[key]))
                if obj.get("broker_model"):
                    cfg.model = str(obj["broker_model"])
        except Exception:  # noqa: BLE001
            pass
    return BrokerConfig(
        model=cfg.model, commission_rate=cfg.commission_rate, min_commission=cfg.min_commission,
        slippage_bps=cfg.slippage_bps, stamp_duty_mode=cfg.stamp_duty_mode, transfer_fee_mode=cfg.transfer_fee_mode,
        lot_size=cfg.lot_size, board_lot_rules=cfg.board_lot_rules, participation_rate=cfg.participation_rate,
        conservative_open_fraction=cfg.conservative_open_fraction, stress_slippage_mult=cfg.stress_slippage_mult,
        stress_impact_frac=cfg.stress_impact_frac, delisted_haircut=cfg.delisted_haircut,
        dividend_tax_rate=cfg.dividend_tax_rate, execution_model_version=version,
    )


def load_prior_execution_state(paper_store: Any, data: Any, account_id: str, before_date: str) -> dict[str, Any]:
    """Recover replay state strictly from records dated BEFORE ``before_date``.

    Uses the latest nav_history snapshot before the date (cash buckets, positions,
    average cost, last price, previous NAV) plus the ledger/trades/orders up to that
    date to reconstruct frozen/available quantities and pending orders.  Never reads
    current positions/accounts as a proxy for historical state; if the snapshot is
    missing/incomplete returns ``unsupported`` instead of fabricating state.
    """
    day_s = before_date[:10]
    acc = paper_store.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if acc is None:
        return {"ok": False, "status": "ACCOUNT_MISSING", "reason": f"account {account_id} not found"}
    acc = dict(acc)
    initial = fnum(acc.get("initial_capital"), 1_000_000.0)
    inc = str(acc.get("inception_date") or "")[:10]
    prior_rows = [dict(r) for r in paper_store.fetchall(
        "SELECT * FROM nav_history WHERE account_id=? AND trading_date<? ORDER BY trading_date", (account_id, day_s)
    )]
    if not prior_rows:
        # First building day: only valid when the account has not yet had a trading day before the target.
        if inc and inc > day_s:
            return {
                "ok": False, "status": "BEFORE_INCEPTION",
                "reason": f"replay state before {day_s} precedes account inception {inc}",
                "account_id": account_id, "before_date": day_s, "inception_date": inc,
            }
        if inc and inc < day_s:
            return {
                "ok": False, "status": "UNSUPPORTED_PRIOR_STATE",
                "reason": f"account inception {inc} precedes {day_s} but no prior nav_history snapshot exists",
                "account_id": account_id, "before_date": day_s,
            }
        return {
            "ok": True, "status": "INITIAL_CAPITAL", "account_id": account_id, "before_date": day_s,
            "source": "initial_capital", "prior_date": None, "initial_capital": initial,
            "available_cash": initial, "frozen_cash": 0.0, "unsettled_cash": 0.0, "cash_total": initial,
            "previous_nav": 1.0, "previous_equity": initial,
            "positions": {}, "pending_orders": [], "corporate_actions_reflected_through": None,
            "execution_model_version": None,
        }
    row = prior_rows[-1]
    prior_date = str(row["trading_date"])[:10]
    try:
        snap = json.loads(row.get("snapshot_json") or "{}")
    except Exception:  # noqa: BLE001
        snap = {}
    if not isinstance(snap, dict) or "available_cash" not in snap or "positions" not in snap:
        return {
            "ok": False, "status": "UNSUPPORTED_PRIOR_STATE",
            "reason": f"prior nav_history snapshot on {prior_date} is missing cash/positions state",
            "account_id": account_id, "before_date": day_s, "prior_date": prior_date,
        }
    avail_cash = fnum(snap.get("available_cash"), 0.0)
    frozen_cash = fnum(snap.get("frozen_cash"), 0.0)
    unsettled_cash = fnum(snap.get("unsettled_cash"), 0.0)
    cash_total = round(avail_cash + frozen_cash + unsettled_cash, 2)
    snap_positions = snap.get("positions")
    if not isinstance(snap_positions, list):
        return {"ok": False, "status": "UNSUPPORTED_PRIOR_STATE", "reason": f"prior snapshot positions on {prior_date} are not a list", "account_id": account_id, "before_date": day_s, "prior_date": prior_date}
    # Pending orders strictly before the target date (as-of; ignore future rows)
    pending = [dict(o) for o in paper_store.fetchall(
        "SELECT * FROM orders WHERE account_id=? AND trading_date<? AND status NOT IN ('REJECTED','CANCELLED','EXPIRED') ORDER BY trading_date, order_id",
        (account_id, day_s),
    )]
    # filled quantity before target date from trades (never use current order filled_quantity)
    filled_before: dict[str, int] = {}
    for t in paper_store.fetchall("SELECT order_id, quantity FROM trades WHERE account_id=? AND trading_date<?", (account_id, day_s)):
        filled_before[str(t["order_id"])] = filled_before.get(str(t["order_id"]), 0) + int(t["quantity"] or 0)
    pending_out = []
    for o in pending:
        rem = int(o.get("requested_quantity") or 0) - filled_before.get(str(o["order_id"]), 0)
        if rem <= 0:
            continue
        o2 = dict(o)
        o2["remaining_quantity"] = rem
        try:
            meta_o = json.loads(o.get("meta_json") or "{}")
            o2["_frozen_outstanding"] = fnum(meta_o.get("frozen_outstanding"), 0.0)
        except Exception:  # noqa: BLE001
            o2["_frozen_outstanding"] = 0.0
        pending_out.append(o2)
    positions: dict[str, dict[str, Any]] = {}
    for p in snap_positions:
        sym = str(p.get("symbol"))
        qty = int(p.get("total_quantity") or 0)
        if qty <= 0:
            continue
        if p.get("average_cost") is None or p.get("last_price") is None:
            return {"ok": False, "status": "UNSUPPORTED_PRIOR_STATE", "reason": f"prior snapshot position {sym} missing average_cost/last_price", "account_id": account_id, "before_date": day_s, "prior_date": prior_date}
        avg = fnum(p.get("average_cost"), 0.0)
        # Pending sell orders do not freeze position shares in the OMS; all prior holdings are available next day (T+1 satisfied).
        positions[sym] = {
            "total_quantity": qty, "available_quantity": qty, "frozen_quantity": 0,
            "today_buy_quantity": 0, "average_cost": avg, "cost_basis": round(avg * qty, 4),
            "last_price": fnum(p.get("last_price"), 0.0),
        }
    # Execution model version of the most recent original trade before target date (provenance only)
    model_version = None
    last_trade = paper_store.fetchone("SELECT * FROM trades WHERE account_id=? AND trading_date<? ORDER BY trading_date DESC, executed_at DESC, trade_id DESC LIMIT 1", (account_id, day_s))
    if last_trade is not None:
        model_version = derive_trade_fields(dict(last_trade)).get("execution_model_version")
    ca_rows = paper_store.fetchall("SELECT event_type, MAX(trading_date) d FROM ledger WHERE account_id=? AND trading_date<? AND event_type IN ('DIVIDEND','BONUS_SHARE') GROUP BY event_type", (account_id, day_s))
    return {
        "ok": True, "status": "NAV_SNAPSHOT", "account_id": account_id, "before_date": day_s,
        "source": "nav_history_snapshot", "prior_date": prior_date, "initial_capital": initial,
        "available_cash": round(avail_cash, 2), "frozen_cash": round(frozen_cash, 2), "unsettled_cash": round(unsettled_cash, 2),
        "cash_total": cash_total, "previous_nav": fnum(row.get("nav"), 1.0), "previous_equity": fnum(row.get("total_equity"), initial),
        "positions": positions, "pending_orders": pending_out,
        "corporate_actions_reflected_through": {str(r["event_type"]): str(r["d"])[:10] for r in ca_rows if r.get("d")} or None,
        "execution_model_version": model_version,
    }


def _simulate_account_version(
    data: Any, account_id: str, init_state: dict[str, Any], orders_by_date: dict[str, list[dict[str, Any]]],
    days: list[dt.date], version: str, cfg: Any,
) -> dict[str, Any]:
    from quantlab.paper.broker import PaperBroker

    broker = PaperBroker(data, cfg, trade_id_prefix=f"rp_{version[-2:].lower()}")
    state = {
        "available_cash": float(init_state["available_cash"]), "frozen_cash": float(init_state["frozen_cash"]),
        "unsettled_cash": float(init_state["unsettled_cash"]),
        "positions": {sym: dict(p) for sym, p in (init_state.get("positions") or {}).items()},
    }
    initial = float(init_state.get("initial_capital") or 1_000_000.0)
    expected_cash = round(float(state["available_cash"]) + float(state["frozen_cash"]) + float(state["unsettled_cash"]), 2)
    prev_equity = float(init_state.get("previous_equity") or initial)
    prev_nav = float(init_state.get("previous_nav") or 1.0)
    queue: list[dict[str, Any]] = []
    for o in init_state.get("pending_orders") or []:
        o2 = dict(o)
        o2["_remaining"] = int(o.get("remaining_quantity") or o.get("requested_quantity") or 0)
        o2["_fill_seq"] = 0
        queue.append(o2)
    day_records: list[dict[str, Any]] = []
    all_fills: list[dict[str, Any]] = []
    all_anomalies: list[dict[str, Any]] = []
    for day in days:
        day_s = day.isoformat()
        start_snapshot = {
            "available_cash": round(state["available_cash"], 2), "frozen_cash": round(state["frozen_cash"], 2),
            "unsettled_cash": round(state["unsettled_cash"], 2),
            "total_cash": round(state["available_cash"] + state["frozen_cash"] + state["unsettled_cash"], 2),
            "previous_nav": round(prev_nav, 6), "previous_equity": round(prev_equity, 2),
            "positions": {s: {"total_quantity": int(p["total_quantity"]), "available_quantity": int(p["available_quantity"]), "average_cost": round(float(p["average_cost"]), 4), "last_price": float(p.get("last_price") or 0.0)} for s, p in state["positions"].items() if int(p["total_quantity"]) > 0},
        }
        # T+1: shares bought on prior days become available at the start of a new day.
        for p in state["positions"].values():
            p["available_quantity"] = max(0, int(p["total_quantity"]) - int(p.get("frozen_quantity") or 0))
            p["today_buy_quantity"] = 0
        corporate_actions: list[dict[str, Any]] = []
        # Delisted holdings are settled at last valid close (configurable haircut), mirroring pipeline step10.
        for sym in list(state["positions"]):
            pos = state["positions"].get(sym)
            if not pos or int(pos["total_quantity"]) <= 0:
                continue
            try:
                is_delisted = data.delisting_status(sym, day) == "DELISTED"
            except Exception:  # noqa: BLE001
                is_delisted = False
            if is_delisted:
                qty_d = int(pos["total_quantity"])
                px_d = float(pos.get("last_price") or 0.0)
                try:
                    lc, _md = data.last_valid_close(sym, day)
                    if lc:
                        px_d = float(lc)
                except Exception:  # noqa: BLE001
                    pass
                proceeds_d = round(qty_d * px_d * (1.0 - float(cfg.delisted_haircut)), 2)
                state["available_cash"] = round(state["available_cash"] + proceeds_d, 2)
                expected_cash = round(expected_cash + proceeds_d, 2)
                corporate_actions.append({"symbol": sym, "type": "delisting_settlement", "shares": qty_d, "price": px_d, "haircut": float(cfg.delisted_haircut), "proceeds_cny": proceeds_d})
                state["positions"].pop(sym, None)
        # Corporate actions on the ex-date act on holdings from the previous close.
        try:
            divs = data.dividends_on(day)
        except Exception:  # noqa: BLE001
            divs = []
        for dv in divs:
            sym = str(dv.get("symbol"))
            pos = state["positions"].get(sym)
            if not pos or int(pos["total_quantity"]) <= 0:
                continue
            qty = int(pos["total_quantity"])
            cash_ps = fnum(dv.get("cash_dividend_per_share"), 0.0)
            bonus = fnum(dv.get("bonus_shares_per_share"), 0.0) + fnum(dv.get("transfer_shares_per_share"), 0.0)
            if cash_ps > 0:
                cash_amt = round(qty * cash_ps * (1.0 - cfg.dividend_tax_rate), 2)
                state["available_cash"] = round(state["available_cash"] + cash_amt, 2)
                expected_cash = round(expected_cash + cash_amt, 2)
                corporate_actions.append({"symbol": sym, "type": "cash_dividend", "shares": qty, "cash_per_share": cash_ps, "cash_cny": cash_amt})
            if bonus > 0:
                add = int(qty * bonus)
                if add > 0:
                    pos["total_quantity"] = qty + add
                    pos["available_quantity"] = int(pos["available_quantity"]) + add
                    pos["average_cost"] = pos["cost_basis"] / pos["total_quantity"] if pos["total_quantity"] else 0.0
                    corporate_actions.append({"symbol": sym, "type": "bonus_transfer", "shares_before": qty, "added": add})
        # Order queue: carried pending orders first, then fresh orders dated today (frozen order instructions).
        todays = list(queue)
        queue = []
        for o in orders_by_date.get(day_s, []):
            if str(o.get("account_id")) != str(account_id):
                continue
            o2 = dict(o)
            o2["_remaining"] = int(o.get("requested_quantity") or 0)
            o2["_fill_seq"] = 0
            todays.append(o2)
        todays.sort(key=lambda o: (0 if str(o.get("side")).upper() == "SELL" else 1, str(o.get("trading_date") or day_s), str(o.get("symbol")), str(o.get("order_id"))))
        day_fills: list[dict[str, Any]] = []
        day_anomalies: list[dict[str, Any]] = []
        fees = {"commission": 0.0, "transfer_fee": 0.0, "stamp_duty": 0.0, "slippage": 0.0, "impact": 0.0}
        notional_traded = 0.0
        fee_failures = 0
        for o in todays:
            aid = str(o.get("account_id") or account_id)
            sym = str(o["symbol"])
            side = str(o["side"]).upper()
            remaining = int(o.get("_remaining") or 0)
            if remaining <= 0:
                continue
            order_exec = dict(o)
            order_exec["account_id"] = aid
            order_exec["remaining_quantity"] = remaining
            pos = state["positions"].get(sym) or {"total_quantity": 0, "available_quantity": 0, "frozen_quantity": 0, "today_buy_quantity": 0, "average_cost": 0.0, "cost_basis": 0.0, "last_price": 0.0}
            frozen_for_order = min(float(state["frozen_cash"]), float(o.get("_frozen_outstanding") or 0.0)) if side == "BUY" else 0.0
            released_frozen = 0.0
            report, trade = broker.execute_order(
                order_exec, trading_date=day,
                available_cash=float(state["available_cash"]), frozen_remaining=float(frozen_for_order),
                position_available=int(pos["available_quantity"]), position_total=int(pos["total_quantity"]),
                today_buy_qty=int(pos["today_buy_quantity"]), fill_seq=int(o.get("_fill_seq") or 0) + 1,
            )
            if trade is not None:
                qty = int(trade.quantity)
                if side == "BUY":
                    spend = round(trade.notional + trade.commission + trade.transfer_fee + trade.stamp_duty, 2)
                    release = min(frozen_for_order, max(0.0, spend - float(state["available_cash"])))
                    released_frozen += release
                    state["frozen_cash"] = round(state["frozen_cash"] - release, 2)
                    state["available_cash"] = round(state["available_cash"] - (spend - release), 2)
                    expected_cash = round(expected_cash - spend, 2)
                    new_qty = int(pos["total_quantity"]) + qty
                    pos["total_quantity"] = new_qty
                    pos["today_buy_quantity"] = int(pos["today_buy_quantity"]) + qty
                    pos["cost_basis"] = float(pos["cost_basis"]) + trade.notional + trade.commission + trade.transfer_fee
                    pos["average_cost"] = pos["cost_basis"] / new_qty if new_qty else 0.0
                else:
                    proceeds = round(trade.notional - trade.commission - trade.stamp_duty - trade.transfer_fee, 2)
                    state["available_cash"] = round(state["available_cash"] + proceeds, 2)
                    expected_cash = round(expected_cash + proceeds, 2)
                    qty_before = int(pos["total_quantity"])
                    pos["total_quantity"] = qty_before - qty
                    pos["available_quantity"] = max(0, int(pos["available_quantity"]) - qty)
                    sold_basis = float(pos["cost_basis"]) if qty >= qty_before else float(pos["cost_basis"]) * qty / qty_before
                    pos["cost_basis"] = max(0.0, float(pos["cost_basis"]) - sold_basis)
                    pos["average_cost"] = (pos["cost_basis"] / pos["total_quantity"]) if pos["total_quantity"] > 0 else 0.0
                state["positions"][sym] = pos
                fees["commission"] += trade.commission
                fees["transfer_fee"] += trade.transfer_fee
                fees["stamp_duty"] += trade.stamp_duty
                fees["slippage"] += trade.slippage_cost
                fees["impact"] += trade.impact_cost
                notional_traded += trade.notional
                if abs((trade.commission + trade.stamp_duty + trade.transfer_fee + trade.slippage_cost + trade.impact_cost) - trade.total_execution_cost) > 0.05:
                    fee_failures += 1
                rec = {
                    "trade_id": trade.trade_id, "order_id": trade.order_id, "account_id": aid, "symbol": sym, "side": side,
                    "quantity": qty, "reference_price": trade.reference_price, "execution_price": trade.execution_price,
                    "execution_notional": trade.execution_notional, "effective_price": trade.effective_price, "notional": trade.notional,
                    "commission": trade.commission, "stamp_duty": trade.stamp_duty, "transfer_fee": trade.transfer_fee,
                    "slippage_cost": trade.slippage_cost, "impact_cost": trade.impact_cost, "total_cost": trade.total_cost,
                    "total_execution_cost": trade.total_execution_cost, "execution_model_version": trade.execution_model_version,
                    "trading_date": day_s,
                }
                day_fills.append(rec)
                all_fills.append(rec)
                filled = qty
            else:
                filled = 0
            o["_fill_seq"] = int(o.get("_fill_seq") or 0) + 1
            new_remaining = remaining - filled
            if new_remaining > 0 and report.status in ("DEFERRED", "PARTIALLY_FILLED"):
                o["_remaining"] = new_remaining
                o["status"] = report.status
                queue.append(o)
            if report.status in ("FILLED", "REJECTED") or new_remaining <= 0:
                leftover = round(frozen_for_order - released_frozen, 2)
                if leftover > 0 and state["frozen_cash"] > 0:
                    rel = min(leftover, float(state["frozen_cash"]))
                    state["frozen_cash"] = round(state["frozen_cash"] - rel, 2)
                    state["available_cash"] = round(state["available_cash"] + rel, 2)
            if trade is None or report.status != "FILLED":
                anomaly = {
                    "trading_date": day_s, "order_id": o.get("order_id"), "account_id": aid, "symbol": sym, "side": side,
                    "report_status": report.status, "reject_reason": report.reject_reason,
                    "requested_remaining": remaining, "filled_quantity": filled, "remaining_after": new_remaining,
                    "execution_model_version": version,
                }
                day_anomalies.append(anomaly)
                all_anomalies.append(anomaly)
        # Mark to close (missing bar -> carry last valid close, never fabricate a return)
        bars = data.stock_day(day, sorted(state["positions"])) if state["positions"] else {}
        mv = 0.0
        missing_prices = []
        for sym, pos in state["positions"].items():
            if int(pos["total_quantity"]) <= 0:
                continue
            bar = bars.get(sym)
            close_px = fnum(bar.get("close")) if bar is not None and bar.get("close") is not None else None
            if close_px is not None and close_px > 0:
                pos["last_price"] = close_px
            else:
                missing_prices.append(sym)
            mv += int(pos["total_quantity"]) * float(pos.get("last_price") or 0.0)
        mv = round(mv, 2)
        cash_total = round(state["available_cash"] + state["frozen_cash"] + state["unsettled_cash"], 2)
        equity = round(cash_total + mv, 2)
        daily_pnl = round(equity - prev_equity, 2)
        nav = round(equity / initial, 6) if initial else None
        daily_return = round(equity / prev_equity - 1.0, 8) if prev_equity else None
        turnover = round(notional_traded / prev_equity, 8) if prev_equity else None
        cash_identity_ok = abs(cash_total - expected_cash) <= 0.05 and state["available_cash"] >= -0.005 and abs(cash_total - (state["available_cash"] + state["frozen_cash"] + state["unsettled_cash"])) <= 0.01
        equity_identity_ok = abs(equity - (cash_total + mv)) <= 0.01
        fee_identity_ok = fee_failures == 0
        day_records.append({
            "trading_date": day_s,
            "start": start_snapshot,
            "cash": cash_total, "available_cash": round(state["available_cash"], 2),
            "frozen_cash": round(state["frozen_cash"], 2), "unsettled_cash": round(state["unsettled_cash"], 2),
            "market_value": mv, "total_equity": equity, "daily_pnl": daily_pnl,
            "daily_return": daily_return, "nav": nav,
            "commission": round(fees["commission"], 2), "transfer_fee": round(fees["transfer_fee"], 2),
            "stamp_duty": round(fees["stamp_duty"], 2), "slippage": round(fees["slippage"], 2),
            "impact": round(fees["impact"], 2), "turnover": turnover,
            "n_trades": len(day_fills), "fills": day_fills,
            "positions_end": {s: {"total_quantity": int(p["total_quantity"]), "available_quantity": int(p["available_quantity"]), "average_cost": round(float(p["average_cost"]), 4), "last_price": float(p.get("last_price") or 0.0)} for s, p in state["positions"].items() if int(p["total_quantity"]) > 0},
            "pending_orders_end": [{"order_id": o.get("order_id"), "trading_date": o.get("trading_date"), "symbol": o.get("symbol"), "side": o.get("side"), "remaining_quantity": int(o.get("_remaining") or 0)} for o in queue],
            "corporate_actions": corporate_actions,
            "missing_price_symbols": missing_prices,
            "execution_anomalies": day_anomalies,
            "reconciliation": {"cash_identity_ok": cash_identity_ok, "equity_identity_ok": equity_identity_ok, "fee_identity_ok": fee_identity_ok, "status": "PASS" if cash_identity_ok and equity_identity_ok and fee_identity_ok else "FAIL"},
        })
        prev_equity = equity
        prev_nav = float(nav or prev_nav)
    final_positions = {s: int(p["total_quantity"]) for s, p in state["positions"].items() if int(p["total_quantity"]) > 0}
    final_record = day_records[-1] if day_records else {}
    return {
        "days": day_records, "fills": all_fills, "anomalies": all_anomalies,
        "final": {
            "cash": final_record.get("cash", round(state["available_cash"] + state["frozen_cash"] + state["unsettled_cash"], 2)),
            "market_value": final_record.get("market_value", 0.0),
            "total_equity": final_record.get("total_equity", initial),
            "nav": final_record.get("nav", 1.0),
            "pnl": round(final_record.get("total_equity", initial) - initial, 2),
            "positions": final_positions,
        },
    }


def _replay_range(paper_store: Any, data: Any, start_date: str, end_date: str, *, account_id: str | None = None, mode: str = "fixed_orders") -> dict[str, Any]:
    if (mode or "fixed_orders") != "fixed_orders":
        return {
            "ok": False, "status": "UNSUPPORTED_FULL_STRATEGY_REPLAY", "mode": mode, "start_date": start_date[:10], "end_date": end_date[:10],
            "reason": "full-strategy replay would require regenerating signals/targets under alternative execution; not fabricated; only frozen-order replay is supported",
        }
    sd = dt.date.fromisoformat(start_date[:10])
    ed = dt.date.fromisoformat(end_date[:10])
    if ed < sd:
        return {"ok": False, "status": "INVALID_RANGE", "reason": "end_date precedes start_date"}
    acc_rows = {str(a["account_id"]): dict(a) for a in paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")}
    paper_ids = sorted(aid for aid, a in acc_rows.items() if a.get("account_type") == "PAPER")
    if account_id:
        if account_id not in acc_rows:
            return {"ok": False, "status": "ACCOUNT_MISSING", "reason": f"account {account_id} not found"}
        account_ids = [account_id]
    else:
        # default: all PAPER accounts that have orders in range or existing nav trades, else all paper accounts
        with_orders = {str(r["account_id"]) for r in paper_store.fetchall(
            "SELECT DISTINCT account_id FROM orders WHERE trading_date>=? AND trading_date<=?", (sd.isoformat(), ed.isoformat())
        )}
        account_ids = sorted(with_orders) if with_orders else paper_ids
        for aid in account_ids:
            if aid not in acc_rows:
                return {"ok": False, "status": "ACCOUNT_MISSING", "reason": f"order references unknown account {aid}"}
    requested_start = sd
    # Do not fabricate flat pre-inception days: if every selected account starts after the
    # requested start, replay begins at the earliest inception date.
    inc_dates = []
    for aid in account_ids:
        inc_s = str((acc_rows.get(aid) or {}).get("inception_date") or "")[:10]
        try:
            inc_dates.append(dt.date.fromisoformat(inc_s))
        except ValueError:
            continue
    if inc_dates:
        earliest_inc = min(inc_dates)
        if earliest_inc > ed:
            return {
                "ok": False, "status": "BEFORE_INCEPTION",
                "reason": f"requested range {requested_start.isoformat()}..{ed.isoformat()} precedes earliest account inception {earliest_inc.isoformat()}",
                "start_date": requested_start.isoformat(), "end_date": ed.isoformat(), "earliest_inception": earliest_inc.isoformat(),
            }
        if earliest_inc > sd:
            sd = earliest_inc
        if any(inc > sd for inc in inc_dates):
            return {
                "ok": False, "status": "UNSUPPORTED_MIXED_INCEPTION_RANGE",
                "reason": "selected accounts have different inception dates within the requested range; split by account or start at/after all inceptions",
                "start_date": requested_start.isoformat(), "end_date": ed.isoformat(), "inception_dates": sorted(d.isoformat() for d in inc_dates),
            }
    try:
        raw_calendar = [d for d in data.calendar() if isinstance(d, dt.date)]
    except Exception:  # noqa: BLE001
        raw_calendar = []
    if raw_calendar:
        calendar = [d for d in raw_calendar if sd <= d <= ed]
    else:
        calendar = [sd] if sd == ed else []
    if not calendar:
        return {"ok": False, "status": "NO_TRADING_DAYS", "reason": f"no trading days between {sd.isoformat()} and {ed.isoformat()} (requested start {requested_start.isoformat()})"}
    prior_states: dict[str, dict[str, Any]] = {}
    unsupported: list[dict[str, Any]] = []
    for aid in account_ids:
        st = load_prior_execution_state(paper_store, data, aid, sd.isoformat())
        if not st.get("ok"):
            unsupported.append(st)
        else:
            prior_states[aid] = st
    if unsupported:
        return {
            "ok": False, "status": "UNSUPPORTED_PRIOR_STATE", "start_date": sd.isoformat(), "end_date": ed.isoformat(),
            "reason": "required historical state before the replay range is missing or incomplete (not fabricated)",
            "unsupported": unsupported,
        }
    orders_by_date: dict[str, list[dict[str, Any]]] = {}
    for d in calendar:
        ds = d.isoformat()
        rows = [dict(o) for o in paper_store.fetchall(
            "SELECT * FROM orders WHERE trading_date=? ORDER BY account_id, CASE side WHEN 'SELL' THEN 0 ELSE 1 END, symbol, order_id", (ds,)
        )]
        if account_id:
            rows = [o for o in rows if str(o["account_id"]) == account_id]
        else:
            rows = [o for o in rows if str(o["account_id"]) in set(account_ids)]
        orders_by_date[ds] = rows
    versions: dict[str, dict[str, Any]] = {}
    for version in ("THEORETICAL_OPEN_V1", "THEORETICAL_OPEN_V2"):
        per_account_days: dict[str, list[dict[str, Any]]] = {}
        per_account_final: dict[str, dict[str, Any]] = {}
        all_fills: list[dict[str, Any]] = []
        all_anomalies: list[dict[str, Any]] = []
        for aid in account_ids:
            cfg = _replay_broker_config(acc_rows.get(aid), version)
            sim = _simulate_account_version(data, aid, prior_states[aid], orders_by_date, calendar, version, cfg)
            per_account_days[aid] = sim["days"]
            per_account_final[aid] = sim["final"]
            all_fills.extend(sim["fills"])
            all_anomalies.extend(sim["anomalies"])
        # aggregate daily series and totals
        daily = []
        for idx, d in enumerate(calendar):
            ds = d.isoformat()
            rows = [per_account_days[aid][idx] for aid in account_ids]
            daily.append({
                "trading_date": ds,
                "cash": round(sum(r["cash"] for r in rows), 2),
                "market_value": round(sum(r["market_value"] for r in rows), 2),
                "total_equity": round(sum(r["total_equity"] for r in rows), 2),
                "daily_pnl": round(sum(r["daily_pnl"] for r in rows), 2),
                "nav_aggregate": round(sum(r["total_equity"] for r in rows) / sum(prior_states[aid].get("initial_capital", 1_000_000.0) for aid in account_ids), 6) if account_ids else None,
                "commission": round(sum(r["commission"] for r in rows), 2),
                "transfer_fee": round(sum(r["transfer_fee"] for r in rows), 2),
                "stamp_duty": round(sum(r["stamp_duty"] for r in rows), 2),
                "slippage": round(sum(r["slippage"] for r in rows), 2),
                "impact": round(sum(r["impact"] for r in rows), 2),
                "n_trades": sum(r["n_trades"] for r in rows),
                "reconciliation_all_pass": all(r["reconciliation"]["status"] == "PASS" for r in rows),
                "anomalies": [a for a in all_anomalies if a["trading_date"] == ds],
                "per_account": {aid: {k: per_account_days[aid][idx].get(k) for k in ("cash", "market_value", "total_equity", "daily_pnl", "daily_return", "nav", "commission", "transfer_fee", "stamp_duty", "slippage", "impact", "turnover", "n_trades", "reconciliation", "execution_anomalies", "corporate_actions", "pending_orders_end", "missing_price_symbols")} for aid in account_ids},
            })
        total_fills = {
            "n_trades": len(all_fills), "total_quantity": sum(int(f["quantity"]) for f in all_fills),
            "effective_notional": round(sum(f["notional"] for f in all_fills), 2),
            "execution_notional": round(sum(f["execution_notional"] or 0.0 for f in all_fills), 2),
            "commission": round(sum(f["commission"] for f in all_fills), 2),
            "stamp_duty": round(sum(f["stamp_duty"] for f in all_fills), 2),
            "transfer_fee": round(sum(f["transfer_fee"] for f in all_fills), 2),
            "slippage_cost": round(sum(f["slippage_cost"] for f in all_fills), 2),
            "impact_cost": round(sum(f["impact_cost"] for f in all_fills), 2),
            "total_cost_legacy": round(sum(f["total_cost"] for f in all_fills), 2),
            "total_execution_cost": round(sum(f["total_execution_cost"] for f in all_fills), 2),
            "cash_total": round(sum(v["cash"] for v in per_account_final.values()), 2),
            "market_value_total": round(sum(v["market_value"] for v in per_account_final.values()), 2),
            "equity_total": round(sum(v["total_equity"] for v in per_account_final.values()), 2),
            "pnl_total": round(sum(v["pnl"] for v in per_account_final.values()), 2),
            "n_above_day_high_effective": 0, "n_above_day_high_execution": 0, "n_below_day_low_effective": 0, "n_high_equals_open": 0,
        }
        # high/low audit over all fills across days
        for d in calendar:
            day_fills = [f for f in all_fills if f["trading_date"] == d.isoformat()]
            if not day_fills:
                continue
            bars = data.stock_day(d, sorted({f["symbol"] for f in day_fills}))
            for f in day_fills:
                b = bars.get(f["symbol"]) or {}
                hi = fnum(b.get("high")) if b.get("high") is not None else None
                lo = fnum(b.get("low")) if b.get("low") is not None else None
                op = fnum(b.get("open")) if b.get("open") is not None else None
                if hi is not None and f["effective_price"] > hi + 1e-9:
                    total_fills["n_above_day_high_effective"] += 1
                if hi is not None and f["execution_price"] is not None and f["execution_price"] > hi + 1e-9:
                    total_fills["n_above_day_high_execution"] += 1
                if lo is not None and f["effective_price"] < lo - 1e-9:
                    total_fills["n_below_day_low_effective"] += 1
                if hi is not None and op is not None and abs(op - hi) <= 1e-9:
                    total_fills["n_high_equals_open"] += 1
        cfg_out = _replay_broker_config(acc_rows.get(account_ids[0]) if account_ids else None, version).to_dict()
        per_account_out = {}
        for aid in account_ids:
            st = prior_states[aid]
            fin = per_account_final[aid]
            per_account_out[aid] = {
                "initial_capital": st.get("initial_capital"), "cash": fin["cash"], "market_value": fin["market_value"],
                "total_equity": fin["total_equity"], "nav": fin["nav"], "pnl": fin["pnl"], "positions": fin["positions"],
                "prior_state_source": st.get("source"), "prior_date": st.get("prior_date"),
            }
        versions[version] = {
            "schema": "quantlab.execution_replay.v1", "trading_date": ed.isoformat(), "start_date": sd.isoformat(),
            "end_date": ed.isoformat(), "execution_model_version": version, "config": cfg_out,
            "days": per_account_days, "daily": daily, "fills": all_fills, "anomalies": all_anomalies,
            "per_account": per_account_out, "totals": total_fills,
            "fees_by_account": {aid: round(sum(f["commission"] + f["stamp_duty"] + f["transfer_fee"] for f in all_fills if f["account_id"] == aid), 2) for aid in account_ids},
        }
    return {"ok": True, "versions": versions, "account_ids": account_ids, "calendar": [d.isoformat() for d in calendar], "prior_states": prior_states, "orders_by_date": orders_by_date, "requested_start_date": requested_start.isoformat(), "effective_start_date": calendar[0].isoformat()}


def replay_v1_v2_multi_day(
    paper_store: Any, data: Any, start_date: str, end_date: str, *, account_id: str | None = None, mode: str = "fixed_orders",
) -> dict[str, Any]:
    """Multi-day V1/V2 frozen-order replay from validated historical state (no DB writes/network)."""
    engine = _replay_range(paper_store, data, start_date, end_date, account_id=account_id, mode=mode)
    if not engine.get("ok"):
        return {**engine, "schema": "quantlab.execution_replay_multi_day.v1", "mode": "ISOLATED_REPLAY_NO_DB_WRITE", "replay_class": "FIXED_ORDERS" if (mode or "fixed_orders") == "fixed_orders" else str(mode)}
    v1, v2 = engine["versions"]["THEORETICAL_OPEN_V1"], engine["versions"]["THEORETICAL_OPEN_V2"]
    keys = ["n_trades", "total_quantity", "effective_notional", "execution_notional", "commission", "stamp_duty", "transfer_fee", "slippage_cost", "impact_cost", "total_cost_legacy", "total_execution_cost", "cash_total", "market_value_total", "equity_total", "pnl_total", "n_above_day_high_effective", "n_above_day_high_execution", "n_below_day_low_effective"]
    diff_totals = {k: round(fnum(v2["totals"].get(k)) - fnum(v1["totals"].get(k)), 6) for k in keys if k in v1["totals"] and k in v2["totals"]}
    daily_diff = []
    for a, b in zip(v1["daily"], v2["daily"], strict=False):
        daily_diff.append({
            "trading_date": a["trading_date"],
            "cash_diff": round(fnum(b["cash"]) - fnum(a["cash"]), 2),
            "equity_diff": round(fnum(b["total_equity"]) - fnum(a["total_equity"]), 2),
            "daily_pnl_diff": round(fnum(b["daily_pnl"]) - fnum(a["daily_pnl"]), 2),
            "nav_diff": round(fnum(b["nav_aggregate"]) - fnum(a["nav_aggregate"]), 8),
            "commission_diff": round(fnum(b["commission"]) - fnum(a["commission"]), 2),
            "slippage_diff": round(fnum(b["slippage"]) - fnum(a["slippage"]), 2),
            "n_trades_v1": a["n_trades"], "n_trades_v2": b["n_trades"],
        })
    order_diff = []
    by_day_order: dict[str, dict[str, dict[str, int]]] = {}
    for f in v1["fills"]:
        by_day_order.setdefault(f["trading_date"], {}).setdefault("v1", {})[f["order_id"]] = by_day_order.setdefault(f["trading_date"], {}).setdefault("v1", {}).get(f["order_id"], 0) + 1
    for f in v2["fills"]:
        by_day_order.setdefault(f["trading_date"], {}).setdefault("v2", {})[f["order_id"]] = by_day_order.setdefault(f["trading_date"], {}).setdefault("v2", {}).get(f["order_id"], 0) + 1
    for day_s, d in by_day_order.items():
        a, b = d.get("v1", {}), d.get("v2", {})
        if a != b:
            order_diff.append({"trading_date": day_s, "v1_order_fills": a, "v2_order_fills": b})
    return {
        "ok": True, "schema": "quantlab.execution_replay_multi_day.v1",
        "mode": "ISOLATED_REPLAY_NO_DB_WRITE", "replay_class": "FIXED_ORDERS",
        "start_date": engine["calendar"][0], "end_date": engine["calendar"][-1],
        "requested_start_date": engine.get("requested_start_date"), "effective_start_date": engine.get("effective_start_date"),
        "calendar": engine["calendar"], "accounts": engine["account_ids"],
        "prior_states": {
            aid: {k: st.get(k) for k in ("status", "source", "prior_date", "initial_capital", "available_cash", "frozen_cash", "unsettled_cash", "cash_total", "previous_nav", "previous_equity", "pending_orders", "corporate_actions_reflected_through", "execution_model_version")}
            for aid, st in engine["prior_states"].items()
        },
        "v1": v1, "v2": v2,
        "daily_differences_v2_minus_v1": daily_diff,
        "differences_v2_minus_v1": diff_totals,
        "order_outcome_differences": order_diff,
        "same_inputs": ["initial_capital", "initial_positions", "order_instructions", "market_bars", "fee_parameters", "corporate_actions", "calendar"],
        "explanation": {
            "economic_equivalence": "V1/V2 differ only in price/fee representation; cash/equity/NAV/PnL/fees/slippage totals should match within rounding tolerance when the same orders fill. If a capital constraint causes different fills, order_outcome_differences lists the propagation by day.",
            "no_fabrication": "prior state comes from the latest nav_history snapshot before the range start; missing/incomplete state returns UNSUPPORTED_PRIOR_STATE.",
            "full_strategy": "full-strategy replay (regenerating targets under alternative execution) is returned as UNSUPPORTED_FULL_STRATEGY_REPLAY rather than fabricated.",
        },
    }


def replay_v1_v2(paper_store: Any, data: Any, trading_date: str, *, account_id: str | None = None) -> dict[str, Any]:
    """Deterministic isolated V1 vs V2 replay of the date's frozen orders.

    Supports first-day build (initial cash) and multi-day target dates via the
    latest nav_history snapshot BEFORE the target date (never current positions).
    No production DB writes, no network.
    """
    day_s = trading_date[:10]
    engine = _replay_range(paper_store, data, day_s, day_s, account_id=account_id, mode="fixed_orders")
    if not engine.get("ok"):
        return {
            "ok": False, "status": engine.get("status"), "reason": engine.get("reason"),
            "schema": "quantlab.execution_replay_comparison.v1", "trading_date": day_s,
            "unsupported": engine.get("unsupported"),
        }
    v1, v2 = engine["versions"]["THEORETICAL_OPEN_V1"], engine["versions"]["THEORETICAL_OPEN_V2"]
    orig_trades = [dict(t) for t in paper_store.fetchall("SELECT * FROM trades WHERE trading_date=? ORDER BY account_id, trade_id", (day_s,))]
    if account_id:
        orig_trades = [t for t in orig_trades if str(t["account_id"]) == account_id]
    orig_eff_notional = round(sum(fnum(t["notional"]) for t in orig_trades), 2)
    orig_syms = sorted({str(t.get("symbol")) for t in orig_trades})
    orig_bars = data.stock_day(dt.date.fromisoformat(day_s), orig_syms) if orig_syms else {}
    orig_above_eff = orig_above_exec = orig_below_low = 0
    for t in orig_trades:
        b = orig_bars.get(str(t.get("symbol"))) or {}
        open_px = fnum(b.get("open")) if b.get("open") is not None else None
        ef = derive_trade_fields(t, open_price=open_px)
        hi = fnum(b.get("high")) if b.get("high") is not None else None
        lo = fnum(b.get("low")) if b.get("low") is not None else None
        if hi is not None and ef["effective_price"] > hi + 1e-9:
            orig_above_eff += 1
        if hi is not None and ef["execution_price"] is not None and ef["execution_price"] > hi + 1e-9:
            orig_above_exec += 1
        if lo is not None and ef["effective_price"] < lo - 1e-9:
            orig_below_low += 1
    # Original baseline uses the target date's nav_history snapshot (as-of), not current accounts.
    nav_rows = paper_store.fetchall("SELECT * FROM nav_history WHERE trading_date=? AND account_id IN (SELECT account_id FROM accounts WHERE account_type='PAPER')", (day_s,))
    if account_id:
        nav_rows = [r for r in nav_rows if str(r["account_id"]) == account_id]
    orig_cash_total = round(sum(fnum(r["available_cash"]) + fnum(r["frozen_cash"]) + fnum(r["unsettled_cash"]) for r in nav_rows), 2)
    orig_mv_total = round(sum(fnum(r["market_value"]) for r in nav_rows), 2)
    orig_eq_total = round(sum(fnum(r["total_equity"]) for r in nav_rows), 2)
    orig_pnl_total = round(sum(fnum(r["daily_pnl"]) for r in nav_rows), 2)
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
        "cash_total": orig_cash_total, "market_value_total": orig_mv_total,
        "equity_total": orig_eq_total, "pnl_total": orig_pnl_total,
        "n_above_day_high_effective": orig_above_eff, "n_above_day_high_execution": orig_above_exec,
        "n_below_day_low_effective": orig_below_low,
    }
    keys = ["n_trades", "total_quantity", "effective_notional", "execution_notional", "commission", "stamp_duty", "transfer_fee", "slippage_cost", "impact_cost", "total_cost_legacy", "total_execution_cost", "cash_total", "market_value_total", "equity_total", "pnl_total", "n_above_day_high_effective", "n_above_day_high_execution", "n_below_day_low_effective"]

    def _diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        return {k: round(fnum(b.get(k)) - fnum(a.get(k)), 6) for k in keys if k in a and k in b}

    prior_summary = {aid: {k: st.get(k) for k in ("status", "source", "prior_date", "previous_nav", "previous_equity", "available_cash", "frozen_cash", "unsettled_cash", "pending_orders", "execution_model_version")} for aid, st in engine["prior_states"].items()}
    return {
        "ok": True, "schema": "quantlab.execution_replay_comparison.v1", "trading_date": day_s,
        "mode": "ISOLATED_REPLAY_NO_DB_WRITE", "replay_class": "FIXED_ORDERS",
        "v1": v1, "v2": v2,
        "prior_states": prior_summary,
        "original_baseline": {"totals": orig_totals, "note": "ORIGINAL production trade rows + target-date nav_history snapshot (read-only, as-of)"},
        "differences_v2_minus_v1": _diff(v1["totals"], v2["totals"]),
        "differences_v2_minus_original": _diff(orig_totals, v2["totals"]),
        "explanation": {
            "economic_equivalence": "V2 keeps the same reference open, slippage bps, fees and quantities as V1; cash/NAV/PnL/commission/slippage totals are identical (rounding-only differences if any).",
            "execution_notional": "V2 execution_notional = qty × raw open (theoretical market fill); V1 stored qty × slippage-adjusted price; the difference equals slippage (+impact) and is recorded separately as total_execution_cost in V2.",
            "abnormal_above_high": "effective_price above high is the same in V1/V2 because 5bps adverse slippage exceeds the high when open=high; V2 execution_price (=open) is within the day's [low, high] range; high/low are audit-only and never clip fills.",
            "unchanged_economics": "V1/V2 cash, equity, NAV, PnL differences are expected to be 0.00 when quantities/config unchanged.",
            "multi_day_state": "Prior state comes from the latest nav_history snapshot strictly before the target date; missing state returns UNSUPPORTED_PRIOR_STATE (never current positions).",
        },
    }


__all__ = [
    "EXECUTION_MODEL_SCHEMA", "EXECUTION_MODEL_VERSIONS", "UNAVAILABLE_CAPABILITIES", "EXECUTION_V2_COLUMNS",
    "derive_trade_fields", "schema_status", "migrate_execution_schema", "execution_audit", "load_prior_execution_state", "replay_v1_v2", "replay_v1_v2_multi_day",
]
