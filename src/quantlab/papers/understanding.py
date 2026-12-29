"""Structured paper understanding (30 fields) with evidence and claim typing.

Every field carries a value, a status in
EXTRACTED / VERIFIED / AMBIGUOUS / INFERRED / MISSING / CONFLICTING, evidence
references (registry evidence ids or page/equation/table refs), and a claim
type: ``original_paper`` (EXTRACTED/VERIFIED/AMBIGUOUS/CONFLICTING),
``agent_inference`` (INFERRED), or ``missing`` (MISSING). Inferred values are
never presented as the paper's original content; replication assumptions are
stored separately in ``replication_assumptions``.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from quantlab.papers.registry import PaperRegistry

STATUSES = ("EXTRACTED", "VERIFIED", "AMBIGUOUS", "INFERRED", "MISSING", "CONFLICTING")

# The 30 required understanding items (key, label, group)
UNDERSTANDING_FIELDS: list[tuple[str, str, str]] = [
    ("basic_info", "Basic paper information", "metadata"),
    ("research_question", "Research question", "research_design"),
    ("economic_rationale", "Economic rationale / mechanism", "research_design"),
    ("hypotheses", "Hypotheses", "research_design"),
    ("null_hypothesis", "Null hypothesis", "research_design"),
    ("market", "Market / country", "sample"),
    ("universe", "Universe / stock sample", "sample"),
    ("sample_period", "Sample period", "sample"),
    ("data_sources", "Data sources", "sample"),
    ("filters", "Sample filters / exclusions", "sample"),
    ("factor_definitions", "Factor definitions", "method"),
    ("original_formulas", "Original mathematical formulas", "method"),
    ("variable_explanations", "Variable explanations", "method"),
    ("units", "Units (percent vs decimal, currency, volume vs amount)", "method"),
    ("windows", "Look-back windows", "method"),
    ("information_availability", "Information availability / timing", "method"),
    ("sorting", "Sorting / ranking procedure", "portfolio"),
    ("grouping", "Grouping (quantiles/deciles/breakpoints)", "portfolio"),
    ("portfolio_construction", "Portfolio construction / weighting", "portfolio"),
    ("holding_period", "Holding period", "portfolio"),
    ("rebalance_frequency", "Rebalance frequency", "portfolio"),
    ("long_short_definition", "Long-short definition", "portfolio"),
    ("costs", "Transaction costs / fees", "portfolio"),
    ("risk_adjustment", "Risk adjustment / risk model", "statistics"),
    ("regression", "Regression specification", "statistics"),
    ("statistical_tests", "Statistical tests", "statistics"),
    ("original_main_results", "Original main results", "results"),
    ("robustness", "Robustness / extensions in paper", "results"),
    ("paper_limitations", "Paper limitations / caveats", "results"),
    ("local_replication_prerequisites", "Local replication prerequisites", "replication"),
]
FIELD_KEYS = [k for k, _, _ in UNDERSTANDING_FIELDS]

CROSSCHECK_PROTOCOL_ITEMS = [
    "signs", "lags", "sort_group_direction", "numerator_denominator",
    "return_amount_units", "variable_definitions", "price_adjustment",
    "rebalance_frequency", "holding_period", "skip_period",
    "information_timing", "cost_treatment",
]


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _claim_type_for(status: str) -> str:
    if status in ("EXTRACTED", "VERIFIED", "AMBIGUOUS", "CONFLICTING"):
        return "original_paper"
    if status == "INFERRED":
        return "agent_inference"
    return "missing"


PROTOCOL_STATUSES = ("CHECKED", "PENDING", "FAIL", "NOT_APPLICABLE")


def default_crosscheck_protocol() -> dict[str, Any]:
    return {
        "items": {k: {"checked": False, "status": "PENDING", "note": None, "evidence_ids": []} for k in CROSSCHECK_PROTOCOL_ITEMS},
        "rule": "Every core formula is checked on signs, lags, sort/group direction, numerator/denominator, return/amount units, variable definitions, adjustment, rebalance, holding, skip period, information timing and costs by an independent agent/reference implementation before translation is accepted.",
    }


def normalize_crosscheck_protocol(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize a 12-item formula cross-check protocol record.

    Accepts either ``{"items": {...}}`` or a flat mapping item -> record. Missing
    items stay PENDING/false (never silently marked checked); unknown item keys
    or invalid statuses raise ValueError.
    """
    base = default_crosscheck_protocol()
    if raw is None:
        return base
    if not isinstance(raw, dict):
        raise ValueError("formula_crosscheck_protocol must be a mapping")
    items_in = raw.get("items") if isinstance(raw.get("items"), dict) else raw
    for key, val in items_in.items():
        if key == "rule":
            continue
        if key not in CROSSCHECK_PROTOCOL_ITEMS:
            raise ValueError(f"unknown crosscheck protocol item {key!r}")
        if not isinstance(val, dict):
            val = {"checked": bool(val), "status": "CHECKED" if val else "PENDING"}
        status = str(val.get("status") or ("CHECKED" if val.get("checked") else "PENDING")).upper()
        if status not in PROTOCOL_STATUSES:
            raise ValueError(f"protocol item {key!r}: invalid status {status!r}")
        checked = bool(val.get("checked", status == "CHECKED"))
        if status == "CHECKED" and not checked:
            raise ValueError(f"protocol item {key!r}: status CHECKED requires checked=true")
        base["items"][key] = {
            "checked": checked,
            "status": status,
            "note": val.get("note"),
            "evidence_ids": [str(x) for x in (val.get("evidence_ids") or [])],
        }
    if raw.get("rule"):
        base["rule"] = str(raw["rule"])
    return base


