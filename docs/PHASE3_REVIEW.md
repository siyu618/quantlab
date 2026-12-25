# Phase 3 Review — Independent Correctness Review, Findings & Fixes

This document records (1) the independent correctness review of the Phase 2
portfolio engine performed before factor research, (2) findings from the Phase 3
implementation/tests/real-data experiments, and (3) the independent adversarial
review of the Phase 3 core implementation. P0/P1 issues were fixed and affected
experiments were rerun; before/after differences are recorded.

## 1. Phase 2 independent correctness review

**Method.** `scripts/verify_phase2_reference.py` re-implements the documented
core rules independently of the engine/accounting/execution/cost modules (it
imports none of them; fee schedules, adj-factor as-of lookup, execution prices,
ledgers, settlement and benchmark formulas are recoded from the rules). It
cross-checks randomly sampled real records from the baseline run
`p3_rev20_baseline` (`dv_aa0f5ec7e4e8`, 2016–2025, free market SH/SZ, weekly
top30 reversal_20; 14,856 trades) against the real warehouse and saved
artifacts, plus the existing hand-computed 3-stock/30-day reference scenario and
synthetic dividend/suspension/delisting fixtures in the unit tests.

**Result (seed 20261225, 150 samples; script wall ~20 s):**

| Check | Checked | Failed | What it verifies |
|---|---:|---:|---|
| `independent_factor_value_reversal_20` | 150 signal rows | 0 | raw bars × adj factor as-of date, last 21 valid bars → exact factor value |
| `no_lookahead_future_perturbation` | 25 | 0 | multiplying all future closes by 10 leaves the past 21-bar window unchanged |
| `next_open_execution_timing` | 300 orders | 0 | signal_date is the previous exchange trading day; no last-day signal filled |
| `trade_price_fee_reference` | 300 trades | 0 | open price, adverse slippage, notional, commission (min), historical stamp duty, transfer fee |
| `independent_cash_ledger` | 14,856 | 0 | cash rebuilt from trades + corporate actions matches every `cash_after` and daily `cash` |
| `independent_share_ledger` | 14,856 | 0 | shares rebuilt from trades + corporate actions match `shares_after` and daily positions |
| `dividend_bonus_reference` | 97 events | 0 | gross = shares × cash/share; bonus = floor(shares×(1+b+t))−shares; cash credited = net |
| `delisting_settlement_reference` | 145 events | 0 | settlement = shares × last valid close × (1−haircut); shares zeroed |
| `nav_identity_and_mark_to_market` | 230 | 0 | NAV = cash + receivable + position value; market value = shares × mark; mark = last valid raw close; cost-basis/unrealized identities |
| `benchmark_identities` | 80 | 0 | EW NAV identity; index buy-and-hold = initial × close_t / open_entry (entry first window open) |
| `suspension_and_missing_bar_rules` | 450 | 0 | rejection reasons consistent with raw bars/volume; no fill on missing/zero-volume bar |

Report: `artifacts/research/review/phase2_reference_check.json`
(`all_passed: true`). No P0/P1 engine defects were found; the frozen Phase 2
results were reproduced exactly with the current tree:
- Legacy weekly factor diagnostic `fa_reversal20_weekly` vs `p3_replicate_phase2`:
  exact equality (IC +0.0301463585, RankIC +0.0534283739, 509 dates, 2,106,852
  obs, 5 quantile means identical to 10 dp).
- Portfolio `pf_rev20_10y` vs `p3_rev20_baseline`: cumulative −97.8935%,
  annualised −32.9889%, Sharpe −1.5116, maxDD −97.9963%, final NAV 21,064.82,
  total costs 241,616.80 — identical.

**Verified timing nuances (documented, not bugs):**
- Dividends/bonus shares apply before the open on the ex-date (record-date
  holdings); **delisting settlement proceeds are credited at end-of-day
  valuation** and are not spendable at the same day's open. The initial
  verification mismatch (CNY 27,528 on 2017-08-28, symbol 300372) was due to
  the reference script assuming all corporate actions occur before open; after
  modelling end-of-day settlement the full 14,856-event cash ledger matches.
