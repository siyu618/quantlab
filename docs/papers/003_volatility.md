# 003 — Ang, Hodrick, Xing & Zhang (2006), "The Cross-Section of Volatility and Expected Returns" (local full text: 13 Aug 2003 working paper)

- **Paper ID**: `ang_hodrick_xing_zhang_2006`
- **Full text/version**: legal local copy of the **13 August 2003 working paper** (43 pages) hosted on co-author Yuhang Xing's Rice University page (`http://www.ruf.rice.edu/~yxing/vol.pdf`; title page evidence `eb2df32159f65a50`). Published version: Journal of Finance 61(1):259-299, 2006, DOI 10.1111/j.1540-6261.2006.00836.x (NBER WP 10852). Page/equation numbers refer to the 2003 working paper PDF; the published 2006 version may differ.
- **Evidence records**: 14 records in `configs/papers/evidence/ang_hodrick_xing_zhang_2006.json` (including Table 10 sign-convention footnote `cb00183e0e4ed22b` and Table 8 p.38 text); all `document_version=working_paper_preprint`, `pdfplumber`, `VERIFIED`.
- **Replication classification**: **CROSS_MARKET_REPLICATION** (A-share test of a US study; original US/FF-3 result NOT replicated). `is_formal_original_market_replication=false`.
- **Stage/data**: EXPLORATORY; `dv_2718f96460ed`; 2016-01-01..2025-12-31 and aligned 2019-07-08..2025-12-31; SH/SZ PIT universe. Prospective = 0.

## 1. What the paper does (original_paper claims)
- Two distinct objects: (i) **aggregate volatility risk exposure** — stocks' sensitivity to innovations in market volatility (VIX/SVOL/RVOL; VOL factor, Table 2/4/5); (ii) **idiosyncratic volatility (IVOL)** relative to CAPM or Fama-French (1993) 3-factor model — residual std from daily returns over formation period. These are not the same; total volatility is also distinct.
- Equation (12) (PDF p.20; `a77dca84999c9fc1`, `1a9ba1e35b521c23`): r_i = α_i + β_MKT MKT + β_SMB SMB + β_HML HML + ε_i; IVOL = sqrt(var(ε_i)).
- 1/0/1 strategy (PDF p.20; `bbdc30f9f3f978bb`, `71aa7f5bfd3e05c2`): sort into 5 quintile portfolios on daily IVOL over past month (L=1,M=0,N=1), value-weighted, hold 1 month, rebalance monthly; robustness L/M/N variants (12/1/6 etc.) average overlapping value-weighted portfolios.
- Sample: US CRSP July 1963–December 2000 for cross-sectional volatility sorts (Table 9/10 notes p.38/40); VIX-based tests Jan 1986–Dec 2000 (p.13).
- Main results: Table 8 (table on PDF p.38; narrative on PDF p.21; `a802d7f7c30f6e2a`, `3b7ab1cab31ccfb9`, `033ce2cc407beabc`, `c4d38a5c16851cde`): high IVOL stocks earn abysmally low returns; FF-3 IVOL quintile 5 average return **−0.02%/month**; raw 5−1 spread **−1.06%/month**; CAPM/FF-3 alpha spreads **−1.38% / −1.31%/month**; total-vol quintile 5 0.09%/month vs quintile 1 1.06%, spread −0.97%/month; momentum control 5−1 alpha −0.66%/month (p.24 `234a9b10364147f2`); abstract p.2 (`1f80a6546bc8955b`); liquidity/small-size concern p.22 (`7afd96acb4889204`).
- **Sign convention clarified by evidence**: the Table 10/11 footnote (PDF p.40/41; evidence `cb00183e0e4ed22b`) defines the reported **"5-1"** column as **portfolio 5 (high IVOL) minus portfolio 1 (low IVOL)**; the abstract/p.21 wording "between quintile 1 and 5" is read with this convention (negative = high-IVOL underperformance). Our config labels/comparisons record this and invert local low-minus-high for sign comparison.
- Understanding: 30 fields: VERIFIED 20, EXTRACTED 5, AMBIGUOUS 2, INFERRED 2, MISSING 1 (costs); 2 assumptions (2003 working paper version; FF-3/VIX missing → market-model proxy; equal-weight engine approximation).

## 2. Formula translation (declared proxy, never silently altered)
| formula | expression | validation |
|---|---|---|
| `ang_total_volatility` | `rolling_std(daily_return, 21)` | hand PASS; reference vs engine real panel PASS (max abs diff **6.9e-14**); reference truncation PASS; formula-level engine truncation PASS; study-level Spec V2 truncation PASS |
| `ang_ivol_ff3_proxy` (Eq. 12) | `rolling_residual_std(daily_return, market_return, window=21)` | hand PASS; reference vs engine real panel PASS (max abs diff **0.0**); reference truncation PASS; formula-level engine truncation PASS; study-level Spec V2 truncation PASS |

