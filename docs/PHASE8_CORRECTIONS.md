# Phase 8 Corrections — Read-only Audit (2026-12-31)

**Scope:** Part A (missing `adj_factor` for `000688`, `000833`, `600909`, `603100`) and
Part B (audit of all 210 orders/fills of 2026-12-30) plus P0 daily-observation status.

**Read-only declaration:** production data (`$HOME/quantlab/data`) and artifacts
(`$HOME/quantlab/artifacts`) were only read. All SQLite connections used
`file:<path>?mode=ro` with `uri=True`; Parquet files were read with `polars.read_parquet` /
`scan_parquet`. No `quantlab data sync`, no network call, no SQLite write, no commit was
executed. Only this file (`docs/PHASE8_CORRECTIONS.md`) was created. Audit wall clock:
`2026-12-31 09:18:56 CST (+0800)` (`date "+%Y-%m-%d %H:%M:%S %Z (%z)"`).

**Relevant data versions**
- `dv_7ff58f36fff3` — created `2026-12-30T23:53:50Z` (pre-incremental-update, readiness
  assessed in step 2).
- `dv_5d0a2d11d41b` — created `2026-12-30T23:54:28Z` (after step 3 update; used by the
  2026-12-30 paper pipeline, ledger trade events and the 2026-12-30 daily observation).
- `dv_70baf4ef4ea4` — legacy frozen predictions for signal 2026-12-29 (paper_predictions).
- `dv_78cf1f31192d` — 2026-12-29 daily run / data_completeness snapshot.

---

## Commands / method used (read-only)

```bash
# files / reports
cat "$HOME/quantlab/artifacts/paper/data_completeness.json"
cat "$HOME/quantlab/artifacts/paper/runs/automation_2026-12-30.json"
cat "$HOME/quantlab/artifacts/paper/reports/daily/2026-12-30_FORWARD_PAPER.md"
cat "$HOME/quantlab/artifacts/paper/updates/update_audit_2026-12-30_20261230T235428Z.json"

# standardized parquet + production SQLite (all SQLite opened mode=ro)
uv run python - <<'PY'
import polars as pl, sqlite3
# polars:
#   pl.read_parquet("$HOME/quantlab/data/standardized/{adj_factors,stock_dividends,stock_bars}/symbol=<SYM>.parquet")
#   pl.scan_parquet("$HOME/quantlab/data/standardized/{adj_factors,stock_dividends,stock_bars,limit_status}/*.parquet")
# sqlite:
con = sqlite3.connect("file:$HOME/quantlab/artifacts/paper/paper.sqlite?mode=ro", uri=True)
con.execute("SELECT * FROM accounts/positions/orders/trades/ledger/nav_history/run_steps/protocols/paper_predictions")
con = sqlite3.connect("file:$HOME/quantlab/artifacts/paper/daily_observation/daily.sqlite?mode=ro", uri=True)
con = sqlite3.connect("file:$HOME/quantlab/artifacts/forward/forward.sqlite?mode=ro", uri=True)
con = sqlite3.connect("file:$HOME/quantlab/data/meta.sqlite?mode=ro", uri=True)
PY
```

Key SQL used: `SELECT * FROM run_steps WHERE run_id='day_forward_paper_20261230' ORDER BY step_no`;
`SELECT event_type,COUNT(*) FROM ledger GROUP BY event_type`;
`SELECT ... FROM orders JOIN trades` (linkage/fee/price checks);
`SELECT * FROM positions`, `SELECT * FROM nav_history`, `SELECT * FROM paper_predictions`;
`SELECT * FROM task_checkpoints WHERE dataset='adj_factors' AND partition_key='symbol=<SYM>'`;
`SELECT params_json,summary_json FROM runs WHERE run_id='sync_20261230T235417Z_7ccf98'`.

---

## Part A — Missing `adj_factor` for 000688, 000833, 600909, 603100

### A1. Observed facts (warehouse, `$HOME/quantlab/data/standardized`)

