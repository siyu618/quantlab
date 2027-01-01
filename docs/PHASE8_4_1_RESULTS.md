# Phase 8.4.1 — Results (implementation + independent acceptance integration)

Branch: `siyu618/phase8-4-1-agent-native-research` (also branch
`phase8-4-1-agent-native-research`), base `376949b`. No merge to main.
All 2016–2025 research results are **EXPLORATORY** historical sample results, not an
independent holdout or prospective validation; no 2026 live/forward tuning was used.

> **Corrections addendum:** independent reviews A–D at `cf32e6a` returned FIX REQUIRED.
> Corrected synthesis, count labels, HAC overlap sensitivity, frozen-H1 rule verdict,
> protocol deviations, historical metadata-touch disclosure and measurement precision are
> recorded in `docs/PHASE8_4_1_CORRECTIONS.md`; raw baseline/acceptance evidence files
> under `docs/research/` were preserved unchanged.

## 1. Stage 1 baseline (executed before any platform/Skill change)

Commits: protocol frozen `c7fe52a`, baseline evidence `16ce59e`, capabilities `c93f117`.
Full report: `docs/research/phase8_4_1_baseline_low_volatility.md`; compact metrics:
`docs/research/phase8_4_1_baseline_metrics.json`; config:
`configs/research/phase8_4_1/baseline_low_vol.yaml`.

Measured baseline (data_version `dv_3d1780008440`, 2016-01-01..2025-12-31, 21 V2
experiments, 195.048 s engine elapsed, peak RSS 8,297.08 MB, 81 nodes computed / 140
cached, plan_hash `1eb10da09b968c29`, spec_hash `31576e5c7d59b260`,
`report.json` 3,754,192 bytes, `experiments.json` 50,272 bytes):

| Metric (primary 20d low-vol Top30 weekly, next-open, costs) | Value |
|---|---:|
| Rank IC 5d raw / cap / industry / liquidity / full | -0.0595 / -0.0628 / -0.0568 / -0.0410 / -0.0384 |
| Rank IC HAC t raw / full | -7.60 / -9.09 |
| Cumulative return (baseline) | **-35.89%** |
| Annualized return / vol / Sharpe / max drawdown | -4.51% / 12.48% / -0.307 / -53.41% |
| Costs / annualized turnover / trades | 297,758 CNY / 35.55x / 14,135 |
| Theoretical all-market EW cumulative / Sharpe | +56.93% / 0.314 |
| CSI500 price index cumulative / Sharpe | -1.97% / 0.104 |
| Random Top30 seed0 / matched random / high-vol control | -68.16% / -37.66% / -97.17% |
| BH-FDR IC tests | 15/15 significant q<=0.05 (highly correlated variants) |
| Quality gate / truncation test | FAIL (survivorship, delisting) / PASS (max diff 0) |
| Conclusions | Under frozen H1 rule (IC + quantile monotonicity ≥2/3 windows): **H1 NOT supported / partial evidence** (IC negative & H2 residual robust, monotonicity fails in all 3 windows); H3 NOT supported for frozen primary (net loss/underperformance, cost+turnover driven); longer windows better absolute but post-hoc, still below EW; all exploratory. See corrections addendum. |

Real baseline friction (18 items, classes A–G) is recorded in the baseline report and
mapped to fixes in `docs/PHASE8_4_1_CAPABILITY_AUDIT.md`.

## 2. Generic capabilities implemented (and acceptance-fix follow-up)

Thin wrappers over existing engines/registries (details `docs/PHASE8_4_1_DESIGN.md`):
- `quantlab doctor --json`; `data catalog|describe|quality`.
- `factor evaluate|neutralize|correlate` for arbitrary safe expressions + PIT controls.
- `lab backtest run|status|results|compare` (expression or Spec V2 YAML; next-open,
  costs, benchmarks, capacity, quality gate; experiment ingestion).
- `lab experiment create|fail|list|show|compare|reproduce|import-study` (immutable
  records + existing Run Manifest mirror).
- `lab report generate|inspect|export` (compact inspect; explicit `--full`).
- `lab quality validate|audit|bias-check` (machine-readable findings).
- `lab workspace init|show` (`artifacts/research/<id>/` scaffold + path guards).
- `capabilities --json` `agent_native_research` map; `tools list` 66 descriptors (was 43).

Post-acceptance generic fixes (driven by A/B/C findings; no task-specific logic):
1. **Reproduction evidence ingestion**: `reproduce_research` now writes canonical
   `artifacts/research/phase4_1/reproductions/<id>/reproduce_<mode>_<stamp>.json`; lab
   `experiment reproduce` also writes a workspace record; `lab quality
   audit|validate|bias-check` auto-discovers canonical/workspace/legacy evidence (plus
   `--reproduce-evidence` explicit paths) and reports `PASS` for
   IDENTICAL/NUMERICALLY_EQUIVALENT (or FAIL for differing evidence) instead of
   INCONCLUSIVE. Verified read-only against A/B/C acceptance artifacts:
   A `PASS NUMERICALLY_EQUIVALENT` (3 records), B `PASS NUMERICALLY_EQUIVALENT` (3),
   C `PASS IDENTICAL` (1).
