# Execution Realism & Slippage Stress Tests (Phase 3.2, Experiment 7)

Experiment 7 asks how much of the frozen Low Liquidity strategy's return
survives realistic trading constraints. All runs share the frozen Phase 3.1
configuration (SH+SZ research universe, listing ≥ 250 trading days, weekly
rebalance, close signal → next-open execution, top-30 equal weight, 1,000,000
CNY initial capital, commission 3 bp with 5 CNY minimum, historical sell stamp
duty and transfer fee, board lots, T+1, cash ≥ 0, theoretical limit prices,
delisting settlement at last close) and differ **only** in the execution model.

Artifacts: `artifacts/experiments/phase3_2/exp7_execution.json` +
`exp7_execution.parquet`; run records under
`artifacts/experiments/phase3_2/jobs/exp7_execution/` (32 runs, 0 failed).
Data version `dv_2718f96460ed`; implementation fingerprint `9cde6780eca359d2`.

## 1. Models and configuration

| Model | Config fields | Meaning |
|---|---|---|
| M1 baseline | default (`fill_model=open_full`, `slippage_mode=bps`, `slippage_bps=5`, no impact) | frozen Phase 3.1 execution |
| M2 fixed slippage | `slippage_bps` ∈ {0,5,10,20,30,50,100,200,300,500,800,1200,2000} | adverse slippage per side on top of fees |
| M3 ADV20 participation | `fill_model=adv20_amount_cap`, `max_participation` ∈ {0.1%,0.5%,1%,2%,5%,10%} | cap each order at `participation × ADV20 amount`, where ADV20 is the trailing 20-trading-day mean amount known strictly before the execution open; residual is reduced/rejected and tracked |
| M4 sqrt impact stress | `impact_model=sqrt`, `impact_y` ∈ {0,0.1,0.25,0.5,1,2} | `impact = Y × sigma20 × sqrt(order_value / ADV20)` applied as an adverse execution fraction; `sigma20` is trailing 20-day return volatility; **stress-test assumption, not calibrated** |
| M5 conservative open | `conservative_open=true` + prior-day volume × participation cap; open at theoretical limit-up blocks buys, limit-down blocks sells; invalid opening prices are unfillable; full-day volume is never treated as opening-auction capacity | no opening-auction volume data exists in the warehouse |
| M6 delay/split | `execution_schedule` ∈ {delay_1, delay_2, split_2, split_3, split_5} | delay executes at the open 1/2 trading days later; split trades 1/N per day over N opens; unfinished residuals expire and are recorded; new rebalance plans supersede old tranches |

Order checks (`execution/rules.py`, `portfolio/engine.py`) use only information
available at the execution open: signal-date close/amount, prior-day
volume, trailing ADV/volatility strictly before the open, known ST intervals,
theoretical limit prices and corporate actions. There is no look-ahead.

## 2. Results (real 2016-01-01 .. 2025-12-31 data)

### 2.1 Fixed slippage (M2, bps per side) and breakeven

| Scenario | Cumulative | Annualized | Sharpe | MDD | Total costs (CNY) | Fill rate (shares) | Reject rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0 bps | +366.26% | 17.31% | 0.850 | −44.98% | 297,748 | 83.7% | 7.0% |
| 5 bps (baseline) | +318.73% | 16.01% | 0.798 | −46.10% | 451,562 | 83.7% | 7.1% |
| 10 bps | +279.82% | 14.84% | 0.751 | −46.92% | 589,434 | 83.6% | 7.1% |
| 20 bps | +208.75% | 12.40% | 0.652 | −48.95% | 810,111 | 83.6% | 7.0% |
| 30 bps | +152.30% | 10.07% | 0.555 | −51.09% | 975,896 | 83.5% | 7.0% |
| 50 bps | +66.43% | 5.42% | 0.354 | −55.16% | 1,186,253 | 83.3% | 7.3% |
| 100 bps | −40.88% | −5.30% | −0.146 | −71.79% | 1,348,449 | 82.8% | 7.6% |
| 200 bps | −90.16% | −21.38% | −1.220 | −92.35% | 1,245,778 | 81.2% | 8.5% |

