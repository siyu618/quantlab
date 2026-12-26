# Execution Realism & Slippage Stress Tests (Phase 3.2, Experiment 7)

Experiment 7 asks how much of the frozen Low Liquidity strategy's return
survives realistic trading constraints. All runs share the frozen Phase 3.1
configuration (SH+SZ research universe, listing ≥ 250 trading days, weekly
rebalance, close signal → next-open execution, top-30 equal weight, 1,000,000
CNY initial capital, commission 3 bp with 5 CNY minimum, historical sell stamp
duty and transfer fee, board lots, T+1, cash ≥ 0, theoretical limit prices,
delisting settlement at last close) and differ **only** in the execution model.

Artifacts: `artifacts/experiments/phase3_2/exp7_execution.json` + `exp7_execution.parquet`; run records under `artifacts/experiments/phase3_2/jobs/exp7_execution/` (32 runs, 0 failed).
Data version `dv_2718f96460ed`; implementation fingerprint `00971235acd51cdf`.

## 1. Models and configuration

| Model | Config fields | Meaning |
|---|---|---|
| M1 baseline | default (`fill_model=open_full`, `slippage_mode=bps`, `slippage_bps=5`, no impact) | frozen Phase 3.1 execution |
| M2 fixed slippage | `slippage_bps` ∈ {0,5,10,20,30,50,100,200,300,500,800,1200,2000} | adverse slippage per side on top of fees |
| M3 ADV20 participation | `fill_model=adv20_amount_cap`, `max_participation` ∈ {0.1%,0.5%,1%,2%,5%,10%} | cap each order at `participation × ADV20 amount`; ADV20 is the trailing 20-trading-day mean amount known strictly before the execution open, with missing/suspended days counted as zero turnover (conservative); residual orders are reduced/rejected and tracked |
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
| 5 bps (baseline) | 318.73% | 16.01% | 0.798 | -46.10% | 451,562 | 83.7% | 7.1% |
| 0 bps | 366.26% | 17.31% | 0.850 | -44.98% | 297,748 | 83.7% | 7.0% |
| 10 bps | 279.82% | 14.84% | 0.751 | -46.92% | 589,434 | 83.6% | 7.1% |
| 20 bps | 208.75% | 12.40% | 0.652 | -48.95% | 810,111 | 83.6% | 7.0% |
| 30 bps | 152.30% | 10.07% | 0.555 | -51.09% | 975,896 | 83.5% | 7.0% |
| 50 bps | 66.43% | 5.42% | 0.354 | -55.16% | 1,186,253 | 83.3% | 7.3% |
| 100 bps | -40.88% | -5.30% | -0.146 | -71.79% | 1,348,449 | 82.8% | 7.6% |
| 200 bps | -90.16% | -21.38% | -1.220 | -92.35% | 1,245,778 | 81.2% | 8.5% |

**Breakeven** (linear interpolation through the measured curve): additional fixed
slippage that reduces cumulative return to zero ≈ **80.95 bps per side** (bracket 50–100 bps); on an annualized-return basis ≈ **75.28 bps per side**. At 100 bps/side the strategy loses money; at 50 bps/side the cumulative return drops from +318.7% to +66.4% and the Sharpe from 0.80 to 0.35. The fixed-cost "breakeven" is a scenario statistic, not a real market-impact estimate.

### 2.2 ADV20 participation cap (M3)

| Participation cap | Cumulative | Annualized | Sharpe | MDD | Fill rate (shares) | Partial fill rate | Reject rate | Avg order/ADV | Avg cash weight | Reduced orders | Rejected orders |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.1% | 252.18% | 13.95% | 0.829 | -39.46% | 28.0% | 63.2% | 5.2% | 0.077% | 20.9% | 13226 | 357 |
| 0.5% | 442.46% | 19.17% | 0.931 | -46.10% | 66.6% | 23.0% | 5.9% | 0.214% | 3.4% | 3614 | 5 |
| 1% | 397.17% | 18.09% | 0.881 | -46.01% | 80.8% | 5.4% | 6.7% | 0.266% | 1.5% | 560 | 3 |
| 2% | 357.26% | 17.07% | 0.840 | -45.87% | 83.0% | 1.8% | 6.8% | 0.272% | 1.2% | 29 | 3 |
| 5% | 342.36% | 16.67% | 0.824 | -45.97% | 83.2% | 1.6% | 7.1% | 0.274% | 1.2% | 9 | 3 |
| 10% | 333.11% | 16.42% | 0.814 | -46.04% | 83.1% | 1.6% | 6.9% | 0.271% | 1.3% | 5 | 3 |

