# Phase 3.2 Review — Independent Correctness Review, Findings & Fixes

An independent adversarial code review was performed by a fresh-context
read-only agent on branch `siyu618/phase3-2-low-liquidity` (after the session-1
artifacts were produced under implementation fingerprint `9cde6780eca359d2`
and while session-2 fixes were being applied), supplemented by a targeted
self-review that found two additional defects. All P0/P1 findings and the
actionable P2 findings were fixed, regression tests were added, all
experiments were regenerated from scratch under the final implementation
fingerprint (see §4), and the report was regenerated and inspected.

## 1. Review scope

- `portfolio/engine.py` Phase 3.2 execution models (ADV20 participation cap,
  sqrt impact, conservative open, delay/split schedules, buffer / min-hold /
  turnover controls, ST source, risk filters) and shared accounting/selection
  paths used by all experiments.
- `experiments/fingerprint.py`, `experiments/batch.py`,
  `experiments/phase32.py`, `experiments/low_liquidity_research.py`,
  `experiments/shadow.py`.
- `factors/compute_engine.py`, `factors/library/{market_cap,risk_liquidity}.py`,
  `portfolio/{selection,runner,config}.py`, `strategies/registry.py`.
- `providers/baostock_provider.py`, `data/portal.py`,
  `scripts/build_phase32_reference_data.py` (PIT share capital, ST/suspension,
  `available_date`).
- `report/phase32_html.py` (faithfulness to artifacts, deterministic output).
- Cross-checks against saved artifacts: exp0 reproduction, exp4 P&L
  reconciliation, exp6/exp7/exp8/exp9/exp10 row counts and cross-consistency
  (e.g. exp7 M3 10% == exp8 1M row pre-fix), exp11 governance/shadow.

The reviewer explicitly verified as **sound**: exp0 exact reproduction (0.0
diff on all 8 metrics vs the Phase 3.1 artifact; legacy partitions unchanged);
PIT share-capital joins (`available_date = max(effective, announcement)`,
daily Sina float shares backward as-of, units in shares); industry as-of
snapshots; strictly trailing ADV20/sigma row indexing; execution checks at the
open using prior-day close/volume and ex-rights reference prices only;
delay/split fill timing, supersede/expiry semantics; delisting exclusion only
at/after the delisting date, single settlement at last close × (1 − haircut);
cash/shares accounting once per fill, exact affordable-share constraint,
`cash ≥ 0`, T+1 sellable, dividend receivables in NAV, cost-basis/realized
PnL consistency, no slippage double-subtraction; exp4 per-symbol P&L
reconciliation to 1.4e-9; per-date double-sort/matched-random buckets with
deterministic ties and targets excluded from peers; forward returns
(next-open → t+h close, execution-aware); fingerprint groups (docs-only edits
and commit SHA excluded), per-record reuse checks, batch invalidation and
shard mixing guards; per-date neutralisation/Fama-MacBeth with HAC/bootstrap;
report determinism (`MISSING` for absent artifacts, fixed Plotly div ids).

## 2. Findings and dispositions

### P0 — wrong results

**P0-1. Shared factor-date cache ignored the experiment override panel**
(`portfolio/engine.py::_factor_by_date` / `_get_factor_panel`).
`BatchContext.factor_date_cache` is shared by all tasks in a batch, and the
`_factor_by_date` cache key did not include the override panel identity; the
override was only checked inside `_get_factor_panel`, after the date-cache
lookup. In Experiment 3, `raw` and every `*_neutral` task share factor name,
universe, window mode and signal dates, so after `raw` cached the warehouse
factor, all neutralised override tasks would have silently selected the raw
factor — order-dependent and without any error.
*Fix:* every factor cache key now includes a content hash of the override
panel (when `factor_name == config.factor`) and a signature of the factor
reference bundle (`_reference_signature`), in both `factor_cache` and
`factor_date_cache`.
*Regression test:* `test_shared_factor_date_cache_isolates_override_panels`
(two override panels sharing one cache select different symbols).
*Impact:* all Experiment 3 engine backtests were recomputed from scratch.

