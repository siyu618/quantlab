# 004 — Jegadeesh (1990), "Evidence of Predictable Behavior of Security Returns"

- **Paper ID**: `jegadeesh_1990`
- **Full text**: scanned published article, local 19-page JSTOR PDF (no text layer) from public academic finance archive (`http://finance.martinsewell.com/stylized-facts/dependence/Jegadeesh1990.pdf`; publisher copyright, local research copy only). PDF p.1 = JSTOR cover; article p.881 = PDF p.2 (article page = PDF page + 879).
- **Metadata**: Journal of Finance 45(3):881-898, 1990, DOI 10.1111/j.1540-6261.1990.tb05110.x.
- **Evidence**: 14 records (`configs/papers/evidence/jegadeesh_1990.json`) transcribed from rendered page images (PDF p.2–10; article page = PDF page + 879, so PDF p.2 = journal p.881) with `extraction_method=agent_vision`, `VERIFIED`; quotes are verbatim-normalized transcriptions; no automated text layer/OCR across all 19 pages (documented limitation).
- **Replication classification**: **CROSS_MARKET_REPLICATION** (US 1929–1987 study tested on A-shares; original US result NOT replicated). `is_formal_original_market_replication=false`.
- **Stage/data**: EXPLORATORY; `dv_2718f96460ed`; 2016-01-01..2025-12-31 and aligned 2019-07-08..2025-12-31. Prospective = 0.

## 1. What the paper does (original_paper claims, with evidence)
- Sample/design: CRSP monthly returns; serial-correlation tests Jan 1929–Dec 1982 (using Jan 1926–Dec 1987 CRSP and 60-month mean estimation); predictive decile portfolios **1934–1987** (PDF p.2 abstract `7db0a7ba86b010e6`; p.4 footnote 5 `858aed9887c70905`; p.8 `dcc89bc016ffa76d`).
- Model (Eq. 2, PDF p.4; `23ef87e23d980b33`): cross-sectional monthly OLS R_it − R̄_i = a_0t + Σ_{j=1}^{12} a_jt R_{i,t−j} + a_13t R_{i,t−24} + a_14t R_{i,t−36} + u_it, averaged as in Fama-MacBeth (1973). Note: R̄_i uses ex-post future sample period t+1..t+60 in Eq. 2 (acknowledged look-ahead caveat); the forecasting model uses raw returns instead (footnote 14).
- Serial-correlation result: **a1 = −0.092 (t = −18.58)**, **a12 = +0.034 (t = 9.09)**; F-test joint 48.97; average adjusted R² 0.108 (PDF p.5, verified in independent review); outside January a1 = −0.80 (t −17.2), a12 = 0.030 (t 7.96) (PDF p.7; evidence `f7a0cc5ff399a0b2`); F-test joint significance 48.97 (PDF p.5; evidence `29dff55a3d735747`).
- Strategies: **S0** multi-lag out-of-sample forecast → descending into 10 equal-weight portfolios; **S1** ascending one-month lagged return; **S12** descending twelve-month lagged return; portfolios revised monthly (PDF p.8–9; `dcc89bc016ffa76d`, `27c525a3115caeb5`).
- Abnormal return regression (Eq. 3, PDF p.9; `71ad583f1290561a`): R_pt − R_ft = α_p + β_p(R_mt − R_ft) + u_pt, CRSP equal-weighted market proxy, 1-month T-bill risk-free.
- Main results: S0 extreme decile abnormal spread **2.49%/month** (P1 +1.11% t=12.25, P10 −1.38% t=−16.90); outside January 2.20% (t 15.63), January 4.37% (t 5.42); **S1 1.99%/month**, **S12 0.93%/month** (PDF p.2, p.9–10; `7db0a7ba86b010e6`, `ef6e2d3af36c1c8b`, `878af95f40224815`, `0225605f02ac8820`).
- Costs/turnover: 0.5% two-way cost assumption; ~91% of securities revised each month; after costs S0/S1 abnormal returns 20.8%/13.9% per year (value of long position); S12 profits swamped by costs (PDF p.10; `d4f4f3b7b0f230db`, `b97b7d5e95fb8531`).
- Understanding: 30 fields: VERIFIED 24, EXTRACTED 3, AMBIGUOUS 1 (exact universe filters from scanned pages not fully extracted), INFERRED 2; 0 MISSING; 3 assumptions (vision transcription check scope; 21d≈month in expressions; S0 gap).

