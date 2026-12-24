"""Known data gaps of the AKShare provider, observed by live probing.

These are recorded permanently in the metadata database (table ``gaps``) so
that ``data status``, ``data validate`` and reports always surface them. Sync
runs may add further, run-specific gap records (e.g. failed calls).

The observations below were made on 2026-12-24 against AKShare 1.20.94; see
``docs/AKSHARE_PROBE.md`` for raw evidence. Re-probe with
``scripts/probe_akshare.py`` when upgrading AKShare.
"""

from __future__ import annotations

from quantlab.providers.base import GapRecord

KNOWN_GAPS: tuple[GapRecord, ...] = (
    GapRecord(
        dataset="st_status",
        code="sh_bj_history_unavailable",
        message=(
            "Historical ST status is only reconstructable for Shenzhen listings from "
            "stock_info_sz_change_name('简称变更') (name changes 1994 -> present, ST detected "
            "from ST/*ST/S*ST/SST prefixes). AKShare 1.20.94 exposes no dated ST history for "
            "Shanghai or Beijing listings; SH/BJ ST status is unavailable (no rows), never "
            "substituted with the current name list."
        ),
    ),
    GapRecord(
        dataset="st_status",
        code="name_based_proxy",
        message=(
            "ST intervals are inferred from short-name changes (a standard proxy): the flag is "
            "derived from the security's short name during each interval. Other risk-warning "
            "labels such as PT are not classified as ST."
        ),
    ),
    GapRecord(
        dataset="suspensions",
        code="incomplete_history",
        message=(
            "stock_tfp_em returns a variable window of suspension records (one record per security, "
            "not a complete point-in-time history). Observed on 2026-12-24: date=20261224 returned "
            "14 rows (停牌时间 2026-12-04..2026-12-28); date=20261201 returned 31; date=20260105 "
            "returned 484; date=20240102 returned 977 (停牌时间 from 2023-12-21). The date parameter "
            "therefore acts as a loose trailing-window bound, not an as-of filter. "
            "stock_calendar_suspend_baidu(date) provides per-date suspension notices for an explicit "
            "date (flaky, cookie-dependent; on 2026-12-24 the probe raised TypeError: 'NoneType' "
            "object is not iterable for date=20240102). Missing dates/symbols mean 'unknown', "
            "not 'not suspended'."
        ),
    ),
    GapRecord(
        dataset="limit_status",
        code="recent_days_only",
        message=(
            "Eastmoney limit pools (stock_zt_pool_em / stock_zt_pool_dtgc_em) only retain recent "
            "trading days: on 2026-12-24 dates 2026-12-04..2026-12-24 returned rows, 2026-12-02 "
            "returned empty, and older dates returned empty or ValueError '跌停股池只能获取最近 30 个"
            "交易日的数据'. Limit status before the retention window is unavailable; missing dates "
            "must not be read as 'no limit event'."
        ),
    ),
    GapRecord(
        dataset="adj_factors",
        code="etf_multiplicative_factor_unavailable",
        message=(
            "stock_zh_a_hist_sina(adjust='hfq-factor') provides multiplicative 后复权 factors for "
            "stocks only. For ETF 510300 Sina exposes only cumulative cash dividends "
            "(fund_etf_dividend_sina). fund_etf_hist_em(adjust='hfq') was observed to be additive "
            "(hfq_close == raw_close + cumulative dividend: 3.453+0.600=4.053 on 2024-01-02, "
            "4.022+0.669=4.691 on 2024-12-31), not a multiplicative factor, so ETF adjustments "
            "are stored as dividend events in etf_dividends instead of adj_factors."
        ),
    ),
    GapRecord(
        dataset="etf_dividends",
        code="ex_date_convention",
        message=(
            "fund_etf_dividend_sina returns cumulative dividends per share (日期, 累计分红). "
            "Per-event dividend_per_share is derived as the consecutive difference; zero-cumulative "
            "placeholder rows observed for 510500/512100 (e.g. 510500 2022-08-26 and 2022-08-29 "
            "both 0.0) are dropped because they are not dividend events. The date is treated as the "
            "ex-date and cash is credited to shares held at the previous close. Dividend tax is "
            "not modeled for ETFs (configurable in the backtest)."
        ),
    ),
    GapRecord(
        dataset="index_bars",
        code="csi2000_932000_unavailable",
        message=(
            "中证2000 (932000) daily bars could not be fetched live on 2026-12-24 with AKShare "
            "1.20.94: index_zh_daily_sina('sh932000') raised KeyError('date'), "
            "index_zh_daily_tx('sh932000') returned empty, and index_zh_hist_em('932000') / "
            "index_zh_daily_em('csi932000') failed with Eastmoney SSLError/rate limiting. The "
            "other five benchmark indices (000001, 000300, 000905, 000852, 399006) succeeded via "
            "Sina. No synthetic substitute is stored; index_bars has no 932000 rows until an "
            "upstream source is reachable."
        ),
    ),
    GapRecord(
        dataset="stock_list",
        code="snapshot_not_point_in_time",
        message=(
            "stock_list is a current snapshot assembled from SSE main board/STAR, SZSE A-share "
            "list and BSE list (5584 symbols on 2026-12-24), with board and listing date. It is "
            "not a point-in-time constituent history; delisted names are in delistings."
        ),
    ),
    GapRecord(
        dataset="delistings",
        code="exchange_coverage",
        message=(
            "Coverage is SSE (stock_info_sh_delist) + SZSE (stock_info_sz_delist); AKShare 1.20.94 "
            "has no BSE delisting-list endpoint. Only A-share codes are kept (B shares filtered). "
            "SSE's field 暂停上市日期 is normalized to delist_date; spot checks (600297 广汇汽车 "
            "2024-08-28, 600290 *ST华仪 2024-01-16) match termination dates."
        ),
    ),
    GapRecord(
        dataset="index_bars",
        code="sina_missing_amount",
        message=(
            "index_zh_daily_sina returns date/open/high/low/close/volume only; amount and pct_chg "
            "are null for Sina-sourced index rows. index_zh_hist_em (Eastmoney) is a fallback but "
            "was rate-limited during probing."
        ),
    ),
    GapRecord(
        dataset="stock_bars",
        code="eastmoney_rate_limit",
        message=(
            "stock_zh_a_hist_em (Eastmoney push2his) returned Push2RateLimitError then SSLError "
            "during probing. stock_bars therefore uses stock_zh_a_hist_sina as primary with "
            "stock_zh_a_hist_tx and stock_zh_a_hist_em as fallbacks."
        ),
    ),
    GapRecord(
        dataset="etf_bars",
        code="sina_ignores_date_range",
        message=(
            "fund_etf_hist_sina ignores date ranges and returns full history; standardized rows are "
            "filtered to the requested range, raw payloads retain what the source returned. "
            "fund_etf_hist_em(adjust='qfq') failed with an SSLError during probing."
        ),
    ),
)


def static_gaps_for(dataset: str | None = None) -> list[GapRecord]:
    if dataset is None:
        return list(KNOWN_GAPS)
    return [g for g in KNOWN_GAPS if g.dataset == dataset]
