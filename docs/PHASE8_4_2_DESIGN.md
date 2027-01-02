# Phase 8.4.2 — Agent-Generated Factors & Controlled Research Execution: Design

## Goal

Let a user or Agent define a **new factor** and evaluate/validate/reproduce it through
CLI + Skills **without editing QuantLab core source**, while executing Agent-generated
Python only through a controlled backend with honest isolation reporting. Reuse existing
engines/registries/caches/manifests; no new Agent platform, Web IDE/chat, MCP, cloud/K8s,
or paper-trading promotion.

Acceptance studies A (custom illiquidity-style), B (market-model residual volatility),
C (downside/ordinary/upside beta), D (independent novel factor) are executed **by the
coordinator with fresh agents** after this implementation; nothing in this phase hardcodes
those factors or their conclusions.

## Non-goals / prohibitions honoured

- No task-specific factor logic or answers in platform code, CLI, Skills or prompts.
- No OS-sandbox claim without live verification; no auto-approval or bypass flag.
- No modification of production data/DBs, paper/forward accounts, frozen signals,
  scheduler, broker, completed experiments; no main merge.
- No duplicate factor/experiment registries: custom factors are workspace research assets
  coherent with `FactorRegistry` metadata/versioning and `lab/experiment_tools` records.
- No MCP, no new Web chat/shell/IDE; Web support is read-only display only.
- Full backtest engine memory profile is not lowered to 8 GiB (baseline peak ~8297 MB).

## Architecture

```text
CLI / Skills / Agent tools
        │
        ▼
lab/cli_custom.py  ──►  lab/custom_factor_tools.py  ──►  lab/workspace.py (isolated research dirs)
   factor init/register/test/validate/run/inspect/          lab/experiment_tools.py (immutable experiments)
   versions/diff/restore/reproduce                          lab/factor_tools.py (shared analytics)
   research workspace create/inspect                        lab/custom_factor.py (metadata + asset store)
   research execution backends/approve/status/list/cancel
        │
        ├── EXPRESSION path: engine.expressions.evaluate_dense (in-process safe)
        └── PYTHON path:
              lab/research_data.py  (PIT slice: declared fields only, no labels)
                    │
                    ▼
              lab/research_execution.py
                ├─ TrustedSubprocessBackend (approved code only; NOT OS sandbox)
                └─ IsolatedContainerBackend (live-probed; UNAVAILABLE unless Docker/Podman verified)
                    │
                    ▼
              lab/custom_factor_runner.py (in subprocess/container) → result.npz + stats.json
        │
        ▼
lab/factor_validation.py (18 checks expression / 19 checks Python incl. advisory static scan; finite-support-aware 3-way truncation/perturbation with min finite overlap, optional reference, duplicate heuristic, limits, append-only immutable validation records)
        │  (validation PASS + approved factor run frozen values)
        ▼
lab/custom_factor_backtest.py → engine.external_factors.py
        │  external_factor feature lineage (values/meta/validation sha256, data_version, as_of, approval)
        ▼
existing Research Spec V2 generic portfolio engine (spec_v2/compiler/executor/report/expander/registry)
   universe/PIT · neutralization · next-open/lots/T+1 · costs · EW/CSI500/random/matched benchmarks
   robustness & variation experiments · immutable lab experiment records · deterministic report
   research reproduce --mode cache_verification (hash/caches) | --mode full (approved factor recompute + engine)
        │
        ▼
Web read-only services/factors.py + FactorDetailPage/AlphaLibraryPage (custom factor panel, no writes)
```

### New modules (`src/quantlab/lab/`)

