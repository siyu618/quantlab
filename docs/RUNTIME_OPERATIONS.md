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
`RESTART_REQUIRED` (working tree changed after process start), `FRONTEND_OUTDATED`,
`MIXED_VERSION_RISK` (diverged/branch switch), `UNKNOWN`.

`ops verify` / `verify_phase8_3_2_deploy.py` check `/healthz`,
`/api/v1/ops/runtime`, `/api/v1/forward`, `/api/v1/benchmark-check`, `/` and
confirm production database bytes are unchanged. Both are read-only.

## 2. Coordinated production deployment (port 8787)

Run after the Phase 8.3.2 branch is merged to `main` and the working tree is clean.

```bash
# 0) prerequisites (once): frontend dependencies
cd web && npm ci && cd ..

# 1) read-only pre-flight (never changes anything)
uv run quantlab ops doctor --json
uv run quantlab ops deploy --dry-run --port 8787 --json
uv run quantlab ops status --port 8787 --json

# 2) optional safety backup before switching
uv run quantlab backup create --json

# 3) deploy: builds frontend, snapshots immutable release, smoke-tests candidate
#    on an isolated port, gracefully stops the old QuantLab web process on 8787,
#    starts the new release, verifies, and rolls back automatically on failure
uv run quantlab ops deploy --apply --port 8787 --json

# 4) verify live service (reads only; checks DB bytes unchanged)
uv run quantlab ops verify --port 8787 --json
uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json
```

Expected successful deploy highlights: `status=DEPLOYED`, candidate `smoke.ok=true`,
`service.smoke.ok=true`, `stop_previous.stopped[].status=STOPPED_GRACEFULLY`,
runtime `consistency_state=CONSISTENT`, `frontend_build_commit == source_head_commit`.

### Rollback / restart

```bash
uv run quantlab ops rollback --dry-run --port 8787 --json   # shows target release + dry-run status
uv run quantlab ops rollback --apply --port 8787 --json     # stops current, starts preserved previous release
uv run quantlab ops restart --dry-run --port 8787 --json
uv run quantlab ops restart --apply --port 8787 --json      # refuses active jobs
```

Rollback never uses git: it starts `artifacts/deployments/releases/<previous_id>/`.
Releases live under `<artifacts>/deployments/releases/`; state in
`<artifacts>/deployments/state.json`; history in `history.jsonl`.

### Failure modes

| status | meaning | action |
|---|---|---|
| `BLOCKED` | uncommitted changes / active job / daily lock / foreign port / lock held | resolve the `hard_issues` item and retry (never force) |
| `FAILED_FRONTEND_BUILD` | `npm run build` failed | fix build; previous service untouched |
| `FAILED_CANDIDATE_SMOKE` | candidate release failed smoke on isolated port | previous service untouched; inspect release log |
| `FAILED_STOP_PREVIOUS` | old process could not be stopped gracefully | previous service left untouched; inspect process |
| `FAILED_ROLLED_BACK` | new release failed on target; previous release restored automatically | investigate log before retrying |
| `FAILED_ROLLBACK_UNAVAILABLE` | no usable previous release | recover manually from preserved release/backup |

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
20:00 Asia/Shanghai (converted explicitly for launchd). The daily flow ends with
an idempotent backup (`backup_daily_<YYYYMMDD>`) and an immutable run manifest.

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
fields, run manifests headline and 17 v2 items.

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
* Failure rollback and lock/active-job refusal are covered by unit tests
  (`tests/unit/test_phase8_3_2_runtime_ops.py`).