- The broad index benchmark enters at the first window day's **open**
  (`nav_t = initial × index_close_t / index_open_entry`), not at the first
  close. The reference script initially compared close/close and failed 40/80
  checks; corrected formula passes all. The engine note already stated
  "entry at the first window open".

**Phase 2 result preservation:** because no engine bug was found, no Phase 2
result needed to be overturned. New run ids were still created
(`p3_rev20_baseline`, `p3_replicate_phase2`) for traceability; original
`pf_rev20_10y` / `fa_reversal20_weekly` artifacts remain untouched.

## 2. Phase 3 findings & fixes during development/testing

Issues found by tests, own review and real-data checks; all fixed with
regression tests, and affected experiments were rerun.

### P1-1. Execution-aware forward-return exit used look-ahead (fixed)
**Where:** `research/forward_returns.py::_execution_aware` (original version).
**Problem:** when the target exit day was limit-down or suspended, the original
implementation searched *backward* for the last tradable close within the
horizon and sold there. That uses future information (knowing at an earlier
date that the target day would be blocked) and unrealistically escapes losses.
**Evidence before fix** (2016–2025 SH/SZ, `reversal_20`): Top30 5-day
execution-aware mean was −0.555% after fix but **+0.094%** before fix; the
stepwise attribution step 5 (execution constraints zero cost) had cumulative
**+153.0%** before fix vs **−51.6%** after fix; baseline `execution_aware`
Rank IC was 0.0442 (old) vs 0.0462 (fixed) at the portfolio level and sample
comparison changed materially.
**Fix:** exit is a mark-to-market at the target row (close/open) even if
limit-down; if the target bar is missing, use last known adjusted close (flagged
`exit_bar_missing_marked_last_close`); if terminal/delisted, settle at last
close × (1−haircut) (`delisted_settled_at_last_close`). No backward search.
**Regression test:** `test_execution_aware_exit_does_not_look_ahead_past_limit_down_or_suspension`
(limit-down close marked at 9.00 not earlier 10.00; missing target bar marked at
last close with reason flag).
**Reruns:** `res_reversal_20_baseline`, `res_reversal_20_trading_days`,
`run_phase3_research_experiments.py` outputs (exp2/4/5/7), `run_phase3_portfolio_variants.py`
(engine unaffected), reports regenerated.

### P1-2. Cumulative extreme bands collapsed to 2 bands (fixed)
**Where:** `research/extreme.py::_band_family_assignments` (original).
**Problem:** an overlapping cumulative family was assigned via a single group
id, so later Top bands overwrote earlier ones (only `Rest >1000` and the widest
band survived); cumulative percentile similarly returned 1 band. Tests did not
exist yet at that moment; real-data smoke test caught 2 rows instead of 9.
**Fix:** each band has its own positions array (`_band_family_positions`),
cumulative bands overlap correctly and exclusive bands partition all
observations. **Tests:** `test_extreme_bands_cumulative_vs_exclusive_and_nonlinearity`
(n_obs sums, Top 1-30 includes Top 1-10, percentile Top 10% counts).

### P1-3. Factor research statistical p-value / FDR edge cases (fixed)
- `betainc` prefactor used `lgamma(a)+lgamma(b)−lgamma(a+b)` instead of its
  negation, producing wrong two-sided t p-values (t=2, df=10 gave 0.0485
  instead of 0.0734). Fixed; tests assert reference values.
- `benjamini_hochberg` left `q_value` missing for `None` p-values → KeyError in
  FDR table building; defaults now always present.
- Quantile monotonicity required ≥3 groups, returning `insufficient` for
  2-group analysis; now ≥2. Per-date monotonicity vectorised (also fixed
  shape broadcast bug when groups are empty).

### P1-4. Quantile/empty cross-section edge cases (fixed)
- `assign_quantiles` could produce `-1` bins for factor-valid cells when
  `min_obs` exceeded the cross-section size; `np.bincount` then crashed with
  "negative elements" (found by CLI integration test with 6 synthetic stocks
  and `min_obs=20`). Eligible cells now require `bins >= 0`; empty groups are
  skipped cleanly; median characteristics skip all-NaN groups.