## 2. Formula translation
| formula | expression / implementation | validation |
|---|---|---|
| `jg1990_two_lag_cross_sectional` (Eq. 2, S0) | rolling 14-lag cross-sectional forecast regression with monthly coefficient updates | **capability gap**: not expressible as a single static expression/AST; generic monthly Fama-MacBeth coefficients tested instead (`paper_methods`), out-of-sample S0 forecast not packaged as reusable rolling-forecast operator |
| `jg1990_s1_reversal` | `negate(pct_change(close, n=21))` | hand PASS; reference vs engine real panel PASS (max abs diff **0.0**); reference truncation PASS; formula-level engine truncation PASS; study-level Spec V2 truncation PASS |
| `jg1990_s12_momentum_lag` | `pct_change(close, n=252)` | hand PASS; reference vs engine real panel PASS (max abs diff **0.0**); reference truncation PASS; formula-level engine truncation PASS; study-level Spec V2 truncation PASS |

Unit/timing audit: returns decimal; 21/252 trading days approximate calendar month/year; S1/S12 monthly ranking; no look-ahead; local Fama-MacBeth uses raw returns (paper footnote 14 forecast approach) without ex-post future mean R̄_i. Formula validations at `artifacts/papers/formulas/jegadeesh_1990/`.

## 3. Feasibility / plan (`artifacts/papers/plans/jegadeesh_1990/replication_plan.yaml`)
CROSS_MARKET_REPLICATION; `formula_support=PROXY` (S1/S12 translatable; S0 multi-lag rolling forecast gap); `short_capability=PROXY` (zero-investment P1−P10; long-only local engine → theoretical long-short separated); market/frequency/universe/industry/trading/costs/PIT APPROXIMATE. Missing: 1929–1987 history, CRSP/T-bill/EW market proxy, security lending/shorting, S0 rolling forecast.

## 4. Local A-share studies (`dv_2718f96460ed`, EXPLORATORY)
Configs: `configs/research/phase5/004_jegadeesh_1990/004_jegadeesh_1990__*.yaml`. Runs (all COMPLETED; QG WARNING with non-critical failed `delisting`; reproducibility INCONCLUSIVE; tradability WARNING from limit-price coverage/open_full liquidity with fill-rate/rejections populated; formal_alpha_allowed=false):

| variant | research_id | plan_hash | spec_hash | exps | elapsed s | peak MB |
|---|---|---|---:|---:|---:|---:|
| original_method | `paper_004_jg1990_original` | `bbe85ebee154f228` | `3a04f53c927eb5a2` | 2 | 55.4 | 10,216 |
| cross_market | `paper_004_jg1990_cross_market` | `4aa64f9abe3f9ecd` | `54d88a9b0b7f3820` | 2 | 48.6 | 11,355 |
| tradable | `paper_004_jg1990_tradable` | `dc81ce22509c7dab` | `1a7159bc1ef310c2` | 8 | 93.2 | 11,727 |
| robustness | `paper_004_jg1990_robustness` | `979ad3a1165a66ae` | `bccb87c88c519bf3` | 10 | 84.6 | 11,727 |

Total 312.8 s (+12.1 s cross-market methods and 7.4 s standardized methods). Benchmark EW: monthly +50.16% full / +119.01% aligned; tradable baseline weekly EW +56.93% full / +127.96% aligned; benchmark CV PASS after including rebalance frequency in benchmark cache key.

### Monthly Fama-MacBeth serial-correlation pattern (local A-share, 83 monthly cross-sections, raw returns, lag of 1..12,24,36 months; R² 0.081)
| lag (months) | mean beta | HAC t (lag 6) |
|---:|---:|---:|
| 1 | **−0.0340** | **−2.66** |
| 2 | −0.0165 | −2.05 |
| 3 | −0.0043 | −0.66 |
| 4 | −0.0189 | −3.02 |
| 12 | **+0.0069** | 1.57 |
| 24 | −0.0017 | −0.25 |
| 36 | +0.0038 | 0.81 |

