# Phase 8.4.1 — Real Baseline Study: A-share Low Volatility (20/60/120d)

Executed: 2027-01-01 (CST) on base commit `376949b` **before any Phase 8.4.1 platform or
Skill change**. Protocol froze in `docs/PHASE8_4_1_BASELINE_PROTOCOL.md` and
`configs/research/phase8_4_1/baseline_protocol.yaml` (commit `c7fe52a`).

> All results are **EXPLORATORY** historical 2016–2025 simulations (viewed data in
> earlier phases). Not an independent out-of-sample test, not investment advice, no
> formal Alpha claim (`formal_alpha_allowed=false`). Negative results are reported as
> observed.

## Environment and exact commands

```bash
DATA=/Users/zhiyutian/quantlab/data   # read-only warehouse, data_version dv_3d1780008440
# 1. Discovery / data checks (all read-only)
uv run quantlab --data-dir $DATA data status --json
uv run quantlab --data-dir $DATA data coverage
uv run quantlab --data-dir $DATA data inspect --json
uv run quantlab --data-dir $DATA data audit --json --no-report
uv run quantlab --data-dir $DATA data readiness --date 2020-01-02 --json
uv run quantlab --data-dir $DATA universe stats --json
uv run quantlab --data-dir $DATA universe show --date 2020-01-02 --limit 5 --json
uv run quantlab --data-dir $DATA capabilities --json
uv run quantlab --data-dir $DATA factor list --json
uv run quantlab --data-dir $DATA factor describe --factor volatility_20 --json
# 2. Registered-factor analysis (succeeded; 281 KB JSON incl. frames)
uv run quantlab --data-dir $DATA factor analyze volatility_20 \
  --start 2016-01-01 --end 2025-12-31 --json
# 3. Generic study via existing Spec V2 engine (written as a new research config,
#    not platform code). Artifacts written to the isolated worktree ./artifacts
uv run quantlab --data-dir $DATA research validate --config configs/research/phase8_4_1/baseline_low_vol.yaml --json
uv run quantlab --data-dir $DATA research register --config configs/research/phase8_4_1/baseline_low_vol.yaml --json
uv run quantlab --data-dir $DATA research run --study-id phase8_4_1_baseline_low_vol --json
uv run quantlab --data-dir $DATA research status --id phase8_4_1_baseline_low_vol --json
uv run quantlab --data-dir $DATA research reproduce --id phase8_4_1_baseline_low_vol --mode cache_verification --json
```

- Config: `configs/research/phase8_4_1/baseline_low_vol.yaml` (21 experiments: baseline +
  20 variations; features `vol_20/60/120 = rolling_std(daily_return, w)`, transformations
  raw / cap / PIT industry / liquidity / full; weekly Top30 equal-weight, next-open,
  costs 0.03% min 5 CNY + historical stamp/transfer + 5 bps slippage, 100-share lots,
  max weight 10%, cash buffer 1%).
- Artifacts: `artifacts/research/phase4_1/phase8_4_1_baseline_low_vol/`
  (`run_summary.json`, `plan.json`, `experiments.json`, `report/report.{json,md,html}`)
  and cached nodes under `artifacts/research/phase4_1/artifacts/` (all git-ignored).
- Compact sanitized metrics: `docs/research/phase8_4_1_baseline_metrics.json`.
- Run cost: **195.05 s**, 21 experiments, 81 nodes computed / 140 cached, peak RSS
  **8,297 MB**, plan_hash `1eb10da09b968c29`, spec_hash `31576e5c7d59b260`,
  truncation test PASS (vol_20/60/120 max_abs_diff 0.0 on 1,485 rows before cutoff
  2020-12-29).

## Data and PIT universe observations (real)

