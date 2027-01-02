---
name: custom-factor-development
description: Develop, version and register a generic custom factor inside an isolated QuantLab research workspace using the declarative expression path or the Python CustomFactor SDK, without editing QuantLab core source. Use when a request asks to create a new factor, implement a formula in Python, inspect factor versions/diffs, or reproduce factor runs.
---
# Custom factor development (generic SDK)

Use this skill to turn a mathematical definition into a versioned research factor asset.
This skill contains **no factor-specific formulas or conclusions** — any definition works
through the same SDK. All research history is EXPLORATORY unless a prospective protocol
was pre-registered; a custom factor never auto-enters paper trading or the formal
strategy library.

## Discover first (never read QuantLab source)

```bash
uv run quantlab doctor --json
uv run quantlab capabilities --json
uv run quantlab research execution backends --json   # isolation reality check
uv run quantlab data catalog --json                  # fields, data_version, gaps
```

Available PIT input fields are listed in `capabilities --json` / `data catalog --json`.
Only `daily` frequency is supported; other frequencies are explicitly UNAVAILABLE.

## Two definition paths, one unified output

| Path | When | Execution |
|---|---|---|
| `EXPRESSION` | definition expressible in the safe expression language (`docs/FACTOR_EXPRESSION.md`) | in-process safe expression engine, **no approval needed** |
| `PYTHON` | custom Python statistics / loops / conditionals via `CustomFactor.compute(data, context)` | reviewed-code execution backend; **explicit approval required on every backend** (fail-closed; container included) |

Both store the same metadata, validate through the same checks, evaluate with the same
analytics and can drive the **same generic portfolio backtest engine** through frozen
factor values (`lab backtest run --custom-factor`, hash/data_version/PIT/validation
lineage; full recomputation reproduction recomputes the approved factor code and re-runs the
engine). Choose expression first when it suffices; choose Python when the definition needs
custom logic. Never edit files under `src/quantlab/` to add a factor.

## Workspace layout (`artifacts/research/<research_id>/`)

```
manifest.json  hypothesis.md  plan.json
factors/<factor_id>/factor.py  metadata.yaml  versions/<version>/{factor.py,metadata.json,validation.json,validation_records/,tests/,runs.json,reproductions.json,values/}
tests/test_factor.py  tests/reference.py  (per-factor: test_<fid>.py, reference_<fid>.py)

`validation.json` is the FIRST executed validation record (registration writes no null
placeholder; a legacy null placeholder is replaced once) and is immutable once non-null;
each re-validation appends an immutable `validation_records/val_<stamp>_<sha12>.json` and
updates `metadata.json` latest pointer/history (blocked preflight never writes evidence).
`versions/<version>/tests/` snapshots workspace tests/reference at registration; optional
files may be absent (not a mismatch), while a present-but-changed/extra workspace
auxiliary file is `E_FACTOR_CONTENT_MISMATCH` from approve/test/validate/run
(`factor validate` returns status `CONTENT_MISMATCH`, `persisted=false`, no lifecycle
change) and is shown by `factor inspect` (`auxiliary_snapshot_mismatches`).
configs/  runs/  metrics/  reports/  logs/  experiments/  execution/
```

Directory isolation is **not** an OS sandbox. Writes are scoped to the research workspace;
formal `data/`, paper/forward DBs, frozen signals and completed experiments must never be
modified (and are refused by the platform).

## Workflow (run in order)

