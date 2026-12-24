# A-share Trading Rules, Costs and Model Assumptions

Implemented in `src/quantlab/execution/rules.py`, `execution/costs.py`,
`universe/statuses.py`, `accounting/account.py`, `portfolio/data.py` and
`portfolio/corporate_actions.py`. All assumptions here are also written into each
run's `metrics.json` notes, `data_quality.json`, `summary.md` and `report.html`.

## 1. Execution timing

- Signal at close of trading day *t* (using data ≤ *t* only); order attempted at
  the **open of the next trading day** *t+1*. Same-close fills are impossible.
- The last day's signal is not filled (no next trading day in the window).
- Orders are attempted once at the open and are not retried until the next
  scheduled rebalance. No resting/limit orders, no intraday simulation.

## 2. Board and price-limit rules

| Board | Detection (board column or symbol) | Daily price-limit band |
|---|---|---|
| Main board | `main`, other SH/SZ codes | ±10% |
| Main board ST / *ST | recorded ST interval TRUE | ±5% |
| ChiNext 创业板 | `chinext`, 300/301 | ±20% from 2020-08-24; ±10% before |
| STAR 科创板 | `star`, 688/689 | ±20% |
| Beijing Stock Exchange | `bse`, exchange BJ / 92xxxx / 4/8 | ±30% |

- Theoretical limit prices: `up = round(prev_ref × (1 + pct), 2)`,
  `down = round(prev_ref × (1 − pct), 2)`, floor 0.01, where `prev_ref` is the
  previous valid close adjusted for today's ex-date cash/bonus/transfer events:
  `(prev_close − cash_per_share) / (1 + bonus + transfer)`.
- New listings with fewer than 10 trading days since `list_date` are exempt from
  the theoretical model (no limit on the first days / 20%+ bands apply).
- `limit_price_model=theoretical`: conservative open model — a BUY with open ≥
  theoretical limit-up is rejected `limit_up`; a SELL with open ≤ theoretical
  limit-down is rejected `limit_down`. An intraday high/low touching the limit
  is **not** treated as unfillable when the open is inside the band. Opening
  below the band (e.g. 退市整理期 first day without limit) can cause a sell to be
  conservatively rejected as `limit_down`; this is a known model limitation.
- `limit_price_model=recorded`: only dates with stored `limit_status` rows
  (Eastmoney pools, currently the most recent ~14 trading days) are checked
  against actual limit-up/down pool membership. Dates without coverage are
  **UNKNOWN**, never treated as clean: `research` mode allows the order and
  records the caveat; `strict` mode rejects with `limit_status_unknown`.
- `limit_price_model=off` disables limit checks entirely (recorded as off).
- ST status is unknown on SH/BJ (see §7); the theoretical model then uses the
  normal board band and counts the affected orders in the notes.

## 3. Lot sizes and odd lots

Configured by `board_lot_rules` (default `true`), `lot_size` (default 100):

| Board | Buy order quantity | Sell order quantity |
|---|---|---|
| Main / ChiNext | multiples of `lot_size` (100) | multiples of 100; a position closed to zero sells the whole odd-lot remainder in one order |
| STAR | single order ≥ 200 shares, then 1-share increments | 1-share increments; remainder closed in full |
| BSE | single order ≥ 100 shares, then 1-share increments | 1-share increments; remainder closed in full |

With `board_lot_rules=false` all boards use the plain `lot_size` rule. Bonus
shares that produce odd lots are floored for the strategy (fractional shares are
kept only in the gross equal-weight benchmark).

## 4. T+1, short selling, leverage

- T+1 is enforced (`t_plus_one=true`): shares purchased on day *d* are not
  sellable on *d*; shares held at the previous close are sellable from the open
  of *d*. A sell order larger than the sellable quantity is filled up to the
  sellable quantity (`PARTIALLY_FILLED`, reason `t_plus_one`) or rejected.
  Bonus/transfer shares added on the ex-date are sellable that day.
