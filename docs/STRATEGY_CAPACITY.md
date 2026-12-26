# Strategy Capacity Study (Phase 3.2, Experiment 8)

Experiment 8 asks how the frozen Low Liquidity strategy behaves as initial
capital scales from 100,000 CNY to 1,000,000,000 CNY under explicit execution
constraints. **All numbers are model-conditional estimates, not real capacity.**

Artifacts: `artifacts/experiments/phase3_2/exp8_capacity.json` + `exp8_capacity.parquet`; 52 run records under `artifacts/experiments/phase3_2/jobs/exp8_capacity/` (0 failed). Data version `dv_2718f96460ed`; implementation fingerprint `00971235acd51cdf`.

## 1. Design

- Capitals: 100k, 300k, 500k, 1M, 3M, 5M, 10M, 30M, 50M, 100M, 300M, 500M, 1B CNY (13 levels), 1,000,000 baseline strategy (weekly top-30 low `amount_mean_20`, next-open, 5 bps slippage, fees, lots, T+1, theoretical limits, delisting settlement at last close).
- Scenarios:
  1. `adv20_cap_0.1` — per-order cap = 10% × trailing 20-day average amount known before the open (missing days zero-filled), 5 bps slippage, no impact;
  2. `adv20_cap_0.01` — same with 1% participation cap;
  3. `adv20_cap_0.1_impact_y0.25` — scenario 1 + sqrt impact stress `Y=0.25`;
  4. `adv20_cap_0.1_slip20bps` — scenario 1 + 20 bps slippage per side.
- Reported per cell: cumulative/annualized return, Sharpe, MDD, average position count and cash weight (capital utilization = 1 − cash weight), order fill rate (shares), average order notional / ADV20, total impact cost, NAV beta and correlation vs the equal-weight-universe benchmark, and a linear approximation of annualized return per invested unit.

All capacity results include idle cash in the return denominator and still report the actual portfolio volatility/Sharpe. A high Sharpe driven by a large cash weight is **not** evidence of higher capacity; the per-invested-unit column and cash weight must be read together.

## 2. Results

### 2.1 Scenario 1 — ADV20 participation cap 10%, 5 bps slippage

| Capital | Cumulative | Annualized | Sharpe | MDD | Avg cash | Avg pos | Fill rate | Order/ADV | Beta vs EW | Ann. per invested unit | Reduced orders |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100k | 235.0% | 13.36% | 0.774 | -43.3% | 13.9% | 29.3 | 85.2% | 0.04% | 0.67 | 15.5% | 1 |
| 300k | 295.5% | 15.33% | 0.783 | -45.8% | 3.1% | 30.8 | 84.5% | 0.10% | 0.77 | 15.8% | 2 |
| 500k | 320.1% | 16.05% | 0.805 | -45.9% | 2.0% | 30.7 | 83.7% | 0.15% | 0.78 | 16.4% | 2 |
| 1M | 333.1% | 16.42% | 0.814 | -46.0% | 1.3% | 30.5 | 83.1% | 0.27% | 0.79 | 16.6% | 5 |
| 3M | 343.9% | 16.72% | 0.822 | -46.5% | 0.8% | 30.5 | 82.8% | 0.69% | 0.79 | 16.9% | 16 |
| 5M | 357.5% | 17.08% | 0.836 | -46.5% | 0.8% | 30.5 | 82.5% | 1.12% | 0.80 | 17.2% | 28 |
| 10M | 399.5% | 18.15% | 0.878 | -46.5% | 0.9% | 30.8 | 80.3% | 2.14% | 0.79 | 18.3% | 565 |
| 30M | 430.8% | 18.90% | 0.928 | -45.5% | 4.8% | 34.7 | 55.3% | 4.56% | 0.77 | 19.8% | 5914 |
| 50M | 354.0% | 16.99% | 0.876 | -44.5% | 8.7% | 36.9 | 43.2% | 5.80% | 0.74 | 18.6% | 8961 |
| 100M | 271.8% | 14.59% | 0.833 | -40.6% | 18.0% | 40.1 | 28.2% | 7.34% | 0.67 | 17.8% | 13607 |
| 300M | 180.2% | 11.27% | 0.844 | -30.3% | 40.6% | 44.1 | 11.9% | 8.97% | 0.48 | 19.0% | 19636 |
| 500M | 143.4% | 9.66% | 0.883 | -25.2% | 53.0% | 45.2 | 7.6% | 9.33% | 0.38 | 20.5% | 21359 |
| 1B | 92.4% | 7.02% | 0.961 | -15.9% | 70.0% | 45.8 | 4.0% | 9.53% | 0.24 | 23.4% | 22367 |

### 2.2 Scenario 2 — ADV20 participation cap 1%, 5 bps slippage

