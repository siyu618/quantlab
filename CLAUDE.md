# CLAUDE.md — Claude Code guide for `quantlab`

`quantlab` is an AI-native quantitative research workspace. Phase 1 = data
infrastructure (AKShare → raw/standardized Parquet, DuckDB, SQLite metadata,
versioning, gaps) + one minimal daily backtest (ETF 510300 MA20 timing vs
buy-and-hold) + Plotly HTML report. Phase 2 = generic multi-stock daily
portfolio backtest engine (PIT universe, factors, strategies, execution,
accounting, analytics, experiments, Chinese Plotly report) and the first
full-market cross-sectional strategy `reversal_20`. Full conventions live in
[`AGENTS.md`](AGENTS.md); this file is the quick operational guide.

## Hard rules (never violate)

* **No look-ahead**: signals at close *t* use data ≤ *t* only. Future bars must
  not change past signals/trades (tested by truncation).
* **Next-open execution**: a close signal on day *t* fills at day *t+1* open,
  never at the same close; the last day's signal is not filled; missing bars
  block trading and carry the last close.
* **No double-counted returns**: bars are raw unadjusted prices; adjusted closes
  are used only for the MA signal; dividends are credited as cash on ex-date to
  shares held at the previous close; adjustment factors and dividends are stored
  separately (`adj_factors`, `etf_dividends`).
* **Data gap honesty**: verify the installed AKShare version live
  (`scripts/probe_akshare.py` → `docs/AKSHARE_PROBE.md`); never invent endpoint
  names/columns. Record gaps in `src/quantlab/gaps.py` / `GapRecord`. Never write
  current ST/suspension/limit status as historical state — missing means unknown
  (tri-state TRUE/FALSE/UNKNOWN in `universe/statuses.py`; research vs strict
  universe mode labelled in every artifact).
* **No fabrication**: never invent data, metrics, coverage or passing tests.
  Synthetic fixtures are TEST DATA (`synthetic_test:*`) and must be labelled as
  such; report real failures with exact error text. Real results go in `docs/`
  only with exact commands, data version and observed numbers.
* **Reproducibility**: record/enforce `config_hash`, `input_hash` and
  `data_version`; idempotent writes (dedupe + deterministic Parquet bytes);
  same code + config + data version → identical metrics/NAV/trades; report
  regeneration from artifacts is byte-identical.
* **Costs & constraints**: commission (min), historical sell stamp duty & transfer
  fee (0 stamp duty for ETF), adverse slippage, board lot rules (main/ChiNext
  100, STAR 200+1, BSE 100+1), T+1, long-only, no leverage, cash ≥ 0; portfolio
  benchmark is gross equal-weight universe + gross price index (000905 excludes
  dividends). Corporate actions are reconciled against adj-factor ratio and
  delisted holdings are settled at last close (configurable haircut), never
  trapped forever at last price. Portfolio strategy results (including losses)
  are reported as observed; never tune parameters on out-of-sample data.

## Commands

```bash
uv sync
uv run quantlab data init
uv run quantlab data sync --datasets reference
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 --start 2024-01-01 --end 2024-12-31
uv run quantlab data sync ... --resume          # retry partial/failed checkpoints
uv run quantlab data sync-all --start 2015-01-01 --concurrency 4 --background
uv run quantlab data sync-all --status [--job-id ID]
uv run quantlab data sync-all --resume
uv run quantlab data sync-all --failed-only
uv run quantlab data update
uv run quantlab data coverage [--report]
uv run quantlab data audit
uv run quantlab data versions
uv run quantlab data restore --version <dv_id>
uv run quantlab data validate
uv run quantlab data status [--json]
uv run quantlab data query "SELECT ... " --format csv
uv run quantlab backtest run --symbol 510300 --asset-type etf --start 2024-01-01 --end 2024-12-31 --ma-window 20
uv run quantlab backtest run --config configs/strategies/reversal_20.yaml [--no-report] [--json]
uv run quantlab backtest list|show --run-id ID|compare ID_A ID_B|replay --run-id ID [--json]
uv run quantlab universe list|show --date 2020-01-02|stats|audit [--json]
uv run quantlab factor list|compute --factor reversal_20|analyze --factor reversal_20 [--json]
uv run quantlab strategy list [--json]
uv run quantlab report generate [--run-id ID] [--output PATH] [--json]
uv run ruff check .
uv run pytest -q
QUANTLAB_RUN_LIVE=1 uv run pytest tests/integration/test_live_akshare.py -q
uv run python scripts/probe_akshare.py
uv run python scripts/benchmark_queries.py
```

Global options (`--data-dir`, `--artifacts-dir`, `--min-interval`,
`--max-attempts`, `--retry-delay`, `--rate-limit-delay`) precede the subcommand.
`data/` and `artifacts/` are git-ignored; never commit them or `.venv/`.

## Where to look

* Architecture & data flow: `docs/ARCHITECTURE.md`; Phase 2 design: `docs/PHASE2_DESIGN.md`
* Phase 2 engine reference: `docs/BACKTEST_ENGINE.md`; trading rules & cost schedules: `docs/TRADING_RULES.md`
* Phase 2 results / review: `docs/PHASE2_RESULTS.md`, `docs/PHASE2_REVIEW.md`
* Factor / strategy development: `docs/FACTOR_DEVELOPMENT.md`, `docs/STRATEGY_DEVELOPMENT.md`
* Phase 2 modules: `universe/`, `factors/`, `strategies/`, `portfolio/`, `execution/`, `accounting/`, `analytics/`, `experiments/`, `data/portal.py`, `report/portfolio_html.py`
* Skills: `skills/quant-data/`, `quant-backtest/`, `quant-factor/`, `quant-review/`, `quant-report/`
* Observed AKShare 1.20.94 interfaces/errors: `docs/AKSHARE_PROBE.md`
* Real coverage, gaps, adjustment policy: `docs/DATA_COVERAGE.md`
* Phase 1 audit findings/fixes: `docs/AUDIT_PHASE1.md`
* Phase 1.5 full-market run, staged validation, reports: `docs/PHASE1_5_RESULTS.md`
* Query performance benchmarks: `docs/PERFORMANCE.md`
* Live E2E run, metrics, hashes, test results: `docs/VALIDATION_RESULTS.md`
* Dataset schemas/units: `src/quantlab/schemas.py`; gaps: `src/quantlab/gaps.py`
* Engine rules: `src/quantlab/backtest/engine.py`; metrics: `metrics.py`; runner: `runner.py`
* Provider: `src/quantlab/providers/akshare_provider.py`; retries/limiter: `providers/call.py`
* Sync/resume/incremental/concurrency: `src/quantlab/data/sync.py`; full-market orchestration: `data/fullmarket.py`; audit/coverage reports: `data/audit.py`; validation: `data/validate.py`
* Storage revisions/objects/restore: `src/quantlab/storage/store.py`, `metadata.py`

## Conventions

* Python 3.11+, `uv run` for everything, Ruff config in `pyproject.toml`
  (keep `ruff check .` clean), Polars for new code (pandas only inside provider
  boundary), canonical columns/units only from `schemas.py`.
* Provider methods return `FetchResult` (standard frame, raw frames, per-call
  records, gaps, `complete`). Upstream errors are recorded, not swallowed;
  snapshot datasets are never overwritten by an incomplete fetch. All calls go
  through `execute_call` (rate limit + retry; non-retryable `ValueError`).
* Synthetic tests live in `tests/` with fixtures in `tests/helpers.py`;
  network tests must be `@pytest.mark.live` + `QUANTLAB_RUN_LIVE=1`.
* Make small logical commits after `ruff` + `pytest`; update docs when coverage,
  gaps or observed results change. Before reporting results, run the checklist at
  the bottom of `AGENTS.md`.

## Phase 3 (factor research platform) quick reference

* Docs: `docs/PHASE3_DESIGN.md`, `docs/FACTOR_LIBRARY.md`,
  `docs/FACTOR_RESEARCH.md`, `docs/FACTOR_PREPROCESSING.md`,
  `docs/STATISTICAL_METHODS.md`, `docs/RESEARCH_DISCIPLINE.md`,
  `docs/REVERSAL_20_RESEARCH.md`, `docs/PHASE3_RESULTS.md`,
  `docs/PHASE3_REVIEW.md`, `docs/PHASE3_PROGRESS.md`.
* Code: `src/quantlab/factors/{base,library,compute_engine,cache,preprocessing}.py`,
  `src/quantlab/research/*` (panel, forward_returns, ic, quantile, extreme,
  decay, turnover, correlation, stability, diagnostics, engine, manager,
  report_html, robustness, attribution, neutralization, quick).
