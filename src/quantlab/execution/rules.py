"""A-share trading rules: board/limit bands and theoretical price limits.

The theoretical limit model is deliberately separated from recorded limit-pool
data:

* **recorded**: use ``limit_status`` pool membership only on dates with stored
  rows (dates without rows are UNKNOWN, never treated as clean).
* **theoretical**: compute the limit price from the previous close / ex-rights
  reference price, board band and detected ST status; trade dates whose status
  is unknown use the board band (documented approximation). Opening at the
  theoretical limit price is treated conservatively as unfillable for that side
  (buy at limit-up, sell at limit-down). IPO-like names with fewer than 10
  trading days since listing are exempt from the theoretical model.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from quantlab.symbols import stock_exchange


def board_of(symbol: str, board: str | None = None) -> str:
    b = str(board or "").strip().lower()
    if b:
        if b in ("star", "kcb", "科创板", "sh_star"):
            return "star"
        if b in ("chinext", "cyb", "创业板", "sz_chinext"):
            return "chinext"
        if b in ("bse", "bj", "北交所", "bse_main"):
            return "bse"
        if b in ("main", "主板", "sz_main", "sh_main"):
            return "main"
    s = str(symbol)
    if s.startswith(("688", "689")):
        return "star"
    if s.startswith(("300", "301")):
        return "chinext"
    ex = stock_exchange(s)
    if ex == "BJ":
        return "bse"
    return "main"


def price_limit_pct(date: dt.date, board: str, *, is_st: bool = False) -> float:
    """Daily price-limit percentage under simplified statutory rules."""
    if board == "bse":
        return 0.30
    if board == "star":
        return 0.20
    if board == "chinext":
        return 0.20 if date >= dt.date(2020, 8, 24) else 0.10
    # main board
    return 0.05 if is_st else 0.10


def theoretical_limit_prices(
    reference_price: float, pct: float
) -> tuple[float, float]:
    """Return (limit_down, limit_up) rounded to 0.01 CNY."""
    if reference_price <= 0:
        return 0.0, 0.0
    up = round(reference_price * (1.0 + pct) + 1e-9, 2)
    down = round(reference_price * (1.0 - pct) + 1e-9, 2)
    return max(0.01, down), up


def ex_rights_reference_price(
    prev_close: float,
    *,
    cash_dividend_per_share: float = 0.0,
    bonus_shares_per_share: float = 0.0,
    transfer_shares_per_share: float = 0.0,
) -> float:
    """Theoretical ex-rights/ex-dividend reference price on an ex-date."""
    if prev_close <= 0:
        return prev_close
    denom = 1.0 + bonus_shares_per_share + transfer_shares_per_share
    if denom <= 0:
        return prev_close
    return max(0.01, (prev_close - cash_dividend_per_share) / denom)


def theoretical_limit_reason(
    *,
    date: dt.date,
    symbol: str,
    board: str | None,
    is_st_known_true: bool,
    listing_days: int,
    reference_price: float,
    open_price: float,
    side: str,
) -> str | None:
    """Return 'limit_up' / 'limit_down' / None for a conservative open fill."""
    if listing_days < 10 or reference_price <= 0 or open_price <= 0:
        return None
    b = board_of(symbol, board)
    pct = price_limit_pct(date, b, is_st=is_st_known_true)
    down, up = theoretical_limit_prices(reference_price, pct)
    if side == "BUY" and open_price >= up - 1e-6:
        return "limit_up"
    if side == "SELL" and open_price <= down + 1e-6:
        return "limit_down"
    return None


@dataclass(frozen=True)
class LotRule:
    """Board-specific order quantity rule (A-share lot / minimum-increment rules).

    * main board / ChiNext: buy in multiples of 100 shares; sell in multiples of
      100 shares except that an odd-lot remainder may be sold in one order when
      closing the whole position.  (``sell_odd_lot_closing_only=True``.)
    * STAR market (科创板): single order >= 200 shares, then increments of 1
      share (buy and sell).
    * Beijing Stock Exchange: single order >= 100 shares, then increments of 1
      share (``sell_odd_lot_closing_only=False`` because sells may be any size
      after the minimum-increment rule; odd lots < 100 are sold in one order).
    """

    min_qty: int
    step: int
    sell_step: int
    sell_odd_lot_closing_only: bool = True

    def align_buy(self, desired: int) -> int:
        if desired < self.min_qty:
            return 0
        return self.min_qty + ((desired - self.min_qty) // self.step) * self.step

    def align_sell_reduce(self, desired: int) -> int:
        if desired <= 0:
            return 0
        if self.sell_odd_lot_closing_only:
            return (desired // self.sell_step) * self.sell_step
        if desired < self.min_qty:
            return desired  # remainder below minimum is closed out
        return self.min_qty + ((desired - self.min_qty) // self.sell_step) * self.sell_step


def lot_rule_for(board: str, *, default_lot: int = 100) -> LotRule:
    """Return the board lot rule; ``default_lot`` applies to main/ChiNext."""
    b = str(board or "").strip().lower()
    if b in ("star", "kcb", "科创板"):
        return LotRule(min_qty=200, step=1, sell_step=1, sell_odd_lot_closing_only=False)
    if b in ("bse", "bj", "北交所"):
        return LotRule(min_qty=100, step=1, sell_step=1, sell_odd_lot_closing_only=False)
    lot = max(1, int(default_lot))
    return LotRule(min_qty=lot, step=lot, sell_step=lot, sell_odd_lot_closing_only=True)
