# Phase 8.4.2 — Independent Review B, Round 2
## Execution security, isolation, resource limits and data protection

- **Reviewer role:** independent reviewer B (no development context); **read-only review**
  (no repository, acceptance, production data/DB or artifact files were modified; probes used
  `/tmp/qr_842_b/` temp dirs and synthetic TEST DATA only).
- **Worktree:** `<worktree>/phase8-4-2-review-b`
- **Commit:** `218428c7c01d802464785a6973b4c4637e3d3cb4` (round-1 base `a05d30b`; new commits
  `f936a83` code/tests/frontend/Dockerfile and `218428c` docs/skills/corrections).
- **Date:** 2027-01-02.
- **Round-1 report:** `/tmp/phase8_4_2_review_b.md`.
- **Dispositions checked:** `docs/PHASE8_4_2_REVIEW.md` §"Independent review round 1 (a05d30b)
  findings and fixes"; `docs/PHASE8_4_2_CORRECTIONS.md`; `git diff a05d30b..218428c`.

## Verdict

**FIX REQUIRED** — 0 × P0, **1 × P1 (new regression introduced by round-2)**, 6 × P2
(5 new/minor + 1 residual edge), all round-1 P1/P2 findings verified **FIXED** in code/tests
(one of the round-1 P2 fixes, B-P2-7 snapshot binding, spawned the new P1 regression).

- **All round-1 P1 findings are genuinely fixed** in code and tests (B-P1-1 BUSY slice leak
  verified fixed by independent probe: no `.npy` left, `input_artifacts_cleaned=True`,
  `input_slice=None`; lock acquired before slice write).
- **All round-1 P2 findings have code/tests/docs fixes** (B-P2-1 tmp disclosure, B-P2-2
  container builder hardening, B-P2-3 approval-on-every-backend policy, B-P2-4 private path,
  B-P2-5 read-only metadata, B-P2-6 procedural approval disclosure, B-P2-7 snapshot binding).
- **New P1 regression (N-P1-1):** the round-2 `auxiliary_snapshot_mismatches` enforcement in
  `execute_code` runs for **all** modes (including `mode="factor"`) and treats a *missing*
  optional workspace reference/test file as a mismatch. Deleting the auto-created stub
  `tests/reference.py` — which the platform's own validation WARN explicitly recommends
  ("implement compute_reference **or delete the file**") and which docs call optional and
  non-blocking — then blocks `factor test`/`factor run` with `E_FACTOR_CONTENT_MISMATCH` and
  turns `factor validate` into a persisted **FAIL** (lifecycle superseded, backtest
  resolution then rejected). Reproduced independently; this worked at `a05d30b`.

---

## Commands run (read-only or `/tmp` only)

