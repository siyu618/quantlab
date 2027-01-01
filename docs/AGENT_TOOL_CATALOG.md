# Agent Tool Catalog (Phase 8.4.1 + Phase 8.4.2)

Machine-readable discovery: `uv run quantlab tools list --json`,
`uv run quantlab tools describe <name> --json`, `uv run quantlab capabilities --json`,
`uv run quantlab <command> --help`. All new tools emit the common JSON envelope:

```json
{"success": true, "status": "ok", "run_id": "...", "data_version": "dv_...", "summary": "...",
 "metrics": {...}, "warnings": [...], "errors": [], "artifacts": {...}, "next_actions": [...]}
```

Errors exit non-zero with `errors[0] = {code, message, detail}`.

## New Phase 8.4.1 commands

| CLI | Key options | Returns (extra keys beyond envelope) | Common error codes |
|---|---|---|---|
| `quantlab doctor` | `--require-real`, `--json` | `checks[]` (check_id/status/detail), `capabilities`, `data_version`, `metrics` | `E_DOCTOR_FAILED` |
| `quantlab data catalog` | `--json` | `catalog` (datasets: schema/columns/PK/partition/coverage/sources/limitations, gaps summary) | `E_INVALID_INPUT` |
| `quantlab data describe` | `--dataset NAME`, `--json` | `dataset` (schema, coverage, gaps, known_limitations, bars quality/completeness) | `E_INVALID_INPUT` |
| `quantlab data quality` | `--full`, `--json` | `quality` (compact default: completeness, quality counts, tri-state status, delisted/ST/suspension/limit, gaps/issues summary with limited samples and validation counts; `--full` includes full warning checks) | `E_INVALID_INPUT` |
| `quantlab factor evaluate` | `--expression\|--factor`, `--start/--end`, `--horizon`, `--decay-horizons`, `--quantiles`, `--frequency daily\|weekly\|monthly`, `--top-n`, `--direction`, `--neutralize`, `--min-names`, `--warmup-days`, `--check-lookahead`, `--output`, `--json` | `factor` (expression, hash, deps, coverage, factor_stats, ic by horizon with overlap-aware `hac_lag`/`hac_lag_policy`, primary_ic, quantiles incl. `monotonicity_spearman_mean`/`monotonicity_positive_rate`/`monotonicity`, turnover, lookahead) | `E_INVALID_INPUT`, `E_INVALID_EXPRESSION`, `E_UNSUPPORTED_CAPABILITY`, `E_LOOKAHEAD_FAILED` |
| `quantlab factor neutralize` | `--expression\|--factor`, `--controls` (cap,float_cap,industry,liquidity or field/registered-factor id; `existing_factor(factor="...")` accepted for registered factors), `--start/--end`, `--horizon`, `--frequency`, `--min-names`, `--evaluate/--no-evaluate`, `--check-lookahead`, `--output`, `--json` | `factor` (neutralized_expression, hash, pit_note, evaluation) | `E_INVALID_INPUT` |
| `quantlab factor correlate` | `--expressions 'a;b'`, `--factors f1,f2`, `--start/--end`, `--frequency`, `--min-names`, `--warmup-days`, `--output`, `--json` | `correlation` (items coverage, correlation_matrix Pearson/rank summary) | `E_INVALID_INPUT` |
| `quantlab lab workspace init` | `--research-id`, `--question`, `--hypothesis`, `--stage`, `--json` | `workspace` (manifest: isolation, dirs, data_version) | `E_INVALID_INPUT` |
| `quantlab lab workspace show` | `--research-id`, `--json` | `workspace` | `E_SPEC_NOT_FOUND` |
| `quantlab lab backtest run` | `--config <spec_v2.yaml>\|--expression`, `--research-id`, `--name`, `--question`, `--hypothesis`, `--start/--end`, `--warmup-days`, `--horizon`, `--direction`, `--top-n`, `--rebalance` (`daily\|weekly\|biweekly\|monthly\|quarterly\|semiannual\|annual\|every_n`), `--rebalance-every-n`, `--neutralize`, `--benchmarks` (names and/or JSON object(s)/array), `--seed`, `--max-weight`, `--cash-buffer`, `--initial-capital`, `--commission-rate`, `--min-commission`, `--slippage-bps`, `--cost-multiplier`, `--min-listing-days`, `--st-mode`, `--walk-forward`, `--attribution/--no-attribution`, `--force`, `--dry-run` (side-effect free), `--config-out`, `--json` | `backtest` (research_id, plan/spec hash, headline_metrics, quality_gate_summary, acceptance_status, ingested_experiments, experiment_ingestion/errors/warnings, artifacts; dry-run returns side_effects=none and run-without-dry-run next_actions) | `E_INVALID_SPEC`, `E_SPEC_IMMUTABLE`, `UNSUPPORTED_CAPABILITY`, `E_DATA_VERSION_MISMATCH`, `E_WORKFLOW_FAILED`, `E_WORKFLOW_BUDGET_EXCEEDED` |
| `quantlab lab backtest status` | `--id`, `--run-id`, `--output`, `--json` | `study` (status, version, latest_run, quality_gate, report, artifacts) | `E_SPEC_NOT_FOUND` |
| `quantlab lab backtest results` | `--id`, `--experiment`, `--experiments/--no-experiments`, `--output`, `--json` | `results` (headline_metrics, periods/primary_period, benchmarks incl. `by_period` for sub-periods and indices with `available`/`reason`, trading_cost + `trading_cost_policy`, experiments table, quality_gate checks, acceptance, failed_experiments, known_limitations, warnings incl. matched-random key collisions, artifacts) | `E_ARTIFACT_MISSING`, `E_SPEC_NOT_FOUND` |
| `quantlab lab backtest compare` | `ID_A ID_B`, `--json` | `comparison` (metric_diffs, field_diffs, same_data_version); studies or experiments | `E_ARTIFACT_MISSING`, `E_SPEC_NOT_FOUND` |
| `quantlab lab experiment create` | `--research-id`, `--experiment-id`, `--name`, `--question`, `--hypothesis`, `--factor-definition`, `--dataset-version`, `--universe-definition`, `--strategy-parameters`, `--transaction-cost-model`, `--benchmark`, `--random-seed`, `--train-period`, `--validation-period`, `--test-period`, `--execution-time-seconds`, `--metrics`, `--warnings`, `--artifacts`, `--conclusion`, `--status`, `--study-id`, `--payload-file`, `--json` | `experiment` (immutable record with all required fields + `fields_missing` + Run Manifest mirror) | `E_INVALID_INPUT`, `E_SPEC_NOT_FOUND` |
| `quantlab lab experiment fail` | `--research-id`, `--name`, `--error`, `--payload-file`, `--json` | `experiment` (status FAILED retained) | `E_INVALID_INPUT` |
| `quantlab lab experiment list` | `--research-id`, `--status`, `--limit`, `--output`, `--json` | `experiments[]` compact | `E_INVALID_INPUT` |
| `quantlab lab experiment show` | `EXPERIMENT_ID`, `--research-id`, `--output`, `--json` | `experiment` + `artifact_status[]` + `run_manifest` | `E_SPEC_NOT_FOUND` |
| `quantlab lab experiment compare` | `EXP_A EXP_B`, `--json` | `comparison` (different_fields, field_diffs, metric_diffs) | `E_SPEC_NOT_FOUND` |
| `quantlab lab experiment reproduce` | `EXPERIMENT_ID`, `--mode cache_verification\|report\|full`, `--json` | `reproduce` (study-linked: IDENTICAL/NUMERICALLY_EQUIVALENT/DIFFERENT/MISSING_ARTIFACT/INVALID/FAILED; non-study-linked: `PRESENCE_ONLY` never PASS and not persisted) + `reproduction_record` path for genuine study-linked evidence auto-ingested by quality validate/audit | `E_WORKFLOW_FAILED`, `E_REPRODUCTION_UNVERIFIED`, `E_SPEC_NOT_FOUND` |
| `quantlab lab experiment import-study` | `--id <registered V2 study>`, `--json` | `import_result` (imported count, experiment_ids, errors/warnings, data_version, workspace); conflicts return `success=false`, `status=partial_or_conflict`, non-zero exit | `E_SPEC_NOT_FOUND`, `E_EXPERIMENT_CONFLICT` |
| `quantlab lab report generate` | `--id`, `--output` (format by extension `.html/.md/.json`, written as that report format, never overwritten by envelope), `--json` | `report` (n_sections, output_format, artifacts incl. output_copy) | `E_SPEC_NOT_FOUND`, `E_ARTIFACT_MISSING`, `E_INVALID_INPUT` |
| `quantlab lab report inspect` | `--id`, `--section [key]`, `--output`, `--json` | `report` (compact headline/summary/conclusion/hypotheses/quality_gate/acceptance/multiple_testing/failed_experiments/limitations/sections/artifacts) | `E_ARTIFACT_MISSING`, `E_INVALID_INPUT` |
| `quantlab lab report export` | `--id`, `--format markdown\|html\|json\|all`, `--output`, `--full`, `--json` | `export` + `artifacts{format: path}` | `E_ARTIFACT_MISSING` |
| `quantlab lab quality validate` | `--id`, `--strict` (warnings become errors), `--reproduce-evidence PATH` (repeatable), `--output`, `--json` | `validation` (valid, checks incl. `reproduction_evidence` with provenance; errors, warnings, reproduction summary) | `E_INVALID_RESEARCH` |
| `quantlab lab quality audit` | `--id`, `--strict`, `--reproduce-evidence PATH` (repeatable), `--output`, `--json` | `audit` (status, findings[{check_id,status,critical,detail,evidence}], finding_counts, critical_failures, reproduction evidence; reproducibility ingests provenance-validated genuine evidence; presence-only => INCONCLUSIVE/not PASS; latest genuine record decides with `history_failures`) | `E_QUALITY_GATE_FAILED` (only with `--strict` critical FAIL), `E_SPEC_NOT_FOUND` |
| `quantlab lab quality bias-check` | `--id`, `--strict`, `--reproduce-evidence PATH`, `--output`, `--json` | `audit` (bias subset) | same as audit |

