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
