# Phase 8.3 Gallery — AI Assistant & Job Center

All screenshots were captured with real Chrome (Playwright) against an isolated **DEMO**
server (`uv run quantlab web --demo --port 8792`, temporary data/artifacts directories,
Mock runtime) — **synthetic demo data only**, no production holdings, orders, predictions
or private paths. The capture script seeds two clearly labelled synthetic DEMO job
fixtures (`scripts/seed_phase83_capture_demo.py`) for the Job Center/DAG/tool-call and
running-state shots; every fixture row is marked `DEMO` / `synthetic_demo`.

Captured 2026-12-31 by `web/e2e/capture_phase83.mjs` covering 1440×900 (zh light),
1440×900 dark, 1440×900 English, 1920×1080, 1280×800 and 390×844:
**26 screenshots, 26 unique SHA-256 hashes, 0 console/page errors, `overflowX=0` on all
page shots, 28/28 capture assertions passed** (`docs/screenshots/phase8_3/_capture_report.json`).
`11-job-timeline.png` is a distinct timeline-panel element crop (not a duplicate of the
job-detail page). Real production acceptance evidence is in `docs/PHASE8_3_RESULTS.md`
and `docs/acceptance/first_day_pnl_analysis.md`.

## 1440 × 900 (zh, light)

### 1. Overview with AI Research Briefing (facts untruncated)
![01 assistant overview](screenshots/phase8_3/01-assistant-overview.png)

### 2. Assistant panel open (non-modal, main content shrinks; no false context banner)
![02 assistant panel open](screenshots/phase8_3/02-assistant-panel-open.png)

### 3. Streaming response (localized status row, no raw progress codes)
![03 assistant streaming](screenshots/phase8_3/03-assistant-streaming.png)

### 4. Tool calling (collapsible tool card expanded with parameters)
![04 assistant tool calling](screenshots/phase8_3/04-assistant-tool-calling.png)

### 5. PnL analysis answer (DEMO synthetic; summary, Markdown table, citations)
![05 assistant pnl analysis](screenshots/phase8_3/05-assistant-pnl-analysis.png)

### 6. Research plan card (validation/compilation, limitations, cost model)
![06 assistant research plan](screenshots/phase8_3/06-assistant-research-plan.png)

### 7. Waiting for user — plan pending (Execute / Modify / Cancel visible)
![12 waiting for user plan](screenshots/phase8_3/12-waiting-for-user-plan.png)

### 8. Job Center list (counts, filters, seeded DEMO jobs clearly labelled)
![09 job center](screenshots/phase8_3/09-job-center.png)

### 9. Job Detail — full page (status, resources, artifacts, timeline, logs, tool calls, DAG stage/node pills)
![10 job detail](screenshots/phase8_3/10-job-detail.png)

### 10. Job Timeline panel (distinct element crop of the timeline panel)
![11 job timeline](screenshots/phase8_3/11-job-timeline.png)

### 11. Waiting for user job (banner, progress <100%, cancel/notification)
![13 job waiting for user](screenshots/phase8_3/13-job-waiting-for-user.png)

### 12. Notification Center (all/unread, action highlight, mark read/all)
![14 notification center](screenshots/phase8_3/14-notification-center.png)

### 13. Fullscreen AI Workspace (`/assistant`, 1440: history rail + chat; right status rail at ≥1536)
![08 assistant fullscreen](screenshots/phase8_3/08-assistant-fullscreen.png)

### 14. Account context attached (localized display name, clean context card)
![15 assistant account context](screenshots/phase8_3/15-assistant-account-context.png)

### 15. Factor context attached
![16 assistant factor context](screenshots/phase8_3/16-assistant-factor-context.png)

## Dark / English (1440 × 900)

### 16. Dark mode
![17 assistant dark](screenshots/phase8_3/17-assistant-dark.png)

### 17. English UI (English Mock answer and localized chrome)
![18 assistant english](screenshots/phase8_3/18-assistant-english.png)

## Additional viewport sizes

### 18. 1920 × 1080 — Assistant panel open (KPIs untruncated)
![19 assistant 1920](screenshots/phase8_3/19-assistant-1920x1080.png)

### 19. 1920 × 1080 — Job Center
![20 job center 1920](screenshots/phase8_3/20-job-center-1920x1080.png)

### 20. 1280 × 800 — Assistant panel
![21 assistant 1280](screenshots/phase8_3/21-assistant-1280x800.png)

### 21. 1280 × 800 — Fullscreen workspace
![27 workspace 1280](screenshots/phase8_3/27-workspace-1280x800.png)

### 22. 390 × 844 — Assistant overlay drawer (language toggle visible, DEMO mode readable)
![22 assistant narrow](screenshots/phase8_3/22-assistant-narrow-390x844.png)

### 23. 390 × 844 — Notification popover (fits inside viewport)
![28 notification 390](screenshots/phase8_3/28-notification-390x844.png)

### 24. 390 × 844 — Fullscreen workspace (chat first, composer reachable)
![24 workspace 390](screenshots/phase8_3/24-workspace-390x844.png)

### 25. 390 × 844 — Job Center list (scroll hint, wrapped waiting banner, zero overflow)
![25 jobs 390](screenshots/phase8_3/25-jobs-390x844.png)

### 26. Job Detail — running state (seeded DEMO fixture, progress and elapsed time)
![26 job running detail](screenshots/phase8_3/26-job-running-detail.png)
