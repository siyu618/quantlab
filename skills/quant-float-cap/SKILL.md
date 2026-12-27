---
name: quant-float-cap
description: Use when running, reviewing or interpreting the Phase 3.3 float-market-cap strategy validation — P0 historical float-share data audit (Sina outstanding_share semantics/units, cninfo/Tencent cross-checks, PIT delay/perturbation, delisted-symbol coverage gap), exp0 exact reproduction, B-vs-C divergence attribution, float-ratio research, IPO/listing-age buckets, unlock event study, per-symbol attribution, yearly/2024 extreme period/stress, ST/delisting/risk filters, execution/cost/capacity realism, frequency/buffer grids, neutralisation/Fama-MacBeth, style-matched random controls, multi-factor preliminary combinations, write-once shadow ledger, and the independent reference recalculation script.
---

# quant-float-cap — Phase 3.3 float market cap validation

Deterministic Python/CLI computes every number; the agent runs resumable
background jobs, checks evidence independently, and never invents data,
coverage or statistics. **All 2016–2025 results are exploratory** (already
viewed in Phase 2/3/3.1/3.2; 2026 bars loaded; no pristine holdout). Read
`AGENTS.md`, `CLAUDE.md`, `docs/PHASE3_3_DESIGN.md`,
`docs/RESEARCH_DISCIPLINE.md` and `docs/FLOAT_SHARES_DATA_AUDIT.md` first.

## Key facts to never get wrong

- **P0 delisted-symbol gap**: 2016+ delisted SH/SZ symbols (253) have bars and
  Baidu-implied total shares but zero float shares (daily Sina and cninfo). The
  smallest-float-cap strategy C can never hold them (0 delisted holdings);
  total-cap B held 167 and lost −1.51M; on the common float-covered universe B
  (+1194.8%) beats C (+756.6%). Always state this caveat before interpreting
  +756.57%. Lower bound: 281/511 rebalances had ≥1 invisible delisted name with
  total_cap ≤ C's 30th float_cap (mean 1.96/period).
- `outstanding_share` = historical A-share **circulating shares** (shares, raw
  万股 ×10,000), effective-date series, NOT total and NOT free-float.
  `turnover_rate_pct` is derived from the same series → not independent.
- PIT: `available_date = max(effective_date, announcement_date)`; Sina dates
  are effective dates (often before announcement). Delay 1/5/20 trading days:
  C 758.5% / 683.4% / 502.5%. Future perturbation + truncated-engine checks pass.
- `log(float_market_cap) = log(market_cap) + log(float_ratio)` is an identity;
  never put all three in one regression and interpret coefficients.
- Exp3 age buckets enforce `listing_days >= 10` (limit model skips checks
  below 10 days; first run produced a non-credible +655,431,296% 0–250 result,
  fixed to +53.0%).
- No true prospective predictions exist yet: warehouse latest bar 2026-12-23,
  generation 2026-12-26 is after the 2026-12-24 target open.
- Exp12 matched random (1,900 runs): C (+756.6%) beats 100/100 seeds in all 19
  variant×method groups (empirical p min 0.0099), but **float_cap-matched
  variants fail raw-level SMD balance** (mean max |SMD| 2.89 nearest / 3.33
  bucket20 / 0.73 bucket100), nearest matching is deterministic for some
  variants (1 unique outcome), multi-variable bucket100 falls back heavily,
  and `full_market` uniform random includes delisted names C cannot hold (P0).
  Balanced total-cap/industry/liquidity/age matched variants average
  +80%~+215%. Never claim all style exposures were ruled out.
- Exp11 corrected Fama-MacBeth: once per day over 2,430 dates (earlier code
  repeated each daily regression 10×/day, inflating HAC t by ~√10). 5d Rank IC
  raw −0.0184 (t −2.70); total_cap +0.0084 (t 2.69); full controls +0.0070
  (t 4.11); FM rank slope −0.0035 (t −2.88) → +0.0023 (t 3.30).
- Exp7 M/N quality filter uses 4,835 verified/reliable symbols (AND thresholds
  for cninfo; verified 4,835 / unknown 730): cumulative +754.2%.

## Files

- Plan/config: `configs/experiments/phase3_3.yaml` (frozen 2026-12-26).
- Audit: `src/quantlab/experiments/float_shares_audit.py`,
  `float_cap_pit.py`, `scripts/run_phase3_3_audit.py`.
- Research: `float_cap_research.py`, `phase33.py` (orchestrator),
  `phase33_groups.py` (exp1–exp14), `phase33_shadow.py`.
- Factors: `factors/library/float_structure.py` (`float_ratio`,
  `restricted_ratio`, `share_change_60d`), `factors/share_pit.py`.
- Report: `src/quantlab/report/phase33_html.py` (30+ sections + summary.md).
- Independent verification: `scripts/verify_phase33_reference.py`
  (no quantlab core imports; 511 rebalances, exact Top30/fills/NAV).
- Docs: `docs/PHASE3_3_RESULTS.md`, `PHASE3_3_REVIEW.md`,
  `FLOAT_MARKET_CAP_RESEARCH.md`, `FLOAT_SHARES_DATA_AUDIT.md`,
  `FLOAT_RATIO_RESEARCH.md`, `IPO_AGE_RESEARCH.md`, `UNLOCK_EVENT_RESEARCH.md`,
  `FLOAT_CAP_EXECUTION_REALISM.md`, `FLOAT_CAP_ATTRIBUTION.md`,
  `MULTIFACTOR_PRELIMINARY.md`.

## Workflow

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab phase33 status [--json]
uv run quantlab phase33 run --groups exp0,audit
uv run quantlab phase33 run --groups exp12 --shards 3 --shard 0 [--background]
uv run quantlab phase33 resume
uv run quantlab phase33 report
uv run python scripts/verify_phase33_reference.py
```

- Implementation fingerprint changes when code (not docs) changes; commit code
  edits before long runs. Do not leave untracked non-doc files while jobs run.
- Long experiments are resumable/sharded; check `jobs/*/status.json` and logs
  under `artifacts/experiments/phase3_3/logs/`.
- Every result is exploratory; keep all cells including losses; no parameter
  tuning on 2016–2025 returns; fixed-slippage/impact/capacity outputs are
  model-conditional stress tests, not real capacity or execution.
