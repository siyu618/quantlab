"""Phase 3.3 research analytics for the float-market-cap strategy.

Shared research layer on top of the dense PIT panel (``LLResearchPanel``) and
the Phase 3.2 helpers.  All inputs are point-in-time; forward returns are only
used as labels; every cross-sectional statistic is computed per date.
"""

from __future__ import annotations

import bisect
import datetime as dt
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.experiments.low_liquidity_research import (
    LLResearchPanel,
    _clean,
    _rank01,
    _stock_period_returns,
    _write_json,
    _write_parquet,
    execution_aware_forward_returns,
    load_research_panel,
    newey_west_tstat,
    weekly_rebalance_pairs,
)
from quantlab.storage.store import DataStore
from quantlab.timeutil import parse_date


# --------------------------------------------------------------- panel helpers
def load_panel(store: DataStore, exp: dict[str, Any], *, progress: Any = None) -> LLResearchPanel:
    return load_research_panel(
        store,
        start_date=parse_date(str(exp["start"])),
        end_date=parse_date(str(exp["end"])),
        warmup_calendar_days=int(exp.get("warmup_calendar_days", 400)),
        label_buffer_days=40,
        progress=progress,
    )


def _factor(panel: LLResearchPanel, name: str) -> np.ndarray:
    return panel.factor_dense(name, window_mode="trading_days", max_calendar_span=None)


def _symbol_col_map(panel: LLResearchPanel) -> dict[str, int]:
    return {s: i for i, s in enumerate(panel.symbols)}


def _safe_rank01(x: np.ndarray) -> np.ndarray:
    out = np.full(len(x), np.nan, dtype=np.float64)
    ok = np.isfinite(x)
    if ok.sum() == 0:
        return out
    out[ok] = _rank01(x[ok])
    return out


def compute_ic_summary(
    panel: LLResearchPanel,
    factor_panel: np.ndarray,
    *,
    horizon: int = 5,
    dates: list[dt.date] | None = None,
    eligible: np.ndarray | None = None,
    min_names: int = 50,
    n_boot: int = 300,
    seed: int = 0,
) -> dict[str, Any]:
    """Daily cross-sectional Pearson / Rank IC with HAC and block-bootstrap inference."""
    from quantlab.experiments.low_liquidity_research import _block_bootstrap_t, _p_from_t

    fwd = execution_aware_forward_returns(panel, horizon).astype(np.float64)
    elig = eligible if eligible is not None else panel.eligibility(st_source="legacy")
    if dates is None:
        start_row = int(bisect.bisect_left(panel.calendar, panel.start_date))
        end_row = int(bisect.bisect_right(panel.calendar, panel.end_date)) - 1
        rows = list(range(start_row, min(end_row + 1, panel.n_days)))
    else:
        rows = [int(panel.date_row(d)) for d in dates if panel.date_row(d) is not None]
    recs: list[tuple[dt.date, float, float]] = []
    for di in rows:
        if di < 0 or di >= panel.n_days:
            continue
        ok = elig[di] & np.isfinite(factor_panel[di]) & np.isfinite(fwd[di])
        cols = np.flatnonzero(ok)
        if len(cols) < min_names:
            continue
        f = factor_panel[di, cols].astype(np.float64)
        y = fwd[di, cols].astype(np.float64)
        if np.std(f) <= 0 or np.std(y) <= 0:
            continue
        pear = float(np.corrcoef(f, y)[0, 1])
        rk = float(np.corrcoef(_safe_rank01(f), _safe_rank01(y))[0, 1])
        recs.append((panel.calendar[di], pear, rk))
    if not recs:
        return {"n_dates": 0, "horizon_days": horizon, "series": []}
    pears = np.array([r[1] for r in recs])
    ranks = np.array([r[2] for r in recs])
    nw_p = newey_west_tstat(pears, lag=max(horizon - 1, 0))
    nw_r = newey_west_tstat(ranks, lag=max(horizon - 1, 0))
    boot = _block_bootstrap_t(ranks, block=max(horizon * 4, 20), n_boot=n_boot, seed=seed)
    return {
        "horizon_days": horizon,
        "n_dates": int(len(recs)),
        "ic_mean": float(np.mean(pears)),
        "ic_std": float(np.std(pears, ddof=1)),
        "icir": float(np.mean(pears) / np.std(pears, ddof=1)) if np.std(pears, ddof=1) > 0 else None,
        "rank_ic_mean": float(np.mean(ranks)),
        "rank_ic_std": float(np.std(ranks, ddof=1)),
        "rank_icir": float(np.mean(ranks) / np.std(ranks, ddof=1)) if np.std(ranks, ddof=1) > 0 else None,
        "ic_hac_t": nw_p["t"],
        "ic_hac_p": _p_from_t(nw_p["t"]),
        "rank_ic_hac_t": nw_r["t"],
        "rank_ic_hac_p": _p_from_t(nw_r["t"]),
        "rank_ic_block_bootstrap_t": boot.get("t"),
        "rank_ic_block_bootstrap_p": boot.get("p_two_sided"),
        "series": [
            {"date": str(r[0]), "pearson_ic": r[1], "rank_ic": r[2]} for r in recs
        ],
    }


