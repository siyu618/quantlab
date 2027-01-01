# Phase 8.4.1 — Capability Audit (grounded in the real baseline run)

Audit basis: Stage 1 baseline executed on base commit `376949b` **before** any
platform/Skill changes (protocol frozen `c7fe52a`, evidence `16ce59e`:
`docs/research/phase8_4_1_baseline_low_volatility.md`,
`docs/research/phase8_4_1_baseline_metrics.json`). Friction IDs refer to the
baseline friction log. "Implemented" = generic capability added in this phase
(thin wrapper over existing engines, no task-specific logic).

Priority: P0 = fresh Agent cannot reliably complete research without it;
P1 = major friction/ambiguity; P2 = convenience/discoverability.

## Capability matrix

| Capability | Existing implementation (base `376949b`) | Agent discoverability | CLI support | Python API support | Skill support | Machine-readable output | Reproducibility | Data availability | Gap | Priority | Proposed fix / status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Environment/capability diagnostics | `ops doctor`, `web doctor`, `agent doctor`, `daily doctor` separately | Poor: no single top-level `doctor`; 50+ commands in help (friction 1) | Partial per subsystem | Partial | Scattered | Per-subsystem JSON | n/a | n/a | One read-only preflight | P0 | **Implemented** `quantlab doctor [--json]` → checks data dir/version/datasets/gaps/isolation/writability/operators/factors/tools + next_actions |
| Capability/operator discovery | `capabilities --json`, `operator list/describe/search/examples`, `tools list/describe` | Good once found; not linked to workflow | Yes | Yes (operators) | Spread in old Phase 4 skills | Yes | Yes | n/a | Link to agent-native entry/workflow; add new tools | P1 | **Implemented**: `capabilities` adds `agent_native_research` command map; `tools list` adds 23 descriptors (66 total) |
| Data catalog (schema/columns/ranges/symbols/sources/version/gaps) | `data status/coverage/inspect/audit/readiness` (scattered; `inspect` only presence/n_files; friction 2) | Poor: wrong command choice, heavy outputs | Partial | Partial (audit/status modules) | `quant-data` old, broad | Legacy JSON varies | Data version in outputs | Yes | Unified compact catalog | P0 | **Implemented** `data catalog [--json]`, `data describe --dataset <name> [--json]`, `data quality [--json]` (reuses status/audit/schemas; no raw rows) |
| Data quality/availability summary | `data audit` full 3k-line JSON; `data validate`; `readiness` | Medium; audit heavy/context-costly | Yes | Yes (`collect_report`) | `quant-data`/`quant-data-audit` | Yes but huge | Yes | Yes | Compact quality summary w/ limitations | P1 | **Implemented** `data quality --json` (compact completeness/quality/tri-state/gaps/issues) |
| PIT universe checks | `universe show/stats/audit`, V2 universe filters | Medium; verbose rows, research-mode warnings (friction 17) | Yes | Yes | `quant-low-liquidity`/old skills | Yes | Yes | Tri-state ST/suspension/limit gaps | Explicit gap reporting in research flow | P1 | Catalog `known_limitations` + quality tri-state; V2 reports exclusion reasons; remaining: verbose `universe show` (not changed) |
| Registered factor discovery | `factor list/show/describe` | Easy to find; `list --json` is large (friction 3) | Yes | Yes | `quant-factor` | Yes | Yes | Factors built-in | Large output; no generic arbitrary expression | P1 | Left list unchanged; new `factor evaluate/neutralize/correlate` accepts registered factors via `--factor` or `existing_factor(...)` |
| Arbitrary factor expression evaluation | Only via authoring a Spec V2 YAML + `research run`; `factor validate` parses expressions (friction 4, 6, 16) | Poor for quick research | Generic expression unsupported directly | Expression engine exists (`engine.expressions`, executor) | None specific | V2 report huge | V2 plan hash | Warehouse + PIT controls | Standalone expression evaluation | P0 | **Implemented** `factor evaluate --expression|--factor` → coverage/missing, IC/RankIC/ICIR/HAC, decay, quantiles, turnover, look-ahead check, JSON envelope |
| Factor neutralization (size/industry/liquidity) | Only Spec V2 `transformations`; `factor analyze` wrongly claims cap/industry unavailable (friction 5) | Poor/contradictory | No direct CLI | `neutralize_arrays` exists | None | V2 only | Deterministic | PIT industry CSRC, float-cap overlay (estimated delisted) | Generic PIT neutralization CLI | P0 | **Implemented** `factor neutralize --expression/--factor --controls cap,float_cap,industry,liquidity`; explicit unavailable/zero-coverage warnings; never backfills current classification |
| Factor correlation | Registered `factor correlation` only; no arbitrary expression/factor pair (friction 7) | Medium | Registered only | Yes partial | old phases | Yes (legacy) | Yes | Yes | Generic expression correlation | P1 | **Implemented** `factor correlate --expressions 'a;b' --factors f1,f2` (Pearson + rank matrix by date) |
| Factor analysis richness (IC decay/turnover/quantiles) | `factor analyze` registered factors (281 KB JSON incl. frames, friction 3); V2 analytics | Medium; context-heavy | Yes but verbose | Yes | Old `quant-factor` | Legacy JSON | Yes | Yes | Compact envelope + arbitrary expression | P1 | **Implemented** in `factor evaluate` compact JSON (no frames) |
| Generic backtest run | `backtest run` single-asset/Phase 2 config only; V2 via `research run --config` after reading docs (friction 8, 16) | Poor for new agent | `research run` generic | Yes (`registry.run_registered`) | Old workflows | V2 summary + multi-MB report | plan/spec/data hashes, truncation test | Yes | Unified run from expression or YAML + records | P0 | **Implemented** `lab backtest run --expression ... | --config <spec_v2.yaml>` → validate/register/execute/ingest; writes workspace; next-open/costs/benchmarks/quality gate; no paper accounts |
| Backtest status/results/compare | `research status`, `backtest list/show/compare` (do not see V2); 21 experiment metrics only in `experiments.json`/report (friction 8) | Poor | Study-level only | Yes registry | None | Yes/partial | Yes | Yes | Compact result/compare views | P0 | **Implemented** `lab backtest status|results|compare` (compact headline/benchmarks/experiment table/diffs; full report never dumped) |
| Experiment record fields + retention of failures | Immutable V2 runs/experiments.json; Run Manifest (`operations.run_manifest`) for some ops; no generic experiment CRUD; failed schema undefined (friction 9) | Poor | No generic CRUD | Registry + run manifest | None | Yes | Hashes recorded | Yes | CRUD + failure + diffs | P0 | **Implemented** `lab experiment create|fail|list|show|compare|import-study` storing immutable records under workspace + existing Run Manifest mirror; all required fields present (missing listed in warnings) |
| Experiment reproduction | `research reproduce` (study-level; classification) | Medium | Yes | Yes | `quant-research` | Yes | Cache/report/full classes | Yes | Experiment-level reproduce | P1 | **Implemented** `lab experiment reproduce <id>` delegates registered study reproduce or verifies recorded artifacts (clearly labelled presence check) |
| Report generation | `research report`, `report generate` (Plotly backtest HTML); deterministic V2 report | Medium | Yes | Yes | `quant-report` | Yes | Deterministic | Yes | Unified lab report entry | P1 | **Implemented** `lab report generate` (delegates deterministic generator) |
| Report inspection/export | None: `report.json` 2.65 MB for baseline (friction 10) | Poor/context risk | No | Files only | None | Report JSON huge | Regeneration deterministic | Yes | Compact inspect/export | P0 | **Implemented** `lab report inspect` (compact; `--section`) + `lab report export --format markdown|html|json|all` (compact JSON default; `--full` explicit) |
| Research validation | `research validate` is Spec schema validation; workspace/hypothesis/fields validation absent (friction 11) | Partial | Schema only | Yes | None | Yes | Yes | Yes | Structural validation of study/workspace | P1 | **Implemented** `lab quality validate --id <id>` |
| Research quality/bias audit | V2 quality gate inside run/report; `audit universe|factor|strategy`; no standalone generic research audit (friction 11) | Poor | No generic | Partial | `quant-research-review` (manual) | V2 gate JSON | Evidence hashes | Yes | Machine-readable findings | P0 | **Implemented** `lab quality audit|bias-check --id <id>` (look-ahead, survivorship, data version, split/OOS, multiple testing, failed experiments, synthetic-as-real, forward tuning, reproducibility, costs/benchmark/delisting gates) |
| Research workspace isolation | None; artifacts written directly under phase4_1; convention-only protection of formal DBs (friction 12, 18) | None | None | None | None | n/a | n/a | n/a | Workspace scaffold + guards | P0 | **Implemented** `lab workspace init|show`, `artifacts/research/<id>/{manifest.json,hypothesis.md,code,configs,runs,metrics,reports,logs,experiments}`; path guards reject traversal/reserved names/artifacts==data; documented NOT OS sandbox |
| Resource/time limits on research jobs | V2 `resources.max_experiments/max_total_backtests` budget enforced; `timeout_seconds`/`memory_budget_mb` recorded but not enforced by executor | Poor | Partial | Partial | None | Yes | Budget errors explicit | n/a | Enforce time/memory limits | P1 | **Remaining gap** (documented; budget limit enforced; OS limits delegated to operator) |
| Research scripts cannot auto-modify platform source | No code-level guard (only conventions; friction 18) | None | None | None | None | n/a | n/a | n/a | Real sandbox | P2 | **Remaining gap**: directory isolation only; explicitly documented as NOT OS-level security sandbox; controlled operators only |
| Generic Skill entry/router | Many long Phase-specific `quant-*` skills; no short composable agent-native router (friction 15) | Poor for fresh agent | n/a | n/a | Yes after rewrite | n/a | n/a | n/a | Short router + 6 references + updated old skills | P0 | **Implemented** `skills/quantlab/SKILL.md` + `references/{data-discovery,factor-research,backtesting,experiment-management,research-validation,research-report}.md`; existing `quant-*` updated with pointers |
| Example verification | Skills often untested in CI | n/a | n/a | n/a | n/a | n/a | n/a | n/a | Documented examples run in tests | P1 | **Implemented** `tests/integration/test_phase8_4_1_cli.py::test_skill_router_and_documented_examples_exist_and_run` runs documented smoke commands on synthetic TEST DATA |
| Historical data gaps (ST/suspension/limit/delisted float/impact) | Partially recorded; 217 gaps in metadata | Medium | `data catalog/quality` exposes | Yes | Old docs | Yes | Versioned | Incomplete source | Cannot fix source gaps | P1 | **Remaining data gap**: disclosed via `data quality`/quality gate; never fabricated; new tools surface limitations explicitly |
| Existing Phase 3–8 commands/artifacts | Broad platform | High if docs read | Preserved | Preserved | Preserved | Preserved | Preserved | Preserved | Backward compatibility | P0 | Preserved; nine pre-existing source files modified additively (`engine/spec_v2.py`, `engine/report.py`, `engine/registry.py`, `engine/expressions.py`, `agent/study_common.py`, `agent/tools.py`, `cli.py`, `storage/store.py`, `storage/duckdb_store.py`) with intentional duplicate-benchmark rejection, report cost components, reproduction evidence records, read-only store access; no existing test file modified/deleted; see `docs/PHASE8_4_1_CORRECTIONS.md` |

