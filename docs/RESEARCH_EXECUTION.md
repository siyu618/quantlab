# Controlled Research Execution Backend (Phase 8.4.2)

`src/quantlab/lab/research_execution.py` implements a replaceable **Research Execution
Backend** contract for executing Agent/user research code. It never claims an isolation
capability that is not verified live.

## Backends

### `TrustedSubprocessBackend` — reviewed/approved code only

- Isolation claim: `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`.
- **NOT an OS sandbox.** The data boundary is API-level (the runner receives only a bounded
  PIT slice), but an approved local process could still read other readable paths or open
  network sockets. This is disclosed in every approval, execution record, docs, CLI output
  and Skill.
- Enforced controls:
  - explicit content-hash approval (see below); no auto-approval, no bypass flag/env var;
  - wall timeout with process-group kill (`SIGTERM` then `SIGKILL`);
  - `RLIMIT_CPU` (timeout + 5 s soft, +2 s hard);
  - `RLIMIT_FSIZE` (output + log allowance) → `OUTPUT_LIMIT_EXCEEDED`;
  - approximate memory limit via RSS polling every 0.2 s (`ps -o rss=`) and kill →
    `MEMORY_LIMIT_EXCEEDED` (not a cgroup/RLIMIT_AS hard cap on macOS);
  - cross-process single-task lock (`<artifacts>/research/.execution.lock`, concurrency=1)
    → `E_EXECUTION_BUSY`;
  - sanitized minimal environment (no inherited secrets; `HOME`/`TMPDIR` redirected to the
    execution work dir; `PYTHONHASHSEED=0`; BLAS/OMP threads pinned to 1; no locale override);
  - process-group cleanup on abnormal exit; input slice `.npy` arrays deleted after run
    (metadata/logs kept);
  - stdout/stderr capped (default 64 KB each) and sanitized in the record.
