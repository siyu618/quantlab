# 001 — Jegadeesh & Titman (1993), "Returns to Buying Winners and Selling Losers: Implications for Stock Market Efficiency"

- **Paper ID**: `jegadeesh_titman_1993`
- **Full text**: legal local copy of a 28-page JSTOR scan hosted on a University of Houston Bauer College course page (`https://www.bauer.uh.edu/rsusmel/phd/jegadeesh-titman93.pdf`; publisher copyright — local research copy only, never committed/redistributed). PDF p.1 = JSTOR cover; journal pp.65-91 = PDF pp.2-28.
- **Metadata**: Journal of Finance 48(1):65-91, 1993, DOI 10.1111/j.1540-6261.1993.tb04702.x.
- **Evidence**: 14 records (`configs/papers/evidence/jegadeesh_titman_1993.json` + abstract p.2); all `pdfplumber`, `VERIFIED`.
- **Replication classification**: **CROSS_MARKET_REPLICATION** (A-share test of a US 1965–1989 study; original US result is NOT replicated). `is_formal_original_market_replication=false`.
- **Stage/data**: EXPLORATORY; data version `dv_2718f96460ed`; 2016-01-01..2025-12-31 (full) and 2019-07-08..2025-12-31 (aligned), SH/SZ PIT universe. True prospective records = 0.

## 1. What the paper does (original_paper claims, with evidence)
- Sample: CRSP daily returns, NYSE/AMEX stocks, 1965–1989 (PDF p.4–6; evidence `614b1b7077a858bb`, `e573c7ba6a48f7f0`, `3f5e82555830b0ef`).
- Strategy: rank stocks at month start on past J-month return (J=3,6,9,12), form ten equal-weight deciles (top = winner/buy, bottom = loser/sell), hold K months (K=3,6,9,12), overlapping holding periods (each month holds K cohorts); 16 strategies + 16 skip-one-week variants (PDF p.5–6; evidence `7014bc6298630733`, `d20c91a1cad5ee67`, `b6026b4dc055bc78`, `db38380b8e6adae8`).
- Main results (Table I, PDF p.7; evidence `7472378859c74e71`, `677c148ff22dcf22`, `d2d96224d0bb90cb`, `9daf82944553037b`, `b7e3844724812065`):
  - All 32 zero-cost strategies positive; most successful 12-month/3-month skip-1-week **1.49%/month (t=4.28)**, no-skip 1.31% (t=3.74).
  - 6-month/6-month no-skip **0.95%/month (t=3.07)**, skip **1.10% (t=3.61)**; 6-month formation ~1%/month across holding periods.
- Understanding: 30 fields, status counts VERIFIED 21, EXTRACTED 3, AMBIGUOUS 3, INFERRED 2, MISSING 1 (costs not found in extracted main sections); 3 assumptions (21d≈1 month in expressions; monthly rebalanced cohorts approximate buy-and-hold; long-only engine approximates winner leg only). Formula cross-check protocol recorded: 12/12 items CHECKED with notes/evidence in `configs/papers/001_jegadeesh_titman_1993.yaml` → understanding artifact. Understanding at `artifacts/papers/understanding/jegadeesh_titman_1993.json`.

## 2. Formula translation (original evidence → QuantLab)
| formula | expression | validation |
|---|---|---|
| `jt_momentum_formation` (12-1 analog) | `pct_change(lag(close, 21), n=252)` (21/252 trading days ≈ 1/12 months) | hand example PASS; independent `reference_eval` vs engine on real panel PASS (max abs diff **0.0**); reference truncation PASS; formula-level engine truncation PASS; study-level Spec V2 truncation test PASS |
| `jt_overlapping_portfolio_return` | generic `engine.paper_methods.overlapping_analysis` (monthly formation/holding cohorts; theoretical long-short) | NOT a single expression → declared capability gap; implemented generically and tested on synthetic + real monthly panels (formula-level engine truncation not applicable) |

Variable map: price → `close` (total-return adjusted), units decimal/month, available at close t, trailing only. Unit/timing audit: 21-day≈month approximation; returns decimal; skip month via lag 21. Formula validations at `artifacts/papers/formulas/jegadeesh_titman_1993/`.

## 3. Feasibility / replication plan
`artifacts/papers/plans/jegadeesh_titman_1993/replication_plan.yaml`: classification **CROSS_MARKET_REPLICATION**; long-short paper on long-only local engine → `short_capability=PROXY` (theoretical long-short reported separately from tradable long-only); `formula_support=PROXY` (overlapping method generic; calendar months approximated by 21 trading days in expressions); market/universe/sample/frequency/costs/trading rules/industry/delisting/PIT all APPROXIMATE. Data gaps: 1965–1989 history unavailable, US CRSP/NYSE/AMEX universe, security-lending/shorting unavailable, month-length approximation, delisted float overlay estimated, no historical limit prices/impact.

