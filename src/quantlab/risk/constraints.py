"""Risk constraint definitions & diagnostics shared with portfolio optimization."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from quantlab.risk.factor_risk import RiskForecast


@dataclass
class RiskConstraintSpec:
    max_portfolio_vol: float | None = None  # annualized
    max_tracking_error: float | None = None  # annualized
    max_style_exposure: dict[str, float] = field(default_factory=dict)
    max_industry_weight: float | None = None
    max_industry_deviation: float | None = None


def evaluate_risk_constraints(
    forecast: RiskForecast,
    weights: np.ndarray,
    spec: RiskConstraintSpec,
    *,
    benchmark_weights: np.ndarray | None = None,
) -> dict[str, Any]:
    """Evaluate all risk constraints; returns values + violations list."""
    w = np.asarray(weights, dtype=np.float64)
    violations: list[dict[str, Any]] = []
    vol = forecast.portfolio_vol(w)
    out: dict[str, Any] = {
        "portfolio_vol": vol,
        "max_portfolio_vol": spec.max_portfolio_vol,
        "tracking_error": None,
        "max_tracking_error": spec.max_tracking_error,
        "style_exposures": {},
        "industry_weights": {},
        "violations": violations,
    }
    if spec.max_portfolio_vol is not None and vol > spec.max_portfolio_vol + 1e-9:
        violations.append(
            {"constraint": "max_portfolio_vol", "value": vol, "limit": spec.max_portfolio_vol}
        )
    if spec.max_tracking_error is not None and benchmark_weights is not None:
        te = forecast.tracking_error(w, benchmark_weights)
        out["tracking_error"] = te
        if te > spec.max_tracking_error + 1e-9:
            violations.append(
                {"constraint": "max_tracking_error", "value": te, "limit": spec.max_tracking_error}
            )
    fe = forecast.factor_exposure(w)
    for name, limit in spec.max_style_exposure.items():
        val = fe.get(name, 0.0)
        out["style_exposures"][name] = val
        if abs(val) > float(limit) + 1e-9:
            violations.append(
                {"constraint": f"max_style_exposure:{name}", "value": val, "limit": float(limit)}
            )
    ind = {k.split(":", 1)[1]: v for k, v in fe.items() if k.startswith("industry:")}
    out["industry_weights"] = ind
    if spec.max_industry_weight is not None:
        for name, val in ind.items():
            if val > spec.max_industry_weight + 1e-9:
                violations.append(
                    {
                        "constraint": f"max_industry_weight:{name}",
                        "value": val,
                        "limit": spec.max_industry_weight,
                    }
                )
    if spec.max_industry_deviation is not None and benchmark_weights is not None:
        b = np.asarray(benchmark_weights, dtype=np.float64)
        fx_b = forecast.factor_exposure(b)
        ind_b = {k.split(":", 1)[1]: v for k, v in fx_b.items() if k.startswith("industry:")}
        keys = set(ind) | set(ind_b)
        for name in sorted(keys):
            diff = ind.get(name, 0.0) - ind_b.get(name, 0.0)
            if abs(diff) > spec.max_industry_deviation + 1e-9:
                violations.append(
                    {
                        "constraint": f"max_industry_deviation:{name}",
                        "value": diff,
                        "limit": spec.max_industry_deviation,
                    }
                )
    out["satisfied"] = len(violations) == 0
    return out