### P1 — material bias / misleading results

**P1-1. Experiment 3 residual panels omitted the first engine signal date
(2015-12-31)**
(`experiments/low_liquidity_research.py::run_exp3_neutralization`).
The residual loop only covered days inside `[2016-01-01, 2025-12-31]`, while
the engine's first weekly rebalance uses signal date 2015-12-31 executed
2016-01-04. Neutralised override panels therefore had no values for that date
and the first rebalance would have stayed in cash while `raw` was invested.
*Fix:* OLS-level residuals are now also computed for pre-window weekly signal
rows required by the engine (excluded from the in-window IC / Fama-MacBeth
statistics so the research window stays 2016–2025).
*Impact:* Experiment 3 rerun; verified the neutralised variants trade on
2016-01-04.

**P1-2. Experiment 10 could silently summarize stale, partial or mixed-provenance
shards, and read an unchecked exp0 baseline**
(`experiments/phase32.py::{summarize_exp10,run_experiment,run_exp11}`).
`run_experiment` skipped shard execution whenever any `exp10_matched*` job
existed, and `summarize_exp10` only rejected *mixed* fingerprints/data versions
— it never checked that shards matched the live implementation fingerprint and
data version, that the full grid (7 variants × 100 seeds = 700) was present,
or that the exp0 baseline sidecar was current. `run_exp11` read the raw exp0
sidecar for the shadow-consistency check.
*Fix:* `summarize_exp10` now requires (a) all completed records to carry the
current implementation fingerprint and data version, (b) exactly the expected
unique run IDs (`build_exp10_tasks`) and per-variant counts, (c) the baseline
from `_load_exp0_record` (current-fingerprint validated, reruns exp0 if stale).
`run_exp11` uses the same checked exp0 record. `run_experiment` no longer
silently treats existing shard dirs as complete: it summarizes them through the
validated path (stale/partial raises with an instruction to rerun shards).
*Regression tests:* `test_exp10_summary_refuses_mixed_fingerprints`,
`test_exp10_summary_rejects_stale_and_incomplete_shards`.

**P1-3. Shadow / research-panel PIT universe differed from the engine at
boundaries**
(`experiments/low_liquidity_research.py::LLResearchPanel.eligibility`).
Three discrepancies were found and confirmed against the artifacts
(504/510 exact shadow–engine signal dates):
1. listing age used `day_idx - listing_pos` while the engine uses
   `sig_list_pos - list_pos = day_idx + 1 - listing_pos` (off by one day);
2. delisting was excluded at the *signal* date while the engine excludes at
   the *execution* date (`exec_ord >= delist_date`);
3. ST was checked only on the signal date while the engine checks both signal
   and execution dates.
As a result shadow predictions could select a stock on the day before its
delisting execution and skip names at the 250-day listing boundary
(e.g. 300372, 300028, 688395, 688038, 603408), and exp1 style universes /
exp2 theoretical buckets / exp3 cross-sections differed by a few rows from the
"same PIT universe" claim.
*Fix:* `eligibility` now mirrors the engine exactly (exec-date delisting, ST
OR-ed over signal and execution dates, listing age `day_idx + 1 - listing_pos`).
The old shadow ledger was archived
(`artifacts/research/phase3_2/shadow_pre_fix_9cde6780`, fingerprint
`9cde6780eca359d2`) and a fresh ledger generated under the fixed code; the
shadow–engine exact-match ratio is re-checked in `exp11_governance.json` (§4).
*Regression test:* updated `test_research_panel_eligibility_min_listing_days`
(engine convention).