def validate_understanding(record: dict[str, Any], *, registry: PaperRegistry | None = None) -> list[str]:
    errs: list[str] = []
    if not isinstance(record.get("fields"), dict):
        return ["understanding.fields must be a mapping"]
    for key in FIELD_KEYS:
        if key not in record["fields"]:
            errs.append(f"missing understanding field {key!r}")
            continue
        f = record["fields"][key]
        if not isinstance(f, dict):
            errs.append(f"field {key!r} must be a mapping")
            continue
        st = f.get("status")
        if st not in STATUSES:
            errs.append(f"field {key!r}: invalid status {st!r}")
        if st == "INFERRED" and f.get("claim_type") != "agent_inference":
            errs.append(f"field {key!r}: INFERRED must carry claim_type='agent_inference'")
        if f.get("claim_type") == "agent_inference" and st in ("EXTRACTED", "VERIFIED"):
            errs.append(f"field {key!r}: agent_inference content cannot be labelled {st} (inferred is never original)")
        if st in ("VERIFIED", "EXTRACTED") and not (f.get("evidence_ids") or f.get("evidence_refs")):
            errs.append(f"field {key!r}: status {st} requires evidence_ids or evidence_refs")
        if st != "MISSING" and f.get("value") in (None, "", [], {}):
            errs.append(f"field {key!r}: status {st} with empty value")
        if registry is not None:
            for eid in f.get("evidence_ids") or []:
                if registry.get_evidence(str(eid)) is None:
                    errs.append(f"field {key!r}: unknown evidence_id {eid!r}")
                elif registry.get_evidence(str(eid)).get("paper_id") != record.get("paper_id"):
                    errs.append(f"field {key!r}: evidence {eid!r} belongs to another paper")
    extra = sorted(set(record["fields"]) - set(FIELD_KEYS))
    if extra:
        errs.append(f"unknown understanding field(s): {extra}")
    if not isinstance(record.get("replication_assumptions"), list):
        errs.append("replication_assumptions must be a list (assumptions kept separate from original content)")
    proto = record.get("formula_crosscheck_protocol")
    if proto is not None:
        if not isinstance(proto, dict) or not isinstance(proto.get("items"), dict):
            errs.append("formula_crosscheck_protocol must have an 'items' mapping")
        else:
            unknown = sorted(set(proto["items"]) - set(CROSSCHECK_PROTOCOL_ITEMS))
            missing = sorted(set(CROSSCHECK_PROTOCOL_ITEMS) - set(proto["items"]))
            if unknown:
                errs.append(f"formula_crosscheck_protocol unknown item(s): {unknown}")
            if missing:
                errs.append(f"formula_crosscheck_protocol missing item(s): {missing}")
            for k, v in proto["items"].items():
                if not isinstance(v, dict) or str(v.get("status")) not in PROTOCOL_STATUSES:
                    errs.append(f"formula_crosscheck_protocol item {k!r}: invalid record/status")
                elif v.get("checked") and not (v.get("note") or v.get("evidence_ids")):
                    errs.append(f"formula_crosscheck_protocol item {k!r}: checked=true requires note or evidence_ids")
                if registry is not None:
                    for eid in (v.get("evidence_ids") or []) if isinstance(v, dict) else []:
                        ev = registry.get_evidence(str(eid))
                        if ev is None or ev.get("paper_id") != record.get("paper_id"):
                            errs.append(f"formula_crosscheck_protocol item {k!r}: unknown/foreign evidence_id {eid!r}")
    return errs