* 39 built-in factors with metadata + implementation hashes; `list_factors()`
  kept as the legacy 8-factor view, `list_all_factors()` / `factor list` show all.
* Window modes: `valid_observations` (Phase 2) vs `trading_days` (calendar lag,
  drop/carry, max_staleness, max_calendar_span, stale_flag). Research default
  span cap `ceil(1.6*w)+20` days; `-1` disables (Phase 2 replication).
* Forward returns: 5 return modes × 3 samples (complete_case,
  delisting_adjusted, execution_aware); evaluation only; never look back to
  exit on limit-down/suspension (mark at target/last close; delisted settled
  with haircut). Overlap-aware inference: HAC Newey-West, non-overlap t, block
  bootstrap; BH-FDR across factors; purge/embargo splits; DSR.
* Neutralisation market-cap/industry is UNAVAILABLE (no historical exposures);
  never backfill current snapshots. ST tri-state (SZ covered; SH/BJ unknown).
* Commands:
  `uv run quantlab factor list|show|compute|compute-all|analyze|analyze-all|compare|correlation|decay|quantile|extreme|cache [--json]`
  `uv run quantlab research run --config configs/research/*.yaml [--background]|list|show|compare|replay|report|overview|search [--json]`
  `uv run python scripts/verify_phase2_reference.py --run-id p3_rev20_baseline`
  `uv run python scripts/run_phase3_research_experiments.py`
  `uv run python scripts/run_phase3_portfolio_variants.py`
  `uv run python scripts/example_factor_api.py`
* Skills: `quant-research` (unified entry), `quant-diagnostics`, updated
  `quant-factor`, `quant-review`, `quant-report`.
* Research discipline: 2016–2025 (incl. 2023–2025) was already viewed in Phase 2
  → new studies are exploratory unless a holdout was pre-registered; all
  attempts/failures retained under `artifacts/research/`.

## Phase 3.1 (selection benchmark & negative alpha) quick reference

* Docs: `docs/PHASE3_1_DESIGN.md`, `docs/PHASE3_1_PROGRESS.md`,
  `docs/PHASE3_1_RESULTS.md`, `docs/PHASE3_1_REVIEW.md`,
  `docs/RANDOM_SELECTION_RESEARCH.md`, `docs/NEGATIVE_ALPHA_RESEARCH.md`,
  `docs/EXECUTION_GAP_ANALYSIS.md`; skill `skills/quant-experiment/`.
* Code: `src/quantlab/portfolio/selection.py`, engine selection/filter/cache/
  counter extensions, `src/quantlab/experiments/{batch,phase31,research_layer}.py`,
  `src/quantlab/report/phase31_html.py`, `configs/experiments/phase3_1.yaml`.
* Commands:
  `uv run quantlab experiment status|run|resume|compare|monte-carlo|sensitivity|attribution|report [--json]`
  `uv run python scripts/summarize_phase31.py`
  `uv run python scripts/verify_phase2_reference.py --run-id p31_rev20_frozen_valid_observations`
* Artifacts: `artifacts/experiments/phase3_1/` (report.html, summary.md,
  strategies_*, mc_*, rank_*, filters_*, sensitivity*, capital*,
  attribution.json, gap_analysis.json, regimes.json); key full runs `p31_*` and
  `p31_rev20_frozen_valid_observations` under `artifacts/backtests/`.
* All 2016–2025 experiments are exploratory; Monte Carlo shares one market path;
  capital/liquidity results are not real capacity; report byte-identical.

## Phase 3.2 (low liquidity & micro-cap alpha) quick reference

* Docs: `docs/PHASE3_2_DESIGN.md`, `docs/PHASE3_2_PROGRESS.md`,
  `docs/PHASE3_2_RESULTS.md`, `docs/PHASE3_2_REVIEW.md`,
  `docs/LOW_LIQUIDITY_RESEARCH.md`, `docs/MICRO_CAP_RESEARCH.md`,
  `docs/MARKET_CAP_DATA.md`, `docs/EXECUTION_REALISM.md`,
  `docs/STRATEGY_CAPACITY.md`, `docs/FORWARD_VALIDATION.md`; skill
  `skills/quant-low-liquidity/`.
* Code: `src/quantlab/experiments/{fingerprint,phase32,low_liquidity_research,shadow}.py`,
  `src/quantlab/portfolio/{engine,config,selection}.py`,
  `src/quantlab/factors/library/{market_cap,risk_liquidity}.py`,
  `src/quantlab/factors/compute_engine.py`, `src/quantlab/providers/baostock_provider.py`,
  `src/quantlab/report/phase32_html.py`, `scripts/build_phase32_reference_data.py`,
  `configs/experiments/phase3_2.yaml`.
* Commands:
  `uv run quantlab phase32 status|run|resume|summarize|report [--json]`
  `uv run quantlab phase32 run --groups exp10 --shards 4 --shard 0`
  `uv run quantlab phase32 shadow generate|validate|status`
* Data version `dv_2718f96460ed`: adds PIT `share_capital`, `float_shares_daily`,
  `trading_status_history`, `industry_csrc`, `industry_sw`, `name_changes`,
  `index_bars` (CSI 2000 932000), `index_constituents`; legacy partitions
  unchanged. Gaps: free-float shares, historical limit prices, opening-auction
  volume, delisting announcement dates, calibrated impact, BJ ST.
* Fingerprints invalidate batch caches on code/config change; docs edits do
  not; groups and exp10 shards refuse mixed fingerprints/data versions.
* All 2016–2025 experiments are exploratory; exp0 reproduces Phase 3.1 exactly;
  execution/capacity numbers are model-conditional stress tests; report
  regeneration is byte-identical.

## Phase 3.3 (float market cap validation) quick reference

* Docs: `docs/PHASE3_3_DESIGN.md`, `PHASE3_3_PROGRESS.md`,
  `PHASE3_3_RESULTS.md`, `PHASE3_3_REVIEW.md`, `FLOAT_MARKET_CAP_RESEARCH.md`,
  `FLOAT_SHARES_DATA_AUDIT.md`, `FLOAT_RATIO_RESEARCH.md`, `IPO_AGE_RESEARCH.md`,
  `UNLOCK_EVENT_RESEARCH.md`, `FLOAT_CAP_EXECUTION_REALISM.md`,
  `FLOAT_CAP_ATTRIBUTION.md`, `MULTIFACTOR_PRELIMINARY.md`; skill
  `skills/quant-float-cap/`.
* Code: `src/quantlab/experiments/{float_shares_audit,float_cap_pit,float_cap_research,phase33,phase33_groups,phase33_shadow}.py`,
  `src/quantlab/factors/{library/float_structure.py,share_pit.py}`,
  `src/quantlab/report/phase33_html.py`, `scripts/verify_phase33_reference.py`,
  `configs/experiments/phase3_3.yaml`.
* Commands:
  `uv run quantlab phase33 status|run|resume|report [--json]`
  `uv run python scripts/run_phase3_3_audit.py all`
  `uv run python scripts/verify_phase33_reference.py`
* P0: 2016+ delisted SH/SZ symbols (253) have zero float shares in the
  warehouse → float_market_cap missing → C never holds them; B held 167 (P&L
  −1.51M) while common-universe B = +1194.8% vs C = +756.6%. Always state this
  caveat. `outstanding_share` = historical A-share circulating shares
  (effective-date series); exp3 0–250 bucket uses min_listing_days=10 due to
  the <10-day limit-check rule gap. Independent replay (`scripts/verify_phase33_reference.py`)
  matches 511/511 Top30 sets, 10,875 trades and NAV exactly.
* Exp11: Fama-MacBeth once per day (2,430 dates); 5d Rank IC raw −0.0184
  (t −2.70) → total_cap +0.0084 (t 2.69) → full controls +0.0070 (t 4.11);
  residual engine backtests raw +775.9% → total_cap −1.3% / +cap+industry +2.0%
  / full −25.8%; FM rank slope −0.0035 (t −2.88) → +0.0023 (t 3.30).
* Exp12 (1,900 runs): C beats 100/100 seeds in all 19 variant×method groups
  (p min 0.0099); balanced total-cap/industry/liquidity/age variants mean
  +80%~+215%; `float_cap` matching raw-level SMD 2.89–3.33 (common support
  lacking); nearest deterministic for 3 variants; `full_market` random −57.5%
  includes delisted names C cannot hold (P0). `verified` 4,835 / unknown 730;
  exp7 M/N +754.2%. Final clean fingerprint: `c2d87f4779693da5`.