- Long-only, no short selling, no leverage. Cash can never be negative; a hard
  check raises if an order would violate it. Sale proceeds are available for
  same-day buys (A-share cash convention).
- `frozen_cash = 0`: orders fill/reject immediately at the open; there are no
  resting orders or unsettled cash reserves.

## 5. Transaction costs

All costs are configurable; `cost_multiplier` scales commission (rate and
minimum), stamp duty, transfer fee and slippage together for cost-sensitivity
experiments (0x / 1x / 2x) with identical strategy parameters and data version.

### Commission
`round(max(min_commission, notional × commission_rate), 2)` per fill
(default 3 bps, minimum CNY 5; both sides). The statutory ceiling for A-share
brokerage commission has been 0.3% since 2002 with a CNY 5 minimum; the default
3 bps is a modern competitive level, so historical commission is held constant
by design (configurable).

### Stamp duty (sell side only; ETFs exempt)
Historical statutory schedule by trade date (`stamp_duty: historical`):

| Effective date | Sell rate | Both sides |
|---|---:|---:|
| 2023-08-28 | 0.05% | 0% |
| 2008-09-19 | 0.10% | 0% |
| 2007-05-30 | 0.10% | 0.10% |
| earlier (simplified) | 0.10% | 0.10% |

The default 2016+ window uses 0.10% until 2023-08-27 and 0.05% from
2023-08-28. `stamp_duty: fixed` uses `stamp_duty_rate`; `off` disables.

### Transfer fee (过户费, both sides, simplified same schedule for both exchanges)
Historical statutory schedule by trade date (`transfer_fee: historical`):

| Effective date | Rate (both sides) |
|---|---:|
| 2022-04-29 | 0.001% |
| 2015-08-01 | 0.002% |
| earlier (simplified) | 0.006% |

`transfer_fee: fixed` uses `transfer_fee_rate`; `off` disables.

### Slippage (adverse)
- `bps` (default): buy `open × (1 + slippage_bps/10⁴)`, sell
  `open × (1 − slippage_bps/10⁴)`.
- `fixed`: buy `open + slippage_fixed`, sell `max(1e-6, open − slippage_fixed)`.
- `off`: execution at the open price.

`slippage_cost = shares × |exec_price − open_price|` is reported separately in
trades and daily rows. Commission, stamp duty and transfer fee are rounded to
CNY cents.

### Conservative fill models
- `fill_model=open_full` (default): rule-passing orders fill in full at the open
  (plus slippage). Partial fills arise only from cash constraints or T+1.