Sign pattern matches the paper's key serial-correlation features: negative first-order (and early-lag) coefficients and positive 12-month coefficient; magnitudes are much smaller (A-share a1 −0.034 vs US −0.092; a12 +0.0069 vs +0.034) and 12-month is not significant (t 1.57). Note local regression uses raw returns (not paper Eq. 2 with ex-post R̄_i) — a documented methodological difference.

### Theoretical sorts (monthly equal-weight deciles, next-month return, HAC lag 1)
| analysis | signal | long-short mean/month | HAC t | monotone Spearman | quintile/decile means |
|---|---|---:|---:|---:|---|
| `s1_reversal_21_sort` | 21d reversal (past losers high), high_long | **+1.360%/mo** | **3.145** | +0.273 | d1 (past winners) −0.52%, d2 +0.49%, d3 +0.84%, d4 +1.14%, d5 +1.11%, d6 +1.05%, d7 +1.03%, d8 +1.11%, d9 +0.99%, **d10 (past losers) +0.84%** |
| `s12_momentum_12_sort` | 12m momentum high_long | −0.395%/mo | −0.793 | −0.261 | d1 0.62%, d5 1.08%, d6 1.11%, d10 0.23% |
| aligned S1 reversal | 2019-07..2025-12 | +1.085%/mo | 1.856 | +0.164 | — |
| aligned S12 | 2019-07..2025-12 | — | — | — | — |

S1 subperiods: 2016–2019 +1.69% (t 3.21), 2020–2022 +0.92% (t 0.98), 2023–2025 +1.36% (t 1.70). Conditional bivariate sort within 5 size groups (S1 long-short): c1 +0.67% (t 2.30), c2 +1.63% (t 5.45), c3 +1.19% (t 3.58), c4 +0.49% (t 1.41), c5 +0.36% (t 0.89); average **+0.87%/mo (t 2.92)** → reversal spread exists in all size groups, strongest in small/mid; survives size control on average though weaker in largest stocks.
Weekly Rank IC (`reversal_21`): mean **+0.0512** (ICIR 0.345, HAC t **7.67**, n=510); style-neutral `reversal_21_style` +0.0446 (t 8.14); liquidity-neutral +0.0468 (t 7.29); 5-day +0.0411 (t 7.29); 63-day +0.0492 (t 6.51).

### Engine long-only / tradable (next-open, lots, T+1, costs)
| variant / experiment | full cum | full Sharpe | full MDD | aligned cum | aligned Sharpe | cost full | turnover |
|---|---:|---:|---:|---:|---:|---:|---:|
| original_method 1-month reversal top decile monthly | **−19.82%** | −0.051 | −45.3% | +28.78% | 0.332 | 360.8k | 12.77 |
| cross_market top50 reversal monthly | **−57.30%** | −0.194 | −71.7% | −25.74% | −0.043 | 159.4k | 20.28 |
| tradable top30 reversal weekly (baseline) | **−84.94%** | −0.567 | −90.7% | −81.31% | −0.870 | 409.3k | 58.21 |
| tradable top30 reversal monthly | −72.51% | −0.331 | −82.3% | −39.45% | −0.139 | 124.2k | 20.72 |
| tradable monthly style-neutral | −81.99% | −0.529 | −87.5% | −47.71% | −0.231 | 109.5k | 20.51 |
| tradable weekly liquidity-neutral | −60.93% | −0.193 | −80.5% | −35.06% | −0.105 | 422.8k | 59.93 |
| robustness 5-day reversal | −79.06% | −0.454 | −86.4% | −46.33% | −0.211 | 117.5k | 21.10 |
| robustness 63-day reversal | −44.32% | −0.065 | −68.2% | −5.31% | 0.115 | 122.5k | 16.59 |
| robustness S12 12m momentum | −66.44% | −0.273 | −75.9% | −42.72% | −0.142 | 76.2k | 8.78 |

All long-only variants lose heavily full sample vs EW +50.16%; aligned EW +119.01%.

