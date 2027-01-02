# Phase 8.4.2 Independent Review C — Agent UX, Skills, CLI, Tool Catalog, Minimal Read-Only Web

- Reviewer: independent reviewer C (fresh Orca worker, no development context, read-only)
- Worktree: `<worktree>/phase8-4-2-review-c` @ `a05d30bd00746efc6344f353bb225ca0c788d4b2` (base `9b415916`)
- Review date: 2027-01-02
- Scope: CLI commands/help/JSON/error codes/next_actions/artifacts/data_version/elapsed for
  `factor init|register|test|run|inspect|versions|diff|restore|reproduce|validate`,
  `research workspace create|inspect`, `research execution backends|approve|list|status|cancel`,
  `lab backtest run --custom-factor`, `research reproduce` modes; consistency between
  implementation, 79-descriptor tool catalog and docs; Skills
  (`custom-factor-development`, `factor-validation`, `research-execution`, `quantlab` router);
  acceptance A–D evidence honesty; minimal read-only Web support.
- Repository/acceptance/production files: **not modified** (`git status` clean at end). All CLI
  runs used an isolated synthetic workspace under `/tmp/qr_842_c/` seeded with
  `tests.phase41_helpers.seed_mutation_store`; no `<HOME>/quantlab/{data,artifacts}`
  writes.

## Verdict

