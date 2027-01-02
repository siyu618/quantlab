# Research Isolation — Honest Audit & Trust Model (Phase 8.4.2)

This document records what isolation actually exists for Agent/user research code on this
host, what the platform enforces, and what it **does not** claim.

## Host isolation audit (live, 2027-01-01)

Commands run on the developer workstation (Apple M3 Max, 14 CPUs, 36 GB RAM, macOS 14.2.1):

| Check | Command | Observed |
|---|---|---|
| Docker CLI | `docker --version` | `Docker version 29.9.1, build dfc520d` (`/usr/local/bin/docker`) |
| Docker daemon | `docker info --format '{{.ServerVersion}}'`; `ls ~/.docker/run/docker.sock` | returncode 1: `failed to connect to the docker API at unix://$HOME/.docker/run/docker.sock ... connect: no such file or directory`; socket absent |
| Docker contexts | `docker context ls` | `desktop-linux *` → `unix://$HOME/.docker/run/docker.sock` (unreachable) |
| Podman CLI | `podman --version` | `podman version 5.0.1` (`/opt/homebrew/bin/podman`) |
| Podman machine | `podman machine list`, `podman info` | no machines listed; `podman info` returncode 125: `Cannot connect to Podman ... dial unix .../podman.sock: no such file or directory` |
| QEMU | `which qemu-system-aarch64` | binary exists (`/opt/homebrew/bin/qemu-system-aarch64`); no `.qcow2`/`.raw` VM images found under `~` (max depth 3) |
| Lima/Colima/OrbStack | `which limactl colima orbctl`, `ls ~/.lima` | none installed / `~/.lima` absent |

`quantlab research execution backends --json` repeats these probes live and reports:

- `trusted_subprocess`: `available: true`, `isolation_claim:
  REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`, `requires_approval: true`,
  `auto_approval: false`;
- `isolated_container`: `available: false`, `isolation_claim: UNAVAILABLE`, reason
  `no working container runtime daemon/VM detected (docker/podman server unreachable)`,
  evidence list (commands/returncodes/stderr) and install instructions.

The platform **did not** start Docker Desktop, create Podman machines, install VM tooling,
launch GUI apps or request cloud resources — those are operator decisions.

## What is actually enforced today

### Directory boundaries (research workspace vs platform)

- Research writes are scoped to `<artifacts>/research/<research_id>/` via path guards
  (`lab/workspace.py`): `research_id`/`factor_id`/version regexes, traversal rejection,
  explicit refusal when `artifacts_dir` overlaps `data_dir`, immutable experiment records
  (`record_workspace_experiment` refuses overwrite with different content), immutable factor
  version snapshots (`E_FACTOR_VERSION_CONFLICT`), and read-only snapshot copies.
- Formal `data/`, `artifacts/paper/`, `artifacts/forward/` and production SQLite DBs are
  never written by custom factor commands. Pure metadata reads use SQLite read-only URIs
  (`mode=ro&immutable=1` when WAL is absent/empty, `PRAGMA query_only=ON`); a non-empty
  WAL with an existing `-shm` wal-index is read directly `mode=ro` (no new sidecar), while
  a non-empty WAL residual *without* `-shm` is copied (DB + WAL, with brief retry if an
  active writer checkpoints/removes the WAL mid-copy) to a private temp directory and read
  there so no `-shm`/`-wal` sidecar is created in `data/` (works on a read-only data dir).
- **This is directory isolation by platform code, not an OS-level sandbox.** It prevents
  accidental overwrites through QuantLab commands; it does not stop arbitrary Python from
  touching other files if it is executed.

### Execution-time controls (trusted subprocess, approved code only)

Enforced: wall timeout + process-group kill, `RLIMIT_CPU`, `RLIMIT_FSIZE`, approximate RSS
polling kill (0.2 s), single-task concurrency lock, sanitized environment (no inherited
secret env vars; HOME/TMPDIR redirected to execution work dir), process-group cleanup,
stdout/stderr truncation. Not enforced: filesystem isolation, network isolation, hard CPU
quota, hard multi-process restriction, and the requested `tmp_mb=512` quota
(`tmp_quota_not_enforced`; container tmpfs only). The execution lock is acquired before
writing the PIT input slice and input arrays are cleaned on every exit path (including
`E_EXECUTION_BUSY`). Approval is procedural, not cryptographic. See
`docs/RESEARCH_EXECUTION.md`.

