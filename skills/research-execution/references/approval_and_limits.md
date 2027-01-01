# Approval, isolation and resource limits — details

## Approval record (stored under `<artifacts>/research/execution_approvals.json`)

```json
{
  "approval_id": "apr_...",
  "research_id": "...", "factor_id": "...", "factor_version": "1.0.0",
  "code_hash": "<sha256 of version snapshot factor.py / expression hash>",
  "metadata_hash": "<sha256 of execution-relevant metadata>",
  "content_hash": "<combined>",
  "auxiliary_hashes": {"tests/reference.py": "...", "tests/test_factor.py": "..."},
  "approver": "<explicit reviewer name>",
  "review_hash": "<sha256 of reviewed diff/artifact>",
  "review_file": "<optional path>",
  "notes": "...",
  "scope": "TRUSTED_SUBPROCESS_REVIEWED_CODE",
  "backend_allowed": ["trusted_subprocess"],
  "approved_at": "...",
  "isolation_claim": "REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX",
  "warning": "Reviewed trusted local subprocess: NOT an OS sandbox..."
}
```

- Approval is rejected (`E_APPROVAL_INVALID`) without a non-empty `--approver` and an
  explicit `--review-hash` or `--review-file`.
- Approval lookup requires exact `code_hash`, `metadata_hash`, and auxiliary file hashes
  for any auxiliary code executed (`tests/test_factor.py`, `tests/reference.py`).
- No auto-approval exists; Agent-generated code is never approved automatically.

## Backend selection

| `--backend` | Behaviour |
|---|---|
| `auto` (default) | use isolated container if live-verified available; otherwise approved trusted subprocess |
| `trusted_subprocess` | approved reviewed code only; records `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX` |
| `isolated_container` | if runtime/image unavailable → status `UNAVAILABLE`, nothing executed, install instructions returned (never silent fallback) |

## Container backend hardening (when a runtime is verified)

`docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges
--user 65534:65534 --cpus 4 --memory 8192m --pids-limit 256 --tmpfs /tmp:rw,noexec,nosuid,size=512m
-v <input>:/input:ro -v <output>:/output:rw -v <code>:/code:ro <image> python -s -m quantlab.lab.custom_factor_runner ...`

No HOME, Docker socket or SSH/cloud credentials are mounted. The sandbox image
(`QUANTLAB_CONTAINER_IMAGE`, default `quantlab-research-sandbox:latest`) must exist and
contain Python 3.11 + numpy/polars/quantlab; `backends --json` verifies the image live.

## Resource limit enforcement matrix

| Control | Trusted subprocess | Isolated container |
|---|---|---|
| Wall timeout + process-group kill | enforced | enforced |
| CPU time rlimit | enforced (`RLIMIT_CPU`) | container cpus |
| Memory limit | approximate RSS polling kill (0.2 s) | container `--memory` (hard) |
| Output/log size | `RLIMIT_FSIZE` + runner check | `--read-only` + output mount |
| Concurrency 1 | cross-process `flock` | same lock |
| Filesystem isolation | **not enforced** | read-only mounts, no host HOME |
| Network isolation | **not enforced** | `--network none` |
| Environment hygiene | sanitized minimal env | container env |

## Failure statuses

| Status | Cause |
|---|---|
| `APPROVAL_REQUIRED` | no approval matches exact content/aux hashes (nothing executed) |
| `UNAVAILABLE` | requested container backend not verified available (nothing executed) |
| `TIMEOUT` | wall timeout exceeded; process group killed |
| `MEMORY_LIMIT_EXCEEDED` | RSS poll exceeded memory limit; killed |
| `OUTPUT_LIMIT_EXCEEDED` | output/log size rlimit or runner output check |
| `CPU_LIMIT_EXCEEDED` | `RLIMIT_CPU` reached |
| `CANCELLED` | cancel flag + process-group termination |
| `FAILED` | non-zero exit / invalid output / runtime error (see `error`, `stderr`) |
| `BUSY` | another heavy execution holds the lock (`E_EXECUTION_BUSY`) |
