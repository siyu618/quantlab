---
name: quant-review
description: Use when reviewing a quantlab backtest or engine change for look-ahead bias, survivorship bias, data leakage, time alignment, adjustment/dividend double counting, false fills, cash/accounting errors, OOS contamination, metric mistakes or reproducibility problems — or before reporting results.
---
> **Phase 3.5:** for the unified bias audit (`quantlab audit ...`), multi-factor alpha/ML models, lightweight risk model, portfolio optimization, walk-forward, local model registry and shadow forward validation, use the new skills `quant-bias-audit`, `quant-alpha`, `quant-risk`, `quant-portfolio`, `quant-model`, `quant-walkforward`, `quant-shadow` and see `docs/PHASE3_5_*.md`.


> **Phase 3.2:** additionally check (see `docs/PHASE3_2_REVIEW.md` for real bugs
> caught): shared factor/date caches keyed by override-panel content hash and
> reference-bundle signature; research-panel PIT eligibility matching the
> engine exactly (execution-date delisting, ST on signal or execution date,
> listing age `day_idx + 1 - listing_pos`); ADV20 defined as trailing 20-day
> average with missing days as zero turnover (never reject a tradable stock for
> a prior suspension), and combined conservative+ADV caps taking the tighter
> limit; exp10 summaries validating live implementation fingerprint, data
> version, full grid (7×100) and checked exp0 baseline; shadow ledger
> write-once on prediction *content* (provenance changes → `identical_content`);
> theoretical double-sort turnover as equal-weight one-way traded fraction;
> report numbers/headings derived from artifacts (no hard-coded headline values).


# quant-review — adversarial review and acceptance checks

> **Phase 3.1:** additionally check seeded-random determinism/uniformity,
> PIT risk-filter timing (no future delist/ST), paired random ordering, batch vs
> single-run equality, account isolation, checkpoint/resume guards, report
> byte-identical regeneration, and the gap-reconciliation ledger/selection checks
> (`docs/EXECUTION_GAP_ANALYSIS.md`, `docs/PHASE3_1_REVIEW.md`).

Use this skill before trusting, reporting or merging any quantlab backtest
result or engine change. It encodes the checks that caught real bugs in Phase 2
(see `docs/PHASE2_REVIEW.md`).

## When to use this skill

- Reviewing a new/modified factor, strategy, execution rule, corporate-action
  handling, portfolio rule, metric or report section.
- Before quoting any result to a user/coordinator or committing a result doc.
- When a result looks too good or too bad, or differs from expectation.
- Reproducing/validating an experiment artifact set.

Read `AGENTS.md`, `CLAUDE.md`, `docs/BACKTEST_ENGINE.md`,
`docs/TRADING_RULES.md`, `docs/PHASE2_DESIGN.md` and the relevant skill
(`quant-factor`, `quant-backtest`, `quant-report`, `quant-data`).

## Commands

```bash
# 1) automated invariants
uv run ruff check .
uv run pytest -q                                   # all unit + synthetic integration tests
# focused suites
uv run pytest tests/unit/test_portfolio_engine.py -q       # look-ahead, rules, accounting, hand-calc
uv run pytest tests/unit/test_factors.py -q                # formula + prefix invariance
uv run pytest tests/unit/test_universe.py -q               # calendar, tri-state, PIT universe
uv run pytest tests/unit/test_execution_accounting.py -q   # fees, lots, limits, identity
uv run pytest tests/unit/test_analytics.py -q              # metric formulas
uv run pytest tests/integration/test_portfolio_cli.py -q   # CLI + artifacts + byte-identical report

# 2) real-data reproducibility / report checks
uv run quantlab backtest replay --run-id <id> --json         # hashes/metrics/trades/NAV match
uv run quantlab report generate --run-id <id> --json
shasum -a 256 artifacts/backtests/<id>/report.html           # compare before/after

# 3) data caveats
uv run quantlab data validate
uv run quantlab data audit --no-report --json > /tmp/audit.json   # completeness, status, CA coverage

# 4) inspect artifacts for the review checklist
#   trades/orders/signals/nav/positions/corporate_actions in artifacts/backtests/<id>/
```

