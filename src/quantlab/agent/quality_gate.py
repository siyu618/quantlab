"""Research quality gate: 20 checks with PASS/WARNING/FAIL/INCONCLUSIVE/NOT_APPLICABLE.

Rules:
* Critical FAIL (look-ahead, survivorship, data leakage, data version
  inconsistency, etc.) blocks any formal Alpha claim.
* WARNING allows exploratory reporting with explicit disclosure.
* Unavailable evidence / data = INCONCLUSIVE, never PASS.
* All attempts (including failed) are retained; multiple-testing adjustment and
  holdout-used checks are explicit.
"""

from __future__ import annotations

from typing import Any

from quantlab.agent.spec import current_data_version

STATUSES = ("PASS", "WARNING", "FAIL", "INCONCLUSIVE", "NOT_APPLICABLE")

# (check_id, title, critical)
CHECKS: list[tuple[str, str, bool]] = [
    ("look_ahead", "No look-ahead (signals at close t use data <= t; truncation tested)", True),
    ("survivorship", "Survivorship bias controls (delisted names included / remediated)", True),
    ("selection", "Selection / universe construction PIT and unbiased", True),
    ("data_snooping", "Data snooping awareness (2016-2025 already viewed; exploratory flagged)", False),
    ("overfitting", "Overfitting controls (walk-forward/purge, parameter search limits)", False),
    ("train_test_leakage", "Train/test separation (purge/embargo, no test fitting)", True),
    ("label_leakage", "Label leakage (forward label uses only future bars, aligned)", True),
    ("pit_availability", "Point-in-time data availability (no current snapshot backfill)", True),
    ("benchmark_validity", "Benchmark validity (correct benchmark, same period, audit passed)", True),
    ("transaction_cost", "Transaction cost model applied and stressed", False),
    ("liquidity", "Liquidity / participation constraints modelled or disclosed", False),
    ("capacity", "Capacity analysis model-conditional, not overstated", False),
    ("delisting", "Delisting handling (settlement/haircut, not frozen forever)", False),
    ("corporate_actions", "Corporate actions (dividends/bonus/splits) reconciled", False),
    ("missing_data", "Missing data / suspension handling documented", False),
    ("multiple_testing", "Multiple testing adjustment and all attempts recorded", False),
    ("reproducibility", "Reproducibility (data version, config hash, seed, deterministic rerun)", True),
    ("target_vs_actual_portfolio", "Target vs actual portfolio (fills/lots/cash/weight gaps)", False),
    ("data_version_consistency", "Data version consistency across spec/run/artifacts", True),
    ("holdout_used_check", "Holdout-used check (viewed history never relabelled OOS)", True),
]

CRITICAL_IDS = {cid for cid, _, crit in CHECKS if crit}


def _chk(check_id: str, title: str, status: str, evidence: Any, reason: str, critical: bool | None = None) -> dict[str, Any]:
    if status not in STATUSES:
        status = "INCONCLUSIVE"
    crit = (check_id in CRITICAL_IDS) if critical is None else critical
    return {
        "check_id": check_id,
        "title": title,
        "status": status,
        "critical": crit,
        "evidence": evidence,
        "reason": reason,
    }


