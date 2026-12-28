# Unified Bias Audit Engine (Phase 3.5)

Module: `src/quantlab/validation/bias_audit.py`; CLI `quantlab audit universe|factor|strategy|all`.

## Bias types (always reported)
`survivorship`, `look_ahead`, `missing_data`, `selection`, `delisting`, `corporate_action`, `universe_construction`, `execution`, `data_snooping`, `multiple_testing`.

## Levels & gate
- `PASS` / `WARNING` / `FAIL` / `INCONCLUSIVE`; overall = worst check.
- Critical biases: survivorship, look_ahead, missing_data, universe_construction. Any `FAIL` sets `eligible_for_formal_alpha=False` and `barred_reasons`; such factors/strategies may still be explored but are explicitly flagged `severely_biased` and must not enter formal candidate Alpha.
- Future events (delisting, long suspension, future returns) are used **only** for ex-post missingness diagnosis; they never enter selection.

## Per-factor checks
1. **Coverage**: overall, daily mean/p05/min, yearly, exchange, board, delisted-vs-active bar-days, ST-true vs non-ST days, ST-unknown fraction, bottom/top 20% market-cap quintile coverage, average finite names.
2. **Survivorship**: delisted 2016+ vs active coverage; future-delist missingness association.
3. **Look-ahead**: truncation/prefix invariance test — recompute the factor on bars/reference truncated at a mid-window cutoff and compare to the full panel; any value/presence mismatch is `FAIL`.
4. **Corporate action**: definition metadata check for adjusted vs raw price usage; raw price-level/intraday factors flagged `WARNING`.
5. **Selection**: cross-sectional dispersion/breadth and missingness vs future returns (diagnostic).
6. **Multiple testing**: Rank IC 5d HAC t/p and BH-FDR q across the registered library (`audit_all`), PASS/WARNING; never proves tradable Alpha.
7. **Data snooping**: `WARNING` (exploratory, 2015–2025 viewed, 2026 loaded).
8. **Execution**: factor trailing-only; execution timing/rules enforced by engine (strategy audit inspects config).
9. **Delisting**: coverage/align.
10. **Universe construction**: availability + eligible coverage + delisted inclusion.

## Universe checks
Symbols active/delisted, delisted bar rows, float-share coverage pre/post overlay, quality tier counts, missing symbols list; bar coverage daily/yearly/exchange/board; industry coverage; ST tri-state unknown; reference timing violations (`available_date < effective_date`); corporate action coverage; delisting alignment; limit-status date coverage; research-stage note.

## Strategy checks
Inherits factor audits + universe audit; checks delisted settlement policy (`frozen_last_close` FAIL), execution config (zero slippage, board lots off, limit enforcement off, T+1 off, open_full fill → WARNING), universe mode/ST coverage, factor look-ahead/selection/corporate action.

## Artifacts
- `artifacts/research/phase3_5/factor_screening.json` (embedded per-factor audit levels) and `factor_bias_audit.json` (full audit).
- `artifacts/research/phase3_5/audit/bias_audit_all.json` via `quantlab audit all`.
- Tests: `tests/unit/test_phase35.py` (helpers/levels/FDR + integration through screening artifacts).
