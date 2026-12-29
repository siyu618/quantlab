"""Unit tests for AKShareProvider normalization and call/retry behaviour.

These tests use fake AKShare modules with pandas DataFrames whose columns
mirror the live AKShare 1.20.94 outputs observed by ``scripts/probe_akshare.py``.
No network calls are made.
"""

from __future__ import annotations

import datetime as dt
import ssl
from typing import Any

import pandas as pd
import polars as pl
import pytest

from quantlab.providers.akshare_provider import (
    AKShareProvider,
    is_st_name,
    normalize_symbol,
    sina_etf_symbol,
    sina_index_symbol,
    sina_stock_symbol,
    stock_exchange,
)
from quantlab.providers.call import RateLimiter, RetryConfig, execute_call, is_retryable
from quantlab.symbols import normalize_symbols


class _RaiseRateLimit(Exception):
    pass


_RaiseRateLimit.__name__ = "Push2RateLimitError"


def _provider(ak_obj: Any, **kwargs: Any) -> AKShareProvider:
    kwargs.setdefault("retry", RetryConfig(max_attempts=2, base_delay=0.0, rate_limit_base_delay=0.0))
    return AKShareProvider(
        ak_module=ak_obj,
        sleep_fn=lambda _s: None,
        clock_fn=lambda: 0.0,
        now_fn=lambda: "2026-01-01T00:00:00+00:00",
        today_fn=lambda: dt.date(2026, 12, 24),
        **kwargs,
    )


# ------------------------------------------------------------- symbol helpers
def test_symbol_normalization() -> None:
    assert normalize_symbol("sh600519") == "600519"
    assert normalize_symbol("510300.SH") == "510300"
    assert normalize_symbol("1") == "000001"
    assert normalize_symbols(["600519", "sz000001"]) == ["600519", "000001"]
    assert stock_exchange("600519") == "SH"
    assert stock_exchange("000001") == "SZ"
    assert stock_exchange("920992") == "BJ"
    assert sina_stock_symbol("600519") == "sh600519"
    assert sina_etf_symbol("510300") == "sh510300"
    assert sina_etf_symbol("159915") == "sz159915"
    assert sina_index_symbol("000300") == "sh000300"
    assert sina_index_symbol("399001") == "sz399001"
    assert sina_index_symbol("sh000905") == "sh000905"
    with pytest.raises(ValueError):
        normalize_symbol("ABCDEF")


def test_st_name_detection() -> None:
    assert is_st_name("ST星源")
    assert is_st_name("*ST华仪")
    assert is_st_name("ST 星 源")
    assert is_st_name("S*ST前锋")
    assert is_st_name("SST华塑")
    assert not is_st_name("GST星源")
    assert not is_st_name("平安银行")
    assert not is_st_name("退市绿庭")
    assert not is_st_name(None)


