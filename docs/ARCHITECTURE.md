# Architecture (Phase 1 + Phase 1.5)

## Scope

Phase 1 delivers the data foundation and one minimal, reproducible daily
backtest that validates the pipeline end to end:

`AKShare → raw Parquet → standardized Parquet → DuckDB/SQLite metadata → CLI → MA20 backtest → Plotly HTML report`

Out of scope in Phase 1: web UI, distributed execution, broker/live trading,
intraday data, point-in-time index constituents and factor/strategy libraries.

## Module map

```text
src/quantlab/
├── cli.py                 Typer CLI: data init|sync|validate|status|query, backtest run, report generate
├── config.py              Settings (data dir, artifacts dir; env QUANTLAB_DATA_DIR / QUANTLAB_ARTIFACTS_DIR)
├── schemas.py             Canonical dataset registry (columns, dtypes, primary keys, partitions, merge policy)
├── symbols.py             Symbol normalization and exchange/prefix helpers
├── gaps.py                Known AKShare data gaps (recorded in SQLite at init and surfaced everywhere)
├── errors.py              Typed exceptions (ProviderError, QuantlabError, ReproducibilityError, ...)
├── timeutil.py            Date parsing / ISO timestamp helpers
├── providers/
│   ├── base.py            DataProvider ABC + FetchResult / SourceCall / RawFrame / GapRecord
│   ├── akshare_provider.py  First provider: verified AKShare 1.20.94 interfaces + fallback chains
│   └── call.py            Call executor: RateLimiter, retry/backoff, error classification, call recording
├── storage/
│   ├── store.py           DataStore: raw + standardized writes, idempotent merge, revision audit,
│   │                      content-addressed object archive, versions, restore, gaps, provenance
│   ├── metadata.py        SQLite metadata DB (runs, provenance, checkpoints, versions, gaps,
│   │                      revisions, jobs, validation, backtests; WAL + busy timeout)
│   ├── parquet.py         Atomic parquet writes, sha256 content hashing, deterministic merge
│   └── duckdb_store.py    DuckDB views over standardized Parquet + read-only SQL runner
├── data/
│   ├── sync.py            Task planning, incremental ranges, checkpoints/resume, concurrency, sync summaries
│   ├── fullmarket.py      Full-market universe (stocks+delisted+ETFs+indices), sync-all/update phases, job progress
│   ├── audit.py           Coverage + data-quality report (Markdown/HTML/JSON) from the real warehouse
│   ├── validate.py        Structural, semantic and gap-based validation report (streaming per bar partition)
│   ├── status.py          Coverage / version / gap / run status summary
│   └── query.py           DuckDB query builders for CLI
├── backtest/
│   ├── config.py          BacktestConfig (frozen dataclass) + deterministic config hash
│   ├── engine.py          Signal construction, next-open execution, cash/shares/dividend accounting, benchmark
│   ├── metrics.py         Return, volatility, Sharpe, drawdown, turnover, cost metrics
│   └── runner.py          Loads versioned inputs, hashes them, runs engine, persists artifacts + metadata
└── report/
    └── html.py            Standalone Plotly HTML report built from saved artifacts
```

Tests live in `tests/unit` and `tests/integration`; `tests/helpers.py` contains a
`FakeProvider` and a `SyntheticProvider` (all synthetic data marked
`synthetic_test:*`). `scripts/probe_akshare.py` regenerates `docs/AKSHARE_PROBE.md`.

## Data flow and storage

```text
AKShare endpoints
   │  (rate-limited, retried, every call recorded as SourceCall)
   ▼
FetchResult { standard: Polars frame, raws: provider-native frames, calls, gaps }
   │
   ├── data/raw/<provider>/<dataset>/<partition>/<function>__<paramshash8>.parquet   (provider-native payloads)
   └── data/standardized/<dataset>/<partition>.parquet                              (canonical schema)
                │
                ├── data/meta.sqlite: dataset_files, provenance, task_checkpoints, gaps,
                │                     data_versions, validation_reports, runs, backtest_runs
                ├── data/versions/<version_id>.json   (manifest of partition sha256s)
                └── data/quantlab.duckdb             (one view per present dataset)
```

