# Phase 8 Gallery — Sanitized Screenshots

All **39** images live in `docs/screenshots/phase8/` and were regenerated with real headless
Google Chrome against the running read-only server (`127.0.0.1:8787`) on **2026-12-30**
(final round-4 polish build after technical + visual review fixes; screenshots
were recaptured after the final code commit so `operations.png`/`system-health.png`
show the matching `code_version`). Every one of the 39 files is embedded below —
there are no un-embedded images.

**Provenance labels are visible inside every screenshot** via the top-bar data-mode strip:

* **HISTORICAL_REPLAY** (amber strip, `60 个交易日`): simulated historical replay database — never forward evidence.
* **DEMO** (violet strip + `合成测试数据` badge): isolated synthetic dataset.
* **FORWARD_PAPER** (blue strip): real read-only production state. Forward/paper screenshots show pending/empty state only (no target tickers/weights); research/warehouse screenshots show metadata/aggregates only, no unpublished holdings, predictions or raw market bars.

No screenshot contains production holdings, prediction ticker lists, target weights, credentials, absolute local paths or raw market data.

Capture log: all 39 images reported `overflowX=0` and no console/page errors.

## All 39 screenshots

### Account detail — HISTORICAL_REPLAY 60d (P001)

![Account detail — HISTORICAL_REPLAY 60d (P001)](screenshots/phase8/account-detail.png)

*`account-detail.png` — NAV vs CSI500, 8-cell KPI strip, compact positions/orders previews, attribution/risk/recon/config tabs; URL-persisted tab/range.*

### Alpha Library (dark)

![Alpha Library (dark)](screenshots/phase8/alpha-library-dark.png)

*`alpha-library-dark.png` — Dark theme factor table.*

### Alpha Library — real registered factors

![Alpha Library — real registered factors](screenshots/phase8/alpha-library.png)

*`alpha-library.png` — 64 registered factors, 11 family chips, exploratory metrics, NOT_FORWARD_VALIDATED, quality gate; localized summary line.*

### Data Center — real warehouse metadata

![Data Center — real warehouse metadata](screenshots/phase8/data-center.png)

*`data-center.png` — Warehouse KPIs (5,584 stocks, 12,059,594 rows, 19 datasets, 2.31 GB/17.29 GB, dv_e724ee24c92f); datasets table fits at 1440/1280 with 更新时间 visible, combined rows/files and date-range cells, localized groups.*

### DEMO Account detail (synthetic)

![DEMO Account detail (synthetic)](screenshots/phase8/demo-account-detail.png)

*`demo-account-detail.png` — Synthetic D001 account detail; KPI strip and previews fit.*

### DEMO Data Center market chart (synthetic)

![DEMO Data Center market chart (synthetic)](screenshots/phase8/demo-data-market.png)

*`demo-data-market.png` — Synthetic OHLCV K-line + MA + volume; data version KPI wraps cleanly.*

### DEMO Forward validation (synthetic)

![DEMO Forward validation (synthetic)](screenshots/phase8/demo-forward-validation.png)

*`demo-forward-validation.png` — Synthetic demo forward ledger with charts populated; never forward evidence.*

### DEMO Overview (synthetic)

![DEMO Overview (synthetic)](screenshots/phase8/demo-overview.png)

*`demo-overview.png` — Isolated synthetic demo: 2 tradable + 2 benchmark accounts; KPI sub-label matches 2 tradable accounts; violet DEMO strip + synthetic badge.*

### Experiment compare — real historical runs

![Experiment compare — real historical runs](screenshots/phase8/experiment-compare.png)

*`experiment-compare.png` — Comparability warnings localized, distinct NAV series colours, metric formatting (counts as integers), null → —, parameter diff unclipped, breadcrumb 对比.*

### Experiments — real historical backtests

![Experiments — real historical backtests](screenshots/phase8/experiments.png)

*`experiments.png` — 84 historical exploratory + 4 historical validation runs; all columns including 成交数/产物 fit at 1440 and 1280; readable run IDs and short layer badges.*

### Factor compare — reversal_20 vs momentum_20

![Factor compare — reversal_20 vs momentum_20](screenshots/phase8/factor-compare.png)

