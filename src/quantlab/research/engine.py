"""Factor research engine: resumable experiments, artifacts, library summary.

Artifacts under ``artifacts/research/<research_id>/``:

    hypothesis.md, config.yaml, metadata.json, factor_summary.json,
    ic.parquet, rank_ic.parquet, quantile_returns.parquet, factor_decay.parquet,
    extreme_groups.parquet, turnover.parquet, correlation.parquet,
    stability.parquet, library_summary.parquet, data_quality.json,
    report.html, factor_library_overview.html, summary.md,
    factors/<factor_id>/...

Every run records hypothesis, factor versions + implementation hashes, code
version, data version, config, universe, sample window, methods, timings, peak
memory, results, limitations and failures.  Runs are resumable at factor
granularity (checkpoint per factor) and failed experiments are retained with
``status="failed"`` and the error text.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
import time
import traceback
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError
from quantlab.experiments.configs import dump_config_yaml, load_config_file
from quantlab.experiments.runtime import git_info, package_versions, peak_rss_bytes
from quantlab.factors.base import (
    get_default_registry,
    resolve_definition,
)
from quantlab.factors.cache import FactorStore
from quantlab.factors.compute_engine import compute_factor_panel_ex
from quantlab.factors.preprocessing import PreprocessConfig, preprocess_panel
from quantlab.factors.registry import normalize_factor
from quantlab.research.correlation import CorrelationConfig, correlation_analysis
from quantlab.research.diagnostics import (
    DEFAULT_DECAY_HORIZONS,
    FactorAnalysisConfig,
    FactorAnalysisResult,
    run_factor_analysis,
)
from quantlab.research.forward_returns import (
    ForwardReturnCalculator,
    ForwardReturnConfig,
)
from quantlab.research.neutralization import exposure_availability
from quantlab.research.panel import load_research_panel
from quantlab.research.robustness import fdr_adjust
from quantlab.storage.parquet import write_parquet_atomic
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso, parse_date

HD = 252.0


def _slug(text: str) -> str:
    out = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(text).strip().lower())
    return "_".join(x for x in out.split("_") if x)[:48] or "research"


def _jsonable(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_jsonable(payload), ensure_ascii=False, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )


def _parse_date_any(value: Any, default: dt.date) -> dt.date:
    if value is None:
        return default
    return parse_date(str(value))


def _parse_optional_date(value: Any) -> dt.date | None:
    if value is None or str(value).strip() == "":
        return None
    return parse_date(str(value))


def _parse_holdout(raw: Any) -> tuple[dt.date | None, dt.date | None]:
    if raw is None:
        return None, None
    if isinstance(raw, Mapping):
        return _parse_optional_date(raw.get("start")), _parse_optional_date(raw.get("end"))
    text = str(raw).strip()
    if not text:
        return None, None
    for sep in ("..", ",", ":"):
        if sep in text:
            a, b = text.split(sep, 1)
            return _parse_optional_date(a), _parse_optional_date(b)
    return _parse_optional_date(text), None


@dataclass
class FactorSpecConfig:
    factor_id: str
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class ResearchConfig:
    research_id: str = ""
    title: str = ""
    hypothesis: str = ""
    research_type: str = "factor_research"  # factor_research | replication | batch_evaluation
    research_stage: str = "exploratory"  # exploratory | confirmatory
    factors: list[FactorSpecConfig] = field(default_factory=lambda: [FactorSpecConfig("reversal_20")])
    start_date: dt.date = dt.date(2016, 1, 1)
    end_date: dt.date = dt.date(2025, 12, 31)
    warmup_calendar_days: int = 420
    label_buffer_calendar_days: int = 120
    markets: tuple[str, ...] = ("SH", "SZ")
    boards: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()
    benchmark_symbol: str = "000905"
    window_mode: str = "valid_observations"
    window: int | None = None
    min_observations: int | None = None
    max_calendar_span: int | None = None  # None => auto cap, -1 => off
    max_staleness: int = 0
    missing_policy: str = "drop"
    preprocess: PreprocessConfig = field(default_factory=PreprocessConfig)
    primary_horizon: int = 5
    decay_horizons: tuple[int, ...] = DEFAULT_DECAY_HORIZONS
    quantile_horizons: tuple[int, ...] = (1, 5, 20)
    extreme_horizons: tuple[int, ...] = (1, 5, 10, 20)
    quantiles: int = 10
    quantile_group_sets: tuple[int, ...] = (5, 10)
    sample: str = "complete_case"
    return_mode: str = "close_to_close"
    min_obs: int = 20
    top_n: int = 30
    turnover_frequency: str = "weekly"
    include_extreme: bool = True
    include_stability: bool = True
    include_turnover: bool = True
    include_correlation: bool = True
    include_quantile_median: bool = True
    include_characteristics: bool = True
    include_forward_sample_comparison: bool = True
    include_turnover_compare: bool = True
    bootstrap: int = 0
    delisted_haircut: float = 0.0
    max_entry_delay_days: int = 5
    use_cache: bool = True
    random_seed: int = 20260101
    holdout_start: dt.date | None = None
    holdout_end: dt.date | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "research_id": self.research_id,
            "title": self.title,
            "hypothesis": self.hypothesis,
            "research_type": self.research_type,
            "research_stage": self.research_stage,
            "factors": [{"factor_id": f.factor_id, "parameters": f.parameters} for f in self.factors],
            "start": self.start_date.isoformat(),
            "end": self.end_date.isoformat(),
            "warmup_calendar_days": self.warmup_calendar_days,
            "label_buffer_calendar_days": self.label_buffer_calendar_days,
            "universe": {
                "markets": list(self.markets),
                "boards": list(self.boards),
                "symbols": list(self.symbols),
                "benchmark_symbol": self.benchmark_symbol,
            },
            "window": {
                "window_mode": self.window_mode,
                "window": self.window,
                "min_observations": self.min_observations,
                "max_calendar_span": self.max_calendar_span,
                "max_staleness": self.max_staleness,
                "missing_policy": self.missing_policy,
            },
            "preprocess": self.preprocess.to_dict(),
            "analysis": {
                "primary_horizon": self.primary_horizon,
                "decay_horizons": list(self.decay_horizons),
                "quantile_horizons": list(self.quantile_horizons),
                "extreme_horizons": list(self.extreme_horizons),
                "quantiles": self.quantiles,
                "quantile_group_sets": list(self.quantile_group_sets),
                "sample": self.sample,
                "return_mode": self.return_mode,
                "min_obs": self.min_obs,
                "top_n": self.top_n,
                "turnover_frequency": self.turnover_frequency,
                "include_extreme": self.include_extreme,
                "include_stability": self.include_stability,
                "include_turnover": self.include_turnover,
                "include_correlation": self.include_correlation,
                "include_quantile_median": self.include_quantile_median,
                "include_characteristics": self.include_characteristics,
                "include_forward_sample_comparison": self.include_forward_sample_comparison,
                "include_turnover_compare": self.include_turnover_compare,
                "bootstrap": self.bootstrap,
            },
            "forward": {
                "delisted_haircut": self.delisted_haircut,
                "max_entry_delay_days": self.max_entry_delay_days,
            },
            "use_cache": self.use_cache,
            "random_seed": self.random_seed,
            "holdout": (
                {
                    "start": self.holdout_start.isoformat() if self.holdout_start else None,
                    "end": self.holdout_end.isoformat() if self.holdout_end else None,
                }
                if (self.holdout_start or self.holdout_end)
                else None
            ),
            "extra": self.extra,
        }

    def config_hash(self) -> str:
        payload = self.to_dict()
        payload.pop("research_id", None)
        blob = json.dumps(payload, sort_keys=True, default=str)
        return "rc_" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

    def universe_hash(self) -> str:
        blob = {
            "markets": list(self.markets),
            "boards": list(self.boards),
            "symbols": list(self.symbols),
            "benchmark": self.benchmark_symbol,
            "warmup_calendar_days": self.warmup_calendar_days,
            "label_buffer_calendar_days": self.label_buffer_calendar_days,
        }
        return "uh_" + hashlib.sha256(json.dumps(blob, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def _as_tuple(value: Any, cast: Any = int) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        items = [x.strip() for x in value.split(",") if x.strip()]
    else:
        items = list(value)
    return tuple(cast(x) for x in items)


def research_config_from_mapping(data: dict[str, Any]) -> ResearchConfig:
    """Map a YAML research config to :class:`ResearchConfig`."""
    universe = data.get("universe") or {}
    window = data.get("window") or {}
    analysis = data.get("analysis") or {}
    forward = data.get("forward") or {}
    pre = data.get("preprocess") or {}
    factors_raw = data.get("factors")
    if factors_raw is None:
        factor_block = data.get("factor")
        if isinstance(factor_block, dict):
            factors_raw = [factor_block]
        elif factor_block:
            factors_raw = [str(factor_block)]
        else:
            factors_raw = ["reversal_20"]
    factors: list[FactorSpecConfig] = []
    for item in factors_raw:
        if isinstance(item, dict):
            fid = str(item.get("factor_id") or item.get("id") or item.get("name") or "")
            params = dict(item.get("parameters") or {})
            for k in ("window", "window_mode", "min_observations"):
                if k in item and k not in params:
                    params[k] = item[k]
            factors.append(FactorSpecConfig(fid, params))
        else:
            factors.append(FactorSpecConfig(str(item), {}))
    if not factors:
        raise QuantlabError("research config requires at least one factor")
    for f in factors:
        with contextlib.suppress(ValueError):
            f.factor_id = normalize_factor(f.factor_id)  # unknown factor retained for run_research
    pp = PreprocessConfig(
        winsorize=pre.get("winsorize"),
        winsorize_limit=float(pre.get("winsorize_limit", 3.0)),
        winsorize_quantile=float(pre.get("winsorize_quantile", 0.01)),
        standardize=pre.get("standardize"),
        missing_policy=str(pre.get("missing_policy", "keep")),
        neutralize=pre.get("neutralize"),
        min_valid_observations=int(pre.get("min_valid_observations", 3)),
    )
    holdout_start, holdout_end = _parse_holdout(data.get("holdout"))
    cfg = ResearchConfig(
        research_id=str(data.get("research_id") or ""),
        title=str(data.get("title") or data.get("name") or ""),
        hypothesis=str(data.get("hypothesis") or ""),
        research_type=str(data.get("research_type") or "factor_research"),
        research_stage=str(data.get("research_stage") or "exploratory"),
        factors=factors,
        start_date=_parse_date_any(data.get("start") or data.get("start_date"), dt.date(2016, 1, 1)),
        end_date=_parse_date_any(data.get("end") or data.get("end_date"), dt.date(2025, 12, 31)),
        warmup_calendar_days=int(data.get("warmup_calendar_days", 420)),
        label_buffer_calendar_days=int(data.get("label_buffer_calendar_days", 120)),
        markets=tuple(str(x).upper() for x in universe.get("markets", ["SH", "SZ"])),
        boards=_as_tuple(universe.get("boards"), str),
        symbols=_as_tuple(universe.get("symbols"), str),
        benchmark_symbol=str(universe.get("benchmark") or universe.get("benchmark_symbol") or "000905"),
        window_mode=str(window.get("window_mode") or "valid_observations"),
        window=int(window["window"]) if window.get("window") is not None else None,
        min_observations=int(window["min_observations"]) if window.get("min_observations") is not None else None,
        max_calendar_span=(
            int(window["max_calendar_span"]) if window.get("max_calendar_span") is not None else None
        ),
        max_staleness=int(window.get("max_staleness", 0)),
        missing_policy=str(window.get("missing_policy") or "drop"),
        preprocess=pp,
        primary_horizon=int(analysis.get("primary_horizon", 5)),
        decay_horizons=_as_tuple(analysis.get("decay_horizons"), int) or DEFAULT_DECAY_HORIZONS,
        quantile_horizons=_as_tuple(analysis.get("quantile_horizons", [1, 5, 20]), int),
        extreme_horizons=_as_tuple(analysis.get("extreme_horizons", [1, 5, 10, 20]), int),
        quantiles=int(analysis.get("quantiles", 10)),
        quantile_group_sets=_as_tuple(analysis.get("quantile_group_sets", [5, 10]), int),
        sample=str(analysis.get("sample") or "complete_case"),
        return_mode=str(analysis.get("return_mode") or "close_to_close"),
        min_obs=int(analysis.get("min_obs", 20)),
        top_n=int(analysis.get("top_n", 30)),
        turnover_frequency=str(analysis.get("turnover_frequency") or "weekly"),
        include_extreme=bool(analysis.get("include_extreme", True)),
        include_stability=bool(analysis.get("include_stability", True)),
        include_turnover=bool(analysis.get("include_turnover", True)),
        include_correlation=bool(analysis.get("include_correlation", True)),
        include_quantile_median=bool(analysis.get("include_quantile_median", True)),
        include_characteristics=bool(analysis.get("include_characteristics", True)),
        include_forward_sample_comparison=bool(analysis.get("include_forward_sample_comparison", True)),
        include_turnover_compare=bool(analysis.get("include_turnover_compare", True)),
        bootstrap=int(analysis.get("bootstrap", 0)),
        delisted_haircut=float(forward.get("delisted_haircut", 0.0)),
        max_entry_delay_days=int(forward.get("max_entry_delay_days", 5)),
        use_cache=bool(data.get("use_cache", True)),
        random_seed=int(data.get("random_seed", 20260101)),
        holdout_start=holdout_start,
        holdout_end=holdout_end,
        extra=dict(data.get("extra") or {}),
    )
    return cfg


def load_research_config(path: Path) -> ResearchConfig:
    return research_config_from_mapping(load_config_file(Path(path)))


def _analysis_config_for(cfg: ResearchConfig, fcfg: FactorSpecConfig) -> tuple[FactorAnalysisConfig, dict[str, Any]]:
    params = dict(fcfg.parameters)
    window_mode = str(params.pop("window_mode", cfg.window_mode))
    min_obs_override = params.pop("min_observations", None)
    window_override = params.pop("window", None)
    if window_override is None and cfg.window is not None:
        window_override = cfg.window
    if min_obs_override is None and cfg.min_observations is not None:
        min_obs_override = cfg.min_observations
    acfg = FactorAnalysisConfig(
        factor=fcfg.factor_id,
        parameters=params,
        window_mode=window_mode,
        window=int(window_override) if window_override is not None else None,
        min_observations=int(min_obs_override) if min_obs_override is not None else None,
        max_calendar_span=cfg.max_calendar_span,
        max_staleness=cfg.max_staleness,
        missing_policy=cfg.missing_policy,
        preprocess=cfg.preprocess,
        primary_horizon=cfg.primary_horizon,
        decay_horizons=cfg.decay_horizons,
        quantile_horizons=cfg.quantile_horizons,
        extreme_horizons=cfg.extreme_horizons,
        quantiles=cfg.quantiles,
        quantile_group_sets=cfg.quantile_group_sets,
        sample=cfg.sample,
        return_mode=cfg.return_mode,
        min_obs=cfg.min_obs,
        top_n=cfg.top_n,
        turnover_frequency=cfg.turnover_frequency,
        include_extreme=cfg.include_extreme,
        include_stability=cfg.include_stability,
        include_turnover=cfg.include_turnover,
        include_quantile_median=cfg.include_quantile_median,
        include_characteristics=cfg.include_characteristics,
        random_seed=cfg.random_seed,
        include_forward_sample_comparison=cfg.include_forward_sample_comparison,
        include_turnover_compare=cfg.include_turnover_compare,
        bootstrap=cfg.bootstrap,
    )
    defn = get_default_registry().get(fcfg.factor_id)
    resolved = resolve_definition(
        defn,
        parameters=acfg.parameters or None,
        window=acfg.window,
        min_observations=acfg.min_observations,
    )
    return acfg, resolved.to_dict()


def _is_identity(cfg: PreprocessConfig) -> bool:
    return (
        cfg.winsorize is None
        and cfg.standardize is None
        and cfg.neutralize is None
        and cfg.missing_policy == "keep"
    )


def _library_row(result: FactorAnalysisResult, acfg: FactorAnalysisConfig) -> dict[str, Any]:
    s = result.summary
    ic = s["ic"]
    pic = ic["primary_ic"]
    pric = ic["primary_rank_ic"]
    qkey = f"h{acfg.primary_horizon}_g{acfg.quantiles}"
    q = s["quantile"].get(qkey, {})
    groups = q.get("groups") or []
    looks_five = s["quantile"].get(f"h{acfg.primary_horizon}_g5", {})
    spread5 = (looks_five.get("top_minus_bottom") or {}).get("mean_forward_return")
    spread10 = (q.get("top_minus_bottom") or {}).get("mean_forward_return")
    mono10 = (q.get("monotonicity") or {}).get("spearman_group_index_vs_mean_return")
    mono5 = (looks_five.get("monotonicity") or {}).get("spearman_group_index_vs_mean_return")
    long_only = q.get("long_only_top") or {}
    long_nav = long_only.get("nav") or {}
    dec = s.get("decay") or {}
    to = s.get("turnover") or {}
    dq = s.get("data_quality_summary") or {}
    yearly = result.frames.get("yearly_rank_ic")
    yearly_mean = yearly_std = yearly_positive = None
    worst_year = best_year = None
    if yearly is not None and yearly.height > 0:
        vals = yearly.filter(pl.col("mean_ic").is_not_null())
        if vals.height:
            arr = vals["mean_ic"].to_numpy()
            yearly_mean = float(arr.mean())
            yearly_std = float(arr.std(ddof=1)) if arr.size > 1 else 0.0
            yearly_positive = float((arr > 0).mean())
            rows_y = vals.to_dicts()
            worst = min(rows_y, key=lambda r: r["mean_ic"])
            best = max(rows_y, key=lambda r: r["mean_ic"])
            worst_year = {"year": int(worst["year"]), "mean_rank_ic": worst["mean_ic"]}
            best_year = {"year": int(best["year"]), "mean_rank_ic": best["mean_ic"]}
    peak_h = dec.get("peak_rank_ic_horizon_exploratory")
    hl = dec.get("half_life_rank_ic") or {}
    decay_frame = result.frames.get("factor_decay")
    cost_primary = None
    turnover_primary = None
    if decay_frame is not None and decay_frame.height:
        rowp = decay_frame.filter(pl.col("horizon") == acfg.primary_horizon)
        if rowp.height:
            cost_primary = rowp["annualized_cost_drag"][0]
            turnover_primary = rowp["turnover_one_way"][0]
    row = {
        "factor_id": result.factor_id,
        "display_name": result.definition.get("display_name"),
        "category": result.definition.get("category"),
        "direction": result.definition.get("direction"),
        "formula": result.definition.get("formula"),
        "implementation_hash": result.definition.get("implementation_hash"),
        "factor_version": result.definition.get("version"),
        "preprocess_identity": result.summary.get("preprocess_identity"),
        "coverage_of_bars_in_window": dq.get("coverage_of_bars_in_window"),
        "stale_rows": dq.get("stale_rows"),
        "primary_horizon": acfg.primary_horizon,
        "sample": acfg.sample,
        "return_mode": acfg.return_mode,
        "ic_mean": pic.get("mean"),
        "ic_std": pic.get("std"),
        "icir": pic.get("icir"),
        "ic_t_stat": pic.get("t_stat"),
        "ic_p_value": pic.get("p_value"),
        "ic_positive_pct": pic.get("positive_pct"),
        "ic_n_dates": pic.get("n_dates"),
        "rank_ic_mean": pric.get("mean"),
        "rank_ic_std": pric.get("std"),
        "rank_icir": pric.get("icir"),
        "rank_ic_t_stat": pric.get("t_stat"),
        "rank_ic_p_value": pric.get("p_value"),
        "rank_ic_positive_pct": pric.get("positive_pct"),
        "rank_ic_nw_t_stat": (pric.get("newey_west") or {}).get("t_stat"),
        "rank_ic_nw_p_value": (pric.get("newey_west") or {}).get("p_value"),
        "rank_ic_nw_lag": (pric.get("newey_west") or {}).get("lag"),
        "rank_ic_non_overlap_t": (pric.get("non_overlap") or {}).get("t_stat"),
        "rank_ic_non_overlap_p": (pric.get("non_overlap") or {}).get("p_value"),
        "group5_spread": spread5,
        "group10_spread": spread10,
        "group5_monotonicity": mono5,
        "group10_monotonicity": mono10,
        "group10_top_mean": groups[-1].get("mean_forward_return") if groups else None,
        "group10_bottom_mean": groups[0].get("mean_forward_return") if groups else None,
        "long_only_top_cumulative": long_nav.get("cumulative_return"),
        "long_only_top_annualized": long_nav.get("annualized_return"),
        "long_only_top_sharpe": long_nav.get("sharpe"),
        "long_only_top_max_drawdown": long_nav.get("max_drawdown"),
        "turnover_one_way": to.get("mean_one_way_turnover"),
        "annualized_turnover": to.get("annualized_turnover_est"),
        "annualized_cost_drag": to.get("annualized_cost_drag_est"),
        "decay_primary_turnover": turnover_primary,
        "decay_primary_cost": cost_primary,
        "peak_rank_ic_horizon": peak_h,
        "half_life_rank_ic_days": hl.get("half_life_days"),
        "half_life_status": hl.get("status"),
        "yearly_rank_ic_mean": yearly_mean,
        "yearly_rank_ic_std": yearly_std,
        "yearly_rank_ic_positive_pct": yearly_positive,
        "worst_year": json.dumps(worst_year, ensure_ascii=False) if worst_year else None,
        "best_year": json.dumps(best_year, ensure_ascii=False) if best_year else None,
        "extreme_tail_failure_h5": (
            ((s.get("extreme") or {}).get("nonlinearity") or {}).get(str(acfg.primary_horizon)) or {}
        ).get("extreme_tail_failure"),
        "nonlinearity_relation_h5": (
            ((s.get("extreme") or {}).get("nonlinearity") or {}).get(str(acfg.primary_horizon)) or {}
        ).get("relation"),
    }
    return row


def _write_factor_artifacts(out_dir: Path, result: FactorAnalysisResult) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for name, frame in result.frames.items():
        if frame is None:
            continue
        path = out_dir / f"{name}.parquet"
        write_parquet_atomic(frame, path)
        paths[name] = path
    _write_json(out_dir / "summary.json", result.summary)
    _write_json(out_dir / "data_quality.json", result.data_quality)
    return paths


def _write_summary_md(
    research_dir: Path,
    cfg: ResearchConfig,
    metadata: dict[str, Any],
    library_frame: pl.DataFrame,
    factor_summaries: dict[str, Any],
) -> None:
    lines: list[str] = []
    lines.append(f"# {cfg.title or cfg.research_id}\n")
    lines.append(f"- research_id: `{metadata['run_id']}`")
    lines.append(f"- data_version: `{metadata['data_version']}`")
    lines.append(f"- window: `{cfg.start_date}` .. `{cfg.end_date}`")
    lines.append(f"- research_stage: `{cfg.research_stage}`")
    lines.append(f"- config_hash: `{metadata['config_hash']}`")
    lines.append(f"- input_hash: `{metadata['input_hash']}`")
    lines.append(f"- status: `{metadata['status']}`")
    lines.append("")
    if cfg.hypothesis:
        lines.append("## 研究假设\n")
        lines.append(cfg.hypothesis.strip() + "\n")
    lines.append("## 因子评价摘要（真实数据，非投资建议）\n")
    lines.append("| factor | category | coverage | IC | RankIC | RankIC NW t | RankIC q(FDR) | 5组多空 | 10组多空 | 10组单调性 | 换手率(单边) | 年化成本 | 峰值RankIC周期 |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    rows = library_frame.to_dicts() if library_frame.height else []
    for r in rows:
        def fmt(v: Any, pct: bool = False, d: int = 4) -> str:
            if v is None:
                return "-"
            try:
                f = float(v)
            except (TypeError, ValueError):
                return str(v)
            if not math.isfinite(f):
                return "-"
            return f"{f * 100:.2f}%" if pct else f"{f:.{d}f}"

        lines.append(
            "| {fid} | {cat} | {cov} | {ic} | {ric} | {nwt} | {q} | {g5} | {g10} | {mono} | {to} | {cost} | {ph} |".format(
                fid=r.get("factor_id"),
                cat=r.get("category"),
                cov=fmt(r.get("coverage_of_bars_in_window"), pct=True, d=2),
                ic=fmt(r.get("ic_mean")),
                ric=fmt(r.get("rank_ic_mean")),
                nwt=fmt(r.get("rank_ic_nw_t_stat"), d=2),
                q=fmt(r.get("fdr_q_value_rank_ic"), d=4),
                g5=fmt(r.get("group5_spread"), pct=True, d=3),
                g10=fmt(r.get("group10_spread"), pct=True, d=3),
                mono=fmt(r.get("group10_monotonicity"), d=3),
                to=fmt(r.get("turnover_one_way"), pct=True, d=2),
                cost=fmt(r.get("annualized_cost_drag"), pct=True, d=2),
                ph=r.get("peak_rank_ic_horizon"),
            )
        )
    lines.append("")
    lines.append("## 方法与口径\n")
    lines.append(f"- 主预测周期: {cfg.primary_horizon} 个交易日；样本口径: `{cfg.sample}`；收益口径: `{cfg.return_mode}`。")
    lines.append(f"- 窗口模式: `{cfg.window_mode}`；日收益研究收益使用总收益复权收盘价；执行感知收益含次日开盘成交、涨跌停/停牌/退市与成本近似。")
    lines.append("- 统计显著性：同时报告普通 t、Newey-West HAC t、非重叠 t 与（可选）block bootstrap；多因子批量评价使用 BH FDR 校正。")
    lines.append("- 中性化：仓库没有历史流通市值与历史行业分类，市值/行业中性化明确标记为不可用，未用当前快照回填历史。")
    lines.append("")
    lines.append("## 研究局限与纪律\n")
    lines.append("- Phase 2 的 2016–2025 结果已经被查看，本阶段 2023–2025 不能称为完全未接触的独立样本外测试集。")
    lines.append("- 极端排名的分组归因（未来退市、ST 等）仅用于事后归因，不用于构造信号或股票池。")
    lines.append("- 本报告为研究记录，不构成投资建议；不包含实盘交易或券商接入。")
    lines.append("")
    lines.append("## 产物\n")
    lines.append("- `report.html`（交互式因子研究报告）、`factor_library_overview.html`（因子库总览）")
    lines.append("- `ic.parquet`, `rank_ic.parquet`, `quantile_returns.parquet`, `factor_decay.parquet`, `extreme_groups.parquet`, `turnover.parquet`, `stability.parquet`, `correlation.parquet`")
    lines.append("- `factors/<factor_id>/` 每个因子的完整分析结果与 `summary.json`、`data_quality.json`")
    (research_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _hypothesis_md(cfg: ResearchConfig, defs: list[dict[str, Any]]) -> str:
    lines = [f"# Research Hypothesis — {cfg.title or cfg.research_id}", ""]
    lines.append(cfg.hypothesis.strip() if cfg.hypothesis else "(no hypothesis text supplied)")
    lines.append("")
    lines.append("## Factors")
    for d in defs:
        lines.append(f"- `{d['factor_id']}` ({d.get('display_name')}): `{d.get('formula')}` — {d.get('hypothesis', '')}")
    lines.append("")
    lines.append("## Data & sample")
    lines.append(f"- window: {cfg.start_date} .. {cfg.end_date}; universe markets: {list(cfg.markets)}; boards: {list(cfg.boards) or 'all'}; benchmark: {cfg.benchmark_symbol}")
    lines.append(f"- research stage label: **{cfg.research_stage}**")
    lines.append("")
    lines.append("## Discipline notes")
    lines.append("- Results on 2016–2025 are exploratory/confirmatory only as labelled; prior Phase 2 results were viewed before Phase 3.")
    lines.append("- No parameter tuning on out-of-sample data; all attempted factors/configs are recorded under artifacts/research/.")
    lines.append("- Synthetic test data is labelled there and never presented as real research.")
    return "\n".join(lines) + "\n"


def _definition_fingerprint(cfg: ResearchConfig) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in cfg.factors:
        _, d = _analysis_config_for(cfg, f)
        out[d["factor_id"]] = d.get("implementation_hash") or ""
    return out


def default_research_id(cfg: ResearchConfig) -> str:
    if cfg.research_id:
        return cfg.research_id
    config_hash = cfg.config_hash()
    first = cfg.factors[0].factor_id
    return f"res_{_slug(first)}_{config_hash[3:11]}"


def run_research(
    store: DataStore,
    cfg: ResearchConfig,
    *,
    research_id: str | None = None,
    force: bool = False,
    progress: Any | None = None,
) -> dict[str, Any]:
    """Run (or resume) a factor research experiment and write all artifacts."""
    for f in cfg.factors:
        with contextlib.suppress(ValueError):
            f.factor_id = normalize_factor(f.factor_id)
    artifacts_dir = store.settings.artifacts_dir
    config_hash = cfg.config_hash()
    rid = research_id or default_research_id(cfg)
    cfg.research_id = rid
    research_dir = artifacts_dir / "research" / rid
    research_dir.mkdir(parents=True, exist_ok=True)
    meta_path = research_dir / "metadata.json"
    if meta_path.exists() and not force:
        existing = json.loads(meta_path.read_text(encoding="utf-8"))
        resume_ok = False
        if (
            existing.get("status") == "succeeded"
            and existing.get("config_hash") == config_hash
            and (research_dir / "summary.md").exists()
            and (research_dir / "factor_summary.json").exists()
        ):
            try:
                current_dv = store.current_data_version()
                current_fp = _definition_fingerprint(cfg)
                existing_fp = {
                    d.get("factor_id"): d.get("implementation_hash")
                    for d in (existing.get("factor_definitions") or [])
                }
                resume_ok = (
                    existing.get("data_version") == current_dv
                    and existing_fp == current_fp
                )
            except Exception:  # noqa: BLE001
                resume_ok = False
        if resume_ok:
            existing["resumed"] = True
            return existing

    started_at = now_iso()
    t0 = time.perf_counter()
    timings: dict[str, float] = {}
    resolved_defs: list[dict[str, Any]] = []
    factor_analysis_cfgs: dict[str, FactorAnalysisConfig] = {}
    config_payload = cfg.to_dict()
    (research_dir / "config.yaml").write_text(dump_config_yaml(config_payload), encoding="utf-8")
    meta: dict[str, Any] = {
        "run_id": rid,
        "research_id": rid,
        "title": cfg.title,
        "research_type": cfg.research_type,
        "research_stage": cfg.research_stage,
        "status": "running",
        "started_at": started_at,
        "config_hash": config_hash,
        "universe_hash": cfg.universe_hash(),
        "data_version": store.current_data_version(),
        "factors": [f.factor_id for f in cfg.factors],
        "factor_definitions": resolved_defs,
        "timings": timings,
    }
    _write_json(meta_path, meta)
    factor_store = FactorStore(artifacts_dir)
    checkpoints_dir = research_dir / "checkpoints"
    checkpoints_dir.mkdir(parents=True, exist_ok=True)
    try:
        if cfg.research_stage not in ("exploratory", "confirmatory"):
            raise QuantlabError(
                f"research_stage must be exploratory|confirmatory, got {cfg.research_stage!r}"
            )
        if (
            cfg.holdout_start is not None
            and cfg.holdout_end is not None
            and cfg.holdout_end < cfg.holdout_start
        ):
            raise QuantlabError("holdout end must be >= holdout start")
        if cfg.research_stage == "confirmatory" and cfg.holdout_start is None:
            raise QuantlabError(
                "confirmatory research requires an explicit reserved holdout window in config `holdout`"
            )
        if cfg.holdout_start is not None and cfg.end_date >= cfg.holdout_start:
            raise QuantlabError(
                f"analysis end {cfg.end_date} overlaps the reserved holdout starting {cfg.holdout_start}; "
                "choose an analysis window strictly before the holdout"
            )
        for f in cfg.factors:
            with contextlib.suppress(ValueError):
                f.factor_id = normalize_factor(f.factor_id)
        seen_ids: set[str] = set()
        for f in cfg.factors:
            if f.factor_id in seen_ids:
                raise QuantlabError(
                    f"duplicate factor id {f.factor_id!r} in one research config; "
                    "use separate runs for parameter variants"
                )
            seen_ids.add(f.factor_id)
        for f in cfg.factors:
            acfg, d = _analysis_config_for(cfg, f)
            factor_analysis_cfgs[f.factor_id] = acfg
            resolved_defs.append(d)
        (research_dir / "hypothesis.md").write_text(_hypothesis_md(cfg, resolved_defs), encoding="utf-8")
        meta["factor_definitions"] = resolved_defs
        t_panel = time.perf_counter()
        panel = load_research_panel(
            store,
            start_date=cfg.start_date,
            end_date=cfg.end_date,
            warmup_calendar_days=cfg.warmup_calendar_days,
            label_buffer_calendar_days=(
                min(
                    cfg.label_buffer_calendar_days,
                    max(0, (cfg.holdout_start - cfg.end_date).days - 1),
                )
                if cfg.holdout_start is not None
                else cfg.label_buffer_calendar_days
            ),
            symbols=list(cfg.symbols) or None,
            markets=cfg.markets,
            boards=cfg.boards,
            benchmark_symbol=cfg.benchmark_symbol,
        )
        input_blob = json.dumps(
            {
                "data_version": panel.data_version,
                "config_hash": config_hash,
                "universe_hash": cfg.universe_hash(),
                "bars_rows": panel.stats.bars_rows,
                "calendar_days": panel.n_dates,
                "symbols": panel.n_symbols,
            },
            sort_keys=True,
        )
        input_hash = "ih_" + hashlib.sha256(input_blob.encode("utf-8")).hexdigest()[:16]
        meta["input_hash"] = input_hash
        meta["panel"] = panel.metadata()
        meta["neutralization_availability"] = exposure_availability(store)
        timings["panel_load"] = round(time.perf_counter() - t_panel, 4)
        calc = ForwardReturnCalculator(
            panel,
            ForwardReturnConfig(
                horizons=tuple(sorted(set(cfg.decay_horizons) | set(cfg.extreme_horizons) | set(cfg.quantile_horizons) | {cfg.primary_horizon})),
                delisted_haircut=cfg.delisted_haircut,
                max_entry_delay_days=cfg.max_entry_delay_days,
            ),
        )
        universe_hash = cfg.universe_hash()
        factor_paths: dict[str, dict[str, str]] = {}
        factor_summaries: dict[str, Any] = {}
        factor_quality: dict[str, Any] = {}
        library_rows: list[dict[str, Any]] = []
        window_dates = set(panel.window_dates)
        for spec in cfg.factors:
            fid = spec.factor_id
            acfg = factor_analysis_cfgs[fid]
            ckpt_path = checkpoints_dir / f"{fid}.json"
            fdir = research_dir / "factors" / fid
            frames_dir = fdir / "frames"
            defn = resolve_definition(
                get_default_registry().get(fid),
                parameters=acfg.parameters or None,
                window=acfg.window,
                min_observations=acfg.min_observations,
            )
            if (
                not force
                and ckpt_path.exists()
                and (fdir / "summary.json").exists()
                and (fdir / "library_row.json").exists()
            ):
                ck = json.loads(ckpt_path.read_text(encoding="utf-8"))
                if (
                    ck.get("status") == "done"
                    and ck.get("config_hash") == acfg.hash()
                    and ck.get("data_version") == panel.data_version
                    and ck.get("implementation_hash") == defn.implementation_hash
                ):
                    factor_paths[fid] = ck.get("paths", {})
                    factor_summaries[fid] = json.loads((fdir / "summary.json").read_text(encoding="utf-8"))
                    factor_quality[fid] = json.loads((fdir / "data_quality.json").read_text(encoding="utf-8")) if (fdir / "data_quality.json").exists() else {}
                    library_rows.append(json.loads((fdir / "library_row.json").read_text(encoding="utf-8")))
                    timings[f"factor_{fid}"] = ck.get("elapsed_seconds", 0.0)
                    continue
            t_f = time.perf_counter()
            wcfg = acfg.effective_window_config(defn)
            deps = sorted(set(defn.required_fields) | set(defn.dependency))
            raw_panel = None
            raw_rec = None
            if cfg.use_cache:
                raw_panel, raw_rec = factor_store.load_covering(
                    layer="raw",
                    factor_id=defn.factor_id,
                    implementation_hash=defn.implementation_hash,
                    parameters=defn.params_dict(),
                    window_config=wcfg.to_dict(),
                    data_version=panel.data_version,
                    start=cfg.start_date,
                    end=cfg.end_date,
                    preprocessing_hash="",
                    universe_hash=universe_hash,
                    dependencies=deps,
                )
            cache_hit = raw_panel is not None
            if raw_panel is None:
                full = compute_factor_panel_ex(
                    panel.bars, defn, window_config=wcfg, calendar=panel.calendar
                )
                raw_panel = full.filter(
                    pl.col("date").is_in(list(window_dates))
                )
                if cfg.use_cache:
                    raw_rec = factor_store.save(
                        raw_panel,
                        layer="raw",
                        factor_id=defn.factor_id,
                        implementation_hash=defn.implementation_hash,
                        parameters=defn.params_dict(),
                        window_config=wcfg.to_dict(),
                        data_version=panel.data_version,
                        start=cfg.start_date,
                        end=cfg.end_date,
                        preprocessing_hash="",
                        universe_hash=universe_hash,
                        dependencies=deps,
                        factor_version=defn.version,
                        extra={"window_mode": wcfg.window_mode},
                    )
            # preprocessed layer cache / save
            pre_panel_path = None
            if not _is_identity(acfg.preprocess):
                pre_hash = acfg.preprocess.hash()
                pre_panel = None
                pre_rec = None
                if cfg.use_cache:
                    pre_panel, pre_rec = factor_store.load_covering(
                        layer="preprocessed",
                        factor_id=defn.factor_id,
                        implementation_hash=defn.implementation_hash,
                        parameters=defn.params_dict(),
                        window_config=wcfg.to_dict(),
                        data_version=panel.data_version,
                        start=cfg.start_date,
                        end=cfg.end_date,
                        preprocessing_hash=pre_hash,
                        universe_hash=universe_hash,
                        dependencies=deps,
                    )
                if pre_panel is None:
                    pp = preprocess_panel(raw_panel, acfg.preprocess)
                    pre_panel = pp.frame
                    if cfg.use_cache:
                        pre_rec = factor_store.save(
                            pre_panel,
                            layer="preprocessed",
                            factor_id=defn.factor_id,
                            implementation_hash=defn.implementation_hash,
                            parameters=defn.params_dict(),
                            window_config=wcfg.to_dict(),
                            data_version=panel.data_version,
                            start=cfg.start_date,
                            end=cfg.end_date,
                            preprocessing_hash=pre_hash,
                            universe_hash=universe_hash,
                            dependencies=deps,
                            factor_version=defn.version,
                        )
                if pre_rec is not None:
                    pre_panel_path = pre_rec["path"]
            result = run_factor_analysis(
                panel, calc, acfg, factor_panel_raw=raw_panel, definition_override=get_default_registry().get(fid)
            )
            paths = _write_factor_artifacts(frames_dir, result)
            # copy/rewrite key summary files at factor root for resume convenience
            _write_json(fdir / "summary.json", result.summary)
            _write_json(fdir / "data_quality.json", result.data_quality)
            lrow = _library_row(result, acfg)
            _write_json(fdir / "library_row.json", lrow)
            elapsed_f = round(time.perf_counter() - t_f, 4)
            timings[f"factor_{fid}"] = elapsed_f
            ck = {
                "status": "done",
                "factor_id": fid,
                "config_hash": acfg.hash(),
                "data_version": panel.data_version,
                "implementation_hash": defn.implementation_hash,
                "cache_hit": cache_hit,
                "elapsed_seconds": elapsed_f,
                "paths": {k: str(v) for k, v in paths.items()},
                "raw_cache_path": raw_rec["path"] if raw_rec else None,
                "preprocessed_cache_path": pre_panel_path,
            }
            _write_json(ckpt_path, ck)
            factor_paths[fid] = ck["paths"]
            factor_summaries[fid] = result.summary
            factor_quality[fid] = result.data_quality
            library_rows.append(lrow)
            if progress is not None:
                progress(fid, elapsed_f)

        # FDR across factors (primary Rank IC Newey-West p-values)
        pvals = [r.get("rank_ic_nw_p_value") for r in library_rows]
        fdr = fdr_adjust(pvals, alpha=0.05)
        for r, fr in zip(library_rows, fdr, strict=True):
            r["fdr_q_value_rank_ic"] = fr.get("q_value")
            r["fdr_reject_5pct"] = fr.get("reject")
            r["fdr_p_value_used"] = fr.get("p_value")
        pvals_ic = [r.get("ic_p_value") for r in library_rows]
        fdr_ic = fdr_adjust(pvals_ic, alpha=0.05)
        for r, fr in zip(library_rows, fdr_ic, strict=True):
            r["fdr_q_value_ic"] = fr.get("q_value")
            r["fdr_reject_ic_5pct"] = fr.get("reject")
        library_frame = pl.DataFrame(library_rows) if library_rows else pl.DataFrame()
        write_parquet_atomic(library_frame, research_dir / "library_summary.parquet")

        # primary factor top-level artifacts
        primary_fid = cfg.factors[0].factor_id
        pdir = research_dir / "factors" / primary_fid / "frames"
        def _copy(src: str, dst: str, *, required: bool = True) -> None:
            p = pdir / f"{src}.parquet"
            if p.exists():
                (research_dir / dst).write_bytes(p.read_bytes())
            elif required:
                write_parquet_atomic(pl.DataFrame(), research_dir / dst)

        _copy("ic", "ic.parquet")
        if (pdir / "ic.parquet").exists():
            icf = pl.read_parquet(pdir / "ic.parquet")
            rank_cols = [c for c in icf.columns if "rank_ic" in c]
            write_parquet_atomic(icf.select(["date", *rank_cols]), research_dir / "rank_ic.parquet")
        _copy("quantile_returns", "quantile_returns.parquet")
        _copy("factor_decay", "factor_decay.parquet")
        if (pdir / "extreme_groups.parquet").exists():
            _copy("extreme_groups", "extreme_groups.parquet")
        else:
            write_parquet_atomic(pl.DataFrame(), research_dir / "extreme_groups.parquet")
        _copy("turnover", "turnover.parquet")
        _copy("stability", "stability.parquet")
        for extra_src, extra_dst in (
            ("quantile_nav", "quantile_nav.parquet"),
            ("quantile_per_date", "quantile_per_date.parquet"),
            ("extreme_value_bins", "extreme_value_bins.parquet"),
            ("extreme_heatmap", "extreme_heatmap.parquet"),
            ("extreme_rank_curve", "extreme_rank_curve.parquet"),
            ("extreme_scatter", "extreme_scatter.parquet"),
            ("forward_return_samples", "forward_return_samples.parquet"),
            ("monthly_ic", "monthly_ic.parquet"),
            ("yearly_ic", "yearly_ic.parquet"),
            ("monthly_rank_ic", "monthly_rank_ic.parquet"),
            ("yearly_rank_ic", "yearly_rank_ic.parquet"),
        ):
            _copy(extra_src, extra_dst)

        # ensure the required top-level artifact exists even for single-factor runs
        if not (research_dir / "correlation.parquet").exists():
            write_parquet_atomic(pl.DataFrame(), research_dir / "correlation.parquet")

        # correlation across factors
        correlation_summary = None
        if cfg.include_correlation and len(cfg.factors) >= 2:
            t_corr = time.perf_counter()
            corr_path = research_dir / "correlation.parquet"
            factor_matrices: dict[str, np.ndarray] = {}
            for spec in cfg.factors:
                fid = spec.factor_id
                ck = json.loads((checkpoints_dir / f"{fid}.json").read_text(encoding="utf-8"))
                path_str = ck.get("preprocessed_cache_path") or ck.get("raw_cache_path")
                frame = None
                if path_str and Path(path_str).exists():
                    frame = pl.read_parquet(path_str)
                else:
                    # fallback when caching is disabled: recompute the window panel
                    acfg_corr = factor_analysis_cfgs[fid]
                    reg = get_default_registry()
                    base_defn = reg.get(fid)
                    defn_c = resolve_definition(
                        base_defn,
                        parameters=acfg_corr.parameters or None,
                        window=acfg_corr.window,
                        min_observations=acfg_corr.min_observations,
                    )
                    wcfg_c = acfg_corr.effective_window_config(defn_c)
                    frame = compute_factor_panel_ex(
                        panel.bars, defn_c, window_config=wcfg_c, calendar=panel.calendar
                    ).filter(pl.col("date").is_in(panel.window_dates))
                    if not _is_identity(acfg_corr.preprocess):
                        frame = preprocess_panel(frame, acfg_corr.preprocess).frame
                mat = panel.matrix_from_long(frame, "factor_value")[panel.window_rows]
                factor_matrices[fid] = mat.astype(np.float32)
            if len(factor_matrices) >= 2:
                higher = {
                    fid: next(d for d in resolved_defs if d["factor_id"] == fid)["direction"] == "higher_is_better"
                    for fid in factor_matrices
                }
                primary_h = cfg.primary_horizon
                fwd = calc.forward_returns(primary_h, cfg.return_mode, cfg.sample)[panel.window_rows]
                style = {
                    "log_amount": np.log1p(np.maximum(panel.amount[panel.window_rows], 0)).astype(np.float32),
                    "volatility_20": panel.return_volatility(20)[panel.window_rows].astype(np.float32),
                    "price": panel.raw_close[panel.window_rows].astype(np.float32),
                }
                corr_res = correlation_analysis(
                    factor_matrices,
                    fwd,
                    panel.window_dates,
                    higher_is_better=higher,
                    config=CorrelationConfig(min_obs=cfg.min_obs),
                    style_exposures=style,
                )
                correlation_summary = corr_res["summary"]
                for name, frame in (
                    ("correlation.parquet", corr_res["pair_frame"]),
                    ("correlation_matrix.parquet", corr_res["matrix_frame"]),
                    ("correlation_long_short.parquet", corr_res["long_short_corr_frame"]),
                    ("correlation_rolling.parquet", corr_res["rolling_frame"]),
                    ("correlation_incremental.parquet", corr_res["incremental_frame"]),
                    ("correlation_style.parquet", corr_res["style_frame"]),
                ):
                    write_parquet_atomic(frame, research_dir / name)
                _write_json(research_dir / "correlation_summary.json", correlation_summary)
                factor_matrices.clear()
            else:
                write_parquet_atomic(pl.DataFrame(), corr_path)
            timings["correlation"] = round(time.perf_counter() - t_corr, 4)

        factor_summary = {
            "research_id": rid,
            "title": cfg.title,
            "hypothesis": cfg.hypothesis,
            "research_type": cfg.research_type,
            "research_stage": cfg.research_stage,
            "data_version": meta["data_version"],
            "config_hash": config_hash,
            "input_hash": input_hash,
            "universe_hash": universe_hash,
            "window": {"start": cfg.start_date.isoformat(), "end": cfg.end_date.isoformat()},
            "config": config_payload,
            "panel": panel.metadata(),
            "neutralization_availability": meta["neutralization_availability"],
            "factor_definitions": resolved_defs,
            "factors": factor_summaries,
            "library_summary": library_rows,
            "correlation": correlation_summary,
            "research_notes": {
                "exploratory_vs_confirmatory": (
                    f"research_stage={cfg.research_stage}; Phase 2 2016-2025 results were already viewed, "
                    "so 2023-2025 is not a pristine untouched out-of-sample set for new hypotheses."
                ),
                "attempts_recorded": [f.factor_id for f in cfg.factors],
                "not_investment_advice": True,
            },
        }
        _write_json(research_dir / "factor_summary.json", factor_summary)
        _write_json(
            research_dir / "data_quality.json",
            {
                "panel": panel.metadata(),
                "factors": factor_quality,
                "neutralization_availability": meta["neutralization_availability"],
                "forward_return_missing": {
                    fid: (factor_summaries[fid].get("data_quality_summary") or {}) for fid in factor_summaries
                },
            },
        )
        meta.update(
            {
                "status": "succeeded",
                "finished_at": now_iso(),
                "elapsed_seconds": round(time.perf_counter() - t0, 4),
                "timings": timings,
                "input_hash": input_hash,
                "peak_rss_bytes": peak_rss_bytes(),
                "git": git_info(),
                "packages": package_versions(),
                "library_rows": len(library_rows),
                "artifacts_dir": str(research_dir),
            }
        )
        _write_json(meta_path, meta)
        _write_summary_md(research_dir, cfg, meta, library_frame, factor_summaries)
        # HTML reports (best-effort after artifacts; deterministic from saved files)
        try:
            from quantlab.research.report_html import (
                generate_factor_library_overview,
                generate_factor_report,
            )

            generate_factor_report(research_dir, cfg=cfg)
            generate_factor_library_overview(research_dir, cfg=cfg)
        except Exception as exc:  # noqa: BLE001
            meta["report_error"] = f"{type(exc).__name__}: {exc}"
            _write_json(meta_path, meta)
        return meta
    except Exception as exc:  # noqa: BLE001
        meta.update(
            {
                "status": "failed",
                "finished_at": now_iso(),
                "elapsed_seconds": round(time.perf_counter() - t0, 4),
                "timings": timings,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc()[-8000:],
            }
        )
        _write_json(meta_path, meta)
        raise