| Symbol | adj_factors rows | latest adj `effective_date` | latest `hfq_factor` | adj file mtime (UTC) | stock_bars latest date | 12-30 open / high / low / close | 12-29 prev close | 12-30 ex-date cash/share | record date | plan |
|---|---:|---|---:|---|---|---|---|---:|---|---|
| 000688 | 14 | 2026-04-24 | 5.0539173146197 | 2026-12-24T06:56:10Z | 2026-12-30 | 18.15 / 19.70 / 18.00 / 19.70 | 18.42 | 0.52 | 2026-12-29 | 实施 |
| 000833 | 21 | 2026-05-29 | 2.1023608187176 | 2026-12-24T06:56:50Z | 2026-12-30 | 14.50 / 15.17 / 14.50 / 14.84 | 14.68 | 0.10 | 2026-12-29 | 实施 |
| 600909 | 14 | 2026-07-14 | 1.2971137626556 | 2026-12-24T07:16:35Z | 2026-12-30 | 6.44 / 6.54 / 6.40 / 6.49 | 6.56 | 0.10 | 2026-12-29 | 实施 |
| 603100 | 16 | 2026-05-25 | 1.6550528906877 | 2026-12-24T07:18:51Z | 2026-12-30 | 19.20 / 19.48 / 19.12 / 19.35 | 19.55 | 0.30 | 2026-12-29 | 实施 |

- Global `adj_factors` max `effective_date` = **2026-12-24**; **0** symbols have an
  `adj_factors.effective_date == 2026-12-30`.
- Global `stock_dividends` max `ex_date` = **2026-12-30**; exactly **4** symbols have an
  ex-date 2026-12-30 event: `000688` (0.52), `000833` (0.10), `600909` (0.10), `603100` (0.30).
  All are `plan_progress='实施'`, `bonus_shares_per_share=0`, `transfer_shares_per_share=0`.
- `stock_dividends` partitions for these symbols were written 2026-12-24 (already contained
  the 12-30 ex-date event); `stock_bars` were updated through 2026-12-30 (2026-12-30 file
  mtimes 10:16Z–23:50Z); `adj_factors` partitions have not been written since 2026-12-24
  (`dataset_files.run_id = sync_20261224T065433Z_59b38e`).
- `data_completeness.json` (checked 2026-12-29T11:47:35Z, `dv_78cf1f31192d`) reports
  `adj_factors.latest_date=2026-12-24`, last file mtime `2026-12-24T08:19:29Z`; it has **no**
  `corporate_actions` section (it lists per-dataset entries only).
- `dv_7ff58f36fff3` and `dv_5d0a2d11d41b` manifests have **identical sha256** for the four
  `adj_factors` partitions and for `stock_bars`/`stock_dividends` (e.g. 000688 adj sha256
  `232f30ad47ba4350a87935f913a23364d54d34e14869d65b0e451288f4a16aab`, max_date 2026-04-24).

### A2. Root cause

1. **Warehouse `adj_factors` is stale**: the source snapshot has not been refreshed since
   2026-12-24; the four 2026-12-30 cash-dividend events have `stock_dividends` rows but no
   matching 2026-12-30 `adj_factors` row (no fabricated factor was inserted).
2. **Why the 2026-12-30 update did not refresh them**: step 3 `Incremental Update` ran
   `corporate_actions` as `datasets=["adj_factors","stock_dividends"]` with
   `refresh_factors=true`, `resume=true`, `full=false`, `start=2015-01-01`, `end=2026-12-30`
   (`meta.sqlite` run `sync_20261230T235417Z_7ccf98`). The factor planning path generates the
   same task signature for `{"symbol": sym}`; the existing 2026-12-24 checkpoints for the
   four symbols have signatures `76dd6e46815dd306` (000688), `edacc5db7b3b0191` (000833),
   `c61f878a94459e1c` (600909), `d6d072b078354a7b` (603100) — identical to the refresh-path
   signatures. `_execute_task` skips any `status='done'` checkpoint when `resume=true`, so
   the run finished `succeeded` with only **`counts={"skipped_resume": 11850}`** and
   `tasks_total=11850`; no fetch happened. This is a resume/refresh interaction gap
   (`refresh_factors` does not alter the signature or bypass done checkpoints).
3. **Readiness correctly detected it**: step 2 and step 3 outputs
   (`artifacts/paper/paper.sqlite`, `run_steps` for `day_forward_paper_20261230`) report
   `corporate_actions: readiness_status=PARTIAL`, `expected_symbols=4`, `received_symbols=0`,
   `coverage_ratio=0.0`, `missing_symbols=[000688,000833,600909,603100]`, reason
   `ex-date 2026-12-30 dividend symbols missing adj_factor: ['000688', '000833', '600909', '603100']`.
   Step 3 warning: `corporate_actions readiness=PARTIAL (missing adj factors understate value; core trading proceeds)`.
   Step 4 Data Quality Audit has the same warning (2 issues: 4 isolated non-trading symbols +
   corporate_actions PARTIAL). The same PARTIAL appears in
   `artifacts/logs/operations.jsonl` step 2 lines and in
   `artifacts/paper/reports/dashboard_forward_paper.html`. Daily report
   `reports/daily/2026-12-30_FORWARD_PAPER.{md,json}` does not mention corporate_actions
   and labels data freshness `fresh` (it covers stock_bars/index_bars only).

