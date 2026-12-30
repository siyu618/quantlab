"""Execution Parity Framework (Phase 7.1.2): L1..L10 comparison levels.

Levels compared per trading day:

    L1_RAW_DATA        raw warehouse bars / data version
    L2_UNIVERSE        eligible universe
    L3_FACTOR_VALUES   factor values for selected symbols
    L4_SIGNAL_RANKING  ranked / selected signal list
    L5_TARGET_HOLDINGS target weights
    L6_REBALANCE_ORDERS requested order quantities
    L7_FILLS           simulated fills (price/quantity)
    L8_FEES            commission/stamp/transfer/impact to the cent
    L9_CASH_POSITIONS  cash to the cent + exact holdings
    L10_NAV            NAV within predefined numeric tolerance

For each trading day a record identifies ``first_divergence_date``,
``first_divergence_stage``, ``affected_symbols``, ``expected_value``,
``actual_value``, absolute/relative difference, ``root_cause`` and
``downstream_impact``.  The production side uses the shared implementation
(execution/costs.py, execution/rules.py, paper/oms.py, paper/account.py); the
expected side can be an independent reference implementation
(``quantlab.operations.reference``) or a second isolated run.

CLI: ``quantlab parity run|compare|explain|report``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.operations.reference import ReferenceExecutor, ref_size_orders
from quantlab.paper.db import PaperStore
from quantlab.paper.util import atomic_write_text, fnum, iso_ts

STAGES = [
    "L1_RAW_DATA", "L2_UNIVERSE", "L3_FACTOR_VALUES", "L4_SIGNAL_RANKING", "L5_TARGET_HOLDINGS",
    "L6_REBALANCE_ORDERS", "L7_FILLS", "L8_FEES", "L9_CASH_POSITIONS", "L10_NAV",
]

PARITY_TOLERANCES: dict[str, float] = {
    "qty": 0.0,          # exact share quantities
    "weight": 1e-9,      # exact target weights
    "factor": 1e-8,      # factor value equality
    "price": 1e-4,       # 4-decimal price grid
    "fees_cny": 0.005,   # to the cent
    "cash_cny": 0.005,   # to the cent
    "equity_cny": 0.01,  # to the cent
    "nav": 1e-6,         # predefined NAV tolerance (6 decimals)
}

ROOT_CAUSE_TAXONOMY = {
    "L1_RAW_DATA": ("DATA_SOURCE_DIFF", "raw warehouse data differs (symbols, bars, data version); downstream levels are not comparable until data matches"),
    "L2_UNIVERSE": ("UNIVERSE_DEFINITION_DIFF", "universe filters differ (PIT listing/ST/suspension/delist/float-overlay/eligibility thresholds)"),
    "L3_FACTOR_VALUES": ("FACTOR_DEFINITION_DIFF", "factor formula/window/preprocessing/staleness differs"),
    "L4_SIGNAL_RANKING": ("RANKING_TIEBREAK_DIFF", "signal ranking/selection boundary/tie-break/negative orientation differs"),
    "L5_TARGET_HOLDINGS": ("PORTFOLIO_CONSTRUCTION_DIFF", "target weight construction/normalisation/top-N differs"),
    "L6_REBALANCE_ORDERS": ("ORDER_SIZING_DIFF", "order sizing/lot rounding/buy scaling/no-churn/carry/sequence differs"),
    "L7_FILLS": ("FILL_MODEL_DIFF", "fill model differs (open price/slippage/limit/suspension/delist/partial/T+1)"),
    "L8_FEES": ("FEE_MODEL_DIFF", "fee schedule/rounding/min commission/stamp/transfer/impact differs"),
    "L9_CASH_POSITIONS": ("ACCOUNTING_DIFF", "cash/positions accounting differs (cash timing/frozen cash/dividend/bonus/delisting settlement)"),
    "L10_NAV": ("NAV_VALUATION_DIFF", "NAV/valuation differs (mark prices/stale price/benchmark composition)"),
}


def _round(x: Any, n: int = 8) -> float | None:
    if x is None:
        return None
    try:
        return round(float(x), n)
    except (TypeError, ValueError):
        return None


def _order_key(o: dict[str, Any]) -> tuple[Any, ...]:
    return (str(o.get("symbol")), str(o.get("side")), int(o.get("quantity", 0)))


def _cmp_numeric_mapping(stage: str, exp: dict[str, Any], act: dict[str, Any], tol: float, label: str) -> dict[str, Any]:
    keys = sorted(set(exp) | set(act))
    affected = []
    max_abs = 0.0
    max_rel = 0.0
    diffs: dict[str, Any] = {}
    for k in keys:
        e, a = exp.get(k), act.get(k)
        if e is None or a is None:
            if e != a:
                affected.append(k)
                diffs[k] = {"expected": e, "actual": a, "reason": "missing"}
            continue
        try:
            ef, af = float(e), float(a)
        except (TypeError, ValueError):
            if e != a:
                affected.append(k)
                diffs[k] = {"expected": e, "actual": a}
            continue
        ad = abs(ef - af)
        rd = ad / max(abs(ef), 1e-12) if ef != 0 else (0.0 if ad == 0 else float("inf"))
        if ad > tol:
            affected.append(k)
            diffs[k] = {"expected": ef, "actual": af, "abs_diff": ad, "rel_diff": rd if rd != float("inf") else None}
            max_abs = max(max_abs, ad)
            if rd != float("inf"):
                max_rel = max(max_rel, rd)
    equal = not affected
    return {
        "equal": equal, "affected_symbols": affected[:50], "n_affected": len(affected),
        "expected_value": exp if len(exp) <= 5 else None, "actual_value": act if len(act) <= 5 else None,
        "abs_diff": max_abs, "rel_diff": max_rel, "detail": {"diffs": {k: diffs[k] for k in affected[:20]}},
    }


def compare_level(stage: str, expected: Any, actual: Any, tolerances: dict[str, float] | None = None) -> dict[str, Any]:
    tol = tolerances or PARITY_TOLERANCES
    if expected is None and actual is None:
        return {"equal": True, "affected_symbols": [], "n_affected": 0, "expected_value": None, "actual_value": None, "abs_diff": 0.0, "rel_diff": 0.0, "detail": {"note": "both sides absent"}}
    if expected is None or actual is None:
        present = expected if expected is not None else actual
        return {"equal": False, "affected_symbols": [], "n_affected": 0, "expected_value": expected if expected is None or isinstance(expected, (int, float, str)) else "present", "actual_value": actual if actual is None or isinstance(actual, (int, float, str)) else "present", "abs_diff": None, "rel_diff": None, "detail": {"reason": "present on only one side", "present_side": "expected" if expected is not None else "actual", "present": present if isinstance(present, (int, float, str, list)) and len(str(present)) < 500 else "present"}}
    if stage == "L1_RAW_DATA":
        eq = expected == actual
        return {"equal": eq, "affected_symbols": [], "n_affected": 0, "expected_value": expected, "actual_value": actual, "abs_diff": 0.0 if eq else None, "rel_diff": 0.0 if eq else None, "detail": {"differences": _dict_diff(expected, actual)} if isinstance(expected, dict) and isinstance(actual, dict) else {}}
    if stage == "L2_UNIVERSE":
        ed = expected if isinstance(expected, dict) else None
        ad = actual if isinstance(actual, dict) else None
        if ed is not None and ad is not None and "symbols" not in ed and "symbols" not in ad:
            keys = sorted(set(ed) | set(ad))
            diffs = {k: {"expected": ed.get(k), "actual": ad.get(k)} for k in keys if ed.get(k) != ad.get(k)}
            return {"equal": not diffs, "affected_symbols": list(diffs)[:50], "n_affected": len(diffs), "expected_value": ed, "actual_value": ad, "abs_diff": float(abs(fnum(ed.get("n_eligible")) - fnum(ad.get("n_eligible")))), "rel_diff": abs(fnum(ed.get("n_eligible")) - fnum(ad.get("n_eligible"))) / max(fnum(ed.get("n_eligible")), 1.0), "detail": {"diffs": diffs}}
        e = set(expected if isinstance(expected, (list, set, tuple)) else expected.get("symbols", []))
        a = set(actual if isinstance(actual, (list, set, tuple)) else actual.get("symbols", []))
        aff = sorted(e ^ a)
        return {"equal": not aff, "affected_symbols": aff[:50], "n_affected": len(aff), "expected_value": len(e), "actual_value": len(a), "abs_diff": float(abs(len(e) - len(a))), "rel_diff": (abs(len(e) - len(a)) / max(len(e), 1)), "detail": {"missing_in_actual": sorted(e - a)[:50], "extra_in_actual": sorted(a - e)[:50]}}
    if stage == "L3_FACTOR_VALUES":
        ed = expected if isinstance(expected, dict) else {}
        ad = actual if isinstance(actual, dict) else {}
        return _cmp_numeric_mapping(stage, ed, ad, tol["factor"], "factor")
    if stage == "L4_SIGNAL_RANKING":
        el = list(expected if isinstance(expected, list) else expected.get("ranked", []))
        al = list(actual if isinstance(actual, list) else actual.get("ranked", []))
        if el == al:
            return {"equal": True, "affected_symbols": [], "n_affected": 0, "expected_value": el[:10], "actual_value": al[:10], "abs_diff": 0.0, "rel_diff": 0.0, "detail": {}}
        aff = sorted(set(el) ^ set(al))
        first_idx = next((i for i in range(min(len(el), len(al))) if el[i] != al[i]), min(len(el), len(al)))
        for i in range(first_idx, min(len(el), len(al))):
            if el[i] != al[i]:
                aff = sorted(set(aff) | {el[i], al[i]})
        return {"equal": False, "affected_symbols": aff[:50], "n_affected": len(aff), "expected_value": el[:10], "actual_value": al[:10], "abs_diff": float(abs(len(el) - len(al))), "rel_diff": abs(len(el) - len(al)) / max(len(el), 1), "detail": {"first_differing_index": first_idx, "expected_at_index": el[first_idx] if first_idx < len(el) else None, "actual_at_index": al[first_idx] if first_idx < len(al) else None, "set_symmetric_diff": aff[:50]}}
    if stage == "L5_TARGET_HOLDINGS":
        ed = {str(k): fnum(v) for k, v in (expected or {}).items()}
        ad = {str(k): fnum(v) for k, v in (actual or {}).items()}
        return _cmp_numeric_mapping(stage, ed, ad, tol["weight"], "weight")
    if stage == "L6_REBALANCE_ORDERS":
        e_list = sorted(expected or [], key=lambda o: _order_key(o) + (str(o.get("order_id", "")),))
        a_list = sorted(actual or [], key=lambda o: _order_key(o) + (str(o.get("order_id", "")),))
        e_keys = [_order_key(o) for o in e_list]
        a_keys = [_order_key(o) for o in a_list]
        if e_keys == a_keys:
            return {"equal": True, "affected_symbols": [], "n_affected": 0, "expected_value": len(e_list), "actual_value": len(a_list), "abs_diff": 0.0, "rel_diff": 0.0, "detail": {}}
        aff = sorted({k[0] for k in set(e_keys) ^ set(a_keys)})
        e_qty = sum(k[2] for k in e_keys)
        a_qty = sum(k[2] for k in a_keys)
        return {"equal": False, "affected_symbols": aff[:50], "n_affected": len(aff), "expected_value": [{"symbol": k[0], "side": k[1], "quantity": k[2]} for k in e_keys[:20]], "actual_value": [{"symbol": k[0], "side": k[1], "quantity": k[2]} for k in a_keys[:20]], "abs_diff": float(abs(e_qty - a_qty)), "rel_diff": abs(e_qty - a_qty) / max(e_qty, 1), "detail": {"missing_in_actual": [{"symbol": k[0], "side": k[1], "quantity": k[2]} for k in sorted(set(e_keys) - set(a_keys))][:20], "extra_in_actual": [{"symbol": k[0], "side": k[1], "quantity": k[2]} for k in sorted(set(a_keys) - set(e_keys))][:20]}}
    if stage == "L7_FILLS":
        e_list = sorted(expected or [], key=lambda f: (str(f.get("symbol")), str(f.get("side")), int(f.get("quantity", 0)), round(float(f.get("price", 0.0)), 4)))
        a_list = sorted(actual or [], key=lambda f: (str(f.get("symbol")), str(f.get("side")), int(f.get("quantity", 0)), round(float(f.get("price", 0.0)), 4)))
        e_keys = [(str(f.get("symbol")), str(f.get("side")), int(f.get("quantity", 0))) for f in e_list]
        a_keys = [(str(f.get("symbol")), str(f.get("side")), int(f.get("quantity", 0))) for f in a_list]
        price_diffs = []
        if e_keys == a_keys:
            for ef, af in zip(e_list, a_list, strict=True):
                pd = abs(float(ef.get("price", 0.0)) - float(af.get("price", 0.0)))
                if pd > tol["price"]:
                    price_diffs.append({"symbol": ef.get("symbol"), "expected": ef.get("price"), "actual": af.get("price"), "abs_diff": pd})
            eq = not price_diffs
            return {"equal": eq, "affected_symbols": sorted({p["symbol"] for p in price_diffs}), "n_affected": len(price_diffs), "expected_value": [round(float(f.get("price", 0)), 4) for f in e_list[:20]], "actual_value": [round(float(f.get("price", 0)), 4) for f in a_list[:20]], "abs_diff": max((p["abs_diff"] for p in price_diffs), default=0.0), "rel_diff": 0.0, "detail": {"price_diffs": price_diffs[:20]}}
        aff = sorted({k[0] for k in set(e_keys) ^ set(a_keys)} | {p["symbol"] for p in price_diffs})
        e_notional = sum(float(f.get("quantity", 0)) * float(f.get("price", 0)) for f in e_list)
        a_notional = sum(float(f.get("quantity", 0)) * float(f.get("price", 0)) for f in a_list)
        return {"equal": False, "affected_symbols": aff[:50], "n_affected": len(aff), "expected_value": len(e_list), "actual_value": len(a_list), "abs_diff": abs(e_notional - a_notional), "rel_diff": abs(e_notional - a_notional) / max(e_notional, 1), "detail": {"missing_in_actual": [dict(zip(("symbol", "side", "quantity"), k, strict=False)) for k in sorted(set(e_keys) - set(a_keys))][:20], "extra_in_actual": [dict(zip(("symbol", "side", "quantity"), k, strict=False)) for k in sorted(set(a_keys) - set(e_keys))][:20]}}
    if stage == "L8_FEES":
        ed = {k: fnum(v) for k, v in (expected or {}).items()}
        ad = {k: fnum(v) for k, v in (actual or {}).items()}
        return _cmp_numeric_mapping(stage, ed, ad, tol["fees_cny"], "fees")
    if stage == "L9_CASH_POSITIONS":
        ed = expected or {}
        ad = actual or {}
        aff: list[str] = []
        max_abs = 0.0
        max_rel = 0.0
        detail: dict[str, Any] = {}
        for k in ("available_cash", "frozen_cash", "unsettled_cash", "cash"):
            ev, av = fnum(ed.get(k)), fnum(ad.get(k))
            d = abs(ev - av)
            if d > tol["cash_cny"]:
                aff.append(k)
                max_abs = max(max_abs, d)
                max_rel = max(max_rel, d / max(abs(ev), 1e-12))
                detail[k] = {"expected": ev, "actual": av, "abs_diff": d}
        ep = {str(k): int(v) for k, v in (ed.get("positions") or {}).items() if int(v) != 0}
        ap = {str(k): int(v) for k, v in (ad.get("positions") or {}).items() if int(v) != 0}
        for s in sorted(set(ep) | set(ap)):
            if ep.get(s, 0) != ap.get(s, 0):
                aff.append(s)
        return {"equal": not aff, "affected_symbols": aff[:50], "n_affected": len(aff), "expected_value": {"cash": fnum(ed.get("cash")), "n_positions": len(ep)}, "actual_value": {"cash": fnum(ad.get("cash")), "n_positions": len(ap)}, "abs_diff": max_abs, "rel_diff": max_rel, "detail": {**detail, "position_diffs": {s: {"expected": ep.get(s, 0), "actual": ap.get(s, 0)} for s in sorted(set(ep) | set(ap)) if ep.get(s, 0) != ap.get(s, 0)} if len(ep) + len(ap) < 200 else "large position set"}}
    if stage == "L10_NAV":
        eq = abs(fnum((expected or {}).get("nav")) - fnum((actual or {}).get("nav"))) <= tol["nav"]
        ediff = abs(fnum((expected or {}).get("total_equity")) - fnum((actual or {}).get("total_equity")))
        eq = eq and ediff <= tol["equity_cny"]
        return {"equal": eq, "affected_symbols": [], "n_affected": 0, "expected_value": expected, "actual_value": actual, "abs_diff": max(abs(fnum((expected or {}).get("nav")) - fnum((actual or {}).get("nav"))), ediff), "rel_diff": abs(fnum((expected or {}).get("nav")) - fnum((actual or {}).get("nav"))) / max(abs(fnum((expected or {}).get("nav"))), 1e-12), "detail": {"nav_diff": fnum((expected or {}).get("nav")) - fnum((actual or {}).get("nav")), "equity_diff": ediff}}
    return {"equal": expected == actual, "affected_symbols": [], "n_affected": 0, "expected_value": str(expected)[:200], "actual_value": str(actual)[:200], "abs_diff": None, "rel_diff": None, "detail": {}}


def _dict_diff(e: dict[str, Any], a: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k in sorted(set(e) | set(a)):
        if e.get(k) != a.get(k):
            out[k] = {"expected": e.get(k), "actual": a.get(k)}
    return out


def explain_root_cause(stage: str | None, cmp: dict[str, Any] | None = None, *, annotations: dict[str, Any] | None = None) -> dict[str, Any]:
    if stage is None:
        return {"category": "NONE", "root_cause": "no divergence", "recommendation": "none", "protocol_difference": False}
    cat, desc = ROOT_CAUSE_TAXONOMY.get(stage, ("UNKNOWN", "unclassified divergence"))
    note = (annotations or {}).get(stage)
    return {
        "category": cat,
        "root_cause": desc + (f"; annotation: {note}" if note else ""),
        "recommendation": f"inspect {stage} inputs and shared-vs-reference implementation before touching downstream levels",
        "protocol_difference": bool(note and "protocol" in str(note).lower()),
        "evidence": (cmp or {}).get("detail", {}),
    }


def compare_day(day: str, expected: dict[str, Any], actual: dict[str, Any], *, tolerances: dict[str, float] | None = None, annotations: dict[str, Any] | None = None) -> dict[str, Any]:
    results: dict[str, Any] = {}
    divergent: list[str] = []
    for stage in STAGES:
        cmp = compare_level(stage, expected.get(stage), actual.get(stage), tolerances)
        results[stage] = cmp
        if not cmp["equal"]:
            divergent.append(stage)
    if not divergent:
        return {
            "date": day, "identical": True, "first_divergence_date": None, "first_divergence_stage": None,
            "affected_symbols": [], "expected_value": None, "actual_value": None,
            "abs_difference": 0.0, "relative_difference": 0.0,
            "root_cause": "none", "root_cause_detail": explain_root_cause(None),
            "downstream_impact": [], "downstream_impact_summary": "none",
            "levels": results,
        }
    first = divergent[0]
    fc = results[first]
    aff: list[str] = []
    for s in divergent:
        for sym in results[s]["affected_symbols"]:
            if sym not in aff:
                aff.append(sym)
    downstream = divergent[1:]
    rc = explain_root_cause(first, fc, annotations={first: (annotations or {}).get(first)} if annotations else None)
    impact = []
    for s in downstream:
        c = results[s]
        impact.append({
            "stage": s, "affected_symbols": c["affected_symbols"][:10],
            "abs_diff": c["abs_diff"], "rel_diff": c["rel_diff"],
            "effect": ROOT_CAUSE_TAXONOMY.get(s, ("", ""))[1],
        })
    return {
        "date": day, "identical": False, "first_divergence_date": day, "first_divergence_stage": first,
        "affected_symbols": aff[:100], "expected_value": fc["expected_value"], "actual_value": fc["actual_value"],
        "abs_difference": fc["abs_diff"], "relative_difference": fc["rel_diff"],
        "root_cause": rc["root_cause"], "root_cause_detail": rc,
        "downstream_impact": impact,
        "downstream_impact_summary": " -> ".join(downstream) if downstream else "none",
        "levels": results,
    }


def compare_sides(
    left: dict[str, dict[str, Any]],
    right: dict[str, dict[str, Any]],
    *,
    left_label: str = "expected",
    right_label: str = "actual",
    tolerances: dict[str, float] | None = None,
    annotations: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare two per-day parity level maps (expected=left, actual=right)."""
    left_dates = set(left)
    right_dates = set(right)
    common = sorted(left_dates & right_dates)
    per_day = []
    for d in common:
        per_day.append(compare_day(d, left[d], right[d], tolerances=tolerances, annotations=annotations))
    missing_left = sorted(right_dates - left_dates)
    missing_right = sorted(left_dates - right_dates)
    for d in sorted(left_dates ^ right_dates):
        per_day.append({
            "date": d, "identical": False, "first_divergence_date": d, "first_divergence_stage": "L1_RAW_DATA",
            "affected_symbols": [], "expected_value": "present" if d in left_dates else None,
            "actual_value": "present" if d in right_dates else None, "abs_difference": None, "relative_difference": None,
            "root_cause": "date present on only one side (coverage divergence)", "root_cause_detail": explain_root_cause("L1_RAW_DATA"),
            "downstream_impact": [], "downstream_impact_summary": "date missing on one side", "levels": {},
            "missing_date": True,
        })
    per_day.sort(key=lambda r: r["date"])
    divergent = [r for r in per_day if not r["identical"]]
    stage_summary = {}
    for s in STAGES:
        days_e = [r for r in per_day if r.get("levels") and r.get("levels", {}).get(s, {}).get("equal")]
        days_d = [r for r in per_day if r.get("levels") and not r.get("levels", {}).get(s, {}).get("equal")]
        stage_summary[s] = {
            "n_days_equal": len(days_e), "n_days_divergent": len(days_d),
            "first_divergence_date": days_d[0]["date"] if days_d else None,
            "n_affected_symbols": len({sym for r in days_d for sym in r.get("levels", {}).get(s, {}).get("affected_symbols", [])}),
        }
    root_causes: dict[str, int] = {}
    for r in divergent:
        cat = (r.get("root_cause_detail") or {}).get("category", "UNKNOWN")
        root_causes[cat] = root_causes.get(cat, 0) + 1
    first_div = divergent[0] if divergent else None
    return {
        "schema": "quantlab.execution_parity.v1",
        "generated_at": iso_ts(),
        "left_label": left_label, "right_label": right_label,
        "levels": STAGES,
        "tolerances": tolerances or PARITY_TOLERANCES,
        "dates_compared": len(common),
        "missing_dates_left": missing_left, "missing_dates_right": missing_right,
        "n_days_identical": len(per_day) - len(divergent), "n_days_divergent": len(divergent),
        "parity_ratio": (len(per_day) - len(divergent)) / len(per_day) if per_day else 1.0,
        "overall_identical": not divergent,
        "first_divergence_date": first_div.get("first_divergence_date") if first_div else None,
        "first_divergence_stage": first_div.get("first_divergence_stage") if first_div else None,
        "first_divergence": {k: first_div.get(k) for k in ("date", "first_divergence_stage", "affected_symbols", "expected_value", "actual_value", "abs_difference", "relative_difference", "root_cause", "downstream_impact_summary")} if first_div else None,
        "root_cause_counts": root_causes,
        "stage_summary": stage_summary,
        "per_day": per_day,
        "metadata": metadata or {},
    }


