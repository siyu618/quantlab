# Phase 5 Corrections (Phase 6.1)

Branch `phase6-autonomous-alpha-research`; starting data version `dv_2718f96460ed`; artifacts `/Users/zhiyutian/quantlab/artifacts`. All evidence below comes from real warehouse artifacts and executed tests; no threshold was relaxed to turn a FAIL into PASS.

## 1. P0 — Delisting data-quality alignment FAIL (0.6443)

### Exact metric definition (code)
`BiasAuditEngine.audit_universe()` (`src/quantlab/validation/bias_audit.py`) computes:

> `delisted_alignment_within_30d_fraction = (# delisted SH/SZ symbols with official delist_date >= audit start_date (2016-01-01) whose last valid bar inside audit window [start, end] is within 30 calendar days of delist_date) / (# delisted SH/SZ symbols with official delist_date >= audit start_date)`

It is an **audit alignment ratio**, not data coverage. The denominator condition is `delist_date >= start_date` only and **does not exclude delistings after the audit window end (2025-12-31)**.

### Diagnosis (`scripts/phase6_delisting_audit.py` → `artifacts/research/phase6/delisting_audit.json` / `.md`)

| Item | Observed |
|---|---:|
| Delisted SH/SZ with delist_date >= 2016-01-01 (denominator) | 253 |
| Last valid bar within 30 calendar days | 163 |
| Raw alignment (exact Phase 5 value) | **163/253 = 0.6442687747** |
| Denominator restricted to delist_date <= 2025-12-31 | 226 |
| Aligned restricted to window | 162 |
| Restricted alignment | **162/226 = 0.7168141593** |
| Non-calendar bar rows excluded by engine hygiene (2021-06-27) | 7 |

Per-stock classification (details: `per_symbol` in JSON):

| Classification | Count | Bars in window | Settlement gross CNY across 3 real runs |
|---|---:|---:|---:|
| ALIGNED | 162 | 224,142 | 4,743,362.76 |
| INSTITUTIONAL_RULE_DIFFERENCE | 62 | 110,618 | 158,157.00 |
| AUDIT_RULE_ERROR | 27 | 53,763 | 0.00 |
| UNCERTAIN | 2 | 3,571 | 18,392.00 |
| REAL_DATA_ERROR | **0** | 0 | 0.00 |

Classification evidence:
- **AUDIT_RULE_ERROR (27)**: official `delist_date` is in 2026, after audit window end 2025-12-31. They enter the denominator because of `delist_date >= 2016-01-01` while their last bar is censored at 2025-12-31 → artificial 191–348 day "misalignment". This is an audit-rule error, not data error.
- **INSTITUTIONAL_RULE_DIFFERENCE (62)**: `trading_status_history` suspension intervals cover the full gap between last valid bar and official delist date (e.g., 600485: last bar 2020-04-20, suspension 2020-04-21..2021-06-01, delist 2021-06-01; 600680 392 days; 600677 323 days; 300495 135 days; most gaps 31–81 days = long suspension / delisting process). Official removal date legitimately differs from last trading date.
- **UNCERTAIN (2)**: 601258 (last bar 2023-05-24, delist 2023-06-30, gap 37d) and 603963 (last bar 2025-02-07, delist 2025-03-21, gap 42d) have no suspension record in the available incomplete suspension/baostock history; likely missing suspension record or delisting consolidation — cannot be determined from available sources.
- **REAL_DATA_ERROR (0)**: no unexplained missing pre-delist bar was found once non-calendar/after-delist hygiene is applied (the 7 non-calendar 2021-06-27 rows are already excluded by the engine loader and documented as data hygiene notes).
- **Code reuse / exchange migration**: none of the 253 delisted codes appear in the current `stock_list` snapshot; no exchange migration or code-reuse case found. Name-change records exist for some names but do not change delist alignment.
- **Delisting settlement mechanism**: engine settles delisted holdings on/after delist_date at last available close × (1 − haircut) and removes the position (not frozen forever). `delisted_policy=settle_last_close`, haircut 0 baseline; `frozen_last_close` remains available but is not used.

### Real holdings/trades/return impact and haircut scenarios (from real backtest artifacts)

