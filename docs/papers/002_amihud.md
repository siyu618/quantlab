# 002 — Amihud (2002), "Illiquidity and Stock Returns: Cross-Section and Time-Series Effects"

## 0. Access blocker (recorded honestly)
- **Target paper**: `amihud_2002`, Journal of Financial Markets 5(1):31-56, DOI 10.1016/S1386-4181(01)00024-6. Metadata imported and recorded; **full text NOT available**: NYU Faculty Digital Archive `https://archive.nyu.edu/bitstream/2451/26706/2/FIN-00-041.pdf` returned **HTTP 503 (archive under maintenance)** on 2026-12-28; publisher ScienceDirect/Elsevier paywalled; OpenAlex/Unpaywall list only the NYU green-OA copy. Status: `NO_FILE`, `replication_status=ACCESS_BLOCKED`.
- **No formula, table or result from the 2002 original is claimed as verified from its full text.** No abstract-only formal replication is performed.
- **Legal secondary full text used**: `amihud_2019_revisit` — Yakov Amihud (2019), "Illiquidity and Stock Returns: A Revisit", Critical Finance Review 8:203-221, legal open journal PDF (`http://cfr.ivo-welch.info/published/amihud2020illiquidity.pdf`, 19 pages, 12 evidence records). It is a separate follow-up paper explaining/extending the 2002 design (ILLIQ definition, filters, IML factor); imported separately and linked `EXTENDS` → `amihud_2002` in the KB.
- The A-share study below is therefore labeled **CONCEPTUAL / SECONDARY-SOURCE CROSS-MARKET** (`classification=CROSS_MARKET_REPLICATION` on `amihud_2019_revisit`, with `data_licensing_access=APPROXIMATE` noting 2002 full text blocked); it is **not** a formal replication of Amihud (2002).

## 1. What the legal secondary source states about the design (original_paper claims from revisit, with evidence)
- ILLIQ daily: "The illiquidity of stock j on day d is measured by ILLIQ = |return|/dollarvolume and is averaged over a 12-month period that ends in November of each year y"; ILLIQ_{j,y} used for year y+1 returns as in Amihud (2002) (PDF p.4; `655c1d83b148070e`, `40fd921515db8763`).
- Filters: delete stock-days with negative price, volume <100 shares, return <−100%; delete highest daily ILLIQ each year; include stocks priced $5–$1,000 with >200 valid days; exclude top 1% annual ILLIQ (PDF p.4; `25faf678cbaefdce`, `0feb16f72be61098`).
- Portfolio sort: 3 SD portfolios × 5 ILLIQ quintiles = 15 value-weighted portfolios (previous-month capitalizations); IML = average highest-ILLIQ quintile returns across 3 SD groups minus average lowest (PDF p.4–5; `ce0f83288dd0f457`, `c33db803b2d58d3e`, `b0ebf84783734474`).
- Revisit results (Table 1, PDF p.5–6; `ced2e4e8c8ee48a5`, `ac91553d00acf520`, `83ab0c8441653e5f`): IML mean **0.635%/month (t=4.47)** Period I 1964–1997 (408 months, 2002 sample period) and **0.430% (t=2.14)** Period II 1998–2017; FF-Carhart alpha **0.372% (t=3.80)** Period I, **0.403% (t=3.12)** Period II.
- Understanding: 30 fields (VERIFIED 21, EXTRACTED 5, AMBIGUOUS 1, INFERRED 2, MISSING 1 costs); 3 assumptions (only revisit used; rolling ILLIQ not calendar-year; cap-weight theoretical vs long-only engine). Costs not modeled in revisit → MISSING (do not assume costless tradability).

## 2. Formula translation
| formula | expression | validation |
|---|---|---|
| `amihud_illiq_daily_proxy` | `multiply(rolling_mean(divide(abs(daily_return), amount), 21), 1000000000)` | hand example PASS; independent reference vs engine on real panel PASS (max abs diff **4.4e-11**); reference truncation PASS; formula-level engine truncation PASS; study-level Spec V2 truncation PASS |
| `amihud_iml_double_sort` | generic `paper_methods.bivariate_sort` / cap-weight overlapping portfolios | NOT a single expression → capability gap declared; generic methods cover double sort / cap-weight evaluation (formula-level engine truncation not applicable) |