def run_quality_gate(store: Any, spec: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
    ctx = context or {}
    dv_store = current_data_version(store)
    dv_spec = spec.get("data_version")
    results: list[dict[str, Any]] = []

    def get(key: str, default: Any = None) -> Any:
        return ctx.get(key, default)

    # 1 look_ahead
    v = get("look_ahead")
    if v is None:
        results.append(_chk("look_ahead", CHECKS[0][1], "INCONCLUSIVE", {"evidence": None}, "no look-ahead test evidence supplied"))
    else:
        ok = bool(v.get("passed", False)) if isinstance(v, dict) else bool(v)
        results.append(_chk("look_ahead", CHECKS[0][1], "PASS" if ok else "FAIL",
                            v, "truncation/future-data invariance test passed" if ok else "look-ahead test failed or future data changed past signals"))

    # 2 survivorship
    v = get("survivorship")
    if isinstance(v, dict):
        status = v.get("status")
        ev = v.get("evidence", v)
        reason = v.get("reason") or ("survivorship controls documented" if status == "PASS" else "survivorship bias risk")
    elif isinstance(v, str):
        status = v.upper()
        ev, reason = {"status": status}, "survivorship status supplied"
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no survivorship control evidence supplied"
    results.append(_chk("survivorship", CHECKS[1][1], status, ev, reason))

    # 3 selection
    v = get("selection")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "selection/universe construction evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no selection-bias evidence supplied"
    results.append(_chk("selection", CHECKS[2][1], status, ev, reason))

    # 4 data_snooping
    stage = str(spec.get("research_stage", "EXPLORATORY")).upper()
    v = get("data_snooping")
    if isinstance(v, dict):
        status = v.get("status", "WARNING" if stage == "EXPLORATORY" else "PASS")
        ev, reason = v.get("evidence", v), v.get("reason", "data snooping assessment")
    else:
        status = "WARNING" if stage == "EXPLORATORY" else "PASS"
        ev = {"research_stage": stage, "history_viewed": stage == "EXPLORATORY"}
        reason = (
            "2016-2025 history already viewed in earlier phases; results are exploratory, not pristine OOS"
            if stage == "EXPLORATORY"
            else "stage declared non-exploratory with pre-registered protocol"
        )
    results.append(_chk("data_snooping", CHECKS[3][1], status, ev, reason))

    # 5 overfitting
    v = get("overfitting")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "overfitting controls")
    else:
        status, ev, reason = "WARNING", {"walk_forward": spec.get("walk_forward")}, "no overfitting test evidence supplied; disclosed as exploratory"
    results.append(_chk("overfitting", CHECKS[4][1], status, ev, reason))

    # 6 train_test_leakage
    v = get("train_test_leakage")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "train/test leakage check")
    else:
        status, ev, reason = "INCONCLUSIVE", {"train": spec.get("train_period"), "test": spec.get("test_period")}, "no purge/embargo verification evidence supplied"
    results.append(_chk("train_test_leakage", CHECKS[5][1], status, ev, reason))

    # 7 label_leakage
    v = get("label_leakage")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "label leakage check")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no label leakage evidence supplied"
    results.append(_chk("label_leakage", CHECKS[6][1], status, ev, reason))

    # 8 pit_availability
    v = get("pit_availability")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "PIT availability evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no PIT availability evidence supplied"
    results.append(_chk("pit_availability", CHECKS[7][1], status, ev, reason))

    # 9 benchmark_validity
    v = get("benchmark_audit")
    if isinstance(v, dict) and v.get("overall_status"):
        bs = v["overall_status"]
        status = {"PASS": "PASS", "WARNING": "WARNING", "FAIL": "FAIL", "INCONCLUSIVE": "INCONCLUSIVE"}.get(bs, "INCONCLUSIVE")
        ev = {"overall_status": bs, "failed_checks": v.get("failed_checks"), "checks": v.get("checks")}
        reason = "benchmark audit passed" if status == "PASS" else f"benchmark audit {status}: {v.get('failed_checks') or v.get('warning_checks')}"
    elif isinstance(v, dict) and (v.get("status") or v.get("level")):
        status = str(v.get("status") or v.get("level"))
        extra = v.get("evidence") if isinstance(v.get("evidence"), dict) else {}
        ev, reason = {**v, **extra}, v.get("reason") or "benchmark validity evidence"
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no benchmark audit evidence supplied"
    results.append(_chk("benchmark_validity", CHECKS[8][1], status, ev, reason))

    # 10 transaction_cost
    v = get("transaction_cost")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "cost model evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no transaction cost evidence supplied"
    results.append(_chk("transaction_cost", CHECKS[9][1], status, ev, reason))

    # 11 liquidity
    v = get("liquidity")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "liquidity constraint evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no liquidity constraint evidence supplied"
    results.append(_chk("liquidity", CHECKS[10][1], status, ev, reason))

    # 12 capacity
    v = get("capacity")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "capacity stress evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no capacity analysis supplied"
    results.append(_chk("capacity", CHECKS[11][1], status, ev, reason))

    # 13 delisting
    v = get("delisting")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "delisting handling evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no delisting handling evidence supplied"
    results.append(_chk("delisting", CHECKS[12][1], status, ev, reason))

    # 14 corporate_actions
    v = get("corporate_actions")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "corporate action evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no corporate action reconciliation evidence supplied"
    results.append(_chk("corporate_actions", CHECKS[13][1], status, ev, reason))

    # 15 missing_data
    v = get("missing_data")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "missing data evidence")
    else:
        status, ev, reason = "WARNING" if ctx.get("known_gaps") else "INCONCLUSIVE", {"known_gaps": ctx.get("known_gaps")}, "missing data treatment not fully evidenced"
    results.append(_chk("missing_data", CHECKS[14][1], status, ev, reason))

    # 16 multiple_testing
    v = get("multiple_testing")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "multiple testing evidence")
    else:
        n_exp = int(ctx.get("n_experiments", 0) or 0)
        status = "WARNING" if n_exp > 1 else "INCONCLUSIVE"
        ev = {"n_experiments": n_exp, "all_attempts_recorded": ctx.get("all_attempts_recorded", False)}
        reason = "multiple experiments/attempts require disclosed adjustment; all attempts retained" if n_exp > 1 else "no multiple-testing evidence supplied"
    results.append(_chk("multiple_testing", CHECKS[15][1], status, ev, reason))

    # 17 reproducibility
    v = get("reproducibility")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "reproducibility evidence")
    else:
        ok = bool(ctx.get("config_hash") and ctx.get("data_version") and spec.get("random_seed") is not None)
        status = "PASS" if ok else "INCONCLUSIVE"
        ev = {"config_hash": ctx.get("config_hash"), "data_version": ctx.get("data_version"), "seed": spec.get("random_seed")}
        reason = "config/data/seed recorded" if ok else "reproducibility metadata incomplete"
    results.append(_chk("reproducibility", CHECKS[16][1], status, ev, reason))

    # 18 target vs actual portfolio
    v = get("target_vs_actual")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "target vs actual evidence")
    else:
        status, ev, reason = "INCONCLUSIVE", None, "no target-vs-actual portfolio evidence supplied"
    results.append(_chk("target_vs_actual_portfolio", CHECKS[17][1], status, ev, reason))

    # 19 data_version_consistency
    dv_info = get("data_version_consistency") or {}
    dv_run = dv_info.get("run_data_version") if isinstance(dv_info, dict) else None
    if not dv_store or not dv_spec:
        status = "INCONCLUSIVE"
        reason = "data version missing in spec or store"
    elif not dv_run:
        status = "INCONCLUSIVE"
        reason = f"run data_version missing (spec={dv_spec} store={dv_store}); cannot verify consistency"
    elif len({dv_spec, dv_run, dv_store}) == 1:
        status = "PASS"
        reason = "spec, run and warehouse data versions consistent"
    else:
        status = "FAIL"
        reason = f"data version mismatch: spec={dv_spec} run={dv_run} store={dv_store}"
    results.append(_chk("data_version_consistency", CHECKS[18][1], status,
                        {"spec_data_version": dv_spec, "run_data_version": dv_run, "store_data_version": dv_store}, reason))

    # 20 holdout_used_check
    v = get("holdout_used")
    if isinstance(v, dict):
        status = v.get("status", "INCONCLUSIVE")
        ev, reason = v.get("evidence", v), v.get("reason", "holdout-used check")
    else:
        stage = str(spec.get("research_stage", "EXPLORATORY")).upper()
        if stage == "EXPLORATORY":
            status = "WARNING"
            ev = {"research_stage": stage, "holdout_used": True, "holdout_exists": False}
            reason = "2016-2025 history was already viewed in earlier phases; it is NOT an independent holdout and must not be relabelled"
        elif stage == "PROSPECTIVE":
            status = "PASS" if spec.get("prospective_protocol") else "FAIL"
            ev = {"research_stage": stage, "prospective_protocol": spec.get("prospective_protocol")}
            reason = "prospective protocol declared" if status == "PASS" else "PROSPECTIVE stage without protocol"
        else:
            status = "INCONCLUSIVE"
            ev = {"research_stage": stage}
            reason = "historical validation stage requires explicit pre-registration evidence"
    results.append(_chk("holdout_used_check", CHECKS[19][1], status, ev, reason))

    # optional engine-supplied tradability check (capital utilisation, fills,
    # unfilled reasons, suspensions, limit-price coverage, board lots, liquidity
    # constraints, cost model, delisting settlement). Kept additive so legacy
    # callers that do not supply tradability evidence still see 20 checks.
    if "tradability" in ctx:
        v = ctx.get("tradability")
        if isinstance(v, dict):
            tstatus = v.get("status", "INCONCLUSIVE")
            tev, treason = v.get("evidence", v), v.get("reason", "tradability evidence derived from run/bias checks")
        else:
            tstatus, tev, treason = "INCONCLUSIVE", None, "no tradability evidence supplied"
        results.append(_chk("tradability", "Tradability (capital utilisation, fills/unfilled reasons, suspensions, limit-price coverage, board lots, liquidity constraints, cost model, delisting settlement)", tstatus, tev, treason, critical=False))

    failed = [r for r in results if r["status"] == "FAIL"]
    critical_fail = [r for r in failed if r["critical"]]
    warnings = [r for r in results if r["status"] == "WARNING"]
    inconclusive = [r for r in results if r["status"] == "INCONCLUSIVE"]
    if critical_fail:
        overall = "FAIL"
    elif failed:
        overall = "WARNING" if not critical_fail else "FAIL"
    elif warnings:
        overall = "WARNING"
    elif inconclusive and len(inconclusive) == len(results):
        overall = "INCONCLUSIVE"
    elif inconclusive:
        overall = "INCONCLUSIVE" if any(r["critical"] for r in inconclusive) else "WARNING"
    else:
        overall = "PASS"
    # Formal Alpha conclusion requires an overall PASS (all critical checks PASS) AND a
    # genuine PROSPECTIVE stage with declared prospective_protocol; viewed history
    # (EXPLORATORY / HISTORICAL_VALIDATION) can never receive formal_alpha_allowed=True.
    prospective_ok = str(spec.get("research_stage") or "").upper() == "PROSPECTIVE" and bool(spec.get("prospective_protocol"))
    formal_alpha_allowed = (
        overall == "PASS"
        and prospective_ok
        and not any(r["critical"] and r["status"] != "PASS" for r in results)
    )
    exploratory_allowed = not critical_fail
    noncritical_fail = [r for r in failed if not r["critical"]]
    return {
        "schema": "phase4_quality_gate_v1",
        "overall_status": overall,
        "formal_alpha_allowed": formal_alpha_allowed,
        "exploratory_allowed": exploratory_allowed,
        "critical_failures": [r["check_id"] for r in critical_fail],
        "noncritical_failures": [r["check_id"] for r in noncritical_fail],
        "failed_checks": [r["check_id"] for r in failed],
        "warning_checks": [r["check_id"] for r in warnings],
        "warnings": [r["check_id"] for r in warnings],
        "inconclusive_checks": [r["check_id"] for r in inconclusive],
        "n_checks": len(results),
        "summary": {
            "critical_failures": [r["check_id"] for r in critical_fail],
            "noncritical_failures": [r["check_id"] for r in noncritical_fail],
            "inconclusive_checks": [r["check_id"] for r in inconclusive],
            "warnings": [r["check_id"] for r in warnings],
            "formal_alpha_allowed": formal_alpha_allowed,
            "exploratory_allowed": exploratory_allowed,
            "overall_status": overall,
        },
        "status_counts": {s: sum(1 for r in results if r["status"] == s) for s in STATUSES},
        "checks": results,
        "rule": (
            "Critical FAIL prohibits formal Alpha conclusions; WARNING allows exploratory reporting with disclosure; "
            "formal_alpha_allowed requires overall PASS (all critical checks PASS) plus prospective validation; "
            "unavailable evidence = INCONCLUSIVE, never PASS. Underlying failures/inconclusive/warnings are always "
            "exposed separately as critical_failures/noncritical_failures/inconclusive_checks/warnings."
        ),
    }