| Capital | Cumulative | Annualized | Sharpe | MDD | Avg cash | Avg pos | Fill rate | Order/ADV | Ann. per invested unit | Reduced orders |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100k | 239.4% | 13.51% | 0.779 | -43.4% | 13.6% | 29.4 | 84.8% | 0.04% | 15.6% | 5 |
| 300k | 310.0% | 15.76% | 0.801 | -46.1% | 3.0% | 30.8 | 84.4% | 0.10% | 16.2% | 13 |
| 500k | 350.7% | 16.90% | 0.839 | -45.9% | 1.9% | 30.7 | 83.6% | 0.16% | 17.2% | 29 |
| 1M | 397.2% | 18.09% | 0.881 | -46.0% | 1.5% | 30.8 | 80.8% | 0.27% | 18.4% | 560 |
| 3M | 427.2% | 18.82% | 0.926 | -45.5% | 4.9% | 34.7 | 55.5% | 0.48% | 19.8% | 5871 |
| 5M | 353.0% | 16.96% | 0.876 | -44.4% | 8.8% | 36.9 | 43.2% | 0.60% | 18.6% | 8940 |
| 10M | 271.1% | 14.57% | 0.833 | -40.5% | 18.1% | 40.1 | 28.2% | 0.74% | 17.8% | 13592 |
| 30M | 179.7% | 11.26% | 0.843 | -30.2% | 40.8% | 44.1 | 11.9% | 0.89% | 19.0% | 19628 |
| 50M | 143.2% | 9.65% | 0.884 | -25.1% | 53.1% | 45.1 | 7.6% | 0.93% | 20.6% | 21347 |
| 100M | 92.3% | 7.01% | 0.962 | -15.9% | 70.2% | 45.7 | 4.0% | 0.95% | 23.5% | 22346 |
| 300M | 34.0% | 3.08% | 1.000 | -7.0% | 87.2% | 45.9 | 1.5% | 0.95% | 24.0% | 22621 |
| 500M | 20.4% | 1.95% | 1.000 | -4.5% | 91.9% | 45.9 | 1.0% | 0.95% | 23.9% | 22621 |
| 1B | 10.2% | 1.01% | 1.000 | -2.3% | 95.8% | 45.9 | 0.5% | 0.95% | 23.9% | 22621 |

### 2.3 Scenario 3 — ADV20 cap 10% + sqrt impact stress Y=0.25, 5 bps

| Capital | Cumulative | Annualized | Sharpe | MDD | Avg cash | Fill rate | Total impact cost (CNY) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100k | 229.3% | 13.16% | 0.766 | -43.3% | 13.9% | 85.3% | 2,440 |
| 1M | 305.6% | 15.63% | 0.783 | -46.5% | 1.3% | 83.0% | 111,476 |
| 10M | 298.1% | 15.40% | 0.769 | -47.9% | 0.8% | 81.0% | 3,318,776 |
| 100M | 222.4% | 12.91% | 0.740 | -42.8% | 16.1% | 30.7% | 26,339,632 |
| 1B | 86.5% | 6.67% | 0.905 | -16.6% | 69.5% | 4.1% | 55,438,454 |

### 2.4 Scenario 4 — ADV20 cap 10% + 20 bps slippage per side

| Capital | Cumulative | Annualized | Sharpe | MDD | Avg cash | Fill rate |
|---:|---:|---:|---:|---:|---:|---:|
| 100k | 122.0% | 8.62% | 0.566 | -47.7% | 17.5% | 85.2% |
| 1M | 217.8% | 12.74% | 0.666 | -49.0% | 1.3% | 83.0% |
| 10M | 253.0% | 13.97% | 0.711 | -49.5% | 0.7% | 81.3% |
| 30M | 316.5% | 15.95% | 0.801 | -48.6% | 3.6% | 60.6% |
| 100M | 221.5% | 12.87% | 0.738 | -43.2% | 16.0% | 30.9% |
| 300M | 160.5% | 10.44% | 0.777 | -31.7% | 39.3% | 12.6% |
| 1B | 87.2% | 6.72% | 0.912 | -16.6% | 69.6% | 4.1% |

## 3. Key observations
1. **Capital-conditional returns**: under the 10% participation cap the annualized return rises from 13.36% at 100k to a peak of 18.90% at 30M and then decays to 14.59% at 100M, 11.27% at 300M and 7.02% at 1B; under the 1% cap it decays much earlier (7.01% at 100M, 3.08% at 300M, 1.01% at 1B with 95.8% cash). Return on total capital is always reported together with cash weight and per-invested-unit return.
2. **Where the cap starts to bind**: average order/ADV reaches ~0.04% at 100k, ~0.27% at 1M, ~2.14% at 10M, ~7.34% at 100M and ~9.53% at 1B (capped at 10%); fill rate falls from 85.2% at 100k to 83.1% at 1M, 28.2% at 100M and 4.0% at 1B.
3. **Idle cash inflates Sharpe at large capital**: at 1B in Scenario 1, 70.0% of NAV is cash, realized volatility falls and Sharpe (0.961) is not comparable to the fully-invested baseline (0.798). Capacity conclusions should use annualized return per invested unit and cash weight; the per-invested-unit approximation is 15.5%-23.4% in Scenario 1 because idle cash is excluded from its denominator.
4. **Capital utilization limit**: under a 1% participation cap cash reaches 40.8% at 30M, 70.2% at 100M and 87.2% at 300M; under a 10% cap cash is 18.0% at 100M, 40.6% at 300M, 53.0% at 500M and 70.0% at 1B.
5. **Small-capital ADV cap effect**: at small capital the 10% cap barely binds (1-5 reduced orders at 100k-1M) and results are close to the frozen baseline (+318.7% vs +333.1% at 1M, the difference coming from reduced sizes where trailing ADV is lowered by recent missing/suspension days); the pre-fix missing-ADV rejection channel is gone (see `PHASE3_2_REVIEW.md` P1-4).
6. **Out-of-sample and realism limits**: all results are 2016-2025 exploratory estimates; the model has no opening-auction volume, no calibrated impact and no broker-level order-book simulation. The numbers answer "what would the strategy do under these explicit constraints", not "how much money can it absorb in reality".

## 4. Reproduce

```bash
QUANTLAB_DATA_DIR=... QUANTLAB_ARTIFACTS_DIR=... uv run quantlab phase32 run --groups exp8 --force
```
