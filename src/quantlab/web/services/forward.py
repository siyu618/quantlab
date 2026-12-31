"""Forward observation validation service (read-only forward.sqlite).

Signal observations are strictly separated from continuous paper accounts and
from HISTORICAL_REPLAY records.  Pending returns are null; legacy
INSUFFICIENT_DATA evaluations are never counted as valid realized returns.
"""

from __future__ import annotations

from typing import Any

from quantlab.operations.runtime_export import _valid_return_value, count_forward_outcomes
from quantlab.web.config import clean_number, parse_json_obj
from quantlab.web.serializers.common import (
    envelope,
    page_meta,
    paginate,
    sanitize_deep,
    sanitize_text,
    sort_items,
)
from quantlab.web.sqlite_ro import connect_ro

SOURCE = "forward.sqlite (read-only forward observation ledger)"


def _layer_for(ctx: Any) -> str:
    return "FORWARD_OBSERVATION"


def _open(ctx: Any):
    path = ctx.mode_ctx.forward_db
    if not path.exists():
        return None
    con = connect_ro(path)
    import contextlib

    with contextlib.suppress(Exception):
        con.execute("BEGIN")
    return con


def _load(con: Any) -> dict[str, Any]:
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    obs = [dict(r) for r in con.execute("SELECT * FROM observations ORDER BY signal_date, strategy_id, observation_id").fetchall()] if "observations" in tables else []
    evals = [dict(r) for r in con.execute("SELECT * FROM evaluations").fetchall()] if "evaluations" in tables else []
    attempts = [dict(r) for r in con.execute("SELECT * FROM evaluation_attempts ORDER BY created_at").fetchall()] if "evaluation_attempts" in tables else []
    strategies = [dict(r) for r in con.execute("SELECT * FROM strategies ORDER BY strategy_id").fetchall()] if "strategies" in tables else []
    events = [dict(r) for r in con.execute("SELECT * FROM events ORDER BY ts, id").fetchall()] if "events" in tables else []
    confirmations = [dict(r) for r in con.execute("SELECT * FROM publication_confirmations").fetchall()] if "publication_confirmations" in tables else []
    return {"obs": obs, "evals": evals, "attempts": attempts, "strategies": strategies, "events": events, "confirmations": confirmations}


def _proof_grade(o: dict[str, Any], conf: dict[str, Any] | None) -> str:
    if o.get("provenance") == "INVALID" or o.get("lifecycle_status") == "INVALID":
        return "INVALID"
    if conf and conf.get("confirmed") and conf.get("proof_level") == "V3_PERSISTENCE_CONFIRMED":
        return "PERSISTENCE_CONFIRMED_V3"
    if o.get("computed_at"):
        return "LEGACY_V2"
    if o.get("persistence_confirmed_at") or o.get("committed_at"):
        return "LEGACY_V2"
    return "LEGACY_V1"


