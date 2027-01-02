# Phase 8.4.2 — Independent Review B
## Execution security, isolation, resource limits and data protection

- **Reviewer role:** independent reviewer B (no development context); **read-only review**
  (no repository, acceptance, production data/DB or artifact files were modified; probes used
  `/tmp/qr_842_b/` temp dirs and synthetic TEST DATA only).
- **Worktree:** `<worktree>/phase8-4-2-review-b`
- **Commit:** `a05d30bd00746efc6344f353bb225ca0c788d4b2` (branch `phase8-4-2-review-b`;
  base `9b4159167092b5f612a869343fbc3098434dd727`; commits `5802ee4`, `7954fea`, `e508243`,
  `5e78ce3`, `a05d30b`).
- **Date:** 2027-01-02.

## Verdict

**FIX REQUIRED** — 1 × P1 (localized resource-cleanup defect in the controlled execution
error path), 0 × P0, 7 × P2 (documentation/claim inconsistencies, latent container-builder
defects in the honestly-unavailable path, one procedural approval-control note, one minor
transient production metadata touch). All approval-gating, hash-binding, isolation-claim
honesty, data-boundary (no labels), workspace path guards, and acceptance A–D compliance
checks that I tested **passed**; no authorization bypass, sandbox overclaim, secret/private
path in committed docs (except the P2 lines noted), or durable production-data write was
found.

---

## Files and artifacts read

- `git diff 9b415916..a05d30b` (source), `git show e508243`, `git show 5e78ce3`
- `src/quantlab/lab/{research_execution,research_data,custom_factor,custom_factor_runner,custom_factor_tools,factor_validation,workspace,custom_factor_backtest,backtest_tools,experiment_tools,cli_custom}.py`
- `src/quantlab/engine/{external_factors,registry}.py`, `src/quantlab/storage/{store,metadata}.py`, `src/quantlab/research/panel.py`, `src/quantlab/web/services/factors.py`, `src/quantlab/agent/tools.py`
- Docs: `docs/PHASE8_4_2_{DESIGN,RESULTS,REVIEW,EXTENSION_AUDIT}.md`, `docs/CUSTOM_FACTOR_SDK.md`, `docs/RESEARCH_EXECUTION.md`, `docs/RESEARCH_ISOLATION.md`, `docs/AGENT_RESEARCH_GUIDE.md`, `docs/AGENT_TOOL_CATALOG.md`
- Skills: `skills/{custom-factor-development,factor-validation,research-execution,quantlab}/**`
- Acceptance evidence (read-only): `docs/research/phase8_4_2/acceptance_{A,B,C,D}_*.{md,json}` and `/tmp/ql_accept_842_{A,B,C2,D}/`
- Tests: `tests/unit/test_phase8_4_2_{custom_factors,web}.py`, `tests/unit/test_phase8_4_2_backtest_integration.py`, `tests/integration/test_phase8_4_2_cli.py`

## Commands run (all read-only or in `/tmp`)

```bash
git log --oneline -6; git diff --stat 9b415916..a05d30b
git show e508243 -- src/quantlab/lab/research_execution.py src/quantlab/lab/factor_validation.py
git show 5e78ce3 -- src/quantlab/lab/backtest_tools.py src/quantlab/engine/registry.py
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py \
  -k "approval_gating or test_mode_stages or container_backend or limits_invalid or data_provider_no_lookahead or cache_pollution"   # 6 passed
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py::test_validation_detects_constant_order_nondeterminism_and_reference_mismatch \
  tests/unit/test_phase8_4_2_backtest_integration.py::test_rejected_immutable_spec_does_not_mutate_working_config_or_artifacts  # 2 passed
.venv/bin/pytest tests/unit/test_phase8_4_2_web.py                    # 2 passed
.venv/bin/python /tmp/qr_842_b/probe_busy.py                         # BUSY input-slice leak + container cmd dump
.venv/bin/python /tmp/qr_842_b/probe_paths.py; probe_symlink2.py    # path traversal/symlink guards
.venv/bin/python /tmp/qr_842_b/probe_preflight.py; probe_preflight2.py  # preflight DB side effects
.venv/bin/python - <<'PY' ... backend_status(force=True) ... PY     # live container probe
python3 - <<'PY' ... audit approvals/execution records/hashes ... PY # acceptance A–D evidence audit
python3 - <<'PY' ... diff committed vs /tmp final acceptance JSONs ... PY
grep -rn "/Users/|<user>|token=|api_key=|password=|secret=" docs/ skills/ ...   # tracked docs scan
stat -f "%N mtime=%Sm" <QUANTLAB_DATA_DIR> ... (read-only stat)
```