| Module | Responsibility |
|---|---|
| `custom_factor.py` | `CustomFactor` SDK types (`FactorData`, `FactorContext`), metadata contract & validation, content/code/metadata hashes (incl. direction/source/author), versioned asset store (`versions/<ver>/metadata.json`, immutable snapshots, snapshotted `tests/`, append-only `validation_records/`, semantic version ordering), lifecycle events, versions/diff/restore (incl. `tests/*`), asset queries (`inspect_factor`), workspace factor/test/reference path guards, auxiliary snapshot mismatch check |
| `research_data.py` | `SlicePanel` (expression/field-compatible view), `load_panel`, `effective_warmup` (lookback + PIT min-listing-age), slice/truncate/perturb/permute/NaN-inject/sample/short-history builders, field extraction, `write_input_slice` (labels never included) |
| `custom_factor_runner.py` | standalone runner executed in backend: loads input slice, imports factor/reference code, validates class metadata against registered metadata, calls `compute`/`compute_reference`, coerces output (ndarray/DataFrame/dict), converts Inf→NaN (counted), writes `result.npz` + `stats.json` (CPU, peak RSS, bytes), enforces output size limit |
| `research_execution.py` | backend interface & selection, live container probe, approval store (`execution_approvals.json`) bound to content hashes, monitored process runner (timeout, RLIMIT_CPU/FSIZE, RSS poll, cancel flag, process-group cleanup, sanitized env, lock), execution records, status/list/cancel, hardened container command builder |
| `factor_validation.py` | unified validation for expression and Python factors (see checks table), structured PASS/WARN/FAIL/SKIP with samples/diffs, finite-rich sample selection, min-overlap comparisons, finite-support-aware look-ahead cutoffs, append-only immutable validation records (`validation_records/`) with immutable first `validation.json`, blocked preflight ephemeral, validation-driven lifecycle transition (start timestamp + failure reason) |
| `custom_factor_tools.py` | high-level `init_factor`, `register`, `run_factor_test`, `run_custom_factor`, `reproduce_factor`, workspace create/inspect, templates, values parquet persistence, experiment record linkage, lifecycle transitions |
| `cli_custom.py` | Typer commands attached to existing `factor`/`research` apps; unified `factor validate` dispatcher used by additive edit in `cli.py` |
| `lab/custom_factor_backtest.py` | resolve validated custom factor run -> external frozen factor ref lineage; full-reproduction factor recompute + spec external-ref rebuild |
| `engine/external_factors.py` | generic external frozen factor feature: normalization, sha256/validation/data_version verification, PIT-aligned dense loading, masking values after spec end |

Modified existing files (additive): `engine/spec_v2.py` (external_factor feature normalization),
`engine/compiler.py` (frozen_factor_values node + provenance preflight),
`engine/executor.py` (external feature load/lineage/truncation evidence),
`engine/report.py` (external_factor_provenance in payload/sections),
`engine/expander.py` (preserve external features in overrides),
`engine/registry.py` (full reproduction recomputes approved factor code then engine),
`lab/custom_factor_tools.py` (values metadata lineage, reproduce recomputed values, cross-workspace experiments),
`lab/experiment_tools.py` (factor lineage fields/ingestion),
`lab/backtest_tools.py` (`--custom-factor`, robustness, variations),
`lab/cli.py` (attach custom commands + `lab backtest run` options),
`lab/workspace.py` (add `factors/`, `tests/`, `execution/` dirs + `plan.json`),
`lab/factor_tools.py` (extracted `evaluate_dense_on_panel` shared by expression & Python
paths), `lab/experiment_tools.py` (allow factor fields in immutable experiment records),
`cli.py` (unified `factor validate` dispatch preserving legacy behavior; capabilities map),
`agent/tools.py` (13 new tool descriptors; total 79), `web/services/factors.py` (read-only custom
factor rows/detail), `web/src/pages/{FactorDetailPage,AlphaLibraryPage}.tsx` + i18n (custom
factor panel/badges).

## Two paths, one contract

- Both paths register the same metadata, compute the same kind of dense `[n_days,n_syms]`
  values and feed the same `evaluate_dense_on_panel` analytics (IC/RankIC/HAC/ICIR/decay/
  quantile/turnover/coverage) and experiment record.
- Expression path: safe parser/evaluator, trailing-only invariants tested in-process; no
  approval; inline `factor validate --unified --expression` supported without persistence.
- Python path: user class in workspace; runner checks class metadata vs registered
  metadata (`E_METADATA_MISMATCH`); only declared fields present; execution requires
  explicit approval (exact code/metadata/aux hashes) on **every** backend in this phase
  (fail-closed; container included; unapproved container request returns
  `APPROVAL_REQUIRED` before backend selection). Approval is a procedural review gate, not
  a cryptographic identity control. Workspace tests/reference must match the registered
  version snapshot (`E_FACTOR_CONTENT_MISMATCH`).

## Validation checks (unified)