2. **Matched-random control name collisions**: report keys are auto-disambiguated with
   deterministic match-variable/top_n/target suffixes instead of silently overwriting;
   collisions are recorded in `benchmark_validity.matched_random_key_collisions` and
   surfaced as `lab backtest results` warnings. Exact duplicate benchmark definitions
   now fail validation with an actionable `E_INVALID_SPEC` instead of being silently
   dropped.
3. **Sub-period index benchmark metrics**: root cause was `lab backtest results`
   assuming a `full` period key when reading `benchmark_validity.indices`; it now
   exposes all periods (`by_period`), primary period selection (`full` if present else
   first), explicit `available=false` + `reason` + `next_actions` when metrics are
   genuinely absent, and keeps index metrics from `benchmark_validity.indices`.
4. **Cost component reporting**: `summarize_result` now keeps
   `total_commission`, `total_stamp_duty`, `total_transfer_fee`, `total_slippage_cost`,
   `total_fees`, cost ratios and order counts in experiment metrics; `engine/report.py`
   populates `trading_cost` canonical + legacy keys with `components_available` /
   `components_note` and a `trading_cost_policy`; `lab backtest results` exposes
   `trading_cost` and policy. Missing components stay `null` with a reason, never
   zero-filled.
5. **CLI/discoverability**: `factor correlate` and `factor neutralize` support
   `--output`; `lab backtest status|results`, `lab experiment list|show`,
   `lab report inspect`, `lab quality validate|audit|bias-check` support `--output`;
   `operator describe` resolves benchmark names with a benchmark descriptor and
   actionable errors; `capabilities` adds `operator_names`, `field_names`,
   `benchmark_parameters`, `rebalance_frequencies`, `neutralization_controls`; default
   error envelopes carry code-specific `next_actions`.
6. **Spec V2 usability**: `portfolio.rebalance: every_n` (+ `--rebalance-every-n` in
   `lab backtest run`) is now accepted by Spec V2 (the underlying engine already
   supported it); `existing_factor(factor="...")` control syntax is normalized to the
   registered factor id in transformations/attribution with clearer unknown-control
   errors; actionability hints added for controls/benchmarks.

## 3. Skills (Stage 4)

- `skills/quantlab/SKILL.md` router + `references/{data-discovery,factor-research,
  backtesting,experiment-management,research-validation,research-report}.md`.
- Existing `quant-*` skills and `_shared/research-agent-core.md` updated with pointers
  (no duplicate workflows; no research conclusions in Skills; Claude/Codex compatible).
- Documented smoke examples are executed by an integration test on synthetic TEST DATA.
- Updated with acceptance lessons: benchmark config via capabilities (not `operator
  describe`), `--output` options, `every_n` rebalance, reproduction evidence discovery,
  cost component policy, matched-random collision warning.

## 4. Independent fresh-Agent acceptance sessions A–C (coordinator-run, preserved)

Deliverables (sanitized copies, JSON structure intact):
`docs/research/phase8_4_1/acceptance_{A_low_volatility,B_short_term_reversal,C_new_factor_research}.{md,json}`
and `docs/research/phase8_4_1/charts/acceptance_A_nav.svg`.
Acceptance ran on platform checkpoint `c93f117` (pre-follow-up fixes); raw artifacts stay
in the acceptance worktrees (not committed).

### Session runtime / effort (measured from acceptance JSONs)

| Session | Runtime | Model | Elapsed s | Tool calls | Failures | Auto recoveries | Human interventions | Source reads | Temp scripts | Token usage |
|---|---|---|---:|---:|---:|---:|---:|---|---:|---|
| A | Claude Code worker (Orca) | deepseek-reasoner (effort medium) | 1,823 | 112 | 10 | 4 | 0 | 0 | 2 temp files (JSON summarizer + SVG chart) | UNKNOWN |
| B | Claude Code worker (Orca) | deepseek-reasoner | 1,880 | 131 | 4 | 4 | 0 | 1 grep (engine source excerpts; no file opened) | 0 Python files; 4 probe YAML files + inline Python (JSON list has 2 descriptive entries) | UNKNOWN |
| C | Codex CLI | JSON: UNKNOWN (coordinator dispatch config label: gpt-5.6-luna, high; not in artifact) | 450 | 20 | 2 (shell/jq wrapper only) | 1 | 0 | 0 platform source (skills/docs read) | 0 | UNKNOWN |

### A — Low volatility (`acceptance_a_low_vol`)

- Raw acceptance JSON reports 62 engine expanded-experiment entries (17 main + 15
  subperiods + 1 controls + 28 walkforward + 1 failed spec-validation attempt retained).
  Actual lab workspace experiment record files on disk at `c93f117`: **21** (18 main
  [17 succeeded + 1 failed], 1 controls, 1 subperiods, 1 walkforward) because multi-period
  ingestion id collision at `c93f117` skipped later entries; fixed generically at HEAD
  (unique ids incl. period/engine id; ingestion errors surfaced). Research metrics below
  come from engine report/experiments JSON and are unaffected. See corrections addendum.