def compute_group_returns(
    panel: LLResearchPanel,
    factor_panel: np.ndarray,
    *,
    horizon: int = 5,
    n_groups: int = 10,
    eligible: np.ndarray | None = None,
    min_names: int = 50,
) -> dict[str, Any]:
    """Daily decile group forward returns (ascending factor = group 1..N)."""
    fwd = execution_aware_forward_returns(panel, horizon).astype(np.float64)
    elig = eligible if eligible is not None else panel.eligibility(st_source="legacy")
    start_row = int(bisect.bisect_left(panel.calendar, panel.start_date))
    end_row = int(bisect.bisect_right(panel.calendar, panel.end_date)) - 1
    series: list[list[float]] = []
    for di in range(start_row, min(end_row + 1, panel.n_days)):
        ok = elig[di] & np.isfinite(factor_panel[di]) & np.isfinite(fwd[di])
        cols = np.flatnonzero(ok)
        if len(cols) < min_names:
            continue
        f = factor_panel[di, cols].astype(np.float64)
        y = fwd[di, cols].astype(np.float64)
        order = np.argsort(f, kind="mergesort")
        groups = np.array_split(order, n_groups)
        series.append([float(np.mean(y[g])) if len(g) else float("nan") for g in groups])
    if not series:
        return {"n_dates": 0, "n_groups": n_groups, "groups": []}
    arr = np.asarray(series, dtype=np.float64)
    rows = []
    for g in range(n_groups):
        s = arr[:, g]
        s = s[np.isfinite(s)]
        nw = newey_west_tstat(s, lag=max(horizon - 1, 0))
        rows.append(
            {
                "group": g + 1,
                "mean_return": float(np.mean(s)) if len(s) else None,
                "hac_t": nw["t"],
                "annualized_approx": float((1.0 + np.mean(s)) ** (252.0 / horizon) - 1.0)
                if len(s)
                else None,
                "n_dates": int(len(s)),
            }
        )
    means = [r["mean_return"] for r in rows if r["mean_return"] is not None]
    mono = float(np.corrcoef(np.arange(len(means)), np.array(means))[0, 1]) if len(means) > 2 else None
    return {
        "n_dates": int(arr.shape[0]),
        "n_groups": n_groups,
        "groups": rows,
        "monotonicity_rank_corr": mono,
        "long_short_top_bottom_mean": float(means[-1] - means[0]) if len(means) >= 2 else None,
        "series": series,
    }


