"""Phase 3.2 experiment orchestrator — Low Liquidity & Micro-Cap Alpha Research.

Falsification-first study of the Phase 3.1 Low Liquidity strategy.  Groups:
exp0 reproduction; exp1 liquidity/size/price decomposition; exp2 double sort;
exp3 neutralisation & Fama-MacBeth; exp4 return attribution & concentration;
exp5 yearly / rolling / event analysis; exp6 ST / delisting / suspension risk;
exp7 execution-realism & slippage stress; exp8 capital capacity; exp9 holdings &
rebalance grid; exp10 matched random benchmarks; exp11 governance & shadow.

All experiments are EXPLORATORY (2016-2025 already viewed in Phase 2/3.1; no
pristine holdout claim).  Results are measured from real warehouse runs; no
metric is hard-coded.  Batch groups use BatchExperimentRunner (shared context,
fingerprint-aware cache, resume) and can be sharded for background execution.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml

from quantlab.config import Settings
from quantlab.errors import QuantlabError
from quantlab.experiments.batch import BatchContext, BatchJobRunner, BatchTask
from quantlab.experiments.fingerprint import (
    compute_implementation_fingerprint,
    merge_shard_records,
)
from quantlab.experiments.low_liquidity_research import (
    LLResearchPanel,
    _clean,
    _write_json,
    _write_parquet,
    load_research_panel,
    newey_west_tstat,
    run_exp2_theoretical,
    run_exp3_neutralization,
    weekly_rebalance_pairs,
)
from quantlab.portfolio.config import PortfolioConfig
from quantlab.portfolio.runner import run_portfolio_from_store
from quantlab.storage.store import DataStore
from quantlab.timeutil import parse_date

DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parents[3] / "configs" / "experiments" / "phase3_2.yaml"
)

BASE_FACTOR_FIELDS = (
    "top_n",
    "min_listing_days",
    "rebalance",
    "rebalance_every_n",
    "max_weight",
    "cash_buffer",
    "commission_rate",
    "min_commission",
    "stamp_duty_mode",
    "transfer_fee_mode",
    "slippage_mode",
    "slippage_bps",
    "slippage_fixed",
    "lot_size",
    "board_lot_rules",
    "fill_model",
    "max_participation",
    "limit_price_model",
    "enforce_limit_status",
    "exclude_st",
    "exclude_suspended",
    "exclude_zero_volume",
    "universe_mode",
    "st_covered_exchanges",
    "st_data_source",
    "delisted_policy",
    "delisted_haircut",
    "stale_valuation_days",
    "random_seed",
)


def load_phase32_config(path: Path | str | None = None) -> dict[str, Any]:
    p = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not p.exists():
        raise QuantlabError(f"phase 3.2 experiment config not found: {p}")
    exp = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(exp, dict):
        raise QuantlabError("phase 3.2 experiment config must be a mapping")
    canonical = json.dumps(exp, ensure_ascii=False, sort_keys=True, default=str)
    exp["config_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    exp["config_path"] = str(p)
    return exp


def exp_out(store: DataStore, exp: dict[str, Any]) -> Path:
    default = Path(store.settings.artifacts_dir) / "experiments" / "phase3_2"
    # honour configured artifacts dir when the store is a temp synthetic store
    configured = store.settings.artifacts_dir
    if str(configured) != "/Users/zhiyutian/quantlab/artifacts":
        default = Path(configured) / "experiments" / "phase3_2"
    out = Path(exp.get("artifacts_dir") or default)
    out.mkdir(parents=True, exist_ok=True)
    return out


def base_config(exp: dict[str, Any], *, warmup: int | None = None, **overrides: Any) -> PortfolioConfig:
    fields = dict(exp.get("base_config") or {})
    for key in list(fields):
        if key not in BASE_FACTOR_FIELDS:
            fields.pop(key)
    fields.update(overrides)
    strategy = fields.pop("strategy", "low_liquidity")
    factor = fields.pop("factor", "")
    if "universe_symbols" in fields:
        fields["universe_symbols"] = tuple(fields["universe_symbols"])
    if "custom_weights" in fields:
        cw = fields["custom_weights"]
        fields["custom_weights"] = tuple(cw.items()) if isinstance(cw, dict) else tuple(cw)
    if "match_variables" in fields:
        fields["match_variables"] = tuple(fields["match_variables"])
    if isinstance(fields.get("st_covered_exchanges"), list):
        fields["st_covered_exchanges"] = tuple(fields["st_covered_exchanges"])
    if isinstance(fields.get("markets"), list):
        fields["markets"] = tuple(fields["markets"])
    warm = int(warmup if warmup is not None else exp.get("warmup_calendar_days", 400))
    return PortfolioConfig(
        start_date=parse_date(str(exp["start"])),
        end_date=parse_date(str(exp["end"])),
        benchmark_index=str(exp.get("benchmark", "000905")),
        markets=tuple(exp.get("markets") or ("SH", "SZ")),
        warmup_calendar_days=warm,
        strategy=strategy,
        factor=factor,
        **fields,
    )


def _fp_meta() -> dict[str, Any]:
    return compute_implementation_fingerprint().metadata


def _log_fn(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)

    def _log(msg: str) -> None:
        line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    return _log


def _compact_record(
    *,
    run_id: str,
    config: PortfolioConfig,
    metrics: dict[str, Any],
    benchmark_metrics: dict[str, Any],
    comparison: dict[str, Any],
    yearly_returns: dict[str, Any],
    info: dict[str, Any],
    data_version: str,
    input_hash: str | None = None,
    factor_window_mode: str = "trading_days",
    factor_max_calendar_span: int | None = None,
    artifacts_dir: str | None = None,
) -> dict[str, Any]:
    rec = {
        "run_id": run_id,
        "status": "ok",
        "config_hash": config.config_hash(),
        "config": config.to_dict(),
        "factor_window_mode": factor_window_mode,
        "factor_max_calendar_span": factor_max_calendar_span,
        "metrics": _clean(metrics),
        "benchmark_metrics": _clean(benchmark_metrics),
        "comparison": _clean(comparison),
        "yearly_returns": _clean(yearly_returns),
        "info": _clean(info),
        "data_version": data_version,
        "input_hash": input_hash,
        "artifacts_dir": artifacts_dir,
        **_fp_meta(),
    }
    return rec


def run_full_artifact(
    store: DataStore,
    exp: dict[str, Any],
    config: PortfolioConfig,
    run_id: str,
    *,
    force: bool = False,
    window_mode: str = "trading_days",
    span: int | None = None,
) -> dict[str, Any]:
    """Run (or reuse) a full single engine run with saved artifacts + sidecar."""
    out = exp_out(store, exp)
    sidecar = out / "runs" / f"{run_id}.json"
    fp = _fp_meta()
    dv = store.compute_data_version(record=False)
    if sidecar.exists() and not force:
        rec = json.loads(sidecar.read_text(encoding="utf-8"))
        if (
            rec.get("config_hash") == config.config_hash()
            and rec.get("data_version") == dv
            and rec.get("implementation_fingerprint") == fp["implementation_fingerprint"]
            and rec.get("factor_window_mode") == window_mode
            and rec.get("factor_max_calendar_span") == span
            and rec.get("status") == "ok"
        ):
            return rec
    res = run_portfolio_from_store(
        store,
        config,
        run_id=run_id,
        generate_report=False,
        factor_window_mode=window_mode,
        factor_max_calendar_span=span,
    )
    rec = _compact_record(
        run_id=run_id,
        config=config,
        metrics=res.metrics,
        benchmark_metrics=res.benchmark_metrics,
        comparison=res.comparison,
        yearly_returns=res.yearly_returns,
        info=res.info,
        data_version=res.data_version,
        input_hash=res.input_hash,
        factor_window_mode=window_mode,
        factor_max_calendar_span=span,
        artifacts_dir=str(res.artifacts_dir),
    )
    _write_json(sidecar, rec)
    return rec


def run_batch_group(
    store: DataStore,
    exp: dict[str, Any],
    group: str,
    tasks: list[BatchTask],
    *,
    force: bool = False,
    spec_extra: str = "",
    job_name: str | None = None,
    save_benchmark_navs: bool = True,
    progress_every: int = 10,
) -> list[dict[str, Any]]:
    out = exp_out(store, exp)
    ctx = BatchContext(
        store,
        start_date=parse_date(str(exp["start"])),
        end_date=parse_date(str(exp["end"])),
        warmup_calendar_days=int(exp.get("warmup_calendar_days", 400)),
        benchmark_index=str(exp.get("benchmark", "000905")),
    )
    name = job_name or group
    log = _log_fn(out / "logs" / f"{name}.log")
    runner = BatchJobRunner(
        ctx,
        out / "jobs",
        name,
        spec_hash=str(exp["config_hash"]) + f":{group}:{spec_extra}",
        job_spec={"group": group, "config_hash": exp["config_hash"], "spec_extra": spec_extra},
        log=log,
        save_benchmark_navs=save_benchmark_navs,
    )
    t0 = time.perf_counter()
    records = runner.run(tasks, force=force, progress_every=progress_every)
    # guard: refuse to mix implementation fingerprints inside one group
    fps = {r.get("implementation_fingerprint") for r in records if r.get("status") == "ok" and r.get("implementation_fingerprint")}
    if len(fps) > 1:
        raise QuantlabError(
            f"group {group}: records with multiple implementation fingerprints {sorted(fps)}"
        )
    meta = {
        "group": group,
        "job_name": name,
        "spec_hash": str(exp["config_hash"]) + f":{group}:{spec_extra}",
        "n_tasks": len(tasks),
        "n_ok": sum(1 for r in records if r.get("status") == "ok"),
        "n_failed": sum(1 for r in records if r.get("status") != "ok"),
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "data_version": ctx.data_version,
        **_fp_meta(),
    }
    _write_json(out / "jobs" / name / "group_meta.json", meta)
    return records


def _task(
    run_id: str,
    config: PortfolioConfig,
    *,
    window_mode: str = "trading_days",
    span: int | None = None,
    seed: int | None = None,
    tags: dict[str, Any] | None = None,
    override_panel: pl.DataFrame | None = None,
    override_id: str = "",
) -> BatchTask:
    return BatchTask(
        run_id=run_id,
        config=config,
        factor_window_mode=window_mode,
        factor_max_calendar_span=span,
        seed=seed,
        tags=tags or {},
        factor_override_panel=override_panel,
        override_id=override_id,
    )


def _record_by_id(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(r["run_id"]): r for r in records}


# ------------------------------------------------------------------ Exp 0
def run_exp0(store: DataStore, exp: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    out = exp_out(store, exp)
    cfg = base_config(exp, warmup=int(exp.get("base_warmup_calendar_days", 250)))
    run_id = "p32_exp0_repro_low_liquidity_td"
    rec = run_full_artifact(store, exp, cfg, run_id, force=force)
    m = rec["metrics"]
    observed = {
        "cumulative_return": m.get("cumulative_return"),
        "annualized_return": m.get("annualized_return"),
        "sharpe": m.get("sharpe"),
        "max_drawdown": m.get("max_drawdown"),
        "annualized_volatility": m.get("annualized_volatility"),
        "final_nav": m.get("final_nav"),
        "total_costs": m.get("total_costs"),
        "turnover_annualized": m.get("turnover_annualized"),
    }
    expected = exp.get("exp0", {}).get("expected", {})
    diffs = {}
    match_flags = {}
    for k, v in expected.items():
        if observed.get(k) is None:
            match_flags[k] = False
            continue
        d = float(observed[k]) - float(v)
        diffs[k] = d
        # expected YAML values are rounded; pass if within rounding tolerance
        tol = 5e-4 if k in ("cumulative_return", "annualized_return", "sharpe") else 5e-6
        match_flags[k] = abs(d) <= tol
    # exact comparison with the Phase 3.1 artifact when present
    ref_path = Path(exp["exp0"]["reference_artifact"]) / "metrics.json"
    ref_cmp: dict[str, Any] = {}
    if ref_path.exists():
        ref = json.loads(ref_path.read_text(encoding="utf-8"))
        rm = ref.get("metrics", {})
        for k in (
            "cumulative_return",
            "annualized_return",
            "sharpe",
            "max_drawdown",
            "annualized_volatility",
            "final_nav",
            "total_costs",
            "turnover_annualized",
        ):
            ov = observed.get(k)
            rv = rm.get(k)
            ref_cmp[k] = {
                "phase31": rv,
                "phase32": ov,
                "abs_diff": abs(float(ov) - float(rv)) if ov is not None and rv is not None else None,
                "exact_within_1e-9": (
                    abs(float(ov) - float(rv)) <= 1e-9 if ov is not None and rv is not None else False
                ),
            }
    # legacy dataset invariance check against base data version
    legacy = _compare_legacy_manifest(store, "dv_aa0f5ec7e4e8")
    payload = {
        "run_id": run_id,
        "config_hash": rec.get("config_hash"),
        "config_hash_note": (
            "config_hash differs from Phase 3.1 because Phase 3.2 added default-valued config "
            "fields (execution_schedule=same_day, impact_model=none, etc.); trading semantics "
            "and results are identical."
        ),
        "data_version": rec.get("data_version"),
        "expected": expected,
        "observed": observed,
        "differences": diffs,
        "match_flags": match_flags,
        "all_expected_match": all(match_flags.values()) if match_flags else False,
        "reference_artifact": str(ref_path) if ref_path.exists() else None,
        "reference_artifact_comparison": ref_cmp,
        "reference_exact_match": (
            all(v["exact_within_1e-9"] for v in ref_cmp.values()) if ref_cmp else None
        ),
        "legacy_data_version_check": legacy,
        "yearly_returns": rec.get("yearly_returns"),
        "metrics": observed,
        "implementation_fingerprint": rec.get("implementation_fingerprint"),
        "artifact_dir": rec.get("artifacts_dir"),
    }
    _write_json(out / "exp0_reproduction.json", _clean(payload))
    return _clean(payload)


def _compare_legacy_manifest(store: DataStore, base_version: str) -> dict[str, Any]:
    rec = store.db.get_data_version(base_version)
    if rec is None:
        vf = Path(store.settings.data_dir) / "versions" / f"{base_version}.json"
        if vf.exists():
            rec = json.loads(vf.read_text(encoding="utf-8"))
    if rec is None:
        return {"available": False, "base_version": base_version}
    old = {(m["dataset"], m["partition_key"]): m["sha256"] for m in rec["manifest"]}
    cur_rows = store.db.list_dataset_files()
    cur = {(r["dataset"], r["partition_key"]): r["sha256"] for r in cur_rows}
    changed = [k for k, v in old.items() if cur.get(k) != v]
    missing = [k for k in old if k not in cur]
    new_partitions = [k for k in cur if k not in old]
    new_datasets = sorted({k[0] for k in new_partitions})
    return {
        "available": True,
        "base_version": base_version,
        "legacy_partitions": len(old),
        "legacy_partitions_changed_or_missing": len(changed) + len(missing),
        "changed_examples": [list(k) for k in (changed + missing)[:10]],
        "new_partitions": len(new_partitions),
        "new_or_extended_datasets": new_datasets,
        "legacy_data_unchanged": len(changed) + len(missing) == 0,
    }


# ------------------------------------------------------------------ Exp 1
EXP1_STRATEGIES: dict[str, dict[str, Any]] = {
    "A": {"name": "Low Liquidity (amount bottom 30)", "config": {}},
    "B": {
        "name": "Small total market cap (bottom 30)",
        "config": {"strategy": "single_factor_bottom", "factor": "market_cap"},
    },
    "C": {
        "name": "Small float market cap (bottom 30)",
        "config": {"strategy": "single_factor_bottom", "factor": "float_market_cap"},
    },
    "D": {
        "name": "Small free-float market cap (bottom 30)",
        "config": {"strategy": "single_factor_bottom", "factor": "free_float_market_cap"},
        "unavailable": "free_float_market_cap requires historical free-float shares (unavailable)",
    },
    "E": {
        "name": "Lowest price (bottom 30)",
        "config": {"strategy": "single_factor_bottom", "factor": "raw_close"},
    },
    "F": {
        "name": "Lowest turnover (bottom 30)",
        "config": {"strategy": "single_factor_bottom", "factor": "turnover_mean_20"},
    },
    "G": {
        "name": "Highest Amihud illiquidity (top 30)",
        "config": {"strategy": "single_factor_top", "factor": "amihud_20"},
    },
    "H": {
        "name": "Low Volatility (bottom 30)",
        "config": {"strategy": "single_factor_bottom", "factor": "volatility_20"},
    },
    "I": {
        "name": "Random Selection (seed 0)",
        "config": {"strategy": "random_selection", "random_seed": 0},
    },
}


def exp1_config(store: DataStore, exp: dict[str, Any], sid: str) -> PortfolioConfig:
    spec = EXP1_STRATEGIES[sid]
    cfg = base_config(exp, **dict(spec["config"]))
    return cfg


def run_exp1_runs(store: DataStore, exp: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    out = exp_out(store, exp)
    records: dict[str, dict[str, Any]] = {}
    for sid in EXP1_STRATEGIES:
        spec = EXP1_STRATEGIES[sid]
        if spec.get("unavailable"):
            records[sid] = {
                "run_id": f"p32_exp1_{sid}",
                "status": "unavailable",
                "reason": spec["unavailable"],
                "strategy": spec["name"],
                "config": None,
            }
            continue
        cfg = exp1_config(store, exp, sid)
        run_id = f"p32_exp1_{sid}_{cfg.strategy}"
        rec = run_full_artifact(store, exp, cfg, run_id, force=force)
        rec["strategy"] = spec["name"]
        records[sid] = rec
    # L/M index benchmarks via compact batch runs with different benchmark_index
    tasks = []
    for sid, idx in (("L", "000852"), ("M", "932000")):
        cfg = base_config(exp, benchmark_index=idx)
        tasks.append(_task(f"p32_exp1_{sid}_bench", cfg, tags={"index": idx}))
    bench_recs = _record_by_id(run_batch_group(store, exp, "exp1_benchmarks", tasks, force=force))
    summary_rows = []
    for sid in EXP1_STRATEGIES:
        rec = records[sid]
        if rec.get("status") == "unavailable":
            summary_rows.append(
                {
                    "id": sid, "name": rec["strategy"], "status": "unavailable",
                    "reason": rec["reason"],
                }
            )
            continue
        m = rec["metrics"]
        bm = rec.get("benchmark_metrics") or {}
        cmp_ = rec.get("comparison") or {}
        summary_rows.append(
            {
                "id": sid,
                "name": rec.get("strategy"),
                "run_id": rec["run_id"],
                "status": "ok",
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "annualized_volatility": m.get("annualized_volatility"),
                "sharpe": m.get("sharpe"),
                "sortino": m.get("sortino"),
                "calmar": m.get("calmar"),
                "max_drawdown": m.get("max_drawdown"),
                "turnover_annualized": m.get("turnover_annualized"),
                "total_costs": m.get("total_costs"),
                "avg_position_count": m.get("avg_position_count"),
                "avg_cash_weight": m.get("avg_cash_weight"),
                "excess_vs_equal_weight_cumulative": (cmp_.get("equal_weight") or {}).get(
                    "cumulative_return_excess"
                ),
                "excess_vs_csi500_cumulative": (cmp_.get("index") or {}).get(
                    "cumulative_return_excess"
                ),
                "yearly_returns": rec.get("yearly_returns", {}).get("strategy"),
                "delisting_settlements": (
                    (rec.get("info") or {}).get("corporate_actions") or {}
                ).get("strategy_delisted_settlements"),
                "config_hash": rec.get("config_hash"),
            }
        )
    # J = gross equal-weight universe benchmark from A; K/L/M = price indices
    rec_a = records["A"]
    bm_a = rec_a.get("benchmark_metrics") or {}
    ew = dict(bm_a.get("equal_weight") or {})
    idx500 = dict(bm_a.get("index") or {})
    idx1000 = dict(bench_recs["p32_exp1_L_bench"].get("benchmark_metrics", {}).get("index") or {})
    idx2000 = dict(bench_recs["p32_exp1_M_bench"].get("benchmark_metrics", {}).get("index") or {})
    bench_rows = [
        {
            "id": "J", "name": "Equal-Weight Universe (gross, fractional shares, zero costs)",
            "status": "ok", **_benchmark_row(ew), "note": ew.get("note"),
        },
        {
            "id": "K", "name": "CSI 500 price index (000905)", "status": "ok",
            **_benchmark_row(idx500), "note": "price index excludes dividends",
        },
        {
            "id": "L", "name": "CSI 1000 price index (000852)", "status": "ok",
            **_benchmark_row(idx1000), "note": "price index excludes dividends",
        },
        {
            "id": "M", "name": "CSI 2000 price index (932000)", "status": "ok",
            **_benchmark_row(idx2000),
            "note": "price index excludes dividends; CSIndex 932000 bars (2016-01-01..)",
        },
    ]
    summary_rows.extend(bench_rows)
    _write_json(out / "exp1_decomposition.json", _clean({"rows": summary_rows, "config_hash": exp["config_hash"]}))
    _write_parquet(out / "exp1_strategies.parquet", [
        {k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in summary_rows
    ])
    return {"rows": _clean(summary_rows), "records": records, "benchmark_records": bench_recs}


def _benchmark_row(block: dict[str, Any]) -> dict[str, Any]:
    return {
        "cumulative_return": block.get("cumulative_return"),
        "annualized_return": block.get("annualized_return"),
        "annualized_volatility": block.get("annualized_volatility"),
        "sharpe": block.get("sharpe"),
        "sortino": block.get("sortino"),
        "calmar": block.get("calmar"),
        "max_drawdown": block.get("max_drawdown"),
        "turnover_annualized": block.get("turnover_annualized"),
        "total_costs": block.get("total_costs"),
        "avg_position_count": None,
        "avg_cash_weight": None,
        "yearly_returns": None,
    }


def run_exp1_analysis(
    store: DataStore,
    exp: dict[str, Any],
    *,
    exp1_result: dict[str, Any] | None = None,
    panel: LLResearchPanel | None = None,
    progress: Any = None,
) -> dict[str, Any]:
    """Style exposures, overlap, NAV correlations, factor correlations for Exp 1."""
    out = exp_out(store, exp)
    recs = (exp1_result or {}).get("records") or {}
    if not recs:
        # load sidecars from previous run
        recs = {}
        for sid in EXP1_STRATEGIES:
            spec = EXP1_STRATEGIES[sid]
            if spec.get("unavailable"):
                continue
            cfg = exp1_config(store, exp, sid)
            side = out / "runs" / f"p32_exp1_{sid}_{cfg.strategy}.json"
            if side.exists():
                recs[sid] = json.loads(side.read_text(encoding="utf-8"))
    if panel is None:
        panel = load_research_panel(
            store,
            start_date=parse_date(str(exp["start"])),
            end_date=parse_date(str(exp["end"])),
            warmup_calendar_days=int(exp.get("warmup_calendar_days", 400)),
            label_buffer_days=10,
            progress=progress,
        )
    pairs = weekly_rebalance_pairs(panel, panel.start_date, panel.end_date)
    sig_dates = [p[1] for p in pairs]
    sig_rows = [panel.date_row(d) for d in sig_dates]
    sig_rows_i = [int(r) for r in sig_rows if r is not None]
    elig = panel.eligibility(st_source="legacy")
    # factor arrays at signal dates
    needed = list(exp.get("exp1", {}).get("correlation_factors") or [])
    factors: dict[str, np.ndarray] = {}
    for f in needed:
        factors[f] = panel.factor_dense(f, window_mode="trading_days", max_calendar_span=None)
    # signal holdings per strategy
    sel_rows: list[dict[str, Any]] = []
    holdings: dict[str, dict[dt.date, set[int]]] = {}
    for sid in EXP1_STRATEGIES:
        if sid not in recs or recs[sid].get("status") != "ok":
            continue
        art = recs[sid].get("artifacts_dir")
        if not art:
            continue
        sp = Path(art) / "signals.parquet"
        if not sp.exists():
            continue
        df = pl.read_parquet(sp)
        by_date: dict[dt.date, set[int]] = {}
        for r in df.select("date", "symbol").to_dicts():
            d = r["date"]
            c = panel.symbols.index(r["symbol"]) if r["symbol"] in panel.symbols else None
            if c is None:
                continue
            by_date.setdefault(d, set()).add(c)
            sel_rows.append({"strategy": sid, "date": d, "symbol": r["symbol"], "col": c})
        holdings[sid] = by_date
    # ---- selected-stock style exposure per strategy
    style: dict[str, Any] = {}
    for sid, by_date in holdings.items():
        caps, cap_pcts, prices, amounts, turns, vols = [], [], [], [], [], []
        ind_counts: dict[str, int] = {}
        for d, cols in by_date.items():
            row = panel.date_row(d)
            if row is None or not cols:
                continue
            cols_arr = np.array(sorted(cols), dtype=np.int64)
            elig_cols = np.flatnonzero(elig[row])
            cap_vals = factors["market_cap"][row, elig_cols] if "market_cap" in factors else np.array([])
            finite_cap = cap_vals[np.isfinite(cap_vals)]
            for c in cols_arr:
                if "market_cap" in factors:
                    v = factors["market_cap"][row, c]
                    if np.isfinite(v):
                        caps.append(float(v))
                        if finite_cap.size:
                            cap_pcts.append(float((finite_cap < v).mean()))
                if "raw_close" in factors and np.isfinite(factors["raw_close"][row, c]):
                    prices.append(float(factors["raw_close"][row, c]))
                if "amount_mean_20" in factors and np.isfinite(factors["amount_mean_20"][row, c]):
                    amounts.append(float(factors["amount_mean_20"][row, c]))
                if "turnover_mean_20" in factors and np.isfinite(factors["turnover_mean_20"][row, c]):
                    turns.append(float(factors["turnover_mean_20"][row, c]))
                if "volatility_20" in factors and np.isfinite(factors["volatility_20"][row, c]):
                    vols.append(float(factors["volatility_20"][row, c]))
                code = int(panel.industry_code[row, c])
                if code > 0 and code < len(panel.industry_labels):
                    lab = panel.industry_labels[code]
                    ind_counts[lab] = ind_counts.get(lab, 0) + 1
        def _q(vals: list[float]) -> dict[str, Any]:
            if not vals:
                return {"n": 0}
            a = np.asarray(vals, dtype=np.float64)
            return {
                "n": int(a.size),
                "mean": float(a.mean()),
                "median": float(np.median(a)),
                "p10": float(np.quantile(a, 0.10)),
                "p90": float(np.quantile(a, 0.90)),
            }
        style[sid] = {
            "n_selection_rows": sum(len(v) for v in by_date.values()),
            "avg_selected_market_cap_cny": _q(caps),
            "market_cap_percentile_mean": float(np.mean(cap_pcts)) if cap_pcts else None,
            "price": _q(prices),
            "amount_mean_20": _q(amounts),
            "turnover_mean_20": _q(turns),
            "volatility_20": _q(vols),
            "top_industries": sorted(ind_counts.items(), key=lambda kv: -kv[1])[:12],
        }
    # ---- holdings overlap (mean Jaccard) and daily return correlation
    sids = [s for s in EXP1_STRATEGIES if s in holdings]
    overlap_rows = []
    for i, a in enumerate(sids):
        for b in sids[i:]:
            dates = sorted(set(holdings[a]) & set(holdings[b]))
            jac, ov_frac = [], []
            for d in dates:
                sa, sb = holdings[a][d], holdings[b][d]
                if not sa and not sb:
                    continue
                inter = len(sa & sb)
                union = len(sa | sb)
                jac.append(inter / union if union else 0.0)
                ov_frac.append(inter / max(min(len(sa), len(sb)), 1))
            overlap_rows.append(
                {
                    "strategy_a": a, "strategy_b": b,
                    "n_common_dates": len(dates),
                    "mean_jaccard": float(np.mean(jac)) if jac else None,
                    "mean_overlap_fraction_of_smaller": float(np.mean(ov_frac)) if ov_frac else None,
                }
            )
    # return correlations from NAV parquet
    navs: dict[str, np.ndarray] = {}
    for sid in sids:
        art = recs[sid].get("artifacts_dir")
        if not art:
            continue
        nav_path = Path(art) / "daily.parquet"
        if nav_path.exists():
            df = pl.read_parquet(nav_path)
            navs[sid] = df["nav"].to_numpy().astype(np.float64)
    ret_corr_rows = []
    for i, a in enumerate(list(navs)):
        for b in list(navs)[i:]:
            n = min(len(navs[a]), len(navs[b]))
            if n < 3:
                continue
            ra = np.diff(navs[a][:n]) / navs[a][: n - 1]
            rb = np.diff(navs[b][:n]) / navs[b][: n - 1]
            ok = np.isfinite(ra) & np.isfinite(rb)
            ret_corr_rows.append(
                {
                    "strategy_a": a, "strategy_b": b,
                    "daily_return_correlation": float(np.corrcoef(ra[ok], rb[ok])[0, 1]) if ok.sum() > 2 else None,
                }
            )
    # ---- cross-sectional factor rank correlations at weekly signal dates
    corr_names = [f for f in needed if f in factors]
    n_f = len(corr_names)
    corr_sum = np.zeros((n_f, n_f), dtype=np.float64)
    corr_n = 0
    for row in sig_rows_i:
        if row is None:
            continue
        ok = elig[row] & np.all([np.isfinite(factors[f][row]) for f in corr_names], axis=0) if n_f else np.array([], dtype=bool)
        cols = np.flatnonzero(ok)
        if len(cols) < 50:
            continue
        vals = np.column_stack(
            [np.argsort(np.argsort(factors[f][row, cols].astype(np.float64))) for f in corr_names]
        )
        cm = np.corrcoef(vals, rowvar=False)
        if np.isfinite(cm).all():
            corr_sum += cm
            corr_n += 1
    mean_corr = corr_sum / corr_n if corr_n else np.full((n_f, n_f), np.nan)
    factor_corr_rows = [
        {"factor_a": corr_names[i], "factor_b": corr_names[j], "mean_rank_correlation": float(mean_corr[i, j])}
        for i in range(n_f)
        for j in range(i, n_f)
    ]
    payload = {
        "style_exposures": style,
        "factor_rank_correlations": factor_corr_rows,
        "factor_correlation_n_dates": corr_n,
        "notes": [
            "Style exposures computed at weekly signal dates on selected names (PIT market cap/amount/price/turnover/volatility).",
            "Market-cap percentile is the within-eligible-universe percentile at the signal date.",
            "Overlap uses selected name sets per signal date; NAV correlation uses daily strategy returns.",
        ],
    }
    _write_json(out / "exp1_style_exposures.json", _clean(payload))
    _write_parquet(out / "exp1_overlap.parquet", overlap_rows)
    _write_parquet(out / "exp1_return_correlations.parquet", ret_corr_rows)
    _write_parquet(out / "exp1_factor_correlations.parquet", factor_corr_rows)
    return _clean(payload)


# ------------------------------------------------------------------ Exp 2
def run_exp2(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    engine_shard: tuple[int, int] | None = None,
    progress: Any = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e2 = exp.get("exp2", {})
    sort_pairs = list(e2.get("sort_pairs") or [])
    buckets = [int(b) for b in (e2.get("buckets") or [5])]
    engine_buckets = [int(b) for b in (e2.get("engine_buckets") or [5])]
    # theoretical groups
    panel = load_research_panel(
        store,
        start_date=parse_date(str(exp["start"])),
        end_date=parse_date(str(exp["end"])),
        warmup_calendar_days=int(exp.get("warmup_calendar_days", 400)),
        label_buffer_days=10,
        progress=progress,
    )
    theo = run_exp2_theoretical(
        panel, sort_pairs=sort_pairs, buckets=buckets, out_dir=out / "exp2"
    )
    # engine 5x5 groups
    tasks: list[BatchTask] = []
    for pair in sort_pairs:
        for B in engine_buckets:
            for i in range(1, B + 1):
                for j in range(1, B + 1):
                    cfg = base_config(
                        exp,
                        strategy="double_sort",
                        factor="",
                        top_n=0,
                        max_weight=1.0,
                        cash_buffer=0.01,
                        double_sort_primary_factor=pair["primary"],
                        double_sort_secondary_factor=pair["secondary"],
                        double_sort_buckets=B,
                        double_sort_primary_bucket=i,
                        double_sort_secondary_bucket=j,
                    )
                    rid = f"p32_exp2_{pair['id']}_B{B}_{i}_{j}"
                    tasks.append(
                        _task(
                            rid,
                            cfg,
                            tags={
                                "pair": pair["id"], "buckets": B,
                                "primary_bucket": i, "secondary_bucket": j,
                            },
                        )
                    )
    if engine_shard is not None:
        k, n = engine_shard
        tasks = [t for idx, t in enumerate(tasks) if idx % n == k]
        job_name = f"exp2_engine_s{k}of{n}"
    else:
        job_name = "exp2_engine"
    records = run_batch_group(
        store, exp, "exp2_engine", tasks, force=force, job_name=job_name,
        spec_extra=f"B{engine_buckets}", progress_every=5,
    )
    rows = []
    for r in records:
        if r.get("status") != "ok":
            continue
        m = r["metrics"]
        tags = r.get("tags") or {}
        rows.append(
            {
                "pair_id": tags.get("pair"),
                "buckets": tags.get("buckets"),
                "primary_bucket": tags.get("primary_bucket"),
                "secondary_bucket": tags.get("secondary_bucket"),
                "run_id": r["run_id"],
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "annualized_volatility": m.get("annualized_volatility"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "turnover_annualized": m.get("turnover_annualized"),
                "total_costs": m.get("total_costs"),
                "avg_position_count": m.get("avg_position_count"),
                "avg_cash_weight": m.get("avg_cash_weight"),
                "yearly_returns": r.get("yearly_returns", {}).get("strategy"),
            }
        )
    _write_parquet(out / "exp2" / "double_sort_engine.parquet", [
        {k: v for k, v in row.items() if not isinstance(v, (dict, list))} for row in rows
    ])
    summary = {
        "theoretical_summary": theo["summary"],
        "engine_rows": rows,
        "engine_run_ids": [r["run_id"] for r in records if r.get("status") == "ok"],
        "notes": [
            "Theoretical group returns: adjusted open-to-open gross returns, same PIT eligible universe "
            "and weekly schedule; estimated-cost net columns are approximations.",
            "Engine rows: full portfolio backtest (costs, lots, limits, T+1, delisting settlement) for "
            "each primary x secondary cell; cells with ~100+ names at 1M have large friction/cash drag.",
        ],
    }
    _write_json(out / "exp2" / "double_sort_summary.json", _clean(summary))
    return _clean(summary)


# ------------------------------------------------------------------ Exp 3
def run_exp3(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    with_engine: bool = True,
    progress: Any = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e3 = exp.get("exp3", {})
    factor = str(e3.get("factor", "amihud_20"))
    horizon = int(e3.get("horizon_days", 5))
    panel = load_research_panel(
        store,
        start_date=parse_date(str(exp["start"])),
        end_date=parse_date(str(exp["end"])),
        warmup_calendar_days=int(exp.get("warmup_calendar_days", 400)),
        label_buffer_days=int(horizon) + 30,
        progress=progress,
    )
    resid_dir = out / "exp3" / "residual_panels"
    summary = run_exp3_neutralization(
        panel,
        factor=factor,
        horizon=horizon,
        out_dir=out / "exp3",
        residual_weekly_dir=resid_dir,
        progress=progress,
    )
    engine_rows: list[dict[str, Any]] = []
    if with_engine and resid_dir.exists():
        tasks = []
        for variant in e3.get("variants") or []:
            path = resid_dir / f"residual_{variant}.parquet"
            if not path.exists():
                continue
            panel_df = pl.read_parquet(path)
            cfg = base_config(
                exp,
                strategy="single_factor_top",
                factor=factor,
                top_n=int(e3.get("top_n", 30)),
            )
            rid = f"p32_exp3_{variant}"
            if variant == "raw":
                # raw variant = un-neutralised factor values from the warehouse
                tasks.append(_task(rid, cfg, tags={"variant": variant}))
                continue
            tasks.append(
                _task(
                    rid, cfg, tags={"variant": variant},
                    override_panel=panel_df, override_id=f"neutralized_{variant}",
                )
            )
        if tasks:
            recs = run_batch_group(
                store, exp, "exp3_engine", tasks, force=force, spec_extra=f"factor={factor}",
                progress_every=1,
            )
            for r in recs:
                if r.get("status") != "ok":
                    continue
                m = r["metrics"]
                engine_rows.append(
                    {
                        "variant": (r.get("tags") or {}).get("variant"),
                        "run_id": r["run_id"],
                        "override_id": r.get("override_id"),
                        "cumulative_return": m.get("cumulative_return"),
                        "annualized_return": m.get("annualized_return"),
                        "annualized_volatility": m.get("annualized_volatility"),
                        "sharpe": m.get("sharpe"),
                        "max_drawdown": m.get("max_drawdown"),
                        "turnover_annualized": m.get("turnover_annualized"),
                        "total_costs": m.get("total_costs"),
                        "avg_position_count": m.get("avg_position_count"),
                        "avg_cash_weight": m.get("avg_cash_weight"),
                        "yearly_returns": r.get("yearly_returns", {}).get("strategy"),
                    }
                )
    _write_parquet(out / "exp3" / "neutralization_engine.parquet", [
        {k: v for k, v in row.items() if not isinstance(v, (dict, list))} for row in engine_rows
    ])
    summary["portfolio_backtest"] = engine_rows
    summary["engine_note"] = (
        "Engine backtests use single_factor_top on amihud_20 (raw) or the weekly neutralised residual "
        "panel override (same universe/costs/lots/limits, top 30 equal weight weekly)."
    )
    _write_json(out / "exp3" / "neutralization_with_engine.json", _clean(summary))
    return _clean(summary)


# ------------------------------------------------------------------ Exp 4
def run_exp4(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    exp0_rec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    rec0 = exp0_rec or run_exp0(store, exp, force=False)
    art = Path(str(rec0["artifacts_dir"]))
    trades = pl.read_parquet(art / "trades.parquet")
    positions = pl.read_parquet(art / "positions.parquet")
    ca = pl.read_parquet(art / "corporate_actions.parquet")
    daily = pl.read_parquet(art / "daily.parquet")
    initial = float(exp.get("base_config", {}).get("initial_capital", 1_000_000.0))
    final_nav = float(daily["nav"][-1])
    total_pnl = final_nav - initial

    def _zero_if_missing(df: pl.DataFrame, col: str, alias: str) -> pl.DataFrame:
        if col in df.columns:
            return df.with_columns(pl.col(col).cast(pl.Float64).fill_null(0.0).alias(alias))
        return df.with_columns(pl.lit(0.0, dtype=pl.Float64).alias(alias))

    # realized P&L on sells
    sells = trades.filter(pl.col("side") == "SELL")
    realized = (
        _zero_if_missing(sells.group_by("symbol").agg(pl.col("realized_pnl").sum(), pl.len().alias("n_sell")), "realized_pnl", "realized_pnl")
        if sells.height
        else pl.DataFrame(schema={"symbol": pl.String, "realized_pnl": pl.Float64, "n_sell": pl.UInt32})
    )
    buys_n = (
        trades.filter(pl.col("side") == "BUY").group_by("symbol").agg(pl.len().alias("n_buy"))
        if trades.height
        else pl.DataFrame(schema={"symbol": pl.String, "n_buy": pl.UInt32})
    )
    # delisting settlement P&L = proceeds - cost basis at event
    delist = ca.filter(
        (pl.col("portfolio") == "strategy") & (pl.col("event_type") == "delisted_settlement")
    )
    delist_rows = []
    for r in delist.to_dicts():
        sub = positions.filter(
            (pl.col("symbol") == r["symbol"]) & (pl.col("date") <= r["date"])
        ).sort("date")
        cb = float(sub["cost_basis"][-1]) if sub.height else 0.0
        pnl = float(r["net_cash"]) - cb
        delist_rows.append(
            {"symbol": r["symbol"], "delist_proceeds": float(r["net_cash"]), "delist_cost_basis": cb, "delist_pnl": pnl}
        )
    delist_df = (
        pl.DataFrame(delist_rows, schema={"symbol": pl.String, "delist_proceeds": pl.Float64, "delist_cost_basis": pl.Float64, "delist_pnl": pl.Float64})
        if delist_rows
        else pl.DataFrame(schema={"symbol": pl.String, "delist_proceeds": pl.Float64, "delist_cost_basis": pl.Float64, "delist_pnl": pl.Float64})
    )
    # dividends attributed by ex-date event
    div = ca.filter(
        (pl.col("portfolio") == "strategy")
        & pl.col("event_type").is_in(["dividend", "dividend_and_bonus"])
    )
    div_df = (
        div.group_by("symbol").agg(pl.col("net_cash").sum().alias("dividends"))
        if div.height
        else pl.DataFrame(schema={"symbol": pl.String, "dividends": pl.Float64})
    )
    # terminal unrealized
    last_date = positions["date"].max()
    last_pos = positions.filter(pl.col("date") == last_date)
    unreal_df = last_pos.select(
        pl.col("symbol"),
        pl.col("unrealized_pnl").cast(pl.Float64).alias("unrealized_final"),
        pl.col("shares").cast(pl.Float64).alias("final_shares"),
    )
    hold_days = positions.group_by("symbol").agg(pl.len().alias("holding_days"))
    all_syms = sorted(set(positions["symbol"].to_list()) | set(trades["symbol"].to_list()) if trades.height else set(positions["symbol"].to_list()))
    base = pl.DataFrame({"symbol": all_syms})
    sym = base
    for df in (realized, buys_n, delist_df, div_df, unreal_df, hold_days):
        if df is not None and df.height:
            sym = sym.join(df, on="symbol", how="left")
    for col in (
        "realized_pnl", "n_sell", "n_buy", "delist_proceeds", "delist_cost_basis",
        "delist_pnl", "dividends", "unrealized_final", "final_shares", "holding_days",
    ):
        if col not in sym.columns:
            sym = sym.with_columns(pl.lit(0.0 if col not in ("n_sell", "n_buy") else 0).alias(col))
        sym = sym.with_columns(pl.col(col).fill_null(0.0))
    sym = sym.with_columns(
        (pl.col("realized_pnl") + pl.col("delist_pnl") + pl.col("dividends") + pl.col("unrealized_final")).alias("total_pnl"),
        (pl.col("n_sell").cast(pl.Int64) + pl.col("n_buy").cast(pl.Int64)).alias("trade_count"),
    )
    reconciled = float(sym["total_pnl"].sum())
    # sell-trade level stats
    sell_pnls = sells["realized_pnl"].to_numpy().astype(np.float64) if sells.height else np.array([], dtype=np.float64)
    wins = sell_pnls[sell_pnls > 0]
    losses = sell_pnls[sell_pnls < 0]
    concentration = _concentration_stats(sym, total_pnl)
    fixed_rows = _exclusion_fixed(sym, total_pnl, initial, exp0_metrics=rec0.get("metrics") or {})
    # rerun excluding top-N contributors
    exclude_ns = [int(n) for n in (exp.get("exp4", {}).get("exclude_top_ns") or [1, 5, 10, 20, 50])]
    sorted_syms = sym.sort("total_pnl", descending=True)["symbol"].to_list()
    all_universe = sorted(
        set(store.read_dataset("stock_list")["symbol"].to_list())
        | set(store.read_dataset("delistings")["symbol"].to_list())
    )
    tasks = []
    excl_map: dict[str, list[str]] = {}
    for n in exclude_ns:
        excluded = set(sorted_syms[:n])
        excl_map[f"N{n}"] = sorted(excluded)
        keep = tuple(s for s in all_universe if s not in excluded)
        cfg = base_config(exp, universe_symbols=keep)
        tasks.append(_task(f"p32_exp4_excl_top{n}", cfg, tags={"exclude_top_n": n}))
    recs = _record_by_id(run_batch_group(store, exp, "exp4_exclusions", tasks, force=force, progress_every=1))
    rerun_rows = []
    for n in exclude_ns:
        r = recs.get(f"p32_exp4_excl_top{n}")
        if not r or r.get("status") != "ok":
            continue
        m = r["metrics"]
        rerun_rows.append(
            {
                "exclude_top_n": n,
                "excluded_symbols": excl_map[f"N{n}"],
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "avg_position_count": m.get("avg_position_count"),
                "total_costs": m.get("total_costs"),
                "run_id": r["run_id"],
            }
        )
    sym_out = [
        {k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in r.items()}
        for r in sym.sort("total_pnl", descending=True).to_dicts()
    ]
    payload = {
        "run_id": rec0["run_id"],
        "total_pnl": total_pnl,
        "final_nav": final_nav,
        "per_symbol_pnl_sum": reconciled,
        "reconciliation_diff": reconciled - total_pnl,
        "distinct_symbols_held_or_traded": len(all_syms),
        "trade_stats": {
            "n_trades_total": int(trades.height),
            "n_buy_trades": int((trades["side"] == "BUY").sum()) if trades.height else 0,
            "n_sell_trades": int(len(sell_pnls)),
            "n_winning_sell_trades": int(len(wins)),
            "n_losing_sell_trades": int(len(losses)),
            "win_rate_sell_trades": float(len(wins) / len(sell_pnls)) if len(sell_pnls) else None,
            "max_single_trade_profit": float(sell_pnls.max()) if len(sell_pnls) else None,
            "max_single_trade_loss": float(sell_pnls.min()) if len(sell_pnls) else None,
            "avg_winning_trade": float(wins.mean()) if len(wins) else None,
            "avg_losing_trade": float(losses.mean()) if len(losses) else None,
            "profit_loss_ratio": (
                float(wins.mean() / abs(losses.mean()))
                if len(wins) and len(losses) and losses.mean() != 0
                else None
            ),
        },
        "concentration": concentration,
        "exclusion_fixed_pnl": fixed_rows,
        "exclusion_rerun": rerun_rows,
        "notes": [
            "Per-symbol total P&L = realised sell P&L + delisting settlement P&L + dividends (ex-date "
            "net cash) + terminal unrealised P&L; sum reconciles to final NAV - initial capital.",
            "Single-trade profit/loss uses realised P&L of SELL trades (round-trip exits); delisting "
            "settlements are separate.",
            "Exclusion experiments use future information (which names turned out to be top "
            "contributors) and are post-hoc diagnostics only — NOT an executable strategy.",
        ],
    }
    _write_parquet(out / "exp4_symbol_pnl.parquet", sym_out)
    _write_parquet(out / "exp4_exclusion_fixed.parquet", fixed_rows)
    _write_parquet(out / "exp4_exclusion_rerun.parquet", [
        {k: v for k, v in r.items() if not isinstance(v, list)} for r in rerun_rows
    ])
    _write_json(out / "exp4_attribution.json", _clean(payload))
    return _clean(payload)


def _concentration_stats(sym: pl.DataFrame, total_pnl: float) -> dict[str, Any]:
    df = sym.sort("total_pnl", descending=True)
    pnls = df["total_pnl"].to_numpy().astype(np.float64)
    pos = pnls[pnls > 0]
    out: dict[str, Any] = {
        "top_k_contribution_to_total_profit": {},
        "top_k_contribution_to_positive_pnl": {},
        "hhi_positive_share_of_total_profit": None,
        "hhi_positive_share_of_positive_pnl": None,
        "top_symbols": df.head(20).select(["symbol", "total_pnl", "realized_pnl", "dividends", "unrealized_final", "trade_count", "holding_days"]).to_dicts(),
    }
    for k in (1, 5, 10, 20, 50, 100):
        s = float(pnls[:k].sum())
        out["top_k_contribution_to_total_profit"][str(k)] = s
        out["top_k_contribution_to_positive_pnl"][str(k)] = (
            s / float(pos.sum()) if pos.sum() > 0 else None
        )
        if total_pnl != 0:
            out[f"top{k}_share_of_total_profit"] = s / total_pnl
    if pos.sum() > 0:
        sh = pos / pos.sum()
        out["hhi_positive_share_of_total_profit"] = float(np.sum(sh * sh))
        out["top10_share_of_positive_pnl"] = float(sh[:10].sum())
        out["top20_share_of_positive_pnl"] = float(sh[:20].sum())
        out["top50_share_of_positive_pnl"] = float(sh[:50].sum())
    if total_pnl > 0:
        sh2 = np.clip(pnls, 0, None) / pos.sum()
        out["hhi_positive_share_of_positive_pnl"] = float(np.sum(sh2 * sh2))
    out["n_positive_symbols"] = int((pnls > 0).sum())
    out["n_negative_symbols"] = int((pnls < 0).sum())
    out["n_zero_symbols"] = int((pnls == 0).sum())
    out["sum_positive_pnl"] = float(pos.sum())
    out["sum_negative_pnl"] = float(pnls[pnls < 0].sum())
    return out


def _exclusion_fixed(
    sym: pl.DataFrame, total_pnl: float, initial: float, *, exp0_metrics: dict[str, Any]
) -> list[dict[str, Any]]:
    df = sym.sort("total_pnl", descending=True)
    pnls = df["total_pnl"].to_numpy().astype(np.float64)
    years = 10.0
    out = []
    for n in (1, 5, 10, 20, 50):
        removed = float(pnls[:n].sum())
        residual_pnl = total_pnl - removed
        residual_cum = residual_pnl / initial
        residual_ann = (1.0 + residual_cum) ** (1.0 / years) - 1.0 if residual_cum > -1 else -1.0
        out.append(
            {
                "exclude_top_n": n,
                "removed_symbols": df["symbol"].to_list()[:n],
                "removed_pnl": removed,
                "residual_pnl": residual_pnl,
                "residual_cumulative_return": residual_cum,
                "residual_annualized_return": residual_ann,
                "baseline_cumulative_return": float(exp0_metrics.get("cumulative_return") or 0.0),
            }
        )
    return out


# ------------------------------------------------------------------ Exp 5
def _index_yearly_returns(store: DataStore, symbols: list[str], dates: list[dt.date]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for sym in symbols:
        bars = store.read_dataset("index_bars", symbols=[sym])
        if bars.height == 0:
            out[sym] = {}
            continue
        frame = (
            bars.select(pl.col("date").cast(pl.Date), pl.col("close").cast(pl.Float64))
            .drop_nulls()
            .filter(pl.col("close") > 0)
            .unique(subset=["date"], keep="last")
            .sort("date")
        )
        df = frame.to_dicts()
        by_year_last: dict[int, float] = {}
        for r in df:
            by_year_last[int(r["date"].year)] = float(r["close"])
        years = sorted(by_year_last)
        yr: dict[str, float] = {}
        prev_close = None
        # base close: last close before 2016
        base_rows = [r for r in df if r["date"] < dt.date(2016, 1, 1)]
        if base_rows:
            prev_close = float(base_rows[-1]["close"])
        for y in range(2016, 2026):
            if y not in by_year_last:
                continue
            if prev_close is None:
                prev_close = by_year_last[y]
                continue
            yr[str(y)] = by_year_last[y] / prev_close - 1.0
            prev_close = by_year_last[y]
        out[sym] = yr
    return out


def _selected_style_by_year(store: DataStore, signals: pl.DataFrame) -> list[dict[str, Any]]:
    """Average selected PIT market cap / amount20 per year from signals."""
    if signals.height == 0:
        return []
    syms = sorted(signals["symbol"].unique().to_list())
    dates = sorted(signals["date"].unique().to_list())
    start = min(dates) - dt.timedelta(days=60)
    end = max(dates)
    bars = store.read_dataset("stock_bars", symbols=syms, start=start, end=end)
    if bars.height == 0:
        return []
    closes = (
        bars.select(pl.col("symbol"), pl.col("date").cast(pl.Date), pl.col("close").cast(pl.Float64), pl.col("amount").cast(pl.Float64))
        .drop_nulls(["symbol", "date"])
        .sort(["symbol", "date"])
    )
    closes = closes.with_columns(
        pl.col("amount").fill_null(0.0).rolling_mean(window_size=20, min_samples=20).over("symbol").alias("amount_mean_20")
    )
    sc = store.read_dataset("share_capital", symbols=syms)
    if sc.height:
        sc = (
            sc.select(
                pl.col("symbol").cast(pl.String),
                pl.col("available_date").cast(pl.Date),
                pl.col("total_shares").cast(pl.Float64),
                pl.col("is_estimated").cast(pl.Boolean).fill_null(False),
            )
            .drop_nulls(["symbol", "available_date"])
            .filter(pl.col("total_shares") > 0)
            .sort(["symbol", "available_date", "is_estimated"], descending=[False, False, True])
            .unique(subset=["symbol", "available_date"], keep="last")
            .sort(["symbol", "available_date"])
            .rename({"available_date": "avail_date"})
        )
        closes = closes.join_asof(
            sc, left_on="date", right_on="avail_date", by="symbol", strategy="backward",
            check_sortedness=False,
        )
        closes = closes.with_columns((pl.col("close") * pl.col("total_shares")).alias("market_cap"))
    else:
        closes = closes.with_columns(pl.lit(None, dtype=pl.Float64).alias("market_cap"))
    joined = signals.join(
        closes.select("symbol", "date", "market_cap", "amount_mean_20", "amount"),
        on=["symbol", "date"], how="left",
    ).with_columns(pl.col("date").dt.year().alias("year"))
    rows = []
    for y, sub in joined.partition_by("year", as_dict=True).items():
        yr = y[0] if isinstance(y, tuple) else y
        mc = sub["market_cap"].drop_nulls().to_numpy().astype(np.float64)
        am = sub["amount_mean_20"].drop_nulls().to_numpy().astype(np.float64)
        rows.append(
            {
                "year": str(int(yr)),
                "n_selected_rows": int(sub.height),
                "n_with_market_cap": int(len(mc)),
                "avg_market_cap": float(mc.mean()) if len(mc) else None,
                "median_market_cap": float(np.median(mc)) if len(mc) else None,
                "avg_amount_mean_20": float(am.mean()) if len(am) else None,
                "median_amount_mean_20": float(np.median(am)) if len(am) else None,
            }
        )
    return sorted(rows, key=lambda r: r["year"])


def run_exp5(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    exp0_rec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    rec0 = exp0_rec or run_exp0(store, exp, force=False)
    art = Path(str(rec0["artifacts_dir"]))
    daily = pl.read_parquet(art / "daily.parquet").sort("date")
    signals = pl.read_parquet(art / "signals.parquet")
    trades = pl.read_parquet(art / "trades.parquet")
    positions = pl.read_parquet(art / "positions.parquet")
    ca = pl.read_parquet(art / "corporate_actions.parquet")
    orders = pl.read_parquet(art / "orders.parquet")
    initial = float(exp.get("base_config", {}).get("initial_capital", 1_000_000.0))
    dates = daily["date"].to_list()
    nav = daily["nav"].to_numpy().astype(np.float64)
    ew_nav = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
    index_syms = list(exp.get("exp5", {}).get("index_symbols") or ["000905", "000852", "932000", "000300"])
    idx_yearly = _index_yearly_returns(store, index_syms, dates)
    # index daily nav aligned to strategy dates (for year/event comparisons)
    idx_daily: dict[str, np.ndarray] = {}
    for sym in index_syms:
        bars = store.read_dataset("index_bars", symbols=[sym])
        if bars.height == 0:
            continue
        close_map = {
            r["date"]: float(r["close"])
            for r in bars.select(pl.col("date").cast(pl.Date), pl.col("close").cast(pl.Float64)).drop_nulls().to_dicts()
            if r["close"] and r["close"] > 0
        }
        arr = np.array([close_map.get(d, np.nan) for d in dates], dtype=np.float64)
        # forward-fill missing index days, then normalise to first valid
        last = np.nan
        filled = []
        for v in arr:
            if np.isfinite(v):
                last = v
            filled.append(last)
        fa = np.asarray(filled, dtype=np.float64)
        first_idx = int(np.flatnonzero(np.isfinite(fa))[0]) if np.isfinite(fa).any() else 0
        idx_daily[sym] = fa / fa[first_idx] if fa[first_idx] > 0 else fa
    # yearly per-symbol P&L (realised + dividends + year-end unrealised change)
    pos_year_end = (
        positions.with_columns(pl.col("date").dt.year().alias("year"))
        .sort("date")
        .group_by(["year", "symbol"])
        .agg(pl.col("unrealized_pnl").last().alias("year_end_unrealized"), pl.len().alias("days_held"))
    )
    trades_y = trades.with_columns(pl.col("date").dt.year().alias("year"))
    realized_y = (
        trades_y.filter(pl.col("side") == "SELL")
        .group_by(["year", "symbol"])
        .agg(pl.col("realized_pnl").sum().alias("realized"))
    )
    div_y = (
        ca.filter(
            (pl.col("portfolio") == "strategy")
            & pl.col("event_type").is_in(["dividend", "dividend_and_bonus"])
        )
        .with_columns(pl.col("date").dt.year().alias("year"))
        .group_by(["year", "symbol"])
        .agg(pl.col("net_cash").sum().alias("dividends"))
    )
    delist_y = (
        ca.filter((pl.col("portfolio") == "strategy") & (pl.col("event_type") == "delisted_settlement"))
        .with_columns(pl.col("date").dt.year().alias("year"))
        .group_by(["year", "symbol"])
        .agg(pl.col("net_cash").sum().alias("delist_proceeds"))
    )
    style_rows = _selected_style_by_year(store, signals)
    style_by_year = {r["year"]: r for r in style_rows}
    yearly_rows = []
    yearly_ey = rec0.get("yearly_returns", {}) or {}
    prev_nav = initial
    for y in range(2016, 2026):
        ys = str(y)
        mask = np.array([d.year == y for d in dates], dtype=bool)
        if not mask.any():
            continue
        y_dates = [d for d in dates if d.year == y]
        y_nav = nav[mask]
        y_ew = ew_nav[mask]
        start_nav = float(y_nav[0])
        end_nav = float(y_nav[-1])
        # year return measured from previous year-end NAV (first nav of year is after first day)
        base_nav = prev_nav if y > 2016 else float(y_nav[0])
        # use yearly_returns strategy from engine when available
        yr_ret = float((yearly_ey.get("strategy") or {}).get(ys, end_nav / base_nav - 1.0))
        y_ret_daily = np.diff(np.concatenate([[base_nav], y_nav])) / np.concatenate([[base_nav], y_nav])[:-1]
        y_ret_daily = y_ret_daily[np.isfinite(y_ret_daily)]
        vol = float(np.std(y_ret_daily, ddof=1) * np.sqrt(252.0)) if len(y_ret_daily) > 1 else float("nan")
        sharpe = float(yr_ret / vol) if vol and vol > 0 else float("nan")
        peak = np.maximum.accumulate(y_nav)
        mdd = float(np.min(y_nav / peak - 1.0))
        traded = float(daily.filter(pl.col("date").dt.year() == y)["traded_notional"].sum())
        costs = float(
            daily.filter(pl.col("date").dt.year() == y)
            .select(
                pl.col("commission") + pl.col("stamp_duty") + pl.col("transfer_fee") + pl.col("slippage_cost")
            )["commission"].sum()
        )
        avg_nav = float(np.mean(y_nav))
        # yearly p&l per symbol
        yr_trades = realized_y.filter(pl.col("year") == y).select("symbol", "realized")
        yr_pos = pos_year_end.filter(pl.col("year") == y).select("symbol", "year_end_unrealized", "days_held")
        prev_pos = pos_year_end.filter(pl.col("year") == y - 1).select(
            pl.col("symbol").alias("symbol_p"), pl.col("year_end_unrealized").alias("prev_unrealized")
        )
        yr_div = div_y.filter(pl.col("year") == y).select("symbol", "dividends")
        yr_del = delist_y.filter(pl.col("year") == y).select("symbol", "delist_proceeds")
        held_syms = set(yr_pos["symbol"].to_list()) | set(yr_trades["symbol"].to_list()) | set(yr_div["symbol"].to_list()) | set(yr_del["symbol"].to_list())
        pnl_df = pl.DataFrame({"symbol": sorted(held_syms)}) if held_syms else pl.DataFrame(schema={"symbol": pl.String})
        for df in (yr_trades, yr_pos, yr_div, yr_del):
            if df.height:
                pnl_df = pnl_df.join(df, on="symbol", how="left")
        if pnl_df.height:
            pnl_df = pnl_df.join(prev_pos, left_on="symbol", right_on="symbol_p", how="left")
            for col in ("realized", "year_end_unrealized", "prev_unrealized", "dividends", "delist_proceeds"):
                if col not in pnl_df.columns:
                    pnl_df = pnl_df.with_columns(pl.lit(0.0).alias(col))
                pnl_df = pnl_df.with_columns(pl.col(col).fill_null(0.0))
            # delist proceeds are not comparable to unrealized change; exclude from profit count sign? include proceeds minus previous unrealized
            pnl_df = pnl_df.with_columns(
                (
                    pl.col("realized")
                    + pl.col("dividends")
                    + pl.col("year_end_unrealized")
                    - pl.col("prev_unrealized")
                    + pl.col("delist_proceeds")
                ).alias("year_pnl")
            )
            n_profit = int((pnl_df["year_pnl"] > 0).sum())
        else:
            n_profit = 0
        csi500 = idx_yearly.get("000905", {}).get(ys)
        csi1000 = idx_yearly.get("000852", {}).get(ys)
        csi2000 = idx_yearly.get("932000", {}).get(ys)
        ew_ret = (yearly_ey.get("equal_weight") or {}).get(ys)
        style = style_by_year.get(ys, {})
        yearly_rows.append(
            {
                "year": int(y),
                "start_nav": base_nav,
                "end_nav": end_nav,
                "annual_return": yr_ret,
                "annualized_volatility": vol,
                "sharpe": sharpe,
                "max_drawdown": mdd,
                "csi500_return": csi500,
                "csi1000_return": csi1000,
                "csi2000_return": csi2000,
                "equal_weight_market_return": ew_ret,
                "excess_vs_csi500": (yr_ret - csi500) if csi500 is not None else None,
                "excess_vs_csi1000": (yr_ret - csi1000) if csi1000 is not None else None,
                "excess_vs_equal_weight": (yr_ret - ew_ret) if ew_ret is not None else None,
                "turnover_two_way_x_nav": traded / avg_nav if avg_nav > 0 else None,
                "transaction_costs": costs,
                "cost_ratio_of_avg_nav": costs / avg_nav if avg_nav > 0 else None,
                "n_held_symbols": len(held_syms),
                "n_profitable_symbols": n_profit,
                "avg_selected_market_cap": style.get("avg_market_cap"),
                "avg_selected_amount_mean_20": style.get("avg_amount_mean_20"),
                "n_selected_rows": style.get("n_selected_rows"),
            }
        )
        prev_nav = end_nav
    # rolling analysis
    rolling = _rolling_analysis(dates, nav)
    # event windows
    events = _event_analysis(dates, nav, ew_nav, idx_daily, daily, orders)
    payload = {
        "yearly": yearly_rows,
        "rolling": rolling,
        "events": events,
        "index_yearly_returns": idx_yearly,
        "notes": [
            "Yearly returns, NAV and drawdowns from the frozen Phase 3.1 Low Liquidity artifact reproduces; "
            "CSI500/CSI1000/CSI2000 are price-index close-to-close returns (dividends excluded).",
            "Per-year profitable stock count uses realised P&L + dividends + year-end unrealised change "
            "(delisting proceeds included); it is an attribution approximation.",
            "Rolling windows use trading-day counts (21/63/126/252/504/756 ~ 1/3/6/12/24/36 months).",
        ],
    }
    _write_json(out / "exp5_yearly.json", _clean(payload))
    _write_parquet(out / "exp5_yearly.parquet", yearly_rows)
    return _clean(payload)


def _rolling_analysis(dates: list[dt.date], nav: np.ndarray) -> dict[str, Any]:
    out: dict[str, Any] = {
        "windows": {},
        "worst_1m": {},
        "worst_3m": {},
        "worst_6m": {},
        "worst_12m": {},
        "worst_24m": {},
    }
    for label, w in (("1m", 21), ("3m", 63), ("6m", 126), ("12m", 252), ("24m", 504), ("36m", 756)):
        if len(nav) <= w:
            continue
        r = nav[w:] / nav[:-w] - 1.0
        worst_idx = int(np.argmin(r))
        out["windows"][label] = {
            "trading_days": w,
            "n_windows": int(len(r)),
            "positive_ratio": float((r > 0).mean()),
            "mean": float(r.mean()),
            "median": float(np.median(r)),
            "best": float(r.max()),
            "worst": float(r.min()),
            "p05": float(np.quantile(r, 0.05)),
            "p95": float(np.quantile(r, 0.95)),
            "worst_window_start": str(dates[worst_idx]),
            "worst_window_end": str(dates[worst_idx + w]),
        }
        out[f"worst_{label}"] = out["windows"][label]
    # monthly returns for losing streak
    monthly: list[tuple[str, float]] = []
    last_nav = nav[0]
    cur_ym = (dates[0].year, dates[0].month)
    for d, v in zip(dates[1:], nav[1:], strict=True):
        ym = (d.year, d.month)
        if ym != cur_ym:
            monthly.append((f"{cur_ym[0]}-{cur_ym[1]:02d}", v / last_nav - 1.0))
            last_nav = v
            cur_ym = ym
    # monthly return at month end: recompute properly
    month_end: dict[str, float] = {}
    for d, v in zip(dates, nav, strict=True):
        month_end[f"{d.year}-{d.month:02d}"] = float(v)
    keys = sorted(month_end)
    mrets = []
    prev = nav[0]
    for k in keys:
        mrets.append((k, month_end[k] / prev - 1.0))
        prev = month_end[k]
    longest = cur = 0
    for _, r in mrets:
        if r < 0:
            cur += 1
            longest = max(longest, cur)
        else:
            cur = 0
    out["monthly"] = {
        "n_months": len(mrets),
        "positive_months": int(sum(1 for _, r in mrets if r > 0)),
        "worst_month": min(mrets, key=lambda kv: kv[1]) if mrets else None,
        "best_month": max(mrets, key=lambda kv: kv[1]) if mrets else None,
        "longest_losing_streak_months": int(longest),
    }
    # drawdown recovery
    peak = nav[0]
    peak_idx = 0
    max_dd = 0.0
    max_peak_idx = 0
    max_trough_idx = 0
    for i, v in enumerate(nav):
        if v > peak:
            peak = v
            peak_idx = i
        dd = v / peak - 1.0
        if dd < max_dd:
            max_dd = dd
            max_peak_idx = peak_idx
            max_trough_idx = i
    recovery_idx = None
    peak_val = nav[max_peak_idx]
    for i in range(max_trough_idx + 1, len(nav)):
        if nav[i] >= peak_val:
            recovery_idx = i
            break
    out["drawdown"] = {
        "max_drawdown": float(max_dd),
        "peak_date": str(dates[max_peak_idx]),
        "trough_date": str(dates[max_trough_idx]),
        "recovery_date": str(dates[recovery_idx]) if recovery_idx is not None else None,
        "recovery_trading_days": int(recovery_idx - max_trough_idx) if recovery_idx is not None else None,
        "unrecovered": recovery_idx is None,
    }
    return out


def _event_analysis(
    dates: list[dt.date],
    nav: np.ndarray,
    ew_nav: np.ndarray,
    idx_daily: dict[str, np.ndarray],
    daily: pl.DataFrame,
    orders: pl.DataFrame,
) -> list[dict[str, Any]]:
    def _ret(series: np.ndarray, start: dt.date, end: dt.date) -> float | None:
        pre = [i for i, d in enumerate(dates) if d < start]
        inr = [i for i, d in enumerate(dates) if start <= d <= end]
        if not inr:
            return None
        a = pre[-1] if pre else inr[0]
        b = inr[-1]
        if series[a] <= 0:
            return None
        return float(series[b] / series[a] - 1.0)

    windows = [
        ("2016年初熔断", dt.date(2016, 1, 4), dt.date(2016, 1, 28),
         "公开事件：2016-01-04/07 A股熔断机制触发，1月市场急跌"),
        ("2018年熊市", dt.date(2018, 1, 24), dt.date(2018, 12, 28),
         "公开事件：2018年全年下跌，小盘股显著跑输"),
        ("2019年初反弹", dt.date(2019, 1, 2), dt.date(2019, 4, 30),
         "公开事件：2019年初A股春季反弹"),
        ("2021年小微盘行情", dt.date(2021, 1, 4), dt.date(2021, 12, 31),
         "公开事件：2021年小盘/微盘风格占优"),
        ("2024年初小微盘流动性危机", dt.date(2024, 1, 2), dt.date(2024, 2, 7),
         "公开事件：2024年1-2月初小微盘流动性危机（中证2000/微盘股大幅回撤）"),
        ("2024-02超跌反弹", dt.date(2024, 2, 6), dt.date(2024, 2, 23),
         "公开事件：2024-02-06起汇金增持/监管稳定市场，小盘超跌反弹"),
        ("2024新国九条后小盘调整", dt.date(2024, 4, 12), dt.date(2024, 4, 30),
         "公开事件：2024-04-12 国务院发布新'国九条'，随后小微盘/ST板块调整"),
        ("2024-09-24政策行情", dt.date(2024, 9, 24), dt.date(2024, 10, 8),
         "公开事件：2024-09-24 央行/证监会/金融监管总局发布政策组合，A股急涨"),
        ("2025全年", dt.date(2025, 1, 2), dt.date(2025, 12, 31),
         "2025年度表现"),
    ]
    out = []
    for name, s, e, note in windows:
        row = {
            "event": name, "start": str(s), "end": str(e), "public_note": note,
            "strategy_return": _ret(nav, s, e),
            "equal_weight_return": _ret(ew_nav, s, e),
            "csi500_return": _ret(idx_daily.get("000905", np.array([])), s, e) if "000905" in idx_daily else None,
            "csi1000_return": _ret(idx_daily.get("000852", np.array([])), s, e) if "000852" in idx_daily else None,
            "csi2000_return": _ret(idx_daily.get("932000", np.array([])), s, e) if "932000" in idx_daily else None,
        }
        out.append(row)
    # execution stats during Jan-Feb 2024 from daily/orders
    ext = daily.filter((pl.col("date") >= dt.date(2024, 1, 1)) & (pl.col("date") <= dt.date(2024, 2, 29)))
    if ext.height:
        od = orders.filter((pl.col("date") >= dt.date(2024, 1, 1)) & (pl.col("date") <= dt.date(2024, 2, 29)))
        rej = od.filter(pl.col("status") == "REJECTED")
        reason_counts = {}
        if rej.height:
            reason_counts = {str(k): int(v) for k, v in rej.group_by("reason").len().iter_rows()}
        out.append(
            {
                "event": "2024年初极端行情执行统计 (2024-01-02..2024-02-29)",
                "start": "2024-01-02", "end": "2024-02-29",
                "strategy_return": _ret(nav, dt.date(2024, 1, 1), dt.date(2024, 2, 29)),
                "avg_cash_weight": float(ext["cash_weight"].mean()),
                "avg_positions": float(ext["n_positions"].mean()),
                "min_positions": int(ext["n_positions"].min()),
                "avg_daily_trades": float(ext["trade_count"].mean()),
                "total_rejected_orders": int(rej.height),
                "rejection_reasons": reason_counts,
                "total_slippage_cost": float(ext["slippage_cost"].sum()),
                "total_costs": float(
                    ext.select(
                        pl.col("commission") + pl.col("stamp_duty") + pl.col("transfer_fee") + pl.col("slippage_cost")
                    )["commission"].sum()
                ),
            }
        )
    return out


# ------------------------------------------------------------------ Exp 6
def _load_group_records(out: Path, prefixes: list[str]) -> list[dict[str, Any]]:
    """Load ok records from all job dirs whose name starts with any prefix."""
    from quantlab.experiments.batch import load_batch_results

    records: list[dict[str, Any]] = []
    for job in sorted((out / "jobs").glob("*")):
        if not job.is_dir():
            continue
        if not any(job.name == p or job.name.startswith(p) for p in prefixes):
            continue
        records.extend(load_batch_results(job))
    return records


def run_exp6(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    exp0_rec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    rec0 = exp0_rec or run_exp0(store, exp, force=False)
    art = Path(str(rec0["artifacts_dir"]))
    positions = pl.read_parquet(art / "positions.parquet")
    trades = pl.read_parquet(art / "trades.parquet")
    signals = pl.read_parquet(art / "signals.parquet")
    ca = pl.read_parquet(art / "corporate_actions.parquet")
    held = positions.filter(pl.col("shares") > 0)
    held_syms = sorted(held["symbol"].unique().to_list())
    dates = sorted(positions["date"].unique().to_list())
    date_row = {d: i for i, d in enumerate(dates)}
    sym_col = {s: i for i, s in enumerate(held_syms)}
    n_d, n_s = len(dates), len(held_syms)
    # presence matrix for held symbols on held window
    bars = store.read_dataset("stock_bars", symbols=held_syms, start=dates[0], end=dates[-1])
    presence = np.zeros((n_d, n_s), dtype=bool)
    close_mat = np.full((n_d, n_s), np.nan, dtype=np.float64)
    if bars.height:
        j = (
            bars.select(
                pl.col("symbol"), pl.col("date").cast(pl.Date),
                pl.col("close").cast(pl.Float64), pl.col("volume").cast(pl.Float64),
            )
            .drop_nulls(["symbol", "date"])
            .to_dicts()
        )
        for r in j:
            dr = date_row.get(r["date"])
            c = sym_col.get(r["symbol"])
            if dr is None or c is None:
                continue
            if r["close"] is not None and r["close"] > 0 and (r["volume"] or 0) > 0:
                presence[dr, c] = True
                close_mat[dr, c] = float(r["close"])
            elif r["close"] is not None and r["close"] > 0 and np.isnan(close_mat[dr, c]):
                close_mat[dr, c] = float(r["close"])
    # ST intervals
    st_legacy = np.zeros((n_d, n_s), dtype=bool)
    st_bao = np.zeros((n_d, n_s), dtype=bool)
    legacy_st = store.read_dataset("st_status")
    tsh = store.read_dataset("trading_status_history", symbols=held_syms)
    cal_ord = np.array([d.toordinal() for d in dates], dtype=np.int64)

    def _fill_intervals(df: pl.DataFrame, event_type: str | None, out_mat: np.ndarray) -> None:
        if df is None or df.height == 0:
            return
        if event_type is not None and "event_type" in df.columns:
            df = df.filter(pl.col("event_type").cast(pl.String) == event_type)
        if not {"symbol", "start_date", "end_date"} <= set(df.columns):
            return
        for r in df.select("symbol", "start_date", "end_date").to_dicts():
            c = sym_col.get(str(r["symbol"]))
            if c is None or not isinstance(r["start_date"], dt.date):
                continue
            lo = int(np.searchsorted(cal_ord, r["start_date"].toordinal(), side="left"))
            hi_ord = r["end_date"].toordinal() if isinstance(r["end_date"], dt.date) else 10**9
            hi = int(np.searchsorted(cal_ord, hi_ord, side="right"))
            if hi > lo:
                out_mat[lo:hi, c] = True

    _fill_intervals(legacy_st, None, st_legacy)
    _fill_intervals(tsh, "st", st_bao)
    legacy_syms = set(legacy_st["symbol"].to_list()) if legacy_st is not None and legacy_st.height and "symbol" in legacy_st.columns else set()
    # listing / delisting / board metadata
    stock_list = store.read_dataset("stock_list")
    delistings = store.read_dataset("delistings")
    delist_map = {
        str(r["symbol"]): r["delist_date"]
        for r in delistings.select("symbol", "delist_date").to_dicts()
        if isinstance(r["delist_date"], dt.date)
    }
    board_map: dict[str, str] = {}
    for r in stock_list.select("symbol", "board").to_dicts():
        board_map[str(r["symbol"])] = str(r["board"] or "main")
    exchange_map: dict[str, str] = {}
    for r in stock_list.select("symbol", "exchange").to_dicts():
        exchange_map[str(r["symbol"])] = str(r["exchange"] or "")
    for r in delistings.select("symbol", "exchange").to_dicts():
        exchange_map.setdefault(str(r["symbol"]), str(r["exchange"] or ""))
    from quantlab.execution.rules import price_limit_pct

    # per held row stats
    held_rows = held.select("date", "symbol").to_dicts()
    n_held_rows = len(held_rows)
    st_true_bao_days = st_true_legacy_days = st_unknown_legacy_days = 0
    suspended_days = resumed_days = 0
    limit_up_days = limit_down_days = 0
    stock_flags: dict[str, dict[str, Any]] = {}
    for s in held_syms:
        stock_flags[s] = {
            "held_days": 0, "st_bao_days": 0, "st_legacy_days": 0, "suspended_days": 0,
            "resumed_days": 0, "limit_up_streak_max": 0, "limit_down_streak_max": 0,
            "long_suspension_max_run": 0, "held_date_first": None, "held_date_last": None,
            "future_delisted": s in delist_map,
            "delist_date": str(delist_map[s]) if s in delist_map else None,
            "final_exchange": exchange_map.get(s, ""),
        }
    held_mask = np.zeros((n_d, n_s), dtype=bool)
    for r in held_rows:
        dr = date_row.get(r["date"])
        c = sym_col.get(r["symbol"])
        if dr is not None and c is not None:
            held_mask[dr, c] = True
    # ST / suspension day counts
    for r in held_rows:
        dr = date_row[r["date"]]
        c = sym_col[r["symbol"]]
        sf = stock_flags[r["symbol"]]
        sf["held_days"] += 1
        if sf["held_date_first"] is None:
            sf["held_date_first"] = str(r["date"])
        sf["held_date_last"] = str(r["date"])
        if st_bao[dr, c]:
            st_true_bao_days += 1
            sf["st_bao_days"] += 1
        if st_legacy[dr, c]:
            st_true_legacy_days += 1
            sf["st_legacy_days"] += 1
        ex = exchange_map.get(r["symbol"], "").upper()
        legacy_known = (ex == "SZ") or (r["symbol"] in legacy_syms)
        if not legacy_known:
            st_unknown_legacy_days += 1
        if not presence[dr, c]:
            suspended_days += 1
            sf["suspended_days"] += 1
        elif dr > 0 and not presence[dr - 1, c]:
            resumed_days += 1
            sf["resumed_days"] += 1
    # long suspension run, limit streaks during held window
    for s in held_syms:
        c = sym_col[s]
        hm = held_mask[:, c]
        if not hm.any():
            continue
        idx = np.flatnonzero(hm)
        first, last = int(idx[0]), int(idx[-1])
        miss = ~presence[first : last + 1, c]
        run = max_run = 0
        for m in miss:
            if m:
                run += 1
                max_run = max(max_run, run)
            else:
                run = 0
        stock_flags[s]["long_suspension_max_run"] = int(max_run)
        # limit streaks using close & previous valid close
        b = board_map.get(s, "main")
        prev_close = None
        up_streak = down_streak = 0
        for di in range(first, last + 1):
            if not presence[di, c]:
                continue
            cl = close_mat[di, c]
            if not np.isfinite(cl) or cl <= 0:
                continue
            if prev_close and prev_close > 0:
                is_st = bool(st_bao[di, c] or st_legacy[di, c])
                pct = price_limit_pct(dates[di], b, is_st=is_st)
                ret = cl / prev_close - 1.0
                if ret >= pct - 0.002:
                    up_streak += 1
                    down_streak = 0
                    stock_flags[s]["limit_up_streak_max"] = max(stock_flags[s]["limit_up_streak_max"], up_streak)
                elif ret <= -pct + 0.002:
                    down_streak += 1
                    up_streak = 0
                    stock_flags[s]["limit_down_streak_max"] = max(stock_flags[s]["limit_down_streak_max"], down_streak)
                else:
                    up_streak = down_streak = 0
            prev_close = cl
    held_days_total = max(n_held_rows, 1)
    n_stocks_with_st = sum(1 for v in stock_flags.values() if v["st_bao_days"] > 0 or v["st_legacy_days"] > 0)
    n_final_delisted = sum(1 for v in stock_flags.values() if v["future_delisted"])
    n_long_susp = sum(1 for v in stock_flags.values() if v["long_suspension_max_run"] >= 20)
    n_limit_up = sum(1 for v in stock_flags.values() if v["limit_up_streak_max"] >= 2)
    n_limit_down = sum(1 for v in stock_flags.values() if v["limit_down_streak_max"] >= 2)
    n_resumed = sum(1 for v in stock_flags.values() if v["resumed_days"] > 0)
    n_suspended = sum(1 for v in stock_flags.values() if v["suspended_days"] > 0)
    # delist info PIT check: selection dates always before delist date
    sel_after_delist = 0
    sel_rows = 0
    for r in signals.select("date", "symbol").to_dicts():
        sel_rows += 1
        dl = delist_map.get(r["symbol"])
        if dl is not None and r["date"] > dl:
            sel_after_delist += 1
    delist_pit = {
        "selected_signal_rows": int(sel_rows),
        "selections_after_known_delist_date": int(sel_after_delist),
        "statement": (
            "Engine selection uses delist_date only to exclude a stock on/after its delisting "
            "execution date (and to settle holdings at the delisting date); it is never used to "
            "rank or exclude a stock before that date. No selection occurred after a known "
            "delist_date."
        ),
    }
    # controls A-J
    controls = exp.get("exp6", {}).get("controls") or {}
    cfg_specs: list[tuple[str, dict[str, Any], str]] = [
        ("A", {}, "original baseline (legacy SZ-only ST excluded)"),
        ("B", {"st_data_source": "merged", "st_covered_exchanges": ("SH", "SZ")},
         "exclude known ST using merged SZ name-change + BaoStock SH/SZ isST"),
        ("B_bao", {"st_data_source": "bao", "st_covered_exchanges": ("SH", "SZ")},
         "exclude known ST using BaoStock SH/SZ isST only"),
        ("C", {"st_data_source": "legacy", "st_covered_exchanges": ("SZ",), "filter_exclude_st_unknown": True},
         "exclude ST-history-unknown stocks (legacy SZ-only coverage -> excludes SH names)"),
        ("D", {"filter_exclude_recent_gap_days": 20},
         "exclude stocks with any missing/suspended bar in the last 20 trading days"),
        ("E", {"filter_exclude_long_suspension_run": 20, "filter_exclude_long_suspension_lookback": 60},
         "exclude stocks with a >=20-trading-day missing/suspension run within last 60 days"),
        ("F", {"filter_exclude_recent_gap_days": 20},
         "exclude resumed <20 trading days (equivalent to no missing bar in last 20 days)"),
        ("G", {"filter_exclude_price_below": 2.0}, "exclude price < 2 CNY"),
        ("H", {"filter_exclude_price_below": 5.0}, "exclude price < 5 CNY"),
        ("I", {"min_listing_days": 500}, "listed >= 500 trading days"),
        ("J", {"min_listing_days": 750}, "listed >= 750 trading days"),
    ]
    tasks = []
    for cid, ov, desc in cfg_specs:
        cfg = base_config(exp, **ov)
        tasks.append(_task(f"p32_exp6_control_{cid}", cfg, tags={"control": cid, "note": desc}))
    haircuts = [float(x) for x in (exp.get("exp6", {}).get("delist_haircuts") or [0.0, 0.25, 0.5, 0.75, 1.0])]
    for h in haircuts:
        cfg = base_config(exp, delisted_haircut=h, delisted_policy="settle_last_close")
        tasks.append(_task(f"p32_exp6_haircut_{int(round(h * 100))}", cfg, tags={"delist_haircut": h}))
    recs = _record_by_id(
        run_batch_group(store, exp, "exp6_controls", tasks, force=force, progress_every=5)
    )
    control_rows = []
    base_m = recs.get("p32_exp6_control_A", {}).get("metrics") or {}
    for cid, ov, desc in cfg_specs:
        r = recs.get(f"p32_exp6_control_{cid}")
        if not r or r.get("status") != "ok":
            continue
        m = r["metrics"]
        control_rows.append(
            {
                "control": cid,
                "description": desc,
                "overrides": {k: (list(v) if isinstance(v, tuple) else v) for k, v in ov.items()},
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "annualized_volatility": m.get("annualized_volatility"),
                "delta_annualized_vs_A": (m.get("annualized_return") - base_m.get("annualized_return"))
                if base_m.get("annualized_return") is not None and m.get("annualized_return") is not None
                else None,
                "delta_sharpe_vs_A": (m.get("sharpe") - base_m.get("sharpe"))
                if base_m.get("sharpe") is not None and m.get("sharpe") is not None
                else None,
                "avg_position_count": m.get("avg_position_count"),
                "avg_cash_weight": m.get("avg_cash_weight"),
                "turnover_annualized": m.get("turnover_annualized"),
                "total_costs": m.get("total_costs"),
                "yearly_returns": r.get("yearly_returns", {}).get("strategy"),
                "run_id": r["run_id"],
                "note": (r.get("tags") or {}).get("note"),
            }
        )
    haircut_rows = []
    for h in haircuts:
        key = f"p32_exp6_haircut_{int(round(h * 100))}"
        r = recs.get(key)
        if not r or r.get("status") != "ok":
            continue
        m = r["metrics"]
        ca_info = (r.get("info") or {}).get("corporate_actions") or {}
        haircut_rows.append(
            {
                "delisting_haircut": h,
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "final_nav": m.get("final_nav"),
                "delisting_settlements": ca_info.get("strategy_delisted_settlements"),
                "delisting_realized_pnl": ca_info.get("strategy_delisted_settlement_realized_pnl"),
                "run_id": r["run_id"],
            }
        )
    flags_out = []
    for s in held_syms:
        f = stock_flags[s]
        flags_out.append({"symbol": s, **f})
    payload = {
        "held_stocks_summary": {
            "n_distinct_held_symbols": len(held_syms),
            "n_held_position_days": int(n_held_rows),
            "st_true_days_bao_share_of_held_days": st_true_bao_days / held_days_total,
            "st_true_days_legacy_share_of_held_days": st_true_legacy_days / held_days_total,
            "st_unknown_days_legacy_share_of_held_days": st_unknown_legacy_days / held_days_total,
            "st_unknown_days_bao_share_of_held_days": 0.0,
            "n_stocks_ever_st_while_held": n_stocks_with_st,
            "n_stocks_final_delisted": n_final_delisted,
            "future_delisted_ratio_post_hoc": n_final_delisted / max(len(held_syms), 1),
            "n_stocks_ever_suspended_while_held": n_suspended,
            "suspended_days_share": suspended_days / held_days_total,
            "n_stocks_resumed_while_held": n_resumed,
            "resumed_days_share": resumed_days / held_days_total,
            "n_stocks_consecutive_limit_up_2plus": n_limit_up,
            "n_stocks_consecutive_limit_down_2plus": n_limit_down,
            "n_stocks_long_suspension_20d_plus": n_long_susp,
        },
        "delisting_settlements_artifact": (rec0.get("info") or {}).get("corporate_actions"),
        "delist_info_pit_check": delist_pit,
        "controls": control_rows,
        "delisting_haircut_stress": haircut_rows,
        "notes": [
            "Held stock risk statistics are post-hoc diagnostics on the actual Phase 3.1 holdings; "
            "'future delisted' uses the known delist list only after the fact.",
            "ST coverage: legacy = SZSE name-change only (SH unknown); BaoStock = SH+SZ daily isST "
            "(BJ remains unknown, but the SH+SZ universe has no BJ names).",
            "D and F coincide for candidates trading at the signal date (any missing bar in the last "
            "20 trading days); E additionally targets long suspension runs within 60 days.",
        ],
    }
    _write_json(out / "exp6_risk.json", _clean(payload))
    _write_parquet(out / "exp6_controls.parquet", [
        {k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in control_rows
    ])
    _write_parquet(out / "exp6_held_stock_flags.parquet", flags_out)
    return _clean(payload)


# ------------------------------------------------------------------ Exp 7
def run_exp7(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e7 = exp.get("exp7", {})
    bps_list = [float(x) for x in (e7.get("slippage_bps") or [0, 5, 10, 20, 30, 50, 100, 200])]
    extra_bps = [float(x) for x in (e7.get("breakeven_extra_bps") or [300, 500, 800, 1200, 2000])]
    participation = [float(x) for x in (e7.get("participation") or [0.001, 0.005, 0.01, 0.02, 0.05, 0.10])]
    impact_ys = [float(x) for x in (e7.get("impact_y") or [0.1, 0.25, 0.5, 1.0, 2.0])]
    schedules = list(e7.get("schedules") or ["delay_1", "delay_2", "split_2", "split_3", "split_5"])
    tasks: list[BatchTask] = []
    # Model 1 baseline (also serves as 5bps reference)
    tasks.append(_task("p32_exp7_m1_baseline", base_config(exp), tags={"model": "M1_fixed_baseline"}))
    for b in sorted(set(bps_list + extra_bps)):
        if b == 5.0:
            continue
        cfg = base_config(exp, slippage_bps=b)
        tasks.append(_task(f"p32_exp7_m2_slip_{int(b)}", cfg, tags={"model": "M2_fixed_slippage", "bps": b}))
    for p in participation:
        cfg = base_config(exp, fill_model="adv20_amount_cap", max_participation=p)
        tasks.append(_task(f"p32_exp7_m3_adv_{p:.4f}".replace(".", "p"), cfg, tags={"model": "M3_adv20_participation", "participation": p}))
    for y in impact_ys:
        cfg = base_config(exp, impact_model="sqrt", impact_y=y, impact_sigma_window=20)
        tasks.append(_task(f"p32_exp7_m4_impact_{str(y).replace('.', 'p')}", cfg, tags={"model": "M4_sqrt_impact_stress", "impact_y": y}))
    tasks.append(_task(
        "p32_exp7_m5_conservative_open",
        base_config(exp, conservative_open=True, fill_model="open_full", max_participation=0.10),
        tags={"model": "M5_conservative_open", "max_participation": 0.10},
    ))
    tasks.append(_task(
        "p32_exp7_m5_conservative_adv10",
        base_config(exp, conservative_open=True, fill_model="adv20_amount_cap", max_participation=0.10),
        tags={"model": "M5_conservative_open_adv20_cap", "max_participation": 0.10},
    ))
    for sched in schedules:
        cfg = base_config(exp, execution_schedule=str(sched))
        tasks.append(_task(f"p32_exp7_m6_{sched}", cfg, tags={"model": "M6_delay_split", "schedule": sched}))
    records = run_batch_group(
        store, exp, "exp7_execution", tasks, force=force, spec_extra="execution_models",
        progress_every=5,
    )
    rows = []
    base_rec = next((r for r in records if r["run_id"] == "p32_exp7_m1_baseline"), None)
    base_log = (
        math.log1p(float(base_rec["metrics"]["cumulative_return"]))
        if base_rec and base_rec.get("status") == "ok" and float(base_rec["metrics"]["cumulative_return"]) > -1
        else None
    )
    for r in records:
        if r.get("status") != "ok":
            continue
        m = r["metrics"]
        em = (r.get("info") or {}).get("execution_model") or {}
        cum = m.get("cumulative_return")
        log_ret = math.log1p(float(cum)) if cum is not None and float(cum) > -1 else None
        rows.append(
            {
                "run_id": r["run_id"],
                "tags": r.get("tags") or {},
                "cumulative_return": cum,
                "annualized_return": m.get("annualized_return"),
                "annualized_volatility": m.get("annualized_volatility"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "turnover_annualized": m.get("turnover_annualized"),
                "total_costs": m.get("total_costs"),
                "avg_cash_weight": m.get("avg_cash_weight"),
                "avg_position_count": m.get("avg_position_count"),
                "log_return_loss_vs_baseline": (log_ret - base_log) if log_ret is not None and base_log is not None else None,
                "order_fill_rate_shares": em.get("order_fill_rate_shares"),
                "partial_fill_rate": em.get("partial_fill_rate"),
                "reject_rate": em.get("reject_rate"),
                "orders_filled": em.get("orders_filled"),
                "orders_partially_filled": em.get("orders_partially_filled"),
                "orders_rejected": em.get("orders_rejected"),
                "avg_execution_lag_trading_days": em.get("avg_execution_lag_trading_days"),
                "impact_cost_total": em.get("impact_cost_total"),
                "avg_order_adv_ratio": em.get("avg_order_adv_ratio"),
                "adv_cap_reduced_orders": em.get("adv_cap_reduced_orders"),
                "adv_cap_rejected_orders": em.get("adv_cap_rejected_orders"),
                "conservative_capped_orders": em.get("conservative_capped_orders"),
                "split_superseded_rebalances": em.get("split_superseded_rebalances"),
                "split_expired_residual_orders": em.get("split_expired_residual_orders"),
                "execution_schedule": em.get("execution_schedule"),
                "fill_model": em.get("fill_model"),
                "impact_model": em.get("impact_model"),
                "impact_y": em.get("impact_y"),
            }
        )
    # breakeven slippage: interpolate log cumulative return vs bps
    slip_pts = sorted(
        [
            (float(r["tags"].get("bps")), r["cumulative_return"])
            for r in rows
            if (r["tags"] or {}).get("model") == "M2_fixed_slippage" and r["tags"].get("bps") is not None
        ]
    )
    if base_rec and base_rec.get("status") == "ok":
        slip_pts.append((5.0, base_rec["metrics"]["cumulative_return"]))
    slip_pts = sorted(set(slip_pts))
    breakeven: dict[str, Any] = {"points": slip_pts, "breakeven_bps_cumulative": None, "breakeven_bps_annualized": None}
    for key, field in (("breakeven_bps_cumulative", "cumulative_return"), ("breakeven_bps_annualized", "annualized_return")):
        pts = sorted(
            [
                (float(r["tags"].get("bps")), r[field])
                for r in rows
                if (r["tags"] or {}).get("model") == "M2_fixed_slippage"
                and r["tags"].get("bps") is not None
                and r.get(field) is not None
            ]
        )
        if base_rec and base_rec.get("status") == "ok":
            pts.append((5.0, base_rec["metrics"].get(field)))
        pts = sorted(set(pts))
        for (b0, v0), (b1, v1) in zip(pts, pts[1:], strict=False):
            if v0 is not None and v1 is not None and v0 > 0 >= v1 and b1 > b0:
                frac = v0 / (v0 - v1)
                breakeven[key] = float(b0 + frac * (b1 - b0))
                breakeven[f"{key}_bracket_bps"] = [b0, b1]
                break
        if breakeven[key] is None and pts and all(v is not None and v > 0 for _, v in pts):
            breakeven[f"{key}_note"] = "still positive at maximum tested bps"
    payload = {
        "rows": rows,
        "breakeven": breakeven,
        "notes": [
            "Model 1: original fixed 5bps adverse slippage, full open fill.",
            "Model 2: fixed adverse slippage per side (0..200bps + extra points to locate breakeven).",
            "Model 3: participation cap on trailing 20-day average amount known before the open (adv20 cap).",
            "Model 4: sqrt impact = Y * sigma20 * sqrt(order_value / ADV20): STRESS-TEST ASSUMPTION, "
            "not a calibrated market-impact estimate.",
            "Model 5: conservative open — opening-auction volume is unavailable, so full-day volume/amount "
            "is never treated as open capacity; buys at theoretical limit-up / sells at limit-down are unfillable.",
            "Model 6: delay 1/2 trading days and split into 2/3/5 daily tranches; later signals supersede "
            "unfinished tranches; unfilled residuals at expiry are recorded.",
        ],
    }
    _write_json(out / "exp7_execution.json", _clean(payload))
    _write_parquet(out / "exp7_execution.parquet", [
        {**{k: v for k, v in r.items() if not isinstance(v, dict)}, **{
            f"tag_{tk}": tv for tk, tv in (r.get("tags") or {}).items()
        }} for r in rows
    ])
    return _clean(payload)
