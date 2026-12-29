"""AKShare implementation of :class:`~quantlab.providers.base.DataProvider`.

Every interface used here was verified live against the installed AKShare
version (see ``scripts/probe_akshare.py`` and ``docs/AKSHARE_PROBE.md``).
Notable facts observed on 2026-12-24 with AKShare 1.20.94:

* Several function names differ from older AKShare releases:
  ``stock_zh_a_hist_em`` (not ``stock_zh_a_hist``),
  ``calendar_trade_date_hist_sina`` (not ``tool_trade_date_hist_sina``),
  ``index_zh_hist_em`` (not ``index_zh_a_hist``).
* ``fund_etf_hist_sina`` returns the full unadjusted history and ignores date
  parameters; ``fund_etf_hist_em`` accepts dates and an ``adjust`` argument.
* ``stock_zh_a_hist_sina(adjust="hfq-factor")`` returns a (date, hfq_factor)
  event table ignoring date parameters; hfq price = raw price * factor as of
  the latest event <= trade date.
* ``stock_tfp_em`` returns one record per security over a loose trailing window around the
  requested date (not a complete point-in-time suspension history).
* Eastmoney limit pools only retain recent trading days.
* Eastmoney push2his rate-limits aggressively (``Push2RateLimitError``).
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import polars as pl

from quantlab import schemas
from quantlab.errors import ProviderError
from quantlab.providers.base import (
    DataProvider,
    FetchResult,
    GapRecord,
    RawFrame,
    SourceCall,
)
from quantlab.providers.call import CallResult, RateLimiter, RetryConfig, execute_call
from quantlab.symbols import (
    normalize_symbol,
    sina_etf_symbol,
    sina_index_symbol,
    sina_stock_symbol,
    stock_exchange,
)
from quantlab.timeutil import to_yyyymmdd, today_utc

ST_PREFIX_RE = re.compile(r"^(?:S?\*?ST)")

# Exchange / board code prefixes for A-shares (used to filter delisting tables).
SH_A_PREFIXES = ("600", "601", "603", "605", "688", "689")
SZ_A_PREFIXES = ("000", "001", "002", "003", "300", "301")

# Eastmoney's limit pool endpoints retain only recent trading days; see gap record.
LIMIT_POOL_LOOKBACK_DAYS = 30


__all__ = [
    "AKShareProvider",
    "create_provider",
    "normalize_symbol",
    "stock_exchange",
    "sina_stock_symbol",
    "sina_etf_symbol",
    "sina_index_symbol",
    "is_st_name",
]


# py_mini_racer (V8) is not thread-safe: constructing MiniRacer instances
# concurrently from sync worker threads can crash the process with a fatal
# address_pool_manager check. Stock/ETF Sina endpoints decode a JS payload with
# MiniRacer; we keep one shared decoder instance behind this lock and perform
# the HTTP requests concurrently, then parse the decoded records ourselves.
_MINI_RACER_LOCK = threading.Lock()
_SINA_DECODER: Any = None


def _decode_sina_payload(text: str) -> list[dict[str, Any]]:
    """Decode Sina's ``var ...=(...)`` kline payload using one shared V8."""
    global _SINA_DECODER
    from akshare.stock.quote import stock_zh_a_sina as sina_mod

    try:
        payload = text.split("=")[1].split(";")[0].replace('"', "")
    except IndexError as exc:  # pragma: no cover - upstream response shape change
        raise ValueError("unexpected Sina kline payload format") from exc
    with _MINI_RACER_LOCK:
        if _SINA_DECODER is None:
            import py_mini_racer

            decoder = py_mini_racer.MiniRacer()
            decoder.eval(sina_mod.hk_js_decode)
            _SINA_DECODER = decoder
        decoded = _SINA_DECODER.call("d", payload)
    return list(decoded or [])


def fetch_sina_stock_bars_threadsafe(
    symbol: str, start_s: str, end_s: str, *, raise_on_stale: bool = False
) -> pl.DataFrame:
    """Thread-safe equivalent of ``stock_zh_a_hist_sina(adjust="")``.

    Same endpoints/columns as AKShare 1.20.94's unadjusted daily path, but HTTP
    calls run concurrently and only the V8 decode/JS call is serialized.
    Dates are filtered to ``[start_s, end_s]`` (YYYYMMDD), OHLC rounded to 2dp,
    volume in shares, amount in CNY, turnover = volume / outstanding_share.
    """
    from akshare.stock.quote import stock_zh_a_sina as sina_mod

    response = sina_mod.http.get(sina_mod.zh_sina_a_stock_hist_url.format(symbol))
    if getattr(response, "status_code", 200) == 404:
        raise ValueError(f"Sina has no history for {symbol}")
    records = _decode_sina_payload(response.text)
    if not records:
        return pl.DataFrame()
    df = pl.DataFrame(records, infer_schema_length=None)
    if "date" not in df.columns:
        return pl.DataFrame()
    df = df.with_columns(pl.col("date").cast(pl.String).str.slice(0, 10).alias("date"))
    compact = pl.col("date").str.replace_all("-", "")
    full_dates = df["date"].to_list()
    df = df.filter((compact >= start_s) & (compact <= end_s))
    if df.height == 0:
        if raise_on_stale and full_dates:
            latest = max(full_dates)
            raise ValueError(
                f"stale source range: Sina history has no bars in {start_s}..{end_s} "
                f"(latest available {latest})"
            )
        return pl.DataFrame()
    keep = [c for c in ("date", "open", "high", "low", "close", "volume", "amount") if c in df.columns]
    df = df.select(
        [
            pl.col(c).cast(pl.Float64, strict=False).alias(c) if c != "date" else pl.col(c)
            for c in keep
        ]
    )
    if "volume" not in df.columns:
        df = df.with_columns(pl.lit(None, dtype=pl.Float64).alias("volume"))
    if "amount" not in df.columns:
        df = df.with_columns(pl.lit(None, dtype=pl.Float64).alias("amount"))
    df = df.unique(subset=["date"], keep="first").sort("date")
    # Outstanding shares are updated on a few dates (unit: 10k shares); forward-fill.
    share_rows: list[tuple[str, float]] = []
    try:
        r2 = sina_mod.http.get(sina_mod.zh_sina_a_stock_amount_url.format(symbol, symbol))
        text = getattr(r2, "text", "") or ""
        if "[" in text:
            arr = json.loads(text[text.find("[") : text.rfind("]") + 1])
            for item in arr:
                d = str(item.get("date", ""))[:10]
                amt = item.get("amount")
                if d and amt is not None:
                    share_rows.append((d, float(amt) * 10000.0))
    except Exception:  # noqa: BLE001 - share table is optional (delisted -> null)
        share_rows = []
    if share_rows:
        share_rows.sort()
        sdates = [d for d, _ in share_rows]
        svals = [v for _, v in share_rows]
        dates = df["date"].to_list()
        filled: list[float | None] = []
        for d in dates:
            pos = bisect.bisect_right(sdates, d) - 1
            filled.append(svals[pos] if pos >= 0 else None)
        df = df.with_columns(pl.Series("outstanding_share", filled, dtype=pl.Float64))
    else:
        df = df.with_columns(pl.lit(None, dtype=pl.Float64).alias("outstanding_share"))
    df = df.with_columns(
        (pl.col("volume") / pl.col("outstanding_share")).alias("turnover")
    )
    df = df.with_columns(
        [pl.col(c).round(2) for c in ("open", "high", "low", "close") if c in df.columns]
    )
    price_cols = [c for c in ("open", "high", "low", "close") if c in df.columns]
    if price_cols:
        df = df.drop_nulls(price_cols)
    return df


def is_st_name(name: str | None) -> bool:
    """Return True when an exchange short name indicates ST / *ST risk warning."""
    if not name:
        return False
    compact = re.sub(r"\s+", "", str(name)).upper()
    return bool(ST_PREFIX_RE.match(compact))


def _pandas_to_polars(obj: Any) -> pl.DataFrame:
    if isinstance(obj, pl.DataFrame):
        return obj
    if obj is None:
        return pl.DataFrame()
    if hasattr(obj, "reset_index") and hasattr(obj, "columns"):
        if len(obj.columns) == 0:
            return pl.DataFrame()
        return pl.from_pandas(obj.reset_index(drop=True), include_index=False)
    raise TypeError(f"unsupported provider payload type: {type(obj)!r}")


def _to_date_expr(col: str) -> pl.Expr:
    s = pl.col(col).cast(pl.String).str.strip_chars()
    iso = s.str.slice(0, 10).str.to_date("%Y-%m-%d", strict=False)
    compact = s.str.slice(0, 8).str.to_date("%Y%m%d", strict=False)
    return pl.when(s.str.contains("-")).then(iso).otherwise(compact)


def _date_col(frame: pl.DataFrame, name: str, alias: str | None = None) -> pl.Expr:
    alias = alias or name
    if name not in frame.columns:
        return pl.lit(None, dtype=pl.Date).alias(alias)
    return _to_date_expr(name).alias(alias)


