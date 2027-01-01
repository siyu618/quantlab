# data-discovery (QuantLab reference skill)

**When to use:** before any factor/backtest work, and whenever the user asks what
data exists, coverage, dates, symbols, schema, gaps, quality, or PIT limitations.

**Prerequisites:** populated warehouse (`QUANTLAB_DATA_DIR` / `--data-dir`) and
`uv run quantlab doctor --json` passing.

**Discover tools:**
```bash
uv run quantlab data --help
uv run quantlab doctor --json
uv run quantlab capabilities --json
uv run quantlab data catalog --json
uv run quantlab data describe --dataset stock_bars --json
uv run quantlab data quality --json
```

**Steps**
1. `data catalog --json` → compact catalog: per dataset schema columns/PK/partition,
   rows, date range, symbol count, provider/source functions, data_version, gaps summary
   (never raw OHLCV rows).
2. `data describe --dataset <name> --json` → one dataset: schema, coverage, gaps for
   that dataset, known limitations; bars datasets also include quality/completeness.
3. `data quality --json` → compact completeness, quality counts, ST/suspension/limit/
   delisted coverage, tri-state status, gaps/issues summary and validation counts (~19 KB
   on real warehouse); use `--full` only when warning-check detail is needed.
   Legacy `data status`/`data readiness` return legacy JSON shapes (not the Phase-4
   envelope); `data catalog|describe|quality` return the envelope.
4. Use `data readiness --date <YYYY-MM-DD> --json` for per-trading-day/dataset readiness
   and `data query --dataset <name> --limit N --format json` for small filtered samples.
5. Record the data_version and gaps that matter for interpretation.

**Input/output:** read-only warehouse; JSON envelope with `data_version`, `metrics`,
`warnings`, `artifacts`, `next_actions` plus `catalog`/`dataset`/`quality`.

**Common errors / recovery**
- `E_INVALID_INPUT` (unknown dataset): run `data catalog --json` for allowed names.
- `doctor` FAIL: check `--data-dir`; never fabricate data; report the gap.
- Missing optional dataset: treat corresponding capability as UNAVAILABLE (e.g. no
  `limit_status` history → theoretical limit model, disclosed).

**Data quality constraints:** never backfill current ST/suspension/limit/industry
snapshots into history; missing means UNKNOWN, not clean; floats for delisted names may
be estimated overlay; CSI indices exclude dividends.

**Prohibitions:** do not dump millions of rows into context; use catalog/describe/quality
and small filtered queries; do not modify or re-sync the production warehouse from research.

**Completion:** dataset names/schemas/coverage/gaps + data_version recorded; next action named.
