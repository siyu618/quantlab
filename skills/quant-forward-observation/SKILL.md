---
name: quant-forward-observation
description: Phase 6/7 real forward observation ledger. Use to initialize/register frozen strategies, generate write-once predictions with protocol v3 persistence-time proof, auto-retrying evaluation lifecycle, report, audit and digest. Never mutate existing true forward records.
---
# quant-forward-observation

```bash
uv run quantlab forward init --json
uv run quantlab forward register --json
uv run quantlab forward status --json
uv run quantlab forward generate [--strategies id1,id2] [--protocol v3|v2] --json
uv run quantlab forward evaluate [--observation-id ID] --json
uv run quantlab forward report --json
uv run quantlab forward audit --json
uv run quantlab forward digest --json
```
Protocol v3 publishing: compute → immutable payload (`started_at`, `computed_at`, `payload_created_at`, `persistence_started_at`, `source_data_available_at`, `target_execution_time`) → atomic write + fsync → DB commit (provisional INCONCLUSIVE) → fresh-connection + file hash verify → real-clock `persistence_confirmed_at` → immutable confirmation record. TRUE_PROSPECTIVE only if `source_data_available_at <= computed_at <= persistence_confirmed_at < target_execution_time`; crossing open → BACKFILLED; crash/unconfirmed → INCONCLUSIVE (never backfilled). Legacy v1/v2 preserved with original hashes/classes; never upgraded.
Evaluation lifecycle: PENDING/WAITING_FOR_ENTRY/WAITING_FOR_EXIT/WAITING_FOR_DATA/PARTIALLY_EVALUATED/EVALUATED/BLOCKED/FAILED; only validated EVALUATED counts; attempts append-only; legacy INSUFFICIENT_DATA re-evaluable; v2 evaluation records unfilled cash/frozen positions/uncertainty range never silently renormalises.
State as of 2026-12-29: 9 TRUE_PROSPECTIVE records (signal 2026-12-29, target 2026-12-30 09:30 CST), 9 BACKFILLED legacy, 0 completed return evaluations (PENDING future: earliest legal evaluation 2026-12-31 after data update).

### Phase 7.1 additions
- Unified publisher: `quantlab prediction audit|list|verify|lineage`; grades LEGACY_V1/LEGACY_V2/PERSISTENCE_CONFIRMED_V3/UNVERIFIED/INVALID; original 9 stay LEGACY_V2; no retroactive upgrade; failed confirmation stays unverified.
- Forward summary in sanitized runtime export `docs/runtime/forward_summary.json`.


## Phase 8.3.2
- Runtime/deployment checks: `uv run quantlab ops version|doctor|status|verify|deploy [--dry-run|--apply]|rollback`; local deploy never git pull/reset, refuses active jobs/dirty tree, rolls back to preserved release; see `docs/RUNTIME_OPERATIONS.md`.
- Two forward tracks are always reported separately: legacy `forward.sqlite` (weekly account cadence) vs V3 daily observations (daily cadence); never merge counts.
- Benchmark authority: derived benchmark v2 restated fields; original placeholder rows immutable; 2026-12-31 reconciliation ERROR is truthful (stored legacy placeholders).
- Scheduler remains NOT_INSTALLED unless owner-authorized `--apply` + `QUANTLAB_ALLOW_TIMER_INSTALL=1`.
