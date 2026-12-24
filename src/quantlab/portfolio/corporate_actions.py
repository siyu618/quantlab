"""Reconcile corporate-action records for return-preserving accounting.

Three sources describe A-share corporate actions:

* ``adj_factors`` (Sina 后复权 factor): multiplicative total-return adjustment.
  When it changes on an effective date, the raw price drop is explained by the
  factor ratio ``R = factor_t / factor_{t-1}`` (the factor is the authoritative
  total-return adjustment for symbols that have a varying factor table).
* ``stock_dividends`` (AKShare dividend history): announced cash / bonus /
  transfer per share with ex-date, record-date and (rarely) pay-date. Coverage
  is incomplete and occasionally inconsistent with the actual ex-date price
  adjustment:
  - pure 转增/送转 events without a cash dividend can be missing entirely;
  - restructuring share issuances (破产重整转增) appear as large share ratios
    even though existing holders' prices are not ex-rights adjusted.
* Raw bars: used only to sanity-check the announcement against the observed
  previous close (``prev * (1 + bonus + transfer) / (prev - cash)``).

Resolution rules (deterministic, auditable, all counts reported):

1. Symbols **without a varying factor table** (e.g. one symbol with no table):
   trust ``stock_dividends`` rows as-is.
2. Symbols **with a varying factor table**:
   - a factor change ``R > 1`` with a matching dividend row whose implied ratio
     agrees with ``R`` within 1% -> use the row's cash/bonus/transfer split;
   - a factor change ``R > 1`` with a matching row that disagrees (or no prior
     close) -> replace with a value-preserving derived event
     ``transfer = R - 1`` (cash = 0), keeping record/pay dates from the row if
     present; counted as ``reconciled_from_factor``;
   - a factor change ``R > 1`` with no matching row -> derived event
     ``transfer = R - 1``; counted as ``derived_from_factor``;
   - a dividend row with share bonus/transfer > 0 but **no** factor change on
     that date -> ignored (non-adjusting issuance / wrong ex-date row); counted
     as ``ignored_non_adjusting_share_rows``;
   - a cash-only row with no factor change -> applied as cash (small dividend);
     counted as ``cash_only_without_factor_change``;
   - factor changes ``R <= 1`` are not converted (non-monotonic factor caveat);
     counted as ``non_monotonic_factor_changes``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl

FACTOR_TOLERANCE = 0.01


def _factor_change_map(
    adj_factors: pl.DataFrame | None, symbols: list[str]
) -> tuple[dict[str, dict[dt.date, float]], set[str]]:
    """Return {symbol: {effective_date: ratio}} and set of symbols with factor variation."""
    changes: dict[str, dict[dt.date, float]] = {}
    varying: set[str] = set()
    if adj_factors is None or adj_factors.height == 0:
        return changes, varying
    if not {"symbol", "effective_date", "hfq_factor"} <= set(adj_factors.columns):
        return changes, varying
    sym_set = set(symbols)
    frame = (
        adj_factors.select(
            pl.col("symbol").cast(pl.String),
            pl.col("effective_date").cast(pl.Date),
            pl.col("hfq_factor").cast(pl.Float64),
        )
        .drop_nulls()
        .filter(pl.col("symbol").is_in(list(sym_set)) & (pl.col("hfq_factor") > 0))
        .unique(subset=["symbol", "effective_date"], keep="last")
        .sort("symbol", "effective_date")
    )
    for row in frame.to_dicts():
        sym = row["symbol"]
        f = float(row["hfq_factor"])
        if abs(f - 1.0) > 1e-6:
            varying.add(sym)
        prev = changes.setdefault(sym, {})
        prev[row["effective_date"]] = f
    # Convert level maps to ratios against the previous effective factor.
    ratios: dict[str, dict[dt.date, float]] = {}
    for sym, levels in changes.items():
        dates = sorted(levels)
        prev_f = None
        sym_ratios: dict[dt.date, float] = {}
        for d in dates:
            f = levels[d]
            if prev_f is not None and prev_f > 0:
                r = f / prev_f
                if abs(r - 1.0) > 1e-6:
                    sym_ratios[d] = r
            prev_f = f
        if sym_ratios:
            ratios[sym] = sym_ratios
    return ratios, varying


def _prev_closes(
    bars: pl.DataFrame, events: pl.DataFrame
) -> dict[tuple[str, dt.date], float]:
    """Last valid raw close strictly before each (symbol, ex_date)."""
    if bars is None or bars.height == 0 or events.height == 0:
        return {}
    left = (
        bars.select(
            pl.col("symbol").cast(pl.String),
            pl.col("date").cast(pl.Date),
            pl.col("close").cast(pl.Float64).alias("prev_close"),
        )
        .drop_nulls()
        .filter(pl.col("prev_close") > 0)
        .sort("symbol", "date")
    )
    right = events.select(
        pl.col("symbol").cast(pl.String), pl.col("ex_date").cast(pl.Date)
    ).unique().sort("symbol", "ex_date")
    joined = right.join_asof(
        left,
        left_on="ex_date",
        right_on="date",
        by="symbol",
        strategy="backward",
        allow_exact_matches=False,
        check_sortedness=False,
    )
    return {
        (r["symbol"], r["ex_date"]): float(r["prev_close"])
        for r in joined.to_dicts()
        if r.get("prev_close") is not None
    }


def resolve_corporate_actions(
    *,
    symbols: list[str],
    stock_dividends: pl.DataFrame | None,
    adj_factors: pl.DataFrame | None,
    bars: pl.DataFrame,
    start_date: dt.date,
    end_date: dt.date,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return consolidated, return-preserving events inside [start_date, end_date]."""
    stats = {
        "rows_from_dividend_table": 0,
        "derived_from_factor": 0,
        "reconciled_from_factor": 0,
        "ignored_non_adjusting_share_rows": 0,
        "cash_only_without_factor_change": 0,
        "non_monotonic_factor_changes": 0,
        "symbols_without_factor_table_trusted": 0,
    }
    sym_set = set(symbols)
    ratios, varying = _factor_change_map(adj_factors, symbols)

    raw_rows: list[dict[str, Any]] = []
    if (
        stock_dividends is not None
        and stock_dividends.height
        and {"symbol", "ex_date"} <= set(stock_dividends.columns)
    ):
        dv = stock_dividends
        for name in (
            "cash_dividend_per_share",
            "bonus_shares_per_share",
            "transfer_shares_per_share",
        ):
            if name not in dv.columns:
                dv = dv.with_columns(pl.lit(0.0, dtype=pl.Float64).alias(name))
        for name in ("record_date", "pay_date"):
            if name not in dv.columns:
                dv = dv.with_columns(pl.lit(None, dtype=pl.Date).alias(name))
        dv = (
            dv.select(
                pl.col("symbol").cast(pl.String),
                pl.col("ex_date").cast(pl.Date),
                pl.col("cash_dividend_per_share").cast(pl.Float64).fill_null(0.0),
                pl.col("bonus_shares_per_share").cast(pl.Float64).fill_null(0.0),
                pl.col("transfer_shares_per_share").cast(pl.Float64).fill_null(0.0),
                pl.col("record_date").cast(pl.Date),
                pl.col("pay_date").cast(pl.Date),
            )
            .drop_nulls(["symbol", "ex_date"])
            .filter(
                pl.col("symbol").is_in(list(sym_set))
                & (pl.col("ex_date") >= pl.lit(start_date, dtype=pl.Date))
                & (pl.col("ex_date") <= pl.lit(end_date, dtype=pl.Date))
            )
            .sort("symbol", "ex_date")
        )
        raw_rows = dv.to_dicts()

    rows_by_key: dict[tuple[str, dt.date], dict[str, Any]] = {}
    for r in raw_rows:
        key = (r["symbol"], r["ex_date"])
        if key not in rows_by_key:
            rows_by_key[key] = {
                "symbol": r["symbol"],
                "ex_date": r["ex_date"],
                "cash": 0.0,
                "bonus": 0.0,
                "transfer": 0.0,
                "record_date": r.get("record_date"),
                "pay_date": r.get("pay_date"),
            }
        agg = rows_by_key[key]
        agg["cash"] += float(r.get("cash_dividend_per_share") or 0.0)
        agg["bonus"] += float(r.get("bonus_shares_per_share") or 0.0)
        agg["transfer"] += float(r.get("transfer_shares_per_share") or 0.0)
        if agg["record_date"] is None and r.get("record_date") is not None:
            agg["record_date"] = r["record_date"]
        if agg["pay_date"] is None and r.get("pay_date") is not None:
            agg["pay_date"] = r["pay_date"]

    # Pairs needing a prior close for the reconciliation check.
    check_pairs = [
        {"symbol": k[0], "ex_date": k[1]}
        for k in rows_by_key
        if k[0] in varying and k[1] in ratios.get(k[0], {})
    ]
    check_df = (
        pl.DataFrame(
            check_pairs,
            schema={"symbol": pl.String, "ex_date": pl.Date},
        )
        if check_pairs
        else pl.DataFrame(schema={"symbol": pl.String, "ex_date": pl.Date})
    )
    prev_close_map = _prev_closes(bars, check_df)

    resolved: list[dict[str, Any]] = []
    all_keys = set(rows_by_key)
    for sym in varying:
        for d in ratios.get(sym, {}):
            if start_date <= d <= end_date:
                all_keys.add((sym, d))

    for key in sorted(all_keys):
        sym, ex_date = key
        row = rows_by_key.get(key)
        if sym not in varying:
            if row is None:
                continue
            if row["cash"] > 0 or row["bonus"] > 0 or row["transfer"] > 0:
                resolved.append(
                    {
                        **row,
                        "source": "stock_dividends",
                        "derived": False,
                        "reconciled": False,
                    }
                )
                stats["rows_from_dividend_table"] += 1
                stats["symbols_without_factor_table_trusted"] += 1
            continue

        ratio = ratios.get(sym, {}).get(ex_date)
        if ratio is not None:
            if ratio <= 1.0 + 1e-6:
                stats["non_monotonic_factor_changes"] += 1
                if row is not None and (row["cash"] > 0 or row["bonus"] > 0 or row["transfer"] > 0):
                    resolved.append(
                        {
                            **row,
                            "source": "stock_dividends",
                            "derived": False,
                            "reconciled": False,
                        }
                    )
                    stats["rows_from_dividend_table"] += 1
                continue
            if row is not None and row["cash"] == 0 and row["bonus"] == 0 and row["transfer"] == 0:
                row = None  # zero-value row: fall through to derived event
            if row is not None:
                prev_close = prev_close_map.get(key)
                agrees = False
                if prev_close is not None and prev_close > 0 and prev_close > row["cash"]:
                    implied = (
                        prev_close * (1.0 + row["bonus"] + row["transfer"])
                        / (prev_close - row["cash"])
                    )
                    agrees = abs(implied / ratio - 1.0) <= FACTOR_TOLERANCE
                if agrees:
                    resolved.append(
                        {
                            **row,
                            "source": "stock_dividends",
                            "derived": False,
                            "reconciled": False,
                        }
                    )
                    stats["rows_from_dividend_table"] += 1
                else:
                    resolved.append(
                        {
                            "symbol": sym,
                            "ex_date": ex_date,
                            "cash": 0.0,
                            "bonus": 0.0,
                            "transfer": round(ratio - 1.0, 10),
                            "record_date": row.get("record_date"),
                            "pay_date": row.get("pay_date"),
                            "source": "adj_factors_ratio",
                            "derived": True,
                            "reconciled": True,
                        }
                    )
                    stats["reconciled_from_factor"] += 1
            else:
                resolved.append(
                    {
                        "symbol": sym,
                        "ex_date": ex_date,
                        "cash": 0.0,
                        "bonus": 0.0,
                        "transfer": round(ratio - 1.0, 10),
                        "record_date": None,
                        "pay_date": None,
                        "source": "adj_factors_ratio",
                        "derived": True,
                        "reconciled": False,
                    }
                )
                stats["derived_from_factor"] += 1
        else:
            # Dividend row on a date without any adj-factor change.
            if row is None:
                continue
            has_share = row["bonus"] > 0 or row["transfer"] > 0
            if has_share:
                stats["ignored_non_adjusting_share_rows"] += 1
                continue
            if row["cash"] > 0:
                resolved.append(
                    {
                        **row,
                        "source": "stock_dividends",
                        "derived": False,
                        "reconciled": False,
                    }
                )
                stats["rows_from_dividend_table"] += 1
                stats["cash_only_without_factor_change"] += 1

    resolved.sort(key=lambda e: (e["ex_date"], e["symbol"]))
    return resolved, stats
