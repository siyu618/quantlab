"""Versioned benchmark calculation (Phase 8.3.1).

Two theoretical benchmarks are defined explicitly and never silently filled with 0:

* **B002 / CSI 500 (000905)** — standardized local ``index_bars`` raw prices.
  The *matched interval* for a newly opened account is open-to-close on its first
  trading day (the account is built at the open), and close-to-close on later
  days.  The standard index daily return (close-to-close) is reported separately.
* **B001 / equal-weight market** — daily equal-weight cross-sectional price
  return of the PIT-eligible A-share universe from standardized ``stock_bars``.
  First day open-to-close (built at the open), later days close-to-close.
  No future universe: listing date must be on/before the relevant close, and
  delisted-before-day names are excluded.  Missing/suspended bars are excluded
  and counted (never filled with 0); coverage is disclosed.  Equal weights are
  set at the opening/previous close, no rebalancing cost, no lot constraints and
  no dividend reinvestment (gross price return proxy — a theoretical benchmark,
  not a tradable portfolio).

All calculations use data strictly on or before ``day`` (plus the previous
trading day's close, which is known before the open).  Missing benchmark data
returns ``None`` with an explicit status and reason.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

BENCHMARK_SCHEMA = "quantlab.paper_benchmark.v2"

BENCHMARK_DEFINITIONS: dict[str, dict[str, Any]] = {
    "B001": {
        "account_id": "B001",
        "strategy_id": "theoretical_ew_market",
        "label": "Equal-weight A-share market (theoretical gross price return)",
        "method": "equal_weight_cross_sectional_price_return",
        "universe": "PIT-listed A-shares (stock_list.list_date <= relevant close), not delisted before day; positive valid bars required",
        "weights": "equal weight at previous close (or open on first day), no rebalancing cost/lots",
        "rebalance_frequency": "daily close-to-close (first day open-to-close)",
        "suspension_missing": "excluded from that day's cross-section, counted; never imputed as 0",
        "listing_delisting": "must be listed by the relevant close; delisted-before-day excluded",
        "corporate_actions": "raw prices, no dividend reinvestment; gross price-return proxy (not total return)",
        "costs": "none (theoretical benchmark, not tradable)",
    },
    "B002": {
        "account_id": "B002",
        "strategy_id": "csi500_index",
        "label": "CSI 500 index (000905, local standardized index_bars)",
        "method": "index_level_return",
        "universe": "CSI 500 constituents as published in local index_bars (not reconstructed)",
        "weights": "index provider weights (not disclosed locally)",
        "rebalance_frequency": "daily; first day open-to-close, later days close-to-close",
        "suspension_missing": "missing index bar -> None with status; never filled with 0",
        "listing_delisting": "index membership handled by provider",
        "corporate_actions": "index level as stored locally (price index)",
        "costs": "none (theoretical benchmark, not tradable)",
    },
}

READY = "READY"
PARTIAL = "PARTIAL"
MISSING = "MISSING_BENCHMARK_DATA"
WAITING = "WAITING_FOR_DATA"
NOT_TRADING_DAY = "NOT_TRADING_DAY"

EXCESS_FORMULAS = {
    "absolute_return": "account_nav / account_initial_nav - 1 (or daily_pnl / initial_capital)",
    "benchmark_return": "matched benchmark interval return (B002 CSI500 open-to-close first day, close-to-close later; B001 equal-weight market with same interval)",
    "arithmetic_excess_return": "absolute_return - benchmark_return",
    "geometric_relative_return": "(1 + absolute_return) / (1 + benchmark_return) - 1",
    "unit": "decimal ratio (0.01 = 1%) unless field name ends with _pct",
}


def _f(x: Any) -> float | None:
    if x is None or x == "":
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return v


def _date(value: Any) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except Exception:  # noqa: BLE001
        return None


def _is_trading_day(data: Any, day: dt.date) -> bool:
    try:
        return bool(data.is_trading_day(day))
    except Exception:  # noqa: BLE001
        return False


def _prev_day(data: Any, day: dt.date) -> dt.date | None:
    try:
        return data.prev_trading_day(day)
    except Exception:  # noqa: BLE001
        return None


def _index_observation(data: Any, symbol: str, day: dt.date, prev_day: dt.date | None) -> dict[str, Any]:
    """Raw CSI-style index observation from local ``index_bars`` (no future data)."""
    day_bar = (data.index_day(day, [symbol]) or {}).get(symbol)
    open_px = _f((day_bar or {}).get("open"))
    close_px = _f((day_bar or {}).get("close"))
    prev_bar = (data.index_day(prev_day, [symbol]) or {}).get(symbol) if prev_day else None
    prev_close = _f((prev_bar or {}).get("close"))
    open_to_close = (close_px / open_px - 1.0) if (open_px and close_px and open_px > 0) else None
    close_to_close = (close_px / prev_close - 1.0) if (close_px and prev_close and prev_close > 0) else None
    status = READY
    reason = None
    if day_bar is None:
        status = MISSING
        reason = f"index {symbol} bar missing for {day.isoformat()}"
    elif open_px is None or close_px is None or open_px <= 0 or close_px <= 0:
        status = MISSING
        reason = f"index {symbol} has invalid open/close on {day.isoformat()}"
    elif prev_close is None or prev_close <= 0:
        # matched open-to-close may still be valid, but standard daily return is unavailable
        reason = f"index {symbol} previous close missing for {prev_day.isoformat() if prev_day else 'n/a'}"
    return {
        "symbol": symbol,
        "trading_date": day.isoformat(),
        "previous_trading_day": prev_day.isoformat() if prev_day else None,
        "open": open_px,
        "close": close_px,
        "prev_close": prev_close,
        "open_to_close_return": open_to_close,
        "close_to_close_return": close_to_close,
        "status": status,
        "reason": reason,
    }


def _stock_universe(data: Any) -> tuple[dict[str, dt.date | None], dict[str, dt.date | None]]:
    """Return (list_date_by_symbol, delist_date_by_symbol) from local reference frames."""
    list_dates: dict[str, dt.date | None] = {}
    try:
        sl = data.frame("stock_list")
        if sl.height and {"symbol", "list_date"} <= set(sl.columns):
            for r in sl.select(["symbol", "list_date"]).to_dicts():
                list_dates[str(r["symbol"])] = _date(r.get("list_date"))
    except Exception:  # noqa: BLE001
        list_dates = {}
    delist_dates: dict[str, dt.date | None] = {}
    try:
        for sym, info in (data.delistings_map() or {}).items():
            sym_s = str(sym)
            delist_dates[sym_s] = _date(info.get("delist_date"))
            # delistings carries historical listing dates too: the current stock_list snapshot
            # does not include names delisted before the snapshot date, so without this union
            # historical EW benchmarks would silently drop them (survivorship bias).
            if sym_s not in list_dates or list_dates.get(sym_s) is None:
                list_dates[sym_s] = _date(info.get("list_date"))
    except Exception:  # noqa: BLE001
        delist_dates = {}
    return list_dates, delist_dates


def ew_market_observation(data: Any, day: dt.date, prev_day: dt.date | None, *, first_day: bool) -> dict[str, Any]:
    """PIT equal-weight market return for B001.

    Returns both matched interval return (open-to-close if first_day else
    close-to-close) and standard close-to-close return, plus universe/coverage
    details.  No future listings/delistings; bars missing on the day are excluded
    and counted, never treated as 0.
    """
    list_dates, delist_dates = _stock_universe(data)
    day_bars = data.stock_day(day) or {}
    prev_bars = data.stock_day(prev_day) if prev_day else {}

    def _eligible_for_open(sym: str) -> bool:
        ld = list_dates.get(sym)
        if ld is None or ld > day:
            return False
        dd = delist_dates.get(sym)
        return not (dd is not None and dd < day)

    def _eligible_for_prev_close(sym: str) -> bool:
        ld = list_dates.get(sym)
        if ld is None or prev_day is None or ld > prev_day:
            return False
        dd = delist_dates.get(sym)
        return not (dd is not None and dd < day)

    # First-day / matched open-to-close cross-section
    open_universe = [s for s in list_dates if _eligible_for_open(s)]
    open_returns: list[float] = []
    open_missing = 0
    for sym in open_universe:
        bar = day_bars.get(sym)
        o, c = _f((bar or {}).get("open")), _f((bar or {}).get("close"))
        if o is not None and c is not None and o > 0 and c > 0:
            open_returns.append(c / o - 1.0)
        else:
            open_missing += 1
    # close-to-close cross-section (standard daily + later-day matched)
    cc_universe = [s for s in list_dates if _eligible_for_prev_close(s)] if prev_day else []
    cc_returns: list[float] = []
    cc_missing = 0
    for sym in cc_universe:
        b0 = prev_bars.get(sym)
        b1 = day_bars.get(sym)
        c0, c1 = _f((b0 or {}).get("close")), _f((b1 or {}).get("close"))
        if c0 is not None and c1 is not None and c0 > 0 and c1 > 0:
            cc_returns.append(c1 / c0 - 1.0)
        else:
            cc_missing += 1

    open_ret = (sum(open_returns) / len(open_returns)) if open_returns else None
    cc_ret = (sum(cc_returns) / len(cc_returns)) if cc_returns else None
    open_cov = (len(open_returns) / len(open_universe)) if open_universe else 0.0
    cc_cov = (len(cc_returns) / len(cc_universe)) if cc_universe else 0.0

    if day_bars == {}:
        status, reason = MISSING, f"stock_bars has no rows for {day.isoformat()}"
    elif first_day:
        if open_ret is None:
            status, reason = MISSING, "no eligible stock with valid open/close on first day"
        elif open_cov < 0.9:
            status, reason = PARTIAL, f"eligible bar coverage {open_cov:.3f} < 0.90 on {day.isoformat()}"
        else:
            status, reason = READY, None
    else:
        if cc_ret is None:
            status, reason = MISSING, "no eligible stock with valid prior/current close"
        elif cc_cov < 0.9:
            status, reason = PARTIAL, f"eligible bar coverage {cc_cov:.3f} < 0.90 on {day.isoformat()}"
        else:
            status, reason = READY, None
    matched = open_ret if first_day else cc_ret
    return {
        "symbol": "EW_MARKET",
        "trading_date": day.isoformat(),
        "previous_trading_day": prev_day.isoformat() if prev_day else None,
        "open_to_close_return": open_ret,
        "close_to_close_return": cc_ret,
        "matched_interval_return": matched,
        "matched_interval": "open_to_close" if first_day else "close_to_close",
        "standard_daily_return": cc_ret,
        "status": status,
        "reason": reason,
        "universe": {
            "definition": BENCHMARK_DEFINITIONS["B001"]["universe"],
            "n_listed_reference": len(list_dates),
            "n_open_eligible": len(open_universe),
            "n_open_used": len(open_returns),
            "n_open_missing": open_missing,
            "open_coverage": round(open_cov, 6),
            "n_close_to_close_eligible": len(cc_universe),
            "n_close_to_close_used": len(cc_returns),
            "n_close_to_close_missing": cc_missing,
            "close_to_close_coverage": round(cc_cov, 6),
            "listing_date_pit": True,
            "delisting_handling": "delisted before day excluded",
            "missing_bar_handling": "excluded and counted; never imputed as 0",
            "weights": "equal weight at previous close (open on first day)",
            "corporate_action_basis": "raw prices, gross price return, no dividend reinvestment",
            "costs": "none",
        },
    }


def _wrap_observation(
    *,
    account_id: str,
    strategy_id: str,
    benchmark_id: str,
    day: dt.date,
    prev_day: dt.date | None,
    first_day: bool,
    obs: dict[str, Any],
) -> dict[str, Any]:
    """Select matched vs standard return for an account's first/recurring day."""
    open_ret = obs.get("open_to_close_return")
    cc_ret = obs.get("close_to_close_return")
    matched_interval = "open_to_close" if first_day else "close_to_close"
    matched = open_ret if first_day else cc_ret
    status = obs["status"]
    reason = obs.get("reason")
    if matched is None:
        if status == READY:
            status = MISSING
        if not reason:
            reason = f"matched {matched_interval} benchmark return unavailable for {day.isoformat()}"
    return {
        "schema": BENCHMARK_SCHEMA,
        "account_id": account_id,
        "strategy_id": strategy_id,
        "benchmark_id": benchmark_id,
        "trading_date": day.isoformat(),
        "previous_trading_day": prev_day.isoformat() if prev_day else None,
        "is_first_day": bool(first_day),
        "interval": matched_interval,
        "matched_interval_return": matched,
        "standard_daily_return": obs.get("standard_daily_return", obs.get("close_to_close_return")),
        "standard_return_interval": "close_to_close",
        "open_to_close_return": open_ret,
        "close_to_close_return": cc_ret,
        "status": status,
        "evaluable": status == READY and matched is not None,
        "reason": reason,
        "definition": BENCHMARK_DEFINITIONS.get(account_id) or BENCHMARK_DEFINITIONS["B002"],
        "reference": {
            "open": obs.get("open"), "close": obs.get("close"), "prev_close": obs.get("prev_close"),
            "symbol": obs.get("symbol"),
        },
        "universe": obs.get("universe"),
        "formulas": EXCESS_FORMULAS,
    }


