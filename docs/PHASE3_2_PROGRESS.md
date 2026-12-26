# Phase 3.2 Progress — Low Liquidity & Micro-Cap Alpha Research

**Branch:** `siyu618/phase3-2-low-liquidity` (base `main` @ `4b43dfc`)
**Warehouse:** `/Users/zhiyutian/quantlab/data` (base version `dv_aa0f5ec7e4e8`; Phase 3.2 adds
new PIT datasets → new data version)
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts`
**Research stage:** **exploratory** — 2016–2025 (incl. 2023–2025) already viewed in
Phase 2/3.1; 2026 is not certified pristine (the warehouse contains 2026 bars and
coverage reports). No holdout claim is made for any already-loaded year.
**Goal:** falsification-first study of the Phase 3.1 Low Liquidity strategy
(+318.73% cumulative 2016–2025, ann +16.01%, Sharpe 0.798, MDD −46.10%).

## Status board

| Milestone | Status | Notes |
|---|---|---|
| Baseline tests (244 passed, 1 skipped) | done | preserved |
| Data source probes (AKShare / BaoStock / CSIndex) | done | see `docs/AKSHARE_PROBE.md` Phase 3.2 section |
| Implementation fingerprint + batch cache invalidation + shard guard | done | `experiments/fingerprint.py`, `batch.py`, tests |
| Historical PIT data build | done | share_capital 5,584 cninfo + 258 Baidu-estimated; float_shares_daily 5,572 symbols; industry/index/name done; BaoStock status 3,930 covered symbols / 1,912 failed (IP blacklist → UNKNOWN, gap recorded); data version `dv_2718f96460ed` |
| Factor library expansion (61 factors total; new market cap / price / liquidity / risk) | done | `factors/library/market_cap.py`, `risk_liquidity.py`, tests |
| Execution models (ADV cap, sqrt impact, conservative open, delay/split, buffer/minhold/turnover) | done | `portfolio/engine.py`, `config.py`, tests |
| Experiment 0–7 orchestrator | done | `experiments/phase32.py`, `low_liquidity_research.py` (bug fixed: eligibility ordinal bisect) |
| Experiment 8–11 (capacity, grid, matched random, governance/shadow) | done (code) | `phase32.py`, `experiments/shadow.py`, new tests |
| Chinese HTML report (25 sections + appendix) + independent summary | done (code, smoke-tested) | `report/phase32_html.py`; needs real artifacts + Chrome inspection |
| CLI (`quantlab phase32 run/status/resume/summarize/report/shadow`) | done | `cli.py` |
| Real-data experiments 0–11 | pending | run after status build completes |
| Independent review + P0/P1 fixes | pending | fresh-context read-only review |
| Final docs + skills + push | pending | 10 new docs + 5 updates |

## Completed milestones (2026-12-26)

1. **Data build reliability fix**: macOS `requests` ignores env-proxy removal and
   reads the system proxy via `urllib`; workers stalled in TLS handshakes with no
   timeout. Added `_configure_direct_http()` (`trust_env=False`, explicit timeouts,
   empty proxies) and a `SIGALRM` hard timeout per call; `_run_pool` now streams
   results (incremental checkpointing).
2. **share-capital**: 5879 processed, 5552 ok, 327 empty (delisted, no cninfo
   records), 0 failed. **share-estimates**: 258 symbols with cninfo gaps in the
   research window, 87,904 Baidu-implied estimated rows (`is_estimated=true`);
   accuracy vs cninfo on 40 active symbols: median abs error 0.0, p90 0.0002,
   98.7% within 10%, 99.05% within 25%.
3. **Fingerprint**: unified implementation fingerprint (engine/strategy/factor/
   execution/data/dependency + git dirty code-only) recorded in batch records,
   cache invalidation on implementation change, shard mixing guard.
4. **Research layer**: fixed `LLResearchPanel.eligibility` bug (bisected date
   calendar with ordinal ints → TypeError); double-sort theoretical groups now
   include avg names/priced names/mean period return.
5. **Experiments**: exp8 capacity sweep (13 capitals × 4 scenarios), exp9 full
   positions×frequencies grid (63) + percentile/buffer/min-hold/turnover,
   exp10 matched-random (7 variants × 100 seeds, shardable + fingerprint-checked
   summary), exp11 governance + shadow portfolio (write-once PIT predictions,
   universe snapshots, validation NAV/error report).
6. **Report**: 26-section Chinese HTML (25 required sections + 20 answers
   appendix) with hero scenario table, deterministic Plotly figures, and
   independent Markdown summary; graceful "尚未运行" for missing artifacts.

## Key observations (probes, 2026-12-26)

- **Sina raw bars already contain `outstanding_share` and `turnover`** per day;
  float shares extracted from stored raw payloads (no re-fetch) → 11.5M rows.
- **AKShare `stock_share_change_cninfo`** returns dated share-change records
  (`变动日期`, `公告日期`, `总股本`, `已流通股份`, 万股) for active symbols;
  delisted symbols return 0 records → Baidu `stock_zh_valuation_baidu('总市值')`
  implied total shares (sparse, semi-monthly) flagged `is_estimated=true`.
- **BaoStock 0.9.40** provides historical daily `isST`/`tradestatus` (SH+SZ),
  historical industry snapshots, and HS300/CSI500 constituents; BJ unsupported.
- **CSIndex** `ak.index_hist_csindex` closes CSI 2000 `932000` daily bars gap.
- **ST**: BaoStock closes SH+SZ gap; BJ remains unknown.
- **Free-float shares / historical limit prices / delisting announcement dates**:
  not available from probed legal public sources → recorded gaps;
  `free_float_market_cap` factor marked unavailable (returns empty panel).

## Research decisions

- Never modify existing standardized/raw datasets; new datasets via the same
  store/version/audit mechanism (new data version; base version restorable).
- All new experiments use new run IDs; Phase 3.2 experiments are exploratory.
- No parameter tuning on 2016–2025; all grid cells retained and reported.
- Matched random variables use PIT information only; full-market random reported
  separately from style-matched random.
- Shadow predictions are write-once (identical regeneration idempotent; differing
  payload raises); historical replay explicitly labelled, not OOS evidence.

## Blockers

- None. BaoStock status build ~5 min remaining; then run exp0–11 on final data
  version.

## Next steps

1. Finish status build; verify DB coverage; commit checkpoint.
2. Run exp0 reproduction on real data (must match 318.73%/16.01%/0.798/−46.10%
   and Phase 3.1 artifact within 1e-9).
3. Run exp1–exp9 sequentially in background; run exp10 in 4 shards then summarize;
   run exp11 (shadow replay + validation); generate report.
4. Inspect report in headless Chrome; write docs; independent review; fix P0/P1;
   rerun affected experiments; final answers; push branch.

## Session 2 checkpoint (2026-12-26 evening)

| Milestone | Status | Notes |
|---|---|---|
| Exp10 matched-random 4 shards | done | 700/700 tasks ok; `summarize --group exp10` → `exp10_matched_random.json` (7 variants × 100 seeds) |
| Exp0–2,4–11 artifacts on data version `dv_2718f96460ed` | done | produced under implementation fingerprint `9cde6780eca359d2` |
| Exp3 neutralisation | replay needed | first run was slow (~0.25 s/date × ~2,430 dates); stopped and will rerun after optimising `_ols_fit`/`_huber_resid` to normal equations (numerically equivalent, fallback to lstsq) |
| Alt Exp3 factor `amount_mean_20` | pending | config `exp3.alt_factor` was unused; add complementary neutralisation for the strategy's actual factor |
| Independent review | in progress | fresh-context read-only reviewer dispatched; self-review also found ADV-cap missing-ADV rejection channel (previously noted in `EXECUTION_REALISM.md` §2.2) |
| P0/P1 fix: ADV20 cap missing-ADV rejection | pending | fix `_liquidity_cap_qty`/ADV20 computation so suspended-history names are capped by zero-filled trailing 20-day average amount instead of rejecting 520 sell orders; rerun exp7/exp8 (and full re-fingerprint rerun) |
| Report / docs / final answers | pending | after final artifact rerun |

Key findings so far (from artifacts under fingerprint `9cde6780eca359d2`):
- Exp0 reproduces Phase 3.1 exactly (abs diff 0.0 on all metrics vs artifact; legacy partitions unchanged).
- Exp1: A low-amount +318.73%; C small float cap +756.6%; B small total cap −27.3% (145 delisting settlements; 30% of selected rows use Baidu-implied `is_estimated` shares); E lowest price −81.1%; F lowest turnover +132.3%; G top Amihud −29.6%; H low vol −35.9%; J EW universe +55.8%; K/L/M indices ≈ −2%/−28%/−0.2%.
- Exp2 S1: within every market-cap quintile, lowest-amount quintile has the highest gross return (23.2%/16.7%/10.9%/9.8%/5.2%) — low-amount spread survives cap controls in gross group returns; within every amount quintile, smaller cap is better.
- Exp4: 983 distinct symbols; top1/5/10/20/50/100 contribute 4.6%/14.7%/24.3%/40.6%/75.1%/105.2% of total P&L; exclusion rerun top1..50 → +311%/+291%/+257%/+272%/+187% (fixed P&L: +304%/+272%/+241%/+189%/+80%).
- Exp6: held positions had Bao ST 26.1% of days, ST-unknown (legacy) 75.9% of days; 89 held symbols eventually delisted; delisting haircut 25/50/75/100% → cumulative +240%/+174%/+118%/+73%.
- Exp7: fixed-slippage breakeven ≈ 81 bps/side; M2 10/20/50/100 bps → +280%/+209%/+66%/−41%. M3 ADV cap results are contaminated by the missing-ADV rejection channel (to be fixed).
- Exp8: capacity results inherit the same M3 channel (to be fixed).
- Exp9: pos30 weekly +318.7%; monthly +300.6%; quarterly +498.5% (single sample, not a selection); pos50 weekly +347.5%; pos100 weekly +275.1%; buffer 1.5×/2×/3× improve Sharpe slightly with lower turnover; min-hold and turnover caps hurt returns.
- Exp10: low liquidity beats 100/100 seeds in all 7 style-matched variants (empirical p = 0.0099 for cumulative return; liquidity-matched mean +57% cumulative vs +318.7%).
- Exp11: no pristine holdout; shadow ledger 2,431 predictions (2,430 historical_replay + 1 prospective_snapshot), 504/510 signal dates identical to the engine.

### Additional findings / plan (same session)

- Shadow ledger write-once currently compares full payload including
  implementation fingerprint: after any code fix, regenerating historical
  predictions raises `ShadowImmutabilityError` even when symbols/factor values
  are identical. Fix: write-once on prediction *content* (signal_date,
  target_date, symbols, factor_values, eligible_universe_sha256, data_version,
  params, mode); provenance differences (fingerprint/git commit) are recorded
  as `identical_content` and the historical provenance is preserved.
- Exp3 was pre-registered with `factor: amihud_20` but `alt_factor:
  amount_mean_20` was never used. The strategy's original factor is
  `amount_mean_20` (low amount). Plan: make `amount_mean_20` the primary Exp 3
  factor (strategy `single_factor_bottom`) and run `amihud_20` as the
  complementary robustness factor (`exp3_alt`, `single_factor_top`), reporting
  both. This changes the config hash → all batch groups rerun under the final
  fingerprint.
- Drafted `docs/MICRO_CAP_RESEARCH.md` and `docs/LOW_LIQUIDITY_RESEARCH.md`
  (Exp 3/7/8 sections pending the final rerun).

## Session 2 finalization (2026-12-26, 18:00)

- Independent fresh-context review completed; findings and fixes recorded in
  `docs/PHASE3_2_REVIEW.md` (P0: shared factor-date cache ignored override
  panels; P1: exp3 pre-window signal residuals, exp10 stale/partial shard
  summary, research-panel PIT boundary mismatch, ADV20 missing-ADV rejection,
  shadow write-once provenance; P2 fixes/documented).
- Code fixes committed (`e8e5a38`, `a09e854`, `6898eaf`); exp3 config now uses
  `amount_mean_20` primary (bottom-30) + `amihud_20` alt (`exp3_alt/`).
- Full test suite passes; ruff clean.
- Pre-fix artifacts archived under `artifacts/experiments/phase3_2_pre_fix_9cde6780`,
  `artifacts/backtests_pre_fix_9cde6780`, `artifacts/research/phase3_2/shadow_pre_fix_9cde6780`.
- Full regeneration launched (`/tmp/rerun_p32.sh`): exp0 done (exact match,
  fingerprint `00971235acd51cdf`); wave 2 running (exp3 + exp10 4 shards);
  then exp1/2/4/5/6/7/8/9; then summarize exp10, exp11 (fresh shadow ledger),
  report.
- Remaining: inspect report in Chrome, write PHASE3_2_RESULTS.md and update
  LOW_LIQUIDITY_RESEARCH/MICRO_CAP/EXECUTION_REALISM/STRATEGY_CAPACITY/
  FORWARD_VALIDATION/PERFORMANCE, final full tests + commit + push.

## Session 2 completion (2026-12-26)

- Final implementation fingerprint: see `run_meta.json`
  (`implementation_fingerprint`, `git_clean_fingerprint`).
- All experiments exp0–exp11 were regenerated from scratch under the final
  fingerprint after archiving session-1 artifacts
  (`artifacts/experiments/phase3_2_pre_fix_9cde6780/`,
  `artifacts/backtests_pre_fix_9cde6780/`,
  `artifacts/research/phase3_2/shadow_pre_fix_9cde6780/`).
- Experiment 3 now runs both primary `amount_mean_20` and complementary
  `amihud_20` neutralisation (IC/FM/VIF/groups/extremes + 12 engine runs);
  primary results: raw rank IC −0.0572 (HAC t −10.27), cap-neutral −0.0531
  (t −10.19), full-control OLS-level +0.0179 vs rank-OLS −0.0185 (Huber
  insignificant); neutralised long-only residual portfolios lose money except
  cap-neutral (+26.4% vs raw +318.7%).
- Shadow ledger regenerated with engine-aligned PIT eligibility; known
  boundary mismatch dates now match (consistency check in
  `exp11_governance.json`); write-once protects prediction content.
- Final verification: ruff clean, full pytest suite pass, report regenerated
  from artifacts and inspected with headless Chrome, docs updated, branch
  pushed.


## Final coordinator verification (2026-12-26)

- Final implementation fingerprint `00971235acd51cdf`, data version
  `dv_2718f96460ed`. All experiment jobs (exp1_benchmarks, exp2_engine,
  exp3_engine/alt, exp4_exclusions, exp6_controls, exp7_execution,
  exp8_capacity, exp9_grid, exp10 4 shards) are under the final fingerprint
  after detached reruns; exp0/exp5/exp11/exp10 summary and report were also
  regenerated.
- Filled all remaining result placeholders (exp7 M3-M6 tables, exp8 capacity,
  exp11 governance/shadow, Q11 answer) from final artifacts; refreshed
  `EXECUTION_REALISM.md`, `STRATEGY_CAPACITY.md` and
  `LOW_LIQUIDITY_RESEARCH.md` to the post-fix ADV20 results.
- `uv run pytest -o addopts="" -q` -> **308 passed, 1 skipped**;
  `uv run ruff check .` -> All checks passed.
- Final report: `artifacts/experiments/phase3_2/report.html` (26 sections) +
  `summary.md` + `answers.json`.
