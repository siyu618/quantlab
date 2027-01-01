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


def _bench_period(entry: Any, pname: str) -> Any:
    if not isinstance(entry, dict):
        return None
    if isinstance(entry.get("periods"), dict):
        return entry["periods"].get(pname)
    return entry.get(pname)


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

    # experiments: experiment_plan entries are already variant x period (unique experiment_id)
    entries = list(exp_plan.get("experiments", []))
    by_id = exps.get("by_id", {})
    rec_map: dict[tuple[str, str], dict[str, Any]] = {}
    entry_map: dict[tuple[str, str], dict[str, Any]] = {}
    variant_order: list[str] = []
    for e in entries:
        pname = (e.get("period") or {}).get("name", primary_period)
        key = (e["name"], pname)
        entry_map[key] = e
        rec = by_id.get(e["experiment_id"], {}).get(pname)
        if rec is not None:
            rec_map[key] = rec
        if e["name"] not in variant_order:
            variant_order.append(e["name"])

    table_headers = ["Experiment", "Period", "Status", "Cumulative", "Annualized", "Sharpe", "MaxDD", "Vol", "Costs", "Turnover", "Avg cash", "Trades"]
    table_rows = []
    for vname in variant_order:
        for pname in period_names:
            if (vname, pname) not in entry_map:
                continue
            rec = rec_map.get((vname, pname))
            if rec is None:
                table_rows.append([vname, pname, "MISSING", "—", "—", "—", "—", "—", "—", "—", "—", "—"])
                continue
            m = rec.get("metrics") or {}
            table_rows.append([
                vname, pname, rec.get("status", "?"),
                _pct(m.get("cumulative_return")), _pct(m.get("annualized_return")),
                f"{_f(m.get('sharpe')):.3f}" if _f(m.get("sharpe")) is not None else "—",
                _pct(m.get("max_drawdown")), _pct(m.get("annualized_volatility")),
                f"{_f(m.get('total_costs')):,.0f}" if _f(m.get("total_costs")) is not None else "—",
                f"{_f(m.get('turnover_annualized')):.2f}" if _f(m.get("turnover_annualized")) is not None else "—",
                f"{_f(rec.get('avg_cash_weight')):.3f}" if _f(rec.get("avg_cash_weight")) is not None else "—",
                str(m.get("trade_count") if m.get("trade_count") is not None else m.get("n_trades") or "—"),
            ])

    nav_dates: list[str] = []
    nav_series: dict[str, list[float]] = {}
    yearly: dict[str, dict[str, float]] = {}
    mdd: dict[str, Any] = {}
    rolling: dict[str, Any] = {}
    excess_series: dict[str, list[float]] = {}
    excess_rows: list[list[Any]] = []
    trading_cost: dict[str, Any] = {}
    capacity: dict[str, Any] = {}
    style_exposure_by_exp: dict[str, Any] = {}
    for vname in variant_order:
        rec = rec_map.get((vname, primary_period))
        if rec is None or rec.get("status") != "ok":
            continue
        dates = rec.get("nav_dates") or []
        nav = rec.get("nav_values") or []
        if dates and nav:
            if not nav_dates:
                nav_dates = dates
            base = float(nav[0]) if nav[0] else 1.0
            nav_series[vname] = [float(v) / base for v in nav]
            mdd[vname] = (rec.get("metrics") or {}).get("max_drawdown")
            yearly[vname] = rec.get("yearly_returns") or {}
            rolling[vname] = (rec.get("daily_summary") or {}).get("rolling_metrics") or {}
        active = (rec.get("daily_summary") or {}).get("active_vs_ew") or rec.get("active_plus") or {}
        if active:
            excess_rows.append([
                vname, _pct(active.get("excess_annualized_vs_ew")),
                _pct(active.get("tracking_error_vs_ew")),
                f"{_f(active.get('information_ratio_vs_ew')):.3f}" if _f(active.get("information_ratio_vs_ew")) is not None else "—",
                f"{_f(active.get('hit_rate_vs_ew')):.3f}" if _f(active.get("hit_rate_vs_ew")) is not None else "—",
            ])
        ew = rec.get("ew_nav_values") or []
        if nav and ew and len(nav) == len(ew):
            base_n = float(nav[0])
            base_e = float(ew[0])
            excess_series[vname] = [float(a) / base_n - float(b) / base_e for a, b in zip(nav, ew, strict=False)]
        m = rec.get("metrics") or {}
        cost_row = {
            k: m.get(k)
            for k in (
                "total_costs", "total_fees", "total_commission", "total_stamp_duty",
                "total_transfer_fee", "total_slippage_cost", "total_cost_ratio_of_avg_nav",
                "total_cost_ratio_of_traded_notional", "turnover_annualized", "trade_count", "n_trades",
            )
        }
        # legacy alias keys (populated from canonical components; null means unavailable, never zero-filled)
        cost_row["commission"] = m.get("total_commission")
        cost_row["stamp_duty"] = m.get("total_stamp_duty")
        cost_row["transfer_fee"] = m.get("total_transfer_fee")
        cost_row["slippage_cost"] = m.get("total_slippage_cost")
        component_keys = ("total_commission", "total_stamp_duty", "total_transfer_fee", "total_slippage_cost")
        available = [k for k in component_keys if cost_row.get(k) is not None]
        cost_row["components_available"] = bool(available)
        cost_row["components_note"] = (
            None if len(available) == len(component_keys)
            else "null = cost component not tracked/not applicable (no zero-fill); available: " + (", ".join(available) or "none")
        )
        trading_cost[vname] = cost_row
        capacity[vname] = rec.get("capacity") or {}
        style_exposure_by_exp[vname] = rec.get("exposures") or {}

    rank_ic_table: dict[str, Any] = {}
    quantile_table: dict[str, Any] = {}
    for feat, per_period in analytics.get("ic", {}).items():
        ent = per_period.get(primary_period)
        if ent:
            rank_ic_table[feat] = ent.get("rank_ic") or {}
    for feat, per_period in analytics.get("quantiles", {}).items():
        ent = per_period.get(primary_period)
        if ent:
            quantile_table[feat] = ent
    style_exp: dict[str, Any] = {}
    ind_exp: dict[str, Any] = {}
    for feat, per_period in analytics.get("exposure", {}).items():
        ent = per_period.get(primary_period)
        if ent:
            style_exp[feat] = ent.get("exposure_percentile_vs_universe") or {}
            ind_exp[feat] = ent.get("top_industries") or []
    attr: dict[str, Any] = {}
    for feat, per_period in analytics.get("attribution", {}).items():
        ent = per_period.get(primary_period)
        if ent:
            attr[feat] = ent

    stat_sig = {
        "rank_ic": rank_ic_table,
        "multiple_testing": analytics.get("multiple_testing"),
        "bootstrap": analytics.get("bootstrap"),
        "permutation_test": analytics.get("permutation_test"),
        "truncation_test": validation.get("truncation_test"),
        "acceptance_criteria": acceptance,
    }

    failed: list[dict[str, Any]] = []
    for e in entries:
        pname = (e.get("period") or {}).get("name", primary_period)
        rec = by_id.get(e["experiment_id"], {}).get(pname)
        if rec is None:
            failed.append({"experiment": e["name"], "period": pname, "reason": "not produced"})
        elif rec.get("status") != "ok":
            failed.append({"experiment": e["name"], "period": pname, "reason": str(rec.get("error") or rec.get("status"))})
    for ev in (acceptance or {}).get("evaluations") or []:
        if ev.get("kind") == "metric" and ev.get("passed") is False:
            failed.append({"experiment": "acceptance/rejection criterion", "period": primary_period, "reason": f"{ev.get('metric')} {ev.get('op')} {ev.get('value')} (observed {ev.get('observed')})"})

    headline: dict[str, Any] = {}
    for e in entries:
        pname = (e.get("period") or {}).get("name", primary_period)
        if pname != primary_period and len([x for x in entries if x["name"] == e["name"]]) > 1:
            continue
        if e["source"] == "baseline" or not headline:
            rec = by_id.get(e["experiment_id"], {}).get(pname)
            if rec and rec.get("status") == "ok":
                m = rec.get("metrics") or {}
                headline = {
                    "experiment": e["name"]
                    if len(period_names) == 1 else f"{e['name']} [{pname}]",
                    "period": pname,
                    "cumulative_return": m.get("cumulative_return"),
                    "annualized_return": m.get("annualized_return"),
                    "sharpe": m.get("sharpe"),
                    "max_drawdown": m.get("max_drawdown"),
                    "annualized_volatility": m.get("annualized_volatility"),
                    "total_costs": m.get("total_costs"),
                }
                break
    ew_period = _bench_period(benchmarks.get("theoretical_equal_weight"), primary_period)
    headline["theoretical_ew_cumulative_return"] = ((ew_period or {}).get("metrics") or {}).get("cumulative_return")
    headline["plan_hash"] = plan.get("plan_hash")

    conclusion = _conclusion_text(spec, headline, acceptance, rank_ic_table, qg, validation)
    baseline_name = headline.get("experiment", "baseline")
    data_quality = results.get("data_audit") or {}
    universe_info = dict(results.get("universe") or {})
    if results.get("universe_variants"):
        universe_info["variant_universes"] = results.get("universe_variants")
    if results.get("experiment_universes"):
        universe_info["experiment_universes"] = results.get("experiment_universes")
    universe_info.setdefault("reference_universe", "base_spec_universe")
    universe_info.setdefault("universe_signature", (results.get("universe") or {}).get("universe_signature"))
    matched_summary: dict[str, Any] = {}
    matched_key_collisions: list[dict[str, Any]] = []
    for node_id, content in (results.get("matched_random") or {}).items():
        if not isinstance(content, dict):
            continue
        # distinct key per mode+seed: randomized seeds must not collide by name
        base_name = content.get("name", node_id)
        seed_val = content.get("seed") if content.get("seed") is not None else content.get("seed_recorded")
        key = content.get("report_name") or (f"{base_name}_seed{seed_val}" if content.get("mode") == "randomized_matched_sampling" and seed_val is not None else base_name)
        if key in matched_summary:
            # auto-disambiguate colliding matched-random controls (same mode+seed, different match vars/top_n)
            original_key = key
            mv = content.get("match_variables") or []
            suffix_parts = []
            if mv:
                suffix_parts.append("mv_" + "_".join(str(x) for x in mv))
            if content.get("top_n") is not None:
                suffix_parts.append(f"top{content.get('top_n')}")
            if content.get("target_feature"):
                suffix_parts.append(f"target_{content.get('target_feature')}")
            base_disambig = f"{original_key}__{'__'.join(suffix_parts)}" if suffix_parts else original_key
            candidate = base_disambig
            idx = 2
            while candidate in matched_summary:
                candidate = f"{base_disambig}__{idx}"
                idx += 1
            matched_key_collisions.append({
                "original_key": original_key,
                "node_id": node_id,
                "disambiguated_key": candidate,
                "match_variables": mv,
                "seed": content.get("seed"),
                "top_n": content.get("top_n"),
                "note": "distinct matched-random control definitions shared the same report key; auto-disambiguated (no silent overwrite)",
            })
            key = candidate
        matched_summary[key] = {
            "mode": content.get("mode", base_name),
            "seed": content.get("seed"),
            "seed_recorded": content.get("seed_recorded"),
            "sampling": content.get("sampling"),
            "periods": {
                pname: {
                    "metrics": pr.get("metrics"),
                    "diagnostics": (pr.get("diagnostics") or {}).get("aggregate"),
                    "overlap_vs_deterministic_nearest": pr.get("overlap_vs_deterministic_nearest"),
                }
                for pname, pr in (content.get("periods") or {}).items()
            },
        }
        # flattened period access kept for the existing report template
        for pname in (content.get("periods") or {}):
            matched_summary[key][pname] = matched_summary[key]["periods"][pname]
    if not matched_summary:
        matched_summary = results.get("matched_random_summary") or {}
    index_validity: dict[str, Any] = {}
    for k, content in (benchmarks.get("indices") or {}).items():
        index_validity[k] = {p: _bench_period(content, p) for p in period_names}
    random_validity = {p: _bench_period(benchmarks.get("random_top_n"), p) for p in period_names}
    bench_validity = {
        "theoretical_equal_weight": {p: _bench_period(benchmarks.get("theoretical_equal_weight"), p) for p in period_names},
        "indices": index_validity,
        "random_top_n": random_validity,
        "matched_random": matched_summary,
        "matched_random_key_collisions": matched_key_collisions,
        "benchmark_audits": validation.get("benchmark_audit") or {},
        "all_benchmark_metrics": {
            pname: {
                k: ((_bench_period(v, pname) or {}).get("metrics"))
                for k, v in benchmarks.items()
                if k != "indices" and _bench_period(v, pname) is not None
            }
            for pname in period_names
        },
    }

    hypotheses = {
        "H1": sp["hypothesis"],
        "H0": sp["null_hypothesis"],
        "economic_rationale": sp["economic_rationale"],
    }
    limitations = list(results.get("known_limitations") or _default_limitations(spec, results))
    from quantlab.engine import external_factors as extf

    external_prov = [
        {"feature": fname, **{
            k: ext.get(k) for k in (
                "research_id", "factor_id", "factor_version", "factor_run_id", "definition_type",
                "source_type", "code_hash", "metadata_hash", "content_hash", "data_version",
                "as_of", "computed_at", "values_sha256", "values_meta_sha256",
                "validation_evidence_sha256", "validation_status", "approved", "approval_id",
                "validation_warnings", "duplicate_factor_evidence",
            )
        }}
        for fname, ext in extf.iter_external_features(spec)
    ]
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
            **({"external_factor_provenance": external_prov} if external_prov else {}),
            "experiments": [
                {"experiment_id": e["experiment_id"], "name": e["name"], "source": e["source"], "parameter": e.get("parameter"), "value": e.get("value"), "period": e["period"],
                 "universe_signature": (results.get("experiment_universes") or {}).get(e["experiment_id"], {}).get("universe_signature"),
                 "reference_universe": (results.get("experiment_universes") or {}).get(e["experiment_id"], {}).get("reference_universe"),
                 "config_hash": ((by_id.get(e["experiment_id"]) or {}).get((e.get("period") or {}).get("name", primary_period)) or {}).get("config_hash"),
                 "portfolio_config_hash": ((by_id.get(e["experiment_id"]) or {}).get((e.get("period") or {}).get("name", primary_period)) or {}).get("portfolio_config_hash"),
                 "effective_spec_hash": ((by_id.get(e["experiment_id"]) or {}).get((e.get("period") or {}).get("name", primary_period)) or {}).get("effective_spec_hash") or e.get("spec_hash"),
                 "effective_signal_feature": ((by_id.get(e["experiment_id"]) or {}).get((e.get("period") or {}).get("name", primary_period)) or {}).get("effective_signal_feature"),
                 "effective_transformations": ((by_id.get(e["experiment_id"]) or {}).get((e.get("period") or {}).get("name", primary_period)) or {}).get("effective_transformations")}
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
            "definition": (
                "Excess ann vs EW = 252 * mean(daily strategy return - daily EW return): arithmetic annualized "
                "mean daily active return, NOT the difference of annualized (CAGR) returns."
            ),
        },
        "max_drawdown": mdd,
        "yearly_returns": yearly,
        "rolling_sharpe": rolling,
        "style_exposure": style_exposure_by_exp or style_exp,
        "industry_exposure": ind_exp,
        "trading_cost": trading_cost,
        "trading_cost_policy": (
            "Trade-level totals from engine trades: total_costs = total_commission + total_stamp_duty + "
            "total_transfer_fee + total_slippage_cost; null means not tracked/not applicable, never zero-filled."
        ),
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
        **({"external_factor_provenance": external_prov} if external_prov else {}),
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
