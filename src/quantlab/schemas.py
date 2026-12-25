"""Canonical dataset schemas and dataset registry.

All standardized tables use ASCII snake_case column names and explicit units:

* ``volume`` is in shares (股), not lots (手).
* ``amount`` is in CNY (元).
* ``pct_chg_pct`` and ``turnover_rate_pct`` are percentages (e.g. 1.25 means 1.25%).
* Prices in bar tables are *unadjusted* (不复权). Adjustment factors and dividend
  events are stored in separate datasets and are never merged into bar prices on
  disk.

Every table is partitioned into one Parquet file per partition key under
``<data_dir>/standardized/<dataset>/<partition_key>.parquet``.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

DATE = pl.Date
STR = pl.String
F64 = pl.Float64


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    description: str
    columns: tuple[tuple[str, pl.DataType], ...]
    primary_key: tuple[str, ...]
    partition_by: str  # "single" | "symbol" | "trade_date"
    snapshot: bool  # True: replacing a partition overwrites it; False: merge + dedupe
    sort_keys: tuple[str, ...]
    date_column: str | None = None

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.columns)

    @property
    def schema(self) -> dict[str, pl.DataType]:
        return dict(self.columns)

    def empty(self) -> pl.DataFrame:
        return pl.DataFrame(schema=self.schema)


def _bars_spec(name: str, description: str) -> DatasetSpec:
    return DatasetSpec(
        name=name,
        description=description,
        columns=(
            ("symbol", STR),
            ("date", DATE),
            ("open", F64),
            ("high", F64),
            ("low", F64),
            ("close", F64),
            ("volume", F64),
            ("amount", F64),
            ("pct_chg_pct", F64),
            ("turnover_rate_pct", F64),
            ("source", STR),
        ),
        primary_key=("symbol", "date"),
        partition_by="symbol",
        snapshot=False,
        sort_keys=("symbol", "date"),
        date_column="date",
    )


SPECS: dict[str, DatasetSpec] = {
    "trade_calendar": DatasetSpec(
        name="trade_calendar",
        description="A-share trading calendar (SSE/SZSE schedule, historical + published future days).",
        columns=(("trade_date", DATE),),
        primary_key=("trade_date",),
        partition_by="single",
        snapshot=True,
        sort_keys=("trade_date",),
        date_column="trade_date",
    ),
    "stock_list": DatasetSpec(
        name="stock_list",
        description=(
            "Current A-share stock list snapshot from SSE/SZSE/BSE with board and listing date. "
            "This is an as-of snapshot, not point-in-time membership."
        ),
        columns=(
            ("symbol", STR),
            ("name", STR),
            ("exchange", STR),
            ("board", STR),
            ("list_date", DATE),
            ("as_of_date", DATE),
            ("source", STR),
        ),
        primary_key=("symbol",),
        partition_by="single",
        snapshot=True,
        sort_keys=("symbol",),
        date_column=None,
    ),
    "delistings": DatasetSpec(
        name="delistings",
        description=(
            "Delisted A-share companies from SSE/SZSE with listing and delisting dates "
            "where AKShare exposes them."
        ),
        columns=(
            ("symbol", STR),
            ("name", STR),
            ("exchange", STR),
            ("list_date", DATE),
            ("delist_date", DATE),
            ("source", STR),
        ),
        primary_key=("symbol",),
        partition_by="single",
        snapshot=True,
        sort_keys=("symbol",),
        date_column="delist_date",
    ),
    "stock_bars": _bars_spec(
        "stock_bars", "Unadjusted daily OHLCV bars for A-share stocks (volume in shares, amount in CNY)."
    ),
    "etf_bars": _bars_spec(
        "etf_bars", "Unadjusted daily OHLCV bars for exchange-traded funds (volume in shares, amount in CNY)."
    ),
    "index_bars": _bars_spec(
        "index_bars", "Daily OHLCV bars for indices (amount may be null when source does not provide it)."
    ),
    "adj_factors": DatasetSpec(
        name="adj_factors",
        description=(
            "Multiplicative back-adjustment (后复权) factors for stocks: "
            "hfq_price = raw_price * hfq_factor where hfq_factor is the latest event "
            "with effective_date <= trade_date. Stored separately from raw prices."
        ),
        columns=(
            ("symbol", STR),
            ("effective_date", DATE),
            ("hfq_factor", F64),
            ("source", STR),
        ),
        primary_key=("symbol", "effective_date"),
        partition_by="symbol",
        snapshot=True,
        sort_keys=("symbol", "effective_date"),
        date_column="effective_date",
    ),
    "etf_dividends": DatasetSpec(
        name="etf_dividends",
        description=(
            "ETF cash dividend events: ex_date, cumulative dividend per share and the "
            "per-event dividend per share derived as the consecutive difference."
        ),
        columns=(
            ("symbol", STR),
            ("ex_date", DATE),
            ("cumulative_dividend_per_share", F64),
            ("dividend_per_share", F64),
            ("source", STR),
        ),
        primary_key=("symbol", "ex_date"),
        partition_by="symbol",
        snapshot=True,
        sort_keys=("symbol", "ex_date"),
        date_column="ex_date",
    ),
    "stock_dividends": DatasetSpec(
        name="stock_dividends",
        description=(
            "Stock cash dividends and bonus/transfer share events (分红送转) with ex-date: "
            "cash dividend per share and bonus/transfer shares per share (converted from the "
            "source's per-10-share units). Stored separately from raw prices; dates are ex-dates."
        ),
        columns=(
            ("symbol", STR),
            ("ex_date", DATE),
            ("cash_dividend_per_share", F64),
            ("bonus_shares_per_share", F64),
            ("transfer_shares_per_share", F64),
            ("record_date", DATE),
            ("pay_date", DATE),
            ("plan_progress", STR),
            ("source", STR),
        ),
        primary_key=("symbol", "ex_date"),
        partition_by="symbol",
        snapshot=True,
        sort_keys=("symbol", "ex_date"),
        date_column="ex_date",
    ),
    "st_status": DatasetSpec(
        name="st_status",
        description=(
            "Historical ST / *ST intervals reconstructed from SZSE short-name change records "
            "(Shenzhen listings only; Shanghai/Beijing coverage is a recorded gap)."
        ),
        columns=(
            ("symbol", STR),
            ("start_date", DATE),
            ("end_date", DATE),
            ("st_name", STR),
            ("source", STR),
        ),
        primary_key=("symbol", "start_date"),
        partition_by="single",
        snapshot=True,
        sort_keys=("symbol", "start_date"),
        date_column="start_date",
    ),
    "suspensions": DatasetSpec(
        name="suspensions",
        description=(
            "Best-effort suspension records from Eastmoney's suspension table "
            "(one record per security, incomplete history; coverage note records the limitation)."
        ),
        columns=(
            ("symbol", STR),
            ("name", STR),
            ("exchange", STR),
            ("market", STR),
            ("suspend_start", DATE),
            ("suspend_end", DATE),
            ("resume_date", DATE),
            ("duration_label", STR),
            ("reason", STR),
            ("source", STR),
            ("coverage_note", STR),
        ),
        primary_key=("symbol", "suspend_start", "source"),
        partition_by="single",
        snapshot=False,
        sort_keys=("symbol", "suspend_start", "source"),
        date_column="suspend_start",
    ),
    "limit_status": DatasetSpec(
        name="limit_status",
        description=(
            "Daily limit-up / limit-down pool membership from Eastmoney (涨停股池 / 跌停股池). "
            "Only available for recent trading days; missing dates mean 'not fetched / unavailable', "
            "not 'no limit events'."
        ),
        columns=(
            ("symbol", STR),
            ("name", STR),
            ("trade_date", DATE),
            ("limit_type", STR),
            ("close", F64),
            ("pct_chg_pct", F64),
            ("turnover_rate_pct", F64),
            ("amount", F64),
            ("streak", F64),
            ("source", STR),
        ),
        primary_key=("symbol", "trade_date", "limit_type"),
        partition_by="trade_date",
        snapshot=True,
        sort_keys=("trade_date", "symbol", "limit_type"),
        date_column="trade_date",
    ),
    # ---------------------------------------------------------- Phase 3.2 PIT data
    "share_capital": DatasetSpec(
        name="share_capital",
        description=(
            "Point-in-time share capital events (shares, not 万股): total_shares / float_shares "
            "from cninfo p_stock2215 (effective_date, announcement_date, available_date) and "
            "explicitly estimated fallbacks (is_estimated=true, e.g. Baidu total market cap "
            "implied shares for delisted names with no cninfo records)."
        ),
        columns=(
            ("symbol", STR),
            ("effective_date", DATE),
            ("announcement_date", DATE),
            ("available_date", DATE),
            ("total_shares", F64),
            ("float_shares", F64),
            ("free_float_shares", F64),
            ("change_reason", STR),
            ("source", STR),
            ("retrieved_at", STR),
            ("is_estimated", pl.Boolean),
        ),
        primary_key=("symbol", "effective_date", "source"),
        partition_by="symbol",
        snapshot=True,
        sort_keys=("symbol", "effective_date", "source"),
        date_column="effective_date",
    ),
    "float_shares_daily": DatasetSpec(
        name="float_shares_daily",
        description=(
            "Daily 流通股本 (shares) reported by Sina stock_zh_a_hist_sina payload field "
            "outstanding_share (already stored in raw stock bar payloads; extracted without "
            "re-fetching). One row per traded day; available_date = trade date."
        ),
        columns=(
            ("symbol", STR),
            ("date", DATE),
            ("float_shares", F64),
            ("source", STR),
            ("retrieved_at", STR),
        ),
        primary_key=("symbol", "date", "source"),
        partition_by="symbol",
        snapshot=True,
        sort_keys=("symbol", "date", "source"),
        date_column="date",
    ),
    "trading_status_history": DatasetSpec(
        name="trading_status_history",
        description=(
            "Historical ST and suspension intervals for SH+SZ from BaoStock daily "
            "isST / tradestatus flags (2015+, symbol-level intervals). event_type is "
            "'st' or 'suspension'; BJ is not covered (recorded gap)."
        ),
        columns=(
            ("symbol", STR),
            ("event_type", STR),
            ("start_date", DATE),
            ("end_date", DATE),
            ("trading_days", pl.Int32),
            ("source", STR),
            ("retrieved_at", STR),
        ),
        primary_key=("symbol", "event_type", "start_date", "source"),
        partition_by="symbol",
        snapshot=True,
        sort_keys=("symbol", "event_type", "start_date"),
        date_column="start_date",
    ),
    "industry_sw": DatasetSpec(
        name="industry_sw",
        description=(
            "Shenwan (SW 2021) industry classification history from "
            "stock_industry_clf_hist_sw(): symbol, effective start_date, 6-digit industry_code, "
            "update_time. Names/coarse CSRC classification live in industry_csrc."
        ),
        columns=(
            ("symbol", STR),
            ("effective_date", DATE),
            ("available_date", DATE),
            ("industry_code", STR),
            ("industry_name", STR),
            ("standard", STR),
            ("source", STR),
            ("retrieved_at", STR),
        ),
        primary_key=("symbol", "effective_date", "source"),
        partition_by="single",
        snapshot=True,
        sort_keys=("symbol", "effective_date"),
        date_column="effective_date",
    ),
    "industry_csrc": DatasetSpec(
        name="industry_csrc",
        description=(
            "CSRC industry classification snapshots for all stocks from BaoStock "
            "query_stock_industry(date=...): snapshot date, updateDate (effective date), named "
            "industry classification. Monthly snapshots 2015-2026."
        ),
        columns=(
            ("symbol", STR),
            ("date", DATE),
            ("effective_date", DATE),
            ("industry_code", STR),
            ("industry_name", STR),
            ("standard", STR),
            ("source", STR),
            ("retrieved_at", STR),
        ),
        primary_key=("symbol", "date", "source"),
        partition_by="trade_date",
        snapshot=True,
        sort_keys=("date", "symbol"),
        date_column="date",
    ),
    "index_constituents": DatasetSpec(
        name="index_constituents",
        description=(
            "Index constituents: historical month-end point-in-time snapshots for CSI 300 "
            "(000300) and CSI 500 (000905) from BaoStock query_hs300_stocks/query_zz500_stocks "
            "(is_point_in_time=true), plus current-only snapshots for CSI 1000/2000 from CSIndex "
            "(is_point_in_time=false; never backfilled as history)."
        ),
        columns=(
            ("index_symbol", STR),
            ("date", DATE),
            ("symbol", STR),
            ("is_point_in_time", pl.Boolean),
            ("source", STR),
            ("retrieved_at", STR),
        ),
        primary_key=("index_symbol", "date", "symbol", "source"),
        partition_by="index_symbol",
        snapshot=False,
        sort_keys=("index_symbol", "date", "symbol"),
        date_column="date",
    ),
    "name_changes": DatasetSpec(
        name="name_changes",
        description=(
            "Historical security short-name changes from SZSE stock_info_sz_change_name "
            "('简称变更'); SH dated name changes are unavailable (recorded gap)."
        ),
        columns=(
            ("symbol", STR),
            ("change_date", DATE),
            ("name_before", STR),
            ("name_after", STR),
            ("source", STR),
            ("retrieved_at", STR),
        ),
        primary_key=("symbol", "change_date", "source"),
        partition_by="single",
        snapshot=True,
        sort_keys=("symbol", "change_date"),
        date_column="change_date",
    ),
}

# Logical groups used by the CLI's ``--datasets all`` expansion.
REFERENCE_DATASETS = ("trade_calendar", "stock_list", "delistings")
STATUS_DATASETS = ("st_status", "suspensions", "limit_status")
BAR_DATASETS = ("stock_bars", "etf_bars", "index_bars")
FACTOR_DATASETS = ("adj_factors", "etf_dividends", "stock_dividends")
# Phase 3.2 point-in-time reference datasets (explicit opt-in; not part of "all"
# so Phase 1/2 providers and backward-compatible sync behaviour are unchanged).
PHASE3_2_DATASETS = (
    "share_capital",
    "float_shares_daily",
    "trading_status_history",
    "industry_sw",
    "industry_csrc",
    "index_constituents",
    "name_changes",
)

ALL_DATASETS = tuple(SPECS.keys())


def normalize_frame(frame: pl.DataFrame, spec: DatasetSpec) -> pl.DataFrame:
    """Validate columns and cast a frame to the canonical schema.

    Missing columns are an error so provider bugs are detected early. Extra
    columns are dropped (raw payloads keep provider-native columns separately).
    """
    missing = [c for c in spec.column_names if c not in frame.columns]
    if missing:
        raise ValueError(f"{spec.name}: missing canonical columns {missing}; got {frame.columns}")
    exprs = [pl.col(name).cast(dtype).alias(name) for name, dtype in spec.columns]
    return frame.select(exprs).sort(list(spec.sort_keys))


def empty_frame(dataset: str) -> pl.DataFrame:
    return SPECS[dataset].empty()
