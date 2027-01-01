---
name: quant-factor
description: Use when listing, computing, exporting, analysing or creating quantlab cross-sectional factors (reversal/momentum/volatility/amount/volume factors), checking for factor look-ahead, or interpreting factor diagnostics (IC, RankIC, quantile spreads).
---
> **Phase 3.5:** for the unified bias audit (`quantlab audit ...`), multi-factor alpha/ML models, lightweight risk model, portfolio optimization, walk-forward, local model registry and shadow forward validation, use the new skills `quant-bias-audit`, `quant-alpha`, `quant-risk`, `quant-portfolio`, `quant-model`, `quant-walkforward`, `quant-shadow` and see `docs/PHASE3_5_*.md`.


# quant-factor — build, export and diagnose factors

Source: `src/quantlab/factors/registry.py`, `src/quantlab/factors/compute.py`;
docs: `docs/FACTOR_DEVELOPMENT.md`; CLI: `quantlab factor ...`.

## When to use this skill

- Inspecting registered factors (`quantlab factor list`), computing/exporting a
  factor panel, or checking the cache/version identity.
- Creating or modifying a factor (formula, window, min observations) and
  verifying no look-ahead.
- Running or interpreting the minimal diagnostics (IC, RankIC, quantile
  forward returns) for research — remember they are evaluation only.
- Answering questions about a factor's definition, units or observation window.

## Commands and I/O

```bash
# list registered factors (name, kind, window, formula, higher_is_better, version)
uv run quantlab factor list [--json]

# compute + export a factor panel (Parquet/CSV) with version + cache
uv run quantlab factor compute --factor reversal_20 \
  --start 2024-01-01 --end 2024-12-31 \
  [--min-observations N] [--warmup-days D] [--no-cache] [--json]
# JSON: run_id, artifacts_dir, factor_version (fv_...), config_hash, input_hash,
#       data_version, summary, info (cache_path, cache_hit, export_summary)

# diagnostics: forward-return IC / RankIC / quantile bucket means
uv run quantlab factor analyze --factor reversal_20 \
  --start 2016-01-01 --end 2025-12-31 --horizon 5 --sample weekly --quantiles 5 [--json]
# JSON: metrics.ic{mean,std,ir,t_stat,positive_pct,n_dates}, metrics.rank_ic{...},
#       metrics.quantile_returns[], spread_top_minus_bottom_*, info, notes
```

Artifacts: `artifacts/factors/<run_id>/factor.parquet|csv` (compute),
`ic_series.parquet|csv` and `quantile_returns.parquet|csv` (analyze),
`artifacts/factors/cache/<factor>_w<window>_<fv>.parquet` (cache).

Registered Phase 2 factors: `reversal_5/10/20`, `momentum_20/60`,
`volatility_20`, `amount_mean_20`, `volume_ratio_20`; aliases `reversal`,
`momentum`, `mom`, `low_vol`, `volatility`, `vol`, `amount_mean`,
`volume_ratio`. All use total-return `adj_close` (raw close × hfq factor as-of
date) except amount/volume factors which use raw CNY amount / share volume.

## Key conventions / invariants

- **Observation window**: trailing valid-bar observations per symbol
  (`shift(w)` / `rolling_*`), not calendar trading days. Missing bars do not
  consume observations. Momentum/reversal need `w` lag observations (w+1 rows);
  rolling-stat factors respect `min_observations`.
- **No look-ahead**: no future data, no centred window, no back-fill, no
  negative shifts. Truncating bars after cutoff leaves earlier factor values
  unchanged (prefix-invariance test covers all registered factors).
- **Missing values / min observations**: non-finite values removed; symbols
  with insufficient observations have no factor row and cannot be selected.
- **Versioning/cache**: `factor_version_id(factor, window, data_version,
  input_hash, min_observations=None)` → `fv_<12 hex>`; cache path includes the
  version; changing window/data/input hash/min_observations changes the version.
- **Cross-sectional ranking** is done by the portfolio engine with
  deterministic tie-break by symbol; diagnostics rank per sample date.
- Diagnostics forward return = `adj_close(t+H trading days) / adj_close(t) − 1`
  on exact calendar dates; observations missing at either date are dropped
  (note: this drops delisting collapses — the diagnostic is optimistic for
  survivorship; do not treat it as a tradable return). Q1 = lowest factor
  value, Q_top = highest.

## Workflow to create a new factor

1. Add a `FactorSpec` to `FACTOR_SPECS` in `src/quantlab/factors/registry.py`
   (`name, kind, window, description, higher_is_better, formula, version`).
2. If a new computation kind is needed, add a trailing-expression branch in
   `compute_factor_panel` (`over("symbol")`, no negative shifts) and required
   input columns.
3. Add a hand-computed formula test and ensure the factor is included in the
   prefix-invariance (no look-ahead) test in `tests/unit/test_factors.py`.
4. Optionally add a convenience strategy in `strategies/registry.py` and a
   config in `configs/strategies/` (see skill `quant-backtest` /
   `docs/STRATEGY_DEVELOPMENT.md`).
