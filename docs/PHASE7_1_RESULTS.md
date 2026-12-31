# Phase 7.1 Results

Date: 2026-12-30 (Asia/Shanghai), branch `phase7-1-reliable-daily-operations`
(base `9144163`, review-fix commits after `dff0e23`). Development used isolated temp
directories and isolated copies of replay DBs; production `data/` and `artifacts/` were
never written. Production was read read-only for the sanitized runtime export/screenshot and
for read-only copies of the replay DBs used in parity experiments (SQLite opened read-only,
`immutable=1` when WAL is absent/empty; DataStore constructed without `init()`).

## Status separation (do not conflate)

| layer | state | evidence |
|---|---|---|
| code complete | YES (including independent review P0/P1 + actionable P2 fixes) | `src/quantlab/operations/*`, extended `paper/*`, CLI, docs, skills |
| synthetic tests pass | YES — **541 passed, 1 skipped** (`uv run pytest -o addopts="" -q`); `uv run ruff check .` clean | `tests/unit/test_phase7_1_*.py`, existing suite |
| historical replay parity | REAL isolated-copy parity ran: 60d all 7 accounts + 250d all 7 accounts (Experiments A and C with clean-room independent L1-L5); **0 divergent days at L1-L5**; pre-fix first divergences at L7 (cash reservation/order sequence) and L6 (ex-dividend sizing equity inflation); fresh after-fix 60d replay parity identical L1-L10 for all 7 accounts | `docs/EXECUTION_PARITY.md`; real result JSONs under `/tmp/p71_parity/` (not committed) |
| isolated restore drill | synthetic tests PASS (accounts, cash, positions, orders, trades, NAV, ledger, daily run status, forward prediction count/hash/evaluations, payload hashes/path rewrite); **coordinator production drill PASS**: created `backup_20261230T032316Z_phase7_1_pre_real_run` (valid `quantlab.backup_manifest.v1`, 20 files, 1.58 MB), verify ok, dry-run ok, isolated `--apply --to /tmp/quantlab_p71_restore_drill` drill `ok=true` with all 11 comparisons matched and `production_untouched=true`. Legacy pre-7.1 backup remains honestly reported as `legacy_format=true`, `ok=false` | `tests/unit/test_phase7_1_backup.py`, `docs/BACKUP_RECOVERY.md`, `docs/PHASE7_1_REVIEW.md` |
| scheduler isolated simulation | PASS 13/13 steps, `SYNTHETIC_TEST_ISOLATED`, no timer installed | `uv run quantlab scheduler simulate --json` |
| sanitized runtime export | generated read-only from production after final code commit; verify ok, 0 banned hits, 22 items; real production screenshot regenerated and scanned | `docs/runtime/` |
| real data update (2026-12-30) | NOT RUN BY WORKER — PENDING coordinator after merge/data publication (data did not exist during development) | production stock/index latest 2026-12-29 |
| real forward signal (2026-12-30 targets) | unchanged: 9 TRUE_PROSPECTIVE (LEGACY_V2) + 9 BACKFILLED | production read-only export `forward_summary.json` |
| real simulated fill (2026-12-30 open) | PENDING (no 2026-12-30 data; 0 fills, accounts PENDING_START) | production read-only screenshot/export |
| realized forward return | PENDING (0 new EVALUATED; 9 legacy evaluations preserved; earliest legal 2026-12-31 data) | production read-only export forward summary |

## Production read-only state (observed via `docs/runtime/` + read-only DB)

* Layer: `FORWARD_PAPER`; data version `dv_e724ee24c92f`; trading day `2026-12-30`.
* Latest stock/index date: `2026-12-29`; stock_bars readiness READY after P0-1 fix (3 recently
  traded absent symbols `000679/000826/688076` reported in `missing_symbols` and
  `non_trading_candidate_symbols`, 0 blocking; no suspension fabricated), index_bars READY,
  corporate_actions PARTIAL (3 ex-date adj_factor gaps; refreshed on next auto update);
  2026-12-30 readiness WAITING_FOR_PROVIDER; daily run `WAITING_FOR_DATA`.
* Paper accounts: 7 paper + 2 benchmark, all 9 `PENDING_START`, aggregate NAV 1.000000.
* Forward: 18 observations (9 TRUE_PROSPECTIVE LEGACY_V2 v2 payloads, 9 BACKFILLED LEGACY_V1
  v1 payloads), 9 legacy evaluations, 9 pending lifecycle; no publication_confirmations
  (original 9 never upgraded).