---

## Scope verification results

### 1. Approval gating — PASS

- `record_approval` (`src/quantlab/lab/research_execution.py:184-285`) requires a non-empty
  `--approver` and a non-empty `--review-hash` (or existing `--review-file`, hashed);
  otherwise `E_APPROVAL_INVALID`. CLI option is mandatory
  (`src/quantlab/lab/cli_custom.py:596`). No auto-approval, env var or bypass flag exists
  (grep of `src/quantlab/lab`, `src/quantlab/cli.py`).
- Binding: `research_id` + `factor_id` + `factor_version` + `code_hash` + `metadata_hash`
  + `auxiliary_hashes`; snapshot `factor.py` is re-hashed and compared to the registered
  `code_hash` before approval (`research_execution.py:229-239`) and again before every
  execution (`:879-890`).
- Auxiliary hashes include workspace `tests/test_factor.py` and `tests/reference.py`
  (`_aux_files_for`, `:170-181`); `find_approval` (`:288-334`) rejects any executed aux file
  whose hash is not covered. Test-mode staging copies `factor.py`, `test_factor.py` and
  `reference.py` read-only (`0o444`) into `work_dir` (`:1048-1070`) and checks both aux
  hashes (`:908-933`). Verified by the passing regression test
  `test_test_mode_stages_approved_reference_and_invalidates_on_change`
  (`tests/unit/test_phase8_4_2_custom_factors.py:945-1008`) and by my probes: editing
  `reference.py` or `tests/test_factor.py` after approval returns `APPROVAL_REQUIRED` with
  "auxiliary file ... hash is not covered".
- Acceptance evidence: all **157** execution records across A/B/C2/D (A 26, B 51, C2 40,
  D 40) are `approved=true`, `backend=trusted_subprocess`,
  `isolation_claim=REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`, and every record's
  approval id / code hash / metadata hash / auxiliary hashes match an entry in the
  workspace's `execution_approvals.json` (0 mismatches). No unapproved execution succeeded.
- **P2 caveats** (see findings 4–6): approval is procedural (a shell-capable agent can call
  the CLI approve itself); workspace aux files are not verified against the registered
  version's `tests/` snapshot; container path is described as approval-free but code
  requires approval.

### 2. TrustedSubprocessBackend enforcement vs claims — PASS with one P1 cleanup bug, one P2 claim gap

Verified in `_run_monitored` / `_preexec_limits` / `_sanitized_env` /
`_ExecutionLock` (`research_execution.py:517-774`):

- Wall timeout: deadline loop (0.05 s), `killed_for_timeout`, process-group kill
  SIGTERM→SIGKILL (`_kill_group:588-608`), final group `SIGKILL` cleanup (`:738-739`);
  `TIMEOUT` classification. Covered by test (`:456-460`), passed.
- `RLIMIT_CPU` = timeout+5 soft / +2 hard, `RLIMIT_FSIZE` = `max_output_bytes + stdout +
  stderr + 2 MiB`, `RLIMIT_CORE=0` (`:576-585`, `:664`, `:684`).
- Approximate memory: `ps -o rss= -p <pid>` polled every 0.2 s; kill →
  `MEMORY_LIMIT_EXCEEDED` (`:611-621`, `:722-730`). Tested (288 MB vs 120 MB limit) and
  passed. Limitations: only the direct child pid is polled (descendant memory not counted),
  and `ps` failures silently disable the check — both consistent with the disclosed
  "approximate"/"multi-process not enforced" wording, but not spelled out.
- Output caps: runner checks `max_output_bytes` and unlinks oversized `result.npz`
  (`custom_factor_runner.py:246-257`); stdout/stderr truncated to 64 KiB in records
  (`_read_capped:624-632`); huge stdout test passed (`:491-499`).
- Sanitized env: freshly constructed minimal env, no inherited secrets; `HOME`/`TMPDIR`
  redirected to work dir; thread env pinned; `PYTHONHASHSEED=0`
  (`:554-573`). Verified.
- Process-group cleanup: `start_new_session=True` + killpg; input `.npy` deleted after
  normal/failed/timed-out/cancelled runs (`:1214-1218`), confirmed in real acceptance
  records (`input_artifacts_cleaned: true`, no `.npy` remaining).
