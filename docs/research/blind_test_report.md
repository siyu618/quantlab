# Independent Blind Test Report — Generic Research Engine (Phase 4.1, Round 2)

- **Reviewer context**: independent-context blind acceptance reviewer (round 2, after platform review fixes; not involved in platform development; worked only from repository docs/CLI/observed artifacts; did not consult prior development chat).
- **Research ID**: `blind_test_r2_overnight_intraday` (brand-new Research Spec V2, generic engine; no Python module, no source edit).
- **Spec path**: `configs/research/v2/blind_test_r2_overnight_intraday.yaml` (new file; the only repository source/config addition besides this report).
- **Stage**: **EXPLORATORY** — 2016–2025 and 2019-07..2025-12 history was already viewed in earlier phases; no pristine holdout, no true OOS/prospective claim; true prospective shadow records = 0. Not investment advice.
- **Data version**: `dv_2718f96460ed` (confirmed via `uv run quantlab data status --json`; warehouse `/Users/zhiyutian/quantlab/data`, read-only).
- **Spec hash**: `f2ddd7cfca79f882` · **Plan hash**: `467c4118db71a194`
- **Run ID**: `run_blind_test_r2_overnight_intraday_20261228T083040Z_a25504` · **Status**: `COMPLETED`
- **Experiments**: 20 (10 variants × 2 periods), 68 plan nodes, 118 parameter bindings; budget 20/24 experiments, 20/60 backtests, 0 duplicates, 0 unrun.
- **Elapsed / peak memory**: engine elapsed 182.266 s; wall 185.17 s (`/usr/bin/time -l`); engine peak memory 14,620.06 MB; process max RSS 15,330,246,656 bytes (14,620.3 MiB). Domain timings (s): analytics 47.162, benchmarks 50.040, experiments 48.955, data/panel 12.385, validation 3.252, features 2.893, universe 0.730, transforms 0.392.
- **Reports**:
  - `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_r2_overnight_intraday/report/report.html`
  - `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_r2_overnight_intraday/report/report.md`
  - `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_r2_overnight_intraday/report/report.json`
- **Study artifacts**: `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_r2_overnight_intraday/{plan.json,experiments.json,run_summary.json}`; raw node payloads under `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/artifacts/{analytics,validation,...}` (artifact IDs in `run_summary.json`).

## 1. Question, hypothesis, null, rationale (pre-registered in the spec before run)

- **Question**: Among liquid SH/SZ main-board and ChiNext stocks above a price floor, does the trailing 20-day cross-sectional spread between average overnight returns (open vs prior close) and average intraday returns (close vs same-day open) predict subsequent cross-sectional returns — with the overnight-gap sentiment/attention hypothesis predicting that high overnight-minus-intraday returns precede lower future returns — and does any relation survive PIT market-cap, liquidity, volatility and CSRC industry neutralisation as well as window, portfolio and liquidity parameter sensitivity?
- **H1** (primary statistical hypothesis): a high trailing 20-day overnight-minus-intraday mean return spread (`tug_20`) predicts lower subsequent 5-day returns (negative Rank IC), consistent with overnight-gap retail sentiment/attention overpricing and subsequent reversal.
- **H2**: the negative relation survives PIT `log_market_cap`, `amount_mean_20` and CSRC industry neutralisation and remains incremental after adding `volatility_20` (i.e. is not merely the low-volatility anomaly).
- **H3**: a low-tug long-only equal-weight top30 weekly portfolio is robust across 20/60-day windows, top_n 15/30 and liquidity floors 20m/50m and differs from the overnight-only and intraday-only component controls and matched-random controls after costs.
- **Null (H0)**: the overnight-minus-intraday return spread has zero cross-sectional Rank IC after size/liquidity/industry/volatility controls, and a low-tug long-only portfolio earns no significant net excess return after costs relative to theoretical EW, index and matched-random benchmarks and component controls.
- **Economic rationale**: overnight and intraday returns are shaped by different investor clienteles and information flows: overnight gaps absorb after-hours news and opening retail attention/sentiment, while intraday returns reflect continuous institutional trading and liquidity provision. Sentiment-driven overnight price pressure can overprice stocks, so stocks whose recent gains are concentrated overnight relative to intraday may subsequently reverse. This open-to-open vs open-to-close decomposition is a different construct from low volatility (003), price-volume correlation (004), Amihud illiquidity (005), reversal+momentum (006), low amount (001), single vs multi-factor (002) and the archived round-1 upside/downside volatility asymmetry (which uses signed semivariances of close-to-close returns, not the open/close decomposition). Price, liquidity and board floors reduce microstructure/shell noise; PIT size/liquidity/volatility/industry controls and component-leg controls test independence.