**Interpretation.** At 1,000,000 CNY the average order is only ~0.27% of ADV20, so the 10% participation cap barely binds (5 reduced / 3 rejected orders); the mild difference from the baseline (+333.1% vs +318.7%) comes from reduced sizes of stocks whose trailing 20-day ADV is lowered by recent missing/suspension days. At a 0.5% cap the model becomes binding and returns rise to +442.5% (ann 19.2%, cash 3.4%), while at 0.1% cap it binds heavily (13,226 reduced, 357 rejected; fill rate 28.0%, cash 20.9%) and cumulative return falls to +252.2% (ann 13.9%, Sharpe 0.83). The cap path is not monotone in the cap parameter because reduced/partial fills change which stocks and resumption-day trades are executed; these are model-conditional results. The earlier implementation bug that rejected 520 orders when trailing ADV was NaN is fixed (missing days now count as zero turnover); see `PHASE3_2_REVIEW.md` P1-4.

### 2.3 Square-root impact stress (M4)

`impact = Y × sigma20 × sqrt(order_value / ADV20)`, adverse to the trade.

| Y | Cumulative | Annualized | Sharpe | MDD | Total impact cost (CNY) | Log-return loss vs baseline | Avg order/ADV | Avg cash weight |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.0 | 318.73% | 16.01% | 0.798 | -46.10% | 0 | 0.000 | — | 1.3% |
| 0.1 | 308.27% | 15.71% | 0.786 | -46.20% | 44,437 | -0.025 | 0.316% | 1.3% |
| 0.25 | 294.57% | 15.30% | 0.770 | -46.40% | 107,849 | -0.059 | 0.311% | 1.3% |
| 0.5 | 271.71% | 14.59% | 0.741 | -46.78% | 204,163 | -0.119 | 0.304% | 1.3% |
| 1.0 | 228.80% | 13.14% | 0.683 | -47.67% | 365,250 | -0.242 | 0.288% | 1.3% |
| 2.0 | 165.56% | 10.66% | 0.580 | -49.29% | 604,668 | -0.455 | 0.264% | 1.4% |

At 1M CNY the average order is ~0.3% of ADV20 and sigma20 is ~2–3%/day, so impact is modest for any plausible Y at this size; the stress curve shows how the edge erodes if impact is much larger than the sqrt formula implies or if capital scales (Experiment 8). The formula is a **stress-test assumption with no calibration data** — it is not a claim about real market impact.

### 2.4 Conservative open and delay / split (M5, M6)

| Scenario | Cumulative | Annualized | Sharpe | MDD | Fill rate | Reject rate | Avg exec lag (trading days) | Expired residual orders |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Conservative open (prior-volume cap 10%) | 330.80% | 16.35% | 0.812 | -46.10% | 83.4% | 7.1% | 1.00 | 0 |
| M5 + ADV20 cap 10% | 337.91% | 16.55% | 0.820 | -46.04% | 83.2% | 6.9% | 1.00 | 0 |
| Delay 1 day | 337.78% | 16.55% | 0.820 | -47.88% | 88.5% | 5.9% | 2.00 | 0 |
| Delay 2 days | 278.67% | 14.81% | 0.752 | -50.14% | 88.8% | 5.6% | 3.00 | 0 |
| Split 2 days | 311.42% | 15.80% | 0.793 | -47.18% | 81.1% | 7.7% | 1.48 | 2694 |
| Split 3 days | 284.80% | 15.00% | 0.762 | -48.42% | 77.7% | 8.4% | 1.96 | 2627 |
| Split 5 days | 263.01% | 14.31% | 0.735 | -49.69% | 74.7% | 9.7% | 2.91 | 2325 |

- Conservative open: very few orders are capped by the prior-day-volume rule at 1M CNY; no opening limit-up/limit-down block triggered because the open-price limit check only rejects when the open is exactly at the theoretical limit price. **The absence of opening-auction volume data remains a data gap**; the cap is only a proxy.
- Delaying execution by 1 day slightly improves the result; delaying by 2 days reduces annualized return. Splitting over 2/3/5 days reduces cumulative return and raises the reject rate; expired residuals are recorded.

## 3. Reading the results
1. **Costs matter a lot**: the strategy earns +318.7% at 5 bps/side, but the edge is gone by ~81 bps/side (fixed-slippage breakeven). Low-liquidity executions plausibly incur material slippage/impact, so this is a first-order falsification check.
2. **Participation caps**: at 1M CNY the 10% cap barely binds (~0.27% of ADV) and the strategy remains profitable; at a 0.1% cap it binds heavily and cumulative return drops to +252.2% (ann 13.95%, cash 20.9%). The cap path is model-conditional and non-monotone in the cap parameter.
3. **Resumption sensitivity**: returns are sensitive to trading on suspension-resumption days (Experiment 6 control E and the ADV-cap path); any real implementation faces unfillable orders / price limits on those days.
4. **Order-size realism**: the model assumes fills at the open with slippage independent of size (M1/M2), or a participation cap / sqrt impact stress (M3/M4). Without opening-auction volume or calibrated impact data, these are scenario analyses, not estimates of real execution costs.

## 4. Reproduce

```bash
QUANTLAB_DATA_DIR=... QUANTLAB_ARTIFACTS_DIR=... uv run quantlab phase32 run --groups exp7 --force
```
