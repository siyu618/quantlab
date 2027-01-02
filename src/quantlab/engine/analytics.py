"""Generic analytics for the Phase 4.1 engine (evaluation only).

Forward returns are evaluation-only labels computed with next-open entry and
mark-to-market / last-valid-close handling; they never feed features or
signals.  Label validity excludes signal dates whose horizon extends past the
period end (no peeking past the data cutoff).  Reuses existing Phase 4 helpers
(``study_common.rank_ic_series``/``quantile_analysis``/``rolling_metrics``/
``hac_t``, ``bias_audit.bh_fdr``, block bootstrap) to avoid duplicate numerical
implementations.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

import numpy as np
import polars as pl

from quantlab.agent.study_common import (
    hac_t,
    monthly_returns,
    rolling_metrics,
)
from quantlab.agent.study_common import quantile_analysis as _quantile_analysis
from quantlab.engine.expressions import _rank01_row
from quantlab.experiments.low_liquidity_research import (
    _block_bootstrap_t,
    execution_aware_forward_returns,
)
from quantlab.universe.calendar import TradingCalendar
from quantlab.validation.bias_audit import bh_fdr


def signal_schedule(
    panel: Any,
    start: dt.date,
    end: dt.date,
    *,
    frequency: str = "weekly",
    every_n: int = 5,
) -> list[dict[str, Any]]:
    """Signal dates matching the engine's next-open rebalance schedule."""
    cal = TradingCalendar(tuple(panel.calendar))
    pairs = cal.rebalance_execution_dates(start=start, end=end, frequency=frequency, every_n=every_n)
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for exec_date, prev in pairs:
        if prev is None:
            continue
        srow = panel.date_row(prev)
        if srow is None or srow in seen:
            continue
        seen.add(srow)
        erow = panel.date_row(exec_date)
        out.append({
            "signal_date": prev,
            "exec_date": exec_date,
            "signal_row": int(srow),
            "exec_row": int(erow) if erow is not None else None,
        })
    return out


def eligible_mask(
    panel: Any,
    universe: dict[str, Any],
    *,
    market_cap_dense: np.ndarray | None = None,
    avg_amount20_dense: np.ndarray | None = None,
) -> np.ndarray:
    """Daily PIT eligibility mask mirroring the engine's universe filters."""
    exclude_st = bool(universe.get("exclude_st", True))
    base = panel.eligibility(
        st_source="legacy",
        min_listing_days=int(universe.get("min_listing_days", 250)),
        exclude_st=exclude_st,
        require_tradable=bool(universe.get("exclude_suspended", True)),
    )
    if not universe.get("exclude_suspended", True):
        # still require a valid bar when exclude_suspended is false; tradable includes volume>0
        base = panel.eligibility(
            st_source="legacy",
            min_listing_days=int(universe.get("min_listing_days", 250)),
            exclude_st=exclude_st,
            require_tradable=False,
        )
    if int(universe.get("max_listing_days", 0)) > 0:
        # listing age in trading days
        cal_ord = np.array([d.toordinal() for d in panel.calendar], dtype=np.int64)
        day_idx = np.arange(panel.n_days, dtype=np.int64)
        import bisect

        cal_list = [d.toordinal() for d in panel.calendar]
        list_pos = np.array(
            [bisect.bisect_left(cal_list, int(d)) if int(d) < 10**9 else 10**9 for d in panel.list_date_ord],
            dtype=np.int64,
        )
        age = (day_idx[:, None] + 1) - list_pos[None, :]
        base &= age <= int(universe["max_listing_days"])
        _ = cal_ord
    markets = set(universe.get("markets") or ["SH", "SZ"])
    ex_ok = np.array([str(e).upper() in markets for e in panel.exchange], dtype=bool)
    base &= ex_ok[None, :]
    boards = universe.get("boards") or []
    if boards:
        bset = set(str(b).lower() for b in boards)
        b_ok = np.array([str(b).lower() in bset for b in panel.board], dtype=bool)
        base &= b_ok[None, :]
    if not exclude_st and universe.get("st_mode") == "strict":
        # no ST exclusion requested; nothing else to do
        pass
    if float(universe.get("min_price", 0.0)) > 0:
        base &= np.isfinite(panel.close) & (panel.close >= float(universe["min_price"]))
    if float(universe.get("min_avg_amount_20", 0.0)) > 0 and avg_amount20_dense is not None:
        base &= np.isfinite(avg_amount20_dense) & (avg_amount20_dense >= float(universe["min_avg_amount_20"]))
    if market_cap_dense is not None:
        lo = float(universe.get("min_market_cap", 0.0))
        hi = float(universe.get("max_market_cap", 0.0))
        if lo > 0:
            base &= np.isfinite(market_cap_dense) & (market_cap_dense >= lo)
        if hi > 0:
            base &= np.isfinite(market_cap_dense) & (market_cap_dense <= hi)
    return base


