# Phase 8.4.2 Independent Review Round 2 — Reviewer C (Agent UX, Skills, CLI, Tool Catalog, Minimal Read-Only Web)

- Reviewer: independent reviewer C (round 2, read-only; no development context)
- Worktree: `<worktree>/phase8-4-2-review-c` @ `218428c7c01d802464785a6973b4c4637e3d3cb4` (round-1 base `a05d30b`; commits `f936a83` code/tests/frontend/Dockerfile, `218428c` docs/skills/corrections)
- Review date: 2027-01-02
- Round-1 report: `/tmp/phase8_4_2_review_c.md` (P0 0, P1 7, P2 9)
- Read: round-1 report, `docs/PHASE8_4_2_REVIEW.md` §"Independent review round 1 (a05d30b) findings and fixes", `docs/PHASE8_4_2_CORRECTIONS.md`, `git diff a05d30b..218428c`, updated docs/Skills/acceptance reports, code/tests.
- Read-only: repository/acceptance/production files untouched (`git status` clean); all CLI runs used synthetic TEST DATA under `/tmp/qr_842_c/r2/` (fresh seeded warehouse; no `<HOME>/quantlab/{data,artifacts}` writes).

## Verdict

**FIX REQUIRED** — **P0: 0, P1: 1, P2: 2** remaining/new findings. All seven round-1 P1 findings are genuinely fixed in code and verified with tests/CLI (not just docs), and 8 of 9 round-1 P2 findings are fixed; P2-9 is only partial. The one remaining P1 is a regression introduced by the new immutable-validation-record change: for newly registered **Python** factors the documented `versions/<version>/validation.json` (promised as "FIRST executed validation result; immutable once written") is still the registration `null` placeholder forever, because `write_validation_record` refuses to replace an existing `validation.json`. Internal platform consumers (pointer/records/Web/backtest/reproduce) work, so the fix is small, but the documented artifact contract is violated on the primary Python path.

---

## 1. Round-1 findings → verification / disposition

