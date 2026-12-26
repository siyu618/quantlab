# Phase 3.3 Progress — Float Market Cap Strategy Validation

**Status:** implementation complete; experiments in progress (exp0/audit/exp1/exp2 done; exp3–exp14 running).
**Branch:** `siyu618/phase3-3-float-cap` (base `44857db`; commits `eb84a36`, `e07a429`, `9366e9b`, `689fb86`+).
**Data:** `/Users/zhiyutian/quantlab/data`, `dv_2718f96460ed`; artifacts
`/Users/zhiyutian/quantlab/artifacts`.

## Milestones

| # | Milestone | State | Notes |
|---|---|---|---|
| 0 | Read docs/code/tests, baseline `pytest` | done | 309 passed incl. new tests; ruff clean |
| 1 | Freeze plan: design doc + progress + config | done | `docs/PHASE3_3_DESIGN.md`, `configs/experiments/phase3_3.yaml` |
| 2 | P0 float-share audit & PIT checks | done (v1) / rerun after delisted-gap edit | exp0 + audit artifacts exist; audit rerun pending |
| 3 | Experiment 0 exact reproduction | done | A/B/C exact vs Phase 3.2 (diff ≤1e-9); `reference_exact_match=true` |
| 4 | Experiments 1–13 | running | exp1/exp2 v1 done; exp1 rerun with delisted-gap block; exp3–13 in progress |
| 5 | Shadow / prospective (exp14) | running | candidate portfolios, generated_at provenance |
| 6 | Chinese HTML report + summary | pending | 30 sections + 22 questions; update narrative for delisted gap |
| 7 | Independent review + reference recalculation (≥100 rebalance dates) | pending | fresh-context reviewer |
| 8 | Docs, skills, push & `git ls-remote` verify | pending | — |

## Key empirical findings so far (all exploratory)

1. **Exact reproduction**: exp0 reproduces Phase 3.2: A +318.73%, B −27.30%,
   C +756.57% with zero difference on all metrics (`artifacts/experiments/phase3_3/exp0_reproduction.json`).
2. **Sina `outstanding_share` semantics**: historical A-share circulating share
   count in shares (raw 万股 ×10,000), effective-date series; not total, not
   free-float. Validated vs cninfo effective-date (1% within rate ~85%? full
   universe 84.8%, sample see audit) and Tencent turnover-implied float
   (92.7% within 1%, median abs rel error 0.11%, 328k obs, 162 symbols).
3. **P0 CRITICAL — delisted-symbol coverage gap**: all 253 SH/SZ symbols that
   delisted on/after 2016-01-01 have bars (437,906 rows) and Baidu-implied
   total shares, but **zero rows in `float_shares_daily` and zero cninfo float
   shares**. Therefore `float_market_cap` / `float_ratio` are identically
   missing for them: C can never select them (0 selected rows), while B selects
   170 such symbols (4,608 rows) and A also holds them. B's total P&L −272,993
   CNY splits into non-delisted +1,240,0xx vs delisted −1,513,0xx (delisting
   settlements −1.524M). C has 0 delisting settlements. This is a structural
   survivorship asymmetry of the smallest-float-cap universe, not an
   intentional exclusion.
   - Lower bound: on 300/511 C rebalances at least one invisible delisted name
     had total_cap ≤ C's 30th-smallest selected float_cap (mean 2.57 names/date,
     max 27); since float_cap ≤ total_cap it would necessarily have ranked in
     the top 30 if float shares existed.
   - Same-universe B/A/C runs and detailed pnl split are produced by
     `exp1_delisted_gap.json` (in progress).
   - Repair path: live Tencent probe returns daily bars + turnover for delisted
     names (sh600656 60 bars 2015-03-31..2016-05-11; sz000033 30 bars to
     2017-07-06). Not bulk-merged in Phase 3.3 (warehouse frozen; coverage
     partial); recorded as gap and Phase 3.5 repair item.
4. **PIT timing**: Sina share-change date equals cninfo effective_date (68.5%
   exact, median diff 0d) and is ~3 days earlier than announcement_date;
   delay sensitivity runs (0/1/5/20 trading days) stored in `audit.json`.
   Full vs truncated (2020-12-31) engine runs: trades identical; signals
   identical up to the last fillable signal date (truncated run correctly omits
   the cutoff-day signal, which fills outside the window).
5. **B vs C**: Jaccard B–C ~0.026; B median listing age 1,393 td vs C 494 td;
   C median float ratio 0.295; B ~30% selected rows use estimated total shares
   and 30% later delist; C 0% later delist by construction (gap above).
6. **Float ratio / exp2**: float_ratio rank IC 5d 0.0092 (HAC t 3.08), 20d
   0.0139; coverage ~95.4% mean (lower because delisted names missing).
7. **exp3 shard 0-3**: 60 tasks; results will be summarized after clean rerun.
8. **exp11 fix**: Fama-MacBeth regressors now masked by `ok5` (forward-return
   availability); earlier run crashed with shape mismatch; fix committed.

## Known blockers / gaps

- Eastmoney endpoints rate-limited; Tencent live fetch partially failed
  (163/436 cached) due to throttling; Tencent coverage partial.
- Historical free-float shares unavailable (Phase 3.2 gap).
- Historical float shares for delisted symbols unavailable in warehouse (P0
  finding above); approximate lower-bound and same-universe diagnostics used.
- No pristine holdout; all 2016–2025 work is exploratory.
- No true prospective predictions possible yet (warehouse latest bar
  2026-12-23; generation 2026-12-26 after 2026-12-24 open).

## Next actions

1. Finish exp3–exp14 clean-fingerprint runs; verify all artifacts.
2. Run audit group again (delisted_coverage_gap + fixed truncation comparison).
3. Update report narrative/sections for delisted gap; generate report + summary;
   inspect with headless Chrome.
4. Write all Phase 3.3 docs (RESULTS, REVIEW, FLOAT_MARKET_CAP_RESEARCH,
   FLOAT_SHARES_DATA_AUDIT, FLOAT_RATIO_RESEARCH, IPO_AGE_RESEARCH,
   UNLOCK_EVENT_RESEARCH, FLOAT_CAP_EXECUTION_REALISM, FLOAT_CAP_ATTRIBUTION,
   MULTIFACTOR_PRELIMINARY) + README/AGENTS/CLAUDE/DATA_COVERAGE/PERFORMANCE/
   FORWARD_VALIDATION/skills.
5. Independent fresh-context review + independent reference recalculation on
   ≥100 rebalance dates; fix P0/P1 and rerun affected experiments.
6. Full tests + ruff; commit; push branch; verify with `git ls-remote`.
