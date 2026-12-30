# Execution Parity Framework (7.1.2)

Module: `src/quantlab/operations/parity.py`, independent reference
`src/quantlab/operations/reference.py`. CLI:

```bash
uv run quantlab parity run --experiment A --paper-db <isolated copy.sqlite> --account P001 --output parity.json --json
uv run quantlab parity run --experiment B --input days.json --top-n 3 --json
uv run quantlab parity run --experiment C --paper-db <isolated copy.sqlite> --account P001 --json
uv run quantlab parity compare --left levels_a.json --right levels_b.json --json
uv run quantlab parity explain --result parity.json --json
uv run quantlab parity report --result parity.json --out-dir artifacts/parity/report --json
```

## Levels L1..L10

| level | compared content |
|---|---|
| L1_RAW_DATA | raw warehouse bar summary / close hash / index symbols |
| L2_UNIVERSE | eligible universe (list, or n_eligible + eligible sha256 for legacy payloads) |
| L3_FACTOR_VALUES | factor scores per selected symbol |
| L4_SIGNAL_RANKING | frozen signal ranking / selected order |
| L5_TARGET_HOLDINGS | target weights |
| L6_REBALANCE_ORDERS | requested order (symbol, side, quantity) |
| L7_FILLS | fill (symbol, side, quantity, price) |
| L8_FEES | commission, stamp duty, transfer fee, impact, slippage, total (cent) |
| L9_CASH_POSITIONS | available/frozen/unsettled/total cash to cent + exact holdings |
| L10_NAV | NAV and total equity |

Per-day records contain `first_divergence_date`, `first_divergence_stage`,
`affected_symbols`, `expected_value`, `actual_value`, `abs_difference`,
`relative_difference`, `root_cause` (+ category), `downstream_impact_summary`,
and per-level details. Tolerances: `qty=0`, `weight=1e-9`, `factor=1e-8`,
`price=1e-4`, `fees_cny=0.005`, `cash_cny=0.005`, `equity_cny=0.01`, `nav=1e-6`.

Root-cause taxonomy: `DATA_SOURCE_DIFF`, `UNIVERSE_DEFINITION_DIFF`,
`FACTOR_DEFINITION_DIFF`, `RANKING_TIEBREAK_DIFF`, `PORTFOLIO_CONSTRUCTION_DIFF`,
`ORDER_SIZING_DIFF`, `FILL_MODEL_DIFF`, `FEE_MODEL_DIFF`, `ACCOUNTING_DIFF`,
`NAV_VALUATION_DIFF`.

## Shared implementation vs independent reference

Production shared implementation: `execution/costs.py`, `execution/rules.py`,
`paper/oms.py`, `paper/broker.py`, `paper/account.py` (+ `paper/pipeline.py`).

Independent reference:
* `operations/reference.py`: independent fee schedule, lot rules, sizing, fill/limit/
  suspension/delist/T+1, cash/positions accounting, dividends/bonus, delisting settlement
  (does not import the production helpers).
* `IndependentSignalBuilder` (in `parity.py`): clean-room L1-L5 recomputation from the raw
  loaded research panel — eligibility rules replicated in explicit numpy, factor formulas
  implemented directly on dense raw arrays (rolling amount mean, return volatility, reversal,
  rolling max, rolling OLS residual std, PIT float market cap, seeded random selection),
  ranking/tie-break and equal-weight target construction implemented locally. The panel
  loader is shared raw-data infrastructure; no paper payload values are copied.
* Experiment A (fixed signals) intentionally shares the frozen L1-L5 inputs by design and
  independently recomputes L6-L10 execution/accounting.
* Experiment C (full end-to-end) uses `IndependentSignalBuilder` for L1-L5 and
  `ReferenceExecutor` for L6-L10, then compares all ten levels against the paper DB.

## Synthetic / pre-fix regression tests

`tests/unit/test_phase7_1_parity.py` and `tests/unit/test_phase7_1_review_fixes.py` cover
fees to cent, lot rules, fill/fee/cash/holdings/NAV/trade/dividend/bonus/delisting parity,
L1-L10 equality for fixed signals, stage-mutation localisation, Experiment B construction,
Experiment C clean-room builder unit test, and `test_parity_pre_fix_l7_divergence_reproduced`
which repeats the pre-fix broker arithmetic (58,800 / 32,800 shares) versus the post-fix
reference protocol (59,000 / 32,700) and asserts first divergence at `L7_FILLS` with
downstream `L8_FEES -> L9_CASH_POSITIONS -> L10_NAV`.

## Real-data parity experiments (isolated copies, read-only sources)

Setup (copies only; production artifacts/data opened read-only; no production writes):

```bash
mkdir -p /tmp/p71_parity
cp /Users/zhiyutian/quantlab/artifacts/paper/replay/phase7_60d/paper.sqlite /tmp/p71_parity/phase7_60d.sqlite
cp /Users/zhiyutian/quantlab/artifacts/paper/replay/phase7_250d/paper.sqlite /tmp/p71_parity/phase7_250d.sqlite
# market data read read-only from /Users/zhiyutian/quantlab/data via DataStore without init();
# experiments run via quantlab.operations.parity.experiment_a / experiment_c with one
# MarketData.prepare_range(...) per window and one IndependentSignalBuilder panel per DB.
```

