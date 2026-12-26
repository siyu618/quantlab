"""Build Phase 3.2 point-in-time reference datasets into the versioned warehouse.

Subcommands (all resumable; progress/status in
``<artifacts>/research/phase3_2/data_build/status.json``):

* ``float-shares``   — extract daily 流通股本 from already-stored Sina raw stock
  bar payloads (``outstanding_share`` field; no network, no re-fetch);
* ``share-capital``   — cninfo p_stock2215 share-change history per symbol
  (active SH/SZ/BJ listings; delisted symbols return no records → recorded gap);
* ``share-estimates`` — Baidu total market cap implied total shares (explicitly
  ``is_estimated=true``) for symbols with no cninfo history, plus an accuracy
  validation against cninfo on a sample of active symbols;
* ``status``          — BaoStock daily ``isST`` / ``tradestatus`` intervals
  (ST + suspension history, SH+SZ);
* ``industry-sw`` / ``name-changes`` — AKShare single-call reference tables;
* ``industry-csrc``   — BaoStock CSRC industry quarterly snapshots;
* ``constituents``    — BaoStock month-end HS300/CSI500 constituents + current
  CSI1000/CSI2000 snapshots (not point-in-time, flagged);
* ``index-bars``      — CSI 2000 932000 daily bars via CSIndex;
* ``all``             — everything in dependency order.

Never modifies existing datasets: only adds rows via the standard
``DataStore.save_fetch_result`` path (raw payloads, provenance, gaps, versions).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import multiprocessing as mp
import time
from pathlib import Path
from typing import Any

import polars as pl

from quantlab import schemas
from quantlab.config import Settings
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.providers.base import FetchResult, SourceCall
from quantlab.providers.call import RateLimiter, RetryConfig
from quantlab.storage.store import DataStore, partition_key_for
from quantlab.timeutil import now_iso

DATA_DIR = Path("/Users/zhiyutian/quantlab/data")
ARTIFACTS_DIR = Path("/Users/zhiyutian/quantlab/artifacts")
OUT_DIR = ARTIFACTS_DIR / "research" / "phase3_2" / "data_build"
STATUS_PATH = OUT_DIR / "status.json"
CHECKPOINT_DIR = OUT_DIR / "checkpoints"


def _settings() -> Settings:
    return Settings(data_dir=DATA_DIR, artifacts_dir=ARTIFACTS_DIR)


def _store() -> DataStore:
    return DataStore(_settings())


def _write_status(payload: dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATUS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
    tmp.replace(STATUS_PATH)


def _load_done(name: str) -> set[str]:
    path = CHECKPOINT_DIR / f"{name}.jsonl"
    done: set[str] = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    done.add(str(json.loads(line)["key"]))
                except Exception:
                    continue
    return done


def _append_done(name: str, key: str, *, rows: int = 0, note: str = "") -> None:
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    path = CHECKPOINT_DIR / f"{name}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps({"key": key, "rows": rows, "note": note, "at": now_iso()}, ensure_ascii=False)
            + "\n"
        )


def _universe_symbols(store: DataStore) -> list[str]:
    stock_list = store.read_dataset("stock_list")
    delistings = store.read_dataset("delistings")
    syms = set(stock_list["symbol"].to_list()) | set(delistings["symbol"].to_list())
    return sorted(s for s in syms if s)


def _bars_symbols(store: DataStore) -> list[str]:
    return sorted(
        p.stem.split("=", 1)[-1]
        for p in store.dataset_files("stock_bars")
    )


def _trade_dates(store: DataStore, start: dt.date, end: dt.date) -> list[dt.date]:
    cal = store.read_dataset("trade_calendar", start=start, end=end)
    return sorted(d for d in cal["trade_date"].to_list() if d is not None)


# ---------------------------------------------------------------- workers
def _share_worker(sym: str) -> tuple[str, FetchResult]:
    _configure_direct_http()
    from quantlab.providers.akshare_provider import AKShareProvider

    provider = AKShareProvider(retry=RetryConfig(max_attempts=1, base_delay=0.5))
    try:
        return sym, _hard_timeout(lambda: provider.get_share_capital(sym), 90, f"share_capital:{sym}")
    except Exception as exc:  # noqa: BLE001
        return sym, _error_result("share_capital", "stock_share_change_cninfo", sym, exc)


def _error_result(dataset: str, function: str, sym: str, exc: BaseException) -> FetchResult:
    return FetchResult(
        dataset=dataset,
        standard=schemas.empty_frame(dataset),
        raws=[],
        calls=[
            SourceCall(
                dataset=dataset,
                function=function,
                params={"symbol": sym},
                fetched_at=now_iso(),
                status="error",
                error_type=type(exc).__name__,
                error_message=str(exc)[:500],
            )
        ],
        complete=False,
        provider_name="akshare",
        provider_id="akshare",
    )


def _configure_direct_http(timeout: tuple[float, float] = (8, 25)) -> None:
    """Force direct (no system/env proxy) requests with finite timeouts.

    On macOS ``requests`` reads the system HTTP proxy via ``urllib`` even after
    env proxy vars are removed, and AKShare's ``proxies={}`` does not override
    it; TLS handshakes through that proxy can stall indefinitely. Disabling
    ``trust_env`` and setting explicit timeouts makes every call bounded.
    """
    import os

    for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(_k, None)
    try:
        from akshare.utils.context import config as ak_config

        ak_config.set_timeout(timeout)
        ak_config.set_proxies({"http": None, "https": None, "http_proxy": None, "https_proxy": None})
    except Exception:
        pass
    try:
        import requests

        if not getattr(requests.Session.request, "_ql_no_trust_env", False):
            _orig_request = requests.Session.request

            def _request(self, method, url, **kwargs):  # type: ignore[no-untyped-def]
                self.trust_env = False
                kwargs.setdefault("timeout", timeout)
                if kwargs.get("proxies") is None:
                    kwargs["proxies"] = {"http": None, "https": None}
                return _orig_request(self, method, url, **kwargs)

            _request._ql_no_trust_env = True  # type: ignore[attr-defined]
            requests.Session.request = _request  # type: ignore[method-assign]
    except Exception:
        pass


def _hard_timeout(fn, seconds: int, label: str):
    """Run ``fn`` with a SIGALRM hard ceiling so one stalled socket cannot block the pool."""
    import signal

    def _handler(signum, frame):  # type: ignore[no-untyped-def]
        raise TimeoutError(f"{label} exceeded {seconds}s hard timeout")

    old = signal.signal(signal.SIGALRM, _handler)
    signal.alarm(seconds)
    try:
        return fn()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


_STATUS_RANGE = (dt.date(2015, 1, 1), dt.date(2026, 12, 31))
_BS_worker_provider: Any = None


def _status_worker(sym: str) -> tuple[str, FetchResult]:
    global _BS_worker_provider
    if _BS_worker_provider is None:
        from quantlab.providers.baostock_provider import BaoStockProvider

        _BS_worker_provider = BaoStockProvider()
    try:
        return sym, _hard_timeout(
            lambda: _BS_worker_provider.get_trading_status_history(sym, *_STATUS_RANGE),
            120,
            f"status:{sym}",
        )
    except Exception as exc:  # noqa: BLE001
        return sym, _error_result("trading_status_history", "query_stock_tradestatus", sym, exc)


def _baidu_worker(sym: str) -> tuple[str, FetchResult]:
    _configure_direct_http()
    from quantlab.providers.akshare_provider import AKShareProvider

    provider = AKShareProvider(retry=RetryConfig(max_attempts=2, base_delay=1.0))
    try:
        return sym, _hard_timeout(lambda: provider.get_baidu_market_cap(sym), 60, f"baidu:{sym}")
    except Exception as exc:  # noqa: BLE001
        return sym, _error_result("share_capital", "stock_zh_valuation_baidu", sym, exc)


def _run_pool(worker, symbols: list[str], *, processes: int):
    """Yield ``(symbol, FetchResult)`` as workers finish (incremental checkpointing)."""
    ctx = mp.get_context("spawn")
    with ctx.Pool(processes=max(1, processes)) as pool:
        yield from pool.imap_unordered(worker, symbols, chunksize=1)


# ----------------------------------------------------------- float shares
def build_float_shares(store: DataStore, *, force: bool = False, limit: int | None = None) -> dict[str, Any]:
    """Extract outstanding_share (daily 流通股本) from raw Sina bar payloads."""
    raw_root = store.raw_dir / "akshare" / "stock_bars"
    symbol_dirs = sorted(raw_root.glob("symbol=*"))
    done = set() if force else _load_done("float_shares")
    if force:
        (CHECKPOINT_DIR / "float_shares.jsonl").unlink(missing_ok=True)
    todo = [p for p in symbol_dirs if p.name.split("=", 1)[-1] not in done]
    if limit:
        todo = todo[:limit]
    provider_id = "akshare:stored_raw_payload"
    t0 = time.perf_counter()
    n_rows = 0
    failures: list[str] = []
    for idx, sdir in enumerate(todo):
        sym = sdir.name.split("=", 1)[-1]
        pkey = partition_key_for("float_shares_daily", symbol=sym)
        files = sorted(sdir.glob("*.parquet"), key=lambda p: p.stat().st_mtime)
        if not files:
            _append_done("float_shares", sym, note="no raw files")
            continue
        frames = []
        for f in files:
            try:
                df = pl.read_parquet(f)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{sym}:{f.name}:{exc}")
                continue
            if "outstanding_share" not in df.columns or "date" not in df.columns:
                continue
            frames.append(
                df.select(
                    pl.col("date").cast(pl.Date),
                    pl.col("outstanding_share").cast(pl.Float64),
                )
            )
        if not frames:
            _append_done("float_shares", sym, note="no outstanding_share column")
            continue
        merged = (
            pl.concat(frames, how="vertical")
            .drop_nulls(["date", "outstanding_share"])
            .filter(pl.col("outstanding_share") > 0)
            .unique(subset=["date"], keep="last")
            .sort("date")
        )
        retrieved = now_iso()
        standard = merged.select(
            pl.lit(sym).alias("symbol"),
            pl.col("date"),
            pl.col("outstanding_share").alias("float_shares"),
            pl.lit("akshare:stock_zh_a_hist_sina:outstanding_share").alias("source"),
            pl.lit(retrieved).alias("retrieved_at"),
        )
        result = FetchResult(
            dataset="float_shares_daily",
            standard=standard,
            raws=[],
            calls=[
                SourceCall(
                    dataset="float_shares_daily",
                    function="stock_zh_a_hist_sina:outstanding_share",
                    params={"symbol": sym, "source": "stored_raw_payload"},
                    fetched_at=retrieved,
                    status="ok" if standard.height else "empty",
                    rows=standard.height,
                    note="extracted from stored raw Sina stock bar payloads (field outstanding_share)",
                )
            ],
            complete=True,
            provider_name="akshare",
            provider_id=provider_id,
        )
        stats = store.save_fetch_result(
            result,
            run_id="build_phase32_float_shares",
            provider_id=provider_id,
            partition_key=pkey,
            provider_name="akshare",
        )
        n_rows += int(stats.get("rows_after") or 0)
        _append_done("float_shares", sym, rows=standard.height)
        if idx % 200 == 0:
            _write_status(
                {
                    "task": "float_shares",
                    "status": "running",
                    "done": len(done) + idx + 1,
                    "total": len(symbol_dirs),
                    "elapsed_s": round(time.perf_counter() - t0, 1),
                    "updated_at": now_iso(),
                }
            )
    summary = {
        "task": "float_shares",
        "status": "completed",
        "processed": len(todo),
        "rows_written": n_rows,
        "failures": failures[:20],
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "updated_at": now_iso(),
    }
    _write_status(summary)
    return summary


# ----------------------------------------------------------- share capital
def build_share_capital(
    store: DataStore, *, processes: int = 4, force: bool = False, limit: int | None = None
) -> dict[str, Any]:
    symbols = _universe_symbols(store)
    done = set() if force else _load_done("share_capital")
    for sym in symbols:
        if store.db.get_dataset_file("share_capital", f"symbol={sym}"):
            done.add(sym)
    todo = [s for s in symbols if s not in done]
    if limit:
        todo = todo[:limit]
    t0 = time.perf_counter()
    ok = empty = failed = 0
    failures: list[str] = []
    _write_status(
        {"task": "share_capital", "status": "running", "done": len(done), "total": len(symbols),
         "updated_at": now_iso()}
    )
    for idx, (sym, res) in enumerate(_run_pool(_share_worker, todo, processes=processes)):
        provider_id = res.provider_id or "akshare"
        try:
            pkey = partition_key_for("share_capital", symbol=sym)
            store.save_fetch_result(
                res,
                run_id="build_phase32_share_capital",
                provider_id=provider_id,
                partition_key=pkey,
                provider_name="akshare",
            )
            if res.standard.height:
                ok += 1
            else:
                empty += 1
            _append_done("share_capital", sym, rows=res.standard.height)
            if not res.complete:
                failures.append(sym)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            failures.append(f"{sym}: {exc}")
        if idx % 50 == 0:
            _write_status(
                {
                    "task": "share_capital",
                    "status": "running",
                    "done": len(done) + idx + 1,
                    "total": len(symbols),
                    "ok": ok,
                    "empty": empty,
                    "failed": failed,
                    "elapsed_s": round(time.perf_counter() - t0, 1),
                    "eta_s": round((time.perf_counter() - t0) / max(idx + 1, 1) * (len(todo) - idx - 1), 1),
                    "updated_at": now_iso(),
                }
            )
    summary = {
        "task": "share_capital",
        "status": "completed",
        "processed": len(todo),
        "ok_symbols": ok,
        "empty_symbols": empty,
        "failed_symbols": failed,
        "failures": failures[:30],
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "updated_at": now_iso(),
    }
    _write_status(summary)
    return summary


# ---------------------------------------------------- estimated share capital
def _load_close_series(store: DataStore, sym: str) -> tuple[list[dt.date], list[float]]:
    bars = store.read_dataset("stock_bars", symbols=[sym])
    if bars.height == 0:
        return [], []
    frame = (
        bars.select(pl.col("date").cast(pl.Date), pl.col("close").cast(pl.Float64))
        .drop_nulls()
        .filter(pl.col("close") > 0)
        .unique(subset=["date"], keep="last")
        .sort("date")
    )
    return frame["date"].to_list(), frame["close"].to_list()


def _implied_shares_rows(
    sym: str, raw: pl.DataFrame, dates: list[dt.date], closes: list[float]
) -> list[dict[str, Any]]:
    import bisect

    if not dates or raw.height == 0:
        return []
    out: list[dict[str, Any]] = []
    retrieved = now_iso()
    date_col = "date" if "date" in raw.columns else raw.columns[0]
    val_col = "value" if "value" in raw.columns else raw.columns[-1]
    for rec in raw.to_dicts():
        d = rec.get(date_col)
        v = rec.get(val_col)
        if isinstance(d, dt.datetime):
            d = d.date()
        if not isinstance(d, dt.date) or v is None:
            continue
        try:
            mv = float(v) * 1e8  # 亿元 -> CNY
        except (TypeError, ValueError):
            continue
        if mv <= 0:
            continue
        pos = bisect.bisect_right(dates, d) - 1
        if pos < 0 or (d - dates[pos]).days > 10:
            continue
        close = closes[pos]
        if close <= 0:
            continue
        shares = mv / close
        if shares <= 0:
            continue
        out.append(
            {
                "symbol": sym,
                "effective_date": d,
                "announcement_date": None,
                "available_date": d,
                "total_shares": float(shares),
                "float_shares": None,
                "free_float_shares": None,
                "change_reason": "implied_from_baidu_total_mcap",
                "source": "baidu_valuation_implied",
                "retrieved_at": retrieved,
                "is_estimated": True,
            }
        )
    return out


def build_share_estimates(
    store: DataStore, *, processes: int = 4, force: bool = False, validate: bool = True
) -> dict[str, Any]:
    """Estimated total shares for symbols without cninfo records + validation.

    Only symbols with at least one stock bar in the 2015-01-01..2025-12-31
    research window are considered (older names delisted before the window
    cannot enter any ranking).  Empty cninfo partitions (rows=0, delisted names)
    are NOT counted as having cninfo history; they fall back to Baidu-implied
    estimated shares (``is_estimated=true``).
    """
    bars_files = store.db.list_dataset_files("stock_bars")
    research_bars: set[str] = set()
    for r in bars_files:
        sym = r["partition_key"].split("=", 1)[-1]
        mx = str(r.get("max_date") or "")
        mn = str(r.get("min_date") or "")
        if mx >= "2015-01-01" and mn <= "2025-12-31":
            research_bars.add(sym)
    sc_rows = store.db.list_dataset_files("share_capital")
    has_cninfo = {
        r["partition_key"].split("=", 1)[-1]
        for r in sc_rows
        if "cninfo" in str(r.get("source_function") or "") and int(r.get("rows") or 0) > 0
    }
    existing_est = {
        r["partition_key"].split("=", 1)[-1]
        for r in sc_rows
        if "baidu" in str(r.get("source_function") or "") and int(r.get("rows") or 0) > 0
    }
    missing = sorted(s for s in research_bars if s not in has_cninfo)
    todo = [s for s in missing if force or s not in existing_est]
    t0 = time.perf_counter()
    _write_status(
        {"task": "share_estimates", "status": "running", "missing_cninfo": len(missing),
         "todo": len(todo), "updated_at": now_iso()}
    )
    written = 0
    est_symbols = 0
    failures: list[str] = []
    for idx, (sym, res) in enumerate(_run_pool(_baidu_worker, todo, processes=processes)):
        if not res.raws:
            _append_done("share_estimates", sym, note="no baidu rows")
            continue
        dates, closes = _load_close_series(store, sym)
        rows = _implied_shares_rows(sym, res.raws[0].frame, dates, closes)
        if not rows:
            _append_done("share_estimates", sym, note="no usable implied rows")
            continue
        standard = schemas.normalize_frame(
            pl.DataFrame(rows, schema=schemas.SPECS["share_capital"].schema),
            schemas.SPECS["share_capital"],
        )
        result = FetchResult(
            dataset="share_capital",
            standard=standard,
            raws=res.raws,
            calls=res.calls,
            gaps=res.gaps,
            complete=True,
            provider_name="akshare",
            provider_id=res.provider_id,
        )
        try:
            store.save_fetch_result(
                result,
                run_id="build_phase32_share_estimates",
                provider_id=res.provider_id or "akshare",
                partition_key=partition_key_for("share_capital", symbol=sym),
                provider_name="akshare",
            )
            written += len(rows)
            est_symbols += 1
            _append_done("share_estimates", sym, rows=len(rows))
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{sym}: {exc}")
        if idx % 50 == 0:
            _write_status(
                {"task": "share_estimates", "status": "running", "done": idx + 1,
                 "total": len(todo), "written_rows": written,
                 "elapsed_s": round(time.perf_counter() - t0, 1), "updated_at": now_iso()}
            )
    validation: dict[str, Any] = {}
    if validate:
        validation = _validate_share_estimates(store)
    summary = {
        "task": "share_estimates",
        "status": "completed",
        "missing_cninfo_symbols": len(missing),
        "processed": len(todo),
        "estimated_symbols": est_symbols,
        "estimated_rows": written,
        "failures": failures[:20],
        "validation": validation,
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "updated_at": now_iso(),
    }
    _write_status(summary)
    return summary


def _validate_share_estimates(store: DataStore, sample_n: int = 40) -> dict[str, Any]:
    """Compare Baidu-implied shares with cninfo total shares on active symbols."""
    files = store.db.list_dataset_files("share_capital")
    active = []
    for r in files:
        if "cninfo" not in str(r.get("source_function") or ""):
            continue
        sym = r["partition_key"].split("=", 1)[-1]
        active.append(sym)
    # deterministic sample spread over sorted symbols
    step = max(1, len(active) // sample_n)
    sample = active[::step][:sample_n]
    errs: list[float] = []
    detail: list[dict[str, Any]] = []
    for sym in sample:
        res = _baidu_worker(sym)[1]
        if not res.raws:
            continue
        dates, closes = _load_close_series(store, sym)
        implied = _implied_shares_rows(sym, res.raws[0].frame, dates, closes)
        if len(implied) < 5:
            continue
        frame = store.read_dataset("share_capital", symbols=[sym])
        cn = frame.filter(
            (pl.col("source") == "akshare:stock_share_change_cninfo")
            & pl.col("total_shares").is_not_null()
            & (pl.col("total_shares") > 0)
            & (pl.col("available_date").is_not_null())
        )
        if cn.height == 0:
            continue
        # for each implied point, compare with latest cninfo available date <= point date
        signed = []
        cn_dates = cn["available_date"].to_list()
        cn_tot = cn["total_shares"].to_list()
        order = sorted(range(len(cn_dates)), key=lambda i: cn_dates[i])
        cn_dates_s = [cn_dates[i] for i in order]
        cn_tot_s = [cn_tot[i] for i in order]
        import bisect

        for row in implied[:: max(1, len(implied) // 20)]:
            d = row["effective_date"]
            pos = bisect.bisect_right(cn_dates_s, d) - 1
            if pos < 0 or cn_tot_s[pos] is None:
                continue
            ratio = row["total_shares"] / float(cn_tot_s[pos])
            if ratio > 0:
                signed.append(ratio - 1.0)
        if signed:
            errs.extend(signed)
            detail.append(
                {
                    "symbol": sym,
                    "n": len(signed),
                    "median_abs_err": round(float(sorted(abs(x) for x in signed)[len(signed) // 2]), 4),
                }
            )
    if not errs:
        return {"n_obs": 0}
    abs_err = sorted(abs(x) for x in errs)
    errs_sorted = sorted(errs)
    return {
        "n_symbols": len(detail),
        "n_obs": len(errs),
        "median_error": round(errs_sorted[len(errs_sorted) // 2], 4),
        "median_abs_error": round(abs_err[len(abs_err) // 2], 4),
        "p90_abs_error": round(abs_err[int(0.9 * (len(abs_err) - 1))], 4),
        "within_10pct_share": round(sum(1 for x in abs_err if x <= 0.10) / len(abs_err), 4),
        "within_25pct_share": round(sum(1 for x in abs_err if x <= 0.25) / len(abs_err), 4),
        "sample": detail[:10],
    }


# ---------------------------------------------------------- BaoStock status
def build_status(
    store: DataStore, *, processes: int = 4, force: bool = False, limit: int | None = None
) -> dict[str, Any]:
    symbols = _bars_symbols(store)
    done = set() if force else _load_done("status")
    for sym in symbols:
        if store.db.get_dataset_file("trading_status_history", f"symbol={sym}"):
            done.add(sym)
    todo = [s for s in symbols if s not in done]
    if limit:
        todo = todo[:limit]
    t0 = time.perf_counter()
    ok = empty = failed = 0
    failures: list[str] = []
    _write_status({"task": "status", "status": "running", "done": len(done), "total": len(symbols),
                   "updated_at": now_iso()})
    for idx, (sym, res) in enumerate(_run_pool(_status_worker, todo, processes=processes)):
        try:
            store.save_fetch_result(
                res,
                run_id="build_phase32_status",
                provider_id=res.provider_id or "baostock",
                partition_key=partition_key_for("trading_status_history", symbol=sym),
                provider_name=res.provider_name or "baostock",
            )
            if res.standard.height:
                ok += 1
            else:
                empty += 1
            _append_done("status", sym, rows=res.standard.height)
            if not res.complete:
                failures.append(sym)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            failures.append(f"{sym}: {exc}")
            _append_done("status", sym, note=f"failed:{exc}")
        if idx % 100 == 0:
            _write_status(
                {
                    "task": "status",
                    "status": "running",
                    "done": len(done) + idx + 1,
                    "total": len(symbols),
                    "with_events": ok,
                    "no_events": empty,
                    "failed": failed,
                    "elapsed_s": round(time.perf_counter() - t0, 1),
                    "eta_s": round((time.perf_counter() - t0) / max(idx + 1, 1) * (len(todo) - idx - 1), 1),
                    "updated_at": now_iso(),
                }
            )
    summary = {
        "task": "status",
        "status": "completed",
        "processed": len(todo),
        "with_events": ok,
        "no_events": empty,
        "failed": failed,
        "failures": failures[:30],
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "updated_at": now_iso(),
    }
    _write_status(summary)
    return summary


# ------------------------------------------------------ sync-based datasets
def _run_sync(store: DataStore, options: SyncOptions) -> dict[str, Any]:
    from quantlab.providers.akshare_provider import AKShareProvider

    provider = AKShareProvider(limiter=RateLimiter(min_interval_s=0.2))
    return run_sync(store, provider, options)


def build_sync_dataset(dataset: str, **kwargs: Any) -> dict[str, Any]:
    store = _store()
    t0 = time.perf_counter()
    opts = SyncOptions(datasets=[dataset], **kwargs)
    summary = _run_sync(store, opts)
    out = {
        "task": dataset,
        "status": summary.get("status"),
        "run_id": summary.get("run_id"),
        "data_version": summary.get("data_version"),
        "tasks_total": summary.get("tasks_total"),
        "counts": summary.get("counts"),
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "updated_at": now_iso(),
    }
    _write_status(out)
    return out


def _quarter_end_trade_dates(store: DataStore, start: dt.date, end: dt.date) -> list[dt.date]:
    dates = _trade_dates(store, start, end)
    out: list[dt.date] = []
    by_ym: dict[tuple[int, int], dt.date] = {}
    for d in dates:
        by_ym[(d.year, d.month)] = d
    for (y, m), d in sorted(by_ym.items()):
        if m in (3, 6, 9, 12) or (y, m) in ((start.year, start.month), (end.year, end.month)):
            out.append(d)
    return sorted(set(out))


def _month_end_dates(store: DataStore, start: dt.date, end: dt.date) -> list[dt.date]:
    dates = _trade_dates(store, start, end)
    by_ym: dict[tuple[int, int], dt.date] = {}
    for d in dates:
        by_ym[(d.year, d.month)] = d
    return sorted(by_ym.values())



# ----------------------------------------------- BaoStock coverage markers
def build_status_coverage(store: DataStore) -> dict[str, Any]:
    """Write success-coverage markers for BaoStock symbols with zero ST/susp events.

    A completed BaoStock query that found no ST/suspension intervals yields an
    empty standardized frame, which is not persisted as a partition.  To keep
    per-symbol coverage honest (failed/blacklisted symbols must remain UNKNOWN,
    not "not ST"), persist one ``event_type='coverage'`` marker row for every
    symbol whose query succeeded.  Coverage rows are ignored by ST interval
    logic (which filters ``event_type == 'st'``) and only signal "queried OK".
    """
    import sqlite3

    from quantlab.gaps import GapRecord

    db_path = Path(store.settings.data_dir) / "meta.sqlite"
    con = sqlite3.connect(str(db_path))
    try:
        ok_syms: set[str] = set()
        err_syms: set[str] = set()
        err_msgs: dict[str, int] = {}
        for pk, status, err in con.execute(
            "SELECT partition_key, status, error FROM provenance WHERE dataset='trading_status_history'"
        ):
            sym = str(pk).split("=", 1)[-1]
            if status == "ok":
                ok_syms.add(sym)
            elif status == "error":
                err_syms.add(sym)
                key = str(err or "")[:160]
                err_msgs[key] = err_msgs.get(key, 0) + 1
        events_syms = {
            str(r[0]).split("=", 1)[-1]
            for r in con.execute(
                "SELECT partition_key FROM dataset_files WHERE dataset='trading_status_history'"
            )
        }
    finally:
        con.close()
    need_marker = sorted(ok_syms - events_syms)
    retrieved = now_iso()
    saved = 0
    for sym in need_marker:
        frame = pl.DataFrame(
            [
                {
                    "symbol": sym,
                    "event_type": "coverage",
                    "start_date": dt.date(2015, 1, 1),
                    "end_date": dt.date(2026, 12, 31),
                    "trading_days": 0,
                    "source": "baostock:query_history_k_data_plus:coverage",
                    "retrieved_at": retrieved,
                }
            ],
            schema=schemas.SPECS["trading_status_history"].schema,
        )
        result = FetchResult(
            dataset="trading_status_history",
            standard=schemas.normalize_frame(frame, schemas.SPECS["trading_status_history"]),
            raws=[],
            calls=[
                SourceCall(
                    dataset="trading_status_history",
                    function="query_history_k_data_plus",
                    params={"symbol": sym, "coverage_marker": True},
                    fetched_at=retrieved,
                    status="ok",
                    rows=1,
                    note="successful query with zero ST/suspension intervals -> coverage marker",
                )
            ],
            complete=True,
            provider_name="baostock",
            provider_id="baostock",
        )
        store.save_fetch_result(
            result,
            run_id="build_phase32_status_coverage",
            provider_id="baostock",
            partition_key=partition_key_for("trading_status_history", symbol=sym),
            provider_name="baostock",
        )
        saved += 1
    failed_list = sorted(err_syms)
    gap_msg = (
        f"BaoStock daily isST/tradestatus queries succeeded for {len(ok_syms)} symbols and failed "
        f"for {len(err_syms)} symbols ('黑名单用户' / provider IP blacklist triggered during the "
        f"concurrent build). Failed symbols are treated as ST/suspension-UNKNOWN (never as non-ST). "
        f"Coverage markers: {saved} zero-event symbols persisted. Failed symbol list: "
        f"artifacts/research/phase3_2/data_build/status_failed_symbols.json"
    )
    store.db.upsert_gaps(
        [
            GapRecord(
                dataset="trading_status_history",
                code="baostock_partial_coverage",
                message=gap_msg,
            ),
            GapRecord(
                dataset="trading_status_history",
                code="coverage_marker_rows",
                message=(
                    "Rows with event_type='coverage' are metadata markers proving the symbol was "
                    "queried successfully with zero ST/suspension intervals; they are not events."
                ),
            ),
        ],
        run_id="build_phase32_status_coverage",
        recorded_at=now_iso(),
    )
    summary = {
        "task": "status_coverage",
        "status": "completed",
        "symbols_ok": len(ok_syms),
        "symbols_error": len(err_syms),
        "symbols_with_events": len(events_syms & ok_syms),
        "markers_written": saved,
        "error_messages": err_msgs,
        "error_symbols_sample": failed_list[:20],
        "updated_at": now_iso(),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "status_coverage_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "status_failed_symbols.json").write_text(
        json.dumps(failed_list, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_status(summary)
    return summary

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "task",
        choices=[
            "float-shares",
            "share-capital",
            "share-estimates",
            "status",
            "status-coverage",
            "industry-sw",
            "name-changes",
            "industry-csrc",
            "constituents",
            "index-bars",
            "all",
        ],
    )
    parser.add_argument("--processes", type=int, default=4)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    store = _store()
    task = args.task

    def run_share_capital() -> dict[str, Any]:
        return build_share_capital(store, processes=args.processes, force=args.force, limit=args.limit)

    def run_status() -> dict[str, Any]:
        return build_status(store, processes=args.processes, force=args.force, limit=args.limit)

    if task == "float-shares":
        print(json.dumps(build_float_shares(store, force=args.force, limit=args.limit), ensure_ascii=False, indent=2))
    elif task == "share-capital":
        print(json.dumps(run_share_capital(), ensure_ascii=False, indent=2))
    elif task == "share-estimates":
        print(
            json.dumps(
                build_share_estimates(store, processes=args.processes, force=args.force),
                ensure_ascii=False,
                indent=2,
            )
        )
    elif task == "status":
        print(json.dumps(run_status(), ensure_ascii=False, indent=2))
    elif task == "status-coverage":
        print(json.dumps(build_status_coverage(store), ensure_ascii=False, indent=2))
    elif task == "industry-sw":
        print(json.dumps(build_sync_dataset("industry_sw"), ensure_ascii=False, indent=2))
    elif task == "name-changes":
        print(json.dumps(build_sync_dataset("name_changes"), ensure_ascii=False, indent=2))
    elif task == "industry-csrc":
        dates = _quarter_end_trade_dates(store, dt.date(2015, 1, 5), dt.date(2026, 12, 23))
        out = build_sync_dataset(
            "industry_csrc",
            snapshot_dates=[d.isoformat() for d in dates],
            start=dt.date(2015, 1, 1),
            end=dt.date(2026, 12, 31),
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif task == "constituents":
        dates = _month_end_dates(store, dt.date(2016, 1, 1), dt.date(2025, 12, 31))
        out = build_sync_dataset(
            "index_constituents",
            index_symbols=["000300", "000905", "000852", "932000"],
            snapshot_dates=[d.isoformat() for d in dates],
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif task == "index-bars":
        out = build_sync_dataset(
            "index_bars",
            index_symbols=["932000"],
            start=dt.date(2016, 1, 1),
            end=dt.date(2026, 12, 23),
            full=True,
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif task == "all":
        print("float-shares", json.dumps(build_float_shares(store), ensure_ascii=False))
        print("industry-sw", json.dumps(build_sync_dataset("industry_sw"), ensure_ascii=False))
        print("name-changes", json.dumps(build_sync_dataset("name_changes"), ensure_ascii=False))
        print("index-bars", json.dumps(build_sync_dataset(
            "index_bars", index_symbols=["932000"], start=dt.date(2016, 1, 1),
            end=dt.date(2026, 12, 23), full=True), ensure_ascii=False))
        print("industry-csrc", json.dumps(build_sync_dataset(
            "industry_csrc",
            snapshot_dates=[d.isoformat() for d in _quarter_end_trade_dates(store, dt.date(2015, 1, 5), dt.date(2026, 12, 23))],
            start=dt.date(2015, 1, 1), end=dt.date(2026, 12, 31)), ensure_ascii=False))
        print("constituents", json.dumps(build_sync_dataset(
            "index_constituents",
            index_symbols=["000300", "000905", "000852", "932000"],
            snapshot_dates=[d.isoformat() for d in _month_end_dates(store, dt.date(2016, 1, 1), dt.date(2025, 12, 31))]), ensure_ascii=False))
        print("share-capital", json.dumps(run_share_capital(), ensure_ascii=False))
        print("share-estimates", json.dumps(build_share_estimates(store, processes=args.processes), ensure_ascii=False))
        print("status", json.dumps(run_status(), ensure_ascii=False))


if __name__ == "__main__":
    main()