**Specification highlights actually compiled and executed**
- Composite factor expression (inline string expressions; feature names cannot reference earlier features): `tug_20 = subtract(rolling_mean(subtract(divide(adj_open, lag(close, 1)), 1), 20), rolling_mean(subtract(divide(close, adj_open), 1), 20))`; analogous `tug_60`; component legs `overnight_20 = rolling_mean(subtract(divide(adj_open, lag(close, 1)), 1), 20)` and `intraday_20 = rolling_mean(subtract(divide(close, adj_open), 1), 20)`. Adjusted `close`/`adj_open` total-return fields avoid dividend/split leaks; all operators are trailing-only.
- Transformations (PIT cross-sectional, per signal date): `neutralize` on `[log_market_cap, amount_mean_20, industry]` + `include_industry: true` (style-neutral `tug_20_style`, `tug_60_style`, component legs); `market_cap_neutralize` (`tug_20_cap_neutral`); `industry_neutralize` (`tug_20_industry_neutral`); `neutralize` with `[log_market_cap, amount_mean_20, volatility_20, industry]` (`tug_20_style_vol`, incremental-over-low-vol control); `rank: true`, `min_names: 50`.
- New universe filters (engine-supported, beyond default SH+SZ/exclude_st/min_listing_days=250): `boards: [main, chinext]`, `min_price: 5.0`, `min_avg_amount_20: 20,000,000.0`; `exclude_suspended`, `exclude_zero_volume`, `st_mode: research`. No selection-layer `min_market_cap`/`max_market_cap` mask was used, so theoretical EW and its cross-validation share the engine universe. Mean eligible names in window = 2,753.5 (2016 mean 2,325.9; 2025 mean 3,781.2).
- Portfolio/execution: top_n 30, equal weight, weekly rebalance, max_weight 0.10, cash_buffer 0.01, next-open execution (`lag_days: 1`), board lots/T+1, commission 0.0003/min 5, historical stamp duty (sell) & transfer fee, slippage 5 bps, delisted policy `settle_last_close` (haircut 0.0).
- Experiments: `parameter_sensitivity`, baseline `tug_20_style` (`ascending` = long lowest spread), plus 9 named variations: `tug_20_raw`, `tug_20_cap_neutral`, `tug_20_industry_neutral`, `tug_20_style_vol`, `tug_60_style` (window), `overnight_20_style` / `intraday_20_style` (component controls), `tug_20_top15` (portfolio sensitivity), `tug_20_liquid50m` (universe `min_avg_amount_20` 50m); periods full 2016-01-01..2025-12-31 and aligned 2019-07-08..2025-12-31.
- Benchmarks/controls: `theoretical_equal_weight`, `csi500`, `random_top_n` (30, seed 0), `deterministic_nearest_match` (match vars market_cap/industry/amount_mean_20, target_feature `tug_20`, max_distance 0.25, top_n 30, seed 0), `randomized_matched_sampling` seeds 0 and 1 (same matching params, `sampling: random_eligible`).
- Statistics: rank_ic, ic, icir, hac_t, quantile_analysis, multiple_testing, bootstrap, permutation_test. Attribution enabled (style controls log_market_cap, log_float_market_cap, amount_mean_20, volatility_20, momentum_20, reversal_20; industry true; rolling_months 12). Quality gates `[all]`; truncation test true; purge/embargo configured (walk_forward disabled). Reporting html/markdown/json with EXPLORATORY caveat in `reporting.note`; structured acceptance/rejection criteria pre-registered.

## 2. Exact CLI commands run

All commands were run from the worktree with:
```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
```
```bash
uv run python scripts/phase41_source_hash.py --json            # BEFORE: 18bc9e775373ca135e4b8b35a85ecddb8b53e988c207a63484b411ac0beaac60
uv run quantlab data status --json                             # confirmed dv_2718f96460ed
uv run quantlab capabilities --json
uv run quantlab operator list --available --json
uv run quantlab operator search board --json
uv run quantlab operator describe filter_market --json
uv run quantlab operator describe filter_liquidity --json
uv run quantlab operator describe neutralize --json
uv run quantlab operator describe market_cap_neutralize --json
uv run quantlab operator describe industry_neutralize --json
uv run quantlab operator describe rolling_max --json
uv run quantlab factor list --json
uv run quantlab research examples --json
uv run quantlab research validate --config configs/research/v2/blind_test_r2_overnight_intraday.yaml --json
uv run quantlab research compile --config configs/research/v2/blind_test_r2_overnight_intraday.yaml --json
uv run quantlab research explain --config configs/research/v2/blind_test_r2_overnight_intraday.yaml --json
uv run quantlab research register --config configs/research/v2/blind_test_r2_overnight_intraday.yaml --json
/usr/bin/time -l uv run quantlab research run --study-id blind_test_r2_overnight_intraday --json
uv run quantlab research status --id blind_test_r2_overnight_intraday --json
uv run quantlab research report --id blind_test_r2_overnight_intraday --json
uv run quantlab research reproduce --id blind_test_r2_overnight_intraday --mode cache_verification --json
uv run quantlab artifact verify --json
uv run quantlab memory search --query "blind_test_r2_overnight_intraday overnight intraday tug of war" --json
uv run quantlab memory search --query "blind_test_r2_overnight_intraday" --json
uv run quantlab memory show --id 25 --json
uv run python scripts/phase41_source_hash.py --json            # AFTER: 18bc9e775373ca135e4b8b35a85ecddb8b53e988c207a63484b411ac0beaac60
```
Workflow observations: validate `valid` (spec_hash `f2ddd7cfca79f882`); compile `compiled` (68 nodes, 20 experiments, plan_hash `467c4118db71a194`); explain ok (no warnings/errors); register `REGISTERED` v1; run `COMPLETED`; report regenerated (26 sections); reproduce `--mode cache_verification` classification **IDENTICAL** (0.921 s, nodes_cached 35, nodes_computed 0, diffs [], numeric_diffs [], baseline_report_unchanged true); artifact verify `ok=True n=1494 missing=0 corrupted=0`.

## 3. Observed experiment results (from `experiments.json`; all 20 status `ok`)

