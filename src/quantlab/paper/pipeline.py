"""Phase 7.5 resumable 17-step daily trading pipeline (local simulation only).

Modes are strictly isolated:

* ``FORWARD_PAPER`` — uses the production paper DB under ``artifacts/paper/`` and
  reads frozen predictions (imported real forward signals or paper signals);
  never rewrites prediction/history content.
* ``HISTORICAL_REPLAY`` — requires an isolated paper DB path; labelled
  HISTORICAL_REPLAY everywhere; never writes forward records or the production
  paper DB.

Every step records inputs/outputs/status/idempotency key/elapsed/error/gate in
``run_steps``; completed steps are skipped on repeat runs (no duplicate fills,
fees, settlements, returns or predictions).  Waiting states are auto-retried
when the same day/run is invoked again after new data arrives.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from quantlab.forward.observation import evaluate_forward
from quantlab.operations.logs import bind_log_dir, get_logger, log_dir_for, set_current_trace
from quantlab.operations.readiness import (
    REQUIRED_INDEX_SYMBOLS,
    assess_readiness,
    run_incremental_update,
)
from quantlab.paper.account import AccountService
from quantlab.paper.attribution import compute_attribution
from quantlab.paper.broker import BrokerConfig
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.oms import OMS
from quantlab.paper.protocol import default_paper_store, latest_protocol, paper_root
from quantlab.paper.risk import compute_risk, load_rules
from quantlab.paper.signals import (
    ALL_STRATEGY_IDS,
    TRADABLE_STRATEGY_IDS,
    compute_signals_for_date,
    first_signal_date_for_protocol,
    is_rebalance_signal_date,
    protocol_rebalance_config,
)
from quantlab.paper.track_a import compute_track_a
from quantlab.paper.util import (
    D,
    atomic_write_text,
    cst_now,
    dec_str,
    fnum,
    iso_ts,
    sha256_json,
)

STEP_NAMES = [
    "Calendar Check", "Data Availability", "Incremental Update", "Data Quality Audit",
    "Corporate Actions", "Apply Prior Frozen Orders", "Simulate Executions", "Update Positions",
    "Settle Trades", "Mark to Market", "Account Reconciliation", "Evaluate Matured Forward Predictions",
    "Compute New Signals", "Freeze Next-Day Predictions", "Risk Analysis", "Daily Report",
    "Archive State",
]
MODE_FORWARD = "FORWARD_PAPER"
MODE_REPLAY = "HISTORICAL_REPLAY"
MARKET_CLOSE_CHECK = dt.time(15, 5)
STEP_STAGE = {
    1: "daily_run", 2: "data_update", 3: "data_update", 4: "data_update", 5: "account",
    6: "order", 7: "trade", 8: "account", 9: "settlement", 10: "account", 11: "account",
    12: "prediction", 13: "signal", 14: "prediction", 15: "account", 16: "report", 17: "audit",
}


@dataclass
class PipelineConfig:
    broker_model: str = "THEORETICAL_OPEN"
    cash_settlement_days: int = 0
    delisted_haircut: float = 0.0
    max_stale_days_warn: int = 10
    order_expiry_trading_days: int = 5
    initial_capital: float = 1_000_000.0
    auto_update: bool = False  # caller-provided updater used only in FORWARD_PAPER
    compute_signals: bool = True
    required_index_symbols: tuple[str, ...] = REQUIRED_INDEX_SYMBOLS
    allow_before_close: bool = False
    now_fn: Any = None
    update_max_attempts: int = 3
    update_base_delay_s: float = 1.0
    update_max_delay_s: float = 30.0
    update_sleep_fn: Any = None
    reconciliation_timeout_s: float = 30.0


class DailyPipeline:
    def __init__(
        self,
        store: Any,
        *,
        paper_store: PaperStore | None = None,
        mode: str = MODE_FORWARD,
        protocol: dict[str, Any] | None = None,
        config: PipelineConfig | None = None,
        updater: Any = None,
        data: MarketData | None = None,
        forward_db_path: Path | None = None,
    ):
        if mode not in (MODE_FORWARD, MODE_REPLAY):
            raise ValueError(f"invalid pipeline mode {mode!r}")
        default_path = (paper_root(store) / "paper.sqlite").resolve()
        self.store = store
        self.mode = mode
        if paper_store is None:
            if mode == MODE_REPLAY:
                raise ValueError("HISTORICAL_REPLAY requires an isolated paper_store; production DB refused")
            paper_store = default_paper_store(store)
        if mode == MODE_REPLAY and paper_store.path.resolve() == default_path:
            raise ValueError("HISTORICAL_REPLAY must use an isolated paper store, never the production paper DB")
        self.paper_store = paper_store
        self.config = config or PipelineConfig()
        self.protocol = protocol or latest_protocol(paper_store)
        if self.protocol is None:
            raise ValueError("no frozen paper protocol found; freeze/register the protocol first")
        self.data = data or MarketData(store)
        self.data_version = store.compute_data_version(record=False)
        self.updater = updater
        self.forward_db_path = forward_db_path or (Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite")
        self.svc = AccountService(self.paper_store, data_version=self.data_version, cash_settlement_days=self.config.cash_settlement_days)
        self.broker_config = BrokerConfig(model=self.config.broker_model, delisted_haircut=self.config.delisted_haircut)
        self.oms = OMS(self.paper_store, self.svc, self.data, self.broker_config, order_expiry_trading_days=self.config.order_expiry_trading_days)
        self.first_signal_date = first_signal_date_for_protocol(self.protocol, self.data.calendar())
        sched = protocol_rebalance_config(self.protocol)
        self.schedule_frequency = sched["frequency"]
        self.schedule_every_n = sched["every_n"]
        self.custom_rebalance_dates = sched["custom_dates"]
        self.log = get_logger("daily_pipeline")

    # ------------------------------------------------------------------ helpers
    def _run_id(self, run_date: str) -> str:
        return f"day_{self.mode.lower()}_{run_date.replace('-', '')}"

    def _config_hash(self) -> str:
        cfg = {k: v for k, v in self.config.__dict__.items() if not callable(v) and not isinstance(v, (list, dict))}
        return sha256_json({
            "mode": self.mode, "config": cfg,
            "protocol": self.protocol.get("content_hash"),
        })

    def _now_cst(self) -> dt.datetime:
        if callable(self.config.now_fn):
            val = self.config.now_fn()
            if isinstance(val, dt.datetime):
                return val.astimezone(dt.timezone(dt.timedelta(hours=8))) if val.tzinfo else val.replace(tzinfo=dt.timezone(dt.timedelta(hours=8)))
        return cst_now()

    def _market_time_check(self, day: dt.date) -> dict[str, Any]:
        now_cst = self._now_cst()
        is_today = day == now_cst.date()
        after_close = now_cst.time() >= MARKET_CLOSE_CHECK
        return {
            "now_cst": now_cst.isoformat(),
            "run_date": day.isoformat(),
            "is_today_cst": is_today,
            "market_close_cst": f"{day.isoformat()}T15:00:00+08:00",
            "after_data_check_time_cst": after_close,
            "before_close_blocked": bool(is_today and not after_close and not self.config.allow_before_close and self.mode == MODE_FORWARD),
            "note": "exchange closes at 15:00 CST; data publication usually occurs later in the evening",
        }

    def _open_run_records(self, day: dt.date, calendar: list[dt.date]) -> dict[str, Any]:
        rows = self.paper_store.fetchall("SELECT run_id, run_date, status FROM daily_runs WHERE mode=? ORDER BY run_date", (self.mode,))
        completed = {"COMPLETED", "COMPLETED_WITH_WARNINGS", "NO_TRADING_DAY"}
        unfinished = [r for r in rows if r["status"] not in completed and str(r["run_date"]) <= day.isoformat()]
        last_ok = None
        for r in rows:
            if r["status"] in completed and r["run_date"] <= day.isoformat():
                last_ok = dt.date.fromisoformat(str(r["run_date"])[:10])
        if last_ok is not None:
            start_after = last_ok
        else:
            eff = self.protocol.get("effective_from")
            base = dt.date.fromisoformat(str(eff)[:10]) if eff else day
            start_after = base - dt.timedelta(days=1)
        missed = [d.isoformat() for d in calendar if start_after < d < day]
        return {"unfinished_runs": unfinished, "last_completed_run_date": last_ok.isoformat() if last_ok else None, "missing_trading_days": missed}

    def _readiness(self, day: dt.date) -> dict[str, Any]:
        return assess_readiness(
            self.store, day, now=self._now_cst(), required_index_symbols=tuple(self.config.required_index_symbols),
            data_version=self.data_version,
        )

    def _core_ready(self, readiness: dict[str, Any]) -> bool:
        # Gate decision is identical to the readiness layer status: stock_bars must be READY
        # (the evidence-based isolated non-trading candidate rule inside assess_stock_bars is the
        # only allowance; unexplained PARTIAL data never trades regardless of coverage ratio).
        ds = readiness.get("datasets", {})
        return all(ds.get(k, {}).get("readiness_status") == "READY" for k in ("stock_bars", "index_bars", "trade_calendar"))


    def _dataset_freshness(self) -> dict[str, Any]:
        if getattr(self, "_freshness_cache", None) is not None:
            return dict(self._freshness_cache)
        out: dict[str, Any] = {}
        latest = self.data.latest_dates()
        for ds in ("stock_bars", "index_bars", "trade_calendar", "stock_dividends", "adj_factors", "suspensions", "st_status", "delistings"):
            mtime = None
            try:
                files = self.store.dataset_files(ds)
                if files:
                    mtime = iso_ts(dt.datetime.fromtimestamp(max(f.stat().st_mtime for f in files), tz=dt.UTC))
            except Exception:  # noqa: BLE001
                mtime = None
            out[ds] = {
                "latest_date": latest.get(ds),
                "last_file_mtime_utc": mtime,
                "status": "PRESENT" if (latest.get(ds) or mtime) else "MISSING",
            }
        self._freshness_cache = dict(out)
        return out

    def _insert_or_get_run(self, run_date: str) -> dict[str, Any]:
        run_id = self._run_id(run_date)
        now = iso_ts()
        with self.paper_store.transaction() as con:
            row = con.execute("SELECT * FROM daily_runs WHERE run_id=?", (run_id,)).fetchone()
            if row is None:
                con.execute(
                    """INSERT INTO daily_runs (run_id, run_date, mode, status, started_at, config_hash, data_version, meta_json)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (run_id, run_date, self.mode, "RUNNING", now, self._config_hash(), self.data_version, json.dumps({"protocol": self.protocol.get("frozen_protocol_id")})),
                )
            for i, name in enumerate(STEP_NAMES, start=1):
                ex = con.execute("SELECT 1 FROM run_steps WHERE run_id=? AND step_no=?", (run_id, i)).fetchone()
                if ex is None:
                    con.execute(
                        """INSERT INTO run_steps (run_id, step_no, step_name, status, idempotency_key, retry_count, gate_ok)
                           VALUES (?,?,?,'PENDING',?,0,1)""",
                        (run_id, i, name, hashlib.sha256(f"{run_id}|{i}|{name}".encode()).hexdigest()[:16]),
                    )
        return self.paper_store.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (run_id,))

    def _step_row(self, run_id: str, no: int) -> dict[str, Any]:
        return self.paper_store.fetchone("SELECT * FROM run_steps WHERE run_id=? AND step_no=?", (run_id, no))

    def _execute_step(self, run_id: str, no: int, fn: Any, rc: dict[str, Any]) -> dict[str, Any]:
        row = self._step_row(run_id, no)
        done_states = ("COMPLETED", "COMPLETED_WITH_WARNINGS", "SKIPPED", "SKIPPED_DATA_PRESENT", "NO_TRADING_DAY", "SKIPPED_NOT_REBALANCE_DAY")
        if row["status"] in done_states:
            return {"status": "already_completed", "step_no": no, "previous_status": row["status"], "gate": True, "outputs": json.loads(row["outputs_json"] or "{}")}
        started = time.monotonic()
        ts = iso_ts()
        with self.paper_store.transaction() as con:
            con.execute(
                "UPDATE run_steps SET status='RUNNING', started_at=?, retry_count=retry_count+1 WHERE run_id=? AND step_no=?",
                (ts, run_id, no),
            )
        try:
            out = fn(rc) or {}
            status = out.get("status", "COMPLETED")
            gate = bool(out.get("gate", True))
            error_code = out.get("error_code")
            reason = out.get("reason")
        except Exception as exc:  # noqa: BLE001
            out = {"error": f"{type(exc).__name__}: {exc}"}
            status, gate, error_code, reason = "FAILED", False, type(exc).__name__, str(exc)
        elapsed = round(time.monotonic() - started, 4)
        outputs = {k: v for k, v in out.items() if k not in ("status", "gate", "error_code", "reason")}
        with self.paper_store.transaction() as con:
            con.execute(
                """UPDATE run_steps SET status=?, finished_at=?, elapsed_s=?, error_code=?, reason=?, gate_ok=?,
                   inputs_json=?, outputs_json=? WHERE run_id=? AND step_no=?""",
                (
                    status, iso_ts(), elapsed, error_code, reason, 1 if gate else 0,
                    json.dumps(rc.get("step_inputs", {}).get(no, {}), ensure_ascii=False, sort_keys=True, default=str),
                    json.dumps(outputs, ensure_ascii=False, sort_keys=True, default=str),
                    run_id, no,
                ),
            )
        return {"status": status, "gate": gate, "error_code": error_code, "reason": reason, "elapsed_s": elapsed, "outputs": outputs}

    # ------------------------------------------------------------------ public API
    def plan(self, run_date: str = "auto") -> dict[str, Any]:
        day = self._resolve_date(run_date)
        calendar = self.data.calendar()
        is_td = day in set(calendar)
        prev_day = self.data.prev_trading_day(day)
        next_day = self.data.next_trading_day(day)
        latest = self.data.latest_dates()
        accounts = self.paper_store.fetchall("SELECT account_id, strategy_id, status, inception_date, last_rebalance_signal_date, rebalance_frequency, rebalance_every_n FROM accounts ORDER BY account_id")
        due_accounts = []
        if is_td and prev_day:
            for a in accounts:
                if a["status"] in ("ACTIVE", "PENDING_START"):
                    every_n = int(a.get("rebalance_every_n") or self.schedule_every_n)
                    freq = a.get("rebalance_frequency") or self.schedule_frequency
                    if is_rebalance_signal_date(prev_day, self.first_signal_date, calendar, frequency=freq, every_n=every_n, custom_dates=self.custom_rebalance_dates):
                        due_accounts.append(a["account_id"])
        readiness = self._readiness(day)
        run_records = self._open_run_records(day, calendar)
        mkt = self._market_time_check(day)
        return {
            "schema": "quantlab.paper_daily_plan.v1",
            "mode": self.mode,
            "run_date": day.isoformat(),
            "is_trading_day": is_td,
            "previous_trading_day": prev_day.isoformat() if prev_day else None,
            "next_trading_day": next_day.isoformat() if next_day else None,
            "timezone": "Asia/Shanghai (CST)",
            "data_latest": {k: latest.get(k) for k in ("stock_bars", "index_bars", "trade_calendar")},
            "data_ready_for_date": self._core_ready(readiness),
            "readiness": readiness,
            "market_time_check": mkt,
            "missing_trading_days": run_records["missing_trading_days"],
            "unfinished_runs": run_records["unfinished_runs"],
            "last_completed_run_date": run_records["last_completed_run_date"],
            "auto_update": bool(self.config.auto_update and self.updater is not None),
            "rebalance_signal_date": prev_day.isoformat() if prev_day and is_rebalance_signal_date(prev_day, self.first_signal_date, calendar, frequency=self.schedule_frequency, every_n=self.schedule_every_n, custom_dates=self.custom_rebalance_dates) else None,
            "rebalance_frequency": {"frequency": self.schedule_frequency, "every_n": self.schedule_every_n, "custom_dates": self.custom_rebalance_dates},
            "due_accounts": due_accounts,
            "accounts": accounts,
            "steps": [{"step_no": i, "step_name": n} for i, n in enumerate(STEP_NAMES, start=1)],
            "dry_run": True,
        }

    def _resolve_date(self, run_date: str | dt.date | None) -> dt.date:
        if run_date is None or str(run_date) == "auto":
            return cst_now().date()
        if isinstance(run_date, dt.date):
            return run_date
        return dt.date.fromisoformat(str(run_date)[:10])

    def run(
        self,
        *,
        run_date: str | dt.date = "auto",
        dry_run: bool = False,
        resume: bool = False,
        catch_up: bool = False,
        catch_up_from: str | None = None,
    ) -> dict[str, Any]:
        day = self._resolve_date(run_date)
        if dry_run:
            return {"status": "DRY_RUN", "plan": self.plan(day.isoformat())}
        if catch_up:
            days = self._missed_days(day, catch_up_from)
            results = []
            for d in days:
                results.append(self._run_one(d))
            if not results:
                return {"status": "NO_MISSED_DAYS", "run_date": day.isoformat(), "results": []}
            return {"status": "CATCH_UP_DONE", "dates": [d.isoformat() for d in days], "results": results}
        return self._run_one(day)

    def _missed_days(self, target_day: dt.date, from_date: str | None) -> list[dt.date]:
        calendar = self.data.calendar()
        rows = self.paper_store.fetchall(
            "SELECT run_date FROM daily_runs WHERE mode=? AND status IN ('COMPLETED','COMPLETED_WITH_WARNINGS') ORDER BY run_date DESC LIMIT 1",
            (self.mode,),
        )
        if from_date:
            start_after = dt.date.fromisoformat(from_date) - dt.timedelta(days=1)
        elif rows:
            start_after = dt.date.fromisoformat(rows[0]["run_date"])
        else:
            inc = self.protocol.get("effective_from")
            start_after = dt.date.fromisoformat(inc) - dt.timedelta(days=1) if inc else target_day - dt.timedelta(days=1)
        return [d for d in calendar if start_after < d <= target_day]

    def _run_one(self, day: dt.date) -> dict[str, Any]:
        day_s = day.isoformat()
        run = self._insert_or_get_run(day_s)
        run_id = run["run_id"]
        calendar = self.data.calendar()
        prev_day = self.data.prev_trading_day(day)
        next_day = self.data.next_trading_day(day)
        trace_id = f"tr_{run_id}"
        set_current_trace(trace_id)
        bind_log_dir(log_dir_for(self.store))
        rc: dict[str, Any] = {
            "run_id": run_id, "run_date": day, "run_date_s": day_s, "mode": self.mode,
            "calendar": calendar, "prev_day": prev_day, "next_day": next_day,
            "processing_time": iso_ts(), "step_inputs": {},
            "now_cst": self._now_cst(), "trace_id": trace_id,
        }
        self.log.info("run_started", trace_id=trace_id, run_id=run_id, run_date=day_s, mode=self.mode, stage="daily_run")
        outputs: dict[int, Any] = {}
        gate_closed = False
        final_status = "COMPLETED"
        step_fns = [
            self._step1_calendar, self._step2_data_availability, self._step3_incremental_update,
            self._step4_data_quality, self._step5_corporate_actions, self._step6_apply_frozen_orders,
            self._step7_executions, self._step8_positions, self._step9_settle_trades,
            self._step10_mark_to_market, self._step11_reconcile, self._step12_eval_forward,
            self._step13_compute_signals, self._step14_freeze_next_day, self._step15_risk,
            self._step16_daily_report, self._step17_archive,
        ]
        for no, fn in enumerate(step_fns, start=1):
            if gate_closed:
                with self.paper_store.transaction() as con:
                    r = self._step_row(run_id, no)
                    if r["status"] == "PENDING":
                        con.execute(
                            "UPDATE run_steps SET status='SKIPPED_GATE_CLOSED', reason='previous step gate closed' WHERE run_id=? AND step_no=?",
                            (run_id, no),
                        )
                outputs[no] = {"status": "SKIPPED_GATE_CLOSED"}
                continue
            res = self._execute_step(run_id, no, fn, rc)
            outputs[no] = res
            if res.get("status") != "already_completed":
                self.log.info(
                    "step_finished", trace_id=trace_id, run_id=run_id, run_date=day_s,
                    step_no=no, step_name=STEP_NAMES[no - 1], status=res.get("status"),
                    gate=res.get("gate"), error_code=res.get("error_code"), reason=res.get("reason"),
                    elapsed_s=res.get("elapsed_s"),
                    stage=(res.get("outputs") or {}).get("stage") or STEP_STAGE.get(no, "daily_run"),
                )
            if res["status"] == "already_completed":
                res_out = res.get("outputs") or {}
                if res_out.get("status") == "NO_TRADING_DAY":
                    final_status = "NO_TRADING_DAY"
                    gate_closed = True
                    # steps after calendar check were skipped historically or pending; close gate
                    continue
                continue
            if not res.get("gate", True):
                gate_closed = True
                st = res["status"]
                if st == "NO_TRADING_DAY":
                    final_status = "NO_TRADING_DAY"
                elif st.startswith("WAITING") or st == "PARTIALLY_EVALUATED":
                    final_status = st
                elif st == "FAILED":
                    final_status = "FAILED"
                else:
                    final_status = st
        # determine final status from step states
        steps = self.paper_store.fetchall("SELECT * FROM run_steps WHERE run_id=? ORDER BY step_no", (run_id,))
        statuses = [s["status"] for s in steps]
        if any(st in ("FAILED", "COMPLETED_WITH_ERRORS") for st in statuses) and final_status == "COMPLETED":
            final_status = "COMPLETED_WITH_ERRORS"
        if any(s == "COMPLETED_WITH_WARNINGS" for s in statuses) and final_status == "COMPLETED":
            final_status = "COMPLETED_WITH_WARNINGS"
        last_wait = [s for s in steps if s["status"] in ("WAITING_FOR_DATA", "WAITING_FOR_MARKET_CLOSE", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT", "PARTIALLY_EVALUATED")]
        if final_status not in ("NO_TRADING_DAY", "FAILED") and last_wait:
            final_status = last_wait[-1]["status"]
        with self.paper_store.transaction() as con:
            con.execute(
                "UPDATE daily_runs SET status=?, finished_at=?, data_version=?, meta_json=? WHERE run_id=?",
                (
                    final_status, iso_ts(), self.data_version,
                    json.dumps({
                        "n_steps_completed": sum(1 for s in statuses if s in ("COMPLETED", "COMPLETED_WITH_WARNINGS", "SKIPPED", "SKIPPED_DATA_PRESENT", "SKIPPED_NOT_REBALANCE_DAY")),
                        "data_version": self.data_version, "protocol": self.protocol.get("frozen_protocol_id"),
                    }, default=str),
                    run_id,
                ),
            )
        accounts = self.paper_store.fetchall("SELECT account_id, strategy_id, status, total_equity, nav, daily_pnl, available_cash, market_value FROM accounts ORDER BY account_id")
        self.log.info("run_finished", trace_id=trace_id, run_id=run_id, run_date=day_s, status=final_status, stage="daily_run")
        set_current_trace(None)
        return {
            "schema": "quantlab.paper_daily_run.v1",
            "run_id": run_id,
            "trace_id": trace_id,
            "run_date": day_s,
            "mode": self.mode,
            "status": final_status,
            "data_version": self.data_version,
            "processing_time_utc": iso_ts(),
            "market_time_note": "trading_date is historical market time; processing_time_utc is real processing time" if self.mode == MODE_REPLAY else "real-time local simulation",
            "steps": [
                {"step_no": s["step_no"], "step_name": s["step_name"], "status": s["status"], "reason": s["reason"], "elapsed_s": s["elapsed_s"], "retry_count": s["retry_count"], "error_code": s["error_code"], "gate_ok": bool(s["gate_ok"])}
                for s in steps
            ],
            "accounts": accounts,
        }

    # ------------------------------------------------------------------ steps
    def _step1_calendar(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        calendar = rc["calendar"]
        now_cst = self._now_cst()
        rc["now_cst"] = now_cst
        rc["trace_id"] = rc.get("trace_id") or f"tr_{rc['run_id']}"
        if not calendar:
            return {"status": "FAILED", "gate": False, "error_code": "NO_CALENDAR", "reason": "trade_calendar is empty"}
        if day not in set(calendar):
            return {
                "status": "NO_TRADING_DAY", "gate": False,
                "reason": f"{day.isoformat()} is not in trade_calendar (weekend/holiday/missing calendar date)",
                "trading_date": day.isoformat(), "timezone": "Asia/Shanghai (CST)",
                "processing_time_utc": rc["processing_time"],
                "next_trading_day": (rc["next_day"].isoformat() if rc["next_day"] else None),
                "market_time_check": self._market_time_check(day),
            }
        mkt = self._market_time_check(day)
        records = self._open_run_records(day, calendar)
        base = {
            "trading_date": day.isoformat(),
            "previous_trading_day": rc["prev_day"].isoformat() if rc["prev_day"] else None,
            "next_trading_day": rc["next_day"].isoformat() if rc["next_day"] else None,
            "timezone": "Asia/Shanghai (CST)", "weekday": day.strftime("%A"),
            "processing_time_utc": rc["processing_time"],
            "market_time_check": mkt,
            "missing_trading_days": records["missing_trading_days"],
            "unfinished_runs": records["unfinished_runs"],
            "last_completed_run_date": records["last_completed_run_date"],
            "stage": "daily_run",
        }
        if mkt["before_close_blocked"]:
            return {
                "status": "WAITING_FOR_MARKET_CLOSE", "gate": False,
                "reason": f"current CST time {now_cst.isoformat()} is before the 15:05 CST market-close data check; re-run after market close",
                "retryable": True, **base,
            }
        return {"status": "COMPLETED", "gate": True, **base}

    def _step2_data_availability(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        latest = self.data.latest_dates()
        stock_latest = latest.get("stock_bars")
        index_latest = latest.get("index_bars")
        fresh = {
            "stock_bars": bool(stock_latest and stock_latest >= day.isoformat()),
            "index_bars": bool(index_latest and index_latest >= day.isoformat()),
        }
        freshness = self._dataset_freshness()
        readiness = self._readiness(day)
        ready = all(fresh.values()) and self._core_ready(readiness)
        common = {
            "latest_dates": latest, "fresh": fresh, "dataset_freshness": freshness,
            "readiness": readiness,
            "exchange_close_time_cst": f"{day.isoformat()}T15:00:00+08:00",
            "availability_note": "exchange close is NOT local publication time; warehouse readiness is checked per dataset",
            "stage": "data_update",
        }
        if ready:
            return {"status": "COMPLETED", "gate": True, **common}
        missing = [k for k, v in fresh.items() if not v]
        ds_status = {k: v.get("readiness_status") for k, v in readiness.get("datasets", {}).items()}
        if self.mode == MODE_FORWARD and self.config.auto_update and self.updater is not None:
            return {
                "status": "NEEDS_UPDATE", "gate": True, "retryable": True,
                "reason": f"data not yet ready for {day.isoformat()}: stale={missing} readiness={ds_status}; auto update will run",
                **common,
            }
        return {
            "status": "WAITING_FOR_DATA", "gate": False, "retryable": True,
            "reason": f"required data not yet available for {day.isoformat()}: {missing}; stock_latest={stock_latest}, index_latest={index_latest}; readiness={ds_status}",
            **common,
        }

    def _step3_incremental_update(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        day_s = day.isoformat()
        if self.mode == MODE_REPLAY:
            return {"status": "SKIPPED", "gate": True, "reason": "HISTORICAL_REPLAY uses existing warehouse snapshot; no network update"}
        readiness = self._readiness(day)
        core_ready = self._core_ready(readiness)
        ds = readiness["datasets"]
        ca_status = ds.get("corporate_actions", {}).get("readiness_status")
        if core_ready and ca_status in (None, "READY"):
            return {"status": "SKIPPED_DATA_PRESENT", "gate": True, "reason": "required datasets ready; no update needed", "readiness": readiness, "stage": "data_update"}
        if not self.config.auto_update or self.updater is None:
            if core_ready:
                return {
                    "status": "SKIPPED_DATA_PRESENT", "gate": True,
                    "reason": "core datasets ready; corporate_actions not ready and auto update disabled",
                    "corporate_actions_status": ca_status, "readiness": readiness, "stage": "data_update",
                }
            return {
                "status": "WAITING_FOR_DATA", "gate": False, "retryable": True,
                "reason": "data missing for run date and auto update disabled; run `quantlab data update` manually or enable auto-update",
                "readiness": readiness, "stage": "data_update",
            }
        needed: list[str] = []
        if not core_ready:
            if ds["stock_bars"]["readiness_status"] != "READY":
                needed.append("stock_bars")
            if ds["index_bars"]["readiness_status"] != "READY":
                needed.append("index_bars")
            # refresh reference snapshots and suspension/status evidence alongside market data
            needed.extend(["reference", "status_snapshot"])
        if ca_status not in (None, "READY"):
            needed.append("corporate_actions")
        if not needed:
            needed = ["stock_bars", "index_bars", "reference", "status_snapshot"]
        seen: set[str] = set()
        needed = [x for x in needed if not (x in seen or seen.add(x))]
        updater = self.updater

        def _up(d: dt.date, dataset: str) -> Any:
            return _invoke_updater(updater, d, dataset)

        update_result = run_incremental_update(
            self.store, day, _up, datasets=tuple(needed), max_attempts=self.config.update_max_attempts,
            base_delay_s=self.config.update_base_delay_s, max_delay_s=self.config.update_max_delay_s,
            sleep_fn=self.config.update_sleep_fn,
        )
        # refresh in-memory data and data version after incremental writes
        self.data.reset_caches()
        self._freshness_cache = None
        self.data_version = self.store.compute_data_version(record=False)
        self.svc.data_version = self.data_version
        readiness_after = self._readiness(day)
        core_after = self._core_ready(readiness_after)
        ca_after = readiness_after.get("datasets", {}).get("corporate_actions", {}).get("readiness_status")
        if core_after:
            warnings = []
            if not update_result.get("all_ok"):
                warnings.append("some update datasets failed: " + ", ".join(k for k, v in update_result.get("datasets", {}).items() if not v.get("ok")))
            if ca_after not in (None, "READY"):
                warnings.append(f"corporate_actions readiness={ca_after} (missing adj factors understate value; core trading proceeds)")
            return {
                "status": "COMPLETED_WITH_WARNINGS" if warnings else "COMPLETED", "gate": True,
                "updated_datasets": needed, "update_result": update_result, "readiness": readiness_after,
                "data_version": self.data_version, "warnings": warnings, "stage": "data_update",
            }
        non_retryable = any(
            a.get("retryable") is False and a.get("status") == "failed"
            for dsv in update_result.get("datasets", {}).values() for a in dsv.get("attempts", [])
        )
        after_status = {k: v.get("readiness_status") for k, v in readiness_after.get("datasets", {}).items()}
        if non_retryable and not update_result.get("all_ok"):
            return {
                "status": "FAILED", "gate": False, "retryable": False, "error_code": "NON_RETRYABLE_UPDATE_ERROR",
                "reason": "incremental update failed with a non-retryable error",
                "update_result": update_result, "readiness": readiness_after, "stage": "data_update",
            }
        return {
            "status": "WAITING_FOR_DATA", "gate": False, "retryable": True,
            "reason": f"incremental update progressed but data still not ready for {day_s}: {after_status}; progress saved, retry resumes remaining datasets",
            "updated_datasets": needed, "update_result": update_result,
            "readiness": readiness_after, "data_version": self.data_version, "stage": "data_update",
        }

    def _step4_data_quality(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        import polars as pl

        bars = self.data.stock_day(day)
        issues: list[str] = []
        n = len(bars)
        if n == 0:
            return {"status": "WAITING_FOR_DATA", "gate": False, "reason": f"stock_bars has no rows for {day.isoformat()}"}
        nonpos = sum(1 for r in bars.values() if not (fnum(r.get("open")) > 0 and fnum(r.get("close")) > 0))
        if nonpos:
            issues.append(f"{nonpos} rows with non-positive open/close")
        zero_vol = sum(1 for r in bars.values() if fnum(r.get("volume")) <= 0)
        if zero_vol:
            issues.append(f"{zero_vol} stocks with zero volume (suspended/no-trade)")
        idx = self.data.index_day(day)
        for sym in ("000300", "000905", "000852", "932000"):
            if sym not in idx:
                issues.append(f"index {sym} bar missing on {day.isoformat()}")
        if "000905" not in idx:
            return {"status": "WAITING_FOR_DATA", "gate": False, "reason": f"benchmark index 000905 bar missing for {day.isoformat()}"}
        # explicit readiness warnings (never silent): isolated non-trading candidates are reported
        # by readiness READY status but still warned here; corporate_actions gaps are explicit.
        rd = self._readiness(day)
        sb_extra = rd.get("datasets", {}).get("stock_bars", {}).get("extra", {})
        n_nt = int(sb_extra.get("non_trading_candidate_count", len(sb_extra.get("non_trading_candidate_symbols") or [])))
        if n_nt:
            issues.append(f"{n_nt} recently-traded symbols absent on {day.isoformat()} (isolated non-trading candidates reported by readiness READY; status unknown)")
        ca_status = rd.get("datasets", {}).get("corporate_actions", {}).get("readiness_status")
        if ca_status not in (None, "READY"):
            issues.append(f"corporate_actions readiness={ca_status} (missing adj factors understate value)")
        # duplicate check via cached frame if loaded
        dup_count = 0
        try:
            full = self.data._bars
            if full is not None:
                d = full.filter(pl.col("date") == day)
                dup_count = int(d.height - d.unique(subset=["symbol", "date"]).height)
        except Exception:  # noqa: BLE001
            pass
        if dup_count:
            issues.append(f"{dup_count} duplicate (symbol,date) rows")
        status = "COMPLETED_WITH_WARNINGS" if issues else "COMPLETED"
        return {"status": status, "gate": True, "n_stock_bars": n, "n_indices": len(idx), "issues": issues, "anomaly_count": len(issues)}

    def _paper_accounts(self) -> list[dict[str, Any]]:
        return self.paper_store.fetchall("SELECT * FROM accounts WHERE account_type='PAPER' ORDER BY account_id")

    def _benchmark_accounts(self) -> list[dict[str, Any]]:
        return self.paper_store.fetchall("SELECT * FROM accounts WHERE account_type='BENCHMARK_THEORETICAL' ORDER BY account_id")

    def _step5_corporate_actions(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        results = []
        dividends = self.data.dividends_on(day)
        by_sym: dict[str, dict[str, float]] = {}
        for dv in dividends:
            s = str(dv.get("symbol"))
            by_sym[s] = {
                "cash": fnum(dv.get("cash_dividend_per_share")),
                "bonus": fnum(dv.get("bonus_shares_per_share")),
                "transfer": fnum(dv.get("transfer_shares_per_share")),
            }
        for acc in self._paper_accounts():
            aid = acc["account_id"]
            inc = acc.get("inception_date")
            if inc and day.isoformat() < inc:
                continue
            acc_full = self.svc.get_account(aid)
            if acc_full["status"] == "RECONCILIATION_BLOCKED":
                results.append({"account_id": aid, "status": "blocked_reconciliation", "corporate_actions_applied": []})
                continue
            svc_res = self.svc.start_new_day(aid, day)
            # settle prior T+1 cash before order generation/execution (default days=0 = same-day trading cash)
            settled = self.svc.settle_cash(aid, day.isoformat())
            applied = []
            for pos in self.svc.positions(aid):
                sym = pos["symbol"]
                ce = by_sym.get(sym)
                if not ce:
                    continue
                before_qty = int(pos["total_quantity"])
                if ce["cash"] > 0:
                    ev = self.svc.apply_dividend(aid, sym, day, ce["cash"], tax_rate=self.broker_config.dividend_tax_rate)
                    if ev is not None:
                        applied.append({"symbol": sym, "type": "cash_dividend", "shares": before_qty, "cash_per_share": ce["cash"], "event_id": ev["event_id"]})
                if ce["bonus"] + ce["transfer"] > 0:
                    ev = self.svc.apply_bonus(aid, sym, day, ce["bonus"], ce["transfer"])
                    if ev is not None:
                        applied.append({"symbol": sym, "type": "bonus_transfer", "shares_before": before_qty, "added": int(ev["quantity"]), "event_id": ev["event_id"]})
            results.append({"account_id": aid, "day_start": svc_res.get("status"), "cash_settled": settled, "corporate_actions_applied": applied})
        return {"status": "COMPLETED", "gate": True, "accounts": results}

    def _step6_apply_frozen_orders(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        day_s = day.isoformat()
        prev_day = rc["prev_day"]
        results = []
        anomalies: list[str] = []
        for acc in self._paper_accounts():
            aid = acc["account_id"]
            inc = acc.get("inception_date")
            if inc and day_s < inc:
                results.append({"account_id": aid, "status": "before_inception"})
                continue
            acc_full = self.svc.get_account(aid)
            if acc_full["status"] == "RECONCILIATION_BLOCKED":
                results.append({"account_id": aid, "status": "blocked_reconciliation"})
                anomalies.append(f"{aid} reconciliation blocked: no new orders")
                continue
            if acc_full["status"] == "PENDING_START":
                self.svc.start_new_day(aid, day)
                acc_full = self.svc.get_account(aid)
            strategy_id = acc_full["strategy_id"]
            strategy_version = acc_full["strategy_version"]
            N = int(acc_full.get("rebalance_every_n") or self.schedule_every_n)
            freq = acc_full.get("rebalance_frequency") or self.schedule_frequency
            due = is_rebalance_signal_date(prev_day, self.first_signal_date, rc["calendar"], frequency=freq, every_n=N, custom_dates=self.custom_rebalance_dates) if prev_day else False
            if self.mode == MODE_FORWARD:
                pred = self.paper_store.fetchone(
                    """SELECT * FROM paper_predictions WHERE strategy_id=? AND strategy_version=?
                       AND target_execution_date=? AND mode IN ('FORWARD_PAPER','FORWARD_PAPER_IMPORTED_READONLY')
                       ORDER BY frozen_at DESC LIMIT 1""",
                    (strategy_id, strategy_version, day_s),
                )
            else:
                pred = self.paper_store.fetchone(
                    """SELECT * FROM paper_predictions WHERE strategy_id=? AND strategy_version=?
                       AND target_execution_date=? AND mode=? ORDER BY frozen_at DESC LIMIT 1""",
                    (strategy_id, strategy_version, day_s, self.mode),
                )
            if pred is not None:
                payload = json.loads(pred["payload_json"])
                # Authenticity/continuous-eligibility gate for FORWARD_PAPER (replay is labelled HISTORICAL_REPLAY)
                if self.mode == MODE_FORWARD:
                    if pred["source"] == "forward_ledger" and pred.get("source_observation_id"):
                        link = self.paper_store.fetchone(
                            "SELECT continuous_eligible, classification FROM protocol_links WHERE observation_id=?",
                            (pred["source_observation_id"],),
                        )
                        if link is None or not int(link["continuous_eligible"]):
                            results.append({"account_id": aid, "status": "NOT_CONTINUOUS_ELIGIBLE_A_ONLY", "prediction_id": pred["prediction_id"]})
                            continue
                    frozen_dt = None
                    try:
                        frozen_dt = dt.datetime.fromisoformat(str(pred["frozen_at"]).replace("Z", "+00:00"))
                    except Exception:  # noqa: BLE001
                        frozen_dt = None
                    open_dt = None
                    try:
                        open_dt = dt.datetime.fromisoformat(str(pred["target_execution_time"]).replace("Z", "+00:00"))
                    except Exception:  # noqa: BLE001
                        open_dt = None
                    if frozen_dt is None or open_dt is None or frozen_dt.astimezone(dt.UTC) >= open_dt.astimezone(dt.UTC):
                        results.append({
                            "account_id": aid, "status": "LATE_PREDICTION_NOT_TRADED",
                            "prediction_id": pred["prediction_id"], "source": pred["source"],
                            "reason": "prediction frozen_at is not strictly before target open; late/backfilled prediction is not traded in continuous account",
                        })
                        anomalies.append(f"{aid} LATE_PREDICTION_NOT_TRADED: prediction {pred['prediction_id']} frozen_at={pred['frozen_at']} >= target open")
                        continue
                targets = {str(k): fnum(v) for k, v in (payload.get("target_weights") or {}).items()}
                if not targets:
                    results.append({"account_id": aid, "status": "prediction_has_no_weights", "prediction_id": pred["prediction_id"]})
                    continue
                cancelled = self.oms.cancel_open_orders(
                    aid, trading_date=day_s, reason="superseded_by_new_target", keep_prediction_id=pred["prediction_id"]
                )
                symbol_list = sorted(set(targets) | {p["symbol"] for p in self.svc.positions(aid)})
                ref_bars = self.data.stock_day(dt.date.fromisoformat(pred["signal_date"][:10]), symbol_list)
                ref_prices = {s: fnum(b.get("close")) for s, b in ref_bars.items() if fnum(b.get("close")) > 0}
                prev_equity = self.paper_store.scalar(
                    "SELECT total_equity FROM nav_history WHERE account_id=? AND trading_date<? ORDER BY trading_date DESC LIMIT 1",
                    (aid, day_s),
                )
                res = self.oms.apply_targets(
                    account_id=aid, targets=targets, signal_date=pred["signal_date"], target_date=day_s,
                    prediction_id=pred["prediction_id"], reference_prices=ref_prices,
                    source_signal=f"{self.mode}:{pred['source']}",
                    equity_override=(fnum(prev_equity) if prev_equity is not None else None),
                )
                results.append({
                    "account_id": aid, "status": res["status"], "prediction_id": pred["prediction_id"],
                    "source": pred["source"], "n_orders": res["n_orders"], "cancelled_open_orders": len(cancelled),
                    "target_hash": res.get("target_hash"), "due": due,
                })
            elif due:
                results.append({"account_id": aid, "status": "MISSED_SIGNAL", "due_signal_date": prev_day.isoformat() if prev_day else None})
                anomalies.append(f"{aid} MISSED_SIGNAL: no frozen prediction for due target {day_s}")
            else:
                results.append({"account_id": aid, "status": "carry_no_signal_due", "due": False})
        status = "COMPLETED_WITH_WARNINGS" if anomalies else "COMPLETED"
        return {"status": status, "gate": True, "accounts": results, "anomalies": anomalies}

    def _step7_executions(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        day_s = rc["run_date_s"]
        expired = self.oms.expire_old_orders(trading_date=day)
        res = self.oms.execute_pending_orders(trading_date=day)
        summary: dict[str, int] = {}
        for r in res["results"]:
            st = str(r.get("status"))
            summary[st] = summary.get(st, 0) + 1
        trades = self.paper_store.fetchall("SELECT * FROM trades WHERE trading_date=?", (day_s,))
        return {
            "status": "COMPLETED", "gate": True, "n_orders_attempted": res["n_orders"],
            "status_counts": summary, "expired_orders": expired["expired"], "n_trades": len(trades),
            "results": res["results"],
        }

    def _step8_positions(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        results = []
        for acc in self._paper_accounts():
            aid = acc["account_id"]
            positions = self.svc.positions(aid)
            suspended = 0
            unvalued = 0
            for p in positions:
                sym = p["symbol"]
                bars = self.data.stock_day(day, [sym])
                has_bar = sym in bars
                susp = self.data.suspension_status(sym, day, has_bar=has_bar)
                delist = self.data.delisting_status(sym, day)
                with self.paper_store.transaction() as con:
                    con.execute(
                        "UPDATE positions SET suspension_status=?, delisting_status=?, updated_at=? WHERE account_id=? AND symbol=?",
                        (susp, delist, iso_ts(), aid, sym),
                    )
                if susp == "SUSPENDED":
                    suspended += 1
                if not has_bar:
                    unvalued += 1
            results.append({"account_id": aid, "n_positions": len(positions), "suspended_positions": suspended, "positions_without_bar": unvalued})
        return {"status": "COMPLETED", "gate": True, "accounts": results}

    def _step9_settle_trades(self, rc: dict[str, Any]) -> dict[str, Any]:
        day_s = rc["run_date_s"]
        results = []
        for acc in self._paper_accounts():
            a = self.svc.get_account(acc["account_id"])
            if a["status"] == "RECONCILIATION_BLOCKED":
                results.append({"account_id": acc["account_id"], "released_amount": "0.00", "n_settlements": 0, "blocked": True})
                continue
            res = self.svc.settle_cash(acc["account_id"], day_s)
            results.append({"account_id": acc["account_id"], **res, "cash_settlement_days": self.config.cash_settlement_days})
        return {
            "status": "COMPLETED", "gate": True, "accounts": results,
            "note": "A-share sale proceeds are usable for trading same day (T+0 cash for buying); unsettled_cash/T+1 settlement is supported via cash_settlement_days config (default 0)",
        }

    def _update_benchmark_nav(self, acc: dict[str, Any], day: dt.date, prev_day: dt.date | None, benchmark_b002_nav: float | None) -> dict[str, Any]:
        aid = acc["account_id"]
        sid = acc["strategy_id"]
        inc = acc.get("inception_date") or self.protocol.get("effective_from")
        if inc and day.isoformat() < str(inc):
            return {"account_id": aid, "status": "before_inception", "inception_date": inc}
        # As-of: only history <= run day is visible; later rows never influence a historical date.
        hist = self.paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? AND trading_date<=? ORDER BY trading_date", (aid, day.isoformat()))
        if hist and hist[-1]["trading_date"] == day.isoformat():
            return {"account_id": aid, "status": "already_marked", "nav": fnum(hist[-1]["nav"])}
        initial = fnum(acc["initial_capital"], 1.0)
        from quantlab.paper.benchmark import benchmark_cumulative_nav

        first_day = (not hist) or (bool(inc) and day.isoformat() == str(inc)[:10])
        resolved = benchmark_cumulative_nav(
            self.data, account_id=aid, strategy_id=sid, inception_date=inc, target_date=day,
        )
        if resolved.get("status") != "READY" or resolved.get("nav") is None:
            return {
                "account_id": aid, "status": "WAITING_FOR_DATA",
                "reason": resolved.get("reason") or "benchmark history unavailable",
                "first_day": first_day, "resolver_status": resolved.get("status"),
                "missing_date": resolved.get("missing_date"),
            }
        nav = float(resolved["nav"])
        prev_nav = float(resolved["prev_nav"])
        r_today = float(resolved["daily_return"])
        obs = resolved.get("last_observation") or {}
        detail = {
            "first_day": bool(resolved.get("first_day", first_day)),
            "inception_date": inc,
            "benchmark_schema": resolved.get("benchmark_schema"),
            "interval": resolved.get("interval"),
            "matched_interval_return": r_today,
            "standard_daily_return": resolved.get("standard_daily_return"),
            "status": resolved.get("status"),
            "source": resolved.get("source"),
            "n_days": resolved.get("n_days"),
            "prev_nav_authoritative": prev_nav,
            "used_stored_history_as_base": False,
            "benchmark": {k: obs.get(k) for k in ("benchmark_id", "interval", "status", "reason", "reference", "universe")},
        }
        equity = round(initial * nav, 2)
        prev_equity = initial if bool(resolved.get("first_day", first_day)) else round(initial * prev_nav, 2)
        daily_pnl = round(equity - prev_equity, 2)
        peak = max([fnum(h["nav"]) for h in hist] + [nav])
        dd = nav / peak - 1.0 if peak > 0 else 0.0
        snap = {
            "account_id": aid, "trading_date": day.isoformat(), "account_type": "BENCHMARK_THEORETICAL",
            "nav": dec_str(D(nav), D("0.000001")), "total_equity": dec_str(D(equity)),
            "available_cash": "0.00", "market_value": dec_str(D(equity)), "daily_return": dec_str(D(r_today), D("0.000001")),
            "note": "independent theoretical NAV; no 1M buying of thousands of stocks; no cash/positions ledger",
            "detail": detail,
        }
        with self.paper_store.transaction() as con:
            con.execute(
                """INSERT INTO nav_history (account_id, trading_date, nav, total_equity, available_cash, frozen_cash,
                   unsettled_cash, market_value, daily_return, daily_pnl, cumulative_return, benchmark_nav, drawdown, snapshot_json, created_at)
                   VALUES (?,?,?,?, '0.00','0.00','0.00', ?,?,?,?,?,?,?,?)""",
                (
                    aid, day.isoformat(), dec_str(D(nav), D("0.000001")), dec_str(D(equity)), dec_str(D(equity)),
                    dec_str(D(r_today), D("0.000001")), dec_str(D(daily_pnl)), dec_str(D(nav - 1.0), D("0.000001")),
                    None if benchmark_b002_nav is None else dec_str(D(benchmark_b002_nav), D("0.000001")),
                    dec_str(D(dd), D("0.000001")), json.dumps(snap, ensure_ascii=False, sort_keys=True, default=str), iso_ts(),
                ),
            )
            con.execute(
                """UPDATE accounts SET total_equity=?, market_value=?, available_cash='0.00', frozen_cash='0.00',
                   unsettled_cash='0.00', nav=?, daily_pnl=?, cumulative_pnl=?, unrealized_pnl='0.00', realized_pnl='0.00',
                   current_trading_date=?, status='ACTIVE', updated_at=? WHERE account_id=?""",
                (
                    dec_str(D(equity)), dec_str(D(equity)), dec_str(D(nav), D("0.000001")),
                    dec_str(D(daily_pnl)), dec_str(D(equity - initial)), day.isoformat(), iso_ts(), aid,
                ),
            )
        return {"account_id": aid, "status": "marked", "nav": nav, "daily_return": r_today, "total_equity": equity, "detail": detail}

    def _step10_mark_to_market(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        day_s = rc["run_date_s"]
        prev_day = rc["prev_day"]
        results = []
        anomalies: list[str] = []
        # benchmarks first so benchmark_nav is available for paper accounts
        bench_navs: dict[str, float] = {}
        benchmark_anomalies: list[str] = []
        for acc in self._benchmark_accounts():
            res = self._update_benchmark_nav(acc, day, prev_day, bench_navs.get("B002"))
            results.append(res)
            if res.get("status") == "marked" and res.get("nav") is not None:
                bench_navs[acc["account_id"]] = fnum(res.get("nav"))
            else:
                benchmark_anomalies.append(f"{acc['account_id']} benchmark unavailable: {res.get('reason') or res.get('status')}")
        benchmark_nav = bench_navs.get("B002") if "B002" in bench_navs else None
        for acc_row in self._paper_accounts():
            aid = acc_row["account_id"]
            acc = self.svc.get_account(aid)
            if acc["status"] == "PENDING_START" and acc.get("inception_date") and day_s < acc["inception_date"]:
                results.append({"account_id": aid, "status": "before_inception"})
                continue
            if acc["status"] == "RECONCILIATION_BLOCKED":
                results.append({"account_id": aid, "status": "blocked_reconciliation"})
                continue
            delisted_settled = []
            positions = self.svc.positions(aid)
            for p in positions:
                sym = p["symbol"]
                if self.data.delisting_status(sym, day) == "DELISTED":
                    last_close, mark_date = self.data.last_valid_close(sym, day)
                    px = last_close if last_close else (fnum(p.get("last_valid_price")) or fnum(p.get("last_price")))
                    ev = self.svc.settle_delisting(aid, sym, day, px, haircut=self.config.delisted_haircut)
                    if ev is not None:
                        delisted_settled.append({"symbol": sym, "proceeds": fnum(ev["amount"]), "haircut": self.config.delisted_haircut, "last_price": px})
            positions = self.svc.positions(aid)
            market: dict[str, dict[str, Any]] = {}
            for p in positions:
                sym = p["symbol"]
                bar = self.data.stock_day(day, [sym]).get(sym)
                susp = self.data.suspension_status(sym, day, has_bar=bar is not None)
                delist = self.data.delisting_status(sym, day)
                if bar is not None and fnum(bar.get("close")) > 0:
                    market[sym] = {
                        "price": fnum(bar.get("close")), "valuation_status": "LIVE_PRICE",
                        "stale_days": 0, "price_as_of": day_s, "suspension_status": susp, "delisting_status": delist,
                    }
                else:
                    last_valid = fnum(p.get("last_valid_price")) or fnum(p.get("last_price"))
                    pa = p.get("price_as_of") or p.get("last_trade_date")
                    if pa:
                        stale_days = max(1, int(self.data.trading_days_since(str(pa)[:10], day_s)))
                    else:
                        stale_days = int(p.get("stale_days") or 0) + 1
                    market[sym] = {
                        "price": last_valid, "valuation_status": "STALE_PRICE" if last_valid > 0 else "MISSING_PRICE",
                        "stale_days": stale_days, "price_as_of": p.get("price_as_of") or p.get("last_trade_date") or acc.get("inception_date"),
                        "suspension_status": susp if susp != "UNKNOWN" else "UNKNOWN", "delisting_status": delist,
                    }
                    if stale_days >= self.config.max_stale_days_warn:
                        anomalies.append(f"{aid} {sym} stale valuation for {stale_days} trading days (price {last_valid}, still held, never dropped)")
            if not positions:
                # still record nav_history row for flat days so equity curve and attribution are continuous
                res = self.svc.mark_to_market(aid, day_s, market, trading_days_since=self.data.trading_days_since, benchmark_nav=benchmark_nav)
            else:
                res = self.svc.mark_to_market(aid, day_s, market, trading_days_since=self.data.trading_days_since, benchmark_nav=benchmark_nav)
            # update target weights from latest prediction for this strategy
            pred = self.paper_store.fetchone(
                "SELECT payload_json FROM paper_predictions WHERE strategy_id=? AND target_execution_date<=? ORDER BY target_execution_date DESC LIMIT 1",
                (acc["strategy_id"], day_s),
            )
            if pred is not None:
                try:
                    weights = json.loads(pred["payload_json"]).get("target_weights") or {}
                    with self.paper_store.transaction() as con:
                        for p in self.svc.positions(aid):
                            con.execute(
                                "UPDATE positions SET target_weight=? WHERE account_id=? AND symbol=?",
                                (dec_str(D(fnum(weights.get(p["symbol"], 0.0))), D("0.000001")), aid, p["symbol"]),
                            )
                except Exception:  # noqa: BLE001
                    pass
            results.append({
                "account_id": aid, "status": "marked", "total_equity": fnum(res["total_equity"]),
                "nav": fnum(res["nav"]), "daily_pnl": fnum(res["daily_pnl"]),
                "delisted_settled": delisted_settled,
                "stale_positions": res["snapshot"]["stale_valuation_count"],
            })
        anomalies = benchmark_anomalies + anomalies
        status = "COMPLETED_WITH_WARNINGS" if anomalies else "COMPLETED"
        return {"status": status, "gate": True, "accounts": results, "anomalies": anomalies, "benchmark_navs": bench_navs, "benchmark_status": {aid: (next((r.get("benchmark", {}).get("status") for r in results if r.get("account_id") == aid), None)) for aid in ("B001", "B002")}}

    def _independent_reconciliation(self, day_s: str) -> dict[str, Any]:
        """Run the independent reconciliation with exception/timeout/empty-result capture."""
        from quantlab.paper.reconciliation import reconcile_paper_store

        q: queue.Queue = queue.Queue(maxsize=1)

        def _run() -> None:
            try:
                res = reconcile_paper_store(self.paper_store, self.data, date=day_s)
                q.put(("ok", res))
            except Exception as exc:  # noqa: BLE001
                q.put(("error", f"{type(exc).__name__}: {exc}"))

        t = threading.Thread(target=_run, daemon=True, name=f"ql-independent-recon-{day_s}")
        t.start()
        try:
            kind, payload = q.get(timeout=max(0.05, float(self.config.reconciliation_timeout_s)))
        except queue.Empty:
            return {
                "status": "TIMEOUT", "level": "ERROR", "valid": False, "results": [], "errors": [
                    {"account_id": "ALL", "date": day_s, "code": "INDEPENDENT_RECONCILIATION_TIMEOUT", "field": "timeout_s", "expected": "<= timeout", "actual": self.config.reconciliation_timeout_s, "message": "independent reconciliation exceeded timeout", "severity": "ERROR"}
                ], "warnings": [], "summary": {"n_results": 0, "n_errors": 1, "n_warnings": 0, "n_unavailable": 0},
            }
        if kind == "error":
            return {
                "status": "EXCEPTION", "level": "ERROR", "valid": False, "results": [], "errors": [
                    {"account_id": "ALL", "date": day_s, "code": "INDEPENDENT_RECONCILIATION_EXCEPTION", "field": "module", "expected": "ok", "actual": "exception", "message": str(payload), "severity": "ERROR"}
                ], "warnings": [], "summary": {"n_results": 0, "n_errors": 1, "n_warnings": 0, "n_unavailable": 0},
            }
        res = payload if isinstance(payload, dict) else {}
        if not res.get("results"):
            return {
                "status": "EMPTY", "level": "ERROR", "valid": False, "results": [], "errors": [
                    {"account_id": "ALL", "date": day_s, "code": "INDEPENDENT_RECONCILIATION_EMPTY", "field": "results", "expected": ">=1 result", "actual": 0, "message": "independent reconciliation returned no results", "severity": "ERROR"}
                ], "warnings": [], "summary": {"n_results": 0, "n_errors": 1, "n_warnings": 0, "n_unavailable": 0},
            }
        return res

    def _mark_account_blocked(self, account_id: str) -> None:
        with self.paper_store.transaction() as con:
            con.execute("UPDATE accounts SET status=?, updated_at=? WHERE account_id=?", ("RECONCILIATION_BLOCKED", iso_ts(), account_id))

    def _notify_integrity(self, run_id: str, day_s: str, integrity: dict[str, Any], blocked: list[str], warnings: list[dict[str, Any]]) -> dict[str, Any]:
        """Create in-app Notification Center alerts when the assistant store exists (never creates it)."""
        assistant_db = Path(self.store.settings.artifacts_dir) / "web_agent" / "assistant.sqlite"
        if not assistant_db.exists():
            return {"created": 0, "skipped": "assistant store not initialized"}
        try:
            from quantlab.assistant.notifications import create_notification
            from quantlab.assistant.store import AssistantStore

            astore = AssistantStore(assistant_db)
            created = 0
            for aid in blocked:
                reasons = [e for e in (integrity.get("errors") or []) if e.get("account_id") in (aid, "ALL")]
                body = "; ".join(f"{e.get('code')}: {e.get('message') or e.get('field')}" for e in reasons[:4]) or "independent/existing reconciliation blocked this account"
                create_notification(
                    astore, "DAILY_PIPELINE_FAILED", f"账户账务核验未通过，交易已阻断 · {aid} ({day_s})",
                    body=body, severity="ERROR", action_url=f"/paper/accounts/{aid}",
                    dedupe_key=f"pipeline:{self.mode}:{day_s}:{aid}:blocked", requires_action=True,
                )
                created += 1
            warn_codes = sorted({str(w.get("code")) for w in warnings if w.get("code")})
            if warn_codes or integrity.get("level") == "UNAVAILABLE":
                detail = ", ".join(warn_codes[:6]) or "benchmark unavailable"
                create_notification(
                    astore, "DATA_QUALITY_WARNING", f"每日账务核验告警 · {day_s}",
                    body=f"level={integrity.get('level')}; warnings={len(warnings)}; codes={detail}",
                    severity="WARNING", action_url="/paper",
                    dedupe_key=f"pipeline:{self.mode}:{day_s}:warnings", requires_action=False,
                )
                created += 1
            return {"created": created, "assistant_db": str(assistant_db)}
        except Exception as exc:  # noqa: BLE001
            return {"created": 0, "error": f"{type(exc).__name__}: {exc}"}

    def _step11_reconcile(self, rc: dict[str, Any]) -> dict[str, Any]:
        day_s = rc["run_date_s"]
        results = []
        blocked: list[str] = []
        levels: dict[str, str] = {}
        warnings: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        existing_map: dict[str, dict[str, Any]] = {}
        for acc in self._paper_accounts():
            aid = acc["account_id"]
            try:
                res = self.svc.reconcile(aid, trading_date=day_s, block_on_failure=True)
            except Exception as exc:  # noqa: BLE001
                res = {"ok": False, "errors": [f"existing reconciliation exception: {type(exc).__name__}: {exc}"], "blocked": False, "total_equity": None}
            existing_map[aid] = res
        for acc in self._benchmark_accounts():
            aid = acc["account_id"]
            try:
                a = self.paper_store.fetchone("SELECT * FROM accounts WHERE account_id=?", (aid,))
                hist = self.paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? AND trading_date<=? ORDER BY trading_date", (aid, day_s))
                errs = []
                if hist:
                    nav = fnum(hist[-1]["nav"])
                    eq = fnum(hist[-1]["total_equity"])
                    init = fnum(a["initial_capital"], 1.0)
                    if abs(eq - nav * init) > 0.05:
                        errs.append(f"benchmark equity {eq} != nav {nav} * initial {init}")
                if hist and abs(fnum(a["total_equity"]) - fnum(hist[-1]["total_equity"])) > 0.05:
                    errs.append("benchmark account equity differs from latest nav_history")
            except Exception as exc:  # noqa: BLE001
                errs = [f"benchmark existing reconciliation exception: {type(exc).__name__}: {exc}"]
            existing_map[aid] = {"ok": not errs, "errors": errs, "blocked": False}

        # Independent reconciliation (single source of truth for the integrity gate)
        ind = self._independent_reconciliation(day_s)
        ind_ok_run = ind.get("status") not in ("TIMEOUT", "EXCEPTION", "EMPTY")
        ind_by_acc = {str(r.get("account_id")): r for r in (ind.get("results") or [])} if ind_ok_run else {}
        for e in (ind.get("errors") or []):
            errors.append(e)
        for w in (ind.get("warnings") or []):
            warnings.append(w)
        benchmark_errors: list[dict[str, Any]] = []

        for acc in self._paper_accounts():
            aid = acc["account_id"]
            old = existing_map.get(aid) or {"ok": False, "errors": ["missing existing reconciliation"], "total_equity": None}
            ind_r = ind_by_acc.get(aid)
            reasons: list[dict[str, Any]] = []
            if not old.get("ok"):
                reasons.extend({"account_id": aid, "date": day_s, "code": "EXISTING_RECONCILIATION_FAILED", "field": "existing.errors", "expected": "ok", "actual": old.get("errors"), "message": "; ".join(str(x) for x in (old.get("errors") or [])[:3]), "severity": "ERROR"} for _ in [0])
            if not ind_ok_run:
                reasons.append({"account_id": aid, "date": day_s, "code": f"INDEPENDENT_RECONCILIATION_{ind.get('status', 'ERROR')}", "field": "independent", "expected": "ok", "actual": ind.get("status"), "message": "; ".join(str(e.get("message") or e.get("code")) for e in (ind.get("errors") or [])[:3]), "severity": "ERROR"})
            elif ind_r is None:
                reasons.append({"account_id": aid, "date": day_s, "code": "MISSING_INDEPENDENT_RESULT", "field": "independent.results", "expected": aid, "actual": None, "message": "independent reconciliation returned no result for this account", "severity": "ERROR"})
            elif ind_r.get("status") in ("FAIL", "NO_NAV_ROW", "UNAVAILABLE") or ind_r.get("accounting_errors") or not ind_r.get("valid", False):
                acc_errs = ind_r.get("accounting_errors")
                if acc_errs:
                    for ie in acc_errs:
                        reasons.append(ie)
                elif not ind_r.get("benchmark_restatement_errors"):
                    for ie in (ind_r.get("errors") or [{"code": f"INDEPENDENT_{ind_r.get('status')}", "account_id": aid, "date": day_s, "field": "independent", "expected": "ok", "actual": ind_r.get("status"), "message": ind_r.get("level") or ind_r.get("status")}]):
                        reasons.append(ie)
            if reasons:
                self._mark_account_blocked(aid)
                if aid not in blocked:
                    blocked.append(aid)
                levels[aid] = "ERROR"
                for r in reasons:
                    errors.append(r)
            else:
                if ind_r.get("benchmark_restatement_errors"):
                    # absolute accounting verified; benchmark restatement mismatch disclosed separately
                    levels[aid] = "WARNING"
                    benchmark_errors.extend(ind_r.get("benchmark_restatement_errors") or [])
                else:
                    lvl = str(ind_r.get("level") or ("WARNING" if ind_r.get("warnings") else "PASS"))
                    levels[aid] = lvl
            benchmark_obj = (ind_r or {}).get("benchmark") or {}
            results.append({
                "account_id": aid, "type": "PAPER", "ok": not reasons,
                "level": levels[aid],
                "errors": [r for r in reasons],
                "warnings": (ind_r or {}).get("warnings") or [],
                "independently_verified": bool(not reasons and ind_r is not None and ind_ok_run),
                "independent_status": (ind_r or {}).get("status"),
                "excess_publishable": bool(benchmark_obj.get("excess_publishable", False)) if benchmark_obj else None,
                "blocked": bool(reasons),
                "total_equity": old.get("total_equity"),
            })
        for acc in self._benchmark_accounts():
            aid = acc["account_id"]
            old = existing_map.get(aid) or {"ok": True, "errors": []}
            ind_r = ind_by_acc.get(aid)
            errs: list[dict[str, Any]] = []
            if not old.get("ok"):
                errs.extend({"account_id": aid, "date": day_s, "code": "EXISTING_RECONCILIATION_FAILED", "field": "existing.errors", "expected": "ok", "actual": old.get("errors"), "message": "; ".join(str(x) for x in (old.get("errors") or [])[:3]), "severity": "ERROR"} for _ in [0])
            if not ind_ok_run:
                errs.append({"account_id": aid, "date": day_s, "code": f"INDEPENDENT_RECONCILIATION_{ind.get('status', 'ERROR')}", "field": "independent", "expected": "ok", "actual": ind.get("status"), "message": "independent reconciliation did not complete", "severity": "ERROR"})
            elif ind_r is None:
                errs.append({"account_id": aid, "date": day_s, "code": "MISSING_INDEPENDENT_RESULT", "field": "independent.results", "expected": aid, "actual": None, "message": "no independent result for benchmark account", "severity": "ERROR"})
            elif ind_r.get("status") == "FAIL" or ind_r.get("errors"):
                for ie in (ind_r.get("errors") or []):
                    errs.append(ie)
                levels[aid] = "ERROR"
            elif ind_r.get("status") == "UNAVAILABLE":
                levels[aid] = "UNAVAILABLE"
                warnings.extend(ind_r.get("warnings") or [])
            else:
                levels[aid] = str(ind_r.get("level") or ("WARNING" if ind_r.get("warnings") else "PASS"))
                warnings.extend(ind_r.get("warnings") or [])
            if errs:
                levels[aid] = "ERROR"
                benchmark_errors.extend(errs)
                errors.extend(errs)
            results.append({
                "account_id": aid, "type": "BENCHMARK_THEORETICAL", "ok": not errs, "level": levels.get(aid, "ERROR"),
                "errors": errs, "warnings": (ind_r or {}).get("warnings") or [], "blocked": False,
                "independently_verified": bool(not errs and ind_r is not None and ind_ok_run and ind_r.get("status") != "UNAVAILABLE"),
                "independent_status": (ind_r or {}).get("status"),
                "note": "theoretical NAV; no cash/position ledger identity applies",
            })
        if errors or blocked:
            overall = "ERROR"
        elif any(v == "UNAVAILABLE" for v in levels.values()) or warnings:
            overall = "WARNING" if not any(v == "UNAVAILABLE" for v in levels.values()) else "UNAVAILABLE"
        else:
            overall = "PASS"
        excess_publishable = bool(
            ind.get("excess_publishable", False)
            and not benchmark_errors
            and not any((r.get("excess_publishable") is False) for r in results if r.get("type") == "PAPER")
        )
        integrity = {
            "level": overall,
            "accounting_ok": not blocked and ind_ok_run and bool(ind.get("publishable_absolute")),
            "benchmark_ok": not benchmark_errors and ind.get("level") != "UNAVAILABLE",
            "excess_publishable": excess_publishable,
            "blocked_accounts": blocked,
            "benchmark_errors": benchmark_errors,
            "levels": levels,
            "errors": errors,
            "warnings": warnings,
            "independent": {
                "schema": ind.get("schema"), "status": ind.get("status"), "level": ind.get("level"),
                "valid": ind.get("valid"), "summary": ind.get("summary"),
                "n_errors": len(ind.get("errors") or []), "n_warnings": len(ind.get("warnings") or []),
                "n_results": len(ind.get("results") or []),
                "publishable_absolute": ind.get("publishable_absolute"),
                "excess_publishable": ind.get("excess_publishable"),
            },
            "existing_reconciliation": "ran before independent reconciliation; both must pass for an account to remain publishable",
        }
        def _dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            seen: set[tuple[Any, ...]] = set()
            out: list[dict[str, Any]] = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                key = (it.get("account_id"), it.get("date"), it.get("code"), it.get("field"), str(it.get("expected")), str(it.get("actual")))
                if key in seen:
                    continue
                seen.add(key)
                out.append(it)
            return out

        errors = _dedupe(errors)
        warnings = _dedupe(warnings)
        benchmark_errors = _dedupe(benchmark_errors)
        integrity["errors"] = errors
        integrity["warnings"] = warnings
        integrity["benchmark_errors"] = benchmark_errors
        integrity["accounting_ok"] = bool(not blocked and ind_ok_run)
        notify = self._notify_integrity(rc.get("run_id") or "", day_s, integrity, blocked, warnings)
        status = "COMPLETED_WITH_ERRORS" if (blocked or errors or benchmark_errors) else ("COMPLETED_WITH_WARNINGS" if warnings or overall == "UNAVAILABLE" else "COMPLETED")
        return {
            "status": status, "gate": True, "accounts": results,
            "blocked_accounts": blocked, "all_ok": not (blocked or errors or benchmark_errors),
            "levels": levels, "integrity": integrity, "independent": integrity["independent"],
            "errors": errors, "warnings": warnings, "notifications": notify,
        }

    def _step12_eval_forward(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        calendar = rc["calendar"]
        if self.mode == MODE_REPLAY:
            return {"status": "SKIPPED", "gate": True, "reason": "HISTORICAL_REPLAY never touches production forward ledger"}
        out: dict[str, Any] = {"matured_observation_ids": [], "evaluated": 0}
        # read forward observations read-only to find matured ones (exit day <= run_date)
        if Path(self.forward_db_path).exists():
            import sqlite3

            con = sqlite3.connect(f"file:{self.forward_db_path}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            try:
                obs = [dict(r) for r in con.execute("SELECT observation_id, target_execution_date FROM observations").fetchall()]
            finally:
                con.close()
            matured = []
            for o in obs:
                td = dt.date.fromisoformat(o["target_execution_date"][:10])
                nxt = next((d for d in calendar if d > td), None)
                if nxt is not None and nxt <= day:
                    matured.append(o["observation_id"])
            out["matured_observation_ids"] = matured
            if matured:
                ev = evaluate_forward(self.store)
                out["evaluated"] = ev.get("n_evaluated", 0)
                out["evaluate_result"] = {k: v for k, v in ev.items() if k != "details"}
            else:
                out["reason"] = "no matured forward observations (exit trading day not yet reached)"
        else:
            out["reason"] = "forward ledger not present"
        # Track A signal observation over paper predictions (isolated paper store)
        try:
            ta = compute_track_a(self.paper_store, self.data, day, persist=True)
            out["track_a"] = {"n_predictions": ta["n_predictions"], "n_evaluated": ta["n_evaluated"]}
        except Exception as exc:  # noqa: BLE001
            out["track_a_error"] = f"{type(exc).__name__}: {exc}"
        # P0 (Phase 8.3): independent daily full-cross-section factor observation, runs on EVERY
        # trading day regardless of the paper rebalance schedule (steps 13/14 stay schedule-gated).
        # Isolated storage under artifacts/paper/daily_observation/; never touches paper.sqlite or
        # the legacy forward.sqlite ledger.
        try:
            from quantlab.paper.daily_observation import (
                evaluate_daily_observations,
                generate_daily_observations,
            )

            daily = generate_daily_observations(self.store, signal_date=day, mode=self.mode)
            out["daily_observation"] = {
                "status": daily.get("status"),
                "signal_date": daily.get("signal_date"),
                "target_execution_date": daily.get("target_execution_date"),
                "written": daily.get("written"),
                "n_true_prospective": daily.get("n_true_prospective"),
                "n_backfilled": daily.get("n_backfilled"),
                "n_invalid": daily.get("n_invalid"),
                "n_eligible": daily.get("n_eligible"),
                "schedule": "DAILY_INDEPENDENT_OF_REBALANCE",
            }
            if daily.get("reason"):
                out["daily_observation"]["reason"] = daily.get("reason")
            ev_daily = evaluate_daily_observations(self.store, day, persist=True)
            out["daily_observation"]["evaluated"] = ev_daily.get("evaluated", 0)
        except Exception as exc:  # noqa: BLE001
            out["daily_observation_error"] = f"{type(exc).__name__}: {exc}"
        out["status"] = "COMPLETED" if out.get("matured_observation_ids") or out.get("track_a") or out.get("daily_observation") else "SKIPPED"
        out["gate"] = True
        return out

    def _step13_compute_signals(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        day_s = day.isoformat()
        next_day = rc["next_day"]
        if not self.config.compute_signals:
            return {"status": "SKIPPED", "gate": True, "reason": "signal computation disabled in pipeline config"}
        if next_day is None:
            return {"status": "SKIPPED", "gate": True, "reason": "no next trading day in calendar"}
        if not is_rebalance_signal_date(day, self.first_signal_date, rc["calendar"], frequency=self.schedule_frequency, every_n=self.schedule_every_n, custom_dates=self.custom_rebalance_dates):
            return {"status": "SKIPPED_NOT_REBALANCE_DAY", "gate": True, "reason": f"{day_s} is not a scheduled {self.schedule_frequency} signal date (first signal {self.first_signal_date})", "frequency": self.schedule_frequency}
        latest = self.data.latest_dates()
        if not latest.get("stock_bars") or latest["stock_bars"] < day_s:
            return {"status": "WAITING_FOR_DATA", "gate": False, "reason": f"warehouse stock bars not complete through {day_s}"}
        res = compute_signals_for_date(
            self.store, self.data, self.paper_store, signal_date=day,
            mode=self.mode, strategy_ids=ALL_STRATEGY_IDS, protocol=self.protocol, skip_existing=True,
        )
        if res.get("status") != "OK":
            return {"status": "INSUFFICIENT_DATA", "gate": False, "reason": res.get("reason"), "result": res}
        return {"status": "COMPLETED", "gate": True, "result": res}

    def _step14_freeze_next_day(self, rc: dict[str, Any]) -> dict[str, Any]:
        day = rc["run_date"]
        next_day = rc["next_day"]
        if next_day is None:
            return {"status": "SKIPPED", "gate": True, "reason": "no next trading day"}
        if not is_rebalance_signal_date(day, self.first_signal_date, rc["calendar"], frequency=self.schedule_frequency, every_n=self.schedule_every_n, custom_dates=self.custom_rebalance_dates):
            return {"status": "SKIPPED_NOT_REBALANCE_DAY", "gate": True, "reason": "not a signal date; carry existing holdings, no new predictions", "frequency": self.schedule_frequency}
        preds = self.paper_store.fetchall(
            "SELECT * FROM paper_predictions WHERE target_execution_date=? ORDER BY strategy_id", (next_day.isoformat(),)
        )
        by_strategy = {p["strategy_id"]: p for p in preds}
        missing = [sid for sid in TRADABLE_STRATEGY_IDS if sid not in by_strategy]
        if missing:
            return {
                "status": "COMPLETED_WITH_WARNINGS", "gate": True,
                "target_execution_date": next_day.isoformat(),
                "missing_strategy_ids": missing,
                "reason": f"no frozen prediction for due strategies: {missing} (will be MISSED_SIGNAL on target day)",
                "frozen": [],
            }
        manifest = {
            "schema": "quantlab.paper_freeze_manifest.v1",
            "mode": self.mode,
            "signal_date": day.isoformat(),
            "target_execution_date": next_day.isoformat(),
            "target_execution_time": preds[0].get("target_execution_time") if preds else iso_ts(dt.datetime.combine(next_day, dt.time(1, 30), tzinfo=dt.UTC)),
            "frozen_at": iso_ts(),
            "predictions": [
                {"strategy_id": p["strategy_id"], "strategy_version": p["strategy_version"], "prediction_id": p["prediction_id"],
                 "content_hash": p["content_hash"], "source": p["source"], "data_version": p["data_version"]}
                for p in preds
            ],
            "note": "frozen next-day targets; paper execution only; no broker/real orders",
        }
        fdir = self.paper_store.path.parent / "freeze" / self.mode
        fdir.mkdir(parents=True, exist_ok=True)
        fpath = fdir / f"{next_day.isoformat()}.json"
        if fpath.exists():
            old = json.loads(fpath.read_text(encoding="utf-8"))
            if [x["prediction_id"] for x in old.get("predictions", [])] != [x["prediction_id"] for x in manifest["predictions"]]:
                raise RuntimeError(f"frozen manifest conflict for {next_day.isoformat()}")
            status = "already_identical"
        else:
            atomic_write_text(fpath, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            status = "written"
        return {
            "status": "COMPLETED", "gate": True, "manifest_status": status, "manifest_path": str(fpath),
            "target_execution_date": next_day.isoformat(), "n_predictions": len(preds),
            "strategies": [p["strategy_id"] for p in preds], "next_day_prep_complete": True,
        }

    def _step15_risk(self, rc: dict[str, Any]) -> dict[str, Any]:
        day_s = rc["run_date_s"]
        rules = load_rules(self.store)
        snaps = []
        all_alerts = []
        for acc in self.paper_store.fetchall("SELECT account_id FROM accounts ORDER BY account_id"):
            snap = compute_risk(self.paper_store, self.data, acc["account_id"], day_s, rules=rules, persist=True)
            snaps.append({"account_id": acc["account_id"], "metrics": snap["metrics"]})
            all_alerts.extend(snap["alerts"])
        return {"status": "COMPLETED", "gate": True, "n_accounts": len(snaps), "n_alerts": len(all_alerts), "alerts": all_alerts, "snapshots": snaps}

    def _step16_daily_report(self, rc: dict[str, Any]) -> dict[str, Any]:
        day_s = rc["run_date_s"]
        attribution_summary = []
        for acc in self.paper_store.fetchall("SELECT account_id, account_type FROM accounts WHERE account_type='PAPER' ORDER BY account_id"):
            try:
                a = compute_attribution(self.paper_store, self.data, acc["account_id"], day_s, persist=True)
                attribution_summary.append({"account_id": acc["account_id"], "status": a.get("status", "OK"), "reconciled": a.get("reconciliation", {}).get("matches_actual_daily_pnl")})
            except Exception as exc:  # noqa: BLE001
                attribution_summary.append({"account_id": acc["account_id"], "error": f"{type(exc).__name__}: {exc}"})
        report = build_daily_report(self.paper_store, self.data, day_s, self.mode)
        out_dir = self.paper_store.path.parent / "reports" / "daily"
        out_dir.mkdir(parents=True, exist_ok=True)
        jpath = out_dir / f"{day_s}_{self.mode}.json"
        mpath = out_dir / f"{day_s}_{self.mode}.md"
        atomic_write_text(jpath, json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
        atomic_write_text(mpath, daily_report_markdown(report))
        return {"status": "COMPLETED", "gate": True, "json": str(jpath), "markdown": str(mpath), "n_accounts": len(report.get("accounts", [])), "attribution": attribution_summary}

    def _step17_archive(self, rc: dict[str, Any]) -> dict[str, Any]:
        day_s = rc["run_date_s"]
        state = {
            "schema": "quantlab.paper_state_archive.v1",
            "mode": self.mode,
            "run_date": day_s,
            "archived_at": iso_ts(),
            "protocol": self.protocol.get("frozen_protocol_id"),
            "data_version": self.data_version,
            "accounts": self.paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id"),
            "positions": self.paper_store.fetchall("SELECT * FROM positions ORDER BY account_id, symbol"),
            "nav_history": self.paper_store.fetchall("SELECT account_id, trading_date, nav, total_equity, daily_return, daily_pnl FROM nav_history ORDER BY account_id, trading_date"),
            "counts": {
                "orders": self.paper_store.scalar("SELECT COUNT(*) FROM orders"),
                "trades": self.paper_store.scalar("SELECT COUNT(*) FROM trades"),
                "ledger": self.paper_store.scalar("SELECT COUNT(*) FROM ledger"),
                "paper_predictions": self.paper_store.scalar("SELECT COUNT(*) FROM paper_predictions"),
            },
            "run_steps": self.paper_store.fetchall("SELECT step_no, step_name, status, elapsed_s, gate_ok FROM run_steps WHERE run_id=? ORDER BY step_no", (rc["run_id"],)),
        }
        digest = sha256_json(state)
        adir = self.paper_store.path.parent / "state_archive" / self.mode / day_s
        adir.mkdir(parents=True, exist_ok=True)
        apath = adir / f"{digest[:16]}.json"
        if not apath.exists():
            atomic_write_text(apath, json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
        archive_id = f"arch_{self.mode}_{day_s}_{digest[:12]}"
        with self.paper_store.transaction() as con:
            con.execute(
                "INSERT OR IGNORE INTO state_archive (archive_id, trading_date, path, sha256, created_at) VALUES (?,?,?,?,?)",
                (archive_id, day_s, str(apath), digest, iso_ts()),
            )
        return {"status": "COMPLETED", "gate": True, "archive_id": archive_id, "path": str(apath), "sha256": digest}

    # ------------------------------------------------------------------ queries
    def status(self, *, run_id: str | None = None, run_date: str | None = None) -> dict[str, Any]:
        if run_id:
            run = self.paper_store.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (run_id,))
        elif run_date:
            run = self.paper_store.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (self._run_id(str(run_date)[:10]),))
        else:
            rows = self.paper_store.fetchall("SELECT * FROM daily_runs WHERE mode=? ORDER BY run_date DESC LIMIT 1", (self.mode,))
            run = rows[0] if rows else None
        if run is None:
            return {"status": "NOT_FOUND", "mode": self.mode}
        steps = self.paper_store.fetchall(
            "SELECT step_no, step_name, status, reason, error_code, elapsed_s, retry_count, gate_ok, started_at, finished_at FROM run_steps WHERE run_id=? ORDER BY step_no",
            (run["run_id"],),
        )
        return {"run": run, "steps": steps}

    def history(self, *, limit: int = 100) -> list[dict[str, Any]]:
        return self.paper_store.fetchall(
            "SELECT * FROM daily_runs WHERE mode=? ORDER BY run_date DESC LIMIT ?", (self.mode, limit)
        )

    def audit(self, *, run_id: str | None = None) -> dict[str, Any]:
        run = None
        if run_id:
            run = self.paper_store.fetchone("SELECT * FROM daily_runs WHERE run_id=?", (run_id,))
        else:
            rows = self.paper_store.fetchall("SELECT * FROM daily_runs WHERE mode=? ORDER BY run_date DESC LIMIT 1", (self.mode,))
            run = rows[0] if rows else None
        if run is None:
            return {"status": "NOT_FOUND", "ok": False}
        day_s = run["run_date"]
        issues: list[str] = []
        # duplicate checks
        dup_trades = self.paper_store.fetchall("SELECT order_id, trading_date, COUNT(*) c FROM trades GROUP BY order_id, trading_date HAVING c>1")
        if dup_trades:
            issues.append(f"duplicate trades for orders/dates: {len(dup_trades)}")
        dup_ledger = self.paper_store.fetchall("SELECT idempotency_key, COUNT(*) c FROM ledger GROUP BY idempotency_key HAVING c>1")
        if dup_ledger:
            issues.append(f"duplicate ledger idempotency keys: {len(dup_ledger)}")
        dup_nav = self.paper_store.fetchall("SELECT account_id, trading_date, COUNT(*) c FROM nav_history GROUP BY 1,2 HAVING c>1")
        if dup_nav:
            issues.append(f"duplicate nav rows: {len(dup_nav)}")
        recs = []
        for acc in self._paper_accounts():
            r = self.svc.reconcile(acc["account_id"], trading_date=day_s, block_on_failure=False)
            recs.append({"account_id": acc["account_id"], "ok": r["ok"], "errors": r["errors"]})
            if not r["ok"]:
                issues.extend(f"{acc['account_id']}: {e}" for e in r["errors"])
        # orders without matching freeze release? cash frozen consistency
        frozen_sum = sum(fnum(a["frozen_cash"]) for a in self.paper_store.fetchall("SELECT frozen_cash FROM accounts"))
        meta_frozen = 0.0
        for o in self.paper_store.fetchall("SELECT meta_json FROM orders WHERE status NOT IN ('FILLED','REJECTED','CANCELLED','EXPIRED')"):
            meta_frozen += fnum(json.loads(o["meta_json"] or "{}").get("frozen_outstanding"))
        if abs(frozen_sum - meta_frozen) > 1.0:
            issues.append(f"frozen cash mismatch accounts={frozen_sum} vs open orders={meta_frozen}")
        steps = self.paper_store.fetchall("SELECT step_no, step_name, status, reason, gate_ok FROM run_steps WHERE run_id=? ORDER BY step_no", (run["run_id"],))
        return {
            "schema": "quantlab.paper_daily_audit.v1",
            "run_id": run["run_id"], "run_date": day_s, "status": run["status"],
            "ok": not issues, "issues": issues, "reconciliations": recs, "steps": steps,
            "note": "audit re-runs reconciliation and duplicate checks without mutating state",
        }


def _invoke_updater(updater: Any, day: dt.date, dataset: str) -> Any:
    import inspect

    try:
        params = [p for p in inspect.signature(updater).parameters.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        if len(params) >= 2:
            return updater(day, dataset)
    except (TypeError, ValueError):
        pass
    return updater(day)

# ---------------------------------------------------------------------- reporting
def build_daily_report(paper_store: PaperStore, data: MarketData, trading_date: str, mode: str = MODE_FORWARD) -> dict[str, Any]:
    from quantlab.paper.digest import build_digest

    digest = build_digest(paper_store, data, trading_date, mode=mode)
    accounts = paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")
    acc_rows = []
    for a in accounts:
        hist = paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (a["account_id"],))
        today = hist[-1] if hist and hist[-1]["trading_date"] == trading_date else None
        acc_rows.append({
            "account_id": a["account_id"], "strategy_id": a["strategy_id"], "account_type": a["account_type"],
            "status": a["status"], "initial_capital": fnum(a["initial_capital"]),
            "total_equity": fnum(a["total_equity"]), "nav": fnum(a["nav"]),
            "daily_pnl": fnum(a["daily_pnl"]), "daily_return": fnum(today["daily_return"]) if today else None,
            "cumulative_return": fnum(a["cumulative_pnl"]) / fnum(a["initial_capital"], 1.0),
            "available_cash": fnum(a["available_cash"]), "market_value": fnum(a["market_value"]),
            "n_positions": paper_store.scalar("SELECT COUNT(*) FROM positions WHERE account_id=? AND total_quantity>0", (a["account_id"],)),
            "n_trades_today": paper_store.scalar("SELECT COUNT(*) FROM trades WHERE account_id=? AND trading_date=?", (a["account_id"], trading_date)),
        })
    orders = paper_store.fetchall("SELECT * FROM orders WHERE trading_date=? ORDER BY account_id, order_id", (trading_date,))
    trades = paper_store.fetchall("SELECT * FROM trades WHERE trading_date=? ORDER BY account_id, trade_id", (trading_date,))
    alerts = paper_store.fetchall("SELECT * FROM risk_alerts WHERE trading_date=? ORDER BY account_id, rule_id", (trading_date,))
    risk_snaps = {}
    for r in paper_store.fetchall("SELECT account_id, payload_json FROM risk_snapshots WHERE trading_date=?", (trading_date,)):
        risk_snaps[r["account_id"]] = json.loads(r["payload_json"]).get("metrics", {})
    return {
        "schema": "quantlab.paper_daily_report.v1",
        "trading_date": trading_date,
        "mode": mode,
        "generated_at": iso_ts(),
        "digest": digest,
        "accounts": acc_rows,
        "orders_today": {
            "n_orders": len(orders),
            "n_filled": sum(1 for o in orders if o["status"] == "FILLED"),
            "n_partial": sum(1 for o in orders if o["status"] == "PARTIALLY_FILLED"),
            "n_rejected": sum(1 for o in orders if o["status"] == "REJECTED"),
            "n_deferred": sum(1 for o in orders if o["status"] == "DEFERRED"),
            "reject_reasons": _count_by(orders, "reject_reason"),
        },
        "trades_today": {
            "n_trades": len(trades),
            "notional": sum(fnum(t["notional"]) for t in trades),
            "fees": sum(fnum(t["total_cost"]) for t in trades),
            "slippage": sum(fnum(t["slippage_cost"]) for t in trades),
        },
        "alerts": alerts,
        "risk": risk_snaps,
        "data_latest": {k: data.latest_dates().get(k) for k in ("stock_bars", "index_bars", "trade_calendar")},
    }


def _count_by(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        v = r.get(key)
        if v:
            out[str(v)] = out.get(str(v), 0) + 1
    return out


def daily_report_markdown(report: dict[str, Any]) -> str:
    d = report.get("digest", {})
    lines = [
        f"# Daily Paper Trading Report — {report['trading_date']} ({report['mode']})",
        "",
        f"- Generated (real clock): {report['generated_at']}",
        f"- Data latest: {report.get('data_latest')}",
        f"- Accounts: {len(report.get('accounts', []))} | orders today: {report['orders_today']['n_orders']} | trades today: {report['trades_today']['n_trades']} | risk alerts: {len(report.get('alerts', []))}",
        "",
        "## Answers to the 14 daily questions",
        "",
    ]
    for k, v in d.get("answers", {}).items():
        lines.append(f"- **{k}**: {v}")
    lines += ["", "## Accounts", "", "| account | strategy | type | equity | nav | daily | cumulative | positions | status |", "|---|---|---|---|---|---|---|---|---|"]
    for a in report.get("accounts", []):
        lines.append(
            f"| {a['account_id']} | {a['strategy_id']} | {a['account_type']} | {a['total_equity']:.2f} | {a['nav']:.6f} | {a['daily_return']} | {a['cumulative_return']:.4%} | {a['n_positions']} | {a['status']} |"
        )
    return "\n".join(lines) + "\n"
