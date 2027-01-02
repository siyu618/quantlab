---
name: quantlab
description: Agent-native QuantLab research entry router. Use when a user asks in natural language to research an A-share factor/strategy, inspect data coverage/quality, evaluate or neutralize a factor expression, run a generic backtest, manage/reproduce experiments, or audit research quality. Routes to composable reference skills and the deterministic QuantLab CLI.
---
# quantlab — agent-native research entry router

Use this skill first for any QuantLab research request. It does **not** encode a
single fixed workflow or any research conclusion. Pick the reference(s) that match
the request, discover current capabilities with the CLI, then execute deterministic
QuantLab tools. All numbers must come from artifacts, never from model estimation.

## Runtime compatibility (Claude Code / Codex / Orca / human)

These are plain Markdown skills with no Orca-specific APIs. Any agent CLI that can
read files and run shell commands can use them. QuantLab tools are the same
`uv run quantlab ...` commands everywhere; not every agent needs all references.

## Natural-language routing

| Request shape | Read / use |
|---|---|
| "What data do we have? coverage/gaps/quality/columns?" | `references/data-discovery.md` |
| "Does factor X work? IC/decay/quantiles/neutralize/correlation?" | `references/factor-research.md` |
| "Run a backtest / test a strategy with costs/benchmarks" | `references/backtesting.md` |
| "List experiments, compare variants, reproduce, record a failed attempt" | `references/experiment-management.md` |
| "Validate/audit a study, check look-ahead/survivorship/overfitting/bias" | `references/research-validation.md` |
| "Write/inspect/export a report" | `references/research-report.md` |
| "Create a new custom factor (expression or Python), version it, inspect/diff/reproduce" | `skills/custom-factor-development/SKILL.md` + `references/{sdk,workflow}.md` |
| "How is research code executed? Who approves Python? Limits/status/cancel?" | `skills/research-execution/SKILL.md` + `references/approval_and_limits.md` |
| "Validate a factor: schema/NaN/coverage/lookahead/duplicate/reference checks" | `skills/factor-validation/SKILL.md` + `references/checks.md` |
| Existing curated studies/papers/Phase 3–8 workflows | existing `skills/quant-*` (e.g. `quant-research`, `quant-factor`, `quant-backtest`, `quant-research-review`, `quant-report`) |

## Step 0 — always discover (never read source first)

```bash
uv run quantlab --help
uv run quantlab doctor --json
uv run quantlab capabilities --json
uv run quantlab tools list --json
uv run quantlab data catalog --json
uv run quantlab data quality --json          # compact summary; add --full for warning-check detail
```

`doctor` reports data dir/version/datasets/gaps/isolation; `capabilities` reports
operators (available/unavailable with reasons), fields, benchmarks, data gaps;
`tools list|describe` maps agent tools to CLI commands and JSON contracts.
Individual commands support `--help` and `--json`. New research commands emit the
Phase-4 JSON envelope; legacy commands (`factor list`, `factor validate`, `factor
analyze`, `factor correlation`, `data readiness`, `data status`) keep their legacy JSON
shapes — wrap parsers defensively. For arbitrary expressions use `factor
evaluate|neutralize|correlate`; legacy `factor analyze|correlation` operate on
registered-factor/legacy caches. `quantlab experiment` is the Phase 3.1 pipeline;
immutable lab experiment records are `quantlab lab experiment`.

## Minimal research loop (generic; adapt to the question)

1. **Freeze the question** in a lab workspace:
   `uv run quantlab lab workspace init --research-id <id> --question "<q>" --hypothesis "<h>" --json`
   (writes `artifacts/research/<id>/{manifest.json,hypothesis.md,configs,runs,metrics,reports,logs,experiments}`).
2. **Check data/PIT availability** (`data catalog/describe/quality`), and record gaps
   that affect interpretation (ST SH/BJ unknown, suspension/limit history missing,
   delisted float shares estimated, PIT industry from 2015-01-30, price indices).
3. **Explore the factor generically** (`factor evaluate|neutralize|correlate`): any
   safe expression from `docs/FACTOR_EXPRESSION.md` works, e.g.
   `rolling_std(daily_return, 20)`, `negate(pct_change(close, 20))`, `amihud` etc.
   Always run `--check-lookahead` on the primary expression.
4. **Run a generic backtest** (`lab backtest run --expression ...` or `--config <spec_v2.yaml>`):
   next-open execution, A-share costs, lots/T+1, costs/benchmarks, quality gate;
   expanded experiments are ingested automatically into immutable experiment records.
5. **Validate / audit / bias-check** (`lab quality validate|audit|bias-check --id <id>`):
   read PASS/WARN/FAIL/INCONCLUSIVE findings and disclose limitations; never hide a FAIL.
6. **Inspect/export report** (`lab report inspect --id <id> --json`, `lab report export`).
7. **Record failures and all attempts** (`lab experiment fail ...`; never only the best).
8. Record next actions and evidence paths in your final answer.

## Custom factor quick path (Phase 8.4.2)

Any new factor definition can be developed without editing QuantLab source:

