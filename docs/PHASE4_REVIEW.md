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

## 3. Final independent code + quant review
(Recorded after final branch state; see below.)
