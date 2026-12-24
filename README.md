# quantlab

AI-native quantitative research project. **Phase 1** builds the data
infrastructure plus one minimal, reproducible daily backtest as end-to-end
validation. **Phase 1.5** scales the warehouse to the full A-share market
(2015-01-01 onward, all exchanges incl. Beijing, delisted names, major
broad-based ETFs and benchmark indices), adds scalable/background sync, upstream
revision tracking, version restore, and automated coverage/quality reports. The long-term goal is to automate
idea → data prep → factor development → strategy backtest → independent review →
research report with Claude Code, Codex and Skills.

Phase 1 scope: A-share data pipeline over AKShare, raw + standardized Parquet
storage, DuckDB query layer, SQLite metadata/provenance/versioning, Typer CLI,
MA20 timing backtest on ETF 510300 vs buy-and-hold, and a standalone Plotly HTML
report. Not in scope: web admin UI, distributed systems, broker/live trading.

## Tech stack

Python 3.11+, [uv](https://docs.astral.sh/uv/), AKShare (verified against
**1.20.94**), Parquet (Polars + PyArrow), DuckDB, SQLite, Typer, pytest, Ruff,
Plotly.

## Setup

```bash
uv sync                       # creates .venv and installs runtime + dev deps (pytest, ruff)
uv run quantlab --help
```

Data and generated artifacts are git-ignored (`data/`, `artifacts/`); everything
is reproducible from the CLI. Override locations with `--data-dir` /
`--artifacts-dir` (global options before the subcommand) or env vars
`QUANTLAB_DATA_DIR` / `QUANTLAB_ARTIFACTS_DIR`.

## Quickstart (real AKShare data, small scale)

```bash
# 1. Initialise warehouse (dirs, SQLite schema, DuckDB, known gaps) — offline
uv run quantlab data init

# 2. Sync reference data (calendar + stock list + delistings)
uv run quantlab data sync --datasets reference

# 3. Sync ETF 510300 for 2024, then backfill 2023 (incremental head fetch)
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 \
  --start 2024-01-01 --end 2024-12-31
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 \
  --start 2023-01-01 --end 2023-12-31

# 4. Optional: stock + index sample, status datasets, recent limit pools
uv run quantlab data sync --datasets stock_bars,adj_factors \
  --stock-symbols 600519,000001 --start 2024-01-01 --end 2024-01-31
uv run quantlab data sync --datasets index_bars --index-symbols 000300 \
  --start 2024-01-01 --end 2024-01-31
uv run quantlab data sync --datasets st_status,suspensions
uv run quantlab data sync --datasets limit_status --start 2026-12-10 --end 2026-12-23 --limit-days 5
# if some limit-pool calls time out, retry only unfinished partitions:
uv run quantlab data sync --datasets limit_status --start 2026-12-10 --end 2026-12-23 \
  --limit-days 5 --resume

# 5. Phase 1.5: full-market build (background job, resumable), reports
uv run quantlab data sync-all --start 2015-01-01 --concurrency 8 --background
uv run quantlab data sync-all --status --job-id <job_id>
uv run quantlab data sync-all --resume
uv run quantlab data sync-all --failed-only
uv run quantlab data update                      # daily incremental to latest closed day
uv run quantlab data coverage [--report]
uv run quantlab data audit                       # Markdown + HTML + JSON under artifacts/data_reports
uv run quantlab data versions
uv run quantlab data restore --version dv_...

# 6. Validate, inspect status, query
uv run quantlab data validate
uv run quantlab data status
uv run quantlab data query "SELECT exchange, board, COUNT(*) AS n FROM stock_list GROUP BY 1,2 ORDER BY 1,2"
uv run quantlab data query --dataset etf_bars --symbol 510300 --limit 5 --format csv

# 7. Backtest MA20 timing vs buy-and-hold (next-open execution, costs, dividends)
uv run quantlab backtest run --symbol 510300 --asset-type etf \
  --start 2024-01-01 --end 2024-12-31 --ma-window 20

# 8. Regenerate the HTML report from saved results (byte-identical)
uv run quantlab report generate --run-id <run_id>
```

