"""Dual-track evaluation, Track A: forward signal observation (no portfolio compounding).

Track A records for each frozen prediction: next-open to next-next-open equal-weight
signal return, forward 1/5/10/20 trading-day price returns from the signal close,
Spearman Rank IC against forward 5d returns, direction consistency, quantile
returns, valid sample count and missing-price ratio.  Missing prices are counted
and disclosed (never silently dropped); small cross-sections are flagged.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any

import numpy as np

from quantlab.forward.observation import STRATEGIES, STRATEGY_BY_ID
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.util import fnum, iso_ts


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


def spearman_ic(scores: dict[str, float], returns: dict[str, float]) -> tuple[float | None, int]:
    common = [s for s in scores if s in returns and scores[s] is not None and math.isfinite(float(scores[s])) and returns[s] is not None and math.isfinite(float(returns[s]))]
    if len(common) < 5:
        return None, len(common)
    x = _rank([float(scores[s]) for s in common])
    y = _rank([float(returns[s]) for s in common])
    if x.std() == 0 or y.std() == 0:
        return None, len(common)
    return float(np.corrcoef(x, y)[0, 1]), len(common)


def _day_prices(data: MarketData, day: dt.date, symbols: list[str] | None = None) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """Return ({symbol: {open, close}}, {index_symbol: {open, close}}) for ``day``."""
    stock = data.stock_day(day, symbols)
    idx = data.index_day(day)
    s_out = {s: {"open": fnum(r.get("open")), "close": fnum(r.get("close"))} for s, r in stock.items()}
    i_out = {s: {"open": fnum(r.get("open")), "close": fnum(r.get("close"))} for s, r in idx.items()}
    return s_out, i_out


def evaluate_prediction_track_a(
    data: MarketData,
    pred: dict[str, Any],
    *,
    calendar: list[dt.date],
    as_of_date: dt.date,
) -> dict[str, Any]:
    payload = pred.get("payload") or json.loads(pred.get("payload_json") or "{}")
    sid = pred["strategy_id"]
    sdef = STRATEGY_BY_ID.get(sid, {})
    is_index = sdef.get("kind") == "index"
    signal_date = dt.date.fromisoformat(pred["signal_date"][:10])
    target_date = dt.date.fromisoformat(pred["target_execution_date"][:10])
    if target_date > as_of_date:
        return {
            "schema": "quantlab.paper_track_a_eval.v1", "prediction_id": pred.get("prediction_id"),
            "strategy_id": sid, "strategy_version": pred.get("strategy_version"),
            "signal_date": signal_date.isoformat(), "target_execution_date": target_date.isoformat(),
            "as_of_date": as_of_date.isoformat(), "evaluated_at": iso_ts(), "mode": pred.get("mode"),
            "source": pred.get("source"), "track": "A_SIGNAL_OBSERVATION",
            "status": "PENDING", "reason": "target execution date is after as_of_date; no market data read",
            "next_open_return": None, "forward_returns": {}, "rank_ic_5d": None, "rank_ic_5d_n": 0,
            "direction": {"expected_ic_sign": None, "ic_sign_matches_expected": None},
            "quantile_returns_5d": None, "missing_price_ratio": None, "valid_sample_count": 0,
        }
    future_days = [d for d in calendar if d > signal_date]
    horizon_days = {h: (future_days[h - 1] if len(future_days) >= h else None) for h in (1, 5, 10, 20)}
    weights = payload.get("target_weights") or {}
    scores = {str(k): fnum(v) for k, v in (payload.get("target_scores") or {}).items()}
    syms = list(payload.get("target_symbols") or [])
    result: dict[str, Any] = {
        "schema": "quantlab.paper_track_a_eval.v1",
        "prediction_id": pred.get("prediction_id"),
        "strategy_id": sid,
        "strategy_version": pred.get("strategy_version"),
        "signal_date": signal_date.isoformat(),
        "target_execution_date": target_date.isoformat(),
        "as_of_date": as_of_date.isoformat(),
        "evaluated_at": iso_ts(),
        "mode": pred.get("mode"),
        "source": pred.get("source"),
        "track": "A_SIGNAL_OBSERVATION",
        "note": "signal observation only; no portfolio compounding, no T+1/lot/cash constraints; equal-weight among target symbols with valid prices; missing prices counted",
    }
    if is_index:
        idx_sym = "000905"
        entry_day = target_date
        next_days = [d for d in calendar if d > entry_day]
        exit_day = next_days[0] if next_days else None
        entry = data.index_day(entry_day, [idx_sym]).get(idx_sym)
        exit_px = data.index_day(exit_day, [idx_sym]).get(idx_sym) if exit_day and exit_day <= as_of_date else None
        result["next_open_return"] = (fnum(exit_px["open"]) / fnum(entry["open"]) - 1.0) if (entry and exit_px and fnum(entry["open"]) > 0) else None
        result["missing_price_ratio"] = 0.0 if result["next_open_return"] is not None else 1.0
        result["valid_sample_count"] = 1 if result["next_open_return"] is not None else 0
        fwd = {}
        sig_close = data.index_close(idx_sym, signal_date)
        for h, d in horizon_days.items():
            if d is not None and d <= as_of_date and sig_close:
                c = data.index_close(idx_sym, d)
                fwd[str(h)] = (c / sig_close - 1.0) if c else None
            else:
                fwd[str(h)] = None
        result["forward_returns"] = fwd
        result["rank_ic_5d"] = None
        result["rank_ic_5d_n"] = 0
        result["direction"] = {"expected_ic_sign": None, "ic_sign_matches_expected": None}
        result["quantile_returns_5d"] = None
        result["status"] = "EVALUATED" if result["next_open_return"] is not None else "PENDING"
        return result

    # stocks: load unique dates needed
    needed_dates = {signal_date, target_date}
    next_days = [d for d in calendar if d > target_date]
    exit_day = next_days[0] if next_days else None
    if exit_day and exit_day <= as_of_date:
        needed_dates.add(exit_day)
    for d in horizon_days.values():
        if d is not None and d <= as_of_date:
            needed_dates.add(d)
    day_data: dict[dt.date, dict[str, dict[str, float]]] = {}
    for d in sorted(needed_dates):
        day_data[d] = data.stock_day(d, syms if syms else None)

    # next-open -> next-next-open
    entry_bars = day_data.get(target_date, {})
    exit_bars = day_data.get(exit_day, {}) if (exit_day and exit_day <= as_of_date) else {}
    if syms and exit_day and exit_day <= as_of_date:
        valid = [s for s in syms if s in entry_bars and s in exit_bars and fnum(entry_bars[s].get("open")) > 0 and fnum(exit_bars[s].get("open")) > 0]
        missing = [s for s in syms if s not in valid]
        if valid:
            wsum = sum(fnum(weights.get(s, 0.0)) for s in valid)
            if wsum > 0:
                ret = sum(fnum(weights.get(s, 0.0)) * (fnum(exit_bars[s]["open"]) / fnum(entry_bars[s]["open"]) - 1.0) for s in valid) / wsum
            else:
                ret = sum(fnum(exit_bars[s]["open"]) / fnum(entry_bars[s]["open"]) - 1.0 for s in valid) / len(valid)
            result["next_open_return"] = ret
        else:
            result["next_open_return"] = None
        result["missing_symbols"] = missing[:50]
        result["missing_price_ratio"] = len(missing) / max(len(syms), 1)
        result["valid_sample_count"] = len(valid)
    else:
        result["next_open_return"] = None
        result["missing_price_ratio"] = None
        result["valid_sample_count"] = 0

    # forward h-day returns from signal close
    fwd = {}
    sym_prices: dict[dt.date, dict[str, float]] = {}
    for d in needed_dates:
        sym_prices[d] = {s: fnum(r.get("close")) for s, r in day_data.get(d, {}).items()}
    sig_px = sym_prices.get(signal_date, {})
    for h, d in horizon_days.items():
        if d is None or d > as_of_date:
            fwd[str(h)] = None
            continue
        d_px = sym_prices.get(d, {})
        returns = {}
        for s in syms:
            c0, c1 = fnum(sig_px.get(s)), fnum(d_px.get(s))
            if c0 > 0 and c1 > 0:
                returns[s] = c1 / c0 - 1.0
        if returns:
            wsum = sum(fnum(weights.get(s, 0.0)) for s in returns)
            if wsum > 0:
                fwd[str(h)] = sum(fnum(weights.get(s, 0.0)) * r for s, r in returns.items()) / wsum
            else:
                fwd[str(h)] = sum(returns.values()) / len(returns)
            result[f"missing_ratio_{h}d"] = 1.0 - len(returns) / max(len(syms), 1)
            if h == 5:
                fwd5_returns_map = returns
        else:
            fwd[str(h)] = None
    result["forward_returns"] = fwd
    # Rank IC vs forward 5d return
    d5 = horizon_days.get(5)
    if d5 is not None and d5 <= as_of_date and "fwd5_returns_map" in locals():
        ic, n = spearman_ic(scores, fwd5_returns_map)
        result["rank_ic_5d"] = ic
        result["rank_ic_5d_n"] = n
        # expected IC sign: ascending factor selection (low value -> high return) => negative
        direction = str(sdef.get("direction", "")).lower()
        expected_sign = -1 if direction == "ascending" else (1 if direction == "descending" else None)
        result["direction"] = {
            "strategy_direction": direction or None,
            "expected_ic_sign": expected_sign,
            "ic_sign_matches_expected": None if (ic is None or expected_sign is None) else ((ic > 0) == (expected_sign > 0)),
            "long_short_direction": None if ic is None else ("long_high_score" if ic > 0 else "long_low_score"),
        }
        # quantile returns on target scores
        if len(scores) >= 10:
            items = sorted([(scores[s], s) for s in scores if s in fwd5_returns_map], key=lambda x: x[0])
            if len(items) >= 10:
                n_groups = 5
                groups: list[list[float]] = [[] for _ in range(n_groups)]
                for idx, (_, s) in enumerate(items):
                    g = min(n_groups - 1, idx * n_groups // len(items))
                    groups[g].append(fwd5_returns_map[s])
                result["quantile_returns_5d"] = {
                    f"Q{i+1}": (sum(g) / len(g) if g else None) for i, g in enumerate(groups)
                }
            else:
                result["quantile_returns_5d"] = None
        else:
            result["quantile_returns_5d"] = None
    else:
        result["rank_ic_5d"] = None
        result["rank_ic_5d_n"] = 0
        result["direction"] = {"expected_ic_sign": None, "ic_sign_matches_expected": None}
        result["quantile_returns_5d"] = None
    result["ic_note"] = "Rank IC computed on frozen target scores and target symbols only (selected cross-section); not full eligible-universe IC"
    ready = result.get("next_open_return") is not None or any(v is not None for v in fwd.values())
    result["status"] = "EVALUATED" if ready else "PENDING"
    return result


def compute_track_a(paper_store: PaperStore, data: MarketData, as_of_date: dt.date, *, persist: bool = True) -> dict[str, Any]:
    rows = paper_store.fetchall("SELECT * FROM paper_predictions ORDER BY target_execution_date, strategy_id")
    calendar = data.calendar()
    results = []
    for r in rows:
        ev = evaluate_prediction_track_a(data, r, calendar=calendar, as_of_date=as_of_date)
        results.append(ev)
        if persist and ev.get("status") == "EVALUATED":
            with paper_store.transaction() as con:
                con.execute(
                    """INSERT INTO track_a_eval (prediction_id, signal_date, target_execution_date, as_of_date, payload_json, updated_at)
                       VALUES (?,?,?,?,?,?) ON CONFLICT(prediction_id) DO UPDATE SET as_of_date=excluded.as_of_date,
                       payload_json=excluded.payload_json, updated_at=excluded.updated_at""",
                    (r["prediction_id"], r["signal_date"], r["target_execution_date"], as_of_date.isoformat(),
                     json.dumps(ev, ensure_ascii=False, sort_keys=True, default=str), iso_ts()),
                )
    return {
        "as_of_date": as_of_date.isoformat(),
        "n_predictions": len(rows),
        "n_evaluated": sum(1 for e in results if e.get("status") == "EVALUATED"),
        "results": results,
    }


__all__ = ["compute_track_a", "evaluate_prediction_track_a", "spearman_ic", "STRATEGIES"]