## Phase 3.5 (multi-factor alpha, risk model & optimization) quick reference

* Docs: `docs/PHASE3_5_DESIGN.md`, `docs/PHASE3_5_PROGRESS.md`, `docs/PHASE3_5_RESULTS.md`,
  `docs/PHASE3_5_REVIEW.md`, `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`, `docs/BIAS_AUDIT_ENGINE.md`,
  `docs/ALPHA_MODEL.md`, `docs/MULTIFACTOR_RESEARCH.md`, `docs/MACHINE_LEARNING_ALPHA.md`,
  `docs/RISK_MODEL.md`, `docs/PORTFOLIO_OPTIMIZATION.md`, `docs/WALK_FORWARD.md`,
  `docs/MODEL_REGISTRY.md`, `docs/RETURN_ATTRIBUTION.md`.
* Code: `src/quantlab/data/remediation.py`, `validation/{bias_audit,purged_split,walk_forward}.py`,
  `alpha/*`, `risk/*`, `optimization/*`, `models/registry.py`, `experiments/phase35_{screening,alpha_pipeline,shadow,common}.py`,
  `report/phase35_html.py`, `scripts/phase35_*.py`.
* P0 remediation: Tencent turnover-implied float shares for 253/253 delisted SH/SZ symbols in
  `artifacts/research/phase3_5/remediation/float_shares_remediated.parquet` (all `estimated`, never official; overlay only).
  Min-float-cap strategy 756.57% -> 115.93% after remediation;
  low-amount strategy unchanged 318.73%.
* Commands: `uv run quantlab audit universe|factor <id>|strategy <name>|all [--json]`;
  `alpha list|train|predict|compare`; `risk exposure|covariance|attribution|report`;
  `portfolio optimize --method <m>|analyze`; `walkforward run --model <m>`;
  `model list|show|compare`; `shadow init|generate|validate|status|compare|report`;
  `phase35 run|status|resume|report [--json]`.
* Skills: `quant-bias-audit`, `quant-alpha`, `quant-risk`, `quant-portfolio`, `quant-model`,
  `quant-walkforward`, `quant-shadow` (plus updated existing skills).
* All 2016–2025 results are exploratory; true prospective shadow count = 0; model registry never auto-promotes.

## Phase 4 (AI quant research agent) quick reference

* Docs: `docs/PHASE4_DESIGN.md`, `PHASE4_PROGRESS.md`, `PHASE4_RESULTS.md`,
  `PHASE4_REVIEW.md`, `RESEARCH_AGENT.md`, `RESEARCH_SPEC.md`, `RESEARCH_WORKFLOW.md`,
  `RESEARCH_MEMORY.md`, `RESEARCH_QUALITY_GATE.md`, `AGENT_TOOLS.md`,
  `BENCHMARK_AUDIT.md`, `PHASE35_CORRECTIONS.md`, `docs/research/001_low_amount.md`,
  `docs/research/002_single_vs_multifactor.md`; skills `quant-research` (unified),
  `quant-data-audit`, `quant-factor-analysis`, `quant-backtest`, `quant-risk-analysis`,
  `quant-research-review`, `quant-research-memory`, `quant-research-report`,
  `skills/_shared/research-agent-core.md`.
* Code: `src/quantlab/agent/` (`envelope`, `tools`, `spec`, `store`, `workflow`,
  `memory`, `benchmark`, `phase35_corrections`, `quality_gate`, `review`, `report`,
  `shadow_eval`, `study_common`, `study_001`, `study_002`, `runner`).
* Commands: `uv run quantlab research init|validate|register|plan|run --study-id|status|
  resume|review|reproduce|report [--json]`; `benchmark audit [--run-id]`;
  `memory search|show|list|import|duplicates|relate`; `tools list|describe`;
  `data inspect`; `factor describe`; `shadow evaluate`. Legacy commands unchanged.
* P0 benchmark fix: legacy A3/A4 equal_weight_all@1M (lots) ~98% cash is NOT market EW;
  theoretical gross EW +55.85% (independent +56.93%); new version
  `artifacts/experiments/phase3_5_benchmark_v2/`; old artifacts preserved.
* Real studies (EXPLORATORY): 001 low-amount (65 unique engine runs / 66 recorded attempts; +318.73% full → E cap+industry
  +99.36%, aligned +97.60% < EW +127.96%; residual IC strong but not tradable independent
  Alpha); 002 single vs multi-factor aligned (27 engine runs / 27 attempts; low_amount +235.03% vs C1
  −15.71%/C5 +30.49%/Ridge +20.32%/LightGBM +5.03%; execution/cost/turnover losses).
* True prospective shadow records = 0 (stale: latest bar 2026-12-23, target passed);
  no broker/live orders; no timers installed without owner approval.

## Phase 4.1 (declarative generic research engine) quick reference

* **New research within existing capability = Spec V2 YAML only** (`configs/research/v2/`, `apiVersion: quantlab/v2`);
  no per-study Python, no `research_id` dispatch. Production path: Spec → validate/compile/plan (typed DAG,
  parameter-binding trace, budget, stable hash) → register immutable version → generic executor (shared
  PIT panel + Phase 2/3 engine, next-open/lots/T+1/costs/delisting) → analytics/benchmarks/matched random
  → quality gate/acceptance → deterministic 26-section report → memory; artifact lineage SQLite cache.
* Code: `src/quantlab/engine/{spec_v2,expressions,operators,expander,lineage,compiler,executor,analytics,matched_random,report,registry}.py`;
  dev/extra scripts: `scripts/{phase41_source_hash,summarize_phase41,compare_phase41_migration,generate_benchmark_tables}.py`.
* Commands: `quantlab capabilities [--json]`; `quantlab operator list|describe|search|examples`;
  `quantlab artifact list|show|lineage|verify`; `quantlab research validate|compile|explain|examples|register|plan|run|status|report|reproduce`.
  Reproduce `--mode cache_verification|report|full` → classes IDENTICAL/NUMERICALLY_EQUIVALENT/DIFFERENT/
  MISSING_ARTIFACT/INVALID/FAILED. Existing V1 commands/artifacts remain backward compatible.
* Studies: 001/002 V2 migration (`001_low_amount_v2`, `002_single_vs_multifactor_v2`; 001 A–F exact parity;
  002 single-factor leg exact, ML leg unavailable capability gap); 003 low vol, 004 price-volume corr,
  005 Amihud, 006 reversal+momentum all generic specs (no dedicated Python), EXPLORATORY.
* Tests: `tests/unit/test_phase4_1_engine.py`, `tests/integration/test_phase4_1_cli.py`,
  `tests/integration/test_phase4_1_migration.py`, `tests/phase41_helpers.py` (synthetic TEST DATA only).
* Docs: `docs/PHASE4_1_*.md`, `RESEARCH_SPEC_V2.md`, `RESEARCH_COMPILER.md`, `OPERATOR_REGISTRY.md`,
  `FACTOR_EXPRESSION.md`, `ARTIFACT_LINEAGE.md`, `REPRODUCIBILITY.md`, `GENERIC_ENGINE_ACCEPTANCE.md`,
  `BENCHMARK_TABLES_GENERATED.md`, `docs/research/{001_002_migration_report,003..006,blind_test_report}.md`.

## Phase 5 (paper research & replication) quick reference

* Docs: `docs/PHASE5_DESIGN.md`, `PHASE5_PROGRESS.md`, `PHASE5_RESULTS.md`, `PHASE5_REVIEW.md`,
  `PHASE4_1_CORRECTIONS.md`, `PAPER_REGISTRY.md`, `PAPER_READER.md`, `PAPER_UNDERSTANDING.md`,
  `FORMULA_TRANSLATION.md`, `REPLICATION_PROTOCOL.md`, `PAPER_KNOWLEDGE_BASE.md`, `PAPER_AGENT.md`,
  `docs/papers/{001_momentum,002_amihud,003_volatility,004_reversal}.md`,
  `CROSS_PAPER_ANALYSIS.md`, `BLIND_REPLICATION.md`.
* Code: `src/quantlab/papers/` (`registry`, `reader`, `understanding`, `formula_translation`,
  `planner`, `spec_gen`, `compare`, `knowledge`, `report`, `pipeline`);
  `src/quantlab/engine/paper_methods.py`; new expression ops `rolling_beta`,
  `rolling_residual_std`, field `market_return` (equal-weight local market proxy).
