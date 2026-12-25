# Phase 3.1 Results — Selection Strategy Benchmark & Negative Alpha Research

**Data version:** `dv_aa0f5ec7e4e8` (AKShare 1.20.94; 12,037,296 stock daily bars,
5,842 bar symbols, 5,925 reference symbols incl. delistings, 2015-01-05..2026-12-23).
**Warehouse:** `/Users/zhiyutian/quantlab/data` (read-only).
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts/experiments/phase3_1/`.
**Experiment config:** `configs/experiments/phase3_1.yaml`, config hash
`d4cb38f1abbc831b`.
**Research stage:** **exploratory** — 2016–2025 (including 2023–2025) was
already viewed in Phase 2; no interval is presented as pristine out-of-sample.
All numbers are real warehouse results; no synthetic data is used in any result
below; synthetic fixtures are labelled TEST DATA in tests only. **Not investment
advice.**

Companions: `docs/PHASE3_1_DESIGN.md`, `docs/PHASE3_1_REVIEW.md`,
`docs/RANDOM_SELECTION_RESEARCH.md`, `docs/NEGATIVE_ALPHA_RESEARCH.md`,
`docs/EXECUTION_GAP_ANALYSIS.md`.

## 1. Unified conditions & commands

- Universe SH+SZ A-shares, listed ≥250 trading days, known ST excluded (research
  mode keeps unknown SH/BJ ST with caveat), missing/zero-volume bars not
  tradable; 30 equal-weight names; `max_weight=0.10`; `cash_buffer=0.01`;
  weekly (last trading day of ISO week close signal → next trading day open);
  initial 100万元; commission 0.03% min 5元; 5 bps adverse slippage per side;
  historical sell stamp duty & transfer fee; board lots (main/ChiNext 100, STAR
  200+1, BSE 100+1); T+1; long-only; no leverage; theoretical price-limit
  model; delisting settled at last close (0% haircut default).
- Benchmarks: CSI500 price index `000905` (excludes dividends, gross) and gross
  equal-weight universe (fractional shares, zero costs, same eligible universe,
  schedule, corporate actions and delisting policy).
- Window modes: primary **trading_days**; sensitivity **valid_observations**
  with research default calendar-span cap `ceil(1.6×20)+20 = 52` days (fixed
  after independent review; stale suspended/resumed values excluded). The
  frozen Phase 2 replication keeps the legacy uncapped `valid_observations`
  semantics via `configs/strategies/reversal_20.yaml`.
- Frozen Phase 2 replication (`p31_rev20_frozen_valid_observations`, config hash
  `232b891ada282975`, input hash `8d37eead…`): cumulative **−97.8935%**,
  annualised −32.9889%, Sharpe −1.5116, max drawdown −97.9963%, final NAV
  21,064.8195, total costs 241,616.8017 — **exact match** to the Phase 2
  artifact (`frozen_replication.json all_match=true`).

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups strategies,attribution,gap_analysis
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups rank_research,rank_engine,filters,capital,regimes
uv run quantlab experiment monte-carlo --runs 1000 --shards 4 --shard 0   # shards 0..3
uv run quantlab experiment monte-carlo --runs 1000 --summary-only --save-representatives
uv run quantlab experiment sensitivity
uv run quantlab experiment report
uv run python scripts/verify_phase2_reference.py --run-id p31_rev20_frozen_valid_observations
```

## 2. Engineering delivered

- **Selection modes** (`portfolio/selection.py`, `strategies/registry.py`,
  `portfolio/config.py`, `portfolio/engine.py`): seeded `random_selection`
  (uniform without replacement, seed keyed by `(seed, signal_date)`),
  `random_buy_and_hold`, `rank_band_reversal` (rank_start/end,
  rank_sample=random|all), `rank_quantile_reversal` (equal-count groups),
  `extreme_momentum`, `high_volatility`, `low_liquidity`, `high_liquidity`,
  quarterly rebalance, plus 13 point-in-time risk filters (`filter_exclude_*`)
  applied after base universe construction/ranking (paired random ordering
  preserved; no future delist/ST used; no look-ahead).
- **Execution-capacity counters** in `info["execution_capacity"]`: minimum
  commission orders/extra cost, lot-rounding gap ratio, liquidity
  reduced/rejected orders, rejection ratio/reasons, cash-constrained orders.
- **BatchExperimentRunner** (`experiments/batch.py`): shared read-only
  DataPortal + cached prepared bars / factor panels / snapshots / dense
  matrices / presence matrices; per-run independent accounts; checkpointed
  JSONL results + compact NAV `.npy`; status/ETA; resume; retry; per-task skip
  key includes window mode + calendar-span cap; contiguous shard support.
- **Orchestrator & analysis** (`experiments/phase31.py`,
  `experiments/research_layer.py`), empty/`--json` CLI (`quantlab experiment
  status|run|resume|compare|monte-carlo|sensitivity|attribution|report`),
  Chinese 25-section interactive report + auto Markdown summary
  (`report/phase31_html.py`).
- **Tests:** `uv run ruff check .` clean; `uv run pytest -o addopts="" -q` →
  **244 passed, 1 skipped** (224 baseline + 20 Phase 3.1 unit/integration/
  report tests; skipped = opt-in live AKShare test). New tests cover seed
  determinism/uniformity, random no-look-ahead, rank-band/quantile bounds,
  risk-filter hand cases, gap/resume filter timing, paired random ordering, no
  future delisting filter, batch == single-run & account isolation,
  checkpoint/resume/failure retention, price risk filter, batch window/span
  skip key, cost/lot counters, attribution/helper stats, report byte-identical
  regeneration and CLI status/compare/report.
- **Independent verification:** reference script on frozen run 11/11 checks
  pass (details `docs/PHASE3_1_REVIEW.md`); independent ledger replay of
  trading_days production run: 20,133/20,133 trades, 2,430/2,430 cash & share
  days, NAV identity 0 mismatch.

## 3. Group 1 — strategy comparison (trading_days)

All values full engine, net of costs; 10 seeds for moderate random bands, 20
seeds for random buy-and-hold; see `strategies_summary.json` for seed ranges.
K = gross equal-weight universe benchmark (fractional shares, zero costs);
L = CSI500 price index (excludes dividends).

| ID | Strategy | Cum | Ann | Vol | Sharpe | Sortino | Calmar | Max DD | Excess vs CSI500 | Excess vs EW | Turnover | Cost/avg NAV | Profit yrs | Random pct |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | Extreme Reversal | −87.14% | −19.16% | 27.85% | −0.623 | −0.825 | −0.212 | −90.41% | −85.17 pp | −142.99 pp | 59.4× | 82.2% | 1 | 0.0% |
| B | Extreme Momentum | −98.65% | −36.02% | 19.37% | −2.206 | −2.641 | −0.365 | −98.67% | −96.68 pp | −154.50 pp | 48.0× | 84.5% | 0 | 0.0% |
| C | Moderate Reversal 1 (31–100, random 30, 10 seeds) | −21.19% | −2.63% | 28.69% | +0.051 | +0.069 | −0.036 | −70.94% | −19.22 pp | −77.04 pp | 87.4× | 108.1% | 5.3 | 99.9% |
| C_band | rank 31–100 whole band EW | −11.64% | −1.28% | 26.35% | +0.084 | +0.113 | −0.019 | −67.43% | −9.67 pp | −67.49 pp | 71.0× | 104.1% | 5.0 | 100.0% |
| D | Moderate Reversal 2 (101–300, random 30) | −28.67% | −3.69% | 27.06% | −0.004 | −0.004 | −0.049 | −70.82% | −26.70 pp | −84.52 pp | 92.9× | 115.4% | 4.3 | 98.7% |
| D_band | rank 101–300 whole band EW | −51.50% | −7.23% | 18.90% | −0.302 | −0.391 | −0.107 | −67.53% | −49.53 pp | −107.35 pp | 51.2× | 149.9% | 3.0 | 73.9% |
| E | Moderate Reversal 3 (301–500, random 30) | −31.14% | −3.88% | 26.28% | −0.019 | −0.024 | −0.056 | −68.05% | −29.17 pp | −86.99 pp | 95.2× | 117.1% | 4.6 | 98.3% |
| E_band | rank 301–500 whole band EW | −68.80% | −11.38% | 17.21% | −0.615 | −0.775 | −0.155 | −73.59% | −66.83 pp | −124.65 pp | 55.7× | 181.7% | 2.0 | 13.6% |
| F | Low Volatility | −35.89% | −4.51% | 12.48% | −0.307 | −0.403 | −0.084 | −53.41% | −33.92 pp | −91.74 pp | 35.6× | 45.5% | 5.0 | 96.1% |
| G | High Volatility | −97.17% | −30.91% | 25.17% | −1.341 | −1.697 | −0.317 | −97.46% | −95.20 pp | −153.02 pp | 35.2× | 61.3% | 0.0 | 0.0% |
| H | Low Liquidity | +318.73% | +16.01% | 21.53% | +0.798 | +1.070 | +0.347 | −46.10% | +320.70 pp | +262.88 pp | 20.3× | 26.0% | 7.0 | 100.0% |
| I | High Liquidity | −79.13% | −15.00% | 23.20% | −0.584 | −0.779 | −0.182 | −82.40% | −77.16 pp | −134.98 pp | 13.8× | 21.5% | 2.0 | 0.6% |
| J | Random Selection (seed 0) | −68.16% | −11.19% | 23.13% | −0.396 | −0.510 | −0.139 | −80.77% | −66.19 pp | −124.01 pp | 94.9× | 127.6% | 4.0 | 15.6% |
| K | Equal Weight Universe (gross) | +55.85% | +4.71% | 24.64% | +0.311 | +0.411 | +0.095 | −49.81% | +57.82 pp | 0.00 pp | — | 0 | 6 | — |
| L | CSI500 Price Index | −1.97% | −0.21% | 22.51% | +0.104 | +0.141 | −0.004 | −47.23% | 0.00 pp | −57.82 pp | — | 0 | 5 | — |
| M | Random Buy & Hold (20-seed mean) | +3.35% | +0.26% | 21.77% | +0.120 | +0.161 | +0.007 | −48.09% | +5.32 pp | −52.50 pp | 0.12× | 0.1% | 5.35 | 100.0% |