| Item | Observed |
|---|---|
| Data version | `dv_3d1780008440` |
| stock_bars | 12,070,747 rows, 5,842 symbols, 2015-01-05..2026-12-31 |
| Reference universe | 5,925 symbols (5,584 current, 341 delisted); 5,842 with bars |
| Evaluation window | 2,430 trading days, 2016-01-01..2025-12-31; 5,565 symbols loaded with 400-day warmup from 2014-11-27 |
| Universe eligibility (stock-days) | 9,107,799 eligible of 13,522,950 total; excluded: not listed/delisted/no bar 4,246,152; listing age 651,092; ST 168,976; suspended/zero volume 23 |
| Bar coverage | daily mean 97.67%, min 88.46% |
| PIT industry CSRC | 205,948 rows, 98.88% of eligible stock-days covered; snapshots start 2015-01-30 |
| ST history | legacy SZSE only; 2.73% true stock-days, **23.07% unknown** stock-days (1,595 symbols) |
| Suspension status | historical rows essentially absent (14 rows 2026-12-04..12-28); 5,925 symbols UNKNOWN on 2020-01-02; missing bars treated non-tradable |
| Limit status | only 14 dates 2026-12-04..12-23; **0% date coverage in 2016–2025**; theoretical limit model used |
| Delisted / float | 253 delisted SH/SZ lack official float shares; quality gate flags `delisted_symbols_missing_float`; Tencent turnover-implied **estimated overlay** used where available; delisting alignment within 30d 64.4% |
| CSI500 index | 000905 present 2015-01-05..2026-12-31 (price index, excludes dividends) |

`universe show --date 2020-01-02`: 3,673 eligible of 5,925; warnings `st_status_unknown_research`
(2,828 symbols) and `suspension_status_unknown` (5,925). No current snapshot is backfilled as
history.

## Factor results (5-day horizon, weekly signal dates; 510 weekly dates)

| Feature (controls) | Mean Rank IC | HAC t | ICIR weekly | Positive rate |
|---|---:|---:|---:|---:|
| vol_20 raw | -0.0595 | -7.60 | -0.342 | 37.1% |
| vol_20 cap | -0.0628 | -8.59 | -0.391 | 35.1% |
| vol_20 industry | -0.0568 | -8.46 | -0.376 | 34.7% |
| vol_20 liquidity | -0.0410 | -5.65 | -0.250 | 41.2% |
| vol_20 full (cap+ind+liq) | -0.0384 | -9.09 | -0.397 | 33.3% |
| vol_60 raw | -0.0538 | -6.21 | -0.276 | 38.2% |
| vol_60 full | -0.0326 | -6.28 | -0.271 | 36.5% |
| vol_120 raw | -0.0475 | -5.22 | -0.232 | 41.8% |
| vol_120 full | -0.0273 | -4.69 | -0.205 | 40.2% |

- **H1 supported**: negative Rank IC in all windows; all 15 tested IC variants significant
  after BH-FDR (15/15 finite q ≤ 0.05; 16 tests incl. one control).
- **H2 supported statistically**: full-control residual Rank IC remains negative and
  significant (20d -0.0384, t -9.09; 60d -0.0326, t -6.28; 120d -0.0273, t -4.69).
  Magnitudes attenuate with controls, especially liquidity.
- **Quantiles** (group 1 = lowest vol → group 10 = highest vol; annualized theoretical
  returns, 5-day label): vol_20 [7.2%, 10.1%, 13.0%, 12.3%, 11.7%, 11.1%, 9.8%, 6.3%, 2.4%, -9.4%];
  vol_60 [9.0% … -4.5%]; vol_120 [9.2% … -3.6%]. Non-monotonic middle; group1−last spread
  mean weekly 0.25%/0.17%/0.16%, HAC t 1.82/1.16/1.02 (not strong).
- **Decay**: `factor analyze volatility_20` shows Rank IC strengthens with horizon
  (peak exploratory at 60d -0.1283; half-life "no_decay" inside 60d); 2430 daily dates,
  primary IC mean -0.0335 (NW t -5.86), non-overlap t -4.94; weekly Top30 one-way
  turnover mean 35.9%, annualized turnover est 19.0x, estimated cost drag 4.74%/yr.
- **Factor correlation** among vol_20/60/120 not separately produced in this baseline
  (no CLI generic correlation on V2 features; friction C/D). Control/style attribution:
  amount_mean_20 +0.200, industry +0.210, log_float_market_cap +0.220, log_market_cap
  -0.529, vol_20 +0.122, momentum/reversal -0.153, specific -0.534 (approximate, not alpha).

## Portfolio backtest results (2016-01-01..2025-12-31, weekly Top30 low-vol EW, next-open)