- Primary factor `rolling_std(daily_return, 20)` hash `766dd0f415bdf4aa`: coverage
  98.47%, weekly Rank IC **-0.0595** (HAC t **-7.60**, lag 4, ICIR -0.342, 510 dates,
  positive rate 37.1%), negative all years; decay peak 60d (-0.1168; lag-4 t -9.61;
  overlap-aware lag-12 recompute **t -7.70** from preserved series), 1d sign flip +.
- PIT neutralization: cap -0.0623 (t -8.54), float-cap -0.0622 (t -8.49), industry
  -0.0594 (t -7.71), liquidity -0.0409 (t -5.62), joint cap+industry+liquidity
  -0.0402 (t -8.19), joint+float-cap -0.0366 (t -7.80). H2 (explained by exposures)
  NOT supported; attenuation strongest from liquidity (-31.2%).
- Quantiles 5-group annualized [8.71%, 12.62%, 11.43%, 8.05%, -3.56%]; theoretical
  frictionless Q1−Q10 +0.253%/week, HAC t 1.82 (NOT executable).
- Pre-registered weekly Top30 next-open portfolio: **-35.89% cumulative, -4.51% ann,
  Sharpe -0.307, MDD -53.41%, costs 297,758 CNY, turnover 35.55x, 14,135 trades**
  (same as baseline). Longer windows: vol60 +34.20% cum / +3.10% ann / Sharpe 0.307 /
  MDD -33.08%; vol120 +50.40% / +4.32% / 0.405 / -24.05% (post-hoc view; still below
  theoretical EW +56.93% Sharpe 0.314; CSI500 -1.97%).
- Controls: random Top30 seeds -68.16% / -58.44% / -19.75%; size-matched -69.11%;
  liquidity-matched -45.11%; joint-matched -57.30% (dedicated seeds 11/12/13); high-vol
  -97.17%. Low-vol beats matched-random partly via lower turnover/costs but loses to
  theoretical EW/CSI500.
- Quality gate FAIL (survivorship, delisting; 11 WARN); EXPLORATORY; truncation PASS
  (preserved artifact max_abs_diff 1.4638e-13, tolerance 1e-5). Reproduce: cache
  IDENTICAL (1.127 s), full NUMERICALLY_EQUIVALENT (367.838 s, 136 nodes,
  numeric_diffs=[]). Under the frozen H1 monotonicity rule A's IC evidence is
  partial (monotonicity positive rate 0.492; Q2/Q3 > Q1) — see corrections addendum.
- Platform gaps reported: operator describe on benchmark names; factor correlate
  `--output`; control syntax rejected; matched-random name collision (3 seed0 entries
  collapsed to 1; recovered by dedicated controls seeds 11/12/13); sub-period CSI500
  metrics empty; cost breakdown null; style_exposure empty; audit reproducibility
  INCONCLUSIVE; FAIL-flagged tradable EW benchmark.

### B — Short-term reversal (`accept_b_reversal`)

- Raw JSON lists 34 experiment ids (24 main + 3 sub-period + 7 walk-forward, including
  10 engine `exp_*` entries) + 1 recorded failed frequency attempt
  (`attempt_every_5_frequency_ec5c7c13fe`); actual lab workspace experiment record files
  on disk at `c93f117`: **27** (25 main [24 succeeded + 1 failed], 1 sub-period, 1
  walk-forward); fixed at HEAD. A validation probe was recovered before execution.
- 20d reversal Rank IC weekly h20 **+0.0656** (HAC t **6.75**, lag 4, ICIR 0.458, 507
  dates, positive rate 66.1%); h5 +0.0516 (t 7.78); neutralized cap+industry+liquidity
  0.0509 (t 6.43), h5 0.0453 (t 7.78); peak around 10–20d; bootstrap t 6.71. Daily-h20
  lag-4 t 10.79 is overlap-inflated; overlap-aware lag-20 recompute is **7.09** (B
  disclosed the caveat).
- H2 tradable net edge **REJECTED**: baseline Top30 weekly **-87.14% cumulative,
  -19.16% ann, Sharpe -0.623, MDD -90.41%, costs 406,961 CNY (40.70% initial, ~6.8pp
  annualized drag), turnover 59.38x, 20,133 trades**; gross 0x -72.05% (-12.38% ann);
  cost multipliers: 0.5x -79.88%, 1x -87.14%, 2x -95.93%, 3x -98.75%; worse than all 5
  random Top30 seeds (-68.16% / -58.44% / -19.75% / -51.55% / -62.79%) and all 3
  randomized matched controls (-69.68% / -71.64% / -81.99%); deterministic matched
  -82.71%; low-vol control -35.89% best control; high-vol -97.17%.
- Frequencies: daily -98.62% / 140.36x / 698,869 CNY; weekly -87.14% / 59.38x /
  406,961; biweekly -84.69% / 36.04x / 246,563; monthly -70.29% / 20.69x / 126,957;
  quarterly -66.40% / 7.1x / 39,489 — all negative net and gross; no profitable
  frequency. `every_5` / arbitrary N rejected at checkpoint (now fixed as `every_n`).
