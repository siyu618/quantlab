# Phase 8.3.2 Gallery — Web Operations Center, Runtime, Forward Tracks & Notifications

Captured with Playwright + real Chrome (`web/e2e/capture_phase832.mjs`), at clean commit `ebf03f15d78c` (isolated clean deploy `CONSISTENT`; docs-only evidence commit follows).
Report: `docs/screenshots/phase8_3_2/_capture_report.json` — **31 unique screenshots,
56 DOM/visual checks, 0 failed**, all viewports `overflowX=0`.

* DEMO screenshots (`*-demo.png`) use the isolated synthetic DEMO server on
  `127.0.0.1:8792` (temp dirs). They contain no real data.
* REAL screenshots (`*-real.png`) use the isolated read-only FORWARD_PAPER server
  on `127.0.0.1:8790` serving a copy of production paper/forward/daily
  observation data with production `data/` read-only. They capture only pages
  without holdings/tickers and contain no local paths or credentials; benchmark
  placeholder rows and restatement labels are visible.

## Coverage matrix

| Page | DEMO 1440 | REAL 1440 | 390 | 1280 | 1920 | EN | Dark |
|---|---|---|---|---|---|---|---|
| Overview | `01-overview-1440-demo.png` | `09-overview-1440-real.png` | `15-overview-390-demo.png` | `15-overview-1280-demo.png` | `15-overview-1920-demo.png` | — | — |
| Paper Trading (accounts strip) | `02-paper-accounts-1440-demo.png` | — (holdings not captured) | — | — | — | — | — |
| Forward Validation (two tracks + V3 rows) | `03-forward-1440-demo.png` | `10-forward-1440-real.png` | `17-forward-390-demo.png` | `17-forward-1280-demo.png` | `17-forward-1920-demo.png` | `21-forward-1440-demo-en.png` | — |
| Operations — Runtime / Daily Ops / Data Integrity / Manifests | `04-operations-runtime-1440-demo.png` | `11-operations-runtime-1440-real.png` | `16-operations-runtime-390-demo.png` | `16-operations-runtime-1280-demo.png` | `16-operations-runtime-1920-demo.png` | `22-operations-runtime-1440-demo-en.png` | `20-operations-runtime-1440-demo-dark.png` |
| Operations — Forward Tracks tab | `05-operations-forward-1440-demo.png` | — | — | — | — | — | — |
| Operations — Overview | — | `12-operations-overview-1440-real.png` | `23-operations-overview-390-demo.png` | — | — | — | — |
| System Health | `06-health-1440-demo.png` | `13-health-1440-real.png` | `18-health-390-demo.png` | — | `18-health-1920-demo.png` | — | — |
| AI Assistant | `07-assistant-1440-demo.png` | — (real acceptance in `docs/acceptance/phase8_3_2_ai_acceptance.md`) | `19-assistant-390-demo.png` | — | `19-assistant-1920-demo.png` | — | — |
| Notification Center (bell panel, derived system notices) | `08-notifications-1440-demo.png` | `14-notifications-1440-real.png` | — | — | — | — | — |

## Key visual checks (from capture report)

* Overview: forward two-track strip (legacy vs V3) visible; historical benchmark
  placeholder restatement note visible on real data; derived benchmark view label
  `RESTATED_DERIVED_BENCHMARK_VIEW`; no holdings/positions table.
* Forward Validation: both `CONTINUOUS_PAPER_ACCOUNT_FORWARD` and
  `DAILY_FACTOR_OBSERVATION_V3` cards; V3 per-day rows show `2026-12-31 → 2027-01-04`
  with 9 pending; proof grade `PERSISTENCE_CONFIRMED_V3`; legacy per-day rows and
  provenance badges.
* Operations Runtime: loaded version, process-start commit, source HEAD, frontend
  build, consistency badge, restart-required, build id, data version, execution
  model, last daily run version evidence (`UNKNOWN (UNKNOWN)` — honestly not
  backfilled), deployment current/previous release, daily ops (`NOT_INSTALLED`,
  `NOT_ENABLED`, reconciliation, backup), data integrity placeholder table and
  warnings, run manifests with inferred/recorded provenance.
* System Health: runtime panel and both forward tracks above health areas.
* Notifications: real server shows derived non-persistent system notices
  (benchmark placeholders preserved; V3 daily observations pending 9) with a
  “System” badge; DEMO shows in-app notification panel.
* Responsive: 390/1280/1440/1920 have zero horizontal overflow; all Operations
  tabs are checked at 390; every clickable status reason popover is opened and
  asserted inside the viewport with zero horizontal overflow; DEMO overview and
  real operations render no `[object Object]`; English and dark theme rendered
  completely.
