# Custom Factor SDK (Phase 8.4.2)

A generic, workspace-scoped way for a user or Agent to define a new research factor
**without editing QuantLab core source**. Two definition paths share one metadata
contract, one validation pipeline, one execution record format and one evaluation
analytics path:

| Path | Definition | Execution | Approval |
|---|---|---|---|
| `EXPRESSION` | safe expression from `docs/FACTOR_EXPRESSION.md` (`metadata.expression`) | in-process `engine.expressions` (no Python eval) | not required |
| `PYTHON` | `factors/<factor_id>/factor.py` defining `class Factor(CustomFactor)` | reviewed-code execution backend (`docs/RESEARCH_EXECUTION.md`) | explicit content-hash approval required on **every** backend in this phase (fail-closed; even a verified container backend requires approval) |

Custom factors are **research assets** stored under
`<artifacts>/research/<research_id>/factors/<factor_id>/`. They never enter the
built-in `FactorRegistry`, the paper-trading strategy library or any formal account.
Promotion to a formal strategy is intentionally not implemented/forbidden in this phase.

## Workspace layout

```text
artifacts/research/<research_id>/
  manifest.json  hypothesis.md  plan.json
  factors/<factor_id>/
    metadata.yaml            # working metadata (edit before register)
    factor.py                # working Python definition (python path)
    versions/<version>/
      metadata.json          # immutable snapshot metadata + hashes (lifecycle/validation latest pointer/history fields mutable)
      factor.py              # read-only code snapshot (python) or expression.json
      validation.json        # FIRST executed validation result; no null placeholder at registration; immutable once non-null (legacy null upgraded once)
      validation_records/    # append-only immutable executed validation records (val_<stamp>_<sha12>.json)
      tests/                 # snapshotted workspace tests/reference at registration (bound at approval/execution)
      runs.json              # append-only run index
      reproductions.json     # append-only reproduction records
      lifecycle.json         # append-only lifecycle events
      values/<run>.parquet   # saved factor values (long: symbol,date,factor_value)
      values/<run>.meta.json # grid alignment metadata
  tests/test_factor.py  tests/reference.py     # or test_<fid>.py / reference_<fid>.py
  configs/ runs/ metrics/ reports/ logs/ experiments/ execution/
```

Directory isolation is **not** an OS sandbox (see `docs/RESEARCH_ISOLATION.md`). Formal
data, paper/forward DBs, frozen signals and completed experiments are never written.

## Metadata contract

`metadata.yaml` fields (normalized; see `lab/custom_factor.py:validate_factor_metadata`):

| Field | Required | Description |
|---|---|---|
| `factor_id` | yes | `^[a-z][a-z0-9_]{2,63}$`; must not collide with built-in/legacy factor ids/aliases |
| `factor_name` | yes | display name |
| `factor_version` | yes | version label; content hash covers execution-relevant changes |
| `definition_type` | yes | `python` or `expression` |
| `description` | yes | what the factor measures |
| `mathematical_definition` | yes | exact formula/definition text |
| `required_fields` | yes | subset of platform PIT fields (`capabilities --json`); python needs ≥1 |
| `lookback` | yes | integer ≥ 1 trailing trading days |
| `frequency` | yes | `daily` only (others explicitly UNAVAILABLE) |
| `parameters` | yes | JSON mapping of default parameters |
| `direction` | yes | `higher_is_better` / `lower_is_better` / `two_sided` |
| `source_type` | yes | `AGENT_GENERATED` / `USER_DEFINED` / `EXPRESSION` / `PAPER_REPRODUCTION` (`BUILTIN` reserved) |
| `source_reference` | recommended | generation source (prompt/session/agent/person) |
| `author_type` | yes | `agent` / `human` / `platform` |
| `hypothesis` | optional | falsifiable hypothesis text |
| `expression` | expression only | safe expression string |

