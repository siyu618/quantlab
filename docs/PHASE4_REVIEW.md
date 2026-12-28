# Phase 4 Review

## 1. Study-level independent reviews (independent agent contexts)

Both studies were reviewed by fresh-context independent reviewers instructed to be adversarial and read-only before recording anything via `quantlab research review --independent-context`.

### Study 001 (`study_001_low_amount`) — verdict **SUPPORTED** (reviewer `independent-review-subagent-001`)
- Central exploratory conclusion supported: low-amount 318.73% is not established as robust tradable independent Alpha; size/style/regime exposure dominates; statistical residual rank predictive power exists but does not translate into robust long-only Top30 portfolio.
- Findings raised and fixed:
  - P1 wording inconsistent with negative residual IC sign and matched-random evidence → conclusion rewritten: negative amount RankIC is sign-favorable for low-amount long; distinguish statistical residual predictive power (E mean −0.0498, HAC t −8.67 full / −5.94 aligned) from tradable portfolio robustness (E aligned 97.60% < EW 127.96% and G 137.65%; E active vs EW t 0.25 full / −0.81 aligned; F/F2 negative); matched random G does **not** replicate A (A−G full t −2.63 p 0.0086 q 0.017; aligned t −1.00).
  - P1 report §13 rolling Sharpe empty and answers regime null → fixed risk path; full-window rolling metric rewritten (no short-window scaling; old −197.8% impossible value removed; 12m median 15.20%, min −37.56%, max +131.12%, positive 72.0%; 36m median 48.98%, min −16.92%, max +140.75%, positive 89.4%).
  - P1 per-run `data_version`/`input_hash` missing and gate hid it → recorded per run (input_hash computed once via `_input_hash_portfolio`), cache check enforces match, gate treats missing run dv as INCONCLUSIVE.
  - P1 `formal_alpha_allowed=True` despite WARNING → now true only when overall PASS (all critical PASS) + prospective; `exploratory_allowed` separate; both studies show false/true.
  - P1 benchmark gate incomplete / tradable EW cash proxy → study audits A (PASS) and tradable EW (FAIL, avg cash 97.9%/98.1%) plus EW cross-validation; report/gate disclose tradable EW as cash-constrained reference not market benchmark.
  - P2 hypotheses mapping fixed (H0/H1–H5), failed/negative list expanded to 10 cells incl. core F/F2/random/tradable_ew, industry PIT text corrected (49 quarterly snapshots from 2015-01-30, ~99% known coverage), matched_random stats retained, G seeds 1/2 deterministic identical disclosed, label cutoff applied (2025-12-26 forward label excluded from label analyses), sign orientation documented.
- Revalidation: full rerun 224s fresh; report regenerated; QA warning status 10 PASS / 10 WARNING / 0 FAIL; 66 attempts; review embedded in report §22 and memory.

### Study 002 (`study_002_single_vs_multifactor`) — verdict **INCONCLUSIVE** (reviewer `independent-review-subagent-002`)
- Descriptive result reproducible (low_amount +235.03% vs C1 −15.71%/C5 +30.49%/Ridge +20.32%/LightGBM +5.03%), but "simple single factor beats ML" causal/statistical claim not robust.
- Findings raised and fixed:
  - P1 conclusion asserted causes contradicted by evidence (weak ML IC, untradable predictive power) → conclusion rewritten with explicit supported vs unsupported causes; unsupported: weak rank IC (ML 0.050–0.065 vs low_amount 0.058), untradable leakage (IC gap ~0; test finite-return names only caveat added), coverage differences, cost as main driver vs ML.
  - P1 theoretical→tradable gap confounded by holding-window/accounting convention → renamed `theoretical_to_tradable_gap`, explicit convention note (cache fwd next-open→close t+5 vs engine open→next-rebalance-open; independent reviewer recomputation 293.05% vs engine gross 294.55% for low_amount), not pure execution-constraint loss.
  - P1 cost/turnover not main driver → added cost-share computation (~3–18% of net gap vs ML; low_amount gross 294.6% < style-matched gross 312.7%).
  - P1 multiplicity/style-matched/min_total_cap caveats missing → BH-FDR across paired vs-low_amount tests (only C1 q=0.0178 among ML; C5 0.0555, Ridge 0.091, LGBM 0.078); low_amount vs engine EW HAC t 1.35 p 0.176; style-matched random p 0.309 insignificant; min_total_cap loses to all ML; random seeds −1.2/+1.1/+68.9/+22.4%; low_amount best-of-three post hoc disclosed.
  - P1 two EW baselines → labelled: independent theoretical_EW +127.96% vs cache-fwd-h5 universe EW +147.89% (332 cutoff-valid label weeks vs 333 engine weeks) with convention explanation.
  - P2 data cutoff violated for 2025-12-26 forward label → excluded from IC/quantile/theoretical analyses (engine trades through 2025-12-31); P2 run data_version/input_hash recorded and gate strict; P2 style-matched seed 1 == seed 0 deterministic disclosed; P2 churn softened (sorted distinct 12/13, Jaccard 0.634, core factors persistent, C1==C3 scores noted); P2 attempts accounting (27 attempts incl. bias/truncation), C5 truncation test PASS (max NAV diff 0.0), style exposure evidence fixed; all 10 engine model series + tradable EW audited (low_amount PASS, tradable EW FAIL disclosed).
- Revalidation: full rerun 108s fresh; report regenerated; QG WARNING 11 PASS / 9 WARNING / 0 FAIL, formal_alpha_allowed=false; review embedded.

## 2. Engineering checks
- `ruff check .` clean; full pytest suite passes (including all pre-existing tests + new Phase 4 unit/integration tests).
- Byte-identical report regeneration verified (`research report --study-id ...` twice sha256 match).
- `research reproduce --id` reports identical for both studies; `research compare` works.
- HTML inspected with headless Chrome screenshots (26 sections, offline, no external URLs).
- Old Phase 3.5 artifacts preserved; benchmark correction new version separated; warehouse untouched.

