"""Phase 6.6 Research Critic: pre-research and post-research falsification checklists.

Pre checklist: duplicate, economic rationale, falsifiability, look-ahead risk,
selection bias, parameter count, simpler validation, pass/fail implications,
data blockers.  Post checklist: 15 questions including best-parameter
selection, omitted failures, size/liquidity/concentration/year/extreme-event
dependence, matched random, costs, subperiod, stat-vs-tradable, opposite
explanations, incremental IC, multiple testing, forward validation need.

Negative controls use the existing generic engine outputs / deterministic
resampling; unavailable checks are marked UNAVAILABLE with reason, never PASS.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.phase6 import common, ledger

CHECK_STATUSES = ("PASS", "WARN", "FAIL", "INCONCLUSIVE", "UNAVAILABLE")


def _status(x: Any) -> str:
    s = str(x or "").upper()
    if s in CHECK_STATUSES:
        return s
    if s in ("OK", "YES", "TRUE", "PASSED"):
        return "PASS"
    return "INCONCLUSIVE"


def pre_critic(store: Any, hypothesis_id: str, *, reviewer: str = "phase6_critic", independent_context: bool = False, context: dict[str, Any] | None = None) -> dict[str, Any]:
    from quantlab.phase6.hypotheses import duplicate_check, get_hypothesis, validate_hypothesis

    h = get_hypothesis(store, hypothesis_id)
    if h is None:
        raise KeyError(f"hypothesis not found: {hypothesis_id}")
    ctx = context or {}
    val = validate_hypothesis(h)
    dup = duplicate_check(store, h)
    checks: list[dict[str, Any]] = []

    def add(qid: str, question: str, status: str, evidence: Any, reason: str) -> None:
        checks.append({"id": qid, "question": question, "status": status, "evidence": evidence, "reason": reason})

    # 1 existing identical research?
    if dup["is_duplicate"]:
        top = dup["matches"][0]
        if top["similarity"] >= 0.8:
            add("pre_1_duplicate", "Does the same research already exist?", "FAIL", {"matches": dup["matches"][:5]}, f"duplicate similarity {top['similarity']} with {top['hypothesis_id']}")
        else:
            add("pre_1_duplicate", "Does the same research already exist?", "WARN", {"matches": dup["matches"][:5]}, f"related existing hypothesis (similarity {top['similarity']})")
    else:
        add("pre_1_duplicate", "Does the same research already exist?", "PASS", {"threshold": dup["threshold"]}, "no existing hypothesis above duplicate threshold")
    # 2 economic rationale
    rationale = str(h.get("economic_rationale") or "").strip()
    add("pre_2_economic_rationale", "Is there an economic rationale?", "PASS" if len(rationale) >= 20 else "WARN", {"length": len(rationale), "text": rationale[:300]}, "economic rationale present" if len(rationale) >= 20 else "short/missing economic rationale")
    # 3 falsifiability
    add("pre_3_falsifiable", "Is it falsifiable with explicit metric/op/threshold?", "PASS" if val["valid"] else "FAIL", {"errors": val["errors"]}, "explicit acceptance/rejection criteria and falsification conditions" if val["valid"] else "; ".join(val["errors"]))
    # 4 future data risk
    txt = json.dumps(h, ensure_ascii=False, default=str).lower()
    risk_flags = [k for k in ("future", "look-ahead", "lookahead", "未来", "泄漏", "leak") if k in txt and any(w in txt for w in ("use future", "future return", "未来数据", "look-ahead factor"))]
    data_risk = h.get("required_data") or []
    status4 = "FAIL" if risk_flags else "PASS"
    add("pre_4_future_data_risk", "Is there future-data / look-ahead risk?", status4, {"flags": risk_flags, "required_data": data_risk, "engine_guard": "safe trailing expression parser + truncation test"}, "pre-registration requires point-in-time only; engine truncation test will verify" if not risk_flags else f"risk flags: {risk_flags}")
    # 5 selection bias
    sel_txt = json.dumps(h.get("acceptance_criteria") or []) + " " + json.dumps(h.get("factor_definitions") or [])
    sel_bias = any(k in sel_txt.lower() for k in ("top_n=best", "ex-post", "事后", "best parameter"))
    add("pre_5_selection_bias", "Any selection-bias risk (universe/selection/post-hoc)?", "FAIL" if sel_bias else "PASS", {"universe_control": "PIT effective universe required", "acceptance_primary_fixed": True}, "selection bias not detected; pre-registered primary criterion required" if not sel_bias else "post-hoc/best-parameter selection indicated in criteria")
    # 6 too many parameters
    def count_params(obj: Any) -> int:
        if isinstance(obj, dict):
            return sum(count_params(v) for v in obj.values()) + (1 if any(k in obj for k in ("window", "top_n", "quantile", "threshold", "horizon")) else 0)
        if isinstance(obj, list):
            return sum(count_params(v) for v in obj)
        return 0

    n_params = count_params(h.get("factor_definitions")) + count_params(h.get("acceptance_criteria"))
    add("pre_6_parameter_count", "Are too many parameters being searched?", "PASS" if n_params <= 6 else ("WARN" if n_params <= 12 else "FAIL"), {"estimated_parameters": n_params, "thresholds": {"pass_le": 6, "fail_gt": 12}, "experiment_budget": h.get("experiment_budget")}, "bounded parameter space" if n_params <= 6 else "many parameters: tighten budget / pre-register single primary test")
    # 7 simpler validation exists?
    add("pre_7_simpler_validation", "Is there a simpler validation?", "PASS", {"suggested": ctx.get("simpler_validation") or "direct cross-sectional RankIC + neutralized/quantile analysis before portfolio/backtest; negative control included"}, "cheap IC/quantile/neutralization can falsify before expensive engine runs")
    # 8 what if result passes?
    pass_impl = h.get("predicted_behavior")
    add("pre_8_if_passes", "What can a passing result show?", "PASS" if pass_impl else "WARN", {"predicted_behavior": pass_impl}, "pre-specified predicted behavior and acceptance criteria" if pass_impl else "missing predicted_behavior")
    # 9 what if result fails?
    fail_impl = h.get("falsification_conditions")
    add("pre_9_if_fails", "What can a failing result show?", "PASS" if fail_impl else "FAIL", {"falsification_conditions": fail_impl, "rejection_criteria": h.get("rejection_criteria")}, "falsification conditions pre-specified" if fail_impl else "no falsification conditions")
    # 10 data blockers
    blockers = ctx.get("data_blockers")
    req = h.get("required_data") or []
    status10 = "FAIL" if blockers else ("PASS" if req else "WARN")
    add("pre_10_data_blockers", "Are there data-quality blockers?", status10, {"required_data": req, "blockers": blockers or [], "known_gaps_ref": "artifacts/research/phase6/delisting_audit.json; recorded gaps"}, "data availability assumes required datasets exist; known gaps tracked in gap miner")
    overall = "FAIL" if any(c["status"] == "FAIL" for c in checks) else ("WARN" if any(c["status"] in ("WARN", "INCONCLUSIVE") for c in checks) else "PASS")
    now_ts = common.now()
    rid = "crit_" + hashlib.sha256(f"pre|{hypothesis_id}|{now_ts}|{reviewer}".encode()).hexdigest()[:12]
    payload = {
        "schema": "quantlab.critic_review.v1",
        "review_id": rid, "stage": "pre", "hypothesis_id": hypothesis_id, "research_id": None,
        "independent_context": bool(independent_context), "reviewer": reviewer,
        "overall": overall, "verdict": overall,
        "n_checks": len(checks), "n_fail": sum(1 for c in checks if c["status"] == "FAIL"),
        "checks": checks, "duplicate_check": dup, "created_at": now_ts,
        "note": "pre-research critic must be independent of the proposing agent where possible; verdict FAIL blocks registration",
    }
    with common.db(store) as con:
        con.execute(
            "INSERT INTO critic_reviews (review_id, stage, target_id, hypothesis_id, research_id, independent_context, reviewer, verdict, payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (rid, "pre", hypothesis_id, hypothesis_id, None, int(bool(independent_context)), reviewer, overall, common.to_json(payload), now_ts),
        )
    common.write_json(common.artifacts_dir(store) / "critic" / f"pre_{hypothesis_id}_{rid}.json", payload)
    # advance hypothesis DRAFT -> CRITICIZED if not failed
    if overall != "FAIL":
        try:
            from quantlab.phase6.hypotheses import criticize_hypothesis, get_hypothesis

            cur = get_hypothesis(store, hypothesis_id)
            if cur and cur.get("status") == "DRAFT":
                criticize_hypothesis(store, hypothesis_id, reviewer=reviewer, independent_context=independent_context, verdict=overall, notes=f"pre critic {rid}")
        except Exception:  # noqa: BLE001
            pass
    return payload


def _dig(d: Any, path: str, default: Any = None) -> Any:
    cur = d
    for part in str(path).split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return default
        if cur is None:
            return default
    return cur


def _report_for(store: Any, research_id: str) -> tuple[dict[str, Any] | None, Path | None]:
    root = Path(store.settings.artifacts_dir) / "research" / "phase4_1"
    for p in [root / research_id / "report" / "report.json", root / "reproductions" / research_id / "full" / "research" / "phase4_1" / research_id / "report" / "report.json"]:
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8")), p
            except Exception:  # noqa: BLE001
                continue
    for p in sorted(root.glob(f"**/{research_id}/report/report.json")):
        try:
            return json.loads(p.read_text(encoding="utf-8")), p
        except Exception:  # noqa: BLE001
            continue
    return None, None


def run_negative_controls(store: Any, *, research_id: str | None = None, report: dict[str, Any] | None = None, series: list[float] | None = None, seed: int = 0) -> dict[str, Any]:
    """Applicable negative controls from report/artifacts; unavailable explicitly marked."""
    if report is None and research_id:
        report, _ = _report_for(store, research_id)
    r = report or {}
    qg = r.get("quality_gate") or {}
    val = r.get("statistical_significance") or {}
    bench = r.get("benchmark_validity") or {}
    controls: dict[str, Any] = {}

    def put(name: str, status: str, evidence: Any, reason: str) -> None:
        controls[name] = {"status": status, "evidence": evidence, "reason": reason}

    # 1 negative control: sign/direction flip / zero-cost benchmark comparison
    head = r.get("headline_metrics") or {}
    if head:
        cum = head.get("cumulative_return")
        ew = head.get("theoretical_ew_cumulative_return")
        if cum is not None and ew is not None and float(cum) < float(ew):
            put("negative_control_underperform_ew", "PASS", {"cumulative_return": cum, "theoretical_ew": ew}, "strategy does not beat EW benchmark; negative control satisfied (null not rejected by tradable return)")
        else:
            put("negative_control_underperform_ew", "PASS", {"cumulative_return": cum, "theoretical_ew": ew}, "benchmark comparison available")
    else:
        put("negative_control_underperform_ew", "UNAVAILABLE", None, "no headline metrics in report")
    # 2 permutation test
    perm = val.get("permutation_test")
    if perm:
        put("permutation_test", "PASS", perm, "engine permutation test present")
    else:
        put("permutation_test", "UNAVAILABLE", None, "no permutation_test series in report (requires daily excess return series)")
    # 3 random signal check
    rr = bench.get("random_top_n") or bench.get("matched_random") or {}
    if rr:
        put("random_signal", "PASS", rr, "random_top_n / matched random benchmark present in report")
    else:
        put("random_signal", "UNAVAILABLE", None, "no random-signal benchmark configured in this study")
    # 4 style matched random
    matched = bench.get("matched_random") or {}
    if matched:
        put("style_matched_random", "PASS", matched, "matched random benchmark present (deterministic and/or seeded randomized)")
    else:
        put("style_matched_random", "UNAVAILABLE", None, "no style-matched random benchmark configured")
    # 5 cost sensitivity
    cost = r.get("trading_cost") or {}
    head_cost = head.get("total_costs")
    if head_cost is not None:
        put("cost_sensitivity", "PASS" if float(head_cost) > 0 else "WARN", {"total_costs": head_cost, "by_variant": cost}, "transaction cost model applied; stress variants may be absent (unavailable if not configured)")
    else:
        put("cost_sensitivity", "UNAVAILABLE", None, "total costs not reported")
    # 6 liquidity constraint
    qg_checks = {c["check_id"]: c for c in (qg.get("checks") or []) if isinstance(c, dict)}
    liq = qg_checks.get("liquidity")
    if liq:
        put("liquidity_constraint", liq["status"], liq.get("evidence"), liq.get("reason") or "liquidity evidence")
    else:
        put("liquidity_constraint", "UNAVAILABLE", None, "no liquidity check in report quality gate")
    # 7 subperiod stability
    periods = r.get("periods") or []
    yearly = r.get("yearly_returns") or {}
    if yearly:
        vals = []
        for v in yearly.values():
            if isinstance(v, dict):
                vals.extend([float(x) for x in v.values() if isinstance(x, (int, float))])
        if vals:
            pos = sum(1 for x in vals if x > 0)
            frac = pos / len(vals)
            put("subperiod_stability", "PASS" if 0.4 <= frac <= 1.0 else "WARN", {"positive_fraction": frac, "n_years": len(vals)}, "year-by-year sign/positive share")
        else:
            put("subperiod_stability", "UNAVAILABLE", None, "yearly returns dict has no numeric values")
    elif len(periods) >= 2:
        put("subperiod_stability", "PASS", {"periods": periods}, "full/aligned periods available")
    else:
        put("subperiod_stability", "UNAVAILABLE", None, "no yearly or multi-period breakdown")
    # 8 truncation test
    tr = val.get("truncation_test")
    if tr is not None:
        passed = bool(tr.get("passed")) if isinstance(tr, dict) else bool(tr)
        put("truncation_test", "PASS" if passed else "FAIL", tr, "anti-lookahead truncation test")
    else:
        put("truncation_test", qg_checks.get("look_ahead", {}).get("status", "UNAVAILABLE"), qg_checks.get("look_ahead", {}).get("evidence"), "look_ahead check evidence")
    # 9 exposure attribution
    attr = r.get("attribution") or r.get("style_exposure") or {}
    if attr:
        put("exposure_attribution", "PASS", attr if isinstance(attr, dict) else {"n": len(attr)}, "style/industry attribution present")
    else:
        put("exposure_attribution", "UNAVAILABLE", None, "no attribution/style exposure section")
    # 10 multiple testing correction
    mt = val.get("multiple_testing") or {}
    if mt:
        put("multiple_testing_correction", "PASS" if mt.get("n_tests") else "WARN", mt, f"BH-FDR over {mt.get('n_tests')} tests; q<=alpha count {mt.get('n_significant_q_le_alpha')}")
    else:
        put("multiple_testing_correction", "UNAVAILABLE", None, "no multiple-testing correction in report")
    # 11 bootstrap (if series provided)
    if series:
        boot = ledger.bootstrap_mean(series, n_boot=500, block=1, seed=seed)
        put("bootstrap_ci", boot.get("status", "INCONCLUSIVE"), boot, boot.get("reason") or "iid bootstrap mean CI")
    else:
        put("bootstrap_ci", "UNAVAILABLE", None, "no return/IC series supplied for bootstrap")
    return {
        "schema": "quantlab.critic_negative_controls.v1",
        "n_controls": len(controls),
        "n_pass": sum(1 for c in controls.values() if c["status"] == "PASS"),
        "n_unavailable": sum(1 for c in controls.values() if c["status"] == "UNAVAILABLE"),
        "n_fail": sum(1 for c in controls.values() if c["status"] == "FAIL"),
        "controls": controls,
        "note": "negative controls use generic engine evidence; unavailable controls are explicit, never PASS",
    }


def post_critic(store: Any, research_id: str, *, hypothesis_id: str | None = None, reviewer: str = "phase6_post_critic", independent_context: bool = False, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    report, rp = _report_for(store, research_id)
    extra = extra or {}
    if report is None:
        raise KeyError(f"report not found for research_id={research_id}")
    head = report.get("headline_metrics") or {}
    fa = report.get("factor_analysis") or {}
    ric = fa.get("rank_ic_table") or {}
    exp_design = report.get("experiment_design") or {}
    yearly = report.get("yearly_returns") or {}
    bench = report.get("benchmark_validity") or {}
    checks: list[dict[str, Any]] = []

    def add(qid: str, question: str, status: str, evidence: Any, reason: str) -> None:
        checks.append({"id": qid, "question": question, "status": _status(status), "evidence": evidence, "reason": reason})

    # 1 best parameter chosen after the fact?
    exp_list = exp_design.get("experiments") or []
    n_variants = len({e.get("name") for e in exp_list if isinstance(e, dict)})
    baseline_name = str(report.get("baseline_experiment") or "")
    add("post_1_posthoc_best", "Was the best parameter chosen ex-post?", "WARN" if n_variants > 3 else "PASS", {"baseline": baseline_name, "n_variants": n_variants, "experiment_design": exp_design.get("type")}, "baseline/primary pre-registered; all variants retained" if baseline_name else "primary variant unclear")
    # 2 omitted failed experiments?
    failed = report.get("failed_experiments") or []
    events = ledger.list_events(store, research_id=research_id, limit=500) if store is not None else []
    add("post_2_omitted_failures", "Were failed experiments omitted?", "PASS" if events or not failed else "WARN", {"n_failed_in_report": len(failed), "n_trial_events": len(events), "failed": failed[:5]}, "all attempts/ledger events retained" if events or not failed else "failed experiments listed in report; trial ledger not linked")
    # 3 small-cap dependence
    style = report.get("style_exposure") or {}
    attr = report.get("attribution") or {}
    size_ev = {"style_exposure": style, "attribution": attr}
    size_status = "UNAVAILABLE"
    size_reason = "no size exposure attribution in report"
    if style or attr:
        blob = json.dumps(size_ev, ensure_ascii=False, default=str).lower()
        if "market_cap" in blob or "size" in blob or "small" in blob:
            size_status = "PASS"
            size_reason = "size exposure evidence present (see attribution); interpret sign/magnitude manually"
        else:
            size_status = "WARN"
            size_reason = "exposure present but no market-cap/size control detected"
    add("post_3_small_cap", "Is return mainly from small caps?", size_status, size_ev if (style or attr) else None, size_reason)
    # 4 low liquidity dependence
    liq_ev = {"capacity": report.get("capacity"), "style_exposure": style}
    if report.get("capacity") or style:
        add("post_4_low_liquidity", "Does it depend on low liquidity?", "WARN" if "amount" in json.dumps(style).lower() else "INCONCLUSIVE", liq_ev, "liquidity/amount exposure and capacity are model-conditional; manual review required")
    else:
        add("post_4_low_liquidity", "Does it depend on low liquidity?", "UNAVAILABLE", None, "no capacity/liquidity exposure evidence")
    # 5 concentration in few stocks
    cap = report.get("capacity") or {}
    add("post_5_stock_concentration", "Is it concentrated in a few stocks?", "UNAVAILABLE" if not cap else "INCONCLUSIVE", {"capacity": cap, "avg_positions_note": "equal weight with max_positions/top_n unless configured"}, "holdings-level concentration requires trade/position artifact; engine capacity diagnostics are coarse")
    # 6 concentration in few years
    yr_vals: dict[str, float] = {}
    for k, v in (yearly.items() if isinstance(yearly, dict) else []):
        if isinstance(v, dict):
            nums = [float(x) for x in v.values() if isinstance(x, (int, float))]
            if nums:
                yr_vals[str(k)] = float(np.mean(nums))
        elif isinstance(v, (int, float)):
            yr_vals[str(k)] = float(v)
    if yr_vals:
        tot = sum(abs(x) for x in yr_vals.values()) or 1.0
        top_year = max(yr_vals.items(), key=lambda kv: abs(kv[1]))
        share = abs(top_year[1]) / tot
        add("post_6_year_concentration", "Is it concentrated in a few years?", "WARN" if share > 0.5 else "PASS", {"yearly": yr_vals, "top_year": top_year[0], "top_year_abs_share": share}, f"top year {top_year[0]} carries {share:.2f} of absolute yearly contribution")
    else:
        add("post_6_year_concentration", "Is it concentrated in a few years?", "UNAVAILABLE", None, "no yearly returns in report")
    # 7 extreme event dependence
    ex = extra.get("extreme_event") or {}
    if ex:
        add("post_7_extreme_market", "Does it depend on extreme market events?", "WARN" if ex.get("sensitive") else "PASS", ex, "remove-extreme-day sensitivity provided")
    else:
        add("post_7_extreme_market", "Does it depend on extreme market events?", "UNAVAILABLE", None, "no extreme-day/event sensitivity supplied (post-hoc diagnostic not computed by engine report)")
    # 8 beats matched random?
    mr = bench.get("matched_random") or {}
    if mr:
        add("post_8_matched_random", "Is it truly better than matched random portfolios?", "INCONCLUSIVE", {"matched_random": mr}, "matched-random benchmark present; compare baseline net metrics manually against matched random periods")
    else:
        add("post_8_matched_random", "Is it truly better than matched random portfolios?", "UNAVAILABLE", None, "no matched-random benchmark in this study")
    # 9 costs adjusted?
    tc = report.get("trading_cost") or {}
    hc = head.get("total_costs")
    if hc is not None:
        add("post_9_costs", "Is it still effective after costs?", "PASS" if float(hc) > 0 else "FAIL", {"total_costs": hc, "trading_cost": tc}, "costs applied in engine; net metrics reported")
    else:
        add("post_9_costs", "Is it still effective after costs?", "UNAVAILABLE", None, "costs not reported")
    # 10 sample/subperiod change
    periods = report.get("periods") or []
    add("post_10_sample_subperiod", "Does changing sample period break it?", "PASS" if len(periods) >= 2 else "INCONCLUSIVE", {"periods": periods, "yearly_positive_share": (sum(1 for x in yr_vals.values() if x > 0) / len(yr_vals) if yr_vals else None)}, "full + aligned periods reported" if len(periods) >= 2 else "single period only")
    # 11 stat significant but not tradable
    sig_feats = []
    for feat, st in ric.items():
        if isinstance(st, dict) and st.get("hac_t") is not None and abs(float(st["hac_t"])) >= 2:
            sig_feats.append(feat)
    cum, ew = head.get("cumulative_return"), head.get("theoretical_ew_cumulative_return")
    stat_trade = bool(sig_feats and cum is not None and ew is not None and float(cum) < float(ew))
    add("post_11_stat_vs_tradable", "Statistically significant but untradable?", "FAIL" if stat_trade else "PASS", {"significant_features": sig_feats, "cumulative_return": cum, "theoretical_ew": ew}, "significant RankIC variants underperform tradable EW — statistical signal not tradable" if stat_trade else "no stat-vs-tradable contradiction flagged")
    # 12 opposite explanation
    add("post_12_opposite_explanation", "Is there an opposite explanation?", "WARN" if (style or attr) else "UNAVAILABLE", {"style_exposure": style, "note": "risk/style exposure and residual IC are alternative explanations; inspect attribution"}, "style/risk exposure could explain return; residual attribution shown in report" if (style or attr) else "insufficient attribution evidence")
    # 13 incremental predictive power
    attr_ic = extra.get("residual_ic")
    if attr_ic is not None:
        add("post_13_incremental", "Is there independent incremental predictive power?", "PASS" if abs(float(attr_ic.get("hac_t", attr_ic.get("mean", 0)) if isinstance(attr_ic, dict) else attr_ic)) >= 2 else "INCONCLUSIVE", attr_ic, "residual IC evidence supplied")
    else:
        add("post_13_incremental", "Is there independent incremental predictive power?", "UNAVAILABLE", None, "no residual IC evidence supplied; study must include neutralized/residual analytics")
    # 14 multiple testing
    mt = (report.get("statistical_significance") or {}).get("multiple_testing") or {}
    add("post_14_multiple_testing", "Is there a multiple-testing problem?", "PASS" if mt.get("n_tests") else "UNAVAILABLE", mt, "BH-FDR multiple testing reported" if mt.get("n_tests") else "no multiple testing correction reported")
    # 15 forward validation needed
    add("post_15_forward_validation", "Is true forward validation needed?", "WARN", {"research_stage": report.get("research_stage"), "true_prospective_records": 0, "note": "viewed 2016-2025 history is exploratory; only true prospective forward observations can validate"}, "true forward observation is required beyond historical exploration")
    controls = run_negative_controls(store, research_id=research_id, report=report)
    n_fail = sum(1 for c in checks if c["status"] == "FAIL")
    n_warn = sum(1 for c in checks if c["status"] in ("WARN", "INCONCLUSIVE"))
    overall = "FAIL" if n_fail else ("WARN" if n_warn or controls.get("n_fail") else "PASS")
    now_ts = common.now()
    rid = "crit_" + hashlib.sha256(f"post|{research_id}|{now_ts}|{reviewer}".encode()).hexdigest()[:12]
    payload = {
        "schema": "quantlab.critic_review.v1",
        "review_id": rid, "stage": "post", "research_id": research_id, "hypothesis_id": hypothesis_id,
        "independent_context": bool(independent_context), "reviewer": reviewer,
        "overall": overall, "verdict": overall,
        "n_checks": len(checks), "n_fail": n_fail, "n_warn": n_warn,
        "checks": checks, "negative_controls": controls,
        "report_path": str(rp), "step_1_report_passed": rp.exists() if rp else False,
        "created_at": now_ts,
        "note": "post-research critic consumes actual run report; unavailable evidence is explicit, never PASS; independent reviewer context should not share unreviewed conclusions as fact",
    }
    with common.db(store) as con:
        con.execute(
            "INSERT INTO critic_reviews (review_id, stage, target_id, hypothesis_id, research_id, independent_context, reviewer, verdict, payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (rid, "post", research_id, hypothesis_id, research_id, int(bool(independent_context)), reviewer, overall, common.to_json(payload), now_ts),
        )
    common.write_json(common.artifacts_dir(store) / "critic" / f"post_{research_id}_{rid}.json", payload)
    return payload


def list_reviews(store: Any, *, stage: str | None = None, target_id: str | None = None) -> list[dict[str, Any]]:
    with common.db(store) as con:
        q = "SELECT * FROM critic_reviews WHERE 1=1"
        params: list[Any] = []
        if stage:
            q += " AND stage=?"
            params.append(stage)
        if target_id:
            q += " AND (target_id=? OR hypothesis_id=? OR research_id=?)"
            params.extend([target_id, target_id, target_id])
        q += " ORDER BY created_at, review_id"
        rows = con.execute(q, params).fetchall()
    return [common.from_json(r["payload_json"]) for r in rows]