def label_valid_mask(panel: Any, signal_rows: list[int], horizon: int, period_end: dt.date) -> np.ndarray:
    """A signal date has a valid label only if t+horizon exists and <= period_end."""
    out = np.zeros(len(signal_rows), dtype=bool)
    n = panel.n_days
    for i, r in enumerate(signal_rows):
        if r + horizon < n and panel.calendar[r + horizon] <= period_end:
            out[i] = True
    return out


def label_vector(panel: Any, horizon: int, signal_rows: list[int]) -> np.ndarray:
    """Execution-aware forward returns at signal rows (evaluation label only)."""
    fwd_full = execution_aware_forward_returns(panel, horizon)
    return fwd_full[np.asarray(signal_rows, dtype=np.int64)] if signal_rows else np.zeros((0, panel.n_syms), dtype=np.float32)


def rank_ic_analysis(
    feature_signal: np.ndarray,
    fwd_signal: np.ndarray,
    elig_signal: np.ndarray,
    mask_dates: np.ndarray,
    dates: list[str],
    *,
    min_names: int = 30,
    hac_lag: int = 4,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Weekly Pearson IC and Rank IC with ICIR/HAC and yearly breakdown."""
    rank_vals: list[float] = []
    pear_vals: list[float] = []
    used_dates: list[str] = []
    n_names: list[int] = []
    yearly: dict[str, dict[str, Any]] = {}
    for i in range(feature_signal.shape[0]):
        if not mask_dates[i]:
            continue
        ok = elig_signal[i] & np.isfinite(feature_signal[i]) & np.isfinite(fwd_signal[i])
        if int(ok.sum()) < int(min_names):
            continue
        f = feature_signal[i][ok].astype(np.float64)
        y = fwd_signal[i][ok].astype(np.float64)
        if np.std(f) <= 0 or np.std(y) <= 0:
            continue
        pear = float(np.corrcoef(f, y)[0, 1])
        rf = _rank01_row(f)
        ry = _rank01_row(y)
        if not (np.isfinite(rf).all() and np.isfinite(ry).all()):
            continue
        rank = float(np.corrcoef(rf, ry)[0, 1]) if np.std(rf) > 0 and np.std(ry) > 0 else float("nan")
        if not math.isfinite(rank):
            continue
        rank_vals.append(rank)
        pear_vals.append(pear)
        used_dates.append(dates[i])
        n_names.append(int(ok.sum()))
        y_key = dates[i][:4]
        yearly.setdefault(y_key, {"rank_ic": [], "ic": []})
        yearly[y_key]["rank_ic"].append(rank)
        yearly[y_key]["ic"].append(pear)
    rarr = np.asarray(rank_vals, dtype=np.float64)
    parr = np.asarray(pear_vals, dtype=np.float64)
    rt = hac_t(rarr, lag=hac_lag) if len(rarr) else {"n": 0, "mean": None, "hac_t": None, "hac_p_approx": None}
    pt = hac_t(parr, lag=hac_lag) if len(parr) else {"n": 0, "mean": None, "hac_t": None, "hac_p_approx": None}
    rank_summary = {
        "n_dates": int(len(rarr)),
        "mean_rank_ic": float(np.mean(rarr)) if len(rarr) else None,
        "std_rank_ic": float(np.std(rarr, ddof=1)) if len(rarr) > 1 else None,
        "icir_weekly": (float(np.mean(rarr) / np.std(rarr, ddof=1)) if len(rarr) > 1 and np.std(rarr, ddof=1) > 0 else None),
        "positive_rate": float(np.mean(rarr > 0)) if len(rarr) else None,
        "mean_names": float(np.mean(n_names)) if n_names else None,
        "hac_t": rt.get("hac_t"),
        "hac_p_approx": rt.get("hac_p_approx"),
        "hac_lag": int(hac_lag),
        "yearly": {
            y: {"rank_ic": float(np.mean(v["rank_ic"])) if v["rank_ic"] else None, "ic": float(np.mean(v["ic"])) if v["ic"] else None, "n_dates": len(v["rank_ic"])}
            for y, v in sorted(yearly.items())
        },
    }
    ic_summary = {
        "n_dates": int(len(parr)),
        "mean_ic": float(np.mean(parr)) if len(parr) else None,
        "std_ic": float(np.std(parr, ddof=1)) if len(parr) > 1 else None,
        "ic_ir": (float(np.mean(parr) / np.std(parr, ddof=1)) if len(parr) > 1 and np.std(parr, ddof=1) > 0 else None),
        "positive_rate": float(np.mean(parr > 0)) if len(parr) else None,
        "hac_t": pt.get("hac_t"),
        "hac_p_approx": pt.get("hac_p_approx"),
    }
    series = {
        "dates": used_dates,
        "rank_ic": [float(x) for x in rarr],
        "ic": [float(x) for x in parr],
    }
    return {"rank_ic": rank_summary, "ic": ic_summary, "series": series}, series


def quantiles(
    feature_signal: np.ndarray,
    fwd_signal: np.ndarray,
    elig_signal: np.ndarray,
    mask_dates: np.ndarray,
    *,
    n_groups: int = 10,
    min_names: int = 50,
    horizon_days: int | None = None,
    frequency: str = "weekly",
    signal_spacing_days: int | None = None,
) -> dict[str, Any]:
    return _quantile_analysis(
        feature_signal, fwd_signal, elig_signal, mask_dates,
        n_groups=int(n_groups), min_names=int(min_names), direction_low_first=True,
        horizon_days=horizon_days, frequency=frequency,
        signal_spacing_days=signal_spacing_days,
    )


def daily_summary(
    daily: pl.DataFrame,
    *,
    initial_capital: float,
    risk_free_rate: float = 0.0,
    windows_months: tuple[int, ...] = (12, 36),
) -> dict[str, Any]:
    """Rolling metrics, monthly returns, and active return stats from engine daily output."""
    if daily is None or daily.height < 3:
        return {}
    dates = daily["date"].to_list()
    nav = daily["nav"].to_numpy().astype(np.float64)
    out: dict[str, Any] = {
        "monthly_returns": monthly_returns(dates, nav, initial=initial_capital),
        "rolling_metrics": rolling_metrics(dates, nav, windows_months=windows_months),
    }
    if "benchmark_ew_nav" in daily.columns:
        ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
        ex = np.diff(nav) / nav[:-1] - np.diff(ew) / ew[:-1]
        ok = np.isfinite(ex)
        if ok.sum() > 5:
            ann = float(np.mean(ex[ok]) * 252.0 - risk_free_rate)
            te = float(np.std(ex[ok], ddof=1) * math.sqrt(252.0))
            out["active_vs_ew"] = {
                "excess_annualized_vs_ew": ann,
                "excess_annualized_vs_ew_definition": (
                    "252 * mean(daily strategy return - daily EW return): arithmetic annualized mean daily "
                    "active return, NOT the difference of annualized (CAGR) returns"
                ),
                "tracking_error_vs_ew": te,
                "information_ratio_vs_ew": ann / te if te > 0 else None,
                "hit_rate_vs_ew": float(np.mean(ex[ok] > 0)),
                "hac_t_daily_excess": hac_t(ex[ok], lag=5).get("hac_t"),
            }
    return out


def capacity_diagnostic(daily: pl.DataFrame, metrics: dict[str, Any]) -> dict[str, Any]:
    """Model-conditional capacity/turnover diagnostic from engine daily output.

    NOT real capacity: no calibrated market impact, no opening-auction volume.
    """
    out: dict[str, Any] = {"note": "model-conditional diagnostic; not real capacity (no calibrated impact/auction volume)"}
    if daily is None or daily.height == 0:
        return out
    nav = daily["nav"].to_numpy().astype(np.float64)
    mean_nav = float(np.mean(nav)) if len(nav) else 0.0
    if "traded_notional" in daily.columns:
        tn = daily["traded_notional"].to_numpy().astype(np.float64)
        out.update({
            "avg_daily_traded_notional": float(np.mean(tn)),
            "max_daily_traded_notional": float(np.max(tn)),
            "avg_daily_turnover_ratio": float(np.mean(tn / np.maximum(nav, 1e-9))),
            "annualized_one_way_turnover_ratio": float(np.sum(tn) / max(mean_nav, 1e-9)),
        })
    if "total_costs" in metrics:
        out["total_costs"] = metrics.get("total_costs")
    if "turnover_annualized" in metrics:
        out["turnover_annualized"] = metrics.get("turnover_annualized")
    return out


def exposure_analysis(
    signal_rows: list[int],
    signal_matrix: np.ndarray,
    elig_rows: np.ndarray,
    *,
    style_mats: dict[str, np.ndarray],
    industry_codes: np.ndarray | None,
    industry_labels: list[str] | None,
    top_n: int,
    direction: str,
    dates: list[str] | None = None,
) -> dict[str, Any]:
    """Selected-portfolio style percentile and industry exposure diagnostics."""
    ascending = direction == "ascending"
    per_date: list[dict[str, Any]] = []
    agg_vals: dict[str, list[float]] = {k: [] for k in style_mats}
    ind_weight: dict[str, float] = {}
    n_dates = signal_matrix.shape[0]
    for i in range(n_dates):
        ok = elig_rows[i] & np.isfinite(signal_matrix[i])
        if int(ok.sum()) < max(int(top_n), 1):
            continue
        cols = np.flatnonzero(ok)
        vals = signal_matrix[i][cols]
        order = np.argsort(vals, kind="mergesort")
        if not ascending:
            order = order[::-1]
        chosen = cols[order[: min(int(top_n), len(cols))]]
        row: dict[str, Any] = {"n": int(len(chosen))}
        for name, mat in style_mats.items():
            univ = mat[i][ok]
            univ = univ[np.isfinite(univ)]
            sel = mat[i][chosen]
            sel = sel[np.isfinite(sel)]
            if len(univ) > 5 and len(sel) > 0:
                med = float(np.median(sel))
                pct = float(np.mean(univ <= med))
                row[f"{name}_median_pct"] = pct
                agg_vals[name].append(pct)
        if industry_codes is not None:
            codes = industry_codes[i][chosen]
            for c in codes:
                if int(c) <= 0:
                    continue
                lab = industry_labels[int(c)] if industry_labels and int(c) < len(industry_labels) else str(int(c))
                ind_weight[lab] = ind_weight.get(lab, 0.0) + 1.0 / max(len(chosen), 1)
        per_date.append(row)
    n_sel_dates = max(len(per_date), 1)
    top_ind = sorted(ind_weight.items(), key=lambda kv: -kv[1])[:8]
    return {
        "direction": direction,
        "top_n": int(top_n),
        "n_rebalance_dates": len(per_date),
        "exposure_percentile_vs_universe": {
            k: {
                "mean": float(np.mean(v)) if v else None,
                "p10": float(np.quantile(v, 0.10)) if v else None,
                "p90": float(np.quantile(v, 0.90)) if v else None,
                "n": len(v),
            }
            for k, v in agg_vals.items()
        },
        "industry_weight_avg": {k: v / n_sel_dates for k, v in sorted(ind_weight.items(), key=lambda kv: -kv[1])},
        "top_industries": [{"industry": k, "avg_weight": v / n_sel_dates} for k, v in top_ind],
        "industry_note": "PIT CSRC snapshots; unknown industry (code 0) excluded from industry_weight_avg; early years have limited coverage",
    }


def style_attribution(
    signal_matrix: np.ndarray,
    elig_rows: np.ndarray,
    fwd_rows: np.ndarray,
    *,
    style_mats: dict[str, np.ndarray],
    industry_codes: np.ndarray | None,
    n_industries: int,
    top_n: int,
    direction: str,
) -> dict[str, Any]:
    """Approximate weekly cross-sectional ridge-stabilised style/industry attribution."""
    ascending = direction == "ascending"
    names = sorted(style_mats)
    contrib: dict[str, list[float]] = {n: [] for n in names}
    contrib["industry"] = []
    contrib["market"] = []
    contrib["specific"] = []
    active_series: list[float] = []
    port_series: list[float] = []
    n_used = 0
    for i in range(signal_matrix.shape[0]):
        ok = elig_rows[i] & np.isfinite(signal_matrix[i]) & np.isfinite(fwd_rows[i])
        for n in names:
            ok &= np.isfinite(style_mats[n][i])
        if int(ok.sum()) < 100:
            continue
        cols = np.flatnonzero(ok)
        r = fwd_rows[i][cols].astype(np.float64)
        x_parts = []
        for n in names:
            v = _rank01_row(style_mats[n][i][cols])
            x_parts.append(v - np.mean(v))
        n_ind = 0
        if industry_codes is not None and n_industries > 0:
            for k in range(1, n_industries + 1):
                v = (industry_codes[i][cols] == k).astype(np.float64)
                if v.sum() > 0 and v.sum() < len(cols):
                    x_parts.append(v - np.mean(v))
                    n_ind += 1
        if not x_parts:
            continue
        X = np.column_stack(x_parts)
        try:
            beta = np.linalg.solve(X.T @ X + 1e-6 * np.eye(X.shape[1]), X.T @ r)
        except np.linalg.LinAlgError:
            continue
        sel_vals = signal_matrix[i][cols]
        order = np.argsort(sel_vals, kind="mergesort")
        if not ascending:
            order = order[::-1]
        pick = order[: min(int(top_n), len(cols))]
        port_mean = float(np.mean(r[pick]))
        univ_mean = float(np.mean(r))
        act = port_mean - univ_mean
        diff = []
        for n in names:
            vv = _rank01_row(style_mats[n][i][cols])
            diff.append(float(np.mean(vv[pick]) - np.mean(vv)))
        if n_ind:
            for k in range(1, n_industries + 1):
                v = (industry_codes[i][cols] == k).astype(np.float64)
                if v.sum() > 0 and v.sum() < len(cols):
                    diff.append(float(np.mean(v[pick]) - np.mean(v)))
        # align diff length with X columns (defensive)
        if len(diff) != X.shape[1]:
            continue
        fac_contrib = np.asarray(diff) * beta
        for j, n in enumerate(names):
            contrib[n].append(float(fac_contrib[j]))
        contrib["industry"].append(float(np.sum(fac_contrib[len(names):])) if n_ind else 0.0)
        predicted = float(np.sum(fac_contrib))
        contrib["market"].append(0.0)
        contrib["specific"].append(float(act - predicted))
        active_series.append(float(act))
        port_series.append(float(port_mean))
        n_used += 1
    totals = {k: float(np.sum(v)) for k, v in contrib.items()}
    active_sum = float(np.sum(active_series)) if active_series else None
    return {
        "method": "weekly cross-sectional ridge-stabilised regression on rank exposures with demeaned portfolio exposure contributions; approximate arithmetic sum of weekly active return contributions",
        "n_dates": n_used,
        "total_weekly_active_return_sum": active_sum,
        "portfolio_mean_weekly_return_sum": float(np.sum(port_series)) if port_series else None,
        "contributions_sum": totals,
        "mean_weekly_active_return": float(np.mean(active_series)) if active_series else None,
        "specific_share_of_active_sum": (totals.get("specific", 0.0) / active_sum) if active_sum not in (None, 0.0) and abs(active_sum) > 1e-12 else None,
        "note": "specific residual is unexplained, not alpha; approximate, not a risk-model attribution",
    }


def block_bootstrap(series: list[float] | np.ndarray, *, block: int = 20, n_boot: int = 500, seed: int = 0) -> dict[str, Any]:
    out = _block_bootstrap_t(np.asarray(series, dtype=np.float64), block=int(block), n_boot=int(n_boot), seed=int(seed))
    return out


def permutation_test(series: list[float] | np.ndarray, *, n_perm: int = 1000, seed: int = 0) -> dict[str, Any]:
    """Two-sided sign-flip permutation test of the mean of a series."""
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 5:
        return {"n_obs": int(n), "observed_mean": float(np.mean(x)) if n else None, "p_value": None, "n_perm": int(n_perm)}
    obs = float(np.mean(x))
    rng = np.random.default_rng(int(seed))
    signs = rng.choice(np.array([-1.0, 1.0]), size=(int(n_perm), n))
    means = (signs * x[None, :]).mean(axis=1)
    p = float(np.mean(np.abs(means) >= abs(obs)))
    return {"n_obs": int(n), "observed_mean": obs, "p_value": min(1.0, p), "n_perm": int(n_perm), "seed": int(seed), "method": "two-sided sign-flip permutation"}


def multiple_testing(p_values: list[float | None], *, alpha: float = 0.05) -> dict[str, Any]:
    q = bh_fdr(p_values)
    return {
        "method": "Benjamini-Hochberg FDR",
        "alpha": float(alpha),
        "n_tests": int(len(p_values)),
        "n_finite": int(sum(1 for p in p_values if p is not None and math.isfinite(float(p)))),
        "p_values": p_values,
        "q_values": q,
        "n_significant_q_le_alpha": int(sum(1 for v in q if v is not None and v <= alpha)),
    }


def bootstrap_ic_ci(series: dict[str, list[float]], *, block: int = 8, n_boot: int = 500, seed: int = 0) -> dict[str, Any]:
    out = {}
    for key in ("rank_ic", "ic"):
        vals = series.get(key) or []
        if len(vals) >= block * 2:
            out[key] = _block_bootstrap_t(np.asarray(vals, dtype=np.float64), block=block, n_boot=n_boot, seed=seed)
    return out


__all__ = [
    "bootstrap_ic_ci",
    "block_bootstrap",
    "capacity_diagnostic",
    "daily_summary",
    "eligible_mask",
    "exposure_analysis",
    "label_valid_mask",
    "label_vector",
    "multiple_testing",
    "permutation_test",
    "quantiles",
    "rank_ic_analysis",
    "signal_schedule",
    "style_attribution",
]