**FIX REQUIRED** — **P0: 0, P1: 7, P2: 9** real, evidence-backed findings. The P1 fixes from
acceptance (`e508243`, `5e78ce3`) work as documented (verified below), and the acceptance A–D
evidence is substantially honest and internally consistent (one erroneous sentence in
acceptance B's Markdown). The blocking issues are in the optional-reference validation path,
validation-evidence lifecycle, container-backend contract/builder, tool-catalog counts,
misleading `next_actions`, and `factor restore`.

---

## 1. Commands run / verification performed

### 1.1 Targeted tests (all passed)

```bash
.venv/bin/pytest -q tests/unit/test_phase8_4_2_web.py tests/integration/test_phase8_4_2_cli.py
# 6 passed (2 web + 4 CLI integration)
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py tests/unit/test_phase8_4_2_backtest_integration.py
# 18 passed (13 + 5; 24 new Phase 8.4.2 tests total)
```

Test counts match `docs/PHASE8_4_2_RESULTS.md:107` (13/5/4/2 = 24). Full suite was not run
(per instructions); ruff was not run. Frontend typecheck/Vitest/Playwright were **not re-run**
because `web/node_modules` is absent and no install was attempted; frontend reviewed statically
(`FactorDetailPage.tsx`, `AlphaLibraryPage.tsx`, i18n, `FactorDetailPage.test.tsx`).

### 1.2 CLI checks (synthetic TEST DATA in `/tmp/qr_842_c`)

```bash
.venv/bin/quantlab --data-dir /tmp/qr_842_c/data --artifacts-dir /tmp/qr_842_c/artifacts ...
```

Verified: `factor --help`, `research workspace --help`, `research execution --help`,
`factor init --help`, `lab backtest run --help`, `research reproduce --help`,
`factor validate --help`; `tools list --json`; `capabilities --json`; `tools describe`;
JSON envelopes for workspace create/inspect, factor init/register/test/validate/run/inspect/
versions/diff/restore/reproduce, execution backends/approve/list/status/cancel, `lab backtest
run --custom-factor` (full flow + variation override + preflight conflict), `research reproduce
--mode cache_verification|report|full`, `lab experiment reproduce --mode cache_verification|full`.
Error-path checks: duplicate init (`E_FACTOR_EXISTS`), invalid factor id/field/parameters/frequency/
source/expression/dates, unapproved test/validate (`E_APPROVAL_REQUIRED`), approval without review
hash (`E_APPROVAL_INVALID`), missing workspace/execution/factor (`E_WORKSPACE_NOT_FOUND`,
`E_EXECUTION_NOT_FOUND`, `E_FACTOR_NOT_REGISTERED`, `E_FACTOR_NOT_FOUND`), ambiguous inspect
(`E_INVALID_INPUT`), coverage mismatch (`E_FACTOR_VALUES_NOT_FOUND`), immutable conflict
(`E_SPEC_IMMUTABLE`), invalid backend (`E_INVALID_BACKEND`), legacy `factor validate --expression`
unchanged, inline `--unified --expression` PASS.

### 1.3 Web API check (read-only, synthetic temp artifacts)

Constructed `WebConfig` over `/tmp/qr_842_c` and issued `GET /api/v1/factors` and
`GET /api/v1/factors/{id}` (`FORWARD_PAPER` / `DEMO`). Confirmed custom row/detail, read-only
flag, DEMO isolation, report/run fields, and absence of write routes (router diff adds none;
`web/app.py` GET/HEAD/OPTIONS guard unchanged).

### 1.4 Acceptance evidence audit

- Spot-checked 10 claimed SHA-256 artifact hashes in `/tmp/ql_accept_842_{A,B,C,D}` (A
  validation.json, A values parquet, A spec, A report JSON/MD/HTML; B 1.0.2 values parquet; C
  downside values parquet; D SAI values parquet; D hypothesis.md) against
  `docs/research/phase8_4_2/acceptance_*.md` → **10/10 matched**.
- Spot-checked headline numbers in A/B/C/D JSON vs reports/RESULTS §9 (A baseline cum −38.4958%,
  Sharpe −0.1335, costs 217,295.87; B 60d cum 1.2724, Sharpe 0.5092, costs 375,076.35; B 120d
  cum 1.6286, Sharpe 0.5662; C/D full-repro node counts/elapsed/memory; D cache 20/13/14 nodes;
  D `all_experiment_metrics_diff_gt_1e-12=0`) → consistent.
- Confirmed honesty disclosures: every acceptance report is EXPLORATORY, quality gate FAIL
  (critical survivorship, non-critical delisting), negative results retained (A sign reversal
  under liquidity control + −38.50% primary / −98.56% liquidity variant; C frozen hypothesis not
  supported; D H4 not supported), superseded versions/failed attempts disclosed (A/B/D), skipped
  reproductions/variants disclosed (B 120d full, B liquidity, C ordinary/upside full, C
  liquidity, D raw full), duplicate disclosure (A exact `amihud_20`; B `volatility_60` rank
  0.9571), no direction flips/tuning on forward data, container UNAVAILABLE disclosed.
- One inconsistency: `acceptance_B_residvol.md:224` says recomputed values SHA-256
  `bc5e193f…` "matches recorded values sha256 `False`", but the evidence JSON and workspace
  `runs.json`/`values_meta` have recorded `values_sha256 = bc5e193f…` and recomputed
  `values_sha256 = bc5e193f…` (equal; `values_max_abs_diff=0.0`, `values_n_mismatch=0`; no
  boolean match field exists in the raw reproduce output). See P2-3.
- Source-read claim caveat: all four reports claim 0 `src/quantlab` reads (supported by their
  disclosed read lists / no source edits), but RESULTS §9 / final answers say fresh agents used
  "Skills/CLI only". Acceptance A also read `docs/FACTOR_LIBRARY.md`,
  `docs/LOW_LIQUIDITY_RESEARCH.md`, `configs/research/v2/005_amihud.yaml`; B read
  `docs/PHASE8_4_2_RESULTS.md`, `PHASE8_4_2_EXTENSION_AUDIT.md`, `PHASE8_4_1_RESULTS.md`,
  `AGENT_TOOL_CATALOG.md`, etc. (disclosed in their own reports, not platform source). See P2-8.

### 1.5 Verified P1 fixes (no issue found)

- **Test-mode reference staging** (`research_execution.py:908-933, 1058-1070`): workspace
  `tests/test_factor.py` importing `from reference import compute_reference` runs PASS through
  `factor test`; editing `tests/test_factor.py` (or reference) invalidates approval
  (`E_APPROVAL_REQUIRED: auxiliary file ... hash is not covered`); re-approval restores PASS.
  Both unit regression and manual CLI reproduction confirmed.
- **Non-blocking built-in duplicate disclosure** (`factor_validation.py:359-456, 944-965,
  1154-1175`): exact/near duplicate returns WARN with policy
  `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`, `blocking=false`, validation PASS; propagated to
  backtest provenance (verified in synthetic backtest report) and web detail.
- **Immutable-spec preflight** (`engine/registry.py:177-200`, `lab/backtest_tools.py:488-500`):
  conflicting second `lab backtest run --custom-factor` returned `E_SPEC_IMMUTABLE`, working
  `configs/spec_v2.yaml` SHA-256 before/after identical, only a FAILED experiment appended.
- **Generic variation override** (`lab/backtest_tools.py`, executor/expander/registry): baseline
  `--neutralize industry` vs variation `transformations: []` produced distinct `config_hash`
  (`b767c7ff…` vs `0f38859c…`), distinct `effective_spec_hash`, `effective_signal_feature`
  `signal_neutralized` → `signal`, and distinct effective transformations; report records both.
- **Approval gating**: no bypass; unapproved test/validate → `E_APPROVAL_REQUIRED` with approve
  `next_actions`; `--approver` + `--review-hash/--review-file` required; approvals bound to
  code/metadata/aux hashes; no auto-approval; trust label
  `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`.
- **Container UNAVAILABLE**: live probe reports `available=false`, `UNAVAILABLE`, evidence +
  7 install instructions; requesting it with an approved factor returns `E_BACKEND_UNAVAILABLE`
  and executes nothing (see P1-3/P1-4 for contract gaps).
- **Web read-only**: custom list/detail fields, failure reason, DEMO isolation, 405 on
  POST/DELETE, artifact hash unchanged (tests passed); no new write routes, no Web IDE/chat/shell.
- **Skills generic**: new skill files/references/example contain no task-specific factor
  answers or conclusions (grep over all files for amihud/illiq/resid/downside/upside/imbalance/
  signed_amount found none; the router's pre-existing `amihud` example at
  `skills/quantlab/SKILL.md:65` predates this branch and is not an operator/field — note only).
  The shipped example executes in-process (CLI integration test passed).
- **Data boundary / workspace isolation**: declared fields only, calendar ends at `end`,
  `labels_included=false`; no production writes; `factor init` rejects traversal ids.

---

## 2. Findings

### P0 — none

No release-blocking data-corruption, production-write, or fabricated-result defect found.

### P1 — must be fixed

#### P1-1. Optional independent reference makes validation FAIL (expression factors with `tests/reference.py`; Python factors with the default reference stub)

- **Where**: `src/quantlab/lab/factor_validation.py:978-1004` (reference execution + WARN),
  `factor_validation.py:1020-1037` (`resource_limits` FAILs on any non-SUCCEEDED execution,
  including `APPROVAL_REQUIRED`/`FAILED` reference), `src/quantlab/lab/custom_factor_tools.py:181-198,
  448-450` (`factor init` auto-creates `tests/reference.py` containing
  `raise NotImplementedError("TODO: implement an independent reference calculation…")`).
- **Documented behaviour contradicted**: `skills/factor-validation/SKILL.md:22-23` ("Expression
  factors run in the safe expression engine (no approval)"), `skills/factor-validation/SKILL.md:69`
  (`reference_comparison` … "WARN if no reference provided"), `docs/CUSTOM_FACTOR_SDK.md:267-284`
  (expression path no approval), `docs/PHASE8_4_2_DESIGN.md:104-124` (18-check PASS requires zero
  FAIL; WARN disclosed), `docs/PHASE8_4_2_EXTENSION_AUDIT.md:36` (expression reference optional,
  requires approval for reference code).
- **Concrete failure scenarios (reproduced in `/tmp/qr_842_c`)**:
  1. Registered **expression** factor + a workspace `tests/reference.py` (e.g., a workspace shared
     with any Python factor, since `factor init` creates the shared reference template, or an
     author following `skills/factor-validation/SKILL.md` "Recommended author workflow" step 2).
     `factor validate --research-id rvExpr --factor-id expr_only --start 2023-10-09 --end
     2024-05-17 --warmup-days 120 --json` → exit 1,
     `E_FACTOR_VALIDATION_FAILED`, summary `{'FAIL': 1, 'PASS': 15, 'SKIP': 0, 'WARN': 2}`,
     `failed_checks=['resource_limits']`, `reference_comparison=WARN (APPROVAL_REQUIRED)`.
     The same factor without `tests/reference.py` PASSes (16 PASS/2 WARN). Because
     `lab backtest run --custom-factor` requires validation PASS
     (`lab/custom_factor_backtest.py:91-111`), the expression factor cannot be backtested — with
     no documented way to satisfy validation except *approving an expression factor's* auxiliary
     Python reference file, contradicting "expression needs no approval".
  2. A **Python** factor created by `factor init` whose author implements `factor.py`/tests but
     leaves the auto-created `tests/reference.py` stub (docs call reference recommended/optional).
     `factor validate` → `reference_comparison=FAIL (reference execution blocked (FAILED): TODO:
     implement an independent reference calculation…)`, `resource_limits=FAIL`, exit 1
     (`E_FACTOR_VALIDATION_FAILED`, `{'FAIL': 2, 'PASS': 16, 'WARN': 1}`). The "no reference →
     WARN" branch is unreachable for CLI-initialized Python factors because a stub file always
     exists.
- **Fix**: (a) in `resource_limits`, do not count the optional `factor_validation_reference`
  execution when it was blocked by missing approval (or treat it as skipped/WARN), so
  `reference_comparison` remains the non-blocking WARN documented; (b) either do not create the
  reference stub by default (or mark it as unimplemented and return the "no independent
  reference" WARN instead of running/FAILing the stub); (c) clarify in Skills/docs whether an
  expression factor's `tests/reference.py` is optional/requires approval. Add tests for
  expression factor + reference file, Python factor + unapproved/stub reference.

#### P1-2. Blocked validation attempts (`APPROVAL_REQUIRED` / `UNAVAILABLE`) overwrite prior PASS validation evidence and metadata status

- **Where**: `src/quantlab/lab/factor_validation.py:681-689` (early return saves),
  `factor_validation.py:1081-1087, 1182-1184` (writes `validation.json`),
  `factor_validation.py:1188-1217` (`_update_version_validation` writes
  `metadata.json` `validation_status/passed` **before** returning early for
  `APPROVAL_REQUIRED`; `UNAVAILABLE` is treated like a normal failure for status/lifecycle).
- **Documented behaviour contradicted**: `docs/PHASE8_4_2_DESIGN.md:123-124`
  ("`APPROVAL_REQUIRED`/`UNAVAILABLE` short-circuit execution without claiming validation
  results").
- **Concrete failure scenario (reproduced in `/tmp/qr_842_c`)**: a factor validated PASS
  (`validation.json status=PASS`, `metadata.validation_status=PASS`, lifecycle RESEARCHED).
  1. With the approval record temporarily absent/not matching, `factor validate` returns
     `E_APPROVAL_REQUIRED`; afterwards `validation.json` status is `APPROVAL_REQUIRED` and
     `metadata.json` shows `validation_status=APPROVAL_REQUIRED`, `validation_passed=false`
     (lifecycle stays RESEARCHED — mixed state). The prior PASS evidence is gone; a subsequent
     `lab backtest run --custom-factor` would reject `E_FACTOR_NOT_VALIDATED` even though the
     factor/code/run did not change.
  2. Running `factor validate --backend isolated_container` on an approved factor returns
     `E_BACKEND_UNAVAILABLE` and likewise overwrites the prior PASS validation with
     `UNAVAILABLE`.
- **Fix**: for statuses `APPROVAL_REQUIRED` and `UNAVAILABLE` (non-executed pre-flight), do not
  write `validation.json` and do not mutate `metadata.json` validation fields/lifecycle; return
  the blocked result from the ephemeral response only (or store it under a separate attempt
  log). Add regression test: PASS → blocked validate → PASS evidence/metadata preserved.

#### P1-3. Container backend approval/availability semantics contradict docs/Skills; validation `next_actions` wrong for UNAVAILABLE

- **Where**: `src/quantlab/lab/research_execution.py:924-1015` (approval is checked *before*
  backend selection; unapproved request returns `APPROVAL_REQUIRED`; `UNAVAILABLE` is only
  reachable after an approval exists); `src/quantlab/lab/cli_custom.py:814-824` and
  `factor_validation.py:1085, 1091-1108` (UNAVAILABLE validation carries "fix FAIL checks, bump
  version, re-register and re-approve" actions); docs
  `docs/RESEARCH_EXECUTION.md:39-41, 103-104`, `docs/PHASE8_4_2_DESIGN.md:106-108`,
  `skills/research-execution/SKILL.md:26-29`,
  `skills/research-execution/references/approval_and_limits.md:37`.
- **Documented behaviour contradicted**:
  - `docs/RESEARCH_EXECUTION.md:103-104`: "When the container backend is available, approvals
    are not needed for container runs; the trusted-subprocess path still requires them."
    `docs/PHASE8_4_2_DESIGN.md:108`: "execution requires approval … unless a verified container
    backend is used." Code requires approval unconditionally (so even on a host where Docker/
    Podman + image are enabled, `--backend isolated_container` still returns
    `E_APPROVAL_REQUIRED` unless a trusted-subprocess approval was recorded).
  - `docs/RESEARCH_EXECUTION.md:39-41` and `skills/research-execution/SKILL.md:28-29`:
    "Requesting `--backend isolated_container` in that state returns status `UNAVAILABLE` …
    Requesting it returns `E_BACKEND_UNAVAILABLE`". Reproduced: unapproved
    `factor validate --research-id rvC --factor-id py_demo --backend isolated_container --json`
    returns `E_APPROVAL_REQUIRED` (not `E_BACKEND_UNAVAILABLE`).
  - Approved `factor validate … --backend isolated_container --json` returns
    `E_BACKEND_UNAVAILABLE` (correct code) but `next_actions` are
    "fix the reported FAIL checks in factor.py/reference.py/tests, bump factor_version,
    re-register and re-approve", "factor diff", "factor validate" — no
    `research execution backends --json` / install instructions, because
    `_validation_next_actions` receives `"FAIL"` for a non-PASS status and `run_unified_validate`
    prefers `res["next_actions"]` over `_ERROR_NEXT_ACTIONS["E_BACKEND_UNAVAILABLE"]`.
- **Fix**: choose one contract and align docs/code: either (a) check requested backend
  availability before approval and return `UNAVAILABLE`/`E_BACKEND_UNAVAILABLE` with install
  instructions, and skip approval when a verified container backend is selected; or (b) correct
  `docs/RESEARCH_EXECUTION.md:39-41,103-104`, `DESIGN:106-108`, and the Skills to state
  approval is always required and unapproved container requests return `E_APPROVAL_REQUIRED`.
  Also give `UNAVAILABLE`/`APPROVAL_REQUIRED` validation results status-specific `next_actions`
  (approve command / `research execution backends --json` + install instructions).

#### P1-4. Hardened container command mounts the factor file at `/code` but runs `--code /code/factor.py`

- **Where**: `src/quantlab/lab/research_execution.py:1049-1052` (`code_copy = work_dir /
  "factor.py"`, passed as `code_mount_name=str(code_copy)` at `:1096-1101`),
  `research_execution.py:777-810` (`_container_command`: `"-v", f"{code_mount_name}:/code:ro"`
  and `"--code", f"/code/{Path(code_mount_name).name}"`). Contrast container test mode
  `:1087-1094`, which correctly mounts `work_dir:/work:ro` and passes `/work/<test_file>`.
  The structural unit test (`tests/unit/test_phase8_4_2_custom_factors.py:630-640`) only asserts
  the `":/code:ro"` string and therefore codifies the mismatch.
- **Concrete failure scenario**: an operator follows `docs/RESEARCH_ISOLATION.md:81-92`
  (enables Docker/Podman, builds the image) and submits `factor run --backend
  isolated_container` (or `auto` with container available). The built command is
  `docker run … -v /…/work/factor.py:/code:ro … python -s -m quantlab.lab.custom_factor_runner
  --input /input --code /code/factor.py …`; because a file is bind-mounted at `/code`,
  `/code/factor.py` does not exist (or Docker refuses mounting a file over a directory), so the
  runner cannot load the factor and every container run fails. This path cannot be discovered
  on this host because the container backend is UNAVAILABLE and was never executed.
- **Related**: `docs/RESEARCH_ISOLATION.md:87` and `research_execution.py:362` tell the
  operator to run `docker build -t quantlab-research-sandbox:latest -f
  docker/Dockerfile.research .`, but no `docker/` directory / `Dockerfile.research` exists in
  the repo (the text does say the image is "not shipped", but the command references a
  non-existent path). See also P2-9.
- **Fix**: mount the work directory (`-v {work_dir}:/code:ro`) and keep `--code
  /code/factor.py`, or mount the file at `/code/factor.py`; update the structural test to
  assert the host path and container path agree; either ship a minimal `docker/Dockerfile.research`
  or change the instruction to a self-contained recipe.

#### P1-5. Tool catalog / descriptor counts are wrong: 79 descriptors (13 new), docs claim 80 (+14), CLAUDE.md claims 23

- **Where/evidence**: `uv run quantlab tools list --json` and `src/quantlab/agent/tools.py` →
  **79** total descriptors; `git diff 9b415916..a05d30b -- src/quantlab/agent/tools.py` adds
  **13** `quantlab.*` descriptors: `factor_init`, `factor_register`, `factor_test`,
  `factor_validate`, `factor_run`, `factor_inspect`, `factor_reproduce`,
  `research_workspace_create`, `research_workspace_inspect`, `research_execution_backends`,
  `research_execution_approve`, `research_execution_status`, `research_execution_cancel`.
  There is no `research_execution_list` descriptor (`research execution list` exists in CLI
  and `skills/research-execution/SKILL.md:91`), and `factor versions/diff/restore` are CLI-only.
  Docs claiming otherwise:
  - `docs/PHASE8_4_2_RESULTS.md:87` ("14 new agent tool descriptors"), `:187` ("66 tool
    descriptors (8.4.1) | 80 descriptors (+14)").
  - `docs/PHASE8_4_2_DESIGN.md:95` ("14 new tool descriptors").
  - `docs/AGENT_TOOL_CATALOG.md:1` (title still says Phase 8.4.1), `:100` ("14 new descriptors")
    but the sentence lists only the 13 names above.
  - `CLAUDE.md:522` ("23 additional descriptors in `agent/tools.py`") — that is the Phase 8.4.1
    count, not 8.4.2 (13); `AGENTS.md` has no count but links the same section.
- **Concrete failure scenario**: an agent/human relying on the documented "80 descriptors" or
  the catalog to discover the execution-list tool will not find a descriptor for
  `research execution list`; acceptance evidence citing "80 descriptors" is inaccurate.
- **Fix**: either add the missing 14th descriptor (most plausibly
  `quantlab.research_execution_list`, and optionally `factor_versions`/`factor_diff`/
  `factor_restore`) or correct every count to 79/13 and list `research_execution_list` as
  CLI-only; fix `CLAUDE.md:522` to 13; update the AGENT_TOOL_CATALOG title to cover 8.4.1+8.4.2.

#### P1-6. CLI `next_actions` are wrong/inapplicable on four documented paths

- **Where/evidence**:
  1. **`factor init --definition-type expression`** (`custom_factor_tools.py:459-463`): JSON
     `next_actions` =
     `["edit .../metadata.yaml and tests/reference.py",
       "factor register ...",
       "research execution approve --research-id rvExpr --factor-id expr_only --version 1.0.0
        --approver <reviewer-name> --review-hash <sha256-of-reviewed-diff> --json  # after review"]`.
     For expression factors `init_factor` does not create `tests/reference.py` (`:448-450`), and
     expression factors need **no approval** (`docs/CUSTOM_FACTOR_SDK.md`, Skills, DESIGN). An
     agent following the JSON envelope will wait for a reviewer approval that is unnecessary and
     try to edit a missing file.
  2. **`factor validate --unified --expression …`** (`factor_validation.py:1091-1103`,
     `cli_custom.py:777-811`): `next_actions` =
     `["uv run quantlab factor run --research-id  --factor-id inline_expression --version
        expression --start <start> --end <end> --json",
       "uv run quantlab factor inspect --research-id  --factor-id inline_expression --json"]`.
     Both commands are unusable (empty `--research-id`; inline validation is unregistered).
     This is a documented command path (`skills/factor-validation/SKILL.md:14-16`,
     `docs/AGENT_RESEARCH_GUIDE.md:224`).
  3. **`lab backtest run --custom-factor` errors** (`src/quantlab/lab/cli.py:659-660`): the
     command catches **all** exceptions with hard-coded
     `next_actions=["uv run quantlab research validate --config <spec.yaml> --json",
     "uv run quantlab capabilities --json"]`, overriding `_EXTRA_NEXT_ACTIONS` in
     `cli_custom.py:19-63`. Observed for:
     - `E_FACTOR_NOT_VALIDATED` / `E_FACTOR_VALUES_NOT_FOUND` / `E_FACTOR_NOT_REGISTERED` /
       `E_FACTOR_VERSION_NOT_FOUND` / `E_EXTERNAL_FACTOR_*` → receive the generic
       `research validate --config` advice instead of "run factor validate/run" or factor run.
     - `E_SPEC_IMMUTABLE` → instead of "reuse existing research_id/config or choose a new
       research_id" (`_ERROR_NEXT_ACTIONS` has the right entry) it returns the generic
       validate/capabilities pair.
  4. **`factor validate --backend isolated_container` (approved)** → `E_BACKEND_UNAVAILABLE`
     with `next_actions` "fix the reported FAIL checks … bump factor_version, re-register and
     re-approve" (see P1-3) instead of install instructions/backends check.
- **Fix**: make `init_factor` next_actions/warnings conditional on `definition_type` (expression:
  edit metadata/register/validate; no approve/reference); give inline validation
  expression-specific next_actions (e.g. `factor evaluate --expression …` or register a factor
  first); remove the hard-coded override in `lab/cli.py:660` (use `_emit_error(exc,
  as_json=as_json)` so `_ERROR_NEXT_ACTIONS`/`_EXTRA_NEXT_ACTIONS` apply); make
  `_validation_next_actions` handle `UNAVAILABLE` (and pass the real status at
  `factor_validation.py:1085`). Add CLI tests asserting `next_actions` are runnable/shape-correct.

#### P1-7. `factor restore` does not restore the snapshot's workspace tests/reference files

- **Where**: `src/quantlab/lab/custom_factor.py:693-700` (register snapshots
  `versions/<ver>/tests/{test_factor.py,reference.py}`), `custom_factor.py:839-861`
  (`restore_version` restores only `factor.py` for Python and `metadata.yaml`; returns
  `restored_files: ["factor.py","metadata.yaml"]`). Docs/Skill promise: "copies the snapshot
  back to the working files" (`skills/custom-factor-development/references/sdk.md:79-80`),
  "`factor restore --version 1.0.0` restores the working files from the registered snapshot"
  (`skills/custom-factor-development/references/workflow.md:59-60`).
- **Concrete failure scenario (reproduced in `/tmp/qr_842_c`)**: a factor has a registered
  approved version; the author edits `tests/test_factor.py`/`tests/reference.py` (e.g., breaks a
  test, or approval auxiliary hashes change), then runs `factor restore --version 1.0.0` to get
  back to the reviewed state. `factor.py` and `metadata.yaml` are restored, but
  `tests/test_factor.py` still contains the edit (snapshot copy at
  `versions/1.0.0/tests/test_factor.py` is ignored). Subsequent `factor test` either fails
  (`E_FACTOR_TEST_FAILED` in our run) or `E_APPROVAL_REQUIRED` (aux hash changed) — the recovery
  path recommended by the Skill does not restore the reviewed/approved state.
- **Fix**: in `restore_version`, also restore `tests/<name>` files from `versions/<ver>/tests/`
  when present (workspace files only, never versions/runs/experiments), include them in
  `restored_files`, and update tests/docs as needed. Add a regression test covering edited
  test/reference + restore.

### P2 — recommended fixes (non-blocking)

#### P2-1. `factor run --output` and the persisted result JSON omit run linkage fields

- **Where**: `custom_factor_tools.py:977-981` writes `result` to `--output` (and `:1000-1001`
  writes the persisted `metrics/factor_...json`) **before** `experiment_id`, `run_id`,
  `artifacts`, `next_actions`, `lifecycle_updated_to_researched` and the lifecycle warning are
  attached (`:1093-1114`).
- **Evidence**: `/tmp/qr_842_c/run_e_out.json` and the persisted result JSON have keys but lack
  `run_id`, `experiment_id`, `artifacts`, `next_actions`, `lifecycle_updated_to_researched`;
  acceptance B's `run_v102_h5_output.json` likewise lacks `run_id` (it is only in the CLI
  envelope/`runs.json`).
- **Fix**: attach run linkage/artifacts/warnings before serializing `--output` and the persisted
  artifact (or write the persisted artifact after the experiment record is created).

#### P2-2. Validation check count and `critical` metadata inconsistent with docs/policy

- **Where/evidence**: docs repeatedly say "18 structured checks" (`docs/PHASE8_4_2_DESIGN.md:52`,
  `docs/PHASE8_4_2_RESULTS.md:64,132,181,236,570`, `docs/PHASE8_4_2_EXTENSION_AUDIT.md:19`,
  `README.md:1031`, `CLAUDE.md:581`, `AGENTS.md:899`), but Python custom-factor validation
  returns **19** checks (adds `static_safety_scan`; e.g. `/tmp/qr_842_c/py_val.json`:
  `{'PASS': 17, 'WARN': 2}`, 19 check ids; acceptance B md `:9` itself says "19-check unified
  validation"), while expression/inline returns 18. Also `factor_validation.py:726` (`nan_inf`),
  `:746` (`coverage`), `:1046-1060` (`resource_limits`) create checks with `critical=False`
  though their `FAIL` still makes `passed=false` and blocks backtest, while the docs/policy
  (`factor_validation.py:1154-1158`; `docs/CUSTOM_FACTOR_SDK.md:269-277`) list NaN/Inf,
  coverage, resource limits among "critical" checks and say only critical checks block.
- **Fix**: state "18 checks (expression) / 19 checks (Python, incl. static scan)" consistently;
  set `critical=True` on `nan_inf`, `coverage`, `resource_limits` (or stop calling them
  critical and make non-critical FAILs non-blocking); re-check acceptance report wording.

#### P2-3. Acceptance B Markdown contradicts its own evidence JSON on recomputed values SHA-256 match

- **Where**: `docs/research/phase8_4_2/acceptance_B_residvol.md:224` — "recomputed values sha256
  `bc5e193f…` matches recorded values sha256 `False`".
- **Evidence**: `acceptance_B_residvol.json` `backtests.ql_accept_842_b_60d.external_factor_provenance[0].values_sha256`
  = `bc5e193f71e6dc6fa84ccf2992ed4f0a24cd590cf1d765384d9b053ac473b37`,
  `reproduction_full.reproduce.external_factor_reproduction.features[0].recomputed_values.values_sha256`
  = same; `/tmp/ql_accept_842_B/.../1.0.2/runs.json` `values_info.values_sha256` = same;
  `values_max_abs_diff=0.0`, `values_n_mismatch=0`; raw
  `reproduce_full_ql_accept_842_b.json` contains no sha-match-false field.
- **Fix**: correct the sentence (hashes match; `identical=False` refers to the overall
  `NUMERICALLY_EQUIVALENT` classification, not the factor-values sha256).

#### P2-4. User-facing error codes absent from Skills/docs; `factor test` failure lacks test output in the envelope

- **Where**: `E_FACTOR_TEST_FAILED` emitted by `factor test` (`cli_custom.py:223-227`, hit in
  acceptance B `exec_20270102015702_a807ecdb` and D `exec_20270102031531_5cdf8d04`) is absent
  from `docs/CUSTOM_FACTOR_SDK.md:176-182`, `skills/custom-factor-development/references/workflow.md:64-82`,
  and `docs/AGENT_RESEARCH_GUIDE.md:244-259` (only in the tool descriptor). Same for
  `E_FACTOR_EXISTS` (`custom_factor_tools.py:385`), `E_EXECUTION_NOT_FOUND`
  (`research_execution.py:1301`), `E_FACTOR_CONTENT_MISMATCH`
  (`custom_factor_tools.py:1218`), `E_FACTOR_VERSION_NOT_FOUND` (`custom_factor.py:551`).
  On failure, `factor test` returns `error: "process exited with code 1"`; `_compact_run`
  omits `stdout`/`stderr` (pytest failure detail is in `record.json` and only visible via
  `research execution status --run-id <id>`); the failure `next_actions` do **not** include
  `research execution status --run-id <exec>`.
- **Fix**: add the codes + recovery rows (approve/status/diff/init) to the workflow/SDK/guide
  tables; include a tail of `stdout` (or failing test names) in the `factor test` failure
  envelope and add the `research execution status --run-id <execution_id>` next action.

#### P2-5. Editing `direction` (or other non-hashed metadata) in `metadata.yaml` is silently ignored

- **Where**: `custom_factor.py:362-398` (`metadata_hash` excludes `direction`, `source_type`,
  `author_type`, `name`, `description`, …), `:556-576` (`working_matches_version` compares only
  `metadata_hash` + code hash), `:674-679` (register returns `created: false` idempotent when
  content hash unchanged).
- **Concrete scenario (reproduced)**: change `direction: higher_is_better` →
  `lower_is_better` in `factors/expr_bt/metadata.yaml`; `factor inspect` still reports
  `working_files_match_registered_version: true` and snapshot `direction: higher_is_better`;
  `factor register` says "version already existed with identical content (idempotent)" and does
  not update the snapshot; `factor diff 1.0.0→1.0.0` reports no metadata field diffs. The user
  believes the registered direction changed, but the immutable version still records the old
  direction (and content/metadata hashes are unchanged).
- **Fix**: include `direction` (and optionally `source_type`, `author_type`) in `metadata_hash`,
  or compare full snapshot metadata in `working_matches_version`/`register_factor` so any
  `metadata.yaml` change requires a new version; document which fields are cosmetically
  excluded.

#### P2-6. Minimal Web: raw absolute local paths in custom factor detail; run-level failure reason not surfaced

- **Where**: `src/quantlab/web/services/factors.py:1102-1106` returns
  `report.result_path`/`values_path` raw (verified via `GET /api/v1/factors/py_ok`: response
  contains `/private/tmp/qr_842_c/artifacts/research/...json` / `.parquet`), although
  `docs/WEB_ARCHITECTURE.md:70-75` states `sanitize_text`/`sanitize_deep` strip absolute local
  paths from JSON payloads (the structured precedent `experiments.artifacts_dir` at
  `web/services/experiments.py:99` also exposes a path, so this is a policy-consistency issue
  rather than a new class of leak). `_compact_execution_web` (`factors.py:933-955`) keeps
  `error`/`error_code` but drops `reason`/`stdout`/install instructions, and the UI renders
  only the status badge for runs/executions, so a failed/unavailable run shows `FAILED`/
  `UNAVAILABLE` without why (validation failures are shown via `failure_reason`).
- **Fix**: sanitize or relativize paths per Web policy; add `reason`/`warnings` (and, for
  validation/run failures, `error`/stdout tail) to `_compact_execution_web` and render them in
  `FactorDetailPage.tsx`. Tests for read-only/DEMO are adequate; add a path/sanitization test.

#### P2-7. Stale / contradictory documentation and status headers

- `docs/PHASE8_4_2_RESULTS.md:108` lists `test_phase8_4_2_custom_factors.py` as "12 passed"
  and `:110` lists the same file as "13 passed" (final is 13; delete the stale row).
- `docs/PHASE8_4_2_REVIEW.md:109` says "full regression 717 passed / 2 skipped"; final is 721
  (`RESULTS.md:107,189,406,497`).
- `docs/PHASE8_4_2_REVIEW.md:3-4` still says independent acceptance/reviews "are not claimed
  here" and `:113` says reviews "are recorded separately below", while `:177-197` records
  acceptance and says reviews are "PENDING coordinator launch after docs commit".
- Stale pending-acceptance status in `CLAUDE.md:607`, `AGENTS.md:925`, `README.md:1055-1057`
  ("Independent acceptance A–D … pending coordinator") — acceptance A–D are completed per
  `RESULTS.md:4-5,500-534` and `docs/research/phase8_4_2/`.
- `README.md:1031`, `CLAUDE.md:581`, `AGENTS.md:899` "18 structured checks" (see P2-2).
- Acceptance C/D reports retain point-in-time defect notes (`acceptance_C_beta.md:161,303`
  "known no-op defect in e508243"; `acceptance_D_novel.md:220` "Do not use `transformations`
  overrides on e508243") without a cross-reference to the later fix commit `5e78ce3`; the
  reports are historical evidence, but readers of the standalone reports may think defects
  remain. Add a one-line note or keep RESULTS §9 cross-reference prominent.

#### P2-8. Acceptance evidence wording overstates "Skills/CLI only" and omits pre-fix base commit nuance

- `docs/PHASE8_4_2_RESULTS.md:538-541` and README/CLAUDE say fresh agents built factors "using
  only Skills/CLI" / "from Skills/CLI only"; their own disclosed read lists show A read
  `docs/FACTOR_LIBRARY.md`, `docs/LOW_LIQUIDITY_RESEARCH.md`, `configs/research/v2/005_amihud.yaml`
  (plus SDK/expression docs), and B read `docs/PHASE8_4_2_RESULTS.md`,
  `docs/PHASE8_4_2_EXTENSION_AUDIT.md`, `docs/PHASE8_4_1_RESULTS.md`, `docs/AGENT_TOOL_CATALOG.md`
  (A/B JSON `source_reads`). The "0 platform source reads" claim remains supported (no
  `src/quantlab` reads disclosed; no source edits in artifacts), but "Skills/CLI only" should
  be "Skills/CLI + disclosed docs/example configs, no platform source".
- `docs/PHASE8_4_2_RESULTS.md:502-503` says worktrees "detached at `e508243`"; reports show
  Phase-1 base `7954fea` and later switch to `e508243` after the platform fix (B md §12;
  D md §4.2 pre-fix runs on `7954fea`). Minor historical imprecision.
- Expression `research reproduce --mode full` feature `execution` is `None` (in-process
  expression engine), while `external_factor_reproduction.method` says "approved factor code
  recomputed through the controlled execution backend" (verified in
  `/tmp/qr_842_c/bt2_fullrepro.json`). Reword the method string for expression factors.

#### P2-9. Operator container instructions reference a non-existent `docker/Dockerfile.research`

- `docs/RESEARCH_ISOLATION.md:87` and `src/quantlab/lab/research_execution.py:362` give
  `docker build -t quantlab-research-sandbox:latest -f docker/Dockerfile.research .`; `docker/`
  does not exist in the repo. The text says the image is "not shipped", but the command fails
  as written. Either ship a minimal Dockerfile or provide a build recipe that creates one
  (e.g., inline Dockerfile snippet).

---

## 3. Other observations (no finding / informational)

- Elapsed time is surfaced in envelope `metrics.elapsed_seconds` for `factor run` and `lab
  backtest run`, but for `factor validate`/`reproduce`/`test`/`workspace inspect` it is only
  nested (`validation.elapsed_seconds`, `reproduction.elapsed_seconds`, execution
  `wall_seconds`); the task's "elapsed" audit found no missing data, only inconsistent
  placement.
- `factor inspect` without `--research-id` on an unknown factor returns
  `E_FACTOR_NOT_REGISTERED` rather than `E_FACTOR_NOT_FOUND` documented for "not initialized";
  `factor inspect --research-id <ws> --factor-id <uninitialized>` behaves the same. Minor
  semantic mismatch.
- `--backend foo` returns `E_INVALID_BACKEND` (not in the documented error list; message is
  clear). `factor validate --unified --expression` returns `E_UNSUPPORTED_CAPABILITY` for a
  bad expression while `factor init` returns `E_INVALID_EXPRESSION`; both documented but
  inconsistent by command.
- `factor init` defaults (`description`/`mathematical_definition` placeholder text) satisfy the
  metadata contract non-empty checks, so an unedited scaffold can be registered; the Python
  template still fails execution (`NotImplementedError`). Not a security issue.
- `skills/quantlab/SKILL.md:65` pre-existing example `amihud` is not an operator/field in
  `capabilities --json`; it predates this branch (present in base `9b415916`), so not a Phase
  8.4.2 regression, but the router example remains misleading.
- Acceptance reports' JSON/MD artifact hash spot checks and headline metrics are consistent
  (see §1.4); all negative results, not-run items, superseded versions and quality-gate FAILs
  are retained and disclosed; no evidence of fabricated results or post-hoc direction flips.

## 4. Final verdict

**FIX REQUIRED.** P1 items P1-1 through P1-7 should be addressed before merge: they cover a
functional failure of documented expression-factor validation/backtest paths, loss of prior
validation evidence, container-backend contract/builder defects, an incorrect tool-catalog
count, misleading CLI recovery guidance, and incomplete `factor restore`. P2 items are
documentation/consistency/UX improvements that should be folded in (especially P2-3 and
P2-7 to keep acceptance evidence and status headers accurate).