## Key existing commands reused (not duplicated)

`data status|coverage|inspect|audit|readiness|query|versions|validate`;
`capabilities`; `operator list|describe|search|examples`; `tools list|describe`;
`factor list|show|describe|compute|analyze|analyze-all|correlation|decay|quantile|extreme|validate|generate|canonicalize|similarity`;
`research validate|compile|explain|register|plan|run|status|report|reproduce|examples|list|show|compare`;
`artifact list|show|lineage|verify`; `audit universe|factor|strategy|all`;
`benchmark audit`; `memory search|show|list`; `ops manifest/status` (Run Manifest view).

## Output data policy

- No raw OHLCV/market dumps in responses: use aggregates, summaries, compact tables,
  filtered/paginated `data query`, and artifact paths.
- Report inspect/export defaults avoid the multi-megabyte `report.json`; `--full` is explicit.
- Artifacts are written under the configured `--artifacts-dir` (research workspace
  `artifacts/research/<research_id>/`; existing engine output under
  `artifacts/research/phase4_1/<id>/`); `data/` is read-only.


## Acceptance follow-up additions (Phase 8.4.1 integration)

- `operator describe/examples <benchmark>` now return benchmark descriptors/hints with
  `next_actions`; `operator search` reports `matching_benchmarks` when no operator matches;
  unknown names return actionable `next_actions`.