- Not enforced (listed in every record's `limits_not_enforced`): filesystem isolation,
  network isolation, hard CPU quota, hard multi-process restriction, and
  `tmp_quota_not_enforced` (`tmp_mb=512` is reported in `resource_limits_requested` but is a
  container tmpfs limit only; the trusted backend has no directory quota for `work_dir/tmp`).

### `IsolatedContainerBackend` — untrusted Agent code (interface implemented; runtime live-probed)

- Intended for untrusted Agent-generated Python via Docker or Podman.
- Availability requires a live reachable runtime **and** a sandbox image
  (`QUANTLAB_CONTAINER_IMAGE`, default `quantlab-research-sandbox:latest`). When either is
  missing the backend reports `available: false`, `isolation_claim: UNAVAILABLE`, the exact
  probe evidence and install/enable instructions. Explicit approval is required for Python
  code on **every** backend in this phase: approval is checked before backend selection, so
  an unapproved `--backend isolated_container` request returns `APPROVAL_REQUIRED`; once an
  approval exists, requesting the unavailable container backend returns status `UNAVAILABLE`
  and executes nothing — it never silently falls back to the trusted backend.
- Command hardening (`_container_command` / `_container_test_command`, unit-tested
  structurally; real execution not verified on this host): `--name quantlab_research_<exec>
  --network none --read-only --cap-drop ALL --security-opt no-new-privileges
  --user 65534:65534 --cpus <n> --memory <mb>m --pids-limit 256 --tmpfs
  /tmp:rw,noexec,nosuid,size=<tmp>m -v <input>:/input:ro -v <output>:/output:rw
  -v <work_dir>:/code:ro <image> python -s -m quantlab.lab.custom_factor_runner --code
  /code/<file> ...` (test mode uses the same base hardening plus `-v <work_dir>:/work:ro
  -e PYTHONPATH=/work:/opt/quantlab/src` and pytest). Host/container paths agree
  (`/code/<file>` inside the read-only `/code` directory mount); the platform chmods the
  output directory 0777 and input/work read-only mounts readable for uid 65534; a RUNNING
  `record.json` stores `container_name` and the detected `container_runtime`/`runtime` so
  `status`/`cancel` work for container runs; cancel uses the stored runtime, then the env
  override, then the live probe result (never hardcoded docker) and falls back to
  process-group kill. No HOME, Docker socket, SSH agent or cloud credentials are mounted.
  `docker/Dockerfile.research` is shipped (not prebuilt/live-verified) and `.dockerignore`
  excludes `data/`, `artifacts/`, `.venv/`, `.git/`, `web/node_modules` and local secrets;
  the Dockerfile copies only `pyproject.toml` + `src/quantlab` explicitly and installs
  `numpy polars pyyaml pytest` (lazy `quantlab.lab` exports mean duckdb/pyarrow/web
  packages are not imported by the runner/test path). Container execution remains
  unverified on this host.
- **Host status (2027-01-01)**: `UNAVAILABLE` (Docker CLI 29.9.1 installed but daemon socket
  absent; Podman 5.0.1 installed with no machine running; no Lima/Colima/OrbStack; QEMU binary
  present with no VM images). See `docs/RESEARCH_ISOLATION.md` for exact evidence.

## Backend selection (`--backend`)

| Value | Behaviour |
|---|---|
| `auto` (default) | isolated container if live-verified available; otherwise trusted subprocess (approval still required) |
| `trusted_subprocess` | reviewed/approved code only; honest isolation claim |
| `isolated_container` | verified container or status `UNAVAILABLE` + instructions |

## Explicit approval workflow

Python custom factor code (`factor.py`), its workspace tests (`tests/test_factor.py`) and
independent reference (`tests/reference.py`) are agent/user code and therefore require
explicit recorded approval on **every** backend in this phase (expression factors use the
safe in-process engine and need no approval; the optional reference of an expression factor
is executed only when approved).

```bash
uv run quantlab factor register --research-id <rid> --factor-id <fid> --json
uv run quantlab research execution approve \
  --research-id <rid> --factor-id <fid> --version <ver> \
  --approver <reviewer-name> --review-hash <sha256-of-reviewed-diff> \
  [--review-file review.md] [--notes "<scope>"] --json
```

Approval record (`<artifacts>/research/execution_approvals.json`, append-only):

```json
{
  "approval_id": "apr_...", "research_id": "...", "factor_id": "...", "factor_version": "1.0.0",
  "code_hash": "<sha256 snaphot factor.py / expression hash>",
  "metadata_hash": "<sha256 execution-relevant metadata>",
  "content_hash": "...", "auxiliary_hashes": {"tests/reference.py": "...", "tests/test_factor.py": "..."},
  "approver": "<explicit name>", "review_hash": "<sha256>", "review_file": null, "notes": "...",
  "scope": "TRUSTED_SUBPROCESS_REVIEWED_CODE", "backend_allowed": ["trusted_subprocess"],
  "approved_at": "...", "isolation_claim": "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX",
  "warning": "Reviewed trusted local subprocess: NOT an OS sandbox..."
}
```

Rules enforced in code:

- `--approver` must be non-empty and `--review-hash` or `--review-file` is mandatory
  (`E_APPROVAL_INVALID` otherwise). No auto-approval exists.
- Approval is a **procedural/human review gate, not a cryptographic identity control**: the
  CLI records whatever approver string and review hash the caller supplies. A shell-capable
  agent can technically invoke `approve` itself; the policy that the authoring agent must
  not self-approve is enforced by process (reviewer/coordinator runs it), not by
  cryptography. The in-app assistant tool registry does not expose `approve`.
- `factor test` stages the workspace test file, the factor snapshot and the workspace
  `reference.py` (when present) read-only; all staged auxiliary hashes must be covered by the
  approval record. Workspace `tests/test_factor.py` / `tests/reference.py` are optional and
  bound to the immutable version snapshot (`versions/<ver>/tests/`) when present: absent
  optional files are not a mismatch; a present-but-changed/extra file is rejected with
  `E_FACTOR_CONTENT_MISMATCH` consistently by `record_approval`, `execute_code`,
  `factor test`, `factor validate` (ephemeral `CONTENT_MISMATCH`, no persisted FAIL) and
  surfaced by `factor inspect` (`auxiliary_snapshot_mismatches`). Restore the snapshot with
  `factor restore --version <ver>` (or remove extra workspace files / register a new
  version).
- Approval matches exact `research_id`, `factor_id`, `factor_version`, `code_hash`,
  `metadata_hash`; auxiliary file hashes must match the approval's recorded hashes.
- Editing `factor.py`, `metadata.yaml`, `direction`/`source_type`/`source_reference`/
  `author_type`, test or reference files invalidates the approval (new version + re-approval
  required). Registered snapshots are immutable.
- Approval is required for Python code on every backend (fail-closed); `auto_approval` is
  `false` for both `trusted_subprocess` and `isolated_container`.

## Execution record

Every execution writes `<artifacts>/research/<rid>/execution/<exec_id>/record.json`
(schema `quantlab.execution_record.v1`) plus `input/meta.json`, `work/{stdout,stderr}.log`,
`output/{result.npz,stats.json,error.json}`. Fields include:

- `execution_id`, `kind` (`factor_test`, `factor_test_smoke`, `factor_validation_*`,
  `factor_run`, `factor_reproduce`, …), `mode` (`factor`/`reference`/`test`),
  `research_id`, `factor_id`, `factor_version`, `code_hash`, `metadata_hash`,
  `auxiliary_file`/`auxiliary_hash`, `data_version`;
- `backend`, `isolation_claim`, `available`, `requested_backend`, `approved`, `approval`
  (`approval_id`, `approver`, `review_hash`, `scope`, `isolation_claim`), `reason`;
- `resource_limits_requested` (profile, cpu_cores, memory_mb, timeout_seconds,
  max_output_bytes, stdout/stderr limits, tmp_mb, concurrency=1, threads=1),
  `limits_enforced`, `limits_not_enforced`;
- `resource_limits_observed`: wall_seconds, cpu_time_s (runner `getrusage`), peak_memory_mb
  (runner + RSS poll), exit_code, stdout/stderr bytes, output_bytes, cpu_time_source;
- `stdout`/`stderr` (sanitized/truncated + `*_truncated` flags), `error`/`error_code`,
  `output_artifacts`, `values_path`, `result_stats`, `warnings`, `input_slice` summary
  (`labels_included: false`), `pid`/`pgid` while running, `killed_for_*` flags.

Statuses: `RUNNING`, `SUCCEEDED`, `FAILED`, `TIMEOUT`, `MEMORY_LIMIT_EXCEEDED`,
`OUTPUT_LIMIT_EXCEEDED`, `CPU_LIMIT_EXCEEDED`, `CANCELLED`, `APPROVAL_REQUIRED`,
`UNAVAILABLE`, `BUSY`, `LAUNCH_FAILED`.

Cleanup: the execution lock is acquired **before** writing the PIT input slice, and
`input/*.npy` arrays are deleted on every exit path (success, failure, timeout, cancel and
`E_EXECUTION_BUSY`); a busy rejection writes no slice data (`input_slice: null`,
`input_artifacts_cleaned: true`).

## Resource limits

Default factor-compute profile (`DEFAULT_FACTOR_LIMITS`):

| Setting | Default |
|---|---|
| CPU cores | 4 (threads pinned via env; no hard quota on trusted backend) |
| Memory | 8192 MB (RSS poll kill approximate on trusted; container `--memory` hard) |
| Timeout | 900 s (15 min) |
| Max output file | 512 MiB (`RLIMIT_FSIZE` + runner size check) |
| stdout / stderr | 64 KiB each (truncated in record) |
| tmp | 512 MiB requested — **not enforced** on trusted backend (`tmp_quota_not_enforced`; container tmpfs only) |
| Concurrency | 1 (cross-process lock) |

The **full backtest engine is not routed through the 8 GiB factor profile**: baseline
full-market backtest peak RSS is ~8297 MB (Phase 8.4.1). `research execution backends
--json` reports `backtest_engine_limits` (`DEFAULT_BACKTEST_LIMITS`: 32768 MB, 6 h, 8 CPU
reference) and the engine continues to run in the platform process/job worker. CLI
overrides on factor commands: `--timeout`, `--memory-mb`, `--cpu-cores`,
`--max-output-bytes`.

## CLI

```bash
uv run quantlab research execution backends [--refresh] --json
uv run quantlab research execution approve --research-id <rid> --factor-id <fid> --version <ver> \
  --approver <name> --review-hash <hash> [--review-file path] [--notes ...] --json
uv run quantlab research execution list [--research-id <rid>] [--limit 50] --json
uv run quantlab research execution status [--run-id <exec_id>] [--research-id <rid>] --json
uv run quantlab research execution cancel --run-id <exec_id> [--research-id <rid>] --json
```

Cancellation writes `cancel.flag` in the execution directory and sends `SIGTERM` (then
`SIGKILL`) to the process group; the monitor records `CANCELLED` even if the process exits
on the signal before the next poll. Cancelling a terminal execution is a no-op.

## Backtest reproduction and code execution boundary

`lab backtest run --custom-factor` never executes factor code: it hash-verifies the frozen
values artifact produced by an approved `factor run` and hands it to the existing Spec V2
portfolio engine (see `docs/CUSTOM_FACTOR_SDK.md`). Only study `research reproduce --mode
full` (or `factor reproduce`) invokes the controlled execution backend again to recompute
the approved factor code and verify the frozen values before re-running the engine. Removing
the approval record causes full reproduction to fail honestly (`APPROVAL_REQUIRED` in
`external_factor_reproduction`) rather than silently reusing or skipping the recomputation.

## Data boundary

- `ResearchDataProvider` (`lab/research_data.py`) loads the shared PIT panel once, computes
  PIT eligibility and extracts **only** the declared `required_fields` into dense
  `[n_days, n_syms]` arrays ending exactly at the requested `end` date. The label buffer
  used for forward-return evaluation is never included; `meta.json` records
  `labels_included: false`.
- Factor computation runs in the backend subprocess/container (`custom_factor_runner.py`);
  forward-return labels and IC/quantile analytics run separately in the platform process
  (`factor_tools.evaluate_dense_on_panel`).
- Trusted-subprocess boundary is API-level, not OS-enforced; a verified container backend
  mounts only the read-only slice.

## Tests

`tests/unit/test_phase8_4_2_custom_factors.py` covers approval gating/hash binding,
timeout, memory over-limit kill, invalid output, huge output, stdout truncation, missing
fields, concurrency busy, cancellation, container unavailability/command structure,
3-way look-ahead detection, determinism/permutation/reference failures, data-boundary
no-label checks, cache pollution and immutability. `tests/integration/test_phase8_4_2_cli.py`
covers the CLI envelopes and full synthetic workflow.
