# Execution Parity Framework (7.1.2)

Module: `src/quantlab/operations/parity.py`, independent reference
`src/quantlab/operations/reference.py`. CLI:

```bash
uv run quantlab parity run --experiment A --paper-db <isolated paper.sqlite> --account P001 --output parity.json --json
uv run quantlab parity run --experiment B --input days.json --top-n 3 --json
uv run quantlab parity compare --left levels_a.json --right levels_b.json --json
uv run quantlab parity explain --result parity.json --json
uv run quantlab parity report --result parity.json --out-dir artifacts/parity/report --json
```

## Levels L1..L10

| level | compared content |
|---|---|
| L1_RAW_DATA | raw warehouse bar summary / close hash / index symbols / data version |
| L2_UNIVERSE | eligible universe list (or n_eligible + sha256 for legacy payloads) |
| L3_FACTOR_VALUES | factor scores per symbol |
| L4_SIGNAL_RANKING | ranked/selected symbol order |
| L5_TARGET_HOLDINGS | target weights |
| L6_REBALANCE_ORDERS | requested order (symbol, side, quantity) |
| L7_FILLS | fill (symbol, side, quantity, price) |
| L8_FEES | commission, stamp duty, transfer fee, impact, slippage, total (to the cent) |
| L9_CASH_POSITIONS | available/frozen/unsettled/total cash to the cent + exact holdings |
| L10_NAV | NAV and total equity |

Each trading day record contains `first_divergence_date`, `first_divergence_stage`,
`affected_symbols`, `expected_value`, `actual_value`, `abs_difference`,
`relative_difference`, `root_cause` (+ category), `downstream_impact_summary`, and per-level
details.

Predefined tolerances (`PARITY_TOLERANCES`): `qty = 0` (exact), `weight = 1e-9`,
`factor = 1e-8`, `price = 1e-4`, `fees_cny = 0.005` (cent), `cash_cny = 0.005`,
`equity_cny = 0.01`, `nav = 1e-6`.

Root-cause taxonomy: `DATA_SOURCE_DIFF`, `UNIVERSE_DEFINITION_DIFF`,
`FACTOR_DEFINITION_DIFF`, `RANKING_TIEBREAK_DIFF`, `PORTFOLIO_CONSTRUCTION_DIFF`,
`ORDER_SIZING_DIFF`, `FILL_MODEL_DIFF`, `FEE_MODEL_DIFF`, `ACCOUNTING_DIFF`,
`NAV_VALUATION_DIFF`.

## Shared implementation vs independent reference

Production shared implementation: `execution/costs.py` (fees/slippage),
`execution/rules.py` (board limits/lots), `paper/oms.py` (sizing/state machine),
`paper/broker.py` (fill model), `paper/account.py` (Decimal ledger/CA/delisting).

Independent reference (`operations/reference.py`, does not import those helpers):
`ref_fee`/`ref_fees` (statutory schedule), `ref_lot_rule`/`ref_align_*`, `ref_size_orders`,
`ReferenceExecutor` (open-price fill, limit/suspension/delist/T+1, cash affordability, fees,
cash/positions, dividends/bonus, delisting settlement, mark-to-market).

Cross-check tests (`tests/unit/test_phase7_1_parity.py`):
* fees equal to the cent across 2022/2023/2024 dates, both sides, multiple quantities/prices;
* lot rules for main/ChiNext/STAR/BSE;
* fill/fee/cash/holdings/NAV parity for trade, dividend, bonus, delisting settlement;
* Experiment A fixed signals: L1..L10 identical for 30/50/100% targets;
* each stage mutation detected at its own stage with downstream impact;
* Experiment B independent portfolio construction identical; divergence located at L5;
* read-only Phase 7 gap probe.

## Three experiments

* **A — fixed signals (pure execution/accounting parity)**: frozen predictions are shared;
  L1–L5 are shared by construction; L6–L10 are computed independently by `ReferenceExecutor`.
* **B — fixed factor + universe, independent portfolio construction**:
  `construct_targets_shared` vs `construct_targets_reference`; compares L4/L5.
* **C — full end-to-end from raw data**: same as A with metadata
  `first_divergence_from_raw_data`; when L1–L3 diverge, the first divergence stage localises
  raw-data/universe/factor causes before execution.

## Before/after fix (real parity finding)

Parity initially diverged on a full-investment synthetic target (`{"000001": 0.5,
"000002": 0.5}`, 1M CNY):
* Paper requested orders matched reference sizing (59,000 / 32,900 shares) but fills were
  58,800 / 32,800 (partial by one lot), fees differed by 0.05 CNY, cash by 183.83 CNY,
  NAV by 2e-6; first divergence **L7_FILLS**.
* Root cause: execution used only `available_cash + own order frozen_remaining`, so the
  submission-time pro-rata buy reservation capped each order below true account cash; order
  execution order also depended on hash-derived `order_id`.
* Fix (`paper/oms.py`): release pending BUY reservations to available cash before sequential
  execution (`RELUNFREEZE|<order>|<date>`, idempotent, order meta updated) and deterministic
  execution order `(account, SELL before BUY, symbol, order_id)`.
* After fix: Experiment A is identical at all L1..L10 for 30/50/100% targets (tests
  `test_parity_l1_l10_identical_fixed_signals_and_fields`,
  `test_parity_tight_cash_before_after_fix_note`).

## Deeply locating the known Phase 7 60-day low-amount gap

Known reproduction numbers from Phase 7 (60 trading days, `low_amount_top30` account P001):
paper NAV 0.869980 vs engine 0.875364; paper trades 284 vs engine 355; fees 2,783.94 vs
3,222.11; mean holdings Jaccard 0.8576, min 0.7143.

`analyze_phase7_60d_gap(paper_db, account_id="P001", comparison_json=...)` reads a paper DB
read-only, extracts paper metrics and maps documented engine comparison causes to first
affected parity stages:

| documented Phase 7 difference | first affected stage |
|---|---|
| factor/window-mode boundary selection | L3_FACTOR_VALUES |
| order sizing/sequence + partial/carry rules | L6_REBALANCE_ORDERS (with L7/L9 downstream) |
| Decimal cent rounding | L8_FEES |
| dividend reconciliation vs adj-factor | L9_CASH_POSITIONS |
| no-churn identical targets | L6_REBALANCE_ORDERS |
| rejection policy | L7_FILLS |

Evidence from the fix above: order sequence and per-order cash reservation are real
execution-level causes within that gap family; they are fixed for new runs without
rewriting Phase 7 replay artifacts. The 60-day/250-day replay databases (`artifacts/paper/
replay/phase7_60d`, `phase7_250d`) were not re-run in this development phase because the
worker was restricted to production read-only for runtime export only; the CLI and
`analyze_phase7_60d_gap` are ready for the coordinator to run against copies:
```bash
cp -R /Users/zhiyutian/quantlab/artifacts/paper/replay/phase7_60d /tmp/p71_60d
uv run quantlab parity run --experiment A --paper-db /tmp/p71_60d/paper.sqlite --account P001 --output artifacts/parity/p71_60d_P001.json --json
```
Different legal protocols (e.g. benchmark theoretical NAV vs paper ledger; different
rebalance frequencies) are recorded as labelled differences, never normalised away.