**Data/capability gaps declared**: (1) Fama-French SMB/HML daily factor returns unavailable → FF-3 IVOL impossible; local uses a **1-factor market model** on the equal-weight cross-sectional `market_return` field (not an official factor/index). (2) VIX / aggregate volatility innovations unavailable → no aggregate volatility-exposure beta test; VIX/SVOL/RVOL factor replication not possible. Local IVOL and total-vol results are therefore **proxy/approximate** cross-market results, not exact FF-3 replication.

## 3. Feasibility / plan (`artifacts/papers/plans/ang_hodrick_xing_zhang_2006/replication_plan.yaml`)
CROSS_MARKET_REPLICATION; `financial_coverage=UNAVAILABLE` (FF factors, VIX), `formula_support=PROXY`, `short_capability=PROXY`, `financial_coverage=UNAVAILABLE`; market/universe/industry/trading/costs/PIT/frequency APPROXIMATE. Long-short theoretical spreads reported separately from long-only engine; value-weighted quintiles approximated by equal-weight local engine portfolios.

## 4. Local A-share studies (`dv_2718f96460ed`, EXPLORATORY)
Configs: `configs/research/phase5/003_ang_volatility/003_ang_volatility__*.yaml`. Runs (all COMPLETED; QG WARNING with non-critical failed `delisting`; reproducibility INCONCLUSIVE; tradability WARNING from limit-price coverage/open_full liquidity with fill-rate/rejections populated from engine execution capacity; formal_alpha_allowed=false):

| variant | research_id | plan_hash | spec_hash | exps | elapsed s | peak MB |
|---|---|---|---:|---:|---:|---:|
| original_method | `paper_003_ang_original` | `7fb260b567a36ac4` | `df84a673ae419f39` | 2 | 58.6 | 10,270 |
| cross_market | `paper_003_ang_cross_market` | `e944aa05c307d3ee` | `0d8a53bfe8049d39` | 2 | 54.2 | 11,303 |
| tradable | `paper_003_ang_tradable` | `b7182cdad578743b` | `1265ec43628d27a9` | 8 | 84.0 | 11,853 |
| robustness | `paper_003_ang_robustness` | `a2a33ffdb9eb21db` | `a9c637e0c4395deb` | 12 | 78.6 | 11,853 |

Total 319.5 s (+14.6 s cross-market methods and 9.8 s standardized methods). Benchmark EW monthly +50.16% full / +119.01% aligned; benchmark CV PASS.

### Theoretical sorts (monthly equal-weight quintiles, next-month return, HAC lag 1)
| analysis | signal / direction | low-minus-high spread | HAC t | monotone Spearman | quintile means (1..5) |
|---|---|---:|---:|---:|---|
| `ivol_proxy_sort` (full) | 21d market-model residual vol, low_long | **+1.532%/mo** | **4.701** | −1.000 (decreasing in IVOL) | 1.26%, 1.24%, 1.01%, 0.82%, **−0.27%** |
| `vol_total_sort` (full) | 21d total vol, low_long | +1.019%/mo | 2.601 | −0.700 | 0.96%, 1.16%, 1.09%, 0.92%, −0.06% |
| aligned IVOL proxy | 2019-07..2025-12 | +1.742%/mo | 3.147 | −0.927 | — |
| aligned total vol | 2019-07..2025-12 | +1.181%/mo | 1.883 | −0.442 | — |

Subperiods (IVOL proxy): 2016–2019 +1.70% (t 4.81), 2020–2022 +1.59% (t 2.16), 2023–2025 +1.25% (t 2.03). Total vol subperiods +1.22% (t 2.37), +1.19% (t 1.50), +0.59% (t 0.78).
Fama-MacBeth (`fama_macbeth_ivol`, 119 months, R² 0.154; rank-standardized + size/amount/industry): `ivol_capm_21` beta **−0.00478 (HAC t −2.90)**, `vol_21` +0.00258 (t 1.28), `amt20` −0.00463 (t −4.73), `size_log` +0.0001 (t 0.06) → IVOL retains incremental negative return relation after size/amount/industry; total vol loses significance conditional on IVOL.
Conditional bivariate sort within size quintiles (IVOL, low-minus-high): c1 +0.94% (t 4.05), c2 +2.13% (t 8.99), c3 +1.88% (t 7.18), c4 +1.29% (t 3.17), c5 +0.78% (t 1.81); average **+1.41%/mo (t 5.62)** → low-IVOL premium exists across all size groups, strongest in mid-size.