# --------------------------------------------------------------------------- side builders
def _prediction_rows(ps: PaperStore, strategy_id: str) -> list[dict[str, Any]]:
    rows = ps.fetchall(
        "SELECT * FROM paper_predictions WHERE strategy_id=? ORDER BY target_execution_date, frozen_at", (strategy_id,)
    )
    out = []
    for r in rows:
        try:
            payload = json.loads(r["payload_json"])
        except Exception:  # noqa: BLE001
            payload = {}
        out.append({"row": r, "payload": payload})
    return out


def _targets_for_day(preds: list[dict[str, Any]], day: str) -> tuple[dict[str, float], dict[str, Any], dict[str, Any] | None]:
    """Return (target_weights carried as of day, prediction, prediction_on_day)."""
    on_day = None
    carry = None
    for p in preds:
        td = str(p["row"]["target_execution_date"])[:10]
        if td <= day:
            carry = p
            if td == day:
                on_day = p
    if carry is None:
        return {}, {}, on_day
    payload = carry["payload"]
    return {str(k): fnum(v) for k, v in (payload.get("target_weights") or {}).items()}, payload, on_day


def paper_levels(ps: PaperStore, account_id: str, *, data: Any = None, mode: str | None = None) -> dict[str, dict[str, Any]]:
    """Build L1..L10 parity levels per trading day from a paper account database."""
    acc = ps.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if acc is None:
        raise KeyError(f"account {account_id} not found")
    strategy_id = acc["strategy_id"]
    preds = _prediction_rows(ps, strategy_id)
    if mode:
        preds = [p for p in preds if str(p["row"]["mode"]) == mode]
    nav_rows = ps.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,))
    dates = {str(r["trading_date"])[:10] for r in nav_rows}
    dates |= {str(r["trading_date"])[:10] for r in ps.fetchall("SELECT DISTINCT trading_date FROM orders WHERE account_id=?", (account_id,))}
    dates |= {str(r["trading_date"])[:10] for r in ps.fetchall("SELECT DISTINCT trading_date FROM trades WHERE account_id=?", (account_id,))}
    nav_by_date = {str(r["trading_date"])[:10]: r for r in nav_rows}
    out: dict[str, dict[str, Any]] = {}
    for day in sorted(dates):
        targets, payload, on_day = _targets_for_day(preds, day)
        if on_day is not None:
            ip = on_day["payload"]
            universe: Any = {"n_eligible": ip.get("n_eligible"), "eligible_symbols_sha256": ip.get("eligible_symbols_sha256")}
            scores = {str(k): fnum(v) for k, v in (ip.get("target_scores") or {}).items()}
            syms = [str(s) for s in (ip.get("target_symbols") or [])]
            ranking = [str(s) for s in ip["ranked_symbols"]] if ip.get("ranked_symbols") else list(syms)
            if ip.get("full_cross_section_scores"):
                scores = {str(k): fnum(v) for k, v in ip["full_cross_section_scores"].items()}
            if ip.get("eligible_symbols"):
                universe = sorted(str(s) for s in ip["eligible_symbols"])
        else:
            ip = payload
            universe = {"n_eligible": ip.get("n_eligible"), "eligible_symbols_sha256": ip.get("eligible_symbols_sha256")} if ip else None
            scores = {str(k): fnum(v) for k, v in ((ip or {}).get("target_scores") or {}).items()} if ip else {}
            syms = [str(s) for s in ((ip or {}).get("target_symbols") or [])] if ip else []
            ranking = list(syms)
        orders = ps.fetchall("SELECT * FROM orders WHERE account_id=? AND trading_date=? ORDER BY CASE side WHEN 'SELL' THEN 0 ELSE 1 END, order_id", (account_id, day))
        trades = ps.fetchall("SELECT * FROM trades WHERE account_id=? AND trading_date=? ORDER BY order_id, trade_id", (account_id, day))
        fee = {
            "commission": round(sum(fnum(t["commission"]) for t in trades), 2),
            "stamp_duty": round(sum(fnum(t["stamp_duty"]) for t in trades), 2),
            "transfer_fee": round(sum(fnum(t["transfer_fee"]) for t in trades), 2),
            "impact_cost": round(sum(fnum(t["impact_cost"]) for t in trades), 2),
            "slippage_cost": round(sum(fnum(t["slippage_cost"]) for t in trades), 2),
            "total": round(sum(fnum(t["total_cost"]) for t in trades), 2),
        }
        nav = nav_by_date.get(day)
        snap: dict[str, Any] = {}
        if nav and nav.get("snapshot_json"):
            try:
                snap = json.loads(nav["snapshot_json"])
            except Exception:  # noqa: BLE001
                snap = {}
        cash = round(fnum(snap.get("available_cash")) + fnum(snap.get("frozen_cash")) + fnum(snap.get("unsettled_cash")), 2) if snap else None
        positions = {p["symbol"]: int(p["total_quantity"]) for p in (snap.get("positions") or []) if int(p.get("total_quantity") or 0) > 0} if snap else None
        raw_level: dict[str, Any] = {"data_version": nav.get("data_version") if nav else None, "note": "raw data summary supplied by caller via data adapter" if data is None else ""}
        if data is not None:
            cache = getattr(data, "_parity_raw_cache", None)
            if cache is None:
                cache = {}
                data._parity_raw_cache = cache
            if day not in cache:
                d = dt.date.fromisoformat(day)
                bars = data.stock_day(d)
                closes = hashlib.sha256(",".join(f"{s}:{fnum(b.get('close')):.4f}" for s, b in sorted(bars.items())).encode()).hexdigest()[:16] if bars else None
                cache[day] = {"stock_bar_count": len(bars), "stock_close_hash": closes, "index_symbols": sorted(data.index_day(d).keys())}
            raw_level = cache[day]
        out[day] = {
            "L1_RAW_DATA": raw_level,
            "L2_UNIVERSE": universe,
            "L3_FACTOR_VALUES": scores,
            "L4_SIGNAL_RANKING": ranking,
            "L5_TARGET_HOLDINGS": targets,
            "L6_REBALANCE_ORDERS": [{"symbol": o["symbol"], "side": o["side"], "quantity": int(o["requested_quantity"])} for o in orders],
            "L7_FILLS": [{"symbol": t["symbol"], "side": t["side"], "quantity": int(t["quantity"]), "price": round(fnum(t["price"]), 4)} for t in trades],
            "L8_FEES": fee,
            "L9_CASH_POSITIONS": {"available_cash": round(fnum(snap.get("available_cash")), 2), "frozen_cash": round(fnum(snap.get("frozen_cash")), 2), "unsettled_cash": round(fnum(snap.get("unsettled_cash")), 2), "cash": cash, "positions": positions} if snap else None,
            "L10_NAV": {"nav": round(fnum(nav["nav"]), 6), "total_equity": round(fnum(nav["total_equity"]), 2)} if nav else None,
        }
    return out


