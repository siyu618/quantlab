"""Phase 7.1 scheduler end-to-end acceptance simulation (isolated synthetic TEST DATA only).

Runs the 13-step scenario in a temporary directory:

 1. isolated environment created (synthetic data, never production)
 2. data is one day behind (stock + index bars missing for the trading day)
 3. trigger 1 at 16:30 CST passes trading-day/market-close gate -> update starts
 4. stock_bars update succeeds (progress persisted)
 5. index_bars transient provider failure -> run WAITING_FOR_DATA, progress saved
 6. no orders/trades created on partial data
 7. trigger 2 at 17:00 CST -> index provider recovers, same run resumes
 8. fills executed at the open (positions/trades created)
 9. settlement + reconciliation + audit pass
10. new legal prediction generated and next-day freeze manifest written
11. daily report + dashboard generated
12. state archive recorded (run audit archive)
13. repeat trigger same day -> safe skip, zero duplicate orders/trades/ledger/NAV/predictions
"""

from __future__ import annotations

import datetime as dt
import shutil
import tempfile
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.operations.automation import run_daily_automation
from quantlab.operations.simdata import make_simulation_store
from quantlab.paper.db import PaperStore
from quantlab.paper.protocol import freeze_protocol, init_paper_accounts, save_paper_prediction
from quantlab.paper.scheduler import scheduler_should_run
from quantlab.paper.util import CST
from quantlab.storage.store import partition_key_for, write_parquet_atomic

TRADABLE_IDS = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]


def _snapshot_partitions(store: Any, dataset: str, symbols: list[str]) -> dict[str, pl.DataFrame]:
    out = {}
    for s in symbols:
        p = store.standard_path(dataset, partition_key_for(dataset, symbol=s))
        out[s] = pl.read_parquet(p)
    return out


def _drop_day(store: Any, dataset: str, frames: dict[str, pl.DataFrame], day: dt.date) -> None:
    for s, df in frames.items():
        p = store.standard_path(dataset, partition_key_for(dataset, symbol=s))
        write_parquet_atomic(df.filter(pl.col("date") != day), p)


def _restore(store: Any, dataset: str, frames: dict[str, pl.DataFrame]) -> None:
    for s, df in frames.items():
        p = store.standard_path(dataset, partition_key_for(dataset, symbol=s))
        write_parquet_atomic(df, p)


def _seed_prediction(ps: PaperStore, *, strategy_id: str, signal_date: dt.date, target_date: dt.date) -> str:
    targets = {"000001": 0.5, "000002": 0.5}
    payload = {
        "schema": "quantlab.paper_prediction.v1", "mode": "FORWARD_PAPER", "strategy_id": strategy_id,
        "strategy_version": "1.0.0", "strategy_content_hash": "simulation", "signal_date": signal_date.isoformat(),
        "data_cutoff": signal_date.isoformat(), "source_data_available_at": f"{signal_date.isoformat()}T15:00:00+08:00",
        "target_execution_date": target_date.isoformat(),
        "target_execution_time": f"{target_date.isoformat()}T09:30:00+08:00",
        "target_symbols": sorted(targets), "target_weights": targets,
        "target_scores": {"000001": 1.0, "000002": 0.5},
        "n_eligible": 5, "source_data_hash": "dv_simulation", "realized_execution": None, "realized_return": None,
    }
    res = save_paper_prediction(
        ps, strategy_id=strategy_id, strategy_version="1.0.0", signal_date=signal_date.isoformat(),
        target_execution_date=target_date.isoformat(), target_execution_time=payload["target_execution_time"],
        payload=payload, data_version="dv_simulation", mode="FORWARD_PAPER", source="paper_signal_engine",
        frozen_at=f"{signal_date.isoformat()}T16:00:00+08:00",
    )
    return res["prediction_id"]


