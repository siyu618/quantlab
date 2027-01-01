# Phase 8.4.1 — Corrections & Review Addendum

This addendum records post-review corrections from independent reviews A–D at
`cf32e6a` and the acceptance/reproducibility fixes applied on top. Preserved raw
acceptance files under `docs/research/phase8_4_1/` and baseline metrics files were
**not** edited; this document corrects the synthesis/claims and documents code fixes.

## 1. Acceptance experiment counts — engine entries vs lab workspace records

The raw acceptance JSON field names/counts came from the engine side and were previously
described as "immutable experiment records". Exact distinction (verified on disk in the
acceptance worktrees, HEAD `c93f117`):

| Session | Raw acceptance JSON (preserved) | Actual lab workspace experiment record files (at `c93f117`) |
|---|---|---|
| A | `experiment_ids`: main 17, subperiods 15, controls 1, walkforward 28, failed 1; `total_immutable_records: 62` | **21** files: main 18 (17 succeeded + 1 failed), controls 1, subperiods 1, walkforward 1 |
| B | `experiment_ids` list 34 (24 main + 3 subperiod + 7 walkforward entries; includes 10 engine `exp_*` entries) + 1 failed id `attempt_every_5_frequency_ec5c7c13fe` | **27** files: main 25 (24 succeeded + 1 failed), subperiods 1, walkforward 1 |
| C | `experiment_ids` 2 ids | **2** files (primary + low-side control) |

Root cause (generic bug in `lab/experiment_tools.py` at `c93f117`): workspace record ids
were `research_id__name` without period/unique experiment id, so multi-period entries
collided on `baseline` and later entries were skipped; ingestion errors were swallowed by
`lab_backtest_run`. Fixed generically: ids include period and deterministic engine
experiment-id suffixes when needed; ingestion errors/warnings are collected and surfaced
(`experiment_ingestion`, CLI warnings); multi-period/repeated-name tests added. The old
acceptance worktrees remain unchanged as historical evidence; their research metrics come
from engine `report.json`/`experiments.json` and are unaffected.

## 2. HAC / Newey-West lag at long horizons and daily frequencies

`factor evaluate` previously used a fixed `hac_lag=4` for every horizon/frequency, which
under-corrects overlapping forward-return labels at long horizons and daily signals.
Fixed generically: `hac_lag = max(4, ceil(horizon_days / signal_spacing_days))`
(spacing: daily 1, weekly 5, monthly 21); output records `hac_lag_policy` and per-horizon
`rank_ic.hac_lag`. Preserved baseline/acceptance evidence was computed with lag 4; primary
weekly 5-day values are unaffected (lag 4). Sensitivities recomputed read-only from the
preserved acceptance artifacts' emitted RankIC series:

| Artifact | Horizon | Old HAC lag / t | Overlap-aware lag / t |
|---|---:|---:|---:|
| Acceptance A `factor_vol20_eval.json` (weekly) | 40d | 4 / -8.13 | 8 / **-7.57** |
| Acceptance A (weekly) | 60d | 4 / -9.61 | 12 / **-7.70** |
| Acceptance B `factor_eval_rev20_h20_daily.json` (daily) | 5d | 4 / 8.95 | 5 / **8.67** |
| Acceptance B (daily) | 10d | 4 / 9.98 | 10 / **8.09** |
| Acceptance B (daily) | 20d | 4 / 10.79 | 20 / **7.09** |
| Acceptance B (daily) | 40d | 4 / 10.34 | 40 / **5.47** |
| Acceptance B (daily) | 60d | 4 / 9.74 | 60 / **5.31** |

Conclusion direction is unchanged (still significant negative/positive respectively), but
magnitudes are lower; earlier doc statements quoting long-horizon/day t-values without
the overlap caveat are superseded by this table. Weekly h≤20 primary values (A vol20 5d
t -7.60; B weekly h20 t 6.75; maybe B neutralized h20 6.43) are lag-4 conservative and
unchanged.

## 3. Frozen H1 decision rule vs synthesis

`docs/PHASE8_4_1_BASELINE_PROTOCOL.md` pre-registered H1 as: raw 5d Rank IC < 0 with
|HAC t| >= 2 **and quantile monotonicity consistent in at least 2 of 3 windows**.
Baseline quantile group returns are non-monotonic in all three windows (20/60/120d);
Acceptance A reports monotonicity positive rate 0.492 (Q2/Q3 > Q1). The IC condition and
H2 (residual IC not explained by controls) are strongly supported, but the pre-registered
H1 **monotonicity condition fails**. Therefore:

* **H1 under the frozen rule: NOT SUPPORTED / partial evidence only** (strong negative
  IC and residual IC; quantile monotonicity criterion not met).
* H2 (exposure explanation rejected; residual relation survives PIT controls): supported
  statistically.
