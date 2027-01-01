# Acceptance C — Unadapted Amount-Surprise Factor

## 1. Question and research stage

Question: does a previously unregistered, generic amount-surprise factor have cross-sectional predictive power and an investable premium after costs in A shares? This is an exploratory historical study over 2016-01-01 through 2025-12-31; the period was already viewed in earlier QuantLab work and is not an independent out-of-sample or prospective holdout. Not investment advice.

## 2. Frozen hypothesis

Before evaluation, I froze H1: higher current trading-amount surprise predicts higher next-5-trading-day total-return-adjusted return, so the high-surprise side should outperform the low-surprise side. The null is no cross-sectional relation and no net excess return after controls and costs. The opposite-sign low-surprise portfolio is a control, not a post-hoc replacement of H1.

## 3. Factor mathematics and dynamic construction

The factor is

\[
AS20_t = \frac{amount_t}{\frac{1}{20}\sum_{k=1}^{20}amount_{t-k}}-1.
\]

The exact unregistered generic expression is:

```text
subtract(divide(amount, rolling_mean(lag(amount, 1), 20)), 1)
```

`amount` is raw CNY turnover available at close t; `lag(amount,1)` excludes the current day from the trailing 20-day mean. Construction evidence is in `artifacts/research/acceptance_C_amount_surprise20/metrics/factor_evaluate_primary.json`: `factor_id` is null, `existing_factors` is empty, functions are `divide`, `lag`, `rolling_mean`, `subtract`, and expression hash is `eac5f8e244adf25a`. CLI validation returned `valid=true` and canonical AST `add(divide(amount, rolling_mean(lag(amount, n=1), window=20)), -1)`. No platform source or task-specific code was used.

## 4. Data source and coverage

The warehouse is QuantLab real data, `data_version=dv_3d1780008440`, with `stock_bars`, adjusted-action datasets, trade calendar, status data and PIT reference data. The factor evaluator reported 2,430 dates, 9,107,799 eligible stock-days, 8,968,064 valid factor stock-days, 3,286.21 mean valid names/date, coverage 98.4658%, and missing ratio 1.5342%. Date coverage was 100%.

## 5. PIT universe and cleaning

The research and backtest universe used SH/SZ, excluded known ST, suspension, zero-volume rows and listing age below 250 trading days, with `st_mode=research` (unknown SH/BJ ST status is retained as unknown). Missing bars/quotes were not filled; rolling expressions used trailing finite observations only. Delisted names are represented where bars exist and are settled at last close by the engine, but the audit records a survivorship/delisting data-quality failure because 253 2016+ delisted symbols have zero float-share coverage. Historical limit-price, opening-auction volume and calibrated impact data are unavailable. PIT CSRC industry snapshots start 2015-01-30 and are sparse earlier.

## 6. Method and execution

Signals were computed after close t and backtests filled at next open, weekly rebalance, equal-weight Top30, 100-share lots, long-only, max weight 10%, 1% cash buffer, T+1/board-lot rules, theoretical limit model and last-close delisting settlement. Signal prices/returns use total-return-adjusted close data; execution uses raw prices and separate dividends. Costs were 0.03% commission with CNY 5 minimum, historical stamp duty, historical transfer fee, 5 bps slippage, cost multiplier 1. Benchmarks were theoretical equal-weight, CSI500 price index and seeded random Top30.

## 7. Core high-side backtest metrics

The primary high-AS20 run is experiment `acceptance_C_amount_surprise20__baseline` (plan hash `ee01b6ba6eb43be6`). It produced annual return −36.0650%, annual volatility 22.9930%, Sharpe −1.8275, Sortino −2.3467, Calmar −0.3655, cumulative return −98.6611%, max drawdown −98.6626%, final NAV CNY 13,389.45 from CNY 1,000,000, 18,462 trades, annualized turnover 78.2449, and total costs CNY 228,673.75. The theoretical EW benchmark cumulative return was +56.93095% (annualized +4.78418%, Sharpe 0.3141); CSI500 cumulative return was −1.96888% (annualized −0.2060%, Sharpe 0.1040); random Top30 cumulative return was −68.1621% (annualized −11.1917%, Sharpe −0.3963).

