"""Phase 4 shadow evaluation: TRUE_PROSPECTIVE / BACKFILLED / MISSED / INVALID.

Reads the Phase 3.5 write-once shadow ledger, never overwrites prediction
records, never simulates timestamps, and writes normalized evaluation records
with the Phase 4 required fields:

generated_at, data_cutoff, target_execution_date, model_version, prediction,
target_weights, expected_cost, realized_execution, realized_return.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.experiments.phase35_shadow import (
    CANDIDATES,
    _exec_timestamp_utc,
    _next_trading_date,
    _parse_iso,
    shadow_root,
)
from quantlab.timeutil import parse_date

CLASSES = ("TRUE_PROSPECTIVE", "BACKFILLED", "MISSED", "INVALID")
EVAL_REL = "research/phase4/shadow_evaluations"


def _write_once(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if json.dumps(old, sort_keys=True, ensure_ascii=False, default=str) == json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str):
            return "already_identical"
        # never overwrite existing evaluation with differing content
        return "existing_kept_no_overwrite"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)
    return "written"


def _classify(p: dict[str, Any], latest_bar: dt.date | None) -> tuple[str, list[str]]:
    reasons: list[str] = []
    required = ("candidate_id", "signal_date", "target_date", "generated_at", "model_version", "symbols", "weights")
    for k in required:
        if k not in p or p.get(k) is None:
            reasons.append(f"missing_field:{k}")
    cutoff_raw = p.get("data_cutoff") or p.get("input_cutoff") or p.get("inputs_max_date")
    if cutoff_raw is None:
        reasons.append("missing_field:data_cutoff")
    weights = p.get("weights") or {}
    if not isinstance(weights, dict) or len(weights) == 0:
        reasons.append("empty_weights")
    else:
        try:
            tot = sum(float(v) for v in weights.values())
            if tot <= 0 or tot > 1.0001:
                reasons.append(f"invalid_weight_sum:{tot}")
            if any(float(v) < 0 for v in weights.values()):
                reasons.append("negative_weight")
        except Exception:  # noqa: BLE001
            reasons.append("non_numeric_weights")
    try:
        sig = parse_date(str(p["signal_date"]))
        tgt = parse_date(str(p["target_date"]))
        if tgt <= sig:
            reasons.append("target_date_not_after_signal")
        gen = _parse_iso(p.get("generated_at"))
        if gen is None:
            reasons.append("invalid_generated_at")
        else:
            if gen < dt.datetime(sig.year, sig.month, sig.day, 7, 0, tzinfo=dt.UTC):
                reasons.append("generated_before_signal_close")
            if cutoff_raw:
                try:
                    cutoff = parse_date(str(cutoff_raw))
                    if cutoff > sig:
                        reasons.append("data_cutoff_after_signal_date")
                except Exception:  # noqa: BLE001
                    reasons.append("invalid_data_cutoff")
            is_true = gen < _exec_timestamp_utc(tgt) and sig <= (latest_bar or sig)
            prov = p.get("provenance_class")
            if prov == "true_prospective" and is_true:
                cls = "TRUE_PROSPECTIVE"
            elif prov == "true_prospective" and not is_true:
                reasons.append("provenance_true_but_timestamp_after_target_open")
                cls = "BACKFILLED"
            elif is_true and prov not in ("backfilled_post_target", "historical_replay"):
                cls = "TRUE_PROSPECTIVE"
            else:
                cls = "BACKFILLED"
            if reasons and (
                any(r.startswith(("missing_field", "empty_weights", "invalid_weight", "negative_weight", "non_numeric", "target_date_not_after", "invalid_generated")) for r in reasons)
                or "generated_before_signal_close" in reasons
                or "data_cutoff_after_signal_date" in reasons
                or "invalid_data_cutoff" in reasons
            ):
                # timestamp/weight integrity failures are INVALID
                cls = "INVALID"
            return cls, reasons
    except Exception as exc:  # noqa: BLE001
        return "INVALID", [f"parse_error:{exc}"]
    return "INVALID", reasons or ["unknown"]


def _realized_from_validation(store: Any, root: Path, cid: str, sig: dt.date) -> tuple[dict[str, Any] | None, float | None, str]:
    vp = root / "validations" / cid / f"{sig}.json"
    if not vp.exists():
        # some validations may live under phase4 outputs; check newest summary
        return None, None, "no_validation_record"
    try:
        v = json.loads(vp.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None, None, "validation_parse_error"
    if v.get("status") != "validated":
        return None, None, str(v.get("status") or "pending")
    realized = {
        "status": "validated",
        "realized_equal_weight_open_to_next_open": v.get("realized_equal_weight_open_to_next_open"),
        "n_priced": v.get("n_priced"),
        "n_selected": v.get("n_selected"),
        "target_date": v.get("target_date"),
        "note": "open(target_date) to open(next_trading_day) realized equal-weight proxy from warehouse bars; computed by Phase 3.5 validate_shadow",
    }
    return realized, v.get("realized_equal_weight_open_to_next_open"), "validated"


def evaluate_shadow(store: Any) -> dict[str, Any]:
    root = shadow_root(store)
    out_root = Path(store.settings.artifacts_dir) / EVAL_REL
    out_root.mkdir(parents=True, exist_ok=True)
    pred_files = sorted((root / "predictions").glob("*/*.json"))
    max_bar = store.read_dataset("stock_bars").select(pl.col("date").max()).item()
    latest_bar = max_bar if isinstance(max_bar, dt.date) else None
    cal_frame = store.read_dataset("trade_calendar")
    calendar = sorted(d for d in cal_frame["trade_date"].to_list() if isinstance(d, dt.date))
    records: list[dict[str, Any]] = []
    counts = {c: 0 for c in CLASSES}
    seen_candidates: set[str] = set()
    newest_signal: dt.date | None = None
    for pf in pred_files:
        try:
            p = json.loads(pf.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            counts["INVALID"] += 1
            records.append({"file": str(pf), "classification": "INVALID", "reasons": ["json_parse_error"]})
            continue
        cid = str(p.get("candidate_id") or pf.parent.name)
        seen_candidates.add(cid)
        sig = parse_date(str(p.get("signal_date"))) if p.get("signal_date") else None
        tgt = parse_date(str(p.get("target_date"))) if p.get("target_date") else None
        cls, reasons = _classify(p, latest_bar)
        if sig is not None and (newest_signal is None or sig > newest_signal):
            newest_signal = sig
        realized_exec, realized_ret, val_status = _realized_from_validation(store, root, cid, sig) if sig is not None else (None, None, "no_signal_date")
        weights = p.get("weights") or {}
        scores = p.get("scores") or {}
        prediction = {
            "candidate_id": cid,
            "strategy": p.get("strategy"),
            "description": p.get("description"),
            "n_selected": len(p.get("symbols") or []),
            "symbols": p.get("symbols"),
            "scores": scores,
            "observation_only": p.get("observation_only"),
            "formal_candidate": p.get("formal_candidate"),
            "bias_audit_gate": p.get("bias_audit_gate"),
        }
        rec = {
            "schema": "phase4_shadow_evaluation_v1",
            "candidate_id": cid,
            "classification": cls,
            "classification_reasons": reasons,
            "generated_at": p.get("generated_at"),
            "data_cutoff": p.get("data_cutoff") or p.get("input_cutoff") or p.get("inputs_max_date"),
            "signal_date": p.get("signal_date"),
            "target_execution_date": p.get("target_date"),
            "target_execution_open_utc": p.get("execution_time") or (_exec_timestamp_utc(tgt).isoformat() if tgt else None),
            "model_version": p.get("model_version"),
            "data_version": p.get("data_version"),
            "prediction": prediction,
            "target_weights": weights,
            "expected_cost": {
                "value": None,
                "method": "not_estimable_without_prior_holdings",
                "note": "write-once single-signal ledger has no prior holdings/turnover context; no fabricated estimate",
            },
            "realized_execution": realized_exec,
            "realized_return": realized_ret,
            "validation_status": val_status,
            "latest_warehouse_bar_at_eval": str(latest_bar) if latest_bar else None,
            "true_prospective": cls == "TRUE_PROSPECTIVE",
            "source_prediction_path": str(pf),
            "source_sha256": hashlib.sha256(pf.read_bytes()).hexdigest()[:16],
            "note": "Classification based on real wall-clock generated_at vs target 09:30 CST execution; no simulated timestamps.",
        }
        wstatus = _write_once(out_root / cid / f"{p.get('signal_date')}.json", rec)
        rec["write_status"] = wstatus
        records.append(rec)
        counts[cls] += 1
    # MISSED: enabled candidates without a prediction for the latest legal signal date, or latest legal signal date older than latest warehouse bar
    missed: list[dict[str, Any]] = []
    if latest_bar is not None:
        legal_signal = latest_bar
        target = _next_trading_date(calendar, legal_signal)
        for spec in CANDIDATES:
            cid = spec["id"]
            p = root / "predictions" / cid / f"{legal_signal}.json"
            if not p.exists():
                missed.append({"candidate_id": cid, "expected_signal_date": str(legal_signal), "expected_target_execution_date": str(target), "reason": "no_prediction_for_latest_legal_signal_date"})
        # stale-data / target-open-already-passed check
        now_utc = dt.datetime.now(dt.UTC)
        target_open = _exec_timestamp_utc(target)
        if now_utc >= target_open and latest_bar < dt.date.today():
            for spec in CANDIDATES:
                cid = spec["id"]
                if not (root / "predictions" / cid / f"{legal_signal}.json").exists():
                    continue
                pp = json.loads((root / "predictions" / cid / f"{legal_signal}.json").read_text(encoding="utf-8"))
                if pp.get("provenance_class") != "true_prospective":
                    missed.append({
                        "candidate_id": cid, "expected_signal_date": str(legal_signal),
                        "expected_target_execution_date": str(target),
                        "reason": "target_open_passed_before_true_prospective_generation",
                        "existing_record_classification": "BACKFILLED",
                    })
    for mrec in missed:
        cid = str(mrec.get("candidate_id"))
        sig = str(mrec.get("expected_signal_date"))
        mrec["schema"] = "phase4_shadow_missed_record_v1"
        mrec["note"] = "No true-prospective prediction existed for this legal signal date before target execution open; stale/gap marked, never fabricated."
        mrec["write_status"] = _write_once(out_root / "missed" / cid / f"{sig}.json", mrec)
    counts["MISSED"] = len(missed)
    true_count = sum(1 for r in records if r.get("classification") == "TRUE_PROSPECTIVE")
    summary = {
        "schema": "phase4_shadow_evaluation_summary_v1",
        "latest_warehouse_bar": str(latest_bar) if latest_bar else None,
        "n_predictions": len(pred_files),
        "counts": {**counts, "TRUE_PROSPECTIVE_records": true_count},
        "true_prospective_count": true_count,
        "missed": missed,
        "records": records,
        "evaluations_dir": str(out_root),
        "write_policy": "write-once; existing differing evaluation records are never overwritten",
        "note": (
            "true_prospective_count counts actual prediction records satisfying generated_at < target execution open "
            "and data cutoff <= signal date. Backfilled/historical records never count as prospective evidence."
        ),
    }
    out_path = out_root / "summary.json"
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(out_path)
    return summary