All variants retained, including losses. Cumulative/Ann/MaxDD/Vol in %, costs CNY, turnover annualised (one-way ratio), trades count, avg cash weight, and annualised excess vs the experiment's embedded EW.

| Variant | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Costs (CNY) | Turnover ann | Trades | Avg cash | Excess ann vs EW |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (`tug_20_style`, top30) | full | -91.62% | -22.67% | -1.234 | -93.09% | 19.30% | 217,508 | 49.93 | 16,971 | 0.222 | -29.97% |
| baseline | aligned | -62.08% | -14.36% | -0.586 | -76.76% | 22.20% | 257,217 | 57.58 | 13,192 | 0.093 | -27.33% |
| `tug_20_raw` | full | -98.17% | -33.97% | -1.988 | -98.22% | 19.86% | 94,194 | 41.29 | 8,209 | 0.563 | -45.62% |
| `tug_20_raw` | aligned | -95.91% | -40.01% | -1.731 | -96.31% | 27.32% | 120,747 | 43.04 | 8,326 | 0.354 | -61.77% |
| `tug_20_cap_neutral` | full | -98.08% | -33.63% | -2.079 | -98.08% | 18.84% | 104,703 | 43.27 | 9,300 | 0.529 | -45.35% |
| `tug_20_cap_neutral` | aligned | -95.28% | -38.62% | -1.728 | -95.30% | 26.22% | 135,981 | 48.58 | 9,776 | 0.306 | -59.70% |
| `tug_20_industry_neutral` | full | -97.89% | -32.97% | -1.904 | -97.89% | 19.94% | 120,796 | 43.55 | 10,404 | 0.479 | -44.07% |
| `tug_20_industry_neutral` | aligned | -93.73% | -35.78% | -1.521 | -93.81% | 26.72% | 166,056 | 50.42 | 10,915 | 0.222 | -55.05% |
| `tug_20_style_vol` | full | -88.98% | -20.44% | -1.087 | -91.58% | 19.30% | 257,723 | 54.60 | 19,168 | 0.155 | -27.10% |
| `tug_20_style_vol` | aligned | -51.67% | -10.98% | -0.430 | -73.23% | 21.57% | 307,170 | 63.61 | 14,152 | 0.070 | -23.64% |
| `tug_60_style` | full | -53.71% | -7.68% | -0.272 | -70.84% | 21.08% | 252,374 | 35.68 | 14,275 | 0.070 | -11.88% |
| `tug_60_style` | aligned | -7.95% | -1.32% | 0.048 | -54.13% | 21.63% | 286,045 | 38.20 | 10,434 | 0.052 | -13.55% |
| `overnight_20_style` (component control) | full | -66.34% | -10.68% | -0.391 | -80.02% | 22.41% | 323,417 | 51.08 | 18,298 | 0.089 | -14.86% |
| `overnight_20_style` (component control) | aligned | -20.16% | -3.54% | -0.038 | -59.24% | 23.24% | 336,656 | 55.62 | 12,926 | 0.059 | -15.44% |
| `intraday_20_style` (component control) | full | -24.33% | -2.85% | 0.049 | -60.25% | 29.25% | 517,874 | 64.56 | 22,038 | 0.051 | -4.63% |
| `intraday_20_style` (component control) | aligned | +37.54% | +5.23% | 0.322 | -48.43% | 28.81% | 557,234 | 67.43 | 15,048 | 0.041 | -5.08% |
| `tug_20_top15` (portfolio sensitivity) | full | -84.20% | -17.42% | -0.702 | -91.72% | 23.34% | 233,482 | 56.30 | 10,259 | 0.091 | -22.52% |
| `tug_20_top15` | aligned | -48.48% | -10.06% | -0.309 | -75.21% | 24.52% | 286,723 | 63.71 | 7,278 | 0.048 | -21.97% |
| `tug_20_liquid50m` (universe sensitivity) | full | -94.86% | -26.49% | -1.519 | -94.90% | 19.05% | 193,926 | 48.85 | 15,366 | 0.306 | -32.20% |
| `tug_20_liquid50m` | aligned | -76.41% | -20.62% | -0.896 | -82.67% | 22.84% | 242,852 | 56.95 | 13,018 | 0.124 | -31.81% |

Interpretation: the pre-registered long-low-tug portfolio (`ascending`) loses heavily in both periods (-91.62% full, -62.08% aligned) and loses to the theoretical EW benchmark (+33.51% full, +108.05% aligned) and even to `random_top_n` (-63.30% full, -4.60% aligned). All 20 cells are negative except the intraday-only component control aligned (+37.54%), which still trails EW and CSI500. This is consistent with the observed positive Rank IC reported in §4 (the pre-registered direction was wrong, not merely weak after costs); no direction flip was run post hoc.

## 4. Factor analysis — weekly Rank IC / ICIR / Newey-West HAC t (lag 4), both periods (from `analytics.ic.*` artifacts)

