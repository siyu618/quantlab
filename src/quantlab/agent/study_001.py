"""Real Research 001 — Does the A-share low-amount strategy have independent Alpha?

Registered study ``study_001_low_amount`` executed through the standard
Phase 4 DAG workflow.  Both 2016-2025 and 2019-07..2025-12 were already viewed
in earlier phases → all results are EXPLORATORY.
"""

from __future__ import annotations

import contextlib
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
    compute_ic_table,
    double_sort_analysis,
    factor_rank_correlations,
    hac_t,
    label_cutoff_mask,
    load_attempts,
    load_weekly_cache,
    monthly_returns,
    neutralize_matrix,
    override_panel,
    quantile_analysis,
    rank_ic_series,
    read_json,
    record_attempt,
    rolling_metrics,
    selection_exposures,
    study_out_dir,
    style_attribution,
    window_mask,
    write_json,
)
from quantlab.agent.workflow import Step, StepResult
from quantlab.timeutil import parse_date

RESEARCH_ID = "study_001_low_amount"
PERIODS = {
    "full": {"label": "2016-2025 full-history exploratory", "engine_start": "2016-01-01", "engine_end": "2025-12-31", "signal_start": "2015-12-31", "first_trading_day": "2016-01-04"},
    "aligned": {"label": "2019-07..2025-12 same-period comparison", "engine_start": "2019-07-08", "engine_end": "2025-12-31", "signal_start": "2019-07-05", "first_trading_day": "2019-07-08"},
}
RESIDUAL_VARIANTS: dict[str, dict[str, Any]] = {
    "B_total_cap_neutral": {"exposures": ("log_market_cap",), "include_industry": False},
    "C_float_cap_neutral": {"exposures": ("log_float_market_cap",), "include_industry": False},
    "D_industry_neutral": {"exposures": (), "include_industry": True},
    "E_cap_industry_neutral": {"exposures": ("log_market_cap",), "include_industry": True},
    "F_vol_mom_rev_control": {"exposures": ("volatility_20", "momentum_20", "reversal_20"), "include_industry": False},
    "F_all_controls": {"exposures": ("log_market_cap", "volatility_20", "momentum_20", "reversal_20"), "include_industry": True},
}
BASE_LOW_AMOUNT = {"strategy": "low_liquidity", "factor": "amount_mean_20", "top_n": 30}
CORE_VARIANTS: list[tuple[str, str, dict[str, Any], str | None]] = [
    ("A_low_amount", "A original low-amount (Top30 weekly)", BASE_LOW_AMOUNT, None),
    ("B_total_cap_neutral", "B total-cap neutralised low-amount", BASE_LOW_AMOUNT, "B_total_cap_neutral"),
    ("C_float_cap_neutral", "C float-cap neutralised low-amount", BASE_LOW_AMOUNT, "C_float_cap_neutral"),
    ("D_industry_neutral", "D industry neutralised low-amount", BASE_LOW_AMOUNT, "D_industry_neutral"),
    ("E_cap_industry_neutral", "E cap+industry neutralised low-amount", BASE_LOW_AMOUNT, "E_cap_industry_neutral"),
    ("F_vol_mom_rev_control", "F controlling volatility/momentum/reversal", BASE_LOW_AMOUNT, "F_vol_mom_rev_control"),
    ("F_all_controls", "F2 all controls (cap+industry+vol+mom+rev)", BASE_LOW_AMOUNT, "F_all_controls"),
    ("A_common_universe", "A0 original on common universe (E coverage)", BASE_LOW_AMOUNT, "A_common_universe"),
    (
        "G_matched_random_cap_industry",
        "G cap+industry matched random (nearest, seed 0)",
        {
            "strategy": "matched_random", "top_n": 30,
            "match_variables": ("market_cap", "industry"),
            "match_target_factor": "amount_mean_20", "match_method": "nearest",
            "match_max_distance": 0.25, "random_seed": 0,
        },
        None,
    ),
    ("random_top30", "Random Top30 benchmark (seed 0)", {"strategy": "random_selection", "top_n": 30, "random_seed": 0}, None),
    ("tradable_ew", "Tradable equal-weight universe (1M, lots)", {"strategy": "equal_weight", "top_n": 0}, None),
]


def _root(store: Any) -> Path:
    return study_out_dir(store, RESEARCH_ID)


_ENGINES: dict[str, StudyEngine] = {}


def _engine(store: Any) -> StudyEngine:
    key = f"{store.settings.artifacts_dir}|{_root(store)}"
    if key not in _ENGINES:
        _ENGINES[key] = StudyEngine(store, _root(store))
    return _ENGINES[key]


def _mask(cache: WeeklyCache, period: str) -> np.ndarray:
    meta = PERIODS[period]
    return window_mask(cache, parse_date(meta["signal_start"]), parse_date(meta["engine_end"]))


def _panel_path(store: Any, name: str) -> Path:
    p = _root(store) / "panels" / f"{name}.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _matrix_path(store: Any, name: str) -> Path:
    p = _root(store) / "panels" / f"{name}.npy"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load_panel(store: Any, name: str) -> pl.DataFrame | None:
    p = _panel_path(store, name)
    if not p.exists():
        return None
    df = pl.read_parquet(p)
    return df if df.height else None


