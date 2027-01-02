# Phase 8.4.2 — Results (implementation stage)

**Status: implementation complete (including the post-checkpoint generic portfolio backtest
integration and the P1 fixes from acceptance); independent acceptance A–D completed (see
§9 and `docs/research/phase8_4_2/`); independent reviews round 1 A–D completed at
`a05d30b` (FIX REQUIRED, 0 P0) and round 2 A–D completed at `218428c` (FIX REQUIRED, 0 P0,
4 P1) with all P1 + feasible P2 findings fixed on this branch (see
`docs/PHASE8_4_2_REVIEW.md` §"Independent review round 1 (a05d30b) findings and fixes" /
§"Independent review round 2 (218428c) findings and fixes" and
`docs/PHASE8_4_2_CORRECTIONS.md`).** Sections 1–8
describe implementation/synthetic TEST DATA verification only (`synthetic_test` /
`TEST_DATA`); §9 reports real 2016–2025 EXPLORATORY acceptance results and is the only
section containing real-market factor performance, all of it non-formal and quality-gate
FAIL.

Branch: `siyu618/phase8-4-2-agent-generated-factors` (base `9b41591`, Phase 8.4.1 merged
to main). No main merge, no production data/DB/paper/forward/scheduler/broker changes.

## 1. Execution backend availability audit (real host evidence)

Host: Apple M3 Max, 14 CPUs, 36 GB RAM, macOS 14.2.1. Commands and observed outputs
(2027-01-01; `docs/RESEARCH_ISOLATION.md` has full detail):

| Probe | Observed |
|---|---|
| `docker --version` | `Docker version 29.9.1, build dfc520d` |
| `docker info --format '{{.ServerVersion}}'` | rc 1: `failed to connect to the docker API at unix://$HOME/.docker/run/docker.sock ... connect: no such file or directory` |
| `podman --version` | `podman version 5.0.1` |
| `podman machine list` / `podman info` | no machines; `podman info` rc 125 `Cannot connect to Podman ... podman.sock: no such file or directory` |
| `which limactl colima orbctl`; `ls ~/.lima` | none / absent |
| `which qemu-system-aarch64`; VM image search | binary exists; no `.qcow2`/`.raw` images |

`uv run quantlab research execution backends --json` (live probe) reports:

- `trusted_subprocess.available = true`, `isolation_claim =
  REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`, `requires_approval = true`,
  `auto_approval = false`;
- `isolated_container.available = false`, `isolation_claim = UNAVAILABLE`, reason
  `no working container runtime daemon/VM detected (docker/podman server unreachable)`,
  with evidence list and install instructions.

Consequence (honest): OS-level isolation for untrusted arbitrary Agent Python is
**unavailable on this host**. Only explicitly reviewed/approved code (content-hash approval
with approver + review hash) may execute through the trusted subprocess backend, clearly
labelled **NOT an OS sandbox**. The isolated container interface, live probe,
`UNAVAILABLE` path and hardened command builder are implemented/tested structurally; a
real container run was not verified. No Docker/Podman/VM/cloud resource was installed or
started.

## 2. What was implemented

- **Unified custom factor SDK** (`docs/CUSTOM_FACTOR_SDK.md`): expression + Python
  `CustomFactor` (`FactorData` dense PIT fields, `FactorContext`), metadata contract with
  `code_hash`/`metadata_hash`/`content_hash`, workspace asset store
  `artifacts/research/<rid>/factors/<fid>/versions/<ver>/`, immutable versions, diff/restore,
  lifecycle `DRAFT→VALIDATING→VALIDATED→RESEARCHED` (+ explicit REJECTED/ARCHIVED), asset
  queries (`factor inspect`), runs/values/reproductions, experiment records linked to the
  existing immutable lab experiment registry and Run Manifest.
- **Controlled execution backends** (`docs/RESEARCH_EXECUTION.md`): replaceable backend
  interface; `TrustedSubprocessBackend` (approval-gated; timeout/RLIMIT_CPU/RLIMIT_FSIZE/
  RSS-poll/global concurrency lock/sanitized env/process-group cleanup/cancel); live-probed
  `IsolatedContainerBackend` (`UNAVAILABLE` here; hardened Docker/Podman command builder);
  structured execution records with approval, requested/enforced/not-enforced limits and
  observed wall/CPU/peak-memory/exit/stdout/stderr.
- **Data boundary**: `ResearchDataProvider` slice with only declared fields, calendar up to
  requested `end` (`labels_included=false`, no label buffer/forward returns), PIT eligibility
  mask, parameters, data_version; evaluation (IC/RankIC/HAC/decay/quantiles/turnover) runs
  separately in platform analytics (`evaluate_dense_on_panel`).
- **Unified validation** (`docs/PHASE8_4_2_DESIGN.md` §checks): 18 checks for expression
  factors / 19 for Python factors (adds advisory static scan) with PASS/WARN/FAIL/SKIP
  samples/diffs incl. finite-support-aware 3-way truncation + future perturbation with
  minimum finite overlap (no vacuous PASS), symbol permutation, repeat determinism, NaN
  injection, short-history boundary, duplicate heuristic vs built-ins (mean cross-sectional
  rank correlation on a finite-rich sample), optional independent reference (non-blocking
  WARN if missing/unimplemented stub/unapproved; FAIL on reuse/mismatch), resource limits,
  append-only immutable validation records (`validation_records/`; first executed
  validation writes `validation.json`, no registration placeholder, legacy null upgraded
  once, non-null never overwritten), blocked preflight ephemeral.
- **Portfolio backtest integration (post-checkpoint fix):** validated custom factors
  (expression or Python) drive the existing generic Spec V2 portfolio engine through
  **frozen factor values** (`engine/external_factors.py`, `lab/custom_factor_backtest.py`,
  `lab/backtest_tools.py` `--custom-factor`, `--robustness`, `--variations`): factor
  validation PASS (including 3-way truncation/future perturbation) and a recorded `factor
  run` covering the backtest window on the current `data_version` are required; the engine
  hash-verifies values/meta/validation evidence, aligns to the PIT panel (masking values
  after spec `end`), and applies universe/PIT, neutralization, next-open/lots/T+1 costs,
  EW/CSI500/random-control (and optional matched-random) benchmarks, robustness/variation
  experiment expansion, immutable experiment records carrying factor lineage, deterministic
  report with `external_factor_provenance`, and `research reproduce --mode
  cache_verification|full` (full recomputes the approved factor code via the controlled
  backend then re-executes the engine in an isolated directory; cache hash-verifies frozen
  lineage without executing factor code). Factor code is never executed by the backtest
  engine. Docs: `docs/CUSTOM_FACTOR_SDK.md` §Portfolio backtest integration.
- **CLI** (extending existing apps): `research workspace create|inspect`; `factor
  init|register|test|run|inspect|versions|diff|restore|reproduce`; unified `factor validate`
  (legacy `factor validate --expression` unchanged); `research execution
  backends|approve|list|status|cancel`. 13 new Phase 8.4.2 agent tool descriptors in
  `agent/tools.py` (79 total; `factor versions/diff/restore` and `research execution list`
  are CLI-only) and a `custom_factor_development`/`research_execution` map in
  `capabilities --json`.
- **Skills**: `skills/custom-factor-development/` (SKILL + sdk/workflow references +
  executable generic example), `skills/research-execution/` (+ approval/limits reference),
  `skills/factor-validation/` (+ checks reference), updated `skills/quantlab/SKILL.md`.