### Engine long-only / tradable (next-open, lots, T+1, costs)
| variant / experiment | full cum | full Sharpe | full MDD | aligned cum | aligned Sharpe | turnover |
|---|---:|---:|---:|---:|---:|---:|
| original_method total-vol top 20% monthly | **+6.99%** | 0.119 | −33.8% | +52.63% | 0.656 | 6.20 |
| cross_market top50 IVOL proxy monthly | **+39.83%** | 0.278 | −43.2% | +98.03% | 0.682 | 19.72 |
| tradable top30 IVOL proxy monthly | **+20.69%** | 0.198 | −47.6% | +91.29% | 0.648 | 20.55 |
| tradable total-vol top30 | +3.72% | 0.095 | −43.1% | +54.61% | 0.598 | 15.92 |
| tradable IVOL style-neutral | −8.52% | 0.070 | −52.3% | +54.06% | 0.432 | 18.38 |
| tradable IVOL 60d | +13.72% | 0.165 | −38.1% | +48.36% | 0.454 | 12.55 |
| robustness IVOL 120d | +19.83% | 0.195 | −34.5% | +50.80% | 0.498 | 8.00 |
| robustness total-vol 60d | +31.26% | 0.286 | −31.9% | +50.38% | 0.581 | 8.75 |
| robustness total-vol 21d style-neutral | −53.78% | −0.363 | −67.2% | +5.45% | 0.135 | 16.65 |
| robustness IVOL industry-neutral | +53.66% | 0.316 | −47.1% | **+131.11%** | 0.748 | 20.49 |

All below or near monthly theoretical EW (+50.16% full / +119.01% aligned) full-sample; aligned IVOL industry-neutral (+131.11%) exceeds EW aligned but with 20.5x turnover; costs full: original_method 325.9k CNY (6.2x turnover), cross_market 212.5k, tradable 192.9k. Weekly Rank IC: `ivol_capm_21` **−0.0737** (ICIR −0.574, HAC t **−12.19**, n=510); `vol_21` −0.0595 (t −7.54); `ivol_capm_21_ind` −0.0701 (t −13.10); style-neutral IVOL −0.0494 (t −15.50). Cost/capacity diagnostics model-conditional only.

## 5. Original vs local comparison (corrected 5-1 sign convention, evidence-linked)
| comparison | paper claim (evidence) | local value (inverted to 5-1) | status | note |
|---|---|---|---:|---|
| `ang_cmp_ivol_sign` | raw 5−1 −1.06%/mo (`3b7ab1cab31ccfb9`, p.21) | local low-minus-high +1.532%/mo → 5−1 = −1.532% | **SUPPORTS** (sign only) | local is 1-factor market-model proxy, equal-weight quintiles, monthly |
| `ang_cmp_total_vol_sign` | total-vol 5−1 −0.97%/mo (`c4d38a5c16851cde`) | local +1.019%/mo → 5−1 = −1.019% | **SUPPORTS** (sign only) | equal-weight quintiles, different market/period |

Agreement is qualitative/sign-level: magnitudes are larger locally (A-share IVOL proxy spread −1.53%/mo vs US −1.06%; full-sample spread −1.31% FF-3 alpha not testable due to missing FF-3). **Total vol vs idiosyncratic vol (Q14)**: locally total-vol 21d long-short +1.02%/mo (t 2.60) vs IVOL proxy +1.53%/mo (t 4.70); in Fama-MacBeth with both, IVOL −0.0048 (t −2.90) survives while total vol +0.0026 (t 1.28) does not; monthly long-short correlation of the two factor returns is **0.93**. So on A-shares the two are heavily overlapping exposure (both proxy low-vol), with residual IVOL conditional information; the paper's aggregate-volatility-exposure factor (VOL/ΔVIX) is untestable here (no VIX/option data) and must not be conflated with total/idiosyncratic volatility.

## 6. Failed / weak & caveats
- Original-method total-vol long-only +6.99% full vs EW +50.16%; weekly top30 total-vol +3.72% full; style-neutral full negative. Only aligned window / industry-neutral IVOL shows positive excess, with high turnover/costs.
- FF-3 SMB/HML and VIX unavailable → cannot reproduce Table 2/4/5 aggregate volatility exposure or FF-3 alphas; 2003 working paper not 2006 published version; value-weighted quintiles approximated by equal-weight engine; monthly theoretical sorts drop missing/delisted bars without Shumway delisting-return adjustment (declared approximation); QG WARNING (delisting raw FAIL preserved, reproducibility INCONCLUSIVE, tradability WARNING from limit-price coverage/open_full liquidity; fill_rate PASS 0.980 from engine execution capacity with 129 rejected orders).

## 7. Reproduce
```bash
uv run quantlab paper show --paper-id ang_hodrick_xing_zhang_2006 --json
uv run quantlab paper reproduce --paper-id ang_hodrick_xing_zhang_2006 --config configs/papers/003_ang_volatility.yaml --json
uv run quantlab paper report --paper-id ang_hodrick_xing_zhang_2006 --config configs/papers/003_ang_volatility.yaml --json
```
Reports: `artifacts/papers/reports/ang_hodrick_xing_zhang_2006/report.{html,md,json}`.