def _parity_ctx(data: Any) -> dict[str, Any]:
    ctx = getattr(data, "_parity_ctx_cache", None)
    if ctx is not None:
        return ctx
    ctx = {}
    cal = data.calendar()
    ctx["calendar"] = cal
    ctx["div_by_day"] = {}
    try:
        df = data.frame("stock_dividends")
        if df.height:
            for r in df.to_dicts():
                ex = r.get("ex_date")
                if isinstance(ex, dt.date):
                    ctx["div_by_day"].setdefault(ex, []).append(r)
    except Exception:  # noqa: BLE001
        pass
    ctx["st_intervals"] = {}
    try:
        df = data.frame("st_status")
        if df.height:
            for r in df.to_dicts():
                sym = str(r.get("symbol"))
                sd, ed = r.get("start_date"), r.get("end_date")
                if isinstance(sd, dt.date):
                    ctx["st_intervals"].setdefault(sym, []).append((sd, ed if isinstance(ed, dt.date) else None))
    except Exception:  # noqa: BLE001
        pass
    ctx["list_dates"] = {}
    ctx["symbols_meta"] = {}
    try:
        df = data.frame("stock_list")
        if df.height:
            for r in df.to_dicts():
                sym = str(r.get("symbol"))
                ld = r.get("list_date")
                if isinstance(ld, dt.date):
                    ctx["list_dates"][sym] = ld
                ctx["symbols_meta"][sym] = r
    except Exception:  # noqa: BLE001
        pass
    ctx["susp_intervals"] = {}
    try:
        df = data.frame("suspensions")
        if df.height and "suspend_start" in df.columns:
            for r in df.to_dicts():
                sym = str(r.get("symbol"))
                ss, se, re_ = r.get("suspend_start"), r.get("suspend_end"), r.get("resume_date")
                if isinstance(ss, dt.date):
                    ctx["susp_intervals"].setdefault(sym, []).append((ss, se if isinstance(se, dt.date) else None, re_ if isinstance(re_, dt.date) else None))
    except Exception:  # noqa: BLE001
        pass
    data._parity_ctx_cache = ctx
    return ctx


