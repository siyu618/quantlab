# QuantLab Web Workspace

QuantLab Web Workspace is the Phase 8 read-only web product of QuantLab — an
AI-native quantitative research workspace. It exposes the real local production
state (data warehouse, paper trading, forward observation ledger, research
artifacts, papers and operations) through a FastAPI read-only API and a Chinese-
first / English React UI.

## At a glance

* **Default mode:** `FORWARD_PAPER` — real read-only production state. Today the 7
  tradable paper accounts are `PENDING_START` (total simulated assets
  ¥7,000,000.00 = 7 × ¥1,000,000 initial capital, 2 theoretical benchmarks
  excluded; 0 orders/trades; returns `—`); the forward ledger has 9
  TRUE_PROSPECTIVE pending predictions and 9 BACKFILLED legacy
  `INSUFFICIENT_DATA` evaluations → **0 valid realised returns**.
* **Other modes:** `HISTORICAL_REPLAY` (60d / 250d replay DB, labelled simulated
  history, never forward evidence) and `DEMO` (isolated synthetic dataset,
  labelled DEMO / 合成测试数据, never reads production DBs).
* **Pages:** Overview, Paper Trading (7 tabs), Forward Validation, Research Center
  (6 tabs), Alpha Library (64 factors + compare + 16-section detail + Phase 6
  alpha candidates), Experiments (compare), Papers (KaTeX, original vs A-share
  results, controlled PDF), Data Center (8 tabs incl. read-only K-line query),
  Operations (7 tabs incl. 17-step pipeline, scheduler, logs, health, backups,
  L1–L10 parity), Settings, System Health, global search palette.
* **Safety:** strictly read-only; `127.0.0.1` only; no writes, no SQL/path
  endpoints; production DB hash-verified unchanged; SQLite read-only URI handles
  unmerged WAL correctly; CSP + sanitisation for untrusted text.

## Start

```bash
uv sync
cd web && npm ci && npm run build && cd ..
uv run quantlab --data-dir /path/to/data --artifacts-dir /path/to/artifacts web
# → http://127.0.0.1:8787
uv run quantlab web doctor
```

## Documentation map

| Document | Content |
|---|---|
| `PHASE8_DESIGN.md` | Product design, brand/design system, IA, modes, page design, counting fixes |
| `PHASE8_DATA_MAPPING.md` | Every page/field → real data source or explicit N/A |
| `WEB_ARCHITECTURE.md` | Backend/frontend architecture, read-only guarantees, cache, CLI |
| `WEB_API.md` | Full `/api/v1` reference, envelopes, errors, examples |
| `WEB_USER_GUIDE.md` | End-user guide, modes, pages, deep links, troubleshooting |
| `WEB_PERFORMANCE.md` | Measured API + real-browser timings, cache & concurrency |
| `WEB_VISUAL_REVIEW.md` | Two visual QA rounds, findings and fixes, coverage matrix |
| `PHASE8_GALLERY.md` | Sanitized screenshots with provenance labels |
| `PHASE8_RESULTS.md` | Results, tests, real-data verification, 22 acceptance answers |
| `PHASE8_REVIEW.md` | Self-review findings, fixes and residual limitations |
| `PHASE8_PROGRESS.md` | Build progress log |