**P1-4. ADV20 participation cap rejected orders of recently suspended stocks
(self-review, also visible in session-1 exp7/exp8 artifacts).**
Trailing ADV20 required a completely valid 20-day window (`_prev_rolling_mean`
returned NaN if any prior day was missing). For stocks suspended on some of
the prior 20 days, `_liquidity_cap_qty` returned `rejected` on the missing-ADV
branch (520 sell orders over 2016–2025, not counted in
`adv_cap_rejected_orders`). At 1M CNY the 10% cap bound only 4 orders yet the
missing-ADV rejection channel lifted cumulative return from +318.7% to
+502.1% (2025: +64.9% → +115.5%) — an implementation artifact rather than a
capacity effect, and capacity curves were non-monotone.
*Fix:* `_prev_rolling_amount_mean` computes the trailing 20-trading-day
average amount with missing/suspended days counted as **zero turnover**
(conservative lower ADV); an order is rejected only when the window has no
valid observation at all, and every such rejection now increments
`adv_cap_rejected_orders` as well as the liquidity counter. The sqrt-impact
sigma20 uses the available observations in the window (`min_obs=5`). When
`conservative_open` and `adv20_amount_cap` are both enabled the tighter cap
applies (previously `conservative_open` silently replaced the ADV cap).
*Regression tests:* `test_adv20_cap_zero_fills_missing_days_instead_of_rejecting`,
`test_conservative_open_and_adv20_cap_take_tighter_cap`.
*Impact:* exp7 and exp8 rerun; M3/ADV and capacity results changed
substantially and no longer carry the spurious missing-ADV rejection channel (see `EXECUTION_REALISM.md`,
`STRATEGY_CAPACITY.md`).

**P1-5. Shadow ledger write-once compared provenance as part of content
(self-review).**
`_write_once` compared the full payload minus timestamps, including
`implementation_fingerprint` / git hashes. Any code fix changes the
fingerprint, so regenerating the identical historical predictions raised
`ShadowImmutabilityError`. The same affected prospective snapshot
regeneration and the exp11 rerun after a code change.
*Fix:* write-once now protects the prediction **content** (schema, signal/target
dates, strategy, factor, params, symbols, factor values, eligible-universe
hash, data version, mode). A provenance-only difference (same content, newer
code fingerprint) returns `identical_content`, leaves the historical file
untouched and is counted in the summary; differing content still raises.
*Regression test:*
`test_shadow_provenance_change_is_identical_content_not_overwrite`.

### P2 — minor / reporting / robustness

| # | Finding | Disposition |
|---|---|---|
| P2-1 | `matched_random` diagnostics dropped by `_compact_info`; summary note claimed they were recorded | **Fixed:** kept in compact info, aggregated per variant (`matching_stats`: rebalances/targets/exact/fallback_first_var/fallback_uniform) and per run (`matched_*` columns in `exp10_matched_random_runs.parquet`) |
| P2-2 | `listing_age` omitted from reference-factor gating in `batch.py` / `runner.py`; factor cache keys omitted reference/override identity | **Fixed:** `listing_age` added; reference signature and override hash added to cache keys (see P0-1) |
| P2-3 | `filter_exclude_st_unknown` exclusions not counted in `st_excluded_unknown` | **Fixed:** `st_unknown_filter` added to the plan counter |
| P2-4 | BaoStock IP-blacklist failures are a code-prefix tail (601/603/605/688/689/920), so exp6 control C drops STAR/late-SH names | **Documented and recorded:** computed in exp6 (`bao_failed_prefix_bias`) and surfaced in report Q8 + docs; control C is a biased "unknown" set |
| P2-5 | Hard-coded numbers/claims in report and exp6 notes (318.73% headline, "1 pending prediction", coverage counts, review claim) | **Fixed:** hero/headings/Q3/Q15/Q20 use measured exp0/exp11 values; exp6 coverage counts derived from the dataset; review wording updated to reference this document |
| P2-6 | `_compute_calendar_kind` `window_start_date` off by one row (`shift(w)` vs `[r-w+1, r]`) | **Fixed:** `shift(w-1)` |
| P2-7 | Theoretical double-sort turnover used Jaccard (`1 − overlap/union`), overstating turnover; annualised at 52 periods/year | **Fixed:** equal-weight one-way turnover `0.5 × (sold fraction + bought fraction)`; 50.4 weekly periods/year (252/5). Theoretical columns recomputed; engine results unchanged |
| P2-8 | `run_exp8`/`run_exp9` accepted a `shard` argument yet wrote partial artifacts | **Fixed:** raise `QuantlabError` when `shard` is passed (not CLI-exposed) |
| P2-9 | Conservative mode double-counted `limit_counters["checked"]` with `limit_model="recorded"` | **Fixed** |
| P2-10 | exp3 engine backtests only use OLS-level residuals (rank-OLS/Huber are IC diagnostics) | **Documented** in `engine_note` and report section 10 |
| P2-11 | Matched-random liquidity variant matches on a 5-quantile bucket (bottom 20%), not exact low-amount rank | **Documented** in exp10 notes, report Q14 and `LOW_LIQUIDITY_RESEARCH.md` |