*`factor-compare.png` — Localized correlation heatmap (numeric labels, no NaN), pairwise table, N/A panels with reasons, distinct yearly-IC series colours.*

### Factor detail — reversal_20 (real)

![Factor detail — reversal_20 (real)](screenshots/phase8/factor-detail.png)

*`factor-detail.png` — First sections of the factor detail with real screening metrics, localized notes, yearly/monthly Rank IC charts.*

### Forward Validation (English)

![Forward Validation (English)](screenshots/phase8/forward-validation-en.png)

*`forward-validation-en.png` — Complete English forward page.*

### Forward Validation — real FORWARD_PAPER

![Forward Validation — real FORWARD_PAPER](screenshots/phase8/forward-validation.png)

*`forward-validation.png` — Real ledger: 9 TRUE_PROSPECTIVE pending, 9 BACKFILLED legacy INSUFFICIENT_DATA, 0 valid realised returns; localized separation/proof-grade descriptions; N/A cross-section panels with reason.*

### Mobile 390×844 — Overview (HISTORICAL_REPLAY)

![Mobile 390×844 — Overview (HISTORICAL_REPLAY)](screenshots/phase8/mobile-overview.png)

*`mobile-overview.png` — Responsive layout; chart title stays on one line with controls wrapping; KPI strips collapse; zero horizontal overflow.*

### Mobile 390×844 — Paper positions

![Mobile 390×844 — Paper positions](screenshots/phase8/mobile-positions.png)

*`mobile-positions.png` — Responsive filter bar and scrollable table; zero horizontal overflow.*

### Operations — Parity (dark)

![Operations — Parity (dark)](screenshots/phase8/operations-parity-dark.png)

*`operations-parity-dark.png` — Dark theme parity view.*

### Operations — Execution Parity (real documented results)

![Operations — Execution Parity (real documented results)](screenshots/phase8/operations-parity.png)

*`operations-parity.png` — Localized scope banner, engine cards, regression cards (60d PASS / 250d independent L1–L5 PARTIAL / legacy NOT_FULL_PARITY), L1–L10 matrix, before/after tables, root causes, disclosures.*

### Operations — Pipeline detail (real)

![Operations — Pipeline detail (real)](screenshots/phase8/operations-pipeline.png)

*`operations-pipeline.png` — 17-step timeline with localized step names (raw name in title/tooltip) and step detail JSON.*

### Operations — Scheduler (real FORWARD_PAPER)

![Operations — Scheduler (real FORWARD_PAPER)](screenshots/phase8/operations-scheduler.png)

*`operations-scheduler.png` — Not installed banner, configured vs actual state, doctor checks (localized names, raw code in title), localized statuses, horizontally scrollable raw log tail.*

### Operations — real FORWARD_PAPER overview

![Operations — real FORWARD_PAPER overview](screenshots/phase8/operations.png)

*`operations.png` — Health states, latest daily run (2026-12-30 WAITING_FOR_DATA; 2026-12-29 COMPLETED), scheduler not installed, latest valid backup (hash-only verification), parity PARTIAL, sanitized logs.*

### Overview — 1920×1080

![Overview — 1920×1080](screenshots/phase8/overview-1920.png)

*`overview-1920.png` — Wide layout; 7-column KPI strip, charts and ranking.*

### Overview (dark) — HISTORICAL_REPLAY 60d

![Overview (dark) — HISTORICAL_REPLAY 60d](screenshots/phase8/overview-dark.png)

*`overview-dark.png` — Dark theme; charts re-themed, red-up convention preserved.*

### Overview (English) — HISTORICAL_REPLAY 60d

![Overview (English) — HISTORICAL_REPLAY 60d](screenshots/phase8/overview-en.png)

*`overview-en.png` — Complete English UI; compact KPI labels, no mixed-locale compact numbers.*

### Overview — real FORWARD_PAPER pending (dark)

![Overview — real FORWARD_PAPER pending (dark)](screenshots/phase8/overview-forward-empty-dark.png)

*`overview-forward-empty-dark.png` — Dark theme pending state.*

### Overview — real FORWARD_PAPER pending state