## Review checklist (with failure examples to look for)

### Look-ahead / leakage
- [ ] Signals at close *t* use only data ≤ *t*; orders fill at next open; no
      same-close fill; last-day signal not filled.
- [ ] Factor/pipeline prefix invariance: truncate bars after cutoff → earlier
      factor values, signals, trades and NAV unchanged. Future price changes,
      future listing/delisting, future corporate actions must not alter past
      decisions.
- [ ] No negative shifts / centred windows / back-fill in factor code (`grep -rn
      "shift(-" src/quantlab/` should find none in the engine/factor path).
- [ ] Adjusted prices used only for signals; raw prices for execution/NAV.

### Survivorship / universe
- [ ] Universe from reference master (`stock_list` + `delistings` with
      list/delist dates), not only symbols with downloaded bar files.
- [ ] Delisted-later names selectable before `delist_date`; excluded on/after;
      future listings not selected before `list_date`; no-bar delisted names
      reported not invented.
- [ ] `universe_mode` (research vs strict) labelled honestly; research is not
      "strict point-in-time"; SH/BJ ST gap stated.

### Execution realism / false fills
- [ ] Missing/zero-volume bars block trading; last close carried; limit model
      documented (theoretical open-only vs recorded covered dates); intraday
      limit touch not treated as unfillable.
- [ ] T+1 sellable; board lots/odd-lot rules; cash never negative; sells before
      buys; volume cap (if enabled) uses prior-day volume only.
- [ ] Order statuses/rejection reasons logged; partial fills explained; no
      hidden fills at signal close or at a price not in the bar.

### Accounting / corporate actions
- [ ] Daily identity `nav = cash + position_value + dividends_receivable` on
      every day; cash ≥ 0; shares ≥ 0.
- [ ] No double counting: raw price drop + dividend cash/bonus shares; passing
      `adj_factors` does not change NAV/trades.
- [ ] Pay-date handling: deferred dividends in receivable, spendable only on/
      after `pay_date`; unknown pay date flagged `pay_date_assumed`.
- [ ] Corporate-action reconciliation counts inspected (`derived`, `reconciled`,
      `ignored` in `info.corporate_actions.resolution`); derived events logged
      with source/derived; audit `corporate_action_coverage` reviewed.
- [ ] Delisting policy: settlement at last close (or haircut), no dead-capital
      freeze; stress tests (0/50/100%) reported; legacy mark-only policies not
      used silently for headline results.
- [ ] Long suspension: carried at last close or configured stale haircut; not
      silently disappearing.

### Portfolio / metrics / OOS
- [ ] Target weights respect max_weight, cash buffer, min/max positions,
      custom weight validation; deterministic ranking ties; no-churn lot
      alignment; unsellable holdings handled.
- [ ] Metric formulas match `docs/BACKTEST_ENGINE.md` §5; hand-computed tests
      pass; benchmark definitions clear (000905 price index excludes
      dividends; equal-weight universe includes dividends).
- [ ] In-sample / out-of-sample split frozen before OOS runs; no OOS tuning;
      parameter changes documented; factor diagnostics not confused with
      tradable returns (missing forward returns drop delistings).

### Reproducibility / artifacts
- [ ] `config_hash`, `input_hash`, `data_version`, strategy/factor versions
      present; git commit/dirty fingerprint recorded; replay matches; report
      regeneration byte-identical.
- [ ] Raw data, large artifacts, `data/`, `artifacts/`, `.venv/` not committed.
- [ ] Report/notes state assumptions, data gaps, limitations and disclaimer;
      synthetic test data never presented as research results.

## Report format

