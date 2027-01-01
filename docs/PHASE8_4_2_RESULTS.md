# Phase 8.4.2 — Results (implementation stage)

**Status: implementation complete; independent acceptance A–D (fresh Claude Code / Codex
agents) and independent reviews A–D are PENDING coordinator.** Nothing in this document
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
| Backend full regression | `uv run pytest -q` | **714 passed, 2 skipped, 0 failed** (Phase 8.4.1 baseline 697 passed / 2 skipped + 17 new tests: 12 unit custom-factor, 3 CLI integration, 2 web) |
| New unit tests | `uv run pytest tests/unit/test_phase8_4_2_custom_factors.py -q` | 12 passed |
| New CLI integration | `uv run pytest tests/integration/test_phase8_4_2_cli.py -q` | 3 passed |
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
  FAIL; non-duplicate expression (`rolling_mean(amount, 3)`) → PASS;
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

## 4. Before (Phase 8.4.1) vs After (Phase 8.4.2) capability table

| Capability | Before (8.4.1, base `9b41591`) | After (8.4.2) |
|---|---|---|
| Add a new factor without editing core source | Expression only (via `factor evaluate`/Spec V2), no registration/versioning | Expression **and Python `CustomFactor` SDK** with workspace init + versioned registration |
| Arbitrary Python factor logic | Not supported | Supported via workspace `factor.py` through controlled backend (approval-gated; container UNAVAILABLE on host) |
| Factor metadata/versioning | Built-in registry + implementation hash; no user factor assets | Per-workspace factor assets: immutable content/code/metadata hashes, `versions`, `diff`, `restore`, lifecycle |
| Custom factor validation | Expression parse + truncation check only | 18-check unified validation (report/reference/permutation/determinism/NaN/short-history/duplicate/limits) with samples/diffs |
| Controlled execution / approval | None for research code; directory isolation only | `TrustedSubprocessBackend` with explicit content-hash approval + limits/cancel/records; `IsolatedContainerBackend` live-probed (`UNAVAILABLE` here) with instructions |
| Resource limits | Spec V2 budgets only; timeout/memory not enforced | Factor-code timeout, RLIMIT_CPU/FSIZE, approximate RSS-poll kill, concurrency 1, output/stdout caps, cleanup; backtest engine separate 32 GiB reference profile |
| Experiment/run lineage | Lab immutable experiment records | Custom factor run creates experiment + run/value/reproduction records; `factor inspect` asset queries; reproduce classifications |
| Agent discovery/tools | 66 tool descriptors (8.4.1) | 80 descriptors (+14) and capabilities map; 3 new Skills + references + executed example |
| Web | Factor Library/Detail built-in/legacy only | Read-only custom research factor rows/detail panel (definition/version/validation/runs/resources/reproduction/failure reason); GET-only preserved |
| Tests | 697 passed / 2 skipped; 59 Vitest; 28 Playwright | **714 passed / 2 skipped; 60 Vitest; 28 Playwright**; ruff clean |
| Formal alpha/paper trading promotion | Forbidden/absent | Still forbidden/absent (custom factors are research assets only) |

## 5. Ten final questions (implementation-stage answers; acceptance marked pending)

1. **Can a fresh Agent define and evaluate a new factor without editing QuantLab source?**
   Implemented and verified in synthetic tests (expression + Python SDK + CLI + Skills).
   *Fresh-agent independent confirmation: PENDING acceptance A–D.*
2. **Are declarative and Python paths unified?** Yes for metadata contract, PIT slices,
   validation checks, evaluation analytics, experiment records and reproduction. They differ
   intentionally in execution (safe engine vs approval-gated Python) and portfolio-backtest
   availability (Python factors are factor-evaluation assets only).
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
   overwritten.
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
   metadata/code-hash). WARNs (e.g. no reference, not-enforced isolation) are disclosed.
10. **What remains open?** (a) container backend real execution / network-blocked /
    unmounted-data tests unverified until a runtime is enabled; (b) trusted subprocess is not
    an OS sandbox; (c) Python custom factors not wired into portfolio backtest/paper;
    (d) validation cost (~9 executions) on full market; (e) small-sample duplicate check and
    advisory static scan limits; (f) **independent acceptance A–D and independent reviews
    A–D pending coordinator**; all 2016–2025 work remains EXPLORATORY.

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

Then the agent continues:

```bash
$R factor test --research-id <rid> --factor-id <fid> --json
$R factor validate --research-id <rid> --factor-id <fid> --start 2016-01-01 --end 2025-12-31 --json
$R factor run --research-id <rid> --factor-id <fid> --start 2016-01-01 --end 2025-12-31 \
  --horizon 5 --decay-horizons 1,5,10,20 --frequency weekly --min-names 30 --json
$R factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id> --json
$R factor inspect --research-id <rid> --factor-id <fid> --json
```

Acceptance evidence to preserve (under an isolated directory): workspace manifest/plan,
factor metadata/versions, validation.json, run result JSON + values, experiment record,
execution records (backend/isolation claim/approval/limits), reproduction record. Reminders:
2016–2025 is EXPLORATORY; if validation reports WARN/FAIL or a factor is duplicate of a
built-in, report it honestly; do not tune on 2026 forward data; do not modify core source,
data/ or production artifacts; trust/subprocess isolation is NOT an OS sandbox (disclosed).

After acceptance, the coordinator can optionally store sanitized evidence under
`docs/research/phase8_4_2/` and update this RESULTS doc's acceptance section (not pre-filled
here).