| Experiment | Cumulative | Annualized | Vol | Sharpe | MaxDD | Costs CNY | Turnover (ann.) | Trades |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (vol_20 raw) | **-35.89%** | -4.51% | 12.48% | -0.307 | -53.41% | 297,758 | 35.55x | 14,135 |
| vol_60 raw | +34.20% | 3.10% | 12.45% | 0.307 | -33.08% | 205,812 | 15.15x | 10,397 |
| vol_120 raw | +50.40% | 4.32% | 12.33% | 0.405 | -24.05% | 142,847 | 8.43x | 9,591 |
| vol_20 cap | -18.24% | -2.07% | 17.60% | -0.030 | -57.71% | 394,427 | 43.82x | 16,147 |
| vol_20 ind | -40.51% | -5.24% | 15.58% | -0.267 | -60.74% | 316,530 | 40.07x | 15,394 |
| vol_20 liq | +2.42% | 0.25% | 14.36% | 0.089 | -41.41% | 279,974 | 24.47x | 12,063 |
| vol_20 full | -73.36% | -12.82% | 17.81% | -0.680 | -80.36% | 239,482 | 39.74x | 14,487 |
| vol_60 cap | +58.83% | 4.92% | 17.81% | 0.359 | -39.34% | 287,922 | 20.89x | 12,060 |
| vol_60 full | -34.55% | -4.30% | 17.73% | -0.159 | -58.28% | 204,930 | 23.67x | 11,450 |
| vol_120 cap | +86.30% | 6.66% | 18.37% | 0.444 | -41.23% | 224,319 | 14.14x | 11,075 |
| vol_120 ind | +33.02% | 3.00% | 15.95% | 0.266 | -36.44% | 176,866 | 12.12x | 10,300 |
| vol_120 liq | +29.88% | 2.75% | 14.26% | 0.262 | -29.18% | 145,487 | 9.08x | 9,200 |
| vol_120 full | -42.24% | -5.53% | 18.90% | -0.206 | -64.42% | 190,986 | 21.84x | 11,523 |
| high_vol_desc control | -97.17% | -30.91% | 25.17% | -1.341 | -97.46% | 108,316 | 35.22x | 9,108 |
| top_n 20 | -36.14% | -4.54% | 12.15% | -0.322 | -56.41% | 306,296 | 36.37x | 10,092 |
| top_n 50 | -22.33% | -2.59% | 12.82% | -0.140 | -44.64% | 331,727 | 34.18x | 21,366 |
| monthly rebalance | -2.86% | -0.30% | 13.22% | 0.044 | -43.78% | 152,544 | 16.05x | 5,468 |
| cost 2x | -61.01% | -9.31% | 12.44% | -0.722 | -68.56% | 501,536 | 34.87x | 13,545 |

**Benchmarks / controls (same period):**

| Benchmark | Cumulative | Annualized | Sharpe | MaxDD | Note |
|---|---:|---:|---:|---:|---|
| Theoretical all-market EW (gross, fractional) | **+56.93%** | 4.78% | 0.314 | -48.35% | independent cross-check +55.85% (diff 1.08pp, PASS) |
| CSI500 price index 000905 | -1.97% | -0.21% | 0.104 | -43.13% | excludes dividends |
| random Top30 seed 0 | -68.16% | -11.19% | -0.396 | -80.77% | tradable, costs |
| deterministic nearest match | +8.90% | 0.89% | 0.139 | -45.29% | match rate 98.0% |
| randomized matched sampling seed 0 | -37.66% | -4.78% | -0.172 | -55.41% | 30 names |
| high-vol descending control | -97.17% | -30.91% | -1.341 | -97.46% | costs/turnover destroy |
| tradable all_market_ew variant | -0.75% | -0.08% | -0.135 | -2.21% | variant construction differs; NOT a market benchmark (see benchmark audit) |

- **H3 NOT supported**: the frozen primary weekly Top30 20-day low-vol strategy lost money
  (-35.89% cumulative; -4.51% annualized) despite a strong negative Rank IC. Cause is visible
  in the data: high turnover (35.5x/yr, 297.8k CNY costs = 29.8% of initial capital),
  adverse 2018 (-46.2%), and long-only Top30 concentration in low-beta names during bull
  years (2024 +28.6% but 2016/2020/2022/2023 negative). Excess vs theoretical EW is
  -11.79% ann (IR -0.657); vs CSI500 the portfolio still lost; vs randomized matched
  sampling roughly flat-to-slightly better (-35.9% vs -37.7%) but both negative.
