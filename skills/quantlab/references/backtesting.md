# backtesting (QuantLab reference skill)

**When to use:** running a generic tradable strategy backtest from an expression or a
Research Spec V2 YAML; checking status/results/compare; weekly next-open, costs,
benchmarks, controls, capacity and quality gate.

**Prerequisites:** frozen hypothesis + data checks. The generic engine uses Phase 2/4.1
portfolio engine: next-open fills, 100-share lots/T+1, commission (min 5 CNY), historical
stamp duty/transfer fee, slippage, max weight, cash buffer, delisting settlement,
benchmarks (`theoretical_equal_weight`, `csi500`, `random_top_n`, matched random, ...).

**Discover tools:**
```bash
uv run quantlab lab backtest --help
uv run quantlab research examples --json
uv run quantlab capabilities --json
uv run quantlab operator list --category portfolio --json
```

**Executed examples (generic; substitute your own expression/id/window)**
```bash
uv run quantlab lab backtest run --expression 'rolling_std(daily_return, 20)' --research-id my_low_vol --question "Does low volatility pay?" --hypothesis "H1: low volatility earns higher risk-adjusted returns" --start 2016-01-01 --end 2025-12-31 --direction ascending --top-n 30 --rebalance weekly --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --min-listing-days 250 --json
uv run quantlab lab backtest run --expression 'negate(pct_change(close, 20))' --research-id my_rev --rebalance every_n --rebalance-every-n 5 --json
uv run quantlab lab backtest results --id my_low_vol --output artifacts/research/my_low_vol/reports/results.json --json
uv run quantlab lab backtest run --config configs/research/phase8_4_1/example_low_vol_current.yaml --research-id my_spec_study --json
uv run quantlab lab backtest run --config <spec_v2.yaml> --dry-run --json   # side-effect free (no workspace/config/registry write)
uv run quantlab lab backtest status --id my_low_vol --json
uv run quantlab lab backtest results --id my_low_vol --json
uv run quantlab lab backtest results --id my_low_vol --experiment baseline --json
uv run quantlab lab backtest compare my_low_vol my_spec_study --json
```

**Steps**
1. Decide generic parameters: expression (or Spec V2 YAML for variations/walk-forward),
   direction, top-N / rebalance, neutralize controls, benchmarks, costs, seed, period.
2. Run `lab backtest run` (it validates → registers immutable spec → executes generic
   compiler/executor → ingests every expanded experiment as an immutable record →
   persists exact spec in `artifacts/research/<id>/configs/spec_v2.yaml`). For long runs
   existing `quantlab research run --study-id <id> --background --json` is also available.
3. Read `lab backtest results --json`: headline metrics (annual return/vol/Sharpe/
   Sortino/max drawdown/costs/turnover), benchmark metrics (per-period `by_period`
   including sub-period index metrics; explicit `available=false`+reason when missing),
   `trading_cost` breakdown (`total_commission`/`total_stamp_duty`/`total_transfer_fee`/
   `total_slippage_cost`; null = not tracked, never zero-filled), experiment table,
   quality gate, acceptance, limitations and warnings (including matched-random key
   collision disambiguations).
4. Read `lab quality audit --id <id> --json`; record findings and gaps.
5. Compare variants with `lab backtest compare` / `lab experiment compare`.
6. Report negative/null results honestly; all variants and failures remain recorded.

**Input/output:** `--expression` or `--config`; `--benchmarks` accepts names and/or JSON
objects/arrays (e.g. `'{"name":"random_top_n","top_n":5,"seed":1}'`); `--dry-run` returns
`DRY_RUN` with `side_effects: none` and no workspace/registry/config writes. JSON envelope
with `run_id` (research_id), `data_version`, `metrics` (n_experiments/elapsed/headline/
quality_gate/experiment_ingestion), `artifacts` (workspace, config, report json/md/html),
`next_actions`, plus `backtest` detail. The historical v2 example
`configs/research/v2/example_low_vol.yaml` is pinned to `dv_2718f96460ed`; on a different
warehouse it returns `E_DATA_VERSION_MISMATCH` (update `spec.data.version` or use
`configs/research/phase8_4_1/example_low_vol_current.yaml`).

**Common errors / recovery**
- `E_INVALID_SPEC` / `UNSUPPORTED_CAPABILITY` → `research validate --config <yaml> --json`
  and `capabilities --json`; fix field names/types (unknown keys rejected). Exact
  duplicate benchmark definitions are rejected; vary seed/match_variables/top_n or
  remove duplicates. Distinct matched-random controls with same mode+seed are preserved
  with disambiguated report keys + collision warning. Rebalance enum includes `every_n`
  (`--rebalance-every-n`). Error envelopes include `next_actions`.
- `E_DATA_VERSION_MISMATCH` → set `spec.data.version` to current `data_version` (see
  `quantlab doctor --json`) or restore the matching data version; failed attempt is recorded.
- `E_SPEC_IMMUTABLE` → research_id already registered with different content; reuse or
  choose a new research_id.
- `E_WORKFLOW_BUDGET_EXCEEDED` → reduce experiments/variations; never delete failed attempts.
- `E_ARTIFACT_MISSING` → run study first / check id via `lab backtest status`.

**Constraints:** long-only, no leverage, cash ≥ 0, lots/T+1, raw prices for execution,
adjusted closes only for signals, dividends credited on ex-date; capacity numbers are
model-conditional (no calibrated impact/auction volume); 2016-2025 is EXPLORATORY.

**Prohibitions:** no paper accounts/orders, no broker, no formal forward DB writes; never
tune on 2026 data; never report only the best variant.

**Completion:** results + quality gate + artifact paths + limitations recorded; all attempts kept.