- **Web (read-only, minimal)**: `GET /api/v1/factors` + `GET /api/v1/factors/{id}` include
  custom research assets (source/Agent-generated, Python definition, version, validation
  status/failed reasons, runs/resource usage/isolation claim, experiments, reproduction,
  report artifact path); `FactorDetailPage` custom panel + `AlphaLibraryPage` badges;
  GET-only unchanged; DEMO isolation preserved.
- **Docs**: `PHASE8_4_2_EXTENSION_AUDIT.md`, `PHASE8_4_2_DESIGN.md`,
  `PHASE8_4_2_RESULTS.md`, `PHASE8_4_2_REVIEW.md`, `CUSTOM_FACTOR_SDK.md`,
  `RESEARCH_EXECUTION.md`, `RESEARCH_ISOLATION.md`; updated AGENTS/CLAUDE/README,
  `AGENT_RESEARCH_GUIDE.md`, `AGENT_TOOL_CATALOG.md`.

## 3. Measured verification (synthetic TEST DATA, 2027-01-02)

| Check | Command | Observed |
|---|---|---|
| Backend full regression | `uv run pytest` | **741 passed / 2 skipped, 0 failed** (Phase 8.4.1 baseline 697 passed / 2 skipped + 44 Phase 8.4.2 tests: 29 unit custom-factor, 8 unit custom-factor backtest integration, 5 CLI integration, 2 web; see §8 P1 fixes, review-round-1 and review-round-2 fixes; final run 398.64 s) |
| New unit custom-factor tests | `uv run pytest tests/unit/test_phase8_4_2_custom_factors.py` | 29 passed |
| New custom-factor backtest integration | `uv run pytest tests/unit/test_phase8_4_2_backtest_integration.py` | 8 passed |
| New CLI integration | `uv run pytest tests/integration/test_phase8_4_2_cli.py` | 5 passed |
| New web API tests | `uv run pytest tests/unit/test_phase8_4_2_web.py` | 2 passed |
| Ruff | `uv run ruff check .` | clean (all changed/new files) |
| Frontend typecheck | `cd web && npm run typecheck` | passed |
| Frontend lint | `cd web && npm run lint` | 0 errors (89 warnings, pre-existing style warnings) |
| Frontend Vitest | `cd web && npm test` | **14 files, 60 tests passed** (baseline 59 + 1 new `FactorDetailPage` custom-panel test) |
| Frontend build | `cd web && npm run build` | passed (`dist` built) |
| Playwright E2E | `cd web && npx playwright test` | **28 passed** (baseline 28; run with local proxy env unset so the loopback health check is not proxied) |

Test-verified execution behaviours (synthetic, from the unit/integration suites):

- unapproved Python factor code → `APPROVAL_REQUIRED`, nothing executed; approval requires
  non-empty approver + review hash (`E_APPROVAL_INVALID` otherwise); editing `factor.py`,
  metadata, test or reference fails approval matching; no bypass exists;
- timeout (`while True`, timeout 1 s) → `TIMEOUT`, process group killed; memory over-limit
  (288 MB allocation vs 120 MB limit) → `MEMORY_LIMIT_EXCEEDED`; invalid output type/shape →
  `FAILED` with `E_INVALID_OUTPUT`; output over limit → `E_OUTPUT_TOO_LARGE`/killed; huge
  stdout → truncated to 64 KiB with bytes counted; missing/undeclared field → clean
  failure (`KeyError ... was not requested`); concurrent execution → `E_EXECUTION_BUSY`;
  cancellation → `CANCELLED` with process-group termination and no-op on terminal records;
  container backend requested while unavailable → `UNAVAILABLE`, no silent fallback;
- validation PASS factor: 19 Python checks, 0 FAIL, 1 WARN (`resource_limits` honest not-enforced; `reference_comparison` stub WARN or PASS);
  look-ahead leak (full-slice time statistic) → `truncation_check` + `future_data_perturbation`
  FAIL with mismatch samples; constant factor → `constant_factor` FAIL; column-index
  dependence → `symbol_alignment` FAIL; unseeded randomness → `repeat_determinism` FAIL;
  wrong reference → `reference_comparison` FAIL; reference importing `factor.py` → FAIL;
  exact built-in duplicate (`existing_factor(factor="momentum_20")`) → `duplicate_factor`
  WARN (non-blocking, evidence retained; validation PASS with warnings); non-duplicate
  expression (`rolling_mean(amount, 3)`) → PASS; tests importing `from reference import
  compute_reference` run PASS through `factor test` (reference staged read-only; changing
  reference invalidates approval);
- full synthetic CLI flow: workspace → init → register → `E_APPROVAL_REQUIRED` → approve →
  test PASS → validate PASS (lifecycle VALIDATED) → run (lifecycle RESEARCHED, experiment
  record, values parquet) → inspect → reproduce `IDENTICAL` → version conflict/diff/restore;
  expression path needs no approval and reproduces `IDENTICAL`; legacy `factor validate`
  shape preserved;
- data boundary: slice ends at requested `end`, `labels_included=false`, only declared
  fields present, `FactorData.field("forward_return_5d")` raises `KeyError`;
- cache/immutability: built-in factor cache files unchanged after custom runs; second run
  gets a new experiment id; overwriting a completed experiment with different content is
  rejected; edited working files cannot overwrite a registered version; same factor id in
  two workspaces is isolated;
- Web: custom factor list/detail fields, failure reason, reproduction/run resource data,
  405 on POST/DELETE, artifacts hash unchanged; DEMO mode shows no custom assets.
- Custom-factor portfolio backtest (synthetic TEST DATA): Python factor validate PASS →
  factor run (frozen values + lineage) → `lab backtest run --custom-factor` with PIT
  universe(min_listing_days=250), industry neutralization, costs, theoretical EW + CSI500
  index + random_top_n benchmarks, robustness sweeps (top_n 3, monthly rebalance) →
  3 immutable lab experiment records (baseline + 2 robustness variants) carrying
  factor_id/version/code_hash/content_hash/values_sha256/run_id/definition_type →
  report JSON/Markdown/HTML with `external_factor_provenance` and full cost components →
  `research reproduce --mode cache_verification` IDENTICAL (no factor code recompute) →
  `research reproduce --mode full`: approved factor code recomputed through the trusted
  backend (`external_factor_reproduction.classification = IDENTICAL`,
  `recomputation_performed = true`), engine re-executed in isolated directory, overall
  classification `NUMERICALLY_EQUIVALENT` (tiny neutralization numerical differences),
  baseline report bytes unchanged. Rejections verified: unvalidated factor
  (`E_FACTOR_NOT_VALIDATED`), missing run values (`E_FACTOR_VALUES_NOT_FOUND`), tampered
  values/meta/validation evidence (`E_EXTERNAL_FACTOR_PROVENANCE`), wrong data_version
  (`E_DATA_VERSION_MISMATCH`), period coverage (`E_EXTERNAL_FACTOR_COVERAGE`), missing
  approval on full recompute (`APPROVAL_REQUIRED` in `external_factor_reproduction`,
  study classification FAILED), values after spec end masked to NaN.

## 4. Before (Phase 8.4.1) vs After (Phase 8.4.2) capability table

