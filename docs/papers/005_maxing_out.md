# 005 — Bali, Cakici & Whitelaw (2011), "Maxing Out: Stocks as Lotteries and the Cross-Section of Expected Returns"

- **Paper ID**: `bali_cakici_whitelaw_2011`
- **Full text/version**: legal local copy of the author-hosted accepted manuscript dated **February 2010** (49-page PDF) on co-author Robert F. Whitelaw's NYU Stern page (`https://pages.stern.nyu.edu/~rwhitela/papers/max%20jfe.pdf`; title page PDF p.1). Published version: *Journal of Financial Economics* 99(2):427-446, 2011, DOI `10.1016/j.jfineco.2010.08.014`. Downloaded 2026-12-29; PDF SHA-256 `16e618adfbe316da3653225b1a885584269c6eed94dbe6a3908720f0570d5658` (210,626 bytes, 49 pages). Publisher Elsevier copyright; local research copy only, not redistributed. Page numbers refer to the 49-page PDF (printed page = PDF page − 1; published JFE pagination may differ).
- **Evidence records**: **36** records in `configs/papers/evidence/bali_cakici_whitelaw_2011.json` (`document_version=working_paper_preprint`, all `VERIFIED`, source hashes stored); 28 `pdfplumber` verbatim text-layer quotes (line-break hyphenation normalized where noted) and 8 `agent_vision` transcriptions verified on rendered pages (Eq. 1 and univariate slope sentence PDF p.15, Eq. 2 and Eq. 6-7 PDF p.27, ILLIQ Eq. 8 PDF p.28, Table I PDF p.34, Table VI PDF p.40, Table VII PDF p.42; Tables IX–XI and Table X from text layer p.44-47). Extraction: `EXTRACTED`, 49/49 pages, 111,234 chars, 0 scanned pages, 0 untrusted-instruction flags.
- **Replication classification**: **CROSS_MARKET_REPLICATION** (A-share test of a US 1962–2005 study; original US result NOT replicated). `is_formal_original_market_replication=false`.
- **Stage/data**: EXPLORATORY; `dv_2718f96460ed`; 2016-01-01..2025-12-31, aligned 2019-07-08..2025-12-31; SH/SZ PIT universe. True prospective records = 0.

## 1. What the paper does (original_paper claims, with evidence)

