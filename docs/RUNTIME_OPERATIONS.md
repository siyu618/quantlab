# QuantLab Runtime Operations Runbook (Phase 8.3.2)

Local-only operations for the read-only web workspace, deployments, service
management and the optional daily scheduler. All commands bind/connect to
`127.0.0.1`; none of them run trades, resettlement or database migrations.

## 0. Golden rules

* **Never** `git pull`, `git reset --hard` or force-push during operations.
  Deployment requires a clean working tree (uncommitted changes are refused unless
  explicitly overridden with `--allow-dirty`, which records `dirty=true`).
* **Never** stop a non-QuantLab process. The deployer verifies the CLI subcommand
  is `web` and refuses foreign port owners; current process/parent are excluded.
* **Never** deploy while a background job (`RUNNING/STARTING/CANCELING`) or the
  daily pipeline lock is active; the deployer blocks with an explicit reason.
* **Never** install or enable a permanent launchd timer without explicit owner
  authorization. Scheduler commands default to dry-run and require
  `--apply` + `QUANTLAB_ALLOW_TIMER_INSTALL=1`.
* **Never** rewrite formal paper/forward/daily ledgers; historical placeholder
  rows are preserved and shown via the derived benchmark v2 restated view.
* Production DBs are read-only for the web service; SQLite URIs use `mode=ro`
  (`immutable=1` only when no non-empty WAL).

## 1. Runtime identity & diagnostics

```bash
uv run quantlab ops version --json          # loaded process vs source HEAD vs frontend build
uv run quantlab ops doctor --json           # runtime/deployment diagnostics (read-only)
uv run quantlab ops status --port 8787 --json
uv run quantlab ops verify --port 8787 --json
uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json
```

States: `CONSISTENT`, `SOURCE_AHEAD` (new commits on disk, restart required),
`RESTART_REQUIRED` (working tree changed after process start **or process
started from a dirty tree** — dirty-loaded code is never reported consistent),
`FRONTEND_OUTDATED`, `MIXED_VERSION_RISK` (diverged/branch switch), `UNKNOWN`.
The loaded commit and real OS process start time (`ps -o lstart`,
`process_start_time_source=OS_PROCESS_START`) are captured eagerly at interpreter
startup (`quantlab/__init__.py`), never lazily on the first request.

`ops doctor` / `ops status` / `ops deploy --dry-run` / `ops verify` /
`ops scheduler status` / health & operations Web GETs /
`verify_phase8_3_2_deploy.py` are strictly read-only: they create no files or
directories in `artifacts/` and never construct a writable `PaperStore` (the
scheduler gate/status/health paths read the paper db read-only when present and
skip it when absent; verified by tests). Run them from the repo root or
pass the global `--data-dir` / `--artifacts-dir` options explicitly.
`verify_phase8_3_2_deploy.py` checks `/healthz`, `/api/v1/ops/runtime`,
`/api/v1/forward`, `/api/v1/benchmark-check`, `/` and confirms production
database bytes/hashes are unchanged before/after.

## 2. Coordinated production deployment (port 8787)

Run after the Phase 8.3.2 branch is merged to `main` and the working tree is clean.

```bash
# 0) prerequisites (once): frontend dependencies
cd web && npm ci && cd ..

# 0b) FIRST ops deploy only: preserve the previous manually-started build as a
#     rollback release (git archive of the old commit + old built frontend; no checkout/reset)
uv run quantlab ops snapshot-previous --commit 9001082 \
    --frontend-dist "$HOME/quantlab/web/dist" --apply --json

# 1) read-only pre-flight (creates no files/directories)
uv run quantlab ops doctor --json
uv run quantlab ops deploy --dry-run --port 8787 --json   # rollback_target.available must be true
uv run quantlab ops status --port 8787 --json

# 2) optional safety backup before switching
uv run quantlab backup create --json

# 3) deploy: builds frontend, snapshots immutable release (deterministic id from
#    commit + source/frontend content, identical redeploy = idempotent no-op),
#    smoke-tests candidate on an isolated port, re-checks active jobs/lock,
#    gracefully stops the old QuantLab web process on 8787, starts the new
#    release, verifies, and rolls back to the preserved previous release on failure
uv run quantlab ops deploy --apply --port 8787 --json

# 4) verify live service (reads only; checks DB bytes unchanged)
uv run quantlab ops verify --port 8787 --json
uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json
```

Expected successful deploy highlights: `status=DEPLOYED`, candidate `smoke.ok=true`,
`service.smoke.ok=true`, `stop_previous.stopped[].status=STOPPED_GRACEFULLY`,
`rollback_available=true`, runtime `consistency_state=CONSISTENT`,
`frontend_build_commit == source_head_commit`. Re-running `deploy --apply` for
the same code/bundle returns `deployment_result=UNCHANGED_ALREADY_DEPLOYED` with
`idempotent_noop=true` and does not restart the service.

