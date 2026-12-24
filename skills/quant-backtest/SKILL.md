---
name: quant-backtest
description: Use when configuring, running, reviewing or extending quantlab backtests (MA20 timing vs buy-and-hold), validating execution/accounting invariants, or generating and auditing the HTML research report.
---

# quant-backtest — run and review honest backtests

## When to use this skill

- Running `quantlab backtest run` or regenerating a report with
  `quantlab report generate`.
- Reviewing a backtest for look-ahead bias, execution timing, cost/dividend
  correctness, or reproducibility.
- Adding a new signal/strategy or extending metrics/report content.
- Summarizing backtest results for a user, coordinator or research note.

Read `AGENTS.md` first; the research constraints are binding.

## Invariants the engine guarantees (and tests enforce)

1. **Signal timing**: `adj_close > MA(adj_close, ma_window)` at bar *t* close
   produces target 1 (long) or 0 (cash). Target for day *d* comes from the latest
   bar with date **strictly before** *d*; it executes at day *d*'s open. Same-day
   close signals are never filled same-day. Signals on the last day are ignored.
   Missing bars (suspension) block trading and carry the last close forward.
2. **Adjusted closes only for signals**: bars are raw unadjusted prices used for
   execution, valuation and cash. With `asset_type=etf`, total-return factors are
   built from `etf_dividends` (`factor *= prev_close / (prev_close − dividend)`);
   with `asset_type=stock`, `adj_factors` (`hfq_factor`) are used when present.
3. **Dividends as cash**: on an ex-date, shares held at the previous close receive
   `shares × dividend_per_share × (1 − dividend_tax_rate)` in cash. Raw price drop
   + cash credit equals total return; never also value at adjusted prices (no
   double counting).
4. **Costs & constraints**: buy `open × (1 + slippage_bps/1e4)`, sell
   `open × (1 − slippage_bps/1e4)`; commission
   `round(max(min_commission, notional × commission_rate), 2)`; stamp duty on
   sells only; whole `lot_size` lots limited by `cash × invest_fraction`; sells
   close the full position; long-only, no leverage, cash never negative.
5. **Benchmark**: buy-and-hold in the same window with the same initial capital,
   costs, lots and dividend mechanics (always long from the first window open).
6. **Reproducibility**: artifacts record `config_hash`, `input_hash`
   (bars + window trade dates + dividends + adj_factors) and `data_version`.
   Same code + config + data version → identical metrics, NAV, trades.
   `--expected-data-version` / `--expected-input-hash` fail fast on mismatch.
7. **Report from artifacts**: `report generate` reads saved `metrics.json`,
   `daily.parquet`, `trades.parquet`, `dividends.parquet` only and regenerates
   byte-identical HTML (deterministic Plotly div ids, no generation timestamp).

## Commands

```bash
# defaults: 510300 ETF, 2024, MA20, CNY 1,000,000, 3 bps commission (min CNY 5),
# 0 stamp duty, 2 bps slippage, 100-unit lots, 90 calendar days warm-up
uv run quantlab backtest run --symbol 510300 --asset-type etf \
  --start 2024-01-01 --end 2024-12-31 --ma-window 20

# reproducible re-run with recorded hashes
uv run quantlab backtest run --symbol 510300 --start 2024-01-01 --end 2024-12-31 \
  --ma-window 20 --expected-data-version dv_52627bede143 \
  --expected-input-hash <input_hash from metrics.json> --no-report --json

# regenerate the report from saved results (default: latest run)
uv run quantlab report generate --run-id <run_id>
uv run quantlab report generate --run-id <run_id> --output artifacts/backtests/<run_id>/report.html
```

Key flags: `--symbol`, `--asset-type etf|stock|index`, `--start`, `--end`,
`--ma-window`, `--initial-capital`, `--commission-rate`, `--min-commission`,
`--stamp-duty-rate`, `--slippage-bps`, `--lot-size`, `--invest-fraction`,
`--dividend-tax-rate`, `--warmup-days`, `--run-id`, `--expected-data-version`,
`--expected-input-hash`, `--no-report`, `--json`.

