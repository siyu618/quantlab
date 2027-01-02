# Custom Factor SDK reference

## Metadata fields (metadata.yaml and class attributes)

| Field | Required | Notes |
|---|---|---|
| `factor_id` | yes | `^[a-z][a-z0-9_]{2,63}$`; must not collide with built-in/legacy factor ids or aliases |
| `factor_name` | yes | human-readable name |
| `factor_version` | yes | immutable version label; content hash changes with any execution-relevant change |
| `definition_type` | yes | `python` or `expression` |
| `description` | yes | what the factor measures |
| `mathematical_definition` | yes | exact formula/definition text |
| `required_fields` | yes | subset of platform PIT fields (see `capabilities --json`); python factors need at least one |
| `lookback` | yes | integer >= 1 trading days of trailing history needed |
| `frequency` | yes | only `daily` supported; others explicitly UNAVAILABLE |
| `parameters` | yes | JSON mapping of default parameters (validated by `validate_parameters`) |
| `direction` | yes | `higher_is_better` / `lower_is_better` / `two_sided` |
| `source_type` | yes | `AGENT_GENERATED` / `USER_DEFINED` / `EXPRESSION` / `PAPER_REPRODUCTION` (`BUILTIN` reserved) |
| `source_reference` | recommended | generation source (prompt/session/agent/person) |
| `author_type` | yes | `agent` / `human` / `platform` |
| `hypothesis` | optional | falsifiable hypothesis text |
| `expression` | expression only | safe expression text |

Stored per registered version (immutable): `code_hash` (sha256 of `factor.py` or expression
hash), `metadata_hash` (scheme 2: execution-relevant metadata
factor_id/version/type/fields/lookback/frequency/parameters/expression/direction/
source_type/source_reference/author_type; descriptive `factor_name`/`description`/
`mathematical_definition`/`hypothesis` excluded), `metadata_hash_version: 2`,
`content_hash_version: 2`, `content_hash` (combined), `dependency_version`,
`lifecycle_status`, `validation_status`, `validation_history`/`latest_validation_record`
(append-only evidence pointers), `created_at`, `research_id`. Pre-upgrade records without
`metadata_hash_version` are matched by either the scheme-2 or legacy (scheme-1) hash and
unchanged legacy content is accepted idempotently by `factor register`; legacy records do
not bind direction/source/author edits until a new version is registered. Versions are
ordered semantically (`1.10.0 > 1.9.0`, `2.0.0 > 2.0.0-rc1`; parsed numeric release tuple
with prerelease before release) so default `--version` resolves the highest release.

## FactorData

| Member | Description |
|---|---|
| `calendar` / `dates` | tuple of ISO date strings, warm-up rows first, ending at the requested `end` date |
| `symbols` | tuple of symbol ids (stable sorted order) |
| `n_days`, `n_syms` | grid dimensions |
| `field(name)` | dense float64 `[n_days, n_syms]`, NaN for missing; raises `KeyError` if not declared |
| `has_field(name)` | membership check |
| `fields` | mapping of declared field arrays (read-only in the runner) |
| `eligible` | bool `[n_days, n_syms]` PIT eligibility mask (universe filters) |
| `window_start_row` | first row inside the requested window (rows before are warm-up) |
| `parameters` | effective parameters (after `validate_parameters`) |

No forward-return labels, no file paths, no warehouse handles and no calendar dates after
`end` are provided. The input slice is bounded to `required_fields`.

## FactorContext

Attributes: `factor_id`, `factor_version`, `research_id`, `frequency`, `as_of`, `start`,
`end`, `lookback`, `parameters`, `data_version`, `warmup_rows`, `window_start_row`,
`direction`, `note`. Also supports `context["name"]` lookup and `context.as_dict()`.

## Output forms

Accepted return values from `compute(data, context)`:

1. `numpy.ndarray` of shape `(data.n_days, data.n_syms)`, numeric dtype.
2. `dict` with key `"values"` holding (1).
3. `polars.DataFrame` (or pandas DataFrame) with columns `date`, `symbol`, `value`
   (dates ISO/date, symbols must exist in `data.symbols`, duplicates rejected).
4. `dict` with lists `date`, `symbol`, `value`.