* Phase 5.0 fixes: QG delisting/tradability/reproducibility derived from evidence (+fault-injection
  tests), effective-universe cross-section transforms (`reference_universe` effective/base/fixed),
  composed feature references (cycle/undefined/provenance/reuse/truncation), multi-period benchmark
  cross-validation, matched-random seed report keys, no empty-slice warnings.
* Commands: `uv run quantlab paper import|list|show|search|inspect|versions|status|extract|sections|
  read|tables|equations|references|render|evidence|add-evidence|evidence-import|analyze|formula|
  feasibility|plan|gaps|validate|compile|run|compare|reproduce|report|dashboard|cross-compare|method --json`;
  `uv run quantlab knowledge rebuild|search|show|related|factors|contradictions|gaps|stats --json`.
* Paper study configs: `configs/papers/*.yaml`; evidence batches `configs/papers/evidence/*.json`;
  generated Spec V2 under `configs/research/phase5/<slug>/`; local PDFs/DBs/artifacts under
  `artifacts/papers/` (never committed). All studies EXPLORATORY; cross-market ≠ original replication.
* Skills: `quant-paper-research`, `quant-paper-reader`, `quant-paper-extraction`,
  `quant-formula-translation`, `quant-paper-replication`, `quant-paper-review`, `quant-literature-review`.


## Phase 6 (autonomous alpha research) quick reference

* Docs: `docs/PHASE6_DESIGN.md`, `PHASE6_PROGRESS.md`, `PHASE6_RESULTS.md`, `PHASE6_REVIEW.md`,
  `PHASE5_CORRECTIONS.md`, `AUTONOMOUS_RESEARCH.md`, `RESEARCH_GAP_MINING.md`, `HYPOTHESIS_PROTOCOL.md`,
  `FACTOR_FACTORY.md`, `FACTOR_DEDUPLICATION.md`, `RESEARCH_SCHEDULER.md`, `RESEARCH_CRITIC.md`,
  `RESEARCH_TRIAL_LEDGER.md`, `ALPHA_LIBRARY.md`, `FORWARD_OBSERVATION.md`,
  `docs/research/phase6_{reversal_tail,max_reversal,volatility,liquidity,signal_decay,tail_risk,autonomous_discovery}.md`.
* Code: `src/quantlab/forward/`, `src/quantlab/phase6/` (`common`, `gaps`, `hypotheses`, `factor_factory`,
  `dedup`, `scheduler`, `critic`, `ledger`, `alpha_library`, `reporting`),
  `src/quantlab/validation/{delisting_audit,independent_recompute}.py`,
  `scripts/phase6_{make_configs,run_round1,summarize_studies,study_diagnostics,delisting_audit,independent_recompute}.py`.
* Commands: `quantlab forward init|register|status|generate|evaluate|report|audit`;
  `quantlab gap discover|list|show|search|prioritize|resolve`;
  `quantlab hypothesis propose|validate|list|show|compare|register|reject`;
  `quantlab factor generate|validate|canonicalize|similarity|lineage|candidates`;
  `quantlab queue list|submit|status|run|pause|resume|cancel|history`;
  `quantlab autonomous plan|run|status|report`; `quantlab critic pre|post|list`;
  `quantlab ledger summary|budget`; `quantlab alpha show|family|lineage|candidates|rejected|leaderboard|register`;
  `quantlab research digest`; `quantlab dashboard generate`.
* Round-1 studies A–F: pure Spec V2 YAML under `configs/research/phase6/` (124 experimental
  configs ≤240 budget), hypotheses in `configs/research/phase6/hypotheses/`.
* Forward observation: 9 frozen observation strategies under `artifacts/forward/`; provenance
  (`TRUE_PROSPECTIVE`/`BACKFILLED`/`INVALID`) immutable, lifecycle append-only; no broker/live trading;
  never install timers without owner approval.
* All 2016–2025 (and loaded 2026) history is EXPLORATORY; true prospective records tracked separately.
* Skills: `quant-autonomous-research` (unified) + `quant-gap-mining`, `quant-hypothesis-generation`,
  `quant-factor-discovery`, `quant-factor-deduplication`, `quant-research-critic`, `quant-alpha-library`,
  `quant-forward-observation`, `quant-research-digest`.


## Phase 7 (paper trading & replication) quick reference

* Docs: `docs/PHASE7_DESIGN.md`, `PHASE7_PROGRESS.md`, `PHASE7_ARCHITECTURE_AUDIT.md`, `PHASE7_RESULTS.md`,
  `PHASE7_REVIEW.md`, `PHASE6_CORRECTIONS.md`, `PAPER_TRADING.md`, `PORTFOLIO_ACCOUNT.md`, `ORDER_MANAGEMENT.md`,
  `PAPER_BROKER.md`, `DAILY_PIPELINE.md`, `DAILY_SCHEDULER.md`, `FORWARD_PROTOCOL_V3.md`,
  `ACCOUNT_RECONCILIATION.md`, `RISK_MONITOR.md`, `DAILY_DASHBOARD.md`, `DISASTER_RECOVERY.md`, `DAILY_OPERATIONS.md`.
* Code: `src/quantlab/paper/` (`account`, `positions`, `oms`, `broker`, `data`, `pipeline`, `signals`, `protocol`,
  `track_a`, `risk`, `attribution`, `dashboard`, `scheduler`, `digest`, `replay`, `db`, `models`, `util`),
  `src/quantlab/forward/protocol_v3.py`, `src/quantlab/phase6/residual_fixes.py`.
* Commands: `uv run quantlab account init|list|show|positions|ledger|transactions|performance|reconcile`;
  `orders list|show|rejected`; `trades list|export`; `daily plan|run|status|resume|audit|report|history|digest|replay`;
  `scheduler status|doctor|install --dry-run|uninstall --dry-run|log|example`; `attribution daily|account|position`;
  `dashboard paper`; `forward digest`; `forward generate --protocol v3`.
* Existing 9 real 2026-12-29 TRUE_PROSPECTIVE predictions read-only imported into paper accounts; protocol frozen
  2026-12-29 19:47 CST before 2026-12-30 open (continuous eligible). No broker/live orders/real money; no timers
  installed. Real simulated fills and realized forward returns PENDING future data; historical replay/DEMO clearly
  labelled and never counted as forward evidence.
* Skills: `quant-daily-run`, `quant-paper-trading`, `quant-forward-observation`, `quant-account-analysis`,
  `quant-risk-monitor`, `quant-daily-report`, `quant-trading-diagnosis`.

## Phase 7.1 (reliable daily operations, execution parity & observability) quick reference

* Docs: `docs/PHASE7_1_DESIGN.md`, `PHASE7_1_PROGRESS.md`, `PHASE7_1_RESULTS.md`, `PHASE7_1_REVIEW.md`,
  `EXECUTION_PARITY.md`, `DATA_READINESS.md`, `PREDICTION_PUBLISHER.md`, `DAILY_AUTOMATION.md`,
  `SYSTEM_OBSERVABILITY.md`, `BACKUP_RECOVERY.md`, `RUNTIME_EXPORT.md`, `WEB_API_READINESS.md`,
  `docs/runtime/latest.{md,json}`, `daily/`, `forward_summary.json`, `account_summary.json`,
  `health_summary.json`, `dashboard_preview.png`, `screenshots/dashboard_overview_1440.png`.
* Code: `src/quantlab/operations/` (`readiness`, `automation`, `reference`, `parity`, `publisher`,
  `logs`, `health`, `runtime_export`, `backup`, `webapi`, `simdata`, `scheduler_sim`); extensions to
  `paper/{pipeline,signals,track_a,protocol,scheduler,dashboard,oms}`.
* Commands: `quantlab daily run --date auto [--dry-run] [--no-update]`, `daily doctor|resume|status|history`;
  `data readiness [--write]`, `data calendar-check`; `parity run --experiment A|B|C|compare|explain|report`;
  `prediction audit|list|verify|lineage`; `scheduler status|doctor|gate|simulate|install --dry-run|uninstall --dry-run`;
  `health [all|data|forward|paper|scheduler|account]`; `logs list|show|errors`; `trace show`;
  `runtime export|verify|summary|diff`; `backup create|list|verify|restore --dry-run|status`.
* Readiness is per-trading-day/dataset (`READY/PARTIAL/STALE/WAITING_FOR_PROVIDER/DEGRADED/BLOCKED`),
  required indices 000300/000905/000852/932000; incremental update retries/backoff/partial resume/audit.
* Parity compares L1..L10 (raw data → universe → factor → ranking → targets → orders → fills → fees →
  cash/positions → NAV) with an independent reference implementation; OMS releases buy reservations
  before sequential execution and sorts `(SELL first, symbol, order_id)` (before/after parity fix).
