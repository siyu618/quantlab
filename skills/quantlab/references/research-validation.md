# research-validation (QuantLab reference skill)

**When to use:** before presenting/committing results; validate workspace/study structure,
audit bias and reproducibility evidence, or run a bias-focused check.

**Prerequisites:** a lab workspace or registered V2 study with artifacts/report.

**Discover tools:**
```bash
uv run quantlab lab quality --help
uv run quantlab audit --help
uv run quantlab research reproduce --help
```

**Executed examples**
```bash
uv run quantlab lab quality validate --id my_low_vol --json
uv run quantlab lab quality audit --id my_low_vol --json
uv run quantlab lab quality audit --id my_low_vol --strict --json
uv run quantlab lab quality bias-check --id my_low_vol --json
uv run quantlab research reproduce --id my_low_vol --mode cache_verification --json
uv run quantlab lab experiment reproduce <experiment_id> --json
```

**Checks returned as findings (`check_id`, `status` PASS/WARN/FAIL/INCONCLUSIVE, `critical`, `detail`, `evidence`)**
- `lookahead` — truncation/future-data invariance test.
- `survivorship` — PIT universe includes delisted; delisted float/alignment limitations.
- `data_version` — consistency across spec/report/workspace vs current warehouse.
- `split_oos_labeling` — EXPLORATORY vs holdout/prospective claim (2016-2025 viewed).
- `multiple_testing` — BH-FDR / number of tests / attempt retention.
- `failed_experiments_retained` — failed list/records exist; nothing hidden.
- `synthetic_as_real` — synthetic TEST DATA detected and labelled (or real data).
- `forward_tuning` — sample end ≤ 2025-12-31; no live 2026 forward tuning.
- `reproducibility` — hashes/artifacts plus independent recompute evidence if available.
- `transaction_cost`, `benchmark_validity`, `delisting`, plus other V2 quality-gate checks.

**Steps**
1. `lab quality validate --id <id> --json`; fix missing fields/hypothesis/experiment records.
2. `lab quality audit --id <id> --json`; read every WARN/FAIL/INCONCLUSIVE and disclose in
   the report/final answer. `FAIL` findings reflect real data/evidence gaps; do not hide.
3. Run `research reproduce --id <id> --mode cache_verification` or `--mode full` when
   claiming reproducibility; report the exact classification.
4. Optional `--strict` exits non-zero when critical FAIL findings exist (use for gates).
5. Use existing `quantlab audit universe|factor|strategy|all` for deeper bias audits.

**Common errors / recovery**
- `E_INVALID_RESEARCH` → validation lists missing paths/fields/hypothesis.
- `E_SPEC_NOT_FOUND` → workspace/study not found; check id.
- `INCONCLUSIVE` reproducibility → run reproduce; never mark PASS without evidence.

**Constraints:** audit is read-only; it never repairs artifacts or fabricates evidence.

**Prohibitions:** do not relabel exploratory history as OOS; do not suppress FAIL/WARN;
do not modify production data/paper/forward DBs to make checks pass.

**Completion:** validation status, finding list, reproduction classification and next actions reported.
