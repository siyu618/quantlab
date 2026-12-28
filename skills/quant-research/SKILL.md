---
name: quant-research
description: Use when the user asks to research a factor hypothesis, compare factors, evaluate a factor library, investigate why a factor's IC and portfolio returns disagree, or check whether a similar experiment was already run in quantlab — the unified Phase 3 factor research entry point (planning, deterministic execution, validation, interpretation, research memory).
---
> **Phase 3.5:** for the unified bias audit (`quantlab audit ...`), multi-factor alpha/ML models, lightweight risk model, portfolio optimization, walk-forward, local model registry and shadow forward validation, use the new skills `quant-bias-audit`, `quant-alpha`, `quant-risk`, `quant-portfolio`, `quant-model`, `quant-walkforward`, `quant-shadow` and see `docs/PHASE3_5_*.md`.


> **Phase 3.2:** for the low-liquidity & micro-cap factorial study (PIT share
> capital/market cap/ST/industry data, double sorts, PIT neutralisation &
> Fama-MacBeth, execution realism, capital capacity, matched-random benchmarks,
> shadow portfolio), use the `quant-low-liquidity` skill and
> `uv run quantlab phase32 ...` (config `configs/experiments/phase3_2.yaml`,
> artifacts `artifacts/experiments/phase3_2/`, docs `docs/PHASE3_2_*.md`,
> `docs/LOW_LIQUIDITY_RESEARCH.md`, `docs/MICRO_CAP_RESEARCH.md`,
> `docs/MARKET_CAP_DATA.md`).


# quant-research — unified factor research entry point

> **Phase 3.1:** for selection-strategy benchmarks, Monte Carlo random-selection
> distributions, rank–return curves, negative-alpha risk filters, position/
> frequency/capital sensitivity grids, cost attribution, market-regime analysis
> and research-vs-engine gap reconciliation, use the `quant-experiment` skill and
> `quantlab experiment ...` commands (config `configs/experiments/phase3_1.yaml`,
> artifacts `artifacts/experiments/phase3_1/`, docs `docs/PHASE3_1_*.md`).

Phase 3 turns a natural-language hypothesis into a reproducible, persisted
experiment: deterministic Python/CLI computes every number; the agent plans,
generates code if needed, interprets results and updates the research record.
Never let an LLM invent or "estimate" IC, returns, coverage or significance.

## When to use

Trigger when the user asks to:
- research a factor's performance (IC, quantiles, decay, stability, tails);
- compare factors or parameters across holding periods / window definitions;
- explain why overall IC is positive while an extreme portfolio loses money;
- batch-evaluate the factor library, find redundant or unstable factors;
- check whether a hypothesis was already tested ("have we run this before?").

For pure data sync/audit use `quant-data`; for portfolio engine/backtests use
`quant-backtest`; for adversarial review use `quant-review`; for report
generation alone use `quant-report`; for focused diagnostics use
`quant-diagnostics`.

## 1. Data checks (always first)

```bash
uv run quantlab data status                    # data version, row counts, gaps
uv run quantlab data validate                  # last validation status
# warehouse env: QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
#                QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
```

- Confirm data version (`dv_...`), symbol/date coverage, known gaps:
  no historical free-float market cap or industry classification (neutralisation
  unavailable), ST history only for Shenzhen, limit-pool history only recent,
  suspension dataset incomplete. Never backfill current snapshots into history.
- Confirm the requested factor(s) exist: `uv run quantlab factor list --json`,
  `uv run quantlab factor show <id> --json`.
- Check prior research memory: `uv run quantlab research search --query "<keywords>" --json`.
  If a similar run exists, read `research show --id <id> --json` and compare
  hypotheses/config before spending compute.

## 2. Planning → config → execution

1. Write the hypothesis and expected direction **before** looking at results.
   Record `research_stage: exploratory` unless the hypothesis and holdout were
   pre-registered (2023–2025 is NOT pristine OOS for new hypotheses — Phase 2
   results were already viewed).