| Feature | Period | Mean Rank IC | ICIR | HAC t | p (approx) | Positive rate | Dates | Mean names |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `intraday_20_style` | full | -0.0453 | -0.438 | -9.51 | 0.0 | 34.9% | 510 | 2,930.1 |
| `intraday_20_style` | aligned | -0.0418 | -0.411 | -7.63 | 2.3e-14 | 35.8% | 332 | 3,223.6 |
| `overnight_20_style` | full | -0.0011 | -0.021 | -0.49 | 0.63 | 50.8% | 510 | 2,927.5 |
| `overnight_20_style` | aligned | -0.0011 | -0.019 | -0.36 | 0.72 | 49.4% | 332 | 3,222.7 |
| `tug_20` (raw) | full | 0.0441 | 0.397 | 9.28 | 0.0 | 68.2% | 510 | 2,927.5 |
| `tug_20` (raw) | aligned | 0.0419 | 0.366 | 6.94 | 4.0e-12 | 66.3% | 332 | 3,222.7 |
| `tug_20_cap_neutral` | full | 0.0445 | 0.444 | 10.24 | 0.0 | 68.6% | 510 | 2,927.5 |
| `tug_20_cap_neutral` | aligned | 0.0411 | 0.399 | 7.60 | 3.0e-14 | 66.6% | 332 | 3,222.7 |
| `tug_20_industry_neutral` | full | 0.0430 | 0.428 | 10.07 | 0.0 | 69.0% | 510 | 2,927.5 |
| `tug_20_industry_neutral` | aligned | 0.0407 | 0.397 | 7.64 | 2.2e-14 | 66.3% | 332 | 3,222.7 |
| `tug_20_style` (primary) | full | 0.0336 | 0.404 | 9.12 | 0.0 | 65.1% | 510 | 2,927.5 |
| `tug_20_style` (primary) | aligned | 0.0311 | 0.375 | 7.15 | 8.4e-13 | 64.8% | 332 | 3,222.7 |
| `tug_20_style_vol` | full | 0.0282 | 0.339 | 7.54 | 4.7e-14 | 63.7% | 510 | 2,927.5 |
| `tug_20_style_vol` | aligned | 0.0254 | 0.307 | 5.81 | 6.4e-09 | 63.0% | 332 | 3,222.7 |
| `tug_60_style` | full | 0.0265 | 0.361 | 7.96 | 1.8e-15 | 63.3% | 510 | 2,836.9 |
| `tug_60_style` | aligned | 0.0274 | 0.375 | 6.67 | 2.5e-11 | 64.2% | 332 | 3,187.5 |

- **Sign falsifies the pre-registered hypothesis**: every `tug` variant has a strongly **positive** Rank IC (HAC t +5.81 to +10.24) in both periods; H1/H2 predicted negative (t <= -2). The effect survives style neutralisation (+9.12 full / +7.15 aligned) and is incremental to volatility (`tug_20_style_vol` +7.54 full / +5.81 aligned), so it is not merely total low volatility.
- **Decomposition**: the spread relation is driven by the intraday leg (`intraday_20_style` Rank IC -0.0453, t -9.51 full; -0.0418, t -7.63 aligned) with the overnight leg alone essentially null (`overnight_20_style` -0.0011, t -0.49 full / -0.36 aligned). Since `tug = overnight - intraday`, negative predictability of intraday returns produces positive predictability of `tug`; this is essentially short-horizon intraday reversal, not an overnight-sentiment reversal.
- Yearly IC sign is stable: `tug_20_style` positive in 10/10 years (2015 partial through 2025; full positive rate 65.1%); `intraday_20_style` negative in 10/10 years.
- Multiple testing: Benjamini-Hochberg FDR, 18 labels / 16 finite, **14 significant at q <= 0.05**; the two non-significant finite labels are `rank_ic:overnight_20_style:full/aligned` (q 0.667/0.722); the two `active_vs_ew:random_top_n` labels are null.
- Bootstrap (block 8, 500 draws) for primary `tug_20_style`: rank_ic t = 9.14 full (p_two_sided 0.0) / 6.67 aligned (0.0); ic t = 4.90 / 3.14 (p 0.004). Permutation test (two-sided sign-flip, 500 perms, seed 0, full): observed mean -0.001189, p = 0.0 (n_obs 2429).

## 5. Quantile analysis (theoretical frictionless equal-weight groups; group 1 = lowest feature; from `analytics.quantile.*` artifacts)

| Feature | Period | Monotonicity Spearman | Group1−last mean weekly | Group1−last HAC t (p) | Group 1 cum | Group 10 cum |
|---|---|---:|---:|---:|---:|---:|
| `intraday_20_style` | full | -0.135 | +0.00495 | 6.34 (2.3e-10) | 211.4% | -73.4% |
| `intraday_20_style` | aligned | -0.101 | +0.00465 | 4.79 (1.7e-06) | 227.1% | -27.5% |
| `overnight_20_style` | full | -0.007 | +0.00154 | 2.83 (0.0046) | 54.4% | -32.0% |
| `overnight_20_style` | aligned | 0.004 | +0.00125 | 1.63 (0.10) | 115.5% | 39.2% |
| `tug_20` | full | 0.102 | -0.00439 | -4.66 (3.2e-06) | -78.1% | 114.9% |
| `tug_20` | aligned | 0.061 | -0.00368 | -2.88 (0.0040) | -30.4% | 140.7% |
| `tug_20_cap_neutral` | full | 0.110 | -0.00450 | -5.01 (5.5e-07) | -79.1% | 122.2% |
| `tug_20_cap_neutral` | aligned | 0.060 | -0.00352 | -2.95 (0.0031) | -30.9% | 133.3% |
| `tug_20_industry_neutral` | full | 0.110 | -0.00416 | -4.99 (6.1e-07) | -73.5% | 128.7% |
| `tug_20_industry_neutral` | aligned | 0.071 | -0.00349 | -3.08 (0.0021) | -19.5% | 160.8% |
| `tug_20_style` (primary) | full | 0.118 | -0.00334 | -5.16 (2.4e-07) | -57.1% | 122.1% |
| `tug_20_style` (primary) | aligned | 0.090 | -0.00308 | -3.72 (0.0002) | -3.2% | 159.6% |
| `tug_20_style_vol` | full | 0.116 | -0.00292 | -4.35 (1.3e-05) | -45.0% | 123.3% |
| `tug_20_style_vol` | aligned | 0.088 | -0.00263 | -3.12 (0.0018) | 12.3% | 156.6% |
| `tug_60_style` | full | 0.099 | -0.00124 | -2.34 (0.019) | 35.1% | 133.7% |
| `tug_60_style` | aligned | 0.096 | -0.00116 | -1.67 (0.094) | 99.0% | 178.6% |