### What the live validation produced (2026-12-24, AKShare 1.20.94)

Details and raw outputs: [`docs/VALIDATION_RESULTS.md`](docs/VALIDATION_RESULTS.md)
and [`docs/DATA_COVERAGE.md`](docs/DATA_COVERAGE.md).

* Warehouse data version `dv_52627bede143`: 17 standardized Parquet files
  (179,840 B), 26 raw payloads (689,520 B), 34 provenance records, 11 recorded
  data gaps.
* Coverage: 8,797 calendar days; 5,584 stocks; 341 delistings; 510300 484 bars
  (2023-01-03..2024-12-31) + 14 dividend events; sample stock bars/ factors for
  600519 & 000001 and index 000300 (Jan 2024); 893 SZ ST intervals; 14
  suspensions; 324 limit-pool rows over 5 recent dates.
* `data validate`: **passed_with_warnings, 0 errors, 12 warnings** (11 documented
  gaps + 1 real anomaly in a limit-up pool row: 603360 on 2026-12-22 with
  `pct_chg = -100.0`, flagged not silently dropped).
* Real 510300 MA20 2024 backtest (CNY 1,000,000, 3 bps commission + CNY 5 min,
  2 bps slippage, 0 stamp duty, 100-unit lots): cumulative **6.49%** vs buy-and-hold
  **16.76%**; annualized 6.76% vs 17.51%; max drawdown −12.44% vs −12.25%; Sharpe
  0.430 vs 0.839; 29 trades; buy-and-hold received CNY 19,692.60 dividends
  (285,400 × 0.069 on 2024-01-18), strategy was flat that day (0.00).
* Same `config_hash` + `input_hash` + `data_version` reproduced identical metrics,
  NAV and trades; wrong `--expected-data-version` exits 1 with a clear error.
* `report generate` reproduced `report.html` byte-for-byte (sha256
  `a89f55d92d9e052318cc19d5e4999e70ce5540dcdc3eca26bdac910c29530d70`).

**Disclaimer:** single-ETF, single-year historical backtest with modeled costs —
Phase 1 research validation only, not investment advice.

## CLI reference

Global options (before subcommand): `--data-dir PATH`, `--artifacts-dir PATH`,
`--min-interval SECONDS` (default 1.0), `--max-attempts N` (3),
`--retry-delay SECONDS` (1.0), `--rate-limit-delay SECONDS` (15.0).

| Command | Purpose | Key options |
|---|---|---|
| `quantlab data init` | Create layout, SQLite schema, DuckDB, record known gaps | `--json` |
| `quantlab data sync` | Fetch raw + standardized data (incremental, resumable) | `--datasets all\|reference\|bars\|factors\|status\|<names>`, `--stock-symbols`, `--etf-symbols`, `--index-symbols`, `--start`, `--end`, `--full`, `--resume`, `--refresh-days`, `--suspension-dates`, `--limit-days`, `--json` |
| `quantlab data validate` | Run structural/semantic/gap checks, save report | `--json`, `--strict`, `--show-info` |
| `quantlab data status` | Show coverage, version, gaps, recent runs | `--json`, `--runs` |
| `quantlab data query` | Query DuckDB views with SQL or dataset filters | `SQL` or `--dataset --symbol --start --end --limit --format table\|csv\|json`, `--list` |
| `quantlab data sync-all` | Full-market sync (stocks + delisted + ETFs + indices, phases) | `--start`, `--end`, `--concurrency`, `--resume`, `--failed-only`, `--background`, `--status`, `--job-id`, `--stock-symbols`, `--stock-limit`, `--etf-symbols`, `--index-symbols`, `--delisted/--no-delisted`, `--datasets`, `--refresh-days`, `--refresh-factors`, `--limit-days`, `--full`, `--json` |
| `quantlab data update` | Daily incremental update to latest closed trading day | same as `sync-all` (defaults: `refresh_days=5`, refresh factors/dividends) |
| `quantlab data coverage` | Coverage summary / Markdown+HTML report | `--json`, `--report`, `--output-dir` |
| `quantlab data audit` | Full quality audit + Markdown+HTML+JSON report | `--json`, `--report/--no-report`, `--output-dir` |
| `quantlab data versions` | List recorded data versions | `--limit`, `--json` |
| `quantlab data restore` | Restore a recorded data version (rollback/roll-forward) | `--version`, `--note`, `--json` |
| `quantlab backtest run` | Run MA timing backtest vs buy-and-hold | `--symbol`, `--asset-type etf\|stock\|index`, `--start`, `--end`, `--ma-window`, `--initial-capital`, `--commission-rate`, `--min-commission`, `--stamp-duty-rate`, `--slippage-bps`, `--lot-size`, `--invest-fraction`, `--dividend-tax-rate`, `--warmup-days`, `--run-id`, `--expected-data-version`, `--expected-input-hash`, `--no-report`, `--json` |
| `quantlab report generate` | Rebuild Plotly HTML from saved artifacts | `--run-id` (default latest), `--output`, `--json` |