* **Raw vs standardized**: raw payloads keep provider-native columns for audit;
  standardized tables use canonical ASCII schemas (`src/quantlab/schemas.py`).
  Unadjusted prices are stored in `*_bars`; adjustment factors (`adj_factors`)
  and ETF dividend events (`etf_dividends`) are separate datasets.
* **Partitions**:
  * per symbol: `stock_bars`, `etf_bars`, `index_bars`, `adj_factors`, `etf_dividends`
  * per trade date: `limit_status`
  * single snapshot/merge file `all.parquet`: `trade_calendar`, `stock_list`,
    `delistings`, `st_status`, `suspensions`
* **Idempotent writes**: keyed partitions are merged with
  `unique(primary_key, keep="last")` and sorted; snapshot partitions are replaced
  atomically; files are written to a temp file + `os.replace`; sha256 is over
  deterministic Parquet bytes. Re-running a sync produces identical files/hashes.
* **Data version**: `dv_<12 hex>` = sha256 of the sorted manifest of
  `(dataset, partition_key, sha256, rows, min_date, max_date)` for all present
  partitions. Stored in `data_versions` + `data/versions/<id>.json`.
* **Provenance**: one row per upstream call (function, params, status, rows,
  latency, error, note, raw path, provider version) linked to `run_id`.
* **Checkpoints/resume**: each task has a signature over
  provider version + dataset + partition + request params; status is one of
  `done`, `partial`, `failed`. `--resume` skips `done` and retries the rest.
* **Incremental bars**: existing partition `min_date`/`max_date` drive head/tail
  range planning (`compute_bar_ranges`); `--refresh-days N` adds a trailing
  overlap; `--full` refetches everything. Factors/dividends are partition
  snapshots refetched only when missing or `--full`.
* **Gaps**: static registry in `gaps.py` plus dynamic gap records from calls;
  transient failure gaps are cleared when a later retry succeeds.

## Provider layer

`DataProvider` (abstract) exposes: `get_trade_calendar`, `get_stock_list`,
`get_delistings`, `get_stock_bars`, `get_etf_bars`, `get_index_bars`,
`get_adj_factors`, `get_etf_dividends`, `get_st_status`, `get_suspensions`,
`get_limit_status`. Every method returns a `FetchResult`; upstream errors are
recorded as `SourceCall(status="error")` rather than hidden, and `complete`
tells sync whether data is safe to write (snapshots are never overwritten by an
incomplete fetch).

`AKShareProvider` details:

* Verified function names for AKShare 1.20.94 (`stock_zh_a_hist_em`,
  `calendar_trade_date_hist_sina`, `index_zh_hist_em`, ...) — see
  `docs/AKSHARE_PROBE.md`.
* `execute_call` handles rate limiting (minimum interval), retry classification
  (rate-limit errors get longer backoff and fewer attempts; `ValueError` is not
  retried), latency, and call records. Parameters are injectable for offline tests.
* Bars: steps are scaled/deduplicated/range-filtered; unit normalization
  (volume shares, amount CNY, pct/turnover in %) is explicit per source.
* Fallback chains: stocks Sina → Tencent → Eastmoney; ETF Sina → Eastmoney;
  index Sina → Eastmoney. Failed attempts stay in provenance; successful
  fallback adds a `source_fallback` gap note.

## Sync orchestration

`run_sync(store, provider, SyncOptions)`:

1. Resolve dataset tokens (`all`, `reference`, `bars`, `factors`, `status`, or
   explicit names) into an ordered list.
2. Plan core tasks (reference → status snapshots → bars → factors), with
   incremental ranges and `up_to_date` skip tasks.
3. Execute each task: checkpoint check → provider call → write raw/provenance/
   gaps → write standardized (unless incomplete snapshot) → checkpoint + summary.