Full-period group cumulative theoretical returns (groups 1 → 10, %):
- `tug_20_style`: -57.1, 6.6, 69.2, 109.7, 138.0, 165.8, 196.6, 175.0, 166.8, 122.1
- `tug_20` (raw): -78.1, 41.8, 88.1, 155.1, 171.3, 163.1, 179.4, 185.9, 155.1, 114.9
- `tug_20_cap_neutral`: -79.1, 36.5, 91.1, 162.1, 157.1, 179.8, 198.3, 157.4, 171.9, 122.2
- `tug_20_industry_neutral`: -73.5, 39.2, 67.7, 154.3, 119.0, 177.4, 178.6, 190.3, 169.2, 128.7
- `tug_20_style_vol`: -45.0, 3.8, 60.0, 116.5, 128.1, 155.1, 173.7, 161.6, 170.5, 123.3
- `tug_60_style`: 35.1, -8.7, 10.8, 55.7, 82.7, 137.1, 156.1, 203.8, 227.0, 133.7
- `intraday_20_style`: 211.4, 205.9, 196.7, 211.1, 172.3, 150.3, 118.6, 74.7, -19.5, -73.4
- `overnight_20_style`: 54.4, 55.6, 98.2, 156.7, 116.1, 168.5, 159.6, 131.0, 75.6, -32.0

- Consistent with the positive Rank IC: for `tug` variants, group 1 (lowest spread) is the worst group (negative cumulative) and group 10 is among the best, so the pre-registered "long lowest spread" leg is structurally on the losing side. Monotonicity is positive but modest (Spearman 0.06–0.12) and non-monotone at the top (group 10 below groups 7–8); `intraday_20_style` is monotone-reversing (high intraday past returns → worse future returns; group 1 best, group 10 -73.4% full). Frictionless group returns are theoretical, not tradable.

## 6. Benchmarks, controls and cross-validation (artifact payloads and fixed report payload)

| Control | Seed | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Notes |
|---|---:|---|---:|---:|---:|---:|---:|---|
| `theoretical_equal_weight` (universe-filtered) | — | full | +33.51% | +3.04% | 0.246 | -50.10% | 24.96% | engine EW +32.37%; cross-validation **PASS** (diff 1.14 pp) |
| `theoretical_equal_weight` (universe-filtered) | — | aligned | +108.05% | +12.43% | 0.617 | -34.20% | 23.50% | aligned cross-validation not computed (null) |
| `csi500` (price index) | — | full | -1.97% | -0.21% | 0.104 | -43.13% | 22.51% | 000905 price index excludes dividends |
| `csi500` (price index) | — | aligned | +48.46% | +6.52% | 0.404 | -41.81% | 21.25% | |
| `random_top_n` (top30) | 0 | full | -63.30% | -9.87% | -0.327 | -78.89% | 23.38% | costs 573,275; turnover 94.29 |
| `random_top_n` (top30) | 0 | aligned | -4.60% | -0.75% | 0.083 | -53.84% | 23.05% | costs 647,754 |
| `deterministic_nearest_match` | seed_recorded 0 | full | -89.60% | -20.92% | -0.696 | -91.70% | 28.01% | match rate 0.9781; mean err 0.0534; effective draws 0; Jaccard 1.0 |
| `deterministic_nearest_match` | seed_recorded 0 | aligned | -44.84% | -9.07% | -0.139 | -68.36% | 31.80% | match rate 0.9805; mean err 0.0507; effective draws 0 |
| `randomized_matched_sampling` | 0 | full | -89.81% | -21.09% | -0.780 | -91.27% | 25.98% | match rate 0.9785; mean err 0.1596; eff. draws 14,547; Jaccard vs det 0.0823 |
| `randomized_matched_sampling` | 0 | aligned | -55.97% | -12.29% | -0.338 | -73.62% | 27.52% | match rate 0.9811; mean err 0.1599; eff. draws 9,551; Jaccard 0.0758 |
| `randomized_matched_sampling` | 1 | full | -86.34% | -18.65% | -0.647 | -87.83% | 26.45% | match rate 0.9783; mean err 0.1588; eff. draws 14,543; Jaccard 0.0850 |
| `randomized_matched_sampling` | 1 | aligned | -53.97% | -11.67% | -0.312 | -70.88% | 27.55% | match rate 0.9808; mean err 0.1586; eff. draws 9,550; Jaccard 0.0771 |
| component control `overnight_20_style` (portfolio) | — | full / aligned | -66.34% / -20.16% | -10.68% / -3.54% | -0.391 / -0.038 | -80.02% / -59.24% | 22.41% / 23.24% | see §3 |
| component control `intraday_20_style` (portfolio) | — | full / aligned | -24.33% / +37.54% | -2.85% / +5.23% | 0.049 / 0.322 | -60.25% / -48.43% | 29.25% / 28.81% | see §3 |

