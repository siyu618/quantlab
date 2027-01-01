---
name: quant-research
description: Unified Phase 4 research entry point (and legacy Phase 3 factor research). Use when the user asks in natural language to research an A-share factor/strategy, compare studies, reproduce a prior study, check prior memory/duplicate research, or run the registered workflow with quality gate and reports.
---
> Phase 4 shared core: read `skills/_shared/research-agent-core.md` first (runtime adapter: Claude Code / Codex / Orca).
> Detailed docs: `docs/RESEARCH_AGENT.md`, `RESEARCH_SPEC.md`, `RESEARCH_WORKFLOW.md`, `RESEARCH_MEMORY.md`, `RESEARCH_QUALITY_GATE.md`, `AGENT_TOOLS.md`, `BENCHMARK_AUDIT.md`, `PHASE35_CORRECTIONS.md`, `docs/research/001_low_amount.md`, `002_single_vs_multifactor.md`.
> Legacy Phase 3 factor research commands (`research run --config`, `factor ...`) remain supported below.

# quant-research — unified Phase 4 / Phase 4.1 research entry

## Phase 4.1 default workflow (declarative generic engine — preferred for all new research)

**Rule: new research within existing capability needs only a valid Research Spec V2 YAML/JSON — no new Python module/files, no per-study script, no edits to `src/`.** Never dispatch research by `research_id`/title/filename/keywords. Only extend the platform with a generic operator when a genuinely new reusable capability is missing; mark unavailable operators unavailable (never fake).

Default agent steps:
1. **Understand question** → write falsifiable question/hypothesis/null/rationale; 2016–2025 is already viewed → `research_stage: EXPLORATORY` (never claim true OOS).
2. **Search memory** → `uv run quantlab memory search --query "<...>" --json`; `memory duplicates --question "<...>" --json`.
3. **Check operators & capabilities** → `uv run quantlab capabilities --json`; `quantlab operator list|describe|search|examples ... --json`; `quantlab research examples --json`. If an operator is `available=false` (e.g. ridge/lightgbm/icir_weight/risk_parity), record the capability gap; do not fake it.
4. **Check data coverage/gaps** → `uv run quantlab data inspect --json`; confirm data version (`dv_2718f96460ed`) and documented gaps (ST SH/BJ unknown, float delisted estimated, PIT industry coverage, no limit prices/auction/impact).
5. **Write Research Spec V2** (`apiVersion: quantlab/v2`, `kind: Research`, `metadata`, `spec`; see `docs/RESEARCH_SPEC_V2.md`; examples `configs/research/v2/`): data, universe filters, composable factor expressions (`rolling_*`, cross-section, arithmetic), transformations (`neutralize`/`industry_neutralize`/...), signals direction, portfolio, execution (next_open, lag_days), costs, benchmarks (`theoretical_equal_weight`, `csi500`, `random_top_n`, `deterministic_nearest_match`, `randomized_matched_sampling`), experiments (baseline/grid/one_factor_at_a_time/paired_comparison/ablation/seed_repetition/parameter_sensitivity/walk_forward + periods), statistics, attribution, validation (truncation test), quality gates, structured acceptance/rejection criteria, resources budget, reporting.
6. **Validate** → `uv run quantlab research validate --config <spec.yaml> --json` (strict schema + semantic + capability + data deps; unknown keys/unsupported capabilities fail explicitly; `UNSUPPORTED_CAPABILITY`).
7. **Compile & show budget** → `uv run quantlab research compile --config <spec.yaml> --json` / `explain` (DAG nodes, cache keys, experiment plan total/unique/duplicates/cache-reusable estimate/budget, parameter binding trace config field → operator → node).
8. **Register immutable version** → `uv run quantlab research register --config <spec.yaml> --json` (changes require `--parent-version N --reason "..."` → new version).
9. **Execute** → `uv run quantlab research run --study-id <id> [--background] --json` (or `--config <v2.yaml>` which registers if needed); generic compiler/executor caches artifacts by content/params/code/data; `artifact verify` detects missing/corrupted.
10. **Quality gate + acceptance** → inspect `research status --id <id> --json` / `run_summary.json` / `quality_gate.json`; critical FAIL blocks formal Alpha; WARNING allows exploratory disclosure; metric acceptance status ACCEPTED/NOT_MET/REJECTED/INCONCLUSIVE/TEXTUAL_ONLY; retain all failed cells.
11. **Report** → `uv run quantlab research report --id <id> --json` (deterministic 26-section HTML/MD/JSON from artifacts; report style changes do not rerun backtests).
12. **Independent review** → separate-context reviewer via `quant-research-review`; record with `research review --id <id> --verdict ... --independent-context --json`; never fabricate.
13. **Reproduce & memory** → `research reproduce --id <id> --mode cache_verification|report|full --json` (classes IDENTICAL / NUMERICALLY_EQUIVALENT / DIFFERENT / MISSING_ARTIFACT / INVALID / FAILED; `full` uses isolated output dir and never overwrites baseline); memory is written automatically (`phase4_1:<id>`).

Useful discovery commands:
```bash
uv run quantlab capabilities --json
uv run quantlab research examples --json
uv run quantlab operator list --category cross_section --json
uv run quantlab operator describe rolling_corr --json
uv run quantlab operator examples neutralize --json
uv run quantlab artifact list|verify|show --id <id>|lineage --id <id> --json
```
V2 CLI contract: `research validate|compile|explain|examples|register|plan|run|status|show|report|reproduce`; all support `--json` envelope. Artifacts under `artifacts/research/phase4_1/<id>/` + lineage SQLite `artifacts/research/phase4_1/lineage.sqlite`. Legacy Phase 4 V1 specs/artifacts remain readable; production runner no longer dispatches by research_id.

