# Phase 3.1 Review — Independent Correctness Review, Findings & Fixes

Two independent adversarial reviews (fresh-context read-only agents) plus an
independent reference verification script were used for Phase 3.1. All P0/P1
findings were fixed, regression tests were added, and affected experiments were
rerun. A first reviewer session was interrupted by an Orca restart; a second
fresh-context review completed and is the primary record below (the earlier
session's partial notes are not relied upon).

## 1. Independent reference verification (engine accounting)

`scripts/verify_phase2_reference.py` re-implements the documented rules without
importing engine/accounting/execution modules and cross-checks real records of
the frozen Phase 2 replication run (`p31_rev20_frozen_valid_observations`,
config hash `232b891ada282975`, input hash `8d37eead…`, data version
`dv_aa0f5ec7e4e8`, seed 20261225, 150 samples):

| Check | Checked | Failed | What it verifies |
|---|---:|---:|---|
| `independent_factor_value_reversal_20` | 150 | 0 | raw bars × adj-factor as-of date, last 21 valid bars |
| `no_lookahead_future_perturbation` | 25 | 0 | future closes ×10 leave past 21-bar window unchanged |
| `next_open_execution_timing` | 300 | 0 | signal-date is previous exchange trading day; no last-day fill |
| `trade_price_fee_reference` | 300 | 0 | open price, adverse slippage, notional, commission/min, historical stamp & transfer |
| `independent_cash_ledger` | 14,856 | 0 | cash rebuilt from trades + corporate actions matches cash_after & daily cash |
| `independent_share_ledger` | 14,856 | 0 | shares rebuilt from trades + corporate actions match shares_after & positions |
| `dividend_bonus_reference` | 97 | 0 | gross = shares × cash/share; bonus = floor(shares×(1+b+t))−shares |
| `delisting_settlement_reference` | 145 | 0 | settlement = shares × last close × (1−haircut); shares zeroed |
| `nav_identity_and_mark_to_market` | 230 | 0 | NAV = cash + receivable + position value; mark = last valid raw close |
| `benchmark_identities` | 80 | 0 | EW NAV identity; index buy-and-hold = initial × close/open_entry |
| `suspension_and_missing_bar_rules` | 450 | 0 | no fills on missing/zero-volume bars; rejection reasons match |

Result saved: `artifacts/research/review/phase31_reference_check.json`
(`all_passed: true`), copied to `phase2_reference_check.json`.
Additionally `phase31.gap_analysis` replays the **trading_days** production run
independently: 20,133/20,133 trades cash_after, 2,430/2,430 cash days,
2,430/2,430 share days, NAV identity 0 mismatches / 0.0000 CNY max diff.

## 2. Independent adversarial review findings & dispositions

### P1 — fixed

**P1-1. R5/R6 price filters bypassed the risk-filter plumbing**
(`portfolio/selection.py`, `portfolio/engine.py`, `experiments/phase31.py`).
`min_price` was applied inside `_filter_candidates` on the base universe before
selection, so random permutations and rank-band boundaries differed from BASE
(R5/R6 not paired), `risk_filter_info` reported no exclusion, and strategies'
benchmarks were silently price-filtered even with
`apply_risk_filters_to_benchmark=false`.
*Fix:* added a dedicated risk-filter field `filter_exclude_price_below` applied
inside `risk_filter_exclusions` over the base eligible universe (after ranking /
before selection), included in `risk_filter_active`, mapped R5/R6 and combo C2
(`min_price` in the frozen config YAML is mapped to the new field at runtime so
the pre-registered config hash is unchanged), and updated `risk_filter_info`.
Existing `min_price` behaviour is retained for Phase 2 backward compatibility.
*Test:* `test_price_risk_filter_is_applied_after_universe_and_pairs_with_random`.
*Rerun:* affected filters (`R5`, `R6`, `C2`) across strategies seeded tasks.

**P1-2. Regime tables were misaligned / not ex-ante**
(`experiments/phase31.py::run_regime_group`). `ex_post:trend` used
`next_month_ret[i]` to bucket month `i` (off-by-one/future); `pit:trend` and
PIT volatility/amount used month-end `i` state to bucket month `i`'s return
(same-period conditioning, mechanically positive in bull buckets).
*Fix:* PIT buckets now use the state known at the **end of the previous month**
(lagged trailing 60d return, lagged trailing 20d vol/amount with expanding-median
threshold from earlier month-ends). Ex-post trend uses the **same-month realised**
CSI500 return; ex-post vol/amount use same-month month-end state vs full-sample
median and are explicitly labelled hindsight. Definitions in `regimes.json`,
`regimes.json` text, report §9, and docs updated. *Rerun:* regimes group.

**P1-3. Nonlinearity summary / Q15 misdescribed shape and never fired**
(`experiments/phase31.py::_nonlinearity_summary`, `report/phase31_html.py`).
The summary claimed "extremes are not the best" while group 1 (biggest losers)
was the peak; Q15 checked shape strings that are never emitted
(`inverted_u_or_middle_advantage`).
*Fix:* added explicit shape categories
(`mostly_monotonic_down_gainer_tail_crash`, `mostly_monotonic_up_loser_tail_crash`,
`inverted_u_middle_advantage`, `u_extreme_advantage`, monotonic/mixed); summary
now reports peak group (loser decile) / trough (gainer decile) and the separate
fine-band extreme-tail failure; report shape legend and Q15 updated to emitted
names and actual finding. *Rerun:* nonlinearity recomputed from corrected rank
research; report regenerated.

**P1-4. `valid_observations` sensitivity/rank layer disabled span cap and kept
stale factor values** (`experiments/research_layer.py`, `experiments/phase31.py`).
`valid_observations` with no span cap can compare post-resume price with a
pre-suspension price for a 6-month halt and admit stale reversal values; research
default is `ceil(1.6*w)+20 = 52` calendar days. Only the frozen Phase 2
replication should keep uncapped legacy semantics.
*Fix:* added `_factor_span_for_mode`: new Phase 3.1 `valid_observations` tasks
(all groups: strategies, filters, rank engine, sensitivity) and
`load_layer(..., valid_observations)` use `max_calendar_span=default_max_calendar_span(20)=52`;
`trading_days` is unaffected (exact 20 trading rows ≈ ≤35 calendar days);
frozen replication keeps the original YAML runner (uncapped) and still matches
−97.8935% exactly. *Rerun:* all `valid_observations` experiments (strategies,
filters, rank engine, sensitivity, rank research) with the cap. The report's
window-sensitivity note documents the semantic difference vs the frozen baseline.

### P2 — fixed (selection)

- **Filter report column used wrong key** (`seeds_improved_delta_mean_*` vs
  `seeds_improved_annualized_return`): fixed; also added "过滤后平均持仓" and a
  degenerate-case warning (moderate-reversal F3/F5/F6 empty the band → cash).
- **`avg_eligible_after_filter` read before assignment / BASE rows None**:
  reordered `flatten_record`; pairing falls back to `avg_candidates` for BASE;
  summary shows base/filtered eligible counts; tests/reruns confirm.
- **Gap report S2 row always "-"**: report now shows S2_settle and S2_frozen rows
  using `engine_S2_frictionless_settle` and `S2_settle_to_S2_frozen_legacy`.
- **Hard-coded result values / sign error**: gap note corrected (−0.6pp cumulative
  from S11→production, not +0.6pp); K/M/C Sharpes, A/research cumulative values,
  mismatch counts and symbols now derived from artifacts; reference-check claim
  is gated on `artifacts/research/review/phase31_reference_check.json`.
- **Attribution `sum_log_chain` double counted the A0→A branch**: main path
  (`A0_zero_cost_to_engine_S2` + S2→…→S11) and side branch
  (`research_proportional_costs_A0_to_A`) are now separate fields
  (`log_return_chain`, `log_return_chain_branches`, `sum_log_chain`,
  `sum_log_chain_branches`).
- **Empirical p-value labels**: labels corrected to `p(主动差于随机)` =
  `(#{random ≤ active}+1)/(N+1)` (small = active worse) and `p(主动优于随机)` =
  `(#{random ≥ active}+1)/(N+1)` (small = active better); rank direction
  ("1 = worst") documented; keys retained for artifact compatibility; docs
  updated (`RANDOM_SELECTION_RESEARCH.md`).
- **First-divergence date off by one**: fixed to use the return date
  (`common_dates[idx+1]`); gap analysis rerun.
- **Sensitivity "正值格数" for max drawdown**: report header now states
  "正值格数(最大回撤为浅于-50%格数)".
- **Batch resume could reuse results under a different window mode/span**:
  skip key now also requires `factor_window_mode` and
  `factor_max_calendar_span`; test
  `test_batch_resume_key_includes_factor_window_mode_and_span`.
- **Config schema addition vs pre-existing MC/capital records**: adding the
  `filter_exclude_price_below` config field changed `PortfolioConfig.config_hash`
  for all configs even at default 0 (no trading-semantics change). Trading-days
  strategies, filters, rank-engine, sensitivity, attribution/gap and valid_obs
  groups were rerun under the current code; Monte Carlo (1000 seeds) and capital
  sweeps are trading_days and semantically identical (the new field defaults to
  0; records replay via `from_dict` defaults) — their stored config dicts simply
  lack the new zero-valued key. This is recorded here for transparency.

### Additional issues found during reruns / artifact QA (fixed)

- **MC representative artifacts used default config** (`phase31.py::_mc_rows`):
  flattened MC rows did not carry the replayable `config` dict, so
  `save_mc_representatives` built default `cross_sectional_momentum` configs and
  wrote wrong artifacts (-97.48% for every seed). Fixed by attaching
  `row["config"] = rec["config"]`; the five representative artifacts
  (`p31_mc_seed{0002_best,0027_p05,0454_median,0228_p95,0809_worst}`) were
  deleted and regenerated with the correct seeds/configs (cumulative returns
  −19.75% / −72.71% / −59.15% / −37.23% / −82.94%, matching the MC distribution).
  Regression test: `test_mc_rows_preserves_replayable_config`.
- **`filter_yearly.parquet` was empty after per-mode merge** because
  `yearly_strategy` is JSON-serialised in Parquet while the yearly-stability
  block expected dicts. Fixed to parse dict/JSON-string rows; regenerated 780
  strategy×filter×year rows and `filter_yearly_summary.json` from
  `filters_runs.parquet`; report §20 stability table now derived from it.
- **MC checkpoint/summary meta and performance table**: batch `meta.json`
  elapsed values reflect the last resume session after the Orca interruption;
  `PHASE3_1_RESULTS.md` reports observed wall/CPU times from logs/status records.

## 3. Verified correct by the independent reviewer

- Selection/ranking direction and RNG are deterministic and PIT for F1–F6 /
  R1–R4 / R7: `reversal_20` rank 1 = largest decline; seeds keyed by
  `(seed, signal_date)`; permutations invariant to future bars; band/quantile
  bounds match the design (and a 1-based/0-based group-boundary bug in the
  research-layer rank analysis found during development was fixed and covered
  by `test_research_layer_group_bounds_partition_and_1_based`).
- Monte Carlo: 1000 unique seeds; seed 0 equals strategy J; percentiles oriented
  higher = better (including drawdown); finite-sample empirical p-values
  numerically correct; MC/filters/rank-engine/attribution artifacts internally
  consistent; frozen replication `all_match=True`; gap chain closes to 4e-16;
  independent ledger replay passes all 2,430 days.
- Gap arithmetic and accounting checks sound; selection reconciliation 506/510
  with the 4 mismatches explained by the engine correctly excluding a next-day
  delisting (300372 vs 002783 on 2017-08-25).

## 4. Tests & rerun status

- `uv run ruff check .` — clean.
- `uv run pytest -o addopts="" -q` — **244 passed, 1 skipped** (224 baseline +
  20 new Phase 3.1 tests; the skipped test is the opt-in live AKShare test).
- Affected groups rerun after fixes: strategies (both modes), filters (both
  modes incl. R5/R6/C2), rank research (valid span cap + group bounds), rank
  engine (both modes), sensitivity (both modes), attribution, gap analysis,
  regimes, report. MC summaries/representatives refreshed from completed seeds.
- Independent reference script rerun on frozen run: 11/11 checks pass.
- Report regenerated twice and verified byte-identical; inspected in headless
  Chrome (charts/tables/Chinese fonts/layout) — see `PHASE3_1_RESULTS.md`.
