---
name: quant-low-liquidity
description: Use when running, reviewing or interpreting the Phase 3.2 low-liquidity & micro-cap alpha research — falsification experiments exp0–exp11 (exact reproduction, size/liquidity decomposition, double sorts, PIT neutralisation & Fama-MacBeth, return attribution/concentration, yearly/rolling/events, ST/delisting/suspension controls, execution realism & slippage stress, capital capacity, holdings/frequency grid, matched random benchmarks, governance & shadow portfolio), historical share-capital/market-cap/ST/industry PIT data, implementation fingerprints and experiment cache invalidation.
---

# quant-low-liquidity — Phase 3.2 low-liquidity & micro-cap research

Deterministic Python/CLI computes every number; the agent plans, runs resumable
background jobs, interprets honestly and never invents data, coverage or
statistics. **All 2016–2025 results are exploratory** (the period has been
viewed in Phase 2/3/3.1; 2026 bars are loaded in the warehouse; no pristine
holdout claim). Read `AGENTS.md`, `CLAUDE.md`, `docs/PHASE3_2_DESIGN.md`,
`docs/RESEARCH_DISCIPLINE.md` first.

## Key files

- Config / pre-registered plan: `configs/experiments/phase3_2.yaml` (frozen
  Phase 3.1 base config, experiment definitions, hypotheses in exp11).
- Data: `scripts/build_phase32_reference_data.py`; providers
  `providers/akshare_provider.py`, `providers/baostock_provider.py`; portal
  readers in `data/portal.py`; schemas `schemas.py`; gaps `gaps.py`.
- Data version: `dv_2718f96460ed` (extends legacy `dv_aa0f5ec7e4e8`, 17,408
  base partitions unchanged); datasets `share_capital` (cninfo official +
  Baidu-implied `is_estimated=true`), `float_shares_daily` (Sina
  `outstanding_share`), `trading_status_history` (BaoStock `isST`/`tradestatus`),
  `industry_csrc`, `industry_sw`, `name_changes`, `index_bars`,
  `index_constituents`.
- Factors: `factors/library/market_cap.py`, `factors/library/risk_liquidity.py`
  (22 new factors; 61 total; `free_float_market_cap` unavailable).
- Execution & selection: `portfolio/engine.py` (ADV20 participation cap, sqrt
  impact stress, conservative open, delay/split schedules, buffer/min-hold/
  turnover controls, ST source per symbol, risk filters), `portfolio/selection.py`
  (`double_sort`, `matched_random`), `portfolio/config.py`.
- Fingerprint / cache: `experiments/fingerprint.py`, `experiments/batch.py`
  (implementation fingerprint, automatic invalidation, shard mixing guard).
- Research layer: `experiments/low_liquidity_research.py` (PIT panel,
  execution-aware forward returns, per-date neutralisation OLS/rank-OLS/Huber
  IRLS, HAC + block bootstrap IC, Fama-MacBeth, VIF, double-sort theory groups).
- Orchestrator: `experiments/phase32.py` (exp0–exp11).
- Shadow: `experiments/shadow.py` (write-once PIT predictions, validation).
- Report: `report/phase32_html.py` → `artifacts/experiments/phase3_2/report.html`
  + `summary.md` + `answers.json` (25 sections + 20-question appendix, Chinese,
  deterministic Plotly).

## Commands

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts

uv run quantlab phase32 status [--json]
uv run quantlab phase32 run --config configs/experiments/phase3_2.yaml [--groups exp0,...,report] [--force] [--background]
uv run quantlab phase32 resume [--groups ...] [--background]
uv run quantlab phase32 run --groups exp10 --shards 4 --shard 0 [--background]   # shards 0..3
uv run quantlab phase32 summarize --group exp10
uv run quantlab phase32 report [--output PATH] [--json]
uv run quantlab phase32 shadow generate (--latest | --date YYYY-MM-DD | --start A --end B) [--mode historical_replay|prospective_snapshot]
uv run quantlab phase32 shadow validate [--start A --end B]
uv run quantlab phase32 shadow status [--json]
```

Long jobs must be detached/resumable (`--background` or `nohup ... &`); poll
`phase32 status` and `artifacts/experiments/phase3_2/logs/*.log`. Use `--force`
after any config/code change that alters hashes; old results are archived under
`artifacts/experiments/phase3_2_pre_fix*/` for before/after comparison.

## Data rules (binding)

1. **PIT only**: share counts join on `available_date <= signal_date`
   (`available_date = max(effective_date, announcement_date)` when known); no
   future backfill; estimated Baidu-implied total shares are flagged
   `is_estimated=true` and never presented as official; official cninfo wins.
2. **Free-float shares are unavailable** → `free_float_market_cap` is
   registered unavailable and returns an empty panel. Never substitute float
   shares for free-float shares.
3. **Industry** is a CSRC quarterly snapshot as-of (forward carry, no backward
   fill); **ST** legacy = SZ name-change only, BaoStock = per-symbol SH+SZ
   `isST` (1,912 symbols failed due to provider IP blacklist → UNKNOWN, never
   FALSE); **suspensions** use BaoStock `tradestatus=0` intervals and missing
   bars; **delisting** uses `delist_date` only on/after that date; **limit
   prices** use the theoretical model (no historical pools).
4. **Index constituents** are not fully PIT (possible current-membership
   backfill; CSI2000 current only) → never used for selection or benchmark
   construction; only index price bars are used as benchmarks.
5. **No opening-auction volume, calibrated market impact, delisting
   announcement dates, shell/reorganization labels** → recorded gaps.

## Experiment interpretation rules (binding)

1. Exp0 must reproduce Phase 3.1 exactly (abs diff 0 vs artifact within 1e-9);
   never hard-code 318.73% — always read measured metrics.
2. Every experiment is exploratory; report losses/negatives and full grids
   (no best-only tables, no tuning on 2016–2025).
3. Fixed slippage, ADV20 participation, sqrt impact, conservative open,
   delay/split and capacity results are **model-conditional scenario
   analyses**, not real execution/capacity estimates.
4. ADV20 participation cap uses trailing 20-trading-day average amount known
   before the open; missing/suspended days count as zero turnover in the
   average (never reject an order just because the prior window had a
   suspension). Rejection requires no valid amount at all in the window.
5. Matched random: PIT variables only, deterministic seed keyed by
   `(seed, signal_date)`; empirical p-value `(1+#{random>=strategy})/(N+1)`;
   keep full-market random (Phase 3.1) separate from style-matched random.
6. Implementation fingerprint must match across all records of a group / all
   exp10 shards (`summarize_exp10` refuses mixed fingerprints or data versions);
   docs-only edits never invalidate.
7. Shadow ledger is write-once on prediction **content**; provenance
   (fingerprint/commit) changes are recorded as `identical_content` without
   overwriting historical files. Historical replay is NOT out-of-sample.
8. Report and summary must be regenerated from saved artifacts only and be
   byte-identical; inspect the HTML with headless Chrome before delivering.

## Acceptance checklist

- `uv run ruff check .` clean; `uv run pytest -q` all pass (244 baseline tests
  preserved + Phase 3.2 suites).
- `exp0_reproduction.json`: all match flags true, exact artifact match.
- `phase32 status`: exp0–exp11 done, exp10 700/700, report generated.
- `exp11_governance.json`: research_stage=exploratory, no pristine holdout
  claim, shadow ledger counts + consistency ratio.
- Docs updated: `PHASE3_2_RESULTS.md`, `PHASE3_2_REVIEW.md`,
  `LOW_LIQUIDITY_RESEARCH.md`, `MICRO_CAP_RESEARCH.md`, `MARKET_CAP_DATA.md`,
  `EXECUTION_REALISM.md`, `STRATEGY_CAPACITY.md`, `FORWARD_VALIDATION.md`,
  plus README/AGENTS/CLAUDE/DATA_COVERAGE/PERFORMANCE.