### A3. Are current 2026-12-30 positions/accounts affected?

**No.** Queried read-only in `$HOME/quantlab/artifacts/paper/paper.sqlite`:
- `positions`: **0** rows for these four symbols.
- `orders`: **0** rows; `trades`: **0** rows; `ledger`: **0** rows for these symbols.
- Step 5 (`Corporate Actions`, run `day_forward_paper_20261230`) output:
  `corporate_actions_applied=[]` for all 7 PAPER accounts (P001–P007). All accounts have
  `inception_date=2026-12-30`; `INITIAL_CAPITAL` ledger events are the only pre-trade cash
  events (effective `2026-12-29T11:47:44Z`) and positions were zero at the 2026-12-29 close.
  Shares purchased at the 2026-12-30 open are not entitled to the 2026-12-30 dividend;
  in any case none of these four symbols was ordered/traded.
- The legacy 2026-12-29 frozen predictions put these symbols only in `theoretical_ew_market`
  (benchmark observation, 5,024 targets), not in any tradable Top30; the 210 actual orders
  do not contain them.

### A4. Did factor computation / daily observation use them?

**Yes — eligible and scored, with stale adjustment on 2026-12-30.**
- `artifacts/paper/daily_observation/` 2026-12-30 cross sections (`data_version
  dv_5d0a2d11d41b`, 5,028 eligible symbols) contain all four symbols in `scores` for all 9
  strategies (`n_scores`: theoretical_ew 5565, csi500 5565, random 5565, low_amount 5192,
  min_float_market_cap 5216, low_volatility 5191, ivol_proxy 5188, max_lottery_low 5188,
  reversal20 5211); all four are `eligible_symbols`.
- They are **targets only** in `theoretical_ew_market` (all 5,028, weight 0.000198886 each);
  not in any Top30 target list. Their presence still affects full-cross-section Rank IC,
  volatility/ivol/max-lottery/reversal rolling windows, and the equal-weight benchmark.
- Mechanism: research panel uses `portfolio/data.py::prepare_bars`; because these symbols
  have `adj_factors` partitions, `join_asof(backward)` applies the last factor whose
  `effective_date <= date` (stale pre-2026-12-30 factor). The dividend-derived fallback is
  only used for symbols with no `adj_factors` table, so it does not apply here. Thus
  `adj_close` on 2026-12-30 = raw close × stale factor; the ex-dividend price drop is not
  removed from `daily_return` / `close`-based factors.
- Illustrative magnitude (derived only from historical event ratio `prev_close/(prev_close-cash)`,
  **not stored/fabricated**; historical Sina factor jumps match this ratio exactly):
  raw close return vs dividend-adjusted total-return approximation on 2026-12-30:
  000688 `+6.95%` vs `+10.06%` (≈ +2.91 to +3.11 pp understated);
  000833 `+1.09%` vs `+1.78%` (≈ +0.69 pp);
  600909 `-1.07%` vs `+0.46%` (≈ +1.53 pp);
  603100 `-1.02%` vs `+0.52%` (≈ +1.54 pp).
  Impact continues for rolling 20/21-day windows while 2026-12-30 remains in the window.
- 2026-12-29 legacy signals are not affected by the 2026-12-30 effective date (PIT as-of
  12-29 correctly excludes a 12-30 event); the exposure is to computations dated ≥ 2026-12-30.

### A5. Legal repair via existing sync (NOT executed; do not run against production in this audit)

```bash
# global options precede subcommand; no --resume (or a distinct/cleared checkpoint) so done tasks are refetched
uv run quantlab --data-dir "$HOME/quantlab/data" data sync \
  --datasets adj_factors \
  --stock-symbols 000688,000833,600909,603100 \
  --refresh-factors
```

- `--refresh-factors` (or `--full`) makes the planning path schedule fetch tasks; running
  **without `--resume`** executes them (the failed 12-30 automation combined `--resume` with
  done checkpoints and skipped all tasks).