- `capabilities --json` adds `operator_names`, `field_names`, `benchmark_parameters`,
  `rebalance_frequencies`, `neutralization_controls` (aliases + syntax note).
- `lab backtest results` warnings include matched-random key collision disambiguations;
  report JSON records `benchmark_validity.matched_random_key_collisions`.
- Spec V2 accepts `portfolio.rebalance: every_n` with `rebalance_every_n` and accepts
  `existing_factor(factor="...")` in transformation/attribution controls (normalized to
  registered factor id).
- `lab experiment create --payload-file` merges payload values with explicit CLI options
  winning; `fields_missing` lists every required field with null/empty value except
  `warnings` (empty list is valid). `lab backtest results --experiment` and `lab report
  inspect --section` envelopes carry `data_version`.
- Legacy commands (`factor list`, `factor validate`, `data readiness`, `data status`)
  return their legacy JSON shapes (not the Phase-4 envelope); new lab/factor evaluate/
  data catalog commands use the envelope. Arbitrary-expression tools are `factor
  evaluate|neutralize|correlate`; legacy `factor analyze|correlation` operate on
  registered-factor/legacy caches. `quantlab experiment` is Phase 3.1; immutable lab
  experiment records are `quantlab lab experiment`.
- `data quality` compact default ~19 KB on real warehouse; `--full` for full validation
  warning checks. Documented read-only discovery/research commands (data status/coverage/
  inspect/audit/versions/readiness/query/catalog/describe/quality, universe list/show/
  stats/audit, research validate/reproduce/list/show/status/compare/review, artifact
  list/show/lineage/verify, factor evaluate/neutralize/correlate/compare/correlation/
  decay/quantile/extreme, memory read, benchmark audit, audit all, read-only lab paths)
  use non-initializing store access; warehouse-writing commands (sync/validate/restore,
  backtest/portfolio/research runs, paper/forward writes) still initialize metadata and
  are not claimed read-only. Historical metadata-only touch is disclosed in
  `docs/PHASE8_4_1_CORRECTIONS.md`.


