"""Phase 7 continuous paper-trading protocol: freeze definitions, map accounts, import real signals read-only.

The production forward ledger (``artifacts/forward/forward.sqlite`` and payload
files) is opened read-only here.  Original observations, hashes, timestamps and
frozen holdings are preserved verbatim; nothing is reclassified, overwritten or
promoted.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.forward.observation import STRATEGIES, immutable_prediction_hash
from quantlab.paper.account import AccountService
from quantlab.paper.db import PaperStore
from quantlab.paper.util import (
    CST,
    atomic_write_text,
    fnum,
    iso_day,
    iso_ts,
    parse_day,
    sha256_json,
)

ACCOUNT_MAP_V1 = [
    {"account_id": "P001", "strategy_id": "low_amount_top30", "role": "tradable"},
    {"account_id": "P002", "strategy_id": "min_float_market_cap_top30", "role": "tradable"},
    {"account_id": "P003", "strategy_id": "low_volatility_top30", "role": "tradable"},
    {"account_id": "P004", "strategy_id": "ivol_proxy_top30", "role": "tradable"},
    {"account_id": "P005", "strategy_id": "max_lottery_low_top30", "role": "tradable"},
    {"account_id": "P006", "strategy_id": "reversal20_negative_control", "role": "tradable"},
    {"account_id": "P007", "strategy_id": "random_top30_seed20260101", "role": "tradable"},
    {"account_id": "B001", "strategy_id": "theoretical_ew_market", "role": "benchmark_theoretical"},
    {"account_id": "B002", "strategy_id": "csi500_index", "role": "benchmark_theoretical"},
]
STRATEGY_BY_ID = {s["strategy_id"]: s for s in STRATEGIES}


def paper_root(store: Any) -> Path:
    root = Path(store.settings.artifacts_dir) / "paper"
    root.mkdir(parents=True, exist_ok=True)
    return root


def default_paper_store_path(store: Any) -> Path:
    """Pure path to the paper database — never creates directories."""
    return Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite"


def default_paper_store(store: Any) -> PaperStore:
    """Writable paper store for write paths (creates db/schema if missing)."""
    return PaperStore(paper_root(store) / "paper.sqlite")


def read_only_paper_store(store: Any) -> PaperStore:
    """Read-only paper store (never creates directories, WAL/schema, or the db file)."""
    return PaperStore(default_paper_store_path(store), read_only=True)


def protocol_definition(
    *,
    initial_capital: float = 1_000_000.0,
    broker_model: str = "THEORETICAL_OPEN",
    cash_settlement_days: int = 0,
    rebalance_frequency: str = "weekly",
    rebalance_every_n: int = 5,
    custom_rebalance_dates: list[str] | None = None,
    benchmark_id: str = "000905",
    version: str = "1.0.0",
) -> dict[str, Any]:
    strategies = []
    for m in ACCOUNT_MAP_V1:
        sdef = STRATEGY_BY_ID[m["strategy_id"]]
        strategies.append({
            **m,
            "strategy_version": sdef["strategy_version"],
            "strategy_content_hash": None,  # filled from registered frozen strategies at freeze time
            "rebalance_frequency": rebalance_frequency,
            "rebalance_every_n": rebalance_every_n,
        })
    return {
        "schema": "quantlab.paper_protocol.v1",
        "protocol_id": "paper_continuous_v1",
        "version": version,
        "mode": "local_simulation_only_no_broker_no_orders_no_real_money",
        "accounts": strategies,
        "initial_capital_cny": float(initial_capital),
        "currency": "CNY",
        "broker_model": broker_model,
        "execution_rules": {
            "price": "next_open",
            "target_execution_time_cst": "09:30",
            "lot_size": 100,
            "board_lot_rules": True,
            "t_plus_one": True,
            "long_only": True,
            "leverage": "none",
            "slippage_bps": 5.0,
            "commission_rate": 0.0003,
            "min_commission_cny": 5.0,
            "stamp_duty": "historical_sell_side",
            "transfer_fee": "historical",
            "cash_settlement_days": int(cash_settlement_days),
        },
        "rebalance_frequency": rebalance_frequency,
        "rebalance_every_n": int(rebalance_every_n),
        "custom_rebalance_dates": list(custom_rebalance_dates or []),
        "dual_track": {
            "track_a_signal_observation": "daily factor observation: next-open to next-next-open + 1/5/10/20d forward returns, full-eligible-universe Rank IC (frozen cross-section), IC decay, quantile returns, signal stability, missing ratio; no portfolio compounding; never forces paper rebalance",
            "track_b_continuous_paper_account": "1,000,000 CNY per tradable strategy, continuous holdings, rebalance on frozen protocol frequency (daily/weekly/biweekly/monthly/every_n_trading_days/custom_calendar), realistic local simulated fills/costs",
            "daily_signal_note": "Track A daily observations never force Track B daily rebalance; only frozen rebalance dates generate new paper targets",
        },
        "benchmark_id": benchmark_id,
        "classification": {
            "A": "real frozen signals (existing 9 TRUE_PROSPECTIVE observations, read-only)",
            "B": "historical simulated fills under the new protocol (replay only; never written as forward records)",
            "C": "continuous simulation with protocol frozen before target open; if frozen after target open, starts from the next legal trading time",
        },
    }


def freeze_protocol(
    paper_store: PaperStore,
    *,
    forward_db_path: Path | None = None,
    frozen_at: dt.datetime | None = None,
    initial_capital: float = 1_000_000.0,
    broker_model: str = "THEORETICAL_OPEN",
    cash_settlement_days: int = 0,
    rebalance_frequency: str = "weekly",
    rebalance_every_n: int = 5,
    custom_rebalance_dates: list[str] | None = None,
    effective_from: str | None = None,
    target_open_for_first_signal: str | None = None,
    calendar: list[dt.date] | None = None,
) -> dict[str, Any]:
    """Freeze the continuous paper protocol write-once; record real freeze timestamp."""
    frozen = (frozen_at or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    payload = protocol_definition(
        initial_capital=initial_capital, broker_model=broker_model,
        cash_settlement_days=cash_settlement_days,
        rebalance_frequency=rebalance_frequency, rebalance_every_n=rebalance_every_n,
        custom_rebalance_dates=custom_rebalance_dates,
    )
    # attach frozen strategy content hashes from the registered forward ledger if available
    strat_hashes: dict[str, str] = {}
    if forward_db_path is not None and Path(forward_db_path).exists():
        con = sqlite3.connect(f"file:{forward_db_path}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT strategy_id, strategy_version, content_hash FROM strategies").fetchall()
            strat_hashes = {f"{r[0]}|{r[1]}": r[2] for r in rows}
        finally:
            con.close()
    for s in payload["accounts"]:
        s["strategy_content_hash"] = strat_hashes.get(f"{s['strategy_id']}|{s['strategy_version']}")
    # determine effective date
    today_cst = frozen.astimezone(CST).date()
    eff = parse_day(effective_from)
    if eff is None:
        if calendar:
            cands = [d for d in calendar if d > today_cst]
            eff = cands[0] if cands else today_cst
        else:
            eff = today_cst + dt.timedelta(days=1)
    payload["frozen_at"] = iso_ts(frozen)
    payload["effective_from"] = eff.isoformat()
    payload["protocol_version"] = payload["version"]
    payload["status"] = "FROZEN"
    content_hash = sha256_json({k: v for k, v in payload.items() if k not in ("frozen_at", "content_hash")})
    payload["content_hash"] = content_hash
    pid = f"{payload['protocol_id']}__{content_hash[:12]}"
    payload["frozen_protocol_id"] = pid
    # pre-open status against first target open
    pre_open = None
    if target_open_for_first_signal:
        open_t = dt.datetime.fromisoformat(target_open_for_first_signal.replace("Z", "+00:00"))
        pre_open = frozen < open_t.astimezone(dt.UTC)
        payload["first_signal_target_open"] = iso_ts(open_t)
        payload["pre_open_frozen"] = pre_open
        if not pre_open:
            # protocol frozen after first target open -> continuous simulation starts next legal trading time
            payload["continuous_start_rule"] = "protocol frozen at/after first target open: continuous account starts from the next legal trading time; earlier signals are A-only observation"
        else:
            payload["continuous_start_rule"] = "protocol frozen strictly before target open: continuous account may execute the real frozen signal at that open"
    path = paper_root_for_store(paper_store) / "protocols" / f"{pid}.json"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing.get("content_hash") != content_hash:
            raise RuntimeError(f"protocol file {path} exists with different content")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    with paper_store.transaction() as con:
        row = con.execute("SELECT * FROM protocols WHERE protocol_id=?", (pid,)).fetchone()
        if row is None:
            con.execute(
                """INSERT INTO protocols (protocol_id, version, content_hash, payload_json, frozen_at, effective_from, target_open, status)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (pid, payload["version"], content_hash, json.dumps(payload, sort_keys=True), payload["frozen_at"], payload["effective_from"], target_open_for_first_signal, "FROZEN"),
            )
        else:
            existing_payload = json.loads(row["payload_json"])
            if existing_payload.get("content_hash") != content_hash and existing_payload.get("effective_from") != payload["effective_from"]:
                raise RuntimeError("conflicting frozen protocol")
    payload["protocol_file"] = str(path)
    return payload


