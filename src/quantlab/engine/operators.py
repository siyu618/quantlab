"""Unified operator registry for the Phase 4.1 generic research engine.

One registry for data, universe, time-series, cross-section, arithmetic, alpha,
portfolio, execution, analytics and validation operators.  Each entry carries:
name, category, version, description, input/output schema, param schema, data
and time dependencies, cache policy, resource estimate, reproducibility
requirements, examples, and an ``available`` flag with a reason when not wired.

Time-series/cross-section/arithmetic entries are derived from
``quantlab.engine.expressions.FUNCTIONS`` (single source of truth) and reuse the
existing factor library (``existing_factor``), portfolio engine, benchmark,
bias-audit, quality-gate and Phase 4 infrastructure.  Unimplemented capabilities
are registered ``available=False`` and referencing them fails capability
resolution with ``UNSUPPORTED_CAPABILITY`` (never a fake empty implementation).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from quantlab.engine.expressions import FUNCTIONS as EXPR_FUNCTIONS

REGISTRY_VERSION = "1"


@dataclass(frozen=True)
class OperatorSpec:
    name: str
    category: str
    version: str
    description: str
    inputs: dict[str, str]
    outputs: dict[str, str]
    params: dict[str, Any]
    data_deps: tuple[str, ...] = ()
    time_deps: dict[str, Any] = field(default_factory=dict)
    cache_policy: str = "content_addressed"
    resource_estimate: dict[str, Any] = field(default_factory=dict)
    reproducibility: dict[str, Any] = field(default_factory=dict)
    examples: tuple[dict[str, Any], ...] = ()
    available: bool = True
    unavailable_reason: str | None = None
    implementation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category,
            "version": self.version,
            "description": self.description,
            "inputs": dict(self.inputs),
            "outputs": dict(self.outputs),
            "params": dict(self.params),
            "data_deps": list(self.data_deps),
            "time_deps": dict(self.time_deps),
            "cache_policy": self.cache_policy,
            "resource_estimate": dict(self.resource_estimate),
            "reproducibility": dict(self.reproducibility),
            "examples": [dict(x) for x in self.examples],
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "implementation": self.implementation,
        }


class OperatorRegistry:
    def __init__(self) -> None:
        self._ops: dict[str, OperatorSpec] = {}

    def register(self, op: OperatorSpec, *, overwrite: bool = False) -> None:
        if op.name in self._ops and not overwrite:
            raise ValueError(f"operator {op.name!r} already registered")
        if op.category not in _CATEGORIES:
            raise ValueError(f"unknown operator category {op.category!r}")
        self._ops[op.name] = op

    def get(self, name: str) -> OperatorSpec:
        if name not in self._ops:
            raise KeyError(f"unknown operator {name!r}")
        return self._ops[name]

    def has(self, name: str) -> bool:
        return name in self._ops

    def list(self, *, category: str | None = None, available: bool | None = None) -> list[dict[str, Any]]:
        out = []
        for op in sorted(self._ops.values(), key=lambda o: (o.category, o.name)):
            if category is not None and op.category != category:
                continue
            if available is not None and op.available != available:
                continue
            out.append(op.to_dict())
        return out

    def search(self, query: str, *, category: str | None = None) -> list[dict[str, Any]]:
        q = query.strip().lower()
        if not q:
            return self.list(category=category)
        out = []
        for op in sorted(self._ops.values(), key=lambda o: (o.category, o.name)):
            if category is not None and op.category != category:
                continue
            blob = f"{op.name} {op.category} {op.description}".lower()
            if q in blob:
                out.append(op.to_dict())
        return out

    def describe(self, name: str) -> dict[str, Any]:
        return self.get(name).to_dict()

    def examples(self, name: str | None = None) -> list[dict[str, Any]]:
        if name is not None:
            op = self.get(name)
            return [{"operator": op.name, **ex} for ex in op.examples]
        out = []
        for op in sorted(self._ops.values(), key=lambda o: (o.category, o.name)):
            for ex in op.examples:
                out.append({"operator": op.name, **ex})
        return out

    def categories(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for op in self._ops.values():
            out[op.category] = out.get(op.category, 0) + 1
        return dict(sorted(out.items()))

    def summary(self) -> dict[str, Any]:
        all_ops = list(self._ops.values())
        avail = [o for o in all_ops if o.available]
        return {
            "registry_version": REGISTRY_VERSION,
            "n_operators": len(all_ops),
            "n_available": len(avail),
            "n_unavailable": len(all_ops) - len(avail),
            "categories": self.categories(),
            "available_by_category": {
                c: sum(1 for o in avail if o.category == c) for c in _CATEGORIES
            },
        }


_CATEGORIES = (
    "data", "universe", "time_series", "cross_section", "arithmetic", "alpha",
    "portfolio", "execution", "analytics", "validation",
)

REGISTRY = OperatorRegistry()


def _op(
    name: str, category: str, description: str, *, inputs: dict[str, str] | None = None,
    outputs: dict[str, str] | None = None, params: dict[str, Any] | None = None,
    data_deps: tuple[str, ...] = (), time_deps: dict[str, Any] | None = None,
    cache_policy: str = "content_addressed", resource_estimate: dict[str, Any] | None = None,
    reproducibility: dict[str, Any] | None = None, examples: list[dict[str, Any]] | None = None,
    available: bool = True, unavailable_reason: str | None = None, implementation: str = "",
    version: str = "1",
) -> None:
    REGISTRY.register(OperatorSpec(
        name=name, category=category, version=version, description=description,
        inputs=inputs or {}, outputs=outputs or {}, params=params or {},
        data_deps=data_deps, time_deps=time_deps or {}, cache_policy=cache_policy,
        resource_estimate=resource_estimate or {"relative": "medium"},
        reproducibility=reproducibility or {"deterministic": True, "seed_required": False},
        examples=tuple(examples or ()), available=available,
        unavailable_reason=unavailable_reason, implementation=implementation,
    ))


# ---------------------------------------------------------------- data
_op("load_market_data", "data", "Load daily PIT panel (bars, calendar, universe, ST, industry, share references) once per process.",
    outputs={"panel": "LLResearchPanel"}, params={"dataset": "stock_bars", "version": "str", "start": "date", "end": "date", "warmup_days": "int", "markets": "list[str]", "float_shares_overlay": "bool"},
    data_deps=("stock_bars", "trade_calendar", "stock_list", "delistings", "st_status", "industry_csrc", "share_capital", "float_shares_daily"),
    time_deps={"lookback_calendar_days": "warmup_days", "future_data": False}, cache_policy="process_local",
    resource_estimate={"relative": "high", "note": "loads daily matrices once; shared by all experiments"},
    examples=[{"spec": "spec.data"}, {"call": "load_research_panel(store, ...)"}], implementation="quantlab.experiments.low_liquidity_research.load_research_panel")
_op("load_adjusted_prices", "data", "Total-return adjusted close/open (corporate actions + dividends) for features/signals; raw prices remain for execution.",
    outputs={"close": "series", "open": "series"}, params={}, data_deps=("stock_bars", "adj_factors", "stock_dividends"),
    time_deps={"available_at": "close t"}, examples=[{"expr": "close"}, {"expr": "daily_return"}], implementation="quantlab.engine.expressions:close,adj_open")
_op("load_market_cap", "data", "PIT total / float market capitalization from share reference (available_date join; float overlay labelled estimated).",
    outputs={"market_cap": "series", "float_market_cap": "series"}, params={"overlay": "bool"}, data_deps=("stock_bars", "share_capital", "float_shares_daily"),
    time_deps={"available_at": "close t (PIT available_date join)"}, examples=[{"expr": "log_market_cap"}], implementation="quantlab.factors.compute_engine:market_cap")
_op("load_industry", "data", "PIT CSRC industry category snapshots (then-known snapshot in force on t).",
    outputs={"industry": "category"}, params={}, data_deps=("industry_csrc",), time_deps={"available_at": "snapshot in force on t"},
    examples=[{"expr": "neutralize(x, industry)"}], implementation="quantlab.engine.expressions:industry")
_op("load_benchmark", "data", "Benchmark series: theoretical EW (independent), CSI price indices, tradable EW, random, matched random, cash.",
    outputs={"benchmark": "nav series"}, params={"name": "str"}, data_deps=("stock_bars", "adj_factors", "stock_dividends", "index_bars", "trade_calendar"),
    examples=[{"name": "theoretical_equal_weight"}, {"name": "csi500"}], implementation="quantlab.agent.benchmark")
_op("data_coverage", "data", "Warehouse dataset coverage/version summary without dumping raw OHLCV.",
    outputs={"coverage": "json"}, params={}, data_deps=("stock_bars", "trade_calendar"),
    examples=[{"cli": "quantlab data coverage --report"}], implementation="quantlab.data.audit")
_op("data_audit", "data", "Warehouse data audit (row counts, symbols, date range, gaps, data version).",
    outputs={"audit": "json"}, params={}, data_deps=("stock_bars", "trade_calendar", "stock_list"),
    examples=[{"cli": "quantlab data audit"}], implementation="quantlab.engine.executor:ResearchExecutor.ensure_data_node")

# ---------------------------------------------------------------- universe
_op("filter_market", "universe", "Filter universe by exchange market (SH/SZ) and optional board subset.",
    inputs={"universe": "mask"}, outputs={"universe": "mask"}, params={"markets": "list[SH,SZ]", "boards": "list[str]"},
    data_deps=("stock_list",), examples=[{"markets": ["SH", "SZ"]}], implementation="PortfolioConfig.markets/boards")
_op("filter_st", "universe", "Exclude known ST names; st_mode=research keeps unknown ST (SH/BJ legacy gap), strict excludes unknown.",
    inputs={"universe": "mask"}, outputs={"universe": "mask"}, params={"exclude_st": "bool", "st_mode": "research|strict"},
    data_deps=("st_status", "trading_status_history"), examples=[{"exclude_st": True, "st_mode": "research"}],
    implementation="PortfolioConfig.exclude_st/filter_exclude_st_unknown")
_op("filter_suspended", "universe", "Exclude suspended / zero-volume names and non-positive price bars at signal/execution.",
    inputs={"universe": "mask"}, outputs={"universe": "mask"}, params={"exclude_suspended": "bool", "exclude_zero_volume": "bool"},
    data_deps=("stock_bars",), examples=[{"exclude_suspended": True}], implementation="PortfolioConfig.exclude_suspended/exclude_zero_volume")
_op("filter_listing_age", "universe", "Minimum/maximum listing age in trading days (min_listing_days default 250).",
    inputs={"universe": "mask"}, outputs={"universe": "mask"}, params={"min_listing_days": "int", "max_listing_days": "int"},
    data_deps=("stock_list", "trade_calendar"), examples=[{"min_listing_days": 250}], implementation="PortfolioConfig.min_listing_days/max_listing_days")
_op("filter_liquidity", "universe", "Minimum price and 20-day average traded amount filter (engine universe filter).",
    inputs={"universe": "mask"}, outputs={"universe": "mask"}, params={"min_price": "float", "min_avg_amount_20": "float"},
    data_deps=("stock_bars",), examples=[{"min_avg_amount_20": 20000000}], implementation="PortfolioConfig.min_price/min_avg_amount_20")
_op("filter_market_cap", "universe", "Selection-layer market cap bounds applied to signal panel (PIT market cap; NaN outside bounds).",
    inputs={"universe": "mask", "signal": "series"}, outputs={"signal": "series"}, params={"min_market_cap": "float", "max_market_cap": "float"},
    data_deps=("stock_bars", "share_capital"), examples=[{"min_market_cap": 5e9}], implementation="quantlab.engine.executor:ResearchExecutor._override_panel")
_op("intersection", "universe", "Intersection of universe masks / eligible sets in order.",
    inputs={"masks": "list[mask]"}, outputs={"mask": "mask"}, params={}, examples=[{"masks": ["market", "st", "age"]}],
    implementation="quantlab.portfolio.engine:_eligible_mask")

# ------------------------------------------- expression-derived categories
_EXPR_CATEGORY_MAP = {"time_series": "time_series", "cross_section": "cross_section", "arithmetic": "arithmetic"}
_PARAM_DOC = {"window": "int (trailing trading-day rows)", "min_observations": "int", "n": "int", "ddof": "int", "rank": "bool", "min_names": "int", "scale": "float", "groups": "int", "lower": "float", "upper": "float"}
for _fname, _fs in EXPR_FUNCTIONS.items():
    if _fname == "existing_factor":
        continue
    _params = {}
    for _pk, _pv in _fs.params.items():
        _params[_pk] = {
            "type": _pv["type"], "default": _pv["default"],
            "min": _pv["min"], "max": _pv["max"],
        }
    _examples = []
    if _fname == "rolling_std":
        _examples.append({"expr": "rolling_std(daily_return, 20)"})
    elif _fname == "pct_change":
        _examples.append({"expr": "pct_change(close, 20)"})
    elif _fname == "rolling_corr":
        _examples.append({"expr": "rolling_corr(daily_return, volume, 20)"})
    elif _fname == "neutralize":
        _examples.append({"expr": "neutralize(negate(pct_change(close, 20)), log(market_cap))"})
    elif _fname == "rank":
        _examples.append({"expr": "rank(rolling_std(daily_return, 20))"})
    _op(
        _fname, _EXPR_CATEGORY_MAP[_fs.category],
        _fs.description,
        inputs={a: "series|scalar" for a in _fs.args},
        outputs={"series": "series|scalar"},
        params=_params,
        time_deps={"trailing_only": True, "window": "params.window"} if _fs.category == "time_series" else {"cross_sectional": _fs.category == "cross_section"},
        examples=_examples,
        implementation="quantlab.engine.expressions:Evaluator",
    )

# ---------------------------------------------------------------- alpha
_op("existing_factor", "alpha", "Registered factor library factor (39+ built-in factors with metadata + implementation hash) evaluated on the PIT panel.",
    inputs={}, outputs={"series": "series"}, params={"factor": "str", "window_mode": "trading_days", "min_observations": "int"},
    data_deps=("stock_bars", "adj_factors", "stock_dividends", "share_capital", "float_shares_daily", "industry_csrc"),
    examples=[{"op": "existing_factor", "factor": "volatility_20"}, {"op": "existing_factor", "factor": "amihud_20"}],
    implementation="quantlab.factors.compute_engine:compute_factor_panel_ex")
_op("equal_weight_factor", "alpha", "Equal-weight combination of cross-sectional ranked features via composable expressions.",
    inputs={"features": "list[series]"}, outputs={"signal": "series"}, params={"direction": "list"}, cache_policy="content_addressed",
    examples=[{"expression": "add(rank(vol_20), rank(reversal_20))"}], available=False,
    unavailable_reason="no dedicated Spec V2 alpha-combiner keyword; equivalent result is expressible in feature expressions via add(rank(f1), rank(f2)) (documented expression operators)",
    implementation="quantlab.engine.expressions:add,rank")
_op("rank_weight", "alpha", "Weights proportional to cross-sectional rank of each component signal.",
    inputs={"features": "series"}, outputs={"weights": "series"}, params={}, examples=[{"expression": "rank(x)"}],
    available=False, unavailable_reason="rank weighting is available as the composable expression operator rank(x); no separate signal-combiner keyword is wired",
    implementation="quantlab.engine.expressions:rank")
_op("ic_weight", "alpha", "IC-weighted factor combination (requires walk-forward training-window IC weights).",
    inputs={"features": "list[series]"}, outputs={"signal": "series"}, params={"train_window": "int"}, examples=[],
    available=False, unavailable_reason="IC dynamic weighting requires per-window training pipeline; not wired as a generic operator (Phase 3.5 alpha pipeline has study-specific implementation)")
_op("icir_weight", "alpha", "ICIR-weighted factor combination (walk-forward training-window ICIR weights).",
    inputs={"features": "list[series]"}, outputs={"signal": "series"}, params={"train_window": "int"}, examples=[],
    available=False, unavailable_reason="ICIR dynamic weighting requires per-window training pipeline; not wired as a generic operator")
_op("linear_regression", "alpha", "Cross-sectional / time-series linear regression predictor.",
    inputs={"features": "matrix"}, outputs={"prediction": "series"}, params={"train_window": "int"}, examples=[],
    available=False, unavailable_reason="generic rolling regression training pipeline not wired (Phase 3.5 ML pipeline is study-specific)")
_op("ridge", "alpha", "Ridge regression predictor (Phase 3.5 alpha.ml has a walk-forward implementation).",
    inputs={"features": "matrix"}, outputs={"prediction": "series"}, params={"alpha": "float", "train_window": "int"}, examples=[],
    available=False, unavailable_reason="implementation exists in quantlab.alpha.ml for Phase 3.5 walk-forward pipeline; not yet adapted to the generic operator interface")
_op("lasso", "alpha", "Lasso regression predictor.",
    inputs={"features": "matrix"}, outputs={"prediction": "series"}, params={"alpha": "float"}, examples=[],
    available=False, unavailable_reason="no generic rolling lasso training pipeline implemented")
_op("elasticnet", "alpha", "Elastic net regression predictor.",
    inputs={"features": "matrix"}, outputs={"prediction": "series"}, params={"alpha": "float", "l1_ratio": "float"}, examples=[],
    available=False, unavailable_reason="no generic rolling elastic-net training pipeline implemented")
_op("lightgbm", "alpha", "LightGBM predictor (Phase 3.5 alpha.ml has a study-specific implementation).",
    inputs={"features": "matrix"}, outputs={"prediction": "series"}, params={"n_estimators": "int", "learning_rate": "float"}, examples=[],
    available=False, unavailable_reason="implementation exists in quantlab.alpha.ml (Phase 3.5 pipeline); not yet adapted to the generic operator interface")

# ---------------------------------------------------------------- portfolio
_op("top_n", "portfolio", "Long top-N names by signal order (direction applied), equal weight.",
    inputs={"signal": "series"}, outputs={"holdings": "list[symbol]"}, params={"top_n": "int", "direction": "ascending|descending"},
    examples=[{"method": "top_n", "top_n": 30}], implementation="quantlab.portfolio.engine:strategy single_factor_top/bottom")
_op("bottom_n", "portfolio", "Long bottom-N names by signal order (opposite of top_n), equal weight.",
    inputs={"signal": "series"}, outputs={"holdings": "list[symbol]"}, params={"top_n": "int"}, examples=[{"method": "bottom_n", "top_n": 30}],
    implementation="quantlab.portfolio.engine:strategy single_factor_top/bottom")
_op("quantile_select", "portfolio", "Select top fraction of eligible names (top_percentile).",
    inputs={"signal": "series"}, outputs={"holdings": "list[symbol]"}, params={"quantile": "float"}, examples=[{"method": "quantile_select", "quantile": 0.1}],
    implementation="PortfolioConfig.top_percentile")
_op("equal_weight", "portfolio", "Equal-weight allocation with max position weight and cash buffer.",
    inputs={"holdings": "list[symbol]"}, outputs={"weights": "dict"}, params={"max_weight": "float", "cash_buffer": "float"},
    examples=[{"weighting": "equal_weight"}], implementation="quantlab.portfolio.config:weighting=equal")
_op("inverse_volatility", "portfolio", "Inverse-volatility weighting per rebalance.",
    inputs={"holdings": "list[symbol]"}, outputs={"weights": "dict"}, params={"vol_window": "int"}, examples=[],
    available=False, unavailable_reason="dynamic per-rebalance weighting not supported by the portfolio engine (only static custom weights exist)")
_op("minimum_variance", "portfolio", "Minimum-variance optimized weights (optimization module exists for static covariance).",
    inputs={"holdings": "list[symbol]", "covariance": "matrix"}, outputs={"weights": "dict"}, params={}, examples=[],
    available=False, unavailable_reason="quantlab.optimization.minimum_variance accepts a static covariance estimate; no per-rebalance dynamic weight panel is wired into execution")
_op("risk_parity", "portfolio", "Risk parity weights (optimization module exists for static covariance).",
    inputs={"holdings": "list[symbol]", "covariance": "matrix"}, outputs={"weights": "dict"}, params={}, examples=[],
    available=False, unavailable_reason="quantlab.optimization.risk_parity accepts a static covariance estimate; no per-rebalance dynamic weight panel is wired into execution")
_op("mean_variance", "portfolio", "Mean-variance optimized weights (optimization module exists for static inputs).",
    inputs={"expected_returns": "series", "covariance": "matrix"}, outputs={"weights": "dict"}, params={"risk_aversion": "float", "max_weight": "float"}, examples=[],
    available=False, unavailable_reason="quantlab.optimization.mean_variance exists for static inputs; dynamic per-rebalance optimization not wired into execution")
_op("cost_aware_optimization", "portfolio", "Cost-aware optimization trading off alpha vs turnover/cost.",
    inputs={"expected_returns": "series", "covariance": "matrix"}, outputs={"weights": "dict"}, params={"cost_bps": "float"}, examples=[],
    available=False, unavailable_reason="no integrated per-rebalance cost-aware optimizer; quantlab.optimization.turnover/cost_model are standalone helpers")
_op("turnover_constraint", "portfolio", "Minimum hold days / rank buffer / max turnover per rebalance constraints.",
    inputs={"holdings": "list[symbol]"}, outputs={"holdings": "list[symbol]"}, params={"buffer_exit_rank": "int", "min_hold_days": "int", "max_turnover_per_rebalance": "float"},
    examples=[{"buffer_exit_rank": 45}], implementation="PortfolioConfig.buffer_exit_rank/min_hold_days/max_turnover_per_rebalance")
_op("position_limit", "portfolio", "Max weight per position and max positions cap.",
    inputs={"weights": "dict"}, outputs={"weights": "dict"}, params={"max_weight": "float", "max_positions": "int"},
    examples=[{"max_weight": 0.1, "max_positions": 30}], implementation="PortfolioConfig.max_weight/max_positions")
_op("industry_constraint", "portfolio", "Industry exposure constraint at rebalance.",
    inputs={"holdings": "list[symbol]"}, outputs={"weights": "dict"}, params={"max_industry_weight": "float"}, examples=[],
    available=False, unavailable_reason="portfolio engine has no industry-constrained weight optimizer; not implemented")

# ---------------------------------------------------------------- execution
_op("rebalance", "execution", "Rebalance schedule (daily/weekly/biweekly/monthly/quarterly/semiannual/annual) with signal at close t and execution next open.",
    inputs={"weights": "dict"}, outputs={"rebalances": "schedule"}, params={"frequency": "str"}, data_deps=("trade_calendar",),
    examples=[{"rebalance": "weekly"}], implementation="PortfolioConfig.rebalance")
_op("next_open_execution", "execution", "Signal at close of signal day t, fill at next trading day open (lag_days=1); lag_days 2/3 map to delay_1/delay_2 schedules.",
    inputs={"orders": "list"}, outputs={"fills": "list"}, params={"lag_days": "int", "price": "next_open"},
    data_deps=("stock_bars", "trade_calendar"), examples=[{"lag_days": 1}], implementation="PortfolioConfig.execution_schedule")
_op("transaction_cost", "execution", "Commission (rate + min), historical stamp duty (sell side; 0 for ETF) and transfer fee, cost multiplier.",
    inputs={"orders": "list"}, outputs={"costs": "json"}, params={"commission_rate": "float", "min_commission": "float", "stamp_duty": "str", "transfer_fee": "str", "cost_multiplier": "float"},
    examples=[{"commission_rate": 0.0003, "min_commission": 5.0, "slippage_bps": 5.0}], implementation="PortfolioConfig costs")
_op("liquidity_constraint", "execution", "Board lots (main/ChiNext 100, STAR 200+1, BSE 100+1), suspension/limit checks, fill model (open_full/prev_volume_cap/adv20_amount_cap).",
    inputs={"orders": "list"}, outputs={"fills": "list"}, params={"fill_model": "str", "max_participation": "float", "lot_size": "int", "board_lot_rules": "bool"},
    examples=[{"fill_model": "open_full"}], implementation="quantlab.portfolio.engine")
_op("slippage", "execution", "Adverse slippage in bps applied to fills.",
    inputs={"fills": "list"}, outputs={"fills": "list"}, params={"slippage_bps": "float"}, examples=[{"slippage_bps": 5.0}],
    implementation="PortfolioConfig.slippage_bps")
_op("market_impact", "execution", "Optional sqrt market-impact stress model Y*sigma*sqrt(order/ADV20).",
    inputs={"orders": "list"}, outputs={"fills": "list"}, params={"impact_model": "none|sqrt", "impact_y": "float"}, examples=[{"impact_model": "sqrt", "impact_y": 0.1}],
    implementation="PortfolioConfig.impact_model/impact_y")
_op("delisting_settlement", "execution", "Delisted holdings settled at last close with configurable haircut; never trapped at last price forever.",
    inputs={"holdings": "dict"}, outputs={"settlements": "list"}, params={"delisted_policy": "str", "delisted_haircut": "float", "stale_valuation_days": "int", "stale_haircut": "float"},
    examples=[{"delisted_policy": "settle_last_close", "delisted_haircut": 0.5}], implementation="PortfolioConfig.delisted_policy")

# ---------------------------------------------------------------- analytics
_op("ic", "analytics", "Weekly cross-sectional Pearson IC (factor vs execution-aware forward returns; label-valid dates only).",
    inputs={"signal": "series", "forward_returns": "series"}, outputs={"ic": "json"}, params={"horizon": "int", "min_names": "int"},
    data_deps=("stock_bars", "adj_factors", "trade_calendar"), examples=[{"horizon": 5}], implementation="quantlab.engine.analytics:rank_ic_analysis")
_op("rank_ic", "analytics", "Weekly cross-sectional Spearman Rank IC with ICIR and Newey-West HAC t (lag 4).",
    inputs={"signal": "series", "forward_returns": "series"}, outputs={"rank_ic": "json"}, params={"horizon": "int", "min_names": "int", "hac_lag": "int"},
    examples=[{"horizon": 5, "hac_lag": 4}], implementation="quantlab.engine.analytics:rank_ic_analysis")
_op("icir", "analytics", "ICIR = mean(IC)/std(IC) with t-stat and positive rate.",
    inputs={"ic_series": "series"}, outputs={"icir": "float"}, params={}, examples=[{"statistics": ["icir"]}], implementation="quantlab.engine.analytics:rank_ic_analysis")
_op("hac_t", "analytics", "Newey-West HAC t-statistic for a time series (default lag 4).",
    inputs={"series": "series"}, outputs={"hac_t": "float", "p": "float"}, params={"lag": "int"}, examples=[{"lag": 4}],
    implementation="quantlab.agent.study_common:hac_t (reused by engine.analytics)")
_op("annual_return", "analytics", "Annualized return from NAV (252 trading days/year).",
    inputs={"nav": "series"}, outputs={"annual_return": "float"}, params={}, examples=[{"statistics": ["annual_return"]}], implementation="quantlab.agent.benchmark:series_metrics")
_op("sharpe", "analytics", "Annualized Sharpe ratio (daily excess mean/std * sqrt(252)).",
    inputs={"nav": "series"}, outputs={"sharpe": "float"}, params={"risk_free_rate": "float"}, examples=[], implementation="engine metrics")
_op("sortino", "analytics", "Annualized Sortino ratio (downside deviation).",
    inputs={"nav": "series"}, outputs={"sortino": "float"}, params={}, examples=[], implementation="engine metrics")
_op("max_drawdown", "analytics", "Maximum peak-to-trough drawdown of NAV.",
    inputs={"nav": "series"}, outputs={"max_drawdown": "float"}, params={}, examples=[], implementation="engine metrics")
_op("information_ratio", "analytics", "Active return / tracking error vs benchmark (daily, annualized).",
    inputs={"nav": "series", "benchmark_nav": "series"}, outputs={"information_ratio": "float"}, params={}, examples=[], implementation="quantlab.engine.analytics:daily_summary + agent.study_common.summarize_result")
_op("turnover", "analytics", "Annualized one-way turnover and trade counts from engine daily output.",
    inputs={"daily": "frame"}, outputs={"turnover": "json"}, params={}, examples=[], implementation="engine metrics")
_op("exposure", "analytics", "Selection/holding style and industry exposure diagnostics (market cap percentile, industry weights).",
    inputs={"holdings": "frame"}, outputs={"exposure": "json"}, params={}, examples=[], implementation="quantlab.engine.analytics:exposure_analysis")
_op("attribution", "analytics", "Style/industry/specific return attribution (ridge cross-sectional regression, approximate).",
    inputs={"holdings": "frame", "returns": "series"}, outputs={"attribution": "json"}, params={"style_controls": "list", "industry": "bool"},
    examples=[{"attribution": {"style_controls": ["log_market_cap", "volatility_20"]}}], implementation="quantlab.engine.analytics:style_attribution")
_op("capacity", "analytics", "Model-conditional capacity diagnostic (traded notional vs ADV / participation; NOT real capacity).",
    inputs={"daily": "frame"}, outputs={"capacity": "json"}, params={}, examples=[], implementation="quantlab.engine.analytics:capacity_diagnostic")
_op("rolling_metrics", "analytics", "Rolling 12m/36m return/Sharpe/MDD summaries.",
    inputs={"nav": "series"}, outputs={"rolling": "json"}, params={"windows_months": "list[int]"}, examples=[{"windows_months": [12, 36]}],
    implementation="quantlab.engine.analytics:daily_summary")
_op("quantile_analysis", "analytics", "Cross-sectional quantile group forward returns, monotonicity and group1-minus-last HAC t.",
    inputs={"signal": "series", "forward_returns": "series"}, outputs={"quantiles": "json"}, params={"n_groups": "int", "min_names": "int"},
    examples=[{"n_groups": 10}], implementation="quantlab.agent.study_common:quantile_analysis")
_op("matched_random", "analytics", "Matched random control selection: deterministic_nearest_match vs randomized_matched_sampling with match diagnostics.",
    inputs={"signal": "series", "match_variables": "list[series]"}, outputs={"selection": "frame", "diagnostics": "json"},
    params={"mode": "str", "match_variables": "list", "target_feature": "str", "max_distance": "float", "seed": "int"},
    examples=[{"mode": "randomized_matched_sampling", "match_variables": ["market_cap", "industry"], "seed": 0}],
    implementation="quantlab.engine.matched_random")
_op("multiple_testing", "analytics", "Benjamini-Hochberg FDR across the experiment family p-values.",
    inputs={"p_values": "list[float]"}, outputs={"q_values": "list[float]"}, params={"alpha": "float"}, examples=[{"alpha": 0.05}],
    implementation="quantlab.validation.bias_audit:bh_fdr")

# ---------------------------------------------------------------- validation
_op("walk_forward", "validation", "Purged/embargoed rolling walk-forward split schedule (train/validation/test) with split metadata.",
    inputs={"dates": "list[date]"}, outputs={"splits": "list"}, params={"train_years": "int", "validation_months": "int", "test_months": "int", "step_months": "int", "embargo_days": "int"},
    examples=[{"validation": {"walk_forward": {"train_years": 3, "validation_months": 6, "test_months": 6, "embargo_days": 5}}}],
    implementation="quantlab.engine.expander:walk_forward_splits")
_op("purge", "validation", "Purge labels overlapping the test boundary from the training window.",
    inputs={"dates": "list[date]"}, outputs={"splits": "list"}, params={"horizon_days": "int"}, examples=[{"purge": True}],
    implementation="quantlab.engine.expander:walk_forward_splits")
_op("embargo", "validation", "Embargo trading days after each split boundary to prevent leakage.",
    inputs={"dates": "list[date]"}, outputs={"splits": "list"}, params={"embargo_days": "int"}, examples=[{"embargo_days": 5}],
    implementation="quantlab.engine.expander:walk_forward_splits")
_op("sensitivity_analysis", "validation", "Parameter sensitivity experiments from spec.robustness / experiments.variations.",
    inputs={"spec": "spec"}, outputs={"experiments": "list"}, params={"variations": "list"}, examples=[{"robustness": [{"parameter": "portfolio.top_n", "values": [30, 50]}]}],
    implementation="quantlab.engine.expander:expand_experiments")
_op("bootstrap", "validation", "Block bootstrap confidence interval / p-value for mean return or IC series.",
    inputs={"series": "series"}, outputs={"bootstrap": "json"}, params={"block": "int", "n_boot": "int", "seed": "int"},
    examples=[{"block": 20, "n_boot": 500, "seed": 0}], implementation="quantlab.engine.analytics:block_bootstrap")
_op("permutation_test", "validation", "Permutation test of paired return/IC difference (sign/label permutation with fixed seed).",
    inputs={"series": "series"}, outputs={"p_value": "float"}, params={"n_perm": "int", "seed": "int"}, examples=[{"n_perm": 1000, "seed": 0}],
    implementation="quantlab.engine.analytics:permutation_test")
_op("truncation_test", "validation", "Anti-lookahead truncation test: recompute features on truncated panel and verify past signal values are unchanged.",
    inputs={"features": "spec"}, outputs={"passed": "bool"}, params={"cutoff": "date"}, examples=[{"truncation_test": True}],
    implementation="quantlab.engine.executor:truncation_test")
_op("bias_audit", "validation", "Unified bias audit (survivorship, look-ahead, missing data, selection, delisting, corporate actions, universe, execution, data snooping, multiple testing).",
    inputs={"panel": "panel"}, outputs={"audit": "json"}, params={"universe_mode": "str"}, examples=[], implementation="quantlab.validation.bias_audit:BiasAuditEngine")
_op("benchmark_audit", "validation", "Benchmark validity audit (cash ratio, volatility ratio, weight gap, capital utilization, date alignment, EW cross-validation).",
    inputs={"daily": "frame", "benchmark": "series"}, outputs={"audit": "json"}, params={}, examples=[], implementation="quantlab.agent.benchmark:audit_benchmark_series")
_op("quality_gate", "validation", "Phase 4 research quality gate (20 checks; FAIL on critical bias blocks formal Alpha; WARNING allows exploratory disclosure).",
    inputs={"context": "json"}, outputs={"gate": "json"}, params={"checks": "list"}, examples=[], implementation="quantlab.agent.quality_gate:run_quality_gate")


# ---------------------------------------------------------------- paper methods (Phase 5)
_op("monthly_aggregation", "time_series", "Calendar month-end aggregation of daily panel rows (last trading row per month; monthly returns from adjusted close).",
    inputs={"panel": "panel"}, outputs={"monthly": "matrix"}, params={"start": "date", "end": "date"},
    examples=[{"month_end": "last trading day"}], implementation="quantlab.engine.paper_methods:month_end_indices")
_op("month_end_rebalance", "portfolio", "Month-end rebalance schedule (signal at month-end close, next-open execution in tradable engine).",
    inputs={"panel": "panel"}, outputs={"schedule": "list"}, params={"anchor": "str"}, examples=[{"rebalance": "monthly"}],
    implementation="quantlab.universe.calendar:TradingCalendar.rebalance_execution_dates")
_op("momentum_excluding_last_month", "time_series", "Formation-period cumulative return ending before the most recent skip month (e.g. 12-1 momentum).",
    inputs={"close": "series"}, outputs={"signal": "series"}, params={"formation_months": "int", "skip_months": "int"},
    examples=[{"expr": "pct_change(lag(close, 21), 231)"}], implementation="quantlab.engine.expressions:pct_change,lag")
_op("formation_period", "time_series", "Formation window length J (calendar months) for signal construction; distinct from holding period.",
    inputs={"close": "series"}, outputs={"signal": "series"}, params={"formation_months": "int"}, examples=[{"formation_months": 12}],
    implementation="quantlab.engine.paper_methods:formation_return_signal")
_op("holding_period", "portfolio", "Holding window K (months); overlapping portfolios hold K monthly cohorts simultaneously.",
    inputs={"signal": "series"}, outputs={"returns": "series"}, params={"holding_months": "int"}, examples=[{"holding_months": 6}],
    implementation="quantlab.engine.paper_methods:overlapping_analysis")
_op("overlapping_portfolios", "portfolio", "Overlapping formation-month portfolios: a new cohort forms every month and is held K months; monthly strategy return averages active cohorts.",
    inputs={"signal": "matrix"}, outputs={"long_short": "series"}, params={"holding_months": "int", "n_quantiles": "int"},
    examples=[{"holding_months": 6, "n_quantiles": 10}], implementation="quantlab.engine.paper_methods:overlapping_analysis")
_op("non_overlapping_portfolios", "portfolio", "Non-overlapping holding periods (holding_months=1 monthly rebalanced sort or engine rebalance schedules skip months).",
    inputs={"signal": "matrix"}, outputs={"long_short": "series"}, params={"holding_months": "int"}, examples=[{"holding_months": 1}],
    implementation="quantlab.engine.paper_methods:univariate_sort")
_op("quantile_portfolios", "portfolio", "Equal-count quantile portfolios (ascending group 1..G) of a cross-sectional signal.",
    inputs={"signal": "matrix"}, outputs={"quantiles": "json"}, params={"n_quantiles": "int", "min_names": "int"},
    examples=[{"n_quantiles": 10}], implementation="quantlab.engine.paper_methods:assign_quantiles")
_op("cap_weight", "portfolio", "Market-capitalisation weighted portfolio returns (PIT market cap at formation; theoretical/equal-cohort evaluation).",
    inputs={"signal": "matrix", "market_cap": "matrix"}, outputs={"returns": "series"}, params={"weight": "str"},
    examples=[{"weight": "cap_weight"}], implementation="quantlab.engine.paper_methods:overlapping_analysis")
_op("theoretical_long_short", "portfolio", "Theoretical long-short spread (top quantile minus bottom quantile) for evaluation; never labelled tradable in a long-only market.",
    inputs={"signal": "matrix"}, outputs={"spread": "series"}, params={"direction": "str", "n_quantiles": "int"},
    examples=[{"direction": "high_long"}], implementation="quantlab.engine.paper_methods:overlapping_analysis")
_op("long_short_spread", "analytics", "Long-short spread statistics (mean monthly, HAC t, cumulative, sub-period, rolling) for a quantile matrix.",
    inputs={"signal": "matrix", "returns": "matrix"}, outputs={"spread": "json"}, params={"holding_months": "int"},
    examples=[{"holding_months": 6}], implementation="quantlab.engine.paper_methods:overlapping_analysis")
_op("cross_sectional_regression", "analytics", "Monthly cross-sectional OLS (Fama-MacBeth first stage) of next-month returns on exposures with optional industry dummies.",
    inputs={"returns": "matrix", "exposures": "dict"}, outputs={"betas": "series"}, params={"standardize": "str", "min_names": "int"},
    examples=[{"standardize": "rank"}], implementation="quantlab.engine.paper_methods:fama_macbeth_monthly")
_op("fama_macbeth", "analytics", "Fama-MacBeth regressions with time-series mean and Newey-West/HAC t-statistics.",
    inputs={"returns": "matrix", "exposures": "dict"}, outputs={"summary": "json"}, params={"hac_lag": "int", "industry": "bool"},
    examples=[{"hac_lag": 4}], implementation="quantlab.engine.paper_methods:fama_macbeth_monthly")
_op("newey_west_hac", "analytics", "Newey-West/HAC t-statistic for time-series means (also used for overlapping portfolio monthly series).",
    inputs={"series": "series"}, outputs={"hac_t": "float"}, params={"lag": "int"}, examples=[{"lag": 4}],
    implementation="quantlab.agent.study_common:hac_t")
_op("univariate_sort", "analytics", "Univariate quantile sort of next-month returns with monotonicity and HAC t.",
    inputs={"signal": "matrix", "returns": "matrix"}, outputs={"sort": "json"}, params={"n_quantiles": "int", "direction": "str"},
    examples=[{"n_quantiles": 10}], implementation="quantlab.engine.paper_methods:univariate_sort")
_op("bivariate_sort", "analytics", "Bivariate sort: independent (unconditional double sort) or conditional (sort within control groups).",
    inputs={"signal": "matrix", "control": "matrix", "returns": "matrix"}, outputs={"sort": "json"}, params={"kind": "str", "n_quantiles": "int", "n_control_groups": "int"},
    examples=[{"kind": "conditional", "n_control_groups": 5}], implementation="quantlab.engine.paper_methods:bivariate_sort")
_op("independent_sort", "analytics", "Independent bivariate sort: signal and control quantiles assigned separately.",
    inputs={"signal": "matrix", "control": "matrix"}, outputs={"sort": "json"}, params={"kind": "str"}, examples=[{"kind": "independent"}],
    implementation="quantlab.engine.paper_methods:bivariate_sort")
_op("conditional_sort", "analytics", "Conditional bivariate sort: control quantiles first, then signal quantiles within each control group.",
    inputs={"signal": "matrix", "control": "matrix"}, outputs={"sort": "json"}, params={"kind": "str"}, examples=[{"kind": "conditional"}],
    implementation="quantlab.engine.paper_methods:bivariate_sort")
_op("portfolio_return_significance", "analytics", "Portfolio return significance: plain t, Newey-West HAC t, p-value, hit rate, Sharpe, max drawdown.",
    inputs={"series": "series"}, outputs={"stats": "json"}, params={"hac_lag": "int"}, examples=[{"hac_lag": 4}],
    implementation="quantlab.engine.paper_methods:_series_stats")
_op("monotonicity", "analytics", "Monotonicity of quantile portfolios (Spearman/Pearson correlation of group index vs mean return).",
    inputs={"quantile_means": "dict"}, outputs={"spearman": "float"}, params={}, examples=[{"groups": 10}],
    implementation="quantlab.engine.paper_methods:_spearman")
_op("rolling_stability", "analytics", "Rolling-window stability of a monthly return series (window means and HAC t).",
    inputs={"series": "series"}, outputs={"rolling": "json"}, params={"window_months": "int"}, examples=[{"window_months": 24}],
    implementation="quantlab.engine.paper_methods:rolling_stability")
_op("subperiod_analysis", "analytics", "Sub-period split statistics (mean monthly return, HAC t, Sharpe, drawdown per sub-period).",
    inputs={"series": "series"}, outputs={"subperiods": "list"}, params={"splits": "list"}, examples=[{"splits": ["2016_2019", "2020_2022", "2023_2025"]}],
    implementation="quantlab.engine.paper_methods:subperiod_analysis")


def get_registry() -> OperatorRegistry:
    return REGISTRY


def list_operators(*, category: str | None = None, available: bool | None = None) -> list[dict[str, Any]]:
    return REGISTRY.list(category=category, available=available)


def describe_operator(name: str) -> dict[str, Any]:
    return REGISTRY.describe(name)


def search_operators(query: str, *, category: str | None = None) -> list[dict[str, Any]]:
    return REGISTRY.search(query, category=category)


def operator_examples(name: str | None = None) -> list[dict[str, Any]]:
    return REGISTRY.examples(name)


__all__ = [
    "OperatorRegistry",
    "OperatorSpec",
    "REGISTRY",
    "REGISTRY_VERSION",
    "describe_operator",
    "get_registry",
    "list_operators",
    "operator_examples",
    "search_operators",
]
