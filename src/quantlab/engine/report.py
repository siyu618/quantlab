"""Generic Phase 4.1 report payload builder + deterministic writer.

Reuses the Phase 4 26-section offline renderer (``quantlab.agent.report``).
The payload is built only from execution artifacts (no hardcoded numbers, no
study identity checks); report regeneration from recorded artifacts is
byte-identical and report style/config changes never invalidate backtests.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from quantlab.agent.report import write_report as _write_report


def _f(x: Any) -> float | None:
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _pct(x: Any) -> str:
    v = _f(x)
    return "—" if v is None else f"{v * 100:.2f}%"


def build_payload(
    spec: dict[str, Any],
    plan: dict[str, Any],
    results: dict[str, Any],
    *,
    review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the 26-section report payload from execution results."""
    sp = spec["spec"]
    md = spec["metadata"]
    exps: dict[str, Any] = results.get("experiments", {})
    analytics: dict[str, Any] = results.get("analytics", {})
    benchmarks: dict[str, Any] = results.get("benchmarks", {})
    validation: dict[str, Any] = results.get("validation", {})
    qg: dict[str, Any] = results.get("quality_gate", {})
    acceptance: dict[str, Any] = results.get("acceptance", {})
    exp_plan = plan.get("experiment_plan", {})

    period_names = [p["name"] for p in exp_plan.get("periods", [])] or ["full"]
    primary_period = "full" if "full" in period_names else period_names[0]

    # name -> experiment record for primary period (and all periods table)
    by_id = exps.get("by_id", {})
    exp_meta = {e["experiment_id"]: e for e in exp_plan.get("experiments", [])}
    labels: dict[str, str] = {}
    records: dict[str, dict[str, Any]] = {}
    for eid, meta in exp_meta.items():
        recs = by_id.get(eid, {})
        for pname, rec in recs.items():
            label = meta["name"] if len(period_names) == 1 else f"{meta['name']} [{pname}]"
            records[label] = rec
            labels[eid] = meta["name"]
            break
    # all period records for tables
    table_headers = ["Experiment", "Period", "Status", "Cumulative", "Annualized", "Sharpe", "MaxDD", "Vol", "Costs", "Turnover", "Avg cash", "Trades"]
    table_rows = []
    for e in exp_plan.get("experiments", []):
        for pname in period_names:
            rec = by_id.get(e["experiment_id"], {}).get(pname)
            if rec is None:
                table_rows.append([e["name"], pname, "MISSING", "—", "—", "—", "—", "—", "—", "—", "—", "—"])
                continue
            m = rec.get("metrics") or {}
            table_rows.append([
                e["name"], pname, rec.get("status", "?"),
                _pct(m.get("cumulative_return")), _pct(m.get("annualized_return")),
                f"{_f(m.get('sharpe')):.3f}" if _f(m.get("sharpe")) is not None else "—",
                _pct(m.get("max_drawdown")), _pct(m.get("annualized_volatility")),
                f"{_f(m.get('total_costs')):,.0f}" if _f(m.get("total_costs")) is not None else "—",
                f"{_f(m.get('turnover_annualized')):.2f}" if _f(m.get("turnover_annualized")) is not None else "—",
                f"{_f(rec.get('avg_cash_weight')):.3f}" if _f(rec.get("avg_cash_weight")) is not None else "—",
                str(m.get("trade_count") if m.get("trade_count") is not None else m.get("n_trades") or "—"),
            ])

    # NAV series for primary period
    nav_dates: list[str] = []
    nav_series: dict[str, list[float]] = {}
    yearly: dict[str, dict[str, float]] = {}
    mdd: dict[str, Any] = {}
    rolling: dict[str, Any] = {}
    for e in exp_plan.get("experiments", []):
        rec = by_id.get(e["experiment_id"], {}).get(primary_period)
        if rec is None or rec.get("status") != "ok":
            continue
        label = e["name"]
        dates = rec.get("nav_dates") or []
        nav = rec.get("nav_values") or []
        if dates and nav:
            if not nav_dates:
                nav_dates = dates
            base = float(nav[0]) if nav[0] else 1.0
            nav_series[label] = [float(v) / base for v in nav]
            mdd[label] = (rec.get("metrics") or {}).get("max_drawdown")
            yearly[label] = rec.get("yearly_returns") or {}
            rolling[label] = (rec.get("daily_summary") or {}).get("rolling_metrics") or {}
    excess_series: dict[str, list[float]] = {}
    excess_rows: list[list[Any]] = []
    for e in exp_plan.get("experiments", []):
        rec = by_id.get(e["experiment_id"], {}).get(primary_period)
        if rec is None or rec.get("status") != "ok":
            continue
        active = (rec.get("daily_summary") or {}).get("active_vs_ew") or rec.get("active_plus") or {}
        if active:
            excess_rows.append([
                e["name"], _pct(active.get("excess_annualized_vs_ew")),
                _pct(active.get("tracking_error_vs_ew")),
                f"{_f(active.get('information_ratio_vs_ew')):.3f}" if _f(active.get("information_ratio_vs_ew")) is not None else "—",
                f"{_f(active.get('hit_rate_vs_ew')):.3f}" if _f(active.get("hit_rate_vs_ew")) is not None else "—",
            ])
        nav = rec.get("nav_values") or []
        dates = rec.get("nav_dates") or []
        # prefer engine benchmark_ew_nav if recorded
        ew = rec.get("ew_nav_values") or []
        if nav and ew and len(nav) == len(ew):
            from itertools import accumulate  # noqa: F401

            base_n = float(nav[0])
            base_e = float(ew[0])
            excess_series[e["name"]] = [float(a) / base_n - float(b) / base_e for a, b in zip(nav, ew, strict=False)]

    # factor analysis
    rank_ic_table: dict[str, Any] = {}
    quantile_table: dict[str, Any] = {}
    ic_by_feature = analytics.get("ic", {})
    for feat, per_period in ic_by_feature.items():
        ent = per_period.get(primary_period)
        if ent:
            rank_ic_table[feat] = ent.get("rank_ic") or {}
    q_by_feature = analytics.get("quantiles", {})
    for feat, per_period in q_by_feature.items():
        ent = per_period.get(primary_period)
        if ent:
            quantile_table[feat] = ent

    # exposures / attribution
    style_exp: dict[str, Any] = {}
    ind_exp: dict[str, Any] = {}
    attr: dict[str, Any] = {}
    exposure = analytics.get("exposure", {})
    for feat, per_period in exposure.items():
        ent = per_period.get(primary_period)
        if ent:
            style_exp[feat] = ent.get("exposure_percentile_vs_universe") or {}
            ind_exp[feat] = ent.get("top_industries") or []
    attribution = analytics.get("attribution", {})
    for feat, per_period in attribution.items():
        ent = per_period.get(primary_period)
        if ent:
            attr[feat] = ent

    trading_cost: dict[str, Any] = {}
    capacity: dict[str, Any] = {}
    style_exposure_by_exp: dict[str, Any] = {}
    for e in exp_plan.get("experiments", []):
        rec = by_id.get(e["experiment_id"], {}).get(primary_period)
        if rec is None or rec.get("status") != "ok":
            continue
        m = rec.get("metrics") or {}
        trading_cost[e["name"]] = {
            k: m.get(k) for k in ("total_costs", "commission", "stamp_duty", "transfer_fee", "slippage_cost", "turnover_annualized", "trade_count", "n_trades")
        }
        capacity[e["name"]] = rec.get("capacity") or {}
        style_exposure_by_exp[e["name"]] = rec.get("exposures") or {}

    stat_sig = {
        "rank_ic": rank_ic_table,
        "multiple_testing": analytics.get("multiple_testing"),
        "bootstrap": analytics.get("bootstrap"),
        "permutation_test": analytics.get("permutation_test"),
        "truncation_test": validation.get("truncation_test"),
        "acceptance_criteria": acceptance,
    }

    # failed experiments: errors or negative outcomes flagged by acceptance/rejection
    failed: list[dict[str, Any]] = []
    for e in exp_plan.get("experiments", []):
        for pname in period_names:
            rec = by_id.get(e["experiment_id"], {}).get(pname)
            if rec is None:
                failed.append({"experiment": e["name"], "period": pname, "reason": "not produced"})
            elif rec.get("status") != "ok":
                failed.append({"experiment": e["name"], "period": pname, "reason": str(rec.get("error") or rec.get("status"))})
    criteria_evals = (acceptance or {}).get("evaluations") or []
    for ev in criteria_evals:
        if ev.get("kind") == "metric" and ev.get("passed") is False:
            failed.append({"experiment": "acceptance/rejection criterion", "period": primary_period, "reason": f"{ev.get('metric')} {ev.get('op')} {ev.get('value')} (observed {ev.get('observed')})"})

    # headline metrics: primary baseline experiment on primary period
    headline: dict[str, Any] = {}
    for e in exp_plan.get("experiments", []):
        if e["source"] == "baseline" or not headline:
            rec = by_id.get(e["experiment_id"], {}).get(primary_period)
            if rec and rec.get("status") == "ok":
                m = rec.get("metrics") or {}
                headline = {
                    "experiment": e["name"],
                    "cumulative_return": m.get("cumulative_return"),
                    "annualized_return": m.get("annualized_return"),
                    "sharpe": m.get("sharpe"),
                    "max_drawdown": m.get("max_drawdown"),
                    "annualized_volatility": m.get("annualized_volatility"),
                    "total_costs": m.get("total_costs"),
                }
                break
    ew_bench = (benchmarks.get("theoretical_equal_weight") or {}).get(primary_period)
    headline["theoretical_ew_cumulative_return"] = ((ew_bench or {}).get("metrics") or {}).get("cumulative_return")
    headline["plan_hash"] = plan.get("plan_hash")

    # conclusion (dynamic from observed numbers only)
    conclusion = _conclusion_text(spec, headline, acceptance, rank_ic_table, qg, validation)

    baseline_name = headline.get("experiment", "baseline")
    data_quality = results.get("data_audit") or {}
    universe_info = results.get("universe") or {}
    bench_validity = {
        "theoretical_equal_weight": {p: (benchmarks.get("theoretical_equal_weight") or {}).get(p) for p in period_names},
        "indices": {k: {p: v.get(p) for p in period_names} for k, v in (benchmarks.get("indices") or {}).items()},
        "random_top_n": {p: (benchmarks.get("random_top_n") or {}).get(p) for p in period_names},
        "matched_random": results.get("matched_random_summary") or {},
        "benchmark_audits": validation.get("benchmark_audit") or {},
    }

    hypotheses = {
        "H1": sp["hypothesis"],
        "H0": sp["null_hypothesis"],
        "economic_rationale": sp["economic_rationale"],
    }
    limitations = list(results.get("known_limitations") or _default_limitations(spec, results))
    payload = {
        "research_id": md["id"],
        "title": sp["reporting"].get("title") or md["name"],
        "version": md["version"],
        "research_stage": sp["research_stage"],
        "data_version": sp["data"]["version"],
        "plan_hash": plan.get("plan_hash"),
        "spec_hash": plan.get("spec_hash"),
        "executive_summary": _exec_summary(spec, headline, qg, acceptance),
        "headline_metrics": headline,
        "quality_gate": qg,
        "review": review or {"status": "pending-review", "verdict": None},
        "independent_review": review or {"status": "pending-review", "verdict": None},
        "research_question": sp["question"],
        "hypotheses": hypotheses,
        "data_quality": data_quality,
        "universe": universe_info,
        "experiment_design": {
            "type": exp_plan.get("type"),
            "n_experiments": len(exp_plan.get("experiments", [])),
            "periods": exp_plan.get("periods"),
            "stats": exp_plan.get("stats"),
            "experiments": [
                {"experiment_id": e["experiment_id"], "name": e["name"], "source": e["source"], "parameter": e.get("parameter"), "value": e.get("value"), "period": e["period"]}
                for e in exp_plan.get("experiments", [])
            ],
            "unrun": exp_plan.get("unrun", []),
        },
        "benchmark_validity": bench_validity,
        "factor_analysis": {"rank_ic_table": rank_ic_table, "quantiles": quantile_table},
        "nav_series": {
            "dates": nav_dates,
            "series": nav_series,
            "table": {"headers": table_headers, "rows": table_rows},
        },
        "excess_return": {
            "dates": nav_dates,
            "series": excess_series,
            "table": {"headers": ["Experiment", "Excess ann vs EW", "Tracking error", "IR", "Hit rate"], "rows": excess_rows},
        },
        "max_drawdown": mdd,
        "yearly_returns": yearly,
        "rolling_sharpe": rolling,
        "style_exposure": style_exposure_by_exp or style_exp,
        "industry_exposure": ind_exp,
        "trading_cost": trading_cost,
        "capacity": capacity,
        "attribution": attr,
        "robustness": {
            "table": {"headers": table_headers, "rows": table_rows},
            "parameter_bindings_count": len(plan.get("parameter_bindings", [])),
            "experiments_total": len(exp_plan.get("experiments", [])),
        },
        "statistical_significance": stat_sig,
        "failed_experiments": failed,
        "quality_gate_full": qg,
        "conclusion": conclusion,
        "answers": _answers(spec, headline, rank_ic_table, acceptance, validation),
        "known_limitations": limitations,
        "next_directions": _next_directions(spec, acceptance, validation),
        "reproduce_commands": [
            "uv run quantlab research validate --config <spec.yaml> --json",
            "uv run quantlab research compile --config <spec.yaml> --json",
            "uv run quantlab research run --config <spec.yaml> --json",
            f"uv run quantlab research report --id {md['id']} --json",
            "uv run quantlab artifact lineage --id <artifact_id> --json",
        ],
        "primary_period": primary_period,
        "periods": period_names,
        "baseline_experiment": baseline_name,
    }
    return payload