- **Data/sample**: all NYSE/AMEX/NASDAQ financial and nonfinancial CRSP firms, CRSP daily/monthly returns **January 1926–December 2005**; Compustat equity book values for book-to-market (PDF p.4; `bdeb8a1a0fe48497`). Main portfolio and regression results **July 1962–December 2005** (522 months; PDF p.5, p.15; `2c9b7d88aad38f93`, `5f4db61b2587a144`).
- **Core variable MAX (Eq. 2, PDF p.27; `597f4c422ef0114c`)**: `MAX_{i,t} = max(R_{i,d}), d = 1,...,D_t`, the maximum daily return of stock i within month t. MIN = −min(R_{i,d}) (Eq. 3); TVOL = std of daily returns (Eq. 4); IVOL = std of daily residuals from a single-factor market model (Eq. 6–7, PDF p.27; `ecd39df75abef5bc`); `ILLIQ = |R|/VOLD` (Eq. 8, PDF p.28; `68d8d273e2861884`); MOM = cumulative return month t−12 to t−2 (`cf75a30d8c4a9fba`); REV = prior-month return (`14b7d96b04ce9e72`); SIZE = log market cap; BM = book-to-market (`2ae349fee4cfebdc`).
- **Univariate sort design (PDF p.5, p.34; `1e0adf4f4de153aa`, `2c9b7d88aad38f93`)**: decile portfolios formed **every month** by sorting stocks on MAX over the prior month; Portfolio 1 = lowest MAX, Portfolio 10 = highest MAX; value-weighted and equal-weighted; 4-factor Fama-French-Carhart alphas; Newey-West t-statistics.
- **Main results (Table I, PDF p.34; `b879c18cab29aaa3`, `965404e5efed6210`, `b8c53ae082e941f2`)**: value-weighted High MAX − Low MAX raw return **−1.03%/month** (t −2.83), 4-factor alpha **−1.18%/month** (t −4.71); equal-weighted raw **−0.65%/month** (t −1.83), alpha **−0.66%/month** (t −2.31). Average MAX rises from 1.30% (decile 1) to 23.60% (decile 10). Deciles 1–7 average ~1.00–1.16%/month VW; deciles 8–10 fall to 0.86%, 0.52%, −0.02%.
- **Alternative MAX(N) (Table II, PDF p.6, p.35; `9384772724f6e826`)**: sort on the average of the N highest daily returns in the month (N=1..5); VW raw difference worsens from −1.03% (N=1) to −1.23% (N=5); alphas −1.18% to −1.32%.
- **Conditional bivariate sorts (PDF p.12–14, p.40; `c4fe3ba398f829ea`, `dbf11175e4020338`, `678861ef8babc21e`, `624033bab5909da2`)**: first sort into control deciles, then sort on MAX within each control decile; average across the 10 control deciles. VW return differences: size **−1.22%** (t −4.49), BM −0.93%, MOM −0.65%, REV −0.81%, ILLIQ −1.11%; EW differences −1.11%, −0.59%, −0.76%, −0.83%, −0.81%. (Table VI PDF prints the BM t-stat as "(3.23)" while p.13 text says −3.23; recorded in evidence note.)
- **Fama-MacBeth regressions (Eq. 1, PDF p.15; `5f4db61b2587a144`; Table VII, PDF p.42; `cb6f912469e2f8e5`, `96eaf12614d009aa`, `33a482a3a49b6ebd`)**: monthly cross-sectional regression of R_{i,t+1} on MAX plus BETA, SIZE, BM, MOM, REV, ILLIQ. Univariate MAX slope **−0.0434** (t −2.92); full specification MAX slope **−0.0637** (t −6.16). Median MAX decile spread 16% × slope ≈ −69 bp/month.
- **MAX and IVOL (PDF p.18–22, Tables VIII–X; `a7ecf170c5110ce8`, `c9b5df1aa73b7c08`, `8e57af13e0c3bed5`, `845b818769b1f201`, `60cd9f48866fc7a8`, `9733ad900c7c2d9b`, `6f3b74b5e41725f1`)**: cross-sectional correlation MAX–IVOL ≈ **0.75**. Controlling for IVOL, VW MAX spread is −0.35%/month (t −2.42), EW −0.91% (t −7.86). Controlling for MAX, EW high-minus-low IVOL spread becomes **+0.98%/month** (t 4.88; alpha +0.95%, t 4.76) — the paper claims this **reverses** the negative IVOL-return relation of Ang et al. (2006, 2009). In Fama-MacBeth with MAX, the IVOL slope is +0.39 (t 4.69); in the full MAX+IVOL specification MAX −0.0886 (t −6.67).
- **Skewness controls (PDF p.24, Table XI, PDF p.47; `01f86317fae8d378`, `cb1ef1a95020f54e`)**: VW MAX spread after controlling for total/systematic/idiosyncratic skewness is −0.94% (t −3.06), −1.10% (t −3.75), −0.93% (t −2.96).
- **Robustness (PDF p.9–10; `21904d65a5bea78f`, `14c3202e7dfbdb8c`)**: excluding stocks priced below $5, VW/EW 4-factor alpha differences −0.81% / −1.14%; excluding the smallest NYSE size quintile, −0.72% / −0.44%. MAX is persistent: decile-10 stocks have a 35% chance of remaining in decile 10 and 68% probability of deciles 8–10 next month (PDF p.7; `a1803cd7c6ec39a1`).
- **Costs/limitations (PDF p.26; `703072c3b7902cc3`)**: exploiting the anomaly requires shorting extreme positive-return stocks; these stocks are small and illiquid, so short-sale constraints and transaction costs may impede implementation. No explicit cost model or net-of-cost test is reported.
- **Understanding**: 30 fields — VERIFIED 25, EXTRACTED 2 (costs: qualitative only; robustness), AMBIGUOUS 1 (exact main-sample CRSP filters), INFERRED 2 (null hypothesis, local prerequisites), MISSING 0; 6 replication assumptions; all 12 crosscheck-protocol items CHECKED with notes/evidence.