* Prediction publisher grades: `LEGACY_V1`, `LEGACY_V2`, `PERSISTENCE_CONFIRMED_V3`, `UNVERIFIED`,
  `INVALID`; bare `frozen_at` is not prospective proof; the original 9 stay `LEGACY_V2`.
* Track A freezes full eligible cross-sections for full-market Rank IC/decay/quantiles/stability; protocol
  frequencies daily/weekly/biweekly/monthly/every_n_trading_days/custom; Track A never forces Track B rebalance.
* Scheduler uses explicit Shanghai→host conversion, stable deployment path, rollback commit, clean-env
  checks and safe same-day skip; 13-step isolated simulation passes; no timer installed.
* Structured JSON logs `artifacts/logs/operations.jsonl` with `trace_id`; health states/metrics;
  reserved metrics exporter interface (no Prometheus/Grafana/ES).
* Runtime export is field-allowlisted and verified (no holdings/tickers/weights/raw bars/secrets/paths/SQLite);
  layers FORWARD_PAPER/HISTORICAL_REPLAY/SYNTHETIC_TEST are explicit. Backups use SQLite online snapshots,
  manifest hashes and isolated restore drills; historical backups are never deleted.
* Production 2026-12-30 real data/fills/returns remain PENDING; historical studies remain EXPLORATORY.

## Phase 8 (read-only web workspace) quick reference

* **Commands:** `uv run quantlab [--data-dir DIR] [--artifacts-dir DIR] web [--port 8787] [--dev] [--demo] [--mode FORWARD_PAPER|HISTORICAL_REPLAY|DEMO] [--replay-window 60d|250d] [--frontend-dir DIR]` (binds `127.0.0.1` only; serves built `web/dist`); `uv run quantlab web doctor [--json]`.
* **Frontend build/dev:** `cd web && npm ci && npm run build` (production, served by FastAPI); `npm run dev` (Vite proxy to `127.0.0.1:8787`, use with `quantlab web --dev`). Checks: `npm run typecheck`, `npm run lint`, `npm test` (Vitest), `npx playwright test` (E2E; real Chrome), `node e2e/perf.mjs`, `node e2e/capture.mjs docs ../docs/screenshots/phase8`.
* **Code:** `src/quantlab/web/` (`app.py`, `config.py`, `dependencies.py`, `sqlite_ro.py`, `cache.py`, `doctor.py`, `schemas/`, `serializers/`, `routers/`, `services/{context,overview,paper,forward,factors,research,experiments,papers,data_center,operations,search,demo}.py`); frontend `web/src/{api,components,charts,pages,state,i18n,lib,styles}`; tests `tests/unit/test_phase8_web.py`, `tests/integration/test_phase8_web_{cli,real}.py`, `tests/phase8_helpers.py`, `web/src/**/*.test.ts(x)`, `web/e2e/app.spec.ts`; benchmark `scripts/benchmark_phase8_web.py`; parity reference `configs/web/parity_reference.json`.
* **Modes (strictly isolated):** `FORWARD_PAPER` (default; real read-only `artifacts/paper/paper.sqlite` + `artifacts/forward/forward.sqlite`), `HISTORICAL_REPLAY` (`artifacts/paper/replay/phase7_{60d|250d}/paper.sqlite`; never forward evidence), `DEMO` (in-memory synthetic `services/demo.py`; never reads production). Every response carries `data_mode`, `data_version`, `query_time` (`Z`), `query_time_cst`, `read_only`; DEMO adds `synthetic_demo: true`.
* **Read-only guarantees:** GET/HEAD/OPTIONS only (writes → 405 `read_only_violation`); no SQL/path endpoints; SQLite `read_only_uri` (`immutable=1` only when `-wal` absent/empty; plain `mode=ro` for unmerged WAL; `PRAGMA query_only=ON`); controlled PDF by registry document ID only inside `artifacts/papers/files`; text sanitisation + CSP; no CORS in production; production DB bytes hash-verified unchanged.
* **Forward counting fix:** `quantlab.operations.runtime_export.count_forward_outcomes` + 9 split metrics (`forward_predictions_total`, `forward_true_prospective`, `forward_backfilled`, `forward_invalid`, `forward_evaluation_records`, `forward_valid_realized_returns`, `forward_pending`, `forward_waiting_for_data`, `forward_failed`); valid realised return requires TRUE_PROSPECTIVE + EVALUATED + finite plausible return + no duplicate conflicts; legacy INSUFFICIENT_DATA/BACKFILLED/INVALID excluded. Production (2026-12-30): 18 predictions, 9 true prospective, 9 backfilled, 9 evaluation records, **0 valid realised returns**, 9 pending, 9 insufficient.
* **Phase 6 primary metric fix:** alphas without explicit `primary_signal_id`/`primary_factor_id` are `PENDING_CONFIRMATION` with `primary_metric: null` (never default first Rank IC metric).
* **UX rules:** default zh + complete en; light/dark/system; red-up/green-down default + switch; risk colours independent; null/missing shown as `—` (never 0), real zero shown as `0.00%`; glyph + text status; dense tabular numerals; URL-persisted tabs/filters/detail IDs; ⌘/Ctrl+K global search; CSV export for positions; time/format helpers in `web/src/lib/format.ts`.
* **Data honesty:** forward cross-section analytics / per-factor rolling IC / factor return correlation / Top-N overlap / neutralisation exposures / annualized metrics with insufficient sample are N/A with explicit reasons; parity is PARTIAL (`60d after-fix L1–L10 PASS`, `250d independent L1–L5 only`, legacy engine NOT full parity); raw parity JSONs are not committed; restore drill not re-executed by web; 2026–12-30 data pending.
* **Docs:** `docs/PHASE8_DESIGN.md`, `PHASE8_PROGRESS.md`, `PHASE8_RESULTS.md` (22 acceptance answers), `PHASE8_REVIEW.md`, `PHASE8_DATA_MAPPING.md`, `WEB_WORKSPACE.md`, `WEB_ARCHITECTURE.md`, `WEB_API.md`, `WEB_USER_GUIDE.md`, `WEB_VISUAL_REVIEW.md`, `WEB_PERFORMANCE.md`, `PHASE8_GALLERY.md`, `docs/screenshots/phase8/`; skill `skills/quant-web-workspace/`.


## Phase 8.3 (AI research assistant & Job Center) quick reference