`Random pct` = percentile of the active strategy's cumulative return in the
1000-run random-selection distribution (higher = better). H Low Liquidity has
severe capacity/ST/microcap caveats — see §7 and `NEGATIVE_ALPHA_RESEARCH.md`.

### Window sensitivity — valid_observations (research span cap 52 days)

| ID | 策略 | 累计 | 年化 | 波动 | Sharpe | Sortino | Calmar | 最大回撤 | 换手 | 成本/均值净值 | 盈利年度 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | Extreme Reversal | -86.38% | -18.68% | 27.93% | -0.599 | -0.794 | -0.208 | -89.78% | 58.84× | 81.28% | 1.0 |
| B | Extreme Momentum | -98.65% | -35.99% | 19.40% | -2.200 | -2.635 | -0.365 | -98.67% | 46.72× | 83.15% | 0.0 |
| C | Moderate Reversal 1 (rank 31-100, random 30) | -17.08% | -2.02% | 28.74% | 0.073 | 0.098 | -0.028 | -68.86% | 87.18× | 107.15% | 5.7 |
| C_band | Moderate Reversal 1 whole band (rank 31-100 EW) | -17.76% | -2.01% | 26.16% | 0.054 | 0.073 | -0.030 | -67.87% | 70.18× | 104.49% | 5.0 |
| D | Moderate Reversal 2 (rank 101-300, random 30) | -22.70% | -2.74% | 27.35% | 0.036 | 0.048 | -0.039 | -68.89% | 93.55× | 115.03% | 4.6 |
| D_band | Moderate Reversal 2 whole band (rank 101-300 EW) | -51.38% | -7.21% | 18.88% | -0.301 | -0.390 | -0.107 | -67.53% | 51.09× | 149.90% | 3.0 |
| E | Moderate Reversal 3 (rank 301-500, random 30) | -34.52% | -4.34% | 26.07% | -0.039 | -0.051 | -0.061 | -70.34% | 94.63× | 117.25% | 4.3 |
| E_band | Moderate Reversal 3 whole band (rank 301-500 EW) | -68.93% | -11.42% | 17.24% | -0.616 | -0.777 | -0.155 | -73.59% | 55.79× | 181.36% | 3.0 |
| F | Low Volatility | -35.96% | -4.52% | 12.49% | -0.307 | -0.404 | -0.085 | -53.41% | 35.44× | 45.28% | 5.0 |
| G | High Volatility | -97.20% | -30.98% | 25.37% | -1.332 | -1.687 | -0.318 | -97.48% | 34.94× | 61.28% | 0.0 |
| H | Low Liquidity | 320.56% | 16.06% | 21.53% | 0.801 | 1.075 | 0.351 | -45.78% | 20.24× | 25.91% | 7.0 |
| I | High Liquidity | -80.00% | -15.37% | 23.07% | -0.607 | -0.809 | -0.185 | -83.31% | 13.40× | 21.21% | 3.0 |
| J | Random Selection (weekly, seed 0) | -68.16% | -11.19% | 23.13% | -0.396 | -0.510 | -0.139 | -80.77% | 94.85× | 127.61% | 4.0 |
| M | Random Buy and Hold (initial 30, mean of 20 seeds) | 3.35% | 0.26% | 21.77% | 0.120 | 0.161 | 0.007 | -48.09% | 0.12× | 0.10% | 5.35 |
| K | Equal Weight Universe (gross benchmark) | 55.85% | 4.71% | 24.64% | 0.311 | 0.411 | 0.095 | -49.81% | - | - | 6 |
| L | CSI500 Price Index (000905) | -1.97% | -0.21% | 22.51% | 0.104 | 0.141 | -0.004 | -47.23% | - | - | 5 |

注：`valid_observations` 敏感性实验使用研究默认日历跨度上限 52 天（独立审查 P1-4 修复），与 `trading_days` 结果接近；冻结 Phase 2 复现（`p31_rev20_frozen_valid_observations`）保留未设上限的旧语义，累计 −97.8935% 精确匹配 Phase 2；H 在两种窗口下分别为 +318.7% / +320.6%，M 不变（不使用因子窗口）。所有结果均为探索性。


## 4. Group 2 — Monte Carlo random selection

See `docs/RANDOM_SELECTION_RESEARCH.md` for full detail. 1000 weekly random
30-name draws (seeds 0..999, executed as four contiguous resumable shards;
checkpoints 10/100/1000):

- Mean final NAV **423,051元** (median 408,453); mean cumulative **−57.69%**
  (median −59.15%, std 10.73%, min −82.94%, max −19.75%); 5%–95% quantiles
  −72.71% / −65.21% / −59.15% / −50.99% / −37.25%.
- Profit probability **0.00% (0/1000)**; beat CSI500 0/1000; beat gross EW 0/1000;
  loss worse than 50% **77.70% (777/1000)**; loss worse than 90% 0/1000.
- Mean Sharpe −0.274; mean max drawdown −75.01%.
- Checkpoints: N=10 mean −57.10% / median −60.56% / mean NAV 429,019;
  N=100 mean −57.46% / median −60.13% / mean NAV 425,354; N=1000 as above.
- Random **buy-and-hold** (M, 20 seeds, same universe/costs) +3.35% mean
  (+11.16% seed 0), Sharpe +0.120, turnover 0.12×, cost 0.1% — most of the
  weekly random loss is turnover/cost (~99% weekly replacement, ~13%/yr
  proportional cost + minimum commission/lot frictions), not random stock
  selection itself.