def _ctx_dividends(ctx: dict[str, Any], day: dt.date) -> list[dict[str, Any]]:
    return ctx["div_by_day"].get(day, [])


def _ctx_st_true(ctx: dict[str, Any], day: dt.date, symbols: set[str]) -> set[str]:
    out = set()
    for sym in symbols:
        for sd, ed in ctx["st_intervals"].get(sym, []):
            if sd <= day and (ed is None or day <= ed):
                out.add(sym)
                break
    return out


def _ctx_listing_days(ctx: dict[str, Any], day: dt.date, symbols: set[str]) -> dict[str, int]:
    cal = ctx["calendar"]
    out: dict[str, int] = {}
    import bisect

    for sym in symbols:
        ld = ctx["list_dates"].get(sym)
        if ld is None:
            out[sym] = 999
            continue
        # count calendar days ld <= d <= day (matches MarketData _listing_days)
        lo = bisect.bisect_left(cal, ld)
        hi = bisect.bisect_right(cal, day)
        out[sym] = max(0, hi - lo)
    return out


def _ctx_suspended(ctx: dict[str, Any], day: dt.date, symbols: set[str]) -> set[str]:
    out = set()
    for sym in symbols:
        for ss, se, re_ in ctx["susp_intervals"].get(sym, []):
            if ss <= day:
                if se is not None and day <= se:
                    out.add(sym)
                    break
                if se is None and re_ is not None and day < re_:
                    out.add(sym)
                    break
                if se is None and re_ is None:
                    out.add(sym)
                    break
    return out


def _ctx_prev_close(data: Any, ctx: dict[str, Any], day: dt.date, symbols: set[str]) -> dict[str, float]:
    """Last available close strictly before ``day`` for each symbol (paper prior_stats semantics)."""
    out: dict[str, float] = {}
    remaining = set(symbols)
    cal = ctx["calendar"]
    idx = None
    try:
        idx = cal.index(day)
    except ValueError:
        idx = None
    lookback_days = [d for d in cal if d < day][-15:] if idx is not None else [day - dt.timedelta(days=k) for k in range(1, 16)]
    for d in reversed(lookback_days):
        if not remaining:
            break
        bars = data.stock_day(d, sorted(remaining))
        for s, b in bars.items():
            c = fnum(b.get("close"))
            if c > 0:
                out[s] = c
                remaining.discard(s)
    return out


