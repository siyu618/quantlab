# Phase 3.3 Design — Float Market Cap Strategy Validation

**Status:** plan frozen 2026-12-26 before Phase 3.3 experiments (code may be
added/edited while executing the frozen plan; design changes are recorded in §9).
**Research stage:** exploratory (2016–2025 has been viewed repeatedly in
Phase 2/3/3.1/3.2; 2026 bars are already loaded in the warehouse; no interval is
a pristine holdout). **Acceptance criterion:** falsification and explanation,
never higher return or Sharpe. All cells, including losses, are retained.
**Plan config:** `configs/experiments/phase3_3.yaml`.

## 1. Background and goal

Phase 3.2 found, on 2016-01-01..2025-12-31 SH+SZ, 1,000,000 CNY initial
capital, weekly rebalance, close signal → next-open execution, top-30 equal
weight, legacy execution rules:

| ID | Strategy | Cumulative | Annualized | Sharpe | MDD |
|---|---|---:|---:|---:|---:|
| A | Lowest 20-day average amount, 30 names | +318.73% | +16.01% | 0.798 | −46.10% |
| B | Smallest total market cap, 30 names | −27.30% | −3.25% | 0.021 | −75.03% |
| C | Smallest float market cap, 30 names | +756.57% | +24.95% | 0.898 | −48.34% |

B and C differ by ≈784 percentage points cumulative. Phase 3.3 treats this as a
hypothesis to falsify: verify historical float-share data, check PIT/look-ahead,
explain the return difference, attribute C's returns, and judge whether the
factor merits inclusion in a multi-factor portfolio (Phase 3.5).

## 2. Frozen inputs and reproducibility

- Warehouse: `/Users/zhiyutian/quantlab/data`, data version `dv_2718f96460ed`.
- Artifacts: `/Users/zhiyutian/quantlab/artifacts` (git-ignored).
- Base commit at freeze: `44857dbc6e2aa61f2dd50152ccd30a863f00215d`
  (branch `siyu618/phase3-3-float-cap`).
- Base strategy config: identical to `configs/experiments/phase3_2.yaml`
  `base_config` (initial capital 1,000,000; min listing 250 trading days;
  weekly rebalance every 5 days; max weight 10%; cash buffer 1%; commission 3 bp
  min 5 CNY; historical stamp duty/transfer fee; 5 bps adverse slippage; board
  lots; T+1; theoretical limit prices; research universe mode; legacy SZ ST
  exclusion; delisting settled at last close, 0 haircut unless varied).
- Window: 2016-01-01..2025-12-31 (effective first execution 2016-01-04 from the
  2015-12-31 signal), warmup 400 calendar days for Phase 3.2 research panels
  (250 for the frozen engine baseline where applicable).
- Every artifact records `data_version`, `config_hash`, experiment config hash,
  implementation fingerprint and git commit. Result reuse is fingerprint-aware
  (Phase 3.2 `BatchJobRunner`).
- Same code + config + data version → identical metrics/NAV/trades; report
  regeneration is byte-identical.

## 3. Research questions (owner specification, 22 questions)

The final report must answer: (1) exact reproduction of +756.57%; (2) remaining
return after all discovered data fixes; (3) independent validation coverage of
float shares; (4) why total-cap loses while float-cap wins; (5) reliance on low
float ratio; (6) reliance on recent IPOs; (7) reliance on unlock events;
(8) top-20 contributors; (9) return after excluding extreme winners; (10) yearly
returns 2016–2025; (11) 2024 early-year loss; (12) return after ST/delisting
risk exclusion; (13) return at 50 bps one-way slippage; (14) breakeven trading
cost; (15) 10万/30万/50万/100万 performance; (16) monthly/quarterly retention;
(17) beating strict style-matched random controls; (18) independent alpha after
total cap & liquidity controls; (19) drawdown improvement from other factors;
(20) risks that invalidate the backtest; (21) readiness for prospective
simulation; (22) factors worth entering Phase 3.5.

## 4. Data truthfulness audit (P0, Experiment A)

Before interpreting +756.57% as alpha:

