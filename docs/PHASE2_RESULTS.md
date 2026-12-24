# Phase 2 Results — First full-market cross-sectional backtest (`reversal_20`)

All real-data numbers below were produced on the local warehouse
`/Users/zhiyutian/quantlab/data`, data version **`dv_aa0f5ec7e4e8`**
(AKShare 1.20.94, 12,037,296 stock bar rows, 5,925 reference symbols,
2015-01-05..2026-12-23), with the committed code at `f546007` (see §11 for the
commit list). Artifacts are under
`/Users/zhiyutian/quantlab/artifacts/backtests/<run_id>/`. No number here is
synthetic; synthetic fixtures in tests are labelled `synthetic_test:*`.

**This is a research validation, not investment advice.** The formal
`reversal_20` strategy lost money over 2016–2025 under the frozen
specification. The result is reported as observed and is not tuned.

## 1. What was delivered

- **Architecture**: modular `universe / factors / strategies / portfolio /
  execution / accounting / analytics / experiments / report / data.portal`
  layers (`docs/PHASE2_DESIGN.md`), keeping Phase 1/1.5 CLI and single-asset
  backtest backward compatible.
- **DataPortal** (one-shot batch loading + cache, version binding, input hash)
  and dense NumPy `[date × security]` matrices for open/close/volume/valid/
  tradable.
- **Point-in-time universe**: current `stock_list` + `delistings`, listing/
  delisting dates, board filters (main/ChiNext/STAR/BSE), custom symbol list,
  min listing days, ST / suspended / zero-volume / price / average-amount
  filters, research vs strict mode, tri-state TRUE/FALSE/UNKNOWN status with
  filter-reason counts; CLI `universe list/show/stats/audit`.
- **Factor framework**: 8 factors (`reversal_5/10/20`, `momentum_20/60`,
  `volatility_20`, `amount_mean_20`, `volume_ratio_20`), parametrised window /
  min observations, vectorised trailing-observation computation, deterministic
  version id + cache + export, minimal IC/RankIC/quantile diagnostics; CLI
  `factor list/compute/analyze`.
- **Strategies & portfolio**: `reversal_20`, cross-sectional momentum, low-vol,
  generic single-factor top/bottom, equal-weight all, custom weights; top/bottom
  K, equal/custom weighting, `max_weight`, `min_positions` (skip guard),
  `max_positions`, `cash_buffer`, daily/weekly/monthly/every-N rebalance on the
  actual calendar, deterministic tie-breaking, sells-first partial rebalancing,
  no-churn lot alignment.
- **Execution/Broker**: next-open fills only; T+1; long-only; no leverage/cash
  overdraft; price limits (`recorded` / `theoretical` / `off`, open-price
  conservative model, intraday touch not conflated); suspension/missing-bar
  blocking; board lot rules (main/ChiNext 100-lot + odd-lot close, STAR 200+1,
  BSE 100+1); `open_full` and `prev_volume_cap` conservative fill models;
  historical stamp-duty / transfer-fee schedules, commission with minimum,
  adverse bps/fixed slippage, cost multiplier; full order status/rejection
  reason logging.
- **Accounting & corporate actions**: raw-price execution/valuation;
  total-return adjusted closes only for signals; cash dividends (pay-date
  receivable when known, ex-date approximation otherwise), bonus/transfer
  shares, record/ex/pay dates, corporate-action reconciliation against the
  adj-factor ratio, delisting settlement policy (`settle_last_close` default,
  0/50/100% haircut stress tests, legacy mark-only policies), configurable
  long-suspension stale-valuation haircut, daily account identity check,
  realized/unrealized P&L, cost basis, fee breakdown.
- **Analytics**: full metric set in `docs/BACKTEST_ENGINE.md` §5, equal-weight
  universe and broad index benchmarks, benchmark-relative metrics, yearly /
  monthly returns, in-sample / out-of-sample period metrics.
- **Experiments & reproducibility**: artifact layout per run, git commit +
  dirty fingerprint, package/python versions, seed, timings, peak RSS, status,
  config/input hashes, data version, factor/strategy versions; CLI
  `backtest list/show/compare/replay`, `report generate`; byte-identical report
  regeneration; replay verification.
