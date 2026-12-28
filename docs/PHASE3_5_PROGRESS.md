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

## Checkpoint 2 (2026-12-28 ~09:55 CST)

- Revalidation completed: pre/post table in `artifacts/experiments/phase3_5/revalidation/revalidation.json`.
  Key: min_float_cap 756.57% -> 115.93% (delisted selections 0 -> 1342 rows / 142 symbols, settlement P&L -1,854,397 CNY);
  low_amount 318.73% identical pre/post; min_total_cap -27.30% identical; low_turnover/vol/reversal/momentum/random/EW identical.
- Masking validation completed (272 normal stocks, 471k obs): median MAPE 0.174%, P95 2.94%, P99 12.06%,
  rank corr median 0.9995, Top30 overlap 98.69%, tail20% P95 2.59%; SH/SZ tail samples added.
- Group A/B matrix completed: A1 CSI500 6.90%, A2 CSI1000 -21.66%, A3 EW gross +4.00%, A4 EW tradable -0.75%,
  A5 random -68.16%, A6 style-matched random +109.27%; B1 post +115.93%, B2 -27.30%, B3 +318.73%, B4 -35.89%, B5 moderate reversal -47.15%.
- Factor screening pass 1 (64 factors, weekly 2016-2025 + IC/decay/turnover/style/corr) completed; bias audit pass running.
- CLI apps added (audit/alpha/risk/model/walkforward/phase35/shadow); 22 new synthetic tests in tests/unit/test_phase35.py passing.
- Skills (7 new + updated existing), design docs (10) and survivorship doc written; report generator implemented.
- Pending: factor audit completion -> Group C/D -> Group E -> robustness/stress -> attribution -> shadow -> registry seed -> results/review docs -> full tests + report browser inspection.

## Final status (2026-12-28 ~10:25 CST)

| # | Workstream | Status | Evidence |
|---|---|---|---|
| 0 | Baseline docs/code/tests + baseline pytest (325 passed, 1 skipped) + ruff clean | DONE | baseline verified |
| 1 | P0 remediation (Tencent 253/253 delisted + masking validation + overlay) | DONE | 437,723 rows estimated; masking 272 symbols/471,293 obs, median MAPE 0.17%, P95 2.94%, P99 12.06%, rank corr 0.9995, Top30 98.7% |
| 2 | BiasAuditEngine + CLI audit | DONE | 10 bias types; 64 factors audited: 4 FAIL (free_float, turnover_20/60, zero_volume_ratio_20), 60 WARNING; `docs/BIAS_AUDIT_ENGINE.md` |
| 3 | Revalidate 9 strategies pre/post remediation | DONE | min_float_cap 756.57% -> 115.93%; low_amount 318.73% unchanged; others unchanged; `docs/SURVIVORSHIP_BIAS_REMEDIATION.md` |
| 4 | Factor screening/governance (64 registered, 58 valid screening) | DONE | `artifacts/research/phase3_5/factor_screening.json`; 10 same-formula multi-window groups; 0 pairs >=0.90/-0.90 after corr recompute |
| 5 | 8 alpha combiners + ML 5 algorithms (walk-forward, deterministic tie-break fixed) | DONE | matrix/group_c.json, group_d.json (C1 -15.71%, C5 +30.49%, C6 +19.53%, D2 +20.32%, D5 +5.03%) |
| 6 | Risk model (lightweight style) + attribution | DONE | `docs/RISK_MODEL.md`; attribution 9 models reconciliation additivity_error ~0; initial-day gap documented |
| 7 | Portfolio optimization 8 methods + constraints/fallback/frozen | DONE | group_e.json; E3 +3.03%, E6 -3.48% (risk parity optimal 333/333), E7 fallback 4/333 explicit |
| 8 | Walk-forward rolling/purged/embargo/nested + stitched continuous backtest | DONE | 13 rolling windows per C/D model; purge + 5-day embargo; continuous engine NAV; monthly/quarterly robustness fixed (calendar clip) |
| 9 | Formal matrix A-E | DONE | group_a..e.json (31 matrix runs) |
| 10 | Robustness & stress (38 variants) | DONE | robustness.json + stress.json; B1 float delay 0/1/5/20d = 115.93/122.82/91.79/48.51% |
| 11 | Attribution | DONE | attribution.json (B1/C1/C3/C4/D2/E1/E4/E7/E8) |
| 12 | Shadow forward validation 8 candidates (write-once; true prospective 0) | DONE | 8 backfilled_post_target predictions, 8 pending validation; `artifacts/research/phase3_5/shadow/report.md` |
| 13 | Model Registry (40 records: 31 experimental, 1 rejected, 8 shadow) | DONE | `artifacts/models/`; no auto-promotion; checksum/schema verified |
| 14 | CLI + Skills (audit/alpha/risk/portfolio/model/walkforward/shadow/phase35 + 7 new skills) | DONE | `quantlab --help`; skills dirs |
| 15 | Chinese 30-section HTML report + headless Chrome inspection | DONE | `artifacts/experiments/phase3_5/report.html` (8.4MB, byte-identical regeneration), inspected screenshots |
| 16 | Tests (355 collected = 326 baseline incl. 1 skipped + 29 new) + independent review + final docs | DONE | tests/unit/test_phase35.py 29 tests; independent fresh-context review completed; P0-1 + P1-1..P1-4 fixed; artifacts rerun; docs/PHASE3_5_REVIEW.md written |

