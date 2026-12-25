"""Forward-return calculator: research outcomes vs execution-aware outcomes.

Forecasts horizons (trading days): 1, 2, 3, 5, 10, 20, 40, 60.

Return conventions (``return_mode``):

* ``close_to_close`` — total-return adjusted close ``t+h`` / adjusted close ``t`` - 1.
* ``next_open_to_open`` — signal at close ``t``, enter next open ``t+1``, exit
  open ``t+1+h``.
* ``next_open_to_close`` — enter open ``t+1``, exit close ``t+h``.
* ``excess_return`` — ``close_to_close`` minus the equal-weight cross-sectional
  mean of all valid stocks on the same signal date.
* ``market_adjusted_return`` — ``close_to_close`` minus the benchmark index
  return over the same ``t -> t+h`` window (CSI 500 ``000905`` price return by
  default; excludes dividends).

Three analysis samples (never mixed silently):

* ``complete_case`` — return exists only when the exit bar exists.  Dropping
  stocks that stop trading / delist creates survivorship-style selection bias;
  missing ratios are always reported alongside.
* ``delisting_adjusted`` — complete case plus terminal delistings settled at the
  last available close within the horizon (configurable haircut).  Suspensions
  that resume after the horizon stay missing (flagged); they are not delistings.
* ``execution_aware`` — tradable return: enter at the first tradable open in
  ``t+1 .. t+max_entry_delay_days`` (not suspended, not opening at theoretical
  limit-up), hold to the exit close/open, exit at the last tradable close within
  the horizon when the target day is suspended / limit-down, settle delisted
  names at last close, and deduct round-trip costs (commission, historical
  transfer fee, historical sell stamp duty, slippage).  This is an
  implementation-aware estimate; it is still not a full portfolio backtest
  (no lot sizes, cash constraints, or cross-sectional capital sharing).

Forward returns are evaluation outcomes only: they are computed after factor
values and never enter factor inputs or universe construction.  Dense matrices
are float32 (memory); unit tests cross-check against float64 reference formulas.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import numpy as np

from quantlab.execution.costs import historical_stamp_duty_rates, historical_transfer_fee_rate
from quantlab.research.panel import (
    REASON_DELISTED_SETTLED,
    REASON_DELISTED_TERMINAL,
    REASON_ENTRY_LIMIT_UP,
    REASON_EXIT_MARKED_AT_LAST_CLOSE,
    REASON_NO_BAR_IN_WINDOW,
    REASON_NO_ENTRY,
    REASON_NO_EXIT,
    REASON_NO_FUTURE_BAR,
    REASON_NO_T,
    REASON_OK,
    REASON_SUSPENDED_AT_TARGET,
    ResearchPanel,
)

DEFAULT_HORIZONS = (1, 2, 3, 5, 10, 20, 40, 60)
RETURN_MODES = (
    "close_to_close",
    "next_open_to_open",
    "next_open_to_close",
    "excess_return",
    "market_adjusted_return",
)
SAMPLES = ("complete_case", "delisting_adjusted", "execution_aware")


@dataclass
class ForwardReturnConfig:
    horizons: tuple[int, ...] = DEFAULT_HORIZONS
    delisted_haircut: float = 0.0
    max_entry_delay_days: int = 5
    commission_rate: float = 0.0003
    slippage_rate: float = 0.0005  # 5 bps each side
    stamp_duty_mode: str = "historical"  # historical | off
    transfer_fee_mode: str = "historical"  # historical | off
    cost_multiplier: float = 1.0

    def __post_init__(self) -> None:
        if not self.horizons or any(int(h) < 1 for h in self.horizons):
            raise ValueError("horizons must be positive integers")
        if self.delisted_haircut < 0 or self.delisted_haircut > 1:
            raise ValueError("delisted_haircut must be in [0, 1]")
        if self.max_entry_delay_days < 0:
            raise ValueError("max_entry_delay_days must be >= 0")
        if self.commission_rate < 0 or self.slippage_rate < 0 or self.cost_multiplier < 0:
            raise ValueError("commission_rate, slippage_rate and cost_multiplier must be >= 0")
        if self.stamp_duty_mode not in ("historical", "off"):
            raise ValueError("stamp_duty_mode must be historical|off")
        if self.transfer_fee_mode not in ("historical", "off"):
            raise ValueError("transfer_fee_mode must be historical|off")

    def to_dict(self) -> dict[str, Any]:
        return {
            "horizons": list(self.horizons),
            "delisted_haircut": self.delisted_haircut,
            "max_entry_delay_days": self.max_entry_delay_days,
            "commission_rate": self.commission_rate,
            "slippage_rate": self.slippage_rate,
            "stamp_duty_mode": self.stamp_duty_mode,
            "transfer_fee_mode": self.transfer_fee_mode,
            "cost_multiplier": self.cost_multiplier,
        }


def _ffill_gather(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Forward-fill along axis 0; returns (filled, last_valid_row_idx)."""
    T, S = arr.shape
    valid = np.isfinite(arr)
    rows = np.where(valid, np.arange(T)[:, None], -1)
    last = np.maximum.accumulate(rows, axis=0).astype(np.int32)
    cols = np.broadcast_to(np.arange(S)[None, :], (T, S))
    filled = np.full(arr.shape, np.nan, dtype=arr.dtype)
    ok = last >= 0
    filled[ok] = arr[last[ok], cols[ok]]
    return filled, last