- **Reports**: self-contained Chinese Plotly HTML report (19 required content
  items across 12 sections: config, cards, NAV/drawdown, excess, yearly bars,
  monthly heatmap, rolling Sharpe/volatility, positions, turnover/cost,
  rejections, in/out-of-sample, yearly table, holdings, trades, corporate
  actions, data quality/limitations, reproducibility, data provenance).
- **Tests** (see §2) including look-ahead, trading, accounting, portfolio, an
  independent hand-computed 3-stock/30-day reference scenario, CLI/experiment
  integration and regression of all Phase 1/1.5 tests.
- **Docs & skills**: `PHASE2_DESIGN.md`, `BACKTEST_ENGINE.md`,
  `TRADING_RULES.md`, `FACTOR_DEVELOPMENT.md`, `STRATEGY_DEVELOPMENT.md`,
  `PHASE2_REVIEW.md`, this file, updated `PERFORMANCE.md`, `DATA_COVERAGE.md`,
  `README.md`, `AGENTS.md`, `CLAUDE.md`; skills `quant-data`, `quant-backtest`
  updated and new `quant-factor`, `quant-review`, `quant-report`.

## 2. Test results

Final run on the committed tree:

```
uv run ruff check .        → All checks passed!
uv run pytest -q           → 135 passed, 1 skipped   (1 skipped = live AKShare test, not run by default)
```

New Phase 2 test modules:

- `tests/unit/test_portfolio_engine.py` (22 tests): look-ahead truncation /
  future price change / future listing / future delisting / future corporate
  action; next-open execution, T+1, limit-up/limit-down (and intraday-high not
  conflated), suspension/missing bar, insufficient cash partial fill, min
  commission, board lots (main/STAR/BSE) and odd-lot close, `prev_volume_cap`
  partial fill using prior-day volume, delisting settlement & haircut
  sensitivity, stale valuation, equal weight / max weight / max positions /
  min positions / no-churn, custom weights, board filter, corporate-action
  reconciliation, holiday rebalance, last-day signal not filled, determinism,
  and two hand-computed 3-stock/30-day reference scenarios (zero-cost and
  cost-inclusive, expected trades/cash/shares/NAV derived independently by
  hand, not from engine output).
- `tests/unit/test_factors.py`: registry, hand-computed formulas, prefix
  invariance, min observations, version/cache, diagnostics.
- `tests/unit/test_universe.py`: calendar holiday rebalance, tri-state status
  and suspension boundary, point-in-time universe filters.
- `tests/unit/test_execution_accounting.py`: historical fee schedules, cost
  modes/multiplier/slippage, broker lot sizing, limit rules, accounting
  identities.
- `tests/unit/test_analytics.py`: hand-computed Sharpe/Sortino/Calmar/
  drawdown duration, monthly/yearly returns, FIFO trade quality, benchmark
  relative metrics, period base NAV.
- `tests/integration/test_portfolio_cli.py`: config loading, full synthetic
  portfolio run (all artifacts, report), byte-identical report regeneration,
  list/show/compare/replay, universe list/show/stats/audit, factor
  list/compute, strategy list.
- Existing Phase 1/1.5 suites (`test_engine`, `test_metrics`, `test_provider`,
  `test_storage_sync`, `test_fullmarket`, `test_validate`,
  `test_revisions_restore`, `test_audit`, `test_cli`,
  `test_pipeline_synthetic`) all still pass.

Real-data staged tests run (see §3) and the independent review cross-check
(`PHASE2_REVIEW.md`) found and fixed the issues listed there (delisted-holdings
capital freeze, report regeneration non-determinism, missing/inconsistent
corporate-action rows, factor cache key).

## 3. Real-data staged test sequence

Run in increasing scope on the real warehouse; all completed successfully
(`--json`, wall time from `/usr/bin/time -l`, internal timings from
`metadata.json`):

