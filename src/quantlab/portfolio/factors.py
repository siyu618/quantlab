"""Compatibility re-exports: factor implementation lives in :mod:`quantlab.factors`."""

from quantlab.factors.compute import compute_factor_diagnostics, compute_factor_panel

__all__ = ["compute_factor_diagnostics", "compute_factor_panel"]
