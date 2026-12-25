"""Runnable Python API example for the Phase 3 factor research platform.

Run against the real local warehouse (read-only):
  QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data \
  QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts \
  uv run python scripts/example_factor_api.py
"""

from __future__ import annotations

import datetime as dt

from quantlab.config import Settings
from quantlab.factors import (
    PreprocessConfig,
    compute_factor_panel,
    get_default_registry,
    preprocess_panel,
)
from quantlab.research import (
    FactorSpecConfig,
    ForwardReturnCalculator,
    ForwardReturnConfig,
    IcConfig,
    ResearchConfig,
    analyze_ic,
    load_research_panel,
    run_research,
)
from quantlab.storage.store import DataStore


def main() -> None:
    store = DataStore(Settings())
    store.init()

    # 1) factor registry metadata
    registry = get_default_registry()
    defn = registry.get("reversal_20")
    print(f"factor={defn.factor_id} formula={defn.formula}")
    print(f"  hypothesis={defn.hypothesis[:60]}... hash={defn.implementation_hash}")

    # 2) load a research panel once (read-only warehouse access)
    start, end = dt.date(2024, 1, 1), dt.date(2024, 6, 30)
    panel = load_research_panel(
        store, start_date=start, end_date=end, markets=("SH", "SZ"), benchmark_symbol="000905"
    )
    print(f"panel: {panel.n_symbols} symbols, {len(panel.window_dates)} window dates, data_version={panel.data_version}")

    # 3) compute a factor under the strict trading-day window convention
    raw = compute_factor_panel(
        panel.bars,
        "reversal_20",
        window_mode="trading_days",
        calendar=panel.calendar,
        return_diagnostics=True,
    )
    print(f"trading_days factor rows={raw.height}, stale_rows={int(raw['stale_flag'].sum())}")

    # 4) preprocessing (raw vs processed)
    pp = preprocess_panel(raw, PreprocessConfig(winsorize="mad", standardize="zscore"))
    print(f"preprocessed rows={pp.frame.height} summary={pp.summary['config_hash']}")

    # 5) forward returns and IC / Rank IC with overlap-aware inference
    wr = panel.window_rows
    factor_mat = panel.matrix_from_long(raw, "factor_value")[wr]
    calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(1, 5, 20)))
    fwd = calc.forward_returns(5, "close_to_close", "complete_case")[wr]
    ic = analyze_ic(factor_mat, fwd, panel.window_dates, horizon=5, config=IcConfig(min_obs=20))
    print(
        f"IC mean={ic['ic']['mean']:.4f} RankIC mean={ic['rank_ic']['mean']:.4f} "
        f"NW t={ic['rank_ic']['newey_west']['t_stat']:.2f}"
    )
    for sample in ("complete_case", "delisting_adjusted", "execution_aware"):
        r = calc.forward_returns(5, "close_to_close", sample)[wr]
        res = analyze_ic(factor_mat, r, panel.window_dates, horizon=5, config=IcConfig(min_obs=20, compute_rank_ic=False))
        print(f"  {sample:<18} IC mean={res['ic']['mean']:.4f}")

    # 6) run a complete resumable research experiment and print artifact paths
    cfg = ResearchConfig(
        research_id="res_api_example",
        title="API example (2024 H1)",
        hypothesis="reversal_20 API example on 2024 H1 data (research only).",
        research_stage="exploratory",
        factors=[FactorSpecConfig("reversal_20")],
        start_date=start,
        end_date=end,
        include_extreme=True,
        include_stability=False,
        include_turnover=True,
        include_correlation=False,
        quantile_horizons=(5,),
        quantile_group_sets=(5, 10),
        bootstrap=0,
    )
    meta = run_research(store, cfg, force=True)
    print(f"research status={meta['status']} artifacts={meta['artifacts_dir']}")
    print(f"  report: {meta['artifacts_dir']}/report.html")


if __name__ == "__main__":
    main()