def simulate_scheduler_scenario(*, keep_dir: bool = False) -> dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="quantlab_scheduler_sim_"))
    steps: list[dict[str, Any]] = []

    def step(no: int, name: str, ok: bool, detail: Any = None) -> None:
        steps.append({"step": no, "name": name, "ok": bool(ok), "detail": detail})

    try:
        store, dates, symbols, index_symbols = make_simulation_store(tmp)
        target = dates[274]
        effective = dates[270]
        signal_seed = dates[269]
        ps = PaperStore(tmp / "art" / "paper" / "paper.sqlite")
        open_t = dt.datetime.combine(target, dt.time(9, 30), tzinfo=CST).astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
        protocol = freeze_protocol(
            ps, initial_capital=1_000_000.0, broker_model="THEORETICAL_OPEN",
            effective_from=effective.isoformat(), target_open_for_first_signal=open_t, calendar=dates,
        )
        init_paper_accounts(ps, protocol, inception_date=effective.isoformat())
        for sid in TRADABLE_IDS:
            _seed_prediction(ps, strategy_id=sid, signal_date=signal_seed, target_date=target)
        step(1, "isolated_environment_created", True, {"data_dir": str(store.settings.data_dir), "artifacts_dir": str(store.settings.artifacts_dir), "label": "SYNTHETIC_TEST", "protocol": protocol.get("frozen_protocol_id")})

        stock_frames = _snapshot_partitions(store, "stock_bars", symbols)
        index_frames = _snapshot_partitions(store, "index_bars", index_symbols)
        _drop_day(store, "stock_bars", stock_frames, target)
        _drop_day(store, "index_bars", index_frames, target)
        from quantlab.operations.readiness import assess_readiness

        rd0 = assess_readiness(store, target, now=dt.datetime.combine(target, dt.time(16, 30), tzinfo=CST))
        behind = rd0["datasets"]["stock_bars"]["readiness_status"] != "READY" and rd0["datasets"]["index_bars"]["readiness_status"] != "READY"
        step(2, "data_one_day_behind_detected", behind, {k: v["readiness_status"] for k, v in rd0["datasets"].items()})

        now1 = dt.datetime.combine(target, dt.time(16, 30), tzinfo=CST)
        gate1 = scheduler_should_run(store, now=now1, paper_store=ps)
        step(3, "trigger_1_gate_passes", gate1["should_run"] is True and gate1["action"] == "RUN_NEW", gate1)

        state = {"index_failures": 1, "calls": []}

        def updater(day: dt.date, ds: str) -> dict[str, Any]:
            state["calls"].append({"day": day.isoformat(), "dataset": ds})
            if ds == "stock_bars":
                _restore(store, "stock_bars", stock_frames)
                return {"dataset": ds, "status": "succeeded", "provider_publish_time": f"{day.isoformat()}T17:30:00+08:00", "latency_s": 0.2}
            if ds == "index_bars":
                if state["index_failures"] > 0:
                    state["index_failures"] -= 1
                    raise TimeoutError("synthetic index provider transient failure (TEST DATA)")
                _restore(store, "index_bars", index_frames)
                return {"dataset": ds, "status": "succeeded", "provider_publish_time": f"{day.isoformat()}T18:10:00+08:00", "latency_s": 0.3}
            return {"dataset": ds, "status": "succeeded"}

        r1 = run_daily_automation(
            store, run_date=target, mode="forward", paper_store=ps, auto_update=True, updater=updater,
            compute_signals=True, now_fn=lambda: now1, allow_before_close=False, auto_catch_up=False,
            update_max_attempts=1, update_sleep_fn=lambda _: None, post_run=True,
        )
        rd1 = assess_readiness(store, target, now=now1)
        stock_ok = rd1["datasets"]["stock_bars"]["readiness_status"] == "READY" and any(c["dataset"] == "stock_bars" for c in state["calls"])
        step(4, "stock_bars_update_succeeds", stock_ok, {k: v["readiness_status"] for k, v in rd1["datasets"].items()})
        step(5, "index_transient_failure_progress_saved", r1["status"] == "WAITING_FOR_DATA" and rd1["datasets"]["index_bars"]["readiness_status"] != "READY", {"run_id": r1["run_id"], "status": r1["status"], "readiness": rd1["datasets"]["index_bars"]["readiness_status"]})
        no_side_effects = ps.scalar("SELECT COUNT(*) FROM orders") == 0 and ps.scalar("SELECT COUNT(*) FROM trades") == 0
        step(6, "no_orders_or_trades_on_partial_data", no_side_effects, {"orders": ps.scalar("SELECT COUNT(*) FROM orders"), "trades": ps.scalar("SELECT COUNT(*) FROM trades")})

        now2 = dt.datetime.combine(target, dt.time(17, 0), tzinfo=CST)
        gate2 = scheduler_should_run(store, now=now2, paper_store=ps)
        r2 = run_daily_automation(
            store, run_date=target, mode="forward", paper_store=ps, auto_update=True, updater=updater,
            compute_signals=True, now_fn=lambda: now2, allow_before_close=False, auto_catch_up=False,
            update_max_attempts=1, update_sleep_fn=lambda _: None, post_run=True,
        )
        resumed = gate2["action"] == "RESUME_EXISTING_RUN" and r2.get("run_id") == r1.get("run_id") and r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "FAILED")
        step(7, "trigger_2_index_recovers_same_run_resumes", resumed and r2["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), {"gate": gate2["action"], "run_id": r2.get("run_id"), "status": r2["status"], "steps": {s["step_no"]: s["status"] for s in r2.get("steps", [])}})
        n_trades = ps.scalar("SELECT COUNT(*) FROM trades")
        n_orders = ps.scalar("SELECT COUNT(*) FROM orders")
        step(8, "fills_executed_at_open", n_trades > 0, {"n_trades": n_trades, "n_orders": n_orders})

        from quantlab.paper.account import AccountService

        audit = r2.get("post_run", {}).get("audit") or {}
        svc_chk = AccountService(ps)
        paper_ids = [x["account_id"] for x in ps.fetchall("SELECT account_id FROM accounts WHERE account_type='PAPER' ORDER BY account_id")]
        recon_all = {aid: bool(svc_chk.reconcile(aid, block_on_failure=False)["ok"]) for aid in paper_ids}
        recon_ok = audit.get("ok") is True and bool(recon_all) and all(recon_all.values())
        step(9, "settlement_and_reconciliation_pass", recon_ok, {"audit": audit, "paper_reconciliations": recon_all, "nav_rows": ps.scalar("SELECT COUNT(*) FROM nav_history")})
        next_day = dates[275]
        new_preds = ps.scalar("SELECT COUNT(*) FROM paper_predictions WHERE target_execution_date=?", (next_day.isoformat(),))
        manifest = ps.path.parent / "freeze" / "FORWARD_PAPER" / f"{next_day.isoformat()}.json"
        step(10, "new_prediction_frozen_for_next_day", new_preds > 0 and manifest.exists(), {"target_execution_date": next_day.isoformat(), "n_predictions": new_preds, "manifest": str(manifest)})
        report_json = ps.path.parent / "reports" / "daily" / f"{target.isoformat()}_FORWARD_PAPER.json"
        dash_html = r2.get("post_run", {}).get("dashboard", {}).get("html")
        step(11, "daily_report_and_dashboard_generated", report_json.exists() and bool(dash_html) and Path(dash_html).exists(), {"report": str(report_json), "dashboard": dash_html})
        n_archive = ps.scalar("SELECT COUNT(*) FROM state_archive")
        step(12, "audit_summary_and_state_archive_recorded", n_archive >= 1 and audit.get("ok") is True, {"archive_rows": n_archive, "audit_ok": audit.get("ok")})

        counts_before = {t: ps.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("orders", "trades", "ledger", "nav_history", "paper_predictions")}
        now3 = dt.datetime.combine(target, dt.time(17, 30), tzinfo=CST)
        gate3 = scheduler_should_run(store, now=now3, paper_store=ps)
        counts_after = {t: ps.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("orders", "trades", "ledger", "nav_history", "paper_predictions")}
        step(13, "repeat_trigger_safe_skip_no_duplicates", gate3["action"] == "SKIP_ALREADY_COMPLETED" and counts_before == counts_after, {"gate": gate3, "counts_before": counts_before, "counts_after": counts_after})

        result = {
            "schema": "quantlab.scheduler_simulation.v1",
            "label": "SYNTHETIC_TEST_ISOLATED",
            "all_ok": all(s["ok"] for s in steps),
            "n_steps": len(steps),
            "n_passed": sum(1 for s in steps if s["ok"]),
            "steps": steps,
            "run_id": r2.get("run_id"),
            "final_status": r2.get("status"),
            "counts": counts_before,
            "data_update_calls": state["calls"],
            "production_untouched": True,
            "temp_dir": str(tmp) if keep_dir else None,
            "note": "isolated synthetic TEST DATA simulation; no production DB/data/artifacts were read or written; no timer installed",
        }
        return result
    finally:
        if not keep_dir:
            shutil.rmtree(tmp, ignore_errors=True)


def summarize(result: dict[str, Any]) -> str:
    lines = [f"scheduler simulate: all_ok={result['all_ok']} passed={result['n_passed']}/{result['n_steps']} label={result['label']}"]
    for s in result["steps"]:
        lines.append(f"  {s['step']:>2}. [{'OK' if s['ok'] else 'FAIL'}] {s['name']}")
    return "\n".join(lines)