- **Nuance (not a claim)**: longer window (120d) and cap-neutralized variants show positive
  absolute returns and lower drawdown (e.g. vol_120 cap +86.3%, Sharpe 0.444, MDD -41.2%,
  turnover 14.1x) — but this is post-hoc variant viewing on a viewed 2016–2025 sample,
  excess vs EW for vol_120 raw is still -3.12% ann (IR -0.17); all variants are retained
  and no variant is promoted. Monthly rebalance (-2.86%) cuts costs in half but remains
  negative; 2x costs turns baseline -61.01%.
- **Statistical limits**: BH-FDR across 16 tests shows 15/15 IC tests significant; however
  the 15 factor variants are highly correlated (same anomaly, different windows/controls)
  and 2016–2025 was already viewed; multiple testing across the 21 portfolio variants is
  not a formal DSR in this baseline; walk-forward was disabled (`walk_forward.enabled=false`).
- **Reproducibility / no-lookahead**: truncation test PASS for all 3 features; raw bars + cash
  dividends accounting; next-open execution; plan/spec/data hashes recorded; quality gate
  reproducibility INCONCLUSIVE because independent recompute (`reproduce --mode full`) was
  not run in baseline.

## Conclusions against pre-registered criteria

1. **H1 (existence)**: SUPPORTED statistically — negative Rank IC for 20/60/120d, HAC
   |t| 5.2–9.1, consistent direction across 2016–2025 years except weak/positive pockets.
2. **H2 (size/industry/liquidity explanation)**: NOT fully explained — residual full-control
   Rank IC remains negative/significant, though attenuated.
3. **H3 (tradable net performance)**: NOT SUPPORTED for the frozen primary strategy
   (20d Top30 weekly) — net loss and underperformance vs EW/CSI500; costs/turnover and
   drawdown are decisive. Longer-window variants are better in absolute terms but were
   not pre-registered as primary and do not beat theoretical EW.
4. **H4 (robustness)**: mixed — negative in 20d primary, positive absolute in 60/120d raw
   and cap-neutralized variants, negative under full controls for 60/120d portfolio;
   results are sensitive to window, controls, costs and rebalance frequency.
5. **Unprovable claims**: cannot claim causal effect, cannot claim true OOS/prospective
   validity (0 true prospective records; 2026 excluded), cannot claim capacity (no calibrated
   impact/auction data), cannot claim ST-clean universe (ST SH/BJ unknown ~23% stock-days),
   cannot claim limit-price execution realism (limit status 0% coverage in 2016–2025),
   cannot claim clean survivorship/float data (delisted float estimated; delisting alignment 64.4%).

## Capability friction log (observed during baseline; classification A–G)