def benchmark_for_account(
    data: Any,
    *,
    account_id: str,
    strategy_id: str,
    trading_date: dt.date | str,
    inception_date: dt.date | str | None = None,
    has_prior_nav: bool = False,
    previous_trading_day: dt.date | None = None,
) -> dict[str, Any]:
    """Compute the matched benchmark observation for one account/day.

    ``has_prior_nav`` (or ``inception_date == trading_date``) marks the first
    building day, which uses open-to-close.  Missing bars return None/status.
    """
    day = _date(trading_date)
    assert day is not None
    prev_day = previous_trading_day or _prev_day(data, day)
    init = _date(inception_date)
    first_day = bool((init is not None and init == day) or not has_prior_nav)
    if not _is_trading_day(data, day):
        return _wrap_observation(
            account_id=account_id, strategy_id=strategy_id,
            benchmark_id="000905" if strategy_id == "csi500_index" else ("EW_MARKET" if strategy_id == "theoretical_ew_market" else "000905"),
            day=day, prev_day=prev_day, first_day=first_day,
            obs={"status": NOT_TRADING_DAY, "reason": f"{day.isoformat()} is not a trading day", "open_to_close_return": None, "close_to_close_return": None, "standard_daily_return": None},
        )
    if strategy_id == "csi500_index" or (strategy_id != "theoretical_ew_market" and account_id != "B001"):
        # Paper accounts use CSI 500 as their matched benchmark.
        obs = _index_observation(data, "000905", day, prev_day)
        # Include standard close-to-close from the same index observation.
        obs = {**obs, "standard_daily_return": obs.get("close_to_close_return")}
        return _wrap_observation(account_id=account_id, strategy_id=strategy_id, benchmark_id="000905", day=day, prev_day=prev_day, first_day=first_day, obs=obs)
    obs = ew_market_observation(data, day, prev_day, first_day=first_day)
    obs = {**obs, "standard_daily_return": obs.get("close_to_close_return")}
    return _wrap_observation(account_id=account_id, strategy_id=strategy_id, benchmark_id="EW_MARKET", day=day, prev_day=prev_day, first_day=first_day, obs=obs)


