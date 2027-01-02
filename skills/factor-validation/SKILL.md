---
name: factor-validation
description: Run and interpret QuantLab unified factor validation for declarative expressions or custom Python factors. Use when checking output schema, NaN/Inf, coverage, constant/degenerate factors, determinism, symbol-order invariance, truncation and future-perturbation look-ahead checks, duplicate detection, independent reference comparison, or resource limits before evaluating a factor.
---
# Factor validation (unified, generic)

`quantlab factor validate` provides two modes:

```bash
# custom registered factor (expression or python)
uv run quantlab factor validate --research-id <rid> --factor-id <fid> [--version <ver>] \
  --start <start> --end <end> --warmup-days 400 --json

# inline declarative expression (no registration/workspace writes)
uv run quantlab factor validate --unified --expression '<safe expression>' \
  --start <start> --end <end> --json

# legacy expression complexity check remains unchanged when no unified flags are passed
uv run quantlab factor validate --expression '<safe expr>' --max-depth 6 --json
```

Expression factors run in the safe expression engine (no approval; an optional workspace
`tests/reference.py` is executed only when approved and is a non-blocking WARN otherwise).
Deleting optional `tests/reference.py` / `tests/test_factor.py` is allowed; a present
changed/extra auxiliary file yields ephemeral status `CONTENT_MISMATCH`
(`E_FACTOR_CONTENT_MISMATCH`, `persisted=false`, no persisted FAIL/lifecycle change).
Python custom factors require explicit review approval first on every backend
(`skills/research-execution/SKILL.md`); otherwise the command fails with
`E_APPROVAL_REQUIRED` and returns the exact approve command in `next_actions`. Blocked
preflight (`APPROVAL_REQUIRED`/`UNAVAILABLE`) is ephemeral: it never writes validation
evidence or mutates metadata/lifecycle. Executed validation evidence is append-only
immutable: a new `validation_records/val_<stamp>_<sha12>.json` per run; `validation.json`
is the first executed validation (no registration placeholder; legacy null replaced once)
and is never overwritten once non-null, so completed studies remain reproducible after
re-validation. Persisted record bodies carry `persisted: true`.

## Output

Every validation returns structured findings:

```json
{
  "status": "PASS | FAIL | APPROVAL_REQUIRED | UNAVAILABLE | CONTENT_MISMATCH",
  "passed": true,
  "summary": {"PASS": 18, "WARN": 1, "FAIL": 0, "SKIP": 0},  // 19 checks for Python; 18 for expression
  "failed_checks": [],
  "warning_checks": ["resource_limits"],
  "checks": [{"check_id": "...", "status": "PASS|WARN|FAIL|SKIP", "critical": true, "detail": "...", "evidence": {...}}],
  "executions": [{"execution_id": "...", "backend": "...", "isolation_claim": "...", "status": "..."}],
  "next_actions": ["..."]
}
```

`PASS` = zero FAIL checks (WARNs are disclosed, not hidden and are retained in the
validation record/backtest lineage; built-in duplicate disclosure and optional reference
WARNs are non-blocking). **18 checks for expression factors, 19 for Python factors** (adds
advisory `static_safety_scan`). Comparisons enforce a minimum finite overlap (`min_overlap=10`)
so all-NaN/disjoint-support arrays never produce a vacuous PASS; look-ahead cutoffs are
chosen where the factor has finite values on both sides, spanning midpoint, ~75% and the
late tail (no cutoff → FAIL "NOT verified").
A validation PASS is **not** an alpha verdict; history is EXPLORATORY. Lifecycle records
`VALIDATING` at validation start and moves `DRAFT → VALIDATING → VALIDATED` only when no
check FAILs; failing validations append a `VALIDATING` event with reason
`validation FAILED (...)` and set `validation_status=FAIL`.

## Checks performed

