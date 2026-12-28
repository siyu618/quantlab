"""Independent research review protocol and records.

The Independent Reviewer is a separate agent context / role.  When no
independent review has been run, the study stays in a pending-review state and
no review record is fabricated.
"""

from __future__ import annotations

import contextlib
import uuid
from typing import Any

from quantlab.agent.envelope import ErrorCode
from quantlab.agent.store import connect, now_utc
from quantlab.errors import QuantlabError

VERDICTS = ("SUPPORTED", "REJECTED", "INCONCLUSIVE")
REVIEW_ROLES = (
    "Research Planner", "Data Auditor", "Quant Researcher",
    "Risk Analyst", "Independent Reviewer",
)

CHECKLIST = [
    "hypothesis_and_null_defined",
    "data_version_and_cutoff_verified",
    "universe_and_survivorship_verified",
    "parameters_and_search_space_disclosed",
    "code_and_engine_implementation_reviewed",
    "train_validation_test_splits_and_purge_verified",
    "conclusion_matches_evidence",
    "statistical_tests_and_multiple_testing_reviewed",
    "failed_experiments_retained",
    "cash_positions_lots_and_costs_verified",
    "benchmark_validity_verified",
    "counterexamples_and_disconfirming_evidence_searched",
    "high_return_sharpe_or_low_mdd_anomaly_extra_audit",
]


class ReviewError(QuantlabError):
    def __init__(self, message: str, *, code: str = ErrorCode.INVALID_SPEC):
        super().__init__(message)
        self.code = code


def pending_review(research_id: str, version: int) -> dict[str, Any]:
    return {
        "research_id": research_id,
        "version": version,
        "status": "pending-review",
        "verdict": None,
        "reviewer_role": "Independent Reviewer",
        "independent_context": None,
        "note": "Independent review not yet performed; no review record fabricated. Use `quantlab research review --id ... --reviewer ... --verdict ...` from an independent context.",
    }


def record_review(
    store: Any,
    *,
    research_id: str,
    version: int,
    reviewer: str,
    reviewer_role: str = "Independent Reviewer",
    independent_context: bool,
    verdict: str | None,
    checklist: dict[str, Any] | None = None,
    findings: list[dict[str, Any]] | None = None,
    disconfirming_evidence: list[str] | None = None,
    anomalies_reviewed: list[str] | None = None,
    conclusion: str | None = None,
    artifact_refs: list[str] | None = None,
) -> dict[str, Any]:
    if verdict is not None and verdict not in VERDICTS:
        raise ReviewError(f"verdict must be one of {VERDICTS}")
    if not reviewer or not str(reviewer).strip() or str(reviewer).strip().lower() == "unknown":
        raise ReviewError("reviewer identity is required (cannot be empty/unknown)")
    checklist = checklist or {k: {"checked": False, "note": ""} for k in CHECKLIST}
    # Only an independent-context review completes the review; otherwise it is recorded as
    # a non-independent preliminary note and the study stays pending-review.
    status = "reviewed" if (verdict in VERDICTS and bool(independent_context)) else "pending-review"
    review_id = f"review_{research_id}_v{version}_{now_utc().replace(':', '').replace('-', '')}_{uuid.uuid4().hex[:8]}"
    payload = {
        "review_id": review_id,
        "research_id": research_id,
        "version": version,
        "status": status,
        "reviewer": reviewer,
        "reviewer_role": reviewer_role,
        "independent_context": bool(independent_context),
        "verdict": verdict,
        "checklist": checklist,
        "findings": findings or [],
        "disconfirming_evidence": disconfirming_evidence or [],
        "anomalies_reviewed": anomalies_reviewed or [],
        "conclusion": conclusion,
        "artifact_refs": artifact_refs or [],
        "created_at": now_utc(),
    }
    import json

    conn = connect(store)
    try:
        conn.execute(
            """INSERT INTO reviews
            (review_id, research_id, version, status, reviewer_role, independent_context, verdict, payload_json, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                review_id, research_id, int(version), status, reviewer_role,
                1 if independent_context else 0, verdict,
                json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str),
                payload["created_at"],
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return payload


def list_reviews(store: Any, research_id: str | None = None, version: int | None = None) -> list[dict[str, Any]]:
    import json

    conn = connect(store)
    try:
        q = "SELECT * FROM reviews"
        clauses, params = [], []
        if research_id:
            clauses.append("research_id=?")
            params.append(research_id)
        if version is not None:
            clauses.append("version=?")
            params.append(int(version))
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY created_at DESC"
        rows = conn.execute(q, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            if d.get("payload_json"):
                with contextlib.suppress(Exception):
                    d["payload"] = json.loads(d.pop("payload_json"))
            out.append(d)
        return out
    finally:
        conn.close()


def review_state(store: Any, research_id: str, version: int) -> dict[str, Any]:
    reviews = list_reviews(store, research_id, version)
    if not reviews:
        return pending_review(research_id, version)
    latest = reviews[0]
    return {
        "research_id": research_id,
        "version": version,
        "status": latest["status"],
        "verdict": latest["verdict"],
        "reviewer_role": latest["reviewer_role"],
        "independent_context": bool(latest["independent_context"]),
        "review_id": latest["review_id"],
        "payload": latest.get("payload"),
    }