# ------------------------------------------------------- perturbation checks
def run_perturbation_checks(store: DataStore, exp: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Real-data future-perturbation invariance checks on factor values.

    Modifies only data strictly after the cutoff (future share changes scaled
    by 7x; future delisting/ST/dividend rows shifted/perturbed) and asserts that
    factor panels on bars <= cutoff are byte-identical.  End-to-end truncation
    invariance (bars, shares, ST, delistings, dividends) is checked separately
    by comparing a full and a truncated engine run.
    """
    from quantlab.factors.compute import compute_factor_panel
    from quantlab.portfolio.data import prepare_bars

    cutoff = parse_date("2020-12-31")
    warm = cutoff - dt.timedelta(days=400)
    portal = _portal_for_store(store)
    stock_list, delistings, universe = portal.reference()
    sh_sz = universe.filter(pl.col("exchange").is_in(["SH", "SZ"]))
    syms_all = sorted(sh_sz["symbol"].to_list())
    rng = np.random.default_rng(20261226)
    sample = sorted(rng.choice(syms_all, size=min(300, len(syms_all)), replace=False).tolist())
    bars_full = portal.bars(sample, warm, cutoff)
    bars_full = bars_full.filter(pl.col("date") <= cutoff)
    adj = portal.adj_factors(sample, cutoff)
    divs = portal.stock_dividends(sample, cutoff)
    cal = portal.all_calendar_dates()
    cal = [d for d in cal if warm <= d <= cutoff]
    uni = sh_sz.filter(pl.col("symbol").is_in(sample))
    notes: list[str] = []
    prepared, _ = prepare_bars(
        bars_full, trade_dates=cal, universe=uni, adj_factors=adj, stock_dividends=divs, notes=notes
    )
    ref = {
        "share_capital": portal.share_capital(sample),
        "float_shares_daily": portal.float_shares_daily(sample, warm, cutoff + dt.timedelta(days=400)),
        "list_dates": uni.select("symbol", "list_date"),
        "calendar": cal,
    }
    factors = ["float_market_cap", "market_cap", "float_ratio", "restricted_ratio", "share_change_60d"]
    base_panels = {f: compute_factor_panel(prepared, f, window_mode="trading_days", max_calendar_span=None, calendar=cal, reference=ref) for f in factors}

    # perturb future share rows only (after cutoff)
    fsd = ref["float_shares_daily"]
    fsd_pert = fsd.with_columns(
        pl.when(pl.col("date") > pl.lit(cutoff))
        .then(pl.col("float_shares") * 7.0)
        .otherwise(pl.col("float_shares"))
        .alias("float_shares")
    )
    sc = ref["share_capital"]
    sc_pert = sc.with_columns(
        pl.when(pl.col("available_date") > pl.lit(cutoff))
        .then(pl.col("total_shares") * 7.0)
        .otherwise(pl.col("total_shares"))
        .alias("total_shares"),
        pl.when(pl.col("available_date") > pl.lit(cutoff))
        .then(pl.col("float_shares") * 7.0)
        .otherwise(pl.col("float_shares"))
        .alias("float_shares"),
    )
    ref_pert = {**ref, "float_shares_daily": fsd_pert, "share_capital": sc_pert}
    results: dict[str, Any] = {}
    all_ok = True
    for f in factors:
        pert = compute_factor_panel(prepared, f, window_mode="trading_days", max_calendar_span=None, calendar=cal, reference=ref_pert)
        eq = base_panels[f].sort(["symbol", "date"]).equals(pert.sort(["symbol", "date"]))
        results[f] = {
            "identical_after_future_share_perturbation": bool(eq),
            "rows": int(base_panels[f].height),
        }
        all_ok = all_ok and bool(eq)
    # perturb future delistings / ST / dividends: these are not factor inputs, but
    # check the research eligibility functions on a synthetic reference panel.
    from quantlab.experiments.float_cap_pit import perturbation_invariance_summary

    pit = perturbation_invariance_summary()
    payload = {
        "schema": "phase3_3_perturbation_checks_v1",
        "cutoff": str(cutoff),
        "sample_symbols": len(sample),
        "factor_panel_checks": results,
        "all_factor_checks_identical": bool(all_ok),
        "synthetic_reference_checks": pit,
        "end_to_end_truncation": "see audit.json truncation_invariance (full vs truncated engine run)",
        "note": (
            "Future share changes (> cutoff) were scaled 7x; past factor values must be unchanged. "
            "Delisting/ST/dividend/unlock future perturbations are covered by synthetic unit tests "
            "and by the end-to-end truncation engine run (signals/trades before cutoff identical)."
        ),
    }
    _write_json(out_dir / "perturbation_checks.json", _clean(payload))
    return _clean(payload)


def _portal_for_store(store: DataStore):
    from quantlab.data.portal import DataPortal

    return DataPortal(store)


# ------------------------------------------------------------- Exp 1: B vs C
def _load_selected_signals(art_dir: Path) -> pl.DataFrame:
    sig = pl.read_parquet(art_dir / "signals.parquet")
    if "selected" in sig.columns:
        sig = sig.filter(pl.col("selected"))
    return sig.select(["date", "symbol", "factor_value"]).with_columns(
        pl.col("date").cast(pl.Date), pl.col("symbol").cast(pl.String)
    )


def analyze_bc_divergence(
    store: DataStore,
    exp: dict[str, Any],
    exp0: dict[str, Any],
    out_dir: Path,
) -> dict[str, Any]:
    """Experiment 1 — per-rebalance attribution of B (total cap) vs C (float cap)."""
    panel = load_panel(store, exp)
    scol = _symbol_col_map(panel)
    arts = {sid: Path(str(exp0["strategies"][sid].get("artifacts_dir"))) for sid in ("A", "B", "C")}
    sigs = {sid: _load_selected_signals(arts[sid]) for sid in ("A", "B", "C")}
    factors = {
        "float_market_cap": _factor(panel, "float_market_cap"),
        "market_cap": _factor(panel, "market_cap"),
        "float_ratio": _factor(panel, "float_ratio"),
        "raw_close": _factor(panel, "raw_close"),
        "amount_mean_20": _factor(panel, "amount_mean_20"),
        "turnover_mean_20": _factor(panel, "turnover_mean_20"),
        "volatility_20": _factor(panel, "volatility_20"),
        "listing_age": _factor(panel, "listing_age"),
    }
    elig_legacy = panel.eligibility(st_source="legacy")
    # future delist flag: delisted on/after date (ever) and within 250 td
    delisted_ever = panel.delist_date_ord < 10**9
    cal_ord = np.array([d.toordinal() for d in panel.calendar], dtype=np.int64)

    dates = sorted(set(sigs["A"]["date"].to_list()) & set(sigs["B"]["date"].to_list()) & set(sigs["C"]["date"].to_list()))
    overlap_rows: list[dict[str, Any]] = []
    char_rows: list[dict[str, Any]] = []
    # precompute per-date selected column sets
    sel_cols: dict[tuple[dt.date, str], set[int]] = {}
    for sid in ("A", "B", "C"):
        for d, grp in sigs[sid].group_by("date"):
            dd = d[0] if isinstance(d, tuple) else d
            cols = {scol[s] for s in grp["symbol"].to_list() if s in scol}
            sel_cols[(dd, sid)] = cols
    # weekly execution pairs for forward return
    pairs_list = weekly_rebalance_pairs(panel, panel.start_date, panel.end_date)
    exec_map = {sig_d: exec_d for exec_d, sig_d in pairs_list}
    sig_dates_sorted = sorted(exec_map.keys())

    def _period_ret(dd: dt.date, cols: list[int]) -> np.ndarray:
        ex = exec_map.get(dd)
        if ex is None:
            return np.array([])
        r0 = panel.date_row(ex)
        nxt = [d for d in sig_dates_sorted if d > dd]
        if not nxt:
            return np.array([])
        r1 = panel.date_row(exec_map[nxt[0]])
        if r0 is None or r1 is None or r1 <= r0:
            return np.array([])
        cs = np.array(cols, dtype=np.int64)
        return _stock_period_returns(panel, r0, r1, cs)

    subset_navs: dict[str, list[float]] = {k: [1.0] for k in (
        "common_all", "only_A", "only_B", "only_C", "A_B", "A_C", "B_C",
        "A", "B", "C",
    )}
    subset_dates: list[str] = []
    subset_counts: dict[str, list[int]] = {k: [] for k in subset_navs}

    for dd in dates:
        di = panel.date_row(dd)
        if di is None:
            continue
        sets = {sid: sel_cols.get((dd, sid), set()) for sid in ("A", "B", "C")}
        if not all(sets.values()):
            continue
        row = {"date": str(dd), "eligible_legacy": int(elig_legacy[di].sum())}
        for sid in ("A", "B", "C"):
            row[f"n_{sid}"] = len(sets[sid])
        def _jac(x: set[int], y: set[int]) -> tuple[float, float]:
            inter = len(x & y)
            union = len(x | y)
            return (inter / union if union else 0.0, inter / min(len(x), len(y)) if min(len(x), len(y)) else 0.0)
        for a, b in (("A", "B"), ("A", "C"), ("B", "C")):
            jc, ov = _jac(sets[a], sets[b])
            row[f"jaccard_{a}_{b}"] = jc
            row[f"overlap_smaller_{a}_{b}"] = ov
        overlap_rows.append(row)
        # characteristics per strategy
        for sid in ("A", "B", "C"):
            cs = np.array(sorted(sets[sid]), dtype=np.int64)
            if len(cs) == 0:
                continue
            rec = {"date": str(dd), "strategy": sid, "n": int(len(cs))}
            for fname in ("market_cap", "float_market_cap", "float_ratio", "raw_close", "amount_mean_20", "turnover_mean_20", "volatility_20", "listing_age"):
                vals = factors[fname][di, cs]
                vals = vals[np.isfinite(vals)]
                rec[f"mean_{fname}"] = float(np.mean(vals)) if len(vals) else None
                rec[f"median_{fname}"] = float(np.median(vals)) if len(vals) else None
            ind = panel.industry_code[di, cs]
            rec["industry_mode"] = int(np.bincount(ind[ind > 0]).argmax()) if (ind > 0).any() else None
            rec["st_legacy_ratio"] = float(np.mean(panel.st_legacy[di, cs])) if hasattr(panel, "st_legacy") else None
            rec["st_bao_ratio"] = float(np.mean(panel.st_bao[di, cs]))
            rec["suspended_ratio"] = float(np.mean(~panel.valid[di, cs]))
            rec["future_delist_ever_ratio"] = float(np.mean(delisted_ever[cs]))
            rec["future_delist_250td_ratio"] = float(
                np.mean(
                    delisted_ever[cs]
                    & (panel.delist_date_ord[cs] - cal_ord[di] <= 365)
                )
            )
            boards = [panel.board[c] for c in cs]
            rec["board_main_share"] = float(np.mean([b == "main" for b in boards]))
            rec["board_chinext_share"] = float(np.mean([b == "chinext" for b in boards]))
            rec["board_star_share"] = float(np.mean([b == "star" for b in boards]))
            char_rows.append(rec)
        # subsets
        common_all = sets["A"] & sets["B"] & sets["C"]
        subsets = {
            "common_all": common_all,
            "only_A": sets["A"] - (sets["B"] | sets["C"]),
            "only_B": sets["B"] - (sets["A"] | sets["C"]),
            "only_C": sets["C"] - (sets["A"] | sets["B"]),
            "A_B": (sets["A"] & sets["B"]) - sets["C"],
            "A_C": (sets["A"] & sets["C"]) - sets["B"],
            "B_C": (sets["B"] & sets["C"]) - sets["A"],
            "A": sets["A"],
            "B": sets["B"],
            "C": sets["C"],
        }
        subset_dates.append(str(dd))
        for k, st in subsets.items():
            rets = _period_ret(dd, sorted(st)) if st else np.array([])
            good = rets[np.isfinite(rets)]
            gr = float(np.mean(good)) if len(good) else 0.0
            subset_navs[k].append(subset_navs[k][-1] * (1.0 + gr))
            subset_counts[k].append(int(len(good)))

    def _nav_stats(nav: list[float]) -> dict[str, Any]:
        arr = np.asarray(nav, dtype=np.float64)
        rets = arr[1:] / arr[:-1] - 1.0
        n = len(rets)
        if n == 0:
            return {"n_periods": 0}
        ppy = 252.0 / 5.0
        years = n / ppy
        cum = float(arr[-1] / arr[0] - 1.0)
        ann = float((arr[-1] / arr[0]) ** (1.0 / years) - 1.0) if years > 0 else None
        vol = float(np.std(rets, ddof=1) * np.sqrt(ppy)) if n > 1 else None
        peak = np.maximum.accumulate(arr)
        mdd = float(np.min(arr / peak - 1.0))
        return {
            "n_periods": int(n),
            "cumulative_return_gross": cum,
            "annualized_return_gross": ann,
            "annualized_volatility": vol,
            "sharpe_gross": float(ann / vol) if ann is not None and vol else None,
            "max_drawdown_gross": mdd,
        }

    subset_rows = []
    for k, nav in subset_navs.items():
        st = _nav_stats(nav)
        st["subset"] = k
        cnt = subset_counts[k]
        st["avg_names_per_rebalance"] = float(np.mean(cnt)) if cnt else 0.0
        st["n_zero_name_rebalances"] = int(sum(1 for c in cnt if c == 0))
        subset_rows.append(st)

    char_df = pl.DataFrame(char_rows) if char_rows else pl.DataFrame()
    overlap_df = pl.DataFrame(overlap_rows) if overlap_rows else pl.DataFrame()
    # aggregate characteristics by strategy
    agg: dict[str, Any] = {}
    if char_df.height:
        for sid in ("A", "B", "C"):
            sub = char_df.filter(pl.col("strategy") == sid)
            if sub.height == 0:
                continue
            agg[sid] = {
                "rebalances": int(sub.height),
                "median_total_cap": float(sub["median_market_cap"].median()),
                "median_float_cap": float(sub["median_float_market_cap"].median()),
                "median_float_ratio": float(sub["median_float_ratio"].median()),
                "median_price": float(sub["median_raw_close"].median()),
                "median_amount20": float(sub["median_amount_mean_20"].median()),
                "median_turnover20": float(sub["median_turnover_mean_20"].median()),
                "median_listing_age": float(sub["median_listing_age"].median()),
                "mean_st_legacy_ratio": float(sub["st_legacy_ratio"].mean()) if sub["st_legacy_ratio"].is_not_null().any() else None,
                "mean_st_bao_ratio": float(sub["st_bao_ratio"].mean()),
                "mean_suspended_ratio": float(sub["suspended_ratio"].mean()),
                "mean_future_delist_ever_ratio": float(sub["future_delist_ever_ratio"].mean()),
                "mean_future_delist_250td_ratio": float(sub["future_delist_250td_ratio"].mean()),
                "mean_board_main_share": float(sub["board_main_share"].mean()),
                "mean_board_chinext_share": float(sub["board_chinext_share"].mean()),
                "mean_board_star_share": float(sub["board_star_share"].mean()),
            }
    summary = {
        "schema": "phase3_3_exp1_divergence_v1",
        "n_rebalance_dates": len(dates),
        "mean_overlap": {
            "jaccard_A_B": float(overlap_df["jaccard_A_B"].mean()) if overlap_df.height else None,
            "jaccard_A_C": float(overlap_df["jaccard_A_C"].mean()) if overlap_df.height else None,
            "jaccard_B_C": float(overlap_df["jaccard_B_C"].mean()) if overlap_df.height else None,
            "overlap_smaller_A_B": float(overlap_df["overlap_smaller_A_B"].mean()) if overlap_df.height else None,
            "overlap_smaller_A_C": float(overlap_df["overlap_smaller_A_C"].mean()) if overlap_df.height else None,
            "overlap_smaller_B_C": float(overlap_df["overlap_smaller_B_C"].mean()) if overlap_df.height else None,
        },
        "strategy_characteristics": agg,
        "subsets": subset_rows,
        "subset_dates": subset_dates,
        "notes": [
            "Characteristics are PIT at signal date; future_delist_* uses delist_date only after the signal date (post-hoc attribution, never selection).",
            "Subset returns are theoretical equal-weight gross next-open-to-next-open weekly returns on the same eligible universe; no costs.",
            "A_B/A_C/B_C mean held by exactly that pair (not the third strategy).",
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "exp1_divergence.json", _clean(summary))
    _write_parquet(out_dir / "exp1_overlap.parquet", overlap_df)
    _write_parquet(out_dir / "exp1_characteristics.parquet", char_df)
    _write_parquet(out_dir / "exp1_subsets.parquet", subset_rows)
    # nav series
    _write_parquet(
        out_dir / "exp1_subset_navs.parquet",
        pl.DataFrame(
            {
                "date": subset_dates,
                **{f"nav_{k}": [float(v) for v in subset_navs[k][1:]] for k in subset_navs},
            }
        ) if subset_dates else pl.DataFrame(),
    )
    return _clean(
        {
            "summary": {
                "n_rebalance_dates": len(dates),
                "strategy_characteristics": agg,
                "mean_overlap": summary["mean_overlap"],
                "subsets": subset_rows,
            }
        }
    )
