# Custom Factor SDK (Phase 8.4.2)

A generic, workspace-scoped way for a user or Agent to define a new research factor
**without editing QuantLab core source**. Two definition paths share one metadata
contract, one validation pipeline, one execution record format and one evaluation
analytics path:

| Path | Definition | Execution | Approval |
|---|---|---|---|
| `EXPRESSION` | safe expression from `docs/FACTOR_EXPRESSION.md` (`metadata.expression`) | in-process `engine.expressions` (no Python eval) | not required |
| `PYTHON` | `factors/<factor_id>/factor.py` defining `class Factor(CustomFactor)` | reviewed-code execution backend (`docs/RESEARCH_EXECUTION.md`) | explicit content-hash approval required while container backend is unavailable |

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
      metadata.json          # immutable snapshot metadata + hashes (lifecycle/validation status mutable fields)
      factor.py              # read-only code snapshot (python) or expression.json
      validation.json        # latest validation result (artifact)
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
(factor_id/version/type/fields/lookback/frequency/parameters/expression), `content_hash`
(combined), `dependency_version`, `lifecycle_status`, `validation_status`,
`validation_passed`, `created_at`, `registered_at`, `research_id`, `registry_scope`.

`metadata_hash` deliberately excludes descriptive fields (name/description/source
reference/author) so cosmetic edits do not invalidate execution approval; execution-relevant
metadata changes do.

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
`E_INVALID_FACTOR_METADATA`, `E_INVALID_FACTOR_ID`, `E_FACTOR_VERSION_CONFLICT`,
`E_FACTOR_VERSION_MISMATCH`, `E_INVALID_EXPRESSION`, `E_FACTOR_SYNTAX_ERROR`,
`E_APPROVAL_REQUIRED`, `E_APPROVAL_INVALID`, `E_BACKEND_UNAVAILABLE`,
`E_FACTOR_VALIDATION_FAILED`, `E_FACTOR_EXECUTION_FAILED`, `E_EXECUTION_BUSY`,
`E_FACTOR_RUN_NOT_FOUND`, `E_WORKSPACE_NOT_FOUND`, `E_METADATA_MISMATCH` (runner),
`E_INVALID_OUTPUT` (runner).

## Run artifacts & experiment records

`factor run`:
1. Builds the PIT slice up to `end` (declared fields only, no labels) and executes
   (expression in-process; Python via backend after approval).
2. Evaluates with the shared analytics (`factor_tools.evaluate_dense_on_panel`: coverage,
   Rank IC/IC/HAC/ICIR by horizon, decay, quantiles/monotonicity, turnover, warnings).
3. Persists result JSON under `<ws>/metrics/factor_<fid>_<ver>_<stamp>.json`, optional
   long-format values parquet under the version directory, and an immutable experiment
   record (`lab/experiment_tools.create_experiment`, mirrored to the Run Manifest) with
   `factor_id`, `factor_version`, `factor_code_hash`, metrics, artifacts and EXPLORATORY
   conclusion.
4. Appends the run to `versions/<ver>/runs.json`.
5. Advances lifecycle `VALIDATED → RESEARCHED` only when the latest validation passed; a
   `RESEARCHED` status means "evaluated as exploratory", never an alpha verdict. Negative
   or weak results are reported as observed and retained.

`factor reproduce` recomputes the recorded run (same code snapshot, parameters, period,
current data version; warns on data-version mismatch), compares saved values (restricted
to recorded in-window rows) and headline metrics, and classifies `IDENTICAL` (exact),
`NUMERICALLY_EQUIVALENT` (atol 1e-8 / rtol 1e-7), `DIFFERENT`, or `MISSING_ARTIFACT`;
the record is appended to `reproductions.json`.

## Lifecycle

`DRAFT → VALIDATING → VALIDATED → RESEARCHED` (plus explicit `REJECTED` / `ARCHIVED`
states supported by `append_lifecycle`). Registration creates `DRAFT`. Validation PASS
with zero FAIL checks records `VALIDATED`; validation FAIL keeps the factor out of
`VALIDATED` (status remains `VALIDATING`). Events are append-only in `lifecycle.json`.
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
   `approval_id`, `data_version`, `as_of`, `computed_at`). The engine hash-verifies and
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
   `MISSING_ARTIFACT` / `FAILED` are recorded with `external_factor_reproduction` details.
5. Tampering with frozen values/meta/validation evidence is rejected by sha256 verification
   (`E_EXTERNAL_FACTOR_PROVENANCE`); data-version/period/coverage mismatches are rejected
   (`E_DATA_VERSION_MISMATCH`, `E_EXTERNAL_FACTOR_COVERAGE`,
   `E_FACTOR_VALUES_NOT_FOUND`); unvalidated factors are rejected
   (`E_FACTOR_NOT_VALIDATED`).

The engine-side generic mechanism (`src/quantlab/engine/external_factors.py`) accepts any
external frozen factor artifact; no factor-specific logic exists in the engine or CLI.

## Validation policy notes (duplicate disclosure & test staging)

- **`duplicate_factor` is informational / non-blocking.** Exact or near-duplicate matches
  against the built-in factor library (e.g. a custom 20-day Amihud ILLIQ reimplementation vs
  built-in `amihud_20`) still run and are reported with full evidence (matched factors,
  exact/pearson/rank correlation, overlap), but as a non-critical **WARN** with policy
  `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`. Overall validation remains PASS when no
  critical check fails; warnings and `duplicate_factor_evidence` are retained in
  `validation.json` and propagated into backtest lineage/external factor provenance/report/
  experiment records. Critical checks (metadata, dependency/code hash, input fields, output
  schema, time index, NaN/Inf, coverage, constant, missing-value handling, window boundary,
  repeat determinism, symbol alignment, 3-way truncation, future perturbation, reference
  comparison, resource limits) still FAIL and block validation PASS/backtest.
- **Workspace tests may import the independent reference** (`from reference import
  compute_reference`). During `factor test` the approved workspace reference file is staged
  read-only as `reference.py` in the test work dir (same resolution as reference mode;
  container test mode exposes it through the read-only `/work` mount with `PYTHONPATH=/work`).
  The reference and test file hashes are both part of the approval auxiliary hash check, so
  adding/changing `tests/reference.py` or `tests/test_factor.py` requires a new approval;
  tests that do not import the reference continue to run.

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