```bash
uv run quantlab research workspace create --research-id <rid> --question "<q>" --hypothesis "<h>" --json
uv run quantlab factor init --research-id <rid> --factor-id <fid> --definition-type expression|python \
  --description "<d>" --formula "<definition>" --required-fields daily_return,amount --lookback 20 --json
# (edit factors/<fid>/factor.py, tests/reference.py, tests/test_factor.py)
uv run quantlab factor register --research-id <rid> --factor-id <fid> --json
# Python only, after explicit reviewer approval:
uv run quantlab research execution approve --research-id <rid> --factor-id <fid> --version <ver> \
  --approver <reviewer> --review-hash <hash> --json
uv run quantlab factor test --research-id <rid> --factor-id <fid> --json
uv run quantlab factor validate --research-id <rid> --factor-id <fid> --start <s> --end <e> --json
uv run quantlab factor run --research-id <rid> --factor-id <fid> --start <s> --end <e> --json
uv run quantlab factor inspect --research-id <rid> --factor-id <fid> --json
uv run quantlab factor reproduce --research-id <rid> --factor-id <fid> --run-id <run_id> --json
# portfolio backtest of validated frozen values + report/reproduce
uv run quantlab lab backtest run --custom-factor --factor-research-id <rid> --factor-id <fid> \
  --factor-run-id <run_id> --research-id <rid> --start <s> --end <e> --top-n 30 --rebalance weekly \
  --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n \
  --robustness '[{"parameter":"portfolio.top_n","values":[20,50]}]' --json
uv run quantlab research reproduce --id <rid> --mode full --json
```

- Declarative expressions run in the safe expression engine (no approval); Python runs only
  through the reviewed-code backend and requires explicit approval on **every** backend in
  this phase (fail-closed; container included). Check `research execution backends --json`
  for real isolation availability; trusted subprocess is **NOT an OS sandbox** and isolated
  container may be UNAVAILABLE with install instructions (an unapproved container request
  returns `APPROVAL_REQUIRED`). Approval is a procedural review gate; workspace
  tests/reference must match the registered version snapshot (`E_FACTOR_CONTENT_MISMATCH`).
  Validation evidence is append-only immutable (`validation_records/`); `validation.json`
  holds the first executed validation result (legacy null replaced once) and is never
  overwritten by re-validation. Optional workspace tests/reference may be deleted without
  blocking; present-but-changed/extra files yield `E_FACTOR_CONTENT_MISMATCH` consistently.
- Custom factors are research assets under `artifacts/research/<rid>/factors/<fid>/`; they
  never auto-enter the built-in registry, paper trading or the formal strategy library.
- A validated custom factor drives the existing generic portfolio backtest engine through
  frozen factor values (`lab backtest run --custom-factor`): PIT universe, neutralization,
  costs, EW/CSI500/random-control benchmarks, robustness/variations, immutable experiment
  records and report; `research reproduce --mode full` recomputes the approved factor code
  and re-runs the engine. Cache verification hash-verifies frozen values without executing code.
- Lifecycle: `DRAFT → VALIDATING → VALIDATED → RESEARCHED` (REJECTED/ARCHIVED are explicit
  SDK-only states via `append_lifecycle`; no CLI command); `RESEARCHED` = exploratory
  evaluation, not an alpha verdict.

## Data quality constraints you must state

Run `uv run quantlab data catalog --json` / `data describe --dataset <name> --json` for
the live list. Known platform gaps to check and disclose when relevant:
- ST history legacy SZSE-only (SH/BJ unknown; research mode keeps unknown, strict excludes).
- Historical suspensions/limit prices incomplete; limit status only recent dates.
- Free-float shares for 2016+ delisted SH/SZ names are estimated overlay, never official.
- PIT industry CSRC snapshots start 2015-01-30; current snapshots are never backfilled.
- CSI indices are price indices (exclude dividends); theoretical EW vs tradable EW differ.
- 2016-2025 history has been viewed in earlier phases → **EXPLORATORY**, never claim
  independent OOS/holdout or true prospective validation; never tune on 2026 forward data.
- Unavailable operators/capabilities fail explicitly (`UNSUPPORTED_CAPABILITY`); never fake.

## Prohibitions

- No look-ahead; signals at close t use data ≤ t; execution at next open; truncation test.
- Never write to `data/`, production paper/forward SQLite DBs, formal ledgers, frozen
  signals or completed experiment records. Research writes only under
  `artifacts/research/<research_id>/` (existing engine artifacts stay under
  `artifacts/research/phase4_1/`). **Directory isolation is not an OS-level sandbox**:
  run only reviewed research code/controlled operators; no arbitrary network access.
- No broker/live orders, no scheduler/timer changes, no production deploys from research.
- Never fabricate metrics, coverage, passing tests, reviews or data; negative/null results
  are valid outcomes and must be reported as observed.
- Do not present synthetic TEST DATA as real market evidence (label `synthetic_test`).
- Presence-only artifact checks (`lab experiment reproduce` on a non-study-linked record)
  return `PRESENCE_ONLY` / `E_REPRODUCTION_UNVERIFIED` and are never reproducibility PASS;
  only genuine engine/study-linked recomputation evidence yields PASS. Read-only research
  commands use non-initializing store access; formal `data/` is never written by lab tools.

## Completion criteria

- Every claimed number maps to an artifact path + `data_version` + command.
- `lab quality validate --id <id>` is valid; `lab quality audit` findings are read and
  disclosed; failed experiments are recorded; report is exported/inspected.
- Final answer states research_id, data_version, period, research_stage, headline metrics,
  quality/bias findings, artifact paths, limitations and next actions.

## Machine-readable contract

All new research commands return a JSON envelope with at least
`{success, status, run_id, data_version, summary, metrics, warnings, errors, artifacts, next_actions}`.
Errors exit non-zero with a stable `errors[0].code`, `message`, `detail`.
