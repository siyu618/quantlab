# Phase 2 Code Review — findings, fixes and cross-validation

Review performed on the Phase 2 branch `siyu618/phase2-portfolio` (commits
`c71a4c2`, `da3c884`, `f546007` and the final docs/skills commit).

**Scope note.** A separate external Codex/independent agent review session was
not used: this worktree was the only active Phase 2 worker (the parallel
`phase2-continue` worker was stopped by the coordinator), and the worker
protocol did not allow spawning helper agents. The review below is therefore a
structured adversarial review of the diff against the Phase 2 specification,
combined with **independent cross-validation**:

1. an independent hand-computed reference scenario (3 stocks, 30 trading days,
   zero-cost and cost-inclusive) whose expected trades, cash, share counts and
   NAV are derived by hand in the test file, not from engine output
   (`tests/unit/test_portfolio_engine.py::test_hand_computed_reference_*`);
2. an independent forward-return cross-check of the engine's signals on real
   data (selected-name adjusted 5-day forward returns vs engine annual NAV,
   factor quantile/bucket analysis) — see `docs/PHASE2_RESULTS.md` §4.3;
3. replay and byte-identical report regeneration checks on the headline run.

Focus areas: look-ahead bias, survivorship bias, data leakage, time alignment,
adjustment / dividend double counting, false fills, cash accounting, OOS
contamination, metric correctness, unnecessary complexity.

## Findings

### P0 — fixed (change results / correctness)

**P0-1. Delisted holdings froze the whole portfolio (legacy mark-only policy).**
With `delisted_policy=frozen_last_close`, delisted holdings could never be sold
and were marked at last close forever, while target weights counted them in
equity and buys competed for the remaining cash. On the first full 10-year run
all 37 positions were delisted-frozen by mid-2022, cash was CNY 10 and **no
trades occurred after 2022-06-13** — the reported −77.8% was a dead-portfolio
artifact, not a strategy result.
*Fix*: default policy `settle_last_close` — on/after `delist_date` settle the
position at the last valid close × (1 − `delisted_haircut`), credit proceeds to
cash, book realized P&L, log `delisted_settlement`, remove the position.
`haircut` / `frozen_last_close` remain as legacy mark-only options;
`zero_write_off` = 100% settlement; stress tests added at 50% and 100%.
*Regression tests*: `test_delisted_settlement_policy_recycles_capital_and_haircut_sensitivity`,
`test_delisting_and_long_suspension_valuation_policies`.

**P0-2. Corporate-action accounting disagreed with `adj_factors`.**
Cross-checking `adj_factors` factor jumps against `stock_dividends` showed:
- 1,024 factor-change events since 2015 (769 in 2016–2025) with **no**
  `stock_dividends` row (e.g. pure 送转 events 002699@2017-06-08,
  601012@2019-04-17). Raw prices dropped on the ex-date but no shares were
  added → fake NAV losses for held names.
- 33 share rows for factor-covered symbols with **no** factor change on the
  stated ex-date (e.g. bankruptcy restructuring share issuances 600136@2023-12-21,
  000620@2023-12-26). Applying them would have created fake share gains.
- 150 rows whose implied ratio disagreed with the factor jump by >1%.
*Fix*: `portfolio/corporate_actions.py::resolve_corporate_actions`: for symbols
with a varying factor table the adj-factor ratio is authoritative; agreeing rows
(≤1% difference using previous close) keep the cash/bonus/transfer split;
missing/disagreeing rows become value-preserving derived events
`transfer = ratio − 1` (`source=adj_factors_ratio`, `derived=true`); non-adjusting
share rows are ignored; symbols without a varying factor table trust the
dividend table. Counts exposed in `info`, notes, `data_quality.json`,
`corporate_actions.parquet` (`source`, `derived` columns), and `quantlab data
audit` (`adjustments.corporate_action_coverage`, quality issues).
*Regression test*: `test_corporate_action_reconciliation_uses_adj_factor_ratio`.
*Observed impact*: strategy avoided fake losses on one held name
(002699, +899 shares on 2017-06-08); equal-weight benchmark cumulative 10y
changed from +56.93% to +55.85%; strategy terminal result barely moved
(−97.86% → −97.89%), confirming the large loss is strategy-driven, not a
corporate-action artifact.

### P1 — fixed (correctness / reproducibility / model completeness)

**P1-1. Saved HTML report was not byte-identical on regeneration.**
The first report was generated before `metadata.json` (git/timings) and
`metrics.json` timings were finalised; `quantlab report generate` then embedded
different values (verified SHA changed on regeneration).
*Fix*: freeze metrics + metadata before generating the saved report, then
regenerate once more after finalising timings (two-pass in
`portfolio/runner.py`); report generation no longer mutates metrics/metadata.
*Verification*: integration test compares report bytes; headline
`pf_rev20_10y` regenerates to the same SHA-256
`92d0cf2be8…fb400`; golden replay/compare unchanged.

**P1-2. Day-0 limit checks and prior-volume cap had no prior close/volume.**
Prior close and volume were initialised empty at window start, disabling the
theoretical limit check and `prev_volume_cap` on the first window day.
*Fix*: seed `last_close` / `last_volume` from warm-up bars strictly before the
window (information available before the first open). Tests: limit fixtures
now exercise the first-day reference price; `prev_volume_cap` uses the warm-up
day volume and ignores same-day volume (explicit test).

**P1-3. Board trading units and odd-lot rules missing.**
Spec requires board-specific lot rules and odd-lot sells.
*Fix*: `execution/rules.py::LotRule` / `lot_rule_for` — main/ChiNext 100-share
lots with odd-lot remainder sold in one order when closing; STAR ≥200 shares
then 1-share increments; BSE ≥100 shares then 1-share increments;
`Broker.max_affordable_shares` binary search over aligned quantities with exact
fees. Tests cover main/STAR/BSE buy sizing, minimum commission, odd-lot
trimming and full odd-lot close.

