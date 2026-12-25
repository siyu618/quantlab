"""Research analytics tests with independent references and edge cases."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl
import pytest

from quantlab.research.attribution import stepwise_portfolio_attribution
from quantlab.research.common import (
    ascending_ranks_rows,
    benjamini_hochberg,
    betainc,
    block_bootstrap_ci,
    newey_west_tstat,
    non_overlap_tstat,
    normal_cdf,
    pearson_rows,
    rank_rows,
    spearman_rows,
    t_two_sided_pvalue,
)
from quantlab.research.correlation import correlation_analysis, orthogonalize_rows
from quantlab.research.decay import decay_analysis
from quantlab.research.extreme import extreme_analysis
from quantlab.research.ic import (
    IcConfig,
    analyze_ic,
    cross_sectional_ic,
    monthly_ic_table,
    summarize_ic,
    yearly_ic_table,
)
from quantlab.research.quantile import QuantileConfig, assign_quantiles, quantile_analysis
from quantlab.research.robustness import (
    deflated_sharpe_ratio,
    fdr_adjust,
    purged_splits,
)
from quantlab.research.stability import StabilityConfig, _market_regimes, stability_analysis
from quantlab.research.turnover import (
    TurnoverConfig,
    compare_rebalance_frequencies,
    rebalance_rows_for_dates,
    turnover_analysis,
)
from tests.helpers import n_business_days


def test_statistical_helpers_reference() -> None:
    # Student-t two-sided p-values (reference: scipy t.sf(2,10)*2 = 0.073388)
    assert t_two_sided_pvalue(2.0, 10) == pytest.approx(0.073388, abs=1e-5)
    assert t_two_sided_pvalue(0.0, 10) == pytest.approx(1.0)
    assert t_two_sided_pvalue(2.0, 1e6) == pytest.approx(0.0455, abs=1e-3)
    assert normal_cdf(0.0) == pytest.approx(0.5)
    assert normal_cdf(1.959964) == pytest.approx(0.975, abs=1e-6)
    assert betainc(1.0, 1.0, 0.3) == pytest.approx(0.3)
    # Newey-West manual reference (lag 1)
    x = np.array([0.1, 0.2, -0.1, 0.15, 0.05, 0.12])
    n = x.size
    d = x - x.mean()
    g0 = (d * d).sum() / n
    g1 = (d[1:] * d[:-1]).sum() / n
    var = g0 + 2 * (1 - 1 / 2) * g1
    ref_t = x.mean() / math.sqrt(var / n)
    nw = newey_west_tstat(x, 1)
    assert nw["t_stat"] == pytest.approx(ref_t)
    assert nw["lag"] == 1
    # non-overlapping t-stat
    nov = non_overlap_tstat(x, 2)
    chosen = x[[0, 2, 4]]
    assert nov["n"] == 3
    assert nov["mean"] == pytest.approx(chosen.mean())
    # deterministic block bootstrap
    a = block_bootstrap_ci(x, block_size=2, n_boot=100, seed=7)
    b = block_bootstrap_ci(x, block_size=2, n_boot=100, seed=7)
    assert a == b
    assert a["ci_low"] <= a["mean"] <= a["ci_high"] or a["ci_low"] < a["ci_high"]


def test_rank_pearson_spearman_ties_and_masks() -> None:
    a = np.array([[1.0, 2.0, 2.0, 4.0], [1.0, 2.0, 3.0, np.nan]])
    ranks = rank_rows(a)
    assert ranks[0].tolist() == pytest.approx([1.0, 2.5, 2.5, 4.0])
    assert ranks[1, 3] != ranks[1, 3]  # NaN
    asc = ascending_ranks_rows(a, min_count=2)
    # deterministic tie-break: column order (stable sort)
    assert asc[0].tolist() == pytest.approx([1.0, 2.0, 3.0, 4.0])
    assert asc[1].tolist() == pytest.approx([1.0, 2.0, 3.0, np.nan], nan_ok=True)
    # perfect monotone rows: Pearson = Spearman = 1 even with ties
    b = np.array([[10.0, 20.0, 20.0, 40.0], [5.0, 4.0, 3.0, 2.0]])
    assert pearson_rows(a, b, min_count=3)[0] == pytest.approx(1.0)
    assert spearman_rows(a, b, min_count=3)[0] == pytest.approx(1.0)
    assert pearson_rows(a, b, min_count=3)[1] < -0.99
    # constant row -> NaN
    c = np.array([[1.0, 1.0, 1.0, 1.0]])
    assert np.isnan(pearson_rows(c, b[:1], min_count=2)[0])
    # explicit mask
    mask = np.array([[True, True, False, False]])
    assert pearson_rows(a[:1], b[:1], mask=mask, min_count=2)[0] == pytest.approx(1.0)
    # too few observations
    assert np.isnan(pearson_rows(a, b, min_count=5)[0])


def test_benjamini_hochberg_fdr_reference() -> None:
    p = [0.01, 0.04, 0.03, 0.2]
    out = benjamini_hochberg(p, alpha=0.05)
    q = [o["q_value"] for o in out]
    assert q[0] == pytest.approx(0.04)
    assert q[2] == pytest.approx(0.0533333333, abs=1e-8)  # p=0.03
    assert q[1] == pytest.approx(0.0533333333, abs=1e-8)  # p=0.04 monotone enforced
    assert q[3] == pytest.approx(0.2)
    assert [o["reject"] for o in out] == [True, False, False, False]
    with_none = fdr_adjust([0.01, None, 0.5], alpha=0.05)
    assert with_none[1]["q_value"] is None and with_none[1]["reject"] is False
    assert with_none[0]["q_value"] == pytest.approx(0.02)


def test_purged_splits_no_label_overlap() -> None:
    for mode in ("expanding", "rolling_window", "walk_forward"):
        splits = purged_splits(200, mode=mode, n_folds=4, horizon=5, embargo_days=3, rolling_window=40)
        assert len(splits) >= 3
        for sp in splits:
            train = np.array(sp["train_idx"])
            test = np.array(sp["test_idx"])
            assert test.size > 0 and train.size > 0
            assert not set(train.tolist()) & set(test.tolist())
            # every training label window ends strictly before the test window
            assert np.all(train + 5 < test.min())
            assert sp["purged_train"] > 0
        # larger embargo increases the gap
    a = purged_splits(200, mode="expanding", n_folds=4, horizon=5, embargo_days=3)
    b = purged_splits(200, mode="expanding", n_folds=4, horizon=5, embargo_days=10)
    assert b[0]["test_idx"][0] > a[0]["test_idx"][0]
    iv = purged_splits(200, mode="in_sample_validation_oos", horizon=5, embargo_days=0)
    assert [s["name"] for s in iv] == ["train", "oos"]
    train_s, val_s = iv[0]["train_idx"], iv[0]["test_idx"]
    assert train_s and val_s
    assert max(train_s) + 5 < min(val_s)
    oos_s = iv[1]["test_idx"]
    assert max(val_s) + 5 < min(oos_s)
    assert iv[0]["purged_test"] > 0
    with pytest.raises(ValueError):
        purged_splits(5)
    # more purge days remove more training rows
    p2 = purged_splits(200, mode="expanding", n_folds=4, horizon=5, purge_days=12)
    p5 = purged_splits(200, mode="expanding", n_folds=4, horizon=5, purge_days=20)
    assert p5[0]["purged_train"] > p2[0]["purged_train"]


def test_deflated_sharpe_ratio_properties() -> None:
    rng = np.random.default_rng(1)
    z = rng.standard_normal(250)
    z = (z - z.mean()) / z.std(ddof=1)
    good = 0.001 + 0.01 * z
    weak = 0.0002 + 0.01 * z
    g1 = deflated_sharpe_ratio(good, n_trials=1)
    g50 = deflated_sharpe_ratio(good, n_trials=50)
    w = deflated_sharpe_ratio(weak, n_trials=1)
    assert g1["deflated_sharpe_ratio"] > 0.5
    assert g1["deflated_sharpe_ratio"] >= g50["deflated_sharpe_ratio"]
    assert g1["deflated_sharpe_ratio"] > w["deflated_sharpe_ratio"]
    assert deflated_sharpe_ratio(np.array([0.01, 0.02]))["deflated_sharpe_ratio"] is None
    assert deflated_sharpe_ratio(np.zeros(10))["deflated_sharpe_ratio"] is None


# ------------------------------------------------------------------------ IC
def test_ic_and_rank_ic_independent_reference_with_ties() -> None:
    rng = np.random.default_rng(42)
    F = rng.standard_normal((6, 30))
    R = 0.4 * F + 0.5 * rng.standard_normal((6, 30))
    F[0, :5] = 1.0  # ties
    R[1, 3] = np.nan
    res = cross_sectional_ic(F, R, min_obs=10, compute_rank_ic=True)
    for t in range(6):
        m = np.isfinite(F[t]) & np.isfinite(R[t])
        x, y = F[t][m], R[t][m]
        ref_ic = np.corrcoef(x, y)[0, 1]
        # manual average rank spearman
        def avg_rank(v):
            order = np.argsort(v, kind="stable")
            sv = v[order]
            ranks = np.empty(len(v))
            i = 0
            while i < len(v):
                j = i + 1
                while j < len(v) and sv[j] == sv[i]:
                    j += 1
                ranks[i:j] = (i + 1 + j) / 2.0
                i = j
            out = np.empty(len(v))
            out[order] = ranks
            return out
        ref_ric = np.corrcoef(avg_rank(x), avg_rank(y))[0, 1]
        assert res["ic"][t] == pytest.approx(ref_ic, abs=1e-12)
        assert res["rank_ic"][t] == pytest.approx(ref_ric, abs=1e-12)
    # constant factor -> NaN IC
    Fconst = np.ones((6, 30))
    rc = cross_sectional_ic(Fconst, R, min_obs=10)
    assert np.all(np.isnan(rc["ic"]))
    # fewer than min_obs -> NaN
    Fsmall = np.full((1, 5), np.nan)
    Fsmall[0] = np.arange(5.0)
    Rsmall = Fsmall.copy()
    assert np.isnan(cross_sectional_ic(Fsmall, Rsmall, min_obs=10)["ic"][0])


def test_ic_summary_hac_nonoverlap_monthly_yearly_rolling() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 120)
    rng = np.random.default_rng(3)
    F = rng.standard_normal((120, 40))
    R = 0.2 * F + rng.standard_normal((120, 40))
    res = analyze_ic(F, R, dates, horizon=5, config=IcConfig(min_obs=10, n_bootstrap=50, bootstrap_block=5))
    ic_series = res["ic_series"]
    valid = ic_series[np.isfinite(ic_series)]
    summ = res["ic"]
    assert summ["mean"] == pytest.approx(valid.mean(), abs=1e-12)
    assert summ["std"] == pytest.approx(valid.std(ddof=1), abs=1e-12)
    assert summ["t_stat"] == pytest.approx(valid.mean() / valid.std(ddof=1) * math.sqrt(valid.size))
    assert summ["positive_pct"] == pytest.approx((valid > 0).mean())
    assert summ["newey_west"]["lag"] == 4
    assert summ["non_overlap"]["step"] == 5
    assert summ["non_overlap"]["n"] == len(valid[::5])
    assert summ["block_bootstrap"]["n_boot"] == 50
    assert summ["ci95_low"] < summ["mean"] < summ["ci95_high"]
    # monthly and yearly aggregates
    assert len(summ["yearly_mean"]) == 1 and summ["yearly_n"]["2024"] == valid.size
    assert len(summ["monthly_mean"]) >= 5
    frame = res["ic_frame"]
    assert {"date", "ic", "cumulative_ic", "rolling_ic_20", "rolling_ic_60", "rolling_ic_120", "rolling_ic_250", "rank_ic", "cumulative_rank_ic"} <= set(frame.columns)
    assert frame["cumulative_ic"][-1] == pytest.approx(np.nansum(ic_series))
    mtable = monthly_ic_table(frame)
    ytable = yearly_ic_table(frame)
    assert mtable.height >= 5 and ytable.height == 1
    # empty series summary
    empty = summarize_ic(np.array([np.nan, np.nan]), dates[:2], horizon=5)
    assert empty["n_dates"] == 0 and empty["mean"] is None


def test_monthly_yearly_ic_tables_use_deterministic_fsum() -> None:
    # Sequential float summation of [0.3, 1e16, -1e16] loses the 0.3 term;
    # fsum preserves it, so the monthly mean must be 0.1 rather than 0.0.
    frame = pl.DataFrame(
        {
            "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 4), dt.date(2024, 2, 1)],
            "ic": [0.3, 1e16, -1e16, 0.5],
            "rank_ic": [0.3, 1e16, -1e16, 0.5],
        }
    )
    mtable = monthly_ic_table(frame).sort("month")
    assert mtable.height == 2
    assert mtable["month"].to_list() == [1, 2]
    assert mtable["n_days"].to_list() == [3, 1]
    jan = mtable.filter(pl.col("month") == 1)
    assert jan["mean_ic"][0] == pytest.approx(math.fsum([0.3, 1e16, -1e16]) / 3, abs=1e-12)
    assert mtable.filter(pl.col("month") == 2)["std_ic"][0] is None
    ytable = yearly_ic_table(frame)
    assert ytable.height == 1 and ytable["n_days"][0] == 4
    assert ytable["mean_ic"][0] == pytest.approx(math.fsum([0.3, 1e16, -1e16, 0.5]) / 4, abs=1e-12)


def test_quantile_groups_monotonicity_and_nonoverlap_nav() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 6)
    Tw, S = 6, 20
    factor = np.tile(np.arange(1.0, S + 1), (Tw, 1))
    forward = np.tile(np.arange(1.0, S + 1) * 0.01, (Tw, 1))
    res = quantile_analysis(
        factor, forward, dates, horizon=2,
        config=QuantileConfig(n_groups=2, min_obs=5, include_median=True, include_characteristics=True),
        future_delisted=np.zeros((Tw, S), dtype=bool),
        st_matrix=np.full((Tw, S), 1, dtype=np.int8),
        amount=np.ones((Tw, S)) * 100.0,
        price=np.ones((Tw, S)) * 10.0,
        volatility=np.ones((Tw, S)) * 0.02,
        executable=np.ones((Tw, S), dtype=bool),
    )
    s = res["summary"]
    g1, g2 = s["groups"]
    assert g1["mean_forward_return"] < g2["mean_forward_return"]
    assert s["monotonicity"]["direction"] == "increasing"
    assert s["monotonicity"]["spearman_group_index_vs_mean_return"] == pytest.approx(1.0)
    # theoretical long-short = mean top - mean bottom
    expected_spread = float(np.mean(forward[:, 10:]) - np.mean(forward[:, :10]))
    assert s["top_minus_bottom"]["mean_forward_return"] == pytest.approx(expected_spread)
    # non-overlapping NAV at horizon=2 uses rebalance rows 0, 2, 4 -> (1+0.155)^3 - 1
    top_mean = float(np.mean(forward[:, 10:]))
    expected_nav = (1 + top_mean) ** 3 - 1
    assert s["long_only_top"]["nav"]["cumulative_return"] == pytest.approx(expected_nav)
    assert s["long_only_top"]["nav"]["n_periods"] == 3
    assert g2["future_delisted_ratio"] == 0.0
    assert g1["st_ratio"] == 1.0
    assert g1["executable_ratio"] == 1.0
    assert g2["mean_price"] == pytest.approx(10.0)
    # missing returns counted
    fwd_missing = forward.copy()
    fwd_missing[:, :10] = np.nan
    rm = quantile_analysis(factor, fwd_missing, dates, horizon=2, config=QuantileConfig(n_groups=2, min_obs=5))
    assert rm["summary"]["groups"][0]["missing_returns_total"] == 6 * 10
    # unequal / boundary assignment: groups floor((asc_rank-1)*G/n)+1
    bins, ranks = assign_quantiles(np.array([[1.0, 2.0, 3.0, 4.0, 5.0]]), 5, min_obs=2)
    assert bins.tolist() == [[0, 1, 2, 3, 4]]
    # single date works, all-NaN forward returns does not crash
    one = quantile_analysis(factor[:1], forward[:1], dates[:1], horizon=1, config=QuantileConfig(n_groups=2, min_obs=2))
    assert one["summary"]["groups"][0]["n_dates"] == 1
    with pytest.raises(ValueError):
        quantile_analysis(factor, forward, dates, horizon=1, config=QuantileConfig(n_groups=1))


def test_extreme_bands_cumulative_vs_exclusive_and_nonlinearity() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 5)
    Tw, S = 5, 60
    factor = np.tile(np.arange(1.0, S + 1), (Tw, 1))
    # top 10 (highest factor values) lose money; ranks 11-30 positive
    base = np.full(S, 0.01)
    base[-10:] = -0.05
    forward = np.tile(base, (Tw, 1))
    res = extreme_analysis(
        factor, {5: forward}, dates,
        config=__import__("quantlab.research.extreme", fromlist=["ExtremeConfig"]).ExtremeConfig(
            horizons=(5,), include_characteristics=False
        ),
    )
    rows = {(r["band_family"], r["band"]): r for r in res["groups_frame"].to_dicts()}
    assert rows[("cumulative_absolute_rank", "Top 1-10")]["mean_forward_return"] == pytest.approx(-0.05)
    assert rows[("cumulative_absolute_rank", "Top 1-30")]["mean_forward_return"] == pytest.approx((0.01 * 20 - 0.05 * 10) / 30)
    assert rows[("exclusive_absolute_rank", "Rank 1-10")]["mean_forward_return"] == pytest.approx(-0.05)
    assert rows[("exclusive_absolute_rank", "Rank 11-30")]["mean_forward_return"] == pytest.approx(0.01)
    # exclusive bands are mutually exclusive: n_obs sum equals all observations
    excl = [r for r in res["groups_frame"].to_dicts() if r["band_family"] == "exclusive_absolute_rank"]
    assert sum(r["n_obs"] for r in excl) == Tw * S
    cum = [r for r in res["groups_frame"].to_dicts() if r["band_family"] == "cumulative_absolute_rank" and r["horizon"] == 5]
    assert sum(r["n_obs"] for r in cum) > Tw * S
    # cumulative is non-increasing in n_obs and Top 1-30 includes Top 1-10
    assert rows[("cumulative_absolute_rank", "Top 1-30")]["n_obs"] == 30 * Tw
    assert rows[("cumulative_absolute_rank", "Top 1-10")]["n_obs"] == 10 * Tw
    # percentile bands exist and Top 10% ≈ 6 stocks per date
    assert ("cumulative_percentile", "Top 10%") in rows
    assert rows[("cumulative_percentile", "Top 10%")]["n_obs"] == 6 * Tw
    nl = res["summary"]["nonlinearity"]["5"]
    assert nl["extreme_tail_failure"] is True
    assert nl["top_1_10_mean"] == pytest.approx(-0.05)
    # monotone factor -> monotone increasing classification and no tail failure
    monotone_fwd = np.tile(np.linspace(-0.05, 0.05, S), (Tw, 1))
    res2 = extreme_analysis(
        factor, {5: monotone_fwd}, dates,
        config=__import__("quantlab.research.extreme", fromlist=["ExtremeConfig"]).ExtremeConfig(
            horizons=(5,), include_characteristics=False
        ),
    )
    nl2 = res2["summary"]["nonlinearity"]["5"]
    assert nl2["relation"] == "monotone_increasing"
    assert nl2["extreme_tail_failure"] is False
    # U-shape: extremes outperform middle
    u = np.abs(np.linspace(-1, 1, S)) * 0.05
    res3 = extreme_analysis(
        factor, {5: np.tile(u, (Tw, 1))}, dates,
        config=__import__("quantlab.research.extreme", fromlist=["ExtremeConfig"]).ExtremeConfig(
            horizons=(5,), include_characteristics=False
        ),
    )
    assert res3["summary"]["nonlinearity"]["5"]["relation"] in ("u_shape", "non_monotone")
    # empty factor panel
    empty = extreme_analysis(np.full((2, 2), np.nan), {5: np.zeros((2, 2))}, dates[:2])
    assert empty["summary"]["n_observations"] == 0


def test_decay_half_life_and_turnover_cost() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 40)
    Tw, S = 40, 50
    rng = np.random.default_rng(5)
    ranks = np.argsort(np.argsort(rng.standard_normal((Tw, S)), axis=1), axis=1).astype(float) + 1.0
    factor = ranks.copy()
    horizons = (1, 2, 3, 5, 10, 20, 40, 60)
    ic = {h: 0.10 * (0.5 ** (h / 5.0)) for h in horizons}
    ric = {h: 0.12 * (0.5 ** (h / 5.0)) for h in horizons}
    res = decay_analysis(
        factor, dates,
        ic_by_horizon=ic, rank_ic_by_horizon=ric,
        spread_by_horizon={h: 0.01 for h in horizons},
        config=__import__("quantlab.research.decay", fromlist=["DecayConfig"]).DecayConfig(horizons=horizons),
    )
    hl = res["summary"]["half_life_rank_ic"]
    assert hl["status"] == "estimated"
    assert hl["half_life_days"] == pytest.approx(5.0, abs=1e-6)
    assert res["summary"]["peak_rank_ic_horizon_exploratory"] == 1
    frame = res["frame"]
    assert frame.height == 8
    # constant factor: autocorrelation is NaN -> no finite values
    const_res = decay_analysis(np.ones((10, 5)), dates[:10], ic_by_horizon={1: 0.0}, rank_ic_by_horizon={1: 0.0})
    assert const_res["summary"]["half_life_rank_ic"]["half_life_days"] is None
    # rotation: daily turnover higher than 10-day turnover
    rot = np.zeros((20, 20))
    for t in range(20):
        rot[t] = np.roll(np.arange(20.0), t * 3)
    to_res = decay_analysis(rot, dates[:20], ic_by_horizon={}, rank_ic_by_horizon={}, config=__import__("quantlab.research.decay", fromlist=["DecayConfig"]).DecayConfig(horizons=(1, 10)))
    rows = {r["horizon"]: r for r in to_res["rows"]}
    assert rows[1]["turnover_one_way"] >= rows[10]["turnover_one_way"]
    assert rows[1]["annualized_cost_drag"] > 0


def test_turnover_analysis_hand_calculation_and_schedules() -> None:
    dates = [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 4), dt.date(2024, 1, 5), dt.date(2024, 2, 1)]
    factor = np.array(
        [
            [4.0, 3.0, 2.0, 1.0],
            [4.0, 3.0, 1.0, 2.0],  # same top-2 {0,1} -> turnover 0
            [1.0, 2.0, 4.0, 3.0],  # top-2 {2,3} -> turnover 1.0
            [1.0, 2.0, 3.0, 4.0],
            [1.0, 2.0, 3.0, 4.0],
        ]
    )
    res = turnover_analysis(factor, dates, rebalance_frequency="daily", config=TurnoverConfig(top_n=2, min_obs=1))
    s = res["summary"]
    assert s["rebalances_per_year_est"] is not None
    assert s["mean_one_way_turnover"] == pytest.approx((0.0 + 1.0 + 0.0 + 0.0) / 4.0)
    assert s["mean_cost_drag_per_rebalance"] > 0
    assert s["annualized_cost_drag_est"] == pytest.approx(
        s["mean_cost_drag_per_rebalance"] * s["rebalances_per_year_est"], rel=1e-6
    )
    frame = res["frame"]
    assert frame.height == 4
    # every_n=2 uses rows 0,2,4: {0,1} -> {2,3} turnover 1.0, then -> {2,3} 0
    en = turnover_analysis(factor, dates, rebalance_frequency="every_n", every_n=2, config=TurnoverConfig(top_n=2, min_obs=1))
    assert en["summary"]["mean_one_way_turnover"] == pytest.approx(0.5)
    # frequencies
    assert rebalance_rows_for_dates(dates, "weekly") == [0, 4]  # new ISO week on Feb 1
    assert rebalance_rows_for_dates(dates, "monthly") == [0, 4]
    assert rebalance_rows_for_dates(dates, "every_n", 2) == [0, 2, 4]
    cmp = compare_rebalance_frequencies(factor, dates, frequencies=(("daily", 1), ("monthly", 1)), config=TurnoverConfig(top_n=2, min_obs=1))
    assert len(cmp["summary"]["comparison"]) == 2
    # top_fraction selection
    tf = turnover_analysis(factor, dates, rebalance_frequency="daily", config=TurnoverConfig(top_n=30, top_fraction=0.5, min_obs=1))
    assert tf["summary"]["top_fraction"] == 0.5
    # lower_is_better flips selection
    lo = turnover_analysis(factor, dates, rebalance_frequency="every_n", every_n=2, higher_is_better=False, config=TurnoverConfig(top_n=2, min_obs=1))
    # bottom-2 day0 {2,3} vs day2 {0,1}: disjoint -> 1.0; day2->day4 {0,1} same -> 0
    assert lo["summary"]["mean_one_way_turnover"] == pytest.approx(0.5)


def test_correlation_redundancy_orthogonalization_and_incremental() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 30)
    Tw, S = 30, 80
    rng = np.random.default_rng(11)
    A = rng.standard_normal((Tw, S))
    forward = 0.5 * A + rng.standard_normal((Tw, S))
    C = 2.0 * A + 5.0
    B = -A
    noise = rng.standard_normal((Tw, S))
    D = 0.5 * A + noise
    res = correlation_analysis(
        {"A": A, "B": B, "C": C, "D": D},
        forward,
        dates,
        config=__import__("quantlab.research.correlation", fromlist=["CorrelationConfig"]).CorrelationConfig(
            min_obs=10, include_incremental=True
        ),
        style_exposures={"noise": noise},
    )
    pair = {(r["factor_a"], r["factor_b"]): r for r in res["pair_frame"].to_dicts()}
    assert pair[("A", "B")]["pearson_mean"] == pytest.approx(-1.0)
    assert pair[("A", "B")]["spearman_mean"] == pytest.approx(-1.0)
    assert pair[("A", "C")]["pearson_mean"] == pytest.approx(1.0)
    assert pair[("A", "D")]["pearson_mean"] == pytest.approx(1.0 / math.sqrt(1 + 4.0), abs=0.05)
    high = {(h["factor_a"], h["factor_b"]): h for h in res["summary"]["high_corr_pairs"]}
    assert high[("A", "B")]["classification"] == "opposite_direction_equivalent"
    assert high[("A", "C")]["classification"] == "identical_or_scaled"
    clusters = res["summary"]["clusters"]
    assert any(len(c["factors"]) >= 3 for c in clusters)
    # long-short return correlations exist
    assert res["long_short_corr_frame"].height == 6
    # orthogonalize: residual is orthogonal to x per row
    X = rng.standard_normal((5, 100))
    Y = 2.0 * X + 0.5 * rng.standard_normal((5, 100))
    resid = orthogonalize_rows(Y, X)
    for i in range(5):
        assert abs(np.corrcoef(X[i], resid[i])[0, 1]) < 1e-10
        assert abs(resid[i].mean()) < 1e-10
    # collinear residual is ~0 -> residual IC None
    inc = {(r["factor"], r["orthogonalized_against"]): r for r in res["summary"]["incremental_prediction"]}
    assert inc[("B", "A")]["residual_ic"] is None
    assert inc[("B", "A")]["input_correlation"] == pytest.approx(-1.0)
    # D residualized against A should have near-zero IC
    if ("D", "A") in inc:
        assert abs(inc[("D", "A")]["residual_ic"] or 0.0) < 0.05
    # style exposure reported
    style = {r["factor"]: r for r in res["summary"]["style_exposure"]}
    assert "corr_with_noise" in style["A"]
    with pytest.raises(ValueError):
        correlation_analysis({"A": A}, forward, dates)


def test_stability_dimensions_regimes_and_no_future_leakage() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 70)
    Tw, S = 70, 12
    rng = np.random.default_rng(9)
    factor = rng.standard_normal((Tw, S))
    forward = 0.2 * factor + rng.standard_normal((Tw, S)) * 0.5
    # synthetic benchmark: up then down
    bm = np.concatenate([np.linspace(100, 140, 40), np.linspace(140, 90, 30)])
    reg = _market_regimes(bm, StabilityConfig(regime_lookback=10, regime_threshold=0.03, vol_window=5, vol_median_window=20, vol_min_history=10))
    assert set(reg["trend_code"][10:].tolist()) >= {0, 2}
    # prefix invariance: future benchmark values cannot alter past regime codes
    bm2 = bm.copy()
    bm2[50:] = 1.0
    reg2 = _market_regimes(bm2, StabilityConfig(regime_lookback=10, regime_threshold=0.03, vol_window=5, vol_median_window=20, vol_min_history=10))
    assert np.array_equal(reg["trend_code"][:50], reg2["trend_code"][:50])
    assert np.array_equal(reg["vol_code"][:50], reg2["vol_code"][:50])

    class FakePanel:
        exchange = np.array(["SH", "SZ"] * 6, dtype=object)
        board = np.array(["main", "chinext"] * 6, dtype=object)
        listing_days = np.tile(np.array([100, 300, 500, 900, 1500, 3000, -1, 100, 300, 500, 900, 1500]), (Tw, 1))
        raw_close = np.abs(rng.standard_normal((Tw, S))) + 5.0
        benchmark_close = bm
        def amount(self):
            return np.abs(rng.standard_normal((Tw, S))) * 1e6 + 1e6
        def avg_amount(self, w=20):
            return self.amount()
        def return_volatility(self, w=20):
            return np.abs(rng.standard_normal((Tw, S))) * 0.02

    res = stability_analysis(
        factor, forward, dates, higher_is_better=True, panel=FakePanel(), window_rows=np.arange(Tw),
        config=StabilityConfig(horizon=5, min_obs=2),
    )
    dims = set(res["frame"]["dimension"].unique().to_list())
    assert {"year", "quarter", "month", "exchange", "board", "listing_age", "price_quintile", "amount_quintile", "volatility_quintile", "market_trend_regime", "market_volatility_regime"} <= dims
    unavail = {u["dimension"] for u in res["summary"]["unavailable_dimensions"]}
    assert {"market_cap", "industry"} <= unavail
    # every bucket row has finite IC given enough observations in most buckets
    rows = res["frame"].to_dicts()
    assert any(r["dimension"] == "exchange" and r["bucket"] == "SH" and r["ic_mean"] is not None for r in rows)
    # bucket sample count sums to all observations for mutually exclusive dims (where min_obs allows)
    excl_rows = [r for r in rows if r["dimension"] == "listing_age" and r["n_dates"] > 0]
    assert len(excl_rows) >= 3


def test_stepwise_attribution_and_order_dependence_note() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 10)
    Tw, S = 10, 6
    factor = np.tile(np.arange(1.0, S + 1), (Tw, 1))
    returns = np.tile(np.array([0.01, 0.02, 0.03, 0.04, -0.05, -0.10]), (Tw, 1))
    eligible_all = np.ones((Tw, S), dtype=bool)
    eligible_no_bad = np.ones((Tw, S), dtype=bool)
    eligible_no_bad[:, 5] = False
    steps = [
        {"label": "base_top3_complete", "eligible": eligible_all, "returns": returns},
        {"label": "exclude_suspended_like", "eligible": eligible_no_bad, "returns": returns},
        {"label": "second_order_step", "eligible": eligible_no_bad, "returns": returns},
    ]
    res = stepwise_portfolio_attribution(
        factor, dates, steps=steps, top_n=3, rebalance_frequency="every_n", horizon=2,
    )
    rows = res["summary"]["steps"]
    assert len(rows) == 3
    # base top3 picks symbols 3,4,5 -> returns 0.04,-0.05,-0.10 mean -0.036667
    assert rows[0]["mean_per_rebalance_return"] == pytest.approx((0.04 - 0.05 - 0.10) / 3.0)
    # filtered top3 picks 2,3,4 -> 0.03,0.04,-0.05 mean 0.006667
    assert rows[1]["mean_per_rebalance_return"] == pytest.approx((0.03 + 0.04 - 0.05) / 3.0)
    assert rows[1]["increment_vs_previous_cumulative"] is not None
    assert "order-dependent" in res["summary"]["order_dependence_warning"]


def test_all_missing_and_constant_inputs_are_handled_explicitly() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 4)
    Tw, S = 4, 8
    factor = np.tile(np.arange(1.0, S + 1), (Tw, 1))
    all_nan = np.full((Tw, S), np.nan)
    q = quantile_analysis(
        factor, all_nan, dates, horizon=1,
        config=QuantileConfig(n_groups=4, min_obs=3, include_median=True, include_characteristics=False),
    )
    assert q["summary"]["groups"][0]["mean_forward_return"] is None
    assert q["summary"]["top_minus_bottom"]["mean_forward_return"] is None
    assert q["summary"]["monotonicity"]["direction"] == "insufficient"
    ex = extreme_analysis(
        factor,
        {1: all_nan},
        dates,
        config=__import__("quantlab.research.extreme", fromlist=["ExtremeConfig"]).ExtremeConfig(
            horizons=(1,), include_characteristics=False, min_obs=3
        ),
    )
    assert ex["summary"]["n_valid_observations"] > 0
    assert ex["summary"]["nonlinearity"]["1"]["relation"] == "insufficient"
    # constant factor: deterministic tie-break gives groups; IC is NaN
    const_factor = np.ones((Tw, S))
    ic = cross_sectional_ic(const_factor, np.tile(np.arange(S, dtype=float), (Tw, 1)), min_obs=3)
    assert np.all(np.isnan(ic["ic"]))
    bins, _ = assign_quantiles(const_factor, 4, min_obs=3)
    # deterministic tie-break by symbol order: ranks 1..8 -> bins 0,0,1,1,2,2,3,3
    assert bins[0].tolist() == [0, 0, 1, 1, 2, 2, 3, 3]
    # empty factor matrix
    empty_f = np.full((0, S), np.nan)
    empty_r = np.full((0, S), np.nan)
    res = cross_sectional_ic(empty_f, empty_r, min_obs=3)
    assert res["ic"].shape == (0,)


def test_spearman_monotonicity_with_nonlinear_group_means() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 3)
    # 5 disjoint groups; group means are strictly monotone but strongly nonlinear
    means = np.array([0.0, 0.001, 0.005, 0.02, 0.2])
    S = 50
    factor_row = np.repeat(np.arange(1.0, 6.0), S // 5)
    forward_row = np.repeat(means, S // 5)
    factor = np.tile(factor_row, (3, 1))
    forward = np.tile(forward_row, (3, 1))
    q = quantile_analysis(
        factor, forward, dates, horizon=1,
        config=QuantileConfig(n_groups=5, min_obs=5, include_median=False, include_characteristics=False),
    )
    mono = q["summary"]["monotonicity"]
    assert mono["spearman_group_index_vs_mean_return"] == pytest.approx(1.0)
    assert mono["direction"] == "increasing"
    assert mono["per_date_spearman_mean"] == pytest.approx(1.0)
    # extreme nonlinearity uses rank correlation: monotone exponential bins -> monotone_increasing
    ex = extreme_analysis(
        factor[:1], {1: forward[:1]}, dates[:1],
        config=__import__("quantlab.research.extreme", fromlist=["ExtremeConfig"]).ExtremeConfig(
            horizons=(1,), include_characteristics=False, min_obs=5, n_value_bins=5
        ),
    )
    nl = ex["summary"]["nonlinearity"]["1"]
    assert nl["spearman_bin_vs_return"] == pytest.approx(1.0)
    assert nl["relation"] == "monotone_increasing"


def test_constant_cross_section_any_value_has_nan_ic_and_full_rolling_window() -> None:
    dates = n_business_days(dt.date(2024, 1, 2), 40)
    F = np.full((40, 20), 0.3)
    R = np.tile(np.arange(20.0), (40, 1))
    res = cross_sectional_ic(F, R, min_obs=5, compute_rank_ic=False)
    assert np.all(np.isnan(res["ic"]))
    ic_res = analyze_ic(F, R + 0.001, dates, horizon=1, config=IcConfig(min_obs=5, compute_rank_ic=False))
    frame = ic_res["ic_frame"]
    assert frame["rolling_ic_20"].to_numpy()[18] != frame["rolling_ic_20"].to_numpy()[18]  # NaN
    assert np.all(np.isnan(frame["rolling_ic_250"].to_numpy()))  # never full 250-window on 40 dates