* H3 (tradable net edge for the frozen primary Top30 weekly portfolio): NOT supported.
* Raw baseline/acceptance JSONs keep their original words (`H1 supported` in some
  rendered conclusions) as preserved evidence; this addendum and `RESULTS.md` are the
  corrected synthesis.

## 4. Baseline protocol deviations (honest disclosure)

The frozen protocol listed cost sensitivity 0x/1x/2x, separate size-matched and
liquidity-matched random controls, walk-forward splits, and 5-quantile metrics. The
baseline study actually ran 1x/2x costs (no 0x gross run), one joint matched-random
control (`market_cap + industry + amount_mean_20`), walk-forward disabled, and 10-group
quantiles. Those missing variants were added post-hoc in acceptance A (exploratory) and
are not part of the baseline. Baseline 21 experiments and all numbers are unchanged.

## 5. Historical warehouse metadata touch (legacy read-only-labelled commands)

At `c93f117`, legacy CLI commands used in baseline/acceptance (`research validate`,
`research reproduce`, plus `data status/coverage/inspect/audit/readiness/versions`) went
through `AppState.store()` which called `DataStore.init()`: it upserted static gaps'
`recorded_at` and refreshed DuckDB views in `data/meta.sqlite` / `data/quantlab.duckdb`.
Verified on an isolated clone; production metadata mtimes changed at 21:11 CST during
acceptance B reproduce. Scope: **metadata only** — `data_version` stayed
`dv_3d1780008440`; parquet/objects/versions, paper/forward DBs, frozen signals and
predictions were untouched. Round-2 scope fix: all documented read-only discovery/research commands now use
`AppState.read_store()` (no init/upsert/refresh): data status/coverage/readiness/audit/
versions/inspect/query (read-only DuckDB connection, no view refresh), universe
list/show/stats/audit, research validate/reproduce/list/show/status/compare/review/
compile/explain, artifact list/show/lineage/verify, factor evaluate/neutralize/correlate/
describe/compare/correlation/decay/quantile/extreme, memory search/show/list/duplicates,
benchmark audit, audit universe/factor/strategy/all, and read-only lab commands. Warehouse-
writing commands (data sync/validate/restore, backtest/portfolio/research runs, paper/
forward writes) still initialize metadata as needed and are **not** claimed read-only.
Tests assert seeded metadata bytes/mtime are unchanged after these commands (including
universe stats/show, data query, research list, artifact list). Historical production
metadata writes are disclosed here and were not "repaired" by rewriting production data.
Production `data/meta.sqlite`/`quantlab.duckdb` were observed rewritten again at
2027-01-01T14:10:26Z (22:10 CST) during a concurrent review window, after the first
disclosure (metadata-only; `data_version` remained `dv_3d1780008440`, data_versions/runs
unchanged, parquet/objects/paper/forward/frozen untouched); this matched still-
initializing legacy commands run against production before the round-2 switch, and was
not caused by lab commands (verified read-only on clones).

## 6. Measurement / documentation precision corrections

* `factor evaluate` 2024 smoke measured at current HEAD: elapsed 4.742 s engine (5.195 s
  wall), coverage 0.9963, RankIC -0.0663 (HAC t -2.33, 51 dates), look-ahead PASS
  (`max_abs_diff=2.46e-15` this run; preserved A `factor_vol20_eval.json` has
  `1.4638e-13`; tolerance 1e-5). Output file with `--decay-horizons 1,5 --check-lookahead
  --output` is 21,415 B (envelope stdout 23,994 B), still ~13x smaller than legacy
  `factor analyze` 281,546 B; the earlier 15,460 B figure came from an uncommitted log
  without lookahead and is superseded.
* `data quality --json` is now compact by default: measured **19,245 B** on the real
  warehouse (validation warning checks reduced to counts; 8 gap/issue samples) vs
  **194,600 B** with `--full` (previously 175,828 B default). Full detail is explicit via
  `--full` or `data audit --no-report`.
* A walk-forward schedule label says train 3y/val 6m/test 6m but actual 14 windows are
  12-month test windows step 6m; preserved A JSON/MD unchanged; noted here.
* Acceptance JSON runtime schemas differ: A keeps `tool_calls/failures/auto_recoveries/
  source_reads/temp_scripts/elapsed_s/token_usage` at top level; B/C nest under
  `run_metrics` and differ in field names (`platform_source_reads`, `auto_recoveries`
  list vs number). The Before/After table was normalized by hand from these shapes.
* B `temp_scripts` is a 2-item descriptive list (0 Python files; 4 probe YAML files +
  inline Python), not 2 Python scripts.
* C JSON records `run_metrics.model = "UNKNOWN"`; the dispatch config model label
  (gpt-5.6-luna, high) is coordinator metadata, not artifact evidence; RESULTS states
  both explicitly.
* Old pre-fix artifacts keep null cost component fields; `lab backtest results` shows
  top-level `trading_cost_policy` and rows may have `components_available/components_note`
  = null; `--components_note` wording corrected accordingly. New runs populate canonical
  components and notes.
