"""Phase 3.5 multi-factor / ML / walk-forward pipeline helpers.

Builds the weekly alpha dataset from the cached factor panels, computes
strictly training-window factor selections shared across models, caches PIT
risk exposures and runs stitched score panels through the shared portfolio
engine (one continuous backtest over all test windows, preserving cash and
holdings across window boundaries).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.alpha.base import AlphaDataset, FactorSelectorConfig, FactorSelectorResult
from quantlab.alpha.selection import FactorSelector
from quantlab.alpha.weighting import _rank01
from quantlab.data.remediation import load_overlay
from quantlab.experiments.low_liquidity_research import execution_aware_forward_returns
from quantlab.experiments.phase33 import _base
from quantlab.experiments.phase35_common import (
    ART,
    EXP_DIR,
    OVERLAY_PATH,
    clean,
    summarize_backtest,
    write_json,
)
from quantlab.portfolio.config import PortfolioConfig
from quantlab.storage.store import DataStore
from quantlab.validation.purged_split import WalkForwardSplit, make_walk_forward_splits
from quantlab.validation.walk_forward import split_indices_for_dataset

RESEARCH_DIR = ART / "research" / "phase3_5"
CACHE_DIR = RESEARCH_DIR / "factor_cache"
RISK_CACHE = RESEARCH_DIR / "risk_cache"
WF_DIR = EXP_DIR / "matrix" / "walkforward"
SCORE_DIR = RESEARCH_DIR / "wf_scores"

DEFAULT_SELECTION = FactorSelectorConfig(
    min_coverage=0.60,
    min_abs_rank_ic=0.005,
    min_abs_icir=0.0,
    min_abs_t=1.5,
    fdr_alpha=0.10,
    max_corr=0.80,
    max_per_family=1,
    min_obs_dates=30,
    min_names_per_date=50,
    dedupe_same_base=True,
    incremental_ic_min=0.0,
    corr_max_dates=24,
    horizon=5,
)


def load_panel_for_phase35(store: DataStore, *, progress: Any = None):
    from quantlab.experiments.low_liquidity_research import load_research_panel

    overlay = load_overlay(OVERLAY_PATH)
    if overlay.height == 0:
        overlay = None
    return load_research_panel(
        store,
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        warmup_calendar_days=400,
        label_buffer_days=40,
        float_shares_overlay=overlay,
        progress=progress,
    )


def candidate_factors_from_screening() -> list[str]:
    scr = RESEARCH_DIR / "factor_screening.json"
    cached = sorted(p.stem for p in CACHE_DIR.glob("*.npy") if p.stem != "symbols")
    if not scr.exists():
        return cached
    data = json.loads(scr.read_text(encoding="utf-8"))
    metrics = data.get("factor_metrics") or {}
    out: list[str] = []
    for f in cached:
        m = metrics.get(f) or {}
        if m.get("compute_error"):
            continue
        if m.get("data_availability") not in (None, "available"):
            continue
        if m.get("eligible_for_formal_alpha") is False:
            continue
        if "invalid" in str(m.get("status") or ""):
            continue
        out.append(f)
    return sorted(out)


def build_alpha_dataset(
    panel: Any,
    candidates: list[str],
    *,
    horizon: int = 5,
    extra_features: dict[str, np.ndarray] | None = None,
) -> AlphaDataset:
    idx_path = CACHE_DIR / "index.json"
    if not idx_path.exists():
        raise RuntimeError("factor cache index missing; run scripts/phase35_run_screening.py first")
    index = json.loads(idx_path.read_text(encoding="utf-8"))
    symbols = list(np.load(CACHE_DIR / "symbols.npy", allow_pickle=True).tolist())
    if symbols != list(panel.symbols):
        raise RuntimeError("factor cache symbols do not match panel symbols")
    dates = [dt.date.fromisoformat(d) for d in index["dates"]]
    rows = np.asarray(index["rows"], dtype=np.int64)
    features: dict[str, np.ndarray] = {}
    for f in candidates:
        p = CACHE_DIR / f"{f}.npy"
        if not p.exists():
            continue
        arr = np.load(p).astype(np.float32)
        if arr.shape != (len(dates), len(symbols)):
            raise RuntimeError(f"factor cache shape mismatch for {f}: {arr.shape}")
        features[f] = arr
    if extra_features:
        for k, v in extra_features.items():
            if v.shape == (len(dates), len(symbols)):
                features[k] = v.astype(np.float32)
    # forward returns cache
    fwd_path = CACHE_DIR / f"weekly_fwd_h{horizon}.npy"
    if fwd_path.exists():
        fwd = np.load(fwd_path).astype(np.float32)
        if fwd.shape != (len(dates), len(symbols)):
            fwd = None
    else:
        fwd = None
    if fwd is None:
        full = execution_aware_forward_returns(panel, horizon)
        fwd = full[rows].astype(np.float32)
        np.save(fwd_path, fwd)
    elig = panel.eligibility(st_source="legacy")[rows].astype(bool)
    return AlphaDataset(
        dates=dates,
        symbols=symbols,
        features=features,
        eligible=elig,
        forward_return=fwd,
        rows=rows,
        horizon=horizon,
        meta={
            "source": "Phase 3.5 weekly factor cache + PIT eligibility",
            "horizon": horizon,
            "candidate_factors": list(candidates),
            "n_dates": len(dates),
            "n_symbols": len(symbols),
        },
    )


def precompute_weekly_ic(dataset: AlphaDataset, candidates: list[str], *, force: bool = False) -> dict[str, list[list[float]]]:
    cache_path = CACHE_DIR / f"weekly_ic_h{dataset.horizon}.json"
    files = sorted(CACHE_DIR.glob("*.npy"))
    mtime = max((p.stat().st_mtime for p in files), default=0.0)
    if cache_path.exists() and not force and cache_path.stat().st_mtime >= mtime:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        return {k: [[int(i), float(v)] for i, v in vals] for k, vals in raw.items()}
    out: dict[str, list[list[float]]] = {}
    n_d = dataset.n_dates
    n_s = dataset.n_syms
    fwd = dataset.forward_return
    elig = dataset.eligible
    # precompute forward ranks per date
    y_ranks = np.full((n_d, n_s), np.nan, dtype=np.float32)
    for i in range(n_d):
        ok = elig[i] & np.isfinite(fwd[i])
        if ok.sum() >= 30:
            y_ranks[i, ok] = _rank01(fwd[i][ok].astype(np.float64))
    t0 = time.time()
    for fi, f in enumerate(candidates):
        mat = dataset.features.get(f)
        if mat is None:
            out[f] = []
            continue
        vals: list[list[float]] = []
        for i in range(n_d):
            ok = elig[i] & np.isfinite(mat[i]) & np.isfinite(fwd[i])
            if ok.sum() < 30:
                continue
            a = _rank01(mat[i][ok].astype(np.float64))
            b = y_ranks[i, ok].astype(np.float64)
            if np.std(a) <= 0 or np.std(b) <= 0:
                continue
            c = float(np.corrcoef(a, b)[0, 1])
            if math.isfinite(c):
                vals.append([i, c])
        out[f] = vals
        if (fi + 1) % 10 == 0 or fi + 1 == len(candidates):
            print(f"[ic-precompute] {fi+1}/{len(candidates)} {f} ({time.time()-t0:.1f}s)", flush=True)
    tmp = cache_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    tmp.replace(cache_path)
    return {k: [[int(i), float(v)] for i, v in vals] for k, vals in out.items()}


def make_splits(
    panel: Any,
    *,
    mode: str = "rolling",
    train_years: float = 3.0,
    valid_months: int = 6,
    test_months: int = 6,
    step_months: int | None = None,
    horizon: int = 5,
    embargo_days: int = 5,
) -> list[WalkForwardSplit]:
    return make_walk_forward_splits(
        panel.calendar,
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        mode=mode,
        train_years=train_years,
        valid_months=valid_months,
        test_months=test_months,
        step_months=step_months,
        horizon=horizon,
        embargo_days=embargo_days,
        purge=True,
        nested=(mode == "nested"),
    )


def build_selection_cache(
    dataset: AlphaDataset,
    panel: Any,
    candidates: list[str],
    ic_precomputed: dict[str, list[list[float]]],
    *,
    splits: list[WalkForwardSplit] | None = None,
    config: FactorSelectorConfig | None = None,
    min_factors: int = 3,
    max_factors: int = 12,
    out_path: Path | str | None = None,
) -> tuple[dict[int, FactorSelectorResult], dict[str, Any]]:
    """Compute factor selection once per walk-forward window (training only)."""
    cfg = config or DEFAULT_SELECTION
    if splits is None:
        splits = make_splits(panel, horizon=dataset.horizon)
    selector = FactorSelector()
    ic_map = {
        f: [(int(i), float(v)) for i, v in vals] for f, vals in ic_precomputed.items()
    }
    cache: dict[int, FactorSelectorResult] = {}
    window_info: list[dict[str, Any]] = []
    t0 = time.time()
    for sp in splits:
        train_idx, valid_idx, test_idx = split_indices_for_dataset(sp, dataset, panel.calendar)
        key = int(sp.window_id)
        if len(train_idx) == 0:
            continue
        res = selector.select(
            dataset,
            candidates,
            train_idx,
            FactorSelectorConfig(**cfg.to_dict()),
            label_cutoff_row=sp.label_cutoff_row,
            ic_series_precomputed=ic_map,
        )
        selected = list(res.selected)
        if len(selected) < min(min_factors, len(candidates)):
            ranked = sorted(
                candidates,
                key=lambda f: -abs(
                    float(
                        ((res.diagnostics.get("metrics", {}).get(f, {}) or {}).get("icir"))
                        or 0.0
                    )
                ),
            )
            for f in ranked:
                if f not in selected:
                    selected.append(f)
                if len(selected) >= min(min_factors, len(candidates)):
                    break
        selected = selected[:max_factors]
        res.selected = selected
        res.directions = {f: int(res.directions.get(f, 1)) for f in selected}
        cache[key] = res
        window_info.append(
            {
                "window_id": key,
                "train_start": str(sp.train_start),
                "train_end": str(sp.train_end),
                "valid_start": str(sp.valid_start) if sp.valid_start else None,
                "valid_end": str(sp.valid_end) if sp.valid_end else None,
                "test_start": str(sp.test_start),
                "test_end": str(sp.test_end),
                "label_cutoff_row": sp.label_cutoff_row,
                "n_train_dates": int(len(train_idx)),
                "n_valid_dates": int(len(valid_idx)),
                "n_test_dates": int(len(test_idx)),
                "selected": selected,
                "directions": res.directions,
                "n_candidates": len(candidates),
                "diagnostics": {
                    "n_eligible_pass": res.diagnostics.get("n_eligible_pass"),
                    "high_corr_pairs": res.diagnostics.get("high_corr_pairs"),
                    "opposite_equivalent_pairs": res.diagnostics.get("opposite_equivalent_pairs"),
                    "same_formula_different_window": res.diagnostics.get(
                        "same_formula_different_window"
                    ),
                    "cluster_count": len(res.clusters),
                    "clusters": res.clusters,
                    "factor_families": res.diagnostics.get("factor_families"),
                    "vif_selected": res.diagnostics.get("vif_selected"),
                    "rejected_counts": {
                        k: len(v) for k, v in (res.rejected or {}).items()
                    },
                },
            }
        )
        print(
            f"[selection] window {key} {sp.test_start}..{sp.test_end}: "
            f"selected {len(selected)} {selected[:6]} ({time.time()-t0:.1f}s)",
            flush=True,
        )
    summary = {
        "n_windows": len(window_info),
        "windows": window_info,
        "config": cfg.to_dict(),
        "min_factors": min_factors,
        "max_factors": max_factors,
        "candidates": candidates,
        "elapsed_seconds": round(time.time() - t0, 2),
        "note": "Selection uses only training-window factor ranks and forward labels realized by label_cutoff_row (purged/embargoed).",
    }
    if out_path is not None:
        write_json(out_path, clean(summary))
    return cache, summary


def selection_callback(cache: dict[int, FactorSelectorResult], splits: list[WalkForwardSplit]):
    """Map WalkForwardTrainer's (train_idx, cutoff) to cached window selection."""
    by_cutoff = {int(sp.label_cutoff_row): cache.get(int(sp.window_id)) for sp in splits if int(sp.window_id) in cache}

    def cb(dataset, train_idx, valid_idx, cutoff):
        res = by_cutoff.get(int(cutoff))
        if res is None:
            raise RuntimeError(f"missing cached selection for cutoff {cutoff}")
        return res

    return cb


