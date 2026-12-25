"""Strategy YAML/JSON config loading and mapping to PortfolioConfig / BacktestConfig."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from quantlab.backtest.config import BacktestConfig
from quantlab.errors import BacktestError
from quantlab.factors.registry import FACTOR_SPECS, normalize_factor
from quantlab.portfolio.config import PortfolioConfig
from quantlab.timeutil import parse_date


def load_config_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise BacktestError(f"config file not found: {path}")
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001
        raise BacktestError(f"cannot parse config file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BacktestError(f"config file {path} must contain a mapping")
    return data


def dump_config_yaml(data: dict[str, Any]) -> str:
    """Deterministic YAML dump (sorted keys)."""
    return yaml.safe_dump(data, sort_keys=True, allow_unicode=True, default_flow_style=False)


def _factor_name_for(factor_block: dict[str, Any]) -> tuple[str, int]:
    name = str(factor_block.get("name") or factor_block.get("factor") or "").strip()
    window = int(factor_block.get("window") or factor_block.get("lookback_days") or 0)
    key = name.lower().replace("-", "_")
    if key in ("reversal", "momentum", "volatility", "low_vol", "vol", "amount_mean", "volume_ratio"):
        if window > 0:
            cand = f"{'volatility' if key in ('low_vol', 'vol') else key}_{window}"
            if cand in FACTOR_SPECS:
                return cand, window
            # generic parameterised factor: use the canonical base name and override window
            base = normalize_factor(key)
            return base, window
        return normalize_factor(key), int(FACTOR_SPECS[normalize_factor(key)].window)
    norm = normalize_factor(name)
    if window <= 0:
        window = FACTOR_SPECS[norm].window
    return norm, window


def portfolio_config_from_mapping(data: dict[str, Any]) -> PortfolioConfig:
    """Map the strategy YAML layout (sections: universe/factor/portfolio/rebalance/execution/cost/backtest/sample)."""
    universe = data.get("universe") or {}
    factor_block = data.get("factor") or {}
    portfolio = data.get("portfolio") or {}
    rebalance = data.get("rebalance") or {}
    execution = data.get("execution") or {}
    cost = data.get("cost") or {}
    backtest = data.get("backtest") or {}
    sample = data.get("sample") or {}
    if not isinstance(backtest, dict) or "start" not in backtest or "end" not in backtest:
        raise BacktestError("strategy config requires backtest.start and backtest.end")
    strategy = str(data.get("name") or data.get("strategy") or "").strip()
    if not strategy:
        raise BacktestError("strategy config requires a top-level `name`")
    factor_name, window = (None, 0)
    if factor_block:
        factor_name, window = _factor_name_for(factor_block)
    weighting = str(portfolio.get("weighting") or "equal").lower()
    if weighting not in ("equal", "equal_weight", "custom", "custom_weights"):
        raise BacktestError(f"unsupported weighting {weighting!r}; use equal or custom")
    weighting = "custom" if weighting in ("custom", "custom_weights") else "equal"
    weights_raw = portfolio.get("weights") or portfolio.get("target_weights") or {}
    if weights_raw is not None and not isinstance(weights_raw, dict):
        raise BacktestError("portfolio.weights must be a mapping of symbol -> weight")
    top_k = int(portfolio.get("top_k", portfolio.get("top_n", 20)))
    max_weight = float(portfolio.get("max_weight", 0.10))
    cash_reserve = float(portfolio.get("cash_reserve", portfolio.get("cash_buffer", 0.01)))
    freq = str(rebalance.get("frequency") or "weekly").lower()
    every_n = int(rebalance.get("every_n") or rebalance.get("n") or 5)
    signal = str(execution.get("signal") or "close").lower()
    trade = str(execution.get("trade") or "next_open").lower()
    if signal != "close" or trade != "next_open":
        raise BacktestError("only signal=close, trade=next_open execution is supported")
    limit_model = str(execution.get("limit_price_model") or "recorded").lower()
    enforce_limit = bool(execution.get("enforce_price_limit", True))
    enforce_t1 = bool(execution.get("enforce_t_plus_one", True))
    stamp_mode = str(cost.get("stamp_duty") or cost.get("stamp_duty_mode") or "historical").lower()
    if stamp_mode in ("true", "yes"):
        stamp_mode = "historical"
    if stamp_mode not in ("historical", "fixed", "off"):
        stamp_mode = "fixed" if isinstance(cost.get("stamp_duty"), (int, float)) else "historical"
    transfer_mode = str(cost.get("transfer_fee") or cost.get("transfer_fee_mode") or "historical").lower()
    if transfer_mode not in ("historical", "fixed", "off"):
        transfer_mode = "historical"
    slippage_bps = float(cost.get("slippage_bps", 0.0))
    slippage_fixed = float(cost.get("slippage_fixed", 0.0))
    slippage_mode = str(cost.get("slippage_mode") or ("bps" if "slippage_bps" in cost else "off")).lower()
    in_sample = sample.get("in_sample") or {}
    out_sample = sample.get("out_of_sample") or {}
    filters = data.get("filters") or {}
    rank = data.get("rank") or {}
    markets = universe.get("markets") or ("SH", "SZ", "BJ")
    if isinstance(markets, str):
        markets = [markets]
    symbols = universe.get("symbols") or universe.get("stock_symbols") or ()
    if isinstance(symbols, str):
        symbols = [s.strip() for s in symbols.split(",") if s.strip()]
    config = PortfolioConfig(
        start_date=parse_date(backtest["start"]),
        end_date=parse_date(backtest["end"]),
        strategy=strategy,
        factor=factor_name or "",
        lookback_days=window if factor_name else 0,
        top_n=top_k if factor_name else 0,
        rebalance=freq,
        rebalance_every_n=every_n,
        max_weight=max_weight,
        cash_buffer=cash_reserve,
        min_positions=int(portfolio.get("min_positions", 0)),
        max_positions=int(portfolio.get("max_positions", 0)),
        weighting=weighting,
        custom_weights={str(k): float(v) for k, v in (weights_raw or {}).items()},
        initial_capital=float(data.get("initial_cash", data.get("initial_capital", 1_000_000.0))),
        commission_rate=float(cost.get("commission_rate", 0.0003)),
        min_commission=float(cost.get("min_commission", 5.0)),
        stamp_duty_mode=stamp_mode,
        stamp_duty_rate=float(cost.get("stamp_duty_rate", 0.0005))
        if isinstance(cost.get("stamp_duty_rate", 0.0005), (int, float))
        else 0.0005,
        transfer_fee_mode=transfer_mode,
        transfer_fee_rate=float(cost.get("transfer_fee_rate", 0.0)),
        slippage_mode=slippage_mode,
        slippage_bps=slippage_bps,
        slippage_fixed=slippage_fixed,
        cost_multiplier=float(cost.get("cost_multiplier", 1.0)),
        lot_size=int(cost.get("lot_size", 100)),
        board_lot_rules=bool(execution.get("board_lot_rules", True)),
        fill_model=str(execution.get("fill_model") or "open_full").lower(),
        max_participation=float(execution.get("max_participation", 0.10)),
        dividend_tax_rate=float(cost.get("dividend_tax_rate", 0.0)),
        benchmark_index=str(backtest.get("benchmark", "000300")),
        enforce_limit_status=enforce_limit,
        limit_price_model=limit_model,
        exclude_st=bool(universe.get("exclude_st", True)),
        st_covered_exchanges=tuple(universe.get("st_covered_exchanges") or ("SZ",)),
        universe_mode=str(universe.get("mode") or universe.get("universe_mode") or "research").lower(),
        markets=tuple(markets),
        boards=tuple(universe.get("boards") or ()),
        universe_symbols=tuple(symbols),
        min_listing_days=int(universe.get("min_listing_days", 0)),
        exclude_suspended=bool(universe.get("exclude_suspended", True)),
        exclude_zero_volume=bool(universe.get("exclude_zero_volume", True)),
        min_price=float(universe.get("min_price", 0.0)),
        min_avg_amount_20=float(universe.get("min_avg_amount_20", 0.0)),
        delisted_policy=str(data.get("delisted_policy", "settle_last_close")),
        delisted_haircut=float(data.get("delisted_haircut", 0.0)),
        stale_valuation_days=int(data.get("stale_valuation_days", 0)),
        stale_haircut=float(data.get("stale_haircut", 0.0)),
        t_plus_one=enforce_t1,
        in_sample_start=parse_date(in_sample["start"]) if in_sample.get("start") else None,
        in_sample_end=parse_date(in_sample["end"]) if in_sample.get("end") else None,
        out_of_sample_start=parse_date(out_sample["start"]) if out_sample.get("start") else None,
        out_of_sample_end=parse_date(out_sample["end"]) if out_sample.get("end") else None,
        random_seed=int(data.get("random_seed", portfolio.get("random_seed", 0))),
        rank_start=int(rank.get("start", portfolio.get("rank_start", 0))),
        rank_end=int(rank.get("end", portfolio.get("rank_end", 0))),
        rank_sample=str(rank.get("sample", portfolio.get("rank_sample", "random"))).lower(),
        rank_group=int(rank.get("group", portfolio.get("rank_group", 0))),
        rank_groups=int(rank.get("groups", portfolio.get("rank_groups", 0))),
        filter_exclude_reversal_top_n=int(
            filters.get("exclude_reversal_top_n", universe.get("filter_exclude_reversal_top_n", 0))
        ),
        filter_exclude_reversal_top_pct=float(
            filters.get("exclude_reversal_top_pct", universe.get("filter_exclude_reversal_top_pct", 0.0))
        ),
        filter_exclude_low_liquidity_pct=float(
            filters.get("exclude_low_liquidity_pct", universe.get("filter_exclude_low_liquidity_pct", 0.0))
        ),
        filter_exclude_high_volatility_pct=float(
            filters.get("exclude_high_volatility_pct", universe.get("filter_exclude_high_volatility_pct", 0.0))
        ),
        filter_exclude_recent_gap_days=int(
            filters.get("exclude_recent_gap_days", universe.get("filter_exclude_recent_gap_days", 0))
        ),
        filter_exclude_recent_resume_gap=int(
            filters.get("exclude_recent_resume_gap", universe.get("filter_exclude_recent_resume_gap", 0))
        ),
        filter_exclude_recent_resume_lookback=int(
            filters.get(
                "exclude_recent_resume_lookback",
                universe.get("filter_exclude_recent_resume_lookback", 60),
            )
        ),
        filter_exclude_decline_pct=float(
            filters.get("exclude_decline_pct", universe.get("filter_exclude_decline_pct", 0.0))
        ),
        filter_exclude_price_below=float(
            filters.get("exclude_price_below", universe.get("filter_exclude_price_below", 0.0))
        ),
        apply_risk_filters_to_benchmark=bool(
            filters.get("apply_to_benchmark", universe.get("apply_risk_filters_to_benchmark", False))
        ),
    )
    return config


def is_portfolio_config_mapping(data: dict[str, Any]) -> bool:
    return "portfolio" in data or "factor" in data or "backtest" in data and "start" in (data.get("backtest") or {})


def single_asset_config_from_mapping(data: dict[str, Any]) -> BacktestConfig:
    if "symbol" not in data:
        raise BacktestError("single-asset config requires `symbol`")
    kwargs = {k: v for k, v in data.items() if k in BacktestConfig.__dataclass_fields__}
    return BacktestConfig(**kwargs)


def config_from_file(path: Path) -> tuple[str, PortfolioConfig | BacktestConfig]:
    data = load_config_file(path)
    if is_portfolio_config_mapping(data):
        return "portfolio", portfolio_config_from_mapping(data)
    return "single_asset", single_asset_config_from_mapping(data)