| # | Class | Friction observed | Evidence |
|---|---|---|---|
| 1 | C/D | No top-level `quantlab doctor`; discovery of capabilities requires scanning ~50 top-level commands / `--help`. | `quantlab --help`; `quantlab doctor` → "No such command". |
| 2 | C/D | `data inspect` shows only presence/n_files; no CLI to describe dataset schema/columns/date ranges/symbol counts/sources without SQL or source reads. | `data inspect --json`; had to use `data status/coverage/query` + source `schemas.py`. |
| 3 | D | `factor analyze` JSON is 281 KB including frames; context-heavy to parse; `factor list --json` is huge (64 factors with metadata). | `artifacts/logs/baseline/factor_analyze_vol_20.json` (281,546 bytes). |
| 4 | C | No generic `factor evaluate/neutralize --expression`; 120-day volatility is not a registered factor; arbitrary expressions require writing a full Spec V2 YAML and reading `docs/RESEARCH_SPEC_V2.md` + source. | `factor list` lacks volatility_120; only Spec V2 features produced vol_120/neutralizations. |
| 5 | C/D | `factor analyze` `data_quality_summary` says market_cap/industry neutralization unavailable ("only current snapshot") although warehouse now has PIT CSRC industry and float-cap overlay usable by V2; contradictory guidance. | `factor_analyze_vol_20.json` `data_quality_summary`. |
| 6 | D | Spec V2 validation errors are terse and iterative: unknown control `liq_20` in attribution; unused feature `liq_20`; unused transformation outputs; attribution control vocabulary differs from feature names (must use registered `amount_mean_20`). | Actual validation errors during baseline config authoring. |
| 7 | C | No generic `factor correlate` CLI on arbitrary V2 features; correlation/IC decay for 20/60/120 had to be inferred from Spec V2 analytics/quantiles only; factor-analyze provides decay/turnover only for registered factors. | Baseline config; factor analyze only for volatility_20. |
| 8 | C/D | No generic `backtest run/status/results/compare` for research strategies: `backtest run` is single-asset MA or Phase 2 portfolio config; V2 runs are under `research`; `backtest list/show/compare` do not see V2 experiments; no CLI lists the 21 experiment-level metrics (only report tables/experiments.json). | `backtest --help`; `research run`; artifacts `experiments.json`. |
| 9 | C/E | No experiment-management CLI with required fields (question/hypothesis/factor_definition/universe_definition/cost_model/benchmark/seed/train-val-test/execution_time/warnings/artifacts/conclusion) or experiment-level list/show/compare/reproduce; failed-experiment record schema undefined (baseline had none failed). | `research list/show/compare` operate at study level; no `experiment` generic subcommands (Phase 3.1 `experiment` is a different pipeline). |
| 10 | C/E | No `report inspect/export` for a research report; no compact markdown summary command; report.json is large and layout-specific. | `research report --id` regenerates; had to parse report.json manually. |
| 11 | C/E | No standalone generic `research audit/bias-check` CLI independent of running the workflow; quality gate only visible in run_summary/report. | `research status` shows gate only; no `research audit` in help. |
| 12 | E | No research workspace isolation scaffold (`artifacts/research/<research_id>/{manifest.json,hypothesis.md,code/,configs/,runs/,metrics/,reports/,logs/,experiment registry}`) or safeguards preventing research scripts from writing formal artifacts/source/paper DBs; baseline relied on worktree `--artifacts-dir` discipline only. | Artifacts layout is phase4_1-specific; no sandbox/guard. |
| 13 | E | Walk-forward config exists but was disabled in baseline; no CLI convenience to run walk-forward splits/robustness from the frozen spec without adding experiments; no parameter/data-version/factor-version diff CLI at study/experiment level. | `validation.walk_forward.enabled=false`; `research compare` library-only. |
| 14 | F | Historical data gaps: ST SZ only (23.07% stock-days unknown, 1,595 symbols); suspension history absent (unknown 5,925 symbols on 2020-01-02); limit_status 0% coverage 2016–2025; delisted float shares estimated overlay (253 missing official), delisting alignment 64.4%; no opening-auction volume/calibrated impact. | `data coverage/status`; `universe show`; quality gate `survivorship`/`delisting` FAIL, `missing_data`/`tradability` WARNING. |
| 15 | B | Existing skills are Phase-specific and long (quant-research ~200 lines mixing Phase 3/4/4.1); no single agent-native entry router with short composable data→factor→backtest→validation→experiment→report skills. Had to read README/CLAUDE/AGENTS + docs + source to find working commands. | `skills/quant-research/SKILL.md`, `skills/_shared/research-agent-core.md`. |
| 16 | A | As a first-time researcher, pre-run choices required trial/error: liquidity control naming, benchmark config keys, experiment variation syntax, which CLI path computes neutralization, how to avoid writing to production artifacts. | Actual validation errors + several help/source reads. |
| 17 | D | `universe show` prints verbose warnings per row and summary uses "approximate"; `data readiness` on 2020-01-02 reports suspended_symbols/newly_listed lists etc. but is oriented to daily ops, not research PIT checks. | `readiness_20200102.json`. |
| 18 | G | No enforced OS-level or code-level isolation for research runs: one can pass `--artifacts-dir` pointing at formal artifacts or write into `data/`; baseline avoided this only by convention. | CLI global `--artifacts-dir`/`--data-dir`; no guard. |
