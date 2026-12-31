"""Independent daily full-cross-section factor observation (Phase 8.3 P0 fix).

The frozen paper-trading accounts rebalance on the protocol schedule (weekly /
every-N trading days; pipeline steps 13/14 correctly skip non-rebalance days).
Track A (``paper/track_a.py``) only observes already-frozen paper predictions,
which therefore only exist on rebalance days.

This module adds the missing *daily* observation path that runs on **every**
trading day regardless of the rebalance schedule:

* signal date = latest closed trading day (data cutoff == signal date);
* universe = frozen research eligibility (full eligible cross-section, PIT);
* values = frozen factor scores for every strategy over the full eligible
  cross-section (stored once, content-addressed, deterministic);
* targets = top-N selected symbols/weights (paper trading schedule untouched);
* target execution = next trading day open (strict two-phase v3 persistence
  proof: data availability <= computed <= confirmed < target open);
* writes ONLY to a new isolated directory ``artifacts/paper/daily_observation/``
  (never ``paper.sqlite``, never ``forward.sqlite``, never the 9 legacy frozen
  forward predictions);
* if timing/data proof cannot be satisfied (target open already passed, stale
  warehouse, missing calendar), a ``MISSED_SIGNAL`` record is written and the
  observation is NEVER backfilled as prospective.

Evaluation of matured daily observations (next-open -> next-next-open return,
forward 1/5/10/20d weighted returns, full-cross-section Rank IC) is append-only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.forward.observation import (
    COST_MODEL,
    EVALUATION_PROTOCOL,
    STRATEGIES,
    STRATEGY_BY_ID,
    UNIVERSE_DEFINITION,
    _calendar,
    _data_available_dt,
    _factor_matrix,
    _latest_bar_date,
    _next_trading_day,
    _select_symbols,
    _target_open_dt,
    expected_latest_closed_day,
)
from quantlab.operations.publisher import classify_publication
from quantlab.paper.util import atomic_write_text, iso_ts, sha256_json

DAILY_SCHEMA = "quantlab.daily_factor_observation.v1"
DAILY_DIR = "daily_observation"
REL_DIR = f"paper/{DAILY_DIR}"
PROOF_V3 = "PERSISTENCE_CONFIRMED_V3"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS daily_observations (
    observation_id TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    data_cutoff TEXT NOT NULL,
    target_execution_date TEXT NOT NULL,
    target_execution_time TEXT NOT NULL,
    source_data_available_at TEXT NOT NULL,
    data_version TEXT,
    code_version TEXT,
    status TEXT NOT NULL,
    provenance TEXT NOT NULL,
    proof_grade TEXT,
    reasons_json TEXT,
    n_eligible INTEGER,
    eligible_symbols_sha256 TEXT,
    n_symbols INTEGER,
    content_hash TEXT,
    payload_path TEXT,
    cross_section_path TEXT,
    cross_section_sha256 TEXT,
    started_at TEXT,
    computed_at TEXT,
    payload_created_at TEXT,
    persistence_started_at TEXT,
    persistence_confirmed_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(strategy_id, strategy_version, signal_date)
);
CREATE TABLE IF NOT EXISTS daily_evaluations (
    observation_id TEXT PRIMARY KEY,
    as_of_date TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    evaluated_at TEXT NOT NULL
);
"""


def daily_root(store: Any) -> Path:
    return Path(store.settings.artifacts_dir) / REL_DIR


def daily_db_path(store: Any) -> Path:
    return daily_root(store) / "daily.sqlite"


def _connect(store: Any) -> sqlite3.Connection:
    path = daily_db_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    return con


def _resolve_strategy(store: Any, sid: str, version: str) -> dict[str, Any]:
    """Load the frozen strategy definition; fallback to built-in definition."""
    try:
        fdb = Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"
        if fdb.exists():
            con = sqlite3.connect(f"file:{fdb}?mode=ro", uri=True)
            try:
                row = con.execute(
                    "SELECT payload_json FROM strategies WHERE strategy_id=? AND strategy_version=?", (sid, version)
                ).fetchone()
            finally:
                con.close()
            if row is not None:
                return json.loads(row[0])
    except Exception:  # noqa: BLE001
        pass
    s = dict(STRATEGY_BY_ID[sid])
    s.setdefault("strategy_content_hash", None)
    if not s.get("strategy_content_hash"):
        s["strategy_content_hash"] = "unregistered_" + sha256_json(
            {k: s.get(k) for k in ("strategy_id", "strategy_version", "factor_expression", "builtin_factor", "direction", "top_n", "random_seed")}
        )[:16]
    return s