# -------------------------------------------------------------- calendar etc.
class FakeAK:
    __version__ = "0.0-fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _log(self, name: str, **kwargs: Any) -> None:
        self.calls.append((name, kwargs))

    def calendar_trade_date_hist_sina(self) -> pd.DataFrame:
        self._log("calendar_trade_date_hist_sina")
        return pd.DataFrame({"trade_date": [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 2)]})

    def stock_info_sh_name_code(self, symbol: str = "主板A股") -> pd.DataFrame:
        self._log("stock_info_sh_name_code", symbol=symbol)
        if symbol == "主板A股":
            return pd.DataFrame({"证券代码": ["600000", "600001"], "证券简称": ["浦发银行", "邯郸钢铁"], "上市日期": ["1999-11-10", "1998-01-22"]})
        return pd.DataFrame({"证券代码": ["688001"], "证券简称": ["华兴源创"], "上市日期": ["2019-07-22"]})

    def stock_info_sz_name_code(self, symbol: str = "A股列表") -> pd.DataFrame:
        self._log("stock_info_sz_name_code", symbol=symbol)
        return pd.DataFrame(
            {"板块": ["主板", "创业板"], "A股代码": ["000001", "300750"], "A股简称": ["平安银行", "宁德时代"], "A股上市日期": ["1991-04-03", "2018-06-11"]}
        )

    def stock_info_bj_name_code(self) -> pd.DataFrame:
        self._log("stock_info_bj_name_code")
        return pd.DataFrame({"证券代码": ["920000"], "证券简称": ["安徽凤凰"], "上市日期": ["2020-12-23"]})

    def stock_info_sh_delist(self, symbol: str = "全部") -> pd.DataFrame:
        self._log("stock_info_sh_delist", symbol=symbol)
        return pd.DataFrame(
            {
                "公司代码": ["600290", "900953"],
                "公司简称": ["*ST华仪", "凯马Ｂ"],
                "上市日期": ["2000-11-06", "1998-06-24"],
                "暂停上市日期": ["2024-01-16", "2024-07-05"],
            }
        )

    def stock_info_sz_delist(self, symbol: str = "终止上市公司") -> pd.DataFrame:
        self._log("stock_info_sz_delist", symbol=symbol)
        if symbol == "暂停上市公司":
            return pd.DataFrame()
        return pd.DataFrame(
            {
                "证券代码": ["000005", "200011"],
                "证券简称": ["ST星源", "深物业B"],
                "上市日期": ["1990-12-10", "1992-03-30"],
                "终止上市日期": ["2024-04-26", "2024-05-01"],
            }
        )

    def stock_zh_a_hist_sina(self, **kwargs: Any) -> pd.DataFrame:
        self._log("stock_zh_a_hist_sina", **kwargs)
        if kwargs.get("adjust") == "hfq-factor":
            return pd.DataFrame({"date": ["2024-06-19", "1900-01-01"], "hfq_factor": ["8.239", "1.0"]})
        return pd.DataFrame(
            {
                "date": ["2024-01-02", "2024-01-03"],
                "open": [1715.0, 1681.11],
                "high": [1718.19, 1695.22],
                "low": [1678.10, 1676.33],
                "close": [1685.01, 1694.0],
                "volume": [3215644.0, 2022929.0],
                "amount": [5.44e9, 3.41e9],
                "outstanding_share": [1.256e9, 1.256e9],
                "turnover": [0.00256, 0.00161],
            }
        )

    def stock_zh_a_hist_tx(self, **kwargs: Any) -> pd.DataFrame:
        self._log("stock_zh_a_hist_tx", **kwargs)
        return pd.DataFrame(
            {
                "date": [dt.date(2024, 1, 2)],
                "open": [1715.0],
                "close": [1685.01],
                "high": [1718.19],
                "low": [1678.10],
                "volume": [3215600.0],
                "turnover": [0.0026],
                "amount": [5.440082e9],
            }
        )

    def stock_zh_a_hist_em(self, **kwargs: Any) -> pd.DataFrame:
        self._log("stock_zh_a_hist_em", **kwargs)
        raise _RaiseRateLimit("rate limited")

    def fund_etf_hist_sina(self, symbol: str = "sh510300") -> pd.DataFrame:
        self._log("fund_etf_hist_sina", symbol=symbol)
        return pd.DataFrame(
            {
                "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 4)],
                "open": [3.502, 3.446, 3.442],
                "high": [3.502, 3.46, 3.442],
                "low": [3.451, 3.428, 3.387],
                "close": [3.453, 3.443, 3.413],
                "volume": [942930578.0, 1061750273.0, 1666152481.0],
                "amount": [3269676679.0, 3654757871.0, 5674869534.0],
                "postVol": [None, None, None],
                "postAmt": [None, None, None],
            }
        )

    def fund_etf_hist_em(self, **kwargs: Any) -> pd.DataFrame:
        self._log("fund_etf_hist_em", **kwargs)
        return pd.DataFrame(
            {
                "日期": ["2024-01-02"],
                "开盘": [3.502],
                "收盘": [3.453],
                "最高": [3.502],
                "最低": [3.451],
                "成交量": [9429306],
                "成交额": [3.269677e9],
                "振幅": [1.46],
                "涨跌幅": [-1.31],
                "涨跌额": [-0.046],
                "换手率": [1.41],
            }
        )

    def fund_etf_dividend_sina(self, symbol: str = "sh510300") -> pd.DataFrame:
        self._log("fund_etf_dividend_sina", symbol=symbol)
        return pd.DataFrame({"日期": [dt.date(2023, 1, 16), dt.date(2024, 1, 18)], "累计分红": [0.600, 0.669]})

    def index_zh_daily_sina(self, symbol: str = "sh000300") -> pd.DataFrame:
        self._log("index_zh_daily_sina", symbol=symbol)
        return pd.DataFrame(
            {
                "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
                "open": [3431.0, 3395.0],
                "high": [3440.0, 3400.0],
                "low": [3420.0, 3380.0],
                "close": [3431.09, 3394.5],
                "volume": [1.0e10, 1.1e10],
            }
        )

    def index_zh_daily_tx(self, **kwargs: Any) -> pd.DataFrame:
        self._log("index_zh_daily_tx", **kwargs)
        return pd.DataFrame(
            {
                "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
                "open": [3431.0, 3395.0],
                "close": [3431.09, 3394.5],
                "high": [3440.0, 3400.0],
                "low": [3420.0, 3380.0],
                "volume": [1.0e10, 1.1e10],
                "turnover": [0.01, 0.011],
                "amount": [3.5e11, 3.6e11],
            }
        )

    def index_zh_hist_em(self, **kwargs: Any) -> pd.DataFrame:
        self._log("index_zh_hist_em", **kwargs)
        raise ConnectionError("eastmoney down")

    def stock_history_dividend_detail(
        self, symbol: str = "600519", indicator: str = "分红", date: str = ""
    ) -> pd.DataFrame:
        self._log("stock_history_dividend_detail", symbol=symbol, indicator=indicator)
        return pd.DataFrame(
            {
                "公告日期": ["2024-06-20", "2024-01-01", "2024-04-01", "2024-03-01"],
                "送股": [0, 0, 10, 0],
                "转增": [2.0, 0, 0, 0],
                "派息": [25.6, float("nan"), 0, 10.0],
                "进度": ["实施", "不分配", "实施", "预案"],
                "除权除息日": ["2024-06-26", pd.NaT, "2024-04-10", "2024-05-01"],
                "股权登记日": ["2024-06-25", pd.NaT, "2024-04-09", "2024-04-30"],
                "红股上市日": [pd.NaT, pd.NaT, "2024-04-12", pd.NaT],
            }
        )

    def stock_fhps_detail_em(self, symbol: str = "300073") -> pd.DataFrame:
        self._log("stock_fhps_detail_em", symbol=symbol)
        return pd.DataFrame(
            {
                "报告期": ["2023-12-31"],
                "送转股份-送转总比例": [3.0],
                "送转股份-送股比例": [1.0],
                "送转股份-转股比例": [2.0],
                "现金分红-现金分红比例": [25.6],
                "股权登记日": ["2024-06-25"],
                "除权除息日": ["2024-06-26"],
                "方案进度": ["实施分配"],
            }
        )

    def stock_info_sz_change_name(self, symbol: str = "简称变更") -> pd.DataFrame:
        self._log("stock_info_sz_change_name", symbol=symbol)
        return pd.DataFrame(
            {
                "变更日期": ["2003-04-16", "2003-05-09", "2004-05-18", "2021-05-06", "2024-03-01"],
                "证券代码": ["000005", "000005", "000005", "000005", "200011"],
                "证券简称": ["ST 星 源", "*ST 星源", "世纪星源", "ST星源", "深物业B"],
                "变更前简称": ["世纪星源"] * 5,
                "变更后简称": ["ST 星 源", "*ST 星源", "世纪星源", "ST星源", "ST物业B"],
            }
        )

    def stock_tfp_em(self, date: str = "20240101") -> pd.DataFrame:
        self._log("stock_tfp_em", date=date)
        return pd.DataFrame(
            {
                "序号": [0, 1],
                "代码": ["603958", "000859"],
                "名称": ["哈森股份", "国风新材"],
                "停牌时间": ["2024-12-12", "2024-12-02"],
                "停牌截止时间": ["2024-12-25", "2024-12-13"],
                "停牌期限": ["连续停牌", "连续停牌"],
                "停牌原因": ["拟筹划重大资产重组", "拟筹划发行股份购买资产事项"],
                "所属市场": ["上交所主板", "深交所主板"],
                "预计复牌时间": ["2024-12-26", "2024-12-16"],
            }
        )

    def stock_calendar_suspend_baidu(self, date: str = "20240102") -> pd.DataFrame:
        self._log("stock_calendar_suspend_baidu", date=date)
        return pd.DataFrame(
            {
                "股票代码": ["603958", "00712"],
                "股票简称": ["哈森股份", "卡姆丹克太阳能"],
                "交易所代码": ["SH", "HK"],
                "停牌时间": ["2024-01-02", "2024-01-02"],
                "复牌时间": ["2024-01-03", "2024-01-04"],
                "停牌事项说明": ["重要事项未公告", "短暂停止买卖"],
                "市场类型": ["ab", "hk"],
            }
        )

    def stock_zt_pool_em(self, date: str = "20241223") -> pd.DataFrame:
        self._log("stock_zt_pool_em", date=date)
        if date < "20261204":
            return pd.DataFrame()
        return pd.DataFrame(
            {
                "序号": [1],
                "代码": ["002005"],
                "名称": ["德豪润达"],
                "涨跌幅": [10.10101],
                "最新价": [2.18],
                "成交额": [34559331.0],
                "流通市值": [3.8e9],
                "总市值": [3.8e9],
                "换手率": [0.9],
                "封板资金": [4.1e7],
                "首次封板时间": ["092500"],
                "最后封板时间": ["092500"],
                "炸板次数": [0],
                "涨停统计": ["1/1"],
                "连板数": [1],
                "所属行业": ["小家电"],
            }
        )

    def stock_zt_pool_dtgc_em(self, date: str = "20241223") -> pd.DataFrame:
        self._log("stock_zt_pool_dtgc_em", date=date)
        if date < "20261204":
            raise ValueError("跌停股池只能获取最近 30 个交易日的数据")
        return pd.DataFrame(
            {
                "序号": [1],
                "代码": ["601777"],
                "名称": ["千里科技"],
                "涨跌幅": [-10.0145],
                "最新价": [6.20],
                "成交额": [724835680.0],
                "流通市值": [2.8e10],
                "总市值": [2.8e10],
                "动态市盈率": [274.0],
                "换手率": [2.53],
                "封单资金": [312225.0],
                "最后封板时间": ["150000"],
                "板上成交额": [2.0e9],
                "连续跌停": [2],
                "开板次数": [8],
                "所属行业": ["乘用车"],
            }
        )