- Provider is `akshare:stock_zh_a_hist_sina:hfq-factor` (`stock_zh_a_hist_sina` with
  `adjust="hfq-factor"`), which returns the full event table; partitions are snapshot-replaced
  atomically and a new `data_version` is produced. After refetch, re-check readiness for
  2026-12-30: `corporate_actions` should become READY only if each of the four symbols has an
  `adj_factors` row with `effective_date=2026-12-30`. If the source still lacks a row, record
  a gap explicitly; never fabricate an adj factor.
- Already-frozen `daily_observation` 2026-12-30 cross-sections are write-once/immutable; a
  repair changes future data_version/factor values and should be documented as a correction,
  not achieved by overwriting frozen files. No upstream network probe was performed in this
  audit (not needed to establish the local stale state; local max date and mtimes are
  conclusive).

---

## Part B — Audit of all 210 orders/fills of 2026-12-30

Source: `$HOME/quantlab/artifacts/paper/paper.sqlite` (`mode=ro`), standardized
`stock_bars`, `stock_list`, `stock_dividends`, `suspensions`, `st_status`,
`trading_status_history`, `limit_status`; protocol `paper_continuous_v1__6ba0c2406808`.

### B1. Population and order/fill integrity

- Accounts: 9 total — 7 PAPER (P001–P007) + 2 benchmark (B001/B002).
- Orders: **210**; trades: **210**; every order has exactly one FILLED trade; unique symbols: **180**;
  **30 orders / 30 trades / 30 positions per PAPER account**; all sides **BUY**, `broker_model=THEORETICAL_OPEN`.
- Total quantity **2,054,155** shares; total fill notional **6,841,860.56 CNY**.
- Boards (by orders): main **152**, STAR **26**, ChiNext **32**; no BSE.
- All 210 symbols have a 2026-12-30 `stock_bars` row (0 missing bars); all opens positive.
- Order–trade linkage failures: **0** (requested=filled, remaining=0, average_fill_price=price,
  order.cost=trade.total_cost, trading_date=2026-12-30, target_execution_time=2026-12-30T01:30:00Z,
  prediction strategy/date/symbol match, all symbols in prediction target lists).
- `reference_price` equals 2026-12-29 close for all 210 (0 mismatches); none of the 210
  symbols has an ex-date 2026-12-30 dividend event.

### B2. Per-account trade/cost totals (exact Decimal, CNY)

| Account | Strategy | Orders | Quantity | Fill notional | Commission | Transfer fee | Stamp duty | Slippage cost | total_cost (fees) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| P001 | low_amount_top30 | 30 | 189,308 | 989,703.91 | 296.94 | 9.91 | 0.00 | 494.91 | 306.85 |
| P002 | min_float_market_cap_top30 | 30 | 327,100 | 965,924.19 | 289.77 | 9.66 | 0.00 | 483.29 | 299.43 |
| P003 | low_volatility_top30 | 30 | 178,800 | 984,828.52 | 295.46 | 9.84 | 0.00 | 491.52 | 305.30 |
| P004 | ivol_proxy_top30 | 30 | 166,402 | 991,254.43 | 297.37 | 9.89 | 0.00 | 496.41 | 307.26 |
| P005 | max_lottery_low_top30 | 30 | 187,626 | 980,878.45 | 294.28 | 9.78 | 0.00 | 489.85 | 304.06 |
| P006 | reversal20_negative_control | 30 | 851,009 | 946,043.92 | 283.83 | 9.44 | 0.00 | 480.20 | 293.27 |
| P007 | random_top30_seed20260101 | 30 | 153,910 | 983,227.14 | 294.97 | 9.83 | 0.00 | 492.18 | 304.80 |
| **Total** | — | **210** | **2,054,155** | **6,841,860.56** | **2,052.62** | **68.35** | **0.00** | **3,428.36** | **2,120.97** |

- `impact_cost = 0.00` for all 210. Total economic cost including embedded slippage =
  **5,549.33 CNY** (`total_cost` 2,120.97 + `slippage_cost` 3,428.36). `accounts.total_cost`
  equals the per-account fee total (excludes slippage).
- Fee formulas verified for all 210: commission `round(max(5, notional*0.0003), 2)` —
  observed min **7.91**, max **10.49**, so the CNY 5 minimum was never binding;
  transfer fee historical 0.001% (`notional*0.00001`, round 2) = 68.35; stamp duty 0 on
  buys; `total_cost = commission + stamp + transfer + impact`. 0 fee mismatches.
