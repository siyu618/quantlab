# Strategy Capacity Study (Phase 3.2, Experiment 8)

Experiment 8 asks how the frozen Low Liquidity strategy behaves as initial
capital scales from 100,000 CNY to 1,000,000,000 CNY under explicit execution
constraints. **All numbers are model-conditional estimates, not real capacity.**

Artifacts: `artifacts/experiments/phase3_2/exp8_capacity.json` +
`exp8_capacity.parquet`; 52 run records under
`artifacts/experiments/phase3_2/jobs/exp8_capacity/` (0 failed).
Data version `dv_2718f96460ed`; implementation fingerprint `9cde6780eca359d2`.

## 1. Design

- Capitals: 100k, 300k, 500k, 1M, 3M, 5M, 10M, 30M, 50M, 100M, 300M, 500M, 1B
  CNY (13 levels), 1,000,000 baseline strategy (weekly top-30 low
  `amount_mean_20`, next-open, 5 bps slippage, fees, lots, T+1, theoretical
  limits, delisting settlement at last close).
- Scenarios:
  1. `adv20_cap_0.1` — per-order cap = 10% × trailing 20-day average amount
     known before the open, 5 bps slippage, no impact;
  2. `adv20_cap_0.01` — same with 1% participation cap;
  3. `adv20_cap_0.1_impact_y0.25` — scenario 1 + sqrt impact stress `Y=0.25`;
  4. `adv20_cap_0.1_slip20bps` — scenario 1 + 20 bps slippage per side.
- Reported per cell: cumulative/annualized return, Sharpe, MDD, average
  position count and cash weight (capital utilization = 1 − cash weight),
  order fill rate (shares), average order notional / ADV20, total impact
  cost, NAV beta and correlation vs the equal-weight-universe benchmark, and
  a linear approximation of annualized return per invested unit
  (`annualized_return / avg_position_weight`).

All capacity results include idle cash in the return denominator and still
report the actual portfolio volatility/Sharpe. A high Sharpe driven by a large
cash weight is **not** evidence of higher capacity; the per-invested-unit
column and cash weight must be read together.

## 2. Results

### 2.1 Scenario 1 — ADV20 participation cap 10%, 5 bps slippage

| Capital | Cumulative | Annualized | Sharpe | MDD | Avg cash | Avg pos | Fill rate | Order/ADV | Beta vs EW | Ann. per invested unit |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100k | +385.2% | 17.81% | 0.934 | −46.8% | 10.6% | 30.3 | 76.2% | 0.04% | 0.69 | 19.9% |
| 300k | +461.9% | 19.6% | 0.930 | −48.0% | 1.9% | 31.2 | 73.4% | 0.10% | 0.78 | 20.0% |
| 500k | +492.8% | 20.3% | 0.948 | −47.9% | 1.2% | 31.0 | 72.6% | 0.16% | 0.79 | 20.5% |
| 1M | +502.1% | 20.5% | 0.952 | −47.8% | 0.8% | 30.9 | 71.7% | 0.27% | 0.79 | 20.6% |
| 3M | +518.3% | 20.8% | 0.961 | −47.4% | 0.5% | 30.8 | 71.3% | 0.72% | 0.79 | 20.9% |
| 5M | +526.0% | 21.0% | 0.966 | −47.3% | 0.5% | 30.7 | 71.1% | 1.16% | 0.79 | 21.1% |
| 10M | +528.9% | 21.0% | 0.970 | −47.3% | 0.6% | 31.0 | 69.3% | 2.21% | 0.79 | 21.2% |
| 30M | +483.3% | 20.1% | 0.959 | −46.9% | 3.7% | 35.1 | 50.1% | 4.6% | 0.77 | 20.8% |
| 50M | +393.9% | 18.0% | 0.907 | −46.4% | 7.2% | 37.4 | 39.9% | 5.8% | 0.75 | 19.4% |
| 100M | +289.1% | 15.1% | 0.840 | −43.3% | 15.2% | 40.7 | 27.5% | 7.3% | 0.68 | 17.9% |
| 300M | +179.9% | 11.3% | 0.812 | −34.1% | 37.1% | 45.1 | 12.0% | 8.9% | 0.50 | 17.9% |
| 500M | +145.6% | 9.8% | 0.850 | −29.0% | 49.6% | 46.3 | 7.6% | 9.3% | 0.40 | 19.4% |
| 1B | +93.0% | 7.1% | 0.901 | −20.3% | 66.5% | 47.0 | 4.0% | 9.5% | 0.25 | 21.1% |

