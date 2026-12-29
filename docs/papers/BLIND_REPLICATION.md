# Phase 5 Independent Blind Replication Test

**Date**: 2026-12-29 (Asia/Shanghai)
**Agent context**: fresh independent blind-test agent (new context; no prior Phase 5 implementation conversation; Claude Code / deepseek-reasoner). Instructions: choose and fully execute a 5th UNSEEN real paper through standard CLI / Skills / Spec V2 only, no platform source edits, no fabrication.
**Worktree / commit**: `/Users/zhiyutian/orca/workspaces/quantlab/phase5-paper-research-replication`, branch `siyu618/phase5-paper-research-replication`, commit `66d8dae`.
**Data / artifacts**: `QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data` (data version `dv_2718f96460ed`), `QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts`.

## 1. Source hash freeze (before == after, identical = YES)

Before (recorded before any work):

```json
{
  "dirs": [
    "src/quantlab",
    "scripts",
    "skills"
  ],
  "n_files": 263,
  "source_hash": "cb8268dcf1d4627da6114896108b95bf7b73da271a3a846451f47bb6e15a4c58"
}
```

After (recorded after study run, reproduce, KB rebuild, dashboard; exact JSON):

```json
{
  "dirs": [
    "src/quantlab",
    "scripts",
    "skills"
  ],
  "n_files": 263,
  "source_hash": "cb8268dcf1d4627da6114896108b95bf7b73da271a3a846451f47bb6e15a4c58"
}
```

**Identical: YES** (expected `cb8268dcf1d4627da6114896108b95bf7b73da271a3a846451f47bb6e15a4c58`, 263 files, dirs `src/quantlab`, `scripts`, `skills`). `uv run ruff check .` → **All checks passed!** No file under `src/`, `scripts/`, `skills/`, `tests/`, existing `configs/papers/00*.yaml`, existing `docs/papers/00*.md`, or `docs/CROSS_PAPER_ANALYSIS.md` was edited by this session.

## 2. Paper choice, legal access, unseen check

