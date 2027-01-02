# Custom factor workflow and error recovery

## End-to-end checklist

1. `research workspace create --research-id <rid> --question ... --hypothesis ... --json`
2. `data catalog --json` / `data quality --json`: record `data_version`, fields and gaps.
3. `factor init ...` (choose `--definition-type expression` when the safe expression
   language suffices; otherwise `python`).
4. Edit `factors/<fid>/factor.py`, `tests/test_factor.py` and `tests/reference.py`
   (independent calculation — must NOT import `factor.py`; optional: a missing/unimplemented
   stub/unapproved reference is a non-blocking WARN, a numerical mismatch or reuse FAILs).
5. `factor register --research-id <rid> --factor-id <fid> --json`.
6. Python only: coordinator/reviewer records explicit approval (required on every backend,
   procedural review gate; workspace tests/reference must match the registered snapshot):
   `research execution approve --research-id <rid> --factor-id <fid> --version <ver>
    --approver <name> --review-hash <hash> --json`.
7. `factor test ... --json` (static checks + approved workspace tests + smoke compute).
8. `factor validate ... --start <start> --end <end> --json` (full structured checks).
9. `factor run ... --start <start> --end <end> --horizon 5 --frequency weekly --json`
   (creates an immutable experiment record + values + metrics; advances
   `VALIDATED → RESEARCHED` only when validation passed).
10. `factor inspect --research-id <rid> --factor-id <fid> --json`.
11. `factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id> --json`
    → `IDENTICAL | NUMERICALLY_EQUIVALENT | DIFFERENT | MISSING_ARTIFACT` (manifest checked
    first: saved parquet sha vs `meta.values_sha256`, `window_start_row`, identity hashes;
    manifest mismatch is `DIFFERENT`, never `IDENTICAL`).
12. Portfolio backtest of the validated frozen factor values through the generic engine:
    `lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid>
     --factor-version <ver> --factor-run-id <run_id> --research-id <rid>
     --start <start> --end <end> --top-n 30 --rebalance weekly --max-weight 0.10
     --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n
     --robustness '[{"parameter":"portfolio.top_n","values":[20,50]}]' --no-attribution --json`
    Generic `--variations` overrides accept nested mappings and list replacement (e.g.
    `{"name":"raw_unneutralized","overrides":{"transformations":[]}}` removes
    neutralization for that variant; nested portfolio/cost overrides such as
    `{"portfolio":{"top_n":20,"rebalance":"monthly"},"costs":{"cost_multiplier":2.0}}` work
    too). A rejected rerun under the same `research_id` with a changed spec fails with
    `E_SPEC_IMMUTABLE` before modifying the workspace working config or study artifacts
    (only a FAILED experiment record is appended).
    (drop `--no-attribution` to include attribution when available). The engine applies
    PIT universe filters, neutralization, next-open/lots/T+1 execution, costs, benchmarks
    (EW, CSI500 index, random control, optional matched-random), robustness/variation
    experiments, immutable lab experiment records, and a deterministic report with
    external-factor provenance. Requirements: validation PASS (lookahead checks PASS, latest
    validation record, validation period covering the backtest window), current explicit
    approval for Python factors, recorded `factor run` values covering the backtest window on
    the current data_version.
13. Study reproduction: `research reproduce --id <rid> --mode cache_verification --json`
    (hash-verifies frozen values + engine caches) and
    `research reproduce --id <rid> --mode full --json` (recomputes the approved factor code
    through the controlled backend, compares to the frozen values artifact, re-executes the
    portfolio engine in an isolated directory, and never overwrites the baseline).

## Changing a factor after review

```bash
# edit factor.py / metadata.yaml (bump factor_version, e.g. 1.0.1) or pass --version
uv run quantlab factor register --research-id <rid> --factor-id <fid> --version 1.0.1 --json
uv run quantlab factor diff --research-id <rid> --factor-id <fid> --from-version 1.0.0 --to-version 1.0.1 --json
# previous approval does NOT cover the new content hash -> re-approve
uv run quantlab research execution approve --research-id <rid> --factor-id <fid> --version 1.0.1 --approver <name> --review-hash <hash> --json
uv run quantlab factor validate --research-id <rid> --factor-id <fid> --version 1.0.1 --start <s> --end <e> --json
```

