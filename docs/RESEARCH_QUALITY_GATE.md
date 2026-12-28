# Research Quality Gate & Independent Review

Code: `src/quantlab/agent/quality_gate.py`, `review.py`. CLI/function: quality gate runs as
workflow step `quality_gate` (artifact `quality_gate.json`); review via
`quantlab research review`.

## 20 checks
look_ahead, survivorship, selection, data_snooping, overfitting, train_test_leakage,
label_leakage, pit_availability, benchmark_validity, transaction_cost, liquidity,
capacity, delisting, corporate_actions, missing_data, multiple_testing, reproducibility,
target_vs_actual_portfolio, data_version_consistency, holdout_used_check.

Statuses: `PASS` / `WARNING` / `FAIL` / `INCONCLUSIVE` / `NOT_APPLICABLE`, each with
evidence/reason. Rules:
- Critical FAIL (look_ahead, survivorship, selection, train_test_leakage, label_leakage,
  pit_availability, benchmark_validity, reproducibility, data_version_consistency,
  holdout_used_check) sets `exploratory_allowed=false` and `formal_alpha_allowed=false`.
- `formal_alpha_allowed=true` only when overall status is `PASS` (all critical checks PASS)
  AND prospective validation exists; any WARNING/INCONCLUSIVE/FAIL keeps it false while
  exploratory disclosure with limitations may proceed (`exploratory_allowed=true` unless a
  critical FAIL).
- WARNING allows exploratory reporting with disclosure.
- Unavailable evidence/data = INCONCLUSIVE, never PASS.
- Historical failed studies cannot be deleted/hidden; all attempts recorded
  (`experiment_attempts`), BH-FDR across primary test family, `max_experiments` guard.

## Independent review protocol
Roles/protocols: Research Planner, Data Auditor, Quant Researcher, Risk Analyst,
Independent Reviewer (skills/protocols; not always 5 separate agents). Independent
Reviewer uses independent context when possible; checks hypothesis, data version,
parameters, code, splits, conclusions, statistics, failed experiments, cash/positions,
benchmark validity, counterexamples, and actively seeks disconfirming evidence. High
return/Sharpe/low MDD anomalies trigger extra data/implementation review. Verdicts:
`SUPPORTED` / `REJECTED` / `INCONCLUSIVE`. If independent agent unavailable, state stays
`pending-review`; no review record is fabricated.