- Quality gate FAIL (survivorship, delisting); audit PASS 13 / FAIL 2 / INCONCLUSIVE 1
  (reproduce) / WARN 10; report regeneration byte-identical; reproduce cache
  IDENTICAL, full NUMERICALLY_EQUIVALENT (596.5 s, 98 nodes, numeric_diffs=[]).

### C — Unadapted new factor (`acceptance_C_amount_surprise20`)

- Dynamically constructed unregistered expression
  `subtract(divide(amount, rolling_mean(lag(amount, 1), 20)), 1)`
  (AS20; expression hash `eac5f8e244adf25a`; `factor_id=null`; canonical AST
  `add(divide(amount, rolling_mean(lag(amount, n=1), window=20)), -1)`; no existing
  factors used; task-specific platform code = false; platform source reads = 0).
  Two lab workspace experiment records (primary + low-side control) match raw JSON 2 ids.
- Coverage 98.47% (8,968,064 valid / 9,107,799 eligible stock-days, 2,430 dates,
  mean 3,286.21 names/date; missing 1.53%); look-ahead truncation PASS.
- 5d Rank IC **-0.0331** (HAC t **-7.93**, ICIR -0.350); neutralized cap+industry
  Rank IC -0.0308 (t -8.23), mean IC -0.0147 (t -4.64).
- H1 (higher surprise → higher return) **REJECTED**: high-side backtest **-98.66%
  cumulative, -36.07% ann, Sharpe -1.83, MDD -98.66%, costs 228,674 CNY, turnover
  78.24x, 18,462 trades**; opposite-sign low-side control still -84.87% cumulative
  (-17.78% ann, Sharpe -0.738, costs 426,429 CNY). Strongly correlated with
  `volume_ratio_20` (mean rank 0.992). AS10/AS60 robustness diagnostics run.
- 2 experiment ids; reproduce cache IDENTICAL; quality audit/bias-check FAIL on
  survivorship/delisting; warnings disclose cost components not separately populated
  (fixed for new runs), capacity model-conditional, ST/suspension/limit/float gaps.

## 5. Measured verification & tests (feature branch)

Real warehouse smoke (data_dir `$HOME/quantlab/data`, worktree isolated artifacts):
- `quantlab doctor --json`: 11 checks, 0 failed, 1 warning (217 recorded gaps),
  data_version `dv_3d1780008440`.
- `quantlab data catalog --json`: 19 datasets, 217 gaps, schema columns/PK/partitions.
- `quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' --start
  2024-01-01 --end 2024-12-31 --decay-horizons 1,5 --check-lookahead --output ...`:
  measured at current HEAD 4.742 s engine (5.195 s wall), coverage 0.9963, RankIC
  -0.0663 (HAC t -2.33, 51 weekly dates), look-ahead PASS max diff 2.46e-15; output
  file **21,415 B** (envelope stdout 23,994 B) vs legacy `factor analyze` 281,546 B.
  Earlier 15,460 B figure came from a pre-fix log without lookahead; superseded.
- `quantlab data quality --json`: compact default **19,245 B** (validation warning
  checks reduced to counts, 8 gap/issue samples) vs **194,600 B** with `--full`
  (previously 175,828 B default).
- `quantlab factor neutralize --expression 'rolling_std(daily_return, 20)' --controls
  cap,industry,liquidity --start 2024-01-01 --end 2024-12-31`: measured at current HEAD
  (with PIT eligibility mask) RankIC -0.0673 (t -3.89); pre-eligibility value -0.0672
  (t -3.81) superseded.
- `quantlab factor correlate ...`: mean rank correlation 0.814 across 52 dates (now
  supports `--output`).
- `quantlab lab backtest run --expression 'rolling_std(daily_return, 20)'
  --research-id phase8_4_1_lab_smoke --start 2024-01-01 --end 2024-06-30 --top-n 10
  --benchmarks theoretical_equal_weight --warmup-days 200 --json`: completed in 10.3 s
  wall (engine 8.6 s), 1 experiment ingested, cumulative +5.28%, Sharpe 1.005, maxDD
  -6.09%, cost 26,095 CNY, gate FAIL (survivorship/delisting), look-ahead PASS.
- `lab report inspect` compact 14,466 bytes vs 3,754,192-byte `report.json` (~259x
  smaller; full JSON via explicit `--full`).
- `lab experiment import-study` baseline: 21 experiment records; `lab quality audit`
  reproduces gate findings (26 checks); `lab report inspect` FAIL gate headline only.
- Real smoke `lab backtest results`: cost policy present; new runs expose
  `total_commission`/`total_stamp_duty`/`total_transfer_fee`/`total_slippage_cost`;
  old pre-fix artifacts keep null component fields (rows may have
  `components_available`/`components_note` null; top-level `trading_cost_policy` explains
  that null means not tracked/not applicable, no zero-fill).