| Round-1 finding | Verification (code/tests/CLI) | Disposition |
|---|---|---|
| **C-P1-1** optional reference made validation FAIL (expression + reference; Python default stub) | `factor_validation.py:1241-1318` (stub detection `_reference_looks_like_stub` 645-660 → WARN critical=False; unapproved/unavailable/not-completed reference → WARN critical=False; reuse/mismatch still FAIL critical=True); `:1320-1378` excludes non-SUCCEEDED `factor_validation_reference` from `resource_limits` non_ok. CLI `/tmp/qr_842_c/r2`: expression factor with `tests/reference.py` registered before AND added after register → `PASS {'FAIL':0,'PASS':16,'WARN':2}`, `reference_comparison=WARN critical=False`, `resource_limits=PASS/WARN critical=True`. Python factor with auto-created stub, approved, validate → `PASS {'FAIL':0,'PASS':16,'WARN':3}` (stub WARN). Unit test `test_optional_reference_stub_and_expression_reference_do_not_fail_validation`; all 29 unit tests pass. | **FIXED** |
| **C-P1-2** blocked validation (`APPROVAL_REQUIRED`/`UNAVAILABLE`) overwrote prior PASS evidence/metadata | `factor_validation.py:860-894` (`persist=False` for both blocked statuses), `:1471-1599` (`persisted=False`, save only when executed), `custom_factor.py:888-1025` (append-only `validation_records/` + metadata pointer/history). CLI: prior PASS `py_stub2` (meta `validation_status=PASS`, history n=1) → approval removed → validate → `E_APPROVAL_REQUIRED`, `persisted=False`, metadata/status/history unchanged; approved `--backend isolated_container` → `E_BACKEND_UNAVAILABLE`, `persisted=False`, metadata unchanged. Re-validation after restore PASS appends a new record; pinned `sb_test` study still cache `IDENTICAL` / full `NUMERICALLY_EQUIVALENT` + external factor `IDENTICAL`. Unit tests `test_immutable_validation_evidence_and_blocked_preflight`, `test_blocked_execution_and_aux_snapshot_mismatch`. | **FIXED** (but see new P1-1 below for `validation.json` placeholder) |
| **C-P1-3** container approval/availability docs contradicted code; UNAVAILABLE validation `next_actions` wrong | Policy (a) adopted: approval always required (fail-closed). `research_execution.py:924-1015` unchanged order + docs/Skills updated: `docs/RESEARCH_EXECUTION.md:41-43,123`, `docs/PHASE8_4_2_DESIGN.md:110`, `skills/research-execution/SKILL.md:30,72`, `approval_and_limits.md:43`, `backend_status` container `requires_approval: true`. CLI: unapproved `--backend isolated_container` → `E_APPROVAL_REQUIRED` (matches docs); approved-unavailable → `E_BACKEND_UNAVAILABLE` with `next_actions` = `research execution backends --json`, install instructions (`docker/Dockerfile.research`), `--backend trusted_subprocess`. `_validation_next_actions` (`factor_validation.py:1447-1458`) has status-specific actions. | **FIXED** |
| **C-P1-4** container command mounted factor file at `/code` but passed `--code /code/factor.py` | `research_execution.py:795-875`: shared `_container_base_args`, `_container_command(code_dir=work_dir, code_name="factor.py")` mounts `work_dir:/code:ro` and passes `--code /code/factor.py`; `_container_test_command` shares flags + `PYTHONPATH=/work`; `--name` + RUNNING record + runtime kill + output chmod. Test `test_container_backend_unavailability_and_structure` asserts host/container path agreement semantically and hardened flags; passed. Container backend remains honestly UNAVAILABLE/unverified. | **FIXED** (structurally; Dockerfile incompleteness in new P2-1) |
| **C-P1-5** tool catalog counts (79/13 vs 80/14; CLAUDE 23) | `tools list --json` → 79 descriptors, 13 new (`factor_init`, `factor_register`, `factor_test`, `factor_validate`, `factor_run`, `factor_inspect`, `factor_reproduce`, `research_workspace_create`, `research_workspace_inspect`, `research_execution_backends`, `research_execution_approve`, `research_execution_status`, `research_execution_cancel`). Docs updated: `docs/PHASE8_4_2_RESULTS.md:94-95,194`, `DESIGN:95`, `AGENT_TOOL_CATALOG.md:1,100-106` (CLI-only: `factor versions/diff/restore`, `research execution list`), `CLAUDE.md:522-523` (23 = 8.4.1; +13 = 79), `AGENTS.md:947`, `README.md:1059-1061`, `CORRECTIONS.md:169-175`. | **FIXED** |
| **C-P1-6** wrong `next_actions` (expression init, inline validate, lab backtest errors, UNAVAILABLE) | `custom_factor_tools.py:448-476`: expression init → edit metadata/register/validate only, warning no approval; Python init → edit factor.py/metadata/optional reference + approve. `factor_validation.py:1412-1441`: inline validation → `factor evaluate --expression '...'`, `factor init`, `register` (no empty ids); `:1453-1458` UNAVAILABLE actions. `lab/cli.py:659-660` now `_emit_error(exc, as_json=as_json)`; CLI verified: `E_SPEC_IMMUTABLE` → reuse existing research_id/choose new; `E_FACTOR_NOT_REGISTERED` → `factor register`; `E_FACTOR_NOT_VALIDATED` → `factor validate ...`; all runnable shape. CLI integration test passes. | **FIXED** |
| **C-P1-7** `factor restore` omitted snapshot `tests/*` | `custom_factor.py:1088-1107`: restores `versions/<ver>/tests/*` to workspace `tests/`, reports `restored_files` + `workspace_tests_restored`. CLI: edited `tests/test_factor.py` (intentional failure) → `factor restore --version 1.0.0` → `restored_files=['factor.py','metadata.yaml','tests/reference.py','tests/test_factor.py']`; `factor test` afterwards PASS. Docs/Skills updated (`workflow.md:66-68`, `sdk.md`). | **FIXED** |
| **C-P2-1** `factor run --output` / persisted JSON missing run linkage | `custom_factor_tools.py:1192-1200` writes persisted result + `--output` after experiment creation. CLI verified both output JSON and persisted result contain `run_id`, `experiment_id`, `artifacts`, `next_actions`, `lifecycle_updated_to_researched`; `run_id` equals envelope. Test added. | **FIXED** |
| **C-P2-2** validation check count / `critical` metadata inconsistent | Python validate returns 19 checks (16 PASS/3 WARN or 17/2), expression returns 18 (`len(checks)==18` asserted); `nan_inf`, `coverage`, `resource_limits` now `critical=True` (`factor_validation.py:932,952,1376`), policy text (`:1516-1524`) updated. Docs state "18 expression / 19 Python" consistently (`DESIGN:52,130-131`, `RESULTS:67,139,188,244,593,631`, `EXTENSION_AUDIT:19`, `README:1038`, `CLAUDE:587`, `AGENTS:904`, Skills). | **FIXED** |
| **C-P2-3** acceptance B Markdown contradicted JSON on values SHA | `acceptance_B_residvol.md:227` corrected: recomputed values sha256 `bc5e193f…` **identical** to recorded; `identical=False` refers to overall `NUMERICALLY_EQUIVALENT`; `.meta.json` differs; cross-ref `CORRECTIONS.md:102-109`. | **FIXED** |
| **C-P2-4** undocumented error codes; `factor test` failure lacked output | Codes added to Skills/SDK/guide tables (`workflow.md:80-106`, `AGENT_RESEARCH_GUIDE.md:244-256`, `CUSTOM_FACTOR_SDK.md:186`, `CORRECTIONS.md:72,174`). `run_factor_test` returns `failure_diagnostics` with `stdout_tail`/`stderr_tail` and `next_actions` includes `research execution status --run-id <exec>` (`custom_factor_tools.py:783-804`). CLI failing test: `E_FACTOR_TEST_FAILED`, diagnostics stdout tail shows `FAILED test_factor.py::test_fail_example`, next action status command. Unit/CLI tests added. | **FIXED** (small residual in new P2-2) |
| **C-P2-5** editing `direction` silently ignored | `custom_factor.py:362-397`: `metadata_hash` now includes `direction`, `source_type`, `source_reference`, `author_type`; docs updated. CLI: changed `direction` in `expr_ref/metadata.yaml` → inspect `working_files_match_registered_version=False` with reason; `factor register` → `E_FACTOR_VERSION_CONFLICT`; restore works. Unit test. | **FIXED** |
| **C-P2-6** Web raw absolute paths; run failure reason not surfaced | `web/services/factors.py:972-990` `_web_relative_artifact_path` relativizes under `artifacts/...`; `_compact_execution_web` adds `reason`, `warnings`, `stdout_tail`, `stderr_tail`, `install_instructions`; `FactorDetailPage.tsx:185-190` renders reason/error and warnings. Real read-only GET over `/tmp/qr_842_c/r2` artifacts: `report.result_path='artifacts/research/py_stub2/metrics/...json'`, `values_path='artifacts/research/...parquet'`, zero `/private/tmp`/`/tmp`/`/Users` paths in responses; Web unit tests updated/assert paths + reason/tail; 2 web tests pass. | **FIXED** |
| **C-P2-7** stale/contradictory docs & status headers | Duplicate 12/13 row removed; 717→721→732 (`RESULTS:115,196,416,509`; `REVIEW:115-119,157,183`); status headers updated (`REVIEW:3-10`, `RESULTS:3-10`, `README` status, `CLAUDE:630`, `AGENTS:947`); C/D historical defect notes cross-referenced to `5e78ce3`; `CORRECTIONS.md` documents corrections. | **FIXED** |
| **C-P2-8** "Skills/CLI only" overstatement; base-commit nuance; expression reproduce method string | `RESULTS:541-543,544,590,601` now "Skills/CLI + disclosed docs/example configs, no platform source"; base-commit nuance documented (`RESULTS:541-543`, `CORRECTIONS.md:146-150`); `custom_factor_backtest.py:490-510` expression-specific method string; acceptance reports have post-review notes. | **FIXED** |
| **C-P2-9** referenced `docker/Dockerfile.research` did not exist | `docker/Dockerfile.research` now exists (20 lines) and is referenced in install instructions (`research_execution.py:375`); BUT its dependency set is insufficient for the runner and there is no `.dockerignore` (see new P2-1). | **PARTIAL** |