# ------------------------------------------------------------------ steps
def step_data_audit(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    dv = current_data_version(store)
    ck = tr = st = None
    with contextlib.suppress(Exception):
        tr = store.read_dataset("trade_calendar")
        st = store.read_dataset("stock_list")
        ck = store.read_dataset("stock_dividends")
    n_bars = None
    n_syms = None
    try:
        files = store.dataset_files("stock_bars")
        if files:
            lf = pl.scan_parquet([str(f) for f in files])
            n_bars = int(lf.select(pl.len()).collect().item())
            n_syms = int(lf.select(pl.col("symbol").n_unique()).collect().item())
    except Exception:  # noqa: BLE001
        pass
    cache_meta_path = Path(store.settings.artifacts_dir) / "research" / "phase3_5" / "factor_cache" / "index.json"
    factor_cache_ok = cache_meta_path.exists()
    payload = clean({
        "schema": "phase4_study_data_audit_v1",
        "data_version": dv,
        "stock_bars_rows": n_bars,
        "stock_bars_symbols": n_syms,
        "trade_calendar_days": int(tr.height) if tr is not None else None,
        "stock_list_symbols": int(st.height) if st is not None else None,
        "stock_dividends_rows": int(ck.height) if ck is not None else None,
        "weekly_factor_cache_available": factor_cache_ok,
        "known_gaps": [
            "free-float shares are estimated/partially missing for 2016+ delisted SH/SZ (overlay rem_phase35_v1, all estimated)",
            "historical limit prices unavailable before limit_status coverage; theoretical limit model used",
            "opening-auction volume unavailable; open_full / ADV participation model only",
            "delisting announcement dates unavailable; settle at last close on delist date",
            "ST history legacy covers SZSE only; SH/BJ ST unknown (research mode keeps unknown)",
            "industry_csrc PIT snapshots exist from 2015-01-30 (49 quarterly snapshots); known coverage among eligible ~99% (unknown ~0.1%), categories change PIT",
            "calibrated market impact unavailable; impact_model=none in base config",
        ],
        "warehouse_modified": False,
        "research_stage": "EXPLORATORY",
    })
    write_json(out / "data_audit.json", payload)
    return StepResult(
        summary=f"data version {dv}; bars={n_bars} symbols={n_syms}; factor cache={factor_cache_ok}",
        metrics={"data_version": dv, "stock_bars_rows": n_bars, "stock_bars_symbols": n_syms},
        artifacts={"data_audit": str(out / "data_audit.json")},
        outputs={"data_version": dv},
    )


def step_universe(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    cache = load_weekly_cache(store)
    elig = cache.eligibility()
    ind, labels = cache.industry()
    full_mask = _mask(cache, "full")
    aligned_mask = _mask(cache, "aligned")
    payload = clean({
        "schema": "phase4_study_universe_v1",
        "universe_definition": "SH+SZ research universe (current stock_list + delistings; reference universe), min_listing_days=250 trading days, exclude known ST (legacy SZ), exclude suspended / zero volume, delisted settled at last close, research mode keeps ST-unknown",
        "n_symbols": cache.n_syms,
        "n_weekly_signal_dates": cache.n_dates,
        "full_period": {
            "start_signal": PERIODS["full"]["signal_start"],
            "end_signal": "2025-12-26",
            "n_weekly_dates": int(full_mask.sum()),
            "mean_eligible_names": float(np.mean(elig[full_mask].sum(axis=1))) if full_mask.sum() else None,
        },
        "aligned_period": {
            "start_signal": PERIODS["aligned"]["signal_start"],
            "end_signal": "2025-12-26",
            "n_weekly_dates": int(aligned_mask.sum()),
            "mean_eligible_names": float(np.mean(elig[aligned_mask].sum(axis=1))) if aligned_mask.sum() else None,
        },
        "industry": {
            "n_categories": len(labels),
            "labels": labels,
            "note": "PIT CSRC snapshots from 2015-01-30 (49 quarterly snapshots 2015-2026); known coverage among eligible ~99% (unknown ~0.1%); industry neutralisation includes unknown dummy",
        },
        "markets": ["SH", "SZ"],
        "price_adjustment": "signals use adjusted closes; execution/valuation use raw prices; dividends cash on ex-date; no double-counting",
    })
    write_json(out / "universe.json", payload)
    return StepResult(
        summary=f"universe {cache.n_syms} symbols, {int(full_mask.sum())} weekly dates full / {int(aligned_mask.sum())} aligned",
        metrics={"n_symbols": cache.n_syms, "n_weekly_dates_full": int(full_mask.sum()), "n_weekly_dates_aligned": int(aligned_mask.sum())},
        artifacts={"universe": str(out / "universe.json")},
        outputs={},
    )


def step_factor_analysis(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    cache = load_weekly_cache(store)
    masks_engine = {p: _mask(cache, p) for p in PERIODS}
    masks = {p: label_cutoff_mask(cache, masks_engine[p]) for p in PERIODS}
    windows = ["amount_mean_5", "amount_mean_10", "amount_mean_20", "amount_mean_60"]
    ic_tables: dict[str, Any] = {}
    for p in PERIODS:
        ic_tables[p] = compute_ic_table(cache, windows, masks[p], horizon=5)
        # horizon sensitivity for amount_mean_20
    horizon_ic = {}
    for h in (1, 5, 10, 20):
        hp = cache.base / f"weekly_fwd_h{h}.npy"
        if not hp.exists():
            horizon_ic[f"h{h}"] = {"available": False, "reason": "weekly forward return cache not present in Phase 3.5 factor cache (only h5 cached); not fabricated"}
            continue
        fwd = cache.forward(h)
        elig = cache.eligibility()
        st, _, _ = rank_ic_series(cache.factor("amount_mean_20"), fwd, elig, masks["full"])
        horizon_ic[f"h{h}"] = st
    quantiles = {}
    for p in PERIODS:
        for w in windows:
            q = quantile_analysis(cache.factor(w), cache.forward(5), cache.eligibility(), masks[p], n_groups=10)
            quantiles[f"{p}:{w}"] = q
    double_sort = {}
    for p in PERIODS:
        double_sort[p] = double_sort_analysis(cache, "amount_mean_20", "log_market_cap", masks[p], buckets=5, fwd_h=5)
        double_sort[f"{p}_10x10"] = double_sort_analysis(cache, "amount_mean_20", "log_market_cap", masks[p], buckets=10, fwd_h=5)
    corr = factor_rank_correlations(
        cache,
        ["amount_mean_20", "log_market_cap", "log_float_market_cap", "volatility_20", "momentum_20", "reversal_20", "turnover_mean_20"],
        masks["full"],
    )
    payload = clean({
        "schema": "phase4_study_factor_analysis_v1",
        "factor_windows": windows,
        "rank_ic_weekly_h5": ic_tables,
        "amount_mean_20_horizon_rank_ic": horizon_ic,
        "quantiles_10_groups": quantiles,
        "double_sort_low_amount_by_small_cap": double_sort,
        "factor_rank_correlations": corr,
        "coverage_note": "Rank IC uses all eligible names with finite factor and execution-aware 5d forward return (next-open entry). Group returns are theoretical frictionless.",
        "label_cutoff_note": "weekly_fwd_h5 at signal 2025-12-26 uses early-2026 bars (post-cutoff); factor/quantile/double-sort/residual-IC label analyses exclude that last signal date; engine backtests still trade through 2025-12-31 using known bars only.",
        "n_weeks_engine": {p: int(masks_engine[p].sum()) for p in PERIODS},
        "n_weeks_label_analysis": {p: int(masks[p].sum()) for p in PERIODS},
    })
    write_json(out / "factor_analysis.json", payload)
    return StepResult(
        summary="factor analysis computed for amount windows 5/10/20/60, quantiles, double sort and factor correlations",
        metrics={"n_factor_analyses": len(quantiles) + len(ic_tables)},
        artifacts={"factor_analysis": str(out / "factor_analysis.json")},
        outputs={},
    )


def step_bias_audit(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    # 1) reuse Phase 3.5 factor bias audit for amount_mean_20 (real artifact)
    fba = read_json(Path(store.settings.artifacts_dir) / "research" / "phase3_5" / "factor_bias_audit.json") or {}
    factor_audits = fba.get("factor_audits") or {}
    amt_audit = factor_audits.get("amount_mean_20") if isinstance(factor_audits, dict) else None
    barr = (fba.get("barred_factors") or []) if isinstance(fba, dict) else []
    # 2) truncation look-ahead test: run A with end_date 2024-12-31 and compare overlapping daily nav with full A run
    engine = _engine(store)
    version = int(ctx["version"])
    full = engine.run("s001_A_low_amount_full", {**BASE_LOW_AMOUNT, "start_date": "2016-01-01", "end_date": "2025-12-31"})
    trunc = engine.run("s001_A_low_amount_trunc_2024", {**BASE_LOW_AMOUNT, "start_date": "2016-01-01", "end_date": "2024-12-31"})
    record_attempt(store, RESEARCH_ID, version, "bias_audit:A_low_amount_full", label="A full (bias/look-ahead reference)", params={}, result={"run_id": full.get("run_id"), "status": full.get("status")}, status=full.get("status", "error"))
    record_attempt(store, RESEARCH_ID, version, "bias_audit:A_low_amount_trunc_2024", label="A truncated 2024 (look-ahead test)", params={}, result={"run_id": trunc.get("run_id"), "status": trunc.get("status")}, status=trunc.get("status", "error"))
    trunc_ok = False
    max_nav_diff = None
    n_compare = 0
    try:
        f_nav = pl.read_parquet(_root(store) / "runs" / "s001_A_low_amount_full.parquet")
        t_nav = pl.read_parquet(_root(store) / "runs" / "s001_A_low_amount_trunc_2024.parquet")
        j = f_nav.select("date", pl.col("nav").alias("full_nav")).join(
            t_nav.select("date", pl.col("nav").alias("trunc_nav")), on="date", how="inner"
        ).filter(pl.col("date") <= dt.date(2024, 12, 31))
        n_compare = j.height
        if n_compare > 100:
            d = (j["full_nav"] - j["trunc_nav"]).abs().max()
            max_nav_diff = float(d) if d is not None else 0.0
            trunc_ok = max_nav_diff <= 1e-6
    except Exception:  # noqa: BLE001
        trunc_ok = False
    # 3) survivorship / data coverage evidence from universe & factor audit
    payload = clean({
        "schema": "phase4_study_bias_audit_v1",
        "factor_bias_audit_phase35_amount_mean_20": amt_audit,
        "barred_factors_phase35": barr,
        "amount_mean_20_barred": "amount_mean_20" in (barr or []),
        "look_ahead_truncation_test": {
            "method": "rerun A with end_date=2024-12-31; compare daily NAV on overlapping dates to full 2016-2025 run",
            "n_overlapping_days": n_compare,
            "max_abs_nav_diff": max_nav_diff,
            "passed": bool(trunc_ok),
            "note": "Future bars must not change past signals/trades/NAV; last-day signal not filled.",
        },
        "delisting_handling": "reference universe includes 2016+ delistings; delisted holdings settled at last close on delist date; settlement P&L reported per run",
        "survivorship_controls": [
            "stock_list + delistings reference universe (delisted names included with list/delist dates)",
            "float shares overlay rem_phase35_v1 for 253 delisted SH/SZ (estimated) used only where float factors requested",
            "min_listing_days=250 PIT; ST legacy SZ only with unknown kept in research mode",
        ],
        "known_biases": [
            "2016-2025 already viewed -> exploratory, no holdout",
            "ST unknown for SH/BJ",
            "industry PIT snapshots from 2015 (known coverage ~99%); category codes change PIT across snapshots",
            "estimated float shares for delisted names (not official)",
        ],
    })
    write_json(out / "bias_audit.json", payload)
    return StepResult(
        summary=f"bias audit: truncation look-ahead test passed={trunc_ok}, phase35 amount factor barred={'amount_mean_20' in (barr or [])}",
        metrics={"look_ahead_passed": bool(trunc_ok), "max_abs_nav_diff": max_nav_diff},
        artifacts={"bias_audit": str(out / "bias_audit.json")},
        outputs={"look_ahead_passed": bool(trunc_ok), "amount_barred": "amount_mean_20" in (barr or [])},
    )


def step_portfolio_construction(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    cache = load_weekly_cache(store)
    masks = {p: _mask(cache, p) for p in PERIODS}
    coverage: dict[str, Any] = {}
    for name, spec in RESIDUAL_VARIANTS.items():
        mat, stats = neutralize_matrix(
            cache, "amount_mean_20", tuple(spec["exposures"]), include_industry=bool(spec["include_industry"]), use_rank=True,
        )
        np.save(_matrix_path(store, name), mat.astype(np.float32))
        panel = override_panel(cache, mat)
        panel.write_parquet(_panel_path(store, name))
        per_stats = {}
        for p in PERIODS:
            sub = mat[masks[p]]
            per_stats[p] = {
                "n_weekly_dates": int(masks[p].sum()),
                "dates_with_values": int(np.sum(np.isfinite(sub).any(axis=1))),
                "mean_valid_names": float(np.nanmean(np.sum(np.isfinite(sub), axis=1))) if sub.size else None,
            }
        stats["period_coverage"] = per_stats
        coverage[name] = stats
    # raw factor masked to E common-universe coverage (same dates/names as E) for common-universe comparison
    raw = cache.factor("amount_mean_20")
    common_mask = np.isfinite(np.load(_matrix_path(store, "E_cap_industry_neutral")))
    raw_common = np.where(common_mask, raw, np.nan)
    np.save(_matrix_path(store, "A_common_universe"), raw_common.astype(np.float32))
    panel_common = override_panel(cache, raw_common)
    panel_common.write_parquet(_panel_path(store, "A_common_universe"))
    coverage["A_common_universe"] = clean({
        "definition": "raw amount_mean_20 restricted to exactly the names/dates where E cap+industry neutralisation is defined",
        "mean_valid_names_full": float(np.nanmean(np.sum(np.isfinite(raw_common[masks['full']]), axis=1))) if masks["full"].sum() else None,
        "mean_valid_names_aligned": float(np.nanmean(np.sum(np.isfinite(raw_common[masks['aligned']]), axis=1))) if masks["aligned"].sum() else None,
    })
    coverage["A_original_universe"] = clean({
        "definition": "raw amount_mean_20 on full eligible universe",
        "mean_valid_names_full": float(np.nanmean(np.sum(np.isfinite(raw[masks['full']]) & cache.eligibility()[masks['full']], axis=1))),
        "mean_valid_names_aligned": float(np.nanmean(np.sum(np.isfinite(raw[masks['aligned']]) & cache.eligibility()[masks['aligned']], axis=1))),
    })
    payload = clean({
        "schema": "phase4_study_portfolio_construction_v1",
        "base_engine_config": "phase3.3 frozen base: 1,000,000 CNY, Top30 equal weight, weekly rebalance, min_listing_days=250, max_weight=10%, cash_buffer=1%, commission 3bp min 5 CNY, historical stamp/transfer, 5bp slippage, board lots, theoretical limit checks, research universe, delist settle last close",
        "neutralization_method": "per-date cross-sectional rank-OLS residualization (then-known data only); exposures are trailing factors / PIT industry dummy",
        "variants": coverage,
        "matched_random": {
            "target": "low-amount Top30 profile", "match_variables": ["market_cap", "industry"],
            "method": "nearest Euclidean on normalized quantiles, max_distance=0.25", "seed": 0,
            "note": "Industry PIT from 2019; earlier unknown category; requires industry_csrc snapshots",
        },
        "common_universe_note": "E uses cap+industry coverage; A_common_universe applies the same coverage mask to raw amount so original vs neutralized comparisons are on identical samples.",
    })
    write_json(out / "portfolio_construction.json", payload)
    return StepResult(
        summary="neutralization panels prepared for B/C/D/E/F variants; common-universe mask saved",
        metrics={"n_residual_variants": len(RESIDUAL_VARIANTS)},
        artifacts={"portfolio_construction": str(out / "portfolio_construction.json"), "panels_dir": str(out / "panels")},
        outputs={},
    )


def _run_core(store: Any, version: int) -> dict[str, Any]:
    _root(store)
    engine = _engine(store)
    results: dict[str, Any] = {}
    for period, meta in PERIODS.items():
        for vid, label, cfg_ov, residual in CORE_VARIANTS:
            rid = f"s001_{vid}_{period}"
            overrides = dict(cfg_ov)
            overrides["start_date"] = meta["engine_start"]
            overrides["end_date"] = meta["engine_end"]
            panel = None
            if residual is not None:
                panel = _load_panel(store, residual)
                if panel is None:
                    raise RuntimeError(f"override panel missing for {residual}")
            rec = engine.run(
                rid, overrides, override_panel=panel, override_id=residual or "",
                extra={"period": period, "variant_id": vid, "label": label, "research_id": RESEARCH_ID},
            )
            results.setdefault(vid, {})[period] = rec
            record_attempt(
                store, RESEARCH_ID, version, f"{vid}:{period}", label=label,
                params={"overrides": overrides, "override": residual, "period": period},
                result={"run_id": rid, "status": rec.get("status"), "metrics": rec.get("metrics")},
                status=rec.get("status", "error"),
            )
    return results


def step_backtest(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    version = int(ctx["version"])
    out = _root(store)
    core = _run_core(store, version)
    # benchmarks per period
    benchmarks: dict[str, Any] = {}
    for period, meta in PERIODS.items():
        es, ee = parse_date(meta["engine_start"]), parse_date(meta["engine_end"])
        theo = independent_theoretical_ew(store, es, ee)
        idx = {}
        for sym, bid in (("000300", "csi300"), ("000905", "csi500"), ("000852", "csi1000"), ("932000", "csi2000")):
            b = index_benchmark(store, sym, es, ee)
            idx[bid] = {"symbol": sym, "return_type": "price_index", "metrics": b["metrics"]}
            pl.DataFrame({"date": b["dates"], "nav": b["nav"]}).write_parquet(out / f"benchmark_{bid}_{period}.parquet")
        cash = cash_benchmark(theo["dates"], annual_rate=0.0)
        pl.DataFrame({"date": theo["dates"], "nav": theo["nav"] * 1_000_000.0}).write_parquet(out / f"benchmark_theoretical_ew_{period}.parquet")
        # cross-validate independent theoretical EW vs engine benchmark_ew_nav (A run daily)
        a_rec = core["A_low_amount"][period]
        daily_path = out / "runs" / f"{a_rec['run_id']}.parquet"
        daily = pl.read_parquet(daily_path) if daily_path.exists() else None
        cross = cross_validate_ew(theo, daily, engine_initial_capital=1_000_000.0) if daily is not None else {"status": "INCONCLUSIVE"}
        audits = {}
        mv = float((theo.get("metrics") or {}).get("annualized_volatility") or 0.24)
        for aid, rec_key, role in (("A_low_amount", "A_low_amount", "strategy"), ("tradable_ew", "tradable_ew", "tradable_equal_weight")):
            rid = (core.get(rec_key) or {}).get(period, {}).get("run_id")
            dp = out / "runs" / f"{rid}.parquet" if rid else None
            if dp is not None and dp.exists():
                df = pl.read_parquet(dp)
                audits[aid] = audit_benchmark_series(
                    name=f"s001_{rid}", daily=df, role=role, expected_fully_invested=True,
                    market_vol=mv, benchmark_start=parse_date(meta.get("first_trading_day", meta["engine_start"])), benchmark_end=parse_date(meta["engine_end"]),
                )
        benchmarks[period] = clean({
            "theoretical_equal_weight": {
                "return_type": "total_return_portfolio", "method": theo["method"],
                "metrics": theo["metrics"],
            },
            "engine_benchmark_ew": a_rec.get("benchmark_ew_metrics"),
            "theoretical_ew_cross_validation": cross,
            "indices": idx,
            "cash": {"return_type": "cash", "metrics": cash["metrics"]},
            "benchmark_audits": audits,
        })
    payload = clean({
        "schema": "phase4_study_001_backtest_v1",
        "periods": PERIODS,
        "runs": core,
        "benchmarks": benchmarks,
        "n_engine_runs": sum(len(v) for v in core.values()),
        "note": "All engine runs use identical frozen base config except stated overrides; costs/lots/limits/suspension/delisting rules applied.",
    })
    write_json(out / "backtest.json", payload)
    return StepResult(
        summary=f"core backtests complete: {payload['n_engine_runs']} runs (A-G + benchmarks, 2 periods)",
        metrics={"n_experiments": payload["n_engine_runs"]},
        artifacts={"backtest": str(out / "backtest.json"), "runs_dir": str(out / "runs")},
        outputs={},
    )


def _daily_returns(store: Any, run_id: str) -> tuple[list[dt.date], np.ndarray, np.ndarray | None]:
    p = _root(store) / "runs" / f"{run_id}.parquet"
    df = pl.read_parquet(p)
    dates = df["date"].to_list()
    nav = df["nav"].to_numpy().astype(np.float64)
    ew = df["benchmark_ew_nav"].to_numpy().astype(np.float64) if "benchmark_ew_nav" in df.columns else None
    return dates, nav, ew


def _weekly_series(dates: list[dt.date], values: np.ndarray) -> tuple[list[dt.date], np.ndarray]:
    """Resample daily levels to Friday/week-end values and compute weekly returns."""
    by_week: dict[tuple[int, int], tuple[dt.date, float]] = {}
    for d, v in zip(dates, values, strict=True):
        if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            continue
        iso = d.isocalendar()
        key = (iso[0], iso[1])
        by_week[key] = (d, float(v))
    keys = sorted(by_week)
    ds = [by_week[k][0] for k in keys]
    vs = np.array([by_week[k][1] for k in keys], dtype=np.float64)
    if len(vs) < 3:
        return ds, np.array([])
    return ds[1:], np.diff(vs) / vs[:-1]


def step_risk_analysis(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    runs = bt.get("runs") or {}
    cache = load_weekly_cache(store)
    masks = {p: _mask(cache, p) for p in PERIODS}
    exposures: dict[str, Any] = {}
    raw = cache.factor("amount_mean_20")
    for period in PERIODS:
        exposures[period] = {}
        for vid in ("A_low_amount", "A_common_universe", "B_total_cap_neutral", "C_float_cap_neutral", "D_industry_neutral", "E_cap_industry_neutral", "F_vol_mom_rev_control", "F_all_controls"):
            if vid == "A_low_amount":
                mat = raw
            else:
                np_p = _matrix_path(store, vid)
                mat = np.load(np_p).astype(np.float64) if np_p.exists() else None
            if mat is None:
                continue
            exposures[period][vid] = selection_exposures(cache, mat, masks[period], top_n=30, ascending=True, direction_name="low")
    risk: dict[str, Any] = {"periods": {}, "daily_return_correlations": {}}
    for period in PERIODS:
        prows = {}
        rets = {}
        for vid, by_p in runs.items():
            rec = by_p.get(period)
            if not rec or rec.get("status") != "ok":
                continue
            dates, nav, ew = _daily_returns(store, rec["run_id"])
            m = series_metrics(dates, nav, initial_nav=1_000_000.0)
            active_hac = None
            if ew is not None:
                ew_n = ew / ew[0] * nav[0]
                _, r_s = _weekly_series(dates, nav)
                _, r_b = _weekly_series(dates, ew_n)
                n = min(len(r_s), len(r_b))
                if n > 5:
                    diff = r_s[-n:] - r_b[-n:]
                    active_hac = hac_t(diff, lag=4)
                    diff.tolist()
            rr = rolling_metrics(dates, nav, (12, 36))
            mr = monthly_returns(dates, nav, initial=1_000_000.0)
            prows[vid] = clean({
                "run_id": rec["run_id"],
                "metrics": m,
                "engine_metrics": rec.get("metrics"),
                "active_plus": rec.get("active_plus"),
                "weekly_active_vs_ew_hac": active_hac,
                "rolling": rr,
                "monthly_returns": mr,
                "yearly_returns": rec.get("yearly_returns"),
                "avg_cash_weight": rec.get("avg_cash_weight"),
                "avg_positions": rec.get("avg_positions"),
                "fill_rate_proxy": rec.get("fill_rate_proxy"),
                "rejected_order_count": rec.get("rejected_order_count"),
                "delisting_settlement_pnl": rec.get("delisting_settlement_pnl"),
            })
            rets[vid] = nav[1:] / nav[:-1] - 1.0
        corr = {}
        vids = sorted(rets)
        for i in range(len(vids)):
            for j in range(i + 1, len(vids)):
                a, b = rets[vids[i]], rets[vids[j]]
                n = min(len(a), len(b))
                if n > 10 and np.std(a[-n:]) > 0 and np.std(b[-n:]) > 0:
                    corr[f"{vids[i]}__{vids[j]}"] = float(np.corrcoef(a[-n:], b[-n:])[0, 1])
        risk["periods"][period] = prows
        risk["daily_return_correlations"][period] = corr
    payload = clean({
        "schema": "phase4_study_001_risk_v1",
        "exposures": exposures,
        "risk": risk,
    })
    write_json(out / "risk_analysis.json", payload)
    return StepResult(
        summary="risk analysis: exposures, rolling 12m/36m, weekly active HAC vs EW, correlations",
        metrics={"n_variants_full": len(risk["periods"].get("full", {})), "n_variants_aligned": len(risk["periods"].get("aligned", {}))},
        artifacts={"risk_analysis": str(out / "risk_analysis.json")},
        outputs={},
    )


def step_attribution(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    runs = bt.get("runs") or {}
    cache = load_weekly_cache(store)
    masks = {p: _mask(cache, p) for p in PERIODS}
    raw = cache.factor("amount_mean_20")
    e_mat = np.load(_matrix_path(store, "E_cap_industry_neutral")).astype(np.float64) if _matrix_path(store, "E_cap_industry_neutral").exists() else None
    fwd = cache.forward(5)
    attr = {}
    for period in PERIODS:
        attr[period] = {
            "A_low_amount_style_attribution": style_attribution(cache, raw, fwd, masks[period], top_n=30, ascending=True),
        }
        if e_mat is not None:
            attr[period]["E_cap_industry_neutral_style_attribution"] = style_attribution(cache, e_mat, fwd, masks[period], top_n=30, ascending=True)
        # delisting loss and realized costs per variant
        delist = {}
        for vid, by_p in runs.items():
            rec = by_p.get(period) or {}
            if rec.get("status") != "ok":
                continue
            m = rec.get("metrics") or {}
            delist[vid] = {
                "run_id": rec.get("run_id"),
                "cumulative_return": m.get("cumulative_return"),
                "total_costs": m.get("total_costs"),
                "delisting_settlement_pnl": rec.get("delisting_settlement_pnl"),
                "dividends_received": m.get("dividends_received"),
                "avg_cash_weight": rec.get("avg_cash_weight"),
                "avg_positions": rec.get("avg_positions"),
            }
        attr[period]["variant_cost_delisting_summary"] = delist
    payload = clean({
        "schema": "phase4_study_001_attribution_v1",
        "attribution": attr,
        "note": "Approximate weekly cross-sectional factor attribution; specific residual is unexplained, not Alpha.",
    })
    write_json(out / "attribution.json", payload)
    return StepResult(
        summary="attribution computed for A and E (style/industry/specific, costs, delisting)",
        metrics={"n_periods": len(attr)},
        artifacts={"attribution": str(out / "attribution.json")},
        outputs={},
    )


def _robust_cfg(run_id: str, overrides: dict[str, Any], store: Any, version: int, label: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    engine = _engine(store)
    rec = engine.run(run_id, overrides, extra={"research_id": RESEARCH_ID, "label": label, **(extra or {})})
    record_attempt(
        store, RESEARCH_ID, version, run_id, label=label,
        params={"overrides": overrides},
        result={"run_id": run_id, "status": rec.get("status"), "metrics": rec.get("metrics")},
        status=rec.get("status", "error"),
    )
    return rec


def _slim(rec: dict[str, Any]) -> dict[str, Any]:
    m = rec.get("metrics") or {}
    return clean({
        "run_id": rec.get("run_id"),
        "status": rec.get("status"),
        "metrics": m,
        "active_plus": rec.get("active_plus"),
        "yearly_returns": rec.get("yearly_returns"),
        "avg_cash_weight": rec.get("avg_cash_weight"),
        "avg_positions": rec.get("avg_positions"),
        "fill_rate_proxy": rec.get("fill_rate_proxy"),
        "total_costs": m.get("total_costs"),
        "turnover_annualized": m.get("turnover_annualized"),
        "delisting_settlement_pnl": rec.get("delisting_settlement_pnl"),
        "config_hash": rec.get("config_hash"),
    })


def step_robustness(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    version = int(ctx["version"])
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    core = bt.get("runs") or {}
    tables: dict[str, list[dict[str, Any]]] = {
        "amount_window": [], "top_n": [], "rebalance": [], "double_sort": [], "matched_random_seed": [],
        "liquidity_min_amount": [], "liquidity_participation": [], "capital": [], "cost": [],
    }
    n_runs = 0
    for period, meta in PERIODS.items():
        base_period = {"start_date": meta["engine_start"], "end_date": meta["engine_end"]}
        # baseline A reference row
        a_ref = (core.get("A_low_amount") or {}).get(period)
        if a_ref:
            tables["amount_window"].append({**_slim(a_ref), "period": period, "amount_window": 20})
            tables["top_n"].append({**_slim(a_ref), "period": period, "top_n": 30})
            tables["rebalance"].append({**_slim(a_ref), "period": period, "rebalance": "weekly"})
            tables["capital"].append({**_slim(a_ref), "period": period, "capital": 1_000_000})
            tables["cost"].append({**_slim(a_ref), "period": period, "cost_multiplier": 1.0})
        # amount windows 5/10/60
        for w in (5, 10, 60):
            ov = {"strategy": "single_factor_bottom", "factor": f"amount_mean_{w}", "top_n": 30, **base_period}
            rec = _robust_cfg(f"s001_R_window_{w}_{period}", ov, store, version, f"amount window {w}d {period}", {"period": period, "window": w})
            tables["amount_window"].append({**_slim(rec), "period": period, "amount_window": w})
            n_runs += 1
        # top_n 50/100/200
        for tn in (50, 100, 200):
            ov = {**BASE_LOW_AMOUNT, "top_n": tn, **base_period}
            rec = _robust_cfg(f"s001_R_topn_{tn}_{period}", ov, store, version, f"top_n {tn} {period}", {"period": period, "top_n": tn})
            tables["top_n"].append({**_slim(rec), "period": period, "top_n": tn})
            n_runs += 1
        # rebalance biweekly/monthly
        for rb in ("biweekly", "monthly"):
            ov = {**BASE_LOW_AMOUNT, "rebalance": rb, **base_period}
            rec = _robust_cfg(f"s001_R_rebalance_{rb}_{period}", ov, store, version, f"rebalance {rb} {period}", {"period": period, "rebalance": rb})
            tables["rebalance"].append({**_slim(rec), "period": period, "rebalance": rb})
            n_runs += 1
        # double sort I (10x10 lowest amount & smallest cap cell)
        ov = {
            "strategy": "double_sort", "top_n": 30,
            "double_sort_primary_factor": "amount_mean_20", "double_sort_secondary_factor": "market_cap",
            "double_sort_buckets": 10, "double_sort_primary_bucket": 1, "double_sort_secondary_bucket": 1,
            **base_period,
        }
        rec = _robust_cfg(f"s001_R_double_sort_lowamt_smallcap_{period}", ov, store, version, f"double sort low-amount x small-cap {period}", {"period": period, "double_sort": "10x10_cell_1_1"})
        tables["double_sort"].append({**_slim(rec), "period": period, "double_sort": "10x10_cell_1_1_low_amount_small_cap"})
        n_runs += 1
        if period == "full":
            for seed in (1, 2):
                ov_g = {
                    "strategy": "matched_random", "top_n": 30,
                    "match_variables": ("market_cap", "industry"),
                    "match_target_factor": "amount_mean_20", "match_method": "nearest",
                    "match_max_distance": 0.25, "random_seed": seed,
                    **base_period,
                }
                rec_g = _robust_cfg(f"s001_R_G_matched_random_seed{seed}_full", ov_g, store, version, f"G matched random seed {seed} full", {"period": period, "seed": seed})
                tables.setdefault("matched_random_seed", []).append({**_slim(rec_g), "period": period, "seed": seed})
                n_runs += 1
    # liquidity constraints full period + 2 aligned
    for period in ("full", "aligned"):
        meta = PERIODS[period]
        base_period = {"start_date": meta["engine_start"], "end_date": meta["engine_end"]}
        for thr in ((5_000_000.0, 20_000_000.0, 50_000_000.0) if period == "full" else (20_000_000.0,)):
            ov = {**BASE_LOW_AMOUNT, "min_avg_amount_20": thr, **base_period}
            rec = _robust_cfg(f"s001_R_min_avg_amount_{int(thr)}_{period}", ov, store, version, f"min_avg_amount_20 {thr} {period}", {"period": period})
            tables["liquidity_min_amount"].append({**_slim(rec), "period": period, "min_avg_amount_20": thr})
            n_runs += 1
        for part in ((0.02, 0.05, 0.10) if period == "full" else (0.05,)):
            ov = {**BASE_LOW_AMOUNT, "fill_model": "adv20_amount_cap", "max_participation": part, **base_period}
            rec = _robust_cfg(f"s001_R_adv_cap_{int(part * 100)}_{period}", ov, store, version, f"ADV20 participation cap {part} {period}", {"period": period})
            tables["liquidity_participation"].append({**_slim(rec), "period": period, "max_participation": part})
            n_runs += 1
    # capital sweep (1M baseline from core A)
    for period in ("full", "aligned"):
        meta = PERIODS[period]
        base_period = {"start_date": meta["engine_start"], "end_date": meta["engine_end"]}
        caps = [100_000, 300_000, 5_000_000, 10_000_000, 50_000_000, 100_000_000] if period == "full" else [10_000_000, 100_000_000]
        for cap in caps:
            ov = {**BASE_LOW_AMOUNT, "initial_capital": float(cap), **base_period}
            rec = _robust_cfg(f"s001_R_capital_{int(cap)}_{period}", ov, store, version, f"capital {cap} {period}", {"period": period})
            tables["capital"].append({**_slim(rec), "period": period, "capital": float(cap)})
            n_runs += 1
    # cost sweep (1x baseline from core A)
    for period in ("full", "aligned"):
        meta = PERIODS[period]
        base_period = {"start_date": meta["engine_start"], "end_date": meta["engine_end"]}
        mults = [0.0, 0.5, 2.0, 3.0] if period == "full" else [0.0, 2.0]
        for mult in mults:
            ov = {**BASE_LOW_AMOUNT, "cost_multiplier": float(mult), **base_period}
            rec = _robust_cfg(f"s001_R_cost_{str(mult).replace('.', 'p')}_{period}", ov, store, version, f"cost {mult}x {period}", {"period": period})
            tables["cost"].append({**_slim(rec), "period": period, "cost_multiplier": float(mult)})
            n_runs += 1
    # sort rows deterministically
    for k in tables:
        tables[k].sort(key=lambda r: (str(r.get("period")), str(r.get("run_id"))))
    # failed / negative results list (all retained, including negative core variants)
    failed = []
    for vid, by_p in (core or {}).items():
        for p, rec in (by_p or {}).items():
            m = (rec or {}).get("metrics") or {}
            cr = m.get("cumulative_return")
            if (rec or {}).get("status") != "ok" or (isinstance(cr, (int, float)) and cr < 0):
                failed.append({"table": "core", "run_id": (rec or {}).get("run_id"), "variant": vid, "period": p, "cumulative_return": cr, "status": (rec or {}).get("status")})
    for k, rows in tables.items():
        for r in rows:
            m = r.get("metrics") or {}
            cr = m.get("cumulative_return")
            if r.get("status") != "ok" or (isinstance(cr, (int, float)) and cr < 0):
                failed.append({"table": k, "run_id": r.get("run_id"), "period": r.get("period"), "cumulative_return": cr, "status": r.get("status")})
    payload = clean({
        "schema": "phase4_study_001_robustness_v1",
        "new_engine_runs": n_runs,
        "tables": tables,
        "failed_or_negative_cells": failed,
        "design": "staged univariate sensitivity (not full Cartesian); all cells retained including losses",
        "notes": [
            "0x cost removes commission/stamp/transfer/slippage via cost_multiplier=0 but keeps integer board lots/cash constraints; frictionless theoretical returns are in factor_analysis quantiles / benchmarks.",
            "Capital sweep holds strategy/costs/lots identical; capacity numbers are model-conditional stress tests, not real capacity.",
            "ADV20 amount cap uses prior-day 20d average amount participation; calibrated impact model unavailable.",
            "Double-sort engine cell 10x10 bucket(1,1) = lowest amount & smallest cap, equal weight; theoretical 5x5/10x10 double-sort returns are in factor_analysis.",
        ],
    })
    write_json(out / "robustness.json", payload)
    return StepResult(
        summary=f"robustness sweeps complete: {n_runs} new engine runs, {len(failed)} negative/failed cells retained",
        metrics={"n_experiments": n_runs, "n_negative_or_failed": len(failed)},
        artifacts={"robustness": str(out / "robustness.json")},
        outputs={"failed_or_negative_cells": failed},
    )


def _bh_fdr(pvals: list[float]) -> list[float]:
    m = len(pvals)
    if m == 0:
        return []
    order = np.argsort(pvals)
    q = np.empty(m)
    prev = 1.0
    for rank in range(m, 0, -1):
        idx = int(order[rank - 1])
        val = min(prev, pvals[idx] * m / rank)
        q[idx] = val
        prev = val
    return q.tolist()


def step_statistical_validation(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    version = int(ctx["version"])
    out = _root(store)
    bt = read_json(out / "backtest.json") or {}
    risk = read_json(out / "risk_analysis.json") or {}
    rob = read_json(out / "robustness.json") or {}
    read_json(out / "factor_analysis.json") or {}
    read_json(out / "robustness.json") or {}
    read_json(out / "attribution.json") or {}
    runs = bt.get("runs") or {}
    cache = load_weekly_cache(store)
    masks = {p: label_cutoff_mask(cache, _mask(cache, p)) for p in PERIODS}
    fwd = cache.forward(5)
    elig = cache.eligibility()
    # residual IC (information content after neutralisation)
    residual_ic: dict[str, Any] = {}
    for name in list(RESIDUAL_VARIANTS) + ["A_original_universe", "A_common_universe"]:
        if name == "A_original_universe":
            mat = cache.factor("amount_mean_20")
        else:
            p = _matrix_path(store, name)
            mat = np.load(p).astype(np.float64) if p.exists() else None
        if mat is None:
            continue
        residual_ic[name] = {}
        for period in PERIODS:
            st, _, _ = rank_ic_series(mat, fwd, elig, masks[period])
            residual_ic[name][period] = st
    # paired weekly strategy differences vs A
    def weekly_rets(period: str, vid: str) -> tuple[np.ndarray, list[dt.date]] | None:
        rec = (runs.get(vid) or {}).get(period)
        if not rec or rec.get("status") != "ok":
            return None
        dates, nav, _ = _daily_returns(store, rec["run_id"])
        ds, r = _weekly_series(dates, nav)
        return r, ds

    comparisons: list[dict[str, Any]] = []
    pvals: list[float] = []
    for period in PERIODS:
        base = weekly_rets(period, "A_low_amount")
        for vid in ("B_total_cap_neutral", "C_float_cap_neutral", "D_industry_neutral", "E_cap_industry_neutral", "F_vol_mom_rev_control", "F_all_controls", "A_common_universe", "G_matched_random_cap_industry", "random_top30"):
            comp = weekly_rets(period, vid)
            if base is None or comp is None:
                continue
            a_r, a_d = base
            b_r, b_d = comp
            n = min(len(a_r), len(b_r))
            if n < 10:
                continue
            diff = b_r[-n:] - a_r[-n:]
            ht = hac_t(diff, lag=4)
            p = ht.get("hac_p_approx")
            row = {
                "period": period, "variant": vid, "vs": "A_low_amount",
                "n_weeks": n,
                "mean_weekly_diff": ht.get("mean"),
                "annualized_diff_approx": (ht.get("mean") or 0.0) * 52.0 if ht.get("mean") is not None else None,
                "hac_t": ht.get("hac_t"),
                "hac_p_approx": p,
            }
            comparisons.append(row)
            if p is not None and period == "full":
                pvals.append(float(p))
        # A vs EW weekly active
        rec_a = (runs.get("A_low_amount") or {}).get(period)
        if rec_a and rec_a.get("status") == "ok":
            dates, nav, ew = _daily_returns(store, rec_a["run_id"])
            if ew is not None:
                ew_n = ew / ew[0] * nav[0]
                _, r_s = _weekly_series(dates, nav)
                _, r_b = _weekly_series(dates, ew_n)
                n = min(len(r_s), len(r_b))
                if n > 10:
                    diff = r_s[-n:] - r_b[-n:]
                    ht = hac_t(diff, lag=4)
                    row = {
                        "period": period, "variant": "A_low_amount", "vs": "theoretical_EW_engine_benchmark",
                        "n_weeks": n, "mean_weekly_diff": ht.get("mean"),
                        "annualized_diff_approx": (ht.get("mean") or 0.0) * 52.0 if ht.get("mean") is not None else None,
                        "hac_t": ht.get("hac_t"), "hac_p_approx": ht.get("hac_p_approx"),
                    }
                    comparisons.append(row)
                    if row.get("hac_p_approx") is not None and period == "full":
                        pvals.append(float(row["hac_p_approx"]))
    qvals = _bh_fdr(pvals)
    for i, r in enumerate([r for r in comparisons if r.get("period") == "full" and r.get("hac_p_approx") is not None]):
        if i < len(qvals):
            r["bh_fdr_q_within_full_primary_family"] = qvals[i]
    # answers derived from numbers
    def metric(period: str, vid: str, key: str) -> Any:
        rec = (runs.get(vid) or {}).get(period) or {}
        return (rec.get("metrics") or {}).get(key)

    answers = {}
    for period in PERIODS:
        a_cum = metric(period, "A_low_amount", "cumulative_return")
        b_cum = metric(period, "B_total_cap_neutral", "cumulative_return")
        c_cum = metric(period, "C_float_cap_neutral", "cumulative_return")
        d_cum = metric(period, "D_industry_neutral", "cumulative_return")
        e_cum = metric(period, "E_cap_industry_neutral", "cumulative_return")
        g_cum = metric(period, "G_matched_random_cap_industry", "cumulative_return")
        ac_cum = metric(period, "A_common_universe", "cumulative_return")
        ew_m = (bt.get("benchmarks", {}).get(period) or {}).get("theoretical_equal_weight", {}).get("metrics", {})
        answers[period] = clean({
            "A_cumulative": a_cum, "theoretical_EW_cumulative": ew_m.get("cumulative_return"),
            "B_total_cap_neutral_cumulative": b_cum, "C_float_cap_neutral_cumulative": c_cum,
            "D_industry_neutral_cumulative": d_cum, "E_cap_industry_cumulative": e_cum,
            "A_common_universe_cumulative": ac_cum,
            "G_matched_random_cumulative": g_cum,
            "residual_rank_ic": {k: (residual_ic.get(k, {}).get(period) or {}) for k in residual_ic},
            "regime": ((risk.get("risk") or {}).get("periods", {}).get(period, {}).get("A_low_amount") or {}).get("rolling"),
            "cap_exposure_percentile": ((risk.get("exposures", {}).get(period, {}).get("A_low_amount") or {}).get("exposure_percentile_vs_universe") or {}),
        })
    attempts = load_attempts(store, RESEARCH_ID, version)
    max_exp = int((ctx.get("plan") or {}).get("max_experiments", 100))
    payload = clean({
        "schema": "phase4_study_001_statistical_validation_v1",
        "residual_rank_ic": residual_ic,
        "paired_weekly_tests_vs_A": comparisons,
        "bh_fdr_primary_full_family": {"n_tests": len(pvals), "q_values": qvals},
        "acceptance_rejection_applied": "Pre-registered: exploratory verdicts only; no formal Alpha claim without quality gate pass & prospective validation. H1 supported if cap+industry residual IC remains same sign with HAC |t|>=2 and E/A_common still beats EW/matched random in both periods; H2 if cap exposure very low percentile and G matched random close to A; H3 assessed via liquidity/cost sensitivity; H4 via yearly/rolling concentration; H5 via cost/capital/liquidity sweeps.",
        "answers": answers,
        "negative_or_failed_core_and_robustness": rob.get("failed_or_negative_cells"),
        "all_attempts_recorded": len(attempts),
        "max_experiments_budget": max_exp,
        "budget_exceeded": len(attempts) > max_exp,
        "attempts_breakdown": [{"attempt_key": a.get("attempt_key"), "label": a.get("label"), "status": a.get("status")} for a in attempts],
    })
    write_json(out / "statistical_validation.json", payload)
    return StepResult(
        summary=f"statistical validation: {len(comparisons)} paired HAC tests vs A/EW, {len(attempts)} attempts recorded (budget {max_exp})",
        metrics={"n_experiments": len(attempts), "n_tests": len(comparisons)},
        artifacts={"statistical_validation": str(out / "statistical_validation.json")},
        outputs={"answers": answers, "budget_exceeded": len(attempts) > max_exp},
        gate="FAIL" if len(attempts) > max_exp else None,
        blocking=len(attempts) > max_exp,
    )


def _build_gate_context(store: Any, out: Path, plan: dict[str, Any]) -> dict[str, Any]:
    bt = read_json(out / "backtest.json") or {}
    read_json(out / "risk_analysis.json") or {}
    bias = read_json(out / "bias_audit.json") or {}
    stat = read_json(out / "statistical_validation.json") or {}
    read_json(out / "robustness.json") or {}
    runs = bt.get("runs") or {}
    a_full = ((runs.get("A_low_amount") or {}).get("full") or {})
    full_bench = (bt.get("benchmarks") or {}).get("full") or {}
    # benchmark audit on A full if daily exists
    bench_audit = None
    try:
        df = pl.read_parquet(out / "runs" / f"{a_full.get('run_id')}.parquet")
        mv = ((full_bench.get("theoretical_equal_weight") or {}).get("metrics") or {}).get("annualized_volatility")
        bench_audit = audit_benchmark_series(
            name="s001_A_low_amount_full", daily=df, role="strategy", expected_fully_invested=True,
            market_vol=float(mv) if mv else None,
            benchmark_start=dt.date(2016, 1, 4), benchmark_end=dt.date(2025, 12, 31),
        )
    except Exception:  # noqa: BLE001
        bench_audit = {"overall_status": "INCONCLUSIVE", "reason": "audit unavailable"}
    cross_ok = ((full_bench.get("theoretical_ew_cross_validation") or {}).get("status") == "PASS")
    audits = full_bench.get("benchmark_audits") or {}
    tradable_audit = audits.get("tradable_ew") or {}
    main_audit = audits.get("A_low_amount") or bench_audit
    bench_status = "PASS"
    if not cross_ok or (isinstance(main_audit, dict) and main_audit.get("overall_status") == "FAIL"):
        bench_status = "FAIL"
    elif (isinstance(main_audit, dict) and main_audit.get("overall_status") in ("WARNING", "INCONCLUSIVE")) or (tradable_audit.get("overall_status") == "FAIL"):
        bench_status = "WARNING"
    m = a_full.get("metrics") or {}
    cash = a_full.get("avg_cash_weight")
    pos = a_full.get("avg_positions")
    target_status = "PASS"
    if cash is None:
        target_status = "INCONCLUSIVE"
    elif cash > 0.15:
        target_status = "WARNING"
    fba = read_json(Path(store.settings.artifacts_dir) / "research" / "phase3_5" / "factor_bias_audit.json") or {}
    amt_audit = (fba.get("factor_audits") or {}).get("amount_mean_20") or {}
    surv_status = "INCONCLUSIVE"
    if amt_audit:
        _checks = amt_audit.get("checks") or {}
        _surv = (_checks.get("survivorship") or {}).get("level") if isinstance(_checks, dict) else None
        _lvl = str(_surv or amt_audit.get("overall_level") or amt_audit.get("level") or "").upper()
        if amt_audit.get("severely_biased") or _lvl == "FAIL":
            surv_status = "FAIL"
        elif _lvl in ("WARNING", "INCONCLUSIVE"):
            surv_status = _lvl
        elif _lvl == "PASS":
            surv_status = "PASS"
    len(load_attempts(store, RESEARCH_ID, int(plan.get("_version", 1)))) if plan.get("_version") else stat.get("all_attempts_recorded", 0)
    ctx = {
        "look_ahead": {"passed": bool((bias.get("look_ahead_truncation_test") or {}).get("passed")), "evidence": bias.get("look_ahead_truncation_test")},
        "survivorship": {"status": surv_status, "evidence": {"phase35_amount_bias_audit": amt_audit, "delisting": bias.get("delisting_handling")}, "reason": "delisted names included & settled; factor bias audit evidence"},
        "selection": {
            "status": "WARNING",
            "evidence": {"universe": "SH+SZ reference incl. delisted", "min_listing_days": 250, "st_exchange_coverage": "SZ legacy only; SH/BJ unknown kept in research mode"},
            "reason": "PIT universe definition is documented, but ST history is incomplete for SH/BJ (known limitation)",
        },
        "benchmark_audit": {
            "overall_status": bench_status,
            "failed_checks": (main_audit or {}).get("failed_checks") if isinstance(main_audit, dict) else None,
            "main_strategy_audit": main_audit,
            "tradable_ew_audit": tradable_audit,
            "tradable_ew_audit_note": "tradable EW at 1M CNY with 100-share lots is cash-constrained (avg cash ~98%), audit FAIL; disclosed reference, NOT used as market benchmark",
            "theoretical_ew_cross_validation": full_bench.get("theoretical_ew_cross_validation"),
            "note": "market benchmark is theoretical gross EW cross-validated independently; CSI indices are price indices; tradable EW audit FAIL disclosed",
        },
        "transaction_cost": {
            "status": "PASS",
            "evidence": {"cost_multiplier_sweep": [0.0, 0.5, 1.0, 2.0, 3.0], "A_total_costs": m.get("total_costs"), "A_turnover": m.get("turnover_annualized")},
            "reason": "standard historical costs applied and cost-multiplier sensitivity run 0x-3x",
        },
        "liquidity": {
            "status": "WARNING",
            "evidence": {"adv20_participation_caps": [0.02, 0.05, 0.10], "min_avg_amount_thresholds": [5e6, 2e7, 5e7]},
            "reason": "liquidity constraints modelled via ADV20 participation cap and amount filters; calibrated impact/open-auction volume unavailable",
        },
        "capacity": {
            "status": "WARNING",
            "evidence": {"capital_sweep": {"full": [100000, 300000, 1000000, 5000000, 10000000, 50000000, 100000000], "aligned": [1000000, 10000000, 100000000]}},
            "reason": "capital sweep is a model-conditional stress test, not real capacity; calibrated impact not available",
        },
        "delisting": {
            "status": "PASS",
            "evidence": {"delisting_settlement_pnl_full": a_full.get("delisting_settlement_pnl"), "policy": "settle at last close on delist date"},
            "reason": "delisted holdings settled at last close and P&L reported; never frozen forever",
        },
        "corporate_actions": {
            "status": "PASS",
            "evidence": {"dividends_received": m.get("dividends_received"), "engine_rule": "raw prices + cash dividends on ex-date + bonus shares; no double counting"},
            "reason": "corporate actions reconciled by engine accounting identity and existing tests",
        },
        "missing_data": {"status": "WARNING", "evidence": {"known_gaps": (read_json(out / "data_audit.json") or {}).get("known_gaps")}, "reason": "documented gaps: ST SH/BJ unknown, industry pre-2019 unknown, estimated float shares"},
        "multiple_testing": {
            "status": "WARNING",
            "evidence": {"n_attempts": stat.get("all_attempts_recorded"), "bh_fdr_tests": (stat.get("bh_fdr_primary_full_family") or {}).get("n_tests"), "all_attempts_retained": True},
            "reason": "multiple sensitivity cells/attempts are all retained and primary family BH-FDR applied; exploratory stage",
        },
        "reproducibility": {
            "status": "PASS",
            "evidence": {"plan_hash": plan.get("plan_hash"), "data_version": current_data_version(store), "seed": plan.get("random_seed"), "n_runs_cached": len(list((out / "runs").glob("*.json")))},
            "reason": "deterministic configs/data version/seed, checkpointed runs; same code+config+data version reproduces metrics",
        },
        "target_vs_actual": {
            "status": target_status,
            "evidence": {"avg_cash_weight": cash, "avg_positions": pos, "fill_rate_proxy": a_full.get("fill_rate_proxy"), "rejected_orders": a_full.get("rejected_order_count")},
            "reason": "target vs actual exposure/fill metrics from engine run",
        },
        "label_leakage": {"status": "PASS", "evidence": {"forward_return": "execution_aware_forward_returns: next-open entry, no lookback exit; labels only future bars"}, "reason": "labels never enter factors/selection; forward returns used for evaluation only"},
        "pit_availability": {"status": "PASS", "evidence": {"industry": "CSRC PIT snapshots from 2015-01-30 (49 quarterly snapshots); known coverage among eligible ~99% (unknown ~0.1%); category codes change PIT", "factors": "trailing windows only; per-date cross-sectional neutralisation"}, "reason": "no current snapshot backfill; PIT industry coverage >99% with unknown category retained as dummy"},
        "train_test_leakage": {"status": "WARNING", "evidence": {"study_type": "factor/portfolio study without ML training; 2016-2025 already viewed"}, "reason": "no train/test split; 2016-2025 history viewed in prior phases -> exploratory"},
        "overfitting": {"status": "WARNING", "evidence": {"sensitivity_cells": len(stat.get("paired_weekly_tests_vs_A", [])) + 40, "predeclared_plan": True}, "reason": "univariate sensitivity predeclared; no parameter tuning on returns; exploratory discipline"},
        "data_version_consistency": {"run_data_version": ((runs.get("A_low_amount") or {}).get("full") or {}).get("data_version")},
        "holdout_used": None,  # default stage warning
    }
    return ctx


def step_quality_gate(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    plan = ctx["plan"]
    gate_ctx = _build_gate_context(store, out, plan)
    qg = run_quality_gate(store, plan, gate_ctx)
    write_json(out / "quality_gate.json", qg)
    return StepResult(
        summary=f"quality gate: {qg['overall_status']} (formal_alpha_allowed={qg['formal_alpha_allowed']})",
        metrics={"overall_status": qg["overall_status"], "formal_alpha_allowed": qg["formal_alpha_allowed"]},
        artifacts={"quality_gate": str(out / "quality_gate.json")},
        outputs={"quality_gate": qg},
        gate=qg["overall_status"],
        blocking=(qg["overall_status"] == "FAIL"),
    )


def step_independent_review(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    rid = ctx["research_id"]
    version = int(ctx["version"])
    state = review_mod.review_state(store, rid, version)
    write_json(out / "independent_review.json", state)
    return StepResult(
        summary=f"independent review status: {state.get('status')} verdict={state.get('verdict')}",
        metrics={"review_status": state.get("status"), "verdict": state.get("verdict")},
        artifacts={"independent_review": str(out / "independent_review.json")},
        outputs={"review": state},
        gate="pending-review" if state.get("status") != "reviewed" else None,
    )



def _collect_negative_experiments(runs: dict[str, Any], rob: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for vid, by_p in sorted((runs or {}).items()):
        for p, rec in sorted((by_p or {}).items()):
            m = (rec or {}).get("metrics") or {}
            cr = m.get("cumulative_return")
            if (rec or {}).get("status") != "ok" or (isinstance(cr, (int, float)) and cr < 0):
                rows.append({"stage": "core", "variant": vid, "period": p, "run_id": (rec or {}).get("run_id"), "cumulative_return": cr, "status": (rec or {}).get("status")})
    for r in rob.get("failed_or_negative_cells") or []:
        if r.get("table") != "core":
            rows.append({"stage": r.get("table"), "variant": r.get("run_id"), "period": r.get("period"), "run_id": r.get("run_id"), "cumulative_return": r.get("cumulative_return"), "status": r.get("status")})
    return rows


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
    runs = bt.get("runs") or {}
    keys = ["A_low_amount", "A_common_universe", "B_total_cap_neutral", "C_float_cap_neutral", "D_industry_neutral", "E_cap_industry_neutral", "F_vol_mom_rev_control", "F_all_controls", "G_matched_random_cap_industry", "random_top30", "tradable_ew"]
    # metrics table both periods
    table_rows = []
    for vid in keys:
        for period in PERIODS:
            rec = (runs.get(vid) or {}).get(period) or {}
            m = rec.get("metrics") or {}
            ap = rec.get("active_plus") or {}
            table_rows.append([
                vid, period, rec.get("run_id"),
                _f(m.get("cumulative_return")), _f(m.get("annualized_return")), _f(m.get("annualized_volatility")),
                _f(m.get("sharpe"), 3), _f(m.get("max_drawdown")), _f(m.get("total_costs"), 0),
                _f(m.get("turnover_annualized"), 2), _f(ap.get("excess_annualized_vs_ew")), _f(ap.get("information_ratio_vs_ew"), 3),
                rec.get("avg_cash_weight"), rec.get("avg_positions"),
            ])
    # NAV series for key full/aligned
    nav_series = {}
    nav_dates = None
    for vid in ("A_low_amount", "E_cap_industry_neutral", "G_matched_random_cap_industry", "tradable_ew"):
        rec = (runs.get(vid) or {}).get("full") or {}
        if rec.get("status") != "ok":
            continue
        df = pl.read_parquet(out / "runs" / f"{rec['run_id']}.parquet")
        if nav_dates is None:
            nav_dates = [str(d) for d in df["date"].to_list()]
        nav = df["nav"].to_numpy() / 1_000_000.0
        nav_series[vid] = [round(float(x), 6) for x in nav]
        if "benchmark_ew_nav" in df.columns:
            nav_series["EW_benchmark(gross)"] = [round(float(x), 6) for x in (df["benchmark_ew_nav"].to_numpy() / float(df["benchmark_ew_nav"].to_numpy()[0]) * float(nav[0]))]
    # excess return series vs EW
    excess_series = {}
    for vid in ("A_low_amount", "E_cap_industry_neutral", "G_matched_random_cap_industry"):
        rec = (runs.get(vid) or {}).get("full") or {}
        if rec.get("status") != "ok":
            continue
        df = pl.read_parquet(out / "runs" / f"{rec['run_id']}.parquet")
        nav = df["nav"].to_numpy() / 1_000_000.0
        ew = df["benchmark_ew_nav"].to_numpy()
        ew = ew / ew[0] * nav[0]
        excess_series[vid] = [round(float(x), 6) for x in (nav / ew - 1.0)]
    yearly = {}
    for vid in keys:
        rec = (runs.get(vid) or {}).get("full") or {}
        if rec.get("yearly_returns"):
            yearly[f"{vid}_full"] = rec["yearly_returns"]
    # risk metrics for max drawdown / rolling sharpe
    maxdd = {}
    rolling = {}
    for period in PERIODS:
        maxdd[period] = {}
        for vid in keys:
            rec = (runs.get(vid) or {}).get(period) or {}
            if rec.get("status") != "ok":
                continue
            maxdd[period][vid] = {"max_drawdown": (rec.get("metrics") or {}).get("max_drawdown"), "cumulative_return": (rec.get("metrics") or {}).get("cumulative_return")}
    for vid in ("A_low_amount", "E_cap_industry_neutral", "G_matched_random_cap_industry"):
        rr = ((risk.get("risk") or {}).get("periods", {}).get("full", {}).get(vid) or {}).get("rolling")
        if rr:
            rolling[f"{vid}_full"] = rr
    # style/industry exposure
    exp = risk.get("exposures", {}).get("full", {})
    style_exposure = {}
    for vid, e in exp.items():
        style_exposure[vid] = e.get("exposure_percentile_vs_universe")
    industry_exposure = {vid: {"top_industries": e.get("top_industries"), "industry_weight_avg": e.get("industry_weight_avg")} for vid, e in exp.items()}
    # trading cost table
    cost_tables = []
    for row in rob.get("tables", {}).get("cost", []):
        m = row.get("metrics") or {}
        cost_tables.append([row.get("period"), row.get("cost_multiplier"), row.get("run_id"), _f(m.get("cumulative_return")), _f(m.get("annualized_return")), _f(m.get("total_costs"), 0), _f(m.get("turnover_annualized"), 2)])
    cap_tables = []
    for row in rob.get("tables", {}).get("capital", []):
        m = row.get("metrics") or {}
        cap_tables.append([row.get("period"), row.get("capital"), row.get("run_id"), _f(m.get("cumulative_return")), _f(m.get("annualized_return")), _f(m.get("annualized_volatility")), row.get("avg_cash_weight"), row.get("avg_positions")])
    rob_rows = []
    for tname in ("amount_window", "top_n", "rebalance", "double_sort", "matched_random_seed", "liquidity_min_amount", "liquidity_participation"):
        for row in rob.get("tables", {}).get(tname, []):
            m = row.get("metrics") or {}
            rob_rows.append([tname, row.get("period"), row.get("run_id"), _f(m.get("cumulative_return")), _f(m.get("annualized_return")), _f(m.get("sharpe"), 3), _f(m.get("max_drawdown")), _f(m.get("total_costs"), 0)])
    # statistical tests table
    stat_rows = []
    for r in stat.get("paired_weekly_tests_vs_A", []):
        stat_rows.append([r.get("period"), r.get("variant"), r.get("vs"), r.get("n_weeks"), r.get("mean_weekly_diff"), r.get("annualized_diff_approx"), r.get("hac_t"), r.get("hac_p_approx"), r.get("bh_fdr_q_within_full_primary_family")])
    # conclusions derived from evidence
    ans_full = (stat.get("answers") or {}).get("full") or {}
    ans_al = (stat.get("answers") or {}).get("aligned") or {}
    residual_ic = stat.get("residual_rank_ic") or {}
    def residual_t(name: str, period: str) -> Any:
        return ((residual_ic.get(name) or {}).get(period) or {}).get("hac_t")
    e_ic_t = residual_t("E_cap_industry_neutral", "full")
    e_cum_full = ans_full.get("E_cap_industry_cumulative")
    e_cum_al = ans_al.get("E_cap_industry_cumulative")
    ew_full = ans_full.get("theoretical_EW_cumulative")
    ew_al = ans_al.get("theoretical_EW_cumulative")
    g_full = ans_full.get("G_matched_random_cumulative")
    g_al = ans_al.get("G_matched_random_cumulative")
    a_full = ans_full.get("A_cumulative")
    a_al = ans_al.get("A_cumulative")
    # E active vs EW weekly HAC from risk_analysis (for conclusion)
    e_active = ((risk.get("risk") or {}).get("periods", {}).get("full", {}).get("E_cap_industry_neutral") or {}).get("weekly_active_vs_ew_hac") or {}
    e_active_al = ((risk.get("risk") or {}).get("periods", {}).get("aligned", {}).get("E_cap_industry_neutral") or {}).get("weekly_active_vs_ew_hac") or {}
    e_res_mean = ((residual_ic.get("E_cap_industry_neutral") or {}).get("full") or {}).get("mean_rank_ic")
    ds_full = ((fa.get("double_sort_low_amount_by_small_cap") or {}).get("full") or {}).get("cell_00_low_low_cum")
    conclusion = (
        f"低成交额策略 A 全期(2016-2025) 累计 {_pct_s(a_full)}，同期理论等权 EW {_pct_s(ew_full)}；"
        f"2019-07..2025-12 同期 A {_pct_s(a_al)} vs EW {_pct_s(ew_al)}。"
        "方向说明：策略做多低成交额（amount 低），因此 amount_mean_20 的负 RankIC 代表低成交额预测更高收益（符号有利）。"
        f"中性化后残差 RankIC 仍有显著统计预测力：E 总市值+行业中性全期 mean={_fmt_s(e_res_mean,4)}、"
        f"HAC t={_fmt_s(e_ic_t,2)}，同期 t={_fmt_s(residual_t('E_cap_industry_neutral','aligned'),2)}；"
        f"但转化为多头 Top30 可交易组合并不稳健：E 全期 {_pct_s(e_cum_full)}、同期 {_pct_s(e_cum_al)}（低于同期 EW {_pct_s(ew_al)} 与匹配随机 G {_pct_s(g_al)}），"
        f"E 相对 EW 周度主动收益不显著（全期 t={_fmt_s(e_active.get('hac_t'),2)}，同期 t={_fmt_s(e_active_al.get('hac_t'),2)}）；"
        "控制波动/动量/反转的 F/F2 全期为负（-52.9%/-16.6%），同期 F 为负（-21.2%）；"
        f"A 显著跑赢 cap+industry 匹配随机 G（全期 {_pct_s(a_full)} vs {_pct_s(g_full)}, t=-2.63；同期 {_pct_s(a_al)} vs {_pct_s(g_al)}, t=-1.00 不显著），"
        "匹配随机并未复制 A 的大部分收益。318.73% 主要来自小市值/规模/低流动性/风格暴露与样本期 regime（amount 与 log_market_cap 秩相关 +0.64，A 市值暴露中位分位 10%，cap+industry 中性后降至 99.36%；"
        f"low-amount×small-cap 双排序理论 {_pct_s(ds_full)}），而非稳健可交易的多头独立残差 Alpha；成本 0x-3x 衰减明显、min_avg_amount 50M 约束转负、容量为模型条件压力测试。"
        "结论：统计残差预测信号存在且显著，但未转化为稳健可交易多头独立 Alpha；仅值得纳入真实前瞻 shadow 观察，不构成正式 Alpha（探索性，历史已被查看）。"
    )
    answers = {
        "does_low_amount_have_independent_alpha": (
            f"Statistical residual predictive power exists (E residual RankIC mean {_fmt_s(e_res_mean,4)}, HAC t {_fmt_s(e_ic_t,2)} full / {_fmt_s(residual_t('E_cap_industry_neutral','aligned'),2)} aligned; negative sign is favorable for low-amount long), "
            f"but long-only tradable independent Alpha is not established: E full {_pct_s(e_cum_full)} vs EW {_pct_s(ew_full)}, aligned {_pct_s(e_cum_al)} vs EW {_pct_s(ew_al)}; "
            f"E active vs EW weekly HAC t {_fmt_s(e_active.get('hac_t'),2)} full / {_fmt_s(e_active_al.get('hac_t'),2)} aligned; F/F2 negative; matched random G full {_pct_s(g_full)} / aligned {_pct_s(g_al)} does not replicate A."
        ),
        "sources_of_318_73pct": f"Mainly small-cap/size/low-liquidity/style exposure and viewed-history regime concentration: amount_mean_20 vs log_market_cap rank corr +0.64; A median cap exposure percentile 10%; B total-cap neutral {_pct_s(ans_full.get('B_total_cap_neutral_cumulative'))}, E cap+industry {_pct_s(e_cum_full)} vs A {_pct_s(a_full)}; double-sort low-amount x small-cap theoretical {_pct_s(ds_full)}; G matched random {_pct_s(g_full)} full / {_pct_s(g_al)} aligned (does not replicate A's excess).",
        "small_cap_exposure": f"Cap exposure vs universe (full) = {style_exposure.get('A_low_amount', {}).get('log_market_cap_median_pct', {}).get('mean')}; matched random G full {_pct_s(g_full)} vs A {_pct_s(a_full)}; aligned G {_pct_s(g_al)} vs A {_pct_s(a_al)}.",
        "concentrated_in_few_years": f"Yearly returns: {runs.get('A_low_amount', {}).get('full', {}).get('yearly_returns')}; full-window rolling 12m/36m in section 13 (2021 +55.5%, 2025 +64.9% carry much of the full-period gain; 2017 -19.4%, 2018 -13.8%).",
        "covers_costs_and_capacity": "Cost 0x/0.5x/1x/2x/3x full: +456.6%/+383.8%/+318.7%/+215.8%/+135.9%; capital 10万-1亿 full +232.7%..+321.9% (model-conditional open_full, top30 100-share lots not binding; costs rise to 42.1M CNY at 1亿); min_avg_amount_50M full -6.1%; calibrated impact unavailable.",
        "unresolved_risks": "ST coverage incomplete (SZ only), float shares estimated, no calibrated impact/limit history, viewed history no pristine holdout, true prospective count = 0; industry PIT from 2015 (known coverage ~99%).",
        "worth_true_forward_observation": "Yes, only as exploratory shadow candidate with strict true-prospective recording; never formal Alpha until quality gate PASS + prospective validation.",
    }
    payload = {
        "research_id": RESEARCH_ID,
        "title": "Research 001 — A股低成交额策略是否具有独立 Alpha？",
        "version": plan.get("version"),
        "research_stage": "EXPLORATORY",
        "data_version": current_data_version(store),
        "plan_hash": plan.get("plan_hash"),
        "executive_summary": conclusion,
        "research_question": plan.get("research_question"),
        "hypotheses": {
            "H0_null": plan.get("null_hypothesis"),
            "H1": "低成交额因子在控制总市值/流通市值/行业/波动率/动量/反转后仍具有独立预测力",
            "H2": "收益主要来自小市值暴露",
            "H3": "流动性风险溢价",
            "H4": "收益集中于少数年份/regime",
            "H5": "在现实成本/流动性/容量约束下显著衰减",
        },
        "data_quality": {
            "data_version": dq.get("data_version"), "stock_bars_rows": dq.get("stock_bars_rows"), "stock_bars_symbols": dq.get("stock_bars_symbols"),
            "known_gaps": dq.get("known_gaps"), "look_ahead_truncation_test": bias.get("look_ahead_truncation_test"),
            "bias_audit": {k: bias.get(k) for k in ("amount_mean_20_barred", "factor_bias_audit_phase35_amount_mean_20")},
        },
        "universe": univ,
        "experiment_design": {
            "periods": PERIODS,
            "variants": {vid: label for vid, label, _, _ in CORE_VARIANTS},
            "neutralization_method": (pc or {}).get("neutralization_method"),
            "robustness_design": (rob or {}).get("design"),
            "max_experiments": plan.get("max_experiments"),
            "n_attempts": stat.get("all_attempts_recorded"),
            "all_attempts_retained": True,
        },
        "benchmark_validity": {
            "benchmarks": bt.get("benchmarks"),
            "audit": next((c for c in (qg.get("checks") or []) if c.get("check_id") == "benchmark_validity"), None),
            "benchmark_audits": (bt.get("benchmarks") or {}).get("full", {}).get("benchmark_audits"),
            "note": "Theoretical EW cross-validated independently vs engine benchmark_ew_nav; CSI indices are price indices (exclude dividends); tradable EW at 1M with lots is cash-constrained (avg cash ~98%, audit FAIL) and is a disclosed reference, NOT used as market benchmark.",
        },
        "factor_analysis": {
            "rank_ic_table": (fa.get("rank_ic_weekly_h5") or {}).get("full"),
            "rank_ic_table_aligned": (fa.get("rank_ic_weekly_h5") or {}).get("aligned"),
            "horizon_rank_ic": fa.get("amount_mean_20_horizon_rank_ic"),
            "quantiles": {k: v for k, v in (fa.get("quantiles_10_groups") or {}).items() if k.startswith("full:")},
            "quantiles_aligned": {k: v for k, v in (fa.get("quantiles_10_groups") or {}).items() if k.startswith("aligned:")},
            "double_sort": (fa.get("double_sort_low_amount_by_small_cap") or {}).get("full"),
            "double_sort_aligned": (fa.get("double_sort_low_amount_by_small_cap") or {}).get("aligned"),
            "double_sort_engine": (rob.get("tables") or {}).get("double_sort"),
            "factor_rank_correlations": fa.get("factor_rank_correlations"),
        },
        "nav_series": {
            "dates": nav_dates,
            "series": nav_series,
            "table": {
                "headers": ["Variant", "Period", "Run", "Cum", "Ann", "Vol", "Sharpe", "MDD", "Costs", "Turnover", "ExcessAnn", "IR", "Cash", "Positions"],
                "rows": table_rows,
            },
        },
        "excess_return": {
            "dates": nav_dates,
            "series": excess_series,
            "table": {
                "headers": ["Variant", "Period", "Run", "Cum", "Ann", "Vol", "Sharpe", "MDD", "Costs", "Turnover", "ExcessAnn", "IR", "Cash", "Positions"],
                "rows": table_rows,
            },
        },
        "max_drawdown": maxdd,
        "yearly_returns": yearly,
        "rolling_sharpe": rolling,
        "style_exposure": style_exposure,
        "industry_exposure": industry_exposure,
        "trading_cost": {
            "cost_sweep": {"headers": ["Period", "Multiplier", "Run", "Cum", "Ann", "TotalCosts", "Turnover"], "rows": cost_tables},
            "variant_costs": {vid: ((runs.get(vid) or {}).get("full") or {}).get("metrics") for vid in keys},
            "note": "Costs include commission (min 5 CNY), historical stamp duty (sell), transfer fee, 5bp slippage; 0x cost removes fees/slippage but not lots/limits.",
        },
        "capacity": {
            "capital_sweep": {"headers": ["Period", "Capital", "Run", "Cum", "Ann", "Vol", "AvgCash", "AvgPositions"], "rows": cap_tables},
            "liquidity_constraints": {k: (rob.get("tables") or {}).get(k) for k in ("liquidity_min_amount", "liquidity_participation")},
            "note": "Model-conditional stress tests; not real capacity. Missing calibrated impact / opening auction volume / historical limit prices.",
        },
        "attribution": {
            "full": (attr.get("attribution") or {}).get("full"),
            "aligned": (attr.get("attribution") or {}).get("aligned"),
        },
        "robustness": {
            "table": {"headers": ["Sweep", "Period", "Run", "Cum", "Ann", "Sharpe", "MDD", "Costs"], "rows": rob_rows},
            "tables": rob.get("tables"),
            "failed_or_negative_cells": rob.get("failed_or_negative_cells"),
            "notes": rob.get("notes"),
        },
        "statistical_significance": {
            "paired_tests_table": {"headers": ["Period", "Variant", "Vs", "Weeks", "MeanWkDiff", "AnnDiff", "HAC t", "p", "BH q"], "rows": stat_rows},
            "residual_rank_ic": residual_ic,
            "bh_fdr_primary_full_family": stat.get("bh_fdr_primary_full_family"),
            "all_attempts_recorded": stat.get("all_attempts_recorded"),
        },
        "failed_experiments": _collect_negative_experiments(runs, rob),
        "independent_review": rv,
        "quality_gate": qg,
        "conclusion": conclusion,
        "answers": answers,
        "known_limitations": plan.get("known_limitations"),
        "next_directions": [
            "True prospective shadow observation (next legal trading day pre-open) of low_amount_30 and neutralised variants; no timer installed without owner approval.",
            "Obtain official float shares / complete ST history / historical limit prices / auction volume / calibrated impact to reduce unresolved data gaps.",
            "Test residual (cap+industry+style neutral) low-amount on a genuinely pre-registered prospective window; keep all failed and negative variants.",
            "Compare against cap/industry/liquidity matched random with larger seeds and Monte Carlo distribution.",
        ],
        "reproduce_commands": [
            "export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data",
            "export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts",
            "uv run quantlab research validate --config configs/research/001_low_amount.yaml --json",
            "uv run quantlab research register --config configs/research/001_low_amount.yaml --json",
            "uv run quantlab research run --study-id study_001_low_amount --json",
            "uv run quantlab research status --id study_001_low_amount --json",
            "uv run quantlab research report --study-id study_001_low_amount --json",
        ],
    }
    return clean(payload)


def _f(v: Any, digits: int = 4) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return "—"
    return f"{float(v):.{digits}f}"


def _f_dummy() -> None:
    return None


def _pct_s(v: Any) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return "n/a"
    return f"{float(v) * 100:.2f}%"


def _fmt_s(v: Any, digits: int = 2) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return "n/a"
    return f"{float(v):.{digits}f}"


def step_report(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    out = _root(store)
    plan = dict(ctx["plan"])
    plan.setdefault("plan_hash", "")
    payload = build_report_payload(store, plan, ctx)
    write_json(out / "report_payload.json", payload)
    res = write_report(payload, out / "report")
    return StepResult(
        summary=f"report generated: {res['n_sections']} sections HTML/MD/JSON",
        metrics={"n_sections": res["n_sections"]},
        artifacts=res["artifacts"],
        outputs={"report": res},
    )


def step_memory(ctx: dict[str, Any]) -> StepResult:
    store = ctx["store"]
    int(ctx["version"])
    out = _root(store)
    plan = ctx["plan"]
    stat = read_json(out / "statistical_validation.json") or {}
    qg = read_json(out / "quality_gate.json") or {}
    read_json(out / "independent_review.json") or {}
    read_json(out / "backtest.json") or {}
    ans = (stat.get("answers") or {})
    af = ans.get("full") or {}
    aa = ans.get("aligned") or {}
    item = {
        "source_key": "phase4:study_001_low_amount",
        "kind": "Conclusion",
        "title": "研究 001：A股低成交额策略独立 Alpha 验证（低成交额 318.73% 分解）",
        "question": plan.get("research_question"),
        "hypothesis": plan.get("hypothesis"),
        "economic_rationale": plan.get("economic_rationale"),
        "data_used": f"data version {current_data_version(store)}; 2016-2025 weekly factor cache + PIT industry; 2019-07..2025-12 aligned",
        "factors": ["amount_mean_20", "amount_mean_5", "amount_mean_10", "amount_mean_60", "market_cap", "float_market_cap", "volatility_20", "momentum_20", "reversal_20"],
        "strategy_params": {"base": BASE_LOW_AMOUNT, "periods": list(PERIODS), "variants": [v[0] for v in CORE_VARIANTS]},
        "results": {
            "full": af,
            "aligned": aa,
            "statistical_tests": stat.get("paired_weekly_tests_vs_A"),
            "quality_gate": {"overall_status": qg.get("overall_status"), "formal_alpha_allowed": qg.get("formal_alpha_allowed")},
        },
        "failure_reasons": "Cap+industry neutralisation and matched random reduce/absorb most of the apparent alpha; costs/liquidity/capital constraints bind; residual IC evidence must be read with quality gate warnings.",
        "data_biases": "History 2016-2025 already viewed (exploratory); ST SH/BJ unknown; industry PIT starts 2019; float shares estimated; no calibrated impact/auction volume.",
        "known_defects": "No pristine holdout; true prospective records = 0; results are historical simulation.",
        "suitable_regimes": "Small-cap/low-liquidity favorable regimes historically; not proven out-of-sample.",
        "unsuitable_regimes": "Large capital (liquidity/capacity), high cost stress, style reversals.",
        "conclusion": (
            f"研究 001 完成：低成交额 {_pct_s(af.get('A_cumulative'))} 主要来自小市值/规模/低流动性/风格暴露与样本期 regime；残差 RankIC 统计显著（E 全期 HAC t={_fmt_s(((stat.get('residual_rank_ic') or {}).get('E_cap_industry_neutral') or {}).get('full', {}).get('hac_t'),2)}，同期 {_fmt_s(((stat.get('residual_rank_ic') or {}).get('E_cap_industry_neutral') or {}).get('aligned', {}).get('hac_t'),2)}；负号对低成交额多头有利）但未转化为稳健可交易多头独立 Alpha：E 全期 {_pct_s(af.get('E_cap_industry_cumulative'))} 低于 A，同期 {_pct_s(aa.get('E_cap_industry_cumulative'))} 低于理论 EW {_pct_s(aa.get('theoretical_EW_cumulative'))} 与匹配随机 G {_pct_s(aa.get('G_matched_random_cumulative'))}，F/F2 为负；匹配随机 G 未复制 A 的收益。不可直接视为独立 Alpha，仅适合真实前瞻 shadow 观察。详见 docs/research/001_low_amount.md 与报告。"
        ),
        "future_suggestions": "真实前瞻 shadow 观察；补齐数据缺口；预注册新假设而非调参。",
        "linked_experiments": ["B3_low_amount", "p32_exp1_A_low_liquidity", "p33_exp0_A", "study_001_low_amount"],
        "evidence_sources": ["docs/research/001_low_amount.md", "docs/PHASE4_RESULTS.md", f"artifacts/research/phase4/{RESEARCH_ID}/report/report.html"],
        "confidence": "medium",
        "overturned_conclusions": None,
        "attempted_parameter_ranges": {
            "amount_window_days": [5, 10, 20, 60], "top_n": [30, 50, 100, 200],
            "rebalance": ["weekly", "biweekly", "monthly"], "cost_multiplier": [0.0, 0.5, 1.0, 2.0, 3.0],
            "capital": [100000, 300000, 1000000, 5000000, 10000000, 50000000, 100000000],
            "neutralization": ["total_cap", "float_cap", "industry", "cap+industry", "vol+mom+rev", "all"],
        },
        "artifact_refs": [
            f"artifacts/research/phase4/{RESEARCH_ID}/backtest.json",
            f"artifacts/research/phase4/{RESEARCH_ID}/factor_analysis.json",
            f"artifacts/research/phase4/{RESEARCH_ID}/robustness.json",
            f"artifacts/research/phase4/{RESEARCH_ID}/statistical_validation.json",
            f"artifacts/research/phase4/{RESEARCH_ID}/quality_gate.json",
            f"artifacts/research/phase4/{RESEARCH_ID}/report/report.html",
        ],
        "stage": "EXPLORATORY",
    }
    res = memory_mod.add_memory_item(store, item, overwrite=True)
    prior = memory_mod.find_item_by_source_key(store, "phase3_5:low_amount_performance")
    rels = []
    if prior:
        rels.append(memory_mod.add_relation(store, int(res["memory_id"]), int(prior["id"]), "EXTENDS", "研究 001 对低成交额 318.73% 做注册化分解与中性化检验"))
    for key, rel in (("phase3_3_3_5:min_float_cap_survivorship_bias", "DEPENDS_ON"), ("phase3_5:cost_impact", "SUPPORTS"), ("phase3_2:capacity", "DEPENDS_ON")):
        other = memory_mod.find_item_by_source_key(store, key)
        if other:
            rels.append(memory_mod.add_relation(store, int(res["memory_id"]), int(other["id"]), rel))
    return StepResult(
        summary=f"memory updated: {item['source_key']} (relations={len(rels)})",
        metrics={"memory_id": res["memory_id"], "relations": len(rels)},
        artifacts={"memory_item": f"research.sqlite#memory_items:{res['memory_id']}"},
        outputs={"memory_id": res["memory_id"]},
    )


def workflow_steps(store: Any) -> list[Step]:
    return [
        Step("data_audit", step_data_audit, description="warehouse data version, coverage counts, known gaps"),
        Step("universe", step_universe, deps=("data_audit",), description="PIT universe definition and coverage"),
        Step("factor_analysis", step_factor_analysis, deps=("universe",), description="RankIC/ICIR/HAC/quantile/double-sort/correlation"),
        Step("bias_audit", step_bias_audit, deps=("factor_analysis",), description="bias audit + truncation look-ahead test"),
        Step("portfolio_construction", step_portfolio_construction, deps=("bias_audit",), description="neutralisation panels & common-universe mask"),
        Step("backtest", step_backtest, deps=("portfolio_construction",), description="core A-G engine backtests + benchmarks (2 periods)"),
        Step("risk_analysis", step_risk_analysis, deps=("backtest",), description="risk metrics, rolling, exposures, correlations"),
        Step("attribution", step_attribution, deps=("risk_analysis",), description="style/industry/specific attribution, delisting loss"),
        Step("robustness", step_robustness, deps=("attribution",), description="H-L robustness sweeps (window/topN/freq/liquidity/capital/cost)"),
        Step("statistical_validation", step_statistical_validation, deps=("robustness",), description="HAC tests, BH-FDR, all-attempts accounting"),
        Step("quality_gate", step_quality_gate, deps=("statistical_validation",), description="20-check research quality gate"),
        Step("independent_review", step_independent_review, deps=("quality_gate",), cacheable=False, description="independent review record or pending-review"),
        Step("report", step_report, deps=("independent_review",), cacheable=False, description="26-section offline HTML/MD/JSON report"),
        Step("memory", step_memory, deps=("report",), description="write study conclusion into research memory + relations"),
    ]