def compute_risk_features(
    panel: Any,
    dates: list[dt.date],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Compute & cache PIT weekly risk exposures and market-state features."""
    from quantlab.risk.base import RiskModelSpec
    from quantlab.risk.exposures import compute_exposures

    RISK_CACHE.mkdir(parents=True, exist_ok=True)
    meta_path = RISK_CACHE / "meta.json"
    style_path = RISK_CACHE / "style.npy"
    ind_path = RISK_CACHE / "industry.npy"
    if style_path.exists() and ind_path.exists() and meta_path.exists() and not force:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("dates") == [str(d) for d in dates]:
            style = np.load(style_path)
            industry = np.load(ind_path)
            return {
                "style": style,
                "industry": industry,
                "style_names": tuple(meta["style_names"]),
                "industry_names": tuple(meta["industry_names"]),
                "meta": meta,
                "exposure_panel_args": meta,
            }
    t0 = time.time()
    spec = RiskModelSpec()
    ep = compute_exposures(panel, dates, spec=spec)
    np.save(style_path, ep.style)
    np.save(ind_path, ep.industry)
    meta = {
        "dates": [str(d) for d in dates],
        "symbols": list(ep.symbols),
        "style_names": list(ep.style_names),
        "industry_names": list(ep.industry_names),
        "industry_labels": ep.industry_labels,
        "missing_rates": ep.missing_rates,
        "meta": ep.meta,
        "elapsed_seconds": round(time.time() - t0, 2),
        "note": "PIT weekly style/industry exposures; industry_csrc snapshots begin 2019 (earlier unknown=dummies 0).",
    }
    write_json(meta_path, clean(meta))
    return {
        "style": ep.style,
        "industry": ep.industry,
        "style_names": ep.style_names,
        "industry_names": ep.industry_names,
        "meta": meta,
    }


def market_state_features(panel: Any, rows: np.ndarray, n_syms: int) -> dict[str, np.ndarray]:
    """Historically known EW market trailing 20-day return and volatility."""
    adj = panel.adj_close.astype(np.float64)
    ret = np.full_like(adj, np.nan)
    ret[1:] = np.where(
        np.isfinite(adj[:-1]) & np.isfinite(adj[1:]) & (adj[:-1] > 0) & (adj[1:] > 0),
        adj[1:] / adj[:-1] - 1.0,
        np.nan,
    )
    mkt = np.zeros(panel.n_days, dtype=np.float64)
    for t in range(panel.n_days):
        ok = np.isfinite(ret[t])
        mkt[t] = float(ret[t][ok].mean()) if ok.sum() >= 10 else 0.0
    n_d = len(rows)
    mr = np.zeros((n_d, n_syms), dtype=np.float32)
    mv = np.zeros((n_d, n_syms), dtype=np.float32)
    for j, r in enumerate(rows):
        r = int(r)
        lo = max(0, r - 20 + 1)
        win = mkt[lo : r + 1]
        if len(win) >= 2:
            mr[j, :] = float(np.sum(win))
            mv[j, :] = float(np.std(win, ddof=1) * math.sqrt(252.0))
    return {"mkt_ret_20": mr, "mkt_vol_20": mv}


def engine_config_for_scores(
    exp: dict[str, Any],
    *,
    start_date: dt.date,
    end_date: dt.date = dt.date(2025, 12, 31),
    top_n: int = 30,
) -> PortfolioConfig:
    cfg = _base(
        exp,
        strategy="single_factor_top",
        factor="reversal_20",
        top_n=int(top_n),
        start_date=start_date,
        end_date=end_date,
    )
    return cfg


def run_scores_backtest(
    ctx: Any,
    exp: dict[str, Any],
    scores_panel: pl.DataFrame,
    *,
    run_id: str,
    group: str,
    label: str,
    first_signal_date: dt.date,
    next_trading_day: dt.date,
    end_date: dt.date = dt.date(2025, 12, 31),
    extra: dict[str, Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    RUNS = EXP_DIR / "matrix" / "runs"
    NAV = EXP_DIR / "matrix" / "nav"
    RUNS.mkdir(parents=True, exist_ok=True)
    NAV.mkdir(parents=True, exist_ok=True)
    rec_path = RUNS / f"{run_id}.json"
    if rec_path.exists() and not force:
        return json.loads(rec_path.read_text(encoding="utf-8"))
    cfg = engine_config_for_scores(exp, start_date=next_trading_day, end_date=end_date)
    t0 = time.time()
    res = ctx.run_backtest(
        cfg,
        factor_window_mode="trading_days",
        factor_max_calendar_span=None,
        factor_override_panel=scores_panel,
    )
    rec = summarize_backtest(
        run_id,
        group,
        label,
        res,
        nav_dir=NAV,
        extra={
            "config_hash": cfg.config_hash(),
            "first_signal_date": str(first_signal_date),
            "backtest_start_date": str(next_trading_day),
            "backtest_end_date": str(end_date),
            **(extra or {}),
        },
    )
    rec["elapsed_seconds_run"] = round(time.time() - t0, 2)
    write_json(rec_path, clean(rec))
    return rec


def score_panel_from_result(dataset: AlphaDataset, res: dict[str, Any]):
    from quantlab.alpha.prediction import scores_to_factor_panel

    return scores_to_factor_panel(dataset, res["scores"], res["date_indices"])


def risk_forecast_panel_from_cache(panel: Any, dates: list[dt.date], cache: dict[str, Any]):
    from quantlab.risk.exposures import ExposurePanel

    ep = ExposurePanel(
        dates=list(dates),
        symbols=list(panel.symbols),
        style_names=tuple(cache["style_names"]),
        style=cache["style"].astype(np.float32),
        industry_names=tuple(cache["industry_names"]),
        industry=cache["industry"].astype(np.float32),
        industry_labels=cache.get("meta", {}).get("industry_labels", {}),
        missing_rates=cache.get("meta", {}).get("missing_rates", {}),
        meta=cache.get("meta", {}).get("meta", {}),
    )
    return ep


def load_cached_alpha_dataset(
    candidates: list[str] | None = None,
    *,
    horizon: int = 5,
    include_risk_features: bool = False,
) -> AlphaDataset:
    """Load the weekly alpha dataset purely from cache (no warehouse reload)."""
    idx_path = CACHE_DIR / "index.json"
    if not idx_path.exists():
        raise RuntimeError("factor cache missing; run Part 1 screening first")
    index = json.loads(idx_path.read_text(encoding="utf-8"))
    symbols = list(np.load(CACHE_DIR / "symbols.npy", allow_pickle=True).tolist())
    dates = [dt.date.fromisoformat(d) for d in index["dates"]]
    rows = np.asarray(index["rows"], dtype=np.int64)
    cands = candidates or candidate_factors_from_screening()
    features: dict[str, np.ndarray] = {}
    for f in cands:
        p = CACHE_DIR / f"{f}.npy"
        if p.exists():
            features[f] = np.load(p).astype(np.float32)
    fwd_p = CACHE_DIR / f"weekly_fwd_h{horizon}.npy"
    if not fwd_p.exists():
        raise RuntimeError(f"weekly forward return cache h={horizon} missing")
    fwd = np.load(fwd_p).astype(np.float32)
    elig_p = RISK_CACHE / "dataset_eligible.npy"
    if elig_p.exists():
        elig = np.load(elig_p).astype(bool)
    else:
        raise RuntimeError("dataset eligibility cache missing; run group C/D once")
    extra_names: list[str] = []
    if include_risk_features:
        meta_p = RISK_CACHE / "meta.json"
        if meta_p.exists() and (RISK_CACHE / "style.npy").exists():
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            style = np.load(RISK_CACHE / "style.npy")
            for i, s in enumerate(meta.get("style_names") or []):
                name = f"risk_{s}"
                features[name] = style[:, :, i].astype(np.float32)
                extra_names.append(name)
        mkt_p = RISK_CACHE / "mkt_state.npz"
        if mkt_p.exists():
            m = np.load(mkt_p, allow_pickle=True)
            for k in ("mkt_ret_20", "mkt_vol_20"):
                if k in m.files:
                    features[k] = m[k].astype(np.float32)
                    extra_names.append(k)
    return AlphaDataset(
        dates=dates,
        symbols=symbols,
        features=features,
        eligible=elig,
        forward_return=fwd,
        rows=rows,
        horizon=horizon,
        meta={"source": "cached_weekly_panel", "extra_features": extra_names},
    )