def _num_col(frame: pl.DataFrame, name: str, alias: str | None = None) -> pl.Expr:
    alias = alias or name
    if name not in frame.columns:
        return pl.lit(None, dtype=pl.Float64).alias(alias)
    return pl.col(name).cast(pl.Float64, strict=False).alias(alias)


def _str_col(frame: pl.DataFrame, name: str, alias: str | None = None) -> pl.Expr:
    alias = alias or name
    if name not in frame.columns:
        return pl.lit(None, dtype=pl.String).alias(alias)
    return pl.col(name).cast(pl.String, strict=False).alias(alias)


def _symbol_col(frame: pl.DataFrame, name: str) -> pl.Expr:
    return (
        pl.col(name)
        .cast(pl.String, strict=False)
        .str.strip_chars()
        .str.zfill(6)
        .alias("symbol")
    )


def _board_sz_expr(col: str) -> pl.Expr:
    s = pl.col(col).cast(pl.String, strict=False).str.strip_chars()
    return (
        pl.when(s == "主板")
        .then(pl.lit("main"))
        .when(s == "创业板")
        .then(pl.lit("chinext"))
        .when(s == "中小板")
        .then(pl.lit("sme"))
        .when(s.is_null() | (s == ""))
        .then(pl.lit("unknown"))
        .otherwise(s.str.to_lowercase())
        .alias("board")
    )


def _market_exchange_expr(col: str) -> pl.Expr:
    s = pl.col(col).cast(pl.String, strict=False)
    return (
        pl.when(s.str.contains("上海|上交所|沪"))
        .then(pl.lit("SH"))
        .when(s.str.contains("深圳|深交所|深"))
        .then(pl.lit("SZ"))
        .when(s.str.contains("北京|北交所|北"))
        .then(pl.lit("BJ"))
        .otherwise(pl.lit(""))
    )


class _NotRetainedError(Exception):
    """Raised when Eastmoney reports that a date is outside its retention window."""