## 2. Formula translation (evidence-linked)

| formula | paper | expression / implementation | validation |
|---|---|---|---|
| `bmw_max_1m` | MAX_{i,t} = max(R_{i,d}) (Eq. 2, PDF p.27, ev. `597f4c422ef0114c`) | `rolling_max(daily_return, window=21)` | hand PASS; reference vs engine real panel **PASS** (max abs diff **0.0**, 2725 × 5565, 10,284,267 finite values, tol 1e-6); reference truncation PASS; formula engine truncation PASS; study-level Spec V2 truncation PASS |
| `bmw_min_1m` | MIN_{i,t} = −min(R_{i,d}) (Eq. 3, PDF p.27, ev. `597f4c422ef0114c`) | `negate(rolling_min(daily_return, window=21))` | hand PASS; reference vs engine real panel **PASS** (max abs diff **0.0**); reference truncation PASS; formula engine truncation PASS; study-level truncation PASS |
| `bmw_max_n_multiday` | MAX(N) = average of N highest daily returns in the month (PDF p.6, Table II, ev. `9384772724f6e826`) | **capability gap**: no rolling top-N mean / avg-of-top-N operator in the expression AST | declared gap, no proxy substituted, not simulated |

Timing/units: decimal daily returns (`daily_return`, total-return adjusted); 21 trading days ≈ 1 calendar month in expressions; trailing window at the month-end row uses data ≤ that close and predicts the next month (verified by truncation tests). Formula validations stored in `artifacts/papers/formulas/bali_cakici_whitelaw_2011/`.

**Declared data/capability gaps**: Compustat book-to-market (BM) unavailable; Fama-French-Carhart factor returns (SMB/HML/MOM) and CRSP value-weighted market index / one-month T-bill risk-free rate unavailable → no 4-factor alphas and no Dimson/Scholes-Williams beta; MAX(N) operator gap; 10×10 conditional bivariate grid approximated by 5×5 due to `min_names=50`; yearly skewness TSKEW/SSKEW/ISKEW approximated only by `rolling_skew(daily_return, 252)`; 21-day trailing window vs calendar-month D_t trading days; A-share universe/period/trading rules differ from US CRSP.

## 3. Feasibility / plan (`artifacts/papers/plans/bali_cakici_whitelaw_2011/`)

`CROSS_MARKET_REPLICATION`; `is_formal_original_market_replication=false`. Dimensions: `paper_market=APPROXIMATE`, `universe=APPROXIMATE`, `fields=APPROXIMATE`, `frequency=APPROXIMATE`, `sample_length=APPROXIMATE`, `history_coverage=APPROXIMATE`, `pit_availability=APPROXIMATE`, `delisted_coverage=APPROXIMATE`, `financial_coverage=UNAVAILABLE` (Compustat BM), `industry_classification=APPROXIMATE`, `trading_rules=APPROXIMATE`, `costs=APPROXIMATE`, `short_capability=PROXY` (long-short paper, long-only engine), `formula_support=PROXY`, `stats_support=APPROXIMATE`, `model_training=NOT_APPLICABLE`, `data_licensing_access=EXACT`. Long-short theoretical spreads and tradable long-only portfolios are reported separately.

## 4. Local A-share studies (`dv_2718f96460ed`, EXPLORATORY)

Configs: `configs/papers/005_maxing_out.yaml`; generated Spec V2: `configs/research/phase5/005_maxing_out/005_maxing_out__*.yaml`. Runs (all COMPLETED; QG WARNING with non-critical failed `delisting`; reproducibility INCONCLUSIVE; `formal_alpha_allowed=false`, `exploratory_allowed=true`; benchmark validity PASS; look-ahead truncation PASS; survivorship PASS):

