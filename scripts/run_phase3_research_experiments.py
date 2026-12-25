"""Phase 3 research-level experiments (2, 4, 5, 7) on the real warehouse.

Produces structured JSON/Parquet under artifacts/research/experiments/:
  * exp2_tail_buckets.{json,parquet}: Top30 / 31-100 / 101-300 / 301-500 /
    Top5% / Top10% / Top20% / Rest under the same data version and fee basis
  * exp4_filters.json: point-in-time risk filters, one variable at a time
  * exp5_window_definition.json: trading_days vs valid_observations
  * exp7_attribution.json: stepwise return attribution + engine cost/lot/
    delisting decomposition (order-dependent, not assumed additive)

All selections use signal-date information only; future delisting / ST /
suspension outcomes are used for attribution diagnostics only, never for
selection or filtering.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any

import numpy as np
import polars as pl

from quantlab.config import Settings
from quantlab.factors.base import FactorWindowConfig, get_default_registry, resolve_definition
from quantlab.factors.compute_engine import compute_factor_panel_ex
from quantlab.research.common import (
    ascending_ranks_rows,
    newey_west_tstat,
    round_or_none,
)
from quantlab.research.forward_returns import ForwardReturnCalculator, ForwardReturnConfig
from quantlab.research.ic import cross_sectional_ic, summarize_ic
from quantlab.research.panel import load_research_panel
from quantlab.storage.store import DataStore

HD = 252.0
H = 5
TOP_N = 30


def _nav_stats(period_returns: list[float]) -> dict[str, Any]:
    r = np.asarray([x for x in period_returns if x is not None and np.isfinite(x)], dtype=np.float64)
    n = r.size
    if n == 0:
        return {"n_periods": 0}
    nav = np.cumprod(1.0 + r)
    path = np.concatenate([[1.0], nav])
    peaks = np.maximum.accumulate(path)
    dd = float(np.min(path / peaks - 1.0))
    std = float(r.std(ddof=1)) if n > 1 else 0.0
    return {
        "n_periods": int(n),
        "cumulative_return": round(float(nav[-1] - 1.0), 6),
        "annualized_return": round(float(nav[-1] ** (HD / (H * n)) - 1.0), 6),
        "mean_period_return": round(float(r.mean()), 6),
        "volatility": round(std * math.sqrt(HD / H), 6),
        "sharpe": round(float(r.mean() / std * math.sqrt(HD / H)), 4) if std > 0 and n > 1 else None,
        "max_drawdown": round(dd, 6),
        "win_rate": round(float((r > 0).mean()), 4),
    }


def weekly_signal_rows(panel: Any) -> list[int]:
    """Last trading day of each ISO week within the analysis window."""
    dates = panel.window_dates
    rows: list[int] = []
    wrows = list(panel.window_rows)
    for i in range(len(wrows)):
        is_last = i == len(wrows) - 1 or (
            dates[i].isocalendar()[:2] != dates[i + 1].isocalendar()[:2]
        )
        if is_last:
            rows.append(i)  # window-relative index (arrays are already sliced to wr)
    return rows


def top_n_selection(
    score_row: np.ndarray, eligible: np.ndarray, top_n: int = TOP_N
) -> np.ndarray:
    valid = eligible & np.isfinite(score_row)
    syms = np.flatnonzero(valid)
    if syms.size == 0:
        return np.array([], dtype=int)
    vals = score_row[syms]
    order = np.lexsort((syms, -vals))
    return syms[order[: min(top_n, syms.size)]]


def portfolio_from_masks(
    score: np.ndarray,
    ret: np.ndarray,
    signal_rows: list[int],
    eligible_masks: dict[str, np.ndarray] | None = None,
    base_mask: np.ndarray | None = None,
    top_n: int | None = TOP_N,
    missing_as_cash: bool = True,
) -> dict[str, Any]:
    """Equal-weight top-N weekly portfolio statistics for one or several masks."""
    out: dict[str, Any] = {}
    masks = eligible_masks or {"base": base_mask if base_mask is not None else np.ones(score.shape, dtype=bool)}
    for label, mask in masks.items():
        periods: list[float] = []
        cover: list[float] = []
        n_sel: list[int] = []
        for r in signal_rows:
            elig = mask[r] if mask.ndim == 2 else np.ones(score.shape[1], dtype=bool)
            if top_n is None:
                picks = np.flatnonzero(elig & np.isfinite(score[r]))
                denom = max(picks.size, 1)
            else:
                picks = top_n_selection(score[r], elig, top_n)
                denom = max(top_n, 1)
            if picks.size == 0:
                continue
            vals = ret[r, picks]
            finite = np.isfinite(vals)
            cover.append(float(finite.mean()))
            n_sel.append(int(picks.size))
            if missing_as_cash:
                periods.append(float(np.where(finite, vals, 0.0).sum() / denom))
            else:
                if finite.any():
                    periods.append(float(vals[finite].mean()))
        stats = _nav_stats(periods)
        stats["selected_target"] = int(top_n) if top_n is not None else "all_eligible"
        stats["avg_selected"] = round(float(np.mean(n_sel)), 2) if n_sel else None
        stats["avg_return_coverage"] = round(float(np.mean(cover)), 4) if cover else None
        out[label] = stats
    return out


def _drop_future_exclusion_guard(panel: Any) -> None:
    """Documentation guard: no future delist/status data in masks (see callers)."""


def main() -> None:
    store = DataStore(Settings())
    store.init()
    out_dir = store.settings.artifacts_dir / "research" / "experiments"
    out_dir.mkdir(parents=True, exist_ok=True)

    panel = load_research_panel(
        store,
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        markets=("SH", "SZ"),
        benchmark_symbol="000905",
    )
    wr = panel.window_rows
    dates = panel.window_dates
    signal_rows = weekly_signal_rows(panel)

    # load cached raw reversal_20 panel from the baseline research run (factor values are
    # per-symbol and do not depend on other symbols; restrict to the SH/SZ panel symbols)
    ckpt_path = (
        store.settings.artifacts_dir
        / "research"
        / "res_reversal_20_baseline"
        / "checkpoints"
        / "reversal_20.json"
    )
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    raw_panel = pl.read_parquet(ckpt["raw_cache_path"])
    raw_panel = raw_panel.filter(pl.col("date").is_in(panel.window_dates))
    raw_mat = panel.matrix_from_long(raw_panel, "factor_value")[wr]
    stale_mat = np.nan_to_num(panel.matrix_from_long(raw_panel, "stale_flag")[wr], nan=0.0) > 0.5
    span_mat = panel.matrix_from_long(raw_panel, "window_span_days")[wr]
    factor = raw_mat
    factor_valid = np.isfinite(factor)
    has_bar = panel.has_bar[wr]
    tradable = panel.tradable[wr]
    st = panel.st_matrix[wr]
    listing_days = panel.listing_days[wr]
    price = panel.raw_close[wr]
    amount20 = panel.avg_amount(20)[wr].astype(np.float64)
    vol20 = panel.return_volatility(20)[wr].astype(np.float64)
    # PIT rolling data-quality masks computed from full-window has_bar
    T_w, S_w = has_bar.shape
    zeros_row = np.zeros((1, S_w), dtype=np.int64)
    cs_hb_pad = np.vstack([zeros_row, np.cumsum(has_bar.astype(np.int64), axis=0)])
    last20_bars = np.zeros((T_w, S_w), dtype=np.int64)
    last20_bars[19:] = cs_hb_pad[20:] - cs_hb_pad[:-20]
    gap20_ok = last20_bars >= 20  # all 20 trailing rows have bars
    miss = (~has_bar).astype(np.int64)
    cs_miss_pad = np.vstack([zeros_row, np.cumsum(miss, axis=0)])
    consec5 = np.zeros((T_w, S_w), dtype=np.int64)
    consec5[4:] = (cs_miss_pad[5:] - cs_miss_pad[:-5]) == 5
    cs_consec5_pad = np.vstack([zeros_row, np.cumsum(consec5, axis=0)])
    recent_run = np.zeros((T_w, S_w), dtype=bool)
    recent_run[59:] = (cs_consec5_pad[60:] - cs_consec5_pad[:-60]) > 0
    long_susp_resume_exclude = recent_run & has_bar
    vol_rank = ascending_ranks_rows(vol20, min_count=5)
    nv = np.isfinite(vol_rank).sum(axis=1, keepdims=True).astype(np.float64)
    with np.errstate(invalid="ignore"):
        vol_pct = (vol_rank - 1.0) / np.maximum(nv - 1.0, 1.0)
    high_vol_exclude = np.isfinite(vol_pct) & (vol_pct >= 0.8)

    base = factor_valid & has_bar
    # frozen Phase 2 baseline universe filters (PIT): known ST excluded, listing>=250,
    # tradable/zero-volume, suspended/missing bars excluded (has_bar & tradable)
    frozen = base & (st != 1) & (listing_days >= 250) & tradable & has_bar
    masks = {
        "base_no_optional_filters": base,
        "st_exclude_known": base & (st != 1),
        "price_ge_2": base & (price >= 2.0),
        "price_ge_5": base & (price >= 5.0),
        "amount20_ge_50m": base & (amount20 >= 5.0e7),
        "amount20_ge_100m": base & (amount20 >= 1.0e8),
        "listing_ge_250": base & (listing_days >= 250),
        "listing_ge_500": base & (listing_days >= 500),
        "tradable_zero_volume": base & tradable,
        "recent_gap20_filter": base & gap20_ok,
        "long_suspension_resume_filter": base & ~long_susp_resume_exclude,
        "high_volatility_filter_excl_top20pct": base & ~high_vol_exclude,
        "data_quality_filter": base & gap20_ok & ~stale_mat & (span_mat <= 52),
        "frozen_baseline_filters": frozen,
    }

    calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(1, 5, 10, 20)))
    ret_cc = calc.forward_returns(H, "close_to_close", "complete_case")[wr]
    ret_del = calc.forward_returns(H, "close_to_close", "delisting_adjusted")[wr]
    ret_exec = calc.forward_returns(H, "close_to_close", "execution_aware")[wr]
    ret_noc = calc.forward_returns(H, "next_open_to_close", "complete_case")[wr]
    score = factor  # reversal_20 higher_is_better

    # ------------------------------------------------ Experiment 4: filters
    res_exp4: dict[str, Any] = {
        "universe": "SH,SZ; window 2016-01-01..2025-12-31; weekly signal = last trading day of ISO week; top30 equal weight; execution-aware 5-day returns (fees included); missing/unexecutable selection treated as cash",
        "suspension_filter_definition": "long_suspension_resume_filter = exclude names that had a >=5-consecutive-missing-bar run within the last 60 trading days and have a bar on the signal date",
        "high_vol_filter_definition": "exclude names in the top 20% cross-sectional 20-day realised volatility on the signal date (PIT)",
        "data_quality_filter": "no missing bar in last 20 trading days, window_span_days<=52, stale_flag=False",
        "results": {},
    }
    # evaluate each filter independently against base_no_optional_filters
    for label, mask in masks.items():
        stats = portfolio_from_masks(
            score, ret_exec, signal_rows, eligible_masks={"x": mask}, top_n=TOP_N, missing_as_cash=True
        )["x"]
        res_exp4["results"][label] = stats
    base_stats = res_exp4["results"]["base_no_optional_filters"]
    for _label, stats in res_exp4["results"].items():
        if stats.get("cumulative_return") is not None and base_stats.get("cumulative_return") is not None:
            stats["cumulative_delta_vs_base"] = round(stats["cumulative_return"] - base_stats["cumulative_return"], 6)
            stats["annualized_delta_vs_base"] = (
                round(stats["annualized_return"] - base_stats["annualized_return"], 6)
                if stats.get("annualized_return") is not None and base_stats.get("annualized_return") is not None
                else None
            )
    # also gross (complete-case) filter comparison for reference
    res_exp4["results_complete_case"] = {
        label: portfolio_from_masks(score, ret_cc, signal_rows, eligible_masks={"x": mask}, top_n=TOP_N, missing_as_cash=True)["x"]
        for label, mask in masks.items()
    }
    (out_dir / "exp4_filters.json").write_text(
        json.dumps(res_exp4, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print("wrote exp4_filters.json")

    # ------------------------------------------------ Experiment 2: tail buckets
    # Build rank bands on each weekly signal date (SH/SZ base universe)
    buckets_cum = {
        "Top30 (rank 1-30)": (1, 30),
        "Top100 (rank 1-100)": (1, 100),
        "Top300 (rank 1-300)": (1, 300),
        "Top500 (rank 1-500)": (1, 500),
    }
    # exclusive bands
    excl_defs = {
        "Rank 31-100": (31, 100),
        "Rank 101-300": (101, 300),
        "Rank 301-500": (301, 500),
        "Rank 501+": (501, None),
    }
    pct_defs = {
        "Top 5%": 0.05,
        "Top 10%": 0.10,
        "Top 20%": 0.20,
    }
    bucket_names = list(buckets_cum) + list(excl_defs) + list(pct_defs)
    acc: dict[str, dict[str, Any]] = {
        b: {"ret_cc_sum": 0.0, "ret_cc_n": 0, "ret_exec_sum": 0.0, "ret_exec_n": 0, "obs": 0,
            "ret_cc_vals": [], "ret_exec_vals": [], "price_sum": 0.0, "amount_sum": 0.0,
            "vol_sum": 0.0, "st_true": 0, "st_unknown": 0, "delist_future": 0, "n_dates": 0,
            "ret_cc_2019_sum": 0.0, "ret_cc_2019_n": 0, "ret_exec_2019_sum": 0.0, "ret_exec_2019_n": 0}
        for b in bucket_names
    }
    future_del = calc.future_delisted_matrix(H)[wr]
    for r in signal_rows:
        f = score[r]
        elig = base[r]
        asc = ascending_ranks_rows(f[None, :], min_count=5)[0]
        n_valid = int(np.isfinite(asc).sum())
        if n_valid < 10:
            continue
        desc = np.where(np.isfinite(asc), n_valid - asc + 1.0, np.nan)
        frac = np.where(np.isfinite(desc), (desc - 1.0) / n_valid, np.nan)
        bm: dict[str, np.ndarray] = {}
        for name, (lo, hi) in buckets_cum.items():
            bm[name] = elig & (desc >= lo) & (desc <= (hi if hi is not None else 1e18))
        for name, (lo, hi) in excl_defs.items():
            bm[name] = elig & (desc >= lo) & ((desc <= hi) if hi is not None else np.isfinite(desc))
        for name, p in pct_defs.items():
            bm[name] = elig & np.isfinite(frac) & (frac < p)
        y2019 = panel.window_dates[r].year == 2019
        for name, m in bm.items():
            if not m.any():
                continue
            a = acc[name]
            a["n_dates"] += 1
            a["obs"] += int(m.sum())
            pv = price[r][m]
            av = amount20[r][m]
            vv = vol20[r][m]
            a["price_sum"] += float(np.nansum(pv))
            a["amount_sum"] += float(np.nansum(av))
            a["vol_sum"] += float(np.nansum(vv))
            a["st_true"] += int((st[r][m] == 1).sum())
            a["st_unknown"] += int((st[r][m] == -1).sum())
            a["delist_future"] += int(future_del[r][m].sum())
            cc = ret_cc[r][m]
            cc = cc[np.isfinite(cc)]
            if cc.size:
                a["ret_cc_sum"] += float(cc.sum())
                a["ret_cc_n"] += int(cc.size)
                a["ret_cc_vals"].append(float(cc.mean()))
                if y2019:
                    a["ret_cc_2019_sum"] += float(cc.sum())
                    a["ret_cc_2019_n"] += int(cc.size)
            ex = ret_exec[r][m]
            ex = ex[np.isfinite(ex)]
            if ex.size:
                a["ret_exec_sum"] += float(ex.sum())
                a["ret_exec_n"] += int(ex.size)
                a["ret_exec_vals"].append(float(ex.mean()))
                if y2019:
                    a["ret_exec_2019_sum"] += float(ex.sum())
                    a["ret_exec_2019_n"] += int(ex.size)
    exp2_rows: list[dict[str, Any]] = []
    for name in bucket_names:
        a = acc[name]
        cc_mean = a["ret_cc_sum"] / a["ret_cc_n"] if a["ret_cc_n"] else None
        ex_mean = a["ret_exec_sum"] / a["ret_exec_n"] if a["ret_exec_n"] else None
        cc_nw = newey_west_tstat(np.asarray(a["ret_cc_vals"]), 4) if len(a["ret_cc_vals"]) > 2 else {"t_stat": None}
        ex_nw = newey_west_tstat(np.asarray(a["ret_exec_vals"]), 4) if len(a["ret_exec_vals"]) > 2 else {"t_stat": None}
        obs = max(a["obs"], 1)
        exp2_rows.append(
            {
                "bucket": name,
                "n_dates": a["n_dates"],
                "n_obs": a["obs"],
                "mean_forward_return_close_to_close": round_or_none(cc_mean),
                "mean_forward_return_execution_aware": round_or_none(ex_mean),
                "nw_t_close_to_close": round_or_none(cc_nw.get("t_stat")),
                "nw_t_execution_aware": round_or_none(ex_nw.get("t_stat")),
                "mean_2019_close_to_close": round_or_none(a["ret_cc_2019_sum"] / a["ret_cc_2019_n"]) if a["ret_cc_2019_n"] else None,
                "mean_2019_execution_aware": round_or_none(a["ret_exec_2019_sum"] / a["ret_exec_2019_n"]) if a["ret_exec_2019_n"] else None,
                "missing_return_ratio_complete_case": round_or_none(1.0 - a["ret_cc_n"] / obs),
                "missing_return_ratio_execution_aware": round_or_none(1.0 - a["ret_exec_n"] / obs),
                "st_true_ratio": round_or_none(a["st_true"] / obs),
                "st_unknown_ratio": round_or_none(a["st_unknown"] / obs),
                "future_delisted_ratio_post_hoc": round_or_none(a["delist_future"] / obs),
                "price_mean": round_or_none(a["price_sum"] / obs),
                "amount20_mean": round_or_none(a["amount_sum"] / obs),
                "volatility20_mean": round_or_none(a["vol_sum"] / obs),
            }
        )
    pl.DataFrame(exp2_rows).write_parquet(out_dir / "exp2_tail_buckets.parquet")
    exp2 = {
        "horizon": H,
        "signal_schedule": "weekly last trading day of ISO week",
        "universe": "SH,SZ; all factor-valid names with bar (no optional filters)",
        "fee_basis": "same execution-aware forward returns for all buckets; complete_case shown alongside",
        "note": "cumulative bands overlap (Top30 ⊂ Top100 ⊂ Top300); exclusive bands are disjoint; Top5%/10%/20% are cumulative percentile bands. Future delisted/ST ratios are post-hoc attribution only.",
        "buckets": exp2_rows,
    }
    (out_dir / "exp2_tail_buckets.json").write_text(
        json.dumps(exp2, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print("wrote exp2_tail_buckets")

    # ------------------------------------------------ Experiment 5: window definition
    defn = resolve_definition(get_default_registry().get("reversal_20"))
    td_panel = compute_factor_panel_ex(
        panel.bars,
        defn,
        window_config=FactorWindowConfig(window_mode="trading_days", max_calendar_span=None),
        calendar=panel.calendar,
    ).filter(pl.col("date").is_in(panel.window_dates))
    td_mat = panel.matrix_from_long(td_panel, "factor_value")[wr]
    td_valid = np.isfinite(td_mat)
    both = factor_valid & td_valid
    either = factor_valid | td_valid
    fv = factor[both]
    tv = td_mat[both]
    corr_val = float(np.corrcoef(fv, tv)[0, 1]) if both.sum() > 10 else None
    rho_val = None
    if both.sum() > 10:
        ra = ascending_ranks_rows(np.where(both, factor, np.nan), min_count=5)
        rb = ascending_ranks_rows(np.where(both, td_mat, np.nan), min_count=5)
        m = np.isfinite(ra) & np.isfinite(rb)
        rho_val = float(np.corrcoef(ra[m], rb[m])[0, 1])
    # per-date IC / rank IC for both window modes, horizon 5 complete & execution-aware
    ic_block: dict[str, Any] = {}
    for label, mat in (("valid_observations", factor), ("trading_days", td_mat)):
        for rlabel, ret in (("complete_case", ret_cc), ("execution_aware", ret_exec)):
            ic_res = cross_sectional_ic(mat, ret, min_obs=20, compute_rank_ic=True)
            ic_s = summarize_ic(ic_res["ic"], dates, horizon=H)
            ric_s = summarize_ic(ic_res["rank_ic"], dates, horizon=H)
            ic_block[f"{label}__{rlabel}"] = {
                "ic_mean": round_or_none(ic_s.get("mean")),
                "rank_ic_mean": round_or_none(ric_s.get("mean")),
                "nw_t_rank_ic": round_or_none(ric_s.get("newey_west", {}).get("t_stat")),
                "n_dates": ic_s.get("n_dates"),
            }
        # top/bottom decile means (simple)
        r_asc = ascending_ranks_rows(mat, min_count=20)
        nv = np.isfinite(r_asc).sum(axis=1, keepdims=True).astype(np.float64)
        with np.errstate(invalid="ignore"):
            frac_r = (r_asc - 1.0) / np.maximum(nv, 1.0)
        top = np.isfinite(frac_r) & (frac_r >= 0.9) & np.isfinite(ret_cc)
        bot = np.isfinite(frac_r) & (frac_r < 0.1) & np.isfinite(ret_cc)
        ic_block[f"{label}__top_bottom"] = {
            "top_decile_mean_h5": round_or_none(float(np.nanmean(np.where(top, ret_cc, np.nan)))) if top.any() else None,
            "bottom_decile_mean_h5": round_or_none(float(np.nanmean(np.where(bot, ret_cc, np.nan)))) if bot.any() else None,
            "n_top": int(top.sum()),
        }
    exp5 = {
        "factor": "reversal_20",
        "window": "2016-01-01..2025-12-31",
        "valid_observations_max_calendar_span": "unbounded (-1, Phase 2 convention)",
        "trading_days_missing_policy": "drop (exact 20-trading-day lag required; missing bars yield no factor value)",
        "factor_value_comparison": {
            "valid_only_obs": int((factor_valid & ~td_valid).sum()),
            "trading_days_only_obs": int((td_valid & ~factor_valid).sum()),
            "both_obs": int(both.sum()),
            "either_obs": int(either.sum()),
            "match_ratio_both": round_or_none(both.sum() / max(either.sum(), 1)),
            "pearson_corr_both": round_or_none(corr_val),
            "spearman_rank_corr_both": round_or_none(rho_val),
            "mean_abs_diff_both": round_or_none(float(np.mean(np.abs(fv - tv)))) if both.sum() else None,
        },
        "ic_comparison": ic_block,
        "top30_weekly_portfolio_complete_case": portfolio_from_masks(
            factor, ret_cc, signal_rows, eligible_masks={"valid": frozen & factor_valid}, top_n=TOP_N
        )["valid"],
        "top30_weekly_portfolio_execution_aware": portfolio_from_masks(
            factor, ret_exec, signal_rows, eligible_masks={"valid": frozen & factor_valid}, top_n=TOP_N
        )["valid"],
        "top30_weekly_portfolio_trading_days_complete_case": portfolio_from_masks(
            td_mat, ret_cc, signal_rows, eligible_masks={"td": frozen & td_valid}, top_n=TOP_N
        )["td"],
        "top30_weekly_portfolio_trading_days_execution_aware": portfolio_from_masks(
            td_mat, ret_exec, signal_rows, eligible_masks={"td": frozen & td_valid}, top_n=TOP_N
        )["td"],
        "note": "trading_days excludes stocks whose exact 20-trading-day-ago bar is missing (e.g. suspension windows); valid_observations uses the last 20 valid bars regardless of calendar span. The portfolio comparison here is a research-level weekly top30 simulation; see docs for the full engine backtest difference (p3_rev20_trading_days).",
    }
    (out_dir / "exp5_window_definition.json").write_text(
        json.dumps(exp5, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print("wrote exp5_window_definition.json")

    # ------------------------------------------------ Experiment 7: attribution
    zero_cost = ForwardReturnConfig(
        horizons=(H,), commission_rate=0.0, slippage_rate=0.0,
        stamp_duty_mode="off", transfer_fee_mode="off",
    )
    comm_only = ForwardReturnConfig(
        horizons=(H,), commission_rate=0.0003, slippage_rate=0.0,
        stamp_duty_mode="off", transfer_fee_mode="off",
    )
    comm_transfer = ForwardReturnConfig(
        horizons=(H,), commission_rate=0.0003, slippage_rate=0.0,
        stamp_duty_mode="off", transfer_fee_mode="historical",
    )
    comm_transfer_stamp = ForwardReturnConfig(
        horizons=(H,), commission_rate=0.0003, slippage_rate=0.0,
        stamp_duty_mode="historical", transfer_fee_mode="historical",
    )
    rets = {
        "cc_complete": ret_cc,
        "cc_delist_adj": ret_del,
        "next_open_to_close_complete": ret_noc,
        "exec_zero_cost": ForwardReturnCalculator(panel, zero_cost).forward_returns(H, "close_to_close", "execution_aware")[wr],
        "exec_commission_only": ForwardReturnCalculator(panel, comm_only).forward_returns(H, "close_to_close", "execution_aware")[wr],
        "exec_commission_transfer": ForwardReturnCalculator(panel, comm_transfer).forward_returns(H, "close_to_close", "execution_aware")[wr],
        "exec_commission_transfer_stamp": ForwardReturnCalculator(panel, comm_transfer_stamp).forward_returns(H, "close_to_close", "execution_aware")[wr],
        "exec_full_cost": ret_exec,
    }
    steps = [
        ("1_base_selection_no_filters_cc", rets["cc_complete"], base, "raw factor top30, complete-case close-to-close, no optional filters"),
        ("2_add_pit_universe_filters", rets["cc_complete"], frozen, "+ PIT filters: exclude known ST, listing>=250, tradable/missing bar (fees still excluded)"),
        ("3_delisting_adjusted", rets["cc_delist_adj"], frozen, "same filters; terminal delisting settled at last close (complete-case selection bias removed)"),
        ("4_next_open_timing_complete", rets["next_open_to_close_complete"], frozen, "next-open execution timing only (complete-case outcome, no tradability/limit/cost)"),
        ("5_execution_constraints_zero_cost", rets["exec_zero_cost"], frozen, "next-open first-tradable entry, suspension/limit/exit rules, delisting settlement, zero costs"),
        ("6_add_commission", rets["exec_commission_only"], frozen, "+ commission 3 bps (min ignored in forward-return approximation)"),
        ("7_add_transfer_fee", rets["exec_commission_transfer"], frozen, "+ historical transfer fee"),
        ("8_add_stamp_duty", rets["exec_commission_transfer_stamp"], frozen, "+ historical sell-side stamp duty"),
        ("9_add_slippage_full_cost", rets["exec_full_cost"], frozen, "+ 5 bps adverse slippage each side = full execution-aware cost"),
    ]
    exp7_steps: list[dict[str, Any]] = []
    prev_cum = None
    base_cum = None
    for label, rmat, mask, note in steps:
        stats = portfolio_from_masks(score, rmat, signal_rows, eligible_masks={"x": mask}, top_n=TOP_N, missing_as_cash=True)["x"]
        row = {"step": label, "note": note, **stats}
        if base_cum is None:
            base_cum = stats.get("cumulative_return")
        if prev_cum is not None and stats.get("cumulative_return") is not None:
            row["cumulative_increment_vs_previous"] = round(stats["cumulative_return"] - prev_cum, 6)
        if base_cum is not None and stats.get("cumulative_return") is not None:
            row["cumulative_delta_vs_base"] = round(stats["cumulative_return"] - base_cum, 6)
        prev_cum = stats.get("cumulative_return")
        exp7_steps.append(row)
    # tail concentration decomposition: top30 vs broader top decile within frozen filters
    r_asc = ascending_ranks_rows(score, min_count=20)
    nv = np.isfinite(r_asc).sum(axis=1, keepdims=True).astype(np.float64)
    with np.errstate(invalid="ignore"):
        frac_r = (r_asc - 1.0) / np.maximum(nv, 1.0)
    top10_mask = frozen & np.isfinite(frac_r) & (frac_r >= 0.9)
    top10_stats = portfolio_from_masks(score, rets["exec_full_cost"], signal_rows, eligible_masks={"top_decile": top10_mask}, top_n=None, missing_as_cash=True)["top_decile"]
    # engine decomposition from baseline backtest artifacts
    engine_metrics = json.loads((store.settings.artifacts_dir / "backtests" / "p3_rev20_baseline" / "metrics.json").read_text(encoding="utf-8"))
    m = engine_metrics["metrics"]
    info = engine_metrics["info"]
    ca_info = info.get("corporate_actions") or {}
    orders = pl.read_parquet(store.settings.artifacts_dir / "backtests" / "p3_rev20_baseline" / "orders.parquet")
    daily = pl.read_parquet(store.settings.artifacts_dir / "backtests" / "p3_rev20_baseline" / "daily.parquet")
    reason_counts = {str(r["reason"]): int(r["len"]) for r in orders.group_by("reason").len().to_dicts() if r["reason"] is not None}
    engine_decomp = {
        "run_id": "p3_rev20_baseline",
        "cumulative_return": m.get("cumulative_return"),
        "annualized_return": m.get("annualized_return"),
        "cost_breakdown": {
            "commission": m.get("total_commission"),
            "stamp_duty": m.get("total_stamp_duty"),
            "transfer_fee": m.get("total_transfer_fee"),
            "slippage": m.get("total_slippage_cost"),
            "total": m.get("total_costs"),
            "costs_over_avg_nav": m.get("total_cost_ratio_of_avg_nav"),
            "share_commission": round_or_none((m.get("total_commission") or 0) / max(m.get("total_costs") or 1, 1e-9)),
            "share_stamp": round_or_none((m.get("total_stamp_duty") or 0) / max(m.get("total_costs") or 1, 1e-9)),
            "share_transfer": round_or_none((m.get("total_transfer_fee") or 0) / max(m.get("total_costs") or 1, 1e-9)),
            "share_slippage": round_or_none((m.get("total_slippage_cost") or 0) / max(m.get("total_costs") or 1, 1e-9)),
        },
        "delisting": {
            "settlements": ca_info.get("delisted_settlements"),
            "settlement_proceeds": ca_info.get("delisted_settlement_proceeds"),
            "realized_pnl": ca_info.get("delisted_settlement_realized_pnl"),
            "note": "delisted holdings settled at last valid close x (1-haircut); realized loss vs cost basis",
        },
        "cash_dividends_gross": ca_info.get("strategy_cash_dividends_gross"),
        "order_rejections_by_reason": reason_counts,
        "lot_size_and_capital_utilisation": {
            "target_positions": 30,
            "avg_actual_positions": round_or_none(float(daily["n_positions"].mean())),
            "avg_position_weight": round_or_none(float(daily["position_weight"].mean())),
            "avg_cash_weight": round_or_none(float(daily["cash_weight"].mean())),
            "insufficient_cash_rejections": reason_counts.get("insufficient_cash", 0) + reason_counts.get("insufficient_cash_reduced", 0),
            "note": "100-share board lots + max_weight cap + cash buffer reduce investable names as NAV falls; cash drag is large",
        },
        "suspend_limit_blocks": {
            "missing_bar": reason_counts.get("missing_bar", 0),
            "suspended_zero_volume": reason_counts.get("suspended_zero_volume", 0),
            "limit_up": reason_counts.get("limit_up", 0),
            "limit_down": reason_counts.get("limit_down", 0),
            "delisted_no_bar": reason_counts.get("delisted_no_bar", 0),
        },
        "average_holding_period_days": m.get("avg_holding_period_days"),
        "turnover_annualized": m.get("turnover_annualized"),
    }
    # signal-to-execution overnight gap for the frozen top30: next open vs signal close
    gaps: list[float] = []
    raw_open = panel.raw_open[wr]
    raw_close = panel.raw_close[wr]
    for r in signal_rows:
        if r + 1 >= score.shape[0]:
            continue
        picks = top_n_selection(score[r], frozen[r], TOP_N)
        if picks.size == 0:
            continue
        g = raw_open[r + 1, picks] / raw_close[r, picks] - 1.0
        gaps.extend(float(x) for x in g[np.isfinite(g)])
    gap_arr = np.asarray(gaps, dtype=np.float64)
    exp7 = {
        "universe": "SH,SZ; weekly signals; top30 equal weight; missing/unexecutable selection treated as cash (sum of finite returns / 30)",
        "signal_to_execution_overnight_gap": {
            "definition": "raw_open(t+1)/raw_close(t)-1 for frozen-baseline top30 selections at weekly signal dates",
            "n_obs": int(gap_arr.size),
            "mean": round_or_none(float(gap_arr.mean())) if gap_arr.size else None,
            "median": round_or_none(float(np.median(gap_arr))) if gap_arr.size else None,
            "positive_pct": round_or_none(float((gap_arr > 0).mean())) if gap_arr.size else None,
            "note": "step 4 next_open_to_close enters at this open and exits at close t+5, so it excludes the overnight gap and has one fewer overnight exposure than close_to_close; it is not a pure fee-free swap of execution timing",
        },
        "order_dependence_warning": "Sequential increments are order-dependent when rules interact (filters change turnover which changes costs; execution-aware delisting settlement interacts with selection). Do not sum increments as if independent.",
        "steps": exp7_steps,
        "tail_concentration": {
            "top30_exec_full_cost": next(r for r in exp7_steps if r["step"] == "9_add_slippage_full_cost"),
            "broad_top_decile_exec_full_cost": top10_stats,
            "note": "holding the broad top decile instead of extreme top30 isolates the extreme-tail concentration effect (non-additive with filters/costs)",
        },
        "engine_decomposition": engine_decomp,
    }
    (out_dir / "exp7_attribution.json").write_text(
        json.dumps(exp7, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print("wrote exp7_attribution.json")


if __name__ == "__main__":
    main()