- Concurrency lock: `flock(LOCK_EX|LOCK_NB)` on
  `<artifacts>/research/.execution.lock` → `E_EXECUTION_BUSY` (`:517-545`, `:1124`); test
  passed (`:511-519`).
- Cancel: flag + SIGTERM/KILL to process group; monitor marks `CANCELLED` even if the child
  exited on the signal first (`:714-716`, `:742-746`); `cancel_execution` idempotent on
  terminal records (`:1304-1348`); test passed (`:530-580`).
- Static scan: `_safety_scan` is advisory-only (`factor_validation.py:322-337`), emits
  `WARN` when hits and `PASS` with "NOT a sandbox" detail when clean (`:1063-1077`); docs
  and skills state advisory only. Verified.
- **P1:** `E_EXECUTION_BUSY` leaves the full PIT input slice `.npy` files on disk
  (see Finding 1).
- **P2:** `tmp_mb=512` appears in `resource_limits_requested` and the main docs table but is
  not enforced on the trusted backend and is absent from `limits_not_enforced`
  (see Finding 2).

### 3. IsolatedContainerBackend honesty / no silent fallback — PASS (UNAVAILABLE honest)

- Live probe on this host (my run): `trusted_subprocess.available=true`,
  `requires_approval=true`, `auto_approval=false`,
  `isolation_claim=REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`;
  `isolated_container.available=false`, `isolation_claim=UNAVAILABLE`, reason
  `no working container runtime daemon/VM detected (docker/podman server unreachable)`,
  evidence shows Docker 29.9.1 binary but `docker info` rc 1 (socket absent) and Podman
  binary but `podman info` rc 125 (no machine). Matches `docs/RESEARCH_ISOLATION.md` and
  §1 of `docs/PHASE8_4_2_RESULTS.md`.