| variant | research_id | plan_hash | spec_hash | exps | elapsed s | peak MB |
|---|---|---|---:|---:|---:|---:|
| original_method | `paper_005_max_original` | `db509590d50ac729` | `42e17fe694e46f3a` | 2 | 62.0 | 10,556 |
| cross_market | `paper_005_max_cross_market` | `6f2d0516e50370f9` | `1cc8cec728ec2e59` | 2 | 47.4 | 10,867 |
| tradable | `paper_005_max_tradable` | `80958262f68165f0` | `107869d72c15e152` | 8 | 79.4 | 11,690 |
| robustness | `paper_005_max_robustness` | `4efa28c1e72f7044` | `7cb5f5caf04acbc1` | 14 | 65.1 | 11,690 |

Total study run `elapsed_seconds_total=370.091` (includes 11.6 s real-panel formula validation, cross-market methodology 93.8 s, standardized methods 7.6 s, comparison, 27-section report, KB). Benchmark theoretical EW monthly: **+50.16% full** (Sharpe 0.296) / **+119.01% aligned** (Sharpe 0.657).

### Theoretical sorts (calendar month-end, monthly, 119 formation months; `direction=high_long` = High MAX − Low MAX; HAC lag 1)

| analysis | signal | spread %/month | HAC t | monotone Spearman | subperiods 2016–19 / 2020–22 / 2023–25 (%/mo, t) |
|---|---|---:|---:|---:|---|
| `max_1m_sort_ew` | trailing 21d MAX, EW | **−1.073** | **−2.73** | −0.661 | −1.551 (−3.16) / −1.055 (−1.40) / −0.466 (−0.58) |
| `max_1m_sort_cap_weight` | trailing 21d MAX, cap-wt | **−0.999** | −1.56 | −0.806 | −2.020 (−2.62) / −0.251 (−0.22) / −0.414 (−0.29) |
| `max_1m_sort_low_long_cap_weight` | Low − High MAX, cap-wt | +0.999 | 1.56 | −0.806 | (mirror) |
| `max_3m_sort_ew` | trailing 63d MAX, EW | −1.044 | −2.31 | −0.927 | −1.365 (−3.07) / −1.565 (−1.65) / −0.105 (−0.11) |
| `max_6m_sort_ew` | trailing 126d MAX, EW | −0.872 | −1.98 | −0.855 | −1.193 (−2.96) / −1.281 (−1.34) / −0.045 (−0.05) |
| `max_12m_sort_ew` | trailing 252d MAX, EW | −0.502 | −1.12 | −0.818 | −0.758 (−1.92) / −1.015 (−1.01) / +0.346 (0.37) |
| `min_1m_sort_ew` | −min daily return (MIN), EW | −0.603 | −1.58 | −0.891 | −0.714 (−1.24) / −0.162 (−0.24) / −0.900 (−1.23) |
| `ivol_1m_sort_cap_weight` | 21d market-model residual std, cap-wt | −1.434 | −2.21 | −0.879 | −2.236 (−2.97) / −0.622 (−0.46) / −1.201 (−0.91) |

Decile means (`max_1m_sort_ew`, %/month, decile 1..10): 0.776, 1.199, 1.203, 1.142, 1.216, 0.996, 0.987, 0.708, 0.203, **−0.296**. Cap-weighted decile 1 = 0.788%, decile 10 = −0.211%. The expected negative High-MAX spread is present in all full-sample windows and subperiods; strongest 2016–2019, weaker 2023–2025; low-MAX decile (1) is not a strong standalone long-only portfolio locally.

### Conditional bivariate sorts (5×5, equal-weight, average across control groups, HAC lag 4)