def benchmark_for_strategy(data: Any, strategy_id: str, trading_date: dt.date | str, *, account_id: str | None = None, inception_date: Any = None, has_prior_nav: bool = False) -> dict[str, Any]:
    """Convenience for paper accounts (default benchmark B002 CSI 500)."""
    aid = account_id or ("B001" if strategy_id == "theoretical_ew_market" else "B002" if strategy_id == "csi500_index" else "PAPER")
    return benchmark_for_account(data, account_id=aid, strategy_id=strategy_id, trading_date=trading_date, inception_date=inception_date, has_prior_nav=has_prior_nav)


_BENCHMARK_PATH_CACHE: dict[tuple[str, str, str, str], dict[str, Any]] = {}
_BENCHMARK_PATH_CACHE_MAX = 128


def _benchmark_data_version(data: Any) -> str:
    """Cache key component tied to the warehouse data version + data directory (and object when unavailable)."""
    try:
        store = getattr(data, "store", None)
        if store is not None and hasattr(store, "current_data_version"):
            dv = str(store.current_data_version())
            settings = getattr(store, "settings", None)
            data_dir = str(getattr(settings, "data_dir", "")) if settings is not None else ""
            return f"{dv}|{data_dir}"
    except Exception:  # noqa: BLE001
        pass
    return f"obj:{id(data)}"