## 4. Local Spec V2 studies (no per-paper Python)
Generated configs: `configs/research/phase5/001_jegadeesh_titman_1993/001_jegadeesh_titman_1993__{original_method,cross_market,tradable,robustness}.yaml`. Runs (all COMPLETED; QG **WARNING** with one non-critical failed check `delisting` = known raw delisting-alignment data-quality FAIL 0.644 from bias audit, never upgraded; reproducibility INCONCLUSIVE by design absent independent recompute; tradability WARNING from `limit_price_coverage`/`liquidity_constraints` (open_full model) while `fill_rate` PASS 0.9706 from engine `execution_capacity` with 114 rejected orders [missing_bar 65, insufficient_cash 29, limit_down 13, limit_up 7]; `formal_alpha_allowed=false`):

| variant | research_id | plan_hash | spec_hash | exps | elapsed s | peak MB |
|---|---|---|---:|---:|---:|---:|
| original_method | `paper_001_jt1993_original` | `78700d2a7c883b6c` | `67f6d2cfcb6ad45a` | 2 | 60.5 | 10,971 |
| cross_market | `paper_001_jt1993_cross_market` | `cee552487be237c1` | `9ddfe9b63d9f7415` | 2 | 47.3 | 11,329 |
| tradable | `paper_001_jt1993_tradable` | `c582358d8830e6c6` | `71d5c4c1e23908e7` | 8 | 70.7 | 11,329 |
| robustness | `paper_001_jt1993_robustness` | `effd664e59348141` | `0e250318723cce00` | 12 | 89.8 | 11,329 |

Total study elapsed 309.8 s (includes 17.4 s cross-market methodology and 11.9 s standardized methodology; calendar-formation month-end grid now starts from the loaded warmup history so JT J×K cells have 118–119 formations instead of losing 2016 months); monthly theoretical EW benchmark +50.16% full / +119.01% aligned (independent monthly EW; weekly independent EW +56.93% full / +127.96% aligned — engine benchmark EW matches independent monthly within 1.1pp cross-validation PASS; benchmark audit PASS).

### Original-method A-share test (calendar-month deciles, `paper_methods.overlapping_analysis`, equal-weight theoretical long-short)
32 J×K×skip combinations; key rows (mean monthly long-short spread, Newey-West HAC t with lag max(K-1,1)):
| J (months) | K | skip | mean/month | HAC t | p |
|---:|---:|---:|---:|---:|---:|
| 12 | 3 | 1 | −0.018% | −0.043 | 0.966 |
| 12 | 3 | 0 | −0.144% | −0.339 | 0.735 |
| 6 | 6 | 1 | +0.320% | 0.944 | 0.345 |
| 6 | 6 | 0 | −0.007% | −0.019 | 0.984 |
| 9 | 6 | 1 | +0.192% | 0.518 | 0.604 |
| 3 | 3 | 0 | −0.700% | **−2.084** | 0.037 |
Of the 32 J×K×skip cells, 13 have positive mean spreads; max |HAC t| is **2.084** (3/3 no-skip, −0.700%/month, p 0.037: significant negative short-horizon momentum). No other cell reaches |HAC t| ≥ 1.96; 12/3 skip is slightly negative and economically nil vs US +1.49%/month; 6/6 no-skip is negative; all 3-month cells are negative.

Univariate monthly decile sort on 12-1 momentum (`mom_12_1_sort`): long-short **−0.039%/month, HAC t −0.085**, monotonicity Spearman −0.09; quantile means non-monotone (group 1 0.57%, group 3 0.87%, group 5 1.13%, group 10 0.53%). Subperiods: 2016–2019 +0.36% (t 0.59), 2020–2022 +0.20% (t 0.20), 2023–2025 −0.78% (t −1.03); rolling 24m windows positive fraction 50.5%.

Fama-MacBeth (`fama_macbeth_mom`, 118 monthly cross-sections, mean R² 0.155): `mom_12_1` mean rank-standardized beta **+0.0014 (HAC t 1.58)**; `amt20` −0.0066 (t −6.49); `size_log` +0.0003 (t 0.19). Conditional bivariate sort within 5 size groups: long-short spread ranges −0.24% (smallest group c1, t −0.91) and −0.35% (c2, t −1.36) to +0.55% (largest group c5, t 1.11), average +0.04% (t 0.14) → no robust size-adjusted momentum.