| Capability | Before (8.4.1, base `9b41591`) | After (8.4.2) |
|---|---|---|
| Add a new factor without editing core source | Expression only (via `factor evaluate`/Spec V2), no registration/versioning | Expression **and Python `CustomFactor` SDK** with workspace init + versioned registration |
| Arbitrary Python factor logic | Not supported | Supported via workspace `factor.py` through controlled backend (approval-gated; container UNAVAILABLE on host) |
| Factor metadata/versioning | Built-in registry + implementation hash; no user factor assets | Per-workspace factor assets: immutable content/code/metadata hashes, `versions`, `diff`, `restore`, lifecycle |
| Custom factor validation | Expression parse + truncation check only | 18-check (expression) / 19-check (Python, incl. static scan) unified validation (report/reference/permutation/determinism/NaN/short-history/duplicate/limits, min-overlap + finite-support-aware cutoffs) with samples/diffs |
| Controlled execution / approval | None for research code; directory isolation only | `TrustedSubprocessBackend` with explicit content-hash approval + limits/cancel/records; `IsolatedContainerBackend` live-probed (`UNAVAILABLE` here) with instructions |
| Resource limits | Spec V2 budgets only; timeout/memory not enforced | Factor-code timeout, RLIMIT_CPU/FSIZE, approximate RSS-poll kill, concurrency 1, output/stdout caps, cleanup; backtest engine separate 32 GiB reference profile |
| Experiment/run lineage | Lab immutable experiment records | Custom factor run creates experiment + run/value/reproduction records; `factor inspect` asset queries; reproduce classifications; portfolio backtest experiments carry factor_id/version/code/content/values hashes + run_id/research_id lineage |
| Custom factor portfolio backtest | Custom factors not usable in portfolio engine | **Integrated** via frozen values into the existing generic Spec V2 engine (`lab backtest run --custom-factor`): PIT universe, neutralization, costs, EW/CSI500/random-control benchmarks, robustness/variations, immutable experiment archive, deterministic report with provenance, cache + full recomputation reproduction |
| Custom factor reproduction | Factor values/metrics reproduce only | Factor reproduce + study cache verification + study full reproduction (approved factor code recomputed via controlled backend, then engine rerun in isolated dir; baseline untouched) |
| Agent discovery/tools | 66 tool descriptors (8.4.1) | 79 descriptors (+13; `factor versions/diff/restore` and `research execution list` are CLI-only) and capabilities map; 3 new Skills + references + executed example |
| Web | Factor Library/Detail built-in/legacy only | Read-only custom research factor rows/detail panel (definition/version/validation/runs/resources/reproduction/failure reason); GET-only preserved |
| Tests | 697 passed / 2 skipped; 59 Vitest; 28 Playwright | **741 passed / 2 skipped; 60 Vitest; 28 Playwright**; ruff clean |
| Formal alpha/paper trading promotion | Forbidden/absent | Still forbidden/absent (custom factors are research assets only) |

## 5. Ten final questions (implementation-stage answers; final post-acceptance answers in §9)

1. **Can a fresh Agent define and evaluate a new factor without editing QuantLab source?**
   Implemented and verified in synthetic tests (expression + Python SDK + CLI + Skills).
   *Fresh-agent independent confirmation: COMPLETED — see §9 (acceptance A–D reports in `docs/research/phase8_4_2/`).*
2. **Are declarative and Python paths unified?** Yes for metadata contract, PIT slices,
   validation checks, evaluation analytics, portfolio backtest integration (both drive the
   generic Spec V2 engine via frozen values), immutable experiment records, reports and
   reproduction. They differ intentionally only in execution (safe engine vs
   approval-gated Python through the controlled backend).
3. **Is Agent-generated Python actually sandboxed?** **No** on this host. Only reviewed,
   explicitly approved code runs via `TrustedSubprocessBackend`
   (`REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`); isolated container is `UNAVAILABLE`
   (Docker daemon absent, Podman no machine, no VM images) and is never silently substituted.
   Unverified claims are not made.
4. **How is approval gated?** `research execution approve` requires a non-empty `--approver`
   and `--review-hash`/`--review-file`; approval binds exact `code_hash`, `metadata_hash` and
   auxiliary file hashes; any change invalidates it; no auto-approval/bypass exists (tested).
5. **Are look-ahead and PIT constraints enforced?** Factor code gets only declared PIT fields
   up to the requested `end` with no labels (`labels_included=false`); validation runs a
   3-way truncation + future-perturbation check with sample diffs; a deliberate leak test
   fails as expected. Checks alone cannot prove absence of look-ahead (disclosed).
6. **Is lifecycle honest (no auto alpha)?** `DRAFT→VALIDATING→VALIDATED→RESEARCHED` (+
   explicit REJECTED/ARCHIVED); validation PASS is required for VALIDATED; RESEARCHED means
   exploratory evaluation, never an alpha verdict; no auto-promotion to paper/formal library
   (tested).
7. **Are versions/reproducibility preserved?** Content-hashed immutable version snapshots;
   editing under an existing version rejected; diff/restore; runs/values/experiments
   append-only; `factor reproduce` classifies IDENTICAL/NUMERICALLY_EQUIVALENT/DIFFERENT/
   MISSING_ARTIFACT (synthetic flows reproduce IDENTICAL); completed experiments cannot be
   overwritten; custom-factor backtest study `research reproduce --mode full` recomputes the
   approved factor code via the controlled backend and re-runs the engine in an isolated
   directory (synthetic: factor IDENTICAL, study NUMERICALLY_EQUIVALENT/IDENTICAL; cache
   verification IDENTICAL; baseline untouched); tampering with frozen values/meta/validation
   evidence is rejected via sha256 verification.
8. **Are resource limits enforced as documented?** Factor compute defaults 4 CPU / 8 GiB /
   900 s / concurrency 1 / 512 MiB output; trusted backend enforces wall timeout,
   RLIMIT_CPU/FSIZE, approximate RSS-poll kill, global lock, stdout/stderr caps and process
   cleanup; filesystem/network isolation not enforced (disclosed); full backtest engine is
   not capped at 8 GiB (baseline ~8297 MB; separate 32 GiB reference profile). Tested with
   timeout, memory, output, stdout, busy-lock and cancel cases.
9. **Does validation cover the required checks?** Yes: schema/time-index/NaN/Inf/coverage/
   constant/extremes, missing-value injection, short-history boundary, repeat determinism,
   symbol permutation, finite-support-aware 3-way truncation + future perturbation (min
   finite overlap, no vacuous PASS), duplicate heuristic vs built-ins, optional independent
   reference comparison, resource limits, advisory static scan (18 checks expression / 19
   checks Python incl. metadata/code-hash). Built-in duplicate/near-duplicate disclosure is
   a non-blocking WARN with full evidence (policy `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`)
   carried into the validation record and backtest lineage/report/experiment records; every
   FAIL blocks validation/backtest. WARNs (e.g. no/stub/unapproved reference, not-enforced
   isolation, tmp quota not enforced) are disclosed.
10. **What remains open?** (a) container backend real execution / network-blocked /
    unmounted-data tests unverified until a runtime is enabled; (b) trusted subprocess is not
    an OS sandbox; (c) custom factors still never auto-enter paper trading / formal strategy
    library (forbidden promotion); (d) validation cost (~9 executions) on full market;
    (e) small-sample duplicate check and advisory static scan limits; (f) custom-factor
    backtest uses frozen values over the recorded period/data_version (a wider window or
    different data_version requires re-running the factor), and look-ahead invariance is
    verified at validation time + full-reproduction recompute rather than re-derived from an
    AST inside the engine; (g) **independent acceptance A–D completed (see §9); independent
    reviews round 1 A–D completed at `a05d30b` and all P1 + feasible P2 findings fixed**
    (see REVIEW / CORRECTIONS; a second independent review round is a coordinator
    decision); all 2016–2025 work remains EXPLORATORY.