def _default_limitations(spec: dict[str, Any], results: dict[str, Any]) -> list[str]:
    lims = [
        "2016-2025 (and 2019-07..2025-12) history has already been viewed in earlier phases; results are EXPLORATORY, not true out-of-sample.",
        "ST history is legacy SZSE-only; SH/BJ ST unknown is kept in research mode and explicitly flagged.",
        "float shares for 2016+ delisted SH/SZ symbols use Tencent turnover-implied estimates (overlay, never official).",
        "historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact are unavailable; capacity numbers are model-conditional.",
        "true prospective shadow record count = 0; no broker/live orders.",
    ]
    note = spec["spec"]["reporting"].get("note")
    if note:
        lims.append(str(note))
    return lims


def _exec_summary(spec: dict[str, Any], headline: dict[str, Any], qg: dict[str, Any], acceptance: dict[str, Any]) -> str:
    md = spec["metadata"]
    sp = spec["spec"]
    parts = [
        f"{md['name']} ({md['id']}, {sp['research_stage']}): baseline {headline.get('experiment', 'n/a')} "
        f"cumulative return {_pct(headline.get('cumulative_return'))}, "
        f"Sharpe {_f(headline.get('sharpe')) if _f(headline.get('sharpe')) is not None else 'n/a'}, "
        f"max drawdown {_pct(headline.get('max_drawdown'))} vs theoretical EW {_pct(headline.get('theoretical_ew_cumulative_return'))}.",
        f"Quality gate: {qg.get('overall_status', 'n/a')} (formal_alpha_allowed={qg.get('formal_alpha_allowed')}).",
    ]
    if acceptance:
        parts.append(f"Acceptance criteria: {acceptance.get('status', 'n/a')} ({acceptance.get('n_metric_passed', 0)} passed / {acceptance.get('n_metric_failed', 0)} failed metric criteria; {acceptance.get('n_textual', 0)} textual criteria recorded).")
    return " ".join(parts)