Run scope: **60 trading days (2026-09-30..2026-12-29) for all 7 paper accounts** and
**250 trading days (2025-12-18..2026-12-29) for all 7 paper accounts** (at least 3
representative required; all 7 were run).

### Independent L1-L5 result

Across every account and every compared day in both windows, L1 raw data, L2 universe,
L3 factor values, L4 signal ranking and L5 target holdings were **identical** (0 divergent
days at any of L1-L5) between the clean-room `IndependentSignalBuilder` and the frozen
paper payloads. Every first real divergence is therefore at execution/accounting (L6/L7),
not at raw data, universe, factor, ranking or target construction.

### 60-day pre-fix Phase 7 replay copies (Experiment A and C agree)

| account | dates | divergent days | first divergence | first stage | root cause counts | L1-L5 div |
|---|---|---|---|---|---|---|
| P001 low_amount | 60 | 0 | — | — | — | 0 |
| P002 min_float_mcap | 60 | 45 | 2026-10-28 | L7_FILLS | FILL 4 / ACCOUNTING 33 / ORDER_SIZING 8 | 0 |
| P003 low_vol | 60 | 0 | — | — | — | 0 |
| P004 ivol_proxy | 60 | 0 | — | — | — | 0 |
| P005 max_lottery_low | 60 | 0 | — | — | — | 0 |
| P006 reversal20 | 60 | 20 | 2026-12-02 | L7_FILLS | FILL 1 / ACCOUNTING 16 / ORDER_SIZING 3 | 0 |
| P007 random_seed | 60 | 10 | 2026-12-16 | L7_FILLS | FILL 1 / ACCOUNTING 8 / ORDER_SIZING 1 | 0 |

All 60-day first divergences are `L7_FILLS` with downstream `L8_FEES -> L9_CASH_POSITIONS
-> L10_NAV`. Aggregate evidence (no raw trade rows committed): P002 2026-10-28 had 14
reference fills vs 13 pre-fix paper fills (one buy partially filled ~81 % of requested,
one buy rejected insufficient cash, one filled 200 shares larger); fees 120.71 vs 125.32;
cash 30,167.84 vs 30,149.28; NAV 0.893189 vs 0.893866. P007 2026-12-16 had two partial
buy differences (one ~35 % filled vs full, one larger in paper); fees 866.95 vs 866.86;
NAV diff 4.2e-5. No held-dividend ex-date on these 60d first divergence dates; root cause
is the pre-fix OMS per-order cash-freeze cap + hash-derived order sequence vs the post-fix
protocol (available-cash release before sequential execution and deterministic
`(SELL, symbol, order_id)` order). P001 had no partial/cash-tight orders in this window
and is identical at all ten levels.

### 250-day pre-fix Phase 7 replay copies (Experiment A and C agree)

| account | dates | divergent days | first divergence | first stage | root cause counts | L1-L5 div |
|---|---|---|---|---|---|---|
| P001 low_amount | 250 | 190 | 2026-03-24 | L7_FILLS | FILL 6 / ACCOUNTING 147 / ORDER_SIZING 37 | 0 |
| P002 min_float_mcap | 250 | 190 | 2026-03-24 | L7_FILLS | FILL 11 / ACCOUNTING 143 / ORDER_SIZING 36 | 0 |
| P003 low_vol | 250 | 215 | 2026-02-09 | L6_REBALANCE_ORDERS | ORDER_SIZING 8 / ACCOUNTING 206 / FEE 1 | 0 |
| P004 ivol_proxy | 250 | 215 | 2026-02-09 | L6_REBALANCE_ORDERS | ORDER_SIZING 21 / ACCOUNTING 194 | 0 |
| P005 max_lottery_low | 250 | 215 | 2026-02-09 | L6_REBALANCE_ORDERS | ORDER_SIZING 18 / ACCOUNTING 196 / FEE 1 | 0 |
| P006 reversal20 | 250 | 190 | 2026-03-24 | L7_FILLS | FILL 5 / ACCOUNTING 148 / ORDER_SIZING 37 | 0 |
| P007 random_seed | 250 | 140 | 2026-06-08 | L6_REBALANCE_ORDERS | ORDER_SIZING 22 / ACCOUNTING 118 | 0 |

Two real root causes are evidenced:

1. **Ex-dividend sizing equity inflation (L6_REBALANCE_ORDERS)** — first seen 2026-02-09
   (P003/P004/P005) and 2026-06-08 (P007). On an ex-dividend date the pre-fix pipeline
   credited dividend cash in step 5 and OMS sized orders from the temporarily inflated
   `accounts.total_equity` (previous-day stale market value + new cash dividend), double
   counting the dividend in sizing equity. Aggregate example P003 2026-02-09: 3 held
   dividend payers credited 1,680 CNY before sizing (previous marked equity 1,008,276.04);
   paper ordered one board lot more on each of 3 buys (2,600 shares total) than the
   independent side at identical signal closes. **Fixed** in current code: pipeline step 6
   passes the last marked `nav_history.total_equity` as `equity_override` to
   `OMS.apply_targets`; a fresh replay is identical.
