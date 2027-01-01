---
name: quant-backtest
description: Use when configuring, running, reviewing or extending quantlab backtests — Phase 2 multi-stock portfolio strategies (reversal_20 etc.) and the Phase 1 single-asset ETF MA20 timing — validating execution/accounting invariants, comparing/replaying experiments and auditing HTML reports.
---

# quant-backtest — run, review and reproduce honest backtests

> **Phase 3.1 additions:** engine selection modes `random_selection`,
> `random_buy_and_hold`, `rank_band_reversal` (`rank_start/rank_end/rank_sample`,
> deterministic `random_seed`), `rank_quantile_reversal` (`rank_group/rank_groups`),
> `extreme_momentum`, `high_volatility`, `low_liquidity`, `high_liquidity`;
> quarterly rebalance; PIT risk-filter config fields (`filter_exclude_*`,
> `apply_risk_filters_to_benchmark`); shared-cache batch runner
> (`experiments/batch.py`) and `quantlab experiment ...` (see `quant-experiment`
> skill). `info["execution_capacity"]` reports min-commission extra cost, lot
> rounding gap, liquidity reduced/rejected orders and rejection counts.

## When to use this skill

- Running `quantlab backtest run` (config-driven portfolio strategy or
  single-asset MA timing), `backtest list/show/compare/replay`, or
  `quantlab report generate`.
- Reviewing a backtest for look-ahead bias, execution timing, cost/dividend
  correctness, universe/survivorship bias, or reproducibility.
- Adding a strategy/factor (see `skills/quant-factor/SKILL.md` and
  `docs/STRATEGY_DEVELOPMENT.md`) or extending metrics/report content.
- Summarizing backtest results honestly for a user or coordinator.

Read `AGENTS.md`, `CLAUDE.md`, `docs/BACKTEST_ENGINE.md`,
`docs/TRADING_RULES.md` first. The research constraints are binding.

## Invariants the engines guarantee (and tests enforce)

### Phase 2 portfolio engine (`src/quantlab/portfolio/engine.py`)

1. **Signal timing**: factors/signals at close *t* use data ≤ *t* only
   (trailing valid-bar observations). Orders execute at the **open of the next
   trading day** *t+1*; same-close fills are impossible; the last day's signal
   is never filled. Weekly/monthly schedules use the real calendar (never
   assumes Friday is a trading day).
2. **Point-in-time universe**: current `stock_list` + `delistings` with
   `list_date`/`delist_date`; future listings never enter early; stocks
   delisted later stay selectable before `delist_date`; 83 old delisted names
   without bars are reported, not fabricated. Filters: markets, boards, custom
   symbols, listing days, ST (tri-state), suspension/zero-volume, min price,
   min average amount; filter-reason counts recorded per run.
3. **Prices**: raw unadjusted prices for execution, cash, cost basis and NAV;
   total-return `adj_close` only for factor/signal computation. Corporate
   actions (cash dividends, bonus/transfer shares, delisting settlement) are
   reconciled against the adj-factor ratio (`source`/`derived` logged) so
   adjusted returns and dividends are never double counted.
4. **Execution**: T+1 sellable quantity; long-only; no leverage; cash never
   negative (hard check); board lot rules (main/ChiNext 100-lot, STAR 200+1,
   BSE 100+1, odd-lot close in one order); limit models (`theoretical` open
   price only / `recorded` covered dates only / `off`); missing or zero-volume
   bar blocks trading and carries last close; `open_full` or `prev_volume_cap`
   (prior-day volume only) fills; sells before buys; full order statuses and
   rejection reasons logged.
5. **Costs**: commission with minimum, historical statutory stamp duty
   (sell 0.10% → 0.05% from 2023-08-28) and transfer fee (0.002% → 0.001% from
   2022-04-29), adverse bps/fixed slippage, `cost_multiplier` for sensitivity.
6. **Accounting**: `total_assets = cash + position_value + dividends_receivable`
   checked daily; deferred dividends held in receivable until `pay_date` when
   known (ex-date credit with flagged assumption otherwise); delisted holdings
   settled at last close on/after `delist_date` (`settle_last_close`, haircut
   configurable; legacy mark-only policies available); stale-suspension valuation
   haircut configurable.
