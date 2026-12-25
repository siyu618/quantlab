"""Lightweight Python helpers behind single-factor CLI commands."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from typing import Any

import polars as pl

from quantlab.factors.base import get_default_registry, resolve_definition
from quantlab.factors.cache import FactorStore
from quantlab.factors.compute_engine import compute_factor_panel_ex
from quantlab.factors.preprocessing import PreprocessConfig
from quantlab.research.diagnostics import FactorAnalysisConfig, run_factor_analysis
from quantlab.research.forward_returns import ForwardReturnCalculator, ForwardReturnConfig
from quantlab.research.panel import load_research_panel
from quantlab.storage.store import DataStore

ALL_BUILTIN_FACTORS = [
    "reversal_5",
    "reversal_10",
    "reversal_20",
    "reversal_60",
    "momentum_5",
    "momentum_20",
    "momentum_60",
    "momentum_120",
    "momentum_250",
    "momentum_12_1",
    "volatility_5",
    "volatility_20",
    "volatility_60",
    "downside_volatility_20",
    "upside_volatility_20",
    "amplitude_20",
    "max_drawdown_20",
    "max_drawdown_60",
    "volume_ratio_5",
    "volume_ratio_20",
    "volume_volatility_20",
    "amount_mean_5",
    "amount_mean_20",
    "amount_mean_60",
    "amihud_20",
    "zero_volume_ratio_20",
    "price_volume_corr_20",
    "return_volume_corr_20",
    "price_amount_corr_20",
    "close_location_value",
    "overnight_return",
    "intraday_return",
    "rsi_14",
    "ma_bias_5",
    "ma_bias_20",
    "ma_bias_60",
    "bollinger_position_20",
    "atr_14",
    "high_low_range_20",
]


def quick_analysis(
    store: DataStore,
    factor: str,
    *,
    start: dt.date,
    end: dt.date,
    horizon: int = 5,
    window_mode: str = "valid_observations",
    window: int | None = None,
    min_observations: int | None = None,
    max_calendar_span: int | None = None,
    preprocess: PreprocessConfig | None = None,
    sample: str = "complete_case",
    return_mode: str = "close_to_close",
    quantiles: int = 10,
    quantile_group_sets: tuple[int, ...] = (5, 10),
    quantile_horizons: tuple[int, ...] | None = None,
    extreme_horizons: tuple[int, ...] | None = None,
    decay_horizons: tuple[int, ...] = (1, 2, 3, 5, 10, 20, 40, 60),
    include_extreme: bool = True,
    include_stability: bool = True,
    include_turnover: bool = True,
    include_quantile_median: bool = True,
    include_forward_sample_comparison: bool = True,
    include_turnover_compare: bool = True,
    top_n: int = 30,
    min_obs: int = 20,
    bootstrap: int = 0,
    warmup_calendar_days: int = 420,
    markets: tuple[str, ...] = ("SH", "SZ"),
    boards: tuple[str, ...] = (),
    symbols: list[str] | None = None,
    benchmark_symbol: str = "000905",
    delisted_haircut: float = 0.0,
    random_seed: int = 20260101,
) -> tuple[FactorAnalysisConfig, Any]:
    panel = load_research_panel(
        store,
        start_date=start,
        end_date=end,
        warmup_calendar_days=warmup_calendar_days,
        markets=markets,
        boards=boards,
        symbols=symbols,
        benchmark_symbol=benchmark_symbol,
    )
    max_h = max([horizon, *decay_horizons, *(extreme_horizons or (horizon,)), *(quantile_horizons or (horizon,))])
    calc = ForwardReturnCalculator(
        panel, ForwardReturnConfig(horizons=tuple(range(1, max_h + 1)), delisted_haircut=delisted_haircut)
    )
    acfg = FactorAnalysisConfig(
        factor=factor,
        window_mode=window_mode,
        window=window,
        min_observations=min_observations,
        max_calendar_span=max_calendar_span,
        preprocess=preprocess or PreprocessConfig(),
        primary_horizon=horizon,
        decay_horizons=tuple(sorted(set(decay_horizons) | {horizon})),
        quantile_horizons=quantile_horizons if quantile_horizons is not None else (horizon,),
        extreme_horizons=extreme_horizons if extreme_horizons is not None else (horizon,),
        quantiles=quantiles,
        quantile_group_sets=quantile_group_sets,
        sample=sample,
        return_mode=return_mode,
        min_obs=min_obs,
        top_n=top_n,
        include_extreme=include_extreme,
        include_stability=include_stability,
        include_turnover=include_turnover,
        include_quantile_median=include_quantile_median,
        include_forward_sample_comparison=include_forward_sample_comparison,
        include_turnover_compare=include_turnover_compare,
        bootstrap=bootstrap,
        random_seed=random_seed,
    )
    res = run_factor_analysis(panel, calc, acfg)
    return acfg, res


def compute_all_factors(
    store: DataStore,
    *,
    start: dt.date,
    end: dt.date,
    factors: list[str] | None = None,
    window_mode: str = "valid_observations",
    warmup_calendar_days: int = 420,
    markets: tuple[str, ...] = ("SH", "SZ"),
    boards: tuple[str, ...] = (),
    use_cache: bool = True,
    window: int | None = None,
    min_observations: int | None = None,
    max_calendar_span: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compute and cache raw factor panels for a list of factors (batch)."""
    t_all = time.perf_counter()
    panel = load_research_panel(
        store,
        start_date=start,
        end_date=end,
        warmup_calendar_days=warmup_calendar_days,
        markets=markets,
        boards=boards,
    )
    factor_store = FactorStore(store.settings.artifacts_dir)
    universe_blob = json.dumps(
        {"markets": list(markets), "boards": list(boards), "warmup_calendar_days": warmup_calendar_days},
        sort_keys=True,
    )
    universe_hash = "uh_" + hashlib.sha256(universe_blob.encode("utf-8")).hexdigest()[:12]
    names = factors or ALL_BUILTIN_FACTORS
    window_dates = set(panel.window_dates)
    rows: list[dict[str, Any]] = []
    for fid in names:
        t = time.perf_counter()
        defn = resolve_definition(
            get_default_registry().get(fid), window=window, min_observations=min_observations
        )
        acfg = FactorAnalysisConfig(
            factor=fid, window_mode=window_mode, window=window,
            min_observations=min_observations, max_calendar_span=max_calendar_span,
        )
        wcfg = acfg.effective_window_config(defn)
        deps = sorted(set(defn.required_fields) | set(defn.dependency))
        cache_hit = False
        rec = None
        if use_cache:
            frame, rec = factor_store.load_covering(
                layer="raw", factor_id=defn.factor_id,
                implementation_hash=defn.implementation_hash, parameters=defn.params_dict(),
                window_config=wcfg.to_dict(), data_version=panel.data_version,
                start=start, end=end, universe_hash=universe_hash,
                dependencies=deps,
            )
            cache_hit = frame is not None
        if rec is None:
            full = compute_factor_panel_ex(panel.bars, defn, window_config=wcfg, calendar=panel.calendar)
            frame = full.filter(pl.col("date").is_in(list(window_dates)))
            if use_cache:
                rec = factor_store.save(
                    frame, layer="raw", factor_id=defn.factor_id,
                    implementation_hash=defn.implementation_hash, parameters=defn.params_dict(),
                    window_config=wcfg.to_dict(), data_version=panel.data_version,
                    start=start, end=end, universe_hash=universe_hash, dependencies=deps,
                    factor_version=defn.version,
                )
        elapsed = round(time.perf_counter() - t, 4)
        rows.append(
            {
                "factor_id": fid,
                "rows": int(frame.height),
                "symbols": int(frame["symbol"].n_unique()) if frame.height else 0,
                "min_date": str(frame["date"].min()) if frame.height else None,
                "max_date": str(frame["date"].max()) if frame.height else None,
                "stale_rows": int(frame["stale_flag"].sum()) if "stale_flag" in frame.columns else 0,
                "cache_hit": bool(cache_hit),
                "elapsed_seconds": elapsed,
                "cache_path": rec["path"] if rec else None,
                "implementation_hash": defn.implementation_hash,
                "window_mode": wcfg.window_mode,
            }
        )
    info = {
        "data_version": panel.data_version,
        "n_factors": len(rows),
        "total_elapsed_seconds": round(time.perf_counter() - t_all, 4),
        "window_mode": window_mode,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "panel": panel.metadata(),
    }
    return rows, info