| check_id | What it verifies | Failure means |
|---|---|---|
| `metadata_contract` | factor metadata schema, id rules, supported fields/frequency, parameter schema | invalid definition |
| `dependency_code_version` | registered snapshot hash matches metadata code hash; dependency version recorded | tampering/mismatch |
| `input_fields` | declared fields exist in the platform PIT data provider and can be materialized | unsupported/unavailable field |
| `output_schema` | dense output aligns to (n_days, n_syms) grid; numeric dtype | wrong shape/type |
| `time_index` | calendar strictly increasing, unique, output aligned by date/symbol | index corruption |
| `nan_inf` | no +/-Inf in output (Inf must be NaN); NaN ratio reported | invalid values |
| `coverage` | finite factor coverage over eligible stock-days in window; zero → FAIL; <1% → WARN | empty/degenerate output |
| `constant_factor` | non-zero overall / cross-sectional variance | constant factor |
| `extreme_values` | distribution stats; |value| > 1e12 → WARN (never clipped) | inspected, not clipped |
| `missing_value_handling` | NaN injected into inputs; execution must complete without crash/Inf | crashes on missing data |
| `window_boundary` | slice shorter than lookback executes without crash/Inf | lookback edge crash |
| `repeat_determinism` | identical input run twice must match (tight tolerance) | nondeterministic factor (randomness without seed, race) |
| `symbol_alignment` | reversed symbol order must give identical aligned output | column-order dependence / alignment bug |
| `truncation_check` | 3-way compare on rows <= cutoff(s): full history vs truncated at cutoff vs future-perturbed after cutoff; cutoffs are finite-support-aware (finite values before and after; midpoint, ~75% and late-tail cutoff) | look-ahead / full-sample time-statistic leak, including late-tail leaks, or no valid cutoff (FAIL "NOT verified"; never vacuous PASS) |
| `future_data_perturbation` | perturbing rows after cutoff must not change prior values (same finite-support-aware cutoffs) | future data leak / insufficient overlap |
| `duplicate_factor` | heuristic mean cross-sectional Spearman rank correlation (fallback pooled) vs built-in factor library on a finite-rich sample | **non-blocking informational WARN** (exact/near built-in duplicate or corr >= 0.95, full evidence + policy `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`; does not block validation PASS or backtest; not a full-panel dedup) |
| `reference_comparison` | workspace `tests/reference.py` independent implementation vs factor on a finite-rich sample (must NOT import/load `factor.py`, incl. `importlib.import_module`) | FAIL on reuse, numerical mismatch or insufficient overlap; **WARN (non-blocking)** if no reference, unimplemented starter stub, or reference not completed/approved |
| `resource_limits` | executions within requested limits; enforced vs not-enforced disclosed (optional non-executed reference excluded; `tmp_quota_not_enforced` disclosed) | limit hit/timeout/failure |
| `static_safety_scan` | advisory import/pattern scan (Python only) | **advisory only, NOT a sandbox** |

## Recommended author workflow

1. Implement `compute` using trailing-only logic; handle NaN explicitly; return NaN (never Inf).
2. Write an independent reference in `tests/reference.py` implementing
   `compute_reference(data, context)` without importing `factor.py`.
3. Write `tests/test_factor.py` with a small synthetic contract test.
4. Register → reviewer approves → `factor test` → `factor validate`.
5. Read every FAIL/WARN detail and `samples` (date, symbol, values); fix; bump
   `factor_version`; re-register and re-approve; re-run validation.

## Honest limitations

- No check alone proves absence of look-ahead; checks are combined with the PIT slice
  boundary (only data up to the requested end date, no forward-return labels) and the
  execution backend.
- `duplicate_factor` compares against built-in factors on a finite-rich sample with a
  pooled/mean cross-sectional correlation heuristic; not a full-panel corpus dedup.
- Quantile analytics label the actual horizon (`<h>d forward returns`); for
  `horizon_days > signal_spacing_days` level metrics use non-overlapping horizon-aligned
  periods and are not weekly portfolio returns (spread HAC t stays overlap-aware).
- The static scan is advisory and cannot enforce filesystem/network restrictions; trusted
  subprocess is **not an OS sandbox** (see `skills/research-execution/SKILL.md`).
- `APPROVAL_REQUIRED` means validation did not execute; fix the approval rather than
  re-running repeatedly.

Reference: `references/checks.md`. Full workflow:
`skills/custom-factor-development/SKILL.md`.
