"""Analytics package: performance metrics and benchmark-relative analysis."""

from quantlab.analytics.performance import (
    PerformanceAnalyzer,
    compare_returns,
    comparison_metrics,
    compute_monthly_returns,
    compute_period_metrics,
    compute_portfolio_metrics,
    compute_yearly_returns,
)

__all__ = [
    "PerformanceAnalyzer",
    "compare_returns",
    "comparison_metrics",
    "compute_monthly_returns",
    "compute_period_metrics",
    "compute_portfolio_metrics",
    "compute_yearly_returns",
]
