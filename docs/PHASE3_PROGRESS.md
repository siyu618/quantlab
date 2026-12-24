# Phase 3 Progress — Factor Research Platform

**Branch:** `siyu618/phase3-factor-research` (base `main` @ `1dfc923`)
**Warehouse:** `/Users/zhiyutian/quantlab/data`, data version `dv_aa0f5ec7e4e8`
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts`
**Baseline tests:** 135 passed, 1 skipped (live AKShare), ruff clean.

## Done

- [x] Phase 3 repo/docs/code/tests baseline read.
- [x] Baseline `uv run pytest -q` (135 passed, 1 skipped).

## In progress

- [ ] Factor registry v2 / FactorDefinition / 30+ factor library / two window modes.
- [ ] Factor preprocessor, FactorStore cache, forward returns (3 samples).
- [ ] Research analytics: IC/RankIC, quantile, extreme, decay, stability,
      correlation, turnover, diagnostics, robustness, attribution.
- [ ] Research engine, experiments, CLI, HTML reports (factor report + overview).
- [ ] Real-data experiments 1–7.
- [ ] Phase 2 independent correctness review + reference implementation.
- [ ] Independent review, docs, skills, final delivery.

## Blockers

- None. Historical industry classification / free-float market cap are not in the
  warehouse (AKShare snapshot only); neutralisation by industry / market cap will
  be explicitly reported as unavailable — never backfilled from current data.

## Next

Implement `factors/base.py`, `factors/library/*`, registry v2, window modes.
