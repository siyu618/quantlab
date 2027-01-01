# Custom factor workflow and error recovery

## End-to-end checklist

1. `research workspace create --research-id <rid> --question ... --hypothesis ... --json`
2. `data catalog --json` / `data quality --json`: record `data_version`, fields and gaps.
3. `factor init ...` (choose `--definition-type expression` when the safe expression
   language suffices; otherwise `python`).
4. Edit `factors/<fid>/factor.py`, `tests/reference.py` (independent calculation — must
   NOT import `factor.py`) and `tests/test_factor.py`.
5. `factor register --research-id <rid> --factor-id <fid> --json`.
6. Python only: coordinator/reviewer records approval
   `research execution approve --research-id <rid> --factor-id <fid> --version <ver>
    --approver <name> --review-hash <hash> --json`.
7. `factor test ... --json` (static checks + approved workspace tests + smoke compute).
8. `factor validate ... --start <start> --end <end> --json` (full structured checks).
9. `factor run ... --start <start> --end <end> --horizon 5 --frequency weekly --json`
   (creates an immutable experiment record + values + metrics; advances
   `VALIDATED → RESEARCHED` only when validation passed).
10. `factor inspect --research-id <rid> --factor-id <fid> --json`.
11. `factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id> --json`
    → `IDENTICAL | NUMERICALLY_EQUIVALENT | DIFFERENT | MISSING_ARTIFACT`.
12. Optionally run a strategy backtest via `lab backtest run --expression ...` (a Python
    custom factor cannot be wired into the portfolio engine; use the declarative
    expression path for backtests or report factor metrics only).

## Changing a factor after review

```bash
# edit factor.py / metadata.yaml (bump factor_version, e.g. 1.0.1) or pass --version
uv run quantlab factor register --research-id <rid> --factor-id <fid> --version 1.0.1 --json
uv run quantlab factor diff --research-id <rid> --factor-id <fid> --from-version 1.0.0 --to-version 1.0.1 --json
# previous approval does NOT cover the new content hash -> re-approve
uv run quantlab research execution approve --research-id <rid> --factor-id <fid> --version 1.0.1 --approver <name> --review-hash <hash> --json
uv run quantlab factor validate --research-id <rid> --factor-id <fid> --version 1.0.1 --start <s> --end <e> --json
```

If an edit was wrong: `factor restore --version 1.0.0` restores the working files from the
registered snapshot. Historical versions, runs and experiment records remain intact.

## Error codes and recovery

| Code | Meaning | Recovery |
|---|---|---|
| `E_FACTOR_NOT_FOUND` | factor not initialized in workspace | `factor init ...` |
| `E_FACTOR_NOT_REGISTERED` | no registered version | `factor register ...` |
| `E_INVALID_FACTOR_METADATA` | metadata contract violation (id collision, unsupported field/frequency, missing fields) | fix `metadata.yaml` / init arguments |
| `E_FACTOR_VERSION_CONFLICT` | same version with different content | bump `factor_version`, register new version |
| `E_FACTOR_VERSION_MISMATCH` | working files differ from registered version | `factor register` first (new version for changes) |
| `E_APPROVAL_REQUIRED` | Python code has no approval for exact content/aux hashes | reviewer records approval via `research execution approve` |
| `E_APPROVAL_INVALID` | approval missing approver/review hash | provide both; no auto-approval exists |
| `E_FACTOR_VALIDATION_FAILED` | one or more validation checks FAIL | read `validation.checks[].detail`/`samples`; fix; new version; re-approve |
| `E_FACTOR_EXECUTION_FAILED` | runtime error/timeout/limit/invalid output | inspect `research execution status --run-id <exec>` |
| `E_FACTOR_RUN_NOT_FOUND` | no recorded run for reproduce | run the factor first |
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
