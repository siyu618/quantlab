"""BaoStock provider for Phase 3.2 point-in-time reference data.

BaoStock (https://www.baostock.com, free public A-share data, no account/API
key) is used only for datasets that AKShare 1.20.94 cannot supply cleanly:

* historical daily ``isST`` + ``tradestatus`` for SH+SZ → ``trading_status_history``
  (intervals; closes the Shanghai ST gap and adds formal suspension intervals);
* historical CSRC industry snapshots (``query_stock_industry(date=...)``);
* historical month-end HS300 / CSI500 constituents
  (``query_hs300_stocks`` / ``query_zz500_stocks``).

Coverage limits (recorded as gaps): BaoStock does not support Beijing Stock
Exchange codes and has no CSI 1000 / CSI 2000 constituent history.
All calls go through :func:`quantlab.providers.call.execute_call`; the
BaoStock socket is process-global and not thread-safe, so it is guarded by a
lock (use separate processes for parallel per-symbol fetching).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.metadata
import re
import threading
from collections.abc import Callable
from typing import Any

import polars as pl

from quantlab import schemas
from quantlab.providers.base import FetchResult, GapRecord, RawFrame, SourceCall
from quantlab.providers.call import RetryConfig, execute_call
from quantlab.symbols import normalize_symbol
from quantlab.timeutil import now_iso

_INDUSTRY_CODE_RE = re.compile(r"^([A-Z]\d{2})")
_BS_LOCK = threading.RLock()


def _parse_date(value: Any) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.date):
        return value
    s = str(value).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return dt.datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _bs_code(symbol: str) -> str:
    sym = normalize_symbol(symbol)
    if sym.startswith(("6", "9")):
        return f"sh.{sym}"
    return f"sz.{sym}"


def _symbol_from_bs(code: str) -> str:
    return normalize_symbol(str(code).split(".")[-1])


def _interval_rows(
    dates: list[dt.date],
    mask: list[bool],
) -> list[tuple[dt.date, dt.date, int]]:
    """Compress a boolean daily mask into contiguous (start, end, count) runs."""
    out: list[tuple[dt.date, dt.date, int]] = []
    start: dt.date | None = None
    end: dt.date | None = None
    count = 0
    for d, flag in zip(dates, mask, strict=True):
        if flag:
            if start is None:
                start = d
                end = d
                count = 1
            else:
                end = d
                count += 1
        elif start is not None:
            out.append((start, end if end is not None else start, count))
            start = None
            end = None
            count = 0
    if start is not None:
        out.append((start, end if end is not None else start, count))
    return out


class BaoStockProvider:
    """DataProvider-compatible methods for the datasets sourced from BaoStock."""

    name = "baostock"

    def __init__(
        self,
        *,
        bs_module: Any = None,
        retry: RetryConfig | None = None,
        limiter: Any = None,
        now_fn: Callable[[], str] | None = None,
    ) -> None:
        self._bs_module = bs_module
        self.retry = retry or RetryConfig(max_attempts=3, base_delay=0.5, max_delay=5.0)
        self.limiter = limiter
        self._now_fn = now_fn
        self._logged_in = False

    @property
    def bs(self) -> Any:
        if self._bs_module is None:
            import baostock

            self._bs_module = baostock
        return self._bs_module

    @property
    def provider_id(self) -> str:
        if self._bs_module is None:
            try:
                version = importlib.metadata.version("baostock")
            except importlib.metadata.PackageNotFoundError:
                version = "unknown"
        else:
            version = str(getattr(self._bs_module, "__version__", "injected"))
        return f"{self.name}=={version}"

    def _now(self) -> str:
        return self._now_fn() if self._now_fn is not None else now_iso()

    def _ensure_login(self) -> None:
        if self._logged_in:
            return
        with _BS_LOCK:
            res = self.bs.login()
            if str(getattr(res, "error_code", "0")) != "0":
                raise RuntimeError(
                    f"baostock login failed: {getattr(res, 'error_code', '?')} "
                    f"{getattr(res, 'error_msg', '?')}"
                )
            self._logged_in = True

    def close(self) -> None:
        if not self._logged_in:
            return
        with _BS_LOCK:
            try:
                self.bs.logout()
            finally:
                self._logged_in = False

    def __del__(self) -> None:  # pragma: no cover - best-effort cleanup
        with contextlib.suppress(Exception):
            self.close()

    def _run_query(
        self,
        *,
        dataset: str,
        function: str,
        params: dict[str, Any],
        fn: Callable[[], Any],
    ) -> tuple[pl.DataFrame, SourceCall, Any]:
        """Run a BaoStock query (login + fetch rows) through execute_call."""

        def _fetch() -> pl.DataFrame:
            with _BS_LOCK:
                self._ensure_login()
                rs = fn()
                if rs is None:
                    return pl.DataFrame()
                if str(getattr(rs, "error_code", "0")) != "0":
                    raise RuntimeError(
                        f"{function}: {getattr(rs, 'error_code', '?')} "
                        f"{getattr(rs, 'error_msg', '?')}"
                    )
                fields = list(getattr(rs, "fields", []) or [])
                rows: list[list[Any]] = []
                while rs.next():
                    rows.append(list(rs.get_row_data()))
                if not fields and not rows:
                    return pl.DataFrame()
                return pl.DataFrame(rows, schema=fields, orient="row", strict=False)

        res = execute_call(
            dataset=dataset,
            function=function,
            params=params,
            fn=_fetch,
            retry=self.retry,
            limiter=self.limiter,
            now_fn=self._now,
        )
        frame = res.raw.frame if res.raw is not None else pl.DataFrame()
        return frame, res.call, res.error

    # ------------------------------------------------- trading status history
    def get_trading_status_history(
        self,
        symbol: str,
        start_date: dt.date,
        end_date: dt.date,
    ) -> FetchResult:
        """ST + suspension intervals for one SH/SZ symbol (2015+ available)."""
        sym = normalize_symbol(symbol)
        code = _bs_code(sym)
        start_s, end_s = start_date.isoformat(), end_date.isoformat()
        params = {
            "code": code,
            "fields": "date,tradestatus,isST",
            "start_date": start_s,
            "end_date": end_s,
            "frequency": "d",
            "adjustflag": "3",
        }
        raw, call, _ = self._run_query(
            dataset="trading_status_history",
            function="query_history_k_data_plus",
            params=params,
            fn=lambda: self.bs.query_history_k_data_plus(
                code,
                "date,tradestatus,isST",
                start_date=start_s,
                end_date=end_s,
                frequency="d",
                adjustflag="3",
            ),
        )
        raws = [RawFrame(function="query_history_k_data_plus", params=params, frame=raw)] if raw.height else []
        retrieved = self._now()
        if raw.height == 0:
            complete = call.status != "error"
            return FetchResult(
                dataset="trading_status_history",
                standard=schemas.empty_frame("trading_status_history"),
                raws=raws,
                calls=[call],
                complete=complete,
                provider_name="baostock",
                provider_id=self.provider_id,
            )
        dates: list[dt.date] = []
        st_mask: list[bool] = []
        susp_mask: list[bool] = []
        for d_raw, ts, is_st in zip(
            raw["date"].to_list(),
            raw.get_column("tradestatus").to_list() if "tradestatus" in raw.columns else [None] * raw.height,
            raw.get_column("isST").to_list() if "isST" in raw.columns else [None] * raw.height,
            strict=True,
        ):
            d = _parse_date(d_raw)
            if d is None:
                continue
            dates.append(d)
            st_mask.append(str(is_st).strip() == "1")
            susp_mask.append(str(ts).strip() == "0")
        rows: list[dict[str, Any]] = []
        for event_type, mask in (("st", st_mask), ("suspension", susp_mask)):
            for a, b, n in _interval_rows(dates, mask):
                rows.append(
                    {
                        "symbol": sym,
                        "event_type": event_type,
                        "start_date": a,
                        "end_date": b,
                        "trading_days": int(n),
                        "source": "baostock:query_history_k_data_plus",
                        "retrieved_at": retrieved,
                    }
                )
        standard = schemas.normalize_frame(
            pl.DataFrame(rows, schema=schemas.SPECS["trading_status_history"].schema)
            if rows
            else schemas.empty_frame("trading_status_history"),
            schemas.SPECS["trading_status_history"],
        )
        return FetchResult(
            dataset="trading_status_history",
            standard=standard,
            raws=raws,
            calls=[call],
            complete=call.status != "error",
            provider_name="baostock",
            provider_id=self.provider_id,
        )

    # ---------------------------------------------------------- CSRC industry
    def get_industry_csrc(self, snapshot_date: dt.date) -> FetchResult:
        """All-stock CSRC industry snapshot as of ``snapshot_date``."""
        d_s = snapshot_date.isoformat()
        params = {"code": "", "date": d_s}
        raw, call, _ = self._run_query(
            dataset="industry_csrc",
            function="query_stock_industry",
            params=params,
            fn=lambda: self.bs.query_stock_industry(code="", date=d_s),
        )
        raws = [RawFrame(function="query_stock_industry", params=params, frame=raw)] if raw.height else []
        retrieved = self._now()
        if raw.height == 0:
            return FetchResult(
                dataset="industry_csrc",
                standard=schemas.empty_frame("industry_csrc"),
                raws=raws,
                calls=[call],
                complete=call.status != "error",
                provider_name="baostock",
                provider_id=self.provider_id,
            )
        rows: list[dict[str, Any]] = []
        for rec in raw.to_dicts():
            code = str(rec.get("code") or "")
            if not code.startswith(("sh.", "sz.")):
                continue
            name = str(rec.get("industry") or "").strip()
            if not name:
                continue
            sym = _symbol_from_bs(code)
            m = _INDUSTRY_CODE_RE.match(name)
            ind_code = m.group(1) if m else name[:4]
            upd = _parse_date(rec.get("updateDate")) or snapshot_date
            rows.append(
                {
                    "symbol": sym,
                    "date": snapshot_date,
                    "effective_date": upd,
                    "industry_code": ind_code,
                    "industry_name": name,
                    "standard": str(rec.get("industryClassification") or "证监会行业分类"),
                    "source": "baostock:query_stock_industry",
                    "retrieved_at": retrieved,
                }
            )
        standard = schemas.normalize_frame(
            pl.DataFrame(rows, schema=schemas.SPECS["industry_csrc"].schema)
            if rows
            else schemas.empty_frame("industry_csrc"),
            schemas.SPECS["industry_csrc"],
        )
        return FetchResult(
            dataset="industry_csrc",
            standard=standard,
            raws=raws,
            calls=[call],
            complete=call.status != "error",
            provider_name="baostock",
            provider_id=self.provider_id,
        )

    # ----------------------------------------------------- index constituents
    def get_index_constituents(self, index_symbol: str, as_of_date: dt.date) -> FetchResult:
        """Historical constituents for CSI300 (000300) / CSI500 (000905) as of date."""
        idx = normalize_symbol(index_symbol)
        fn_name = {"000300": "query_hs300_stocks", "000905": "query_zz500_stocks"}.get(idx)
        if fn_name is None:
            return FetchResult(
                dataset="index_constituents",
                standard=schemas.empty_frame("index_constituents"),
                calls=[
                    SourceCall(
                        dataset="index_constituents",
                        function="baostock:index_constituents",
                        params={"index": idx, "date": as_of_date.isoformat()},
                        fetched_at=self._now(),
                        status="skipped",
                        error="BaoStock has no historical constituent endpoint for this index",
                    )
                ],
                gaps=[
                    GapRecord(
                        dataset="index_constituents",
                        code=f"index_history_unavailable@{idx}",
                        message=(
                            f"BaoStock 0.9.40 exposes historical constituents only for 000300 "
                            f"and 000905; {idx} historical constituents are unavailable. "
                            "Current snapshots are stored with is_point_in_time=false only."
                        ),
                    )
                ],
                complete=True,
                provider_name="baostock",
                provider_id=self.provider_id,
            )
        d_s = as_of_date.isoformat()
        params = {"date": d_s}
        raw, call, _ = self._run_query(
            dataset="index_constituents",
            function=fn_name,
            params=params,
            fn=lambda: getattr(self.bs, fn_name)(date=d_s),
        )
        raws = [RawFrame(function=fn_name, params=params, frame=raw)] if raw.height else []
        retrieved = self._now()
        if raw.height == 0:
            return FetchResult(
                dataset="index_constituents",
                standard=schemas.empty_frame("index_constituents"),
                raws=raws,
                calls=[call],
                complete=call.status != "error",
                provider_name="baostock",
                provider_id=self.provider_id,
            )
        rows = []
        for rec in raw.to_dicts():
            code = str(rec.get("code") or "")
            if not code.startswith(("sh.", "sz.")):
                continue
            rows.append(
                {
                    "index_symbol": idx,
                    "date": as_of_date,
                    "symbol": _symbol_from_bs(code),
                    "is_point_in_time": True,
                    "source": f"baostock:{fn_name}",
                    "retrieved_at": retrieved,
                }
            )
        standard = schemas.normalize_frame(
            pl.DataFrame(rows, schema=schemas.SPECS["index_constituents"].schema)
            if rows
            else schemas.empty_frame("index_constituents"),
            schemas.SPECS["index_constituents"],
        )
        return FetchResult(
            dataset="index_constituents",
            standard=standard,
            raws=raws,
            calls=[call],
            complete=call.status != "error",
            provider_name="baostock",
            provider_id=self.provider_id,
        )