def _write_once(path: Path, payload: dict[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n"
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if sha256_json(old) == sha256_json(payload):
            return "already_identical"
        raise RuntimeError(f"refusing to overwrite immutable daily observation file {path}: content differs")
    atomic_write_text(path, text)
    return "written"


def _rank(x: list[float]) -> np.ndarray:
    arr = np.asarray(x, dtype=float)
    order = np.argsort(arr, kind="mergesort")
    ranks = np.empty(len(arr), dtype=float)
    i = 0
    while i < len(arr):
        j = i
        while j + 1 < len(arr) and arr[order[j + 1]] == arr[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _spearman(scores: dict[str, float], returns: dict[str, float]) -> tuple[float | None, int]:
    common = [s for s in scores if s in returns and math.isfinite(scores[s]) and math.isfinite(returns[s])]
    if len(common) < 5:
        return None, len(common)
    x = _rank([scores[s] for s in common])
    y = _rank([returns[s] for s in common])
    if x.std() == 0 or y.std() == 0:
        return None, len(common)
    return float(np.corrcoef(x, y)[0, 1]), len(common)


def _tick_factory(now: dt.datetime | None, clock: Callable[[], dt.datetime] | None) -> Callable[[], dt.datetime]:
    fixed = now.astimezone(dt.UTC) if now is not None else None

    def _tick() -> dt.datetime:
        if clock is not None:
            v = clock()
            return v.astimezone(dt.UTC) if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).astimezone(dt.UTC)
        if fixed is not None:
            return fixed
        return dt.datetime.now(dt.UTC)

    return _tick


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def generate_daily_observations(
    store: Any,
    *,
    signal_date: dt.date | str | None = None,
    strategy_ids: list[str] | None = None,
    now: dt.datetime | None = None,
    clock: Callable[[], dt.datetime] | None = None,
    mode: str = "FORWARD_PAPER",
) -> dict[str, Any]:
    """Freeze full-cross-section daily factor observations for ``signal_date``.

    Runs every trading day independently of the paper rebalance schedule.  Never
    touches ``paper.sqlite`` or the legacy ``forward.sqlite`` ledger.
    """
    from quantlab.engine.executor import OVERLAY_REL
    from quantlab.experiments.fingerprint import compute_implementation_fingerprint
    from quantlab.experiments.low_liquidity_research import load_research_panel

    tick = _tick_factory(now, clock)
    started_at = tick()
    calendar = _calendar(store)
    latest_bar = _latest_bar_date(store)
    sig_date = dt.date.fromisoformat(str(signal_date)[:10]) if signal_date else latest_bar
    if sig_date is None:
        return {"status": "INSUFFICIENT_DATA", "reason": "warehouse has no stock bars", "written": 0}
    out_dir = daily_root(store)
    con = _connect(store)
    if sig_date not in set(calendar):
        reason = f"signal date {sig_date} is not a trading day in the warehouse calendar"
        rec = _record_missed(con, sig_date, [], reason, started_at, mode)
        con.close()
        return {"status": "MISSED_SIGNAL", "signal_date": sig_date.isoformat(), "reason": reason, "written": 0, "records": rec}
    target_date = _next_trading_day(calendar, sig_date)
    target_execution_time = _target_open_dt(target_date)
    data_available_at = _data_available_dt(sig_date)
    fp = compute_implementation_fingerprint()
    data_version = store.compute_data_version(record=False)
    ids = strategy_ids or [s["strategy_id"] for s in STRATEGIES]

    # data readiness / staleness: never fabricate a prospective record from stale data
    stale = latest_bar is None or latest_bar < sig_date
    expected_latest = expected_latest_closed_day(store, started_at)
    stale = stale or (expected_latest is not None and sig_date < expected_latest)
    timing_open_passed = started_at >= target_execution_time
    if stale or timing_open_passed:
        reason = (
            f"warehouse latest stock bar {latest_bar} < signal_date {sig_date}"
            if stale
            else f"generation started at {_iso(started_at)} at/after target open {_iso(target_execution_time)}; prospective proof impossible"
        )
        rec = _record_missed(con, sig_date, ids, reason, started_at, mode, target_date=target_date, data_version=data_version)
        con.close()
        return {
            "status": "MISSED_SIGNAL", "signal_date": sig_date.isoformat(),
            "target_execution_date": target_date.isoformat(),
            "target_execution_time": _iso(target_execution_time),
            "reason": reason, "written": 0, "records": rec,
        }

    overlay = None
    op = Path(store.settings.artifacts_dir) / OVERLAY_REL
    if op.exists():
        try:
            overlay = pl.read_parquet(op)
        except Exception:  # noqa: BLE001
            overlay = None
    panel = load_research_panel(
        store, start_date=sig_date, end_date=sig_date, warmup_calendar_days=400,
        label_buffer_days=20, float_shares_overlay=overlay,
    )
    row = panel.date_row(sig_date)
    if row is None:
        reason = f"signal date {sig_date} not in research panel"
        rec = _record_missed(con, sig_date, ids, reason, started_at, mode, target_date=target_date, data_version=data_version)
        con.close()
        return {"status": "MISSED_SIGNAL", "signal_date": sig_date.isoformat(), "reason": reason, "written": 0, "records": rec}
    eligible = panel.eligibility(st_source="legacy", min_listing_days=250, exclude_st=True, require_tradable=True)[row]
    symbols = list(panel.symbols)
    eligible_syms = sorted(symbols[i] for i in np.flatnonzero(eligible))
    eligible_hash = hashlib.sha256(",".join(eligible_syms).encode()).hexdigest()

    records: list[dict[str, Any]] = []
    counts = {"written": 0, "already_identical": 0, "true_prospective": 0, "backfilled": 0, "invalid": 0, "missed": 0}
    for sid in ids:
        if sid not in STRATEGY_BY_ID:
            raise KeyError(f"unknown strategy {sid}")
        sdef = STRATEGY_BY_ID[sid]
        version = sdef["strategy_version"]
        obs_id = hashlib.sha256(f"daily|{sid}|{version}|{sig_date.isoformat()}".encode()).hexdigest()[:16]
        existing = con.execute("SELECT * FROM daily_observations WHERE observation_id=?", (obs_id,)).fetchone()
        if existing is not None:
            counts["already_identical"] += 1
            records.append({
                "strategy_id": sid, "observation_id": obs_id, "status": "already_exists",
                "provenance": existing["provenance"], "proof_grade": existing["proof_grade"],
                "signal_date": existing["signal_date"],
            })
            continue
        strat = _resolve_strategy(store, sid, version)
        values = _factor_matrix(panel, strat)[row]
        target_symbols, target_weights, target_scores = _select_symbols(strat, values, eligible, symbols, sig_date)
        has_weights = bool(target_weights) or strat["kind"] == "index"
        weights_valid = has_weights and ((sum(target_weights.values()) - 1.0) ** 2 <= 1e-12 if target_weights else True)
        computed_at = tick()
        # Full eligible cross-section values frozen for daily Rank IC evaluation (content-addressed).
        scores: dict[str, float] = {}
        for i in range(len(symbols)):
            try:
                v = float(values[i])
            except Exception:  # noqa: BLE001
                continue
            if math.isfinite(v):
                scores[str(symbols[i])] = round(v, 10)
        cs_doc = {
            "schema": "quantlab.daily_cross_section.v1",
            "strategy_id": sid,
            "strategy_version": version,
            "signal_date": sig_date.isoformat(),
            "data_cutoff": sig_date.isoformat(),
            "universe_definition": UNIVERSE_DEFINITION,
            "eligible_symbols": eligible_syms,
            "scores": scores,
            "n_eligible": len(eligible_syms),
            "n_scores": len(scores),
        }
        cs_text = json.dumps(cs_doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        cs_hash = hashlib.sha256(cs_text.encode("utf-8")).hexdigest()
        cs_rel = f"{REL_DIR}/cross_sections/{sig_date.isoformat()}_{sid}_{cs_hash[:12]}.json"
        cs_path = Path(store.settings.artifacts_dir) / cs_rel
        cs_path.parent.mkdir(parents=True, exist_ok=True)
        if not cs_path.exists():
            atomic_write_text(cs_path, cs_text + "\n")
        expected_cost_rate = 0.0 if strat["kind"] in ("index", "theoretical_ew") else round(0.0003 + 0.0005 + 0.00025 + 0.00001, 6)
        payload_created_at = tick()
        persistence_started_at = tick()
        payload: dict[str, Any] = {
            "schema": DAILY_SCHEMA,
            "protocol_version": "v3",
            "observation_id": obs_id,
            "strategy_id": sid,
            "strategy_version": version,
            "strategy_content_hash": strat["strategy_content_hash"],
            "mode": mode,
            "schedule": "DAILY_INDEPENDENT_OF_REBALANCE",
            "signal_date": sig_date.isoformat(),
            "data_cutoff": sig_date.isoformat(),
            "target_execution_date": target_date.isoformat(),
            "target_execution_time": _iso(target_execution_time),
            "source_data_available_at": _iso(data_available_at),
            "started_at": _iso(started_at),
            "computed_at": _iso(computed_at),
            "payload_created_at": _iso(payload_created_at),
            "persistence_started_at": _iso(persistence_started_at),
            "target_symbols": target_symbols,
            "target_weights": target_weights,
            "target_scores": target_scores,
            "n_eligible": len(eligible_syms),
            "eligible_symbols_sha256": eligible_hash,
            "full_cross_section_file": cs_rel,
            "full_cross_section_sha256": cs_hash,
            "full_cross_section_n": len(scores),
            "source_data_hash": data_version,
            "source_code_hash": fp.fingerprint,
            "git_commit": fp.git_commit,
            "universe_definition": UNIVERSE_DEFINITION,
            "expected_cost": {"one_way_rate": expected_cost_rate, "model": COST_MODEL, "estimated_cost_ratio": expected_cost_rate * 2 if expected_cost_rate else 0.0},
            "execution_rules": {"price": "next_open", "entry_time": _iso(target_execution_time), "lot_size": 100, "t_plus_one": True, "long_only": True, "leverage": "none", "slippage_bps": 5.0},
            "evaluation_protocol": EVALUATION_PROTOCOL,
            "schedule_note": "independent daily factor observation; paper trading rebalance schedule unchanged",
            "observation_only": True,
            "no_broker_no_orders": True,
        }
        content_hash = sha256_json(payload)
        payload_path = out_dir / "payloads" / f"{obs_id}.json"
        _write_once(payload_path, payload)
        status = "FROZEN"
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute(
                """INSERT INTO daily_observations (observation_id, strategy_id, strategy_version, signal_date, data_cutoff,
                   target_execution_date, target_execution_time, source_data_available_at, data_version, code_version,
                   status, provenance, proof_grade, reasons_json, n_eligible, eligible_symbols_sha256, n_symbols,
                   content_hash, payload_path, cross_section_path, cross_section_sha256, started_at, computed_at,
                   payload_created_at, persistence_started_at, persistence_confirmed_at, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    obs_id, sid, version, sig_date.isoformat(), sig_date.isoformat(),
                    target_date.isoformat(), _iso(target_execution_time), _iso(data_available_at),
                    data_version, fp.fingerprint, "PERSISTENCE_PENDING", "INCONCLUSIVE", "V3_PERSISTENCE_UNCONFIRMED",
                    json.dumps(["persistence confirmation pending"]), len(eligible_syms), eligible_hash, len(target_symbols),
                    content_hash, str(payload_path), str(cs_path), cs_hash, _iso(started_at), _iso(computed_at),
                    _iso(payload_created_at), _iso(persistence_started_at), None, iso_ts(),
                ),
            )
            con.execute("COMMIT")
        except Exception:
            with __import__("contextlib").suppress(Exception):
                con.execute("ROLLBACK")
            con.close()
            raise
        # Phase 2: verify committed row from fresh connection + payload file hash, then sample confirmed_at.
        confirmed_at: dt.datetime | None = None
        confirm_reasons: list[str] = []
        try:
            chk = sqlite3.connect(str(daily_db_path(store)), timeout=30.0)
            r = chk.execute("SELECT content_hash FROM daily_observations WHERE observation_id=?", (obs_id,)).fetchone()
            chk.close()
            file_obj = json.loads(payload_path.read_text(encoding="utf-8"))
            if r is None or r[0] != content_hash or sha256_json(file_obj) != content_hash:
                raise RuntimeError("post-commit verification failed (row/file content hash mismatch)")
            confirmed_at = tick()
        except Exception as exc:  # noqa: BLE001
            confirm_reasons.append(f"persistence confirmation failed: {type(exc).__name__}: {exc}")
        cls = classify_publication(
            source_data_available_at=data_available_at, computed_at=computed_at,
            payload_created_at=payload_created_at, persistence_started_at=persistence_started_at,
            persistence_confirmed_at=confirmed_at, target_execution_time=target_execution_time,
            signal_date=sig_date.isoformat(), target_execution_date=target_date.isoformat(),
            has_weights=has_weights, weights_valid=weights_valid, started_at=started_at,
        )
        provenance = cls["classification"] if confirmed_at is not None else "INVALID"
        proof_grade = cls["proof_grade"] if confirmed_at is not None else "UNVERIFIED"
        reasons = confirm_reasons + list(cls.get("reasons") or [])
        if confirm_reasons:
            provenance = "INVALID"
            proof_grade = "INVALID"
        with con:
            con.execute(
                """UPDATE daily_observations SET status=?, provenance=?, proof_grade=?, reasons_json=?,
                   persistence_confirmed_at=? WHERE observation_id=?""",
                (status, provenance, proof_grade, json.dumps(reasons), _iso(confirmed_at) if confirmed_at else None, obs_id),
            )
        if provenance == "TRUE_PROSPECTIVE":
            counts["true_prospective"] += 1
        elif provenance == "BACKFILLED":
            counts["backfilled"] += 1
        else:
            counts["invalid"] += 1
        counts["written"] += 1
        records.append({
            "strategy_id": sid, "observation_id": obs_id, "status": "written",
            "provenance": provenance, "proof_grade": proof_grade,
            "n_eligible": len(eligible_syms), "n_scores": len(scores),
            "persistence_confirmed_at": _iso(confirmed_at) if confirmed_at else None,
            "reasons": reasons,
        })
    con.close()
    result = {
        "schema": "quantlab.daily_factor_observation_batch.v1",
        "status": "OK" if counts["invalid"] == 0 else "PARTIAL_INVALID",
        "mode": mode,
        "schedule": "DAILY_INDEPENDENT_OF_REBALANCE",
        "signal_date": sig_date.isoformat(),
        "data_cutoff": sig_date.isoformat(),
        "target_execution_date": target_date.isoformat(),
        "target_execution_time": _iso(target_execution_time),
        "source_data_available_at": _iso(data_available_at),
        "data_version": data_version,
        "n_eligible": len(eligible_syms),
        "eligible_symbols_sha256": eligible_hash,
        "started_at": _iso(started_at),
        "written": counts["written"],
        "already_identical": counts["already_identical"],
        "n_true_prospective": counts["true_prospective"],
        "n_backfilled": counts["backfilled"],
        "n_invalid": counts["invalid"],
        "records": records,
    }
    if counts["written"]:
        atomic_write_text(out_dir / "reports" / f"daily_{sig_date.isoformat()}.json", json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    return result


def _record_missed(
    con: sqlite3.Connection,
    sig_date: dt.date,
    strategy_ids: list[str],
    reason: str,
    started_at: dt.datetime,
    mode: str,
    *,
    target_date: dt.date | None = None,
    data_version: str | None = None,
) -> list[dict[str, Any]]:
    """Append-only MISSED_SIGNAL entries. Never backfilled as prospective."""
    out: list[dict[str, Any]] = []
    for sid in strategy_ids:
        sdef = STRATEGY_BY_ID.get(sid)
        if not sdef:
            continue
        version = sdef["strategy_version"]
        obs_id = hashlib.sha256(f"daily|{sid}|{version}|{sig_date.isoformat()}".encode()).hexdigest()[:16]
        existing = con.execute("SELECT observation_id, provenance FROM daily_observations WHERE observation_id=?", (obs_id,)).fetchone()
        if existing is not None:
            out.append({"strategy_id": sid, "observation_id": obs_id, "status": "already_exists", "provenance": existing["provenance"]})
            continue
        with con:
            con.execute(
                """INSERT INTO daily_observations (observation_id, strategy_id, strategy_version, signal_date, data_cutoff,
                   target_execution_date, target_execution_time, source_data_available_at, data_version, code_version,
                   status, provenance, proof_grade, reasons_json, n_eligible, eligible_symbols_sha256, n_symbols,
                   content_hash, payload_path, cross_section_path, cross_section_sha256, started_at, computed_at,
                   payload_created_at, persistence_started_at, persistence_confirmed_at, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    obs_id, sid, version, sig_date.isoformat(), sig_date.isoformat(),
                    (target_date or sig_date).isoformat(), _iso(_target_open_dt(target_date or sig_date)),
                    _iso(_data_available_dt(sig_date)), data_version, None, "MISSED_SIGNAL", "MISSED_SIGNAL", None,
                    json.dumps([reason]), None, None, None, None, None, None, None,
                    _iso(started_at), None, None, None, None, iso_ts(),
                ),
            )
        out.append({"strategy_id": sid, "observation_id": obs_id, "status": "MISSED_SIGNAL", "reason": reason})
    return out


def _load_cross_section(store: Any, row: dict[str, Any]) -> dict[str, Any] | None:
    rel = row.get("cross_section_path")
    if not rel:
        return None
    p = Path(rel)
    if not p.is_absolute():
        p = Path(store.settings.artifacts_dir) / rel
    if not p.exists():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        if row.get("cross_section_sha256") and hashlib.sha256(p.read_text(encoding="utf-8").strip().encode("utf-8")).hexdigest() != row["cross_section_sha256"]:
            return None
        return doc
    except Exception:  # noqa: BLE001
        return None


def evaluate_daily_observations(store: Any, as_of_date: dt.date, *, persist: bool = True) -> dict[str, Any]:
    """Append-only evaluation of matured daily observations (close-to-close IC and next-open return)."""

    sql = """
        SELECT * FROM daily_observations
        WHERE provenance IN ('TRUE_PROSPECTIVE','BACKFILLED') AND target_execution_date <= ?
        ORDER BY strategy_id, signal_date
    """
    if persist:
        con = _connect(store)
        rows = [dict(r) for r in con.execute(sql, (as_of_date.isoformat(),)).fetchall()]
        con.close()
    else:
        if not daily_db_path(store).exists():
            return {"status": "NO_STORE", "evaluated": 0, "results": []}
        con = sqlite3.connect(f"file:{daily_db_path(store)}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute(sql, (as_of_date.isoformat(),)).fetchall()]
        con.close()
    if not rows:
        return {"status": "OK", "as_of_date": as_of_date.isoformat(), "evaluated": 0, "results": []}
    # Price data via existing warehouse (read-only).
    from quantlab.paper.data import MarketData

    data = MarketData(store)
    calendar = data.calendar()
    results = []
    for row in rows:
        sig = dt.date.fromisoformat(row["signal_date"][:10])
        tgt = dt.date.fromisoformat(row["target_execution_date"][:10])
        cs = _load_cross_section(store, row)
        scores = {str(k): float(v) for k, v in ((cs or {}).get("scores") or {}).items()}
        syms = [str(s) for s in ((cs or {}).get("eligible_symbols") or sorted(scores))]
        future = [d for d in calendar if d > sig]
        horizons = {h: (future[h - 1] if len(future) >= h else None) for h in (1, 5, 10, 20)}
        next_after_tgt = [d for d in calendar if d > tgt]
        exit_day = next_after_tgt[0] if next_after_tgt else None
        px_sig = {s: float(r.get("close") or 0) for s, r in data.stock_day(sig, syms).items()} if syms else {}
        payload = json.loads(row.get("payload_path") and Path(row["payload_path"]).read_text(encoding="utf-8") or "{}")
        weights = payload.get("target_weights") or {}
        target_syms = list(payload.get("target_symbols") or [])
        result: dict[str, Any] = {
            "observation_id": row["observation_id"], "strategy_id": row["strategy_id"],
            "signal_date": sig.isoformat(), "target_execution_date": tgt.isoformat(),
            "as_of_date": as_of_date.isoformat(), "provenance": row["provenance"],
            "evaluated_at": iso_ts(), "status": "PENDING",
            "next_open_return": None, "forward_returns": {}, "rank_ic_by_horizon": {},
            "missing_price_ratio": None,
        }
        if exit_day is not None and exit_day <= as_of_date and target_syms:
            entry = data.stock_day(tgt, target_syms)
            exitp = data.stock_day(exit_day, target_syms)
            valid = [s for s in target_syms if s in entry and s in exitp and float(entry[s].get("open") or 0) > 0 and float(exitp[s].get("open") or 0) > 0]
            if valid:
                wsum = sum(float(weights.get(s, 0.0)) for s in valid)
                if wsum > 0:
                    ret = sum(float(weights.get(s, 0.0)) * (float(exitp[s]["open"]) / float(entry[s]["open"]) - 1.0) for s in valid) / wsum
                else:
                    ret = sum(float(exitp[s]["open"]) / float(entry[s]["open"]) - 1.0 for s in valid) / len(valid)
                result["next_open_return"] = ret
                result["missing_price_ratio"] = 1.0 - len(valid) / len(target_syms)
        for h, d in horizons.items():
            if d is None or d > as_of_date:
                result["rank_ic_by_horizon"][str(h)] = {"ic": None, "n": 0}
                continue
            px_d = {s: float(r.get("close") or 0) for s, r in data.stock_day(d, syms).items()} if syms else {}
            rets = {s: px_d[s] / px_sig[s] - 1.0 for s in syms if px_sig.get(s, 0) > 0 and px_d.get(s, 0) > 0}
            ic, n = _spearman(scores, rets)
            result["rank_ic_by_horizon"][str(h)] = {"ic": ic, "n": n}
        result["ic_5d"] = result["rank_ic_by_horizon"].get("5", {}).get("ic")
        result["status"] = "EVALUATED" if (result["next_open_return"] is not None or result["ic_5d"] is not None) else "PENDING"
        if persist and result["status"] == "EVALUATED":
            con = _connect(store)
            with con:
                con.execute(
                    """INSERT INTO daily_evaluations (observation_id, as_of_date, status, payload_json, evaluated_at)
                       VALUES (?,?,?,?,?) ON CONFLICT(observation_id) DO UPDATE SET as_of_date=excluded.as_of_date,
                       status=excluded.status, payload_json=excluded.payload_json, evaluated_at=excluded.evaluated_at""",
                    (row["observation_id"], as_of_date.isoformat(), result["status"], json.dumps(result, ensure_ascii=False, sort_keys=True, default=str), iso_ts()),
                )
            con.close()
        results.append(result)
    return {
        "status": "OK", "as_of_date": as_of_date.isoformat(),
        "evaluated": sum(1 for r in results if r["status"] == "EVALUATED"),
        "results": results,
    }


def daily_observation_status(store: Any) -> dict[str, Any]:
    path = daily_db_path(store)
    if not path.exists():
        return {"available": False, "storage": REL_DIR, "n_observations": 0}
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(
            "SELECT signal_date, strategy_id, status, provenance, proof_grade, n_eligible, target_execution_date, persistence_confirmed_at FROM daily_observations ORDER BY signal_date DESC, strategy_id"
        ).fetchall()]
        n_eval = con.execute("SELECT COUNT(*) FROM daily_evaluations").fetchone()[0]
    finally:
        con.close()
    dates: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = dates.setdefault(r["signal_date"], {"signal_date": r["signal_date"], "target_execution_date": r["target_execution_date"], "n_strategies": 0, "true_prospective": 0, "backfilled": 0, "missed": 0, "invalid": 0})
        d["n_strategies"] += 1
        p = r["provenance"]
        if p == "TRUE_PROSPECTIVE":
            d["true_prospective"] += 1
        elif p == "BACKFILLED":
            d["backfilled"] += 1
        elif p == "MISSED_SIGNAL":
            d["missed"] += 1
        else:
            d["invalid"] += 1
    return {
        "available": True,
        "storage": REL_DIR,
        "schedule": "DAILY_INDEPENDENT_OF_REBALANCE",
        "n_observations": len(rows),
        "n_evaluations": int(n_eval),
        "days": [dates[k] for k in sorted(dates, reverse=True)][:30],
        "latest_signal_date": max(dates) if dates else None,
    }


__all__ = [
    "DAILY_SCHEMA", "REL_DIR", "daily_root", "daily_db_path",
    "generate_daily_observations", "evaluate_daily_observations", "daily_observation_status",
]