* **Commands:** `uv run quantlab web [--port 8787]` auto-initializes the assistant runtime and embedded job worker on startup; `uv run quantlab web doctor [--json]`; `uv run quantlab agent doctor [--json] [--require-real]`; `uv run quantlab jobs list|status [job_id] [--json]`; `uv run quantlab forward daily-generate|daily-evaluate|daily-status [--json]`; `uv run python scripts/benchmark_phase83.py [--mode DEMO|FORWARD_PAPER] [--json]`.
* **Execution APIs (separate authenticated layer; hidden from read-only OpenAPI):** `GET /api/v1/auth/bootstrap` issues local session cookie + CSRF token; `GET /api/v1/assistant/agents|tools|metrics`, `GET/POST /assistant/quick-query`, `POST /assistant/context`, `GET/POST/PATCH/DELETE /assistant/sessions[...]`, `POST /assistant/sessions/{id}/messages|stop|regenerate`, `GET /assistant/sessions/{id}/events` (SSE, Last-Event-ID), `GET /assistant/sessions/{id}/tool-calls`, `GET/POST /assistant/research/plans[...]`, `GET/POST /jobs[...]`, `POST /jobs/{id}/cancel|retry`, `GET /jobs/{id}/artifacts/{aid}`, `GET/POST /notifications[...]`. All writes require `X-QuantLab-CSRF`; Host/Origin loopback allow-list; 256 KiB body limit; existing GET API remains strictly read-only (non-safe methods 405).
* **Code:** `src/quantlab/assistant/` (`store`, `security`, `runtime`, `context`, `tools`, `events`, `notifications`, `jobs`, `job_exec`, `research_spec`, `service`), `src/quantlab/web/routers/assistant.py`, `src/quantlab/web/app.py`, `src/quantlab/paper/daily_observation.py`; frontend `web/src/api/assistant.ts`, `state/AssistantState.tsx`, `components/{Markdown,AssistantChat,AssistantPanel,NotificationsBell,AIBriefing}.tsx`, `pages/{JobsPage,AssistantWorkspacePage}.tsx`, `web/e2e/{assistant.spec.ts,capture_phase83.mjs}`. Runtime data under `<artifacts>/web_agent/` (assistant.sqlite, sandbox/, jobs/<job_id>/); daily factor observation under `<artifacts>/paper/daily_observation/`.
* **Agent runtimes:** real Claude Code 2.1.358 in restricted tool-free structured mode (`--restricted --tools "" --strict-mcp-config --output-format stream-json`, `--resume` verified); real Codex CLI 0.180.0 (`exec --json --sandbox read-only --skip-git-repo-check`, `exec resume <id> -c sandbox_mode="read-only"` verified); Mock for DEMO/tests only (never silent fallback); OpenCode reserved/unavailable. Models never get shell/SQL/file tools; only whitelisted QuantLab tool requests validated/executed locally. Never use permission-bypass flags.
* **47 local tools** (account analysis, forward, factor, research, papers, data/ops, controlled research validate/compile/estimate/submit/cancel); permissions READ/ANALYZE/RESEARCH_WRITE (SYSTEM_ADMIN not exposed, FORBIDDEN absent); every invocation audited; secrets/absolute paths scrubbed; research writes create a WAITING_FOR_USER plan requiring explicit approval; default budget 30 configs / 60 min / heavy concurrency 1 / 20 GB.
* **Job Center:** single SQLite queue + embedded worker (heavy concurrency 1), isolated `job_exec` subprocess per job, types AI_ANALYSIS/FACTOR_ANALYSIS/BACKTEST/RESEARCH/PAPER_REPLICATION/AUTONOMOUS_RESEARCH/REPORT_GENERATION; states QUEUED/STARTING/RUNNING/WAITING_FOR_USER/WAITING_FOR_DATA/BLOCKED/SUCCEEDED/FAILED/CANCELLING/CANCELLED/INTERRUPTED; cancellation kills process group; restart recovery requeues recoverable / marks others INTERRUPTED (never success); idempotency + retry.
* **Frontend:** right-side non-modal resizable AI panel (shrinks main content ≥1280px, overlay drawer narrow, Cmd/Ctrl+J), persist across refresh/navigation, context attach/update/remove with page-change banner and mode isolation warning, safe Markdown/KaTeX/code/tables, collapsible tool cards, research plan cards Execute/Modify/Cancel, job progress/results, stop/regenerate/copy/export Markdown; `/assistant` fullscreen workspace; `/jobs` & `/jobs/:id` Job Center primary nav; in-app Notification bell (unread/action, all/unread, mark read/all, click navigate); Overview AI Research Briefing; zh/en, light/dark/system; 21 screenshots `docs/screenshots/phase8_3/`.
* **P0/P1 corrections:** `docs/PHASE8_CORRECTIONS.md`; daily observation legitimately generated 9 TRUE_PROSPECTIVE V3 observations for 2026-12-30 on 2026-12-31 09:14 CST (dv_5d0a2d11d41b, 5,028 eligible); steps 13/14 unchanged; 210 order audit + adj_factor root cause (no fabricated repair); 7 PAPER PnL reconciles exactly to -38,234.21 CNY.
* **Acceptance:** real first-day PnL via Claude Code (3 turns, 20 tool calls) → `docs/acceptance/first_day_pnl_analysis.md`; real research plan + real engine job (`job_20261231014521_131516a4`, ~10.6 s); real job cancel; scenarios 1–15 → `docs/acceptance/natural_language_scenarios.md`; production DB hashes unchanged; tests backend 580 passed/2 skipped, frontend 42, Playwright 24/24, ruff clean.
* **Honest gaps:** Codex shell cannot be fully disabled (read-only sandbox + empty cwd + protocol), Codex item-level streaming; benchmark B001/B002 placeholder on 2026-12-30; attribution NO_PRIOR_DAY; 4 stale adj factors; 23 theoretical fills above day high; historical research EXPLORATORY; some scenario queries return honest gaps.
* **Docs:** `docs/PHASE8_3_DESIGN.md`, `PHASE8_3_PROGRESS.md`, `PHASE8_3_RESULTS.md` (28 acceptance answers), `PHASE8_3_REVIEW.md`, `PHASE8_3_GALLERY.md`, `PHASE8_CORRECTIONS.md`, `AGENT_RUNTIME_AUDIT.md`, `AGENT_ADAPTERS.md`, `AGENT_GATEWAY.md`, `AGENT_CONTEXT.md`, `AGENT_TOOLS.md`, `AGENT_PERMISSIONS.md`, `JOB_CENTER.md`, `NOTIFICATION_CENTER.md`, `AGENT_PERFORMANCE.md`, `AI_ASSISTANT_USER_GUIDE.md`, `docs/acceptance/*`; skill `skills/quant-ai-assistant/`.

## Phase 8.3.1 (paper trading integrity & AI performance) quick reference

* Docs: `docs/PHASE8_3_1_DESIGN.md`, `PHASE8_3_1_RESULTS.md`, `PHASE8_3_1_REVIEW.md`,
  `PHASE8_3_1_GALLERY.md`, `PHASE8_3_1_ACCOUNTING_AUDIT.md`, `PHASE8_3_1_BENCHMARK.md`,
  `PHASE8_3_1_EXECUTION_MODEL.md`, `PHASE8_3_1_PERFORMANCE.md`,
  `PHASE8_3_1_FIRST_DAY_ANALYSIS.md`, `docs/acceptance/phase8_3_1_ai_acceptance.{md,json}`,
  `docs/screenshots/phase8_3_1/` (17 unique screenshots + `_capture_report.json`).
* **Benchmark v2**: `paper/benchmark.py`; matched interval = first-day open→close (account
  built at open), later close→close; standard close-to-close always reported separately;
  B001 PIT equal-weight gross price proxy (missing bars excluded/counted, never 0-filled);
  B002 local index_bars; statuses READY/PARTIAL/MISSING/NOT_TRADING_DAY/WAITING; null + reason
  when unavailable; excess = arithmetic `a−b` and geometric `(1+a)/(1+b)−1`. Production
  ORIGINAL placeholder rows are preserved and shown via read-only derived v2 view
  (`RESTATED_DERIVED_BENCHMARK_VIEW`).
* **Execution v2**: `paper/execution_model.py`; `THEORETICAL_OPEN_V1` legacy rows vs
  `THEORETICAL_OPEN_V2` (reference/execution_price=raw open, execution_notional,
  effective_price/effective_notional, commission/stamp/transfer, slippage_cost/impact_cost,
  total_execution_cost, execution_model_version); slippage/impact embedded once in effective
  price; cash identity `execution_notional ± total_execution_cost`; high/low audit-only never
  clip; copy-only migration (`paper execution-migrate`, dry-run default, refuses in-place
  production apply). V1/V2 isolated first-day replay (`paper execution-audit --replay`)
  proves identical cash/equity/NAV/PnL/fees and separates execution_notional(−slippage) /
  execution-price-above-high (0 vs 23).
* **Independent reconciliation**: `paper/reconciliation.py`; CLI `paper reconcile|audit|
  execution-audit|benchmark-check|execution-migrate` with `--date/--start/--end/--account`,
  Markdown default / `--json` / `--output`, non-zero exit on errors/unavailable benchmark.
  Checks cash+market=equity, equity roll-forward, cash/position rebuild from raw trades/
  ledger, fee/ledger consistency, duplicates, future-dated/PIT rows, attribution sum,
  benchmark interval/status. Production 2026-12-30: 9/9 PASS, 0 errors, 9 preserved-
  placeholder warnings.
* **Attribution v2**: first-day `FIRST_DAY_OPEN_BUILD` (overnight 0, intraday close−open,
  slippage/impact/commission/stamp/transfer/corporate action/residual mutually exclusive;
  missing bars → PARTIAL with residual); subsequent days granular; benchmark-relative view
  non-additive; ORIGINAL `NO_PRIOR_DAY` rows preserved, Web derives v2 read-only. P005 exact
  ledger equity **1,005,581.59** (old 1,005,581.18 differed by 0.41).
* **AI performance**: compact tool catalog; data-version+context-keyed tool result cache
  (READ/ANALYZE, TTL 30 s, still audited); bounded parallel READ/ANALYZE tool batches
  (≤3, batch JSON `quantlab_tool_requests`); `timings.breakdown` (request/queue/runtime
  startup/model first event+text/tool wall/per-tool/model runtime recorded only/response
  finalize/total/rounds); UI elapsed/current step/completed steps/cache badge/data
  provenance strip. Real 8-question acceptance n=8 all READY: first event p50 166 ms,
  first visible p50 12.3 s (p95 56.5 s), e2e p50 27.3 s (p95 62.9 s); external model is
  bottleneck (p95 targets not met; disclosed).