```bash
git status --short; git log --oneline -6; git diff --stat a05d30b..218428c
git show --stat f936a83; git diff a05d30b..218428c -- src/quantlab/lab/research_execution.py
git diff a05d30b..218428c -- src/quantlab/lab/custom_factor.py src/quantlab/storage/metadata.py
git diff a05d30b..218428c -- src/quantlab/lab/custom_factor_backtest.py src/quantlab/lab/custom_factor_tools.py
git diff a05d30b..218428c -- src/quantlab/engine/registry.py src/quantlab/lab/workspace.py src/quantlab/lab/cli_custom.py
git diff a05d30b..218428c -- src/quantlab/web/services/factors.py tests/ docs/research/phase8_4_2/
cat docker/Dockerfile.research; ls -la .dockerignore

.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py \
  -k "approval_gating or limits_invalid or container_backend or test_mode_stages or blocked_execution_and_aux or warehouse_metadata_readonly or immutable_validation or cancel_running or semantic_version or data_provider_no_lookahead or cache_pollution"   # 11 passed
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py            # 22 passed
.venv/bin/pytest tests/unit/test_phase8_4_2_web.py                         # 2 passed
.venv/bin/pytest -q tests/unit/test_phase8_4_2_backtest_integration.py -k "backtest_full_flow or preflight_rejects"   # 2 passed
.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py::test_backtest_preflight_rejects_unvalidated_missing_tampered_and_pit_violations   # fails alone (pre-existing order dependency; see observations)

.venv/bin/python /tmp/qr_842_b/probe_busy.py     # BUSY cleanup probe on new code
.venv/bin/python /tmp/qr_842_b/probe_r2.py       # container commands (partial; old kwarg error for old probe line)
.venv/bin/python /tmp/qr_842_b/probe_r2b.py      # multi-version workflow, metadata_hash compat, WAL edge
.venv/bin/python /tmp/qr_842_b/probe_r2c.py      # older-version run/reproduce after restore
.venv/bin/python /tmp/qr_842_b/probe_r2d.py      # snapshot mismatch error code in test/run
.venv/bin/python /tmp/qr_842_b/probe_r2e.py      # delete optional stub reference after registration

grep -rn "/Users/|<user>|token|secret|password|api_key" docs/ skills/ ...   # tracked docs scan
stat -f "%N mtime=%Sm" <QUANTLAB_DATA_DIR> <QUANTLAB_ARTIFACTS_DIR>/paper/paper.sqlite ...
find /tmp/ql_accept_842_{A,B,C2,D} -type f -newermt "2027-01-02 06:00:00"    # 0 files (acceptance untouched)
```

---

## Round-1 finding disposition (verification in code/tests — not only docs)

