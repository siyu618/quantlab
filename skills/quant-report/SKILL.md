---
name: quant-report
description: Use when generating, regenerating, inspecting or presenting quantlab HTML research reports (Phase 2 Chinese portfolio Plotly report or Phase 1 single-asset report) from saved experiment artifacts, or summarizing experiments honestly.
---

# quant-report — generate and present research reports

> **Phase 3.1:** `uv run quantlab experiment report` generates the Chinese 25-section
> interactive report `artifacts/experiments/phase3_1/report.html` and
> `summary.md` from saved experiment artifacts (byte-identical regeneration).
> Title: 《A股选股策略对照实验与负Alpha研究 2016—2025》. Inspect in a browser
> before delivery; see `quant-experiment` and `docs/PHASE3_1_RESULTS.md`.

Source: `src/quantlab/report/portfolio_html.py` (Phase 2 portfolio report),
`src/quantlab/report.py` (Phase 1 single-asset report); CLI:
`quantlab report generate`, `quantlab backtest show/compare/list`.

## When to use this skill

- Generating the Chinese interactive HTML report for a portfolio or single-asset
  run, or regenerating it from saved artifacts (must be byte-identical).
- Answering "show me the report / results / comparison / in-sample vs OOS /
  cost sensitivity" for a run.
- Presenting a summary (`summary.md`/`metrics.json`/report path) to a user or
  coordinator without fabricating or hiding caveats.

## Commands and I/O

```bash
# regenerate report from saved artifacts (default: latest run)
uv run quantlab report generate --run-id <run_id> [--output PATH] [--json]
# JSON: {run_id, run_kind: "portfolio"|"backtest", report_path}

# inspect a run without the browser
uv run quantlab backtest show --run-id <run_id> --json
uv run quantlab backtest compare <id_a> <id_b> --json   # same_data_version + metric deltas B-A
uv run quantlab backtest list --json
```

Default paths: `artifacts/backtests/<run_id>/report.html` (portfolio and
single-asset Phase 1 runs), `summary.md`, `metrics.json`, `data_quality.json`.

## Report contents (Phase 2 portfolio, Chinese, self-contained Plotly)

1. Strategy overview & config (including cost model, execution model, lot
   rules, delisting/stale policies, universe filters, hashes, versions)
2. Core metric cards (return, annualized, max DD, Sharpe/Sortino/Calmar,
   turnover, trades/rejections)
3. Cumulative NAV curves: strategy vs equal-weight universe vs index (with
   drawdown subplot)
4. Cumulative excess return chart
5. Drawdown curve (in NAV chart)
6. Annual return bars
7. Monthly return heatmap
8. Rolling Sharpe
9. Rolling volatility
10. Daily position count / exposure charts
11. Turnover / trading cost / rejection charts & tables
12. Sample in-sample vs out-of-sample table
13. Yearly metrics table
14. Positions detail (period-end) & recent trades table
15. Corporate actions (dividends, bonus/transfer, pay-date, delisting
    settlement)
16. Data quality & known limitations: notes, recorded gaps, coverage caveats,
    bar hygiene, corporate-action resolution, ST/limit coverage
17. Reproducibility: git commit/branch/dirty, python/deps, seed, timings, peak
    RSS, config/input hash, data/factor/strategy versions, data provenance
18. Disclaimer (research validation only; not investment advice)

Charts support zoom, hover tooltips and legend toggling (Plotly); Plotly.js is
embedded in the first chart, so the report opens offline with no CDN. A single
`report.html` ≈ 5.6 MB for a 10-year run (~4.7 MB Plotly.js).

## Key behaviours / acceptance criteria

- [ ] Report is generated **only from saved artifacts** (`metrics.json`,
      `metadata.json`, `nav.parquet`, `trades.parquet`, `orders.parquet`,
      `rejected_orders.parquet`, `positions.parquet`,
      `corporate_actions.parquet`) — never recomputes metrics from data.
- [ ] Regeneration is byte-identical: `report generate` twice gives the same
      SHA-256 (verified in `tests/integration/test_portfolio_cli.py` and for the
      headline run in `docs/PHASE2_RESULTS.md`). If it differs, the run likely
      predates the two-pass generation fix or metrics/metadata changed — re-run
      the backtest.
- [ ] Missing data / approximations are explicit in the report: research vs
      strict universe mode, ST-SH/BJ gap, limit model, dividend pay-date
      assumption, corporate-action reconciliation counts, delisting policy and
      haircut, stale valuation policy, index price vs total-return caveat.
- [ ] Benchmarks clearly labelled: 000905 is a gross price index (no
      dividends); equal-weight universe is gross with dividends.
- [ ] Negative results are reported as-is, with the limitation and sensitivity
      context; never re-label or cherry-pick.
- [ ] When reporting to others include: run_id, report path, data version,
      config_hash/input_hash, git commit, key metrics, benchmark comparison,
      cost and delisting sensitivity, known gaps, and the disclaimer.

## Error handling

- `portfolio run ... not found in metadata database` → run `backtest list` to
  find the run id (or run the backtest first).
- `missing metrics.json` / `missing nav.parquet` / missing artifacts directory →
  artifacts were moved/deleted or the run failed; re-run the backtest.
- `report error: ...` → check `quantlab backtest show --run-id <id> --json` for
  run status and data_quality; do not hand-edit artifact JSON.
- Charts empty for a run (e.g. no trades / no benchmark) → check notes and
  `benchmark_index` availability; report tables still render placeholders.

## Presenting results

Use the numbers from `metrics.json`/`show --json` (or the report), quote units
and formulas (annualisation 252, rf 0, etc.), state in/out-of-sample windows
exactly, and distinguish strategy vs benchmark vs equal-weight universe. Mention
that the report opens locally in any browser and requires no network.

---

# Phase 3 factor report additions

```bash
uv run quantlab research report --id <research_id> [--output PATH] [--json]            # report.html
uv run quantlab research report --id <research_id> --overview [--output PATH] --json   # factor_library_overview.html
uv run quantlab research overview --id <research_id> --json
```

- `report.html` (self-contained Chinese Plotly, offline): 24 sections — summary
  cards, definition/formula, data coverage, IC/RankIC time series, cumulative
  IC, histograms, monthly IC heatmaps, quantile bars + non-overlapping NAV,
  theoretical long-short, decay/turnover/cost, extreme rank tables & charts
  (cumulative vs exclusive absolute/percentile), Top-N curve, rank×year
  heatmap, value bins/scatter, nonlinearity classification, yearly & stability/
  regime breakdowns (market_cap/industry listed unavailable), correlation
  heatmap, missing-return & delisting bias, conclusions, limitations, next
  steps, reproducibility info. Deterministic `div_id`s → byte-identical
  regeneration from saved artifacts.
- `factor_library_overview.html`: static interactive overview over all factors —
  search, category filter, FDR filter, tail-failure / monotonic filters,
  sortable columns, row detail with definition, formula, hypothesis, metrics
  and 10-group bar chart (inline HTML, no server).
- Verify visually in a browser that charts render, no blank panels, tables
  scroll instead of overflowing, Chinese text displays; check the report footer
  disclaimer and data version/research id.
- Never hand-edit report numbers; regenerate from artifacts.