**Breakeven** (linear interpolation through the measured curve): additional
fixed slippage that reduces cumulative return to zero ≈ **80.95 bps per side**
(bracket 50–100 bps); on an annualized-return basis ≈ **75.28 bps per side**.
At 100 bps/side the strategy loses money; at 50 bps/side the cumulative return
drops from +318.7% to +66.4% and the Sharpe from 0.80 to 0.35. The fixed-cost
"breakeven" is a scenario statistic, not a real market-impact estimate.

### 2.2 ADV20 participation cap (M3)

| Participation cap | Cumulative | Annualized | Sharpe | MDD | Fill rate (shares) | Partial fill rate | Reject rate | Avg order/ADV | Avg cash weight |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.1% | +269.62% | 14.52% | 0.836 | −42.58% | 27.4% | 59.7% | 8.8% | 0.076% | 18.0% |
| 0.5% | +523.85% | 20.91% | 0.978 | −47.42% | 59.1% | 21.8% | 12.5% | 0.214% | 2.4% |
| 1% | +515.02% | 20.73% | 0.963 | −47.49% | 70.1% | 5.7% | 14.6% | 0.266% | 1.0% |
| 2% | +513.26% | 20.69% | 0.960 | −47.51% | 71.6% | 2.5% | 14.8% | 0.273% | 0.8% |
| 5% | +505.88% | 20.54% | 0.955 | −47.60% | 71.7% | 2.4% | 14.8% | 0.272% | 0.8% |
| 10% | +502.08% | 20.46% | 0.952 | −47.75% | 71.7% | 2.4% | 14.8% | 0.274% | 0.8% |

**Interpretation caveat (important).** At 1,000,000 CNY the average order is
only ~0.27% of ADV, so the participation cap almost never binds (4–13 reduced
orders out of ~15,000). Yet the 0.5%–10% rows earn +502% to +524% versus
+318.7% for the baseline. The entire difference comes from a **second effect**
inside the ADV-cap path: when trailing 20-day ADV is unavailable (NaN because
the stock had no bar in the previous 20 trading days), the model has no known
liquidity and rejects the order (`liquidity` reason, 520 orders; the dedicated
`adv_cap_rejected_orders` counter stays 0 because the rejection happens on the
missing-ADV branch). These missing-ADV orders are mostly **sells of holdings
that were recently suspended** (a sell at the resumption open cannot be sized
by ADV20). Blocking those resumption-day trades raises the 2025 return from
+64.9% to +115.5% and the full-period cumulative return by ~+183 pp.

Consequences:

1. The ADV participation-cap model is conservative in fill terms (fill rate
   83.7% → 71.7%; reject rate 7.1% → 14.8%) but **not** conservative in return
   terms at small capital, because the rejection channel removes some
   resumption-day trades. The strategy's return is sensitive to
   suspension/resumption trading (see also Experiment 6 control E and the
   conservative-open result).
2. Capacity statements in `STRATEGY_CAPACITY.md` are model-conditional and
   inherit this channel; they must be read together with this section.
3. This is a model/diagnostic limitation, not an accounting error; it is
   tracked as a review finding in `PHASE3_2_REVIEW.md`.

### 2.3 Square-root impact stress (M4)

`impact = Y × sigma20 × sqrt(order_value / ADV20)`, adverse to the trade.

| Y | Cumulative | Annualized | Sharpe | MDD | Total impact cost (CNY) | Log-return loss vs baseline |
|---:|---:|---:|---:|---:|---:|---:|
| 0.0 | +318.73% | 16.01% | 0.798 | −46.10% | 0 | 0.000 |
| 0.1 | +308.40% | 15.71% | 0.786 | −46.18% | 43,055 | −0.025 |
| 0.25 | +295.53% | 15.33% | 0.771 | −46.37% | 104,711 | −0.057 |
| 0.5 | +272.86% | 14.62% | 0.743 | −46.76% | 198,209 | −0.116 |
| 1.0 | +231.08% | 13.22% | 0.686 | −47.60% | 356,341 | −0.235 |
| 2.0 | +169.15% | 10.81% | 0.586 | −49.13% | 593,094 | −0.442 |

