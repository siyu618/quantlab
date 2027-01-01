"""Read-only research quality / bias checks with machine-readable findings.

Findings are derived from actual artifacts (V2 quality gate, experiments,
workspace manifest, report JSON) whenever available; missing evidence is
reported as WARN/INCONCLUSIVE, never fabricated as PASS.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab.engine import registry as ereg
from quantlab.lab.reproduction_tools import discover_reproduction_evidence
from quantlab.lab.workspace import (
    REQUIRED_EXPERIMENT_FIELDS,
    research_workspace_dir,
    workspace_manifest,
)

_SEVERITY_RANK = {"PASS": 0, "INCONCLUSIVE": 1, "WARN": 2, "FAIL": 3}


def _report_path(store: Any, research_id: str) -> Path:
    return Path(store.settings.artifacts_dir) / "research" / "phase4_1" / research_id / "report" / "report.json"


def _load_report(store: Any, research_id: str) -> dict[str, Any] | None:
    p = _report_path(store, research_id)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None
    return None


def _gate_map(report: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not report:
        return {}
    return {c.get("check_id"): c for c in ((report.get("quality_gate") or {}).get("checks") or [])}


def _finding(fid: str, status: str, detail: str, evidence: Any = None, *, critical: bool = False) -> dict[str, Any]:
    return {
        "check_id": fid,
        "status": status,
        "critical": bool(critical),
        "detail": detail,
        "evidence": evidence,
    }


def _workspace_experiments(store: Any, research_id: str) -> list[dict[str, Any]]:
    out = []
    base = research_workspace_dir(store, research_id) / "experiments"
    if not base.exists():
        return out
    for p in sorted(base.glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(rec, dict):
                out.append(rec)
        except Exception:  # noqa: BLE001
            continue
    return out


def validate_research(
    store: Any, research_id: str, *, strict: bool = False,
    reproduce_evidence: list[str | Path] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    checks: list[dict[str, Any]] = []
    registered = ereg.get_spec_record(store, research_id) is not None
    manifest = None
    try:
        manifest = workspace_manifest(store, research_id)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"workspace lookup skipped: {exc}")
    if not registered and manifest is None:
        return {
            "research_id": research_id,
            "valid": False,
            "status": "error",
            "checks": [],
            "errors": [f"research {research_id!r} not found as a registered V2 study or lab workspace"],
            "warnings": [],
            "next_actions": [
                "uv run quantlab lab backtest run --expression '...' --research-id <id> --json",
                "uv run quantlab research list --scope study --json",
            ],
        }
    if manifest is not None:
        checks.append({"check_id": "workspace_manifest", "status": "PASS", "detail": str(research_workspace_dir(store, research_id) / "manifest.json")})
        for sub in ("hypothesis.md", "configs", "runs", "metrics", "reports", "logs", "experiments"):
            p = research_workspace_dir(store, research_id) / sub
            ok = p.exists()
            checks.append({"check_id": f"workspace_{sub}", "status": "PASS" if ok else "FAIL", "detail": str(p)})
            if not ok:
                errors.append(f"missing workspace path: {p}")
        if not manifest.get("question") or str(manifest.get("question")).startswith("UNSPECIFIED"):
            warnings.append("workspace question is unspecified")
        if not manifest.get("hypothesis") or str(manifest.get("hypothesis")).startswith("UNSPECIFIED"):
            errors.append("workspace hypothesis is missing/unspecified (freeze before running)")
        if not manifest.get("research_stage"):
            errors.append("workspace research_stage missing")
        exps = _workspace_experiments(store, research_id)
        listed = set(manifest.get("experiments") or [])
        if listed and not exps:
            errors.append("workspace manifest lists experiments but experiment records are missing")
        for rec in exps:
            eid = rec.get("experiment_id")
            missing = [f for f in REQUIRED_EXPERIMENT_FIELDS if f not in rec]
            if missing:
                errors.append(f"experiment {eid} missing required fields: {missing}")
            if not rec.get("immutable"):
                warnings.append(f"experiment {eid} is not marked immutable")
        checks.append({"check_id": "workspace_experiments", "status": "PASS" if exps or not listed else "FAIL", "detail": f"{len(exps)} experiment record(s)"})
    if registered:
        rec = ereg.get_spec_record(store, research_id)
        spec = rec["spec"]
        checks.append({"check_id": "v2_spec_registered", "status": "PASS", "detail": f"version={rec['version']} spec_hash={rec.get('spec_hash_stored')}"})
        sp = spec.get("spec") or {}
        for key in ("question", "hypothesis", "null_hypothesis", "economic_rationale", "data", "universe", "features", "signals", "portfolio", "execution", "costs", "benchmarks"):
            if not sp.get(key):
                errors.append(f"spec missing/empty field: {key}")
        if sp.get("research_stage") not in ("EXPLORATORY", "HISTORICAL_VALIDATION", "PROSPECTIVE"):
            errors.append(f"invalid research_stage: {sp.get('research_stage')}")
        st = ereg.research_status(store, research_id)
        run = st.get("latest_run")
        if not run:
            warnings.append("study is registered but has no completed run yet")
        else:
            checks.append({"check_id": "study_run", "status": "PASS" if run.get("status") == "COMPLETED" else "WARN", "detail": f"status={run.get('status')}"})
            if run.get("status") != "COMPLETED":
                warnings.append(f"latest run status is {run.get('status')}")
        rep = _load_report(store, research_id)
        if rep:
            checks.append({"check_id": "report_present", "status": "PASS", "detail": str(_report_path(store, research_id))})
            if not rep.get("failed_experiments") and "failed_experiments" not in rep:
                warnings.append("report has no failed_experiments field")
            if rep.get("data_version") != rec.get("data_version"):
                warnings.append(f"report data_version {rep.get('data_version')} != registered {rec.get('data_version')}")
        else:
            warnings.append("report.json not found")
    repro = discover_reproduction_evidence(store, research_id, extra_paths=reproduce_evidence)
    best = repro.get("best")
    repro_status = repro.get("status")
    if best and repro_status == "PASS":
        checks.append({
            "check_id": "reproduction_evidence",
            "status": "PASS",
            "detail": f"{best['classification']} ({best.get('mode')}, provenance={best.get('provenance')}) from {best.get('path')}",
            "evidence": {"classification": best["classification"], "mode": best.get("mode"), "provenance": best.get("provenance"), "genuine_evidence_count": repro.get("genuine_evidence_count"), "evidence_count": repro.get("evidence_count")},
        })
    elif best and repro_status == "FAIL":
        checks.append({
            "check_id": "reproduction_evidence",
            "status": "FAIL",
            "detail": f"{best['classification']} ({best.get('mode')}, provenance={best.get('provenance')}) from {best.get('path')}",
            "evidence": {"classification": best["classification"], "mode": best.get("mode"), "provenance": best.get("provenance"), "diffs": best.get("diffs")},
        })
        warnings.append(f"reproduction evidence classification is {best['classification']}")
    elif repro_status == "UNVERIFIED":
        checks.append({
            "check_id": "reproduction_evidence",
            "status": "WARN",
            "detail": "presence-only/unverified reproduction evidence found; not a recomputation (does not satisfy reproducibility PASS)",
            "evidence": {"status": "UNVERIFIED", "reason": repro.get("reason"), "rejected": [{"path": r.get("path"), "classification": r.get("classification"), "mode": r.get("mode"), "provenance": r.get("provenance")} for r in (repro.get("rejected") or [])]},
        })
        warnings.append("reproduction evidence is presence-only/unverified; no genuine recomputation evidence")
    else:
        checks.append({
            "check_id": "reproduction_evidence",
            "status": "WARN",
            "detail": "no reproduction evidence found yet (run `quantlab research reproduce --id <id> --mode cache_verification|full --json`)",
        })
        warnings.append("no reproduction evidence found; reproducibility remains unverified")
    if strict and warnings:
        errors.extend(f"strict validation: {w}" for w in warnings)
    status = "valid" if not errors else "invalid"
    dv_validate = None
    if registered:
        try:
            dv_validate = ereg.get_spec_record(store, research_id).get("data_version")
        except Exception:  # noqa: BLE001
            dv_validate = None
    if not dv_validate and manifest:
        dv_validate = manifest.get("data_version")
    if not dv_validate:
        rep_v = _load_report(store, research_id)
        dv_validate = (rep_v or {}).get("data_version")
    return {
        "research_id": research_id,
        "data_version": dv_validate,
        "valid": not errors,
        "status": status,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "reproduction": repro,
        "next_actions": [
            f"uv run quantlab lab quality audit --id {research_id} --json",
            f"uv run quantlab lab report inspect --id {research_id} --json",
        ] if errors else [f"uv run quantlab lab quality audit --id {research_id} --json"],
    }


def _contains_synthetic(obj: Any) -> bool:
    text = json.dumps(obj, default=str).lower()
    return "synthetic_test" in text or "synthetic test" in text or '"synthetic"' in text


def audit_research(
    store: Any, research_id: str, *, strict: bool = False,
    reproduce_evidence: list[str | Path] | None = None,
) -> dict[str, Any]:
    report = _load_report(store, research_id)
    registered = ereg.get_spec_record(store, research_id) is not None
    manifest = None
    try:
        manifest = workspace_manifest(store, research_id)
    except Exception:  # noqa: BLE001
        manifest = None
    if report is None and manifest is None and not registered:
        return {
            "research_id": research_id,
            "status": "error",
            "findings": [],
            "errors": [f"research {research_id!r} not found (no report, workspace or registration)"],
            "warnings": [],
            "next_actions": ["Run `quantlab lab backtest run ...` or `quantlab research list --scope study --json`"],
        }
    gates = _gate_map(report)
    findings: list[dict[str, Any]] = []

    def from_gate(gid: str, critical: bool = True) -> dict[str, Any] | None:
        c = gates.get(gid)
        if not c:
            return None
        st = str(c.get("status") or "WARN").upper()
        if st not in _SEVERITY_RANK:
            st = "WARN"
        return _finding(gid, st, str(c.get("reason") or ""), {"source": "quality_gate", "check": gid}, critical=critical)

    # 1. look-ahead
    f = from_gate("look_ahead")
    if f is None:
        ss = (report or {}).get("statistical_significance") or {}
        val = (report or {}).get("validation") or {}
        lk = ss.get("truncation_test") if isinstance(ss, dict) else None
        if lk is None and isinstance(val, dict):
            lk = val.get("truncation_test")
        if lk:
            passed = bool(lk.get("passed")) if isinstance(lk, dict) else bool(lk)
            f = _finding("lookahead", "PASS" if passed else "FAIL", "truncation test evidence", lk, critical=True)
        else:
            f = _finding("lookahead", "INCONCLUSIVE", "no truncation/look-ahead evidence in artifacts", None, critical=True)
    findings.append(f)
    # 2. survivorship
    f = from_gate("survivorship")
    if f is None:
        f = _finding("survivorship", "INCONCLUSIVE", "no survivorship audit evidence (run a V2 study/audit)", None, critical=True)
    findings.append(f)
    # 3. data version
    rv = (report or {}).get("data_version")
    dv_current = None
    try:
        dv_current = store.compute_data_version(record=False)
    except Exception:  # noqa: BLE001
        dv_current = None
    registered_dv = None
    try:
        rec = ereg.get_spec_record(store, research_id)
        registered_dv = rec.get("data_version") if rec else None
    except Exception:  # noqa: BLE001
        registered_dv = None
    expected_versions = {v for v in (rv, registered_dv, (manifest or {}).get("data_version")) if v}
    if not expected_versions:
        findings.append(_finding("data_version", "INCONCLUSIVE", "no recorded data_version", None, critical=True))
    elif len(expected_versions) > 1:
        findings.append(_finding("data_version", "FAIL", f"inconsistent data versions: {sorted(expected_versions)}", {"report": rv, "registered": registered_dv, "workspace": (manifest or {}).get("data_version")}, critical=True))
    elif dv_current and expected_versions != {dv_current}:
        findings.append(_finding("data_version", "WARN", f"study data_version {list(expected_versions)[0]} differs from current warehouse {dv_current} (reproducible only with matching version)", {"study": list(expected_versions)[0], "current": dv_current}, critical=False))
    else:
        findings.append(_finding("data_version", "PASS", f"data_version consistent: {list(expected_versions)[0]}", {"data_version": list(expected_versions)[0]}, critical=True))
    # 4. split / OOS labeling
    stage = (report or {}).get("research_stage") or (manifest or {}).get("research_stage")
    if report:
        stage = stage or report.get("research_stage")
    if not stage and registered:
        try:
            stage = ereg.get_spec_record(store, research_id)["spec"]["spec"]["research_stage"]
        except Exception:  # noqa: BLE001
            stage = None
    if not stage:
        findings.append(_finding("split_oos_labeling", "INCONCLUSIVE", "research_stage not recorded", None, critical=True))
    elif str(stage).upper() == "EXPLORATORY":
        findings.append(_finding("split_oos_labeling", "PASS", "labelled EXPLORATORY (viewed historical sample; not an independent holdout)", {"research_stage": stage, "holdout": False}, critical=True))
    elif str(stage).upper() == "PROSPECTIVE":
        explicit = any("protocol" in str(w).lower() for w in ((report or {}).get("known_limitations") or []))
        findings.append(_finding("split_oos_labeling", "PASS" if explicit else "FAIL", "PROSPECTIVE claims require a pre-registered protocol reference; not verifiable in artifact" if not explicit else "prospective protocol referenced", {"research_stage": stage}, critical=True))
    else:
        findings.append(_finding("split_oos_labeling", "WARN", f"research_stage={stage}; confirm independent holdout evidence", {"research_stage": stage}, critical=True))
    # 5. multiple testing
    f = from_gate("multiple_testing")
    if f is None:
        mt = ((report or {}).get("statistical_significance") or {}).get("multiple_testing")
        if mt and mt.get("n_tests"):
            f = _finding("multiple_testing", "PASS", f"multiple testing recorded: n_tests={mt.get('n_tests')}, method={mt.get('method')}", {"n_tests": mt.get("n_tests"), "n_significant": mt.get("n_significant_q_le_alpha")}, critical=False)
        else:
            f = _finding("multiple_testing", "WARN", "no multiple-testing evidence in artifacts", None, critical=False)
    findings.append(f)
    # 6. failed experiments retained
    if report is not None:
        has_key = "failed_experiments" in report
        failed = report.get("failed_experiments")
        exps = None
        exp_path = _report_path(store, research_id).parent.parent / "experiments.json"
        if exp_path.exists():
            try:
                exps = json.loads(exp_path.read_text(encoding="utf-8")).get("experiments") or []
            except Exception:  # noqa: BLE001
                exps = None
        ws_exps_all = _workspace_experiments(store, research_id)
        ws_failed = [r.get("experiment_id") for r in ws_exps_all if str(r.get("status")).upper() == "FAILED"]
        findings.append(_finding(
            "failed_experiments_retained", "PASS" if has_key else "WARN",
            f"failed_experiments field present (report n={len(failed) if isinstance(failed, list) else 'unknown'}); "
            f"experiments retained={len(exps) if exps is not None else 'unknown'}; workspace failed records={len(ws_failed)}",
            {
                "report_failed": failed, "n_experiments": len(exps) if exps is not None else None,
                "workspace_failed_records": ws_failed, "workspace_experiment_records": len(ws_exps_all),
            },
            critical=False,
        ))
    else:
        ws_exps = _workspace_experiments(store, research_id)
        n_failed = sum(1 for r in ws_exps if str(r.get("status")).upper() == "FAILED")
        findings.append(_finding("failed_experiments_retained", "PASS" if ws_exps else "WARN", f"{len(ws_exps)} workspace experiment record(s), {n_failed} failed retained" if ws_exps else "no experiment records found", {"n_experiments": len(ws_exps), "n_failed": n_failed}, critical=False))
    # 7. synthetic data not presented as real
    rep_source = (report or {}).get("data_quality") or {}
    synthetic_in_data = _contains_synthetic(rep_source) or _contains_synthetic((report or {}).get("universe"))
    ws_exps = _workspace_experiments(store, research_id)
    synthetic_in_ws = any(_contains_synthetic(r) for r in ws_exps)
    label_blob = json.dumps(
        {
            "report": {k: (report or {}).get(k) for k in ("title", "research_question", "hypotheses", "executive_summary", "conclusion", "known_limitations")},
            "workspace": {k: (manifest or {}).get(k) for k in ("question", "hypothesis")},
            "experiments": [
                {k: r.get(k) for k in ("question", "hypothesis", "warnings", "conclusion", "research_stage")}
                for r in ws_exps
            ],
        },
        default=str,
    ).lower()
    labelled = "synthetic" in label_blob or "test data" in label_blob
    if synthetic_in_data or synthetic_in_ws:
        findings.append(_finding("synthetic_as_real", "PASS" if labelled else "FAIL", "synthetic test data detected and labelled" if labelled else "synthetic test data detected without TEST DATA/synthetic label (must not be reported as real market evidence)", {"synthetic_detected": True, "labelled": labelled}, critical=True))
    else:
        findings.append(_finding("synthetic_as_real", "PASS", "no synthetic-market-data markers in artifacts", {"synthetic_detected": False}, critical=True))
    # 8. forward tuning
    dates = []
    if report:
        dq = report.get("data_quality") or {}
        dates.append((dq.get("start"), dq.get("end")))
    for r in ws_exps:
        tp = r.get("test_period")
        if isinstance(tp, dict):
            dates.append((tp.get("start"), tp.get("end")))
    if registered:
        try:
            d = ereg.get_spec_record(store, research_id)["spec"]["spec"]["data"]
            dates.append((d.get("start"), d.get("end")))
        except Exception:  # noqa: BLE001
            pass
    ends = [str(e) for _, e in dates if e]
    beyond = [e for e in ends if e > "2025-12-31"]
    if not dates:
        findings.append(_finding("forward_tuning", "INCONCLUSIVE", "no sample period recorded", None, critical=True))
    elif beyond:
        findings.append(_finding("forward_tuning", "WARN", f"sample extends past 2025-12-31 ({sorted(set(beyond))}); 2026 forward data must not be used for parameter tuning", {"ends": sorted(set(beyond))}, critical=True))
    else:
        findings.append(_finding("forward_tuning", "PASS", "sample ends <= 2025-12-31 (no live forward period used)", {"sample_ends": sorted(set(ends))}, critical=True))
    # 9. reproducibility evidence (ingest canonical + workspace/legacy reproduction records)
    repro = discover_reproduction_evidence(store, research_id, extra_paths=reproduce_evidence)
    best = repro.get("best")
    repro_status = repro.get("status")
    if best and repro_status in ("PASS", "FAIL"):
        bcls = str(best.get("classification") or "").upper()
        if repro_status == "PASS":
            f = _finding(
                "reproducibility", "PASS",
                f"reproduction evidence ingested: {bcls} (mode={best.get('mode')}, provenance={best.get('provenance')}); "
                f"{repro.get('genuine_evidence_count')} genuine record(s); latest evidence={best.get('path')}",
                {
                    "classification": bcls, "mode": best.get("mode"), "provenance": best.get("provenance"),
                    "genuine_evidence_count": repro.get("genuine_evidence_count"), "evidence_count": repro.get("evidence_count"),
                    "latest_by_mode": repro.get("latest_by_mode"),
                    "records": [
                        {"path": r.get("path"), "mode": r.get("mode"), "classification": r.get("classification"), "identical": r.get("identical"), "provenance": r.get("provenance"), "recorded_at": r.get("recorded_at")}
                        for r in repro.get("records", [])
                    ],
                    "history_failures": repro.get("history_failures") or [],
                },
                critical=False,
            )
        else:
            f = _finding(
                "reproducibility", "FAIL",
                f"latest reproduction evidence failed: {bcls} (mode={best.get('mode')}, provenance={best.get('provenance')}); evidence={best.get('path')}",
                {"classification": bcls, "mode": best.get("mode"), "provenance": best.get("provenance"), "diffs": best.get("diffs"), "numeric_diffs": best.get("numeric_diffs"), "history_failures": repro.get("history_failures") or []},
                critical=False,
            )
    elif repro_status == "UNVERIFIED":
        gate_f = from_gate("reproducibility")
        if gate_f and gate_f["status"] == "PASS":
            f = gate_f
        else:
            f = _finding(
                "reproducibility", "INCONCLUSIVE",
                "only presence-only/unverified reproduction evidence found; not a recomputation (does not satisfy reproducibility PASS). "
                "Run `quantlab research reproduce --id <id> --mode cache_verification|full --json` for a registered study.",
                {
                    "status": "UNVERIFIED", "reason": repro.get("reason"),
                    "rejected": [{"path": r.get("path"), "classification": r.get("classification"), "mode": r.get("mode"), "provenance": r.get("provenance")} for r in (repro.get("rejected") or [])],
                },
                critical=False,
            )
    else:
        f = from_gate("reproducibility")
        if f is None:
            repro_p = _report_path(store, research_id).parent.parent / "reproduce" / "cache_verification.json"
            if repro_p.exists():
                f = _finding("reproducibility", "INCONCLUSIVE", f"legacy reproduce artifact path present but provenance is unverified: {repro_p}", None, critical=False)
            else:
                f = _finding("reproducibility", "INCONCLUSIVE", "plan/spec/data hashes recorded but no independent recompute evidence found (run `quantlab research reproduce --id <id> --mode cache_verification --json` or `--mode full`)", {"plan_hash": (report or {}).get("plan_hash"), "spec_hash": (report or {}).get("spec_hash")}, critical=False)
    findings.append(f)
    # 10. cost & benchmark evidence (optional gates)
    for gid in ("transaction_cost", "benchmark_validity"):
        f = from_gate(gid, critical=False)
        if f:
            findings.append(f)
    # Optional extra checks if report has gates not yet covered
    covered = {x["check_id"] for x in findings}
    for gid, c in gates.items():
        if gid in covered or gid in ("look_ahead", "survivorship", "multiple_testing", "reproducibility", "transaction_cost", "benchmark_validity"):
            continue
        st = str(c.get("status") or "WARN").upper()
        if st not in _SEVERITY_RANK:
            st = "WARN"
        findings.append(_finding(gid, st, str(c.get("reason") or ""), {"source": "quality_gate"}, critical=bool(c.get("critical"))))
    worst = max(findings, key=lambda x: _SEVERITY_RANK.get(x["status"], 0))["status"] if findings else "PASS"
    counts: dict[str, int] = {}
    for x in findings:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    status = "FAIL" if worst == "FAIL" else ("WARN" if worst == "WARN" else ("INCONCLUSIVE" if worst == "INCONCLUSIVE" else "PASS"))
    critical_fails = [x["check_id"] for x in findings if x["status"] == "FAIL" and x.get("critical")]
    dv_audit = rv or registered_dv or (manifest or {}).get("data_version")
    return {
        "research_id": research_id,
        "data_version": dv_audit,
        "status": status,
        "finding_counts": counts,
        "findings": findings,
        "critical_failures": critical_fails,
        "reproduction": repro,
        "errors": [],
        "warnings": [f"{x['check_id']}: {x['detail']}" for x in findings if x["status"] in ("FAIL", "WARN", "INCONCLUSIVE")],
        "next_actions": [
            f"uv run quantlab lab report inspect --id {research_id} --json",
            f"uv run quantlab research reproduce --id {research_id} --mode cache_verification --json",
        ],
        "strict_failed": bool(strict and critical_fails),
        "note": "Audit is read-only and evidence-based; FAIL/WARN findings reflect real data/evidence gaps, not tool failures.",
    }


def bias_check_research(
    store: Any, research_id: str, *, strict: bool = False,
    reproduce_evidence: list[str | Path] | None = None,
) -> dict[str, Any]:
    res = audit_research(store, research_id, strict=strict, reproduce_evidence=reproduce_evidence)
    keep = {
        "look_ahead", "lookahead", "survivorship", "data_version", "split_oos_labeling",
        "multiple_testing", "failed_experiments_retained", "synthetic_as_real", "forward_tuning",
        "reproducibility", "delisting", "selection", "overfitting", "train_test_leakage",
        "holdout_used_check", "holdout_used", "pit_availability", "missing_data",
    }
    findings = [f for f in (res.get("findings") or []) if f.get("check_id") in keep]
    worst = max((_SEVERITY_RANK.get(f["status"], 0) for f in findings), default=0)
    status = next((k for k, v in _SEVERITY_RANK.items() if v == worst), "PASS")
    return {
        **{k: v for k, v in res.items() if k not in ("findings", "status", "finding_counts")},
        "status": status,
        "finding_counts": {st: sum(1 for f in findings if f["status"] == st) for st in ("PASS", "INCONCLUSIVE", "WARN", "FAIL") if any(f["status"] == st for f in findings)},
        "findings": findings,
    }


__all__ = ["audit_research", "bias_check_research", "validate_research"]