- Slippage model: BUY fill = `2026-12-30 open * (1 + 0.0005)` rounded to 0.0001 CNY.
  205/210 match exact Decimal half-up; 5/210 differ by 0.0001 CNY (total notional difference
  1.416 CNY) because the broker multiplies by `1.0005` as a binary float before
  `Decimal(str(float)).quantize(ROUND_HALF_UP)` (e.g. 301577 open 37.90 → 37.9189 vs exact
  37.9190). All 210 match the execution code's actual float path; observed
  price/open = 4.35–6.67 bps (avg 5.01 bps; range due to 4-decimal tick rounding on
  low-priced stocks). `slippage_cost` matches `qty*abs(fill-open)` for all 210.

### B3. Price / bar / lot / limit / suspension checks

- **Fill vs day range:** 187/210 fills inside `[low, high]`; **23/210 fills are above the
  day's high** by 0.0001–0.0120 CNY (max 6.67 bps), **none below low**. For 22 of 23 the
  open equals the day's high (adverse 5 bps slippage necessarily exceeds high); 1 case
  `301322` has open 31.29, high 31.30, fill 31.3056. This is a direct consequence of the
  uncapped open×(1+5 bps) model, not a formula mismatch or wrong bar.
- **Board lots:** 0 violations. Main/ChiNext quantities are multiples of 100; STAR
  quantities are ≥ 200 in 1-share increments (e.g. 1930, 3926, 5058, 6887). No BSE trades.
- **Cash constraint:** ledger replay for all 7 PAPER accounts matches every `cash_before`/
  `cash_after` (total cash = available+frozen+unsettled) and final buckets; minimum available
  cash during the full event sequence (including reserve freezes) was P001 5,975.13,
  P002 21,240.35, P003 11,986.21, P004 5,960.80, P005 16,526.53, P006 11,378.80,
  P007 13,794.83 — never negative; frozen/unsettled are 0 at end. All order freezes
  (sum per account ≤ ~994,039) were released before execution (`CASH_RELEASE` 210).
- **T+1 / long-only / leverage:** 0 sells; all positions `total_quantity > 0`,
  `available_quantity=0`, `today_buy_quantity=total_quantity`; no borrowing, cash ≥ 0,
  `cash + market_value = total_equity` for every PAPER account.
- **Recorded price-limit / suspension coverage (limitations):**
  - `limit_status`: 14 files covering **2026-12-04 .. 2026-12-23** (971 rows); **no
    2026-12-30 rows** (56 rows match traded symbols but only on earlier dates). Recorded
    limit-pool membership for 2026-12-30 is **UNKNOWN**.
  - `suspensions`: 14-row best-effort snapshot; no row for any of the 210 symbols covers
    2026-12-30.
  - `trading_status_history`: 13,603 rows (11,492 suspension, 1,226 coverage, 885 st).
    For the 210 traded symbols: 351 rows (281 suspension, 26 st, 44 coverage); rows
    overlapping 2026-12-30 are **44 `coverage` rows only** — no suspension/st event overlaps
    that date.
  - `st_status`: among the 180 unique traded symbols, **5 FALSE** (`000570`, `000776`,
    `000889`, `002333`, `002713`, all SZ), **0 TRUE**, **175 UNKNOWN** (legacy SZSE coverage
    only, 643 symbols total). Therefore the ST price-band narrowing (5% on main board) is
    unverifiable for 175/180 names.
  - Broker theoretical limit model (uses prev close, ex-rights reference, board band
    10%/20%/5%-if-known-ST and listing-days exemption) rejected **0** orders. Closest
    SH-main name to limit-up under a 10% band: `603398` opened 3.36 vs prev close 3.18
    (+5.66%), limit-up 3.50. **Residual limitation:** if `603398` were ST (status UNKNOWN),
    its 5% limit-up would be 3.34 and the open would be at/above limit-up; recorded status
    cannot confirm this.
- **ADV / liquidity caps:** frozen protocol `execution_rules` has no participation/ADV cap,
  and `broker_model=THEORETICAL_OPEN`; `PaperBroker._capacity` returns the full remaining
  quantity. No liquidity cap was applied. Context only: per-fill notional / that day's
  `amount` median **0.065%**, max **4.73%** (`600537`, 128,200 shares in P002 and P006).

### B4. Accounting / PnL reconciliation (7 PAPER accounts)