| analysis | signal / control | High−Low spread %/mo | HAC t | by control group c1..c5 (%/mo) |
|---|---|---:|---:|---|
| `bivariate_max_size` | MAX / log market cap | **−0.991** | −3.60 | −0.795, −1.669, −1.297, −0.747, −0.448 |
| `bivariate_max_mom` | MAX / 11m momentum | **−1.046** | −4.00 | — |
| `bivariate_max_rev` | MAX / prior-month return | −0.777 | −3.00 | — |
| `bivariate_max_illiq` | MAX / 21d amount-based ILLIQ | −0.872 | −2.97 | — |
| `bivariate_max_skew` | MAX / rolling 252d skewness | −0.755 | −2.57 | — |
| `bivariate_max_ivol` | MAX / 21d IVOL proxy | **+0.201** | 0.92 | +0.888, +0.596, +0.469, +0.093, −1.043 |
| `bivariate_ivol_max` | IVOL proxy / MAX | **−1.043** | −7.26 | −0.091, −0.720, −0.929, −1.231, −2.244 |

### Fama-MacBeth regressions (monthly cross-sectional OLS, raw/standardize=raw, HAC lag 4, 119 months, ~3.1–3.7k names)

| analysis | variable | mean slope | HAC t | fraction positive |
|---|---|---:|---:|---:|
| `fama_macbeth_max_univariate` | max_1m | **−0.1474** | −4.46 | 0.328 |
| `fama_macbeth_max_full` | max_1m | **−0.1381** | −6.03 | 0.263 |
|  | beta_1m | +0.0050 | 3.16 | 0.525 |
|  | rev_1m | −0.0248 | −2.99 | 0.373 |
|  | illiq_1m | +0.0258 | 3.26 | 0.644 |
|  | mom_11m | −0.0001 | −0.05 | 0.517 |
|  | log_market_cap | −0.0009 | −0.56 | 0.449 |
| `fama_macbeth_max_ivol` | max_1m | +0.0679 | 1.93 | 0.571 |
|  | ivol_1m | **−0.6923** | −8.76 | 0.261 |
| `fama_macbeth_ivol_univariate` | ivol_1m | −0.5590 | −6.33 | 0.311 |
| `fama_macbeth_max_full_skew` | max_1m | −0.1321 | −3.89 | 0.353 |
|  | skew_12m | −0.0015 | −1.33 | 0.420 |

`fama_macbeth_max_full` mean R² 0.165; `fama_macbeth_max_full_skew` R² 0.041.

### Engine long-only / tradable (next-open, board lots, T+1, commission 3bp min 5 CNY, historical stamp/transfer, 5bp slippage)

| variant / experiment | period | cum return | Sharpe | max DD | costs CNY | turnover (ann.) | avg positions |
|---|---|---:|---:|---:|---:|---:|---:|
| original_method: lowest-MAX decile (≈10%, EW) | full | **−7.67%** | 0.016 | −43.15% | 359,374 | 12.64 | 322.9 |
|  | aligned | +50.94% | 0.535 | −20.57% | 301,813 | 13.26 | 387.0 |
| cross_market: top50 lowest-MAX monthly | full | **−27.15%** | −0.127 | −55.47% | 165,797 | 19.56 | 50.5 |
|  | aligned | +33.66% | 0.379 | −31.12% | 163,033 | 20.14 | 50.0 |
| tradable: top30 lowest-MAX monthly | full | **−33.22%** | −0.190 | −58.85% | 154,016 | 20.31 | 30.3 |
|  | aligned | +20.48% | 0.273 | −35.15% | 159,113 | 20.88 | 30.0 |
| tradable: style-neutral MAX (top30) | full | +15.98% | 0.186 | −53.57% | 279,623 | 22.03 | 29.9 |
|  | aligned | +16.30% | 0.221 | −44.79% | 174,037 | 22.67 | 29.9 |
| tradable: high-MAX long-only (top30 highest MAX) | full | **−87.47%** | −0.532 | −91.55% | 88,243 | 19.18 | 28.6 |
|  | aligned | −64.41% | −0.282 | −79.09% | 91,222 | 19.90 | 29.3 |
| tradable: top50 lowest-MAX monthly (=cross_market) | full/aligned | −27.15% / +33.66% | −0.127 / 0.379 | −55.47% / −31.12% | 165,797 / 163,033 | 19.56 / 20.14 | 50.5 / 50.0 |
| robustness: MAX 3-month window | full | +28.04% | 0.246 | −40.57% | 147,444 | 13.21 | 30.2 |
|  | aligned | +64.42% | 0.649 | −15.85% | 116,902 | 12.99 | 30.0 |
| robustness: MAX 6-month window | full | +51.90% | 0.368 | −35.81% | 105,062 | 8.59 | 30.3 |
|  | aligned | +92.39% | 0.832 | −16.32% | 84,019 | 8.47 | 30.0 |
| robustness: MAX 12-month window | full | **+109.86%** | 0.605 | −33.35% | 99,623 | 5.35 | 30.1 |
|  | aligned | +66.84% | 0.665 | −16.16% | 53,267 | 5.22 | 30.1 |
| robustness: exclude price < CNY 5 | full | −36.17% | −0.212 | −57.73% | 148,534 | 20.03 | 30.3 |
|  | aligned | +22.63% | 0.287 | −28.09% | 163,936 | 20.92 | 29.9 |
| robustness: exclude microcap (mkt cap < CNY 3bn) | full | −43.64% | −0.309 | −61.24% | 144,843 | 19.94 | 30.3 |
|  | aligned | +4.73% | 0.124 | −32.74% | 146,964 | 20.42 | 30.0 |
| robustness: style-neutral MAX | full/aligned | +15.98% / +16.30% | 0.186 / 0.221 | −53.57% / −44.79% | 279,623 / 174,037 | 22.03 / 22.67 | 29.9 / 29.9 |

