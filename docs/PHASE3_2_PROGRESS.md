# Phase 3.2 Progress — Low Liquidity & Micro-Cap Alpha Research

**Branch:** `siyu618/phase3-2-low-liquidity` (base `main` @ `4b43dfc`)
**Warehouse:** `/Users/zhiyutian/quantlab/data` (base version `dv_aa0f5ec7e4e8`)
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts`
**Research stage:** **exploratory** — 2016–2025 (incl. 2023–2025) already viewed in
Phase 2/3.1; 2026 is not certified pristine (the warehouse contains 2026 bars and
coverage reports). No holdout claim is made for any already-loaded year.
**Goal:** falsification-first study of the Phase 3.1 Low Liquidity strategy
(+318.73% cumulative 2016–2025, ann +16.01%, Sharpe 0.798, MDD −46.10%).

## Status board

| Milestone | Status | Notes |
|---|---|---|
| Baseline tests (244 passed, 1 skipped) | done | `uv run pytest -q` on clean worktree |
| Data source probes (AKShare / BaoStock / CSIndex) | done (initial) | see `docs/AKSHARE_PROBE.md` Phase 3.2 section |
| Implementation fingerprint + batch cache invalidation | in progress | `experiments/fingerprint.py`, `batch.py`, tests |
| Historical PIT data build (shares, ST, suspension, industry, index bars/constituents) | planned | scripts under `scripts/` |
| Factor library expansion (market cap / price / liquidity / risk) | planned | `factors/library/` |
| Execution models (ADV cap, sqrt impact, conservative open, delay/split) | planned | `portfolio/engine.py`, `portfolio/config.py` |
| Experiment 0 reproduction | planned | frozen Phase 3.1 config |
| Experiments 1–11 + matched random + shadow | planned | `experiments/phase32.py` |
| Chinese HTML report (25 sections) + summary | planned | `report/phase32_html.py` |
| Independent review + fixes | planned | fresh-context read-only review |
| Final docs + skills + push | planned | 10 new docs + 5 updates |

## Key observations so far (probes, 2026-12-26)

- **Sina raw bars already contain `outstanding_share` and `turnover`** per day
  (raw payloads under `data/raw/akshare/stock_bars/`); `turnover_rate_pct` is
  stored in `stock_bars`, `outstanding_share` was dropped from the standardized
  schema. Historical 流通股本 can be extracted from stored raw payloads without
  re-fetching (effective/available = trade date; provider-reported).
- **AKShare `stock_share_change_cninfo`** returns dated share-change records
  (`变动日期`, `公告日期`, `总股本`, `已流通股份`, units 万股) for active
  symbols (~1.8 s/call); delisted symbols return 0 records (gap). Baidu
  `stock_zh_valuation_baidu('总市值')` has sparse (~semi-monthly) historical
  total market cap including delisted names → can imply total shares as an
  explicitly `is_estimated=True` fallback.
- **BaoStock 0.9.40** (free, no key; install with `uv run --with baostock`)
  provides historical daily `isST` and `tradestatus` for SH+SZ (2015–2026),
  historical industry snapshots (`query_stock_industry(date=...)`, CSRC named),
  and historical HS300/CSI500 constituents (`query_hs300_stocks`,
  `query_zz500_stocks`). BJ is unsupported (gap). ~0.8 s/symbol for full daily
  status history.
- **CSIndex** (`ak.index_hist_csindex`) works for CSI 2000 `932000` (daily from
  2016-01-01) as well as 000852/000905 — closes the Phase 1/2 CSI2000 gap.
- **AKShare `stock_industry_clf_hist_sw()`** returns 12,950 SW industry history
  rows (`symbol, start_date, industry_code, update_time`) in one call; names
  come from BaoStock CSRC snapshots.
- **ST**: BaoStock `isST` covers SH+SZ (closes the SH gap for research configs;
  BJ still unknown). | 
- **Free-float shares / historical limit prices / delisting announcement
  dates / SH+BJ dated name changes**: not available from probed legal public
  sources → recorded gaps; `free_float_market_cap` factor marked unavailable.

## Research decisions

- Never modify existing standardized/raw datasets; add new datasets through the
  same store/version/audit mechanism (new data version; old version still
  restorable). Base version recorded for Experiment 0 reproduction.
- All new experiments use new run IDs; Phase 3.2 experiments are labelled
  exploratory; 2026 shadow validation is honest about data exposure.
- No parameter tuning on 2016–2025; all grid cells retained and reported.

## Blockers

- None at start.

## Next steps

1. Finish fingerprint module + tests; commit.
2. Add schemas/providers for new datasets; launch background data pulls
   (cninfo shares, BaoStock status, CSIndex 932000, industry, constituents,
   Sina outstanding_share extraction).
3. Factor library expansion + execution models while pulls run.