Unit/timing audit: uses `amount` (CNY turnover) not volume; returns decimal; **original annual calendar aggregation ending November applied next year is NOT exact** → rolling 21-day (short) / 252-day (annual analog) proxies; Shumway delisting adjustment and exact 2002 filters not identical → capability/data gaps declared. Formula validations at `artifacts/papers/formulas/amihud_2019_revisit/`.

## 3. Feasibility / plan (`artifacts/papers/plans/amihud_2019_revisit/replication_plan.yaml`)
CROSS_MARKET_REPLICATION; long-short → `short_capability=PROXY`; `formula_support=PROXY`; frequency/universe/data-licensing/industry/PIT/costs/trading APPROXIMATE; gaps list calendar-year aggregation, Shumway delisting adjustment, FF factors (for alpha), exact NYSE/AMEX filters, 1963–1997 history, shorting. Original `amihud_2002` plan: **NOT_FEASIBLE** (`data_licensing_access=UNAVAILABLE`, replication_status ACCESS_BLOCKED).

## 4. Local A-share studies (data version `dv_2718f96460ed`, EXPLORATORY)
Configs: `configs/research/phase5/002_amihud_revisit/002_amihud_revisit__*.yaml`. Runs (all COMPLETED; QG WARNING with non-critical failed `delisting`; reproducibility INCONCLUSIVE; tradability WARNING from limit-price coverage/open_full liquidity with fill_rate computed from engine execution capacity; formal_alpha_allowed=false):

| variant | research_id | plan_hash | spec_hash | exps | elapsed s | peak MB |
|---|---|---|---:|---:|---:|---:|
| original_method | `paper_002_amihud_original` | `80f3d9b66eab7368` | `d86801e1a437f052` | 2 | 57.0 | 9,614 |
| cross_market | `paper_002_amihud_cross_market` | `05edd19b07c3749e` | `eee319c9b31028af` | 2 | 53.6 | 10,323 |
| tradable | `paper_002_amihud_tradable` | `989310d6c546bbf2` | `3dfd55f3e063bb16` | 8 | 81.4 | 11,076 |
| robustness | `paper_002_amihud_robustness` | `a2477467a481f4c3` | `3abd0f78235b2183` | 10 | 47.8 | 11,076 |

Total 281.4 s (+17.7 s cross-market methods and 11.4 s standardized methods). Benchmark EW monthly +50.16% full / +119.01% aligned; benchmark CV PASS.

### Theoretical sorts (monthly equal-weight deciles, next-month return, HAC lag 1)
| analysis | signal / direction | long-short mean/month | HAC t | monotonicity Spearman | quantile extremes (1 → 10) |
|---|---|---:|---:|---:|---|
| `amihud_21_sort` (full) | 21d ILLIQ high-minus-low (`high_long`) | **+1.405%/mo** | **3.105** | +0.988 | 0.27% → 1.68% |
| `amihud_252_sort` | 252d rolling ILLIQ high-minus-low | +0.839%/mo | 1.875 | +0.976 | 0.59% → 1.43% |
| `low_amount_sort` | low 20d amount (low-minus-high) | **+1.836%/mo** | **3.970** | −1.000 (monotone decreasing with amount) | 1.63% → −0.21% |
| aligned 21d ILLIQ | 2019-07..2025-12 | +1.584%/mo | 2.744 | +1.000 | — |
| aligned low_amount | 2019-07..2025-12 | +1.848%/mo | 2.928 | −1.000 | — |

Subperiods (amihud_21): 2016–2019 +0.887% (t 1.37), 2020–2022 +1.730% (t 1.96), 2023–2025 +1.757% (t 2.09); rolling 24m positive windows 88.7%. For 252d ILLIQ: positive windows 71.1%.
Fama-MacBeth (`fama_macbeth_amihud`, 119 months, mean R² 0.152; rank-standardized exposures + size/amount/vol/industry dummies): **amihud_21 mean beta −0.00390 (HAC t −2.30)**; amt20 −0.00898 (t −5.14); size_log −0.00065 (t −0.37); vol20 −0.00026 (t −0.23). Raw positive illiquidity relation reverses after controls.
Bivariate conditional sort within 5 amount groups (amihud_21, quintiles): spread by amount group c1 +0.69% (t 2.53), c2 +0.71% (t 2.95), c3 −0.003% (t −0.01), c4 −0.87% (t −2.48), c5 −1.24% (t −3.06); average −0.14%/mo (t −0.53) → raw illiquidity effect is largely an amount/liquidity-level effect; within high-amount groups it flips negative.

