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
execution-aware mean was −0.557% after fix but **+0.094%** before fix; the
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
preprocessing, engine/manager/report code and tests. Findings and dispositions
are appended below after the review completed.

_(to be filled from the independent review result; any P0/P1 fixed and rerun)_