2. Create or reuse a YAML config in `configs/research/<name>.yaml` (schema in
   `docs/FACTOR_RESEARCH.md` §2). Defaults: `markets: [SH, SZ]`,
   `window_mode: valid_observations`, research default `max_calendar_span`
   auto cap (`ceil(1.6*w)+20` calendar days); use `max_calendar_span: -1` only
   when deliberately replicating Phase 2.
3. For long experiments start in background and resume safely:
   ```bash
   uv run quantlab research run --config configs/research/<name>.yaml --background --json
   uv run quantlab research list --json          # poll status
   uv run quantlab research show --id <id> --json
   ```
   Re-running the same config resumes/skips completed factors; failures keep
   metadata status `failed` + traceback.
4. Never tune parameters on the evaluation sample; do not rerun the same
   config repeatedly with tweaks and report only the best. Every attempt stays
   under `artifacts/research/`.

## 3. Canonical workflows for the five example requests

### Example 1 — "研究20日反转因子在A股过去十年的表现，分析分组收益、IC、衰减和稳定性"
```bash
uv run quantlab research run --config configs/research/reversal_20_baseline.yaml --json
uv run quantlab research show --id res_reversal_20_baseline --json
# artifacts: ic.parquet, rank_ic.parquet, quantile_returns.parquet,
#            factor_decay.parquet, extreme_groups.parquet, stability.parquet,
#            report.html, factor_library_overview.html, summary.md
```
Report: IC/RankIC with HAC/non-overlap t; 5/10-group returns + non-overlapping
NAV; decay table & half-life status; stability by year/regime/board/age/price/
amount/vol; coverage/missing/stale; limitations. Quote the research id, data
version, config hash.

### Example 2 — "比较5日、10日、20日反转因子，分析不同持有周期下的预测能力及交易成本"
```bash
uv run quantlab factor compare reversal_5 reversal_10 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor compare reversal_10 reversal_20 --start 2016-01-01 --end 2025-12-31 --json
# or one batch config listing reversal_5, reversal_10, reversal_20 (decay_horizons 1..60)
```
Compare factor_decay.parquet (IC/RankIC decay, autocorrelation, turnover,
annualised cost), quantile spreads, and `turnover_compare` (daily/weekly/
biweekly/monthly). Distinguish statistical IC from tradable cost-adjusted
returns; note same formula family different parameters are not independent.

### Example 3 — "解释为什么 reversal_20 因子整体IC为正，但Top30组合出现严重亏损"
```bash
uv run quantlab research show --id res_reversal_20_baseline --json
uv run quantlab factor extreme reversal_20 --horizon 5 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor quantile reversal_20 --groups 10 --horizon 5 --start ... --end ... --json
```
Follow `docs/REVERSAL_20_RESEARCH.md`: check extreme_tail_failure, Top 1-10 vs
Rank 11-30, ST/unknown, price/amount/volatility/delisting attribution, turnover
& costs, lot/cash constraints, signal-to-execution overnight gap, window mode
and filter experiments. Check `artifacts/research/experiments/exp*.json` if
already run. Do not assume a cause before looking at the numbers.

### Example 4 — "批量评价现有全部量价因子，识别高相关因子和缺乏稳定性的因子"
```bash
uv run quantlab research run --config configs/research/factor_library.yaml --background --json
# or: uv run quantlab factor analyze-all --start 2016-01-01 --end 2025-12-31 --horizon 5 --json
```
Open `factor_library_overview.html` (search/filter/sort). Use
`library_summary.parquet` for BH-FDR q-values (`fdr_q_value_rank_ic`),
`correlation.parquet` / `correlation_summary.json` for high-correlation pairs
and clusters, yearly Rank IC positive ratio / worst year for instability.
Treat high-corr same-family variants as redundant, opposite-sign pairs as the
same signal with flipped sign.