Deploying over an unmanaged running service with no preserved previous release
is **blocked** in preflight (dry-run and apply) with `rollback_target.available=false`.
Provide a rollback target with `ops snapshot-previous --apply` first, or pass
`--accept-no-rollback` explicitly to acknowledge that automatic rollback is
unavailable (a failed start then reports `FAILED_NO_ROLLBACK_AVAILABLE` and
leaves the service stopped; it is never claimed as rolled back).

### Rollback / restart

```bash
uv run quantlab ops rollback --dry-run --port 8787 --json   # shows target release + dry-run status (blocked if jobs/lock active)
uv run quantlab ops rollback --apply --port 8787 --json     # refuses active jobs/daily lock (BLOCKED_ACTIVE_JOBS); else stops current, starts preserved previous release
uv run quantlab ops restart --dry-run --port 8787 --json
uv run quantlab ops restart --apply --port 8787 --json      # refuses active jobs/daily lock
```

Rollback never uses git: it starts `artifacts/deployments/releases/<previous_id>/`.
Rollback and restart both check active background jobs (`RUNNING/STARTING/CANCELING`)
and the daily pipeline lock before stopping anything (dry-run reports
`DRY_RUN_BLOCKED`; apply returns `BLOCKED_ACTIVE_JOBS`). Releases live under
`<artifacts>/deployments/releases/` with ids
`rel_<commit12>_<source_fp8>_<frontend_fp8>`; state in
`<artifacts>/deployments/state.json`; history in `history.jsonl`.

### Failure modes

| status | meaning | action |
|---|---|---|
| `BLOCKED` | uncommitted changes / active job / daily lock / foreign port / lock held / unmanaged running service without rollback target | resolve the `hard_issues` item and retry (never force) |
| `FAILED_FRONTEND_BUILD` | `npm run build` failed | fix build; previous service untouched |
| `FAILED_CANDIDATE_SMOKE` | candidate release failed smoke on isolated port | previous service untouched; inspect release log |
| `FAILED_STOP_PREVIOUS` | old process could not be stopped gracefully | previous service left untouched; inspect process |
| `FAILED_ROLLED_BACK` | new release failed on target; previous release restored automatically | investigate log before retrying |
| `FAILED_ROLLBACK_UNAVAILABLE` | new start failed and no/failed previous release; `deployment_result` is `FAILED_NO_ROLLBACK_AVAILABLE` or `FAILED_ROLLBACK_START_FAILED` | recover from preserved release/backup; never assumed rolled back |

## 3. Scheduler (dry-run; permanent install requires owner authorization)

```bash
uv run quantlab ops scheduler status --json
uv run quantlab ops scheduler install --dry-run --json
uv run quantlab ops scheduler uninstall --dry-run --json
uv run quantlab ops scheduler enable --dry-run --json
uv run quantlab ops scheduler disable --dry-run --json
uv run quantlab ops scheduler logs --lines 100 --json

# ONLY with explicit owner authorization:
# QUANTLAB_ALLOW_TIMER_INSTALL=1 uv run quantlab ops scheduler install --apply --label com.quantlab.paper.daily
# QUANTLAB_ALLOW_TIMER_INSTALL=1 uv run quantlab ops scheduler enable --apply
```

`status` reports `NOT_INSTALLED` / `NOT_ENABLED` truthfully — configuration never
implies installation. Daily trigger times: 16:30, 17:00, 17:30, 18:00, 19:00,
20:00 Asia/Shanghai (converted explicitly for launchd). `--label` must match
`^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$` and contain no `..` (else
`REFUSED_INVALID_LABEL`); enable/disable report honest per-command outcomes and
derive final status from `launchd_state`. `timeout_minutes` is enforced by
`run_with_lock(timeout_s=...)` (SIGALRM; `TIMEOUT`). The daily flow ends with an
idempotent backup (`backup_daily_<YYYYMMDD>`, created **only** after a completed
trading day; `WAITING_FOR_DATA` skips it and a resumed run updates the manifest
append-only and creates the backup).

## 4. Forward tracks & benchmark authority checks

```bash
uv run quantlab ops forward-summary --json      # two independent tracks, never merged
uv run quantlab ops benchmark --date 2026-12-31 --json
uv run quantlab ops manifest --limit 20 --json
uv run quantlab forward audit --json            # missed judged by weekly account cadence
```

## 5. Runtime export

```bash
uv run quantlab runtime export --out docs/runtime --json
uv run quantlab runtime verify --out docs/runtime --json
```

Export is allowlisted/sanitized: no holdings, tickers, target weights, raw bars,
secrets, absolute paths, SQLite names or local databases. `latest.json` keeps the
v1 26-item contract unchanged (plus optional top-level `runtime_identity`,
`forward_tracks`, `derived_benchmark`, `run_manifests`), while the new versioned
`summary_v2.json` (`schema = quantlab.runtime_export.v2`) carries runtime
identity/consistency, two-track forward summary, derived benchmark restatement
fields, run manifests headline and 17 v2 items. **Snapshot note:** `docs/runtime`
is refreshed for the current trading day in place (`daily/<current-date>.*`),
while earlier days and screenshots remain untouched; the committed export was
generated at clean commit `ebf03f15d78c` (docs/evidence commit follows;
identical code) and should be re-exported after merge/final deploy so it
reflects the merged commit.