All long-only low-MAX portfolios underperform the theoretical equal-weight universe (+50.16% full / +119.01% aligned) in the full sample; the short-side signal is the dominant source of the theoretical High-minus-Low spread locally (the high-MAX long-only leg loses −87.47% full and −64.41% aligned, consistent with the negative MAX-return relation). Longer MAX windows (especially 12-month MAX, +109.86% full) select larger/lower-turnover stocks and do better long-only, but they are a different signal from the paper's one-month MAX.

### Rank IC and diagnostics

- Weekly Rank IC of `max_1m` (510 weekly dates): mean **−0.0630**, ICIR −0.473, HAC t **−10.66**, positive rate 0.327; BH-FDR (full + aligned labels) 2/2 significant. Yearly Rank IC negative in every year 2016–2025 (−0.047 to −0.077). Style-neutral Rank IC (`max_1m_style_neutral`, 504 dates): −0.0021 (HAC t −1.11) — the linear rank signal is largely spanned by size/liquidity/volatility/reversal/momentum/industry controls.
- Standardized methodology (`methods_standardized.json`): `std_max_1m_sort` EW High−Low −1.073%/mo, HAC t −2.73, monotone −0.661.
- Quality gate (all 4 variants): overall **WARNING**; critical checks PASS except `delisting` FAIL non-critical (delisted alignment within 30d fraction 0.6443; settlement policy PASS) and `reproducibility` INCONCLUSIVE (no independent recompute evidence); failed_checks `['delisting']`; `formal_alpha_allowed=false`; acceptance criteria `TEXTUAL_ONLY` (0 pass / 0 fail). Look-ahead truncation PASS (cutoff 2020-12-29, max abs diff 0.0, 1,551 rows); survivorship PASS (PIT incl. delisted; 253 delisted SH/SZ float shares estimated overlay); benchmark validity PASS (theoretical EW independent cross-validation aligned/full PASS).
- Tradability check WARNING: limit_price_coverage WARNING (historical limit prices unavailable, `limit_price_model=theoretical`), liquidity_constraints WARNING (`open_full`), fill_rate PASS — fill_rate_proxy 0.985 (original, 53,575 trades, 839 rejected: missing_bar 544, limit_down 179, insufficient_cash 63, limit_up 53), 0.975 (cross_market, 10,389 trades, 267 rejected), 0.972 (tradable, 6,396 trades, 181 rejected); delisting settlement PASS (settle_last_close, haircut 0); board lots/T+1 PASS; capacity/turnover diagnostics are model-conditional only (not real capacity).