**Cross-validation and fixed report verification (round-2 fixes):**
- **Theoretical EW cross-validation status: PASS** (full). `engine_cumulative_return` 0.323655 (32.37%) vs `independent_cumulative_return` 0.335059 (33.51%), `cumulative_return_diff` 0.011404 (1.14 pp, thresholds warning 2 pp / fail 5 pp), `mean_abs_daily_return_diff` 1.718e-05, daily-return correlation 0.999996, n_common_days 2,430. The independent EW now honors the new universe filters (boards main+chinext, min_price 5, min_avg_amount_20 20m): its full-period +33.51% differs materially from the default-universe +56.93% reported in round 1, confirming the filter-aware implementation. The aligned period has **no** `cross_validation_vs_engine_ew` record (null/absent) — see §9.
- **Fixed report payload shows non-null benchmark data**: `report.json` `headline_metrics.theoretical_ew_cumulative_return = 0.3350585520606604`; `benchmark_validity.theoretical_equal_weight.full/aligned` non-null; `all_benchmark_metrics` full/aligned contain non-null `theoretical_equal_weight` and `random_top_n` metrics; `indices.csi500` full/aligned non-null; `benchmark_audits` contains the PASS record; `matched_random` is non-empty. `report.md` headline prints "vs theoretical EW 33.51%".
- **Failed experiments fix verified**: `report.json.failed_experiments` contains only the 3 failed metric acceptance criteria (`acceptance/rejection criterion` entries for the pre-registered t <= -2 tests), **not** any of the 20 successful experiment cells (all status `ok`). `report.md` §21 likewise lists only those 3 criteria.
- **Multi-period table fix verified**: `nav_series.table.rows` and `robustness.table.rows` each contain exactly 20 unique variant×period rows with status `ok`, no duplicated `MISSING` rows.
- **Matched-random modes distinct**: deterministic nearest ignores seed (seed None, seed_recorded 0; 0 effective independent draws; Jaccard 1.0 with itself), randomized matched sampling is seeded (seeds 0 and 1 produce different paths and diagnostics; mean Jaccard vs deterministic 0.076–0.085; ~44% forced nearest fallback when no exact match). Note: `report.json.benchmark_validity.matched_random` keys by benchmark name only, so the two randomized seeds collapse to one entry (seed 1 values surface; seed 0 is in raw artifact `benchmark.randomized_matched_sampling.4`) — see §9.
- **Portfolio vs controls**: baseline `tug_20_style` (-91.62% full / -62.08% aligned) loses to EW (+33.51% / +108.05%), CSI500 (-1.97% / +48.46%), random_top_n (-63.30% / -4.60%), deterministic matched (-89.60% / -44.84%), and both randomized matched seeds (-89.81% / -55.97%; -86.34% / -53.97%). No variant beats EW in either period; the best aligned variant `intraday_20_style` (+37.54%) beats random/matched controls but still trails EW and CSI500.
- **Attribution** (approximate weekly ridge on rank exposures, primary `tug_20_style`, full): total weekly active return sum -1.4254; specific residual -0.4974 (specific share 0.349; unexplained, not alpha); contributions log_market_cap -0.3162, momentum_20 -0.2637, reversal_20 -0.2637, volatility_20 -0.0793, industry -0.0375, amount_mean_20 +0.0262, log_float_market_cap +0.0061, market 0.0. Aligned: total -0.9026, specific -0.2594 (share 0.287).

## 7. Acceptance / rejection evaluation

Pre-registered structured criteria and engine evaluation (`acceptance` in artifacts):
- **Metric criteria (all 3 failed)**:
  1. `analytics.tug_20_style.ic.rank_ic.hac_t <= -2.0` (full): observed **+9.1204** → failed.
  2. `analytics.tug_20_style.ic.rank_ic.hac_t <= -2.0` (aligned): observed **+7.1548** → failed.
  3. `analytics.tug_20_style_vol.ic.rank_ic.hac_t <= -2.0` (full): observed **+7.5391** → failed.
- **Rejection criteria**: metric `aligned HAC t > -2.0` → observed +7.1548, **triggered = true**.
- **Engine status**: **REJECTED** (0 metric passed / 3 failed; 1 rejection triggered; 1 textual recorded).
- **Secondary textual criteria (reviewer judgement; not auto-scored)**:
  - Sign stability across windows/neutralisation: **stable, but opposite the hypothesis** — all `tug` variants positive (HAC t +5.81 to +10.24); no sign instability.
  - Incremental over volatility: **supported as a statistical relation** — `tug_20_style_vol` positive +7.54 full / +5.81 aligned, so not merely low volatility.
  - Decomposition: **overnight leg null** (-0.0011, t -0.49 full; -0.36 aligned), **intraday leg negative/reversal** (-0.0453, t -9.51 full; -7.63 aligned); the positive spread relation is driven by intraday reversal.
  - Quantile monotonicity: **imperfect** — positive Spearman 0.06–0.12; group 1 is worst and group 10 among the best but group ordering is non-monotone at the top.
  - Long-only portfolio vs EW/matched-random controls after costs: **not supported** — every pre-registered long-low-tug variant loses money in both periods and loses to EW, CSI500 and random/matched controls; the best aligned component control (`intraday_20_style` +37.54%) still trails EW (+108.05%) and CSI500 (+48.46%).
