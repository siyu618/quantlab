"""Integration tests for the Phase 3 research pipeline on the synthetic
warehouse (TEST DATA — `synthetic_test:*` sources; no real market data)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from typer.testing import CliRunner

from quantlab.cli import app
from quantlab.config import Settings
from quantlab.errors import QuantlabError
from quantlab.execution.costs import historical_stamp_duty_rates, historical_transfer_fee_rate
from quantlab.research.engine import research_config_from_mapping, run_research
from quantlab.research.forward_returns import ForwardReturnCalculator, ForwardReturnConfig
from quantlab.research.manager import (
    compare_research,
    list_research,
    replay_research,
    search_research,
    show_research,
)
from quantlab.research.panel import (
    REASON_DELISTED_SETTLED,
    REASON_DELISTED_TERMINAL,
    REASON_ENTRY_LIMIT_UP,
    ResearchPanel,
    load_research_panel,
)
from quantlab.research.report_html import generate_factor_library_overview, generate_factor_report
from quantlab.storage.store import DataStore
from tests.helpers import seed_portfolio_synthetic_store

runner = CliRunner()


@pytest.fixture
def synth_store(tmp_path: Path) -> DataStore:
    settings = Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts")
    store = DataStore(settings)
    store.init()
    seed_portfolio_synthetic_store(store)
    return store


def _cli(store: DataStore, *args: str):
    return runner.invoke(
        app,
        [
            "--data-dir", str(store.settings.data_dir),
            "--artifacts-dir", str(store.settings.artifacts_dir),
            *args,
        ],
    )


# ------------------------------------------------------- custom mini panel
def _make_panel(
    store: DataStore,
    *,
    base_dates: list[dt.date],
    symbols: list[str],
    close: np.ndarray,
    open_: np.ndarray | None = None,
    volume: np.ndarray | None = None,
    tradable: np.ndarray | None = None,
    list_date: dt.date | None = None,
    delist_dates: list[dt.date | None] | None = None,
    boards: list[str] | None = None,
    benchmark_close: np.ndarray | None = None,
) -> ResearchPanel:
    T, S = close.shape
    open_mat = open_ if open_ is not None else close.copy()
    vol = volume if volume is not None else np.full((T, S), 1000.0)
    trad = tradable if tradable is not None else np.ones((T, S), dtype=bool)
    rows = []
    for i, d in enumerate(base_dates):
        for j, sym in enumerate(symbols):
            c = close[i, j]
            if not np.isfinite(c):
                continue
            o = open_mat[i, j] if np.isfinite(open_mat[i, j]) else c
            v = vol[i, j] if np.isfinite(vol[i, j]) else 0.0
            rows.append(
                {
                    "symbol": sym, "date": d, "open": float(o),
                    "high": float(max(o, c) * 1.01), "low": float(min(o, c) * 0.99),
                    "close": float(c), "volume": float(v), "amount": float(c * max(v, 0.0)),
                    "signal_factor": 1.0, "adj_close": float(c), "adj_open": float(o),
                    "tradable": bool(trad[i, j]), "_row_idx": i, "_col_idx": j,
                }
            )
    bars = pl.DataFrame(rows)
    refs = []
    for j, sym in enumerate(symbols):
        refs.append(
            {
                "symbol": sym,
                "name": sym,
                "exchange": "SZ" if sym.startswith(("000", "300")) else "SH",
                "board": (boards[j] if boards else ("chinext" if sym.startswith("300") else "main")),
                "list_date": list_date or base_dates[0],
                "delist_date": delist_dates[j] if delist_dates else None,
                "is_delisted": bool(delist_dates and delist_dates[j] is not None),
            }
        )
    ref = pl.DataFrame(refs)
    st = np.zeros((T, S), dtype=np.int8)
    bm = benchmark_close if benchmark_close is not None else np.linspace(100.0, 110.0, T)
    from quantlab.research.panel import PanelLoadStats

    return ResearchPanel(
        store=store,
        data_version="dv_synthetic_test",
        start_date=base_dates[0],
        end_date=base_dates[-1],
        warmup_start=base_dates[0],
        label_end=base_dates[-1],
        calendar=list(base_dates),
        window_dates=list(base_dates),
        symbols=symbols,
        bars=bars,
        reference=ref,
        benchmark_symbol="",
        benchmark_close=bm,
        st_matrix=st,
        stats=PanelLoadStats(bars_rows=bars.height, stock_symbols=S, calendar_days=T, window_days=T),
        market_cap_available=False,
        industry_available=False,
    )


def test_forward_returns_reference_conventions_and_samples() -> None:
    dates = [dt.date(2024, 1, i) for i in (2, 3, 4, 5, 8, 9, 10, 11, 12, 15)]
    symbols = ["000001", "000002"]
    close = np.array(
        [[10.0, 20.0], [11.0, 19.0], [12.0, 18.0], [11.5, 19.5], [12.5, 20.5],
         [13.0, 21.0], [12.0, 22.0], [14.0, 21.0], [15.0, 23.0], [16.0, 24.0]]
    )
    open_ = close * np.array([[1.0, 1.0], [1.01, 0.99], [1.0, 1.02], [0.98, 1.0], [1.01, 0.98],
                              [1.0, 1.0], [0.99, 1.01], [1.0, 1.0], [1.02, 0.99], [1.0, 1.0]])
    bm = np.array([100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0])
    panel = _make_panel(None, base_dates=dates, symbols=symbols, close=close, open_=open_, benchmark_close=bm)  # type: ignore[arg-type]
    calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(1, 3)))
    h = 3
    cc = calc.forward_returns(h, "close_to_close", "complete_case")
    for t in range(len(dates) - h):
        for s in range(2):
            assert cc[t, s] == pytest.approx(close[t + h, s] / close[t, s] - 1.0, rel=1e-6)
    oo = calc.forward_returns(h, "next_open_to_open", "complete_case")
    oc = calc.forward_returns(h, "next_open_to_close", "complete_case")
    for t in range(len(dates) - 1 - h):
        for s in range(2):
            assert oo[t, s] == pytest.approx(open_[t + 1 + h, s] / open_[t + 1, s] - 1.0, rel=1e-6)
            assert oc[t, s] == pytest.approx(close[t + h, s] / open_[t + 1, s] - 1.0, rel=1e-6)
    ex = calc.forward_returns(h, "excess_return", "complete_case")
    for t in range(len(dates) - h):
        expected = close[t + h] / close[t] - 1.0
        assert ex[t, 0] == pytest.approx(expected[0] - expected.mean(), rel=1e-5)
    ma = calc.forward_returns(h, "market_adjusted_return", "complete_case")
    for t in range(len(dates) - h):
        bench_ret = bm[t + h] / bm[t] - 1.0
        assert ma[t, 0] == pytest.approx(close[t + h, 0] / close[t, 0] - 1.0 - bench_ret, rel=1e-5)
    # tail rows have no forward return
    assert np.all(np.isnan(cc[-h:]))


def test_execution_aware_limit_suspension_delisting_and_costs() -> None:
    full_dates = __import__("tests.helpers", fromlist=["n_business_days"]).n_business_days(dt.date(2024, 1, 2), 40)
    store = DataStore(Settings(data_dir=Path("/tmp/ql_unused_data"), artifacts_dir=Path("/tmp/ql_unused_art")))
    store.init()
    seed_portfolio_synthetic_store(store)
    dates = full_dates[20:34]  # listing_days >= 20 for limit checks
    symbols = ["000001", "000002"]
    T = len(dates)
    close = np.tile(np.array([10.0, 20.0]), (T, 1))
    open_ = close.copy()
    # limit-up open on row 2 for symbol 0 (prev close=10 -> limit 11.00)
    open_[2, 0] = 11.0
    close[2, 0] = 11.0
    # suspension (volume 0 / tradable false) on row 3 for symbol 1
    vol = np.full((T, 2), 1000.0)
    trad = np.ones((T, 2), dtype=bool)
    vol[3, 1] = 0.0
    trad[3, 1] = False
    panel = _make_panel(
        store, base_dates=dates, symbols=symbols, close=close, open_=open_, volume=vol,
        tradable=trad, list_date=full_dates[0],
    )
    cfg = ForwardReturnConfig(horizons=(1, 2), max_entry_delay_days=1, delisted_haircut=0.0)
    calc = ForwardReturnCalculator(panel, cfg)
    # signal at row 1: symbol0 next open row2 is limit-up -> no tradable entry within delay 1
    ret = calc.forward_returns(2, "close_to_close", "execution_aware")
    reason = calc.reason_matrix(2, "close_to_close", "execution_aware")
    assert np.isnan(ret[1, 0])
    assert reason[1, 0] == REASON_ENTRY_LIMIT_UP
    # symbol1 next open row2 is normal -> enters row2, marked at close of row3 (entry+h-1=3)
    # row3 has a carried-close bar (volume 0): mark-to-market at its close, costs on entry/exit dates
    assert ret[1, 1] == pytest.approx(1.0 * (1.0 - (0.0003 + historical_transfer_fee_rate(dates[3]) + historical_stamp_duty_rates(dates[3])[0] + 0.0005)) / (1.0 + 0.0003 + historical_transfer_fee_rate(dates[2]) + 0.0005) - 1.0, abs=1e-6)
    # symbol0 with a 2-day delay succeeds at row3 open (normal 10.00)
    cfg2 = ForwardReturnConfig(horizons=(2,), max_entry_delay_days=2)
    calc2 = ForwardReturnCalculator(panel, cfg2)
    ret2 = calc2.forward_returns(2, "close_to_close", "execution_aware")
    assert np.isfinite(ret2[1, 0])
    # higher costs reduce execution-aware return
    cfg_cost = ForwardReturnConfig(horizons=(2,), max_entry_delay_days=2, cost_multiplier=2.0)
    ret_cost = ForwardReturnCalculator(panel, cfg_cost).forward_returns(2, "close_to_close", "execution_aware")
    assert ret_cost[1, 0] < ret2[1, 0]
    # delisting: symbol 0 delists after row 6; signal at row 4 with h=5 -> terminal; settles at last close
    dates2 = dates[:8]
    close2 = close[:8].copy()
    close2[7, 0] = np.nan  # row 7 no bar for sym0 -> last bar row6
    panel_d = _make_panel(
        store, base_dates=dates2, symbols=symbols, close=close2, open_=open_[:8],
        volume=vol[:8], tradable=trad[:8], list_date=full_dates[0],
        delist_dates=[dates2[7], None],
    )
    calc_d = ForwardReturnCalculator(panel_d, ForwardReturnConfig(horizons=(3,), delisted_haircut=0.0))
    comp = calc_d.forward_returns(3, "close_to_close", "complete_case")
    adj = calc_d.forward_returns(3, "close_to_close", "delisting_adjusted")
    # signal row4, h=3 -> exit row7 (missing bar for sym0) -> terminal
    assert np.isnan(comp[4, 0])
    assert calc_d.reason_matrix(3, "close_to_close", "complete_case")[4, 0] == REASON_DELISTED_TERMINAL
    assert adj[4, 0] == pytest.approx(close2[6, 0] / close2[4, 0] - 1.0, rel=1e-5)
    assert calc_d.reason_matrix(3, "close_to_close", "delisting_adjusted")[4, 0] == REASON_DELISTED_SETTLED
    fut = calc_d.future_delisted_matrix(3)
    assert bool(fut[4, 0]) is True
    # haircut reduces the delisting-adjusted return
    calc_h = ForwardReturnCalculator(panel_d, ForwardReturnConfig(horizons=(3,), delisted_haircut=0.5))
    adj_h = calc_h.forward_returns(3, "close_to_close", "delisting_adjusted")
    assert adj_h[4, 0] < adj[4, 0]
    # missing analysis records delisting settlement
    ma = calc_d.missing_analysis(3, "delisting_adjusted")
    assert ma["by_reason"].get("delisted_settled_at_last_close", 0) >= 1


def test_execution_aware_exit_does_not_look_ahead_past_limit_down_or_suspension() -> None:
    from quantlab.research.panel import REASON_EXIT_MARKED_AT_LAST_CLOSE
    from tests.helpers import n_business_days

    full_dates = n_business_days(dt.date(2024, 1, 2), 40)
    store = DataStore(Settings(data_dir=Path("/tmp/ql_unused_data2"), artifacts_dir=Path("/tmp/ql_unused_art2")))
    store.init()
    seed_portfolio_synthetic_store(store)
    dates = full_dates[20:28]
    T = len(dates)
    close = np.full((T, 1), 10.0)
    open_ = np.full((T, 1), 10.0)
    # row2 closes at limit-down (9.00 vs prev close 10.00) but opens normally at 9.50
    close[2, 0] = 9.0
    open_[2, 0] = 9.5
    panel = _make_panel(store, base_dates=dates, symbols=["000001"], close=close, open_=open_, list_date=full_dates[0])
    calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(2,)))
    ret = calc.forward_returns(2, "close_to_close", "execution_aware")
    # signal row0 -> enter row1 open 10 -> mark at row2 close 9.00 (limit-down close, NOT earlier 10)
    buy_cost = 0.0003 + historical_transfer_fee_rate(dates[1]) + 0.0005
    sell_cost = 0.0003 + historical_transfer_fee_rate(dates[2]) + historical_stamp_duty_rates(dates[2])[0] + 0.0005
    expected = (9.0 / 10.0) * (1.0 - sell_cost) / (1.0 + buy_cost) - 1.0
    assert ret[0, 0] == pytest.approx(expected, abs=1e-6)
    assert ret[0, 0] < -0.09
    # target bar missing (suspension at exit): mark at last known close (row1 = 10), flagged, no look-back/forward fill past target
    close2 = close.copy()
    close2[2, 0] = np.nan
    panel2 = _make_panel(store, base_dates=dates, symbols=["000001"], close=close2, open_=open_, list_date=full_dates[0])
    calc2 = ForwardReturnCalculator(panel2, ForwardReturnConfig(horizons=(2,)))
    ret2 = calc2.forward_returns(2, "close_to_close", "execution_aware")
    reason2 = calc2.reason_matrix(2, "close_to_close", "execution_aware")
    assert ret2[0, 0] == pytest.approx((10.0 / 10.0) * (1.0 - sell_cost) / (1.0 + buy_cost) - 1.0, abs=1e-6)
    assert reason2[0, 0] == REASON_EXIT_MARKED_AT_LAST_CLOSE


def test_research_panel_and_forward_returns_on_synthetic_warehouse(synth_store: DataStore) -> None:
    panel = load_research_panel(
        synth_store, start_date=dt.date(2024, 3, 1), end_date=dt.date(2024, 6, 4),
        benchmark_symbol="000300", markets=("SH", "SZ"),
    )
    assert panel.n_symbols >= 6
    assert len(panel.window_dates) > 40
    assert panel.metadata()["market_cap_available"] is False
    assert panel.has_bar.shape == (panel.n_dates, panel.n_symbols)
    calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(1, 5)))
    rows = panel.window_rows
    # complete_case reference check on real synthetic warehouse panel data
    for h in (1, 5):
        cc = calc.forward_returns(h, "close_to_close", "complete_case")
        adj = panel.adj_close
        for t in rows[:5]:
            if t + h >= panel.n_dates:
                continue
            for s in range(panel.n_symbols):
                if np.isfinite(adj[t, s]) and np.isfinite(adj[t + h, s]):
                    assert cc[t, s] == pytest.approx(adj[t + h, s] / adj[t, s] - 1.0, rel=1e-5)
    # delisting-adjusted sample recovers 000999 terminal settlement near its last bars
    s_del = panel.symbols.index("000999")
    last_row = int(panel.last_bar_row[s_del])
    tx = int(rows[-1])
    h_del = 20
    assert tx + h_del < panel.n_dates and tx + h_del > last_row
    cc10 = calc.forward_returns(h_del, "close_to_close", "complete_case")
    adj10 = calc.forward_returns(h_del, "close_to_close", "delisting_adjusted")
    assert np.isnan(cc10[tx, s_del])
    assert np.isfinite(adj10[tx, s_del])
    expected = panel.adj_close[last_row, s_del] / panel.adj_close[tx, s_del] - 1.0
    assert adj10[tx, s_del] == pytest.approx(expected, rel=1e-5)
    assert bool(calc.future_delisted_matrix(h_del)[tx, s_del]) is True
    ma = calc.missing_analysis(10, "complete_case")
    assert ma["observations_with_bar"] > 0
    assert "by_year" in ma and "by_reason" in ma
    # execution-aware is finite for most normal observations and never equals NaN for valid bars on normal days
    ex = calc.forward_returns(5, "close_to_close", "execution_aware")
    assert np.isfinite(ex[rows]).sum() > 0.5 * np.isfinite(cc10[rows]).sum()
    # config/diagnostics metadata
    diag = calc.diagnostics()
    assert diag["config"]["horizons"] == [1, 5]


def _research_mapping(**overrides) -> dict:
    base = {
        "title": "Synthetic two-factor research",
        "hypothesis": "反转因子与动量的预测能力及相关性（合成测试数据）。",
        "research_type": "factor_research",
        "research_stage": "exploratory",
        "factors": ["reversal_20", "momentum_20"],
        "start": "2024-03-01",
        "end": "2024-06-04",
        "universe": {"markets": ["SH", "SZ"], "benchmark": "000300"},
        "window": {"window_mode": "valid_observations", "max_calendar_span": -1},
        "analysis": {
            "primary_horizon": 5,
            "decay_horizons": [1, 5, 10],
            "quantile_horizons": [5],
            "extreme_horizons": [5],
            "quantiles": 5,
            "quantile_group_sets": [3, 5],
            "sample": "complete_case",
            "return_mode": "close_to_close",
            "min_obs": 5,
            "top_n": 2,
            "include_extreme": True,
            "include_stability": True,
            "include_turnover": True,
            "include_correlation": True,
            "include_quantile_median": True,
            "include_characteristics": True,
            "bootstrap": 20,
        },
        "use_cache": True,
        "research_id": "res_synth_two",
    }
    base.update(overrides)
    return base


def test_research_engine_artifacts_reports_resume_compare_replay(synth_store: DataStore) -> None:
    cfg = research_config_from_mapping(_research_mapping())
    meta = run_research(synth_store, cfg, force=True)
    assert meta["status"] == "succeeded"
    rd = Path(meta["artifacts_dir"])
    for name in (
        "hypothesis.md", "config.yaml", "metadata.json", "factor_summary.json",
        "ic.parquet", "rank_ic.parquet", "quantile_returns.parquet", "factor_decay.parquet",
        "extreme_groups.parquet", "turnover.parquet", "correlation.parquet",
        "stability.parquet", "library_summary.parquet", "data_quality.json",
        "report.html", "factor_library_overview.html", "summary.md",
    ):
        assert (rd / name).exists(), name
    summary = json.loads((rd / "factor_summary.json").read_text(encoding="utf-8"))
    assert summary["data_version"] == meta["data_version"]
    assert len(summary["factors"]) == 2
    lib = summary["library_summary"]
    assert len(lib) == 2
    for row in lib:
        assert row["fdr_q_value_rank_ic"] is not None
        assert row["ic_mean"] is not None
        assert row["rank_ic_mean"] is not None
        assert row["group10_spread"] is not None
        assert row["group5_spread"] is not None
        assert row["annualized_cost_drag"] is not None
    # reversal_20 vs momentum_20 must be opposite-direction equivalents
    rev = next(r for r in lib if r["factor_id"] == "reversal_20")
    mom = next(r for r in lib if r["factor_id"] == "momentum_20")
    assert rev["rank_ic_mean"] == pytest.approx(-mom["rank_ic_mean"], abs=1e-6)
    corr = summary["correlation"]
    assert isinstance(corr["high_corr_pairs"], list)
    # synthetic panel may include exact negatives; check correlation summary contains the pair
    pair_df = pl.read_parquet(rd / "correlation.parquet")
    pair = pair_df.filter(
        ((pl.col("factor_a") == "reversal_20") & (pl.col("factor_b") == "momentum_20"))
        | ((pl.col("factor_a") == "momentum_20") & (pl.col("factor_b") == "reversal_20"))
    )
    assert pair.height == 1
    assert pair["pearson_mean"][0] == pytest.approx(-1.0, abs=1e-6)
    # quantile frames contain both 5 and 10 groups
    q = pl.read_parquet(rd / "quantile_returns.parquet")
    assert set(q["n_groups"].unique().to_list()) == {3, 5}
    qnav = pl.read_parquet(rd / "quantile_nav.parquet")
    assert 0 in qnav["quantile"].unique().to_list()  # theoretical long-short NAV curve
    # factor_summary has per-factor data quality & neutralization unavailable
    assert summary["neutralization_availability"]["market_cap"]["available"] is False
    assert "forward_return_missing" in json.loads((rd / "data_quality.json").read_text(encoding="utf-8"))
    # checkpoints present
    assert (rd / "checkpoints" / "reversal_20.json").exists()
    # HTML reports: content + deterministic regeneration
    report = (rd / "report.html").read_text(encoding="utf-8")
    assert "quantlab 因子研究报告 — reversal_20" in report and "核心指标与 IC / Rank IC 分析" in report and "极端排名" in report
    assert "研究结论" in report and "后续研究建议" in report and "plotly" in report
    assert "换手率" in report and "缺失收益" in report and "数据覆盖范围" in report
    overview = (rd / "factor_library_overview.html").read_text(encoding="utf-8")
    assert "因子库总览" in overview and "table class=\"overview\"" in overview
    assert "reversal_20" in overview and "搜索因子" in overview
    b1 = (rd / "report.html").read_bytes()
    o1 = (rd / "factor_library_overview.html").read_bytes()
    generate_factor_report(rd)
    generate_factor_library_overview(rd)
    assert (rd / "report.html").read_bytes() == b1
    assert (rd / "factor_library_overview.html").read_bytes() == o1
    # summary.md includes hypothesis and limitations
    smd = (rd / "summary.md").read_text(encoding="utf-8")
    assert "研究假设" in smd and "研究局限" in smd

    # deterministic core artifacts
    def core_hash(d: Path) -> str:
        import hashlib

        h = hashlib.sha256()
        for n in ("ic.parquet", "quantile_returns.parquet", "factor_decay.parquet", "extreme_groups.parquet", "library_summary.parquet", "factor_summary.json"):
            h.update((d / n).read_bytes())
        return h.hexdigest()

    h_before = core_hash(rd)
    # resume without force returns immediately with same artifacts
    meta_resume = run_research(synth_store, cfg, force=False)
    assert meta_resume.get("resumed") is True
    assert meta_resume["finished_at"] == meta["finished_at"]
    assert core_hash(rd) == h_before

    # manager APIs
    listed = list_research(synth_store.settings.artifacts_dir)
    assert any(r["research_id"] == "res_synth_two" for r in listed)
    shown = show_research(synth_store.settings.artifacts_dir, "res_synth_two")
    assert len(shown["library_summary"]) == 2
    found = search_research(synth_store.settings.artifacts_dir, "反转 动量")
    assert any(m["research_id"] == "res_synth_two" for m in found["matches"])
    assert search_research(synth_store.settings.artifacts_dir, "不存在的假设xyz")["n_matches"] == 0

    # replay reproduces core artifacts byte-identically
    replay = replay_research(synth_store, "res_synth_two", keep=False)
    assert replay["identical"] is True, replay["mismatches"]
    assert all(c["identical"] for c in replay["checks"])

    # compare against a preprocessed variant
    cfg_pp = research_config_from_mapping(
        _research_mapping(
            research_id="res_synth_pp",
            factors=["reversal_20"],
            preprocess={"winsorize": "mad", "standardize": "zscore"},
        )
    )
    meta_pp = run_research(synth_store, cfg_pp, force=True)
    assert meta_pp["status"] == "succeeded"
    rd_pp = Path(meta_pp["artifacts_dir"])
    sm_pp = json.loads((rd_pp / "factor_summary.json").read_text(encoding="utf-8"))
    assert sm_pp["factors"]["reversal_20"]["preprocess_identity"] is False
    assert sm_pp["factors"]["reversal_20"]["data_quality_summary"] is not None
    assert "preprocess" in json.loads((rd_pp / "data_quality.json").read_text(encoding="utf-8"))["factors"]["reversal_20"]
    cmp = compare_research(synth_store.settings.artifacts_dir, "res_synth_two", "res_synth_pp")
    assert cmp["factors_only_in_a"] == ["momentum_20"]
    assert any(d["factor_id"] == "reversal_20" and d["metric"] == "rank_ic_mean" for d in cmp["metric_diffs"])


def test_research_failure_is_retained(synth_store: DataStore) -> None:
    cfg = research_config_from_mapping(_research_mapping(research_id="res_synth_fail", factors=["definitely_not_a_factor"]))
    with pytest.raises(QuantlabError):
        run_research(synth_store, cfg, force=True)
    rd = synth_store.settings.artifacts_dir / "research" / "res_synth_fail"
    meta = json.loads((rd / "metadata.json").read_text(encoding="utf-8"))
    assert meta["status"] == "failed"
    assert "error" in meta and "traceback" in meta
    listed = list_research(synth_store.settings.artifacts_dir, status="failed")
    assert any(r["research_id"] == "res_synth_fail" for r in listed)


def test_research_cli_commands(synth_store: DataStore, tmp_path: Path) -> None:
    # factor list/show
    res = _cli(synth_store, "factor", "list", "--json")
    assert res.exit_code == 0, res.output
    factors = json.loads(res.output)["factors"]
    assert len(factors) == 61
    assert {"reversal_20", "rsi_14", "amihud_20", "market_cap", "float_market_cap"} <= {f["name"] for f in factors}
    res = _cli(synth_store, "factor", "show", "reversal_20", "--json")
    assert res.exit_code == 0, res.output
    show = json.loads(res.output)
    assert show["factor_id"] == "reversal_20" and "hypothesis" in show and show["implementation_hash"]

    # factor compute (new factor via legacy entry) and window-mode path
    res = _cli(synth_store, "factor", "compute", "rsi_14", "--start", "2024-03-01", "--end", "2024-06-04", "--json")
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["summary"]["rows"] > 0
    res = _cli(
        synth_store, "factor", "compute", "reversal_20", "--start", "2024-03-01", "--end", "2024-06-04",
        "--window-mode", "trading_days", "--json",
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["info"]["window_mode"] == "trading_days"
    res = _cli(synth_store, "factor", "cache", "status", "--json")
    assert res.exit_code == 0, res.output
    cache = json.loads(res.output)
    assert cache["status"]["entries"] >= 1
    res = _cli(synth_store, "factor", "cache", "clear", "--factor", "reversal_20", "--layer", "raw", "--json")
    assert res.exit_code == 0, res.output

    # full factor analyze positional
    res = _cli(
        synth_store, "factor", "analyze", "reversal_20", "--start", "2024-03-01", "--end", "2024-06-04",
        "--horizon", "5", "--groups", "10", "--min-observations", "5", "--no-extreme", "--no-stability",
        "--no-turnover", "--json",
    )
    assert res.exit_code == 0, res.output
    an = json.loads(res.output)
    assert an["factor_id"] == "reversal_20"
    assert an["summary"]["ic"]["primary_rank_ic"]["mean"] is not None

    # decay / quantile / extreme
    res = _cli(synth_store, "factor", "decay", "reversal_20", "--start", "2024-03-01", "--end", "2024-06-04", "--json")
    assert res.exit_code == 0, res.output
    assert len(json.loads(res.output)["rows"]) >= 1
    res = _cli(
        synth_store, "factor", "quantile", "reversal_20", "--groups", "5", "--horizon", "5",
        "--start", "2024-03-01", "--end", "2024-06-04", "--json",
    )
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["quantile"]["n_groups"] == 5
    res = _cli(
        synth_store, "factor", "extreme", "reversal_20", "--horizon", "5",
        "--start", "2024-03-01", "--end", "2024-06-04", "--min-observations", "5", "--json",
    )
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["extreme"]["n_valid_observations"] > 0

    # compare / correlation / analyze-all
    res = _cli(
        synth_store, "factor", "compare", "reversal_20", "momentum_20",
        "--start", "2024-03-01", "--end", "2024-06-04", "--horizon", "5", "--min-observations", "5", "--json",
    )
    assert res.exit_code == 0, res.output
    cmp = json.loads(res.output)
    assert len(cmp["library_summary"]) == 2
    res = _cli(
        synth_store, "factor", "correlation", "--factors", "reversal_20,momentum_20,volatility_20",
        "--start", "2024-03-01", "--end", "2024-06-04", "--horizon", "5", "--min-observations", "5", "--json",
    )
    assert res.exit_code == 0, res.output
    corr = json.loads(res.output)
    assert corr["correlation"]["high_corr_pairs"]
    res = _cli(
        synth_store, "factor", "analyze-all", "--factors", "reversal_20,momentum_20",
        "--start", "2024-03-01", "--end", "2024-06-04", "--horizon", "5",
        "--research-id", "res_cli_all", "--min-observations", "5", "--json",
    )
    assert res.exit_code == 0, res.output
    allp = json.loads(res.output)
    assert allp["n_factors"] == 2 and Path(allp["overview_path"]).exists()

    # research CLI: run from YAML, list, show, compare, replay, report, overview, search
    cfg_path = tmp_path / "research.yaml"
    import yaml

    cfg_path.write_text(yaml.safe_dump(_research_mapping(research_id="res_cli_yaml", factors=["reversal_20"])), encoding="utf-8")
    res = _cli(synth_store, "research", "run", "--config", str(cfg_path), "--json")
    assert res.exit_code == 0, res.output
    run = json.loads(res.output)
    assert run["status"] == "succeeded" and run["research_id"] == "res_cli_yaml"
    assert Path(run["report_path"]).exists() and Path(run["overview_path"]).exists()
    res = _cli(synth_store, "research", "list", "--json")
    assert res.exit_code == 0
    assert any(r["research_id"] == "res_cli_yaml" for r in json.loads(res.output)["research"])
    res = _cli(synth_store, "research", "show", "--id", "res_cli_yaml", "--json")
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["library_summary"]
    res = _cli(synth_store, "research", "compare", "res_cli_yaml", "res_cli_all", "--json")
    assert res.exit_code == 0, res.output
    res = _cli(synth_store, "research", "replay", "--id", "res_cli_yaml", "--json")
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["identical"] is True
    out_html = tmp_path / "regen.html"
    res = _cli(synth_store, "research", "report", "--id", "res_cli_yaml", "--output", str(out_html), "--json")
    assert res.exit_code == 0, res.output
    assert out_html.exists() and "因子研究报告" in out_html.read_text(encoding="utf-8")
    out_ov = tmp_path / "overview.html"
    res = _cli(synth_store, "research", "overview", "--id", "res_cli_yaml", "--output", str(out_ov), "--json")
    assert res.exit_code == 0, res.output
    assert out_ov.exists() and "因子库总览" in out_ov.read_text(encoding="utf-8")
    out_exp = tmp_path / "export"
    res = _cli(synth_store, "research", "export", "--id", "res_cli_yaml", "--output", str(out_exp), "--json")
    assert res.exit_code == 0, res.output
    exp_payload = json.loads(res.output)
    assert (out_exp / "metadata.json").exists() and (out_exp / "factor_summary.json").exists()
    assert any(f.endswith(".csv") for f in exp_payload["files"])
    res = _cli(synth_store, "research", "search", "--query", "反转", "--json")
    assert res.exit_code == 0, res.output
    assert any(m["research_id"] == "res_cli_yaml" for m in json.loads(res.output)["matches"])
    # background run returns immediately with pid/log
    res = _cli(synth_store, "research", "run", "--config", str(cfg_path), "--research-id", "res_cli_bg", "--background", "--json")
    assert res.exit_code == 0, res.output
    bg = json.loads(res.output)
    assert bg["status"] == "running" and bg["pid"] > 0 and Path(bg["log_path"]).exists()


def test_lower_is_better_factor_quantile_direction_is_oriented(synth_store: DataStore) -> None:
    from quantlab.research.diagnostics import FactorAnalysisConfig, run_factor_analysis
    from quantlab.research.quantile import QuantileConfig, quantile_analysis

    panel = load_research_panel(
        synth_store, start_date=dt.date(2024, 3, 1), end_date=dt.date(2024, 6, 4),
        benchmark_symbol="000300", markets=("SH", "SZ"),
    )
    wr = panel.window_rows
    calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(5,)))
    R = calc.forward_returns(5, "close_to_close", "complete_case")[wr]
    acfg = FactorAnalysisConfig(
        factor="volatility_20", primary_horizon=5, decay_horizons=(5,),
        quantile_horizons=(5,), quantile_group_sets=(5,), extreme_horizons=(5,),
        quantiles=5, min_obs=5, include_extreme=False, include_stability=False,
        include_turnover=False, include_quantile_median=False, include_characteristics=False,
        include_forward_sample_comparison=False, include_turnover_compare=False,
    )
    res = run_factor_analysis(panel, calc, acfg)
    F = res.matrix_processed
    qcfg = QuantileConfig(n_groups=5, min_obs=5, include_median=False, include_characteristics=False)
    raw = quantile_analysis(F, R, panel.window_dates, horizon=5, config=qcfg)
    oriented = quantile_analysis(-F, R, panel.window_dates, horizon=5, config=qcfg)
    got = res.summary["quantile"]["h5_g5"]
    # "Top" (group G) must be the favourable end: lowest raw volatility (oriented score)
    assert got["groups"][4]["mean_forward_return"] == pytest.approx(
        oriented["summary"]["groups"][4]["mean_forward_return"], abs=1e-9
    )
    assert got["top_minus_bottom"]["mean_forward_return"] == pytest.approx(
        oriented["summary"]["top_minus_bottom"]["mean_forward_return"], abs=1e-9
    )
    # raw un-oriented quantile would have put the highest-volatility end in group G
    assert raw["summary"]["groups"][4]["mean_forward_return"] != pytest.approx(
        got["groups"][4]["mean_forward_return"], abs=1e-9
    )
    # IC remains raw-value correlation (sign follows direction metadata)
    assert got["group_convention"].startswith("1 = least favourable")


def test_execution_aware_is_nan_without_signal_bar_and_board_filter_keeps_delisted(
    synth_store: DataStore,
) -> None:
    from quantlab.research.panel import REASON_NO_T
    from tests.helpers import n_business_days

    full_dates = n_business_days(dt.date(2024, 1, 2), 40)
    store = DataStore(Settings(data_dir=Path("/tmp/ql_unused_data3"), artifacts_dir=Path("/tmp/ql_unused_art3")))
    store.init()
    seed_portfolio_synthetic_store(store)
    dates = full_dates[20:30]
    close = np.full((10, 2), 10.0)
    close[2, 0] = np.nan  # no bar for symbol 0 at signal row 2
    panel = _make_panel(store, base_dates=dates, symbols=["000001", "000002"], close=close, list_date=full_dates[0])
    calc = ForwardReturnCalculator(panel, ForwardReturnConfig(horizons=(1,)))
    ret = calc.forward_returns(1, "close_to_close", "execution_aware")
    reason = calc.reason_matrix(1, "close_to_close", "execution_aware")
    assert np.isnan(ret[2, 0]) and reason[2, 0] == REASON_NO_T
    assert np.isfinite(ret[2, 1])
    assert np.isnan(calc.forward_returns(1, "close_to_close", "complete_case")[2, 0])
    # board filter must not drop delisted symbols (board derived from symbol/exchange)
    filtered = load_research_panel(
        synth_store, start_date=dt.date(2024, 3, 1), end_date=dt.date(2024, 6, 4),
        benchmark_symbol="000300", markets=("SH", "SZ"), boards=("main",),
    )
    assert "000999" in filtered.symbols
    assert filtered.board[filtered.symbols.index("000999")] == "main"


def test_delisting_classification_uses_metadata_not_future_bars() -> None:
    from quantlab.research.panel import REASON_EXIT_MARKED_AT_LAST_CLOSE, REASON_SUSPENDED_AT_TARGET
    from tests.helpers import n_business_days

    full_dates = n_business_days(dt.date(2024, 1, 2), 40)
    store = DataStore(Settings(data_dir=Path("/tmp/ql_unused_data4"), artifacts_dir=Path("/tmp/ql_unused_art4")))
    store.init()
    seed_portfolio_synthetic_store(store)
    dates = full_dates[20:30]
    close = np.full((10, 1), 10.0)
    close[6, 0] = np.nan  # exit bar missing at row 6
    close[7, 0] = 5.0     # price continues later (resumption) -> must not change row-4 labels
    panel_full = _make_panel(
        store, base_dates=dates, symbols=["000001"], close=close, list_date=full_dates[0],
        delist_dates=[dates[7]],
    )
    panel_trunc = _make_panel(
        store, base_dates=dates[:7], symbols=["000001"], close=close[:7], list_date=full_dates[0],
        delist_dates=[dates[7]],  # known delist date is after the truncated calendar
    )
    cfg = ForwardReturnConfig(horizons=(2,), delisted_haircut=0.5)
    c_full = ForwardReturnCalculator(panel_full, cfg)
    c_trunc = ForwardReturnCalculator(panel_trunc, cfg)
    for sample in ("complete_case", "delisting_adjusted"):
        a = c_full.forward_returns(2, "close_to_close", sample)
        b = c_trunc.forward_returns(2, "close_to_close", sample)
        # exit row 6 < known delist date row 7 -> suspension, not delisting, with or without future rows
        assert np.isnan(a[4, 0]) and np.isnan(b[4, 0]), sample
        assert c_full.reason_matrix(2, "close_to_close", sample)[4, 0] == REASON_SUSPENDED_AT_TARGET
        assert c_trunc.reason_matrix(2, "close_to_close", sample)[4, 0] == REASON_SUSPENDED_AT_TARGET
    a = c_full.forward_returns(2, "close_to_close", "execution_aware")
    b = c_trunc.forward_returns(2, "close_to_close", "execution_aware")
    assert np.isfinite(a[4, 0]) and a[4, 0] == pytest.approx(b[4, 0], abs=1e-7)
    assert c_full.reason_matrix(2, "close_to_close", "execution_aware")[4, 0] == REASON_EXIT_MARKED_AT_LAST_CLOSE
    assert c_trunc.reason_matrix(2, "close_to_close", "execution_aware")[4, 0] == REASON_EXIT_MARKED_AT_LAST_CLOSE


def _quick_mapping_analysis() -> dict:
    an = dict(_research_mapping()["analysis"])
    an.update(
        include_extreme=False, include_stability=False, include_turnover=False,
        include_correlation=False, quantile_group_sets=[5], quantiles=5,
        decay_horizons=[5], quantile_horizons=[5], extreme_horizons=[5],
        include_forward_sample_comparison=False, include_turnover_compare=False, bootstrap=0,
    )
    return an


def test_research_resume_guards_data_version_and_checkpoint(synth_store: DataStore) -> None:
    cfg = research_config_from_mapping(
        _research_mapping(research_id="res_guard", factors=["reversal_20"], analysis=_quick_mapping_analysis())
    )
    meta1 = run_research(synth_store, cfg, force=True)
    assert meta1["status"] == "succeeded"
    rd = Path(meta1["artifacts_dir"])
    meta_path = rd / "metadata.json"
    ck_path = rd / "checkpoints" / "reversal_20.json"
    # data-version change in metadata invalidates the top-level resume
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    payload["data_version"] = "dv_stale"
    meta_path.write_text(json.dumps(payload), encoding="utf-8")
    meta2 = run_research(synth_store, cfg, force=False)
    assert not meta2.get("resumed", False)
    assert meta2["data_version"] == meta1["data_version"]
    # stale checkpoint data version forces factor recomputation
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    ck["data_version"] = "dv_stale"
    ck_path.write_text(json.dumps(ck), encoding="utf-8")
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    payload["data_version"] = "dv_stale"
    meta_path.write_text(json.dumps(payload), encoding="utf-8")
    run_research(synth_store, cfg, force=False)
    ck_after = json.loads(ck_path.read_text(encoding="utf-8"))
    assert ck_after["data_version"] == meta1["data_version"]


def test_research_holdout_enforcement(synth_store: DataStore) -> None:
    analysis = _quick_mapping_analysis()
    bad = research_config_from_mapping(
        _research_mapping(
            research_id="res_hold_none", factors=["reversal_20"], analysis=analysis,
            research_stage="confirmatory",
        )
    )
    with pytest.raises(QuantlabError):
        run_research(synth_store, bad, force=True)
    overlap = research_config_from_mapping(
        _research_mapping(
            research_id="res_hold_overlap", factors=["reversal_20"], analysis=analysis,
            holdout={"start": "2024-05-01", "end": "2024-07-31"},
        )
    )
    with pytest.raises(QuantlabError):
        run_research(synth_store, overlap, force=True)
    good = research_config_from_mapping(
        _research_mapping(
            research_id="res_hold_ok", factors=["reversal_20"], analysis=analysis,
            research_stage="confirmatory",
            holdout={"start": "2024-06-10", "end": "2024-12-31"},
        )
    )
    meta = run_research(synth_store, good, force=True)
    assert meta["status"] == "succeeded"
    assert meta["panel"]["label_end"] <= "2024-06-09"  # labels never touch the reserved holdout
