---
name: quant-data
description: Use when initialising, syncing, validating, querying or extending quantlab's A-share data warehouse (AKShare -> raw/standardized Parquet -> DuckDB/SQLite metadata), or when investigating data gaps and source behaviour.
---

# quant-data — operate and extend the quantlab warehouse

## When to use this skill

- Initialising or syncing datasets (`data init`, `data sync`), including
  incremental updates, resuming partial syncs, or scaling to more symbols/dates.
- Checking coverage/status (`data status`), running quality checks (`data validate`),
  or answering data questions with DuckDB (`data query`).
- Adding a new AKShare endpoint, a new dataset, or another provider behind
  `DataProvider`.
- Diagnosing missing data, rate limits, timeouts or provider behaviour changes.

Read `AGENTS.md` first: the data-gap honesty rules are binding.

## Core commands

All commands run from the repo root with `uv run`; global options such as
`--data-dir`, `--artifacts-dir`, `--min-interval`, `--max-attempts`,
`--retry-delay`, `--rate-limit-delay` go **before** the subcommand.

```bash
uv run quantlab data init
uv run quantlab data sync --datasets reference
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 --start 2024-01-01 --end 2024-12-31
uv run quantlab data sync --datasets stock_bars,adj_factors --stock-symbols 600519,000001 --start 2024-01-01 --end 2024-01-31
uv run quantlab data sync --datasets index_bars --index-symbols 000300 --start 2024-01-01 --end 2024-01-31
uv run quantlab data sync --datasets st_status,suspensions
uv run quantlab data sync --datasets limit_status --start 2026-12-10 --end 2026-12-23 --limit-days 5
uv run quantlab data sync --datasets limit_status --start 2026-12-10 --end 2026-12-23 --limit-days 5 --resume
uv run quantlab data sync-all --start 2015-01-01 --concurrency 4        # full market (stocks+delisted+ETFs+indices)
uv run quantlab data sync-all --background                              # detached; query with --status
uv run quantlab data sync-all --status [--job-id ID] [--json]
uv run quantlab data sync-all --resume                                  # continue interrupted/failed tasks
uv run quantlab data sync-all --failed-only                             # retry only failed/partial tasks
uv run quantlab data update [--background]                              # daily incremental to latest closed day
uv run quantlab data validate [--json] [--show-info] [--strict]
uv run quantlab data status [--json]
uv run quantlab data coverage [--json] [--report]
uv run quantlab data audit [--json] [--no-report]
uv run quantlab data versions [--json]
uv run quantlab data restore --version <dv_id>
uv run quantlab data query --list
uv run quantlab data query "SELECT symbol, COUNT(*) AS n FROM etf_bars GROUP BY symbol" --format csv
uv run quantlab data query --dataset etf_bars --symbol 510300 --start 2024-01-01 --end 2024-01-31 --limit 10 --format table
```

Dataset tokens: `all`, `reference` (`trade_calendar`, `stock_list`,
`delistings`), `bars` (`stock_bars`/`etf_bars`/`index_bars` for supplied
symbol flags), `factors` (`adj_factors` for stocks, `etf_dividends` for ETFs),
`status` (`st_status`, `suspensions`, `limit_status`), or explicit dataset names.
Bars require `--start/--end` and the matching `--*-symbols` flag.
`limit_status` needs the trade calendar and only fetches dates in the recent
retention window (last 30 calendar days, at most `--limit-days` dates).
`--full` refetches everything; `--refresh-days N` refetches a trailing overlap;
`--refresh-factors` refetches factor/dividend snapshots.