## 5. Original vs local comparison (sign rules, evidence-linked; `artifacts/papers/comparisons/bali_cakici_whitelaw_2011.json`)

| comparison | paper claim (evidence; unit) | local value | status | note |
|---|---|---|---:|---|
| `cmp_max_vw_spread_sign` | VW High−Low MAX −1.03%/mo (`b879c18cab29aaa3`, `965404e5efed6210`) | −0.999%/mo cap-wt theoretical | **SUPPORTS** | sign only; A-share 2016–2025 |
| `cmp_max_ew_spread_sign` | EW High−Low MAX −0.65%/mo (`b879c18cab29aaa3`, `b8c53ae082e941f2`) | −1.073%/mo EW theoretical | **SUPPORTS** | sign only |
| `cmp_max_fm_univariate_sign` | FM univariate MAX slope −0.0434 (`cb6f912469e2f8e5`, `96eaf12614d009aa`) | −0.1474 | **SUPPORTS** | local slope larger in magnitude |
| `cmp_max_fm_full_sign` | FM full-spec MAX slope −0.0637 (`cb6f912469e2f8e5`, `33a482a3a49b6ebd`) | −0.1381 | **SUPPORTS** | local controls SIZE/BETA-proxy/REV/MOM/ILLIQ + PIT industry; BM missing |
| `cmp_max_size_bivariate_sign` | size-controlled VW −1.22%/mo (`624033bab5909da2`, `dbf11175e4020338`) | −0.991%/mo EW 5×5 | **SUPPORTS** | sign only |
| `cmp_max_mom_bivariate_sign` | momentum-controlled VW −0.65%/mo (`624033bab5909da2`) | −1.046%/mo | **SUPPORTS** | sign only |
| `cmp_max_rev_bivariate_sign` | reversal-controlled VW −0.81%/mo (`624033bab5909da2`) | −0.777%/mo | **SUPPORTS** | sign only |
| `cmp_max_illiq_bivariate_sign` | illiquidity-controlled VW −1.11%/mo (`624033bab5909da2`) | −0.872%/mo | **SUPPORTS** | sign only |
| `cmp_max_skew_bivariate_sign` | TSKEW-controlled VW −0.94%/mo (`cb1ef1a95020f54e`, `01f86317fae8d378`) | −0.755%/mo | **SUPPORTS** | local 252d rolling skewness proxy; sign only |
| `cmp_ivol_fm_univariate_sign` | FM univariate IVOL slope −0.0530 (t −0.97, `6f3b74b5e41725f1`) | −0.5590 (t −6.33) | **SUPPORTS** | paper insignificant; local strongly negative |
| `cmp_max_ivol_bivariate_sign` | IVOL-controlled VW MAX −0.35%/mo (t −2.42, `60cd9f48866fc7a8`, `c9b5df1aa73b7c08`) | **+0.201%/mo** (t 0.92) | **CONTRADICTS** | local 5×5 EW; MAX spread disappears in high-IVOL groups (c5 −1.04%) |
| `cmp_ivol_control_max_ew_sign` | EW IVOL Hi−Lo controlling MAX +0.98%/mo (`9733ad900c7c2d9b`, `8e57af13e0c3bed5`) | **−1.043%/mo** (t −7.26) | **CONTRADICTS** | local does not reverse the IVOL effect |
| `cmp_ivol_fm_with_max_sign` | FM IVOL slope with MAX +0.3857 (`6f3b74b5e41725f1`, `845b818769b1f201`) | **−0.6923** (t −8.76); MAX becomes +0.0679 (t 1.93) | **CONTRADICTS** | local IVOL remains negative, MAX loses significance |

Summary: **10 SUPPORTS / 3 CONTRADICTS**. The core cross-sectional MAX anomaly (high MAX → lower next-month returns) is directionally consistent in A-shares across univariate sorts, Fama-MacBeth, bivariate sorts, Rank IC and the long-only high-MAX leg. The paper's more specific US claim that MAX subsumes/reverses the negative IVOL-return relation (Ang et al. 2006) is **not** observed locally: in A-shares the IVOL negative relation survives MAX controls and MAX becomes insignificant once IVOL is included. Local magnitudes are larger for FM slopes (different market/period and raw-vs-rank regression details), and no FF-Carhart alphas could be computed.