Registered version record (`versions/<ver>/metadata.json`) adds: `code_hash` (sha256 of
`factor.py`, or expression hash), `python_code_hash`, `metadata_hash`
(factor_id/version/type/fields/lookback/frequency/parameters/expression/**direction/
source_type/source_reference/author_type**), `metadata_hash_version: 2`,
`content_hash_version: 2`, `content_hash` (combined),
`dependency_version`, `lifecycle_status`, `validation_status`, `validation_passed`,
`latest_validation_record`/`latest_validation_sha256`/`latest_validated_at`,
`validation_period`, append-only `validation_history`, `created_at`, `registered_at`,
`research_id`, `registry_scope`.

`metadata_hash` (scheme 2) includes `direction`, `source_type`, `source_reference` and
`author_type` (changing any of them requires a new registered version and invalidates
approval) and deliberately excludes descriptive prose (`factor_name`, `description`,
`mathematical_definition`, `hypothesis`) plus timestamps/status fields, so cosmetic prose
edits do not change the hash.

**Version/hash compatibility (pre-upgrade workspaces).** Versions registered before the
scheme-2 change (commit `f936a83`) stored a scheme-1 `metadata_hash`/`content_hash` that
excluded `direction`, `source_type`, `source_reference` and `author_type`. Records without
a `metadata_hash_version` marker are verified against either the recomputed scheme-2 hash
or the scheme-1 (legacy) hash, and an unchanged workspace whose legacy content hash matches
is accepted by `factor register` as the same immutable version (no conflict); `restore`
returns a matching state and approval/test/validate/run/inspect keep working. Limitation
for such legacy records: edits to the four fields that scheme 1 did not hash are not
detected until a new version is registered. Acceptance workspaces were not modified.

## Python SDK

```python
from quantlab.lab.custom_factor import CustomFactor, FactorContext, FactorData

class Factor(CustomFactor):
    factor_id = "my_factor"
    factor_name = "My factor"
    factor_version = "1.0.0"
    description = "..."
    mathematical_definition = "..."
    required_fields = ("daily_return", "amount")
    lookback = 20
    frequency = "daily"
    parameters = {"window": 20}
    direction = "higher_is_better"
    source_type = "AGENT_GENERATED"
    source_reference = "session/prompt id"
    author_type = "agent"

    def validate_parameters(self, parameters):
        p = dict(self.parameters); p.update(parameters or {})
        return p  # raise ValueError on invalid values

    def compute(self, data: FactorData, context: FactorContext):
        ...
```

Class attributes must match `metadata.yaml` (core fields hashed); mismatches fail with
`E_METADATA_MISMATCH` at execution. `FactorData` exposes: `calendar`/`dates` (tuple of ISO
strings, warm-up first, ending at requested `end`), `symbols`, `n_days`, `n_syms`,
`field(name)` (dense float64 `[n_days, n_syms]`, NaN missing; `KeyError` if undeclared),
`has_field(name)`, `fields`, `eligible` (bool PIT mask), `window_start_row`, `parameters`,
`data_version`. `FactorContext` exposes `factor_id`, `factor_version`, `research_id`,
`frequency`, `as_of`, `start`, `end`, `lookback`, `parameters`, `data_version`,
`warmup_rows`, `window_start_row`, `direction`, `note`.

Accepted outputs: dense float `np.ndarray (n_days, n_syms)`; `{"values": array}`;
DataFrame (polars/pandas) with `date, symbol, value`; dict of lists `date,symbol,value`.
Return `NaN` for missing; `+/-Inf` is converted to NaN and flagged by validation as FAIL.
Only trailing information may be used; forward-return labels are never provided.

## CLI reference

All commands support `--help`, `--json` (Phase 4 envelope with `success`, `status`,
`run_id`, `data_version`, `summary`, `metrics`, `warnings`, `errors`, `artifacts`,
`next_actions`) and stable error codes. Global options precede the subcommand.

```bash
uv run quantlab research workspace create --research-id <rid> --question "<q>" --hypothesis "<h>" --json
uv run quantlab research workspace inspect --research-id <rid> --json

uv run quantlab factor init --research-id <rid> --factor-id <fid> --definition-type python \
  --name "<n>" --description "<d>" --formula "<definition>" \
  --required-fields daily_return,amount --lookback 20 --parameters '{"window": 20}' \
  --source-type AGENT_GENERATED --source-reference "<source>" --json
# or: --definition-type expression --expression '<safe expr>' --required-fields daily_return

uv run quantlab factor register --research-id <rid> --factor-id <fid> [--version <ver>] --json
uv run quantlab factor test --research-id <rid> --factor-id <fid> [--version <ver>] --json
uv run quantlab factor validate --research-id <rid> --factor-id <fid> [--version <ver>] \
  --start <start> --end <end> --warmup-days 400 --json
# unified inline expression validation (no registration): add --unified --expression '<expr>'
uv run quantlab factor run --research-id <rid> --factor-id <fid> [--version <ver>] \
  --start <start> --end <end> --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 \
  --frequency weekly --top-n 30 --direction ascending --min-names 30 --json
uv run quantlab factor inspect --research-id <rid> --factor-id <fid> [--version <ver>] --json
uv run quantlab factor versions --research-id <rid> --factor-id <fid> --json
uv run quantlab factor diff --research-id <rid> --factor-id <fid> --from-version A --to-version B --json
uv run quantlab factor restore --research-id <rid> --factor-id <fid> --version V --json
uv run quantlab factor reproduce --research-id <rid> --factor-id <fid> [--run-id <run_id>] --json

# generic portfolio backtest of the validated frozen factor values
uv run quantlab lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid> \
  --factor-version <ver> --factor-run-id <run_id> --research-id <study_id> \
  --start <start> --end <end> --horizon 5 --top-n 30 --rebalance weekly --max-weight 0.10 \
  --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n \
  --robustness '[{"parameter":"portfolio.top_n","values":[20,50]}]' \
  --variations '[{"name":"monthly","overrides":{"portfolio":{"rebalance":"monthly"}}}]' --json
uv run quantlab lab backtest results --id <study_id> --json
uv run quantlab lab report inspect --id <study_id> --json
uv run quantlab research reproduce --id <study_id> --mode cache_verification --json
uv run quantlab research reproduce --id <study_id> --mode full --json
```

`--factor-research-id` defaults to `--research-id`; when the factor workspace and the
backtest study share an id the commands are shorter. `--factor-run-id` defaults to the
latest recorded factor run whose frozen values cover `--start..--end` on the current
`data_version`. The backtest requires factor validation `PASS` (including
`truncation_check` and `future_data_perturbation`) and runs through the existing generic
Spec V2 engine (PIT universe, neutralization, next-open/lots/T+1/costs, EW/CSI500/random
control/matched-random benchmarks, robustness/variations expansion, immutable lab
experiment records, deterministic report). `lab experiment reproduce`/`research reproduce
--mode full` recomputes the approved factor code through the controlled backend and
re-executes the engine in an isolated directory; `--mode cache_verification` hash-verifies
the frozen values/lineage and uses engine caches (no factor code execution).

Execution-related options on `test/validate/run/reproduce`: `--backend auto|trusted_subprocess|isolated_container`,
`--timeout SECONDS`, `--memory-mb MB`, `--cpu-cores N`, `--max-output-bytes BYTES`.
`factor run` supports `--save-values/--no-save-values` and `--output PATH`.

`resource`-style error codes: `E_FACTOR_NOT_FOUND`, `E_FACTOR_NOT_REGISTERED`,
`E_FACTOR_EXISTS`, `E_INVALID_FACTOR_METADATA`, `E_INVALID_FACTOR_ID`,
`E_FACTOR_VERSION_CONFLICT`, `E_FACTOR_VERSION_NOT_FOUND`, `E_FACTOR_VERSION_MISMATCH`,
`E_FACTOR_CONTENT_MISMATCH`, `E_INVALID_EXPRESSION`, `E_FACTOR_SYNTAX_ERROR`,
`E_APPROVAL_REQUIRED`, `E_APPROVAL_INVALID`, `E_BACKEND_UNAVAILABLE`, `E_INVALID_BACKEND`,
`E_FACTOR_VALIDATION_FAILED`, `E_FACTOR_TEST_FAILED`, `E_FACTOR_EXECUTION_FAILED`,
`E_EXECUTION_BUSY`, `E_EXECUTION_NOT_FOUND`, `E_FACTOR_RUN_NOT_FOUND`,
`E_WORKSPACE_NOT_FOUND`, `E_METADATA_MISMATCH` (runner), `E_INVALID_OUTPUT` (runner),
`E_REFERENCE_MISSING`, `E_TEST_FILE_MISSING`.
CLI-only commands without an agent tool descriptor: `factor versions`, `factor diff`,
`factor restore`, and `research execution list` (the 13 Phase 8.4.2 tool descriptors are
listed in `docs/AGENT_TOOL_CATALOG.md`; total 79 descriptors).

## Run artifacts & experiment records

`factor run`:
1. Builds the PIT slice up to `end` (declared fields only, no labels) and executes
   (expression in-process; Python via backend after approval).
2. Evaluates with the shared analytics (`factor_tools.evaluate_dense_on_panel`: coverage,
   Rank IC/IC/HAC/ICIR by horizon, decay, quantiles/monotonicity, turnover, warnings).
3. Persists result JSON under `<ws>/metrics/factor_<fid>_<ver>_<stamp>.json` (written after
   experiment creation so it includes `experiment_id`, `run_id`,
   `lifecycle_updated_to_researched`, `artifacts`, `next_actions` and warnings; `--output`
   writes the same self-describing payload), optional long-format values parquet under the
   version directory, and an immutable experiment record
   (`lab/experiment_tools.create_experiment`, mirrored to the Run Manifest) with
   `factor_id`, `factor_version`, `factor_code_hash`, metrics, artifacts and EXPLORATORY
   conclusion.
4. Appends the run to `versions/<ver>/runs.json`.
5. Advances lifecycle `VALIDATED → RESEARCHED` only when the latest validation passed; a
   `RESEARCHED` status means "evaluated as exploratory", never an alpha verdict. Negative
   or weak results are reported as observed and retained.

`factor reproduce` recomputes the recorded run (same code snapshot, parameters, period,
current data version; warns on data-version mismatch), first verifies the saved values
manifest **before parsing the parquet** (saved parquet sha256 vs `meta.values_sha256`,
saved `window_start_row` vs the lineage-derived window, identity hashes) — a manifest
mismatch can never classify `IDENTICAL` and yields `DIFFERENT` with `manifest_issues`;
truncated/corrupt parquet is reported as structured `DIFFERENT` with
`saved_values_parquet_unreadable` / `parse_error` (parse is skipped when the sha already
mismatches) and unreadable/corrupt values meta yields structured `MISSING_ARTIFACT` — then
compares saved values (restricted to recorded in-window rows) and headline metrics, and
classifies `IDENTICAL` (exact), `NUMERICALLY_EQUIVALENT` (atol 1e-8 / rtol 1e-7),
`DIFFERENT`, or `MISSING_ARTIFACT`; the record is appended to `reproductions.json`.
`research reproduce --mode cache_verification` for external-factor studies also returns a
structured classification when frozen values are missing/tampered/corrupt
(`MISSING_ARTIFACT`/`DIFFERENT`/`FAILED` with `reason`/`error_code`) instead of an uncaught
compile error.

## Lifecycle

`DRAFT → VALIDATING → VALIDATED → RESEARCHED` (plus explicit `REJECTED` / `ARCHIVED`
states supported only by the SDK `append_lifecycle` API — no CLI command exists for them
in this phase). Registration creates `DRAFT`. Executed validation records `VALIDATING` at
the validation start timestamp and then `VALIDATED` (all checks passed) or appends a
`VALIDATING` event whose reason is `validation FAILED (...)` (keeping the factor out of
`VALIDATED`; a failing re-validation of a previously VALIDATED/RESEARCHED version records
`VALIDATING` with a "previous VALIDATED state superseded" reason and sets
`validation_status=FAIL`). Blocked preflight attempts (`APPROVAL_REQUIRED`/`UNAVAILABLE`)
are ephemeral: they never write validation evidence or mutate metadata/lifecycle. A
present-but-changed/extra workspace tests/reference snapshot mismatch is also a blocked
preflight (`status=CONTENT_MISMATCH`, `persisted=false`; CLI `E_FACTOR_CONTENT_MISMATCH`)
and likewise persists no FAIL record or lifecycle change. Validation evidence is
append-only: every executed validation writes a new immutable
`validation_records/val_<stamp>_<sha12>.json`; `validation.json` is the legacy copy of the
FIRST executed validation record (registration writes no placeholder; a legacy `null`
placeholder from pre-fix registration is replaced exactly once), and any non-null
`validation.json` is never overwritten, so completed studies pinning its sha256 keep
verifying/reproducing after later re-validations. `metadata.json` keeps
`validation_status`/`latest_validation_record`/`validation_history`. The persisted record
body carries `persisted: true` when written. Events are append-only in `lifecycle.json`.
Validation never proves alpha; a single return is never used to mark a valid alpha.

## Asset queries (`factor inspect`)

Returns: metadata/version snapshot, all versions (hashes, lifecycle, validation status),
lifecycle events, validation summary/failed checks, latest reproduction + history,
runs, latest metrics, linked experiments (experiment_id, status, factor_code_hash,
metrics), correlated-factor rank correlations from the duplicate-factor check, generation
source (source_type/source_reference/author_type/research_id/hypothesis), whether working
files match the registered version, and the explicit statement that formal promotion is
not implemented.

## Portfolio backtest integration (frozen values)

Python custom factors (and expression custom factors) drive the **same generic portfolio
backtest engine** as built-in/expression features through frozen factor values:

1. `factor validate` must PASS (including `truncation_check` and
   `future_data_perturbation`).
2. `factor run` records frozen long-format values (`symbol,date,factor_value`) + metadata
   with lineage (`factor_id`, `factor_version`, `factor_run_id`, `code_hash`,
   `metadata_hash`, `content_hash`, `data_version`, `as_of`, `computed_at`, `period`,
   `calendar`, `symbols`, `window_start_row`, `values_sha256`, `values_bytes`,
   `labels_included: false`) and an immutable factor evaluation experiment record.
3. `lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid>
   --factor-run-id <run_id> --research-id <study_id> ...` resolves the frozen values and
   embeds an `external_factor` feature in the Spec V2 (`values_path`, `values_sha256`,
   `values_meta_sha256`, `validation_evidence_path/sha256`, `lookahead`, `approved`,
   `approval_id`, `data_version`, `as_of`, `computed_at`). The immutable validation record
   pinned is the **latest** executed validation record; Python factors additionally require
   a current explicit approval matching code/metadata hashes (and covering the version
   snapshot tests/reference auxiliary hashes), and the validation period must cover the
   backtest window (otherwise `E_FACTOR_NOT_VALIDATED` with
   `validation_period_does_not_cover_backtest_window`; a missing approval yields
   `E_APPROVAL_REQUIRED`). The engine hash-verifies and
   aligns values to the PIT panel (masking values after the spec `end` to NaN), records
   lineage, and applies the spec universe/PIT filters, neutralization, costs, benchmarks
   (theoretical EW, CSI500 index, random control, optional matched-random), robustness and
   variation experiments, immutable lab experiment records (carrying
   `factor_id/version/code_hash/content_hash/values_sha256/run_id`), and a deterministic
   report with `external_factor_provenance`. Factor computation and label/backtest
   evaluation remain separate processes: the engine never executes factor code.
4. `research reproduce --id <study_id> --mode cache_verification` re-verifies frozen values
   hashes/data_version/lineage and engine caches without executing factor code.
   `--mode full` recomputes the approved factor code through the controlled backend
   (approval still required), compares recomputed values to the frozen artifact, and
   re-executes the engine in an isolated directory; baseline artifacts are never
   overwritten. Classifications `IDENTICAL` / `NUMERICALLY_EQUIVALENT` / `DIFFERENT` /
   `MISSING_ARTIFACT` / `FAILED` are recorded with `external_factor_reproduction` details;
   a missing frozen artifact is always `MISSING_ARTIFACT` (never `NUMERICALLY_EQUIVALENT`),
   and `FAILED`/`APPROVAL_REQUIRED` are never downgraded by a `DIFFERENT` factor; compile/
   execute errors return a structured `FAILED` classification instead of an uncaught error.
5. Tampering with frozen values/meta/validation evidence is rejected by sha256 verification
   (`E_EXTERNAL_FACTOR_PROVENANCE`); data-version/period/coverage mismatches are rejected
   (`E_DATA_VERSION_MISMATCH`, `E_EXTERNAL_FACTOR_COVERAGE`,
   `E_FACTOR_VALUES_NOT_FOUND`); unvalidated factors are rejected
   (`E_FACTOR_NOT_VALIDATED`).

The engine-side generic mechanism (`src/quantlab/engine/external_factors.py`) accepts any
external frozen factor artifact; no factor-specific logic exists in the engine or CLI.

## Validation policy notes (duplicate disclosure & test staging)

- **Validation check count / no vacuous PASS.** Unified validation runs **18 checks for
  expression factors** and **19 checks for Python factors** (adds `static_safety_scan`,
  advisory only). Every FAIL blocks validation PASS/backtest (`critical` marks the blocking
  checks including `nan_inf`, `coverage`, `resource_limits`). Comparisons require a minimum
  finite overlap (`min_overlap=10`): an all-NaN/disjoint-support comparison is never a
  vacuous PASS (`repeat_determinism`, `symbol_alignment`, `reference_comparison`,
  `truncation_check`, `future_data_perturbation`). Look-ahead checks choose
  finite-support-aware cutoff(s) where the factor has finite values both before and after;
  when no such cutoff exists they FAIL ("look-ahead invariance NOT verified") instead of
  passing on zero compared rows. Sample slices for determinism/permutation/reference and
  the larger duplicate sample are selected from the factor's finite support, not simply the
  last rows/first symbols.
- **`duplicate_factor` is informational / non-blocking.** Exact or near-duplicate matches
  against the built-in factor library (e.g. a custom 20-day Amihud ILLIQ reimplementation vs
  built-in `amihud_20`) still run and are reported with full evidence (matched factors,
  exact/pearson/rank correlation, overlap), but as a non-critical **WARN** with policy
  `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`. The rank correlation is a heuristic **mean
  cross-sectional Spearman rank correlation across dates** (fallback pooled rank
  correlation) on a finite-rich sampled slice (~160 rows × 30 symbols), not a full-panel
  dedup; exact matches use max abs diff ≤ 1e-12. Overall validation remains PASS when no
  check FAILs; warnings and `duplicate_factor_evidence` are retained in the validation
  record and propagated into backtest lineage/external factor provenance/report/experiment
  records.
- **The independent reference is optional and non-blocking.** Missing `tests/reference.py`,
  the auto-created unimplemented stub (`TODO: implement an independent reference...`), or
  an unapproved/unavailable reference execution yields a non-blocking `reference_comparison`
  WARN (it does not make `resource_limits` FAIL). A reference that imports/loads
  `factor.py` (including `importlib.import_module("factor")`) or numerically mismatches the
  factor (or has insufficient finite overlap) FAILs. Expression factors with a workspace
  reference file PASS validation (reference WARN) without requiring approval of the
  expression.
- **Workspace tests/reference are bound to the registered version snapshot.** The
  *optional* `tests/reference.py` / `tests/test_factor.py` files may be absent: deleting
  them is not a snapshot mismatch (validation reports `reference_comparison` WARN when no
  reference is present; `factor test` runs only existing workspace tests plus smoke). A
  *present* workspace auxiliary file whose content differs from `versions/<ver>/tests/`, or
  an extra workspace auxiliary file not in the snapshot, is a blocking mismatch
  (`E_FACTOR_CONTENT_MISMATCH` consistently from `research execution approve`, `factor
  test`, `factor validate`, `factor run`, and reflected by `factor inspect`
  `working_files_match_registered_version=false` + `auxiliary_snapshot_mismatches`).
  `factor test`/`factor run` return/raise the content-mismatch code (not
  `APPROVAL_REQUIRED`); `factor validate` returns status `CONTENT_MISMATCH`
  (`persisted=false`, no validation record/lifecycle change). Use `factor restore
  --version <ver>` (also removes nothing: delete extra workspace files yourself) or
  register a new version. During `factor test` the approved workspace reference file is
  staged read-only as `reference.py` in the test work dir (same resolution as reference
  mode; container test mode exposes it through the read-only `/work` mount with
  `PYTHONPATH=/work:/opt/quantlab/src`). The reference and test file hashes are part of the
  approval auxiliary hash check when present, so adding/changing `tests/reference.py` or
  `tests/test_factor.py` in the snapshot requires re-approval. `factor restore` restores
  `metadata.yaml`, `factor.py` (python) and the snapshotted `tests/*` files into the
  workspace (workspace only; versions/runs/experiments untouched), reporting
  `restored_files` / `workspace_tests_restored`.
- **Version ordering is semantic.** `list_versions`/`resolve_version(version=None)` order
  versions by parsed numeric release tuple with prerelease before release (e.g.
  `1.10.0 > 1.9.0 > 1.2.0`, `2.0.0 > 2.0.0-rc1`; registered_at tie-break), never
  lexicographic directory names.
- **Quantile horizon labelling.** `quantile_analysis` states the actual forward horizon
  (`<h>d forward returns`) and marks `overlapping_forward_returns` when
  `horizon_days > signal_spacing_days`: level metrics (cumulative/annualized/Sharpe/MDD and
  `group_mean_period_return`) are computed on non-overlapping horizon-aligned periods and
  `group_mean_weekly_return` is null for mismatched horizons; the top-minus-bottom HAC t
  keeps the overlap-aware lag. The engine backtest report path passes the spec
  `label_horizon` and weekly signal spacing into quantiles, so non-5d backtests (e.g.
  `horizon: 20`) label `20d forward returns`, emit `overlap_warning`, and do not present
  overlapping 20d returns as weekly portfolio returns. When horizon == rebalance spacing
  (e.g. 5d weekly runs) the historical weekly-portfolio semantics are retained; equal
  horizon==spacing uses frequency-aware annualization (`weekly` → 52 periods/year,
  otherwise `252 / spacing`, e.g. daily 252, monthly spacing 21 → 12).
- **Validation cutoffs.** Look-ahead cutoffs include the midpoint, ~75% of finite support,
  and the last finite-support row that still has a finite value after it, so leaks
  activating in the late tail are compared too.

## Known limitations

- Only daily frequency is supported; other frequencies are explicitly unavailable.
- Python custom factors still never enter paper trading or the formal strategy library
  (no auto-promotion); portfolio backtest is a research study only.
- Custom factor backtest uses the **frozen** values artifact for the recorded period; a
  backtest window extending beyond the factor run period or on a different data_version is
  rejected (`E_EXTERNAL_FACTOR_COVERAGE` / `E_FACTOR_VALUES_NOT_FOUND`).
- The portfolio engine does not re-evaluate factor code during backtest; look-ahead
  invariance is enforced at validation time (3-way truncation/future perturbation) and
  re-verified during `reproduce --mode full` by recomputing the approved code.
- Factor values after `as_of`/spec end are masked to NaN; full-market backtests can be
  memory/time heavy (engine not forced into the 8 GiB factor-compute limit).
- Backtest specs pin the **latest** immutable validation record path+sha256. Re-validating a
  version after a study was registered creates a new validation record, which changes that
  pinned reference; re-running the identical backtest command under the existing
  `research_id` then fails `E_SPEC_IMMUTABLE` (existing study artifacts remain valid and
  reproducible). Use a new `research_id` for a new backtest study after re-validation, or
  reuse the existing study without re-validating; validation re-run reuse of an identical
  prior record is not implemented.
- Data gaps are shared with the platform (ST SH/BJ unknown, suspension/limit history
  incomplete, delisted float shares estimated overlay, PIT industry from 2015-01-30,
  price-index benchmarks). PIT market-cap/float fields may be missing for delisted SH/SZ
  names; validate reports coverage honestly.
- Validation checks cannot alone prove absence of look-ahead; they combine with the PIT
  slice boundary and execution backend.
- Asset store is directory-scanned per workspace (no global SQLite registry duplication);
  `factor inspect --factor-id` without `--research-id` errors if the id exists in multiple
  workspaces.

See also: `docs/RESEARCH_EXECUTION.md`, `docs/RESEARCH_ISOLATION.md`,
`skills/custom-factor-development/SKILL.md`, `skills/factor-validation/SKILL.md`.