- **Bottom line**: the pre-registered overnight-gap sentiment-reversal hypothesis (H1/H2) is **falsified** — the observed relation is strongly positive and stable, and H3's long-low-tug portfolio fails vs benchmarks. Evidence points instead to short-horizon intraday reversal: the negative predictability of past intraday returns mechanically induces positive predictability of `tug = overnight - intraday`. The opposite-direction (high-tug long) portfolio was **not** run post hoc and no alpha claim is made. Results are EXPLORATORY historical simulations on viewed data.

## 8. Quality gate / validation / reproducibility

- **Quality gate overall**: **WARNING** — 20 checks: **12 PASS, 8 WARNING, 0 FAIL, 0 INCONCLUSIVE**; `critical_failures: []`; `formal_alpha_allowed=false`, `exploratory_allowed=true`.
  - WARNING: `selection`, `data_snooping`, `overfitting`, `train_test_leakage`, `pit_availability`, `benchmark_validity`, `capacity`, `missing_data`.
  - PASS: `look_ahead`, `survivorship`, `label_leakage`, `transaction_cost`, `liquidity`, `delisting`, `corporate_actions`, `multiple_testing`, `reproducibility`, `target_vs_actual_portfolio`, `data_version_consistency`, `holdout_used_check`.
- **Anti-look-ahead truncation test**: **passed** (cutoff 2020-12-29; 1,485 rows compared per feature; max abs diff `intraday_20` 0.0, `overnight_20` 0.0, `tug_20` 0.0, `tug_60` 0.0; NaN pattern mismatches 0; tolerance 1e-5).
- **Bias audit** (separate artifact): `overall_level = FAIL`, `barred_reasons = []`, `eligible_for_formal_alpha = true`; checks: `delisting` FAIL (raw alignment within 30d fraction 0.644), `data_snooping`/`execution`/`universe_construction` WARNING, `selection`/`multiple_testing` INCONCLUSIVE, `look_ahead`/`survivorship`/`corporate_action`/`missing_data` PASS. The quality gate's separate `delisting` check is PASS with the "raw alignment caveat recorded in bias audit" reason. Reported honestly as a pre-existing data/audit caveat (delisted settlement policy is configurable; raw alignment metric below threshold).
- **Multiple testing / bootstrap / permutation**: BH-FDR 18 labels / 16 finite / 14 significant at q <= 0.05; bootstrap and permutation values in §4.
- **Reproducibility**: `research reproduce --mode cache_verification` → **IDENTICAL** (0.921 s, nodes_cached 35, nodes_computed 0, diffs [], numeric_diffs [], baseline_report_unchanged true). `artifact verify` → ok=True, n_artifacts 1,494, missing 0, corrupted 0. Report regeneration succeeded (26 sections, html/md/json). Plan hash stable `467c4118db71a194`; spec hash `f2ddd7cfca79f882`.
- **Non-fatal runtime warning**: `RuntimeWarning: Mean of empty slice` (numpy `nanmean`, executor.py:450) appeared on stderr during the run; exit code 0 and stdout JSON remained valid, all artifacts complete.

## 9. Issues / capability gaps found (reported honestly; no source modified)

1. **Quality-gate `benchmark_validity` remains WARNING even though cross-validation PASS.** The artifact `validation.quality_gate` check `benchmark_validity` has status WARNING and evidence `theoretical_ew_cross_validation:full: null`, while `report.benchmark_validity.benchmark_audits["theoretical_ew_cross_validation:full"].status` is `"PASS"` and `report.benchmark_validity.theoretical_equal_weight.full.cross_validation_vs_engine_ew.status` is `"PASS"`. The observed artifact inconsistency indicates the quality-gate evidence extractor does not recognize the cross-validation record's `status` field (it reads other key names), so a PASS audit is recorded as null/WARNING. Consequence: quality-gate headline still lists `benchmark_validity` as WARNING and `report.md` §7 quality-gate evidence shows null for the cross-validation label. Core report benchmark fields are fixed and non-null (verified).
2. **Aligned-period cross-validation absent.** `theoretical_ew_cross_validation:aligned` is not present; only the full period has `cross_validation_vs_engine_ew` (PASS). Multi-period benchmark validity is therefore only cross-validated on the full period.
3. **Report `matched_random` summary collapses same-name seeds.** `report.json.benchmark_validity.matched_random` is keyed by benchmark name, so the two `randomized_matched_sampling` seeds overwrite each other (seed 1 metrics/diagnostics surface; seed 0 only in raw artifact `benchmark.randomized_matched_sampling.4`). Raw artifacts and distinct behaviors (different returns, Jaccard ~0.076–0.085 vs deterministic) are intact.
4. **Bias audit overall FAIL on delisting raw alignment** (0.644 within 30d) while quality gate `delisting` PASS with caveat; disclosure/limitation, not caused by this spec.
5. **No blocking capability gap**: all required constructs (composite expressions, three neutralisation ops, new engine universe filters, parameter sensitivity, matched-random controls, full backtest, quality audit, attribution, html/md/json report) executed using available operators only. Unavailable operators (`ridge`, `lightgbm`, `icir_weight`, `risk_parity`, `minimum_variance`, `mean_variance`, etc.) were not used. Documented expression limitation confirmed: features cannot reference earlier named features, so the two legs had to be inlined in the `tug` expressions.
6. **Data gaps** (labelled): ST history legacy SZSE-only (SH/BJ unknown kept in `st_mode=research`; 23.1% stock-days unknown); PIT CSRC industry early coverage limited; float shares for delisted SH/SZ are Tencent turnover-implied estimates (overlay, never official); historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable; true prospective shadow records = 0.
7. **Memory duplicate check**: `memory search --query "blind_test_r2_overnight_intraday overnight intraday tug of war"` returned `duplicate_risk: high` because broad keyword FTS matched the newly created item (id 25) plus generic prior conclusions (ids 6, 15–22), not because an identical prior study exists; exact-id query `"blind_test_r2_overnight_intraday"` matched only item 25. The question is distinct from 001–006 and round-1 volatility asymmetry.
8. **Minor doc leftover**: `docs/PHASE4_1_RESULTS.md` still contains only the "in progress" placeholder after freeze #2 (not modified by this reviewer).

