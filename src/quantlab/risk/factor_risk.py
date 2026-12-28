"""Cross-sectional factor risk model: r = X f + epsilon, Sigma = X F X^T + D.

Factor returns are estimated by weekly cross-sectional OLS of forward weekly
returns on lagged PIT exposures (so the return for week t is regressed on
exposures known at the end of week t-1).  Factor covariance uses EWMA /
Ledoit-Wolf shrinkage with PSD projection; specific risk is diagonal EWMA of
squared residuals.  All portfolio risk operations act on the low-rank form
(n x k) without ever forming or inverting an n x n stock covariance matrix.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from quantlab.risk.base import RiskModelError, RiskModelSpec
from quantlab.risk.covariance import estimate_factor_covariance
from quantlab.risk.exposures import ExposurePanel
from quantlab.risk.specific_risk import ewma_specific_variance


def weekly_exposure_dates(panel: Any, *, every_n: int = 5) -> list[dt.date]:
    """Regular ~weekly grid of calendar dates covering the whole panel."""
    idx = list(range(0, panel.n_days, max(1, int(every_n))))
    return [panel.calendar[i] for i in idx]


@dataclass
class RiskForecast:
    date: dt.date
    symbols: list[str]
    factor_names: tuple[str, ...]
    exposures: np.ndarray  # X [n, k] (first column = market intercept)
    factor_cov: np.ndarray  # F [k, k] annualized
    specific_var: np.ndarray  # D [n] annualized
    diagnostics: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def n_assets(self) -> int:
        return len(self.symbols)

    @property
    def n_factors(self) -> int:
        return len(self.factor_names)

    def specific_vol(self) -> np.ndarray:
        return np.sqrt(np.maximum(self.specific_var, 0.0))

    def subset(self, indices: np.ndarray | list[int]) -> RiskForecast:
        """Restrict the forecast to a subset of assets (aligned order)."""
        idx = np.asarray(indices, dtype=np.int64)
        return RiskForecast(
            date=self.date,
            symbols=[self.symbols[int(i)] for i in idx],
            factor_names=self.factor_names,
            exposures=self.exposures[idx, :].copy(),
            factor_cov=self.factor_cov.copy(),
            specific_var=self.specific_var[idx].copy(),
            diagnostics=dict(self.diagnostics),
            meta=dict(self.meta),
        )

    def portfolio_variance(self, weights: np.ndarray) -> float:
        w = np.asarray(weights, dtype=np.float64)
        if len(w) != self.n_assets:
            raise RiskModelError(f"weights length {len(w)} != n_assets {self.n_assets}")
        xw = self.exposures.T @ w
        return float(xw @ self.factor_cov @ xw + float(np.dot(w * w, self.specific_var)))

    def portfolio_vol(self, weights: np.ndarray) -> float:
        return float(np.sqrt(max(self.portfolio_variance(weights), 0.0)))

    def tracking_error(self, weights: np.ndarray, benchmark_weights: np.ndarray) -> float:
        w = np.asarray(weights, dtype=np.float64)
        b = np.asarray(benchmark_weights, dtype=np.float64)
        return self.portfolio_vol(w - b)

    def factor_exposure(self, weights: np.ndarray) -> dict[str, float]:
        w = np.asarray(weights, dtype=np.float64)
        xw = self.exposures.T @ w
        return {str(name): float(val) for name, val in zip(self.factor_names, xw, strict=True)}

    def dense_covariance(self, *, max_assets: int = 2000) -> np.ndarray:
        """Explicit covariance for small subsets/tests; refuses huge matrices."""
        if self.n_assets > max_assets:
            raise RiskModelError(
                f"dense_covariance refused for n={self.n_assets} > {max_assets}; use low-rank operators"
            )
        return self.exposures @ self.factor_cov @ self.exposures.T + np.diag(self.specific_var)

    def risk_contributions(self, weights: np.ndarray) -> dict[str, Any]:
        """Per-stock factor/specific risk contributions (variance-additive)."""
        w = np.asarray(weights, dtype=np.float64)
        x = self.exposures
        xw = x.T @ w
        fxw = self.factor_cov @ xw
        sigma_w = x @ fxw + self.specific_var * w
        total_var = float(w @ sigma_w)
        total_vol = float(np.sqrt(max(total_var, 0.0)))
        comp_var = w * sigma_w
        factor_comp_var = w * (x @ fxw)
        specific_comp_var = (w * w) * self.specific_var
        marginal_var = sigma_w
        marginal_vol = sigma_w / max(total_vol, 1e-18)
        # percentage contribution to total risk (variance terms sum to 100%)
        pct = comp_var / total_var if total_var > 0 else np.zeros_like(w)
        return {
            "total_variance": total_var,
            "total_vol": total_vol,
            "component_variance": comp_var,
            "component_vol": comp_var / max(total_vol, 1e-18),
            "factor_component_variance": factor_comp_var,
            "specific_component_variance": specific_comp_var,
            "marginal_variance": marginal_var,
            "marginal_vol": marginal_vol,
            "pct_contribution": pct,
            "sum_component_variance": float(comp_var.sum()),
            "additivity_error": float(abs(comp_var.sum() - total_var)),
            "factor_variance_sum": float(factor_comp_var.sum()),
            "specific_variance_sum": float(specific_comp_var.sum()),
        }

    def factor_risk_contributions(self, weights: np.ndarray) -> dict[str, Any]:
        """Variance decomposition by factor and style/industry/specific groups."""
        w = np.asarray(weights, dtype=np.float64)
        xw = self.exposures.T @ w
        fxw = self.factor_cov @ xw
        factor_var = float(xw @ fxw)
        specific_var = float(np.dot(w * w, self.specific_var))
        total_var = factor_var + specific_var
        comp = xw * fxw
        by_factor = {str(name): float(val) for name, val in zip(self.factor_names, comp, strict=True)}
        group_style = 0.0
        group_industry = 0.0
        for name, val in by_factor.items():
            if name == "market":
                group_style += val
            elif name.startswith("industry:"):
                group_industry += val
            else:
                group_style += val
        return {
            "total_variance": total_var,
            "total_vol": float(np.sqrt(max(total_var, 0.0))),
            "factor_variance": factor_var,
            "specific_variance": specific_var,
            "factor_share": factor_var / total_var if total_var > 0 else None,
            "specific_share": specific_var / total_var if total_var > 0 else None,
            "style_variance": group_style,
            "industry_variance": group_industry,
            "style_share": group_style / total_var if total_var > 0 else None,
            "industry_share": group_industry / total_var if total_var > 0 else None,
            "by_factor": by_factor,
            "additivity_error": float(abs((comp.sum() + specific_var) - total_var)),
        }

    def style_exposures(self, weights: np.ndarray) -> dict[str, float]:
        fe = self.factor_exposure(weights)
        return {k: v for k, v in fe.items() if k != "market" and not k.startswith("industry:")}

    def industry_exposures(self, weights: np.ndarray) -> dict[str, float]:
        fe = self.factor_exposure(weights)
        return {k: v for k, v in fe.items() if k.startswith("industry:")}

    @classmethod
    def forecast_vs_realized(
        cls,
        forecast_vol: float,
        realized_returns: np.ndarray,
        *,
        periods_per_year: float = 252.0,
    ) -> dict[str, Any]:
        r = np.asarray(realized_returns, dtype=np.float64)
        r = r[np.isfinite(r)]
        if len(r) < 2:
            return {"n_obs": int(len(r)), "realized_vol": None, "forecast_vol": float(forecast_vol)}
        realized = float(np.std(r, ddof=1) * np.sqrt(periods_per_year))
        return {
            "n_obs": int(len(r)),
            "forecast_vol": float(forecast_vol),
            "realized_vol": realized,
            "ratio_realized_to_forecast": realized / forecast_vol if forecast_vol > 0 else None,
            "abs_error": abs(realized - forecast_vol),
        }


def _weekly_returns(panel: Any, r_prev: int, r_cur: int) -> np.ndarray:
    c0 = panel.adj_close[r_prev].astype(np.float64) if r_prev >= 0 else None
    c1 = panel.adj_close[r_cur].astype(np.float64)
    if c0 is None:
        return np.full(panel.n_syms, np.nan)
    ok = np.isfinite(c0) & np.isfinite(c1) & (c0 > 0) & (c1 > 0)
    out = np.full(panel.n_syms, np.nan)
    out[ok] = c1[ok] / c0[ok] - 1.0
    return out


@dataclass
class FactorHistory:
    dates: list[dt.date]
    factor_names: tuple[str, ...]
    factor_returns: np.ndarray  # [T, k]
    residuals: np.ndarray  # [T, n_syms]
    row_counts: list[int]


def estimate_factor_return_history(
    panel: Any,
    exposures: ExposurePanel,
    *,
    end_date: dt.date | None = None,
    min_stocks: int = 100,
    ridge: float = 1e-8,
) -> FactorHistory:
    """Cross-sectional OLS factor returns for all exposure-grid weeks <= end_date."""
    dates = exposures.dates
    if end_date is not None:
        dates = [d for d in dates if d <= end_date]
    if not dates:
        raise RiskModelError("no exposure dates available for factor history")
    factor_names = ("market",) + exposures.factor_names
    k = len(factor_names)
    f_list: list[np.ndarray] = []
    res_list: list[np.ndarray] = []
    used_dates: list[dt.date] = []
    counts: list[int] = []
    n_syms = exposures.n_syms
    for i in range(1, len(dates)):
        d_prev = dates[i - 1]
        d_cur = dates[i]
        r_prev = panel.date_row(d_prev)
        r_cur = panel.date_row(d_cur)
        if r_prev is None or r_cur is None or r_cur <= r_prev:
            continue
        gap_days = (d_cur - d_prev).days
        if gap_days > 20 or gap_days < 1:
            continue
        y = _weekly_returns(panel, int(r_prev), int(r_cur))
        x_prev = exposures.matrix(d_prev)  # styles + industry dummies (reference sector omitted)
        if x_prev.shape[0] != n_syms:
            continue
        ok = np.isfinite(y) & (panel.tradable[int(r_prev)] | panel.tradable[int(r_cur)])
        mask = ok & np.isfinite(x_prev).all(axis=1)
        idx = np.flatnonzero(mask)
        if len(idx) < max(min_stocks, k * 3):
            continue
        xm = x_prev[idx]
        ym = y[idx]
        # Identified parameterization: market factor m_t = cross-sectional EW
        # mean return of the regression sample; then regress excess returns
        # (y - m_t) on style exposures + industry dummies (reference sector
        # relative effect 0) WITHOUT an intercept.  This avoids the old bug where
        # an intercept plus omitted reference sector made the "market" factor
        # the return of one small/reference sector group.
        mkt = float(ym.mean())
        y_excess = ym - mkt
        gram = xm.T @ xm + ridge * np.eye(xm.shape[1])
        rhs = xm.T @ y_excess
        try:
            f_rel = np.linalg.solve(gram, rhs)
        except np.linalg.LinAlgError:
            f_rel, *_ = np.linalg.lstsq(xm, y_excess, rcond=None)
        f = np.concatenate([[mkt], f_rel])
        resid = np.full(n_syms, np.nan, dtype=np.float64)
        resid[idx] = ym - (mkt + xm @ f_rel)
        f_list.append(f)
        res_list.append(resid)
        used_dates.append(d_cur)
        counts.append(int(len(idx)))
    if len(f_list) < 2:
        raise RiskModelError(
            f"insufficient weekly cross-sections for factor risk model (got {len(f_list)})"
        )
    return FactorHistory(
        dates=used_dates,
        factor_names=factor_names,
        factor_returns=np.vstack(f_list),
        residuals=np.vstack(res_list).astype(np.float32),
        row_counts=counts,
    )


def fit_risk_model_from_history(
    hist: FactorHistory,
    exposures: ExposurePanel,
    as_of_date: dt.date,
    *,
    spec: RiskModelSpec | None = None,
    factor_cov_method: str | None = None,
) -> RiskForecast:
    """Fit the risk model at ``as_of_date`` from a precomputed factor history.

    Uses only history dates <= as_of_date (PIT) and recomputes the trailing
    factor covariance and specific variance windows cheaply.
    """
    spec = spec or RiskModelSpec()
    if not exposures.has_date(as_of_date):
        raise RiskModelError(f"as_of_date {as_of_date} missing from exposure grid")
    # select history rows strictly <= as_of_date
    keep = np.array([d <= as_of_date for d in hist.dates], dtype=bool)
    if keep.sum() < 2:
        raise RiskModelError(f"insufficient factor history on/before {as_of_date}")
    hist = FactorHistory(
        dates=[d for d, kp in zip(hist.dates, keep, strict=True) if kp],
        factor_names=hist.factor_names,
        factor_returns=hist.factor_returns[keep],
        residuals=hist.residuals[keep],
        row_counts=[c for c, kp in zip(hist.row_counts, keep, strict=True) if kp],
    )
    k = len(hist.factor_names)
    n = exposures.n_syms
    method = factor_cov_method or spec.shrinkage
    lookback = min(len(hist.dates), int(spec.factor_cov_window))
    fr = hist.factor_returns[-lookback:]
    # remove the market (intercept) factor? Keep full covariance so market risk
    # is captured; shrinkage estimates full k x k covariance.
    cov_weekly, cov_diag = estimate_factor_covariance(
        fr,
        method=method,
        halflife=spec.factor_cov_halflife,
        target="constant_correlation",
        fixed_shrinkage=spec.fixed_shrinkage,
    )
    factor_cov_annual = cov_weekly * float(spec.annualization)
    # specific variance from trailing residual weeks
    spec_weeks = min(hist.residuals.shape[0], int(spec.specific_window))
    resid = hist.residuals[-spec_weeks:].astype(np.float64)
    d_annual, spec_diag = ewma_specific_variance(
        resid,
        halflife=spec.specific_halflife,
        annualization=spec.annualization,
        min_annual_vol=spec.min_specific_annual_vol,
    )
    x_base = exposures.matrix(as_of_date)
    x_full = np.hstack([np.ones((n, 1)), x_base])
    factor_names = hist.factor_names
    if len(factor_names) != x_full.shape[1] or len(factor_names) != k:
        raise RiskModelError("factor name / exposure dimension mismatch")
    diagnostics = {
        "factor_cov": cov_diag,
        "specific": spec_diag,
        "history_weeks_total": len(hist.dates),
        "factor_cov_weeks_used": int(lookback),
        "specific_weeks_used": int(spec_weeks),
        "avg_cross_section_stocks": float(np.mean(hist.row_counts)) if hist.row_counts else 0.0,
        "last_history_date": str(hist.dates[-1]),
        "exposure_missing_rates": exposures.missing_rates,
        "industry_missing_fraction_mean": exposures.meta.get("industry_missing_fraction_mean"),
        "industry_reference": exposures.meta.get("industry_reference"),
        "risk_model_type": "lightweight_style_factor_model_not_commercial_barra",
        "annualization": float(spec.annualization),
    }
    return RiskForecast(
        date=as_of_date,
        symbols=list(exposures.symbols),
        factor_names=tuple(factor_names),
        exposures=x_full,
        factor_cov=factor_cov_annual,
        specific_var=d_annual,
        diagnostics=diagnostics,
        meta={
            "spec": spec.to_dict(),
            "factor_cov_method": method,
            "n_assets": n,
            "n_factors": k,
            "formula": "Sigma = X F X^T + D; low-rank operations only",
        },
    )


def fit_risk_model(
    panel: Any,
    exposures: ExposurePanel,
    as_of_date: dt.date,
    *,
    spec: RiskModelSpec | None = None,
    factor_cov_method: str | None = None,
    history: FactorHistory | None = None,
) -> RiskForecast:
    """Fit the lightweight risk model as of close ``as_of_date`` (PIT)."""
    spec = spec or RiskModelSpec()
    if not exposures.has_date(as_of_date):
        raise RiskModelError(f"as_of_date {as_of_date} missing from exposure grid")
    hist = history if history is not None else estimate_factor_return_history(
        panel, exposures, end_date=as_of_date
    )
    return fit_risk_model_from_history(
        hist, exposures, as_of_date, spec=spec, factor_cov_method=factor_cov_method
    )


class RiskModel:
    """Thin stateful wrapper around exposure computation + forecast fitting."""

    def __init__(self, spec: RiskModelSpec | None = None, *, factor_cov_method: str | None = None) -> None:
        self.spec = spec or RiskModelSpec()
        self.factor_cov_method = factor_cov_method

    def fit(
        self,
        panel: Any,
        exposures: ExposurePanel,
        as_of_date: dt.date,
    ) -> RiskForecast:
        return fit_risk_model(
            panel,
            exposures,
            as_of_date,
            spec=self.spec,
            factor_cov_method=self.factor_cov_method,
        )