2. **Pre-fix per-order cash reservation + order sequence (L7_FILLS)** — first seen
   2026-03-24 (P001/P002/P006) and in the 60d P002/P006/P007 dates. Matches the synthetic
   pre-fix regression (58,800/32,800 vs 59,000/32,700). **Fixed** in current code
   (`paper/oms.py` buy-freeze release before sequential execution, deterministic ordering).

These historical Phase 7 replay DBs were generated before the Phase 7.1 OMS/equity-sizing
fixes and are preserved read-only (never mutated); their divergences against the
post-fix reference are the *before* evidence.

### Before/after fix comparison (60d, same frozen predictions, fresh isolated replay)

A fresh 60-day isolated replay (`HISTORICAL_REPLAY`, same copied frozen predictions/protocol,
current code) was run with `after` code. Results are reported as observed:

| account | Phase 7 pre-fix NAV | after-fix NAV | pre-fix trades | after-fix trades | pre-fix fees | after-fix fees |
|---|---|---|---|---|---|---|
| P001 low_amount | 0.869980 | 0.869980 | 284 | 284 | 2,783.94 | 2,783.94 |
| P002 min_float_mcap | 0.728056 | 0.729036 | 147 | 148 | 1,473.66 | 1,478.85 |
| P003 low_vol | 1.018214 | 1.018214 | 374 | 374 | 5,650.91 | 5,650.91 |
| P004 ivol_proxy | 0.947474 | 0.947474 | 458 | 458 | 7,410.93 | 7,410.93 |
| P005 max_lottery_low | 0.979573 | 0.979573 | 451 | 451 | 7,006.41 | 7,006.41 |
| P006 reversal20 | 0.598940 | 0.597592 | 418 | 416 | 5,364.91 | 5,377.66 |
| P007 random_seed | 0.818127 | 0.816259 | 670 | 670 | 10,643.58 | 10,641.50 |

Fresh after-fix replay statuses: 41 COMPLETED / 19 COMPLETED_WITH_WARNINGS; all 7 paper
account reconciliations pass.

After-fix parity on the fresh 60d DB: all 7 accounts identical at L1-L10 for P001/P003/
P004/P005/P006/P007 and P002 after float32 factor-panel storage precision emulation in the
independent builder (`float_market_cap` is stored from the float32 factor panel in the
frozen signal engine; relative differences were ~3e-8).

Known Phase 7 engine comparison for 60d P001 (from the preserved read-only comparison
artifact): paper NAV 0.869980 vs engine 0.875364; paper trades 284 vs engine 355; paper fees
2,783.94 vs engine 3,222.11; mean Jaccard 0.8576, min 0.7143. P001 is unchanged by the
execution fixes because it had no partial/cash-tight orders or held-dividend ex-dates in
this window; its residual gap vs the Phase 2 engine is therefore **upstream of execution**
(L3/L4 factor/universe implementation differences documented in the engine comparison JSON,
plus L6 order sizing/sequence, L8 rounding and L9 dividend-vs-adj-factor reconciliation).
The comparison JSON's first differing day is 2026-09-30 (identical 30-holding set; fees
306.51 vs 306.58, paper daily return 0.003229 vs engine 0.0, NAV normalization/rounding),
i.e. an L8/L10 accounting/rounding difference at day 1 followed by upstream L3/L4 boundary
selection differences over the window. Exact engine-side L1-L5 values are not present in
the preserved comparison artifact, so engine L1-L10 could not be recomputed without
re-running the Phase 2 engine; the paper-side L1-L10 parity above is exact. No engine
result or old artifact was mutated.

### Delisting haircut disclosure

`delisted_haircut` defaults to `0.0` in `PipelineConfig`/`BrokerConfig`, so delisted
positions settle at last valid close (optimistic loss recognition; no haircut). The
historical replays used 0.0; no parity experiment changes it. This is disclosed as a
model assumption, not a parity failure.

`analyze_phase7_60d_gap(paper_db, account_id, comparison_json)` remains available as a
read-only helper mapping the documented Phase 7 difference text to parity stages.


## Evidence hygiene (round-2 review)

The real experiment result JSONs were produced on isolated copies and live only in the
temporary local directory `/tmp/p71_parity/` (NOT committed; docs retain compact aggregate
summaries only — no raw trade rows or large artifacts). Final result directories are
`final_60d_C`, `final_after60d_C` and `results_250d_C`; the earlier intermediate
`results_60d_C/P002_C.json` (before float32 storage-precision emulation for
`float_market_cap`) is superseded. A fresh 250d after-fix full replay was NOT re-run
(disclosed); engine-side L1-L5 values were not present in the preserved Phase 7 comparison
artifact, so engine L1-L10 was not recomputed (disclosed). `IndependentSignalBuilder` shares
the raw panel loader/strategy registry and L1/L2 warehouse read path; eligibility, factor
formulas, ranking/targets are clean-room and `float_market_cap` matches the frozen engine's
float32 factor-panel storage precision (disclosed).
