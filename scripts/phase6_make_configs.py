#!/usr/bin/env python
"""Generate Phase 6 first-round executable Spec V2 YAML configs (A-F).

Configs are pure declarative YAML; this authoring helper only writes text files.
Run with ``--data-version <dv_id>`` after the warehouse update completes.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "configs" / "research" / "phase6"
DV_PLACEHOLDER = "UPDATE_DV"


def base_spec(rid: str, name: str, question: str, hypothesis: str, null: str, rationale: str, *, horizon: int = 5, start: str = "2016-01-01", end: str = "2025-12-31", float_overlay: bool = True) -> dict[str, Any]:
    return {
        "apiVersion": "quantlab/v2",
        "kind": "Research",
        "metadata": {
            "id": rid, "name": name, "version": 1,
            "description": f"Phase 6 first-round exploratory study ({rid}); all 2016-2025 history was viewed in earlier phases -> EXPLORATORY only, not pristine OOS.",
            "tags": ["phase6", "exploratory", "round1", rid.split("_")[0]],
            "parent_research": None, "created_at": "2026-12-29",
        },
        "spec": {
            "question": question, "hypothesis": hypothesis, "null_hypothesis": null, "economic_rationale": rationale,
            "research_stage": "EXPLORATORY",
            "data": {
                "dataset": "stock_bars", "version": DV_PLACEHOLDER, "start": start, "end": end,
                "warmup_days": 500, "markets": ["SH", "SZ"], "label_horizon": horizon,
                "adjustment": "total_return", "float_shares_overlay": float_overlay,
            },
            "universe": {
                "markets": ["SH", "SZ"], "exclude_st": True, "st_mode": "research",
                "exclude_suspended": True, "exclude_zero_volume": True, "min_listing_days": 250,
            },
            "features": {}, "transformations": [], "signals": {},
            "portfolio": {
                "method": "top_n", "top_n": 30, "weighting": "equal_weight", "rebalance": "weekly",
                "max_weight": 0.10, "cash_buffer": 0.01,
            },
            "execution": {
                "initial_capital": 1000000.0, "price": "next_open", "lot_size": 100,
                "board_lot_rules": True, "fill_model": "open_full", "max_participation": 0.10,
                "lag_days": 1, "limit_price_model": "theoretical", "delisted_policy": "settle_last_close",
                "delisted_haircut": 0.0,
            },
            "costs": {
                "commission_rate": 0.0003, "min_commission": 5.0, "stamp_duty": "historical",
                "transfer_fee": "historical", "slippage_bps": 5.0, "cost_multiplier": 1.0,
            },
            "benchmarks": [
                "theoretical_equal_weight", "csi500",
                {"name": "random_top_n", "top_n": 30, "seed": 0},
                {"name": "deterministic_nearest_match", "match_variables": ["market_cap", "industry", "amount_mean_20"], "target_feature": None, "max_distance": 0.25, "top_n": 30, "seed": 0},
            ],
            "experiments": {"type": "paired_comparison", "baseline": {}, "variations": [], "periods": [
                {"name": "full", "start": start, "end": end},
                {"name": "aligned", "start": "2019-07-08", "end": end},
            ]},
            "validation": {
                "walk_forward": {"enabled": False, "train_years": 3, "validation_months": 6, "test_months": 6, "step_months": 6, "embargo_days": 5},
                "purge": True, "embargo_days": 5, "truncation_test": True,
            },
            "statistics": ["rank_ic", "ic", "icir", "hac_t", "quantile_analysis", "multiple_testing", "bootstrap", "permutation_test"],
            "attribution": {
                "enabled": True,
                "style_controls": ["log_market_cap", "log_float_market_cap", "amount_mean_20", "volatility_20", "momentum_20", "reversal_20"],
                "industry": True, "rolling_months": 12,
            },
            "robustness": [],
            "quality_gates": ["all"],
            "acceptance_criteria": [], "rejection_criteria": [],
            "resources": {"max_experiments": 20, "max_total_backtests": 60, "threads": 1, "memory_budget_mb": 0, "timeout_seconds": 0, "random_seed": 0, "budget_policy": "error"},
            "reporting": {"formats": ["html", "markdown", "json"], "title": name, "note": "Phase 6 round 1; viewed 2016-2025 history -> EXPLORATORY; post-hoc tail diagnostics are not tradable signals."},
        },
    }


def _signals(features: list[str], directions: dict[str, str], primary: str) -> dict[str, Any]:
    out = {"primary": {"feature": primary, "direction": directions[primary]}}
    for f in features:
        if f != primary:
            out[f] = {"feature": f, "direction": directions.get(f, "ascending")}
    return out


def _benchmarks(target_feature: str, match_vars: list[str] | None = None, randomized: bool = False) -> list[Any]:
    b: list[Any] = [
        "theoretical_equal_weight", "csi500",
        {"name": "random_top_n", "top_n": 30, "seed": 0},
        {"name": "deterministic_nearest_match", "match_variables": match_vars or ["market_cap", "industry", "amount_mean_20"], "target_feature": target_feature, "max_distance": 0.25, "top_n": 30, "seed": 0},
    ]
    if randomized:
        b.append({"name": "randomized_matched_sampling", "match_variables": match_vars or ["market_cap", "industry", "amount_mean_20"], "target_feature": target_feature, "max_distance": 0.25, "top_n": 30, "seed": 0, "sampling": "random_eligible"})
    return b


def study_a() -> dict[str, Any]:
    nan = "log(negate(abs(volume)))"
    def band(lo: str, hi: str) -> str:
        return f"conditional(minimum(subtract(rank_rev20, {lo}), subtract({hi}, rank_rev20)), rev20, {nan})"
    feats = {
        "rev20": "negate(pct_change(close, 20))",
        "rank_rev20": "rank(negate(pct_change(close, 20)))",
        "band_top1": band("0.99", "1.01"),
        "band_1_5": band("0.95", "0.99"),
        "band_5_10": band("0.90", "0.95"),
        "band_10_20": band("0.80", "0.90"),
        "band_20_40": band("0.60", "0.80"),
        "band_40_60": band("0.40", "0.60"),
        "rev20_ex_winners": f"conditional(subtract(0.9, rank(pct_change(close, 20))), negate(pct_change(close, 20)), {nan})",
        "amt20": "rolling_mean(amount, 20)",
    }
    spec = base_spec(
        "phase6_a_reversal_tail", "Phase 6 Study A — Reversal effective region / tail decomposition",
        "Why is 20d reversal Rank IC often significant while Top30 extreme-loser portfolios lose severely; does reversal gain come mainly from avoiding winners rather than buying extreme losers?",
        "H1: extreme-loser Top30 suffers tail/distress damage; H2: middle reversal bands outperform extreme Top30 and the excess is not explained by cap/industry/liquidity neutralization; H3: excluding top-decile winners changes reversal performance more than buying extreme losers.",
        "H0: excluding extreme losers / excluding winners does not change risk-adjusted performance; reversal alpha is uniform across rank bands.",
        "Extreme decile losers are dominated by distress, suspension, limit-down and delisting risk (lottery/distress tail); rank IC is driven by broad middle cross-section, not investable extreme losers.",
    )
    spec["spec"]["features"] = feats
    spec["spec"]["transformations"] = [
        {"op": "neutralize", "input": "rev20", "controls": ["log_market_cap"], "output": "rev20_cap", "rank": True, "min_names": 50},
        {"op": "industry_neutralize", "input": "rev20", "output": "rev20_ind", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "rev20", "controls": ["amt20"], "output": "rev20_liq", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "rev20", "controls": ["log_market_cap", "amt20"], "include_industry": True, "output": "rev20_cap_ind_liq", "rank": True, "min_names": 50},
    ]
    spec["spec"]["signals"] = {"primary": {"feature": "rev20", "direction": "descending"}}
    spec["spec"]["benchmarks"] = _benchmarks("rev20")
    spec["spec"]["portfolio"] = {"method": "top_n", "top_n": 30, "weighting": "equal_weight", "rebalance": "weekly", "max_weight": 0.10, "cash_buffer": 0.01}
    variations = [
        {"name": "band_top1", "overrides": {"signals": {"primary": {"feature": "band_top1", "direction": "descending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "band_1_5", "overrides": {"signals": {"primary": {"feature": "band_1_5", "direction": "descending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "band_5_10", "overrides": {"signals": {"primary": {"feature": "band_5_10", "direction": "descending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "band_10_20", "overrides": {"signals": {"primary": {"feature": "band_10_20", "direction": "descending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "band_20_40", "overrides": {"signals": {"primary": {"feature": "band_20_40", "direction": "descending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "band_40_60", "overrides": {"signals": {"primary": {"feature": "band_40_60", "direction": "descending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "exclude_winners_top30", "overrides": {"signals": {"primary": {"feature": "rev20_ex_winners", "direction": "descending"}}}},
        {"name": "cap_neutral_top30", "overrides": {"signals": {"primary": {"feature": "rev20_cap", "direction": "descending"}}}},
        {"name": "industry_neutral_top30", "overrides": {"signals": {"primary": {"feature": "rev20_ind", "direction": "descending"}}}},
        {"name": "liquidity_neutral_top30", "overrides": {"signals": {"primary": {"feature": "rev20_liq", "direction": "descending"}}}},
        {"name": "cap_industry_liquidity_neutral_top30", "overrides": {"signals": {"primary": {"feature": "rev20_cap_ind_liq", "direction": "descending"}}}},
    ]
    spec["spec"]["experiments"]["variations"] = variations
    spec["spec"]["resources"]["max_experiments"] = 2 * (len(variations) + 1)
    spec["spec"]["resources"]["max_total_backtests"] = 2 * 2 * (len(variations) + 1) + 40
    spec["spec"]["acceptance_criteria"] = [
        {"metric": "analytics.rev20.ic.rank_ic.hac_t", "op": "<=", "value": -2.0, "period": "full", "description": "Primary: rev20 higher (past losers) negatively predicts forward returns (HAC t <= -2)."},
        {"metric": "experiments.band_1_5.metrics.sharpe", "op": ">", "value": 0.0, "period": "full", "description": "Primary: 1-5% band portfolio Sharpe > 0."},
        "Textual secondary: compare extreme top30 vs middle bands, deciles, neutralized variants and turnover/cost; extreme tail diagnostics (delisting/limit/suspension/skew/rejection/max loss/concentration/overnight-intraday) reported post-hoc.",
    ]
    spec["spec"]["rejection_criteria"] = [
        {"metric": "analytics.rev20.ic.rank_ic.hac_t", "op": ">", "value": -2.0, "period": "aligned", "description": "Reject uniform reversal claim if aligned HAC t > -2."},
        {"metric": "experiments.band_1_5.metrics.sharpe", "op": "<=", "value": 0.0, "period": "aligned", "description": "Reject middle-band economic improvement claim if aligned Sharpe <= 0."},
    ]
    return spec


def study_b() -> dict[str, Any]:
    nan = "log(negate(abs(volume)))"
    feats = {
        "rev20": "negate(pct_change(close, 20))",
        "max21": "rolling_max(daily_return, 21)",
        "amt20": "rolling_mean(amount, 20)",
        "vol20": "rolling_std(daily_return, 20)",
        "mom20": "pct_change(close, 20)",
        "biv_lowmax_highrev": f"conditional(multiply(subtract(0.5, rank(rolling_max(daily_return, 21))), subtract(rank(negate(pct_change(close, 20))), 0.5)), negate(pct_change(close, 20)), {nan})",
        "rev_ex_high_max": f"conditional(subtract(0.8, rank(rolling_max(daily_return, 21))), negate(pct_change(close, 20)), {nan})",
    }
    spec = base_spec(
        "phase6_b_max_reversal", "Phase 6 Study B — MAX vs reversal interaction",
        "Can the MAX lottery-demand factor explain part of the extreme reversal strategy failure and does it add independent incremental information?",
        "H1: low-MAX stocks outperform high-MAX stocks; H2: reversal residualized on MAX retains incremental IC; H3: excluding high-MAX names and combining reversal with low MAX improves risk-adjusted return beyond raw reversal.",
        "H0: MAX and reversal are redundant; controlling for MAX does not change reversal IC/performance and the combined signal adds no incremental IC.",
        "Bali-Cakici-Whitelaw lottery-demand: investors overpay for lottery-like high-MAX stocks; extreme past losers may overlap with high-MAX lottery/distress names; residual reversal may be more stable once MAX is controlled.",
    )
    spec["spec"]["features"] = feats
    spec["spec"]["transformations"] = [
        {"op": "neutralize", "input": "rev20", "controls": ["max21"], "output": "rev20_resid_max", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "max21", "controls": ["rev20"], "output": "max_resid_rev", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "rev20", "controls": ["max21", "amt20", "vol20", "mom20"], "output": "rev20_ctrl_all", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "rev20", "controls": ["log_market_cap"], "include_industry": True, "output": "rev20_cap_ind", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "max21", "controls": ["log_market_cap"], "include_industry": True, "output": "max_cap_ind", "rank": True, "min_names": 50},
    ]
    spec["spec"]["signals"] = {"primary": {"feature": "rev20", "direction": "descending"}}
    spec["spec"]["benchmarks"] = _benchmarks("rev20")
    variations = [
        {"name": "raw_low_max", "overrides": {"signals": {"primary": {"feature": "max21", "direction": "ascending"}}}},
        {"name": "rev_control_max", "overrides": {"signals": {"primary": {"feature": "rev20_resid_max", "direction": "descending"}}}},
        {"name": "max_control_rev", "overrides": {"signals": {"primary": {"feature": "max_resid_rev", "direction": "ascending"}}}},
        {"name": "bivariate_lowmax_highrev", "overrides": {"signals": {"primary": {"feature": "biv_lowmax_highrev", "direction": "descending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "reversal_exclude_high_max", "overrides": {"signals": {"primary": {"feature": "rev_ex_high_max", "direction": "descending"}}}},
        {"name": "reversal_plus_low_max", "overrides": {"expression_note": "combined", "signals": {"primary": {"feature": "biv_lowmax_highrev", "direction": "descending"}}, "portfolio": {"top_n": 30}}},
        {"name": "rev_cap_ind", "overrides": {"signals": {"primary": {"feature": "rev20_cap_ind", "direction": "descending"}}}},
        {"name": "max_cap_ind", "overrides": {"signals": {"primary": {"feature": "max_cap_ind", "direction": "ascending"}}}},
        {"name": "rev_control_all", "overrides": {"signals": {"primary": {"feature": "rev20_ctrl_all", "direction": "descending"}}}},
    ]
    # add combined expression feature properly (z-score sum) and use it in variation
    feats["rev_plus_low_max"] = "add(zscore(negate(pct_change(close, 20)), min_names=50), zscore(negate(rolling_max(daily_return, 21)), min_names=50))"
    variations[5] = {"name": "reversal_plus_low_max", "overrides": {"signals": {"primary": {"feature": "rev_plus_low_max", "direction": "descending"}}}}
    spec["spec"]["experiments"]["variations"] = variations
    spec["spec"]["resources"]["max_experiments"] = 2 * (len(variations) + 1)
    spec["spec"]["resources"]["max_total_backtests"] = 2 * 2 * (len(variations) + 1) + 40
    spec["spec"]["acceptance_criteria"] = [
        {"metric": "analytics.rev20_resid_max.ic.rank_ic.hac_t", "op": ">=", "value": 2.0, "period": "full", "description": "Primary: reversal residualized on MAX retains positive RankIC HAC t >= 2."},
        {"metric": "experiments.rev_plus_low_max.metrics.sharpe", "op": ">", "value": 0.0, "period": "full", "description": "Primary: reversal + low-MAX combined portfolio Sharpe > 0."},
        "Textual secondary: bivariate sorts, incremental IC of rev|MAX and MAX|rev, cap/industry neutral, controls for vol/amount/recent return.",
    ]
    spec["spec"]["rejection_criteria"] = [
        {"metric": "analytics.rev20_resid_max.ic.rank_ic.hac_t", "op": "<", "value": 2.0, "period": "aligned", "description": "Reject independent residual reversal claim if aligned HAC t < 2."},
    ]
    return spec


def study_c() -> dict[str, Any]:
    feats = {
        "vol20": "rolling_std(daily_return, 20)",
        "ivol21": "rolling_residual_std(daily_return, market_return, window=21)",
        "max21": "rolling_max(daily_return, 21)",
        "low_both": "add(zscore(negate(rolling_std(daily_return, 20)), min_names=50), zscore(negate(rolling_residual_std(daily_return, market_return, window=21)), min_names=50))",
    }
    spec = base_spec(
        "phase6_c_volatility", "Phase 6 Study C — Low volatility vs idiosyncratic volatility proxy",
        "Total volatility and idiosyncratic volatility proxy monthly long-short return correlation is ~0.93; do they still have independent incremental value?",
        "H1: raw total vol and IVOL proxy both negatively predict returns; H2: mutual residualization/MAX neutralization leaves at most one independent component; H3: FF3-proxy difference (equal-weight market model IVOL vs total vol) is driven by common exposure rather than independent risk.",
        "H0: total vol and IVOL proxy are redundant; after controlling for each other and MAX/size/industry, incremental RankIC HAC t < 2.",
        "Ang et al. IVOL anomaly vs classic low-volatility anomaly: high IVOL may proxy for lottery/MAX or small-cap exposure; FF3 proxy unavailable locally (single-factor equal-weight market model), so correlation may partly reflect common proxy construction.",
    )
    spec["spec"]["features"] = feats
    spec["spec"]["transformations"] = [
        {"op": "neutralize", "input": "vol20", "controls": ["ivol21"], "output": "vol_given_ivol", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "ivol21", "controls": ["vol20"], "output": "ivol_given_vol", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "vol20", "controls": ["max21"], "output": "vol_max_neutral", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "ivol21", "controls": ["max21"], "output": "ivol_max_neutral", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "vol20", "controls": ["log_market_cap"], "include_industry": True, "output": "vol_cap_ind", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "ivol21", "controls": ["log_market_cap"], "include_industry": True, "output": "ivol_cap_ind", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "ivol21", "controls": ["log_market_cap", "max21"], "include_industry": True, "output": "ivol_cap_ind_max", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "low_both", "controls": ["log_market_cap"], "include_industry": True, "output": "low_both_cap_ind", "rank": True, "min_names": 50},
    ]
    spec["spec"]["signals"] = {"primary": {"feature": "vol20", "direction": "ascending"}}
    spec["spec"]["benchmarks"] = _benchmarks("vol20")
    variations = [
        {"name": "ivol21", "overrides": {"signals": {"primary": {"feature": "ivol21", "direction": "ascending"}}}},
        {"name": "vol_given_ivol", "overrides": {"signals": {"primary": {"feature": "vol_given_ivol", "direction": "ascending"}}}},
        {"name": "ivol_given_vol", "overrides": {"signals": {"primary": {"feature": "ivol_given_vol", "direction": "ascending"}}}},
        {"name": "vol_max_neutral", "overrides": {"signals": {"primary": {"feature": "vol_max_neutral", "direction": "ascending"}}}},
        {"name": "ivol_max_neutral", "overrides": {"signals": {"primary": {"feature": "ivol_max_neutral", "direction": "ascending"}}}},
        {"name": "vol_cap_ind", "overrides": {"signals": {"primary": {"feature": "vol_cap_ind", "direction": "ascending"}}}},
        {"name": "ivol_cap_ind", "overrides": {"signals": {"primary": {"feature": "ivol_cap_ind", "direction": "ascending"}}}},
        {"name": "ivol_cap_ind_max", "overrides": {"signals": {"primary": {"feature": "ivol_cap_ind_max", "direction": "ascending"}}}},
        {"name": "low_both", "overrides": {"signals": {"primary": {"feature": "low_both", "direction": "descending"}}}},
        {"name": "low_both_cap_ind", "overrides": {"signals": {"primary": {"feature": "low_both_cap_ind", "direction": "descending"}}}},
    ]
    spec["spec"]["experiments"]["variations"] = variations
    spec["spec"]["resources"]["max_experiments"] = 2 * (len(variations) + 1)
    spec["spec"]["resources"]["max_total_backtests"] = 2 * 2 * (len(variations) + 1) + 40
    spec["spec"]["acceptance_criteria"] = [
        {"metric": "analytics.ivol_given_vol.ic.rank_ic.hac_t", "op": ">=", "value": 2.0, "period": "full", "description": "Primary: IVOL residualized on total vol retains negative IVOL relation (RankIC HAC t magnitude >= 2 with expected ascending sign; engine stores signed t)."},
        "Textual secondary: cross-sectional/factor-return/yearly correlation between vol20 and ivol21, incremental RankIC with MAX controls, marginal risk/cost, FF3 proxy difference.",
    ]
    spec["spec"]["rejection_criteria"] = [
        {"metric": "analytics.ivol_given_vol.ic.rank_ic.hac_t", "op": "<", "value": 2.0, "period": "aligned", "description": "Reject independent IVOL residual component if aligned |HAC t| < 2."},
    ]
    return spec


def study_d() -> dict[str, Any]:
    nan = "log(negate(abs(volume)))"
    feats = {
        "low_amt": "rolling_mean(amount, 20)",
        "amihud20": "rolling_mean(divide(abs(daily_return), amount), 20)",
        "turnover20": "rolling_mean(turnover_rate_pct, 20)",
        "max21": "rolling_max(daily_return, 21)",
        "vol20": "rolling_std(daily_return, 20)",
        "log_mcap_sq": "power(log_market_cap, 2)",
        "amt_cap_double_sort": f"conditional(multiply(subtract(0.5, rank(log_market_cap)), subtract(0.5, rank(rolling_mean(amount, 20)))), rolling_mean(amount, 20), {nan})",
    }
    spec = base_spec(
        "phase6_d_liquidity", "Phase 6 Study D — Low-amount independence & prior +318.73% verification",
        "Is the low-amount factor independent of total/float cap, Amihud, turnover, MAX, volatility, price and delisting risk, and what explains the prior +318.73% historical result?",
        "H1: low-amount top30 beats benchmarks before controls; H2: after total/float cap, Amihud, turnover, MAX, vol, price, industry and nonlinear cap controls, residual low-amount RankIC/return weakens substantially; H3: capacity/fill/impact stress reduces net performance.",
        "H0: low-amount retains significant incremental RankIC and net return after size/liquidity/style controls and realistic fill/impact/cost stress.",
        "Low-amount is a size/liquidity cluster proxy (Phase 5 factor-return correlation 0.67-0.94 with small cap/Amihud); prior +318.73% may reflect small-cap/liquidity exposure, delisting/remediation effects and optimistic fill assumptions.",
    )
    spec["spec"]["features"] = feats
    spec["spec"]["transformations"] = [
        {"op": "neutralize", "input": "low_amt", "controls": ["log_market_cap", "log_float_market_cap"], "output": "low_amt_cap_neutral", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "low_amt", "controls": ["log_market_cap", "log_float_market_cap", "amihud20", "turnover20", "max21", "vol20", "raw_close"], "output": "low_amt_multivar", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "low_amt", "controls": ["log_market_cap", "log_mcap_sq"], "output": "low_amt_nonlinear_cap", "rank": True, "min_names": 50},
        {"op": "industry_neutralize", "input": "low_amt", "output": "low_amt_industry", "rank": True, "min_names": 50},
        {"op": "neutralize", "input": "low_amt", "controls": ["log_market_cap", "log_float_market_cap", "amihud20", "turnover20", "max21", "vol20", "raw_close", "log_mcap_sq"], "include_industry": True, "output": "low_amt_full_controls", "rank": True, "min_names": 50},
    ]
    spec["spec"]["signals"] = {"primary": {"feature": "low_amt", "direction": "ascending"}}
    spec["spec"]["benchmarks"] = _benchmarks("low_amt", match_vars=["market_cap", "industry", "volatility_20"], randomized=True)
    variations = [
        {"name": "low_amt_cap_neutral", "overrides": {"signals": {"primary": {"feature": "low_amt_cap_neutral", "direction": "ascending"}}}},
        {"name": "low_amt_multivar", "overrides": {"signals": {"primary": {"feature": "low_amt_multivar", "direction": "ascending"}}}},
        {"name": "low_amt_nonlinear_cap", "overrides": {"signals": {"primary": {"feature": "low_amt_nonlinear_cap", "direction": "ascending"}}}},
        {"name": "low_amt_industry", "overrides": {"signals": {"primary": {"feature": "low_amt_industry", "direction": "ascending"}}}},
        {"name": "low_amt_full_controls", "overrides": {"signals": {"primary": {"feature": "low_amt_full_controls", "direction": "ascending"}}}},
        {"name": "low_amt_double_sort", "overrides": {"signals": {"primary": {"feature": "amt_cap_double_sort", "direction": "ascending"}}, "portfolio": {"top_n": 5000, "max_weight": 0.5}}},
        {"name": "low_amt_adv20_fill", "overrides": {"execution": {"fill_model": "adv20_amount_cap", "max_participation": 0.10}}},
        {"name": "low_amt_prev_volume_fill", "overrides": {"execution": {"fill_model": "prev_volume_cap", "max_participation": 0.10}}},
        {"name": "low_amt_impact_sqrt", "overrides": {"execution": {"impact_model": "sqrt", "impact_y": 1.0}}},
        {"name": "low_amt_cost_2x", "overrides": {"costs": {"cost_multiplier": 2.0}}},
    ]
    spec["spec"]["experiments"]["variations"] = variations
    spec["spec"]["resources"]["max_experiments"] = 2 * (len(variations) + 1)
    spec["spec"]["resources"]["max_total_backtests"] = 2 * 2 * (len(variations) + 1) + 60
    spec["spec"]["acceptance_criteria"] = [
        {"metric": "analytics.low_amt_full_controls.ic.rank_ic.hac_t", "op": ">=", "value": 2.0, "period": "full", "description": "Primary: full-control residual low-amount RankIC HAC t >= 2 (ascending low amount predicts higher returns)."},
        {"metric": "experiments.low_amt_cap_neutral.metrics.sharpe", "op": ">", "value": 0.0, "period": "full", "description": "Primary: cap-neutral low-amount portfolio Sharpe > 0."},
        "Textual secondary: double sorts, multivariate/nonlinear/within-industry residual, matched random, capacity/fill/impact/cost stress, verify prior +318.73% with same period/benchmark.",
    ]
    spec["spec"]["rejection_criteria"] = [
        {"metric": "analytics.low_amt_full_controls.ic.rank_ic.hac_t", "op": "<", "value": 2.0, "period": "aligned", "description": "Reject independent low-amount alpha if aligned full-control HAC t < 2."},
    ]
    return spec


def study_e_horizon(horizon: int, dv: str = DV_PLACEHOLDER) -> dict[str, Any]:
    feats = {
        "low_amt": "rolling_mean(amount, 20)",
        "rev20": "negate(pct_change(close, 20))",
        "max21": "rolling_max(daily_return, 21)",
        "vol20": "rolling_std(daily_return, 20)",
        "ivol21": "rolling_residual_std(daily_return, market_return, window=21)",
        "amihud20": "rolling_mean(divide(abs(daily_return), amount), 20)",
    }
    spec = base_spec(
        f"phase6_e_decay_h{horizon}", f"Phase 6 Study E — Signal decay horizon {horizon}d",
        f"How long do low-amount/reversal/MAX/low-vol/IVOL/Amihud factors retain predictive power at forward horizon {horizon} trading days?",
        "H1: Rank IC magnitude decays with horizon; H2: low-amount and reversal have different decay; H3: longer horizons reduce turnover/cost without losing prediction.",
        f"H0: predictive power is horizon-invariant at {horizon}d across factors.",
        "Short-horizon microstructure/liquidity effects decay quickly while fundamental/risk premia persist longer; decay curves guide rebalance frequency and turnover-cost tradeoffs.",
        horizon=horizon,
    )
    spec["spec"]["features"] = feats
    spec["spec"]["signals"] = _signals(list(feats), {
        "low_amt": "ascending", "rev20": "descending", "max21": "ascending", "vol20": "ascending", "ivol21": "ascending", "amihud20": "ascending",
    }, "low_amt")
    spec["spec"]["benchmarks"] = ["theoretical_equal_weight", "csi500"]
    spec["spec"]["portfolio"] = {"method": "top_n", "top_n": 30, "weighting": "equal_weight", "rebalance": "weekly", "max_weight": 0.10, "cash_buffer": 0.01}
    spec["spec"]["statistics"] = ["rank_ic", "ic", "icir", "hac_t", "quantile_analysis", "multiple_testing"]
    spec["spec"]["experiments"] = {"type": "baseline", "baseline": {}, "variations": [], "periods": [
        {"name": "full", "start": "2016-01-01", "end": "2025-12-31"},
        {"name": "aligned", "start": "2019-07-08", "end": "2025-12-31"},
    ]}
    spec["spec"]["resources"]["max_experiments"] = 2
    spec["spec"]["resources"]["max_total_backtests"] = 8
    spec["spec"]["acceptance_criteria"] = [
        {"metric": "analytics.low_amt.ic.rank_ic.hac_t", "op": ">=", "value": 2.0, "period": "full", "description": f"Primary: low-amount RankIC HAC t >= 2 at horizon {horizon}d full."},
        "Textual secondary: compare IC/RankIC decay, signal autocorrelation, portfolio turnover, half-life where applicable, net return across horizons 1/2/5/10/20/40/60.",
    ]
    spec["spec"]["rejection_criteria"] = [
        {"metric": "analytics.low_amt.ic.rank_ic.hac_t", "op": "<", "value": 2.0, "period": "aligned", "description": f"Reject persistent low-amount predictive power at {horizon}d if aligned HAC t < 2."},
    ]
    return spec


def study_e_turnover() -> dict[str, Any]:
    feats = {
        "low_amt": "rolling_mean(amount, 20)",
        "rev20": "negate(pct_change(close, 20))",
        "max21": "rolling_max(daily_return, 21)",
        "vol20": "rolling_std(daily_return, 20)",
        "ivol21": "rolling_residual_std(daily_return, market_return, window=21)",
        "amihud20": "rolling_mean(divide(abs(daily_return), amount), 20)",
    }
    spec = base_spec(
        "phase6_e_turnover", "Phase 6 Study E — Turnover/cost vs prediction retention",
        "Can rebalance frequency, holding buffer, minimum hold days, rank-change threshold or turnover cap preserve prediction while reducing trading costs?",
        "H1: lower rebalance frequency/buffer/hold rules reduce turnover and costs; H2: prediction (RankIC) is unchanged or slightly reduced; H3: net return improves for at least one rule vs weekly baseline.",
        "H0: turnover-control rules reduce prediction proportionally and do not improve net return.",
        "Trading costs are large relative to weak weekly factors; buffer/hold/turnover constraints may cut churn without destroying signal.",
    )
    spec["spec"]["features"] = feats
    spec["spec"]["signals"] = _signals(list(feats), {
        "low_amt": "ascending", "rev20": "descending", "max21": "ascending", "vol20": "ascending", "ivol21": "ascending", "amihud20": "ascending",
    }, "low_amt")
    spec["spec"]["benchmarks"] = _benchmarks("low_amt")
    spec["spec"]["portfolio"] = {"method": "top_n", "top_n": 30, "weighting": "equal_weight", "rebalance": "weekly", "max_weight": 0.10, "cash_buffer": 0.01}
    variations = [
        {"name": "biweekly", "overrides": {"portfolio": {"rebalance": "weekly", "rebalance_every_n": 10}}},
        {"name": "monthly", "overrides": {"portfolio": {"rebalance": "monthly"}}},
        {"name": "buffer_exit_60", "overrides": {"portfolio": {"buffer_exit_rank": 60}}},
        {"name": "min_hold_10d", "overrides": {"portfolio": {"min_hold_days": 10}}},
        {"name": "max_turnover_50pct", "overrides": {"portfolio": {"max_turnover_per_rebalance": 0.5}}},
        {"name": "reversal_monthly", "overrides": {"signals": {"primary": {"feature": "rev20", "direction": "descending"}}, "portfolio": {"rebalance": "monthly"}}},
    ]
    spec["spec"]["experiments"]["variations"] = variations
    spec["spec"]["resources"]["max_experiments"] = 2 * (len(variations) + 1)
    spec["spec"]["resources"]["max_total_backtests"] = 2 * 2 * (len(variations) + 1) + 40
    spec["spec"]["acceptance_criteria"] = [
        {"metric": "experiments.monthly.metrics.sharpe", "op": ">=", "value": 0.0, "period": "full", "description": "Primary: monthly low-amount Sharpe >= 0 and turnover lower than weekly."},
        "Textual secondary: compare weekly/biweekly/monthly/buffer/min-hold/turnover cap on RankIC retention, turnover, cost, net return; signal autocorrelation and half-life reported.",
    ]
    spec["spec"]["rejection_criteria"] = [
        {"metric": "experiments.monthly.metrics.sharpe", "op": "<", "value": 0.0, "period": "aligned", "description": "Reject lower-frequency retention claim if aligned monthly Sharpe < 0."},
    ]
    return spec


def study_f() -> dict[str, Any]:
    feats = {
        "low_amt": "rolling_mean(amount, 20)",
        "rev20": "negate(pct_change(close, 20))",
        "max21": "rolling_max(daily_return, 21)",
        "vol20": "rolling_std(daily_return, 20)",
    }
    spec = base_spec(
        "phase6_f_tail_risk", "Phase 6 Study F — Return sources and tail risk",
        "Which strategies' returns come from a few extreme events/stocks/years; what are delisting losses, frozen suspension cash, bear-market performance and drawdown recovery?",
        "H1: long-only factor returns are concentrated in a small number of stocks/days/years; H2: removing extreme days/stocks materially changes performance; H3: tail/delisting/suspension losses explain a meaningful part of drawdowns.",
        "H0: performance is broad-based across stocks/days/years and not driven by extreme events or delisting/suspension losses.",
        "Ex-post diagnostics only (not tradable strategies): extreme-day/stock removal uses future information; tail concentration and delisting/suspension frictions can create fragile backtest performance.",
    )
    spec["spec"]["features"] = feats
    spec["spec"]["signals"] = _signals(list(feats), {"low_amt": "ascending", "rev20": "descending", "max21": "ascending", "vol20": "ascending"}, "low_amt")
    spec["spec"]["benchmarks"] = _benchmarks("low_amt")
    variations = [
        {"name": "reversal20", "overrides": {"signals": {"primary": {"feature": "rev20", "direction": "descending"}}}},
        {"name": "low_vol", "overrides": {"signals": {"primary": {"feature": "vol20", "direction": "ascending"}}}},
        {"name": "low_max", "overrides": {"signals": {"primary": {"feature": "max21", "direction": "ascending"}}}},
    ]
    spec["spec"]["experiments"]["variations"] = variations
    spec["spec"]["resources"]["max_experiments"] = 2 * (len(variations) + 1)
    spec["spec"]["resources"]["max_total_backtests"] = 2 * 2 * (len(variations) + 1) + 40
    spec["spec"]["acceptance_criteria"] = [
        "Primary: report yearly/per-stock/Top10/Top50 contribution, best/worst 10-day contribution, remove-extreme-day/stock sensitivity, delisting loss, suspension frozen cash, bear-market performance and MDD recovery for low-amount and reversal baselines.",
        "All remove-extreme sensitivities are EX-POST diagnostics only, never tradable strategy results.",
    ]
    spec["spec"]["rejection_criteria"] = [
        "Reject any interpretation that presents ex-post extreme removal as an implementable strategy.",
    ]
    return spec


def write(spec: dict[str, Any], name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-version", default=DV_PLACEHOLDER)
    args = ap.parse_args()
    dv = args.data_version
    specs = {
        "A_reversal_tail.yaml": study_a(),
        "B_max_reversal.yaml": study_b(),
        "C_volatility.yaml": study_c(),
        "D_liquidity.yaml": study_d(),
        "E_turnover.yaml": study_e_turnover(),
        "F_tail_risk.yaml": study_f(),
    }
    for h in (1, 2, 5, 10, 20, 40, 60):
        specs[f"E_decay_h{h}.yaml"] = study_e_horizon(h, dv=dv)
    for name, spec in specs.items():
        spec["spec"]["data"]["version"] = dv
        write(spec, name)
    print(f"wrote {len(specs)} configs to {OUT} with data version {dv}")


if __name__ == "__main__":
    main()