```bash
# 1. create workspace and freeze the question/hypothesis
uv run quantlab research workspace create --research-id <rid> --question "<q>" --hypothesis "<h>" --json

# 2a. Python factor scaffold (or add --definition-type expression --expression '<expr>')
uv run quantlab factor init --research-id <rid> --factor-id <fid> --definition-type python \
  --name "<name>" --description "<description>" --formula "<exact mathematical definition>" \
  --required-fields daily_return,amount --lookback 20 --parameters '{"window": 20}' \
  --source-type AGENT_GENERATED --source-reference "<generation source>" --json

# 2b. edit factors/<fid>/factor.py, tests/test_factor.py and tests/reference.py
#     (independent calculation; reference is optional — the unimplemented stub is a non-blocking WARN)

# 3. register an immutable versioned snapshot (content hashed)
uv run quantlab factor register --research-id <rid> --factor-id <fid> --json

# 4. request explicit review approval (Python only; required on every backend; see research-execution skill)
uv run quantlab research execution approve --research-id <rid> --factor-id <fid> --version <ver> \
  --approver <reviewer> --review-hash <sha256-of-reviewed-diff> --json

# 5. test + validate + evaluate
uv run quantlab factor test --research-id <rid> --factor-id <fid> --json
uv run quantlab factor validate --research-id <rid> --factor-id <fid> --start <start> --end <end> --json
uv run quantlab factor run --research-id <rid> --factor-id <fid> --start <start> --end <end> \
  --horizon 5 --decay-horizons 1,5,10 --frequency weekly --min-names 30 --json

# 6. generic portfolio backtest of the validated frozen factor values
#    (PIT universe, neutralization, costs, benchmarks incl. CSI500 and random control, robustness)
uv run quantlab lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid> \
  --factor-version <ver> --factor-run-id <run_id> --research-id <rid> \
  --start <start> --end <end> --horizon 5 --top-n 30 --rebalance weekly --max-weight 0.10 \
  --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n \
  --robustness '[{"parameter":"portfolio.top_n","values":[20,50]}]' \
  --variations '[{"name":"monthly","overrides":{"portfolio":{"rebalance":"monthly"}}}]' --json

# 7. asset queries + reproduction (cache and full recomputation)
uv run quantlab factor inspect --research-id <rid> --factor-id <fid> --json
uv run quantlab factor versions --research-id <rid> --factor-id <fid> --json
uv run quantlab factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id> --json
uv run quantlab research reproduce --id <rid> --mode cache_verification --json
uv run quantlab research reproduce --id <rid> --mode full --json
```

When working files change after registration, bump `factor_version` in `metadata.yaml`
(or pass `factor register --version <new>`), register a new version, re-approve and re-validate.
Edits are never allowed to overwrite an existing version or a completed experiment record.

## SDK contract (Python path)

```python
from quantlab.lab.custom_factor import CustomFactor, FactorContext, FactorData

class Factor(CustomFactor):
    factor_id = "<fid>"              # ^[a-z][a-z0-9_]{2,63}$, never a built-in id/alias
    factor_name = "<name>"
    factor_version = "1.0.0"         # must match metadata.yaml
    description = "<description>"
    mathematical_definition = "<formula>"
    required_fields = ("daily_return", "amount")   # ONLY declared PIT fields are provided
    lookback = 20                    # trailing trading days
    frequency = "daily"
    parameters = {"window": 20}      # must match metadata.yaml
    direction = "higher_is_better"   # higher_is_better | lower_is_better | two_sided
    source_type = "AGENT_GENERATED"  # AGENT_GENERATED | USER_DEFINED | EXPRESSION | PAPER_REPRODUCTION
    source_reference = "<where this factor came from>"
    author_type = "agent"

    def validate_parameters(self, parameters):
        params = dict(self.parameters); params.update(parameters or {})
        # validate/cast here; raise ValueError on invalid values
        return params

    def compute(self, data: FactorData, context: FactorContext):
        r = data.field("daily_return")   # float64 [n_days, n_syms], NaN for missing
        a = data.field("amount")
        # return dense float64 [n_days, n_syms]; NaN for missing, never +/-Inf
        # trailing-only: value at row t may depend on rows <= t only
        return ...
```

`data.calendar` (tuple of ISO dates), `data.symbols`, `data.n_days`, `data.n_syms`,
`data.eligible` (PIT eligibility mask), `data.window_start_row` (warm-up rows before the
requested start), `data.parameters`. Forward-return labels are **never** provided; the
platform evaluates IC/RankIC/quantiles separately. Output may be a dense float array or a
DataFrame with columns `date, symbol, value`.

