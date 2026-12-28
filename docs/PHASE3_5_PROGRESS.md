# Phase 3.5 Progress — Multi-Factor Alpha Model, Risk Model & Portfolio Optimization

**Branch**: `siyu618/phase3-5-multifactor`
**Base commit**: `af6c9a4` (Phase 3.3 final)
**Data version**: `dv_2718f96460ed` (warehouse `/Users/zhiyutian/quantlab/data`, never modified in place)
**Research stage**: **EXPLORATORY** — 2016–2025 has been viewed repeatedly in Phases 2/3/3.1/3.2/3.3 and 2026 bars are already loaded; no interval is a pristine holdout.
**Started**: 2026-12-28

## Status table

| # | Workstream | Status | Notes |
|---|---|---|---|
| 0 | Read docs/code/tests; baseline pytest (325 passed, 1 skipped) + ruff clean | DONE | Baseline verified 2026-12-28 |
| 1 | P0 survivorship bias remediation (Tencent delisted float shares) | IN_PROGRESS | Fetching 253 delisted SH/SZ Tencent bars |
| 2 | BiasAuditEngine + CLI audit commands | PENDING | |
| 3 | Revalidate 9 strategies pre/post remediation | PENDING | |
| 4 | Factor screening/governance (64 registered factors) | PENDING | |
| 5 | Alpha models x8 + ML alpha | PENDING | |
| 6 | Risk model | PENDING | |
| 7 | Portfolio optimization x8 | PENDING | |
| 8 | Walk-forward (rolling/expanding/purged/embargo/nested) | PENDING | |
| 9 | Experiment matrix A–E | PENDING | |
| 10 | Attribution | PENDING | |
| 11 | Robustness & stress | PENDING | |
| 12 | Shadow forward validation (true prospective) | PENDING | |
| 13 | Model Registry | PENDING | |
| 14 | CLI + Skills | PENDING | |
| 15 | Chinese HTML report (30 sections) + browser inspection | PENDING | |
| 16 | Tests + independent review + docs + final 20 answers | PENDING | |

## Environment / runtime notes

- `uv sync` baseline; installing scipy/scikit-learn (required) and probing optional cvxpy/lightgbm.
- All Phase 3.5 outputs live under `artifacts/experiments/phase3_5/`, `artifacts/research/phase3_5/`, `artifacts/models/`.
- Remediation overlay is written under `artifacts/research/phase3_5/remediation/` and never overwrites raw/standardized warehouse files; data version stays `dv_2718f96460ed` with documented overlay id `rem_phase35_v1`.

## Failures / gaps log

- (none yet)

## Next

1. Complete Tencent fetch; validate estimated float shares on normal stocks (masking test).
2. Build remediation overlay + scenario analysis.

## Checkpoint 1 (2026-12-28 ~10:35 CST)

- P0 Tencent fetch: 253/253 delisted SH/SZ symbols fetched (0 failed/empty); overlay built
  (437,723 rows, 253/253 estimated, high confidence 251, medium 1, low 1; quality tier all `estimated`, never official).
- Core modules implemented: `data/remediation.py`, `validation/bias_audit.py`, `risk/*`, `optimization/*`,
  `alpha/*`, `models/registry.py`, `validation/purged_split.py`, `validation/walk_forward.py`.
- Engine hooks added: float-share remediation overlay; `optimized_weights` target-weight panel strategy.
- Existing tests still pass; ruff clean.
- Validation Tencent fetch for masking test running (~215 symbols cached).
