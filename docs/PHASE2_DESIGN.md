# Phase 2 Design — Multi-stock daily portfolio backtest engine

This document records the Phase 2 architecture, module responsibilities, data flow
and the key design decisions. It is the reference for the implementation in
`src/quantlab/` and the companion documents:

- `docs/BACKTEST_ENGINE.md` — execution timing, order lifecycle, accounting,
  metrics formulas
- `docs/TRADING_RULES.md` — A-share trading rules, cost schedules, corporate
  actions, status tri-state
- `docs/FACTOR_DEVELOPMENT.md` — factor framework and how to add factors
- `docs/STRATEGY_DEVELOPMENT.md` — strategy/portfolio configuration and how to
  add strategies
- `docs/PHASE2_RESULTS.md` — real-data runs, metrics, sensitivity, performance
- `docs/PHASE2_REVIEW.md` — independent-style code review findings and fixes

Phase 1 (data warehouse, single-asset ETF MA20 backtest, single-asset HTML
report) is kept unchanged and backward compatible. Phase 2 adds a separate
multi-stock portfolio layer that reuses the warehouse, versioning, hashing and
report infrastructure.

## 1. Goals and non-goals

Goals:

- Generic, extensible, high-performance, reproducible daily A-share portfolio
  backtest engine on top of the existing versioned warehouse.
- Point-in-time universe (no survivorship bias), vectorised factors, generic
  strategy selection, portfolio construction, conservative execution model,
  full accounting with corporate actions, benchmark-relative analytics,
  experiment artifacts and an interactive Chinese HTML report.
- First formal strategy: `reversal_20`, full-market 2016–2025, in-sample
  2016–2022 / out-of-sample 2023–2025, benchmark CSI 500 (000905).
- Honest reporting: data gaps and model approximations are surfaced in every
  artifact and report; results are reported as observed, profitable or not.

Non-goals (Phase 2):

- Intraday execution simulation, broker connectivity, live trading, leverage,
  short selling.
- Factor neutralisation, full IC research workflow (Phase 3; a minimal
  diagnostic exists), ML alpha models.
- Distributed infrastructure (no Kubernetes/Ray/Spark/ClickHouse/Redis). The
  data scale (~12M daily bars) is handled in-process with DuckDB + Parquet +
  Polars/NumPy.

## 2. Module map and responsibilities

```
src/quantlab/
  universe/
    calendar.py      TradingCalendar: trading days, previous/next day, listing days,
                     rebalance schedule (daily/weekly/monthly/every_n) from the real
                     calendar (holidays respected, never assumes Friday is a trading day)
    statuses.py      TriState (TRUE/FALSE/UNKNOWN) StatusResolver for ST / limit /
                     suspension; missing rows are UNKNOWN, never clean; no back-fill
                     of current snapshots into history
    universe.py      Point-in-time eligibility & filter-reason evaluation for a date
    service.py       Warehouse-backed universe CLI services (list/show/stats/audit)
  factors/
    registry.py      FACTOR_SPECS: name, kind, window, formula, direction, version
    compute.py       Vectorised Polars factor panel (trailing valid-bar observations),
                     diagnostics (IC/RankIC/quantiles), factor version id & cache path
  strategies/
    registry.py      STRATEGY_SPECS + aliases: selection mode (factor top/bottom K,
                     equal-weight all, custom weights), direction, defaults, version
  portfolio/
    config.py        Frozen PortfolioConfig dataclass, validation, canonical config_hash
    data.py          Bar hygiene + signal adjustment (prepare_bars); raw prices stay
                     the only basis for execution/valuation
    corporate_actions.py  Corporate action reconciliation vs adj-factor ratio
    engine.py        PortfolioBacktestResult + run_portfolio_backtest: point-in-time
                     selection, next-open rebalance simulation, order attempts,
                     accounting, settlement, valuation, metrics assembly
    runner.py        Warehouse -> DataPortal -> engine -> artifacts / SQLite, factor
                     compute/analyse runners, input hash, determinism
  execution/
    models.py        Order, Trade-related schemas, OrderStatus, RejectionReason
    costs.py         CostModel (historical stamp duty/transfer fee schedules,
                     commission with minimum, slippage, cost multiplier), Broker
                     (execution price, fees, board-lot-aware affordable sizing)
    rules.py         Board detection, price-limit bands, theoretical limit prices,
                     ex-rights reference price, LotRule (board lot rules)
  accounting/
    account.py       Position/Account, dividend & bonus share helpers, weighted-average
                     cost basis, realized P&L, account identity check, delisted
                     valuation helpers
  analytics/
    performance.py   NAV/risk metrics, drawdown duration/recovery, benchmark-relative
                     metrics, monthly/yearly returns, period (in/out-of-sample)
                     metrics, trade quality (FIFO holding period, success rate)
  experiments/
    configs.py       YAML/JSON strategy config loading + mapping to PortfolioConfig
    runtime.py       Git commit/dirty fingerprint, package versions, Python version,
                     peak RSS, timestamps
    manager.py       list / show / compare experiments from SQLite
  data/
    portal.py        DataPortal: one-shot batch load + in-memory cache of calendar,
                     reference, bars, adj_factors, dividends, status, index bars
  report/
    portfolio_html.py  Self-contained Chinese Plotly HTML report from saved artifacts
  report.py (Phase 1)  Single-asset report (unchanged)
```

