"""Compatibility re-exports: portfolio metrics live in :mod:`quantlab.analytics`."""

from quantlab.analytics.performance import (
    TRADING_DAYS_PER_YEAR,
    comparison_metrics,
    compute_portfolio_metrics,
    compute_yearly_returns,
)

__all__ = [
    "TRADING_DAYS_PER_YEAR",
    "comparison_metrics",
    "compute_portfolio_metrics",
    "compute_yearly_returns",
]