## 6. Coordinator instructions — fresh independent acceptance A–D

Use **fresh Claude Code / Codex sessions** (one per acceptance) with a separate isolated
artifacts directory (never production artifacts); the warehouse `data/` is read-only:

```bash
export QL_DATA=$HOME/quantlab/data                      # read-only real warehouse
export QL_ART=/tmp/ql_accept_842_<A|B|C|D>              # isolated research artifacts dir
uv run quantlab --data-dir "$QL_DATA" --artifacts-dir "$QL_ART" doctor --json
uv run quantlab --data-dir "$QL_DATA" --artifacts-dir "$QL_ART" research execution backends --json
```

Give the fresh agent only its research task and the Skills (`skills/quantlab/SKILL.md`,
`skills/custom-factor-development/SKILL.md`, `skills/factor-validation/SKILL.md`,
`skills/research-execution/SKILL.md`) — not platform source and not these notes:

- **A** — custom factor implementing 20-day illiquidity (absolute return per trading amount
  over a 20-day trailing window) via the Python SDK (or expression if expressible), with
  metadata/parameters/lookback, independent reference in `tests/reference.py`, workspace
  tests, validation, evaluation (`factor run`), inspection and reproduction.
- **B** — custom factor implementing market-model residual volatility over 60-day and
  120-day windows (rolling OLS residual std of stock returns on market return), with
  validation/reference/evaluation/reproduction for both windows (two versions/parameter
  sets as appropriate; parameter changes must be registered versions).
- **C** — custom factor implementing downside, ordinary and upside beta (rolling beta on
  down-market, all-market and up-market days as parameterized variants), with
  validation/reference/evaluation/reproduction.
- **D** — an independently proposed novel factor of the agent's choice, fully specified
  mathematically, implemented through the generic SDK, validated, evaluated, inspected and
  reproduced (no platform-specific code allowed).

Workflow each agent follows (documented in Skills only):

```bash
R="uv run quantlab --data-dir $QL_DATA --artifacts-dir $QL_ART"
$R research workspace create --research-id <rid> --question "<q>" --hypothesis "<falsifiable h>" --json
$R factor init --research-id <rid> --factor-id <fid> --definition-type python \
  --name "<name>" --description "<d>" --formula "<exact definition>" \
  --required-fields <fields> --lookback <n> --parameters '<json>' \
  --source-type AGENT_GENERATED --source-reference "<agent/session>" --json
# agent edits factors/<fid>/factor.py, tests/reference.py (independent; must not import factor.py),
# tests/test_factor.py; keep class attributes in sync with metadata.yaml
$R factor register --research-id <rid> --factor-id <fid> --json
# -> returns code_hash; agent requests review approval (coordinator runs the next command)
```

**Coordinator approval (required because container backend is UNAVAILABLE on this host):**
after the agent's files are final (any later edit invalidates approval), the coordinator
records approval bound to exact content hashes:

```bash
$R research execution approve --research-id <rid> --factor-id <fid> --version <ver> \
  --approver <coordinator-name> --review-hash <sha256-of-reviewed-code/metadata/tests/ref> \
  --notes "reviewed by coordinator for acceptance <A-D>" --json
```

(The approval hash should be a real sha256 of the reviewed files/diff; `--review-file` may
point to a saved review note whose sha256 is recorded. Never use a placeholder hash for
real acceptance. If the agent edits `factor.py`, `metadata.yaml`, `tests/reference.py` or
`tests/test_factor.py` afterwards, it must bump `factor_version`, re-register and obtain a
new approval.)

Then the agent continues (include the full required flow: evaluate -> validate ->
portfolio backtest with costs/CSI500/random control/robustness -> report -> experiment
archive -> full recomputation reproduction):

```bash
$R factor test --research-id <rid> --factor-id <fid> --json
$R factor validate --research-id <rid> --factor-id <fid> --start 2016-01-01 --end 2025-12-31 --json
$R factor run --research-id <rid> --factor-id <fid> --start 2016-01-01 --end 2025-12-31 \
  --horizon 5 --decay-horizons 1,5,10,20 --frequency weekly --min-names 30 --json
$R factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id> --json
$R factor inspect --research-id <rid> --factor-id <fid> --json

# portfolio backtest of the validated frozen values through the generic Spec V2 engine
$R lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid> \
  --factor-version <ver> --factor-run-id <run_id> --research-id <rid> \
  --start 2016-01-01 --end 2025-12-31 --horizon 5 --top-n 30 --rebalance weekly \
  --max-weight 0.10 --neutralize cap,industry \
  --benchmarks theoretical_equal_weight,csi500,random_top_n \
  --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]}]' \
  --json
$R lab backtest results --id <rid> --json
$R lab report inspect --id <rid> --json
$R lab experiment list --research-id <rid> --json
$R research reproduce --id <rid> --mode cache_verification --json
$R research reproduce --id <rid> --mode full --json
```

If the factor workspace id differs from the backtest study id, set `--factor-research-id`
to the factor workspace and `--research-id` to the backtest study; the factor run period
must cover the backtest window on the current `data_version`, and validation must have
PASSed. `--benchmarks` defaults to theoretical EW + CSI500 + random_top_n; `--robustness`
and `--variations` accept JSON lists (generic parameter sweeps/overrides); `--neutralize`
accepts `cap`, `float_cap`, `industry`, `liquidity` or fields/factors. Because the factor
files/tests/reference were already approved and unchanged, `research reproduce --mode full`
recomputes the approved Python code through the controlled backend; if approvals are
missing it reports `APPROVAL_REQUIRED` honestly. Evidence to preserve now also includes the
backtest workspace (`configs/spec_v2.yaml`, experiments, report JSON/Markdown/HTML), lab
experiment records with factor lineage, and the reproduction result JSON with
`external_factor_reproduction`.

Acceptance evidence to preserve (under an isolated directory): workspace manifest/plan,
factor metadata/versions, validation.json, run result JSON + values, experiment record,
execution records (backend/isolation claim/approval/limits), reproduction record. Reminders:
2016–2025 is EXPLORATORY; if validation reports WARN/FAIL or a factor is duplicate of a
built-in, report it honestly; do not tune on 2026 forward data; do not modify core source,
data/ or production artifacts; trust/subprocess isolation is NOT an OS sandbox (disclosed).

After acceptance, the coordinator can optionally store sanitized evidence under
`docs/research/phase8_4_2/` and update this RESULTS doc's acceptance section (not pre-filled
here).

## 7. Post-checkpoint fix — generic custom factor portfolio backtest integration

The earlier checkpoint (`5802ee4`) disclosed "Python factors are factor-evaluation assets
only / not wired into portfolio backtest". That limitation is **fixed generically** without
a duplicate engine or task-specific code:

- **Generic engine mechanism:** `engine/external_factors.py` adds an `external_factor`
  feature kind to Spec V2; `spec_v2._norm_features`, `compiler`, `executor`, `report`,
  `expander`, `registry` support frozen external factor values with full lineage
  (factor_id/version/research_id/run_id, code/metadata/content hashes, data_version, as_of,
  computed_at, values/meta/validation sha256, lookahead PASS evidence, approval id). Values
  are hash-verified, aligned to the PIT panel, masked to NaN after the spec data `end`
  (future labels never enter), and recorded in lineage artifacts. During full study
  reproduction the engine's truncation check uses the recorded 3-way look-ahead validation
  evidence for external features and still re-evaluates expression features built on them.
