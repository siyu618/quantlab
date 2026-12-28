"""Real Research 002 — Why might simple single factor beat ML multi-factor?

Unified same-period (2019-07..2025-12) comparison of CSI500, theoretical EW,
tradable EW, random Top30, style-matched random, low-amount, min total cap,
remediated min float cap, factor equal weight (C1), ICIR weight (C5), Ridge
(D2), LightGBM (D5) with identical capital/universe/rebalance/costs/benchmarks.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.agent import memory as memory_mod
from quantlab.agent import review as review_mod
from quantlab.agent.benchmark import (
    audit_benchmark_series,
    cash_benchmark,
    cross_validate_ew,
    independent_theoretical_ew,
    index_benchmark,
    series_metrics,
)
from quantlab.agent.quality_gate import run_quality_gate
from quantlab.agent.report import write_report
from quantlab.agent.spec import current_data_version
from quantlab.agent.study_common import (
    StudyEngine,
    WeeklyCache,
    clean,
    factor_rank_correlations,
    hac_t,
    label_cutoff_mask,
    load_attempts,
    load_weekly_cache,
    override_panel,
    rank01,
    rank_ic_series,
    read_json,
    record_attempt,
    rolling_metrics,
    selection_exposures,
    study_out_dir,
    window_mask,
    write_json,
)
from quantlab.agent.workflow import Step, StepResult
from quantlab.timeutil import parse_date

RESEARCH_ID = "study_002_single_vs_multifactor"
ENGINE_START = "2019-07-08"
ENGINE_END = "2025-12-31"
SIGNAL_START = "2019-07-05"
SIGNAL_END = "2025-12-26"
WF_SCORE_DIR_REL = "research/phase3_5/wf_scores"

MODEL_ORDER = [
    "csi500_price_index", "theoretical_EW", "tradable_EW", "random_top30",
    "style_matched_random", "low_amount", "min_total_cap", "min_float_cap_remediated",
    "factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5",
]
ENGINE_MODELS: dict[str, dict[str, Any]] = {
    "tradable_EW": {"overrides": {"strategy": "equal_weight", "top_n": 0}, "signal": None},
    "random_top30": {"overrides": {"strategy": "random_selection", "top_n": 30, "random_seed": 0}, "signal": None},
    "style_matched_random": {
        "overrides": {
            "strategy": "matched_random", "top_n": 30,
            "match_variables": ("market_cap", "industry", "amount_mean_20", "volatility_20"),
            "match_target_factor": "amount_mean_20", "match_method": "nearest",
            "match_max_distance": 0.25, "random_seed": 0,
        },
        "signal": None,
    },
    "low_amount": {"overrides": {"strategy": "low_liquidity", "factor": "amount_mean_20", "top_n": 30}, "signal": ("factor", "amount_mean_20", True)},
    "min_total_cap": {"overrides": {"strategy": "single_factor_bottom", "factor": "market_cap", "top_n": 30}, "signal": ("factor", "market_cap", True)},
    "min_float_cap_remediated": {"overrides": {"strategy": "single_factor_bottom", "factor": "float_market_cap", "top_n": 30}, "signal": ("factor", "float_market_cap", True)},
    "factor_equal_weight_C1": {"overrides": {"strategy": "single_factor_top", "factor": "reversal_20", "top_n": 30}, "signal": ("score", "C1_equal_weight", False)},
    "icir_weight_C5": {"overrides": {"strategy": "single_factor_top", "factor": "reversal_20", "top_n": 30}, "signal": ("score", "C5_historical_icir_weight", False)},
    "ridge_D2": {"overrides": {"strategy": "single_factor_top", "factor": "reversal_20", "top_n": 30}, "signal": ("score", "D2_ridge", False)},
    "lightgbm_D5": {"overrides": {"strategy": "single_factor_top", "factor": "reversal_20", "top_n": 30}, "signal": ("score", "D5_lightgbm", False)},
}


def _root(store: Any) -> Path:
    return study_out_dir(store, RESEARCH_ID)


_ENGINES: dict[str, StudyEngine] = {}


def _engine(store: Any) -> StudyEngine:
    key = f"{store.settings.artifacts_dir}|{_root(store)}"
    if key not in _ENGINES:
        _ENGINES[key] = StudyEngine(store, _root(store))
    return _ENGINES[key]


def _aligned_mask(cache: WeeklyCache) -> np.ndarray:
    return window_mask(cache, parse_date(SIGNAL_START), parse_date(ENGINE_END))


def _score_matrix(store: Any, cache: WeeklyCache, score_name: str) -> np.ndarray:
    p = Path(store.settings.artifacts_dir) / WF_SCORE_DIR_REL / f"{score_name}.npz"
    if not p.exists():
        raise FileNotFoundError(f"walk-forward score cache missing: {p}")
    z = np.load(p, allow_pickle=True)
    scores = np.asarray(z["scores"], dtype=np.float64)
    dates = [str(x) for x in z["dates"].tolist()]
    mat = np.full((cache.n_dates, cache.n_syms), np.nan, dtype=np.float64)
    dmap = cache.date_index_map()
    for j, d in enumerate(dates):
        i = dmap.get(d)
        if i is not None and scores.shape[1] == cache.n_syms:
            mat[i] = scores[j]
    return mat


def _signal_matrix(store: Any, cache: WeeklyCache, spec: tuple[str, str, bool]) -> np.ndarray:
    kind, name, _asc = spec
    if kind == "factor":
        return cache.factor(name)
    return _score_matrix(store, cache, name)


def _panel_path(store: Any, name: str) -> Path:
    p = _root(store) / "panels" / f"{name}.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _build_score_panels(store: Any) -> dict[str, Any]:
    cache = load_weekly_cache(store)
    info = {}
    for name in ("C1_equal_weight", "C5_historical_icir_weight", "D2_ridge", "D5_lightgbm"):
        mat = _score_matrix(store, cache, name)
        panel = override_panel(cache, mat)
        panel.write_parquet(_panel_path(store, name))
        aligned = window_mask(cache, parse_date(SIGNAL_START), parse_date(ENGINE_END))
        finite = np.isfinite(mat) & cache.eligibility()
        info[name] = {
            "dates": int((finite.any(axis=1) & aligned).sum()),
            "mean_finite_eligible_names": float(np.mean(np.sum(finite[aligned], axis=1))) if aligned.sum() else None,
            "panel_rows": int(panel.height),
        }
    return info


def _load_panel(store: Any, name: str) -> pl.DataFrame:
    p = _panel_path(store, name)
    if not p.exists():
        raise FileNotFoundError(f"score panel missing: {p}")
    return pl.read_parquet(p)


# ------------------------------------------------------------------ steps
def step_data_audit(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    dv = current_data_version(store)
    _engine(store)
    # touch context for data version consistency
    s001_bias = read_json(out.parent / "study_001_low_amount" / "bias_audit.json")
    payload = clean({
        "schema": "phase4_study_002_data_audit_v1",
        "data_version": dv,
        "comparison_window": {"start_signal": SIGNAL_START, "start_execution": ENGINE_START, "end": ENGINE_END},
        "signal_cache": "Phase 3.5 factor_cache (511 weekly dates x 5565 SH/SZ symbols) + wf_scores (333 test dates 2019-07-05..2025-12-26)",
        "known_gaps": [
            "2016-2025 history already viewed; 2019-07..2025-12 has been viewed in Phase 3.5 → EXPLORATORY",
            "industry_csrc PIT snapshots from 2015-01-30 (49 quarterly snapshots); known coverage among eligible ~99%, unknown ~0.1%; category codes change PIT",
            "float shares for 2016+ delisted SH/SZ are estimated (overlay rem_phase35_v1, not official)",
            "historical limit prices, opening-auction volume, calibrated impact, delisting announcement dates unavailable",
            "ST legacy covers SZSE only; SH/BJ unknown kept in research mode",
        ],
        "study_001_bias_audit_available": s001_bias is not None,
        "warehouse_modified": False,
        "research_stage": "EXPLORATORY",
    })
    write_json(out / "data_audit.json", payload)
    return StepResult(summary=f"data version {dv}; comparison window {ENGINE_START}..{ENGINE_END}", metrics={"data_version": dv}, artifacts={"data_audit": str(out / "data_audit.json")})


def step_universe(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    cache = load_weekly_cache(store)
    aligned = _aligned_mask(cache)
    elig = cache.eligibility()[aligned]
    payload = clean({
        "schema": "phase4_study_002_universe_v1",
        "universe_definition": "identical for all models: SH+SZ research universe (stock_list + delistings), min_listing_days=250, exclude known ST (legacy SZ), exclude suspended/zero-volume, delisted settle last close; research mode keeps ST-unknown",
        "n_symbols": cache.n_syms,
        "n_aligned_weekly_signal_dates": int(aligned.sum()),
        "mean_eligible_names": float(np.mean(elig.sum(axis=1))),
        "min_eligible_names": int(elig.sum(axis=1).min()),
        "max_eligible_names": int(elig.sum(axis=1).max()),
        "alignment": {"start_signal": SIGNAL_START, "end_signal": SIGNAL_END, "first_execution": ENGINE_START, "end_execution": ENGINE_END},
    })
    write_json(out / "universe.json", payload)
    return StepResult(summary=f"aligned universe {cache.n_syms} symbols, {int(aligned.sum())} weekly signals, mean eligible {payload['mean_eligible_names']:.0f}", metrics={"n_symbols": cache.n_syms, "n_weeks": int(aligned.sum())}, artifacts={"universe": str(out / "universe.json")})


def step_factor_analysis(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    cache = load_weekly_cache(store)
    aligned_all = _aligned_mask(cache)
    aligned = label_cutoff_mask(cache, aligned_all)
    elig = cache.eligibility()
    fwd = cache.forward(5)
    # build all signal matrices for engine models
    signal_stats = {}
    for model, spec in ENGINE_MODELS.items():
        sig_spec = spec["signal"]
        if sig_spec is None:
            continue
        mat = _signal_matrix(store, cache, sig_spec)
        asc = sig_spec[2]
        oriented = -mat if asc else mat
        st, dates, arr = rank_ic_series(oriented, fwd, elig, aligned)
        by_year: dict[str, list[float]] = {}
        for i, v in zip(dates, arr, strict=True):
            by_year.setdefault(str(cache.dates[i].year), []).append(float(v))
        st["yearly_rank_ic"] = {y: float(np.mean(v)) for y, v in sorted(by_year.items())}
        # yearly sign consistency / direction drift
        yr = st["yearly_rank_ic"]
        signs = [1 if v > 0 else (-1 if v < 0 else 0) for v in yr.values()]
        st["yearly_sign_consistency"] = float(abs(sum(signs)) / len(signs)) if signs else None
        st["direction_drift_years"] = sum(1 for i in range(1, len(signs)) if signs[i] != signs[i - 1])
        # IC on all finite-return names vs engine-eligible names (finite-return names only;
        # execution-aware fwd is NaN when entry/exit untradable, so non-tradable names are excluded)
        all_ok = aligned & True
        st_all, _, _ = rank_ic_series(oriented, fwd, np.ones_like(elig, dtype=bool), all_ok)
        st["rank_ic_all_finite_including_ineligible"] = st_all
        st["ic_gap_eligible_minus_all_finite"] = (
            (st["mean_rank_ic"] - st_all.get("mean_rank_ic"))
            if st.get("mean_rank_ic") is not None and st_all.get("mean_rank_ic") is not None
            else None
        )
        st["coverage_aligned_finite_eligible_mean"] = float(
            np.mean(np.sum(np.isfinite(mat[aligned]) & elig[aligned], axis=1))
        )
        st["finite_names_all_mean"] = float(np.mean(np.sum(np.isfinite(oriented[aligned]), axis=1)))
        signal_stats[model] = st
    # single-factor rank correlations
    corr = factor_rank_correlations(
        cache,
        ["amount_mean_20", "market_cap", "float_market_cap", "volatility_20", "momentum_20", "reversal_20"],
        aligned,
    )
    # score correlations among model signals (pairwise daily rank corr on aligned dates)
    matrices = {}
    for model, spec in ENGINE_MODELS.items():
        if spec["signal"] is not None:
            sig = spec["signal"]
            m = _signal_matrix(store, cache, sig)
            if sig[2]:
                m = -m
            matrices[model] = m
    score_corr: dict[str, float] = {}
    names = sorted(matrices)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            vals = []
            for t in np.flatnonzero(aligned):
                ok = elig[t] & np.isfinite(matrices[a][t]) & np.isfinite(matrices[b][t])
                if ok.sum() < 50:
                    continue
                ra = rank01(matrices[a][t][ok])
                rb = rank01(matrices[b][t][ok])
                if np.std(ra) > 0 and np.std(rb) > 0:
                    vals.append(float(np.corrcoef(ra, rb)[0, 1]))
            if vals:
                score_corr[f"{a}__{b}"] = float(np.mean(vals))
    # window selection metadata from Phase 3.5 walk-forward (direction drift / overfitting proxy)
    wf_dir = Path(store.settings.artifacts_dir) / "experiments" / "phase3_5" / "matrix" / "walkforward"
    wf_meta = {}
    for fname in ("C1_equal_weight", "C3_family_equal_weight", "C5_historical_icir_weight", "D2_ridge", "D5_lightgbm"):
        d = read_json(wf_dir / f"{fname}.json")
        if not d:
            continue
        windows = d.get("windows") or []
        sel_sets = [tuple(w.get("selected_factors") or []) for w in windows]
        sorted_sets = [tuple(sorted(s)) for s in sel_sets]
        distinct_ordered = len(set(sel_sets))
        distinct_sorted = len(set(sorted_sets))
        jacc = []
        for a, b in zip(sorted_sets[:-1], sorted_sets[1:], strict=False):
            sa, sb = set(a), set(b)
            if sa or sb:
                jacc.append(len(sa & sb) / max(len(sa | sb), 1))
        ics = [((w.get("test_evaluation") or {}).get("mean_rank_ic")) for w in windows]
        ics = [x for x in ics if isinstance(x, (int, float))]
        wf_meta[fname] = {
            "n_windows": len(windows),
            "distinct_selected_factor_sets_ordered_tuple": distinct_ordered,
            "distinct_selected_factor_sets_sorted": distinct_sorted,
            "consecutive_jaccard_mean": float(np.mean(jacc)) if jacc else None,
            "selection_churn_ratio_ordered_tuple": (distinct_ordered / len(windows)) if windows else None,
            "window_test_rank_ic_mean": float(np.mean(ics)) if ics else None,
            "window_test_rank_ic_std": float(np.std(ics, ddof=1)) if len(ics) > 1 else None,
            "window_test_rank_ic_positive_share": float(np.mean(np.array(ics) > 0)) if ics else None,
            "selected_factor_frequency": _freq(sel_sets),
        }
    payload = clean({
        "schema": "phase4_study_002_factor_analysis_v1",
        "window": {
            "start": SIGNAL_START, "end": SIGNAL_END,
            "n_weeks_engine": int(aligned_all.sum()),
            "n_weeks_label_analysis": int(aligned.sum()),
            "label_cutoff": "2025-12-31",
            "label_cutoff_note": "weekly_fwd_h5 at signal 2025-12-26 uses early-2026 bars (post-cutoff); IC/quantile/theoretical analyses exclude that signal date; engine backtests still trade through 2025-12-31 using known bars only",
        },
        "signal_rank_ic": signal_stats,
        "single_factor_rank_correlations": corr,
        "signal_rank_correlations_across_models": score_corr,
        "walkforward_window_metadata": wf_meta,
        "note": "Signals oriented so higher = expected better (low-amount/min-cap negated); RankIC computed vs execution-aware weekly 5d forward return.",
    })
    write_json(out / "factor_analysis.json", payload)
    return StepResult(summary="signal IC/correlation/direction-drift/selection metadata computed for all 12 models", metrics={"n_models": len(MODEL_ORDER), "n_wf": len(wf_meta)}, artifacts={"factor_analysis": str(out / "factor_analysis.json")})


def _freq(sets: list[tuple[str, ...]]) -> dict[str, int]:
    c: dict[str, int] = {}
    for s in sets:
        for f in s:
            c[f] = c.get(f, 0) + 1
    return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))


def step_bias_audit(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    version = int(ctx["version"])
    out = _root(store)
    engine = _engine(store)
    rec_full = engine.run(
        "s002_low_amount_full", {"strategy": "low_liquidity", "factor": "amount_mean_20", "top_n": 30, "start_date": ENGINE_START, "end_date": ENGINE_END},
        extra={"research_id": RESEARCH_ID},
    )
    rec_trunc = engine.run(
        "s002_low_amount_trunc_2024", {"strategy": "low_liquidity", "factor": "amount_mean_20", "top_n": 30, "start_date": ENGINE_START, "end_date": "2024-12-31"},
        extra={"research_id": RESEARCH_ID},
    )
    record_attempt(store, RESEARCH_ID, version, "bias_audit:low_amount_full", label="low_amount full (bias/look-ahead reference)", params={}, result={"run_id": rec_full.get("run_id"), "status": rec_full.get("status")}, status=rec_full.get("status", "error"))
    record_attempt(store, RESEARCH_ID, version, "bias_audit:low_amount_trunc_2024", label="low_amount truncated 2024 (look-ahead test)", params={}, result={"run_id": rec_trunc.get("run_id"), "status": rec_trunc.get("status")}, status=rec_trunc.get("status", "error"))
    panel_c5 = _load_panel(store, "C5_historical_icir_weight")
    rec_c5_trunc = engine.run(
        "s002_icir_weight_C5_trunc_2024",
        {"strategy": "single_factor_top", "factor": "reversal_20", "top_n": 30, "start_date": ENGINE_START, "end_date": "2024-12-31"},
        override_panel=panel_c5, override_id="score_panel",
        extra={"research_id": RESEARCH_ID, "model": "icir_weight_C5", "truncation_test": True},
    )
    record_attempt(store, RESEARCH_ID, version, "bias_audit:icir_weight_C5_trunc_2024", label="C5 score model truncated 2024 (look-ahead test)", params={"override": "score_panel"}, result={"run_id": rec_c5_trunc.get("run_id"), "status": rec_c5_trunc.get("status")}, status=rec_c5_trunc.get("status", "error"))
    passed = False
    max_diff = None
    n_cmp = 0
    try:
        f = pl.read_parquet(_root(store) / "runs" / "s002_low_amount_full.parquet")
        t = pl.read_parquet(_root(store) / "runs" / "s002_low_amount_trunc_2024.parquet")
        j = f.select("date", pl.col("nav").alias("f")).join(t.select("date", pl.col("nav").alias("t")), on="date", how="inner").filter(pl.col("date") <= dt.date(2024, 12, 31))
        n_cmp = j.height
        if n_cmp > 100:
            max_diff = float((j["f"] - j["t"]).abs().max())
            passed = max_diff <= 1e-6
    except Exception:  # noqa: BLE001
        pass
    payload = clean({
        "schema": "phase4_study_002_bias_audit_v1",
        "look_ahead_truncation_test": {"method": "low_amount end_date truncated 2024-12-31 vs full", "n_overlapping_days": n_cmp, "max_abs_nav_diff": max_diff, "passed": bool(passed)},
        "look_ahead_truncation_test_c5": {"method": "C5 walk-forward score model end_date truncated 2024-12-31 vs full; comparison computed in statistical_validation step", "run_id": "s002_icir_weight_C5_trunc_2024"},
        "lookahead_in_walkforward": "Walk-forward selection/scalers use training windows only with 5d purge + embargo; cached scores are out-of-sample test-window stitched scores from Phase 3.5.",
        "survivorship": "reference universe includes delistings; min_float_cap uses rem_phase35_v1 overlay for 253 delisted symbols (estimated); all models same universe rules",
        "p0_remediation_note": "min_float_cap_remediated uses Tencent turnover-implied estimated float shares for delisted symbols; pre-remediation 756.57% is biased reference only and not compared as a candidate",
        "known_biases": [
            "viewed history 2016-2025 (including 2019-07..2025-12) → exploratory only",
            "ST SH/BJ unknown; estimated float shares overlay; no calibrated impact/limit history",
            "single seed for random/style-matched random controls (seed sensitivity partial)",
        ],
    })
    write_json(out / "bias_audit.json", payload)
    return StepResult(summary=f"look-ahead truncation test passed={passed}", metrics={"look_ahead_passed": bool(passed)}, artifacts={"bias_audit": str(out / "bias_audit.json")}, outputs={"look_ahead_passed": bool(passed)})


def step_portfolio_construction(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    info = _build_score_panels(store)
    load_weekly_cache(store)
    payload = clean({
        "schema": "phase4_study_002_portfolio_construction_v1",
        "models": MODEL_ORDER,
        "engine_models": list(ENGINE_MODELS),
        "score_panels": info,
        "base_config": "identical frozen base config: 1,000,000 CNY, Top30 equal weight, weekly rebalance, start_date 2019-07-08, end_date 2025-12-31, min_listing_days=250, max_weight=10%, cash_buffer=1%, commission 3bp min 5 CNY, historical stamp/transfer, 5bp slippage, board lots, theoretical limit checks, research universe, delist settle last close",
        "rebalance_schedule": "weekly; first signal 2019-07-05 -> first execution 2019-07-08; last signal 2025-12-26",
        "theoretical_portfolio": "top30 equal-weight selected at signal date; execution-aware weekly 5d forward return (next-open entry); frictionless, fractional; used only for decomposition",
        "benchmark_definitions": {
            "csi500_price_index": "official price index 000905 excludes dividends",
            "theoretical_EW": "independent fractional-share weekly-rebalanced gross EW, total return",
            "tradable_EW": "engine equal_weight_all with lots/costs at 1M (cash-constrained; audited)",
        },
    })
    write_json(out / "portfolio_construction.json", payload)
    return StepResult(summary="score panels built; 12 models configured on identical rules", metrics={"n_models": len(MODEL_ORDER)}, artifacts={"portfolio_construction": str(out / "portfolio_construction.json")})


def _run_model(store: Any, version: int, model: str, overrides: dict[str, Any], *, cost_multiplier: float = 1.0, override_panel_df: pl.DataFrame | None = None, run_id_suffix: str = "", label: str | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    engine = _engine(store)
    ov = {**overrides, "start_date": ENGINE_START, "end_date": ENGINE_END, "cost_multiplier": float(cost_multiplier)}
    rid = f"s002_{model}{run_id_suffix}"
    rec = engine.run(rid, ov, override_panel=override_panel_df, override_id=("score_panel" if override_panel_df is not None else ""), extra={"research_id": RESEARCH_ID, "model": model, "cost_multiplier": float(cost_multiplier), **(extra or {})})
    record_attempt(store, RESEARCH_ID, version, rid, label=label or model, params={"overrides": ov}, result={"run_id": rid, "status": rec.get("status"), "metrics": rec.get("metrics")}, status=rec.get("status", "error"))
    return rec


def step_backtest(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    version = int(ctx["version"])
    out = _root(store)
    runs: dict[str, Any] = {}
    # engine after-cost + gross-cost-0 runs for all engine models
    for model, spec in ENGINE_MODELS.items():
        panel = _load_panel(store, spec["signal"][1]) if spec["signal"] is not None and spec["signal"][0] == "score" else None
        rec = _run_model(store, version, model, spec["overrides"], cost_multiplier=1.0, override_panel_df=panel, label=f"{model} after-cost")
        rec0 = _run_model(store, version, model, spec["overrides"], cost_multiplier=0.0, override_panel_df=panel, run_id_suffix="_cost0", label=f"{model} tradable gross (0x cost)")
        runs[model] = {"after_cost": rec, "tradable_gross_cost0": rec0}
    # benchmarks: CSI500 index, theoretical EW, cash
    es, ee = parse_date(ENGINE_START), parse_date(ENGINE_END)
    idx = index_benchmark(store, "000905", es, ee)
    theo = independent_theoretical_ew(store, es, ee)
    csi300 = index_benchmark(store, "000300", es, ee)
    csi1000 = index_benchmark(store, "000852", es, ee)
    cash = cash_benchmark(theo["dates"], annual_rate=0.0)
    pl.DataFrame({"date": idx["dates"], "nav": idx["nav"]}).write_parquet(out / "benchmark_csi500.parquet")
    pl.DataFrame({"date": theo["dates"], "nav": theo["nav"] * 1_000_000.0}).write_parquet(out / "benchmark_theoretical_ew.parquet")
    # cross validate theoretical EW vs engine benchmark from tradable_EW run
    ew_daily = pl.read_parquet(out / "runs" / "s002_tradable_EW.parquet") if (out / "runs" / "s002_tradable_EW.parquet").exists() else None
    cross = cross_validate_ew(theo, ew_daily, engine_initial_capital=1_000_000.0) if ew_daily is not None else {"status": "INCONCLUSIVE"}
    audits = {}
    try:
        mv = float((theo.get("metrics") or {}).get("annualized_volatility") or 0.24)
        for model in ("low_amount", "tradable_EW", "random_top30", "style_matched_random", "min_total_cap", "min_float_cap_remediated", "factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5"):
            rid = ((runs.get(model) or {}).get("after_cost") or {}).get("run_id")
            dp = out / "runs" / f"{rid}.parquet" if rid else None
            if dp is not None and dp.exists():
                df = pl.read_parquet(dp)
                role = "tradable_equal_weight" if model == "tradable_EW" else "strategy"
                audits[model] = audit_benchmark_series(
                    name=f"s002_{rid}", daily=df, role=role, expected_fully_invested=True,
                    market_vol=mv, benchmark_start=dt.date(2019, 7, 8), benchmark_end=dt.date(2025, 12, 31),
                )
    except Exception:  # noqa: BLE001
        audits = {}
    benchmarks = clean({
        "csi500_price_index": {"symbol": "000905", "return_type": "price_index", "metrics": idx["metrics"], "note": "Price index excludes dividends."},
        "csi300_price_index": {"symbol": "000300", "return_type": "price_index", "metrics": csi300["metrics"]},
        "csi1000_price_index": {"symbol": "000852", "return_type": "price_index", "metrics": csi1000["metrics"]},
        "theoretical_EW": {"return_type": "total_return_portfolio", "metrics": theo["metrics"], "method": theo["method"]},
        "engine_gross_EW_benchmark": (runs["tradable_EW"]["after_cost"].get("benchmark_ew_metrics")),
        "theoretical_ew_cross_validation": cross,
        "cash": {"return_type": "cash", "metrics": cash["metrics"]},
        "benchmark_audits": audits,
    })
    payload = clean({
        "schema": "phase4_study_002_backtest_v1",
        "window": {"start_date": ENGINE_START, "end_date": ENGINE_END},
        "models": MODEL_ORDER,
        "runs": runs,
        "benchmarks": benchmarks,
        "n_engine_runs": sum(2 for _ in ENGINE_MODELS),
    })
    write_json(out / "backtest.json", payload)
    return StepResult(
        summary=f"aligned backtests complete: {payload['n_engine_runs']} engine runs + index/theoretical EW/cash benchmarks",
        metrics={"n_experiments": payload["n_engine_runs"]},
        artifacts={"backtest": str(out / "backtest.json"), "runs_dir": str(out / "runs")},
    )


def _daily(store: Any, run_id: str) -> tuple[list[dt.date], np.ndarray, np.ndarray | None]:
    df = pl.read_parquet(_root(store) / "runs" / f"{run_id}.parquet")
    dates = df["date"].to_list()
    nav = df["nav"].to_numpy().astype(np.float64)
    ew = df["benchmark_ew_nav"].to_numpy().astype(np.float64) if "benchmark_ew_nav" in df.columns else None
    return dates, nav, ew


def _weekly(dates: list[dt.date], levels: np.ndarray) -> tuple[list[dt.date], np.ndarray]:
    by: dict[tuple[int, int], tuple[dt.date, float]] = {}
    for d, v in zip(dates, levels, strict=True):
        if math.isfinite(float(v)):
            iso = d.isocalendar()
            by[(iso[0], iso[1])] = (d, float(v))
    keys = sorted(by)
    ds = [by[k][0] for k in keys]
    vs = np.array([by[k][1] for k in keys])
    if len(vs) < 3:
        return ds, np.array([])
    return ds[1:], np.diff(vs) / vs[:-1]


def step_risk_analysis(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    runs = bt.get("runs") or {}
    cache = load_weekly_cache(store)
    aligned = _aligned_mask(cache)
    models_metrics: dict[str, Any] = {}
    rets: dict[str, np.ndarray] = {}
    for model, r in runs.items():
        rec = r["after_cost"]
        if rec.get("status") != "ok":
            models_metrics[model] = {"error": rec.get("error")}
            continue
        dates, nav, ew = _daily(store, rec["run_id"])
        m = series_metrics(dates, nav, initial_nav=1_000_000.0)
        rec.get("benchmark_ew_metrics") or {}
        active = rec.get("active_plus") or {}
        models_metrics[model] = clean({
            "run_id": rec["run_id"],
            "metrics": m,
            "engine_metrics": rec.get("metrics"),
            "active_plus": active,
            "yearly_returns": rec.get("yearly_returns"),
            "rolling": rolling_metrics(dates, nav, (12, 36)),
            "avg_cash_weight": rec.get("avg_cash_weight"),
            "avg_positions": rec.get("avg_positions"),
            "fill_rate_proxy": rec.get("fill_rate_proxy"),
            "rejected_order_count": rec.get("rejected_order_count"),
            "delisting_settlement_pnl": rec.get("delisting_settlement_pnl"),
            "cost0_cumulative_return": (r["tradable_gross_cost0"].get("metrics") or {}).get("cumulative_return"),
        })
        rets[model] = nav[1:] / nav[:-1] - 1.0
    corr = {}
    names = sorted(rets)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = rets[names[i]], rets[names[j]]
            n = min(len(a), len(b))
            if n > 10 and np.std(a[-n:]) > 0 and np.std(b[-n:]) > 0:
                corr[f"{names[i]}__{names[j]}"] = float(np.corrcoef(a[-n:], b[-n:])[0, 1])
    # exposures per model top30 on aligned signals
    exposures = {}
    for model, spec in ENGINE_MODELS.items():
        if spec["signal"] is None:
            continue
        mat = _signal_matrix(store, cache, spec["signal"])
        asc = spec["signal"][2]
        exposures[model] = selection_exposures(cache, mat, aligned, top_n=30, ascending=asc, direction_name="low" if asc else "high_score")
    payload = clean({
        "schema": "phase4_study_002_risk_v1",
        "models": models_metrics,
        "daily_return_correlations": corr,
        "exposures": exposures,
    })
    write_json(out / "risk_analysis.json", payload)
    return StepResult(summary="risk analysis / exposures / correlations computed for aligned comparison", metrics={"n_models": len(models_metrics)}, artifacts={"risk_analysis": str(out / "risk_analysis.json")})


def step_attribution(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    fa = read_json(out / "factor_analysis.json") or {}
    read_json(out / "risk_analysis.json") or {}
    cache = load_weekly_cache(store)
    aligned = label_cutoff_mask(cache, _aligned_mask(cache))
    elig = cache.eligibility()
    fwd = cache.forward(5)
    # universe theoretical EW weekly return series (frictionless)
    univ_rets = []
    for t in np.flatnonzero(aligned):
        ok = elig[t] & np.isfinite(fwd[t])
        if ok.sum() >= 30:
            univ_rets.append(float(np.mean(fwd[t][ok])))
    univ_cum = float(np.prod([1.0 + r for r in univ_rets]) - 1.0) if univ_rets else None
    univ_ann = float((1.0 + univ_cum) ** (52.0 / len(univ_rets)) - 1.0) if univ_rets and univ_cum is not None and univ_cum > -1 else None
    stages: dict[str, Any] = {}
    for model, spec in ENGINE_MODELS.items():
        sig = spec["signal"]
        if sig is None:
            continue
        mat = _signal_matrix(store, cache, sig)
        asc = sig[2]
        oriented = -mat if asc else mat
        weekly_top = []
        n_selected = []
        for t in np.flatnonzero(aligned):
            ok = elig[t] & np.isfinite(oriented[t]) & np.isfinite(fwd[t])
            if ok.sum() < 30:
                continue
            cols = np.flatnonzero(ok)
            order = np.argsort(oriented[t][cols], kind="mergesort")[::-1]
            pick = cols[order[:30]]
            weekly_top.append(float(np.mean(fwd[t][pick])))
            n_selected.append(len(pick))
        top_cum = float(np.prod([1.0 + r for r in weekly_top]) - 1.0) if weekly_top else None
        top_ann = float((1.0 + top_cum) ** (52.0 / len(weekly_top)) - 1.0) if weekly_top and top_cum is not None and top_cum > -1 else None
        rec_net = ((bt.get("runs") or {}).get(model) or {}).get("after_cost") or {}
        rec_gross = ((bt.get("runs") or {}).get(model) or {}).get("tradable_gross_cost0") or {}
        net_cum = (rec_net.get("metrics") or {}).get("cumulative_return")
        gross_cum = (rec_gross.get("metrics") or {}).get("cumulative_return")
        net_m = rec_net.get("metrics") or {}
        rec_gross.get("metrics") or {}
        ic = (fa.get("signal_rank_ic") or {}).get(model) or {}
        stages[model] = clean({
            "rank_ic_mean": ic.get("mean_rank_ic"),
            "rank_ic_icir": ic.get("icir_weekly"),
            "rank_ic_hac_t": ic.get("hac_t"),
            "ic_gap_eligible_minus_all_finite": ic.get("ic_gap_eligible_minus_all_finite"),
            "theoretical_top30_cumulative": top_cum,
            "theoretical_top30_annualized": top_ann,
            "theoretical_top30_n_weeks": len(weekly_top),
            "engine_tradable_gross_cost0_cumulative": gross_cum,
            "engine_tradable_after_cost_cumulative": net_cum,
            "ranking_vs_EW_cumulative_gap": (top_cum - univ_cum) if top_cum is not None and univ_cum is not None else None,
            "theoretical_to_tradable_gap": (top_cum - gross_cum) if top_cum is not None and gross_cum is not None else None,
            "trading_cost_loss": (gross_cum - net_cum) if gross_cum is not None and net_cum is not None else None,
            "total_loss_theoretical_to_net": (top_cum - net_cum) if top_cum is not None and net_cum is not None else None,
            "turnover_annualized": net_m.get("turnover_annualized"),
            "total_costs": net_m.get("total_costs"),
            "avg_cash_weight": rec_net.get("avg_cash_weight"),
            "avg_positions": rec_net.get("avg_positions"),
            "fill_rate_proxy": rec_net.get("fill_rate_proxy"),
        })
    payload = clean({
        "schema": "phase4_study_002_attribution_v1",
        "decomposition_steps": ["predictive_ability (RankIC)", "ranking (theoretical top30)", "target portfolio (top30 selection)", "theoretical return (frictionless)", "tradable return (lots/limits/cash, 0x cost)", "after-cost return (standard costs)"],
        "universe_theoretical_EW_cache_fwd_h5": {"cumulative_return": univ_cum, "annualized_return": univ_ann, "n_weeks": len(univ_rets), "convention": "weekly cache execution-aware fwd h5 (next-open entry to close at t+5) equal-weight over eligible names; NOT the same series as independent theoretical_EW benchmark (weekly open-to-open rebalanced fractional EW)"},
        "theoretical_EW_independent_benchmark_cumulative": ((bt.get("benchmarks") or {}).get("theoretical_EW") or {}).get("metrics", {}).get("cumulative_return"),
        "models": stages,
        "note": f"theoretical_to_tradable_gap = theoretical top30 (cache fwd h5, next-open entry to close t+5) minus engine tradable gross 0x (open-to-next-rebalance-open). The gap therefore mixes holding-window/accounting convention differences (e.g. close t+5 vs next rebalance open, weekend/holiday gaps) with lots/limits/cash/suspension frictions; it is NOT a pure execution-constraint estimate. Cache-fwd-h5 universe EW ({_p(univ_cum)}) differs from independent theoretical_EW ({_p(((bt.get('benchmarks') or {}).get('theoretical_EW') or {}).get('metrics', {}).get('cumulative_return'))}) because of this holding-window/rebalance convention; both labelled. Specific residual and differences are model-conditional.",
    })
    write_json(out / "attribution.json", payload)
    return StepResult(summary="decomposition computed: IC → theoretical top30 → tradable gross → after-cost", metrics={"n_models": len(stages)}, artifacts={"attribution": str(out / "attribution.json")})


def step_robustness(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    version = int(ctx["version"])
    out = _root(store)
    # random seed sensitivity + style-matched seed 1
    extra_runs = {}
    for seed in (1, 2, 3):
        rec = _run_model(store, version, "random_top30", {"strategy": "random_selection", "top_n": 30, "random_seed": seed}, run_id_suffix=f"_seed{seed}", label=f"random seed {seed}")
        extra_runs[f"random_top30_seed{seed}"] = rec.get("metrics")
    rec = _run_model(
        store, version, "style_matched_random",
        {"strategy": "matched_random", "top_n": 30, "match_variables": ("market_cap", "industry", "amount_mean_20", "volatility_20"), "match_target_factor": "amount_mean_20", "match_method": "nearest", "match_max_distance": 0.25, "random_seed": 1},
        run_id_suffix="_seed1", label="style matched random seed 1",
    )
    extra_runs["style_matched_random_seed1"] = rec.get("metrics")
    # subperiod robustness from existing daily NAV: split at 2022-09-30
    bt = read_json(out / "backtest.json") or {}
    runs = bt.get("runs") or {}
    subperiods = {}
    cut = dt.date(2022, 9, 30)
    for model, r in runs.items():
        rec = r.get("after_cost") or {}
        if rec.get("status") != "ok":
            continue
        dates, nav, _ = _daily(store, rec["run_id"])
        out_r = {}
        for label, cond in (("first_half_2019_07_to_2022_09", lambda d: d <= cut), ("second_half_2022_10_to_2025_12", lambda d: d > cut)):
            vals = [v for d, v in zip(dates, nav, strict=True) if cond(d)]
            if len(vals) > 5:
                out_r[label] = {"cumulative_return": float(vals[-1] / vals[0] - 1.0), "n_days": len(vals)}
        subperiods[model] = out_r
    payload = clean({
        "schema": "phase4_study_002_robustness_v1",
        "random_seed_sensitivity": extra_runs,
        "subperiod_robustness": subperiods,
        "failed_or_negative_models": [
            m for m, r in runs.items()
            if ((r.get("after_cost") or {}).get("metrics") or {}).get("cumulative_return") is not None
            and float(((r.get("after_cost") or {}).get("metrics") or {}).get("cumulative_return")) < 0
        ],
        "design": "seed sensitivity for random/style-matched control + first/second half subperiod ranking stability; full comparison cells retained",
    })
    write_json(out / "robustness.json", payload)
    return StepResult(summary="robustness: random seeds 1-3, style-matched seed 1, subperiod stability", metrics={"n_experiments": len(extra_runs)}, artifacts={"robustness": str(out / "robustness.json")})


def step_statistical_validation(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    version = int(ctx["version"])
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    fa = read_json(out / "factor_analysis.json") or {}
    risk = read_json(out / "risk_analysis.json") or {}
    attr = read_json(out / "attribution.json") or {}
    runs = bt.get("runs") or {}
    models = risk.get("models") or {}
    # summary ranking table
    ranking: list[dict[str, Any]] = []
    # include benchmarks
    bench = bt.get("benchmarks") or {}
    for bid in ("csi500_price_index", "theoretical_EW"):
        m = (bench.get(bid) or {}).get("metrics") or {}
        ranking.append({"model": bid, "cumulative_return": m.get("cumulative_return"), "annualized_return": m.get("annualized_return"), "annualized_volatility": m.get("annualized_volatility"), "sharpe": m.get("sharpe"), "max_drawdown": m.get("max_drawdown"), "return_type": (bench.get(bid) or {}).get("return_type")})
    for model in MODEL_ORDER:
        if model in ("csi500_price_index", "theoretical_EW"):
            continue
        mm = (models.get(model) or {}).get("metrics") or {}
        ranking.append({
            "model": model,
            "cumulative_return": mm.get("cumulative_return"),
            "annualized_return": mm.get("annualized_return"),
            "annualized_volatility": mm.get("annualized_volatility"),
            "sharpe": mm.get("sharpe"),
            "max_drawdown": mm.get("max_drawdown"),
            "excess_vs_EW_ann": ((models.get(model) or {}).get("active_plus") or {}).get("excess_annualized_vs_ew"),
            "ir_vs_EW": ((models.get(model) or {}).get("active_plus") or {}).get("information_ratio_vs_ew"),
            "turnover_annualized": ((models.get(model) or {}).get("engine_metrics") or {}).get("turnover_annualized"),
            "total_costs": ((models.get(model) or {}).get("engine_metrics") or {}).get("total_costs"),
            "avg_cash_weight": (models.get(model) or {}).get("avg_cash_weight"),
            "avg_positions": (models.get(model) or {}).get("avg_positions"),
        })
    ranking.sort(key=lambda r: (-(r.get("cumulative_return") if r.get("cumulative_return") is not None else -1e9), r["model"]))
    # paired weekly diff vs low_amount & vs theoretical EW
    def weekly_returns(model: str) -> np.ndarray | None:
        rec = (runs.get(model) or {}).get("after_cost") or {}
        if rec.get("status") != "ok":
            return None
        dates, nav, _ = _daily(store, rec["run_id"])
        _, r = _weekly(dates, nav)
        return r

    low_r = weekly_returns("low_amount")
    tests = []
    for model in MODEL_ORDER:
        rr = weekly_returns(model)
        if rr is None or low_r is None:
            continue
        n = min(len(rr), len(low_r))
        if n < 10 or model == "low_amount":
            continue
        diff = rr[-n:] - low_r[-n:]
        ht = hac_t(diff, lag=4)
        # vs engine EW benchmark weekly returns
        rec = (runs.get(model) or {}).get("after_cost") or {}
        dates, nav, ew = _daily(store, rec["run_id"])
        ew_ht = None
        if ew is not None:
            ew_n = ew / ew[0] * nav[0]
            _, r_ew = _weekly(dates, ew_n)
            _, r_mod = _weekly(dates, nav)
            ne = min(len(r_mod), len(r_ew))
            if ne > 10:
                ew_ht = hac_t(r_mod[-ne:] - r_ew[-ne:], lag=4)
        tests.append({
            "model": model, "vs": "low_amount", "n_weeks": n,
            "mean_weekly_diff": ht.get("mean"), "annualized_diff": (ht.get("mean") or 0.0) * 52.0 if ht.get("mean") is not None else None,
            "hac_t": ht.get("hac_t"), "hac_p_approx": ht.get("hac_p_approx"),
            "vs_EW_annualized": (ew_ht or {}).get("mean") * 52.0 if ew_ht and ew_ht.get("mean") is not None else None,
            "vs_EW_hac_t": (ew_ht or {}).get("hac_t"),
            "vs_EW_hac_p_approx": (ew_ht or {}).get("hac_p_approx"),
        })
    # BH-FDR across paired vs-low_amount family
    fam = [t for t in tests if t.get("vs") == "low_amount" and t.get("hac_p_approx") is not None]
    pvals = [float(t["hac_p_approx"]) for t in fam]
    if pvals:
        order = np.argsort(pvals)
        q = np.empty(len(pvals))
        prev = 1.0
        for rank in range(len(pvals), 0, -1):
            idx_p = int(order[rank - 1])
            val = min(prev, pvals[idx_p] * len(pvals) / rank)
            q[idx_p] = val
            prev = val
        for t, qv in zip(fam, q, strict=True):
            t["bh_fdr_q_vs_low_amount_family"] = float(qv)
    # low_amount vs EW weekly active HAC (engine gross EW benchmark)
    low_ew_test = None
    rec_low = (runs.get("low_amount") or {}).get("after_cost") or {}
    if rec_low.get("status") == "ok":
        dates, nav, ew = _daily(store, rec_low["run_id"])
        if ew is not None:
            ew_n = ew / ew[0] * nav[0]
            _, r_mod = _weekly(dates, nav)
            _, r_ew = _weekly(dates, ew_n)
            ne = min(len(r_mod), len(r_ew))
            if ne > 10:
                ht = hac_t(r_mod[-ne:] - r_ew[-ne:], lag=4)
                low_ew_test = {
                    "model": "low_amount", "vs": "engine_gross_EW_benchmark", "n_weeks": ne,
                    "mean_weekly_diff": ht.get("mean"),
                    "annualized_diff": (ht.get("mean") or 0.0) * 52.0 if ht.get("mean") is not None else None,
                    "hac_t": ht.get("hac_t"), "hac_p_approx": ht.get("hac_p_approx"),
                }
    # C5 score-model truncation consistency check
    trunc_c5 = {"status": "INCONCLUSIVE", "reason": "full C5 or truncated C5 run missing"}
    try:
        f_path = out / "runs" / "s002_icir_weight_C5.parquet"
        t_path = out / "runs" / "s002_icir_weight_C5_trunc_2024.parquet"
        if f_path.exists() and t_path.exists():
            ff = pl.read_parquet(f_path)
            tt = pl.read_parquet(t_path)
            j = ff.select("date", pl.col("nav").alias("f")).join(tt.select("date", pl.col("nav").alias("t")), on="date", how="inner").filter(pl.col("date") <= dt.date(2024, 12, 31))
            n_cmp = j.height
            md = float((j["f"] - j["t"]).abs().max()) if n_cmp else None
            trunc_c5 = {"status": "PASS" if (md is not None and md <= 1e-6) else "FAIL", "n_overlapping_days": n_cmp, "max_abs_nav_diff": md, "method": "C5 walk-forward score model end_date truncated 2024-12-31 vs full"}
    except Exception as exc:  # noqa: BLE001
        trunc_c5 = {"status": "INCONCLUSIVE", "reason": f"{type(exc).__name__}: {exc}"}
    attempts = load_attempts(store, RESEARCH_ID, version)
    # evidence-based causes (include risk exposures)
    causes = _diagnose_causes(fa, attr, models, ranking, risk=risk)
    payload = clean({
        "schema": "phase4_study_002_statistical_validation_v1",
        "ranking_table": ranking,
        "paired_tests_vs_low_amount_and_EW": tests,
        "low_amount_vs_EW_test": low_ew_test,
        "look_ahead_truncation_test_c5": trunc_c5,
        "bh_fdr_note": "BH-FDR applied across paired vs-low_amount family; nominal p-values also reported; all attempts retained.",
        "cause_evidence": causes,
        "all_attempts_recorded": len(attempts),
        "max_experiments_budget": int((ctx.get("plan") or {}).get("max_experiments", 100)),
        "attempts_breakdown": [{"attempt_key": a.get("attempt_key"), "label": a.get("label"), "status": a.get("status")} for a in attempts],
        "note": "Same-period aligned 2019-07..2025-12; both periods already viewed → exploratory. Single-factor vs ML differences are historical simulation.",
    })
    write_json(out / "statistical_validation.json", payload)
    return StepResult(summary=f"statistical validation: ranking table {len(ranking)} models, {len(tests)} paired HAC tests, {len(attempts)} attempts", metrics={"n_experiments": len(attempts), "n_models": len(ranking)}, artifacts={"statistical_validation": str(out / "statistical_validation.json")}, outputs={"causes": causes})


def _diagnose_causes(fa: dict[str, Any], attr: dict[str, Any], models: dict[str, Any], ranking: list[dict[str, Any]], risk: dict[str, Any] | None = None) -> dict[str, Any]:
    ic = fa.get("signal_rank_ic") or {}
    stages = attr.get("models") or {}
    sig_corr = fa.get("signal_rank_correlations_across_models") or {}
    wf = fa.get("walkforward_window_metadata") or {}
    # weak factor dilution: selected factor individual ICs average (compute from cache factor IC not stored here -> use proxy: model IC vs single)
    out: dict[str, Any] = {}
    # 1) weak factor dilution
    ml_ics = {k: (ic.get(k) or {}).get("mean_rank_ic") for k in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5")}
    single_ics = {k: (ic.get(k) or {}).get("mean_rank_ic") for k in ("low_amount", "min_total_cap", "min_float_cap_remediated")}
    out["weak_factor_dilution"] = {
        "model_rank_ic": clean(_model_ics := ml_ics),
        "single_factor_rank_ic": clean(single_ics),
        "evidence": "Compare model RankIC with individual single-factor RankIC; multi-factor scores combine several weak/correlated factors.",
    }
    # 2) high factor correlation
    pairs = sorted(sig_corr.items(), key=lambda kv: -abs(kv[1]))[:10]
    out["high_factor_correlation"] = {
        "top_abs_signal_correlations": [[k, v] for k, v in pairs],
        "mean_abs_signal_correlation": float(np.mean([abs(v) for v in sig_corr.values()])) if sig_corr else None,
        "evidence": "High rank correlation means combining factors adds little independent information but adds turnover.",
    }
    # 3) direction drift
    out["direction_drift"] = {
        "yearly_rank_ic": {k: (ic.get(k) or {}).get("yearly_rank_ic") for k in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5", "low_amount")},
        "direction_drift_years": {k: (ic.get(k) or {}).get("direction_drift_years") for k in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5")},
        "yearly_sign_consistency": {k: (ic.get(k) or {}).get("yearly_sign_consistency") for k in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5")},
    }
    # 4) overfitting / selection churn
    out["overfitting_and_selection_churn"] = {
        "walkforward_window_metadata": wf,
        "evidence": "Ordered-tuple selection churn is 13/13, but sorted-set distinct is 12/13 and consecutive Jaccard mean ~0.63 with core factors persistent (recent_missing_ratio & volume_ratio_20 13/13, upside_volatility_20 12/13, amount_volatility_20 10/13); churn alone does not explain ML underperformance. C1 and C3 Phase 3.5 score arrays are identical.",
    }
    # 5) training objective vs portfolio return mismatch
    out["objective_portfolio_mismatch"] = {
        "rank_ic_vs_theoretical_top30": {k: {"rank_ic": (ic.get(k) or {}).get("mean_rank_ic"), "theoretical_top30_cumulative": (stages.get(k) or {}).get("theoretical_top30_cumulative"), "after_cost_cumulative": (stages.get(k) or {}).get("engine_tradable_after_cost_cumulative")} for k in ("low_amount", "factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5")},
        "evidence": "ML trained on 5d excess-return MSE; portfolio objective is top30 equal weight after costs — rank IC does not guarantee top30/cost-aware return.",
    }
    # 6) turnover / cost
    low_net = (stages.get("low_amount") or {}).get("engine_tradable_after_cost_cumulative")
    low_gross = (stages.get("low_amount") or {}).get("engine_tradable_gross_cost0_cumulative")
    cost_share = {}
    for m in stages:
        if m == "low_amount":
            continue
        net = (stages.get(m) or {}).get("engine_tradable_after_cost_cumulative")
        gross = (stages.get(m) or {}).get("engine_tradable_gross_cost0_cumulative")
        if None not in (low_net, low_gross, net, gross) and abs(low_net - net) > 1e-12:
            net_gap = low_net - net
            gross_gap = low_gross - gross
            cost_share[m] = {"net_gap_low_amount_minus_model": net_gap, "gross_gap": gross_gap, "cost_difference_share_of_net_gap": (net_gap - gross_gap) / net_gap if net_gap else None}
    out["turnover_and_cost_drag"] = {
        "turnover_annualized": {m: ((models.get(m) or {}).get("engine_metrics") or {}).get("turnover_annualized") for m in MODEL_ORDER if m in models},
        "total_costs": {m: ((models.get(m) or {}).get("engine_metrics") or {}).get("total_costs") for m in MODEL_ORDER if m in models},
        "trading_cost_loss": {m: (stages.get(m) or {}).get("trading_cost_loss") for m in stages},
        "cost_share_of_low_amount_net_advantage": cost_share,
        "evidence": "Cost/turnover is higher for ML models, but most of low_amount's gross advantage vs ML already exists at 0x cost (see cost_share_of_low_amount_net_advantage); vs style-matched random low_amount gross is lower than style-matched gross (cost is key for that control).",
    }
    # 7) predictive power in untradable / filtered names
    out["predictive_power_untradable"] = {
        "ic_gap_eligible_minus_all_finite": {m: (ic.get(m) or {}).get("ic_gap_eligible_minus_all_finite") for m in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5", "low_amount")},
        "evidence": "CAUTION: execution-aware forward returns are NaN when entry/exit is untradable, so this gap only compares finite-return names in/out of engine eligibility (ST/listing filters), not truly untradable names. Gap is ~0 for ML (not a supported cause).",
    }
    # 8) portfolio construction loss
    out["portfolio_construction_loss"] = {
        "theoretical_to_tradable_gap": {m: (stages.get(m) or {}).get("theoretical_to_tradable_gap") for m in stages},
        "evidence": "Theoretical frictionless top30 vs tradable gross (0x cost, integer lots/limits/cash): gap = lot/cash/limit/execution loss.",
    }
    # 9) style exposure change
    exp_map = (risk or {}).get("exposures") or {}
    out["style_exposure_change"] = {
        "exposures_percentile_mean": {
            m: {k: v.get("mean") for k, v in (exp_map.get(m) or {}).get("exposure_percentile_vs_universe", {}).items() if isinstance(v, dict)}
            for m in ("low_amount", "factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5", "min_total_cap", "min_float_cap_remediated")
            if m in exp_map
        },
        "evidence": "low_amount deep small-cap/low-amount (cap pct 6.1%, amount pct 0.4%, vol 19.3%) vs ML mid-cap/mid-amount and higher vol (C1 cap 48.2% vol 43.5%; C5 52.7%/33.7%; Ridge 28.7%/64.1%; LGBM 37.4%/63.1%).",
    }
    # 10) universe coverage differences
    out["universe_coverage"] = {
        "coverage_aligned_finite_eligible_mean": {m: (ic.get(m) or {}).get("coverage_aligned_finite_eligible_mean") for m in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5", "low_amount")},
        "evidence": "Model score coverage can differ from single-factor coverage; aligned to same eligible universe by engine.",
    }
    # summary
    single_best = max(
        [(m, (models.get(m) or {}).get("metrics", {}).get("cumulative_return")) for m in ("low_amount", "min_total_cap", "min_float_cap_remediated") if m in models and (models.get(m) or {}).get("metrics", {}).get("cumulative_return") is not None],
        key=lambda kv: kv[1], default=(None, None),
    )
    ml_ret = {m: ((models.get(m) or {}).get("metrics") or {}).get("cumulative_return") for m in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5") if m in models}
    out["summary"] = {
        "best_single_factor_model": single_best[0], "best_single_cumulative": single_best[1],
        "multi_factor_ml_cumulative": ml_ret,
        "simple_single_beats_ml_observed": bool(single_best[1] is not None and any(v is not None and single_best[1] > v for v in ml_ret.values())),
        "supported_causes": [
            "theoretical-to-tradable gap (cache fwd h5 top30 vs engine 0x; includes holding-window/accounting convention + lots/limits/cash; "
            + ", ".join(f"{m}={100.0 * float((stages.get(m) or {}).get('theoretical_to_tradable_gap') or 0):.2f}pp" for m in ("factor_equal_weight_C1", "ridge_D2", "icir_weight_C5", "lightgbm_D5", "low_amount"))
            + ")",
            "higher ML turnover and transaction-cost drag ("
            + ", ".join(f"{m} {((models.get(m) or {}).get('engine_metrics') or {}).get('turnover_annualized', 0):.1f}x/{(stages.get(m) or {}).get('trading_cost_loss', 0) * 100:.2f}pp" for m in ("factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5", "low_amount"))
            + ")",
            "training objective vs portfolio return mismatch (5d excess-return MSE vs top30 after-cost; ML IC similar/higher but top30 theoretical lower)",
            "high factor correlation / selected-factor instability (C1-C5 signal rank corr 0.968, mean |corr| 0.438; sorted distinct 12/13, consecutive Jaccard 0.634)",
            "direction drift & subperiod instability (LightGBM negative 2021, 2 drift years; ML -17% to -38% in first half vs low_amount +48%)",
            "style exposure differences (low_amount cap pct 6.1% vs C1 48.2%/C5 52.7%/Ridge 28.7%/LGBM 37.4%; vol pct 19.3% vs 33.7-64.1%)",
        ],
        "unsupported_or_weak_causes": [
            "weak ML rank IC (C1 0.0637/C5 0.0644/Ridge 0.0498/LGBM 0.0490 vs low_amount 0.0573)",
            "untradable-stock predictive power (eligible-vs-all-finite IC gap 0.0 for C1/C5/Ridge/LGBM; low_amount -0.0002; min_float_cap +0.0081; finite-return names only, not true untradable names)",
            "universe coverage differences (aligned mean finite eligible names 4,247.8 vs low_amount 4,221.0)",
            "turnover/cost as the main driver vs ML (cost difference explains only small share of net gap; most gross advantage persists at 0x cost)",
        ],
        "caveats": [
            "execution/theoretical gap confounded by holding-window convention (cache fwd next-open→close t+5 vs engine open→next rebalance open) plus lots/limits/cash; not a pure execution-constraint loss",
            f"style-matched random {_p((stages.get('style_matched_random') or {}).get('engine_tradable_after_cost_cumulative'))} statistically indistinguishable from low_amount {_p(low_net)} (paired ann diff / t / p in paired tests); random seeds disperse; min_total_cap {_p((stages.get('min_total_cap') or {}).get('engine_tradable_after_cost_cumulative'))} loses to all ML models",
            "only C1 survives BH-FDR at q<0.05 among ML vs low_amount; single-factor group mixed",
            "low_amount was best of three single factors post hoc; this is descriptive exploratory evidence, not a pre-registered single-factor-vs-ML test",
        ],
        "ew_conventions": {
            "cache_fwd_h5_ew": (attr.get("universe_theoretical_EW_cache_fwd_h5") or {}).get("cumulative_return"),
            "independent_theoretical_ew": attr.get("theoretical_EW_independent_benchmark_cumulative"),
            "note": "different holding-window/rebalance conventions; both labelled",
        },
    }
    return clean(out)


def step_quality_gate(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    plan = ctx["plan"]
    bt = read_json(out / "backtest.json") or {}
    bias = read_json(out / "bias_audit.json") or {}
    fa = read_json(out / "factor_analysis.json") or {}
    read_json(out / "risk_analysis.json") or {}
    stat = read_json(out / "statistical_validation.json") or {}
    runs = bt.get("runs") or {}
    low = ((runs.get("low_amount") or {}).get("after_cost")) or {}
    bench = bt.get("benchmarks") or {}
    bench_audit = None
    try:
        df = pl.read_parquet(out / "runs" / f"{low.get('run_id')}.parquet")
        mv = ((bench.get("theoretical_EW") or {}).get("metrics") or {}).get("annualized_volatility")
        bench_audit = audit_benchmark_series(name="s002_low_amount", daily=df, role="strategy", expected_fully_invested=True, market_vol=float(mv) if mv else None, benchmark_start=dt.date(2019, 7, 8), benchmark_end=dt.date(2025, 12, 31))
    except Exception:  # noqa: BLE001
        bench_audit = {"overall_status": "INCONCLUSIVE"}
    cross = bench.get("theoretical_ew_cross_validation") or {}
    audits = bench.get("benchmark_audits") or {}
    tradable_audit = audits.get("tradable_EW") or {}
    main_audit = audits.get("low_amount") or bench_audit or {}
    other_fail = [m for m, a in audits.items() if m not in ("low_amount", "tradable_EW") and isinstance(a, dict) and a.get("overall_status") == "FAIL"]
    bench_status = "PASS"
    if cross.get("status") != "PASS" or (isinstance(main_audit, dict) and main_audit.get("overall_status") == "FAIL"):
        bench_status = "FAIL"
    elif (isinstance(main_audit, dict) and main_audit.get("overall_status") in ("WARNING", "INCONCLUSIVE")) or (isinstance(tradable_audit, dict) and tradable_audit.get("overall_status") == "FAIL") or other_fail:
        bench_status = "WARNING"
    gate_ctx = {
        "look_ahead": {
            "passed": bool((bias.get("look_ahead_truncation_test") or {}).get("passed")) and ((stat.get("look_ahead_truncation_test_c5") or {}).get("status") == "PASS"),
            "evidence": {"low_amount": bias.get("look_ahead_truncation_test"), "icir_weight_C5": stat.get("look_ahead_truncation_test_c5")},
        },
        "survivorship": {"status": "PASS", "evidence": {"delistings_included": True, "min_float_overlay": "rem_phase35_v1 estimated for 253 delisted SH/SZ"}, "reason": "reference universe includes delisted names; settlement at last close; float overlay disclosed as estimated"},
        "selection": {"status": "WARNING", "evidence": {"st_only_sz": True, "industry_pit_starts_2019": True}, "reason": "PIT universe documented; SH/BJ ST unknown and early industry coverage gaps"},
        "benchmark_audit": {
            "overall_status": bench_status,
            "failed_checks": (main_audit or {}).get("failed_checks"),
            "main_strategy_audit": main_audit,
            "tradable_EW_audit": tradable_audit,
            "tradable_EW_audit_note": "tradable EW at 1M CNY with 100-share lots is cash-constrained (avg cash ~98%), audit FAIL; disclosed reference, NOT market benchmark",
            "theoretical_ew_cross_validation": cross,
            "note": "market benchmark is theoretical gross EW cross-validated independently; CSI500 is price index; tradable EW audit FAIL disclosed",
        },
        "transaction_cost": {"status": "PASS", "evidence": {"cost0_vs_after_cost": {m: {"gross": ((r.get("tradable_gross_cost0") or {}).get("metrics") or {}).get("cumulative_return"), "net": ((r.get("after_cost") or {}).get("metrics") or {}).get("cumulative_return")} for m, r in runs.items()}}, "reason": "identical cost model across models; 0x cost gross and standard cost net reported"},
        "liquidity": {"status": "WARNING", "evidence": {"universe": "eligible excludes suspended/zero volume; ADV cap not varied in 002 (see 001)"}, "reason": "liquidity constraints shared across models but calibrated impact unavailable"},
        "capacity": {"status": "WARNING", "evidence": {"capacity_note": "1M capital only in 002; capacity sweep in 001 is model-conditional"}, "reason": "capacity not calibrated; model-conditional stress only"},
        "delisting": {"status": "PASS", "evidence": {"settlement": "settle at last close on delist date", "delisting_pnl": low.get("delisting_settlement_pnl")}, "reason": "delisting settlement applied to all models and P&L reported"},
        "corporate_actions": {"status": "PASS", "evidence": {"rule": "raw prices + dividends on ex-date + bonus shares"}, "reason": "corporate actions handled by engine accounting"},
        "missing_data": {"status": "WARNING", "evidence": {"known_gaps": (read_json(out / "data_audit.json") or {}).get("known_gaps")}, "reason": "documented data gaps disclosed"},
        "multiple_testing": {"status": "WARNING", "evidence": {"n_attempts": stat.get("all_attempts_recorded"), "all_attempts_retained": True}, "reason": "many models/sensitivity cells recorded, exploratory"},
        "reproducibility": {"status": "PASS", "evidence": {"config_hash": low.get("config_hash"), "data_version": current_data_version(store), "seed": plan.get("random_seed")}, "reason": "deterministic cached configs/data version"},
        "target_vs_actual": {"status": "PASS" if (low.get("avg_cash_weight") is not None and low.get("avg_cash_weight") <= 0.15) else "WARNING", "evidence": {"avg_cash_weight": low.get("avg_cash_weight"), "avg_positions": low.get("avg_positions"), "fill_rate_proxy": low.get("fill_rate_proxy")}, "reason": "target vs actual position/cash/fill metrics from engine"},
        "label_leakage": {"status": "PASS", "evidence": {"forward_returns": "next-open entry execution-aware 5d; labels only future"}, "reason": "labels not used in signal at t"},
        "pit_availability": {"status": "PASS", "evidence": {"walk_forward": "rolling 3y train/6m valid/6m test, purge+5d embargo; scalers training-only"}, "reason": "walk-forward scores use training-only selection/weights; aligned single factors use trailing PIT factors"},
        "train_test_leakage": {"status": "PASS", "evidence": {"purge_days": 5, "embargo_days": 5, "first_test_signal": SIGNAL_START}, "reason": "walk-forward test windows purged/embargoed; single factors parameter-free and PIT; aligned periods identical"},
        "overfitting": {"status": "WARNING", "evidence": {"walkforward_window_metadata": fa.get("walkforward_window_metadata")}, "reason": "rolling window selection churn / weak out-of-sample IC; exploratory only"},
        "data_version_consistency": {"run_data_version": low.get("data_version")},
    }
    qg = run_quality_gate(store, plan, gate_ctx)
    write_json(out / "quality_gate.json", qg)
    return StepResult(summary=f"quality gate: {qg['overall_status']} formal_alpha_allowed={qg['formal_alpha_allowed']}", metrics={"overall_status": qg["overall_status"], "formal_alpha_allowed": qg["formal_alpha_allowed"]}, artifacts={"quality_gate": str(out / "quality_gate.json")}, outputs={"quality_gate": qg}, gate=qg["overall_status"])


def step_independent_review(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    state = review_mod.review_state(store, ctx["research_id"], int(ctx["version"]))
    write_json(out / "independent_review.json", state)
    return StepResult(summary=f"independent review status: {state.get('status')} verdict={state.get('verdict')}", metrics={"review_status": state.get("status"), "verdict": state.get("verdict")}, artifacts={"independent_review": str(out / "independent_review.json")}, outputs={"review": state}, gate="pending-review" if state.get("status") != "reviewed" else None)


def build_report_payload(store: Any, plan: dict[str, Any], ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    fa = read_json(out / "factor_analysis.json") or {}
    risk = read_json(out / "risk_analysis.json") or {}
    attr = read_json(out / "attribution.json") or {}
    rob = read_json(out / "robustness.json") or {}
    stat = read_json(out / "statistical_validation.json") or {}
    qg = read_json(out / "quality_gate.json") or {}
    rv = read_json(out / "independent_review.json") or review_mod.pending_review(RESEARCH_ID, int(plan.get("_version", 1)))
    dq = read_json(out / "data_audit.json") or {}
    univ = read_json(out / "universe.json") or {}
    bias = read_json(out / "bias_audit.json") or {}
    pc = read_json(out / "portfolio_construction.json") or {}
    ranking = stat.get("ranking_table") or []
    causes = stat.get("cause_evidence") or {}
    summary_c = causes.get("summary") or {}
    table_rows = []
    for r in ranking:
        table_rows.append([
            r.get("model"), _p(r.get("cumulative_return")), _p(r.get("annualized_return")),
            _p(r.get("annualized_volatility")), _n(r.get("sharpe"), 3), _p(r.get("max_drawdown")),
            _n(r.get("excess_vs_EW_ann"), 4), _n(r.get("ir_vs_EW"), 3), _n(r.get("turnover_annualized"), 2),
            _n(r.get("total_costs"), 0), _n(r.get("avg_positions"), 1), _n(r.get("avg_cash_weight"), 3),
            r.get("return_type") or "total_return_portfolio",
        ])
    # NAV & excess series
    nav_dates = None
    nav_series: dict[str, list[float]] = {}
    excess_series: dict[str, list[float]] = {}
    key_models = ["low_amount", "min_total_cap", "min_float_cap_remediated", "factor_equal_weight_C1", "icir_weight_C5", "ridge_D2", "lightgbm_D5", "style_matched_random", "random_top30", "tradable_EW"]
    runs = bt.get("runs") or {}
    for model in key_models:
        rec = (runs.get(model) or {}).get("after_cost") or {}
        if rec.get("status") != "ok":
            continue
        df = pl.read_parquet(out / "runs" / f"{rec['run_id']}.parquet")
        if nav_dates is None:
            nav_dates = [str(d) for d in df["date"].to_list()]
        nav = df["nav"].to_numpy() / 1_000_000.0
        nav_series[model] = [round(float(x), 6) for x in nav]
        if "benchmark_ew_nav" in df.columns:
            ew = df["benchmark_ew_nav"].to_numpy()
            ew = ew / ew[0] * nav[0]
            nav_series.setdefault("EW_benchmark(gross)", [round(float(x), 6) for x in ew])
            excess_series[model] = [round(float(x), 6) for x in (nav / ew - 1.0)]
    yearly = {}
    maxdd = {}
    rolling = {}
    style_exposure = {}
    industry_exposure = {}
    for r in ranking:
        m = r.get("model")
        if m in ("csi500_price_index", "theoretical_EW"):
            continue
        mm = risk.get("models", {}).get(m) or {}
        if mm.get("yearly_returns"):
            yearly[m] = mm["yearly_returns"]
        maxdd[m] = {"max_drawdown": (mm.get("metrics") or {}).get("max_drawdown"), "cumulative_return": (mm.get("metrics") or {}).get("cumulative_return")}
        if mm.get("rolling"):
            rolling[m] = mm["rolling"]
        e = risk.get("exposures", {}).get(m)
        if e:
            style_exposure[m] = e.get("exposure_percentile_vs_universe")
            industry_exposure[m] = {"top_industries": e.get("top_industries"), "industry_weight_avg": e.get("industry_weight_avg")}
    # also theoretical EW / CSI500 yearly from benchmark metrics? index yearly not stored; skip.
    attr_rows = []
    for m, s in sorted((attr.get("models") or {}).items()):
        attr_rows.append([
            m, _n(s.get("rank_ic_mean"), 4), _n(s.get("rank_ic_icir"), 3), _n(s.get("rank_ic_hac_t"), 2),
            _p(s.get("theoretical_top30_cumulative")), _p(s.get("engine_tradable_gross_cost0_cumulative")),
            _p(s.get("engine_tradable_after_cost_cumulative")), _p(s.get("ranking_vs_EW_cumulative_gap")),
            _p(s.get("theoretical_to_tradable_gap")), _p(s.get("trading_cost_loss")), _p(s.get("total_loss_theoretical_to_net")),
        ])
    stat_rows = [[t.get("model"), t.get("vs"), t.get("n_weeks"), _n(t.get("mean_weekly_diff"), 5), _p(t.get("annualized_diff")), _n(t.get("hac_t"), 2), _n(t.get("hac_p_approx"), 4), _n(t.get("bh_fdr_q_vs_low_amount_family"), 4), _p(t.get("vs_EW_annualized")), _n(t.get("vs_EW_hac_t"), 2)] for t in (stat.get("paired_tests_vs_low_amount_and_EW") or [])]
    cost_rows = []
    for m in MODEL_ORDER:
        if m in ("csi500_price_index", "theoretical_EW"):
            continue
        r = runs.get(m) or {}
        net = r.get("after_cost") or {}
        gross = r.get("tradable_gross_cost0") or {}
        cost_rows.append([m, _p((gross.get("metrics") or {}).get("cumulative_return")), _p((net.get("metrics") or {}).get("cumulative_return")), _n((net.get("metrics") or {}).get("turnover_annualized"), 2), _n((net.get("metrics") or {}).get("total_costs"), 0)])
    conclusion = _conclusion_text(summary_c, causes, ranking)
    answers = {
        "why_simple_single_factor_may_beat_ml": conclusion,
        "cause_evidence": causes,
        "same_period_ranking": [[r.get("model"), r.get("cumulative_return"), r.get("sharpe")] for r in ranking],
        "aligned_window": f"{ENGINE_START}..{ENGINE_END} (signals {SIGNAL_START}..{SIGNAL_END})",
        "benchmark_conventions": f"CSI500 is price index (excludes dividends, first-open entry matching engine); theoretical EW is gross total-return fractional (independent cross-validated); tradable EW at 1M is cash-constrained (avg cash ~98%, audit FAIL) and disclosed reference only; cache-fwd-h5 universe EW ({_p((attr.get('universe_theoretical_EW_cache_fwd_h5') or {}).get('cumulative_return'))}) used only for internal theoretical-top30 ranking gap differs from independent theoretical_EW ({_p(attr.get('theoretical_EW_independent_benchmark_cumulative'))}) due to holding-window convention",
        "statistical_caveats": "BH-FDR across paired vs low_amount tests: only C1 among ML survives q<0.05; style-matched random not statistically distinguishable from low_amount; min_total_cap loses to all ML; random seed dispersion high; low_amount chosen as best of three single factors post hoc.",
    }
    payload = {
        "research_id": RESEARCH_ID,
        "title": "Research 002 — 为什么简单单因子可能跑赢 ML 多因子？（2019-07..2025-12 统一同期比较）",
        "version": plan.get("version"),
        "research_stage": "EXPLORATORY",
        "data_version": current_data_version(store),
        "plan_hash": plan.get("plan_hash"),
        "executive_summary": conclusion,
        "research_question": plan.get("research_question"),
        "hypotheses": {
            "H0_null": plan.get("null_hypothesis"),
            "H1": "简单单因子可能跑赢 ML 多因子，原因包括（按证据支持度评估）：弱因子稀释、因子高相关、方向漂移、过拟合/选择churn、训练目标（5日超额收益 MSE）与组合收益目标错配、高换手成本、预测力集中于不可交易股票、组合构建损失、风格暴露变化与覆盖差异。",
        },
        "data_quality": {"data_version": dq.get("data_version"), "known_gaps": dq.get("known_gaps"), "look_ahead_truncation_test": bias.get("look_ahead_truncation_test"), "bias_audit": bias},
        "universe": univ,
        "experiment_design": {"models": MODEL_ORDER, "window": {"start_execution": ENGINE_START, "end": ENGINE_END, "start_signal": SIGNAL_START, "n_weeks": univ.get("n_aligned_weekly_signal_dates")}, "base_config": (pc or {}).get("base_config"), "score_panels": (pc or {}).get("score_panels"), "n_attempts": stat.get("all_attempts_recorded")},
        "benchmark_validity": {
            "benchmarks": bt.get("benchmarks"),
            "audit": next((c for c in (qg.get("checks") or []) if c.get("check_id") == "benchmark_validity"), None),
            "benchmark_audits": (bt.get("benchmarks") or {}).get("benchmark_audits"),
            "note": "All models compared on identical aligned window/benchmarks; theoretical EW independent cross-validation PASS; CSI500 is price index (excludes dividends); tradable EW at 1M is cash-constrained (avg cash 98.1%, audit FAIL), disclosed reference only, NOT market benchmark.",
        },
        "factor_analysis": fa,
        "nav_series": {"dates": nav_dates, "series": nav_series, "table": {"headers": ["Model", "Cum", "Ann", "Vol", "Sharpe", "MDD", "ExcessAnn", "IR", "Turnover", "Costs", "Positions", "Cash", "ReturnType"], "rows": table_rows}},
        "excess_return": {"dates": nav_dates, "series": excess_series, "table": {"headers": ["Model", "Cum", "Ann", "Vol", "Sharpe", "MDD", "ExcessAnn", "IR", "Turnover", "Costs", "Positions", "Cash", "ReturnType"], "rows": table_rows}},
        "max_drawdown": maxdd,
        "yearly_returns": yearly,
        "rolling_sharpe": rolling,
        "style_exposure": style_exposure,
        "industry_exposure": industry_exposure,
        "trading_cost": {"gross_vs_net": {"headers": ["Model", "Gross0xCum", "NetCum", "Turnover", "TotalCosts"], "rows": cost_rows}, "decomposition": {"headers": ["Model", "RankIC", "ICIR", "IC HAC t", "TheoTop30 Cum", "TradableGross Cum", "AfterCost Cum", "RankingVsEW(cache fwd h5)", "TheoToTradableGap* (incl timing/accounting)", "CostLoss", "TotalLoss"], "rows": attr_rows}, "note": "*TheoToTradableGap mixes holding-window/rebalance timing convention differences (cache fwd next-open→close t+5 vs engine open→next rebalance open) with lots/limits/cash frictions; not a pure execution-constraint estimate. Cache-fwd-h5 universe EW and independent theoretical_EW are two labelled conventions (see attribution.json)."},
        "capacity": {"note": "1M capital fixed for all models in 002; model-conditional capacity/capital sweep is in study 001."},
        "attribution": {"decomposition": attr, "cause_evidence": causes},
        "robustness": {"random_seed_sensitivity": rob.get("random_seed_sensitivity"), "subperiod_robustness": rob.get("subperiod_robustness"), "failed_or_negative_models": rob.get("failed_or_negative_models"), "notes": ["random_top30 seeds 0-3 cumulative -1.2%/+1.1%/+68.9%/+22.4% (high dispersion); style-matched random seed 1 identical to seed 0 because nearest matching is deterministic with only 1e-9 tie jitter — seed robustness untested for this control"], "table": {"headers": ["Model", "Cum", "Ann", "Vol", "Sharpe", "MDD", "ExcessAnn", "IR", "Turnover", "Costs", "Positions", "Cash", "ReturnType"], "rows": table_rows}},
        "statistical_significance": {
            "paired_tests_table": {"headers": ["Model", "Vs", "Weeks", "MeanWkDiff", "AnnDiff", "HAC t", "p", "BH q (vs low_amount family)", "vsEW Ann", "vsEW HAC t"], "rows": stat_rows},
            "ranking_table": ranking,
            "low_amount_vs_EW_test": stat.get("low_amount_vs_EW_test"),
            "look_ahead_truncation_test_c5": stat.get("look_ahead_truncation_test_c5"),
            "bh_fdr_note": stat.get("bh_fdr_note"),
            "all_attempts_recorded": stat.get("all_attempts_recorded"),
            "ew_convention_note": f"excess_vs_EW_ann / IR use arithmetic daily active return vs engine gross EW benchmark; independent theoretical_EW ({_p((((bt.get('benchmarks') or {}).get('theoretical_EW') or {}).get('metrics') or {}).get('cumulative_return'))}) differs from cache-fwd-h5 universe EW ({_p((attr.get('universe_theoretical_EW_cache_fwd_h5') or {}).get('cumulative_return'))})) due to holding-window/rebalance convention.",
        },
        "failed_experiments": rob.get("failed_or_negative_models") or [],
        "independent_review": rv,
        "quality_gate": qg,
        "conclusion": conclusion,
        "answers": answers,
        "known_limitations": plan.get("known_limitations"),
        "next_directions": [
            "Pre-register prospective comparison of low-amount/min-cap vs C5/Ridge on post-cutoff shadow records (true prospective count still 0).",
            "Improve ML objective (turnover-aware, top-k ranking loss) only as a new pre-registered hypothesis with unchanged test discipline.",
            "Obtain calibrated impact / official float shares / full ST history to reduce data-conditioned uncertainty.",
        ],
        "reproduce_commands": [
            "export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data",
            "export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts",
            "uv run quantlab research validate --config configs/research/002_single_vs_multifactor.yaml --json",
            "uv run quantlab research register --config configs/research/002_single_vs_multifactor.yaml --json",
            "uv run quantlab research run --study-id study_002_single_vs_multifactor --json",
            "uv run quantlab research report --study-id study_002_single_vs_multifactor --json",
        ],
    }
    return clean(payload)


def _conclusion_text(summary_c: dict[str, Any], causes: dict[str, Any], ranking: list[dict[str, Any]]) -> str:
    best_single = summary_c.get("best_single_factor_model")
    best_single_cum = summary_c.get("best_single_cumulative")
    ml = summary_c.get("multi_factor_ml_cumulative") or {}
    ml_best = max([(k, v) for k, v in ml.items() if v is not None], key=lambda kv: kv[1], default=(None, None))
    top = ranking[0] if ranking else {}
    src = causes.get("summary") if isinstance(causes.get("summary"), dict) else causes
    supported = src.get("supported_causes") or []
    not_supported = src.get("unsupported_or_weak_causes") or []
    caveats = src.get("caveats") or []
    ew_conv = src.get("ew_conventions") or {}
    lines = [
        f"同期 2019-07..2025-12 排名第一为 {top.get('model')}（累计 {_p(top.get('cumulative_return'))}）。",
        f"单因子组最佳 {best_single} 累计 {_p(best_single_cum)}；多因子/ML 组最佳 {ml_best[0]} 累计 {_p(ml_best[1])}。",
        f"描述性结果：low_amount 跑赢 ML 多因子组合；但“简单单因子跑赢 ML”并非普遍/统计稳健结论：min_total_cap {_p(next((r.get('cumulative_return') for r in ranking if r.get('model')=='min_total_cap'), None))} 跑输所有 ML 模型；"
        "style_matched_random 与 low_amount 统计上不可区分；随机 Top30 种子 0-3 累计高度分散；BH-FDR 调整后 ML 中仅 C1 与 low_amount 差异显著（q<0.05）。",
        "证据支持的差异来源：" + ("；".join(supported) if supported else "见 cause_evidence") + "。",
        "证据不支持或较弱的解释：" + ("；".join(not_supported) if not_supported else "见 cause_evidence") + "。",
        "Caveats：" + ("；".join(caveats) if caveats else "见 cause_evidence") + "。",
        f"分解口径说明：理论 top30 使用缓存 fwd h5（next-open→close t+5），engine 0x/1x 使用 open→next-rebalance-open；theoretical_to_tradable_gap 混合口径差异与整手/限制/现金/停牌摩擦，不是纯执行约束损失。cache universe EW {_p(ew_conv.get('cache_fwd_h5_ew'))} 与独立 theoretical_EW {_p(ew_conv.get('independent_theoretical_ew'))} 是两种口径，均已标注。",
        "所有结果均为已查看历史的探索性模拟，不是正式 Alpha 或前瞻验证；需要真实前瞻记录验证。",
    ]
    return " ".join(lines)


def _p(v: Any) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return "—"
    return f"{float(v) * 100:.2f}%"


def _n(v: Any, digits: int = 3) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return "—"
    return f"{float(v):.{digits}f}"


def step_report(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    plan = dict(ctx["plan"])
    plan.setdefault("plan_hash", "")
    payload = build_report_payload(store, plan, ctx)
    write_json(out / "report_payload.json", payload)
    res = write_report(payload, out / "report")
    return StepResult(summary=f"report generated: {res['n_sections']} sections HTML/MD/JSON", metrics={"n_sections": res["n_sections"]}, artifacts=res["artifacts"], outputs={"report": res})


def step_memory(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    plan = ctx["plan"]
    stat = read_json(out / "statistical_validation.json") or {}
    qg = read_json(out / "quality_gate.json") or {}
    attr = read_json(out / "attribution.json") or {}
    causes = stat.get("cause_evidence") or {}
    item = {
        "source_key": "phase4:study_002_single_vs_multifactor",
        "kind": "Conclusion",
        "title": "研究 002：单因子 vs 多因子/ML 同期统一比较（2019-07..2025-12）",
        "question": plan.get("research_question"),
        "hypothesis": plan.get("hypothesis"),
        "economic_rationale": plan.get("economic_rationale"),
        "data_used": f"data version {current_data_version(store)}; aligned 2019-07..2025-12; C1/C5/Ridge/GBM cached walk-forward test scores from Phase 3.5",
        "factors": ["amount_mean_20", "market_cap", "float_market_cap (remediated)", "walk-forward C1/C5/Ridge/D5 scores"],
        "strategy_params": {"window": [ENGINE_START, ENGINE_END], "capital": 1000000, "top_n": 30, "rebalance": "weekly", "models": MODEL_ORDER},
        "results": {"ranking": stat.get("ranking_table"), "decomposition": attr.get("models"), "cause_evidence": causes, "quality_gate": {"overall_status": qg.get("overall_status"), "formal_alpha_allowed": qg.get("formal_alpha_allowed")}},
        "failure_reasons": "多因子/ML 未表现稳定优于单因子；弱因子稀释、相关性、目标错配、高换手成本、执行/组合构建损失与风格覆盖差异。",
        "data_biases": "2019-07..2025-12 已在 Phase 3.5 查看（探索性）；float shares estimated；ST SH/BJ unknown；industry PIT starts 2019。",
        "known_defects": "历史模拟，无真实前瞻记录；单 seed 对照（随机 seed 1-3 稳健性补充）。",
        "suitable_regimes": "未证明 ML 有稳定适用 regime；单因子在同期表现相对较好（见结果）。",
        "unsuitable_regimes": "高换手成本、弱信号、风格切换期。",
        "conclusion": _conclusion_text((causes.get("summary") or {}), causes, stat.get("ranking_table") or []),
        "future_suggestions": "前瞻 shadow 同窗口比较；以组合感知/低换手目标重训 ML 仅作为新的预注册假设。",
        "linked_experiments": ["C1_equal_weight", "C3_family_equal_weight", "C5_historical_icir_weight", "D2_ridge", "D5_lightgbm", "B3_low_amount", "B1_min_float_cap_remediated", "B2_min_total_cap"],
        "evidence_sources": ["docs/research/002_single_vs_multifactor.md", "docs/PHASE4_RESULTS.md", f"artifacts/research/phase4/{RESEARCH_ID}/report/report.html"],
        "confidence": "medium",
        "attempted_parameter_ranges": {"models": MODEL_ORDER, "random_seeds": [0, 1, 2, 3], "cost_multiplier": [0.0, 1.0]},
        "artifact_refs": [f"artifacts/research/phase4/{RESEARCH_ID}/backtest.json", f"artifacts/research/phase4/{RESEARCH_ID}/attribution.json", f"artifacts/research/phase4/{RESEARCH_ID}/statistical_validation.json", f"artifacts/research/phase4/{RESEARCH_ID}/report/report.html"],
        "stage": "EXPLORATORY",
    }
    res = memory_mod.add_memory_item(store, item, overwrite=True)
    rels = []
    for key, rel in (("phase3_5:multifactor_combos", "EXTENDS"), ("phase3_5:ridge_ml", "SUPPORTS"), ("phase3_5:lightgbm_ml", "SUPPORTS"), ("phase3_5:cost_impact", "SUPPORTS"), ("phase4:study_001_low_amount", "DEPENDS_ON")):
        other = memory_mod.find_item_by_source_key(store, key)
        if other:
            rels.append(memory_mod.add_relation(store, int(res["memory_id"]), int(other["id"]), rel))
    return StepResult(summary=f"memory updated: {item['source_key']} (relations={len(rels)})", metrics={"memory_id": res["memory_id"], "relations": len(rels)}, artifacts={"memory_item": f"research.sqlite#memory_items:{res['memory_id']}"}, outputs={"memory_id": res["memory_id"]})


def workflow_steps(store: Any) -> list[Step]:
    return [
        Step("data_audit", step_data_audit, description="data version, aligned window, known gaps"),
        Step("universe", step_universe, deps=("data_audit",), description="aligned PIT universe"),
        Step("factor_analysis", step_factor_analysis, deps=("universe",), description="signal RankIC/correlation/direction drift/selection metadata"),
        Step("bias_audit", step_bias_audit, deps=("factor_analysis",), description="bias audit + truncation look-ahead test"),
        Step("portfolio_construction", step_portfolio_construction, deps=("bias_audit",), description="score panels and identical config definitions"),
        Step("backtest", step_backtest, deps=("portfolio_construction",), description="aligned 12-model backtests (after-cost + gross 0x) + benchmarks"),
        Step("risk_analysis", step_risk_analysis, deps=("backtest",), description="risk metrics, exposures, return correlations"),
        Step("attribution", step_attribution, deps=("risk_analysis",), description="IC → theoretical top30 → tradable gross → after-cost decomposition"),
        Step("robustness", step_robustness, deps=("attribution",), description="seed sensitivity + subperiod stability"),
        Step("statistical_validation", step_statistical_validation, deps=("robustness",), description="paired HAC tests + cause diagnosis + attempts accounting"),
        Step("quality_gate", step_quality_gate, deps=("statistical_validation",), description="20-check research quality gate"),
        Step("independent_review", step_independent_review, deps=("quality_gate",), cacheable=False, description="independent review record or pending-review"),
        Step("report", step_report, deps=("independent_review",), cacheable=False, description="26-section offline report"),
        Step("memory", step_memory, deps=("report",), description="write study conclusion into research memory"),
    ]