* **Web**: compact benchmark/accounting strip on Overview/Paper/Account Detail; benchmark/
  excess columns; Trades execution audit strip + V2 columns + click-row detail; granular
  attribution/cost breakdown/benchmark-relative; independent recon panel; DEMO
  `SYNTHETIC_DEMO` vs FORWARD_PAPER `READY/PASS` distinct; visual QA 390/1280/1440/1920,
  zh/en, light/dark, 17 unique screenshots / 46 assertions.
* **Protection**: production paper/forward DB hashes unchanged; no migration applied; no
  production predictions/accounts/observations modified; temp-copy read-only servers for
  real screenshots; no broker/live orders/timers. Tests: backend 606 passed/2 skipped,
  ruff clean; frontend 50 Vitest/28 Playwright; `tests/unit/test_phase8_3_1_integrity.py`.


## Phase 8.3.2 (runtime consistency, deployment & daily operations) quick reference

* Commands: `uv run quantlab ops version|doctor|status|verify|deploy [--dry-run|--apply]|restart|rollback|snapshot-previous [--json]` (read-only paths create no dirs; deterministic content-hashed releases + idempotent no-op; clean-tree check, frontend build, isolated candidate smoke, active-job recheck, graceful QuantLab-only stop, verify, rollback to preserved release; rollback/restart refuse active jobs/daily lock; first unmanaged deploy needs `snapshot-previous --commit <rev> --frontend-dist <dist> --apply` or `--accept-no-rollback`; never git pull/reset); `uv run quantlab ops scheduler status|install|uninstall|enable|disable|logs` (dry-run default; `--apply` requires `QUANTLAB_ALLOW_TIMER_INSTALL=1`; validated label; timeout_minutes enforced); `uv run quantlab ops forward-summary|benchmark|manifest`; `uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json`.
* Code: `src/quantlab/operations/{runtime_identity,deployment,benchmark_authority,forward_summary,run_manifest}.py`, `web/services/ops.py`, `/api/v1/ops/*`, `web/components/OpsPanels.tsx`, `scripts/phase83_2_ai_acceptance.py`, `web/e2e/capture_phase832.mjs`.
* Docs: `docs/PHASE8_3_2_{DESIGN,RESULTS,REVIEW,GALLERY}.md`, `docs/RUNTIME_OPERATIONS.md`, `docs/acceptance/phase8_3_2_ai_acceptance.{md,json}`, `docs/screenshots/phase8_3_2/`.
* Review rounds: A/B/D/C P0+P1 fixes implemented, round-2 fixes verified, round-3 B/C/D PASS and A wall-clock test fixed (deterministic scheduler now injection) (eager identity, read-only paths, rollback/restart active-job guards, snapshot-previous first-deploy rollback, Overview derived KPIs, PAPER restatement contract, reconciliation accounting-vs-benchmark-restatement classification, clickable status reasons, coalesced cold caches, AI acceptance re-run on clean final deploy).
* Production 8787 untouched in development; final deploy pending coordinator (first deploy: `ops snapshot-previous --commit 9001082 --frontend-dist "$HOME/quantlab/web/dist" --apply`); scheduler remains NOT_INSTALLED/NOT_ENABLED; production DB bytes unchanged; real 2026-12-31 reconciliation ERROR is truthful (11 benchmark-restatement errors, 0 accounting errors; `accounting_ok=true`, `publishable_absolute=true`, `excess_publishable=false`). Runtime identity captured eagerly at startup (dirty-at-start → RESTART_REQUIRED).

## Phase 8.4.1 (agent-native quant research) quick reference

* **Method:** real low-volatility baseline executed on base `376949b` and committed before
  any platform/Skill change (`docs/PHASE8_4_1_BASELINE_PROTOCOL.md`,
  `docs/research/phase8_4_1_baseline_low_volatility.md`,
  `docs/research/phase8_4_1_baseline_metrics.json`,
  `configs/research/phase8_4_1/baseline_low_vol.{yaml,protocol.yaml}`), then capability
  audit + thin generic wrappers + composable Skills.
* **Docs:** `docs/PHASE8_4_1_CAPABILITY_AUDIT.md`, `PHASE8_4_1_DESIGN.md`,
  `PHASE8_4_1_RESULTS.md`, `PHASE8_4_1_REVIEW.md` (self-review only; independent
  acceptance A/B/C integrated; independent reviews A–D at cf32e6a FIX REQUIRED, fixes applied, re-review pending coordinator), `AGENT_RESEARCH_GUIDE.md`, `AGENT_TOOL_CATALOG.md`.
* **Code:** `src/quantlab/lab/` (`workspace`, `catalog`, `factor_tools`,
  `backtest_tools`, `experiment_tools`, `report_tools`, `quality_tools`, `doctor`, `cli`);
  CLI wiring in `src/quantlab/cli.py`; 23 additional descriptors in `agent/tools.py`
  (Phase 8.4.1; Phase 8.4.2 adds 13 more → 79 total descriptors).
* **Commands:** `quantlab doctor [--json]`; `quantlab data catalog|describe|quality [--json]`;
  `quantlab factor evaluate|neutralize|correlate [--json]`;
  `quantlab lab workspace init|show`;
  `quantlab lab backtest run|status|results|compare`;
  `quantlab lab experiment create|fail|list|show|compare|reproduce|import-study`;
  `quantlab lab report generate|inspect|export`;
  `quantlab lab quality validate|audit|bias-check`. All support `--json` envelopes with
  `status/run_id/data_version/metrics/warnings/artifacts/next_actions`.
* **Skills:** `skills/quantlab/SKILL.md` router + `references/{data-discovery,factor-research,
  backtesting,experiment-management,research-validation,research-report}.md`; existing
  `quant-*` skills point to the new path.
* **Isolation:** `artifacts/research/<research_id>/{manifest.json,hypothesis.md,code,
  configs,runs,metrics,reports,logs,experiments}`; directory isolation only, NOT an OS
  sandbox. Formal data/paper/forward DBs and completed experiments stay read-only.
* **Baseline headline (EXPLORATORY 2016-2025, dv_3d1780008440):** RankIC 20d -0.0595
  (HAC t -7.60), full-control -0.0384 (t -9.09); primary weekly Top30 20d low-vol
  cumulative -35.89%, Sharpe -0.307, costs 297,758 CNY, turnover 35.55x; theoretical EW
  +56.93%, CSI500 -1.97%; H1/H2 statistically supported, H3 NOT supported; quality gate
  FAIL (survivorship, delisting). Data gaps unchanged/disclosed.
* **Tests:** `tests/unit/test_phase8_4_1_lab.py`, `tests/integration/test_phase8_4_1_cli.py`
  (synthetic TEST DATA; includes documented Skill example execution). Frontend untouched.
* **Independent acceptance integrated (Post-8.4.1):** coordinator-run fresh sessions
  A/B/C preserved under `docs/research/phase8_4_1/`; `docs/PHASE8_4_1_RESULTS.md` has
  Before/After measured tables + 10 final answers. Acceptance-driven generic fixes:
  reproduction evidence ingestion in `lab quality validate|audit|bias-check`
  (`--reproduce-evidence` plus auto-discovery; canonical records written by
  `reproduce_research`), matched-random report key disambiguation + exact duplicate
  benchmark E_INVALID_SPEC, sub-period index benchmark `by_period` in
  `lab backtest results`, cost component fields/policy (null never zero-filled),
  `--output` coverage, benchmark `operator describe`, control-syntax normalization,
  and Spec V2 `rebalance: every_n` (`--rebalance-every-n`). Known gaps remain: real
  data gaps (gate FAIL survivorship/delisting), style/risk exposures & attribution
  collinearity, nav_series normalization vs headline, tradable EW FAIL flag, directory
  isolation not OS sandbox, timeout/memory not hard-enforced. Independent reviews A–D at cf32e6a returned FIX REQUIRED; fixes applied; re-review pending coordinator.


## Phase 8.4.2 (agent-generated factors & controlled research execution) quick reference

* **Generic custom factor SDK (no core edits):** workspace-scoped research factor assets under
  `artifacts/research/<research_id>/factors/<factor_id>/` with `metadata.yaml` + `factor.py`
  (Python `CustomFactor.compute(data, context)`) or declarative expression; versioned immutable
  snapshots (`code_hash`/`metadata_hash`/`content_hash`), `versions/`, `diff`, `restore`,
  tests/reference, values parquet, runs/reproductions/lifecycle. Custom factors never enter the
  built-in `FactorRegistry`, paper trading or formal strategy library.