def _conclusion_text(spec: dict[str, Any], headline: dict[str, Any], acceptance: dict[str, Any], rank_ic: dict[str, Any], qg: dict[str, Any], validation: dict[str, Any]) -> str:
    ic_bits = []
    for feat, s in sorted(rank_ic.items()):
        ic_bits.append(f"{feat}: RankIC {_f(s.get('mean_rank_ic')):.4f} (HAC t {_f(s.get('hac_t')):.2f})" if _f(s.get("mean_rank_ic")) is not None and _f(s.get("hac_t")) is not None else f"{feat}: insufficient observations")
    tr = validation.get("truncation_test") or {}
    tr_txt = "passed" if tr.get("passed") else ("not run" if not tr else "FAILED")
    return (
        f"Exploratory conclusion for {spec['metadata']['id']}: baseline cumulative return {_pct(headline.get('cumulative_return'))} "
        f"vs theoretical EW {_pct(headline.get('theoretical_ew_cumulative_return'))}. "
        + ("; ".join(ic_bits) + ". " if ic_bits else "No quantitative IC computed. ")
        + f"Pre-registered metric criteria: {acceptance.get('status', 'n/a')}. "
        + f"Anti-lookahead truncation test: {tr_txt}. "
        + f"Quality gate {qg.get('overall_status', 'n/a')} (formal_alpha_allowed={qg.get('formal_alpha_allowed')}; exploratory_allowed={qg.get('exploratory_allowed')}). "
        + "All results are historical simulations on viewed data; no formal Alpha or true prospective validation is claimed."
    )