| Round-1 finding | Severity | Verification / evidence (round 2) | Status |
|---|---|---|---|
| **B-P1-1** `E_EXECUTION_BUSY` leaked PIT input slice `.npy` (slice written before lock; cleanup skipped on busy) | P1 | `research_execution.py:1203-1230`: `_ExecutionLock` now wraps `write_input_slice`; `_cleanup_input()` (`:1196-1200`) runs in `except ExecutionError` (`:1232-1250`) and `except BaseException` (`:1251-1254`) plus normal path (`:1319-1320`). `base_record["input_slice"]=None` until slice written; busy path never writes slice. Regression assertions in `test_trusted_subprocess_limits_invalid_output_and_cleanup` (`tests/...custom_factors.py:541-551`: busy records `input_artifacts_cleaned is True`, `input_slice is None`, no `.npy`). My independent probe (`/tmp/qr_842_b/probe_busy.py`, held flock): `BUSY`, leftover `.npy: []`, `input_artifacts_cleaned: True`, `slice bytes: 0`. | **FIXED** |
| **B-P2-1** `tmp_mb=512` requested but not enforced/undisclosed on trusted backend | P2 | `research_execution.py:1189` trusted `limits_not_enforced` now includes `tmp_quota_not_enforced`; `backend_status` `not_enforced` (`:474`) adds tmp quota note; docs `RESEARCH_EXECUTION.md:32-33,167`, `RESEARCH_ISOLATION.md:53-54`, `skills/research-execution/SKILL.md:88`, `references/approval_and_limits.md:68` mark container-only; test asserts record (`custom_factors.py:414`) and container status (`:626` area). | **FIXED (disclosed)** |
| **B-P2-2** Container builder: file mounted at `/code` vs `--code /code/factor.py`; weak test-mode flags; no RUNNING/cancel; output uid | P2 | `research_execution.py:795-880`: shared `_container_base_args`; `_container_command(code_dir=work_dir, code_name=...)` mounts `<work_dir>:/code:ro` and passes `--code /code/<file>`; `_container_test_command` uses same base hardening (`--cap-drop ALL`, `--security-opt no-new-privileges`, `--network none`, `--read-only`, non-root) + `PYTHONPATH=/work`; `--name` + `container_name` stored (`:1133,1182`), RUNNING record written (`record_path` passed `:1228`), `cancel_execution` kills pid + runtime `kill` (`:1429-1437`); `os.chmod(output_dir, 0o777)` (`:1136`); `docker/Dockerfile.research` shipped. My probe output confirms `-v /tmp/work:/code:ro ... --code /code/factor.py` and test-mode flags. Semantic assertions in test (`:673-699`). Backend remains honestly `UNAVAILABLE`; live execution untested (disclosed). Residual notes: cancel runtime default & no container RUNNING/cancel test → N-P2-4. | **FIXED (structurally; live unverified by design)** |
| **B-P2-3** Docs claimed container runs need no approval while code always required approval | P2 | Policy chosen: approval always required (fail-closed). Code approval check remains before `select_backend` (`research_execution.py:1000-1070`); `backend_status` container has `requires_approval: true`, `auto_approval: false` (`:481-482`); all docs/Skills/CLI aligned (`RESEARCH_EXECUTION.md:43-44,123`, `CUSTOM_FACTOR_SDK.md:11`, `RESEARCH_ISOLATION.md:98-99`, `cli_custom.py:619-622`); test asserts unapproved container request → `APPROVAL_REQUIRED` (`custom_factors.py:648-656`). Grep for stale "approvals are not needed" finds none. | **FIXED** |
| **B-P2-4** `<HOME>/.docker/run/docker.sock` in tracked docs | P2 | Replaced with `$HOME/.docker/run/docker.sock` at `RESEARCH_ISOLATION.md:13-14` and `PHASE8_4_2_RESULTS.md:25`. Global grep of new docs/skills/acceptance reports finds no `/Users/`/username (only historical review-table mentions of the earlier fix). | **FIXED** |
| **B-P2-5** Pure metadata reads opened RW (transient WAL sidecars in `data/`) | P2 | `storage/metadata.py:190-215`: `_connect_ro` uses `mode=ro` + `immutable=1` when `-wal` absent/empty + `PRAGMA query_only=ON`, returns `None` when DB absent; all 25 read methods use `_connect_ro`, all 11 write methods still `_connect` (verified by AST mapping); test `test_warehouse_metadata_readonly_no_sidecars` (`custom_factors.py:1312-1344`) asserts no sidecars and unchanged DB mtime, passed. Residual crash/active-WAL edge → N-P2-5. | **FIXED (normal clean-WAL path)** |
| **B-P2-6** Self-approval technically possible; approval procedural | P2 | Documented as procedural/human review gate, not cryptographic, in `RESEARCH_EXECUTION.md:107-111`, `RESEARCH_ISOLATION.md:56`, `PHASE8_4_2_DESIGN.md:110`, `AGENT_RESEARCH_GUIDE.md:242`, Skills (`research-execution/SKILL.md:70`, `references/approval_and_limits.md:28`, `custom-factor-development/SKILL.md:157`, `quantlab/SKILL.md:107`), `CORRECTIONS.md:69,188`. No false crypto claim. | **FIXED (disclosed)** |
| **B-P2-7** Workspace tests/reference could diverge from registered snapshot at approval | P2 | `custom_factor.py:821-881` (`auxiliary_snapshot_mismatches`) enforced in `record_approval` (`research_execution.py:240-252`) and `execute_code` (`:987-999`); `restore_version` restores snapshot `tests/*` (`custom_factor.py:1090-1106`); unit tests `test_test_mode_stages...` (`:1072-1079`) and `test_blocked_execution_and_aux_snapshot_mismatch` (`:1288-1309`). **But** unconditional enforcement (including `mode="factor"` and missing-in-workspace) created a new P1 regression → see **N-P1-1**; `factor test` mismatch maps to `E_APPROVAL_REQUIRED` → N-P2-1; disposition claims "CLI regression tests" but only direct unit tests exist for this path (CLI restore test does not assert `workspace_tests_restored`). | **FIXED (enforcement) — spawned N-P1-1** |

---

## New / remaining findings

### N-P1-1 (NEW REGRESSION) — Deleting the optional stub `tests/reference.py` (or optional `tests/test_factor.py`) after registration blocks all execution with `E_FACTOR_CONTENT_MISMATCH` and turns validation into a persisted FAIL

