# Phase 8.4.1 — Results (implementation checkpoint; independent acceptance pending)

Branch: `siyu618/phase8-4-1-agent-native-research` (base `376949b`). No merge to main.
All 2016–2025 research results are EXPLORATORY historical sample results.

## 1. Stage 1 baseline (executed before any platform/Skill change)

Protocol frozen in commit `c7fe52a`; baseline evidence committed `16ce59e`.
Full report: `docs/research/phase8_4_1_baseline_low_volatility.md`; compact metrics:
`docs/research/phase8_4_1_baseline_metrics.json`; config:
`configs/research/phase8_4_1/baseline_low_vol.yaml`.

Measured baseline (data_version `dv_3d1780008440`, 2016-01-01..2025-12-31, 21 V2
experiments, 195.05 s, peak 8,297 MB, plan_hash `1eb10da09b968c29`):

| Metric (primary 20d low-vol Top30 weekly, next-open, costs) | Value |
|---|---:|
| Rank IC 5d raw / cap / industry / liquidity / full | -0.0595 / -0.0628 / -0.0568 / -0.0410 / -0.0384 |
| Rank IC HAC t raw / full | -7.60 / -9.09 |
| Cumulative return (baseline) | **-35.89%** |
| Annualized return / vol / Sharpe / max drawdown | -4.51% / 12.48% / -0.307 / -53.41% |
| Costs / annualized turnover / trades | 297,758 CNY / 35.55x / 14,135 |
| Theoretical all-market EW cumulative / Sharpe | +56.93% / 0.314 |
| CSI500 price index cumulative / Sharpe | -1.97% / 0.104 |
| Random Top30 seed0 / matched random / high-vol control | -68.16% / -37.66% / -97.17% |
| BH-FDR IC tests | 15/15 significant q<=0.05 (highly correlated variants) |
| Quality gate / truncation test | FAIL (survivorship, delisting) / PASS (max diff 0) |
| Conclusions | H1/H2 statistically supported; H3 NOT supported for frozen primary (net loss/underperformance, cost+turnover driven); longer windows better absolute but post-hoc, still below EW; all exploratory |

Real baseline friction (18 items, classes A–G) is recorded in the baseline report and
mapped to fixes in `docs/PHASE8_4_1_CAPABILITY_AUDIT.md`.

## 2. Generic capabilities implemented (Stage 3)

Thin wrappers over existing engines (details `docs/PHASE8_4_1_DESIGN.md`):
- `quantlab doctor --json`; `data catalog|describe|quality`.
- `factor evaluate|neutralize|correlate` for arbitrary safe expressions + PIT controls.
- `lab backtest run|status|results|compare` (expression or Spec V2 YAML; next-open,
  costs, benchmarks, capacity, quality gate; experiment ingestion).
- `lab experiment create|fail|list|show|compare|reproduce|import-study` (immutable
  records + existing Run Manifest mirror).
- `lab report generate|inspect|export` (compact inspect; explicit `--full`).
- `lab quality validate|audit|bias-check` (machine-readable findings).
- `lab workspace init|show` (`artifacts/research/<id>/` scaffold + path guards).
- `capabilities --json` `agent_native_research` map; `tools list` 66 descriptors (was 43).

## 3. Skills (Stage 4)

- `skills/quantlab/SKILL.md` router + `references/{data-discovery,factor-research,
  backtesting,experiment-management,research-validation,research-report}.md`.
- Existing `quant-*` skills and `_shared/research-agent-core.md` updated with pointers
  (no duplicate workflows; no research conclusions in Skills; Claude/Codex compatible).
- Documented smoke examples are executed by an integration test on synthetic TEST DATA.

## 4. Measured verification (real + synthetic)

Real warehouse smoke (data_dir `$HOME/quantlab/data`, worktree isolated
artifacts):
- `quantlab doctor --json`: 11 checks, 0 failed, 1 warning (217 recorded gaps),
  data_version `dv_3d1780008440`.
- `quantlab data catalog --json`: 19 datasets, 217 gaps, schema columns/PK/partitions.
- `quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' --start
  2024-01-01 --end 2024-12-31 --decay-horizons 1,5 --check-lookahead --json`: 4.3 s,
  coverage 0.9963, RankIC -0.0663 (HAC t -2.33, 51 weekly dates), truncation PASS
  (max diff 2.46e-15).
- `quantlab factor neutralize --expression 'rolling_std(daily_return, 20)' --controls
  cap,industry,liquidity --start 2024-01-01 --end 2024-12-31`: RankIC -0.0672 (t -3.81).