No open P0/P1 issues remain. Residual limitations (not code bugs) are the
data/model gaps listed in `PHASE3_2_RESULTS.md` §"Known limitations".

## 3. Verification performed after fixes

- `uv run ruff check .` clean; `uv run pytest -q` passes (244 baseline tests
  preserved + Phase 3.2 unit suites; 1 pre-existing skip).
- New regression tests: factor-cache override isolation, ADV zero-fill
  suspension, conservative+ADV tighter cap, OLS/Huber solver equivalence and
  rank deficiency, shadow provenance idempotency, exp10 mixed/stale/incomplete
  shard rejection, research eligibility engine boundary.
- Experiment 0 re-run on the final tree still matches the Phase 3.1 artifact
  with 0.0 absolute difference on all metrics (`exp0_reproduction.json`,
  `reference_exact_match=true`).
- Report regeneration is byte-identical; HTML inspected with headless Chrome
  (Chinese fonts, hero table, charts, appendix) — see
  `PHASE3_2_PROGRESS.md` commands.

## 4. Regenerated artifacts (before / after)

Session-1 artifacts under fingerprint `9cde6780eca359d2` were archived to
`artifacts/experiments/phase3_2_pre_fix_9cde6780/`,
`artifacts/backtests_pre_fix_9cde6780/` and
`artifacts/research/phase3_2/shadow_pre_fix_9cde6780/`. All experiments
exp0–exp11 and the report were rerun on the final tree under the new
implementation fingerprint `00971235acd51cdf` (config hash changed because
Experiment 3 now analyses the strategy's original factor `amount_mean_20` as
primary and `amihud_20` as the complementary robustness factor; original
session-1 exp3 had not produced artifacts).

| Experiment | Before (session 1, `9cde6780eca359d2`) | After (final, `00971235acd51cdf`) |
|---|---|---|
| exp0 reproduction | exact match | exact match (unchanged) |
| exp1 decomposition | A/C/B/E/F/G/H/I/J/K/L/M | identical metrics (boundary row alignment changes only a few selection rows; see artifacts) |
| exp2 double sort | theoretical + 100 engine cells | recomputed (turnover/net-cost column fix + eligibility alignment) |
| exp3 neutralisation | **not run**; primary factor `amihud_20` only | primary `amount_mean_20` + alt `amihud_20`, 12 engine runs; see `PHASE3_2_RESULTS.md` |
| exp4/5/6 | produced | recomputed on regenerated exp0 artifacts (identical metrics expected except eligibility boundary) |
| exp7 execution | M3 contaminated by missing-ADV rejections | fixed ADV20 cap; M1/M2 unchanged; M3/M4/M5/M6 rerun |
| exp8 capacity | non-monotone at small capital (same channel) | fixed ADV20 cap; monotone capacity curves |
| exp9 grid | produced | recomputed (75 runs; unchanged logic) |
| exp10 matched random | 700 runs (4 shards) | 700 runs recomputed; validated summary + matching stats |
| exp11 governance/shadow | 2,431 predictions (504/510 engine match) | fresh shadow ledger (eligibility fixed; consistency re-checked), updated governance |

Full measured numbers after the fixes are in `PHASE3_2_RESULTS.md` and the
experiment-specific docs.
