# quantlab

AI-native quantitative research project. **Phase 1** builds the data
infrastructure plus one minimal, reproducible daily backtest as end-to-end
validation. **Phase 1.5** scales the warehouse to the full A-share market
(2015-01-01 onward, all exchanges incl. Beijing, delisted names, major
broad-based ETFs and benchmark indices), adds scalable/background sync, upstream
revision tracking, version restore, and automated coverage/quality reports.
**Phase 2** adds a generic, reproducible, high-performance multi-stock daily
portfolio backtest engine (point-in-time universe, factor framework, strategy
registry, execution/broker rules, corporate-action accounting, analytics,
experiments, Chinese interactive Plotly report) and runs the first full-market
cross-sectional strategy `reversal_20` (2016–2025, benchmark CSI 500 / 000905).
The long-term goal is to automate idea → data prep → factor development →
strategy backtest → independent review → research report with Claude Code, Codex
and Skills.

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

### Phase 1.5 full-market build (2026-12-24, AKShare 1.20.94)

Details: [`docs/PHASE1_5_RESULTS.md`](docs/PHASE1_5_RESULTS.md),
[`docs/DATA_COVERAGE.md`](docs/DATA_COVERAGE.md),
[`docs/PERFORMANCE.md`](docs/PERFORMANCE.md), [`docs/AUDIT_PHASE1.md`](docs/AUDIT_PHASE1.md).

* Real warehouse at `$HOME/quantlab/data`, final data version
  **`dv_aa0f5ec7e4e8`**; validation **passed_with_warnings: 0 errors, 80
  warnings**; 14 recorded gap rows (12 static + 2 dynamic partition-scoped).
* Coverage: **5,925** universe symbols = 5,584 current stocks (SH main 1,700,
  SH STAR 618, SZ main 1,493, SZ ChiNext 1,413, BJ 360) + 341 delisted;
  `stock_bars` **12,037,296 rows / 5,842 symbols** (2015-01-05..2026-12-23;
  all 5,584 current stocks + 258/341 delisted = 75.66%); `etf_bars` 18,491 rows
  / 7 major broad-based ETFs; `index_bars` 14,550 rows / 5 indices (CSI 2000
  `932000` unavailable, recorded gap); `adj_factors` 72,693 events / 5,924
  files; `stock_dividends` 57,694 events / 5,606 files; `etf_dividends` 58 / 5;
  `st_status` 893 SZ intervals; `suspensions` 14 snapshot rows; `limit_status`
  971 rows / 566 symbols over 14 dates (2026-12-04..2026-12-23).
* Completeness (stocks, 2015-01-01..2026-12-23): **97.6895%** (12,014,885 of
  12,299,051 expected listed-window days; 284,166 missing = 48 matched to
  recorded suspensions + 284,118 unclassified; 4,464,068 not-yet-listed and
  237,101 already-delisted days excluded and reported separately).
* Storage: standardized 388,086,051 B, raw 376,525,505 B, object archive
  388,090,620 B, meta.sqlite 57,511,936 B (data dir ~1.25 GB). Full build:
  staged 10 stocks (30 tasks, 23.8 s) -> 100 stocks (300 tasks, 253 s, partial
  5 fixed via `--failed-only` in 9.6 s) -> full market via background jobs
  (bars 4,367 s + factors/dividends 4,943 s in parallel, sporadic 89 partial
  tasks retried in 99 s); 19,089 upstream calls recorded.
* Query benchmarks (DuckDB views over 12M rows): one stock 10y **0.735 s**
  (wall 1.68 s, 329 MB RSS); one day full market **0.963 s** (2.53 s, 991 MB);
  last 20 days **0.995 s**; 20-day return **0.671 s**; 20-day volatility
  **0.699 s**. No year partitioning needed (decision in `PERFORMANCE.md`).
* Reports generated from the real warehouse: `artifacts/data_reports/
  data_audit_latest.{md,html,json}` and `data_coverage_*.{md,html,json}`;
  benchmarks in `artifacts/performance/benchmark_latest.json`.
* Real anomalies preserved and flagged: limit-pool `603360` 2026-12-22
  `up`/`-100.0%`; 200 zero-OHL placeholder rows; 7 non-calendar bar dates; 12
  non-monotonic historical hfq factors; ETF raw-price discontinuities (`510500`
  2015-04-15, `512100` 2022-09-05 — unresolved). Known gaps: SH/BJ ST history,
  suspension history, limit-pool history, CSI 2000, ETF multiplicative factors,
  83 pre-2015 delisted symbols without bars.

**Disclaimer:** single-ETF, single-year historical backtest with modeled costs —
Phase 1 research validation only, not investment advice.

## Phase 2 quickstart (full-market portfolio backtest)

```bash
# assumes the full warehouse at QUANTLAB_DATA_DIR (data version dv_aa0f5ec7e4e8)
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts

# frozen formal strategy (reversal_20, 2016-2025, CSI 500 benchmark, in/out-of-sample)
uv run quantlab backtest run --config configs/strategies/reversal_20.yaml --run-id pf_rev20_10y

# staged real-data validation configs / sensitivities (see configs/experiments/)
uv run quantlab backtest run --config configs/experiments/stage10_1y.yaml --json
uv run quantlab backtest run --config configs/experiments/reversal_20_cost0.yaml --no-report --json
uv run quantlab backtest run --config configs/experiments/reversal_20_cost2.yaml --no-report --json
uv run quantlab backtest run --config configs/experiments/reversal_20_delist_haircut50.yaml --no-report --json
uv run quantlab backtest run --config configs/experiments/reversal_20_strict.yaml --no-report --json

# inspect / compare / replay / report
uv run quantlab backtest list --json
uv run quantlab backtest show --run-id pf_rev20_10y --json
uv run quantlab backtest compare pf_rev_cost0 pf_rev_cost2 --json
uv run quantlab backtest replay --run-id pf_rev20_10y --json     # verifies determinism
uv run quantlab report generate --run-id pf_rev20_10y            # byte-identical HTML

# universe / factors / strategies
uv run quantlab universe stats --json
uv run quantlab universe show --date 2020-01-02 --json
uv run quantlab universe audit --json
uv run quantlab factor list --json
uv run quantlab factor compute --factor reversal_20 --start 2024-01-01 --end 2024-12-31 --json
uv run quantlab factor analyze --factor reversal_20 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab strategy list --json
```

**Recorded Phase 2 headline result (real data, 2016-01-04..2025-12-31, `pf_rev20_10y`):**
the frozen `reversal_20` top-30 weekly strategy **lost 97.89%** (final NAV
CNY 21,064.82, annualized −32.99%, Sharpe −1.512, max drawdown −98.00%,
in-sample −94.02%, out-of-sample −64.77%) versus the equal-weight universe
benchmark +55.85% (dividends included) and the CSI 500 price index −1.97%
(excludes dividends). The extreme 20-day loser tail is dominated by distressed
names; the factor's broad Q5 has positive RankIC (+0.053) but the extreme
top-30 bucket and costs (53× turnover) are negative. The result is reported as
observed and not tuned. Full details, sensitivities (cost 0x/1x/2x, delisting
haircut 0/50/100%, strict universe), data gaps, tests and performance are in
[`docs/PHASE2_RESULTS.md`](docs/PHASE2_RESULTS.md). Headline report:
`artifacts/backtests/pf_rev20_10y/report.html` (5.6 MB, offline-capable, Chinese).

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
| `quantlab backtest run` | Run MA timing backtest (`--symbol`) or config-driven Phase 2 portfolio strategy (`--config`) | single-asset: `--symbol`, `--asset-type etf\|stock\|index`, `--start`, `--end`, `--ma-window`, `--initial-capital`, `--commission-rate`, `--min-commission`, `--stamp-duty-rate`, `--slippage-bps`, `--lot-size`, `--invest-fraction`, `--dividend-tax-rate`, `--warmup-days`; common: `--run-id`, `--expected-data-version`, `--expected-input-hash`, `--no-report`, `--json` |
| `quantlab backtest list` | List portfolio/backtest runs with key metrics | `--limit`, `--json` |
| `quantlab backtest show` | Show one run (config, metrics, notes, artifacts) | `--run-id`, `--json` |
| `quantlab backtest compare` | Compare two runs (deltas B−A, data-version check) | `ID_A ID_B`, `--json` |
| `quantlab backtest replay` | Re-run saved config and verify hash/metric/trade/NAV match | `--run-id`, `--json` |
| `quantlab portfolio run` / `portfolio strategies` | Legacy/alternate portfolio run entry and strategy listing | `--help` |
| `quantlab universe list\|show\|stats\|audit` | Reference/PIT universe listing, date eligibility with reasons, coverage stats, audit | `--date`, `--markets`, `--boards`, `--mode research\|strict`, `--json` |
| `quantlab factor list\|compute\|analyze` | Factor registry, panel export+cache+version, IC/RankIC/quantile diagnostics | `--factor`, `--start`, `--end`, `--lookback-days`, `--min-observations`, `--no-cache`, `--horizon`, `--sample`, `--quantiles`, `--json` |
| `quantlab strategy list` | Registered strategies and parameters | `--json` |
| `quantlab report generate` | Rebuild Plotly HTML from saved artifacts (portfolio or single-asset, byte-identical) | `--run-id` (default latest), `--output`, `--json` |

Dataset names: `trade_calendar`, `stock_list`, `delistings`, `stock_bars`,
`etf_bars`, `index_bars`, `adj_factors`, `etf_dividends`, `stock_dividends`,
`st_status`, `suspensions`, `limit_status`. Groups: `reference`, `bars`,
`factors`, `status`. Sync-all tokens: `all`, `reference`, `stocks`, `etfs`,
`indices`, `status`, `limits`, `bars`, `factors`.

## Backtest semantics (summary)

Phase 2 portfolio engine (details: `docs/BACKTEST_ENGINE.md`, `docs/TRADING_RULES.md`):

* Point-in-time universe from `stock_list` + `delistings` (listing/delisting
  dates, markets/boards/custom symbols, min listing days, ST tri-state,
  suspended/zero-volume, price/liquidity minima); research vs strict mode.
* Factors on trailing valid-bar observations of total-return adjusted closes;
  signals at close *t*, execution at next open *t+1*; deterministic ranking and
  tie-break; weekly/monthly/daily/every-N rebalance from the real calendar.
