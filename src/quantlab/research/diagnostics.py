"""Single-factor full research diagnostics orchestration.

``run_factor_analysis`` runs one factor through the complete pipeline:
computation (two window modes, span/staleness diagnostics) → optional
cross-sectional preprocessing → forward returns → IC / Rank IC (all decay
horizons, overlap-aware inference) → quantile groups → extreme ranks &
nonlinearity → decay → turnover & costs → stability/regimes → data quality.
Raw and preprocessed factor matrices are both recorded for independent
comparison.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from quantlab.factors.base import (
    FactorWindowConfig,
    default_max_calendar_span,
    get_default_registry,
    resolve_definition,
)
from quantlab.factors.compute_engine import compute_factor_panel_ex
from quantlab.factors.preprocessing import PreprocessConfig, preprocess_panel
from quantlab.research.common import describe_series, finite, rank_rows, round_or_none
from quantlab.research.decay import DecayConfig, decay_analysis
from quantlab.research.extreme import ExtremeConfig, extreme_analysis
from quantlab.research.forward_returns import ForwardReturnCalculator
from quantlab.research.ic import (
    IcConfig,
    analyze_ic,
    build_ic_frame,
    cross_sectional_ic,
    monthly_ic_table,
    seed_ic_summary,
    summarize_ic,
    yearly_ic_table,
)
from quantlab.research.neutralization import exposure_availability
from quantlab.research.panel import REASON_SUSPENDED_AT_TARGET, ResearchPanel
from quantlab.research.quantile import QuantileConfig, quantile_analysis
from quantlab.research.stability import StabilityConfig, stability_analysis
from quantlab.research.turnover import (
    TurnoverConfig,
    compare_rebalance_frequencies,
    turnover_analysis,
)

DEFAULT_DECAY_HORIZONS = (1, 2, 3, 5, 10, 20, 40, 60)


@dataclass
class FactorAnalysisConfig:
    factor: str = "reversal_20"
    parameters: dict[str, Any] = field(default_factory=dict)
    window_mode: str = "valid_observations"
    window: int | None = None
    min_observations: int | None = None
    max_calendar_span: int | None = None  # None => auto span cap; -1 disables cap
    max_staleness: int = 0
    missing_policy: str = "drop"
    preprocess: PreprocessConfig = field(default_factory=PreprocessConfig)
    primary_horizon: int = 5
    decay_horizons: tuple[int, ...] = DEFAULT_DECAY_HORIZONS
    quantile_horizons: tuple[int, ...] = (1, 5, 20)
    extreme_horizons: tuple[int, ...] = (1, 5, 10, 20)
    quantiles: int = 10
    quantile_group_sets: tuple[int, ...] = (5, 10)
    sample: str = "complete_case"
    return_mode: str = "close_to_close"
    min_obs: int = 20
    top_n: int = 30
    turnover_frequency: str = "weekly"
    include_extreme: bool = True
    include_stability: bool = True
    include_turnover: bool = True
    include_quantile_median: bool = True
    include_characteristics: bool = True
    include_forward_sample_comparison: bool = True
    include_turnover_compare: bool = True
    bootstrap: int = 0
    higher_is_better: bool | None = None
    ic_hac_lag: int | None = None
    random_seed: int = 20260101

    def effective_window_config(self, defn: Any) -> FactorWindowConfig:
        w = int(self.window) if self.window is not None else int(defn.window)
        span: int | None
        if self.max_calendar_span is None:
            span = default_max_calendar_span(w)
        elif int(self.max_calendar_span) < 0:
            span = None
        else:
            span = int(self.max_calendar_span)
        return FactorWindowConfig(
            window_mode=self.window_mode,
            window=self.window,
            min_observations=self.min_observations,
            max_calendar_span=span,
            max_staleness=self.max_staleness,
            missing_policy=self.missing_policy,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "factor": self.factor,
            "parameters": self.parameters,
            "window_mode": self.window_mode,
            "window": self.window,
            "min_observations": self.min_observations,
            "max_calendar_span": self.max_calendar_span,
            "max_staleness": self.max_staleness,
            "missing_policy": self.missing_policy,
            "preprocess": self.preprocess.to_dict(),
            "primary_horizon": self.primary_horizon,
            "decay_horizons": list(self.decay_horizons),
            "quantile_horizons": list(self.quantile_horizons),
            "extreme_horizons": list(self.extreme_horizons),
            "quantiles": self.quantiles,
            "quantile_group_sets": list(self.quantile_group_sets),
            "sample": self.sample,
            "return_mode": self.return_mode,
            "min_obs": self.min_obs,
            "top_n": self.top_n,
            "turnover_frequency": self.turnover_frequency,
            "include_extreme": self.include_extreme,
            "include_stability": self.include_stability,
            "include_turnover": self.include_turnover,
            "include_quantile_median": self.include_quantile_median,
            "include_characteristics": self.include_characteristics,
            "include_forward_sample_comparison": self.include_forward_sample_comparison,
            "include_turnover_compare": self.include_turnover_compare,
            "bootstrap": self.bootstrap,
            "higher_is_better": self.higher_is_better,
            "ic_hac_lag": self.ic_hac_lag,
            "random_seed": self.random_seed,
        }

    def hash(self) -> str:
        import hashlib

        blob = json.dumps(self.to_dict(), sort_keys=True, default=str)
        return "ac_" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


@dataclass
class FactorAnalysisResult:
    factor_id: str
    definition: dict[str, Any]
    config: FactorAnalysisConfig
    config_hash: str
    data_version: str
    summary: dict[str, Any]
    data_quality: dict[str, Any]
    frames: dict[str, pl.DataFrame]
    factor_panel_raw: pl.DataFrame
    factor_panel_processed: pl.DataFrame
    matrix_raw: np.ndarray
    matrix_processed: np.ndarray
    used_processed: bool


def _is_identity_preprocess(cfg: PreprocessConfig) -> bool:
    return (
        cfg.winsorize is None
        and cfg.standardize is None
        and cfg.neutralize is None
        and cfg.missing_policy == "keep"
    )


def _factor_panel_quality(panel_df: pl.DataFrame, panel: ResearchPanel) -> dict[str, Any]:
    if panel_df.height == 0:
        return {
            "rows": 0,
            "symbols": 0,
            "coverage_window": 0.0,
            "span_days": {},
            "stale_rows": 0,
        }
    wr = panel.window_rows
    dates = panel.calendar_np[wr]
    d = panel_df["date"].to_numpy().astype("datetime64[D]")
    in_window = (d >= dates[0]) & (d <= dates[-1])
    win_rows = int(in_window.sum())
    # coverage relative to bars in window on dates where the factor exists
    has_bar = panel.has_bar[wr]
    n_bar_rows = int(has_bar.sum())
    span = panel_df["window_span_days"].drop_nulls().to_numpy() if "window_span_days" in panel_df.columns else np.array([])
    stale_rows = int(panel_df["stale_flag"].sum()) if "stale_flag" in panel_df.columns else 0
    by_year: dict[str, int] = {}
    for y in panel_df.with_columns(pl.col("date").dt.year().alias("y")).group_by("y").len().sort("y").to_dicts():
        by_year[str(y["y"])] = int(y["len"])
    return {
        "rows": int(panel_df.height),
        "rows_in_window": win_rows,
        "symbols": int(panel_df["symbol"].n_unique()),
        "bars_in_window": n_bar_rows,
        "coverage_of_bars_in_window": round_or_none(
            win_rows / n_bar_rows if n_bar_rows else None
        ),
        "stale_rows": stale_rows,
        "stale_ratio": round_or_none(stale_rows / panel_df.height if panel_df.height else None),
        "window_span_days": {
            "mean": round_or_none(float(np.mean(span))) if span.size else None,
            "p95": round_or_none(float(np.quantile(span, 0.95))) if span.size else None,
            "max": int(np.max(span)) if span.size else None,
        },
        "window_mode_counts": panel_df.group_by("window_mode").len().to_dicts() if "window_mode" in panel_df.columns else [],
        "by_year": by_year,
        "min_date": str(panel_df["date"].min()),
        "max_date": str(panel_df["date"].max()),
    }


def _value_describe(factor: np.ndarray) -> dict[str, Any]:
    v = factor[np.isfinite(factor)]
    if v.size == 0:
        return {"n": 0}
    d = describe_series(v)
    return {k: (round_or_none(x) if isinstance(x, float) else x) for k, x in d.items()}


def run_factor_analysis(
    panel: ResearchPanel,
    calc: ForwardReturnCalculator,
    config: FactorAnalysisConfig,
    *,
    factor_panel_raw: pl.DataFrame | None = None,
    definition_override: Any | None = None,
) -> FactorAnalysisResult:
    """Run the full single-factor research pipeline on a loaded panel."""
    registry = get_default_registry()
    key = config.factor
    base_defn = definition_override if definition_override is not None else registry.get(key)
    defn = resolve_definition(
        base_defn,
        parameters=config.parameters or None,
        window=config.window,
        min_observations=config.min_observations,
    )
    wcfg = config.effective_window_config(defn)
    higher_is_better = (
        bool(config.higher_is_better)
        if config.higher_is_better is not None
        else defn.direction == "higher_is_better"
    )
    if factor_panel_raw is None:
        factor_panel_raw = compute_factor_panel_ex(
            panel.bars, defn, window_config=wcfg, calendar=panel.calendar
        )
    raw_matrix = panel.matrix_from_long(factor_panel_raw, "factor_value")
    wr = panel.window_rows
    dates = panel.window_dates
    F_raw = raw_matrix[wr]

    identity_pp = _is_identity_preprocess(config.preprocess)
    if identity_pp:
        processed_df = factor_panel_raw
        F = F_raw
        pp_result = None
    else:
        pp_result = preprocess_panel(factor_panel_raw, config.preprocess)
        processed_df = pp_result.frame
        F = panel.matrix_from_long(processed_df, "factor_value")[wr]
    used_processed = not identity_pp
    # orientation for quantile/decay "Top": favourable end of the factor
    # (higher values for higher_is_better; negated for lower_is_better).
    # IC/RankIC remain raw factor-value correlations (sign reflects direction metadata).
    score_F = F if higher_is_better else -F

    # forward returns
    horizons = sorted(
        set(config.decay_horizons)
        | set(config.quantile_horizons)
        | set(config.extreme_horizons)
        | {config.primary_horizon}
    )
    R: dict[int, np.ndarray] = {}
    for h in horizons:
        R[h] = calc.forward_returns(h, config.return_mode, config.sample)[wr]
    primary_h = int(config.primary_horizon)
    if primary_h not in R:
        R[primary_h] = calc.forward_returns(primary_h, config.return_mode, config.sample)[wr]

    ic_cfg = IcConfig(
        min_obs=config.min_obs,
        n_bootstrap=config.bootstrap,
        bootstrap_seed=config.random_seed,
        hac_lag=config.ic_hac_lag,
    )
    ic_by_horizon: dict[int, float | None] = {}
    rank_ic_by_horizon: dict[int, float | None] = {}
    ic_summaries: dict[str, Any] = {}
    primary_ic_result: dict[str, Any] | None = None
    for h in config.decay_horizons:
        if h not in R:
            R[h] = calc.forward_returns(h, config.return_mode, config.sample)[wr]
        res = cross_sectional_ic(F, R[h], min_obs=config.min_obs, compute_rank_ic=True)
        ic_s = summarize_ic(
            res["ic"], dates, horizon=h, config=IcConfig(min_obs=config.min_obs, n_bootstrap=0, hac_lag=config.ic_hac_lag)
        )
        ric_s = summarize_ic(
            res["rank_ic"], dates, horizon=h, config=IcConfig(min_obs=config.min_obs, n_bootstrap=0, hac_lag=config.ic_hac_lag)
        )
        ic_by_horizon[h] = finite(ic_s.get("mean"))
        rank_ic_by_horizon[h] = finite(ric_s.get("mean"))
        if h == primary_h:
            ic_full = summarize_ic(res["ic"], dates, horizon=h, config=ic_cfg)
            ric_full = summarize_ic(res["rank_ic"], dates, horizon=h, config=ic_cfg)
            primary_ic_result = {
                "ic": ic_full,
                "rank_ic": ric_full,
                "ic_frame": build_ic_frame(
                    dates, res["ic"], res["rank_ic"], rolling_windows=ic_cfg.rolling_windows
                ),
            }
            ic_summaries["primary_ic"] = seed_ic_summary(ic_full)
            ic_summaries["primary_rank_ic"] = seed_ic_summary(ric_full)
        ic_summaries[f"h{h}"] = {
            "horizon": int(h),
            "ic": seed_ic_summary(ic_s),
            "rank_ic": seed_ic_summary(ric_s),
        }
    if primary_ic_result is None:
        primary_ic_result = analyze_ic(F, R[primary_h], dates, horizon=primary_h, config=ic_cfg)
        ic_summaries["primary_ic"] = seed_ic_summary(primary_ic_result["ic"])
        ic_summaries["primary_rank_ic"] = seed_ic_summary(primary_ic_result["rank_ic"])
    ic_frame = primary_ic_result["ic_frame"]
    monthly_frame = monthly_ic_table(ic_frame, "ic")
    yearly_frame = yearly_ic_table(ic_frame, "ic")
    monthly_rank_frame = monthly_ic_table(ic_frame, "rank_ic")
    yearly_rank_frame = yearly_ic_table(ic_frame, "rank_ic")

    # raw vs processed comparison at primary horizon
    raw_comp = None
    if not identity_pp:
        raw_res = cross_sectional_ic(F_raw, R[primary_h], min_obs=config.min_obs, compute_rank_ic=True)
        raw_ic_s = summarize_ic(raw_res["ic"], dates, horizon=primary_h, config=IcConfig(min_obs=config.min_obs))
        raw_ric_s = summarize_ic(raw_res["rank_ic"], dates, horizon=primary_h, config=IcConfig(min_obs=config.min_obs))
        raw_comp = {
            "raw_ic_mean": round_or_none(raw_ic_s.get("mean")),
            "raw_rank_ic_mean": round_or_none(raw_ric_s.get("mean")),
            "processed_ic_mean": round_or_none(ic_summaries["primary_ic"].get("mean")),
            "processed_rank_ic_mean": round_or_none(ic_summaries["primary_rank_ic"].get("mean")),
            "preprocess_summary": pp_result.summary if pp_result else None,
        }

    # quantile analyses
    quantile_frames: list[pl.DataFrame] = []
    quantile_nav_frames: list[pl.DataFrame] = []
    quantile_per_date_frames: list[pl.DataFrame] = []
    quantile_results: dict[str, Any] = {}
    q_horizons = sorted(set(config.quantile_horizons) | {primary_h})
    for h in q_horizons:
        groups_list = [config.quantiles] if h != primary_h else sorted(set(config.quantile_group_sets) | {config.quantiles})
        for ng in groups_list:
            qcfg = QuantileConfig(
                n_groups=int(ng),
                min_obs=config.min_obs,
                include_median=config.include_quantile_median and h == primary_h,
                include_characteristics=config.include_characteristics and h == primary_h and ng == config.quantiles,
            )
            qres = quantile_analysis(
                score_F,
                R[h],
                dates,
                horizon=h,
                config=qcfg,
                future_delisted=calc.future_delisted_matrix(h)[wr] if (h == primary_h and ng == config.quantiles) else None,
                st_matrix=panel.st_matrix[wr] if (h == primary_h and ng == config.quantiles) else None,
                amount=panel.amount[wr] if (h == primary_h and ng == config.quantiles) else None,
                price=panel.raw_close[wr] if (h == primary_h and ng == config.quantiles) else None,
                volatility=panel.return_volatility(20)[wr] if (h == primary_h and ng == config.quantiles) else None,
                executable=(
                    np.isfinite(calc.forward_returns(h, "close_to_close", "execution_aware")[wr])
                    if (h == primary_h and ng == config.quantiles)
                    else None
                ),
            )
            qsummary = qres["summary"]
            key_name = f"h{h}_g{ng}"
            quantile_results[key_name] = qsummary
            gf = qres["group_frame"]
            if gf.height:
                quantile_frames.append(gf.with_columns(pl.lit(int(h)).alias("horizon"), pl.lit(int(ng)).alias("n_groups")))
            nf = qres["nav_frame"]
            if nf.height:
                quantile_nav_frames.append(nf.with_columns(pl.lit(int(h)).alias("horizon"), pl.lit(int(ng)).alias("n_groups")))
            pf = qres["per_date_frame"]
            if pf.height:
                quantile_per_date_frames.append(pf.with_columns(pl.lit(int(h)).alias("horizon"), pl.lit(int(ng)).alias("n_groups")))

    # quantile spread by horizon for decay
    spread_by_horizon: dict[int, float | None] = {}
    ranks_F = rank_rows(score_F)
    n_valid_F = np.isfinite(ranks_F).sum(axis=1, keepdims=True).astype(np.float64)
    with np.errstate(invalid="ignore"):
        frac_F = (ranks_F - 1.0) / np.maximum(n_valid_F, 1.0)
    top_m = np.isfinite(frac_F) & (frac_F >= 0.9)
    bot_m = np.isfinite(frac_F) & (frac_F < 0.1)
    for h in config.decay_horizons:
        if h not in R:
            R[h] = calc.forward_returns(h, config.return_mode, config.sample)[wr]
        fw = R[h]
        tv = top_m & np.isfinite(fw)
        bv = bot_m & np.isfinite(fw)
        with np.errstate(invalid="ignore", divide="ignore"):
            tr = np.where(tv.sum(axis=1) > 0, np.where(tv, fw, 0.0).sum(axis=1) / np.maximum(tv.sum(axis=1), 1), np.nan)
            br = np.where(bv.sum(axis=1) > 0, np.where(bv, fw, 0.0).sum(axis=1) / np.maximum(bv.sum(axis=1), 1), np.nan)
        sp = tr - br
        spv = sp[np.isfinite(sp)]
        spread_by_horizon[h] = float(spv.mean()) if spv.size else None

    # decay
    decay_res = decay_analysis(
        score_F,
        dates,
        ic_by_horizon=ic_by_horizon,
        rank_ic_by_horizon=rank_ic_by_horizon,
        spread_by_horizon=spread_by_horizon,
        horizon_of_interest=primary_h,
        config=DecayConfig(horizons=tuple(sorted(config.decay_horizons)), top_fraction=0.10),
        precomputed_ranks=ranks_F,
    )

    # extreme
    extreme_res = None
    if config.include_extreme:
        future_del_by_h = {
            h: calc.future_delisted_matrix(h)[wr] for h in config.extreme_horizons
        }
        exec_by_h = {
            h: np.isfinite(calc.forward_returns(h, "close_to_close", "execution_aware")[wr])
            for h in config.extreme_horizons
        }
        susp_by_h = {
            h: (
                calc.reason_matrix(h, "close_to_close", "complete_case")[wr]
                == REASON_SUSPENDED_AT_TARGET
            )
            for h in config.extreme_horizons
        }
        # recent 20-day data gap using the full loaded calendar (includes warm-up)
        hb_full = panel.has_bar.astype(np.int64)
        _z = np.zeros((1, hb_full.shape[1]), dtype=np.int64)
        _cs = np.vstack([_z, np.cumsum(hb_full, axis=0)])
        _last20_full = np.zeros_like(hb_full)
        if hb_full.shape[0] >= 20:
            _last20_full[19:] = _cs[20:] - _cs[:-20]
        recent_gap = (_last20_full < 20)[wr]
        ever_delisted = np.array(
            [bool(panel.symbol_meta.get(s, {}).get("is_delisted", False)) for s in panel.symbols],
            dtype=bool,
        )
        extreme_res = extreme_analysis(
            F,
            {h: R[h] for h in config.extreme_horizons},
            dates,
            higher_is_better=higher_is_better,
            config=ExtremeConfig(
                horizons=tuple(config.extreme_horizons),
                include_characteristics=config.include_characteristics,
                min_obs=config.min_obs,
                seed=config.random_seed,
            ),
            future_delisted_by_horizon=future_del_by_h,
            st_matrix=panel.st_matrix[wr],
            raw_close=panel.raw_close[wr],
            amount=panel.amount[wr],
            volatility=panel.return_volatility(20)[wr],
            has_bar=panel.has_bar[wr],
            executable_by_horizon=exec_by_h,
            suspended_by_horizon=susp_by_h,
            recent_gap=recent_gap,
            ever_delisted=ever_delisted,
        )

    # turnover
    turnover_res = None
    turnover_compare = None
    if config.include_turnover:
        tcfg = TurnoverConfig(top_n=int(config.top_n), min_obs=config.min_obs)
        turnover_res = turnover_analysis(
            F,
            dates,
            rebalance_frequency=config.turnover_frequency,
            higher_is_better=higher_is_better,
            config=tcfg,
        )
        if config.include_turnover_compare:
            turnover_compare = compare_rebalance_frequencies(
                F, dates, higher_is_better=higher_is_better, config=tcfg
            )

    # stability
    stability_res = None
    if config.include_stability:
        stability_res = stability_analysis(
            F,
            R[primary_h],
            dates,
            higher_is_better=higher_is_better,
            panel=panel,
            window_rows=wr,
            config=StabilityConfig(horizon=primary_h, min_obs=config.min_obs),
        )

    # forward-return sample comparison at primary horizon (all three samples)
    sample_comparison: dict[str, Any] = {}
    sample_frames: list[pl.DataFrame] = []
    sample_list = (
        ("complete_case", "delisting_adjusted", "execution_aware")
        if config.include_forward_sample_comparison
        else ()
    )
    for smp in sample_list:
        r_s = calc.forward_returns(primary_h, config.return_mode, smp)[wr]
        res_s = cross_sectional_ic(F, r_s, min_obs=config.min_obs, compute_rank_ic=True)
        ic_s = summarize_ic(res_s["ic"], dates, horizon=primary_h, config=IcConfig(min_obs=config.min_obs))
        ric_s = summarize_ic(res_s["rank_ic"], dates, horizon=primary_h, config=IcConfig(min_obs=config.min_obs))
        sample_comparison[smp] = {
            "ic_mean": round_or_none(ic_s.get("mean")),
            "rank_ic_mean": round_or_none(ric_s.get("mean")),
            "ic_t_stat": round_or_none(ic_s.get("t_stat")),
            "n_dates": ic_s.get("n_dates"),
            "missing_analysis": calc.missing_analysis(primary_h, smp),
            "mean_forward_return": round_or_none(float(np.nanmean(r_s))) if np.isfinite(r_s).any() else None,
        }
        sample_frames.append(
            pl.DataFrame(
                [
                    {
                        "sample": smp,
                        "horizon": primary_h,
                        "return_mode": config.return_mode,
                        "ic_mean": sample_comparison[smp]["ic_mean"],
                        "rank_ic_mean": sample_comparison[smp]["rank_ic_mean"],
                        "ic_t_stat": sample_comparison[smp]["ic_t_stat"],
                        "n_dates": sample_comparison[smp]["n_dates"],
                        "mean_forward_return": sample_comparison[smp]["mean_forward_return"],
                        "missing_ratio": sample_comparison[smp]["missing_analysis"].get("missing_ratio"),
                    }
                ]
            )
        )
    missing_by_horizon = {
        str(h): calc.missing_analysis(h, config.sample) for h in sorted(config.decay_horizons)
    }

    # data quality
    quality = {
        "factor_computation": _factor_panel_quality(factor_panel_raw, panel),
        "processed_panel": _factor_panel_quality(processed_df, panel) if not identity_pp else None,
        "factor_value_distribution": _value_describe(F),
        "preprocess": pp_result.summary if pp_result else {"identity": True},
        "raw_vs_processed": raw_comp,
        "neutralization_availability": exposure_availability(panel.store),
        "forward_return_missing": missing_by_horizon,
        "forward_return_samples_primary_horizon": {
            k: v["missing_analysis"] for k, v in sample_comparison.items()
        }
        if sample_comparison
        else None,
        "panel": panel.metadata(),
    }

    summary: dict[str, Any] = {
        "factor_id": defn.factor_id,
        "definition": defn.to_dict(),
        "direction_used": "higher_is_better" if higher_is_better else "lower_is_better",
        "config": config.to_dict(),
        "config_hash": config.hash(),
        "data_version": panel.data_version,
        "window_config": wcfg.to_dict(),
        "effective_definition": defn.to_dict(),
        "ic": {
            "primary_horizon": primary_h,
            "sample": config.sample,
            "return_mode": config.return_mode,
            "primary_ic": ic_summaries["primary_ic"],
            "primary_rank_ic": ic_summaries["primary_rank_ic"],
            "by_horizon": ic_summaries,
        },
        "quantile": quantile_results,
        "decay": decay_res["summary"],
        "extreme": extreme_res["summary"] if extreme_res else None,
        "turnover": turnover_res["summary"] if turnover_res else None,
        "turnover_compare": turnover_compare["summary"] if turnover_compare else None,
        "stability": stability_res["summary"] if stability_res else None,
        "forward_return_sample_comparison": sample_comparison,
        "data_quality_summary": {
            "coverage_of_bars_in_window": quality["factor_computation"].get("coverage_of_bars_in_window"),
            "stale_rows": quality["factor_computation"].get("stale_rows"),
            "neutralization_market_cap_available": quality["neutralization_availability"]["market_cap"]["available"],
            "neutralization_industry_available": quality["neutralization_availability"]["industry"]["available"],
        },
        "preprocess_identity": identity_pp,
    }

    frames: dict[str, pl.DataFrame] = {
        "ic": primary_ic_result["ic_frame"],
        "monthly_ic": monthly_frame,
        "yearly_ic": yearly_frame,
        "monthly_rank_ic": monthly_rank_frame,
        "yearly_rank_ic": yearly_rank_frame,
        "quantile_returns": pl.concat(quantile_frames, how="vertical_relaxed") if quantile_frames else pl.DataFrame(),
        "quantile_nav": pl.concat(quantile_nav_frames, how="vertical_relaxed") if quantile_nav_frames else pl.DataFrame(),
        "quantile_per_date": pl.concat(quantile_per_date_frames, how="vertical_relaxed") if quantile_per_date_frames else pl.DataFrame(),
        "factor_decay": decay_res["frame"],
        "turnover": turnover_res["frame"] if turnover_res else pl.DataFrame(),
        "stability": stability_res["frame"] if stability_res else pl.DataFrame(),
        "forward_return_samples": pl.concat(sample_frames, how="vertical_relaxed") if sample_frames else pl.DataFrame(),
    }
    if extreme_res is not None:
        frames["extreme_groups"] = extreme_res["groups_frame"]
        frames["extreme_value_bins"] = extreme_res["value_bins_frame"]
        frames["extreme_heatmap"] = extreme_res["heatmap_frame"]
        frames["extreme_rank_curve"] = extreme_res["rank_curve_frame"]
        frames["extreme_scatter"] = extreme_res["scatter_frame"]

    return FactorAnalysisResult(
        factor_id=defn.factor_id,
        definition=defn.to_dict(),
        config=config,
        config_hash=config.hash(),
        data_version=panel.data_version,
        summary=summary,
        data_quality=quality,
        frames=frames,
        factor_panel_raw=factor_panel_raw,
        factor_panel_processed=processed_df,
        matrix_raw=F_raw,
        matrix_processed=F,
        used_processed=used_processed,
    )