* **Commands:** `quantlab research workspace create|inspect`; `quantlab factor init|register|test|
  run|inspect|versions|diff|restore|reproduce`; `quantlab factor validate` (unified when
  `--unified`/`--research-id`/`--factor-id`, legacy expression complexity check unchanged);
  `quantlab research execution backends|approve|list|status|cancel`. All `--json` envelopes with
  stable error codes (`E_APPROVAL_REQUIRED`, `E_FACTOR_VERSION_CONFLICT`, `E_EXECUTION_BUSY`, ...).
* **Execution backends (honest):** `TrustedSubprocessBackend` runs only explicitly approved code
  (approval bound to code/metadata/aux hashes + approver + review hash; no auto-approval/bypass);
  `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`; enforces wall timeout, RLIMIT_CPU,
  RLIMIT_FSIZE, approximate RSS-poll kill, single-task lock, sanitized env, process-group cleanup;
  filesystem/network NOT enforced (`tmp_quota_not_enforced`; lock acquired before PIT slice write,
  input `.npy` cleaned on every exit incl. `E_EXECUTION_BUSY`). `IsolatedContainerBackend`
  (Docker/Podman hardened builder mounting work dir `/code:ro` + `--code /code/<file>`, same
  flags in test mode, RUNNING record/cancel, minimal `docker/Dockerfile.research`, live probe) is
  **UNAVAILABLE** on this host (no daemon/machine/VM) with install instructions — never silently
  falls back; **approval is required for Python on every backend** (fail-closed; unapproved
  container returns `APPROVAL_REQUIRED`; approval is procedural, not cryptographic). Workspace
  tests/reference must match the registered version snapshot (`E_FACTOR_CONTENT_MISMATCH`).
  Factor-compute default limits 4 CPU / 8192 MB / 900 s / concurrency 1 / 512 MB output; full
  backtest engine is NOT capped at 8 GiB (baseline peak ~8297 MB; separate 32 GiB reference profile).
* **Validation (`factor validate`):** **18 checks expression / 19 Python** (adds advisory
  `static_safety_scan`, NOT a sandbox) PASS/WARN/FAIL/SKIP with samples/diffs: metadata,
  code/dependency hash, input fields, output schema, time index, NaN/Inf, coverage, constant,
  extremes, missing-value (NaN injection), window boundary (short history), repeat determinism,
  symbol permutation, finite-support-aware 3-way truncation (full vs truncated vs
  future-perturbed cutoffs; min finite overlap=10; no cutoff → FAIL "NOT verified"),
  future perturbation, duplicate heuristic vs built-ins (mean cross-sectional rank correlation
  on a finite-rich sample; non-blocking WARN policy), optional independent reference
  (missing/stub/unapproved = non-blocking WARN; reuse/mismatch FAIL), resource limits
  (optional reference excluded from limits FAIL). No vacuous PASS on all-NaN/disjoint arrays;
  samples chosen from finite support. Executed evidence is append-only immutable
  (`validation_records/`; `validation.json` = first executed validation, no registration
  placeholder, legacy null upgraded once, non-null never overwritten); blocked preflight
  (`APPROVAL_REQUIRED`/`UNAVAILABLE`/`CONTENT_MISMATCH`) is ephemeral with status-specific
  `next_actions`; absent optional tests/reference are not a mismatch, present-but-changed/
  extra auxiliary files give `E_FACTOR_CONTENT_MISMATCH` consistently.
  Lifecycle DRAFT→VALIDATING→VALIDATED→RESEARCHED (VALIDATING recorded at start; failure
  reason event; REJECTED/ARCHIVED SDK-only); RESEARCHED ≠ alpha verdict. `factor restore`
  restores snapshotted `metadata.yaml`/`factor.py`/`tests/*`; version ordering is semantic
  (`1.10.0 > 1.9.0`).
* **Data boundary:** factor code receives only declared PIT fields, calendar up to requested `end`
  (no label buffer, no forward returns, `labels_included=false`), eligibility mask, parameters,
  data_version; labels/evaluation run separately in platform analytics.
* **Web (read-only, minimal):** `/api/v1/factors` + `/api/v1/factors/{id}` include custom research
  factor rows/detail (source badge, Python definition, version, validation status/failed reasons,
  runs/resource usage/isolation claim, experiments, reproduction, report path); FactorDetailPage
  custom panel; no Web IDE/chat/shell; GET-only and artifact bytes unchanged.
* **Skills:** `skills/custom-factor-development/SKILL.md` (+ `references/sdk.md`,
  `references/workflow.md`, `examples/example_trailing_zscore.py`), `skills/research-execution/SKILL.md`
  (+ `references/approval_and_limits.md`), `skills/factor-validation/SKILL.md` (+ `references/checks.md`);
  `skills/quantlab/SKILL.md` router updated.
* **Code:** `src/quantlab/lab/{custom_factor,research_data,custom_factor_runner,research_execution,
  factor_validation,custom_factor_tools,cli_custom}.py`; additive edits to
  `lab/{cli,workspace,factor_tools,experiment_tools}.py`, `cli.py`, `agent/tools.py`,
  `web/services/factors.py`, `web/src/pages/{FactorDetailPage,AlphaLibraryPage}.tsx`, i18n.
* **Docs/tests:** `docs/PHASE8_4_2_{EXTENSION_AUDIT,DESIGN,RESULTS,REVIEW,CORRECTIONS}.md`,
  `docs/CUSTOM_FACTOR_SDK.md`, `docs/RESEARCH_EXECUTION.md`, `docs/RESEARCH_ISOLATION.md`;
  `tests/unit/test_phase8_4_2_custom_factors.py`, `tests/unit/test_phase8_4_2_backtest_integration.py`,
  `tests/unit/test_phase8_4_2_web.py`, `tests/integration/test_phase8_4_2_cli.py` (synthetic TEST
  DATA only). Independent acceptance A–D completed (fresh agents; see RESULTS §9 /
  `docs/research/phase8_4_2/`; report corrections in `PHASE8_4_2_CORRECTIONS.md`); independent
  reviews round 1 A–D completed at `a05d30b` (FIX REQUIRED, 0 P0) and all P1 + feasible P2
  findings fixed on this branch (per-finding disposition in `docs/PHASE8_4_2_REVIEW.md`); honest
  gaps: OS container backend UNAVAILABLE/unverified on this host, arbitrary untrusted Python
  disabled, trusted subprocess not an OS sandbox, approval procedural, `tmp_mb` not enforced on
  trusted backend, custom factors never auto-promote to paper trading/formal strategy library.
  13 additional Phase 8.4.2 agent tool descriptors (79 total); `factor versions/diff/restore`
  and `research execution list` are CLI-only. Quantile analytics label the actual horizon and
  report non-overlapping horizon-aligned period metrics (not weekly portfolio returns) when
  `horizon_days > signal_spacing_days` (e.g. 20d at weekly signals). Portfolio backtest integration: validated custom factors
  drive the existing generic Spec V2 engine through frozen values (`lab backtest run --custom-factor
  --factor-research-id <rid> --factor-id <fid> --factor-run-id <run_id> --research-id <study> ...`,
  `--robustness`, `--variations`) with PIT/neutralization/costs/EW+CSI500+random benchmarks,
  immutable experiment lineage, report provenance and full recomputation reproduction
  (`research reproduce --id <study> --mode full`).

### P1 fixes from independent acceptance A/D evidence (Phase 8.4.2)
- `factor test` stages the approved workspace `tests/reference.py` read-only as `reference.py` (plus test file/factor.py) and approval matching covers all auxiliary hashes (test + reference); container test mode sets `PYTHONPATH=/work:/opt/quantlab/src`. Workspace tests may `from reference import compute_reference`; changing reference/test invalidates approval until re-approved.
- `duplicate_factor` validation is a **non-blocking informational WARN** with full evidence and policy `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE` (exact built-in replicas such as Amihud 20d validate PASS with warnings); critical checks still FAIL/block. Validation warnings + `duplicate_factor_evidence` are retained in `validation.json` and propagated into backtest external-factor lineage, report `external_factor_provenance`, and immutable experiment records.
- `lab backtest run` preflights spec immutability (read-only) before touching workspace config/registry: rejected changed-spec runs record only a FAILED experiment (`[code=E_SPEC_IMMUTABLE]`) and leave working config/report/registry untouched. Variation overrides are generic: `transformations: []` (or nested mappings) replace the effective transformation list, remap signals to the input feature when a transform output is removed, compute effective per-experiment signal arrays, and record distinct `config_hash`/`effective_spec_hash`/`effective_transformations` in report and experiment lineage.