def build_understanding(
    paper_id: str,
    *,
    document_version: str = "published",
    fields: dict[str, Any],
    replication_assumptions: list[dict[str, Any]] | None = None,
    crosscheck_protocol: dict[str, Any] | None = None,
    registry: PaperRegistry | None = None,
) -> dict[str, Any]:
    """Normalize a 30-field understanding record; missing fields become MISSING."""
    norm_fields: dict[str, Any] = {}
    for key, label, group in UNDERSTANDING_FIELDS:
        raw = fields.get(key)
        if raw is None:
            norm_fields[key] = {
                "label": label, "group": group, "value": None, "status": "MISSING",
                "claim_type": "missing", "evidence_ids": [], "evidence_refs": [], "notes": "not reported/not extractable",
            }
            continue
        if not isinstance(raw, dict):
            raw = {"value": raw}
        status = str(raw.get("status") or "EXTRACTED").upper()
        if status not in STATUSES:
            raise ValueError(f"field {key}: invalid status {status}")
        evidence_ids = [str(x) for x in (raw.get("evidence_ids") or [])]
        evidence_refs = raw.get("evidence_refs") or []
        notes = raw.get("notes")
        if status == "INFERRED":
            claim = "agent_inference"
        else:
            claim = raw.get("claim_type") or _claim_type_for(status)
        if claim == "agent_inference" and status in ("EXTRACTED", "VERIFIED"):
            raise ValueError(f"field {key}: inferred/agent content cannot be labelled {status}")
        norm_fields[key] = {
            "label": label, "group": group, "value": raw.get("value"),
            "status": status, "claim_type": claim,
            "evidence_ids": evidence_ids, "evidence_refs": evidence_refs,
            "notes": notes,
        }
    assumptions = []
    for a in replication_assumptions or []:
        if isinstance(a, str):
            a = {"assumption": a}
        assumptions.append({
            "assumption": a.get("assumption"),
            "status": "ASSUMPTION",
            "claim_type": "agent_inference",
            "rationale": a.get("rationale"),
            "evidence_ids": a.get("evidence_ids") or [],
            "impact_if_wrong": a.get("impact_if_wrong"),
        })
    rec = {
        "schema": "phase5_paper_understanding_v1",
        "paper_id": paper_id,
        "document_version": document_version,
        "created_at": _now(),
        "n_fields": len(FIELD_KEYS),
        "fields": norm_fields,
        "replication_assumptions": assumptions,
        "formula_crosscheck_protocol": normalize_crosscheck_protocol(crosscheck_protocol),
    }
    errs = validate_understanding(rec, registry=registry)
    if errs:
        raise ValueError("invalid understanding: " + "; ".join(errs))
    return rec


def understanding_path(registry: PaperRegistry, paper_id: str) -> Path:
    d = registry.root / "understanding"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{paper_id}.json"


def save_understanding(registry: PaperRegistry, paper_id: str, record: dict[str, Any]) -> Path:
    errs = validate_understanding(record, registry=registry)
    if errs:
        raise ValueError("invalid understanding: " + "; ".join(errs))
    path = understanding_path(registry, paper_id)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def load_understanding(registry: PaperRegistry, paper_id: str) -> dict[str, Any] | None:
    path = understanding_path(registry, paper_id)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def summarize_understanding(record: dict[str, Any]) -> dict[str, Any]:
    counts: dict[str, int] = {s: 0 for s in STATUSES}
    for f in (record.get("fields") or {}).values():
        counts[f.get("status", "MISSING")] = counts.get(f.get("status", "MISSING"), 0) + 1
    return {
        "paper_id": record.get("paper_id"),
        "n_fields": len(record.get("fields") or {}),
        "status_counts": counts,
        "n_assumptions": len(record.get("replication_assumptions") or []),
        "verified_fields": [k for k, v in (record.get("fields") or {}).items() if v.get("status") == "VERIFIED"],
        "missing_fields": [k for k, v in (record.get("fields") or {}).items() if v.get("status") == "MISSING"],
        "inferred_fields": [k for k, v in (record.get("fields") or {}).items() if v.get("status") == "INFERRED"],
    }


__all__ = [
    "CROSSCHECK_PROTOCOL_ITEMS", "FIELD_KEYS", "STATUSES", "UNDERSTANDING_FIELDS",
    "build_understanding", "default_crosscheck_protocol", "load_understanding",
    "normalize_crosscheck_protocol",
    "save_understanding", "summarize_understanding", "understanding_path",
    "validate_understanding",
]