def _answers(spec: dict[str, Any], headline: dict[str, Any], rank_ic: dict[str, Any], acceptance: dict[str, Any], validation: dict[str, Any]) -> dict[str, str]:
    return {
        "Baseline cumulative return": _pct(headline.get("cumulative_return")),
        "Theoretical EW benchmark": _pct(headline.get("theoretical_ew_cumulative_return")),
        "Rank IC summary": "; ".join(f"{k}={_f(v.get('mean_rank_ic'))}" for k, v in sorted(rank_ic.items()) if _f(v.get("mean_rank_ic")) is not None) or "n/a",
        "Metric acceptance": str(acceptance.get("status", "n/a")),
        "Truncation test": "passed" if (validation.get("truncation_test") or {}).get("passed") else "n/a",
        "Research stage": spec["spec"]["research_stage"],
    }


def _next_directions(spec: dict[str, Any], acceptance: dict[str, Any], validation: dict[str, Any]) -> list[str]:
    out = [
        "Pre-register a true prospective shadow evaluation before the next target open; never backfill as prospective.",
        "Search research memory before extending this question; keep all failed variants.",
    ]
    if acceptance.get("status") == "FAIL":
        out.append("Treat the pre-registered criteria as not met; do not tune the same hypothesis on viewed history.")
    if not (validation.get("truncation_test") or {}).get("passed"):
        out.append("Investigate the look-ahead/truncation failure before interpreting results.")
    return out


def write_v2_report(payload: dict[str, Any], out_dir: Path | str, *, formats: list[str] | None = None) -> dict[str, Any]:
    res = _write_report(payload, out_dir)
    formats = formats or ["html", "markdown", "json"]
    paths = res.get("artifacts", {})
    if formats and set(formats) != {"html", "markdown", "json"}:
        # remove formats not requested
        keep = {f: paths.get(f) for f in formats if f in paths}
        for f, p in list(paths.items()):
            if f not in formats and p and Path(p).exists():
                Path(p).unlink()
        res["artifacts"] = keep
    return res


__all__ = ["build_payload", "write_v2_report"]