## Baseline-to-fix mapping (friction → implemented capability)

| Baseline friction | Implemented generic capability | Verified by |
|---|---|---|
| 1 top-level doctor missing | `quantlab doctor --json` | `test_cli_discovery_data_and_doctor_envelopes` |
| 2 data catalog/schema missing | `data catalog/describe/quality` | unit + CLI tests |
| 3/4/5/7 factor expression/neutralize/correlation/verbose JSON | `factor evaluate/neutralize/correlate` compact envelope | unit + CLI tests, real 2024 smoke (`artifacts/logs/test_factor_eval.json`) |
| 6/16 validation iteration friction | defaults/help/examples + docs/quickstart skills | skills tests |
| 8/9/10/11 backtest/experiment/report/audit CLI gaps | `lab backtest/experiment/report/quality` | CLI integration test + real baseline import/audit |
| 12/18 workspace isolation | `lab workspace` + path guards | unit test |
| 14 data gaps | catalog/quality limitations + quality audit findings | unit/CLI tests + baseline audit output |
| 15 skills fragmentation | `skills/quantlab` router + 6 references | skill test |

## Honest remaining gaps

- Directory isolation is **not** an OS-level security sandbox; research scripts are
  not prevented from arbitrary filesystem/network use outside the lab commands.
- Review A–D at `cf32e6a` found and we fixed: presence-only reproduction mislabelled
  PASS (now `PRESENCE_ONLY`/UNVERIFIED, provenance validated, latest genuine evidence
  decides, append-only records); multi-period/repeated-name experiment ingestion id
  collisions and swallowed errors (unique ids incl. period/engine id, surfaced errors/
  warnings); fixed HAC lag 4 for overlapping horizons (now overlap/frequency-aware);
  missing monotonicity fields; expression neutralization eligibility mask; JSON
  `--benchmarks` parsing; report generate `--output` overwrite; dry-run side effects;
  stable error-code loss; read-only legacy commands calling `store.init()` (now
  `read_store`; historical metadata-only write disclosed); non-compact `data quality`;
  payload-file merge; stale example config; audit lookahead fallback key; failed-record
  counts; Run Manifest mirror errors; docs/measurement precision. See
  `docs/PHASE8_4_1_CORRECTIONS.md`.