class ForwardReturnCalculator:
    def __init__(self, panel: ResearchPanel, config: ForwardReturnConfig | None = None) -> None:
        self.panel = panel
        self.config = config or ForwardReturnConfig()
        self._cache: dict[tuple[Any, ...], np.ndarray] = {}
        self._reason_cache: dict[tuple[Any, ...], np.ndarray] = {}
        self._flag_cache: dict[tuple[Any, ...], dict[str, np.ndarray]] = {}
        self._limit_cache: dict[str, np.ndarray] = {}

    # ------------------------------------------------------- limit flags
    def _limit_matrices(self) -> dict[str, np.ndarray]:
        if self._limit_cache:
            return self._limit_cache
        panel = self.panel
        raw_close = panel.raw_close
        raw_open = panel.raw_open
        ffill_close = panel.forward_ffill(raw_close)
        prev_ref = np.vstack([np.full((1, panel.n_symbols), np.nan), ffill_close[:-1]])
        T, S = raw_close.shape
        pct = np.full((T, S), 0.10, dtype=np.float64)
        board = panel.board
        star = board == "star"
        chinext = board == "chinext"
        bse = board == "bse"
        pct[:, star] = 0.20
        pct[:, bse] = 0.30
        if chinext.any():
            dates = np.array(panel.calendar, dtype="datetime64[D]")
            before = dates < np.datetime64("2020-08-24")
            pct[:, chinext] = np.where(before[:, None], 0.10, 0.20)
        main = ~(star | chinext | bse)
        st_true = panel.st_matrix == 1
        pct[:, main] = np.where(st_true[:, main], 0.05, pct[:, main])
        listing_days = panel.listing_days
        ref_ok = np.isfinite(prev_ref) & (prev_ref > 0) & (listing_days >= 10)
        up = np.round(prev_ref * (1.0 + pct) + 1e-9, 2)
        down = np.round(prev_ref * (1.0 - pct) + 1e-9, 2)
        limit_up_open = ref_ok & np.isfinite(raw_open) & (raw_open >= up - 1e-6)
        limit_down_open = ref_ok & np.isfinite(raw_open) & (raw_open <= down + 1e-6)
        limit_down_close = ref_ok & np.isfinite(raw_close) & (raw_close <= down + 1e-6)
        self._limit_cache = {
            "limit_up_open": limit_up_open,
            "limit_down_open": limit_down_open,
            "limit_down_close": limit_down_close,
        }
        return self._limit_cache

    def _delisted_matrix(self) -> np.ndarray:
        """[T x S] bool: known delist_date <= calendar date of row (metadata only).

        Terminal/delisting classification uses the symbol's known delist date
        from reference metadata, never the absence of future bars in the loaded
        label buffer, so labels do not change with future resumption or with
        the length of the loaded data.
        """
        if "_delisted_mat" in self._cache:
            return self._cache["_delisted_mat"]
        panel = self.panel
        T, S = panel.n_dates, panel.n_symbols
        out = np.zeros((T, S), dtype=bool)
        cal = panel.calendar_np
        for j, sym in enumerate(panel.symbols):
            d = panel.symbol_meta.get(sym, {}).get("delist_date")
            if isinstance(d, dt.date):
                out[:, j] = cal >= np.datetime64(d)
        self._cache["_delisted_mat"] = out
        return out

    # ----------------------------------------------------- complete case
    def _convention_offsets(self, return_mode: str, h: int) -> tuple[int, int, str, str]:
        """Return (entry_offset, exit_offset, denom_kind, exit_kind)."""
        if return_mode == "close_to_close":
            return 0, h, "close", "close"
        if return_mode == "next_open_to_open":
            return 1, 1 + h, "open", "open"
        if return_mode == "next_open_to_close":
            return 1, h, "open", "close"
        raise ValueError(f"unsupported price convention {return_mode!r}")

    def _complete_case(self, return_mode: str, h: int) -> tuple[np.ndarray, np.ndarray]:
        panel = self.panel
        T, S = panel.n_dates, panel.n_symbols
        out = np.full((T, S), np.nan, dtype=np.float32)
        reason = np.full((T, S), REASON_NO_T, dtype=np.int8)
        entry_off, exit_off, denom_kind, exit_kind = self._convention_offsets(return_mode, h)
        adj_close = panel.adj_close
        adj_open = panel.adj_open
        has_bar = panel.has_bar
        delisted_by_row = self._delisted_matrix()
        denom_mat = adj_close if denom_kind == "close" else adj_open
        exit_mat = adj_close if exit_kind == "close" else adj_open
        for t in range(T):
            cur_bar = has_bar[t]
            if not cur_bar.any():
                continue
            entry_row = t + entry_off
            exit_row = t + exit_off
            if exit_row >= T:
                reason[t, cur_bar] = REASON_NO_FUTURE_BAR
                continue
            denom = denom_mat[t] if entry_off == 0 else denom_mat[entry_row]
            exit_val = exit_mat[exit_row]
            valid = (
                cur_bar
                & np.isfinite(denom)
                & (denom > 0)
                & np.isfinite(exit_val)
                & (exit_val > 0)
            )
            out[t, valid] = (exit_val[valid] / denom[valid] - 1.0).astype(np.float32)
            reason[t, cur_bar & valid] = REASON_OK
            bad = cur_bar & ~valid
            if not bad.any():
                continue
            # classify missing reasons
            if entry_off == 1:
                entry_num_missing = bad & ~np.isfinite(denom)
                if entry_num_missing.any():
                    terminal = entry_num_missing & delisted_by_row[entry_row]
                    suspended = entry_num_missing & ~terminal
                    reason[t, terminal] = REASON_DELISTED_TERMINAL
                    reason[t, suspended] = REASON_SUSPENDED_AT_TARGET
                rest = bad & np.isfinite(denom)
            else:
                rest = bad
            if rest.any():
                exit_missing = rest & ~np.isfinite(exit_val)
                terminal = exit_missing & delisted_by_row[exit_row]
                suspended = exit_missing & ~terminal
                reason[t, terminal] = REASON_DELISTED_TERMINAL
                reason[t, suspended] = REASON_SUSPENDED_AT_TARGET
                other = rest & ~exit_missing & ~terminal & ~suspended
                reason[t, other] = REASON_NO_BAR_IN_WINDOW
        return out, reason

    def _delisting_adjusted(self, return_mode: str, h: int) -> tuple[np.ndarray, np.ndarray]:
        base, base_reason = self._complete_case(return_mode, h)
        panel = self.panel
        T, S = base.shape
        out = base.copy()
        reason = base_reason.copy()
        entry_off, exit_off, denom_kind, _exit_kind = self._convention_offsets(return_mode, h)
        adj_close = panel.adj_close
        adj_open = panel.adj_open
        if "_ffill_close" not in self._cache:
            filled, last = _ffill_gather(adj_close)
            self._cache[("_ffill_close",)] = filled
            self._cache[("_ffill_close_row",)] = last
        filled_close = self._cache[("_ffill_close",)]
        last_valid_row = self._cache[("_ffill_close_row",)]
        denom_mat = adj_close if denom_kind == "close" else adj_open
        haircut = float(self.config.delisted_haircut)
        for t in range(T):
            cur = (base_reason[t] == REASON_DELISTED_TERMINAL) & panel.has_bar[t]
            if not cur.any():
                continue
            exit_row = t + exit_off
            if exit_row >= T:
                continue
            entry_row = t + entry_off
            last_row = last_valid_row[exit_row]
            denom = denom_mat[t] if entry_off == 0 else denom_mat[t + entry_off]
            ok = (
                cur
                & (last_row >= entry_row)
                & (last_row >= t)
                & np.isfinite(denom)
                & (denom > 0)
                & np.isfinite(filled_close[exit_row])
            )
            if ok.any():
                exit_price = filled_close[exit_row][ok] * (1.0 - haircut)
                out[t, ok] = (exit_price / denom[ok] - 1.0).astype(np.float32)
                reason[t, ok] = REASON_DELISTED_SETTLED
            no_bar = cur & ~ok
            reason[t, no_bar] = REASON_NO_BAR_IN_WINDOW
        return out, reason

    # -------------------------------------------------- execution-aware
    def _execution_aware(self, return_mode: str, h: int) -> tuple[np.ndarray, np.ndarray]:
        panel = self.panel
        limits = self._limit_matrices()
        T, S = panel.n_dates, panel.n_symbols
        out = np.full((T, S), np.nan, dtype=np.float32)
        reason = np.full((T, S), REASON_NO_T, dtype=np.int8)
        entry_off, exit_off, denom_kind, exit_kind = self._convention_offsets(return_mode, h)
        # execution-aware always enters at an open; for close_to_close exit is the close
        # after h trading days from entry (same exit rule as next_open_to_close).
        if return_mode in ("close_to_close", "next_open_to_close"):
            exit_kind = "close"
            exit_from_entry = h - 1
        else:
            exit_kind = "open"
            exit_from_entry = h
        adj_close = panel.adj_close
        adj_open = panel.adj_open
        has_bar = panel.has_bar
        tradable = panel.tradable
        raw_open = panel.raw_open
        entry_ok = has_bar & tradable & (raw_open > 0) & ~limits["limit_up_open"]
        exit_price_mat = adj_close if exit_kind == "close" else adj_open
        if "_ffill_close" not in self._cache:
            filled, last = _ffill_gather(adj_close)
            self._cache[("_ffill_close",)] = filled
            self._cache[("_ffill_close_row",)] = last
        filled_close = self._cache[("_ffill_close",)]
        if ("_ffill_close_row",) not in self._cache:
            _, last_valid_row = _ffill_gather(adj_close)
            self._cache[("_ffill_close_row",)] = last_valid_row
        last_valid_row = self._cache[("_ffill_close_row",)]
        delisted_by_row = self._delisted_matrix()
        max_delay = max(0, min(int(self.config.max_entry_delay_days), h))
        cal = panel.calendar
        stamp_row = np.array(
            [
                historical_stamp_duty_rates(d)[0] if self.config.stamp_duty_mode == "historical" else 0.0
                for d in cal
            ],
            dtype=np.float64,
        )
        transfer_row = np.array(
            [
                historical_transfer_fee_rate(d)
                if self.config.transfer_fee_mode == "historical"
                else 0.0
                for d in cal
            ],
            dtype=np.float64,
        )
        cm = float(self.config.cost_multiplier)
        buy_cost_fixed = cm * (self.config.commission_rate + self.config.slippage_rate)
        sell_cost_fixed = cm * (self.config.commission_rate + self.config.slippage_rate)
        haircut = float(self.config.delisted_haircut)

        for t in panel.window_rows:
            cur = has_bar[t]
            if not cur.any():
                continue
            entry_row = np.full(S, -1, dtype=np.int32)
            hit_limit_up = np.zeros(S, dtype=bool)
            for delay in range(1, max_delay + 1):
                r = t + delay
                if r >= T:
                    break
                unassigned = entry_row < 0
                ok = unassigned & entry_ok[r]
                entry_row[ok] = r
                hit_limit_up |= unassigned & has_bar[r] & tradable[r] & limits["limit_up_open"][r]
            has_entry = (entry_row >= 0) & cur
            no_entry = cur & ~has_entry
            reason[t, no_entry & hit_limit_up] = REASON_ENTRY_LIMIT_UP
            reason[t, no_entry & ~hit_limit_up] = REASON_NO_ENTRY
            if not has_entry.any():
                continue
            sel = np.flatnonzero(has_entry)
            e_rows = entry_row[sel]
            exit_rows = e_rows + exit_from_entry
            tail = exit_rows >= T
            for idx in np.flatnonzero(tail):
                reason[t, sel[idx]] = REASON_NO_FUTURE_BAR
            live = ~tail
            if not live.any():
                continue
            sel_l = sel[live]
            e_r = e_rows[live]
            x_r = exit_rows[live]
            denom = adj_open[e_r, sel_l]
            # Exit is a mark-to-market at the horizon target: we do NOT look backward to
            # sell at an earlier, higher price when the target day is limit-down or
            # suspended (that would use future information).  If the target bar exists,
            # mark at its close/open even if limit-down; if it is missing, carry the last
            # known adjusted close forward; if the stock delisted, settle at the last
            # close with the configured haircut.
            exit_px = np.full(sel_l.shape, np.nan, dtype=np.float64)
            exit_rows_used = x_r.copy()
            exit_reason = np.zeros(sel_l.shape, dtype=np.int8)
            bar_at_exit = has_bar[x_r, sel_l] & np.isfinite(exit_price_mat[x_r, sel_l])
            exit_px[bar_at_exit] = exit_price_mat[x_r[bar_at_exit], sel_l[bar_at_exit]]
            need_fallback = np.flatnonzero(~bar_at_exit)
            if need_fallback.size:
                fb_sel = sel_l[need_fallback]
                fb_x = x_r[need_fallback]
                fb_lv = last_valid_row[fb_x, fb_sel]
                # terminal only when the known delist_date is on/before the exit date
                terminal = delisted_by_row[fb_x, fb_sel]
                settle_ok = terminal & (fb_lv >= e_r[need_fallback])
                if settle_ok.any():
                    gi = need_fallback[settle_ok]
                    g_x = np.clip(fb_x[settle_ok], 0, T - 1)
                    exit_px[gi] = filled_close[g_x, sel_l[gi]] * (1.0 - haircut)
                    exit_rows_used[gi] = np.minimum(fb_lv[settle_ok], T - 1)
                    exit_reason[gi] = REASON_DELISTED_SETTLED
                # missing exit bar without known delisting: mark at last known close <= x
                suspended = ~terminal
                if suspended.any():
                    gi = need_fallback[suspended]
                    g_x = x_r[gi]
                    exit_px[gi] = filled_close[g_x, sel_l[gi]]
                    exit_reason[gi] = REASON_EXIT_MARKED_AT_LAST_CLOSE
                bad = terminal & ~settle_ok
                if bad.any():
                    gi = need_fallback[bad]
                    exit_reason[gi] = REASON_NO_EXIT
                    exit_px[gi] = np.nan
            # compute returns where exit price finite and denom finite
            have_exit = np.isfinite(exit_px) & np.isfinite(denom) & (denom > 0)
            if not have_exit.any():
                no_cells = sel_l[np.isfinite(denom)]
                reason[t, no_cells] = REASON_NO_EXIT
                continue
            hi = np.flatnonzero(have_exit)
            d = denom[hi]
            px = exit_px[hi]
            er = e_r[hi]
            xr_sell = np.clip(exit_rows_used[hi], 0, T - 1)
            stamp = stamp_row[xr_sell]
            buy_fee = transfer_row[er] + buy_cost_fixed
            sell_fee = transfer_row[xr_sell] + sell_cost_fixed + stamp
            net = (px / d) * (1.0 - sell_fee) / (1.0 + buy_fee) - 1.0
            ok_finite = np.isfinite(net)
            cells = sel_l[hi[ok_finite]]
            out[t, cells] = net[ok_finite].astype(np.float32)
            rs = exit_reason[hi[ok_finite]]
            reason[t, cells] = np.where(rs != 0, rs, REASON_OK)
            bad_cells = sel_l[hi[~ok_finite]]
            reason[t, bad_cells] = REASON_NO_EXIT
        return out, reason

    # --------------------------------------------------------- public API
    def forward_returns(self, horizon: int, return_mode: str, sample: str) -> np.ndarray:
        if return_mode not in RETURN_MODES:
            raise ValueError(f"return_mode must be one of {RETURN_MODES}")
        if sample not in SAMPLES:
            raise ValueError(f"sample must be one of {SAMPLES}")
        h = int(horizon)
        key = (h, return_mode, sample)
        if key in self._cache:
            return self._cache[key]
        if return_mode in ("excess_return", "market_adjusted_return"):
            base = self.forward_returns(h, "close_to_close", sample)
            if return_mode == "excess_return":
                fmask = np.isfinite(base)
                cnt = fmask.sum(axis=1, keepdims=True)
                ssum = np.where(fmask, base, 0.0).sum(axis=1, keepdims=True)
                row_mean = np.where(cnt > 0, ssum / np.maximum(cnt, 1), np.nan)
                out = (base - row_mean).astype(np.float32)
            else:
                bench = self._benchmark_return(h)
                out = (base - bench[:, None]).astype(np.float32)
            self._cache[key] = out
            return out
        if sample == "complete_case":
            out, reason = self._complete_case(return_mode, h)
        elif sample == "delisting_adjusted":
            out, reason = self._delisting_adjusted(return_mode, h)
        else:
            out, reason = self._execution_aware(return_mode, h)
        self._cache[key] = out
        self._reason_cache[(h, return_mode, sample)] = reason
        return out

    def _benchmark_return(self, h: int) -> np.ndarray:
        key = ("_bench", h)
        if key in self._cache:
            return self._cache[key]
        close = self.panel.benchmark_close
        T = close.shape[0]
        out = np.full(T, np.nan, dtype=np.float64)
        if T - h > 0:
            out[: T - h] = close[h:] / close[: T - h] - 1.0
        self._cache[key] = out
        return out

    def reason_matrix(self, horizon: int, return_mode: str, sample: str) -> np.ndarray:
        self.forward_returns(horizon, return_mode, sample)
        key = (int(horizon), return_mode, sample)
        if key not in self._reason_cache:
            # flags for excess/market_adjusted share the complete-case reason
            base = (int(horizon), "close_to_close", sample)
            return self._reason_cache.get(base, np.full((self.panel.n_dates, self.panel.n_symbols), REASON_NO_T, dtype=np.int8))
        return self._reason_cache[key]

    def future_delisted_matrix(self, horizon: int) -> np.ndarray:
        """Known delist_date falls within (t, t+h] — post-hoc attribution only."""
        key = ("_futdel", int(horizon))
        if key in self._cache:
            return self._cache[key]
        panel = self.panel
        T, S = panel.n_dates, panel.n_symbols
        out = np.zeros((T, S), dtype=bool)
        delist_dates = np.full(S, np.datetime64("NaT"), dtype="datetime64[D]")
        for j, sym in enumerate(panel.symbols):
            d = panel.symbol_meta.get(sym, {}).get("delist_date")
            if isinstance(d, dt.date):
                delist_dates[j] = np.datetime64(d)
        cal = panel.calendar_np
        h = int(horizon)
        for t in panel.window_rows:
            if t + h >= T:
                continue
            target = cal[t + h]
            cur = cal[t]
            out[t] = (
                ~np.isnat(delist_dates)
                & (delist_dates > cur)
                & (delist_dates <= target)
            )
        self._cache[key] = out
        return out

    def missing_analysis(self, horizon: int, sample: str = "complete_case") -> dict[str, Any]:
        """Missing-return ratios by year and across the analysis window."""
        panel = self.panel
        ret = self.forward_returns(horizon, "close_to_close", sample)
        reason = self.reason_matrix(horizon, "close_to_close", sample)
        rows = panel.window_rows
        has_bar = panel.has_bar[rows]
        total = int(has_bar.sum())
        valid = int(np.isfinite(ret[rows][has_bar]).sum())
        out: dict[str, Any] = {
            "horizon": int(horizon),
            "sample": sample,
            "observations_with_bar": total,
            "observations_with_return": valid,
            "missing_ratio": round(1.0 - valid / total, 6) if total else None,
            "by_reason": {},
            "by_year": {},
        }
        for code in sorted(set(np.unique(reason[rows]).tolist())):
            cnt = int(((reason[rows] == code) & has_bar).sum())
            if cnt:
                from quantlab.research.panel import REASON_LABELS

                out["by_reason"][REASON_LABELS.get(int(code), str(code))] = cnt
        years = np.array([d.year for d in panel.calendar])[rows]
        for year in sorted(set(years.tolist())):
            ym = years == year
            hb = has_bar[ym]
            tot_y = int(hb.sum())
            val_y = int((np.isfinite(ret[rows][ym]) & hb).sum()) if hb.any() else 0
            sel = (reason[rows][ym] == REASON_DELISTED_SETTLED) & hb
            susp = (reason[rows][ym] == REASON_SUSPENDED_AT_TARGET) & hb
            out["by_year"][str(year)] = {
                "observations": tot_y,
                "valid": val_y,
                "missing_ratio": round(1.0 - val_y / tot_y, 6) if tot_y else None,
                "delisted_settled": int(sel.sum()),
                "suspended_at_target": int(susp.sum()),
            }
        return out

    def diagnostics(self) -> dict[str, Any]:
        return {
            "config": self.config.to_dict(),
            "calendar_dates": self.panel.n_dates,
            "window_rows": int(len(self.panel.window_rows)),
            "benchmark_symbol": self.panel.benchmark_symbol,
            "note": (
                "close_to_close uses total-return adjusted closes; next-open conventions use "
                "adjusted open/close; execution_aware applies theoretical limit-up/limit-down "
                "approximations (recording coverage unknown historically), suspension/delisting "
                "rules and round-trip costs without lot-size or portfolio capital constraints."
            ),
        }