* Latest backup: `phase7_1_pre_20261229T232731Z` — legacy simplified manifest; verify/status
  now handle it honestly (`legacy_format=true`, `ok=false`, not recovery-ready). Coordinator
  must create a valid 7.1 backup.
* Screenshot `docs/runtime/screenshots/dashboard_overview_1440.png`: regenerated read-only
  from production (`scripts/browser_check_dashboard.py --mode production`, holdings/trades/
  orders stripped); shows real 2026-12-29, 0 orders/trades, PENDING_START, layer
  FORWARD_PAPER. Synthetic browser mode now labels SYNTHETIC_TEST and writes temp only.
* Production content was not written; read-only WAL opens use `immutable=1` when WAL is
  absent/empty, avoiding sidecar creation.

## Real-data parity experiments (isolated copies)

Commands (details in `docs/EXECUTION_PARITY.md`): copy
`artifacts/paper/replay/phase7_60d/paper.sqlite` and `phase7_250d/paper.sqlite` to
`/tmp/p71_parity/`; read warehouse read-only through `DataStore` without `init()`; run
`quantlab.operations.parity.experiment_a` (fixed signals L6-L10, independent reference) and
`experiment_c` (clean-room L1-L5 + independent execution L6-L10) with one prepared
`MarketData` per window and one `IndependentSignalBuilder` panel per DB.

* **Independent L1-L5**: 0 divergent days at L1 raw data, L2 universe, L3 factor values,
  L4 ranking and L5 targets across all 7 accounts for both 60d (2026-09-30..2026-12-29) and
  250d (2025-12-18..2026-12-29) windows. Factor formulas reimplemented clean-room (amount
  mean, return volatility, reversal, rolling max, rolling OLS residual std, PIT float market
  cap, seeded random) matched frozen payloads; `float_market_cap` matched after emulating
  the frozen engine's float32 factor-panel storage precision (otherwise ~3e-8 relative).
* **60d pre-fix copies**: P001/P003/P004/P005 identical 60/60; P002 45 divergent days, first
  2026-10-28 **L7_FILLS** (FILL 4 / ACCOUNTING 33 / ORDER_SIZING 8); P006 20 divergent, first
  2026-12-02 **L7_FILLS**; P007 10 divergent, first 2026-12-16 **L7_FILLS**. Root cause:
  pre-fix per-order buy cash-freeze cap + hash-derived order sequence.
* **250d pre-fix copies**: P003/P004/P005 first 2026-02-09 **L6_REBALANCE_ORDERS** (ex-dividend
  sizing equity inflation: dividend cash credited before re-marking inflated sizing equity;
  P003 indexed 001391 5,600 vs 5,500, 600008 11,000 vs 10,900, 603107 2,200 vs 2,100 with
  same prices/equity); P007 first 2026-06-08 L6 (same ex-dividend cause); P001/P002/P006
  first 2026-03-24 **L7_FILLS** (cash reservation/sequence). All L1-L5 equal.
* **Fixes in current code**: (a) OMS releases pending buy reservations into available cash
  before deterministic `(SELL first, symbol, order_id)` sequential execution
  (`RELUNFREEZE|<order>|<date>`, idempotent, meta updated); (b) pipeline passes previous
  marked `nav_history.total_equity` as `equity_override` to `OMS.apply_targets`. Historical
  replay DBs preserved unmutated.
* **Before/after fix (fresh isolated 60d replay with same copied frozen predictions, current
  code)**:

| account | pre-fix NAV | after-fix NAV | pre trades | after trades | pre fees | after fees |
|---|---|---|---|---|---|---|
| P001 low_amount | 0.869980 | 0.869980 | 284 | 284 | 2,783.94 | 2,783.94 |
| P002 min_float_mcap | 0.728056 | 0.729036 | 147 | 148 | 1,473.66 | 1,478.85 |
| P003 low_vol | 1.018214 | 1.018214 | 374 | 374 | 5,650.91 | 5,650.91 |
| P004 ivol_proxy | 0.947474 | 0.947474 | 458 | 458 | 7,410.93 | 7,410.93 |
| P005 max_lottery_low | 0.979573 | 0.979573 | 451 | 451 | 7,006.41 | 7,006.41 |
| P006 reversal20 | 0.598940 | 0.597592 | 418 | 416 | 5,364.91 | 5,377.66 |
| P007 random_seed | 0.818127 | 0.816259 | 670 | 670 | 10,643.58 | 10,641.50 |