| Stage | Config | Symbols / window | Trades | Cumulative return | Annualized | Sharpe | Max DD | Internal / wall s | Peak RSS GB |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| 10 stocks, 1 year | `configs/experiments/stage10_1y.yaml` | 10 / 2024 | 312 | +37.45% | +39.27% | 1.128 | −21.90% | 0.60 / 1.90 | 0.40 |
| 100 stocks, 3 years | `configs/experiments/stage100_3y.yaml` | 100 / 2021–2023 | 5,046 | +4.97% | +1.69% | 0.184 | −30.32% | 0.61 / 1.70 | 0.50 |
| Full market, 1 year | `configs/experiments/full_market_1y.yaml` | 5,433 / 2024 | 2,294 | −32.78% | −33.88% | −0.754 | −54.16% | 3.31 / 4.56 | 4.20 |
| Full market, 10 years | `configs/strategies/reversal_20.yaml` | 5,696 / 2016–2025 | 14,856 | −97.89% | −32.99% | −1.512 | −98.00% | 9.83 / 11.36 | 5.41 |

The 10-stock and 100-stock subsets are hand-picked long-listed symbols
(`stage10_1y.yaml` top_k=5, `stage100_3y.yaml` top_k=30) used to validate the
pipeline progressively, not research universe results. The full-market 1-year
2024 result is −32.78% vs CSI 500 +5.46% and equal-weight universe +5.11%.
During the staged runs and the subsequent review, delisted holdings originally
froze the portfolio (100% of capital trapped in delisted names by mid-2022 when
using the legacy mark-only policy); this was fixed by the default
`settle_last_close` policy before the final results above were produced.

## 4. Formal `reversal_20` strategy — frozen specification

Config `configs/strategies/reversal_20.yaml` (frozen before the final runs):

- `name: reversal_20`, initial cash CNY 1,000,000
- universe: markets SH, SZ; exclude ST/suspended/zero-volume; min listing days
  250; mode `research` (approximate status coverage, explicitly labelled)
- factor: `reversal_20` = `-(adj_close_t / adj_close_{t-20} − 1)` (20 valid-bar
  observations), higher = larger past decline, top 30