7. **Benchmarks**: equal-weight gross universe benchmark (same PIT universe,
   schedule, corporate actions, dividend and delist policy, fractional shares);
   broad index price benchmark (e.g. 000905) gross and **without dividends** —
   never call it a total-return index.
8. **Reproducibility**: `config_hash`, `input_hash`, `data_version`,
   strategy/factor versions recorded; same code + config + data version →
   identical metrics/trades/NAV (`backtest replay`); `report generate`
   reproduces byte-identical HTML; `--expected-data-version` /
   `--expected-input-hash` fail fast on mismatch.

### Phase 1 single-asset engine (unchanged, `backtest run --symbol ...`)

MA20 signal at bar *t* close, target from latest bar strictly before *d*,
executed at *d* open; raw prices + cash dividends (ETF dividends / stock
hfq factors as signal data only); whole lots; cash ≥ 0; buy-and-hold benchmark
with same costs/lots/dividends; byte-identical single-asset report.

## Commands

```bash
# Phase 2 portfolio backtest (config-driven; frozen formal strategy)
uv run quantlab backtest run --config configs/strategies/reversal_20.yaml \
  --run-id my_run [--no-report] [--json]
# sensitivity / staged variants
uv run quantlab backtest run --config configs/experiments/reversal_20_cost2.yaml --no-report --json
uv run quantlab backtest run --config configs/experiments/stage10_1y.yaml --json

# list / inspect / compare / replay experiments
uv run quantlab backtest list [--limit N] [--json]
uv run quantlab backtest show --run-id <id> [--json]
uv run quantlab backtest compare <id_a> <id_b> [--json]
uv run quantlab backtest replay --run-id <id> [--json]     # verifies hashes/metrics/trades/NAV

# regenerate HTML report from saved artifacts (byte-identical)
uv run quantlab report generate [--run-id <id>] [--output PATH] [--json]

# factors / universe / strategies
uv run quantlab factor list [--json]
uv run quantlab factor compute --factor reversal_20 --start 2024-01-01 --end 2024-12-31 [--json]
uv run quantlab factor analyze --factor reversal_20 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab universe list|show --date 2020-01-02|stats|audit [--json]
uv run quantlab strategy list [--json]

# Phase 1 single-asset default (510300 ETF, 2024, MA20)
uv run quantlab backtest run --symbol 510300 --asset-type etf \
  --start 2024-01-01 --end 2024-12-31 --ma-window 20
```

Prerequisites: synced, validated warehouse (`data init`, `data sync-all`,
`data validate`, `data audit`). Required datasets for portfolio runs:
`trade_calendar`, `stock_bars`, `stock_list`, `delistings`, `adj_factors`,
`stock_dividends`, `st_status`, `limit_status`, `index_bars` (for the index
benchmark). Missing data raises a clear error naming the sync needed.

## Artifacts and metrics

`artifacts/backtests/<run_id>/`: `config.yaml`, `config.json`, `metadata.json`
(git commit/dirty fingerprint, python/packages, seed, start/finish, elapsed,
peak RSS, status, timings), `metrics.json` (metrics, benchmark_metrics,
comparison, yearly/monthly returns, sample_metrics, info, notes, data_sources,
gaps, coverage_caveats, cost_model), `nav.parquet` (`daily.parquet` alias),
`positions.parquet`, `orders.parquet`, `trades.parquet`, `signals.parquet`,
`rejected_orders.parquet`, `corporate_actions.parquet`, `data_quality.json`,
`summary.md`, `report.html` (+ CSV mirrors). SQLite `portfolio_runs` /
`backtest_runs` rows. Metric formulas: `docs/BACKTEST_ENGINE.md` §5
(annualisation 252, rf configurable default 0, ddof=1, peak seeded with initial
capital, etc.).

## Review checklist before trusting or reporting a result

- [ ] Data is real (`akshare:*` / warehouse version), not `synthetic_test:*`;
      synthetic runs are only tests/demos and labelled TEST DATA.
- [ ] `data validate` 0 errors, gaps noted; report states `universe_mode`
      (`research` = approximate status coverage, not strict PIT), ST/SH-BJ gap,
      limit model, dividend pay-date assumption, delisting policy and cost model.
- [ ] Signals/trades: every trade `date` is a trading day strictly after
      `signal_date`; trade `open_price` equals that day's raw open; last-day
      signal never filled; no same-close fill.