`metadata_contract`, `dependency_code_version`, `input_fields`, `output_schema`,
`time_index`, `nan_inf`, `coverage`, `constant_factor`, `extreme_values`,
`missing_value_handling`, `window_boundary`, `repeat_determinism`, `symbol_alignment`,
`truncation_check` (finite-support-aware 3-way: full history vs truncated at cutoff vs
future-perturbed after cutoff, compare rows ≤ cutoff at up to 3 cutoffs (midpoint, ~75%,
and late-tail last finite-support row) with finite values on both sides and ≥10 finite
values compared; no cutoff → FAIL "NOT verified"; samples/diffs on
mismatch), `future_data_perturbation`, `duplicate_factor` (non-blocking informational WARN:
heuristic mean cross-sectional Spearman rank correlation (fallback pooled) on a finite-rich
sample, exact / |rank corr|≥0.9999 or ≥0.95 vs built-ins reported with full evidence/policy
`NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`; FAILs still block),
`reference_comparison` (optional independent workspace `tests/reference.py`, must not
import/load `factor.py`; missing/unimplemented stub/unapproved/unavailable execution is a
non-blocking WARN, mismatch/reuse/insufficient overlap FAIL), `resource_limits` (optional
non-executed reference excluded; trusted `tmp_quota_not_enforced` disclosed),
`static_safety_scan` (advisory only, explicitly NOT a sandbox; Python only, so 18 checks
expression / 19 Python). Every comparison enforces `min_overlap=10` (no vacuous PASS on
all-NaN/disjoint arrays); sample/duplicate slices are chosen from the factor's finite
support. PASS requires zero FAIL; warnings (including non-blocking built-in duplicate and
optional reference/not-enforced isolation) are disclosed. Executed validation records are
append-only immutable (`validation_records/val_<stamp>_<sha12>.json`); `validation.json` is
the first executed validation result (no registration placeholder; legacy null replaced
once) and a non-null `validation.json` is never overwritten, so studies pinning its sha
keep verifying/reproducing after re-validation. `APPROVAL_REQUIRED`/`UNAVAILABLE` and
present-but-changed/extra-aux `CONTENT_MISMATCH` preflight are ephemeral: no evidence
write, no metadata/lifecycle mutation, status-specific `next_actions` (approve command /
`research execution backends` + install instructions / `factor restore`). Optional
workspace tests/reference may be absent (not a mismatch); present changed/extra files
yield `E_FACTOR_CONTENT_MISMATCH` consistently across approve/test/validate/run/inspect.

## Portfolio backtest integration (Python CustomFactor)

`factor run` records frozen values (`symbol,date,factor_value` parquet + `.meta.json`
lineage: factor_id/version/run_id, code/metadata/content hashes, data_version, as_of,
computed_at, period, calendar, symbols, window_start_row, values_sha256/bytes,
`labels_included=false`). `lab backtest run --custom-factor` requires factor validation
PASS (including 3-way truncation/future perturbation), resolves a recorded run covering the
backtest window on the current `data_version`, and builds a normal Spec V2 whose
`features.signal` is `{"external_factor": {...lineage...}}`. The engine adds a generic
`frozen_factor_values` feature node (hash-verified load aligned to the PIT panel, values
after spec `end` masked to NaN, lineage artifact recorded), and all existing engine
machinery applies unchanged: universe/PIT filters, neutralization transformations,
next-open/lots/T+1/delisting settlement, transaction costs, EW/CSI500/random-control/
matched-random benchmarks, robustness and variation experiment expansion, immutable lab
experiment records carrying factor lineage, deterministic report with
`external_factor_provenance`. Backtests never execute factor code. `research reproduce
--mode full` recomputes the approved factor code via the controlled backend, compares
values to the frozen artifact (IDENTICAL/NUMERICALLY_EQUIVALENT/DIFFERENT), re-executes
the engine in an isolated directory and never overwrites the baseline; `--mode
cache_verification` hash-verifies frozen lineage and uses engine caches. Tampering, period/
data_version/alignment mismatches and unvalidated factors are rejected with stable codes.

**Variation override semantics (generic):** `apply_overrides` replaces list-valued groups
(such as `transformations: []`) and nested mappings; when transformations/features are
replaced or removed without an explicit `signals` override, signals bound to removed
transformation outputs are remapped back to the transformation input feature. The executor
evaluates the effective spec's features/transformations for that experiment (cached per
effective spec/universe), experiment cache keys include transformations and feature
signatures, and `config_hash` combines the portfolio config hash with effective signals/
transformations/features (`portfolio_config_hash`/`effective_spec_hash` also recorded in
report experiment entries and immutable lab experiment records). **Immutable-spec safety:**
`lab backtest run` performs a read-only registration preflight before workspace/config/
registry writes; rejected conflicting runs record only a FAILED experiment and leave the
prior working config and study artifacts untouched.

## Lifecycle

`DRAFT → VALIDATING → VALIDATED → RESEARCHED` (+ explicit `REJECTED` / `ARCHIVED` via SDK
`append_lifecycle` only; no CLI command).
Registration → `DRAFT`; executed validation records `VALIDATING` at validation start then
`VALIDATED` (PASS) or a forced `VALIDATING` event with reason `validation FAILED (...)`
(keeps out of `VALIDATED`; failing re-validation of VALIDATED/RESEARCHED records
"previous VALIDATED state superseded"); successful `factor run` after validation →
`RESEARCHED` (exploratory evaluation only, never auto alpha); never auto-promoted to paper
trading/formal strategy library. Version changes require new version + re-approval.

## Controlled execution & resources

