# Historical Market Cap, Shares and PIT Reference Data (Phase 3.2)

This document records the observed data sources, endpoints, fields, coverage,
Point-in-Time (PIT) semantics and known gaps for the Phase 3.2 reference
datasets. All probes were executed against real public endpoints on 2026-12-25/26
(AKShare 1.20.94, BaoStock 0.9.4, CSIndex via AKShare). No paid data, API keys,
company-internal data or access-restriction bypass was used.

All new datasets are written through the standard `DataStore.save_fetch_result`
pipeline (raw payload provenance, gaps, version manifest). Existing datasets are
never overwritten: the Phase 3.2 data version `dv_2718f96460ed` extends base
version `dv_aa0f5ec7e4e8` (legacy 17,408 partitions unchanged; 15,400 new
partitions).

## 1. Datasets built

| Dataset | Source / function | Coverage (observed) |
|---|---|---|
| `share_capital` | AKShare `stock_share_change_cninfo` (cninfo p_stock2215) + Baidu `stock_zh_valuation_baidu` implied estimates | 5,842 symbols / 339,064 rows; 5,584 cninfo symbols / 251,160 rows (`effective_date` 1990-12-19..2026-12-26); 258 estimated symbols / 87,904 rows |
| `float_shares_daily` | Extracted from already-stored Sina raw stock-bar payloads (`outstanding_share`, no re-fetch) | 5,572 symbols / 11,575,590 rows; 2015-01-05..2026-12-23 |
| `trading_status_history` | BaoStock `query_history_k_data_plus` (`isST`, `tradestatus`), SH+SZ | 3,930 covered symbols / 13,603 interval+coverage rows; 2,704 symbols with ST/suspension intervals; 1,226 coverage markers; 1,912 symbols failed (provider IP blacklist) → UNKNOWN |
| `industry_csrc` | BaoStock `query_stock_industry(date=...)` at quarter-end snapshots | 49 snapshots, 205,948 rows; 2015-01-30..2026-12-23 |
| `industry_sw` | AKShare `stock_industry_clf_hist_sw()` | 1 partition, 12,950 rows (symbol, start_date, industry_code, update_time) |
| `name_changes` | AKShare SZSE name-change history | 1 partition, 7,524 rows; 1994-01-03..2026-12-25 |
| `index_bars` | existing + CSIndex `ak.index_hist_csindex` for CSI 2000 `932000` | 6 partitions (000001, 000300, 000852, 000905, 399006, 932000), 17,216 rows |
| `index_constituents` | BaoStock / CSIndex constituents | 4 partitions (000300, 000905, 000852, 932000), 98,999 rows |

## 2. Share capital / market cap (P0)

### 2.1 Official share-change events (cninfo p_stock2215)

- Endpoint observed: `https://webapi.cninfo.com.cn/api/stock/p_stock2215`
  via `ak.stock_share_change_cninfo(symbol, start_date, end_date)`.
- Returned fields used: `VARYDATE` 变动日期, `DECLAREDATE` 公告日期,
  `F003N` 总股本 (万股), `F021N` 已流通股份 (万股), `F002V` 变动原因.
- Units: 万股 → multiplied by 10,000 → shares.
- Active SH/SZ/BJ symbols have periodic-report records (~90–120 rows each).
- Delisted symbols return `records=[]` (AKShare raises `KeyError('公告日期')`,
  treated as valid empty result with a gap record).
- `announcement_date` is null for 13,176 of 251,160 cninfo rows (~5.2%); in that
  case `available_date = effective_date`.

**PIT rule:** `available_date = max(effective_date, announcement_date)` when
announcement is known, else `effective_date`. Factors join the latest record with
`available_date <= signal_date`; a future record can never affect an earlier date
(tested in `tests/unit/test_phase32_factors.py`).

### 2.2 Estimated total shares (Baidu, explicitly flagged)

- Endpoint observed: `https://gushitong.baidu.com/opendata` via
  `ak.stock_zh_valuation_baidu(symbol, indicator='总市值', period='全部')`.