- **Custom factor -> engine bridge:** `lab/custom_factor_backtest.py` resolves a registered
  factor version + recorded run (validation PASS with `truncation_check` and
  `future_data_perturbation` PASS; frozen values covering the backtest window on the current
  `data_version`; approval recorded for Python) into the external reference, and
  `prepare_full_reproduction` recomputes the approved factor code during
  `research reproduce --mode full`, compares recomputed values to the frozen artifact, and
  feeds numerically equivalent recomputed values to the isolated engine rerun.
- **Existing engine reused unchanged for portfolio semantics:** PIT universe filters,
  neutralize transformations (`cap`/`float_cap`/`industry`/`liquidity`/fields),
  next-open/lots/T+1/delisting execution, transaction costs (commission/min/stamp/transfer/
  slippage/multiplier), benchmarks (`theoretical_equal_weight`, `csi500` index,
  `random_top_n` control, optional matched-random), robustness and variation expansion,
  immutable lab experiment records (now carrying factor lineage), and deterministic 26-
  section report with `external_factor_provenance`.
- **CLI:** `lab backtest run --custom-factor --factor-id <fid> [--factor-version <v>]
  [--factor-run-id <run>] [--factor-research-id <rid>] [--robustness JSON]
  [--variations JSON]`; `factor run` next actions link to this command; `research
  reproduce --id <study> --mode cache_verification|full`; `lab experiment reproduce` routes
  through the registered study and returns `external_factor_reproduction`.
- **Web:** read-only custom factor detail now also aggregates linked backtest experiments
  (including cross-workspace records with matching `factor_research_id`) and exposes
  factor values hash/run lineage; no new write endpoints or frontend changes.
- **Synthetic evidence:** see §3 bullet "Custom-factor portfolio backtest" and
  `tests/unit/test_phase8_4_2_backtest_integration.py`,
  `tests/integration/test_phase8_4_2_cli.py::test_cli_python_custom_factor_portfolio_backtest_report_reproduce`.
  Measured full regression after the fix: **732 passed / 2 skipped, 0 failed** backend, ruff clean;
  frontend unchanged (60 Vitest / 28 Playwright from prior checkpoint remain valid; no
  frontend files touched by this fix).
- **Remaining honest limits after fix:** custom factors still never auto-enter paper
  trading/formal strategy library; backtest consumes frozen values for the recorded period
  and data_version (wider window/different data_version requires re-running the factor);
  full recomputation reproduction requires the recorded approval and re-executes approved
  code via the controlled backend (container backend still UNAVAILABLE on this host);
  engine look-ahead evidence for an external feature is the recorded validation evidence
  plus the full-reproduction value comparison rather than an AST re-evaluation.

## 8. P1 platform fixes from independent acceptance A/D evidence

Observed before fix (acceptance workspaces, read-only evidence):

1. **`factor test` failed when workspace tests imported the independent reference.** A/D
   execution records (`exec_20270102011226_2a30472d`, `exec_20270102011221_cb9717d9`) showed
   `E_FACTOR_EXECUTION_FAILED` exit 2 with `ModuleNotFoundError: No module named 'reference'`
   at `from reference import compute_reference`. Root cause: test-mode staging copied only
   `factor.py` and the test file into `work_dir`, omitting the approved workspace
   `tests/reference.py` even though docs list it as an auxiliary and approvals include its
   hash.
   **Fix:** test-mode staging now resolves the workspace reference file (same
   `factor_reference_file` resolution as reference mode), copies it read-only as
   `reference.py` into `work_dir` when present, and the execution-layer approval check for
   `mode=test` includes all auxiliary hashes (`tests/test_factor.py` + `tests/reference.py`)
   so adding/changing reference or test file requires a new approval. Container test mode
   exposes the read-only `/work` mount with `PYTHONPATH=/work:/opt/quantlab/src` / `PYTHONDONTWRITEBYTECODE=1`
   so staged `factor.py`/`reference.py` resolve. Tests that do not import reference still
   run. Regression tests: `test_test_mode_stages_approved_reference_and_invalidates_on_change`
   (unit) and CLI integration test files now `from reference import compute_reference`.
2. **Exact built-in duplicate blocked mandated acceptance A (20-day Amihud ILLIQ replica).**
   Validation reported FAIL only on `duplicate_factor` (exact match with built-in
   `amihud_20`, pearson 1.0, rank 1.0, n_overlap 560), blocking validation PASS and therefore
   backtest.
   **Fix (generic policy):** `duplicate_factor` is now an informational/non-blocking WARN
   (`policy=NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`, `blocking=false`) with full evidence
   (matched built-in factors, exact_match/pearson/rank_corr/n_overlap, duplicate_class,
   sample); overall validation status is PASS when no critical check fails. Critical checks
   (metadata, dependency/code hash, input fields, output schema, time index, NaN/Inf,
   coverage, constant, missing-value handling, window boundary, repeat determinism, symbol
   alignment, 3-way truncation, future perturbation, reference comparison, resource limits)
   still FAIL and block backtest. `validation.json` retains `warnings`,
   `validation_policy`, and `duplicate_factor_evidence`; the backtest external-factor
   lineage/spec feature, report `external_factor_provenance`, and immutable experiment
   records carry `validation_warnings` and `duplicate_factor_evidence`. Regression tests:
   updated duplicate validation tests (unit + CLI + web display) and
   `test_builtin_duplicate_factor_is_nonblocking_and_recorded_in_backtest_lineage`
   (expression replica of `momentum_20` validates PASS with duplicate WARN, runs and
   backtests successfully with lineage preserved).

3. **Rejected immutable backtest run mutated the workspace working config.** Acceptance D
   attempted a second `lab backtest run --custom-factor` under the same `research_id` with a
   changed spec; it returned `E_SPEC_IMMUTABLE` but had already overwritten
   `artifacts/research/<rid>/configs/spec_v2.yaml` (registry spec stayed intact).
   **Fix:** `engine.registry.preflight_register_spec` performs read-only
   validate/compile/immutability checks, and `lab backtest run` calls it BEFORE
   `init_workspace`, working-config writes or registry writes. On `E_SPEC_IMMUTABLE` (or
   any preflight rejection) the failed attempt is recorded in the experiment archive
   (`FAILED`, artifacts list only the existing prior config; the post-fix `5e78ce3` error
   message includes `[code=E_SPEC_IMMUTABLE]` — the retained pre-fix acceptance D FAILED
   record predates that tag, see `docs/PHASE8_4_2_CORRECTIONS.md`) while the working config
   bytes/inode, registry version/spec/plan hashes,
   report and study artifacts remain untouched. Regression test:
   `test_rejected_immutable_spec_does_not_mutate_working_config_or_artifacts`.