Automated tests on final feature branch:
- `tests/unit/test_phase8_4_1_lab.py` (11 tests) and
  `tests/integration/test_phase8_4_1_cli.py` (9 tests) cover envelopes, data version
  consistency, factor correctness (negation sign flip, determinism, PIT neutralization/
  eligibility/data-gap warnings, monotonicity fields, HAC overlap-aware lags and
  independent Newey-West/rank-IC numeric references), look-ahead PASS/FAIL, presence-only
  reproduction never PASS, latest-evidence ranking/provenance, append-only reproduction,
  multi-period/repeated-name ingestion unique ids and fields, payload-file roundtrip,
  workspace isolation/immutability, experiment CRUD/failure/reproduction evidence,
  matched-random collision/duplicate rejection, sub-period index benchmark results,
  cost components, `every_n`, `--output`, benchmark JSON parsing/dry-run side-effect
  freedom/stable error codes, report generate output formats, operator benchmark hints,
  compact data quality, read-only metadata non-mutation, documented Skill example
  execution, acceptance deliverables presence/sanitization.
- Full backend suite (round-2 fixes): **699 collected → 697 passed, 2 skipped**; ruff
  clean. Frontend untouched (no Web changes; Vitest/Playwright not rerun).

## 6. Before vs After optimization candidate comparison (measured only)

All figures are observed; UNKNOWN = not measured, N/A = not applicable. Before = Stage 1
baseline/platform at base `376949b` (before 8.4.1); After = acceptance A/B/C on
checkpoint `c93f117` plus feature-branch smoke measurements where stated.

### 6a. Platform capability surface (measured)

| Dimension | Before (baseline `376949b`) | After (8.4.1) | Delta / note |
|---|---:|---:|---|
| Agent tool descriptors (`tools list`) | 43 | 66 | +23 |
| Top-level env doctor | absent (`No such command`) | `doctor --json` 11 checks / 0 fail / 1 warn | new |
| Data catalog schema/coverage CLI | absent (`inspect` n_files only) | 19 datasets + schema/PK/ranges/gaps | new |
| Arbitrary expression evaluate CLI | only via Spec V2 YAML; `factor analyze` output 281,546 B | `factor evaluate` output 21,415 B (2024 smoke, current HEAD; envelope stdout 23,994 B) | ~13.2x smaller file |
| Report JSON for 21-experiment baseline | 3,754,192 B | `lab report inspect` 14,466 B | ~259x smaller |
| Compact experiment/report/reproduce records | study-level only | immutable experiment + reproduction + Run Manifest records | new |
| Acceptance fresh-Agent completion | not measured before | A: 62 engine entries / 21 lab records at c93f117; B: 34 ids+1 failed / 27 lab records; C: 2 / 2 | all completed; multi-period ingestion fixed at HEAD |
| Acceptance human interventions | not measured | 0 / 0 / 0 | measured |
| Acceptance token usage | not measured | UNKNOWN / UNKNOWN / UNKNOWN | never fabricated |
| Acceptance elapsed_s | baseline engine 195.048 s (single study) | A 1,823 s; B 1,880 s; C 450 s | different scope (multi-study acceptance) |
| Acceptance tool_calls | UNKNOWN | A 112; B 131; C 20 | measured |
| Acceptance failures / auto recoveries | baseline friction 18 items | A 10/4; B 4/4; C 2/1 | post-fix gaps addressed separately |

### 6b. Acceptance research outcome metrics (per session, not comparable as one strategy)

| Metric | A low-vol | B reversal | C amount surprise |
|---|---:|---:|---:|
| Research ID | `acceptance_a_low_vol` | `accept_b_reversal` | `acceptance_C_amount_surprise20` |
| Expression / factor | `rolling_std(daily_return, 20)` | `negate(pct_change(close, 20))` | `subtract(divide(amount, rolling_mean(lag(amount,1),20)),1)` |
| Expression hash | `766dd0f415bdf4aa` | `a21ccf111e79f215` | `eac5f8e244adf25a` |
| Primary Rank IC (HAC t) | -0.0595 (-7.60) | +0.0656 (+6.75) h20 | -0.0331 (-7.93) h5 |
| Neutralized Rank IC (t) | joint -0.0402 (-8.19) | cap+ind+liq +0.0509 (+6.43) | cap+ind -0.0308 (-8.23) |
| Look-ahead truncation | PASS (A artifact max diff 1.46e-13; tol 1e-5) | PASS (max diff 0) | PASS |
| Main strategy cumulative | -35.89% | -87.14% | -98.66% |
| Main strategy annualized | -4.51% | -19.16% | -36.07% |
| Sharpe / max drawdown | -0.307 / -53.41% | -0.623 / -90.41% | -1.83 / -98.66% |
| Costs CNY / turnover x | 297,758 / 35.55 | 406,961 / 59.38 | 228,674 / 78.24 |
| Theoretical EW / CSI500 cum | +56.93% / -1.97% | +56.93% / -1.97% | +56.93% / -1.97% |
| Quality gate | FAIL (survivorship, delisting; 11 WARN) | FAIL (survivorship, delisting) | FAIL (survivorship, delisting) |
| Failed experiments retained | 1 spec-validation attempt | 1 frequency enum attempt | 0 |
| Reproduce | cache IDENTICAL; full NUMERICALLY_EQUIVALENT | cache IDENTICAL; full NUMERICALLY_EQUIVALENT; report byte-identical | cache IDENTICAL |
| Audit reproducibility after fix | PASS (NUMERICALLY_EQUIVALENT, full) | PASS (NUMERICALLY_EQUIVALENT, full) | PASS (IDENTICAL, cache) |
| Conclusion | Frozen H1 rule NOT supported/partial (strong IC + H2 residual; monotonicity fails); H3 not supported | H1 predictive supported; H2/H3/H4 rejected | H1 rejected; no robust premium |

