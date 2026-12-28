"""Generic paper-replication analytics (no paper-specific branching).

Monthly aggregation (calendar month-end trading dates), formation/holding
calendar, overlapping portfolios, quantile long-short spreads, univariate and
bivariate (independent/conditional) sorts, Fama-MacBeth cross-sectional
regressions with Newey-West/HAC inference, monotonicity, rolling stability and
sub-period analysis. Theoretical long-short spreads are evaluation analytics,
never tradable portfolios; tradable long-only runs use the Phase 2/3 engine.

Monthly returns use total-return adjusted close at calendar month-end trading
rows. Missing/delisted bars are excluded from group means (no forward fill);
this is a documented approximation to delisting-aware monthly accounting.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import resource
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.agent.study_common import hac_t
from quantlab.engine import analytics as an
from quantlab.engine.expressions import EvalContext, evaluate_dense, normalize_expression
from quantlab.experiments.low_liquidity_research import load_research_panel
from quantlab.timeutil import parse_date

OVERLAY_REL = "research/phase3_5/remediation/float_shares_remediated.parquet"


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return [_clean(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _peak_rss_mb() -> float:
    try:
        rss = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return round(rss / (1024.0 * 1024.0), 2) if sys.platform == "darwin" else round(rss / 1024.0, 2)
    except Exception:  # noqa: BLE001
        return 0.0


# ------------------------------------------------------------- monthly panel
def month_end_indices(panel: Any, start: dt.date, end: dt.date) -> list[int]:
    """Last trading row of each calendar month inside [start, end]."""
    rows: dict[tuple[int, int], int] = {}
    for i, d in enumerate(panel.calendar):
        if start <= d <= end:
            rows[(d.year, d.month)] = i
    return [rows[k] for k in sorted(rows)]


def _dense_avg_amount20(panel: Any) -> np.ndarray:
    amt = np.where(panel.valid, panel.amount.astype(np.float64), np.nan)
    out = np.full_like(amt, np.nan)
    if amt.shape[0] >= 20:
        win = np.lib.stride_tricks.sliding_window_view(amt, 20, axis=0)
        with np.errstate(all="ignore"):
            import warnings

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                mean20 = np.nanmean(win, axis=2)
        out[19:] = mean20
    return out


def eligible_month_mask(panel: Any, universe: dict[str, Any], me_rows: list[int]) -> np.ndarray:
    cap = None
    if float(universe.get("min_market_cap", 0.0)) > 0 or float(universe.get("max_market_cap", 0.0)) > 0:
        cap = np.asarray(EvalContext(panel).field("market_cap"), dtype=np.float64)
    amt = _dense_avg_amount20(panel) if float(universe.get("min_avg_amount_20", 0.0)) > 0 else None
    mask = an.eligible_mask(panel, universe, market_cap_dense=cap, avg_amount20_dense=amt)
    return mask[np.asarray(me_rows, dtype=np.int64)] if me_rows else np.zeros((0, panel.n_syms), dtype=bool)


def monthly_close_matrix(panel: Any, me_rows: list[int]) -> np.ndarray:
    if not me_rows:
        return np.zeros((0, panel.n_syms), dtype=np.float64)
    c = panel.adj_close[np.asarray(me_rows, dtype=np.int64)].astype(np.float64)
    v = panel.valid[np.asarray(me_rows, dtype=np.int64)]
    return np.where(v & np.isfinite(c) & (c > 0), c, np.nan)


def monthly_returns(close_me: np.ndarray) -> np.ndarray:
    """monthly_ret[m] = close[m]/close[m-1]-1 (month-0 row NaN)."""
    out = np.full_like(close_me, np.nan)
    if close_me.shape[0] > 1:
        with np.errstate(all="ignore"):
            out[1:] = np.where((close_me[:-1] > 0) & np.isfinite(close_me[1:]), close_me[1:] / close_me[:-1] - 1.0, np.nan)
    return out


def formation_return_signal(close_me: np.ndarray, J: int, skip: int = 0) -> np.ndarray:
    """J-month cumulative return ending ``skip`` months before formation row.

    Row m of the output = close[m-skip]/close[m-skip-J] - 1 (NaN when missing).
    """
    M = close_me.shape[0]
    out = np.full_like(close_me, np.nan)
    for m in range(M):
        e = m - int(skip)
        s = e - int(J)
        if s < 0:
            continue
        with np.errstate(all="ignore"):
            out[m] = np.where((close_me[s] > 0) & np.isfinite(close_me[e]), close_me[e] / close_me[s] - 1.0, np.nan)
    return out


def shift_signal(signal: np.ndarray, lag: int) -> np.ndarray:
    if lag <= 0:
        return signal
    out = np.full_like(signal, np.nan)
    if lag < signal.shape[0]:
        out[lag:] = signal[:-lag]
    return out


# ------------------------------------------------------------- statistics
def _series_stats(series: np.ndarray, *, hac_lag: int = 4, periods_per_year: int = 12) -> dict[str, Any]:
    x = np.asarray(series, dtype=np.float64)
    ok = np.isfinite(x)
    vals = x[ok]
    n = int(len(vals))
    if n == 0:
        return {"n_months": 0, "mean_monthly": None, "hac_t": None, "hac_p_approx": None}
    mu = float(np.mean(vals))
    sd = float(np.std(vals, ddof=1)) if n > 1 else None
    hac = hac_t(vals, lag=int(hac_lag))
    cum = float(np.prod(1.0 + vals) - 1.0)
    equity = np.cumprod(1.0 + vals)
    peak = np.maximum.accumulate(np.r_[1.0, equity])
    mdd = float(np.min(np.r_[1.0, equity] / peak - 1.0)) if n else None
    return {
        "n_months": n,
        "mean_monthly": mu,
        "median_monthly": float(np.median(vals)),
        "std_monthly": sd,
        "annualized_return_compound": float((1.0 + mu) ** periods_per_year - 1.0) if mu > -1 else None,
        "annualized_return_linear": float(mu * periods_per_year),
        "annualized_volatility": float(sd * math.sqrt(periods_per_year)) if sd is not None else None,
        "sharpe_annualized_rf0": float(mu / sd * math.sqrt(periods_per_year)) if sd and sd > 0 else None,
        "max_drawdown_monthly": mdd,
        "cumulative_return": cum,
        "hit_rate_positive": float(np.mean(vals > 0)),
        "hac_lag": int(hac_lag),
        "hac_t": hac.get("hac_t"),
        "hac_p_approx": hac.get("hac_p_approx"),
        "plain_t": float(mu / (sd / math.sqrt(n))) if sd and sd > 0 and n > 1 else None,
    }


def _spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 3:
        return None
    x = np.asarray(a, dtype=np.float64)
    y = np.asarray(b, dtype=np.float64)
    rx = _rank01_simple(x)
    ry = _rank01_simple(y)
    if np.std(rx) <= 0 or np.std(ry) <= 0:
        return None
    return float(np.corrcoef(rx, ry)[0, 1])


def _rank01_simple(v: np.ndarray) -> np.ndarray:
    order = np.argsort(v, kind="mergesort")
    ranks = np.empty(len(v), dtype=np.float64)
    ranks[order] = np.arange(len(v), dtype=np.float64)
    return ranks


def assign_quantiles(signal_row: np.ndarray, elig_row: np.ndarray, n_groups: int, min_names: int) -> np.ndarray:
    """Equal-count ascending groups 1..n_groups over eligible finite names."""
    out = np.full(signal_row.shape, np.nan, dtype=np.float64)
    ok = elig_row & np.isfinite(signal_row)
    n = int(ok.sum())
    if n < max(int(min_names), int(n_groups)):
        return out
    cols = np.flatnonzero(ok)
    vals = signal_row[cols]
    order = np.argsort(vals, kind="mergesort")
    gid = np.empty(n, dtype=np.float64)
    gid[order] = np.floor(np.arange(n) * int(n_groups) / n).astype(int) + 1
    out[cols] = gid
    return out


# ------------------------------------------------------------- analyses
def overlapping_analysis(
    signal_monthly: np.ndarray,
    monthly_ret: np.ndarray,
    elig_monthly: np.ndarray,
    *,
    holding_months: int = 1,
    n_quantiles: int = 10,
    direction: str = "high_long",
    min_names: int = 50,
    hac_lag: int | None = None,
    weight: str = "equal_weight",
    cap_monthly: np.ndarray | None = None,
) -> dict[str, Any]:
    """Overlapping formation-month portfolios held K months (equal-weight cohorts).

    Each formation month m selects stocks by signal at row m; each cohort earns
    the equal-weight mean of realized monthly returns in months m+1..m+K.
    The strategy monthly series at month u averages active cohorts formed in
    u-K..u-1 (overlapping portfolios). Cohorts are equal-weight rebalanced
    monthly within the cohort (documented approximation to buy-and-hold).
    """
    M, S = monthly_ret.shape
    K = int(holding_months)
    G = int(n_quantiles)
    if M < 3:
        return {"holding_months": K, "n_quantiles": G, "note": "insufficient months"}
    # cohort returns: sum and count per group per target month
    def _wmean(r: np.ndarray, cols: np.ndarray, cap_row: np.ndarray | None) -> float | None:
        if len(cols) == 0:
            return None
        rv = r[cols]
        ok = np.isfinite(rv)
        if weight == "cap_weight":
            if cap_row is None:
                return None
            wv = cap_row[cols]
            ok &= np.isfinite(wv) & (wv > 0)
            if not ok.any():
                return None
            wv = wv[ok]
            return float(np.sum(wv * rv[ok]) / np.sum(wv))
        if not ok.any():
            return None
        return float(np.mean(rv[ok]))

    grp_sum = np.zeros((G + 1, M), dtype=np.float64)
    grp_cnt = np.zeros((G + 1, M), dtype=np.float64)
    ls_sum = np.zeros(M, dtype=np.float64)
    ls_cnt = np.zeros(M, dtype=np.float64)
    cohort_active = np.zeros(M, dtype=np.float64)
    long_g, short_g = (G, 1) if direction == "high_long" else (1, G)
    n_formations = 0
    selected_sizes: list[int] = []
    for m in range(M - 1):
        elig = elig_monthly[m]
        gid = assign_quantiles(signal_monthly[m], elig, G, min_names)
        if not np.isfinite(gid).any():
            continue
        n_formations += 1
        selected_sizes.append(int(np.isfinite(gid).sum()))
        for h in range(1, K + 1):
            mm = m + h
            if mm >= M:
                break
            r = monthly_ret[mm]
            cap_row = cap_monthly[m] if cap_monthly is not None else None
            for g in range(1, G + 1):
                cols = np.flatnonzero(gid == g)
                gm = _wmean(r, cols, cap_row)
                if gm is None:
                    continue
                grp_sum[g, mm] += gm
                grp_cnt[g, mm] += 1.0
            lc = np.flatnonzero(gid == long_g)
            sc = np.flatnonzero(gid == short_g)
            lm = _wmean(r, lc, cap_row)
            sm = _wmean(r, sc, cap_row)
            if lm is not None and sm is not None:
                ls_sum[mm] += lm - sm
                ls_cnt[mm] += 1.0
            cohort_active[mm] += 1.0
    lag = int(hac_lag) if hac_lag is not None else max(K - 1, 1)
    group_series: dict[str, np.ndarray] = {}
    group_stats: dict[str, Any] = {}
    for g in range(1, G + 1):
        series = np.where(grp_cnt[g] > 0, grp_sum[g] / np.maximum(grp_cnt[g], 1.0), np.nan)
        group_series[str(g)] = series
        group_stats[str(g)] = {**_series_stats(series, hac_lag=lag), "label": ("lowest" if g == 1 else "highest" if g == G else f"q{g}")}
    ls_series = np.where(ls_cnt > 0, ls_sum / np.maximum(ls_cnt, 1.0), np.nan)
    ls_stats = _series_stats(ls_series, hac_lag=lag)
    means = [group_stats[str(g)]["mean_monthly"] for g in range(1, G + 1)]
    mono_spearman = _spearman(list(range(1, G + 1)), [m if m is not None else np.nan for m in means]) if all(m is not None for m in means) else None
    mono_pearson = None
    if all(m is not None for m in means):
        mono_pearson = float(np.corrcoef(np.arange(1, G + 1), np.asarray(means, dtype=np.float64))[0, 1]) if np.std(means) > 0 else None
    return {
        "holding_months": K,
        "n_quantiles": G,
        "direction": direction,
        "long_group": long_g,
        "short_group": short_g,
        "weighting": weight,
        "weighting_note": "equal-weight within each formation cohort; monthly rebalanced inside cohort (approximation to buy-and-hold); overlapping cohorts averaged each month",
        "n_formations": n_formations,
        "avg_names_per_formation": float(np.mean(selected_sizes)) if selected_sizes else None,
        "hac_lag": lag,
        "quantile_mean_monthly": {str(g): group_stats[str(g)]["mean_monthly"] for g in range(1, G + 1)},
        "quantile_stats": group_stats,
        "long_short": {"name": "theoretical_long_short_spread", "note": "theoretical evaluation spread; not a tradable portfolio (shorting constrained in A-shares)", **ls_stats},
        "monotonicity": {"spearman_group_vs_return": mono_spearman, "pearson_group_vs_return": mono_pearson},
        "monthly_series": {"long_short": [None if not np.isfinite(x) else float(x) for x in ls_series]},
        "group_monthly_series": {str(g): [None if not np.isfinite(x) else float(x) for x in group_series[str(g)]] for g in range(1, G + 1)},
        "_ls_series": ls_series,
        "_group_series": group_series,
    }


def subperiod_analysis(series: np.ndarray, dates: list[dt.date], splits: list[dict[str, str]] | None = None, *, hac_lag: int = 4) -> list[dict[str, Any]]:
    if not splits:
        splits = _default_period_splits(dates)
    out = []
    for sp in splits:
        s, e = parse_date(sp["start"]), parse_date(sp["end"])
        mask = np.array([s <= d <= e for d in dates])
        vals = np.asarray(series, dtype=np.float64)[mask]
        st = _series_stats(vals, hac_lag=hac_lag)
        out.append({"name": sp.get("name") or f"{sp['start']}..{sp['end']}", "start": sp["start"], "end": sp["end"], **st})
    return out


def _default_period_splits(dates: list[dt.date]) -> list[dict[str, str]]:
    spans = [("2016_2019", "2016-01-01", "2019-12-31"), ("2020_2022", "2020-01-01", "2022-12-31"), ("2023_2025", "2023-01-01", "2025-12-31")]
    if not dates:
        return []
    out = []
    for name, s, e in spans:
        if any(parse_date(s) <= d <= parse_date(e) for d in dates):
            out.append({"name": name, "start": s, "end": e})
    return out


def rolling_stability(series: np.ndarray, dates: list[dt.date], *, window_months: int = 24) -> dict[str, Any]:
    x = np.asarray(series, dtype=np.float64)
    n = len(x)
    w = int(window_months)
    if n < w:
        return {"window_months": w, "n_windows": 0}
    means, ts, ends = [], [], []
    for i in range(n - w + 1):
        win = x[i: i + w]
        win = win[np.isfinite(win)]
        if len(win) < max(3, w // 2):
            continue
        st = _series_stats(win, hac_lag=1)
        means.append(st["mean_monthly"])
        ts.append(st["hac_t"])
        ends.append(dates[i + w - 1].isoformat() if i + w - 1 < len(dates) else None)
    return {
        "window_months": w,
        "n_windows": len(means),
        "mean_of_window_means": float(np.mean(means)) if means else None,
        "min_window_mean": float(np.min(means)) if means else None,
        "max_window_mean": float(np.max(means)) if means else None,
        "fraction_windows_positive": float(np.mean(np.asarray(means) > 0)) if means else None,
        "min_window_hac_t": float(np.nanmin(ts)) if ts else None,
        "max_window_hac_t": float(np.nanmax(ts)) if ts else None,
        "window_end_dates": ends,
    }


def univariate_sort(signal_monthly: np.ndarray, monthly_ret: np.ndarray, elig_monthly: np.ndarray, *, n_quantiles: int = 10, direction: str = "high_long", min_names: int = 50, hac_lag: int = 1, weight: str = "equal_weight", cap_monthly: np.ndarray | None = None) -> dict[str, Any]:
    """One-month-ahead quantile sort (non-overlapping) with HAC inference."""
    res = overlapping_analysis(signal_monthly, monthly_ret, elig_monthly, holding_months=1, n_quantiles=n_quantiles, direction=direction, min_names=min_names, hac_lag=hac_lag, weight=weight, cap_monthly=cap_monthly)
    return res


def bivariate_sort(
    signal_monthly: np.ndarray,
    control_monthly: np.ndarray,
    monthly_ret: np.ndarray,
    elig_monthly: np.ndarray,
    *,
    kind: str = "conditional",
    n_quantiles: int = 5,
    n_control_groups: int = 5,
    direction: str = "high_long",
    min_names: int = 50,
    hac_lag: int = 4,
) -> dict[str, Any]:
    """Bivariate sort: independent vs conditional (control first, then signal)."""
    if kind not in ("independent", "conditional"):
        raise ValueError("kind must be independent or conditional")
    M, S = monthly_ret.shape
    G, C = int(n_quantiles), int(n_control_groups)
    cell_sum = np.zeros((C + 1, G + 1), dtype=np.float64)
    cell_cnt = np.zeros((C + 1, G + 1), dtype=np.float64)
    ls_by_control = {c: np.full(M, np.nan) for c in range(1, C + 1)}
    overall_grp = {g: np.full(M, np.nan) for g in range(1, G + 1)}
    n_dates = 0
    long_g, short_g = (G, 1) if direction == "high_long" else (1, G)
    for m in range(M - 1):
        elig = elig_monthly[m]
        cg = assign_quantiles(control_monthly[m], elig, C, min_names)
        if not np.isfinite(cg).any():
            continue
        n_dates += 1
        r_next = monthly_ret[m + 1]
        if kind == "independent":
            sg = assign_quantiles(signal_monthly[m], elig, G, min_names)
            for c in range(1, C + 1):
                for g in range(1, G + 1):
                    cols = np.flatnonzero((cg == c) & (sg == g))
                    rv = r_next[cols]
                    rv = rv[np.isfinite(rv)]
                    if len(rv):
                        cell_sum[c, g] += float(np.mean(rv))
                        cell_cnt[c, g] += 1.0
            for g in range(1, G + 1):
                cols = np.flatnonzero(sg == g)
                rv = r_next[cols]
                rv = rv[np.isfinite(rv)]
                if len(rv):
                    overall_grp[g][m + 1] = float(np.mean(rv))
        else:
            for c in range(1, C + 1):
                in_c = elig & (cg == c)
                sg = assign_quantiles(signal_monthly[m], in_c, G, min_names)
                for g in range(1, G + 1):
                    cols = np.flatnonzero((cg == c) & (sg == g))
                    rv = r_next[cols]
                    rv = rv[np.isfinite(rv)]
                    if len(rv):
                        cell_sum[c, g] += float(np.mean(rv))
                        cell_cnt[c, g] += 1.0
                lcols = np.flatnonzero((cg == c) & (sg == long_g))
                scols = np.flatnonzero((cg == c) & (sg == short_g))
                lr, sr = r_next[lcols], r_next[scols]
                lr, sr = lr[np.isfinite(lr)], sr[np.isfinite(sr)]
                if len(lr) and len(sr):
                    ls_by_control[c][m + 1] = float(np.mean(lr) - np.mean(sr))
    cell_means = {}
    for c in range(1, C + 1):
        for g in range(1, G + 1):
            cell_means[f"c{c}_q{g}"] = float(cell_sum[c, g] / cell_cnt[c, g]) if cell_cnt[c, g] > 0 else None
    out: dict[str, Any] = {
        "kind": kind, "n_quantiles": G, "n_control_groups": C, "direction": direction,
        "n_dates": n_dates, "cell_mean_next_month_return": cell_means,
        "hac_lag": hac_lag,
        "note": "independent: control and signal quantiles assigned unconditionally; conditional: control quantiles first, then signal quantiles within each control group",
    }
    if kind == "conditional":
        if C:
            import warnings

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                ls_series = np.nanmean(np.vstack([ls_by_control[c] for c in range(1, C + 1)]), axis=0)
        else:
            ls_series = np.full(M, np.nan)
        out["conditional_long_short"] = {"name": "theoretical_long_short_spread", **{**_series_stats(ls_series, hac_lag=hac_lag), "note": "average of within-control-group long-short spreads"}}
        out["long_short_by_control_group"] = {f"c{c}": _series_stats(ls_by_control[c], hac_lag=hac_lag) for c in range(1, C + 1)}
        out["_ls_series"] = ls_series
    else:
        out["uncontrolled_quantile_stats"] = {str(g): _series_stats(overall_grp[g], hac_lag=hac_lag) for g in range(1, G + 1)}
    return out


def fama_macbeth_monthly(
    monthly_ret: np.ndarray,
    exposures: dict[str, np.ndarray],
    elig_monthly: np.ndarray,
    *,
    variable_names: list[str],
    hac_lag: int = 4,
    standardize: str = "rank",
    min_names: int = 50,
    industry_codes: np.ndarray | None = None,
) -> dict[str, Any]:
    """Fama-MacBeth: per-month cross-sectional OLS, time-series mean + HAC t."""
    M, S = monthly_ret.shape
    names = list(exposures)
    betas: dict[str, list[float]] = {n: [] for n in names}
    r2s: list[float] = []
    ns: list[int] = []
    for m in range(M - 1):
        ok = elig_monthly[m] & np.isfinite(monthly_ret[m + 1])
        for n in names:
            ok &= np.isfinite(exposures[n][m])
        if industry_codes is not None:
            ok &= np.isfinite(industry_codes[m])
        n_ok = int(ok.sum())
        if n_ok < max(int(min_names), len(names) + 3):
            continue
        y = monthly_ret[m + 1][ok].astype(np.float64)
        cols = [np.ones(n_ok)]
        for n in names:
            v = exposures[n][m][ok].astype(np.float64)
            if standardize == "rank":
                r = _rank01_simple(v)
                v = (r - np.mean(r)) / (np.std(r) if np.std(r) > 0 else 1.0)
            cols.append(v)
        if industry_codes is not None:
            codes = industry_codes[m][ok]
            for c in sorted(set(int(x) for x in codes if int(x) > 0)):
                d = (codes == c).astype(np.float64)
                if 0 < d.sum() < n_ok:
                    cols.append(d)
        X = np.column_stack(cols)
        try:
            beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        except np.linalg.LinAlgError:
            continue
        resid = y - X @ beta
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = 1.0 - float(np.sum(resid ** 2)) / ss_tot if ss_tot > 0 else None
        if industry_codes is None:
            for j, n in enumerate(names):
                betas[n].append(float(beta[j + 1]))
        else:
            for j, n in enumerate(names):
                betas[n].append(float(beta[j + 1]))
        r2s.append(r2 if r2 is not None else np.nan)
        ns.append(n_ok)
    summary: dict[str, Any] = {}
    for n in names:
        arr = np.asarray(betas[n], dtype=np.float64)
        arr = arr[np.isfinite(arr)]
        hac = hac_t(arr, lag=int(hac_lag))
        summary[n] = {
            "n_months": int(len(arr)),
            "mean_beta": float(np.mean(arr)) if len(arr) else None,
            "std_beta": float(np.std(arr, ddof=1)) if len(arr) > 1 else None,
            "t_plain": float(np.mean(arr) / (np.std(arr, ddof=1) / math.sqrt(len(arr)))) if len(arr) > 1 and np.std(arr, ddof=1) > 0 else None,
            "hac_t": hac.get("hac_t"),
            "hac_p_approx": hac.get("hac_p_approx"),
            "hac_lag": int(hac_lag),
            "fraction_positive": float(np.mean(arr > 0)) if len(arr) else None,
        }
    return {
        "method": "Fama-MacBeth: monthly cross-sectional OLS (intercept; exposures rank-standardized by default; optional industry dummies); time-series mean with Newey-West/HAC t",
        "standardize": standardize,
        "variables": summary,
        "n_dates": len(ns),
        "mean_r2": float(np.nanmean(r2s)) if r2s else None,
        "avg_names": float(np.mean(ns)) if ns else None,
        "hac_lag": int(hac_lag),
        "note": "monthly cross-sectional regression of next-month return on formation-month exposures",
    }


# ----------------------------------------------------------- runner
def _expression_dense(expr_map: dict[str, Any], panel: Any, ctx: EvalContext) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for name, src in expr_map.items():
        ast = normalize_expression(src)
        out[name] = np.asarray(evaluate_dense(ast, panel), dtype=np.float64)
    return out


def run_methodology(
    settings_or_store: Any,
    methodology: dict[str, Any],
    *,
    paper_id: str | None = None,
    output_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Execute generic paper methodology analyses declared in config."""
    t0 = time.perf_counter()
    store = getattr(settings_or_store, "store", settings_or_store)
    settings = getattr(settings_or_store, "settings", settings_or_store)
    data_cfg = methodology.get("data") or {}
    start = parse_date(data_cfg.get("start") or "2016-01-01")
    end = parse_date(data_cfg.get("end") or "2025-12-31")
    warmup = int(data_cfg.get("warmup_days", 400))
    overlay = None
    if data_cfg.get("float_shares_overlay", True):
        op = Path(settings.artifacts_dir) / OVERLAY_REL
        if op.exists():
            from quantlab.data.remediation import load_overlay

            overlay = load_overlay(op)
    panel = load_research_panel(
        store, start_date=start, end_date=end, warmup_calendar_days=warmup,
        label_buffer_days=int(data_cfg.get("label_buffer_days", 40)), float_shares_overlay=overlay,
    )
    ctx = EvalContext(panel)
    universe = methodology.get("universe") or {"markets": ["SH", "SZ"], "exclude_st": True, "st_mode": "research", "exclude_suspended": True, "exclude_zero_volume": True, "min_listing_days": 250}
    # month-end grid includes warmup history for formation returns, while strategy
    # returns/eligibility are restricted to the requested in-window months
    all_me_rows = month_end_indices(panel, panel.calendar[0], end)
    all_close_me = monthly_close_matrix(panel, all_me_rows)
    win_pos = [i for i, r in enumerate(all_me_rows) if panel.calendar[r] >= start]
    me_rows = [all_me_rows[i] for i in win_pos]
    me_dates = [panel.calendar[r] for r in me_rows]
    close_me = monthly_close_matrix(panel, me_rows)
    mret = monthly_returns(close_me)

    def _formation_signal_window(J: int, skip: int) -> np.ndarray:
        full_sig = formation_return_signal(all_close_me, J, skip)
        if not win_pos:
            return np.zeros((0, full_sig.shape[1]), dtype=np.float64)
        return full_sig[np.asarray(win_pos, dtype=np.int64)]
    elig = eligible_month_mask(panel, universe, me_rows)
    exprs = methodology.get("expressions") or {}
    dense = _expression_dense(exprs, panel, ctx)
    monthly_expr = {name: arr[np.asarray(me_rows, dtype=np.int64)] for name, arr in dense.items()}
    cap_monthly = None
    if any(str(a.get("weight") or a.get("weighting") or "equal_weight") == "cap_weight" for a in (methodology.get("analyses") or [])):
        cap_dense = np.asarray(ctx.field("market_cap"), dtype=np.float64)
        cap_monthly = cap_dense[np.asarray(me_rows, dtype=np.int64)] if me_rows else None
    results: dict[str, Any] = {"paper_id": paper_id, "data_version": panel.data_version, "window": {"start": str(start), "end": str(end)}, "n_months": len(me_rows), "month_end_dates": [d.isoformat() for d in me_dates], "universe": universe, "analyses": {}}
    for a in methodology.get("analyses") or []:
        aid = str(a.get("id") or a.get("type"))
        atype = str(a.get("type"))
        splits = a.get("subperiods") or None
        if atype == "overlapping_long_short":
            sig_cfg = a.get("signal")
            if sig_cfg == "formation_return" or isinstance(sig_cfg, dict):
                Js = list(a.get("formation_months") or [3, 6, 9, 12])
                Ks = list(a.get("holding_months") or [3, 6, 9, 12])
                Ss = list(a.get("skip_months") or [0, 1])
                table = []
                grid: dict[str, Any] = {}
                for J in Js:
                    for S in Ss:
                        sig = _formation_signal_window(int(J), int(S))
                        for K in Ks:
                            res = overlapping_analysis(
                                sig, mret, elig, holding_months=int(K),
                                n_quantiles=int(a.get("n_quantiles", 10)),
                                direction=str(a.get("direction", "high_long")),
                                min_names=int(a.get("min_names", 50)),
                                hac_lag=a.get("hac_lag"),
                                weight=str(a.get("weight") or a.get("weighting") or "equal_weight"),
                                cap_monthly=cap_monthly,
                            )
                            key = f"J{J}_K{K}_S{S}"
                            ls = res["long_short"]
                            row = {
                                "formation_months": int(J), "holding_months": int(K), "skip_months": int(S),
                                "long_short_mean_monthly": ls.get("mean_monthly"),
                                "long_short_hac_t": ls.get("hac_t"), "long_short_hac_p": ls.get("hac_p_approx"),
                                "long_short_annualized_return": ls.get("annualized_return_linear"),
                                "winner_mean_monthly": (res["quantile_stats"].get(str(res["long_group"])) or {}).get("mean_monthly"),
                                "loser_mean_monthly": (res["quantile_stats"].get(str(res["short_group"])) or {}).get("mean_monthly"),
                                "monotonicity_spearman": res["monotonicity"].get("spearman_group_vs_return"),
                                "n_formations": res.get("n_formations"),
                            }
                            table.append(row)
                            ls_series = res.pop("_ls_series", None)
                            res.pop("_group_series", None)
                            res["subperiods"] = subperiod_analysis(ls_series, me_dates, splits, hac_lag=max(int(K) - 1, 1)) if ls_series is not None else []
                            res["rolling_stability"] = rolling_stability(ls_series, me_dates, window_months=int(a.get("rolling_window_months", 24))) if ls_series is not None else {}
                            grid[key] = res
                results["analyses"][aid] = {"type": atype, "signal": "formation_return", "grid": grid, "summary_table": table}
            else:
                if sig_cfg not in monthly_expr:
                    raise KeyError(f"analysis {aid}: unknown signal {sig_cfg!r}")
                sig = monthly_expr[sig_cfg]
                skip = int(a.get("skip_months", 0))
                if skip:
                    sig = shift_signal(sig, skip)
                K = int(a.get("holding_months", 1))
                res = overlapping_analysis(
                    sig, mret, elig, holding_months=K,
                    n_quantiles=int(a.get("n_quantiles", 10)),
                    direction=str(a.get("direction", "high_long")),
                    min_names=int(a.get("min_names", 50)),
                    hac_lag=a.get("hac_lag"),
                    weight=str(a.get("weight") or a.get("weighting") or "equal_weight"),
                    cap_monthly=cap_monthly,
                )
                ls_series = res.pop("_ls_series", None)
                res.pop("_group_series", None)
                res["subperiods"] = subperiod_analysis(ls_series, me_dates, splits, hac_lag=max(K - 1, 1)) if ls_series is not None else []
                res["rolling_stability"] = rolling_stability(ls_series, me_dates, window_months=int(a.get("rolling_window_months", 24))) if ls_series is not None else {}
                results["analyses"][aid] = {"type": atype, "signal": sig_cfg, "hac_lag": res.get("hac_lag"), "result": res}
        elif atype == "univariate_sort":
            sig_cfg = a.get("signal")
            if sig_cfg == "formation_return" or isinstance(sig_cfg, dict):
                J = int(a.get("formation_months", 12))
                S = int(a.get("skip_months", 1))
                sig = _formation_signal_window(J, S)
                sig_label = f"formation_return_J{J}_S{S}"
            else:
                if sig_cfg not in monthly_expr:
                    raise KeyError(f"analysis {aid}: unknown signal {sig_cfg!r}")
                sig = monthly_expr[sig_cfg]
                skip = int(a.get("skip_months", 0))
                if skip:
                    sig = shift_signal(sig, skip)
                sig_label = str(sig_cfg)
            res = univariate_sort(
                sig, mret, elig,
                n_quantiles=int(a.get("n_quantiles", 10)),
                direction=str(a.get("direction", "high_long")),
                min_names=int(a.get("min_names", 50)),
                hac_lag=int(a.get("hac_lag", 1)),
                weight=str(a.get("weight") or a.get("weighting") or "equal_weight"),
                cap_monthly=cap_monthly,
            )
            ls_series = res.pop("_ls_series", None)
            res.pop("_group_series", None)
            res["subperiods"] = subperiod_analysis(ls_series, me_dates, splits, hac_lag=int(a.get("hac_lag", 1))) if ls_series is not None else []
            res["rolling_stability"] = rolling_stability(ls_series, me_dates, window_months=int(a.get("rolling_window_months", 24))) if ls_series is not None else {}
            results["analyses"][aid] = {"type": atype, "signal": sig_label, "result": res}
        elif atype == "bivariate_sort":
            sig_cfg = a.get("signal")
            ctl_cfg = a.get("control")
            if sig_cfg not in monthly_expr or ctl_cfg not in monthly_expr:
                raise KeyError(f"analysis {aid}: unknown signal/control expression")
            res = bivariate_sort(
                monthly_expr[sig_cfg], monthly_expr[ctl_cfg], mret, elig,
                kind=str(a.get("kind", "conditional")),
                n_quantiles=int(a.get("n_quantiles", 5)),
                n_control_groups=int(a.get("n_control_groups", 5)),
                direction=str(a.get("direction", "high_long")),
                min_names=int(a.get("min_names", 50)),
                hac_lag=int(a.get("hac_lag", 4)),
            )
            res.pop("_ls_series", None)
            results["analyses"][aid] = {"type": atype, "signal": sig_cfg, "control": ctl_cfg, "kind": res["kind"], "result": res}
        elif atype == "fama_macbeth":
            exposures: dict[str, np.ndarray] = {}

            def _exposure(v: Any, aid_: str = aid) -> tuple[str, np.ndarray]:
                if isinstance(v, dict) and v.get("kind") == "monthly_lag":
                    return str(v["name"]), shift_signal(mret, int(v.get("lag", 1)) - 1)
                if isinstance(v, dict) and v.get("kind") == "formation_return":
                    return str(v["name"]), _formation_signal_window(int(v.get("months", 12)), int(v.get("skip", 0)))
                if isinstance(v, str):
                    if v not in monthly_expr:
                        raise KeyError(f"analysis {aid_}: unknown variable expression {v!r}")
                    return v, monthly_expr[v]
                raise ValueError(f"analysis {aid_}: invalid variable {v!r}")

            for v in a.get("variables") or []:
                nm, arr = _exposure(v)
                exposures[nm] = arr

            for c in a.get("controls") or []:
                if isinstance(c, str) and c in ("log_market_cap", "market_cap", "amount_mean_20", "volatility_20", "reversal_20", "momentum_20"):
                    # allow canonical field/factor names directly as controls
                    from quantlab.engine.expressions import evaluate_dense, normalize_expression
                    if c == "log_market_cap":
                        arr = np.asarray(ctx.field("log_market_cap"), dtype=np.float64)[np.asarray(me_rows, dtype=np.int64)]
                    elif c == "market_cap":
                        arr = np.asarray(ctx.field("market_cap"), dtype=np.float64)[np.asarray(me_rows, dtype=np.int64)]
                    else:
                        arr = np.asarray(evaluate_dense(normalize_expression(f"existing_factor(factor=\"{c}\")"), panel), dtype=np.float64)[np.asarray(me_rows, dtype=np.int64)]
                    exposures[c] = arr
                    continue
                nm, arr = _exposure(c)
                exposures[nm] = arr
            ind = None
            if a.get("industry", False):
                ind = panel.industry_code[np.asarray(me_rows, dtype=np.int64)].astype(np.float64) if me_rows else None
            res = fama_macbeth_monthly(
                mret, exposures, elig, variable_names=list(exposures),
                hac_lag=int(a.get("hac_lag", 4)), standardize=str(a.get("standardize", "rank")),
                min_names=int(a.get("min_names", 50)), industry_codes=ind,
            )
            results["analyses"][aid] = {"type": atype, "result": res}
        elif atype in ("subperiod", "rolling_stability"):
            results["analyses"][aid] = {"type": atype, "note": "subperiod and rolling stability are computed inside each portfolio analysis when a series exists", "config": a}
        else:
            raise ValueError(f"unknown methodology analysis type {atype!r}")
    results["elapsed_seconds"] = round(time.perf_counter() - t0, 3)
    results["peak_memory_mb"] = _peak_rss_mb()
    results = _clean(results)
    if output_dir is not None:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        path = out / "methods_results.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(results, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(path)
        results["output_path"] = str(path)
    return results


__all__ = [
    "assign_quantiles", "bivariate_sort", "eligible_month_mask", "fama_macbeth_monthly",
    "formation_return_signal", "month_end_indices", "monthly_close_matrix", "monthly_returns",
    "overlapping_analysis", "rolling_stability", "run_methodology", "shift_signal",
    "subperiod_analysis", "univariate_sort",
]
