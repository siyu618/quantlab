"""Phase 6.0 real forward observation ledger (local simulation only; no broker, no orders).

Separates prediction *authenticity* (immutable, derived from real timestamps) from
*evaluation lifecycle* (append-only):

* provenance / authenticity: ``TRUE_PROSPECTIVE`` | ``BACKFILLED`` | ``INVALID``
* lifecycle: ``PENDING`` | ``EVALUATED`` | ``MISSED`` | ``INSUFFICIENT_DATA``
* ``status`` is derived for convenience (INVALID > MISSED/INSUFFICIENT_DATA > EVALUATED >
  TRUE_PROSPECTIVE/BACKFILLED) and never overwrites provenance or timestamps.

Hard rules:
* Distinct real timestamps: ``started_at`` (generation begins), ``computed_at`` (all
  computation for the observation finished) and ``committed_at`` (write-once payload +
  DB transaction finalized).  ``generated_at`` is kept for backward compatibility and
  equals ``started_at`` for new records.
* ``TRUE_PROSPECTIVE`` requires ``committed_at < target_execution_time`` (strict; equal
  timestamps are not prospective), ``computed_at <= committed_at``,
  ``data_available_at <= started_at <= computed_at <= committed_at``,
  ``data_cutoff == signal_date < target_execution_date`` and target = next trading day.
  ``generated_at`` alone is never sufficient.
* Write-once payload keyed by ``(strategy_id, strategy_version, target_execution_date)``;
  identical regeneration is a no-op, differing content raises ``ForwardImmutabilityError``.
* Evaluations are separate append-only files; realized execution / return never mutate
  the prediction.
* No simulated timestamps; stale data is reported as INSUFFICIENT_DATA with the real blocker.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError
from quantlab.experiments.fingerprint import compute_implementation_fingerprint
from quantlab.timeutil import now_iso, utc_now

FORWARD_SCHEMA = "quantlab.forward_observation.v2"
FORWARD_SCHEMA_V1 = "quantlab.forward_observation.v1"
TIMESTAMP_FIELDS = ("started_at", "computed_at", "committed_at")
DB_REL = "forward"

CST = dt.timezone(dt.timedelta(hours=8))
MARKET_OPEN = dt.time(9, 30)
MARKET_CLOSE = dt.time(15, 0)
CLOSE_READY = dt.time(15, 5)

UNIVERSE_DEFINITION = {
    "markets": ["SH", "SZ"],
    "exclude_st": True,
    "st_mode": "research",
    "exclude_suspended": True,
    "exclude_zero_volume": True,
    "min_listing_days": 250,
    "st_note": "legacy SZSE ST coverage only; SH/BJ unknown kept in research mode",
    "float_shares_overlay": "research/phase3_5/remediation/float_shares_remediated.parquet (estimated for delisted SH/SZ; never official)",
}

COST_MODEL = {
    "commission_rate": 0.0003,
    "min_commission_cny": 5.0,
    "stamp_duty": "historical_sell_side",
    "transfer_fee": "historical",
    "slippage_bps": 5.0,
    "note": "approximate equal-weight net return sensitivity; no broker/real orders",
}

EVALUATION_PROTOCOL = {
    "entry": "target_execution_date open (next trading day open after signal close)",
    "exit": "next trading day open (open-to-next-open evaluation horizon)",
    "weighting": "equal_weight among priced target symbols",
    "cost_application": "one-way buy + sell cost approximation on gross return",
    "unpriced_policy": "missing entry/exit bar excluded and counted; all missing -> INSUFFICIENT_DATA",
    "never_backfill_as_prospective": True,
}

STRATEGIES: list[dict[str, Any]] = [
    {
        "strategy_id": "theoretical_ew_market",
        "strategy_version": "1.0.0",
        "title": "Theoretical all-market equal-weight benchmark",
        "kind": "theoretical_ew",
        "factor_expression": "equal_weight(eligible_universe)",
        "factor_version": "universe-v1",
        "direction": "all",
        "top_n": 0,
        "selection": "all PIT-eligible stocks equal weight (theoretical, gross of costs; observation benchmark)",
        "observation_only": True,
    },
    {
        "strategy_id": "csi500_index",
        "strategy_version": "1.0.0",
        "title": "CSI 500 price index observation",
        "kind": "index",
        "index_symbol": "000905",
        "factor_expression": "index_return(000905)",
        "factor_version": "index-v1",
        "direction": "n/a",
        "top_n": 0,
        "selection": "index level observation (not a tradable stock portfolio)",
        "observation_only": True,
    },
    {
        "strategy_id": "low_amount_top30",
        "strategy_version": "1.0.0",
        "title": "Low 20d average turnover amount Top30",
        "kind": "factor_expression",
        "factor_expression": "rolling_mean(amount, 20)",
        "factor_version": "expression-v1",
        "builtin_factor": "amount_mean_20",
        "direction": "ascending",
        "top_n": 30,
        "selection": "lowest 20d mean amount, weekly signal, equal weight",
        "observation_only": True,
    },
    {
        "strategy_id": "min_float_market_cap_top30",
        "strategy_version": "1.0.0",
        "title": "Minimum float market cap Top30 (remediated float overlay)",
        "kind": "factor_expression",
        "factor_expression": "float_market_cap",
        "factor_version": "expression-v1",
        "builtin_factor": "float_market_cap",
        "direction": "ascending",
        "top_n": 30,
        "selection": "smallest PIT float market cap using repaired/estimated delisted overlay; weekly, equal weight",
        "observation_only": True,
    },
    {
        "strategy_id": "low_volatility_top30",
        "strategy_version": "1.0.0",
        "title": "Low 20d realized volatility Top30",
        "kind": "factor_expression",
        "factor_expression": "rolling_std(daily_return, 20)",
        "factor_version": "expression-v1",
        "builtin_factor": "volatility_20",
        "direction": "ascending",
        "top_n": 30,
        "selection": "lowest 20d realized volatility, weekly, equal weight",
        "observation_only": True,
    },
    {
        "strategy_id": "ivol_proxy_top30",
        "strategy_version": "1.0.0",
        "title": "Idiosyncratic volatility proxy Top30",
        "kind": "factor_expression",
        "factor_expression": "rolling_residual_std(daily_return, market_return, window=21)",
        "factor_version": "expression-v1",
        "direction": "ascending",
        "top_n": 30,
        "selection": "lowest 21d residual std vs equal-weight local market proxy, weekly, equal weight",
        "observation_only": True,
    },
    {
        "strategy_id": "max_lottery_low_top30",
        "strategy_version": "1.0.0",
        "title": "MAX lottery factor (low-MAX) Top30",
        "kind": "factor_expression",
        "factor_expression": "rolling_max(daily_return, 21)",
        "factor_version": "expression-v1",
        "direction": "ascending",
        "top_n": 30,
        "selection": "lowest 21d maximum daily return (avoid lottery-like stocks), weekly, equal weight",
        "observation_only": True,
    },
    {
        "strategy_id": "reversal20_negative_control",
        "strategy_version": "1.0.0",
        "title": "Traditional 20d reversal (negative control)",
        "kind": "factor_expression",
        "factor_expression": "negate(pct_change(close, 20))",
        "factor_version": "expression-v1",
        "builtin_factor": "reversal_20",
        "direction": "descending",
        "top_n": 30,
        "selection": "largest 20d past decline (past losers), weekly, equal weight — pre-registered negative control",
        "observation_only": True,
    },
    {
        "strategy_id": "random_top30_seed20260101",
        "strategy_version": "1.0.0",
        "title": "Random Top30 (pre-registered seed 20260101)",
        "kind": "random",
        "factor_expression": "seeded_uniform(seed=20260101, key=signal_date)",
        "factor_version": "random-v1",
        "random_seed": 20260101,
        "direction": "random",
        "top_n": 30,
        "selection": "uniform random 30 from PIT-eligible universe seeded by pre-registered seed 20260101",
        "observation_only": True,
    },
]

STRATEGY_BY_ID = {s["strategy_id"]: s for s in STRATEGIES}
PROVENANCE_STATES = ("TRUE_PROSPECTIVE", "BACKFILLED", "INVALID", "INCONCLUSIVE")
LIFECYCLE_STATES = (
    "PENDING", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT", "WAITING_FOR_DATA",
    "PARTIALLY_EVALUATED", "EVALUATED", "BLOCKED", "FAILED", "MISSED", "INSUFFICIENT_DATA",
)
EVAL_TERMINAL_SUCCESS = "EVALUATED"
EVAL_WAITING_STATES = ("PENDING", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT", "WAITING_FOR_DATA", "PARTIALLY_EVALUATED")


class ForwardImmutabilityError(QuantlabError):
    def __init__(self, message: str):
        super().__init__(message)
        self.code = "E_FORWARD_IMMUTABLE"


def forward_root(store: Any) -> Path:
    root = Path(store.settings.artifacts_dir) / DB_REL
    root.mkdir(parents=True, exist_ok=True)
    return root


def _db(store: Any) -> sqlite3.Connection:
    con = sqlite3.connect(str(forward_root(store) / "forward.sqlite"), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS strategies (
            strategy_id TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            registered_at TEXT NOT NULL,
            PRIMARY KEY (strategy_id, strategy_version)
        );
        CREATE TABLE IF NOT EXISTS observations (
            observation_id TEXT PRIMARY KEY,
            strategy_id TEXT NOT NULL,
            strategy_version TEXT NOT NULL,
            signal_date TEXT NOT NULL,
            target_execution_date TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            data_available_at TEXT NOT NULL,
            data_cutoff TEXT NOT NULL,
            target_execution_time TEXT NOT NULL,
            provenance TEXT NOT NULL,
            lifecycle_status TEXT NOT NULL,
            immutable_prediction_hash TEXT NOT NULL,
            source_data_hash TEXT NOT NULL,
            source_code_hash TEXT NOT NULL,
            payload_path TEXT NOT NULL,
            insufficient_reason TEXT,
            created_at TEXT NOT NULL,
            started_at TEXT,
            computed_at TEXT,
            committed_at TEXT,
            UNIQUE (strategy_id, strategy_version, target_execution_date)
        );
        CREATE TABLE IF NOT EXISTS evaluations (
            evaluation_id TEXT PRIMARY KEY,
            observation_id TEXT NOT NULL,
            evaluated_at TEXT NOT NULL,
            status TEXT NOT NULL,
            realized_return REAL,
            payload_path TEXT NOT NULL,
            UNIQUE (observation_id)
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            event TEXT NOT NULL,
            observation_id TEXT,
            detail_json TEXT
        );
        CREATE TABLE IF NOT EXISTS evaluation_attempts (
            attempt_id TEXT PRIMARY KEY,
            observation_id TEXT NOT NULL,
            attempted_at TEXT NOT NULL,
            lifecycle_state TEXT NOT NULL,
            reason TEXT,
            realized_return REAL,
            payload_path TEXT NOT NULL,
            data_signature TEXT,
            schema_version TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_eval_attempts_obs ON evaluation_attempts (observation_id, created_at);
        CREATE TABLE IF NOT EXISTS evaluation_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            observation_id TEXT NOT NULL,
            ts TEXT NOT NULL,
            lifecycle_state TEXT NOT NULL,
            reason TEXT,
            detail_json TEXT
        );
        CREATE TABLE IF NOT EXISTS publication_confirmations (
            observation_id TEXT PRIMARY KEY,
            strategy_id TEXT NOT NULL,
            target_execution_date TEXT NOT NULL,
            payload_path TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            persistence_started_at TEXT NOT NULL,
            persistence_confirmed_at TEXT,
            confirmed INTEGER NOT NULL DEFAULT 0,
            provenance TEXT NOT NULL,
            proof_level TEXT,
            confirmation_path TEXT,
            detail_json TEXT
        );
        CREATE TABLE IF NOT EXISTS publication_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            observation_id TEXT,
            ts TEXT NOT NULL,
            event TEXT NOT NULL,
            detail_json TEXT
        );
        """
    )
    # backward-compatible schema migration for pre-v2/v3 databases (old rows keep NULLs)
    cols = {r[1] for r in con.execute("PRAGMA table_info(observations)").fetchall()}
    for col in TIMESTAMP_FIELDS:
        if col not in cols:
            con.execute(f"ALTER TABLE observations ADD COLUMN {col} TEXT")
    for col in ("proof_level", "payload_created_at", "persistence_started_at", "persistence_confirmed_at", "source_data_available_at"):
        if col not in cols:
            con.execute(f"ALTER TABLE observations ADD COLUMN {col} TEXT")
    con.commit()
    return con


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)