---

## 2. Remaining / new findings

### P0 — none

### P1 — must be fixed

#### P1-1 (`validation.json` remains `null` for every newly registered Python factor — contradicts updated immutable-evidence docs)

- **Where**: `src/quantlab/lab/custom_factor.py:761-762` still writes a placeholder
  `validation.json` = `None` (`"# placeholder: overwritten on validation"`); the new
  `write_validation_record` (`custom_factor.py:888-934`, specifically `:920-926`) writes
  `validation.json` only if it does not already exist. Because the placeholder exists, it is
  never replaced; `legacy_validation_json_written` is `False` forever.
- **Documentation contradicted** (updated in this round/commit):
  - `docs/CUSTOM_FACTOR_SDK.md:29`: `validation.json # FIRST executed validation result; IMMUTABLE once written (legacy/pinned path)`.
  - `docs/CUSTOM_FACTOR_SDK.md:236-242`: "`validation.json` is written only once (first executed validation) and is never overwritten".
  - `skills/custom-factor-development/SKILL.md:46-47`: "`validation.json` is the FIRST executed validation record and is immutable once written".
  - `skills/factor-validation/SKILL.md:29-31`; `docs/PHASE8_4_2_CORRECTIONS.md:41-45`.
- **Evidence (reproduced in `/tmp/qr_842_c/r2`)**: fresh Python factor `py_stub2/stub_factor@1.0.0`:
  `factor validate` → `PASS`, `persisted=True`, `validation_record_rel_path='validation_records/val_20270101T224548968204Z_c19dfcd7d2e5.json'`,
  `legacy_validation_json_written=False`; `versions/1.0.0/validation.json` content is
  `'null\n'`; metadata pointer/history are correct; Web/inspect/backtest/reproduce use the
  pointer and work. By contrast, expression factors (no placeholder written at register)
  have the first executed PASS record in `validation.json` (verified `ex_ref`/`ex_ref2`).