### Engine long-only / tradable (next-open, lots, T+1, costs)
| variant / experiment | full cum | full Sharpe | aligned cum | costs full | turnover |
|---|---:|---:|---:|---:|---:|
| original_method 252d ILLIQ top 20% monthly | **+175.28%** | 0.696 | +114.07% | 118.3k | 1.94 |
| cross_market 21d ILLIQ top50 monthly | **+97.01%** | 0.417 | +107.69% | 148.8k | 10.70 |
| tradable 21d ILLIQ top30 monthly | +70.83% | 0.354 | +80.93% | 139.7k | 11.56 |
| tradable 252d ILLIQ top30 | **+208.44%** | 0.590 | +126.45% | 94.1k | 4.39 |
| tradable 21d style-neutral (size+amount+industry) | **−92.60%** | −0.840 | −80.36% | 94.7k | 20.64 |
| tradable low-amount long (`amount_mean_20` ascending) | **+300.58%** | 0.758 | **+317.22%** | 205.2k | 11.98 |
| robustness 60d ILLIQ | +107.24% | 0.441 | +121.57% | 93.2k | 6.72 |
| robustness 120d ILLIQ | +117.47% | 0.452 | +108.17% | 78.2k | 5.40 |

EW monthly benchmark +50.16% full / +119.01% aligned. Weekly Rank IC: `amihud_21` +0.0351 (ICIR 0.237, HAC t **4.76**, n=510); `amihud_252` +0.0160 (t 2.14); `amihud_120` +0.0206 (t 2.77).

## 5. Original vs local comparison
| comparison | paper claim | local value | status | note |
|---|---|---|---:|---|
| `am_cmp_21d_sort_sign` | IML mean +0.635%/mo (Period I, revisit Table 1) | A-share 21d ILLIQ spread +1.405%/mo | SUPPORTS sign | rolling proxy, different market/period |
| `am_cmp_252d_sort_sign` | FF-Carhart alpha +0.372%/mo | A-share 252d spread +0.839%/mo | SUPPORTS sign | proxy |
| `am_cmp_fm_residual_sign` | positive risk-adjusted alpha +0.372% | rank-standardized FM beta −0.0039 (t −2.30) | **CONTRADICTS sign** | different controls/method/market; residual sign flips after amount/size/vol/industry |

**Why does the sign flip / why 20d Amihud differs from low-amount (Q15):** raw A-share 21d ILLIQ high-minus-low is positive (+1.41%/mo) and highly monotone, but it is ~0.88–0.92 correlated with low-amount / small-cap exposures; after amount/size/vol/industry controls the Fama-MacBeth coefficient turns negative (−0.0039, t −2.30) and the conditional sort average is −0.14%/mo (insignificant) with negative spreads in high-amount groups. The raw "illiquidity premium" in A-shares is largely a size/liquidity-level proxy, not independent illiquidity alpha; low-amount long-only captures the same exposure with much higher cumulative return (+300.6% full) and lower style-neutral drawdown than neutralized Amihud. This matches Phase 4.1 study 005's sign flip.
Differences from original method: 21/252-day rolling vs calendar-year ending November; no Shumway delisting adjustment; equal-weight monthly deciles vs 3×5 value-weighted double sort; no risk-free/FF factors for alpha.

## 6. Failed / ambiguous & caveats
Neutralized Amihud (`amihud_21_style`, `amihud_252_joint`) loses heavily (−92.6% / −85.5%); 21d/252d long-only still below low-amount strategy; original 2002 full text blocked; QG WARNING (delisting data-quality FAIL preserved, reproducibility INCONCLUSIVE, tradability WARNING from limit-price coverage/open_full liquidity with fill-rate/rejections populated); all results exploratory.

## 7. Reproduce
```bash
uv run quantlab paper show --paper-id amihud_2002 --json          # ACCESS_BLOCKED metadata-only
uv run quantlab paper show --paper-id amihud_2019_revisit --json
uv run quantlab paper reproduce --paper-id amihud_2019_revisit --config configs/papers/002_amihud_revisit.yaml --json
uv run quantlab paper report --paper-id amihud_2019_revisit --config configs/papers/002_amihud_revisit.yaml --json
```
Reports: `artifacts/papers/reports/amihud_2019_revisit/report.{html,md,json}`.