- `fill_model=prev_volume_cap`: each order is capped at
  `floor(max_participation × prior_trading_day_volume)` shares (prior-day volume
  is known before today's open). Excess quantity is a partial fill with reason
  `liquidity`; a cap below the minimum board lot rejects with `liquidity`.
  **Same-day volume is never used** to size or block the open order. The prior
  day volume is seeded from warm-up bars.

## 6. Corporate actions

- Entitlement uses holdings at the previous close (record-date holdings).
- Cash dividend: `gross = shares × cash_per_share`,
  `tax = gross × dividend_tax_rate` (default 0; a single rate is used — the
  progressive holding-period dividend tax of 20%/10%/0% is not modelled and is a
  documented approximation), `net = gross − tax`. When `pay_date` is known and
  later than the ex-date the net amount is held in `dividends_receivable` and
  becomes spendable on/after `pay_date`; when `pay_date` is missing (most rows)
  net cash is credited on the ex-date (documented approximation).
- Bonus/transfer shares: `new_shares = floor(shares × (1 + bonus + transfer))`
  for the strategy; ex-date; no cash tax on share dividends.
- Real ex-dates are used when present in `stock_dividends`/`adj_factors`.
  Record and pay dates use the real values where available; pay dates are mostly
  missing in the warehouse and the ex-date approximation is flagged
  (`pay_date_assumed`) in `corporate_actions.parquet`.
- Reconciliation against `adj_factors` (see `PHASE2_DESIGN.md` §4.6): missing or
  inconsistent `stock_dividends` rows are converted to a value-preserving derived
  event `transfer = factor_ratio − 1` (`source=adj_factors_ratio`, `derived=true`);
  share rows without a factor change are ignored for factor-covered symbols.
- Raw prices are used for execution and valuation; `adj_close` is only for
  factors/signals. Dividends and adjusted returns are never double counted.

## 7. Historical status: tri-state (TRUE / FALSE / UNKNOWN)

`universe/statuses.py` implements the unified tri-state interface:

- **Missing status rows mean UNKNOWN, never FALSE/clean.** Current snapshots
  (today's ST list, current suspension, current limit pools) are never
  back-filled into history.
- **ST**: recorded intervals are authoritative TRUE. Shenzhen has a documented
  historical short-name-change proxy (643 symbols in the current warehouse);
  Shanghai/Beijing historical ST status is unavailable from AKShare 1.20.94 and
  is a recorded data gap. For SZ symbols outside recorded intervals the status
  is FALSE; for SH/BJ it is UNKNOWN. Unknown ST status is not treated as clean:
  `exclude_st` in `research` mode keeps UNKNOWN-ST names and reports the caveat;
  `strict` mode excludes them (which effectively restricts the universe to
  SZ-covered symbols, with a warning).
- **Limit status**: only the covered dates (recent 14 trading days) have
  TRUE/FALSE; all other dates are UNKNOWN.
- **Suspension**: recorded intervals are TRUE with the boundary rule
  `suspend_start <= date < resume_date` (the resume day is **not** suspended).
  Absence is UNKNOWN because the suspension dataset is a recent snapshot, not a
  complete history. A missing bar or zero-volume bar blocks trading that day
  and carries the last close for valuation; it is treated as non-tradable
  rather than proven suspension.
- Theoretical price-limit prices are derived (previous close / ex-rights
  reference, board band, detected ST status) and are explicitly separated from
  recorded pool membership and from whether an order can actually fill. Every
  derived datum carries its rule/source in notes and `data_quality.json`.

## 8. Delisting and long suspension

- No new purchases on or after a symbol's `delist_date`; bars after
  `delist_date` are excluded.
- `delisted_policy=settle_last_close` (default): at the close of the first
  trading day on/after `delist_date`, a held position is settled at the last
  valid close (today's close if a bar exists) × (1 − `delisted_haircut`), net
  proceeds go to cash, realized P&L is booked, the position is removed and the
  exit is logged as `delisted_settlement`. Default haircut 0% = liquidate at the
  last available close; stress tests at 50% and 100% (`zero_write_off`).
- `haircut` / `frozen_last_close`: legacy mark-only policies — position is kept
  forever, marked at last close × (1 − haircut) or last close.
- Long suspension without delisting: carried at last valid close; optional
  `stale_valuation_days` N + `stale_haircut` applies the haircut after N
  consecutive missing trading days and restores the mark on resumption.

## 9. Benchmarks

- Index benchmark (`benchmark_index`, e.g. 000905): buy-and-hold of the
  **price index** from the first window open; gross of costs; **excluding
  dividends** — it is not a total-return index. Missing days carry the last
  close. The report states this difference explicitly.
- Equal-weight universe benchmark: gross, fractional shares, same eligible
  universe/rebalance schedule/corporate actions/pay-date handling/delisting
  policy.

## 10. Data gaps affecting trading rules (see `PHASE1_5_RESULTS.md`, `DATA_COVERAGE.md`)

- Historical suspensions incomplete (14 recent snapshot rows).
- Historical limit-up/down pools only ~14 recent trading days.
- SH/BJ historical ST unavailable; SZ proxy is name-change based.
- Delistings cover SSE+SZSE only (no BSE endpoint); 83 old delisted symbols have
  no bars since 2015.
- `stock_dividends` misses some 送转 events and contains some non-adjusting
  restructuring share rows; reconciled against adj-factors in the engine and
  reported by `quantlab data audit`.
- Actual dividend pay dates are missing for most events.
- `adj_factors` missing for one stock-bar symbol (689009, recorded gap).