### 6c. Optimization candidates from acceptance friction (status measured)

| Candidate gap | Observed in acceptance | Fix status / measured verification |
|---|---|---|
| Reproduction evidence ingestion | A/B audit INCONCLUSIVE despite full NUMERICALLY_EQUIVALENT | **Fixed**; unit/CLI tests PASS; read-only A/B/C evidence discovery gives PASS (A/B NUMERICALLY_EQUIVALENT, C IDENTICAL) |
| Matched-random report key collision | A 3 seed0 configs → 1 preserved | **Fixed** auto-disambiguation + collision warning; exact duplicates now E_INVALID_SPEC; tests |
| Sub-period CSI500 metrics empty in results | A `lab backtest results` | **Fixed** `by_period` + primary period; explicit unavailable reason; tests |
| Cost components null | A/B/C report `trading_cost` null; B disclosed | **Fixed for new runs** metrics+report+results; old artifacts remain null+note; tests |
| CLI/discoverability | A operator describe benchmarks, correlate `--output`, control syntax | **Fixed** benchmark descriptor, `--output`, control normalization, capabilities listing, error next_actions; tests |
| Arbitrary `every_n` frequency | B `every_5` rejected | **Fixed** Spec V2 `every_n` + `--rebalance-every-n`; unit/CLI tests |
| OS-level sandbox/timeout/memory enforcement | not reported blocking A/B/C; known limitation | **Not fixed** (documented; directory isolation only, budget counts enforced) |
| Style exposure empty / attribution collinearity / nav_series normalization vs headline | A notes; B warnings | **Not fixed** (reporting/risk-model limitation documented; no fabricated fix) |
| FAIL-flagged tradable EW benchmark | A notes | **Not fixed** (by design tradable EW with 1M lots is cash-constrained; theoretical EW is market proxy; documented) |
| Real data gaps (ST SH/BJ, suspension/limit history, delisted float, impact) | A/B/C all report quality gate FAIL survivorship/delisting | **Not fixed** (source data gaps; honestly disclosed, never backfilled) |

## 7. Answers to the 10 final questions (honest, evidence-based)

1. **What did existing capabilities already cover?** The existing engines and CLIs
   covered safe factor expressions, PIT neutralization, next-open portfolio backtests
   with A-share costs/lots/T+1/delisting, benchmarks/controls, quality gates,
   deterministic reports and reproduction. All three fresh sessions completed real
   studies by composing these engines; C built an unregistered expression with zero
   platform source reads and zero task-specific platform code.
2. **How much manual work was needed?** Human interventions were **0** in A, B and C.
   Agents needed some recovery work: A 10 failures / 4 auto-recoveries / 2 temp scripts;
   B 4 failures / 4 auto-recoveries / 0 Python temp files (4 probe YAML files + inline
   Python; JSON list has 2 descriptive entries) + 1 grep; C 2 shell/jq failures /
   1 auto-recovery / 0 temp scripts. Token usage is UNKNOWN
   in all three (not exposed by runtime).
3. **Were there skill-only gaps?** Yes, discovered through real use and now fixed:
   benchmark names were not `operator describe` targets; control-expression syntax in
   Spec V2 vs `--neutralize` differed; `factor correlate` lacked `--output`; matched-
   random report keys collided; sub-period index metrics were hidden by a `full`-only
   lookup; cost breakdown fields were dropped; reproduction evidence was not ingested
   by quality audit; `every_n` rebalance was rejected in Spec V2. Remaining skill/docs
   gaps: risk-model style exposures/attribution limitations and the tradable-EW
   benchmark flag are documented limitations, not fixes.
4. **What generic tool gaps remain?** Directory isolation is not an OS sandbox;
   `timeout_seconds`/`memory_budget_mb` are validated/recorded but not hard-enforced;
   style/risk-model exposures and collinear attribution controls are not populated;
   `nav_series` first-day normalization differs from headline cumulative (documented);
   tradable EW tradable-lot benchmark is cash-constrained and flagged FAIL (by design);
   reproduction evidence in legacy artifacts outside canonical locations needs explicit
   `--reproduce-evidence` or auto-scan (A/B/C discovery verified read-only).
5. **What data gaps remain?** Quality gate still FAILs survivorship/delisting:
   2016+ delisted SH/SZ float shares are estimated overlay (253 zero/estimated), ST
   history is SZSE-only (SH/BJ unknown), historical suspension and limit-price history
   are missing (limit_status recent-only), PIT industry starts 2015-01-30 with limited
   early coverage, opening-auction volume/calibrated impact/delisting announcement
   dates are unavailable, and CSI indices exclude dividends. All sessions disclosed
   these; no backfill or fabricated repair.