## When to use
- "研究 A 股低成交额策略是否具有独立 Alpha" → `study_001_low_amount`.
- "为什么简单单因子可能跑赢 ML 多因子" → `study_002_single_vs_multifactor`.
- "之前研究过哪些反转因子 / 反转为什么亏 98%" → `quantlab memory search --query "反转" --json`.
- "对比低成交额 vs 小市值 / 比较两个研究" → `quantlab research compare <id_a> <id_b> --json`.
- "这个策略有幸存者偏差吗 / 数据问题影响可信度 / 有多少真实前瞻记录" → memory + benchmark audit + bias audit + `shadow evaluate`.
- "复现上一个研究" → `quantlab research reproduce --id <study_id> --json`.

## Inputs
Natural-language question, hypotheses; registered YAML spec (`configs/research/*.yaml`), data version, existing memory.

## Steps
1. `uv run quantlab memory search --query "<...>" --json` / `memory duplicates` — recall prior failures, biases, conditions, incremental value.
2. `uv run quantlab tools list --json`; `uv run quantlab data inspect --json`; `benchmark audit --scope phase35 --json` when benchmarks matter.
3. Write spec → `research validate --config ... --json` → `research register --config ... --json` (immutable; changes require `--parent-version N --reason "..."`).
4. `research plan --id ... --json` → `research run --study-id ... --background --json` → poll `research status --id ... --json` (DAG data_audit→universe→factor_analysis→bias_audit→portfolio_construction→backtest→risk_analysis→attribution→robustness→statistical_validation→quality_gate→independent_review→report→memory).
5. Read artifacts/report; independent context runs `quant-research-review` and records via `research review ... --independent-context --json`; regenerate `research report --study-id ... --json`.
6. Verify memory updated (`memory search`); use `research reproduce --id ...`.

## CLI examples
```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
uv run quantlab research validate --config configs/research/001_low_amount.yaml --json
uv run quantlab research register --config configs/research/001_low_amount.yaml --json
uv run quantlab research run --study-id study_001_low_amount --background --json
uv run quantlab research status --id study_001_low_amount --json
uv run quantlab research show --id study_001_low_amount --json
uv run quantlab research compare study_001_low_amount study_002_single_vs_multifactor --json
uv run quantlab research list --scope study --json
uv run quantlab research resume --id study_001_low_amount --json
uv run quantlab research reproduce --id study_001_low_amount --json
uv run quantlab research report --study-id study_001_low_amount --json
uv run quantlab benchmark audit --scope phase35 --json
uv run quantlab shadow evaluate --json
```

## Constraints
- All 2016–2025 and 2019-07..2025-12 history already viewed → EXPLORATORY; never relabel as holdout/OOS.
- No look-ahead; next-open execution; delisted included/settled; raw prices for execution, adjusted signals; costs/lots/T+1; no leverage; cash≥0.
- Benchmark audit before any comparison; theoretical EW vs tradable EW 1M cash proxy vs CSI price indices separated; legacy A3/A4 never market benchmark.
- Quality gate critical FAIL blocks formal Alpha; unavailable evidence = INCONCLUSIVE never PASS; `formal_alpha_allowed` only overall PASS + prospective; WARNING allows exploratory with disclosure.
- All attempts/negative cells retained; no parameter tuning on returns; independent review real (pending-review if unavailable); true prospective count=0 as of 2026-12-28; no broker/live orders/timers without owner approval.

## Common errors / failure handling
- `E_INVALID_SPEC` → fix required 33 fields/types/stage protocol. `E_SPEC_IMMUTABLE` → new version with `--parent-version` + `--reason`. `E_SPEC_NOT_FOUND` → register first / check list.
- Workflow step failure → inspect `research status --json` error; fix; `research resume --id ...` reuses valid checkpoints; code/config/data-version change invalidates cache.
- Budget exceeded (`max_experiments`) → blocking FAIL; review budget, never delete attempts.
- Background log: `artifacts/research/phase4/<study_id>/jobs/run.log`.

## Output format
JSON envelope (`success,status,summary,warnings,errors,metrics,artifacts,next_actions`) + concise report: research_id/version/plan_hash, data_version, period, headline metrics, quality gate, review verdict/status, artifact paths, limitations, next actions.

---

## Legacy Phase 3 factor research guidance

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
# warehouse env: QUANTLAB_DATA_DIR=$HOME/quantlab/data
#                QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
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

> **Phase 8:** read-only web workspace (`uv run quantlab web`, `quantlab web doctor`) exposes paper/forward/research/data/operations via FastAPI + React; see `skills/quant-web-workspace/SKILL.md` and `docs/WEB_WORKSPACE.md`.

## Phase 8.4.1 agent-native quick path (also available)

For a fresh agent or a new factor/strategy question, start at `skills/quantlab/SKILL.md`
(router) and its `references/`. Reuse these generic commands before writing specs/scripts:
`quantlab doctor --json`; `quantlab data catalog|describe|quality --json`;
`quantlab factor evaluate|neutralize|correlate --json` (arbitrary safe expressions);
`quantlab lab backtest run|status|results|compare --json`;
`quantlab lab experiment create|fail|list|show|compare|reproduce|import-study --json`;
`quantlab lab report generate|inspect|export --json`;
`quantlab lab quality validate|audit|bias-check --json`;
`quantlab lab workspace init|show --json`. See `docs/AGENT_RESEARCH_GUIDE.md` and
`docs/AGENT_TOOL_CATALOG.md`. Existing Phase 3–8 commands/artifacts remain unchanged.