Core Phase 2 abstractions and where they live:

| Abstraction | Implementation |
|---|---|
| DataPortal | `quantlab.data.portal.DataPortal` (+ `PortalInputs`) |
| TradingCalendar | `quantlab.universe.calendar.TradingCalendar` |
| Universe | `quantlab.universe.universe` (`UniverseFilters`, `build_reference_universe`, `evaluate_universe_on_date`) and the engine's vectorised PIT filter `_filter_candidates` |
| Factor | `quantlab.factors.registry.FactorSpec` + `compute_factor_panel` |
| Strategy | `quantlab.strategies.registry.StrategySpec` |
| Portfolio / Engine | `quantlab.portfolio.engine.run_portfolio_backtest` (`PortfolioBacktestResult`) |
| Position / Account | `quantlab.accounting.account.Position`, `Account` |
| Order / Trade | `quantlab.execution.models.Order`, `OrderStatus`, engine `TRADE_SCHEMA` |
| Broker | `quantlab.execution.costs.Broker` + `CostModel` |
| CorporateAction | `quantlab.accounting.account.CorporateActionEvent`, `quantlab.portfolio.corporate_actions`, CA log in the engine |
| PerformanceAnalyzer | `quantlab.analytics.performance.PerformanceAnalyzer` + metric functions |
| Experiment | `quantlab.portfolio.runner` artifacts + SQLite `portfolio_runs`, `quantlab.experiments.manager` |

Separation of concerns: strategies only choose *which* symbols and *what target
weights* (registry spec + config); portfolio construction fixes weights and
respects constraints; execution decides fills/rejections and costs; accounting
records cash/positions/corporate actions; analytics computes performance. A new
factor or single-factor strategy requires no engine-core change (see
`FACTOR_DEVELOPMENT.md` and `STRATEGY_DEVELOPMENT.md`).

## 3. Data flow of a portfolio backtest

```
warehouse (Parquet + DuckDB + SQLite metadata)
  │  DataPortal.load_portfolio_inputs: calendar, stock_list, delistings,
  │  stock_bars (warm-up .. end), adj_factors, stock_dividends, st_status,
  │  limit_status + covered dates, index_bars — loaded once, cached
  ▼
input hash (sha256 over canonical frame hashes) + data version binding
  ▼
prepare_bars: calendar/listing-window/duplicate/OHLC hygiene; total-return signal
  factor (hfq factor as-of date, backward) -> adj_close; tradable = volume > 0
  ▼
reference universe (current stock_list + delistings); listing/delisting dates
  ▼
resolve_corporate_actions: reconcile stock_dividends with adj-factor ratio
  ▼
rebalance schedule (execution dates + preceding signal dates)
  ▼
factor panel on prepared bars (trailing valid observations) + signal-date
  snapshots (close, tradable, volume, avg_amount_20)
  ▼
per rebalance: PIT candidate filter -> deterministic ranking -> target weights
  (top/bottom K equal, equal-weight all, or custom weights; max_weight,
  max_positions, min_positions guard, cash_buffer)
  ▼
dense NumPy matrices [trading_date x security] for open/close/volume/valid/
  tradable (built once from the window frame)
  ▼
daily loop:
  1. T+1: shares held at previous close become sellable
  2. release dividend receivables whose pay_date <= today
  3. apply ex-date corporate actions to shares held at previous close
  4. at today's open (if rebalance): sells first, then buys, with rule/cash/
     liquidity checks, board-lot sizing, board-aware costs and slippage
     (+ gross equal-weight universe benchmark rebalance)
  5. mark to market at close (last valid close carried); delisted settlement;
     stale-valuation haircut; account identity check; log daily/positions
  ▼
metrics: strategy, equal-weight universe benchmark, broad index benchmark,
  relative metrics, yearly/monthly returns, in/out-of-sample periods
  ▼
artifacts/backtests/<run_id>/ (config.yaml/json, metadata.json, metrics.json,
  nav.parquet, positions.parquet, orders.parquet, trades.parquet,
  signals.parquet, rejected_orders.parquet, corporate_actions.parquet,
  data_quality.json, summary.md, report.html) + SQLite portfolio_runs row
```

