# Phase 8 Gallery — Sanitized Screenshots

All images live in `docs/screenshots/phase8/` and were captured with real headless
Google Chrome against the running read-only server (`127.0.0.1:8787`) on
2026-12-30. **Provenance labels are visible inside every screenshot** via the
top-bar data-mode strip:

* **HISTORICAL_REPLAY** (amber strip, `60 个交易日`): simulated historical replay
  database — never forward evidence.
* **DEMO** (violet strip + `合成测试数据` badge): isolated synthetic dataset.
* **FORWARD_PAPER** (blue strip): real read-only state. Forward screenshots show
  pending/empty state only (no target tickers/weights); research/warehouse
  screenshots show metadata/aggregates only, no unpublished holdings, predictions
  or raw market bars.

No screenshot contains production holdings, prediction ticker lists, target
weights, credentials, absolute local paths or raw market data.

## Required screenshots

### Overview (light) — HISTORICAL_REPLAY 60d
![Overview light](screenshots/phase8/overview-light.png)

*Real historical replay database (simulated), 7 tradable accounts + 2 benchmarks;
KPI strip top 7 tradable only (¥5,960,364.08 vs ¥7,000,000 initial).*

### Overview (dark) — HISTORICAL_REPLAY 60d
![Overview dark](screenshots/phase8/overview-dark.png)

*Dark theme; same data; charts re-themed, red-up convention preserved.*

### Overview — real FORWARD_PAPER empty state
![Overview forward empty](screenshots/phase8/overview-forward-empty.png)

*Real read-only production state: 7 tradable accounts PENDING_START, total assets
¥7,000,000.00, returns `—` (not generated), honest empty chart state.*

### Paper Trading — HISTORICAL_REPLAY 60d
![Paper trading](screenshots/phase8/paper-trading.png)

*Accounts list: 7 paper + 2 theoretical benchmark accounts; simulated replay.*

### Paper positions — HISTORICAL_REPLAY 60d
![Paper positions](screenshots/phase8/paper-positions.png)

*211 simulated positions with backend filters, sorting, summary and CSV export.*

### Account detail — HISTORICAL_REPLAY 60d (P001)
![Account detail](screenshots/phase8/account-detail.png)

*NAV vs CSI500, KPI strip, positions/orders previews, attribution/risk/config tabs.*

### Forward Validation — real FORWARD_PAPER
![Forward validation](screenshots/phase8/forward-validation.png)

*Real forward observation ledger: 9 TRUE_PROSPECTIVE predictions, 0 valid realised
returns, 9 pending, 9 insufficient (legacy backfilled excluded); separation cards,
V1/V2/V3 grades, insufficient-sample warning, N/A cross-section panels.*

### Operations — real FORWARD_PAPER overview
![Operations](screenshots/phase8/operations.png)

*System health states, latest daily run (WAITING_FOR_DATA, step 2 blocked by
missing 2026-12-30 bars), scheduler **not installed**, latest valid backup, parity
PARTIAL, recent sanitized logs.*

### Operations — Execution Parity (real documented results)
![Operations parity](screenshots/phase8/operations-parity.png)

*L1–L10 matrix, independent reference vs legacy engine, 60d PASS / 250d independent
L1–L5 PARTIAL / legacy engine NOT full parity, before/after tables, disclosures.*

### Alpha Library — real registered factors
![Alpha library](screenshots/phase8/alpha-library.png)

*64 registered factors with 2016–2025 exploratory metrics, 11 family chips,
forward status NOT_VALIDATED, quality gate.*

### Factor detail — reversal_20 (real)
![Factor detail](screenshots/phase8/factor-detail.png)

*First sections of the 16-section factor detail with real screening metrics,
yearly Rank IC chart and linked paper.*

### Research Center — Hypotheses (real)
![Research](screenshots/phase8/research.png)

*Real hypotheses ledger: 7 refuted shown prominently, KPIs (49 studies, 91 gaps,
19 hypotheses, 9 pending forward validation, budget 30/60).*

### Experiments — real historical backtests
![Experiments](screenshots/phase8/experiments.png)

*84 historical exploratory + 4 historical validation runs, with links to real
forward and simulated accounts; never merged.*

### Papers — real registry
![Papers](screenshots/phase8/papers.png)

*6 registered papers with extraction/replication status, evidence counts, document
availability and comparison statuses.*

### Data Center — real warehouse metadata
![Data center](screenshots/phase8/data-center.png)

*Warehouse KPIs (5,584 stocks, 12,059,594 rows, 19 datasets, 2.31 GB/17.29 GB,
dv_e724ee24c92f) and dataset list with readiness.*

## Additional evidence screenshots

| Screenshot | Provenance | Shows |
|---|---|---|
| `paper-orders.png`, `paper-attribution.png` | HISTORICAL_REPLAY | order list / attribution tabs |
| `paper-positions-dark.png`, `alpha-library-dark.png`, `operations-parity-dark.png`, `overview-forward-empty-dark.png` | dark theme | dark contrast checks |
| `overview-en.png`, `paper-positions-en.png`, `forward-validation-en.png` | English UI | complete i18n layout |
| `factor-compare.png` | real research | correlation heatmap + honest N/A panels |
| `research-studies.png` | real research | studies list |
| `experiment-compare.png` | real historical | comparability warnings + diffs + NAV compare |
| `paper-detail.png` | real paper | original vs A-share results; prose formula fallback; evidence/limitations |
| `operations-pipeline.png`, `operations-scheduler.png` | real FORWARD_PAPER | 17-step pipeline detail; scheduler not installed |
| `settings.png`, `system-health.png` | real | appearance/read-only settings; health areas |
| `overview-1920.png` | HISTORICAL_REPLAY | 1920×1080 layout |
| `mobile-overview.png`, `mobile-positions.png` | HISTORICAL_REPLAY | 390×844 basic responsive layout |
| `demo-overview.png`, `demo-forward-validation.png`, `demo-data-market.png`, `demo-account-detail.png` | DEMO (synthetic) | populated demo states incl. synthetic K-line chart, forward charts |

## Reproduce screenshots

```bash
# with the read-only server running on 127.0.0.1:8787
cd web
NO_PROXY=127.0.0.1,localhost QL_BASE_URL=http://127.0.0.1:8787 \
  node e2e/capture.mjs docs ../docs/screenshots/phase8
```