- Returns a sparse historical total market-cap series (亿元, roughly
  semi-monthly). Implied total shares = market cap × 1e8 / last close on/before
  the sample date (within 10 calendar days).
- Stored with `source='baidu_valuation_implied'`, `is_estimated=True`,
  `change_reason='implied_from_baidu_total_mcap'`, `float_shares=None`,
  `available_date=effective_date` (market cap observed on that date).
- **Only used for the 258 research-window symbols without cninfo records**
  (mostly delisted names); official cninfo rows always take precedence.
- Accuracy validation against cninfo total shares on a deterministic sample of
  40 active symbols (842 observations): median signed error 0.0000, median
  absolute error 0.0000, p90 absolute error 0.0002, 98.69% within 10%, 99.05%
  within 25%. This checks the formula (market cap ≈ close × shares); it cannot
  validate delisted-only estimates where no cninfo history exists.
- Caveat: between Baidu sample dates the share count is held constant, so for
  estimated symbols market cap tracks price movements rather than intra-period
  share changes. All estimated rows remain explicitly flagged.

### 2.3 Daily float shares (Sina raw payload extraction)

- Sina daily bars (already stored under `data/raw/akshare/stock_bars/`, no new
  network calls) contain `outstanding_share` per trading day.
- Extracted to `float_shares_daily(symbol, date, float_shares, source,
  retrieved_at)` with `effective_date = available_date = trade date`
  (provider-reported daily value, exact trade date).
- Unit check: 000001 on 2024-01-02 = 1.9406e10 shares, matching cninfo
  总股本/已流通股份 1.9406e10 shares (shares, not 万股).
- Coverage: 5,572 symbols / 11.58M rows (2015-01-05..2026-12-23); symbols/rows
  missing are recorded gaps, never imputed.
- `float_market_cap` prefers this daily value; otherwise falls back to cninfo
  `float_shares` as-of `available_date`.

### 2.4 Free-float shares — GAP

No historical free-float share count (excluding restricted/strategic holdings)
was found in legal public sources probed (AKShare, BaoStock, CSIndex). The
`free_float_market_cap` factor is registered with
`data_availability='unavailable'` and returns an empty panel; float shares are
never substituted for free-float shares.

## 3. ST, suspension and delisting (P0)

### 3.1 BaoStock daily `isST` / `tradestatus`

- Endpoint observed: BaoStock `query_history_k_data_plus(code,
  "date,tradestatus,isST", start_date, end_date, frequency="d", adjustflag="3")`.
- Compressed into intervals: `event_type='st'` / `'suspension'`,
  `start_date`, `end_date`, `trading_days`, `source`,
  `retrieved_at`. Range queried: 2015-01-01..2026-12-31.
- **Coverage limitation (recorded gap `baostock_partial_coverage`):** during the
  concurrent build with 6 worker processes, BaoStock blacklisted the IP
  (`10001011 黑名单用户，请与管理员联系`) after 3,930 successful symbol queries.
  1,912 symbols (mostly SH 601xxx/603xxx/605xxx plus some others) failed and are
  stored as **UNKNOWN**, never as non-ST. 2,704 covered symbols have ST and/or
  suspension intervals; 1,226 covered symbols with zero events have an explicit
  `event_type='coverage'` marker row (`start_date=2015-01-01`,
  `end_date=2026-12-31`, `trading_days=0`) so that per-symbol coverage is
  derivable from the dataset itself. Failed symbol list:
  `artifacts/research/phase3_2/data_build/status_failed_symbols.json`.
- ST logic: `st_data_source=legacy` uses SZSE name-change intervals only
  (exchange coverage SZ); `bao` uses BaoStock per-symbol coverage; `merged` takes
  the union. Research mode keeps ST-unknown candidates with a caveat; strict
  mode/filters exclude them. Coverage markers are ignored by interval logic.
- BJ exchange is unsupported by BaoStock (gap); the research universe is SH+SZ.

### 3.2 Delisting / suspensions / limit prices