def benchmark_cumulative_nav(
    data: Any,
    *,
    account_id: str,
    strategy_id: str,
    inception_date: Any,
    target_date: Any,
) -> dict[str, Any]:
    """Authoritative cumulative benchmark NAV from ``inception_date`` through ``target_date``.

    Always recomputes from local standardized bars/calendar via
    :func:`benchmark_for_account`; stored ``nav_history`` values are never used as a
    compounding base (so preserved historical placeholders cannot contaminate later
    days).  Only dates <= ``target_date`` are read.  A missing intermediate trading
    day returns an explicit unavailable status; it is never silently skipped.  The
    per-day return cache is keyed by data version + account + strategy + inception,
    and failed dates are not cached so a later data sync can recover.
    """
    day = _date(target_date)
    inc = _date(inception_date)
    if day is None:
        return {"status": MISSING, "reason": "invalid target_date", "nav": None, "prev_nav": None, "daily_return": None, "evaluable": False}
    if not _is_trading_day(data, day):
        return {"status": NOT_TRADING_DAY, "reason": f"{day.isoformat()} is not a trading day", "nav": None, "prev_nav": None, "daily_return": None, "evaluable": False, "trading_date": day.isoformat()}
    try:
        calendar = [d for d in data.calendar() if isinstance(d, dt.date)]
    except Exception:  # noqa: BLE001
        calendar = []
    if inc is None:
        inc = day
    if inc > day:
        return {"status": "BEFORE_INCEPTION", "reason": f"target {day.isoformat()} precedes inception {inc.isoformat()}", "nav": None, "prev_nav": None, "daily_return": None, "evaluable": False, "trading_date": day.isoformat(), "inception_date": inc.isoformat()}
    required = [d for d in calendar if inc <= d <= day]
    if not required:
        if not calendar and inc == day:
            # Minimal fallback only when no calendar is available and this is the single inception day.
            required = [day]
        else:
            return {"status": MISSING, "reason": f"no trading days in calendar between {inc.isoformat()} and {day.isoformat()}", "nav": None, "prev_nav": None, "daily_return": None, "evaluable": False, "trading_date": day.isoformat()}
    if required[-1] != day:
        return {"status": MISSING, "reason": f"target {day.isoformat()} is not in the trading calendar", "nav": None, "prev_nav": None, "daily_return": None, "evaluable": False, "trading_date": day.isoformat()}
    dv = _benchmark_data_version(data)
    ckey = (dv, str(account_id), str(strategy_id), inc.isoformat())
    cache = _BENCHMARK_PATH_CACHE.get(ckey)
    if cache is None:
        cache = {"returns": {}, "obs": {}}
        if len(_BENCHMARK_PATH_CACHE) >= _BENCHMARK_PATH_CACHE_MAX:
            _BENCHMARK_PATH_CACHE.pop(next(iter(_BENCHMARK_PATH_CACHE)))
        _BENCHMARK_PATH_CACHE[ckey] = cache
    returns: dict[str, float] = cache["returns"]
    obs_by_date: dict[str, dict[str, Any]] = cache["obs"]
    for i, d in enumerate(required):
        ds = d.isoformat()
        if ds in returns:
            continue
        prev = required[i - 1] if i > 0 else None
        obs = benchmark_for_account(
            data, account_id=account_id, strategy_id=strategy_id, trading_date=d,
            inception_date=inc, has_prior_nav=(i > 0), previous_trading_day=prev,
        )
        if obs.get("status") != READY or obs.get("matched_interval_return") is None:
            return {
                "status": obs.get("status") if obs.get("status") in (NOT_TRADING_DAY, MISSING) else MISSING,
                "reason": f"benchmark return unavailable on {ds}: {obs.get('reason') or obs.get('status')}",
                "nav": None, "prev_nav": None, "daily_return": None, "evaluable": False,
                "trading_date": day.isoformat(), "missing_date": ds,
            }
        returns[ds] = float(obs["matched_interval_return"])
        obs_by_date[ds] = obs
    nav = 1.0
    prev_nav = 1.0
    for d in required:
        prev_nav = nav
        nav *= 1.0 + returns[d.isoformat()]
    last_obs = obs_by_date.get(day.isoformat()) or {}
    return {
        "status": READY,
        "reason": None,
        "trading_date": day.isoformat(),
        "inception_date": inc.isoformat(),
        "first_day": len(required) == 1,
        "n_days": len(required),
        "dates": [d.isoformat() for d in required],
        "nav": round(nav, 6),
        "prev_nav": round(prev_nav, 6),
        "daily_return": returns[day.isoformat()],
        "interval": last_obs.get("interval"),
        "standard_daily_return": last_obs.get("standard_daily_return"),
        "matched_interval_return": returns[day.isoformat()],
        "evaluable": True,
        "source": "recomputed_from_local_standardized_data",
        "stored_history_used_as_base": False,
        "cache_key": {"data_version": dv, "account_id": str(account_id), "strategy_id": str(strategy_id), "inception_date": inc.isoformat()},
        "reference": last_obs.get("reference"),
        "universe": last_obs.get("universe"),
        "benchmark_schema": last_obs.get("schema"),
        "last_observation": last_obs,
    }


