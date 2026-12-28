"""Risk-exposure history, risk-contribution tables and factor return attribution."""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np
import polars as pl

from quantlab.risk.base import RiskModelError
from quantlab.risk.exposures import ExposurePanel
from quantlab.risk.factor_risk import RiskForecast


def risk_contribution_table(
    forecast: RiskForecast,
    weights: np.ndarray,
    *,
    top_n: int = 50,
) -> pl.DataFrame:
    """Per-stock risk contribution table sorted by |component variance|."""
    w = np.asarray(weights, dtype=np.float64)
    rc = forecast.risk_contributions(w)
    n = forecast.n_assets
    rows = []
    for i in range(n):
        rows.append(
            {
                "symbol": forecast.symbols[i],
                "weight": float(w[i]),
                "specific_vol": float(forecast.specific_vol()[i]),
                "factor_component_var": float(rc["factor_component_variance"][i]),
                "specific_component_var": float(rc["specific_component_variance"][i]),
                "component_var": float(rc["component_variance"][i]),
                "component_vol": float(rc["component_vol"][i]),
                "marginal_vol": float(rc["marginal_vol"][i]),
                "pct_risk": float(rc["pct_contribution"][i]),
            }
        )
    df = pl.DataFrame(rows).sort("component_var", descending=True)
    return df.head(top_n) if top_n and df.height > top_n else df


def factor_risk_table(forecast: RiskForecast, weights: np.ndarray) -> pl.DataFrame:
    frc = forecast.factor_risk_contributions(weights)
    rows = []
    total = frc["total_variance"]
    for name, var in frc["by_factor"].items():
        rows.append(
            {
                "factor": name,
                "factor_type": "industry" if name.startswith("industry:") else "style",
                "variance_contribution": float(var),
                "share_of_total_risk": float(var / total) if total > 0 else None,
                "exposure": float(forecast.factor_exposure(weights).get(name, 0.0)),
            }
        )
    rows.append(
        {
            "factor": "specific",
            "factor_type": "specific",
            "variance_contribution": float(frc["specific_variance"]),
            "share_of_total_risk": float(frc["specific_variance"] / total) if total > 0 else None,
            "exposure": None,
        }
    )
    return pl.DataFrame(rows)


def exposure_history(
    exposures: ExposurePanel,
    weights_by_date: dict[dt.date, np.ndarray],
    *,
    dates: list[dt.date] | None = None,
) -> pl.DataFrame:
    """Style + industry factor exposure history for portfolio weights by date."""
    use_dates = sorted(dates or list(weights_by_date.keys()))
    rows: list[dict[str, Any]] = []
    for d in use_dates:
        if d not in weights_by_date:
            continue
        if not exposures.has_date(d):
            continue
        w = np.asarray(weights_by_date[d], dtype=np.float64)
        if len(w) != exposures.n_syms:
            raise RiskModelError("weights length mismatch with exposure panel")
        x = exposures.matrix(d)
        fx = x.T @ w
        for name, val in zip(exposures.factor_names, fx, strict=True):
            rows.append({"date": d, "factor": name, "exposure": float(val)})
    return pl.DataFrame(rows) if rows else pl.DataFrame(schema={"date": pl.Date, "factor": pl.String, "exposure": pl.Float64})


def factor_return_attribution(
    weights_by_period: list[tuple[dt.date, np.ndarray]],
    exposures: ExposurePanel,
    factor_returns_by_period: list[np.ndarray],
    specific_returns_by_period: list[np.ndarray],
    realized_returns_by_period: list[float] | None = None,
) -> dict[str, Any]:
    """Decompose realized portfolio returns into factor + specific components.

    ``weights_by_period`` are start-of-period weights at dates aligned with
    ``exposures``; ``factor_returns_by_period`` / ``specific_returns_by_period``
    are per-period factor and stock-specific returns (already realized, PIT
    diagnostic only).  Returns components that sum to the realized portfolio
    return (reconciliation error reported).
    """
    n_p = min(len(weights_by_period), len(factor_returns_by_period), len(specific_returns_by_period))
    if n_p == 0:
        return {"n_periods": 0, "periods": [], "additivity_error": None}
    rows: list[dict[str, Any]] = []
    factor_names = exposures.factor_names
    totals = {"factor": 0.0, "specific": 0.0, "portfolio": 0.0, "realized": 0.0}
    for t in range(n_p):
        d, w = weights_by_period[t]
        w = np.asarray(w, dtype=np.float64)
        f = np.asarray(factor_returns_by_period[t], dtype=np.float64)
        spec = np.asarray(specific_returns_by_period[t], dtype=np.float64)
        if not exposures.has_date(d):
            continue
        x = exposures.matrix(d)
        factor_ret = float((x @ f) @ w)
        specific_ret = float(np.dot(w[np.isfinite(spec)], spec[np.isfinite(spec)]))
        # If some weights lack specific returns use 0; reconciliation compares
        # against the same stock-level decomposition where both are defined.
        port_ret = factor_ret + specific_ret
        realized = None
        if realized_returns_by_period is not None and t < len(realized_returns_by_period):
            realized = float(realized_returns_by_period[t])
        rows.append(
            {
                "date": str(d),
                "factor_return": factor_ret,
                "specific_return": specific_ret,
                "sum_return": port_ret,
                "realized_return": realized,
                "reconciliation_gap": (realized - port_ret) if realized is not None else None,
                "gross_exposure": float(np.abs(w).sum()),
                "net_exposure": float(w.sum()),
                "factor_names": list(factor_names),
            }
        )
        totals["factor"] += factor_ret
        totals["specific"] += specific_ret
        totals["portfolio"] += port_ret
        if realized is not None:
            totals["realized"] += realized
    return {
        "n_periods": len(rows),
        "periods": rows,
        "factor_total": totals["factor"],
        "specific_total": totals["specific"],
        "portfolio_total": totals["portfolio"],
        "realized_total": totals["realized"] if realized_returns_by_period is not None else None,
        "additivity_error": (
            float(abs(totals["realized"] - (totals["factor"] + totals["specific"])))
            if realized_returns_by_period is not None
            else 0.0
        ),
        "note": (
            "Specific residual is NOT Alpha; it is unexplained return after style/industry exposures. "
            "When realized_returns_by_period is supplied, additivity_error measures realized - (factor + specific); "
            "otherwise portfolio_total is defined as factor + specific and the error is algebraically zero."
        ),
    }


def forecast_vs_realized_table(
    forecasts: dict[dt.date, float],
    realized_by_date: dict[dt.date, float],
) -> pl.DataFrame:
    """Forecast vs realized annualized volatility over aligned periods."""
    rows = []
    for d in sorted(set(forecasts) & set(realized_by_date)):
        f = float(forecasts[d])
        r = float(realized_by_date[d])
        rows.append(
            {
                "date": d,
                "forecast_vol": f,
                "realized_vol": r,
                "ratio": (r / f) if f > 0 else None,
                "abs_error": abs(r - f),
            }
        )
    return pl.DataFrame(rows) if rows else pl.DataFrame(
        schema={"date": pl.Date, "forecast_vol": pl.Float64, "realized_vol": pl.Float64, "ratio": pl.Float64, "abs_error": pl.Float64}
    )
