"""Phase 3.2 research-layer, attribution, matched-random and shadow tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from quantlab.config import Settings
from quantlab.errors import QuantlabError
from quantlab.experiments.low_liquidity_research import (
    _huber_resid,
    _ols_fit,
    _rank01,
    _stock_period_returns,
    execution_aware_forward_returns,
    newey_west_tstat,
    run_exp2_theoretical,
)
from quantlab.experiments.phase32 import (
    _concentration_stats,
    _empirical_stats,
    _exclusion_fixed,
    _nav_risk_stats,
    summarize_exp10,
)
from quantlab.experiments.shadow import (
    ShadowImmutabilityError,
    generate_predictions,
    list_predictions,
    shadow_status,
    validate_predictions,
)
from quantlab.storage.store import DataStore
from tests.helpers import n_business_days, seed_portfolio_synthetic_store


def _synth_store(tmp_path: Path) -> tuple[DataStore, dict]:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    seed = seed_portfolio_synthetic_store(store)
    return store, seed


# ------------------------------------------------------------ neutralisation math
def test_ols_fit_residual_orthogonal_and_r2_hand_reference() -> None:
    rng = np.random.default_rng(7)
    X = np.column_stack([np.ones(40), rng.normal(size=40), rng.normal(size=40)])
    beta_true = np.array([1.5, 0.8, -0.3])
    y = X @ beta_true
    beta, resid, r2 = _ols_fit(y, X)
    assert np.allclose(beta, beta_true, atol=1e-9)
    assert np.max(np.abs(resid)) < 1e-9
    assert r2 == pytest.approx(1.0, abs=1e-9)
    # with noise the residual must be orthogonal to the design columns incl. constant
    y2 = y + rng.normal(scale=0.1, size=40)
    beta2, resid2, r2_2 = _ols_fit(y2, X)
    assert np.allclose(X.T @ resid2, 0.0, atol=1e-8)
    ss_res = float(resid2 @ resid2)
    ss_tot = float(((y2 - y2.mean()) ** 2).sum())
    assert r2_2 == pytest.approx(1.0 - ss_res / ss_tot, abs=1e-12)


def test_rank01_range_and_determinism() -> None:
    x = np.array([3.0, 1.0, 2.0, 5.0, 4.0])
    r = _rank01(x)
    assert np.all(r > 0) and np.all(r < 1)
    assert [int(i) for i in np.argsort(r)] == [1, 2, 0, 4, 3]
    assert np.allclose(r, _rank01(x))


def test_huber_resid_zero_for_exact_linear_and_downweights_outlier() -> None:
    x = np.linspace(0.0, 5.0, 30)
    X = np.column_stack([np.ones(30), x])
    y_clean = 2.0 + 0.5 * x
    assert np.max(np.abs(_huber_resid(y_clean, X))) < 1e-8
    y_out = y_clean.copy()
    y_out[0] += 50.0
    res_huber = _huber_resid(y_out, X)
    res_ols = y_out - X @ _ols_fit(y_out, X)[0]
    # Huber downweights the outlier when fitting, so the clean points fit better
    assert np.max(np.abs(res_huber[1:])) < np.max(np.abs(res_ols[1:]))


def test_newey_west_lag0_equals_classic_t_stat() -> None:
    rng = np.random.default_rng(11)
    x = 0.05 + rng.normal(scale=0.1, size=200)
    nw = newey_west_tstat(x, lag=0)
    mean = x.mean()
    se = x.std(ddof=0) / np.sqrt(len(x))
    assert nw["mean"] == pytest.approx(mean)
    assert nw["se"] == pytest.approx(se)
    assert nw["t"] == pytest.approx(mean / se)


# ------------------------------------------------------------ forward returns / panel helpers
def _tiny_panel() -> SimpleNamespace:
    # 5 days, 2 symbols
    nan = np.nan
    adj_o = np.array(
        [
            [nan, nan],
            [10.0, 20.0],
            [12.0, nan],
            [13.0, 23.0],
            [14.0, 25.0],
        ]
    )
    adj_c = np.array(
        [
            [9.0, 18.0],
            [11.0, nan],
            [12.5, nan],
            [13.5, 22.0],
            [15.0, 26.0],
        ]
    )
    valid = np.isfinite(adj_c)
    tradable = valid.copy()
    tradable[1, 1] = True  # open available but close missing on day 1
    valid[1, 1] = True
    return SimpleNamespace(
        n_days=5, n_syms=2, adj_open=adj_o, adj_close=adj_c, valid=valid, tradable=tradable
    )


def test_execution_aware_forward_returns_next_open_entry_and_gap_mark() -> None:
    p = _tiny_panel()
    f1 = execution_aware_forward_returns(p, 1)
    # day0 -> entry day1 open 10, exit day1 close 11 => +10%
    assert f1[0, 0] == pytest.approx(0.10, abs=1e-6)
    # symbol 1 has no valid close at day1 -> NaN for horizon 1
    assert np.isnan(f1[0, 1])
    f2 = execution_aware_forward_returns(p, 2)
    # day0 horizon 2: symbol 0 day1 open 10 -> day2 close 12.5 => +25%
    assert f2[0, 0] == pytest.approx(0.25, abs=1e-6)
    # symbol1: day1 open 20 -> no valid close at day1/day2 -> NaN
    assert np.isnan(f2[0, 1])
    # day1 horizon2: symbol0 entry day2 open 12 -> day3 close 13.5 => 12.5%
    assert f2[1, 0] == pytest.approx(13.5 / 12.0 - 1.0, abs=1e-6)


def test_execution_aware_forward_returns_no_future_perturbation() -> None:
    p = _tiny_panel()
    base = execution_aware_forward_returns(p, 1)
    q = _tiny_panel()
    q.adj_close = q.adj_close.copy()
    q.adj_close[4, 0] = 999.0
    q.adj_open = q.adj_open.copy()
    q.adj_open[4, 0] = 999.0
    after = execution_aware_forward_returns(q, 1)
    # horizon 1 at t=0 only uses t=1; future day4 cannot change it
    assert np.isnan(base[0, 0]) == np.isnan(after[0, 0])
    assert after[0, 0] == pytest.approx(base[0, 0])


def test_stock_period_returns_open_to_open_with_fallback_last_close() -> None:
    p = _tiny_panel()
    r = _stock_period_returns(p, 1, 3, np.array([0, 1], dtype=np.int64))
    # symbol 0: open day1=10 -> open day3=13 (+30%)
    assert r[0] == pytest.approx(0.30, abs=1e-9)
    # symbol 1: entry day1 open=20; exit day3 open=23 (+15%)
    assert r[1] == pytest.approx(0.15, abs=1e-9)
    # exit fallback: period r0=1 -> r1=2 where symbol 0 has no open at r1
    p2 = _tiny_panel()
    p2.tradable = p2.tradable.copy()
    p2.tradable[2, 0] = False
    r2 = _stock_period_returns(p2, 1, 2, np.array([0], dtype=np.int64))
    # fallback uses last valid close strictly before exit date r1: day1 close 11 -> 0.10
    assert r2[0] == pytest.approx(0.10, abs=1e-9)


class _FakePanel:
    """Minimal hand-built panel for double-sort bucket tests (TEST DATA)."""

    def __init__(self, dates: list[dt.date], prices: np.ndarray, f1: np.ndarray, f2: np.ndarray) -> None:
        self.calendar = dates
        self.start_date = dates[10]
        self.end_date = dates[len(dates) - 6]
        self.adj_open = prices
        self.adj_close = prices.copy()
        self.valid = np.ones(prices.shape, dtype=bool)
        self.tradable = np.ones(prices.shape, dtype=bool)
        self._f = {"amount_mean_20": f1, "raw_close": f2}
        self._date_row = {d: i for i, d in enumerate(dates)}

    def date_row(self, d: dt.date) -> int | None:
        return self._date_row.get(d)

    def eligibility(self, **kwargs) -> np.ndarray:
        return np.ones(self.adj_open.shape, dtype=bool)

    def factor_dense(self, name: str, **kwargs) -> np.ndarray:
        return self._f[name]


def test_double_sort_theoretical_runs_on_synthetic_panel(tmp_path: Path) -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 60)
    n_days, n_syms = len(dates), 12
    # identical total-return path across stocks -> all 4 cells must have the same return
    path = np.cumprod(np.full(n_days, 1.001))
    prices = np.tile(path[:, None], (1, n_syms)) * 10.0
    f1 = np.tile(np.arange(n_syms, dtype=np.float64), (n_days, 1))  # primary ascending by col
    f2 = np.tile(((np.arange(n_syms) + 3) % n_syms).astype(np.float64), (n_days, 1))
    panel = _FakePanel(dates, prices, f1, f2)
    res = run_exp2_theoretical(
        panel,
        sort_pairs=[{"id": "S1", "primary": "amount_mean_20", "secondary": "raw_close"}],
        buckets=[2],
        out_dir=tmp_path / "exp2",
    )
    groups = res["groups"]
    assert len(groups) == 4  # 2x2 cells
    for g in groups:
        # primary bucket 1 = cols 0..5; secondary bucket 1 = cols {9,10,11,0,1,2} -> each cell has 3 names
        assert g["avg_names_per_rebalance"] == pytest.approx(3.0)
        assert g["avg_priced_names_per_rebalance"] == pytest.approx(3.0)
        assert np.isfinite(g["cumulative_return_gross"])
        assert g["cumulative_return_gross"] > 0
    # all cells share the same stock return path => identical cumulative returns
    cums = [g["cumulative_return_gross"] for g in groups]
    assert max(cums) == pytest.approx(min(cums), rel=1e-9)
    # yearly table and per-cell metrics written
    assert (tmp_path / "exp2" / "double_sort_theoretical_groups.parquet").exists()
    assert (tmp_path / "exp2" / "double_sort_theoretical_yearly.parquet").exists()


# ------------------------------------------------------------ attribution / matched-random helpers
def test_concentration_stats_and_exclusion_fixed_hand_case() -> None:
    sym = pl.DataFrame(
        {
            "symbol": ["S1", "S2", "S3", "S4", "S5", "S6"],
            "total_pnl": [100.0, 50.0, 25.0, 10.0, -20.0, -30.0],
            "realized_pnl": [0.0] * 6,
            "dividends": [0.0] * 6,
            "unrealized_final": [0.0] * 6,
            "trade_count": [1] * 6,
            "holding_days": [1] * 6,
        }
    )
    total = float(sym["total_pnl"].sum())  # 135
    c = _concentration_stats(sym, total)
    assert c["top_k_contribution_to_total_profit"]["1"] == pytest.approx(100.0)
    assert c["top_k_contribution_to_positive_pnl"]["1"] == pytest.approx(100.0 / 185.0)
    # top-5 includes all four winners and one loser (-20) => 165/185
    assert c["top_k_contribution_to_positive_pnl"]["5"] == pytest.approx(165.0 / 185.0)
    expected_hhi = (100 / 185) ** 2 + (50 / 185) ** 2 + (25 / 185) ** 2 + (10 / 185) ** 2
    assert c["hhi_positive_share_of_positive_pnl"] == pytest.approx(expected_hhi)
    fixed = _exclusion_fixed(sym, total, 100.0, exp0_metrics={"cumulative_return": 0.35})
    n1 = next(r for r in fixed if r["exclude_top_n"] == 1)
    assert n1["removed_pnl"] == pytest.approx(100.0)
    assert n1["residual_pnl"] == pytest.approx(35.0)
    assert n1["residual_cumulative_return"] == pytest.approx(0.35)
    assert n1["baseline_cumulative_return"] == pytest.approx(0.35)


def test_empirical_stats_percentile_and_p_value_hand_reference() -> None:
    vals = np.array([0.10, 0.20, 0.30], dtype=np.float64)
    st = _empirical_stats(vals, 0.25)
    assert st["n"] == 3
    assert st["median"] == pytest.approx(0.20)
    assert st["empirical_percentile_of_low_liquidity"] == pytest.approx(2.0 / 3.0 * 100.0)
    # (1 + #{random >= 0.25} = 1) / (3 + 1)
    assert st["empirical_p_value_outperform"] == pytest.approx(0.5)
    assert st["excess_vs_random_mean"] == pytest.approx(0.05)
    # all random below ref => p = 1/4, percentile 100
    st2 = _empirical_stats(vals, 0.99)
    assert st2["empirical_p_value_outperform"] == pytest.approx(0.25)
    assert st2["empirical_percentile_of_low_liquidity"] == pytest.approx(100.0)


def test_nav_risk_stats_identical_series_beta_one() -> None:
    rng = np.random.default_rng(3)
    r = 0.001 + rng.normal(scale=0.01, size=300)
    nav = np.cumprod(1.0 + r)
    st = _nav_risk_stats(nav, nav.copy())
    assert st["nav_beta_vs_ew"] == pytest.approx(1.0, abs=1e-9)
    assert st["nav_return_corr_vs_ew"] == pytest.approx(1.0, abs=1e-9)
    nav_ret = nav[1:] / nav[:-1] - 1.0
    assert st["nav_realized_vol"] == pytest.approx(np.std(nav_ret, ddof=1) * np.sqrt(252.0), rel=1e-9)


def _write_exp10_job(out: Path, name: str, records: list[dict]) -> None:
    d = out / "jobs" / name
    d.mkdir(parents=True, exist_ok=True)
    with (d / "results.jsonl").open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")


def _exp10_synthetic_env(tmp_path: Path, *, n_seeds: int = 1):
    from quantlab.experiments.fingerprint import compute_implementation_fingerprint

    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts"))
    store.init()
    out = tmp_path / "artifacts" / "experiments" / "phase3_2"
    (out / "runs").mkdir(parents=True, exist_ok=True)
    fp = compute_implementation_fingerprint().fingerprint
    dv = store.compute_data_version(record=False)
    (out / "runs" / "p32_exp0_repro_low_liquidity_td.json").write_text(
        json.dumps(
            {
                "run_id": "exp0",
                "status": "ok",
                "implementation_fingerprint": fp,
                "data_version": dv,
                "metrics": {
                    "cumulative_return": 0.5,
                    "annualized_return": 0.1,
                    "sharpe": 0.8,
                    "max_drawdown": -0.2,
                },
            }
        )
    )
    exp = {
        "config_hash": "cfg",
        "start": "2024-01-01",
        "end": "2024-12-31",
        "exp10": {"seeds": n_seeds, "buckets": 5, "variants": {"cap": {"variables": ["market_cap"]}}},
    }
    rec = {
        "status": "ok",
        "implementation_fingerprint": fp,
        "data_version": dv,
        "config": {"strategy": "matched_random"},
        "tags": {"variant": "cap", "seed": 0, "variables": ["market_cap"]},
        "metrics": {
            "cumulative_return": 0.1,
            "annualized_return": 0.02,
            "sharpe": 0.3,
            "max_drawdown": -0.1,
        },
        "info": {"matched_random": {"rebalances": 1, "targets": 30, "exact": 28, "fallback_first_var": 2, "fallback_uniform": 0}},
    }
    return store, out, exp, rec, fp, dv


def test_exp10_summary_refuses_mixed_fingerprints(tmp_path: Path) -> None:
    store, out, exp, rec, fp, dv = _exp10_synthetic_env(tmp_path)
    _write_exp10_job(out, "exp10_matched_s0of2", [{**rec, "run_id": "p32_exp10_cap_s000"}])
    summ = summarize_exp10(store, exp)
    assert summ["variants"]["cap"]["n_runs"] == 1
    assert summ["variants"]["cap"]["matching_stats"]["exact"] == 28
    assert summ["variants"]["cap"]["matching_stats"]["fallback_first_var"] == 2
    assert summ["variants"]["cap"]["metrics"]["cumulative_return"]["empirical_percentile_of_low_liquidity"] == pytest.approx(100.0)
    # empirical p one-sided = (1 + #{random >= 0.5})/(1+1) = 0.5 (LL outperforms random)
    assert summ["variants"]["cap"]["metrics"]["cumulative_return"]["empirical_p_value_outperform"] == pytest.approx(0.5)
    # a record from another implementation fingerprint in a second shard is rejected
    _write_exp10_job(
        out,
        "exp10_matched_s1of2",
        [{**rec, "run_id": "p32_exp10_cap_s001", "implementation_fingerprint": "fp_other"}],
    )
    with pytest.raises(QuantlabError, match="mix implementation fingerprints"):
        summarize_exp10(store, exp)


def test_exp10_summary_rejects_stale_and_incomplete_shards(tmp_path: Path) -> None:
    store, out, exp, rec, fp, dv = _exp10_synthetic_env(tmp_path, n_seeds=2)
    # only 1 of 2 expected runs -> incomplete
    _write_exp10_job(out, "exp10_matched_s0of2", [{**rec, "run_id": "p32_exp10_cap_s000"}])
    with pytest.raises(QuantlabError, match="incomplete"):
        summarize_exp10(store, exp)
    # second run added but old implementation fingerprint -> stale (not silently reused)
    _write_exp10_job(
        out,
        "exp10_matched_s1of2",
        [{**rec, "run_id": "p32_exp10_cap_s001", "implementation_fingerprint": "fp_old"}],
    )
    with pytest.raises(QuantlabError, match="mix implementation fingerprints"):
        summarize_exp10(store, exp)
    # both runs with the old fingerprint -> rejected as stale
    (out / "jobs" / "exp10_matched_s0of2" / "results.jsonl").write_text(
        json.dumps({**rec, "run_id": "p32_exp10_cap_s000", "implementation_fingerprint": "fp_old"}) + "\n"
    )
    (out / "jobs" / "exp10_matched_s1of2" / "results.jsonl").write_text(
        json.dumps({**rec, "run_id": "p32_exp10_cap_s001", "implementation_fingerprint": "fp_old"}) + "\n"
    )
    with pytest.raises(QuantlabError, match="stale"):
        summarize_exp10(store, exp)


# ------------------------------------------------------------ shadow portfolio
def test_shadow_generate_immutable_validate_and_status(tmp_path: Path) -> None:
    store, seed = _synth_store(tmp_path)
    prov = seed["provider"]
    dates = prov.dates[40:44]
    res = generate_predictions(
        store, dates=dates, top_n=2, min_listing_days=0, mode="historical_replay"
    )
    assert res["created"] == len(dates)
    assert res["already_identical"] == 0
    preds = list_predictions(store)
    assert len(preds) == len(dates)
    for p in preds:
        assert len(p["symbols"]) <= 2
        assert p["data_version"]
        assert p["implementation_fingerprint"]
        assert p["eligible_universe_sha256"]
        assert (store.settings.artifacts_dir / "research" / "phase3_2" / "shadow" / p["universe_snapshot_file"]).exists()
        assert p["target_date"] > p["signal_date"]
    # idempotent regeneration does not overwrite
    res2 = generate_predictions(store, dates=dates, top_n=2, min_listing_days=0)
    assert res2["created"] == 0 and res2["already_identical"] == len(dates)
    # different content for an existing date must raise (never overwrite historical prediction)
    with pytest.raises(ShadowImmutabilityError):
        generate_predictions(store, dates=[dates[0]], top_n=1, min_listing_days=0)
    # validation uses actual subsequent bars and reports simulated NAV / errors
    val = validate_predictions(store)
    assert val["status"] == "completed"
    assert val["n_validated"] == len(dates)
    assert val["n_pending"] == 0
    assert val["gross_daily_equal_weight"]["cumulative_return"] is not None
    assert val["equal_weight_universe_benchmark"]["cumulative_return"] is not None
    assert val["tracking_error_annualized"] is not None
    nav_path = store.settings.artifacts_dir / "research" / "phase3_2" / "shadow" / "validation_nav.parquet"
    assert nav_path.exists()
    st = shadow_status(store)
    assert st["n_predictions"] == len(dates)
    assert st["n_validated"] == len(dates)
    assert st["modes"] == {"historical_replay": len(dates)}


def test_shadow_no_future_lookahead_prediction_is_pit(tmp_path: Path) -> None:
    store, seed = _synth_store(tmp_path)
    prov = seed["provider"]
    target_date = prov.dates[42]
    generate_predictions(store, dates=[target_date], top_n=2, min_listing_days=0)
    p = list_predictions(store)[0]
    # signal only depends on data <= signal_date: factor_value must equal the trailing
    # 20-observation mean amount computed from bars up to signal_date (synthetic amounts)
    bars = store.read_dataset("stock_bars", symbols=p["symbols"], end=target_date)
    for sym, fv in zip(p["symbols"], p["factor_values"], strict=True):
        sub = bars.filter(pl.col("symbol") == sym).sort("date").tail(20)
        assert sub.height == 20
        expected = float(sub["amount"].mean())
        assert fv == pytest.approx(expected, rel=1e-6)


def test_research_panel_eligibility_min_listing_days() -> None:
    from quantlab.experiments.low_liquidity_research import LLResearchPanel

    dates = n_business_days(dt.date(2024, 1, 2), 30)
    n_syms = 2
    z = np.zeros((len(dates), n_syms), dtype=np.float64)
    ones = np.ones((len(dates), n_syms), dtype=bool)
    panel = LLResearchPanel(
        store=None,  # type: ignore[arg-type]
        data_version="dv_test",
        start_date=dates[0],
        end_date=dates[-1],
        calendar=dates,
        window_dates=dates,
        symbols=["A", "B"],
        exchange=["SZ", "SZ"],
        board=["main", "main"],
        list_date_ord=np.array([dates[0].toordinal(), dates[0].toordinal()], dtype=np.int64),
        delist_date_ord=np.array([10**9, 10**9], dtype=np.int64),
        adj_close=z,
        adj_open=z,
        close=z,
        amount=z,
        volume=z,
        valid=ones,
        tradable=ones,
        st_legacy=np.zeros_like(ones),
        st_bao=np.zeros_like(ones),
        st_known_legacy=np.array([True, True]),
        st_known_bao=np.array([True, True]),
        industry_code=np.zeros((len(dates), n_syms), dtype=np.int16),
        industry_labels=[""],
        date_to_row={d: i for i, d in enumerate(dates)},
    )
    elig = panel.eligibility(st_source="legacy", min_listing_days=10)
    # Engine convention: listing_days = sig_list_pos - list_pos = row + 1 - 0
    # (the signal day itself counts), so the first eligible row is index 9.
    assert not elig[:9].any()
    assert elig[9:].all()
    assert el_ok(panel, min_listing_days=0)


def el_ok(panel, **kwargs):
    e = panel.eligibility(st_source="legacy", **kwargs)
    return bool(e.all())


def test_exp3_solvers_match_lstsq_and_handle_rank_deficiency() -> None:
    from quantlab.experiments.low_liquidity_research import _huber_resid, _ols_fit

    rng = np.random.default_rng(0)
    X = np.column_stack([np.ones(200), rng.normal(size=(200, 4))])
    beta_true = np.array([1.0, 2.0, -1.0, 0.5, 0.0])
    y = X @ beta_true + rng.normal(scale=0.1, size=200)
    beta, resid, r2 = _ols_fit(y, X)
    beta_ref, *_ = np.linalg.lstsq(X, y, rcond=None)
    assert np.allclose(beta, beta_ref, atol=1e-9)
    assert np.allclose(resid, y - X @ beta_ref, atol=1e-9)
    assert 0.0 < r2 <= 1.0
    # rank-deficient design (zero column, as with an empty industry dummy)
    Xz = np.column_stack([X, np.zeros(200)])
    bz, rz, _ = _ols_fit(y, Xz)
    assert np.isfinite(bz).all() and np.isfinite(rz).all()
    # Huber IRLS residuals: finite, non-zero spread; outliers keep large residuals
    # (down-weighted) while the inlier fit stays close to the uncorrupted fit
    y_out = y.copy()
    y_out[:5] += 100.0
    hr = _huber_resid(y_out, X)
    assert np.isfinite(hr).all() and float(np.std(hr)) > 0
    assert float(np.max(np.abs(hr[:5]))) > 90.0
    assert float(np.std(hr[5:])) < 1.0


def test_shadow_provenance_change_is_identical_content_not_overwrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import quantlab.experiments.shadow as shadow_mod

    store, seed = _synth_store(tmp_path)
    dates = seed["provider"].dates[40:42]
    res = generate_predictions(store, dates=dates, top_n=2, min_listing_days=0)
    assert res["created"] == len(dates)
    before = {p["signal_date"]: p for p in list_predictions(store)}
    # Simulate a code-fingerprint change: same PIT prediction content, new provenance.
    orig = shadow_mod._impl_meta
    monkeypatch.setattr(
        shadow_mod,
        "_impl_meta",
        lambda: {**orig(), "implementation_fingerprint": "fingerprint_new", "git_commit": "deadbeef"},
    )
    res2 = generate_predictions(store, dates=dates, top_n=2, min_listing_days=0)
    assert res2["created"] == 0
    assert res2["already_identical_content"] == len(dates)
    after = {p["signal_date"]: p for p in list_predictions(store)}
    for d in before:
        assert after[d]["implementation_fingerprint"] == before[d]["implementation_fingerprint"]
        assert after[d]["symbols"] == before[d]["symbols"]
        assert after[d]["factor_values"] == before[d]["factor_values"]