Dataset names: `trade_calendar`, `stock_list`, `delistings`, `stock_bars`,
`etf_bars`, `index_bars`, `adj_factors`, `etf_dividends`, `stock_dividends`,
`st_status`, `suspensions`, `limit_status`. Groups: `reference`, `bars`,
`factors`, `status`. Sync-all tokens: `all`, `reference`, `stocks`, `etfs`,
`indices`, `status`, `limits`, `bars`, `factors`.

## Backtest semantics (summary)

* Signal after close of day **t** (close > MA20 of total-return-adjusted close),
  executed at the open of the next trading day **t+1**; never at the same close.
* Raw unadjusted prices for execution/valuation; cash dividends credited on the
  ex-date to shares held at the previous close; adjusted closes are used **only**
  for signals, so returns are never double counted.
* Costs: commission (min applies), sell-side stamp duty (0 for ETFs by default),
  adverse slippage; long-only, whole 100-unit lots, no leverage, cash never
  negative; missing bars block trading and carry the last close forward.
* Benchmark: buy-and-hold with the same initial capital, costs, lots and
  dividend mechanics.
* Metrics conventions: 252-day annualization, Sharpe with ddof=1 and rf=0 by
  default, max drawdown peak seeded with initial capital, turnover = traded
  notional / average NAV.
* Reproducibility: artifacts record `config_hash`, `input_hash` (canonical hash
  of the exact input frames) and `data_version` (warehouse manifest hash);
  `--expected-data-version` / `--expected-input-hash` enforce them.

## Project structure

```text
src/quantlab/            package (cli, config, schemas, symbols, gaps, providers/, storage/, data/, backtest/, report/)
scripts/benchmark_queries.py  query performance benchmarks -> artifacts/performance
tests/unit/              engine, metrics, provider, storage/sync, validation tests (synthetic TEST DATA)
tests/integration/       offline pipeline + CLI tests; opt-in live AKShare test (QUANTLAB_RUN_LIVE=1)
tests/helpers.py         FakeProvider / SyntheticProvider (all data labelled synthetic_test:*)
scripts/probe_akshare.py live AKShare probe → docs/AKSHARE_PROBE.md
docs/                    AKSHARE_PROBE.md, DATA_COVERAGE.md, VALIDATION_RESULTS.md, ARCHITECTURE.md
skills/quant-data/       SKILL.md for data work
skills/quant-backtest/   SKILL.md for backtest work
AGENTS.md, CLAUDE.md     agent instructions and research constraints
```

Data layout under `data/`:

```text
raw/<provider>/<dataset>/<partition>/<function>__<params>.parquet   provider-native payloads
standardized/<dataset>/<partition>.parquet                          canonical tables
meta.sqlite        runs, provenance, dataset_files, task_checkpoints, gaps, data_revisions, jobs,
                   data_versions, validation_reports, backtest_runs
quantlab.duckdb    views named after datasets (etf_bars, stock_bars, ...)
versions/<id>.json data-version manifests
objects/<sha[:2]>/<sha>.parquet   content-addressed partition archive (version restore)
reports/           sync/validation JSON reports
```

