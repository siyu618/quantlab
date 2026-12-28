# Phase 3.5 Corrections (Benchmark Anomaly P0)

Old artifacts under `artifacts/experiments/phase3_5/` and docs `docs/PHASE3_5_RESULTS.md` are **preserved unchanged**. The correction is a new experiment version under `artifacts/experiments/phase3_5_benchmark_v2/` with reproducible artifacts, tests and before/after comparison (`before_after.json`).

## Before vs After

| Item | Old (preserved) | Corrected / Rerun | Status |
|---|---:|---:|---|
| A3 "EW universe gross" cum / vol / avg cash / avg positions | +4.00% / 0.63% / 97.69% / 98.7 | same definition rerun: +4.00% / 0.63% / 97.69% / 98.7; **audit FAIL** | mislabelled: cash-constrained tradable EW at 1M, not theoretical EW |
| A4 "EW tradable" cum / vol / avg cash / avg positions | −0.75% / 0.57% / 97.94% / 87.8 | same (reproduced): −0.75% / 0.57% / 97.94% / 87.8; **audit FAIL** | tradable small-capital EW (lots), not a market benchmark |
| Theoretical gross EW (fractional, zero costs/lots) | not reported as benchmark row | **+55.85% / 24.64% vol** (engine `benchmark_ew_nav`); independent implementation **+56.93% / 24.47%**; cross-validation PASS | replacement benchmark |
| CSI300 / CSI500 / CSI1000 price indices | A1/A2 only (CSI500/CSI1000) | CSI300 +24.27% / CSI500 −1.97% / CSI1000 −28.33% / CSI2000 −0.24% (first-day open entry matching engine, includes first-day return; price index excludes dividends) | added; labelled price index |
| Random Top30 / style-matched random / cash | A5 −68.16% / A6 +109.27% | rerun new version: A5 −68.16% / A6 +109.21% / cash 0% | new version artifacts `p35v2_*` |

Legacy A3/A4 reproduction matches old metrics to rounding; the numerical results were **not** an engine bug — they were the correct output of an inappropriate benchmark definition at 1M capital with 100-share lots. The correction reclassifies them, adds the true theoretical EW benchmark and an independent cross-validation, and adds benchmark audit gates.

## Affected conclusions

1. **Flagged & corrected (new version)**: any statement using A3 +4.00% / vol 0.63% or A4 −0.75% / vol 0.57% as an "equal-weight market benchmark" or as evidence that equal-weight A-share investing earns ~0%. Use theoretical gross EW (+55.85% cum, 24.64% vol over 2016–2025) and sub-period values from `benchmark_ew_nav` instead.
2. **Unaffected**: Phase 3.5 model active return / tracking error / IR vs EW in rows C/D/E used daily `benchmark_ew_nav` (fractional gross EW), not the A3/A4 strategy rows. Those numbers were recomputed and their `benchmark_ew_nav`-based comparison remains valid.
3. **Flagged label across phases**: `equal_weight_universe` strategy rows in Phase 3.1/3.2/3.3/3.5 (same `equal_weight_all` + 1M + lots definition, e.g. −0.75% 2016–2025) must be labelled "tradable small-capital EW (100-share lots, 1M)" and never used as a market benchmark. Phase 3.1's research-layer gross EW annualized 4.71% / Sharpe 0.311 matches the theoretical EW; do not confuse the two.
4. **Report/benchmark section**: requires regeneration in Phase 4 reports with the corrected benchmark system; `docs/PHASE3_5_RESULTS.md` remains as historical record and points here.

## Regression tests & rerun

- Tests: `tests/unit/test_phase4_benchmark.py` — theoretical EW independent vs engine cross-validation (synthetic fixture), cash-ratio / low-vol / weight-gap / definition-consistency audit FAIL for small-capital equal_weight_all, theoretical EW PASS, date alignment and return convention checks.
- Reruns: `python -m quantlab.agent.phase35_corrections` via `quantlab benchmark audit --scope phase35 --json`; checkpointed capital sweep 10万/30万/100万/500万/1000万/1亿/10亿 (elapsed 230s total, real data `dv_2718f96460ed`).
- Artifacts: `benchmark_correction_v2.json`, `before_after.json`, `audit_A3.json`, `audit_A4.json`, `benchmark_theoretical_ew.parquet`, `benchmark_csi{300,500,1000,2000}.parquet`, `benchmark_cash.parquet`, `p35v2_*_daily.parquet`, `capital_sweep/`.
