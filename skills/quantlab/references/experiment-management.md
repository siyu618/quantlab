# experiment-management (QuantLab reference skill)

**When to use:** creating immutable experiment records, listing/showing/comparing
experiments, recording failures, reproducing an experiment/study, importing existing V2
study experiments into the lab workspace.

**Prerequisites:** a lab workspace (`lab workspace init` or created by `lab backtest run`).
Records are stored at `artifacts/research/<research_id>/experiments/<experiment_id>.json`
and mirrored to the existing `artifacts/run_manifests/` registry (no new registry).

**Discover tools:**
```bash
uv run quantlab lab experiment --help
uv run quantlab lab workspace --help
uv run quantlab tools describe quantlab.lab_experiment_create --json
```

**Executed examples**
```bash
uv run quantlab lab workspace init --research-id my_study --question "Research question?" --hypothesis "H1: falsifiable hypothesis" --json
uv run quantlab lab experiment create --research-id my_study --name baseline --payload-file payload.json --json
uv run quantlab lab experiment fail --research-id my_study --name attempt_2 --error "reason of failure" --json
uv run quantlab lab experiment list --research-id my_study --json
uv run quantlab lab experiment list --json
uv run quantlab lab experiment show <experiment_id> --json
uv run quantlab lab experiment compare <exp_a> <exp_b> --json
uv run quantlab lab experiment reproduce <experiment_id> --mode cache_verification --json
uv run quantlab lab experiment import-study --id <registered_study_id> --json
```

`payload.json` fields (all required fields are always present in the record; unspecified
ones are listed in `fields_missing`/warnings): `question`, `hypothesis`, `factor_definition`,
`dataset_version`, `universe_definition`, `strategy_parameters`, `transaction_cost_model`,
`benchmark`, `random_seed`, `train_period`, `validation_period`, `test_period`,
`execution_time_seconds`, `metrics`, `warnings`, `artifacts`, `conclusion`, `error`,
`parent_experiment_id`, `study_id`.

**Steps**
1. Freeze question/hypothesis via workspace init (hypothesis.md is written once).
2. `lab backtest run` auto-ingests expanded experiments; use `experiment create` for
   custom records or `experiment fail` when an attempt fails (retained for multiplicity).
3. Compare parameter/data-version/factor-version/cost/benchmark diffs with
   `lab experiment compare`; metrics deltas are B − A.
4. Reproduce: `cache_verification` (default), `report`, `full` for registered studies
   (genuine engine recomputation/cache comparison; evidence persisted append-only).
   Unlinked/manual records return `PRESENCE_ONLY` (`E_REPRODUCTION_UNVERIFIED`) — a
   presence check only, never persisted as evidence and never reproducibility PASS.
   `--payload-file` fields are preserved unless explicitly overridden by CLI flags;
   `fields_missing` lists every required field with null/empty value. Multi-period and
   repeated-name experiments get unique ids including period/engine experiment id;
   ingestion errors appear in `experiment_ingestion`/warnings (not swallowed).
5. Never overwrite a completed experiment id with different content (`E_SPEC_IMMUTABLE`
   style error); create a new experiment id (e.g. suffix `_v2`).

**Common errors / recovery**
- `E_SPEC_NOT_FOUND` unknown experiment → `lab experiment list --json`.
- Immutable conflict → new `experiment_id` (`lab experiment create` maps conflict to
  `E_INVALID_INPUT`; `lab backtest run` registration conflict preserves `E_SPEC_IMMUTABLE`);
  do not delete old attempts.
- `MISSING_ARTIFACT` → artifact paths expired/moved; re-run with `--force` or use study
  `research reproduce`; record classification honestly.

**Prohibitions:** no editing/deleting completed records or run manifests; no deleting
failed experiments; no fabricated conclusions or reproduction results.

**Completion:** record path/run_manifest link, comparison/classification and next actions reported.
