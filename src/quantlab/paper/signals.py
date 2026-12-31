"""Paper signal engine: compute frozen weekly rebalance targets from the warehouse.

Reuses the exact frozen strategy definitions/expressions from the forward
observation module, but writes to the paper store only (never to
``forward.sqlite``).  Historical replay signals are labelled HISTORICAL_REPLAY
and can never be treated as true prospective forward records.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.forward.observation import (
    STRATEGIES,
    STRATEGY_BY_ID,
    UNIVERSE_DEFINITION,
    _calendar,
    _factor_matrix,
    _iso_ts,
    _next_trading_day,
    _select_symbols,
    _target_open_dt,
)
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.protocol import save_paper_prediction
from quantlab.paper.util import atomic_write_text, cst_dt, iso_ts, sha256_json

TRADABLE_STRATEGY_IDS = [
    "low_amount_top30", "min_float_market_cap_top30", "low_volatility_top30",
    "ivol_proxy_top30", "max_lottery_low_top30", "reversal20_negative_control",
    "random_top30_seed20260101",
]
ALL_STRATEGY_IDS = [s["strategy_id"] for s in STRATEGIES]


def protocol_rebalance_config(protocol: dict[str, Any] | None) -> dict[str, Any]:
    """Return the frozen protocol rebalance frequency configuration.

    Older frozen protocols predate top-level frequency fields; in that case the
    per-account frozen spec is used if all accounts agree (production legacy
    protocol accounts are weekly/5), otherwise the documented weekly default.
    """
    p = protocol or {}
    freq = p.get("rebalance_frequency")
    every = p.get("rebalance_every_n")
    source = "protocol_top_level"
    if freq is None or every is None:
        acc_specs = p.get("accounts") or []
        freqs = {str(a.get("rebalance_frequency")) for a in acc_specs if a.get("rebalance_frequency")}
        evs = {int(a.get("rebalance_every_n")) for a in acc_specs if a.get("rebalance_every_n") is not None}
        if len(freqs) == 1 and len(evs) == 1:
            freq = freq or next(iter(freqs))
            every = every if every is not None else next(iter(evs))
            source = "account_specs_fallback"
        else:
            freq = freq or "weekly"
            every = every or 5
            source = "default_fallback"
    return {
        "frequency": str(freq),
        "every_n": int(every),
        "custom_dates": [str(d) for d in (p.get("custom_rebalance_dates") or [])],
        "source": source,
    }


def is_rebalance_signal_date(
    signal_date: dt.date,
    first_signal_date: dt.date | None,
    calendar: list[dt.date],
    *,
    frequency: str = "weekly",
    every_n: int | None = None,
    custom_dates: list[str] | None = None,
) -> bool:
    """Frozen protocol frequency schedule: daily/weekly/biweekly/monthly/every_n_trading_days/custom_calendar."""
    cal = list(calendar)
    if signal_date not in cal:
        return False
    f = str(frequency or "weekly").strip().lower()
    if f in ("custom", "custom_calendar", "custom_dates", "custom_calendar_dates"):
        return signal_date.isoformat() in {str(d)[:10] for d in (custom_dates or [])}
    if first_signal_date is None:
        return False
    if first_signal_date not in cal:
        return False
    diff = cal.index(signal_date) - cal.index(first_signal_date)
    if diff < 0:
        return False
    if f == "daily":
        return True
    if f == "monthly":
        idx = cal.index(signal_date)
        if idx + 1 >= len(cal):
            return True
        return cal[idx + 1].month != signal_date.month
    if f == "biweekly":
        step = int(every_n or 10)
        return diff % max(1, step) == 0
    if f == "every_n_trading_days":
        step = int(every_n or 5)
        return diff % max(1, step) == 0
    # weekly default
    step = int(every_n or 5)
    return diff % max(1, step) == 0


def expected_signal_dates(
    calendar: list[dt.date],
    first_signal_date: dt.date | None,
    through: dt.date,
    *,
    frequency: str = "weekly",
    every_n: int | None = None,
    custom_dates: list[str] | None = None,
) -> list[dt.date]:
    """Expected *signal* dates on the frozen protocol cadence up to ``through`` (inclusive)."""
    if first_signal_date is None or not calendar:
        return []
    cal = sorted(calendar)
    return [
        d for d in cal
        if first_signal_date <= d <= through
        and is_rebalance_signal_date(d, first_signal_date, cal, frequency=frequency, every_n=every_n, custom_dates=custom_dates)
    ]


def expected_target_dates(
    calendar: list[dt.date],
    first_signal_date: dt.date | None,
    through: dt.date,
    *,
    frequency: str = "weekly",
    every_n: int | None = None,
    custom_dates: list[str] | None = None,
) -> list[dt.date]:
    """Expected *target execution* dates (next trading day after each expected signal) <= ``through``."""
    cal = sorted(calendar)
    idx = {d: i for i, d in enumerate(cal)}
    out: list[dt.date] = []
    for s in expected_signal_dates(cal, first_signal_date, through, frequency=frequency, every_n=every_n, custom_dates=custom_dates):
        i = idx.get(s)
        if i is not None and i + 1 < len(cal) and cal[i + 1] <= through:
            out.append(cal[i + 1])
    return out


def attach_track_a_cross_section(
    paper_store: PaperStore,
    payload: dict[str, Any],
    *,
    strategy_id: str,
    signal_date: dt.date,
    symbols: list[str],
    values: np.ndarray,
    eligible: np.ndarray,
) -> dict[str, Any]:
    """Freeze the full eligible cross-section (scores + universe) needed for full-market Rank IC.

    The file is content-addressed by its canonical sha256 and referenced from the
    prediction payload; it contains no volatile timestamps so regeneration is
    deterministic.
    """
    scores: dict[str, float] = {}
    for i in range(len(symbols)):
        try:
            v = float(values[i])
        except Exception:  # noqa: BLE001
            continue
        if np.isfinite(v):
            scores[str(symbols[i])] = round(v, 10)
    eligible_syms = sorted(str(symbols[i]) for i in np.flatnonzero(eligible))
    doc = {
        "schema": "quantlab.track_a_cross_section.v1",
        "strategy_id": strategy_id,
        "signal_date": signal_date.isoformat(),
        "universe_definition": UNIVERSE_DEFINITION,
        "eligible_symbols": eligible_syms,
        "scores": scores,
        "n_eligible": len(eligible_syms),
        "n_scores": len(scores),
    }
    text = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    rel = f"track_a/cross_sections/{signal_date.isoformat()}_{strategy_id}_{digest[:12]}.json"
    path = paper_store.path.parent / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        atomic_write_text(path, text + "\n")
    payload["full_cross_section_file"] = rel
    payload["full_cross_section_sha256"] = digest
    payload["full_cross_section_n"] = len(scores)
    payload["eligible_symbols_count"] = len(eligible_syms)
    payload["rank_ic_scope"] = "FULL_ELIGIBLE_UNIVERSE"
    return payload


def _publish_confirmation(store: Any, paper_store: PaperStore, res: dict[str, Any], payload: dict[str, Any], *, started: dt.datetime, computed: dt.datetime, persistence_started: dt.datetime) -> dict[str, Any] | None:
    if res.get("status") != "written" or payload.get("mode") != "FORWARD_PAPER":
        return None
    try:
        from quantlab.operations.publisher import publish_paper_prediction_confirmation

        return publish_paper_prediction_confirmation(
            store, paper_store, prediction_id=res["prediction_id"], payload=payload,
            target_execution_time=payload.get("target_execution_time"),
            source_data_available_at=payload.get("source_data_available_at"),
            started_at=started, computed_at=computed,
            payload_created_at=computed, persistence_started_at=persistence_started,
            protocol_version="v3",
            has_weights=bool(payload.get("target_weights")) or STRATEGY_BY_ID[str(payload.get("strategy_id"))].get("kind") == "index",
        )
    except Exception as exc:  # noqa: BLE001
        return {"status": "publication_confirmation_error", "error": f"{type(exc).__name__}: {exc}"}


def _resolve_strategy(store: Any, sid: str, version: str) -> dict[str, Any]:
    import json as _json
    import sqlite3 as _sqlite3

    fdb = Path(store.settings.artifacts_dir) / "forward" / "forward.sqlite"
    if fdb.exists():
        try:
            con = _sqlite3.connect(f"file:{fdb}?mode=ro", uri=True)
            try:
                row = con.execute(
                    "SELECT payload_json FROM strategies WHERE strategy_id=? AND strategy_version=?", (sid, version)
                ).fetchone()
            finally:
                con.close()
            if row is not None:
                return _json.loads(row[0])
        except Exception:  # noqa: BLE001
            pass
    s = dict(STRATEGY_BY_ID[sid])
    s.setdefault("strategy_content_hash", None)
    if not s.get("strategy_content_hash"):
        s["strategy_content_hash"] = "unregistered_" + sha256_json({k: s.get(k) for k in ("strategy_id", "strategy_version", "factor_expression", "builtin_factor", "direction", "top_n", "random_seed")})[:16]
    return s


def compute_signals_for_date(
    store: Any,
    data: MarketData,
    paper_store: PaperStore,
    *,
    signal_date: dt.date,
    mode: str,
    strategy_ids: list[str] | None = None,
    protocol: dict[str, Any] | None = None,
    skip_existing: bool = True,
) -> dict[str, Any]:
    from quantlab.engine.executor import OVERLAY_REL
    from quantlab.experiments.fingerprint import compute_implementation_fingerprint
    from quantlab.experiments.low_liquidity_research import load_research_panel

    ids = strategy_ids or ALL_STRATEGY_IDS
    calendar = _calendar(store)
    target_date = _next_trading_day(calendar, signal_date)
    target_execution_time = _iso_ts(_target_open_dt(target_date))
    data_version = store.compute_data_version(record=False)
    fp = compute_implementation_fingerprint()
    overlay = None
    op = Path(store.settings.artifacts_dir) / OVERLAY_REL
    if op.exists():
        overlay = pl.read_parquet(op)
    panel = load_research_panel(
        store, start_date=signal_date, end_date=signal_date, warmup_calendar_days=400,
        label_buffer_days=20, float_shares_overlay=overlay,
    )
    row = panel.date_row(signal_date)
    if row is None:
        return {"status": "INSUFFICIENT_DATA", "reason": f"signal date {signal_date} not in panel/calendar", "written": 0}
    eligible = panel.eligibility(st_source="legacy", min_listing_days=250, exclude_st=True, require_tradable=True)[row]
    symbols = list(panel.symbols)
    records = []
    written = 0
    skipped_existing = 0
    for sid in ids:
        if sid not in STRATEGY_BY_ID:
            raise KeyError(f"unknown strategy {sid}")
        sdef = STRATEGY_BY_ID[sid]
        version = sdef["strategy_version"]
        if skip_existing:
            existing = paper_store.fetchone(
                "SELECT prediction_id, source FROM paper_predictions WHERE strategy_id=? AND strategy_version=? AND target_execution_date=?",
                (sid, version, target_date.isoformat()),
            )
            if existing is not None:
                if mode == "FORWARD_PAPER":
                    try:
                        from quantlab.operations.publisher import (
                            recover_orphan_confirmation_for_prediction,
                        )

                        recover_orphan_confirmation_for_prediction(store, paper_store, existing["prediction_id"])
                    except Exception:  # noqa: BLE001
                        pass
                skipped_existing += 1
                records.append({"strategy_id": sid, "status": "already_exists", "prediction_id": existing["prediction_id"], "source": existing["source"]})
                continue
        strat = _resolve_strategy(store, sid, version)
        values = _factor_matrix(panel, strat)[row]
        target_symbols, target_weights, target_scores = _select_symbols(strat, values, eligible, symbols, signal_date)
        expected_cost_rate = 0.0 if strat["kind"] in ("index", "theoretical_ew") else round(0.0003 + 0.0005 + 0.00025 + 0.00001, 6)
        payload = {
            "schema": "quantlab.paper_prediction.v1",
            "mode": mode,
            "strategy_id": sid,
            "strategy_version": version,
            "strategy_content_hash": strat["strategy_content_hash"],
            "signal_date": signal_date.isoformat(),
            "data_cutoff": signal_date.isoformat(),
            "source_data_available_at": _iso_ts(cst_dt(signal_date, dt.time(15, 0))),
            "target_execution_date": target_date.isoformat(),
            "target_execution_time": target_execution_time,
            "target_symbols": target_symbols,
            "target_weights": target_weights,
            "target_scores": target_scores,
            "n_eligible": int(eligible.sum()),
            "eligible_symbols_sha256": hashlib.sha256(",".join(sorted(symbols[i] for i in np.flatnonzero(eligible))).encode()).hexdigest(),
            "expected_cost": {"one_way_rate": expected_cost_rate, "estimated_cost_ratio": expected_cost_rate * 2 if expected_cost_rate else 0.0, "note": "approximate; index/theoretical EW gross"},
            "execution_rules": {
                "price": "next_open", "entry_time": target_execution_time, "lot_size": 100,
                "board_lot_rules": True, "t_plus_one": True, "long_only": True,
                "leverage": "none", "slippage_bps": 5.0,
            },
            "source_data_hash": data_version,
            "source_code_hash": fp.fingerprint,
            "git_commit": fp.git_commit,
            "universe_definition": UNIVERSE_DEFINITION,
            "observation_only": True,
            "no_broker_no_orders": True,
            "realized_execution": None,
            "realized_return": None,
        }
        attach_track_a_cross_section(paper_store, payload, strategy_id=sid, signal_date=signal_date, symbols=symbols, values=values, eligible=eligible)
        started = dt.datetime.now(dt.UTC)
        computed = dt.datetime.now(dt.UTC)
        persistence_started = dt.datetime.now(dt.UTC)
        res = save_paper_prediction(
            paper_store,
            strategy_id=sid, strategy_version=version, signal_date=signal_date.isoformat(),
            target_execution_date=target_date.isoformat(), target_execution_time=target_execution_time,
            payload=payload, data_version=data_version, mode=mode, source="paper_signal_engine",
            frozen_at=iso_ts(),
        )
        publication = _publish_confirmation(store, paper_store, res, payload, started=started, computed=computed, persistence_started=persistence_started)
        if res["status"] == "written":
            written += 1
        records.append({"strategy_id": sid, "status": res["status"], "prediction_id": res["prediction_id"], "n_symbols": len(target_symbols), "content_hash": res.get("content_hash"), "publication": ({"status": publication.get("classification"), "proof_grade": publication.get("proof_grade")} if publication else None)})
    return {
        "status": "OK",
        "signal_date": signal_date.isoformat(),
        "target_execution_date": target_date.isoformat(),
        "mode": mode,
        "written": written,
        "skipped_existing": skipped_existing,
        "data_version": data_version,
        "records": records,
    }


def is_signal_schedule_date(signal_date: dt.date, first_signal_date: dt.date | None, every_n: int, calendar: list[dt.date]) -> bool:
    if first_signal_date is None or every_n <= 0:
        return False
    cal = [d for d in calendar]
    if signal_date not in cal or first_signal_date not in cal:
        return False
    diff = cal.index(signal_date) - cal.index(first_signal_date)
    return diff >= 0 and diff % every_n == 0


def first_signal_date_for_protocol(protocol: dict[str, Any], calendar: list[dt.date]) -> dt.date | None:
    eff = dt.date.fromisoformat(protocol["effective_from"])
    prior = [d for d in calendar if d < eff]
    return prior[-1] if prior else None


def compute_signals_many(
    store: Any,
    data: MarketData,
    paper_store: PaperStore,
    *,
    signal_dates: list[dt.date],
    mode: str,
    strategy_ids: list[str] | None = None,
    skip_existing: bool = True,
) -> dict[str, Any]:
    """Precompute signals for multiple signal dates with one panel load (PIT per row)."""
    from quantlab.engine.executor import OVERLAY_REL
    from quantlab.experiments.fingerprint import compute_implementation_fingerprint
    from quantlab.experiments.low_liquidity_research import load_research_panel

    if not signal_dates:
        return {"status": "OK", "n_written": 0, "records": []}
    dates = sorted(set(signal_dates))
    ids = strategy_ids or ALL_STRATEGY_IDS
    calendar = _calendar(store)
    data_version = store.compute_data_version(record=False)
    fp = compute_implementation_fingerprint()
    overlay = None
    op = Path(store.settings.artifacts_dir) / OVERLAY_REL
    if op.exists():
        overlay = pl.read_parquet(op)
    panel = load_research_panel(
        store, start_date=dates[0], end_date=dates[-1], warmup_calendar_days=400,
        label_buffer_days=20, float_shares_overlay=overlay,
    )
    symbols = list(panel.symbols)
    rows_by_date = {d: panel.date_row(d) for d in dates}
    elig_by_date = {
        d: panel.eligibility(st_source="legacy", min_listing_days=250, exclude_st=True, require_tradable=True)[r]
        for d, r in rows_by_date.items() if r is not None
    }
    written = 0
    skipped = 0
    records = []
    for sid in ids:
        if sid not in STRATEGY_BY_ID:
            raise KeyError(f"unknown strategy {sid}")
        sdef = STRATEGY_BY_ID[sid]
        version = sdef["strategy_version"]
        strat = _resolve_strategy(store, sid, version)
        matrix = _factor_matrix(panel, strat)
        expected_cost_rate = 0.0 if strat["kind"] in ("index", "theoretical_ew") else round(0.0003 + 0.0005 + 0.00025 + 0.00001, 6)
        for d in dates:
            r = rows_by_date.get(d)
            if r is None:
                continue
            target_date = _next_trading_day(calendar, d)
            if skip_existing:
                ex = paper_store.fetchone(
                    "SELECT prediction_id, source FROM paper_predictions WHERE strategy_id=? AND strategy_version=? AND target_execution_date=?",
                    (sid, version, target_date.isoformat()),
                )
                if ex is not None:
                    if mode == "FORWARD_PAPER":
                        try:
                            from quantlab.operations.publisher import (
                                recover_orphan_confirmation_for_prediction,
                            )

                            recover_orphan_confirmation_for_prediction(store, paper_store, ex["prediction_id"])
                        except Exception:  # noqa: BLE001
                            pass
                    skipped += 1
                    records.append({"strategy_id": sid, "signal_date": d.isoformat(), "status": "already_exists", "prediction_id": ex["prediction_id"]})
                    continue
            eligible = elig_by_date[d]
            values = matrix[r]
            target_symbols, target_weights, target_scores = _select_symbols(strat, values, eligible, symbols, d)
            payload = {
                "schema": "quantlab.paper_prediction.v1",
                "mode": mode,
                "strategy_id": sid,
                "strategy_version": version,
                "strategy_content_hash": strat["strategy_content_hash"],
                "signal_date": d.isoformat(),
                "data_cutoff": d.isoformat(),
                "source_data_available_at": _iso_ts(cst_dt(d, dt.time(15, 0))),
                "target_execution_date": target_date.isoformat(),
                "target_execution_time": _iso_ts(_target_open_dt(target_date)),
                "target_symbols": target_symbols,
                "target_weights": target_weights,
                "target_scores": target_scores,
                "n_eligible": int(eligible.sum()),
                "eligible_symbols_sha256": hashlib.sha256(",".join(sorted(symbols[i] for i in np.flatnonzero(eligible))).encode()).hexdigest(),
                "expected_cost": {"one_way_rate": expected_cost_rate, "estimated_cost_ratio": expected_cost_rate * 2 if expected_cost_rate else 0.0, "note": "approximate; index/theoretical EW gross"},
                "execution_rules": {
                    "price": "next_open", "entry_time": _iso_ts(_target_open_dt(target_date)), "lot_size": 100,
                    "board_lot_rules": True, "t_plus_one": True, "long_only": True,
                    "leverage": "none", "slippage_bps": 5.0,
                },
                "source_data_hash": data_version,
                "source_code_hash": fp.fingerprint,
                "git_commit": fp.git_commit,
                "universe_definition": UNIVERSE_DEFINITION,
                "observation_only": True,
                "no_broker_no_orders": True,
                "realized_execution": None,
                "realized_return": None,
            }
            attach_track_a_cross_section(paper_store, payload, strategy_id=sid, signal_date=d, symbols=symbols, values=values, eligible=eligible)
            started = dt.datetime.now(dt.UTC)
            computed = dt.datetime.now(dt.UTC)
            persistence_started = dt.datetime.now(dt.UTC)
            res = save_paper_prediction(
                paper_store, strategy_id=sid, strategy_version=version, signal_date=d.isoformat(),
                target_execution_date=target_date.isoformat(), target_execution_time=_iso_ts(_target_open_dt(target_date)),
                payload=payload, data_version=data_version, mode=mode, source="paper_signal_engine", frozen_at=iso_ts(),
            )
            publication = _publish_confirmation(store, paper_store, res, payload, started=started, computed=computed, persistence_started=persistence_started)
            if res["status"] == "written":
                written += 1
            records.append({"strategy_id": sid, "signal_date": d.isoformat(), "status": res["status"], "prediction_id": res["prediction_id"], "publication": ({"status": publication.get("classification"), "proof_grade": publication.get("proof_grade")} if publication else None)})
    return {"status": "OK", "n_written": written, "n_skipped_existing": skipped, "signal_dates": [d.isoformat() for d in dates], "data_version": data_version, "records": records}