- **Location:**
  - `src/quantlab/lab/custom_factor.py:844-881` — `auxiliary_snapshot_mismatches` iterates
    `set(ws) | set(snap)` and reports `missing_in_workspace` whenever the version snapshot
    has a file the workspace lacks (`:858-863`).
  - `src/quantlab/lab/research_execution.py:987-999` — `execute_code` calls it
    **unconditionally for every mode**, including `mode="factor"` (which executes only the
    snapshot `factor.py` and never stages tests/reference), before the approval check.
  - `src/quantlab/lab/custom_factor_tools.py:658-677` — `run_factor_test` pre-check returns
    `status: "APPROVAL_REQUIRED"` for any mismatch.
  - `src/quantlab/lab/factor_validation.py:1264-1271` — validation WARN text explicitly
    instructs: "`tests/reference.py is the unimplemented starter stub; implement
    compute_reference or delete the file; non-blocking optional check`".
  - `docs/CUSTOM_FACTOR_SDK.md:328-335` — "The independent reference is optional and
    non-blocking. Missing `tests/reference.py`, the auto-created unimplemented stub ... yields
    a non-blocking `reference_comparison` WARN".
- **Precondition:** every Python `factor init` auto-creates `tests/reference.py` (stub) and
  `tests/test_factor.py` templates (`custom_factor_tools.py:443-450`), and `register_factor`
  copies them into `versions/<ver>/tests/` (`custom_factor.py:693-700`). Approval bindings
  and `restore_version` also cover them.
- **Concrete failure scenario (reproduced):** Python factor registered + approved; validation
  returns PASS with `reference_comparison` WARN advising "implement ... or delete the file".
  Author deletes `tests/reference.py` (or deletes the optional `tests/test_factor.py`
  template). Now:
  1. `factor test` → `status APPROVAL_REQUIRED`, reason "auxiliary file(s) differ from
     registered version snapshot: ['tests/reference.py']"; CLI would return
     `E_APPROVAL_REQUIRED` and suggest re-approval (impossible until restore).
  2. `factor run` → raises `ExecutionError E_FACTOR_CONTENT_MISMATCH
     auxiliary file(s) differ from registered version snapshot: tests/reference.py
     (missing_in_workspace)` — even though `mode="factor"` never uses `reference.py`.
  3. `factor validate` → FAIL persisted (`execution_backend`: "factor execution FAILED:
     ExecutionError: auxiliary file(s) differ from registered version snapshot:
     tests/reference.py (missing_in_workspace)"), metadata `validation_status=FAIL`,
     lifecycle superseded; subsequent backtest resolution rejects the factor
     (`E_FACTOR_NOT_VALIDATED`).
- **Evidence:** my probe `/tmp/qr_842_b/probe_r2e.py` (synthetic TEST DATA):
  ```
  validation before delete: PASS | ref check: WARN no independent reference implementation ... implement compute_reference or delete the file
  factor test after deleting stub: APPROVAL_REQUIRED | auxiliary file(s) differ from registered version snapshot: ['tests/reference.py'] ...
  run after deleting stub RAISED: ExecutionError E_FACTOR_CONTENT_MISMATCH ... tests/reference.py (missing_in_workspace)
  validation after delete: FAIL persisted True failed: ['execution_backend']
  ```
  `restore_version` restores the stub and `factor test` passes again (probe `probe_r2d.py`),
  so recovery exists but is counter-intuitive and contradicts the WARN text.
- **This is a round-2 regression:** at `a05d30b`, deleting the stub did not fail execution
  (`find_approval` only checks auxiliary files actually executed; `mode="factor"` has empty
  aux; validation `reference_comparison` is WARN when the file is absent). It was introduced
  by the strict snapshot check in `execute_code`/`run_factor_test`.
- **Secondary edge:** the mismatch error message says `factor restore --version <ver>`
  fixes it, but for a workspace file that is *not* in the snapshot
  (`not_in_registered_version_snapshot`, e.g. a newly added `tests/test_<fid>.py`), restore
  does not delete extra workspace files, so restore does not clear the mismatch.
- **Suggested fix (choose one, consistently):**
  1. Enforce snapshot equality only for auxiliary files **actually staged/executed** for the
     current mode (intersect with `aux_paths` / `workspace_auxiliary_files` present), so
     deletion of an optional, non-executed file never blocks `mode="factor"`; or
  2. Treat `missing_in_workspace` for optional snapshot files as "not executed / absent"
     (report a non-blocking warning), keeping mismatch FAIL for changed/extra files; or
  3. If strict binding is intended, remove "or delete the file" from the validation WARN,
     document that deleting any snapshotted auxiliary requires a new version, and make
     `restore`/a platform command handle removal/extra files.
  Add regression tests for deleting optional `tests/reference.py` and `tests/test_factor.py`
  after registration (at least `factor run`/`validate` must remain usable when the optional
  file is absent and not executed).

### N-P2-1 — `factor test` reports snapshot mismatch as `APPROVAL_REQUIRED` / `E_APPROVAL_REQUIRED` with a misleading re-approve action

- **Location:** `src/quantlab/lab/custom_factor_tools.py:661-677` (returns
  `status: "APPROVAL_REQUIRED"` for `auxiliary_snapshot_mismatches`, with second next action
  `_approve_action(...)`); `src/quantlab/lab/cli_custom.py:241-245` maps status
  `APPROVAL_REQUIRED` → `E_APPROVAL_REQUIRED`.
- **Failure scenario:** user edits workspace tests/reference (drift) and runs `factor test`;
  CLI returns `E_APPROVAL_REQUIRED` with an approve next action, though docs list
  `E_FACTOR_CONTENT_MISMATCH` for snapshot divergence and calling `record_approval` in that
  state raises `E_FACTOR_CONTENT_MISMATCH` anyway. Verified by probe `probe_r2d.py`:
  `factor test status: APPROVAL_REQUIRED` vs `factor run raised: E_FACTOR_CONTENT_MISMATCH`.
- **Fix:** return the mismatch as its own status/code (`E_FACTOR_CONTENT_MISMATCH`) with
  restore/new-version next actions only (no approve action unless files match snapshot), and
  add a CLI test.

### N-P2-2 — `metadata_hash` schema change silently invalidates pre-existing (pre-`f936a83`) version records; no legacy/migration path

- **Location:** `src/quantlab/lab/custom_factor.py:363-402` (`metadata_hash` now includes
  `direction`, `source_type`, `source_reference`, `author_type`); `working_matches_version`
  (`:604-625`) compares recomputed `metadata_hash(meta)` against the stored
  `metadata_hash`; `run_factor_test`/`run_custom_factor` raise `E_FACTOR_VERSION_MISMATCH`.
- **Failure scenario:** a workspace created on `a05d30b` or earlier has `metadata.json`
  records with the old hash. On `218428c`, `working_matches_version` returns
  `False ("working metadata.yaml differs from registered version (register a new version)")`
  for an unchanged workspace; `factor test`/`run` refuse with `E_FACTOR_VERSION_MISMATCH`.
  Acceptance workspaces under `/tmp/ql_accept_842_*` are frozen and not re-run (disclosed in
  CORRECTIONS), and no repo artifacts are affected, but no migration/versioned-hash scheme or
  explicit upgrade note exists.
- **Evidence:** probe `probe_r2b.py` simulating an old-scheme hash on a fresh valid version
  record: `recorded new hash f7bf67a3c873 vs old scheme b114bafe24d3`; `working_matches_version:
  False | working metadata.yaml differs from registered version`; `factor test raised
  E_FACTOR_VERSION_MISMATCH`.
- **Fix (documentation or code):** document in `CORRECTIONS.md`/SDK that pre-fix version
  records require re-registering a new version (or accept legacy hashes alongside the new
  scheme).

### N-P2-3 — `docker/Dockerfile.research` uses `COPY . /opt/quantlab` with no `.dockerignore`

- **Location:** `docker/Dockerfile.research:3,19` ("build from the repo root:
  `docker build ... .`", `COPY . /opt/quantlab`); repository has no `.dockerignore`
  (`ls -la .dockerignore` → not found).
- **Failure scenario:** an operator follows `docs/RESEARCH_ISOLATION.md:81-92` and builds
  from the repo root; Docker sends the whole repo as build context and bakes local
  `data/` (warehouse parquet, ~hundreds of MB), `artifacts/` (production paper/forward
  SQLite DBs, frozen signals, acceptance artifacts), `.venv/`, and possibly local config/secret
  files into image layers. No live container claim is made (image unbuilt/unverified), but
  building it as documented would embed local/production data in the sandbox image.
- **Fix:** add a `.dockerignore` excluding `data/`, `artifacts/`, `.venv/`, `.git/`,
  `web/node_modules/`, docs/screenshots etc., and copy only `src/`, `pyproject.toml` (or the
  needed package) into the image; mention it in the isolation docs.

### N-P2-4 — Container cancel assumes `docker` when `QUANTLAB_CONTAINER_RUNTIME` is unset; container RUNNING/cancel path has no test

- **Location:** `src/quantlab/lab/research_execution.py:1429-1437` (`runtime = env
  QUANTLAB_CONTAINER_RUNTIME or "docker"`); `detect_container_runtime` (`:388-410`) may
  auto-select `podman` when env unset; `base_record` stores `container_name` but not the
  detected runtime (`:1182`).
- **Failure scenario:** on a Podman-only host (env unset, podman auto-detected/verified),
  a running container execution is cancelled: `cancel_execution` looks up `docker`, which is
  absent → skips the runtime kill and relies on `killpg` of the podman client pid, which may
  not stop the container inside the Podman VM. Also no unit test exercises the container
  RUNNING-record/cancel branch (only builder strings are tested; container unavailable on
  this host, so this remains structurally untested).
- **Fix:** store the selected `runtime` in the execution record and use it in
  `cancel_execution`; add a monkeypatched unit test for container cancel (fake runtime binary)
  and one asserting the RUNNING record contains `container_name`/`runtime`.

### N-P2-5 — Residual read-only metadata edge: non-empty `-wal` without `-shm` makes `mode=ro` create `-shm` (or fail on a read-only directory)

- **Location:** `src/quantlab/storage/metadata.py:191-215` (`immutable=1` only when `-wal`
  absent/empty; otherwise plain `mode=ro`).
- **Evidence:** minimal probe (`probe_r2b.py`): copying `meta.sqlite` + non-empty
  `meta.sqlite-wal` (no `-shm`) and calling `MetadataDB.list_dataset_files()` created
  `meta.sqlite-shm` in the directory (dir touched). On a genuinely read-only data dir with
  such an unclean/active WAL state, SQLite cannot create the wal-index and the read would
  raise `OperationalError`. Normal clean-WAL operation (production currently has no
  `-wal`/`-shm`) is sidecar-free as tested.
- **Assessment:** minor edge (only crash/active-writer state); acceptable if documented;
  alternative is to detect a missing sidecar and fall back to a clear error message or a
  documented read-only WAL policy (same trade-off as the Web `sqlite_ro` layer).

### N-P2-6 — Minor test issues (not platform defects)

- **Vacuous assertion:** `tests/unit/test_phase8_4_2_custom_factors.py:701`:
  `assert "tmp_quota_not_enforced" in smoke_limits if isinstance((smoke_limits :=
  locals().get("smoke_limits")), list) else True` — `smoke_limits` is undefined, so the
  `else True` branch always passes. The real assertion exists at `:414`, so coverage is not
  lost; remove the tautology.
- **Pre-existing test-order dependency:** `test_backtest_preflight_rejects_unvalidated_missing_tampered_and_pit_violations`
  fails when run alone (`classification == 'INVALID'` because study `unit_custom_bt` is
  registered by the preceding `test_backtest_full_flow...` in the module-scoped fixture
  store); it passes in file order and in the full suite. This dependency already existed at
  `a05d30b` (same line 462 there), so not a round-2 regression — only a test-isolation nit.
- **Disposition wording nuance:** `PHASE8_4_2_REVIEW.md:250` says "direct + CLI regression
  tests" for B-P2-7; only direct unit tests assert `E_FACTOR_CONTENT_MISMATCH`/snapshot
  mismatch, and the CLI restore test (`tests/integration/test_phase8_4_2_cli.py:315-318`)
  does not assert restored tests/reference (the unit test at `custom_factors.py:343-355`
  does). Optional to add CLI coverage with N-P1-1 fix.

---

## Scope re-verification (round-2 changed code)

- **Approval gating / hashes:** unchanged core (`record_approval`/`find_approval`) plus the
  additional snapshot-mismatch gate in `record_approval` (`research_execution.py:240-252`)
  and `execute_code` (`:987-999`); no bypass added; snapshot `factor.py` re-hash still
  enforced (`:942-952`). Approval now checked before backend selection for container too
  (test `:648-656`). `metadata_hash` widened to execution/identity-relevant fields
  (`custom_factor.py:363-402`) — strengthens binding; legacy compatibility caveat N-P2-2.
- **TrustedSubprocessBackend enforcement:** lock-before-write + cleanup on all paths
  (verified by passing test file and probe); timeout/memory/output/cancel/env/process-group
  logic unchanged; `tmp_quota_not_enforced` disclosed in every trusted record.
- **Container backend honesty:** still `UNAVAILABLE` on this host, never silently falls back,
  `requires_approval: true`; builder semantics fixed (probe output); still structurally only,
  which docs state; residual N-P2-4 / Dockerfile N-P2-3.
- **Data boundary / workspace isolation:** unchanged `write_input_slice` (declared fields,
  `labels_included=false`, no label buffer); acceptance record inspection from round 1 still
  applies; workspace guards, immutability, and version conflict tests passed; validation
  records now append-only (`custom_factor.py:888-972`) and `validation.json` written once,
  blocked preflight ephemeral (`factor_validation.py:1549-1598`, test `:1210-1270` passed);
  no writes outside artifacts/research (diff grep).
- **Acceptance/evidence protection:** acceptance `/tmp/ql_accept_842_*` files unchanged since
  round-1 (0 files modified after 2027-01-02 06:00); committed acceptance JSONs unchanged;
  only explanatory Markdown corrections + post-review notes added (diff reviewed: B sha
  sentence, D counts, C discarded-attempt disclosure, D quantile caveat, check-count fixes —
  no result/number regenerated or fabricated); production `data/` dir mtime unchanged
  (Jan 2 05:26:19), `meta.sqlite` Jan 1 22:10, `paper.sqlite`/`forward.sqlite` Dec 31;
  repository working tree clean.
- **Tracked docs secrets/paths:** no `/Users/`, username, tokens/keys/passwords in new
  docs/skills/acceptance reports; B-P2-4 fixed.
- **P1 fixes from acceptance not weakened:** preflight immutability, duplicate non-blocking,
  test-mode reference staging, and generic variation overrides remain in place; tests
  covering rejected immutable spec and backtest full flow passed in file order.

---

## Summary

| Category | Count |
|---|---|
| P0 | 0 |
| P1 (new regression) | 1 (N-P1-1) |
| P2 (new/minor/residual) | 6 (N-P2-1 … N-P2-6) |
| Round-1 P1 fixed | 1/1 |
| Round-1 P2 fixed | 7/7 (B-P2-7 with the new N-P1-1 side effect) |

**Verdict: FIX REQUIRED** — fix N-P1-1 (optional reference/test deletion blocking all
execution and validation) before merge; N-P2-1/N-P2-2 are quick correctness/doc fixes; the
remaining P2s are latent/hygiene items in the honestly-unavailable container path and
read-only metadata edge. No P0 security/isolation/approval bypass was found, and all
round-1 P1 findings are verified fixed in code and tests.