Fresh after-fix 60d replay: 41 COMPLETED / 19 COMPLETED_WITH_WARNINGS, all 7 paper
reconciliations pass, and Experiment C parity is identical L1-L10 for all 7 accounts.
* **Phase 7 engine comparison (P001 60d, preserved artifact)**: paper NAV 0.869980 vs engine
  0.875364; paper trades 284 vs engine 355; paper fees 2,783.94 vs engine 3,222.11; mean
  Jaccard 0.8576 / min 0.7143. P001 is unchanged by the execution fixes (no partial fills
  or held-dividend ex-dates in the window), so its residual gap is upstream of execution
  (L3/L4 factor/universe window/boundary differences) plus documented L6/L8/L9 protocol
  differences (sizing/sequence, Decimal rounding, dividend-vs-adj-factor reconciliation,
  rejection policy). The preserved comparison JSON's first differing day is 2026-09-30 with
  identical 30 holdings but fees 306.51 vs 306.58 and paper daily return 0.003229 vs engine
  0.0 (L8/L10 baseline/rounding difference at day 1). Exact engine-side L1-L5 values are not
  in the artifact, so engine L1-L10 was not recomputed; no engine artifact was mutated.
* **Delisting haircut**: default `delisted_haircut=0.0` settles at last valid close
  (optimistic, disclosed); replays used 0.0.

## Independent review fixes (after dff0e23 FIX REQUIRED)

See `docs/PHASE7_1_REVIEW.md` (marked **PROVISIONAL** until re-review) for the complete
finding→resolution table:
* P0-1 readiness deadlock: evidence-based isolated non-trading candidates (≤0.5 % ratio,
  recent prior bar, reported not hidden, no fabricated suspension), reference +
  status_snapshot fetched during updates, corporate_actions refreshed; 700-symbol
  production-shaped isolated regression (3 absent READY/0 blocking, 147 absent PARTIAL).
* P1-1 legacy backup: verify/status handle legacy manifest without crash and report
  not-verified/not valid 7.1; restore drill verifies payload hashes and rewrites payload
  paths; production 7.1 backup still to be created by coordinator.
* P1-2: real production screenshot; synthetic script labels SYNTHETIC_TEST; verify scans
  screenshots/all extra files and validates daily allowlist/layer.
* P1-3: real 60d/250d parity above; independent L1-L5; pre-fix L7 regression test.
* P1-4: returned partial/failed updater summaries retried with backoff and `failed_only`
  per-symbol recovery; non-retryable classification.
* P2s: blocked run status COMPLETED_WITH_ERRORS/blocked_reason, corporate_actions gating,
  DST-aware timezone detection + reliability check, publisher INVALID grade invariant +
  weight validation + crash recovery + shared v3 classifier, T+1 impact residual, stale_days
  resume idempotency, doctor readiness/backup verification, tautology removal, catch-up cap,
  post-run recovery, calendar expiry gate, restore payload checks, immutable WAL read-only,
  protocol legacy fallback fields, delisting haircut disclosure.

## Commands and observed results

```bash
uv run ruff check .                         # All checks passed!
uv run pytest -o addopts="" -q              # 541 passed, 1 skipped
uv run quantlab scheduler simulate --json   # all_ok=true, 13/13, SYNTHETIC_TEST_ISOLATED, production_untouched=true
uv run python scripts/browser_check_dashboard.py --mode production \
  --screenshot docs/runtime/screenshots/dashboard_overview_1440.png
# -> dom_ok=true (10 headings), layer=FORWARD_PAPER, screenshot_ok=true, 253,265 bytes
uv run quantlab --data-dir /Users/zhiyutian/quantlab/data \
  --artifacts-dir /Users/zhiyutian/quantlab/artifacts runtime export --out-dir docs/runtime --json
uv run quantlab --data-dir /Users/zhiyutian/quantlab/data \
  --artifacts-dir /Users/zhiyutian/quantlab/artifacts runtime verify --dir docs/runtime --json
```

## Round-2 independent review fixes (P1-5 + P2-R1..R12)

See `docs/PHASE7_1_REVIEW.md` round-2 table. Key: removed the 98 % stock_bars coverage
bypass (`_core_ready` now requires stock_bars/index/calendar READY, identical to readiness
status); tests prove 0.99 and 0.979 PARTIAL never trade and 5/700 missing (0.9929 coverage)
blocks then resumes after refetch, partial progress saved/resumable without trading, and
production-shaped 3/700 evidence READY passes; step-4 readiness warnings explicit; updater
attempts keyed per `(day, dataset)` and retryable classification no longer tautological;
publisher missing-field INVALID grade fixed; orphan confirmation recovery wired into
audit/verify/signal skip (original confirmation time and stricter classification preserved);
WAITING-day readiness extras compact counts; immutable read-only WAL no-sidecar touches;
CLI post-run recovery guarded; docs test counts/hygiene updated.

