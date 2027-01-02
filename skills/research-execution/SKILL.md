---
name: research-execution
description: Understand and control how QuantLab executes Agent/user-generated research code. Use when checking execution backend availability, recording explicit review approval for Python factor code, inspecting run status/resource usage, or cancelling a running research execution. Covers trusted-subprocess vs isolated-container reality and honest isolation limits.
---
# Research execution control (backends, approval, limits, status)

QuantLab executes user/Agent Python only through a **Research Execution Backend**. Two
replaceable backends exist; the platform reports their real, live-verified status — it
never claims an OS sandbox that is not actually working.

## Step 0 — check the actual isolation available

```bash
uv run quantlab research execution backends --json
```

Read the honest result:

- `trusted_subprocess`: available; runs **only explicitly approved code**; this is
  **NOT an OS sandbox**. It enforces wall timeout, `RLIMIT_CPU`, `RLIMIT_FSIZE`,
  approximate RSS polling kill, single-task concurrency lock and a sanitized environment.
  Filesystem and network access are **not** OS-enforced (the PIT data boundary is API-level:
  code receives only a bounded slice with declared fields and no labels). It is labelled
  `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`.
- `isolated_container`: intended for untrusted Agent-generated Python through Docker or
  Podman (no network, read-only input/code mounts, writable output only, non-root user,
  CPU/memory/pids limits, tmpfs). It is reported `UNAVAILABLE` with the exact install/enable
  instructions when no working runtime/sandbox image is verified. Explicit approval is
  required for Python code on **every** backend in this phase: an unapproved container
  request returns `APPROVAL_REQUIRED`; once approved, requesting the unavailable container
  returns `UNAVAILABLE`/`E_BACKEND_UNAVAILABLE`; it never silently falls back to the
  trusted backend.

When the container backend is UNAVAILABLE, arbitrary untrusted code execution is
unavailable; only explicitly reviewed/approved trusted code may run. Installing/starting
container runtimes is an operator decision (the platform never launches GUI apps or
installs system services automatically).

## Explicit approval workflow (no bypass, no auto-approval)

Python custom factor code (and its `tests/test_factor.py`, `tests/reference.py`) must be
reviewed by a coordinator/reviewer and approved by exact content hashes:

```bash
# 1. author registers the version snapshot
uv run quantlab factor register --research-id <rid> --factor-id <fid> --json

# 2. reviewer records explicit approval (approver + review hash/sha256 of reviewed diff)
uv run quantlab research execution approve \
  --research-id <rid> --factor-id <fid> --version <ver> \
  --approver <reviewer-name> --review-hash <sha256-of-reviewed-diff> \
  [--review-file review.md] --notes "<scope>" --json

# 3. execute approved code
uv run quantlab factor test --research-id <rid> --factor-id <fid> --json
uv run quantlab factor validate --research-id <rid> --factor-id <fid> --start <s> --end <e> --json
uv run quantlab factor run --research-id <rid> --factor-id <fid> --start <s> --end <e> --json
```

Rules:

- Approval is bound to `code_hash` + `metadata_hash` + auxiliary file hashes. Any change
  to `factor.py`, `metadata.yaml` (including `direction`/`source_type`/`source_reference`/
  `author_type`), `tests/test_factor.py` or `tests/reference.py` invalidates it →
  re-register a new version and re-approve. Workspace `tests/test_factor.py` /
  `tests/reference.py` are optional: deleting them is not a mismatch; a present file that
  differs from the registered snapshot (`versions/<ver>/tests/`) or an extra file fails
  with `E_FACTOR_CONTENT_MISMATCH` consistently at approve/test/validate/run (validate
  returns ephemeral `CONTENT_MISMATCH`, no persisted FAIL) and is shown by `factor
  inspect`; `factor restore --version <ver>` restores the snapshot.
- The authoring agent must never self-approve; the reviewer/coordinator does it explicitly.
  Approval is a **procedural** review gate (a recorded approver string + review hash), not
  a cryptographic identity control.
- Approval is required on every backend (fail-closed; container included). There is no
  bypass flag, environment variable or "trust me" switch.
- Declarative `EXPRESSION` factors run in the safe expression engine with no Python eval and
  need **no approval**.

## Resource limits

Default factor-compute profile (`factor_limits()`):

| Limit | Default | Enforcement (trusted subprocess) |
|---|---|---|
| CPU cores | 4 | threads limited via env (`OMP/OPENBLAS/MKL/NUMEXPR=1`), no hard quota |
| Memory | 8192 MB | RSS polled every 0.2 s and killed when exceeded (approximate, not cgroup) |
| Timeout | 900 s | wall-clock kill of the process group + `RLIMIT_CPU` |
| Output file | 512 MB | `RLIMIT_FSIZE` + runner size check (`E_OUTPUT_TOO_LARGE`) |
| stdout/stderr | 64 KB each | truncated in execution record (bytes counted) |
| tmp | 512 MB | **not enforced** on trusted backend (`tmp_quota_not_enforced` in `limits_not_enforced`); container tmpfs only |
| Concurrency | 1 | cross-process lock `.execution.lock` → `E_EXECUTION_BUSY` |

Full backtest engine runs are **not** routed through the 8 GiB factor profile (observed
full-market baseline peak RSS ≈ 8297 MB); `backends --json` reports the separate
`backtest_engine_limits` (32 GiB / 6 h reference profile).

CLI overrides: `--timeout SECONDS`, `--memory-mb MB`, `--cpu-cores N`,
`--max-output-bytes BYTES`, `--backend auto|trusted_subprocess|isolated_container`.

## Execution records, status and cancellation

```bash
uv run quantlab research execution list --research-id <rid> --json
uv run quantlab research execution status --run-id <exec_id> --json
uv run quantlab research execution cancel --run-id <exec_id> --json
```

Each record includes: backend, availability, `isolation_claim`, approval summary,
requested/enforced/not-enforced limits, observed wall time, CPU time, peak memory, exit
code, stdout/stderr (sanitized/truncated), output artifacts, warnings and failure reason.
Abnormal exits/timeouts/cancellations kill the process group; the execution lock is
acquired BEFORE writing the PIT input slice and input slice arrays are cleaned up on every
exit path (including `E_EXECUTION_BUSY`) while metadata and logs remain for audit.
Container runs write a RUNNING record (status/cancel supported).

Statuses: `SUCCEEDED`, `FAILED`, `TIMEOUT`, `MEMORY_LIMIT_EXCEEDED`,
`OUTPUT_LIMIT_EXCEEDED`, `CPU_LIMIT_EXCEEDED`, `CANCELLED`, `APPROVAL_REQUIRED`,
`UNAVAILABLE`, `BUSY`.

## Honest limits (state these when reporting)

- Trusted subprocess is **not** a security sandbox: an approved local process could read
  other readable paths or open sockets. Approval means "reviewed code", not "sandboxed".
- Container backend capabilities (unmounted read-only data, blocked network, non-root,
  pids/cpu/memory) are only available when `research execution backends --json` reports
  `isolated_container.available=true` from a live probe.
- Factor computation receives only a bounded PIT slice (declared fields, up to the
  requested end date, no forward-return labels).

References: `references/approval_and_limits.md`. Factor workflow:
`skills/custom-factor-development/SKILL.md`. Validation: `skills/factor-validation/SKILL.md`.