4. If `limit_status` is requested, plan recent date partitions from the stored
   trading calendar (30-day retention window, capped by `--limit-days`) and
   execute them after the core tasks.
5. Compute/record data version, refresh DuckDB views, write
   `data/reports/sync_<run_id>.json`, finish the `runs` row.

Run status: `succeeded` (all done/skipped/up_to_date), `partial` (any partial
or failed task with some success), `failed` (all attempted tasks failed). CLI
exits 1 on partial/failed and suggests `--resume`.

## Backtest engine

Pure function `run_backtest(bars, trade_dates, config, dividends=None, adj_factors=None)`:

* **Signal**: `adj_close > MA(adj_close, ma_window)` → 1 (long) else 0; NaN before
  enough history → no signal (target 0). `adj_close` = raw close × total-return
  factor (stock `hfq_factor` table when supplied, else ETF factors derived from
  dividend events: `factor *= prev_close / (prev_close − dividend)`).
* **Timing**: target executed at the **next trading day's open** after the close
  that produced the signal (`bisect_left(bar_dates, d) - 1`). Missing bar =
  no trade that day; valuation carries the last close forward.
* **Execution**: buy at `open × (1 + slippage_bps/1e4)`, sell at
  `open × (1 − slippage_bps/1e4)`; buys rounded down to whole lots such that
  `notional + commission ≤ cash × invest_fraction`; sells close the whole
  position; long-only, no leverage.
* **Fees**: commission `round(max(min_commission, notional × rate), 2)`;
  stamp duty on sells only (`round(notional × rate, 2)`).
* **Dividends**: on ex-date, shares held at the previous close receive
  `shares × dividend_per_share × (1 − dividend_tax_rate)` in cash. Raw prices are
  used for valuation, so the price drop + cash credit reproduce total return with
  no double counting.
* **Benchmark**: identical engine with always-long target, entering at the first
  window day's open and holding through the end (same costs, lots, dividends).
* **Outputs**: daily frame (raw close, adj close, MA, signal, target, shares,
  cash, position value/weight, NAV, drawdown, dividend cash, trade; plus benchmark
  columns), trade log (signal_date, side, shares, open/exec price, notional,
  commission, stamp duty, slippage cost, cash/shares after, reason), dividend log.
* **Metrics** (`metrics.py`): final NAV, cumulative/annualized return (252
  trading days), annualized vol, Sharpe (rf 0 default, ddof=1), max drawdown
  (peak seeded with initial capital), turnover (period & annualized), trade
  counts, fees, slippage, dividends, exposure, `n_days`.
* **Runner**: loads calendar/bars/dividends/factors from the versioned store,
  hashes inputs (`input_hash` over canonical Parquet bytes of each input frame)
  and config (`config_hash`), optionally enforces `--expected-data-version` /
  `--expected-input-hash`, writes artifacts under
  `artifacts/backtests/<run_id>/` and records `backtest_runs` in SQLite.
* **Report**: reads saved artifacts only (`metrics.json`, `daily.parquet`,
  `trades.parquet`, `dividends.parquet`), renders a single offline HTML with
  embedded Plotly.js, deterministic chart div ids (byte-identical regeneration),
  metrics table, trade/dividend tables, config, provenance, gaps.

## Extension points

* **New provider**: implement `DataProvider` in `providers/`, return canonical
  frames from `schemas.SPECS`, record gaps honestly, and register it in
  `create_provider`. Storage/sync/validation/backtest need no changes.
* **New dataset**: add a `DatasetSpec` in `schemas.py`, add provider method(s),
  handle it in `data/sync.py` planning and `data/validate.py` checks.
* **New strategy**: add a signal builder in `backtest/engine.py` (or parameterize
  `compute_signal_frame`) while keeping the next-open execution and cash
  accounting loop untouched; store strategy name/params in `BacktestConfig`.


## Phase 1.5 additions

### Storage and versioning