- `extreme`/`stability` min_obs was not propagated from analysis config
  (default 10) → tiny synthetic universes produced zero observations. Now uses
  `config.min_obs`.
- `vectorised rank_rows` switched from stable to quicksort (tie average ranks
  are order-independent within equal values; tested against pandas/random
  reference).

### P1-5. HTML report determinism & primary-factor selection (fixed)
- Plotly `to_html` generated random div ids → `report.html` was not
  byte-identical on regeneration. Fixed with deterministic `div_id="fr-<name>-chart"`.
- `factor_summary.json` is written with sorted keys, so `next(iter(factors))`
  could pick a non-primary factor (e.g. momentum_20 instead of reversal_20);
  the report now selects the first configured factor from the config.
- Engine report generation exceptions are caught and recorded in
  `metadata.json` (`report_error`) rather than silently leaving a stale/missing
  report; smoke test caught the above issues this way.

### P1-6. Monthly/yearly aggregation and report heatmap were not byte-deterministic (fixed)
**Where:** `research/ic.py::monthly_ic_table` / `yearly_ic_table` and
`research/report_html.py::_monthly_heatmap` used Polars parallel
`group_by(...).agg(mean())`.
**Problem:** floating-point reduction order in parallel group-by changed the
last ULP between separate processes. Re-running `research report` on the same
saved baseline artifacts produced two different SHA-256 hashes with one
heatmap value differing at ~1e-17 (e.g. `0.13990808376446778` vs
`0.1399080837644678`), violating byte-identical report regeneration and risking
replay mismatches in `library_summary.parquet` (`yearly_rank_ic_mean`).
**Fix:** both places now aggregate in a fixed date/value order with
`math.fsum` (two-pass sample std for tables); output schema and sorting are
unchanged. **Test:**
`test_monthly_yearly_ic_tables_use_deterministic_fsum` (cancellation values
where sequential float sum loses 0.3). **Verification:** baseline and
trading-days research rerun (`--force`) with deterministic code; `research
replay --id res_reversal_20_baseline` reports all 10 core artifacts
byte-identical (SHA-256); baseline and 39-factor library `report.html` and
`factor_library_overview.html` regenerated twice in separate CLI processes are
byte-identical.

### P2 / quality fixes
- `research/config_hash` now excludes `research_id` (identity should not alter
  the config hash) and `run_research` stores the actual research id in
  `config.yaml`/`factor_summary.json`, so replay into a separate artifacts root
  is byte-identical (including `factor_summary.json`).
- Failure retention: factor resolution moved inside the guarded block so an
  invalid factor records `status: failed` + error + traceback instead of
  leaving no metadata (`test_research_failure_is_retained`).
- `alive`/unused variables, import ordering, ruff clean; `_quick` CLI
  `min_observations` now propagates to `min_obs`; new `--min-observations` on
  `factor compare/correlation/extreme` and `--no-extreme/...` on full analyze.
- Experiment script rolling masks (`gap20`, `consec5`, `recent_run`,
  `stale_flag` boolean) were verified and off-by-one fixed before results were
  accepted (first run had empty filter masks; corrected masks show expected
  `data_quality_filter` / `recent_gap20_filter` results).
- Engine attribution/perf: batch profile showed per-date Spearman loop in
  quantile (4,877 tiny rank calls) → vectorised; correlation reuses factor
  ranks for long-short; batch runs ~20–21 s/factor (cache-hit) instead of ~30 s.

### Test & verification status after fixes
- `uv run ruff check .` — clean.
- `uv run pytest -q` — see `docs/PHASE3_RESULTS.md` §10 for exact count.
- Phase 2 reference check — all 11 checks pass.
- Research replay for `res_reversal_20_baseline` — core artifacts byte-identical.
- Report regeneration — byte-identical.

## 3. Independent adversarial review (Phase 3 core)