### 2.2 Scenario 2 — ADV20 participation cap 1%, 5 bps slippage

The cap binds ~10× earlier: cumulative return falls to +334.4% at 300M,
+20.1% at 500M and +10.0% at 1B (cash 95.0%); Sharpe stays ~0.87–0.96 because
most capital sits idle (realized volatility falls to 9.8% at 1B).

### 2.3 Scenario 3 — ADV20 cap 10% + sqrt impact stress Y=0.25, 5 bps

| Capital | Cumulative | Annualized | Sharpe | MDD | Avg cash | Fill rate | Total impact cost (CNY) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100k | +367.0% | 17.33% | 0.917 | −47.0% | 11.0% | 76.3% | 2,629 |
| 1M | +466.6% | 19.71% | 0.923 | −48.1% | 0.8% | 71.7% | 116,003 |
| 10M | +421.7% | 18.69% | 0.883 | −48.6% | 0.5% | 69.9% | 3,370,048 |
| 100M | +240.8% | 13.56% | 0.757 | −45.5% | 13.5% | 29.6% | 25,339,477 |
| 1B | +87.3% | 6.73% | 0.852 | −21.1% | 66.0% | 4.1% | 54,651,133 |

### 2.4 Scenario 4 — ADV20 cap 10% + 20 bps slippage per side

| Capital | Cumulative | Annualized | Sharpe | MDD | Avg cash | Fill rate |
|---:|---:|---:|---:|---:|---:|---:|
| 100k | +241.5% | 13.58% | 0.776 | −49.2% | 13.3% | 76.9% |
| 1M | +345.0% | 16.74% | 0.810 | −50.8% | 0.8% | 71.8% |
| 10M | +371.1% | 17.44% | 0.834 | −50.1% | 0.5% | 70.2% |
| 30M | +367.9% | 17.35% | 0.844 | −49.8% | 2.8% | 54.2% |
| 100M | +239.8% | 13.53% | 0.754 | −45.9% | 13.4% | 29.8% |
| 300M | +160.4% | 10.43% | 0.749 | −35.9% | 35.8% | 12.7% |
| 1B | +88.0% | 6.76% | 0.858 | −21.1% | 66.1% | 4.1% |

## 3. Key observations

1. **Small-capital anomaly (model-conditional)**: at 100k–10M in Scenario 1
   the cumulative return (+385% to +529%) *exceeds* the frozen baseline
   (+318.7%) even though the participation cap barely binds. As documented in
   `EXECUTION_REALISM.md` §2.2, this is driven by the ADV-cap model rejecting
   orders (mostly sells of recently suspended holdings) when trailing 20-day
   ADV is unavailable — a conservative channel unrelated to capital size. It
   also makes Scenario 1 non-monotone at small capital. The curves should be
   read as "strategy under ADV-cap execution rules", not as a pure capacity
   curve.
2. **Where the cap starts to bind**: average order/ADV reaches 1% at ~5M and
   10% at ~100–300M. Fill rate falls from ~72% (≤10M) to 50% at 30M, 27.5% at
   100M, 12% at 300M and 4% at 1B.
3. **Return decay vs capital** (Scenario 1): annualized return is flat at
   ~20–21% up to 10M, ~18% at 50M, ~15% at 100M, ~11% at 300M, ~10% at 500M,
   ~7% at 1B. With 20 bps slippage the 1M–30M range is 16.7–17.4% annualized;
   with the Y=0.25 impact stress, 100M falls to 13.6%.
4. **Idle cash inflates Sharpe at large capital**: at 300M–1B in Scenario 1,
   37%–66% of NAV is cash; realized volatility drops from 21.5% to 8–14%, and
   Sharpe (0.81–0.90) is not comparable to the fully-invested baseline (0.80).
   Capacity conclusions should use annualized return per invested unit and cash
   weight; per invested unit stays ~18–21% in Scenario 1 because the remaining
   invested portfolio retains its edge.
5. **Capital utilization limit**: under a 1% participation cap, capital above
   ~50M–100M cannot be deployed without holding >30–60% cash; under a 10% cap,
   utilization stays >85% up to ~50M and falls below ~50% beyond 300M.
6. **Out-of-sample and realism limits**: all results are 2016–2025 exploratory
   estimates; the model has no opening-auction volume, no calibrated impact and
   no broker-level order-book simulation. The numbers answer "what would the
   strategy do under these explicit constraints", not "how much money can it
   absorb in reality".

## 4. Reproduce

```bash
QUANTLAB_DATA_DIR=... QUANTLAB_ARTIFACTS_DIR=... uv run quantlab phase32 run --groups exp8
```
