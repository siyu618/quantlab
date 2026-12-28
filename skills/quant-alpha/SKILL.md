---
name: quant-alpha
description: Use when asked to build, select, combine or evaluate multi-factor alpha models (8 combiners, factor screening/governance, ML alpha) in quantlab Phase 3.5.
---

# quant-alpha — Multi-factor Alpha Models & Screening

Deterministic code: `src/quantlab/alpha/*` (`base`, `selection`, `weighting`, `combination`, `ml`, `evaluation`, `prediction`) and `src/quantlab/experiments/phase35_alpha_pipeline.py`.

## Models
- Combiners: `equal_weight`, `equal_rank`, `family_equal_weight`, `historical_ic_weight`, `historical_icir_weight`, `exponential_ic_weight`, `covariance_adjusted`, `orthogonalized`.
- ML: `linear`, `ridge`, `lasso`, `elastic_net`, optional `lightgbm`; labels `return / excess_return / rank` (horizons 5/10/20).
- Factor governance: reliability (RankIC/ICIR/HAC t/BH-FDR), decay, monotonicity, stability/turnover/cost, yearly stability, style/industry exposure, correlation clustering, duplicate/opposite/same-formula window, incremental IC, bias audit.

## Hard rules
- All factor selection, direction, clustering, scaler fit and weights use ONLY the current training window with labels realized before cutoff (`rows[s] + horizon <= cutoff`). A 5d label from T-1 cannot be used at T.
- No full-sample standardization; ML scaler fit on training rows only; no random shuffle across time; no future universe/labels.
- Multi-window same-formula factors are deduplicated / family-capped to prevent implicit over-weight.
- ML is kept only if robustly better than simple equal-weight; otherwise record and do not force.

## Commands
```bash
uv run quantlab factor list --json
uv run quantlab alpha list --json
uv run python scripts/phase35_run_screening.py            # all registered factors + audits; cache weekly matrices
uv run python scripts/phase35_run_matrix_cd.py --groups C,D
uv run quantlab alpha compare --json
uv run quantlab alpha train --model equal_weight --json
uv run quantlab alpha predict --json                      # shadow candidate generation
```
Artifacts: `artifacts/research/phase3_5/factor_screening.json`, `factor_metrics.parquet`, `factor_correlation.parquet`, `factor_bias_audit.json`, `factor_cache/`, `artifacts/experiments/phase3_5/matrix/group_c.json`, `group_d.json`, `walkforward/`.
Docs: `docs/ALPHA_MODEL.md`, `docs/FACTOR_LIBRARY.md`, `docs/FACTOR_RESEARCH.md`, `docs/MULTIFACTOR_RESEARCH.md`, `docs/MACHINE_LEARNING_ALPHA.md`.
