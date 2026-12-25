"""Unified data-provider interface.

A provider fetches one dataset per method and returns a :class:`FetchResult`
containing:

* ``standard``: canonical-schema frame (see :mod:`quantlab.schemas`),
* ``raws``: provider-native payloads, retained for provenance/auditing,
* ``calls``: one :class:`SourceCall` per upstream request (status, latency,
  exact params, error text) so data quality reports can be honest about
  failures and gaps,
* ``gaps``: explicit statements of what the source cannot provide.

Adding a new provider means subclassing :class:`DataProvider`; the storage,
sync, validation and CLI layers depend only on this interface.
"""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import polars as pl


@dataclass(frozen=True)
class SourceCall:
    """Record of one upstream provider request."""

    dataset: str
    function: str
    params: dict[str, Any]
    fetched_at: str
    status: str  # "ok" | "empty" | "error" | "skipped"
    rows: int = 0
    latency_s: float = 0.0
    error: str | None = None
    note: str | None = None
    url: str | None = None


@dataclass
class RawFrame:
    """Provider-native payload exactly as returned (after pandas -> polars)."""

    function: str
    params: dict[str, Any]
    frame: pl.DataFrame


@dataclass(frozen=True)
class GapRecord:
    """A documented limitation of what the provider can supply."""

    dataset: str
    code: str
    message: str


@dataclass
class FetchResult:
    dataset: str
    standard: pl.DataFrame
    raws: list[RawFrame] = field(default_factory=list)
    calls: list[SourceCall] = field(default_factory=list)
    gaps: list[GapRecord] = field(default_factory=list)
    # False when the fetch did not complete cleanly (e.g. an upstream call
    # failed and no fallback recovered it). Failed *recovered* fallback
    # attempts remain visible in ``calls`` but do not make ``complete`` False.
    complete: bool = True
    # Optional per-result provenance override (e.g. a method on the AKShare
    # provider that delegates to BaoStock records provider_name="baostock").
    provider_name: str | None = None
    provider_id: str | None = None

    @property
    def partial_failures(self) -> list[SourceCall]:
        return [c for c in self.calls if c.status == "error"]

    @property
    def ok(self) -> bool:
        """True when the fetch completed without unresolved errors."""
        return self.complete


class DataProvider(ABC):
    """Abstract data provider interface implemented by e.g. ``AKShareProvider``."""

    name: str = "abstract"

    @property
    def provider_id(self) -> str:
        """Identifier recorded in provenance (provider + version)."""
        return f"{self.name}==0"

    @abstractmethod
    def get_trade_calendar(self) -> FetchResult:
        """Return the trading calendar (dataset ``trade_calendar``)."""

    @abstractmethod
    def get_stock_list(self) -> FetchResult:
        """Return current A-share stock list with listing metadata."""

    @abstractmethod
    def get_delistings(self) -> FetchResult:
        """Return delisted A-share companies with delisting dates."""

    @abstractmethod
    def get_stock_bars(
        self, symbol: str, start_date: dt.date, end_date: dt.date
    ) -> FetchResult:
        """Return unadjusted daily bars for an A-share stock."""

    @abstractmethod
    def get_etf_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        """Return unadjusted daily bars for an ETF."""

    @abstractmethod
    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        """Return daily bars for an index."""

    @abstractmethod
    def get_adj_factors(self, symbol: str) -> FetchResult:
        """Return multiplicative back-adjustment factors for a stock."""

    @abstractmethod
    def get_etf_dividends(self, symbol: str) -> FetchResult:
        """Return ETF cash dividend events."""

    def get_stock_dividends(self, symbol: str) -> FetchResult:
        """Return stock cash dividend and bonus/transfer share events.

        Optional capability: the default implementation reports an empty,
        complete result so providers without corporate-action support keep working.
        """
        from quantlab import schemas

        return FetchResult(
            dataset="stock_dividends",
            standard=schemas.empty_frame("stock_dividends"),
            calls=[],
            complete=True,
        )

    @abstractmethod
    def get_st_status(self, symbols: list[str] | None = None) -> FetchResult:
        """Return historical ST intervals (best effort; gaps must be recorded)."""

    @abstractmethod
    def get_suspensions(
        self, symbols: list[str] | None = None, dates: list[str] | None = None
    ) -> FetchResult:
        """Return best-effort suspension records."""

    @abstractmethod
    def get_limit_status(
        self, dates: list[dt.date], symbols: list[str] | None = None
    ) -> FetchResult:
        """Return limit-up / limit-down pool membership for the given trade dates."""
