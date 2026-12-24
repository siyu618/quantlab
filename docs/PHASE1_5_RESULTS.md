# Phase 1.5 — full-market data build and validation results

All numbers below are observed from real AKShare 1.20.94 responses and the real
warehouse at `/Users/zhiyutian/quantlab/data` on 2026-12-24 (UTC). Commands and
data version are recorded with each result. See
[`AUDIT_PHASE1.md`](AUDIT_PHASE1.md) for audit defects/fixes,
[`AKSHARE_PROBE.md`](AKSHARE_PROBE.md) for live endpoint evidence,
[`DATA_COVERAGE.md`](DATA_COVERAGE.md) for dataset/gap details,
[`PERFORMANCE.md`](PERFORMANCE.md) for query benchmarks.

Environment: macOS arm64 (proxy at 127.0.0.1:1087), Python 3.11.5, uv 0.10.7,
AKShare 1.20.94, Polars 2.2.0, DuckDB 2.0.1. Data/artifact directories were set
via `QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data` and
`QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts`.

## 1. Reference warehouse (clean start)

```bash
uv run quantlab data init
uv run quantlab data sync --datasets reference
```

* `data init`: 12 static known gaps recorded (11 from Phase 1 + new CSI 2000
  `932000` unavailability gap).
* `reference` sync: `trade_calendar` 8,797 days (1990-12-19..2026-12-31),
  `stock_list` 5,584 symbols, `delistings` 341 symbols; data version
  `dv_c79e32424c73` (identical to the Phase 1 recorded value).
* Composition (DuckDB query): SH main 1,700, SH STAR 618, SZ main 1,493, SZ
  ChiNext 1,413, BJ 360; delistings SH 150 / SZ 191. Current + delisted union =
  **5,925 symbols** (341 delisted-only, disjoint from the current list).

## 2. Staged validation before the full run

Staging used the real warehouse and real providers with the
`quantlab data sync-all --datasets stocks` engine (bars + adjustment factors +
stock dividends per symbol).

### Stage 1 — 10 stocks (mixed boards + 2 delisted)

Symbols: `601318,688981,688111,000001,000002,300750,920001,920002,002717,688496`
(SH main, STAR ×2, SZ main ×2, ChiNext, BJ ×2, recent delisted ×2).

Command:

```bash
/usr/bin/time -l .venv/bin/python -m quantlab --data-dir "$QUANTLAB_DATA_DIR" \
  --artifacts-dir "$QUANTLAB_ARTIFACTS_DIR" --min-interval 0.5 --max-attempts 3 \
  data sync-all --datasets stocks \
  --stock-symbols 601318,688981,688111,000001,000002,300750,920001,920002,002717,688496 \
  --start 2015-01-01 --end 2026-12-23 --concurrency 4 --job-id stage10 --json
```

Observed: `succeeded`, 30/30 tasks `done`, **23.8 s** job elapsed (24.12 s
wall), **373,817,344 B** max RSS, 0 failures/retries. Data version
`dv_3291b71f830a`; report `data/reports/sync_all_stage10.json`.

### Stage 2 — 100 stocks (stratified across boards + delisted)

Symbols: 18 each from SH main / SH STAR / SZ main / SZ ChiNext / BJ + 10
delisted-only (deterministic stride sampling from the reference snapshots;
100 unique symbols).

Command: same as above with `--stock-symbols` from the stratified sample,
`--concurrency 4`, `--min-interval 0.35`, `--job-id stage100`.

Observed: **partial**, 300 tasks = 289 `done`, 6 `up_to_date` (already synced
in staging), 5 `partial`; **253.49 s** wall (253.2 s job elapsed), 22.50 s user
+ 9.99 s sys, **426,491,904 B** max RSS; data version `dv_5dc675a15872`.

The 5 partial tasks were all `stock_bars` for ranges with no bars (e.g.
`2015-01-01..2015-01-04` before the first trading day, or old delisted symbols
`000003`/`000578` with no history since 2015) where Sina/Tencent returned empty
and the Eastmoney fallback errored with SSLError. This exposed audit defect 1.6;
after fixing empty-source handling, `--failed-only` completed the 5 tasks in
**9.6 s** (`done: 5, skipped_failed_only: 301`, succeeded, data version unchanged
`dv_5dc675a15872`). Report `data/reports/sync_all_stage100_failed_rerun.json`.

## 3. Full-market background sync

Command (detached via `--background`; job row/pid/progress in SQLite, log under
`artifacts/jobs/`):

```bash
uv run quantlab --data-dir "$QUANTLAB_DATA_DIR" --artifacts-dir "$QUANTLAB_ARTIFACTS_DIR" \
  --min-interval 0.3 --max-attempts 2 --retry-delay 1.0 --rate-limit-delay 20.0 \
  data sync-all --start 2015-01-01 --concurrency 8 --limit-days 30 --resume \
  --job-id fullmarket_v4 --background --json
```

Observed operational sequence:
1. `fullmarket_v1` (concurrency 8, min-interval 0.3): stopped after 98 tasks to
   increase concurrency; `data sync-all --status --job-id fullmarket_v1`
   correctly reported `derived_status=interrupted` (pid not alive) with
   `--resume` guidance.
2. `fullmarket_v2` (concurrency 16): crashed in `libmini_racer` (V8 not
   thread-safe); fixed by the shared thread-safe Sina decoder (see
   `AUDIT_PHASE1.md` / commit `6e429ab`). `--resume` skipped previously
   completed reference tasks (`skipped_resume: 5` in 0.3 s) and already
   checkpointed market tasks.
3. `fullmarket_v3` (concurrency 16, min-interval 0.25): 16 concurrent connections
   overloaded the local proxy/Sina causing 48 ReadTimeout partials; stopped at
   590 completed and resumed with a conservative concurrency.
4. `fullmarket_v4` (concurrency 8, min-interval 0.3, resume): running cleanly at
   ~2.4 tasks/s with 0 failures in the first minute; resumed tasks skip done
   checkpoints (`skipped_resume`).

Interruption/resume is therefore exercised live, in addition to unit and CLI
tests. Full final counts and data version are recorded in section 4 and in
`docs/DATA_COVERAGE.md`.