## 6. Failed / weak results and limitations

- **CROSS_MARKET_REPLICATION, EXPLORATORY, no formal replication**: US 1962–2005 results are not replicated on A-shares 2016–2025 viewed history; sign agreement is cross-market evidence only, `is_formal_original_market_replication=false`, `formal_alpha_allowed=false`; QG WARNING (delisting alignment FAIL, reproducibility INCONCLUSIVE).
- **Long-only low-MAX is weak locally**: original_method −7.67% full, cross_market −27.15%, tradable −33.22% vs theoretical EW +50.16%; style-neutral +15.98% full but still below EW with 22x turnover and 280k CNY costs; aligned windows positive but below EW +119.01%. The anomaly is largely a short-side (high-MAX underperformance) effect locally; shorting is not implemented (theoretical only).
- **Contradicted claim**: MAX does not reverse the negative IVOL effect in A-shares (three CONTRADICTS comparisons).
- **Data/capability gaps**: book-to-market unavailable (financial_coverage UNAVAILABLE); no FF-Carhart factor returns (4-factor alphas not computed); no CRSP value-weighted market index/T-bill risk-free rate (IVOL uses equal-weight `market_return` proxy); Dimson/Scholes-Williams beta approximated by 1-factor rolling market-model beta; MAX(N) (Table II N=2..5) not expressible (capability gap, not simulated); 10×10 conditional sorts approximated by 5×5; skewness only total-skewness 252d proxy; 21-day trailing rolling window approximates calendar-month MAX (may straddle months); main-sample CRSP filter details AMBIGUOUS; delisting data-quality alignment 0.6443 (non-critical FAIL) and estimated float overlay for 253 delisted SH/SZ symbols (never official); true prospective shadow records = 0.
- **Return/claim typing**: original results `original_paper` (evidence VERIFIED); local numbers `quantlab_local`; comparisons `agent_inference`; all exploratory. The paper's Table VI BM t-stat is printed without a minus (PDF p.40) while text p.13 says −3.23; recorded verbatim.

## 7. Reproduce and artifact paths

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab paper show --paper-id bali_cakici_whitelaw_2011 --json
uv run quantlab paper validate --config configs/papers/005_maxing_out.yaml --json
uv run quantlab paper analyze --paper-id bali_cakici_whitelaw_2011 --config configs/papers/005_maxing_out.yaml --validate-on-panel --json
uv run quantlab paper run --config configs/papers/005_maxing_out.yaml --validate-formulas-on-panel --json
uv run quantlab paper reproduce --paper-id bali_cakici_whitelaw_2011 --config configs/papers/005_maxing_out.yaml --json
uv run quantlab knowledge rebuild --config-dir configs/papers --json
uv run quantlab paper dashboard --config-dir configs/papers --json
```

Reproduce result: all four variants `IDENTICAL` (cache verification) and cross_market methodology `IDENTICAL`; `metrics.all_identical=true` (saved `artifacts/papers/studies/005_maxing_out/reproduce.json`). Reports: `artifacts/papers/reports/bali_cakici_whitelaw_2011/report.{html,md,json}` (27 sections). Other artifacts: `artifacts/papers/formulas/bali_cakici_whitelaw_2011/*.json`; `artifacts/papers/plans/bali_cakici_whitelaw_2011/*`; `artifacts/papers/comparisons/bali_cakici_whitelaw_2011.json`; `artifacts/papers/studies/005_maxing_out/{study_run.json,methods_cross_market.json,methods_standardized.json,reproduce.json}`; `artifacts/papers/provenance/005_maxing_out__*.json`; variant runs under `artifacts/research/phase4_1/paper_005_max_{original,cross_market,tradable,robustness}/`; KB `artifacts/papers/knowledge.sqlite`; dashboard `artifacts/papers/dashboard/dashboard.{html,json}`.