* `fields_missing` now lists every required experiment field whose value is null/empty
  (including optional-in-practice fields such as train/validation periods, conclusion,
  execution_time_seconds when absent).
* Capability audit "existing commands unchanged" claim corrected: nine pre-existing
  source files were modified additively (`engine/spec_v2.py`, `engine/report.py`,
  `engine/registry.py`, `engine/expressions.py`, `agent/study_common.py`, `agent/tools.py`,
  `cli.py`, `storage/store.py`, `storage/duckdb_store.py`), with the intentional
  duplicate-benchmark rejection, report cost-component population, eligibility-masked
  neutralization and read-only DuckDB helpers documented; no existing test file was
  modified/deleted.
* Expression `neutralize` now receives the PIT eligibility mask in `factor evaluate`
  (matching the V2 executor path); full-sample joint neutralized RankIC moved -0.04025
  (t -8.18) to -0.03994, narrowing the residual gap vs V2 -0.03842 (differences remain
  due to V2 transform grid/min-names/control handling, so wording is "narrows" not
  "fixes exactly"); `factor correlate` uses average-tie ranks (`_rank01_row`).
* Provenance validation for reproduction evidence is structural (schema/source/provenance
  fields), not cryptographic: files remain self-asserted JSON. Trust boundary is the
  local artifacts directory/filesystem ownership; untrusted hand-written evidence should
  be treated as a claim pending recomputation. Latest genuine evidence decides status;
  older failures are retained in `history_failures`; records are append-only.
* `lab experiment import-study` returns `success=false`, `status=partial_or_conflict`,
  `E_EXPERIMENT_CONFLICT` and non-zero exit when conflict errors occur (partial imports
  still list imported records).
* Current-warehouse example config `configs/research/phase8_4_1/example_low_vol_current.yaml`
  was manually dry-run-verified on the live warehouse (`DRY_RUN`, `side_effects: none`,
  no workspace created) and Reviewer B round-2 executed it end-to-end to `COMPLETED`
  (~55 s) on the real warehouse; offline CI tests parse its schema and cover synthetic-
  version `--config` + historical-example `E_DATA_VERSION_MISMATCH`, because the
  synthetic fixture lacks share_capital/float shares required by the exact example.
* `operator examples`/`search` now resolve benchmark names with hints/next_actions;
  documented current-warehouse example config is
  `configs/research/phase8_4_1/example_low_vol_current.yaml` (the historical v2 example
  remains pinned to `dv_2718f96460ed` and returns `E_DATA_VERSION_MISMATCH` on the
  current warehouse, now with the stable error code preserved by lab backtest run).
* Legacy `factor validate/factor list/data readiness` JSON shapes are legacy
  (not Phase-4 envelopes); Skills/docs now carry that schema caveat. Naming: use
  `factor evaluate/correlate` for arbitrary expressions; legacy `factor analyze/
  correlation` are registered-factor/legacy paths. `quantlab experiment` is the Phase 3.1
  pipeline; `quantlab lab experiment` is the immutable lab experiment registry.
* Smoke/log claims (e.g. earlier 15,460 B and unlogged 2.46e-15 in a pre-fix log) are
  superseded by the measurements above; no evidence file was fabricated or rewritten.


## 7. Full recomputation addendum — acceptance C AS20 (pre-merge requirement)

A full uncached recomputation reproduction of `acceptance_C_amount_surprise20__baseline`
was executed on isolated copies of the acceptance C artifacts (original acceptance
worktree/evidence untouched; SHA-256 before/after unchanged) with
`lab experiment reproduce ... --mode full --json`. The first attempt returned `DIFFERENT`
solely because `engine/registry._compare_records` treated 13 reproduced-only additive
cost/order metric keys as missing baseline values (`None != value`); all 17 baseline
metrics matched exactly (`numeric_diffs=[]`). Generic fix: reproduced-only metric keys are
reported as `additive_fields` (`exact=false`, `within=true`), baseline-only missing keys
remain `DIFFERENT`; unit test added. After the fix, a fresh isolated full recompute
returned **`NUMERICALLY_EQUIVALENT`** with **`nodes_computed=27`**, `nodes_cached=null`,
`run_status=COMPLETED`, `diffs=[]`, `numeric_diffs=[]`, 13 additive fields, engine elapsed
45.764 s, wall 46.72 s, max RSS 13,932,134,400 B, and exact baseline metrics (annualized
-0.3606504378, cumulative -0.9866105458, final_nav 13389.4542100068, all 17 common keys
diff 0.0). Exact command, copy path, hashes and comparison are recorded in
`docs/PHASE8_4_1_RESULTS.md` §10 and
`docs/research/phase8_4_1/acceptance_C_full_reproduction.json`. No source acceptance
artifact was modified and no cache hit was forced.