Non-finite results must be `NaN`. `+/-Inf` is converted to `NaN` by the runner and flagged
as a validation FAIL. Non-numeric output, wrong shape or unknown (date, symbol) rows fail
with `E_INVALID_OUTPUT`.

## Window / missing-value semantics

- Rolling computations must be trailing-only; value at row `t` may depend only on rows `<= t`.
- Missing inputs are `NaN`; handle them explicitly (e.g. require a minimum count in the
  window, otherwise return `NaN`). Never forward-fill from future data.
- Rows before `window_start_row` exist only as warm-up history; validation/most checks
  compare all rows, evaluation metrics use rows inside the requested window.

## Immutability and hashing

- `factor register` snapshots `factor.py` + `metadata.yaml` (+ workspace `tests/*`
  auxiliary files) into `versions/<version>/`. The snapshot files are read-only;
  re-registering different content under the same version fails with
  `E_FACTOR_VERSION_CONFLICT`.
- `factor restore --version V` restores `metadata.yaml`, `factor.py` (python) and the
  snapshotted `tests/*` files into the workspace (`restored_files` /
  `workspace_tests_restored`) without touching any registered version, run record or
  completed experiment.
- Workspace `tests/test_factor.py` / `tests/reference.py` are optional and bound to the
  version snapshot: absent files are not a mismatch; present-but-changed/extra files are
  `E_FACTOR_CONTENT_MISMATCH` from approval/test/validate/run and visible via `factor
  inspect` (`auxiliary_snapshot_mismatches`); validate returns ephemeral `CONTENT_MISMATCH`
  (no persisted FAIL).
- Validation evidence is append-only immutable: every executed validation writes
  `validation_records/val_<stamp>_<sha12>.json`; `validation.json` holds the FIRST executed
  validation result (no registration placeholder; legacy null replaced once) and a non-null
  `validation.json` is never overwritten, so completed studies pinning its sha256 stay
  reproducible after re-validation. Blocked preflight
  (`APPROVAL_REQUIRED`/`UNAVAILABLE`/`CONTENT_MISMATCH`) writes nothing.
- `factor diff --from-version A --to-version B` shows unified code diff + metadata field diffs.
- `REJECTED`/`ARCHIVED` lifecycle states are SDK-only (`append_lifecycle`); no CLI command.

## Related

- Validation checks: `skills/factor-validation/SKILL.md`
- Execution backend/approval: `skills/research-execution/SKILL.md`
- Expression language: `docs/FACTOR_EXPRESSION.md`

## Backtest integration (frozen values)

`factor run` saves long-format frozen values (`symbol,date,factor_value`) plus
`.meta.json` with lineage: `factor_id`, `factor_version`, `factor_run_id`,
`code_hash`, `metadata_hash`, `content_hash`, `data_version`, `parameters`, `as_of`,
`period`, `calendar`, `symbols`, `window_start_row`, `values_sha256`, `values_bytes`,
`computed_at`, `labels_included: false`. `lab backtest run --custom-factor` embeds this
lineage as an `external_factor` feature in the Spec V2 (`values_path`, `values_sha256`,
`values_meta_sha256`, `validation_evidence_path/sha256`, `lookahead` PASS, `approved`,
`approval_id`, `as_of`, `computed_at`), and the engine hash-verifies/aligns it without
executing factor code. Labels and portfolio analytics stay in the engine process.

## Test-mode reference staging

`factor test` stages `factor.py`, the workspace test file and (when present) the workspace
`reference.py` read-only into the test work dir; `from reference import compute_reference`
works in `tests/test_factor.py`. The reference and test file hashes are part of the approval
auxiliary hash check (editing either requires re-approval) and must match the registered
version snapshot (`E_FACTOR_CONTENT_MISMATCH` otherwise). The independent reference is
optional: missing/stub/unapproved reference is a non-blocking `reference_comparison` WARN
(it does not make `resource_limits` FAIL); reuse of `factor.py` or a numerical mismatch
FAILs. Validation duplicate detection vs built-ins is an informational/non-blocking WARN
(mean cross-sectional Spearman rank correlation on a finite-rich sample, exact replays
disclosed, not blocked). Quantile analytics label the actual forward horizon and mark
overlapping returns (`horizon_days > signal_spacing_days`) with non-overlapping
horizon-aligned period metrics rather than weekly portfolio returns.