- Active percentiles (trading_days; p_worse = (#{random ≤ active}+1)/(N+1),
  small = active worse; p_better = (#{random ≥ active}+1)/(N+1), small =
  active better): A 0.0% (p_worse .0010), B 0.0% (.0010), G 0.0% (.0010),
  I 0.6% (.0070), J 15.6% (.1568), E 98.3% (.9830), D 98.7% (.9870),
  F 96.1% (.9610), C 99.9% (.9990), C_band 100.0%, H 100.0%, M 100.0%.
- 1000 draws share **one** 2016–2025 market path — not 1000 independent market
  histories; finite-sample p-values describe sampling variation only.
- Extreme/representative runs saved with full artifacts (worst, p05, median,
  p95, best seeds; `mc_representatives.json`).

## 5. Group 3 — rank–return relationship & negative alpha

Full detail: `docs/NEGATIVE_ALPHA_RESEARCH.md`. Research layer (SH+SZ frozen PIT
filters; execution_aware open t+1 → close t+5; weekly ISO label omits weekend
gap; stride annualised includes one weekend gap per 5-day period):

- Decile group curves (10/20/50/100 groups) are **mostly monotonic down with a
  gainer-tail crash**: Spearman group-index vs mean return −0.77/−0.764/−0.701/−0.689
  (trading_days h=5); group 1 (biggest losers decile) +0.158%/5d, group 10
  (biggest gainers) −0.527%/5d; 20/50/100-group peaks 1–3, trough last group.
- Extreme top-N bands (trading_days h=5): losers Top10 **−0.372%** (10d
  −0.574%, 20d −0.858%; future delisted 0.391%, future no-bar 2.27%); Top30
  +0.050%; Top100 +0.166%; Top500 +0.113%; gainers Top10 1d **+0.985%** but
  5d **−1.284%**, 10d −2.229%, 20d −3.415%; gainers Top30 −1.280%/5d; gainers
  Top500 −0.455%. Top10 gainers stride annualised −58.70% (Sharpe −1.351);
  losers Top10 −25.49% (Sharpe −0.556); Top200 losers best research band
  (Sharpe +0.111, annualised −1.13%).
- Extreme-losers Top10 are negative at 5/10/20 days (continued decline);
  extreme gainers continue only intraday at 1 day then mean-revert strongly;
  broad middle positive; both extreme Top-10 tails fail (U-shaped extreme
  tails relative to middle), while decile-level relation is broadly reversal.
- Window sensitivity with span cap 52: valid_observations ≈ trading_days
  (Top10 losers −0.391% vs −0.372%; Top30 +0.057% vs +0.050%; Top10 gainers
  −1.217% vs −1.284%); uncapped legacy valid_observations (frozen Phase 2
  replication only) inflated the loser tail via stale resumption windows.
- Full engine rank–return validation (10/20/50/100 groups + Top-N bands, both
  modes, 388 runs): all engine group/band portfolios are negative at 1M because
  weekly trading of 93–270 names incurs large minimum-commission/lot/cash drag;
  losers Top10 −99.37%, Top30 −87.14%, Top100 −44.34%, Top200 −38.18%,
  Top500 −48.22%; gainers Top10 −99.51%, Top30 −98.65%, Top500 −74.96%;
  10-group best group 1 −49.34% (Sharpe −0.354), group 10 −81.83% (Sharpe
  −1.798); 20-group best group 1 −59.44%/worst group 20 −87.94% (valid_obs
  similar). Engine groups are investability/friction checks; research curves
  diagnose ranking shape.
- Low Liquidity H: +318.73% cumulative (ann +16.01%, Sharpe +0.798, MDD −46.10%,
  7/10 positive years: 2016 +35.4%, 2017 −19.4%, 2018 −13.7%, 2019 +31.8%,
  2020 +8.7%, 2021 +55.5%, 2022 −5.2%, 2023 +27.6%, 2024 +0.1%, 2025 +64.9%);
  avg selected daily amount ≈10.7M (median 7.2M), 991 distinct symbols selected,
  90 later delisted, 51 current ST/*ST names; 26 delisting settlements realized
  −150,321元; costs 451,562元 (26.0% avg NAV), turnover 20.3×. Stress tests
  (`low_liquidity_supplemental.json`): exclude price<2 +346.5%, <5 +306.8%,
  strict ST (SZ-covered only) +358.2%, exclude bottom 5% liquidity +114.6%,
  prev-volume 10% cap at 1M +330.8%, 1% cap at 1M +393.7%, 100M+10% cap
  +267.4% (ann +14.45%, Sharpe .843), 100M+1% cap +90.3% (ann +6.90%, Sharpe
  .966, 70% cash). Capacity/market impact not modelled; historical SH/BJ ST
  unknown; do not treat as investable capacity.
- Low Volatility F: 5/10 positive years (2017,2019,2021,2024,2025), cumulative
  −35.89%, Sharpe −0.307, MDD −53.41%; reduces drawdown vs random (MDD
  percentile 100%) but no positive absolute alpha; regime tables show it is
  not "bear-only" (PIT/ex-post tables in report §9 and `regimes.json`).

## 6. Group 4 — negative-alpha risk filters

Paired design: random / moderate-reversal strategies use 5 paired fixed seeds and the same seeded permutation (filter = restriction of the same random order); deterministic strategies are single-pair. All filters are PIT signal-date information only; no future delisting/ST. The full 13-filter × 6-strategy tables are in `filters_runs.parquet` / `filters_summary.parquet` / report §20. Key results (trading_days; EW universe is gross benchmark):

| 策略 | 过滤器 | 基准年化 | 过滤后年化 | Δ年化 | 基准Sharpe | 过滤后Sharpe | ΔSharpe | Δ最大回撤 | 基准平均可选 | 过滤后平均可选 | 过滤后平均持仓 | 过滤后换手 | 退市结算 | 种子改善数 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| random_selection | F2 | -7.83% | -7.79% | 0.04% | -0.231 | -0.230 | 0.001 | -0.19% | 3749 | 3719 | 29.9 | 95.5 | 0.8 | 3/5 |
| random_selection | F5 | -7.83% | -8.09% | -0.26% | -0.231 | -0.247 | -0.017 | -0.52% | 3749 | 3564 | 29.9 | 95.5 | 1.0 | 1/5 |
| random_selection | F6 | -7.83% | -8.48% | -0.65% | -0.231 | -0.269 | -0.039 | -1.09% | 3749 | 3377 | 29.9 | 95.5 | 1.0 | 1/5 |
| random_selection | R1 | -7.83% | -7.01% | 0.81% | -0.231 | -0.193 | 0.038 | 1.83% | 3749 | 3695 | 30.0 | 95.7 | 0.2 | 5/5 |
| random_selection | R2 | -7.83% | -6.84% | 0.98% | -0.231 | -0.185 | 0.046 | 2.26% | 3749 | 3647 | 29.9 | 96.1 | 0.2 | 5/5 |
| random_selection | R5 | -7.83% | -7.85% | -0.02% | -0.231 | -0.230 | 0.001 | 0.20% | 3749 | 3718 | 29.9 | 95.4 | 0.0 | 2/5 |
| random_selection | R6 | -7.83% | -9.03% | -1.21% | -0.231 | -0.287 | -0.057 | -1.05% | 3749 | 3176 | 29.8 | 94.1 | 0.0 | 0/5 |
| random_selection | R7 | -7.83% | -8.57% | -0.74% | -0.231 | -0.269 | -0.039 | -1.35% | 3749 | 3726 | 29.9 | 95.3 | 0.6 | 0/5 |
| low_volatility | F2 | -4.51% | -4.03% | 0.47% | -0.307 | -0.266 | 0.040 | 1.63% | 3749 | 3719 | 30.3 | 35.6 | 0.0 | 1/1 |
| low_volatility | F5 | -4.51% | -4.23% | 0.28% | -0.307 | -0.279 | 0.028 | 1.63% | 3749 | 3564 | 30.2 | 36.0 | 0.0 | 1/1 |
| low_volatility | F6 | -4.51% | -4.33% | 0.18% | -0.307 | -0.282 | 0.025 | 2.74% | 3749 | 3377 | 30.2 | 36.9 | 0.0 | 1/1 |
| low_volatility | R1 | -4.51% | -4.51% | 0.00% | -0.307 | -0.307 | 0.000 | 0.00% | 3749 | 3695 | 30.3 | 35.5 | 6.0 | 0/1 |
| low_volatility | R2 | -4.51% | -3.63% | 0.88% | -0.307 | -0.233 | 0.073 | 4.28% | 3749 | 3647 | 30.4 | 35.6 | 4.0 | 1/1 |
| low_volatility | R5 | -4.51% | -4.18% | 0.33% | -0.307 | -0.279 | 0.028 | 1.32% | 3749 | 3718 | 30.3 | 35.6 | 0.0 | 1/1 |
| low_volatility | R6 | -4.51% | -3.11% | 1.39% | -0.307 | -0.178 | 0.128 | 1.58% | 3749 | 3176 | 30.3 | 37.4 | 0.0 | 1/1 |
| low_volatility | R7 | -4.51% | -4.06% | 0.45% | -0.307 | -0.269 | 0.038 | 1.73% | 3749 | 3726 | 30.3 | 35.6 | 0.0 | 1/1 |
| extreme_momentum | F2 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3719 | 12.8 | 48.0 | 1.0 | 0/1 |
| extreme_momentum | F5 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3564 | 12.8 | 48.0 | 1.0 | 0/1 |
| extreme_momentum | F6 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3377 | 12.8 | 48.0 | 1.0 | 0/1 |
| extreme_momentum | R1 | -36.02% | -35.95% | 0.07% | -2.206 | -2.256 | -0.049 | 0.01% | 3749 | 3695 | 12.7 | 47.7 | 1.0 | 1/1 |
| extreme_momentum | R2 | -36.02% | -36.00% | 0.02% | -2.206 | -2.213 | -0.007 | -0.00% | 3749 | 3647 | 13.1 | 46.7 | 0.0 | 1/1 |
| extreme_momentum | R5 | -36.02% | -36.02% | -0.00% | -2.206 | -2.213 | -0.007 | -0.00% | 3749 | 3718 | 12.7 | 48.0 | 0.0 | 0/1 |
| extreme_momentum | R6 | -36.02% | -35.11% | 0.91% | -2.206 | -2.210 | -0.004 | 0.21% | 3749 | 3176 | 11.9 | 47.4 | 0.0 | 1/1 |
| extreme_momentum | R7 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3726 | 12.8 | 48.0 | 1.0 | 0/1 |
| moderate_reversal | F2 | -1.74% | -1.74% | 0.00% | 0.084 | 0.084 | 0.000 | 0.00% | 3749 | 3719 | 30.1 | 87.6 | 3.8 | 0/5 |
| moderate_reversal | F5 | -1.74% | 0.00% | 1.74% | 0.084 | 0.000 | -0.084 | 69.91% | 3749 | 3564 | 0.0 | 0.0 | 0.0 | 4/5 |
| moderate_reversal | F6 | -1.74% | 0.00% | 1.74% | 0.084 | 0.000 | -0.084 | 69.91% | 3749 | 3377 | 0.0 | 0.0 | 0.0 | 4/5 |
| moderate_reversal | R1 | -1.74% | -1.23% | 0.50% | 0.084 | 0.102 | 0.018 | 1.07% | 3749 | 3695 | 30.2 | 87.6 | 3.8 | 5/5 |
| moderate_reversal | R2 | -1.74% | -1.65% | 0.09% | 0.084 | 0.087 | 0.003 | 1.34% | 3749 | 3647 | 30.1 | 87.1 | 3.8 | 2/5 |
| moderate_reversal | R5 | -1.74% | -0.18% | 1.56% | 0.084 | 0.139 | 0.056 | 3.31% | 3749 | 3718 | 30.1 | 88.1 | 1.2 | 5/5 |
| moderate_reversal | R6 | -1.74% | -0.01% | 1.73% | 0.084 | 0.146 | 0.062 | 4.72% | 3749 | 3176 | 29.9 | 86.6 | 0.0 | 5/5 |
| moderate_reversal | R7 | -1.74% | -7.34% | -5.61% | 0.084 | -0.152 | -0.236 | -5.41% | 3749 | 3726 | 29.0 | 84.7 | 3.6 | 0/5 |
| equal_weight_universe | F2 | 4.71% | 4.74% | 0.03% | 0.311 | 0.313 | 0.001 | -0.24% | 3749 | 3719 | - | - | 50.0 | 1/1 |
| equal_weight_universe | F5 | 4.71% | 4.45% | -0.25% | 0.311 | 0.302 | -0.010 | -0.79% | 3749 | 3564 | - | - | 49.0 | 0/1 |
| equal_weight_universe | F6 | 4.71% | 4.14% | -0.57% | 0.311 | 0.290 | -0.022 | -1.19% | 3749 | 3377 | - | - | 48.0 | 0/1 |
| equal_weight_universe | R1 | 4.71% | 5.21% | 0.50% | 0.311 | 0.331 | 0.019 | 1.51% | 3749 | 3695 | - | - | 26.0 | 1/1 |
| equal_weight_universe | R2 | 4.71% | 5.15% | 0.45% | 0.311 | 0.329 | 0.017 | 1.57% | 3749 | 3647 | - | - | 0.0 | 1/1 |
| equal_weight_universe | R5 | 4.71% | 4.78% | 0.07% | 0.311 | 0.314 | 0.003 | 0.00% | 3749 | 3718 | - | - | 3.0 | 1/1 |
| equal_weight_universe | R6 | 4.71% | 3.93% | -0.77% | 0.311 | 0.281 | -0.031 | -0.66% | 3749 | 3176 | - | - | 0.0 | 0/1 |
| equal_weight_universe | R7 | 4.71% | 4.00% | -0.71% | 0.311 | 0.284 | -0.027 | -1.54% | 3749 | 3726 | - | - | 52.0 | 0/1 |
| extreme_reversal | F2 | -19.16% | -0.17% | 18.99% | -0.623 | 0.139 | 0.762 | 23.66% | 3749 | 3719 | 30.1 | 83.9 | 3.0 | 1/1 |
| extreme_reversal | F5 | -19.16% | -1.35% | 17.81% | -0.623 | 0.088 | 0.711 | 24.47% | 3749 | 3564 | 30.2 | 93.6 | 1.0 | 1/1 |
| extreme_reversal | F6 | -19.16% | -3.55% | 15.61% | -0.623 | -0.002 | 0.621 | 23.09% | 3749 | 3377 | 30.1 | 95.7 | 1.0 | 1/1 |
| extreme_reversal | R1 | -19.16% | -12.53% | 6.62% | -0.623 | -0.320 | 0.303 | 8.91% | 3749 | 3695 | 29.9 | 60.8 | 55.0 | 1/1 |
| extreme_reversal | R2 | -19.16% | -17.55% | 1.61% | -0.623 | -0.541 | 0.082 | 2.35% | 3749 | 3647 | 29.4 | 60.0 | 25.0 | 1/1 |
| extreme_reversal | R5 | -19.16% | -10.62% | 8.54% | -0.623 | -0.233 | 0.390 | 9.07% | 3749 | 3718 | 29.7 | 62.0 | 1.0 | 1/1 |
| extreme_reversal | R6 | -19.16% | -5.94% | 13.22% | -0.623 | -0.060 | 0.563 | 17.21% | 3749 | 3176 | 29.5 | 63.7 | 0.0 | 1/1 |
| extreme_reversal | R7 | -19.16% | -7.41% | 11.75% | -0.623 | -0.127 | 0.497 | 18.06% | 3749 | 3726 | 30.0 | 71.1 | 16.0 | 1/1 |

Year-by-year stability of annual-return delta vs BASE (number of years with positive mean delta / 10; mean delta):

| 策略 | 过滤器 | 改善年数 | 平均年化差 |
|---|---|---|---|
| random_selection | F2 | 5/10 | 0.08% |
| random_selection | F5 | 6/10 | -0.21% |
| random_selection | R1 | 9/10 | 0.77% |
| random_selection | R2 | 9/10 | 0.87% |
| random_selection | R4 | 10/10 | 2.58% |
| random_selection | R6 | 1/10 | -1.21% |
| random_selection | R7 | 3/10 | -0.69% |
| low_volatility | F2 | 8/10 | 0.59% |
| low_volatility | F5 | 7/10 | 0.36% |
| low_volatility | R1 | 0/10 | 0.00% |
| low_volatility | R2 | 6/10 | 0.69% |
| low_volatility | R4 | 0/10 | 0.00% |
| low_volatility | R6 | 7/10 | 1.68% |
| low_volatility | R7 | 7/10 | 0.55% |
| extreme_momentum | F2 | 0/10 | 0.00% |
| extreme_momentum | F5 | 0/10 | 0.00% |
| extreme_momentum | R1 | 7/10 | -0.13% |
| extreme_momentum | R2 | 5/10 | -0.40% |
| extreme_momentum | R4 | 4/10 | -2.07% |
| extreme_momentum | R6 | 5/10 | 1.03% |
| extreme_momentum | R7 | 0/10 | 0.00% |
| moderate_reversal | F2 | 0/10 | 0.00% |
| moderate_reversal | F5 | 4/10 | -1.02% |
| moderate_reversal | R1 | 7/10 | 0.46% |
| moderate_reversal | R2 | 6/10 | 0.03% |
| moderate_reversal | R4 | 7/10 | 1.78% |
| moderate_reversal | R6 | 7/10 | 1.27% |
| moderate_reversal | R7 | 2/10 | -5.71% |
| equal_weight_universe | F2 | 7/10 | 0.05% |
| equal_weight_universe | F5 | 4/10 | -0.23% |
| equal_weight_universe | R1 | 9/10 | 0.42% |
| equal_weight_universe | R2 | 8/10 | 0.36% |
| equal_weight_universe | R4 | 10/10 | 1.76% |
| equal_weight_universe | R6 | 5/10 | -0.61% |
| equal_weight_universe | R7 | 4/10 | -0.64% |
| extreme_reversal | F2 | 9/10 | 20.11% |
| extreme_reversal | F5 | 7/10 | 18.77% |
| extreme_reversal | R1 | 8/10 | 6.59% |
| extreme_reversal | R2 | 5/10 | 1.36% |
| extreme_reversal | R4 | 9/10 | 5.77% |
| extreme_reversal | R6 | 8/10 | 13.32% |
| extreme_reversal | R7 | 9/10 | 11.88% |

**Reading the filter results (honest, no cherry-picking):**
- F1–F6 (excluding largest 20d losers) have almost no effect on Random Selection (Δ年化 −0.65pp to +0.25pp; F6 −0.65pp) because random picks rarely fall in the extreme-loser tail; on Extreme Momentum they are exactly zero (momentum picks gainers).
- For Random Selection the largest single-variable improvements come from excluding the highest-volatility 5% (R4: Δannualised +2.60pp, ΔSharpe +0.116, ΔMDD +5.5pp) and recent missing-bar/resume filters (R1 +0.81pp, R2 +0.98pp); excluding price<5 (R6: −1.21pp) or decline>30% (R7: −0.74pp) hurts random because cheap/high-beta losers had higher subsequent returns in this sample. R5 (price≥2) ≈0.
- Low Volatility improves modestly with R6 (price≥5: +1.39pp ann, +0.128 Sharpe), R2 (+0.88pp), F2/F1/F7 (+0.45–0.47pp), R5 (+0.33pp); R3 low-liquidity exclusion −0.37pp; R1/R4 are inert because low-vol holdings rarely have gaps or top-5% volatility.
- Moderate Reversal (rank 31–100) is unchanged by F1/F2; F3/F5/F6 remove the whole band (filtered avg positions=0, strategy holds cash: Δannualised +1.74pp vs base is a **degenerate cash result, not alpha**; Sharpe worsens by −0.084). R5 +1.56pp, R4 +1.56pp, R6 +1.73pp, R3 +0.70pp, R1 +0.50pp; R7 (exclude decline>30% within 31–100) −5.61pp (it removes the strongest reversal names in the band).
- Equal-Weight Universe: R4 (exclude top 5% vol) +1.80pp ann, R1 recent-gap +0.50pp, R2 recent-resume +0.45pp; F5/F6/R6/R7 −0.25 to −0.77pp; F1/F2/F4/R5 ≈0.
- Extreme Reversal (supplemental): excluding the top 10–100 / 1–10% losers, price<5 or recent-gap lifts annualised from −19.16% to roughly −0.2%~−6.0% (Δ +6.6 to +19.0pp; Sharpe +0.30 to +0.76; e.g. F2 −0.17% ann, F5 −1.35%, R6 −5.94%), i.e. the original loss was concentrated in the most extreme, often suspended/cheap tail; this is effectively tilting toward moderate reversal and is not a free improvement (turnover rises 15–36×; combinations exploratory).
- Multi-filter combinations (C1 top5%+gap20+highvol5%, C2 top5%+gap20+price≥2+decline>30%; exploratory, all attempts recorded): Random C1 +2.57pp ann (5/5 seeds) but C2 −0.19pp; EW C1 +2.10pp, C2 −0.42pp; Extreme Reversal C1 +19.35pp, C2 +16.97pp; Low Vol +0.28/+0.26pp; Moderate Reversal C1/C2 again remove the whole band (cash, degenerate); Extreme Momentum ≈0. Combos are not validated out-of-sample.
- Year-by-year stability (`filter_yearly.parquet`, 780 strategy×filter×year rows; summary `filter_yearly_summary.json` / report §20): signs vary across years; no single filter improves every year for every strategy. **No filter combination should be tuned on 2016–2025; treat as Phase 3.5 hypotheses.**


## 7. Group 5 — position-count × rebalance-frequency sensitivity

Full grid = positions {10,20,30,50,100,200,300} × frequencies {daily, weekly, biweekly(10d), monthly, quarterly} × 4 strategies × 2 window modes = 280 cells (`sensitivity.parquet`); no best-only cherry-picking — full grid is in report §16–17.

| 窗口 | 策略 | 30只: 日频 年化/Sharpe | 周频 | 双周 | 月频 | 季频 |
|---|---|---|---|---|---|---|
| trading_days | extreme_reversal | -36.04%/-1.67 | -19.16%/-0.62 | -17.69%/-0.57 | -11.83%/-0.30 | -10.69%/-0.29 |
| trading_days | extreme_momentum | -38.59%/-2.64 | -36.02%/-2.21 | -33.39%/-1.79 | -26.58%/-1.09 | -20.19%/-0.71 |
| trading_days | low_volatility | -7.03%/-0.54 | -4.51%/-0.31 | -2.50%/-0.13 | -0.30%/0.04 | 1.90%/0.21 |
| trading_days | random_selection | -42.78%/-3.69 | -11.19%/-0.40 | -2.37%/0.02 | -0.36%/0.11 | -3.52%/-0.03 |
| valid_observations | extreme_reversal | -34.96%/-1.59 | -18.68%/-0.60 | -18.58%/-0.62 | -11.80%/-0.30 | -9.66%/-0.25 |
| valid_observations | extreme_momentum | -38.52%/-2.65 | -35.99%/-2.20 | -33.18%/-1.77 | -26.50%/-1.10 | -20.37%/-0.72 |
| valid_observations | low_volatility | -6.95%/-0.53 | -4.52%/-0.31 | -2.68%/-0.14 | -0.65%/0.02 | 2.18%/0.23 |
| valid_observations | random_selection | -42.78%/-3.69 | -11.19%/-0.40 | -2.37%/0.02 | -0.36%/0.11 | -3.52%/-0.03 |

Parameter-space stability (per strategy/mode, across all 35 cells; max-drawdown positive-cells = drawdown shallower than −50%):

| 窗口 | 策略 | 年化最佳格/中位/标准差/正格 | Sharpe最佳格/中位/标准差/正格 | 最大回撤最佳/中位/标准差/浅回撤格 |
|---|---|---|---|---|
| trading_days | extreme_reversal | 300/quarterly -1.63% (中位 -11.83%; ±0.134; 正值/浅回撤 0/35) | 300/monthly -0.009 (中位 -0.328; ±0.716; 正值/浅回撤 0/35) | 300/monthly -44.50% (中位 -84.89%; ±0.173; 正值/浅回撤 3/35) |
| trading_days | extreme_momentum | 300/quarterly -6.57% (中位 -26.13%; ±0.102; 正值/浅回撤 0/35) | 300/quarterly -0.444 (中位 -1.660; ±0.760; 正值/浅回撤 0/35) | 300/quarterly -55.11% (中位 -95.41%; ±0.105; 正值/浅回撤 0/35) |
| trading_days | low_volatility | 300/quarterly 3.74% (中位 -2.08%; ±0.043; 正值/浅回撤 10/35) | 300/quarterly 0.328 (中位 -0.090; ±0.364; 正值/浅回撤 12/35) | 200/quarterly -36.74% (中位 -45.65%; ±0.108; 正值/浅回撤 23/35) |
| trading_days | random_selection | 100/quarterly 1.76% (中位 -6.52%; ±0.152; 正值/浅回撤 3/35) | 100/quarterly 0.190 (中位 -0.154; ±1.588; 正值/浅回撤 15/35) | 300/quarterly -43.20% (中位 -60.61%; ±0.197; 正值/浅回撤 6/35) |
| valid_observations | extreme_reversal | 300/quarterly -1.68% (中位 -11.76%; ±0.134; 正值/浅回撤 0/35) | 300/quarterly -0.023 (中位 -0.316; ±0.708; 正值/浅回撤 0/35) | 300/monthly -44.71% (中位 -83.43%; ±0.171; 正值/浅回撤 3/35) |
| valid_observations | extreme_momentum | 300/quarterly -6.75% (中位 -26.50%; ±0.101; 正值/浅回撤 0/35) | 300/quarterly -0.462 (中位 -1.699; ±0.752; 正值/浅回撤 0/35) | 300/quarterly -55.81% (中位 -95.41%; ±0.104; 正值/浅回撤 0/35) |
| valid_observations | low_volatility | 300/quarterly 3.72% (中位 -2.18%; ±0.043; 正值/浅回撤 10/35) | 300/quarterly 0.328 (中位 -0.098; ±0.366; 正值/浅回撤 11/35) | 200/quarterly -36.85% (中位 -46.38%; ±0.107; 正值/浅回撤 22/35) |
| valid_observations | random_selection | 100/quarterly 1.76% (中位 -6.52%; ±0.152; 正值/浅回撤 3/35) | 100/quarterly 0.190 (中位 -0.154; ±1.588; 正值/浅回撤 15/35) | 300/quarterly -43.20% (中位 -60.61%; ±0.197; 正值/浅回撤 6/35) |

Observation: for all four strategies slower rebalancing reduces turnover/cost and improves annualised return and Sharpe monotonically from daily to quarterly at 30 names (e.g. extreme reversal daily −36.0% → weekly −19.2% → quarterly −10.7%; random daily −42.8% → weekly −11.2% → monthly −0.36% → quarterly −3.5% in trading_days; low volatility quarterly +1.9% ann/Sharpe 0.206). Extreme reversal and extreme momentum have **0/35 positive-annualised cells**; low volatility 10/35; random 3/35. Holding-count effects are non-monotonic for extreme reversal/momentum and improve for low volatility/random at larger N; `valid_observations` (span cap 52) is very close to `trading_days`. This is parameter-stability description, not permission to pick the best cell after seeing 2016–2025.


## 8. Group 6 — capital scale & liquidity constraints

Full table `capital.parquet` (5 strategies × 7 capital levels, prior-day-volume
10% participation cap; 1M with this cap is slightly more permissive than
`open_full` — e.g. extreme reversal −86.54% vs −87.14%; at 1M, liquidity binds
for only 0–10 orders in most strategies):

| Capital | Extreme Reversal ann / Sharpe / avg pos / cash util | Low Liq ann / Sharpe / avg pos | Random(seed0) ann / Sharpe | Extreme Momentum ann / Sharpe |
|---:|---|---|---|---|
| 10万 | −21.97% / −1.329 / 17.6 / 48.6% | +13.27% / .771 / 29.3 | −20.99% / −2.143 | −19.75% / −2.294 |
| 50万 | −18.52% / −0.653 / 27.6 / 82.6% | +16.05% / .806 / 30.7 | −14.46% / −0.643 | −31.27% / −2.175 |
| 100万 | −18.77% / −0.604 / 29.2 / 89.7% | +16.35% / .812 / 30.5 | −11.19% / −0.396 | −36.02% / −2.206 |
| 500万 | −18.26% / −0.514 / 30.6 / 98.0% | +17.14% / .839 / 30.5 | −9.65% / −0.287 | −44.85% / −2.242 |
| 1000万 | −17.64% / −0.482 / 30.7 / 98.9% | +18.11% / .881 / 30.9 | −9.73% / −0.287 | −48.24% / −2.259 |
| 5000万 | −15.74% / −0.407 / 31.1 / 99.3% | +16.90% / .892 / 36.1 | −9.71% / −0.284 | −54.48% / −2.302 |
| 1亿 | −14.19% / −0.347 / 31.9 / 99.2% | +14.45% / .843 / 39.2 | −9.50% / −0.279 | −56.24% / −2.296 |

Key readings: at 10万–50万, board lots/100-share minimum and minimum commission
dominate: average positions fall (extreme reversal 17.6 at 10万; extreme
momentum 5.9 at 10万; random 11.7), cash utilisation 15–49%, minimum-commission
orders reach 3,566–17,809 per run, lot-rounding gaps 21–75% of rebalanced equity;
extreme reversal/random/low-vol performance improves with capital until
min-commission drag subsides; extreme momentum worsens with capital as more
names become affordable (buying more of the worst tail); low liquidity stays
positive across all capital levels but liquidity-constraint orders rise from 1
(10万) to 13,375 (1亿), cash falls to 79% and returns decline from +18.11%
(1000万) to +14.45% (1亿) at 10% participation. At 100M + 1% participation
(`low_liquidity_supplemental.json`) low liquidity falls to +6.90% ann with 70%
cash. **Market impact, spread widening and order-book depth are not modelled —
these are mechanical sensitivities, not real strategy capacity.**

## 9. Group 7 — stepwise trading-cost attribution & gap reconciliation

Full detail: `docs/EXECUTION_GAP_ANALYSIS.md`. Chain closes exactly (residual
−4.4e-16 log); A→production log difference −1.7040; A0→production −2.9842;
research full-roundtrip cost label A0→A −1.2802 log (≈13%/yr over-charge);
B0→C exit timing/weekend gap −1.2382 log; C→S2_settle pure engine mechanics
−0.4195; S2_settle→S2_frozen legacy delist +0.8658; S2→S3 limits −0.2560;
S3→S4 lots/cash reserve −0.0128; S4→S5 commission −0.1083; S5→S6 min
commission −0.0198; S6→S7 stamp −0.1977; S7→S8 transfer −0.0036; S8→S9
slippage −0.1209; S9→S10 liquidity cap +0.0161; S10→S11 settle/recycle
−1.3748; S11→production (open_full vs prev_volume_cap) −0.0457. Selection
reconciliation: 506/510 exact Top30 sets (4 mismatches = engine excludes
300372 delisting on next trading day); factor value max abs diff 0.0; ledger
replay 2430/2430 days; independent reference 11/11 checks pass.

## 10. Group 8 — yearly returns & market regimes

Yearly returns (trading_days, net of costs, from saved NAV):

| 策略 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|---|---|---|
| A | -2.20% | -12.73% | -29.73% | 6.81% | -38.88% | -14.74% | -25.88% | -24.04% | -25.91% | -7.63% |
| B | -61.59% | -44.37% | -74.07% | -36.87% | -23.54% | -13.92% | -29.20% | -4.65% | -10.85% | -2.72% |
| C | 6.69% | -29.06% | -29.68% | 35.68% | -16.46% | 0.79% | -21.27% | 6.38% | 13.62% | 36.20% |
| C_band | 8.66% | -26.80% | -28.20% | 32.96% | -17.23% | -1.11% | -15.45% | 2.63% | 20.82% | 35.60% |
| D | -7.23% | -23.74% | -34.16% | 28.37% | -2.02% | -0.01% | -19.29% | -0.08% | 8.12% | 39.65% |
| D_band | -5.71% | -22.81% | -32.18% | 13.86% | -9.10% | -4.90% | -11.92% | -5.29% | 7.10% | 11.72% |
| E | -10.27% | -23.84% | -32.57% | 26.99% | 0.78% | 7.83% | -17.22% | 0.51% | -0.63% | 30.97% |
| E_band | -11.88% | -25.91% | -34.18% | 5.49% | -9.83% | -6.42% | -12.68% | -7.82% | 1.45% | -0.12% |
| F | -4.30% | 2.21% | -46.21% | 7.45% | -4.40% | 3.47% | -7.67% | -4.80% | 28.60% | 1.42% |
| G | -37.50% | -44.70% | -63.53% | -36.62% | -31.86% | -17.05% | -23.05% | -4.32% | -12.24% | -3.05% |
| H | 35.40% | -19.41% | -13.75% | 31.80% | 8.66% | 55.53% | -5.20% | 27.60% | 0.15% | 64.87% |
| I | -34.49% | -12.15% | -37.89% | 11.98% | 14.58% | -6.54% | -37.42% | -11.18% | -11.70% | -0.82% |
| J | -23.88% | -23.17% | -38.64% | 2.15% | 1.15% | 1.50% | -20.02% | -9.93% | -1.42% | 19.12% |
| K | -9.67% | -13.76% | -29.56% | 28.98% | 18.79% | 27.95% | -8.39% | 8.19% | 5.11% | 39.06% |
| L | -17.75% | -0.20% | -33.32% | 26.38% | 20.87% | 15.58% | -20.31% | -7.42% | 5.46% | 30.39% |
| M | -10.61% | -9.57% | -30.42% | 23.01% | 25.47% | 15.76% | -13.26% | -4.74% | 5.94% | 17.50% |

Market regimes (`regimes.json`; monthly returns from NAV; **PIT** buckets use only the previous month-end state — lagged CSI500 trailing 60d return, lagged 20d vol/amount with expanding-median thresholds — to classify the *next* month's strategy return; **ex-post** uses same-month realised trend / month-end state vs full-sample median and is hindsight only):

| 维度 | 状态桶 | A | F | H | J | M | K | L |
|---|---|---|---|---|---|---|---|---|
| pit:trend | bear | 1.08% (14m) | -0.06% (14m) | 2.07% (14m) | 0.40% (14m) | 1.27% (14m) | 1.83% (14m) | 1.87% (14m) |
| pit:trend | bull | -1.85% (15m) | 0.79% (15m) | 2.72% (15m) | 0.38% (15m) | 0.50% (15m) | 1.05% (15m) | -0.37% (15m) |
| pit:trend | sideways | -1.72% (87m) | -0.39% (87m) | 1.04% (87m) | -0.98% (87m) | 0.14% (87m) | 0.50% (87m) | 0.22% (87m) |
| pit:volatility | high_vol | -1.31% (53m) | -0.49% (53m) | 1.57% (53m) | -0.62% (53m) | 0.11% (53m) | 0.80% (53m) | -0.02% (53m) |
| pit:volatility | low_vol | -1.50% (64m) | 0.02% (64m) | 1.31% (64m) | -0.68% (64m) | 0.48% (64m) | 0.65% (64m) | 0.60% (64m) |
| pit:amount | high_amount | -2.16% (86m) | 0.05% (86m) | 1.45% (86m) | -0.90% (86m) | 0.20% (86m) | 0.64% (86m) | 0.16% (86m) |
| pit:amount | low_amount | 1.58% (32m) | -0.60% (32m) | 2.04% (32m) | 0.63% (32m) | 1.11% (32m) | 1.55% (32m) | 1.22% (32m) |
| ex_post:trend | bear | -8.41% (24m) | -3.70% (24m) | -4.11% (24m) | -6.35% (24m) | -5.57% (24m) | -6.27% (24m) | -6.75% (24m) |
| ex_post:trend | bull | 6.77% (28m) | 3.40% (28m) | 7.24% (28m) | 5.38% (28m) | 6.75% (28m) | 8.11% (28m) | 7.95% (28m) |
| ex_post:trend | sideways | -1.79% (67m) | -0.33% (67m) | 1.31% (67m) | -0.89% (67m) | -0.06% (67m) | 0.39% (67m) | -0.16% (67m) |

Readings: Extreme Reversal loses in every year except 2019 (+6.81%); Extreme Momentum has 0/10 positive years; Low Volatility is positive in 5/10 years but not only in bear markets (PIT bull months average +3.0%/mo vs PIT bear −3.5%, though with 80% win rate in PIT bull vs 36% in PIT bear; ex-post bear months are positive for F while A is negative); Low Liquidity H is positive in 7/10 years and across PIT buckets (but see capacity/ST caveats); Random Buy & Hold is positive in 6/10 years. PIT vs ex-post definitions differ materially — ex-post is not a real-time signal.

Random selection style exposure (seed 0 artifact, signal-date percentiles): amount20 0.509, price 0.486, volatility20 0.488 — near 0.5, consistent with uniform sampling over the eligible universe (no deliberate small-cap factor tilt beyond universe composition; board mix {"chinext": 3330, "main": 11326, "star": 674}). Historical market cap/industry are unavailable.


## 11. Performance & resource consumption

BatchExperimentRunner benchmark (Apple M3 Max 36GB; shared DataPortal/prepared/factor/snapshot/dense caches; thread caps used to bound contention): single Phase 2 portfolio run 7.1s (valid_observations) / 9.1s (trading_days); first warm batch run (random weekly) ≈1.3–2.0s per run after context load (cold context ≈2.0s load + 2.6s prepare + factor once); 1000 Monte Carlo runs completed via four contiguous resumable shards with compact NAV `.npy` + JSONL records (no per-run order/position dumps); extreme/representative runs (~5) saved with full artifacts under `artifacts/backtests/p31_mc_seed*`. Shared-input batch results are tested identical to a single engine run; caches do not change trading semantics.

| 组 | 观察耗时 (wall / process CPU) | tasks/rows |
|---|---|---|
| strategies (120 runs, both modes) | ~521 s wall (single process incl. factor panels; 1 thread under shared CPU) | 120 |
| rank research (research layer, both modes, 1,560 rows) | 211.82 s | 1,560 |
| rank engine (388 runs, both modes) | two parallel resumable mode jobs; observed process CPU ≈13.6 min (td) / ≈12.4 min (vo); ~3–10 s/run depending on group size | 388 |
| filters (322 runs incl. valid subset + combos) | two parallel mode jobs; observed process CPU ≈11 min each mode; ~3–5 s/run after factor caches | 322 |
| sensitivity (280 runs, both modes) | two parallel mode jobs; observed process CPU ≈10 min (td) / ≈9 min (vo); ~2–20 s/run (daily/large-N slowest) | 280 |
| capital (35 runs, 5 strategies × 7 capital levels) | ~3–4 min (single process) | 35 |
| regimes | 8.45 s | — |
| attribution (10 step runs + theoretical) / gap (paper + supplement + research layer) | 124.08 s / 115.24 s | — |
| Monte Carlo 1000 runs (4 parallel shards) | shard status elapsed 472 / 498 / 540 / 519 s including checkpoint restarts & summary passes; steady-state ≈2.3–2.6 s/run; 1000-run CPU ≈40 min | 1,000 |

(Note: batch `meta.json` elapsed/ETA reflect the most recent resume session if a job was restarted after the Orca session interruption; the observed totals above are taken from job logs, process CPU times and shard status records.)

Peak RSS observed: wrapper/context processes 1.5–3.0 GB during batch jobs; research-layer/engine rank processes 2.5–5.5 GB; the four MC shards together ≈6–8 GB. Disk: compact `results.jsonl` (~5 MB for 1000 MC runs) + NAV arrays (~19 MB) + summary parquet/JSON; full artifacts only for key/extreme runs (each ~20–30 MB). Monte Carlo 10/100/1000 checkpoint runs use the same seed prefixes; elapsed/ETA persisted in each job `status.json`.


## 12. Report & review

- Chinese interactive HTML report: `artifacts/experiments/phase3_1/report.html`
  (25 sections, title 《A股选股策略对照实验与负Alpha研究 2016—2025》, 15-question
  answers, auto `summary.md`); regenerate with `uv run quantlab experiment
  report`. Regeneration byte-identical verified on synthetic fixture test; final
  real report regenerated twice and inspected in headless Chrome (charts, tables,
  Chinese fonts, layout).
- Independent review (fresh context): no P0; 4 P1 (price-filter plumbing, regime
  alignment/ex-ante, nonlinearity reporting, valid_observations span cap) and
  9 P2 findings fixed with tests (plus 3 artifact-QA issues found during reruns; see review doc §2); affected groups rerun. Details:
  `docs/PHASE3_1_REVIEW.md`.

## 13. Data quality & research limitations

- Research stage exploratory: 2016–2025 (incl. 2023–2025) already viewed in Phase 2; not pristine out-of-sample.
- No historical free-float market cap or industry classification → no size/industry neutralisation; style proxies only (price, amount, volatility, ST, delisting).
- Historical ST only Shenzhen (name-change proxy); SH/BJ ST is UNKNOWN (research mode keeps unknown with caveat; strict mode excludes them).
- Historical limit pools only recent ~14 trading days → theoretical price-limit approximation; not observed queue membership.
- Suspension history incomplete; missing/zero-volume bars treated as untradable and marked at last close.
- Delistings SSE+SZSE only; default settle at last close 0% haircut; haircut sensitivity in report §21.
- Dividend pay dates mostly missing (ex-date cash approximation); dividend tax not progressive; adj-factor reconciliation applied.
- Monte Carlo 1000 runs share one market history, one universe and one cost model; empirical p-values are not independent-sample tests.
- Capital/liquidity results use prior-day-volume participation caps only; market impact/spread/depth/capacity not modelled; low-liquidity H especially is not investable-capacity evidence.
- Research-layer execution_aware labels (weekly ISO open→close) omit overnight/weekend gaps and charge full weekly round-trip costs; not tradable; full-engine numbers are authoritative.
- Multi-filter combinations are exploratory; no multiple-testing-adjusted claims of stable alpha; no parameter tuning on 2016–2025.
- Existing data gaps in `gaps` (see report §23 and `docs/DATA_COVERAGE.md`).


## 14. Final 15-question answers

1. **初始100万元，随机选股十年后平均剩多少钱？** 1000 次随机选股（每周从可投资池均匀随机选 30 只，等权，含全部交易成本与约束）期末平均净值 423,051 元（中位数 408,453 元），即平均剩余约 42.3 万元；平均累计收益 -57.69%，中位数累计收益 -59.15%。所有 1000 次共享同一段 2016–2025 市场历史。
2. **随机选股十年后盈利的比例是多少？** 随机选股十年后盈利（期末净值 > 100 万元）的比例为 0.00%（0/1000 次）；亏损超过 50% 的比例 77.70%，亏损超过 90% 的比例 0.00%。
3. **原始亏损98%的策略在随机分布中排第几？** 冻结 Phase 2 原始 reversal_20 策略（valid_observations 窗口）累计收益 -97.89%，在 trading_days 随机分布中百分位约 0.0%（分布中仅 0 次更差或持平，注意窗口定义不同，仅作参照）；统一 trading_days 窗口的 Extreme Reversal 累计收益 -87.14%，随机分布百分位 0.0%（单侧经验 p(主动差于随机)=0.0010，p 值= (#随机≤主动+1)/(N+1)）。
4. **选择涨幅最大的30只股票表现如何？** Extreme Momentum（过去 20 日涨幅最大 30 只，trading_days 窗口）累计收益 -98.65%，年化 -36.02%，Sharpe -2.206，最大回撤 -98.67%，平均持仓 12.8 只，盈利年度 0.0/10；随机分布百分位 0.0%。
5. **选择温和下跌股票表现如何？** 跌幅排名31–100随机30只: 累计 -21.19%/年化 -2.63%/Sharpe 0.051（10 个种子均值，累计收益范围 -48.79%~5.70%）；整段等权: 累计 -11.64%/年化 -1.28%/Sharpe 0.084；101–300: 累计 -28.67%/年化 -3.69%/Sharpe -0.004（10 个种子均值，累计收益范围 -47.29%~13.02%）；整段等权: 累计 -51.50%/年化 -7.23%/Sharpe -0.302；301–500: 累计 -31.14%/年化 -3.88%/Sharpe -0.019（10 个种子均值，累计收益范围 -44.39%~-16.56%）；整段等权: 累计 -68.80%/年化 -11.38%/Sharpe -0.615。
6. **哪种基础策略的风险调整收益相对较好？** 在统一条件下，风险调整收益相对最好的是 H Low Liquidity：Sharpe 0.798、年化 16.01%、最大回撤 -46.10%；Calmar 最高为 H Low Liquidity（0.347）。但 H 为低流动性/小微盘策略（所选股票平均日成交额约千万元级、含 90 只后来退市的股票及大量当前 ST/*ST 名称；历史沪市 ST 状态不可得，research 模式保留未知 ST），且引擎用固定 5bps 滑点+前一日成交量参与率上限，未建模市场冲击/盘口深度/容量；该结果不可直接视为可交易容量。压力测试：1 亿元资金、10% 成交量上限时年化 14.45%/Sharpe 0.843；1% 成交量上限时年化 6.90%/Sharpe 0.966（现金权重 70.09%）。在更传统、可投资性更高的策略中，全市场等权毛基准 K（Sharpe 0.311）、随机买入持有 M（Sharpe 0.120）风险调整相对较好；C 温和反转排名 31–100 的 Sharpe 为 0.051。
7. **低波动策略是否具有持续性？** 低波动策略（F）trading_days 累计 -35.89%、年化 -4.51%、Sharpe -0.307、最大回撤 -53.41%；10 年中有 5 年为正。PIT 熊市月份平均月收益 -0.06%（14 个月），PIT 牛市月份平均月收益 0.79%（15 个月）。是否具持续性应以跨年度与市场状态表为准；这只是 2016–2025 单一路径上的观察，不能据此断言未来有效。
8. **排除极端下跌股票能否改善其他策略？** 随机选股: F1 Δ年化 0.25%/ΔSharpe 0.011，F2 Δ年化 0.04%/ΔSharpe 0.001，F3 Δ年化 -0.21%/ΔSharpe -0.012，F4 Δ年化 0.15%/ΔSharpe 0.006，F5 Δ年化 -0.26%/ΔSharpe -0.017，F6 Δ年化 -0.65%/ΔSharpe -0.039，R1 Δ年化 0.81%/ΔSharpe 0.038，R2 Δ年化 0.98%/ΔSharpe 0.046，R3 Δ年化 -0.17%/ΔSharpe -0.006，R4 Δ年化 2.60%/ΔSharpe 0.116，R5 Δ年化 -0.02%/ΔSharpe 0.001，R6 Δ年化 -1.21%/ΔSharpe -0.057，R7 Δ年化 -0.74%/ΔSharpe -0.039低波动: F1 Δ年化 0.45%/ΔSharpe 0.038，F2 Δ年化 0.47%/ΔSharpe 0.040，F3 Δ年化 0.33%/ΔSharpe 0.030，F4 Δ年化 0.42%/ΔSharpe 0.036，F5 Δ年化 0.28%/ΔSharpe 0.028，F6 Δ年化 0.18%/ΔSharpe 0.025，R1 Δ年化 0.00%/ΔSharpe 0.000，R2 Δ年化 0.88%/ΔSharpe 0.073，R3 Δ年化 -0.37%/ΔSharpe -0.030，R4 Δ年化 0.00%/ΔSharpe 0.000，R5 Δ年化 0.33%/ΔSharpe 0.028，R6 Δ年化 1.39%/ΔSharpe 0.128，R7 Δ年化 0.45%/ΔSharpe 0.038温和反转31–100: F1 Δ年化 0.00%/ΔSharpe 0.000，F2 Δ年化 0.00%/ΔSharpe 0.000，F3 Δ年化 1.74%/ΔSharpe -0.084，F4 Δ年化 -0.62%/ΔSharpe -0.023，F5 Δ年化 1.74%/ΔSharpe -0.084，F6 Δ年化 1.74%/ΔSharpe -0.084，R1 Δ年化 0.50%/ΔSharpe 0.018，R2 Δ年化 0.09%/ΔSharpe 0.003，R3 Δ年化 0.70%/ΔSharpe 0.025，R4 Δ年化 1.56%/ΔSharpe 0.054，R5 Δ年化 1.56%/ΔSharpe 0.056，R6 Δ年化 1.73%/ΔSharpe 0.062，R7 Δ年化 -5.61%/ΔSharpe -0.236全市场等权(毛): F1 Δ年化 0.07%/ΔSharpe 0.003，F2 Δ年化 0.03%/ΔSharpe 0.001，F3 Δ年化 -0.14%/ΔSharpe -0.005，F4 Δ年化 0.02%/ΔSharpe 0.001，F5 Δ年化 -0.25%/ΔSharpe -0.010，F6 Δ年化 -0.57%/ΔSharpe -0.022，R1 Δ年化 0.50%/ΔSharpe 0.019，R2 Δ年化 0.45%/ΔSharpe 0.017，R3 Δ年化 -0.76%/ΔSharpe -0.030，R4 Δ年化 1.80%/ΔSharpe 0.071，R5 Δ年化 0.07%/ΔSharpe 0.003，R6 Δ年化 -0.77%/ΔSharpe -0.031，R7 Δ年化 -0.71%/ΔSharpe -0.027极端反转(补充): F1 Δ年化 15.31%/ΔSharpe 0.636，F2 Δ年化 18.99%/ΔSharpe 0.762，F3 Δ年化 14.34%/ΔSharpe 0.590，F4 Δ年化 17.55%/ΔSharpe 0.711，F5 Δ年化 17.81%/ΔSharpe 0.711，F6 Δ年化 15.61%/ΔSharpe 0.621，R1 Δ年化 6.62%/ΔSharpe 0.303，R2 Δ年化 1.61%/ΔSharpe 0.082，R3 Δ年化 4.50%/ΔSharpe 0.206，R4 Δ年化 5.96%/ΔSharpe 0.265，R5 Δ年化 8.54%/ΔSharpe 0.390，R6 Δ年化 13.22%/ΔSharpe 0.563，R7 Δ年化 11.75%/ΔSharpe 0.497结论：没有单一过滤器对所有策略都改善。对随机选股/低波动，单变量过滤的收益/Sharpe 变化很小（多在 ±2pp 年化内）；排除最高波动 5%（R4）对随机选股 +2.6pp 年化、对 EW +1.8pp 年化较明显，近期缺 bar/复牌过滤（R1/R2）小幅改善；排除极端下跌（F1–F6）对随机选股几乎无效（改善≈0，甚至 F6 为负），因为随机选股本身几乎不碰跌幅前 10% 之外的极端票。对极端反转（补充实验），排除前 10–100 或前 1–10% 跌幅股票实际把选股推到下一档跌幅股票，年化改善约 +14~+19pp（从约 −19% 升至约 0%~+2%），说明原始亏损很大程度来自最极端尾部；对温和反转（排名31–100），F3/F5/F6 会过滤掉整个区间使组合变为空仓（年化 0%），不是 alpha 改善。对动量策略，排除最大跌幅股票几乎无影响（动量选的是涨幅最大者）。多过滤器组合 C1/C2 为探索性：随机选股 C1 年化约 +2.6pp，极端反转 C1 约 +19pp（同样因避开极端尾部），EW C1 +2.1pp；未做样本外验证，不应据此调参。结果按年度看也不稳定（见第20节 filter_yearly）。
9. **交易频率对收益影响多大？** extreme_reversal（30只）: 日频年化 -36.04% / 周频 -19.16% / 季频 -10.69%，周频换手 59.4×；extreme_momentum（30只）: 日频年化 -38.59% / 周频 -36.02% / 季频 -20.19%，周频换手 48.0×；low_volatility（30只）: 日频年化 -7.03% / 周频 -4.51% / 季频 1.90%，周频换手 35.5×；random_selection（30只）: 日频年化 -42.78% / 周频 -11.19% / 季频 -3.52%，周频换手 94.9×。完整 7×5 参数空间与稳定性见第16–17节（不只展示最优组合）。
10. **资金规模对收益影响多大？** extreme_reversal: 10万年化 -21.97% → 1亿年化 -14.19%，平均持仓 17.6→31.9，现金利用率 48.64%→99.20%，流动性约束订单 1003；low_volatility: 10万年化 -12.46% → 1亿年化 -4.12%，平均持仓 26.8→32.2，现金利用率 72.43%→97.39%，流动性约束订单 2429；random_selection: 10万年化 -20.99% → 1亿年化 -9.50%，平均持仓 11.7→31.7，现金利用率 30.45%→97.93%，流动性约束订单 1846；extreme_momentum: 10万年化 -19.75% → 1亿年化 -56.24%，平均持仓 5.9→25.2，现金利用率 15.35%→78.48%，流动性约束订单 7；low_liquidity: 10万年化 13.27% → 1亿年化 14.45%，平均持仓 29.3→39.2，现金利用率 86.07%→79.14%，流动性约束订单 13375。注意：仅使用历史可知前一日成交量的参与率上限，未建模市场冲击，不能解释为真实策略容量。
11. **哪些因素导致原始策略亏损98%？** 原始冻结 baseline 累计 -97.89%（年化 -32.99%）：交易成本合计约 241,617 元；统一 trading_days 下 Extreme Reversal 平均持仓 29.1 只、平均现金权重 10.59%、年化换手 59.4×、交易成本占平均净值 82.24%；理论零成本 close→close 口径下 Top30 选股相对全市场等权累计差 -165.02%（极端尾部选股本身巨亏）；引擎中退市结算 60 次、释放净现金 722,967 元，被拒卖单 1212 笔（其中跌停 130、缺 bar 1067），未卖出持仓继续承担下跌；随机选股（J）累计 -68.16% 而随机买入持有（M）3.35%，说明高换手与成本本身即可造成大部分亏损；差距归因见第19/22节（对数收益贡献可加总）：A0_to_B0_schedule=-0.069，B0_to_C_exit_timing=-1.238，C_to_S2_settle_engine_mechanics=-0.420，S2_settle_to_S2_frozen_legacy=+0.866，S2_to_S3=-0.256，S3_to_S4=-0.013，S4_to_S5=-0.108，S5_to_S6=-0.020。
12. **研究层和完整回测引擎为什么差距巨大？** 研究层 A（含研究层比例成本）累计 -29.30%，引擎最终累计 -87.14%。原因不是单一“模型不同”，也不是会计错误：研究层标签有三项系统性偏差——(1) 开盘→收盘口径遗漏每周隔夜/周末跳空（极端下跌股在每个周末平均继续下跌，B0→C 对数贡献 -1.238）；(2) 每期对全部 30 只股票扣除完整双边比例成本，隐含每周 100% 换手，显著高估成本（A0→A 对数变化 -1.280）；(3) 不模拟停牌/跌停无法卖出、跨期持仓、整手/最低佣金/现金预留、退市结算与资金再投资。上述成本高估与收益高估量级接近、方向相反，使研究层累计 -29.30% 与引擎数值表面接近；引擎链 A0→生产参考对数总差 -2.9842，分项合计 -2.9842，残差 -4.44e-16。主要环节：A0_to_B0_schedule: 累计 154.31%→137.40% (Δlog -0.069)；B0_to_C_exit_timing: 累计 137.40%→-31.18% (Δlog -1.238)；C_to_S2_settle_engine_mechanics: 累计 -31.18%→-54.76% (Δlog -0.420)；S2_settle_to_S2_frozen_legacy: 累计 -54.76%→7.53% (Δlog +0.866)；S2_to_S3: 累计 7.53%→-16.75% (Δlog -0.256)；S3_to_S4: 累计 -16.75%→-17.82% (Δlog -0.013)；S4_to_S5: 累计 -17.82%→-26.25% (Δlog -0.108)；S5_to_S6: 累计 -26.25%→-27.69% (Δlog -0.020)。逐日/逐期对账、首次差异日期与 8 项假设核查见第22节。
13. **是否发现回测逻辑错误？** 未发现回测会计/撮合逻辑错误：独立现金/份额账本重放 全部通过，现金校验 2430/2430 天一致、份额校验 2430/2430 天一致，NAV 恒等式最大偏差 0.0000 元；选股名单与因子值对账：共同信号日精确匹配率 99.22%，共同观测因子值最大绝对差 0.000000。4/510 个共同信号日名单不一致，首次为 2017-08-25：研究层未剔除次日即退市的 300372（引擎按已知退市日正确排除），并非因子/会计错误。Phase 2 独立参考验证脚本全部通过（all_passed=True）。
14. **哪些研究发现值得进入Phase 3.5？** 低波动与风险调整收益的跨状态稳健性需要前瞻性保留样本验证；温和反转排名区间（如 C_band Moderate Reversal 1 whole band (rank 31-100 EW)，Sharpe 0.084）与全市场随机/等权基准的差异值得在 Phase 3.5 用预注册 holdout 复核；负 Alpha 风险过滤器（如排除跌幅最大 5%）对部分策略的样本内改善需做配对/预注册检验；数据缺口补齐（沪/京历史 ST、历史涨跌停池、历史自由流通市值与行业、完整停牌历史）是更干净归因与中性化的前提；低流动性/小微盘策略 H 的收益需在 Phase 3.5 用历史沪深全部 ST、点差/冲击成本、涨跌停队列与容量模型复核（当前机械压力测试仍为正但不能视为真实容量）；大资金流动性约束与市场冲击模型、以及研究层与引擎统一口径的纸面组合工具值得进入 Phase 3.5。
15. **哪些研究假设应当放弃？** “极端上涨 Top30 具有可交易动量效应”缺乏支持，应放弃该方向（至少在 2016–2025 全成本下）；“reversal_20 整体 IC 为正 ⇒ 持有跌幅最大 Top30 可获利”的推断应放弃；“高换手随机选股能优于长期持有”应放弃（成本与换手显著拖累）；“20日涨跌幅与未来收益可用单一线性/单调关系刻画”应放弃：截面上整体呈反向关系但极端涨幅尾与极端 Top10 跌幅尾均失效（Top10 跌幅继续下跌、Top10 涨幅大幅回落；见第14节）；“低波动在 2016–2025 能提供稳定正绝对收益/仅熊市有效”的简单结论应谨慎对待：F 仅 5.0/10 年为正且累计 -35.89%，但其最大回撤 -53.41% 显著小于随机/极端策略；需预注册的状态条件检验。

