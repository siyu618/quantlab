# Phase 8.4.2 — Results (implementation stage)

**Status: implementation complete (including the post-checkpoint generic portfolio backtest
integration); independent acceptance A–D (fresh Claude Code / Codex agents) and independent
reviews A–D are PENDING coordinator.** Nothing in this document
claims acceptance or review outcomes. All factor flows verified here use **synthetic TEST
DATA** fixtures (`synthetic_test` / `TEST_DATA`); no real-market factor performance result
is reported in this implementation stage.

Branch: `siyu618/phase8-4-2-agent-generated-factors` (base `9b41591`, Phase 8.4.1 merged
to main). No main merge, no production data/DB/paper/forward/scheduler/broker changes.

## 1. Execution backend availability audit (real host evidence)

Host: Apple M3 Max, 14 CPUs, 36 GB RAM, macOS 14.2.1. Commands and observed outputs
(2027-01-01; `docs/RESEARCH_ISOLATION.md` has full detail):

| Probe | Observed |
|---|---|
| `docker --version` | `Docker version 29.9.1, build dfc520d` |
| `docker info --format '{{.ServerVersion}}'` | rc 1: `failed to connect to the docker API at unix:///Users/zhiyutian/.docker/run/docker.sock ... connect: no such file or directory` |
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
- **Unified validation** (`docs/PHASE8_4_2_DESIGN.md` §checks): 18 structured
  PASS/WARN/FAIL/SKIP checks with samples/diffs incl. 3-way truncation + future
  perturbation, symbol permutation, repeat determinism, NaN injection, short-history
  boundary, duplicate vs built-ins, independent reference (must not import factor.py),
  resource limits, advisory static scan.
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
  backends|approve|list|status|cancel`. 14 new agent tool descriptors in
  `agent/tools.py` and a `custom_factor_development`/`research_execution` map in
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
| Backend full regression | `uv run pytest -q` | **721 passed, 2 skipped, 0 failed** (Phase 8.4.1 baseline 697 passed / 2 skipped + 24 new tests: 13 unit custom-factor, 5 unit custom-factor backtest integration, 4 CLI integration, 2 web; see §8 P1 fixes) |
| New unit tests | `uv run pytest tests/unit/test_phase8_4_2_custom_factors.py -q` | 12 passed |
| New custom-factor backtest integration | `uv run pytest tests/unit/test_phase8_4_2_backtest_integration.py -q` | 5 passed |
| New unit custom-factor tests | `uv run pytest tests/unit/test_phase8_4_2_custom_factors.py -q` | 13 passed |
| New CLI integration | `uv run pytest tests/integration/test_phase8_4_2_cli.py -q` | 4 passed |
| New web API tests | `uv run pytest tests/unit/test_phase8_4_2_web.py -q` | 2 passed |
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
- validation PASS factor: 18 checks, 0 FAIL, 1 WARN (`resource_limits` honest not-enforced);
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
| Custom factor validation | Expression parse + truncation check only | 18-check unified validation (report/reference/permutation/determinism/NaN/short-history/duplicate/limits) with samples/diffs |
| Controlled execution / approval | None for research code; directory isolation only | `TrustedSubprocessBackend` with explicit content-hash approval + limits/cancel/records; `IsolatedContainerBackend` live-probed (`UNAVAILABLE` here) with instructions |
| Resource limits | Spec V2 budgets only; timeout/memory not enforced | Factor-code timeout, RLIMIT_CPU/FSIZE, approximate RSS-poll kill, concurrency 1, output/stdout caps, cleanup; backtest engine separate 32 GiB reference profile |
| Experiment/run lineage | Lab immutable experiment records | Custom factor run creates experiment + run/value/reproduction records; `factor inspect` asset queries; reproduce classifications; portfolio backtest experiments carry factor_id/version/code/content/values hashes + run_id/research_id lineage |
| Custom factor portfolio backtest | Custom factors not usable in portfolio engine | **Integrated** via frozen values into the existing generic Spec V2 engine (`lab backtest run --custom-factor`): PIT universe, neutralization, costs, EW/CSI500/random-control benchmarks, robustness/variations, immutable experiment archive, deterministic report with provenance, cache + full recomputation reproduction |
| Custom factor reproduction | Factor values/metrics reproduce only | Factor reproduce + study cache verification + study full reproduction (approved factor code recomputed via controlled backend, then engine rerun in isolated dir; baseline untouched) |
| Agent discovery/tools | 66 tool descriptors (8.4.1) | 80 descriptors (+14) and capabilities map; 3 new Skills + references + executed example |
| Web | Factor Library/Detail built-in/legacy only | Read-only custom research factor rows/detail panel (definition/version/validation/runs/resources/reproduction/failure reason); GET-only preserved |
| Tests | 697 passed / 2 skipped; 59 Vitest; 28 Playwright | **721 passed / 2 skipped; 60 Vitest; 28 Playwright**; ruff clean |
| Formal alpha/paper trading promotion | Forbidden/absent | Still forbidden/absent (custom factors are research assets only) |

## 5. Ten final questions (implementation-stage answers; acceptance marked pending)

1. **Can a fresh Agent define and evaluate a new factor without editing QuantLab source?**
   Implemented and verified in synthetic tests (expression + Python SDK + CLI + Skills).
   *Fresh-agent independent confirmation: PENDING acceptance A–D.*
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
   symbol permutation, 3-way truncation + future perturbation, duplicate vs built-ins,
   independent reference comparison, resource limits, advisory static scan (18 checks incl.
   metadata/code-hash). Built-in duplicate/near-duplicate disclosure is a non-blocking WARN
   with full evidence (policy `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`) carried into
   `validation.json` and backtest lineage/report/experiment records; critical checks still
   FAIL and block validation/backtest. WARNs (e.g. no reference, not-enforced isolation) are
   disclosed.
10. **What remains open?** (a) container backend real execution / network-blocked /
    unmounted-data tests unverified until a runtime is enabled; (b) trusted subprocess is not
    an OS sandbox; (c) custom factors still never auto-enter paper trading / formal strategy
    library (forbidden promotion); (d) validation cost (~9 executions) on full market;
    (e) small-sample duplicate check and advisory static scan limits; (f) custom-factor
    backtest uses frozen values over the recorded period/data_version (a wider window or
    different data_version requires re-running the factor), and look-ahead invariance is
    verified at validation time + full-reproduction recompute rather than re-derived from an
    AST inside the engine; (g) **independent acceptance A–D and independent reviews A–D
    pending coordinator**; all 2016–2025 work remains EXPLORATORY.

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
  Measured full regression after the fix: **721 passed / 2 skipped** backend, ruff clean;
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
   exposes the read-only `/work` mount with `PYTHONPATH=/work` / `PYTHONDONTWRITEBYTECODE=1`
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
   (`FAILED`, error includes `[code=E_SPEC_IMMUTABLE]`, artifacts list only the existing
   prior config) while the working config bytes/inode, registry version/spec/plan hashes,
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

Verification after fixes: targeted Phase 8.4.2 tests pass (24 tests); full backend
regression **721 passed / 2 skipped**, ruff clean. No acceptance workspace, production
artifact or data was modified.
