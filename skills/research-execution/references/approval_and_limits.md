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
- Approval is required for Python code on **every** backend (fail-closed; `auto_approval=false`
  for both trusted_subprocess and isolated_container). It is a procedural review gate, not
  a cryptographic identity control.
- Workspace `tests/test_factor.py` / `tests/reference.py` are optional and must match the
  registered version snapshot (`versions/<ver>/tests/`) when present; absent optional files
  are not a mismatch, while changed/extra files fail with `E_FACTOR_CONTENT_MISMATCH`
  consistently from approve/test/validate/run (`factor validate` returns ephemeral
  `CONTENT_MISMATCH`, no persisted FAIL; `factor inspect` lists
  `auxiliary_snapshot_mismatches`; `factor restore --version <ver>` restores).
- Approval lookup requires exact `code_hash`, `metadata_hash`, and auxiliary file hashes
  for any auxiliary code executed (`tests/test_factor.py`, `tests/reference.py`).
- No auto-approval exists; Agent-generated code is never approved automatically.

## Backend selection

| `--backend` | Behaviour |
|---|---|
| `auto` (default) | use isolated container if live-verified available; otherwise approved trusted subprocess |
| `trusted_subprocess` | approved reviewed code only; records `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX` |
| `isolated_container` | unapproved → `APPROVAL_REQUIRED` (approval checked first); approved but runtime/image unavailable → status `UNAVAILABLE`, nothing executed, install instructions returned (never silent fallback) |

## Container backend hardening (when a runtime is verified)

`docker run --rm --name quantlab_research_<exec> --network none --read-only --cap-drop ALL
--security-opt no-new-privileges --user 65534:65534 --cpus 4 --memory 8192m --pids-limit 256
--tmpfs /tmp:rw,noexec,nosuid,size=512m -v <input>:/input:ro -v <output>:/output:rw
-v <work_dir>:/code:ro <image> python -s -m quantlab.lab.custom_factor_runner --code /code/<file> ...`

Test mode uses the same base hardening plus `-v <work_dir>:/work:ro -e
PYTHONPATH=/work:/opt/quantlab/src` and pytest. Host `/code/<file>` and the read-only
`/code` directory mount agree; the output directory is chmod 0777 for uid 65534; a RUNNING
record stores `container_name` and the detected `container_runtime` and cancel uses that
runtime (env override / live probe fallback, never hardcoded docker). No HOME, Docker
socket or SSH/cloud credentials are mounted. `docker/Dockerfile.research` is shipped (not
prebuilt/live-verified) and `.dockerignore` excludes `data/`, `artifacts/`, `.venv/`,
`.git/`, `web/node_modules` and local secrets; it copies only `pyproject.toml` and
`src/quantlab` explicitly and installs `numpy polars pyyaml pytest` (quantlab.lab exports
are lazy so duckdb/pyarrow/web packages are not needed by the runner path). The sandbox
image (`QUANTLAB_CONTAINER_IMAGE`, default `quantlab-research-sandbox:latest`) must exist;
`backends --json` verifies the image live and container execution remains unverified on
this host.

## Resource limit enforcement matrix

| Control | Trusted subprocess | Isolated container |
|---|---|---|
| Wall timeout + process-group kill | enforced | enforced |
| CPU time rlimit | enforced (`RLIMIT_CPU`) | container cpus |
| Memory limit | approximate RSS polling kill (0.2 s) | container `--memory` (hard) |
| tmp quota (`tmp_mb=512`) | **not enforced** (`tmp_quota_not_enforced`) | `--tmpfs` size |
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