## Test count

Baseline before Phase 7.1: 471 passed, 1 skipped. Phase 7.1 original build added 49 tests
(520 passed, 1 skipped). Round-1 review follow-up added 15 regression tests
(535 passed, 1 skipped). Round-2 follow-up added 6 tests (541 passed, 1 skipped): 3
automation (P1-5 0.99-partial gate, partial-progress resume, WAITING extra normalization),
1 publisher (missing-field grade + orphan audit recovery), 2 review-fix (CLI recovery guard,
immutable WAL sidecar). Per-file test functions: automation 12, backup 5, dashboard/webapi
3, observability 3, parity 8, publisher 6, readiness 7, review_fixes 10, runtime_export 5,
scheduler 7, track_ab 4 (70 Phase 7.1 test functions total).

## Remaining for coordinator

* DONE: independent round-3 re-review of `a7ec1c5` returned **PASS** (P0=0, no remaining P1);
  `docs/PHASE7_1_REVIEW.md` updated from PROVISIONAL to PASS.
* DONE: production valid 7.1 backup `backup_20261230T032316Z_phase7_1_pre_real_run` created,
  verified, dry-run checked and isolated restore drill passed with `production_untouched=true`;
  sanitized runtime export refreshed after backup (verify ok, 0 banned hits, 9 files).
* DONE (2026-12-31 07:55 CST): first real 2026-12-30 data recovery and simulated trading
  completed (details below); no future data, fill, or realized return was fabricated.
* Any timer installation still requires explicit owner authorization (none installed).

## First real 2026-12-30 paper run (observed 2026-12-31 07:54–07:55 CST)

* **Run**: `day_forward_paper_20261230`, status `COMPLETED_WITH_WARNINGS`; 17-step pipeline
  ran steps 1–12 and 15–17 `COMPLETED` (steps 3/4 `COMPLETED_WITH_WARNINGS`), steps 13–14
  `SKIPPED_NOT_REBALANCE_DAY` (weekly frozen protocol, first signal 2026-12-29; no new
  prediction is legitimate on 2026-12-30).
* **Data**: 2026-12-30 `stock_bars` received 5,576 symbols (expected 5,584; 8 suspended /
  not-traded), `index_bars` 4/4 (000300/000905/000852/932000), trade_calendar READY,
  corporate_actions PARTIAL (4 ex-date dividend symbols missing adj_factor:
  000688, 000833, 600909, 603100); readiness overall PARTIAL; data version
  `dv_5d0a2d11d41b`; 4 recently-traded isolated absent symbols flagged in step 4.
* **First real simulated fills**: 210 orders → 210 FILLED trades (30 per paper account
  P001–P007; B001/B002 theoretical benchmarks have no cash/position orders by protocol);
  210 positions; all 7 paper accounts `ACTIVE` and `reconcile ok=true` (errors none);
  benchmark accounts are handled under the theoretical-NAV rule in pipeline step 11
  (standalone generic `account reconcile` reports cash/position identity errors for them by
  design, since they have no ledger positions).
* **Observed NAV/returns at 2026-12-30 close**: 7-account mean NAV 0.994538, mean cumulative
  return -0.5462%, NAV range 0.983841–1.005611; aggregate total assets 6,961,765.79 on
  7,000,000 initial (account-level exact; runtime export uses normalized aggregates);
  risk alerts total 2.
* **Forward ledger**: 9 `TRUE_PROSPECTIVE` remain `WAITING_FOR_EXIT` (signal 2026-12-29,
  target open 2026-12-30; open-to-next-open realization needs 2026-12-31 open data, not yet
  published); **0 valid realized returns**; 9 backfilled legacy rows remain legacy
  `INSUFFICIENT_DATA` (8 EVALUATED, 1 PARTIALLY_EVALUATED); forward audit 18 observations /
  9 strategies intact / 0 issues; original 9 true prediction hashes unchanged.
* **Artifacts**: daily report `artifacts/paper/reports/daily/2026-12-30_FORWARD_PAPER.{md,json}`,
  dashboard `artifacts/paper/reports/dashboard_forward_paper.html`
  (`has_real_trading_data=true`), runtime export refreshed (26 items, verify ok, 0 banned
  hits, 9 files, 317,007 bytes), post-run backup
  `backup_20261230T235628Z_after_1230_real_run` created with verify ok (20 files).