| Account | Strategy | Cash | Market value | Total equity | NAV | daily_pnl | cumulative_pnl | realized | unrealized | Identity cash+MV=equity | Recon PnL from trades | Diff |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| P001 | low_amount_top30 | 9,989.24 | 979,452.53 | 989,441.77 | 0.989442 | -10,558.23 | -10,558.23 | 0.00 | -10,558.23 | PASS | -10,558.23 | 0.00 |
| P002 | min_float_market_cap_top30 | 33,776.38 | 950,064.16 | 983,840.54 | 0.983841 | -16,159.46 | -16,159.46 | 0.00 | -16,159.46 | PASS | -16,159.46 | 0.00 |
| P003 | low_volatility_top30 | 14,866.18 | 990,745.00 | 1,005,611.18 | 1.005611 | +5,611.18 | +5,611.18 | 0.00 | +5,611.18 | PASS | +5,611.18 | 0.00 |
| P004 | ivol_proxy_top30 | 8,438.31 | 987,345.79 | 995,784.10 | 0.995784 | -4,215.90 | -4,215.90 | 0.00 | -4,215.90 | PASS | -4,215.90 | 0.00 |
| P005 | max_lottery_low_top30 | 18,817.49 | 986,764.10 | 1,005,581.59 | 1.005582 | +5,581.59 | +5,581.59 | 0.00 | +5,581.59 | PASS | +5,581.59 | 0.00 |
| P006 | reversal20_negative_control | 53,662.81 | 941,916.90 | 995,579.71 | 0.995580 | -4,420.29 | -4,420.29 | 0.00 | -4,420.29 | PASS | -4,420.29 | 0.00 |
| P007 | random_top30_seed20260101 | 16,468.06 | 969,458.84 | 985,926.90 | 0.985927 | -14,073.10 | -14,073.10 | 0.00 | -14,073.10 | PASS | -14,073.10 | 0.00 |
| **Total** | — | **156,018.47** | **6,805,747.32** | **6,961,765.79** | — | **-38,234.21** | **-38,234.21** | **0.00** | **-38,234.21** | PASS | **-38,234.21** | **0.00** |

- **Exact reconciliation: sum of daily_pnl across 7 PAPER accounts = -38,234.21 CNY**
  (equals sum of cumulative_pnl, sum of unrealized_pnl, sum of position unrealized PnL, and
  sum of trade-recomputed PnL; each account difference is 0.00).
- Global identity: total cash 156,018.47 + total market value 6,805,747.32 = 6,961,765.79;
  7 × 1,000,000 initial − 6,841,860.56 buy notional − 2,120.97 fees = 156,018.47 cash;
  total PnL = -38,234.21. NAV = total_equity / 1,000,000 rounded 6 dp (all PASS).
- Position checks: 210 positions, 0 failures (last_price = 2026-12-30 close, market_value =
  qty×close, unrealized = market_value − cost_basis, average_cost = cost_basis/qty,
  entry/trade date 2026-12-30, `valuation_status=LIVE_PRICE`, `stale_days=0`,
  `price_as_of=2026-12-30`, `available_quantity=0`, `today_buy_quantity=total_quantity`).
- Ledger: 1,276 events = 9 INITIAL_CAPITAL + 210 each CASH_FREEZE / CASH_RELEASE / BUY /
  COMMISSION / TRANSFER_FEE / SLIPPAGE + 7 MARK_TO_MARKET; no STAMP_DUTY events (no sells).
  All 7 PAPER accounts replay exactly; all cash-chain/bucket checks pass.
- **Benchmark accounts (not in 7-account P&L):** B001/B002 are `BENCHMARK_THEORETICAL`,
  synthetic NAV: 0 positions, `available_cash=0`, `market_value=total_equity=1,000,000`,
  daily/cumulative PnL 0. Their single `INITIAL_CAPITAL` ledger row carries an available-cash
  delta of +1,000,000 while the account's `available_cash` is reset to 0 by the benchmark
  logic (`pipeline.py` note: “theoretical NAV; no cash/position ledger identity applies”).
  This is a documented benchmark exception, not a PAPER account defect.

### B5. Execution timestamp vs actual run time (honest timing statement)

- Target execution time in predictions/orders: `2026-12-30T01:30:00Z` = 2026-12-30 09:30 CST
  (next trading day after signal date 2026-12-29; calendar confirms 12-29, 12-30, 12-31 are
  trading days). `trades.executed_at` is uniformly `2026-12-30T09:30:00+08:00`.
- Actual wall-clock simulation: `daily_runs` run `day_forward_paper_20261230` started
  `2026-12-29T14:27:12Z` (22:27 CST 12-29), retried/blocked on data availability and
  finished `2026-12-30T23:54:59Z`; orders created/submitted `2026-12-30T23:54:35Z`
  and step 7 `Simulate Executions` ran `23:54:35–23:54:46Z` = **2026-12-31 07:54 CST**,
  ~22 h 24 m after the nominal 12-30 open and after the 12-30 close.