## Phase 8.4.2 tool descriptors (`tools list --json`)

**13 new descriptors** in Phase 8.4.2 (total **79** descriptors; `tools list --json`):
`factor_init`, `factor_register`, `factor_test`, `factor_validate`, `factor_run`,
`factor_inspect`, `factor_reproduce`, `research_workspace_create`,
`research_workspace_inspect`, `research_execution_backends`,
`research_execution_approve`, `research_execution_status`, `research_execution_cancel`.
CLI-only commands without a descriptor: `factor versions`, `factor diff`, `factor restore`,
`research execution list`. All emit the Phase 4 JSON envelope with
`{success, status, run_id, data_version, summary, metrics, warnings, errors, artifacts,
next_actions}`; errors exit non-zero with stable codes. `capabilities --json` adds a
`custom_factor_development` / `research_execution` command map and `custom_factor_skills`.
Skills: `skills/custom-factor-development/SKILL.md`, `skills/research-execution/SKILL.md`,
`skills/factor-validation/SKILL.md`; router `skills/quantlab/SKILL.md`.

### Backtest integration additions (Phase 8.4.2 fix)

`quantlab lab backtest run` now accepts `--custom-factor --factor-id <fid>
[--factor-version <v>] [--factor-run-id <run>] [--factor-research-id <rid>]` to backtest a
validated custom factor's frozen values through the generic portfolio engine, plus
`--robustness '<JSON list>'` and `--variations '<JSON list>'`. The envelope adds
`custom_factor`, `factor_id/version/research_id/run_id`, `factor_code_hash`,
`factor_values_sha256`, `external_factor` lineage and `external_factor_provenance`; report
payloads add `external_factor_provenance`. New error codes: `E_FACTOR_NOT_VALIDATED`,
`E_FACTOR_VALUES_NOT_FOUND`, `E_EXTERNAL_FACTOR_PROVENANCE`, `E_EXTERNAL_FACTOR_COVERAGE`,
`E_EXTERNAL_FACTOR_ALIGNMENT`, `E_INVALID_EXTERNAL_FACTOR`. `research reproduce --mode full`
returns `external_factor_reproduction` (approved factor recompute + engine rerun);
`lab experiment list` exposes factor lineage fields.