6. **Could an unadapted/new factor be researched?** Yes — C constructed AS20 purely
   from a safe expression (`subtract(divide(amount, rolling_mean(lag(amount,1),20)),1)`,
   hash `eac5f8e244adf25a`), validated, evaluated, neutralized, backtested, controlled,
   audited and reproduced with no registered factor and no platform source changes.
   The result was a clear negative/null finding (H1 rejected; high-side -98.66%), which
   is a valid research outcome. (For the baseline low-vol study, under the frozen H1
   monotonicity rule the synthesis is "H1 NOT supported / partial evidence" even though
   the negative IC and H2 residual evidence are robust; see corrections addendum.)
7. **Was reproduction reproducible?** Yes at checkpoint `c93f117`: A cache IDENTICAL
   (1.127 s) and full NUMERICALLY_EQUIVALENT (367.838 s, 136 nodes, numeric_diffs=[]);
   B report regeneration byte-identical, cache IDENTICAL, full NUMERICALLY_EQUIVALENT
   (596.5 s, 98 nodes, numeric_diffs=[]); C cache IDENTICAL. After follow-up code
   changes, old caches are intentionally version-fingerprinted (a pre-fix smoke study
   re-ran as DIFFERENT, which is honest version drift, not hidden); new runs reproduce
   IDENTICAL/NUMERICALLY_EQUIVALENT and audit now ingests reproduction evidence.
8. **What look-ahead risks remain?** All A/B/C truncation tests passed (max abs diff 0 /
   look-ahead passed) and labels use execution-aware next-open entry; no 2026 tuning
   was used and 2016–2025 is consistently EXPLORATORY. Remaining risks are model/data
   usage risks, not hidden platform leakage: overlapping 5/20-day daily IC HAC t can be
   inflated (B disclosed non-overlap/primary weekly), metric choices across many
   variants require multiple-testing disclosure, and PIT status/industry gaps can
   misclassify names. Audit now checks look-ahead, split/OOS labeling, forward tuning
   and synthetic-as-real.
9. **Claude Code vs Codex experience?** Both completed real research. A/B (Claude Code,
   deepseek-reasoner) were exploratory and verbose: 112/131 tool calls, 1,823/1,880 s,
   10/4 failures with 4/4 auto-recoveries, 0/1 source reads, 2 temp scripts (A) / 0
   Python files + 4 probe YAML (B). C (Codex CLI) was much more concise: 20 tool calls,
   450 s, 2 wrapper-only failures, 1 auto-recovery, 0 platform source reads, 0 temp
   scripts, used Skills/docs only.
   Token usage is UNKNOWN for all; no claim of statistical performance superiority is
   made from n=1 per runtime.
10. **Top 3 issues for Phase 8.4.2?**
    1. **Data completeness / PIT remediation**: resolve or formally bound survivorship
       and delisting failures (official delisted floats, SH/BJ ST, suspension/limit
       history, delisting alignment) so quality gate can stop blocking every study.
    2. **Reproducibility & versioned evidence**: make reproduction records/version
       fingerprints explicit across code changes, support versioned cache/reproduce
       lineage and independent recompute in quality gates by default.
    3. **Execution realism & risk/benchmark reporting**: calibrated impact/capacity and
       liquidity limits, populated style/risk exposures and non-collinear attribution,
       clearer benchmark/cost contracts (tradable EW flag, nav normalization, cost
       component completeness).

## 8. Known gaps (unchanged honest limitations)

- Directory isolation (`artifacts/research/<research_id>/`) is **not** an OS-level
  security sandbox; only reviewed research code/controlled operators should run.
- `timeout_seconds` / `memory_budget_mb` in Spec V2 are validated/recorded but not
  hard-enforced; experiment/backtest count budgets are enforced.
- Acceptance evidence is from checkpoint `c93f117`; post-acceptance fixes were verified
  by tests and read-only evidence discovery, not by rerunning A/B/C (numbers preserved).
- Independent reviewers A–D completed: A/B/D PASS at `e018c64`, C PASS at `ebc1a3f`; final
  docs-only sign-off commit `20a44d8`; full suite at `ebc1a3f` 699 collected → 697 passed,
  2 skipped, ruff clean. Branch not merged to main (awaiting owner final review).


## 9. Review follow-up (A–D at cf32e6a)

Independent reviews A (quant correctness), B (agent UX), C (data/experiments), D
(platform architecture) returned FIX REQUIRED (0 P0). All P1s and actionable P2s were
fixed generically: presence-only reproduction is `PRESENCE_ONLY`/UNVERIFIED and never
PASS (provenance-validated; latest genuine evidence decides; append-only records);
multi-period/repeated-name experiment ingestion unique ids + surfaced errors/warnings;
HAC overlap-aware lag; monotonicity fields; eligibility mask in expression neutralization;
benchmark JSON parsing; report generate output formats; dry-run side-effect free; stable
error codes; read-only CLI paths no longer call `init()`/upsert/refresh; compact data
quality; payload-file merge; 0 stale example config; operator benchmark hints; audit
fallback key; failed-record counts; mirror errors; docs/corrections. Remaining gaps and
data limitations are unchanged (survivorship/delisting data gaps, OS sandbox/timeout
limits, risk/style exposures, tradable EW flag). Round-2/3 independent reviews completed:
A (quant) PASS at `e018c64`; B (Agent UX) PASS at `e018c64`; D (architecture) PASS at
`e018c64`; C (data/experiments) PASS at `ebc1a3f` after all documented read-only commands
were switched to non-initializing store access and residual P2s fixed. Raw acceptance/baseline
files unchanged; `main` remains `376949b` (not merged, pending owner final review).