* **Upstream revision audit**: before every standardized write the incoming
  frame is compared with the existing partition on the primary key
  (`detect_revisions`). Changed and removed rows are stored in SQLite
  `data_revisions` (old/new values, changed fields, old/new sha256, policy
  `keyed_merge_newest_wins` or `snapshot_replace_newest_wins`, run id). The
  newest value is applied, but never silently.
* **Content-addressed object archive**: every standardized partition's
  Parquet bytes are also written to `data/objects/<sha[:2]>/<sha>.parquet`.
  `DataStore.restore_version(version_id)` verifies the archive, materialises the
  exact bytes of a recorded version into `standardized/`, removes partitions
  absent from that manifest, refreshes DuckDB views, and checks that the
  recomputed data version equals the requested id (`data versions`,
  `data restore --version`).
* **Partition-scoped failure gaps**: transient provider gap codes
  (`all_sources_failed`, `fetch_incomplete`, `source_fallback`, …) are stored as
  `<code>@<partition_key>` so one symbol's success never clears another symbol's
  gap and failing symbols do not overwrite each other's messages.
* **SQLite concurrency**: WAL mode + 30 s busy timeout + in-process write lock
  allow status queries while a detached background job writes progress; job
  state lives in the `jobs` table (status, pid, heartbeat, progress JSON, log).
* **New dataset** `stock_dividends`: per-symbol cash dividends and bonus/transfer
  shares (`ex_date`, per-share amounts converted from per-10-share source
  units, record/pay dates, plan progress). Stored separately from raw prices.

### Sync and CLI

* `run_sync` supports `concurrency` (thread pool for provider calls behind one
  thread-safe global `RateLimiter`; storage writes serialized), `failed_only`
  (rerun only tasks whose latest checkpoint is failed/partial),
  `refresh_factors` (refetch factor/dividend snapshots), and a `progress_cb`
  reporting completed/total/elapsed/ETA.
* `data sync-all` builds the universe from reference snapshots (current stocks
  + historically delisted stocks + configured major broad-based ETFs +
  benchmark indices) and runs phases: reference/status snapshots → market data
  (bars, factors, dividends) → recent limit pools. `data update` is the daily
  incremental variant (`refresh_days=5`, factor/dividend refresh, reference and
  recent limit status). Both accept `--background` (detached process via
  `python -m quantlab`, log under `artifacts/jobs/<job_id>.log`, PID + progress
  in SQLite), `--status [--job-id]`, `--resume`, `--failed-only`,
  `--concurrency`, `--stock-symbols/--stock-limit/--etf-symbols/--index-symbols`,
  `--datasets` tokens (`all`, `reference`, `stocks`, `etfs`, `indices`,
  `status`, `limits`, `bars`, `factors`).
* `data coverage` / `data audit` compute coverage and quality reports directly
  from the warehouse (per-partition streaming for bar datasets) and write
  Markdown + HTML + JSON under `artifacts/data_reports/`.
* `data versions` / `data restore` expose version listing and rollback.

### Providers and validation

* `_first_successful_bars`: an explicit empty answer from a working source is a
  valid complete empty result (e.g. range before listing / old delisted symbol
  without history); fallbacks continue only after errors.
* Index fallback chain: Sina → Tencent `index_zh_daily_tx` (amount/turnover) →
  Eastmoney. `932000` (CSI 2000) remains unavailable in this environment and is
  documented as a static gap (`csi2000_932000_unavailable`).
* Stock dividends: Sina `stock_history_dividend_detail(symbol, indicator="分红")`
  with Eastmoney `stock_fhps_detail_em(symbol)` fallback; implemented plans with
  an ex-date and a non-zero action only.
* ETF dividends: zero-cumulative placeholder rows from Sina are dropped (not
  events); positive increments stored.
* Validation streams bar partitions file-by-file, classifies all-zero OHLC rows
  (`zero_price_rows` warning, preserved raw) separately from invalid prices
  (error), and flags bar dates absent from the trade calendar
  (`non_calendar_dates` warning).