5. Run: `uv run pytest -q`, `uv run ruff check .`,
   `uv run quantlab factor list`, `factor compute --factor <name>`,
   `factor analyze --factor <name>`; inspect metrics and `info`; report the
   factor version, data version and observed numbers only.

## Error handling

- `unsupported factor ...; available: ...` → use a registered name/alias or
  add the spec.
- `lookback_days ... conflicts with factor ... default window` → omit
  `--lookback-days` or use the matching factor name / generic strategy.
- `min_observations must be in [1, lookback_days]` → fix the flag.
- Missing input columns / no usable bars → check the warehouse (`data status`,
  `data validate`); never fabricate values.
- Empty/NaN-heavy diagnostics → check lookback vs start date and warm-up days;
  increase warm-up or shorten the window.

## Acceptance checklist

- [ ] Formula matches hand calculation on a small synthetic series.
- [ ] Truncation/no-look-ahead test passes for the new factor.
- [ ] Missing values and `min_observations` handled; no back-fill.
- [ ] `factor_version` changes with window/data/input/min-observations; cache
      reuse is correct.
- [ ] Export has `factor_version`, config/input hashes and data version.
- [ ] Diagnostics interpreted with survivorship/horizon caveats; never used to
      tune out-of-sample strategy parameters.
- [ ] `ruff check .` and all tests pass; docs updated.

---

# Phase 3 factor platform additions

The Phase 2 registry/API above is preserved unchanged. Phase 3 adds:

- **39-factor library** (`quantlab.factors.library`, 6 categories) with full
  metadata (`factor_id, name, display_name, description, category, formula,
  required_fields, parameters, lookback, min_observations, direction,
  frequency, version, author, created_at, source, hypothesis, dependency,
  implementation_hash`). `list_factors()` still returns the 8 legacy factors;
  `list_all_factors()` / `quantlab factor list` return all 39+custom.
- **FactorRegistry**: register / YAML load / export / list / show / aliases /
  disable / enable / parameter overrides / implementation hash
  (`src/quantlab/factors/base.py`; sample YAML `configs/factors/reversal_20.yaml`).
- **Two window modes** (`FactorWindowConfig`): `valid_observations` (Phase 2
  semantics) and `trading_days` (exact exchange calendar lag, `missing_policy
  drop|carry`, `max_staleness`, `max_calendar_span`, `min_observations`);
  output diagnostics columns `window_mode, window_start_date,
  window_span_days, stale_flag`. Research default `max_calendar_span =
  ceil(1.6*w)+20` days; `-1` disables.
- **FactorPreprocessor** (`PreprocessConfig` / `preprocess_panel`):
  winsorize MAD/std/quantile, standardize zscore/robust_zscore/rank/
  percentile_rank, missing drop/keep/median/industry_median, neutralisation
  market_cap/industry/industry_market_cap (requires historical aux; advertised
  unavailable in the current warehouse — never backfill current snapshots),
  validity stats. Per-date only (no full-sample statistics).
- **FactorStore** (`artifacts/factors/store/`): raw & preprocessed layers,
  SQLite index, cache key = factor_id + implementation_hash + parameters +
  window_config + data_version + preprocessing_hash + universe_hash +
  dependency fields + date range; `factor cache status|clear`.
- **CLI**: `factor list/show/compute [--window-mode ...]/compute-all/analyze
  [full positional]/analyze-all/compare/correlation/decay/quantile/extreme/cache`.
- **ForwardReturnCalculator** and research analytics live under
  `src/quantlab/research/` (see `quant-research` and `quant-diagnostics` skills).
- Tests: `tests/unit/test_factors_v3.py`,
  `tests/unit/test_windows_preprocessing_v3.py`,
  `tests/unit/test_research_stats_v3.py`,
  `tests/integration/test_research_pipeline.py`.

When adding a Phase 3 factor: define in `factors/library/<module>.py` (or YAML),
add a handler branch in `compute_engine.py`, add a formula reference test and
include it in the all-factor prefix-invariance test; bump `version` on formula
changes (implementation_hash changes automatically).

## Phase 8.4.1 agent-native quick path (also available)

For a fresh agent or a new factor/strategy question, start at `skills/quantlab/SKILL.md`
(router) and its `references/`. Reuse these generic commands before writing specs/scripts:
`quantlab doctor --json`; `quantlab data catalog|describe|quality --json`;
`quantlab factor evaluate|neutralize|correlate --json` (arbitrary safe expressions);
`quantlab lab backtest run|status|results|compare --json`;
`quantlab lab experiment create|fail|list|show|compare|reproduce|import-study --json`;
`quantlab lab report generate|inspect|export --json`;
`quantlab lab quality validate|audit|bias-check --json`;
`quantlab lab workspace init|show --json`. See `docs/AGENT_RESEARCH_GUIDE.md` and
`docs/AGENT_TOOL_CATALOG.md`. Existing Phase 3–8 commands/artifacts remain unchanged.
