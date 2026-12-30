# Phase 7.1 Self-Review

Scope: reliability of daily operations, execution parity, prediction publication proof,
Track A/B separation, scheduler acceptance, observability, sanitized export, backup/restore,
dashboard overview and Phase 8 readiness.

## What was verified by tests (synthetic TEST DATA)

* Readiness is per-day/per-dataset; missing index, partial publication, WAITING vs STALE
  cutoff, invalid/duplicate DEGRADED, suspended/newly-listed/delisted classifications;
  cross-year calendar validation and holiday/weekend/duplicate detection; incremental update
  retries/backoff/non-retryable stop/partial resume/audit.
* Four-run WAITING_FOR_DATA recovery: missing → partial (stock OK, index transient fail,
  progress saved) → same run resumes → repeated run fully idempotent (no duplicate orders,
  trades, ledger, nav, predictions); crash/failure resume; several missed days catch-up with
  MISSED_SIGNAL; market-close block; duplicate trigger lock skip; SQLite busy contention.
* Execution parity: reference fee/lot/sizing/fill/accounting/dividend/bonus/delisting match;
  L1..L10 identical for fixed signals; each stage divergence localised to its own stage with
  downstream impact; Experiment B construction parity; before/after evidence for the OMS
  cash-reservation/order-sequence fix.
* Publisher: prospective vs backfilled open cutoff, look-ahead timing invalid, missing-data
  invalid, fault injection (file write/verify/crash/confirmation write) never confirmed and
  never retroactively upgraded, legacy v1/v2 grades preserved, imported paper prediction
  inherits original grade, bare `frozen_at` unverified, verify/lineage/CLI.
* Track A/B: frozen cross-section file hash verified, full eligible-universe Rank IC/decay/
  quantiles, fallback selected-only label, signal stability, daily observation leaves orders/
  trades/predictions untouched; frequency schedule modes daily/weekly/biweekly/monthly/
  every_n/custom; daily protocol stored on protocol/accounts; weekly non-signal day skip.
* Scheduler: explicit Shanghai→host conversion (Shanghai/UTC/New York), stable deployment
  root, clean-environment probe, dry-run install/uninstall never modifies system, gate states
  (non-trading/before close/new/resume/already-completed/locked), 13-step isolated simulation
  13/13 pass.
* Observability: 17 run-state fields, health states/metrics, blocked propagation, trace spans
  stages daily_run/data_update/account/order/trade/settlement/report/audit, logs filters/errors,
  exporter interface, CLI.
* Runtime export: exactly 22 items, allowlist top-level keys, all banned patterns absent,
  synthetic/replay labelled (and FORWARD_PAPER relabel refused), oversized/missing/banned
  detection, diff/summary/CLI, read-only sources.
* Backup: online snapshots, manifest SHA-256 + SQLite integrity + table counts/hashes,
  corruption/tamper/missing detection, restore refusal for corrupted backups, isolated drill
  comparisons (accounts, cash, positions, orders, trades, NAV, ledger, daily run status,
  forward prediction count/hash/evaluations), retention report never auto-deletes, CLI.
* Dashboard/web API: overview answers 7 questions, all required operations panels present and
  populated/empty states, offline HTML, replay DEMO banner, 14 domain schemas with stable JSON
  schemas/units/null semantics, read-only hash invariance, pagination/filter/sort/time-range,
  forward vs replay separation.

## Residual risks / limitations (honest)

1. **Production 2026-12-30 execution pending**: code and tests are complete; real 2026-12-30
   data update, simulated fills, reconciliation and onward predictions require the real data
   publication and were not fabricated here.
2. **Real 60d/250d parity rerun pending**: production replay DBs/data were not read beyond the
   sanctioned runtime export preview. Two real execution-level gap causes (order sequence and
   per-order cash reservation) were fixed and proven on synthetic parity; factor/window
   boundary, no-churn/carry/rejection and dividend-vs-adj-factor differences remain documented
   as protocol-level causes requiring the coordinator's isolated copy rerun.
3. **Scheduler timezone on DST host**: explicit conversion is computed at plist generation with
   a DST warning; a host with DST would need re-generation across transitions or a
   Shanghai-time wrapper gate. Host macOS timezone is checked by `scheduler doctor`.
4. **Network probe**: `scheduler doctor` does not call external networks (provider retries are
   tested on real update attempts).
5. **Backup scope**: forward payload files referenced by observations are copied; paper
   replay DBs and research artifacts are not included in the default paper/forward/publisher
   snapshot set.
6. **Dashboard browser check**: headless Chrome was run on a sanitized view (holdings/trades/
   orders stripped); no Playwright package is installed in the environment.
7. **Web API**: schemas/query layer are read-only Python contracts; no HTTP server was added
   (by design).

## Discipline checks

* No production data/artifact writes during development; no broker/live orders; no timers
  installed; no force push.
* All synthetic data labelled `synthetic_test`; historical replay labelled `HISTORICAL_REPLAY`
  and never counted as forward evidence.
* Existing Phase 7 tests were preserved; OMS fix validated against accounting/OMS/pipeline/
  review-fix suites.
