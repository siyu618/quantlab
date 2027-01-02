# Validation check details and tolerances

## 3-way truncation / future perturbation

Cutoff(s) are **finite-support-aware**: a row is eligible as cutoff only when at least
`min_overlap=10` finite factor values exist at/before it and at least one finite value exists
after it; up to three cutoffs are chosen (nearest the midpoint, ~75% of finite support,
and the last finite-support row with a finite value after it). If no valid cutoff exists
the look-ahead checks FAIL ("look-ahead invariance NOT verified") instead of passing on
zero compared rows. The late-tail cutoff catches leaks that only activate in the final
quarter of finite support. Three executions are compared on every row `<= cutoff`:

1. **full history**: slice from warm-up start through the requested `end` date;
2. **truncated at cutoff**: identical rows up to `cutoff` (history is identical for all rows
   `<= cutoff`, so trailing-only factors must produce identical values);
3. **future-perturbed**: rows up to `cutoff` unchanged, rows after `cutoff` (up to
   `cutoff + 8` rows) multiplied by deterministic noise on price/volume/amount fields.

`truncation_check` requires `full == truncated == perturbed` on all rows `<= cutoff`
(aggregated over chosen cutoffs) and at least `min_overlap=10` finite values compared:
NaN-pattern identical, `atol=1e-8`, `rtol=1e-7`. `future_data_perturbation` requires
`full == perturbed` with the same minimum overlap. Evidence includes `max_abs_diff`,
`nan_pattern_mismatch`, up to 10 mismatch samples `{date, symbol, a, b}`, `cutoff_date`,
`rows_compared`, `cutoffs[]` (per-cutoff reports) and `min_overlap`.

Common failure causes: full-sample time statistics (`mean`/`std` over the whole slice),
backward shifts (`np.roll` with negative shift / future alignment), using the last row's
value, or non-trailing windows.

## Other tolerances

| Check | Comparison |
|---|---|
| `repeat_determinism` | same sample run twice: `atol=1e-10`, `rtol=1e-9`, `min_overlap=10` |
| `symbol_alignment` | reverse symbol order, un-permute, compare: `atol=1e-8`, `rtol=1e-7`, `min_overlap=10` |
| `reference_comparison` | factor vs independent reference on sample: `atol=1e-8`, `rtol=1e-6`, `min_overlap=10`; optional — missing/stub/unapproved reference is non-blocking WARN; reuse/mismatch/insufficient overlap FAIL |
| `duplicate_factor` | informational non-blocking WARN (policy `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`): heuristic mean cross-sectional Spearman rank correlation across dates (fallback pooled) on a finite-rich sample; exact match (`<=1e-12`) or `|rank_corr| >= 0.9999` → WARN with exact/pearson/rank/overlap evidence; `>= 0.95` → WARN; never FAIL/block; evidence propagated to validation record warnings and backtest lineage |

## Sample slices

- Small sample: the trailing `max(lookback*3 + 40, 80)`-row window with the most finite
  factor values (latest wins ties) and up to 10 symbols with the most finite values in that
  window (`_robust_sample_slice`). Used only for determinism, permutation, missing-value and
  reference checks so a factor with finite support outside the last rows is never compared
  on an all-NaN sample.
- Duplicate sample: finite-rich sample up to 160 rows × 30 symbols reusing the full-slice
  factor values (`_robust_duplicate_slice`); if still <10 finite values the duplicate check
  is a non-blocking SKIP with an explicit reason.
- Short history: recent `max(1, min(n_rows, lookback-1))` rows ending at the requested end
  × up to 3 symbols (`row_start = n_rows - rows`; exercises the trailing boundary).
- NaN injection: last 3 rows × half the sample symbols set to NaN in base price/volume/
  amount fields; execution must succeed without Inf.

## Data provider boundary

- Slices contain ONLY the declared `required_fields` as dense `[n_days, n_syms]` float64
  arrays (NaN for missing), calendar/symbol metadata, PIT eligibility mask, parameters and
  up-to-`end` dates. Forward-return labels are never included (`labels_included: false`).
- Factor computation and label-based evaluation (IC/RankIC/quantiles/turnover) run in
  separate processes/logic; evaluation is platform-side only.
- In the trusted-subprocess backend this boundary is **API-level**, not OS-enforced; an OS
  container backend (when verified available) mounts the slice read-only with no network.

## Lifecycle semantics

`DRAFT → VALIDATING → VALIDATED → RESEARCHED` (+ explicit `REJECTED` / `ARCHIVED` via the
SDK `append_lifecycle` API only; no CLI command). Executed validation appends `VALIDATING`
at the validation start timestamp, then `VALIDATED` if zero FAIL checks, or a forced
`VALIDATING` event with reason `validation FAILED (...)` (a failing re-validation of a
VALIDATED/RESEARCHED version also records `VALIDATING` with "previous VALIDATED state
superseded"). A successful factor evaluation run records `RESEARCHED` (exploratory
evaluation, never an alpha verdict) only from `VALIDATED`. Blocked preflight never mutates
lifecycle/metadata or writes validation evidence. Validation evidence is append-only
(`validation_records/val_<stamp>_<sha12>.json`); `validation.json` is the first executed
validation result (no registration placeholder; legacy null replaced once) and is immutable
once non-null; persisted record bodies carry `persisted: true`. Optional workspace
`tests/reference.py` / `tests/test_factor.py` may be absent; present-but-changed/extra
files yield ephemeral `CONTENT_MISMATCH` (`E_FACTOR_CONTENT_MISMATCH`, no persisted FAIL)
and are shown by `factor inspect` (`auxiliary_snapshot_mismatches`). Promotion into the
formal strategy library / paper trading is not implemented and intentionally forbidden
here.