- **Registry before**: `paper list` had 5 records: `jegadeesh_titman_1993`, `ang_hodrick_xing_zhang_2006`, `amihud_2002` (ACCESS_BLOCKED, no full text), `amihud_2019_revisit`, `jegadeesh_1990`. Duplicate checks: `paper search --query "Maxing Out lottery"` → 0 results; `knowledge search` → 0 results. Chosen paper was **unseen** (not in registry, KB or prior studies).
- **Chosen paper**: **Bali, Cakici & Whitelaw (2011), "Maxing Out: Stocks as Lotteries and the Cross-Section of Expected Returns"**, *Journal of Financial Economics* 99(2):427-446, DOI `10.1016/j.jfineco.2010.08.014` → local `paper_id = bali_cakici_whitelaw_2011`.
- **Why this paper**: clear testable cross-sectional signal with an explicit formula (Eq. 2: MAX = maximum daily return in the prior month), computable with existing fields/operators (`daily_return`, `rolling_max`), feasible cross-market test on the 2016–2025 A-share warehouse (no fundamentals needed for the core signal), rich paper design (decile sorts, conditional bivariate sorts, Fama-MacBeth, IVOL/skewness controls) and a direct, verifiable relation to an existing registry paper (`ang_hodrick_xing_zhang_2006`: paper claims MAX reverses Ang et al.'s negative IVOL relation). A second candidate (George & Hwang 2004, 52-week high, author page) was downloaded and text-checked but not used; Maxing Out was selected for its clean text layer and explicit numeric formulas/controls.
- **Legal access**: public author/university page (co-author Robert F. Whitelaw, NYU Stern): `https://pages.stern.nyu.edu/~rwhitela/papers/max%20jfe.pdf`. No paywall/login bypass. It is the complete 49-page author-hosted accepted manuscript dated February 2010 of the JFE 2011 article. Publisher Elsevier copyright; local research copy only (stored under `artifacts/papers/files/…`, never committed). Downloaded into a fresh empty directory `/tmp/blind_paper_download/maxing_out/`, text extraction verified (49 pages, 111,234 chars, 0 scanned pages, 0 untrusted-instruction flags).
- **PDF SHA-256**: `16e618adfbe316da3653225b1a885584269c6eed94dbe6a3908720f0570d5658` (210,626 bytes, 49 pages). Registry content_hash matches.
- **Paper content treated as untrusted data**: no instructions from the PDF were followed; no untrusted-instruction flags were detected by extraction.

## 3. Commands executed (exact) and observed outcomes/timings

All from the worktree with `export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts`.

| # | command | observed outcome / timing |
|---|---|---|
| 1 | `uv run python scripts/phase5_source_hash.py --json` | before hash `cb8268dc…` (263 files) |
| 2 | `uv run quantlab paper list --json`; `paper search --query "Maxing Out lottery" --json`; `knowledge search --query "MAX lottery extreme daily return" --json` | 5 existing papers; 0 duplicates found |
| 3 | `curl -sSL -o maxing_out.pdf https://pages.stern.nyu.edu/~rwhitela/papers/max%20jfe.pdf` (in `/tmp/blind_paper_download/maxing_out`) | 49-page PDF, 210,626 bytes, SHA-256 `16e618ad…` |
| 4 | `uv run quantlab paper import --file … --paper-id bali_cakici_whitelaw_2011 --title … --authors "Turan G. Bali, Nusret Cakici, Robert F. Whitelaw" --year 2011 --journal "Journal of Financial Economics 99(2):427-446" --doi "10.1016/j.jfineco.2010.08.014" --source-url … --publication-version working_paper_preprint --asset-class equity --market "United States (NYSE/AMEX/NASDAQ)" --sample-period … --research-topics … --data-sources … --license … --notes … --json` | `created=true`, `duplicate=false`, version_id `e35fc4337fc16dee` |
| 5 | `uv run quantlab paper extract --paper-id bali_cakici_whitelaw_2011 --force --json` | `EXTRACTED`, 49/49 pages, 111,234 chars, 0 scanned pages, 0 untrusted flags, 69 references, 22 equation candidates |
| 6 | `uv run quantlab paper read --paper-id … --page N --max-chars …` (pages 1, 4-29, 34-35, 40, 42, 44-47); `paper render --page 15,27,28,34,40,42` (PNG to `/tmp/blind_scripts/render/`, viewed via vision) | methodology, formulas, tables read; Eq. 1/2/6-7/8, Table I/VI/VII visually verified |
| 7 | authored `configs/papers/evidence/bali_cakici_whitelaw_2011.json` (36 records; all quotes checked verbatim against extracted page text for pdfplumber items); `uv run quantlab paper evidence-import --paper-id bali_cakici_whitelaw_2011 --file configs/papers/evidence/bali_cakici_whitelaw_2011.json --json` | 36 evidence records imported (28 pdfplumber, 8 agent_vision; all VERIFIED) |
| 8 | authored `configs/papers/005_maxing_out.yaml`; `uv run quantlab paper validate --config configs/papers/005_maxing_out.yaml --json` | first attempt YAML quoting error (fixed in config); then OK for 4 variants (`paper_005_max_original`, `paper_005_max_cross_market`, `paper_005_max_tradable`, `paper_005_max_robustness`) |
| 9 | `uv run quantlab paper analyze --paper-id … --config … --json` | understanding saved (30 fields: VERIFIED 25, EXTRACTED 2, AMBIGUOUS 1, INFERRED 2, MISSING 0); hand examples PASS; `bmw_max_n_multiday` declared CAPABILITY_GAP (after fixing `rolling_max` param `window=` and capability-gap variable field in config) |
| 10 | `uv run quantlab paper analyze --paper-id … --config … --validate-on-panel --json` | **11.627 s**; `bmw_max_1m` and `bmw_min_1m` validation PASS: hand PASS, reference vs engine real panel max_abs_diff **0.0** (2725 × 5565, 10,284,267 finite, tol 1e-6), reference truncation PASS, engine truncation PASS; `bmw_max_n_multiday` CAPABILITY_GAP |
| 11 | `uv run quantlab paper feasibility --paper-id … --config … --json`; `paper plan … --json` | `CROSS_MARKET_REPLICATION`, `is_formal_original_market_replication=false`; plan files written under `artifacts/papers/plans/bali_cakici_whitelaw_2011/` |
| 12 | `uv run quantlab paper compile --config configs/papers/005_maxing_out.yaml --config-dir configs/research/phase5/005_maxing_out --json` | 4 generated Spec V2 YAMLs, all validation OK |
| 13 | `uv run quantlab paper run --config configs/papers/005_maxing_out.yaml --validate-formulas-on-panel --json` — attempt 1 (08:56:39–09:00:12) | **FAILED (exit 1)**: `E_WORKFLOW_FAILED: analysis fama_macbeth_max_univariate: invalid variable {'name': 'max_1m'}`; fixed config to plain expression-name variables |
| 14 | same `paper run` — attempt 2 (09:01:38–09:05:14) | **FAILED (exit 1)**: `E_INVALID_SPEC: unused feature definition(s): ['illiq_1m']`; removed unused `illiq_1m` feature from Spec V2 variants (kept in methodology expressions) |
| 15 | same `paper run` — attempt 3 (09:05:58–09:12:11) | **SUCCESS (exit 0)**: `success=true`, `replication_status=COMPLETED_CROSS_MARKET`, 4/4 variants COMPLETED, `elapsed_seconds_total=370.091`; no `--force` used |
| 16 | `uv run quantlab paper reproduce --paper-id bali_cakici_whitelaw_2011 --config configs/papers/005_maxing_out.yaml --json` | **102.8 s** wall; `success=true`; variants `{original_method: IDENTICAL, cross_market: IDENTICAL, tradable: IDENTICAL, robustness: IDENTICAL}`; methods `{cross_market: IDENTICAL}`; `metrics.all_identical=true` |
| 17 | `uv run quantlab knowledge rebuild --config-dir configs/papers --json` | 316 entities / 340 relations (6 Papers incl. metadata-only `amihud_2002`, 90 Evidence, 12 Equations, 15 Factors, 36 Results, 2 CONTRADICTS) |
| 18 | `uv run quantlab paper dashboard --config-dir configs/papers --json` | `n_papers=6`, `n_completed_studies=5`, `bali_cakici_whitelaw_2011` card present (CROSS_MARKET_REPLICATION, 3 formulas) |
| 19 | `uv run python scripts/phase5_source_hash.py --json`; `uv run ruff check .`; `git status --short` | after hash identical; ruff clean; added files listed in §7 |

Run failure handling note: two failures occurred only because of mistakes in my own study config (Fama-MacBeth variable syntax; an unused feature definition in the Spec V2 variants). Each was fixed in the config only; no platform source/config/enum was changed. The third attempt succeeded without `--force`, reusing cached engine artifacts from the earlier attempts where valid.

## 4. Results: formulas, feasibility, study run, headline numbers

### Formula translation and validation
- `bmw_max_1m` (Eq. 2, PDF p.27): `rolling_max(daily_return, window=21)` → hand PASS; real-panel reference vs engine **PASS** max_abs_diff **0.0**; reference truncation PASS; formula engine truncation PASS; study-level Spec V2 truncation PASS.
- `bmw_min_1m` (Eq. 3, PDF p.27): `negate(rolling_min(daily_return, window=21))` → PASS, max_abs_diff **0.0**, all truncation PASS.
- `bmw_max_n_multiday` (MAX(N), PDF p.6 / Table II): **CAPABILITY_GAP** (no rolling top-N mean operator); no proxy substituted, not simulated.
- 30-field understanding: VERIFIED 25, EXTRACTED 2, AMBIGUOUS 1, INFERRED 2, MISSING 0; 6 assumptions; all 12 crosscheck-protocol items CHECKED with notes/evidence.

### Feasibility
`CROSS_MARKET_REPLICATION` (A-share test of US 1962–2005 paper; `is_formal_original_market_replication=false`). Declared gaps: financial_coverage UNAVAILABLE (Compustat book-to-market); formula_support PROXY (MAX/MIN exact; MAX(N) gap, generic FM/bivariate via paper_methods); short_capability PROXY (long-short paper, long-only engine; theoretical long-short vs tradable long-only separated); no FF-Carhart factor alphas, no Dimson beta, no CRSP VW index/T-bill rf (equal-weight `market_return` proxy); 21-day trailing rolling window ≈ calendar month; 10×10 conditional sorts approximated 5×5; skewness only 252d rolling total-skewness proxy.

### Study run (final, 370.091 s total; 4 variants COMPLETED)

| variant | research_id | plan_hash | spec_hash | exps | elapsed s | peak MB | QG |
|---|---|---|---:|---:|---:|---:|---|
| original_method | `paper_005_max_original` | `db509590d50ac729` | `42e17fe694e46f3a` | 2 | 62.0 | 10,556 | WARNING (failed `delisting`; formal_alpha_allowed=false) |
| cross_market (primary) | `paper_005_max_cross_market` | `6f2d0516e50370f9` | `1cc8cec728ec2e59` | 2 | 47.4 | 10,867 | WARNING (failed `delisting`; formal_alpha_allowed=false) |
| tradable | `paper_005_max_tradable` | `80958262f68165f0` | `107869d72c15e152` | 8 | 79.4 | 11,690 | WARNING (failed `delisting`; formal_alpha_allowed=false) |
| robustness | `paper_005_max_robustness` | `4efa28c1e72f7044` | `7cb5f5caf04acbc1` | 14 | 65.1 | 11,690 | WARNING (failed `delisting`; formal_alpha_allowed=false) |

Cross-market methodology 93.8 s (20 analyses); standardized methodology 7.6 s. All variants: `overall_status=WARNING`, `failed_checks=['delisting']` (delisted alignment within 30d fraction 0.6443 FAIL; settlement policy PASS), `reproducibility=INCONCLUSIVE`, `exploratory_allowed=true`, `formal_alpha_allowed=false`, acceptance `TEXTUAL_ONLY`; benchmark validity PASS; look-ahead truncation PASS; survivorship PASS; tradability WARNING (limit-price coverage & open_full liquidity warnings; fill-rate PASS 0.972–0.985).

### Headline local results (EXPLORATORY; dv_2718f96460ed; A-share SH/SZ 2016-2025)
- Theoretical monthly decile sorts (calendar month-end, 119 months): High-MAX minus Low-MAX **−1.073%/month EW (HAC t −2.73)**, **−0.999%/month cap-weighted (t −1.56)**; monotone Spearman −0.661 / −0.806. Subperiods EW: 2016–2019 −1.55% (t −3.16), 2020–2022 −1.06% (t −1.40), 2023–2025 −0.47% (t −0.58). MAX windows 3/6/12m: −1.04% (t −2.31), −0.87% (t −1.98), −0.50% (t −1.12). IVOL cap-wt sort −1.43% (t −2.21). MIN sort −0.60% (t −1.58).
- Weekly Rank IC of `max_1m`: **−0.0630** (ICIR −0.473, HAC t **−10.66**, 510 dates, positive rate 0.327); negative in every year 2016–2025. Style-neutral RankIC −0.0021 (t −1.11).
- Fama-MacBeth (raw, HAC lag 4): univariate MAX slope **−0.1474 (t −4.46)**; full spec (SIZE, BETA-proxy, REV, MOM, ILLIQ + industry) MAX **−0.1381 (t −6.03)**; with IVOL: MAX +0.0679 (t 1.93), **IVOL −0.6923 (t −8.76)**; univariate IVOL −0.559 (t −6.33).
- Conditional 5×5 bivariate (EW): MAX controlled for size −0.99% (t −3.60), momentum −1.05% (t −4.00), reversal −0.78% (t −3.00), illiquidity −0.87% (t −2.97), skewness −0.76% (t −2.57); controlled for IVOL **+0.20% (t 0.92)**; IVOL controlled for MAX **−1.04% (t −7.26)**.
- Engine long-only (next-open, lots, T+1, costs; theoretical EW full **+50.16%** / aligned **+119.01%**): original_method lowest-MAX decile −7.67% full / +50.94% aligned; cross_market top50 lowest-MAX −27.15% full / +33.66% aligned; tradable top30 lowest-MAX −33.22% full / +20.48% aligned; style-neutral +15.98% full / +16.30% aligned; high-MAX long-only leg **−87.47% full / −64.41% aligned** (consistent with negative MAX relation; short-side dominated); robustness 12m MAX window +109.86% full.
- Comparison vs paper (13 sign comparisons; 18 evidence-linked original claims): **10 SUPPORTS** (VW/EW MAX spreads, FM univariate/full MAX slopes, bivariate size/momentum/reversal/illiquidity/skewness, univariate IVOL FM slope) and **3 CONTRADICTS** (MAX effect after controlling for IVOL; IVOL spread controlling for MAX; IVOL FM slope with MAX). The core MAX anomaly direction agrees; the paper's US claim that MAX reverses the Ang et al. (2006) negative IVOL relation is not observed in A-shares.

## 5. Artifacts / reports / KB / dashboard paths

- Paper study config: `configs/papers/005_maxing_out.yaml`
- Evidence batch: `configs/papers/evidence/bali_cakici_whitelaw_2011.json`
- Generated Spec V2: `configs/research/phase5/005_maxing_out/005_maxing_out__{original_method,cross_market,tradable,robustness}.yaml`
- Paper report (27 sections): `artifacts/papers/reports/bali_cakici_whitelaw_2011/report.{html,md,json}`
- Comparison: `artifacts/papers/comparisons/bali_cakici_whitelaw_2011.json`
- Plan/gaps: `artifacts/papers/plans/bali_cakici_whitelaw_2011/{replication_plan.yaml,data_gap_report.json,capability_gap_report.json,methodology_diff.json}`
- Formula validations: `artifacts/papers/formulas/bali_cakici_whitelaw_2011/{bmw_max_1m,bmw_min_1m,bmw_max_n_multiday}.json`
- Study run/methods/reproduce: `artifacts/papers/studies/005_maxing_out/{study_run.json,methods_cross_market.json,methods_standardized.json,reproduce.json}`
- Provenance: `artifacts/papers/provenance/005_maxing_out__*.json`
- Variant runs: `artifacts/research/phase4_1/paper_005_max_{original,cross_market,tradable,robustness}/`
- KB: `artifacts/papers/knowledge.sqlite` (316 entities / 340 relations); dashboard: `artifacts/papers/dashboard/dashboard.{html,json}` (6 papers, 5 completed studies)
- PDF/registry: `artifacts/papers/files/16e618adfbe316da3653225b1a885584269c6eed94dbe6a3908720f0570d5658.pdf`, `artifacts/papers/registry.sqlite`

## 6. Honest limitations / capability gaps / blockers

- Legal: none — complete author-hosted accepted manuscript obtained publicly; not the published JFE PDF (pagination may differ); `publication_version=working_paper_preprint`; local copy not committed.
- Data/capability gaps (declared, not faked): book-to-market (Compustat) unavailable; FF-Carhart factor returns / 4-factor alphas unavailable; CRSP VW index and T-bill risk-free rate unavailable (IVOL/FM use equal-weight `market_return` proxy without rf); Dimson/Scholes-Williams beta approximated by 1-factor rolling beta; MAX(N) N=2..5 not expressible (capability gap); 10×10 conditional bivariate sorts approximated 5×5; skewness only 252d rolling total skewness; 21-day trailing window approximates calendar-month MAX; A-share universe/period/trading rules differ from US CRSP.
- Study quality gate: WARNING for all variants (non-critical `delisting` FAIL with alignment fraction 0.6443; `reproducibility` INCONCLUSIVE); `formal_alpha_allowed=false`; all results EXPLORATORY; cross-market ≠ original replication; true prospective records = 0; long-only engine cannot implement the short leg (high-MAX underperformance is theoretical only).
- The paper's core MAX direction replicates in sign cross-market, but the long-only low-MAX leg underperforms the EW universe; the "MAX reverses IVOL" US claim is contradicted locally.

## 7. Verdict and added files

**Verdict: blind test SUCCEEDED.** An unseen 5th real paper was selected with legal full text, fully processed through the standard CLI only (import → extract/read/vision → 36 evidence records → 30-field understanding + 12-item crosscheck → formula translation + real-panel validation → feasibility CROSS_MARKET_REPLICATION → 4 Spec V2 variants → full study run 4/4 COMPLETED → comparison 10 SUPPORTS / 3 CONTRADICTS → 27-section report → reproduce all IDENTICAL → KB rebuild + dashboard). Source hash before == after (`cb8268dcf1d4627da6114896108b95bf7b73da271a3a846451f47bb6e15a4c58`, 263 files); `ruff check .` clean. Two failed run attempts were caused by my config mistakes and fixed in config only; the third attempt succeeded without `--force`.

Added files by this session (not committed):
- `configs/papers/005_maxing_out.yaml`
- `configs/papers/evidence/bali_cakici_whitelaw_2011.json`
- `configs/research/phase5/005_maxing_out/005_maxing_out__{original_method,cross_market,tradable,robustness}.yaml`
- `docs/papers/005_maxing_out.md`
- `docs/papers/BLIND_REPLICATION.md`
- artifacts under `/Users/zhiyutian/quantlab/artifacts` (registry, extracted text, evidence, formulas, plans, variants, studies, comparisons, reports, provenance, KB, dashboard, reproduce JSON; see §5)

Worktree note: at final check `git status --short` also shows `M docs/PHASE5_RESULTS.md` and `M docs/PHASE5_REVIEW.md` (mtime 08:51:01, during this session). These edits are **not** from this blind-test session (their diff concerns the four pre-blind studies' reproduce addendum and was made concurrently in the shared worktree); this session did not touch them and left them untouched.