## 10. Addendum — full (uncached) recomputation of acceptance C AS20 factor

Before merge, the user required a **full recomputation** reproduction of the acceptance C
AS20 factor (not cache IDENTICAL). Executed on platform HEAD `ad5b1de` + generic
comparison fix (current branch), using current branch code in the feature worktree, with
data dir `$HOME/quantlab/data` read-only and an **isolated temp copy** of the acceptance C
artifacts (original acceptance worktree/evidence untouched; verified by SHA-256 before
and after for `experiments.json`, `report/report.json`, and the lab baseline record).

```bash
TMP=/tmp/phase841_C_fullrepro_v2_20270101
uv run quantlab --data-dir $HOME/quantlab/data --artifacts-dir "$TMP/artifacts" \
  lab experiment reproduce acceptance_C_amount_surprise20__baseline --mode full --json
```

- **Isolation copy:** copied acceptance C workspace
  `artifacts/research/acceptance_C_amount_surprise20` (+ low control) and the full
  `artifacts/research/phase4_1/` tree (`engine.sqlite`, `lineage.sqlite`, `artifacts/`,
  `reproductions/`, study dirs) into `/tmp/phase841_C_fullrepro_v2_20270101/artifacts`;
  copied lineage artifact paths were rewritten to the temp copy (41 rows) so the copy is
  self-contained; copied workspace experiment artifact paths also point into the copy.
- **First full attempt at `ad5b1de`:** exit 1, `DIFFERENT`, `nodes_computed=27`,
  elapsed 47.247 s. All 17 baseline metric keys matched exactly (`numeric_diffs=[]`);
  the only diffs were 13 reproduced-only additive cost/order metric fields
  (`total_commission`, `total_stamp_duty`, `total_transfer_fee`, `total_slippage_cost`,
  `total_fees`, `buy_count`, `sell_count`, `order_count`, `rejected_order_count`,
  `order_rejection_rate`, `total_traded_notional`, cost ratios) absent from the older
  baseline record, compared as `None != value` by `engine/registry._compare_records`.
  Root cause: generic additive-schema comparison bug (new metric keys treated as missing
  baseline values). **Generic fix:** treat reproduced-only metric keys as
  `additive_fields` (`exact=false`, `within=true`) while baseline-only missing keys remain
  `DIFFERENT`; `additive_fields` is surfaced in the reproduce result. No cache hit was
  forced and original acceptance evidence was not altered.
- **Final result** (fresh isolated copy v2 after fix, exit 0):
  **classification `NUMERICALLY_EQUIVALENT`**, `identical=false`, `mode=full_uncached_recompute`,
  `verification_level=engine_reprobation`, `recomputation_performed=true`,
  **`nodes_computed=27`**, `nodes_cached=null`, `run_status=COMPLETED`,
  engine elapsed **45.764 s**, wall **46.72 s**, max RSS **13,932,134,400 B (~13,286.7 MiB)**;
  `diffs=[]`, `numeric_diffs=[]`, `additive_fields` = 13 additive metric fields;
  reproduced dir
  `/tmp/phase841_C_fullrepro_v2_20270101/artifacts/research/phase4_1/reproductions/acceptance_C_amount_surprise20/full/research/phase4_1/acceptance_C_amount_surprise20`.
- **Metric comparison vs original acceptance baseline** (all abs diff 0.0):
  annualized_return **-0.3606504378**, cumulative_return **-0.9866105458**, final_nav
  **13389.4542100068**, annualized_volatility 0.2299295843, Sharpe -1.8275194519, Sortino
  -2.3467405752, Calmar -0.3655392182, max_drawdown -0.9866258388, total_costs
  228673.7491299929, turnover_annualized 78.2449380915, trade_count 18462,
  dividends_received 10211.90334, avg_cash_weight 0.4064308659, avg_position_count
  20.4288065844, exposure 0.9938271605; 17/17 common baseline keys match exactly.
- **Why NUMERICALLY_EQUIVALENT not byte-IDENTICAL:** reproduced records include the 13
  additive cost/order metric fields introduced after acceptance and the report payload
  changed additively (cost components/policy); all baseline numbers are exact.
- Compact evidence JSON: `docs/research/phase8_4_1/acceptance_C_full_reproduction.json`
  (contains command, copy/isolation details, original hashes, first-attempt root cause,
  final metrics comparison; temp artifacts remain under `/tmp`, not committed).
- Full backend suite after fix: 699 collected → 697 passed, 2 skipped; `ruff check .`
  clean.