`data sync-all` builds the universe from reference snapshots: current
`stock_list` + historically delisted `delistings` (~5,925 symbols) + configured
major broad-based ETFs (`DEFAULT_ETFS` in `data/fullmarket.py`) + benchmark
indices (`DEFAULT_INDICES`, including 932000 which is unavailable live and
recorded as a gap). It runs phases reference/status → bars+factors+dividends →
recent limit pools with a global rate limiter and configurable concurrency.
`--background` spawns a detached process and records job id/pid/progress/log in
SQLite (`jobs` table, `artifacts/jobs/<job_id>.log`); `--status` shows
progress/ETA and detects interrupted processes (resume with `--resume`).
`data update` is the daily incremental variant (tail refresh 5 days, factor and
dividend snapshots refreshed, reference + recent limit pools refreshed).
Sporadic 10 s ReadTimeouts leave tasks `partial`; rerun them with
`--failed-only`. Keep concurrency 6-8 and `--min-interval` 0.3-0.5 s (16
concurrent connections caused proxy/Sina timeouts; py_mini_racer V8 is not
thread-safe and is guarded by a shared locked decoder in the provider).

Data status snapshot (2026-12-24/25, AKShare 1.20.94, data version
`dv_aa0f5ec7e4e8`): 5,925 universe symbols (5,584 current + 341 delisted);
`stock_bars` 12,037,296 rows / 5,842 files; `etf_bars` 18,491 / 7; `index_bars`
14,550 / 5 (932000 unavailable); `adj_factors` 72,693 / 5,924; `stock_dividends`
57,694 / 5,606; `etf_dividends` 58 / 5; `st_status` 893 (SZ only);
`suspensions` 14; `limit_status` 971 rows / 14 dates. Stock completeness
**97.69%** against the reference master (12,299,159 expected listed-window
days, 284,274 missing: 48 recorded suspension, 284,226 UNKNOWN); 83 reference
symbols with no bar file, 3,283 with partial missing. Validation 0 errors / 80
warnings. `data audit` now also reports completeness dimensions (year,
exchange, board, current/delisted, continuous missing runs) and corporate-action
coverage vs `adj_factors` (1,024 factor changes since 2015 with no dividend row;
33 non-adjusting share rows — reconciled by the backtest engine, see
docs/PHASE2_DESIGN.md §4.6). See docs/DATA_COVERAGE.md,
docs/PHASE2_DESIGN.md, docs/PHASE2_RESULTS.md, docs/PERFORMANCE.md.

## Dataset map and storage

| Dataset | Partition | Source (AKShare 1.20.94) | Notes |
|---|---|---|---|
| `trade_calendar` | single | `calendar_trade_date_hist_sina()` | includes published future days |
| `stock_list` | single snapshot | `stock_info_sh_name_code`, `stock_info_sz_name_code`, `stock_info_bj_name_code` | as-of snapshot + list dates, not PIT |
| `delistings` | single snapshot | `stock_info_sh_delist`, `stock_info_sz_delist` | SSE+SZSE A-shares only, no BSE |
| `stock_bars` | per symbol | `stock_zh_a_hist_sina` → `stock_zh_a_hist_tx` → `stock_zh_a_hist_em` | unadjusted, volume shares, amount CNY |
| `etf_bars` | per symbol | `fund_etf_hist_sina` → `fund_etf_hist_em` | raw full history filtered to range |
| `index_bars` | per symbol | `index_zh_daily_sina` → `index_zh_hist_em` | Sina lacks amount/pct |
| `adj_factors` | per symbol snapshot | `stock_zh_a_hist_sina(adjust="hfq-factor")` | multiplicative hfq factors, stocks only |
| `etf_dividends` | per symbol snapshot | `fund_etf_dividend_sina` | cumulative → per-event diff; zero-cumulative placeholder rows dropped |
| `stock_dividends` | per symbol snapshot | `stock_history_dividend_detail(symbol, "分红")` → `stock_fhps_detail_em` | cash dividend + bonus/transfer shares per share (source per-10-share), implemented plans with ex-date; stocks only |
| `st_status` | single snapshot | `stock_info_sz_change_name("简称变更")` | SZ only, name-prefix proxy |
| `suspensions` | single merge | `stock_tfp_em` (+ optional Baidu dates) | loose trailing window, not PIT |
| `limit_status` | per trade date | `stock_zt_pool_em`, `stock_zt_pool_dtgc_em` | recent days only |

