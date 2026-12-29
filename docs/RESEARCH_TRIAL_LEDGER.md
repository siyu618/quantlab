# Research Trial Ledger & Anti-Overfitting (Phase 6.7)

Code: `src/quantlab/phase6/ledger.py`; CLI: `quantlab ledger summary|budget [--json]`; storage `phase6.sqlite` tables `trial_events`, `trial_families`, `budgets`.

## What is recorded (append-only, idempotent event ids)
Event kinds: `hypothesis_proposed`, `hypothesis_rejected`, `parameter_tried`, `direction_tried`, `run`, `failure`, `pre_registration`, `conclusion_change`, `observed_interval`, `budget_blocked`.
Each event stores hypothesis_id, research_id, family_id, parameter, value, direction, status, observed_intervals, evidence_refs and metadata (parameters, reasons, old/new conclusions). Families aggregate trial_count, hypothesis_count, observed_intervals, pre_registrations; `family_trial_counts` reports cumulative attempts per research family. Conclusion changes record old→new and reason.

## Budget governance
`set_budget(scope, scope_id, max_hypotheses, max_experiments, max_configs, approved_by, note)`, `consume_budget(...)`:
- Exceeding any limit raises `BudgetExceeded` and stops new experiments; existing results retained.
- Raising an existing budget requires `approved_by` (manual approval); unapproved expansion raises `BudgetExceeded`.
- `budget_status` reports used/limit and utilization per scope (e.g., `autonomous_round:current` 5 hypotheses / 60 experiments planned; round-1 family budgets in configs). Pending/not-run items remain explicit.

## Statistical methods (assumption-checked)
- `newey_west_hac(series, lag, min_n=20)` → `INSUFFICIENT_EVIDENCE` when n<min_n; returns mean/SE/t and lag/stationarity assumptions.
- `bootstrap_mean(series, n_boot, block=1)` iid or block bootstrap percentile CI/p-value; insufficient when n<min_n.
- `permutation_test(series)` sign-flip/permutation p-value.
- `bh_fdr(pvals, alpha)` Benjamini-Hochberg q-values + significant count; discloses PRDS/correlated-trial caveat.
- `holm(pvals, alpha)` family-wise adjusted p-values.
- `effective_trials(returns_matrix)` computes mean |pairwise corr| and `N_eff = N / (1 + (N-1)*mean|rho|)`; requires T>=30, N>=2; **correlated trials are not independent** and N_eff is disclosed.
- `deflated_sharpe_ratio(returns, n_trials, trial_returns_matrix)` returns `INSUFFICIENT_EVIDENCE` if T<60 or n_trials<2; uses skew/kurtosis-adjusted SR variance, expected max SR under null, optional effective trials; returns DSR probability and significance flag.
- `pbo(returns_matrix, n_blocks=8, max_combinations=500)` CSCV-style block splits; `INSUFFICIENT_EVIDENCE` if T<60 or N<2 or invalid blocks; returns PBO, median logit OOS rank, assumptions.
- `extreme_event_diagnostic(returns, top_k)` ex-post flag for sensitivity to a few extreme days (used in critic/scenario tests).

## Observed interval tracking
Every pre-registration/run records viewed intervals (e.g., `2016-01-01..2025-12-31 (viewed history; exploratory)`); summary lists all observed intervals. 2016–2025 (plus loaded 2026) is never called pristine holdout.

## Tests
`test_trial_ledger_and_statistical_methods` covers HAC/bootstrap/block bootstrap/permutation/BH/Holm/DSR/PBO/effective-trials/extreme-event and insufficient-evidence branches. `test_trial_ledger_events_families_and_conclusion_changes` covers idempotent events/families/intervals/conclusion changes. `test_budget_governance_and_expansion_requires_approval` covers consume/limit/approved expansion. Synthetic scenario tests cover many random factors/BH false-discovery behavior and extreme event diagnostics.