* Execution: T+1, long-only, cash ≥ 0, board lot rules (main/ChiNext 100,
  STAR 200+1, BSE 100+1, odd-lot close), theoretical/recorded/off price limits
  (open-price conservative model), missing/zero-volume blocking,
  `open_full`/`prev_volume_cap` (prior-day volume) fills, historical stamp duty
  & transfer fee schedules, commission minimum, bps/fixed slippage, cost
  multiplier.
* Accounting: raw prices + cash dividends (deferred receivable when pay date
  known), bonus/transfer shares reconciled against adj-factor ratio, delisting
  settlement at last close (configurable haircut; legacy mark-only policies),
  configurable stale-suspension haircut, daily
  `total_assets = cash + position_value + dividends_receivable` check.
* Benchmarks: gross equal-weight PIT universe (with dividends) and gross price
  index (e.g. 000905, excludes dividends — explicitly labelled).
* Reproducibility: `config_hash`, `input_hash`, `data_version`, strategy/factor
  versions, git commit/dirty fingerprint, package versions, seed, timings, peak
  RSS; `backtest replay` and byte-identical `report generate`.

Phase 1 single-asset engine (unchanged):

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
src/quantlab/            package: cli, config, schemas, symbols, gaps, providers/, storage/, data/ (incl. portal.py),
                         backtest/ (Phase 1), report/ (html.py + portfolio_html.py), universe/, factors/, strategies/,
                         portfolio/ (config, data, corporate_actions, engine, runner), execution/, accounting/,
                         analytics/, experiments/
configs/strategies/      frozen formal strategy configs (reversal_20.yaml)
configs/experiments/     staged and sensitivity configs (cost0/cost2, delisting haircut, stale, strict, stage10/100, full 1y)
scripts/benchmark_queries.py  query performance benchmarks -> artifacts/performance
tests/unit/              engine, portfolio engine, metrics, analytics, factors, universe, execution/accounting,
                         provider, storage/sync, validation, audit tests (synthetic TEST DATA)
tests/integration/       offline pipeline + CLI + portfolio CLI tests; opt-in live AKShare test (QUANTLAB_RUN_LIVE=1)
tests/helpers.py         FakeProvider / SyntheticProvider / PortfolioSyntheticProvider (all data labelled synthetic_test:*)
scripts/probe_akshare.py live AKShare probe → docs/AKSHARE_PROBE.md
docs/                    AKSHARE_PROBE.md, PHASE2_DESIGN.md, BACKTEST_ENGINE.md, TRADING_RULES.md,
                         FACTOR_DEVELOPMENT.md, STRATEGY_DEVELOPMENT.md, PHASE2_RESULTS.md, PHASE2_REVIEW.md,
                         DATA_COVERAGE.md, PERFORMANCE.md, VALIDATION_RESULTS.md, ARCHITECTURE.md, ...
skills/                  quant-data, quant-backtest, quant-factor, quant-review, quant-report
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

Recorded results on 2026-12-24/25 (Phase 2 final):

* `uv run pytest -q` → **135 passed, 1 skipped** (live test skipped by default; includes Phase 1/1.5 regression)
* Phase 1.5 baseline was 93 passed, 1 skipped; live probe test remains opt-in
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
  (`stock_info_sz_change_name`); SH/BJ unavailable (`stock_zh_a_st_em` is a
  current-only snapshot and failed live with SSLError; `stock_info_change_name`
  is undated) — never substituted with current names.