## Tests & quality gates

```bash
uv run ruff check .
uv run pytest -q                                             # offline suite
QUANTLAB_RUN_LIVE=1 uv run pytest tests/integration/test_live_akshare.py -q   # opt-in live test
uv run python scripts/probe_akshare.py                       # re-probe AKShare (network)
```

Recorded results on 2026-12-24:

* `uv run pytest -o addopts="" -q` → **68 passed, 1 skipped** (live test skipped by default)
* `QUANTLAB_RUN_LIVE=1 uv run pytest tests/integration/test_live_akshare.py -q` → **1 passed**
* `uv run ruff check .` → **All checks passed!**

The suite explicitly checks: no future data affects past signals; close signals
fill at next-day open (not same-day close); execution price/fee/slippage math;
NAV = cash + position value; dividend adjustment without double counting;
buy-and-hold benchmark; re-sync creates no duplicates; resume after partial
failure; determinism for same code + config + data version; report regeneration.

Synthetic fixtures are **TEST DATA** (sources `synthetic_test:*`) and never
represent real research results. Live data results are recorded in
`docs/VALIDATION_RESULTS.md`.

## Data gaps (honest limitations)

AKShare cannot fully supply everything Phase 1 lists; all gaps are recorded in
code (`src/quantlab/gaps.py`), in SQLite, in `data status`/`data validate`, and in
every report. Highlights (details in [`docs/DATA_COVERAGE.md`](docs/DATA_COVERAGE.md)):

* Historical ST status: Shenzhen only, reconstructed from short-name changes
  (`stock_info_sz_change_name`); SH/BJ unavailable (never substituted with current names).
* Suspensions: `stock_tfp_em` returns a loose trailing window (one record per
  security, 14 rows for today's date), not a complete point-in-time history.
* Limit status: Eastmoney pools retain only recent trading days; older dates are
  unavailable and recorded as a gap.
* ETF 510300 adjustment: Sina provides cumulative cash dividends only; Eastmoney
  ETF `hfq` was observed additive, so ETF adjustments are stored as dividend
  events, not as a multiplicative factor.
* `stock_list` is a current snapshot; delistings cover SSE+SZSE only (no BSE).
* Eastmoney push2his rate-limits aggressively (`Push2RateLimitError`); Sina is
  primary for bars/factors/dividends with fallbacks recorded in provenance.
* Index bars from Sina have no amount/pct fields.

## Documentation

* [`docs/AKSHARE_PROBE.md`](docs/AKSHARE_PROBE.md) — live probe observations of
  the installed AKShare 1.20.94 (function names, signatures, columns, ranges, errors).
* [`docs/DATA_COVERAGE.md`](docs/DATA_COVERAGE.md) — per-dataset real coverage, gaps,
  adjustment/dividend policy, scale-up instructions.
* [`docs/VALIDATION_RESULTS.md`](docs/VALIDATION_RESULTS.md) — full live E2E log:
  syncs, partial→resume, validation, backtest metrics, report hashes, tests.
* [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — module map, storage design,
  sync/versioning, engine rules, extension points (incl. Phase 1.5 additions).
* [`docs/AUDIT_PHASE1.md`](docs/AUDIT_PHASE1.md) — independent audit: defects found/fixed with tests.
* [`docs/PHASE1_5_RESULTS.md`](docs/PHASE1_5_RESULTS.md) — staged validation, full-market run, report summary.
* [`docs/PERFORMANCE.md`](docs/PERFORMANCE.md) — measured query performance and storage decisions.
* [`AGENTS.md`](AGENTS.md) / [`CLAUDE.md`](CLAUDE.md) — agent conventions and
  research constraints; `skills/quant-data/SKILL.md`, `skills/quant-backtest/SKILL.md`.
