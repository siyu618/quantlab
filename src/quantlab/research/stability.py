"""Factor stability across time, size/liquidity/volatility buckets and regimes.

Breakdown dimensions (each evaluated on the analysis window only):

* time: year, quarter, month;
* market: exchange, board;
* stock characteristics at date t (point-in-time cross-sectional quintiles):
  price, 20-day average amount, 20-day return volatility; listing age buckets;
* environment (ex-post evaluation using only data <= t): benchmark trailing
  60-trading-day return > +5% = ``up``, < -5% = ``down``, else ``sideways``;
  benchmark 20-day realised volatility above/below the trailing 250-day
  median = ``high_vol`` / ``low_vol`` (``unknown`` until enough history).
* market cap / industry: **unavailable** in the warehouse (current snapshots
  only) — reported explicitly, never backfilled.

Within each bucket we report per-date Pearson IC, top-minus-bottom spread
(using global top/bottom deciles restricted to the bucket), mean forward
return, top-decile membership turnover proxy, and a non-overlapping top-decile
NAV (max drawdown / annualised return).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from quantlab.research.common import (
    ascending_ranks_rows,
    pearson_rows,
    round_or_none,
)
from quantlab.research.quantile import _nav_stats


@dataclass
class StabilityConfig:
    horizon: int = 5
    min_obs: int = 10
    top_fraction: float = 0.10
    regime_lookback: int = 60
    regime_threshold: float = 0.05
    vol_window: int = 20
    vol_median_window: int = 250
    vol_min_history: int = 60


def _bucket_mask_from_codes(codes: np.ndarray, b: int) -> np.ndarray:
    return codes == b


def _date_bucket_codes(dates: list[dt.date], kind: str) -> tuple[np.ndarray, list[str]]:
    if kind == "year":
        vals = [d.year for d in dates]
        uniq = sorted(set(vals))
        return np.array([uniq.index(v) for v in vals], dtype=np.int16), [str(v) for v in uniq]
    if kind == "quarter":
        vals = [(d.year, (d.month - 1) // 3 + 1) for d in dates]
        uniq = sorted(set(vals))
        return (
            np.array([uniq.index(v) for v in vals], dtype=np.int16),
            [f"{y}Q{q}" for y, q in uniq],
        )
    if kind == "month":
        vals = [(d.year, d.month) for d in dates]
        uniq = sorted(set(vals))
        return (
            np.array([uniq.index(v) for v in vals], dtype=np.int16),
            [f"{y}-{m:02d}" for y, m in uniq],
        )
    raise ValueError(kind)


def _market_regimes(
    benchmark_close: np.ndarray, cfg: StabilityConfig
) -> dict[str, np.ndarray]:
    n = benchmark_close.shape[0]
    lr = np.full(n, np.nan)
    lb = int(cfg.regime_lookback)
    if n > lb:
        with np.errstate(invalid="ignore", divide="ignore"):
            lr[lb:] = benchmark_close[lb:] / benchmark_close[:-lb] - 1.0
    trend = np.full(n, -1, dtype=np.int16)
    trend[np.isfinite(lr) & (lr > cfg.regime_threshold)] = 0  # up
    trend[np.isfinite(lr) & (lr < -cfg.regime_threshold)] = 2  # down
    trend[np.isfinite(lr) & (lr >= -cfg.regime_threshold) & (lr <= cfg.regime_threshold)] = 1
    ret = np.full(n, np.nan)
    ret[1:] = benchmark_close[1:] / benchmark_close[:-1] - 1.0
    vol = np.full(n, np.nan)
    vw = int(cfg.vol_window)
    for t in range(vw - 1, n):
        seg = ret[t - vw + 1 : t + 1]
        if np.isfinite(seg).all():
            vol[t] = float(np.std(seg, ddof=1) * np.sqrt(252.0))
    vol_state = np.full(n, -1, dtype=np.int16)
    mw = int(cfg.vol_median_window)
    for t in range(n):
        if not np.isfinite(vol[t]):
            continue
        lo = max(0, t - mw + 1)
        hist = vol[lo : t + 1]
        hist = hist[np.isfinite(hist)]
        if hist.size < min(cfg.vol_min_history, mw):
            continue
        med = float(np.median(hist))
        vol_state[t] = 1 if vol[t] > med else 0  # 1 high, 0 low
    return {"trend_code": trend, "vol_code": vol_state}


def _evaluate_bucket(
    mask: np.ndarray,
    factor: np.ndarray,
    forward: np.ndarray,
    top_member: np.ndarray,
    bottom_member: np.ndarray,
    date_turnover: np.ndarray,
    dates: list[dt.date],
    horizon: int,
    min_obs: int,
    row_selector: np.ndarray | None = None,
) -> dict[str, Any]:
    """Metrics for one bucket mask [Tw x S] (optionally restricted to date rows)."""
    valid = mask & np.isfinite(factor) & np.isfinite(forward)
    if row_selector is not None:
        valid &= row_selector[:, None]
    ic = pearson_rows(factor, forward, mask=valid, min_count=min_obs)
    ic_valid = ic[np.isfinite(ic)]
    top = mask & top_member & np.isfinite(forward)
    bot = mask & bottom_member & np.isfinite(forward)
    if row_selector is not None:
        top &= row_selector[:, None]
        bot &= row_selector[:, None]
    with np.errstate(invalid="ignore", divide="ignore"):
        top_ret = np.where(top.sum(axis=1) > 0, np.where(top, forward, 0.0).sum(axis=1) / np.maximum(top.sum(axis=1), 1), np.nan)
        bot_ret = np.where(bot.sum(axis=1) > 0, np.where(bot, forward, 0.0).sum(axis=1) / np.maximum(bot.sum(axis=1), 1), np.nan)
    spread = top_ret - bot_ret
    spread_v = spread[np.isfinite(spread)]
    fwd_v = forward[valid]
    sel = row_selector if row_selector is not None else np.ones(factor.shape[0], dtype=bool)
    spacing = max(int(horizon), 1)
    all_rebal = np.arange(0, factor.shape[0], spacing)
    rebal = all_rebal[sel[all_rebal]] if all_rebal.size else np.array([], dtype=int)
    top_rebal = top_ret[rebal] if rebal.size else np.array([])
    nav = _nav_stats(top_rebal, int(horizon)) if top_rebal.size >= 2 else _nav_stats(np.array([]), int(horizon))
    row: dict[str, Any] = {
        "n_dates": int(ic_valid.size),
        "n_obs": int(valid.sum()),
        "ic_mean": round_or_none(float(ic_valid.mean())) if ic_valid.size else None,
        "ic_std": round_or_none(float(ic_valid.std(ddof=1))) if ic_valid.size > 1 else None,
        "icir": round_or_none(float(ic_valid.mean() / ic_valid.std(ddof=1))) if ic_valid.size > 1 and ic_valid.std(ddof=1) > 0 else None,
        "ic_positive_pct": round_or_none(float((ic_valid > 0).mean())) if ic_valid.size else None,
        "ic_t_stat": round_or_none(float(ic_valid.mean() / ic_valid.std(ddof=1) * np.sqrt(ic_valid.size))) if ic_valid.size > 1 and ic_valid.std(ddof=1) > 0 else None,
        "top_minus_bottom_mean": round_or_none(float(spread_v.mean())) if spread_v.size else None,
        "mean_forward_return": round_or_none(float(fwd_v.mean())) if fwd_v.size else None,
        "turnover_proxy": round_or_none(float(np.nanmean(date_turnover[sel]))) if np.isfinite(date_turnover[sel]).any() else None,
        "top_nav_max_drawdown": round_or_none(nav.get("max_drawdown")),
        "top_nav_annualized_return": round_or_none(nav.get("annualized_return")),
        "top_nav_n_periods": nav.get("n_periods", 0),
    }
    return row


def stability_analysis(
    factor: np.ndarray,
    forward: np.ndarray,
    dates: list[dt.date],
    *,
    higher_is_better: bool = True,
    panel: Any | None = None,
    window_rows: np.ndarray | None = None,
    config: StabilityConfig | None = None,
) -> dict[str, Any]:
    cfg = config or StabilityConfig()
    Tw, S = factor.shape
    score = factor if higher_is_better else -factor
    ranks = ascending_ranks_rows(score, min_count=cfg.min_obs)
    n_valid = np.isfinite(ranks).sum(axis=1, keepdims=True).astype(np.float64)
    with np.errstate(invalid="ignore"):
        frac = (ranks - 1.0) / np.maximum(n_valid, 1.0)
    top_member = np.isfinite(frac) & (frac >= 1.0 - cfg.top_fraction)
    bottom_member = np.isfinite(frac) & (frac < cfg.top_fraction)
    # global top-decile turnover between consecutive dates
    overlap = (top_member[:-1] & top_member[1:]).sum(axis=1).astype(np.float64)
    prev_cnt = top_member[:-1].sum(axis=1).astype(np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        daily_turnover = np.full(Tw, np.nan)
        daily_turnover[1:] = np.where(prev_cnt > 0, 1.0 - overlap / np.maximum(prev_cnt, 1), np.nan)

    rows: list[dict[str, Any]] = []
    unavailable: list[dict[str, str]] = []

    def _add_dimension(
        dimension: str,
        labels: list[str],
        codes: np.ndarray,
        *,
        kind: str = "matrix",
        dims: str = "",
    ) -> None:
        for b, label in enumerate(labels):
            if kind == "date":
                selector = codes == b
                if not selector.any():
                    continue
                mask = np.ones((Tw, S), dtype=bool)
                row = _evaluate_bucket(
                    mask, factor, forward, top_member, bottom_member, daily_turnover,
                    dates, cfg.horizon, cfg.min_obs, row_selector=selector,
                )
            else:
                if codes.ndim == 1:
                    if not (codes == b).any():
                        continue
                    mask = np.broadcast_to((codes == b)[None, :], (Tw, S))
                else:
                    if not (codes == b).any():
                        continue
                    mask = codes == b
                row = _evaluate_bucket(
                    mask, factor, forward, top_member, bottom_member, daily_turnover,
                    dates, cfg.horizon, cfg.min_obs,
                )
            rows.append({"dimension": dimension, "bucket": label, **row})

    # time dimensions
    for dim in ("year", "quarter", "month"):
        codes, labels = _date_bucket_codes(dates, dim)
        _add_dimension(dim, labels, codes, kind="date")

    if panel is not None:
        wr = window_rows if window_rows is not None else np.arange(Tw)
        # exchange / board
        for dim, arr in (("exchange", panel.exchange), ("board", panel.board)):
            vals = sorted({str(v) for v in arr if str(v)})
            col_codes = np.array([vals.index(str(v)) if str(v) in vals else -1 for v in arr], dtype=np.int16)
            _add_dimension(dim, vals, col_codes)
        # listing age
        ld = panel.listing_days[wr]
        age_bins = [(-1, -1, "unknown"), (0, 250, "<1y"), (251, 750, "1-3y"), (751, 1250, "3-5y"), (1251, 2500, "5-10y"), (2501, 10**9, ">10y")]
        labels = [lab for _, _, lab in age_bins]
        age_codes = np.full((Tw, S), len(labels) - 1, dtype=np.int16)
        for k, (lo, hi, _) in enumerate(age_bins):
            if lo == -1:
                age_codes = np.where(ld == -1, k, age_codes)
            else:
                age_codes = np.where((ld >= lo) & (ld <= hi), k, age_codes)
        _add_dimension("listing_age", labels, age_codes)
        # characteristic quintiles (point-in-time cross-sectional)
        price = panel.raw_close[wr]
        amount = panel.avg_amount(20)[wr].astype(np.float64)
        vol = panel.return_volatility(20)[wr].astype(np.float64)
        for dim, mat in (("price_quintile", price), ("amount_quintile", amount), ("volatility_quintile", vol)):
            r = ascending_ranks_rows(mat, min_count=cfg.min_obs)
            nv = np.isfinite(r).sum(axis=1, keepdims=True).astype(np.float64)
            with np.errstate(invalid="ignore"):
                q = np.floor((r - 1.0) * 5.0 / np.maximum(nv, 1.0)).astype(np.int16)
            q = np.where(np.isfinite(r), np.clip(q, 0, 4), -1)
            _add_dimension(dim, ["Q1 (low)", "Q2", "Q3", "Q4", "Q5 (high)"], q)
        # market regimes (benchmark trailing data only)
        bm = panel.benchmark_close[wr]
        reg = _market_regimes(bm, cfg)
        trend_labels = ["up", "sideways", "down", "unknown"]
        vol_labels = ["low_vol", "high_vol", "unknown"]
        rows_trend = np.where(reg["trend_code"] >= 0, reg["trend_code"], 3)
        rows_vol = np.where(reg["vol_code"] >= 0, reg["vol_code"], 2)
        _add_dimension("market_trend_regime", trend_labels, rows_trend.astype(np.int16), kind="date")
        _add_dimension("market_volatility_regime", vol_labels, rows_vol.astype(np.int16), kind="date")
    else:
        for dim in ("exchange", "board", "listing_age", "price_quintile", "amount_quintile", "volatility_quintile"):
            unavailable.append({"dimension": dim, "reason": "panel not provided"})

    unavailable.extend(
        [
            {
                "dimension": "market_cap",
                "status": "unavailable",
                "reason": "warehouse has only a current snapshot; no historical free-float market cap",
            },
            {
                "dimension": "industry",
                "status": "unavailable",
                "reason": "warehouse has only a current snapshot; no historical industry classification",
            },
        ]
    )
    summary = {
        "horizon": int(cfg.horizon),
        "n_dates": len(dates),
        "regime_definitions": {
            "trend": (
                f"benchmark trailing {cfg.regime_lookback}-trading-day return > "
                f"+{cfg.regime_threshold:.0%} = up; < -{cfg.regime_threshold:.0%} = down; else sideways "
                "(uses data <= t; ex-post evaluation grouping)"
            ),
            "volatility": (
                f"benchmark {cfg.vol_window}-day realised volatility above/below the trailing "
                f"{cfg.vol_median_window}-day median (data <= t); unknown until {cfg.vol_min_history} observations"
            ),
        },
        "unavailable_dimensions": unavailable,
        "note": "ST / delisting attribution and market cap / industry neutralisation are reported separately",
    }
    frame = pl.DataFrame(rows) if rows else pl.DataFrame()
    return {"summary": summary, "frame": frame, "rows": rows}
