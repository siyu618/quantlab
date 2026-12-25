# Factor Research Guide — CLI & Python API

Phase 3 entry points: `quantlab factor ...` (compute/analyze library) and
`quantlab research ...` (reproducible research experiments). All commands
support `--json`; use `--data-dir` / `--artifacts-dir` or env vars
`QUANTLAB_DATA_DIR` / `QUANTLAB_ARTIFACTS_DIR`.

## 1. Quick start (CLI)

```bash
# registry
uv run quantlab factor list [--json]
uv run quantlab factor show reversal_20 [--json]

# compute (Phase 2 legacy export still supported; positional form & new window options)
uv run quantlab factor compute reversal_20 --start 2024-01-01 --end 2024-12-31 --json
uv run quantlab factor compute reversal_20 --window-mode trading_days --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor compute-all --start 2016-01-01 --end 2025-12-31 --json

# single-factor full analysis (positional => Phase 3 pipeline)
uv run quantlab factor analyze reversal_20 --start 2016-01-01 --end 2025-12-31 \
  --horizon 5 --groups 10 --sample-mode complete_case --return-mode close_to_close \
  --output artifacts/research/reversal_20_analysis.json --json
# focused analyses
uv run quantlab factor decay reversal_20 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor quantile reversal_20 --groups 10 --horizon 5 --start ... --end ... --json
uv run quantlab factor extreme reversal_20 --horizon 5 --start ... --end ... --json
uv run quantlab factor compare reversal_20 momentum_20 --start ... --end ... --json
uv run quantlab factor correlation --factors reversal_20,momentum_20,volatility_20 --json
uv run quantlab factor analyze-all --start 2016-01-01 --end 2025-12-31 --horizon 5 --json

# cache
uv run quantlab factor cache status [--json]
uv run quantlab factor cache clear --factor reversal_20 --layer raw --json

# research experiments (YAML config; resumable; background)
uv run quantlab research run --config configs/research/reversal_20_baseline.yaml [--json]
uv run quantlab research run --config configs/research/factor_library.yaml --background --json
uv run quantlab research list [--status succeeded|failed] [--factor reversal_20] [--search TEXT] --json
uv run quantlab research show --id res_reversal_20_baseline --json
uv run quantlab research compare res_reversal_20_baseline res_reversal_20_trading_days --json
uv run quantlab research replay --id res_reversal_20_baseline --json
uv run quantlab research report --id res_reversal_20_baseline [--overview] [--output PATH] --json
uv run quantlab research overview --id res_factor_library_2016_2025 --json
uv run quantlab research export --id res_reversal_20_baseline --output /tmp/reversal_export --json
uv run quantlab research search --query "反转 尾部 流动性" --json
```

Legacy `quantlab factor analyze --factor reversal_20 --sample weekly ...`
(no positional argument / no `--full`) is unchanged and still reproduces Phase 2
weekly diagnostics exactly.

## 2. Research config YAML

Examples: `configs/research/reversal_20_baseline.yaml`,
`configs/research/reversal_20_trading_days.yaml`,
`configs/research/factor_library.yaml`.

```yaml
research_id: res_my_study          # optional; default = res_<first_factor>_<config_hash8>
title: ...
hypothesis: |                      # saved to hypothesis.md & summary
  ...
research_type: factor_research     # factor_research | batch_evaluation | factor_comparison | correlation_analysis
research_stage: exploratory        # exploratory | confirmatory (confirmatory requires `holdout`)
holdout: {start: "2026-01-01", end: "2026-12-31"}   # optional reserved holdout; analysis must end before it
factors:
  - reversal_20
  - factor_id: volatility_20       # optional parameters per factor
    parameters: {window: 20}
start: "2016-01-01"
end: "2025-12-31"
universe:
  markets: [SH, SZ]                # default [SH, SZ]
  boards: []                       # optional main|chinext|star|bse
  symbols: []                      # optional custom subset
  benchmark: "000905"
window:
  window_mode: valid_observations  # or trading_days
  max_calendar_span: -1            # omit => auto ceil(1.6*w)+20; -1 => no cap
  max_staleness: 0                 # trading_days carry max staleness
  missing_policy: drop             # drop | carry
preprocess: {}                     # winsorize / standardize / missing_policy / neutralize
analysis:
  primary_horizon: 5
  decay_horizons: [1,2,3,5,10,20,40,60]
  quantile_horizons: [1,5,20]
  extreme_horizons: [1,5,10,20]
  quantiles: 10
  quantile_group_sets: [5,10]
  sample: complete_case            # complete_case | delisting_adjusted | execution_aware
  return_mode: close_to_close      # next_open_to_open | next_open_to_close | excess_return | market_adjusted_return
  min_obs: 20
  top_n: 30
  turnover_frequency: weekly
  include_extreme: true
  include_stability: true
  include_turnover: true
  include_correlation: true
  include_quantile_median: true
  include_characteristics: true
  include_forward_sample_comparison: true
  include_turnover_compare: true
  bootstrap: 500
use_cache: true
```

Batch/quick mode: `include_extreme: false`, `include_stability: false`,
`quantile_horizons: [5]`, `quantile_group_sets: [5,10]`,
`include_quantile_median: false`, `include_characteristics: false`,
`include_forward_sample_comparison: false`, `include_turnover_compare: false`
(used by `factor_library.yaml`; ~25 s per factor for 10 years).

## 3. Python API example

A runnable example is in `scripts/example_factor_api.py` (real warehouse,
small window):