def _write_once(path: Path, payload: dict[str, Any]) -> str:
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if json.dumps(old, ensure_ascii=False, sort_keys=True, default=str) == json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str):
            return "already_identical"
        raise ForwardImmutabilityError(f"refusing to overwrite immutable forward file {path}: content differs")
    _write_json(path, payload)
    return "written"


def _canonical_hash(payload: Any) -> str:
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


PREDICTION_HASH_KEYS = (
    "schema", "observation_id", "strategy_id", "strategy_version", "signal_date",
    "target_execution_date", "data_available_at", "data_cutoff", "target_execution_time",
    "target_symbols", "target_weights", "target_scores", "expected_cost",
    "execution_rules", "source_data_hash", "source_code_hash",
    "strategy_content_hash", "universe_definition", "evaluation_protocol",
    "generated_at", "provenance",
)


V3_HASH_KEYS = (
    "protocol_version", "payload_created_at", "persistence_started_at",
    "source_data_available_at", "proof_level",
)


def immutable_prediction_hash(payload: dict[str, Any]) -> str:
    """Immutable hash covering prediction content.

    Legacy v1 payloads (no ``committed_at`` and schema v1) are hashed with the
    original key set so preserved old records keep auditing cleanly; v2 payloads
    additionally cover ``started_at``/``computed_at``/``committed_at``; v3 adds
    persistence-time fields (the confirmation time lives in a separate immutable
    publication confirmation record and is not part of this pre-confirmation hash).
    """
    schema = payload.get("schema")
    if schema == "quantlab.forward_observation.v3":
        keys = PREDICTION_HASH_KEYS + TIMESTAMP_FIELDS + V3_HASH_KEYS
        return _canonical_hash({k: payload.get(k) for k in keys})
    legacy = schema == FORWARD_SCHEMA_V1 and not any(k in payload for k in TIMESTAMP_FIELDS)
    keys = PREDICTION_HASH_KEYS if legacy else PREDICTION_HASH_KEYS + TIMESTAMP_FIELDS
    return _canonical_hash({k: payload.get(k) for k in keys})


def _parse_dt(value: str | dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.UTC)
    try:
        t = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.UTC)
    except Exception:  # noqa: BLE001
        return None


def _cst(day: dt.date, t: dt.time) -> dt.datetime:
    return dt.datetime.combine(day, t, tzinfo=CST)


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_ts(t: dt.datetime) -> str:
    """Phase timestamp ISO format preserving sub-second precision when present."""
    return t.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def _calendar(store: Any) -> list[dt.date]:
    cal = store.read_dataset("trade_calendar")
    if cal.height == 0:
        return []
    return sorted(d for d in cal["trade_date"].to_list() if isinstance(d, dt.date))


def _next_trading_day(calendar: list[dt.date], day: dt.date) -> dt.date:
    for d in calendar:
        if d > day:
            return d
    nxt = day + dt.timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += dt.timedelta(days=1)
    return nxt


def expected_latest_closed_day(store: Any, now: dt.datetime | None = None) -> dt.date | None:
    cal = _calendar(store)
    if not cal:
        return None
    now = now or utc_now()
    now_cst = now.astimezone(CST)
    today = now_cst.date()
    cands = [d for d in cal if d < today]
    if today in set(cal) and now_cst.time() >= CLOSE_READY:
        cands.append(today)
    return max(cands) if cands else None


def _latest_bar_date(store: Any) -> dt.date | None:
    bars = store.read_dataset("stock_bars")
    if bars.height == 0:
        return None
    m = bars.select(pl.col("date").max()).item()
    return m if isinstance(m, dt.date) else None