def clear_benchmark_path_cache() -> None:
    _BENCHMARK_PATH_CACHE.clear()


def excess_return_metrics(absolute_return: float | None, benchmark_return: float | None, *, benchmark_status: str = READY, benchmark_reason: str | None = None, interval: str | None = None) -> dict[str, Any]:
    """Compute arithmetic and geometric relative returns; null when either input/benchmark invalid."""
    a, b = _f(absolute_return), _f(benchmark_return)
    if benchmark_status != READY or a is None or b is None:
        reason = benchmark_reason or ("benchmark unavailable or not evaluable" if benchmark_status != READY else "absolute or benchmark return is null")
        return {
            "status": "UNAVAILABLE", "reason": reason, "interval": interval,
            "absolute_return": a, "benchmark_return": None if benchmark_status != READY else b,
            "arithmetic_excess_return": None, "geometric_relative_return": None,
            "formulas": EXCESS_FORMULAS,
        }
    arith = a - b
    geo = ((1.0 + a) / (1.0 + b) - 1.0) if (1.0 + b) != 0 else None
    return {
        "status": READY, "reason": None, "interval": interval,
        "absolute_return": a, "benchmark_return": b,
        "arithmetic_excess_return": arith, "geometric_relative_return": geo,
        "formulas": EXCESS_FORMULAS,
    }