## 8. IC, Rank IC, ICIR and decay

For weekly signal dates and execution-aware forward labels, primary 5-day mean IC was −0.02975 (HAC t −8.83, ICIR −0.3560) and mean Rank IC was −0.03306 (HAC t −7.93, Rank-ICIR −0.3499). Horizon decay for mean Rank IC was: 1 day −0.00351 (HAC t −0.71), 2 days −0.02729 (−6.57), 5 days −0.03306 (−7.93), 10 days −0.03190 (−7.04), 20 days −0.03292 (−7.09), 40 days −0.03052 (−5.92), and 60 days −0.02854 (−5.90). Thus the observed relation is persistently opposite to frozen H1 after day 1.

## 9. Quantiles, theoretical long-short and monotonicity

The 5-group theoretical frictionless weekly results had annualized returns [8.0112%, 12.0230%, 12.9015%, 10.7186%, −5.3587%] from lowest to highest AS20. The low-minus-high spread was +0.26095% mean weekly, HAC t 4.48, with non-monotonic ordering; monotonicity was not established. This is a theoretical group/long-short diagnostic, not an executable short portfolio and excludes costs/lots.

## 10. Turnover and NAV artifact/chart

Top30 high-side mean one-way turnover was 96.7124% per weekly rebalance (median 96.6667%, 511 rebalances). The saved standalone report contains the NAV series and interactive chart at `artifacts/research/phase4_1/acceptance_C_amount_surprise20/report/report.html`; the machine-readable NAV/report is `report/report.json`. Capacity diagnostics are model-conditional only: average daily traded notional CNY 53,490, average daily turnover ratio 0.21365, maximum daily traded notional CNY 1,445,911.

## 11. Annual and drawdown behavior

High-side annual returns were negative every year: 2016 −35.19%, 2017 −41.47%, 2018 −62.45%, 2019 −42.82%, 2020 −45.75%, 2021 −27.31%, 2022 −24.79%, 2023 −19.57%, 2024 −21.88%, 2025 −11.81%. The max drawdown was −98.6626%.

## 12. Cost impact

The high-side run incurred CNY 228,673.75 total costs over 18,462 trades; the engine’s cost attribution fields for commission/stamp/slippage were not separately populated in the report, so no fabricated decomposition is given. High turnover (78.24 annualized) and next-open execution make the result particularly cost-sensitive. The low-side control had CNY 426,428.94 costs and 85.16 annualized turnover.

## 13. Controls

The opposite-sign low-AS20 Top30 weekly control (`acceptance_C_amount_surprise20_low_control__baseline`) also failed: cumulative return −84.8658%, annualized return −17.7835%, volatility 22.9288%, Sharpe −0.7376, Sortino −0.9242, Calmar −0.2031, max drawdown −87.5409%, final NAV CNY 151,341.99, 26,647 trades, annualized turnover 85.1579%, costs CNY 426,428.94. It lagged theoretical EW by −24.5780 percentage points annualized. This does not rescue either sign as investable.

## 14. Correlations and neutralization

The factor had mean cross-sectional Pearson correlation −0.0147 and rank correlation −0.0413 with registered `amount_mean_20`, and mean Pearson 0.9892/rank 0.9921 with registered `volume_ratio_20`; with `price_volume_corr_20`, mean Pearson 0.0952 and rank −0.0102. This documents both distinctness from the amount-mean proxy and strong overlap with a volume-ratio concept. PIT rank-OLS neutralization by `log_market_cap` plus industry reduced 5-day mean IC to −0.01473 (HAC t −4.64, ICIR −0.1923) and Rank IC to −0.03081 (HAC t −8.23, Rank-ICIR −0.3571); 510 weekly dates remained. The PIT limitation on industry and estimated delisted floats applies.

## 15. Robustness