## 3. Final independent code + quant review (reviewer `abbbc671756f29421`, fresh context)

**Verdict: APPROVE_WITH_FIXES** — Phase 4 layer structurally sound, P0 benchmark correction real and independently cross-validated, both studies' core conclusions/caveats supported; fixes required before delivery.

### P1/P2 issues raised and fixed
- **Quality-gate FAIL never stopped workflow** → `step_quality_gate` now sets `blocking=True` on overall FAIL; workflow marks run `BLOCKED`, stops downstream steps, runner sets study `BLOCKED`; regression test added (`test_workflow_critical_gate_fail_blocks_downstream_and_marks_blocked`).
- **Workflow/StudyEngine cache invalidation, `--force`, `reproduce`** → new `agent/codefp.py` combines base implementation fingerprint with hashes of agent modules + CLI for workflow checkpoints; StudyEngine run cache includes engine/factor/data/execution fingerprint + study_common wrapper; `--force` clears study engine run cache and workflow checkpoints; `research reproduce` reports mode (`cache_replay` by default, `--fresh` recomputes); docs updated.
- **Fake parallelism/timeout** → workflow now executes independent ready steps concurrently with `ThreadPoolExecutor` when `max_workers>1`; regression test uses a 2-thread barrier proving concurrency; timeout remains explicitly documented as thread-level (worker thread may finish in background; no process isolation).
- **Dry-run mutates status** → runner only sets RUNNING after dry-run guard; dry-run leaves study status untouched.
- **Metadata/counts** → workflow records started_at, inputs/deps, recoverable flag; experiment count uses max per-step total (not sum) so runs table reports 66/27 instead of 130/51; review/report steps are non-cacheable so reviews are reflected.
- **Prospective guard & survivorship key** → `formal_alpha_allowed` requires overall PASS AND research_stage=PROSPECTIVE with prospective_protocol (EXPLORATORY always false); survivorship gate reads factor-audit `checks.survivorship.level` / `overall_level` / `severely_biased`.
- **`init` → edit → `register` broken** → `research init` scaffolds/validates without registering an immutable draft; DRAFT→REGISTERED identical-plan transition sets `registered_at`; integration test passes.
- **Review guards** → unique uuid review IDs, append-only INSERT (no replace), reject empty/unknown reviewer, non-independent reviews stay `pending-review`; tests updated.
- **Memory** → FTS kind filter applied to hits; `created_at` preserved on overwrite; missing historical relation key fixed (`phase3_2:capacity`) so import adds all 10 historical relations (DB now 10 historical relations; docs updated).
- **Tool contracts** → legacy raw-JSON tools marked `json_contract: legacy_raw_json`; `memory_duplicates` maps to `memory duplicates`; AGENT_TOOLS note.
- **Shadow** → cutoff required/read via `data_cutoff`/`input_cutoff`/`inputs_max_date`; MISSED records persisted write-once under `shadow_evaluations/missed/<cid>/<signal>.json`; docs clarify existing 2026-12-23 predictions predate new optional schema fields and are preserved (write-once) while evaluation normalizes required fields.
- **Report regeneration refresh** → `regenerate_report` rebuilds payload from current artifacts and refreshes `independent_review` from SQLite review registry; byte-identical regeneration preserved.
- **First-day benchmark/metric convention (quant P1)** → `index_benchmark` enters at first trading-day open (matches engine; includes first-day return; CSI500 2016–2025 −1.97% matching engine benchmark_index_metrics, previously +6.90% from close-base); `series_metrics` includes initial-capital→first-NAV return when `initial_nav` set and uses trading-day 252/N; independent theoretical EW vs engine cross-validation still PASS (cum diff 1.08%, mean daily diff 3.2e-6, corr 0.9999965; vol 24.64% vs 24.64%); benchmark correction artifacts/docs regenerated.
- **Stale hardcoded numbers (quant P1/P2)** → study_002 conclusion/cause/answers/attribution notes now derive from artifacts (no stale 154.64%/156.96pp/111.20pp/90.77pp/62.10pp/-32.27pp); study_001 report answers/memory derive residual IC t/mean and double-sort from artifacts; dead `execution_constraint_loss` key removed/renamed; docs refreshed.
- **Benchmark audit PASS with INCONCLUSIVE / fabricated fallback** → overall returns INCONCLUSIVE if any check inconclusive; compact-artifact fallback no longer invents cash=1/positions=0; study audit date alignment compares against expected period start/end (2016-01-04 / 2019-07-08 .. 2025-12-31).
- **Docs** → README/CLAUDE experiment counts corrected (65 unique runs/66 attempts; 27/27), research 002 table/coverage/excess numbers corrected, research 001 IC/double-sort numbers corrected, PHASE4_RESULTS series_metrics/shadow/relations statements corrected, DESIGN removed nonexistent studies.py, RESEARCH_MEMORY relations count corrected to 10 historical relations.

### Revalidation after fixes
- Full tests: **377 passed, 1 skipped**; `ruff check .` clean.
- Benchmark correction rerun (`--force`): theoretical EW +56.93% (ann 4.78%, vol 24.64%), CSI300 +24.27%, CSI500 −1.97%, CSI1000 −28.33%, CSI2000 −0.24%, cross-validation PASS, A3/A4 audit FAIL, capital sweep (cached checkpoints) unchanged 10万–10亿.
- Both studies rerun with final code and review records embedded; reports regenerated with byte-identical verification; shadow evaluate 8 BACKFILLED + 8 MISSED (0 TRUE_PROSPECTIVE), missed records persisted.