Layout: `data/raw/<provider>/<dataset>/<partition>/<function>__<paramshash>.parquet`
(provider-native payloads), `data/standardized/<dataset>/<partition>.parquet`
(canonical schemas in `src/quantlab/schemas.py`), `data/meta.sqlite` (runs,
provenance, dataset_files, task_checkpoints, gaps, data_versions,
validation_reports, backtest_runs), `data/quantlab.duckdb` (one view per dataset),
`data/versions/<dv_id>.json`, `data/reports/`, `data/objects/<sha[:2]>/<sha>.parquet`
(content-addressed archive used by `data restore`). `data_revisions` records
upstream changes/removals detected on re-fetch; newest values win but old/new
values and sha256 are kept. Dynamic failure gaps are partition-scoped as
`<code>@<partition_key>`.

## Workflow for data tasks

1. **Probe before changing interfaces.** Run `uv run python scripts/probe_akshare.py`
   (or a focused snippet via `AKShareProvider`) against the installed AKShare and
   record function names, params, columns, date ranges and exact errors in
   `docs/AKSHARE_PROBE.md`. Never copy endpoint details from memory.
2. **Check gaps first.** Known gaps live in `src/quantlab/gaps.py` and
   `docs/DATA_COVERAGE.md`. Missing ST/suspension/limit rows mean *unknown*.
   Never represent current status as historical. If a provider cannot supply
   something, add/extend a `GapRecord` with the observed evidence.
3. **Sync small, then scale.** Start with one symbol and a short range, check
   `data status` and `data validate`, then widen ranges/symbols. Prefer
   incremental head/tail syncs over full refetches.
4. **Handle partial failures with `--resume`.** Eastmoney push2ex calls
   intermittently time out (10 s read timeout) and push2his rate-limits
   (`Push2RateLimitError`, SSL errors). Retry unfinished partitions with
   `--resume`; do not hammer Eastmoney (keep `--min-interval`, respect
   `--rate-limit-delay`). Snapshot datasets are protected from partial overwrite.
5. **Validate and report honestly.** `data validate` must show 0 errors; warnings
   are gaps or anomalies (e.g. a limit-up pool row with negative pct change).
   Report the data version, row counts, date ranges, sources and gaps actually
   observed.
6. **Query via DuckDB.** Use `data query "SQL"` or `--dataset` filters; views are
   named like datasets. `--format csv|json` for machine output.
7. **Audit before backtests.** Run `uv run quantlab data audit` after data
   changes; confirm the completeness denominator covers reference symbols with
   no bars, read `missing_day_classification` (UNKNOWN stays UNKNOWN),
   `anomaly_policy`, `status_tri_state` and `corporate_action_coverage`, and
   carry the caveats into backtest reports. Backtests never fetch from AKShare
   at run time — all inputs come from the versioned warehouse.

## Extending the warehouse

- **New dataset**: add `DatasetSpec` (columns, dtypes, primary key, partition,
  snapshot/merge, sort keys) in `src/quantlab/schemas.py`; add provider method
  returning `FetchResult` with canonical frame + `SourceCall`s + `RawFrame`s +
  gaps + `complete`; handle in `data/sync.py` planning/execution; add checks in
  `data/validate.py`; document coverage/gaps.
- **Provider rules**: never raise for ordinary upstream errors — record
  `SourceCall(status="error", error=...)`, set `complete=False`, keep raw
  payloads for successful calls. Use `execute_call` for rate limiting/retries and
  injectable clock/sleep/ak-module for offline tests. Normalize units explicitly
  (shares vs lots, CNY, percent). Never store adjusted bars in bar datasets.
- **New provider**: subclass `DataProvider` (`providers/base.py`), register in
  `create_provider`; storage/sync/validation need no changes.
