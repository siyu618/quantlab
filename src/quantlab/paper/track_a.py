"""Dual-track evaluation, Track A: forward signal observation (no portfolio compounding).

Track A records for each frozen prediction: next-open to next-next-open equal-weight
signal return, forward 1/5/10/20 trading-day price returns from the signal close,
Spearman Rank IC against forward 5d returns, direction consistency, quantile
returns, valid sample count and missing-price ratio.  Missing prices are counted
and disclosed (never silently dropped); small cross-sections are flagged.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from pathlib import Path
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


def _load_cross_section(pred: dict[str, Any], paper_store: PaperStore | None) -> dict[str, Any] | None:
    payload = pred.get("payload") or json.loads(pred.get("payload_json") or "{}")
    rel = payload.get("full_cross_section_file")
    if rel and paper_store is not None:
        path = Path(paper_store.path.parent) / str(rel)
        if path.exists():
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
                exp = payload.get("full_cross_section_sha256")
                if exp:
                    digest = hashlib.sha256(path.read_text(encoding="utf-8").strip().encode("utf-8")).hexdigest()
                    if digest != exp:
                        return None
                return doc
            except Exception:  # noqa: BLE001
                return None
    if payload.get("full_cross_section_scores"):
        scores = {str(k): float(v) for k, v in payload["full_cross_section_scores"].items()}
        return {
            "eligible_symbols": payload.get("eligible_symbols") or sorted(scores.keys()),
            "scores": scores, "n_eligible": len(payload.get("eligible_symbols") or scores),
            "n_scores": len(scores),
        }
    return None


def evaluate_prediction_track_a(
    data: MarketData,
    pred: dict[str, Any],
    *,
    calendar: list[dt.date],
    as_of_date: dt.date,
    paper_store: PaperStore | None = None,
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
    cs = _load_cross_section(pred, paper_store)
    if cs is not None:
        cs_scores = {str(k): float(v) for k, v in (cs.get("scores") or {}).items()}
        cs_universe = [str(s) for s in (cs.get("eligible_symbols") or sorted(cs_scores.keys()))]
        cs_syms = [s for s in cs_universe if s in cs_scores and math.isfinite(cs_scores[s])]
        expected_sign = -1 if str(sdef.get("direction", "")).lower() == "ascending" else (1 if str(sdef.get("direction", "")).lower() == "descending" else None)
        px0 = {s: fnum(r.get("close")) for s, r in data.stock_day(signal_date, cs_syms).items()} if cs_syms else {}
        ics: dict[str, Any] = {}
        rets_by_h: dict[str, dict[str, float]] = {}
        for h, d in horizon_days.items():
            if d is None or d > as_of_date or not cs_syms:
                ics[str(h)] = {"ic": None, "n": 0, "coverage": None}
                rets_by_h[str(h)] = {}
                continue
            pxh = {s: fnum(r.get("close")) for s, r in data.stock_day(d, cs_syms).items()}
            rets = {}
            for s in cs_syms:
                c0, c1 = fnum(px0.get(s)), fnum(pxh.get(s))
                if c0 > 0 and c1 > 0:
                    rets[s] = c1 / c0 - 1.0
            ic, n = spearman_ic(cs_scores, rets)
            ics[str(h)] = {"ic": ic, "n": n, "coverage": (len(rets) / len(cs_syms)) if cs_syms else None}
            rets_by_h[str(h)] = rets
        result["rank_ic_by_horizon"] = {h: ics[h]["ic"] for h in ics}
        result["rank_ic_decay"] = {h: ics[h]["ic"] for h in ics}
        result["rank_ic_by_horizon_detail"] = ics
        if ics.get("5", {}).get("ic") is not None:
            result["rank_ic_5d"] = ics["5"]["ic"]
            result["rank_ic_5d_n"] = ics["5"]["n"]
        result["rank_ic_scope"] = "FULL_ELIGIBLE_UNIVERSE"
        result["direction"] = {
            "strategy_direction": str(sdef.get("direction", "")).lower() or None,
            "expected_ic_sign": expected_sign,
            "ic_sign_matches_expected": None if (ics.get("5", {}).get("ic") is None or expected_sign is None) else ((ics["5"]["ic"] > 0) == (expected_sign > 0)),
            "long_short_direction": None if ics.get("5", {}).get("ic") is None else ("long_high_score" if ics["5"]["ic"] > 0 else "long_low_score"),
        }
        result["cross_section"] = {
            "n_eligible": cs.get("n_eligible"), "n_scores": cs.get("n_scores"),
            "full_cross_section_file": payload.get("full_cross_section_file"),
            "full_cross_section_sha256": payload.get("full_cross_section_sha256"),
        }
        if len(cs_syms) >= 5 and rets_by_h.get("5"):
            items = sorted([(cs_scores[s], s) for s in cs_syms if s in rets_by_h["5"]], key=lambda x: (x[0], x[1]))
            n_groups = 5
            groups: list[list[float]] = [[] for _ in range(n_groups)]
            for idx, (_, s) in enumerate(items):
                g = min(n_groups - 1, idx * n_groups // len(items))
                groups[g].append(rets_by_h["5"][s])
            result["quantile_returns_5d"] = {f"Q{i+1}": (sum(g) / len(g) if g else None) for i, g in enumerate(groups)}
            result["quantile_returns_5d_scope"] = "FULL_ELIGIBLE_UNIVERSE"
        result["ic_note"] = "Rank IC and quantile returns computed on the frozen full eligible cross-section (full-market Rank IC), not selected target symbols"
    else:
        result["rank_ic_scope"] = "SELECTED_ONLY_TARGET_SYMBOLS"
        result["rank_ic_by_horizon"] = None
        result["rank_ic_decay"] = None
        result["ic_note"] = "Rank IC computed on frozen target scores and target symbols only (selected cross-section); not full eligible-universe IC"
    ready = result.get("next_open_return") is not None or any(v is not None for v in fwd.values())
    result["status"] = "EVALUATED" if ready else "PENDING"
    return result


def _signal_stability(prev: dict[str, Any], cur: dict[str, Any], paper_store: PaperStore) -> dict[str, Any]:
    prev_payload = prev.get("payload") or json.loads(prev.get("payload_json") or "{}")
    cur_payload = cur.get("payload") or json.loads(cur.get("payload_json") or "{}")
    pcs = _load_cross_section(prev, paper_store)
    ccs = _load_cross_section(cur, paper_store)
    if pcs and ccs:
        pe = {str(x) for x in (pcs.get("eligible_symbols") or [])}
        ce = {str(x) for x in (ccs.get("eligible_symbols") or [])}
        universe = (pe & ce) if (pe and ce) else None
        pscores = {str(k): float(v) for k, v in (pcs.get("scores") or {}).items() if universe is None or str(k) in universe}
        cscores = {str(k): float(v) for k, v in (ccs.get("scores") or {}).items() if universe is None or str(k) in universe}
        scope = "FULL_ELIGIBLE_UNIVERSE"
    else:
        pscores = {str(k): float(v) for k, v in (prev_payload.get("target_scores") or {}).items()}
        cscores = {str(k): float(v) for k, v in (cur_payload.get("target_scores") or {}).items()}
        scope = "SELECTED_ONLY_TARGET_SYMBOLS"
    common = sorted(set(pscores) & set(cscores))
    rank_ic, _ = spearman_ic({s: pscores[s] for s in common}, {s: cscores[s] for s in common}) if len(common) >= 3 else (None, 0)
    # top quintile (or top 20%) score overlap and turnover
    def top_set(scores: dict[str, float]) -> set[str]:
        if not scores:
            return set()
        n = max(1, int(math.ceil(len(scores) * 0.2)))
        return set(sorted(scores, key=lambda s: (-scores[s], s))[:n])
    pt, ct = top_set({s: pscores[s] for s in common}), top_set({s: cscores[s] for s in common})
    union = pt | ct
    overlap = len(pt & ct) / len(union) if union else None
    return {
        "previous_signal_date": str(prev.get("signal_date"))[:10],
        "previous_prediction_id": prev.get("prediction_id"),
        "scope": scope, "common_symbols": len(common),
        "rank_ic": rank_ic,
        "top_quantile_overlap": overlap,
        "top_quantile_turnover": (1.0 - overlap) if overlap is not None else None,
    }


def compute_track_a(paper_store: PaperStore, data: MarketData, as_of_date: dt.date, *, persist: bool = True) -> dict[str, Any]:
    """Track A daily factor observation over frozen predictions (never touches Track B paper orders)."""
    rows = paper_store.fetchall("SELECT * FROM paper_predictions ORDER BY strategy_id, signal_date, target_execution_date")
    calendar = data.calendar()
    results = []
    prev_by_strategy: dict[str, dict[str, Any]] = {}
    for r in rows:
        ev = evaluate_prediction_track_a(data, r, calendar=calendar, as_of_date=as_of_date, paper_store=paper_store)
        prev = prev_by_strategy.get(str(r["strategy_id"]))
        if prev is not None:
            ev["signal_stability"] = _signal_stability(prev, r, paper_store)
        else:
            ev["signal_stability"] = {
                "previous_signal_date": None, "previous_prediction_id": None, "scope": ev.get("rank_ic_scope"),
                "common_symbols": 0, "rank_ic": None, "top_quantile_overlap": None, "top_quantile_turnover": None,
            }
        prev_by_strategy[str(r["strategy_id"])] = r
        results.append(ev)
    if persist:
        for r, ev in zip(rows, results, strict=False):
            if ev.get("status") == "EVALUATED":
                with paper_store.transaction() as con:
                    con.execute(
                        """INSERT INTO track_a_eval (prediction_id, signal_date, target_execution_date, as_of_date, payload_json, updated_at)
                           VALUES (?,?,?,?,?,?) ON CONFLICT(prediction_id) DO UPDATE SET as_of_date=excluded.as_of_date,
                           payload_json=excluded.payload_json, updated_at=excluded.updated_at""",
                        (r["prediction_id"], r["signal_date"], r["target_execution_date"], as_of_date.isoformat(),
                         json.dumps(ev, ensure_ascii=False, sort_keys=True, default=str), iso_ts()),
                    )
    decay_avg: dict[str, float | None] = {}
    for h in ("1", "5", "10", "20"):
        vals = [ev.get("rank_ic_decay", {}).get(h) for ev in results if isinstance(ev.get("rank_ic_decay"), dict) and ev["rank_ic_decay"].get(h) is not None]
        decay_avg[h] = (sum(vals) / len(vals)) if vals else None
    return {
        "as_of_date": as_of_date.isoformat(),
        "n_predictions": len(rows),
        "n_evaluated": sum(1 for e in results if e.get("status") == "EVALUATED"),
        "n_full_market_ic": sum(1 for e in results if e.get("rank_ic_scope") == "FULL_ELIGIBLE_UNIVERSE" and e.get("rank_ic_5d") is not None),
        "track_a_rank_ic_decay_avg": decay_avg,
        "track_b_note": "Track A observation only: no paper orders/trades are created or modified",
        "results": results,
    }


__all__ = ["compute_track_a", "evaluate_prediction_track_a", "spearman_ic", "STRATEGIES"]