def paper_root_for_store(paper_store: PaperStore) -> Path:
    # protocols live next to the paper sqlite file (artifacts/paper/...)
    return paper_store.path.parent


def latest_protocol(paper_store: PaperStore) -> dict[str, Any] | None:
    rows = paper_store.fetchall("SELECT * FROM protocols ORDER BY frozen_at DESC LIMIT 1")
    if not rows:
        return None
    return json.loads(rows[0]["payload_json"])


def read_forward_observations(forward_db_path: Path) -> list[dict[str, Any]]:
    if not Path(forward_db_path).exists():
        return []
    con = sqlite3.connect(f"file:{forward_db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    confirmations: dict[str, dict[str, Any]] = {}
    try:
        obs = [dict(r) for r in con.execute("SELECT * FROM observations ORDER BY signal_date, strategy_id").fetchall()]
        with contextlib.suppress(sqlite3.OperationalError):
            for r in con.execute("SELECT * FROM publication_confirmations").fetchall():
                d = dict(r)
                confirmations[d["observation_id"]] = d
    except sqlite3.OperationalError:
        obs = []
    finally:
        con.close()
    out = []
    for o in obs:
        payload = {}
        with contextlib.suppress(Exception):
            payload = json.loads(Path(o["payload_path"]).read_text(encoding="utf-8"))
        out.append({"row": o, "payload": payload, "confirmation": confirmations.get(o["observation_id"])})
    return out


def precheck_forward_import(forward_db_path: Path, *, expected_target_date: str | None = None) -> dict[str, Any]:
    """Pre-import checks of the real forward ledger (read-only; never mutates)."""
    items = read_forward_observations(forward_db_path)
    issues: list[str] = []
    checked = 0
    true_rows = []
    for it in items:
        o, p = it["row"], it["payload"]
        if expected_target_date and o["target_execution_date"] != expected_target_date:
            continue
        if o["provenance"] != "TRUE_PROSPECTIVE":
            continue
        checked += 1
        true_rows.append(o)
        if not p:
            issues.append(f"{o['observation_id']}: payload unreadable/missing")
            continue
        h = immutable_prediction_hash(p)
        if h != o["immutable_prediction_hash"] or h != p.get("immutable_prediction_hash"):
            issues.append(f"{o['observation_id']}: immutable hash mismatch")
        sdef = STRATEGY_BY_ID.get(o["strategy_id"])
        if sdef is None or sdef["strategy_version"] != o["strategy_version"]:
            issues.append(f"{o['observation_id']}: strategy id/version not in frozen registry")
        w = p.get("target_weights") or {}
        if w:
            tot = sum(float(v) for v in w.values())
            if abs(tot - 1.0) > 1e-6:
                issues.append(f"{o['observation_id']}: weights sum {tot} != 1")
            if any(float(v) < 0 for v in w.values()):
                issues.append(f"{o['observation_id']}: negative weights")
        if sdef and sdef.get("kind") != "index" and not w:
            issues.append(f"{o['observation_id']}: empty weights for stock strategy")
        conf = it.get("confirmation") or {}
        confirmed_ts = (p.get("committed_at") or p.get("persistence_confirmed_at") or o.get("persistence_confirmed_at")
                        or o.get("committed_at") or (conf.get("persistence_confirmed_at") if conf else None))
        if not confirmed_ts:
            issues.append(f"{o['observation_id']}: missing commit/confirmation timestamp")
        if o.get("provenance") == "TRUE_PROSPECTIVE" and p.get("schema") == "quantlab.forward_observation.v3" and not (conf.get("confirmed") and conf.get("provenance") == "TRUE_PROSPECTIVE"):
            issues.append(f"{o['observation_id']}: v3 TRUE_PROSPECTIVE missing confirmed publication_confirmations record")
        if p.get("source_data_hash") != o.get("source_data_hash"):
            issues.append(f"{o['observation_id']}: data version differs between DB and payload")
    return {
        "schema": "quantlab.paper_forward_import_precheck.v1",
        "forward_db": str(forward_db_path),
        "n_true_prospective_checked": checked,
        "observation_ids": [o["observation_id"] for o in true_rows],
        "issues": issues,
        "ok": not issues,
        "checked_at": iso_ts(),
    }


def init_paper_accounts(
    paper_store: PaperStore,
    protocol: dict[str, Any],
    *,
    inception_date: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    svc = AccountService(paper_store)
    cap = float(protocol["initial_capital_cny"])
    eff = inception_date or protocol.get("effective_from")
    results = []
    for spec in protocol["accounts"]:
        is_bench = spec["role"] == "benchmark_theoretical"
        res = svc.open_account(
            account_id=spec["account_id"],
            strategy_id=spec["strategy_id"],
            strategy_version=spec["strategy_version"],
            strategy_content_hash=spec.get("strategy_content_hash"),
            initial_capital=cap if not is_bench else cap,
            account_type="BENCHMARK_THEORETICAL" if is_bench else "PAPER",
            name=f"{spec['account_id']} {spec['strategy_id']} ({'benchmark' if is_bench else 'paper'})",
            benchmark_id=protocol.get("benchmark_id"),
            inception_date=eff,
            rebalance_frequency=spec.get("rebalance_frequency", "weekly"),
            rebalance_every_n=int(spec.get("rebalance_every_n", 5)),
            protocol_version=protocol.get("frozen_protocol_id"),
            status="PENDING_START",
            config={"protocol": protocol.get("frozen_protocol_id"), "role": spec["role"], "broker_model": protocol.get("broker_model")},
            created_at=created_at,
        )
        results.append({"account_id": spec["account_id"], "strategy_id": spec["strategy_id"], "status": res["status"]})
    return {"n_accounts": len(results), "accounts": results}


def import_forward_predictions_readonly(
    forward_db_path: Path,
    paper_store: PaperStore,
    protocol: dict[str, Any],
    *,
    imported_at: str | None = None,
) -> dict[str, Any]:
    """Copy existing real forward predictions read-only into the paper store with A/B/C classification.

    Never writes to the forward ledger or payload files; verifies immutable hashes
    before importing; fingerprints are preserved verbatim.
    """
    ts = imported_at or iso_ts()
    eff = protocol.get("effective_from")
    pre_open = bool(protocol.get("pre_open_frozen"))
    items = read_forward_observations(forward_db_path)
    imported = 0
    skipped = 0
    records = []
    for it in items:
        o, p = it["row"], it["payload"]
        if o["provenance"] != "TRUE_PROSPECTIVE":
            skipped += 1
            continue
        if eff and o["target_execution_date"] < eff:
            skipped += 1
            continue
        h = immutable_prediction_hash(p)
        if h != o["immutable_prediction_hash"]:
            records.append({"observation_id": o["observation_id"], "status": "hash_mismatch_refused"})
            continue
        if o["strategy_id"] not in {s["strategy_id"] for s in protocol["accounts"]}:
            continue
        target_open = p.get("target_execution_time")
        open_dt = dt.datetime.fromisoformat(target_open.replace("Z", "+00:00")) if target_open else None
        if open_dt is not None and parse_day(protocol["frozen_at"]) is not None:
            frozen_dt = dt.datetime.fromisoformat(protocol["frozen_at"].replace("Z", "+00:00"))
            pre_open_this = frozen_dt < open_dt.astimezone(dt.UTC)
        else:
            pre_open_this = pre_open
        classification = "A_REAL_FROZEN_SIGNAL"
        eligible = 1 if pre_open_this else 0
        reason = (
            "protocol frozen strictly before target open; continuous paper account may execute this real frozen signal at the open (Track C eligible)"
            if pre_open_this
            else "protocol frozen at/after target open; signal remains Track A real frozen observation only; continuous account starts next legal trading time"
        )
        pred_id = f"fwd_{o['observation_id']}"
        source_obs = o["observation_id"]
        content_hash = hashlib.sha256(
            json.dumps(p, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()
        conf = it.get("confirmation") or {}
        frozen_origin = (p.get("committed_at") or p.get("persistence_confirmed_at")
                         or o.get("persistence_confirmed_at") or conf.get("persistence_confirmed_at") or ts)
        with paper_store.transaction() as con:
            existing = con.execute(
                "SELECT * FROM paper_predictions WHERE prediction_id=? OR (strategy_id=? AND strategy_version=? AND target_execution_date=?)",
                (pred_id, o["strategy_id"], o["strategy_version"], o["target_execution_date"]),
            ).fetchone()
            if existing is not None:
                pred_id = existing["prediction_id"]
            if existing is None:
                con.execute(
                    """INSERT INTO paper_predictions (prediction_id, strategy_id, strategy_version, signal_date,
                       target_execution_date, target_execution_time, payload_json, content_hash, data_version,
                       mode, source, source_observation_id, source_immutable_hash, frozen_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        pred_id, o["strategy_id"], o["strategy_version"], o["signal_date"],
                        o["target_execution_date"], p.get("target_execution_time"),
                        json.dumps(p, ensure_ascii=False, sort_keys=True, default=str), content_hash,
                        o.get("source_data_hash"), "FORWARD_PAPER_IMPORTED_READONLY", "forward_ledger",
                        source_obs, o["immutable_prediction_hash"], frozen_origin,
                    ),
                )
            con.execute(
                """INSERT INTO protocol_links (observation_id, strategy_id, strategy_version, classification,
                   continuous_eligible, reason, imported_at) VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(observation_id) DO UPDATE SET classification=excluded.classification,
                   continuous_eligible=excluded.continuous_eligible, reason=excluded.reason""",
                (source_obs, o["strategy_id"], o["strategy_version"], classification, eligible, reason, ts),
            )
        imported += 1
        records.append({
            "observation_id": source_obs, "strategy_id": o["strategy_id"], "prediction_id": pred_id,
            "classification": classification, "continuous_eligible": bool(eligible),
            "source_immutable_hash": o["immutable_prediction_hash"], "content_hash": content_hash,
            "signal_date": o["signal_date"], "target_execution_date": o["target_execution_date"],
        })
    return {
        "status": "imported_readonly",
        "n_imported": imported,
        "n_skipped": skipped,
        "records": records,
        "note": "Existing forward predictions copied read-only; originals untouched; A/B/C classifications recorded in protocol_links; no B fills created here",
    }


def list_paper_predictions(paper_store: PaperStore, *, target_date: str | None = None, strategy_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM paper_predictions WHERE 1=1"
    params: list[Any] = []
    if target_date:
        sql += " AND target_execution_date=?"
        params.append(target_date)
    if strategy_id:
        sql += " AND strategy_id=?"
        params.append(strategy_id)
    sql += " ORDER BY target_execution_date, strategy_id"
    rows = paper_store.fetchall(sql, tuple(params))
    for r in rows:
        with contextlib.suppress(Exception):
            r["payload"] = json.loads(r["payload_json"])
    return rows


def save_paper_prediction(
    paper_store: PaperStore,
    *,
    strategy_id: str,
    strategy_version: str,
    signal_date: str,
    target_execution_date: str,
    target_execution_time: str | None,
    payload: dict[str, Any],
    data_version: str | None,
    mode: str,
    source: str = "paper_signal_engine",
    frozen_at: str | None = None,
) -> dict[str, Any]:
    """Write-once frozen paper prediction (idempotent identical; different content raises)."""
    content_hash = sha256_json(payload)
    pid = "pred_" + hashlib.sha256(f"{strategy_id}|{strategy_version}|{target_execution_date}".encode()).hexdigest()[:16]
    ts = frozen_at or iso_ts()
    with paper_store.transaction() as con:
        existing = con.execute(
            "SELECT * FROM paper_predictions WHERE prediction_id=? OR (strategy_id=? AND strategy_version=? AND target_execution_date=?)",
            (pid, strategy_id, strategy_version, target_execution_date),
        ).fetchone()
        if existing is not None:
            if existing["prediction_id"] != pid:
                # another scheme already froze this (strategy, version, target): never overwrite
                if existing["content_hash"] == content_hash:
                    return {"prediction_id": existing["prediction_id"], "status": "already_identical", "content_hash": existing["content_hash"]}
                return {"prediction_id": existing["prediction_id"], "status": "already_exists_other_source", "content_hash": existing["content_hash"]}
            if existing["content_hash"] != content_hash and existing["source"] != "forward_ledger":
                raise RuntimeError(f"conflicting frozen paper prediction for {strategy_id} target {target_execution_date}")
            return {"prediction_id": pid, "status": "already_identical" if existing["content_hash"] == content_hash else "already_imported", "content_hash": existing["content_hash"]}
        con.execute(
            """INSERT INTO paper_predictions (prediction_id, strategy_id, strategy_version, signal_date,
               target_execution_date, target_execution_time, payload_json, content_hash, data_version,
               mode, source, source_observation_id, source_immutable_hash, frozen_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,?)""",
            (
                pid, strategy_id, strategy_version, signal_date, target_execution_date, target_execution_time,
                json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str), content_hash,
                data_version, mode, source, ts,
            ),
        )
    return {"prediction_id": pid, "status": "written", "content_hash": content_hash}


def list_protocol_links(paper_store: PaperStore) -> list[dict[str, Any]]:
    return paper_store.fetchall("SELECT * FROM protocol_links ORDER BY strategy_id")


def fnum_weights(payload: dict[str, Any]) -> dict[str, float]:
    return {str(k): fnum(v) for k, v in (payload.get("target_weights") or {}).items()}


__all__ = [
    "ACCOUNT_MAP_V1", "STRATEGY_BY_ID", "paper_root", "default_paper_store", "protocol_definition",
    "freeze_protocol", "latest_protocol", "precheck_forward_import", "init_paper_accounts",
    "import_forward_predictions_readonly", "list_paper_predictions", "save_paper_prediction",
    "list_protocol_links", "fnum_weights", "read_forward_observations", "iso_day",
]
