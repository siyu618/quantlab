# Factor Preprocessing

Source: `src/quantlab/factors/preprocessing.py`, `src/quantlab/research/neutralization.py`.
All operations are **cross-sectional per trading date** using only date `t`
information (Polars `over("date")` expressions or per-date OLS). Tests verify
prefix invariance: adding future dates does not change earlier processed values.

## 1. Configuration

```python
from quantlab.factors.preprocessing import PreprocessConfig, preprocess_panel

cfg = PreprocessConfig(
    winsorize="mad",          # None | mad | std | quantile | winsorize
    winsorize_limit=3.0,      # MAD multiplier (1.4826·MAD scale) or std multiplier
    winsorize_quantile=0.01,  # tail fraction for quantile/winsorize
    standardize="zscore",     # None | zscore | robust_zscore | rank | percentile_rank
    missing_policy="keep",    # drop | keep | median | industry_median
    neutralize=None,          # None | market_cap | industry | industry_market_cap
    min_valid_observations=3,
    drop_infinite=True,
)
res = preprocess_panel(panel_df, cfg, aux=None)   # panel: symbol, date, factor_value
res.frame        # symbol, date, factor_value (processed)
res.validity     # per-date n_rows, n_valid, n_in, n_unique, coverage, is_constant, is_empty
res.summary      # rows in/out, infinite values, constant/empty dates, coverage, config_hash
res.neutralization_status  # not_requested | applied | unavailable raised
```

## 2. Operation definitions

Per date cross-section `x`:

| Step | Method | Formula |
|---|---|---|
| Winsorise | `mad` | `median ± limit · 1.4826 · MAD` (no clip if MAD=0) |
| | `std` | `mean ± limit · std(ddof=1)` (no clip if std=0) |
| | `quantile` / `winsorize` | clip to linear quantiles `[q, 1−q]`, default q=0.01 |
| Standardise | `zscore` | `(x − mean) / std(ddof=0)`; null if std=0 |
| | `robust_zscore` | `(x − median) / (1.4826 · MAD)`; null if MAD=0 |
| | `rank` | average rank (ties share the mean rank), 1-based |
| | `percentile_rank` | average rank / n_valid in `(0, 1]` |
| Missing | `keep` | keep nulls (validity statistics record them) |
| | `drop` | remove null rows |
| | `median` | fill with per-date cross-sectional median |
| | `industry_median` | fill with median within `(date, industry)` using **historical** aux; unavailable without it |
| Neutralise | `market_cap` | per-date OLS residual on `[1, log(market_cap)]` |
| | `industry` | subtract per-date industry mean (industry dummies) |
| | `industry_market_cap` | OLS residual on `[1, log(market_cap), industry dummies]` |

Note on missing policies: factor computation drops rows with null factor
values, so `median` / `industry_median` can only fill rows that are present in
the input panel (e.g. a caller-supplied re-indexed panel with explicit null
rows); they do not resurrect dates removed by factor computation. `drop` /
`keep` and all validity statistics apply to the panel as supplied.

Order: infinite → missing handling → neutralisation → winsorise → standardise →
validity filter (min valid observations, constant cross-section → null) →
finite check.

## 3. Availability in the current warehouse

`exposure_availability(store)` reports:

- **market_cap: unavailable** — the warehouse has no historical free-float or
  total market cap; `stock_list` is a current snapshot without market cap.
- **industry: unavailable** — no historical industry classification exists.

`preprocess_panel(..., neutralize=...)` and `neutralize(...)` raise
`NeutralizationUnavailableError` when historical `aux` is not supplied. Current
snapshots are never backfilled into history. Research artifacts record this
explicitly (`neutralization_availability` in `factor_summary.json` /
`data_quality.json`, and the report "不可用维度" table).

If a user later provides a historical exposure table with columns
`date, symbol, market_cap` and/or `industry`, per-date residualisation works
(covered by tests: residuals have ~zero industry means / zero log-cap
correlation on each date and do not leak across dates).

## 4. Validity & diagnostics

For every date the result records:

- `n_in` finite input observations, `n_rows` output rows, `n_valid` non-null
  processed values, `n_unique`, `coverage = n_valid / n_in`, `is_constant`
  (cross-section ≤ 1 unique value), `is_empty` (0 valid).
- Aggregate summary: infinite values, missing filled/dropped, constant dates,
  empty dates, mean/min coverage, neutralisation status, config hash.
- Cross-section with fewer than `min_valid_observations` or a constant value
  is set to null (a constant factor cannot be ranked).

## 5. Raw vs processed comparison & storage

Research configs keep **both** the raw and processed factor results:

- `FactorAnalysisResult.matrix_raw` / `factor_panel_raw` and
  `matrix_processed` / `factor_panel_processed`; `preprocess_identity` flag.
- When preprocessing is non-identity, the summary stores
  `raw_vs_processed` (raw vs processed primary IC / Rank IC, preprocessing
  validity summary), and `data_quality.json` contains both panels' coverage.
- FactorStore stores `raw` and `preprocessed` panels in separate layers with
  `preprocessing_hash` in the cache key, so raw and processed experiments are
  independent and cached separately.
- A typical experiment: run once with identity preprocessing and once with
  `{winsorize: mad, standardize: zscore}`; both appear as distinct research
  runs and can be compared with `quantlab research compare`.
