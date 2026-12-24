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
uv run quantlab data validate [--json] [--show-info] [--strict]
uv run quantlab data status [--json]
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
`--full` refetches everything; `--refresh-days N` refetches a trailing overlap.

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
| `etf_dividends` | per symbol snapshot | `fund_etf_dividend_sina` | cumulative → per-event diff |
| `st_status` | single snapshot | `stock_info_sz_change_name("简称变更")` | SZ only, name-prefix proxy |
| `suspensions` | single merge | `stock_tfp_em` (+ optional Baidu dates) | loose trailing window, not PIT |
| `limit_status` | per trade date | `stock_zt_pool_em`, `stock_zt_pool_dtgc_em` | recent days only |

Layout: `data/raw/<provider>/<dataset>/<partition>/<function>__<paramshash>.parquet`
(provider-native payloads), `data/standardized/<dataset>/<partition>.parquet`
(canonical schemas in `src/quantlab/schemas.py`), `data/meta.sqlite` (runs,
provenance, dataset_files, task_checkpoints, gaps, data_versions,
validation_reports, backtest_runs), `data/quantlab.duckdb` (one view per dataset),
`data/versions/<dv_id>.json`, `data/reports/`.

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

## Checklist

- [ ] Interfaces verified live or documented in `docs/AKSHARE_PROBE.md`.
- [ ] Gaps recorded in code/SQLite and stated in the response; no historical
      status faked from current lists.
- [ ] Raw + standardized data both persisted; adjustment factors/dividends
      separate from raw prices.
- [ ] `data status` shows expected rows/ranges/sources; `data validate` 0 errors
      (warnings explained).
- [ ] Partial syncs resumed; no duplicate rows; data version reported.
- [ ] `uv run ruff check .` and `uv run pytest -q` still pass after code changes.