def _latest_attempt_map(attempts: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for a in sorted(attempts, key=lambda x: str(x.get("created_at") or x.get("attempted_at") or "")):
        out[str(a["observation_id"])] = a
    return out


def _evaluation_map(evals: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for e in evals:
        out.setdefault(str(e["observation_id"]), []).append(e)
    return out


def _last_eval_state(o: dict[str, Any], evs: list[dict[str, Any]], attempt: dict[str, Any] | None) -> tuple[str | None, float | None, str | None, str | None]:
    """Return (state, realized_return, evaluated_at, status_detail).

    Falls back to the observation ``lifecycle_status`` when no evaluation attempt
    or legacy evaluation row exists yet (so pending/waiting/failed/insufficient
    observations report a consistent state instead of null).
    """
    if attempt is not None and attempt.get("lifecycle_state"):
        state = str(attempt.get("lifecycle_state"))
        rv = clean_number(attempt.get("realized_return"))
        return state, rv, attempt.get("attempted_at") or attempt.get("created_at"), attempt.get("reason")
    if evs:
        e = evs[-1]
        state = str(e.get("status") or "UNKNOWN")
        rv = clean_number(e.get("realized_return"))
        return state, rv, e.get("evaluated_at"), None
    ls = o.get("lifecycle_status")
    return (str(ls) if ls else None), None, None, None


def _observation_row(o: dict[str, Any], evs: list[dict[str, Any]], attempt: dict[str, Any] | None, conf: dict[str, Any] | None, events: list[dict[str, Any]], *, detail: bool = False) -> dict[str, Any]:
    state, rv, evaluated_at, state_reason = _last_eval_state(o, evs, attempt)
    # valid realized return only for genuine TRUE_PROSPECTIVE source + EVALUATED + finite + no conflicting duplicates
    valid_return = None
    if o.get("provenance") == "TRUE_PROSPECTIVE" and state == "EVALUATED":
        legacy_valid = [x for e in evs if e.get("status") == "EVALUATED" for x in [_valid_return_value(e.get("realized_return"))] if x is not None]
        conflict = len(legacy_valid) > 1 and len({round(v, 10) for v in legacy_valid}) > 1
        if not conflict:
            valid_return = _valid_return_value(rv)
    proof = _proof_grade(o, conf)
    ls = str(o.get("lifecycle_status") or "UNKNOWN")
    if valid_return is not None:
        eval_status = "EVALUATED"
    elif state == "INSUFFICIENT_DATA" or ls == "INSUFFICIENT_DATA":
        eval_status = "INSUFFICIENT_DATA"
    elif state in ("WAITING_FOR_ENTRY", "WAITING_FOR_EXIT", "WAITING_FOR_DATA", "PARTIALLY_EVALUATED", "PENDING"):
        eval_status = state
    elif ls == "PENDING":
        eval_status = "PENDING"
    else:
        eval_status = state or ls
    row = {
        "observation_id": o.get("observation_id"),
        "strategy_id": o.get("strategy_id"),
        "strategy_version": o.get("strategy_version"),
        "signal_date": str(o.get("signal_date"))[:10] if o.get("signal_date") else None,
        "target_execution_date": str(o.get("target_execution_date"))[:10] if o.get("target_execution_date") else None,
        "target_execution_time": o.get("target_execution_time"),
        "data_cutoff": str(o.get("data_cutoff"))[:10] if o.get("data_cutoff") else None,
        "generated_at": o.get("generated_at"),
        "data_available_at": o.get("data_available_at"),
        "persistence_confirmed_at": o.get("persistence_confirmed_at"),
        "provenance": o.get("provenance"),
        "lifecycle_status": ls,
        "proof_grade": proof,
        "content_hash": o.get("immutable_prediction_hash"),
        "source_data_hash": o.get("source_data_hash"),
        "source_code_hash": o.get("source_code_hash"),
        "evaluation_status": eval_status,
        "realized_return": valid_return,
        "raw_evaluation_status": state,
        "evaluated_at": evaluated_at,
        "insufficient_reason": sanitize_text(o.get("insufficient_reason") or state_reason, max_len=500),
        "data_layer": "FORWARD_OBSERVATION",
        "is_true_prospective": o.get("provenance") == "TRUE_PROSPECTIVE",
    }
    if detail:
        committed = o.get("committed_at") or o.get("persistence_confirmed_at") or o.get("created_at")
        timeline = [
            {"key": "data_available", "label": "Data Available", "at": o.get("data_available_at") or o.get("source_data_available_at"), "status": "DONE" if (o.get("data_available_at") or o.get("source_data_available_at")) else "N/A"},
            {"key": "signal_computed", "label": "Signal Computed", "at": o.get("computed_at") or o.get("generated_at"), "status": "DONE" if (o.get("computed_at") or o.get("generated_at")) else "N/A"},
            {"key": "prediction_persisted", "label": "Prediction Persisted", "at": committed, "status": "DONE" if committed and (o.get("persistence_confirmed_at") or o.get("committed_at")) else ("LEGACY_V1" if committed else "PENDING")},
            {"key": "target_open", "label": "Target Open", "at": o.get("target_execution_time"), "status": "SCHEDULED" if o.get("target_execution_time") else "N/A"},
            {"key": "evaluation_matured", "label": "Evaluation Matured", "at": evaluated_at, "status": "DONE" if state and state not in ("PENDING", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT", "WAITING_FOR_DATA") else "WAITING"},
            {"key": "evaluated", "label": "Evaluated", "at": evaluated_at if state == "EVALUATED" else None, "status": "DONE" if state == "EVALUATED" else ("INSUFFICIENT_DATA" if state == "INSUFFICIENT_DATA" else "PENDING")},
        ]
        row.update({
            "timeline": timeline,
            "events": [
                {"ts": e.get("ts"), "event": e.get("event"), "detail": sanitize_deep(parse_json_obj(e.get("detail_json")))}
                for e in events if str(e.get("observation_id")) == str(o.get("observation_id"))
            ],
            "strategy_version": o.get("strategy_version"),
            "strategy_content_hash": None,
            "proof_level": (conf or {}).get("proof_level"),
            "confirmation": sanitize_deep({k: v for k, v in (conf or {}).items() if k in ("confirmed", "proof_level", "provenance", "confirmed_at")}) if conf else None,
            "created_at": o.get("created_at"),
            "started_at": o.get("started_at"),
            "computed_at": o.get("computed_at"),
            "committed_at": o.get("committed_at"),
            "payload_created_at": o.get("payload_created_at"),
            "persistence_started_at": o.get("persistence_started_at"),
            "insufficient_reason": sanitize_text(o.get("insufficient_reason"), max_len=500),
            "note": "observation-only record; no paper order, no broker order, no real money",
        })
    return row


def summary(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        res = demo.forward_summary(ctx)
        res["tracks"] = _tracks(ctx)
        return res
    con = _open(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "reason": "forward ledger not found", "metrics": {}}, source=SOURCE)
    try:
        data = _load(con)
    finally:
        con.close()
    obs, evals, attempts = data["obs"], data["evals"], data["attempts"]
    out = count_forward_outcomes(obs, evals, attempts)
    by_prov: dict[str, int] = {}
    by_lifecycle: dict[str, int] = {}
    by_strategy: dict[str, int] = {}
    for o in obs:
        by_prov[str(o.get("provenance"))] = by_prov.get(str(o.get("provenance")), 0) + 1
        by_lifecycle[str(o.get("lifecycle_status"))] = by_lifecycle.get(str(o.get("lifecycle_status")), 0) + 1
        by_strategy[str(o.get("strategy_id"))] = by_strategy.get(str(o.get("strategy_id")), 0) + 1
    conf_map = {str(c["observation_id"]): c for c in data["confirmations"]}
    proof_counts: dict[str, int] = {}
    latest_attempts = _latest_attempt_map(attempts)
    eval_map = _evaluation_map(evals)
    for o in obs:
        pg = _proof_grade(o, conf_map.get(str(o["observation_id"])))
        proof_counts[pg] = proof_counts.get(pg, 0) + 1
    # independent observation trading days: distinct signal dates among TRUE_PROSPECTIVE predictions
    true_obs = [o for o in obs if o.get("provenance") == "TRUE_PROSPECTIVE"]
    signal_days = sorted({str(o.get("signal_date"))[:10] for o in true_obs if o.get("signal_date")})
    target_days = sorted({str(o.get("target_execution_date"))[:10] for o in true_obs if o.get("target_execution_date")})
    generated_dates = sorted(str(o.get("generated_at"))[:10] for o in obs if o.get("generated_at"))
    insufficient = out["insufficient_data"]
    latest_eval_state = {
        str(o["strategy_id"]): _last_eval_state(o, eval_map.get(str(o["observation_id"]), []), latest_attempts.get(str(o["observation_id"])))[0]
        for o in obs if str(o.get("signal_date"))[:10] == (max(signal_days) if signal_days else None)
    }
    metrics = {
        "true_predictions": len(true_obs),
        "predictions_total": len(obs),
        "true_prospective": by_prov.get("TRUE_PROSPECTIVE", 0),
        "backfilled": by_prov.get("BACKFILLED", 0),
        "inconclusive": by_prov.get("INCONCLUSIVE", 0),
        "invalid": by_prov.get("INVALID", 0) + sum(1 for o in obs if o.get("lifecycle_status") == "INVALID" and o.get("provenance") != "INVALID"),
        "valid_evaluations": out["valid_realized_returns"],
        "valid_realized_returns": out["valid_realized_returns"],
        "evaluation_records": out["evaluation_records"],
        "legacy_insufficient_data_evaluations": sum(1 for e in evals if str(e.get("status")) == "INSUFFICIENT_DATA"),
        "independent_observation_days": len(signal_days),
        "independent_target_days": len(target_days),
        "pending": out["pending"],
        "waiting_for_data": out["waiting_for_data"],
        "missed": out["missed"],
        "failed": out["failed"],
        "insufficient_data": insufficient,
        "duplicate_conflicts": len(out["duplicate_conflicts"]),
        "earliest_real_observation_date": signal_days[0] if signal_days else None,
        "latest_prediction_date": generated_dates[-1] if generated_dates else (signal_days[-1] if signal_days else None),
        "latest_signal_date": signal_days[-1] if signal_days else None,
        "earliest_target_execution_date": target_days[0] if target_days else None,
        "latest_target_execution_date": target_days[-1] if target_days else None,
        "latest_evaluation_state_by_strategy": latest_eval_state,
        "proof_grade_counts": dict(sorted(proof_counts.items())),
        "by_provenance": dict(sorted(by_prov.items())),
        "by_lifecycle": dict(sorted(by_lifecycle.items())),
        "by_strategy": dict(sorted(by_strategy.items())),
        "annualized_metrics_available": False,
        "annualized_metrics_note": "sample size insufficient for annualized Sharpe/significance; no annualized or significance metrics are reported until enough independent observations mature",
    }
    return envelope(ctx, {
        "available": True,
        "metrics": metrics,
        "strategies": [
            {
                "strategy_id": s.get("strategy_id"),
                "strategy_version": s.get("strategy_version"),
                "content_hash": s.get("content_hash"),
                "registered_at": s.get("registered_at"),
                "title": sanitize_text(parse_json_obj(s.get("payload_json")).get("title"), max_len=200),
                "kind": parse_json_obj(s.get("payload_json")).get("kind"),
                "factor_expression": parse_json_obj(s.get("payload_json")).get("factor_expression"),
                "n_observations": by_strategy.get(str(s.get("strategy_id")), 0),
            }
            for s in data["strategies"]
        ],
        "separation": {
            "signal_observation": {"source": "forward.sqlite", "count": len(obs), "description": "Signal observation ledger (Track A / forward observation): predictions frozen before target open; no portfolio compounding."},
            "continuous_paper_account": {"source": "paper.sqlite", "description": "Continuous paper accounts (Track B) are simulated portfolios in a separate database and are never counted as forward observation evidence."},
            "proof_versions": {"LEGACY_V1": "pre-v2 bare record; persistence not proven", "LEGACY_V2": "computed_at present; persistence not independently confirmed", "PERSISTENCE_CONFIRMED_V3": "publication confirmation persisted before target open"},
            "v1_v2_v3_counts": dict(sorted(proof_counts.items())),
        },
        "evaluation_policy": {
            "valid_realized_return_requires": [
                "genuine TRUE_PROSPECTIVE observation source",
                "successful EVALUATED state",
                "finite plausible realized return (not null/NaN)",
                "no duplicate conflicting evaluations",
            ],
            "legacy_insufficient_data_excluded": True,
            "backfilled_excluded_from_forward_evidence": True,
        },
        "tracks": _tracks(ctx),
    }, source=SOURCE, as_of=metrics["latest_signal_date"])


def observations(
    ctx: Any,
    *,
    provenance: str | None = None,
    strategy_id: str | None = None,
    status: str | None = None,
    start: str | None = None,
    end: str | None = None,
    q: str | None = None,
    sort: str = "-target_execution_date",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.forward_observations(ctx, provenance=provenance, strategy_id=strategy_id, status=status, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)
    con = _open(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "filters": {}}, source=SOURCE)
    try:
        data = _load(con)
    finally:
        con.close()
    conf_map = {str(c["observation_id"]): c for c in data["confirmations"]}
    latest_attempts = _latest_attempt_map(data["attempts"])
    eval_map = _evaluation_map(data["evals"])
    events_by: dict[str, list[dict[str, Any]]] = {}
    for e in data["events"]:
        events_by.setdefault(str(e.get("observation_id")), []).append(e)
    items = []
    for o in data["obs"]:
        oid = str(o.get("observation_id"))
        row = _observation_row(o, eval_map.get(oid, []), latest_attempts.get(oid), conf_map.get(oid), events_by.get(oid, []))
        if provenance and row["provenance"] != provenance:
            continue
        if strategy_id and row["strategy_id"] != strategy_id:
            continue
        if status and row["evaluation_status"] != status and row["lifecycle_status"] != status:
            continue
        sig = row["signal_date"] or ""
        tgt = row["target_execution_date"] or ""
        if start and sig < start and tgt < start:
            continue
        if end and sig > end and tgt > end:
            continue
        if q:
            hay = f"{row['observation_id']} {row['strategy_id']} {row['provenance']} {row['evaluation_status']} {row['signal_date']}".lower()
            if q.lower() not in hay:
                continue
        items.append(row)
    try:
        items = sort_items(items, sort, {"signal_date": "signal_date", "target_execution_date": "target_execution_date", "strategy_id": "strategy_id", "provenance": "provenance", "evaluation_status": "evaluation_status", "generated_at": "generated_at", "realized_return": "realized_return"}, "-target_execution_date")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"provenance": provenance, "strategy_id": strategy_id, "status": status, "start": start, "end": end, "q": q},
        "sort": sort,
        "data_layer": "FORWARD_OBSERVATION",
    }, source=SOURCE)


def observation_detail(ctx: Any, observation_id: str) -> dict[str, Any] | None:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.forward_observation_detail(ctx, observation_id)
    con = _open(ctx)
    if con is None:
        return None
    try:
        data = _load(con)
    finally:
        con.close()
    o = next((x for x in data["obs"] if str(x.get("observation_id")) == observation_id), None)
    if o is None:
        return None
    oid = str(o["observation_id"])
    conf_map = {str(c["observation_id"]): c for c in data["confirmations"]}
    latest_attempts = _latest_attempt_map(data["attempts"])
    eval_map = _evaluation_map(data["evals"])
    events = [e for e in data["events"] if str(e.get("observation_id")) == oid]
    row = _observation_row(o, eval_map.get(oid, []), latest_attempts.get(oid), conf_map.get(oid), events, detail=True)
    strategy = next((s for s in data["strategies"] if str(s.get("strategy_id")) == str(o.get("strategy_id"))), None)
    if strategy:
        payload = parse_json_obj(strategy.get("payload_json"))
        row["strategy"] = {
            "strategy_id": strategy.get("strategy_id"),
            "strategy_version": strategy.get("strategy_version"),
            "content_hash": strategy.get("content_hash"),
            "registered_at": strategy.get("registered_at"),
            "title": sanitize_text(payload.get("title"), max_len=200),
            "kind": payload.get("kind"),
            "factor_expression": payload.get("factor_expression"),
            "selection": sanitize_text(payload.get("selection"), max_len=400),
            "universe_definition": sanitize_deep(payload.get("universe_definition")),
            "evaluation_protocol": sanitize_deep(payload.get("evaluation_protocol")),
            "strategy_content_hash": payload.get("strategy_content_hash"),
        }
        row["strategy_content_hash"] = payload.get("strategy_content_hash")
    return envelope(ctx, {"available": True, "observation": row}, source=SOURCE, as_of=row.get("signal_date"))


def performance(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.forward_performance(ctx)
    con = _open(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "reason": "forward ledger not found", "series": {}}, source=SOURCE)
    try:
        data = _load(con)
    finally:
        con.close()
    obs, evals, attempts = data["obs"], data["evals"], data["attempts"]
    out = count_forward_outcomes(obs, evals, attempts)
    valid_ids = set(out["valid_observation_ids"])
    conf_map = {str(c["observation_id"]): c for c in data["confirmations"]}
    latest_attempts = _latest_attempt_map(attempts)
    eval_map = _evaluation_map(evals)
    # daily new true predictions by signal_date
    by_signal: dict[str, dict[str, int]] = {}
    for o in obs:
        d = str(o.get("signal_date"))[:10]
        entry = by_signal.setdefault(d, {"date": d, "true_prospective": 0, "backfilled": 0, "total": 0})
        entry["total"] += 1
        if o.get("provenance") == "TRUE_PROSPECTIVE":
            entry["true_prospective"] += 1
        elif o.get("provenance") == "BACKFILLED":
            entry["backfilled"] += 1
    daily_new = sorted(by_signal.values(), key=lambda x: x["date"])
    # valid evaluated observations
    cumulative = 0
    cum_by_date: list[dict[str, Any]] = []
    for d in sorted({str(o.get("target_execution_date"))[:10] for o in obs}):
        day_obs = [o for o in obs if str(o.get("target_execution_date"))[:10] == d and o.get("provenance") == "TRUE_PROSPECTIVE"]
        day_rows = []
        for o in day_obs:
            oid = str(o["observation_id"])
            row = _observation_row(o, eval_map.get(oid, []), latest_attempts.get(oid), conf_map.get(oid), [])
            if oid in valid_ids:
                cumulative += 1
                day_rows.append(row)
        cum_by_date.append({"date": d, "cumulative_valid_observations": cumulative, "n_valid_today": len(day_rows)})
    # forward return curve: cumulative mean of valid realized returns ordered by evaluated_at
    valid_rows = []
    for o in obs:
        oid = str(o["observation_id"])
        if oid not in valid_ids:
            continue
        row = _observation_row(o, eval_map.get(oid, []), latest_attempts.get(oid), conf_map.get(oid), [])
        if row["realized_return"] is not None:
            valid_rows.append(row)
    valid_rows.sort(key=lambda r: str(r.get("evaluated_at") or r.get("target_execution_date") or ""))
    curve = []
    acc = 0.0
    for i, r in enumerate(valid_rows, start=1):
        acc += float(r["realized_return"])
        curve.append({"date": str(r.get("evaluated_at") or r.get("target_execution_date"))[:10], "observation_id": r["observation_id"], "strategy_id": r["strategy_id"], "realized_return": r["realized_return"], "cumulative_mean_return": acc / i})
    returns_dist = [{"observation_id": r["observation_id"], "strategy_id": r["strategy_id"], "realized_return": r["realized_return"]} for r in valid_rows]
    # cross-sectional analytics require matured Track A evaluations: honest N/A when unavailable
    cross_section = {
        "available": False,
        "reason": "No matured forward cross-section evaluations (Track A) are available; rolling Rank IC, IC decay, hit rate and signal stability are N/A until sufficient independent observation days mature.",
        "rolling_rank_ic": [],
        "ic_decay": [],
        "hit_rate": [],
        "signal_stability": [],
        "min_independent_days_required": 20,
        "current_independent_days": len({str(o.get("signal_date"))[:10] for o in obs if o.get("provenance") == "TRUE_PROSPECTIVE"}),
    }
    return envelope(ctx, {
        "available": True,
        "series": {
            "daily_new_predictions": daily_new,
            "cumulative_valid_observations": cum_by_date,
            "forward_return_curve": curve,
            "prediction_return_distribution": returns_dist,
            "rolling_rank_ic": cross_section["rolling_rank_ic"],
            "ic_decay": cross_section["ic_decay"],
            "hit_rate": cross_section["hit_rate"],
            "signal_stability": cross_section["signal_stability"],
        },
        "cross_section": cross_section,
        "n_valid_realized_returns": len(valid_rows),
        "note": "Pending/insufficient/backfilled records are never plotted as realized returns; cross-section IC charts are N/A until real matured evaluations exist.",
    }, source=SOURCE)



def _tracks(ctx: Any) -> dict[str, Any] | None:
    """Two independent tracks (legacy forward.sqlite + V3 daily.sqlite), never merged."""
    try:
        from quantlab.web.services import ops as ops_svc

        res = ops_svc.forward_tracks(ctx)
        return res.get("tracks") if isinstance(res, dict) else None
    except Exception:  # noqa: BLE001
        return None


__all__ = ["SOURCE", "summary", "observations", "observation_detail", "performance"]