class IndependentSignalBuilder:
    """Clean-room L1-L5 side recomputed from the raw loaded panel (not from paper payload values).

    The panel loader is shared raw-data infrastructure; universe eligibility, factor values,
    ranking/tie-break and target weights are implemented independently here:
    * eligibility rules replicated with explicit numpy logic;
    * factor formulas implemented directly on dense raw arrays (amount rolling mean, return
      volatility, reversal, rolling max, rolling OLS residual std, PIT float market cap,
      seeded random generator);
    * selection ranking and equal-weight construction implemented locally.
    """

    def __init__(self, store: Any, panel: Any):
        self.store = store
        self.panel = panel
        self.symbols = list(panel.symbols)
        self._elig_cache: dict[str, Any] = {}
        self._factor_cache: dict[tuple[str, str], Any] = {}
        self._dense_ready = False
        self._prepare_dense()
        self._strategies = None
        from quantlab.forward.observation import STRATEGIES

        self._strategies = {s["strategy_id"]: s for s in STRATEGIES}

    def _prepare_dense(self) -> None:
        import warnings

        import numpy as np

        p = self.panel
        self.valid = np.asarray(p.valid, dtype=bool)
        self.adj = np.asarray(p.adj_close, dtype=np.float64)
        self.raw_close = np.where(self.valid, np.asarray(p.close, dtype=np.float64), np.nan)
        self.amount = np.where(self.valid, np.asarray(p.amount, dtype=np.float64), np.nan)
        c = np.where(self.valid & np.isfinite(self.adj) & (self.adj > 0), self.adj, np.nan)
        self.c = c
        dr = np.full_like(c, np.nan)
        prev = np.full_like(c, np.nan)
        prev[1:] = c[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            dr = np.where((prev > 0) & np.isfinite(c), c / prev - 1.0, np.nan)
        self.dr = dr
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            mr = np.nanmean(dr, axis=1) if dr.size else np.full(dr.shape[0], np.nan)
        self.mr_matrix = np.repeat(mr[:, None], dr.shape[1], axis=1) if dr.ndim == 2 else mr
        self._dense_ready = True

    def eligibility(self, day: dt.date) -> dict[str, Any]:
        import bisect

        import numpy as np

        key = day.isoformat()
        if key in self._elig_cache:
            return self._elig_cache[key]
        p = self.panel
        r = p.date_row(day)
        if r is None:
            out = {"row": None, "mask": np.zeros(p.n_syms, dtype=bool), "symbols": [], "n_eligible": 0, "hash": None}
            self._elig_cache[key] = out
            return out
        cal_ord = [d.toordinal() for d in p.calendar]
        cal_arr = np.array(cal_ord, dtype=np.int64)
        BIG = 10**9
        listing_pos = np.array([bisect.bisect_left(cal_ord, int(x)) if int(x) < BIG else BIG for x in p.list_date_ord], dtype=np.int64)
        listed = (p.list_date_ord <= cal_ord[r]) & (p.list_date_ord < BIG)
        exec_ord = cal_arr[min(r + 1, p.n_days - 1)]
        delisted = p.delist_date_ord <= exec_ord
        mask = np.asarray(p.tradable[r], dtype=bool).copy() & listed & (~delisted)
        age = (r + 1) - listing_pos
        mask &= age >= 250
        st = np.asarray(p.st_legacy[r], dtype=bool).copy()
        if r + 1 < p.n_days:
            st |= np.asarray(p.st_legacy[r + 1], dtype=bool)
        mask &= ~st
        syms = sorted(self.symbols[i] for i in np.flatnonzero(mask))
        h = hashlib.sha256(",".join(syms).encode()).hexdigest()
        out = {"row": r, "mask": mask, "symbols": syms, "n_eligible": len(syms), "hash": h}
        self._elig_cache[key] = out
        return out

    def _rolling(self, arr: Any, r: int, w: int, min_obs: int, kind: str) -> Any:
        import numpy as np

        vals = arr[r - w + 1 : r + 1]
        cnt = np.isfinite(vals).sum(axis=0)
        out = np.full(arr.shape[1], np.nan, dtype=np.float64)
        ok = cnt >= min_obs
        if kind == "mean":
            with np.errstate(invalid="ignore"):
                out[ok] = np.nanmean(vals[:, ok], axis=0)
        elif kind == "std":
            with np.errstate(invalid="ignore", divide="ignore"):
                out[ok] = np.nanstd(vals[:, ok], axis=0, ddof=1)
        elif kind == "max":
            with np.errstate(invalid="ignore"):
                out[ok] = np.nanmax(vals[:, ok], axis=0)
        return out

    def _residual_std(self, r: int, w: int, min_obs: int, ddof: int = 1) -> Any:
        import numpy as np

        y = self.dr
        x = self.mr_matrix
        yw = y[r - w + 1 : r + 1]
        xw = x[r - w + 1 : r + 1]
        ok = np.isfinite(yw) & np.isfinite(xw)
        cnt = ok.sum(axis=0)
        n = np.maximum(cnt, 1)
        yz = np.where(ok, yw, 0.0)
        xz = np.where(ok, xw, 0.0)
        my = yz.sum(axis=0) / n
        mx = xz.sum(axis=0) / n
        dy = np.where(ok, yw - my, 0.0)
        dx = np.where(ok, xw - mx, 0.0)
        sxy = (dx * dy).sum(axis=0)
        sxx = (dx * dx).sum(axis=0)
        slope = np.where(sxx > 1e-18, sxy / np.where(sxx > 1e-18, sxx, 1.0), 0.0)
        intercept = my - slope * mx
        resid = np.where(ok, yw - (intercept + xw * slope), 0.0)
        sse = (resid ** 2).sum(axis=0)
        denom = cnt - 2 - ddof
        need = max(int(min_obs), 3)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where((cnt >= need) & (denom > 0), np.sqrt(np.maximum(sse / np.maximum(denom, 1), 0.0)), np.nan)

    def _float_market_cap(self, day: dt.date) -> Any:
        import numpy as np
        import polars as pl

        key = ("__float_cap__", day.isoformat())
        if key in self._factor_cache:
            return self._factor_cache[key]
        p = self.panel
        syms = self.symbols
        cur = pl.DataFrame({"symbol": syms, "date": [day] * len(syms)}).with_columns(pl.col("date").cast(pl.Date))
        fsd = p.reference.get("float_shares_daily")
        float_daily = np.full(len(syms), np.nan)
        if fsd is not None and isinstance(fsd, pl.DataFrame) and fsd.height and {"symbol", "date", "float_shares"} <= set(fsd.columns):
            f_df = (
                fsd.select(pl.col("symbol").cast(pl.String), pl.col("date").cast(pl.Date), pl.col("float_shares").cast(pl.Float64).alias("_float_daily"))
                .drop_nulls(["symbol", "date"]).filter(pl.col("_float_daily") > 0)
                .unique(subset=["symbol", "date"], keep="last").sort(["symbol", "date"])
            )
            j = cur.sort(["symbol", "date"]).join_asof(f_df, left_on="date", right_on="date", by="symbol", strategy="backward", check_sortedness=False)
            arr = j["_float_daily"].to_numpy()
            float_daily = np.where(np.isfinite(arr), arr, np.nan)
        sc = p.reference.get("share_capital")
        float_cn = np.full(len(syms), np.nan)
        if sc is not None and isinstance(sc, pl.DataFrame) and sc.height and {"symbol", "available_date", "float_shares"} <= set(sc.columns):
            cols = set(sc.columns)
            est = sc["is_estimated"].cast(pl.Boolean).fill_null(False) if "is_estimated" in cols else pl.lit(False)
            eff = sc["effective_date"].cast(pl.Date) if "effective_date" in cols else pl.lit(None, dtype=pl.Date)
            sc_df = (
                sc.select(pl.col("symbol").cast(pl.String), pl.col("available_date").cast(pl.Date).alias("_avail"),
                          pl.col("float_shares").cast(pl.Float64).alias("_float_cn"), est.alias("_is_est"), eff.alias("_eff"))
                .drop_nulls(["symbol", "_avail"]).filter(pl.col("_float_cn") > 0)
                .sort(["symbol", "_avail", "_is_est", "_eff", "_float_cn"], descending=[False, False, True, True, True], nulls_last=False)
                .unique(subset=["symbol", "_avail"], keep="last").sort(["symbol", "_avail"]).drop("_eff", "_is_est")
            )
            cur2 = pl.DataFrame({"symbol": syms, "date": [day] * len(syms)}).with_columns(pl.col("date").cast(pl.Date))
            j2 = cur2.sort(["symbol", "date"]).join_asof(sc_df, left_on="date", right_on="_avail", by="symbol", strategy="backward", check_sortedness=False)
            arr2 = j2["_float_cn"].to_numpy()
            float_cn = np.where(np.isfinite(arr2), arr2, np.nan)
        flt = np.where(np.isfinite(float_daily) & (float_daily > 0), float_daily, float_cn)
        close = self.raw_close[p.date_row(day)] if p.date_row(day) is not None else np.full(len(syms), np.nan)
        with np.errstate(invalid="ignore"):
            out = np.where(np.isfinite(close) & (close > 0) & np.isfinite(flt) & (flt > 0), close * flt, np.nan)
        # the frozen signal engine stores float_market_cap from the float32 factor panel; emulate
        # that storage precision so independent values are compared on the same numeric grid
        out = out.astype(np.float32).astype(np.float64)
        self._factor_cache[key] = out
        return out

    def factor_values(self, strategy_id: str, day: dt.date) -> Any:
        import numpy as np

        sdef = self._strategies[strategy_id]
        kind = sdef.get("kind")
        if kind in ("index", "theoretical_ew"):
            return None
        if kind == "random":
            return None
        key = (strategy_id, day.isoformat())
        if key in self._factor_cache:
            return self._factor_cache[key]
        r = self.panel.date_row(day)
        if r is None:
            return np.full(len(self.symbols), np.nan)
        sid = strategy_id
        if sid == "low_amount_top30" or sdef.get("builtin_factor") == "amount_mean_20":
            vals = self._rolling(self.amount, r, 20, 20, "mean")
        elif sid == "low_volatility_top30" or sdef.get("builtin_factor") == "volatility_20":
            vals = self._rolling(self.dr, r, 20, 20, "std")
        elif sid == "max_lottery_low_top30":
            vals = self._rolling(self.dr, r, 21, 21, "max")
        elif sid == "reversal20_negative_control" or sdef.get("builtin_factor") == "reversal_20":
            with np.errstate(divide="ignore", invalid="ignore"):
                prev = self.adj[r - 20] if r >= 20 else np.full(len(self.symbols), np.nan)
                cur = self.adj[r]
                vals = np.where(np.isfinite(prev) & (prev > 0) & np.isfinite(cur), -(cur / prev - 1.0), np.nan)
        elif sid == "ivol_proxy_top30":
            vals = self._residual_std(r, 21, 21, ddof=1)
        elif sid == "min_float_market_cap_top30" or sdef.get("builtin_factor") == "float_market_cap":
            vals = self._float_market_cap(day)
        else:
            raise ValueError(f"independent factor formula missing for strategy {strategy_id!r}")
        self._factor_cache[key] = vals
        return vals

    def targets(self, strategy_id: str, day: dt.date) -> dict[str, Any]:
        import numpy as np

        sdef = self._strategies[strategy_id]
        kind = sdef.get("kind")
        el = self.eligibility(day)
        idx = np.flatnonzero(el["mask"])
        n = int(sdef.get("top_n") or 0)
        if kind == "index":
            return {"ranking": [], "weights": {}, "scores": {}, "universe": {"n_eligible": el["n_eligible"], "eligible_symbols_sha256": el["hash"]}, "eligible_symbols": el["symbols"]}
        if kind == "theoretical_ew":
            chosen = idx
            w = 1.0 / max(len(chosen), 1)
            ranking = [self.symbols[i] for i in chosen]
            weights = {self.symbols[i]: w for i in chosen}
            scores = {self.symbols[i]: 1.0 for i in chosen}
            return {"ranking": ranking, "weights": weights, "scores": scores, "universe": {"n_eligible": el["n_eligible"], "eligible_symbols_sha256": el["hash"]}, "eligible_symbols": el["symbols"]}
        if kind == "random":
            seed = int(sdef.get("random_seed", 20260101))
            ss = np.random.SeedSequence([seed & 0xFFFFFFFF, int(day.toordinal())])
            rng = np.random.Generator(np.random.PCG64(ss))
            perm = rng.permutation(len(idx))
            chosen = idx[perm[: min(n, len(idx))]]
            w = 1.0 / max(len(chosen), 1)
            ranking = [self.symbols[i] for i in chosen]
            weights = {self.symbols[i]: w for i in chosen}
            scores = {self.symbols[i]: float(perm[j]) for j, i in enumerate(chosen)}
            return {"ranking": ranking, "weights": weights, "scores": scores, "universe": {"n_eligible": el["n_eligible"], "eligible_symbols_sha256": el["hash"]}, "eligible_symbols": el["symbols"]}
        vals = self.factor_values(strategy_id, day)
        if vals is None:
            return {"ranking": [], "weights": {}, "scores": {}, "universe": {"n_eligible": el["n_eligible"], "eligible_symbols_sha256": el["hash"]}, "eligible_symbols": el["symbols"]}
        v_el = vals[idx]
        ok = np.isfinite(v_el)
        cand = idx[ok]
        if cand.size == 0:
            return {"ranking": [], "weights": {}, "scores": {}, "universe": {"n_eligible": el["n_eligible"], "eligible_symbols_sha256": el["hash"]}, "eligible_symbols": el["symbols"]}
        desc = str(sdef.get("direction", "ascending")).lower() == "descending"
        # deterministic tie-break by symbol lexicographic
        cand_sorted = np.array(sorted(cand, key=lambda i: self.symbols[int(i)]), dtype=np.int64)
        vals_sorted = vals[cand_sorted]
        order = np.argsort(-vals_sorted if desc else vals_sorted, kind="mergesort")
        chosen = cand_sorted[order[: min(n, len(order))]] if n > 0 else cand_sorted
        w = 1.0 / max(len(chosen), 1)
        ranking = [self.symbols[i] for i in chosen]
        weights = {self.symbols[i]: w for i in chosen}
        scores = {self.symbols[i]: float(vals[i]) for i in chosen}
        return {"ranking": ranking, "weights": weights, "scores": scores, "universe": {"n_eligible": el["n_eligible"], "eligible_symbols_sha256": el["hash"]}, "eligible_symbols": el["symbols"]}


def independent_raw_level(data: Any, day: dt.date) -> dict[str, Any]:
    """Independent L1 raw-data summary derived directly from the raw warehouse bars (not from paper payloads)."""
    bars = data.stock_day(day)
    closes = hashlib.sha256(",".join(f"{s}:{fnum(b.get('close')):.4f}" for s, b in sorted(bars.items())).encode()).hexdigest()[:16] if bars else None
    return {"stock_bar_count": len(bars), "stock_close_hash": closes, "index_symbols": sorted(data.index_day(day).keys())}


def reference_levels_from_paper(
    ps: PaperStore, account_id: str, data: Any, *, broker_config: Any = None, slippage_bps: float | None = None,
    commission_rate: float | None = None, min_commission: float | None = None, delisted_haircut: float | None = None,
) -> dict[str, dict[str, Any]]:
    """Independent reference side for Experiment A (fixed signals -> pure execution/accounting parity).

    Signals L1-L5 are shared (fixed).  L6 order sizing, L7 fills, L8 fees, L9
    cash/positions and L10 NAV are computed by the independent reference
    implementation in ``quantlab.operations.reference`` from the same frozen
    target weights and the same market data (including deferred/partial order
    retry, ex-rights/ST/listing-day limit rules, dividends/bonus and delisting).
    """
    acc = ps.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if acc is None:
        raise KeyError(f"account {account_id} not found")
    strategy_id = acc["strategy_id"]
    preds = _prediction_rows(ps, strategy_id)
    actual = paper_levels(ps, account_id, data=data)
    days = sorted(actual)
    cfg = broker_config
    slip = slippage_bps if slippage_bps is not None else (float(getattr(cfg, "slippage_bps", 5.0)) if cfg is not None else 5.0)
    comm_rate = commission_rate if commission_rate is not None else (float(getattr(cfg, "commission_rate", 0.0003)) if cfg is not None else 0.0003)
    min_comm = min_commission if min_commission is not None else (float(getattr(cfg, "min_commission", 5.0)) if cfg is not None else 5.0)
    haircut = delisted_haircut if delisted_haircut is not None else (float(getattr(cfg, "delisted_haircut", 0.0)) if cfg is not None else 0.0)
    ex = ReferenceExecutor(initial_capital=fnum(acc["initial_capital"], 1_000_000.0), slippage_bps=slip, commission_rate=comm_rate, min_commission=min_comm, delisted_haircut=haircut)
    prev_equity = fnum(acc["initial_capital"], 1_000_000.0)
    last_target_hash: str | None = None
    out: dict[str, dict[str, Any]] = {}
    ctx = _parity_ctx(data)
    delist_map = data.delistings_map() if hasattr(data, "delistings_map") else {}
    for day_s in days:
        day = dt.date.fromisoformat(day_s)
        ex.start_day(day)
        # corporate actions before order generation (matches paper step 5 ordering)
        dividends = _ctx_dividends(ctx, day)
        if dividends:
            ex.apply_dividends(day, dividends)
        targets, payload, on_day = _targets_for_day(preds, day_s)
        ref_orders: list[dict[str, Any]] = []
        if on_day is not None and targets:
            ex.cancel_pending()  # paper step6 cancels open orders when a new prediction is applied
            target_hash = hashlib.sha256(json.dumps({k: float(v) for k, v in targets.items() if float(v) > 0}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            if target_hash != last_target_hash:
                sig_day = dt.date.fromisoformat(str(on_day["row"]["signal_date"])[:10])
                syms = sorted(set(targets) | set(ex.positions))
                bars_ref = data.stock_day(sig_day, syms)
                prices = {s: fnum(b.get("close")) for s, b in bars_ref.items() if fnum(b.get("close")) > 0}
                fallback = {s: float(ex.last_valid_price.get(s) or ex.last_price.get(s) or 0.0) for s in ex.positions}
                planned = ref_size_orders(targets=targets, positions=dict(ex.positions), prices=prices, equity=prev_equity, fallback_prices=fallback)
                ref_orders = planned
                last_target_hash = target_hash
        bars = data.stock_day(day)
        order_syms = {o["symbol"] for o in ref_orders} | {p["symbol"] for p in ex.pending}
        suspended = _ctx_suspended(ctx, day, order_syms)
        delisted = set()
        for s in list(ex.positions):
            info = delist_map.get(s)
            dd = info.get("delist_date") if info else None
            if dd:
                dd_d = dd if isinstance(dd, dt.date) else dt.date.fromisoformat(str(dd)[:10])
                if day >= dd_d:
                    delisted.add(s)
        prev_close = _ctx_prev_close(data, ctx, day, order_syms)
        st_true = _ctx_st_true(ctx, day, order_syms)
        listing_days = _ctx_listing_days(ctx, day, order_syms)
        ex_rights: dict[str, dict[str, float]] = {}
        for dv in dividends:
            sym = str(dv.get("symbol"))
            if sym in order_syms:
                ex_rights[sym] = {
                    "cash": fnum(dv.get("cash_dividend_per_share")),
                    "bonus": fnum(dv.get("bonus_shares_per_share")),
                    "transfer": fnum(dv.get("transfer_shares_per_share")),
                }
        res = ex.execute_day(
            day, ref_orders, bars, suspended=suspended, delisted=delisted, prev_close=prev_close,
            st_true=st_true, listing_days=listing_days, ex_rights=ex_rights,
        )
        # delisting settlement after trading, before mark-to-market (matches paper step 10)
        if delisted:
            ex.settle_delistings(day, delisted)
        snap = ex.mark_to_market(day, bars)
        prev_equity = snap["total_equity"]
        base = actual[day_s]
        out[day_s] = {
            "L1_RAW_DATA": base["L1_RAW_DATA"],
            "L2_UNIVERSE": base["L2_UNIVERSE"],
            "L3_FACTOR_VALUES": base["L3_FACTOR_VALUES"],
            "L4_SIGNAL_RANKING": base["L4_SIGNAL_RANKING"],
            "L5_TARGET_HOLDINGS": base["L5_TARGET_HOLDINGS"],
            "L6_REBALANCE_ORDERS": [{"symbol": o["symbol"], "side": o["side"], "quantity": int(o["quantity"])} for o in ref_orders],
            "L7_FILLS": [{"symbol": f["symbol"], "side": f["side"], "quantity": int(f["quantity"]), "price": round(float(f["price"]), 4)} for f in res["fills"]],
            "L8_FEES": {k: round(float(v), 2) for k, v in res["fees"].items()},
            "L9_CASH_POSITIONS": {
                "available_cash": round(snap["cash"], 2), "frozen_cash": 0.0, "unsettled_cash": 0.0,
                "cash": round(snap["cash"], 2), "positions": snap["positions"],
            },
            "L10_NAV": {"nav": round(snap["nav"], 6), "total_equity": round(snap["total_equity"], 2)},
            "_reference_rejections": res["rejections"],
        }
    return out


# --------------------------------------------------------------------------- experiments
def experiment_a(ps: PaperStore, account_id: str, data: Any, *, broker_config: Any = None) -> dict[str, Any]:
    """Experiment A: fixed signals; compare shared paper execution vs independent reference implementation."""
    actual = paper_levels(ps, account_id, data=data)
    expected = reference_levels_from_paper(ps, account_id, data, broker_config=broker_config)
    # L1-L5 are shared by construction; comparison starts from L6 (execution/accounting parity)
    return compare_sides(expected, actual, left_label="reference_execution", right_label="paper_execution", metadata={"experiment": "A_fixed_signals", "account_id": account_id})


def experiment_a_multi(ps: PaperStore, data: Any, account_ids: list[str], *, broker_config: Any = None) -> dict[str, Any]:
    """Run Experiment A for multiple accounts sharing one prepared MarketData."""
    per: dict[str, Any] = {}
    for aid in account_ids:
        res = experiment_a(ps, aid, data, broker_config=broker_config)
        per[aid] = res
    return {
        "schema": "quantlab.execution_parity_multi.v1",
        "accounts": {
            aid: {
                "overall_identical": r["overall_identical"], "dates_compared": r["dates_compared"],
                "n_days_identical": r["n_days_identical"], "n_days_divergent": r["n_days_divergent"],
                "parity_ratio": r["parity_ratio"], "first_divergence_date": r["first_divergence_date"],
                "first_divergence_stage": r["first_divergence_stage"], "root_cause_counts": r["root_cause_counts"],
                "first_divergence": r["first_divergence"],
                "stage_summary": r["stage_summary"],
            }
            for aid, r in per.items()
        },
        "results": per,
    }


def construct_targets_shared(factor_values: dict[str, float], eligible: list[str], top_n: int, weight_mode: str = "equal") -> dict[str, float]:
    """Production-style target construction from fixed factor values and universe."""
    pool = [s for s in eligible if s in factor_values]
    ranked = sorted(pool, key=lambda s: (-float(factor_values[s]), s))
    selected = ranked[:top_n]
    if not selected:
        return {}
    if weight_mode == "equal":
        w = 1.0 / len(selected)
        return {s: w for s in selected}
    total = sum(float(factor_values[s]) for s in selected)
    return {s: (float(factor_values[s]) / total if total else 0.0) for s in selected}


def construct_targets_reference(factor_values: dict[str, float], eligible: list[str], top_n: int, weight_mode: str = "equal") -> dict[str, float]:
    """Independent target construction implementation for Experiment B cross-check."""
    pairs = []
    for s in sorted(set(eligible)):
        if s in factor_values:
            pairs.append((float(factor_values[s]), s))
    # stable descending by value, ascending symbol tie-break
    pairs.sort(key=lambda t: (-t[0], t[1]))
    chosen = [sym for _, sym in pairs[: max(0, int(top_n))]]
    out: dict[str, float] = {}
    if not chosen:
        return out
    if weight_mode == "equal":
        base = 1.0 / len(chosen)
        for i, sym in enumerate(chosen):
            out[sym] = base if i < len(chosen) - 1 else max(0.0, 1.0 - base * (len(chosen) - 1))
        return out
    tot = 0.0
    for sym in chosen:
        tot += float(factor_values[sym])
    for sym in chosen:
        out[sym] = float(factor_values[sym]) / tot if tot != 0 else 0.0
    return out


def experiment_b(days: dict[str, dict[str, Any]], *, top_n: int = 3, weight_mode: str = "equal") -> dict[str, Any]:
    """Experiment B: fixed factor values + universe; independent portfolio construction."""
    left: dict[str, dict[str, Any]] = {}
    right: dict[str, dict[str, Any]] = {}
    for day, d in sorted(days.items()):
        universe = d.get("universe") or sorted((d.get("factor_values") or {}).keys())
        fv = d.get("factor_values") or {}
        lt = construct_targets_shared(fv, universe, top_n, weight_mode)
        rt = construct_targets_reference(fv, universe, top_n, weight_mode)
        ranking_l = sorted(lt, key=lambda s: (-fv.get(s, 0.0), s))
        ranking_r = sorted(rt, key=lambda s: (-fv.get(s, 0.0), s))
        left[day] = {**d.get("base_levels", {}), "L4_SIGNAL_RANKING": ranking_l, "L5_TARGET_HOLDINGS": lt}
        right[day] = {**d.get("base_levels", {}), "L4_SIGNAL_RANKING": ranking_r, "L5_TARGET_HOLDINGS": rt}
    return compare_sides(left, right, left_label="portfolio_construction_shared", right_label="portfolio_construction_reference", metadata={"experiment": "B_fixed_factor_universe", "top_n": top_n, "weight_mode": weight_mode})


def reference_levels_independent(
    ps: PaperStore, account_id: str, data: Any, builder: IndependentSignalBuilder,
    *, broker_config: Any = None, slippage_bps: float | None = None,
    commission_rate: float | None = None, min_commission: float | None = None, delisted_haircut: float | None = None,
) -> dict[str, dict[str, Any]]:
    """Full clean-room side: L1-L5 recomputed from raw panel; L6-L10 simulated by ReferenceExecutor."""
    acc = ps.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if acc is None:
        raise KeyError(f"account {account_id} not found")
    strategy_id = acc["strategy_id"]
    preds = _prediction_rows(ps, strategy_id)
    preds_by_target: dict[str, dict[str, Any]] = {}
    for pr in preds:
        td = str(pr["row"]["target_execution_date"])[:10]
        if td not in preds_by_target:
            preds_by_target[td] = pr
    actual = paper_levels(ps, account_id, data=data)
    days = sorted(actual)
    cfg = broker_config
    slip = slippage_bps if slippage_bps is not None else (float(getattr(cfg, "slippage_bps", 5.0)) if cfg is not None else 5.0)
    comm_rate = commission_rate if commission_rate is not None else (float(getattr(cfg, "commission_rate", 0.0003)) if cfg is not None else 0.0003)
    min_comm = min_commission if min_commission is not None else (float(getattr(cfg, "min_commission", 5.0)) if cfg is not None else 5.0)
    haircut = delisted_haircut if delisted_haircut is not None else (float(getattr(cfg, "delisted_haircut", 0.0)) if cfg is not None else 0.0)
    ex = ReferenceExecutor(initial_capital=fnum(acc["initial_capital"], 1_000_000.0), slippage_bps=slip, commission_rate=comm_rate, min_commission=min_comm, delisted_haircut=haircut)
    prev_equity = fnum(acc["initial_capital"], 1_000_000.0)
    last_target_hash: str | None = None
    out: dict[str, dict[str, Any]] = {}
    ctx = _parity_ctx(data)
    delist_map = data.delistings_map() if hasattr(data, "delistings_map") else {}
    carried: dict[str, Any] = {"L2_UNIVERSE": None, "L3_FACTOR_VALUES": {}, "L4_SIGNAL_RANKING": [], "L5_TARGET_HOLDINGS": {}}
    for day_s in days:
        day = dt.date.fromisoformat(day_s)
        ex.start_day(day)
        dividends = _ctx_dividends(ctx, day)
        if dividends:
            ex.apply_dividends(day, dividends)
        new_pred_day = day_s in preds_by_target
        ref_orders: list[dict[str, Any]] = []
        if new_pred_day:
            pr = preds_by_target[day_s]
            sig_day = dt.date.fromisoformat(str(pr["row"]["signal_date"])[:10])
            tres = builder.targets(strategy_id, sig_day)
            carried = {
                "L2_UNIVERSE": tres["universe"],
                "L3_FACTOR_VALUES": tres["scores"],
                "L4_SIGNAL_RANKING": tres["ranking"],
                "L5_TARGET_HOLDINGS": tres["weights"],
            }
            targets = tres["weights"]
            if targets:
                ex.cancel_pending()
                target_hash = hashlib.sha256(json.dumps({k: float(v) for k, v in targets.items() if float(v) > 0}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                if target_hash != last_target_hash:
                    syms = sorted(set(targets) | set(ex.positions))
                    bars_ref = data.stock_day(sig_day, syms)
                    prices = {s: fnum(b.get("close")) for s, b in bars_ref.items() if fnum(b.get("close")) > 0}
                    fallback = {s: float(ex.last_valid_price.get(s) or ex.last_price.get(s) or 0.0) for s in ex.positions}
                    ref_orders = ref_size_orders(targets=targets, positions=dict(ex.positions), prices=prices, equity=prev_equity, fallback_prices=fallback)
                    last_target_hash = target_hash
        targets = carried["L5_TARGET_HOLDINGS"]
        bars = data.stock_day(day)
        order_syms = {o["symbol"] for o in ref_orders} | {p["symbol"] for p in ex.pending}
        suspended = _ctx_suspended(ctx, day, order_syms)
        delisted = set()
        for s in list(ex.positions):
            info = delist_map.get(s)
            dd = info.get("delist_date") if info else None
            if dd:
                dd_d = dd if isinstance(dd, dt.date) else dt.date.fromisoformat(str(dd)[:10])
                if day >= dd_d:
                    delisted.add(s)
        prev_close = _ctx_prev_close(data, ctx, day, order_syms)
        st_true = _ctx_st_true(ctx, day, order_syms)
        listing_days = _ctx_listing_days(ctx, day, order_syms)
        ex_rights: dict[str, dict[str, float]] = {}
        for dv in dividends:
            sym = str(dv.get("symbol"))
            if sym in order_syms:
                ex_rights[sym] = {"cash": fnum(dv.get("cash_dividend_per_share")), "bonus": fnum(dv.get("bonus_shares_per_share")), "transfer": fnum(dv.get("transfer_shares_per_share"))}
        res = ex.execute_day(
            day, ref_orders, bars, suspended=suspended, delisted=delisted, prev_close=prev_close,
            st_true=st_true, listing_days=listing_days, ex_rights=ex_rights,
        )
        if delisted:
            ex.settle_delistings(day, delisted)
        snap = ex.mark_to_market(day, bars)
        prev_equity = snap["total_equity"]
        out[day_s] = {
            "L1_RAW_DATA": independent_raw_level(data, day),
            "L2_UNIVERSE": carried["L2_UNIVERSE"],
            "L3_FACTOR_VALUES": carried["L3_FACTOR_VALUES"],
            "L4_SIGNAL_RANKING": carried["L4_SIGNAL_RANKING"],
            "L5_TARGET_HOLDINGS": targets,
            "L6_REBALANCE_ORDERS": [{"symbol": o["symbol"], "side": o["side"], "quantity": int(o["quantity"])} for o in ref_orders],
            "L7_FILLS": [{"symbol": f["symbol"], "side": f["side"], "quantity": int(f["quantity"]), "price": round(float(f["price"]), 4)} for f in res["fills"]],
            "L8_FEES": {k: round(float(v), 2) for k, v in res["fees"].items()},
            "L9_CASH_POSITIONS": {"available_cash": round(snap["cash"], 2), "frozen_cash": 0.0, "unsettled_cash": 0.0, "cash": round(snap["cash"], 2), "positions": snap["positions"]},
            "L10_NAV": {"nav": round(snap["nav"], 6), "total_equity": round(snap["total_equity"], 2)},
            "_reference_rejections": res["rejections"],
        }
    return out


def build_independent_builder(store: Any, ps: PaperStore, *, account_ids: list[str] | None = None):
    """Load one raw research panel covering the account(s) prediction/nav window and return IndependentSignalBuilder."""
    from quantlab.experiments.low_liquidity_research import load_research_panel

    rows = ps.fetchall("SELECT strategy_id, signal_date, target_execution_date FROM paper_predictions")
    dates = []
    for r in rows:
        for k in ("signal_date", "target_execution_date"):
            if r.get(k):
                dates.append(dt.date.fromisoformat(str(r[k])[:10]))
    nav = ps.fetchall("SELECT DISTINCT trading_date FROM nav_history")
    dates += [dt.date.fromisoformat(str(r["trading_date"])[:10]) for r in nav if r.get("trading_date")]
    if not dates:
        raise ValueError("no predictions/nav dates in paper DB for independent signal panel")
    start = min(dates)
    end = max(dates)
    op = Path(store.settings.artifacts_dir) / "research" / "phase3_5" / "remediation" / "float_shares_remediated.parquet"
    overlay = None
    if op.exists():
        import polars as pl

        overlay = pl.read_parquet(op)
    panel = load_research_panel(store, start_date=start, end_date=end, warmup_calendar_days=400, label_buffer_days=20, float_shares_overlay=overlay)
    return IndependentSignalBuilder(store, panel)


def experiment_c(store: Any, ps: PaperStore, account_id: str, data: Any, *, builder: Any = None, broker_config: Any = None) -> dict[str, Any]:
    """Experiment C: full end-to-end from raw data (independent L1-L5 + independent execution L6-L10)."""
    b = builder if builder is not None else build_independent_builder(store, ps)
    expected = reference_levels_independent(ps, account_id, data, b, broker_config=broker_config)
    actual = paper_levels(ps, account_id, data=data)
    res = compare_sides(expected, actual, left_label="independent_raw_signal_reference", right_label="paper_actual", metadata={"experiment": "C_full_end_to_end", "account_id": account_id})
    res["metadata"]["first_divergence_from_raw_data"] = {"stage": res["first_divergence_stage"], "date": res["first_divergence_date"]}
    res["metadata"]["independent_levels"] = ["L1_RAW_DATA", "L2_UNIVERSE", "L3_FACTOR_VALUES", "L4_SIGNAL_RANKING", "L5_TARGET_HOLDINGS", "L6_REBALANCE_ORDERS", "L7_FILLS", "L8_FEES", "L9_CASH_POSITIONS", "L10_NAV"]
    return res


# --------------------------------------------------------------------------- explain / report
def explain_parity(result: dict[str, Any], *, date: str | None = None, stage: str | None = None) -> dict[str, Any]:
    rows = result.get("per_day", [])
    if date:
        rows = [r for r in rows if r["date"] == date]
    if stage:
        rows = [r for r in rows if r.get("first_divergence_stage") == stage]
    out_rows = []
    for r in rows[:50]:
        if r.get("identical"):
            out_rows.append({"date": r["date"], "identical": True, "root_cause": "none"})
            continue
        fc = r.get("levels", {}).get(r.get("first_divergence_stage"), {}) if r.get("levels") else {}
        out_rows.append({
            "date": r["date"], "identical": False,
            "first_divergence_stage": r.get("first_divergence_stage"),
            "affected_symbols": r.get("affected_symbols", []),
            "expected_value": r.get("expected_value"), "actual_value": r.get("actual_value"),
            "abs_difference": r.get("abs_difference"), "relative_difference": r.get("relative_difference"),
            "root_cause": r.get("root_cause"),
            "root_cause_category": (r.get("root_cause_detail") or {}).get("category"),
            "downstream_impact": r.get("downstream_impact_summary"),
            "stage_detail": fc.get("detail") if isinstance(fc, dict) else None,
        })
    return {
        "schema": "quantlab.execution_parity_explain.v1",
        "overall_identical": result.get("overall_identical"),
        "first_divergence_date": result.get("first_divergence_date"),
        "first_divergence_stage": result.get("first_divergence_stage"),
        "root_cause_counts": result.get("root_cause_counts", {}),
        "root_cause_taxonomy": {k: v[1] for k, v in ROOT_CAUSE_TAXONOMY.items()},
        "rows": out_rows,
        "note": "explanation is derived from stage-level evidence in the parity result; protocol differences are recorded, never silently normalised",
    }


def parity_report_markdown(result: dict[str, Any]) -> str:
    md = [
        "# Execution Parity Report",
        "",
        f"- Generated: {result.get('generated_at')}",
        f"- Left (expected): {result.get('left_label')} | Right (actual): {result.get('right_label')}",
        f"- Dates compared: {result.get('dates_compared')} | identical days: {result.get('n_days_identical')} | divergent days: {result.get('n_days_divergent')} | parity ratio: {result.get('parity_ratio'):.4f}",
        f"- First divergence: date={result.get('first_divergence_date')} stage={result.get('first_divergence_stage')}",
        f"- Overall identical: {result.get('overall_identical')}",
        f"- Tolerances: {json.dumps(result.get('tolerances'), sort_keys=True)}",
        "",
        "## Stage summary (L1..L10)",
        "",
        "| stage | days equal | days divergent | first divergence date | affected symbols |",
        "|---|---|---|---|---|",
    ]
    for s in STAGES:
        ss = result.get("stage_summary", {}).get(s, {})
        md.append(f"| {s} | {ss.get('n_days_equal', 0)} | {ss.get('n_days_divergent', 0)} | {ss.get('first_divergence_date')} | {ss.get('n_affected_symbols', 0)} |")
    md += ["", "## Divergent days (first 50)", ""]
    div = [r for r in result.get("per_day", []) if not r.get("identical")]
    if not div:
        md.append("No divergence: every level matched within tolerance on every compared trading day.")
    else:
        md += ["| date | first stage | affected symbols | expected | actual | abs diff | rel diff | root cause | downstream |", "|---|---|---|---|---|---|---|---|---|"]
        for r in div[:50]:
            md.append(f"| {r['date']} | {r.get('first_divergence_stage')} | {', '.join(r.get('affected_symbols', [])[:5])} | {str(r.get('expected_value'))[:40]} | {str(r.get('actual_value'))[:40]} | {r.get('abs_difference')} | {r.get('relative_difference')} | {str(r.get('root_cause'))[:80]} | {r.get('downstream_impact_summary')} |")
    return "\n".join(md) + "\n"


def save_parity_result(result: dict[str, Any], out_path: Path | str) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(p, json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    return p


def write_parity_report(result: dict[str, Any], out_dir: Path | str) -> dict[str, str]:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    jp = save_parity_result(result, d / "parity_result.json")
    mp = d / "parity_report.md"
    atomic_write_text(mp, parity_report_markdown(result))
    return {"json": str(jp), "markdown": str(mp)}


def compare_snapshot_files(left_path: Path | str, right_path: Path | str, *, tolerances: dict[str, float] | None = None) -> dict[str, Any]:
    left = json.loads(Path(left_path).read_text(encoding="utf-8"))
    right = json.loads(Path(right_path).read_text(encoding="utf-8"))
    return compare_sides(left, right, left_label=str(left_path), right_label=str(right_path), tolerances=tolerances)


# --------------------------------------------------------------------------- known-gap analysis helper
def analyze_phase7_60d_gap(paper_db: str | Path, *, account_id: str = "P001", comparison_json: str | Path | None = None) -> dict[str, Any]:
    """Evidence probe for the known Phase 7 60d low-amount paper-vs-backtest gap (read-only).

    Queries the paper replay DB (mode=ro) for the actual paper metrics and, if
    the Phase 7 comparison JSON is supplied, aligns each documented
    "legitimate difference" with the parity stage it first affects.
    """
    con = sqlite3.connect(f"file:{paper_db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        trades = [dict(r) for r in con.execute("SELECT * FROM trades WHERE account_id=?", (account_id,)).fetchall()]
        orders = [dict(r) for r in con.execute("SELECT * FROM orders WHERE account_id=?", (account_id,)).fetchall()]
        last_nav = con.execute("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date DESC LIMIT 1", (account_id,)).fetchone()
        last_nav = dict(last_nav) if last_nav else None
        led = con.execute("SELECT event_type, COUNT(*) c, SUM(CAST(amount AS REAL)) s FROM ledger WHERE account_id=? GROUP BY event_type", (account_id,)).fetchall()
        ledger_summary = {r["event_type"]: {"count": r["c"], "amount_sum": round(r["s"] or 0.0, 2)} for r in led}
    finally:
        con.close()
    paper = {
        "n_trades": len(trades),
        "n_orders": len(orders),
        "fees_total": round(sum(fnum(t["total_cost"]) for t in trades), 2),
        "last_nav": round(fnum(last_nav["nav"]), 6) if last_nav else None,
        "last_equity": round(fnum(last_nav["total_equity"]), 2) if last_nav else None,
        "ledger": ledger_summary,
    }
    mapping = {
        "factor/window-mode boundary selection": "L3_FACTOR_VALUES",
        "order sizing/sequence + partial/carry rules": "L6_REBALANCE_ORDERS",
        "Decimal cent rounding": "L8_FEES",
        "dividend reconciliation vs adj-factor": "L9_CASH_POSITIONS",
        "no-churn identical targets": "L6_REBALANCE_ORDERS",
        "rejection policy": "L7_FILLS",
    }
    causes = []
    engine = None
    if comparison_json and Path(comparison_json).exists():
        comp = json.loads(Path(comparison_json).read_text(encoding="utf-8"))
        engine = comp
        for key in ("differences", "legitimate_differences", "notes", "summary"):
            val = comp.get(key)
            if isinstance(val, list):
                for item in val:
                    txt = str(item)
                    stage = next((st for pat, st in mapping.items() if pat.split("/")[0].lower() in txt.lower() or pat.lower() in txt.lower()), None)
                    causes.append({"item": txt[:300], "first_affected_stage": stage, "source": key})
            elif isinstance(val, dict):
                for k, v in val.items():
                    txt = f"{k}: {v}"
                    stage = next((st for pat, st in mapping.items() if pat.split("/")[0].lower() in txt.lower() or pat.lower() in txt.lower()), None)
                    causes.append({"item": txt[:300], "first_affected_stage": stage, "source": key})
    return {
        "schema": "quantlab.phase7_60d_gap_analysis.v1",
        "account_id": account_id,
        "paper_metrics": paper,
        "engine_comparison_present": engine is not None,
        "documented_root_causes": causes,
        "stage_mapping": mapping,
        "note": "read-only analysis; never mutates the paper DB or engine artifacts",
    }