- `delistings` (existing dataset): SSE+SZSE delisting list with delist dates;
  used only on/after the delisting date for settlement and never to exclude
  stocks before it. Historical delisting announcements and effective dates are
  not available from a legal public endpoint probed here → gap.
- `suspensions` (existing AKShare `stock_tfp_em`): trailing-window only, not a
  complete PIT history → suspension is proxied by missing bars (calendar
  presence) and BaoStock `tradestatus=0` intervals for covered symbols.
- `limit_status`: Eastmoney limit pools retain only recent ~20–30 trading days;
  historical limit prices are not available → theoretical limit-price model is
  used (`limit_price_model=theoretical`), with recorded pools applied where
  covered.

## 4. Industry classification (P1)

- **Primary PIT source:** BaoStock `query_stock_industry(date=...)` at quarter-end
  trading dates from 2015-01-30 to 2026-12-23 (49 snapshots, 205,948 rows).
  Fields: symbol, code, code_name, industry, industryClassification (CSRC),
  updateDate. Snapshot values are used as-of the snapshot date (forward carry
  until the next snapshot, never backward fill).
- **Secondary:** AKShare `stock_industry_clf_hist_sw()` — 12,950 SW 2021 industry
  change rows (symbol, 计入日期, 行业代码, 更新日期) from one call, stored in
  `industry_sw`; not used as the primary neutralisation/matching industry because
  names/codes require mapping and coverage was not verified per date.
- Limitations: quarterly frequency (industry changes between snapshots are
  lagged) and snapshot coverage only for stocks BaoStock returns.

## 5. Index data (P1)

- `index_bars`: existing 000300/000905/000852 etc. plus CSIndex `932000`
  (CSI 2000) daily bars from 2016-01-01 via `ak.index_hist_csindex`.
- `index_constituents`: monthly month-end HS300/CSI500 via BaoStock
  `query_hs300_stocks` / `query_zz500_stocks` (date parameter) plus CSI1000/CSI2000
  current snapshots. **Not flagged as fully PIT:** BaoStock historical
  constituent queries may reflect current membership for some dates; CSI1000/2000
  snapshots are current-only. Therefore constituents are **not used for
  selection or benchmark construction** in Phase 3.2; only the index price bars
  are used as benchmarks.

## 6. Data quality checks and tests

- `tests/unit/test_phase32_factors.py`: PIT available_date precedence (official
  over estimated), future-backfill perturbation invariance, float-share fallback,
  free-float unavailable, hand-checked factor formulas, turnover units, prefix
  invariance.
- `tests/unit/test_phase32_research.py`: eligibility/PIT panel, forward returns
  no-future-perturbation.
- Exp 0 legacy-data invariance: 17,408 base partitions unchanged; metrics
  reproduce Phase 3.1 artifact with 0.0 absolute difference.
- Estimated shares: validation vs cninfo on 40 active symbols (above).

## 7. Reproduce

```bash
# data build (resumable; checkpoints + status under artifacts/research/phase3_2/data_build/)
uv run python scripts/build_phase32_reference_data.py float-shares
uv run python scripts/build_phase32_reference_data.py share-capital --processes 5
uv run python scripts/build_phase32_reference_data.py share-estimates --processes 4
uv run python scripts/build_phase32_reference_data.py status --processes 4
uv run python scripts/build_phase32_reference_data.py status-coverage
uv run python scripts/build_phase32_reference_data.py industry-sw
uv run python scripts/build_phase32_reference_data.py name-changes
uv run python scripts/build_phase32_reference_data.py industry-csrc
uv run python scripts/build_phase32_reference_data.py constituents
uv run python scripts/build_phase32_reference_data.py index-bars
```

**Operational note:** use low concurrency and rate limiting for BaoStock and
cninfo; the build script sets direct HTTP (no system proxy), finite timeouts and
a SIGALRM hard cap per call. Do not run many concurrent BaoStock logins — the
provider blacklists the IP when queried aggressively (observed at 6 workers).
