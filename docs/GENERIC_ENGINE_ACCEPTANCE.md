# Generic Engine Acceptance — Studies 003–006 & Blind Test

**Stage**: all 2016–2025 and 2019-07..2025-12 studies are **EXPLORATORY** (history viewed in Phases
2–3.5); true prospective records = 0. Data version `dv_2718f96460ed`. Nothing here is investment advice.

## Generic acceptance criteria

- New research within existing operators needs **only** a Research Spec V2 YAML/JSON — no Python
  module, no per-study script, no source edit; no `research_id` dispatch.
- All 003–006 specs under `configs/research/v2/` are executed by the same compiled plan/executor
  (`quantlab research validate → register → run → report`), artifacts under
  `artifacts/research/phase4_1/<id>/`.
- Each study pre-registers question/hypothesis/null/rationale, primary tests, parameter ranges and
  budget (`max_experiments` 60 default, ≤32 used), periods (full 2016-01-01..2025-12-31 and aligned
  2019-07-08..2025-12-31), benchmarks (theoretical EW, CSI500 price index, random Top30 seed 0,
  deterministic nearest match, randomized matched sampling seeds 0/1), statistics (Rank IC/ICIR/HAC,
  quantile analysis, BH-FDR multiple testing, bootstrap, permutation test), attribution, look-ahead
  truncation test, quality gate and structured acceptance/rejection criteria. All variants retained.

## Results summary (observed artifacts; details in docs/research/003..006.md)

| Study | Plan hash | Experiments | Metric acceptance | Key observed result (full; aligned) | Elapsed / peak RSS |
|---|---|---|---:|---|---|
| 003 Low Volatility | `4d9f9122b5462472` | 24 | ACCEPTED | 20d cap+industry neutral RankIC −0.0594 (HAC t −9.56); aligned −0.0591 (t −7.31). Raw 20d low-vol portfolio −35.9% full (worse than EW), 60/120d neutral portfolios positive (e.g. 120d cap-neutral +86.3% full / +86.2% aligned). Residual low-vol predictability exists statistically; long-only 20d not independently profitable. | 224.037s / 9876 MB |
| 004 Price-Volume Corr | `4e16cb76f70aed06` | 18 | REJECTED | Pre-registered direction (high corr → high return) REJECTED: 20d corr RankIC −0.0307 (HAC t −9.42); aligned −0.0253 (t −6.66). Descending (high-corr) portfolio −95.8% full / −75.4% aligned; stronger losses with costs; corr_60 less negative. Direction was pre-registered and not flipped post hoc. | 175.124s / 10163 MB |
| 005 Amihud Illiquidity | `44701983d3b63c6a` | 32 | ACCEPTED | Raw 20d Amihud (high illiquidity) RankIC +0.0355 (t 4.82); but joint (cap+amount+industry neutral) residual RankIC −0.0288 (t −8.65), i.e. residual sign opposite to illiquidity premium; raw Amihud portfolio −29.6% full; simple low-amount baseline +318.7% full / +235.0% aligned dominates most variants; aligned amihud_120_joint +106.1% (still below low-amount). | 258.001s / 10709 MB |
| 006 Reversal + Momentum | `4b09b3232a1f30ed` | 18 | NOT_MET | rev_5 RankIC +0.0411 (t 7.29) and style-neutral rank combo +0.0286 (t 6.15) pass, but momentum leg mom_12_1 aligned t −1.38 fails pre-registered criterion; extreme reversal portfolios catastrophic (rev_5 −99.2% full, −96.7% aligned; combos −34% to −49% full, aligned −18% to +5%); consistent with prior extreme-reversal failure. | 216.603s / 9963 MB |

Quality gate for all four: WARNING (0 FAIL; warnings selection/data_snooping/overfitting/pit_availability/
benchmark_validity/capacity/missing_data; formal_alpha_allowed=false, exploratory_allowed=true).
Daily/NAV/best details, IC tables, quantile groups, matched-random diagnostics and commands are in
`docs/research/003_low_volatility.md`, `004_price_volume_corr.md`, `005_amihud.md`,
`006_reversal_momentum.md` and `artifacts/research/phase4_1/summary.json`.

## Candidate capability limitations found while writing 003–006

- No Python-free way to reference a previously-defined feature by name inside another feature expression
  (composite expressions must inline the components; transformations can reference named features).
- Generic ML/alpha operators (`ridge`, `lightgbm`, `ic_weight`, `icir_weight`, linear/lasso/elasticnet)
  remain unavailable/unwired, so Research 002's multi-factor ML leg is not expressible (honest gap;
  single-factor leg migrated exactly).
- Portfolio weighting is equal-weight only; minimum-variance/risk-parity/mean-variance/cost-aware
  optimizers, industry constraints, inverse-volatility weighting are unavailable in generic execution.
- All results are historical simulation on viewed history; no true prospective validation.

## Independent blind test

**Round 2 (final)**: brand-new question `blind_test_r2_overnight_intraday` (overnight vs intraday return spread) run by an independent-context reviewer agent using only Spec V2 + standard CLI against frozen source hash `18bc9e77...` (unchanged before/after). Result: COMPLETED, 20 experiments, proposal hypothesis REJECTED honestly (tug_20_style RankIC HAC t +9.12 full / +7.15 aligned vs required <= -2), full-period benchmark cross-validation PASS (1.14pp), fixed report verified (non-null benchmarks, no false failed/MISSING rows), reproduce IDENTICAL, quality gate WARNING 0 FAIL, artifact verify 1,494/1,494 ok, memory item 25 without spurious relation. Details in `docs/research/blind_test_report.md`. Round-1 report archived as superseded after review fixes (`docs/research/blind_test_report_round1_superseded.md`).