**P1-4. No configurable conservative fill/liquidity model.**
*Fix*: `fill_model=prev_volume_cap` caps orders at
`max_participation × prior_trading_day_volume` (never same-day volume),
partially fills or rejects with reason `liquidity`; `open_full` remains default.
Test `test_prev_volume_cap_partial_fill_uses_prior_day_volume` sets same-day
volume to 1e9 to prove it is not used. Also added `invalid_price` rejection
distinct from `missing_bar`.

**P1-5. Portfolio construction gaps vs spec.**
Missing `min_positions`, `max_positions`, custom target weights and board
universe filter. *Fix*: `PortfolioConfig` + YAML mapping + engine selection:
`min_positions` skips the rebalance when too few names are eligible (counted,
holdings kept), `max_positions` caps selection, `custom_weights` strategy
applies explicit target weights (validated to leave cash reserve), `boards`
filter (main/chinext/star/bse) with `board_excluded` reason. Tests cover all
plus no-churn repeat rebalances and deterministic tie-breaking.

**P1-6. Factor cache ignored `min_observations`.**
Two `factor compute` calls with the same factor/window/data but different
`min_observations` shared a cache path, returning a stale panel.
*Fix*: `factor_version_id(..., min_observations=None)` includes the parameter
in the version hash (cache filename derives from the version); default `None`
keeps existing versions/filenames stable. Test added.

### P2 — fixed / documented

- Added daily `frozen_cash` (0; no resting orders) and `realized_pnl_daily`
  columns; documented cumulative vs daily realized P&L.
- `corporate_actions.parquet` now carries `source` and `derived` columns so
  derived/reconciled events are auditable.
- Report config table now states fill model, board-lot rules, min/max
  positions, weighting, settlement/stale policies (all model assumptions in the
  report).
- `data audit` gained a corporate-action reconciliation section and quality
  issues; `universe audit` output verified on real data.
- Legacy `frozen_last_close` / `haircut` policies documented as mark-only and
  non-default because they trap capital.

### P2 — acknowledged, not fixed (out of scope / documented)

- Dividend tax is a single configurable rate, not holding-period progressive
  (0/10/20%).
- Theoretical price-limit model treats a sell opening below the computed
  limit-down (e.g. 退市整理期 no-limit first day) as `limit_down`; conservative
  but approximate. Intraday high/low limit touches are correctly not equated
  to unfillable.
- ETFs are not in the portfolio universe (Phase 1 single-asset ETF backtest is
  unchanged); historical index constituent interfaces are reserved but not
  implemented (no free historical constituents in the warehouse).
- Price-limit pool history (14 recent days) and SH/BJ ST / suspension history
  are unavailable from the current sources; tri-state UNKNOWN is preserved.
- Index benchmark 000905 is a price index (no dividends); documented next to
  the equal-weight dividend-inclusive benchmark.
- Lot-floor drag when NAV is small means the strategy cannot always hold 30
  equal-weight names; this is a real A-share constraint, reported in results.

## Review checks that found no issue

| Area | Check | Evidence |
|---|---|---|
| Look-ahead | Factor prefix invariance (all 8 factors); truncation / future-price / future-CA / future-listing / future-delisting engine tests; no negative shifts in `src/`; signal uses close t, fills at t+1 open; last-day signal never filled | tests pass |
| Survivorship | Universe = current + delistings with list/delist dates; delisted-later names selectable before delist; future-listings excluded before list date; 83 no-bar old delistings reported, not invented | `test_future_listing_and_delisting_do_not_leak_into_past_selection` |
| Time alignment | adj-factor as-of date backward; dividend factor causal; ex-dates matched to trading calendar; suspension boundary excludes resume day | tests, audit |
| Adjustment/dividend double count | RAW execution/valuation + dividend/bonus accounting; passing `adj_factors` leaves NAV/trades identical | `test_adjusted_returns_and_cash_dividends_not_double_counted` |
| False fills | Next-open only; open price vs limit; missing/zero-volume blocked; T+1 sellable; cash hard check; board lots; liquidity cap prior-day only | engine tests |
| Cash/accounting | Daily identity `nav = cash + position_value + receivable` enforced in engine and tests; cash ≥ 0; realized/unrealized reconciliation; deferred dividends not spendable early | hand-computed tests |
| OOS contamination | Config frozen before runs; no parameter tuning after OOS; independent diagnostics reported alongside | `configs/strategies/reversal_20.yaml`, results doc |
| Metrics | Hand-computed Sharpe/Sortino/Calmar/drawdown duration/recovery, FIFO quality, tracking error/IR/beta/alpha, period base NAV | `tests/unit/test_analytics.py` |
| Determinism | Replay of headline: hashes/metrics/trades/NAV all match; report bytes identical | `backtest replay`, integration test |
| Complexity | Layered modules with registry-driven strategies/factors; no broker/live/K8s/Ray/Spark/Redis; engine core has no hard-coded reversal logic | design doc |

## Residual risk

The largest residual risks are data-driven, not engine-driven: SH/BJ historical
ST unknown (research vs strict 10y result differs by ~20 pp annualized),
delisting haircut assumption (0% vs 50% vs 100% changes annualized return from
−33% to −46% to −52%), missing dividend pay dates, and the extreme-tail
concentration of `reversal_20`. All are surfaced in artifacts, the report and
`DATA_COVERAGE.md`; Phase 3 recommendations list data and strategy fixes.