## 4. Key design decisions

### 4.1 Signal at close t, execution at next open (no look-ahead)
Factors/signals at signal day *t* use data ≤ close of *t* only (trailing
operators over valid observations). Orders attempt execution at the next
trading day's open. The last day's signal is never filled. Rebalance execution
dates are the first trading day of each new week/month (or every N window days,
or every day), and the signal date is the previous actual trading day from the
calendar; holidays are handled by the calendar, never by assuming a Friday.

### 4.2 Raw prices for execution/valuation; adjusted prices only for signals
`adj_close = raw_close × signal_factor`, where `signal_factor` is the latest
`hfq_factor` with `effective_date <= date` (backward as-of). If a symbol has no
adj-factor variation (e.g. no table), a total-return factor is derived causally
from `stock_dividends`. Execution, cash, cost basis and NAV use raw unadjusted
prices plus explicit corporate actions (cash dividends + bonus/transfer shares +
delisting settlement), so adjusted returns and dividends are never double
counted. Corporate actions are reconciled against the adj-factor ratio (see
§4.6), preserving total return on ex-dates even when `stock_dividends` is
incomplete or inconsistent.

### 4.3 Point-in-time universe, no survivorship bias
The reference universe is the current `stock_list` snapshot plus historical
`delistings` (SSE+SZSE), with `list_date` / `delist_date`. At each signal date:
not-yet-listed, already-delisted/delisting, unknown list date, missing/zero
volume bar, listing days below minimum, market/board/custom filter, ST, price
or liquidity minima exclude a candidate. A stock that will be delisted later is
never excluded before its `delist_date`; a stock listed later never enters
early. Delisted symbols with no warehouse bars (83 old delistings before 2015)
are reported and excluded (no fabricated bars). The 341-entry delistings table
covers SSE/SZSE only; BSE delistings are a recorded gap.

ST status is tri-state (`TRUE | FALSE | UNKNOWN`):
- recorded ST interval -> TRUE (excluded if `exclude_st`);
- SZ exchange with documented short-name-proxy coverage -> FALSE unless recorded;
- SH/BJ historical ST unavailable -> UNKNOWN, never clean.
`universe_mode=research` keeps UNKNOWN-ST names and reports a caveat;
`strict` excludes them (and rejects orders on dates without limit-status
coverage). Neither mode uses today's ST snapshot for historical dates.

### 4.4 Vectorised matrices, no per-day database calls
All inputs are loaded once through `DataPortal` into Polars frames; the engine
builds dense NumPy matrices `[trading_date, security]` once for the window and
runs a single Python loop over trading days (~2,500 iterations for 10 years),
with per-day work proportional to the number of holdings/selected names plus a
few vectorised array operations. Factor panels and snapshots are computed with
Polars window expressions. A 10-year full-market run (~5,700 symbols, 12M bars)
completes in ~11 s wall / ~10 s internal with ~5.5 GB peak RSS on an M3 Max
(see `PERFORMANCE.md`).

### 4.5 Deterministic selection and portfolio construction
Ranking uses `np.lexsort` on (factor value, symbol column) so ties are broken
by ascending symbol code deterministically. Candidate ordering and order
attempt order are stable (sells in symbol order, then buys by weight descending
then symbol). Same code + config + data version produces byte-identical
trades/NAV/metrics (verified by replay tests, including the CLI `backtest
replay` command).

### 4.6 Corporate actions, delisting and long-suspension policies
Ex-date corporate actions apply to shares held at the previous close (record
date holdings). Cash dividends are credited on `pay_date` when known (held as
`dividends_receivable` until then, so un-settled dividends cannot be spent
early); when `pay_date` is unavailable cash is credited on the ex-date as a
documented approximation (most events in the warehouse lack a pay date).
Bonus/transfer shares are added on the ex-date; fractional bonus shares are
floored for the strategy and kept fractional for the gross benchmark.

`stock_dividends` has incomplete/inconsistent coverage relative to the
authoritative adj-factor ratio, so the engine reconciles events
(`portfolio/corporate_actions.py`): a factor jump `R > 1` with a matching row
whose implied ratio agrees within 1% keeps the row's cash/bonus split; a
missing or disagreeing row is replaced by a value-preserving derived event
`transfer = R - 1` (counted and logged with `source=adj_factors_ratio`,
`derived=true`); a share row with no factor change on its ex-date is ignored
(non-adjusting restructuring issuance / wrong ex-date). All counts appear in
`info.corporate_actions.resolution`, `data_quality.json` and the report notes.

Delisted holdings (`delisted_policy`):
- `settle_last_close` (default): on/after a held symbol's `delist_date`, at the
  close of that day the position is settled at the last valid close (today's
  close if a bar exists) × (1 − `delisted_haircut`), proceeds are credited to
  cash and the exit is logged as a `delisted_settlement` corporate action. The
  position is removed so capital remains recyclable. Stress tests use
  `delisted_haircut` 0.5 and `zero_write_off` (100%).
