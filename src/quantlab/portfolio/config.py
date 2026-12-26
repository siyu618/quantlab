"""Portfolio backtest and factor analysis configuration + deterministic hashing."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass, replace
from typing import Any

from quantlab.factors.registry import normalize_factor
from quantlab.strategies.registry import (
    normalize_strategy,
    strategy_spec,
    validate_config_fields,
)
from quantlab.symbols import normalize_symbol
from quantlab.timeutil import parse_date, to_iso

_MARKETS = ("SH", "SZ", "BJ")


def _norm_tuple_str(value: Any, name: str, *, upper: bool = True) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        items = [x.strip() for x in value.split(",") if x.strip()]
    else:
        items = [str(x).strip() for x in value if str(x).strip()]
    out = [x.upper() if upper else x for x in items]
    return tuple(sorted(set(out)))


@dataclass(frozen=True)
class PortfolioConfig:
    start_date: dt.date = dt.date(2016, 1, 1)
    end_date: dt.date = dt.date(2026, 12, 23)
    strategy: str = "cross_sectional_momentum"
    factor: str = ""
    lookback_days: int = 0  # 0 => factor's default window
    top_n: int = 20
    min_positions: int = 0  # 0 = no minimum; if fewer eligible names exist, skip the rebalance
    max_positions: int = 0  # 0 = no extra cap (top_n applies)
    weighting: str = "equal"  # equal | custom
    custom_weights: tuple[tuple[str, float], ...] = ()
    rebalance: str = "monthly"  # daily | weekly | monthly | every_n
    rebalance_every_n: int = 5
    rebalance_day_offset: int = 0  # Phase 3.3 offset audit: shift execution date forward N trading rows within the same period
    rebalance_anchor: str = "first"  # first | middle | last (monthly/period anchor)
    rebalance_months: tuple[int, ...] = ()  # non-empty: rebalance on first trading day of these calendar months (quarterly/semiannual/annual phase audit)
    max_weight: float = 0.10
    cash_buffer: float = 0.02
    initial_capital: float = 1_000_000.0
    commission_rate: float = 0.0003
    min_commission: float = 5.0
    stamp_duty_mode: str = "historical"  # historical | fixed | off
    stamp_duty_rate: float = 0.0005  # used when stamp_duty_mode=fixed
    transfer_fee_mode: str = "historical"  # historical | fixed | off
    transfer_fee_rate: float = 0.0  # used when transfer_fee_mode=fixed
    slippage_mode: str = "bps"  # bps | fixed | off
    slippage_bps: float = 2.0
    slippage_fixed: float = 0.0
    cost_multiplier: float = 1.0
    lot_size: int = 100
    board_lot_rules: bool = True  # STAR 200+1, BSE 100+1, main/ChiNext 100-lot
    fill_model: str = "open_full"  # open_full | prev_volume_cap | adv20_amount_cap
    max_participation: float = 0.10  # share of PRIOR-day volume/ADV20 when capped
    dividend_tax_rate: float = 0.0
    risk_free_rate: float = 0.0
    warmup_calendar_days: int = 0  # 0 => auto (max(120, 3 * window))
    benchmark_index: str = "000300"
    enforce_limit_status: bool = True
    limit_price_model: str = "recorded"  # recorded | theoretical | off
    exclude_st: bool = True
    st_covered_exchanges: tuple[str, ...] = ("SZ",)
    universe_mode: str = "research"  # research | strict
    markets: tuple[str, ...] = ("BJ", "SH", "SZ")
    boards: tuple[str, ...] = ()  # optional board subset: main | chinext | star | bse
    universe_symbols: tuple[str, ...] = ()  # optional custom universe subset
    min_listing_days: int = 0
    max_listing_days: int = 0  # 0 = no upper bound (Phase 3.3 age-bucket research)
    exclude_suspended: bool = True
    exclude_zero_volume: bool = True
    min_price: float = 0.0
    min_avg_amount_20: float = 0.0
    delisted_policy: str = "settle_last_close"  # settle_last_close | haircut | frozen_last_close | zero_write_off
    delisted_haircut: float = 0.0  # used when delisted_policy=settle_last_close or haircut
    stale_valuation_days: int = 0  # 0 = off; after N consecutive missing days apply stale_haircut
    stale_haircut: float = 0.0
    # ---- Phase 3.2 execution realism / risk controls ----------------------
    execution_schedule: str = "same_day"  # same_day | delay_1 | delay_2 | split_2 | split_3 | split_5
    impact_model: str = "none"  # none | sqrt  (pressure-test model: Y*sigma*sqrt(order_value/ADV20))
    impact_y: float = 0.0  # scenario coefficient Y for impact_model=sqrt (stress-test assumption)
    impact_sigma_window: int = 20  # trailing trading days for sigma/ADV20
    conservative_open: bool = False  # never treat full-day volume as open-auction capacity; limit-open blocks
    st_data_source: str = "legacy"  # legacy | bao | merged  (trading_status_history ST intervals)
    float_share_delay_days: int = 0  # Phase 3.3 PIT sensitivity: delay float/total share availability by N trading days
    filter_exclude_st_unknown: bool = False  # exclude stocks with unknown ST status (risk-filter layer)
    filter_exclude_long_suspension_run: int = 0  # exclude if >= N consecutive missing bars ...
    filter_exclude_long_suspension_lookback: int = 60  # ... within last L trading days
    buffer_exit_rank: int = 0  # rank buffer: keep held names while rank <= buffer_exit_rank
    min_hold_days: int = 0  # minimum holding period in trading days before selling
    max_turnover_per_rebalance: float = 0.0  # 0 = off; one-way turnover cap as fraction of equity
    t_plus_one: bool = True
    store_daily_positions: bool = True
    in_sample_start: dt.date | None = None
    in_sample_end: dt.date | None = None
    out_of_sample_start: dt.date | None = None
    out_of_sample_end: dt.date | None = None
    # ---- Phase 3.1 selection benchmark parameters -------------------------
    random_seed: int = 0  # deterministic seed for random / rank-band sampling
    rank_start: int = 0  # 1-based inclusive rank start (factor direction order)
    rank_end: int = 0  # 1-based inclusive rank end (0 => to the last eligible rank)
    rank_sample: str = "random"  # random | all (factor_rank_band)
    rank_group: int = 0  # 1-based group number (factor_quantile_group)
    rank_groups: int = 0  # number of equal-count groups (factor_quantile_group)
    # ---- Phase 3.2 selection extensions -----------------------------------
    top_percentile: float = 0.0  # 0 = off; select bottom/top p% of eligible instead of top_n
    match_variables: tuple[str, ...] = ()  # matched_random: PIT matching variables
    match_buckets: int = 5  # quantile buckets per numeric matching variable
    match_target_factor: str = ""  # matched_random target factor ("" => amount_mean_20 legacy); selects bottom top_n ascending
    match_method: str = "bucket"  # matched_random method: bucket | nearest
    match_max_distance: float = 0.0  # nearest matching: max normalized quantile distance (0 = unlimited)
    double_sort_primary_factor: str = ""  # double_sort: first sort factor
    double_sort_secondary_factor: str = ""  # double_sort: second sort factor
    double_sort_buckets: int = 5
    double_sort_primary_bucket: int = 1  # 1-based (1 = lowest factor value)
    double_sort_secondary_bucket: int = 1
    # Point-in-time risk filters applied to strategy selection (never future data).
    filter_exclude_reversal_top_n: int = 0  # exclude top-N largest 20d losers
    filter_exclude_reversal_top_pct: float = 0.0  # exclude largest pct (%) 20d losers
    filter_exclude_low_liquidity_pct: float = 0.0  # exclude lowest pct (%) avg amount20
    filter_exclude_high_volatility_pct: float = 0.0  # exclude highest pct (%) vol20
    filter_exclude_recent_gap_days: int = 0  # exclude missing bar within last N trading days
    filter_exclude_recent_resume_gap: int = 0  # exclude if >= G consecutive missing bars...
    filter_exclude_recent_resume_lookback: int = 60  # ...within last L trading days
    filter_exclude_decline_pct: float = 0.0  # exclude 20d decline > pct (%)
    filter_exclude_price_below: float = 0.0  # exclude signal-day close < price (risk filter layer)
    apply_risk_filters_to_benchmark: bool = False  # EW benchmark uses filtered universe

    def __post_init__(self) -> None:
        object.__setattr__(self, "strategy", normalize_strategy(self.strategy))
        object.__setattr__(self, "factor", normalize_factor(self.factor))
        if isinstance(self.start_date, str):
            object.__setattr__(self, "start_date", parse_date(self.start_date))
        if isinstance(self.end_date, str):
            object.__setattr__(self, "end_date", parse_date(self.end_date))
        validate_config_fields(self)
        spec = strategy_spec(self.strategy)
        if self.start_date > self.end_date:
            raise ValueError("start_date must be <= end_date")
        if self.rebalance not in (
            "daily", "weekly", "biweekly", "monthly", "quarterly", "semiannual", "annual", "every_n"
        ):
            raise ValueError(
                "rebalance must be daily|weekly|biweekly|monthly|quarterly|semiannual|annual|every_n"
            )
        if self.rebalance_every_n < 1:
            raise ValueError("rebalance_every_n must be >= 1")
        if self.rebalance_day_offset < 0:
            raise ValueError("rebalance_day_offset must be >= 0")
        if self.rebalance_anchor not in ("first", "middle", "last"):
            raise ValueError("rebalance_anchor must be first|middle|last")
        if isinstance(self.rebalance_months, list):
            object.__setattr__(self, "rebalance_months", tuple(int(x) for x in self.rebalance_months))
        if self.rebalance_months:
            rm = tuple(sorted({int(x) for x in self.rebalance_months}))
            if any(x < 1 or x > 12 for x in rm):
                raise ValueError("rebalance_months values must be in 1..12")
            object.__setattr__(self, "rebalance_months", rm)
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be > 0")
        if self.lot_size < 1:
            raise ValueError("lot_size must be >= 1")
        if self.top_n < 0:
            raise ValueError("top_n must be >= 0")
        if spec.requires_factor and self.top_n < 1 and spec.selection_mode not in (
            "factor_rank_band",
            "factor_quantile_group",
        ) and not (self.top_percentile > 0 and spec.selection_mode == "factor_top_k"):
            raise ValueError(f"strategy {self.strategy} requires top_n >= 1")
        if not (0 <= self.top_percentile <= 100):
            raise ValueError("top_percentile must be in [0, 100]")
        if self.top_percentile > 0 and self.top_n > 0:
            raise ValueError("use either top_n or top_percentile, not both")
        if self.top_percentile > 0 and spec.selection_mode != "factor_top_k":
            raise ValueError("top_percentile only applies to factor_top_k strategies")
        _allowed_match = {
            "market_cap", "float_market_cap", "log_market_cap", "log_float_market_cap",
            "free_float_market_cap", "raw_close", "log_price", "price_percentile",
            "volatility_20", "downside_volatility_20", "amount_mean_20", "amount_median_20",
            "amihud_20", "amihud_60", "turnover_mean_20", "turnover_mean_60", "industry",
            "listing_age",
        }
        mv = self.match_variables
        if isinstance(mv, str):
            mv = tuple(x.strip().lower() for x in mv.split(",") if x.strip())
        else:
            mv = tuple(sorted({str(x).strip().lower() for x in mv if str(x).strip()}))
        bad_mv = set(mv) - _allowed_match
        if bad_mv:
            raise ValueError(f"unsupported match_variables {sorted(bad_mv)}")
        object.__setattr__(self, "match_variables", mv)
        if spec.selection_mode == "matched_random" and not mv:
            raise ValueError("strategy matched_random requires match_variables")
        if spec.selection_mode != "matched_random" and mv:
            raise ValueError("match_variables only apply to matched_random")
        if not (2 <= self.match_buckets <= 100):
            raise ValueError("match_buckets must be in [2, 100]")
        if self.match_method not in ("bucket", "nearest"):
            raise ValueError("match_method must be bucket|nearest")
        if self.match_max_distance < 0:
            raise ValueError("match_max_distance must be >= 0")
        if self.match_target_factor:
            tf = normalize_factor(self.match_target_factor)
            object.__setattr__(self, "match_target_factor", tf)
            if tf == "free_float_market_cap":
                raise ValueError("free_float_market_cap is unavailable")
        pf = self.double_sort_primary_factor
        sf = self.double_sort_secondary_factor
        if pf:
            object.__setattr__(self, "double_sort_primary_factor", normalize_factor(pf))
        if sf:
            object.__setattr__(self, "double_sort_secondary_factor", normalize_factor(sf))
        if spec.selection_mode == "double_sort":
            if not self.double_sort_primary_factor or not self.double_sort_secondary_factor:
                raise ValueError("strategy double_sort requires primary and secondary factors")
            if not (2 <= self.double_sort_buckets <= 20):
                raise ValueError("double_sort_buckets must be in [2, 20]")
            if not (1 <= self.double_sort_primary_bucket <= self.double_sort_buckets):
                raise ValueError("double_sort_primary_bucket out of range")
            if not (1 <= self.double_sort_secondary_bucket <= self.double_sort_buckets):
                raise ValueError("double_sort_secondary_bucket out of range")
        elif pf or sf or self.double_sort_primary_bucket != 1 or self.double_sort_secondary_bucket != 1:
            raise ValueError("double_sort_* fields only apply to strategy double_sort")
        if spec.selection_mode in ("random_selection", "random_buy_and_hold") and self.top_n < 1:
            raise ValueError(f"strategy {self.strategy} requires top_n >= 1")
        if self.random_seed < 0:
            raise ValueError("random_seed must be >= 0")
        if self.rank_sample not in ("random", "all"):
            raise ValueError("rank_sample must be random|all")
        if spec.selection_mode == "factor_rank_band":
            if self.rank_start < 1 or (self.rank_end and self.rank_end < self.rank_start):
                raise ValueError("factor_rank_band requires 1 <= rank_start <= rank_end")
            if self.rank_sample == "random" and self.top_n < 1:
                raise ValueError("factor_rank_band with rank_sample=random requires top_n >= 1")
        elif self.rank_start or self.rank_end or self.rank_sample != "random":
            raise ValueError("rank_start/rank_end/rank_sample only apply to factor_rank_band")
        if spec.selection_mode == "factor_quantile_group":
            if self.rank_groups < 2 or not (1 <= self.rank_group <= self.rank_groups):
                raise ValueError("factor_quantile_group requires rank_groups >= 2 and 1 <= rank_group <= rank_groups")
        elif self.rank_group or self.rank_groups:
            raise ValueError("rank_group/rank_groups only apply to factor_quantile_group")
        if self.min_positions < 0 or self.max_positions < 0:
            raise ValueError("min_positions and max_positions must be >= 0")
        if self.min_positions and self.max_positions and self.min_positions > self.max_positions:
            raise ValueError("min_positions must be <= max_positions")
        if self.max_positions and spec.requires_factor and self.top_n > self.max_positions:
            object.__setattr__(self, "top_n", self.max_positions)
        if self.weighting not in ("equal", "custom"):
            raise ValueError("weighting must be equal|custom")
        cw = self.custom_weights
        if isinstance(cw, dict):
            cw = tuple(cw.items())
        norm_weights: dict[str, float] = {}
        for sym_raw, w_raw in (cw or ()):
            try:
                sym = normalize_symbol(str(sym_raw))
                w = float(w_raw)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"invalid custom weight entry {sym_raw!r}: {w_raw!r}") from exc
            if w < 0 or w != w:
                raise ValueError(f"custom weight for {sym} must be a finite number >= 0")
            norm_weights[sym] = w
        object.__setattr__(
            self, "custom_weights", tuple(sorted(norm_weights.items()))
        )
        if spec.selection_mode == "custom_weights":
            if not norm_weights:
                raise ValueError("strategy custom_weights requires non-empty portfolio.weights")
            if sum(norm_weights.values()) <= 0:
                raise ValueError("custom weights must sum to > 0")
            if self.weighting != "custom":
                object.__setattr__(self, "weighting", "custom")
        elif self.weighting == "custom":
            raise ValueError(
                "weighting=custom requires strategy name 'custom_weights' (or omit; use top_k strategies for equal weight)"
            )
        elif norm_weights:
            raise ValueError("portfolio.weights requires strategy custom_weights and weighting=custom")
        if norm_weights and sum(norm_weights.values()) > 1.0 - self.cash_buffer + 1e-9:
            raise ValueError(
                "custom weights sum exceeds 1 - cash_buffer "
                f"({sum(norm_weights.values()):.6f} > {1.0 - self.cash_buffer:.6f})"
            )
        if self.fill_model not in ("open_full", "prev_volume_cap", "adv20_amount_cap"):
            raise ValueError("fill_model must be open_full|prev_volume_cap|adv20_amount_cap")
        if self.fill_model != "open_full" and not (0 < self.max_participation <= 1):
            raise ValueError(
                "max_participation must be in (0, 1] when fill_model caps participation"
            )
        if self.execution_schedule not in ("same_day", "delay_1", "delay_2", "split_2", "split_3", "split_5"):
            raise ValueError(
                "execution_schedule must be same_day|delay_1|delay_2|split_2|split_3|split_5"
            )
        if self.impact_model not in ("none", "sqrt"):
            raise ValueError("impact_model must be none|sqrt")
        if self.impact_y < 0:
            raise ValueError("impact_y must be >= 0")
        if self.impact_sigma_window < 2:
            raise ValueError("impact_sigma_window must be >= 2")
        if self.float_share_delay_days < 0:
            raise ValueError("float_share_delay_days must be >= 0")
        if self.st_data_source not in ("legacy", "bao", "merged"):
            raise ValueError("st_data_source must be legacy|bao|merged")
        if self.filter_exclude_long_suspension_run < 0:
            raise ValueError("filter_exclude_long_suspension_run must be >= 0")
        if self.filter_exclude_long_suspension_lookback < 1:
            raise ValueError("filter_exclude_long_suspension_lookback must be >= 1")
        if self.buffer_exit_rank < 0:
            raise ValueError("buffer_exit_rank must be >= 0")
        if self.min_hold_days < 0:
            raise ValueError("min_hold_days must be >= 0")
        if self.max_turnover_per_rebalance < 0 or self.max_turnover_per_rebalance > 1:
            raise ValueError("max_turnover_per_rebalance must be in [0, 1]")
        if self.lookback_days < 0:
            raise ValueError("lookback_days must be >= 0")
        if not (0 < self.max_weight <= 1):
            raise ValueError("max_weight must be in (0, 1]")
        if not (0 <= self.cash_buffer < 1):
            raise ValueError("cash_buffer must be in [0, 1)")
        for name in (
            "commission_rate",
            "min_commission",
            "stamp_duty_rate",
            "transfer_fee_rate",
            "slippage_bps",
            "slippage_fixed",
            "dividend_tax_rate",
            "risk_free_rate",
        ):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")
        if self.cost_multiplier < 0:
            raise ValueError("cost_multiplier must be >= 0")
        if self.stamp_duty_mode not in ("historical", "fixed", "off"):
            raise ValueError("stamp_duty_mode must be historical|fixed|off")
        if self.transfer_fee_mode not in ("historical", "fixed", "off"):
            raise ValueError("transfer_fee_mode must be historical|fixed|off")
        if self.slippage_mode not in ("bps", "fixed", "off"):
            raise ValueError("slippage_mode must be bps|fixed|off")
        if self.warmup_calendar_days < 0:
            raise ValueError("warmup_calendar_days must be >= 0")
        if self.limit_price_model not in ("recorded", "theoretical", "off"):
            raise ValueError("limit_price_model must be recorded|theoretical|off")
        if not self.enforce_limit_status:
            object.__setattr__(self, "limit_price_model", "off")
        elif self.limit_price_model == "off":
            object.__setattr__(self, "enforce_limit_status", False)
        if self.universe_mode not in ("research", "strict"):
            raise ValueError("universe_mode must be research|strict")
        if self.delisted_policy not in (
            "settle_last_close",
            "frozen_last_close",
            "haircut",
            "zero_write_off",
        ):
            raise ValueError(
                "delisted_policy must be settle_last_close|frozen_last_close|haircut|zero_write_off"
            )
        if not (0 <= self.delisted_haircut <= 1):
            raise ValueError("delisted_haircut must be in [0, 1]")
        if self.stale_valuation_days < 0:
            raise ValueError("stale_valuation_days must be >= 0")
        if not (0 <= self.stale_haircut <= 1):
            raise ValueError("stale_haircut must be in [0, 1]")
        if self.min_listing_days < 0:
            raise ValueError("min_listing_days must be >= 0")
        if self.max_listing_days < 0:
            raise ValueError("max_listing_days must be >= 0")
        if self.max_listing_days > 0 and self.max_listing_days < self.min_listing_days:
            raise ValueError("max_listing_days must be >= min_listing_days")
        if self.min_price < 0 or self.min_avg_amount_20 < 0:
            raise ValueError("min_price and min_avg_amount_20 must be >= 0")
        if self.filter_exclude_reversal_top_n < 0:
            raise ValueError("filter_exclude_reversal_top_n must be >= 0")
        for name in (
            "filter_exclude_reversal_top_pct",
            "filter_exclude_low_liquidity_pct",
            "filter_exclude_high_volatility_pct",
            "filter_exclude_decline_pct",
        ):
            v = getattr(self, name)
            if v < 0 or v > 100:
                raise ValueError(f"{name} must be in [0, 100]")
        if self.filter_exclude_recent_gap_days < 0:
            raise ValueError("filter_exclude_recent_gap_days must be >= 0")
        if self.filter_exclude_price_below < 0:
            raise ValueError("filter_exclude_price_below must be >= 0")
        if self.filter_exclude_recent_resume_gap < 0 or self.filter_exclude_recent_resume_lookback < 1:
            raise ValueError("recent resume filter gap must be >= 0 and lookback >= 1")
        if self.filter_exclude_recent_resume_gap > 0 and (
            self.filter_exclude_recent_resume_gap
            > self.filter_exclude_recent_resume_lookback
        ):
            raise ValueError("recent resume gap cannot exceed lookback")
        object.__setattr__(self, "markets", _norm_tuple_str(self.markets, "markets"))
        if not self.markets:
            object.__setattr__(self, "markets", _MARKETS)
        bad = set(self.markets) - set(_MARKETS)
        if bad:
            raise ValueError(f"unsupported markets {sorted(bad)}; allowed {list(_MARKETS)}")
        boards = _norm_tuple_str(self.boards, "boards", upper=False)
        bad_boards = set(boards) - {"main", "chinext", "star", "bse"}
        if bad_boards:
            raise ValueError(
                f"unsupported boards {sorted(bad_boards)}; allowed main,chinext,star,bse"
            )
        object.__setattr__(self, "boards", boards)
        syms = _norm_tuple_str(self.universe_symbols, "universe_symbols", upper=False)
        if syms:
            syms = tuple(sorted({normalize_symbol(s) for s in syms}))
        object.__setattr__(self, "universe_symbols", syms)
        object.__setattr__(
            self, "st_covered_exchanges", _norm_tuple_str(self.st_covered_exchanges, "st_covered_exchanges")
        )
        for key in (
            "in_sample_start",
            "in_sample_end",
            "out_of_sample_start",
            "out_of_sample_end",
        ):
            val = getattr(self, key)
            if isinstance(val, str) and val.strip():
                object.__setattr__(self, key, parse_date(val))
            elif isinstance(val, str):
                object.__setattr__(self, key, None)
        for a, b, label in (
            (self.in_sample_start, self.in_sample_end, "in_sample"),
            (self.out_of_sample_start, self.out_of_sample_end, "out_of_sample"),
        ):
            if (a is None) != (b is None):
                raise ValueError(f"{label}_start and {label}_end must both be set or both null")
            if a is not None and b is not None and a > b:
                raise ValueError(f"{label}_start must be <= {label}_end")
        idx = str(self.benchmark_index or "").strip()
        if idx.lower() in {"", "none", "null"}:
            object.__setattr__(self, "benchmark_index", "")
        else:
            object.__setattr__(self, "benchmark_index", normalize_symbol(idx))
        self._validate_market_subset()

    def _validate_market_subset(self) -> None:  # pragma: no cover - normalisation safety
        if "SH" in self.markets and "SZ" in self.markets and len(self.markets) == 2:
            return

    @property
    def effective_warmup_calendar_days(self) -> int:
        if self.warmup_calendar_days > 0:
            return self.warmup_calendar_days
        return max(120, 3 * max(self.lookback_days, 20))

    @property
    def effective_delisted_haircut(self) -> float:
        if self.delisted_policy == "zero_write_off":
            return 1.0
        if self.delisted_policy in ("haircut", "settle_last_close"):
            return float(self.delisted_haircut)
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for key in (
            "start_date",
            "end_date",
            "in_sample_start",
            "in_sample_end",
            "out_of_sample_start",
            "out_of_sample_end",
        ):
            if d.get(key) is not None:
                d[key] = to_iso(d[key])[:10]
        for key in ("markets", "boards", "universe_symbols", "st_covered_exchanges"):
            d[key] = list(d[key])
        d["custom_weights"] = {k: v for k, v in d.get("custom_weights", ())}
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PortfolioConfig:
        data = dict(data)
        for key in (
            "start_date",
            "end_date",
            "in_sample_start",
            "in_sample_end",
            "out_of_sample_start",
            "out_of_sample_end",
        ):
            if key in data and isinstance(data[key], str):
                data[key] = parse_date(data[key]) if data[key].strip() else None
        cw = data.get("custom_weights")
        if isinstance(cw, dict):
            data["custom_weights"] = tuple(sorted(cw.items()))
        elif isinstance(cw, list):
            data["custom_weights"] = tuple((str(a), float(b)) for a, b in cw)
        return cls(**data)

    def with_updates(self, **kwargs: Any) -> PortfolioConfig:
        return replace(self, **kwargs)

    def config_hash(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class FactorComputeConfig:
    start_date: dt.date = dt.date(2016, 1, 1)
    end_date: dt.date = dt.date(2026, 12, 23)
    factor: str = "reversal_20"
    lookback_days: int = 0
    min_observations: int | None = None
    warmup_calendar_days: int = 0
    use_cache: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "factor", normalize_factor(self.factor))
        if not self.factor:
            raise ValueError("factor is required")
        from quantlab.factors.registry import factor_spec

        fspec = factor_spec(self.factor)
        if isinstance(self.start_date, str):
            object.__setattr__(self, "start_date", parse_date(self.start_date))
        if isinstance(self.end_date, str):
            object.__setattr__(self, "end_date", parse_date(self.end_date))
        if self.lookback_days <= 0:
            object.__setattr__(self, "lookback_days", fspec.window)
        elif self.lookback_days != fspec.window:
            raise ValueError(
                f"lookback_days {self.lookback_days} conflicts with factor {self.factor} "
                f"default window {fspec.window}"
            )
        if self.start_date > self.end_date:
            raise ValueError("start_date must be <= end_date")
        if self.warmup_calendar_days < 0:
            raise ValueError("warmup_calendar_days must be >= 0")
        if self.min_observations is not None and not (
            1 <= self.min_observations <= self.lookback_days
        ):
            raise ValueError("min_observations must be in [1, lookback_days]")

    @property
    def effective_warmup_calendar_days(self) -> int:
        if self.warmup_calendar_days > 0:
            return self.warmup_calendar_days
        return max(120, 3 * max(self.lookback_days, 20))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["start_date"] = to_iso(self.start_date)[:10]
        d["end_date"] = to_iso(self.end_date)[:10]
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FactorComputeConfig:
        data = dict(data)
        for key in ("start_date", "end_date"):
            if key in data and isinstance(data[key], str):
                data[key] = parse_date(data[key])
        return cls(**data)

    def config_hash(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class FactorAnalysisConfig:
    start_date: dt.date = dt.date(2016, 1, 1)
    end_date: dt.date = dt.date(2026, 12, 23)
    factor: str = "momentum_20"
    lookback_days: int = 0  # 0 => factor default window
    horizon_days: int = 5
    sample: str = "monthly"
    quantiles: int = 5
    warmup_calendar_days: int = 0
    min_observations: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "factor", normalize_factor(self.factor))
        if not self.factor:
            raise ValueError("factor is required for factor analysis")
        from quantlab.factors.registry import factor_spec

        fspec = factor_spec(self.factor)
        if isinstance(self.start_date, str):
            object.__setattr__(self, "start_date", parse_date(self.start_date))
        if isinstance(self.end_date, str):
            object.__setattr__(self, "end_date", parse_date(self.end_date))
        if self.lookback_days <= 0:
            object.__setattr__(self, "lookback_days", fspec.window)
        elif self.lookback_days != fspec.window:
            raise ValueError(
                f"lookback_days {self.lookback_days} conflicts with factor {self.factor} "
                f"default window {fspec.window}"
            )
        if self.start_date > self.end_date:
            raise ValueError("start_date must be <= end_date")
        if self.lookback_days < 1:
            raise ValueError("lookback_days must be >= 1")
        if self.horizon_days < 1:
            raise ValueError("horizon_days must be >= 1")
        if self.sample not in ("weekly", "monthly"):
            raise ValueError("sample must be weekly|monthly")
        if self.quantiles < 2:
            raise ValueError("quantiles must be >= 2")
        if self.warmup_calendar_days < 0:
            raise ValueError("warmup_calendar_days must be >= 0")
        if self.min_observations is not None and not (
            1 <= self.min_observations <= self.lookback_days
        ):
            raise ValueError("min_observations must be in [1, lookback_days]")

    @property
    def effective_warmup_calendar_days(self) -> int:
        if self.warmup_calendar_days > 0:
            return self.warmup_calendar_days
        return max(120, 3 * max(self.lookback_days, 20))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["start_date"] = to_iso(self.start_date)[:10]
        d["end_date"] = to_iso(self.end_date)[:10]
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FactorAnalysisConfig:
        data = dict(data)
        for key in ("start_date", "end_date"):
            if key in data and isinstance(data[key], str):
                data[key] = parse_date(data[key])
        return cls(**data)

    def config_hash(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
