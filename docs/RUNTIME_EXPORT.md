# Sanitized Runtime Export (7.1.6)

Module: `src/quantlab/operations/runtime_export.py`. CLI:

```bash
uv run quantlab runtime export --out-dir docs/runtime [--layer FORWARD_PAPER|HISTORICAL_REPLAY|SYNTHETIC_TEST] [--json]
uv run quantlab runtime verify --dir docs/runtime [--json]
uv run quantlab runtime summary --dir docs/runtime [--json]
uv run quantlab runtime diff --left DIR_OR_JSON --right DIR_OR_JSON [--json]
```

Sources are opened read-only (SQLite `mode=ro`; DataStore constructed without `init()`).
The production export in this repo (`docs/runtime/`) was generated read-only with:

```bash
uv run quantlab --data-dir "$HOME/quantlab/data" \
  --artifacts-dir "$HOME/quantlab/artifacts" \
  runtime export --out-dir docs/runtime --json
```

## Outputs

* `docs/runtime/latest.json`, `latest.md`
* `docs/runtime/daily/YYYY-MM-DD.json`, `.md`
* `docs/runtime/forward_summary.json`
* `docs/runtime/account_summary.json`
* `docs/runtime/health_summary.json`
* `docs/runtime/dashboard_preview.png` — dedicated sanitized PIL preview of aggregate KPIs and
  normalized account NAV bars (not a screenshot of a holdings page)
* `docs/runtime/screenshots/dashboard_overview_1440.png` — headless-Chrome screenshot of the
  sanitized dashboard overview (`scripts/browser_check_dashboard.py`; holdings/trades/orders
  stripped before rendering)

## 26 required summary items

`schema_version, layer, data_version, latest_trading_day, latest_stock_date,
latest_index_date, data_readiness, daily_run_status, daily_run_last_success,
paper_account_count, paper_benchmark_account_count, paper_aggregate_nav,
paper_account_status_counts, forward_predictions_total, forward_true_prospective,
forward_backfilled, forward_invalid, forward_evaluation_records,
forward_valid_realized_returns, forward_pending, forward_waiting_for_data,
forward_failed, scheduler_gate, backup_latest, health_overall,
reconciliation_anomalies`.

Forward outcomes are split by `count_forward_outcomes` (Phase 8 fix): a valid
realized return requires a TRUE_PROSPECTIVE observation + successful EVALUATED
state + finite plausible return + no conflicting duplicates; legacy
INSUFFICIENT_DATA, BACKFILLED and INVALID records never count as valid
(`forward_evaluation_records` counts all evaluation rows, including legacy rows,
for transparency).

## Allowlist & sanitization

Only explicit aggregate/normalized fields are written. Prohibited and automatically scanned:

* individual holdings, quantities, symbols/tickers (including six-digit A-share code pattern);
* unpublished prediction tickers, target weights/symbols/scores;
* raw bars (`open/high/low/close/volume/amount` JSON keys);
* account secrets, API keys, tokens, cookies, authorization/bearer strings, env assignments;
* absolute local paths (`/Users`, `/home`, `/private`, `/var`, `/tmp`, ...), usernames, emails;
* SQLite database files/names.

`verify` scans **all files recursively** — JSON string values/keys, markdown, PNG metadata
(text chunks via PIL `img.info`; rendered pixel text is not OCR-scanned, production
screenshot visually inspected) including `screenshots/` and any extra file — enforces required files, exactly 26
items, allowed top-level keys for `latest.json` and every `daily/*.json`, layer consistency
between daily and latest, unexpected-file rejection, and size limits (per file 350 KB,
total 700 KB including all files).

The committed dashboard screenshot (`docs/runtime/screenshots/dashboard_overview_1440.png`)
is generated read-only from the real production paper/warehouse store
(`scripts/browser_check_dashboard.py --mode production`, holdings/trades/orders stripped).
The synthetic browser-check mode now labels `SYNTHETIC_TEST` and writes only to a temp dir;
no synthetic fixture is labelled `FORWARD_PAPER`.

Layer labelling: `FORWARD_PAPER`, `HISTORICAL_REPLAY` (note: "never true prospective forward
evidence"), `SYNTHETIC_TEST`; replay/synthetic sources are inferred from run/prediction modes,
replay paths and synthetic data source markers; attempting to relabel a replay/synthetic
source as `FORWARD_PAPER` raises an error. Historical replay is never presented as forward.

Production export observed (read-only, regenerated after the Phase 8 forward-counting
fix, 2026-12-30):
layer `FORWARD_PAPER`, data version `dv_e724ee24c92f`, trading_day `2026-12-30`, 7 paper +
2 benchmark accounts all PENDING_START, 18 predictions (9 TRUE_PROSPECTIVE / 9 BACKFILLED),
9 evaluation records (all legacy `INSUFFICIENT_DATA`), **0 valid realized returns**,
9 pending, 0 waiting-for-data, 0 failed, 0 invalid, daily run `WAITING_FOR_DATA`, latest
stock/index 2026-12-29, latest backup `backup_20261230T032316Z_phase7_1_pre_real_run`
(legacy pre-7.1 backup retained and reported separately); verify ok with 0 banned hits;
screenshot is real production state (2026-12-29, 0 orders/trades, PENDING_START) — see
`docs/runtime/` for exact numbers and file sizes after regeneration.

Tests: `tests/unit/test_phase7_1_runtime_export.py` (6 tests, including
`test_count_forward_outcomes_split_metrics_and_valid_return_rules`).