### Engine long-only / tradable results (EXPLORATORY; next-open, lots, T+1, costs)
| variant / experiment | full cum | full Sharpe | full MDD | aligned cum | aligned Sharpe | turnover (full) |
|---|---:|---:|---:|---:|---:|---:|
| original_method top-decile winners monthly (quantile_select 0.1) | **+9.85%** | 0.140 | −32.2% | +10.20% | 0.190 | 4.96 |
| cross_market top50 12-1 monthly | **−29.38%** | −0.011 | −60.2% | −18.53% | 0.019 | 8.55 |
| tradable top30 12-1 monthly (baseline) | **−42.21%** | −0.064 | −65.8% | −17.89% | 0.049 | 9.19 |
| tradable 12/0 no-skip | −66.44% | −0.273 | −75.9% | −42.72% | −0.142 | 8.78 |
| tradable 6/1 | −82.41% | −0.499 | −84.2% | −62.20% | −0.339 | 10.81 |
| tradable 6/0 no-skip | −90.03% | −0.744 | −90.7% | −82.61% | −0.794 | 10.37 |
| robustness 6/1 style-neutral (size+amount+industry) | −1.76% | 0.109 | −63.2% | **+103.84%** | 0.628 | 14.87 |
| robustness 6/1 industry-neutral | −63.14% | −0.252 | −77.1% | −25.01% | −0.036 | 12.28 |
All EW benchmarks: monthly theoretical EW +50.16% full / +119.01% aligned. Costs full: original_method 157.5k CNY (4.96x turnover), cross_market 105.7k, tradable 94.6k, robustness style 127.3k — cost drag substantial (turnover 9–15x/yr); capacity diagnostics model-conditional only.

Weekly rank IC (`mom_12_1`, n=504 dates, ~3,617 names): mean Rank IC **−0.0119**, ICIR −0.082, HAC t −1.70 (p 0.089).

## 5. Original vs local comparison (claim-typed)
| comparison | original paper claim (evidence) | local QuantLab value | status | claim types |
|---|---|---|---:|---|
| `jt_cmp_12_3_skip_sign` | 12/3 skip 1.49%/mo (Table I p.7; `d2d96224d0bb90cb`) | A-share 12/3 skip +0.045%/mo | SUPPORTS (sign only) | original_paper vs quantlab_local; comparison agent_inference |
| `jt_cmp_6_6_noskip_sign` | 6/6 no-skip 0.95%/mo (`677c148ff22dcf22`) | A-share 6/6 no-skip −0.00002/mo | CONTRADICTS (sign) | same |

Both sign comparisons contradict the paper's positive winner-minus-loser signs (A-share 12/3 skip −0.018%/month, t −0.04; 6/6 no-skip −0.007%/month, t −0.02); the only |t| ≥ 1.96 cell is 3/3 no-skip at −0.700%/month (t −2.08, p 0.037), i.e. short-horizon reversal rather than medium momentum. Overall A-share momentum is absent/weak, especially 2023–2025 and after costs. Cross-market classification holds.

## 6. Why prior QuantLab 20-day momentum lost (agent_inference, evidence-linked)
- Different construct: 20-day reversal/momentum windows and extreme top30 selection are not JT's 3–12 month formation with skip month and decile portfolios; even JT's 12-1 decile spread on A-shares is ~0 and rank IC negative; extreme top30 portfolios concentrate in volatile/small names and lose more (tradable −42% vs decile original-method +9.85% vs EW +50.16%). Costs (turnover 9–15x) add drag. This explains why 20d momentum failed without requiring a hidden bug.

## 7. Failed/insignificant cells & limitations
All 32 JT cells retained (31 insignificant at 5%; 3/3 no-skip significant negative t −2.08); tradable variations all negative in full sample; QG WARNING (delisting data quality FAIL preserved, reproducibility INCONCLUSIVE without independent recompute, tradability WARNING from limit-price coverage and open_full liquidity; fill rate evidence populated from engine execution capacity; capacity model-conditional). Local evidence is A-share research only; US original result not replicated; 21-day≈month approximation in expressions; monthly rebalanced cohort approximation; no shorting. The paper's 1-week skip is mapped to a 1-month (21-day) skip analog; US 1-week microstructure timing is not directly testable monthly. Monthly theoretical sorts drop missing/delisted bars from group returns without Shumway delisting-return adjustment; delisting is handled separately in engine backtests (settle last close/haircut) — this can bias theoretical long-short spreads.

## 8. Reproduce
```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab paper show --paper-id jegadeesh_titman_1993 --json
uv run quantlab paper reproduce --paper-id jegadeesh_titman_1993 --config configs/papers/001_jegadeesh_titman_1993.yaml --json
uv run quantlab research reproduce --id paper_001_jt1993_cross_market --mode cache_verification --json
uv run quantlab paper report --paper-id jegadeesh_titman_1993 --config configs/papers/001_jegadeesh_titman_1993.yaml --json
```
Reports: `artifacts/papers/reports/jegadeesh_titman_1993/report.{html,md,json}`; provenance `artifacts/papers/provenance/001_jegadeesh_titman_1993__*.json`.
