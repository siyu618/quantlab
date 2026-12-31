# Phase 8.3.1 Gallery — Paper Integrity & AI Performance UI

Captured 2026-12-31 with real Chrome (Playwright) by `web/e2e/capture_phase831.mjs`.
Raw report: `docs/screenshots/phase8_3_1/_capture_report.json` —
**17 screenshots, 17 unique SHA-256, 0 console/page errors, `overflowX=0` on all page shots,
46/46 capture assertions passed.**

Two isolated servers were used (production 8787 untouched):
- **DEMO** (`--demo`, temp data/artifacts, Mock runtime): synthetic data only, labelled
  `DEMO` / `合成测试数据`; screenshots 01–14 show the new benchmark/accounting/execution/
  attribution/AI-performance UI using synthetic demo values (clearly marked
  `SYNTHETIC_DEMO`).
- **FORWARD_PAPER read-only copy** (production `data/` read-only + temporary copy of
  `paper.sqlite`/`forward.sqlite` under `/tmp`, temp assistant runtime): screenshots 15–17
  show real 2026-12-30 aggregate benchmark/accounting/attribution values. No raw holdings,
  position/ticker lists or private paths are included; the attribution shot 17 is a panel
  element crop above the per-symbol table.

Coverage: 390×844, 1280×800, 1440×900, 1920×1080; zh + en; light + dark; DEMO and
FORWARD_PAPER distinct labels/status; KPI/benchmark value truncation checked.

## DEMO synthetic (1440×900 zh light unless noted)

### 1. Overview — benchmark & accounting strip (`SYNTHETIC_DEMO`)
![01 overview 1440](screenshots/phase8_3_1/01-overview-1440.png)

### 2. Paper Trading › Accounts — benchmark strip, benchmark/excess columns
![02 paper accounts 1440](screenshots/phase8_3_1/02-paper-accounts-1440.png)

### 3. Paper Trading › Trades — execution audit strip, V2 fields, expandable trade detail
![03 trades audit detail 1440](screenshots/phase8_3_1/03-trades-audit-detail-1440.png)

### 4. Attribution — DEMO synthetic additive v2 components, cost breakdown, benchmark-relative view (synthetic values; real evidence is screenshot 17)
![04 attribution granular 1440](screenshots/phase8_3_1/04-attribution-granular-1440.png)

### 5. Account Detail › Reconciliation — independent reconciliation section
![05 account recon 1440](screenshots/phase8_3_1/05-account-recon-1440.png)

### 6. AI Assistant — streaming elapsed timer, completed steps, provenance strip, stop
![06 assistant streaming 1440](screenshots/phase8_3_1/06-assistant-streaming-1440.png)

### 7. AI Assistant — answer + provenance/quality strip
![07 assistant answer 1440](screenshots/phase8_3_1/07-assistant-answer-1440.png)

### 8. Dark mode
![08 overview dark 1440](screenshots/phase8_3_1/08-overview-dark-1440.png)

### 9. English UI
![09 overview en 1440](screenshots/phase8_3_1/09-overview-en-1440.png)

### 10. 1920×1080 Overview
![10 overview 1920](screenshots/phase8_3_1/10-overview-1920.png)

### 11. 1280×800 Overview
![11 overview 1280](screenshots/phase8_3_1/11-overview-1280.png)

### 12. 390×844 Overview
![12 overview 390](screenshots/phase8_3_1/12-overview-390.png)

### 13. 390×844 Trades (audit/table scroll within panel; page overflow 0)
![13 trades 390](screenshots/phase8_3_1/13-trades-390.png)

### 14. 390×844 Attribution (granular components wrap; page overflow 0)
![14 attribution 390](screenshots/phase8_3_1/14-attribution-390.png)

## FORWARD_PAPER real read-only snapshot (1440×900 zh light)

### 15. Overview — READY benchmark open_to_close, PASS accounting (9 preserved placeholder warnings), derived view label
![15 overview forward paper 1440](screenshots/phase8_3_1/15-overview-forward-paper-1440.png)

### 16. Account P005 — exact ledger equity 1,005,581.59, benchmark/excess and accounting PASS
![16 account p005 forward paper 1440](screenshots/phase8_3_1/16-account-p005-forward-paper-1440.png)

### 17. P005 attribution panel — FIRST_DAY_OPEN_BUILD components + benchmark-relative returns (element crop, no per-symbol rows)
![17 attribution p005 forward panel](screenshots/phase8_3_1/17-attribution-p005-forward-panel.png)