At 1M CNY the average order is ~0.3% of ADV and sigma20 ~2–3%/day, so impact
is modest for any plausible Y at this size; the stress curve shows how the
edge erodes if impact is much larger than the sqrt formula implies or if
capital scales (Experiment 8). The formula is a **stress-test assumption with
no calibration data** — it is not a claim about real market impact.

### 2.4 Conservative open and delay / split (M5, M6)

| Scenario | Cumulative | Annualized | Sharpe | MDD | Fill rate | Reject rate | Avg exec lag (trading days) | Expired residual orders |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Conservative open (prior-volume cap 10%) | +330.80% | 16.35% | 0.812 | −46.10% | 83.4% | 7.1% | 1.00 | 0 |
| M5 + ADV20 cap 10% | +330.80% | 16.35% | 0.812 | −46.10% | 83.4% | 7.1% | 1.00 | 0 |
| Delay 1 day | +337.78% | 16.55% | 0.820 | −47.88% | 88.5% | 5.9% | 2.00 | 0 |
| Delay 2 days | +278.67% | 14.81% | 0.752 | −50.14% | 88.8% | 5.6% | 3.00 | 0 |
| Split 2 days | +311.42% | 15.80% | 0.793 | −47.18% | 81.1% | 7.7% | 1.48 | 2,694 |
| Split 3 days | +284.80% | 15.00% | 0.762 | −48.42% | 77.7% | 8.4% | 1.96 | 2,627 |
| Split 5 days | +263.01% | 14.31% | 0.735 | −49.69% | 74.7% | 9.7% | 2.91 | 2,325 |

- Conservative open: only 10 orders were capped by the prior-day-volume rule
  (low-liquidity holdings trade far below 10% of prior-day volume at 1M), and
  no opening limit-up/limit-down block triggered because the open-price limit
  check only rejects when the open is exactly at the theoretical limit price.
  Result is essentially the baseline (+330.8% vs +318.7% is the small
  re-sizing effect of those 10 orders). **The absence of opening-auction volume
  data remains a data gap**; the cap is only a proxy.
- Delaying execution by 1 day slightly *improves* the result (+337.8%);
  delaying by 2 days costs 13 pp annualized. Splitting over 2/3/5 days
  monotonically reduces cumulative return by 7/34/56 pp and raises the reject
  rate; expired residuals (orders that never filled before expiry) are 2.3–2.7k
  orders over 2016–2025.

## 3. Reading the results

1. **Costs matter a lot**: the strategy earns +318.7% at 5 bps/side, but the
   edge is gone by ~81 bps/side (fixed-slippage breakeven). Low-liquidity
   executions plausibly incur material slippage/impact, so this is a first-order
   falsification check.
2. **Scale-free checks at 1M**: impact (Y ≤ 0.5) and participation caps (when
   they actually bind, e.g. 0.1%) still leave positive annualized returns
   (10–15%), but with higher cash weight and lower fill rates.
3. **Resumption sensitivity**: the ADV-cap path's missing-ADV rejection
   channel and Experiment 6 control E show that returns are sensitive to
   trading on suspension-resumption days. Any real implementation faces
   unfillable orders / price limits on those days; the baseline open_full
   assumption is optimistic on exactly these names.
4. **Order-size realism**: the model assumes fills at the open with slippage
   independent of size (M1/M2), or a participation cap / sqrt impact stress
   (M3/M4). Without opening-auction volume or calibrated impact data, these are
   scenario analyses, not estimates of real execution costs.

## 4. Reproduce

```bash
QUANTLAB_DATA_DIR=... QUANTLAB_ARTIFACTS_DIR=... uv run quantlab phase32 run --groups exp7
uv run python /tmp/sum_exp7.py   # or inspect exp7_execution.json
```