1. **Field semantics & units.** Verify empirically what Sina
   `outstanding_share` (`StockService.getAmountBySymbol`, raw unit 万股 ×
   10,000) represents. Do not infer from the field name. Evidence to collect:
   comparisons against cninfo 总股本 / 已流通股份 and known IPO/unlock events;
   A/B/H-share differences; unit checks (shares vs 万股 vs 手).
2. **Daily float shares.** `float_shares_daily` is extracted from stored Sina
   raw bar payloads (no re-fetch). Check `0 < float_shares <= total_shares`,
   `0 < float_market_cap <= market_cap`, no negatives/zeros, step changes,
   10× jumps, ≥90% drops, implausible jumps not matching corporate events.
3. **Independent cross-validation.** Sources independent of Sina:
   - cninfo `share_capital` (official share-change events; effective_date,
     announcement_date, total_shares, float_shares), already in the warehouse;
   - **new live sample**: Tencent daily bars (`ak.stock_zh_a_hist_tx`,
     `turnover`) imply float shares = volume / turnover for a deterministic
     sample of ≥250 SH/SZ symbols across boards, delisted names and listing
     years, multiple dates 2016–2025;
   - AKShare/Eastmoney probes restricted by rate limits → recorded as gap.
   Sample must include strategy C's actual holdings, top-50 winners and
   top-50 losers, lowest-float stocks, and major share-change names.
   Report coverage, independent match rate, absolute/relative error, median,
   P95, P99, outlier symbol list. If independent data cannot be obtained for a
   subset, state the unverified scope and impact — never fabricate.
4. **Turnover cross-check.** `turnover_rate_pct` in `stock_bars` is derived from
   the same Sina `outstanding_share` → **non-independent**; explicitly labelled.
5. **Anomaly list & quality labels.** Record per-symbol quality labels
   `verified` / `estimated` / `unknown` (and `is_estimated` from cninfo/Baidu
   share capital). `free_float_shares` remains unavailable (never substituted).

## 5. PIT consistency & look-ahead checks (P0, Experiment B)

Distinguish `effective_date`, `announcement_date`, `available_date`,
`trade_date`, `retrieved_at`. Current Phase 3.2 rule: cninfo
`available_date = max(effective_date, announcement_date)`; Sina daily float
shares use `effective_date = available_date = trade date` (provider-reported
change date). Tests:

- **Delayed-information variants** on strategy C (and B): delay float share
  availability by 0, 1, 5, 20 trading days; compare metrics/holdings.
- **Future-function perturbation**: truncate future bars; perturb future share
  changes, future delistings, future dividends, future unlock events, future ST
  — past factor values, universe, selections and fills must be unchanged.
- **Specific hazards**: delisting dates used before they occur; historical ST
  backfilled from current names; current total/float shares overwriting
  history; adjusted prices used for market cap (must use raw close).
- Any defect: fix, add regression test, rerun affected experiments, preserve
  original reproduction.

## 6. Experiment matrix