@pytest.fixture
def fake_ak() -> FakeAK:
    return FakeAK()


def test_trade_calendar_normalization(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_trade_calendar()
    assert res.complete
    assert res.standard.columns == ["trade_date"]
    assert res.standard["trade_date"].to_list() == [dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    assert res.raws[0].frame.columns == ["trade_date"]
    assert res.calls[0].function == "calendar_trade_date_hist_sina"


def test_stock_list_combines_exchanges(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_stock_list()
    assert res.complete
    df = res.standard
    assert df.height == 6
    by_symbol = {r["symbol"]: r for r in df.to_dicts()}
    assert by_symbol["600000"]["exchange"] == "SH"
    assert by_symbol["600000"]["board"] == "main"
    assert by_symbol["688001"]["board"] == "star"
    assert by_symbol["300750"]["exchange"] == "SZ"
    assert by_symbol["300750"]["board"] == "chinext"
    assert by_symbol["920000"]["exchange"] == "BJ"
    assert by_symbol["920000"]["board"] == "bse"
    assert by_symbol["000001"]["list_date"] == dt.date(1991, 4, 3)
    assert by_symbol["600000"]["as_of_date"] == dt.date(2026, 12, 24)
    assert len(res.raws) == 4
    assert [c.function for c in res.calls] == ["stock_info_sh_name_code"] * 2 + ["stock_info_sz_name_code", "stock_info_bj_name_code"]


def test_stock_list_partial_failure_is_incomplete(fake_ak: FakeAK) -> None:
    def boom() -> pd.DataFrame:
        raise ConnectionError("SZSE down")

    fake_ak.stock_info_sz_name_code = boom  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_stock_list()
    assert res.complete is False
    assert res.standard.height == 4  # SH + BJ only
    assert any(c.status == "error" for c in res.calls)


def test_delistings_filters_b_shares_and_maps_fields(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_delistings()
    assert res.complete
    df = res.standard
    assert df["symbol"].to_list() == ["000005", "600290"]
    by_symbol = {r["symbol"]: r for r in df.to_dicts()}
    assert by_symbol["600290"]["delist_date"] == dt.date(2024, 1, 16)
    assert by_symbol["600290"]["exchange"] == "SH"
    assert by_symbol["000005"]["delist_date"] == dt.date(2024, 4, 26)
    assert by_symbol["000005"]["list_date"] == dt.date(1990, 12, 10)
    assert any(c.function == "stock_info_sz_delist" and c.status == "empty" for c in res.calls)


def test_stock_bars_sina_primary(fake_ak: FakeAK) -> None:
    p = _provider(fake_ak)
    res = p.get_stock_bars("600519", dt.date(2024, 1, 1), dt.date(2024, 1, 31))
    assert res.complete
    df = res.standard
    assert df.columns == [
        "symbol", "date", "open", "high", "low", "close", "volume", "amount",
        "pct_chg_pct", "turnover_rate_pct", "source",
    ]
    row = df.row(0, named=True)
    assert row["symbol"] == "600519"
    assert row["volume"] == pytest.approx(3215644.0)  # already in shares
    assert row["pct_chg_pct"] is None
    assert row["turnover_rate_pct"] == pytest.approx(0.256)
    assert row["source"] == "akshare:stock_zh_a_hist_sina"
    # Raw payload retains provider-native columns.
    assert "outstanding_share" in res.raws[0].frame.columns
    assert fake_ak.calls[-1] == (
        "stock_zh_a_hist_sina",
        {"symbol": "sh600519", "period": "daily", "start_date": "20240101", "end_date": "20240131", "adjust": ""},
    )


def test_stock_bars_fallback_to_tx_when_sina_fails(fake_ak: FakeAK) -> None:
    def fail_sina(**kwargs: Any) -> pd.DataFrame:
        raise ssl.SSLError("EOF occurred")

    fake_ak.stock_zh_a_hist_sina = fail_sina  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=2, base_delay=0.0)).get_stock_bars(
        "600519", dt.date(2024, 1, 1), dt.date(2024, 1, 31)
    )
    assert res.complete is True
    assert res.standard["source"].unique().to_list() == ["akshare:stock_zh_a_hist_tx"]
    statuses = [(c.function, c.status) for c in res.calls]
    assert ("stock_zh_a_hist_sina", "error") in statuses
    assert ("stock_zh_a_hist_tx", "ok") in statuses
    assert any(g.code == "source_fallback" for g in res.gaps)
    assert res.standard["volume"][0] == pytest.approx(3215600.0)


def test_stock_bars_all_sources_fail_is_incomplete(fake_ak: FakeAK) -> None:
    def boom(**kwargs: Any) -> pd.DataFrame:
        raise ConnectionError("down")

    fake_ak.stock_zh_a_hist_sina = boom  # type: ignore[method-assign]
    fake_ak.stock_zh_a_hist_tx = boom  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, rate_limit_max_attempts=1, base_delay=0.0, rate_limit_base_delay=0.0)).get_stock_bars(
        "600519", dt.date(2024, 1, 1), dt.date(2024, 1, 31)
    )
    assert res.complete is False
    assert res.standard.height == 0
    assert any(c.function == "stock_zh_a_hist_em" and "Push2RateLimitError" in (c.error or "") for c in res.calls)
    assert any(g.code == "all_sources_failed" for g in res.gaps)