### Key observed pitfalls/fixes
- `share_capital` duplicate `available_date` tie-break was nondeterministic under truncation; fixed deterministic (official > latest effective > larger shares); affected 7 share-reference factors; screening/audit/cache updated.
- `BatchContext` did not apply `float_share_delay_days`; fixed so PIT delay robustness actually delays share reference.
- Optimizer `max_positions` preselection closure bug fixed (shape mismatch); risk parity preselects top max_positions active; E6 now 333/333 optimal.
- E optimizer initially accumulated delisted/frozen targets; fixed to drop delisted holdings from live prior holdings and bound prior holdings; E target weights now bounded.
- `TradingCalendar.rebalance_execution_dates` monthly branch could pick month-start before window start; clipped to start/end; monthly robustness fixed (+37.53%).
- Attribution initial base changed from first-day NAV to initial capital; initial-day gap disclosed.
- Shadow 2026 exposure alignment by column name fixed (cached sectors 17 vs new 18); all 8 candidates generated.

## Review-fix rerun log (2026-12-28 ~10:20–10:30 UTC)

- Independent fresh-context read-only review identified 1 P0 + 4 P1 + 10 P2 issues; all fixed.
- P0-1 risk factor parameterization: market = cross-sectional EW mean; styles+industry relative (reference 0, unknown dummy); risk cache recomputed (market mean 0.00166/wk std 0.0331, industry ref S, 19 dummies incl unknown, missing symbol-days 23.7% overall).
- P1-1 Ledoit-Wolf constant-correlation rho_hat corrected (outer-matrix formula; direct-reference test); P1-2 industry docs corrected to 49 quarterly snapshots from 2015-01-30; P1-3 attribution reconciliation fields added (B1 unattributed first-week/tail −23.0%, initial-day −19.6%, total gap −42.6%); P1-4 flawed forced-no-sell NAV overlay replaced by per-sell delayed-exit price-impact diagnostic.
- Reran after fixes: Group E all 8 methods (E3 +5.77%, E4 −8.90% MDD −51.27%, E6 +2.96%, E7 332 optimal/1 explicit fallback max_portfolio_vol), attribution 9 models, shadow ledger 8 candidates (pre-fix ledger archived under shadow_pre_review_fix; pre-fix registry under models_pre_review_v1), robustness/stress, registry re-seeded (40 records), docs/report regenerated; report bytes identical regeneration.

**Branch URL**: https://github.com/siyu618/quantlab/tree/siyu618/phase3-5-multifactor
**Tests**: 354 passed, 1 skipped (355 collected = 326 baseline + 29 new); ruff clean.
**Report**: `artifacts/experiments/phase3_5/report.html` (8.4MB, 30 sections, deterministic).
