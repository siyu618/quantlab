"""Project-wide exception types."""

from __future__ import annotations


class QuantlabError(Exception):
    """Base class for all quantlab errors."""


class ProviderError(QuantlabError):
    """A data provider call failed irrecoverably after retries."""


class DataNotFoundError(QuantlabError):
    """Requested dataset or rows are not available in the local store."""


class BacktestError(QuantlabError):
    """Backtest could not be run with the given inputs or configuration."""


class ReproducibilityError(QuantlabError):
    """Requested data version / input hash does not match local data."""
