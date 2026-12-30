# Phase 8 Progress — QuantLab Web Workspace

Status: **COMPLETE** (2026-12-30). Latest entry at top.

## Final status

- **DONE** Runtime-export forward counting fix (`src/quantlab/operations/runtime_export.py`):
  `count_forward_outcomes` splits predictions/evaluations/valid returns/pending/
  waiting/failed; valid realised return requires TRUE_PROSPECTIVE + EVALUATED +
  finite plausible return + no duplicate conflicts; legacy INSUFFICIENT_DATA &
  BACKFILLED excluded. 9 split metrics in export (26 items), tests updated (+1
  counting unit test), `docs/runtime/*` regenerated, `runtime verify` ok.
- **DONE** Backend: FastAPI app (`src/quantlab/web/`), 9 routers (~70 endpoints),
  11 services, Pydantic schemas, read-only SQLite URI (immutable only when no
  unmerged WAL), fingerprint TTL cache, security headers, error envelopes,
  read-only method guard, controlled PDF, demo dataset, parity reference.
- **DONE** CLI: `quantlab web [--port 8787] [--dev] [--demo] [--mode] [--replay-window]`
  and `quantlab web doctor [--json]`; binds 127.0.0.1 only.
- **DONE** Frontend (`web/`): React 18 + TS + Vite 6 + Tailwind 3 + TanStack
  Query/Table + ECharts (lazy) + KaTeX + Lucide; complete zh/en; light/dark/system;
  red-up/green-down switch; 18 routes; command palette; skeleton/empty/error/retry;
  URL-persisted filters/tabs/detail IDs; CSV export; responsive topbar/sidebar.
- **DONE** Frontend tests: Vitest/RTL 24 passed; typecheck clean; ESLint 0 errors
  (67 warnings); production build served by FastAPI.
- **DONE** Backend tests: pytest full suite 554 passed / 2 skipped (556 collected;
  baseline 541 passed + 1 skipped); real-gated integration test passes with
  `QUANTLAB_PHASE8_REAL_ROOT` (1 passed); ruff clean.
- **DONE** Playwright E2E: 9/9 passed (real Chrome; navigation, mode switch,
  command palette search, account/strategy detail, factor search/detail/compare,
  research drawers, KaTeX paper, experiments compare, loading/error/retry/empty,
  theme/language/convention).
- **DONE** Visual QA two rounds (real Chrome): 13 pages × 1440/1920/1280 + dark +
  en + mobile 390 + replay 60d/250d + demo + empty/error states; 26 issues fixed;
  final overflow scan 0; 39 sanitized screenshots under `docs/screenshots/phase8/`.
- **DONE** Performance measured (real HTTP + real Chrome): warm API P95 max
  90.72 ms (<300 ms target), complex aggregate P95 max 48.58 ms (<2 s), homepage
  ready 1.41 s cold / ~0.60 s warm (<2 s target); cold slow paths disclosed
  (`operations_overview` 3.28 s, `data_overview` 1.04 s); cache invalidation and
  reader/writer non-blocking verified.
- **DONE** Production read-only verification: 6 production DB SHA-256 hashes
  identical before/after all activity; `-wal` 0 bytes; production forward state
  honest empty/pending (`7,000,000.00` assets, 0 orders/trades, 0 valid realised
  returns).
- **DONE** Docs: `PHASE8_DESIGN.md`, `PHASE8_PROGRESS.md`, `PHASE8_RESULTS.md`,
  `PHASE8_REVIEW.md`, `PHASE8_DATA_MAPPING.md`, `WEB_WORKSPACE.md`,
  `WEB_ARCHITECTURE.md`, `WEB_API.md`, `WEB_USER_GUIDE.md`,
  `WEB_VISUAL_REVIEW.md`, `WEB_PERFORMANCE.md`, `PHASE8_GALLERY.md`;
  README/AGENTS/CLAUDE and skills updated (`skills/quant-web-workspace/`).
- **NOTE** No realised forward returns exist yet (target-day data/evaluation
  pending); 2026-12-30 production bars not yet published at final verification.
  Do not fabricate; the UI shows waiting/pending states.

## Earlier checkpoint

- **DONE** (session 1) backend package, runtime export fix, CLI web command; API
  smoke-tested in all modes; first commit `3f04dc6`; subsequent module commits.
