# Agent-Native Research Guide (Phase 8.4.1)

Audience: a fresh AI agent (Claude Code 2.1.358, Codex CLI 0.180.0, other shell-capable
agent) or human researcher who has **not** read QuantLab source. Start here or at
`skills/quantlab/SKILL.md`.

## 0. Environment

```bash
# choose read-only warehouse and an ISOLATED artifacts dir (never point artifacts at data/ or production DBs)
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$PWD/artifacts
uv run quantlab doctor --json
uv run quantlab capabilities --json
uv run quantlab tools list --json
```

Global options (`--data-dir`, `--artifacts-dir`) must appear **before** the subcommand.
All new commands support `--json` and return `{success, status, run_id, data_version,
summary, metrics, warnings, errors, artifacts, next_actions, ...}`; errors exit non-zero.
`uv run <cmd> --help` lists arguments.

## 1. Minimal end-to-end research loop (generic, adapt to any question)

1. **Data discovery & honesty**
   ```bash
   uv run quantlab data catalog --json
   uv run quantlab data describe --dataset stock_bars --json
   uv run quantlab data quality --json
   ```
   Record `data_version`, coverage and limitations (ST SH/BJ unknown, suspension/limit
   history missing, delisted float estimates, PIT industry from 2015-01-30, price-index
   benchmarks, 2016–2025 already viewed → EXPLORATORY).
2. **Freeze question/hypothesis** in an isolated workspace
   ```bash
   uv run quantlab lab workspace init --research-id my_study \
     --question "Does factor X predict returns?" \
     --hypothesis "H1: ... (falsifiable, direction, horizon)" --json
   ```
   Writes `artifacts/research/my_study/{manifest.json,hypothesis.md,configs,runs,metrics,reports,logs,experiments}`.
3. **Factor research** (any safe expression; full grammar in `docs/FACTOR_EXPRESSION.md`)
   ```bash
   uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' \
     --start 2016-01-01 --end 2025-12-31 --horizon 5 \
     --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --check-lookahead --json
   uv run quantlab factor neutralize --expression 'rolling_std(daily_return, 20)' \
     --controls cap,industry,liquidity --json
   uv run quantlab factor correlate --expressions 'rolling_std(daily_return, 20);rolling_std(daily_return, 60)' --json
   ```
   Registered factors: `--factor volatility_20` or `existing_factor(factor="amount_mean_20")`.
   `factor evaluate|neutralize|correlate` support `--output <path>`; controls accept
   aliases (`cap`, `float_cap`, `industry`, `liquidity`), field names, registered factor
   ids, or `existing_factor(factor="...")` (registered factors only). Benchmarks are
   **not** operators: use `capabilities --json` (`benchmark_parameters`) and
   `research examples --json`; `operator describe` resolves benchmark names to a
   benchmark descriptor. Read coverage/missing, Rank IC/HAC t, ICIR, decay,
   quantiles/monotonicity, turnover, look-ahead PASS/FAIL.
4. **Generic backtest** (next-open, lots/T+1, costs, benchmarks, quality gate, records)
   ```bash
   uv run quantlab lab backtest run --expression 'rolling_std(daily_return, 20)' \
     --research-id my_study --start 2016-01-01 --end 2025-12-31 \
     --direction ascending --top-n 30 --rebalance weekly \
     --neutralize cap,industry \
     --benchmarks theoretical_equal_weight,csi500,random_top_n --json
   ```
   Supported rebalance frequencies: `daily|weekly|biweekly|monthly|quarterly|semiannual|annual|every_n`
   (`--rebalance every_n --rebalance-every-n 5`). Exact duplicate benchmark definitions
   are rejected (`E_INVALID_SPEC`); distinct matched-random controls sharing mode+seed
   are auto-disambiguated in report keys with an explicit collision warning.
   Or use a full Spec V2 YAML (`configs/research/v2/example_low_vol.yaml`):
   `uv run quantlab lab backtest run --config configs/research/v2/example_low_vol.yaml --research-id my_spec --json`
   (validate/compile/explain remains available via `research validate|compile|explain`).
   Long runs can use existing `uv run quantlab research run --study-id <id> --background --json`.
5. **Status / results / compare**
   ```bash
   uv run quantlab lab backtest status --id my_study --json
   uv run quantlab lab backtest results --id my_study --json
   uv run quantlab lab backtest compare my_study other_study --json
   ```
6. **Experiments** (records auto-ingested by `lab backtest run`; all required fields)
   ```bash
   uv run quantlab lab experiment list --research-id my_study --json
   uv run quantlab lab experiment show <experiment_id> --json
   uv run quantlab lab experiment fail --research-id my_study --name attempt_x --error "reason" --json
   uv run quantlab lab experiment compare <exp_a> <exp_b> --json
   uv run quantlab lab experiment reproduce <experiment_id> --mode cache_verification --json
   uv run quantlab lab experiment import-study --id <existing_v2_study_id> --json
   ```
7. **Quality & bias** (read findings; disclose FAIL/WARN/INCONCLUSIVE; never hide)
   ```bash
   uv run quantlab research reproduce --id my_study --mode cache_verification --json
   uv run quantlab research reproduce --id my_study --mode full --json
   uv run quantlab lab quality validate --id my_study --json
   uv run quantlab lab quality audit --id my_study --json
   uv run quantlab lab quality bias-check --id my_study --json
   # optional explicit evidence path(s); canonical/workspace evidence is auto-discovered
   uv run quantlab lab quality audit --id my_study --reproduce-evidence path/to/reproduce.json --json
   ```
   Reproduction results are persisted under
   `artifacts/research/phase4_1/reproductions/<id>/reproduce_<mode>.json` and
   auto-ingested by quality validate/audit (reproducibility becomes PASS for
   IDENTICAL/NUMERICALLY_EQUIVALENT, FAIL for differing evidence).