Pre-specified generic lookback variants were evaluated without changing the factor family or using 2026 data. AS10 coverage was 99.2263%, mean 5-day Rank IC −0.02522 (HAC t −6.57), turnover 98.6667%, look-ahead PASS. AS60 coverage was 95.5495%, mean 5-day Rank IC −0.04870 (HAC t −9.24), turnover 88.8627%, look-ahead PASS. Both variants reinforce the negative association. Only the frozen AS20 was backtested; no claim is made that the AS10/AS60 diagnostics are executable net portfolios.

## 16. Biases, failed checks and limitations

The platform’s truncation test passed (cutoff 2020-12-29, max absolute feature difference 0, 1,485 rows compared). Workspace validation passed with zero errors/warnings, and cache reproduction was `IDENTICAL`. Audit and bias-check both returned FAIL: survivorship and delisting data alignment are failures; reproducibility was initially inconclusive until cache verification (no independent full recompute); selection, PIT availability, liquidity, capacity, missing data, tradability and exploratory/data-snooping checks remain warnings. The 2016–2025 sample is viewed historical data, not OOS. ST history is SZSE-only; SH/BJ unknown status remains in research mode. Float shares for 2016+ delisted SH/SZ names are estimated/absent rather than official. No synthetic data, broker, live order or prospective shadow record was used.

## 17. Significance and multiple testing

The primary neutralized Rank IC had HAC t −8.23 and the backtest report’s BH-FDR record lists two tests with one finite significant result at q≤0.05. These are in-sample exploratory statistics with overlapping forward labels and viewed history; they do not establish independent alpha. Lookback variants and the opposite sign are retained as controls/robustness, not cherry-picked successes. Theoretical long-short spread significance is not a tradability claim.

## 18. Conclusion and uncertainty

H1 is rejected in this sample: high amount surprise is associated with lower, not higher, next-5-day returns, and the high-side portfolio loses almost all capital after costs. The opposite sign also loses substantially, so there is no evidence of a robust investable AS20 premium. The negative cross-sectional association is consistent across neutralization and AS10/AS60 diagnostics, but survivorship/delisting and PIT-status gaps, high turnover, missing calibrated impact and historical in-sample exposure materially limit inference. Not investment advice.

## 19. Reproduction commands

```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$PWD/artifacts
uv run quantlab factor validate --expression 'subtract(divide(amount, rolling_mean(lag(amount, 1), 20)), 1)' --json
uv run quantlab factor evaluate --expression 'subtract(divide(amount, rolling_mean(lag(amount, 1), 20)), 1)' --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --top-n 30 --direction descending --min-names 30 --warmup-days 400 --check-lookahead --output artifacts/research/acceptance_C_amount_surprise20/metrics/factor_evaluate_primary.json --json
uv run quantlab lab backtest run --expression 'subtract(divide(amount, rolling_mean(lag(amount, 1), 20)), 1)' --research-id acceptance_C_amount_surprise20 --start 2016-01-01 --end 2025-12-31 --warmup-days 400 --horizon 5 --direction descending --top-n 30 --rebalance weekly --neutralize log_market_cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --min-listing-days 250 --st-mode research --commission-rate 0.0003 --min-commission 5 --slippage-bps 5 --cost-multiplier 1 --max-weight 0.1 --cash-buffer 0.01 --attribution --json
uv run quantlab lab quality validate --id acceptance_C_amount_surprise20 --json
uv run quantlab lab quality audit --id acceptance_C_amount_surprise20 --json
uv run quantlab lab quality bias-check --id acceptance_C_amount_surprise20 --json
uv run quantlab lab experiment reproduce acceptance_C_amount_surprise20__baseline --mode cache_verification --json
```

## 20. Evidence index

Primary research artifacts are under `artifacts/research/acceptance_C_amount_surprise20/`; the generated backtest report/NAV chart is under `artifacts/research/phase4_1/acceptance_C_amount_surprise20/report/`. The opposite-sign control is under `artifacts/research/phase4_1/acceptance_C_amount_surprise20_low_control/`. Data version is `dv_3d1780008440`; primary expression hash is `eac5f8e244adf25a`; primary experiment id is `acceptance_C_amount_surprise20__baseline`. All outputs are real-data artifacts and no production data or platform source was modified.