## 10. Memory item confirmation

- `uv run quantlab memory search --query "blind_test_r2_overnight_intraday overnight intraday tug of war" --json` returned the study's own memory item as top match: **memory_id 25**, kind `Conclusion`, title `blind_test_r2_overnight_intraday: Blind Test R2 — Overnight vs Intraday Return Decomposition (tug-of-war sentiment reversal)`.
- `uv run quantlab memory show --id 25 --json` confirms: created_at `2026-12-28T08:30:40+00:00`, artifact_refs = `report.html`, data_used = `dv_2718f96460ed; 2016-01-01..2025-12-31; spec V2 467c4118db71a194`, confidence `low`, `relations_in = []`, `relations_out = []` (no spurious automatic EXTENDS relation — prior round-1 relation issue appears fixed), factors include `tug_20`/`tug_60`/`overnight_20`/`intraday_20` and all neutralised transforms; conclusion records baseline cumulative -91.62%, RankIC values, metric acceptance REJECTED, truncation passed, quality gate WARNING, EXPLORATORY caveat.

## 11. Source hash before/after

| Measurement | Source hash | n_files / dirs | Matches frozen hash? |
|---|---|---:|---|
| Before run (`phase41_source_hash.py --json`) | `18bc9e775373ca135e4b8b35a85ecddb8b53e988c207a63484b411ac0beaac60` | 241 files (`src/quantlab`, `scripts`, `skills`) | **YES** (equals frozen `18bc9e...aac60`) |
| After run, report and all CLI commands | `18bc9e775373ca135e4b8b35a85ecddb8b53e988c207a63484b411ac0beaac60` | 241 files (`src/quantlab`, `scripts`, `skills`) | **YES — unchanged** |

Frozen platform commit `4b29528` (recorded by HEAD `ece810f`). `git status --short` shows only the new `configs/research/v2/blind_test_r2_overnight_intraday.yaml` and this new `docs/research/blind_test_report.md`; no edits to `src/quantlab/**`, `scripts/**`, `skills/**`, `tests/**` or existing configs; no `git commit`; artifacts written only under `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/` (study + shared artifact store). Only the standard CLI was used; no new Python/execution script was added.

## 12. Explicit exploratory statement

**All results in this report are EXPLORATORY.** 2016–2025 and 2019-07..2025-12 history was already viewed in earlier phases; there is no pristine holdout, no true out-of-sample validation, and true prospective shadow records = 0. The findings are historical simulations on viewed data; they are not formal Alpha and not investment advice. All 20 experiment cells (including all losses/failures) were retained; the pre-registered hypothesis was rejected by the observed sign and no parameter was tuned on out-of-sample data and no post-hoc direction flip or deletion was done.

---

## Correction addendum (Phase 5.0, 2026-12-28)

After Phase 5.0 trust fixes (effective-universe cross-section transforms; evidence-derived quality gate), the blind-test study was rerun from the same frozen spec/config with old artifacts preserved at `artifacts/research/phase4_1/pre_phase5_0/blind_test_r2_overnight_intraday/`:
- **What changed**: the base universe uses `min_avg_amount_20: 20m`, which Phase 4.1's `an.eligible_mask` did not apply to cross-section transforms/analytics; after the fix the neutralization/rank cross-sections use the effective universe (weekly mean names in rank IC 2,928 → **2,701**), and the `min_avg_amount_20: 50m` variant now recomputes transforms on its own effective universe instead of reusing base transforms. Benchmark cross-validation now passes and is recorded per period.
- **Old vs new key numbers** (full/aligned; all other cells preserved in artifacts): `tug_20_style` mean Rank IC 0.03357 → **0.03410**, HAC t 9.120 → **9.291** (aligned t 7.155 → **7.252**); `tug_60_style` Rank IC 0.02650 → 0.02642 (t 7.962 → 7.946); `intraday_20_style` Rank IC −0.04526 → −0.04613 (t −9.514 → −9.738); `tug_20_style_vol` Rank IC 0.02816 → 0.02863 (t 7.539 → 7.660); baseline long-only cumulative −91.62% → **−91.41%** full, −62.08% → **−61.52%** aligned.
- **Conclusion unchanged**: pre-registered negative-direction hypothesis remains **REJECTED** (0/3 metric criteria; observed t positive +9.29 vs required ≤ −2; `tug_20_style_vol` t +7.66); no direction flip. Quality gate now WARNING with non-critical failed check `delisting` (raw data-quality alignment FAIL preserved), reproducibility INCONCLUSIVE (no independent recompute evidence), benchmark_validity PASS; old report preserved in backup above. Full provenance/commands/artifacts under `artifacts/research/phase4_1/blind_test_r2_overnight_intraday/`.