If an edit was wrong: `factor restore --version 1.0.0` restores the working `metadata.yaml`,
`factor.py` and snapshotted `tests/*` files from the registered snapshot (`restored_files` /
`workspace_tests_restored`). Historical versions, runs and experiment records remain intact.
Re-running `factor validate` never overwrites a non-null `validation.json` (first executed
validation writes it; a legacy null placeholder is upgraded once); each executed validation
appends an immutable `validation_records/val_<stamp>_<sha12>.json` (blocked
`APPROVAL_REQUIRED`/`UNAVAILABLE`/`CONTENT_MISMATCH` preflight writes nothing and mutates no
metadata/lifecycle). Deleting optional `tests/reference.py` / `tests/test_factor.py` is not
an error; a present-but-changed/extra workspace auxiliary file yields
`E_FACTOR_CONTENT_MISMATCH` consistently from approve/test/validate/run and
`factor inspect` shows `auxiliary_snapshot_mismatches`.

## Error codes and recovery

| Code | Meaning | Recovery |
|---|---|---|
| `E_FACTOR_NOT_FOUND` | factor not initialized in workspace | `factor init ...` |
| `E_FACTOR_NOT_REGISTERED` | no registered version | `factor register ...` |
| `E_INVALID_FACTOR_METADATA` | metadata contract violation (id collision, unsupported field/frequency, missing fields) | fix `metadata.yaml` / init arguments |
| `E_FACTOR_EXISTS` | factor already initialized in workspace | `factor inspect` or `factor init --force` (working files only) |
| `E_FACTOR_VERSION_CONFLICT` | same version with different content | bump `factor_version`, register new version |
| `E_FACTOR_VERSION_NOT_FOUND` | requested version not registered | `factor versions ...` |
| `E_FACTOR_VERSION_MISMATCH` | working files differ from registered version | `factor register` first (new version for changes) |
| `E_FACTOR_CONTENT_MISMATCH` | present workspace tests/reference differ from registered version snapshot or extra file (or snapshot tampered); returned by approve/test/validate/run consistently | `factor restore --version <ver>` (or remove extra file) or register a new version |
| `E_APPROVAL_REQUIRED` | Python code has no current approval for exact content/aux hashes (checked before backend selection) | reviewer records approval via `research execution approve` |
| `E_APPROVAL_INVALID` | approval missing approver/review hash | provide both; no auto-approval exists |
| `E_FACTOR_VALIDATION_FAILED` | one or more validation checks FAIL (or look-ahead could not be verified) | read `validation.checks[].detail`/`samples`; fix; new version; re-approve |
| `E_FACTOR_TEST_FAILED` | workspace tests/smoke execution failed | inspect `failure_diagnostics` then `research execution status --run-id <exec>`; fix; new version; re-approve |
| `E_FACTOR_EXECUTION_FAILED` | runtime error/timeout/limit/invalid output | inspect `research execution status --run-id <exec>` |
| `E_FACTOR_RUN_NOT_FOUND` | no recorded run for reproduce | run the factor first |
| `E_FACTOR_NOT_VALIDATED` | factor validation missing/FAIL, look-ahead check not PASS, or validation period does not cover the backtest window | `factor validate ...` over the covering period; fix FAILs; new version (if code changed) |
| `E_SPEC_IMMUTABLE` | lab backtest `research_id` already registered with a different spec (including a new pinned validation record after re-validation) | reuse the existing study or use a new `research_id` |
| `E_EXECUTION_NOT_FOUND` | unknown execution id | `research execution list --json` |
| `E_INVALID_BACKEND` | unknown `--backend` value | `auto \| trusted_subprocess \| isolated_container` |
| `E_FACTOR_VALUES_NOT_FOUND` | no frozen values covering the backtest period/data_version/run | `factor run ... --start <s> --end <e>` on current data_version |
| `E_EXTERNAL_FACTOR_PROVENANCE` | frozen values/meta/validation hash mismatch or tampering | re-run factor run/validate; do not modify frozen artifacts |
| `E_EXTERNAL_FACTOR_COVERAGE` | factor values period/as_of does not cover backtest window | re-run factor over covering period or shrink backtest window |
| `E_EXTERNAL_FACTOR_ALIGNMENT` | symbol/date grid mismatch vs warehouse panel | re-run factor on current data_version |
| `E_EXECUTION_BUSY` | another heavy execution is running (concurrency 1) | wait or cancel it |
| `E_BACKEND_UNAVAILABLE` | isolated container requested but unavailable | use approved trusted_subprocess or enable runtime |

## Notes for Claude Code / Codex CLI agents

- Run every command with `--json`; parse `success`, `errors[0].code`, `next_actions`,
  `artifacts`, `warnings`, `metrics` rather than prose.
- Never modify `data/`, `artifacts/paper/`, `artifacts/forward/`, other research workspaces,
  or source code under `src/` to add a factor.
- Never claim alpha from a single run; report `EXPLORATORY`, period, `data_version`,
  validation warnings/FAILs and artifact paths.
- Approval is performed by a reviewer/coordinator (human or supervising agent), not
  self-approved by the authoring agent.
