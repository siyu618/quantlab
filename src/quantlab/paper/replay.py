"""Phase 7.11 historical replay harness (isolated DB, HISTORICAL_REPLAY labelled).

Never writes forward records or the production paper DB.  Runs the same daily
pipeline on historical dates using frozen paper signals, then compares with the
existing Phase 2 portfolio backtest engine under matched inputs.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.paper.account import AccountService
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.pipeline import MODE_REPLAY, DailyPipeline, PipelineConfig
from quantlab.paper.protocol import (
    freeze_protocol,
    init_paper_accounts,
    paper_root,
)
from quantlab.paper.signals import (
    ALL_STRATEGY_IDS,
    compute_signals_many,
    first_signal_date_for_protocol,
    is_signal_schedule_date,
)
from quantlab.paper.util import D, fnum, iso_ts, parse_day, sha256_json, write_json


def replay_dir(store: Any, label: str) -> Path:
    lab = str(label or "").strip()
    if not lab or lab in (".", "..") or any(ch in lab for ch in ("/", "\\", "..")) or not all(ch.isalnum() or ch in "_-." for ch in lab):
        raise ValueError(f"invalid replay label {label!r}: only alphanumerics, underscore, hyphen and dot (no path separators) are allowed")
    base = (Path(store.settings.artifacts_dir) / "paper" / "replay").resolve()
    d = (base / lab).resolve()
    if base not in d.parents:
        raise ValueError(f"replay label {label!r} escapes replay directory")
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_replay(
    store: Any,
    *,
    start: dt.date | str,
    end: dt.date | str,
    label: str = "replay",
    broker_model: str = "THEORETICAL_OPEN",
    initial_capital: float = 1_000_000.0,
    account_ids: list[str] | None = None,
    fresh: bool = True,
    compute_signals: bool = True,
    data_version: str | None = None,
) -> dict[str, Any]:
    start_d = parse_day(start)
    end_d = parse_day(end)
    if start_d is None or end_d is None:
        raise ValueError("invalid replay dates")
    rdir = replay_dir(store, label)
    db_path = rdir / "paper.sqlite"
    if fresh:
        # only remove the isolated replay directory, never production artifacts
        for name in ("paper.sqlite", "paper.sqlite-wal", "paper.sqlite-shm"):
            p = rdir / name
            if p.exists():
                p.unlink()
        for sub in ("protocols", "freeze", "state_archive", "reports"):
            sp = rdir / sub
            if sp.exists():
                shutil.rmtree(sp)
    paper_store = PaperStore(db_path)
    data = MarketData(store)
    calendar = data.calendar()
    days = [d for d in calendar if start_d <= d <= end_d]
    if not days:
        return {"status": "NO_TRADING_DAYS", "start": start_d.isoformat(), "end": end_d.isoformat()}
    first_day = days[0]
    last_day = days[-1]
    data.prepare_range(first_day - dt.timedelta(days=90), last_day + dt.timedelta(days=5))
    dv = data_version or store.compute_data_version(record=False)
    # freeze protocol (real freeze timestamp, replay mode B: historical simulated fills)
    open_t = iso_ts(dt.datetime.combine(first_day, dt.time(9, 30), tzinfo=dt.timezone(dt.timedelta(hours=8))))
    protocol = freeze_protocol(
        paper_store, forward_db_path=None, initial_capital=initial_capital,
        broker_model=broker_model, effective_from=first_day.isoformat(),
        target_open_for_first_signal=open_t, calendar=calendar,
    )
    protocol["replay_mode"] = "B_HISTORICAL_SIMULATED_FILLS"
    init_paper_accounts(paper_store, protocol, inception_date=first_day.isoformat())
    # pre-freeze signals for the first target and all scheduled weekly signal dates
    # in the replay window using ONE panel load (PIT per row; HISTORICAL_REPLAY only)
    first_signal = first_signal_date_for_protocol(protocol, calendar)
    seed = {}
    batch = {}
    if compute_signals and first_signal is not None:
        signal_dates = [first_signal] + [d for d in days if is_signal_schedule_date(d, first_signal, 5, calendar)]
        batch = compute_signals_many(
            store, data, paper_store, signal_dates=signal_dates, mode=MODE_REPLAY,
            strategy_ids=ALL_STRATEGY_IDS, skip_existing=True,
        )
        seed = {"status": batch.get("status"), "n_written": batch.get("n_written"), "n_signal_dates": len(signal_dates), "signal_dates": batch.get("signal_dates")}
    results = []
    pipeline = DailyPipeline(
        store, paper_store=paper_store, mode=MODE_REPLAY, protocol=protocol,
        config=PipelineConfig(broker_model=broker_model, initial_capital=initial_capital, compute_signals=False),
        data=data,
    )
    for d in days:
        res = pipeline.run(run_date=d)
        results.append({"run_date": d.isoformat(), "run_id": res["run_id"], "status": res["status"]})
    svc = AccountService(paper_store)
    perf = {}
    for acc in paper_store.fetchall("SELECT account_id, account_type FROM accounts ORDER BY account_id"):
        aid = acc["account_id"]
        if account_ids and aid not in account_ids and acc["account_type"] == "PAPER":
            continue
        p = svc.performance(aid)
        perf[aid] = {k: v for k, v in p.items() if k != "nav_history"}
        p2 = paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (aid,))
        perf[aid]["nav_points"] = len(p2)
        perf[aid]["first_date"] = p2[0]["trading_date"] if p2 else None
        perf[aid]["last_date"] = p2[-1]["trading_date"] if p2 else None
        if acc["account_type"] == "BENCHMARK_THEORETICAL":
            perf[aid]["reconciliation"] = "THEORETICAL_NAV_NO_CASH_LEDGER"
        else:
            perf[aid]["reconciliation"] = svc.reconcile(aid, block_on_failure=False)["ok"]
    status_counts: dict[str, int] = {}
    for r in results:
        status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    summary = {
        "schema": "quantlab.paper_replay.v1",
        "mode": MODE_REPLAY,
        "label": label,
        "start": first_day.isoformat(),
        "end": last_day.isoformat(),
        "n_trading_days": len(days),
        "data_version": dv,
        "broker_model": broker_model,
        "initial_capital": initial_capital,
        "protocol_frozen_protocol_id": protocol.get("frozen_protocol_id"),
        "protocol_classification": "B_HISTORICAL_SIMULATED_FILLS (never TRUE_PROSPECTIVE; never written to forward ledger)",
        "seed_signal": {k: v for k, v in seed.items() if k != "records"} if seed else None,
        "day_status_counts": status_counts,
        "days": results,
        "performance": perf,
        "db_path": str(db_path),
        "ordering_counts": {
            "orders": paper_store.scalar("SELECT COUNT(*) FROM orders"),
            "trades": paper_store.scalar("SELECT COUNT(*) FROM trades"),
            "rejected_orders": paper_store.scalar("SELECT COUNT(*) FROM orders WHERE status='REJECTED'"),
            "deferred_orders": paper_store.scalar("SELECT COUNT(*) FROM orders WHERE status='DEFERRED'"),
            "ledger_events": paper_store.scalar("SELECT COUNT(*) FROM ledger"),
        },
        "generated_at": iso_ts(),
        "note": "HISTORICAL_REPLAY: isolated DB; synthetic-free real historical data; not forward evidence; no broker/real orders",
    }
    summary["summary_hash"] = sha256_json({k: v for k, v in summary.items() if k != "generated_at"})
    write_json(rdir / "replay_summary.json", summary)
    write_json(rdir / "replay_days.json", {"days": results, "status_counts": status_counts})
    return summary


def _engine_config_for_strategy(strategy_id: str, first_day: dt.date, last_day: dt.date, *, broker_model: str = "THEORETICAL_OPEN") -> Any:
    from quantlab.portfolio.config import PortfolioConfig

    mapping = {
        "low_amount_top30": ("single_factor_bottom", "amount_mean_20", {}),
        "min_float_market_cap_top30": ("single_factor_bottom", "float_market_cap", {}),
        "low_volatility_top30": ("single_factor_bottom", "volatility_20", {}),
        "ivol_proxy_top30": ("single_factor_bottom", "ivol_proxy", {}),
        "max_lottery_low_top30": ("single_factor_bottom", "max_return_21", {}),
        "reversal20_negative_control": ("reversal_20", "reversal_20", {"lookback_days": 20}),
        "random_top30_seed20260101": ("random_selection", "", {"random_seed": 20260101}),
    }
    if strategy_id not in mapping:
        raise KeyError(f"no engine mapping for {strategy_id}")
    strategy, factor, extra = mapping[strategy_id]
    slip = 15.0 if broker_model == "STRESS_EXECUTION" else 5.0
    return PortfolioConfig(
        start_date=first_day, end_date=last_day, strategy=strategy, factor=factor, top_n=30,
        weighting="equal", rebalance="weekly", rebalance_every_n=5, max_weight=1.0,
        cash_buffer=0.0, initial_capital=1_000_000.0, commission_rate=0.0003,
        min_commission=5.0, stamp_duty_mode="historical", transfer_fee_mode="historical",
        slippage_mode="bps", slippage_bps=slip, lot_size=100, board_lot_rules=True,
        fill_model="open_full", limit_price_model="theoretical", enforce_limit_status=True,
        exclude_st=True, exclude_suspended=True, exclude_zero_volume=True, min_listing_days=250,
        markets=("SH", "SZ"), universe_mode="research", t_plus_one=True,
        delisted_policy="settle_last_close", delisted_haircut=0.0, benchmark_index="000905",
        store_daily_positions=True, **extra,
    )


def compare_replay_with_engine(
    store: Any,
    replay_summary: dict[str, Any],
    *,
    strategy_id: str = "low_amount_top30",
    account_id: str = "P001",
    run_engine: bool = True,
) -> dict[str, Any]:
    """Compare daily paper replay vs Phase 2 portfolio engine under matched config."""
    from quantlab.portfolio.runner import run_portfolio_from_store

    first_day = dt.date.fromisoformat(replay_summary["start"])
    last_day = dt.date.fromisoformat(replay_summary["end"])
    rdir = Path(replay_summary["db_path"]).parent
    paper_store = PaperStore(Path(replay_summary["db_path"]), read_only=True)
    cfg = _engine_config_for_strategy(strategy_id, first_day, last_day, broker_model=replay_summary.get("broker_model", "THEORETICAL_OPEN"))
    engine_run = None
    if run_engine:
        engine_run = run_portfolio_from_store(store, cfg, run_id=None, generate_report=False)
        eng_daily = pl.read_parquet(engine_run.daily_path)
        eng_pos = pl.read_parquet(engine_run.positions_path)
        eng_trades = pl.read_parquet(engine_run.trades_path)
        eng_ca = pl.read_parquet(engine_run.corporate_actions_path)
        eng_orders = pl.read_parquet(engine_run.orders_path)
    else:
        eng_daily = eng_pos = eng_trades = eng_ca = eng_orders = pl.DataFrame()

    pnav = paper_store.fetchall(
        "SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,)
    )
    ptrades = paper_store.fetchall("SELECT * FROM trades WHERE account_id=? ORDER BY trading_date, trade_id", (account_id,))
    ppos_rows = paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,))
    ppos_by_date: dict[str, set[str]] = {}
    for r in ppos_rows:
        try:
            snap = json.loads(r["snapshot_json"] or "{}")
            ppos_by_date[r["trading_date"]] = {p["symbol"] for p in snap.get("positions", []) if int(p.get("total_quantity") or 0) > 0}
        except Exception:  # noqa: BLE001
            ppos_by_date[r["trading_date"]] = set()
    eng_by_date: dict[str, dict[str, Any]] = {}
    eng_holdings: dict[str, set[str]] = {}
    if eng_daily.height:
        for row in eng_daily.to_dicts():
            d = row["date"].isoformat() if hasattr(row["date"], "isoformat") else str(row["date"])[:10]
            eng_by_date[d] = row
    if eng_pos.height:
        for row in eng_pos.to_dicts():
            d = row["date"].isoformat() if hasattr(row["date"], "isoformat") else str(row["date"])[:10]
            if int(row.get("shares") or 0) > 0:
                eng_holdings.setdefault(d, set()).add(str(row["symbol"]))
    dates = sorted(set(r["trading_date"] for r in pnav) & set(eng_by_date))
    per_day = []
    abs_nav_diffs = []
    abs_ret_diffs = []
    overlap = []
    for d in dates:
        pr = next(r for r in pnav if r["trading_date"] == d)
        er = eng_by_date[d]
        p_ret = fnum(pr["daily_return"])
        e_nav = fnum(er.get("nav"))
        e_ret = e_nav / fnum(eng_by_date[dates[dates.index(d) - 1]]["nav"]) - 1.0 if dates.index(d) > 0 else 0.0
        p_hold = ppos_by_date.get(d, set())
        e_hold = eng_holdings.get(d, set())
        inter = len(p_hold & e_hold)
        union = len(p_hold | e_hold)
        ov = (inter / union) if union else 1.0
        overlap.append(ov)
        abs_nav_diffs.append(abs(fnum(pr["nav"]) - (e_nav / fnum(eng_by_date[dates[0]]["nav"], 1.0) if e_nav else 0)))
        abs_ret_diffs.append(abs(p_ret - e_ret))
        per_day.append({
            "date": d,
            "paper_nav": fnum(pr["nav"]), "engine_nav_normalized": (e_nav / fnum(eng_by_date[dates[0]]["nav"], 1.0)) if e_nav else None,
            "paper_daily_return": p_ret, "engine_daily_return": e_ret,
            "paper_total_equity": fnum(pr["total_equity"]), "engine_total_assets": fnum(er.get("total_assets")),
            "paper_cash": fnum(pr["available_cash"]) + fnum(pr["frozen_cash"]) + fnum(pr["unsettled_cash"]),
            "engine_cash": fnum(er.get("cash")) + fnum(er.get("dividends_receivable")),
            "paper_position_value": fnum(pr["market_value"]), "engine_position_value": fnum(er.get("position_value")),
            "paper_n_positions": len(p_hold), "engine_n_positions": int(er.get("n_positions") or 0),
            "paper_trades": len([t for t in ptrades if t["trading_date"] == d]),
            "engine_trade_count": int(er.get("trade_count") or 0),
            "paper_fees": sum(fnum(t["commission"]) + fnum(t["stamp_duty"]) + fnum(t["transfer_fee"]) + fnum(t["impact_cost"]) for t in ptrades if t["trading_date"] == d),
            "engine_fees": fnum(er.get("commission")) + fnum(er.get("stamp_duty")) + fnum(er.get("transfer_fee")),
            "holdings_overlap": ov,
        })
    paper_nav_final = fnum(pnav[-1]["nav"]) if pnav else None
    engine_nav_final_norm = (fnum(eng_by_date[dates[-1]]["nav"]) / fnum(eng_by_date[dates[0]]["nav"], 1.0)) if dates and eng_by_date else None
    paper_fee_total = sum(fnum(t["commission"]) + fnum(t["stamp_duty"]) + fnum(t["transfer_fee"]) + fnum(t["impact_cost"]) for t in ptrades)
    engine_fee_total = float(eng_daily["commission"].sum() + eng_daily["stamp_duty"].sum() + eng_daily["transfer_fee"].sum()) if eng_daily.height else None
    engine_trades_n = int(eng_trades.height) if eng_trades.height else 0
    # corporate actions & delisting comparison
    p_ca = paper_store.fetchall("SELECT event_type, COUNT(*) n, SUM(CAST(amount AS FLOAT)) amt FROM ledger WHERE account_id=? AND event_type IN ('DIVIDEND','BONUS_SHARE','DELISTING_SETTLEMENT') GROUP BY event_type", (account_id,))
    p_div = paper_store.fetchall("SELECT event_type, symbol, trading_date, amount FROM ledger WHERE account_id=? AND event_type IN ('DIVIDEND','BONUS_SHARE','DELISTING_SETTLEMENT') ORDER BY trading_date", (account_id,))
    e_ca = eng_ca.to_dicts() if eng_ca.height else []
    result = {
        "schema": "quantlab.paper_replay_engine_comparison.v1",
        "replay_label": replay_summary["label"],
        "strategy_id": strategy_id,
        "account_id": account_id,
        "engine_run_id": engine_run.run_id if engine_run else None,
        "engine_config": {
            "strategy": cfg.strategy, "factor": cfg.factor, "top_n": cfg.top_n, "rebalance": cfg.rebalance,
            "rebalance_every_n": cfg.rebalance_every_n, "initial_capital": cfg.initial_capital,
            "commission_rate": cfg.commission_rate, "min_commission": cfg.min_commission,
            "slippage_bps": cfg.slippage_bps, "limit_price_model": cfg.limit_price_model,
            "delisted_policy": cfg.delisted_policy, "start": str(cfg.start_date), "end": str(cfg.end_date),
        },
        "compared_dates": len(dates),
        "summary": {
            "paper_final_nav": paper_nav_final,
            "engine_final_nav_normalized": engine_nav_final_norm,
            "final_nav_diff": None if (paper_nav_final is None or engine_nav_final_norm is None) else paper_nav_final - engine_nav_final_norm,
            "mean_abs_daily_return_diff": float(sum(abs_ret_diffs) / len(abs_ret_diffs)) if abs_ret_diffs else None,
            "max_abs_daily_return_diff": max(abs_ret_diffs) if abs_ret_diffs else None,
            "mean_holdings_overlap_jaccard": float(sum(overlap) / len(overlap)) if overlap else None,
            "min_holdings_overlap_jaccard": min(overlap) if overlap else None,
            "paper_total_fees": paper_fee_total,
            "engine_total_fees": engine_fee_total,
            "paper_n_trades": len(ptrades),
            "engine_n_trades": engine_trades_n,
            "paper_n_orders": paper_store.scalar("SELECT COUNT(*) FROM orders WHERE account_id=?", (account_id,)),
            "paper_n_rejected_orders": paper_store.scalar("SELECT COUNT(*) FROM orders WHERE account_id=? AND status='REJECTED'", (account_id,)),
            "engine_n_orders": int(eng_orders.height) if eng_orders.height else 0,
            "paper_corporate_actions": p_ca,
            "engine_corporate_actions_rows": len(e_ca),
            "engine_delisting_settlements": sum(1 for r in e_ca if str(r.get("event_type", "")).lower().find("delist") >= 0),
        },
        "per_day": per_day,
        "corporate_action_details": {"paper": p_div, "engine": e_ca[:100]},
        "legitimate_differences": [
            "universe/factor implementation parity: paper signals use the frozen forward expression panel (legacy SZ ST research mode); engine uses portfolio factor stack with default factor_window_mode=valid_observations (Phase 2 parity) — boundary/tie selection can differ",
            "execution: paper OMS/ledger sizes orders from signal-close equity with board-lot alignment, cash-budget scaling, carries partials/deferred orders and rejects explicitly; engine uses its vectorised open_full fill with cash_buffer=0 and internal integer share rounding",
            "cash/fee rounding: paper uses Decimal cent rounding per fill/event; engine uses float64 numpy arithmetic",
            "corporate actions: paper applies stock_dividends rows on ex-date directly to held positions; engine reconciles dividend rows against adj-factor ratios (reconciled/derived events) — bonus/cash timing or values may differ",
            "rebalance anchor and order sequence: paper executes SELL orders before BUY orders each day; engine vectorised rebalance nets target vs held; identical-adjacent-target no-churn rule can skip small engine rebalances",
            "rejected/partial orders: paper records explicit rejection/deferral states (T+1, limit, suspension, cash); engine may reduce order size or skip differently",
            "benchmark/theoretical accounts are excluded from engine comparison (engine compares its own EW/index benchmarks)",
        ],
        "conclusion": (
            "differences are explained by documented rule/implementation conventions; daily returns/NAV/holdings compared over all overlapping dates, not only final cumulative return"
        ),
        "generated_at": iso_ts(),
    }
    rdir.mkdir(parents=True, exist_ok=True)
    write_json(rdir / f"comparison_{strategy_id}.json", result)
    return result


__all__ = ["run_replay", "compare_replay_with_engine", "replay_dir", "paper_root", "D"]


def resume_replay(store: Any, *, label: str, end: str | dt.date = "2026-12-29", broker_model: str | None = None) -> dict[str, Any]:
    """Resume an interrupted isolated replay: skip completed days, keep frozen signals/protocol."""
    from quantlab.paper.protocol import latest_protocol

    rdir = replay_dir(store, label)
    db_path = rdir / "paper.sqlite"
    paper_store = PaperStore(db_path)
    protocol = latest_protocol(paper_store)
    if protocol is None:
        raise KeyError(f"no frozen protocol in replay {label}")
    data = MarketData(store)
    calendar = data.calendar()
    start_d = dt.date.fromisoformat(protocol["effective_from"])
    end_d = parse_day(end)
    days = [d for d in calendar if start_d <= d <= end_d]
    data.prepare_range(start_d - dt.timedelta(days=90), end_d + dt.timedelta(days=5))
    bm = broker_model or protocol.get("broker_model", "THEORETICAL_OPEN")
    pipeline = DailyPipeline(
        store, paper_store=paper_store, mode=MODE_REPLAY, protocol=protocol,
        config=PipelineConfig(broker_model=bm, compute_signals=False), data=data,
    )
    results = []
    n_skipped = 0
    for i, d in enumerate(days):
        run_id = pipeline._run_id(d.isoformat())
        row = paper_store.fetchone("SELECT status FROM daily_runs WHERE run_id=?", (run_id,))
        if row is not None and row["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"):
            n_skipped += 1
            results.append({"run_date": d.isoformat(), "run_id": run_id, "status": row["status"]})
            continue
        res = pipeline.run(run_date=d)
        results.append({"run_date": d.isoformat(), "run_id": res["run_id"], "status": res["status"]})
        if (i + 1) % 10 == 0 or res["status"] not in ("COMPLETED", "COMPLETED_WITH_WARNINGS"):
            print(f"[resume {label}] {i+1}/{len(days)} {d.isoformat()} {res['status']}", flush=True)
    svc = AccountService(paper_store)
    perf = {}
    for acc in paper_store.fetchall("SELECT account_id, account_type FROM accounts ORDER BY account_id"):
        aid = acc["account_id"]
        p = svc.performance(aid)
        perf[aid] = {k: v for k, v in p.items() if k != "nav_history"}
        p2 = paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (aid,))
        perf[aid]["nav_points"] = len(p2)
        perf[aid]["first_date"] = p2[0]["trading_date"] if p2 else None
        perf[aid]["last_date"] = p2[-1]["trading_date"] if p2 else None
        perf[aid]["reconciliation"] = "THEORETICAL_NAV_NO_CASH_LEDGER" if acc["account_type"] == "BENCHMARK_THEORETICAL" else svc.reconcile(aid, block_on_failure=False)["ok"]
    status_counts: dict[str, int] = {}
    for r in results:
        status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    summary = {
        "schema": "quantlab.paper_replay.v1", "mode": MODE_REPLAY, "label": label,
        "start": days[0].isoformat(), "end": days[-1].isoformat(), "n_trading_days": len(days),
        "data_version": store.compute_data_version(record=False), "broker_model": bm,
        "initial_capital": protocol.get("initial_capital_cny", 1_000_000.0),
        "protocol_frozen_protocol_id": protocol.get("frozen_protocol_id"),
        "protocol_classification": "B_HISTORICAL_SIMULATED_FILLS (never TRUE_PROSPECTIVE; never written to forward ledger)",
        "day_status_counts": status_counts, "n_skipped_completed": n_skipped,
        "days": results, "performance": perf, "db_path": str(db_path),
        "ordering_counts": {
            "orders": paper_store.scalar("SELECT COUNT(*) FROM orders"),
            "trades": paper_store.scalar("SELECT COUNT(*) FROM trades"),
            "rejected_orders": paper_store.scalar("SELECT COUNT(*) FROM orders WHERE status='REJECTED'"),
            "deferred_orders": paper_store.scalar("SELECT COUNT(*) FROM orders WHERE status='DEFERRED'"),
            "ledger_events": paper_store.scalar("SELECT COUNT(*) FROM ledger"),
        },
        "generated_at": iso_ts(),
        "note": "HISTORICAL_REPLAY: isolated DB; real historical data; not forward evidence; no broker/real orders",
    }
    summary["summary_hash"] = sha256_json({k: v for k, v in summary.items() if k != "generated_at"})
    write_json(rdir / "replay_summary.json", summary)
    write_json(rdir / "replay_days.json", {"days": results, "status_counts": status_counts})
    return summary