4. **Variation overrides for `transformations` were a no-op.** Acceptance D variation
   `{"name":"raw_unneutralized","overrides":{"transformations":[]}}` produced the same
   config hash and identical metrics as baseline. Root cause: (a) `apply_overrides`
   replaced `spec.transformations` but left signals pointing at the removed transformation
   output; (b) the executor's experiment signal matrix always used base-plan
   feature/transform arrays (ignoring the effective spec's transformations); (c) experiment
   cache keys omitted transformations and experiment `config_hash` covered only the
   portfolio config, so neutralized/unneutralized variants looked identical.
   **Fix (generic):** `apply_overrides` now remaps signals whose feature was an output of a
   removed transformation back to that transformation's input feature (recursively) when
   signals are not explicitly overridden (so `transformations: []` yields the raw signal);
   the executor computes and caches effective feature/transformation arrays for variations
   whose effective `features`/`transformations` differ from the base plan and uses them for
   that experiment's signal; `experiment_cache_key` includes effective transformations and
   feature signatures; experiment `config_hash` now combines the portfolio config hash with
   effective signals/transformations/features used (with `portfolio_config_hash` and
   `effective_spec_hash` also recorded); report `experiment_design.experiments` and
   immutable lab experiment records carry variation `config_hash`, `effective_spec_hash`,
   `effective_transformations`, `effective_signal_feature` and `overrides`. Existing
   `top_n`/`rebalance`/`cost_multiplier`/neutralize-list variations continue to work;
   baseline runs are unchanged by the presence of variations. Regression test:
   `test_transformations_override_variation_removes_neutralization_generically` (baseline
   `--neutralize cap,industry` + `raw_unneutralized` gives a distinct config hash/plan and
   different cumulative return/Sharpe, nested portfolio/cost override remains distinct,
   baseline matches a baseline-only study, report/lab lineage records the variation config
   hashes and effective transformations).

Verification after fixes: targeted Phase 8.4.2 tests pass; full backend regression
**732 passed / 2 skipped, 0 failed**, ruff clean. No acceptance workspace, production artifact or data was
modified.

### Independent review round 1 findings fixed (a05d30b → this commit set)

All P0/P1/P2 findings from independent reviews A–D were addressed on the branch; see
`docs/PHASE8_4_2_REVIEW.md` §"Independent review round 1 (a05d30b) findings and fixes" for
the per-finding disposition and commit SHAs, and `docs/PHASE8_4_2_CORRECTIONS.md` for the
acceptance-report/evidence corrections (validation check counts 19/18, tool catalog 79/13,
acceptance B sha sentence, D counts, C discarded RUNNING residue disclosure, D h20 quantile
caveat, pre/post-fix `[code]` wording, "Skills/CLI + disclosed docs, no platform source",
excess-return definition, duplicate sampling heuristic). Summarized fixes: no vacuous
validation PASS (min finite overlap + finite-support-aware cutoffs + finite-rich samples);
horizon-aware quantile labels (h20 overlapping returns no longer presented as weekly
portfolio returns; non-overlapping h-aligned period metrics); execution lock before PIT
slice + cleanup on BUSY/exception; optional reference non-blocking (stub/unapproved WARN;
resource_limits excludes optional reference); append-only immutable validation evidence
(`validation_records/`, first `validation.json` immutable; blocked preflight ephemeral;
re-validation keeps completed studies reproducible); container approval always required +
corrected container mount/test-mode/RUNNING/cancel builder; tool catalog counts; runnable
next_actions; restore restores snapshotted tests/reference; tmp quota disclosure; private
paths removed; read-only metadata opens (no data/ sidecars); procedural approval documented;
workspace tests/reference bound to version snapshot (`E_FACTOR_CONTENT_MISMATCH`); semantic
version ordering; MISSING_ARTIFACT/FAILED classification fixes; factor reproduce manifest
verification; idempotent study rerun; result-artifact linkage; failed-validation lifecycle
event; Web path relativization + execution reason display; docs/skills/acceptance
corrections; minimal `docker/Dockerfile.research` shipped; remaining honest limits
preserved (container backend UNAVAILABLE/unverified, trusted subprocess not a sandbox,
approval procedural, custom factors never promoted).

### Independent review round 2 findings fixed (218428c → this commit set)

Independent reviews A–D round 2 at `218428c` returned FIX REQUIRED (0 P0, 4 P1, 19
P2/residual entries); all P1 and feasible P2 findings were fixed on this branch; see
`docs/PHASE8_4_2_REVIEW.md` §"Independent review round 2 (218428c) findings and fixes"
for the per-finding disposition and `docs/PHASE8_4_2_CORRECTIONS.md` §1a/§2. Summary:
engine backtest report quantiles now pass `label_horizon`/frequency/spacing (h20 reports
label `20d forward returns`, null `group_mean_weekly_return`, non-overlapping horizon-
aligned levels, `overlap_warning`; excess-return definition rendered in HTML/Markdown;
D §6.3/§6.5 backtest-report quantile figures caveated as overlapping 20d, not weekly
portfolio returns); deleting optional workspace tests/reference no longer blocks
test/run/validate (absent optional = no mismatch, validation no-reference WARN), while
present-but-changed/extra files give `E_FACTOR_CONTENT_MISMATCH` consistently from
approve/test/validate/run and `factor inspect` lists `auxiliary_snapshot_mismatches`
(validate returns ephemeral `CONTENT_MISMATCH`, no persisted FAIL/lifecycle change);
`validation.json` placeholder fixed (no registration null placeholder; legacy null
replaced once; non-null immutable; record bodies `persisted: true`); legacy scheme-1
`metadata_hash` compatibility for pre-upgrade version records (scheme marker
`metadata_hash_version: 2`, legacy hash comparison, idempotent re-register, inspect/test/
validate/run/restore work); look-ahead cutoffs include late tail; frequency-aware
`periods_per_year`; Dockerfile explicit COPY + deps (`numpy polars pyyaml pytest`) +
`.dockerignore` + lazy `quantlab.lab` exports; container RUNNING stores runtime and cancel
uses detected runtime; non-empty-WAL metadata reads copy to a private temp snapshot (no
data/ sidecars); prerelease version ordering; corrupt parquet manifest-first structured
classifications; structured cache-verification errors; standalone test fixes; documented
re-validation→identical rerun `E_SPEC_IMMUTABLE`.

Verification after round-2 fixes: full backend regression **741 passed / 2 skipped, 0
failed** (`uv run pytest`, 398.64 s), ruff clean; standalone selections
(`-k "manifest_tamper or classification_priority or rejected_immutable_spec or
transformations_override or preflight_rejects"`) pass; frontend untouched (60 Vitest / 28
Playwright from the prior checkpoint remain valid; no frontend files changed). No
acceptance workspace, production artifact or data was modified.

## 9. Independent acceptance A–D (completed on commit `e508243`)

Four fresh Orca workers (no development context, independent git worktrees based on
`e508243`; Phase-1 work ran on `7954fea` and switched to `e508243` after the platform fix,
with `5e78ce3` landed after acceptance; isolated `/tmp/ql_accept_842_{A,B,C,D}` artifacts,
production `data/` read-only) built custom Python factors from Skills/CLI plus disclosed
docs/example configs (no platform `src/quantlab` source reads), requested approval with
exact hashes, and
after coordinator review/approval executed the full flow: factor test, unified validation,
weekly factor runs, portfolio backtests through the generic Spec V2 engine, reports,
experiment archive and reproduction. None edited platform source or approved files.
Full sanitized reports and JSON are stored in `docs/research/phase8_4_2/`.

| Study | Factor / versions | Fresh-agent built from Skills/CLI | Factor test & validation | Real 2016–2025 result (EXPLORATORY) | Backtests (weekly Top30 low/expected side, costs) | Reproduction |
|---|---|---|---|---|---|---|
| A Amihud ILLIQ 20d | `amihud_illiq_20@1.0.0` (code `d45381c7…`) | yes; 0 platform source reads (Skills/CLI + disclosed docs) | test 9/9 PASS; validation PASS 17 PASS/2 WARN/0 FAIL of 19 Python checks (non-blocking duplicate of built-in `amihud_20` rank 1.0 + resource_limits) | 5d RankIC **+0.0352** (HAC t 4.78, IC +0.0110 t 2.83), h20 +0.0647 (t 5.08); theoretical G5−G1 +0.38%/wk; expression-equivalent cap+industry+liquidity residual RankIC **−0.0301** (t −7.85) sign reversal → frozen falsification met | primary `ql_accept_842_a` (5 exp): cum **−38.50%** ann −4.92% Sharpe −0.1335 MDD −63.38% costs 217,296 vs EW +56.93% / CSI500 −1.97% / random −68.16%; liquidity variant `ql_accept_842_a_liq`: **−98.56%** Sharpe −1.98; variants monthly −1.38%, cost_2x −55.24%, top20 −36.35%, top50 −25.95%; quality gate FAIL | factor IDENTICAL (9,842,253 vals, diff 0); cache IDENTICAL; full **NUMERICALLY_EQUIVALENT**, external factor IDENTICAL, 31 nodes, internal 62.6s, peak 12.18GB |
| B Market-model residual vol 60/120d | `mm_resid_vol@1.0.2` (60d, code `5b8088df…`) + `1.1.2` (120d, code `3345c3d3…`) | yes; 0 `src/quantlab` reads | test 15/15 each PASS; validation 1.0.2 17 PASS/2 WARN/0 FAIL (duplicate `volatility_60` rank 0.9571 non-blocking + resource_limits), 1.1.2 18 PASS/1 WARN/0 FAIL; truncation/future 0.0; reference 1.39e-17 | 60d RankIC h5 **−0.0629** (t −9.30, ICIR −0.432) / h20 −0.0973 (t −8.92); 120d h5 −0.0545 (t −7.70) / h20 −0.0874 (t −7.57); h1/h2 positive reversal retained; 5-group monotone G1>…>G5 at h5/h20; turnover 21.5%/12.0%; 1-factor market-model proxy, not multifactor idio vol | 60d `ql_accept_842_b` (6 exp): cum **+127.24%** ann 8.89% Sharpe 0.509 MDD −41.46% costs 375,076 turnover 22.56× vs EW +56.93% (excess 2.17%, IR 0.229); 120d `ql_accept_842_b_bt120` (6 exp): cum **+162.86%** ann 10.54% Sharpe 0.566 MDD −37.53% costs 297,517 turnover 14.93× (excess 3.88%, IR 0.399); 2× cost 67.83%/113.00%, zero-cost 206.56%/224.32%; neutralized RankIC −0.0584 (t −10.30) / −0.0516 (t −8.72); attribution large `volatility_20` exposure 0.285/0.288; quality gate FAIL | factor IDENTICAL ×4 runs; cache IDENTICAL both; 60d full **NUMERICALLY_EQUIVALENT**, external factor IDENTICAL, values/metrics diff 0.0, 32 nodes, internal 58.4s, peak 13.45GB; 120d full NOT RUN (disclosed); liquidity variant NOT RUN (dry-run only) |
| C Downside/ordinary/upside beta 120d | `beta_downside`, `beta_ordinary`, `beta_upside` `@1.0.0` (codes `3c78829b…`, `cd9e0dea…`, `13cd711b…`) | yes; 0 platform source reads | test 11/11 each PASS; validation 18 PASS/1 WARN/0 FAIL each (resource_limits); coverage 0.9916; reference max diff 6.66e-16/6.66e-16/8.88e-16; truncation/permutation/determinism 0.0; duplicate PASS max rank corr 0.7167/0.8655/0.6174 | **Frozen hypothesis NOT SUPPORTED** (retained, no flip): h5 RankIC downside **−0.00430** (t −0.54), ordinary −0.01271 (t −1.30), upside −0.01053 (t −1.46); h20 −0.00697/−0.01666/−0.01347 (|t|≤1.08); mean IC positive; theoretical low-beta G1 underperforms G5 (G1−G5 −0.188%/−0.137%/−0.051% per week, t −1.73/−1.01/−0.50); monotonicity slightly positive; cross-factor rank corr down~ord 0.743, down~up 0.338, ord~up 0.639; turnover 17.6/12.8/20.6% | studies `ql_accept_842_c_bt_{downside,ordinary,upside}` (6 exp each): baseline cum **−72.90%** (Sharpe −0.454, costs 149,593) / **−60.07%** (−0.388, 148,747) / **−43.85%** (−0.161, 175,426) vs EW +56.93%, CSI500 −1.97%, random −68.16%; neutralized signal RankIC −0.01044 (t −1.857) / −0.01689 (t −2.270) / −0.01098 (t −2.019); peaks 8.9/11.6/11.0GB; quality gate FAIL all three | factor IDENTICAL ×3 (values diff 0.0); cache IDENTICAL all 3; primary downside full **NUMERICALLY_EQUIVALENT**, external factor IDENTICAL, 32 nodes, 57.1s, peak 13.12GB; ordinary/upside full NOT RUN; liquidity variant skipped (disclosed) |
| D Novel factor signed amount imbalance 20d | `signed_amount_imbalance_20@1.0.1` (code `eb91679e…`; superseded 1.0.0 test-assertion failures disclosed) | yes; 0 `src/quantlab` reads (Skills/CLI + disclosed docs) | test PASS (1.0.0 had 3 wrong test assertions, v1.0.1 test-only fix re-approved; formula unchanged); validation 18 PASS/1 WARN/0 FAIL of 19 Python checks (resource_limits); truncation/perturbation/permutation/determinism/reference max diff 0.0; duplicate max rank corr 0.7537 | primary h20 weekly RankIC **−0.03734** (HAC t −5.66, p 1.49e-8, ICIR −0.3596, n=507); h5 −0.02806 (t −6.61), h10 −0.03107 (t −5.78), h1 +0.00648 (t +1.32); **quantile caveat (see below):** Q1 cum 42.80× vs Q5 1.70× are platform-era overlapping 20d forward-return statistics compounded at weekly signal dates (not weekly portfolio returns); Q1−Q5 mean 20d forward-return spread +0.5747% (overlap-aware HAC t 2.87), monotonicity imperfect (Q2 highest, Spearman −0.096); turnover 73.5%/rebalance; hypothesis H1 SUPPORTED, H3 neutralized RankIC −0.03478 (t −6.63), liquidity −0.03072 (t −6.09), **H4 tradability NOT SUPPORTED** | primary `ql_accept_842_d` (7 exp): cum **−27.65%** ann −3.30% vol 23.03% Sharpe −0.0296 MDD −66.68% costs 687,112 (87.1% avg NAV) trades 23,561 turnover 70.16× vs EW +56.93% / CSI500 −1.97% / random −68.16%; cost0 +79.67%, cost2 −74.69%, top20 −49.52%, top50 −10.24%, monthly −27.96%; liquidity study `ql_accept_842_d_liq`: −26.18% Sharpe −0.0057 costs 651,806; true raw study `ql_accept_842_d_raw`: **−61.49%** Sharpe −0.301 MDD −78.67% costs 497,827; failed immutable-spec attempt retained; quality gate FAIL | factor IDENTICAL; cache IDENTICAL primary/liq/raw (20/13/14 nodes); primary full **NUMERICALLY_EQUIVALENT**, external factor IDENTICAL, values diff 0.0, all 7 experiments metrics diff 0.0, 33 nodes, 110.3s, peak 9.57GB; liquidity full NUMERICALLY_EQUIVALENT, external IDENTICAL, 26 nodes, 50.8s, peak 12.16GB; raw full not run (disclosed) |

**Common disclosures:** all 2016–2025 results are EXPLORATORY (not independent OOS; history
previously viewed); no prospective validation, no broker/live trading, no formal alpha;
quality gate FAIL on critical `survivorship` and non-critical `delisting` for every study
(plus 10 warnings; `formal_alpha_allowed=false`, `exploratory_allowed=false`); legacy
`factor neutralize/correlate/evaluate` do not accept custom research factors
(`E_UNSUPPORTED_CAPABILITY`; neutralization exercised in the backtest engine and via
expression-equivalent validation); data gaps (ST SZSE-only history, incomplete suspension/
limit history, estimated delisted float overlay, PIT industry coverage from 2015-01-30,
price-only CSI indices, model-conditional capacity) remain as documented; the container
backend stayed UNAVAILABLE and all execution used the reviewed trusted local subprocess
(not an OS sandbox). Platform defects discovered by acceptance and fixed on the branch:
test-mode omitted approved `tests/reference.py` (fixed `e508243`); built-in duplicate
blocked validation/backtest (now non-blocking WARN disclosure `e508243`); rejected
immutable-spec rerun overwrote workspace `configs/spec_v2.yaml` (fixed in P1b commit with
read-only preflight before writes); variation overrides for `transformations` were a no-op
(fixed in P1b commit with effective per-experiment transformation evaluation and config
hashes). Not-run items (B 120d full, B liquidity, C ordinary/upside full, C liquidity,
D raw full) are explicitly disclosed in the reports; no result was fabricated.
**Post-review evidence corrections** (acceptance artifacts unchanged; see
`docs/PHASE8_4_2_CORRECTIONS.md`): (i) the h20 quantile metrics in D (and B's h20 runs)
were computed by the pre-fix platform that hard-coded a "5d forward returns" note and
compounded overlapping 20d forward returns at weekly signal dates — direction/significance
of the Q1−Q5 spread (overlap-aware HAC t) is unaffected, but A-level sum/Sharpe/MDD figures
are NOT weekly portfolio returns; this also applies to D §6.3/§6.5 engine backtest-report
quantile blocks (Q1 cum 45.35×/46.90×, "mean weekly" 0.007741/0.007936 are overlapping
20-day forward-return statistics, not weekly portfolio returns; executable primary
−27.65%, raw −61.49%), which now carry explicit caveats; the corrected platform labels the
actual horizon (including the engine backtest report path), computes level metrics on
non-overlapping horizon-aligned periods, and nulls `group_mean_weekly_return` when
horizon != spacing; (ii) acceptance B's Markdown sentence
claiming recomputed values sha256 "matches recorded values sha256 False" is corrected in
that report (hashes are identical; the overall classification `NUMERICALLY_EQUIVALENT` is
not the values sha comparison); (iii) acceptance D's record counts are corrected in that
report (9 SUCCEEDED of 10 records; 40 execution records); (iv) acceptance C's discarded
wrong-id attempt is disclosed to have left a registered `RUNNING` engine row + empty study
dir (no experiment/result lost); (v) "Skills/CLI only" is clarified to "Skills/CLI +
disclosed docs/example configs, no platform source"; (vi) `excess ann vs EW` is defined as
`252 * mean(daily strategy return − daily EW return)` (arithmetic annualized active return,
not CAGR difference); (vii) validation check counts are 19 Python / 18 expression; agent
tool descriptors are 79 total (13 new in 8.4.2).

### Final answers to the ten questions after acceptance

1. **Can a fresh Agent define and evaluate a new factor without source edits?** **Yes** —
   four independent fresh agents built and evaluated Amihud 20d, market-model residual
   volatility 60/120d, downside/ordinary/upside beta and a novel signed-amount-imbalance
   factor using Skills/CLI plus disclosed docs/example configs (no platform
   `src/quantlab` source reads), with recorded approvals and no platform source edits.
2. **Unified paths?** Yes — both declarative and Python paths share metadata contract, PIT
   slices, validation, evaluation analytics, frozen-value backtest engine integration,
   immutable experiments, reports and reproduction.
3. **Is Agent Python sandboxed?** **No** on this host — trusted reviewed local subprocess
   only; container backend UNAVAILABLE and never silently substituted.
4. **Approval gating?** Verified in real acceptance: every approved version bound to exact
   code/metadata/auxiliary hashes; test-only revisions (A/D/B/C histories) required new
   immutable versions and coordinator approval; no auto-approval/bypass.
5. **Look-ahead/PIT?** Factor code received only declared PIT fields up to end with no
   labels; all acceptance validations passed 3-way truncation + future perturbation, symbol
   permutation and determinism with max diffs 0.0–1e-16; limitations (checks cannot alone
   prove no look-ahead) disclosed.
6. **Honest lifecycle?** DRAFT→VALIDATED→RESEARCHED; RESEARCHED never means alpha. Two
   frozen hypotheses were NOT SUPPORTED (C beta; D tradability H4), A's relation reversed
   after liquidity control, B's short-horizon sign reversed; all retained without direction
   flips or tuning. Built-in duplicates (A identical `amihud_20`; B 60d highly correlated
   `volatility_60`) are non-blocking WARNs with evidence in validation/report/experiment
   lineage.
7. **Versions/reproducibility?** Confirmed on real 2016–2025 acceptance: immutable versions
   and disclosure of superseded 1.0.0/1.1.0/1.0.1/1.1.1 histories; factor reproduce
   IDENTICAL; cache verification IDENTICAL; full study reproduction NUMERICALLY_EQUIVALENT
   with external-factor recomputation IDENTICAL for A, B 60d, C downside, D primary and D
   liquidity; skipped full runs disclosed; rejected/immutable attempts retained as FAILED
   records; variation override and preflight defects fixed in P1b.
8. **Resource limits?** Factor executions stayed within 4 CPU/8GiB/900s profile (observed
   peak ~0.9–1.2GB) with trusted-backend enforcement of wall/CPU/FSIZE/RSS-poll/lock/output
   caps and process cleanup; full backtest engine peaks ~7.5–13.5GB (not capped at 8GiB);
   filesystem/network isolation NOT enforced in trusted subprocess; container UNAVAILABLE.
9. **Validation coverage?** 18-check (expression) / 19-check (Python) unified validation
   exercised on real factors incl reference comparison (independent reference, max diff
   ≤1e-15), truncation/future perturbation, permutation, determinism,
   missing/constant/extremes, duplicate disclosure and resource limits; advisory static
   scan is not a sandbox. Review round 1 tightened min-overlap/finite-support-aware cutoffs
   (no vacuous PASS) and made the optional reference non-blocking for stub/unapproved.
10. **What remains open?** (a) OS-level container/VM sandbox unavailable — untrusted
    arbitrary code cannot run; (b) trusted subprocess is not a sandbox; (c) no promotion to
    paper/formal library; legacy factor neutralize/correlate/evaluate support only built-ins
    (custom neutralization is via backtest engine/expressions); (d) some optional full
    reproductions and liquidity variants were skipped under coordinator time/memory
    serialization (disclosed per report); (e) acceptance required three test/approval
    revisions (A/D duplicate policy/test staging; B version/test fixes; D test assertions)
    showing Agents can write buggy tests — coordinator review and independent reference
    checks remain essential; (f) all acceptance results are EXPLORATORY and quality gate
    FAIL (survivorship/delisting); no research claim is formal alpha; (g) review round 1
    fixed all reported P0/P1/P2-class issues; a second independent review round remains a
    coordinator decision, and the container backend remains UNAVAILABLE/unverified.