Prerequisites: a synced, validated warehouse (`data init`, `data sync` or
`data sync-all`, `data validate`). Required data: `trade_calendar`, the asset's
bars dataset (`etf_bars` / `stock_bars` / `index_bars`) covering
`[start − warmup, end]`, and `etf_dividends` (ETF) or `adj_factors` (stock). If
the calendar or bars are missing the runner raises a clear error telling you
which sync to run.

The full-market warehouse also stores `stock_dividends` (cash + bonus/transfer
shares) and `limit_status`/`suspensions`/`st_status`. Stock cash dividends are
**not yet wired into the engine** (stored for Phase 2); only ETF dividends and
stock `hfq_factor` signals are used by `backtest run`. Do not present stock
backtests as dividend-adjusted cash-return results. `limit_status` pools (recent
days only), suspensions (loose trailing snapshot) and ST history (SZ only) are
stored/validated but not yet used as execution constraints; missing rows mean
unknown, not clean.

## Artifacts and metrics

Saved under `artifacts/backtests/<run_id>/`: `config.json`, `metrics.json`
(config/metrics/comparison/info/notes/data_sources/gaps), `daily.parquet|csv`
(close, adj_close, ma, signal, target, shares, cash, position_value/weight, nav,
drawdown, dividend_cash, trade + benchmark columns), `trades.parquet|csv`
(signal_date, side, shares, open/exec price, notional, commission, stamp_duty,
slippage_cost, cash_after, shares_after, reason), `benchmark_trades.csv`,
`dividends.parquet|csv`, `report.html`. The run is recorded in SQLite
`backtest_runs`.

Metric conventions: cumulative = final NAV / initial capital − 1; annualized
uses 252 / n_days; volatility = std(daily NAV returns, ddof=1) × √252; Sharpe =
(mean×252 − rf) / (std×√252); max drawdown peak seeded with initial capital;
turnover = traded notional / average NAV (period and annualized); exposure =
share of days with shares > 0. `comparison` holds excess returns and final NAV
ratio.

## Review checklist before trusting or reporting a result

- [ ] Data is real (sources `akshare:*`), not `synthetic_test:*`; synthetic runs
      are only for tests/demos and labelled TEST DATA.
- [ ] `data validate` shows 0 errors, and relevant gaps are noted (e.g. ETF has
      no multiplicative factor; dividend events used instead; any missing bars).
- [ ] Trade log: every `date` is a trading day strictly after `signal_date`;
      BUY matches signal 1 and SELL matches signal 0 on `signal_date`.
- [ ] Dividends: NAV change on ex-date equals `shares_prev × (raw close change)
      + dividend_cash`; no adjusted price used in NAV.
- [ ] NAV identity holds every day: `nav = cash + shares × close`; cash ≥ 0;
      shares multiple of lot size.
- [ ] Costs/slippage assumptions are stated; benchmark uses the same costs and
      period; strategy vs benchmark cumulative/annualized/drawdown/Sharpe shown.
- [ ] `config_hash`, `input_hash`, `data_version` reported; re-run reproduces
      identical metrics; report regenerates from artifacts.
- [ ] Report includes data version, provenance, recorded gaps and disclaimer
      ("Phase 1 research validation only; not investment advice"); a single
      symbol/year is not generalized into a claim of edge.

## Extending

- **New strategy**: keep the execution/accounting loop untouched; add signal
  construction that only uses data ≤ current bar (no negative shifts/centering),
  carry the same target-next-open rule, add parameters to `BacktestConfig`
  (included in `config_hash`), and add synthetic tests for look-ahead, timing,
  fees, NAV reconciliation, dividend handling and determinism.
- **New metrics**: add to `metrics.py` with a documented convention and a
  hand-computed unit test; include in the HTML table where useful.
- **Report changes**: read only saved artifacts so regeneration stays possible
  and deterministic; keep charts single-axis, colorblind-safe (blue/orange),
  with legends, a metrics table (accessible table view), provenance and gaps.
- **Never** relax the no-look-ahead, next-open, raw-price/separate-dividend or
  reproducibility rules to make a result look better.