- portfolio: equal weight, `max_weight 0.10`, cash reserve 1%
- rebalance: weekly (signal at the last trading day of each week per the real
  calendar, execution at the next trading day's open)
- execution: next open, T+1, theoretical price-limit model, `open_full` fill,
  board lot rules on
- cost: commission 3 bps (min CNY 5), adverse slippage 5 bps, historical stamp
  duty (0.10% → 0.05% from 2023-08-28) and transfer fee (0.002% → 0.001% from
  2022-04-29), cost multiplier 1.0
- delisting policy: settle at last close (0% haircut); stale valuation off
- benchmark: CSI 500 **price index 000905** (gross, no dividend component —
  not a total-return index; the equal-weight universe benchmark includes
  dividends and is shown alongside)
- samples: in-sample 2016-01-01..2022-12-31; out-of-sample 2023-01-01..2025-12-31

Run: `uv run quantlab backtest run --config configs/strategies/reversal_20.yaml --run-id pf_rev20_10y`
(artifacts: `/Users/zhiyutian/quantlab/artifacts/backtests/pf_rev20_10y/`).

### 4.1 Full-period results (2016-01-04 .. 2025-12-31, 2,430 trading days, 511 weekly rebalances)

| Metric | Strategy | Equal-weight universe (gross, w/ dividends) | CSI 500 price index 000905 (gross, ex-dividends) |
|---|---:|---:|---:|
| Final NAV (CNY) | 21,064.82 | 1,558,479.46 | 980,311.24 |
| Cumulative return | **−97.89%** | +55.85% | −1.97% |
| Annualized return | **−32.99%** | +4.71% | −0.21% |
| Annualized volatility | 24.47% | 24.64% | 22.51% |
| Sharpe | −1.512 | 0.311 | 0.104 |
| Sortino | −1.941 | — | — |
| Calmar | −0.337 | — | — |
| Max drawdown | −98.00% | −49.81% | −47.23% |
| Max DD duration (days) | 2,361 (peak 2016-04-15 → trough 2025-12-17, not recovered) | 1,126 | 1,350 |
| Max DD recovery (days) | None | 447 | 671 |
| Daily win rate | 45.7% (trade success rate) | — | — |
| Annualized turnover | 53.3× | — | — |
| Avg positions | 23.7 (max 30 selected; fewer as NAV fell below lot sizes) | — | — |
| Trades / orders / rejected | 14,856 / 16,602 / 1,746 (10.5%) | — | — |
| Total costs (CNY) | 241,616.80 (commission 87,879.83; stamp 74,865.29; transfer 2,999.33; slippage 75,872.35) | 0 | 0 |
| Costs / avg NAV | 81.9% | — | — |
| Dividends received (CNY) | 10,103.03 | 91,739.44 | — (excluded) |
| Avg holding period (FIFO, calendar days) | 227.7 | — | — |
| Exposure | ~98% early, declining with lot-size floor | 100% | 100% |

Relative to CSI 500 price index: cumulative excess **−95.92%**, annualized
excess **−39.26%**, tracking error 19.43%, information ratio **−2.02**,
alpha **−38.34%**, beta 0.71, correlation 0.66. Relative to the equal-weight
universe (gross, dividend-inclusive): cumulative excess **−153.74%**,
annualized excess −44.66%, tracking error 17.91%, IR −2.49, alpha −42.30%,
beta 0.73.

Yearly returns:

| Year | Strategy | Equal-weight universe | CSI 500 price index |
|---|---:|---:|---:|
| 2016 | −8.68% | −9.67% | −17.75% |
| 2017 | −18.24% | −13.76% | −0.20% |
| 2018 | −63.42% | −29.56% | −33.32% |
| 2019 | −18.37% | +28.98% | +26.38% |
| 2020 | −53.48% | +18.79% | +20.87% |
| 2021 | −30.00% | +27.95% | +15.58% |
| 2022 | −17.66% | −8.39% | −20.31% |
| 2023 | −33.14% | +8.19% | −7.42% |
| 2024 | −31.47% | +5.11% | +5.46% |
| 2025 | −23.10% | +39.06% | +30.39% |

Monthly returns (125 months) are stored in `metrics.json`
(`monthly_returns.strategy`) and shown as a heatmap in the HTML report.

Rejected/partial order reasons: `missing_bar` 1,069; `insufficient_cash` 521;
`limit_down` 104; `delisted_no_bar` 32; `limit_up` 19; `suspended_zero_volume` 1.
Delisted settlements: 145 events, proceeds CNY 404,333.12, realized P&L
−238,212.17. Corporate actions in window: 33,382 events; 32,463 dividend-table
rows, 769 derived from adj-factor ratio, 150 reconciled, 31 non-adjusting rows
ignored, 11 cash-only rows; pay dates known/immediate 0, unknown assumed
ex-date 31,952.

### 4.2 In-sample vs out-of-sample

Frozen split: in-sample 2016-01-01..2022-12-31 (7 years); out-of-sample
2023-01-01..2025-12-31 (3 years). No parameter was changed after seeing the
out-of-sample result.

| Period | Portfolio | Cumulative | Annualized | Volatility | Sharpe | Max DD | Max DD duration (days) | Trades |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| In-sample | Strategy | **−94.02%** | −34.09% | 27.13% | −1.399 | −94.51% | 1,634 | 12,330 |
| In-sample | Equal-weight universe | −1.45% | −0.22% | 24.32% | 0.114 | −49.81% | 1,126 | — |
| In-sample | CSI 500 price | −22.99% | −3.79% | 22.83% | −0.054 | −47.23% | 1,350 | — |
| Out-of-sample | Strategy | **−64.77%** | −30.34% | 16.68% | −2.083 | −65.62% | 724 | 2,526 |
| Out-of-sample | Equal-weight universe | +58.15% | +17.22% | 25.37% | 0.754 | −32.39% | 397 | — |
| Out-of-sample | CSI 500 price | +27.30% | +8.73% | 21.75% | 0.493 | −31.15% | 570 | — |

Out-of-sample vs CSI 500 price: annualized excess −45.42%, tracking error
22.74%, IR −2.00, alpha −37.75%, beta 0.25. Out-of-sample vs equal-weight:
annualized excess −53.61%, IR −2.44.

### 4.3 Why is the strategy so negative? (factor diagnostics and mechanism)

The result is a genuine property of this frozen extreme-tail strategy on this
warehouse, not an accounting artifact; the engine's daily NAV was cross-checked
against selected-name adjusted forward returns and the independent review. Key
diagnostics (all real data, `quantlab factor analyze reversal_20`, weekly
sample, 5-day horizon):

- Full-universe factor diagnostics 2016–2025 (509 sample dates, 2,106,852
  observations): IC mean **+0.0301** (t = 5.51, 59.1% positive), RankIC mean
  **+0.0534** (t = 8.42, 62.7% positive). Quintile mean forward 5-day returns:
  Q1 (lowest reversal) −0.129%, Q2 +0.250%, Q3 +0.307%, Q4 +0.294%, Q5
  +0.245%; top-minus-bottom spread **+0.373%** per week. In 2019: Q5 +0.666%/
  week vs Q1 −0.010%; in 2018 (bear market): Q5 −0.417% vs Q1 −1.12%; in 2020:
  Q5 +0.149% vs Q1 +0.446% (factor reversed).
- However the **extreme top 30** (the strategy's selection) behaves very
  differently from the broad Q5 bucket: on 2019 real data the selected top-30
  bucket averaged **−0.705%** per 5-day week (0.7 missing observations/week)
  while ranks 31–100 averaged +0.555%/week and ranks 101–300 +0.880%/week. The
  selected stock forward returns implied by the engine's signals averaged
  −2.14%/week in 2018 (engine annual −63.4%) and −0.29%/week in 2019 (engine
  −18.4%), matching the engine NAV. The extreme 20-day losers are dominated by
  distressed names (ST/*ST, delisting candidates, restructuring/penny stocks,
  SH names whose ST status is UNKNOWN and therefore not excluded in research
  mode).
- Amplifiers: (a) weekly full replacement with ~53× annual turnover and
  0.10–0.25% round-trip costs → ~13%/yr cost drag; (b) 100-share lot floor as
  NAV falls below the level where 30 equal positions of 3.3% can each buy one
  lot of a CNY 10+ stock, leaving cash idle and fewer positions (avg positions
  fall from ~31 early to ~10 by 2025); (c) delisting losses settled at last
  close (145 settlements, realized loss CNY 238k); (d) SH/BJ ST unknown.
- Factor diagnostics use forward returns that drop missing observations
  (survivorship bias in the diagnostic itself for delisting names), whereas
  the backtest settles delisted holdings, so the diagnostic Q5 is optimistic
  relative to a tradable long-only portfolio.

The negative result was not caused by a bug in the engine: the equal-weight
universe benchmark earns +55.85% (with dividends) over the same universe,
schedule, corporate actions and delisting policy; stage runs can be positive;
and the hand-computed reference tests reconcile to the cent.

## 5. Cost sensitivity (same frozen parameters and data version)

| Run | `cost_multiplier` | Final NAV | Cumulative | Annualized | Sharpe | Max DD | Total costs (CNY) | Costs / avg NAV |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `pf_rev_cost0` | 0.0 (no costs/slippage) | 73,682.64 | −92.63% | −23.69% | −0.896 | −94.76% | 0 | 0% |
| `pf_rev20_10y` | 1.0 (normal) | 21,064.82 | −97.89% | −32.99% | −1.512 | −98.00% | 241,616.80 | 81.9% |
| `pf_rev_cost2` | 2.0 (double) | 7,713.78 | −99.23% | −39.62% | −2.055 | −99.24% | 410,948.37 | 164.3% |

Costs matter substantially (−23.7% → −33.0% → −39.6% annualized) but the
strategy is already deeply negative without costs, so costs are an amplifier,
not the primary cause. `backtest compare pf_rev_cost0 pf_rev_cost2` reports
`same_data_version=true`.

## 6. Delisting, stale-suspension and universe-mode sensitivities (10y)

| Run | Variant | Cumulative | Annualized | Sharpe | Max DD | Notes |
|---|---|---:|---:|---:|---:|---|
| `pf_rev20_10y` | settle at last close, 0% haircut (headline) | −97.89% | −32.99% | −1.512 | −98.00% | 145 settlements, realized −CNY 238k |
| `pf_rev_delist_hc50` | settle with 50% haircut | −99.74% | −46.07% | −2.406 | −99.75% | haircut loss sensitive |
| `pf_rev_delist_hc100` | `zero_write_off` (100% haircut) | −99.92% | −52.36% | −2.421 | −99.93% | |
| `pf_rev_stale60_hc50` | missing >60 trading days → 50% mark haircut | −97.89% | −32.99% | −1.434 | −98.00% | mark path changes only; final NAV/trades identical |
| `pf_rev_strict_10y` | `universe_mode=strict` (unknown ST excluded → SH/BJ excluded) | −77.95% | −14.51% | −0.395 | −89.59% | SZ-only universe; 16,690 dividends; still negative |

Note on stale sensitivity: trades and final cumulative/annualized return are
identical to the headline, while the annualized volatility (25.61% vs 24.47%)
and Sharpe (−1.434 vs −1.512) differ because the 50% mark haircut was applied
to 17 held symbols that were missing ≥60 consecutive trading days before
resuming (1,096 NAV days differ, max daily NAV difference CNY 64,009.80); the
marks are restored on resumption, so the terminal NAV is unchanged. The
cumulative return is unchanged to 4 decimal places. Treat the stale sensitivity
as showing no terminal-value change under a 60-day/50% policy, only a different
intra-suspension valuation path.

## 7. Performance and memory (detail in `PERFORMANCE.md`)

Full-market 10-year run `pf_rev20_10y`: internal total **9.83 s**, wall
**11.36 s** (incl. `uv` startup), peak RSS **5.41 GB** — within the targets
(≤60 s, ≤12 GB). Breakdown: portal loads 1.5 s; `prepare_bars` 2.55 s; input
hash 0.58 s; factor + snapshots 1.72 s; dense matrices 0.94 s; selection 0.31 s;
simulation 0.70 s (2,430 days, 16,602 orders); metrics 0.19 s; report 0.40 s.
Cost/haircut/strict variants: 8.5–8.7 s internal, 6.2–6.7 GB peak RSS.

## 8. Reproducibility evidence

Headline run `pf_rev20_10y` (`metadata.json` / `config.json`):

- `data_version`: `dv_aa0f5ec7e4e8`
- `config_hash`: `1582828a65850dc1`
- `input_hash`: `8d37eeadef31bbd4165d50ac4a6e18abd626b4b2896aa73d9713916aecada2d6`
- `strategy_version`: `reversal_20:v1`; `factor_version`: `fv_a329c8c9f386`
- git commit `f54600704b09249541a5286701b5f2ba20c1ac8c` (branch
  `siyu618/phase2-portfolio`), working tree clean at run time
- Python 3.11.5, Polars 2.2.0, NumPy 2.4.6, DuckDB 2.0.1, AKShare 1.20.94,
  random seed 0
- `backtest replay --run-id pf_rev20_10y`: `config_hash_match=true`,
  `input_hash_match=true`, `data_version_match=true`, `metrics_match=true`,
  `trades_match=true`, `nav_match=true` (replay run
  `replay_pf_rev20_10y_20261224T150418_f8bd`, 10.93 s, 5.67 GB).
- `report generate --run-id pf_rev20_10y` reproduces byte-identical HTML:
  SHA-256 `92d0cf2be8165f35fd8a9c30545090ec0397ed52a654c09c2b2a112b202fb400`
  before and after regeneration (5.6 MB self-contained Plotly).

## 9. HTML report and artifacts

- Headline report: `/Users/zhiyutian/quantlab/artifacts/backtests/pf_rev20_10y/report.html`
- Artifacts: `config.yaml`, `config.json`, `metadata.json`, `metrics.json`,
  `nav.parquet` (`daily.parquet` alias), `positions.parquet`,
  `orders.parquet`, `trades.parquet`, `signals.parquet`,
  `rejected_orders.parquet`, `corporate_actions.parquet`, `data_quality.json`,
  `summary.md` (+ CSV mirrors) in the same directory.
- Other runs: `pf_stage10_1y`, `pf_stage100_3y`, `pf_full_1y`,
  `pf_rev_cost0`, `pf_rev_cost2`, `pf_rev_delist_hc50`,
  `pf_rev_delist_hc100`, `pf_rev_stale60_hc50`, `pf_rev_strict_10y`;
  factor diagnostics `fa_reversal20_weekly`, `fa_rev_2018`, `fa_rev_2019`,
  `fa_rev_2020` under `/Users/zhiyutian/quantlab/artifacts/factors/`.

## 10. Known data gaps and their impact on these results

1. **SH/BJ historical ST unavailable** (SZ proxy only; 643 symbols). In
   research mode 35,570 candidates were excluded by recorded ST (all SZ);
   SH/BJ ST names are included. `strict` mode (which excludes all SH/BJ due to
   unknown ST) changes the 10y result from −97.9% to −78.0% — the gap is
   material. Every artifact labels research mode as
   `research_approximate_status_coverage`.
2. **Limit pools only recent 14 days** → 2016–2025 uses the theoretical
   price-limit model (unknown ST uses board band: 5,862 order attempts on
   ST-unknown names; 19 buys blocked at limit-up, 104 sells at limit-down).
3. **Suspension history incomplete** → missing/zero-volume bars are treated as
   non-tradable; 1,069 orders rejected `missing_bar`; cannot distinguish
   suspension from source gap.
4. **Delistings only SSE+SZSE** (no BSE) and 83 old delisted names with no bars
   since 2015 excluded (86 delisted symbols had no usable bars in the 10y
   load window; 255 had bars). Delisting loss assumption is material: 50%/100%
   haircut stress runs drop annualized return to −46.1% / −52.4%.
5. **Dividend pay dates missing** for ~all events (31,952 ex-date assumed in
   10y); **corporate action table incomplete/inconsistent** (769 derived, 150
   reconciled, 31 ignored; see `DATA_COVERAGE.md`).
6. **Dividend tax not modelled by holding period** (rate default 0).
7. **Index 000905 is a price index**; dividends are excluded from the index
   benchmark (CSI 500 total-return index is not in the warehouse). The
   equal-weight universe benchmark includes dividends and is provided as the
   total-return-style comparison.
8. **No delisted-symbol delisting notice/board price data**; settlement at
   last close is an assumption.

## 11. Git commits (Phase 2 branch `siyu618/phase2-portfolio`)

- `8eca96e` Phase 2 checkpoint: portfolio engine, universe, factors, execution,
  accounting, analytics, experiments, report, audit extensions
- `c71a4c2` Engine: board lot rules, volume-participation fill cap, min/max
  positions, custom weights; add engine test suite
- `da3c884` Phase 2 WIP checkpoint: engine, factors, universe, CLI, experiments,
  report and tests (coordinator checkpoint of the recovered worktree)
- `f546007` Corporate action reconciliation from adj-factor ratio, board
  filter, audit coverage, CA source log (code state that produced the final
  result artifacts above; working tree clean at run time)
- `5f3ff22` Factor cache version includes `min_observations`; audit
  corporate-action coverage fix (does not change default strategy results:
  default `min_observations=None` keeps the same factor version, and the audit
  change only affects `quantlab data audit` output)
- `ea979ab` Phase 2 docs, results, review and skills
- Audit follow-up commit: Polars-based corporate-action coverage (audit only;
  does not change backtest results).

## 12. Phase 3 recommendations

1. **Fix the factor/strategy construction, not the engine**: the raw
   `reversal_20` score has positive cross-sectional RankIC (+0.053) but its
   extreme top-30 tail is dominated by distressed/tiny/distracted names. Phase 3
   should add liquidity/size/price floors, ST-unknown handling or SH ST data,
   winsorisation, industry/size neutralisation, and test top-decile vs
   top-30, before promoting any reversal strategy.
2. **Acquire historical status data**: SH/BJ ST history, full suspension
   history and historical limit-pool data (or a validated theoretical-limit
   dataset) are the largest data gaps. Improve `stock_dividends` (送转 events,
   pay dates, true ex-dates) rather than relying on reconciliation.
3. **Research infrastructure**: full IC/RankIC/ICIR time series, factor
   correlation/neutralisation, multi-factor combination, turnover-aware
   optimisation; extend the universe module with ETF and historical index
   constituent interfaces (data permitting).
4. **Execution realism**: model 退市整理期 / no-limit first days explicitly,
   volume-participation default for illiquid names, dividend tax by holding
   period, and intraday VWAP/twap sensitivity as an alternative fill model.
5. **Portfolio construction**: share-count lot floor is a real capacity
   constraint for small NAV; report capacity/liquidity metrics, consider
   fewer names / higher cash buffer only with a pre-registered hypothesis, and
   add explicit delisting-risk screens.
6. **Data operations**: run `data update` daily, keep the version manifest
   clean, and investigate the 138 `stock_dividends` provider errors.
7. **Performance**: current 10y full-market run is ~10 s / 5.4 GB; only
   optimise if history or universes grow (e.g. minute data).