- [ ] Universe: delisted symbols included before delist date, future listings
      excluded; 83 no-bar delisted symbols noted; strict vs research labelled.
- [ ] Costs/slippage/taxes match config and historical schedules; cost
      sensitivity (0x/1x/2x) reported when comparing strategies.
- [ ] Accounting: daily identity holds; cash ≥ 0; shares ≥ 0; dividends not
      spendable before pay date; no adj-return + dividend double counting;
      corporate-action resolution stats inspected (`derived`/`reconciled`/
      `ignored` counts); delisted settlement/haircut sensitivity reported.
- [ ] Metrics formulas/inputs verified; benchmark definitions clear (price
      index vs dividend-inclusive equal-weight universe); in/out-of-sample
      splits reported when configured; no OOS parameter tuning.
- [ ] `config_hash`, `input_hash`, `data_version`, versions reported; replay
      matches; report regenerates byte-identically; HTML report path given.
- [ ] Report includes data version, provenance, gaps, limitations and
      disclaimer ("research validation only; not investment advice"). A small
      subset run is not generalized into a claim of edge.

## Error handling

- Missing config/section → `BacktestError` / `BadParameter`; check YAML keys
  against `docs/STRATEGY_DEVELOPMENT.md` §2.
- `expected_data_version` / `expected_input_hash` mismatch → data changed;
  do not ignore; re-run without expected hashes or restore the data version.
- `universe is empty`, `no usable stock bars`, missing calendar → run the
  relevant `data sync`/`sync-all` and `data validate`.
- `replay mismatch` → code or data version changed; investigate before using
  results.
- Look-ahead or accounting suspicion → run the engine tests
  (`pytest tests/unit/test_portfolio_engine.py`) and inspect
  `docs/PHASE2_REVIEW.md`; never relax invariants to improve results.

## Extending

- Keep strategy/factor logic in registries; do not hard-code signals in the
  engine. Add tests for look-ahead, timing, fees, NAV identity, dividends and
  determinism (see `tests/unit/test_portfolio_engine.py`).
- Report changes must read only saved artifacts and stay deterministic.
- New metrics: documented formula + hand-computed unit test.

---

## Phase 4 additions (registered research workflow, benchmark audit, decomposition)

Read `skills/_shared/research-agent-core.md` and `docs/BENCHMARK_AUDIT.md`, `docs/PHASE35_CORRECTIONS.md`.
- Legacy A3/A4 `equal_weight_all` @1M CNY + 100-share lots is a cash proxy (~98% cash, audit FAIL), NEVER an EW market benchmark. Theoretical gross EW +55.85% (independent +56.93%, corr 0.999996). Benchmark classes: theoretical EW (fractional gross), tradable EW (lots/costs), CSI price indices (excl. dividends), random Top30, style-matched random, cash.
- Study backtests run through `uv run quantlab research run --study-id study_001_low_amount|study_002_single_vs_multifactor --background --json`; artifacts in `artifacts/research/phase4/<study>/` (`backtest.json`, `attribution.json` decomposition theoretical→tradable gross 0x→after-cost, `robustness.json` capital/cost/liquidity sweeps).
- `uv run quantlab benchmark audit --scope phase35 --json` or `--run-id <id> --json`; check cash ratio, low volatility, target-vs-actual weight gap, capital utilization, date alignment, return convention, definition consistency; `formal_alpha_allowed` requires overall PASS + prospective validation.
- Research 001: A +318.73% full / +235.03% aligned; E cap+industry +99.36% / +97.60%; F/F2 negative; residual RankIC significant (HAC t −8.67/−5.94) but not robust tradable long-only Alpha. Research 002: aligned low_amount +235.03% vs C1 −15.71%/C5 +30.49%/Ridge +20.32%/LightGBM +5.03%; style-matched random +156.32% insignificant (p 0.309); cost explains only ~3–18% of net gap vs ML; theoretical→tradable gap confounded by holding-window convention + frictions.

> **Phase 4.1**: run backtests through a Research Spec V2 (`configs/research/v2/`), not per-study scripts; `quantlab research compile --config ... --json` shows experiments/cache/budget and parameter bindings; costs/execution/universe fields map to the same portfolio engine (next-open, lots, T+1, historical costs, delisting settlement).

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