- **Price used is the correct next-open price:** every one of the 210 fill prices is derived
  from the standardized 2026-12-30 `open` (not 12-29 close, not 12-31 open); the broker
  reads only the target-day open plus prior close/ex-rights reference, board/listing/ST
  metadata and prior stats. Under `THEORETICAL_OPEN` capacity is unlimited and it does not
  read target-day high/low/close/volume for the fill decision.
- **Honest caveat:** the `executed_at=09:30+08:00` timestamp is a nominal simulated
  timestamp, not a real-time fill. The simulation ran after the bar was already known,
  using the real 12-30 open deterministically; the frozen signal was pre-open (legacy
  predictions frozen 2026-12-29T09:46Z), but the fill record itself is retrospective
  open-price simulation, not real-time execution evidence.

### B6. “All 210 FILLED” = theoretical-open simulation, NOT real-market fillability

The result is a local `THEORETICAL_OPEN` simulation: unlimited size at the public
2026-12-30 opening price with 5 bps adverse slippage and statutory fees. It does **not**
establish real-market fillability. Limitations:
- No opening-auction volume participation constraint and no ADV/liquidity cap (frozen
  `execution_rules` has none; `THEORETICAL_OPEN` fills the entire requested quantity).
- No order-book depth, queue position, partial-fill or auction-imbalance modelling.
- No calibrated market impact (`impact_cost=0.00` for all fills); slippage is a flat 5 bps
  and is not capped by the day's high/low (23 fills even print above the observed day high).
- No real broker/order routing, no real-time execution (run occurred after close; nominal
  timestamps are simulated), no verification that auction prints existed at those sizes.
- Recorded limit/suspension status for 2026-12-30 is not available (`limit_status` ends
  2026-12-23; `suspensions` snapshot has no 12-30 row; `trading_status_history` has only
  coverage rows on 12-30); ST coverage is 5 FALSE / 175 UNKNOWN among the 180 traded symbols,
  so the theoretical limit check relies on an approximation and leaves e.g. 603398
  unverifiable if it were ST.

---

## P0 daily observation status (observed)

- On **2026-12-31 09:14 CST** (files written `2026-12-31T01:14:25Z`), **before the 09:30 CST
  open**, the new daily observation path generated **9 TRUE_PROSPECTIVE observations** for
  **signal_date 2026-12-30** in `$HOME/quantlab/artifacts/paper/daily_observation/`:
  - `daily.sqlite`: table `daily_observations` has 9 rows, all `provenance=TRUE_PROSPECTIVE`,
    `proof_grade=PERSISTENCE_CONFIRMED_V3`, `status=FROZEN`, `data_version=dv_5d0a2d11d41b`,
    `n_eligible=5028`, `signal_date=data_cutoff=2026-12-30`,
    `target_execution_date=2026-12-31`, `target_execution_time=2026-12-31T01:30:00Z`
    (09:30 CST), `source_data_available_at=2026-12-30T07:00:00Z` (15:00 CST),
    `persistence_confirmed_at` `2026-12-31T01:14:24.926259Z` .. `01:14:25.750165Z`
    (~09:14:24–25 CST). `daily_evaluations` has 0 rows.
  - `reports/daily_2026-12-30.json`: `written=9`, `already_identical=0`,
    `n_true_prospective=9`, `n_backfilled=0`, `n_invalid=0`, `n_eligible=5028`,
    `data_version=dv_5d0a2d11d41b`.
  - 9 payloads and 9 content-addressed cross-section files (`payloads/`, `cross_sections/`);
    `n_symbols=30` for the 7 factor strategies + random, `0` for `csi500_index`,
    `5028` for `theoretical_ew_market`.
- Existing 9 legacy frozen predictions in `paper.sqlite.paper_predictions` remain:
  `signal_date=2026-12-29`, `target_execution_date=2026-12-30`,
  `data_version=dv_70baf4ef4ea4`, `mode=FORWARD_PAPER_IMPORTED_READONLY`,
  `source=forward_ledger`, `frozen_at` 2026-12-29T09:46:04–05Z. `forward.sqlite` still has
  18 observations (9 `BACKFILLED` signal 2026-12-28 + 9 `TRUE_PROSPECTIVE` signal
  2026-12-29, `WAITING_FOR_EXIT`); no observation was added by the daily path. (The regular
  2026-12-30 pipeline step 12 wrote `WAITING_FOR_EXIT` evaluation-attempt records at
  2026-12-30T23:54:47Z; that is separate from the daily observation path.)