def init_forward(store: Any) -> dict[str, Any]:
    root = forward_root(store)
    for sub in ("strategies", "predictions", "evaluations", "reports"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    con = _db(store)
    con.close()
    manifest = {
        "schema": "quantlab.forward_manifest.v1",
        "created_at": now_iso(),
        "mode": "local_simulation_only_no_broker_no_orders_no_external_scheduler",
        "hard_rules": [
            "TRUE_PROSPECTIVE requires data_available_at <= generated_at < target_execution_time and data_cutoff == signal_date < target date (next trading day).",
            "Predictions are write-once; different content raises, identical regeneration is a no-op.",
            "Realized execution and return are appended in separate evaluation files; provenance/timestamps never overwritten.",
            "No simulated timestamps, no historical replay labelled prospective, no broker/live orders.",
        ],
        "strategies": [s["strategy_id"] for s in STRATEGIES],
    }
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        _write_json(manifest_path, manifest)
    return {"root": str(root), "manifest": str(manifest_path), "strategies": [s["strategy_id"] for s in STRATEGIES], "db": str(root / "forward.sqlite")}


def register_strategies(store: Any, *, strategy_ids: list[str] | None = None) -> dict[str, Any]:
    """Freeze strategy definitions (immutable per strategy_id + version)."""
    init_forward(store)
    root = forward_root(store)
    con = _db(store)
    fp = compute_implementation_fingerprint()
    data_version = store.compute_data_version(record=False)
    results = []
    for s in STRATEGIES:
        if strategy_ids and s["strategy_id"] not in strategy_ids:
            continue
        # Strategy definition content is frozen at registration.  Registration
        # environment provenance (git commit / code fingerprint / data version)
        # is recorded for new registrations but does not make an intact frozen
        # strategy stale when it is re-verified later.
        core = {
            "schema": "quantlab.forward_strategy.v1",
            "strategy_id": s["strategy_id"],
            "strategy_version": s["strategy_version"],
            "title": s["title"],
            "kind": s["kind"],
            "factor_expression": s["factor_expression"],
            "factor_version": s["factor_version"],
            "builtin_factor": s.get("builtin_factor"),
            "random_seed": s.get("random_seed"),
            "direction": s["direction"],
            "top_n": s["top_n"],
            "selection": s["selection"],
            "observation_only": True,
            "model_version": "phase6-forward-v1",
            "universe_definition": UNIVERSE_DEFINITION,
            "cost_model": COST_MODEL,
            "evaluation_protocol": EVALUATION_PROTOCOL,
            "data_cutoff": "latest closed trading day in warehouse at generation time",
            "observation_start": "first target executed after registration (real generation timestamp only)",
        }
        payload = {
            **core,
            "code_fingerprint": fp.fingerprint,
            "git_commit": fp.git_commit,
            "data_version_at_registration": data_version,
            "source_code_hash": fp.fingerprint,
            "registered_at": now_iso(),
        }
        chash = _canonical_hash({k: v for k, v in payload.items() if k != "registered_at"})
        payload["strategy_content_hash"] = chash
        path = root / "strategies" / f"{s['strategy_id']}__v{s['strategy_version']}.json"
        existing = con.execute(
            "SELECT content_hash, payload_json FROM strategies WHERE strategy_id=? AND strategy_version=?",
            (s["strategy_id"], s["strategy_version"]),
        ).fetchone()
        if existing is not None:
            stored_hash = existing["content_hash"]
            stored_payload = json.loads(existing["payload_json"])
            stored_hash_check = _canonical_hash(
                {k: v for k, v in stored_payload.items() if k not in ("registered_at", "strategy_content_hash")}
            )
            if stored_hash != stored_hash_check or stored_payload.get("strategy_content_hash") != stored_hash:
                con.close()
                raise ForwardImmutabilityError(
                    f"strategy {s['strategy_id']} v{s['strategy_version']} stored payload/hash inconsistent"
                )
            if path.exists():
                file_payload = json.loads(path.read_text(encoding="utf-8"))
                file_hash_check = _canonical_hash(
                    {k: v for k, v in file_payload.items() if k not in ("registered_at", "strategy_content_hash")}
                )
                if file_hash_check != stored_hash or file_payload.get("strategy_content_hash") != stored_hash:
                    con.close()
                    raise ForwardImmutabilityError(f"strategy file {path} exists with different content")
            else:
                con.close()
                raise ForwardImmutabilityError(f"strategy file {path} missing for registered strategy")
            if any(stored_payload.get(k) != v for k, v in core.items()):
                con.close()
                raise ForwardImmutabilityError(
                    f"strategy {s['strategy_id']} v{s['strategy_version']} definition differs from frozen registration; bump strategy_version"
                )
            results.append({"strategy_id": s["strategy_id"], "version": s["strategy_version"], "status": "already_identical", "content_hash": stored_hash})
            continue
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            if old.get("strategy_content_hash") != chash:
                con.close()
                raise ForwardImmutabilityError(f"strategy file {path} exists with different content")
        _write_once(path, payload)
        con.execute(
            "INSERT INTO strategies (strategy_id, strategy_version, content_hash, payload_json, registered_at) VALUES (?,?,?,?,?)",
            (s["strategy_id"], s["strategy_version"], chash, json.dumps(payload, sort_keys=True, default=str), payload["registered_at"]),
        )
        results.append({"strategy_id": s["strategy_id"], "version": s["strategy_version"], "status": "registered", "content_hash": chash})
    con.commit()
    con.close()
    return {"root": str(root), "n_registered": len(results), "strategies": results}


def _load_strategy(store: Any, strategy_id: str, version: str) -> dict[str, Any]:
    con = _db(store)
    row = con.execute(
        "SELECT payload_json FROM strategies WHERE strategy_id=? AND strategy_version=?", (strategy_id, version)
    ).fetchone()
    con.close()
    if row is None:
        raise QuantlabError(f"forward strategy {strategy_id} v{version} not registered; run forward register")
    return json.loads(row["payload_json"])


def _factor_matrix(panel: Any, strategy: dict[str, Any]) -> np.ndarray:
    """Evaluate the frozen factor expression on the loaded panel (last row used)."""
    from quantlab.engine.expressions import evaluate_dense, parse_expression

    kind = strategy["kind"]
    if kind == "theoretical_ew":
        return np.ones((panel.n_days, panel.n_syms), dtype=np.float64)
    if kind == "index":
        return np.ones((panel.n_days, panel.n_syms), dtype=np.float64)
    if kind == "random":
        # random selection handled separately; return dummy finite values
        return np.ones((panel.n_days, panel.n_syms), dtype=np.float64)
    if kind == "factor_expression":
        bf = strategy.get("builtin_factor")
        if bf and strategy.get("factor_expression") in ("float_market_cap", "amount_mean_20", "volatility_20", "reversal_20"):
            from quantlab.engine.expressions import EvalContext

            ctx = EvalContext(panel)
            return np.asarray(ctx.existing_factor(bf), dtype=np.float64)
        ast = parse_expression(str(strategy["factor_expression"]))
        return np.asarray(evaluate_dense(ast, panel), dtype=np.float64)
    raise QuantlabError(f"unknown forward strategy kind {kind!r}")


def _select_symbols(
    strategy: dict[str, Any], values: np.ndarray, eligible: np.ndarray, symbols: list[str], signal_date: dt.date
) -> tuple[list[str], dict[str, float], dict[str, float]]:
    idx = np.flatnonzero(eligible)
    kind = strategy["kind"]
    n = int(strategy.get("top_n") or 0)
    if kind in ("theoretical_ew",):
        chosen = idx
        w = 1.0 / max(len(chosen), 1)
        return [symbols[i] for i in chosen], {symbols[i]: w for i in chosen}, {symbols[i]: float(values[i]) for i in chosen}
    if kind == "index":
        return [], {}, {}
    if kind == "random":
        seed = int(strategy.get("random_seed", 20260101))
        ss = np.random.SeedSequence([seed & 0xFFFFFFFF, int(signal_date.toordinal())])
        rng = np.random.Generator(np.random.PCG64(ss))
        perm = rng.permutation(len(idx))
        chosen = idx[perm[: min(n, len(idx))]]
        w = 1.0 / max(len(chosen), 1)
        return [symbols[i] for i in chosen], {symbols[i]: w for i in chosen}, {symbols[i]: float(perm[j]) for j, i in enumerate(chosen)}
    # factor selection
    vals = values[idx]
    ok = np.isfinite(vals) & (vals != 0 if strategy.get("direction") != "all" else True)
    # for factor expressions, zero values may be legitimate (e.g. zero vol) -> only require finite
    ok = np.isfinite(vals)
    cand_idx = idx[ok]
    if cand_idx.size == 0:
        return [], {}, {}
    desc = str(strategy.get("direction", "ascending")).lower() == "descending"
    # deterministic tie-break by symbol lexicographic (sort by symbol first)
    sym_order = sorted(range(len(cand_idx)), key=lambda j: symbols[int(cand_idx[j])])
    cand_sorted = np.array([cand_idx[j] for j in sym_order], dtype=np.int64)
    vals_sorted = values[cand_sorted]
    order = np.argsort(-vals_sorted if desc else vals_sorted, kind="mergesort")
    chosen = cand_sorted[order[: min(n, len(order))]] if n > 0 else cand_sorted
    w = 1.0 / max(len(chosen), 1)
    return [symbols[i] for i in chosen], {symbols[i]: w for i in chosen}, {symbols[i]: float(values[i]) for i in chosen}


def _classify_provenance(
    started_at: dt.datetime,
    computed_at: dt.datetime,
    committed_at: dt.datetime,
    data_available_at: dt.datetime,
    target_execution_time: dt.datetime,
    signal_date: dt.date,
    data_cutoff: dt.date,
    target_date: dt.date,
    next_trading_day: dt.date,
    has_weights: bool,
    weights_valid: bool,
) -> tuple[str, list[str]]:
    """Classify provenance from real phase timestamps.

    Strict rule: ``TRUE_PROSPECTIVE`` needs the prediction durably committed
    strictly before the target open (``committed_at < target_execution_time``);
    ``computed_at``/``committed_at`` are never allowed before actual computation
    or before data availability, and ``generated_at`` alone is insufficient.
    Equal timestamps (``committed_at == target_execution_time``) are NOT
    prospective.
    """
    reasons: list[str] = []
    if signal_date != data_cutoff:
        reasons.append("signal_date != data_cutoff")
    if data_cutoff > signal_date:
        reasons.append("data_cutoff after signal date")
    if target_date != next_trading_day or target_date <= signal_date:
        reasons.append("target date is not the next legal trading day after signal date")
    if started_at > computed_at:
        reasons.append("computed_at before started_at (invalid phase ordering)")
    if computed_at > committed_at:
        reasons.append("committed_at before computed_at (invalid phase ordering)")
    if started_at < data_available_at:
        reasons.append("started_at before data availability (future data risk)")
    if computed_at < data_available_at:
        reasons.append("computed_at before data availability (future data risk)")
    if committed_at < data_available_at:
        reasons.append("committed_at before data availability (future data risk)")
    if not has_weights or not weights_valid:
        reasons.append("empty/invalid weights")
    if reasons:
        return "INVALID", reasons
    if committed_at < target_execution_time and signal_date <= data_cutoff:
        return "TRUE_PROSPECTIVE", []
    return "BACKFILLED", ["committed_at at/after target_execution_time (post-target or equal boundary; never prospective)"]


def _target_open_dt(day: dt.date) -> dt.datetime:
    return _cst(day, MARKET_OPEN)


def _data_available_dt(cutoff: dt.date) -> dt.datetime:
    return _cst(cutoff, MARKET_CLOSE)


def generate_forward(
    store: Any,
    *,
    strategy_ids: list[str] | None = None,
    signal_date: dt.date | str | None = None,
    now: dt.datetime | None = None,
    clock: Callable[[], dt.datetime] | None = None,
    mode: str = "latest",
) -> dict[str, Any]:
    """Generate immutable next-open observation predictions from the latest closed data.

    Three real phase timestamps are recorded per observation: ``started_at``
    (generation begins), ``computed_at`` (factor evaluation/selection done) and
    ``committed_at`` (write-once commit begins; always sampled after computation).
    ``generated_at`` is preserved for compatibility and equals ``started_at``.
    Provenance is derived from ``committed_at`` (never ``generated_at`` alone);
    a prediction committed at/after target open is stored honestly as BACKFILLED.
    Stale warehouse data is reported as INSUFFICIENT_DATA (never fabricated as
    current).

    ``now`` fixes all phases to one timestamp (tests/back-compat); ``clock`` lets
    callers/tests supply real phase timestamps.  The CLI never simulates time.
    """
    from quantlab.engine.executor import OVERLAY_REL
    from quantlab.experiments.low_liquidity_research import load_research_panel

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

    started_at = _tick()
    init_forward(store)
    con = _db(store)
    n_strat = con.execute("SELECT COUNT(*) FROM strategies").fetchone()[0]
    if n_strat == 0:
        con.close()
        raise QuantlabError("no forward strategies registered; run `quantlab forward register` first")

    generated_at = started_at
    calendar = _calendar(store)
    latest_bar = _latest_bar_date(store)
    if latest_bar is None:
        return {"status": "INSUFFICIENT_DATA", "blocker": "warehouse has no stock bars", "created": 0}
    sig_date = dt.date.fromisoformat(str(signal_date)) if signal_date else latest_bar
    target_date = _next_trading_day(calendar, sig_date)
    data_available_at = _data_available_dt(sig_date)
    target_execution_time = _target_open_dt(target_date)

    fp = compute_implementation_fingerprint()
    data_version = store.compute_data_version(record=False)

    # load panel once around signal_date
    overlay = None
    op = Path(store.settings.artifacts_dir) / OVERLAY_REL
    if op.exists():
        overlay = pl.read_parquet(op)
    panel = load_research_panel(
        store,
        start_date=sig_date,
        end_date=sig_date,
        warmup_calendar_days=400,
        label_buffer_days=20,
        float_shares_overlay=overlay,
    )
    row = panel.date_row(sig_date)
    if row is None:
        return {"status": "INSUFFICIENT_DATA", "blocker": f"signal date {sig_date} not in calendar", "created": 0}
    eligible = panel.eligibility(st_source="legacy", min_listing_days=250, exclude_st=True, require_tradable=True)[row]
    symbols = list(panel.symbols)
    ids = strategy_ids or [s["strategy_id"] for s in STRATEGIES]
    out_records = []
    n_true = n_back = n_invalid = n_insufficient = n_identical = n_created = 0
    for sid in ids:
        if sid not in STRATEGY_BY_ID:
            raise QuantlabError(f"unknown forward strategy {sid!r}")
        sdef = STRATEGY_BY_ID[sid]
        version = sdef["strategy_version"]
        strat = _load_strategy(store, sid, version)
        values = _factor_matrix(panel, strat)[row]
        target_symbols, target_weights, target_scores = _select_symbols(strat, values, eligible, symbols, sig_date)
        has_weights = bool(target_weights) or strat["kind"] == "index"
        weights_valid = has_weights and ((sum(target_weights.values()) - 1.0) ** 2 <= 1e-12 if target_weights else True)
        # Phase timestamps: computed_at after factor evaluation/selection; committed_at
        # sampled as late as possible, after all payload content is prepared and
        # immediately before classification/hash/write-once commit (never before
        # computation; sub-second precision preserved).
        computed_at = _tick()
        obs_id = hashlib.sha256(f"{sid}|{version}|{target_date.isoformat()}".encode()).hexdigest()[:16]
        expected_cost_rate = 0.0 if strat["kind"] in ("index", "theoretical_ew") else round(0.0003 + 0.0005 + 0.00025 + 0.00001, 6)
        base_payload = {
            "schema": FORWARD_SCHEMA,
            "observation_id": obs_id,
            "strategy_id": sid,
            "strategy_version": version,
            "strategy_content_hash": strat["strategy_content_hash"],
            "generated_at": _iso_ts(generated_at),
            "started_at": _iso_ts(started_at),
            "computed_at": _iso_ts(computed_at),
            "data_available_at": _iso(data_available_at),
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
        }
        committed_at = _tick()
        expected_latest = expected_latest_closed_day(store, committed_at)
        stale = expected_latest is not None and sig_date < expected_latest
        prov, reasons = _classify_provenance(
            started_at, computed_at, committed_at, data_available_at, target_execution_time,
            sig_date, sig_date, target_date, _next_trading_day(calendar, sig_date),
            has_weights, weights_valid,
        )
        # explicit insufficient-data lifecycle for stale warehouse data (kept separate from provenance)
        insufficient_reason = None
        lifecycle = "PENDING"
        if stale:
            lifecycle = "INSUFFICIENT_DATA"
            insufficient_reason = (
                f"warehouse latest bar {sig_date} is older than latest closed trading day {expected_latest}; "
                "attempted incremental data update is tracked in docs/PHASE6_PROGRESS.md; no fake prospective record"
            )
        if not has_weights:
            lifecycle = "INSUFFICIENT_DATA"
            insufficient_reason = "no target symbols/weights available at signal date"
        payload = dict(base_payload)
        payload.update({
            "committed_at": _iso_ts(committed_at),
            "provenance": prov,
            "provenance_reasons": reasons,
            "lifecycle_status": lifecycle,
            "insufficient_reason": insufficient_reason,
        })
        payload["immutable_prediction_hash"] = immutable_prediction_hash(payload)
        # write-once: check existing key
        path = forward_root(store) / "predictions" / sid / f"{obs_id}.json"
        existing = con.execute(
            "SELECT immutable_prediction_hash, payload_path FROM observations WHERE strategy_id=? AND strategy_version=? AND target_execution_date=?",
            (sid, version, target_date.isoformat()),
        ).fetchone()
        if existing is not None:
            if existing["immutable_prediction_hash"] != payload["immutable_prediction_hash"]:
                if stale:
                    # Stale-data rerun must never overwrite or conflict-raise over a
                    # preserved record; report the existing immutable record honestly.
                    n_insufficient += 1
                    out_records.append({
                        "strategy_id": sid, "observation_id": obs_id, "status": "already_existing_stale_no_overwrite",
                        "provenance": payload.get("provenance"), "lifecycle_status": "INSUFFICIENT_DATA",
                        "blocker": f"existing immutable record preserved; {insufficient_reason}",
                    })
                    continue
                con.close()
                raise ForwardImmutabilityError(
                    f"conflicting forward prediction for {sid} v{version} target {target_date}: "
                    f"existing hash {existing['immutable_prediction_hash']} != new {payload['immutable_prediction_hash']}"
                )
            n_identical += 1
            out_records.append({"strategy_id": sid, "observation_id": obs_id, "status": "already_identical", "provenance": prov, "lifecycle_status": lifecycle})
            continue
        _write_once(path, payload)
        con.execute(
            """INSERT INTO observations (observation_id, strategy_id, strategy_version, signal_date,
               target_execution_date, generated_at, data_available_at, data_cutoff, target_execution_time,
               provenance, lifecycle_status, immutable_prediction_hash, source_data_hash, source_code_hash,
               payload_path, insufficient_reason, created_at, started_at, computed_at, committed_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                obs_id, sid, version, sig_date.isoformat(), target_date.isoformat(), payload["generated_at"],
                payload["data_available_at"], payload["data_cutoff"], payload["target_execution_time"],
                prov, lifecycle, payload["immutable_prediction_hash"], data_version, fp.fingerprint,
                str(path), insufficient_reason, now_iso(),
                payload["started_at"], payload["computed_at"], payload["committed_at"],
            ),
        )
        con.execute(
            "INSERT INTO events (ts, event, observation_id, detail_json) VALUES (?,?,?,?)",
            (now_iso(), "prediction_written", obs_id, json.dumps({"provenance": prov, "lifecycle": lifecycle}, default=str)),
        )
        con.commit()
        n_created += 1
        if prov == "TRUE_PROSPECTIVE":
            n_true += 1
        elif prov == "BACKFILLED":
            n_back += 1
        else:
            n_invalid += 1
        if lifecycle == "INSUFFICIENT_DATA":
            n_insufficient += 1
        out_records.append({"strategy_id": sid, "observation_id": obs_id, "status": "written", "provenance": prov, "lifecycle_status": lifecycle})
    con.close()
    summary_status = "INSUFFICIENT_DATA" if stale else ("OK" if n_invalid == 0 else "PARTIAL_INVALID")
    result = {
        "status": summary_status,
        "signal_date": sig_date.isoformat(),
        "target_execution_date": target_date.isoformat(),
        "target_execution_time": _iso(target_execution_time),
        "generated_at": _iso_ts(generated_at),
        "started_at": _iso_ts(started_at),
        "computed_at": _iso_ts(computed_at),
        "committed_at": _iso_ts(committed_at),
        "data_cutoff": sig_date.isoformat(),
        "data_available_at": _iso(data_available_at),
        "expected_latest_closed_trading_day": expected_latest.isoformat() if expected_latest else None,
        "stale_data": stale,
        "blocker": (
            f"warehouse latest bar {sig_date} < expected latest closed trading day {expected_latest}; update data before true prospective generation"
            if stale else None
        ),
        "created": n_created,
        "already_identical": n_identical,
        "n_true_prospective": n_true,
        "n_backfilled": n_back,
        "n_invalid": n_invalid,
        "n_insufficient_data": n_insufficient,
        "true_prospective_requires": f"committed_at < {_iso(target_execution_time)} (strict) and data_cutoff == signal_date == latest closed bar; generated_at alone insufficient",
        "records": out_records,
    }
    _write_json(forward_root(store) / "reports" / f"generate_{sig_date.isoformat()}.json", result)
    return result


def _price_open(store: Any, symbols: list[str], day: dt.date, *, index_symbol: str | None = None) -> dict[str, float]:
    if index_symbol:
        df = store.read_dataset("index_bars", start=day, end=day)
        if df.height == 0:
            return {}
        d = df.filter((pl.col("symbol") == index_symbol) & (pl.col("date") == day))
        if d.height == 0:
            return {}
        v = d["open"].to_list()[0]
        return {index_symbol: float(v)} if v is not None and np.isfinite(float(v)) and float(v) > 0 else {}
    if not symbols:
        return {}
    df = store.read_dataset("stock_bars", symbols=symbols, start=day, end=day)
    if df.height == 0:
        return {}
    sub = df.filter((pl.col("date") == day) & pl.col("symbol").is_in(symbols))
    out: dict[str, float] = {}
    for r in sub.select("symbol", "open").to_dicts():
        v = r.get("open")
        if v is not None and np.isfinite(float(v)) and float(v) > 0:
            out[str(r["symbol"])] = float(v)
    return out


def _latest_index_bar_date(store: Any) -> dt.date | None:
    bars = store.read_dataset("index_bars")
    if bars.height == 0:
        return None
    m = bars.select(pl.col("date").max()).item()
    return m if isinstance(m, dt.date) else None


def _load_suspension_ranges(store: Any) -> dict[str, list[tuple[dt.date | None, dt.date | None, dt.date | None]]]:
    try:
        df = store.read_dataset("suspensions")
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, list[tuple[dt.date | None, dt.date | None, dt.date | None]]] = {}
    if df.height == 0 or "symbol" not in df.columns:
        return out
    for r in df.to_dicts():
        def _d(v: Any) -> dt.date | None:
            if isinstance(v, dt.date):
                return v
            if v is None:
                return None
            try:
                return dt.date.fromisoformat(str(v)[:10])
            except Exception:  # noqa: BLE001
                return None
        out.setdefault(str(r["symbol"]), []).append((_d(r.get("suspend_start")), _d(r.get("suspend_end")), _d(r.get("resume_date"))))
    return out


def _is_suspended(ranges: dict[str, Any], symbol: str, day: dt.date) -> bool:
    for start, end, resume in ranges.get(symbol, []):
        if start is not None and start <= day:
            if end is not None and day <= end:
                return True
            if end is None and (resume is None or day < resume):
                return True
    return False


def _load_delist_map(store: Any) -> dict[str, dt.date]:
    try:
        df = store.read_dataset("delistings")
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, dt.date] = {}
    if df.height == 0 or "symbol" not in df.columns:
        return out
    for r in df.to_dicts():
        d = r.get("delist_date")
        if isinstance(d, dt.date):
            out[str(r["symbol"])] = d
        elif d is not None:
            with contextlib.suppress(Exception):
                out[str(r["symbol"])] = dt.date.fromisoformat(str(d)[:10])
    return out


def _quote_status(
    symbol: str,
    day: dt.date,
    bars_map: dict[str, dict[str, Any]],
    latest_bar: dt.date | None,
    susp: dict[str, Any],
    delist: dict[str, dt.date],
) -> tuple[str, float | None]:
    """Classify a symbol's open quote on ``day``: OK / SUSPENDED / DELISTED / DATA_MISSING."""
    bar = bars_map.get(symbol)
    if bar is not None:
        v = bar.get("open")
        if v is not None and np.isfinite(float(v)) and float(v) > 0:
            return "OK", float(v)
        return "SUSPENDED", None
    dd = delist.get(symbol)
    if dd is not None and day >= dd:
        return "DELISTED", None
    if _is_suspended(susp, symbol, day):
        return "SUSPENDED", None
    # no row for this symbol: if the warehouse date itself is missing treat as late data;
    # if the warehouse has reached ``day`` but the symbol has no bar it is a data gap /
    # unexplained missing quote (distinct from known suspension/delisting).
    if latest_bar is not None and latest_bar < day:
        return "DATA_MISSING", None
    return "DATA_MISSING", None


def _last_valid_close(store: Any, symbol: str, on_or_before: dt.date, *, lookback_days: int = 90) -> tuple[float | None, str | None]:
    start = on_or_before - dt.timedelta(days=lookback_days)
    df = store.read_dataset("stock_bars", symbols=[symbol], start=start, end=on_or_before)
    if df.height == 0:
        return None, None
    sub = df.sort("date").tail(1).to_dicts()[0]
    v = sub.get("close")
    d = sub.get("date")
    if v is None or not np.isfinite(float(v)) or float(v) <= 0:
        return None, None
    return float(v), (d.isoformat() if isinstance(d, dt.date) else str(d)[:10])


VALUATION_POLICY_V2 = {
    "missing_entry": "unfilled_cash_zero_return (weight kept in cash, never silently renormalised)",
    "missing_exit_suspended_or_delisted": "frozen position marked at last valid close on/before exit date; base return uses frozen mark; uncertainty range low = total loss (-100%), high = frozen mark",
    "missing_quote_data": "does not finalise: WAITING_FOR_DATA if no symbols complete, PARTIALLY_EVALUATED if some complete (auto-retry when data arrives)",
    "cost_application": "buy+sell cost applied on entered weight only; cash portion bears no cost",
    "legacy_convention": "v1 evaluations excluded unpriced symbols and renormalised to priced symbols; retained untouched and labelled legacy",
}


def _attempt_id(oid: str, state: str, data_sig: str, realized: float | None) -> str:
    return hashlib.sha256(f"{oid}|{state}|{data_sig}|{realized}".encode()).hexdigest()[:16]


def _record_eval_attempt(
    store: Any,
    con: sqlite3.Connection,
    *,
    oid: str,
    state: str,
    reason: str | None,
    payload: dict[str, Any],
    data_sig: str,
    realized_return: float | None,
    attempted_at: str,
) -> str:
    """Append one evaluation attempt (append-only payload file + DB row)."""
    aid = _attempt_id(oid, state, data_sig, realized_return)
    path = forward_root(store) / "evaluations" / "attempts" / oid / f"{aid}.json"
    payload = dict(payload)
    payload.setdefault("attempt_id", aid)
    payload.setdefault("attempted_at", attempted_at)
    payload.setdefault("lifecycle_state", state)
    payload.setdefault("status", state)
    payload.setdefault("append_only", True)
    _write_once(path, payload)
    try:
        con.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        con.rollback()
        con.execute("BEGIN IMMEDIATE")
    try:
        if state == "EVALUATED" and con.execute(
            "SELECT 1 FROM evaluation_attempts WHERE observation_id=? AND lifecycle_state='EVALUATED' LIMIT 1", (oid,)
        ).fetchone() is not None:
            con.rollback()
            return "already_evaluated"
        if con.execute("SELECT 1 FROM evaluation_attempts WHERE attempt_id=?", (aid,)).fetchone() is not None:
            con.rollback()
            return "already_attempt"
        con.execute(
            """INSERT INTO evaluation_attempts (attempt_id, observation_id, attempted_at, lifecycle_state,
               reason, realized_return, payload_path, data_signature, schema_version, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (aid, oid, attempted_at, state, reason, realized_return, str(path), data_sig, payload.get("schema"), attempted_at),
        )
        con.execute("UPDATE observations SET lifecycle_status=? WHERE observation_id=?", (state, oid))
        con.execute(
            "INSERT INTO evaluation_events (observation_id, ts, lifecycle_state, reason, detail_json) VALUES (?,?,?,?,?)",
            (oid, attempted_at, state, reason, json.dumps({"attempt_id": aid, "realized_return": realized_return}, default=str)),
        )
        con.execute(
            "INSERT INTO events (ts, event, observation_id, detail_json) VALUES (?,?,?,?)",
            (attempted_at, f"evaluation_{state.lower()}", oid, json.dumps({"attempt_id": aid, "state": state, "reason": reason}, default=str)),
        )
        con.commit()
        return "recorded"
    except Exception:
        con.rollback()
        raise


def evaluate_forward(store: Any, *, observation_id: str | None = None, now: dt.datetime | None = None) -> dict[str, Any]:
    """Append-only realized evaluation for matured predictions with an auto-retrying lifecycle.

    Provenance (TRUE_PROSPECTIVE/BACKFILLED/INVALID/INCONCLUSIVE) is immutable and
    never touched here.  Lifecycle states: PENDING / WAITING_FOR_ENTRY /
    WAITING_FOR_EXIT / WAITING_FOR_DATA / PARTIALLY_EVALUATED / EVALUATED /
    BLOCKED / FAILED.  Only a validated EVALUATED attempt is terminal; every
    waiting state is retried on the next call when data/trading time advances.
    Legacy INSUFFICIENT_DATA evaluations are preserved untouched and re-evaluable;
    new attempts are stored append-only in ``evaluation_attempts`` and files under
    ``evaluations/attempts/<observation_id>/``.
    """
    init_forward(store)
    con = _db(store)
    con.isolation_level = None
    if observation_id:
        rows = con.execute("SELECT * FROM observations WHERE observation_id=?", (observation_id,)).fetchall()
    else:
        rows = con.execute("SELECT * FROM observations ORDER BY target_execution_date, strategy_id").fetchall()
    calendar = _calendar(store)
    susp = _load_suspension_ranges(store)
    delist = _load_delist_map(store)
    latest_stock_bar = _latest_bar_date(store)
    latest_index_bar = _latest_index_bar_date(store)
    now_utc = (now or utc_now()).astimezone(dt.UTC)
    evaluated = 0
    waiting = 0
    failed = 0
    pending_or_existing = 0
    details: list[dict[str, Any]] = []

    def _data_sig(extra: str = "") -> str:
        return f"stock={latest_stock_bar}|index={latest_index_bar}|{extra}"

    for row in rows:
        d = dict(row)
        oid = d["observation_id"]
        # validated legacy EVALUATED counts as terminal; legacy INSUFFICIENT_DATA is re-evaluable
        legacy_eval = con.execute(
            "SELECT * FROM evaluations WHERE observation_id=? ORDER BY evaluated_at DESC LIMIT 1", (oid,)
        ).fetchone()
        if legacy_eval is not None and legacy_eval["status"] == "EVALUATED":
            pending_or_existing += 1
            details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": "already_evaluated", "lifecycle_state": "EVALUATED", "realized_return": legacy_eval["realized_return"], "source": "legacy_v1"})
            continue
        latest_attempt = con.execute(
            "SELECT * FROM evaluation_attempts WHERE observation_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (oid,)
        ).fetchone()
        if latest_attempt is not None and latest_attempt["lifecycle_state"] == "EVALUATED":
            pending_or_existing += 1
            details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": "already_evaluated", "lifecycle_state": "EVALUATED", "realized_return": latest_attempt["realized_return"]})
            continue
        try:
            payload = json.loads(Path(d["payload_path"]).read_text(encoding="utf-8"))
            target_day = dt.date.fromisoformat(d["target_execution_date"])
            exit_day = _next_trading_day(calendar, target_day)
            target_open = _parse_dt(d.get("target_execution_time")) or _target_open_dt(target_day)
            exit_open = _target_open_dt(exit_day)
            is_index = d["strategy_id"] == "csi500_index"
            idx_sym = "000905"
            syms = list(payload.get("target_symbols") or [])
            weights = payload.get("target_weights") or {}
            one_way = float(((payload.get("expected_cost") or {}).get("one_way_rate")) or 0.0)
            attempted_at = _iso_ts(now_utc)

            state, reason, eval_payload, sig, result_return = None, None, None, None, None

            if now_utc < target_open:
                state = "WAITING_FOR_ENTRY"
                reason = f"target execution time {_iso_ts(target_open)} is in the future"
                sig = _data_sig(f"target={target_day}|entry_future")
                eval_payload = {
                    "schema": "quantlab.forward_evaluation_attempt.v1", "observation_id": oid,
                    "strategy_id": d["strategy_id"], "strategy_version": d["strategy_version"],
                    "target_execution_date": target_day.isoformat(), "exit_date": exit_day.isoformat(),
                    "lifecycle_state": state, "status": state, "reason": reason,
                    "market_time": {"target_open": _iso_ts(target_open), "exit_open": _iso_ts(exit_open)},
                    "realized_return": None, "realized_gross_return": None,
                }
                if latest_attempt is not None and latest_attempt["lifecycle_state"] == state and latest_attempt["data_signature"] == sig:
                    pending_or_existing += 1
                    details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": f"already_{state.lower()}", "lifecycle_state": state, "realized_return": None})
                    continue
            elif is_index:
                if latest_index_bar is None or latest_index_bar < target_day:
                    state = "WAITING_FOR_DATA"
                    reason = f"index entry data not available (latest index bar {latest_index_bar} < target {target_day})"
                else:
                    entry_df = store.read_dataset("index_bars", start=target_day, end=target_day)
                    entry_px = None
                    if entry_df.height:
                        er = entry_df.filter(pl.col("symbol") == idx_sym)
                        if er.height and er["open"].to_list()[0] and float(er["open"].to_list()[0]) > 0:
                            entry_px = float(er["open"].to_list()[0])
                    if entry_px is None:
                        state = "WAITING_FOR_DATA"
                        reason = f"index entry open missing for {idx_sym} on {target_day}"
                    elif now_utc < exit_open:
                        state = "WAITING_FOR_EXIT"
                        reason = f"exit execution time {_iso_ts(exit_open)} is in the future"
                    else:
                        if latest_index_bar is None or latest_index_bar < exit_day:
                            state = "WAITING_FOR_DATA"
                            reason = f"index exit data not available (latest index bar {latest_index_bar} < exit {exit_day})"
                        else:
                            exit_df = store.read_dataset("index_bars", start=exit_day, end=exit_day)
                            exit_px = None
                            if exit_df.height:
                                xr = exit_df.filter(pl.col("symbol") == idx_sym)
                                if xr.height and xr["open"].to_list()[0] and float(xr["open"].to_list()[0]) > 0:
                                    exit_px = float(xr["open"].to_list()[0])
                            if exit_px is None:
                                state = "WAITING_FOR_DATA"
                                reason = f"index exit open missing for {idx_sym} on {exit_day}"
                            else:
                                gross = exit_px / entry_px - 1.0
                                state = "EVALUATED"
                                result_return = gross
                                eval_payload = {
                                    "schema": "quantlab.forward_evaluation.v2", "observation_id": oid,
                                    "strategy_id": d["strategy_id"], "strategy_version": d["strategy_version"],
                                    "target_execution_date": target_day.isoformat(), "exit_date": exit_day.isoformat(),
                                    "evaluated_at": attempted_at, "lifecycle_state": "EVALUATED", "status": "EVALUATED",
                                    "target_weights": {idx_sym: 1.0},
                                    "actual_fill_weights": {idx_sym: 1.0},
                                    "unfilled_cash_weight": 0.0,
                                    "frozen_positions": [],
                                    "missing_valuations": [],
                                    "valuation_policy": VALUATION_POLICY_V2,
                                    "uncertainty_range": {"low": gross, "high": gross, "base": gross, "method": "index_exact_open_to_open"},
                                    "realized_execution": {
                                        "entry_date": target_day.isoformat(), "exit_date": exit_day.isoformat(),
                                        "horizon": "open_to_next_open", "priced_symbols": [idx_sym],
                                        "n_target": 1, "n_priced": 1, "missing_symbols": [],
                                        "entry_prices": {idx_sym: entry_px}, "exit_prices": {idx_sym: exit_px},
                                        "note": "local simulation from warehouse index open prices; no broker fills",
                                    },
                                    "realized_gross_return": gross, "realized_return": gross,
                                    "cost_deducted": 0.0, "insufficient_reason": None,
                                    "legacy_convention_note": VALUATION_POLICY_V2["legacy_convention"],
                                    "append_only": True,
                                }
                if state != "EVALUATED":
                    sig = _data_sig(f"target={target_day}|exit={exit_day}|{state}|{reason}")
                    eval_payload = {
                        "schema": "quantlab.forward_evaluation_attempt.v1", "observation_id": oid,
                        "strategy_id": d["strategy_id"], "strategy_version": d["strategy_version"],
                        "target_execution_date": target_day.isoformat(), "exit_date": exit_day.isoformat(),
                        "lifecycle_state": state, "status": state, "reason": reason,
                        "market_time": {"target_open": _iso_ts(target_open), "exit_open": _iso_ts(exit_open)},
                        "realized_return": None, "realized_gross_return": None,
                    }
                    if latest_attempt is not None and latest_attempt["lifecycle_state"] == state and latest_attempt["data_signature"] == sig:
                        pending_or_existing += 1
                        details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": f"already_{state.lower()}", "lifecycle_state": state, "realized_return": None})
                        continue
                else:
                    sig = _data_sig(f"target={target_day}|exit={exit_day}|evaluated|{result_return:.10f}")
            else:
                # stock strategy
                if not syms:
                    state = "BLOCKED"
                    reason = "observation has no target symbols/weights; cannot evaluate"
                elif latest_stock_bar is None or latest_stock_bar < target_day:
                    state = "WAITING_FOR_DATA"
                    reason = f"entry data not available (latest stock bar {latest_stock_bar} < target {target_day})"
                elif now_utc < exit_open:
                    state = "WAITING_FOR_EXIT"
                    reason = f"exit execution time {_iso_ts(exit_open)} is in the future"
                else:
                    entry_df = store.read_dataset("stock_bars", start=target_day, end=target_day)
                    entry_bars = {str(r["symbol"]): r for r in entry_df.filter(pl.col("date") == target_day).to_dicts()} if entry_df.height else {}
                    if latest_stock_bar < exit_day:
                        state = "WAITING_FOR_DATA"
                        reason = f"exit data not available (latest stock bar {latest_stock_bar} < exit {exit_day})"
                    else:
                        exit_df = store.read_dataset("stock_bars", start=exit_day, end=exit_day)
                        exit_bars = {str(r["symbol"]): r for r in exit_df.filter(pl.col("date") == exit_day).to_dicts()} if exit_df.height else {}
                        entry_status = {s: _quote_status(s, target_day, entry_bars, latest_stock_bar, susp, delist) for s in syms}
                        exit_status = {s: _quote_status(s, exit_day, exit_bars, latest_stock_bar, susp, delist) for s in syms}
                        data_missing_syms = [s for s in syms if entry_status[s][0] == "DATA_MISSING" or exit_status[s][0] == "DATA_MISSING"]
                        complete_syms = [s for s in syms if entry_status[s][0] == "OK" and exit_status[s][0] == "OK"]
                        if data_missing_syms:
                            if complete_syms or any(entry_status[s][0] == "OK" for s in syms) or any(exit_status[s][0] == "OK" for s in syms):
                                state = "PARTIALLY_EVALUATED"
                                reason = f"{len(data_missing_syms)}/{len(syms)} target symbols missing quotes (data missing/late); {len(complete_syms)} complete; auto-retry when data arrives"
                            else:
                                state = "WAITING_FOR_DATA"
                                reason = f"no target symbols have complete entry/exit quotes (missing quotes on {len(data_missing_syms)} symbols)"
                        else:
                            state = "EVALUATED"
                if state == "EVALUATED":
                    # finalize with explicit v2 valuation policy: no silent dropping
                    contrib_base = 0.0
                    contrib_low = 0.0
                    contrib_high = 0.0
                    entered_w = 0.0
                    actual_fill_weights: dict[str, float] = {}
                    missing_valuations: list[dict[str, Any]] = []
                    frozen_positions: list[dict[str, Any]] = []
                    missing_syms: list[str] = []
                    priced_symbols: list[str] = []
                    entry_prices: dict[str, float | None] = {}
                    exit_prices: dict[str, float | None] = {}
                    for s in syms:
                        w = float(weights.get(s, 0.0))
                        es, ep = entry_status[s]
                        xs, xp = exit_status[s]
                        entry_prices[s] = ep
                        exit_prices[s] = xp
                        if es != "OK" or ep is None:
                            missing_syms.append(s)
                            missing_valuations.append({"symbol": s, "stage": "entry", "status": es, "treatment": "unfilled_cash_zero_return", "weight": w})
                            actual_fill_weights[s] = 0.0
                            # unfilled weight earns zero return in base/low/high
                            continue
                        entered_w += w
                        actual_fill_weights[s] = w
                        if xs == "OK" and xp is not None:
                            r = xp / ep - 1.0
                            contrib_base += w * r
                            contrib_low += w * r
                            contrib_high += w * r
                            priced_symbols.append(s)
                        else:
                            # frozen position: never silently dropped; mark at last valid close
                            last_close, mark_date = _last_valid_close(store, s, exit_day)
                            if last_close is None:
                                last_close = ep
                                mark_date = target_day.isoformat()
                            r_mark = last_close / ep - 1.0
                            contrib_base += w * r_mark
                            contrib_high += w * r_mark
                            contrib_low += w * (-1.0)  # worst case: zero recovery
                            missing_syms.append(s)
                            missing_valuations.append({"symbol": s, "stage": "exit", "status": xs, "treatment": "frozen_last_close_with_uncertainty", "weight": w, "last_valid_close": last_close, "mark_date": mark_date})
                            frozen_positions.append({"symbol": s, "weight": w, "entry_price": ep, "last_valid_close": last_close, "mark_date": mark_date, "valuation_policy": "frozen_last_close", "uncertainty_return_range": [-1.0, r_mark]})
                    cost = 2.0 * one_way * entered_w
                    net_base = contrib_base - cost
                    net_low = contrib_low - cost
                    net_high = contrib_high - cost
                    gross = contrib_base
                    result_return = net_base
                    tf = sum(float(weights.get(s, 0.0)) for s in syms)
                    miss_ratio = (sum(float(weights.get(s, 0.0)) for s in missing_syms) / tf) if tf > 0 else None
                    eval_payload = {
                        "schema": "quantlab.forward_evaluation.v2", "observation_id": oid,
                        "strategy_id": d["strategy_id"], "strategy_version": d["strategy_version"],
                        "target_execution_date": target_day.isoformat(), "exit_date": exit_day.isoformat(),
                        "evaluated_at": attempted_at, "lifecycle_state": "EVALUATED", "status": "EVALUATED",
                        "target_weights": {s: float(weights.get(s, 0.0)) for s in syms},
                        "actual_fill_weights": actual_fill_weights,
                        "unfilled_cash_weight": max(0.0, 1.0 - entered_w),
                        "frozen_positions": frozen_positions,
                        "missing_valuations": missing_valuations,
                        "missing_price_ratio": miss_ratio,
                        "valuation_policy": VALUATION_POLICY_V2,
                        "uncertainty_range": {
                            "low": net_low, "high": net_high, "base": net_base,
                            "method": "base=frozen last valid close for missing exit; low=total loss for missing exit; missing entry=0 cash return; cost on entered weight only",
                        },
                        "realized_execution": {
                            "entry_date": target_day.isoformat(), "exit_date": exit_day.isoformat(),
                            "horizon": "open_to_next_open", "priced_symbols": priced_symbols,
                            "n_target": len(syms), "n_priced": len(priced_symbols),
                            "missing_symbols": missing_syms,
                            "entry_prices": {s: entry_prices.get(s) for s in priced_symbols},
                            "exit_prices": {s: exit_prices.get(s) for s in priced_symbols},
                            "note": "local simulation from warehouse open prices; no broker fills",
                        },
                        "realized_gross_return": gross, "realized_return": net_base,
                        "cost_deducted": cost, "insufficient_reason": None,
                        "legacy_convention_note": VALUATION_POLICY_V2["legacy_convention"],
                        "append_only": True,
                    }
                    sig = _data_sig(f"target={target_day}|exit={exit_day}|evaluated|{net_base:.10f}")
                else:
                    sig = _data_sig(f"target={target_day}|exit={exit_day}|{state}|{reason}")
                    eval_payload = {
                        "schema": "quantlab.forward_evaluation_attempt.v1", "observation_id": oid,
                        "strategy_id": d["strategy_id"], "strategy_version": d["strategy_version"],
                        "target_execution_date": target_day.isoformat(), "exit_date": exit_day.isoformat(),
                        "lifecycle_state": state, "status": state, "reason": reason,
                        "market_time": {"target_open": _iso_ts(target_open), "exit_open": _iso_ts(exit_open)},
                        "realized_return": None, "realized_gross_return": None,
                    }
                    if latest_attempt is not None and latest_attempt["lifecycle_state"] == state and latest_attempt["data_signature"] == sig:
                        pending_or_existing += 1
                        details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": f"already_{state.lower()}", "lifecycle_state": state, "realized_return": None})
                        continue

            rec = _record_eval_attempt(
                store, con, oid=oid, state=state, reason=reason, payload=eval_payload,
                data_sig=sig or _data_sig(), realized_return=result_return, attempted_at=attempted_at,
            )
            if rec == "already_evaluated" and state == "EVALUATED":
                pending_or_existing += 1
                details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": "already_evaluated", "lifecycle_state": "EVALUATED", "realized_return": result_return})
                continue
            if rec == "already_attempt" and state != "EVALUATED":
                pending_or_existing += 1
                details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": f"already_{state.lower()}", "lifecycle_state": state, "realized_return": None})
                continue
            if state == "EVALUATED":
                evaluated += 1
            else:
                waiting += 1
            details.append({
                "observation_id": oid, "strategy_id": d["strategy_id"],
                "status": state if state != "EVALUATED" else "EVALUATED",
                "lifecycle_state": state, "realized_return": result_return, "reason": reason,
            })
        except Exception as exc:  # noqa: BLE001 - one bad observation must not abort the batch; failure is retriable
            failed += 1
            attempted_at = _iso_ts(now_utc)
            reason = f"evaluation error: {type(exc).__name__}: {exc}"
            fail_payload = {
                "schema": "quantlab.forward_evaluation_attempt.v1", "observation_id": oid,
                "strategy_id": d["strategy_id"], "strategy_version": d["strategy_version"],
                "target_execution_date": d["target_execution_date"],
                "lifecycle_state": "FAILED", "status": "FAILED", "reason": reason,
                "realized_return": None, "realized_gross_return": None,
            }
            with contextlib.suppress(Exception):
                _record_eval_attempt(
                    store, con, oid=oid, state="FAILED", reason=reason, payload=fail_payload,
                    data_sig=_data_sig(f"failed|{type(exc).__name__}"), realized_return=None, attempted_at=attempted_at,
                )
            details.append({"observation_id": oid, "strategy_id": d["strategy_id"], "status": "FAILED", "lifecycle_state": "FAILED", "realized_return": None, "reason": reason})
    con.close()
    return {
        "n_evaluated": evaluated,
        "n_insufficient": waiting + failed,
        "n_waiting": waiting,
        "n_failed": failed,
        "n_pending_or_existing": pending_or_existing,
        "details": details,
    }


def _derived_status(provenance: str, lifecycle: str) -> str:
    if provenance == "INVALID":
        return "INVALID"
    if provenance == "INCONCLUSIVE" and lifecycle == "PENDING":
        return "INCONCLUSIVE"
    if lifecycle in (
        "EVALUATED", "MISSED", "INSUFFICIENT_DATA", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT",
        "WAITING_FOR_DATA", "PARTIALLY_EVALUATED", "BLOCKED", "FAILED",
    ):
        return lifecycle
    return "TRUE_PROSPECTIVE" if provenance == "TRUE_PROSPECTIVE" else "BACKFILLED"


def forward_status(store: Any) -> dict[str, Any]:
    init_forward(store)
    con = _db(store)
    obs = [dict(r) for r in con.execute("SELECT * FROM observations ORDER BY target_execution_date, strategy_id").fetchall()]
    evals = {r["observation_id"]: dict(r) for r in con.execute("SELECT * FROM evaluations").fetchall()}
    attempts = [dict(r) for r in con.execute("SELECT * FROM evaluation_attempts ORDER BY created_at, rowid").fetchall()]
    try:
        confirmations = {r["observation_id"]: dict(r) for r in con.execute("SELECT * FROM publication_confirmations").fetchall()}
    except Exception:  # noqa: BLE001
        confirmations = {}
    strats = [dict(r) for r in con.execute("SELECT strategy_id, strategy_version, content_hash, registered_at FROM strategies ORDER BY strategy_id").fetchall()]
    con.close()
    eval_by_obs: dict[str, dict[str, Any]] = {}
    for a in attempts:
        eval_by_obs[a["observation_id"]] = a  # last wins (ordered)
    validated_evals: dict[str, float] = {}
    for oid, ev in evals.items():
        if ev.get("status") == "EVALUATED" and ev.get("realized_return") is not None:
            validated_evals[oid] = float(ev["realized_return"])
    for a in attempts:
        if a["lifecycle_state"] == "EVALUATED" and a.get("realized_return") is not None:
            validated_evals[a["observation_id"]] = float(a["realized_return"])
    counts_prov = {k: 0 for k in PROVENANCE_STATES}
    counts_life = {k: 0 for k in LIFECYCLE_STATES}
    by_strategy: dict[str, dict[str, Any]] = {}
    for o in obs:
        counts_prov[o["provenance"]] = counts_prov.get(o["provenance"], 0) + 1
        life = o["lifecycle_status"]
        counts_life[life] = counts_life.get(life, 0) + 1
        s = by_strategy.setdefault(o["strategy_id"], {"n_observations": 0, "truthy_provenance": counts_prov, "realized_returns": []})
        s["n_observations"] += 1
        s["latest_signal_date"] = max(s.get("latest_signal_date") or "", o["signal_date"])
        s["latest_target_date"] = max(s.get("latest_target_date") or "", o["target_execution_date"])
        s["latest_provenance"] = o["provenance"]
        s["latest_lifecycle"] = life
        if o["observation_id"] in validated_evals:
            s["realized_returns"].append(validated_evals[o["observation_id"]])
    for s in by_strategy.values():
        s.pop("truthy_provenance", None)
        rr = s.pop("realized_returns")
        s["n_evaluated"] = len(rr)
        s["mean_realized_return"] = float(np.mean(rr)) if rr else None
        s["cumulative_realized_return"] = float(np.prod([1.0 + x for x in rr]) - 1.0) if rr else None
    latest_bar = _latest_bar_date(store)
    expected_latest = expected_latest_closed_day(store)
    return {
        "schema": "quantlab.forward_status.v1",
        "warehouse_latest_bar": latest_bar.isoformat() if latest_bar else None,
        "expected_latest_closed_trading_day": expected_latest.isoformat() if expected_latest else None,
        "data_fresh": bool(latest_bar and expected_latest and latest_bar >= expected_latest),
        "n_strategies_registered": len(strats),
        "n_observations": len(obs),
        "n_true_prospective": counts_prov.get("TRUE_PROSPECTIVE", 0),
        "n_backfilled": counts_prov.get("BACKFILLED", 0),
        "n_invalid": counts_prov.get("INVALID", 0),
        "n_inconclusive": counts_prov.get("INCONCLUSIVE", 0),
        "n_evaluated": len(validated_evals),
        "n_evaluation_attempts": len(attempts),
        "counts_by_provenance": counts_prov,
        "counts_by_lifecycle": counts_life,
        "latest_evaluations": eval_by_obs,
        "publication_confirmations": confirmations,
        "by_strategy": by_strategy,
        "strategies": strats,
        "true_prospective_note": "TRUE_PROSPECTIVE requires real committed_at strictly before target 09:30 CST open (computed_at <= committed_at, both after data availability) and data_cutoff == signal_date == latest closed bar; v3 requires confirmed persistence before target open; generated_at alone is insufficient",
    }


def forward_report(store: Any, *, out_dir: Path | str | None = None) -> dict[str, Any]:
    st = forward_status(store)
    root = forward_root(store)
    out = Path(out_dir) if out_dir else root / "reports"
    out.mkdir(parents=True, exist_ok=True)
    con = _db(store)
    obs = [dict(r) for r in con.execute("SELECT * FROM observations ORDER BY target_execution_date, strategy_id").fetchall()]
    evals = {r["observation_id"]: dict(r) for r in con.execute("SELECT * FROM evaluations").fetchall()}
    attempts: dict[str, dict[str, Any]] = {}
    for r in con.execute("SELECT * FROM evaluation_attempts ORDER BY created_at, rowid").fetchall():
        attempts[r["observation_id"]] = dict(r)
    con.close()
    rows = []
    for o in obs:
        ev = evals.get(o["observation_id"]) or {}
        att = attempts.get(o["observation_id"]) or {}
        realized = att.get("realized_return") if att.get("lifecycle_state") == "EVALUATED" else None
        eval_status = att.get("lifecycle_state") or ev.get("status")
        if realized is None and ev.get("status") == "EVALUATED":
            realized = ev.get("realized_return")
            eval_status = "EVALUATED"
        rows.append({
            "strategy_id": o["strategy_id"], "observation_id": o["observation_id"],
            "signal_date": o["signal_date"], "target_execution_date": o["target_execution_date"],
            "generated_at": o["generated_at"], "started_at": o.get("started_at"),
            "computed_at": o.get("computed_at"), "committed_at": o.get("committed_at"),
            "payload_created_at": o.get("payload_created_at"),
            "persistence_started_at": o.get("persistence_started_at"),
            "persistence_confirmed_at": o.get("persistence_confirmed_at"),
            "proof_level": o.get("proof_level"),
            "data_cutoff": o["data_cutoff"],
            "provenance": o["provenance"], "lifecycle_status": o["lifecycle_status"],
            "status": _derived_status(o["provenance"], o["lifecycle_status"]),
            "realized_return": realized, "evaluation_status": eval_status,
            "source_data_hash": o["source_data_hash"][:16] if o.get("source_data_hash") else None,
        })
    payload = {"schema": "quantlab.forward_report.v1", "status": st, "observations": rows}
    _write_json(out / "forward_report.json", payload)
    md_lines = [
        "# Forward Observation Report",
        "",
        f"- Warehouse latest bar: {st['warehouse_latest_bar']}",
        f"- Expected latest closed trading day: {st['expected_latest_closed_trading_day']}",
        f"- Data fresh: {st['data_fresh']}",
        f"- Strategies registered: {st['n_strategies_registered']}",
        f"- Observations: {st['n_observations']} (TRUE_PROSPECTIVE={st['n_true_prospective']}, BACKFILLED={st['n_backfilled']}, INVALID={st['n_invalid']})",
        f"- Lifecycle counts: {st['counts_by_lifecycle']}",
        "- TRUE_PROSPECTIVE requires committed_at strictly before target open (09:30 CST); legacy records without started_at/computed_at/committed_at are preserved and never promoted.",
        "",
        "| strategy | signal | target | generated_at | started_at | computed_at | committed_at | provenance | lifecycle | status | realized_return |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        md_lines.append(
            f"| {r['strategy_id']} | {r['signal_date']} | {r['target_execution_date']} | {r['generated_at']} | {r.get('started_at') or ''} | {r.get('computed_at') or ''} | {r.get('committed_at') or ''} | {r['provenance']} | {r['lifecycle_status']} | {r['status']} | {r['realized_return']} |"
        )
    (out / "forward_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    html_rows = "".join(
        f"<tr><td>{r['strategy_id']}</td><td>{r['signal_date']}</td><td>{r['target_execution_date']}</td><td>{r['generated_at']}</td><td>{r.get('started_at') or ''}</td><td>{r.get('computed_at') or ''}</td><td>{r.get('committed_at') or ''}</td><td>{r['provenance']}</td><td>{r['lifecycle_status']}</td><td>{r['status']}</td><td>{r['realized_return']}</td></tr>"
        for r in rows
    )
    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>Forward Observation Report</title>
<style>body{{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:24px}}table{{border-collapse:collapse;font-size:12px}}td,th{{border:1px solid #ccc;padding:4px 6px}}</style></head><body>
<h1>Forward Observation Report</h1>
<p>Warehouse latest bar: {st['warehouse_latest_bar']} | expected latest closed: {st['expected_latest_closed_trading_day']} | data fresh: {st['data_fresh']}</p>
<p>Strategies: {st['n_strategies_registered']} | observations: {st['n_observations']} | TRUE_PROSPECTIVE: {st['n_true_prospective']} | BACKFILLED: {st['n_backfilled']} | INVALID: {st['n_invalid']}</p>
<table><thead><tr><th>strategy</th><th>signal</th><th>target</th><th>generated_at</th><th>started_at</th><th>computed_at</th><th>committed_at</th><th>provenance</th><th>lifecycle</th><th>status</th><th>realized_return</th></tr></thead><tbody>{html_rows}</tbody></table>
<p>Local simulation only; no broker, no real orders. Historical/backfilled records are never true prospective evidence.</p></body></html>"""
    (out / "forward_report.html").write_text(html, encoding="utf-8")
    return {"json": str(out / "forward_report.json"), "markdown": str(out / "forward_report.md"), "html": str(out / "forward_report.html"), "n_observations": len(rows), "status": st}


def _legacy_account_schedules(store: Any) -> dict[str, dict[str, Any]]:
    """Read per-strategy rebalance cadence from paper accounts (read-only; never writes)."""
    out: dict[str, dict[str, Any]] = {}
    db = Path(store.settings.artifacts_dir) / "paper" / "paper.sqlite"
    if not db.exists():
        return out
    try:
        from quantlab.paper.db import read_only_uri

        con = sqlite3.connect(read_only_uri(db), uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute("SELECT strategy_id, rebalance_frequency, rebalance_every_n FROM accounts ORDER BY account_id").fetchall()
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        sid = str(r["strategy_id"])
        if sid in out:
            continue
        freq = str(r["rebalance_frequency"] or "weekly")
        every = int(r["rebalance_every_n"] or (1 if freq == "daily" else 5))
        out[sid] = {"frequency": freq, "every_n": every, "custom_dates": [], "source": "paper_accounts"}
    return out


def audit_forward(store: Any) -> dict[str, Any]:
    """Verify immutability hashes, timestamp rules, duplicates and missed scheduled targets."""
    init_forward(store)
    con = _db(store)
    obs = [dict(r) for r in con.execute("SELECT * FROM observations ORDER BY target_execution_date, strategy_id").fetchall()]
    strats = [dict(r) for r in con.execute("SELECT strategy_id, strategy_version, content_hash, payload_json FROM strategies ORDER BY strategy_id").fetchall()]
    try:
        confirmations = {r["observation_id"]: dict(r) for r in con.execute("SELECT * FROM publication_confirmations").fetchall()}
    except Exception:  # noqa: BLE001
        confirmations = {}
    con.close()
    issues: list[dict[str, Any]] = []
    strategy_issues: list[dict[str, Any]] = []
    # verify frozen strategy registration payloads vs DB content hashes
    strategies_checked = 0
    for srow in strats:
        strategies_checked += 1
        spath = forward_root(store) / "strategies" / f"{srow['strategy_id']}__v{srow['strategy_version']}.json"
        if not spath.exists():
            strategy_issues.append({"strategy_id": srow["strategy_id"], "severity": "FAIL", "issue": "missing frozen strategy payload file"})
            continue
        spayload = json.loads(spath.read_text(encoding="utf-8"))
        recomputed = _canonical_hash({k: v for k, v in spayload.items() if k not in ("registered_at", "strategy_content_hash")})
        if recomputed != srow["content_hash"] or spayload.get("strategy_content_hash") != srow["content_hash"]:
            strategy_issues.append({"strategy_id": srow["strategy_id"], "severity": "FAIL", "issue": "frozen strategy content hash mismatch (payload/DB modified?)"})
        try:
            db_payload = json.loads(srow["payload_json"])
        except Exception:  # noqa: BLE001
            strategy_issues.append({"strategy_id": srow["strategy_id"], "severity": "FAIL", "issue": "unparseable strategy DB payload"})
            continue
        if db_payload.get("strategy_content_hash") != srow["content_hash"]:
            strategy_issues.append({"strategy_id": srow["strategy_id"], "severity": "FAIL", "issue": "strategy DB payload hash mismatch"})
    issues.extend(strategy_issues)
    checked = 0
    for o in obs:
        checked += 1
        p = Path(o["payload_path"])
        if not p.exists():
            issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "missing prediction payload file"})
            continue
        payload = json.loads(p.read_text(encoding="utf-8"))
        h = immutable_prediction_hash(payload)
        if h != o["immutable_prediction_hash"] or h != payload.get("immutable_prediction_hash"):
            issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "immutable_prediction_hash mismatch (payload modified?)"})
        gen = _parse_dt(payload.get("generated_at"))
        avail = _parse_dt(payload.get("data_available_at"))
        open_t = _parse_dt(payload.get("target_execution_time"))
        started = _parse_dt(payload.get("started_at"))
        computed = _parse_dt(payload.get("computed_at"))
        committed = _parse_dt(payload.get("committed_at"))
        legacy = not any(k in payload for k in TIMESTAMP_FIELDS) and payload.get("schema") == FORWARD_SCHEMA_V1
        is_v3 = payload.get("schema") == "quantlab.forward_observation.v3"
        if not (gen and avail and open_t):
            issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "unparseable timestamps"})
            continue
        if is_v3:
            sig = dt.date.fromisoformat(payload["signal_date"])
            cut = dt.date.fromisoformat(payload["data_cutoff"])
            tgt = dt.date.fromisoformat(payload["target_execution_date"])
            src_avail = _parse_dt(payload.get("source_data_available_at")) or avail
            p_created = _parse_dt(payload.get("payload_created_at"))
            p_started = _parse_dt(payload.get("persistence_started_at"))
            conf_row = confirmations.get(o["observation_id"])
            conf_payload = None
            cpath = None
            if conf_row is not None:
                cpath = Path(conf_row["confirmation_path"]) if conf_row.get("confirmation_path") else None
                if cpath is not None and cpath.exists():
                    try:
                        conf_payload = json.loads(cpath.read_text(encoding="utf-8"))
                    except Exception:  # noqa: BLE001
                        issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "unparseable publication confirmation file"})
                elif conf_row.get("confirmed"):
                    issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "missing publication confirmation file"})
                if conf_payload is not None:
                    if conf_payload.get("payload_hash") != o["immutable_prediction_hash"]:
                        issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "publication confirmation payload_hash mismatch"})
                    if conf_payload.get("provenance") != o["provenance"]:
                        issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "publication confirmation provenance differs from observation"})
            if cut > sig:
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "data_cutoff after signal_date (future data)"})
            if tgt <= sig:
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "target_date <= signal_date"})
            confirmed_flag = bool(conf_row and conf_row.get("confirmed"))
            conf_time = _parse_dt(conf_row["persistence_confirmed_at"]) if conf_row and conf_row.get("persistence_confirmed_at") else _parse_dt(o.get("persistence_confirmed_at"))
            if not (started and computed and p_created and p_started):
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "missing v3 phase timestamps"})
            else:
                if started > computed:
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "computed_at before started_at"})
                if computed > p_created:
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "payload_created_at before computed_at"})
                if p_created > p_started:
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "persistence_started_at before payload_created_at"})
                if computed < src_avail:
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "computed_at before source_data_available_at"})
            if not confirmed_flag:
                if o["provenance"] != "INCONCLUSIVE":
                    issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "v3 record without publication confirmation must be INCONCLUSIVE"})
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "v3 persistence unconfirmed (INCONCLUSIVE); confirmation must never be backfilled"})
            else:
                if conf_time is None or p_started is None or conf_time < p_started:
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "persistence_confirmed_at before persistence_started_at or missing"})
                if conf_time is not None and computed is not None and conf_time < computed:
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "persistence_confirmed_at before computed_at"})
                if conf_time is not None and conf_time < src_avail:
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "persistence_confirmed_at before source_data_available_at"})
                if o["provenance"] == "TRUE_PROSPECTIVE":
                    ok_true = (
                        conf_time is not None and p_started is not None and p_created is not None and computed is not None and started is not None
                        and src_avail <= computed <= conf_time < open_t
                        and started <= computed <= p_created <= p_started <= conf_time
                        and cut == sig and tgt > sig
                    )
                    if not ok_true:
                        issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "v3 TRUE_PROSPECTIVE violates persistence_confirmed_at/target/cutoff rules"})
                elif o["provenance"] == "BACKFILLED" and conf_time is not None and conf_time < open_t:
                    issues.append({"observation_id": o["observation_id"], "severity": "WARNING", "issue": "v3 confirmed before target open but labelled BACKFILLED"})
            if payload.get("provenance") not in ("UNCONFIRMED", None):
                issues.append({"observation_id": o["observation_id"], "severity": "WARNING", "issue": f"v3 immutable payload provenance should be UNCONFIRMED, got {payload.get('provenance')}"})
            w = payload.get("target_weights") or {}
            if w:
                tot = sum(float(v) for v in w.values())
                if not (0.99 <= tot <= 1.0001) or any(float(v) < 0 for v in w.values()):
                    issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": f"invalid target weights sum={tot}"})
            continue
        if legacy:
            # preserved pre-v2 records: timestamps not rewritten; classification is historical.
            started = computed = committed = gen
            if payload.get("provenance") == "TRUE_PROSPECTIVE":
                issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "legacy record lacks committed_at; cannot be TRUE_PROSPECTIVE under strict rule"})
        elif not (started and computed and committed):
            issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "missing started_at/computed_at/committed_at timestamps"})
            continue
        sig = dt.date.fromisoformat(payload["signal_date"])
        cut = dt.date.fromisoformat(payload["data_cutoff"])
        tgt = dt.date.fromisoformat(payload["target_execution_date"])
        if cut > sig:
            issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "data_cutoff after signal_date (future data)"})
        if tgt <= sig:
            issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "target_date <= signal_date"})
        if not legacy:
            if started > computed:
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "computed_at before started_at"})
            if computed > committed:
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "committed_at before computed_at"})
            if started < avail:
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "started_at before data_available_at"})
            if computed < avail:
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "computed_at before data_available_at"})
            if committed < avail:
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": "committed_at before data_available_at"})
            if o.get("committed_at") and o["committed_at"] != payload.get("committed_at"):
                issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "DB committed_at differs from immutable payload"})
        # strictly committed before target open; equal boundary is not prospective
        is_true = (
            committed < open_t
            and computed <= committed
            and started <= computed
            and committed >= avail
            and computed >= avail
            and cut == sig
            and sig <= cut
            and tgt > sig
            and not (legacy and payload.get("provenance") == "TRUE_PROSPECTIVE")
        )
        if payload.get("provenance") == "TRUE_PROSPECTIVE" and not is_true:
            issues.append({"observation_id": o["observation_id"], "severity": "FAIL", "issue": "TRUE_PROSPECTIVE label violates committed_at/cutoff/ordering rules"})
        if payload.get("provenance") != "TRUE_PROSPECTIVE" and is_true:
            issues.append({"observation_id": o["observation_id"], "severity": "WARNING", "issue": "timestamp rules indicate true prospective but label is not TRUE_PROSPECTIVE"})
        w = payload.get("target_weights") or {}
        if w:
            tot = sum(float(v) for v in w.values())
            if not (0.99 <= tot <= 1.0001) or any(float(v) < 0 for v in w.values()):
                issues.append({"observation_id": o["observation_id"], "severity": "INVALID", "issue": f"invalid target weights sum={tot}"})
    # duplicate key check
    dup = sqlite3.connect(str(forward_root(store) / "forward.sqlite"))
    dup_rows = dup.execute(
        "SELECT strategy_id, strategy_version, target_execution_date, COUNT(*) c FROM observations GROUP BY 1,2,3 HAVING c>1"
    ).fetchall()
    dup.close()
    for r in dup_rows:
        issues.append({"severity": "FAIL", "issue": f"duplicate observation key {tuple(r[:3])}"})
    # Missed scheduled targets: judged per track by the *actual expected schedule*.
    # The legacy continuous-paper-account forward ledger follows the paper accounts'
    # frozen rebalance cadence (weekly every 5 trading days by default) — it is NOT a
    # daily observation ledger (Track B daily.sqlite V3 owns the daily cadence).  Only
    # genuinely expected target dates with no record are reported MISSED; nothing is
    # deleted, suppressed or zeroed, and V3 records are never treated as legacy ones.
    from quantlab.paper.signals import expected_target_dates

    missed = []
    expected_recent_count = 0
    schedule_evidence: dict[str, Any] = {}
    if obs:
        calendar = _calendar(store)
        earliest = min(dt.date.fromisoformat(str(o["signal_date"])[:10]) for o in obs)
        latest_bar = _latest_bar_date(store)
        if latest_bar:
            days = [d for d in calendar if earliest < d <= latest_bar][-30:]
            recent_window = set(days)
            by_key = {(o["strategy_id"], o["strategy_version"], str(o["target_execution_date"])[:10]) for o in obs}
            account_schedules = _legacy_account_schedules(store)
            for s in STRATEGIES:
                sid = s["strategy_id"]
                ver = s["strategy_version"]
                sched = account_schedules.get(sid) or {"frequency": "weekly", "every_n": 5, "custom_dates": []}
                sid_signals = [dt.date.fromisoformat(str(o["signal_date"])[:10]) for o in obs if o["strategy_id"] == sid and o.get("signal_date")]
                anchor = min(sid_signals) if sid_signals else earliest
                targets = [
                    t for t in expected_target_dates(
                        calendar, anchor, latest_bar,
                        frequency=str(sched.get("frequency") or "weekly"),
                        every_n=int(sched.get("every_n") or 5),
                        custom_dates=sched.get("custom_dates") or None,
                    )
                    if t in recent_window
                ]
                expected_recent_count += len(targets)
                schedule_evidence[sid] = {"frequency": sched.get("frequency") or "weekly", "every_n": int(sched.get("every_n") or 5), "anchor_signal_date": anchor.isoformat(), "expected_recent_targets": [t.isoformat() for t in targets]}
                for tgt in targets:
                    if (sid, ver, tgt.isoformat()) not in by_key:
                        missed.append({"strategy_id": sid, "strategy_version": ver, "target_execution_date": tgt.isoformat(), "status": "MISSED", "expected_schedule": f"{sched.get('frequency') or 'weekly'}:{int(sched.get('every_n') or 5)}", "track": "CONTINUOUS_PAPER_ACCOUNT_FORWARD"})
    # evaluation append-only files check + attempt lifecycle validation
    eval_dir = forward_root(store) / "evaluations"
    eval_files = sorted(eval_dir.glob("*.json")) if eval_dir.exists() else []
    con_a = _db(store)
    attempts = [dict(r) for r in con_a.execute("SELECT * FROM evaluation_attempts ORDER BY created_at, rowid").fetchall()]
    con_a.close()
    attempts_by_obs: dict[str, list[dict[str, Any]]] = {}
    for a in attempts:
        attempts_by_obs.setdefault(a["observation_id"], []).append(a)
        ap = Path(a["payload_path"])
        if not ap.exists():
            issues.append({"observation_id": a["observation_id"], "severity": "FAIL", "issue": f"missing evaluation attempt payload {a['attempt_id']}"})
        else:
            try:
                apay = json.loads(ap.read_text(encoding="utf-8"))
                if apay.get("lifecycle_state") != a["lifecycle_state"]:
                    issues.append({"observation_id": a["observation_id"], "severity": "FAIL", "issue": "evaluation attempt payload state differs from DB"})
            except Exception:  # noqa: BLE001
                issues.append({"observation_id": a["observation_id"], "severity": "FAIL", "issue": f"unparseable evaluation attempt payload {a['attempt_id']}"})
        if a["lifecycle_state"] == "EVALUATED" and a.get("realized_return") is None:
            issues.append({"observation_id": a["observation_id"], "severity": "INVALID", "issue": "EVALUATED attempt without realized_return"})
    for oid, alist in attempts_by_obs.items():
        n_eval = sum(1 for a in alist if a["lifecycle_state"] == "EVALUATED")
        if n_eval > 1:
            issues.append({"observation_id": oid, "severity": "FAIL", "issue": f"duplicate EVALUATED attempts ({n_eval}); idempotency violated"})
    con_l = _db(store)
    legacy_eval_status = {r["observation_id"]: r["status"] for r in con_l.execute("SELECT observation_id, status FROM evaluations").fetchall()}
    con_l.close()
    for o in obs:
        oid = o["observation_id"]
        if o["lifecycle_status"] == "EVALUATED":
            has_new = any(a["lifecycle_state"] == "EVALUATED" for a in attempts_by_obs.get(oid, []))
            if not has_new and legacy_eval_status.get(oid) != "EVALUATED":
                issues.append({"observation_id": oid, "severity": "INVALID", "issue": "lifecycle EVALUATED without validated evaluation attempt"})
    # orphan prediction files not referenced in DB
    pred_dir = forward_root(store) / "predictions"
    referenced = {str(Path(o["payload_path"]).resolve()) for o in obs}
    if pred_dir.exists():
        for pf in sorted(pred_dir.rglob("*.json")):
            if str(pf.resolve()) not in referenced:
                issues.append({"severity": "INVALID", "issue": f"orphan prediction payload file not referenced in DB: {pf.name}"})
    return {
        "schema": "quantlab.forward_audit.v1",
        "n_strategies_checked": strategies_checked,
        "strategies_intact": not strategy_issues,
        "n_observations_checked": checked,
        "n_issues": len(issues),
        "issues": issues,
        "n_missed_recent": len(missed),
        "missed_recent": missed,
        "n_expected_recent_targets": expected_recent_count,
        "missed_schedule_evidence": schedule_evidence,
        "missed_schedule_note": (
            "legacy forward ledger is judged by the paper accounts' frozen rebalance cadence (weekly/every_n); "
            "the daily observation cadence belongs to the separate V3 daily.sqlite track and is never merged here"
        ),
        "n_evaluation_files": len(eval_files),
        "audit_ok": not any(i["severity"] in ("FAIL", "INVALID") for i in issues),
        "note": "audit verifies immutable hashes, real timestamp/cutoff ordering, weights, duplicate keys and missed recent targets; it never alters records",
    }