* Suspensions: `stock_tfp_em` returns a loose trailing window (one record per
  security, 14 rows for today's date), not a complete point-in-time history;
  Baidu per-date calendar is flaky (probe raised `TypeError`).
* Limit status: Eastmoney pools retain only recent trading days (~30); live
  coverage is 14 dates 2026-12-04..2026-12-23 (971 rows); earlier dates recorded
  as gap; missing dates mean unknown.
* ETF adjustment: Sina provides cumulative cash dividends only (zero-cumulative
  placeholder rows dropped); no multiplicative ETF factor is available, and raw
  price discontinuities exist (`510500` 2015-04-15, `512100` 2022-09-05) — must
  be resolved before long-horizon ETF backtests.
* CSI 2000 (`932000`) index bars are unavailable in this environment (Sina
  KeyError, Tencent empty, Eastmoney SSLError/rate limit); other 5 indices work.
* `stock_list` is a current snapshot; delistings cover SSE+SZSE only (no BSE);
  83 old delisted symbols have no bars since 2015 (`symbol_not_available`).
* Eastmoney push2his rate-limits aggressively (`Push2RateLimitError` / SSL);
  Sina is primary for bars/factors/dividends with Tencent/Eastmoney fallbacks
  recorded in provenance; py_mini_racer V8 is not thread-safe (handled with a
  shared locked decoder).
* Index bars from Sina have no amount/pct fields (Tencent fallback has them).
* Stock dividends/bonus shares are stored (`stock_dividends`) and wired into the
  Phase 2 engine with adj-factor reconciliation: 1,024 factor-change events
  since 2015 have no dividend row (769 in 2016–2025, derived `transfer=ratio−1`),
  33 share rows for factor-covered symbols have no factor change (non-adjusting
  restructuring issuances, ignored); pay dates are mostly missing (ex-date cash
  approximation flagged); dividend tax by holding period not modelled. Real
  source anomalies (zero-OHL placeholder rows, non-calendar dates, non-monotonic
  historical hfq factors) are preserved and flagged.
* Phase 2 impact gaps: SH/BJ ST unknown (strict mode excludes them, shifting the
  10y result from −97.9% to −78.0%), limit pools only 14 recent days, suspension
  history incomplete, 83 pre-2015 delisted symbols without bars, delisting
  haircut assumption (0% default; 50%/100% stress tests), CSI 500 price index
  excludes dividends, ETF portfolio universe not included.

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
* [`docs/PERFORMANCE.md`](docs/PERFORMANCE.md) — measured query performance, storage decisions, Phase 2 backtest timings/peak RSS.
* [`docs/PHASE2_DESIGN.md`](docs/PHASE2_DESIGN.md) — Phase 2 architecture, module responsibilities, data flow, key decisions.
* [`docs/BACKTEST_ENGINE.md`](docs/BACKTEST_ENGINE.md) — portfolio engine timeline, order lifecycle, accounting, metric formulas, artifacts.
* [`docs/TRADING_RULES.md`](docs/TRADING_RULES.md) — A-share board/lot/limit/T+1 rules, historical cost schedules, corporate actions, tri-state status, delisting policies.
* [`docs/FACTOR_DEVELOPMENT.md`](docs/FACTOR_DEVELOPMENT.md) / [`docs/STRATEGY_DEVELOPMENT.md`](docs/STRATEGY_DEVELOPMENT.md) — factor & strategy framework, config reference, extension guides.
* [`docs/PHASE2_RESULTS.md`](docs/PHASE2_RESULTS.md) — real-data staged runs, frozen `reversal_20` 2016–2025 results, in/out-of-sample, benchmarks, cost & delisting sensitivities, performance, reproducibility, gaps, Phase 3 recommendations.
* [`docs/PHASE2_REVIEW.md`](docs/PHASE2_REVIEW.md) — adversarial review findings (P0/P1/P2), fixes, regression tests and cross-validation.
* [`AGENTS.md`](AGENTS.md) / [`CLAUDE.md`](CLAUDE.md) — agent conventions and
  research constraints; skills: `skills/quant-data`, `quant-backtest`, `quant-factor`, `quant-review`, `quant-report`.

## Phase 3 — Factor Research Platform

Phase 3 adds a generic factor research platform on top of the Phase 2 engine
(all Phase 1/1.5/2 commands, hashes and tests remain backward compatible).

- **39-factor library** (`src/quantlab/factors/library/`), full metadata
  (formula, hypothesis, inputs, parameters, lookback, min_observations,
  direction, version, implementation_hash) and `FactorRegistry` (register / YAML
  load/export / list / show / disable / parameter overrides).
- **Two window conventions**: `valid_observations` (Phase 2) and
  `trading_days` (exchange calendar, missing-policy drop|carry, max staleness,
  max calendar span, stale flag diagnostics).
- **FactorPreprocessor**: per-date winsorise (MAD/std/quantile), standardise
  (zscore/robust/rank/percentile), missing handling, validity stats, optional
  neutralisation only with historical aux (unavailable in this warehouse —
  never backfilled).
- **FactorStore**: Parquet + SQLite cache with raw/preprocessed layers,
  data-version + implementation + parameter + window + preprocessing + universe
  + date-range keys, covering-range reuse, invalidation/status.
- **Forward returns**: horizons 1..60, return modes close_to_close /
  next_open_to_open / next_open_to_close / excess_return /
  market_adjusted_return; samples complete_case / delisting_adjusted /
  execution_aware; missing-reason and per-year missing analysis.
- **Analytics**: IC/RankIC (HAC Newey-West, non-overlap, block bootstrap),
  quantile groups with non-overlapping NAV, extreme absolute/percentile
  cumulative & exclusive bands + nonlinearity/tail-failure diagnostics, decay
  & half-life, turnover/cost, stability/regimes, correlation/clustering/
  orthogonalisation/incremental prediction, BH-FDR, purge/embargo splits, DSR.
- **Research experiments**: resumable/background runs under
  `artifacts/research/<research_id>/` with hypothesis, config, hashes,
  metadata, all Parquet frames, data_quality, summary.md and two HTML reports
  (`report.html` 24 sections; `factor_library_overview.html` interactive static
  overview). Manager: list/show/compare/replay/report/overview/search.
- **CLI** (all support `--json`):
  ```bash
  uv run quantlab factor list|show|compute|compute-all|analyze|analyze-all|compare|correlation|decay|quantile|extreme|cache
  uv run quantlab research run --config configs/research/reversal_20_baseline.yaml
  uv run quantlab research list|show --id ID|compare A B|replay --id ID|report --id ID|overview --id ID|search --query TEXT
  ```
- **Skills**: `skills/quant-research` (unified entry), `quant-diagnostics`,
  plus updated `quant-factor`, `quant-review`, `quant-report`.
- **Docs**: `docs/PHASE3_DESIGN.md`, `docs/FACTOR_LIBRARY.md`,
  `docs/FACTOR_RESEARCH.md`, `docs/FACTOR_PREPROCESSING.md`,
  `docs/STATISTICAL_METHODS.md`, `docs/RESEARCH_DISCIPLINE.md`,
  `docs/REVERSAL_20_RESEARCH.md`, `docs/PHASE3_RESULTS.md`,
  `docs/PHASE3_REVIEW.md`, `docs/PHASE3_PROGRESS.md`.
- **Real experiments** (details/numbers in `docs/PHASE3_RESULTS.md`):
  1. reversal_20 baseline replication (exact Phase 2 weekly IC and portfolio
     reproduction, −97.89% / −32.99% ann / Sharpe −1.512 unchanged);
  2. tail buckets & extreme nonlinearity;
  3. rebalance frequency (daily/weekly/biweekly/monthly);
  4. one-variable PIT risk filters (ST, price, amount, volatility, suspension,
     listing, data quality);
  5. `trading_days` vs `valid_observations` factor values/IC/groups/backtest;
  6. 39-factor batch evaluation with FDR & correlation;
  7. stepwise return attribution + engine cost/lot/delisting decomposition.
- **Independent checks**: `scripts/verify_phase2_reference.py` (no engine
  imports; all 11 real-data checks passed), replay/report byte-identical tests,
  and an independent review (`docs/PHASE3_REVIEW.md`).
- **Key finding**: `reversal_20` has positive broad IC but an inverted-U /
  extreme-tail failure: Top 1–30 loses while the broad top decile is positive;
  distressed/suspended-resume/cheap/high-volatility names and turnover/costs/
  lot constraints drive the −97.89% Top30 portfolio. See
  `docs/REVERSAL_20_RESEARCH.md`.

## Phase 3 open-research discipline (read before new hypotheses)

- 2016–2025 (including 2023–2025) has already been viewed in Phase 2; new
  Phase 3 results are labelled `exploratory` unless a holdout was pre-registered.
- No historical market cap/industry in the warehouse → neutralisation reported
  unavailable, no current snapshots backfilled; ST history only Shenzhen;
  limit pools only recent dates.
- No future-delisting/ST exclusion; no tuning on out-of-sample; all attempts
  (including failed) are kept under `artifacts/research/`.

## Phase 3.1 — Selection Strategy Benchmark & Negative Alpha Research

Real-data research phase (2016–2025, **exploratory**): selection-strategy
benchmark (extreme/moderate reversal, extreme momentum, low/high volatility,
low/high liquidity, random selection, equal-weight universe, CSI500, random
buy-and-hold), Monte Carlo random-selection distribution (10/100/1000 fixed
seeds), full rank–return curves (10/20/50/100 groups + Top-N loser/gainer
bands), 13 point-in-time negative-alpha risk filters (paired seeds), position ×
frequency sensitivity grid, capital-scale / liquidity-cap sensitivity, stepwise
cost attribution, yearly/market-regime analysis, and research-layer vs
portfolio-engine execution-gap reconciliation.

```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
uv run quantlab experiment status --json
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups strategies
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups attribution,gap_analysis
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups rank_research,rank_engine
uv run quantlab experiment monte-carlo --runs 1000 --shards 4 --shard 0 --background
uv run quantlab experiment sensitivity
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups filters,capital,regimes
uv run quantlab experiment compare A F
uv run quantlab experiment report          # artifacts/experiments/phase3_1/report.html + summary.md
```

New engine/CLI capabilities: seeded `random_selection` / `random_buy_and_hold`,
rank-band & quantile-group selection, quarterly rebalance, PIT risk filters
(`filter_exclude_*`), shared-data `BatchExperimentRunner` with checkpoint/resume/
ETA/sharding (`experiments/batch.py`), execution-capacity counters (min
commission, lot rounding, liquidity caps), and the `quantlab experiment ...`
CLI. Full documentation: `docs/PHASE3_1_DESIGN.md`, `docs/PHASE3_1_RESULTS.md`,
`docs/RANDOM_SELECTION_RESEARCH.md`, `docs/NEGATIVE_ALPHA_RESEARCH.md`,
`docs/EXECUTION_GAP_ANALYSIS.md`, `docs/PHASE3_1_REVIEW.md`; skill:
`skills/quant-experiment/`.

**Exploratory disclosure:** 2016–2025 (incl. 2023–2025) was already viewed in
Phase 2; none of it is presented as pristine out-of-sample. Monte Carlo draws
share the same market history. Large-capital results use prior-day-volume
participation caps only and must not be interpreted as real strategy capacity.
Not investment advice.

## Phase 3.2 — Low Liquidity & Micro-Cap Alpha Research

Real-data falsification study of the Phase 3.1 Low Liquidity strategy
(+318.73% cumulative 2016–2025, exploratory): exact frozen-config
reproduction (exp0), liquidity vs size/price/turnover/volatility decomposition
(exp1), 5×5/10×10 double sorts (exp2), PIT share-capital / float-share / ST /
industry / index reference data, per-date neutralisation with OLS/rank-OLS/
Huber IRLS + Fama-MacBeth + HAC/bootstrap IC (exp3), per-symbol attribution &
concentration (exp4), yearly/rolling/event analysis (exp5), ST/delisting/
suspension controls and haircut stress (exp6), execution realism with fixed
slippage, ADV20 participation cap, sqrt impact stress, conservative open and
delay/split schedules (exp7), capital capacity 10万–10亿 (exp8), positions ×
frequency grid with buffers/min-hold/turnover caps (exp9), style-matched random
benchmarks (exp10), and governance + write-once local shadow portfolio (exp11).
Additionally: unified implementation fingerprint with automatic experiment
cache invalidation and shard-mixing guard, and a 25-section Chinese
interactive HTML report + independent summary.

```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
uv run quantlab phase32 status [--json]
uv run quantlab phase32 run --config configs/experiments/phase3_2.yaml
uv run quantlab phase32 run --groups exp10 --shards 4 --shard 0 [--background]   # 4 shards
uv run quantlab phase32 summarize --group exp10
uv run quantlab phase32 report            # artifacts/experiments/phase3_2/report.html + summary.md
uv run quantlab phase32 shadow generate --latest | validate | status [--json]
```

New code: PIT reference providers/build (`providers/baostock_provider.py`,
`scripts/build_phase32_reference_data.py`), 22 new factors
(`factors/library/{market_cap,risk_liquidity}.py`, 61 total), execution models
and risk controls in `portfolio/engine.py`, `double_sort` / `matched_random`
selection, `experiments/{fingerprint,phase32,low_liquidity_research,shadow}.py`,
`report/phase32_html.py`. Data version `dv_2718f96460ed` (extends legacy
`dv_aa0f5ec7e4e8`, base partitions unchanged). Full documentation:
`docs/PHASE3_2_DESIGN.md`, `docs/PHASE3_2_RESULTS.md`, `docs/PHASE3_2_REVIEW.md`,
`docs/LOW_LIQUIDITY_RESEARCH.md`, `docs/MICRO_CAP_RESEARCH.md`,
`docs/MARKET_CAP_DATA.md`, `docs/EXECUTION_REALISM.md`,
`docs/STRATEGY_CAPACITY.md`, `docs/FORWARD_VALIDATION.md`; skill
`skills/quant-low-liquidity/`.

**Exploratory disclosure:** all 2016–2025 results are exploratory (the period
incl. 2023–2025 was already viewed; 2026 bars are loaded in the warehouse). No
pristine holdout is claimed; forward validation starts with data after
2026-12-23. Free-float shares, historical limit prices, opening-auction volume,
delisting announcement dates and calibrated market-impact data are unavailable
and recorded as gaps. Execution/capacity results are model-conditional stress
tests, not real capacity; not investment advice.

## Phase 3.3 — Float Market Cap Strategy Validation

Falsification study of the Phase 3.2 smallest-float-market-cap strategy
(+756.57% cumulative 2016–2025, exploratory). Includes: P0 historical float-share
audit (Sina `outstanding_share` semantics/units, cninfo & Tencent independent
cross-checks, anomalies, PIT delay/perturbation checks), exact exp0 reproduction
of A/B/C, B-vs-C divergence attribution with a **P0 finding** that 2016+ delisted
symbols have no float-share data (C never holds them; B held 167 and lost
−1.51M; common-universe B = +1194.8% > C = +756.6%), float-ratio research
(exp2), IPO/listing-age buckets (exp3), unlock/share-change event study (exp4),
per-symbol attribution & concentration (exp5), yearly/2024 extreme period/stress
(exp6), ST/delisting/risk filters (exp7), cost/impact/delay/split realism (exp8),
capital scale × positions (exp9), frequency/offset/buffer grid (exp10),
neutralisation + Fama-MacBeth (exp11), style-matched random controls with
nearest/bucket matching + SMD (exp12), pre-declared multi-factor combinations
(exp13), and a write-once local shadow ledger with provenance classes (exp14).
Independent reference recalculation on all 511 rebalance dates
(`scripts/verify_phase33_reference.py`) reproduces Top30 exactly, 10,875 trades
exactly, and final NAV to floating-point precision. Headline results: C
+756.57% exact reproduction; after 50bps/side slippage +418.1% (fixed-slippage
breakeven ~203bps/side); excluding known ST+ST-unknown +680.2%; after total-cap
and industry residualisation the engine backtest drops to +2.0% (full controls
−25.8%); style-matched random controls (1,900 runs) average +80%~+215% for
balanced total-cap/industry/liquidity/age variants while float-cap-matched
variants fail raw-level SMD balance; true prospective predictions = 0.

```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
uv run quantlab phase33 status [--json]
uv run quantlab phase33 run --config configs/experiments/phase3_3.yaml
uv run quantlab phase33 run --groups exp12 --shards 3 --shard 0 [--background]
uv run quantlab phase33 resume
uv run quantlab phase33 report            # artifacts/experiments/phase3_3/report.html + summary.md
uv run python scripts/verify_phase33_reference.py
```

Docs: `docs/PHASE3_3_DESIGN.md`, `PHASE3_3_PROGRESS.md`, `PHASE3_3_RESULTS.md`,
`PHASE3_3_REVIEW.md`, `FLOAT_MARKET_CAP_RESEARCH.md`, `FLOAT_SHARES_DATA_AUDIT.md`,
`FLOAT_RATIO_RESEARCH.md`, `IPO_AGE_RESEARCH.md`, `UNLOCK_EVENT_RESEARCH.md`,
`FLOAT_CAP_EXECUTION_REALISM.md`, `FLOAT_CAP_ATTRIBUTION.md`,
`MULTIFACTOR_PRELIMINARY.md`; skill `skills/quant-float-cap/`.

**Exploratory disclosure:** all 2016–2025 results are exploratory; no pristine
holdout. Key caveats: 2016+ delisted stocks have no float-share data (C's
survivorship-filtered universe); free-float shares, opening-auction volume,
historical limit prices and calibrated impact remain unavailable; cost/capacity
results are model-conditional; no true prospective predictions exist yet
(warehouse latest bar 2026-12-23; generation 2026-12-26 is after the 2026-12-24
target open). Not investment advice.

## Phase 3.5 (multi-factor alpha, risk model & optimization) quick reference

* Docs: `docs/PHASE3_5_DESIGN.md`, `docs/PHASE3_5_PROGRESS.md`, `docs/PHASE3_5_RESULTS.md`,
  `docs/PHASE3_5_REVIEW.md`, `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`, `docs/BIAS_AUDIT_ENGINE.md`,
  `docs/ALPHA_MODEL.md`, `docs/MULTIFACTOR_RESEARCH.md`, `docs/MACHINE_LEARNING_ALPHA.md`,
  `docs/RISK_MODEL.md`, `docs/PORTFOLIO_OPTIMIZATION.md`, `docs/WALK_FORWARD.md`,
  `docs/MODEL_REGISTRY.md`, `docs/RETURN_ATTRIBUTION.md`.
* Code: `src/quantlab/data/remediation.py`, `validation/{bias_audit,purged_split,walk_forward}.py`,
  `alpha/*`, `risk/*`, `optimization/*`, `models/registry.py`, `experiments/phase35_{screening,alpha_pipeline,shadow,common}.py`,
  `report/phase35_html.py`, `scripts/phase35_*.py`.
* P0 remediation: Tencent turnover-implied float shares for 253/253 delisted SH/SZ symbols in
  `artifacts/research/phase3_5/remediation/float_shares_remediated.parquet` (all `estimated`, never official; overlay only).
  Min-float-cap strategy 756.57% -> 115.93% after remediation;
  low-amount strategy unchanged 318.73%.
* Commands: `uv run quantlab audit universe|factor <id>|strategy <name>|all [--json]`;
  `alpha list|train|predict|compare`; `risk exposure|covariance|attribution|report`;
  `portfolio optimize --method <m>|analyze`; `walkforward run --model <m>`;
  `model list|show|compare`; `shadow init|generate|validate|status|compare|report`;
  `phase35 run|status|resume|report [--json]`.
* Skills: `quant-bias-audit`, `quant-alpha`, `quant-risk`, `quant-portfolio`, `quant-model`,
  `quant-walkforward`, `quant-shadow` (plus updated existing skills).
* All 2016–2025 results are exploratory; true prospective shadow count = 0; model registry never auto-promotes.

## Phase 4 (AI Quant Research Agent) quick reference

* Docs: `docs/PHASE4_DESIGN.md`, `PHASE4_PROGRESS.md`, `PHASE4_RESULTS.md`,
  `PHASE4_REVIEW.md`, `RESEARCH_AGENT.md`, `RESEARCH_SPEC.md`, `RESEARCH_WORKFLOW.md`,
  `RESEARCH_MEMORY.md`, `RESEARCH_QUALITY_GATE.md`, `AGENT_TOOLS.md`,
  `BENCHMARK_AUDIT.md`, `PHASE35_CORRECTIONS.md`, `docs/research/001_low_amount.md`,
  `docs/research/002_single_vs_multifactor.md`.
* Code: `src/quantlab/agent/` (`spec`, `store`, `workflow`, `memory`, `benchmark`,
  `phase35_corrections`, `quality_gate`, `review`, `report`, `shadow_eval`, `tools`,
  `envelope`, `study_common`, `study_001`, `study_002`, `runner`).
* P0 benchmark fix: Phase 3.5 A3/A4 (+4.00% / −0.75%, vol 0.63%/0.57%) were
  `equal_weight_all` @1M CNY with 100-share lots → ~98% cash; preserved old artifacts,
  new version under `artifacts/experiments/phase3_5_benchmark_v2/`; theoretical gross EW
  +55.85% (independent cross-validation +56.93%, daily corr 0.999996); benchmark audit
  FAILs cash-constrained EW. Capital sweep 10万–10亿 done.
* Research specs/plans: strict 33-field YAML/JSON, immutable versioned registration,
  statuses DRAFT→REGISTERED→RUNNING→COMPLETED/REVIEWED (independent) and stage
  EXPLORATORY (2016–2025 already viewed). Workflow DAG with checkpoints/resume/retry/
  timeout/cancel/parallel/cache invalidation; SQLite research memory (FTS5 + Chinese
  substring, 14 imported Phase 2–3.5 records, 10 historical relations); 20-check quality gate;
  independent review records; 26-section offline HTML/MD/JSON reports.
* Commands: `uv run quantlab research init|validate|register|plan|run --study-id|status|
  resume|review|reproduce|report [--json]`; `benchmark audit [--run-id]`;
  `memory search|show|list|import|duplicates|relate`; `tools list|describe`;
  `data inspect`; `factor describe`; `shadow status|generate|validate|evaluate|report`.
* Real studies (exploratory): `study_001_low_amount` (65 unique engine runs / 66 recorded attempts, 217s) — A +318.73%
  full / +235.03% aligned vs EW +56.93% / +127.96%; cap+industry neutral E +99.36% /
  +97.60% (aligned below EW), F controls negative; residual RankIC strong statistically
  but not tradable independent Alpha; `study_002_single_vs_multifactor` (27 engine runs / 27 attempts,
  107s) — aligned 2019-07..2025-12 low_amount +235.03% vs C1 −15.71%, C5 +30.49%,
  Ridge +20.32%, LightGBM +5.03%; decomposition shows execution/cost/turnover losses.
* True prospective shadow records = 0 (latest bar 2026-12-23, target 2026-12-24 passed;
  evaluate marks 8 BACKFILLED + 8 MISSED). No broker/live orders; timer examples only.
* Skills: `quant-research` (unified), `quant-data-audit`, `quant-factor-analysis`,
  `quant-backtest`, `quant-risk-analysis`, `quant-research-review`,
  `quant-research-memory`, `quant-research-report`; shared core
  `skills/_shared/research-agent-core.md`.

## Phase 4.1 — Declarative generic research engine

New research within existing capability is expressed as a **Research Spec V2** YAML/JSON
(`apiVersion: quantlab/v2`, examples under `configs/research/v2/`) and executed by a generic
compiler/executor — no per-study Python module, no `research_id` dispatch:

```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
uv run quantlab capabilities --json                      # usable/unavailable operators, fields, benchmarks, data gaps
uv run quantlab operator list --json                     # unified registry (109 ops; unavailable ones have reasons)
uv run quantlab research examples --json                 # executable example specs
uv run quantlab research validate --config configs/research/v2/003_low_volatility.yaml --json
uv run quantlab research compile  --config configs/research/v2/003_low_volatility.yaml --json
uv run quantlab research explain  --config configs/research/v2/003_low_volatility.yaml --json
uv run quantlab research register --config configs/research/v2/003_low_volatility.yaml --json
uv run quantlab research run --study-id research_003_low_volatility --json
uv run quantlab research status --id research_003_low_volatility --json
uv run quantlab research report --id research_003_low_volatility --json
uv run quantlab research reproduce --id research_003_low_volatility --mode cache_verification --json
uv run quantlab artifact verify --json
```

Core modules: `src/quantlab/engine/` (`spec_v2`, `expressions`, `operators`, `expander`,
`lineage`, `compiler`, `executor`, `analytics`, `matched_random`, `report`, `registry`).
Artifacts: `artifacts/research/phase4_1/` (runs, reports, lineage SQLite). Legacy Phase 4
artifacts under `artifacts/research/phase4/` are preserved; V1 commands remain backward
compatible. Docs: `docs/PHASE4_1_*.md`, `docs/RESEARCH_SPEC_V2.md`, `docs/RESEARCH_COMPILER.md`,
`docs/OPERATOR_REGISTRY.md`, `docs/FACTOR_EXPRESSION.md`, `docs/ARTIFACT_LINEAGE.md`,
`docs/REPRODUCIBILITY.md`, `docs/GENERIC_ENGINE_ACCEPTANCE.md`, `docs/research/003..006*.md`.

## Phase 5 — AI Paper Research & Replication

* Docs: `docs/PHASE5_DESIGN.md`, `PHASE5_PROGRESS.md`, `PHASE5_RESULTS.md`, `PHASE5_REVIEW.md`,
  `PHASE4_1_CORRECTIONS.md`, `PAPER_REGISTRY.md`, `PAPER_READER.md`, `PAPER_UNDERSTANDING.md`,
  `FORMULA_TRANSLATION.md`, `REPLICATION_PROTOCOL.md`, `PAPER_KNOWLEDGE_BASE.md`, `PAPER_AGENT.md`,
  `docs/papers/001_momentum.md`, `002_amihud.md`, `003_volatility.md`, `004_reversal.md`,
  `CROSS_PAPER_ANALYSIS.md`, `BLIND_REPLICATION.md`.
* Code: `src/quantlab/papers/` (`registry`, `reader`, `understanding`, `formula_translation`,
  `planner`, `spec_gen`, `compare`, `knowledge`, `report`, `pipeline`);
  `src/quantlab/engine/paper_methods.py` (overlapping portfolios, quantile sorts, bivariate sorts,
  Fama-MacBeth/HAC, monotonicity, rolling/sub-period, cap/equal weight, formation/holding).
* Phase 5.0 fixes: evidence-derived quality gate (delisting/tradability/reproducibility, fault
  injection), effective-universe cross-section transforms (`reference_universe: effective|base|fixed`),
  composed feature expressions (feature refs, cycles/undefined/provenance/reuse/truncation),
  `rolling_beta` / `rolling_residual_std`, `market_return` local market proxy field.
* Commands: `uv run quantlab paper import|list|show|search|inspect|versions|status|extract|sections|read|tables|equations|references|render|evidence|add-evidence|evidence-import|analyze|formula|feasibility|plan|gaps|validate|compile|run|compare|reproduce|report|dashboard|cross-compare|method --json`;
  `uv run quantlab knowledge rebuild|search|show|related|factors|contradictions|gaps|stats --json`.
* Paper study configs: `configs/papers/*.yaml` (paper metadata/evidence/understanding/formulas/planning/
  four Spec V2 variants/methodology/standardized comparisons); generated Spec V2 YAMLs under
  `configs/research/phase5/<slug>/`. Local PDFs/DBs/artifacts stay under `artifacts/papers/` (git-ignored).
* Skills: `quant-paper-research` (unified), `quant-paper-reader`, `quant-paper-extraction`,
  `quant-formula-translation`, `quant-paper-replication`, `quant-paper-review`, `quant-literature-review`.
* All historical 2016–2025 / aligned studies are EXPLORATORY; true prospective records = 0.
  Cross-market A-share studies of US papers are `CROSS_MARKET_REPLICATION` and never claim original-market replication.


## Phase 6 — Autonomous Alpha Research

* Docs: `docs/PHASE6_DESIGN.md`, `PHASE6_PROGRESS.md`, `PHASE6_RESULTS.md`, `PHASE6_REVIEW.md`,
  `PHASE5_CORRECTIONS.md`, `AUTONOMOUS_RESEARCH.md`, `RESEARCH_GAP_MINING.md`, `HYPOTHESIS_PROTOCOL.md`,
  `FACTOR_FACTORY.md`, `FACTOR_DEDUPLICATION.md`, `RESEARCH_SCHEDULER.md`, `RESEARCH_CRITIC.md`,
  `RESEARCH_TRIAL_LEDGER.md`, `ALPHA_LIBRARY.md`, `FORWARD_OBSERVATION.md`,
  `docs/research/phase6_{reversal_tail,max_reversal,volatility,liquidity,signal_decay,tail_risk,autonomous_discovery}.md`.
* Code: `src/quantlab/forward/`, `src/quantlab/phase6/` (`gaps`, `hypotheses`, `factor_factory`, `dedup`,
  `scheduler`, `critic`, `ledger`, `alpha_library`, `reporting`, `common`), `src/quantlab/validation/{delisting_audit,independent_recompute}.py`.
* New CLI: `quantlab forward init|register|status|generate|evaluate|report|audit`;
  `quantlab gap discover|list|show|search|prioritize|resolve`;
  `quantlab hypothesis propose|validate|list|show|compare|register|reject`;
  `quantlab factor generate|validate|canonicalize|similarity|lineage|candidates` (extends existing factor app);
  `quantlab queue list|submit|status|run|pause|resume|cancel|history`;
  `quantlab autonomous plan|run|status|report`; `quantlab critic pre|post|list`; `quantlab ledger summary|budget`;
  `quantlab alpha show|family|lineage|candidates|rejected|leaderboard|register` (existing alpha list/compare preserved);
  `quantlab research digest`; `quantlab dashboard generate`.
* First-round studies A–F use only declarative Spec V2 YAML (`configs/research/phase6/*.yaml`) through the generic engine,
  with hypotheses/pre-critic/registration/post-critic/memory/Alpha Library records; see `docs/PHASE6_RESULTS.md`.
* Forward observation (`artifacts/forward/`) distinguishes immutable provenance (`TRUE_PROSPECTIVE`/`BACKFILLED`/`INVALID`)
  from append-only lifecycle (`PENDING`/`EVALUATED`/`MISSED`/`INSUFFICIENT_DATA`); no broker/live trading, no timers installed.
* Skills: `quant-autonomous-research` (unified) + `quant-gap-mining`, `quant-hypothesis-generation`,
  `quant-factor-discovery`, `quant-factor-deduplication`, `quant-research-critic`, `quant-alpha-library`,
  `quant-forward-observation`, `quant-research-digest`.
* All 2016–2025 (and loaded 2026) historical studies are EXPLORATORY; true prospective validation is separate.


## Phase 7 (paper trading & continuous forward validation) quick reference

* Docs: `docs/PHASE7_DESIGN.md`, `PHASE7_PROGRESS.md`, `PHASE7_ARCHITECTURE_AUDIT.md`, `PHASE7_RESULTS.md`,
  `PHASE7_REVIEW.md`, `PHASE6_CORRECTIONS.md`, `PAPER_TRADING.md`, `PORTFOLIO_ACCOUNT.md`, `ORDER_MANAGEMENT.md`,
  `PAPER_BROKER.md`, `DAILY_PIPELINE.md`, `DAILY_SCHEDULER.md`, `FORWARD_PROTOCOL_V3.md`,
  `ACCOUNT_RECONCILIATION.md`, `RISK_MONITOR.md`, `DAILY_DASHBOARD.md`, `DISASTER_RECOVERY.md`, `DAILY_OPERATIONS.md`.
* Code: `src/quantlab/paper/` (`account`, `positions`, `oms`, `broker`, `data`, `pipeline`, `signals`, `protocol`,
  `track_a`, `risk`, `attribution`, `dashboard`, `scheduler`, `digest`, `replay`, `db`, `models`, `util`),
  `src/quantlab/forward/protocol_v3.py`, `src/quantlab/phase6/residual_fixes.py`.
* Commands: `uv run quantlab account init|list|show|positions|ledger|transactions|performance|reconcile`;
  `orders list|show|rejected`; `trades list|export`; `daily plan|run|status|resume|audit|report|history|digest|replay`;
  `scheduler status|doctor|install --dry-run|uninstall --dry-run|log|example`; `attribution daily|account|position`;
  `dashboard paper`; `forward digest`; `forward generate --protocol v3`.
* Practice/account properties: paper simulation only (no broker/live orders/real money); 7 paper accounts P001..P007
  (1,000,000 CNY each) + B001 theoretical EW / B002 CSI500 theoretical NAV; Decimal ledger with conservation checks,
  T+1, board lots, min commission/historical stamp duty/transfer fee, slippage embedded once, dividends/bonus/delisting;
  reconciliation blocks settlement on conservation errors; no system timers installed without owner authorization.
* Production 9 TRUE_PROSPECTIVE 2026-12-29 predictions are read-only and imported into paper accounts (protocol frozen
  2026-12-29 19:47 CST before 2026-12-30 open, continuous eligible); real simulated fills PENDING until 2026-12-30 data,
  realized forward returns PENDING until 2026-12-31 data; historical replay is always `HISTORICAL_REPLAY`/DEMO.
* Skills: `quant-daily-run`, `quant-paper-trading`, `quant-forward-observation`, `quant-account-analysis`,
  `quant-risk-monitor`, `quant-daily-report`, `quant-trading-diagnosis`.

## Phase 7.1 (reliable daily operations, execution parity & observability) quick reference

* Docs: `docs/PHASE7_1_DESIGN.md`, `PHASE7_1_PROGRESS.md`, `PHASE7_1_RESULTS.md`, `PHASE7_1_REVIEW.md`,
  `EXECUTION_PARITY.md`, `DATA_READINESS.md`, `PREDICTION_PUBLISHER.md`, `DAILY_AUTOMATION.md`,
  `SYSTEM_OBSERVABILITY.md`, `BACKUP_RECOVERY.md`, `RUNTIME_EXPORT.md`, `WEB_API_READINESS.md`,
  `docs/runtime/latest.{md,json}`, `daily/`, `forward_summary.json`, `account_summary.json`,
  `health_summary.json`, `dashboard_preview.png`, `screenshots/dashboard_overview_1440.png`.
* Code: `src/quantlab/operations/` (`readiness`, `automation`, `reference`, `parity`, `publisher`,
  `logs`, `health`, `runtime_export`, `backup`, `webapi`, `simdata`, `scheduler_sim`); extensions to
  `paper/{pipeline,signals,track_a,protocol,scheduler,dashboard,oms}`.
* Commands: `quantlab daily run --date auto [--dry-run] [--no-update]`, `daily doctor|resume|status|history`;
  `data readiness [--write]`, `data calendar-check`; `parity run --experiment A|B|C|compare|explain|report`;
  `prediction audit|list|verify|lineage`; `scheduler status|doctor|gate|simulate|install --dry-run|uninstall --dry-run`;
  `health [all|data|forward|paper|scheduler|account]`; `logs list|show|errors`; `trace show`;
  `runtime export|verify|summary|diff`; `backup create|list|verify|restore --dry-run|status`.
* Readiness is per-trading-day/dataset (`READY/PARTIAL/STALE/WAITING_FOR_PROVIDER/DEGRADED/BLOCKED`),
  required indices 000300/000905/000852/932000; incremental update retries/backoff/partial resume/audit.
* Parity compares L1..L10 (raw data → universe → factor → ranking → targets → orders → fills → fees →
  cash/positions → NAV) with an independent reference implementation; OMS releases buy reservations
  before sequential execution and sorts `(SELL first, symbol, order_id)` (before/after parity fix).
* Prediction publisher grades: `LEGACY_V1`, `LEGACY_V2`, `PERSISTENCE_CONFIRMED_V3`, `UNVERIFIED`,
  `INVALID`; bare `frozen_at` is not prospective proof; the original 9 stay `LEGACY_V2`.
* Track A freezes full eligible cross-sections for full-market Rank IC/decay/quantiles/stability; protocol
  frequencies daily/weekly/biweekly/monthly/every_n_trading_days/custom; Track A never forces Track B rebalance.
* Scheduler uses explicit Shanghai→host conversion, stable deployment path, rollback commit, clean-env
  checks and safe same-day skip; 13-step isolated simulation passes; no timer installed.
* Structured JSON logs `artifacts/logs/operations.jsonl` with `trace_id`; health states/metrics;
  reserved metrics exporter interface (no Prometheus/Grafana/ES).
* Runtime export is field-allowlisted and verified (no holdings/tickers/weights/raw bars/secrets/paths/SQLite);
  layers FORWARD_PAPER/HISTORICAL_REPLAY/SYNTHETIC_TEST are explicit. Backups use SQLite online snapshots,
  manifest hashes and isolated restore drills; historical backups are never deleted.
* Production 2026-12-30 real data/fills/returns remain PENDING; historical studies remain EXPLORATORY.

## Phase 8 (read-only web workspace) quick reference

* **Commands:** `uv run quantlab [--data-dir DIR] [--artifacts-dir DIR] web [--port 8787] [--dev] [--demo] [--mode FORWARD_PAPER|HISTORICAL_REPLAY|DEMO] [--replay-window 60d|250d] [--frontend-dir DIR]` (binds `127.0.0.1` only; serves built `web/dist`); `uv run quantlab web doctor [--json]`.
* **Frontend build/dev:** `cd web && npm ci && npm run build` (production, served by FastAPI); `npm run dev` (Vite proxy to `127.0.0.1:8787`, use with `quantlab web --dev`). Checks: `npm run typecheck`, `npm run lint`, `npm test` (Vitest), `npx playwright test` (E2E; real Chrome), `node e2e/perf.mjs`, `node e2e/capture.mjs docs ../docs/screenshots/phase8`.
* **Code:** `src/quantlab/web/` (`app.py`, `config.py`, `dependencies.py`, `sqlite_ro.py`, `cache.py`, `doctor.py`, `schemas/`, `serializers/`, `routers/`, `services/{context,overview,paper,forward,factors,research,experiments,papers,data_center,operations,search,demo}.py`); frontend `web/src/{api,components,charts,pages,state,i18n,lib,styles}`; tests `tests/unit/test_phase8_web.py`, `tests/integration/test_phase8_web_{cli,real}.py`, `tests/phase8_helpers.py`, `web/src/**/*.test.ts(x)`, `web/e2e/app.spec.ts`; benchmark `scripts/benchmark_phase8_web.py`; parity reference `configs/web/parity_reference.json`.
* **Modes (strictly isolated):** `FORWARD_PAPER` (default; real read-only `artifacts/paper/paper.sqlite` + `artifacts/forward/forward.sqlite`), `HISTORICAL_REPLAY` (`artifacts/paper/replay/phase7_{60d|250d}/paper.sqlite`; never forward evidence), `DEMO` (in-memory synthetic `services/demo.py`; never reads production). Every response carries `data_mode`, `data_version`, `query_time` (`Z`), `query_time_cst`, `read_only`; DEMO adds `synthetic_demo: true`.
* **Read-only guarantees:** GET/HEAD/OPTIONS only (writes → 405 `read_only_violation`); no SQL/path endpoints; SQLite `read_only_uri` (`immutable=1` only when `-wal` absent/empty; plain `mode=ro` for unmerged WAL; `PRAGMA query_only=ON`); controlled PDF by registry document ID only inside `artifacts/papers/files`; text sanitisation + CSP; no CORS in production; production DB bytes hash-verified unchanged.
* **Forward counting fix:** `quantlab.operations.runtime_export.count_forward_outcomes` + 9 split metrics (`forward_predictions_total`, `forward_true_prospective`, `forward_backfilled`, `forward_invalid`, `forward_evaluation_records`, `forward_valid_realized_returns`, `forward_pending`, `forward_waiting_for_data`, `forward_failed`); valid realised return requires TRUE_PROSPECTIVE + EVALUATED + finite plausible return + no duplicate conflicts; legacy INSUFFICIENT_DATA/BACKFILLED/INVALID excluded. Production (2026-12-30): 18 predictions, 9 true prospective, 9 backfilled, 9 evaluation records, **0 valid realised returns**, 9 pending, 9 insufficient.
* **Phase 6 primary metric fix:** alphas without explicit `primary_signal_id`/`primary_factor_id` are `PENDING_CONFIRMATION` with `primary_metric: null` (never default first Rank IC metric).
* **UX rules:** default zh + complete en; light/dark/system; red-up/green-down default + switch; risk colours independent; null/missing shown as `—` (never 0), real zero shown as `0.00%`; glyph + text status; dense tabular numerals; URL-persisted tabs/filters/detail IDs; ⌘/Ctrl+K global search; CSV export for positions; time/format helpers in `web/src/lib/format.ts`.
* **Data honesty:** forward cross-section analytics / per-factor rolling IC / factor return correlation / Top-N overlap / neutralisation exposures / annualized metrics with insufficient sample are N/A with explicit reasons; parity is PARTIAL (`60d after-fix L1–L10 PASS`, `250d independent L1–L5 only`, legacy engine NOT full parity); raw parity JSONs are not committed; restore drill not re-executed by web; 2026–12-30 data pending.
* **Docs:** `docs/PHASE8_DESIGN.md`, `PHASE8_PROGRESS.md`, `PHASE8_RESULTS.md` (22 acceptance answers), `PHASE8_REVIEW.md`, `PHASE8_DATA_MAPPING.md`, `WEB_WORKSPACE.md`, `WEB_ARCHITECTURE.md`, `WEB_API.md`, `WEB_USER_GUIDE.md`, `WEB_VISUAL_REVIEW.md`, `WEB_PERFORMANCE.md`, `PHASE8_GALLERY.md`, `docs/screenshots/phase8/`; skill `skills/quant-web-workspace/`.


## Phase 8.3 (AI research assistant & Job Center) quick reference

* **Commands:** `uv run quantlab web [--port 8787]` auto-initializes the assistant runtime and embedded job worker on startup; `uv run quantlab web doctor [--json]`; `uv run quantlab agent doctor [--json] [--require-real]`; `uv run quantlab jobs list|status [job_id] [--json]`; `uv run quantlab forward daily-generate|daily-evaluate|daily-status [--json]`; `uv run python scripts/benchmark_phase83.py [--mode DEMO|FORWARD_PAPER] [--json]`.
* **Execution APIs (separate authenticated layer; hidden from read-only OpenAPI):** `GET /api/v1/auth/bootstrap` issues local session cookie + CSRF token; `GET /api/v1/assistant/agents|tools|metrics`, `GET/POST /assistant/quick-query`, `POST /assistant/context`, `GET/POST/PATCH/DELETE /assistant/sessions[...]`, `POST /assistant/sessions/{id}/messages|stop|regenerate`, `GET /assistant/sessions/{id}/events` (SSE, Last-Event-ID), `GET /assistant/sessions/{id}/tool-calls`, `GET/POST /assistant/research/plans[...]`, `GET/POST /jobs[...]`, `POST /jobs/{id}/cancel|retry`, `GET /jobs/{id}/artifacts/{aid}`, `GET/POST /notifications[...]`. All writes require `X-QuantLab-CSRF`; Host/Origin loopback allow-list; 256 KiB body limit; existing GET API remains strictly read-only (non-safe methods 405).
* **Code:** `src/quantlab/assistant/` (`store`, `security`, `runtime`, `context`, `tools`, `events`, `notifications`, `jobs`, `job_exec`, `research_spec`, `service`), `src/quantlab/web/routers/assistant.py`, `src/quantlab/web/app.py`, `src/quantlab/paper/daily_observation.py`; frontend `web/src/api/assistant.ts`, `state/AssistantState.tsx`, `components/{Markdown,AssistantChat,AssistantPanel,NotificationsBell,AIBriefing}.tsx`, `pages/{JobsPage,AssistantWorkspacePage}.tsx`, `web/e2e/{assistant.spec.ts,capture_phase83.mjs}`. Runtime data under `<artifacts>/web_agent/` (assistant.sqlite, sandbox/, jobs/<job_id>/); daily factor observation under `<artifacts>/paper/daily_observation/`.
* **Agent runtimes:** real Claude Code 2.1.358 in restricted tool-free structured mode (`--restricted --tools "" --strict-mcp-config --output-format stream-json`, `--resume` verified); real Codex CLI 0.180.0 (`exec --json --sandbox read-only --skip-git-repo-check`, `exec resume <id> -c sandbox_mode="read-only"` verified); Mock for DEMO/tests only (never silent fallback); OpenCode reserved/unavailable. Models never get shell/SQL/file tools; only whitelisted QuantLab tool requests validated/executed locally. Never use permission-bypass flags.
* **47 local tools** (account analysis, forward, factor, research, papers, data/ops, controlled research validate/compile/estimate/submit/cancel); permissions READ/ANALYZE/RESEARCH_WRITE (SYSTEM_ADMIN not exposed, FORBIDDEN absent); every invocation audited; secrets/absolute paths scrubbed; research writes create a WAITING_FOR_USER plan requiring explicit approval; default budget 30 configs / 60 min / heavy concurrency 1 / 20 GB.
* **Job Center:** single SQLite queue + embedded worker (heavy concurrency 1), isolated `job_exec` subprocess per job, types AI_ANALYSIS/FACTOR_ANALYSIS/BACKTEST/RESEARCH/PAPER_REPLICATION/AUTONOMOUS_RESEARCH/REPORT_GENERATION; states QUEUED/STARTING/RUNNING/WAITING_FOR_USER/WAITING_FOR_DATA/BLOCKED/SUCCEEDED/FAILED/CANCELLING/CANCELLED/INTERRUPTED; cancellation kills process group; restart recovery requeues recoverable / marks others INTERRUPTED (never success); idempotency + retry.
* **Frontend:** right-side non-modal resizable AI panel (shrinks main content ≥1280px, overlay drawer narrow, Cmd/Ctrl+J), persist across refresh/navigation, context attach/update/remove with page-change banner and mode isolation warning, safe Markdown/KaTeX/code/tables, collapsible tool cards, research plan cards Execute/Modify/Cancel, job progress/results, stop/regenerate/copy/export Markdown; `/assistant` fullscreen workspace; `/jobs` & `/jobs/:id` Job Center primary nav; in-app Notification bell (unread/action, all/unread, mark read/all, click navigate); Overview AI Research Briefing; zh/en, light/dark/system; 21 screenshots `docs/screenshots/phase8_3/`.
* **P0/P1 corrections:** `docs/PHASE8_CORRECTIONS.md`; daily observation legitimately generated 9 TRUE_PROSPECTIVE V3 observations for 2026-12-30 on 2026-12-31 09:14 CST (dv_5d0a2d11d41b, 5,028 eligible); steps 13/14 unchanged; 210 order audit + adj_factor root cause (no fabricated repair); 7 PAPER PnL reconciles exactly to -38,234.21 CNY.
* **Acceptance:** real first-day PnL via Claude Code (3 turns, 20 tool calls) → `docs/acceptance/first_day_pnl_analysis.md`; real research plan + real engine job (`job_20261231014521_131516a4`, ~10.6 s); real job cancel; scenarios 1–15 → `docs/acceptance/natural_language_scenarios.md`; production DB hashes unchanged; tests backend 580 passed/2 skipped, frontend 42, Playwright 24/24, ruff clean.
* **Honest gaps:** Codex shell cannot be fully disabled (read-only sandbox + empty cwd + protocol), Codex item-level streaming; benchmark B001/B002 placeholder on 2026-12-30; attribution NO_PRIOR_DAY; 4 stale adj factors; 23 theoretical fills above day high; historical research EXPLORATORY; some scenario queries return honest gaps.
* **Docs:** `docs/PHASE8_3_DESIGN.md`, `PHASE8_3_PROGRESS.md`, `PHASE8_3_RESULTS.md` (28 acceptance answers), `PHASE8_3_REVIEW.md`, `PHASE8_3_GALLERY.md`, `PHASE8_CORRECTIONS.md`, `AGENT_RUNTIME_AUDIT.md`, `AGENT_ADAPTERS.md`, `AGENT_GATEWAY.md`, `AGENT_CONTEXT.md`, `AGENT_TOOLS.md`, `AGENT_PERMISSIONS.md`, `JOB_CENTER.md`, `NOTIFICATION_CENTER.md`, `AGENT_PERFORMANCE.md`, `AI_ASSISTANT_USER_GUIDE.md`, `docs/acceptance/*`; skill `skills/quant-ai-assistant/`.

## Phase 8.3.1 (paper trading integrity & AI performance) quick reference

* Docs: `docs/PHASE8_3_1_DESIGN.md`, `PHASE8_3_1_RESULTS.md`, `PHASE8_3_1_REVIEW.md`,
  `PHASE8_3_1_GALLERY.md`, `PHASE8_3_1_ACCOUNTING_AUDIT.md`, `PHASE8_3_1_BENCHMARK.md`,
  `PHASE8_3_1_EXECUTION_MODEL.md`, `PHASE8_3_1_PERFORMANCE.md`,
  `PHASE8_3_1_FIRST_DAY_ANALYSIS.md`, `docs/acceptance/phase8_3_1_ai_acceptance.{md,json}`,
  `docs/screenshots/phase8_3_1/` (17 unique screenshots + `_capture_report.json`).
* **Benchmark v2**: `paper/benchmark.py`; matched interval = first-day open→close (account
  built at open), later close→close; standard close-to-close always reported separately;
  B001 PIT equal-weight gross price proxy (missing bars excluded/counted, never 0-filled);
  B002 local index_bars; statuses READY/PARTIAL/MISSING/NOT_TRADING_DAY/WAITING; null + reason
  when unavailable; excess = arithmetic `a−b` and geometric `(1+a)/(1+b)−1`. Production
  ORIGINAL placeholder rows are preserved and shown via read-only derived v2 view
  (`RESTATED_DERIVED_BENCHMARK_VIEW`).
* **Execution v2**: `paper/execution_model.py`; `THEORETICAL_OPEN_V1` legacy rows vs
  `THEORETICAL_OPEN_V2` (reference/execution_price=raw open, execution_notional,
  effective_price/effective_notional, commission/stamp/transfer, slippage_cost/impact_cost,
  total_execution_cost, execution_model_version); slippage/impact embedded once in effective
  price; cash identity `execution_notional ± total_execution_cost`; high/low audit-only never
  clip; copy-only migration (`paper execution-migrate`, dry-run default, refuses in-place
  production apply). V1/V2 isolated first-day replay (`paper execution-audit --replay`)
  proves identical cash/equity/NAV/PnL/fees and separates execution_notional(−slippage) /
  execution-price-above-high (0 vs 23).
* **Independent reconciliation**: `paper/reconciliation.py`; CLI `paper reconcile|audit|
  execution-audit|benchmark-check|execution-migrate` with `--date/--start/--end/--account`,
  Markdown default / `--json` / `--output`, non-zero exit on errors/unavailable benchmark.
  Checks cash+market=equity, equity roll-forward, cash/position rebuild from raw trades/
  ledger, fee/ledger consistency, duplicates, future-dated/PIT rows, attribution sum,
  benchmark interval/status. Production 2026-12-30: 9/9 PASS, 0 errors, 9 preserved-
  placeholder warnings.
* **Attribution v2**: first-day `FIRST_DAY_OPEN_BUILD` (overnight 0, intraday close−open,
  slippage/impact/commission/stamp/transfer/corporate action/residual mutually exclusive;
  missing bars → PARTIAL with residual); subsequent days granular; benchmark-relative view
  non-additive; ORIGINAL `NO_PRIOR_DAY` rows preserved, Web derives v2 read-only. P005 exact
  ledger equity **1,005,581.59** (old 1,005,581.18 differed by 0.41).
* **AI performance**: compact tool catalog; data-version+context-keyed tool result cache
  (READ/ANALYZE, TTL 30 s, still audited); bounded parallel READ/ANALYZE tool batches
  (≤3, batch JSON `quantlab_tool_requests`); `timings.breakdown` (request/queue/runtime
  startup/model first event+text/tool wall/per-tool/model runtime recorded only/response
  finalize/total/rounds); UI elapsed/current step/completed steps/cache badge/data
  provenance strip. Real 8-question acceptance n=8 all READY: first event p50 166 ms,
  first visible p50 12.3 s (p95 56.5 s), e2e p50 27.3 s (p95 62.9 s); external model is
  bottleneck (p95 targets not met; disclosed).
* **Web**: compact benchmark/accounting strip on Overview/Paper/Account Detail; benchmark/
  excess columns; Trades execution audit strip + V2 columns + click-row detail; granular
  attribution/cost breakdown/benchmark-relative; independent recon panel; DEMO
  `SYNTHETIC_DEMO` vs FORWARD_PAPER `READY/PASS` distinct; visual QA 390/1280/1440/1920,
  zh/en, light/dark, 17 unique screenshots / 46 assertions.
* **Protection**: production paper/forward DB hashes unchanged; no migration applied; no
  production predictions/accounts/observations modified; temp-copy read-only servers for
  real screenshots; no broker/live orders/timers. Tests: backend 606 passed/2 skipped,
  ruff clean; frontend 50 Vitest/28 Playwright; `tests/unit/test_phase8_3_1_integrity.py`.


## Phase 8.3.2 (runtime consistency, deployment & daily operations) quick reference

* **Docs:** `docs/PHASE8_3_2_DESIGN.md`, `PHASE8_3_2_RESULTS.md`, `PHASE8_3_2_REVIEW.md`,
  `PHASE8_3_2_GALLERY.md`, `RUNTIME_OPERATIONS.md`, `docs/acceptance/phase8_3_2_ai_acceptance.{md,json}`,
  `docs/screenshots/phase8_3_2/` (30 unique screenshots + `_capture_report.json`).
* **Code:** `src/quantlab/operations/{runtime_identity,deployment,benchmark_authority,forward_summary,run_manifest}.py`,
  `web/services/ops.py`, `web/routers/operations.py` (`/ops/*`), `web/components/OpsPanels.tsx`,
  `scripts/{phase83_2_ai_acceptance,verify_phase8_3_2_deploy}.py`, `web/e2e/capture_phase832.mjs`.
* **Commands:**
  `uv run quantlab ops version|doctor|status|verify|deploy|restart|rollback|snapshot-previous [--json]`
  (`deploy --dry-run` default; `--apply --port 8787` performs local deployment;
  `ops deploy --apply` builds frontend, snapshots a deterministic content-hashed
  release, smoke-tests candidate, re-checks active jobs, gracefully switches,
  rolls back to the preserved previous release on failure; identical redeploy is
  an idempotent no-op; never git pull/reset, never stops non-QuantLab processes,
  refuses active jobs/uncommitted changes; first unmanaged deploy requires
  `ops snapshot-previous --commit <rev> --frontend-dist <dist> --apply` or
  explicit `--accept-no-rollback`; all preflight/read/Web GET paths create no
  directories);
  `uv run quantlab ops scheduler status|install|uninstall|enable|disable|logs [--dry-run|--apply]`;
  `uv run quantlab ops forward-summary|benchmark|manifest [--json]`;
  `uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json`.
* **Runtime identity:** eager process-start snapshot (real OS start time) vs
  source HEAD vs frontend build; states `CONSISTENT/SOURCE_AHEAD/RESTART_REQUIRED/
  FRONTEND_OUTDATED/MIXED_VERSION_RISK/UNKNOWN` (dirty-at-start → RESTART_REQUIRED);
  health no longer lazily reports current git HEAD; historical unknown versions
  are `UNKNOWN` with evidence (never fabricated).
* **Benchmark authority:** single canonical resolver across Web/Overview/AI/CLI/
  digest/export; real 2026-12-31 B002 derived NAV 1.025369 (daily +2.106431%,
  cumulative +2.536861%), B001 1.005853 (+0.5853%), Overview relative −2.6597% /
  −0.7082%; 7 accounts 7,000,000 → 6,961,765.79 → 6,991,399.56 (capital-weighted
  daily +0.425665%, arithmetic excess −1.680767%); PAPER benchmark-level fields
  standardised with separate `account_*` fields and restatement reasons; original
  4 placeholder rows preserved; reconciliation keeps truthful ERROR (11 errors)
  but classifies `accounting_ok=true` / `benchmark_restatement_ok=false`
  (`publishable_absolute=true`, `excess_publishable=false`).
* **Forward tracks:** `CONTINUOUS_PAPER_ACCOUNT_FORWARD` (forward.sqlite: 18 frozen,
  9 TP / 9 BACKFILLED, 14 evaluated, 4 partial, 6 valid returns) and
  `DAILY_FACTOR_OBSERVATION_V3` (daily.sqlite: 18 frozen, 9 evaluated, 9 pending)
  always separate; V3 rows visible on Web/AI; legacy missed audit uses weekly
  account cadence.
* **Scheduler:** NOT installed/enabled by default; dry-run and owner-authorized
  `--apply` + `QUANTLAB_ALLOW_TIMER_INSTALL=1` only; validated `--label`;
  `timeout_minutes` enforced; daily flow creates idempotent
  `backup_daily_<YYYYMMDD>` only after COMPLETED/COMPLETED_WITH_WARNINGS and
  updates the run manifest append-only on resume.
* **Acceptance:** real AI 10 questions re-run on clean final deployment + real
  Claude Code; 31 screenshots (incl. all Operations tabs checked at 390) / 32+
  checks; clickable abnormal status reasons; production 8787 NOT restarted
  (final deploy pending coordinator after review/merge); production DB hashes/
  mtimes unchanged.


## Phase 8.4.1 — Agent-native quant research

* **Baseline first (EXPLORATORY, 2016-2025, `dv_3d1780008440`):** low-volatility 20/60/120d
  baseline committed before platform/Skill changes — H1/H2 statistically supported
  (20d RankIC -0.0595, HAC t -7.60; full-control -0.0384, t -9.09), H3 NOT supported
  for frozen primary weekly Top30 next-open strategy (-35.89% cumulative, Sharpe -0.307,
  costs 297,758 CNY, turnover 35.55x vs theoretical EW +56.93%, CSI500 -1.97%); quality
  gate FAIL (survivorship/delisting), truncation test PASS. Evidence:
  `docs/research/phase8_4_1_baseline_low_volatility.md`,
  `docs/research/phase8_4_1_baseline_metrics.json`,
  `configs/research/phase8_4_1/`.
* **Capabilities:** `quantlab doctor --json`; `data catalog|describe|quality`;
  `factor evaluate|neutralize|correlate` (arbitrary safe expressions, PIT controls,
  truncation look-ahead); `lab backtest run|status|results|compare` (Spec V2 engine:
  next-open, costs, benchmarks, quality gate); `lab experiment create|fail|list|show|
  compare|reproduce|import-study` (immutable records mirroring existing Run Manifest);
  `lab report generate|inspect|export`; `lab quality validate|audit|bias-check`;
  `lab workspace init|show` (`artifacts/research/<research_id>/`, directory isolation
  only, NOT an OS sandbox).
* **Skills:** `skills/quantlab/SKILL.md` router + references for data-discovery,
  factor-research, backtesting, experiment-management, research-validation, research-report;
  existing `quant-*` skills updated with pointers.
* **Docs:** `docs/PHASE8_4_1_CAPABILITY_AUDIT.md`, `PHASE8_4_1_DESIGN.md`,
  `PHASE8_4_1_RESULTS.md`, `PHASE8_4_1_REVIEW.md`, `PHASE8_4_1_CORRECTIONS.md`
  (independent acceptance A/B/C integrated; reviews A–D at cf32e6a FIX REQUIRED, fixes
  applied, re-review pending coordinator), `AGENT_RESEARCH_GUIDE.md`,
  `AGENT_TOOL_CATALOG.md`.
* **Acceptance integration (post-8.4.1):** fresh independent Agent sessions A (low-vol),
  B (short-term reversal), C (unregistered AS20 factor) completed; sanitized evidence
  under `docs/research/phase8_4_1/`. Measured A: 62 engine experiment entries (21 lab
  workspace records on disk at c93f117; multi-period ingestion fixed at HEAD), vol20 RankIC
  -0.0595 (t -7.60), portfolio -35.89% cum vs EW +56.93%; B: 34 engine experiment ids + 1 failed attempt (27 lab records on disk at c93f117),
  reversal RankIC +0.0656 (t 6.75), H2 tradable edge rejected (-87.14% cum, costs
  406,961 CNY); C: unregistered expression `subtract(divide(amount, rolling_mean(lag(amount,1),20)),1)`,
  RankIC -0.0331 (t -7.93), high-side -98.66% (H1 rejected); all EXPLORATORY, quality
  gate FAIL survivorship/delisting, reproduce cache IDENTICAL/full NUMERICALLY_EQUIVALENT.
  Acceptance fixes: reproduction evidence ingestion, matched-random key collision
  disambiguation, sub-period index benchmark `by_period`, cost component fields/policy,
  `--output` and benchmark `operator describe`, control syntax, Spec V2 `every_n`.
  See `docs/PHASE8_4_1_RESULTS.md` §4–§7 and `docs/PHASE8_4_1_REVIEW.md`.


## Phase 8.4.2 — Agent-generated factors & controlled research execution

* **Custom factor SDK (generic, no core source edits):** `research workspace create/inspect`;
  `factor init|register|test|run|inspect|versions|diff|restore|reproduce`; unified
  `factor validate` (expression or Python custom factor); declarative expression path
  (safe engine, no approval) + Python `CustomFactor` SDK (workspace `factor.py`, dense PIT
  arrays, trailing-only, no labels). Factors are versioned research assets under
  `artifacts/research/<research_id>/factors/<factor_id>/` (immutable content hashes,
  lifecycle DRAFT→VALIDATING→VALIDATED→RESEARCHED, never auto-promoted to paper trading).
* **Controlled execution:** `research execution backends|approve|list|status|cancel`.
  `TrustedSubprocessBackend` runs only explicitly reviewed/approved code (approval bound
  to code/metadata/auxiliary file hashes + approver + review hash; no auto-approval or
  bypass; approval is procedural, not cryptographic) and is honestly labelled **NOT an OS
  sandbox**; it enforces wall timeout, `RLIMIT_CPU`, `RLIMIT_FSIZE`, approximate RSS-poll
  kill, concurrency lock, sanitized env and process-group cleanup (lock acquired before PIT
  slice write; input arrays cleaned on every exit incl. `E_EXECUTION_BUSY`;
  `tmp_quota_not_enforced`). `IsolatedContainerBackend` (Docker/Podman hardened command
  builder mounting work dir `/code:ro` + `--code /code/<file>`, same flags in test mode,
  RUNNING record/cancel, minimal `docker/Dockerfile.research`, live probe) is **UNAVAILABLE**
  on the development host (no daemon/machine/VM) and returns exact install/enable
  instructions instead of silently falling back. **Approval is required for Python on
  every backend** (fail-closed; unapproved container request returns `APPROVAL_REQUIRED`).
  Workspace tests/reference must match the registered version snapshot
  (`E_FACTOR_CONTENT_MISMATCH`). Default factor-compute limits: 4 CPU / 8 GiB / 15 min /
  concurrency 1 / 512 MiB output; full backtest engine not capped at 8 GiB (baseline peak
  ~8297 MB).
* **Unified validation:** 18 checks expression / 19 Python (adds advisory static scan)
  incl. output schema/time index/NaN/Inf/coverage/constant/extremes, NaN injection,
  short-history boundary, repeat determinism, symbol permutation, finite-support-aware
  3-way truncation + future perturbation (min finite overlap=10, no vacuous PASS), duplicate
  heuristic vs built-ins (mean cross-sectional rank correlation on a finite-rich sample),
  optional independent reference (missing/stub/unapproved = non-blocking WARN; reuse/
  mismatch FAIL) and resource limits. Executed validation evidence is append-only immutable
  (`validation_records/`; `validation.json` = first executed validation, no registration
  placeholder, legacy null upgraded once, non-null never overwritten); blocked preflight
  (`APPROVAL_REQUIRED`/`UNAVAILABLE`/`CONTENT_MISMATCH`) is ephemeral with status-specific
  `next_actions`. `factor restore` restores snapshotted tests/reference (absent optional
  files are non-blocking; present changed/extra files give `E_FACTOR_CONTENT_MISMATCH`);
  version ordering is semantic (`1.10.0 > 1.9.0`, `2.0.0 > 2.0.0-rc1`); pre-upgrade
  `metadata_hash` records stay compatible via the legacy hash scheme. Limit: checks cannot
  alone prove absence of look-ahead; combined with PIT slice boundary and data-access
  controls. Quantile analytics label the actual horizon and report non-overlapping
  horizon-aligned period metrics (not weekly portfolio returns) when `horizon_days >
  signal_spacing_days` (e.g. 20d at weekly signals).
* **Web (read-only, minimal):** Factor Library/Detail pages include custom factor source/
  Agent-generated badges, Python definition, version, validation status/failed reasons,
  runs/resource usage/isolation claim, experiments, reproduction and report artifact path.
  Existing GET-only security unchanged; DEMO remains isolated synthetic data.
* **Skills/docs:** `skills/custom-factor-development/`, `skills/research-execution/`,
  `skills/factor-validation/`, updated `skills/quantlab/SKILL.md` router; docs
  `PHASE8_4_2_{EXTENSION_AUDIT,DESIGN,RESULTS,REVIEW,CORRECTIONS}.md`, `CUSTOM_FACTOR_SDK.md`,
  `RESEARCH_EXECUTION.md`, `RESEARCH_ISOLATION.md`; 13 additional Phase 8.4.2 agent tool
  descriptors (79 total; `factor versions/diff/restore` and `research execution list` are
  CLI-only).
* **Portfolio backtest integration (fix):** validated custom factors (expression or
  Python) drive the existing generic Spec V2 portfolio engine through frozen factor values:
  `lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid>
  --factor-run-id <run> --research-id <study>` with PIT universe, neutralization, costs,
  EW/CSI500/random-control benchmarks, robustness/variations, immutable experiment records
  with factor lineage, deterministic report provenance and `research reproduce --mode
  cache_verification|full` (full recomputes approved factor code via the controlled backend
  then re-executes the engine; cache hash-verifies frozen values). Frozen metadata records
  code/content/metadata hashes, data_version, as_of, computed_at, period and sha256; engine
  never executes factor code.
* **Status:** implementation complete with synthetic TEST DATA tests; independent
  acceptance A–D completed (fresh Claude Code/Codex agents: custom illiquidity,
  market-model residual vol, downside/ordinary/upside beta, independent novel factor; see
  `docs/research/phase8_4_2/` and RESULTS §9); independent review round 1 A–D completed at
  `a05d30b` (FIX REQUIRED, 0 P0) and all P1 + feasible P2 findings fixed on this branch
  (`docs/PHASE8_4_2_REVIEW.md`; acceptance-report/evidence corrections in
  `docs/PHASE8_4_2_CORRECTIONS.md`). Custom factors never auto-promote to paper
  trading/formal library; container backend remains UNAVAILABLE/unverified on this host;
  trusted subprocess is not an OS sandbox; approval is procedural.