### Example 5 — "判断一个新假设是否已经执行过类似实验"
```bash
uv run quantlab research search --query "关键词1 关键词2" --json
uv run quantlab research list --json
```
Inspect matches with `research show --id <id> --json`; distinguish exact
replication vs related factor/parameter/window; state clearly if no match. If
similar but different (e.g. different window mode or preprocessing), a new run
is justified; record it.

## 4. Parameter constraints / defaults

- Primary horizon default 5 trading days; decay horizons 1,2,3,5,10,20,40,60.
- `min_obs` >= 20 for cross-sectional IC/quantile/extreme on real data (smaller
  only on tiny universes/tests); `top_n` 30 for strategy-like portfolios.
- Market universe SH/SZ unless user asks otherwise; benchmark 000905.
- Window span cap: research default auto; document any override.
- Execution-aware sample is a return label, not a backtest; never present it as
  a tradable portfolio. For tradable claims run `quantlab backtest run`.

## 5. Error recovery

- `unknown factor` → `factor list --json`; register custom YAML via `FactorRegistry.load_yaml`.
- `no trading dates` / `no stock_bars` → wrong date range or warehouse not synced (`quant-data`).
- `NeutralizationUnavailableError` → historical market cap/industry missing;
  report as unavailable, do not substitute current snapshots.
- Empty factor/forward returns (`0 observations`) → window too short for
  lookback + horizon + `min_obs`; widen dates or lower `min_obs` for synthetic
  tests; check `data_quality.json` reasons.
- Failed research run → inspect `metadata.json` error/traceback; fix config/code;
  rerun with same research id (checkpoints resume) or `--force`.
- Replay mismatch → check data version, dirty working tree, non-deterministic
  code (reports use deterministic div ids; frames are sorted/deduped).
- Background job slow → check `research show --id`; do not start duplicate
  full-market processes (memory budget).

## 6. Result validation (before quoting numbers)

1. `uv run pytest -q` and `uv run ruff check .` clean for code changes.
2. Verify `metadata.json` status succeeded, `data_version`, `config_hash`,
   `input_hash`, timings, peak RSS.
3. Check coverage / stale rows / missing-return ratios and factor sample
   comparison (`complete_case` vs `delisting_adjusted` vs `execution_aware`).
4. Check overlap-aware significance (NW t, non-overlap t, bootstrap) and BH-FDR
   q-value for batch claims.
5. If tradable portfolio numbers are quoted: use the Phase 2 engine artifacts
   (costs, lots, limits, delisting settlement, benchmark) and `backtest replay`.
6. Run `quant-review` adversarial checklist; for reports verify byte-identical
   regeneration (`research report --id`).

## 7. Research discipline

- Label exploratory vs confirmatory; state that 2023–2025 is contaminated by
  Phase 2 viewing for new hypotheses.
- No look-ahead, no future-delisting/ST exclusion, no current-status backfill.
- Record all attempts (including failures); do not tune on OOS; no p-hacking;
  use purge/embargo splits and multiple-testing correction for batch screens.
- Never fabricate data/metrics/tests; report observed losses as observed.

## 8. Output format

Return a concise structured summary:
- hypothesis, research_id, data_version, config_hash, window/universe/sample;
- key metrics table (IC, RankIC, ICIR, NW t, FDR q, group spreads,
  monotonicity, long-only NAV, turnover/cost, decay peak & half-life);
- coverage/missingness and unavailable features;
- interpretation and limitations; explicit distinction statistical vs tradable;
- artifact paths (report.html, summary.json, library overview) and commands
  used; next research suggestions.

## 9. Research memory update

After a completed study:
- Ensure the experiment directory exists (it is the memory) with hypothesis,
  config, metadata, summary; do not edit/delete failed experiments.
- Append a short entry to `docs/PHASE3_PROGRESS.md` (done / next) and, for
  formal studies, update `docs/PHASE3_RESULTS.md` / relevant research doc with
  exact commands, data version, observed numbers and limitations.
- Before reporting to the user, run `uv run quantlab research search --query ...`
  to confirm the new run is discoverable for future sessions.