Classify findings as **P0** (wrong results/capital freeze), **P1**
(correctness/reproducibility/model completeness), **P2** (minor/audit UX).
For each: evidence (file/line or observed artifact), impact, fix, regression
test. Fix P0/P1 before quoting results; re-run affected backtests and update
docs/artifacts. If a suspicion is unfounded, record the check and evidence so
future reviews don't repeat it.

## Error handling

- Failing invariant test → fix code, not the test expectation; never relax
  no-look-ahead/cost/accounting rules to improve returns.
- Replay mismatch → code or data changed; re-run from a clean commit and
  confirm data version.
- Unexplained P&L → cross-check selected-name forward returns (adjusted) and
  corporate-action log; inspect rejected orders / delisting settlements.
- Data gap discovered → record in audit/docs; do not fill with guessed values.

## Acceptance criteria

- [ ] All automated tests + ruff pass.
- [ ] P0/P1 findings resolved with regression tests and re-run results.
- [ ] Independent cross-validation present (hand-computed reference scenario
      and/or independent return check).
- [ ] Results/report updated with exact commands, data version and observed
      numbers; residual risks listed.

---

# Phase 3 review additions (factor research platform)

Additional checks before reporting factor research results:

```bash
# full suite (135 Phase 1/1.5/2 tests preserved + Phase 3 tests)
uv run ruff check .
uv run pytest -q

# independent Phase 2 engine reference check on real artifacts (no engine imports)
uv run python scripts/verify_phase2_reference.py --run-id p3_rev20_baseline --json
# -> all_passed; checks factor values, no-lookahead perturbation, timing, fees,
#    cash/share ledgers, dividends/bonus, delisting settlement, NAV identity,
#    benchmark ratios, suspension/missing-bar honesty

# research reproducibility & report determinism
uv run quantlab research replay --id <research_id> --json     # core artifacts byte-identical
uv run quantlab research report --id <research_id> --json     # report.html byte-identical
uv run python scripts/run_phase3_research_experiments.py      # exp2/4/5/7 structured comparisons
uv run python scripts/run_phase3_portfolio_variants.py        # exp3/4/5 engine backtests
```

Phase 3 checklist:
- [ ] Forward returns are evaluation-only (never in factor inputs/universe);
      three samples (complete_case / delisting_adjusted / execution_aware)
      clearly distinguished; missing ratios by horizon/year reported.
- [ ] Execution-aware exit is mark-to-market at the target (no looking back to
      sell earlier on limit-down/suspension — regression test exists); entry
      delay, limit-up, suspension, delisting haircut and cost schedules checked.
- [ ] Overlapping-label significance: naive t not used alone; HAC (lag H−1),
      non-overlap t and optional block bootstrap reported; BH-FDR for batch.
- [ ] Quantile NAV uses non-overlapping rebalancing; overlapping means never
      compounded; theoretical long-short vs long-only non-overlap separated.
- [ ] Extreme rank bands labelled cumulative vs exclusive; percentile bands
      correct; future delisting/ST attribution only (never used as filters).
- [ ] Preprocessing per-date only (prefix invariance); neutralisation reports
      unavailable without historical aux; no current-status backfill.
- [ ] Window conventions stated (valid_observations vs trading_days), span cap
      & stale rows reported; trading_days missing bars not silently filled.
- [ ] Survivorship / delisting: delisted holdings settled, not frozen; complete
      case bias quantified; no future delist exclusion filters.
- [ ] Reproducibility: config_hash/input_hash/data_version recorded; replay and
      report regeneration byte-identical; failed experiments retained.
- [ ] Honesty: exploratory vs confirmatory labelled; 2023–2025 contamination
      disclosed; no parameter tuning on OOS; costs/lots/cash drag noted when
      comparing research labels to engine backtests.

> **Phase 4.1**: production research execution is generic (Research Spec V2 → compiler → operator DAG → executor with artifact lineage/cache); no research_id dispatch; review spec rather than per-study Python; see `docs/PHASE4_1_REVIEW.md`.