- **Idempotency**: keyed partitions merge with `unique(primary_key, keep="last")`
  and sort; snapshots replace atomically; writes are temp-file + `os.replace`.
  Re-running the same sync must not add rows or change the data version.
- **Revisions & versions**: always write through `DataStore.save_fetch_result`
  so revision diffs and the object archive are maintained; `data restore
  --version` materialises exact archived bytes and verifies the version id.
- **Empty vs failed fetches**: an explicit empty answer from a working bar
  source is a valid complete empty result (pre-listing ranges, old delisted
  symbols); only all-sources-error is `partial`/`all_sources_failed`.
- **Real anomalies**: all-zero OHLC rows (BJ/NEEQ legacy) and non-calendar bar
  dates are preserved raw and flagged (`zero_price_rows`, `non_calendar_dates`
  warnings), never dropped silently.

## Phase 2 data-quality additions (what changed)

- Completeness uses the reference master (`stock_list` + `delistings` listing
  windows); no-bar symbols contribute their listed-window missing days.
- Dimension tables: by year / exchange / board / current-delisted status;
  continuous missing-run histogram; max run; suspension boundary
  `suspend_start <= date < resume_date` (resume day not suspended).
- Explicit anomaly policy: raw data preserved, zero-OHL placeholders / non-calendar
  dates / pre-listing bars / zero-volume rows handled in `prepare_bars` (missing
  bar, non-tradable, carried last close); limit sign anomaly flagged not fixed.
- Tri-state status interface (`universe/statuses.py`): TRUE / FALSE / UNKNOWN;
  missing rows never clean; current snapshots never back-filled.
- Corporate-action reconciliation: `adj_factors` ratio vs `stock_dividends`
  coverage is reported by `data audit` and resolved in the engine
  (`portfolio/corporate_actions.py`).

## Checklist

- [ ] Interfaces verified live or documented in `docs/AKSHARE_PROBE.md`.
- [ ] Gaps recorded in code/SQLite and stated in the response; no historical
      status faked from current lists.
- [ ] Raw + standardized data both persisted; adjustment factors/dividends
      separate from raw prices.
- [ ] `data status` shows expected rows/ranges/sources; `data validate` 0 errors
      (warnings explained); `data audit --report` writes Markdown+HTML under
      `artifacts/data_reports/` with real coverage numbers, completeness
      classification, anomalies, revisions and gaps.
- [ ] Partial syncs resumed; no duplicate rows; data version reported.
- [ ] `uv run ruff check .` and `uv run pytest -q` still pass after code changes.

### Phase 7.1 additions
- `uv run quantlab data readiness --date auto --write --json` (stock_bars/index_bars/corporate_actions/trade_calendar per expected trading date; required indices 000300/000905/000852/932000; statuses READY/PARTIAL/STALE/WAITING_FOR_PROVIDER/DEGRADED/BLOCKED).
- `uv run quantlab data calendar-check --year 2026 --json` validates weekends/holidays/year rollover/cross-year horizon from stored calendar.

## Phase 8.4.1 agent-native quick path (also available)

For a fresh agent or a new factor/strategy question, start at `skills/quantlab/SKILL.md`
(router) and its `references/`. Reuse these generic commands before writing specs/scripts:
`quantlab doctor --json`; `quantlab data catalog|describe|quality --json`;
`quantlab factor evaluate|neutralize|correlate --json` (arbitrary safe expressions);
`quantlab lab backtest run|status|results|compare --json`;
`quantlab lab experiment create|fail|list|show|compare|reproduce|import-study --json`;
`quantlab lab report generate|inspect|export --json`;
`quantlab lab quality validate|audit|bias-check --json`;
`quantlab lab workspace init|show --json`. See `docs/AGENT_RESEARCH_GUIDE.md` and
`docs/AGENT_TOOL_CATALOG.md`. Existing Phase 3–8 commands/artifacts remain unchanged.