def benchmark_check_for_paper_store(
    paper_store: Any,
    data: Any,
    trading_date: str | dt.date,
    *,
    accounts: list[str] | None = None,
    sidecar_benchmarks: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only day check: benchmark accounts + every PAPER account's matched benchmark/excess.

    Uses the actual account inception/nav_history to choose first-day
    open-to-close vs close-to-close.  Never writes the paper DB.
    """
    day = _date(trading_date)
    assert day is not None
    day_s = day.isoformat()
    rows = [dict(r) for r in paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")]
    if accounts:
        sel = set(accounts)
        rows = [a for a in rows if str(a["account_id"]) in sel]
    results: list[dict[str, Any]] = []
    benchmarks_cache: dict[tuple[str, str, bool], dict[str, Any]] = {}
    for a in rows:
        aid = str(a["account_id"])
        sid = str(a["strategy_id"])
        nav_rows = paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? AND trading_date<=? ORDER BY trading_date", (aid, day_s))
        prior = [r for r in nav_rows if str(r["trading_date"])[:10] < day_s]
        today_row = next((r for r in nav_rows if str(r["trading_date"])[:10] == day_s), None)
        inc_date = a.get("inception_date") or (str(nav_rows[0]["trading_date"])[:10] if nav_rows else day_s)
        first_day = (not prior) or (str(inc_date)[:10] == day_s)
        if a.get("account_type") == "PAPER":
            bm_aid, bm_sid = ("B001", "theoretical_ew_market") if str(a.get("benchmark_id") or "").upper() in ("B001", "EW_MARKET") else ("B002", "csi500_index")
            bm_inception = inc_date
        else:
            bm_aid, bm_sid = aid, sid
            bm_inception = inc_date
        authority = benchmark_cumulative_nav(
            data, account_id=bm_aid, strategy_id=bm_sid, inception_date=bm_inception, target_date=day,
        )
        key = (bm_sid, bm_aid, first_day)
        if key not in benchmarks_cache:
            benchmarks_cache[key] = benchmark_for_account(
                data, account_id=bm_aid, strategy_id=bm_sid, trading_date=day,
                inception_date=bm_inception, has_prior_nav=bool(prior),
            )
        bm = dict(benchmarks_cache[key])
        if authority.get("status") == READY and authority.get("last_observation"):
            obs_a = authority["last_observation"]
            bm.update({
                "account_id": aid, "is_first_day": bool(authority.get("first_day")),
                "interval": obs_a.get("interval"), "matched_interval_return": authority.get("daily_return"),
                "standard_daily_return": obs_a.get("standard_daily_return"),
                "open_to_close_return": obs_a.get("open_to_close_return"),
                "close_to_close_return": obs_a.get("close_to_close_return"),
                "status": READY, "evaluable": True, "reason": None,
                "reference": obs_a.get("reference"), "universe": obs_a.get("universe"),
            })
        rec: dict[str, Any] = {
            "account_id": aid,
            "strategy_id": sid,
            "account_type": a.get("account_type"),
            "inception_date": str(a.get("inception_date"))[:10] if a.get("inception_date") else None,
            "is_first_day": bool(authority.get("first_day")) if authority.get("status") == READY else first_day,
            "benchmark": bm,
            "authoritative": authority,
            "authoritative_nav": authority.get("nav") if authority.get("status") == READY else None,
            "authoritative_prev_nav": authority.get("prev_nav") if authority.get("status") == READY else None,
            "authoritative_daily_return": authority.get("daily_return") if authority.get("status") == READY else None,
            "authoritative_status": authority.get("status"),
            "authoritative_reason": authority.get("reason"),
            "authoritative_source": authority.get("source"),
            "authoritative_stored_history_used_as_base": False,
        }
        if authority.get("status") != READY and bm.get("status") == READY:
            bm = {**bm, "status": authority.get("status") or MISSING, "evaluable": False, "reason": authority.get("reason") or "benchmark cumulative history unavailable"}
            rec["benchmark"] = bm
        if a.get("account_type") == "PAPER":
            if today_row is not None:
                abs_ret = _f(today_row.get("daily_return"))
                if abs_ret is None:
                    eq = _f(today_row.get("total_equity"))
                    init = _f(a.get("initial_capital"))
                    abs_ret = (eq / init - 1.0) if (eq is not None and init) else None
                prev_row = prior[-1] if prior else None
                bm_status = bm.get("status")
                ex = excess_return_metrics(abs_ret, bm.get("matched_interval_return"), benchmark_status=bm_status, benchmark_reason=bm.get("reason"), interval=bm.get("interval"))
                rec.update({
                    "absolute_return": abs_ret,
                    "absolute_return_basis": "daily_return from nav_history" if today_row.get("daily_return") is not None else "total_equity/initial_capital-1",
                    "daily_pnl_cny": _f(today_row.get("daily_pnl")),
                    "total_equity_cny": _f(today_row.get("total_equity")),
                    "previous_trading_day": str(prev_row["trading_date"])[:10] if prev_row else None,
                    "excess": ex,
                    "stored_benchmark_nav": _f(today_row.get("benchmark_nav")),
                    "stored_benchmark_nav_is_placeholder": bool(
                        today_row.get("benchmark_nav") is not None and _f(today_row.get("benchmark_nav")) == 1.0 and first_day
                        and authority.get("status") == READY and authority.get("nav") is not None
                        and abs(float(authority["nav"]) - 1.0) > 1e-5
                    ),
                    "authoritative_benchmark_nav": authority.get("nav") if authority.get("status") == READY else None,
                    "authoritative_benchmark_nav_status": authority.get("status"),
                })
            else:
                rec.update({"absolute_return": None, "excess": excess_return_metrics(None, bm.get("matched_interval_return"), benchmark_status=WAITING, interval=bm.get("interval")), "status": "NO_NAV_ROW"})
        else:
            series = []
            for hr in nav_rows:
                hd = str(hr["trading_date"])[:10]
                auth_d = benchmark_cumulative_nav(
                    data, account_id=bm_aid, strategy_id=bm_sid, inception_date=bm_inception, target_date=hd,
                )
                series.append({
                    "trading_date": hd,
                    "nav": auth_d.get("nav") if auth_d.get("status") == READY else None,
                    "prev_nav": auth_d.get("prev_nav") if auth_d.get("status") == READY else None,
                    "daily_return": auth_d.get("daily_return") if auth_d.get("status") == READY else None,
                    "status": auth_d.get("status"),
                    "reason": auth_d.get("reason"),
                    "stored_nav": _f(hr.get("nav")),
                    "stored_is_placeholder": bool(
                        _f(hr.get("nav")) == 1.0 and len([x for x in nav_rows if str(x["trading_date"])[:10] < hd]) == 0
                        and auth_d.get("status") == READY and auth_d.get("nav") is not None and abs(float(auth_d["nav"]) - 1.0) > 1e-5
                    ),
                })
            rec.update({
                "stored_nav": _f(today_row.get("nav")) if today_row is not None else None,
                "stored_daily_return": _f(today_row.get("daily_return")) if today_row is not None else None,
                "stored_nav_is_placeholder": bool(
                    today_row is not None and first_day and _f(today_row.get("nav")) is not None
                    and abs(_f(today_row.get("nav")) - 1.0) < 1e-9
                    and authority.get("status") == READY and authority.get("nav") is not None
                    and abs(float(authority["nav"]) - 1.0) > 1e-5
                ),
                "stored_nav_matches_authoritative": bool(today_row is not None and authority.get("status") == READY and _f(today_row.get("nav")) is not None and abs(_f(today_row.get("nav")) - float(authority["nav"])) <= 1e-5),
                "authoritative_series": series,
            })
        results.append(rec)
    return {
        "schema": BENCHMARK_SCHEMA,
        "trading_date": day_s,
        "previous_trading_day": (data.prev_trading_day(day).isoformat() if data.prev_trading_day(day) else None),
        "definitions": BENCHMARK_DEFINITIONS,
        "formulas": EXCESS_FORMULAS,
        "accounts": results,
        "summary": {
            "n_accounts": len(results),
            "n_ready": sum(1 for r in results if r.get("benchmark", {}).get("status") == READY),
            "n_unavailable": sum(1 for r in results if r.get("benchmark", {}).get("status") != READY),
            "n_authoritative_unavailable": sum(1 for r in results if r.get("authoritative_status") != READY),
        },
    }


__all__ = [
    "BENCHMARK_SCHEMA", "BENCHMARK_DEFINITIONS", "EXCESS_FORMULAS", "READY", "PARTIAL", "MISSING", "WAITING", "NOT_TRADING_DAY",
    "ew_market_observation", "benchmark_for_account", "benchmark_for_strategy", "benchmark_cumulative_nav", "clear_benchmark_path_cache", "excess_return_metrics", "benchmark_check_for_paper_store",
]