An independent reviewer agent (fresh context, read-only, no access to this
reviewer's conclusions) reviewed the factor engine, statistics, forward returns,
preprocessing, engine/manager/report code and tests (~11 minutes, 108 tool
calls). Findings and dispositions:

### P0 — fixed

**P0-1. `lower_is_better` factors were not oriented in quantile/decay analysis.**
`run_factor_analysis` passed raw `F` to `quantile_analysis` and used
`rank_rows(F)` for decay spread/turnover; only extreme/turnover/stability
received `higher_is_better`. For ~17 factors (`volatility_*`, `amihud_20`,
`max_drawdown_*`, `atr_14`, `high_low_range_20`, …) group G ("Top"),
`long_only_top`, `group10_spread`/`top_minus_bottom` and decay spread were
reversed (highest raw value = economically worst shown as top).
*Fix*: `score_F = F if higher_is_better else -F` is passed to quantile
analysis and decay (spread + turnover); raw IC/RankIC remain raw-value
correlations and the report states that explicitly for `lower_is_better`;
quantile convention text updated. *Test*:
`test_lower_is_better_factor_quantile_direction_is_oriented` (volatility_20 on
the synthetic warehouse: Top group equals the oriented (-F) group, not the raw
group). *Rerun*: all affected research runs (baseline, trading_days, 39-factor
library, experiments) regenerated after the fix.

### P1 — fixed

**P1-1. "Spearman" monotonicity and nonlinearity were computed as Pearson.**
`quantile.py` aggregate/per-date monotonicity and `extreme.py`
`spearman_bin_vs_return` used `np.corrcoef` on raw group indices/means; Pearson
can misclassify monotone nonlinear curves (e.g. [0, .001, .005, .02, .2] →
Pearson 0.76 vs Spearman 1.0). *Fix*: rank both axes (average ranks) for
aggregate Spearman; per-date Spearman ranks group indices among present groups
(handling empty groups) and ranks group means; extreme nonlinearity uses rank
correlation. *Test*: `test_spearman_monotonicity_with_nonlinear_group_means`.

**P1-2. Window/parameter overrides left lookback/min_observations stale and
crashed rolling handlers.** `resolve_definition` only updated lookback when
`lookback == old_window` and ignored `parameters['window']`, so
`volatility_20` with window=5 kept min_obs=20 → Polars
`min_samples <= window_size` crash; `parameters={'window': 60}` kept
lookback 20. *Fix*: preserve `lookback − window` offset, scale min_obs when it
equalled the old window, validate `min_observations <= window` in
`FactorDefinition` / `FactorWindowConfig` / `resolve_definition`, convert
errors to `BacktestError` in the compatibility wrapper. *Test*:
`test_resolve_definition_scales_lookback_and_min_observations`.

**P1-3. Execution-aware returns were populated for symbols without a bar on the
signal date.** `has_entry` was not intersected with the current-bar mask, so a
symbol with no bar at t got a finite label/`OK` (and biased `excess_return`
row means / universe means). *Fix*: `has_entry = (entry_row >= 0) & cur`;
no-bar signal rows remain NaN with `REASON_NO_T`. *Test*:
`test_execution_aware_is_nan_without_signal_bar_and_board_filter_keeps_delisted`.

**P1-4. Resume/checkpoints reused results across data versions and
implementation changes.** Top-level resume checked only `config_hash`;
checkpoints checked only `acfg.hash()` and ignored stored `implementation_hash`
(and did not store data version). *Fix*: top-level resume requires matching
`data_version` and current factor implementation hashes; checkpoints store and
compare `data_version` + `implementation_hash`; `_definition_fingerprint`
helper. *Test*: `test_research_resume_guards_data_version_and_checkpoint`.

**P1-5. `boards` filter silently dropped delisted symbols (survivorship bias);
delisted boards were empty for stability/limit logic.** Delistings have no
`board` column; `board=NULL` failed board filters and treated delisted
ChiNext/STAR names as main-board 10% limits. *Fix*:
`build_reference_universe` derives board when absent from symbol prefix /
exchange (688/689 star, 300/301 ChiNext, BJ/bse prefixes → bse, else main),
so board filters keep delisted names and limit bands use the right board.
*Test*: main-board filter keeps delisted `000999`; Phase 2/universe tests pass.

**P1-6. Terminal/delisting classification depended on future bars.** The
complete/delisting-adjusted/execution-aware labels used
`last_bar_row < exit_row` computed over the whole loaded label buffer, so a
suspension resuming after the buffer (or truncating data) changed past labels
and delisting haircut treatment. *Fix*: terminal classification uses the
symbol's known `delist_date` metadata (`delist_date <= exit date`); missing
target bars without known delisting are suspended/missing (complete &
delisting-adjusted NaN; execution-aware marks at last known close ≤ exit);
delisted settlement still at last close × (1−haircut). Labels are now invariant
to future bars beyond the exit date. *Test*:
`test_delisting_classification_uses_metadata_not_future_bars` (full vs
truncated panel give identical NaN/settlement/mark and reasons).

**P1-7. Holdout enforcement described in RESEARCH_DISCIPLINE was not
implemented.** *Fix*: `ResearchConfig` parses `holdout`, validates
`research_stage ∈ {exploratory, confirmatory}`, requires a holdout for
confirmatory runs, rejects analysis windows ending on/after the holdout start,
and caps the label buffer so labels never touch the holdout; effective
`label_end` is recorded. Documentation corrected to match. *Test*:
`test_research_holdout_enforcement`.

### P2 — fixed (selected, credibility/quality)

- Constant cross-section IC floating cancellation: `pearson_rows` now centers
  before summing and uses relative variance tolerances (constant 0.3 → NaN, not
  ~−7e-9); `_rolling_corr` adds relative tolerances. Test added.
- Rolling IC partial windows: `rolling_ic_w` now requires a full `w` valid
  observations (no more 21-day mean labelled 250-day on short series). Test added.
- Quantile NAV: missing scheduled periods are counted (`n_periods_total`,
  `n_missing_periods`) and annualised over total scheduled periods; ratio
  characteristics average only dates where the group exists; amount/price/
  volatility means are NaN-aware; per-group turnover added.
- Correlation: agglomerative clustering skips NaN pair distances; incremental
  IC compares residual and original IC on the same joint observation mask;
  rolling correlation requires a full window; lower_is_better top/bottom masks
  mirror exactly; float32 batch factor matrices are cast to float64 before
  Pearson/orthogonalisation so large-scale factors (amount/amihud) do not lose
  variance precision.
- Attribution helper: flags `overlapping_schedule` when rebalance spacing <
  horizon, uses spacing for compounding and populates
  `increment_vs_previous_annualized`.
- HTML report: effective-holding-period column uses the right field; IC horizon
  rows sorted numerically; overview detail uses configured quantile count and
  labels groups generically; lower_is_better raw-IC note; theoretical long-short
  curve and per-group turnover added.
- `random_seed` wired into bootstrap and extreme scatter sampling.
- Batch diagnostics now skip extreme-only computations when
  `include_extreme=False`; `recent_gap20_ratio` uses warm-up history;
  `future_suspended_ratio` always uses complete-case reasons.
- Config validation added for negative costs/rates, unknown stamp/transfer
  modes, quantile horizon ≤ 0, `min_obs > window`; duplicate factor ids in one
  config are rejected; factor aliases are canonicalized (fixes correlation
  lookup); missing-policy limitation documented; entry-delay formula documented
  as capped by horizon.
- `research export` CLI/manager added for result export.

### Remaining known limitations (not fixed by design / documented)

- Missing-value policies `median` / `industry_median` can only fill rows present
  in the supplied panel; factor computation drops null factor rows, so these
  policies are inert in the standard pipeline (documented in
  `FACTOR_PREPROCESSING.md`).
- Holdout is a config-level guard, not a warehouse access lock; future data
  synced into the warehouse can still be inspected manually and reserved future
  sets are not automatically withheld.
- Preprocessed cache is stored but `run_factor_analysis` recomputes
  preprocessing from the raw panel (fast relative to analytics); correlation
  stage materialises factor matrices by pair with bounded lifetime.
- `boards` inference for extremely rare symbols with unknown exchange falls
  back to `main`; historical exchange/delisting metadata limits remain as in
  `DATA_COVERAGE.md`.
