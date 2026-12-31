"""Unified read-only Forward Summary Service (Phase 8.3.2).

Two independent forward tracks are reported **separately** and never merged or
re-counted:

* ``CONTINUOUS_PAPER_ACCOUNT_FORWARD`` — legacy ``artifacts/forward/forward.sqlite``
  signal-observation ledger (9 strategies, TRUE_PROSPECTIVE / BACKFILLED).
* ``DAILY_FACTOR_OBSERVATION_V3`` — ``artifacts/paper/daily_observation/daily.sqlite``
  persistence-confirmed V3 daily full-cross-section factor observations (observation
  only: no paper orders, never paper positions).

Counts are always read directly from the databases with read-only SQLite URIs.
No record is created, migrated, deleted or re-labelled.  Pending and missed
records stay pending/missed; legacy INSUFFICIENT_DATA evaluations are preserved
and never counted as valid realised returns.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.paper.util import iso_ts

FORWARD_SUMMARY_SCHEMA = "quantlab.forward_summary.v2"
TRACK_LEGACY = "CONTINUOUS_PAPER_ACCOUNT_FORWARD"
TRACK_DAILY_V3 = "DAILY_FACTOR_OBSERVATION_V3"

PENDING_STATES = ("PENDING", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT", "WAITING_FOR_DATA", "FROZEN")
FAILED_STATES = ("FAILED", "BLOCKED", "ERROR")


def _f(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return v


def _ro(db: Path) -> sqlite3.Connection | None:
    if not db.exists():
        return None
    from quantlab.paper.db import read_only_uri

    con = sqlite3.connect(read_only_uri(db), uri=True, timeout=10.0)
    con.row_factory = sqlite3.Row
    return con


def _tables(con: sqlite3.Connection) -> set[str]:
    return {str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def _rows(con: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    if table not in _tables(con):
        return []
    return [dict(r) for r in con.execute(f"SELECT * FROM {table}").fetchall()]


def _calendar(store: Any) -> list[dt.date]:
    """Load the trading calendar from a full DataStore or a settings-only wrapper (read-only)."""
    if store is None:
        return []
    try:
        from quantlab.paper.data import MarketData

        if hasattr(store, "read_dataset"):
            return list(MarketData(store).calendar())
        from quantlab.storage.store import DataStore

        return list(MarketData(DataStore(store.settings)).calendar())
    except Exception:  # noqa: BLE001
        return []


def _latest_data_dates(store: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"latest_stock_date": None, "latest_index_date": None, "data_version": None}
    if store is None:
        return out
    try:
        meta_db = Path(store.settings.data_dir) / "meta.sqlite"
    except Exception:  # noqa: BLE001
        return out
    if not meta_db.exists():
        return out
    try:
        con = sqlite3.connect(_ro_uri(meta_db), uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            tables = _tables(con)
            if "dataset_files" in tables:
                for ds, key in (("stock_bars", "latest_stock_date"), ("index_bars", "latest_index_date")):
                    r = con.execute("SELECT MAX(max_date) d FROM dataset_files WHERE dataset=?", (ds,)).fetchone()
                    if r and r["d"]:
                        out[key] = str(r["d"])[:10]
            if "data_versions" in tables:
                r = con.execute("SELECT version_id FROM data_versions ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
                if r:
                    out["data_version"] = r["version_id"]
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        pass
    return out


def _ro_uri(p: Path) -> str:
    from quantlab.paper.db import read_only_uri

    return read_only_uri(p)


def _account_schedules(store: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if store is None:
        return out
    try:
        db = Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite"
    except Exception:  # noqa: BLE001
        return out
    con = _ro(db)
    if con is None:
        return out
    try:
        if "accounts" in _tables(con):
            for r in con.execute("SELECT account_id, strategy_id, rebalance_frequency, rebalance_every_n FROM accounts ORDER BY account_id").fetchall():
                sid = str(r["strategy_id"])
                freq = str(r["rebalance_frequency"] or "weekly")
                every = int(r["rebalance_every_n"] or (1 if freq == "daily" else 5))
                out.setdefault(sid, {"frequency": freq, "every_n": every, "custom_dates": []})
    finally:
        con.close()
    return out


def _effective_legacy_state(o: dict[str, Any], attempts: list[dict[str, Any]], evals: list[dict[str, Any]]) -> str:
    if attempts:
        last = sorted(attempts, key=lambda a: str(a.get("created_at") or a.get("attempted_at") or ""))[-1]
        if last.get("lifecycle_state"):
            return str(last["lifecycle_state"])
    if evals:
        return str(evals[-1].get("status") or "UNKNOWN")
    return str(o.get("lifecycle_status") or "UNKNOWN")


def legacy_forward_summary(store: Any) -> dict[str, Any]:
    """Track A: legacy forward.sqlite continuous paper account forward ledger."""
    from quantlab.operations.runtime_export import count_forward_outcomes

    arts = Path(store.settings.artifacts_dir) if store is not None else Path("artifacts")
    db = arts / "forward" / "forward.sqlite"
    con = _ro(db)
    if con is None:
        return {
            "track": TRACK_LEGACY, "source": "forward.sqlite", "available": False, "reason": "legacy forward ledger not found",
            "frozen_count": 0, "evaluated_count": 0, "partially_evaluated_count": 0, "pending_count": 0,
            "missed_count": 0, "failed_count": 0, "valid_realized_return_count": 0,
            "latest_signal_date": None, "latest_evaluation_date": None, "signal_date": None,
            "target_execution_date": None, "data_cutoff": None, "provenance": "legacy_forward_observation",
            "proof_grade": None, "data_version": None, "per_day": [], "by_provenance": {}, "proof_grade_counts": {},
        }
    try:
        tables = _tables(con)
        obs = _rows(con, "observations")
        evals = _rows(con, "evaluations")
        attempts = _rows(con, "evaluation_attempts")
        confirmations = _rows(con, "publication_confirmations") if "publication_confirmations" in tables else []
    finally:
        con.close()
    conf_map = {str(c["observation_id"]): c for c in confirmations}
    ev_by: dict[str, list[dict[str, Any]]] = {}
    for e in evals:
        ev_by.setdefault(str(e["observation_id"]), []).append(e)
    att_by: dict[str, list[dict[str, Any]]] = {}
    for a in attempts:
        att_by.setdefault(str(a["observation_id"]), []).append(a)
    outcomes = count_forward_outcomes(obs, evals, attempts)
    valid_ids = set(outcomes.get("valid_observation_ids") or [])

    by_prov: dict[str, dict[str, int]] = {}
    proof_counts: dict[str, int] = {}
    evaluated = partial = pending = missed = failed = insufficient = 0
    latest_eval_at: list[str] = []
    per_day: dict[str, dict[str, Any]] = {}
    for o in obs:
        oid = str(o["observation_id"])
        prov = str(o.get("provenance") or "UNKNOWN")
        eff = _effective_legacy_state(o, att_by.get(oid, []), ev_by.get(oid, []))
        ls = str(o.get("lifecycle_status") or "")
        bp = by_prov.setdefault(prov, {"frozen": 0, "evaluated": 0, "partially_evaluated": 0, "pending": 0, "valid_realized_returns": 0})
        bp["frozen"] += 1
        is_eval = eff == "EVALUATED"
        is_partial = eff == "PARTIALLY_EVALUATED"
        is_pending = eff in PENDING_STATES or ls in PENDING_STATES
        is_missed = eff == "MISSED" or ls == "MISSED"
        is_failed = eff in FAILED_STATES or ls in FAILED_STATES
        is_insuff = eff == "INSUFFICIENT_DATA" or ls == "INSUFFICIENT_DATA"
        evaluated += int(is_eval)
        partial += int(is_partial)
        pending += int(is_pending and not is_eval and not is_partial)
        missed += int(is_missed)
        failed += int(is_failed)
        insufficient += int(is_insuff)
        if is_eval:
            bp["evaluated"] += 1
        if is_partial:
            bp["partially_evaluated"] += 1
        if is_pending and not is_eval and not is_partial:
            bp["pending"] += 1
        if oid in valid_ids:
            bp["valid_realized_returns"] += 1
        # proof grade
        c = conf_map.get(oid)
        if o.get("provenance") == "INVALID" or ls == "INVALID":
            pg = "INVALID"
        elif c and c.get("confirmed") and c.get("proof_level") == "V3_PERSISTENCE_CONFIRMED":
            pg = "PERSISTENCE_CONFIRMED_V3"
        elif o.get("computed_at") or o.get("persistence_confirmed_at") or o.get("committed_at"):
            pg = "LEGACY_V2"
        else:
            pg = "LEGACY_V1"
        proof_counts[pg] = proof_counts.get(pg, 0) + 1
        for a in att_by.get(oid, []):
            if a.get("attempted_at") or a.get("created_at"):
                latest_eval_at.append(str(a.get("attempted_at") or a.get("created_at")))
        for e in ev_by.get(oid, []):
            if e.get("evaluated_at"):
                latest_eval_at.append(str(e["evaluated_at"]))
        sd = str(o.get("signal_date"))[:10] if o.get("signal_date") else None
        td = str(o.get("target_execution_date"))[:10] if o.get("target_execution_date") else None
        key = f"{sd}|{td}"
        day = per_day.setdefault(key, {
            "signal_date": sd, "target_execution_date": td, "data_cutoff": str(o.get("data_cutoff"))[:10] if o.get("data_cutoff") else sd,
            "frozen": 0, "evaluated": 0, "partially_evaluated": 0, "pending": 0, "missed": 0,
            "true_prospective": 0, "backfilled": 0, "valid_realized_returns": 0, "provenance": {},
        })
        day["frozen"] += 1
        day["provenance"][prov] = day["provenance"].get(prov, 0) + 1
        if prov == "TRUE_PROSPECTIVE":
            day["true_prospective"] += 1
        elif prov == "BACKFILLED":
            day["backfilled"] += 1
        day["evaluated"] += int(is_eval)
        day["partially_evaluated"] += int(is_partial)
        day["pending"] += int(is_pending and not is_eval and not is_partial)
        day["missed"] += int(is_missed)
        day["valid_realized_returns"] += int(oid in valid_ids)

    signals = sorted(str(o.get("signal_date"))[:10] for o in obs if o.get("signal_date"))
    targets = sorted(str(o.get("target_execution_date"))[:10] for o in obs if o.get("target_execution_date"))
    cutoffs = sorted(str(o.get("data_cutoff"))[:10] for o in obs if o.get("data_cutoff"))
    schedule = _legacy_missed_schedule(store, obs)
    latest_signal = signals[-1] if signals else None
    latest_target = targets[-1] if targets else None
    return {
        "track": TRACK_LEGACY,
        "source": "artifacts/forward/forward.sqlite",
        "model": "signal_observation_ledger (9 registered strategies; prediction write-once; independent evaluations)",
        "cadence": "weekly_rebalance_anchor (paper account rebalance_frequency/every_n; NOT daily)",
        "available": True,
        "provenance": "legacy_forward_observation",
        "proof_grade": "LEGACY_V2" if proof_counts.get("LEGACY_V2") else ("LEGACY_V1" if proof_counts.get("LEGACY_V1") else "UNKNOWN"),
        "proof_grade_counts": dict(sorted(proof_counts.items())),
        "signal_date": latest_signal,
        "target_execution_date": latest_target,
        "data_cutoff": cutoffs[-1] if cutoffs else latest_signal,
        "frozen_count": len(obs),
        "evaluated_count": evaluated,
        "partially_evaluated_count": partial,
        "pending_count": pending,
        "missed_count": missed + int(schedule.get("n_missed", 0)),
        "failed_count": failed,
        "insufficient_data_count": insufficient,
        "valid_realized_return_count": int(outcomes.get("valid_realized_returns", 0)),
        "evaluation_records": int(outcomes.get("evaluation_records", 0)),
        "legacy_insufficient_data_evaluation_records": sum(1 for e in evals if str(e.get("status")) == "INSUFFICIENT_DATA"),
        "duplicate_conflicts": len(outcomes.get("duplicate_conflicts") or []),
        "latest_signal_date": latest_signal,
        "latest_evaluation_date": max(latest_eval_at) if latest_eval_at else None,
        "data_version": None,
        "data_version_note": "legacy forward.sqlite observations carry no data_version column",
        "by_provenance": {k: v for k, v in sorted(by_prov.items())},
        "true_prospective_count": sum(1 for o in obs if o.get("provenance") == "TRUE_PROSPECTIVE"),
        "backfilled_count": sum(1 for o in obs if o.get("provenance") == "BACKFILLED"),
        "invalid_count": sum(1 for o in obs if o.get("provenance") == "INVALID" or o.get("lifecycle_status") == "INVALID"),
        "per_day": sorted(per_day.values(), key=lambda x: (str(x.get("signal_date") or ""), str(x.get("target_execution_date") or ""))),
        "missed_schedule": schedule,
        "note": (
            "legacy INSUFFICIENT_DATA evaluation rows are preserved and excluded from valid realised returns; "
            "BACKFILLED records are never true prospective evidence; missed targets are judged by the weekly rebalance cadence"
        ),
    }


def _legacy_missed_schedule(store: Any, obs: list[dict[str, Any]]) -> dict[str, Any]:
    if not obs or store is None:
        return {"n_missed": 0, "missed": [], "expected_recent_targets": 0, "schedule": None}
    from quantlab.paper.signals import expected_target_dates

    calendar = _calendar(store)
    latest = _latest_data_dates(store)
    latest_bar_s = latest.get("latest_stock_date") or latest.get("latest_index_date")
    if not calendar or not latest_bar_s:
        return {"n_missed": 0, "missed": [], "expected_recent_targets": 0, "schedule": None, "reason": "calendar/data latest date unavailable"}
    latest_bar = dt.date.fromisoformat(str(latest_bar_s)[:10])
    earliest = min(dt.date.fromisoformat(str(o["signal_date"])[:10]) for o in obs if o.get("signal_date"))
    window = [d for d in calendar if earliest < d <= latest_bar][-30:]
    window_set = set(window)
    by_key = {(str(o["strategy_id"]), str(o["strategy_version"]), str(o["target_execution_date"])[:10]) for o in obs}
    schedules = _account_schedules(store)
    strategies = sorted({(str(o["strategy_id"]), str(o["strategy_version"])) for o in obs})
    missed: list[dict[str, Any]] = []
    expected_count = 0
    for sid, ver in strategies:
        sched = schedules.get(sid) or {"frequency": "weekly", "every_n": 5, "custom_dates": []}
        sig_dates = [dt.date.fromisoformat(str(o["signal_date"])[:10]) for o in obs if str(o["strategy_id"]) == sid and o.get("signal_date")]
        anchor = min(sig_dates) if sig_dates else earliest
        targets = [
            t for t in expected_target_dates(
                calendar, anchor, latest_bar,
                frequency=str(sched.get("frequency") or "weekly"),
                every_n=int(sched.get("every_n") or 5),
                custom_dates=sched.get("custom_dates") or None,
            )
            if t in window_set
        ]
        expected_count += len(targets)
        for t in targets:
            if (sid, ver, t.isoformat()) not in by_key:
                missed.append({"strategy_id": sid, "strategy_version": ver, "target_execution_date": t.isoformat(), "status": "MISSED", "expected_schedule": f"{sched.get('frequency')}:{sched.get('every_n')}"})
    return {
        "n_missed": len(missed), "missed": missed, "expected_recent_targets": expected_count,
        "schedule": "paper_account_rebalance_cadence", "window_start": window[0].isoformat() if window else None,
        "window_end": window[-1].isoformat() if window else None,
        "latest_data_date": latest_bar.isoformat(),
    }


def daily_observation_summary(store: Any) -> dict[str, Any]:
    """Track B: V3 daily full-cross-section factor observations (daily.sqlite)."""
    from quantlab.paper.signals import expected_target_dates

    arts = Path(store.settings.artifacts_dir) if store is not None else Path("artifacts")
    db = arts / "paper" / "daily_observation" / "daily.sqlite"
    con = _ro(db)
    if con is None:
        return {
            "track": TRACK_DAILY_V3, "source": "artifacts/paper/daily_observation/daily.sqlite", "available": False,
            "reason": "daily observation database not found", "frozen_count": 0, "evaluated_count": 0,
            "partially_evaluated_count": 0, "pending_count": 0, "missed_count": 0, "failed_count": 0,
            "valid_realized_return_count": 0, "latest_signal_date": None, "latest_evaluation_date": None,
            "signal_date": None, "target_execution_date": None, "data_cutoff": None, "provenance": None,
            "proof_grade": None, "data_version": None, "per_day": [], "by_provenance": {}, "proof_grade_counts": {},
        }
    try:
        tables = _tables(con)
        obs = _rows(con, "daily_observations") if "daily_observations" in tables else []
        evals = _rows(con, "daily_evaluations") if "daily_evaluations" in tables else []
    finally:
        con.close()
    ev_by: dict[str, dict[str, Any]] = {str(e["observation_id"]): e for e in evals}
    by_prov: dict[str, int] = {}
    proof_counts: dict[str, int] = {}
    evaluated = partial = pending = missed = failed = valid_returns = 0
    latest_eval_at: list[str] = []
    per_day: dict[tuple[str, str], dict[str, Any]] = {}
    by_strategy: dict[str, int] = {}
    for o in obs:
        oid = str(o["observation_id"])
        prov = str(o.get("provenance") or "UNKNOWN")
        pg = str(o.get("proof_grade") or "UNKNOWN")
        by_prov[prov] = by_prov.get(prov, 0) + 1
        proof_counts[pg] = proof_counts.get(pg, 0) + 1
        ev = ev_by.get(oid)
        ev_status = str(ev.get("status") or "EVALUATED") if ev is not None else None
        is_eval = ev_status == "EVALUATED"
        is_partial = ev_status == "PARTIALLY_EVALUATED"
        is_failed = ev_status in FAILED_STATES
        is_missed = ev_status == "MISSED" or str(o.get("status") or "") == "MISSED"
        is_pending = ev is None and not is_missed
        if is_eval:
            evaluated += 1
        elif is_partial:
            partial += 1
        elif is_pending:
            pending += 1
        if is_missed:
            missed += 1
        if is_failed:
            failed += 1
        has_return = False
        if ev is not None:
            if ev.get("evaluated_at"):
                latest_eval_at.append(str(ev["evaluated_at"]))
            with contextlib.suppress(Exception):
                payload = json.loads(ev.get("payload_json") or "{}")
                fr = payload.get("forward_returns") or {}
                has_return = any(_f(v) is not None for v in fr.values()) or _f(payload.get("next_open_return")) is not None
        if is_eval and has_return:
            valid_returns += 1
        sd = str(o.get("signal_date"))[:10] if o.get("signal_date") else None
        td = str(o.get("target_execution_date"))[:10] if o.get("target_execution_date") else None
        key = (str(sd), str(td))
        day = per_day.setdefault(key, {
            "signal_date": sd, "target_execution_date": td,
            "data_cutoff": str(o.get("data_cutoff"))[:10] if o.get("data_cutoff") else sd,
            "data_version": o.get("data_version"), "frozen": 0, "evaluated": 0, "partially_evaluated": 0,
            "pending": 0, "missed": 0, "valid_realized_returns": 0, "provenance": prov, "proof_grade": pg,
            "evaluated_at": ev.get("evaluated_at") if ev else None, "strategies": [], "n_symbols": 0,
        })
        day["frozen"] += 1
        day["strategies"].append(str(o.get("strategy_id")))
        day["n_symbols"] = max(int(day.get("n_symbols") or 0), int(o.get("n_symbols") or 0))
        day["evaluated"] += int(is_eval)
        day["partially_evaluated"] += int(is_partial)
        day["pending"] += int(is_pending)
        day["missed"] += int(is_missed)
        day["valid_realized_returns"] += int(is_eval and has_return)
        by_strategy[str(o.get("strategy_id"))] = by_strategy.get(str(o.get("strategy_id")), 0) + 1

    signals = sorted(str(o.get("signal_date"))[:10] for o in obs if o.get("signal_date"))
    targets = sorted(str(o.get("target_execution_date"))[:10] for o in obs if o.get("target_execution_date"))
    cutoffs = sorted(str(o.get("data_cutoff"))[:10] for o in obs if o.get("data_cutoff"))
    dvs = sorted({str(o.get("data_version")) for o in obs if o.get("data_version")})
    # Missed daily schedule: expected daily target dates up to the latest data date with no observation.
    latest = _latest_data_dates(store)
    calendar = _calendar(store)
    missed_schedule: list[dict[str, Any]] = []
    expected_recent = 0
    if obs and calendar:
        latest_bar_s = latest.get("latest_stock_date") or latest.get("latest_index_date")
        if latest_bar_s:
            latest_bar = dt.date.fromisoformat(str(latest_bar_s)[:10])
            anchor = dt.date.fromisoformat(signals[0])
            expected = expected_target_dates(calendar, anchor, latest_bar, frequency="daily", every_n=1)
            present = {str(o.get("target_execution_date"))[:10] for o in obs}
            expected_recent = len(expected)
            for t in expected:
                if t.isoformat() not in present:
                    missed_schedule.append({"target_execution_date": t.isoformat(), "status": "MISSED", "expected_schedule": "daily"})
    latest_signal = signals[-1] if signals else None
    return {
        "track": TRACK_DAILY_V3,
        "source": "artifacts/paper/daily_observation/daily.sqlite",
        "model": "full_cross_section_factor_observation_v3 (observation-only; no paper orders, no positions)",
        "cadence": "daily_trading_day (frozen before target open; evaluation on target execution date)",
        "available": True,
        "provenance": sorted(by_prov.keys())[0] if len(by_prov) == 1 else (",".join(sorted(by_prov.keys())) or None),
        "provenance_counts": dict(sorted(by_prov.items())),
        "proof_grade": sorted(proof_counts.keys())[0] if len(proof_counts) == 1 else (",".join(sorted(proof_counts.keys())) or None),
        "proof_grade_counts": dict(sorted(proof_counts.items())),
        "signal_date": latest_signal,
        "target_execution_date": targets[-1] if targets else None,
        "data_cutoff": cutoffs[-1] if cutoffs else latest_signal,
        "frozen_count": len(obs),
        "evaluated_count": evaluated,
        "partially_evaluated_count": partial,
        "pending_count": pending,
        "missed_count": missed + len(missed_schedule),
        "failed_count": failed,
        "valid_realized_return_count": valid_returns,
        "latest_signal_date": latest_signal,
        "latest_evaluation_date": max(latest_eval_at) if latest_eval_at else None,
        "data_version": dvs[-1] if len(dvs) == 1 else (",".join(dvs) if dvs else None),
        "data_versions": dvs,
        "by_provenance": dict(sorted(by_prov.items())),
        "by_strategy": dict(sorted(by_strategy.items())),
        "per_day": sorted(per_day.values(), key=lambda x: (str(x.get("signal_date") or ""), str(x.get("target_execution_date") or ""))),
        "missed_schedule": {"n_missed": len(missed_schedule), "missed": missed_schedule, "expected_recent_targets": expected_recent, "schedule": "daily", "latest_data_date": latest.get("latest_stock_date") or latest.get("latest_index_date")},
        "note": "daily factor observations are frozen full eligible cross-sections for Rank IC / decay research; they are not paper orders and never paper positions",
    }


def forward_summary(store: Any = None) -> dict[str, Any]:
    """Combined read-only view of the two independent forward tracks (never merged)."""
    legacy = legacy_forward_summary(store)
    daily = daily_observation_summary(store)
    return {
        "schema": FORWARD_SUMMARY_SCHEMA,
        "generated_at": iso_ts(),
        "read_only": True,
        "tracks": {TRACK_LEGACY: legacy, TRACK_DAILY_V3: daily},
        "track_order": [TRACK_LEGACY, TRACK_DAILY_V3],
        "separation": {
            "independent_models": True,
            "merged_counts": False,
            "rule": "Track counts are never summed or conflated; legacy BACKFILLED records are not true prospective; daily observations are not paper orders; V3 records never impersonate legacy records.",
        },
        "headline": {
            "legacy_frozen": legacy.get("frozen_count"),
            "legacy_true_prospective": legacy.get("true_prospective_count"),
            "legacy_backfilled": legacy.get("backfilled_count"),
            "legacy_evaluated": legacy.get("evaluated_count"),
            "legacy_partially_evaluated": legacy.get("partially_evaluated_count"),
            "legacy_valid_realized_returns": legacy.get("valid_realized_return_count"),
            "daily_v3_frozen": daily.get("frozen_count"),
            "daily_v3_evaluated": daily.get("evaluated_count"),
            "daily_v3_pending": daily.get("pending_count"),
            "daily_v3_proof_grade": daily.get("proof_grade"),
        },
        "note": "two independent forward tracks reported separately; no records are created, deleted or re-labelled by this read-only service",
    }


__all__ = [
    "FORWARD_SUMMARY_SCHEMA", "TRACK_LEGACY", "TRACK_DAILY_V3", "legacy_forward_summary",
    "daily_observation_summary", "forward_summary",
]