| Exp | Name | Design | Key artifacts |
|---|---|---|---|
| 0 | Exact reproduction | A/B/C frozen configs → compare with Phase 3.2 artifacts & expected values; record hashes; if data fixed, keep pre/post | `exp0_reproduction.json` |
| 1 | B vs C divergence attribution | Per rebalance: universe size, selections, overlap/Jaccard, avg/median total & float cap, float ratio, price, amount, turnover, listing age, ST/suspension, future delisting, industry/exchange/board; subset P&L (common all, only A/B/C, A&B, A&C, B&C) | `exp1_*.json/parquet` |
| 2 | Float ratio research | New factors `float_ratio`, `restricted_ratio`; 4 ratio strategies (low/high 30, low/high 10%) + float cap + total cap; double sorts: total cap×ratio, float cap×ratio, ratio×age, ratio×amount, ratio×turnover, ratio×volatility, 5×5 & 10×10; IC/Rank IC/ICIR/group returns/annual/Sharpe/MDD/turnover/coverage | `exp2/*` |
| 3 | IPO age effect | Listing age from trading calendar; filters 60/120/250/500/750/1000/1250/2500; age buckets 0–1,1–2,2–3,3–5,5–10,10+ years; per bucket float cap / total cap / low amount / same-age random; contribution, holding share, risk contribution, share changes, unlocks, turnover, liquidity | `exp3/*` |
| 4 | Unlock & share changes | Probe public unlock interfaces (AKShare/Eastmoney) for PIT history; if unavailable, post-hoc event study on historical float-share change events (never used for selection). Windows −60/−20/−5/0/+5/+20/+60 td: CAR, excess vs EW, volume, volatility, turnover, liquidity; classify reasons (unlock, placement, split/bonus, equity incentive, buyback, other); test whether C profits occur before float expansion | `exp4/*` |
| 5 | Return concentration | C: all holdings/trades; distinct/win/loss symbols, per-symbol net P&L, trades, holding time, max win/loss, historical ST, share changes, industry/board; top100 profit & top100 loss detail (code, name, first buy, last sell, buy/sell amount, dividends, costs, net P&L, contribution %); Top1/5/10/20/50/100 & HHI; post-hoc exclusion fixed & rerun (flagged future-info) | `exp5_*` |
| 6 | Yearly & extreme market | Yearly table (start/end assets, return, MDD, vol, Sharpe, CSI500/1000/2000/EW, excess, turnover, count, costs, median float cap/ratio); phases 2016–18, 19–20, 21–23, 2024, 2025; 2024-01-02..02-07 daily NAV/P&L/holdings/declines/limit-downs/unfilled orders/suspensions/cash/fill rate/exit time; stress: forced no-sell 3/5/10 days, liquidity −50%/−80%, slippage ×2/×5 (clearly separated from observed history) | `exp6_*` |
| 7 | ST, delisting & risk filters | C baseline controls A–N (original; exclude known ST; exclude ST unknown; exclude recent 20d missing; exclude recent resume; price<2; price<5; exclude worst 5% 20d losers; exclude top 5% vol; min listing 500; 750; exclude 60d share anomaly; exclude unreliable share source; only independently validated symbols); delisting haircut 0/25/50/75/100%; one-at-a-time first; M/N labelled data-quality sensitivity | `exp7_*` |
| 8 | Real trading costs | Reuse Phase 3.2 execution models on C: slippage 0/5/10/20/30/50/80/100/150/200 bps; ADV20 participation 0.1/0.5/1/2/5/10%; sqrt impact stress; conservative open; delay 1/2; split 2/3/5; breakeven, sensitivity, unfilled loss, delay loss, impact cost, turnover, cash utilization; check future-volume use, auction capacity, limit-open buys/limit-down sells, unfilled carry, capital double-count, exit price availability | `exp8_*` |
| 9 | Capital scale | Initial capital 5万,10万,20万,30万,50万,100万,200万,500万,1000万 + institutional 3000万,5000万,1亿,5亿 × positions 5/10/20/30/50/100; min commission, lots, insufficient cash, concentration, actual holdings, fill, cash utilization, turnover, impact, MDD; 2D heatmap; explain cash idle at small capital | `exp9_*` |
| 10 | Rebalance frequency & buffers | Frequencies daily/weekly/biweekly/monthly/quarterly/semiannual/annual × positions 10/20/30/50/100/200/300; offset dates (weekly weekdays, monthly first/middle/last, quarterly starting months); buffer exit rank 2×; min hold 20/60d; turnover caps 10%/25%; full matrix, no cherry-picking | `exp10_*` |
| 11 | Neutralisation & independent alpha | Primary `log_float_market_cap`; variants raw, total-cap, industry, listing-age, price, liquidity, volatility, total-cap+industry, total-cap+industry+age, total-cap+industry+price+vol+amount; OLS/rank-OLS/Huber, Fama-MacBeth, HAC, block bootstrap; IC/Rank IC/ICIR/significance/group returns/monotonicity/tail/residual portfolios; rank/condition/VIF/extreme/missing checks; note `log(float cap)=log(total cap)+log(float ratio)` algebraic relation — never drop collinear regressors and interpret coefficients | `exp11/*` |
| 12 | Matched random controls | C vs ≥100 seeds each: full market, total cap, float cap, industry, listing age, price, volatility, liquidity, total cap+industry, total cap+age, total cap+industry+liquidity; upgrade to 20/100-quantile, nearest-neighbour, max matching distance, covariate SMD balance, matching failure rate; no common support flagged; cumulative/annual excess, percentile, Sharpe/MDD percentile, finite-sample p | `exp12_*` |
| 13 | Multi-factor preliminary | A pure float cap; B +low vol; C +low amount; D +moderate reversal; E +extreme risk filter; F +low vol+risk filter; G equal-rank(float cap, amount, vol); H within smallest 200 float cap select 30 lowest vol; I within smallest 200 float cap exclude extreme 20d movers, equal-weight 30; compare return/MDD/Sharpe/year stability/turnover/costs/style exposure/correlations; no large search; best historical portfolio is not declared final | `exp13_*` |
| 14 | Prospective simulation | Improve Phase 3.2 shadow portfolio: distinction historical replay / historical simulated prediction / true prospective; generated_at < execution_time and all inputs known before generated_at; frozen observation portfolios: low amount 30, float cap 30/50/100, style-matched random benchmark, EW benchmark; write-once immutable records; no broker, no external scheduler | `exp14_*` / shadow ledger |