## 5. Original vs local comparison
| comparison | paper claim | local value | status | note |
|---|---|---|---:|---|
| `jg_cmp_lag1_sign` | a1 −0.092 (t −18.58) | A-share FM lag1 −0.034 (t −2.66) | **SUPPORTS** sign | local raw-return regression, no ex-post R̄_i |
| `jg_cmp_lag12_sign` | a12 +0.034 (t 9.09) | A-share FM lag12 +0.0069 (t 1.57) | **SUPPORTS** sign | 12-month positive but insignificant locally |
| `jg_cmp_s1_sign` | S1 extreme decile spread +1.99%/mo | A-share reversal decile spread +1.36%/mo (raw, not market-model abnormal) | **SUPPORTS** sign | different market/period/method; magnitudes not directly comparable |

## 6. Why Rank IC is significant but extreme Top30 loses badly (Q13) — evidence-linked answer
- **U-shape / extreme-tail weakness**: weekly Rank IC is strongly positive (+0.051, t 7.67), but the monthly decile means show the highest-reversal decile (past losers, d10) earns only +0.84%/mo, **below** middle deciles d4–d9 (+0.99% to +1.11%); d1 (past winners) is −0.52%. The decile long-short +1.36% is driven by d10 vs d1, while the best returns sit in middle/reversal-moderate stocks. A top-30/top-50 portfolio selecting only the extreme tail of d10 holds distressed, high-volatility/high-turnover stocks, not a diversified decile; its realized return is far worse than the decile average.
- **Turnover/costs**: extreme reversal portfolios have very high turnover (20–58x/year; full-sample cost 124k–423k CNY on 1M capital ≈ 12–42% of capital), crushing net return; weekly top30 turnover 58x and cost 409k → −84.9%.
- **Small-size/delisting/liquidity exposure**: conditional sort shows the spread is strongest in small/mid size groups and weakest in largest (c5 +0.36% t 0.89); extreme losers are disproportionately small, illiquid, often near suspension/limit/delisting conditions (missing-bar/limit rejection blocks trades; delisting settlement at last close/haircut). The engine's tradability evidence records rejected orders/low fill and limit coverage warning.
- **Long-only vs long-short**: the paper's S1 profit is a zero-investment abnormal spread (long past losers, short past winners) with market-model adjustment; local engine can only hold long stocks (top30 highest reversal), so it absorbs the winner-leg market beta and cannot short; plus raw returns vs market-model alphas.
- After size/style neutralization the Rank IC remains strong (t 8.1) but long-only extreme portfolios still lose (−82% / −72%), confirming the issue is extreme-tail selection + costs/constraints, not absence of cross-sectional signal. Middle quantiles rather than extreme top30 would be needed to harvest reversal gains; this is an agent inference to be tested in a future pre-registered study.

## 7. Failed/weak & caveats
- S0 multi-lag rolling forecast regression is a declared capability gap (no rolling cross-sectional forecast operator; formula-level engine truncation not applicable); S1/S12 and Fama-MacBeth lag coefficients are implemented generically. Monthly theoretical sorts drop missing/delisted bars without Shumway delisting-return adjustment (declared approximation). S12 momentum weak/insignificant locally. Scanned PDF evidence relies on agent-vision transcription of checked pages (p.2–10) with page mapping; exact universe filters remain AMBIGUOUS; original January seasonal results not separately tested locally (no market-model abnormal return replication). QG WARNING (delisting raw FAIL preserved, reproducibility INCONCLUSIVE, tradability WARNING from limit-price coverage/open_full liquidity; weekly baseline fill_rate 0.905 with 2,092 rejected orders from engine execution capacity). All exploratory.

## 8. Reproduce
```bash
uv run quantlab paper show --paper-id jegadeesh_1990 --json
uv run quantlab paper reproduce --paper-id jegadeesh_1990 --config configs/papers/004_jegadeesh_1990.yaml --json
uv run quantlab paper report --paper-id jegadeesh_1990 --config configs/papers/004_jegadeesh_1990.yaml --json
```
Reports: `artifacts/papers/reports/jegadeesh_1990/report.{html,md,json}`.