![Overview — real FORWARD_PAPER pending state](screenshots/phase8/overview-forward-empty.png)

*`overview-forward-empty.png` — Real read-only production state: 7 tradable accounts PENDING_START, total assets ¥7,000,000.00, returns `—` (not generated), honest empty chart state.*

### Overview (light) — HISTORICAL_REPLAY 60d

![Overview (light) — HISTORICAL_REPLAY 60d](screenshots/phase8/overview-light.png)

*`overview-light.png` — Simulated replay DB, 7 tradable accounts + 2 benchmarks; KPI strip aggregates tradable-only (¥5,960,364.08 vs ¥7,000,000 initial); range 3M.*

### Paper attribution — HISTORICAL_REPLAY 60d (P001)

![Paper attribution — HISTORICAL_REPLAY 60d (P001)](screenshots/phase8/paper-attribution.png)

*`paper-attribution.png` — Daily P&L decomposition, non-additive views, per-symbol table (symbol + name/industry stacked, all 8 columns fit) and industry contribution.*

### Paper detail — real paper (Jegadeesh–Titman 1993)

![Paper detail — real paper (Jegadeesh–Titman 1993)](screenshots/phase8/paper-detail.png)

*`paper-detail.png` — Original vs A-share results separated; plain-text formula fallback scrolls horizontally; capability gaps show — when empty; localized labels.*

### Paper orders — HISTORICAL_REPLAY 60d

![Paper orders — HISTORICAL_REPLAY 60d](screenshots/phase8/paper-orders.png)

*`paper-orders.png` — Order list with localized order statuses (REJECTED = 已拒绝 distinct from hypothesis 已证伪) and detail drawer support.*

### Paper positions (dark)

![Paper positions (dark)](screenshots/phase8/paper-positions-dark.png)

*`paper-positions-dark.png` — Dark theme positions table.*

### Paper positions (English)

![Paper positions (English)](screenshots/phase8/paper-positions-en.png)

*`paper-positions-en.png` — English UI positions table.*

### Paper positions — HISTORICAL_REPLAY 60d

![Paper positions — HISTORICAL_REPLAY 60d](screenshots/phase8/paper-positions.png)

*`paper-positions.png` — 211 simulated positions with backend filters, sorting, summary and guarded CSV export (BOM, 10,000-row cap).*

### Paper Trading — HISTORICAL_REPLAY 60d accounts

![Paper Trading — HISTORICAL_REPLAY 60d accounts](screenshots/phase8/paper-trading.png)

*`paper-trading.png` — 7 paper + 2 theoretical benchmark accounts; simulated replay; cash ratio and risk state columns visible at 1440.*

### Papers — real registry

![Papers — real registry](screenshots/phase8/papers.png)

*`papers.png` — 6 registered papers; readable middle-ellipsis IDs, compact sample periods (`1963-07→2000-12`), localized extraction badges, 2-line journal, all 9 columns fit at 1440/1280 zh+en.*

### Research — Studies list (real)

![Research — Studies list (real)](screenshots/phase8/research-studies.png)

*`research-studies.png` — Compact studies table with visible updated timestamp (MM-DD HH:mm, full value in tooltip) and localized zh KPI sublabels (已支持/已证伪/证据不足).*

### Research Center — Hypotheses (real)

![Research Center — Hypotheses (real)](screenshots/phase8/research.png)

*`research.png` — Hypotheses ledger: 7 refuted with distinct REJECTED sub-caption, KPIs, budget 30/60.*

### Settings (real)

![Settings (real)](screenshots/phase8/settings.png)

*`settings.png` — Appearance/theme/language/colour-convention previews use static per-option colours; self-hosted `/api/docs` link; localized labels.*

### System Health (real)

![System Health (real)](screenshots/phase8/system-health.png)

*`system-health.png` — Health areas with localized labels/reasons, metrics, section states.*

## Reproduce screenshots

```bash
# with the read-only server running on 127.0.0.1:8787
cd web
NO_PROXY=127.0.0.1,localhost QL_BASE_URL=http://127.0.0.1:8787 \
  node e2e/capture.mjs docs ../docs/screenshots/phase8
```