- **Impact / concrete failure scenario**: every CLI-initialized Python custom factor (the
  primary path used by acceptance A–D) has a documented `versions/<ver>/validation.json`
  containing `null` even after validation PASS/FAIL; an agent/tool/script that opens the
  documented validation artifact (or follows the updated Skill layout) sees no validation
  result / may believe evidence was not persisted. It is also inconsistent between
  expression and Python factors. Existing external evidence readers keying on
  `validation.json` break for new factors.
- **Fix**: remove the `None` placeholder write in `register_factor` (preferred; expression
  path already works), or make `write_validation_record` treat an existing legacy
  `validation.json` whose parsed content is `None`/not a dict as unwritten and replace it on
  the first executed validation (keeping truly executed records immutable). Add a test
  asserting `json.loads(versions/<ver>/validation.json)["status"] == "PASS"` (and that a
  second validation leaves its bytes unchanged) for a Python factor.

### P2 — recommended fixes

#### P2-1 (new) `docker/Dockerfile.research` cannot run `quantlab.lab.custom_factor_runner`; no `.dockerignore`

- **Where**: `docker/Dockerfile.research:17-19` installs only `numpy polars` and copies the
  repo (`COPY . /opt/quantlab`, `PYTHONPATH=/opt/quantlab/src`); no `.dockerignore` exists in
  the repo root.
- **Concrete failure scenario**: an operator follows `docs/RESEARCH_ISOLATION.md` /
  `research execution backends --json` instructions (`docker build -t
  quantlab-research-sandbox:latest -f docker/Dockerfile.research .`) and then runs
  `factor run --backend isolated_container` (or `auto` after enabling Docker). The runner is
  started as `python -s -m quantlab.lab.custom_factor_runner`
  (`research_execution.py:852,1125`), which imports the `quantlab.lab` package
  `__init__` (`src/quantlab/lab/__init__.py:10-28` → `doctor` → `storage.store` →
  `storage/duckdb_store.py:7 import duckdb`) and `quantlab.lab.custom_factor`
  (`custom_factor.py:42 import yaml`, plus `quantlab.engine` → spec/executor/agent imports
  → pyarrow/other project deps). The image has neither PyYAML, DuckDB, PyArrow, nor the
  remaining project dependencies, so container execution fails at import time with
  `ModuleNotFoundError: No module named 'duckdb'` / `'yaml'` even after a runtime is
  enabled. Also `COPY .` without `.dockerignore` copies the local `.venv` (and any local
  `data/` / `artifacts/` present) into the image build context/image.
- **Disposition note**: round-1 P2-9 asked to ship a minimal Dockerfile or a self-contained
  recipe; the file now exists (so PARTIAL), but it is not a runnable recipe. Container
  backend remains honestly UNAVAILABLE/unverified on this host, so this is P2 rather than a
  current runtime break.