- `haircut` (legacy mark-only): shares are held forever and marked at last
  close × (1 − haircut) once past `delist_date`.
- `frozen_last_close` (legacy mark-only): held forever at last close.
- `zero_write_off`: settled at 0 (100% haircut).

Long-suspended (non-delisted) holdings are carried at the last valid close by
default; configurable `stale_valuation_days` N with `stale_haircut` applies a
mark haircut after N consecutive missing trading days (restored on resumption;
not a settlement event). Stress-tested in `PHASE2_RESULTS.md`.

### 4.7 Conservative execution model and order rejects
- No same-day close fill; next-open only.
- Missing bar / non-tradable (zero volume) bars block trading that day and are
  not retried until the next rebalance; valuation carries the last close.
- Price limits: `recorded` uses limit-pool rows only on covered dates (all
  other dates UNKNOWN; strict mode rejects, research mode allows with caveat);
  `theoretical` computes the limit price from previous close / ex-rights
  reference price, board band and recorded ST status (new listings < 10
  trading days exempt), and treats an open at the limit price conservatively as
  unfillable for that side. An intraday high/low touching the limit is *not*
  treated as unfillable — only the open price is compared. `off` disables.
- T+1: shares bought today are not sellable until the next trading day;
  bonus shares added on ex-date are sellable (A-share convention).
- Board lot rules: main board/ChiNext 100-share lots (odd-lot remainder only
  sold in one order when closing a position); STAR market single order ≥ 200
  shares then 1-share increments; BSE single order ≥ 100 shares then 1-share
  increments (`board_lot_rules=false` forces the configured global lot).
- `fill_model=open_full` (default) fills rule-passing orders in full at the
  open; partial fills arise from T+1 sellable quantity or insufficient cash.
  `fill_model=prev_volume_cap` caps each order at
  `max_participation × prior trading day volume` (information available before
  the open; today's full volume is never used), partially fills / rejects with
  `liquidity` when the cap is below one board lot.
- Costs: historical statutory stamp duty and transfer fee schedules by trade
  date, commission with minimum, adverse slippage (bps or fixed), configurable
  `cost_multiplier` for cost sensitivity (same parameters/data version).

### 4.8 Accounting identity
Every day the engine enforces:
`total_assets = cash + position_value + dividends_receivable` (no liabilities,
no leverage; `frozen_cash = 0` because no resting orders exist), cash ≥ 0,
shares ≥ 0. Positions carry shares, sellable, close, mark price, market value,
weighted-average cost basis, unrealized P&L, target weight, delisted-frozen
flag and stale-missing-day count. Realized P&L uses weighted-average cost basis
including buy fees; sell proceeds are net of commission, stamp duty and
transfer fee. Daily rows include cumulative and daily realized P&L, commission,
stamp duty, transfer fee, slippage cost, dividend cash, cash, receivable,
position value, exposure, NAV and drawdown for both strategy and benchmark.

### 4.9 Benchmarks
- Broad index (`benchmark_index`, e.g. 000905): buy-and-hold price index from
  the first window open, gross of costs and **without dividends** — it is a
  price index, not a total-return index; this difference is stated in every
  report and summary.
- Equal-weight universe benchmark: gross (zero costs/slippage/lots; fractional
  shares) buy-and-hold of the same PIT-eligible universe with the same
  rebalance schedule, corporate actions, dividend pay-date handling and
  delisting policy; dividends accumulate as cash until the next rebalance.
  It isolates selection skill from cost/lot effects.

### 4.10 Experiments and reproducibility
Every run writes the artifact layout in §3 and records config hash, input hash,
data version, strategy/factor versions, parameters, git commit, dirty
fingerprint, Python/dependency versions, random seed, start/finish, elapsed,
peak RSS and status. `--expected-data-version` / `--expected-input-hash` fail
fast on mismatch. The saved HTML report is generated from frozen saved
artifacts after final timings are written (two-pass generation), so
`quantlab report generate` reproduces it byte-identically. `backtest replay`
re-runs a saved config from the config JSON and compares hashes, metrics,
trades and NAV.

### 4.11 Why not reuse the Phase 1 single-asset engine?
The Phase 1 engine is a single-symbol state machine with ETF-specific dividend
handling and a fixed MA20 signal. Phase 2 needs cross-sectional state, order
batches, portfolio weights, lots, board rules, T+1, corporate actions and
multi-benchmark analytics. Keeping the new portfolio layer separate preserves
Phase 1 CLI/artifacts exactly; shared pieces (storage, versioning, hashing,
report helpers, cost primitives concepts) are reused.
