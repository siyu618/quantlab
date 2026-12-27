# Phase 3.3 Results — Float Market Cap Strategy Validation

**Data version**: `dv_2718f96460ed` (warehouse `/Users/zhiyutian/quantlab/data`,
unchanged by Phase 3.3)
**Artifacts**: `/Users/zhiyutian/quantlab/artifacts/experiments/phase3_3/` and
`/Users/zhiyutian/quantlab/artifacts/research/phase3_3/`
**Research stage**: **EXPLORATORY**. 2016–2025 has been viewed across Phase
2/3/3.1/3.2 and 2026 bars are already loaded; no interval is a pristine holdout.
**Base commit**: `44857dbf` (Phase 3.2 final); all Phase 3.3 commits preserve
existing 308+ tests and CLI backward compatibility.
**Implementation fingerprint of final artifacts**: `79e428202ad212e5` (clean);
data/config hashes and per-run fingerprints are recorded in every artifact.
**Authoritative config**: `configs/experiments/phase3_3.yaml` (frozen 2026-12-26).
**Acceptance criterion**: falsification and explanation — NOT higher return or
Sharpe. All cells, including losses, are retained. Nothing here is investment advice.

## 0. Commands & reproducibility

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab phase33 status [--json]
uv run quantlab phase33 run --config configs/experiments/phase3_3.yaml
uv run quantlab phase33 run --groups exp0,audit
uv run quantlab phase33 run --groups exp12 --shards 3 --shard 0   # 1900 runs
uv run quantlab phase33 resume
uv run quantlab phase33 report
uv run python scripts/run_phase3_3_audit.py run
uv run python scripts/verify_phase33_reference.py
uv run ruff check .
uv run pytest -q
```

- Report regeneration from artifacts is deterministic/byte-identical
  (`artifacts/experiments/phase3_3/report.html`, `summary.md`).
- Implementation fingerprint invalidates batch caches on code/config change;
  docs edits do not. Each job record stores `data_version`,
  `implementation_fingerprint`, `config_hash`.
- Original Phase 3.2 artifacts under `artifacts/backtests/p32_exp1_*` were never
  modified; pre-batch-fix exp0 JSON is preserved at
  `artifacts/experiments/phase3_3/preserved/exp0_reproduction_fingerprint_388a.json`.

## 1. Experiment 0 — exact reproduction

| Strategy | Cumulative | Annualized | Sharpe | Max DD | Total costs (CNY) | Turnover | vs Phase 3.2 |
|---|---:|---:|---:|---:|---:|---:|---|
| A lowest 20d avg amount, 30 | +318.73% | +16.01% | 0.798 | −46.10% | 451,562 | 20.35× | diff 0.0 |
| B smallest total market cap, 30 | −27.30% | −3.25% | 0.021 | −75.03% | 160,322 | 12.72× | diff 0.0 |
| C smallest float market cap, 30 | **+756.57%** | **+24.95%** | **0.898** | **−48.34%** | 363,487 | 11.00× | diff 0.0 |

`reference_exact_match=true`, `all_expected_match=true` (tolerance 1e-9 vs
Phase 3.2 reference metrics; expected values match within 5e-3). Final NAV C
8,565,736.11 CNY. Full metrics, input/config hashes and yearly returns in
`exp0_reproduction.json`.

**Independent reference recalculation** (`scripts/verify_phase33_reference.py`;
no imports from quantlab factor/selection/engine/execution modules; reads only
standardized Parquet):
- Weekly schedule: 511 signal/execution pairs exact (2015-12-31 .. 2025-12-26);
- PIT float shares = daily Sina outstanding_share asof date, cninfo fallback on
  `available_date`;
- Eligible universe + factor ranking + Top30: **511/511 dates exact symbol set
  match**, factor value max relative diff **0.0**;
- Trades: 10,875/10,875 exact (exec date = next trading day; raw open match
  10,875/10,875; exec price = open ±5 bps 10,875/10,875; BUY outside Top30 = 0);
- Account replay: 10,875/10,875 trades identical (shares, notional, commission,
  stamp duty, transfer fee), daily NAV max relative diff **4e-16**, final NAV
  diff 2e-9 CNY; cumulative return 756.5736% vs 756.5736%;
- Output: `artifacts/experiments/phase3_3/independent_reference_check.json`,
  `passed=true`.

## 2. P0 audit — historical float shares and PIT

Full details: `docs/FLOAT_SHARES_DATA_AUDIT.md`; artifacts `audit.json`,
`audit_pit_delay.parquet`, `research/phase3_3/audit/float_shares_audit.json`.

- `outstanding_share` = historical A-share circulating share count (shares;
  raw 万股 ×10,000), effective-date series, NOT total and NOT free-float.
- SH+SZ coverage: 5,212 symbols / 11,262,069 rows (2015-01-05..2026-12-23),
  99.77% of stock_list SH+SZ symbols; 0 null / 0 non-positive / 0 duplicates;
  89,626 step events (up 70,605 / down 19,021); 3 jumps ≥10× (001289 14.59×,
  688783 11.55×, 688271 11.43× — all matching restricted-share listings),
  0 drops ≤−90% in SH+SZ; BSE 920xxx has 10 jumps ≥10× / 8 drops ≤−90% but is
  outside the SH+SZ universe.
- Independent cross-validation: cninfo effective-date full universe 2,199,583
  weekly observations: 1% match **92.2%**, 5% 93.8%, 10% 94.4%, median abs rel
  error 0.0%, P95 14.3%, P99 61.2%; available-date basis 1% 84.8%, 10% 90.7%.
  Tencent turnover-implied float: 163 symbols / 330,806 obs, 1% **92.7%**,
  5% 97.9%, median error 0.11%, P95 1.48%, P99 14.6%. `turnover_rate_pct` from
  the same Sina series is not independent.
- Event timing: 13,104 large share-change events (|Δ|≥20%), 98.15% match cninfo
  events within 20 days; 72.6% same day as effective_date vs 5.3% same day as
  announcement_date; 54.7% of matched events Sina date earlier than
  announcement → PIT delay sensitivity required.
- PIT delay experiment (float & total share availability delayed N trading days):

| Strategy | 0d | 1d | 5d | 20d | Same-selection share 1/5/20d | Mean Jaccard 1/5/20d |
|---|---:|---:|---:|---:|---:|---:|
| C | +756.6% | +758.5% | +683.4% | +502.5% | 0.816 / 0.427 / 0.023 | 0.984 / 0.929 / 0.676 |
| B | −27.3% | −25.9% | −35.0% | −37.7% | 0.865 / 0.683 / 0.370 | 0.987 / 0.956 / 0.867 |

- Future perturbation: scaling post-2020-12-31 share changes 7× and perturbing
  future delistings/ST/dividends/unlocks leaves all pre-cutoff factor values
  identical (`all_factor_checks_identical=true`); synthetic reference checks pass.
- End-to-end truncation (full vs ending 2020-12-31): trades before cutoff
  identical (4,555 rows); signals identical through 2020-12-25 (7,650 rows);
  the cutoff-day (2020-12-31) 30 signals fill after the window and are correctly
  absent in the truncated run (`signals_identical_before_cutoff=true`,
  `last_compared_signal_date=2020-12-25`, 30 unfillable rows excluded).
- **P0 finding**: 253 SH/SZ symbols delisted on/after 2016-01-01 have 437,906
  bar rows and 253 total-share series (all Baidu-implied estimated) but **0
  float-share rows** (daily and cninfo). Quality labels: verified 4,835 /
  unknown 730 (389 active + 341 delisted); validation sample 793 symbols
  including 40 delisted from delistings.

## 3. Experiment 1 — B vs C divergence and delisted gap

`exp1_divergence.json`, `exp1_delisted_gap.json`, `exp1_characteristics.parquet`,
`exp1_overlap.parquet`, `exp1_subsets.parquet`.

- Jaccard: A–B 0.082, A–C 0.032, **B–C 0.026**.
- Characteristics: B median listing age 1,393 td, future-delist-ever 30.1%,
  BaoST exposure 23.7%, ~30% selected rows use estimated total shares;
  C median listing age 494 td, float ratio 0.295, ChiNext 42.6%, STAR 6.3%,
  future-delist-ever 0.0%.
- Per-strategy P&L split (reconciles to final NAV − 1M):

| Strategy | Delisted held | Delisted P&L | Delist settlement P&L | Non-delisted P&L | Total P&L |
|---|---:|---:|---:|---:|---:|
| A | 89 | −123,768 | −150,321 | +3,311,051 | +3,187,283 |
| B | **167** | **−1,512,969** | **−1,524,221** | **+1,239,976** | **−272,993** |
| C | **0** | 0 | 0 | +7,565,736 | +7,565,736 |

- Common float-covered universe rerun (same universe for A/B/C):

| Strategy | Original cumulative | Common-pool cumulative | Common Sharpe | Common MDD |
|---|---:|---:|---:|---:|
| A | +318.7% | +456.3% | 0.923 | −42.2% |
| B | −27.3% | **+1194.8%** | **1.039** | −48.7% |
| C | +756.6% | +756.6% | 0.898 | −48.3% |

- Lower bound on C's invisible delisted contamination: 281/511 rebalances have
  ≥1 delisted symbol with total_cap ≤ C's 30th-smallest float_cap (mean 1.96
  names/period, max 27, 1,004 name-slots total); illustrative 0.30 float-ratio
  proxy averages 35.1 names/period (hypothesis only, not data).
- Subset gross returns (next-open-to-next-open equal weight): common_all +25.8%,
  only_A +414.4%, only_B +23.3%, only_C **+1017.6%**, A∩B +300.5%, A∩C +126.2%,
  B∩C +13.5%; full A +443.9%, B +74.7%, C +949.8% (theoretical gross).

## 4. Experiment 2 — float ratio

`exp2_float_ratio.json`, `exp2_engine.parquet`, `exp2_ic.parquet`,
`exp2_coverage.parquet`, `exp2/double_sort_theoretical_*.parquet`.
Details: `docs/FLOAT_RATIO_RESEARCH.md`.

- Coverage: float_ratio / restricted_ratio / float_market_cap mean 95.7%
  (min 91.96%), market_cap 100.0%.
- IC (5d/20d): float_ratio Rank IC +0.0092 (HAC t 3.08, p 0.002) / +0.0139
  (t 2.11, p 0.035); log_float_market_cap −0.0185 (t −2.73) / −0.0301 (t −2.13);
  market_cap −0.0239 (t −3.46) / −0.0380 (t −2.61).
- Strategies: A low ratio 30 **−9.0%** (Sharpe 0.059, MDD −47.2%),
  B high ratio 30 +11.2% (0.166, −43.0%), C low ratio 10% +23.8% (0.235, −35.3%),
  D high ratio 10% +35.5% (0.267, −42.4%), E float-cap 30 +756.6%,
  F total-cap 30 −27.3%.
- Double sorts (5×5 annualized gross): FR1 total cap × ratio — within smallest
  total cap: 17.1/18.4/18.6/16.7/17.2% across ratio quintiles 1→5; FR2 float cap
  × ratio — within smallest float cap: 9.1/17.4/22.7/21.8/**25.8%**; FR4 ratio ×
  amount — lowest-amount quintile 18–20% in every ratio quintile vs −16%~−5% for
  highest amount. FR3/FR5/FR6 in JSON (`docs/FLOAT_RATIO_RESEARCH.md`).
- Verdict: H5 falsified; low float ratio does not explain C's return.

## 5. Experiment 3 — IPO / listing-age effect

`exp3_ipo_age.json`, `exp3_engine.parquet`, `exp3_contribution.parquet`.
Details: `docs/IPO_AGE_RESEARCH.md`.

- Listing-age minimum filters for C: 60 +449.0%, 120 +391.4%, 250 +756.6%
  (baseline), 500 +455.5%, 750 **+1557.1%** (Sharpe 1.12), 1000 **+1821.8%**
  (1.17), 1250 **+1766.3%** (1.17), 2500 +932.9% (1.00).
  A ≥500 +451.9% / ≥750 +399.6%; B ≥500 −18.6% / ≥750 −10.0%.
- Age-bucket strategies (min_listing_days_effective=10 for lo=0): float-cap
  0–250 +53.0%, 250–500 +240.3%, 500–750 +420.5%, 750–1250 +473.3%,
  1250–2500 +1650.5%, 2500+ +932.9%; total-cap +7.7% .. +539.2%;
  low-amount −30.4% .. +455.9%; same-age random 5-seed mean −21.9% to −84.7%.
- C holding shares by age: 0–250 0.2%, 250–500 52.1% (annualized contribution
  +16.4%), 500–750 42.9% (+15.3%), 750–1250 4.3% (+1.9%), 1250–2500 0.5% (+0.4%).
- **Bug fixed**: first run of 0–250 bucket produced +655,431,296% (final NAV
  6.55e12) because theoretical limit checks are skipped for listing_days <10;
  fixed by enforcing min_listing_days_effective=10 (0–9 day window excluded and
  recorded as rule gap); after fix +53.0%.
- Verdict: H6 not supported.

## 6. Experiment 4 — unlock / share-change events

`exp4_unlock_events.json`, `exp4/events.parquet`, `exp4/event_stats.parquet`,
`exp4/c_before_after_unlock.parquet`. Details: `docs/UNLOCK_EVENT_RESEARCH.md`.

- 77,051 float-share change events (2016–2025); 75,590 have event metrics (1,461 dropped
  for insufficient window). Reason classification via cninfo change_reason: unlock 22,395,
  convertible 12,189, other_or_unknown 16,622, split_bonus 5,105, incentive 4,706,
  placement 3,432, buyback 3,093, null 7,294; plus 754 Sina unlock events (766 cached).
- Sina restricted-release cached: 171/436 symbols, 766 events (265 fetch failures
  due to proxy/rate-limit; Eastmoney not used).
- Sina unlock event study (n=754 with full windows): market-relative CAR
  pre60→0 −2.47% (t −3.92), pre20→0 **−1.97%** (t −5.11), pre5→0 −0.97% (t −4.49),
  post0→5 +0.32% (t 1.33), post0→20 **+1.58%** (t 2.96), post0→60 −0.25%;
  volume/amount after/before 1.45× / 1.54×.
- float-change unlock events (n=22,395): pre20 CAR −1.55% (t −18.23),
  post5 +0.23%, post20 +0.34% (t 3.78), volume 1.42×.
- C selected rows by nearest-event distance: pre60–20 15.9% of rows / mean 5d
  +0.98% / contribution 24.8%; pre20–5 8.2% / +0.40% / 5.1%; pre5–0 3.2% /
  +0.69% / 3.5%; post0–5 1.5% / +0.98% / 2.4%; post5–20 6.7% / +0.13% / 1.4%;
  post20–60 12.7% / +0.64% / 12.8%; no near event 51.7% / +0.61% / 49.9%.
- **Bug fixed**: first run classified pre-event windows with negative distances
  (pre rows = 0) and did not aggregate excess CAR keys; fixed to nearest-event
  trading-day distance and excess-CAR aggregation; rerun.
- Verdict: H7 not supported as main source; pre-event exposure exists (27.3% of
  selections).

## 7. Experiment 5 — return concentration and per-symbol attribution

`exp5_attribution.json`, `exp5_symbol_pnl.parquet`, `exp5_top100_profit.parquet`,
`exp5_top100_loss.parquet`, `exp5_exclusion_fixed.parquet`,
`exp5_exclusion_rerun.parquet`. Details: `docs/FLOAT_CAP_ATTRIBUTION.md`.

- 436 distinct symbols: 285 winners / 151 losers; total P&L +7,565,736 CNY;
  reconciliation diff 0.0; sell-trade stats in JSON.
- Concentration: Top1 3.5% of total P&L (share of positive 3.0%), Top5 15.2%,
  Top10 **25.7%**, Top20 41.1%, Top50 69.9%, Top100 95.2% (80.5% of positive);
  HHI positive 0.00997, absolute 0.00777.
- Post-hoc exclusions (future information; attribution only): fixed-P&L residual
  cumulative after Top1/5/10/20/50/100 = +730%/+641%/+562%/+446%/+228%/+36%;
  rerun excluding those symbols' trades (Top1/5/10/20/50) = +716%/+687%/+599%/
  +542%/+491%.
- Top10 contributors: 603280 南方路机 +264,440; 301388 欣灵电气 +245,609;
  001331 胜通能源 +230,379; 301279 金道科技 +220,969; 301446 福事特 +189,915;
  301365 矩阵股份 +183,269; 001209 洪兴股份 +171,102; 688291 金橙子 +148,173;
  603272 *ST联翔 +146,887; 605069 正和生态 +141,999 (Top20 table in
  `FLOAT_CAP_ATTRIBUTION.md` and report §17).
- Verdict: H8 partially supported (profit not dominated by a few extreme winners,
  though Top50 account for ~70%).

## 8. Experiment 6 — yearly performance and 2024 extreme market

`exp6_yearly.json`, `exp6_yearly.parquet`, `exp6_phases.parquet`,
`exp6_2024_daily.parquet`, `exp6_stress.parquet`.

| Year | Return | MDD | Sharpe | CSI500 | CSI1000 | CSI2000 | EW universe |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2016 | +28.0% | −29.6% | 0.79 | −10.3% | −12.4% | +0.8% | −0.7% |
| 2017 | −24.5% | −33.8% | −1.00 | −1.1% | −18.1% | −24.9% | −14.6% |
| 2018 | +7.3% | −22.9% | 0.23 | −34.2% | −37.5% | −33.9% | −30.3% |
| 2019 | +49.2% | −14.1% | 2.14 | +27.5% | +26.3% | +21.9% | +29.3% |
| 2020 | +37.8% | −16.6% | 1.52 | +18.7% | +17.1% | +13.0% | +16.7% |
| 2021 | +33.3% | −15.7% | 1.52 | +13.5% | +17.8% | +23.8% | +26.2% |
| 2022 | +0.6% | −25.3% | 0.02 | −20.3% | −21.3% | −15.7% | −9.5% |
| 2023 | +53.9% | −12.8% | 2.78 | −8.8% | −8.4% | +2.9% | +5.8% |
| 2024 | +13.8% | −47.7% | 0.27 | +5.8% | +1.8% | −2.2% | +4.9% |
| 2025 | +71.1% | −17.2% | 2.79 | +34.6% | +31.0% | +38.4% | +41.6% |

Phases 2016–2018 +13.1% (ann 4.3%, Sharpe 0.14, MDD −48.3%); 2019–2020 ann 45.2%
(Sharpe 1.89); 2021–2023 ann 28.3% (1.25); 2024 ann 12.6% (vol 51.1%, MDD −47.7%);
2025 ann 76.9% (3.01).
2024-01-02..02-07: **−47.67%**, min day **−15.35%** (2024-02-05, 8 approx
limit-down), 133 orders = 133 trades, 0 rejected; median exit 0.0–0.1 day at
10% ADV20 (model caveat: continuous limit-down liquidity unavailable).
Stress: slippage ×2 +708.5%, ×5 +588.7%; liquidity −50%/+756.3%, −80%/+757.0%;
forced no-sell 3/5/10d +811.4%/+799.8%/+675.4% with MDD −52.5%/−55.0%/−80.4%
(post-hoc overlay, not engine replay).

## 9. Experiment 7 — ST / delisting / risk filters

`exp7_risk.json`, `exp7_controls.parquet`.

| Control | Cumulative | Sharpe | MDD | Turnover |
|---|---:|---:|---:|---:|
| A original | +756.6% | 0.898 | −48.3% | 11.0× |
| B exclude known ST (merged) | +739.7% | 0.89 | −48.4% | 10.9× |
| C exclude ST + ST unknown (merged) | **+680.2%** | 0.84 | −47.5% | 9.9× |
| D exclude 20d missing bars | +778.7% | 0.91 | −48.5% | 11.0× |
| E exclude recent resume 20d | +770.9% | 0.91 | −47.9% | 11.0× |
| F price ≥2 | +746.9% | 0.89 | −48.3% | 11.0× |
| G price ≥5 | +750.2% | 0.90 | −48.3% | 11.0× |
| H exclude worst 5% 20d return | +631.3% | 0.85 | −49.9% | 12.7× |
| I exclude top 5% volatility | +759.7% | 0.91 | −47.9% | 11.7× |
| J min listing 500 | +455.5% | 0.75 | −50.6% | 10.7× |
| K min listing 750 | **+1557.1%** | 1.12 | −46.6% | 12.2× |
| L exclude 60d share change |≥20%| | +759.6% | 0.90 | −47.7% | 10.9× |
| M exclude unreliable share source (4,835) | +754.2% | 0.90 | −47.5% | 10.7× |
| N independently validated only (4,835) | +754.2% | 0.90 | −47.5% | 10.7× |
| Delisting haircut 25/50/75/100% | +756.6% (unchanged) | 0.90 | −48.3% | 11.0× |

Baseline held-day profile: BaoST true 0.51%, ST unknown 37.7%, suspended/missing
1.77%. Verdict: H9 partially supported (known ST exclusion retains +680.2%) but
delisting risk stress is vacuous because C holds no delisted symbols due to the
data gap — must not be read as immunity.

## 10. Experiment 8 — realistic trading costs

`exp8_execution.json`, `exp8_execution.parquet`. Details:
`docs/FLOAT_CAP_EXECUTION_REALISM.md`.

- Fixed slippage cumulative: 0bp +803.8%, 5bp +756.6%, 10bp +708.5%,
  20bp +623.3%, 30bp +552.7%, 50bp **+418.1%**, 80bp +271.7%, 100bp +201.1%,
  150bp +74.7%, 200bp +2.1%; breakeven **203.2 bps/side** (annualized 202.1).
- ADV20 participation cap (1M): 0.1% +644.3%, 0.5% +764.5%, 1% +766.2%,
  2% +757.0%, 5%/10% +756.3%.
- sqrt impact Y=0.1/0.25/0.5/1.0/2.0: +748.2%/+732.6%/+700.1%/+647.0%/+560.7%.
- Conservative open same as baseline (+756.6%) because theoretical limit model
  already enforced; delay_1 +947.5%, delay_2 +755.0%; split_2/3/5
  +839.5%/+783.3%/+707.6%.
- Model-conditional only; no opening-auction volume/tick data; ADV/sigma strictly
  trailing; unfilled residuals tracked; cash constraint exact binary search.

## 11. Experiment 9 — capital scale × holdings

`exp9_capacity.json`, `exp9_capacity.parquet`, heatmaps in JSON.

- 30 positions, ADV10% + 5bps: 5万 (see JSON), 10万 +627.9% (Sharpe 0.97,
  avg 28.4 positions, 20.2% idle cash), 30万 +707.2% (0.91, 30.5, 6.3%),
  50万 +728.6% (0.90, 3.6%), 100万 +756.3% (0.90, 1.9%), 1000万 +810.3% (0.91),
  1亿 +667.4% (0.86, 34.0 positions), ADV1% at 1亿 +340.5% (0.74, 42.7 pos,
  15.1% cash); full 13 capitals × 6 positions grid + scenarios in JSON.
- Positions at 1M: 5 +174.9%, 10 +889.4%, 30 +756.3%, 50 +431.7%, 100 +370.7%.

## 12. Experiment 10 — frequency, positions, offsets, buffers

`exp10_grid.json`, `exp10_grid.parquet` (64 cells, all retained).

- Frequency (30): daily +1012.0%, weekly +756.6%, biweekly +609.0%,
  monthly +525.0% (Sharpe 0.79, MDD −50.3%, turnover 5.2×), quarterly +274.0%
  (0.62, −55.5%), semiannual +212.0%, annual +176.0%.
- Positions (weekly): 10 +889%, 20 +995%, 30 +757%, 50 +428%, 100 +367%,
  200 +303%, 300 +285%.
- Weekly offsets 0/1/2/3/4: +756.6%/+1127.0%/+984.0%/+1103.0%/+868.0%;
  monthly anchor last +665%, middle +570%; quarterly phases +407%/+358%;
  semiannual phase +318%.
- Buffer 2× +401.0%; min hold 20/60d +588.0%/+398.0%; turnover cap 10% +127.0%,
  25% +867.0% (not binding).

## 13. Experiment 11 — neutralisation and independent alpha

`exp11_neutralization.json`, `exp11_ic.parquet`, `exp11_groups.parquet`,
`exp11_extreme.parquet`, `exp11_fama_macbeth.parquet`, `exp11/`. Details:
`docs/MULTIFACTOR_PRELIMINARY.md`.

- Rank IC 5d (Rank OLS, 2,430 daily cross-sections): raw −0.0184 (HAC t −2.70),
  total_cap_neutral **+0.0084** (t 2.69), industry −0.0182 (t −3.05),
  listing_age −0.0228 (t −3.39), price −0.0168 (t −2.51), liquidity +0.0188
  (t 2.78), volatility −0.0209 (t −3.32), total_cap_industry +0.0067 (t 3.31),
  total_cap_industry_age +0.0019 (t 1.18, p 0.239), full controls +0.0070
  (t 4.11). 20d Rank IC: raw −0.0299 (t −2.11), total_cap +0.0131 (t 1.94),
  total_cap_industry +0.0123 (t 2.79), total_cap_industry_age +0.0051
  (t 1.41), full controls +0.0155 (t 4.57).
- Fama-MacBeth rank slopes (once per day, 2,430 dates): raw −0.0035 (t −2.88)
  → +cap +0.0017 (t 1.45) → +industry +0.0017 (t 2.00) → full controls +0.0023
  (t 3.30). **Review fix**: the earlier version appended each daily FM
  regression once per variant (10×/day), inflating HAC t by ~√10; slopes were
  unchanged and t statistics here are post-fix.
- Residual engine backtests (510 weekly overrides): raw +775.9%, total_cap
  −1.3%, industry +362.5%, listing_age +1193.7%, price +678.6%, liquidity −90.0%,
  volatility +446.0%, total_cap_industry +2.0%, total_cap_industry_age +13.7%,
  full controls −25.8%.
- Collinearity: VIF cap 13.23; condition numbers 2.7 (cap) to 216.1 (full);
  algebraic identity max error 1.96e-6; missing-sample share 6.03% (P95 13.37%).
- Residual distribution is reported separately by method (OLS/Huber
  standardized-level residuals vs Rank-OLS percentile residuals; never pooled);
  see `residual_distribution.by_method` in `exp11_neutralization.json`.
- Verdict: H14 falsified (no same-sign independent alpha after total cap and
  liquidity controls).

## 14. Experiment 12 — style-matched random controls

`exp12_matched_random.json`, `exp12_matched_random_runs.parquet`,
`exp12_matched_random_summary.parquet`, `exp12/` (1900 runs: 11 variants × 100
nearest-neighbour seeds + 4 variants × 2 bucket sizes × 100 seeds).

- Target C (min float cap 30): cumulative **+756.57%**, annualized +24.95%,
  Sharpe 0.8984, MDD −48.34%. All 19 variant×method groups are complete
  (1,900 runs, 0 failed; fingerprint `c2d87f4779693da5` after final clean rerun).
- Cumulative-return result: in **all 19** variant×method groups the target beats
  **100/100** seeds (target percentile 1.0; finite-sample one-sided empirical
  p = 0.0099 = 1/101, not multiple-testing adjusted). Target Sharpe (0.898) is also
  above the random mean in every group.

| Match variables | Method | Runs | Random cum mean | Random median | Target pctile | Emp. p | Mean max abs SMD | Failure rate | Exact / 1st-var / uniform fallback | Unique outcomes |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|
| full_market | uniform | 100 | −57.5% | −60.1% | 1.00 | 0.0099 | — | — | — | 100 |
| total_cap | bucket20 | 100 | +77.7% | +71.8% | 1.00 | 0.0099 | 0.068 | 0.0% | 100% / 0% / 0% | 100 |
| total_cap | bucket100 | 100 | +87.4% | +80.8% | 1.00 | 0.0099 | 0.020 | 0.0% | 100% / 0% / 0% | 100 |
| total_cap | nearest | 100 | +80.6% | +80.8% | 1.00 | 0.0099 | 0.053 | 0.0% | — | 32 |
| total_cap_industry | nearest | 100 | +177.2% | +177.2% | 1.00 | 0.0099 | 0.095 | 0.29% | — | 2 |
| total_cap_listing_age | nearest | 100 | +151.7% | +151.7% | 1.00 | 0.0099 | 0.090 | 0.0% | — | 1 (deterministic) |
| total_cap_industry_liquidity | nearest | 100 | +215.3% | +215.3% | 1.00 | 0.0099 | 0.176 | 0.33% | — | 1 (deterministic) |
| total_cap_industry_liquidity | bucket20 | 100 | +94.4% | +90.1% | 1.00 | 0.0099 | 0.545 | 0.0% | 48.0% / 52.0% / 0% | 100 |
| total_cap_industry_liquidity | bucket100 | 100 | +49.3% | +46.4% | 1.00 | 0.0099 | 0.787 | 0.0% | 4.4% / 95.6% / 0% | 100 |
| float_cap | nearest | 100 | +131.7% | +131.7% | 1.00 | 0.0099 | 2.887 | 0.0% | — | 1 (deterministic) |
| float_cap | bucket20 | 100 | +55.5% | +54.1% | 1.00 | 0.0099 | 3.325 | 0.0% | 100% / 0% / 0% | 100 |
| float_cap | bucket100 | 100 | −30.4% | −29.8% | 1.00 | 0.0099 | 0.732 | 0.0% | 30.8% / 0% / 69.2% | 100 |
| industry | nearest | 100 | −47.7% | −49.4% | 1.00 | 0.0099 | — | 0.0% | — | 100 |
| industry | bucket20/100 | 100 each | −46.3% | −46.9% | 1.00 | 0.0099 | — | 0.0% | 99.9% / 0.1% / 0% | 100 |
| liquidity | nearest | 100 | +86.7% | +86.5% | 1.00 | 0.0099 | 0.020 | 0.0% | — | 94 |
| price | nearest | 100 | −69.2% | −69.0% | 1.00 | 0.0099 | 0.016 | 0.0% | — | 100 |
| volatility | nearest | 100 | −52.3% | −52.3% | 1.00 | 0.0099 | 0.006 | 0.0% | — | 99 |
| listing_age | nearest | 100 | −41.0% | −41.2% | 1.00 | 0.0099 | 0.070 | 0.0% | — | 30 |

(Full detail: `exp12_matched_random.json`, `exp12_matched_random_runs.parquet`,
`exp12_matched_random_summary.parquet`; every matched nearest-neighbour pick has
distance ≤ `max_match_distance=0.25` (targets whose nearest candidate exceeds 0.25 are
counted as unmatched in the failure rate; the engine metric is the max over rebalances);
`mean_industry_mismatch_rate` 0–0.12% for industry-constrained variants.)

Matching-quality findings (Q17/Q24):
- **Failure / fallback**: nearest matching failure is ~0 (0.29–0.33% only for
  `total_cap_industry` / `total_cap_industry_liquidity`). Bucket matching on
  `float_cap` bucket100 falls back uniformly for **69.2%** of picks (100 quantiles
  → ~50 names per bucket, too small for 30 targets); multi-variable
  `total_cap_industry_liquidity` bucket20/100 has only **48.0% / 4.4%** exact
  joint-cell picks (rest fall back to the first-variable bucket).
- **SMD balance (raw levels)**: two-variable/liquidity/total-cap matched variants
  are balanced (mean per-rebalance |SMD| ≤0.18 for all matching variables; 100% of
  runs have mean |SMD|≤0.25 for total_cap all methods, total_cap_industry,
  total_cap_listing_age, liquidity, price, volatility, listing_age, and
  total_cap_industry_liquidity nearest). **`float_cap` matching is not balanced in
  raw levels** (mean max |SMD| 2.89 nearest / 3.33 bucket20 / 0.73 bucket100; 0% of
  runs ≤0.25): the bottom-30 float-cap targets have no common support with
  bucket peers in raw float-cap units, so the float-cap variant cannot claim to
  have ruled out that exposure.
- **Determinism**: nearest matching is deterministic given the PIT cross-section
  (seeds only break exact ties). 100 seeds collapse to **1 unique outcome** for
  float_cap, total_cap_industry_liquidity and total_cap_listing_age nearest
  (2 for total_cap_industry; 30–100 for the rest). Their empirical p is a single
  deterministic matched-portfolio comparison, not 100 independent draws; genuine
  stochastic draws are full_market and the bucket20/100 variants.
- **`full_market` caveat**: uniform random from the full eligible universe includes
  later-delisted names that C can never hold because they have zero float-share
  data (the P0 gap), so its −57.5% mean is partly the same delisting drag seen in B;
  it is not a clean same-universe benchmark. All `matched_random` variants require
  finite `float_market_cap`, hence share C's float-covered universe.
- **Interpretation**: on balanced observed style dimensions (total cap, industry,
  liquidity, listing age, price, volatility), C's +756.6% remains far above matched
  random portfolios (+80%~+215% for total-cap-based balanced variants; −69%~−41%
  for price/volatility/age-only). Combined with exp11 (no same-sign independent
  alpha after total-cap/industry controls) and the P0 gap, this suggests the
  matched-random outperformance reflects the extreme small-float-cap tail plus
  survivorship-filtered universe rather than a broad style-adjusted alpha.

## 15. Experiment 13 — multi-factor preliminary combinations

`exp13_multifactor.json`, `exp13_portfolios.parquet`, `exp13_style.parquet`,
`exp13_correlations.parquet`. Details: `docs/MULTIFACTOR_PRELIMINARY.md`.

| Portfolio | Cumulative | Ann. | Sharpe | MDD | Turnover |
|---|---:|---:|---:|---:|---:|
| A pure float cap | **+756.6%** | 24.9% | **0.898** | −48.3% | 11.0× |
| B float + low vol rank | +135.7% | 9.3% | 0.521 | −55.1% | 38.7× |
| C float + low amount rank | +438.3% | 19.1% | 0.794 | −42.6% | 17.9× |
| D float + moderate reversal | +217.4% | 12.7% | 0.549 | −53.3% | 75.5× |
| E float + extreme risk filter | +669.7% | 23.6% | 0.847 | −47.4% | 12.4× |
| F B + risk filter | +174.3% | 11.0% | 0.572 | −55.1% | 37.2× |
| G float+amount+vol rank | +209.7% | 12.4% | 0.648 | −49.1% | 35.1× |
| H top200 float, 30 low vol | +193.4% | 11.8% | 0.585 | −49.4% | 33.2× |
| I top200 float ex extreme moves (avg 185 names) | +239.6% | 13.5% | 0.645 | −42.9% | 12.2× |

All correlations vs A: 0.91–0.97. Verdict: H15 not supported.

## 16. Experiment 14 — shadow / prospective ledger

`exp14_shadow.json`, `exp14_predictions.parquet`,
`artifacts/research/phase3_3/shadow/predictions/<portfolio>/<signal_date>.json`.

- Latest warehouse bar 2026-12-23; generation 2026-12-26.
- 30 predictions (6 portfolios × 5 signal dates 2026-12-17..2026-12-23):
  write_status written 30; provenance: historical_replay 24,
  backfilled_post_target 6, **true_prospective 0**.
- Legacy Phase 3.2 ledger: 2,430 historical_replay + 1 prospective_snapshot;
  that snapshot generated 2026-12-26T12:44Z after 2026-12-24 01:30Z open →
  0 true prospective records.
- Rules: write-once by content; no broker/orders/external scheduler.

## 17. Independent verification & tests

- `scripts/verify_phase33_reference.py` → `passed=true` (511/511 Top30 exact,
  10,875/10,875 trades exact, NAV diff 2e-9, max daily rel diff 4e-16).
- Full unit/integration test suite: see `docs/PHASE3_3_REVIEW.md` (final run
  recorded there).
- Independent fresh-context review: see `docs/PHASE3_3_REVIEW.md` and
  `docs/PHASE3_3_REVIEW.md` findings; P0/P1 fixes summarized there.

## 18. 22 core questions

See `docs/FLOAT_MARKET_CAP_RESEARCH.md` §12 and report appendix (same answers,
data-driven from artifacts).

## 19. Limitations / unfinished

- P0 delisted float-share coverage gap (253 symbols 2016+) cannot be repaired
  from the existing warehouse; repair path (Tencent turnover-implied float for
  delisted symbols) was only partially probed and NOT merged. All C results are
  therefore on a survivorship-filtered float-covered universe.
- Free-float shares, historical unlock announcements/revised dates, opening
  auction volume, tick data, calibrated impact, historical limit pools remain gaps.
- No true prospective predictions yet; next genuine signal requires data after
  2026-12-23 generated before the next open.
- Historical listing_days <10 price-limit rule gap (excluded in exp3; not modelled).
- All results exploratory; no out-of-sample confirmation; not investment advice.
