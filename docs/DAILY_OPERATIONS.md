# Daily Operations Runbook (Phase 7)

All commands from repo root with `QUANTLAB_DATA_DIR=$HOME/quantlab/data` and `QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts` (defaults are `data/` and `artifacts/` relative to cwd).

## After each trading day close (data may publish after 17:00 CST)
```bash
# 1. Update data (stock bars required; index bars required)
uv run quantlab data sync --datasets index_bars --index-symbols 000300,000905,000852,932000 --start <date> --end <date>
uv run quantlab data update      # or targeted stock_bars sync preserving versions
# 2. Status/plan (read-only)
uv run quantlab daily plan --date auto --json
uv run quantlab daily run --date auto --json
# 3. If waiting for data (WAITING_FOR_DATA), re-run the same command after data arrives
uv run quantlab daily resume --run-id <run_id> --json
# 4. Verify
uv run quantlab daily audit --run-id <run_id> --json
uv run quantlab account reconcile P001 --json
uv run quantlab daily digest --date <date> --json
uv run quantlab dashboard paper --output artifacts/paper/reports/dashboard_forward.html
```
For true prospective forward records, generate after data update and before next open using real clock: `uv run quantlab forward generate --json` (v3 default), then `forward audit`, `forward report`, `forward digest`.

## Next-day (2026-12-30) — IMPORTANT status of existing 9 real predictions
- 9 TRUE_PROSPECTIVE predictions (signal 2026-12-29) are already frozen in the forward ledger and imported read-only into the paper system (`frozen_protocol paper_continuous_v1__6ba0c2406808` frozen 19:47 CST 2026-12-29 < 2026-12-30 09:30 CST; continuous eligible).
- On 2026-12-30 after data is available (evening, after close), run the daily pipeline for 2026-12-30: it will execute those frozen signals against the actual 2026-12-30 open via the local paper broker, update positions/NAV/reconciliation/risk/report, and **no real fill has been simulated before data arrives** (currently PENDING).
- On 2026-12-31 after data update, forward evaluation matures (open 12-30 → open 12-31); `daily run` step 12 / `forward evaluate` will append v2 evaluation (auto-retrying lifecycle).
```bash
# 2026-12-30 evening (after update data through 12-30)
uv run quantlab daily run --date 2026-12-30 --json
uv run quantlab account positions P001 --json
uv run quantlab daily digest --date 2026-12-30 --json
uv run quantlab dashboard paper
```

## Scheduler (optional, owner authorization required — not installed)
```bash
uv run quantlab scheduler doctor --json
uv run quantlab scheduler status --json
uv run quantlab scheduler install --dry-run
uv run quantlab scheduler example
```


## Phase 8.3.2 operations additions

```bash
uv run quantlab ops scheduler status --json      # installed_state NOT_INSTALLED / enabled false; never inferred from config
uv run quantlab ops scheduler install --dry-run --json
uv run quantlab ops scheduler enable --dry-run --json
uv run quantlab ops scheduler disable --dry-run --json
uv run quantlab ops scheduler logs --lines 100 --json
uv run quantlab ops doctor --json
uv run quantlab ops status --port 8787 --json
uv run quantlab ops verify --port 8787 --json
uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json
```
The daily flow now ends with an idempotent backup (`backup_daily_<YYYYMMDD>`, skipped if
present) and an immutable run manifest (`artifacts/run_manifests/`). Permanent launchd
installation/enabling is a separately authorized owner action (`--apply` +
`QUANTLAB_ALLOW_TIMER_INSTALL=1`); no timer is installed by default. See
`docs/RUNTIME_OPERATIONS.md` for deployment/rollback runbook.