- `timeout_seconds` / `memory_budget_mb` in Spec V2 are recorded/validated but not
  hard-enforced by the executor; only experiment/backtest counts are enforced.
- Underlying source data gaps remain (ST SH/BJ unknown, suspension history missing,
  limit status recent-only, delisted float estimated, no calibrated impact).
- Baseline portfolio quality gate reports `survivorship` / `delisting` FAIL and
  `reproducibility` INCONCLUSIVE until independent recompute is run.
- Independent Agent acceptance sessions A/B/C are **not** part of this audit and
  remain for the coordinator to run on a fresh context.

## Acceptance-driven follow-up (independent sessions A/B/C on `c93f117`)

Fresh independent sessions A (low-vol), B (short-term reversal) and C (unregistered
amount-surprise factor) completed real research on checkpoint `c93f117` (deliverables
`docs/research/phase8_4_1/`). They confirmed the core capability matrix but exposed six
generic defects, all fixed in this integration without task-specific logic:

| Acceptance finding | Sessions | Root cause | Fix (generic) | Priority |
|---|---|---|---|---|
| Quality audit/validate reproducibility stays INCONCLUSIVE after reproduce | A, B | reproduction results were printed but not ingested by audit/validate | canonical reproduction record written by `reproduce_research`; lab experiment reproduce writes workspace record; audit/validate/bias-check auto-discover canonical+workspace+legacy evidence + explicit `--reproduce-evidence`; PASS for IDENTICAL/NUMERICALLY_EQUIVALENT, FAIL for differing evidence | P0 |
| Matched-random report key collision (3 seed0 controls → 1 preserved) | A | `report.py` keyed matched_random by `mode_seed` only | deterministic disambiguation suffix (match_variables/top_n/target) + `matched_random_key_collisions` recorded + results warning; exact duplicate benchmark definitions now E_INVALID_SPEC with actionable message | P0 |
| Sub-period CSI500 index metrics empty in `lab backtest results` | A | results reader assumed a `full` period key | expose all periods (`by_period`), primary-period selection, explicit `available=false`+`reason`+`next_actions` when truly absent | P0 |
| Cost component breakdown null in report/metrics | A, B, C | `summarize_result` dropped total_commission/stamp/transfer/slippage keys; report read wrong key names | retain cost components+ratios+order counts in experiment metrics; report populates canonical+legacy keys with `components_available`/`components_note`/`trading_cost_policy`; results expose `trading_cost`; null never zero-filled | P0 |
| CLI/discoverability friction: `operator describe` on benchmarks, `factor correlate --output`, terse control-syntax errors, no `every_n` | A, B | benchmark names are not expression operators; output option missing; Spec V2 control enum/validation stricter than engine; REBALANCE_FREQUENCIES omitted `every_n` | benchmark descriptor + error next_actions; `--output` on correlate/neutralize and lab status/results/list/show/report inspect/quality commands; `existing_factor(factor="...")` normalized to registered factor id + clear allowed-control messages; Spec V2 `every_n` + `--rebalance-every-n`; capabilities lists real operator/field/benchmark/control/rebalance names; code-specific error next_actions | P1 |
| Report style_exposure empty; attribution collinear controls; nav_series first-day normalization vs headline; tradable EW flagged FAIL | A, B | reporting/risk-model limitation; tradable EW with 1M lots is cash-constrained; theoretical EW is the market proxy | **Not fixed** (documented known limitations; no fabricated fix) | P2 |
| Directory isolation ≠ OS sandbox; timeout/memory not hard-enforced | known gap | platform scope | **Not fixed** (documented; only experiment/backtest counts enforced) | P2 |

Verification: `tests/unit/test_phase8_4_1_lab.py`,
`tests/integration/test_phase8_4_1_cli.py`; read-only discovery check against preserved
A/B/C acceptance artifacts gives PASS (A NUMERICALLY_EQUIVALENT full, B
NUMERICALLY_EQUIVALENT full, C IDENTICAL cache). Data gaps (survivorship/delisting,
ST SH/BJ, suspension/limit history, delisted float estimates, no calibrated impact)
remain open and are still reported as quality-gate FAIL/WARN, not hidden.

**Independent acceptance metrics** are in `docs/PHASE8_4_1_RESULTS.md` §4/§6; fresh
evidence is preserved under `docs/research/phase8_4_1/`. Independent reviewers A–D are
still to be run separately by the coordinator.
