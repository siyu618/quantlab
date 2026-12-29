"""Forward protocol v3: persistence-time proof for immutable predictions.

Publishing flow (two-phase, crash-honest):

1. Compute the prediction payload (``computed_at`` after selection).
2. Assemble the immutable payload with ``payload_created_at`` and
   ``persistence_started_at``, then write it write-once and fsync the file.
3. Commit the observation row to SQLite with provisional provenance
   ``INCONCLUSIVE`` and proof level ``V3_PERSISTENCE_UNCONFIRMED``; close the
   transaction and re-read the committed row from a fresh connection.
4. Sample ``persistence_confirmed_at`` from the real clock only AFTER the
   commit is visible and the payload file hash matches.
5. Append an immutable publication confirmation (file + DB row) and finalise
   provenance: ``TRUE_PROSPECTIVE`` iff
   ``source_data_available_at <= computed_at <= persistence_confirmed_at < target_execution_time``
   (plus valid cutoff/signal/target/weights); otherwise ``BACKFILLED`` (crossed
   the open) or ``INVALID`` (structural violation).  If the process crashes or
   persistence cannot be confirmed, the record stays ``INCONCLUSIVE`` forever:
   confirmation is NEVER backfilled later.

Existing v1/v2 records are never touched or upgraded by this module.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError
from quantlab.experiments.fingerprint import compute_implementation_fingerprint
from quantlab.forward.observation import (
    COST_MODEL,
    EVALUATION_PROTOCOL,
    STRATEGIES,
    STRATEGY_BY_ID,
    UNIVERSE_DEFINITION,
    ForwardImmutabilityError,
    _calendar,
    _data_available_dt,
    _db,
    _factor_matrix,
    _iso,
    _iso_ts,
    _latest_bar_date,
    _load_strategy,
    _next_trading_day,
    _parse_dt,
    _select_symbols,
    _target_open_dt,
    _write_json,
    _write_once,
    expected_latest_closed_day,
    forward_root,
    immutable_prediction_hash,
    init_forward,
)
from quantlab.timeutil import now_iso

FORWARD_SCHEMA_V3 = "quantlab.forward_observation.v3"
PROOF_LEVEL_CONFIRMED = "V3_PERSISTENCE_CONFIRMED"
PROOF_LEVEL_UNCONFIRMED = "V3_PERSISTENCE_UNCONFIRMED"


def _tick_factory(now: dt.datetime | None, clock: Callable[[], dt.datetime] | None) -> Callable[[], dt.datetime]:
    fixed_now = now.astimezone(dt.UTC) if now is not None else None

    def _tick() -> dt.datetime:
        if clock is not None:
            value = clock()
            parsed = _parse_dt(value)
            if parsed is None:
                raise QuantlabError(f"invalid clock value {value!r}")
            return parsed.astimezone(dt.UTC)
        if fixed_now is not None:
            return fixed_now
        return dt.datetime.now(dt.UTC)

    return _tick


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _classify_v3(
    *,
    started_at: dt.datetime,
    computed_at: dt.datetime,
    payload_created_at: dt.datetime,
    persistence_started_at: dt.datetime,
    persistence_confirmed_at: dt.datetime,
    source_data_available_at: dt.datetime,
    target_execution_time: dt.datetime,
    signal_date: dt.date,
    data_cutoff: dt.date,
    target_date: dt.date,
    next_trading_day: dt.date,
    has_weights: bool,
    weights_valid: bool,
) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if signal_date != data_cutoff:
        reasons.append("signal_date != data_cutoff")
    if target_date != next_trading_day or target_date <= signal_date:
        reasons.append("target date is not the next legal trading day after signal date")
    if started_at > computed_at:
        reasons.append("computed_at before started_at")
    if computed_at > payload_created_at:
        reasons.append("payload_created_at before computed_at")
    if payload_created_at > persistence_started_at:
        reasons.append("persistence_started_at before payload_created_at")
    if persistence_started_at > persistence_confirmed_at:
        reasons.append("persistence_confirmed_at before persistence_started_at")
    if computed_at < source_data_available_at:
        reasons.append("computed_at before source data availability")
    if persistence_confirmed_at < source_data_available_at:
        reasons.append("persistence_confirmed_at before source data availability")
    if not has_weights or not weights_valid:
        reasons.append("empty/invalid weights")
    if reasons:
        return "INVALID", reasons
    if persistence_confirmed_at < target_execution_time:
        return "TRUE_PROSPECTIVE", []
    return "BACKFILLED", ["persistence_confirmed_at at/after target_execution_time (strict boundary; not prospective)"]


def generate_forward_v3(
    store: Any,
    *,
    strategy_ids: list[str] | None = None,
    signal_date: dt.date | str | None = None,
    now: dt.datetime | None = None,
    clock: Callable[[], dt.datetime] | None = None,
    fault_inject: str | None = None,
) -> dict[str, Any]:
    """Publish immutable v3 predictions with real persistence-time confirmation."""
    from quantlab.engine.executor import OVERLAY_REL
    from quantlab.experiments.low_liquidity_research import load_research_panel

    _tick = _tick_factory(now, clock)
    started_at = _tick()
    init_forward(store)
    con = _db(store)
    con.isolation_level = None
    n_strat = con.execute("SELECT COUNT(*) FROM strategies").fetchone()[0]
    if n_strat == 0:
        con.close()
        raise QuantlabError("no forward strategies registered; run `quantlab forward register` first")

    calendar = _calendar(store)
    latest_bar = _latest_bar_date(store)
    if latest_bar is None:
        con.close()
        return {"status": "INSUFFICIENT_DATA", "blocker": "warehouse has no stock bars", "created": 0}
    sig_date = dt.date.fromisoformat(str(signal_date)) if signal_date else latest_bar
    target_date = _next_trading_day(calendar, sig_date)
    source_data_available_at = _data_available_dt(sig_date)
    target_execution_time = _target_open_dt(target_date)
    fp = compute_implementation_fingerprint()
    data_version = store.compute_data_version(record=False)

    overlay = None
    op = Path(store.settings.artifacts_dir) / OVERLAY_REL
    if op.exists():
        overlay = pl.read_parquet(op)
    panel = load_research_panel(
        store, start_date=sig_date, end_date=sig_date, warmup_calendar_days=400,
        label_buffer_days=20, float_shares_overlay=overlay,
    )
    row = panel.date_row(sig_date)
    if row is None:
        con.close()
        return {"status": "INSUFFICIENT_DATA", "blocker": f"signal date {sig_date} not in calendar", "created": 0}
    eligible = panel.eligibility(st_source="legacy", min_listing_days=250, exclude_st=True, require_tradable=True)[row]
    symbols = list(panel.symbols)
    ids = strategy_ids or [s["strategy_id"] for s in STRATEGIES]
    out_records: list[dict[str, Any]] = []
    counts = {"created": 0, "already_identical": 0, "already_unconfirmed": 0, "true": 0, "backfilled": 0, "invalid": 0, "inconclusive": 0, "insufficient": 0}
    expected_latest = expected_latest_closed_day(store, started_at)
    stale = expected_latest is not None and sig_date < expected_latest

    for sid in ids:
        if sid not in STRATEGY_BY_ID:
            con.close()
            raise QuantlabError(f"unknown forward strategy {sid!r}")
        sdef = STRATEGY_BY_ID[sid]
        version = sdef["strategy_version"]
        strat = _load_strategy(store, sid, version)
        values = _factor_matrix(panel, strat)[row]
        target_symbols, target_weights, target_scores = _select_symbols(strat, values, eligible, symbols, sig_date)
        has_weights = bool(target_weights) or strat["kind"] == "index"
        weights_valid = has_weights and ((sum(target_weights.values()) - 1.0) ** 2 <= 1e-12 if target_weights else True)
        computed_at = _tick()
        obs_id = hashlib.sha256(f"{sid}|{version}|{target_date.isoformat()}".encode()).hexdigest()[:16]
        expected_cost_rate = 0.0 if strat["kind"] in ("index", "theoretical_ew") else round(0.0003 + 0.0005 + 0.00025 + 0.00001, 6)
        payload_created_at = _tick()
        persistence_started_at = _tick()
        path = forward_root(store) / "predictions" / sid / f"{obs_id}.json"
        # check existing key first (idempotent / refuse conflict)
        existing = con.execute(
            "SELECT * FROM observations WHERE strategy_id=? AND strategy_version=? AND target_execution_date=?",
            (sid, version, target_date.isoformat()),
        ).fetchone()
        if existing is not None:
            ex_payload = json.loads(Path(existing["payload_path"]).read_text(encoding="utf-8"))
            if ex_payload.get("schema") != FORWARD_SCHEMA_V3:
                con.close()
                raise ForwardImmutabilityError(
                    f"existing non-v3 prediction for {sid} target {target_date}; refusing conflicting v3 overwrite"
                )
            # regenerate deterministic payload content for comparison (timestamps differ -> conflict)
            if ex_payload.get("started_at") != _iso_ts(started_at) or ex_payload.get("computed_at") != _iso_ts(computed_at):
                con.close()
                raise ForwardImmutabilityError(
                    f"conflicting forward v3 prediction for {sid} target {target_date}: existing immutable payload differs"
                )
            conf = con.execute("SELECT * FROM publication_confirmations WHERE observation_id=?", (existing["observation_id"],)).fetchone()
            if existing["provenance"] == "INCONCLUSIVE" or conf is None or not conf["confirmed"]:
                counts["already_unconfirmed"] += 1
                out_records.append({"strategy_id": sid, "observation_id": obs_id, "status": "already_unconfirmed_no_backfill", "provenance": existing["provenance"]})
            else:
                counts["already_identical"] += 1
                out_records.append({"strategy_id": sid, "observation_id": obs_id, "status": "already_identical", "provenance": existing["provenance"]})
            continue

        base_payload: dict[str, Any] = {
            "schema": FORWARD_SCHEMA_V3,
            "protocol_version": "v3",
            "observation_id": obs_id,
            "strategy_id": sid,
            "strategy_version": version,
            "strategy_content_hash": strat["strategy_content_hash"],
            "generated_at": _iso_ts(started_at),
            "started_at": _iso_ts(started_at),
            "computed_at": _iso_ts(computed_at),
            "payload_created_at": _iso_ts(payload_created_at),
            "persistence_started_at": _iso_ts(persistence_started_at),
            "source_data_available_at": _iso(source_data_available_at),
            "data_available_at": _iso(source_data_available_at),
            "data_cutoff": sig_date.isoformat(),
            "signal_date": sig_date.isoformat(),
            "target_execution_date": target_date.isoformat(),
            "target_execution_time": _iso(target_execution_time),
            "target_symbols": target_symbols,
            "target_weights": target_weights,
            "target_scores": target_scores,
            "n_eligible": int(eligible.sum()),
            "eligible_symbols_sha256": hashlib.sha256(",".join(sorted(symbols[i] for i in np.flatnonzero(eligible))).encode()).hexdigest(),
            "expected_cost": {"one_way_rate": expected_cost_rate, "model": COST_MODEL, "estimated_cost_ratio": expected_cost_rate * 2 if expected_cost_rate else 0.0, "note": "approximate; index/theoretical EW gross"},
            "execution_rules": {
                "price": "next_open", "entry_time": _iso(target_execution_time),
                "lot_size": 100, "board_lot_rules": True, "t_plus_one": True,
                "long_only": True, "leverage": "none", "slippage_bps": 5.0,
            },
            "source_data_hash": data_version,
            "source_code_hash": fp.fingerprint,
            "git_commit": fp.git_commit,
            "universe_definition": UNIVERSE_DEFINITION,
            "evaluation_protocol": EVALUATION_PROTOCOL,
            "observation_only": True,
            "no_broker_no_orders": True,
            "realized_execution": None,
            "realized_return": None,
            "provenance": "UNCONFIRMED",
            "provenance_reasons": ["persistence confirmation pending (publication_confirmations record is authoritative)"],
            "proof_level": PROOF_LEVEL_UNCONFIRMED,
            "persistence_confirmed_at": None,
            "lifecycle_status": "PENDING",
            "insufficient_reason": None,
        }
        payload = dict(base_payload)
        payload["immutable_prediction_hash"] = immutable_prediction_hash(payload)

        # Phase 2: persist immutable payload file first (write-once, fsync).
        # If an orphan payload file already exists from a previous crash before DB commit,
        # never confirm it retroactively: report unconfirmed and preserve the file.
        if path.exists():
            old_payload = json.loads(path.read_text(encoding="utf-8"))
            if old_payload.get("immutable_prediction_hash") == payload["immutable_prediction_hash"]:
                counts["created"] += 1
                counts["inconclusive"] += 1
                out_records.append({
                    "strategy_id": sid, "observation_id": obs_id,
                    "status": "orphan_payload_unconfirmed_no_backfill", "provenance": "INCONCLUSIVE",
                    "lifecycle_status": "INCONCLUSIVE",
                    "reason": "payload file exists without a committed observation row (previous crash); confirmation must never be backfilled",
                })
                continue
            con.close()
            raise ForwardImmutabilityError(f"orphan payload file {path} exists with different content; refusing overwrite")
        if fault_inject == "file_write_fail":
            con.close()
            raise OSError("simulated payload file write failure (fault_inject)")
        _write_once(path, payload)
        _fsync_dir(path.parent)

        # Phase 3: commit observation row with provisional INCONCLUSIVE provenance
        lifecycle = "PENDING"
        insufficient_reason = None
        if stale:
            lifecycle = "INSUFFICIENT_DATA"
            insufficient_reason = f"warehouse latest bar {sig_date} is older than latest closed trading day {expected_latest}"
        if not has_weights:
            lifecycle = "INSUFFICIENT_DATA"
            insufficient_reason = "no target symbols/weights available at signal date"
        if fault_inject == "db_commit_fail":
            con.close()
            raise sqlite3.OperationalError("simulated DB commit failure (fault_inject); orphan payload remains unconfirmed")
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute(
                """INSERT INTO observations (observation_id, strategy_id, strategy_version, signal_date,
                   target_execution_date, generated_at, data_available_at, data_cutoff, target_execution_time,
                   provenance, lifecycle_status, immutable_prediction_hash, source_data_hash, source_code_hash,
                   payload_path, insufficient_reason, created_at, started_at, computed_at, committed_at,
                   proof_level, payload_created_at, persistence_started_at, persistence_confirmed_at, source_data_available_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    obs_id, sid, version, sig_date.isoformat(), target_date.isoformat(), payload["generated_at"],
                    payload["data_available_at"], payload["data_cutoff"], payload["target_execution_time"],
                    "INCONCLUSIVE", lifecycle, payload["immutable_prediction_hash"], data_version, fp.fingerprint,
                    str(path), insufficient_reason, now_iso(), payload["started_at"], payload["computed_at"], None,
                    PROOF_LEVEL_UNCONFIRMED, payload["payload_created_at"], payload["persistence_started_at"], None,
                    payload["source_data_available_at"],
                ),
            )
            con.execute(
                "INSERT INTO events (ts, event, observation_id, detail_json) VALUES (?,?,?,?)",
                (now_iso(), "prediction_persisted_unconfirmed", obs_id, json.dumps({"payload_hash": payload["immutable_prediction_hash"]})),
            )
            con.execute("COMMIT")
        except Exception:
            with __import__("contextlib").suppress(Exception):
                con.execute("ROLLBACK")
            con.close()
            raise

        # Phase 4: crash simulation or confirmation
        if fault_inject == "crash_after_commit":
            con.close()
            counts["created"] += 1
            counts["inconclusive"] += 1
            out_records.append({"strategy_id": sid, "observation_id": obs_id, "status": "written_unconfirmed_crash_after_commit", "provenance": "INCONCLUSIVE", "lifecycle_status": lifecycle})
            continue
        confirmed_ok = False
        confirmed_at: dt.datetime | None = None
        confirm_reasons: list[str] = []
        try:
            # verify commit visible from a fresh connection and file hash matches
            check_con = sqlite3.connect(str(forward_root(store) / "forward.sqlite"), timeout=30.0)
            row_chk = check_con.execute("SELECT immutable_prediction_hash FROM observations WHERE observation_id=?", (obs_id,)).fetchone()
            check_con.close()
            file_hash = immutable_prediction_hash(json.loads(path.read_text(encoding="utf-8")))
            if row_chk is None or row_chk[0] != payload["immutable_prediction_hash"] or file_hash != payload["immutable_prediction_hash"]:
                raise RuntimeError("post-commit verification failed (row/file hash mismatch)")
            _fsync_dir(path.parent)
            confirmed_at = _tick()
            confirmed_ok = True
        except Exception as exc:  # noqa: BLE001
            confirm_reasons.append(f"persistence confirmation failed: {type(exc).__name__}: {exc}")
        if fault_inject == "confirmation_interrupt":
            confirmed_ok = False
            confirm_reasons.append("simulated interruption before confirmation (fault_inject)")

        if not confirmed_ok or confirmed_at is None:
            # stays INCONCLUSIVE; append an unconfirmed audit event only (never backfill)
            con.execute(
                "INSERT INTO publication_events (observation_id, ts, event, detail_json) VALUES (?,?,?,?)",
                (obs_id, now_iso(), "confirmation_failed", json.dumps({"reasons": confirm_reasons, "persistence_confirmed_at": None})),
            )
            con.close()
            counts["created"] += 1
            counts["inconclusive"] += 1
            out_records.append({"strategy_id": sid, "observation_id": obs_id, "status": "written_unconfirmed", "provenance": "INCONCLUSIVE", "lifecycle_status": lifecycle, "reasons": confirm_reasons})
            continue

        prov, reasons = _classify_v3(
            started_at=started_at, computed_at=computed_at, payload_created_at=payload_created_at,
            persistence_started_at=persistence_started_at, persistence_confirmed_at=confirmed_at,
            source_data_available_at=source_data_available_at, target_execution_time=target_execution_time,
            signal_date=sig_date, data_cutoff=sig_date, target_date=target_date,
            next_trading_day=_next_trading_day(calendar, sig_date),
            has_weights=has_weights, weights_valid=weights_valid,
        )
        if stale and prov == "TRUE_PROSPECTIVE":
            # stale data cannot be a valid prospective signal for the latest session
            prov = "INVALID"
            reasons = [*reasons, "stale warehouse data at generation time"]
        proof_level = PROOF_LEVEL_CONFIRMED
        confirmation = {
            "schema": "quantlab.forward_publication_confirmation.v1",
            "observation_id": obs_id,
            "strategy_id": sid,
            "strategy_version": version,
            "target_execution_date": target_date.isoformat(),
            "payload_path": str(path),
            "payload_hash": payload["immutable_prediction_hash"],
            "started_at": payload["started_at"],
            "computed_at": payload["computed_at"],
            "payload_created_at": payload["payload_created_at"],
            "persistence_started_at": payload["persistence_started_at"],
            "persistence_confirmed_at": _iso_ts(confirmed_at),
            "source_data_available_at": payload["source_data_available_at"],
            "target_execution_time": payload["target_execution_time"],
            "provenance": prov,
            "provenance_reasons": reasons,
            "proof_level": proof_level,
            "confirmation_method": "sqlite commit visible on fresh connection + payload file sha256 verified + fsync; confirmed_at sampled from real clock after commit",
            "confirmed": True,
            "recorded_at": now_iso(),
        }
        cpath = forward_root(store) / "publications" / f"{obs_id}.json"
        if fault_inject == "confirmation_write_fail":
            con.execute(
                "INSERT INTO publication_events (observation_id, ts, event, detail_json) VALUES (?,?,?,?)",
                (obs_id, now_iso(), "confirmation_write_failed", json.dumps({"provenance": "INCONCLUSIVE"})),
            )
            con.close()
            counts["created"] += 1
            counts["inconclusive"] += 1
            out_records.append({"strategy_id": sid, "observation_id": obs_id, "status": "written_unconfirmed", "provenance": "INCONCLUSIVE", "lifecycle_status": lifecycle})
            continue
        try:
            _write_once(cpath, confirmation)
            _fsync_dir(cpath.parent)
            con.execute("BEGIN IMMEDIATE")
            con.execute(
                """INSERT INTO publication_confirmations (observation_id, strategy_id, target_execution_date,
                   payload_path, payload_hash, persistence_started_at, persistence_confirmed_at, confirmed,
                   provenance, proof_level, confirmation_path, detail_json)
                   VALUES (?,?,?,?,?,?,?,1,?,?,?,?)""",
                (
                    obs_id, sid, target_date.isoformat(), str(path), payload["immutable_prediction_hash"],
                    payload["persistence_started_at"], confirmation["persistence_confirmed_at"], prov,
                    proof_level, str(cpath), json.dumps({"reasons": reasons, "fingerprint": fp.fingerprint}),
                ),
            )
            con.execute(
                "UPDATE observations SET provenance=?, proof_level=?, persistence_confirmed_at=? WHERE observation_id=?",
                (prov, proof_level, confirmation["persistence_confirmed_at"], obs_id),
            )
            con.execute(
                "INSERT INTO publication_events (observation_id, ts, event, detail_json) VALUES (?,?,?,?)",
                (obs_id, confirmation["recorded_at"], "publication_confirmed", json.dumps({"provenance": prov, "proof_level": proof_level})),
            )
            con.execute("COMMIT")
        except Exception:
            with __import__("contextlib").suppress(Exception):
                con.execute("ROLLBACK")
            con.close()
            raise
        counts["created"] += 1
        if prov == "TRUE_PROSPECTIVE":
            counts["true"] += 1
        elif prov == "BACKFILLED":
            counts["backfilled"] += 1
        else:
            counts["invalid"] += 1
        if lifecycle == "INSUFFICIENT_DATA":
            counts["insufficient"] += 1
        out_records.append({
            "strategy_id": sid, "observation_id": obs_id, "status": "written",
            "provenance": prov, "proof_level": proof_level, "lifecycle_status": lifecycle,
            "persistence_confirmed_at": confirmation["persistence_confirmed_at"],
        })

    con.close()
    result = {
        "schema": "quantlab.forward_generate_v3.v1",
        "protocol_version": "v3",
        "status": "INSUFFICIENT_DATA" if stale else ("OK" if counts["invalid"] == 0 else "PARTIAL_INVALID"),
        "signal_date": sig_date.isoformat(),
        "target_execution_date": target_date.isoformat(),
        "target_execution_time": _iso(target_execution_time),
        "started_at": _iso_ts(started_at),
        "source_data_available_at": _iso(source_data_available_at),
        "created": counts["created"],
        "already_identical": counts["already_identical"],
        "already_unconfirmed": counts["already_unconfirmed"],
        "n_true_prospective": counts["true"],
        "n_backfilled": counts["backfilled"],
        "n_invalid": counts["invalid"],
        "n_inconclusive": counts["inconclusive"],
        "n_insufficient_data": counts["insufficient"],
        "true_prospective_requires": f"source_data_available_at <= computed_at <= persistence_confirmed_at < {_iso(target_execution_time)}",
        "records": out_records,
    }
    _write_json(forward_root(store) / "reports" / f"generate_v3_{sig_date.isoformat()}.json", result)
    return result