- Pipeline steps 13 (`Compute New Signals`) and 14 (`Freeze Next-Day Predictions`) remain
  `SKIPPED_NOT_REBALANCE_DAY` for `day_forward_paper_20261230` (reason: 2026-12-30 is not a
  scheduled weekly signal date; first signal 2026-12-29).
- Caveat from Part A: these 9 daily observations legitimately meet the timestamp/provenance
  rules, but their 2026-12-30 full cross-sections were computed with stale `adj_factors` for
  the four ex-dividend symbols (`000688`, `000833`, `600909`, `603100`); the affected scores
  are in the frozen cross-sections and only `theoretical_ew_market` targets those four names.

---

## Not executed / read-only caveats

- No production SQLite was written; no Parquet was modified; no sync/repair command was run;
  no live AKShare/network probe was made; no git commit was created.
- Production DB paths used read-only: `$HOME/quantlab/artifacts/paper/paper.sqlite`
  (sha256 `f98c2f7c136ba545c2125014464c9f5c9cb0ef31a6712958544a5dfaee927c6a`, mtime
  `2026-12-30T23:54:59Z`), `$HOME/quantlab/artifacts/forward/forward.sqlite`
  (sha256 `0f96312770901ad00ebb42e237bd8a17d1677bd10ac8e1779a5724842bb5a700`),
  `$HOME/quantlab/artifacts/paper/daily_observation/daily.sqlite` and
  `$HOME/quantlab/data/meta.sqlite`, all opened with `?mode=ro`.


---

## P1-2 follow-up (independent review): daily observation csi500 / constant-score caveats

Independent review of the 2026-12-30 daily observations found two content caveats (timing, v3
persistence proof, data cutoff, hashes, immutability and MISSED_SIGNAL behaviour were verified
genuine; legacy forward/paper ledgers were untouched):

1. **`csi500_index` observation was contentless and unevaluable.** The frozen 2026-12-30
   payload has `target_symbols=[]`, `target_weights={}` and no `index_symbol`/`index_level`; its
   cross-section scores were 5,565 x `1.0`. The original `evaluate_daily_observations` only
   evaluated stock `target_symbols` and had no index branch, so this observation could never
   leave `PENDING`. **Immutable 2026-12-30 payloads/cross-sections are NOT rewritten.**
   `evaluate_daily_observations` now has an index branch using local standardized `index_bars`
   (signal close, target open, next-day exit open, forward 1/5/10/20d index closes) for both
   existing legacy-shaped payloads (documented limitation: no frozen index level; derived from
   index bars) and future payloads. Future daily observations freeze
   `index_symbol`, `index_level`, `index_level_date`, `index_level_source`,
   `target_kind="index"` and `cross_section_semantics="INDEX_LEVEL_OBSERVATION_NOT_APPLICABLE"`
   with empty stock cross-section.
2. **3/9 cross-sections were constant `1.0` vectors (undisclosed).** `theoretical_ew_market`
   (uniform all-eligible equal weight) and `random_top30_seed20260101` inherited the legacy
   `_factor_matrix` ones placeholder; `csi500_index` likewise. Future daily observations now:
   * `random_top30_seed20260101`: freeze the deterministic seeded permutation position
     (`0..N-1`, lower = first pick) over the full eligible universe, using the same
     `SeedSequence(seed, signal_date)` permutation as target selection; selected members are
     unchanged and `target_scores` use the same position definition. Rank IC becomes evaluable.
   * `theoretical_ew_market`: explicit `THEORETICAL_EW_ALL_ELIGIBLE_UNIFORM` semantics,
     `rank_ic_evaluable=false`; evaluation still computes the next-open/forward returns but
     never fabricates a Rank IC (explicit note `constant_scores_uniform_theoretical_ew_rank_ic_not_applicable`).
   * `csi500_index`: evaluated via `index_bars` as above; Rank IC not applicable.
   * Legacy existing payloads with constant scores are evaluated for returns where possible and
     explicitly flagged (`scores_constant=true`, `rank_ic_evaluable=false`,
     `constant_scores_legacy_random_placeholder_rank_ic_not_evaluable` etc.) without rewriting them.
   * For factor strategies, future cross-section scores now include only eligible symbols (the
     existing 2026-12-30 cross-sections contain all panel symbols as frozen and remain immutable).
