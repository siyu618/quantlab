# Phase 5 Results — AI Paper Research & Replication

- **Branch**: `siyu618/phase5-paper-research-replication` (base `main` @ `0f9aa4b`)
- **Data version**: `dv_2718f96460ed` (warehouse `/Users/zhiyutian/quantlab/data`, read-only; artifacts `/Users/zhiyutian/quantlab/artifacts`)
- **Frozen platform source hash**: see `docs/papers/BLIND_REPLICATION.md` (hash covers `src/quantlab`, `scripts`, `skills`; unchanged before/after blind test)
- **Claim types used everywhere**: `original_paper` (evidence-linked paper claim) · `quantlab_local` (this repository's A-share computation) · `agent_inference` · `unverified_hypothesis`.
- **Commands below assume** `export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts` and working directory = repository root.

## Status separation (read this first)

| Dimension | Status | Evidence / boundary |
|---|---|---|
| Implementation complete | **Yes** (paper pipeline, generic operators, 4 first-batch studies + review fixes + finalization + independent blind test on a 5th unseen paper with frozen source; artifacts refreshed with final code) | `src/quantlab/papers/`, `src/quantlab/engine/paper_methods.py`, `configs/papers/` (001–005), `docs/PAPER_*.md`; artifacts timestamped 2026-12-28/29 |
| Automated tests pass | **PASS**: `uv run pytest -o addopts="" -q` → 410 passed, 1 skipped in 65.99 s; `uv run ruff check .` clean | Q23 |
| Historical study valid | **EXPLORATORY ONLY** — all 2016-01-01..2025-12-31 and aligned 2019-07-08..2025-12-31 history was already viewed; true prospective records = **0**; no formal original-market replication exists (all 5 studies incl. blind Bali/Cakici/Whitelaw 2011 are `CROSS_MARKET_REPLICATION`, `is_formal_original_market_replication=false`) | `artifacts/papers/plans/*/replication_plan.yaml`, study reports QG `formal_alpha_allowed=false` |
| Statistically significant | **Specific exploratory results only** (see Q16/Q21 and per-paper docs; e.g. blind MAX paper weekly Rank IC −0.0630, HAC t −10.66; monthly MAX High−Low −1.073%/mo, t −2.73); no formal alpha claim; all 20 engine variant runs QG `WARNING` (known delisting data-quality FAIL preserved, reproducibility INCONCLUSIVE without independent recompute); paper-method p-values uncorrected | Q6/Q16/Q21/Q23; `PHASE5_REVIEW.md` G.3 |
| True forward validated | **No — 0 true prospective records**; no live trading/broker orders; no timers installed | registry/study artifacts; shadow count unchanged = 0 |

## 25 final acceptance questions

### (1) Phase 4.1 quality-gate issues fixed?
**Yes, with one explicitly scoped limitation (F8).** Evidence-derived statuses now replace hardcoded PASS:
- `delisting`: status = worst(raw bias-audit data-quality status, settlement-policy status); raw FAIL (alignment `0.6443`) is preserved and never upgraded; settlement policy PASS reported separately. Fresh 16/16 runs: `failed_checks=["delisting"]` with `data_quality_status=FAIL`, `settlement_policy_status=PASS`.
- `tradability` (new additive QG check): capital utilisation, positions, fill rate, rejected orders + unfilled reasons, suspensions, limit-price coverage, board lots/T+1, liquidity constraints, cost model, delisting settlement, each from actual run/bias evidence. Fresh runs: `WARNING` from `limit_price_coverage` + `liquidity_constraints` (`open_full`), `fill_rate=PASS` with real engine data (e.g. 001 tradable fill 0.9706, 114 rejected: missing_bar 65, insufficient_cash 29, limit_down 13, limit_up 7; 004 weekly fill 0.9048, 2,092 rejected; 003 fill 0.9803, 129; 002 fill 0.9259, 371).
- `reproducibility`: traceability/hashes alone are not reproduction; missing independent recompute evidence → `INCONCLUSIVE` (critical); fresh 16/16 runs are `INCONCLUSIVE` with `levels.traceable=true, artifacts_complete=true, cache_verification=true, independent_recompute=false`.
- `benchmark_validity` status-key mismatch fixed; per-period cross-validation persists (`benchmark_validity` PASS with full+aligned CV); matched-random seed names unique (`randomized_matched_sampling_seed{s}`); holdout check WARNING for EXPLORATORY viewed history; empty-slice warnings removed.
- Fault-injection tests in `tests/unit/test_phase5_0_fixes.py` (critical FAIL blocks formal/exploratory, non-critical FAIL preserved, INCONCLUSIVE for missing evidence, WARNING propagation); engine-fixture test for tradability; tests pass.
- **Limitation (F8)**: effective-universe `reference_universe` transforms and variant backtests use the effective experiment universe (cache keys/lineage record signatures), but engine analytics/rank IC/quantiles/attribution/matched-random still use the plan base spec universe; scoped in `docs/PHASE4_1_CORRECTIONS.md` §4 and `docs/PHASE5_DESIGN.md` §2.2. No current paper study is affected (all 16 variants share universe signature `6a33a6b24cda63c5`).

### (2) Which studies changed after the universe-neutralization fix?
From `docs/PHASE4_1_CORRECTIONS.md`:
- **Changed**: `blind_test_r2_overnight_intraday` — base universe had `min_avg_amount_20: 20m` and a variant raised it to `50m`; transforms previously ignored the floor. Rerun (old artifacts preserved in `artifacts/research/phase4_1/pre_phase5_0/`): 72 experiment metrics changed, e.g. `tug_20_style` mean Rank IC 0.03357 (t 9.120) → 0.03410 (t 9.291); baseline long-only cum −91.62% → −91.41%; acceptance remained REJECTED (0/3). Addendum in `docs/research/blind_test_report.md`.
- **Measured unaffected control**: `research_003_low_volatility` — rerun gave **0 metric differences** across all 24 experiments × 2 periods (spec hash unchanged; plan hash changed only via code fingerprint/normalized defaults).
- **Not rerun; expected unchanged by inspection**: Phase 4.1 studies 001/002/004/005/006 (no `min_avg_amount_20`/cap filters in base universe, no transform universe overrides). QG policy changes apply to all (reproducibility INCONCLUSIVE, delisting FAIL preserved, holdout WARNING, benchmark per-period CV, additive tradability).
- Paper studies (001–004) all share one universe and no transform universe overrides; their numbers were unaffected by the universe fix. A separate **warmup-history fix (F7)** changed the 001 calendar-formation JT grid (106–116 → 118–119 formations; see Q11/Q12 and paper 001 doc).

### (3) How many real papers were imported?
**6 papers** (`artifacts/papers/registry.sqlite`): pre-blind 5 = `jegadeesh_titman_1993`, `ang_hodrick_xing_zhang_2006`, `jegadeesh_1990`, `amihud_2019_revisit` (legal secondary source), `amihud_2002` (metadata-only, `NO_FILE`/`ACCESS_BLOCKED`); blind-test 6th = `bali_cakici_whitelaw_2011` (Bali, Cakici & Whitelaw 2011, "Maxing Out", JFE 99(2):427-446, DOI 10.1016/j.jfineco.2010.08.014; author-hosted accepted manuscript). Duplicate/version/dedupe logic tested offline (`tests/unit/test_phase5_papers.py`).

### (4) How many full texts were obtained?
**5 legal full texts** (local files under `artifacts/papers/files/<sha256>.pdf`, hashes match registry `content_hash`): pre-blind 4 = JT 1993 (28-page university-hosted JSTOR scan), Ang et al. 2003 working paper (43-page Rice author page), Jegadeesh 1990 (19-page scanned PDF, agent-vision), Amihud 2019 revisit (19-page open Critical Finance Review PDF); blind-test 5 = Bali/Cakici/Whitelaw 2011 author-hosted accepted manuscript (49 pages, Feb 2010, NYU Stern, PDF SHA-256 `16e618adfbe316da3653225b1a885584269c6eed94dbe6a3908720f0570d5658`). `amihud_2002` full text was **not** obtained (NYU archive HTTP 503 + Elsevier paywall; recorded blocker; metadata from Crossref/OpenAlex only; never used for formula/result claims).

### (5) How many verifiable formulas were extracted?
**12 formula records** (`artifacts/papers/formulas/<paper_id>/*.json`): pre-blind 9 = JT 1993 2 (`jt_momentum_formation` translated; `jt_overlapping_portfolio_return` generic capability gap), Amihud revisit 2 (`amihud_illiq_daily_proxy` translated; `amihud_iml_double_sort` generic gap), Ang 2003 2 (total volatility, IVOL market-model proxy — both translated), Jegadeesh 1990 3 (`jg1990_s1_reversal`, `jg1990_s12_momentum_lag` translated; `jg1990_two_lag_cross_sectional`/S0 capability gap); blind-test Bali/Cakici/Whitelaw 2011 3 (`bmw_max_1m` and `bmw_min_1m` translated; `bmw_max_n_multiday` MAX(N) rolling top-N average declared capability gap). All records carry evidence IDs, math text, variable/unit/timing map, assumptions and declared capability gaps where applicable.

### (6) How many formulas pass independent reference calculation?
**8/8 translated expressions PASS all four tests on the real A-share panel** (`paper run --validate-formulas-on-panel`); **4 capability-gap formulas are explicitly NOT_RUN (not PASS)**. Fresh values:
- `jt_momentum_formation`: hand PASS, reference vs engine PASS (max abs diff 0.0), reference truncation PASS, engine truncation PASS (0.0).
- `amihud_illiq_daily_proxy`: PASS, max abs diff 4.37e-11, truncations 0.0.
- `ang_total_volatility`: PASS, max abs diff 6.94e-14, reference truncation 0.0, engine truncation 1.30e-13.
- `ang_ivol_ff3_proxy` (1-factor market-model proxy; FF-3 declared gap): PASS, max abs diff 0.0, truncations 0.0.
- `jg1990_s1_reversal`, `jg1990_s12_momentum_lag`: PASS, max abs diff 0.0, truncations 0.0.
- Blind-test `bmw_max_1m` (`rolling_max(daily_return, window=21)`) and `bmw_min_1m` (`negate(rolling_min(daily_return, window=21))`): PASS all four tests, reference vs engine max abs diff 0.0 (2725×5565, 10,284,267 finite values).
- Capability gaps (4): `jt_overlapping_portfolio_return`, `amihud_iml_double_sort`, `jg1990_two_lag_cross_sectional` (implemented generically in `engine/paper_methods.py`; study-level Spec V2 truncation tests PASS on all features) and `bmw_max_n_multiday` (no rolling top-N-average operator; not substituted).
Validation status is PASS only when every core test is PASS (PARTIAL otherwise); prior real-panel validation is preserved when re-run without a panel; tests cover both (`tests/unit/test_phase5_papers.py`).

### (7) How many papers are end-to-end studied?
**5 studies end-to-end** (analyze → understanding/evidence → formula validation → feasibility/plan → 4 Spec V2 variants → generic engine + methods → comparison → 27-section report → KB): 001 JT 1993, 002 Amihud 2019 revisit as legal secondary source (target 2002 blocked), 003 Ang et al. 2003 WP, 004 Jegadeesh 1990, and blind-test 005 Bali/Cakici/Whitelaw 2011. All 20 variant runs (16 pre-blind + 4 blind) are COMPLETED with provenance, comparisons, reports, KB and dashboard; 90 evidence records total (54 + 36 blind). Three target papers have their own legal full text (JT 1993, Ang 2003 WP, Jegadeesh 1990); target Amihud 2002 is blocked and is never labelled a formal replication.

### (8) Which are strict replications?
**None (0).** No study is `EXACT_REPLICATION` or `CLOSE_REPLICATION` on the original market. All 5 studies (including blind-test `bali_cakici_whitelaw_2011`) are `CROSS_MARKET_REPLICATION` with `is_formal_original_market_replication=false`; `amihud_2002` plan is `NOT_FEASIBLE` (`ACCESS_BLOCKED`).

### (9) Which are cross-market?
**All 5 studies** are A-share cross-market tests of US-market papers (`CROSS_MARKET_REPLICATION`): 001 JT 1993 (US 1965–1989), 002 Amihud 2019 revisit (US 1964–1997 / 1998–2017; secondary source for 2002), 003 Ang et al. 2003 WP/2006 (US 1963–2000), 004 Jegadeesh 1990 (US 1929–1987), 005 blind Bali/Cakici/Whitelaw 2011 (US 1962–2005 main sample). Cross-market never replicates the original-market result; docs/reports state this explicitly.

### (10) Which cannot be replicated and why?
- **Amihud (2002) original**: `NOT_FEASIBLE`/`ACCESS_BLOCKED` — legal full text unavailable (NYU archive HTTP 503 on 2026-12-28; publisher paywall); no formula/result from the 2002 full text claimed; legal 2019 revisit used as secondary source (still cross-market, not formal replication).
- **Ang et al. aggregate-volatility exposure (VIX/SVOL/RVOL, FF-3 alphas)**: data unavailable (no VIX, no FF-3 SMB/HML, no risk-free series); local IVOL is a declared 1-factor market-model proxy.
- **Full original designs**: US CRSP/NYSE/AMEX history 1926–2000 unavailable; shorting/security lending unavailable (local long-only; theoretical long-short reported separately); fundamentals unavailable; 1-week skip mapped to 1-month analog; annual calendar-year ILLIQ ending November mapped to 21/252-day rolling proxies; no Shumway delisting-return adjustment in monthly theoretical sorts; historical limit prices/opening-auction volume/calibrated impact unavailable; estimated delisted float overlay (never official).
- **Jegadeesh 1990 S0 rolling multi-lag forecast**: generic capability gap (not expressible as a static expression/AST; Fama-MacBeth lag coefficients tested instead).
- **Blind-test Bali/Cakici/Whitelaw 2011**: declared gaps = Compustat book-to-market, FF-Carhart alphas, CRSP value-weighted market/T-bill risk-free, Dimson beta, MAX(N) rolling top-N-average operator (`bmw_max_n_multiday` capability gap), 10×10→5×5 sorts, 252d skewness proxy, 21d trailing window vs calendar month.

### (11) Differences original paper vs A-share
| paper | original market/period & headline | A-share result (EXPLORATORY) | difference |
|---|---|---|---|
| JT 1993 | US 1965–1989; 12/3 skip +1.49%/mo (t 4.28), 6/6 no-skip +0.95% (t 3.07) | 12/3 skip −0.018%/mo (t −0.04, p 0.966); 6/6 no-skip −0.007% (t −0.02, p 0.984); 3/3 no-skip −0.700%/mo (t −2.08, p 0.037); standardized 12-1 Rank IC −0.0119 (t −1.70); tradable top30 −42.21% vs EW +50.16% | medium momentum absent; short-horizon reversal negative; costs/turnover crush long-only; both sign comparisons CONTRADICT paper |
| Amihud 2002 / 2019 revisit | US 1964–1997 IML +0.635%/mo (t 4.47), FF-Carhart alpha +0.372% (t 3.80) | 21d ILLIQ raw +1.405%/mo (t 3.105); 252d +0.839% (t 1.875); FM residual beta −0.0039 (t −2.30); conditional sort avg −0.14% (t −0.53); style-neutral long-only −92.60% | raw premium positive but not independent of amount/size; residual sign flips; Shumway/calendar-year unavailable |
| Ang et al. 2006 (2003 WP) | US 1963–2000; FF-3 IVOL raw 5−1 −1.06%/mo, FF-3 alpha −1.31%; total-vol 5−1 −0.97% | 1-factor IVOL proxy low-minus-high +1.532%/mo (t 4.701) → 5−1 −1.532%; total-vol low-minus-high +1.019% (t 2.601) → 5−1 −1.019%; FM IVOL beta −0.00478 (t −2.90); correlation of IVOL & total-vol factor returns 0.926 | same direction; larger spread; FF-3/VIX untestable; equal-weight proxy; aggregate volatility exposure absent |
| Jegadeesh 1990 | US 1929–1987; a1 −0.092 (t −18.58), a12 +0.034 (t 9.09); S1 1.99%/mo, S12 0.93%/mo | FM lag1 −0.0340 (t −2.66), lag12 +0.0069 (t 1.57); S1 decile +1.360%/mo (t 3.145); S12 −0.395% (t −0.793); weekly reversal top30 −84.94% | short reversal present but weaker/tail-dependent; S12 absent; S0 gap; extreme long-only loses |
| Bali, Cakici & Whitelaw 2011 (blind 5th) | US 1962–2005 main sample; VW MAX high−low −1.03%/mo (t −2.83), 4-factor alpha −1.18% (t −4.71); EW −0.65% (t −1.83); paper claims MAX reverses negative IVOL relation (controlling MAX, IVOL +0.98%/mo t 4.88) | A-share MAX21 High−Low −1.073%/mo EW (t −2.73), −0.999% cap-wt (t −1.56), monotone Spearman −0.66/−0.81; weekly Rank IC −0.0630 (t −10.66); FM univariate −0.1474 (t −4.46), full −0.1381 (t −6.03); controlling IVOL MAX spread +0.20% (t 0.92, ns); FM with both IVOL −0.692 (t −8.76), MAX +0.068 (t 1.93); high-MAX long-only −87.47% full vs EW +50.16% | MAX effect direction confirmed in A-shares and robust to size/momentum/reversal/illiquidity/skewness controls; the paper's claim that MAX reverses the negative IVOL relation is **CONTRADICTED** locally (IVOL remains strongly negative; 10 SUPPORTS / 3 CONTRADICTS comparisons) |

Full tables: `docs/papers/001_momentum.md`, `002_amihud.md`, `003_volatility.md`, `004_reversal.md`, `docs/papers/CROSS_PAPER_ANALYSIS.md`.

### (12) Why did momentum perform poorly previously?
Agent inference from the 001 results: (i) construct mismatch — 20-day momentum/extreme top-30 selection is not JT's 3–12-month formation with skip and decile portfolios; even JT's original-method calendar grid is insignificant/negative on A-shares (12/3 skip −0.018%/mo; only 3/3 no-skip significant negative); standardized 12-1 Rank IC is −0.0119 (t −1.70); (ii) extreme long-only top30 concentrates in volatile/small/distressed names and loses (tradable −42.21% vs original-method decile +9.85% vs EW +50.16%); (iii) high turnover 9–15x/yr and costs (94.6k CNY in tradable baseline) add drag; (iv) 2023–2025 subperiod strongly negative (−0.78%/mo, t −1.03). No hidden bug is needed to explain prior failures; cross-market classification holds.

### (13) Why is reversal Rank IC significant but the portfolio loses badly?
From 004: weekly Rank IC `reversal_21` +0.0512 (HAC t 7.67, n=510; style-neutral +0.0446 t 8.14) and monthly decile spread +1.360%/mo (t 3.145), but the extreme deciles are tail-shaped: d10 (past losers) +0.84%/mo is below middle deciles d4–d9 (+0.99% to +1.14%); d1 (past winners) −0.52%. Extreme top-30/top-50 portfolios concentrate in small, illiquid, high-turnover, sometimes suspended/limit/delisting-risk stocks; turnover is 20–58x/yr (weekly top30 turnover 58.21, costs 409.3k CNY, rejected orders 2,092, fill rate 0.905) and the engine is long-only with next-open/lots/T+1 constraints while the paper's S1 is a zero-investment market-model abnormal spread. Extreme long-only loses −84.9% (weekly) / −72.5% (monthly) though reversal remains significant after style/liquidity neutralization — the problem is extreme-tail selection plus costs/constraints, not absence of cross-sectional signal. Middle-quantile implementation is an untested hypothesis for future pre-registered work.

### (14) Difference low-volatility vs idiosyncratic-volatility?
Locally: total-vol 21d low-minus-high spread +1.019%/mo (t 2.601) vs market-model IVOL proxy +1.532%/mo (t 4.701); their monthly long-short return correlation is **0.926** (same exposure largely). In Fama-MacBeth with both: IVOL beta −0.00478 (t −2.90) survives, total-vol +0.00258 (t 1.28) does not. The paper's third object — aggregate volatility risk exposure (VOL/ΔVIX betas) — is untestable locally (no VIX/options/FF-3); it must not be conflated with total or idiosyncratic volatility. FF-3 SMB/HML missing → IVOL is a 1-factor proxy, not exact Eq. (12).

### (15) Why did the Amihud sign flip?
Raw 21d ILLIQ high-minus-low is +1.405%/mo (t 3.105, monotone +0.988), but its monthly long-short return correlates 0.916 with 252d ILLIQ, 0.875 with low-amount and 0.918 with small-cap; after amount/size/vol/industry controls the Fama-MacBeth coefficient is −0.00390 (t −2.30), conditional bivariate sort average is −0.14%/mo (t −0.53) and flips negative within high-amount groups (−1.24%, t −3.06), and the style-neutral long-only loses −92.60%. The raw "illiquidity premium" is largely a size/liquidity-level proxy, not independent illiquidity alpha — matching Phase 4.1 study 005's sign flip. A 20d rolling Amihud proxy is also not the paper's annual calendar-year ILLIQ ending November applied to year y+1 (declared proxy).

### (16) Which factors have independent predictive power?
Separate **statistical significance** from **independent tradable alpha** (all exploratory):
- Statistically significant exploratory spreads: IVOL proxy +1.981%/mo (t 4.995 standardized; +1.532% t 4.701 methods), low_amount +1.836% (t 3.970), Amihud 21d +1.405% (t 3.105), short reversal +1.360% (t 3.145), low-vol +1.460% standardized / +1.019% methods (t 2.60), small-cap +1.287% (t 2.316); aligned window weaker (low-vol 1.883, reversal 1.856).
- **Not independent / not tradable proof**: Amihud residual FM beta −0.0039 (t −2.30), style-neutral long-only −92.6%; IVOL retains FM incremental signal (−0.0048, t −2.90) but correlates 0.926 with total vol and tradable long-only full +20.69% vs EW +50.16%; extreme reversal long-only loses −84.9% despite strong Rank IC; momentum has no significant A-share predictive power (Rank IC −0.0119, t −1.70; all 32 JT grid cells insignificant/negative except 3/3 negative significant).
- **Conclusion**: no new tradable long-only independent alpha is established by this batch after costs/style controls/benchmark comparison; low-amount/small-cap capture the strongest historical long-only returns (+300.58% low-amount variant) but belong to the same size/liquidity cluster already explored/viewed in prior phases. All statistically significant findings are exploratory.

### (17) Which factors express similar risk exposures?
From `artifacts/papers/cross_paper/cross_paper_summary.json` (monthly long-short return correlations, full window; date-aligned; |corr| ≥ 0.7 clusters):
- **Cluster 1 — illiquidity / low-amount / small-cap**: Amihud 21d ↔ 252d 0.916, ↔ low-amount 0.875, ↔ small-cap 0.918; Amihud 252d ↔ small-cap 0.939, ↔ low-amount 0.680; low-amount ↔ small-cap 0.675.
- **Cluster 2 — volatility**: IVOL proxy ↔ low-volatility 0.926.
- **Separate**: short reversal (correlations 0.20–0.38 with vol/illiquidity factors); medium momentum (negative with liquidity/size: −0.52 Amihud21, −0.55 low-amount, −0.42 small-cap; −0.25 reversal).
Aligned window clusters identical. Names do not imply independence.

### (18) Which results remain unexplained?
1. Short-reversal Rank IC is strong and survives style/liquidity neutralization while extreme loser long-only portfolios lose heavily for reasons beyond measured style/cost (distress/delisting/limit-suspension microstructure, extreme-tail skew, intraday/overnight composition are untested hypotheses).
2. Why low-amount/small-cap long-only returns are extremely large even after local costs and not fully captured by linear illiquidity measures (no calibrated impact/opening-auction data; liquidity/limit dynamics not modeled).
3. Magnitude of A-share IVOL/low-vol spread is larger than US (proxy construction, retail/market structure) and conditional IVOL incremental value needs out-of-sample confirmation.
4. January seasonality and S0 multi-lag forecast performance (Jegadeesh 1990) are not tested locally (no market-model abnormal-return/risk-free/January split replication; S0 capability gap).
5. Whether aligned-window industry-neutral IVOL (+131.11% vs EW +119.01% aligned) is robust or a selection artifact given high turnover and viewed history — unverified hypothesis.

### (19) Any new reusable research operators?
Yes, generic and paper-agnostic:
- `src/quantlab/engine/paper_methods.py`: monthly aggregation/month-end grid, formation return with skip, overlapping long-short portfolios (formation/holding/rebalance distinct), univariate/quantile sorts, independent/conditional bivariate sorts, cap/equal weighting, Fama-MacBeth cross-sectional regressions with HAC/Newey-West, monotonicity, subperiod, rolling stability, theoretical long-short vs spread significance.
- Expressions: `rolling_beta`, `rolling_residual_std` (trailing OLS residual std), field `market_return` (equal-weight local market proxy, explicitly not an official index).
- Pipeline infrastructure: paper registry/reader/evidence/understanding/formula reference validation/planner/Spec V2 generator/compare/KB/report/dashboard CLI; operator registry entries + tests (`tests/unit/test_phase5_papers.py`, `test_phase5_0_fixes.py`, `tests/integration/test_phase5_cli.py`).
- Registered as available generic operators; no paper ID/DOI/title dispatch in `src/quantlab`.

### (20) Any paper-specific hardcoding?
**No** in `src/quantlab`: grep for paper names/IDs/DOIs/titles/dispatch finds no per-paper branches (only generic names like `amihud_*` factors pre-existing from earlier phases and docs/skills examples). Paper studies are config-driven (`configs/papers/*.yaml` → four Spec V2 variants generated under `configs/research/phase5/<slug>/`); `paper_methods.py` is config/operator-driven. `scripts/run_phase5_cross_paper.py` has a default convenience config list, not execution dispatch. Tests verify no paper-specific generation paths.

### (21) Independent blind test success?
**Yes — blind test completed independently on frozen source with zero source edits.** Full record: `docs/papers/BLIND_REPLICATION.md`, per-paper doc `docs/papers/005_maxing_out.md`, config `configs/papers/005_maxing_out.yaml`, evidence `configs/papers/evidence/bali_cakici_whitelaw_2011.json`, generated Specs `configs/research/phase5/005_maxing_out/`, artifacts `artifacts/papers/{reports,studies,plans,formulas,comparisons}/…bali_cakici_whitelaw_2011…` and `artifacts/research/phase4_1/paper_005_max_*`.
- **Source hash before = after**: `cb8268dcf1d4627da6114896108b95bf7b73da271a3a846451f47bb6e15a4c58` (263 files, dirs `src/quantlab`, `scripts`, `skills`); no source/script/skill edits; `ruff check .` clean.
- **Paper**: Bali, Cakici & Whitelaw (2011), "Maxing Out: Stocks as Lotteries and the Cross-Section of Expected Returns", JFE 99(2):427-446; legally obtained author-hosted accepted manuscript (NYU Stern, 49 pages, Feb 2010, PDF SHA-256 `16e618adfbe316da3653225b1a885584269c6eed94dbe6a3908720f0570d5658`); unseen (not in registry/KB) and no duplicate found; `EXTRACTED`, 0 untrusted-instruction flags, 36 VERIFIED evidence records.
- **Understanding/formulas**: 30 fields (VERIFIED 25, EXTRACTED 2, AMBIGUOUS 1, INFERRED 2, MISSING 0), 12/12 cross-check items CHECKED; `bmw_max_1m` and `bmw_min_1m` PASS hand/reference/numeric/truncation on real panel (max abs diff 0.0); `bmw_max_n_multiday` honest CAPABILITY_GAP (no rolling top-N-average operator; no source edit).
- **Run**: `CROSS_MARKET_REPLICATION`, `is_formal_original_market_replication=false`, 4/4 Spec V2 variants COMPLETED (`study_run.json` total 370.1 s; 26 experiment-period rows); QG WARNING (known `delisting` data-quality FAIL preserved; reproducibility INCONCLUSIVE; formal_alpha_allowed=false; look-ahead and survivorship PASS); `paper reproduce` returned IDENTICAL for all variants and methodology; 27-section report + KB + dashboard (6 papers / 5 completed studies) refreshed.
- **Failures handled without platform edits**: two initial `paper run` attempts failed on the blind agent's own config mistakes (`E_WORKFLOW_FAILED` Fama-MacBeth variable syntax; `E_INVALID_SPEC` unused `illiq_1m` feature); fixed config only; third attempt succeeded without `--force` (documented in `BLIND_REPLICATION.md`).
- **Outcome**: blind test succeeded and exercised generic capabilities with no platform gap requiring source repair; declared data/capability gaps (BM, FF-Carhart, risk-free/CRSP VW, Dimson beta, MAX(N), skewness, 21d-vs-month) are recorded honestly.

### (22) True prospective record count?
**0.** No prospective shadow records were generated (previous record expired/stale; no target future data); all historical results are EXPLORATORY and no live/broker orders exist.

### (23) Full test results?
`uv run pytest -o addopts="" -q` → **410 passed, 1 skipped in 65.99 s** (exit 0). Baseline before Phase 5 changes: 390 passed, 1 skipped. Phase 5 test files: `tests/unit/test_phase5_0_fixes.py`, `tests/unit/test_phase5_papers.py`, `tests/integration/test_phase5_cli.py` (all offline synthetic TEST DATA, no live network; live AKShare suite remains opt-in `@pytest.mark.live`). `uv run ruff check .` → **All checks passed!**

### (24) Actual runtime, experiment count, peak memory?
- **Reproduce**: `paper reproduce` for all four pre-blind studies → all 4 variants per study `NUMERICALLY_EQUIVALENT`, cross-market methodology `IDENTICAL` (`artifacts/papers/reviews/reproduce_<paper_id>.json`).
- **Study runtimes** (final code, `study_run.json` `elapsed_seconds_total`): 001 309.8 s (cross-market methods 17.4 s, standardized 11.9 s), 002 281.4 s (17.7 s, 11.4 s), 003 319.5 s (14.6 s, 9.8 s), 004 312.8 s (12.1 s, 7.4 s), blind 005 370.1 s (standardized 7.6 s); **total 1,593.6 s ≈ 26.6 min** of recorded study time (includes real-panel formula validation; worker cold-cache wall time for the full rerun was longer, largely due to code-fingerprint cache invalidation, not a hang; earlier 2h kill occurred during the pre-final code rerun).
- **Experiment count**: 20 variant runs completed (16 pre-blind + 4 blind); 118 experiment-period records (92 pre-blind = 46 definitions × 2 periods; 26 blind = 13 definitions × 2 periods; per-study period rows 24/22/24/22/26). Plus formula validation (12 records), paper-method analyses (5–8 per study), comparisons (4+3+2+3+13 = 25 configured comparisons), reports, KB/dashboard.
- **Peak memory**: max per-variant artifact `peak_memory_mb` = **11,853 MB** (003 robustness/tradable; others 9,614–11,727 MB; blind 005 max 11,690 MB); worker `/usr/bin/time -l` peak memory footprint per paper process = 13,141,248–13,288,768 (raw `time -l` counter; consistent with ~13.2 GB peak RSS on Apple Silicon 36 GB). Single-machine sequential execution; no parallel engine runs for paper studies.

### (25) Next-stage suggestions
1. Pre-register any prospective test before viewing future data; true prospective count is 0 — the only route to forward validation.
2. Obtain legal full text for Amihud (2002) via institutional/publisher access (without bypassing paywalls) to replace the secondary-source study; verify published Ang et al. (2006) against the 2003 WP pages.
3. Add data/operators: FF-3/market factors, VIX/option-implied volatility, risk-free series, Shumway delisting-return adjustment in monthly theoretical sorts, historical limit prices/opening-auction volume/calibrated impact, official float shares for delisted names.
4. Implement generic rolling multi-lag forecast operator for Jegadeesh (1990) S0; test middle-quantile reversal implementation under pre-registration.
5. Extend effective-universe propagation to engine analytics/attribution/matched-random (F8) and include paper-method tests in a documented multiple-testing framework (F15).
6. Review the 2019-07-08 aligned-window rationale and avoid reusing viewed history as any form of out-of-sample evidence; keep all failures/negative cells retained.
7. Blind-test follow-ups: add generic rolling top-N-average operator (MAX(N)) and extend the study to univariate/bivariate sorts with skewness/BM controls where data become available; include 005 in cross-paper standardized correlation analysis in a future iteration (current cross-paper summary covers first-batch 001–004).

## Key artifact map
- Registry/evidence/understanding/formulas/plans: `artifacts/papers/{registry.sqlite, understanding/, formulas/, plans/, extracted/, comparisons/, provenance/, reviews/}`
- Study methods: `artifacts/papers/studies/<slug>/methods_*.json`
- Engine runs: `artifacts/research/phase4_1/paper_*` (16 variants; reports, experiments, run summaries)
- Cross-paper: `artifacts/papers/cross_paper/cross_paper_summary.json`
- KB/dashboard: `artifacts/papers/knowledge.sqlite`, `artifacts/papers/dashboard/dashboard.{html,json}`
- Per-paper reports: `artifacts/papers/reports/<paper_id>/report.{html,md,json}` (27 sections; 5 papers incl. blind 005)
- Blind test record: `docs/papers/BLIND_REPLICATION.md`, `docs/papers/005_maxing_out.md`, `configs/papers/005_maxing_out.yaml`, `configs/papers/evidence/bali_cakici_whitelaw_2011.json`, `artifacts/papers/reviews/source_hash_before_blind.json`
- Docs: `docs/PHASE5_*.md`, `docs/PAPER_*.md`, `docs/FORMULA_TRANSLATION.md`, `docs/REPLICATION_PROTOCOL.md`, `docs/PHASE4_1_CORRECTIONS.md`, `docs/papers/001..004*.md`, `docs/papers/CROSS_PAPER_ANALYSIS.md` (also `docs/CROSS_PAPER_ANALYSIS.md`), `docs/papers/BLIND_REPLICATION.md`.
