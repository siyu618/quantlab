# factor-research (QuantLab reference skill)

**When to use:** testing whether a factor/expression has cross-sectional predictive power;
IC/RankIC/ICIR/HAC/decay/quantiles/turnover/coverage; neutralization; factor correlation.

**Prerequisites:** `doctor` ok, data version known; hypothesis frozen in a workspace
(`lab workspace init`). No task-specific factor code: use safe expressions
(`docs/FACTOR_EXPRESSION.md`) or registered factor ids (`factor list --json`).

**Discover tools:**
```bash
uv run quantlab factor --help
uv run quantlab factor list --json      # legacy JSON shape (no envelope); prefer capabilities for schemas
uv run quantlab factor describe --factor volatility_20 --json
uv run quantlab capabilities --json     # operator_names, field_names, benchmark_parameters, control aliases
uv run quantlab operator list --category cross_section --json
```

Naming: use `factor evaluate|neutralize|correlate` for arbitrary safe expressions (this
reference); legacy `factor analyze`, `factor correlation`, `factor quantile|decay|extreme`
operate on registered-factor/legacy caches and return legacy JSON shapes. Random-expression
benchmarks are configured via `spec.benchmarks`/`capabilities`, not `operator describe`.

**Executed examples**
```bash
uv run quantlab factor validate --expression "rolling_std(daily_return, 20)" --json
uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --check-lookahead --json
uv run quantlab factor evaluate --factor volatility_20 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor neutralize --expression 'rolling_std(daily_return, 20)' --controls cap,industry,liquidity --output artifacts/research/my_study/metrics/neutralized.json --json
uv run quantlab factor correlate --expressions 'rolling_std(daily_return, 20);rolling_std(daily_return, 60)' --output artifacts/research/my_study/metrics/corr.json --json
```

`--output` writes the full result JSON (separate from stdout envelope). Benchmarks are
configured under `spec.benchmarks`, not expression operators: use
`quantlab capabilities --json` (`benchmark_parameters`) or `research examples --json`;
`operator describe csi500` returns a benchmark descriptor. Controls accept aliases,
fields, registered factor ids, or `existing_factor(factor="...")` for registered factors.

**Steps**
1. Validate expression (`factor validate` or rely on `factor evaluate` error).
2. Evaluate with explicit `--start/--end`; read coverage/missing ratio, primary Rank IC
   and HAC t, ICIR, decay horizons, quantile group returns and monotonicity
   (`quantiles.monotonicity_spearman_mean` / `monotonicity_positive_rate`), turnover.
   HAC lags are overlap-aware: `hac_lag = max(4, ceil(horizon_days / signal_spacing_days))`
   (see `hac_lag_policy`; weekly 5d primary remains lag 4). Long-horizon/daily t-values
   require this caveat.
3. Run `--check-lookahead` on the primary expression (truncation invariance).
4. Neutralize with PIT controls (`cap`, `float_cap`, `industry`, `liquidity` or fields/
   registered factors); neutralization runs on the PIT-universe eligible cross-section
   only; missing controls drop that stock-date (never backfilled). Record the residual
   expression/hash and metrics.
5. Correlate candidate factors before claiming incremental value.
6. Save evidence: use `--output <path>` or note artifact paths; record all variants tried.

**Input/output:** expression/factor + dates/universe options → JSON envelope with
`factor` (expression, hash, dependencies, coverage, factor_stats, ic, primary_ic,
quantiles, turnover, lookahead) and `metrics`.

**Common errors / recovery**
- `E_INVALID_INPUT` unknown function/field/control → use `capabilities --json` / docs;
  registered factors via `existing_factor(factor="...")` (or plain id in Spec V2
  transformations/attribution). Error envelopes include actionable `next_actions`.
- `E_LOOKAHEAD_FAILED` → expression uses future data; reject/rewrite.
- Coverage too low → check `data describe` gaps, extend warmup (`--warmup-days`), relax
  `--min-names`, report limitation.
- Empty quantiles/IC → too few dates or names; widen window or lower `--min-names`.

**Constraints:** trailing-only expressions; labels use execution-aware next-open entry;
2016-2025 results are EXPLORATORY; multiple testing across many variants must be disclosed.

**Prohibitions:** no full-sample normalization inside signal; no post-hoc horizon cherry-pick
without disclosure; do not tune parameters on 2026 live data or claim OOS.

**Completion:** expression hash/data_version/metrics/lookahead recorded; limitations stated.