def test_etf_bars_sina_filters_range_and_keeps_raw(fake_ak: FakeAK) -> None:
    p = _provider(fake_ak)
    res = p.get_etf_bars("510300", dt.date(2024, 1, 2), dt.date(2024, 1, 3))
    assert res.complete
    df = res.standard
    assert df.height == 2
    assert df["date"].to_list() == [dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    assert df["source"].unique().to_list() == ["akshare:fund_etf_hist_sina"]
    assert df["volume"][0] == pytest.approx(942930578.0)
    assert df["amount"][0] == pytest.approx(3269676679.0)
    assert res.raws[0].frame.height == 3  # raw payload unfiltered (source ignores date range)
    assert fake_ak.calls[-1] == ("fund_etf_hist_sina", {"symbol": "sh510300"})


def test_etf_bars_em_fallback_converts_lots_to_shares(fake_ak: FakeAK) -> None:
    def fail(**kwargs: Any) -> pd.DataFrame:
        raise ConnectionError("sina down")

    fake_ak.fund_etf_hist_sina = fail  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_etf_bars(
        "510300", dt.date(2024, 1, 2), dt.date(2024, 1, 2)
    )
    assert res.complete
    row = res.standard.row(0, named=True)
    assert row["source"] == "akshare:fund_etf_hist_em"
    assert row["volume"] == pytest.approx(942930600.0)  # 9,429,306 lots * 100
    assert row["pct_chg_pct"] == pytest.approx(-1.31)
    assert row["turnover_rate_pct"] == pytest.approx(1.41)


def test_etf_dividends_derives_per_event_amount(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_etf_dividends("510300")
    assert res.complete
    rows = res.standard.to_dicts()
    assert [r["ex_date"] for r in rows] == [dt.date(2023, 1, 16), dt.date(2024, 1, 18)]
    assert rows[0]["dividend_per_share"] == pytest.approx(0.600)
    assert rows[1]["dividend_per_share"] == pytest.approx(0.069)
    assert rows[1]["cumulative_dividend_per_share"] == pytest.approx(0.669)
    assert rows[0]["source"] == "akshare:fund_etf_dividend_sina"
    assert res.raws[0].frame.columns == ["日期", "累计分红"]


def test_index_bars_tencent_fallback_preserves_amount(fake_ak: FakeAK) -> None:
    def fail_sina(symbol: str = "sh000300") -> pd.DataFrame:
        raise KeyError("date")

    fake_ak.index_zh_daily_sina = fail_sina  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_index_bars(
        "000300", dt.date(2024, 1, 1), dt.date(2024, 1, 31)
    )
    assert res.complete
    rows = res.standard.to_dicts()
    assert rows[0]["source"] == "akshare:index_zh_daily_tx"
    assert rows[0]["amount"] == pytest.approx(3.5e11)
    assert rows[0]["turnover_rate_pct"] == pytest.approx(1.0)
    assert any(g.code == "source_fallback" for g in res.gaps)
    assert any(c.function == "index_zh_daily_sina" and c.status == "error" for c in res.calls)
    tx_call = next(c for c in res.calls if c.function == "index_zh_daily_tx")
    assert tx_call.params["symbol"] == "sh000300"


def test_stock_dividends_sina_units_and_filters(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_stock_dividends("600519")
    assert res.complete
    rows = res.standard.to_dicts()
    # Only two implemented events with a valid ex-date and non-zero action.
    assert [str(r["ex_date"]) for r in rows] == ["2024-04-10", "2024-06-26"]
    by_date = {str(r["ex_date"]): r for r in rows}
    apr = by_date["2024-04-10"]
    assert apr["cash_dividend_per_share"] == 0.0
    assert apr["bonus_shares_per_share"] == pytest.approx(1.0)  # 10送10 -> 1 share/share
    assert apr["transfer_shares_per_share"] == 0.0
    jun = by_date["2024-06-26"]
    assert jun["cash_dividend_per_share"] == pytest.approx(2.56)  # 25.6 per 10 shares
    assert jun["transfer_shares_per_share"] == pytest.approx(0.2)  # 2.0 per 10 shares
    assert jun["bonus_shares_per_share"] == 0.0
    assert str(jun["record_date"]) == "2024-06-25"
    assert jun["plan_progress"] == "实施"
    assert jun["source"] == "akshare:stock_history_dividend_detail"
    assert res.calls[0].function == "stock_history_dividend_detail"
    assert res.calls[0].params == {"symbol": "600519", "indicator": "分红"}


def test_stock_dividends_falls_back_to_eastmoney(fake_ak: FakeAK) -> None:
    def fail_sina(**kwargs: Any) -> pd.DataFrame:
        raise ConnectionError("sina down")

    fake_ak.stock_history_dividend_detail = fail_sina  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_stock_dividends(
        "300073"
    )
    assert res.complete
    row = res.standard.row(0, named=True)
    assert row["source"] == "akshare:stock_fhps_detail_em"
    assert row["cash_dividend_per_share"] == pytest.approx(2.56)
    assert row["bonus_shares_per_share"] == pytest.approx(0.1)
    assert row["transfer_shares_per_share"] == pytest.approx(0.2)
    assert str(row["ex_date"]) == "2024-06-26"
    assert any(g.code == "source_fallback" for g in res.gaps)


def test_stock_dividends_all_sources_fail_is_incomplete(fake_ak: FakeAK) -> None:
    def boom(**kwargs: Any) -> pd.DataFrame:
        raise ConnectionError("down")

    fake_ak.stock_history_dividend_detail = boom  # type: ignore[method-assign]
    fake_ak.stock_fhps_detail_em = boom  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_stock_dividends(
        "600519"
    )
    assert res.complete is False
    assert res.standard.height == 0
    assert any(g.code == "all_sources_failed" for g in res.gaps)


def test_etf_dividends_filters_zero_cumulative_placeholder_rows(fake_ak: FakeAK) -> None:
    def rows(symbol: str = "sh510500") -> pd.DataFrame:
        return pd.DataFrame(
            {
                "日期": [
                    dt.date(2015, 4, 15),
                    dt.date(2022, 8, 26),
                    dt.date(2022, 8, 29),
                    dt.date(2024, 5, 17),
                    dt.date(2025, 1, 16),
                    dt.date(2026, 1, 16),
                ],
                "累计分红": [0.0, 0.0, 0.0, 0.087, 0.178, 0.24],
            }
        )

    fake_ak.fund_etf_dividend_sina = rows  # type: ignore[method-assign]
    res = _provider(fake_ak).get_etf_dividends("510500")
    assert res.complete
    out = res.standard.to_dicts()
    assert [str(r["ex_date"]) for r in out] == ["2024-05-17", "2025-01-16", "2026-01-16"]
    assert [round(r["dividend_per_share"], 6) for r in out] == [0.087, 0.091, 0.062]
    assert all(r["dividend_per_share"] > 0 for r in out)


def test_adj_factors_hfq_event_table(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_adj_factors("600519")
    assert res.complete
    rows = res.standard.to_dicts()
    assert [r["effective_date"] for r in rows] == [dt.date(1900, 1, 1), dt.date(2024, 6, 19)]
    assert rows[0]["hfq_factor"] == pytest.approx(1.0)
    assert rows[1]["hfq_factor"] == pytest.approx(8.239)
    assert fake_ak.calls[-1][1]["adjust"] == "hfq-factor"
    assert fake_ak.calls[-1][1]["symbol"] == "sh600519"


def test_index_bars_sina_null_amount(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_index_bars("000300", dt.date(2024, 1, 1), dt.date(2024, 1, 31))
    assert res.complete
    df = res.standard
    assert df.height == 2
    row = df.row(0, named=True)
    assert row["symbol"] == "000300"
    assert row["amount"] is None
    assert row["source"] == "akshare:index_zh_daily_sina"
    assert fake_ak.calls[-1] == ("index_zh_daily_sina", {"symbol": "sh000300"})


def test_st_status_intervals_from_szse_name_changes(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_st_status()
    assert res.complete
    rows = res.standard.to_dicts()
    # 000005 is ST/*ST from 2003-04-16 through 2004-05-18 (adjacent ST events merged),
    # then non-ST 2004-05-18 -> 2021-05-06, then ST from 2021-05-06 onward.
    assert [r["symbol"] for r in rows] == ["000005", "000005"]
    assert rows[0]["start_date"] == dt.date(2003, 4, 16)
    assert rows[0]["end_date"] == dt.date(2004, 5, 18)
    assert rows[1]["start_date"] == dt.date(2021, 5, 6)
    assert rows[1]["end_date"] is None
    assert rows[1]["st_name"] == "ST星源"
    # B-share code 200011 is not in the A-share ST output.
    assert all(r["symbol"].startswith(("0", "3")) for r in rows)


def test_st_status_reports_uncovered_sh_symbols(fake_ak: FakeAK) -> None:
    res = _provider(fake_ak).get_st_status(["600519", "000005"])
    assert res.complete
    assert res.standard.height == 2
    assert any(g.code == "uncovered_symbols" and "600519" in g.message for g in res.gaps)


def test_suspensions_primary_and_baidu_dates(fake_ak: FakeAK) -> None:
    p = _provider(fake_ak)
    res = p.get_suspensions(dates=["20240102"])
    assert res.complete
    rows = res.standard.to_dicts()
    sources = {r["source"] for r in rows}
    assert sources == {"akshare:stock_tfp_em", "akshare:stock_calendar_suspend_baidu"}
    baidu = [r for r in rows if r["source"].endswith("baidu")]
    assert len(baidu) == 1  # HK row filtered out
    assert baidu[0]["symbol"] == "603958"
    assert baidu[0]["resume_date"] == dt.date(2024, 1, 3)
    primary = [r for r in rows if r["source"] == "akshare:stock_tfp_em"]
    assert primary[0]["exchange"] in ("SH", "SZ")
    assert all(r["coverage_note"] for r in rows)


def test_suspensions_baidu_failure_is_partial(fake_ak: FakeAK) -> None:
    def fail(date: str = "20240102") -> pd.DataFrame:
        raise RuntimeError("cookie timeout")

    fake_ak.stock_calendar_suspend_baidu = fail  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_suspensions(dates=["20240102"])
    assert res.complete is False
    assert res.standard.height == 2  # primary rows still returned
    assert any(g.code == "fetch_incomplete" for g in res.gaps)


def test_limit_status_maps_pools_and_skips_retention(fake_ak: FakeAK) -> None:
    p = _provider(fake_ak)
    res = p.get_limit_status([dt.date(2026, 12, 23), dt.date(2026, 12, 1)])
    assert res.complete is True  # old date is "skipped", not an unresolved error
    rows = res.standard.to_dicts()
    types = {(r["trade_date"], r["limit_type"]) for r in rows}
    assert (dt.date(2026, 12, 23), "up") in types
    assert (dt.date(2026, 12, 23), "down") in types
    up = next(r for r in rows if r["limit_type"] == "up")
    assert up["symbol"] == "002005"
    assert up["close"] == pytest.approx(2.18)
    assert up["streak"] == pytest.approx(1.0)
    down = next(r for r in rows if r["limit_type"] == "down")
    assert down["streak"] == pytest.approx(2.0)  # 连续跌停
    statuses = {(c.function, c.params["date"]): c.status for c in res.calls}
    assert statuses[("stock_zt_pool_dtgc_em", "20261201")] == "skipped"
    assert any(g.code == "retention_window_skip" for g in res.gaps)


# ------------------------------------------------------------ retry/limiter
def test_retry_then_success_with_exponential_backoff() -> None:
    state = {"n": 0}
    sleeps: list[float] = []

    def flaky() -> pl.DataFrame:
        state["n"] += 1
        if state["n"] < 3:
            raise ssl.SSLError("transient")
        return pl.DataFrame({"a": [1]})

    res = execute_call(
        dataset="x",
        function="flaky",
        params={},
        fn=flaky,
        retry=RetryConfig(max_attempts=3, base_delay=1.0),
        sleep_fn=sleeps.append,
        clock_fn=lambda: 0.0,
        now_fn=lambda: "t",
    )
    assert res.call.status == "ok"
    assert res.attempts == 3
    assert sleeps == [1.0, 2.0]


def test_rate_limit_uses_longer_backoff_and_fewer_attempts() -> None:
    sleeps: list[float] = []
    calls = {"n": 0}

    def limited() -> pl.DataFrame:
        calls["n"] += 1
        raise _RaiseRateLimit("IP rate limited")

    res = execute_call(
        dataset="x",
        function="limited",
        params={},
        fn=limited,
        retry=RetryConfig(max_attempts=5, base_delay=1.0, rate_limit_max_attempts=2, rate_limit_base_delay=15.0),
        sleep_fn=sleeps.append,
        clock_fn=lambda: 0.0,
        now_fn=lambda: "t",
    )
    assert res.call.status == "error"
    assert calls["n"] == 2
    assert sleeps == [15.0]
    assert "Push2RateLimitError" in (res.call.error or "")


def test_non_retryable_value_error_not_retried() -> None:
    calls = {"n": 0}

    def bad() -> pl.DataFrame:
        calls["n"] += 1
        raise ValueError("跌停股池只能获取最近 30 个交易日的数据")

    res = execute_call(
        dataset="x",
        function="bad",
        params={},
        fn=bad,
        retry=RetryConfig(max_attempts=5),
        sleep_fn=lambda _s: None,
        clock_fn=lambda: 0.0,
        now_fn=lambda: "t",
    )
    assert res.call.status == "error"
    assert calls["n"] == 1
    assert not is_retryable(ValueError("x"))
    assert is_retryable(ssl.SSLError("x"))


def test_rate_limiter_enforces_min_interval() -> None:
    limiter = RateLimiter(min_interval_s=1.0)
    now = {"t": 100.0}
    sleeps: list[float] = []

    def clock() -> float:
        return now["t"]

    def sleep(s: float) -> None:
        sleeps.append(s)
        now["t"] += s

    limiter._clock = clock  # type: ignore[method-assign]
    limiter._sleep = sleep  # type: ignore[method-assign]
    limiter.wait()
    now["t"] += 0.4
    limiter.wait()
    assert sleeps == [pytest.approx(0.6)]
    assert limiter._last == pytest.approx(101.0)


def test_provider_id_includes_version(fake_ak: FakeAK) -> None:
    p = _provider(fake_ak)
    assert p.provider_id == "akshare==0.0-fake"
    assert AKShareProvider.__name__ == "AKShareProvider"


def test_stock_bars_stale_primary_range_falls_back_to_tx(fake_ak: FakeAK) -> None:
    # Fake Sina has only 2024-01-02/03; requesting 2024-01-04 alone yields an
    # empty filtered range from a reachable source -> fall back instead of
    # declaring an explicit empty range.
    def tx_jan4(**kwargs: Any) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "date": [dt.date(2024, 1, 4)],
                "open": [1700.0],
                "close": [1710.0],
                "high": [1715.0],
                "low": [1695.0],
                "volume": [1000.0],
                "turnover": [0.001],
                "amount": [1.0e9],
            }
        )

    fake_ak.stock_zh_a_hist_tx = tx_jan4  # type: ignore[method-assign]
    res = _provider(fake_ak).get_stock_bars("600519", dt.date(2024, 1, 4), dt.date(2024, 1, 4))
    assert res.complete is True
    assert res.standard.height == 1
    assert res.standard["date"].to_list() == [dt.date(2024, 1, 4)]
    assert res.standard["source"].unique().to_list() == ["akshare:stock_zh_a_hist_tx"]
    assert any(g.code == "source_fallback" for g in res.gaps)


def test_stock_bars_all_sources_stale_history_empty_without_eastmoney(fake_ak: FakeAK) -> None:
    # Both Sina and Tencent return only out-of-range history: valid empty range,
    # no Eastmoney rate-limit fallback.
    res = _provider(fake_ak).get_stock_bars("600519", dt.date(2024, 1, 4), dt.date(2024, 1, 4))
    assert res.complete is True
    assert res.standard.height == 0
    assert not any(c[0] == "stock_zh_a_hist_em" for c in fake_ak.calls)
    assert any(g.code == "no_bars_in_range" for g in res.gaps)


def test_bars_empty_from_primary_is_valid_empty_without_eastmoney_fallback(fake_ak: FakeAK) -> None:
    def empty_sina(**kwargs: Any) -> pd.DataFrame:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "amount"])

    fake_ak.stock_zh_a_hist_sina = empty_sina  # type: ignore[method-assign]
    p = _provider(fake_ak)
    res = p.get_stock_bars("000003", dt.date(2015, 1, 1), dt.date(2026, 12, 23))
    assert res.complete is True
    assert res.standard.height == 0
    assert [c.function for c in res.calls] == ["stock_zh_a_hist_sina"]
    assert not any(c[0] == "stock_zh_a_hist_em" for c in fake_ak.calls)


def test_bars_empty_after_failed_primary_records_fallback_gap(fake_ak: FakeAK) -> None:
    def fail_sina(**kwargs: Any) -> pd.DataFrame:
        raise ConnectionError("sina down")

    def empty_tx(**kwargs: Any) -> pd.DataFrame:
        return pd.DataFrame(columns=["date", "open", "close", "high", "low", "volume"])

    fake_ak.stock_zh_a_hist_sina = fail_sina  # type: ignore[method-assign]
    fake_ak.stock_zh_a_hist_tx = empty_tx  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_stock_bars(
        "600519", dt.date(2015, 1, 1), dt.date(2015, 1, 4)
    )
    assert res.complete is True
    assert res.standard.height == 0
    assert any(g.code == "source_fallback" for g in res.gaps)
    assert not any(c[0] == "stock_zh_a_hist_em" for c in fake_ak.calls)


def test_bars_no_history_from_primary_sources_is_valid_empty(fake_ak: FakeAK) -> None:
    class APIError(Exception):
        pass

    def no_hist_sina(**kwargs: Any) -> pd.DataFrame:
        raise ValueError("Sina has no history for sz000724")

    def no_hist_tx(**kwargs: Any) -> pd.DataFrame:
        raise APIError("腾讯证券未返回 sz000724 的日 K 线数据")

    fake_ak.stock_zh_a_hist_sina = no_hist_sina  # type: ignore[method-assign]
    fake_ak.stock_zh_a_hist_tx = no_hist_tx  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_stock_bars(
        "000724", dt.date(2015, 1, 1), dt.date(2026, 12, 23)
    )
    assert res.complete is True
    assert res.standard.height == 0
    assert any(g.code == "symbol_not_available" for g in res.gaps)
    assert not any(c[0] == "stock_zh_a_hist_em" for c in fake_ak.calls)


def test_adj_factors_unavailable_is_gap_complete(fake_ak: FakeAK) -> None:
    def no_factor(**kwargs: Any) -> pd.DataFrame:
        raise ValueError("sina hfq factor not available")

    fake_ak.stock_zh_a_hist_sina = no_factor  # type: ignore[method-assign]
    res = _provider(fake_ak, retry=RetryConfig(max_attempts=1, base_delay=0.0)).get_adj_factors(
        "689009"
    )
    assert res.complete is True
    assert res.standard.height == 0
    assert any(g.code == "adj_factor_unavailable" for g in res.gaps)