### Data boundary (all backends)

API-level: `ResearchDataProvider` hands factor code a bounded PIT slice containing only
declared input fields, warm-up + in-window rows up to the requested `end` date, an
eligibility mask and metadata. Forward-return labels are never included
(`labels_included: false`); label-based evaluation runs in a separate platform process.
In the trusted backend this is an API-level boundary (approved local code could still read
other readable files); a verified container backend mounts only the read-only slice with
no network.

## What is NOT available on this host

- **OS-level isolation for untrusted arbitrary Agent Python code.** With no working
  container runtime or VM, arbitrary unreviewed code execution is unavailable. Only
  explicitly reviewed/approved code hashes may execute through the trusted subprocess
  backend, with honest labelling and explicit limitations.
- Verified container execution of `IsolatedContainerBackend` (`docker run --network none
  --read-only ...`). The interface, live availability probe, hardened command builder and
  `UNAVAILABLE` path are implemented and tested; the real container run was **not**
  executed on this host and is not claimed.
- Network-blocked / unmounted-data / read-only-file tests for the container backend —
  these remain unverified until a container runtime + sandbox image are enabled. Tests
  assert the container backend is reported `UNAVAILABLE`, that requesting it executes
  nothing, and that the trusted record explicitly lists filesystem/network isolation as not
  enforced.

## Enabling real OS isolation (operator instructions)

1. Docker Desktop: start Docker so `~/.docker/run/docker.sock` responds; verify `docker info`.
   Or Podman: `podman machine init && podman machine start`; verify `podman info`.
   Or install Lima/Colima and start a VM.
2. Build the sandbox image containing Python 3.11 + numpy + polars + pyyaml + pytest +
   quantlab:
   `docker build -t quantlab-research-sandbox:latest -f docker/Dockerfile.research .`
   (`docker/Dockerfile.research` is shipped in this repository and copies only
   `pyproject.toml` + `src/quantlab` explicitly; `.dockerignore` excludes `data/`,
   `artifacts/`, `.venv/`, `.git/`, `web/node_modules` and local secrets so production
   data/DBs are never baked into the image; `quantlab.lab` exports are lazy so duckdb,
   pyarrow and the web/provider stack are not required by the runner/test path. The image
   itself is not prebuilt and was not built/live-verified on the development host).
3. Set `QUANTLAB_CONTAINER_RUNTIME=docker|podman` (optional; auto-probed) and
   `QUANTLAB_CONTAINER_IMAGE=quantlab-research-sandbox:latest`.
4. Run `uv run quantlab research execution backends --json` and confirm
   `isolated_container.available: true` before requesting `--backend isolated_container`.
   Explicit review approval remains required for Python code on every backend in this
   phase; an unapproved container request returns `APPROVAL_REQUIRED` before backend
   selection, and an approved request on a host without the runtime returns `UNAVAILABLE`
   (nothing executed, never silent fallback). The container command builder mounts the work
   directory read-only at `/code` (`--code /code/<file>`), shares the same hardened flags in
   test mode (`--cap-drop ALL`, `no-new-privileges`, `--network none`, `--read-only`,
   non-root; `PYTHONPATH=/work:/opt/quantlab/src`), writes a RUNNING record with
   `container_name` and detected `container_runtime`, and supports cancel via that runtime
   (never hardcoded docker); real container execution/network-blocked tests remain
   unverified until a runtime/image is enabled.

Until then: keep Python factor code reviewed and explicitly approved; prefer declarative
`EXPRESSION` factors (safe expression engine, no Python execution) whenever the definition
can be expressed safely.

## Trust model summary

| Asset / capability | Protection today | Honest claim |
|---|---|---|
| Research workspace files | path guards + directory isolation | NOT an OS sandbox |
| Factor version snapshots | read-only files + sha256 content hashes + immutability checks | immutable by platform code (+ filesystem mode) |
| Experiment records | fingerprint + refuse overwrite | immutable by platform code |
| Forward labels | never passed to factor code/slice | API-level boundary (OS-enforced only in container) |
| Python code execution | explicit review approval bound to content hashes | reviewed trusted local process, NOT OS sandbox |
| Network/filesystem of approved code | **not restricted** | disclosed in approval & execution records |
| Untrusted arbitrary Agent code | **disabled** (container unavailable) | no execution until container runtime enabled |
| Production DBs / formal data | never written by lab commands; bytes pre/post checked in web tests | read-only in workflow |