- **Fix**: install the runner's real dependencies (e.g., `pip install --no-cache-dir
  pyyaml duckdb pyarrow numpy polars` — or install the package with its required deps,
  ideally without the heavy web/provider deps if the image should stay minimal; note that
  `quantlab.lab.__init__` imports the whole package so either install deps or make the
  runner importable without executing heavy package `__init__`), add a `.dockerignore`
  excluding `.venv`, `data`, `artifacts`, `.git`, `web/node_modules`, and keep the
  "not prebuilt/live-verified" disclosure until a real container run is performed.

#### P2-2 (new) Workspace aux snapshot mismatch returns different error codes across CLI commands and is invisible to `factor inspect`

- **Where/evidence**: `research_execution.py:984-1001` and `record_approval`
  (`:242-253`) raise `E_FACTOR_CONTENT_MISMATCH`; docs promise this code
  (`skills/custom-factor-development/references/workflow.md:83`,
  `docs/CUSTOM_FACTOR_SDK.md:342`, `skills/research-execution/SKILL.md:67`). Observed CLI
  after appending a line to `tests/test_factor.py` on an approved/valid factor:
  - `research execution approve` → `E_FACTOR_CONTENT_MISMATCH` (matches docs);
  - `factor test` → `E_APPROVAL_REQUIRED` (because `run_factor_test`
    `custom_factor_tools.py:663-683` returns status `APPROVAL_REQUIRED`, and
    `cli_custom.py` maps that status to `E_APPROVAL_REQUIRED`) — next actions are actually
    restore/approve and the message says snapshot mismatch, but a script keying on
    `E_FACTOR_CONTENT_MISMATCH` (documented recovery: `factor restore`) takes the wrong
    branch;
  - `factor validate` → `E_FACTOR_VALIDATION_FAILED` (`execution_backend` FAIL with the
    snapshot-mismatch message), and it **persists a FAIL validation record and supersedes
    prior VALIDATED/RESEARCHED status** (`factor_validation.py:860-894` only treats
    `APPROVAL_REQUIRED`/`UNAVAILABLE` as ephemeral) even though no code was executed.
  - `factor inspect` (`working_matches_version`, `custom_factor.py:577-597`) checks only
    `metadata_hash` + code hash, so after editing workspace `tests/*` it reports
    `working_files_match_registered_version: true` while approval/execution reject the same
    workspace with `E_FACTOR_CONTENT_MISMATCH`.
- **Concrete failure scenario**: an agent edits `tests/reference.py` (or a shared workspace
  file) after approval; it runs `factor test`, sees `E_APPROVAL_REQUIRED`, asks the
  reviewer for a new approval (which is rejected with `E_FACTOR_CONTENT_MISMATCH`), then
  runs `factor validate` (or `factor inspect` reports working files match) and gets a
  persisted FAIL / misleading state instead of the documented restore path.
- **Fix**: surface `E_FACTOR_CONTENT_MISMATCH` consistently from `factor test` and
  `factor validate` when `auxiliary_snapshot_mismatches` is non-empty (and consider treating
  this as a blocked preflight that does not persist validation evidence/supersede lifecycle,
  or at least clearly separate it from failed executed validation); include
  snapshot-mismatch status in `factor inspect` / `factor versions` working-match reporting
  (e.g., `auxiliary_snapshot_mismatches` field). Add CLI tests for the code/message on
  `factor test`, `factor validate`, `factor inspect`.

---

## 3. Commands run

```bash
# targeted tests (all passed; 35 Phase 8.4.2 tests)
.venv/bin/pytest -q tests/unit/test_phase8_4_2_web.py tests/integration/test_phase8_4_2_cli.py   # 6 passed (2 + 4)
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py tests/unit/test_phase8_4_2_backtest_integration.py  # 29 passed (22 + 7)
.venv/bin/pytest --collect-only -q tests/unit/test_phase8_4_2_custom_factors.py tests/unit/test_phase8_4_2_backtest_integration.py tests/integration/test_phase8_4_2_cli.py tests/unit/test_phase8_4_2_web.py
# counts 22 / 7 / 4 / 2 = 35, matching RESULTS.md:115
```

Full suite (reported 732 passed / 2 skipped by dev) and ruff were not re-run; frontend
typecheck/Vitest were not re-run because `web/node_modules` is absent (reported by dev:
typecheck passed and FactorDetailPage Vitest covered; frontend diff inspected statically:
`FactorDetailPage.tsx` renders `latest_execution.reason/error` and warnings).

CLI/Web verification performed with fresh synthetic TEST DATA seeded under
`/tmp/qr_842_c/r2/{data,artifacts}` (`tests.phase41_helpers.seed_mutation_store`):

- `tools list --json` → 79 descriptors / 13 Phase 8.4.2 descriptors; `tools list` custom names match docs.
- Expression factor + `tests/reference.py` before and after register → validation PASS
  (`16 PASS/2 WARN`; reference WARN non-critical; resource_limits PASS).
- Python factor with auto-created reference stub, approved → `factor test` PASS,
  `factor validate` PASS (`16 PASS/3 WARN`), stub reference WARN non-critical.
- Blocked validation (approval removed; approved `--backend isolated_container`):
  `persisted=False`, prior PASS `validation.json` bytes/metadata/history/lifecycle unchanged;
  status-specific `next_actions` (`research execution approve` / `research execution backends`
  + install instructions + trusted_subprocess).
- Unapproved `--backend isolated_container` → `E_APPROVAL_REQUIRED` (matches corrected docs);
  approved unavailable → `E_BACKEND_UNAVAILABLE` with correct actions.
- `factor init --definition-type expression` next_actions (metadata/edit/register/validate only;
  warning says no approval); inline `factor validate --unified --expression` next_actions
  (`factor evaluate --expression '...'`, `factor init`, `factor register`).
- Failing workspace test → `E_FACTOR_TEST_FAILED`, `failure_diagnostics[0].stdout_tail`
  contains pytest failure, next_actions include `research execution status --run-id ...`;
  after `factor restore` → `restored_files` includes `tests/reference.py` and
  `tests/test_factor.py`, `factor test` PASS.
- `factor run --output` + persisted result JSON → both include `run_id == envelope run_id`,
  `experiment_id`, `artifacts`, `next_actions`, `lifecycle_updated_to_researched`;
  envelope == persisted run_id.
- Backtest errors: `E_SPEC_IMMUTABLE` → reuse/choose new research id; `E_FACTOR_NOT_REGISTERED`
  → `factor register`; `E_FACTOR_NOT_VALIDATED` → `factor validate`; dry-run/full custom
  expression/Python backtest succeeded; `research reproduce --id sb_test --mode
  cache_verification|full` after re-validation → IDENTICAL / NUMERICALLY_EQUIVALENT with
  external factor IDENTICAL.
- `direction` edit in working `metadata.yaml` → inspect working match False, register
  `E_FACTOR_VERSION_CONFLICT`; restore resets.
- `factor validate` on aux snapshot mismatch → observed `E_FACTOR_VALIDATION_FAILED`
  (new P2-2); `factor test` → `E_APPROVAL_REQUIRED` (new P2-2); `approve` →
  `E_FACTOR_CONTENT_MISMATCH`.
- Web: constructed read-only `WebConfig` over `/tmp/qr_842_c/r2`; `GET /api/v1/factors/{id}`
  → relative `artifacts/research/...` paths, zero absolute `/private/tmp` `/tmp` `/Users`
  paths; execution payload includes `reason`/`warnings`/`stdout_tail`/`stderr_tail`/
  `install_instructions`; validation pointer (`latest_validation_record`) used.
- `docker/Dockerfile.research` inspected statically; no `.dockerignore` (no docker build/run
  attempted; Docker backend UNAVAILABLE on host).

## 4. Honesty / evidence review (round 2)

- Acceptance A–D artifacts were not modified by the developer except explanatory Markdown
  corrections (post-review notes, 18→19 Python counts, D record counts 8→9/39→40, B hash
  typo, C/D point-in-time defect cross-refs, D quantile-overlap caveat, C discarded-attempt
  disclosure, pre/post-fix `[code]` wording, "Skills/CLI + disclosed docs" wording,
  base-commit nuance); no results/metrics/JSON evidence were changed/regenerated. Checked
  diffs — corrections are transparent and disclosed in `docs/PHASE8_4_2_CORRECTIONS.md`.
- No new fabricated claims found; `docs/PHASE8_4_2_CORRECTIONS.md` and `REVIEW.md` correctly
  describe the fixes, except `validation.json` "first executed validation result" is not
  true for new Python factors (P1-1) and the Dockerfile is described as "minimal ... shipped
  (not prebuilt/live-verified)" without noting its dependency gap (P2-1).
- All remaining honest limits (container UNAVAILABLE/unverified, trusted subprocess not OS
  sandbox, approval procedural, tmp quota container-only, no promotion, EXPLORATORY/quality
  gate FAIL) remain disclosed in docs/Skills and code messages.

## 5. Final verdict

**FIX REQUIRED** — 0 P0, 1 P1 (new Python `validation.json` `null` placeholder regression,
trivial fix), 2 P2 (incomplete Dockerfile recipe / missing `.dockerignore`; aux
snapshot-mismatch error-code & inspect inconsistency). All round-1 P1 findings are genuinely
fixed and verified; after fixing P1-1 and the two P2 items this review scope would pass.