## 6. Troubleshooting: old process vs source HEAD

Symptom: `/api/v1/ops/runtime` shows `SOURCE_AHEAD`, `RESTART_REQUIRED` or
`MIXED_VERSION_RISK` with `warnings`. Meaning: the running process loaded an older
commit/tree than disk (historical bug fixed in 8.3.2: health used to lazily report
current git HEAD). Resolve with `ops deploy --apply` (or `ops restart --apply`
after a clean deploy) — never by editing runtime fields. `MIXED_VERSION_RISK`
means source and loaded commit diverged (branch switch/rebase); deploy from the
intended clean commit.

## 7. Isolated verification evidence (this branch)

Performed on isolated ports 8790 (real data copy, read-only) and 8792 (DEMO)
against temporary artifact directories; production 8787 PID 30465 (old code
`9001082`) was never stopped or restarted and production DB files kept their
`2026-12-31 18:32` mtimes and hashes (`paper 1a930e74…`, `forward a08bc81a…`,
`daily 840ccabd…`).

* First deploy on isolated 8790: `DEPLOYED`, candidate smoke on free port ok,
  backend/frontend `4fd32230`, state `CONSISTENT`.
* Second deploy over running isolated service: `STOPPED_GRACEFULLY` old PID,
  new release deployed, `previous_release_id` preserved.
* `ops rollback --dry-run`: `DRY_RUN_OK`; `--apply`: `ROLLED_BACK` /
  `RESTORED_PREVIOUS_RELEASE`; redeploy latest: `DEPLOYED` / `CONSISTENT`.
* `ops verify` on isolated 8790: `ok=True` (listening, QuantLab process, runtime
  API, smoke, local consistency).
* Final round-2 verification on isolated 8790: clean deploy of `ebf03f15d78c`
  (`rel_ebf03f15d78c_8e6d4e08_1f7b0cd2`), state `CONSISTENT`, process-start /
  source / frontend commits all `ebf03f1…`, rollback target preserved; final
  acceptance (10/10, 43 tool calls, Q5/Q9/Q10 quote all six scheduler slots) and
  31 screenshots / 56 checks captured from this deploy with a clean worktree.
  Real 8787 preflight with a temp-artifacts preserved snapshot (commit 9001082
  + old dist) returned `DRY_RUN_OK` with `rollback_target.available=true` and
  `source=preserved_previous_release`; no `build-info.json` was fabricated into
  the old bundle.
* Clean committed-tree deploy on isolated 8790: `DEPLOYED`, `CONSISTENT`, verify
  `ok=true`, database bytes unchanged.
* Failure rollback, lock/active-job refusal (including rollback/restart),
  unmanaged-service rollback preflight, `snapshot-previous`, deterministic
  release reuse/idempotent no-op, read-only no-dir creation, uv/console-script
  process detection, dirty-at-start consistency, eager startup capture and
  scheduler label/timeout/status are covered by unit tests
  (`tests/unit/test_phase8_3_2_runtime_ops.py`).

## 6. Production 8787 deployment record (2027-01-01 00:38 CST)

- Pre-deploy: `ops snapshot-previous --commit 9001082 --frontend-dist "$HOME/quantlab/web/dist" --apply` → `rel_previous_9001082`; dry-run `DRY_RUN_OK` with `rollback_target.available=true` (`source=preserved_previous_release`); safety backup `backup_20261231T163808Z_before_phase8_3_2_deploy` verified.
- Deploy: `ops deploy --apply --port 8787` → `DEPLOYED` / `SUCCESS`, release `rel_12adfb013ff8_42e3d5be_1f7b0cd2`, old PID 30465 `STOPPED_GRACEFULLY`, new PID 82024 healthy, candidate smoke on isolated port ok, rollback available.
- Post-deploy: `ops verify --port 8787` `ok=true`; `scripts/verify_phase8_3_2_deploy.py --port 8787` `ok=true` with `source_head_commit=process_start_commit=frontend_build_commit=12adfb0`, `consistency_state=CONSISTENT`, DB hashes/mtimes unchanged (`paper 1a930e74…`, `forward a08bc81a…`, `daily 840ccabd…`), scheduler `NOT_INSTALLED` and no launchd plist. Live `/api/v1/benchmark-check?date=2026-12-31` 200 (derived v2, restatement reasons), `/api/v1/forward` exposes separate `tracks` (legacy + V3 daily), `/api/v1/health` 200.
- Browser: real Chrome 390/1280/1440/1920 × 7 pages (Overview, Paper, Forward, Operations, Health, AI Assistant, Jobs) = 28/28 HTTP 200, 0 horizontal overflow, 0 console errors (3 mobile routes retried once after cold load).
- Docs/evidence-only commits after deployment are redeployed with `ops deploy --apply` so running commit equals `main` HEAD; no DB migrations, trades or historical rewrites occur.