8. **Reports**
   ```bash
   uv run quantlab lab report inspect --id my_study --json
   uv run quantlab lab report export --id my_study --format all --json
   uv run quantlab lab report generate --id my_study --json
   ```

## 2. Skills routing

`skills/quantlab/SKILL.md` routes natural-language requests to six references:
`data-discovery.md`, `factor-research.md`, `backtesting.md`,
`experiment-management.md`, `research-validation.md`, `research-report.md`.
Existing `skills/quant-*` remain for curated Phase 3–8 workflows. Skills contain no
research conclusions or fixed single-task answers; Claude Code and Codex read the same
Markdown and run the same CLI.

## 3. Data honesty rules (must be followed and disclosed)

- No look-ahead: close-t signals only use data ≤ t; execute next open; run truncation
  check; last-day signal unfilled; missing bars block trading and carry last close.
- Raw bars for execution/valuation; adjusted closes only for signals; dividends credited
  on ex-date (no double counting).
- PIT universe/factors: never backfill current ST/suspension/limit/industry/floats;
  missing = UNKNOWN; research vs strict ST mode labelled; delisted included/settled.
- Costs/constraints: commission (min 5 CNY), historical sell stamp duty/transfer fee,
  adverse slippage, board lots (main/ChiNext 100, STAR 200+1, BSE 100+1), T+1, long-only,
  no leverage, cash ≥ 0.
- Benchmarks: theoretical EW (gross fractional) ≠ tradable EW; CSI indices are price
  indices (exclude dividends); state cost/benchmark conventions. `lab backtest results`
  returns per-period benchmark metrics (`by_period`), including sub-period index
  metrics, and explicit `available=false` + reason when genuinely missing.
- Costs: `trading_cost` exposes `total_costs`, `total_commission`, `total_stamp_duty`,
  `total_transfer_fee`, `total_slippage_cost`, `total_fees` (+ legacy aliases) with
  `components_available`/`components_note`; null means not tracked/not applicable and
  is never zero-filled.
- 2016–2025 (and 2019-07..2025-12) history was viewed earlier → EXPLORATORY; never claim
  independent OOS/prospective; never tune on 2026 live data; no true prospective shadow
  claims here (prospective count 0 unless new real records exist).
- Report negative/null results and failed attempts; no fabricated numbers/metrics/tests.

## 4. Isolation and safety boundary

Research writes are scoped to `artifacts/research/<research_id>/` (plus existing engine
study artifacts under `artifacts/research/phase4_1/<id>/` and Run Manifest mirror).
Formal `data/`, paper/forward DBs, frozen signals and completed experiments are not
written by lab commands. **Directory isolation is NOT an OS-level security sandbox**:
run only reviewed research code / controlled operators; no arbitrary network access; no
broker/live orders/timers; never point `--artifacts-dir` at production artifacts when
doing exploratory work.

## 5. Common errors and recovery

| Error code | Meaning / recovery |
|---|---|
| `E_INVALID_INPUT` | Bad argument/expression/dataset/control → `--help`, `capabilities --json`, `data catalog --json` |
| `E_INVALID_SPEC` | Spec V2 schema/semantics error → `quantlab research validate --config <yaml> --json` |
| `UNSUPPORTED_CAPABILITY` | Unknown/unavailable operator/benchmark → `operator list --json` (never fake) |
| `E_DATA_VERSION_MISMATCH` | Spec `data.version` ≠ warehouse → use current `data_version` or restore matching version |
| `E_ARTIFACT_MISSING` | Report/results absent → finish study first (`lab backtest results/status`) |
| `E_SPEC_NOT_FOUND` | Unknown study/experiment → `lab experiment list --json`, `research list --scope study --json` |
| `E_LOOKAHEAD_FAILED` | Truncation check failed → rewrite expression; do not report |
| `E_WORKFLOW_FAILED` / `E_WORKFLOW_BUDGET_EXCEEDED` | Execution/budget failure → inspect error/status; resume (`research resume --id`); failed attempt recorded |
| `E_DOCTOR_FAILED` | Environment/data problem → fix `--data-dir`/artifacts; never fabricate data |
| `E_QUALITY_GATE_FAILED` | `--strict` audit critical FAIL → read findings and disclose; do not suppress |

## 6. Completion checklist (run before reporting results)

- [ ] `doctor --json` ok; data version and gaps recorded.
- [ ] Hypothesis frozen in workspace `hypothesis.md`; research_stage EXPLORATORY (or
      documented prospective protocol).
- [ ] Primary factor `--check-lookahead` passed; costs/benchmarks/controls included.
- [ ] `lab quality validate --id <id>` valid; `lab quality audit` findings reviewed and
      every FAIL/WARN/INCONCLUSIVE disclosed with reason.
- [ ] Failed experiments and all variants retained; final answer does not cherry-pick.
- [ ] Report inspected/exported; every number traceable to artifact path + data version +
      command; limitations and next actions listed; no tradable-alpha overclaim.
