# Research Discipline — Preventing Overfitting & Data Leakage

This document states the rules enforced in code and the rules agents/users must
follow when using the Phase 3 platform.

## 1. Sample contamination disclosure

Phase 2 already viewed full-market results for 2016–2025 (including the
2023–2025 out-of-sample split). Therefore **2023–2025 is NOT a pristine,
untouched out-of-sample set for any new hypothesis in Phase 3**. Every research
config records `research_stage` (`exploratory` or `confirmatory`) and the
`factor_summary.json` / `summary.md` / report state:

> Phase 2 的 2016–2025 结果已经被查看，2023–2025 不能称为完全未接触的独立样本外测试集。

All Phase 3 experiments are labelled `exploratory`. No parameters were tuned
on any period to improve returns; the frozen Phase 2 strategy configuration is
kept unchanged for replication, and risk filters are evaluated one variable at
a time against a no-filter reference.

## 2. Holdout / reserved set management

- A reserved holdout should be defined **before** a confirmatory study, stored
  outside the exploratory window, and never inspected while designing/tuning.
- `robustness.purged_splits` supports `in_sample_validation_oos`,
  `walk_forward` / `expanding` and `rolling_window` splits with purge and
  embargo:
  - purge removes training observations with `t + horizon ≥ test_start` (their
    H-day label window would touch the test period);
  - embargo shifts the test start by `embargo_days` trading rows.
- Tests assert every training label ends strictly before the test window.
- Holdout enforcement (implemented in `run_research`): a config may declare
  `holdout: {start: "YYYY-MM-DD", end: "YYYY-MM-DD"}` (or `"start..end"`).
  - `research_stage` must be `exploratory` or `confirmatory`.
  - `confirmatory` runs require an explicit holdout; otherwise the run fails
    (failed metadata is retained).
  - The analysis window must end strictly before `holdout.start`; overlapping
    windows are rejected.
  - The label buffer is capped so forward-return labels never use bars on or
    after `holdout.start`; the effective `label_end` is recorded in metadata.
  - This is a config-level guard, not a lock on warehouse updates: users/agents
    must still not sync/peek at reserved data. There is no automatic reservation
    of future data supplied later; the analysis-window buffer is used only for
    labels of the analysis window and its length is recorded
    (`label_buffer_days`).

## 3. No look-ahead / leakage rules

- Factor windows are strictly backward-looking (`shift`/`rolling` with
  `over("symbol")`, no negative shifts, no centred windows). Tests verify
  prefix invariance for all 39 factors in both `valid_observations` and
  `trading_days` modes.
- Forward returns are computed after factors, stored separately, and never
  enter factor inputs or universe construction.
- Preprocessing statistics are per date only (no full-sample mean/std/quantile);
  prefix invariance is tested.
- Execution-aware returns never use future knowledge to escape a loss: exit is
  a mark-to-market at the target date (see `STATISTICAL_METHODS.md` §1); a
  regression test guards against looking back to sell at an earlier price when
  the exit day is limit-down.
- Portfolios select on signal-date data only. Past observations of ST status,
  price, liquidity, listing age, volatility and trading gaps are point-in-time;
  future delisting/ST/suspension labels are used only for post-hoc attribution
  and are explicitly labelled.
- Phase 2 review (`docs/PHASE3_REVIEW.md`) independently verified signal
  timing, next-open execution, future-perturbation invariance, fee schedules,
  ledger/NAV identity, dividends, delisting settlement and suspension rules on
  real data.

## 4. Multiple testing & significance

- Daily IC series with overlapping H-day labels are serially correlated. We
  report naive t, Newey-West HAC t (lag H−1), non-overlapping t and optional
  block bootstrap; conclusions rely on the HAC/non-overlap evidence.
- Batch factor evaluation applies Benjamini-Hochberg FDR across the tested
  factors using the primary Rank IC Newey-West p-value and stores the p-value
  used, q-value and 5% rejection flag.
- Optional Deflated Sharpe Ratio accounts for number of trials, skewness and
  kurtosis when evaluating a strategy return series.
- Parameter sensitivity / all attempted factors must be recorded: every
  research run is persisted under `artifacts/research/<research_id>/`
  including failed runs (status failed + error + traceback) and all factors
  listed in the config. `quantlab research search` searches past hypotheses so
  a "new" idea can be checked against prior attempts.

## 5. Honesty rules

- Never invent data, metrics, coverage or test results. Synthetic fixtures are
  labelled `synthetic_test:*` and used only in tests/docs as such.
- Report observed losses as observed; do not tune parameters on out-of-sample
  data or change hypotheses to make results look good.
- Record data gaps and unavailable features (historical ST for SH/BJ,
  historical limit pools, historical market cap/industry, full suspension
  history) in outputs; unknown is not clean.
- Do not silently drop missing future returns: report missing ratios by
  horizon/year and show complete_case vs delisting_adjusted vs execution_aware.
- Delisted holdings are settled with a configurable haircut, never trapped at
  last price forever.
- Do not commit raw data or large experiment artifacts (`data/`, `artifacts/`
  are git-ignored); docs record only observed numbers with exact commands,
  data version and hashes.

## 6. Reporting checklist before quoting any number

1. State data version, window, universe, window mode, forward-return sample and
   return mode; record config hash / input hash / research id.
2. Report both statistical significance (with overlap correction) and economic
   magnitude; distinguish theoretical long-short from tradable long-only NAV.
3. Report coverage / missing ratios / stale-window counts and unavailable
   neutralisation.
4. State exploratory vs confirmatory and contamination disclosure.
5. For portfolio claims, use the Phase 2 engine backtest with costs, lots,
   limits, delisting settlement and benchmarks; do not present research
   forward-return labels as a tradable backtest.
