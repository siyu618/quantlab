# Phase 8.3.2 Review — Draft (independent review A–D PENDING)

Status: **implementation worker self-review complete; independent reviewers
A (Runtime/DevOps), B (Quant/Accounting), C (Frontend/AI), D (Data/Security)
pending coordinator dispatch.** This draft records the implementation worker's
own verification and known residual risks; it is NOT an independent PASS.

## Scope reviewed by implementer

* Runtime identity process-start capture vs source HEAD vs frontend build;
  consistency states; health lazy-git fix; `ops version|doctor`.
* Deployment flow: dry-run, clean-tree guard, deploy lock, active-job/daily-lock
  refusal, foreign-port refusal, candidate smoke on isolated port, graceful
  SIGTERM stop (verified QuantLab `web` CLI only), preserved-release rollback
  without git reset, restart, verify; loopback proxy bypass.
* Benchmark authority: single canonical resolver reuse, restatement fields,
  capital-weighted aggregate daily return consistency across Web/CLI/tools/export.
* Forward summary: two independent tracks counted separately, legacy audit
  missed judged by weekly rebalance cadence, V3 daily observations visible.
* Scheduler ops CLI dry-run/refusal, `launchd_state`, daily backup + run manifest
  integration, single-instance lock idempotency/recovery.
* Web operations center / health / notifications panels; zh/en i18n; responsive
  visual QA 390/1280/1440/1920; dark & English.
* Run manifests immutability/inferred historical provenance; runtime export
  allowlist/sanitization; production DB protection.

## Self-review findings fixed during implementation

| # | Finding | Severity | Resolution |
|---|---|---|---|
| 1 | Deployer process matcher treated any command line containing `web` as a QuantLab web server; a shell running `ops deploy --port … && cd web` was SIGTERM'd during isolated testing (exit 144, stopped own shell + server). | P0 (local safety) | `is_quantlab_web_command` now requires the CLI subcommand immediately after global options to be exactly `web`; current process and parent are always excluded; unit test added (`test_quantlab_web_process_detection_is_strict_and_never_matches_shell_or_self`). Verified subsequent deploy stopped only the real server PID. |
| 2 | Loopback HTTP probes went through system HTTP(S)/SOCKS proxy env (`HTTP_PROXY`, `ALL_PROXY`), so candidate health polling always timed out. | P1 | Deployment HTTP helpers use `ProxyHandler({})` opener for loopback only. |
| 3 | Runtime smoke `release_id_match` relied on `release_dir`, which is stripped by sanitization before Web/API exposure. | P1 | Smoke compares `deploy_id` (retained) or release dir name; verified on isolated deploy. |
| 4 | Active-jobs check queried non-existent `created_at` column on `assistant.sqlite.jobs`. | P1 | Uses `submitted_at` (or `created_at` fallback) from `PRAGMA table_info`. |
| 5 | Rollback/restart did not propagate `QUANTLAB_SOURCE_ROOT` so restored release reported `UNKNOWN` consistency. | P2 | Restore/restart derive workspace root from release `source_repo` or repo default. |
| 6 | Web benchmark aggregate daily return used `daily_pnl / initial_capital`, inconsistent with capital-weighted portfolio return for day 2 (`0.4233%` vs `0.4257%`). | P1 (Quant) | Aggregate uses `total_equity_t / total_equity_{t-1} − 1` with explicit basis; matches benchmark authority and overview/tools/export. |
| 7 | English topbar overflowed 44px at 1440 due to detailed status block breakpoint; freshness label still required at 1440 by existing E2E. | P2 | Detailed block moved to ≥1540px; compact freshness + date block (ordered first) used at 1280–1539; E2E 28/28 pass and capture overflow 0. |
| 8 | TrackCard long `data_version` list wrapped/overflowed; legacy provenance rendered raw JSON. | P2 | `break-all` + concise frozen counts on provenance badges. |
| 9 | DEMO overview/forward summary lacked embedded two-track data → new panels absent in DEMO. | P2 | DEMO responses include synthetic two tracks labelled `SYNTHETIC_DEMO`. |

## Independent review checklist for A–D

### A — Runtime / DevOps
* `runtime_identity` process capture really immutable; no lazy git; states
  correct for dirty/source-ahead/frontend mismatch/diverged.
* Deploy flow never stops non-QuantLab process; lock; active job refusal; clean
  tree requirement; rollback preserves previous release; no git reset/pull;
  candidate isolated; release metadata; runbook commands correct.
* Scheduler dry-run/owner authorization; NOT_INSTALLED truthful.

### B — Quant / Accounting
* Benchmark authority reuses canonical resolver only; placeholder restatement
  correct on real 2026-12-31 (B001 0.986717→1.005853, B002 1.004216→1.025369,
  cumulative +2.536861%, 7 accounts 7,000,000→6,961,765.79→6,991,399.56,
  capital-weighted +0.425665%, excess arithmetic −1.680767% / geometric
  −1.646093%).
* Reconciliation on 12-31 ERROR is truthful due to immutable placeholder-
  contaminated stored rows; confirm no suppression expected.
* Forward counts separation (legacy 18/14/4/6 vs V3 18/9/9) and missed cadence.

### C — Frontend / AI
* Operations/Health/Forward/Overview/Notifications panels accuracy & zh/en/dark;
  screenshots no real holdings/tickers/private paths.
* AI acceptance 10 questions real tool calls (40), answers accurate and honest
  about loaded version/NOT_INSTALLED/unknown historical version/pending V3.
* Existing E2E 28 pass; Vitest 55 pass; typecheck/lint/build.

### D — Data / Security
* No production DB writes; hashes/mtimes unchanged; production 8787 untouched.
* Runtime export allowlist/sanitization verify; no paths/secrets/tickers/SQLite.
* Web read-only guarantees unchanged; new endpoints read-only; notifications
  `system_notices` derived without DB writes; loopback only; no broker/live.

## Residual risks / known issues

1. **Real 2026-12-31 independent reconciliation reports ERROR** because the
   original immutable ledger stored placeholder-contaminated benchmark NAV/PnL
   and PAPER `benchmark_nav` (stored 1.021064 vs derived 1.025369). This is
   surfaced honestly; a future separately authorized restatement/migration is
   required if a PASS reconciliation is desired without suppressing alerts.
2. **Final production 8787 deployment not performed** (coordinator pending);
   current production process still old code `9001082` and health will now
   correctly report loaded commit vs source HEAD once new code is deployed.
3. **Scheduler not installed/enabled**; unattended daily automation is available
   as a runbook but not active (requires owner authorization).
4. Historical daily-run code versions remain `UNKNOWN` (never fabricated).
5. Isolated real screenshots were captured from an `--allow-dirty` branch build
   at commit `4fd3223` (disclosed); clean production deploy after merge will show
   the merged commit.
6. AI acceptance model answers can contain minor wording inaccuracies; stored
   verbatim (secrets scrubbed), tool calls are fully recorded.