Reference details: `references/sdk.md`. Full workflow and error recovery:
`references/workflow.md`. Runnable generic example:
`examples/example_trailing_zscore.py` (synthetic TEST DATA usage only).

## Hard rules

- No look-ahead: trailing-only operations; validation runs a 3-way truncation + future
  perturbation check. Never use full-sample statistics over future rows.
- Check `data.fields` only via declared `required_fields`; undeclared fields raise `KeyError`.
- Keep class attributes in sync with `metadata.yaml`; mismatches are rejected
  (`E_METADATA_MISMATCH`).
- Python code runs only after explicit recorded review approval (procedural review gate;
  required on every backend incl. container). Never attempt to bypass approval; no
  auto-approval exists. Workspace tests/reference must match the registered version snapshot.
- Report lifecycle honestly: `DRAFT → VALIDATING → VALIDATED → RESEARCHED`
  (`REJECTED`/`ARCHIVED` are explicit SDK-only states via `append_lifecycle`; no CLI
  command exists for them in this phase). `RESEARCHED` means evaluated as EXPLORATORY, not
  proven alpha. Validation evidence is append-only immutable (`validation_records/`);
  re-running validation never overwrites `validation.json` pinned by completed studies.
- Portfolio backtest requires `factor validate` PASS (including look-ahead checks, latest
  validation record, validation period covering the backtest window), a current explicit
  approval for Python factors, and a recorded `factor run` with frozen values covering the
  backtest window on the current `data_version`; the backtest uses frozen values only (no
  code execution) except `research reproduce --mode full`, which recomputes the approved
  factor code via the controlled backend and compares before re-running the engine.
- Version labels are ordered semantically (`1.10.0 > 1.9.0`, `2.0.0 > 2.0.0-rc1`);
  pre-upgrade version records (no `metadata_hash_version`) remain compatible via the
  legacy hash and idempotent re-register; `factor restore --version V` restores
  `metadata.yaml`, `factor.py` and the snapshotted `tests/*` files into the workspace
  (workspace only; versions/runs/experiments untouched).
- Quantile analytics (including the engine backtest report for `label_horizon != 5`) state
  the actual forward horizon (`<h>d forward returns`); when `horizon_days >
  signal_spacing_days`, level metrics use non-overlapping horizon-aligned periods and are
  explicitly marked not weekly portfolio returns; the top-minus-bottom HAC t keeps the
  overlap-aware lag.
- Before backtesting, freeze/read the universe/PIT, neutralization, costs, benchmarks
  (CSI500 + random control) and robustness plan; report every FAIL/WARN honestly.
- State `data_version`, period, artifact paths, warnings and failed checks in final answers.
- Works for Claude Code and Codex CLI alike: plain shell commands + `--json` envelopes.

## Exact command reference

Run `uv run quantlab factor --help` and each subcommand `--help` for live options.
Errors return non-zero with `errors[0].code` and `next_actions` (e.g.
`E_APPROVAL_REQUIRED`, `E_APPROVAL_INVALID`, `E_FACTOR_CONTENT_MISMATCH`,
`E_FACTOR_VERSION_CONFLICT`, `E_FACTOR_VERSION_NOT_FOUND`, `E_FACTOR_VERSION_MISMATCH`,
`E_FACTOR_EXISTS`, `E_FACTOR_NOT_REGISTERED`, `E_FACTOR_TEST_FAILED`,
`E_EXECUTION_NOT_FOUND`, `E_BACKEND_UNAVAILABLE`, `E_SPEC_IMMUTABLE`).
CLI-only commands: `factor versions`, `factor diff`, `factor restore`,
`research execution list` (see `docs/AGENT_TOOL_CATALOG.md`; 79 tool descriptors total,
13 added in Phase 8.4.2).
