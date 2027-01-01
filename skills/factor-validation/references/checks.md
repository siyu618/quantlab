# Validation check details and tolerances

## 3-way truncation / future perturbation

Let `cutoff` be the midpoint of the requested in-window dates. Three executions are compared
on every row `<= cutoff`:

1. **full history**: slice from warm-up start through the requested `end` date;
2. **truncated at cutoff**: identical rows up to `cutoff` (history is identical for all rows
   `<= cutoff`, so trailing-only factors must produce identical values);
3. **future-perturbed**: rows up to `cutoff` unchanged, rows after `cutoff` (up to
   `cutoff + 8` rows) multiplied by deterministic noise on price/volume/amount fields.

`truncation_check` requires `full == truncated == perturbed` on all rows `<= cutoff`:
NaN-pattern identical, `atol=1e-8`, `rtol=1e-7`. `future_data_perturbation` requires
`full == perturbed`. Evidence includes `max_abs_diff`, `nan_pattern_mismatch`, up to 10
mismatch samples `{date, symbol, a, b}`, `cutoff_date`, `rows_compared`.

Common failure causes: full-sample time statistics (`mean`/`std` over the whole slice),
backward shifts (`np.roll` with negative shift / future alignment), using the last row's
value, or non-trailing windows.

## Other tolerances

| Check | Comparison |
|---|---|
| `repeat_determinism` | same sample run twice: `atol=1e-10`, `rtol=1e-9` |
| `symbol_alignment` | reverse symbol order, un-permute, compare: `atol=1e-8`, `rtol=1e-7` |
| `reference_comparison` | factor vs independent reference on sample: `atol=1e-8`, `rtol=1e-6` |
| `duplicate_factor` | informational non-blocking WARN (policy `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`): exact match (`<=1e-12`) or `|rank_corr| >= 0.9999` → WARN with exact/pearson/rank/overlap evidence; `>= 0.95` → WARN; never FAIL/block; evidence propagated to `validation.json` warnings and backtest lineage |

## Sample slices

- Small sample: last `max(lookback*3 + 40, 80)` rows and first `min(n_symbols, 10)`
  symbols. Used only for determinism, permutation, missing-value, short-history and
  reference checks.
- Short history: `max(1, min(n_rows, lookback-1))` rows × up to 3 symbols.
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

`DRAFT → VALIDATING → VALIDATED → RESEARCHED` (+ explicit `REJECTED` / `ARCHIVED`).
Validation PASS with zero FAIL checks records `VALIDATED`; a successful factor evaluation
run records `RESEARCHED` (exploratory evaluation, never an alpha verdict). Validation FAIL
keeps the factor outside `VALIDATED`. Promotion into the formal strategy library / paper
trading is not implemented and intentionally forbidden here.
