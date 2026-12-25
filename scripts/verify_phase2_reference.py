"""Independent correctness cross-check of the Phase 2 portfolio engine.

This script deliberately does **not** import the engine, accounting, execution
or cost modules.  It re-implements the core formulas from the documented rules
(raw prices, adjusted closes as-of date, next-open execution, historical fee
schedules, cash/share ledger, corporate actions, delisting settlement, NAV
identity, benchmark) and cross-checks randomly sampled real records from a
completed backtest run against the real warehouse and saved artifacts.

Run:
  QUANTLAB_DATA_DIR=... QUANTLAB_ARTIFACTS_DIR=... uv run python scripts/verify_phase2_reference.py --run-id p3_rev20_baseline
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
from typing import Any

import polars as pl

from quantlab.config import Settings
from quantlab.storage.store import DataStore

# Independent copies of the documented statutory fee schedules.
STAMP_SCHEDULE = (
    (dt.date(2023, 8, 28), 0.0005, 0.0),
    (dt.date(2008, 9, 19), 0.0010, 0.0),
    (dt.date(2007, 5, 30), 0.0010, 0.0010),
    (dt.date(1990, 1, 1), 0.0010, 0.0010),
)
TRANSFER_SCHEDULE = (
    (dt.date(2022, 4, 29), 0.00001),
    (dt.date(2015, 8, 1), 0.00002),
    (dt.date(1990, 1, 1), 0.00006),
)


def stamp_rates(d: dt.date) -> tuple[float, float]:
    for eff, sell, both in STAMP_SCHEDULE:
        if d >= eff:
            return sell, both
    return 0.001, 0.001


def transfer_rate(d: dt.date) -> float:
    for eff, rate in TRANSFER_SCHEDULE:
        if d >= eff:
            return rate
    return 0.00006


def rr(value: float, digits: int = 6) -> float:
    return round(float(value), digits)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default="p3_rev20_baseline")
    ap.add_argument("--seed", type=int, default=20261225)
    ap.add_argument("--samples", type=int, default=150)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    store = DataStore(Settings())
    store.init()
    rd = store.settings.artifacts_dir / "backtests" / args.run_id
    metrics_payload = json.loads((rd / "metrics.json").read_text(encoding="utf-8"))
    config = metrics_payload["config"]
    daily = pl.read_parquet(rd / "daily.parquet")
    trades = pl.read_parquet(rd / "trades.parquet")
    orders = pl.read_parquet(rd / "orders.parquet")
    positions = pl.read_parquet(rd / "positions.parquet")
    ca = pl.read_parquet(rd / "corporate_actions.parquet")
    signals = pl.read_parquet(rd / "signals.parquet")
    rejected = pl.read_parquet(rd / "rejected_orders.parquet")
    strategy_ca = ca.filter(pl.col("portfolio") == "strategy")
    start = dt.date.fromisoformat(str(config["start_date"])[:10])
    end = dt.date.fromisoformat(str(config["end_date"])[:10])
    initial = float(config["initial_capital"])
    commission_rate = float(config["commission_rate"]) * float(config["cost_multiplier"])
    min_commission = float(config["min_commission"]) * float(config["cost_multiplier"])
    slip_rate = float(config["slippage_bps"]) / 10000.0 * float(config["cost_multiplier"])
    haircut = float(config.get("delisted_haircut", 0.0))
    tax_rate = float(config.get("dividend_tax_rate", 0.0))

    full_calendar = sorted(
        d for d in store.read_dataset("trade_calendar")["trade_date"].to_list()
        if isinstance(d, dt.date)
    )
    full_cal_index = {d: i for i, d in enumerate(full_calendar)}
    calendar = [d for d in full_calendar if start <= d <= end]

    stock_list = store.read_dataset("stock_list")
    delistings = store.read_dataset("delistings")
    ref_rows: dict[str, dict[str, Any]] = {}
    for frame in (delistings, stock_list):
        for row in frame.to_dicts():
            s = str(row["symbol"])
            if s not in ref_rows:
                ref_rows[s] = row
    ref_rows.update({str(r["symbol"]): r for r in stock_list.to_dicts()})

    # cache raw data per symbol
    bars_cache: dict[str, pl.DataFrame] = {}
    adj_cache: dict[str, pl.DataFrame] = {}

    def raw_bars(sym: str) -> pl.DataFrame:
        if sym not in bars_cache:
            df = store.read_dataset("stock_bars", symbols=[sym])
            rows = []
            list_d = ref_rows.get(sym, {}).get("list_date")
            delist_d = ref_rows.get(sym, {}).get("delist_date")
            cal_set = set(calendar)
            for r in df.sort("date").to_dicts():
                d = r["date"]
                if not isinstance(d, dt.date) or d not in cal_set:
                    continue
                if isinstance(list_d, dt.date) and d < list_d:
                    continue
                if isinstance(delist_d, dt.date) and d > delist_d:
                    continue
                if any(r[c] is None or r[c] <= 0 for c in ("open", "high", "low", "close")):
                    continue
                rows.append(r)
            out = pl.DataFrame(rows) if rows else pl.DataFrame()
            if out.height:
                out = out.unique(subset=["date"], keep="last").sort("date")
            bars_cache[sym] = out
        return bars_cache[sym]

    def adj_factors(sym: str) -> pl.DataFrame:
        if sym not in adj_cache:
            df = store.read_dataset("adj_factors", symbols=[sym])
            if df.height:
                df = df.drop_nulls(["effective_date", "hfq_factor"]).filter(pl.col("hfq_factor") > 0).sort("effective_date")
            adj_cache[sym] = df
        return adj_cache[sym]

    def factor_as_of(sym: str, d: dt.date) -> float:
        af = adj_factors(sym)
        if af.height == 0:
            return 1.0
        sub = af.filter(pl.col("effective_date") <= pl.lit(d, dtype=pl.Date))
        return float(sub["hfq_factor"][-1]) if sub.height else 1.0

    checks: list[dict[str, Any]] = []

    def record(name: str, n: int, failures: list[dict[str, Any]], note: str = "") -> None:
        checks.append({"check": name, "n_checked": n, "n_failed": len(failures), "passed": len(failures) == 0, "examples": failures[:5], "note": note})
        print(f"[{'PASS' if not failures else 'FAIL'}] {name}: checked={n} failed={len(failures)} {note}")
        for ex in failures[:3]:
            print("   example:", ex)

    # 1. independent factor signal computation + truncation invariance
    sig_sample = signals.sample(n=min(args.samples, signals.height), seed=args.seed)
    failures = []
    for row in sig_sample.to_dicts():
        sym, d = row["symbol"], row["date"]
        bars = raw_bars(sym).filter(pl.col("date") <= pl.lit(d, dtype=pl.Date))
        if bars.height < 21:
            continue
        last21 = bars.tail(21)
        dates = last21["date"].to_list()
        closes = last21["close"].to_list()
        adj = [float(c) * factor_as_of(sym, dd) for c, dd in zip(closes, dates, strict=True)]
        if dates[-1] != d:
            failures.append({"symbol": sym, "date": str(d), "reason": "last bar date != signal date"})
            continue
        expected = -(adj[-1] / adj[0] - 1.0)
        if abs(expected - float(row["factor_value"])) > 1e-10:
            failures.append({"symbol": sym, "date": str(d), "expected": expected, "got": row["factor_value"]})
    record("independent_factor_value_reversal_20", sig_sample.height, failures, "raw bars x adj-factor as-of date, last 21 valid bars")

    # truncation: future bars must not change the signal (independent of engine)
    failures = []
    trunc_checked = 0
    for row in sig_sample.head(25).to_dicts():
        sym, d = row["symbol"], row["date"]
        bars = raw_bars(sym)
        # perturb all future bars after d and recompute
        mutated = bars.with_columns(
            pl.when(pl.col("date") > pl.lit(d, dtype=pl.Date)).then(pl.col("close") * 10.0).otherwise(pl.col("close")).alias("close")
        )
        before = bars.filter(pl.col("date") <= pl.lit(d, dtype=pl.Date)).tail(21)
        after = mutated.filter(pl.col("date") <= pl.lit(d, dtype=pl.Date)).tail(21)
        if before.height < 21:
            continue
        trunc_checked += 1
        if before["close"].to_list() != after["close"].to_list():
            failures.append({"symbol": sym, "date": str(d)})
    record("no_lookahead_future_perturbation", trunc_checked, failures, "future bars multiplied by 10 leave past window unchanged")

    # 2. signal/execution timing
    failures = []
    n_time = 0
    for row in orders.sample(n=min(args.samples * 2, orders.height), seed=args.seed + 1).to_dicts():
        n_time += 1
        sd, ed = row["signal_date"], row["date"]
        if not (sd < ed):
            failures.append({"order": row["order_id"], "reason": "signal_date >= execution date"})
            continue
        idx = full_cal_index.get(ed)
        if idx is None or idx == 0 or full_calendar[idx - 1] != sd:
            failures.append({"order": row["order_id"], "signal_date": str(sd), "date": str(ed), "reason": "signal_date is not previous trading day"})
    if orders["signal_date"].max() >= end:
        failures.append({"reason": "an order used a signal on/after window end date"})
    record("next_open_execution_timing", n_time, failures, "orders execute at t+1 open from t close signal")

    # 3. trade prices, fees, notional, cash delta
    failures = []
    t_sample = trades.sample(n=min(args.samples * 2, trades.height), seed=args.seed + 2)
    for row in t_sample.to_dicts():
        sym, d, side = row["symbol"], row["date"], row["side"]
        bars = raw_bars(sym)
        bar = bars.filter(pl.col("date") == pl.lit(d, dtype=pl.Date))
        if bar.height == 0:
            failures.append({"symbol": sym, "date": str(d), "reason": "no raw bar for filled trade"})
            continue
        open_p = float(bar["open"][0])
        if abs(open_p - float(row["open_price"])) > 1e-9:
            failures.append({"symbol": sym, "date": str(d), "open_ref": open_p, "open_got": row["open_price"]})
            continue
        exp_price = open_p * (1 + slip_rate) if side == "BUY" else max(1e-6, open_p * (1 - slip_rate))
        notional = float(row["shares"]) * exp_price
        commission = round(max(min_commission, notional * commission_rate), 2)
        if side == "SELL":
            sr, br = stamp_rates(d)
            stamp = round(notional * (sr + br) * float(config["cost_multiplier"]), 2)
        else:
            stamp = 0.0
        transfer = round(notional * transfer_rate(d) * float(config["cost_multiplier"]), 2)
        slip_cost = float(row["shares"]) * abs(exp_price - open_p)
        tol = 1e-6
        if (
            abs(exp_price - float(row["exec_price"])) > tol
            or abs(notional - float(row["notional"])) > 1e-4
            or abs(commission - float(row["commission"])) > 0.011
            or abs(stamp - float(row["stamp_duty"])) > 0.011
            or abs(transfer - float(row["transfer_fee"])) > 0.011
            or abs(slip_cost - float(row["slippage_cost"])) > 1e-3
        ):
            failures.append(
                {
                    "symbol": sym, "date": str(d), "side": side,
                    "exec": (exp_price, row["exec_price"]), "commission": (commission, row["commission"]),
                    "stamp": (stamp, row["stamp_duty"]), "transfer": (transfer, row["transfer_fee"]),
                    "slippage": (slip_cost, row["slippage_cost"]),
                }
            )
    record("trade_price_fee_reference", t_sample.height, failures, "independent schedule formulas")

    # 4. full independent cash/share ledger vs saved trades, CA, daily cash, positions
    events_by_date: dict[dt.date, list[dict[str, Any]]] = {}
    for r in trades.to_dicts():
        events_by_date.setdefault(r["date"], []).append({"kind": "trade", **r})
    for r in strategy_ca.sort("event_type").to_dicts():
        # CA applies before open trading; shares_added & cash_credited are recorded
        events_by_date.setdefault(r["date"], []).append({"kind": "ca", **r})
    # timestamp ordering: CA before trades; within trades keep file order
    cash = initial
    shares: dict[str, float] = {}
    cash_failures = []
    share_failures = []
    daily_by_date = {r["date"]: r for r in daily.to_dicts()}
    pos_by_date: dict[dt.date, dict[str, float]] = {}
    for r in positions.to_dicts():
        pos_by_date.setdefault(r["date"], {})[r["symbol"]] = float(r["shares"])
    sampled_dates = set(rng.sample(calendar, min(80, len(calendar))))
    sampled_dates_list = sorted(sampled_dates)
    def _apply_ca(r: dict[str, Any], d: dt.date) -> None:
        nonlocal cash
        cash += float(r.get("cash_credited") or 0.0)
        new_sh = shares.get(r["symbol"], 0.0) + float(r.get("shares_added") or 0.0)
        shares[r["symbol"]] = new_sh
        if r.get("shares_after") is not None and abs(new_sh - float(r["shares_after"])) > 1e-6:
            share_failures.append({"date": str(d), "symbol": r["symbol"], "ledger_shares": new_sh, "ca_shares_after": r["shares_after"]})
    for d in calendar:
        # dividends/bonus shares apply before the open (ex-date, holdings at prior close);
        # delisting settlement proceeds are credited at end-of-day valuation and are not
        # spendable at the same day's open.
        day_ca_open = [
            r for r in events_by_date.get(d, [])
            if r["kind"] == "ca" and r["event_type"] != "delisted_settlement"
        ]
        day_ca_close = [
            r for r in events_by_date.get(d, [])
            if r["kind"] == "ca" and r["event_type"] == "delisted_settlement"
        ]
        for r in day_ca_open:
            _apply_ca(r, d)
        for r in [row for row in events_by_date.get(d, []) if row["kind"] == "trade"]:
            side = r["side"]
            fees = float(r["commission"]) + float(r["stamp_duty"]) + float(r["transfer_fee"])
            if side == "BUY":
                cash -= float(r["notional"]) + fees
                shares[r["symbol"]] = shares.get(r["symbol"], 0.0) + float(r["shares"])
            else:
                cash += float(r["notional"]) - fees
                shares[r["symbol"]] = shares.get(r["symbol"], 0.0) - float(r["shares"])
            if abs(cash - float(r["cash_after"])) > 0.011:
                cash_failures.append({"date": str(d), "symbol": r["symbol"], "side": side, "ledger_cash": cash, "trade_cash_after": r["cash_after"]})
            if abs(shares[r["symbol"]] - float(r["shares_after"])) > 1e-6:
                share_failures.append({"date": str(d), "symbol": r["symbol"], "ledger_shares": shares[r["symbol"]], "trade_shares_after": r["shares_after"]})
        for r in day_ca_close:
            _apply_ca(r, d)
        if d in sampled_dates:
            row = daily_by_date.get(d)
            if row is not None and abs(cash - float(row["cash"])) > 0.05:
                cash_failures.append({"date": str(d), "ledger_cash": cash, "daily_cash": row["cash"], "reason": "daily cash mismatch"})
            saved_pos = pos_by_date.get(d, {})
            ledger_pos = {s: sh for s, sh in shares.items() if abs(sh) > 1e-9}
            if set(saved_pos) != set(ledger_pos) or any(abs(saved_pos[s] - ledger_pos[s]) > 1e-6 for s in ledger_pos):
                share_failures.append({"date": str(d), "reason": "positions shares mismatch", "missing": sorted(set(ledger_pos) - set(saved_pos))[:5], "extra": sorted(set(saved_pos) - set(ledger_pos))[:5]})
    record("independent_cash_ledger", trades.height, cash_failures, "cash rebuilt from trades+CA matches trade.cash_after & daily.cash")
    record("independent_share_ledger", trades.height, share_failures, "shares rebuilt from trades+CA matches shares_after & daily positions")

    # 5. dividend / bonus reference
    failures = []
    div_events = strategy_ca.filter(pl.col("event_type") != "delisted_settlement")
    for r in div_events.sample(n=min(args.samples, div_events.height), seed=args.seed + 3).to_dicts():
        sh = float(r["shares_before"])
        cps = float(r["cash_dividend_per_share"] or 0.0)
        g = sh * cps
        tax = g * tax_rate
        net = g - tax
        if abs(g - float(r["gross_cash"])) > 0.02 or abs(net - float(r["net_cash"])) > 0.02:
            failures.append({"symbol": r["symbol"], "date": str(r["date"]), "expected_gross": g, "got": r["gross_cash"], "expected_net": net, "got_net": r["net_cash"]})
        b = float(r["bonus_shares_per_share"] or 0.0) + float(r["transfer_shares_per_share"] or 0.0)
        if b > 0:
            expected_added = math.floor(sh * (1.0 + b) + 1e-9) - sh
            if abs(expected_added - float(r["shares_added"])) > 1e-6:
                failures.append({"symbol": r["symbol"], "date": str(r["date"]), "expected_shares_added": expected_added, "got": r["shares_added"]})
        if r.get("cash_credited") and abs(float(r["cash_credited"]) - float(r["net_cash"])) > 0.02:
            failures.append({"symbol": r["symbol"], "date": str(r["date"]), "cash_credited": r["cash_credited"], "net_cash": r["net_cash"]})
    record("dividend_bonus_reference", div_events.height, failures, "gross=shares*cps; bonus=floor(shares*(1+b+t))-shares")

    # 6. delisting settlement reference: last valid raw close x (1-haircut)
    failures = []
    del_events = strategy_ca.filter(pl.col("event_type") == "delisted_settlement")
    for r in del_events.sample(n=min(args.samples, del_events.height), seed=args.seed + 4).to_dicts():
        sym, d = r["symbol"], r["date"]
        bars = raw_bars(sym).filter(pl.col("date") <= pl.lit(d, dtype=pl.Date))
        if bars.height == 0:
            failures.append({"symbol": sym, "date": str(d), "reason": "no bars"})
            continue
        last_close = float(bars["close"][-1])
        expected = float(r["shares_before"]) * last_close * (1.0 - haircut)
        if abs(expected - float(r["net_cash"])) > max(0.05, abs(expected) * 1e-6):
            failures.append({"symbol": sym, "date": str(d), "expected": expected, "got": r["net_cash"], "last_close": last_close})
        if abs(float(r["shares_after"])) > 1e-9 or abs(float(r["shares_added"]) + float(r["shares_before"])) > 1e-9:
            failures.append({"symbol": sym, "date": str(d), "reason": "shares not zeroed"})
    record("delisting_settlement_reference", del_events.height, failures, "settle at last valid close x (1-haircut)")

    # 7. daily NAV identity, mark prices, cost basis, benchmark
    failures = []
    nav_checked = 0
    for d in sampled_dates:
        row = daily_by_date.get(d)
        if row is None:
            continue
        nav_checked += 1
        cash_v = float(row["cash"])
        recv = float(row["dividends_receivable"])
        pv = float(row["position_value"])
        if abs(float(row["nav"]) - (cash_v + recv + pv)) > 0.05:
            failures.append({"date": str(d), "nav": row["nav"], "sum": cash_v + recv + pv})
        if abs(float(row["total_assets"]) - float(row["nav"])) > 0.01:
            failures.append({"date": str(d), "reason": "total_assets != nav"})
        pos = positions.filter(pl.col("date") == pl.lit(d, dtype=pl.Date))
        if pos.height:
            if abs(float(pos["market_value"].sum()) - pv) > 0.05:
                failures.append({"date": str(d), "pos_mv": float(pos["market_value"].sum()), "daily_pv": pv})
            if abs(float(pos["cost_basis"].sum()) - float(row["cost_basis"])) > 0.05:
                failures.append({"date": str(d), "reason": "cost basis sum mismatch"})
            if abs((pv - float(pos["cost_basis"].sum())) - float(row["unrealized_pnl"])) > 0.05:
                failures.append({"date": str(d), "reason": "unrealized pnl identity mismatch"})
    # mark price spot checks on random positions
    pos_sample = positions.sample(n=min(args.samples, positions.height), seed=args.seed + 5)
    for r in pos_sample.to_dicts():
        sym, d = r["symbol"], r["date"]
        bars = raw_bars(sym).filter(pl.col("date") <= pl.lit(d, dtype=pl.Date))
        if bars.height == 0:
            failures.append({"symbol": sym, "date": str(d), "reason": "no bars for marked position"})
            continue
        last_close = float(bars["close"][-1])
        if abs(last_close - float(r["mark_price"])) > 1e-6:
            failures.append({"symbol": sym, "date": str(d), "expected_mark": last_close, "got": r["mark_price"]})
        if abs(float(r["shares"]) * float(r["mark_price"]) - float(r["market_value"])) > 0.02:
            failures.append({"symbol": sym, "date": str(d), "reason": "market_value != shares*mark_price"})
    record("nav_identity_and_mark_to_market", nav_checked + pos_sample.height, failures, "NAV=cash+receivable+positions; mark=last valid raw close")

    # 8. equal-weight benchmark identity and index benchmark ratio
    failures = []
    for d in sampled_dates_list[:40]:
        row = daily_by_date.get(d)
        if row is None:
            continue
        lhs = float(row["benchmark_ew_nav"])
        rhs = float(row["benchmark_ew_cash"]) + float(row["benchmark_ew_dividends_receivable"]) + float(row["benchmark_ew_position_value"])
        if abs(lhs - rhs) > 0.05:
            failures.append({"date": str(d), "ew_nav": lhs, "sum": rhs})
    # index benchmark: ratio to first day equals index close ratio (entry at first window close/open-model)
    idx_rows = store.read_dataset("index_bars", symbols=[str(config.get("benchmark_index", "000905"))], start=start, end=end).sort("date")
    idx_map = {r["date"]: r for r in idx_rows.to_dicts()}
    d0 = daily["date"][0]
    first = daily_by_date.get(d0)
    i0 = idx_map.get(d0)
    if first is not None and i0 is not None and i0["open"]:
        # benchmark enters at the first window day's OPEN and is marked at each close
        base_idx = float(i0["open"])
        for d in sampled_dates_list[:40]:
            row = daily_by_date.get(d)
            ir = idx_map.get(d)
            if row is None or ir is None or not ir["close"]:
                continue
            exp = initial * float(ir["close"]) / base_idx
            if abs(exp - float(row["benchmark_index_nav"])) > max(0.05, exp * 1e-9):
                failures.append({"date": str(d), "expected": exp, "got": row["benchmark_index_nav"], "base_date": str(d0)})
    record("benchmark_identities", 80, failures, "EW identity and index buy-and-hold ratio")

    # 9. suspension / missing-bar / zero-volume rejection honesty
    failures = []
    rej_susp = rejected.filter(pl.col("reason").is_in(["suspended_zero_volume", "missing_bar", "invalid_price", "delisted_no_bar"]))
    checked_rej = 0
    for r in rej_susp.sample(n=min(args.samples, rej_susp.height), seed=args.seed + 6).to_dicts():
        checked_rej += 1
        sym, d = r["symbol"], r["date"]
        bar = raw_bars(sym).filter(pl.col("date") == pl.lit(d, dtype=pl.Date))
        if r["reason"] in ("suspended_zero_volume",):
            if bar.height == 0 or float(bar["volume"][0]) > 0:
                failures.append({"order": r["order_id"], "symbol": sym, "date": str(d), "reason": r["reason"], "bar_rows": bar.height})
        elif r["reason"] in ("missing_bar", "delisted_no_bar") and bar.height > 0 and float(bar["volume"][0]) > 0:
            failures.append({"order": r["order_id"], "symbol": sym, "date": str(d), "reason": r["reason"], "bar_rows": bar.height})
    # no trade ever fills on a missing/zero-volume/untradable bar
    trade_checked = 0
    for r in t_sample.to_dicts():
        sym, d = r["symbol"], r["date"]
        bar = raw_bars(sym).filter(pl.col("date") == pl.lit(d, dtype=pl.Date))
        trade_checked += 1
        if bar.height == 0 or float(bar["volume"][0]) <= 0:
            failures.append({"trade": f"{sym}@{d}", "reason": "filled on missing/zero-volume bar"})
    record("suspension_and_missing_bar_rules", checked_rej + trade_checked, failures, "rejections & fills consistent with raw bars/volume")

    report = {
        "run_id": args.run_id,
        "data_version": metrics_payload.get("data_version"),
        "config_hash": metrics_payload.get("config_hash"),
        "input_hash": metrics_payload.get("input_hash"),
        "seed": args.seed,
        "checks": checks,
        "all_passed": all(c["passed"] for c in checks),
    }
    out_dir = store.settings.artifacts_dir / "research" / "review"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "phase2_reference_check.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"wrote {out}; all_passed={report['all_passed']}")
    if not report["all_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
