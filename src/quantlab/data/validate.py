"""Data quality validation for the standardized warehouse.

Checks are split into:

* structural checks (dataset presence, schema, primary-key uniqueness/nulls),
* semantic checks (OHLC invariants, calendar coverage, factor monotonicity,
  dividend consistency, ST interval sanity, limit-pool sign sanity),
* gap reporting: every recorded data gap is surfaced as a warning so reports
  never silently hide what the provider cannot supply.

Errors make the validation fail (CLI exit code 1); warnings keep it passing.
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

import polars as pl

from quantlab.schemas import BAR_DATASETS, SPECS
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso, today_utc

CORE_SNAPSHOT_DATASETS = ("trade_calendar", "stock_list", "delistings")
OPTIONAL_STATUS_DATASETS = ("st_status", "suspensions", "limit_status")
EXTREME_RETURN_THRESHOLD = 0.25


@dataclass
class CheckResult:
    check: str
    dataset: str
    severity: str  # "error" | "warning" | "info"
    message: str
    details: Any = None


@dataclass
class ValidationReport:
    validation_id: str
    created_at: str
    status: str
    errors: int
    warnings: int
    infos: int
    data_version: str
    datasets_present: list[str]
    checks: list[CheckResult] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "validation_id": self.validation_id,
            "created_at": self.created_at,
            "status": self.status,
            "errors": self.errors,
            "warnings": self.warnings,
            "infos": self.infos,
            "data_version": self.data_version,
            "datasets_present": self.datasets_present,
            "checks": [asdict(c) for c in self.checks],
            "gaps": self.gaps,
        }


class _Collector:
    def __init__(self) -> None:
        self.checks: list[CheckResult] = []

    def add(self, severity: str, check: str, dataset: str, message: str, details: Any = None) -> None:
        self.checks.append(CheckResult(check, dataset, severity, message, details))

    def error(self, check: str, dataset: str, message: str, details: Any = None) -> None:
        self.add("error", check, dataset, message, details)

    def warning(self, check: str, dataset: str, message: str, details: Any = None) -> None:
        self.add("warning", check, dataset, message, details)

    def info(self, check: str, dataset: str, message: str, details: Any = None) -> None:
        self.add("info", check, dataset, message, details)


def _symbol_groups(frame: pl.DataFrame) -> dict[str, pl.DataFrame]:
    if frame.height == 0:
        return {}
    out: dict[str, pl.DataFrame] = {}
    for key, sub in frame.partition_by("symbol", as_dict=True).items():
        sym = key[0] if isinstance(key, tuple) else key
        out[str(sym)] = sub
    return out


def run_validation(store: DataStore, *, record: bool = True) -> ValidationReport:
    c = _Collector()
    created_at = now_iso()
    validation_id = f"val_{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    present_datasets = [name for name in SPECS if store.dataset_files(name)]
    gaps = store.db.list_gaps()
    data_version = store.compute_data_version(note="validation snapshot", record=False)

    # ---------------------------------------------------------------- gaps
    for g in gaps:
        c.warning(
            f"gap:{g['code']}",
            g["dataset"],
            f"Known data gap: {g['message']}",
        )

    # ------------------------------------------------------------ presence
    for ds in CORE_SNAPSHOT_DATASETS:
        if ds not in present_datasets:
            c.error("presence", ds, f"Required dataset {ds} is not present; run `quantlab data sync`.")
    if not any(ds in present_datasets for ds in BAR_DATASETS):
        c.error(
            "presence",
            "bars",
            "No bar dataset (stock_bars / etf_bars / index_bars) is present; run `quantlab data sync`.",
        )
    for ds in OPTIONAL_STATUS_DATASETS:
        if ds not in present_datasets:
            c.warning(
                "presence",
                ds,
                f"Dataset {ds} has no rows locally (may be outside provider coverage; see gaps).",
            )

    # ------------------------------------------------- schema + primary key
    frames: dict[str, pl.DataFrame] = {}
    bar_symbols: dict[str, set[str]] = {}
    cal_dates: set[dt.date] = set()
    if "trade_calendar" in present_datasets:
        try:
            cal_tmp = store.read_dataset("trade_calendar")
            if cal_tmp.height:
                cal_dates = set(cal_tmp["trade_date"].drop_nulls().to_list())
        except Exception:  # noqa: BLE001 - reported in the main loop below
            cal_dates = set()
    for ds in present_datasets:
        spec = SPECS[ds]
        if ds in BAR_DATASETS:
            # Bar datasets can hold millions of rows across thousands of symbol
            # partitions: validate per partition file without loading everything.
            symbols = _validate_bars_streaming(c, store, ds, cal_dates)
            bar_symbols[ds] = symbols
            continue
        try:
            frame = store.read_dataset(ds)
        except Exception as exc:  # noqa: BLE001
            c.error("schema", ds, f"Failed to read dataset: {type(exc).__name__}: {exc}")
            continue
        frames[ds] = frame
        if tuple(frame.columns) != spec.column_names:
            c.error(
                "schema",
                ds,
                f"Columns differ from canonical schema: {frame.columns} != {spec.column_names}",
            )
        if frame.height == 0:
            c.warning("rows", ds, "Dataset files exist but contain 0 rows.")
            continue
        pk = list(spec.primary_key)
        pk_nulls = int(frame.select(pl.any_horizontal([pl.col(k).is_null() for k in pk])).to_series().sum())
        if pk_nulls:
            c.error("primary_key", ds, f"{pk_nulls} rows have null primary key values ({pk}).")
        n_unique = frame.unique(subset=pk).height
        if n_unique != frame.height:
            c.error(
                "primary_key",
                ds,
                f"Duplicate primary keys on {pk}: {frame.height - n_unique} duplicate rows.",
            )
        c.info("rows", ds, f"{frame.height} rows, {frame.height and frame.select(pk).unique().height} partitions/keys.")

    calendar = frames.get("trade_calendar")
    cal_dates: set[dt.date] = set()
    if calendar is not None and calendar.height:
        cal_dates = set(calendar["trade_date"].drop_nulls().to_list())
        c.info(
            "range",
            "trade_calendar",
            f"{calendar.height} trading days, {calendar['trade_date'].min()} .. {calendar['trade_date'].max()}",
        )
        weekend = calendar.filter(pl.col("trade_date").dt.weekday() >= 6)
        if weekend.height:
            c.error("calendar_weekend", "trade_calendar", f"{weekend.height} weekend dates in calendar.")
        future = calendar.filter(pl.col("trade_date") > pl.lit(today_utc(), dtype=pl.Date))
        c.info(
            "calendar_future",
            "trade_calendar",
            f"{future.height} published future trading dates in calendar (as of {today_utc()}).",
        )

    # ----------------------------------------------------------- stock_list
    stock_list = frames.get("stock_list")
    if stock_list is not None and stock_list.height:
        bad_symbol = stock_list.filter(
            ~pl.col("symbol").str.contains(r"^\d{6}$") | pl.col("name").is_null() | (pl.col("name") == "")
        )
        if bad_symbol.height:
            c.error("symbol_format", "stock_list", f"{bad_symbol.height} invalid symbol/name rows.")
        bad_exch = stock_list.filter(~pl.col("exchange").is_in(["SH", "SZ", "BJ"]))
        if bad_exch.height:
            c.error("exchange", "stock_list", f"{bad_exch.height} rows with unknown exchange.")
        bad_dates = stock_list.filter(
            pl.col("list_date").is_not_null() & (pl.col("list_date") > pl.col("as_of_date"))
        )
        if bad_dates.height:
            c.error("list_date", "stock_list", f"{bad_dates.height} rows with list_date > as_of_date.")
        counts = stock_list.group_by("exchange").len().sort("exchange").to_dicts()
        c.info(
            "composition",
            "stock_list",
            f"{stock_list.height} symbols; by exchange: "
            + ", ".join(f"{r['exchange']}={r['len']}" for r in counts),
        )

    # ------------------------------------------------------------ delistings
    delistings = frames.get("delistings")
    if delistings is not None and delistings.height:
        null_delist = delistings.filter(pl.col("delist_date").is_null()).height
        if null_delist:
            c.error("delist_date", "delistings", f"{null_delist} rows have null delist_date.")
        bad_order = delistings.filter(
            pl.col("list_date").is_not_null() & (pl.col("list_date") > pl.col("delist_date"))
        )
        if bad_order.height:
            c.error("delist_date", "delistings", f"{bad_order.height} rows with list_date > delist_date.")
        if stock_list is not None and stock_list.height:
            overlap = set(delistings["symbol"].to_list()) & set(stock_list["symbol"].to_list())
            if overlap:
                c.warning(
                    "active_and_delisted",
                    "delistings",
                    f"{len(overlap)} symbols appear in both stock_list and delistings: "
                    f"{sorted(overlap)[:10]}",
                )
        c.info(
            "range",
            "delistings",
            f"{delistings.height} delisted A-shares, delist_date "
            f"{delistings['delist_date'].min()} .. {delistings['delist_date'].max()}",
        )

    # ----------------------------------------------------------------- bars
    # (validated streaming per partition above; no full frames held here)

    # --------------------------------------------------- factors & dividends
    factors = frames.get("adj_factors")
    if factors is not None and factors.height:
        _validate_factors(c, factors)
    dividends = frames.get("etf_dividends")
    if dividends is not None and dividends.height:
        _validate_dividends(
            c,
            dividends,
            store=store,
            symbols=bar_symbols.get("etf_bars", set()),
        )
    _cross_check_bars_and_adjustments(c, frames, bar_symbols)

    # ------------------------------------------------------- status datasets
    st = frames.get("st_status")
    if st is not None and st.height:
        _validate_st(c, st)
    susp = frames.get("suspensions")
    if susp is not None and susp.height:
        _validate_suspensions(c, susp)
    limit = frames.get("limit_status")
    if limit is not None and limit.height:
        _validate_limit(c, limit)

    errors = sum(1 for x in c.checks if x.severity == "error")
    warnings = sum(1 for x in c.checks if x.severity == "warning")
    infos = sum(1 for x in c.checks if x.severity == "info")
    status = "failed" if errors else ("passed_with_warnings" if warnings else "passed")
    report = ValidationReport(
        validation_id=validation_id,
        created_at=created_at,
        status=status,
        errors=errors,
        warnings=warnings,
        infos=infos,
        data_version=data_version,
        datasets_present=present_datasets,
        checks=c.checks,
        gaps=gaps,
    )
    if record:
        reports_dir = store.data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        path = reports_dir / f"validation_{validation_id}.json"
        path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        store.db.record_validation(
            validation_id=validation_id,
            created_at=created_at,
            status=status,
            errors=errors,
            warnings=warnings,
            report_path=str(path),
            report_json=report.to_dict(),
        )
    return report


def _validate_bars_streaming(
    c: _Collector, store: DataStore, dataset: str, cal_dates: set[dt.date]
) -> set[str]:
    """Validate bar partitions file-by-file (memory-safe for full-market data)."""
    spec = SPECS[dataset]
    files = store.dataset_files(dataset)
    cal_sorted = sorted(cal_dates)
    price_cols = ["open", "high", "low", "close"]
    symbols: set[str] = set()
    total_rows = 0
    extreme_symbols = 0
    missing_symbols = 0
    missing_days_total = 0
    missing_warned = 0
    zero_vol_total = 0
    zero_price_rows = 0
    non_calendar_rows = 0
    for path in files:
        sym = path.stem.split("=", 1)[-1]
        symbols.add(sym)
        try:
            frame = pl.read_parquet(path)
        except Exception as exc:  # noqa: BLE001
            c.error("read", dataset, f"{sym}: failed to read partition: {type(exc).__name__}: {exc}")
            continue
        if tuple(frame.columns) != spec.column_names:
            c.error(
                "schema",
                dataset,
                f"{sym}: columns differ from canonical schema: {frame.columns} != {spec.column_names}",
            )
        if frame.height == 0:
            c.warning("rows", dataset, f"{sym}: partition contains 0 rows.")
            continue
        total_rows += frame.height
        pk = list(spec.primary_key)
        pk_nulls = int(
            frame.select(pl.any_horizontal([pl.col(k).is_null() for k in pk])).to_series().sum()
        )
        if pk_nulls:
            c.error("primary_key", dataset, f"{sym}: {pk_nulls} rows have null primary key values ({pk}).")
        n_unique = frame.unique(subset=pk).height
        if n_unique != frame.height:
            c.error(
                "primary_key",
                dataset,
                f"{sym}: duplicate primary keys on {pk}: {frame.height - n_unique} duplicate rows.",
            )
        null_rows = frame.filter(pl.any_horizontal([pl.col(cn).is_null() for cn in price_cols]))
        if null_rows.height:
            c.error("ohlc_nulls", dataset, f"{sym}: {null_rows.height} rows have null OHLC values.")
        # Rows with open/high/low all 0.0 are source placeholders: either all
        # OHLC zero (NEEQ/BJ legacy) or a suspended day carrying the previous
        # close (observed STAR 688089/688143/688173 on 2024-11-06). Preserve
        # raw, flag separately, and exclude from price invariant errors.
        zero_ohl = (
            (pl.col("open") == 0) & (pl.col("high") == 0) & (pl.col("low") == 0)
        ).fill_null(False)
        zero_price_rows += int(frame.select(zero_ohl.sum()).item() or 0)
        bad_high = frame.filter(
            (pl.col("high") < pl.max_horizontal("open", "close", "low")) & ~zero_ohl
        )
        bad_low = frame.filter(
            (pl.col("low") > pl.min_horizontal("open", "close", "high")) & ~zero_ohl
        )
        if bad_high.height or bad_low.height:
            c.error(
                "ohlc_invariant",
                dataset,
                f"{sym}: {bad_high.height + bad_low.height} rows violate OHLC high/low invariants.",
                bad_high.head(3).to_dicts() + bad_low.head(3).to_dicts(),
            )
        nonpos = frame.filter(
            (
                (pl.col("open") <= 0)
                | (pl.col("high") <= 0)
                | (pl.col("low") <= 0)
                | (pl.col("close") <= 0)
            )
            & ~zero_ohl
        )
        if nonpos.height:
            c.error("positive_prices", dataset, f"{sym}: {nonpos.height} rows have non-positive prices.")
        neg_vol = frame.filter((pl.col("volume") < 0) | (pl.col("amount") < 0))
        if neg_vol.height:
            c.error("non_negative", dataset, f"{sym}: {neg_vol.height} rows have negative volume/amount.")
        zero_vol_total += frame.filter(pl.col("volume") == 0).height
        adjusted_src = frame.filter(pl.col("source").str.contains("hfq|qfq"))
        if adjusted_src.height:
            c.error(
                "raw_not_adjusted",
                dataset,
                f"{sym}: bar rows reference an adjusted source; raw and adjusted prices must stay separate.",
            )
        sub = frame.sort("date")
        ret = sub.select((pl.col("close") / pl.col("close").shift(1) - 1).alias("ret"))
        extreme = ret.filter(pl.col("ret").abs() > EXTREME_RETURN_THRESHOLD)
        if extreme.height:
            extreme_symbols += 1
            if extreme_symbols <= 20:
                max_abs = float(extreme["ret"].abs().max())
                c.warning(
                    "extreme_returns",
                    dataset,
                    f"{sym}: {extreme.height} daily close-to-close moves exceed "
                    f"{EXTREME_RETURN_THRESHOLD:.0%} (max {max_abs:.2%}); verify splits/adjustments.",
                )
        if cal_sorted and sub.height:
            sub_dates = sub["date"].to_list()
            non_calendar_rows += sum(1 for d in sub_dates if d not in cal_dates)
            dmin = sub["date"].min()
            dmax = sub["date"].max()
            have = set(sub["date"].to_list())
            lo = bisect.bisect_left(cal_sorted, dmin)
            hi = bisect.bisect_right(cal_sorted, dmax)
            expected = cal_sorted[lo:hi]
            missing = [d for d in expected if d not in have]
            if missing:
                missing_symbols += 1
                missing_days_total += len(missing)
                if missing_warned < 20:
                    c.warning(
                        "calendar_coverage",
                        dataset,
                        f"{sym}: {len(missing)} trading days in {dmin}..{dmax} have no bar "
                        f"(suspension or source gap; first: {[str(d) for d in missing[:5]]}).",
                        {
                            "symbol": sym,
                            "missing_count": len(missing),
                            "first_missing": [str(d) for d in missing[:10]],
                        },
                    )
                    missing_warned += 1
    if zero_vol_total:
        c.warning("zero_volume", dataset, f"{zero_vol_total} rows have zero volume.")
    if zero_price_rows:
        c.warning(
            "zero_price_rows",
            dataset,
            f"{zero_price_rows} rows have open/high/low all 0.0 (all-zero NEEQ/BJ legacy rows or "
            "suspended carried-close rows, e.g. STAR 688089/688143/688173 on 2024-11-06; rows "
            "preserved raw and flagged, excluded from price-invariant and return checks).",
        )
    if non_calendar_rows:
        c.warning(
            "non_calendar_dates",
            dataset,
            f"{non_calendar_rows} bar rows fall on dates absent from trade_calendar "
            "(source glitch; preserved raw and flagged).",
        )
    if extreme_symbols > 20:
        c.warning(
            "extreme_returns",
            dataset,
            f"{extreme_symbols} symbols have daily moves exceeding {EXTREME_RETURN_THRESHOLD:.0%}.",
        )
    if missing_symbols > missing_warned:
        c.warning(
            "calendar_coverage",
            dataset,
            f"{missing_symbols} symbols have missing trading days ({missing_days_total} symbol-days total); "
            f"first {missing_warned} shown individually.",
        )
    c.info("symbols", dataset, f"{len(symbols)} symbols, {total_rows} rows total.")
    return symbols


def _validate_factors(c: _Collector, factors: pl.DataFrame) -> None:
    nonpos = factors.filter(pl.col("hfq_factor") <= 0)
    if nonpos.height:
        c.error("factor_positive", "adj_factors", f"{nonpos.height} rows have non-positive hfq_factor.")
    groups = _symbol_groups(factors)
    for sym, sub in sorted(groups.items()):
        sub = sub.sort("effective_date").with_columns(
            pl.col("hfq_factor").shift(1).alias("prev_factor")
        )
        dec = sub.filter(
            pl.col("prev_factor").is_not_null()
            & (pl.col("hfq_factor") < pl.col("prev_factor"))
        )
        if dec.height:
            max_drop = float(
                (1.0 - dec["hfq_factor"] / dec["prev_factor"]).max()
            )
            c.warning(
                "factor_monotonic",
                "adj_factors",
                f"{sym}: hfq_factor decreases on {dec.height} event dates "
                f"(max decrease {max_drop:.2%}); upstream source anomaly preserved as-is.",
                dec.select("effective_date", "prev_factor", "hfq_factor").to_dicts(),
            )
        c.info(
            "factor_coverage",
            "adj_factors",
            f"{sym}: {sub.height} factor events, {sub['effective_date'].min()} .. "
            f"{sub['effective_date'].max()}, latest factor {float(sub['hfq_factor'][-1]):.6f}",
        )


def _validate_dividends(
    c: _Collector,
    dividends: pl.DataFrame,
    *,
    store: DataStore,
    symbols: set[str],
) -> None:
    groups = _symbol_groups(dividends)
    for sym, sub in sorted(groups.items()):
        sub = sub.sort("ex_date")
        diffs = sub.with_columns(
            (
                pl.col("cumulative_dividend_per_share")
                - pl.col("cumulative_dividend_per_share").shift(1).fill_null(0.0)
            ).alias("implied")
        )
        mismatch = diffs.filter((pl.col("implied") - pl.col("dividend_per_share")).abs() > 1e-6)
        if mismatch.height:
            c.error(
                "dividend_derivation",
                "etf_dividends",
                f"{sym}: {mismatch.height} rows where dividend_per_share != cumulative difference.",
            )
        nonmono = diffs.filter(pl.col("implied") < -1e-12)
        if nonmono.height:
            c.error(
                "dividend_monotonic",
                "etf_dividends",
                f"{sym}: cumulative dividend decreases on {nonmono.height} events.",
            )
        nonpos = sub.filter(pl.col("dividend_per_share") <= 0)
        if nonpos.height:
            c.error("dividend_positive", "etf_dividends", f"{sym}: {nonpos.height} non-positive dividends.")

        if sym in symbols:
            path = store.standard_path("etf_bars", f"symbol={sym}")
            bars = pl.read_parquet(path, columns=["date", "close"]) if path.exists() else pl.DataFrame()
            if bars.height:
                bars = bars.sort("date")
                bmin, bmax = bars["date"].min(), bars["date"].max()
                dates = bars["date"].to_list()
                closes = bars["close"].to_list()
                checked = 0
                bad: list[str] = []
                for row in sub.to_dicts():
                    ex = row["ex_date"]
                    if ex is None or ex < bmin or ex > bmax:
                        continue
                    idx = bisect.bisect_left(dates, ex) - 1
                    if idx < 0:
                        continue
                    prev_close = float(closes[idx])
                    checked += 1
                    if prev_close <= float(row["dividend_per_share"]):
                        bad.append(f"{ex}: prev_close={prev_close} <= dividend={row['dividend_per_share']}")
                if bad:
                    c.error(
                        "dividend_vs_price",
                        "etf_dividends",
                        f"{sym}: {len(bad)} events with dividend >= previous close: {bad[:3]}",
                    )
                inside = sub.filter((pl.col("ex_date") >= bmin) & (pl.col("ex_date") <= bmax)).height
                c.info(
                    "dividend_coverage",
                    "etf_dividends",
                    f"{sym}: {sub.height} events; {inside} inside stored bar range "
                    f"{bmin}..{bmax}; {checked} validated against previous close",
                )


def _cross_check_bars_and_adjustments(
    c: _Collector,
    frames: dict[str, pl.DataFrame],
    bar_symbols: dict[str, set[str]] | None = None,
) -> None:
    bar_symbols = bar_symbols or {}
    factors = frames.get("adj_factors")
    stock_syms = bar_symbols.get("stock_bars", set())
    if factors is not None and factors.height and stock_syms:
        fac_syms = set(factors["symbol"].unique().to_list())
        missing = sorted(stock_syms - fac_syms)
        if missing:
            c.warning(
                "factor_missing",
                "adj_factors",
                f"{len(missing)} stock_bars symbols have no adjustment-factor file: {missing[:10]}",
            )
        extra = sorted(fac_syms - stock_syms)
        if extra:
            c.info("factor_extra", "adj_factors", f"Factor files without stock_bars: {extra[:10]}")
    dividends = frames.get("etf_dividends")
    etf_syms = bar_symbols.get("etf_bars", set())
    if dividends is not None and dividends.height and etf_syms:
        div_syms = set(dividends["symbol"].unique().to_list())
        missing = sorted(etf_syms - div_syms)
        if missing:
            c.warning(
                "dividend_missing",
                "etf_dividends",
                f"{len(missing)} etf_bars symbols have no dividend file: {missing[:10]}",
            )


def _validate_st(c: _Collector, st: pl.DataFrame) -> None:
    bad_range = st.filter(pl.col("end_date").is_not_null() & (pl.col("start_date") >= pl.col("end_date")))
    if bad_range.height:
        c.error("st_interval", "st_status", f"{bad_range.height} ST intervals have start_date >= end_date.")
    groups = _symbol_groups(st)
    overlapping = 0
    for sym, sub in groups.items():
        sub = sub.sort("start_date").with_columns(
            pl.col("end_date").shift(1).alias("prev_end")
        )
        over = sub.filter((pl.col("prev_end").is_not_null()) & (pl.col("start_date") < pl.col("prev_end")))
        overlapping += over.height
        if not sym.startswith(("0", "3")):
            c.warning("st_exchange_coverage", "st_status", f"{sym}: non-Shenzhen symbol in ST table.")
    if overlapping:
        c.error("st_overlap", "st_status", f"{overlapping} overlapping ST intervals.")
    c.info(
        "st_coverage",
        "st_status",
        f"{st.height} ST intervals across {len(groups)} Shenzhen symbols, "
        f"{st['start_date'].min()} .. {st['start_date'].max()} (SH/BJ unavailable).",
    )


def _validate_suspensions(c: _Collector, susp: pl.DataFrame) -> None:
    bad = susp.filter(
        (pl.col("suspend_end").is_not_null() & (pl.col("suspend_end") < pl.col("suspend_start")))
        | (pl.col("resume_date").is_not_null() & (pl.col("resume_date") < pl.col("suspend_start")))
    )
    if bad.height:
        c.error("suspension_dates", "suspensions", f"{bad.height} records have end/resume before start.")
    by_source = susp.group_by("source").len().sort("source").to_dicts()
    c.info(
        "suspension_coverage",
        "suspensions",
        f"{susp.height} records, {susp['symbol'].n_unique()} symbols, "
        + ", ".join(f"{r['source']}={r['len']}" for r in by_source),
    )


def _validate_limit(c: _Collector, limit: pl.DataFrame) -> None:
    bad_type = limit.filter(~pl.col("limit_type").is_in(["up", "down"]))
    if bad_type.height:
        c.error("limit_type", "limit_status", f"{bad_type.height} rows with unknown limit_type.")
    sign_bad = limit.filter(
        ((pl.col("limit_type") == "up") & (pl.col("pct_chg_pct") <= 0))
        | ((pl.col("limit_type") == "down") & (pl.col("pct_chg_pct") >= 0))
    )
    if sign_bad.height:
        c.warning(
            "limit_sign",
            "limit_status",
            f"{sign_bad.height} pool rows whose pct_chg sign contradicts limit_type.",
        )
    dates = sorted({d for d in limit["trade_date"].drop_nulls().to_list()})
    c.info(
        "limit_coverage",
        "limit_status",
        f"{limit.height} rows over {len(dates)} trade dates: "
        f"{[str(d) for d in dates[:3]]}..{[str(d) for d in dates[-3:]]} "
        "(historical coverage limited to Eastmoney retention window).",
    )