| Run | Settlement events | Gross proceeds CNY | Baseline realized P&L CNY | Baseline final NAV | Delisted-symbol trade rows | Delisted-symbol position rows |
|---|---:|---:|---:|---:|---:|---:|
| `p31_rev20_frozen_valid_observations` | 145 | 404,333.12 | −238,212.17 | 21,064.82 | 2,803 | 14,777 |
| `p33_exp0_A` | 26 | 1,384,607.00 | −150,320.68 | 4,187,282.89 | 1,951 | 9,768 |
| `p33_exp0_B` (pre-remediation min float cap) | 145 | 3,130,971.64 | −1,524,220.94 | 727,007.37 | 3,704 | 24,105 |

Haircut sensitivity (post-hoc: proceeds scaled by (1−h), delta treated as cash difference from settlement date onward, no reinvestment feedback):

| Run | haircut 0 | haircut 50% (Δ proceeds / final NAV) | haircut 80% (Δ / final NAV) | haircut 100% (Δ / final NAV) |
|---|---|---|---|---|
| `p31_rev20_frozen_valid_observations` | 404,333.12 / 21,064.82 | 202,166.56 / −181,101.74 | 80,866.62 / −302,401.68 | 0 / −383,268.30 |
| `p33_exp0_A` | 1,384,607.00 / 4,187,282.89 | 692,303.50 / 3,494,979.39 | 276,921.40 / 3,079,597.29 | 0 / 2,802,675.89 |
| `p33_exp0_B` | 3,130,971.64 / 727,007.37 | 1,565,485.82 / −838,478.45 | 626,194.33 / −1,777,769.94 | 0 / −2,403,964.27 |

Return impact on initial 1M capital: p31 −20%/−32%/−40% for 50/80/100%; p33_A −69%/−111%/−138%; p33_B −157%/−250%/−313%. This shows delisting settlement assumptions materially matter for micro-cap/low-liquidity strategies and must be disclosed with scenario ranges. All scenario results retained under `artifacts/research/phase6/`; no single recovery rate is claimed as truth.

### Recommendation (implemented as diagnostic; threshold not relaxed)
1. Fix audit-window denominator to require `delist_date <= end_date` (would report 162/226 = 0.7168, still WARNING under the existing 0.9/0.7 thresholds — not PASS).
2. Separately count suspension/delisting-process cases as institutional differences and missing-suspension cases as uncertain; keep `REAL_DATA_ERROR` visible.
3. Keep raw 0.6443 visible for comparability with Phase 5; never let settlement policy upgrade the raw data-quality FAIL.
4. Always report haircut 0/50/80/100% sensitivity for delisting-exposed strategies.

## 2. P1 — Effective universe unification (Phase 5 F8)

Implemented in `src/quantlab/engine/executor.py`, `compiler.py`, `engine/report.py`:
- Every universe (base and each experiment variant) exposes `_universe_diagnostics`: `universe_signature`, `reference_universe`, `universe_filters`, `universe_size_per_date`, `universe_size_summary`, `eligible_symbols_hash` (sorted date:symbol pairs), `exclusion_reasons` (independent stock-day counts; overlapping reasons disclosed), `external_fixed_reference_declared=false`.
- Experiment records include effective `universe`, `universe_signature`, `reference_universe`; `experiments.json` rows include signature/size summary/hash/exclusion reasons.
- **Rank IC / quantile analytics / attribution / exposure**: computed per distinct effective universe; base result remains top-level (backward compatible), variant results under `analytics.by_universe[signature]`; cache keys include universe set hash (`:universes:<hash>`) so variant and base caches cannot collide.
- **Matched random benchmarks**: computed per effective universe (`by_universe` for variant universes), with per-period universe metadata; match matrices resolve variant transforms.
- **Theoretical EW benchmark**: computed per effective universe (`by_universe` for variants); base remains top-level; benchmark cache keys include universe set hash.
- **Backtest / portfolio**: already used experiment effective spec; now records universe metadata.
- **Robustness / parameter variations**: overrides go through effective spec and inherit the same universe metadata.
- **Report**: `universe` section carries base signature/size/hash/exclusion reasons plus `variant_universes` and `experiment_universes`; experiment design rows carry universe signature/reference.

Consistency tests: `tests/unit/test_phase6_platform.py::test_effective_universe_consistency_and_qg_summary` runs one synthetic paired comparison with base 60-symbol universe vs `boards=["main"]` (50-symbol) variant; verifies distinct signatures, non-empty size/hash/exclusions, IC `mean_names` differs across universes (60 vs 50), attribution/exposure by_universe, matched-random `by_universe`, and report variant metadata. No study A–F uses mixed universes (all share one base universe); the fix is verified by synthetic test and does not change historical Phase 5 numbers.

