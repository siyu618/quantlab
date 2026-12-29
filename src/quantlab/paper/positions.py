"""Position manager helpers: T+1 sellable quantity, valuation/tradability split, marks."""

from __future__ import annotations

import sqlite3
from typing import Any

from quantlab.paper.util import PRICE_Q, D, dec_str, fnum, iso_ts


def ensure_position(con: sqlite3.Connection, account_id: str, symbol: str, now: str | None = None) -> dict[str, Any]:
    row = con.execute(
        "SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)
    ).fetchone()
    if row is not None:
        return dict(row)
    ts = now or iso_ts()
    con.execute(
        """INSERT INTO positions (account_id, symbol, total_quantity, available_quantity,
           frozen_quantity, today_buy_quantity, updated_at) VALUES (?,?,0,0,0,0,?)""",
        (account_id, symbol, ts),
    )
    return dict(con.execute("SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)).fetchone())


def load_positions(con: sqlite3.Connection, account_id: str, *, nonzero_only: bool = True) -> list[dict[str, Any]]:
    sql = "SELECT * FROM positions WHERE account_id=?"
    if nonzero_only:
        sql += " AND total_quantity > 0"
    sql += " ORDER BY symbol"
    return [dict(r) for r in con.execute(sql, (account_id,)).fetchall()]


def recompute_available(total_qty: int, frozen_qty: int, today_buy_qty: int) -> int:
    """Available-to-sell = total - frozen - today's T+1 locked buys (never negative)."""
    return max(0, int(total_qty) - int(frozen_qty) - int(today_buy_qty))


def update_position(
    con: sqlite3.Connection,
    account_id: str,
    symbol: str,
    *,
    total_qty: int | None = None,
    today_buy_qty: int | None = None,
    frozen_qty: int | None = None,
    average_cost: Any = None,
    cost_basis: Any = None,
    realized_pnl: Any = None,
    last_trade_date: str | None = None,
    entry_date: str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    pos = ensure_position(con, account_id, symbol, now)
    total = int(pos["total_quantity"] if total_qty is None else total_qty)
    today_buy = int(pos["today_buy_quantity"] if today_buy_qty is None else today_buy_qty)
    frozen = int(pos["frozen_quantity"] if frozen_qty is None else frozen_qty)
    avail = recompute_available(total, frozen, today_buy)
    basis = pos["cost_basis"] if cost_basis is None else dec_str(cost_basis)
    avg = pos["average_cost"] if average_cost is None else dec_str(average_cost, PRICE_Q)
    rz = pos["realized_pnl"] if realized_pnl is None else dec_str(realized_pnl)
    ent = pos["entry_date"] if entry_date is None else entry_date
    ltd = pos["last_trade_date"] if last_trade_date is None else last_trade_date
    ts = now or iso_ts()
    if total <= 0:
        # keep a zero row only if needed for realized history; delete when flat and no realized
        con.execute("DELETE FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol))
        return {"symbol": symbol, "total_quantity": 0, "available_quantity": 0, "frozen_quantity": 0, "today_buy_quantity": 0}
    con.execute(
        """UPDATE positions SET total_quantity=?, available_quantity=?, frozen_quantity=?,
           today_buy_quantity=?, average_cost=?, cost_basis=?, realized_pnl=?, last_trade_date=?, entry_date=?,
           updated_at=? WHERE account_id=? AND symbol=?""",
        (total, avail, frozen, today_buy, avg, basis, rz, ltd, ent, ts, account_id, symbol),
    )
    return dict(con.execute("SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)).fetchone())


def apply_split_like_bonus(
    con: sqlite3.Connection, account_id: str, symbol: str, add_shares: int, now: str | None = None
) -> dict[str, Any]:
    """Bonus/transfer shares keep total cost basis unchanged; add to sellable quantity."""
    if add_shares <= 0:
        return {}
    pos = ensure_position(con, account_id, symbol, now)
    total = int(pos["total_quantity"]) + int(add_shares)
    avail = int(pos["available_quantity"]) + int(add_shares)
    con.execute(
        "UPDATE positions SET total_quantity=?, available_quantity=?, updated_at=? WHERE account_id=? AND symbol=?",
        (total, avail, now or iso_ts(), account_id, symbol),
    )
    return dict(con.execute("SELECT * FROM positions WHERE account_id=? AND symbol=?", (account_id, symbol)).fetchone())


def mark_positions(
    con: sqlite3.Connection,
    account_id: str,
    trading_date: str,
    market: dict[str, dict[str, Any]],
    *,
    trading_days_since: Any = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Mark all open positions to market.

    ``market[symbol]`` carries ``price`` (last valid close), ``valuation_status``
    (LIVE_PRICE | STALE_PRICE | DELISTED | MISSING_PRICE), ``stale_days``,
    ``suspension_status``, ``delisting_status``, ``price_as_of``.  A position is
    never dropped when a price is missing; it keeps the last valid close flagged
    STALE_PRICE with its age.
    """
    ts = now or iso_ts()
    positions = load_positions(con, account_id)
    market_value_total = D(0)
    unrealized_total = D(0)
    stale_count = 0
    for pos in positions:
        sym = pos["symbol"]
        info = market.get(sym)
        last_valid = D(pos["last_valid_price"] or pos["last_price"] or 0)
        if info is not None and info.get("price") is not None and fnum(info["price"]) > 0:
            mark = D(info["price"])
            vstatus = info.get("valuation_status", "LIVE_PRICE")
            stale_days = int(info.get("stale_days") or 0)
            price_as_of = info.get("price_as_of") or trading_date
            last_valid = mark if vstatus == "LIVE_PRICE" else last_valid
            if vstatus in ("STALE_PRICE", "MISSING_PRICE"):
                stale_count += 1
            suspension = info.get("suspension_status", pos["suspension_status"] or "TRADING")
            delisting = info.get("delisting_status", pos["delisting_status"] or "LISTED")
        else:
            mark = last_valid
            vstatus = "STALE_PRICE" if mark > 0 else "MISSING_PRICE"
            stale_days = int(pos["stale_days"] or 0) + 1
            price_as_of = pos["price_as_of"]
            suspension = info.get("suspension_status", "SUSPENDED") if info else "UNKNOWN"
            delisting = info.get("delisting_status", pos["delisting_status"]) if info else (pos["delisting_status"] or "UNKNOWN")
            stale_count += 1
        qty = int(pos["total_quantity"])
        mv = mark * qty
        basis = D(pos["cost_basis"])
        unreal = mv - basis
        holding_days = int(pos["holding_days"])
        if trading_days_since is not None and pos["entry_date"]:
            holding_days = int(trading_days_since(pos["entry_date"], trading_date))
        con.execute(
            """UPDATE positions SET last_price=?, market_value=?, unrealized_pnl=?, valuation_status=?,
               stale_days=?, price_as_of=?, last_valid_price=?, suspension_status=?, delisting_status=?,
               holding_days=?, updated_at=? WHERE account_id=? AND symbol=?""",
            (
                dec_str(mark, PRICE_Q), dec_str(mv), dec_str(unreal), vstatus,
                stale_days, price_as_of, dec_str(last_valid, PRICE_Q), suspension, delisting,
                holding_days, ts, account_id, sym,
            ),
        )
        market_value_total += mv
        unrealized_total += unreal
    # actual weights are stamped by caller once total equity is known
    return {
        "market_value": market_value_total,
        "unrealized_pnl": unrealized_total,
        "n_positions": len(positions),
        "stale_valuation_count": stale_count,
    }