- Requesting `--backend isolated_container` returns a record with `status=UNAVAILABLE`,
  `isolation_claim=UNAVAILABLE`, `available=false`, no `values_path`, install instructions
  and backend evidence, and **executes nothing** (`research_execution.py:996-1015`); it
  never falls back to trusted (`select_backend:494-511`). Unit test
  `test_container_backend_unavailability_and_structure` (`:586-648`) passed and asserts
  these properties; network/unmounted/read-only-container tests are honestly documented as
  unverified (`docs/RESEARCH_ISOLATION.md:65-79`, REVIEW gap #1).
- `limits_not_enforced` in real trust records is exactly
  `["filesystem_isolation", "network_isolation"]`, and every record/approval carries the
  "NOT an OS sandbox" warning. No false sandbox claim found.
- **P2s:** container command builder has latent defects (Finding 3); docs say container
  runs don't need approval while code always requires it (Finding 7).

### 4. Data boundary, workspace isolation, data protection — PASS

- `write_input_slice` (`research_data.py:453-498`) writes only declared
  `required_fields` (validated against `DATA_PROVIDER_FIELDS`, `custom_factor.py:340-342`),
  dense `[n_days, n_syms]` arrays, `eligible.npy`, `meta.json` with
  `labels_included: false`; `make_slice(loaded, row_end=loaded.end_row)` excludes the
  label buffer. Real acceptance record inspected: fields `['amount','daily_return']`,
  `labels_included=false`, calendar ends `2025-12-31` (= requested end), `context.end=2025-12-31`,
  `window_start_row=278`; no forward/label field exists in `FIELDS` and `FactorData.field`
  raises `KeyError` for undeclared fields. Test `test_data_provider_no_lookahead_boundary`
  passed.
- Workspace path guards (`workspace.py:64-98`, `custom_factor.py:424-501`) verified by
  probes: `../` research_id rejected, reserved names (`phase4`) rejected, `../` factor_id /
  invalid ids rejected, `../../x` version rejected, symlinked factor dir and version dir
  pointing outside the workspace rejected, `artifacts_dir == data_dir` and artifacts inside
  data dir rejected.
- No writes to formal `data/`, `artifacts/paper/`, `artifacts/forward/` by new code (diff
  grep for write operations: all destinations are workspace/execution/version/repro dirs).
  Production `artifacts/research/` contains no `ql_accept_842_*` directories;
  `paper.sqlite`/`forward.sqlite` mtimes are 2026-12-31 (untouched by Jan 1–2 acceptance).
- Completed-experiment immutability / version conflict / cache pollution verified by
  passing test (`:871-943`).
- `research reproduce --mode full` writes only to
  `<artifacts>/research/phase4_1/reproductions/<id>/full` (removed/recreated) and never
  overwrites baseline (`registry.py:714-796`); `prepare_full_reproduction` recomputes only
  through the approved backend and compares values to frozen artifact
  (`custom_factor_backtest.py:344-454`). Backtest engine consumes hash-verified frozen
  values and never executes factor code (`external_factors.py`, verified).
- **P2 note:** production `data/` directory transiently receives `meta.sqlite-shm/-wal`
  sidecars on WAL SQLite read (Finding 5).

### 5. P1 fixes from acceptance A/D — PASS (approval/hashes not weakened; preflight safe)

- `e508243` (test-mode reference staging + non-blocking duplicate): aux hash check was
  **strengthened** (test + reference hashes both required); no approval bypass added.
  Duplicate check remains a WARN; `custom_factor_backtest.py:94` still requires
  `validation.passed is True` and explicit `truncation_check`/`future_data_perturbation`
  PASS; only critical checks FAIL; verified in code and tests.
- `5e78ce3` (immutable-spec preflight): `lab backtest run` calls
  `ereg.preflight_register_spec` before `init_workspace`, config write or registry write
  (`backtest_tools.py:488-509`); on rejection only a FAILED experiment record is appended
  and the previous config/registry/report remain untouched (test passed). Probe on an
  existing registry DB: DB bytes hash identical before/after a rejected conflicting
  preflight (`E_SPEC_IMMUTABLE`). Minor non-blocking observation: `preflight_register_spec`
  opens the registry SQLite through `_db()` which runs `CREATE TABLE IF NOT EXISTS`
  (`registry.py:55-79`), so on a completely fresh artifacts dir preflight creates a 20 KB
  empty `engine.sqlite` schema before any write decision; on a rejected run (existing
  research) the DB already exists and is byte-unchanged. Not a data-mutation side effect on
  the protected artifacts.
- Variation override changes (`executor.py`/`expander.py`) do not touch approval/hash
  gates or execution backends; out of my security scope beyond confirming no new
  execution/write escape.

### 6. Acceptance A–D compliance audit — PASS

- Approvals: A 1, B 6 (versions 1.0.0/1.1.0/1.0.1/1.1.1/1.0.2/1.1.2), C2 3, D 2; all
  approver `coordinator-quantlab`, review files present in `/tmp`, auxiliary hashes match
  version snapshot `tests/` copies (B verified for all 6 versions).
- Execution isolation: all 157 records `trusted_subprocess` with honest isolation claim;
  4 FAILED test records (A 1, B 1, D 2 — pre-fix reference-staging and v1.0.0 test
  assertion failures) and superseded versions are disclosed in reports/JSON; no fabricated
  successes found.
- Committed acceptance md/json vs `/tmp/.../final` copies differ **only** in private-path
  redaction (`<QUANTLAB_DATA_DIR>`, `<acceptance-worktree>`): A 2, B 41, C 2, D 2 diffs,
  0 numeric/content diffs. No `/Users/`, `<user>`, or secrets in acceptance reports.
- Compliance flags: D `platform_source_modified=false`, `worktree_dirty=false`,
  `commits_made=false`; B `platform_source_or_skill_edits=false`,
  `production_artifacts_modified=false`; C `platform_edits=none`, `git_commit=none`.
  Production data/artifacts untouched at durable-byte level (see Finding 5 for the
  transient WAL sidecar nuance + `data/` dir mtime matching C's full reproduce finish).
- Honesty / negative results: quality gate FAIL (survivorship/delisting) for all four
  studies, hypothesis NOT SUPPORTED (C beta, D H4), sign reversals (A liquidity residual),
  B 60d duplicate WARN, skipped full reproductions (B 120d, C ordinary/upside, D raw) and
  skipped liquidity variants are all disclosed; superseded versions (B 1.0.0/1.1.0/1.0.1/
  1.1.1, D 1.0.0) retained; A duplicate of built-in `amihud_20` disclosed with evidence.
  One nuance (not a finding): B full-reproduction report discloses recomputed parquet
  `values_sha256 != recorded` while array diff is 0.0 and classification is IDENTICAL — the
  mismatch is stated explicitly ("matches recorded values sha256 False"), so not hidden.
- Minor observation: initial C scaffold `/tmp/ql_accept_842_C` (only template factor files,
  no versions/executions/experiments) was superseded by C2; C report says "fresh worker
  C2"/artifacts root C2 and lists deviations in §"Failures / deviations", but does not
  mention the discarded empty C scaffold explicitly. No results were lost/fabricated.
- Minor observation: `/tmp/ql_accept_842_C2` contains `execution work dirs ~1 GB` per its
  report; no `.npy` input slices remain (verified 0 across A/D workspaces; B/C similar).

### 7. Tracked docs/report secret & private-path scan

- No API keys, tokens, passwords, `sk-…`, `ghp_…` or private keys found in the new docs,
  skills, or acceptance reports.
- **P2:** 3 lines contain the local username path `<HOME>/.docker/run/docker.sock`
  (Finding 4).
- Acceptance reports contain `/tmp/ql_accept_842_*` temp artifact paths (not usernames);
  `data/` paths properly redacted to `<QUANTLAB_DATA_DIR>`. `.npy` input arrays deleted in
  all acceptance executions (0 remaining). Execution record `stdout`/`stderr` in all 157
  acceptance records contain no `/Users/` or `/private/tmp` paths (0/157).

### 8. Security test coverage vs spec

Covered by passing tests I ran/read: approval gating, invalid approver/review hash, hash
binding (code/metadata/aux), test-mode reference staging + invalidation, timeout, memory
over-limit kill, invalid output type/shape, huge stdout truncation, huge output limit,
missing/undeclared field, concurrency busy, cancellation (incl. idempotence), container
UNAVAILABLE + command-structure flags, data-boundary no-label/PIT-end, look-ahead leak,
nondeterminism/order/constant/reference mismatch, duplicate disclosure, version conflict,
completed-experiment immutability, cache pollution, workspace isolation, web GET-only +
artifact bytes unchanged, rejected immutable-spec preflight.

Gaps / missing coverage: BUSY-path input cleanup (bug in Finding 1), semantic container
command correctness (mount target vs `--code` path; test-mode flags; output dir
permissions; container RUNNING record/cancel), symlink traversal (code handles it; not
tested), `CPU_LIMIT_EXCEEDED` path, approval requirement in container mode (docs vs code
mismatch), and tmp-quota claim. Network/unmounted/read-only container tests are honestly
marked unavailable — no false test claims found.

---

## Findings

### P1-1 — `E_EXECUTION_BUSY` rejection leaks the full PIT input slice on disk (cleanup skipped; slice written before concurrency lock)

- **Location:** `src/quantlab/lab/research_execution.py:1037` (`write_input_slice` before
  lock), `:1124` (`with _ExecutionLock`), `:1135-1150` (BUSY record write + `raise` at
  `:1148-1149`), `:1214-1218` (input `.npy` cleanup only reached after a run).
- **Concrete failure scenario:** Execution A holds
  `<artifacts>/research/.execution.lock`. Execution B (e.g. a concurrent job/agent run for
  another factor or workspace) calls `execute_code`. B writes the full PIT slice into
  `execution/exec_<B>/input/` (`field__*.npy`, `eligible.npy`) and *then* tries to acquire
  the lock, fails with `E_EXECUTION_BUSY`, writes a `BUSY` record (no
  `input_artifacts_cleaned`), re-raises, and **never deletes the `.npy` arrays**. Every
  retry/attempt creates a new `exec_id` directory, so repeated rejection accumulates
  slices indefinitely.
- **Evidence:** my probe `/tmp/qr_842_b/probe_busy.py` with a held flock left
  `eligible.npy, field__amount.npy, field__daily_return.npy` (13,984 bytes synthetic) in
  `exec_probe_busy/input/` with `record.status == "BUSY"` and
  `input_artifacts_cleaned == None`. Real-panel size from acceptance A record
  `exec_20270102031623_e355e60e`: `slice_bytes = 256,190,724` (2 fields,
  2708 days × 5565 symbols) — a single busy rejection on a full 10-year panel leaves
  ~256 MB of PIT data behind; a 3-field factor leaves ~340 MB.
- **Violates:** `docs/RESEARCH_EXECUTION.md:27-28` ("input slice `.npy` arrays deleted
  after run (metadata/logs kept)") and `skills/research-execution/SKILL.md` ("input slice
  arrays are cleaned up after execution while metadata and logs remain for audit"); the
  lock exists specifically for concurrent use, so this occurs in normal operation.
- **Suggested fix:** acquire `_ExecutionLock` before `write_input_slice` (so a busy
  rejection never writes slice data), and wrap slice-write + run in `try/finally` that
  deletes `input/*.npy` (and sets `input_artifacts_cleaned=True`) on every exit path
  including `BUSY`/exceptions; add a regression assertion to
  `test_trusted_subprocess_limits_invalid_output_and_cleanup`.

### P2-1 — `tmp_mb=512` is reported as a requested limit but is not enforced or disclosed as unenforced on the trusted backend

- **Location:** `DEFAULT_FACTOR_LIMITS["tmp_mb"] = 512`
  (`src/quantlab/lab/research_execution.py:73`), included in
  `resource_limits_requested` (`:968`), record `limits_enforced` omits tmp (`:1111-1115`)
  and `limits_not_enforced` lists only filesystem/network (`:1116-1118`); `_run_monitored`
  has no tmp quota (only per-file `RLIMIT_FSIZE`, `:664`); container-only `--tmpfs`
  (`:801`, `:1091`). `docs/RESEARCH_EXECUTION.md:142` lists `tmp | 512 MiB` in the
  resource-limits table without the trusted-backend caveat (the Skill reference table is
  accurate: "temp dir under work dir otherwise").
- **Failure scenario:** an approved factor writes many files (each < ~514 MiB `RLIMIT_FSIZE`)
  into `work_dir/tmp` (its `TMPDIR`); nothing enforces the 512 MiB tmp allowance, the record
  still reports `tmp_mb: 512` under `resource_limits_requested` with no
  "not enforced" entry, and the audit record implies a quota that did not exist.
- **Evidence:** real acceptance record `exec_20270102031623_e355e60e` has
  `resource_limits_requested.tmp_mb = 512`, `limits_enforced` = wall/CPU/FSIZE/RSS/lock/env/
  pgid, `limits_not_enforced = ["filesystem_isolation","network_isolation"]`.
- **Fix:** add `tmp_quota_not_enforced` to trusted `limits_not_enforced` (and note
  container-only tmpfs in the doc table), or enforce a directory size guard.

### P2-2 — `IsolatedContainerBackend` command builder has latent functional/security-hardening defects (unverified path)

- **Location:** `src/quantlab/lab/research_execution.py:777-816` (`_container_command`),
  `:1087-1094` (ad-hoc container test-mode command), `:1132` (`record_path=None` for
  container), `:1176-1223` (record only written at completion), `:1296-1348`
  (`execution_status`/`cancel_execution` need an on-disk record).
- **Occurrences and failure scenarios when an operator enables Docker/Podman per
  `docs/RESEARCH_ISOLATION.md:81-92`:**
  1. Code mount is a **file** mounted at `/code` (`-v <host>/work/factor.py:/code:ro`)
     while runner args pass `--code /code/factor.py` (`:807-808`). My probe output:
     `-v /tmp/private/work/factor.py:/code:ro ... --code /code/factor.py`. Inside the
     container `/code` is a file (or an unmountable path), so `factor`/`reference` mode
     fails before user code runs (fail-closed, but backend is unusable).
  2. Container `mode=test` command (`:1089-1094`) is built ad hoc and omits `--cap-drop
     ALL` and `--security-opt no-new-privileges` present in the factor-mode builder — a
     weaker hardening profile than the documented command.
  3. No `RUNNING` record is written for container runs (`record_path` passed as `None`),
     so `quantlab research execution status/cancel --run-id` returns
     `E_EXECUTION_NOT_FOUND` and a running container execution cannot be cancelled through
     the CLI.
  4. `-v <output_dir>:/output:rw` relies on the non-root container user `65534:65534` being
     able to write a host directory created by the platform user (default mode 0755);
     permission mapping is untested (may fail writing `result.npz`).
- **Impact today:** container backend is honestly `UNAVAILABLE` on this host and never
  silently substituted, so no false sandbox claim or active exploit exists; docs explicitly
  say the builder is only structurally tested and container execution is not verified
  (`docs/RESEARCH_ISOLATION.md:71-79`). The unit test
  `test_container_backend_unavailability_and_structure` (`:630-648`) checks flag substrings
  and therefore misses the mount/`--code` inconsistency.
- **Fix:** mount the code as a directory (e.g. `-v <work_dir>:/code:ro --code
  /code/<name>`) or pass `--code /code` to match the file mount; reuse one hardened builder
  for test mode including `--cap-drop ALL`/`no-new-privileges`; write the RUNNING record
  for container runs and poll `container` state/kill for cancel; ensure the output host dir
  is writable by the container uid (e.g. 0777/uid mapping); add a semantic test of the
  generated argument list.

### P2-3 — Container runs are documented as not requiring approval, but code always requires approval

- **Location:** `docs/RESEARCH_EXECUTION.md:103-104` ("When the container backend is
  available, approvals are not needed for container runs; the trusted-subprocess path still
  requires them"), `docs/PHASE8_4_2_DESIGN.md:108`, `docs/CUSTOM_FACTOR_SDK.md:11`,
  `skills/custom-factor-development/SKILL.md:30`, `src/quantlab/lab/cli_custom.py:604-605`.
  Code: `execute_code` calls `find_approval` and returns `APPROVAL_REQUIRED` **before**
  `select_backend` (`research_execution.py:925-992`, `:994-995`), unconditionally for all
  backends.
- **Failure scenario:** operator follows `docs/RESEARCH_ISOLATION.md` to enable Docker +
  sandbox image, expects unreviewed Agent code to run in the verified container as
  documented, but every run still fails with `APPROVAL_REQUIRED`; or a reviewer relies on
  the doc statement and believes container mode is an approval-free untrusted path when
  the implemented behavior is stricter. Current behavior is fail-closed, so no isolation
  bypass exists.
- **Fix:** decide the intended policy; either implement "verified container backend bypasses
  approval" (with `select_backend` before the approval check and explicit record fields) or
  correct all five docs/CLI strings to say approval is always required for Python code in
  this phase.

### P2-4 — Local username/private path in tracked docs

- **Location:** `docs/RESEARCH_ISOLATION.md:13-14` and `docs/PHASE8_4_2_RESULTS.md:22`
  contain `<HOME>/.docker/run/docker.sock` (and `ls ~/.docker/run/docker.sock` is
  fine). This violates the repository's prior doc-hygiene rule (`docs/PHASE8_REVIEW.md:56`
  P2-11; `docs/PHASE8_3_2_REVIEW.md:143` D N1) and this phase's task that committed
  docs/reports contain no private paths/usernames. Acceptance reports were properly
  redacted (`<QUANTLAB_DATA_DIR>`, `<acceptance-worktree>`), `0` username occurrences.
- **Fix:** replace with `~/.docker/run/docker.sock` or `$HOME/.docker/run/docker.sock` in the
  probe table and paraphrase the error text (`failed to connect to the docker API at
  ~/.docker/run/docker.sock`).

### P2-5 — Production warehouse metadata is opened read-write (WAL sidecars) on pure reads; `data/` directory mtime matches acceptance C full reproduction

- **Location:** `src/quantlab/storage/metadata.py:176-189` (`_connect` opens
  `sqlite3.connect(path)` read-write and commits), `:284-295` (`list_dataset_files`);
  `src/quantlab/research/panel.py:537` (`store.current_data_version()` on every
  `load_research_panel` call used by custom-factor validate/run/reproduce and backtests);
  `src/quantlab/lab/factor_tools.py:130-147` (`_load_panel` → `load_research_panel`).
- **Evidence:** production `data/meta.sqlite` is WAL-mode (header bytes 18/19 = 2,2; main
  file mtime `Jan 1 22:10:26` CST, i.e. 14:10:26Z on Jan 1). Production `data/` directory
  mtime is `Jan 2 05:26:19` CST = **`2027-01-01T21:26:19Z`, the exact second acceptance C's
  primary full reproduction finished** (`docs/research/phase8_4_2/acceptance_C_beta.md:301`,
  `finished_utc=2027-01-01T21:26:19Z`). Minimal reproduction in `/tmp/qr_842_b/` confirms a
  single `sqlite3.connect` + `SELECT` + `commit` + `close` on a clean WAL-mode DB changes
  the containing directory's mtime by creating/removing transient `-shm`/`-wal` sidecars.
  No durable data changed (`meta.sqlite` and `quantlab.duckdb` mtimes pre-date acceptance;
  `paper.sqlite`/`forward.sqlite` mtimes Dec 31 unchanged; no `-wal`/`-shm` left behind).
- **Assessment:** the acceptance statements "production data read-only / untouched" are
  true for durable bytes and existing files; strictly, the read path momentarily creates
  SQLite sidecar files in `data/`. This is **pre-existing platform behavior** (Phase 8.4.1
  "non-initializing store access" does not mean `mode=ro`), reused by 8.4.2, not introduced
  here. Attribution of the directory mtime to acceptance C is strong circumstantial
  correlation (same second), not a durable write.
- **Fix (optional hardening):** open metadata read paths with a SQLite `mode=ro` URI (+
  `immutable=1` where safe, as the Web read-only layer already does) or `PRAGMA
  query_only=ON` so pure reads never create sidecars in the warehouse directory; note this
  in `docs/AGENT_RESEARCH_GUIDE.md` §4 if left as-is.

### P2-6 — Self-approval is not technically prevented; approval is a procedural control

- **Location:** `src/quantlab/lab/research_execution.py:184-285` (`record_approval` only
  checks non-empty `approver` string and non-empty `review_hash`/`review_file`) and
  `src/quantlab/lab/cli_custom.py:590-618` (`--approver` is any user-supplied string).
- **Failure scenario:** an authoring Agent with CLI/shell access can run
  `quantlab research execution approve --approver agent-self --review-hash anything`
  for its own factor and then execute it, despite `docs/RESEARCH_EXECUTION.md:102` ("The
  authoring Agent must not self-approve; a reviewer/coordinator records approval"). The
  in-app assistant registry does not expose approve (`src/quantlab/assistant/tools.py` has
  no such tool), and the acceptance evidence shows genuine coordinator approvals (separate
  `coordinator-quantlab` approver with review files; verified hashes/auxiliary hashes per
  record), so this is a process/trust-model limitation rather than an observed failure.
- **Fix (optional):** document explicitly that approval is a human/coordinator procedural
  gate, not cryptographically enforced; optionally require `--review-file` existence or a
  coordinator token/hash confirmation for approval.

### P2-7 — Workspace `tests/reference.py` / `tests/test_factor.py` can diverge from the registered version's immutable `tests/` snapshot; approval binds workspace files only

- **Location:** `src/quantlab/lab/custom_factor.py:693-700` snapshots `tests/*` into
  `versions/<ver>/tests/` at registration; `working_matches_version` (`:556-576`) checks
  only `metadata.yaml` + `factor.py`; execution/approval hash the **workspace** files
  (`research_execution.py:170-181`, `:892-933`); `find_approval` has no link to the
  version snapshot tests.
- **Failure scenario:** author registers v1.0.0 with reviewed tests; reviewer reviews
  `versions/1.0.0/tests/test_factor.py`; author then edits workspace `tests/test_factor.py`
  before `record_approval` runs. Approval records the new workspace hash (so execution is
  hash-bound and auditable), but the executed test file differs from the immutable version
  snapshot the reviewer inspected, with no warning/error. Conversely, editing workspace
  tests after approval is correctly rejected (verified), so this is an audit-consistency gap
  at approval-creation time, not an approval bypass.
- **Fix:** in `record_approval` (or `working_matches_version`), compare workspace
  `tests/test_factor.py` / `tests/reference.py` against `versions/<ver>/tests/` snapshots
  (or hash version snapshots and require the reviewer to approve snapshot hashes, staging
  snapshots at execution), and report a mismatch as `E_FACTOR_CONTENT_MISMATCH`.
- **Note:** in acceptance B, all six approval `auxiliary_hashes` match the corresponding
  version snapshot `tests/` hashes exactly, so no acceptance defect occurred.

---

## Non-findings / verified-clean items worth recording

- No P0 findings; no approval bypass/auto-approval flag/env; no silent container→trusted
  fallback; no fabricated sandbox claim; no label/forward-return field reachable by factor
  code; no writes to formal `data/`/paper/forward durable bytes, other workspaces or
  completed experiments in platform code/tests/acceptance.
- Static scan is advisory in code, validation output, docs and skills.
- Preflight rejection does not mutate existing registry DB bytes, working config, reports
  or study artifacts (verified by probe + test); only a fresh-DB schema creation is a minor
  non-blocking side effect when no registry exists.
- Acceptance committed evidence matches `/tmp` final artifacts modulo path redaction, and
  committed acceptance reports honestly disclose negative results, NOT SUPPORTED
  hypotheses, superseded versions, skipped reproductions and quality-gate FAIL.
- Minor test-suite doc note: `docs/PHASE8_4_2_RESULTS.md` §3 table lists both a
  12-passed and 13-passed row for `tests/unit/test_phase8_4_2_custom_factors.py` (pre/post
  P1-fix counts; current file has 13 tests, all passing in my targeted run).