## 3. P1 — Quality Gate summary propagation

`src/quantlab/agent/quality_gate.py` now returns at top level and inside `summary`: `critical_failures`, `noncritical_failures`, `inconclusive_checks`, `warnings`, `formal_alpha_allowed`, `exploratory_allowed`, `overall_status`, plus legacy `failed_checks`/`warning_checks`. Executor `run_summary["quality_gate_summary"]` includes the same fields. Test `test_quality_gate_summary_propagation` covers simultaneous critical FAIL, noncritical FAIL, critical INCONCLUSIVE and WARNING; no underlying issue is hidden by a single overall status.

## 4. P1 — Real independent recompute (no-cache, isolated output dir)

Implemented `src/quantlab/validation/independent_recompute.py` + `scripts/phase6_independent_recompute.py`. It creates an isolated artifacts root per study, symlinks only the read-only float remediation overlay, compiles a fresh plan with an empty lineage, runs `execute_plan(force=True)`, and compares against baseline artifacts:
- feature matrices and transform matrices (array equality/tolerance),
- signal JSON artifacts,
- experiment selections/fills/fees proxies (`config_hash`, `signal_override_id`, `spot_count`, `trade_count`, rejected orders/reasons, cost components, turnover, NAV, risk metrics, active_plus/yearly),
- analytics/benchmarks/truncation JSON artifacts,
- report payload.

Reading cached lineage is explicitly NOT independent recompute (`cache_verification` is separate and not counted).

### Results (real studies)

Filled after execution on the updated warehouse (post-2016-2025 window unchanged; current-dv override disclosed if baseline dv snapshot was not recorded before the Phase 6 incremental update): see `artifacts/research/phase6/independent_recompute/independent_recompute_summary.json`.

| Study | Classification | Features | Signals | Experiments (selections/fills/fees/NAV/risk) | Analytics/benchmarks | Report payload new-metadata |
|---|---|---|---|---|---|---|
| `research_003_low_volatility` | **NUMERICALLY_EQUIVALENT** | 3/3 equal (exact) | equal | 24/24 equal | 33/33 equal (tolerance 1e-6 abs / 1e-5 rel) | differs only by additive universe metadata keys |
| `research_006_reversal_momentum` | **NUMERICALLY_EQUIVALENT** | 7/7 equal (exact) | equal | 18/18 equal | 27/27 equal (tolerance 1e-6 abs / 1e-5 rel) | differs only by additive universe metadata keys |

Evidence: `artifacts/research/phase6/independent_recompute/independent_recompute_summary.json`; isolated artifacts under `artifacts/research/phase6/independent_recompute/<id>/artifacts_root/`. Baseline vs recompute elapsed: 003 327.9s vs 346.5s; 006 216.6s vs 229.2s. Features and transforms are byte-identical arrays; signals identical; all experiment NAV/cost/trade/rejection/risk series equal; analytics/benchmarks equal within 1e-6/1e-5 tolerance (tiny floating differences ≤ few e-8 in yearly RankIC; additive universe metadata keys ignored explicitly; none of the original numeric fields changed). The recompute ran with `data_version_overridden_to_current=true` from `dv_2718f96460ed` to snapshot version `dv_210793c18e4f` (partial Phase 6 update snapshot) because the old dv manifest had not been recorded in `data_versions` before the update; historical 2016–2025 results remained identical, empirically confirming the incremental update did not change the historical study window.

Note on data version: before starting the Phase 6.0 incremental update, `dv_2718f96460ed` had never been explicitly recorded in `data_versions` (Phase 5 read-only); as the update appends 2026-12-24..28 bars, `compute_data_version` changes. All 2016–2025 window bars are unchanged; if the recompute uses the current warehouse version it sets `data_version_overridden_to_current=true` and records both versions; exact agreement of all compared artifacts verifies that the update did not alter historical study results.

## 5. Historical study regression

Full baseline test suite before changes: 410 passed, 1 skipped; after fixes see final test section in `docs/PHASE6_RESULTS.md`. Existing Phase 4/5 studies/artifacts are preserved untouched; no historical artifact was overwritten.
