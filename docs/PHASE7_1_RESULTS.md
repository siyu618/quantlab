# Phase 7.1 Results

Date: 2026-12-30 (Asia/Shanghai), branch `phase7-1-reliable-daily-operations` (base `9144163`).
All development used isolated temp directories; production `data/` and `artifacts/` were never
modified. Production was read read-only once for the sanitized export preview in `docs/runtime/`.

## Status separation (do not conflate)

| layer | state | evidence |
|---|---|---|
| code complete | YES | `src/quantlab/operations/*`, extended `paper/*`, CLI; docs `PHASE7_1_*`, topic docs |
| synthetic tests pass | YES — **520 passed, 1 skipped** (baseline 471 passed, 1 skipped; +49 new tests), `ruff check .` clean | `uv run pytest -o addopts="" -q`, `uv run ruff check .` |
| historical replay parity | synthetic fixed-signal parity exact at L1..L10 after OMS fix; real 60d/250d production replay rerun NOT RUN (production read limited to sanitized runtime export) | `tests/unit/test_phase7_1_parity.py`; `docs/EXECUTION_PARITY.md` |
| isolated restore drill | PASS (accounts, cash, positions, orders, trades, NAV, ledger, daily run status, forward prediction count/hash/evaluations) | `tests/unit/test_phase7_1_backup.py` |
| scheduler isolated simulation | PASS 13/13 steps | `uv run quantlab scheduler simulate --json` |
| sanitized runtime export | generated from production read-only; verify ok, 0 banned hits, 22 items | `docs/runtime/latest.{json,md}`, `daily/2026-12-30.*`, summaries, `dashboard_preview.png`, `screenshots/dashboard_overview_1440.png` |
| real data update (2026-12-30) | NOT RUN BY WORKER — PENDING coordinator after merge/publication (data did not exist during development) | production stock/index latest 2026-12-29 in export |
| real forward signal (2026-12-30 targets) | unchanged: 9 TRUE_PROSPECTIVE (LEGACY_V2) + 9 BACKFILLED | production export `forward_summary.json` |
| real simulated fill (2026-12-30 open) | PENDING (no 2026-12-30 data; 0 fills yet, accounts PENDING_START) | production export account status counts |
| realized forward return | PENDING (0 new EVALUATED; 9 legacy evaluations preserved; earliest legal 2026-12-31 data) | production export forward summary |

## Production read-only export snapshot (observed via `docs/runtime/latest.json`)

* Layer: `FORWARD_PAPER`; data version `dv_e724ee24c92f`; trading day `2026-12-30`.
* Latest stock/index date: `2026-12-29`; data readiness `WAITING_FOR_PROVIDER`; health overall
  `WAITING`; daily run status `WAITING_FOR_DATA`; last success `2026-12-29`.
* Paper accounts: 7 paper + 2 benchmark, all 9 `PENDING_START`, aggregate NAV 1.000000.
* Forward: 18 observations (9 TRUE_PROSPECTIVE, 9 BACKFILLED), 9 legacy evaluations, 9 pending
  lifecycle; proof-grade counts in `forward_summary.json`.
* Latest backup: `phase7_1_pre_20261229T232731Z`; reconciliation anomalies 0; scheduler gate
  `SKIP_BEFORE_CLOSE` at 07:30 CST.
* Export verify: ok, 0 banned content hits, total 57,974 bytes.

## Commands and observed results

```bash
uv run pytest -o addopts="" -q         # 520 passed, 1 skipped in 139.48s
uv run ruff check .                     # All checks passed!
uv run quantlab scheduler simulate --json   # all_ok=true, 13/13 steps, SYNTHETIC_TEST_ISOLATED, production_untouched=true
uv run python scripts/browser_check_dashboard.py --screenshot docs/runtime/screenshots/dashboard_overview_1440.png
# -> dom_ok=true (all 10 dashboard headings), screenshot_ok=true, 281,773 bytes
uv run quantlab --data-dir /Users/zhiyutian/quantlab/data --artifacts-dir /Users/zhiyutian/quantlab/artifacts \
  runtime export --out-dir docs/runtime --json   # 22 items, 8 files, 57,974 bytes, layer FORWARD_PAPER
uv run quantlab --data-dir ... --artifacts-dir ... runtime verify --dir docs/runtime --json  # ok=true, banned hits 0
```

## Key findings

1. **OMS execution parity bug found and fixed (before/after)**: cash-tight 50/50 synthetic
   target (1M CNY) produced paper fills 58,800/32,800 vs independent reference 59,000/32,700
   shares (fee diff 0.05 CNY, cash diff 183.83 CNY, NAV diff 2e-6), first divergence L7_FILLS,
   downstream L8→L9→L10. Cause: per-order buy cash reservation capped execution below true
   account cash and hash-derived order_id determined execution order. Fix: release pending buy
   reservations to available cash before sequential execution (`RELUNFREEZE|<order>|<date>`,
   idempotent, meta updated) and execute deterministically by `(SELL first, symbol, order_id)`.
   After fix: L1..L10 identical at all tested fixed-signal targets. This addresses two
   documented Phase 7 60d gap families (`order sizing/sequence + partial/carry rules`,
   rejection/fill interaction) without rewriting Phase 7 artifacts.
2. **Readiness cannot be MAX(date)**: synthetic test with current MAX date but 3 missing
   required indices is `PARTIAL`; missing index with stock progress saved is handled across
   triggers with the same run id.
3. **Crash honesty in publisher**: file/verify/crash/confirmation faults remain UNVERIFIED/
   INVALID and subsequent publisher calls return `already_recorded_no_retroactive_upgrade`;
   legacy v1/v2 grades are preserved; paper predictions with only `frozen_at` are UNVERIFIED.
4. **Track A honesty**: legacy predictions without a frozen cross-section are labelled
   `SELECTED_ONLY_TARGET_SYMBOLS`; new signals freeze full eligible cross-sections and compute
   full eligible-universe Rank IC for 1/5/10/20d horizons, 5 quantile returns, and signal
   stability; Track A daily runs never create orders/trades/predictions.
5. **Scheduler 13-step acceptance**: one day behind → stock succeeds → index transient failure
   → progress saved → next trigger resumes → fills/settlement/reconcile/audit/report → new
   next-day prediction/freeze manifest → repeat trigger safe-skips with zero duplicate counts.
6. **Sanitized export**: 22 allowlisted summary items; banned-content scan covers absolute
   paths, usernames, SQLite, secrets/tokens, env assignments, emails, raw-bar keys,
   holdings/target-weight keys and A-share ticker patterns; replay/synthetic sources refuse
   FORWARD_PAPER relabelling.
7. **Backup drill**: every corruption case detected (byte tamper, manifest hash tamper, missing
   payload, non-SQLite garbage, missing manifest) and restore refuses unverified backups;
   isolated restore drill matches all compared tables/hashes.

## Not done / requires coordinator

* Real 2026-12-30 recovery (`daily run --date auto --mode forward`) after real data is
  published; expect WAITING_FOR_DATA if executed before publication and automatic resume after.
* Real 60d/250d replay parity reruns against isolated copies of production replay DBs
  (`parity run --experiment A --paper-db <copy> --account ...`); helper
  `analyze_phase7_60d_gap` maps documented Phase 7 differences to parity stages.
* Any scheduler install requires explicit owner authorization (`--apply` +
  `QUANTLAB_ALLOW_TIMER_INSTALL=1`); none was installed.