- `quantlab factor correlate --expressions 'rolling_std(daily_return, 20);
  rolling_std(daily_return, 60)' --start 2024-01-01 --end 2024-12-31`: mean rank
  correlation 0.814 across 52 dates.
- `quantlab lab backtest run --expression 'rolling_std(daily_return, 20)'
  --research-id phase8_4_1_lab_smoke --start 2024-01-01 --end 2024-06-30 --top-n 10
  --benchmarks theoretical_equal_weight --warmup-days 200 --json`: completed in 10.3 s
  wall (engine 8.6 s), 1 experiment ingested, headline cumulative +5.28%, Sharpe 1.005,
  maxDD -6.09%, cost 26,095 CNY, quality gate FAIL (survivorship/delisting),
  truncation/look-ahead PASS.
- Existing baseline study ingested read-only via `lab experiment import-study --id
  phase8_4_1_baseline_low_vol`: 21 experiment records; `lab quality audit` reproduces
  gate findings (PASS 13 / FAIL 2 / INCONCLUSIVE 1 / WARN 10; critical FAIL
  survivorship); `lab report inspect` returns compact headline/gate without 2.65 MB dump.

Automated tests:
- New: `tests/unit/test_phase8_4_1_lab.py` (3 tests), `tests/integration/test_phase8_4_1_cli.py`
  (4 tests) covering envelopes, data version consistency, factor correctness (negation
  sign flip, determinism), PIT neutralization/data-gap behavior, look-ahead truncation,
  workspace isolation/immutability, experiment CRUD/failure/reproduction, backtest
  results/compare, report inspect/export/generate, quality findings, skill example
  execution, historical availability.
- Full backend suite: `685 tests collected` → **683 passed, 2 skipped** (baseline 676
  passed/2 skipped + 7 new tests), `uv run ruff check .` clean. Frontend was not touched
  (no Web changes), so Vitest/Playwright/build were not rerun this phase.

## 5. Before vs After capability comparison (measured only)

| Candidate / dimension | Before (baseline, measured) | After capabilities (measured) | Independent fresh-Agent acceptance |
|---|---|---|---|
| Discovery preflight | No top-level doctor; ~18 source/doc/help lookups needed (friction log 1,2,4,16) | `doctor --json` 11 checks 0 fail / 1 warning; `capabilities`/`tools` maps (66 tools) | **UNKNOWN / pending coordinator sessions A/B/C** |
| Data discovery | `data inspect` n_files only; must combine status/coverage/query/source | `data catalog` 19 datasets schema+coverage+gaps; `describe` schema/PK/limitations; `quality` compact | **UNKNOWN / pending** |
| Arbitrary factor eval + lookahead | Only via Spec V2 YAML authoring; `factor analyze` 281 KB JSON & stale neutralization note | `factor evaluate` compact envelope (+ check-lookahead PASS 2.46e-15); `neutralize`; `correlate` | **UNKNOWN / pending** |
| Generic backtest | require docs/source for Spec V2; 21 experiment table hidden in JSON; 2.65 MB report | `lab backtest run` expression→COMPLETED 10.3 s smoke; compact results; 21 baseline experiments importable + auditable | **UNKNOWN / pending** |
| Experiment management | study-level only; no failure record schema | immutable records + Run Manifest mirror; failed attempt recorded on bad data version (CLI test) | **UNKNOWN / pending** |
| Quality validation | gate only inside run; no standalone audit CLI | `lab quality audit` findings PASS/WARN/FAIL/INCONCLUSIVE for 26 checks on baseline; validate valid | **UNKNOWN / pending** |
| Baseline research metrics | -35.89% cum, -4.51% ann, Sharpe -0.307, RankIC -0.0595 (t -7.60), costs 297.8k, 195.05 s / 8,297 MB | Same baseline reproduced artifacts unchanged; not re-run with new tools (no post-hoc cherry-pick) | **UNKNOWN / pending** |
| Fresh-Agent task completion/accuracy/time/context | Not measured in a fresh independent context (this worker saw entire source during implementation) | Not measured independently | **UNKNOWN / will be filled by coordinator after fresh A/B/C sessions; not fabricated here** |

## 6. Known gaps

See `docs/PHASE8_4_1_CAPABILITY_AUDIT.md` §Honest remaining gaps:
directory isolation ≠ OS sandbox; `timeout_seconds`/`memory_budget_mb` not hard
enforced; real data gaps (ST SH/BJ unknown, suspension/limit history missing, delisted
float estimated, no calibrated impact); baseline gate FAIL survivorship/delisting and
reproducibility INCONCLUSIVE; independent acceptance sessions not run here.