class AKShareProvider(DataProvider):
    """AKShare-backed provider.

    Parameters are injectable for tests: ``ak_module`` replaces the imported
    ``akshare`` module, and ``sleep_fn`` / ``clock_fn`` / ``now_fn`` /
    ``today_fn`` allow deterministic offline tests.
    """

    name = "akshare"

    def __init__(
        self,
        *,
        retry: RetryConfig | None = None,
        limiter: RateLimiter | None = None,
        ak_module: Any = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], str] | None = None,
        today_fn: Callable[[], dt.date] = today_utc,
    ) -> None:
        self.retry = retry or RetryConfig()
        self.limiter = limiter
        self._ak_module = ak_module
        self._injected_ak = ak_module is not None
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._today = today_fn
        self._now_fn = now_fn

    # ------------------------------------------------------------------ infra
    @property
    def ak(self) -> Any:
        if self._ak_module is None:
            import akshare

            self._ak_module = akshare
        return self._ak_module

    @property
    def provider_id(self) -> str:
        version = getattr(self.ak, "__version__", "unknown")
        return f"{self.name}=={version}"

    def _now(self) -> str:
        if self._now_fn is not None:
            return self._now_fn()
        from quantlab.timeutil import now_iso

        return now_iso()

    def _call(
        self,
        *,
        dataset: str,
        function: str,
        params: dict[str, Any],
        fn: Callable[[], Any],
        url: str | None = None,
        note: str | None = None,
    ) -> CallResult:
        def run() -> pl.DataFrame:
            return _pandas_to_polars(fn())

        return execute_call(
            dataset=dataset,
            function=function,
            params=params,
            fn=run,
            retry=self.retry,
            limiter=self.limiter,
            sleep_fn=self._sleep,
            clock_fn=self._clock,
            now_fn=self._now,
            url=url,
            note=note,
        )

    def _empty_result(self, dataset: str) -> FetchResult:
        return FetchResult(dataset=dataset, standard=schemas.empty_frame(dataset))

    # ------------------------------------------------------------- calendar
    def get_trade_calendar(self) -> FetchResult:
        params: dict[str, Any] = {}
        res = self._call(
            dataset="trade_calendar",
            function="calendar_trade_date_hist_sina",
            params=params,
            fn=lambda: self.ak.calendar_trade_date_hist_sina(),
        )
        raws = [res.raw] if res.raw is not None else []
        if res.raw is None:
            return FetchResult(
                dataset="trade_calendar",
                standard=schemas.empty_frame("trade_calendar"),
                calls=[res.call],
                complete=res.call.status != "error",
            )
        raw = res.raw.frame
        standard = raw.select(_date_col(raw, "trade_date")).drop_nulls().unique().sort(
            "trade_date"
        )
        standard = schemas.normalize_frame(standard, schemas.SPECS["trade_calendar"])
        return FetchResult(
            dataset="trade_calendar",
            standard=standard,
            raws=raws,
            calls=[res.call],
            complete=True,
        )

    # ----------------------------------------------------------- stock list
    def get_stock_list(self) -> FetchResult:
        as_of = self._today()
        parts: list[pl.DataFrame] = []
        calls: list[SourceCall] = []
        raws: list[RawFrame] = []
        failed = False

        requests = [
            ("stock_info_sh_name_code", {"symbol": "主板A股"}, "SH", "main"),
            ("stock_info_sh_name_code", {"symbol": "科创板"}, "SH", "star"),
            ("stock_info_sz_name_code", {"symbol": "A股列表"}, "SZ", None),
            ("stock_info_bj_name_code", {}, "BJ", "bse"),
        ]
        for function, params, exchange, board in requests:
            fn = getattr(self.ak, function)
            res = self._call(
                dataset="stock_list",
                function=function,
                params=params,
                fn=(lambda f=fn, p=params: f(**p)),
            )
            calls.append(res.call)
            if res.raw is not None:
                raws.append(res.raw)
            if res.call.status == "error":
                failed = True
                continue
            if res.raw is None:
                continue
            raw = res.raw.frame
            if exchange == "SH":
                part = raw.select(
                    _symbol_col(raw, "证券代码"),
                    _str_col(raw, "证券简称", "name"),
                    pl.lit("SH").alias("exchange"),
                    pl.lit(board).alias("board"),
                    _date_col(raw, "上市日期", "list_date"),
                    pl.lit(as_of, dtype=pl.Date).alias("as_of_date"),
                    pl.lit(f"akshare:{function}").alias("source"),
                )
            elif exchange == "SZ":
                part = raw.select(
                    _symbol_col(raw, "A股代码"),
                    _str_col(raw, "A股简称", "name"),
                    pl.lit("SZ").alias("exchange"),
                    _board_sz_expr("板块"),
                    _date_col(raw, "A股上市日期", "list_date"),
                    pl.lit(as_of, dtype=pl.Date).alias("as_of_date"),
                    pl.lit(f"akshare:{function}").alias("source"),
                )
            else:
                part = raw.select(
                    _symbol_col(raw, "证券代码"),
                    _str_col(raw, "证券简称", "name"),
                    pl.lit("BJ").alias("exchange"),
                    pl.lit(board).alias("board"),
                    _date_col(raw, "上市日期", "list_date"),
                    pl.lit(as_of, dtype=pl.Date).alias("as_of_date"),
                    pl.lit(f"akshare:{function}").alias("source"),
                )
            parts.append(part)

        if parts:
            standard = pl.concat(parts, how="vertical")
            standard = standard.unique(subset=["symbol"], keep="last").sort("symbol")
            standard = schemas.normalize_frame(standard, schemas.SPECS["stock_list"])
        else:
            standard = schemas.empty_frame("stock_list")
        complete = not failed and bool(parts)
        return FetchResult(
            dataset="stock_list",
            standard=standard,
            raws=raws,
            calls=calls,
            complete=complete,
            gaps=[]
            if complete
            else [GapRecord("stock_list", "incomplete_fetch", "One or more exchange lists failed.")],
        )

    # ----------------------------------------------------------- delistings
    def get_delistings(self) -> FetchResult:
        parts: list[pl.DataFrame] = []
        calls: list[SourceCall] = []
        raws: list[RawFrame] = []
        failed = False

        res_sh = self._call(
            dataset="delistings",
            function="stock_info_sh_delist",
            params={"symbol": "全部"},
            fn=lambda: self.ak.stock_info_sh_delist(symbol="全部"),
        )
        calls.append(res_sh.call)
        if res_sh.raw is not None:
            raws.append(res_sh.raw)
            raw = res_sh.raw.frame
            part = raw.select(
                _symbol_col(raw, "公司代码"),
                _str_col(raw, "公司简称", "name"),
                pl.lit("SH").alias("exchange"),
                _date_col(raw, "上市日期", "list_date"),
                _date_col(raw, "暂停上市日期", "delist_date"),
                pl.lit("akshare:stock_info_sh_delist").alias("source"),
            ).filter(pl.col("symbol").str.slice(0, 3).is_in(list(SH_A_PREFIXES)))
            parts.append(part)
        elif res_sh.call.status == "error":
            failed = True

        res_sz = self._call(
            dataset="delistings",
            function="stock_info_sz_delist",
            params={"symbol": "终止上市公司"},
            fn=lambda: self.ak.stock_info_sz_delist(symbol="终止上市公司"),
        )
        calls.append(res_sz.call)
        if res_sz.raw is not None:
            raws.append(res_sz.raw)
            raw = res_sz.raw.frame
            part = raw.select(
                _symbol_col(raw, "证券代码"),
                _str_col(raw, "证券简称", "name"),
                pl.lit("SZ").alias("exchange"),
                _date_col(raw, "上市日期", "list_date"),
                _date_col(raw, "终止上市日期", "delist_date"),
                pl.lit("akshare:stock_info_sz_delist").alias("source"),
            ).filter(pl.col("symbol").str.slice(0, 3).is_in(list(SZ_A_PREFIXES)))
            parts.append(part)
        elif res_sz.call.status == "error":
            failed = True

        res_sz_susp = self._call(
            dataset="delistings",
            function="stock_info_sz_delist",
            params={"symbol": "暂停上市公司"},
            fn=lambda: self.ak.stock_info_sz_delist(symbol="暂停上市公司"),
            note="Observed empty on 2026-12-24",
        )
        calls.append(res_sz_susp.call)
        if res_sz_susp.raw is not None:
            raws.append(res_sz_susp.raw)
        if res_sz_susp.call.status == "error":
            failed = True

        if parts:
            standard = pl.concat(parts, how="vertical").unique(
                subset=["symbol"], keep="last"
            ).sort("symbol")
            standard = schemas.normalize_frame(standard, schemas.SPECS["delistings"])
        else:
            standard = schemas.empty_frame("delistings")
        complete = not failed and bool(parts)
        return FetchResult(
            dataset="delistings",
            standard=standard,
            raws=raws,
            calls=calls,
            complete=complete,
        )

    # ------------------------------------------------------------------ bars
    def _standardize_sina_bars(
        self, raw: pl.DataFrame, symbol: str, start: dt.date, end: dt.date, source: str
    ) -> pl.DataFrame:
        out = raw.select(
            pl.lit(symbol).alias("symbol"),
            _date_col(raw, "date"),
            _num_col(raw, "open"),
            _num_col(raw, "high"),
            _num_col(raw, "low"),
            _num_col(raw, "close"),
            _num_col(raw, "volume"),
            _num_col(raw, "amount"),
            pl.lit(None, dtype=pl.Float64).alias("pct_chg_pct"),
            (_num_col(raw, "turnover") * 100.0).alias("turnover_rate_pct")
            if "turnover" in raw.columns
            else pl.lit(None, dtype=pl.Float64).alias("turnover_rate_pct"),
            pl.lit(source).alias("source"),
        )
        return self._filter_bars(out, start, end, schemas.SPECS["stock_bars"])

    def _standardize_em_bars(
        self, raw: pl.DataFrame, symbol: str, start: dt.date, end: dt.date, source: str
    ) -> pl.DataFrame:
        out = raw.select(
            pl.lit(symbol).alias("symbol"),
            _date_col(raw, "日期", "date"),
            _num_col(raw, "开盘", "open"),
            _num_col(raw, "最高", "high"),
            _num_col(raw, "最低", "low"),
            _num_col(raw, "收盘", "close"),
            (_num_col(raw, "成交量") * 100.0).alias("volume"),
            _num_col(raw, "成交额", "amount"),
            _num_col(raw, "涨跌幅", "pct_chg_pct"),
            _num_col(raw, "换手率", "turnover_rate_pct"),
            pl.lit(source).alias("source"),
        )
        return self._filter_bars(out, start, end, schemas.SPECS["stock_bars"])

    def _standardize_tx_bars(
        self, raw: pl.DataFrame, symbol: str, start: dt.date, end: dt.date, source: str
    ) -> pl.DataFrame:
        out = raw.select(
            pl.lit(symbol).alias("symbol"),
            _date_col(raw, "date"),
            _num_col(raw, "open"),
            _num_col(raw, "high"),
            _num_col(raw, "low"),
            _num_col(raw, "close"),
            _num_col(raw, "volume"),
            _num_col(raw, "amount"),
            pl.lit(None, dtype=pl.Float64).alias("pct_chg_pct"),
            (_num_col(raw, "turnover") * 100.0).alias("turnover_rate_pct")
            if "turnover" in raw.columns
            else pl.lit(None, dtype=pl.Float64).alias("turnover_rate_pct"),
            pl.lit(source).alias("source"),
        )
        return self._filter_bars(out, start, end, schemas.SPECS["stock_bars"])

    def _filter_bars(
        self, frame: pl.DataFrame, start: dt.date, end: dt.date, spec: schemas.DatasetSpec
    ) -> pl.DataFrame:
        out = frame.drop_nulls("date").filter(
            (pl.col("date") >= pl.lit(start, dtype=pl.Date))
            & (pl.col("date") <= pl.lit(end, dtype=pl.Date))
        )
        out = out.unique(subset=["symbol", "date"], keep="last")
        return schemas.normalize_frame(out, spec)

    def get_stock_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        sym = normalize_symbol(symbol)
        start, end = _ordered(start_date, end_date)
        sina_sym = sina_stock_symbol(sym)
        start_s, end_s = to_yyyymmdd(start), to_yyyymmdd(end)
        sources: list[tuple[str, dict[str, Any], Callable[[], Any], Callable[..., pl.DataFrame]]] = [
            (
                "stock_zh_a_hist_sina",
                {
                    "symbol": sina_sym,
                    "period": "daily",
                    "start_date": start_s,
                    "end_date": end_s,
                    "adjust": "",
                },
                lambda: (
                    self.ak.stock_zh_a_hist_sina(
                        symbol=sina_sym,
                        period="daily",
                        start_date=start_s,
                        end_date=end_s,
                        adjust="",
                    )
                    if self._injected_ak
                    else fetch_sina_stock_bars_threadsafe(
                        sina_sym, start_s, end_s, raise_on_stale=True
                    )
                ),
                self._standardize_sina_bars,
            ),
            (
                "stock_zh_a_hist_tx",
                {
                    "symbol": sina_sym,
                    "start_date": start_s,
                    "end_date": end_s,
                    "adjust": "",
                },
                lambda: self.ak.stock_zh_a_hist_tx(
                    symbol=sina_sym, start_date=start_s, end_date=end_s, adjust=""
                ),
                self._standardize_tx_bars,
            ),
            (
                "stock_zh_a_hist_em",
                {
                    "symbol": sym,
                    "period": "daily",
                    "start_date": start_s,
                    "end_date": end_s,
                    "adjust": "",
                },
                lambda: self.ak.stock_zh_a_hist_em(
                    symbol=sym,
                    period="daily",
                    start_date=start_s,
                    end_date=end_s,
                    adjust="",
                ),
                self._standardize_em_bars,
            ),
        ]
        return self._first_successful_bars("stock_bars", sym, start, end, sources)

    def _etf_sina_bars(self, prefixed: str) -> Any:
        """Call fund_etf_hist_sina under the MiniRacer lock (only 7 ETFs)."""
        with _MINI_RACER_LOCK:
            return self.ak.fund_etf_hist_sina(symbol=prefixed)

    def get_etf_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        sym = normalize_symbol(symbol)
        start, end = _ordered(start_date, end_date)
        prefixed = sina_etf_symbol(sym)
        start_s, end_s = to_yyyymmdd(start), to_yyyymmdd(end)
        sources: list[tuple[str, dict[str, Any], Callable[[], Any], Callable[..., pl.DataFrame]]] = [
            (
                "fund_etf_hist_sina",
                {"symbol": prefixed},
                lambda: self._etf_sina_bars(prefixed),
                self._standardize_sina_bars,
            ),
            (
                "fund_etf_hist_em",
                {
                    "symbol": sym,
                    "period": "daily",
                    "start_date": start_s,
                    "end_date": end_s,
                    "adjust": "",
                },
                lambda: self.ak.fund_etf_hist_em(
                    symbol=sym,
                    period="daily",
                    start_date=start_s,
                    end_date=end_s,
                    adjust="",
                ),
                self._standardize_em_bars,
            ),
        ]
        return self._first_successful_bars("etf_bars", sym, start, end, sources)

    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        raw_sym = str(symbol).strip().lower()
        bare = normalize_symbol(raw_sym)
        start, end = _ordered(start_date, end_date)
        prefixed = sina_index_symbol(raw_sym)
        start_s, end_s = to_yyyymmdd(start), to_yyyymmdd(end)

        def standardize_index_sina(raw: pl.DataFrame) -> pl.DataFrame:
            out = raw.select(
                pl.lit(bare).alias("symbol"),
                _date_col(raw, "date"),
                _num_col(raw, "open"),
                _num_col(raw, "high"),
                _num_col(raw, "low"),
                _num_col(raw, "close"),
                _num_col(raw, "volume"),
                pl.lit(None, dtype=pl.Float64).alias("amount"),
                pl.lit(None, dtype=pl.Float64).alias("pct_chg_pct"),
                pl.lit(None, dtype=pl.Float64).alias("turnover_rate_pct"),
                pl.lit("akshare:index_zh_daily_sina").alias("source"),
            )
            return self._filter_bars(out, start, end, schemas.SPECS["index_bars"])

        def standardize_index_em(raw: pl.DataFrame) -> pl.DataFrame:
            out = raw.select(
                pl.lit(bare).alias("symbol"),
                _date_col(raw, "日期", "date"),
                _num_col(raw, "开盘", "open"),
                _num_col(raw, "最高", "high"),
                _num_col(raw, "最低", "low"),
                _num_col(raw, "收盘", "close"),
                (_num_col(raw, "成交量") * 100.0).alias("volume"),
                _num_col(raw, "成交额", "amount"),
                _num_col(raw, "涨跌幅", "pct_chg_pct"),
                _num_col(raw, "换手率", "turnover_rate_pct"),
                pl.lit("akshare:index_zh_hist_em").alias("source"),
            )
            return self._filter_bars(out, start, end, schemas.SPECS["index_bars"])

        def standardize_index_tx(raw: pl.DataFrame) -> pl.DataFrame:
            out = raw.select(
                pl.lit(bare).alias("symbol"),
                _date_col(raw, "date"),
                _num_col(raw, "open"),
                _num_col(raw, "high"),
                _num_col(raw, "low"),
                _num_col(raw, "close"),
                _num_col(raw, "volume"),
                _num_col(raw, "amount"),
                pl.lit(None, dtype=pl.Float64).alias("pct_chg_pct"),
                (_num_col(raw, "turnover") * 100.0).alias("turnover_rate_pct")
                if "turnover" in raw.columns
                else pl.lit(None, dtype=pl.Float64).alias("turnover_rate_pct"),
                pl.lit("akshare:index_zh_daily_tx").alias("source"),
            )
            return self._filter_bars(out, start, end, schemas.SPECS["index_bars"])

        def standardize_index_csindex(raw: pl.DataFrame) -> pl.DataFrame:
            # CSIndex columns: 日期, 开盘, 最高, 最低, 收盘, 成交量(股), 成交金额(亿元), 涨跌幅(%)
            amount_expr = (
                (_num_col(raw, "成交金额") * 100_000_000.0).alias("amount")
                if "成交金额" in raw.columns
                else pl.lit(None, dtype=pl.Float64).alias("amount")
            )
            out = raw.select(
                pl.lit(bare).alias("symbol"),
                _date_col(raw, "日期", "date"),
                _num_col(raw, "开盘", "open"),
                _num_col(raw, "最高", "high"),
                _num_col(raw, "最低", "low"),
                _num_col(raw, "收盘", "close"),
                _num_col(raw, "成交量", "volume"),
                amount_expr,
                _num_col(raw, "涨跌幅", "pct_chg_pct"),
                pl.lit(None, dtype=pl.Float64).alias("turnover_rate_pct"),
                pl.lit("akshare:index_hist_csindex").alias("source"),
            )
            return self._filter_bars(out, start, end, schemas.SPECS["index_bars"])

        csindex_source = (
            "index_hist_csindex",
            {"symbol": bare, "start_date": start_s, "end_date": end_s},
            lambda: self.ak.index_hist_csindex(
                symbol=bare, start_date=start_s, end_date=end_s
            ),
            lambda raw, s, a, b, src: standardize_index_csindex(raw),
        )
        sources: list[tuple[str, dict[str, Any], Callable[[], Any], Callable[..., pl.DataFrame]]] = [
            (
                "index_zh_daily_sina",
                {"symbol": prefixed},
                lambda: self.ak.index_zh_daily_sina(symbol=prefixed),
                lambda raw, s, a, b, src: standardize_index_sina(raw)
                if src == "akshare:index_zh_daily_sina"
                else standardize_index_em(raw),
            ),
            (
                "index_zh_daily_tx",
                {"symbol": prefixed, "start_date": start_s, "end_date": end_s},
                lambda: self.ak.index_zh_daily_tx(
                    symbol=prefixed, start_date=start_s, end_date=end_s
                ),
                lambda raw, s, a, b, src: standardize_index_tx(raw),
            ),
            (
                "index_zh_hist_em",
                {
                    "symbol": bare,
                    "period": "daily",
                    "start_date": start_s,
                    "end_date": end_s,
                },
                lambda: self.ak.index_zh_hist_em(
                    symbol=bare, period="daily", start_date=start_s, end_date=end_s
                ),
                lambda raw, s, a, b, src: standardize_index_em(raw),
            ),
        ]
        # CSI 2000 (932000) is unavailable on Sina/Tencent/Eastmoney in this
        # environment; CSIndex (index_hist_csindex) supplies its full history
        # since 2016 and is tried first for that symbol only.
        if bare == "932000":
            sources.insert(0, csindex_source)
        else:
            sources.append(csindex_source)
        return self._first_successful_bars("index_bars", bare, start, end, sources)

    def _first_successful_bars(
        self,
        dataset: str,
        symbol: str,
        start: dt.date,
        end: dt.date,
        sources: list[tuple[str, dict[str, Any], Callable[[], Any], Callable[..., pl.DataFrame]]],
    ) -> FetchResult:
        calls: list[SourceCall] = []
        raws: list[RawFrame] = []
        stale_prior: list[str] = []
        not_found_markers = ("no history", "没有", "未返回", "InvalidParameterError", "APIError")
        not_found_errors = 0
        for idx, (function, params, fn, standardizer) in enumerate(sources):
            if function == "stock_zh_a_hist_em" and len(stale_prior) >= 2:
                # Both primary sources returned history outside the requested
                # range; treat the range as valid empty instead of hammering
                # the aggressively rate-limited Eastmoney fallback.
                gap = GapRecord(
                    dataset=dataset,
                    code="no_bars_in_range",
                    message=(
                        f"No source has bars for {symbol} {start}..{end}; "
                        f"sources returned only out-of-range history: {stale_prior}"
                    )[:500],
                )
                return FetchResult(
                    dataset=dataset,
                    standard=schemas.empty_frame(dataset),
                    raws=raws,
                    calls=calls,
                    gaps=[gap],
                    complete=True,
                )
            res = self._call(dataset=dataset, function=function, params=params, fn=fn)
            calls.append(res.call)
            if res.raw is not None:
                raws.append(res.raw)
            if res.call.status == "error" and any(
                marker in str(res.call.error or "") for marker in not_found_markers
            ):
                not_found_errors += 1
                if not_found_errors >= 2:
                    # Two independent sources explicitly report no history for
                    # this symbol/range; stop before attempting rate-limited
                    # Eastmoney fallback and record the gap.
                    gap = GapRecord(
                        dataset=dataset,
                        code="symbol_not_available",
                        message=(
                            f"No source has bars for {symbol} {start}..{end}: "
                            + "; ".join(
                                f"{c.function}: {(c.error or '')[:80]}" for c in calls
                            )
                        )[:500],
                    )
                    return FetchResult(
                        dataset=dataset,
                        standard=schemas.empty_frame(dataset),
                        raws=raws,
                        calls=calls,
                        gaps=[gap],
                        complete=True,
                    )
            if res.call.status == "ok":
                src_tag = f"akshare:{function}"
                raw_frame = res.raw.frame if res.raw is not None else None
                standard = standardizer(res.raw.frame, symbol, start, end, src_tag)
                # All bar datasets share one column schema; normalize against the
                # dataset-specific spec so future divergence cannot leak through.
                standard = schemas.normalize_frame(standard, schemas.SPECS[dataset])
                if standard.height == 0 and raw_frame is not None and raw_frame.height > 0:
                    # Source is reachable and has history, but none inside the
                    # requested range (e.g. stale CDN cache / partially published
                    # day).  Treat it as stale for this range and try the next
                    # source rather than declaring an explicit empty range.
                    stale_prior.append(function)
                    continue
                gaps: list[GapRecord] = []
                if idx > 0:
                    failed_prior = [c.function for c in calls[:-1] if c.status == "error"]
                    prior = failed_prior + [f for f in stale_prior if f not in failed_prior]
                    gaps.append(
                        GapRecord(
                            dataset=dataset,
                            code="source_fallback",
                            message=(
                                f"Primary source(s) {prior or 'earlier'} did not return data for "
                                f"{start}..{end}; {function} supplied rows for {symbol} {start}..{end}."
                            ),
                        )
                    )
                return FetchResult(
                    dataset=dataset,
                    standard=standard,
                    raws=raws,
                    calls=calls,
                    gaps=gaps,
                    complete=True,
                )
            if res.call.status == "empty":
                # An explicit empty answer from a working source (e.g. a range
                # before listing or a delisted symbol with no history) is a valid
                # result; do not keep hammering fallbacks (and rate-limited
                # Eastmoney) for symbols that simply have no bars in the range.
                gaps = []
                prior_errors = [c for c in calls[:-1] if c.status == "error"]
                prior = [c.function for c in prior_errors] + [
                    f for f in stale_prior if f not in {c.function for c in prior_errors}
                ]
                if prior:
                    gaps.append(
                        GapRecord(
                            dataset=dataset,
                            code="source_fallback",
                            message=(
                                f"Primary source(s) {prior} had no rows for {start}..{end}; "
                                f"{function} returned no rows for {symbol} {start}..{end} "
                                "(treated as valid empty after fallback)."
                            ),
                        )
                    )
                return FetchResult(
                    dataset=dataset,
                    standard=schemas.empty_frame(dataset),
                    raws=raws,
                    calls=calls,
                    gaps=gaps,
                    complete=True,
                )
        # Every source returned history only outside the requested range (no
        # source errored): valid empty for this range; do not treat as failure.
        if stale_prior and all(c.status == "ok" for c in calls):
            gap = GapRecord(
                dataset=dataset,
                code="no_bars_in_range",
                message=(
                    f"No source has bars for {symbol} {start}..{end}; "
                    f"sources returned only out-of-range history: {stale_prior}"
                )[:500],
            )
            return FetchResult(
                dataset=dataset,
                standard=schemas.empty_frame(dataset),
                raws=raws,
                calls=calls,
                gaps=[gap],
                complete=True,
            )
        # Every source errored. If every error is an explicit "symbol/date has
        # no data here" answer from the primary sources (e.g. very old delisted
        # codes absent from Sina/Tencent), treat it as a valid empty result with
        # a recorded gap instead of an unresolved failure (and skip rate-limited
        # Eastmoney retries). Genuine network/rate-limit errors stay failures.
        error_texts = [str(c.error or "") for c in calls]
        all_not_found = bool(error_texts) and all(
            any(marker in text for marker in not_found_markers) for text in error_texts
        )
        if all_not_found:
            gap = GapRecord(
                dataset=dataset,
                code="symbol_not_available",
                message=(
                    f"No source has bars for {symbol} {start}..{end}: "
                    + "; ".join(f"{c.function}: {(c.error or '')[:80]}" for c in calls)
                )[:500],
            )
            return FetchResult(
                dataset=dataset,
                standard=schemas.empty_frame(dataset),
                raws=raws,
                calls=calls,
                gaps=[gap],
                complete=True,
            )
        gap = GapRecord(
            dataset=dataset,
            code="all_sources_failed",
            message="; ".join(f"{c.function}: {c.error}" for c in calls if c.status == "error")[
                :500
            ],
        )
        return FetchResult(
            dataset=dataset,
            standard=schemas.empty_frame(dataset),
            raws=raws,
            calls=calls,
            gaps=[gap],
            complete=False,
        )

    # --------------------------------------------------------- adj factors
    def get_adj_factors(self, symbol: str) -> FetchResult:
        sym = normalize_symbol(symbol)
        prefixed = sina_stock_symbol(sym)
        params = {
            "symbol": prefixed,
            "period": "daily",
            "start_date": "19900101",
            "end_date": "21000118",
            "adjust": "hfq-factor",
        }
        res = self._call(
            dataset="adj_factors",
            function="stock_zh_a_hist_sina",
            params=params,
            fn=lambda: self.ak.stock_zh_a_hist_sina(**params),
            note="Event table; date range params are ignored by the source.",
        )
        raws = [res.raw] if res.raw is not None else []
        if res.call.status == "error" and "hfq factor not available" in (res.call.error or ""):
            # Observed for CDR 689009: Sina explicitly reports that no hfq factor
            # table exists. Record as a gap with zero events (raw-close signals
            # only) rather than an unresolved partial fetch.
            return FetchResult(
                dataset="adj_factors",
                standard=schemas.empty_frame("adj_factors"),
                raws=raws,
                calls=[res.call],
                gaps=[
                    GapRecord(
                        dataset="adj_factors",
                        code="adj_factor_unavailable",
                        message=(
                            f"{sym}: Sina hfq-factor endpoint reports no factor table "
                            "('sina hfq factor not available'); no factor events stored."
                        ),
                    )
                ],
                complete=True,
            )
        if res.call.status != "ok" or res.raw is None:
            return FetchResult(
                dataset="adj_factors",
                standard=schemas.empty_frame("adj_factors"),
                raws=raws,
                calls=[res.call],
                complete=res.call.status == "empty",
            )
        raw = res.raw.frame
        standard = raw.select(
            pl.lit(sym).alias("symbol"),
            _date_col(raw, "date", "effective_date"),
            _num_col(raw, "hfq_factor"),
            pl.lit("akshare:stock_zh_a_hist_sina:hfq-factor").alias("source"),
        )
        standard = standard.drop_nulls("effective_date").unique(
            subset=["symbol", "effective_date"], keep="last"
        )
        standard = schemas.normalize_frame(standard, schemas.SPECS["adj_factors"])
        return FetchResult(
            dataset="adj_factors",
            standard=standard,
            raws=raws,
            calls=[res.call],
            complete=True,
        )

    # ---------------------------------------------------------- etf dividends
    def get_etf_dividends(self, symbol: str) -> FetchResult:
        sym = normalize_symbol(symbol)
        prefixed = sina_etf_symbol(sym)
        params = {"symbol": prefixed}
        res = self._call(
            dataset="etf_dividends",
            function="fund_etf_dividend_sina",
            params=params,
            fn=lambda: self.ak.fund_etf_dividend_sina(symbol=prefixed),
            note="Cumulative dividends per share; per-event amount derived by differencing.",
        )
        raws = [res.raw] if res.raw is not None else []
        if res.call.status != "ok" or res.raw is None:
            return FetchResult(
                dataset="etf_dividends",
                standard=schemas.empty_frame("etf_dividends"),
                raws=raws,
                calls=[res.call],
                complete=res.call.status == "empty",
            )
        raw = res.raw.frame
        std = raw.select(
            pl.lit(sym).alias("symbol"),
            _date_col(raw, "日期", "ex_date"),
            _num_col(raw, "累计分红", "cumulative_dividend_per_share"),
        ).drop_nulls("ex_date")
        std = std.unique(subset=["symbol", "ex_date"], keep="last").sort("ex_date")
        std = std.with_columns(
            (
                pl.col("cumulative_dividend_per_share")
                - pl.col("cumulative_dividend_per_share").shift(1).fill_null(0.0)
            )
            .round(10)
            .alias("dividend_per_share"),
            pl.lit("akshare:fund_etf_dividend_sina").alias("source"),
        )
        # Sina sometimes returns 0-cumulative placeholder rows (e.g. 510500 on
        # 2015-04-15, 2022-08-26 and 2022-08-29 with cumulative 0.0). A row with
        # no actual dividend increment is not a dividend event; drop it rather
        # than storing a zero/negative event.
        std = std.filter(pl.col("dividend_per_share") > 0)
        if std.height == 0:
            return FetchResult(
                dataset="etf_dividends",
                standard=schemas.empty_frame("etf_dividends"),
                raws=raws,
                calls=[res.call],
                complete=True,
            )
        std = schemas.normalize_frame(std, schemas.SPECS["etf_dividends"])
        return FetchResult(
            dataset="etf_dividends",
            standard=std,
            raws=raws,
            calls=[res.call],
            complete=True,
        )

    # -------------------------------------------------------- stock dividends
    def get_stock_dividends(self, symbol: str) -> FetchResult:
        """Fetch announced/implemented cash dividends and bonus/transfer shares.

        Primary source is Sina ``stock_history_dividend_detail(symbol, indicator="分红")``
        whose ``送股`` / ``转增`` / ``派息`` columns are per 10 shares (pre-tax).
        Fallback is Eastmoney ``stock_fhps_detail_em(symbol)`` (also per 10 shares).
        Only implemented plans with a valid ex-date are kept.
        """
        sym = normalize_symbol(symbol)
        params = {"symbol": sym, "indicator": "分红"}
        res = self._call(
            dataset="stock_dividends",
            function="stock_history_dividend_detail",
            params=params,
            fn=lambda: self.ak.stock_history_dividend_detail(symbol=sym, indicator="分红"),
            note="Sina per-symbol dividend/bonus history; amounts per 10 shares -> per share.",
        )
        calls: list[SourceCall] = [res.call]
        raws: list[RawFrame] = [res.raw] if res.raw is not None else []
        gaps: list[GapRecord] = []
        if res.call.status == "ok" and res.raw is not None:
            raw = res.raw.frame
            out = raw.select(
                pl.lit(sym).alias("symbol"),
                _date_col(raw, "除权除息日", "ex_date"),
                (
                    pl.col("派息").cast(pl.Float64, strict=False).fill_null(0.0) / 10.0
                ).alias("cash_dividend_per_share")
                if "派息" in raw.columns
                else pl.lit(0.0, dtype=pl.Float64).alias("cash_dividend_per_share"),
                (
                    pl.col("送股").cast(pl.Float64, strict=False).fill_null(0.0) / 10.0
                ).alias("bonus_shares_per_share")
                if "送股" in raw.columns
                else pl.lit(0.0, dtype=pl.Float64).alias("bonus_shares_per_share"),
                (
                    pl.col("转增").cast(pl.Float64, strict=False).fill_null(0.0) / 10.0
                ).alias("transfer_shares_per_share")
                if "转增" in raw.columns
                else pl.lit(0.0, dtype=pl.Float64).alias("transfer_shares_per_share"),
                _date_col(raw, "股权登记日", "record_date"),
                _date_col(raw, "红股上市日", "pay_date"),
                _str_col(raw, "进度", "plan_progress"),
                pl.lit("akshare:stock_history_dividend_detail").alias("source"),
            )
            out = out.filter(
                pl.col("ex_date").is_not_null()
                & pl.col("plan_progress").fill_null("").str.contains("实施")
            )
            # Keep only events with a non-zero corporate action.
            out = out.filter(
                (pl.col("cash_dividend_per_share") != 0)
                | (pl.col("bonus_shares_per_share") != 0)
                | (pl.col("transfer_shares_per_share") != 0)
            )
            standard = schemas.normalize_frame(
                out.unique(subset=["symbol", "ex_date"], keep="last"),
                schemas.SPECS["stock_dividends"],
            )
            return FetchResult(
                dataset="stock_dividends",
                standard=standard,
                raws=raws,
                calls=calls,
                gaps=gaps,
                complete=True,
            )
        if res.call.status == "empty":
            return FetchResult(
                dataset="stock_dividends",
                standard=schemas.empty_frame("stock_dividends"),
                raws=raws,
                calls=calls,
                complete=True,
            )

        # Sina failed -> Eastmoney fallback.
        em_params = {"symbol": sym}
        res_em = self._call(
            dataset="stock_dividends",
            function="stock_fhps_detail_em",
            params=em_params,
            fn=lambda: self.ak.stock_fhps_detail_em(symbol=sym),
            note="Fallback: Eastmoney dividend/bonus detail; amounts per 10 shares -> per share.",
        )
        calls.append(res_em.call)
        if res_em.raw is not None:
            raws.append(res_em.raw)
        if res_em.call.status == "ok" and res_em.raw is not None:
            raw = res_em.raw.frame

            def _col(name: str) -> pl.Expr:
                if name in raw.columns:
                    return pl.col(name).cast(pl.Float64, strict=False).fill_null(0.0) / 10.0
                return pl.lit(0.0, dtype=pl.Float64)

            out = raw.select(
                pl.lit(sym).alias("symbol"),
                _date_col(raw, "除权除息日", "ex_date"),
                _col("现金分红-现金分红比例").alias("cash_dividend_per_share"),
                _col("送转股份-送股比例").alias("bonus_shares_per_share"),
                _col("送转股份-转股比例").alias("transfer_shares_per_share"),
                _date_col(raw, "股权登记日", "record_date"),
                pl.lit(None, dtype=pl.Date).alias("pay_date"),
                _str_col(raw, "方案进度", "plan_progress"),
                pl.lit("akshare:stock_fhps_detail_em").alias("source"),
            )
            out = out.filter(
                pl.col("ex_date").is_not_null()
                & pl.col("plan_progress").fill_null("").str.contains("实施")
            ).filter(
                (pl.col("cash_dividend_per_share") != 0)
                | (pl.col("bonus_shares_per_share") != 0)
                | (pl.col("transfer_shares_per_share") != 0)
            )
            standard = schemas.normalize_frame(
                out.unique(subset=["symbol", "ex_date"], keep="last"),
                schemas.SPECS["stock_dividends"],
            )
            failed_prior = [c.function for c in calls[:-1] if c.status == "error"]
            gaps.append(
                GapRecord(
                    dataset="stock_dividends",
                    code="source_fallback",
                    message=(
                        f"Primary source(s) {failed_prior or 'earlier'} did not return data; "
                        f"stock_fhps_detail_em supplied dividend rows for {sym}."
                    ),
                )
            )
            return FetchResult(
                dataset="stock_dividends",
                standard=standard,
                raws=raws,
                calls=calls,
                gaps=gaps,
                complete=True,
            )
        if res_em.call.status == "empty":
            return FetchResult(
                dataset="stock_dividends",
                standard=schemas.empty_frame("stock_dividends"),
                raws=raws,
                calls=calls,
                complete=True,
            )
        gap = GapRecord(
            dataset="stock_dividends",
            code="all_sources_failed",
            message="; ".join(f"{c.function}: {c.error}" for c in calls if c.status == "error")[
                :500
            ],
        )
        return FetchResult(
            dataset="stock_dividends",
            standard=schemas.empty_frame("stock_dividends"),
            raws=raws,
            calls=calls,
            gaps=[gap],
            complete=False,
        )

    # ------------------------------------------------------------- ST status
    def get_st_status(self, symbols: list[str] | None = None) -> FetchResult:
        params = {"symbol": "简称变更"}
        res = self._call(
            dataset="st_status",
            function="stock_info_sz_change_name",
            params=params,
            fn=lambda: self.ak.stock_info_sz_change_name(symbol="简称变更"),
            note="SZSE short-name change table; ST detected from name prefixes.",
        )
        raws = [res.raw] if res.raw is not None else []
        gaps: list[GapRecord] = []
        if res.call.status == "error" or res.raw is None:
            return FetchResult(
                dataset="st_status",
                standard=schemas.empty_frame("st_status"),
                raws=raws,
                calls=[res.call],
                complete=res.call.status == "empty",
            )

        raw = res.raw.frame
        norm_symbols: set[str] | None = None
        if symbols:
            norm_symbols = {normalize_symbol(s) for s in symbols}
            outside_sz = sorted(s for s in norm_symbols if not s.startswith(("0", "3")))
            if outside_sz:
                gaps.append(
                    GapRecord(
                        dataset="st_status",
                        code="uncovered_symbols",
                        message=(
                            "No dated ST history is available from AKShare for non-Shenzhen "
                            f"symbols: {', '.join(outside_sz)}; returned as unavailable (no rows)."
                        ),
                    )
                )

        rows = raw.select(
            _to_date_expr("变更日期").alias("change_date"),
            pl.col("证券代码").cast(pl.String, strict=False).str.strip_chars().str.zfill(6).alias("symbol"),
            pl.col("变更后简称").cast(pl.String, strict=False).alias("name_after"),
        ).drop_nulls(["change_date", "symbol"]).to_dicts()

        # Deduplicate (symbol, date) keeping the last occurrence in source order.
        events_by_symbol: dict[str, dict[dt.date, str]] = {}
        for r in rows:
            sym = r["symbol"]
            if sym is None or not sym.isdigit() or not sym.startswith(("0", "3")):
                continue
            if norm_symbols is not None and sym not in norm_symbols:
                continue
            d = r["change_date"]
            if isinstance(d, dt.datetime):
                d = d.date()
            events_by_symbol.setdefault(sym, {})[d] = r["name_after"] or ""

        intervals: list[dict[str, Any]] = []
        for sym in sorted(events_by_symbol):
            events = sorted(events_by_symbol[sym].items())
            current: dict[str, Any] | None = None
            for i, (d, name) in enumerate(events):
                end = events[i + 1][0] if i + 1 < len(events) else None
                if is_st_name(name):
                    if current is not None and current["end_date"] == d:
                        current["end_date"] = end
                        current["st_name"] = name
                    else:
                        current = {
                            "symbol": sym,
                            "start_date": d,
                            "end_date": end,
                            "st_name": name,
                            "source": "akshare:stock_info_sz_change_name",
                        }
                        intervals.append(current)
                else:
                    current = None

        if intervals:
            standard = pl.DataFrame(
                intervals,
                schema={
                    "symbol": pl.String,
                    "start_date": pl.Date,
                    "end_date": pl.Date,
                    "st_name": pl.String,
                    "source": pl.String,
                },
            )
            standard = schemas.normalize_frame(standard, schemas.SPECS["st_status"])
        else:
            standard = schemas.empty_frame("st_status")
        return FetchResult(
            dataset="st_status",
            standard=standard,
            raws=raws,
            calls=[res.call],
            gaps=gaps,
            complete=True,
        )

    # ---------------------------------------------------------- suspensions
    def get_suspensions(
        self, symbols: list[str] | None = None, dates: list[str] | None = None
    ) -> FetchResult:
        norm_symbols = {normalize_symbol(s) for s in symbols} if symbols else None
        calls: list[SourceCall] = []
        raws: list[RawFrame] = []
        parts: list[pl.DataFrame] = []
        gaps: list[GapRecord] = []
        failed = False

        query_date = to_yyyymmdd(self._today())
        res = self._call(
            dataset="suspensions",
            function="stock_tfp_em",
            params={"date": query_date},
            fn=lambda: self.ak.stock_tfp_em(date=query_date),
            note="Observed: loose trailing-window result, one record per security (not point-in-time).",
        )
        calls.append(res.call)
        if res.call.status == "error":
            failed = True
        if res.raw is not None:
            raws.append(res.raw)
            raw = res.raw.frame
            part = raw.select(
                _symbol_col(raw, "代码"),
                _str_col(raw, "名称", "name"),
                _market_exchange_expr("所属市场").alias("exchange"),
                _str_col(raw, "所属市场", "market"),
                _date_col(raw, "停牌时间", "suspend_start"),
                _date_col(raw, "停牌截止时间", "suspend_end"),
                _date_col(raw, "预计复牌时间", "resume_date"),
                _str_col(raw, "停牌期限", "duration_label"),
                _str_col(raw, "停牌原因", "reason"),
                pl.lit("akshare:stock_tfp_em").alias("source"),
                pl.lit("best_effort_latest_per_security_not_pit_complete").alias("coverage_note"),
            ).drop_nulls("suspend_start")
            if norm_symbols is not None:
                part = part.filter(pl.col("symbol").is_in(sorted(norm_symbols)))
            if part.height:
                parts.append(part)

        baidu_dates = list(dates or [])
        if baidu_dates:
            for date_str in baidu_dates:
                res_b = self._call(
                    dataset="suspensions",
                    function="stock_calendar_suspend_baidu",
                    params={"date": date_str},
                    fn=lambda d=date_str: self.ak.stock_calendar_suspend_baidu(date=d),
                    note="Per-date suspension notice calendar (A-share rows only).",
                )
                calls.append(res_b.call)
                if res_b.call.status == "error":
                    failed = True
                    continue
                if res_b.raw is None:
                    continue
                raws.append(res_b.raw)
                raw_b = res_b.raw.frame
                if "交易所代码" not in raw_b.columns or "股票代码" not in raw_b.columns:
                    continue
                part_b = raw_b.select(
                    _symbol_col(raw_b, "股票代码"),
                    _str_col(raw_b, "股票简称", "name"),
                    _str_col(raw_b, "交易所代码", "exchange"),
                    _str_col(raw_b, "市场类型", "market"),
                    _date_col(raw_b, "停牌时间", "suspend_start"),
                    pl.lit(None, dtype=pl.Date).alias("suspend_end"),
                    _date_col(raw_b, "复牌时间", "resume_date"),
                    pl.lit(None, dtype=pl.String).alias("duration_label"),
                    _str_col(raw_b, "停牌事项说明", "reason"),
                    pl.lit("akshare:stock_calendar_suspend_baidu").alias("source"),
                    pl.lit("per_date_suspension_notice_baidu").alias("coverage_note"),
                ).filter(
                    pl.col("exchange").is_in(["SH", "SZ", "BJ"]).fill_null(False)
                    & pl.col("suspend_start").is_not_null()
                )
                if norm_symbols is not None:
                    part_b = part_b.filter(pl.col("symbol").is_in(sorted(norm_symbols)))
                if part_b.height:
                    parts.append(part_b)

        if parts:
            standard = pl.concat(parts, how="vertical")
            standard = schemas.normalize_frame(standard, schemas.SPECS["suspensions"])
        else:
            standard = schemas.empty_frame("suspensions")
        if failed:
            gaps.append(
                GapRecord(
                    dataset="suspensions",
                    code="fetch_incomplete",
                    message="One or more suspension endpoints failed; run `data sync --resume` to retry.",
                )
            )
        return FetchResult(
            dataset="suspensions",
            standard=standard,
            raws=raws,
            calls=calls,
            gaps=gaps,
            complete=not failed,
        )

    # --------------------------------------------------------- limit status
    def get_limit_status(
        self, dates: list[dt.date], symbols: list[str] | None = None
    ) -> FetchResult:
        norm_symbols = {normalize_symbol(s) for s in symbols} if symbols else None
        calls: list[SourceCall] = []
        raws: list[RawFrame] = []
        parts: list[pl.DataFrame] = []
        skipped_dates: list[str] = []
        failed = False

        for d in sorted(dates):
            d_str = to_yyyymmdd(d)
            for function in ("stock_zt_pool_em", "stock_zt_pool_dtgc_em"):
                limit_type = "up" if function == "stock_zt_pool_em" else "down"
                fn = getattr(self.ak, function)

                def run(f: Any = fn, ds: str = d_str) -> Any:
                    try:
                        return f(date=ds)
                    except ValueError as exc:
                        if "最近 30" in str(exc):
                            raise _NotRetainedError(str(exc)) from exc
                        raise

                res = self._call(
                    dataset="limit_status",
                    function=function,
                    params={"date": d_str},
                    fn=run,
                )
                if isinstance(res.error, _NotRetainedError):
                    calls.append(
                        SourceCall(
                            dataset="limit_status",
                            function=function,
                            params={"date": d_str},
                            fetched_at=res.call.fetched_at,
                            status="skipped",
                            rows=0,
                            latency_s=res.call.latency_s,
                            note=f"date outside retention window: {res.error}",
                        )
                    )
                    skipped_dates.append(d_str)
                    continue
                calls.append(res.call)
                if res.call.status == "error":
                    failed = True
                    continue
                if res.raw is None:
                    continue
                raws.append(res.raw)
                raw = res.raw.frame
                code_col = "代码" if "代码" in raw.columns else None
                if code_col is None:
                    continue
                streak_col = "连板数" if limit_type == "up" else "连续跌停"
                part = raw.select(
                    _symbol_col(raw, code_col),
                    _str_col(raw, "名称", "name"),
                    pl.lit(d, dtype=pl.Date).alias("trade_date"),
                    pl.lit(limit_type).alias("limit_type"),
                    _num_col(raw, "最新价", "close"),
                    _num_col(raw, "涨跌幅", "pct_chg_pct"),
                    _num_col(raw, "换手率", "turnover_rate_pct"),
                    _num_col(raw, "成交额", "amount"),
                    _num_col(raw, streak_col, "streak"),
                    pl.lit(f"akshare:{function}").alias("source"),
                )
                if norm_symbols is not None:
                    part = part.filter(pl.col("symbol").is_in(sorted(norm_symbols)))
                if part.height:
                    parts.append(part)

        if parts:
            standard = pl.concat(parts, how="vertical").unique(
                subset=["symbol", "trade_date", "limit_type"], keep="last"
            )
            standard = schemas.normalize_frame(standard, schemas.SPECS["limit_status"])
        else:
            standard = schemas.empty_frame("limit_status")

        gaps: list[GapRecord] = []
        if skipped_dates:
            gaps.append(
                GapRecord(
                    dataset="limit_status",
                    code="retention_window_skip",
                    message=(
                        "Dates skipped because Eastmoney reported them outside its retention "
                        f"window (最近30个交易日): {', '.join(sorted(set(skipped_dates))[:10])}."
                    ),
                )
            )
        if failed:
            gaps.append(
                GapRecord(
                    dataset="limit_status",
                    code="fetch_incomplete",
                    message="One or more limit pool calls failed; run `data sync --resume` to retry.",
                )
            )
        return FetchResult(
            dataset="limit_status",
            standard=standard,
            raws=raws,
            calls=calls,
            gaps=gaps,
            complete=not failed,
        )

    # -------------------------------------------- Phase 3.2 PIT reference data
    def _baostock_provider(self) -> Any:
        if not hasattr(self, "_baostock"):
            from quantlab.providers.baostock_provider import BaoStockProvider

            self._baostock = BaoStockProvider(retry=self.retry, limiter=self.limiter)
        return self._baostock

    def get_trading_status_history(
        self, symbol: str, start_date: dt.date, end_date: dt.date
    ) -> FetchResult:
        """ST + suspension intervals (BaoStock isST/tradestatus; SH+SZ only)."""
        return self._baostock_provider().get_trading_status_history(
            symbol, start_date, end_date
        )

    def get_industry_csrc(self, snapshot_date: dt.date) -> FetchResult:
        """CSRC industry snapshot for all SH/SZ stocks (BaoStock)."""
        return self._baostock_provider().get_industry_csrc(snapshot_date)

    def get_index_constituents_historical(
        self, index_symbol: str, as_of_date: dt.date
    ) -> FetchResult:
        """Historical HS300/CSI500 constituents (BaoStock; other indices gap)."""
        return self._baostock_provider().get_index_constituents(index_symbol, as_of_date)

    def get_share_capital(
        self,
        symbol: str,
        start_date: dt.date = dt.date(1990, 1, 1),
        end_date: dt.date | None = None,
    ) -> FetchResult:
        """Historical share capital events from cninfo p_stock2215 (万股 -> shares).

        Delisted symbols return zero records from the endpoint (observed via
        direct API probe: 000005/600290 records=[]); AKShare raises
        ``KeyError('公告日期')`` on the empty payload, which is treated as a
        valid empty result with a gap record (never as a clean zero change).
        """
        sym = normalize_symbol(symbol)
        end_d = end_date or self._today()
        params = {
            "symbol": sym,
            "start_date": start_date.strftime("%Y%m%d"),
            "end_date": end_d.strftime("%Y%m%d"),
        }

        def _fetch() -> Any:
            try:
                return self.ak.stock_share_change_cninfo(
                    symbol=sym,
                    start_date=params["start_date"],
                    end_date=params["end_date"],
                )
            except KeyError as exc:
                if "公告日期" in str(exc):
                    return pl.DataFrame()
                raise

        res = self._call(
            dataset="share_capital",
            function="stock_share_change_cninfo",
            params=params,
            fn=_fetch,
            note="cninfo p_stock2215; 总股本/已流通股份 are in 万股 -> multiplied by 10000",
        )
        raws = [res.raw] if res.raw is not None else []
        if res.raw is None:
            gaps: list[GapRecord] = []
            if res.call.status == "empty":
                gaps.append(
                    GapRecord(
                        dataset="share_capital",
                        code="no_share_change_records",
                        message=(
                            f"cninfo p_stock2215 returned no share-change records for {sym} "
                            f"({start_date}..{end_d}); typically a delisted symbol (active "
                            "symbols have periodic-report records). Total shares for such "
                            "symbols are unavailable from cninfo (estimated fallback is "
                            "stored with is_estimated=true where derivable)."
                        ),
                    )
                )
            return FetchResult(
                dataset="share_capital",
                standard=schemas.empty_frame("share_capital"),
                raws=raws,
                calls=[res.call],
                gaps=gaps,
                complete=res.call.status != "error",
            )
        raw = res.raw.frame
        retrieved = self._now()
        rows: list[dict[str, Any]] = []
        for rec in raw.to_dicts():
            eff = rec.get("变动日期")
            ann = rec.get("公告日期")
            eff_d = eff if isinstance(eff, dt.date) else None
            ann_d = ann if isinstance(ann, dt.date) else None
            if eff_d is None:
                continue
            total_wan = rec.get("总股本")
            float_wan = rec.get("已流通股份")
            total = float(total_wan) * 10_000.0 if total_wan is not None else None
            flt = float(float_wan) * 10_000.0 if float_wan is not None else None
            if (total is None or total <= 0) and (flt is None or flt <= 0):
                continue
            avail = max(eff_d, ann_d) if ann_d is not None else eff_d
            rows.append(
                {
                    "symbol": sym,
                    "effective_date": eff_d,
                    "announcement_date": ann_d,
                    "available_date": avail,
                    "total_shares": total,
                    "float_shares": flt,
                    "free_float_shares": None,
                    "change_reason": str(rec.get("变动原因") or ""),
                    "source": "akshare:stock_share_change_cninfo",
                    "retrieved_at": retrieved,
                    "is_estimated": False,
                }
            )
        standard = schemas.normalize_frame(
            pl.DataFrame(rows, schema=schemas.SPECS["share_capital"].schema)
            if rows
            else schemas.empty_frame("share_capital"),
            schemas.SPECS["share_capital"],
        )
        return FetchResult(
            dataset="share_capital",
            standard=standard,
            raws=raws,
            calls=[res.call],
            complete=True,
        )

    def get_baidu_market_cap(self, symbol: str) -> FetchResult:
        """Sparse historical total market cap (亿元) from Baidu valuation.

        Returned as raw payload only; callers may derive *estimated* total
        shares (is_estimated=true) for symbols with no cninfo history.
        """
        sym = normalize_symbol(symbol)
        params = {"symbol": sym, "indicator": "总市值", "period": "全部"}
        res = self._call(
            dataset="share_capital",
            function="stock_zh_valuation_baidu",
            params=params,
            fn=lambda: self.ak.stock_zh_valuation_baidu(
                symbol=sym, indicator="总市值", period="全部"
            ),
            note="Baidu total market cap, units 亿元, sparse semi-monthly samples",
        )
        raws = [res.raw] if res.raw is not None else []
        return FetchResult(
            dataset="share_capital",
            standard=schemas.empty_frame("share_capital"),
            raws=raws,
            calls=[res.call],
            complete=res.call.status != "error",
        )

    def get_industry_sw(self) -> FetchResult:
        """Shenwan 2021 industry classification change history (single call)."""
        params: dict[str, Any] = {}
        res = self._call(
            dataset="industry_sw",
            function="stock_industry_clf_hist_sw",
            params=params,
            fn=lambda: self.ak.stock_industry_clf_hist_sw(),
            note="SW 2021 StockClassifyUse_stock.xls; symbol, 计入日期, 行业代码, 更新日期",
        )
        raws = [res.raw] if res.raw is not None else []
        if res.raw is None:
            return FetchResult(
                dataset="industry_sw",
                standard=schemas.empty_frame("industry_sw"),
                raws=raws,
                calls=[res.call],
                complete=res.call.status != "error",
            )
        raw = res.raw.frame
        retrieved = self._now()
        rows: list[dict[str, Any]] = []
        for rec in raw.to_dicts():
            sym_raw = rec.get("symbol")
            eff = rec.get("start_date")
            code = rec.get("industry_code")
            eff_d = eff if isinstance(eff, dt.date) else None
            if not sym_raw or eff_d is None or not code:
                continue
            sym = str(sym_raw).strip()
            if not (sym.isdigit() and len(sym) == 6):
                continue
            rows.append(
                {
                    "symbol": sym,
                    "effective_date": eff_d,
                    "available_date": eff_d,
                    "industry_code": str(code).strip(),
                    "industry_name": None,
                    "standard": "SW2021",
                    "source": "akshare:stock_industry_clf_hist_sw",
                    "retrieved_at": retrieved,
                }
            )
        standard = schemas.normalize_frame(
            pl.DataFrame(rows, schema=schemas.SPECS["industry_sw"].schema)
            if rows
            else schemas.empty_frame("industry_sw"),
            schemas.SPECS["industry_sw"],
        )
        return FetchResult(
            dataset="industry_sw",
            standard=standard,
            raws=raws,
            calls=[res.call],
            complete=True,
        )

    def get_name_changes(self) -> FetchResult:
        """SZSE short-name change history (SH dated name history unavailable)."""
        params = {"symbol": "简称变更"}
        res = self._call(
            dataset="name_changes",
            function="stock_info_sz_change_name",
            params=params,
            fn=lambda: self.ak.stock_info_sz_change_name(symbol="简称变更"),
            note="SZSE short-name changes; SH dated name changes unavailable (gap)",
        )
        raws = [res.raw] if res.raw is not None else []
        if res.raw is None:
            return FetchResult(
                dataset="name_changes",
                standard=schemas.empty_frame("name_changes"),
                raws=raws,
                calls=[res.call],
                complete=res.call.status != "error",
            )
        raw = res.raw.frame
        retrieved = self._now()
        rows: list[dict[str, Any]] = []
        for rec in raw.to_dicts():
            d = rec.get("变更日期")
            d_val = d if isinstance(d, dt.date) else None
            sym_raw = rec.get("证券代码")
            if d_val is None or not sym_raw:
                continue
            rows.append(
                {
                    "symbol": normalize_symbol(str(sym_raw)),
                    "change_date": d_val,
                    "name_before": str(rec.get("变更前简称") or ""),
                    "name_after": str(rec.get("变更后简称") or ""),
                    "source": "akshare:stock_info_sz_change_name",
                    "retrieved_at": retrieved,
                }
            )
        standard = schemas.normalize_frame(
            pl.DataFrame(rows, schema=schemas.SPECS["name_changes"].schema)
            if rows
            else schemas.empty_frame("name_changes"),
            schemas.SPECS["name_changes"],
        )
        return FetchResult(
            dataset="name_changes",
            standard=standard,
            raws=raws,
            calls=[res.call],
            complete=True,
        )

    def get_index_constituents_snapshot(self, index_symbol: str) -> FetchResult:
        """Current-only CSIndex constituents snapshot (is_point_in_time=false)."""
        idx = normalize_symbol(index_symbol)
        params = {"symbol": idx}
        res = self._call(
            dataset="index_constituents",
            function="index_stock_cons_csindex",
            params=params,
            fn=lambda: self.ak.index_stock_cons_csindex(symbol=idx),
            note="current snapshot only (not historical); stored with is_point_in_time=false",
        )
        raws = [res.raw] if res.raw is not None else []
        if res.raw is None:
            return FetchResult(
                dataset="index_constituents",
                standard=schemas.empty_frame("index_constituents"),
                raws=raws,
                calls=[res.call],
                complete=res.call.status != "error",
            )
        raw = res.raw.frame
        retrieved = self._now()
        as_of = self._today()
        if "日期" in raw.columns:
            vals = [v for v in raw["日期"].to_list() if isinstance(v, dt.date)]
            if vals:
                as_of = max(vals)
        code_col = "成分券代码" if "成分券代码" in raw.columns else None
        rows: list[dict[str, Any]] = []
        if code_col:
            for c in raw[code_col].to_list():
                if c is None:
                    continue
                s = str(c).strip()
                if not (s.isdigit() and len(s) == 6):
                    continue
                rows.append(
                    {
                        "index_symbol": idx,
                        "date": as_of,
                        "symbol": s,
                        "is_point_in_time": False,
                        "source": "akshare:index_stock_cons_csindex",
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
            calls=[res.call],
            complete=True,
        )


def _ordered(start: dt.date, end: dt.date) -> tuple[dt.date, dt.date]:
    if start > end:
        raise ValueError(f"start_date {start} is after end_date {end}")
    return start, end


def create_provider(
    name: str = "akshare",
    *,
    retry: RetryConfig | None = None,
    limiter: RateLimiter | None = None,
) -> DataProvider:
    if name == "akshare":
        return AKShareProvider(retry=retry, limiter=limiter)
    raise ProviderError(f"unknown provider {name!r}; available: akshare")