- `TrustedSubprocessBackend` (approved code only; NOT an OS sandbox): 4 CPU threads env,
  8 GiB RSS-poll limit, 15 min timeout, 512 MiB output, 64 KiB stdout/stderr, concurrency 1,
  process-group cleanup, cancel flag/signal, sanitized env.
- `IsolatedContainerBackend`: Docker/Podman live probe + image check; hardened command
  builder; `UNAVAILABLE` with exact install/enable instructions on this host; no silent
  fallback.
- Full backtest engine uses a separate reference profile (32 GiB) and is not routed
  through the 8 GiB factor profile.
- Quantile analytics label the actual forward horizon (`<h>d forward returns`); when
  `horizon_days > signal_spacing_days` (e.g. 20d returns at weekly signals) level metrics
  (cumulative/annualized/Sharpe/MDD and `group_mean_period_return`) use non-overlapping
  horizon-aligned periods, `group_mean_weekly_return` is null for mismatched horizons and the
  warnings/note state these are NOT weekly portfolio returns; the spread HAC t keeps the
  overlap-aware lag. Horizon == spacing (e.g. 5d weekly) keeps the weekly portfolio semantics.
- Execution records capture backend, isolation claim, approval, requested/enforced/not-
  enforced limits, observed wall/CPU/peak memory, exit code, sanitized stdout/stderr,
  artifacts, warnings, failure reason.

## Web (minimal, read-only)

- `GET /api/v1/factors` appends custom research factors from
  `artifacts/research/*/factors/*/versions/*/metadata.json` with `source:
  custom_research`, `is_agent_generated`, `source_type`, `factor_version`,
  `validation_status`, lifecycle, latest metrics; filters/search unchanged; DEMO mode
  remains isolated synthetic data only.
- `GET /api/v1/factors/{factor_id}` falls back to the latest custom asset when not a
  built-in id, returning a `sections.custom_factor` payload: definition/Python code
  (sanitized, capped), versions, lifecycle, validation summary/failed checks/failure
  reason, runs with execution resource usage/backend/isolation claim, experiments,
  reproduction status, report/values artifact paths, honesty note.
- Frontend: read-only custom panel on `FactorDetailPage` and source/version badges on
  `AlphaLibraryPage`. No Web IDE/Agent chat/shell; all endpoints remain GET/HEAD/OPTIONS
  only; artifacts bytes are hash-verified unchanged by tests.

## Skills

- `skills/custom-factor-development/` (SKILL.md + `references/sdk.md`,
  `references/workflow.md`, runnable `examples/example_trailing_zscore.py`),
- `skills/research-execution/` (SKILL.md + `references/approval_and_limits.md`),
- `skills/factor-validation/` (SKILL.md + `references/checks.md`),
- `skills/quantlab/SKILL.md` router updated with custom factor path.

Skills are generic (no factor answers/conclusions), Claude Code/Codex compatible (plain
shell + `--json`), and their example is executed in tests.

## Tests

Unit (`tests/unit/test_phase8_4_2_backtest_integration.py`): built-in duplicate
non-blocking validation + backtest lineage warnings/duplicate evidence; Python custom factor evaluate
-> validate -> portfolio backtest (PIT universe, industry neutralization, costs,
theoretical EW + CSI500 + random_top_n benchmarks, robustness sweeps) -> immutable
experiment records with factor lineage -> report with external provenance -> cache and full
reproduction (approved factor recompute + engine rerun in isolated dir) -> unvalidated /
missing-values / tampered-values-meta-validation / data_version / coverage / approval-
removal rejections + PIT masking after spec end.

Unit (`tests/unit/test_phase8_4_2_custom_factors.py`): SDK/metadata/registry collision,
versioning/diff/restore, approval gating & hash binding, execution limits (timeout,
memory, invalid shape/type, output size, stdout truncation, missing fields, busy lock),
cancellation, container unavailability & command structure, validation PASS and failure
modes (look-ahead leak, constant, order dependence, nondeterminism, reference mismatch/
reuse, duplicate), data-boundary no-labels, cache pollution/completed-experiment
immutability/workspace isolation.

Integration (`tests/integration/test_phase8_4_2_cli.py`): full CLI workflow (workspace,
init, register, unapproved → `E_APPROVAL_REQUIRED`, backends, approve, test, validate, run,
inspect, reproduce IDENTICAL, versions/conflict/diff/restore, inspect workspace, execution
list/status/cancel error), expression path + inline unified validation + legacy
`factor validate` compatibility, machine-readable errors, Skill files + generic example
execution.

Web (`tests/unit/test_phase8_4_2_web.py`): read-only custom factor list/detail, failure
reason, 405 on writes, artifact hash unchanged, DEMO isolation.

All synthetic fixtures (`synthetic_test` / `TEST_DATA`) only.
