"""Dataset readiness: per-trading-day, per-dataset freshness/completeness assessment.

A single ``MAX(stock_bars.date)`` is NOT sufficient readiness: an index bar can
be missing, a handful of symbols can be missing, or the calendar can be stale.
This module computes an explicit readiness record per dataset for an expected
trading date and never mutates warehouse data.

Status vocabulary (``ReadinessStatus``):

* ``READY`` — expected date complete with no invalid/duplicate rows.
* ``PARTIAL`` — some expected symbols/indexes received, but not all.
* ``STALE`` — expected date has passed its publication cutoff and the
  warehouse still lacks the expected date.
* ``WAITING_FOR_PROVIDER`` — expected date not yet past the publication cutoff
  and data has not been published (normal intraday / early-evening state).
* ``DEGRADED`` — expected date present but contains invalid or duplicate rows.
* ``BLOCKED`` — cannot assess (e.g. target is not a trading day in calendar, or
  the calendar itself is empty).

Publication cutoff defaults to 21:00 Asia/Shanghai on the expected trading day
(a conservative operational deadline; exchange close 15:00 CST is NOT a data
publication time).  Provider publish time/latency is recorded when observable.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from quantlab.operations.logs import current_trace, get_logger
from quantlab.paper.util import CST, atomic_write_text, iso_ts

REQUIRED_INDEX_SYMBOLS = ("000300", "000905", "000852", "932000")
REQUIRED_DATASETS = ("stock_bars", "index_bars", "corporate_actions", "trade_calendar")
READINESS_STATUSES = ("READY", "PARTIAL", "STALE", "WAITING_FOR_PROVIDER", "DEGRADED", "BLOCKED")
PUBLICATION_CUTOFF_CST = dt.time(21, 0)

logger = get_logger(__name__)


@dataclass
class DatasetReadiness:
    expected_trading_date: str
    dataset_name: str
    latest_date: str | None
    expected_symbols: int
    received_symbols: int
    missing_symbols: list[str] = field(default_factory=list)
    suspended_symbols: list[str] = field(default_factory=list)
    newly_listed_symbols: list[str] = field(default_factory=list)
    delisted_symbols: list[str] = field(default_factory=list)
    invalid_rows: int = 0
    duplicate_rows: int = 0
    coverage_ratio: float = 0.0
    provider: str = "warehouse"
    ingested_at: str | None = None
    data_version: str | None = None
    readiness_status: str = "BLOCKED"
    reason: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_dt(value: Any) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        d = value
    else:
        try:
            d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.UTC)
    return d.astimezone(CST)


def _now_cst(now: dt.datetime | None) -> dt.datetime:
    return _parse_dt(now) if now is not None else dt.datetime.now(dt.UTC).astimezone(CST)


def _is_past_cutoff(day: dt.date, now: dt.datetime) -> bool:
    cutoff = dt.datetime.combine(day, PUBLICATION_CUTOFF_CST, tzinfo=CST)
    return now >= cutoff


def _calendar_dates(store: Any) -> list[dt.date]:
    df = store.read_dataset("trade_calendar")
    if df.height == 0:
        return []
    return sorted(d for d in df["trade_date"].to_list() if isinstance(d, dt.date))


def validate_calendar(store: Any, *, reference_year: int = 2026) -> dict[str, Any]:
    """Validate trade calendar structure, year rollover and publication horizon.

    Public sources: Shanghai/Shenzhen Stock Exchange annual market-closure
    arrangements (上交所/深交所年度休市安排) following the State Council holiday
    schedule.  This function validates the stored warehouse calendar — it does
    not fetch or invent exchange dates.
    """
    dates = _calendar_dates(store)
    issues: list[str] = []
    if not dates:
        return {
            "schema": "quantlab.calendar_validation.v1", "ok": False,
            "issues": ["trade_calendar is empty"], "n_dates": 0,
            "public_sources": ["SSE/SZSE annual market closure notices (上交所/深交所休市安排)"],
        }
    uniq = sorted(set(dates))
    duplicates = len(dates) - len(uniq)
    if duplicates:
        issues.append(f"{duplicates} duplicate calendar dates")
    weekends = [d.isoformat() for d in uniq if d.weekday() >= 5]
    if weekends:
        issues.append(f"{len(weekends)} weekend dates present in calendar")
    gaps = []
    for a, b in zip(uniq, uniq[1:], strict=False):
        gap = (b - a).days
        if gap > 12:
            gaps.append({"after": a.isoformat(), "before": b.isoformat(), "calendar_days": gap})
    in_ref = [d for d in uniq if d.year == reference_year]
    next_year = [d for d in uniq if d.year == reference_year + 1]
    last_ref = in_ref[-1].isoformat() if in_ref else None
    first_next = next_year[0].isoformat() if next_year else None
    # typical holiday closures (>= 1 trading day gap) within reference year
    holiday_gaps = []
    for a, b in zip(uniq, uniq[1:], strict=False):
        if a.year >= reference_year and b.year <= reference_year + 1 and (b - a).days > 3:
            holiday_gaps.append({"after": a.isoformat(), "before": b.isoformat(), "calendar_days": (b - a).days})
    cross_year = bool(in_ref and next_year and last_ref and first_next and first_next > last_ref)
    if last_ref is None:
        issues.append(f"no trading dates in {reference_year}")
    if first_next is None:
        issues.append(f"no trading dates in {reference_year + 1} (calendar horizon too short for cross-year runs)")
    if last_ref and first_next:
        gap = (dt.date.fromisoformat(first_next) - dt.date.fromisoformat(last_ref)).days
        if gap <= 0:
            issues.append("year rollover order is invalid")
    ok = not any(x for x in issues)
    return {
        "schema": "quantlab.calendar_validation.v1",
        "ok": ok,
        "issues": issues,
        "n_dates": len(uniq),
        "min_date": uniq[0].isoformat(),
        "max_date": uniq[-1].isoformat(),
        "duplicate_dates": duplicates,
        "weekend_dates": weekends[:20],
        "large_gaps": gaps[:20],
        "holiday_gaps": holiday_gaps[:30],
        "reference_year": reference_year,
        "last_trading_day_2026": last_ref,
        "first_trading_day_2027": first_next,
        "cross_year_continuous": cross_year,
        "public_sources": [
            "Shanghai Stock Exchange annual market-closure arrangement (上交所年度休市安排)",
            "Shenzhen Stock Exchange annual market-closure arrangement (深交所年度休市安排)",
            "State Council holiday schedule (国务院办公厅节假日安排)",
        ],
        "note": "validates the warehouse trade_calendar; performs no network fetch and invents no dates",
    }


def _stock_universe(store: Any, day: dt.date) -> tuple[set[str], set[str], set[str]]:
    """Return (expected, newly_listed, delisted) symbol sets for ``day``."""
    expected: set[str] = set()
    newly: set[str] = set()
    delisted: set[str] = set()
    sl = store.read_dataset("stock_list")
    if sl.height:
        for r in sl.iter_rows(named=True):
            sym = str(r.get("symbol") or "")
            if not sym:
                continue
            ld = r.get("list_date")
            if isinstance(ld, dt.date) and ld > day:
                continue
            expected.add(sym)
            if isinstance(ld, dt.date) and (day - ld).days <= 60:
                newly.add(sym)
    dl = store.read_dataset("delistings")
    if dl.height:
        for r in dl.iter_rows(named=True):
            sym = str(r.get("symbol") or "")
            dd = r.get("delist_date")
            ld = r.get("list_date")
            if isinstance(ld, dt.date) and ld <= day:
                expected.add(sym)
            if isinstance(dd, dt.date) and dd <= day:
                delisted.add(sym)
                expected.discard(sym)
    return expected, newly, delisted


def _suspended_on(store: Any, day: dt.date, symbols: set[str]) -> set[str]:
    """Suspension evidence from ``suspensions`` and ``trading_status_history`` (actual recorded evidence only)."""
    out: set[str] = set()
    try:
        df = store.read_dataset("suspensions")
        if df.height and {"symbol", "suspend_start"} <= set(df.columns):
            for r in df.iter_rows(named=True):
                sym = str(r.get("symbol") or "")
                if not sym or (symbols and sym not in symbols):
                    continue
                start = r.get("suspend_start")
                end = r.get("suspend_end") or r.get("resume_date")
                if isinstance(start, dt.date) and start <= day and (not isinstance(end, dt.date) or end >= day):
                    out.add(sym)
    except Exception:  # noqa: BLE001
        pass
    try:
        tsh = store.read_dataset("trading_status_history")
        if tsh.height and {"symbol", "event_type", "start_date"} <= set(tsh.columns):
            for r in tsh.iter_rows(named=True):
                if str(r.get("event_type") or "").lower() != "suspension":
                    continue
                sym = str(r.get("symbol") or "")
                if not sym or (symbols and sym not in symbols):
                    continue
                start = r.get("start_date")
                end = r.get("end_date")
                if isinstance(start, dt.date) and start <= day and (not isinstance(end, dt.date) or end >= day):
                    out.add(sym)
    except Exception:  # noqa: BLE001
        pass
    return out


def _latest_mtime(store: Any, dataset: str) -> str | None:
    try:
        files = store.dataset_files(dataset)
        if not files:
            return None
        return iso_ts(dt.datetime.fromtimestamp(max(f.stat().st_mtime for f in files), tz=dt.UTC))
    except Exception:  # noqa: BLE001
        return None


def assess_stock_bars(
    store: Any,
    day: dt.date,
    *, now: dt.datetime | None = None, data_version: str | None = None, calendar: list[dt.date] | None = None,
    max_isolated_non_trading_ratio: float = 0.005,
) -> DatasetReadiness:
    cal = calendar if calendar is not None else _calendar_dates(store)
    base = dict(expected_trading_date=day.isoformat(), dataset_name="stock_bars", provider="warehouse", data_version=data_version, ingested_at=_latest_mtime(store, "stock_bars"))
    if cal and day not in set(cal):
        return DatasetReadiness(latest_date=None, expected_symbols=0, received_symbols=0, readiness_status="BLOCKED", reason=f"{day.isoformat()} is not a trading day in trade_calendar", **base)
    df = store.read_dataset("stock_bars", start=day, end=day)
    all_df = store.read_dataset("stock_bars")
    latest = all_df["date"].max() if all_df.height and "date" in all_df.columns else None
    latest_s = latest.isoformat() if isinstance(latest, dt.date) else (str(latest)[:10] if latest is not None else None)
    expected, newly, delisted = _stock_universe(store, day)
    received: set[str] = set()
    invalid = 0
    duplicates = 0
    if df.height:
        received = {str(s) for s in df["symbol"].to_list() if s}
        duplicated = df.height - df.unique(subset=["symbol", "date"]).height
        duplicates = int(duplicated)
        for r in df.iter_rows(named=True):
            o, h, low, c, v = r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume")
            try:
                if not (float(o) > 0 and float(c) > 0) or float(low) <= 0 or float(h) < float(low) or float(v) < 0:
                    invalid += 1
            except (TypeError, ValueError):
                invalid += 1
    if not expected and received:
        expected = set(received)
    suspended = _suspended_on(store, day, expected)
    tradeable_expected = expected - suspended
    absent = tradeable_expected - received
    # Evidence-based classification for absent symbols (never fabricate suspension status):
    # * absent but had a bar in the prior 14 calendar days -> recently-traded absence with unknown
    #   trading status (candidate suspended/halted/not-trading, status not fabricated);
    # * absent with no recent bar -> unexplained missing (new listing / stale history / outage).
    recent = store.read_dataset("stock_bars", start=day - dt.timedelta(days=14), end=day - dt.timedelta(days=1))
    recent_symbols = {str(x) for x in recent["symbol"].to_list() if x} if recent.height and "symbol" in recent.columns else set()
    absent_sorted = sorted(absent)
    if received:
        non_trading_candidates_all = [x for x in absent_sorted if x in recent_symbols]
        unexplained_missing_all = [x for x in absent_sorted if x not in recent_symbols]
    else:
        # no rows for the day: keep extra payloads compact (counts only) instead of repeating the
        # whole expected universe in multiple lists on WAITING/STALE days.
        non_trading_candidates_all = []
        unexplained_missing_all = []
    ratio = len(non_trading_candidates_all) / max(len(tradeable_expected), 1)
    isolated_ok = bool(non_trading_candidates_all) and ratio <= float(max_isolated_non_trading_ratio)
    blocking_missing_all = list(unexplained_missing_all) + ([] if isolated_ok else list(non_trading_candidates_all))
    missing = absent_sorted
    cov = len(received & tradeable_expected) / max(len(tradeable_expected), 1) if tradeable_expected else (1.0 if received else 0.0)
    now_c = _now_cst(now)
    if not received:
        status = "STALE" if _is_past_cutoff(day, now_c) else "WAITING_FOR_PROVIDER"
        reason = f"no stock_bars rows for {day.isoformat()}; latest warehouse bar {latest_s}; " + ("publication cutoff passed" if status == "STALE" else "publication window still open")
    elif invalid > 0 or duplicates > 0:
        status = "DEGRADED"
        reason = f"invalid_rows={invalid}, duplicate_rows={duplicates}"
    elif blocking_missing_all:
        status = "PARTIAL"
        reason = f"{len(blocking_missing_all)} expected symbols missing on {day.isoformat()} (unexplained={len(unexplained_missing_all)}, non_trading_candidates={len(non_trading_candidates_all)} of {len(tradeable_expected)}, ratio={ratio:.5f} > {max_isolated_non_trading_ratio})"
    elif missing:
        status = "READY"
        reason = f"all trading symbols present; {len(non_trading_candidates_all)} recently-traded symbols absent on {day.isoformat()} (isolated non-trading/status-unknown candidates, reported in missing_symbols; status not fabricated)"
    else:
        status = "READY"
        reason = "all expected non-suspended symbols present"
    return DatasetReadiness(
        **base, latest_date=latest_s, expected_symbols=len(expected), received_symbols=len(received),
        missing_symbols=missing, suspended_symbols=sorted(suspended), newly_listed_symbols=sorted(newly),
        delisted_symbols=sorted(delisted), invalid_rows=invalid, duplicate_rows=duplicates,
        coverage_ratio=round(cov, 6), readiness_status=status, reason=reason,
        extra={
            "tradeable_expected": len(tradeable_expected), "n_rows_for_date": int(df.height),
            "missing_count_total": len(absent_sorted),
            "non_trading_candidate_count": len(non_trading_candidates_all),
            "unexplained_missing_count": len(unexplained_missing_all),
            "blocking_missing_count": len(blocking_missing_all),
            "non_trading_candidate_symbols": non_trading_candidates_all[:200],
            "unexplained_missing_symbols": unexplained_missing_all[:200],
            "blocking_missing_symbols": blocking_missing_all[:200],
            "lists_capped_at": 200,
            "isolated_non_trading_ratio": round(ratio, 6),
            "max_isolated_non_trading_ratio": float(max_isolated_non_trading_ratio),
            "suspension_evidence_symbols": sorted(suspended)[:200],
        },
    )


def assess_index_bars(
    store: Any,
    day: dt.date,
    *, now: dt.datetime | None = None, data_version: str | None = None,
    calendar: list[dt.date] | None = None, required_symbols: tuple[str, ...] = REQUIRED_INDEX_SYMBOLS,
) -> DatasetReadiness:
    cal = calendar if calendar is not None else _calendar_dates(store)
    base = dict(expected_trading_date=day.isoformat(), dataset_name="index_bars", provider="warehouse", data_version=data_version, ingested_at=_latest_mtime(store, "index_bars"))
    if cal and day not in set(cal):
        return DatasetReadiness(latest_date=None, expected_symbols=len(required_symbols), received_symbols=0, readiness_status="BLOCKED", reason=f"{day.isoformat()} is not a trading day in trade_calendar", **base)
    df = store.read_dataset("index_bars", start=day, end=day)
    all_df = store.read_dataset("index_bars")
    latest = all_df["date"].max() if all_df.height and "date" in all_df.columns else None
    latest_s = latest.isoformat() if isinstance(latest, dt.date) else (str(latest)[:10] if latest is not None else None)
    received = {str(s) for s in df["symbol"].to_list() if s} if df.height else set()
    exp = list(required_symbols)
    missing = [s for s in exp if s not in received]
    invalid = 0
    if df.height:
        for r in df.iter_rows(named=True):
            try:
                if not (float(r.get("open")) > 0 and float(r.get("close")) > 0 and float(r.get("low")) <= float(r.get("high"))):
                    invalid += 1
            except (TypeError, ValueError):
                invalid += 1
    duplicates = int(df.height - df.unique(subset=["symbol", "date"]).height) if df.height else 0
    now_c = _now_cst(now)
    if not received:
        status = "STALE" if _is_past_cutoff(day, now_c) else "WAITING_FOR_PROVIDER"
        reason = f"no index_bars rows for {day.isoformat()}; latest {latest_s}"
    elif missing:
        status = "PARTIAL"
        reason = f"required indices missing: {missing}"
    elif invalid or duplicates:
        status = "DEGRADED"
        reason = f"invalid_rows={invalid}, duplicate_rows={duplicates}"
    else:
        status = "READY"
        reason = "all required indices present"
    return DatasetReadiness(
        **base, latest_date=latest_s, expected_symbols=len(exp), received_symbols=len(received & set(exp)),
        missing_symbols=[s for s in missing], invalid_rows=invalid, duplicate_rows=duplicates,
        coverage_ratio=round(len(received & set(exp)) / max(len(exp), 1), 6),
        readiness_status=status, reason=reason, extra={"required_symbols": exp, "received_symbols_list": sorted(received)},
    )


def assess_corporate_actions(
    store: Any, day: dt.date, *, now: dt.datetime | None = None, data_version: str | None = None,
    calendar: list[dt.date] | None = None,
) -> DatasetReadiness:
    cal = calendar if calendar is not None else _calendar_dates(store)
    base = dict(expected_trading_date=day.isoformat(), dataset_name="corporate_actions", provider="warehouse", data_version=data_version, ingested_at=_latest_mtime(store, "stock_dividends"))
    if cal and day not in set(cal):
        return DatasetReadiness(latest_date=None, expected_symbols=0, received_symbols=0, readiness_status="BLOCKED", reason=f"{day.isoformat()} is not a trading day in trade_calendar", **base)
    div = store.read_dataset("stock_dividends")
    adj = store.read_dataset("adj_factors")
    div_latest = div["ex_date"].max() if div.height and "ex_date" in div.columns else None
    adj_latest = adj["effective_date"].max() if adj.height and "effective_date" in adj.columns else None
    latest_candidates = [d for d in (div_latest, adj_latest) if isinstance(d, dt.date)]
    latest_s = max(latest_candidates).isoformat() if latest_candidates else None
    ex_symbols = {str(r["symbol"]) for r in div.iter_rows(named=True) if isinstance(r.get("ex_date"), dt.date) and r["ex_date"] == day} if div.height else set()
    have_adj = {str(r["symbol"]) for r in adj.iter_rows(named=True) if isinstance(r.get("effective_date"), dt.date) and r["effective_date"] == day} if adj.height else set()
    missing = sorted(s for s in ex_symbols if s not in have_adj)
    now_c = _now_cst(now)
    if not div.height and not adj.height:
        status = "STALE" if _is_past_cutoff(day, now_c) else "WAITING_FOR_PROVIDER"
        reason = "corporate action datasets absent"
    elif ex_symbols and missing:
        status = "PARTIAL"
        reason = f"ex-date {day.isoformat()} dividend symbols missing adj_factor: {missing[:10]}"
    elif latest_candidates and max(latest_candidates) < day:
        # no ex-date on this day; acceptable if datasets cover through the day's snapshot window
        if div.height and adj.height:
            status = "READY"
            reason = "no ex-date events on this trading day; corporate action datasets present"
        else:
            status = "DEGRADED"
            reason = "one of stock_dividends/adj_factors missing"
    else:
        status = "READY"
        reason = "corporate action data present"
    expected = len(ex_symbols)
    return DatasetReadiness(
        **base, latest_date=latest_s, expected_symbols=expected, received_symbols=expected - len(missing),
        missing_symbols=missing, coverage_ratio=1.0 if expected == 0 else round((expected - len(missing)) / expected, 6),
        readiness_status=status, reason=reason, extra={"ex_date_symbols": sorted(ex_symbols)},
    )


def assess_trade_calendar(
    store: Any, day: dt.date, *, now: dt.datetime | None = None, data_version: str | None = None,
    calendar: list[dt.date] | None = None,
) -> DatasetReadiness:
    cal = calendar if calendar is not None else _calendar_dates(store)
    base = dict(expected_trading_date=day.isoformat(), dataset_name="trade_calendar", provider="warehouse", data_version=data_version, ingested_at=_latest_mtime(store, "trade_calendar"))
    if not cal:
        return DatasetReadiness(latest_date=None, expected_symbols=1, received_symbols=0, coverage_ratio=0.0, readiness_status="BLOCKED", reason="trade_calendar is empty", **base)
    latest_s = cal[-1].isoformat()
    if day not in set(cal):
        prev = [d for d in cal if d < day]
        # If calendar covers dates on both sides of the day, the day is a genuine non-trading day.
        if prev and cal[-1] > day:
            return DatasetReadiness(**base, latest_date=latest_s, expected_symbols=1, received_symbols=0, coverage_ratio=0.0, readiness_status="BLOCKED", reason=f"{day.isoformat()} is a weekend/holiday not in trade_calendar")
        return DatasetReadiness(**base, latest_date=latest_s, expected_symbols=1, received_symbols=0, coverage_ratio=0.0, readiness_status="STALE", reason=f"{day.isoformat()} not present and calendar ends at {latest_s}")
    horizon_days = (cal[-1] - day).days
    status = "READY" if horizon_days >= 14 else "PARTIAL"
    reason = f"calendar contains {day.isoformat()}; horizon {horizon_days} calendar days past target"
    return DatasetReadiness(**base, latest_date=latest_s, expected_symbols=1, received_symbols=1, coverage_ratio=1.0, readiness_status=status, reason=reason, extra={"horizon_days": horizon_days})


ASSESSORS = {
    "stock_bars": assess_stock_bars,
    "index_bars": assess_index_bars,
    "corporate_actions": assess_corporate_actions,
    "trade_calendar": assess_trade_calendar,
}


def assess_readiness(
    store: Any,
    trading_date: dt.date | str,
    *,
    now: dt.datetime | None = None,
    datasets: tuple[str, ...] = REQUIRED_DATASETS,
    required_index_symbols: tuple[str, ...] = REQUIRED_INDEX_SYMBOLS,
    data_version: str | None = None,
    max_isolated_non_trading_ratio: float = 0.005,
) -> dict[str, Any]:
    day = trading_date if isinstance(trading_date, dt.date) else dt.date.fromisoformat(str(trading_date)[:10])
    cal = _calendar_dates(store)
    dv = data_version or store.compute_data_version(record=False)
    out: dict[str, DatasetReadiness] = {}
    for name in datasets:
        if name not in ASSESSORS:
            raise ValueError(f"unknown readiness dataset {name!r}")
        fn = ASSESSORS[name]
        if name == "index_bars":
            out[name] = fn(store, day, now=now, data_version=dv, calendar=cal, required_symbols=required_index_symbols)
        elif name == "stock_bars":
            out[name] = fn(store, day, now=now, data_version=dv, calendar=cal, max_isolated_non_trading_ratio=max_isolated_non_trading_ratio)
        else:
            out[name] = fn(store, day, now=now, data_version=dv, calendar=cal)
    statuses = [r.readiness_status for r in out.values()]
    if any(s == "BLOCKED" for s in statuses):
        overall = "BLOCKED"
    elif all(s == "READY" for s in statuses):
        overall = "READY"
    elif any(s in ("WAITING_FOR_PROVIDER", "STALE") for s in statuses):
        overall = "WAITING_FOR_PROVIDER" if "WAITING_FOR_PROVIDER" in statuses else "STALE"
    elif any(s == "DEGRADED" for s in statuses):
        overall = "DEGRADED"
    else:
        overall = "PARTIAL"
    return {
        "schema": "quantlab.dataset_readiness.v1",
        "expected_trading_date": day.isoformat(),
        "assessed_at": iso_ts(now),
        "data_version": dv,
        "overall_status": overall,
        "datasets": {k: v.to_dict() for k, v in out.items()},
        "calendar_validation": validate_calendar(store),
        "publication_cutoff_cst": f"{day.isoformat()}T{PUBLICATION_CUTOFF_CST.strftime('%H:%M:%S')}+08:00",
        "note": "readiness is computed per dataset for the expected trading date, never from a single MAX(stock_bars.date)",
    }


def write_readiness_report(store: Any, report: dict[str, Any], *, out_dir: Path | str | None = None) -> Path:
    root = Path(out_dir) if out_dir is not None else Path(store.settings.artifacts_dir) / "paper" / "readiness"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"readiness_{report['expected_trading_date']}.json"
    atomic_write_text(path, json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    return path


# --------------------------------------------------------------------------- incremental update with retries
class RetryableUpdateError(RuntimeError):
    """Updater failure that is safe to retry (network/provider transient)."""


class NonRetryableUpdateError(RuntimeError):
    """Updater failure that must not be retried (bad config/validation)."""


def classify_update_error(exc: Exception) -> tuple[bool, str]:
    """Return (retryable, error_code)."""
    if isinstance(exc, (NonRetryableUpdateError, ValueError, KeyError)):
        return False, type(exc).__name__
    if isinstance(exc, (TimeoutError, ConnectionError, OSError, RetryableUpdateError)):
        return True, type(exc).__name__
    # provider errors from quantlab.errors are generally retryable network/upstream failures
    if type(exc).__name__ in ("QuantlabError", "ProviderError", "UpstreamError", "OperationalError"):
        return True, type(exc).__name__
    return True, type(exc).__name__


def _update_result_failure(res: Any) -> dict[str, Any] | None:
    """Classify a returned updater result. Returned partial/failed status is a failure, not ok."""
    if not isinstance(res, dict):
        return None
    status = str(res.get("status") or "").lower()
    counts = res.get("counts") or {}
    failed = 0
    if isinstance(counts, dict):
        failed += int(counts.get("failed") or 0) + int(counts.get("partial") or 0)
    failed = max(failed, int(res.get("failed_tasks") or 0))
    if status in ("failed", "partial") and failed == 0:
        failed = 1
    if status not in ("failed", "partial") and failed == 0:
        return None
    retryable = res.get("retryable")
    if retryable is None:
        retryable = True
    return {
        "retryable": bool(retryable),
        "error_code": f"UPDATE_RESULT_{status.upper() or 'FAILED'}",
        "error": f"updater returned status={status or 'unknown'} failed_tasks={failed} counts={counts}",
    }


def run_incremental_update(
    store: Any,
    target_date: dt.date | str,
    updater: Any,
    *,
    datasets: tuple[str, ...] = ("stock_bars", "index_bars"),
    max_attempts: int = 3,
    base_delay_s: float = 1.0,
    max_delay_s: float = 30.0,
    min_interval_s: float = 0.0,
    sleep_fn: Any = None,
    audit_dir: Path | str | None = None,
    symbols: list[str] | None = None,
) -> dict[str, Any]:
    """Incremental update with bounded retries, exponential backoff, rate limiting and durable audit.

    ``updater(day, dataset)`` performs one incremental fetch for the given
    dataset (never a full-history re-fetch).  Partial success is persisted by
    the updater itself (idempotent warehouse writes); this wrapper records per
    attempt/dataset outcomes and never rolls back successfully written data.
    """
    import time

    sleep = sleep_fn or time.sleep
    day = target_date if isinstance(target_date, dt.date) else dt.date.fromisoformat(str(target_date)[:10])
    t0 = time.monotonic()
    before_version = store.compute_data_version(record=False)
    per_dataset: dict[str, Any] = {}
    attempts_total = 0
    last_call = None
    for ds in datasets:
        attempts = []
        ok = False
        for attempt in range(1, max(1, int(max_attempts)) + 1):
            if min_interval_s > 0 and last_call is not None:
                wait = min_interval_s - (time.monotonic() - last_call)
                if wait > 0:
                    sleep(wait)
            last_call = time.monotonic()
            attempts_total += 1
            started = time.monotonic()
            try:
                res = updater(day, ds)
                elapsed = round(time.monotonic() - started, 4)
                failure = _update_result_failure(res)
                if failure is None:
                    attempts.append({"attempt": attempt, "status": "ok", "elapsed_s": elapsed, "result": res if isinstance(res, dict) else {"raw": str(res)[:200]}})
                    ok = True
                    logger.info("dataset_updated", dataset=ds, date=day.isoformat(), attempt=attempt, elapsed_s=elapsed, stage="data_update", trace_id=current_trace())
                    break
                retryable = bool(failure["retryable"] and attempt < max_attempts)
                attempts.append({"attempt": attempt, "status": "failed", "error": failure["error"], "error_code": failure["error_code"], "retryable": failure["retryable"], "partial_result": res if isinstance(res, dict) else None, "elapsed_s": elapsed})
                logger.warning("update_failed", dataset=ds, attempt=attempt, retryable=failure["retryable"], error=failure["error"], stage="data_update", trace_id=current_trace())
                if not retryable:
                    break
                delay = min(max_delay_s, base_delay_s * (2 ** (attempt - 1)))
                sleep(delay)
                continue
            except Exception as exc:  # noqa: BLE001
                retryable, code = classify_update_error(exc)
                elapsed = round(time.monotonic() - started, 4)
                attempts.append({"attempt": attempt, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "error_code": code, "retryable": retryable, "elapsed_s": elapsed})
                logger.warning("update_failed", dataset=ds, attempt=attempt, retryable=retryable, error=str(exc), stage="data_update", trace_id=current_trace())
                if not retryable or attempt >= max_attempts:
                    break
                delay = min(max_delay_s, base_delay_s * (2 ** (attempt - 1)))
                sleep(delay)
        per_dataset[ds] = {"dataset": ds, "ok": ok, "attempts": attempts, "n_attempts": len(attempts)}
        if not ok:
            # keep trying remaining datasets so partial success is preserved
            continue
    after_version = store.compute_data_version(record=False)
    result = {
        "schema": "quantlab.incremental_update_audit.v1",
        "target_date": day.isoformat(),
        "started_at": iso_ts(),
        "datasets": per_dataset,
        "n_attempts": attempts_total,
        "elapsed_s": round(time.monotonic() - t0, 4),
        "all_ok": all(v["ok"] for v in per_dataset.values()),
        "partial_success": any(v["ok"] for v in per_dataset.values()) and not all(v["ok"] for v in per_dataset.values()),
        "data_version_before": before_version,
        "data_version_after": after_version,
        "data_version_changed": before_version != after_version,
        "idempotent_writes": True,
        "note": "incremental fetches only; successful datasets are kept even if another dataset failed; retry resumes remaining datasets",
    }
    root = Path(audit_dir) if audit_dir is not None else Path(store.settings.artifacts_dir) / "paper" / "updates"
    root.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    path = root / f"update_audit_{day.isoformat()}_{stamp}.json"
    atomic_write_text(path, json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    result["audit_path"] = str(path)
    return result