## 7. Cost, trading and statistical rules

- Reuse Phase 3.2 engine/trading/cost rules unchanged (`docs/TRADING_RULES.md`,
  `docs/BACKTEST_ENGINE.md`). No future volume: ADV20 strictly uses trailing
  bars before the open; missing days count as zero turnover. Conservative open
  uses prior-day volume cap, blocks buys at theoretical limit-up and sells at
  limit-down; unfilled residuals tracked; capital cannot be double-spent.
  Market-impact and capacity results are stress-test assumptions, not realized
  capacity.
- Overlap-aware inference: HAC Newey-West, non-overlapping t, block bootstrap;
  multiple-testing awareness across factor variants (BH-FDR where applicable);
  purge/embargo for any split; DSR where relevant.
- All 2016–2025 results are exploratory; no re-labelling as out-of-sample.
- Report conclusions classified as: verified fact / data-supported hypothesis /
  unverified hypothesis / unidentifiable conclusion.

## 8. Deliverables

Docs: `PHASE3_3_DESIGN.md`, `PHASE3_3_PROGRESS.md`, `PHASE3_3_RESULTS.md`,
`PHASE3_3_REVIEW.md`, `FLOAT_MARKET_CAP_RESEARCH.md`, `FLOAT_SHARES_DATA_AUDIT.md`,
`FLOAT_RATIO_RESEARCH.md`, `IPO_AGE_RESEARCH.md`, `UNLOCK_EVENT_RESEARCH.md`,
`FLOAT_CAP_EXECUTION_REALISM.md`, `FLOAT_CAP_ATTRIBUTION.md`,
`MULTIFACTOR_PRELIMINARY.md`; updates to README/AGENTS/CLAUDE/DATA_COVERAGE/
PERFORMANCE/FORWARD_VALIDATION and skills.
Code: `experiments/phase33.py`, `experiments/float_cap_research.py`,
`experiments/float_shares_audit.py`, `report/phase33_html.py`,
`scripts/run_phase3_3.py`, CLI `phase33`, new factors, tests.
Report: Chinese interactive HTML "A股最小流通市值效应与策略真实性研究 2016—2025"
with 30 required sections + standalone Chinese Markdown summary; inspected in
headless Chrome. Independent review: fresh-context read-only reviewer plus
independent reference recalculation on ≥100 rebalance dates of C.

## 9. Change log (post-freeze additions)

Frozen plan was not altered; the following implementation/audit amendments were
made during execution and are recorded here for transparency:

1. **P0 finding added (not a prior hypothesis):** 2016+ delisted SH/SZ symbols
   (253) have zero float-share rows in the warehouse (daily + cninfo) while
   having bars and Baidu-implied total shares. Exp1 extended with
   `exp1_delisted_gap.json`: per-strategy delisted P&L split, common
   float-covered universe reruns of A/B/C, and a lower-bound analysis of
   invisible delisted names whose total cap ≤ C's 30th selected float cap.
   No synthetic float shares were fabricated.
2. **Audit extensions:** explicit `delisted_coverage_gap` block; validation
   sample now includes 40 delisted symbols from `delistings`; quality labels
   include 341 delisted symbols as `unknown`; truncated-run comparison excludes
   the unfillable cutoff-day signal (30 rows) and records the last compared
   signal date.
