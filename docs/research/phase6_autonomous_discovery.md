# Phase 6 Round 2 — Independent Autonomous Discovery (Exploratory)

- **Agent context**: fresh independent-context autonomous research agent (did not build the platform); all work from worktree `/Users/zhiyutian/orca/workspaces/quantlab/phase6-autonomous-alpha-research`.
- **Stage**: **EXPLORATORY ONLY**. 2016–2025 (and loaded 2026) history was already viewed in earlier phases; nothing here is pristine out-of-sample, prospective, or investment advice. True prospective records remain **0**.
- **Platform commit**: `bc0a85601aef8b90b1d5e335b4a7938c87bbbf1a`.
- **Data version**: `dv_c2545e79e4dc` (warehouse `/Users/zhiyutian/quantlab/data`, latest stock bar 2026-12-28).
- **Source hash before** (`uv run python scripts/phase5_source_hash.py --json`):
```json
{
  "dirs": ["src/quantlab", "scripts", "skills"],
  "n_files": 294,
  "source_hash": "c4224396410f9d792cffeb1aa831493e176c0d00ea156abcedd9804fcc404db2"
}
```
- **Source hash after** (identical: **YES**):
```json
{
  "dirs": ["src/quantlab", "scripts", "skills"],
  "n_files": 294,
  "source_hash": "c4224396410f9d792cffeb1aa831493e176c0d00ea156abcedd9804fcc404db2"
}
```
  No file under `src/`, `scripts/`, `skills/`, or `tests/` was modified. (Note: `git status` also shows pre-existing/concurrent coordinator edits to `docs/PHASE6_PROGRESS.md`, `docs/PHASE6_RESULTS.md` and round-1 `docs/research/phase6_*.md` timestamped 12:03–12:04 CST, before this agent's first write at 12:08 CST; this agent did not touch them. This agent added only `configs/research/phase6/autonomous/*.yaml`, `configs/research/phase6/hypotheses/autonomous/*.json`, this file, and CLI/API-created artifacts/memory/ledger records.)

## 1. Evidence inputs used

- `uv run quantlab gap discover --json`: 91 total gaps (`CONTRADICTION 2`, `STATISTICAL_TRADING_GAP 12`, `CROSS_MARKET_DIFFERENCE 5`, `RESIDUAL_SIGNAL 5`, `REDUNDANT_FACTOR 4`, `RISK_EXPOSURE 1`, `CAPACITY_LIMITATION 4`, `DATA_QUALITY_GAP 22`, `METHODOLOGY_GAP 18`, `REGIME_DEPENDENCE 12`, `REPLICATION_GAP 6`).
- `quantlab gap list --json` (real gap IDs cited below), `memory list/search`, `knowledge stats|gaps|contradictions|search` (316 entities, 340 relations, 2 contradictions: MAX vs IVOL, local Amihud residual vs US illiquidity premium).
- Round-1 study docs `docs/research/phase6_{reversal_tail,max_reversal,volatility,liquidity,signal_decay,tail_risk}.md` and `artifacts/research/phase6/studies_summary.json`, plus prior Phase 4.1 blind tests `blind_test_r2_overnight_intraday` (overnight-vs-intraday tug spread already tested; overnight leg null) and `blind_test_vol_asymmetry` (semivariance asymmetry already tested). Those prior tests were deliberately excluded from new proposals.

## 2. Proposed hypotheses (>= 10; 12 distinct + 1 duplicate probe)

All payloads are under `configs/research/phase6/hypotheses/autonomous/`. All 12 passed `hypothesis validate --id <id> --json` (`valid=true`, `valid_extended=true`, `duplicate_check.is_duplicate=false`, no match >= 0.72 threshold against round-1 A–F or each other). Each cited real gap IDs.

| # | Hypothesis ID | Source | Real gap IDs | Duplicate check | Pre-critic (independent) | Selected? |
|---|---|---|---|---|---|---|
| 1 | `phase6_h_auto_52w_high` | PAPER_DERIVED | gap_8dd4c8796f1f, gap_0465c87825f0, gap_5ba68030437e | no match >=0.72 | PASS (`crit_1f59ac1b368d`) | **YES (S1)** |
| 2 | `phase6_h_auto_turnover_shock` | ECONOMIC_INTUITION | gap_e6d60cedb91d, gap_b14887abf637, gap_9994db69003c | no match >=0.72 | v1 FAIL (`pre_4_future_data_risk` heuristic; wording fixed before registration), v2 PASS (`crit_d5029a41b82c`) | **YES (S2)** |
| 3 | `phase6_h_auto_skew_lottery` | PAPER_DERIVED | gap_f2bbc2ecc370, gap_f2e5c666ad00, gap_93f02fd46a99 | no match >=0.72 | PASS (`crit_132ba145694b`) | **YES (S3)** |
| 4 | `phase6_h_auto_illiquidity_regime` | REGIME_DEPENDENCE | gap_33e5bd6e0e11, gap_c501a144639e, gap_172ac1c74d1a, gap_7e2a679b4caf | no match >=0.72 | PASS (`crit_52cb905bfc97`) | **YES (S4)** |
| 5 | `phase6_h_auto_reversal_regime` | REGIME_DEPENDENCE | gap_78a0f40adfc7, gap_5683fcb4d87b, gap_dcb9ca89267c | no match >=0.72 | PASS (`crit_51c582f91163`) | **YES (S5)** |
| 6 | `phase6_h_auto_low_beta` | PAPER_DERIVED | gap_1754c4518893, gap_71012752d770, gap_8e3dc6d7ad96 | no match >=0.72 | NOT_RUN | No (runnable, budget prioritization) |
| 7 | `phase6_h_auto_float_supply` | ECONOMIC_INTUITION | gap_18b3fd19087f, gap_384c462299c1, gap_e3be39a69574 | no match >=0.72 | NOT_RUN | No (high data-quality risk) |
| 8 | `phase6_h_auto_dividend_signal` | PAPER_DERIVED | gap_6430e0981ba2, gap_047bc8846824, gap_171db196cf25 | no match >=0.72 | NOT_RUN | No (capability gap: no dividend field/operator) |
| 9 | `phase6_h_auto_industry_momentum` | PAPER_DERIVED | gap_6bd537029bc8, gap_5f34627c30b8, gap_9994db69003c | no match >=0.72 | NOT_RUN | No (capability gap: no group-mean operator) |
| 10 | `phase6_h_auto_limit_spillover` | ECONOMIC_INTUITION | gap_2a7c39872544, gap_9994db69003c | no match >=0.72 | NOT_RUN | No (capability gap: historical limit prices unavailable) |
| 11 | `phase6_h_auto_fundamental_value` | PAPER_DERIVED | gap_047bc8846824, gap_6fb0062d8fe3, gap_6430e0981ba2 | no match >=0.72 | NOT_RUN | No (capability gap: no PIT fundamentals) |
| 12 | `phase6_h_auto_vol_shock` | ECONOMIC_INTUITION | gap_92031d052ed7, gap_e181f791cbf6 | no match >=0.72 | NOT_RUN | No (runnable, budget prioritization) |
| probe | `phase6_h_auto_dup_probe` | FAILURE_DRIVEN | (copy of round-1 A gaps) | **duplicate: 0.9812 vs `phase6_h_a_reversal_tail`** | register attempt rejected `E_DUPLICATE_HYPOTHESIS` (max similarity 0.9812); hypothesis rejected | No (duplicate probe, not counted) |

**Selection rationale (≤5, chosen on expected research value / cost / falsifiability, never historical return)**:
- S1 52-week-high proximity: new non-linear anchoring mechanism; cheap (6 configs); directly addresses local momentum failure/reversal sign-flip evidence.
- S2 abnormal turnover: share-normalized speculative-attention mechanism distinct from size-confounded low-amount; cheap; explicitly tests incremental IC beyond amount/Amihud/size/vol.
- S3 return skewness lottery: third-moment lottery preference incremental to MAX/vol; cheap; addresses KB MAX/skewness and contradiction gaps.
- S4 illiquidity regime: directly targets real yearly sign-flip gap and KB contradiction for Amihud by conditioning on market volatility state; cheap.
- S5 reversal regime: conditions the reversal-vs-tradability contradiction on market volatility (time-varying liquidity provision), distinct from round-1 A tail bands; cheap.
- V1 note: `phase6_h_auto_turnover_shock` v1 failed pre-critic `pre_4_future_data_risk` solely because the word "future" plus the phrase "future return" triggered a keyword heuristic; the DRAFT payload was reworded to "forward return" before registration (v2), and v1 remains DRAFT. No post-result hypothesis change occurred.

## 3. Pre-registration evidence (before any run)

Selection/registration timestamps (UTC, real CLI/API timestamps):

| Research ID | Hypothesis ID | Hyp v | Hypothesis content_hash | Registered (UTC) | Pre-registration ledger ts | Spec path | Spec hash | Registered plan_hash | Run plan_hash |
|---|---|---|---|---|---|---|---|---|---|
| `phase6_auto_52w_high` | `phase6_h_auto_52w_high` | 1 | `0bef89263504860e9edc69962a592758ce448b55d0b0dbeec37f3636cc87fc7b` | 04:09:48Z | 04:13:19Z | `configs/research/phase6/autonomous/phase6_auto_52w_high.yaml` | `18ce11f8dd437a03` | `9007b5bbf0b1d673` | `9007b5bbf0b1d673` |
| `phase6_auto_turnover_shock` | `phase6_h_auto_turnover_shock` | 2 | `70f56468358ac28fb54fe00817799f8b04dce5c031fe58cf68b5348f63998508` | 04:09:50Z | 04:13:20Z | `configs/research/phase6/autonomous/phase6_auto_turnover_shock.yaml` | `af18f0de2b30bdb3` | `a8437546f9924ad6` | `a8437546f9924ad6` |
| `phase6_auto_skew_lottery` | `phase6_h_auto_skew_lottery` | 1 | `29e0629372df32923e6592c40305dae1c37af0af114c59ec6f73f8885d2954b9` | 04:09:52Z | 04:13:20Z | `configs/research/phase6/autonomous/phase6_auto_skew_lottery.yaml` | `f3fdbf24e8033961` | `1230e12608f6a28a` | `1230e12608f6a28a` |
| `phase6_auto_illiquidity_regime` | `phase6_h_auto_illiquidity_regime` | 1 | `0d6c52862ed0ec7a88774a3f3296014c719977e43e64cf090fb21f0db6e2d497` | 04:09:54Z | 04:13:20Z | `configs/research/phase6/autonomous/phase6_auto_illiquidity_regime.yaml` | `d59b906a6614bc54` | `30be93ce7625a88b` | `8af036df8986da9e` (see caveat) |
| `phase6_auto_reversal_regime` | `phase6_h_auto_reversal_regime` | 1 | `9efba4fed25ab76aedc6698d897e6c5f2b8dd3b6fb97dbfc1dae20fa26aab40c` | 04:09:56Z | 04:13:20Z | `configs/research/phase6/autonomous/phase6_auto_reversal_regime.yaml` | `a512e50fb254c4b4` | `9c8d5543e0d334d8` | `9c8d5543e0d334d8` |

- All 5 hypotheses were moved `REGISTERED -> QUEUED -> RUNNING` at 04:13:19–20Z after pre-registration; trial-ledger `pre_registration` events include spec hash and full acceptance/rejection criteria (family `phase6_round2_autonomous_*`). Budget set via `ledger.set_budget(scope="round2", scope_id="phase6_round2_autonomous", max_hypotheses=5, max_experiments=60, max_configs=60)` at 04:13:19Z.
- Spec lifecycle: each YAML `research validate` valid → `research compile` compiled (6 experiments each) → `research register` REGISTERED v1 → `research run` executed. Data version in every Spec V2: `dv_c2545e79e4dc`, 2016-01-01..2025-12-31, SH/SZ PIT universe, next-open execution, board lots/T+1, historical costs, delisting settlement, truncation test true.
- Caveat: `phase6_auto_illiquidity_regime` registered plan_hash `30be93ce7625a88b` differs from the run plan.json plan_hash `8af036df8986da9e` while spec_hash `d59b906a6614bc54` is identical (platform plan-hash discrepancy recorded, not hidden).

## 4. Per-study results (all EXPLORATORY; real artifacts)

Common QG for all 5: `overall_status=WARNING`; `critical_failures=[]`; `noncritical_failures=['delisting']`; `inconclusive_checks=['reproducibility']`; warnings `['selection','data_snooping','overfitting','train_test_leakage','pit_availability','liquidity','capacity','missing_data','holdout_used_check','tradability']`; `formal_alpha_allowed=false`; `exploratory_allowed=true`. Truncation test passed for every feature (max_abs_diff 0.0). Post-critic (independent context) for all 5: overall `FAIL`, `n_fail=1` (`post_11_stat_vs_tradable`: significant RankIC but baseline tradable portfolio underperformed EW), `n_warn=6`; negative controls: 8–9 PASS, 1 UNAVAILABLE, 0 FAIL.

### S1 — 52-week-high proximity (anchoring underreaction) — **FALSIFIED / REJECTED**

- **Question / H1**: does proximity `dist52 = close / rolling_max(close, 250)` positively predict forward returns and survive controls? Hypothesized positive RankIC (HAC t >= 2) and residual positive.
- **Spec**: `configs/research/phase6/autonomous/phase6_auto_52w_high.yaml`; spec_hash `18ce11f8dd437a03`; plan_hash `9007b5bbf0b1d673`; 6 configs (baseline + `dist52_resid_all`, `ret250_mom` × full/aligned); elapsed 123.7 s; peak memory 10,014 MB.
- **RankIC (weekly, HAC t)**: `dist52` mean −0.01731, **t −2.14** (full), aligned t −2.26 (opposite sign to prediction); `dist52_resid_all` mean +0.00254, t +0.64 (full), aligned −0.30; `ret250` mean −0.02639, t −3.70.
- **Portfolio (net)**: baseline (long high `dist52` top30) full cumulative −97.47%, Sharpe −1.641, MDD −97.68%, costs 322,722 CNY, turnover 57.0; aligned −95.83%, Sharpe −2.055. `dist52_resid_all` full −29.99% Sharpe −0.020, aligned +5.74% Sharpe 0.162. `ret250_mom` full −84.00% Sharpe −0.658. EW full +56.93%.
- **Acceptance**: **REJECTED** (0/2 metric acceptance passed; 2/2 rejection criteria triggered: `analytics.dist52.ic.rank_ic.hac_t >= 2` observed −2.14; `dist52_resid_all >= 2` observed 0.64; aligned rejections triggered). Quantile: `dist52` monotonicity Spearman −0.057, group1−last t +2.13 (far-from-high outperformed). Multiple testing: 8 tests, 4 significant q<=0.05.
- **Post-critic**: FAIL (`crit_f209a1cb56a6`, controls 8 pass / 1 unavailable / 0 fail). **Alpha**: `alpha_phase6_auto_52w_high` status **REJECTED** (never FORWARD_VALIDATED). **Memory**: id 59.
- **Interpretation**: the anchoring-proximity hypothesis is falsified in the predicted direction; the observed negative relation is closer to short-term overreaction/long-horizon reversal (both 52w proximity and linear 12-month return negatively predict returns in 2016–2025), not continuation.

### S2 — Abnormal turnover (speculative overconfidence) — **ACCEPTED (exploratory)**

- **Question / H1**: does share-normalized turnover and turnover acceleration negatively predict returns beyond amount/Amihud/size/volatility/industry? Hypothesized `turnover20`, `turnover_shock = turnover5/turnover60`, and residualized shock have RankIC HAC t <= −2.
- **Spec**: `configs/research/phase6/autonomous/phase6_auto_turnover_shock.yaml`; spec_hash `af18f0de2b30bdb3`; plan_hash `a8437546f9924ad6`; 6 configs (baseline `turnover_shock`, `turnover20_low`, `turnover_shock_resid_low` × full/aligned); elapsed 106.4 s; peak memory 10,193 MB.
- **RankIC (weekly, HAC t)**: `turnover20` mean −0.05059, **t −6.33** (aligned −4.42); `turnover_shock` mean −0.03931, **t −8.16**; `turnover_shock_resid` (on `low_amt`, `amihud20`, `log_market_cap`, `vol20`, `max21`, industry) mean −0.01939, **t −5.49** (aligned −4.84).
- **Portfolio (net)**: baseline low-turnover-shock top30 full −11.53%, Sharpe 0.079, MDD −58.01%, costs 442,768; aligned +62.11%, Sharpe 0.433. `turnover20_low` full **+132.31%**, Sharpe 0.694, MDD −21.20%, turnover 11.91; aligned +105.88%, Sharpe 0.928. `turnover_shock_resid_low` full −54.52%, Sharpe −0.216 (residual signal IC significant but residual portfolio loses — stat-vs-tradable inconsistency). EW full +56.93%.
- **Acceptance**: **ACCEPTED** (3/3 metric criteria passed; 0 rejection triggered). Quantile: `turnover_shock` monotonicity −0.066, group1−last HAC t 4.26; `turnover_shock_resid` −0.059, t 2.10; `turnover20` −0.035, t 1.87. Multiple testing: 8 tests, 6 significant.
- **Post-critic**: FAIL (`crit_0af7b189a4d5`, controls 9 pass / 1 unavailable / 0 fail). **Alpha**: `alpha_phase6_auto_turnover_shock` status **RESEARCHED** (exploratory; never FORWARD_VALIDATED). **Memory**: id 60.
- **Interpretation**: turnover level and turnover acceleration carry robust negative predictive RankIC, and residual turnover shock survives amount/Amihud/size/vol/MAX/industry controls. Tradability is mixed: raw low-turnover level portfolio is strong and low-turnover, but the residual-shock portfolio loses after costs.

### S3 — Return skewness lottery preference — **ACCEPTED (exploratory)**

- **Question / H1**: does positive trailing skewness negatively predict returns beyond MAX, total vol, 20d reversal, size, amount and industry? Hypothesized `skew60` and residual `skew60_resid_all` RankIC HAC t <= −2.
- **Spec**: `configs/research/phase6/autonomous/phase6_auto_skew_lottery.yaml`; spec_hash `f3fdbf24e8033961`; plan_hash `1230e12608f6a28a`; 6 configs (baseline `skew60`, `skew60_resid_all`, `skew20_low` × full/aligned); elapsed 134.4 s; peak memory 11,834 MB.
- **RankIC (weekly, HAC t)**: `skew60` mean −0.03359, **t −8.89** (aligned −7.46); `skew60_resid_all` (on MAX21, vol20, rev20, size, amount, industry) mean −0.00962, **t −4.41** (aligned −4.05); `skew20` mean −0.03042, t −8.61.
- **Portfolio (net)**: baseline low-skew top30 full **+36.16%**, Sharpe 0.255, MDD −50.69%, costs 335,919; aligned +109.04%, Sharpe 0.630. `skew60_resid_all` full −42.49%, Sharpe −0.142; `skew20_low` full −32.57%, Sharpe −0.075. EW full +56.93%.
- **Acceptance**: **ACCEPTED** (2/2 metric criteria passed; 0 rejection triggered). Quantile: `skew60` monotonicity Spearman −0.132, group1−last HAC t 4.84; residual `skew60_resid_all` quantile spread t −0.22 (residual IC significant but residual quantile spread not). Multiple testing: 8 tests, 6 significant.
- **Post-critic**: FAIL (`crit_1cfb98f7a0da`, controls 9 pass / 1 unavailable / 0 fail). **Alpha**: `alpha_phase6_auto_skew_lottery` status **RESEARCHED** (exploratory; never FORWARD_VALIDATED). **Memory**: id 61.
- **Interpretation**: skewness has strong negative predictive power and a significant residual component after MAX/volatility/reversal/size/liquidity/industry controls; portfolio tradability is weak after costs and vanishes in the residualized variant.

### S4 — Illiquidity premium conditional on market volatility regime — **FALSIFIED / REJECTED**

- **Question / H1**: is the Amihud illiquidity premium positive in calm states and negative in high-volatility stress? Hypothesized calm HAC t >= 2 and stress HAC t <= −2.
- **Spec**: `configs/research/phase6/autonomous/phase6_auto_illiquidity_regime.yaml`; spec_hash `d59b906a6614bc54`; registered plan_hash `30be93ce7625a88b`, run plan_hash `8af036df8986da9e`; 6 configs (baseline `amihud20`, `amihud_low`, `amihud_resid_high` × full/aligned); elapsed 121.3 s; peak memory 10,304 MB.
- **RankIC (weekly, HAC t)**: `amihud_calm` (market-vol percentile < 0.5 dates, n=284) mean +0.02794, **t +2.87** (predicted positive: pass); `amihud_stress` (percentile > 0.5, n=220) mean +0.04447, **t +4.10** (predicted <= −2: **fail; same positive sign**); `amihud20` mean +0.03552, t +4.82; `amihud20_resid` mean −0.00214, t −0.90.
- **Portfolio (net)**: baseline (long high `amihud20` top30) full −29.63%, Sharpe −0.036, MDD −67.63%; aligned −19.70%, Sharpe −0.037. `amihud_low` full +8.79%, Sharpe 0.140; aligned +18.58%, Sharpe 0.242. `amihud_resid_high` full −98.49%, Sharpe −1.892. EW full +56.93%.
- **Acceptance**: **REJECTED** (1/2 metric passed; rejection triggered: aligned `amihud_stress` HAC t +2.84 > −2.0). Quantile: `amihud_stress` monotonicity 0.263, group1−last t −2.99; `amihud20` 0.206, t −3.14; `amihud20_resid` 0.017, t 0.89. Multiple testing: 12 tests, 6 significant.
- **Post-critic**: FAIL (`crit_6d4f6c7b5cc8`, controls 8 pass / 1 unavailable / 0 fail). **Alpha**: `alpha_phase6_auto_illiquidity_regime` status **REJECTED**. **Memory**: id 62.
- **Interpretation**: no flight-to-liquidity sign flip; the illiquidity premium is positive in both calm and stress states and actually stronger in stress (HAC t 4.10 vs 2.87). The hypothesis of regime sign reversal is falsified; earlier yearly sign flips are not explained by this market-volatility split.

### S5 — Short-term reversal conditional on market volatility state — **REJECTED (partially supported direction, strict criteria falsified)**

- **Question / H1**: is 20d reversal stronger in high-volatility stress states than calm states? Hypothesized stress HAC t >= 2, calm HAC t <= 2, stress residual >= 2.
- **Spec**: `configs/research/phase6/autonomous/phase6_auto_reversal_regime.yaml`; spec_hash `a512e50fb254c4b4`; plan_hash `9c8d5543e0d334d8`; 6 configs (baseline `rev20`, `rev20_resid`, `rev20_stress` × full/aligned); elapsed 118.3 s; peak memory 9,272 MB.
- **RankIC (weekly, HAC t)**: `rev20_stress` (n=220) mean +0.06843, **t +6.38** (aligned +4.03); `rev20_calm` (n=284) mean +0.03565, **t +4.38** (predicted <= 2: fail; aligned +3.97 triggers rejection); `rev20_stress_resid` mean +0.05373, t +5.83; `rev20` mean +0.05163, t +7.78; `rev20_resid` mean +0.03949, t +7.29.
- **Portfolio (net)**: baseline reversal top30 full −87.14%, Sharpe −0.623, MDD −90.41%; aligned −82.32%, Sharpe −0.902. `rev20_resid` full −76.54%, Sharpe −0.427. `rev20_stress` (positions only in stress dates) full −17.70%, Sharpe 0.022, aligned −42.45%, Sharpe −0.277. EW full +56.93%.
- **Acceptance**: **REJECTED** (2/3 metric passed; 1 rejection triggered: aligned `rev20_calm` HAC t +3.97 > 2.0). Quantile: `rev20_stress` monotonicity 0.15, group1−last t −5.90; `rev20_calm` monotonicity 0.013, group1−last t −1.49. Multiple testing: 14 tests, 10 significant.
- **Post-critic**: FAIL (`crit_02a3fe771666`, controls 8 pass / 1 unavailable / 0 fail). **Alpha**: `alpha_phase6_auto_reversal_regime` status **REJECTED**. **Memory**: id 63.
- **Interpretation**: reversal is stronger in stress states and the stress residual survives controls, but calm-state reversal remains strongly positive (t 4.38), so reversal is not stress-exclusive. The strict pre-registered regime-dependence acceptance fails; the stress-conditioned long-only portfolio improves dramatically vs baseline (−17.7% vs −87.1% full) but still loses after costs.

## 5. Falsified / negative results (explicit)

1. **52-week-high proximity (S1) is falsified in the predicted direction**: `dist52` RankIC is significantly **negative** (t −2.14) and residual is null (+0.64); near-high long-only top30 loses −97.5%. Local A-shares in 2016–2025 show overreaction/reversal from 52w-high proximity, not anchoring continuation. Linear 12m momentum also negative (t −3.70).
2. **Illiquidity regime sign flip (S4) is falsified**: Amihud RankIC is positive in both calm (+2.87) and stress (+4.10) states; stress is more positive, not negative. Unconditional positive IC coexists with long-only high-Amihud underperformance (baseline −29.6%, residual high −98.5%).
3. **Reversal regime dependence (S5) is falsified as pre-registered**: stress reversal is stronger (t 6.38 vs 4.38), but calm reversal is also strongly positive, triggering rejection; stress-only portfolio still loses after costs.
4. **Statistical vs tradable divergence persists**: all 5 post-critics FAIL `post_11_stat_vs_tradable` because significant RankIC variants had baseline portfolios below EW; even accepted residual signals (turnover residual, skew residual) lose in top30 net portfolios.
5. **Capability-gap hypotheses not run** (honestly NOT_RUN, not fabricated): dividend signal, industry momentum, limit spillover, fundamental value.

## 6. Capability gaps and failures observed

- **No dividend field/operator** in expression `FIELDS` (stock_dividends exists in warehouse but cannot be joined as a PIT yield feature) → `phase6_h_auto_dividend_signal` NOT_RUN.
- **No cross-sectional group-mean aggregation operator** (only `group_rank` / `industry_neutralize`) → true industry momentum NOT_RUN.
- **Historical limit price/status unavailable** (gap_2a7c39872544) → limit-hit spillover NOT_RUN without a confounded return-threshold proxy.
- **No PIT financial statements/fundamentals** (financial_coverage gap) → fundamental value NOT_RUN.
- **Time-series regime features have zero cross-sectional variance**: `mkt_vol_pct` appears in `rank_ic_table` with `n_dates=0` (mean 0) because rank IC requires cross-sectional dispersion; regime fields are valid only as conditioners/interactions, not standalone factors.
- **Alpha Library metric extraction** uses the first `rank_ic_table` entry; for `phase6_auto_reversal_regime` the alphabetical first feature `mkt_vol_pct` has null IC, so the alpha record has `HAC_t=None`/`RankIC=None` even though `rev20` has t 7.78 (alpha record is not wrong but incomplete; disclosed).
- **Plan-hash mismatch** observed for `phase6_auto_illiquidity_regime` (registered `30be93ce7625a88b` vs run `8af036df8986da9e`, same spec_hash `d59b906a6614bc54`).
- **Pre-critic keyword heuristic false positive**: the word "future" together with "future return" in the turnover payload triggered `pre_4_future_data_risk`; resolved pre-registration by rewording to "forward return" (v2). No result-driven change.
- **Global caveats**: delisting alignment noncritical failure, reproducibility inconclusive, SH/BJ historical ST unknown, free-float shares estimated for 253 delisted names, no calibrated impact/auction volume, long-only engine (no short leg), viewed history 2016–2025 (exploratory only), true prospective count = 0, no live/broker orders/timers.
- Workspace note: pre-existing coordinator edits to round-1 docs/results (timestamps 12:03–12:04 CST) were present before this agent's first write; source hash unchanged.

## 7. Budgets, runtime, artifacts and memory references

- **Proposed hypotheses**: 12 distinct (>= 10) + 1 duplicate probe rejected (`E_DUPLICATE_HYPOTHESIS`, similarity 0.9812 vs `phase6_h_a_reversal_tail`).
- **Selected / registered**: 5 (all immutable; content hashes above).
- **Independent backtest configs executed**: **30** (5 studies × 6 configs = baseline + 2 variations × full/aligned periods), within the <= 60 budget. No duplicate/unrun configs.
- **Runtime**: engine elapsed sum **604.0 s** (123.68 + 106.42 + 134.38 + 121.25 + 118.28), ~10.1 min; wall-clock round incl. gap discovery/hypothesis/spec/report prep ~68 min (<= 120 min). Peak memory 11,834 MB (<= 24 GB); concurrency 1.
- **Trial ledger**: 57 events total after round 2 (`hypothesis_proposed` 12, `pre_registration` 18 cumulative, `run` 19 cumulative, `conclusion_change` 5, `failure` 3); round-2 families `phase6_round2_autonomous_{52w_high,turnover_shock,skew_lottery,illiquidity_regime,reversal_regime}` each trial_count 1; observed interval `2016-01-01..2025-12-31 (viewed history; exploratory)`; budget record `round2/phase6_round2_autonomous` max 5/60/60.
- **Memory items** (auto-written by generic executor): ids **59** (`phase6_auto_52w_high`), **60** (`phase6_auto_turnover_shock`), **61** (`phase6_auto_skew_lottery`), **62** (`phase6_auto_illiquidity_regime`), **63** (`phase6_auto_reversal_regime`).
- **Alpha Library**: `alpha_phase6_auto_52w_high` REJECTED; `alpha_phase6_auto_turnover_shock` RESEARCHED; `alpha_phase6_auto_skew_lottery` RESEARCHED; `alpha_phase6_auto_illiquidity_regime` REJECTED; `alpha_phase6_auto_reversal_regime` REJECTED. Forward observation: `true_prospective_count=0`, `status=NO_TRUE_PROSPECTIVE_RECORDS`; **none FORWARD_VALIDATED**.
- **Artifacts**: `artifacts/research/phase4_1/<research_id>/{run_summary.json, experiments.json, plan.json, report/report.{json,md,html}}`; `artifacts/research/phase6/phase6.sqlite` (hypotheses, critic_reviews, trial_events, alphas); critic JSONs under `artifacts/research/phase6/artifacts/critic/`; report this file; configs under `configs/research/phase6/autonomous/` and `configs/research/phase6/hypotheses/autonomous/`.

## 8. Independent review verdict (this independent-context agent)

- **Process compliance**: PASS — source hash identical before/after (294 files, exact JSON above); no source/test/skill/script modification; only allowed new config/doc files and CLI/API artifacts/memory; hypotheses pre-registered (immutable versions + spec hash + ledger pre-registration) before any run; ≤5 selected; 30 ≤ 60 configs; ~10 min engine runtime ≤ 120 min; Spec V2 only; no fabrication.
- **Scientific verdict**: **EXPLORATORY ONLY**. 2/5 selected hypotheses were accepted on pre-registered IC criteria (turnover shock; skewness lottery), but both show severe stat-vs-tradable divergence and fail post-critic check 11; 3/5 were falsified/rejected (52w-high sign reversal; no illiquidity regime sign flip; reversal regime not stress-exclusive). No result is formal alpha, forward-validated, or investable; QG for every study is WARNING with `formal_alpha_allowed=false`, `exploratory_allowed=true`; true prospective count = 0.
- **Alpha promotion**: none beyond RESEARCHED/REJECTED; never FORWARD_VALIDATED.

## 9. Next research suggestions

1. Test residual turnover shock and residual skewness jointly / mutually residualized (are they one speculative-attention/lottery cluster?) with tradability constraints (turnover cap, buffer, liquidity filter) rather than top30 equal weight.
2. Re-frame S1's observed negative 52-week-high relation as an overreaction/reversal mechanism (especially within liquidity/vol/industry buckets) and compare with 20d reversal in the same regression; do not reuse the old hypothesis ID.
3. Investigate stress-state reversal portfolio construction (e.g., tail-avoidance bands inside stress dates) to convert the stress IC improvement into a lower-loss portfolio, while pre-registering selection rules.
4. Add platform capabilities (not in round 2): PIT dividend-yield feature, industry group-mean aggregation operator, historical limit-price/status field, PIT fundamentals; then run the four NOT_RUN hypotheses with fresh pre-registration.
5. Fix Alpha Library primary-feature selection (choose the pre-registered primary signal, not alphabetical first feature) and investigate the illiquidity plan-hash discrepancy; tighten pre-critic keyword heuristic to avoid false-positive `future` matches.
6. Only true prospective forward observations (generated before target open on fresh bars) can move any of these beyond exploratory; no timers or live trading without owner approval.

*All numbers above are copied from real executed artifacts; no synthetic data, no fabricated results, no claim of passing tests beyond what was run.*
