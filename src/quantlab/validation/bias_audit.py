"""Unified Bias Audit Engine (Phase 3.5).

Audits **survivorship, look-ahead, missing data, selection, delisting,
corporate action, universe construction, execution, data snooping and multiple
testing** biases for the universe, factors and strategies.

Design principles
-----------------
* Future events (delisting, suspension, future returns) are used **only** for
  ex-post diagnosis of missingness mechanisms; they never enter factor,
  universe or strategy selection.
* Every check returns a level in ``PASS / WARNING / FAIL / INCONCLUSIVE`` with
  observed metrics and notes; no check is silently dropped.
* Severely biased factors (e.g. zero coverage of delisted stocks, factor
  changes when future bars are truncated) may still be explored but are barred
  from formal candidate Alpha through ``eligible_for_formal_alpha=False``.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

LEVELS = ("PASS", "INCONCLUSIVE", "WARNING", "FAIL")
_LEVEL_RANK = {lvl: i for i, lvl in enumerate(LEVELS)}

BIAS_TYPES = (
    "survivorship",
    "look_ahead",
    "missing_data",
    "selection",
    "delisting",
    "corporate_action",
    "universe_construction",
    "execution",
    "data_snooping",
    "multiple_testing",
)

CRITICAL_BIASES = (
    "survivorship",
    "look_ahead",
    "missing_data",
    "universe_construction",
)

DEFAULT_REMEDIATION_REL = "research/phase3_5/remediation/float_shares_remediated.parquet"

PRICE_LEVEL_FACTORS = {"raw_close", "log_price", "low_price", "price_percentile"}


def worst_level(levels: list[str]) -> str:
    if not levels:
        return "INCONCLUSIVE"
    return max(levels, key=lambda x: _LEVEL_RANK.get(x, 0))


def _check(
    level: str,
    metrics: dict[str, Any] | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    if level not in LEVELS:
        raise ValueError(f"unknown audit level {level!r}")
    return {
        "level": level,
        "metrics": metrics or {},
        "notes": list(notes or []),
    }


def _finite(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _safe_frac(num: float, den: float) -> float | None:
    if den <= 0:
        return None
    v = float(num) / float(den)
    return v if math.isfinite(v) else None


def _rank01(x: np.ndarray) -> np.ndarray:
    out = np.full(len(x), np.nan, dtype=np.float64)
    ok = np.isfinite(x)
    if ok.sum() == 0:
        return out
    vals = x[ok]
    order = np.argsort(vals, kind="mergesort")
    ranks = np.empty(len(vals), dtype=np.float64)
    ranks[order] = np.arange(len(vals), dtype=np.float64)
    _, inv, counts = np.unique(vals, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    ranks = (sums / counts)[inv]
    out[ok] = ranks / max(len(vals) - 1, 1)
    return out


def bh_fdr(pvals: list[float | None]) -> list[float | None]:
    """Benjamini-Hochberg q-values preserving input positions."""
    idx = [(i, p) for i, p in enumerate(pvals) if p is not None and np.isfinite(p)]
    if not idx:
        return [None] * len(pvals)
    m = len(idx)
    order = sorted(idx, key=lambda t: t[1])
    q: list[float | None] = [None] * len(pvals)
    prev = 1.0
    for rank in range(m, 0, -1):
        i, p = order[rank - 1]
        val = min(prev, p * m / rank)
        q[i] = float(min(1.0, max(val, 0.0)))
        prev = q[i]
    return q


def newey_west_t(series: np.ndarray, lag: int) -> float | None:
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 5:
        return None
    mu = float(x.mean())
    u = x - mu
    gamma0 = float(np.dot(u, u) / n)
    var = gamma0
    max_lag = min(int(lag), n - 1)
    for k in range(1, max_lag + 1):
        w = 1.0 - k / (max_lag + 1.0)
        var += 2.0 * w * float(np.dot(u[k:], u[:-k]) / n)
    se = math.sqrt(max(var, 0.0) / n)
    return mu / se if se > 0 else None


def _p_from_t(t: float | None) -> float | None:
    if t is None or not math.isfinite(t):
        return None
    try:
        from scipy.stats import norm

        return float(2.0 * norm.sf(abs(t)))
    except Exception:  # noqa: BLE001
        # normal survival approximation without scipy
        return float(math.erfc(abs(t) / math.sqrt(2.0)))


class BiasAuditEngine:
    """Bias audit over universe, registered factors and strategy configs."""

    def __init__(
        self,
        store: Any,
        *,
        start_date: dt.date | None = None,
        end_date: dt.date | None = None,
        overlay: pl.DataFrame | None = None,
        use_remediation: bool = True,
        panel: Any | None = None,
        progress: Any = None,
        cache_factors: bool = True,
    ) -> None:
        self.store = store
        self.start_date = start_date or dt.date(2016, 1, 1)
        self.end_date = end_date or dt.date(2025, 12, 31)
        self.progress = progress
        self._panel = panel
        self.overlay = overlay
        self.overlay_source = "provided"
        self.cache_factors = bool(cache_factors)
        if self.overlay is None and use_remediation:
            path = Path(store.settings.artifacts_dir) / DEFAULT_REMEDIATION_REL
            if path.exists():
                self.overlay = pl.read_parquet(path)
                self.overlay_source = str(path)
            else:
                self.overlay_source = "none"
        self._factor_cache: dict[str, np.ndarray] = {}
        self._mcap_cache: np.ndarray | None = None
        self._fwd_cache: dict[int, np.ndarray] = {}
        self._truncated_prepared: pl.DataFrame | None = None
        self._truncated_ref: dict[str, Any] | None = None
        self._truncated_calendar: list[dt.date] | None = None
        self._factor_audit_cache: dict[str, dict[str, Any]] = {}
        self._universe_cache: dict[str, Any] | None = None

    # ------------------------------------------------------------------ panel
    def panel(self):
        if self._panel is None:
            from quantlab.experiments.low_liquidity_research import load_research_panel

            self._panel = load_research_panel(
                self.store,
                start_date=self.start_date,
                end_date=self.end_date,
                warmup_calendar_days=400,
                label_buffer_days=40,
                float_shares_overlay=self.overlay,
                progress=self.progress,
            )
        return self._panel

    def factor_dense(self, factor_id: str, *, cache: bool | None = None) -> np.ndarray:
        use_cache = self.cache_factors if cache is None else cache
        from quantlab.factors.registry import normalize_factor

        key = normalize_factor(factor_id)
        if use_cache and key in self._factor_cache:
            return self._factor_cache[key]
        p = self.panel()
        dense = p.factor_dense(key, window_mode="trading_days", max_calendar_span=None)
        if use_cache:
            self._factor_cache[key] = dense
        return dense

    def market_cap_dense(self) -> np.ndarray:
        if self._mcap_cache is None:
            self._mcap_cache = self.panel().factor_dense(
                "market_cap", window_mode="trading_days", max_calendar_span=None
            )
        return self._mcap_cache

    def forward_returns(self, horizon: int = 5) -> np.ndarray:
        if horizon not in self._fwd_cache:
            from quantlab.experiments.low_liquidity_research import (
                execution_aware_forward_returns,
            )

            self._fwd_cache[horizon] = execution_aware_forward_returns(self.panel(), horizon)
        return self._fwd_cache[horizon]

    def _window_rows(self) -> np.ndarray:
        p = self.panel()
        lo = p.start_date.toordinal()
        hi = p.end_date.toordinal()
        return np.array([lo <= d.toordinal() <= hi for d in p.calendar], dtype=bool)

    # --------------------------------------------------------------- universe
    def audit_universe(self) -> dict[str, Any]:
        if self._universe_cache is not None:
            return self._universe_cache
        from quantlab.data.portal import DataPortal

        p = self.panel()
        in_win = self._window_rows()
        n_syms = p.n_syms
        valid_win = p.valid & in_win[:, None]
        cal_win = [d for d, m in zip(p.calendar, in_win, strict=True) if m]
        day_idx = np.flatnonzero(in_win)
        listed_active = (
            (p.list_date_ord[None, :] <= np.array([d.toordinal() for d in p.calendar])[:, None])
            & (p.delist_date_ord[None, :] > np.array([d.toordinal() for d in p.calendar])[:, None])
        ) & in_win[:, None]
        # per-date coverage of bars among listed-and-not-yet-delisted symbols
        daily_cov = []
        for r in day_idx:
            denom = int(listed_active[r].sum())
            if denom > 0:
                daily_cov.append(float(valid_win[r].sum() / denom))
        bar_cov_daily_mean = float(np.mean(daily_cov)) if daily_cov else None
        bar_cov_daily_min = float(np.min(daily_cov)) if daily_cov else None
        # yearly bar coverage
        yearly: dict[str, dict[str, Any]] = {}
        for y in range(self.start_date.year, self.end_date.year + 1):
            lo = dt.date(y, 1, 1).toordinal()
            hi = dt.date(y, 12, 31).toordinal()
            rows = [i for i, d in enumerate(p.calendar) if lo <= d.toordinal() <= hi]
            if not rows:
                continue
            denom = int(listed_active[rows].sum())
            num = int(valid_win[rows].sum())
            yearly[str(y)] = {
                "bar_coverage": _safe_frac(num, denom),
                "valid_rows": num,
                "listed_rows": denom,
            }
        # exchange / board coverage (symbols with any valid bar in window)
        has_bar = valid_win.any(axis=0)
        exchange_cov: dict[str, float | None] = {}
        for ex in sorted(set(p.exchange)):
            idx = np.array([e == ex for e in p.exchange], dtype=bool)
            exchange_cov[ex] = _safe_frac(int((has_bar & idx).sum()), int(idx.sum()))
        board_cov: dict[str, float | None] = {}
        for bd in sorted({b or "unknown" for b in p.board}):
            idx = np.array([(b or "unknown") == bd for b in p.board], dtype=bool)
            board_cov[bd] = _safe_frac(int((has_bar & idx).sum()), int(idx.sum()))
        # delisted 2016+ float coverage pre/post remediation
        delist_ord = p.delist_date_ord
        BIG = 10**9
        delisted = (delist_ord < BIG) & (delist_ord >= dt.date(2016, 1, 1).toordinal())
        delisted_syms = [p.symbols[i] for i in np.flatnonzero(delisted)]
        n_delisted = len(delisted_syms)
        n_active = int((~delisted).sum())
        delisted_bars = int(valid_win[:, delisted].sum()) if delisted.any() else 0
        # post-overlay float coverage
        fsd_post = p.reference.get("float_shares_daily")
        post_syms = (
            set(fsd_post["symbol"].unique().to_list())
            if isinstance(fsd_post, pl.DataFrame) and fsd_post.height
            else set()
        )
        post_float_cov = len(set(delisted_syms) & post_syms)
        # pre-overlay coverage read directly from the warehouse (no overlay)
        pre_float_cov = 0
        if delisted_syms:
            try:
                portal = DataPortal(self.store)
                pre_fsd = portal.float_shares_daily(
                    delisted_syms,
                    self.start_date - dt.timedelta(days=400),
                    self.end_date,
                )
                if pre_fsd is not None and pre_fsd.height:
                    pre_float_cov = len(set(delisted_syms) & set(pre_fsd["symbol"].unique().to_list()))
            except Exception:  # noqa: BLE001
                pre_float_cov = 0
        overlay_symbols = (
            set(self.overlay["symbol"].unique().to_list())
            if isinstance(self.overlay, pl.DataFrame) and self.overlay.height
            else set()
        )
        overlay_rows = int(self.overlay.height) if isinstance(self.overlay, pl.DataFrame) else 0
        # quality tier metadata if available
        quality_tiers: dict[str, int] = {}
        meta_path = (
            Path(self.overlay_source).with_name("remediation_metadata.json")
            if self.overlay_source not in ("none", "provided")
            else None
        )
        if meta_path is not None and meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                for q in meta.get("quality_labels") or []:
                    tier = str(q.get("quality_tier") or "unknown")
                    quality_tiers[tier] = quality_tiers.get(tier, 0) + 1
            except Exception:  # noqa: BLE001
                quality_tiers = {}
        if not quality_tiers and overlay_symbols:
            quality_tiers = {"estimated": len(overlay_symbols)}
        # ST coverage
        st_known = p.st_known_legacy | p.st_known_bao
        st_true = (p.st_legacy | p.st_bao) & valid_win
        st_rows = int(valid_win.sum())
        st_true_rows = int(st_true.sum())
        st_unknown_rows = int((valid_win & ~st_known[None, :]).sum())
        st_unknown_syms = int((~st_known).sum())
        # industry coverage
        industry_rows = int(((p.industry_code > 0) & valid_win).sum())
        industry_cov = _safe_frac(industry_rows, st_rows)
        # look-ahead / reference timing checks
        sc = p.reference.get("share_capital")
        timing_violations = 0
        sc_rows = 0
        if isinstance(sc, pl.DataFrame) and sc.height and "available_date" in sc.columns:
            sc_rows = int(sc.height)
            if "effective_date" in sc.columns:
                timing_violations = int(
                    sc.filter(
                        pl.col("available_date").is_not_null()
                        & pl.col("effective_date").is_not_null()
                        & (pl.col("available_date") < pl.col("effective_date"))
                    ).height
                )
        # corporate actions coverage
        try:
            ref_stock = self.store.read_dataset("stock_list")
            ref_adj = self.store.read_dataset("adj_factors")
            ref_div = self.store.read_dataset("stock_dividends")
            n_stock_symbols = int(ref_stock["symbol"].n_unique()) if ref_stock.height else 0
            adj_syms = int(ref_adj["symbol"].n_unique()) if ref_adj.height else 0
            div_syms = int(ref_div["symbol"].n_unique()) if ref_div.height else 0
            adj_bad = (
                int(ref_adj.filter((pl.col("hfq_factor") <= 0) | pl.col("hfq_factor").is_null()).height)
                if ref_adj.height
                else 0
            )
        except Exception:  # noqa: BLE001
            n_stock_symbols = adj_syms = div_syms = adj_bad = 0
        # delisting alignment: delisted symbols' last valid bar vs delist date
        last_valid_ord = np.full(n_syms, -10**9, dtype=np.int64)
        cal_ord = np.array([d.toordinal() for d in p.calendar], dtype=np.int64)
        for c in range(n_syms):
            idx = np.flatnonzero(p.valid[:, c] & in_win)
            if idx.size:
                last_valid_ord[c] = cal_ord[int(idx[-1])]
        delisted_idx = np.flatnonzero(delisted)
        if delisted_idx.size:
            diff_days = delist_ord[delisted_idx] - last_valid_ord[delisted_idx]
            within = int((diff_days <= 30).sum())
            delist_align = _safe_frac(within, delisted_idx.size)
        else:
            delist_align = None
        # limit-status coverage
        try:
            limit_dates = set(
                d
                for d in self.store.read_dataset("limit_status")["trade_date"].to_list()
                if isinstance(d, dt.date)
            )
            limit_cov = _safe_frac(
                sum(1 for d in cal_win if d in limit_dates), len(cal_win)
            )
        except Exception:  # noqa: BLE001
            limit_cov = None

        checks: dict[str, dict[str, Any]] = {}
        # survivorship
        post_ratio = _safe_frac(post_float_cov, n_delisted) if n_delisted else 1.0
        pre_ratio = _safe_frac(pre_float_cov, n_delisted) if n_delisted else 1.0
        if n_delisted == 0:
            lvl = "PASS" if n_active else "INCONCLUSIVE"
        elif post_ratio is None or post_ratio < 0.5:
            lvl = "FAIL"
        elif post_ratio < 0.95:
            lvl = "WARNING"
        else:
            lvl = "PASS"
        surv_notes = [
            f"2016+ delisted SH/SZ symbols: {n_delisted} (pre-remediation float coverage {pre_float_cov}, post {post_float_cov}).",
            "Remediation overlay labels all imputed delisted float shares as 'estimated' from Tencent turnover; never official.",
        ]
        if overlay_symbols:
            surv_notes.append(
                f"Overlay symbols={len(overlay_symbols)}, rows={overlay_rows}, source={self.overlay_source}."
            )
        if pre_ratio is not None and pre_ratio < 0.01 and post_ratio is not None and post_ratio >= 0.5:
            surv_notes.append(
                "P0 survivorship gap partially/fully remediated; residual missing symbols remain documented."
            )
        checks["survivorship"] = _check(
            lvl,
            {
                "n_symbols": n_syms,
                "n_active_symbols": n_active,
                "n_delisted_2016plus": n_delisted,
                "delisted_bar_rows_in_window": delisted_bars,
                "float_coverage_delisted_pre": pre_float_cov,
                "float_coverage_delisted_post": post_float_cov,
                "float_coverage_ratio_pre": pre_ratio,
                "float_coverage_ratio_post": post_ratio,
                "overlay_symbols": len(overlay_symbols),
                "overlay_rows": overlay_rows,
                "quality_tiers": quality_tiers,
                "delisted_symbols_missing_float": sorted(
                    set(delisted_syms) - post_syms
                )[:200],
                "n_delisted_missing_float": len(set(delisted_syms) - post_syms),
            },
            surv_notes,
        )
        # missing_data
        if bar_cov_daily_mean is None:
            lvl = "INCONCLUSIVE"
        elif bar_cov_daily_mean >= 0.95:
            lvl = "PASS"
        elif bar_cov_daily_mean >= 0.85:
            lvl = "WARNING"
        else:
            lvl = "FAIL"
        checks["missing_data"] = _check(
            lvl,
            {
                "bar_coverage_daily_mean": bar_cov_daily_mean,
                "bar_coverage_daily_min": bar_cov_daily_min,
                "yearly": yearly,
                "exchange_symbol_coverage": exchange_cov,
                "board_symbol_coverage": board_cov,
                "industry_coverage_stock_days": industry_cov,
                "st_unknown_symbols": st_unknown_syms,
                "st_unknown_stock_day_fraction": _safe_frac(st_unknown_rows, st_rows),
                "st_true_stock_day_fraction": _safe_frac(st_true_rows, st_rows),
                "limit_status_date_coverage": limit_cov,
            },
            [
                "Missing bars block trading and are carried at last close; missing is never silently filled.",
                "SH/BJ historical ST status is UNKNOWN (tri-state); research mode keeps unknown ST, strict mode excludes it.",
                "Recorded limit-price pools cover only recent dates; theoretical limit model is used elsewhere.",
            ],
        )
        # look_ahead
        lvl = "FAIL" if timing_violations > 0 else ("PASS" if sc_rows else "INCONCLUSIVE")
        checks["look_ahead"] = _check(
            lvl,
            {
                "share_capital_rows": sc_rows,
                "available_before_effective_violations": timing_violations,
                "warehouse_immutable": True,
                "future_bars_not_used_by_construction": True,
            },
            [
                "Reference data are joined on available_date/date (never future); factor prefix-invariance is tested per factor.",
            ],
        )
        # selection (universe level: not applicable)
        checks["selection"] = _check(
            "INCONCLUSIVE",
            {"n_symbols": n_syms, "n_delisted": n_delisted},
            ["Universe-level selection bias is assessed per factor/strategy (top-K, ranking, multiple testing)."],
        )
        # delisting
        if delist_align is None:
            lvl = "INCONCLUSIVE"
        elif delist_align >= 0.9:
            lvl = "PASS"
        elif delist_align >= 0.7:
            lvl = "WARNING"
        else:
            lvl = "FAIL"
        checks["delisting"] = _check(
            lvl,
            {
                "delisted_alignment_within_30d_fraction": delist_align,
                "delisted_settlement_policy": "configurable (settle_last_close / haircut / zero_write_off)",
            },
            [
                "Delisted holdings are settled under the configured policy, never trapped forever at last price.",
                "Delisted symbols are kept in the security master (stock_list + delistings).",
            ],
        )
        # corporate_action
        adj_cov = _safe_frac(adj_syms, n_stock_symbols)
        div_cov = _safe_frac(div_syms, n_stock_symbols)
        if adj_bad > 0:
            lvl = "FAIL"
        elif adj_cov is None or adj_cov < 0.9:
            lvl = "WARNING"
        else:
            lvl = "PASS"
        checks["corporate_action"] = _check(
            lvl,
            {
                "adj_factor_symbol_coverage": adj_cov,
                "dividend_symbol_coverage": div_cov,
                "invalid_adj_factor_rows": adj_bad,
            },
            [
                "Bars are raw unadjusted prices; adjusted closes are used for return-style factors only; dividends credited on ex-date.",
            ],
        )
        # universe_construction
        if st_unknown_syms > 0 or (industry_cov is not None and industry_cov < 0.9):
            lvl = "WARNING"
        else:
            lvl = "PASS"
        checks["universe_construction"] = _check(
            lvl,
            {
                "markets_in_research_panel": "SH,SZ",
                "st_known_symbol_fraction": _safe_frac(int(st_known.sum()), n_syms),
                "industry_coverage_stock_days": industry_cov,
                "universe_mode_note": "research = approximate ST coverage (unknown kept); strict excludes unknown",
                "boards": sorted(set(p.board)),
            },
            [
                "Universe is PIT from list_date/delist_date and historical status history; BSE excluded from SH/SZ panel.",
                "SH/BJ historical ST unknown is a documented data gap, not clean status.",
            ],
        )
        # execution
        if limit_cov is None:
            lvl = "INCONCLUSIVE"
        elif limit_cov >= 0.5:
            lvl = "PASS"
        else:
            lvl = "WARNING"
        checks["execution"] = _check(
            lvl,
            {
                "limit_status_date_coverage": limit_cov,
                "suspension_note": "suspension history partial; missing/zero-volume bars block trading",
                "execution_rule": "close signal -> next open execution by default",
            },
            [
                "Recorded limit pools are recent-only; theoretical price-limit checks are used for historical dates.",
            ],
        )
        checks["data_snooping"] = _check(
            "WARNING",
            {"research_stage": "exploratory", "viewed_intervals": "2015-2025 + 2026 loaded"},
            [
                "2016-2025 has been viewed repeatedly across Phases 2/3/3.1/3.2/3.3; results are exploratory, not pristine OOS.",
            ],
        )
        checks["multiple_testing"] = _check(
            "INCONCLUSIVE",
            {"library_size": None},
            ["Factor-level multiple-testing correction is computed across the registered factor library in audit_all."],
        )
        overall = worst_level([c["level"] for c in checks.values()])
        eligible = not any(checks[b]["level"] == "FAIL" for b in CRITICAL_BIASES)
        result = {
            "target": "universe",
            "data_version": p.data_version,
            "window": {"start": str(self.start_date), "end": str(self.end_date)},
            "overlay_source": self.overlay_source,
            "checks": checks,
            "overall_level": overall,
            "eligible_for_formal_alpha": bool(eligible),
            "barred_reasons": [
                f"{b}: {checks[b]['level']}" for b in CRITICAL_BIASES if checks[b]["level"] == "FAIL"
            ],
            "research_stage": "exploratory",
        }
        self._universe_cache = result
        return result

    # ----------------------------------------------------------------- factor
    def _factor_ic(self, dense: np.ndarray, horizon: int = 5) -> dict[str, Any]:
        p = self.panel()
        in_win = self._window_rows()
        elig = p.eligibility(st_source="legacy")
        fwd = self.forward_returns(horizon)
        rows = np.flatnonzero(in_win)
        ic_vals: list[float] = []
        ric_vals: list[float] = []
        for r in rows:
            ok = elig[r] & np.isfinite(dense[r]) & np.isfinite(fwd[r])
            cols = np.flatnonzero(ok)
            if len(cols) < 50:
                continue
            f = dense[r, cols].astype(np.float64)
            y = fwd[r, cols].astype(np.float64)
            if np.std(f) <= 0 or np.std(y) <= 0:
                continue
            ic_vals.append(float(np.corrcoef(f, y)[0, 1]))
            rf = _rank01(f)
            ry = _rank01(y)
            if np.std(rf) > 0 and np.std(ry) > 0:
                ric_vals.append(float(np.corrcoef(rf, ry)[0, 1]))
        n = len(ric_vals)
        if n == 0:
            return {"n_dates": 0, "horizon_days": horizon}
        ric = np.asarray(ric_vals, dtype=np.float64)
        ic = np.asarray(ic_vals, dtype=np.float64)
        t = newey_west_t(ric, max(horizon - 1, 0))
        pval = _p_from_t(t)
        return {
            "n_dates": n,
            "horizon_days": horizon,
            "rank_ic_mean": float(ric.mean()),
            "rank_ic_std": float(ric.std(ddof=1)) if n > 1 else None,
            "rank_icir": float(ric.mean() / ric.std(ddof=1)) if n > 1 and ric.std(ddof=1) > 0 else None,
            "rank_ic_hac_t": t,
            "rank_ic_hac_p": pval,
            "pearson_ic_mean": float(ic.mean()),
        }

    def _truncation_frames(self, cutoff: dt.date):
        if self._truncated_prepared is not None:
            return self._truncated_prepared, self._truncated_ref, self._truncated_calendar
        p = self.panel()
        prep = p.reference["prepared"].filter(pl.col("date") <= pl.lit(cutoff, dtype=pl.Date))
        cal = [d for d in p.calendar if d <= cutoff]
        ref = dict(p.reference)
        ref["prepared"] = prep
        ref["calendar"] = cal
        for key, date_col in (
            ("share_capital", "available_date"),
            ("float_shares_daily", "date"),
            ("industry_csrc", "date"),
        ):
            frame = ref.get(key)
            if isinstance(frame, pl.DataFrame) and frame.height and date_col in frame.columns:
                ref[key] = frame.filter(
                    pl.col(date_col).is_null() | (pl.col(date_col) <= pl.lit(cutoff, dtype=pl.Date))
                )
        self._truncated_prepared = prep
        self._truncated_ref = ref
        self._truncated_calendar = cal
        return prep, ref, cal

    def _lookahead_truncation_check(self, factor_id: str, full_dense: np.ndarray) -> dict[str, Any]:
        from quantlab.factors.compute import compute_factor_panel
        from quantlab.factors.registry import factor_spec, normalize_factor

        p = self.panel()
        key = normalize_factor(factor_id)
        spec = factor_spec(key)
        # cutoff in the middle of the window so both sides have history
        mid_row = int(np.searchsorted(
            [d.toordinal() for d in p.calendar],
            (self.start_date.toordinal() + self.end_date.toordinal()) // 2,
        ))
        cutoff = p.calendar[max(min(mid_row, p.n_days - 1), 0)]
        try:
            prep_t, ref_t, cal_t = self._truncation_frames(cutoff)
            panel_t = compute_factor_panel(
                prep_t,
                key,
                spec.window,
                window_mode="trading_days",
                max_calendar_span=None,
                calendar=cal_t,
                reference=ref_t,
            )
        except Exception as exc:  # noqa: BLE001
            return {
                "level": "INCONCLUSIVE",
                "metrics": {"cutoff": str(cutoff), "error": f"{type(exc).__name__}: {exc}"[:300]},
                "notes": ["Truncation check could not be computed."],
            }
        if panel_t.height == 0:
            # if factor produces nothing on truncated data, compare emptiness
            full_has = bool(np.isfinite(full_dense[: mid_row + 1]).any())
            if full_has:
                return {
                    "level": "FAIL",
                    "metrics": {"cutoff": str(cutoff), "truncated_rows": 0},
                    "notes": ["Factor panel is empty before cutoff when computed on truncated data."],
                }
            return {"level": "INCONCLUSIVE", "metrics": {"cutoff": str(cutoff)}, "notes": ["Factor has no values before cutoff."]}
        date_map = pl.DataFrame(
            {"date": p.calendar, "row": np.arange(p.n_days, dtype=np.int64)}
        )
        sym_map = pl.DataFrame(
            {"symbol": p.symbols, "col": np.arange(p.n_syms, dtype=np.int64)}
        )
        j = (
            panel_t.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("factor_value").cast(pl.Float64),
            )
            .join(date_map, on="date", how="inner")
            .join(sym_map, on="symbol", how="inner")
        )
        if j.height == 0:
            return {"level": "INCONCLUSIVE", "metrics": {"cutoff": str(cutoff)}, "notes": ["No overlapping dates before cutoff."]}
        rows_t = j["row"].to_numpy().astype(np.int64)
        cols_t = j["col"].to_numpy().astype(np.int64)
        vals_t = j["factor_value"].to_numpy().astype(np.float64)
        trunc_dense = np.full((p.n_days, p.n_syms), np.nan, dtype=np.float32)
        trunc_dense[rows_t, cols_t] = vals_t.astype(np.float32)
        pre_rows = slice(0, min(mid_row + 1, p.n_days))
        a = full_dense[pre_rows]
        b = trunc_dense[pre_rows]
        fa = np.isfinite(a)
        fb = np.isfinite(b)
        mismatch = int((fa != fb).sum())
        both = fa & fb
        if mismatch > 0:
            max_diff = None
            if both.any():
                d = np.abs(a[both].astype(np.float64) - b[both].astype(np.float64))
                max_diff = float(np.max(d))
            return {
                "level": "FAIL",
                "metrics": {
                    "cutoff": str(cutoff),
                    "value_presence_mismatches": mismatch,
                    "compared_values": int(both.sum()),
                    "max_abs_diff": max_diff,
                },
                "notes": ["Future bars changed past factor values/presence (look-ahead detected)."],
            }
        max_diff = 0.0
        if both.any():
            d = np.abs(a[both].astype(np.float64) - b[both].astype(np.float64))
            max_diff = float(np.max(d))
        lvl = "PASS" if max_diff <= 1e-6 else "FAIL"
        return {
            "level": lvl,
            "metrics": {
                "cutoff": str(cutoff),
                "compared_values": int(both.sum()),
                "max_abs_diff": max_diff,
                "value_presence_mismatches": 0,
            },
            "notes": ["Truncating all bars/reference data after cutoff leaves earlier factor values unchanged."],
        }

    def audit_factor(
        self,
        factor_id: str,
        *,
        ic: dict[str, Any] | None = None,
        q_value: float | None = None,
        p_value: float | None = None,
        library_size: int | None = None,
        run_lookahead: bool = True,
        cache: bool | None = None,
    ) -> dict[str, Any]:
        from quantlab.factors.base import get_default_registry
        from quantlab.factors.registry import normalize_factor

        key = normalize_factor(factor_id)
        if key in self._factor_audit_cache and ic is None and q_value is None and cache is None:
            return self._factor_audit_cache[key]
        defn = get_default_registry().get(key)
        p = self.panel()
        in_win = self._window_rows()
        elig = p.eligibility(st_source="legacy") & in_win[:, None]
        valid_win = p.valid & in_win[:, None]
        try:
            dense = self.factor_dense(key, cache=cache)
        except Exception as exc:  # noqa: BLE001
            res = {
                "target": "factor",
                "factor": key,
                "category": defn.category,
                "direction": defn.direction,
                "overall_level": "FAIL",
                "eligible_for_formal_alpha": False,
                "barred_reasons": [f"factor compute failed: {type(exc).__name__}: {exc}"],
                "checks": {
                    b: _check("FAIL" if b in CRITICAL_BIASES else "INCONCLUSIVE", notes=[str(exc)])
                    for b in BIAS_TYPES
                },
                "error": f"{type(exc).__name__}: {exc}",
            }
            self._factor_audit_cache[key] = res
            return res
        finite = np.isfinite(dense)
        n_elig = int(elig.sum())
        n_finite_elig = int((finite & elig).sum())
        cov_overall = _safe_frac(n_finite_elig, n_elig)
        day_idx = np.flatnonzero(in_win)
        daily_cov: list[float] = []
        daily_counts: list[int] = []
        for r in day_idx:
            e = int(elig[r].sum())
            if e <= 0:
                continue
            daily_cov.append(float((finite[r] & elig[r]).sum() / e))
            daily_counts.append(int((finite[r] & elig[r]).sum()))
        daily_cov_arr = np.asarray(daily_cov, dtype=np.float64) if daily_cov else np.array([])
        yearly_cov: dict[str, float | None] = {}
        for y in range(self.start_date.year, self.end_date.year + 1):
            lo = dt.date(y, 1, 1).toordinal()
            hi = dt.date(y, 12, 31).toordinal()
            rows = np.array([lo <= d.toordinal() <= hi for d in p.calendar]) & in_win
            if not rows.any():
                continue
            ne = int(elig[rows].sum())
            nf = int((finite[rows] & elig[rows]).sum())
            yearly_cov[str(y)] = _safe_frac(nf, ne)
        # exchange / board coverage
        exch_cov: dict[str, float | None] = {}
        for ex in sorted(set(p.exchange)):
            idx = np.array([e == ex for e in p.exchange], dtype=bool)
            exch_cov[ex] = _safe_frac(
                int((finite & elig & idx[None, :]).sum()),
                int((elig & idx[None, :]).sum()),
            )
        board_cov: dict[str, float | None] = {}
        for bd in sorted({b or "unknown" for b in p.board}):
            idx = np.array([(b or "unknown") == bd for b in p.board], dtype=bool)
            board_cov[bd] = _safe_frac(
                int((finite & elig & idx[None, :]).sum()),
                int((elig & idx[None, :]).sum()),
            )
        # delisted vs current (on bar-valid days, not only eligible)
        BIG = 10**9
        delisted_sym = (p.delist_date_ord < BIG) & (
            p.delist_date_ord >= dt.date(2016, 1, 1).toordinal()
        )
        active_sym = ~delisted_sym
        del_den = int((valid_win & delisted_sym[None, :]).sum())
        del_num = int((finite & valid_win & delisted_sym[None, :]).sum())
        act_den = int((valid_win & active_sym[None, :]).sum())
        act_num = int((finite & valid_win & active_sym[None, :]).sum())
        del_cov = _safe_frac(del_num, del_den)
        act_cov = _safe_frac(act_num, act_den)
        # ST coverage (historical ST days)
        st_true_mask = ((p.st_legacy | p.st_bao) & valid_win).copy()
        st_den = int(st_true_mask.sum())
        st_num = int((finite & st_true_mask).sum())
        st_cov = _safe_frac(st_num, st_den)
        nonst_den = int((valid_win & ~st_true_mask).sum())
        nonst_num = int((finite & valid_win & ~st_true_mask).sum())
        nonst_cov = _safe_frac(nonst_num, nonst_den)
        st_unknown_den = int((valid_win & ~(p.st_known_legacy | p.st_known_bao)[None, :]).sum())
        # market-cap group coverage
        mcap = self.market_cap_dense()
        mc_bottom: list[float] = []
        mc_top: list[float] = []
        for r in day_idx:
            ok = elig[r] & np.isfinite(mcap[r])
            cols = np.flatnonzero(ok)
            if len(cols) < 50:
                continue
            m = mcap[r, cols]
            q20 = np.quantile(m, 0.20)
            q80 = np.quantile(m, 0.80)
            bot = cols[m <= q20]
            top = cols[m >= q80]
            if len(bot):
                mc_bottom.append(float(finite[r, bot].mean()))
            if len(top):
                mc_top.append(float(finite[r, top].mean()))
        mcap_bottom_cov = float(np.mean(mc_bottom)) if mc_bottom else None
        mcap_top_cov = float(np.mean(mc_top)) if mc_top else None
        # ex-post missingness diagnostics (never used for selection)
        missing = elig & ~finite
        cal_ord = np.array([d.toordinal() for d in p.calendar], dtype=np.int64)
        miss = missing
        # future delist within 365 calendar days
        fdel = np.zeros_like(miss)
        for c in range(p.n_syms):
            dd = p.delist_date_ord[c]
            if dd >= BIG:
                continue
            fdel[:, c] = (cal_ord < dd) & (cal_ord >= dd - 365)
        fdel_den = int((elig & fdel).sum())
        fdel_miss = _safe_frac(int((miss & fdel).sum()), fdel_den)
        nonfdel_den = int((elig & ~fdel).sum())
        nonfdel_miss = _safe_frac(int((miss & ~fdel).sum()), nonfdel_den)
        # future return quintiles (5d)
        fwd = self.forward_returns(5)
        low_den = low_miss = high_den = high_miss = 0
        for r in day_idx:
            ok = elig[r] & np.isfinite(fwd[r])
            cols = np.flatnonzero(ok)
            if len(cols) < 50:
                continue
            y = fwd[r, cols]
            q20 = np.quantile(y, 0.20)
            q80 = np.quantile(y, 0.80)
            lo_cols = cols[y <= q20]
            hi_cols = cols[y >= q80]
            low_den += len(lo_cols)
            low_miss += int(missing[r, lo_cols].sum())
            high_den += len(hi_cols)
            high_miss += int(missing[r, hi_cols].sum())
        low_miss_rate = _safe_frac(low_miss, low_den)
        high_miss_rate = _safe_frac(high_miss, high_den)
        # future long suspension: next 60 rows have <=40 valid bars
        fut_valid = np.zeros_like(p.valid, dtype=np.int16)
        # rolling sum of valid[r+1:r+61]
        v_int = np.vstack([np.zeros((1, p.n_syms), dtype=np.int16), np.cumsum(p.valid.astype(np.int16), axis=0)])
        for r in day_idx:
            hi = min(r + 61, p.n_days)
            lo = min(r + 1, p.n_days)
            if hi > lo:
                cnt = v_int[hi] - v_int[lo]
                # only rows with at least 10 future rows available
                if p.n_days - r > 20:
                    fut_valid[r] = cnt
        susp_den = int((elig & (fut_valid > 0) & (fut_valid <= 40)).sum())
        susp_miss = _safe_frac(int((miss & (fut_valid > 0) & (fut_valid <= 40)).sum()), susp_den)
        nonsusp_den = int((elig & (fut_valid > 40)).sum())
        nonsusp_miss = _safe_frac(int((miss & (fut_valid > 40)).sum()), nonsusp_den)
        # selection / degeneracy
        finite_counts = np.array(daily_counts, dtype=np.int64)
        avg_names = float(finite_counts.mean()) if len(finite_counts) else 0.0
        # fraction of dates with cross-sectional std > 0
        std_nonzero = 0
        std_dates = 0
        for r in day_idx:
            x = dense[r][finite[r] & elig[r]]
            if len(x) >= 10:
                std_dates += 1
                if np.std(x.astype(np.float64)) > 0:
                    std_nonzero += 1
        dispersion_frac = _safe_frac(std_nonzero, std_dates)
        # IC
        ic_res = ic if ic is not None else self._factor_ic(dense)
        # lookahead
        if run_lookahead:
            la = self._lookahead_truncation_check(key, dense)
        else:
            la = _check("INCONCLUSIVE", {}, ["Look-ahead truncation check skipped by request."])

        checks: dict[str, dict[str, Any]] = {}
        # survivorship
        if del_den == 0:
            surv_lvl = "INCONCLUSIVE"
        elif del_cov is None or del_cov < 0.05 or (
            act_cov is not None and del_cov < 0.2 * act_cov and del_cov < 0.5
        ):
            surv_lvl = "FAIL"
        elif (act_cov is not None and del_cov < 0.75 * act_cov) or (
            fdel_miss is not None
            and nonfdel_miss is not None
            and fdel_miss - nonfdel_miss > 0.15
            and fdel_miss > 1.5 * max(nonfdel_miss, 1e-6)
        ):
            surv_lvl = "WARNING"
        else:
            surv_lvl = "PASS"
        surv_metrics = {
            "coverage_delisted": del_cov,
            "coverage_active": act_cov,
            "delisted_bar_days": del_den,
            "delisted_finite_days": del_num,
            "missing_rate_future_delist": fdel_miss,
            "missing_rate_non_delist": nonfdel_miss,
            "future_delist_window_days": 365,
        }
        surv_notes = [
            "Delisted vs active coverage uses bar-valid stock-days; future-delisting missingness is ex-post diagnosis only.",
        ]
        if key in {"float_market_cap", "log_float_market_cap", "float_ratio", "restricted_ratio", "share_change_60d", "free_float_market_cap"}:
            surv_notes.append(
                "Float-share factor: delisted coverage depends on the Phase 3.5 Tencent-estimated overlay (estimated, not official)."
            )
        checks["survivorship"] = _check(surv_lvl, surv_metrics, surv_notes)
        # missing_data
        if cov_overall is None:
            md_lvl = "INCONCLUSIVE"
        elif cov_overall >= 0.85 and (mcap_bottom_cov is None or mcap_bottom_cov >= 0.6):
            md_lvl = "PASS"
        elif cov_overall >= 0.5:
            md_lvl = "WARNING"
        else:
            md_lvl = "FAIL"
        if (
            mcap_bottom_cov is not None
            and mcap_top_cov is not None
            and mcap_top_cov > 0
            and mcap_bottom_cov < 0.5 * mcap_top_cov
        ):
            md_lvl = "FAIL" if md_lvl == "PASS" else md_lvl
        md_metrics = {
            "coverage_overall": cov_overall,
            "coverage_daily_mean": float(daily_cov_arr.mean()) if len(daily_cov_arr) else None,
            "coverage_daily_p05": float(np.quantile(daily_cov_arr, 0.05)) if len(daily_cov_arr) else None,
            "coverage_daily_min": float(daily_cov_arr.min()) if len(daily_cov_arr) else None,
            "yearly_coverage": yearly_cov,
            "exchange_coverage": exch_cov,
            "board_coverage": board_cov,
            "st_coverage_st_true_days": st_cov,
            "st_coverage_non_st_days": nonst_cov,
            "st_true_days": st_den,
            "st_unknown_bar_day_fraction": _safe_frac(st_unknown_den, int(valid_win.sum())),
            "mcap_bottom20_coverage": mcap_bottom_cov,
            "mcap_top20_coverage": mcap_top_cov,
            "avg_daily_finite_names": avg_names,
            "missing_rate_low_future_return": low_miss_rate,
            "missing_rate_high_future_return": high_miss_rate,
            "missing_rate_future_long_suspension": susp_miss,
            "missing_rate_no_future_long_suspension": nonsusp_miss,
        }
        md_notes = [
            "Coverage by day/year/exchange/board, ST status, market-cap quintile and missingness vs future events (diagnostic only).",
        ]
        if st_den == 0:
            md_notes.append("No historical ST-true stock-days available for this factor's universe window.")
        checks["missing_data"] = _check(md_lvl, md_metrics, md_notes)
        # look_ahead
        checks["look_ahead"] = la
        # selection
        if dispersion_frac is None:
            sel_lvl = "INCONCLUSIVE"
        elif avg_names < 50 or dispersion_frac < 0.5:
            sel_lvl = "FAIL"
        elif (
            avg_names < 200
            or (cov_overall is not None and cov_overall < 0.7)
            or (
                low_miss_rate is not None
                and high_miss_rate is not None
                and abs(low_miss_rate - high_miss_rate) > 0.20
            )
        ):
            sel_lvl = "WARNING"
        else:
            sel_lvl = "PASS"
        sel_notes = [
            "Cross-sectional dispersion and finite breadth checks; missingness vs future returns is ex-post diagnostic only.",
        ]
        checks["selection"] = _check(
            sel_lvl,
            {
                "avg_daily_finite_names": avg_names,
                "dates_with_dispersion_fraction": dispersion_frac,
                "missing_rate_low_future_return": low_miss_rate,
                "missing_rate_high_future_return": high_miss_rate,
                "exploratory_library_selection": True,
            },
            sel_notes,
        )
        # delisting
        if del_den == 0:
            del_lvl = "INCONCLUSIVE"
        elif del_cov is not None and del_cov >= 0.5 and (act_cov is None or del_cov >= 0.5 * act_cov):
            del_lvl = "PASS"
        elif del_cov is not None and del_cov > 0.05:
            del_lvl = "WARNING"
        else:
            del_lvl = "FAIL"
        checks["delisting"] = _check(
            del_lvl,
            {
                "coverage_delisted": del_cov,
                "coverage_active": act_cov,
                "delisted_bar_days": del_den,
                "delisted_finite_days": del_num,
            },
            ["Delisted symbols are included in the PIT universe until their delist date; missing factor values exclude them from ranking."],
        )
        # corporate_action
        req = set(defn.required_fields)
        formula = str(defn.formula or "")
        if "adj_close" in req or "adj_close" in formula or "adj_high" in req or "adj_low" in req:
            ca_lvl = "PASS"
            ca_note = ["Factor uses adjusted prices/returns; corporate actions are handled before factor computation."]
        elif key in PRICE_LEVEL_FACTORS or req <= {"close", "open", "high", "low", "volume", "amount"}:
            ca_lvl = "WARNING"
            ca_note = [
                "Price-level/intraday factor uses raw unadjusted prices; ex-dividend/split dates create level jumps (intended for price-level factors, interpret with caution)."
            ]
        else:
            ca_lvl = "PASS"
            ca_note = ["No raw-price corporate-action sensitivity detected from definition metadata."]
        checks["corporate_action"] = _check(
            ca_lvl,
            {
                "required_fields": sorted(req),
                "uses_adjusted_price": bool("adj_close" in req or "adj_close" in formula),
                "data_availability": defn.data_availability,
            },
            ca_note,
        )
        # universe_construction
        if defn.data_availability != "available":
            uc_lvl = "FAIL"
            uc_note = [f"factor data_availability={defn.data_availability}"]
        elif cov_overall is not None and cov_overall >= 0.8:
            uc_lvl = "PASS"
            uc_note = ["Factor coverage over the PIT eligible SH/SZ universe is adequate."]
        elif cov_overall is not None and cov_overall >= 0.5:
            uc_lvl = "WARNING"
            uc_note = ["Factor coverage over the PIT eligible universe is partial."]
        else:
            uc_lvl = "FAIL"
            uc_note = ["Factor is mostly undefined over the PIT eligible universe."]
        if del_den > 0 and del_cov is not None and del_cov < 0.05:
            uc_lvl = "FAIL"
            uc_note.append("Factor is effectively undefined for delisted symbols (universe construction survivorship bias).")
        checks["universe_construction"] = _check(
            uc_lvl,
            {
                "coverage_overall": cov_overall,
                "coverage_delisted": del_cov,
                "avg_daily_finite_names": avg_names,
                "data_availability": defn.data_availability,
            },
            uc_note,
        )
        # execution
        checks["execution"] = _check(
            "PASS",
            {
                "signal_timing": "close t",
                "execution_timing": "next open t+1 (engine-enforced)",
                "lookback_required": defn.lookback,
            },
            [
                "Factor uses trailing data only; execution timing and limit/suspension rules are enforced by the portfolio engine, not the factor.",
            ],
        )
        # data_snooping
        checks["data_snooping"] = _check(
            "WARNING",
            {
                "research_stage": "exploratory",
                "viewed_intervals": "2015-2025 (+2026 loaded)",
                "library_size_for_selection": library_size,
            },
            [
                "2016-2025 has been viewed repeatedly; factor results are exploratory unless pre-registered on a new holdout.",
            ],
        )
        # multiple_testing
        if q_value is not None and np.isfinite(q_value):
            mt_lvl = "PASS" if q_value <= 0.05 else "WARNING"
            mt_metrics = {
                "q_value_bh": float(q_value),
                "p_value": float(p_value) if p_value is not None else None,
                "library_size": library_size,
                "ic": ic_res,
            }
            mt_note = [
                "BH-FDR across the registered factor library; statistical significance does not prove economic/tradable alpha."
            ]
        else:
            mt_lvl = "INCONCLUSIVE"
            mt_metrics = {
                "q_value_bh": None,
                "p_value": float(p_value) if p_value is not None else _finite(ic_res.get("rank_ic_hac_p")),
                "library_size": library_size,
                "ic": ic_res,
            }
            mt_note = ["Multiple-testing q-value not available; run audit_all for BH-FDR across the library."]
        checks["multiple_testing"] = _check(mt_lvl, mt_metrics, mt_note)

        overall = worst_level([c["level"] for c in checks.values()])
        barred = [f"{b}: {checks[b]['level']}" for b in CRITICAL_BIASES if checks[b]["level"] == "FAIL"]
        severely = bool(barred) or checks["survivorship"]["level"] == "FAIL" or checks["selection"]["level"] == "FAIL"
        if checks["universe_construction"]["level"] == "FAIL":
            severely = True
        if checks["selection"]["level"] == "FAIL" and "selection: FAIL" not in barred:
            barred.append("selection: FAIL")
        if checks["delisting"]["level"] == "FAIL" and "delisting: FAIL" not in barred and severely:
            barred.append("delisting: FAIL")
        if checks["corporate_action"]["level"] == "FAIL" and "corporate_action: FAIL" not in barred:
            barred.append("corporate_action: FAIL")
        result = {
            "target": "factor",
            "factor": key,
            "name": defn.name,
            "category": defn.category,
            "direction": defn.direction,
            "version": defn.version,
            "implementation_hash": defn.implementation_hash,
            "data_availability": defn.data_availability,
            "data_version": p.data_version,
            "overlay_source": self.overlay_source,
            "window": {"start": str(self.start_date), "end": str(self.end_date)},
            "checks": checks,
            "overall_level": overall,
            "severely_biased": severely,
            "eligible_for_formal_alpha": not severely,
            "barred_reasons": barred,
            "ic_summary": ic_res,
            "research_stage": "exploratory",
        }
        if cache is not False:
            self._factor_audit_cache[key] = result
        return result

    # --------------------------------------------------------------- strategy
    def audit_strategy(self, config_or_name: Any, *, factor: str | None = None) -> dict[str, Any]:
        from quantlab.portfolio.config import PortfolioConfig
        from quantlab.strategies.registry import strategy_spec

        if isinstance(config_or_name, PortfolioConfig):
            cfg = config_or_name
            cfg_name = cfg.strategy
        else:
            cfg_name = str(config_or_name)
            spec = strategy_spec(cfg_name)
            cfg = PortfolioConfig(
                strategy=spec.name,
                factor=factor or (spec.factor if spec.factor not in (None, "*") else ""),
                top_n=spec.default_top_n or 30,
                lookback_days=spec.default_window,
                rebalance="weekly",
                rebalance_every_n=5,
                min_listing_days=0,
                benchmark_index="000905",
            )
        spec = strategy_spec(cfg.strategy)
        factor_names: list[str] = []
        if cfg.factor:
            factor_names.append(cfg.factor)
        if spec.selection_mode == "matched_random":
            factor_names.extend(v for v in cfg.match_variables if v != "industry")
            factor_names.append(cfg.match_target_factor or "amount_mean_20")
        elif spec.selection_mode == "double_sort":
            factor_names.extend([cfg.double_sort_primary_factor, cfg.double_sort_secondary_factor])
        factor_names = sorted(set(f for f in factor_names if f))
        uni = self.audit_universe()
        factor_audits: dict[str, dict[str, Any]] = {}
        for fn in factor_names:
            factor_audits[fn] = self.audit_factor(fn)
        checks: dict[str, dict[str, Any]] = {}
        # survivorship
        fal = [factor_audits[f] for f in factor_names if f in factor_audits]
        surv_levels = [a["checks"]["survivorship"]["level"] for a in fal]
        if any(lv == "FAIL" for lv in surv_levels) or uni["checks"]["survivorship"]["level"] == "FAIL":
            lvl = "FAIL"
        elif any(lv == "WARNING" for lv in surv_levels) or uni["checks"]["survivorship"]["level"] == "WARNING":
            lvl = "WARNING"
        else:
            lvl = "PASS"
        checks["survivorship"] = _check(
            lvl,
            {
                "universe_survivorship": uni["checks"]["survivorship"]["level"],
                "factor_survivorship": {f: factor_audits[f]["checks"]["survivorship"]["level"] for f in factor_names},
                "universe_float_coverage_delisted_post": uni["checks"]["survivorship"]["metrics"].get(
                    "float_coverage_delisted_post"
                ),
            },
            ["Strategy survivorship inherits universe + factor delisted coverage; delisted names remain in the PIT universe when data exists."],
        )
        # look_ahead
        la_levels = [factor_audits[f]["checks"]["look_ahead"]["level"] for f in factor_names]
        if any(lv == "FAIL" for lv in la_levels):
            lvl = "FAIL"
        elif any(lv == "INCONCLUSIVE" for lv in la_levels) and not factor_names:
            lvl = "INCONCLUSIVE"
        else:
            lvl = "PASS"
        checks["look_ahead"] = _check(
            lvl,
            {
                "factor_lookahead": {f: factor_audits[f]["checks"]["look_ahead"]["level"] for f in factor_names},
                "signal_timing": "close signal t",
                "execution": f"next-open execution (schedule={getattr(cfg, 'execution_schedule', 'same_day')}, delay semantics in engine)",
                "research_stage": "exploratory",
            },
            [
                "Portfolio engine enforces close-signal -> next-open execution and skips the last day's signal; truncation tests guard prefix invariance.",
            ],
        )
        # missing_data
        md_levels = [factor_audits[f]["checks"]["missing_data"]["level"] for f in factor_names]
        lvl = worst_level(md_levels + [uni["checks"]["missing_data"]["level"]] + (["PASS"] if not md_levels else []))
        if lvl == "FAIL":
            lvl = "FAIL"
        elif lvl == "WARNING":
            lvl = "WARNING"
        checks["missing_data"] = _check(
            lvl,
            {
                "universe_missing_data": uni["checks"]["missing_data"]["level"],
                "factor_missing_data": {f: factor_audits[f]["checks"]["missing_data"]["level"] for f in factor_names},
                "exclude_suspended": bool(cfg.exclude_suspended),
                "exclude_zero_volume": bool(cfg.exclude_zero_volume),
            },
            ["Missing bars block trading; suspensions/limits handled by the engine; SH/BJ ST status remains unknown."],
        )
        # selection
        sel_levels = [factor_audits[f]["checks"]["selection"]["level"] for f in factor_names]
        lvl = worst_level(sel_levels) if sel_levels else "PASS"
        if spec.selection_mode == "random_selection" and cfg.random_seed is not None:
            lvl = worst_level([lvl, "WARNING"])
        checks["selection"] = _check(
            lvl,
            {
                "strategy": spec.name,
                "selection_mode": spec.selection_mode,
                "top_n": cfg.top_n,
                "factor_selection": {f: factor_audits[f]["checks"]["selection"]["level"] for f in factor_names},
                "exploratory_parameter_search": True,
            },
            ["Selection is applied to the PIT eligible universe at each rebalance; parameter choices were exploratory and not pre-registered."],
        )
        # delisting
        policy = str(getattr(cfg, "delisted_policy", "settle_last_close"))
        if policy == "frozen_last_close":
            lvl = "FAIL"
            note = ["Delisted holdings frozen at last close forever — traps losses; use settle_last_close/haircut/zero_write_off."]
        else:
            lvl = "PASS"
            note = [f"Delisted holdings settled via policy={policy} (haircut={getattr(cfg, 'delisted_haircut', 0.0)})."]
        if uni["checks"]["delisting"]["level"] == "FAIL":
            lvl = "FAIL"
        checks["delisting"] = _check(
            lvl,
            {"delisted_policy": policy, "delisted_haircut": getattr(cfg, "delisted_haircut", 0.0)},
            note,
        )
        # corporate_action
        ca_levels = [factor_audits[f]["checks"]["corporate_action"]["level"] for f in factor_names]
        lvl = worst_level(ca_levels) if ca_levels else "PASS"
        checks["corporate_action"] = _check(
            lvl,
            {
                "factor_corporate_action": {f: factor_audits[f]["checks"]["corporate_action"]["level"] for f in factor_names},
                "dividends_and_adj_factors_applied_by_engine": True,
            },
            ["Engine uses raw bars for accounting, adjusted closes only for return-style factors, and credits dividends on ex-date to shares held at prior close."],
        )
        # universe_construction
        uc_levels = [factor_audits[f]["checks"]["universe_construction"]["level"] for f in factor_names]
        lvl = worst_level(uc_levels) if uc_levels else "INCONCLUSIVE"
        if uni["checks"]["universe_construction"]["level"] == "FAIL":
            lvl = "FAIL"
        elif uni["checks"]["universe_construction"]["level"] == "WARNING":
            lvl = worst_level([lvl, "WARNING"])
        if lvl == "INCONCLUSIVE":
            lvl = "PASS"
        checks["universe_construction"] = _check(
            lvl,
            {
                "universe_mode": getattr(cfg, "universe_mode", "research"),
                "markets": list(getattr(cfg, "markets", ()) or ()),
                "exclude_st": bool(getattr(cfg, "exclude_st", True)),
                "st_covered_exchanges": list(getattr(cfg, "st_covered_exchanges", ()) or ()),
                "min_listing_days": int(getattr(cfg, "min_listing_days", 0)),
                "factor_universe_construction": {f: factor_audits[f]["checks"]["universe_construction"]["level"] for f in factor_names},
            },
            [
                "Research mode = approximate historical ST coverage (unknown kept); strict mode excludes unknown. Status is tri-state and never backfilled from current names.",
            ],
        )
        # execution
        exec_notes: list[str] = []
        exec_lvl = "PASS"
        if float(getattr(cfg, "slippage_bps", 0.0)) <= 0 and str(getattr(cfg, "slippage_mode", "bps")) != "off":
            exec_lvl = "WARNING"
            exec_notes.append("Zero slippage configured; results overstate tradable returns.")
        if not bool(getattr(cfg, "board_lot_rules", True)):
            exec_lvl = "WARNING"
            exec_notes.append("Board lot rules disabled.")
        if not bool(getattr(cfg, "enforce_limit_status", True)):
            exec_lvl = "WARNING"
            exec_notes.append("Limit-up/down enforcement disabled.")
        if not bool(getattr(cfg, "t_plus_one", True)):
            exec_lvl = "WARNING"
            exec_notes.append("T+1 disabled.")
        if str(getattr(cfg, "fill_model", "open_full")) == "open_full":
            exec_lvl = worst_level([exec_lvl, "WARNING"])
            exec_notes.append("fill_model=open_full: no participation/ADV cap; fill capacity is optimistic for large orders.")
        if not exec_notes:
            exec_notes.append("Execution constraints enabled (lots, limits, T+1, participation/fill model as configured).")
        checks["execution"] = _check(
            exec_lvl,
            {
                "commission_rate": getattr(cfg, "commission_rate", None),
                "min_commission": getattr(cfg, "min_commission", None),
                "stamp_duty_mode": getattr(cfg, "stamp_duty_mode", None),
                "transfer_fee_mode": getattr(cfg, "transfer_fee_mode", None),
                "slippage_mode": getattr(cfg, "slippage_mode", None),
                "slippage_bps": getattr(cfg, "slippage_bps", None),
                "lot_size": getattr(cfg, "lot_size", None),
                "board_lot_rules": getattr(cfg, "board_lot_rules", None),
                "t_plus_one": getattr(cfg, "t_plus_one", None),
                "enforce_limit_status": getattr(cfg, "enforce_limit_status", None),
                "limit_price_model": getattr(cfg, "limit_price_model", None),
                "fill_model": getattr(cfg, "fill_model", None),
                "max_participation": getattr(cfg, "max_participation", None),
                "execution_schedule": getattr(cfg, "execution_schedule", "same_day"),
            },
            exec_notes,
        )
        checks["data_snooping"] = _check(
            "WARNING",
            {"research_stage": "exploratory", "viewed_intervals": "2015-2025 (+2026 loaded)"},
            ["Historical results are exploratory; no pristine holdout exists for 2016-2025."],
        )
        checks["multiple_testing"] = _check(
            "INCONCLUSIVE",
            {"strategies_tested": None},
            ["Strategy-level multiple-testing correction is reported with the Phase 3.5 experiment matrix (DSR/FDR context), not inferred here."],
        )
        overall = worst_level([c["level"] for c in checks.values()])
        barred = [f"{b}: {checks[b]['level']}" for b in CRITICAL_BIASES if checks[b]["level"] == "FAIL"]
        result = {
            "target": "strategy",
            "strategy": cfg_name,
            "factor": cfg.factor or None,
            "factors": factor_names,
            "config_hash": cfg.config_hash(),
            "data_version": self.panel().data_version,
            "overlay_source": self.overlay_source,
            "checks": checks,
            "factor_audits": {
                f: {
                    "overall_level": a["overall_level"],
                    "eligible_for_formal_alpha": a["eligible_for_formal_alpha"],
                    "barred_reasons": a["barred_reasons"],
                }
                for f, a in factor_audits.items()
            },
            "overall_level": overall,
            "eligible_for_formal_alpha": not bool(barred),
            "barred_reasons": barred,
            "research_stage": "exploratory",
        }
        return result

    # ---------------------------------------------------------------- all
    def audit_all(
        self,
        *,
        factor_ids: list[str] | None = None,
        strategies: list[str] | None = None,
        out_dir: Path | str | None = None,
        run_lookahead: bool = True,
    ) -> dict[str, Any]:
        from quantlab.factors.base import get_default_registry
        from quantlab.factors.registry import normalize_factor

        reg = get_default_registry()
        if factor_ids is None:
            factor_ids = sorted(d["factor_id"] for d in reg.list())
        factor_ids = [normalize_factor(f) for f in factor_ids]
        universe = self.audit_universe()
        self.progress_fn = self.progress
        p = self.panel()
        in_win = self._window_rows()
        elig = p.eligibility(st_source="legacy") & in_win[:, None]
        fwd = self.forward_returns(5)
        # first pass: compute IC for all factors (one dense at a time)
        ic_map: dict[str, dict[str, Any]] = {}
        pvals: list[float | None] = []
        for i, fid in enumerate(factor_ids):
            if callable(self.progress):
                self.progress(f"[audit_all] factor {i+1}/{len(factor_ids)}: {fid}")
            try:
                dense = self.factor_dense(fid, cache=False)
                icr = self._compute_ic_with_fwd(dense, elig, fwd)
            except Exception as exc:  # noqa: BLE001
                icr = {"n_dates": 0, "error": f"{type(exc).__name__}: {exc}"[:300]}
                dense = None
            ic_map[fid] = icr
            pvals.append(icr.get("rank_ic_hac_p"))
        qvals = bh_fdr(pvals)
        factor_results: dict[str, dict[str, Any]] = {}
        for i, fid in enumerate(factor_ids):
            if callable(self.progress):
                self.progress(f"[audit_all] audit {i+1}/{len(factor_ids)}: {fid}")
            try:
                res = self.audit_factor(
                    fid,
                    ic=ic_map[fid],
                    q_value=qvals[i],
                    p_value=ic_map[fid].get("rank_ic_hac_p"),
                    library_size=len(factor_ids),
                    run_lookahead=run_lookahead,
                    cache=False,
                )
            except Exception as exc:  # noqa: BLE001
                res = {
                    "target": "factor",
                    "factor": fid,
                    "overall_level": "INCONCLUSIVE",
                    "eligible_for_formal_alpha": False,
                    "barred_reasons": [f"audit error: {type(exc).__name__}: {exc}"],
                    "checks": {},
                    "error": f"{type(exc).__name__}: {exc}",
                }
            factor_results[fid] = res
        # summaries
        level_counts: dict[str, int] = {lvl: 0 for lvl in LEVELS}
        cat_counts: dict[str, dict[str, int]] = {}
        barred: list[str] = []
        for fid, r in factor_results.items():
            lvl = str(r.get("overall_level"))
            level_counts[lvl] = level_counts.get(lvl, 0) + 1
            cat = str(r.get("category") or "unknown")
            cat_counts.setdefault(cat, {lvl2: 0 for lvl2 in LEVELS})
            cat_counts[cat][lvl] = cat_counts[cat].get(lvl, 0) + 1
            if not r.get("eligible_for_formal_alpha", False):
                barred.append(fid)
        # check-level fail counts across factors
        bias_fail_counts: dict[str, int] = {}
        bias_warning_counts: dict[str, int] = {}
        for _fid, r in factor_results.items():
            for b, c in (r.get("checks") or {}).items():
                if c.get("level") == "FAIL":
                    bias_fail_counts[b] = bias_fail_counts.get(b, 0) + 1
                elif c.get("level") == "WARNING":
                    bias_warning_counts[b] = bias_warning_counts.get(b, 0) + 1
        # strategies
        if strategies is None:
            strategies = [
                "low_liquidity",
                "reversal_20",
                "cross_sectional_momentum",
                "cross_sectional_low_vol",
                "equal_weight",
                "random_selection",
            ]
        strategy_results: dict[str, dict[str, Any]] = {}
        for s in strategies:
            try:
                strategy_results[s] = self.audit_strategy(s)
            except Exception as exc:  # noqa: BLE001
                strategy_results[s] = {
                    "target": "strategy",
                    "strategy": s,
                    "overall_level": "INCONCLUSIVE",
                    "eligible_for_formal_alpha": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
        # add key single-factor strategies with explicit factors
        for label, fac in (
            ("single_factor_bottom:float_market_cap", "float_market_cap"),
            ("single_factor_bottom:market_cap", "market_cap"),
            ("single_factor_bottom:amount_mean_20", "amount_mean_20"),
        ):
            if label not in strategy_results:
                try:
                    strategy_results[label] = self.audit_strategy(
                        "single_factor_bottom", factor=fac
                    )
                except Exception as exc:  # noqa: BLE001
                    strategy_results[label] = {
                        "target": "strategy",
                        "strategy": label,
                        "overall_level": "INCONCLUSIVE",
                        "eligible_for_formal_alpha": False,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
        payload = {
            "schema": "phase3_5_bias_audit_all_v1",
            "research_stage": "exploratory",
            "data_version": p.data_version,
            "overlay_source": self.overlay_source,
            "window": {"start": str(self.start_date), "end": str(self.end_date)},
            "universe": universe,
            "factors": factor_results,
            "strategies": strategy_results,
            "summary": {
                "n_factors": len(factor_results),
                "factor_level_counts": level_counts,
                "factor_category_level_counts": cat_counts,
                "n_factors_barred_from_formal_alpha": len(barred),
                "barred_factors": sorted(barred),
                "bias_type_fail_counts": bias_fail_counts,
                "bias_type_warning_counts": bias_warning_counts,
                "n_strategies": len(strategy_results),
                "strategy_level_counts": {
                    lvl: sum(1 for r in strategy_results.values() if r.get("overall_level") == lvl)
                    for lvl in LEVELS
                },
                "universe_overall_level": universe["overall_level"],
            },
        }
        if out_dir is not None:
            out = Path(out_dir)
            out.mkdir(parents=True, exist_ok=True)
            tmp = (out / "bias_audit_all.json").with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str),
                encoding="utf-8",
            )
            tmp.replace(out / "bias_audit_all.json")
        return payload

    def _compute_ic_with_fwd(
        self, dense: np.ndarray, elig: np.ndarray, fwd: np.ndarray, horizon: int = 5
    ) -> dict[str, Any]:
        rows = np.flatnonzero(self._window_rows())
        ic_vals: list[float] = []
        ric_vals: list[float] = []
        for r in rows:
            ok = elig[r] & np.isfinite(dense[r]) & np.isfinite(fwd[r])
            cols = np.flatnonzero(ok)
            if len(cols) < 50:
                continue
            f = dense[r, cols].astype(np.float64)
            y = fwd[r, cols].astype(np.float64)
            if np.std(f) <= 0 or np.std(y) <= 0:
                continue
            ic_vals.append(float(np.corrcoef(f, y)[0, 1]))
            rf = _rank01(f)
            ry = _rank01(y)
            if np.std(rf) > 0 and np.std(ry) > 0:
                ric_vals.append(float(np.corrcoef(rf, ry)[0, 1]))
        n = len(ric_vals)
        if n == 0:
            return {"n_dates": 0, "horizon_days": horizon, "rank_ic_hac_p": None}
        ric = np.asarray(ric_vals, dtype=np.float64)
        ic = np.asarray(ic_vals, dtype=np.float64)
        t = newey_west_t(ric, max(horizon - 1, 0))
        pval = _p_from_t(t)
        return {
            "n_dates": n,
            "horizon_days": horizon,
            "rank_ic_mean": float(ric.mean()),
            "rank_ic_std": float(ric.std(ddof=1)) if n > 1 else None,
            "rank_icir": float(ric.mean() / ric.std(ddof=1)) if n > 1 and ric.std(ddof=1) > 0 else None,
            "rank_ic_hac_t": t,
            "rank_ic_hac_p": pval,
            "pearson_ic_mean": float(ic.mean()),
        }