3. **Bug fixes (before final artifacts):**
   - `BatchContext` / `runner` factor-analysis paths now pass PIT share
     reference for `float_ratio`, `restricted_ratio`, `share_change_60d`
     (exp2 A–D previously ran with empty factor panel); exp2 rerun.
   - exp11 Fama-MacBeth mask (`ok5`) fix; exp11 rerun.
   - exp4 pre/post event-window distance classification + excess-CAR
     aggregation fix; exp4 rerun.
   - exp3 age-bucket 0–250 enforced `min_listing_days_effective=10` because
     the theoretical limit model skips limit checks for listing_days <10
     (first run produced +655,431,296%; fixed to +53.0%); 0–9 day window
     recorded as a rule gap; exp3 rerun.
   - heterogeneous record Parquet writes (`infer_schema_length=None`), exp4
     date-filter parentheses, exp7 duplicate baseline A removal and legacy
     record filtering; rerun.
4. **Report additions:** core-conclusions section at top; delisted-gap section
   in §4; float-ratio holdings distribution in §5; Q&A answers updated to be
   data-driven; 22-question appendix.
5. **Independent verification:** `scripts/verify_phase33_reference.py` added
   (511 rebalance dates; exact Top30/fills/NAV; no core-module imports).
6. **Shadow ledger:** exp14 write-once Phase 3.3 ledger with provenance
   classes; 0 true prospective records because warehouse latest bar is
   2026-12-23 and generation is 2026-12-26 (after the 2026-12-24 open).
7. **Exp7 data-quality controls M/N** applied the same verified/reliable set
   (4,835 symbols after the review fix requiring both cninfo thresholds);
   documented as data-quality sensitivity, not a tradable strategy.
8. **Exp12 matching:** nearest-neighbour (max distance 0.25) and bucket
   (20/100 quantiles) methods for 4 variants + nearest for all 11 variants,
   100 seeds each; matching failure rate and SMD reported.
9. **No pristine holdout / no parameter tuning:** all 2016–2025 results remain
   exploratory; all pre-declared grids retained including losses.
10. **Batch matched_random target-factor fix (review P1):** `BatchContext`
    omitted `match_target_factor` (e.g. `float_market_cap`) from requested
    factor panels, leaving exp12 liquidity/price/volatility variants with empty
    targets; `batch.py` now uses `config_factor_names()` (batch/single-run
    parity), unit tests added, exp12 fully rerun (1,900 runs).
11. **Audit verified-label logic (review P2):** `verified` now requires BOTH
    cninfo thresholds (≥10 weekly observations AND ≥90% within 10% AND ≥80%
    within 1%) or Tencent (≥5 obs AND ≥80% within 5%); symbol counts became
    verified 4,835 / unknown 730; audit and exp7 rerun (exp7 M/N +754.2%).
12. **Exp1 common universe scope (review P1):** restricted to SH/SZ
    `stock_list` symbols plus delistings; rerun.
13. **Exp11 Fama-MacBeth once per day (review P1):** earlier code appended each
    daily cross-sectional FM regression inside the 10-variant loop (10×/day),
    inflating HAC t by ~√10; fixed to once per day (2,430 dates), day-scoped
    forward-return masks fixed after the move (`UnboundLocalError` regression),
    residual distribution split by method (OLS/Huber levels vs Rank-OLS ranks,
    never pooled); exp11 rerun.
14. **Sidecar/cache validation (review P1):** `run_full_artifact` sidecar key
    now includes an override-panel hash; `_run_tasks` validates config/override
    hashes for existing run_ids; unit tests added.
15. **Exp12 max matching distance (review P1):** engine accumulated
    `distance_max` by summing per-rebalance maxima (values up to 69 instead of
    ≤0.25); fixed to max with regression test
    `test_matched_random_nearest_distance_max_is_max_not_sum`; summary also
    reports first-variable bucket fallback rate; all groups rerun under final
    clean fingerprint.
16. **Report/Q&A updates:** hero/executive summary/Q17–Q18/section 24 reflect
    exp12 matching quality (SMD balance, deterministic nearest matching,
    fallback rates, full_market P0 caveat) and post-fix exp11 statistics.