```python
from quantlab.config import Settings
from quantlab.storage.store import DataStore
from quantlab.factors import get_default_registry, compute_factor_panel, PreprocessConfig, preprocess_panel
from quantlab.research import (
    load_research_panel, ForwardReturnCalculator, ForwardReturnConfig,
    IcConfig, analyze_ic, quantile_analysis, extreme_analysis, decay_analysis,
    turnover_analysis, correlation_analysis, ResearchConfig,
    FactorSpecConfig, run_research,
)

store = DataStore(Settings()); store.init()

# 1) registry & metadata
reg = get_default_registry()
defn = reg.get("reversal_20")
print(defn.to_dict())

# 2) factor panel (two window conventions)
import polars as pl
panel = load_research_panel(
    store, start_date=__import__("datetime").date(2024, 1, 1),
    end_date=__import__("datetime").date(2024, 6, 30), markets=("SH", "SZ"),
)
raw = compute_factor_panel(
    panel.bars, "reversal_20", window_mode="trading_days",
    calendar=panel.calendar, return_diagnostics=True,
)
print(raw.head())

# 3) forward returns & IC
calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(1, 5, 20)))
wr = panel.window_rows
F = panel.matrix_from_long(raw, "factor_value")[wr]
R = calc.forward_returns(5, "close_to_close", "complete_case")[wr]
ic = analyze_ic(F, R, panel.window_dates, horizon=5, config=IcConfig(min_obs=20))
print(ic["ic"]["mean"], ic["rank_ic"]["mean"], ic["ic"]["newey_west"])

# 4) preprocessing (raw vs processed)
pp = preprocess_panel(raw, PreprocessConfig(winsorize="mad", standardize="zscore"))
F_pp = panel.matrix_from_long(pp.frame, "factor_value")[wr]

# 5) full research experiment from Python
cfg = ResearchConfig(
    research_id="res_api_example",
    title="API example",
    hypothesis="reversal_20 API example",
    factors=[FactorSpecConfig("reversal_20")],
    start_date=__import__("datetime").date(2024, 1, 1),
    end_date=__import__("datetime").date(2024, 6, 30),
    include_extreme=False, include_stability=False, include_correlation=False,
    quantile_horizons=(5,), quantile_group_sets=(5, 10),
)
meta = run_research(store, cfg, force=True)
print(meta["artifacts_dir"])
```

## 4. Experiment artifacts & replay

`artifacts/research/<research_id>/` contains `hypothesis.md`, `config.yaml`,
`metadata.json` (git, packages, timings, peak RSS, status, hashes),
`factor_summary.json` (all per-factor summaries + library rows + correlation),
top-level Parquet frames (`ic`, `rank_ic`, `quantile_returns`, `quantile_nav`,
`quantile_per_date`, `factor_decay`, `extreme_groups`, `extreme_value_bins`,
`extreme_heatmap`, `extreme_rank_curve`, `extreme_scatter`, `turnover`,
`stability`, `forward_return_samples`, `monthly_ic`, `yearly_ic`,
`monthly_rank_ic`, `yearly_rank_ic`, `correlation*`,
`library_summary`), `data_quality.json`, `summary.md`, `report.html`,
`factor_library_overview.html`, and per-factor
`factors/<id>/frames/*`, `summary.json`, `data_quality.json`, plus
`checkpoints/<id>.json`.

- **Resume**: rerunning the same config without `--force` returns immediately
  (`resumed: true`); after a failure, per-factor checkpoints let a rerun skip
  completed factors. Failed runs are retained with `status: "failed"`, error and
  traceback.
- **Replay**: `research replay --id X` re-runs the saved config into a separate
  artifacts root and compares core artifacts by SHA-256; test runs verify
  byte-identical reproducibility.
- **Reports**: `research report --id X` regenerates `report.html` from saved
  artifacts (byte-identical); `--overview` / `research overview` generates
  `factor_library_overview.html`.
- **Search**: `research search --query ...` searches hypotheses/titles/factors
  of prior runs (use before starting a "new" idea).

## 5. How to add a custom factor

1. Add a `FactorDefinition` in `src/quantlab/factors/library/<module>.py` (or
   load YAML via `FactorRegistry.load_yaml`; see `configs/factors/reversal_20.yaml`).
   Required metadata: factor_id, display_name, description, category, formula,
   required_fields, parameters, lookback, min_observations, direction,
   frequency, version, hypothesis, implementation_kind.
2. Implement its handler branch in `compute_engine.py` using only trailing
   `shift` / `rolling_*` over symbol (no negative shifts / centred windows).
3. Add a hand-computed formula test + it is automatically included in the
   prefix-invariance tests for all registered factors.
4. Bump `version` when changing a formula; `implementation_hash` changes
   automatically and invalidates caches.

## 6. Performance notes

- Panel load is a one-shot read (~5 s for the 12M-row warehouse, ~6 GB peak
  during full single-factor research).
- Raw factor panels are cached in FactorStore (`artifacts/factors/store/`); a
  cache hit skips factor computation. Cached panels are keyed by data version,
  implementation hash, parameters, window config, preprocessing and universe.
- Batch evaluation is sequential (no unbounded concurrency); avoid running
  multiple full-market Python processes at once on a 16 GB budget.
- See `docs/PERFORMANCE.md` for measured cold/hit timings.
- `scripts/phase3_library_summary.py --id <research_id>` renders the Markdown
  table + correlation summary used in `docs/PHASE3_RESULTS.md`.
- `scripts/verify_phase2_reference.py` performs the independent Phase 2
  correctness check on a completed backtest run.
